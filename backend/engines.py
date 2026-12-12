"""Replaceable CPU production engines. All render inputs come from validated plans."""
import json
import math
import os
import re
import subprocess
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal, Protocol

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .music_analysis import VocalProfile

RATE = 48000
TrackId = Literal["lead", "highs", "lows", "doubles", "harmonies", "adlibs", "instrumental"]
VocalTrackId = Annotated[str, Field(pattern=r"^vocal-[a-f0-9]{32}$")]
TRACKS = ("lead", "highs", "lows", "doubles", "harmonies", "adlibs", "instrumental")
Style = Literal["Clean", "Warm", "Atmospheric", "Punchy"]


def command(args: list[str], timeout: int = 120) -> bytes:
    result = subprocess.run(args, capture_output=True, timeout=timeout)
    if result.returncode:
        raise ValueError("Audio processing failed. Check that the audio is valid and try again.")
    return result.stdout


def ffmpeg(*args: str) -> bytes:
    return command(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1",
                    "-y", *map(str, args)])


class RecordingEngine:
    def ingest(self, source: Path, output: Path) -> None:
        ffmpeg("-protocol_whitelist", "file,pipe", "-format_whitelist",
               "wav,mp3,mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,ogg,flac,aac,aiff,caf",
               "-i", source, "-map", "0:a:0", "-vn", "-t", "601",
               "-ar", str(RATE), "-ac", "2", "-c:a", "pcm_s16le", output)
        seconds = AudioAnalysisEngine().duration(output)
        if not .08 <= seconds <= 600:
            raise ValueError("Use an audio file between 0.08 seconds and 10 minutes.")


class Analysis(BaseModel):
    duration: float
    peaks: list[float]
    rms_db: float
    phrases: list[tuple[float, float]]
    beat_bpm: float | None = None
    instrumental_key: str | None = None
    vocal_profile: VocalProfile | None = None


class AudioAnalysisEngine:
    def duration(self, source: Path) -> float:
        result = command(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "json", str(source)])
        return float(json.loads(result)["format"]["duration"])

    def analyze(self, source: Path) -> Analysis:
        samples = np.frombuffer(ffmpeg("-i", source, "-ar", "8000", "-ac", "1", "-f", "s16le", "pipe:1"),
                                dtype="<i2").astype(np.float64) / 32768
        duration = len(samples) / 8000
        width = max(1, math.ceil(len(samples) / 180))
        padded = np.pad(np.abs(samples), (0, -len(samples) % width))
        peaks = [round(float(p), 4) for p in padded.reshape(-1, width).max(axis=1)] if len(samples) else []
        rms = float(np.sqrt(np.mean(samples ** 2))) if len(samples) else 0.0
        threshold = max(.005, rms * .37)
        block = 2000
        padded = np.pad(np.abs(samples), (0, -len(samples) % block))
        active = padded.reshape(-1, block).sum(axis=1) / block > threshold if len(samples) else np.array([], bool)
        ranges = []
        start = None
        for index, on in enumerate(active):
            time = index * block / 8000
            if on and start is None:
                start = time
            if not on and start is not None:
                ranges.append((start, time))
                start = None
        if start is not None:
            ranges.append((start, duration))
        return Analysis(duration=duration, peaks=peaks, rms_db=20 * math.log10(max(rms, 1e-6)),
                        phrases=ranges)


class Layer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    track: TrackId
    start: float = Field(ge=0, le=600)
    end: float = Field(gt=0, le=601)
    pitch: float = Field(default=0, ge=-12, le=12)
    delay_ms: int = Field(default=0, ge=0, le=600)
    pan: float = Field(default=0, ge=-1, le=1)
    purpose: str = Field(max_length=180)


class BeatCut(BaseModel):
    start: float = Field(ge=0, le=600)
    end: float = Field(gt=0, le=600)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    style: Style
    highpass: int = Field(ge=40, le=180)
    presence_db: float = Field(ge=-8, le=8)
    compression: float = Field(ge=1, le=8)
    ambience: float = Field(ge=0, le=.6)
    noise_reduction_db: float = Field(default=0, ge=0, le=18)
    echo_ms: int = Field(default=76, ge=30, le=190)
    echo_tail_ms: int = Field(default=143, ge=40, le=380)
    layers: list[Layer] = Field(min_length=1, max_length=6)
    beat_cut: BeatCut | None = None

    @model_validator(mode="after")
    def check_tracks(self):
        names = [layer.track for layer in self.layers]
        if "lead" not in names or "instrumental" in names or len(set(names)) != len(names):
            raise ValueError("Production requires one lead and unique vocal layers.")
        if self.beat_cut and self.beat_cut.end <= self.beat_cut.start:
            raise ValueError("Beat cut must end after it starts.")
        return self


