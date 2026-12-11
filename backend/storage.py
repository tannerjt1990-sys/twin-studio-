"""Private media storage. SQLite and render scratch space stay on the studio volume."""
import os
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
