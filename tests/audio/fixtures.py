"""Synthetic fixtures for the vocal cleanup engine.

Everything here is generated: a beat synthesized in numpy, a voice from espeak-ng (used only
to make test audio, never shipped), and a phone-speaker simulator that models what a
microphone hears when the beat plays from a loudspeaker. Because every component is known,
the tests can measure exactly how much beat was removed and how much voice survived.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

RATE = 48000
BPM = 90
LINES = [
    "Woke up early with the city on my mind",
    "Every single block got a story I can find",
    "Turn the pressure into diamonds, never fold",
    "Write it down tonight and let the record hold",
    "Keep it moving, keep it honest, keep it real",
    "Every word I put in here is how I feel",
]


def _fft_filter(signal: np.ndarray, response) -> np.ndarray:
    """Zero-phase filtering by an arbitrary magnitude response of frequency (Hz)."""
    size = 1 << int(np.ceil(np.log2(len(signal) + 1)))
    spectrum = np.fft.rfft(signal, size, axis=0)
    gain = response(np.fft.rfftfreq(size, 1 / RATE))
    spectrum *= gain[:, None] if spectrum.ndim == 2 else gain
    return np.fft.irfft(spectrum, size, axis=0)[:len(signal)]


def _envelope(length: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(length) / RATE
    return np.minimum(1, t / max(attack, 1e-4)) * np.exp(-t / decay)


@lru_cache(maxsize=4)
def beat(seconds: float = 40.0, seed: int = 7) -> np.ndarray:
    """A 90 BPM hip-hop style loop with bar-to-bar variation, stereo, mastered loud."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    out = np.zeros((n, 2))
    step = 60 / BPM
    bar = 4 * step
    roots = [55.0, 43.65, 65.41, 49.0]                       # A1 F1 C2 G1
    chords = [[220, 261.6, 329.6], [174.6, 220, 261.6], [261.6, 329.6, 392], [196, 246.9, 293.7]]

    def place(sound, time, pan=0.0, gain=1.0):
        start = int(time * RATE)
        if start >= n:
            return
        end = min(n, start + len(sound))
        left, right = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
        out[start:end, 0] += sound[:end - start] * left * gain * 1.414
        out[start:end, 1] += sound[:end - start] * right * gain * 1.414

    t = np.arange(int(.45 * RATE)) / RATE
    kick = np.sin(2 * np.pi * np.cumsum(45 + 70 * np.exp(-t / .03)) / RATE) * _envelope(len(t), .001, .22)
    t = np.arange(int(.25 * RATE)) / RATE
    snare_noise = _fft_filter(rng.standard_normal(len(t)), lambda f: ((f > 900) & (f < 9000)).astype(float))
    snare = (.7 * snare_noise / np.abs(snare_noise).max() + .5 * np.sin(2 * np.pi * 190 * t)) * _envelope(len(t), .001, .09)
    hat_noise = _fft_filter(rng.standard_normal(int(.08 * RATE)), lambda f: (f > 7000).astype(float))
    hat = hat_noise / np.abs(hat_noise).max() * _envelope(len(hat_noise), .0005, .025)
    open_hat = _fft_filter(rng.standard_normal(int(.3 * RATE)), lambda f: (f > 6000).astype(float))
    open_hat = open_hat / np.abs(open_hat).max() * _envelope(len(open_hat), .001, .12)

    for index in range(int(seconds / bar) + 1):
        start = index * bar
        chord = index % 4
        place(kick, start, gain=.95)
        place(kick, start + 2 * step, gain=.9)
        if index % 2:
            place(kick, start + 2.5 * step, gain=.7)
        place(snare, start + step, pan=.1, gain=.55)
        place(snare, start + 3 * step, pan=.1, gain=.55)
        for eighth in range(8):
            if index % 4 == 3 and eighth == 7:
                place(open_hat, start + eighth * step / 2, pan=.35, gain=.25)
            else:
                place(hat, start + eighth * step / 2, pan=.35, gain=.22 + .06 * (eighth % 2 == 0))
        # 808 bass with a per-bar rhythm.
        pattern = [(0, 1.5), (1.75, .75), (2.5, 1.5)] if index % 2 == 0 else [(0, 1.0), (1.5, 1.0), (3, 1.0)]
        for offset, length in pattern:
            tt = np.arange(int(length * step * RATE)) / RATE
            freq = roots[chord] * (2 if offset == 3 else 1)
            note = np.sin(2 * np.pi * freq * tt) * _envelope(len(tt), .005, .6)
            place(np.tanh(2.2 * note) * .6, start + offset * step, gain=.75)
        # Pad chord, detuned saws, slightly wide.
        tt = np.arange(int(bar * RATE)) / RATE
        for side, detune in ((-.6, .997), (.6, 1.003)):
            pad = sum(2 * ((f * detune * tt) % 1) - 1 for f in chords[chord]) / 3
            pad = _fft_filter(pad, lambda f: 1 / (1 + (f / 1800) ** 4))
            place(pad * np.minimum(1, tt / .3) * np.minimum(1, (bar - tt) / .2), start, pan=side, gain=.11)
        # Pluck arpeggio, different order each bar.
        order = rng.permutation(6)
        for k, pick in enumerate(order[:6]):
            freq = chords[chord][pick % 3] * (2 if pick > 2 else 1) * 2
            tt = np.arange(int(.35 * RATE)) / RATE
            pluck = np.sign(np.sin(2 * np.pi * freq * tt)) * _envelope(len(tt), .002, .09)
            pluck = _fft_filter(pluck, lambda f: 1 / (1 + (f / 3500) ** 2))
            place(pluck, start + k * bar / 6, pan=-.4, gain=.07)

    out = np.tanh(1.4 * out / np.abs(out).max()) / np.tanh(1.4)
    return (out * 10 ** (-1.2 / 20)).astype(np.float32)