class ProducerProvider(Protocol):
    def plan(self, analysis: Analysis, style: Style, instruction: str) -> Plan: ...


class ExecutiveProducerEngine:
    """Local, deterministic producer with a bounded natural-language vocabulary."""

    def plan(self, analysis: Analysis, style: Style, instruction: str) -> Plan:
        instruction = instruction.lower()
        presence, ratio, ambience = {
            "Clean": (2, 2.5, .08), "Warm": (-1, 3, .16),
            "Atmospheric": (1, 2.8, .32), "Punchy": (3, 4, .10),
        }[style]
        if analysis.rms_db < -27:
            ratio = max(1.5, ratio - 1)
        if re.search(r"\b(dry|no reverb|no delay)\b", instruction):
            ambience = 0
        elif re.search(r"\b(reverb|delay|space|echo)\b", instruction):
            ambience = .42
        if re.search(r"\b(bright|brighter|clearer)\b", instruction):
            presence = 5
        elif re.search(r"\b(dark|darker|warmer)\b", instruction):
            presence = -3
        layers = [
            Layer(track="lead", start=0, end=analysis.duration, purpose="Preserve and clarify the take")
        ]
        if not re.search(r"\b(lead only|no layers|solo vocal|only the lead|just the lead|no backing vocals|remove all backing vocals)\b", instruction):
            settings = [
                ("highs", 12, 23, -.5, "High octave texture"),
                ("lows", -12, 31, .43, "Low octave texture"),
                ("doubles", 0, 38, -.65, "Delayed vocal double"),
                ("harmonies", self.harmony_interval(analysis), 18, .62, "Harmonic vocal texture"),
                ("adlibs", 0, 240, .75, "Phrase-end echo fills"),
            ]
            for track, pitch, delay, pan, purpose in settings:
                if f"no {track}" not in instruction:
                    layers.append(Layer(track=track, start=0, end=analysis.duration, pitch=pitch,
                                        delay_ms=delay, pan=pan, purpose=purpose))
        beat_cut = None
        drop = re.search(r"\b(?:drop|mute) (?:the )?beat at (?:(\d+):)?(\d+(?:\.\d+)?)", instruction)
        if drop:
            seconds = 60 * int(drop[1] or 0) + float(drop[2])
            if 0 <= seconds < min(599, analysis.duration):
                beat_cut = BeatCut(start=seconds, end=min(600, seconds + 1))
        spacing = 60000 / analysis.beat_bpm if analysis.beat_bpm else None
        cleanup_requested = re.search(r"\b(denoise|noise reduction|remove (?:background )?noise)\b", instruction)
        return Plan(style=style, beat_cut=beat_cut, highpass=90 if style == "Punchy" else 70,
                    noise_reduction_db=10 if cleanup_requested else 0, presence_db=presence, compression=ratio, ambience=ambience, layers=layers,
                    echo_ms=round(spacing / 8) if spacing else 76,
                    echo_tail_ms=round(spacing / 4) if spacing else 143)


    @staticmethod
    def harmony_interval(analysis: Analysis) -> int:
        vocal = analysis.vocal_profile
        if not analysis.instrumental_key or not vocal or not vocal.median_pitch_hz:
            return 7
        tonic, _, mode = analysis.instrumental_key.partition(" ")
        notes = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
        if tonic not in notes or mode not in {"major", "minor"}:
            return 7
        scale = (0, 2, 4, 5, 7, 9, 11) if mode == "major" else (0, 2, 3, 5, 7, 8, 10)
        midi = round(69 + 12 * math.log2(vocal.median_pitch_hz / 440))
        degree = (midi - notes.index(tonic)) % 12
        if degree not in scale:
            return 7
        third = scale[(scale.index(degree) + 2) % len(scale)]
        return (third - degree) % 12


class AccompanimentHints(BaseModel):
    audio_duration: float | None = Field(default=None, ge=10, le=600)
    bpm: int | None = Field(default=None, ge=30, le=300)
    key_scale: str | None = Field(default=None, max_length=24)


