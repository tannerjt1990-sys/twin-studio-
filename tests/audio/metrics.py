"""Measurements for the vocal cleanup tests."""
from __future__ import annotations

import numpy as np

RATE = 48000


def align(reference: np.ndarray, signal: np.ndarray, search: int = 4096) -> np.ndarray:
    """Shift `signal` to line up with `reference` (corrects codec delay)."""
    size = 1 << int(np.ceil(np.log2(len(reference) + len(signal))))
    cross = np.fft.irfft(np.fft.rfft(signal, size) * np.conj(np.fft.rfft(reference, size)), size)
    lags = np.concatenate([cross[:search], cross[-search:]])
    lag = int(np.argmax(np.abs(lags)))
    lag = lag if lag < search else lag - 2 * search
    shifted = np.roll(signal, -lag)
    if lag > 0:
        shifted[-lag:] = 0
    elif lag < 0:
        shifted[:-lag] = 0
    return shifted


def si_sdr(estimate: np.ndarray, reference: np.ndarray) -> float:
    """Scale-invariant signal-to-distortion ratio in dB."""
    scale = np.dot(estimate, reference) / max(np.dot(reference, reference), 1e-12)
    target = scale * reference
    noise = estimate - target
    return float(10 * np.log10(np.sum(target ** 2) / max(np.sum(noise ** 2), 1e-12)))


def vocal_activity(vocal: np.ndarray, block: int = RATE // 50) -> tuple[np.ndarray, np.ndarray]:
    """Sample masks for (voice active, voice silent), with a 100 ms guard around speech."""
    usable = len(vocal) // block * block
    power = (vocal[:usable] ** 2).reshape(-1, block).mean(axis=1)
    level = 10 * np.log10(power + 1e-20)
    active = level > level.max() - 35
    guard = np.convolve(active.astype(float), np.ones(11), "same") > 0
    silent = np.repeat(~guard, block)
    speaking = np.repeat(active, block)
    pad = len(vocal) - usable
    return np.concatenate([speaking, np.zeros(pad, bool)]), np.concatenate([silent, np.zeros(pad, bool)])


def gap_reduction(before: np.ndarray, after: np.ndarray, silent: np.ndarray) -> float:
    """How much quieter the take got where the voice is silent (beat only), dB."""
    return float(10 * np.log10(np.sum(before[silent] ** 2) / max(np.sum(after[silent] ** 2), 1e-20)))


def level_change(after: np.ndarray, vocal: np.ndarray, active: np.ndarray) -> float:
    """Output level relative to the true voice where the voice is active, dB."""
    return float(10 * np.log10(np.sum(after[active] ** 2) / max(np.sum(vocal[active] ** 2), 1e-20)))


def spectral_distortion(after: np.ndarray, vocal: np.ndarray, active: np.ndarray, size: int = 2048) -> float:
    """Mean log-spectral distance (dB) between output and true voice in voice-active frames,
    100 Hz to 10 kHz. Lower is better; it rises when words or tone are damaged."""
    window = np.hanning(size)
    freqs = np.fft.rfftfreq(size, 1 / RATE)
    band = (freqs > 100) & (freqs < 10000)
    distances = []
    for start in range(0, len(vocal) - size, size // 2):
        if active[start:start + size].mean() < .8:
            continue
        a = np.abs(np.fft.rfft(after[start:start + size] * window))[band] ** 2
        v = np.abs(np.fft.rfft(vocal[start:start + size] * window))[band] ** 2
        keep = v > v.max() * 1e-4
        if keep.sum() < 10:
            continue
        diff = 10 * np.log10((a[keep] + 1e-12) / (v[keep] + 1e-12))
        distances.append(np.sqrt(np.mean(diff ** 2)))
    return float(np.mean(distances)) if distances else float("nan")
