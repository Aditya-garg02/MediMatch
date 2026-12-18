from pathlib import Path
from uuid import UUID

import boto3

from .core import Services


class ObjectStore:
    def __init__(self, svc: Services):
        self.svc = svc
        settings = svc.settings
        self.bucket = settings.s3_bucket
        self.client = boto3.client("s3", endpoint_url=settings.s3_endpoint_url) if self.bucket else None
        self.directory: Path = settings.local_storage.resolve()
        if not self.bucket:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)

    def put(self, key: str, data: bytes) -> None:
        name = str(UUID(key))
        encrypted = self.svc.cipher.encrypt(data)
        if self.bucket:
            self.client.put_object(Bucket=self.bucket, Key=name, Body=encrypted, ContentType="application/octet-stream")
            return
        path = self.directory / name
        with path.open("xb") as stream:
            stream.write(encrypted)

    def get(self, key: str) -> bytes:
        name = str(UUID(key))
        if self.bucket:
            stream = self.client.get_object(Bucket=self.bucket, Key=name)["Body"]
            try:
                encrypted = stream.read()
            finally:
                stream.close()
        else:
            encrypted = (self.directory / name).read_bytes()
        return self.svc.cipher.decrypt(encrypted)

    def delete(self, key: str) -> None:
        name = str(UUID(key))
        if self.bucket:
            self.client.delete_object(Bucket=self.bucket, Key=name)
        else:
            (self.directory / name).unlink(missing_ok=True)
