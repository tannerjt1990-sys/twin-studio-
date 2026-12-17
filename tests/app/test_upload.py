import io
import wave

from fastapi.testclient import TestClient
import pytest


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    monkeypatch = pytest.MonkeyPatch()
    tmp_path = tmp_path_factory.mktemp("studio")
    monkeypatch.setenv("TWNN_DATA", str(tmp_path))
    from backend import app
    with TestClient(app.app) as client:
        client.get("/api/projects")
        project = client.post("/api/projects", json={"title": "Upload check"}).json()
        yield client, "/api/projects/" + project["id"]
    monkeypatch.undo()


def silent_file():
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 48000, 0, "NONE", ""))
        wav.writeframes(bytes(96000))
    return {"file": ("silent.wav", data.getvalue())}


def test_silent_take_keeps_projects_readable(studio):
    client, project = studio
    files = silent_file()
    upload = client.post(project + "/source/lead", files=files)
    assert upload.status_code == 200
    source = upload.json()["sources"]["lead"]
    assert source["processing"]["noise_floor_db"] is None
    assert source["url"] == source["level_url"]
    assert client.get(source["original_url"]).content == files["file"][1]
    assert client.get("/api/projects").status_code == 200


def test_queued_upload_owns_file_and_tracks_cleaning(studio, monkeypatch):
    from threading import Event
    from backend import app

    client, project = studio
    started, release = Event(), Event()
    process = app.vocal_cleanup.process_take

    def delayed(*args):
        started.set()
        assert release.wait(10)
        return process(*args)

    monkeypatch.setattr(app.vocal_cleanup, "process_take", delayed)
    files = silent_file()
    try:
        queued = client.post(project + "/source/lead?background=true", files=files)
        assert queued.status_code == 202
        path = project + "/jobs/" + queued.json()["job"]
        assert started.wait(10)
        running = client.get(path).json()
        assert running["stage"] == "cleaning" and running["project"] is None
        with TestClient(app.app) as stranger:
            assert stranger.get(path).status_code == 404
    finally:
        release.set()
    result = wait_job(client, path)
    assert result["status"] == "complete"
    source = result["project"]["sources"]["lead"]
    assert client.get(source["original_url"]).content == files["file"][1]


def wait_job(client, path):
    import time
    for _ in range(200):
        status = client.get(path).json()
        if status["status"] != "running":
            return status
        time.sleep(.05)
    pytest.fail("Cleanup did not finish")


def test_failed_upload_leaves_project_unchanged(studio):
    client, project = studio
    before = client.get("/api/projects").json()
    job = client.post(project + "/source/lead?background=true", files={"file": ("invalid.wav", b"invalid")})
    result = wait_job(client, project + "/jobs/" + job.json()["job"])
    assert result["status"] == "failed" and result["error"]
    assert client.get("/api/projects").json() == before


def test_queued_speaker_uses_only_monitored_vocal(studio, monkeypatch):
    from backend import app

    client, project = studio
    files = silent_file()
    client.post(project + "/source/instrumental", files=files).raise_for_status()
    lane = client.post(project + "/tracks", json={"label": "Verse 1"}).json()["lanes"][-1]["id"]
    vocal = client.post(project + "/source/" + lane, files=files, data={"monitor": "none", "offset": ".3"})
    url = vocal.json()["sources"][lane]["url"]
    refs = []
    process = app.vocal_cleanup.process_take

    def inspect(wav, folder, beat, nominal, monitored):
        refs.append((beat, [(path.parent.name, path.name, offset) for path, offset in monitored]))
        return process(wav, folder, beat, nominal, monitored)

    monkeypatch.setattr(app.vocal_cleanup, "process_take", inspect)
    queued = client.post(project + "/source/lead?background=true", files=files, data={
        "monitor": "speaker", "monitor_beat": "false", "monitor_tracks": f"{lane},{lane},lead,unknown,instrumental",
    })
    assert wait_job(client, project + "/jobs/" + queued.json()["job"])["status"] == "complete"
    assert refs == [(None, [(*url.split("/")[-2:], .3)])]
