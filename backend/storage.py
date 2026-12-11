"""Private media storage. SQLite and render scratch space stay on the studio volume."""
import json
import os
import shutil
from pathlib import Path


class StorageError(Exception):
    pass


class SupabaseStorage:
    def __init__(self, data: Path):
        self.data = data
        self.bucket = os.getenv("TWNN_STORAGE_BUCKET")
        self.client = None
        endpoint = os.getenv("TWNN_STORAGE_ENDPOINT")
        if not self.bucket and not endpoint:
            return

        import boto3
        from botocore.config import Config

        values = {name: os.getenv(f"TWNN_STORAGE_{name}") for name in
                  ("REGION", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY")}
        if not self.bucket or not endpoint or not endpoint.startswith("https://") or not all(values.values()):
            raise RuntimeError("Configure the private Supabase bucket, HTTPS endpoint, region and both server credentials.")
        self.client = boto3.client(
            "s3", endpoint_url=endpoint, region_name=values["REGION"],
            aws_access_key_id=values["ACCESS_KEY_ID"], aws_secret_access_key=values["SECRET_ACCESS_KEY"],
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                          request_checksum_calculation="when_required",
                          response_checksum_validation="when_required",
                          connect_timeout=8, read_timeout=40, retries={"mode": "standard", "max_attempts": 2}),
        )

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def key(self, path: Path) -> str:
        return "studio/" + path.relative_to(self.data).as_posix()

    def persist(self, folder: Path) -> None:
        if self.client is None:
            return
        try:
            for path in sorted(folder.iterdir()):
                if path.is_file():
                    with path.open("rb") as source:
                        self.client.put_object(Bucket=self.bucket, Key=self.key(path), Body=source)
        except Exception as exc:
            raise StorageError("Could not save audio to private storage. Try again.") from exc

    def remove(self, path: Path) -> None:
        if self.client is None:
            return
        prefix = self.key(path) + "/"
        try:
            for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
                for item in page.get("Contents", []):
                    self.client.delete_object(Bucket=self.bucket, Key=item["Key"])
        except Exception as exc:
            raise StorageError("Could not finish deleting audio from private storage. Try again.") from exc

    def restore(self, path: Path) -> Path:
        if self.client is None or path.is_file():
            return path

        from contextlib import closing
        from tempfile import NamedTemporaryFile
        from botocore.exceptions import ClientError

        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            result = self.client.get_object(Bucket=self.bucket, Key=self.key(path))
            with closing(result["Body"]) as source:
                with NamedTemporaryFile(dir=path.parent, delete=False) as output:
                    temporary = Path(output.name)
                    try:
                        for chunk in source.iter_chunks(chunk_size=1024 * 1024):
                            output.write(chunk)
                        output.close()
                        if path.name == "original":
                            temporary.chmod(0o400)
                        temporary.replace(path)
                    finally:
                        temporary.unlink(missing_ok=True)
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in {"NoSuchKey", "404", "NotFound"}:
                raise StorageError("Could not read audio from private storage. Try again.") from exc
        except Exception as exc:
            raise StorageError("Could not read audio from private storage. Try again.") from exc
        return path


class BrokerStorage(SupabaseStorage):
    """A bucket-scoped broker issues short-lived URLs without sharing project keys."""

    PART_SIZE = 24 * 1024 * 1024
    MAX_PARTS = 32

    def __init__(self, data: Path, broker_url: str, token: str):
        from urllib.parse import urlsplit

        self.data = data
        self.url = broker_url
        self.token = token
        broker = urlsplit(broker_url)
        if broker.scheme != "https" or not broker.hostname or not token:
            raise RuntimeError("Configure the HTTPS storage broker URL and its server token.")
        self.host = broker.hostname

    @property
    def enabled(self) -> bool:
        return True

    def request(self, operation: str, path: Path):
        from urllib.request import Request, urlopen

        data = json.dumps({"operation": operation, "key": self.key(path)}).encode()
        request = Request(self.url, data=data, headers={"Authorization": f"Bearer {self.token}",
                                                       "Content-Type": "application/json"})
        with urlopen(request, timeout=30) as result:
            return json.load(result)

    def signed_url(self, operation: str, path: Path) -> str:
        from urllib.parse import urlsplit

        url = self.request(operation, path)["url"]
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname != self.host or not parsed.path.startswith("/storage/v1/"):
            raise ValueError("Unexpected signed storage URL.")
        return url

    def upload(self, path: Path, source, length: int) -> None:
        from urllib.request import Request, urlopen

        url = self.signed_url("upload", path)
        request = Request(url, data=source, method="PUT",
                          headers={"Content-Length": str(length),
                                   "Content-Type": "application/octet-stream"})
        with urlopen(request, timeout=90):
            pass

    @staticmethod
    def part_path(path: Path, index: int) -> Path:
        return path.with_name(f"{path.name}.part-{index:03d}")

    @staticmethod
    def manifest_path(path: Path) -> Path:
        return path.with_name(f"{path.name}.parts.json")

    def persist(self, folder: Path) -> None:
        try:
            for path in sorted(folder.iterdir()):
                if not path.is_file():
                    continue
                size = path.stat().st_size
                with path.open("rb") as source:
                    if size <= self.PART_SIZE:
                        self.upload(path, source, size)
                        continue
                    count = (size + self.PART_SIZE - 1) // self.PART_SIZE
                    if count > self.MAX_PARTS:
                        raise ValueError("Audio exceeds the supported storage size.")
                    for index in range(count):
                        part = source.read(self.PART_SIZE)
                        self.upload(self.part_path(path, index), part, len(part))
                    manifest = json.dumps({"parts": count, "size": size}).encode()
                    self.upload(self.manifest_path(path), manifest, len(manifest))
        except Exception as exc:
            raise StorageError("Could not save audio to private storage. Try again.") from exc

    def remove(self, path: Path) -> None:
        try:
            self.request("remove", path)
        except Exception as exc:
            raise StorageError("Could not finish deleting audio from private storage. Try again.") from exc

    def download(self, path: Path, output) -> bool:
        from urllib.error import HTTPError
        from urllib.request import urlopen

        try:
            with urlopen(self.signed_url("download", path), timeout=90) as source:
                shutil.copyfileobj(source, output, length=1024 * 1024)
        except HTTPError as exc:
            if exc.code == 404:
                return False
            raise
        return True

    def restore(self, path: Path) -> Path:
        from io import BytesIO
        from tempfile import NamedTemporaryFile

        if path.is_file():
            return path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, delete=False) as output:
                temp = Path(output.name)
                try:
                    if not self.download(path, output):
                        manifest = BytesIO()
                        if not self.download(self.manifest_path(path), manifest):
                            return path
                        data = json.loads(manifest.getvalue())
                        count, size = data["parts"], data["size"]
                        if not isinstance(count, int) or not 2 <= count <= self.MAX_PARTS:
                            raise ValueError("Invalid audio part count.")
                        for index in range(count):
                            if not self.download(self.part_path(path, index), output):
                                raise ValueError("Missing audio part.")
                        if output.tell() != size:
                            raise ValueError("Incomplete stored audio.")
                    output.close()
                    if path.name == "original":
                        temp.chmod(0o400)
                    temp.replace(path)
                finally:
                    temp.unlink(missing_ok=True)
        except Exception as exc:
            raise StorageError("Could not read audio from private storage. Try again.") from exc
        return path


def configured_storage(data: Path) -> SupabaseStorage:
    url = os.getenv("TWNN_STORAGE_BROKER_URL")
    token = os.getenv("TWNN_STORAGE_BROKER_TOKEN")
    if url or token:
        return BrokerStorage(data, url or "", token or "")
    return SupabaseStorage(data)
