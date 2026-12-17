import base64
import hashlib
import json
import logging
import math
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .engines import (AccompanimentHints, DEFAULT_GAIN, AudioAnalysisEngine, Channel, ExecutiveProducerEngine,
                      MasteringEngine, Layer, MixingEngine, MusicalArrangementEngine, Plan,
                      QualityControlEngine, RecordingEngine, Style, VocalProductionEngine)

from . import vocal_cleanup
from .engines import default_gain
from .music_analysis import LibrosaAnalysis
from .providers import configured_arrangement, configured_producer
from .sign_in import COOKIE, LIFETIME, has_access, issue_access, sign_in_page
from .storage import StorageError, configured_storage

DATA = Path(os.getenv("TWNN_DATA", "data")).resolve()
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
DB = DATA / "studio.sqlite3"
storage = configured_storage(DATA)
access_password = os.getenv("TWNN_ACCESS_PASSWORD")
if os.getenv("RAILWAY_ENVIRONMENT_ID") and not access_password:
    raise RuntimeError("Set TWNN_ACCESS_PASSWORD in Railway before deploying the studio.")
expected_authorization = ("Basic " + base64.b64encode(
    f"studio:{access_password}".encode()).decode()).encode() if access_password else None
app = FastAPI(title="TWNN Studio")
locks = [threading.Lock() for _ in range(64)]
render_slots = threading.BoundedSemaphore(2)
analysis_engine = AudioAnalysisEngine()
music_analysis = LibrosaAnalysis() if os.getenv("TWNN_MUSICAL_ANALYSIS") == "1" else None
producer = configured_producer(ExecutiveProducerEngine())
arrangement = configured_arrangement()
audio_worker = ThreadPoolExecutor(max_workers=2)
audio_job_slots = threading.BoundedSemaphore(4)
generation_worker = ThreadPoolExecutor(max_workers=1)
generation_slot = threading.BoundedSemaphore(1)
jobs = {}
jobs_lock = threading.Lock()
app_logger = logging.getLogger("uvicorn.error")
mastering = MasteringEngine()


