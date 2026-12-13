"""Object storage behind one small interface. Keys are always ``<tenant_id>/document/<id>`` so one company's files never share a path with another's."""
from __future__ import annotations

import io
import logging
import os
from pathlib import Path

from app.config import Settings

log = logging.getLogger("services.storage")


class StorageError(Exception):
    pass


class LocalStorage:
    """Files on disk: development and tests."""

    def __init__(self, root: str):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise StorageError("bad key")
        return p

    def put(self, key: str, data: bytes, content_type: str) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError as exc:
            raise StorageError("missing") from exc

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class B2Storage:
    """Backblaze B2 through the native b2sdk (the choice recorded in DMS ADR-0001). Authorises lazily and again if the session expires."""

    def __init__(self, key_id: str, app_key: str, bucket: str):
        self.key_id, self.app_key, self.bucket_name = key_id, app_key, bucket
        self._bucket = None

    def _b(self):
        if self._bucket is None:
            from b2sdk.v2 import B2Api, InMemoryAccountInfo

            api = B2Api(InMemoryAccountInfo())
            api.authorize_account("production", self.key_id, self.app_key)
            self._api, self._bucket = api, api.get_bucket_by_name(self.bucket_name)
        return self._bucket

    def _run(self, fn):
        try:
            return fn(self._b())
        except StorageError:
            raise
        except Exception as exc:  # noqa: BLE001
            self._bucket = None  # re-authorise next time
            log.error("backblaze call failed: %s", type(exc).__name__)
            raise StorageError("storage unavailable") from exc

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self._run(lambda b: b.upload_bytes(data, key, content_type=content_type))

    def get(self, key: str) -> bytes:
        def go(b):
            buf = io.BytesIO()
            b.download_file_by_name(key).save(buf)
            return buf.getvalue()
        return self._run(go)

    def delete(self, key: str) -> None:
        def go(b):
            info = b.get_file_info_by_name(key)
            self._api.delete_file_version(info.id_, key)
        self._run(go)


def make_storage(s: Settings):
    if s.storage_provider == "backblaze":
        return B2Storage(s.b2_key_id, s.b2_app_key, s.b2_bucket)
    return LocalStorage(s.local_storage_dir)
