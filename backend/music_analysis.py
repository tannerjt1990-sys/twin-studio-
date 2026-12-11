"""Optional Librosa tempo analysis for imported or generated instrumentals."""
from pathlib import Path

from pydantic import BaseModel, Field


class MusicProfile(BaseModel):
    bpm: float = Field(ge=40, le=240)
    beats: list[float]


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
        return MusicProfile(bpm=round(bpm, 1), beats=[round(float(t), 3) for t in beats])
