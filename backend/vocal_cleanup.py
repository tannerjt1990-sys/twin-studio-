"""Offline vocal cleanup: instrumental bleed removal, measured sync and gain staging.

When an artist records with the beat playing from the phone's loudspeaker, the take holds
the voice plus the beat as it reached the microphone (speaker colouration, room reflections,
system latency). The studio has the exact beat that played, so the take can be cleaned
offline with that beat as the reference:

1. Find where the beat sits inside the take (PHAT-weighted cross-correlation near the UI's
   estimate). Voice and leaked beat reach the microphone together, so this position is also
   the correct timeline offset for the take.
2. Estimate the speaker-to-microphone path for each speaker channel as a 250 ms filter,
   updated every 0.34 s from the surrounding 4 s of audio. Frames dominated by the voice get
   less weight (double-talk protection), and the filter is solved by regularized least squares.
3. Subtract the predicted bleed, then apply a gentle, floor-limited spectral gain to what the
   linear filter missed (speaker distortion, late reverb, codec noise).
4. Level-match the result to a fixed loudness and catch peaks with a look-ahead limiter that
   adds no delay.

Every step is non-destructive. Callers keep the raw take and get both a level-matched copy
and a cleaned copy, with measurements describing what was done.
"""
from __future__ import annotations

import subprocess
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

RATE = 48000
VOCAL_TARGET_LUFS = -16.0
BEAT_TARGET_LUFS = -20.0
PEAK_CEILING_DB = -1.0
MAX_VOCAL_GAIN_DB = 30.0
PROCESSING_VERSION = 2

# Alignment and echo-path settings.
SEARCH_SECONDS = 0.45
PRE_SAMPLES = 480                 # 10 ms of filter before the direct path
TAPS = 12000                      # 250 ms echo-path filter
EST_SIZE = 65536                  # 1.37 s analysis frames
HOP = 16384                       # 0.34 s between filter updates
NEIGHBOURS = 9                    # +-3 s of context per update
BAND = 16                         # frequency bins per double-talk weight
PASSES = 3                        # least-squares passes (first unweighted)
# Residual suppression settings.
STFT_SIZE = 1024
STFT_HOP = 256
MAX_SUPPRESSION_DB = 12.0
OVERSUBTRACT = 2.0
LEAK_PERCENTILE = 15
LEAK_CAP = .2
MIN_CONFIDENCE = 0.35
MIN_REDUCTION_DB = 3.0


# ---------------------------------------------------------------- audio input and output

def read_audio(path: Path, channels: int) -> np.ndarray:
    """Decode any supported file to float32 samples, shape (frames, channels), at 48 kHz."""
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(path),
         "-ac", str(channels), "-ar", str(RATE), "-f", "f32le", "pipe:1"],
        capture_output=True, timeout=300)
    if result.returncode:
        raise ValueError("Audio processing failed. Check that the audio is valid and try again.")
    return np.frombuffer(result.stdout, dtype="<f4").reshape(-1, channels).astype(np.float32)


