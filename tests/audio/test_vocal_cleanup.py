"""Audio engine tests: loudness, limiter, level matching, bleed removal, sync, API hook.

Run: python -m pytest tests/audio -q   (needs ffmpeg and espeak-ng; httpx for the API test)
"""
from __future__ import annotations

import io
import json
import re
import subprocess
import wave

import numpy as np
import pytest

from backend import vocal_cleanup as V
from tests.audio import fixtures as F
from tests.audio import metrics as M

RATE = V.RATE


def ffmpeg_loudness(path) -> float:
    run = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-af",
                          "loudnorm=print_format=json", "-f", "null", "-"], capture_output=True, text=True)
    return float(re.search(r'"input_i"\s*:\s*"([^"]+)"', run.stderr)[1])


def test_loudness_matches_ffmpeg(tmp_path):
    rng = np.random.default_rng(3)
    signal = np.stack([rng.standard_normal(RATE * 6) * .05, rng.standard_normal(RATE * 6) * .02], axis=1)
    path = tmp_path / "noise.wav"
    V.write_wav(path, signal.astype(np.float32))
    assert abs(V.integrated_loudness(V.read_audio(path, 2)) - ffmpeg_loudness(path)) < .5


def test_limiter_keeps_ceiling_without_delay():
    t = np.arange(RATE) / RATE
    signal = (np.sin(2 * np.pi * 220 * t) * .3).astype(np.float32)
    signal[RATE // 2:RATE // 2 + 200] *= 4                     # 1.2 peak burst
    out, reduction = V.limit(signal)
    assert np.abs(out).max() <= 10 ** ((V.PEAK_CEILING_DB - .5) / 20) + 1e-6
    assert reduction > 0
    # Untouched far from the burst, and not shifted in time.
    assert np.allclose(out[:RATE // 4], signal[:RATE // 4])


def test_level_match_brings_quiet_take_to_target():
    take = F.voice(12.0) * 10 ** (-20 / 20)
    out, gain, _ = V.level_match(take.astype(np.float32))
    loudness = V.integrated_loudness(np.stack([out, out], axis=1))
    assert abs(loudness - V.VOCAL_TARGET_LUFS) < 1.0
    assert gain > 10
    assert np.abs(out).max() <= 10 ** (V.PEAK_CEILING_DB / 20)


SPEAKER_CASES = [F.SCENARIOS[i] for i in (0, 1, 3, 4, 6, 7, 8)]


@pytest.mark.parametrize("scenario", SPEAKER_CASES, ids=lambda s: s.name.split(":")[0])
def test_bleed_removed_and_voice_kept(scenario):
    take = F.make_take(scenario)
    cleaned, report = V.remove_bleed(take.mic, take.beat, take.nominal)
    active, silent = M.vocal_activity(take.vocal)
    before, after = M.align(take.vocal, take.mic), M.align(take.vocal, cleaned)
    assert report.removed
    assert abs(report.beat_position - take.truth) * 1000 < 2.0          # sync within 2 ms
    assert M.gap_reduction(take.mic, cleaned, silent) > 12.0             # beat down >12 dB in gaps
    assert M.si_sdr(after, take.vocal) - M.si_sdr(before, take.vocal) > 8.0
    assert abs(M.level_change(after, take.vocal, active)) < 2.0          # words not removed
    assert M.spectral_distortion(after, take.vocal, active) < M.spectral_distortion(before, take.vocal, active)


def test_quiet_bleed_does_not_damage_voice():
    take = F.make_take(F.SCENARIOS[2])
    cleaned, report = V.remove_bleed(take.mic, take.beat, take.nominal)
    active, _ = M.vocal_activity(take.vocal)
    before, after = M.align(take.vocal, take.mic), M.align(take.vocal, cleaned)
    assert M.si_sdr(after, take.vocal) >= M.si_sdr(before, take.vocal)
    assert abs(M.level_change(after, take.vocal, active)) < 2.0


def test_phone_echo_canceller_case_keeps_sync_and_voice():
    take = F.make_take(F.SCENARIOS[9])
    cleaned, report = V.remove_bleed(take.mic, take.beat, take.nominal)
    before, after = M.align(take.vocal, take.mic), M.align(take.vocal, cleaned)
    assert report.detected and abs(report.beat_position - take.truth) * 1000 < 2.0
    assert M.si_sdr(after, take.vocal) >= M.si_sdr(before, take.vocal) - .5


def test_headphone_take_is_left_alone():
    take = F.make_take(F.SCENARIOS[10])
    cleaned, report = V.remove_bleed(take.mic, take.beat, take.nominal)
    assert not report.detected and not report.removed
    assert np.array_equal(cleaned, take.mic)


def test_process_take_writes_safe_files_and_keeps_raw(tmp_path):
    take = F.make_take(F.SCENARIOS[0])
    raw, beat = tmp_path / "source.wav", tmp_path / "beat.wav"
    V.write_wav(raw, take.mic)
    V.write_wav(beat, take.beat)
    before = raw.read_bytes()
    result = V.process_take(raw, tmp_path, beat, take.nominal)
    assert raw.read_bytes() == before
    assert result["files"] == {"level": "level.wav", "clean": "clean.wav"}
    for name in ("level.wav", "clean.wav"):
        audio = V.read_audio(tmp_path / name, 2)
        assert V.peak_dbfs(audio) <= V.PEAK_CEILING_DB + .05
    assert abs(V.integrated_loudness(V.read_audio(tmp_path / "clean.wav", 2)) - V.VOCAL_TARGET_LUFS) < 1.0
    report = result["report"]
    assert report["bleed"]["removed"]
    assert report["raw_peak_dbfs"] <= 0 and report["clipped_ratio"] < .01
    json.dumps(report)


def test_upload_hook_returns_contract_fields(tmp_path, monkeypatch):
    pytest.importorskip("httpx")
    monkeypatch.setenv("TWNN_DATA", str(tmp_path / "data"))
    from fastapi.testclient import TestClient
    import importlib
    import backend.app as app_module
    app_module = importlib.reload(app_module)
    client = TestClient(app_module.app)
    take = F.make_take(F.SCENARIOS[0])

    def wav_bytes(samples):
        buffer = io.BytesIO()
        data = samples if samples.ndim == 2 else np.repeat(samples[:, None], 2, 1)
        with wave.open(buffer, "wb") as out:
            out.setnchannels(2), out.setsampwidth(2), out.setframerate(RATE)
            out.writeframes((np.clip(data, -1, 1) * 32767).astype("<i2").tobytes())
        return buffer.getvalue()

    project = client.post("/api/projects", json={"title": "Test"}).json()
    pid = project["id"]
    state = client.post(f"/api/projects/{pid}/source/instrumental",
                        files={"file": ("beat.wav", wav_bytes(take.beat), "audio/wav")}).json()
    assert 0 < state["sources"]["instrumental"]["suggested_gain"] < 1.5
    lane = client.post(f"/api/projects/{pid}/tracks", json={"label": "Verse 1"}).json()["lanes"][0]["id"]
    state = client.post(f"/api/projects/{pid}/source/{lane}",
                        data={"offset": str(take.nominal), "monitor": "speaker"},
                        files={"file": ("take.wav", wav_bytes(take.mic), "audio/wav")}).json()
    vocal = state["sources"][lane]
    assert vocal["url"].endswith("/clean.wav") and vocal["raw_url"].endswith("/source.wav")
    assert vocal["processing"]["bleed"]["removed"]
    assert vocal["sync"]["method"] == "measured"
    assert abs(vocal["offset"] - take.truth) < .003
    for key in ("url", "raw_url", "level_url", "clean_url"):
        assert client.get(vocal[key]).status_code == 200
    # Overdub in speaker mode: the first take also played, so it is a reference too.
    lane2 = client.post(f"/api/projects/{pid}/tracks", json={"label": "Hook"}).json()["lanes"][-1]["id"]
    state = client.post(f"/api/projects/{pid}/source/{lane2}",
                        data={"offset": str(take.nominal), "monitor": "speaker", "monitor_tracks": f"{lane},bogus"},
                        files={"file": ("take2.wav", wav_bytes(take.mic), "audio/wav")}).json()
    assert state["sources"][lane2]["processing"]["bleed"]["references"] == 3
    # Headphone takes skip the bleed search and keep the UI's offset.
    state = client.post(f"/api/projects/{pid}/source/{lane}", data={"offset": "1.5", "monitor": "headphones"},
                        files={"file": ("take.wav", wav_bytes(take.vocal), "audio/wav")}).json()
    vocal = state["sources"][lane]
    assert vocal["url"].endswith("/level.wav") and vocal["clean_url"] is None
    assert vocal["sync"]["method"] == "estimated" and vocal["offset"] == 1.5
    assert not vocal["processing"]["bleed"]["searched"]
    produced = client.post(f"/api/projects/{pid}/produce", json={"style": "Clean"}).json()
    gains = {c["track"]: c["gain"] for c in produced["active"]["channels"]}
    assert gains["instrumental"] == state["sources"]["instrumental"]["suggested_gain"]


REAL_SPEAKER = [s for s in F.REAL_SCENARIOS if not s.headphones and s.overdub_db is None and s.noise_db is None]


@pytest.mark.parametrize("scenario", REAL_SPEAKER, ids=lambda s: s.name.split(":")[1].strip())
def test_real_voice_bleed_removed(scenario):
    take = F.make_take(scenario)
    cleaned, report = V.remove_bleed(take.mic, take.played, take.nominal)
    active, silent = M.vocal_activity(take.vocal)
    before, after = M.align(take.vocal, take.mic), M.align(take.vocal, cleaned)
    assert report.removed and abs(report.beat_position - take.truth) * 1000 < 2.0
    assert M.gap_reduction(take.mic, cleaned, silent) > 14.0
    assert M.si_sdr(after, take.vocal) - M.si_sdr(before, take.vocal) > 10.0
    assert abs(M.level_change(after, take.vocal, active)) < 2.0


def test_overdub_ghost_removed_when_all_played_audio_is_known():
    take = F.make_take(next(s for s in F.REAL_SCENARIOS if s.overdub_db is not None))
    beat_only, _ = V.remove_bleed(take.mic, take.beat, take.nominal)
    everything, report = V.remove_bleed(take.mic, take.played, take.nominal)
    active, silent = M.vocal_activity(take.vocal)
    score = lambda audio: M.si_sdr(M.align(take.vocal, audio), take.vocal)
    assert report.references == 3                                   # beat L, beat R, earlier vocal
    assert score(everything) - score(beat_only) > 5.0               # the ghost is gone
    assert M.gap_reduction(take.mic, everything, silent) > 15.0
    assert abs(report.beat_position - take.truth) * 1000 < 2.0


def test_noise_reduction_only_on_noisy_takes():
    quiet = F.make_take(F.Scenario("quiet", voice_variant="real", headphones=True))
    out, floor, applied = V.reduce_noise(quiet.mic)
    assert applied == 0 and np.array_equal(out, quiet.mic)
    noisy = F.make_take(F.Scenario("noisy", voice_variant="real", headphones=True, noise_db=-15))
    out, floor, applied = V.reduce_noise(noisy.mic)
    active, silent = M.vocal_activity(noisy.vocal)
    before, after = M.align(noisy.vocal, noisy.mic), M.align(noisy.vocal, out)
    assert applied > 0 and floor > V.NOISE_TRIGGER_DB
    assert M.si_sdr(after, noisy.vocal) - M.si_sdr(before, noisy.vocal) > 2.0
    assert M.spectral_distortion(after, noisy.vocal, active) < M.spectral_distortion(before, noisy.vocal, active)
    assert abs(M.level_change(after, noisy.vocal, active)) < 1.0
