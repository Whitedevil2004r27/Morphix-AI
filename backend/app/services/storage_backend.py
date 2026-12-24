"""Private media storage abstraction supporting local private filesystem and future S3-compatible stores.

All buckets/directories must remain strictly private. Object access is always
authorized through server-side anonymous workspace ownership checks.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol
from uuid import UUID

from fastapi import HTTPException


class StorageBackend(Protocol):
    backend_name: str

    def object_key(self, category: str, object_id: str, suffix: str = "") -> str: ...
    def local_path(self, category: str, object_id: str, suffix: str = "") -> Path: ...
    def put_file_atomic(self, src_path: Path, category: str, object_id: str, suffix: str = "") -> str: ...
    def exists(self, category: str, object_id: str, suffix: str = "") -> bool: ...
    def delete(self, category: str, object_id: str, suffix: str = "") -> bool: ...


_VALID_CATEGORIES = ("uploads", "references", "temporary", "outputs")


class LocalStorageBackend:
    """Private local filesystem storage with UUID-only names and symlink/reparse guards."""

    backend_name = "local"

    def __init__(self, root: Path):
        self.root = root.resolve()

    def object_key(self, category: str, object_id: str, suffix: str = "") -> str:
        if category not in _VALID_CATEGORIES:
            raise ValueError(f"Unsupported storage category: {category}")
        safe_id = str(UUID(str(object_id)))
        if suffix and not suffix.startswith("."):
            raise ValueError("Suffix must start with '.'")
        if any(ch in suffix for ch in ("/", "\\", "..")):
            raise ValueError("Unsafe suffix")
        return f"{category}/{safe_id}{suffix}"

    def local_path(self, category: str, object_id: str, suffix: str = "") -> Path:
        key = self.object_key(category, object_id, suffix)
        folder = self.root / category
        target = self.root / key
        if (
            self.root.resolve() != self.root
            or folder.resolve() != folder
            or target.is_symlink()
            or target.resolve().parent != folder
        ):
            raise HTTPException(400, "Unsafe storage path")
        return target

    def put_file_atomic(self, src_path: Path, category: str, object_id: str, suffix: str = "") -> str:
        target = self.local_path(category, object_id, suffix)
        os.replace(src_path, target)
        return self.object_key(category, object_id, suffix)

    def exists(self, category: str, object_id: str, suffix: str = "") -> bool:
        return self.local_path(category, object_id, suffix).is_file()

    def delete(self, category: str, object_id: str, suffix: str = "") -> bool:
        target = self.local_path(category, object_id, suffix)
        if not target.exists():
            return False
        target.unlink(missing_ok=True)
        return True


class S3StorageBackend:
    """Private S3-compatible object storage adapter for future public deployment.

    Requires optional `boto3` dependency and private bucket configuration
    (`BlockPublicAcls`, `IgnorePublicAcls`, `BlockPublicPolicy`, `RestrictPublicBuckets`).
    Never exposes a public bucket URL.
    """

    backend_name = "s3"

    def __init__(
        self,
        *,
        bucket: str,
        prefix: str = "morphix-private",
        endpoint_url: str | None = None,
        acl: str | None = None,
        sse: str | None = "AES256",
        client=None,
    ):
        if not bucket or any(ch.isspace() for ch in bucket):
            raise ValueError("Invalid S3 bucket name")
        if acl is not None and acl != "private":
            raise ValueError("S3StorageBackend forbids non-private ACLs")
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.endpoint_url = endpoint_url
        self.acl = acl
        self.sse = sse
        self._injected_client = client

    def object_key(self, category: str, object_id: str, suffix: str = "") -> str:
        if category not in _VALID_CATEGORIES:
            raise ValueError(f"Unsupported storage category: {category}")
        safe_id = str(UUID(str(object_id)))
        if suffix and (not suffix.startswith(".") or any(ch in suffix for ch in ("/", "\\", ".."))):
            raise ValueError("Unsafe suffix")
        rel = f"{category}/{safe_id}{suffix}"
        return f"{self.prefix}/{rel}" if self.prefix else rel

    def _client(self):
        if self._injected_client is not None:
            return self._injected_client
        try:
            import boto3  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "S3 storage backend requires optional 'boto3' package (not installed in local research profile)."
            ) from exc
        kwargs = {"endpoint_url": self.endpoint_url} if self.endpoint_url else {}
        return boto3.client("s3", **kwargs)

    def local_path(self, category: str, object_id: str, suffix: str = "") -> Path:
        raise NotImplementedError("S3StorageBackend stores objects remotely; stage to local temp for processing.")

    def _extra_args(self) -> dict[str, str]:
        # Modern AWS S3 (BucketOwnerEnforced) and Cloudflare R2 reject ACL headers;
        # only send ACL when explicitly configured to 'private'.
        extra: dict[str, str] = {}
        if self.acl:
            extra["ACL"] = self.acl
        if self.sse:
            extra["ServerSideEncryption"] = self.sse
        return extra

    def put_file_atomic(self, src_path: Path, category: str, object_id: str, suffix: str = "") -> str:
        key = self.object_key(category, object_id, suffix)
        extra = self._extra_args()
        kwargs = {"ExtraArgs": extra} if extra else {}
        self._client().upload_file(str(src_path), self.bucket, key, **kwargs)
        return key

    def download_to_file(self, category: str, object_id: str, dst_path: Path, suffix: str = "") -> Path:
        key = self.object_key(category, object_id, suffix)
        self._client().download_file(self.bucket, key, str(dst_path))
        return dst_path

    def exists(self, category: str, object_id: str, suffix: str = "") -> bool:
        key = self.object_key(category, object_id, suffix)
        try:
            self._client().head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def delete(self, category: str, object_id: str, suffix: str = "") -> bool:
        key = self.object_key(category, object_id, suffix)
        self._client().delete_object(Bucket=self.bucket, Key=key)
        return True


def build_storage_backend(cfg) -> StorageBackend:
    if cfg.storage_backend == "s3":
        return S3StorageBackend(
            bucket=cfg.s3_bucket,
            prefix=cfg.s3_prefix,
            endpoint_url=cfg.s3_endpoint_url,
            acl=cfg.s3_acl,
            sse=cfg.s3_sse,
        )
    return LocalStorageBackend(cfg.storage)