def write_wav(path: Path, samples: np.ndarray, channels: int = 2, seed: int = 0) -> None:
    """Write 16-bit PCM with TPDF dither. Mono input is copied to every channel."""
    data = samples if samples.ndim == 2 else np.repeat(samples[:, None], channels, axis=1)
    rng = np.random.default_rng(seed)
    dither = (rng.random(data.shape) - rng.random(data.shape)) / 32768
    pcm = np.clip(np.round((data + dither) * 32767), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as output:
        output.setnchannels(data.shape[1])
        output.setsampwidth(2)
        output.setframerate(RATE)
        output.writeframes(pcm.tobytes())


# ---------------------------------------------------------------- loudness (ITU-R BS.1770-4)

def _k_weighting(bins: int, size: int) -> np.ndarray:
    """Power response of the BS.1770 K-weighting filter at 48 kHz for rfft bins."""
    z = np.exp(-1j * np.pi * np.arange(bins) / (size // 2))
    shelf_b = np.array([1.53512485958697, -2.69169618940638, 1.19839281085285])
    shelf_a = np.array([1.0, -1.69065929318241, 0.73248077421585])
    high_b = np.array([1.0, -2.0, 1.0])
    high_a = np.array([1.0, -1.99004745483398, 0.99007225036621])

    def response(b, a):
        return (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)

    return np.abs(response(shelf_b, shelf_a) * response(high_b, high_a)) ** 2


def integrated_loudness(samples: np.ndarray) -> float:
    """Gated integrated loudness in LUFS. `samples` has shape (frames, channels)."""
    block, step = int(.4 * RATE), int(.1 * RATE)
    if len(samples) < block:
        samples = np.pad(samples, ((0, block - len(samples)), (0, 0)))
    size = 32768
    weight = _k_weighting(size // 2 + 1, size)
    weight[1:-1] *= 2
    starts = np.arange(0, len(samples) - block + 1, step)
    powers = np.empty(len(starts))
    for begin in range(0, len(starts), 256):
        chunk = starts[begin:begin + 256]
        frames = np.stack([samples[s:s + block] for s in chunk])          # (b, block, ch)
        spectrum = np.abs(np.fft.rfft(frames, size, axis=1)) ** 2
        energy = np.einsum("bfc,f->b", spectrum, weight) / size
        powers[begin:begin + len(chunk)] = energy / block
    loud = -0.691 + 10 * np.log10(np.maximum(powers, 1e-12))
    gated = powers[loud > -70]
    if not len(gated):
        return -70.0
    relative = -0.691 + 10 * np.log10(gated.mean()) - 10
    final = gated[(-0.691 + 10 * np.log10(gated)) > relative]
    return float(-0.691 + 10 * np.log10(final.mean())) if len(final) else -70.0


def peak_dbfs(samples: np.ndarray) -> float:
    return float(20 * np.log10(max(float(np.max(np.abs(samples))) if samples.size else 0, 1e-9)))


# ---------------------------------------------------------------- look-ahead limiter

def _window_min(values: np.ndarray, before: int, after: int) -> np.ndarray:
    """Minimum over [i - before, i + after] for every i (van Herk / Gil-Werman, O(n))."""
    width = before + after + 1
    padded = np.concatenate([np.ones(before), values, np.ones(after + width)])
    blocks = len(padded) // width
    grid = padded[:blocks * width].reshape(blocks, width)
    prefix = np.minimum.accumulate(grid, axis=1).ravel()
    suffix = np.minimum.accumulate(grid[:, ::-1], axis=1)[:, ::-1].ravel()
    index = np.arange(len(values))
    return np.minimum(suffix[index], prefix[index + width - 1])


def limit(samples: np.ndarray, ceiling_db: float = PEAK_CEILING_DB - .5) -> tuple[np.ndarray, float]:
    """Keep peaks under the ceiling. Returns the output and the deepest gain reduction in dB.

    The gain curve is computed with look-ahead on the whole signal, so nothing is delayed.
    Every output sample is guaranteed to stay at or below the ceiling."""
    ceiling = 10 ** (ceiling_db / 20)
    level = np.abs(samples) if samples.ndim == 1 else np.max(np.abs(samples), axis=1)
    need = np.minimum(1.0, ceiling / np.maximum(level, 1e-12))
    if need.min() >= 1:
        return samples, 0.0
    ramp, hold = 480, 2400                                   # 10 ms attack, 50 ms hold
    floor = np.concatenate([np.ones(ramp - 1), _window_min(need, hold, ramp - 1)])
    running = np.concatenate([[0.0], np.cumsum(floor)])
    gain = (running[ramp:] - running[:-ramp]) / ramp
    gain = np.minimum(gain, need)
    out = samples * (gain if samples.ndim == 1 else gain[:, None])
    return out.astype(np.float32), float(-20 * np.log10(gain.min()))


# ---------------------------------------------------------------- beat alignment

def _decimate(signal: np.ndarray, factor: int = 6) -> np.ndarray:
    usable = len(signal) // factor * factor
    return signal[:usable].reshape(-1, factor).mean(axis=1)


def find_beat(take: np.ndarray, beat: np.ndarray, nominal: float,
              search: float = SEARCH_SECONDS) -> tuple[float, float]:
    """Locate the beat inside the take near `nominal` seconds.

    Returns (beat position in seconds at take sample 0, confidence 0..1)."""
    rate = RATE // 6
    mic, ref = _decimate(take), _decimate(beat)
    span = int(search * rate)
    chunk = min(len(mic), 6 * rate)
    if chunk < rate:
        return nominal, 0.0
    count = int(min(6, max(1, len(mic) // chunk)))
    begins = np.linspace(0, len(mic) - chunk, count).astype(int)
    total = np.zeros(2 * span + 1)
    for begin in begins:
        segment = mic[begin:begin + chunk]
        start = int(round(nominal * rate)) + begin - span
        window = np.zeros(chunk + 2 * span)
        lo, hi = max(0, start), min(len(ref), start + len(window))
        if hi <= lo:
            continue
        window[lo - start:hi - start] = ref[lo:hi]
        size = 1 << int(np.ceil(np.log2(len(window) + chunk)))
        cross = np.fft.rfft(window, size) * np.conj(np.fft.rfft(segment, size))
        cross /= np.maximum(np.abs(cross), 1e-9)
        total += np.fft.irfft(cross, size)[:2 * span + 1]
    peak = int(np.argmax(total))
    spread = np.median(np.abs(total - np.median(total))) * 1.4826 + 1e-12
    psr = (total[peak] - np.median(total)) / spread
    fine = 0.0
    if 0 < peak < len(total) - 1:
        a, b, c = total[peak - 1:peak + 2]
        fine = .5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) else 0.0
    position = nominal + (peak + fine - span) / rate
    return float(position), float(np.clip((psr - 8) / 16, 0, 1))


# ---------------------------------------------------------------- echo-path estimation

def _aligned_reference(beat: np.ndarray, start: int, length: int) -> np.ndarray:
    """beat[start : start + length] for each channel, zero outside the beat."""
    out = np.zeros((length, beat.shape[1]), np.float32)
    lo, hi = max(0, start), min(len(beat), start + length)
    if hi > lo:
        out[lo - start:hi - start] = beat[lo:hi]
    return out


def _frame(signal: np.ndarray, centre: int, size: int) -> np.ndarray:
    begin = centre - size // 2
    out = np.zeros((size,) + signal.shape[1:], np.float32)
    lo, hi = max(0, begin), min(len(signal), begin + size)
    if hi > lo:
        out[lo - begin:hi - begin] = signal[lo:hi]
    return out


class EchoPath:
    """Time-varying, multichannel speaker-to-microphone filter estimated from the take."""

    def __init__(self, take: np.ndarray, reference: np.ndarray):
        self.take, self.reference = take, reference
        self.channels = reference.shape[1]
        self.window = np.hanning(EST_SIZE + 1)[:-1].astype(np.float32)
        self.centres = np.arange(0, len(take) + HOP, HOP)
        taper = np.ones(TAPS)
        fade = TAPS // 10
        taper[-fade:] = np.hanning(2 * fade)[fade:]
        self.taper = taper

    def _spectra(self, centre: int):
        y = np.fft.rfft(_frame(self.take, centre, EST_SIZE) * self.window)
        x = np.fft.rfft(_frame(self.reference, centre, EST_SIZE) * self.window[:, None], axis=0)
        return x, y                                          # (bins, ch), (bins,)

    def _solve(self, sxx: np.ndarray, sxy: np.ndarray) -> np.ndarray:
        ch = self.channels
        load = 1e-3 * np.real(np.trace(sxx, axis1=1, axis2=2)) / ch + 1e-12
        system = sxx + load[:, None, None] * np.eye(ch)[None]
        solution = np.linalg.solve(system, sxy[..., None])[..., 0]          # (bins, ch)
        impulse = np.fft.irfft(solution, EST_SIZE, axis=0)[:TAPS] * self.taper[:, None]
        return np.fft.rfft(impulse, EST_SIZE, axis=0)

    def filters(self):
        """Yield (frame centre, filter spectrum) in time order.

        Each filter is solved from a window of cross-spectra kept as running sums. Later passes
        weight every frame and frequency band by how well the previous pass explained it with the
        beat, so bands where the voice dominates count less (double-talk protection, iteratively
        reweighted least squares)."""
        count = len(self.centres)
        bins = EST_SIZE // 2 + 1
        bands = -(-bins // BAND)
        weights = np.ones((count, bands), np.float32)
        for final_pass in range(PASSES):
            final = final_pass == PASSES - 1
            ratios = np.ones((count, bands), np.float32)
            cache, sxx, sxy = {}, 0, 0

            def add(index, sign):
                nonlocal sxx, sxy
                if 0 <= index < count:
                    if index not in cache:
                        x, y = self._spectra(self.centres[index])
                        cache[index] = (x, y, np.einsum("fi,fj->fij", np.conj(x), x), np.conj(x) * y[:, None])
                    _, _, pxx, pxy = cache[index]
                    weight = np.repeat(weights[index], BAND)[:bins]
                    sxx = sxx + sign * weight[:, None, None] * pxx
                    sxy = sxy + sign * weight[:, None] * pxy

            for index in range(-NEIGHBOURS, NEIGHBOURS):
                add(index, 1)
            for index in range(count):
                add(index + NEIGHBOURS, 1)
                spectrum = self._solve(sxx, sxy)
                x, y = cache[index][0], cache[index][1]
                error = np.abs(y - np.sum(x * spectrum, axis=1)) ** 2
                power = np.abs(y) ** 2
                pad = bands * BAND - bins
                e_band = np.pad(error, (0, pad)).reshape(bands, BAND).sum(axis=1)
                y_band = np.pad(power, (0, pad)).reshape(bands, BAND).sum(axis=1)
                ratios[index] = e_band / np.maximum(y_band, 1e-20)
                if final:
                    yield self.centres[index], spectrum
                add(index - NEIGHBOURS, -1)
                cache.pop(index - NEIGHBOURS, None)
            weights = (1 / np.clip(ratios, .02, 1)).astype(np.float32)

    def predict(self) -> tuple[np.ndarray, np.ndarray]:
        """Predicted bleed for the whole take, and the filter of the strongest update."""
        echo = np.zeros(len(self.take) + EST_SIZE, np.float32)
        synthesis = np.hanning(2 * HOP + 1)[:-1].astype(np.float32)
        best, best_energy = None, -1.0
        for centre, spectrum in self.filters():
            begin = centre - HOP
            segment = _aligned_reference(self.reference, begin - TAPS, 2 * HOP + TAPS)
            filtered = np.fft.irfft(np.sum(np.fft.rfft(segment, EST_SIZE, axis=0) * spectrum, axis=1),
                                    EST_SIZE)[TAPS:TAPS + 2 * HOP]
            lo = max(0, begin)
            echo[lo:begin + 2 * HOP] += (filtered * synthesis)[lo - begin:]
            energy = float(np.sum(np.abs(spectrum) ** 2))
            if energy > best_energy:
                best, best_energy = spectrum, energy
        return echo[:len(self.take)], np.fft.irfft(best, EST_SIZE, axis=0)[:TAPS]


# ---------------------------------------------------------------- residual suppression

def suppress_residual(take: np.ndarray, echo: np.ndarray) -> np.ndarray:
    """Floor-limited spectral gain on what the linear canceller left behind.

    The leftover bleed in each frequency bin is modelled as a fixed fraction of the predicted
    bleed, spread over neighbouring bins (speaker distortion) and held with an 80 ms decay
    (late reverb). Gain never drops below -12 dB, and it rises quickly at voice onsets."""
    size, hop = STFT_SIZE, STFT_HOP
    window = np.sqrt(np.hanning(size + 1)[:-1])
    length, pad = len(take), size
    r = np.pad(take - echo, (pad, pad + size))
    e = np.pad(echo, (pad, pad + size))
    frames = (length + pad) // hop + 1
    bins = size // 2 + 1
    offsets = np.arange(size)[None]

    def spectra(signal, rows):
        return np.fft.rfft(signal[rows[:, None] * hop + offsets] * window, axis=1)

    def spread(power):
        padded = np.pad(power, ((0, 0), (2, 2)), mode="edge")
        return sum(padded[:, k:k + bins] for k in range(5)) / 5

    sample = np.arange(0, frames, 4)
    ratio, power = [], []
    for begin in range(0, len(sample), 2048):
        rows = sample[begin:begin + 2048]
        ee, rr = np.abs(spectra(e, rows)) ** 2, np.abs(spectra(r, rows)) ** 2
        ratio.append(rr / (ee + 1e-12))
        power.append(ee)
    ratio, power = np.concatenate(ratio), np.concatenate(power)
    loud = power > np.percentile(power, 60, axis=0)[None]
    with np.errstate(all="ignore"):
        leak = np.nanpercentile(np.where(loud, ratio, np.nan), LEAK_PERCENTILE, axis=0)
    leak = np.clip(np.nan_to_num(leak, nan=1e-3), 1e-4, LEAK_CAP)

    floor = 10 ** (-MAX_SUPPRESSION_DB / 20)
    decay = np.exp(-hop / (RATE * .08))
    out = np.zeros(len(r))
    held, smooth = np.zeros(bins), np.ones(bins)
    for first in range(0, frames, 512):
        rows = np.arange(first, min(frames, first + 512))
        R, E = spectra(r, rows), spectra(e, rows)
        estimate = leak[None] * spread(np.abs(E) ** 2)
        mic = np.abs(R) ** 2 + 1e-12
        gains = np.empty((len(rows), bins))
        for row in range(len(rows)):
            held = np.maximum(estimate[row], held * decay)
            raw = np.clip(1 - OVERSUBTRACT * held / mic[row], floor, 1)
            rate = np.where(raw > smooth, .25, .6)
            smooth = rate * smooth + (1 - rate) * raw
            gains[row] = smooth
        gains[:, 1:-1] = (gains[:, :-2] + gains[:, 1:-1] + gains[:, 2:]) / 3
        frames_out = np.fft.irfft(R * gains, size, axis=1) * window
        np.add.at(out, (rows[:, None] * hop + offsets).ravel(), frames_out.ravel())
    norm = np.sum(window ** 2) / hop
    return (out[pad:pad + length] / norm).astype(np.float32)


# ---------------------------------------------------------------- public API

@dataclass
class BleedReport:
    searched: bool = False
    detected: bool = False
    removed: bool = False
    reduction_db: float | None = None
    delay_ms: float | None = None
    confidence: float = 0.0
    beat_position: float | None = None
    references: int = 0


@dataclass
class TakeReport:
    version: int = PROCESSING_VERSION
    raw_lufs: float = -70.0
    raw_peak_dbfs: float = -180.0
    clipped_ratio: float = 0.0
    gain_db: float = 0.0
    limiter_db: float = 0.0
    noise_floor_db: float | None = None
    noise_reduction_db: float = 0.0
    bleed: BleedReport = field(default_factory=BleedReport)

    def as_dict(self) -> dict:
        data = asdict(self)
        for key, value in list(data.items()):
            if isinstance(value, float):
                data[key] = round(value, 3)
        data["bleed"] = {k: round(v, 3) if isinstance(v, float) else v for k, v in data["bleed"].items()}
        return data


Played = tuple[np.ndarray, float]   # (samples, timeline offset in seconds); samples are (frames, channels)


def _timeline(played: list[Played]) -> np.ndarray:
    """Everything that played, summed to mono on the studio timeline (time 0 = sample 0)."""
    end = max(int(round(max(offset, 0) * RATE)) + len(samples) for samples, offset in played)
    mix = np.zeros(end, np.float32)
    for samples, offset in played:
        first = int(round(offset * RATE))
        mono = samples.mean(axis=1)
        lo, hi = max(0, first), min(end, first + len(mono))
        if hi > lo:
            mix[lo:hi] += mono[lo - first:hi - first]
    return mix


def remove_bleed(take: np.ndarray, played: np.ndarray | list[Played],
                 nominal: float) -> tuple[np.ndarray, BleedReport]:
    """Remove everything that played from the loudspeaker from a mono take.

    `played` is the beat as a (frames, channels) array at timeline offset 0, or a list of
    (samples, timeline offset) for every clip that was monitored: the beat and, when overdubbing,
    other vocal takes. Each monitored channel becomes its own reference for the echo-path
    estimate, so earlier vocals are removed along with the beat instead of leaving a ghost."""
    if isinstance(played, np.ndarray):
        played = [(played, 0.0)]
    played = [(samples, offset) for samples, offset in played if len(samples)]
    report = BleedReport(searched=True)
    if not played:
        return take, report
    position, confidence = find_beat(take, _timeline(played), nominal)
    report.confidence = confidence
    if confidence < MIN_CONFIDENCE:
        return take, report
    # The reference runs PRE_SAMPLES ahead of the take, so the direct path lands inside the filter.
    start = int(round(position * RATE)) + PRE_SAMPLES
    reference = np.concatenate(
        [_aligned_reference(samples, start - int(round(offset * RATE)), len(take)) for samples, offset in played],
        axis=1)
    path = EchoPath(take, reference)
    echo, _ = path.predict()
    # PHAT alignment locks onto the direct sound, which is what the artist heard, to a fraction
    # of a millisecond. That is the take's timeline position.
    report.beat_position = position
    report.delay_ms = (position - nominal) * 1000
    report.detected = True
    report.references = reference.shape[1]
    linear = take - echo
    block = RATE // 10
    usable = len(take) // block * block
    if usable:
        mic_power = (take[:usable] ** 2).reshape(-1, block).mean(axis=1)
        echo_power = (echo[:usable] ** 2).reshape(-1, block).mean(axis=1)
        dominant = echo_power > .5 * mic_power
    if not usable or dominant.sum() < 3:
        # Little bleed relative to the voice: subtract it, no residual stage needed.
        report.reduction_db = float(10 * np.log10(np.sum(take ** 2) / max(np.sum(linear ** 2), 1e-12)))
        report.removed = report.reduction_db > .1
        return (linear if report.removed else take), report
    cleaned = suppress_residual(take, echo)
    blocks_in = (take[:usable] ** 2).reshape(-1, block).sum(axis=1)
    blocks_out = (cleaned[:usable] ** 2).reshape(-1, block).sum(axis=1)
    report.reduction_db = float(10 * np.log10(blocks_in[dominant].sum() / max(blocks_out[dominant].sum(), 1e-12)))
    report.removed = report.reduction_db >= MIN_REDUCTION_DB
    return (cleaned if report.removed else take), report


# ---------------------------------------------------------------- stationary noise reduction

NOISE_TRIGGER_DB = -20.0          # act only on clearly noisy takes (floor within 20 dB of speech)
NOISE_MAX_REDUCTION_DB = 10.0


def reduce_noise(take: np.ndarray) -> tuple[np.ndarray, float, float]:
    """Gentle reduction of steady background noise (hiss, hum, fan, room tone).

    The noise spectrum is the 10th-percentile frame power per frequency bin, which follows the
    floor between words. Speech-to-noise is measured first, and nothing is done when the floor is
    already low. Gain never drops more than 10 dB and rises quickly at word onsets.
    Returns (audio, noise floor in dB relative to speech, applied maximum reduction in dB)."""
    size, hop = STFT_SIZE, STFT_HOP
    if len(take) < size * 8:
        return take, -120.0, 0.0
    window = np.sqrt(np.hanning(size + 1)[:-1])
    pad = size
    x = np.pad(take.astype(np.float64), (pad, pad + size))
    frames = (len(take) + pad) // hop + 1
    offsets = np.arange(size)[None]
    rows = np.arange(frames)
    power = np.empty((frames, size // 2 + 1))
    for first in range(0, frames, 2048):
        chunk = rows[first:first + 2048]
        power[chunk] = np.abs(np.fft.rfft(x[chunk[:, None] * hop + offsets] * window, axis=1)) ** 2
    # The 10th percentile of a noise bin's power is -ln(0.9) = 0.105 of its mean (exponential
    # distribution), so it is scaled back up to the mean.
    noise = np.percentile(power, 10, axis=0) / .1054
    level = power.sum(axis=1)
    speech = level[level > np.percentile(level, 70)].mean()
    floor_db = float(10 * np.log10(max(noise.sum(), 1e-20) / max(speech, 1e-20)))
    if floor_db < NOISE_TRIGGER_DB:
        return take, floor_db, 0.0
    floor = 10 ** (-NOISE_MAX_REDUCTION_DB / 20)
    out = np.zeros(len(x))
    smooth = np.ones(len(noise))
    for first in range(0, frames, 512):
        chunk = rows[first:first + 512]
        spectrum = np.fft.rfft(x[chunk[:, None] * hop + offsets] * window, axis=1)
        gains = np.empty(spectrum.shape)
        for row in range(len(chunk)):
            raw = np.clip(1 - 1.5 * noise / (power[chunk[row]] + 1e-20), floor, 1)
            rate = np.where(raw > smooth, .2, .7)
            smooth = rate * smooth + (1 - rate) * raw
            gains[row] = smooth
        gains[:, 1:-1] = (gains[:, :-2] + gains[:, 1:-1] + gains[:, 2:]) / 3
        frames_out = np.fft.irfft(spectrum * gains, size, axis=1) * window
        np.add.at(out, (chunk[:, None] * hop + offsets).ravel(), frames_out.ravel())
    norm = np.sum(window ** 2) / hop
    return (out[pad:pad + len(take)] / norm).astype(np.float32), floor_db, NOISE_MAX_REDUCTION_DB


def level_match(take: np.ndarray, target: float = VOCAL_TARGET_LUFS) -> tuple[np.ndarray, float, float]:
    """Bring a mono take to the vocal loudness target. Returns (audio, gain dB, limiter dB)."""
    loudness = integrated_loudness(np.stack([take, take], axis=1))
    if loudness <= -69:
        return take, 0.0, 0.0
    gain_db = float(np.clip(target - loudness, -20, MAX_VOCAL_GAIN_DB))
    out, reduction = limit(take * 10 ** (gain_db / 20))
    return out, gain_db, reduction


def process_take(source: Path, folder: Path, beat: Path | None, nominal: float,
                 monitored: list[tuple[Path, float]] | None = None) -> dict:
    """Write level.wav, and clean.wav when the take was cleaned, next to the raw take.

    `beat` is the instrumental that played. `monitored` lists any other clips that played from
    the loudspeaker during the take, as (file, timeline offset in seconds).
    level.wav is the raw take at the vocal level. clean.wav has played audio removed and steady
    background noise reduced. Returns file names and measurements for the project state."""
    # Average the channels here: FFmpeg's stereo-to-mono downmix adds 3 dB to identical channels.
    take = read_audio(source, 2).mean(axis=1)
    report = TakeReport(raw_lufs=integrated_loudness(np.stack([take, take], axis=1)),
                        raw_peak_dbfs=peak_dbfs(take),
                        clipped_ratio=float(np.mean(np.abs(take) >= .999)) if take.size else 0.0)
    level, report.gain_db, report.limiter_db = level_match(take)
    write_wav(folder / "level.wav", level)
    files = {"level": "level.wav", "clean": None}
    cleaned = take
    played = ([(read_audio(beat, 2), 0.0)] if beat is not None else []) + \
        [(read_audio(path, 1), offset) for path, offset in (monitored or [])]
    if played and len(take) >= RATE:
        cleaned, report.bleed = remove_bleed(take, played, nominal)
    # Steady-noise reduction only for takes without bleed removal: on cleaned takes the residual
    # stage already handles what is left, and extra reduction dulls the voice (TEST_RESULTS.md).
    denoised = cleaned
    if not report.bleed.removed:
        denoised, report.noise_floor_db, report.noise_reduction_db = reduce_noise(cleaned)
    if report.bleed.removed or report.noise_reduction_db:
        # Loudness is measured again after cleanup, so the cleaned take hits the target too.
        clean, report.gain_db, report.limiter_db = level_match(denoised)
        write_wav(folder / "clean.wav", clean)
        files["clean"] = "clean.wav"
    return {"files": files, "report": report.as_dict()}


def beat_levels(source: Path) -> dict:
    """Loudness of an instrumental and the channel gain that places it at the beat target."""
    beat = read_audio(source, 2)
    loudness = integrated_loudness(beat)
    gain = float(np.clip(10 ** ((BEAT_TARGET_LUFS - loudness) / 20), .05, 1.5)) if loudness > -69 else .62
    return {"loudness": {"integrated_lufs": round(loudness, 2), "peak_dbfs": round(peak_dbfs(beat), 2)},
            "suggested_gain": round(gain, 3)}
