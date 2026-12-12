"""Check optional musical measurements and the ACE-Step HTTP request contract."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile

from backend.engines import AccompanimentHints, AudioAnalysisEngine, ExecutiveProducerEngine
from backend.music_analysis import LibrosaAnalysis
from backend.providers import AceArrangement
from tests.production_smoke import write_beat


class RecordedTransport:
    """Protocol fixture. No model inference takes place in this test."""

    def __init__(self, audio: bytes):
        self.audio = audio
        self.payload = None

    def json(self, path, payload):
        if path == "/release_task":
            self.payload = payload
            return {"data": {"task_id": "fixture"}}
        assert path == "/query_result"
        return {"data": [{"status": 1, "result": json.dumps([{"file": "/v1/audio?path=fixture"}])}]}

    def request(self, path):
        assert path == "/v1/audio?path=fixture"
        return io.BytesIO(self.audio)


def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        beat, vocal = root / "beat.wav", root / "vocal.wav"
        write_beat(beat)
        rate = 16000
        t = np.arange(4 * rate) / rate
        soundfile.write(vocal, .22 * np.sin(2 * np.pi * 220 * t), rate)
        music = LibrosaAnalysis()
        timing = music.analyze(beat)
        assert timing and 112 <= timing.bpm <= 128, timing
        assert len(timing.beats) >= 12
        chord = sum(weight * np.sin(2 * np.pi * note * t) for note, weight in
                    [(130.81, .22), (261.63, .13), (329.63, .09), (392, .12)])
        key, margin = music.estimate_key(chord, rate)
        assert key == "C major" and margin > .04, (key, margin)
        profile = music.vocal_profile(vocal)
        assert profile and profile.median_pitch_hz and abs(profile.median_pitch_hz - 220) < 4, profile
        assert profile.voiced_fraction > .8
        analysis = AudioAnalysisEngine().analyze(vocal)
        analysis.vocal_profile = profile
        analysis.instrumental_key = "A minor"
        producer = ExecutiveProducerEngine()
        assert producer.harmony_interval(analysis) == 3
        analysis.instrumental_key = "A major"
        assert producer.harmony_interval(analysis) == 4
        transport = RecordedTransport(beat.read_bytes())
        output = root / "transport-fixture.wav"
        provider = AceArrangement(transport, "configured-model", "configured-language-model")
        provider.generate("Clean", "Test accompaniment", output,
                          hints=AccompanimentHints(bpm=120, key_scale="A Minor", audio_duration=12))
        assert {field: transport.payload[field] for field in ("bpm", "key_scale", "audio_duration")} == {
            "bpm": 120, "key_scale": "A Minor", "audio_duration": 12,
        }
        assert output.read_bytes() == beat.read_bytes()
        print(f"Measured {timing.bpm} BPM and {profile.median_pitch_hz} Hz. Harmony and ACE-Step transport checks passed.")


if __name__ == "__main__":
    main()
