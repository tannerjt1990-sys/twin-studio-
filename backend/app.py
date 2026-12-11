import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import threading
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .engines import (DEFAULT_GAIN, AudioAnalysisEngine, Channel, ExecutiveProducerEngine,
                      MasteringEngine, MixingEngine, MusicalArrangementEngine, Plan,
                      QualityControlEngine, RecordingEngine, Style, VocalProductionEngine)

DATA = Path(os.getenv("TWNN_DATA", "data")).resolve()
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
DB = DATA / "studio.sqlite3"
app = FastAPI(title="TWNN Studio")
locks = [threading.Lock() for _ in range(64)]
render_slots = threading.BoundedSemaphore(2)
analysis_engine = AudioAnalysisEngine()
producer = ExecutiveProducerEngine()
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


@app.middleware("http")
async def private_session(request: Request, call_next):
    token = request.cookies.get("twnn_session", "")
    fresh = len(token) != 64 or any(c not in "0123456789abcdef" for c in token)
    if fresh:
        token = secrets.token_hex(32)
    request.state.owner = hashlib.sha256(token.encode()).hexdigest()
    if request.url.path.startswith("/api"):
        site = request.headers.get("sec-fetch-site")
        if request.method not in ("GET", "HEAD") and site in ("cross-site", "same-site"):
            return JSONResponse({"detail": "Cross-origin requests are blocked."}, 403)
    response = await call_next(request)
    if fresh:
        response.set_cookie("twnn_session", token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", max_age=31536000)
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.exception_handler(ValueError)
@app.exception_handler(subprocess.TimeoutExpired)
async def processing_error(_request: Request, exc: Exception):
    message = "Processing timed out. Try a shorter take." if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
    return JSONResponse({"detail": message}, 422)


class ProjectInput(BaseModel):
    title: str = Field(default="Untitled Session", min_length=1, max_length=80)


class ProduceInput(BaseModel):
    style: Style = "Clean"
    instruction: str = Field(default="", max_length=800)


class MixInput(BaseModel):
    channels: list[Channel] = Field(min_length=1, max_length=7)

    @field_validator("channels")
    @classmethod
    def unique_tracks(cls, channels):
        if len({c.track for c in channels}) != len(channels):
            raise ValueError("Duplicate tracks")
        return channels


class MusicalPreferenceMemory:
    def get(self, owner: str) -> Style:
        with connect() as db:
            row = db.execute("SELECT style FROM preferences WHERE owner=?", (owner,)).fetchone()
        return row["style"] if row else "Clean"

    def remember(self, owner: str, style: Style) -> None:
        with connect() as db:
            db.execute("INSERT INTO preferences VALUES (?,?) ON CONFLICT(owner) DO UPDATE SET style=excluded.style",
                       (owner, style))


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
        db.execute("UPDATE projects SET state=? WHERE id=?", (json.dumps(state), str(project)))
    return state


def lock_for(project: UUID):
    return locks[project.int % len(locks)]


def info(path: Path, prefix: str):
    analyzed = analysis_engine.analyze(path)
    return {"url": f"{prefix}/{path.name}", "duration": analyzed.duration, "peaks": analyzed.peaks}


@app.get("/api/health")
def health():
    return {"status": "ok", "producer": "local-rules", "audio": "ffmpeg"}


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
             "tracks": {}, "versions": [], "active": None, "style": memory.get(request.state.owner)}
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
        shutil.rmtree(directory)
        with connect() as db:
            db.execute("DELETE FROM projects WHERE id=?", (str(project),))


@app.post("/api/projects/{project}/source/{kind}")
def source(request: Request, project: UUID, kind: Literal["lead", "instrumental", "reference"],
           file: UploadFile):
    with lock_for(project), render_slots:
        state, directory = load(request, project)
        uid = str(uuid4())
        folder = directory / uid
        folder.mkdir()
        raw = folder / "original"
        try:
            size = 0
            with raw.open("xb") as output:
                while chunk := file.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > 100 * 1024 * 1024:
                        raise HTTPException(413, "The maximum upload size is 100 MB.")
                    output.write(chunk)
            raw.chmod(0o400)
            wav = folder / "source.wav"
            RecordingEngine().ingest(raw, wav)
            metadata = info(wav, f"/api/projects/{project}/media/{uid}")
            metadata["name"] = (file.filename or "Recording")[:120]
            metadata["original_url"] = f"/api/projects/{project}/media/{uid}/original"
            state["sources"][kind] = metadata
            if kind != "reference":
                state.update(active=None, tracks={})
            return save(project, state)
        except Exception:
            shutil.rmtree(folder)
            raise


