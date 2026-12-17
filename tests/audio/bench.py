"""Run every echo scenario through the cleanup engine and report measurements.

Usage: python -m tests.audio.bench [--samples DIR] [--json FILE]
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np

from backend import vocal_cleanup as V
from tests.audio import fixtures as F
from tests.audio import metrics as M


def evaluate(scenario: F.Scenario) -> tuple[dict, F.Take, np.ndarray]:
    take = F.make_take(scenario)
    started = time.perf_counter()
    cleaned, report = V.remove_bleed(take.mic, take.played, take.nominal)
    seconds = time.perf_counter() - started
    active, silent = M.vocal_activity(take.vocal)
    before, after = M.align(take.vocal, take.mic), M.align(take.vocal, cleaned)
    result = {
        "scenario": scenario.name,
        "removed": report.removed,
        "confidence": round(report.confidence, 2),
        "timing_error_ms": None if report.beat_position is None else round((report.beat_position - take.truth) * 1000, 2),
        "gap_reduction_db": round(M.gap_reduction(take.mic, cleaned, silent), 1),
        "si_sdr_before_db": round(M.si_sdr(before, take.vocal), 1),
        "si_sdr_after_db": round(M.si_sdr(after, take.vocal), 1),
        "voice_level_change_db": round(M.level_change(after, take.vocal, active), 1),
        "spectral_distortion_before_db": round(M.spectral_distortion(before, take.vocal, active), 2),
        "spectral_distortion_after_db": round(M.spectral_distortion(after, take.vocal, active), 2),
        "seconds": round(seconds, 2),
        "realtime_factor": round(seconds / (len(take.mic) / V.RATE), 3),
    }
    return result, take, cleaned


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    results = []
    for index, scenario in enumerate(F.SCENARIOS + F.REAL_SCENARIOS):
        result, take, cleaned = evaluate(scenario)
        results.append(result)
        print(json.dumps(result))
        if args.samples and index in (0, 1, 6, 9, 11, 14):
            args.samples.mkdir(parents=True, exist_ok=True)
            stem = f"{index:02d}"
            V.write_wav(args.samples / f"{stem}-before.wav", take.mic / max(np.abs(take.mic).max(), 1e-9) * .7)
            gain = .7 / max(np.abs(take.mic).max(), 1e-9)
            V.write_wav(args.samples / f"{stem}-after.wav", np.clip(cleaned * gain, -1, 1))
            V.write_wav(args.samples / f"{stem}-voice-only.wav", np.clip(take.vocal * gain, -1, 1))
    if args.json:
        args.json.write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