@lru_cache(maxsize=4)
def voice(seconds: float = 24.0, variant: str = "en-us+m3", gap: float = .9) -> np.ndarray:
    """Spoken lines from espeak-ng with gaps between them, mono, peak -6 dBFS."""
    if not shutil.which("espeak-ng"):
        raise RuntimeError("espeak-ng is required to generate the test voice.")
    pieces, total = [], 0.0
    with tempfile.TemporaryDirectory() as folder:
        index = 0
        while total < seconds:
            line = LINES[index % len(LINES)]
            raw = Path(folder) / f"{index}.wav"
            subprocess.run(["espeak-ng", "-v", variant, "-s", "165", "-p", str(40 + 10 * (index % 3)),
                            "-w", str(raw), line], check=True, capture_output=True)
            pcm = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(raw), "-ac", "1",
                                  "-ar", str(RATE), "-f", "f32le", "pipe:1"], check=True, capture_output=True).stdout
            speech = np.frombuffer(pcm, "<f4").astype(np.float64)
            pieces += [speech, np.zeros(int(gap * RATE))]
            total += len(speech) / RATE + gap
            index += 1
    signal = np.concatenate(pieces)[:int(seconds * RATE)]
    return (signal / np.abs(signal).max() * .5).astype(np.float32)


JFK_SHA256 = "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e"
JFK_URL = ("https://raw.githubusercontent.com/ggml-org/whisper.cpp/"
           "b0a11594aec50892a02cd8d129eee2dfe93a8bb8/samples/jfk.wav")


@lru_cache(maxsize=2)
def real_voice(seconds: float = 24.0) -> np.ndarray:
    """A real recorded voice: JFK's 1961 inaugural address excerpt (US public domain, 16 kHz),
    the same file the CI downloads. Two passes with a pause, resampled to 48 kHz, peak -6 dBFS.
    Set TWNN_REAL_VOICE to a local copy, or the file is downloaded and checked by hash."""
    import hashlib
    import os
    import urllib.request
    path = Path(os.getenv("TWNN_REAL_VOICE", Path(tempfile.gettempdir()) / "twnn-jfk.wav"))
    if not path.is_file():
        urllib.request.urlretrieve(JFK_URL, path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != JFK_SHA256:
        raise RuntimeError("The real voice fixture does not match its published hash.")
    pcm = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path), "-ac", "1",
                          "-ar", str(RATE), "-f", "f32le", "pipe:1"], check=True, capture_output=True).stdout
    speech = np.frombuffer(pcm, "<f4").astype(np.float64)
    signal = np.concatenate([speech, np.zeros(int(1.2 * RATE)), speech * .8])
    signal = np.pad(signal, (0, max(0, int(seconds * RATE) - len(signal))))[:int(seconds * RATE)]
    return (signal / np.abs(signal).max() * .5).astype(np.float32)