class ArrangementProvider(Protocol):
    def generate(self, style: Style, description: str, destination: Path,
                 *, hints: AccompanimentHints | None = None) -> None: ...


class MusicalArrangementEngine:
    def arrange(self, source: Path, output: Path, cut: BeatCut | None) -> None:
        filters = ["highpass=f=30"]
        if cut:
            filters.append(f"volume=0:enable='between(t,{cut.start},{cut.end})'")
        ffmpeg("-i", source, "-af", ",".join(filters), "-c:a", "pcm_s16le", output)


class VocalProductionEngine:
    def render(self, source: Path, output: Path, plan: Plan, layer: Layer,
               analysis: Analysis) -> None:
        lead = layer.track == "lead"
        deep_filter = os.getenv("TWNN_DEEPFILTER_BINARY") if lead and plan.noise_reduction_db else None
        dasp = os.getenv("TWNN_DASP_PYTHON") if lead else None
        filters = [f"atrim=start={layer.start}:end={layer.end}", "asetpts=PTS-STARTPTS",
                   f"highpass=f={plan.highpass}"]
        conditioning = 0
        if lead:
            if plan.noise_reduction_db and not deep_filter:
                filters.append(f"afftdn=nr={plan.noise_reduction_db}:nf=-45")
            conditioning = len(filters)
            if not dasp:
                filters += [f"equalizer=f=3300:t=q:w=1:g={plan.presence_db}",
                            f"acompressor=threshold=0.09:ratio={plan.compression}:attack=12:release=120:makeup=1.6"]
            if plan.ambience:
                filters.append(f"aecho=0.85:0.9:{plan.echo_ms}|{plan.echo_tail_ms}:{plan.ambience}|{plan.ambience / 2}")
        elif layer.track == "adlibs":
            phrases = analysis.phrases[:64]
            expression = "+".join(f"between(t,{max(a,b-.28):.3f},{b:.3f})" for a,b in phrases) or "0"
            filters.append(f"volume='if({expression},1,0)':eval=frame")
        if layer.pitch:
            factor = 2 ** (layer.pitch / 12)
            filters.append(f"rubberband=pitch={factor:.7f}:formant=preserved")
        if layer.pan:
            left, right = min(1, 1-layer.pan), min(1, 1+layer.pan)
            filters.append(f"pan=stereo|c0={left}*c0|c1={right}*c1")
        delay = layer.delay_ms + round(layer.start * 1000)
        if delay:
            filters.append(f"adelay={delay}:all=1")
        with ExitStack() as cleanup:
            if deep_filter:
                directory = Path(cleanup.enter_context(TemporaryDirectory()))
                model = os.getenv("TWNN_DEEPFILTER_MODEL")
                args = [deep_filter, "-D", "-a", str(plan.noise_reduction_db), "-o", str(directory)]
                if model:
                    args.extend(["-m", model])
                command([*args, str(source)], timeout=240)
                denoised = directory / source.name
                if not denoised.is_file():
                    raise ValueError("DeepFilterNet did not return a cleaned vocal.")
                difference = abs(AudioAnalysisEngine().duration(denoised) - analysis.duration)
                if difference > .05:
                    raise ValueError("DeepFilterNet output timing differs from the source.")
                source = denoised
            if dasp:
                directory = Path(cleanup.enter_context(TemporaryDirectory()))
                conditioned, processed = directory / "conditioned.wav", directory / "processed.wav"
                ffmpeg("-i", source, "-af", ",".join(filters[:conditioning]), "-c:a", "pcm_f32le", conditioned)
                command([dasp, "-m", "backend.dasp_runner", str(conditioned), str(processed),
                         str(plan.presence_db), str(plan.compression)], timeout=240)
                source = processed
                filters = filters[conditioning:]
            effects = ["-af", ",".join(filters)] if filters else []
            ffmpeg("-i", source, *effects, "-c:a", "pcm_s16le", output)


class Channel(BaseModel):
    track: TrackId | VocalTrackId
    gain: float = Field(ge=0, le=2)
    mute: bool = False
    solo: bool = False


DEFAULT_GAIN = dict(zip(TRACKS, (1, .12, .15, .24, .11, .19, .62)))