def connect():
    connection = sqlite3.connect(DB, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


with connect() as db:
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, state TEXT NOT NULL,
        created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    db.execute("CREATE TABLE IF NOT EXISTS preferences (owner TEXT PRIMARY KEY, style TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS approved_preferences (
        owner TEXT PRIMARY KEY, style TEXT NOT NULL
    )""")


@app.middleware("http")
async def private_session(request: Request, call_next):
    token = request.cookies.get("twnn_session", "")
    fresh = len(token) != 64 or any(c not in "0123456789abcdef" for c in token)
    if fresh:
        token = secrets.token_hex(32)
    request.state.session_token = token
    request.state.owner = hashlib.sha256(token.encode()).hexdigest()
    if expected_authorization and request.url.path not in ("/api/health", "/sign-in"):
        supplied = request.headers.get("authorization", "").encode()
        browser_access = has_access(access_password, token, request.cookies.get(COOKIE, ""))
        if not browser_access and not secrets.compare_digest(supplied, expected_authorization):
            if request.url.path.startswith("/api/"):
                return JSONResponse({"detail": "Studio sign-in required."}, status_code=401,
                                    headers={"Cache-Control": "no-store"})
            return RedirectResponse("/sign-in", status_code=303, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith("/api"):
        site = request.headers.get("sec-fetch-site")
        if request.method not in ("GET", "HEAD") and site in ("cross-site", "same-site"):
            return JSONResponse({"detail": "Cross-origin requests are blocked."}, 403)
    response = await call_next(request)
    if fresh:
        response.set_cookie("twnn_session", token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https" or os.getenv("TWNN_SECURE_COOKIE") == "1",
                            max_age=31536000)
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/sign-in")
def show_sign_in(request: Request):
    if not access_password or has_access(access_password, request.state.session_token, request.cookies.get(COOKIE, "")):
        return RedirectResponse("/", status_code=303)
    return sign_in_page()


@app.post("/sign-in")
def submit_sign_in(request: Request, password: str = Form(default="", max_length=200)):
    if not access_password:
        return RedirectResponse("/", status_code=303)
    if request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        raise HTTPException(403, "Open the sign-in page directly.")
    if not secrets.compare_digest(password.strip().encode(), access_password.encode()):
        return sign_in_page(incorrect=True)
    response = RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
    response.set_cookie(COOKIE, issue_access(access_password, request.state.session_token),
                        httponly=True, samesite="strict",
                        secure=request.url.scheme == "https" or os.getenv("TWNN_SECURE_COOKIE") == "1",
                        max_age=LIFETIME)
    return response


@app.exception_handler(StorageError)
async def storage_error(_request: Request, exc: StorageError):
    app_logger.warning("Studio object storage operation failed: %s", type(exc.__cause__).__name__)
    return JSONResponse({"detail": str(exc)}, status_code=503)


@app.exception_handler(ValueError)
@app.exception_handler(subprocess.TimeoutExpired)
async def processing_error(_request: Request, exc: Exception):
    message = "Processing timed out. Try a shorter take." if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
    return JSONResponse({"detail": message}, 422)


class ProjectInput(BaseModel):
    title: str = Field(default="Untitled Session", min_length=1, max_length=80)


GeneratedLayer = Literal["highs", "lows", "doubles", "harmonies", "adlibs"]


class ProduceInput(BaseModel):
    style: Style = "Clean"
    instruction: str = Field(default="", max_length=800)
    arrangement: list[Channel] = Field(default_factory=list, max_length=18)
    generated_layers: set[GeneratedLayer] = Field(default_factory=set, max_length=5)
    layer_source: str | None = Field(default=None, max_length=40)


class GenerateInput(BaseModel):
    style: Style = "Clean"
    description: str = Field(min_length=1, max_length=500)


TrackRole = Literal["Verse 1", "Verse 2", "Verse 3", "Hook", "Ad-libs"]


class TrackInput(BaseModel):
    label: TrackRole


class MixInput(BaseModel):
    channels: list[Channel] = Field(min_length=1, max_length=23)

    @field_validator("channels")
    @classmethod
    def unique_tracks(cls, channels):
        if len({c.track for c in channels}) != len(channels):
            raise ValueError("Duplicate tracks")
        return channels


class MusicalPreferenceMemory:
    def get(self, owner: str) -> Style:
        with connect() as db:
            row = db.execute(
                "SELECT COALESCE((SELECT style FROM approved_preferences WHERE owner=?), "
                "(SELECT style FROM preferences WHERE owner=?), 'Clean') AS style",
                (owner, owner),
            ).fetchone()
        return row["style"] if row else "Clean"

    def remember(self, owner: str, style: Style) -> None:
        with connect() as db:
            db.execute("INSERT INTO preferences VALUES (?,?) ON CONFLICT(owner) DO UPDATE SET style=excluded.style",
                       (owner, style))


    def approve(self, owner: str, style: Style) -> None:
        with connect() as db:
            db.execute("INSERT INTO approved_preferences VALUES (?,?) "
                       "ON CONFLICT(owner) DO UPDATE SET style=excluded.style", (owner, style))


memory = MusicalPreferenceMemory()


def load(request: Request, project: UUID):
    with connect() as db:
        row = db.execute("SELECT state FROM projects WHERE id=? AND owner=?",
                         (str(project), request.state.owner)).fetchone()
    if row is None:
        raise HTTPException(404, "Project not found.")
    return json.loads(row["state"]), DATA / str(project)


def save(project: UUID, state: dict):
    with connect() as db:
        db.execute("UPDATE projects SET state=? WHERE id=?", (json.dumps(state, allow_nan=False), str(project)))
    return state


def lock_for(project: UUID):
    return locks[project.int % len(locks)]


def info(path: Path, prefix: str, *, instrumental=False):
    analyzed = analysis_engine.analyze(path)
    metadata = {"url": f"{prefix}/{path.name}", "duration": analyzed.duration, "peaks": analyzed.peaks}
    if instrumental and music_analysis:
        profile = music_analysis.analyze(path)
        if profile is not None:
            metadata["music"] = profile.model_dump()
    return metadata


@app.get("/api/health")
def health():
    return {"status": "ok", "producer": "local-rules" if isinstance(producer, ExecutiveProducerEngine) else "configured-model",
            "audio": "ffmpeg", "accompaniment": arrangement is not None,
            "storage": "supabase" if storage.enabled else "local"}


@app.get("/api/projects")
def projects(request: Request):
    with connect() as db:
        rows = db.execute("SELECT state FROM projects WHERE owner=? ORDER BY created DESC, rowid DESC",
                          (request.state.owner,)).fetchall()
    return {"projects": [json.loads(row["state"]) for row in rows],
            "style": memory.get(request.state.owner)}


@app.post("/api/projects", status_code=201)
def create(request: Request, body: ProjectInput):
    uid = str(uuid4())
    (DATA / uid).mkdir(mode=0o700)
    state = {"id": uid, "title": body.title.strip() or "Untitled Session", "sources": {},
             "tracks": {}, "lanes": [], "versions": [], "active": None, "style": memory.get(request.state.owner)}
    with connect() as db:
        db.execute("INSERT INTO projects(id,owner,state) VALUES (?,?,?)",
                   (uid, request.state.owner, json.dumps(state)))
    return state


@app.patch("/api/projects/{project}")
def rename(request: Request, project: UUID, body: ProjectInput):
    with lock_for(project):
        state, _ = load(request, project)
        state["title"] = body.title.strip() or "Untitled Session"
        return save(project, state)


@app.delete("/api/projects/{project}", status_code=204)
def delete(request: Request, project: UUID):
    with lock_for(project):
        _, directory = load(request, project)
        storage.remove(directory)
        if directory.exists():
            shutil.rmtree(directory)
        with connect() as db:
            db.execute("DELETE FROM projects WHERE id=?", (str(project),))


@app.post("/api/projects/{project}/tracks")
def add_track(request: Request, project: UUID, body: TrackInput):
    with lock_for(project):
        state, _ = load(request, project)
        lanes = state.setdefault("lanes", [])
        if len(lanes) >= 16:
            raise HTTPException(409, "This project already has 16 added tracks.")
        lanes.append({"id": f"vocal-{uuid4().hex}", "label": body.label})
        return save(project, state)


@app.post("/api/projects/{project}/source/{kind}")
def source(request: Request, project: UUID, kind: str, file: UploadFile,
           offset: float = Form(default=0, ge=-2, le=600),
           monitor: Literal["speaker", "headphones", "none", "unknown"] = Form(default="unknown"),
           beat_position: float | None = Form(default=None, ge=0, le=600),
           monitor_tracks: str = Form(default="", max_length=2000),
           monitor_beat: bool = Form(default=True), background: bool = False):
    options = (kind, offset, monitor, beat_position, monitor_tracks, monitor_beat)
    if not background or kind in {"instrumental", "reference"}:
        return ingest_source(request, project, file, *options)

    # FastAPI closes multipart uploads when the request ends. Transfer ownership
    # of a bounded, private file to the worker before returning the job ID.
    load(request, project)
    staged = tempfile.TemporaryFile()
    try:
        copy_upload(file, staged)
        staged.seek(0)
        upload = UploadFile(staged, filename=file.filename)
        job = queue_audio(request, project, clean_upload, (upload, options))
    except Exception:
        staged.close()
        raise
    return JSONResponse(job, status_code=202)


def copy_upload(file: UploadFile, output):
    size = 0
    while chunk := file.file.read(1024 * 1024):
        size += len(chunk)
        if size > 100 * 1024 * 1024:
            raise HTTPException(413, "The maximum upload size is 100 MB.")
        output.write(chunk)


def clean_upload(request: Request, project: UUID, body):
    upload, options = body
    with upload.file:
        report_stage(request, "cleaning")
        ingest_source(request, project, upload, *options)


def ingest_source(request: Request, project: UUID, file: UploadFile, kind: str,
                  offset: float, monitor: str, beat_position: float | None,
                  monitor_tracks: str, monitor_beat: bool):
    with lock_for(project), render_slots:
        state, directory = load(request, project)
        if kind not in {"lead", "instrumental", "reference"} and not any(
            lane["id"] == kind for lane in state.get("lanes", [])
        ):
            raise HTTPException(404, "Track not found.")
        uid = str(uuid4())
        folder = directory / uid
        folder.mkdir()
        raw = folder / "original"
        try:
            with raw.open("xb") as output:
                copy_upload(file, output)
            raw.chmod(0o400)
            wav = folder / "source.wav"
            RecordingEngine().ingest(raw, wav)
            metadata = info(wav, f"/api/projects/{project}/media/{uid}", instrumental=kind == "instrumental")
            if kind not in {"instrumental", "reference"} and offset:
                metadata["offset"] = round(max(offset, .01 - metadata["duration"]), 3)
            metadata["name"] = (file.filename or "Recording")[:120]
            metadata["original_url"] = f"/api/projects/{project}/media/{uid}/original"
            # audio-engine hook: owned by the audio engine (WORK_ASSIGNMENTS.md, ENGINE_CONTRACT.md)
            if kind == "instrumental":
                metadata.update(vocal_cleanup.beat_levels(wav))
            elif kind != "reference":
                beat = state["sources"].get("instrumental")
                speaker = monitor in ("speaker", "unknown")
                # Other vocal clips that played from the loudspeaker during the take (overdubs).
                others = [state["sources"][track] for track in dict.fromkeys(monitor_tracks.split(","))
                          if track and track not in {kind, "instrumental", "reference"} and track in state["sources"]]
                estimate = offset
                result = vocal_cleanup.process_take(
                    wav, folder, stored_media(directory, beat["url"]) if speaker and beat and monitor_beat else None,
                    beat_position if beat_position is not None else estimate,
                    [(stored_media(directory, clip["url"]), clip.get("offset", 0)) for clip in others] if speaker else None)
                metadata.update(vocal_take_metadata(result, folder, f"/api/projects/{project}/media/{uid}",
                                                    metadata, estimate))
            # end audio-engine hook
            if kind not in {"instrumental", "reference"}:
                previous = state["sources"].get(kind)
                takes = state.setdefault("takes", {}).setdefault(kind, [])
                if previous:
                    remember_take(takes, previous)
                takes.append(metadata)
            state["sources"][kind] = metadata
            if kind != "reference":
                state["mix_stale"] = bool(state["active"])
            report_stage(request, "saving")
            storage.persist(folder)
            return save(project, state)
        except Exception:
            discard_folder(folder)
            raise



def remember_take(takes: list, source: dict):
    for index, take in enumerate(takes):
        if take["url"] == source["url"]:
            takes[index] = source
            return
    takes.append(source)


class TakeEdit(BaseModel):
    current_url: str
    take_url: str
    offset: float | None = Field(default=None, ge=-2, le=600)


@app.patch("/api/projects/{project}/source/{kind}/take")
def edit_take(request: Request, project: UUID, kind: str, body: TakeEdit):
    with lock_for(project):
        state, _ = load(request, project)
        current = state["sources"].get(kind)
        if kind in {"instrumental", "reference"} or not current:
            raise HTTPException(404, "Vocal clip not found.")
        if current["url"] != body.current_url:
            raise HTTPException(409, "The active take changed. Reopen the project.")
        takes = state.setdefault("takes", {}).setdefault(kind, [])
        remember_take(takes, current)
        selected = next((take for take in takes if take["url"] == body.take_url), None)
        if not selected:
            raise HTTPException(404, "Take not found.")
        if body.offset is not None:
            selected["offset"] = round(max(.01 - selected["duration"], body.offset), 3)
        state["sources"][kind] = selected
        state["mix_stale"] = bool(state["active"] and state["sources"] != state["active"]["sources"])
        return save(project, state)


class ClipNudge(BaseModel):
    delta_ms: Literal[-10, 10]


@app.patch("/api/projects/{project}/source/{kind}/offset")
def nudge_clip(request: Request, project: UUID, kind: str, body: ClipNudge):
    with lock_for(project):
        state, _ = load(request, project)
        track = state["sources"].get(kind)
        if kind in {"instrumental", "reference"} or track is None:
            raise HTTPException(404, "Vocal clip not found.")
        offset = track.get("offset", 0) + body.delta_ms / 1000
        track["offset"] = round(min(600, max(-2, .01 - track["duration"], offset)), 3)
        remember_take(state.setdefault("takes", {}).setdefault(kind, []), track)
        state["mix_stale"] = bool(state["active"] and state["sources"] != state["active"]["sources"])
        return save(project, state)


def vocal_take_metadata(result: dict, folder: Path, prefix: str, metadata: dict, estimate: float) -> dict:
    """Project-state fields for a processed vocal take (ENGINE_CONTRACT.md section 2)."""
    report, files = result["report"], result["files"]
    # A flat recording can leave the engine without any above-threshold frames.
    # Treat a missing noise estimate as unmeasured, never persist NaN in a project.
    floor = report.get("noise_floor_db")
    if floor is not None and not math.isfinite(floor):
        report["noise_floor_db"] = None
        report["noise_reduction_db"] = 0
        if not report["bleed"]["removed"]:
            files["clean"] = None
    chosen = files["clean"] or files["level"]
    played = info(folder / chosen, prefix)
    fields = {**played, "raw_url": f"{prefix}/source.wav", "level_url": f"{prefix}/level.wav",
              "clean_url": f"{prefix}/clean.wav" if files["clean"] else None,
              "loudness": {"integrated_lufs": report["raw_lufs"], "peak_dbfs": report["raw_peak_dbfs"]},
              "suggested_gain": 1.0, "processing": report}
    bleed = report["bleed"]
    current = metadata.get("offset", 0)
    if bleed["detected"] and bleed["confidence"] >= .6 and bleed["beat_position"] is not None:
        measured = round(min(600, max(-2, .01 - played["duration"], bleed["beat_position"])), 4)
        fields["offset"] = measured
        fields["sync"] = {"method": "measured", "offset": measured, "estimated_offset": round(estimate, 4),
                          "correction_ms": round((measured - estimate) * 1000, 1)}
    else:
        fields["sync"] = {"method": "estimated", "offset": current, "estimated_offset": round(estimate, 4),
                          "correction_ms": None}
    return fields


def discard_folder(folder: Path) -> None:
    try:
        storage.remove(folder)
    except StorageError:
        app_logger.warning("Partial storage cleanup failed for %s", folder.name)
    shutil.rmtree(folder)


def stored_media(directory: Path, url: str) -> Path:
    return storage.restore(directory.joinpath(*url.split("/")[-2:]))


def stem_paths(state: dict, directory: Path):
    return {name: stored_media(directory, metadata["url"])
            for name, metadata in state["tracks"].items()}


def update_job(job_id: str, **fields):
    with jobs_lock:
        jobs[job_id].update(fields)


def report_stage(request: Request, stage: str):
    job_id = getattr(request.state, "audio_job_id", None)
    if job_id:
        update_job(job_id, stage=stage)


def render_mix(request: Request, directory: Path, project: UUID, state: dict, channels: list[Channel], folder: Path):
    mix, wav, mp3 = (folder / name for name in ("mix.tmp.wav", "master.wav", "master.mp3"))
    offsets = {name: track.get("offset", 0) for name, track in state["tracks"].items()}
    report_stage(request, "mixing")
    MixingEngine().mix(stem_paths(state, directory), channels, mix, offsets)
    report_stage(request, "mastering")
    reference = state["sources"].get("reference")
    target = -16.
    ref = stored_media(directory, reference["url"]) if reference else None
    if ref:
        target = mastering.reference_target(ref)
    matchering = os.getenv("TWNN_MATCHERING_PYTHON")
    if ref and matchering:
        mastering.match_reference(mix, ref, wav, matchering)
    else:
        mastering.master(mix, wav, target)
    mix.unlink()
    report_stage(request, "verifying")
    qc = QualityControlEngine()
    quality = qc.verify(wav)
    peak = quality["true_peak_dbtp"]
    if peak is not None and peak > -1:
        corrected = folder / "master.corrected.wav"
        mastering.attenuate(wav, corrected, -1.2 - peak)
        corrected.replace(wav)
        quality = qc.verify(wav) | {"peak_adjustment_db": round(-1.2 - peak, 2)}
    report_stage(request, "encoding")
    mastering.mp3(wav, mp3)
    prefix = f"/api/projects/{project}/media/{folder.name}"
    return {"master": info(wav, prefix), "mp3": f"{prefix}/master.mp3",
            "target_lufs": target, "quality": quality,
            "mastering_provider": "matchering" if ref and matchering else "ffmpeg"}


@app.post("/api/projects/{project}/produce")
def produce(request: Request, project: UUID, body: ProduceInput):
    with lock_for(project), render_slots:
        state, directory = load(request, project)
        sources = state["sources"]
        if body.arrangement:
            requested = {control.track for control in body.arrangement}
            if requested != set(sources) - {"reference"} or len(requested) != len(body.arrangement):
                raise HTTPException(409, "The arrangement changed. Reload the project before producing.")
        vocal_ids = ["lead", *(lane["id"] for lane in state.get("lanes", []))]
        vocal_ids = [track for track in vocal_ids if track in sources]
        if not vocal_ids:
            raise HTTPException(409, "Record or upload a vocal take first.")
        layer_source = body.layer_source or vocal_ids[0]
        if layer_source not in vocal_ids:
            raise HTTPException(422, "Choose a recorded vocal as the source for generated layers.")
        report_stage(request, "analyzing")
        first = stored_media(directory, sources[layer_source]["url"])
        first_analysis = analysis_engine.analyze(first)
        music = sources.get("instrumental", {}).get("music")
        if music:
            first_analysis.beat_bpm = music["bpm"]
            first_analysis.instrumental_key = music.get("key")
        if music_analysis:
            first_analysis.vocal_profile = music_analysis.vocal_profile(first)
        report_stage(request, "planning")
        plan = Plan.model_validate(producer.plan(first_analysis, body.style, body.instruction))
        lead = Layer(track="lead", start=0, end=first_analysis.duration,
                     purpose="Process the recorded vocal while preserving the performance")
        generated = [layer for layer in plan.layers if layer.track in body.generated_layers]
        if any(layer.start >= layer.end or layer.end > first_analysis.duration + .001 for layer in generated):
            raise ValueError("The production engine requested a layer outside the recorded vocal.")
        plan = plan.model_copy(update={"layers": [lead, *generated]})
        folder = directory / str(uuid4())
        folder.mkdir()
        prefix = f"/api/projects/{project}/media/{folder.name}"
        try:
            report_stage(request, "rendering")
            tracks = {}
            for track in vocal_ids:
                vocal = stored_media(directory, sources[track]["url"])
                analyzed = first_analysis if track == layer_source else analysis_engine.analyze(vocal)
                layer = Layer(track="lead", start=0, end=analyzed.duration, purpose=lead.purpose)
                output = folder / f"{track}.wav"
                VocalProductionEngine().render(vocal, output, plan, layer, analyzed)
                tracks[track] = info(output, prefix)
                tracks[track]["offset"] = sources[track].get("offset", 0)
            for layer in generated:
                output = folder / f"{layer.track}.wav"
                VocalProductionEngine().render(first, output, plan, layer, first_analysis)
                tracks[layer.track] = info(output, prefix) | {
                    "offset": sources[layer_source].get("offset", 0),
                    "generated_from": layer_source,
                }
            if "instrumental" in sources:
                instrumental = stored_media(directory, sources["instrumental"]["url"])
                output = folder / "instrumental.wav"
                MusicalArrangementEngine().arrange(instrumental, output, plan.beat_cut)
                tracks["instrumental"] = info(output, prefix)
            channels = [Channel(track=track, gain=default_gain(track, sources, folder / f"{track}.wav"))
                        for track in tracks]
            # Apply the artist's fader changes relative to the level-matched source.
            controls = {c.track: c for c in body.arrangement}
            for channel in channels:
                control = controls.get(channel.track)
                if control:
                    base = default_gain(channel.track, sources)
                    channel.gain = min(2., channel.gain * control.gain / base) if base else control.gain
                    channel.mute = control.mute
                    channel.solo = control.solo
            state.update(tracks=tracks, style=body.style)
            result = render_mix(request, directory, project, state, channels, folder)
            version = dict(id=folder.name, style=body.style, plan=plan.model_dump(),
                           instruction=body.instruction, tracks=tracks, sources=sources.copy(),
                           analysis=first_analysis.model_dump(exclude={"peaks"}),
                           lanes=state.get("lanes", []).copy(),
                           generated_layers=[layer.track for layer in generated],
                           layer_source=layer_source if generated else None,
                           channels=[c.model_dump() for c in channels], **result)
            state["versions"].append(version)
            state.update(active=version, mix_stale=False)
            memory.remember(request.state.owner, body.style)
            report_stage(request, "saving")
            storage.persist(folder)
            return save(project, state)
        except Exception:
            discard_folder(folder)
            raise


@app.post("/api/projects/{project}/mix")
def remix(request: Request, project: UUID, body: MixInput):
    with lock_for(project), render_slots:
        state, directory = load(request, project)
        if not state["active"]:
            raise HTTPException(409, "Produce your song first.")
        if state.get("mix_stale"):
            raise HTTPException(409, "Produce again to include arrangement changes.")
        if set(c.track for c in body.channels) != set(state["tracks"]):
            raise HTTPException(409, "Track list changed. Reload the project.")
        folder = directory / str(uuid4())
        folder.mkdir()
        try:
            result = render_mix(request, directory, project, state, body.channels, folder)
            version = {**state["active"], **result, "id": folder.name,
                       "sources": state["sources"].copy(),
                       "lanes": state.get("lanes", []).copy(),
                       "channels": [c.model_dump() for c in body.channels]}
            state["versions"].append(version)
            state["active"] = version
            report_stage(request, "saving")
            storage.persist(folder)
            return save(project, state)
        except Exception:
            discard_folder(folder)
            raise


def run_audio_job(job_id: str, operation, request: Request, project: UUID, body):
    request.state.audio_job_id = job_id
    try:
        operation(request, project, body)
        update_job(job_id, status="complete")
    except (ValueError, HTTPException, StorageError) as exc:
        update_job(job_id, error=exc.detail if isinstance(exc, HTTPException) else str(exc), status="failed")
    except subprocess.TimeoutExpired:
        update_job(job_id, error="Audio processing timed out. Try a shorter take.", status="failed")
    except Exception:
        app_logger.exception("Audio render job failed")
        update_job(job_id, error="The audio render could not be completed.", status="failed")
    finally:
        audio_job_slots.release()


def queue_audio(request: Request, project: UUID, operation, body):
    load(request, project)
    if not audio_job_slots.acquire(blocking=False):
        raise HTTPException(429, "The audio workers are busy. Try again shortly.")
    job_id = open_job(request, project)
    audio_worker.submit(run_audio_job, job_id, operation, request, project, body)
    return {"job": job_id}


@app.post("/api/projects/{project}/jobs/produce", status_code=202)
def queue_produce(request: Request, project: UUID, body: ProduceInput):
    return queue_audio(request, project, produce, body)


@app.post("/api/projects/{project}/jobs/mix", status_code=202)
def queue_mix(request: Request, project: UUID, body: MixInput):
    return queue_audio(request, project, remix, body)


def generation_job(job_id: str, request_owner: str, project: UUID, body: GenerateInput, prior_beat,
                   hints: AccompanimentHints):
    try:
        import tempfile

        with tempfile.TemporaryDirectory(dir=DATA) as temp:
            raw = Path(temp) / "generated.wav"
            update_job(job_id, stage="generating")
            arrangement.generate(body.style, body.description, raw, hints=hints)
            with lock_for(project), render_slots:
                with connect() as db:
                    row = db.execute("SELECT state FROM projects WHERE id=? AND owner=?",
                                     (str(project), request_owner)).fetchone()
                if row is None:
                    raise ValueError("The project was deleted during generation.")
                state = json.loads(row["state"])
                if state["sources"].get("instrumental") != prior_beat:
                    raise ValueError("The instrumental changed during generation.")
                folder = DATA / str(project) / str(uuid4())
                folder.mkdir()
                try:
                    update_job(job_id, stage="importing")
                    raw.rename(folder / "original")
                    (folder / "original").chmod(0o400)
                    wav = folder / "source.wav"
                    RecordingEngine().ingest(folder / "original", wav)
                    prefix = f"/api/projects/{project}/media/{folder.name}"
                    metadata = info(wav, prefix, instrumental=True)
                    metadata.update(name="Generated instrumental", original_url=f"{prefix}/original")
                    state["sources"]["instrumental"] = metadata
                    state["mix_stale"] = bool(state["active"])
                    update_job(job_id, stage="saving")
                    storage.persist(folder)
                    save(project, state)
                    update_job(job_id, status="complete")
                except Exception:
                    discard_folder(folder)
                    raise
    except Exception as exc:
        update_job(job_id, status="failed", error=str(exc) if isinstance(exc, (ValueError, StorageError))
                   else "Generation could not be completed.")
    finally:
        generation_slot.release()


@app.post("/api/projects/{project}/generate", status_code=202)
def generate(request: Request, project: UUID, body: GenerateInput):
    state, _ = load(request, project)
    if not arrangement:
        raise HTTPException(503, "No accompaniment provider is configured.")
    sources = state["sources"]
    prior_beat = sources.get("instrumental")
    music = (prior_beat or {}).get("music", {})
    vocal_end = max((clip["duration"] + clip.get("offset", 0) for name, clip in sources.items()
                     if name not in {"instrumental", "reference"}), default=0)
    hints = AccompanimentHints(
        audio_duration=round(max(10, min(600, vocal_end)), 2) if vocal_end else None,
        bpm=round(music["bpm"]) if music.get("bpm") else None,
        key_scale=music.get("key"),
    )
    if not generation_slot.acquire(blocking=False):
        raise HTTPException(409, "An accompaniment is already generating.")
    job_id = open_job(request, project)
    generation_worker.submit(generation_job, job_id, request.state.owner, project, body, prior_beat, hints)
    return {"job": job_id}


def open_job(request: Request, project: UUID):
    with jobs_lock:
        if len(jobs) >= 100:
            oldest = next(key for key, value in jobs.items() if value["status"] != "running")
            jobs.pop(oldest)
        job_id = str(uuid4())
        jobs[job_id] = {"owner": request.state.owner, "project": str(project), "status": "running", "stage": "queued"}
        return job_id


@app.get("/api/projects/{project}/jobs/{job}")
def job_status(request: Request, project: UUID, job: UUID):
    with jobs_lock:
        data = jobs.get(str(job))
        if not data or data["owner"] != request.state.owner or data["project"] != str(project):
            raise HTTPException(404, "Processing job not found.")
        status, stage, error = data["status"], data["stage"], data.get("error")
    state, _ = load(request, project)
    return {"status": status, "stage": stage, "error": error,
            "project": state if status == "complete" else None}


@app.post("/api/projects/{project}/versions/{version}/approve")
def approve_style(request: Request, project: UUID, version: UUID):
    with lock_for(project):
        state, _ = load(request, project)
        selected = next((item for item in state["versions"] if item["id"] == str(version)), None)
        if selected is None:
            raise HTTPException(404, "Version not found.")
        memory.approve(request.state.owner, selected["style"])
        return {"style": selected["style"]}


@app.post("/api/projects/{project}/restore/{version}")
def restore(request: Request, project: UUID, version: UUID):
    with lock_for(project):
        state, _ = load(request, project)
        selected = next((v for v in state["versions"] if v["id"] == str(version)), None)
        if not selected:
            raise HTTPException(404, "Version not found.")
        lanes = {lane["id"]: lane for lane in state.get("lanes", [])}
        lanes.update((lane["id"], lane) for lane in selected.get("lanes", []))
        state["lanes"] = list(lanes.values())
        state.update(active=selected, tracks=selected["tracks"], style=selected["style"],
                     mix_stale=state["sources"] != selected["sources"])
        return save(project, state)


@app.api_route("/api/projects/{project}/media/{folder}/{name}", methods=["GET", "HEAD"])
def media(request: Request, project: UUID, folder: UUID, name: str, download: bool = False):
    if name not in {"original", "source.wav", "level.wav", "clean.wav", "master.wav", "master.mp3",
                    *(f"{track}.wav" for track in DEFAULT_GAIN)} and not re.fullmatch(r"vocal-[a-f0-9]{32}\.wav", name):
        raise HTTPException(404)
    with lock_for(project):
        _, directory = load(request, project)
        path = storage.restore(directory / str(folder) / name)
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, filename=name if download or name == "original" else None,
                        media_type="audio/wav" if name.endswith(".wav") else
                        "audio/mpeg" if name.endswith(".mp3") else "application/octet-stream")


dist = Path(os.getenv("TWNN_FRONTEND", "frontend/dist"))
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
