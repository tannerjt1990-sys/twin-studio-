"""Exercise Supabase-compatible object requests without live credentials."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import boto3
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber

from backend.storage import SupabaseStorage


def main():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        media = root / "project" / "take" / "original"
        media.parent.mkdir(parents=True)
        audio = b"unchanged audio"
        media.write_bytes(audio)
        store = SupabaseStorage(root)
        store.bucket = "private-bucket"
        store.client = boto3.client("s3", region_name="us-east-2",
                                    aws_access_key_id="test", aws_secret_access_key="test")
        key = "studio/project/take/original"
        request = {"Bucket": store.bucket, "Key": key}
        with Stubber(store.client) as mock:
            mock.add_response("put_object", {}, {**request, "Body": ANY})
            store.persist(media.parent)
            media.unlink()
            mock.add_response("get_object", {"Body": StreamingBody(BytesIO(audio), len(audio))}, request)
            assert store.restore(media).read_bytes() == audio
            mock.add_response("list_objects_v2", {"Contents": [{"Key": key}]},
                              {"Bucket": store.bucket, "Prefix": "studio/project/"})
            mock.add_response("delete_object", {}, request)
            store.remove(root / "project")
            mock.assert_no_pending_responses()
    print("Passed S3 upload, restore and project deletion against protocol stubs.")


if __name__ == "__main__":
    main()