def default_gain(track: str, sources: dict, stem: Path | None = None) -> float:
    """First-mix channel gain (ENGINE_CONTRACT.md section 3).

    Level-matched sources carry `suggested_gain`. For a produced vocal stem, the gain brings the
    stem back to the vocal loudness target after the vocal chain, so vocals sit about 4 dB over
    the beat in every style. Mixing runs in floating point, so a gain above 1 cannot clip."""
    suggested = sources.get(track, {}).get("suggested_gain")
    if suggested is None:
        return DEFAULT_GAIN.get(track, 1)
    if track != "instrumental" and stem is not None and stem.is_file():
        from . import vocal_cleanup
        loudness = vocal_cleanup.integrated_loudness(vocal_cleanup.read_audio(stem, 2))
        if loudness > -60:
            return round(float(np.clip(10 ** ((vocal_cleanup.VOCAL_TARGET_LUFS - loudness) / 20), .25, 2)), 3)
    return float(suggested)


class MixingEngine:
    def mix(self, stems: dict[str, Path], channels: list[Channel], output: Path,
            offsets: dict[str, float] | None = None) -> None:
        solo = any(c.solo for c in channels)
        offsets = offsets or {}
        entries = [(stems[c.track], c.gain if not c.mute and (c.solo or not solo) else 0,
                    round(offsets.get(c.track, 0) * 1000))
                   for c in channels if c.track in stems]
        if not entries:
            raise ValueError("Add at least one audio track.")
        args = []
        filters = []
        for index, (stem, gain, delay) in enumerate(entries):
            args.extend(["-i", stem])
            shift = ""
            if delay > 0:
                shift = f",adelay={delay}:all=1"
            elif delay < 0:
                shift = f",atrim=start={-delay / 1000},asetpts=PTS-STARTPTS"
            filters.append(f"[{index}:a]volume={gain}{shift}[a{index}]")
        chain = "".join(f"[a{i}]" for i in range(len(entries)))
        filters.append(f"{chain}amix=inputs={len(entries)}:normalize=0:duration=longest")
        ffmpeg(*args, "-filter_complex", ";".join(filters), "-c:a", "pcm_f32le", output)


class MasteringEngine:
    def reference_target(self, source: Path) -> float:
        completed = subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-i", str(source), "-af",
             "loudnorm=print_format=json", "-f", "null", "-"],
            capture_output=True, text=True, timeout=120,
        )
        match = re.search(r'"input_i"\s*:\s*"([^"]+)"', completed.stderr)
        if completed.returncode or not match or not math.isfinite(float(match[1])):
            raise ValueError("The reference needs measurable audio.")
        return min(-12, max(-20, float(match[1])))

    def master(self, source: Path, output: Path, target: float = -16) -> None:
        ffmpeg("-i", source, "-af", f"loudnorm=I={target}:TP=-1.8:LRA=9,aresample=48000,alimiter=limit=0.84:level=0",
               "-c:a", "pcm_s24le", output)

    def match_reference(self, source: Path, reference: Path, output: Path, interpreter: str) -> None:
        with TemporaryDirectory() as directory:
            matched = Path(directory) / "matched.wav"
            command([interpreter, "-m", "backend.matchering_runner", str(source),
                     str(reference), str(matched)], timeout=240)
            ffmpeg("-i", matched, "-ar", str(RATE), "-ac", "2", "-c:a", "pcm_s24le", output)

    def attenuate(self, source: Path, output: Path, adjustment_db: float) -> None:
        ffmpeg("-i", source, "-af", f"volume={adjustment_db:.3f}dB", "-c:a", "pcm_s24le", output)

    def mp3(self, source: Path, output: Path) -> None:
        ffmpeg("-i", source, "-c:a", "libmp3lame", "-b:a", "256k", output)


class QualityControlEngine:
    def verify(self, source: Path):
        duration = AudioAnalysisEngine().duration(source)
        if duration <= 0:
            raise ValueError("The render has no playable audio.")
        measured = subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-xerror", "-i", str(source),
             "-af", "loudnorm=print_format=json", "-f", "null", "-"],
            capture_output=True, text=True, timeout=120,
        )
        report = re.search(r'\{\s*"input_i".*?\}', measured.stderr, re.S)
        if measured.returncode or report is None:
            raise ValueError("The master could not be decoded and measured.")
        data = json.loads(report[0])
        loudness, peak = float(data["input_i"]), float(data["input_tp"])
        return {
            "duration_seconds": duration,
            "integrated_lufs": loudness if math.isfinite(loudness) else None,
            "true_peak_dbtp": peak if math.isfinite(peak) else None,
            "peak_adjustment_db": 0,
        }