def room_response(rt60: float, direct_s: float, seed: int, drr_db: float = 12.0) -> np.ndarray:
    """Direct path, a few early reflections and an exponential tail."""
    rng = np.random.default_rng(seed)
    length = int(min(.6, 1.2 * rt60) * RATE)
    ir = np.zeros(length)
    direct = int(direct_s * RATE)
    ir[direct] = 1.0
    for _ in range(6):
        ir[direct + int(rng.uniform(.002, .02) * RATE)] += rng.uniform(-.35, .35)
    t = np.arange(length) / RATE
    tail = rng.standard_normal(length) * np.exp(-6.9 * t / rt60) * (t > direct_s + .003)
    tail_energy = np.sum(tail ** 2)
    if tail_energy:
        tail *= np.sqrt(10 ** (-drr_db / 10) / tail_energy)
    return ir + tail


def _convolve(signal: np.ndarray, ir: np.ndarray) -> np.ndarray:
    size = 1 << int(np.ceil(np.log2(len(signal) + len(ir))))
    return np.fft.irfft(np.fft.rfft(signal, size) * np.fft.rfft(ir, size), size)[:len(signal)]


def _speaker(signal: np.ndarray, distortion: float) -> np.ndarray:
    """Small phone speaker: weak below ~400 Hz, rolled off at the top, optional overdrive."""
    shaped = _fft_filter(signal, lambda f: (f / 400) ** 2 / (1 + (f / 400) ** 2) / np.sqrt(1 + (f / 14000) ** 4))
    if distortion > 0:
        drive = 1 + 4 * distortion
        shaped = np.tanh(drive * shaped) / drive
    return shaped


def aac_roundtrip(signal: np.ndarray, bitrate: str = "128k") -> np.ndarray:
    """Encode to AAC in MP4 like iPhone MediaRecorder, then decode."""
    with tempfile.TemporaryDirectory() as folder:
        source, encoded = Path(folder) / "in.f32", Path(folder) / "take.m4a"
        source.write_bytes(signal.astype("<f4").tobytes())
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "f32le", "-ar", str(RATE), "-ac", "1",
                        "-i", str(source), "-c:a", "aac", "-b:a", bitrate, str(encoded)], check=True)
        pcm = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(encoded), "-ac", "1",
                              "-ar", str(RATE), "-f", "f32le", "pipe:1"], check=True, capture_output=True).stdout
    decoded = np.frombuffer(pcm, "<f4").astype(np.float32)
    out = np.zeros(len(signal), np.float32)
    out[:min(len(out), len(decoded))] = decoded[:len(out)]
    return out


@dataclass(frozen=True)
class Scenario:
    name: str
    latency: float = .12            # beat scheduled -> heard at the microphone, seconds
    rt60: float = .3
    beat_db: float = 6.0            # bleed level relative to the voice, dB (active parts)
    distortion: float = 0.0
    moving: bool = False            # echo path changes during the take
    codec: bool = True
    phone_aec: bool = False         # the phone's own echo canceller already removed most bleed
    headphones: bool = False        # no bleed at all
    voice_variant: str = "en-us+m3"  # "real" uses the recorded JFK voice
    overdub_db: float | None = None  # an earlier vocal also plays from the speaker, dB re new voice
    noise_db: float | None = None    # room noise re the voice (active parts); None = mic noise only
    nominal_error: float = .06      # UI estimate error, seconds
    start: float = 6.0              # beat position when recording starts, seconds
    seed: int = 1


@dataclass
class Take:
    mic: np.ndarray                 # what the phone recorded
    vocal: np.ndarray               # the voice alone, as the microphone heard it
    bleed: np.ndarray               # the beat alone, as the microphone heard it
    beat: np.ndarray                # the beat file (stereo)
    truth: float                    # correct beat position at take sample 0, seconds
    nominal: float                  # what the UI would estimate
    played: list                    # (samples, timeline offset) for everything that played
    noise: np.ndarray | None = None # added room noise alone


def _active_rms(signal: np.ndarray) -> float:
    block = RATE // 20
    usable = len(signal) // block * block
    power = (signal[:usable] ** 2).reshape(-1, block).mean(axis=1)
    loud = power > power.max() * 10 ** (-30 / 10)
    return float(np.sqrt(power[loud].mean()))