def stem_paths(state: dict, directory: Path):
    return {name: directory.joinpath(*metadata["url"].split("/")[-2:])
            for name, metadata in state["tracks"].items()}


def render_mix(directory: Path, project: UUID, state: dict, channels: list[Channel], folder: Path):
    mix, wav, mp3 = (folder / name for name in ("mix.tmp.wav", "master.wav", "master.mp3"))
    MixingEngine().mix(stem_paths(state, directory), channels, mix)
    mastering.master(mix, wav)
    mix.unlink()
    QualityControlEngine().verify(wav)
    mastering.mp3(wav, mp3)
    prefix = f"/api/projects/{project}/media/{folder.name}"
    return {"master": info(wav, prefix), "mp3": f"{prefix}/master.mp3"}


@app.post("/api/projects/{project}/produce")
def produce(request: Request, project: UUID, body: ProduceInput):
    with lock_for(project), render_slots:
        state, directory = load(request, project)
        sources = state["sources"]
        if "lead" not in sources:
            raise HTTPException(409, "Record or upload a vocal take first.")
        vocal = directory.joinpath(*sources["lead"]["url"].split("/")[-2:])
        analyzed = analysis_engine.analyze(vocal)
        plan = Plan.model_validate(producer.plan(analyzed, body.style, body.instruction))
        folder = directory / str(uuid4())
        folder.mkdir()
        prefix = f"/api/projects/{project}/media/{folder.name}"
        try:
            tracks = {}
            for layer in plan.layers:
                if layer.end <= layer.start or layer.end > analyzed.duration + .02:
                    raise ValueError("Producer returned an invalid layer range.")
                output = folder / f"{layer.track}.wav"
                VocalProductionEngine().render(vocal, output, plan, layer, analyzed)
                tracks[layer.track] = info(output, prefix)
            if "instrumental" in sources:
                instrumental = directory.joinpath(*sources["instrumental"]["url"].split("/")[-2:])
                output = folder / "instrumental.wav"
                MusicalArrangementEngine().arrange(instrumental, output)
                tracks["instrumental"] = info(output, prefix)
            channels = [Channel(track=track, gain=DEFAULT_GAIN[track]) for track in tracks]
            state.update(tracks=tracks, style=body.style)
            result = render_mix(directory, project, state, channels, folder)
            version = dict(id=folder.name, style=body.style, plan=plan.model_dump(),
                           instruction=body.instruction, tracks=tracks, sources=sources.copy(),
                           channels=[c.model_dump() for c in channels], **result)
            state["versions"].append(version)
            state["active"] = version
            memory.remember(request.state.owner, body.style)
            return save(project, state)
        except Exception:
            shutil.rmtree(folder)
            raise


@app.post("/api/projects/{project}/mix")
def remix(request: Request, project: UUID, body: MixInput):
    with lock_for(project), render_slots:
        state, directory = load(request, project)
        if not state["active"]:
            raise HTTPException(409, "Produce your song first.")
        if set(c.track for c in body.channels) != set(state["tracks"]):
            raise HTTPException(409, "Track list changed. Reload the project.")
        folder = directory / str(uuid4())
        folder.mkdir()
        try:
            result = render_mix(directory, project, state, body.channels, folder)
            version = dict(state["active"], id=folder.name, **result,
                           channels=[c.model_dump() for c in body.channels])
            state["versions"].append(version)
            state["active"] = version
            return save(project, state)
        except Exception:
            shutil.rmtree(folder)
            raise


@app.post("/api/projects/{project}/restore/{version}")
def restore(request: Request, project: UUID, version: UUID):
    with lock_for(project):
        state, _ = load(request, project)
        selected = next((v for v in state["versions"] if v["id"] == str(version)), None)
        if not selected:
            raise HTTPException(404, "Version not found.")
        state.update(active=selected, tracks=selected["tracks"], style=selected["style"],
                     sources=selected["sources"])
        return save(project, state)


@app.api_route("/api/projects/{project}/media/{folder}/{name}", methods=["GET", "HEAD"])
def media(request: Request, project: UUID, folder: UUID, name: str, download: bool = False):
    _, directory = load(request, project)
    if name not in {"original", "source.wav", "master.wav", "master.mp3",
                    *(f"{track}.wav" for track in DEFAULT_GAIN)}:
        raise HTTPException(404)
    path = directory / str(folder) / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, filename=name if download or name == "original" else None,
                        media_type="audio/wav" if name.endswith(".wav") else
                        "audio/mpeg" if name.endswith(".mp3") else "application/octet-stream")


dist = Path(os.getenv("TWNN_FRONTEND", "frontend/dist"))
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
