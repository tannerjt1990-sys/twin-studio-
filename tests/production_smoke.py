"""Render and inspect a real, reproducible spoken-word mix through the studio API."""
import argparse
import json
import math
import random
import shutil
import subprocess
import sys
import time
import wave
from array import array
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4


def write_beat(path: Path) -> None:
    """Original six-bar backing track generated entirely from oscillators and seeded noise."""
    rate = 22050
    random_noise = random.Random(42)
    samples = array("h")
    bass_notes = (55, 65.406, 49, 55, 55, 65.406)
    for index in range(12 * rate):
        t = index / rate
        beat = int(t * 2)
        phase = t % .5
        hat = (random_noise.random() * 2 - 1) * math.exp(-(t % .25) * 82) * .045
        bass = math.sin(math.tau * bass_notes[beat // 4] * t) * math.exp(-phase * 7) * .13
        if beat % 2 == 0:
            drum = math.sin(math.tau * (45 * phase + 1.9 * (1 - math.exp(-phase * 48)))) * math.exp(-phase * 24) * .30
        else:
            drum = (random_noise.random() * 2 - 1) * math.exp(-phase * 21) * .19
        samples.append(round((drum + bass + hat) * 32767))
    if sys.byteorder != "little":
        samples.byteswap()
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        output.writeframes(samples.tobytes())


class Session:
    def __init__(self, address: str):
        self.address = address.rstrip("/")
        self.client = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(self, path: str, method: str = "GET", data=None, content_type: str = "application/json"):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        headers = {"Content-Type": content_type} if data is not None else {}
        return self.client.open(Request(self.address + path, data, headers, method=method), timeout=90)

    def json(self, path, method="GET", data=None):
        with self.request(path, method, data) as response:
            return json.load(response)

    def upload(self, path: str, audio: Path):
        boundary = str(uuid4())
        multipart = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{audio.name}"\r\n'
                     'Content-Type: audio/wav\r\n\r\n').encode()
        multipart += audio.read_bytes() + f'\r\n--{boundary}--\r\n'.encode()
        with self.request(path, "POST", multipart, f"multipart/form-data; boundary={boundary}") as response:
            return json.load(response)

    def download(self, path: str, target: Path):
        with self.request(path) as response, target.open("wb") as output:
            shutil.copyfileobj(response, output)


def probe(path: Path):
    result = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,sample_rate,channels,bit_rate:format=duration",
         "-of", "json", str(path)], text=True,
    )
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"], check=True)
    return json.loads(result)



