"""Opt-in adapters for self-hosted model servers."""
import json
import os
import shutil
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .engines import Analysis, Plan, Style


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


class ModelServer:
    def __init__(self, url: str, token: str):
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.query or parsed.fragment:
            raise ValueError("Set a valid model server URL.")
        self.url = url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.opener = build_opener(NoRedirect())

    def request(self, path: str, data: dict | None = None):
        headers = dict(self.headers)
        if data is not None:
            headers["Content-Type"] = "application/json"
        return self.opener.open(Request(self.url + path, json.dumps(data).encode() if data is not None else None,
                                        headers=headers), timeout=180)

    def json(self, path: str, data: dict):
        with self.request(path, data) as response:
            return json.load(response)


class ChatProducer:
    def __init__(self, server: ModelServer, model: str):
        self.server = server
        self.model = model

    def plan(self, analysis: Analysis, style: Style, instruction: str) -> Plan:
        system = (
            "Plan audio edits only. Preserve the complete lead from 0 to duration, pitch 0, pan 0, "
            "delay 0. Durations use seconds. Choose optional quiet layers and beat cut, no rewritten "
            "lyrics. Return only JSON matching this schema: " + json.dumps(Plan.model_json_schema())
        )
        try:
            result = self.server.json("/chat/completions", {
                "model": self.model, "temperature": .2, "max_tokens": 2400,
                "chat_template_kwargs": {"enable_thinking": False},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": json.dumps({
                        "analysis": analysis.model_dump(exclude={"peaks", "phrases"}),
                        "phrase_ranges": analysis.phrases[:40], "style": style, "instruction": instruction,
                    })},
                ],
            })
            content = result["choices"][0]["message"]["content"].strip()
            if content.startswith("```"):
                content = content.split("\n", 1)[1].rsplit("```", 1)[0]
            return Plan.model_validate_json(content)
        except (URLError, ValueError, KeyError, IndexError, AttributeError, TimeoutError) as exc:
            raise ValueError("The configured producer returned no valid production plan.") from exc


class AceArrangement:
    def __init__(self, server: ModelServer, model: str, language_model: str):
        self.server = server
        self.model = model
        self.language_model = language_model

    def generate(self, style: Style, description: str, destination: Path) -> None:
        try:
            task = self.server.json("/release_task", {
                "task_type": "text2music", "audio_format": "wav", "batch_size": 1,
                "model": self.model, "lyrics": "[Instrumental]",
                "prompt": f"{style} instrumental accompaniment, no vocals. {description}",
                "thinking": bool(self.language_model),
                **({"lm_model_path": self.language_model} if self.language_model else {}),
            })
            task_id = task["data"]["task_id"]
            deadline = time.monotonic() + 480
            while time.monotonic() < deadline:
                response = self.server.json("/query_result", {"task_id_list": [task_id]})
                row = response["data"][0]
                if row["status"] == 2:
                    break
                if row["status"] == 1:
                    file = json.loads(row["result"])[0]["file"]
                    parsed = urlparse(file)
                    if parsed.path != "/v1/audio" or not parsed.query or parsed.netloc or parsed.scheme:
                        raise ValueError("Unexpected generation download path.")
                    with self.server.request(file) as incoming, destination.open("xb") as output:
                        shutil.copyfileobj(incoming, output)
                    return
                time.sleep(3)
        except (URLError, ValueError, IndexError, TypeError, KeyError, TimeoutError) as exc:
            raise ValueError("The accompaniment provider did not return usable audio.") from exc
        raise ValueError("Accompaniment generation failed or timed out.")


def configured_producer(fallback):
    url = os.getenv("TWNN_PRODUCER_URL")
    if not url:
        return fallback
    return ChatProducer(ModelServer(url, os.getenv("TWNN_PRODUCER_TOKEN", "")), os.environ["TWNN_PRODUCER_MODEL"])


def configured_arrangement():
    url = os.getenv("TWNN_ACE_URL")
    if not url:
        return None
    return AceArrangement(ModelServer(url, os.getenv("TWNN_ACE_TOKEN", "")), os.environ["TWNN_ACE_MODEL"],
                          os.getenv("TWNN_ACE_LM", ""))
