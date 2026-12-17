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