def pcm(path: Path, start: str = "0", duration: str = "1") -> bytes:
    return subprocess.check_output(
        ["ffmpeg", "-v", "error", "-ss", start, "-i", str(path), "-t", duration,
         "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
    )


def wait_for_job(session: Session, project: str, job: str):
    stages = []
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        result = session.json(f"{project}/jobs/{job}")
        stage = result["stage"]
        if not stages or stages[-1] != stage:
            stages.append(stage)
        if result["status"] != "running":
            return result, stages
        time.sleep(.05)
    raise TimeoutError("Production didn't finish within 90 seconds.")


def run(address: str, voice: Path, directory: Path, layers: bool = False, reference: Path | None = None):
    directory.mkdir(parents=True, exist_ok=True)
    beat = directory / "instrumental.wav"
    write_beat(beat)
    session = Session(address)
    session.json("/api/projects")
    project_id = session.json("/api/projects", "POST", {"title": "Production smoke test"})["id"]
    project = f"/api/projects/{project_id}"
    try:
        empty = session.json(f"{project}/jobs/produce", "POST", {"style": "Clean"})
        failure, _ = wait_for_job(session, project, empty["job"])
        assert failure["status"] == "failed" and "vocal" in failure["error"]
        lane = session.json(f"{project}/tracks", "POST", {"label": "Verse 1"})["lanes"][0]["id"]
        uploaded = session.upload(f"{project}/source/{lane}", voice)
        session.upload(f"{project}/source/instrumental", beat)
        if reference:
            session.upload(f"{project}/source/reference", reference)
        requested_layers = ["highs", "lows", "doubles", "harmonies", "adlibs"] if layers else []
        job = session.json(f"{project}/jobs/produce", "POST", {
            "style": "Warm", "instruction": "brighter vocal, keep it dry, denoise",
            "generated_layers": requested_layers, "layer_source": lane if layers else None,
        })["job"]
        result, stages = wait_for_job(session, project, job)
        assert result["status"] == "complete", result.get("error")
        order = ["queued", "analyzing", "planning", "rendering", "mixing", "mastering", "verifying", "encoding", "saving"]
        assert [order.index(stage) for stage in stages] == sorted({order.index(stage) for stage in stages})
        active = result["project"]["active"]
        assert active["plan"]["ambience"] == 0 and active["plan"]["presence_db"] > 0
        assert set(active["tracks"]) == {lane, "instrumental", *requested_layers}
        assert active["generated_layers"] == requested_layers
        assert active["plan"]["noise_reduction_db"] == 10
        assert -70 < active["quality"]["integrated_lufs"] < 0
        assert active["quality"]["true_peak_dbtp"] <= -1
        assert active["mastering_provider"] == ("matchering" if reference else "ffmpeg")
        for role in requested_layers:
            item = active["tracks"][role]
            assert item["generated_from"] == lane
            stem = directory / f"generated-{role}.wav"
            session.download(item["url"], stem)
            assert probe(stem)["streams"][0]["codec_name"] == "pcm_s16le"
            signal = array("h", pcm(stem, duration="12"))
            if sys.byteorder != "little":
                signal.byteswap()
            assert max(map(abs, signal)) > 100, role
            assert pcm(stem, duration="12") != pcm(voice, duration="12"), role
        if layers:
            mix = [channel | {"solo": channel["track"] == "harmonies"} for channel in active["channels"]]
            remix = session.json(f"{project}/jobs/mix", "POST", {"channels": mix})["job"]
            remixed, _ = wait_for_job(session, project, remix)
            assert remixed["status"] == "complete"
            restored = session.json(f"{project}/restore/{active['id']}", "POST")
            assert restored["active"]["id"] == active["id"]
            approved = session.json(f"{project}/versions/{active['id']}/approve", "POST")
            assert approved == {"style": "Warm"}
            follow_up = session.json("/api/projects", "POST", {"title": "Default style check"})
            try:
                assert follow_up["style"] == "Warm" and not follow_up["lanes"]
            finally:
                with session.request(f"/api/projects/{follow_up['id']}", "DELETE"):
                    pass
        original = directory / "original-vocal.wav"
        processed = directory / "processed-vocal.wav"
        master = directory / "finished-mix.wav"
        mp3 = directory / "finished-mix.mp3"
        session.download(uploaded["sources"][lane]["original_url"], original)
        assert original.read_bytes() == voice.read_bytes()
        session.download(active["tracks"][lane]["url"], processed)
        session.download(active["master"]["url"], master)
        session.download(active["mp3"], mp3)
        assert pcm(processed) != pcm(original), "The processed vocal must change decoded samples."
        tail = array("h", pcm(master, "11.25"))
        if sys.byteorder != "little":
            tail.byteswap()
        assert tail and max(map(abs, tail)) > 100, "Backing audio must remain after the speech ends."
        assert probe(processed)["streams"][0]["codec_name"] == "pcm_s16le"
        wav_info, mp3_info = probe(master), probe(mp3)
        assert wav_info["streams"][0]["codec_name"] == "pcm_s24le"
        assert mp3_info["streams"][0]["codec_name"] == "mp3"
        assert mp3_info["streams"][0]["bit_rate"] == "256000"
        assert abs(float(wav_info["format"]["duration"]) - 12) < .05
        print(json.dumps({"stages_observed": stages, "quality": active["quality"],
                          "generated_layers": requested_layers, "wav": wav_info, "mp3": mp3_info}, indent=2))
    finally:
        with session.request(project, "DELETE"):
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:3000")
    parser.add_argument("--voice", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--layers", action="store_true")
    parser.add_argument("--reference", type=Path, help="Exercise a server with Matchering configured.")
    args = parser.parse_args()
    run(args.url, args.voice, args.output, args.layers, args.reference)