def make_take(s: Scenario, seconds: float = 24.0) -> Take:
    rng = np.random.default_rng(s.seed)
    music = beat()
    vocal = (real_voice(seconds) if s.voice_variant == "real" else voice(seconds, s.voice_variant)).astype(np.float64)
    vocal *= 10 ** (-24 / 20) / _active_rms(vocal)                     # raw phone level, quiet
    n = len(vocal)
    direct = (.0006, .0004)                                             # bottom and top speaker
    bleed = np.zeros(n)
    played = [(music, 0.0)]
    old_offset = s.start - 3.0                                          # earlier take starts 3 s before
    old = voice(seconds + 6, "en-us+f3" if s.voice_variant != "en-us+f3" else "en-us+m3").astype(np.float64)
    if s.overdub_db is not None:
        played.append((old.astype(np.float32)[:, None], old_offset))
    if not s.headphones:
        delay = int(round((s.latency) * RATE))
        segment = np.zeros((n, 2))
        first = int(s.start * RATE) - delay
        lo, hi = max(0, first), min(len(music), first + n)
        segment[lo - first:hi - first] = music[lo:hi]
        for channel in range(2):
            speaker = _speaker(segment[:, channel], s.distortion)
            ir_a = room_response(s.rt60, direct[channel], s.seed * 10 + channel)
            path = _convolve(speaker, ir_a) * (1.0 if channel == 0 else .55)
            if s.moving:
                ir_b = room_response(s.rt60 * 1.2, direct[channel] + .0002, s.seed * 10 + channel + 5) * .8
                moved = _convolve(speaker, ir_b) * (1.0 if channel == 0 else .55)
                fade = np.clip((np.arange(n) / n - .35) / .3, 0, 1)
                path = path * (1 - fade) + moved * fade
            bleed += path
        bleed *= _active_rms(vocal) * 10 ** (s.beat_db / 20) / max(_active_rms(bleed), 1e-12)
        if s.overdub_db is not None:
            heard = np.zeros(n)
            begin = first - int(old_offset * RATE)
            lo, hi = max(0, begin), min(len(old), begin + n)
            heard[lo - begin:hi - begin] = old[lo:hi]
            ghost = _convolve(_speaker(heard, s.distortion), room_response(s.rt60, direct[0], s.seed * 10 + 7))
            bleed += ghost * _active_rms(vocal) * 10 ** (s.overdub_db / 20) / max(_active_rms(ghost), 1e-12)
        if s.phone_aec:
            residual = np.tanh(3 * bleed / np.abs(bleed).max()) * np.abs(bleed).max() / 3
            bleed = residual * 10 ** (-22 / 20)
    noise = rng.standard_normal(n) * 10 ** (-66 / 20)
    room = None
    if s.noise_db is not None:
        # Steady room noise: pink-ish hiss plus a 60 Hz hum and its harmonics.
        hiss = _fft_filter(rng.standard_normal(n), lambda f: 1 / np.sqrt(np.maximum(f, 20) / 20))
        t = np.arange(n) / RATE
        hum = sum(np.sin(2 * np.pi * 60 * k * t) / k for k in (1, 2, 3))
        room = hiss / np.std(hiss) + .3 * hum / np.std(hum)
        room *= _active_rms(vocal) * 10 ** (s.noise_db / 20) / np.std(room)
        noise = noise + room
    mic = vocal + bleed + noise
    if s.codec:
        mic = aac_roundtrip(mic)
    truth = s.start - s.latency - direct[0]
    return Take(mic=np.asarray(mic, np.float32), vocal=vocal.astype(np.float32), bleed=bleed.astype(np.float32),
                beat=music, truth=truth, nominal=truth + s.nominal_error, played=played,
                noise=None if room is None else room.astype(np.float32))


SCENARIOS = [
    Scenario("baseline: beat 6 dB over voice, 120 ms latency"),
    Scenario("loud beat: 12 dB over voice", beat_db=12),
    Scenario("quiet beat: 6 dB under voice", beat_db=-6),
    Scenario("long latency: 300 ms (Bluetooth-like)", latency=.3, nominal_error=-.12),
    Scenario("short latency: 40 ms", latency=.04),
    Scenario("reverberant room: RT60 0.6 s", rt60=.6),
    Scenario("speaker distortion", distortion=.6, beat_db=9),
    Scenario("phone moves during take", moving=True),
    Scenario("female voice", voice_variant="en-us+f3"),
    Scenario("phone echo canceller already on", phone_aec=True),
    Scenario("headphones: no bleed", headphones=True),
]

REAL_SCENARIOS = [
    Scenario("real voice: beat 6 dB over voice", voice_variant="real"),
    Scenario("real voice: loud beat 12 dB over voice", voice_variant="real", beat_db=12),
    Scenario("real voice: speaker distortion", voice_variant="real", distortion=.6, beat_db=9),
    Scenario("real voice: overdub, earlier vocal leaks too", voice_variant="real", overdub_db=0),
    Scenario("real voice: noisy room (noise 30 dB under voice)", voice_variant="real", noise_db=-30, beat_db=0),
    Scenario("real voice: headphones, quiet room", voice_variant="real", headphones=True),
]
