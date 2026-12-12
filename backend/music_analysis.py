"""Optional Librosa analysis for instrumentals and recorded vocals."""
from pathlib import Path

from pydantic import BaseModel, Field


class MusicProfile(BaseModel):
    bpm: float = Field(ge=40, le=240)
    beats: list[float]
    key: str | None = None
    key_margin: float | None = None


class VocalProfile(BaseModel):
    median_pitch_hz: float | None = None
    voiced_fraction: float = Field(ge=0, le=1)
    analyzed_seconds: float


class LibrosaAnalysis:
    def analyze(self, source: Path) -> MusicProfile | None:
        import librosa

        samples, rate = librosa.load(source, sr=22050, mono=True, duration=90)
        if len(samples) < rate * 3:
            return None
        tempo, frames = librosa.beat.beat_track(y=samples, sr=rate, trim=False)
        if len(frames) < 5:
            return None
        bpm = float(tempo[0])
        if not 40 <= bpm <= 240:
            return None
        beats = librosa.frames_to_time(frames, sr=rate)
        key, margin = self.estimate_key(samples, rate)
        return MusicProfile(bpm=round(bpm, 1), beats=[round(float(t), 3) for t in beats],
                            key=key, key_margin=margin)

    @staticmethod
    def estimate_key(samples, rate: int) -> tuple[str | None, float | None]:
        import librosa
        import numpy as np

        harmonic = librosa.effects.harmonic(samples)
        if np.sqrt(np.mean(harmonic ** 2)) < .003:
            return None, None
        chroma = librosa.feature.chroma_stft(y=harmonic, sr=rate, tuning=0).mean(axis=1)
        profile = chroma - chroma.mean()
        strength = float(np.linalg.norm(profile))
        if strength < .01:
            return None, None
        templates = {
            "major": (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88),
            "minor": (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17),
        }
        notes = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
        scores = []
        for mode, values in templates.items():
            template = np.array(values) - np.mean(values)
            normalization = strength * np.linalg.norm(template)
            for index, note in enumerate(notes):
                score = float(np.dot(profile, np.roll(template, index)) / normalization)
                scores.append((score, f"{note} {mode}"))
        scores.sort(reverse=True)
        score, key = scores[0]
        margin = score - scores[1][0]
        if score < .55 or margin < .04:
            return None, round(margin, 3)
        return key, round(margin, 3)

    def vocal_profile(self, source: Path) -> VocalProfile | None:
        import librosa
        import numpy as np

        samples, rate = librosa.load(source, sr=16000, mono=True, duration=12)
        if len(samples) < rate / 4:
            return None
        pitch, voiced, _ = librosa.pyin(samples, sr=rate, fmin=65, fmax=600,
                                       frame_length=1024, hop_length=256)
        values = pitch[voiced & np.isfinite(pitch)]
        return VocalProfile(
            median_pitch_hz=round(float(np.median(values)), 1) if len(values) else None,
            voiced_fraction=round(len(values) / len(pitch), 3),
            analyzed_seconds=round(len(samples) / rate, 3),
        )
