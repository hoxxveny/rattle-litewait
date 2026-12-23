"""Object storage for file bodies, logs and build artifacts.

Production uses any S3-compatible store (MinIO, Cloudflare R2, AWS S3). Development and tests can use a
local folder. Keys never come from user input directly: they are built from hashes and IDs.
"""

import hashlib
import os
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Iterator

from .config import get_settings

_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,250}$")


def check_key(key: str) -> str:
    if not _KEY.match(key) or ".." in key or "//" in key:
        raise ValueError(f"invalid storage key: {key!r}")
    return key


def blob_key(sha256: str) -> str:
    return f"blobs/{sha256[:2]}/{sha256}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class BlobStore(ABC):
    @abstractmethod
    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None: ...

    @abstractmethod
    def put_file(self, key: str, path: Path, content_type: str = "application/octet-stream") -> None: ...

    @abstractmethod
    def get_bytes(self, key: str) -> bytes: ...

    @abstractmethod
    def iter_chunks(self, key: str, chunk_size: int = 1 << 16) -> Iterator[bytes]: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    def health(self) -> bool:
        try:
            self.exists("health/check")
            return True
        except Exception:
            return False


class LocalStore(BlobStore):
    def __init__(self, root: str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / check_key(key)).resolve()
        if not str(path).startswith(str(self.root.resolve()) + os.sep):
            raise ValueError("key escapes storage root")
        return path

    def put_bytes(self, key, data, content_type="application/octet-stream"):
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)

    def put_file(self, key, path, content_type="application/octet-stream"):
        self.put_bytes(key, Path(path).read_bytes(), content_type)

    def get_bytes(self, key):
        return self._path(key).read_bytes()

    def iter_chunks(self, key, chunk_size=1 << 16):
        with self._path(key).open("rb") as handle:
            while chunk := handle.read(chunk_size):
                yield chunk

    def exists(self, key):
        return self._path(key).exists()

    def delete(self, key):
        path = self._path(key)
        if path.exists():
            path.unlink()


class S3Store(BlobStore):
    def __init__(self):
        import boto3

        settings = get_settings()
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
        )

    def ensure_bucket(self) -> None:
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except Exception:
            self.client.create_bucket(Bucket=self.bucket)

    def put_bytes(self, key, data, content_type="application/octet-stream"):
        self.client.put_object(Bucket=self.bucket, Key=check_key(key), Body=data, ContentType=content_type)

    def put_file(self, key, path, content_type="application/octet-stream"):
        self.client.upload_file(str(path), self.bucket, check_key(key), ExtraArgs={"ContentType": content_type})

    def get_bytes(self, key):
        return self.client.get_object(Bucket=self.bucket, Key=check_key(key))["Body"].read()

    def iter_chunks(self, key, chunk_size=1 << 16):
        body = self.client.get_object(Bucket=self.bucket, Key=check_key(key))["Body"]
        yield from body.iter_chunks(chunk_size)

    def exists(self, key):
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=check_key(key))
            return True
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=check_key(key))


_store: BlobStore | None = None


def get_store() -> BlobStore:
    global _store
    if _store is None:
        settings = get_settings()
        if settings.storage_backend == "s3":
            store = S3Store()
            store.ensure_bucket()
            _store = store
        else:
            _store = LocalStore(settings.storage_local_dir)
    return _store


def reset_store() -> None:
    global _store
    _store = None
