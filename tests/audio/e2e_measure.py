"""End-to-end measurements through the real studio API with a real recorded voice.

A speaker-mode take (JFK public-domain speech plus simulated loudspeaker leakage of the beat,
AAC-encoded like iPhone MediaRecorder) is uploaded twice: once marked as a speaker take, so the
engine cleans it, and once marked as a headphone take, so it is only level-matched. Both are
produced, exported and measured.

Usage: python -m tests.audio.e2e_measure --output DIR
"""
from __future__ import annotations

import argparse
import importlib
import io
import json
import os
import re
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

from backend import vocal_cleanup as V
from tests.audio import fixtures as F
from tests.audio import metrics as M

RATE = V.RATE


def wav_bytes(samples: np.ndarray) -> bytes:
    data = samples if samples.ndim == 2 else np.repeat(samples[:, None], 2, 1)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(2), out.setsampwidth(2), out.setframerate(RATE)
        out.writeframes((np.clip(data, -1, 1) * 32767).astype("<i2").tobytes())
    return buffer.getvalue()


def ebur128(path: Path) -> dict:
    run = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-xerror", "-i", str(path), "-af",
                          "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    summary = run.stderr[run.stderr.rfind("Summary:"):]
    integrated = float(re.search(r"I:\s+(-?[\d.]+) LUFS", summary)[1])
    peak = float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)[1])
    return {"decodes": run.returncode == 0, "integrated_lufs": integrated, "true_peak_dbtp": peak}


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_name,sample_rate,channels,bits_per_raw_sample,bit_rate:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    stream = data["streams"][0]
    return {"codec": stream["codec_name"], "sample_rate": int(stream["sample_rate"]),
            "channels": stream["channels"], "bits": stream.get("bits_per_raw_sample"),
            "bit_rate": stream.get("bit_rate"), "duration": float(data["format"]["duration"])}


def produce(client, take, monitor: str, style: str = "Clean") -> dict:
    pid = client.post("/api/projects", json={"title": f"E2E {monitor}"}).json()["id"]
    client.post(f"/api/projects/{pid}/source/instrumental",
                files={"file": ("beat.wav", wav_bytes(take.beat), "audio/wav")})
    lane = client.post(f"/api/projects/{pid}/tracks", json={"label": "Verse 1"}).json()["lanes"][-1]["id"]
    # The AAC take as the phone would upload it.
    with tempfile.TemporaryDirectory() as folder:
        raw = Path(folder) / "take.wav"
        V.write_wav(raw, take.mic)
        m4a = Path(folder) / "take.m4a"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(raw), "-ac", "1", "-c:a", "aac",
                        "-b:a", "128k", str(m4a)], check=True)
        state = client.post(f"/api/projects/{pid}/source/{lane}",
                            data={"offset": str(take.nominal), "monitor": monitor,
                                  "beat_position": str(take.nominal - .04)},
                            files={"file": ("Microphone Take.m4a", m4a.read_bytes(), "audio/mp4")}).json()
    produced = client.post(f"/api/projects/{pid}/produce", json={"style": style}).json()
    return {"project": pid, "lane": lane, "source": state["sources"][lane], "state": produced}


def fetch(client, url: str, target: Path) -> Path:
    target.write_bytes(client.get(url + ("&" if "?" in url else "?") + "download=true").content)
    return target


def balance(client, result: dict, folder: Path) -> float:
    """Vocal stem loudness minus instrumental stem loudness, each at its mix gain (dB)."""
    state, lane = result["state"], result["lane"]
    gains = {c["track"]: c["gain"] for c in state["active"]["channels"]}
    level = {}
    for track in (lane, "instrumental"):
        audio = V.read_audio(fetch(client, state["tracks"][track]["url"], folder / f"stem-{track}.wav"), 2)
        if track == "instrumental":
            start = int(state["tracks"][lane]["offset"] * RATE)
            audio = audio[max(0, start):max(0, start) + int(state["tracks"][lane]["duration"] * RATE)]
        level[track] = V.integrated_loudness(audio * gains[track])
    return level[lane] - level["instrumental"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as data:
        os.environ["TWNN_DATA"] = data
        from fastapi.testclient import TestClient
        import backend.app as app_module
        client = TestClient(importlib.reload(app_module).app)
        take = F.make_take(F.REAL_SCENARIOS[0])
        report = {"scenario": F.REAL_SCENARIOS[0].name, "truth_offset_s": round(take.truth, 4)}
        for monitor, label in (("speaker", "cleaned"), ("headphones", "uncleaned")):
            result = produce(client, take, monitor)
            folder = args.output / label
            folder.mkdir(exist_ok=True)
            source, active = result["source"], result["state"]["active"]
            wav = fetch(client, active["master"]["url"], folder / "master.wav")
            mp3 = fetch(client, active["mp3"], folder / "master.mp3")
            vocal = V.read_audio(fetch(client, source["url"], folder / "vocal-take.wav"), 2).mean(axis=1)
            wav_info, mp3_info = probe(wav), probe(mp3)
            wav_pcm, mp3_pcm = V.read_audio(wav, 2), V.read_audio(mp3, 2)
            n = min(len(wav_pcm), len(mp3_pcm))
            aligned = M.align(wav_pcm[:n, 0], mp3_pcm[:n, 0])
            active_mask, silent_mask = M.vocal_activity(take.vocal)
            raw = V.read_audio(fetch(client, source["raw_url"], folder / "raw-take.wav"), 2).mean(axis=1)
            k = min(len(raw), len(vocal), len(take.vocal))
            # Undo the stored level match so the take is compared at the level it was recorded.
            vocal = vocal * 10 ** (-source["processing"]["gain_db"] / 20)
            report[label] = {
                "sync": source["sync"],
                "sync_error_ms": round((source["offset"] - take.truth) * 1000, 2),
                "processing": source["processing"],
                "take_beat_reduction_in_gaps_db": round(M.gap_reduction(raw[:k], vocal[:k], silent_mask[:k]), 1),
                "take_si_sdr_db": {"raw": round(M.si_sdr(M.align(take.vocal[:k], raw[:k]), take.vocal[:k]), 1),
                                   "played_file": round(M.si_sdr(M.align(take.vocal[:k], vocal[:k]), take.vocal[:k]), 1)},
                "take_spectral_distortion_db": round(M.spectral_distortion(M.align(take.vocal[:k], vocal[:k]), take.vocal[:k], active_mask[:k]), 2),
                "vocal_over_beat_db": round(balance(client, result, folder), 1),
                "master": ebur128(wav) | {"stored_quality": active.get("quality")},
                "mp3": ebur128(mp3),
                "wav_format": wav_info, "mp3_format": mp3_info,
                "duration_match_ms": round(abs(wav_info["duration"] - mp3_info["duration"]) * 1000, 1),
                "mp3_vs_wav_correlation": round(float(np.corrcoef(wav_pcm[:n, 0], aligned)[0, 1]), 4),
                "master_finite": bool(np.isfinite(wav_pcm).all()),
                "master_sample_peak_dbfs": round(V.peak_dbfs(wav_pcm), 2),
            }
        V.write_wav(args.output / "voice-alone.wav", take.vocal / np.abs(take.vocal).max() * .7)
        (args.output / "e2e.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
