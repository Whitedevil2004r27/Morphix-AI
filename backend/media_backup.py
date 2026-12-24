"""Media-inclusive authenticated backup, isolated restoration, and post-restore revocation enforcement.

Format Versions:
  - `MXBK02` (current default): Standard PyCA `cryptography` AES-256-GCM AEAD + scrypt KDF
    (n=32768, r=8, p=1 -> ~32 MiB memory-hard derivation), 16-byte CSPRNG salt, 12-byte
    CSPRNG GCM nonce, authenticated JSON header (AAD) covering format, KDF parameters,
    key_id, and timestamp, plus strict header/KDF/size resource bounds.
  - `MXBK01` (legacy Phase 3.3 read/migrate support): PBKDF2-HMAC-SHA256 + HMAC-SHA256-CTR
    Encrypt-then-MAC. Existing `MXBK01` archives remain readable and can be migrated to
    `MXBK02` via `migrate_backup_archive()` / `python media_backup.py migrate`.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import io
import json
import os
import secrets
import struct
import sys
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import sqlite3

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC_V1 = b"MXBK01"
MAGIC_V2 = b"MXBK02"
MAGIC = MAGIC_V2  # Current default format

# Legacy v1 constants (read/migrate compatibility only)
_V1_PBKDF2_ITERATIONS = 310_000
_V1_SALT_LEN = 16
_V1_NONCE_LEN = 16
_V1_TAG_LEN = 32

# Current v2 (AES-256-GCM + scrypt) parameters and resource-exhaustion bounds
V2_SALT_LEN = 16
V2_NONCE_LEN = 12
V2_SCRYPT_N = 2**15  # 32,768 (~32 MiB RAM, fast interactive & GPU-resistant)
V2_SCRYPT_R = 8
V2_SCRYPT_P = 1
MAX_HEADER_BYTES = 65_536
MAX_SCRYPT_N = 2**18  # Reject malicious headers attempting scrypt OOM DoS
MAX_ARCHIVE_BYTES = 2 * 1024**3  # 2 GiB safety ceiling


class BackupIntegrityError(RuntimeError):
    """Raised when archive authentication, decryption, version, or SHA-256 verification fails."""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# MXBK02 (Standard PyCA AES-256-GCM + scrypt + authenticated AAD header)
# ---------------------------------------------------------------------------


def _derive_v2_key(passphrase: str, salt: bytes, *, n: int, r: int, p: int) -> bytes:
    if n < 2**14 or n > MAX_SCRYPT_N or (n & (n - 1)) != 0:
        raise BackupIntegrityError(f"Unsupported or unsafe scrypt N parameter: {n}")
    if not (1 <= r <= 32) or not (1 <= p <= 8):
        raise BackupIntegrityError(f"Unsupported or unsafe scrypt r/p parameters: r={r}, p={p}")
    kdf = Scrypt(salt=salt, length=32, n=n, r=r, p=p)
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt_archive_bytes(
    plaintext: bytes,
    passphrase: str,
    *,
    key_id: str = "k1",
    metadata: dict[str, Any] | None = None,
) -> bytes:
    """Encrypt archive bytes into MXBK02 (AES-256-GCM + scrypt + authenticated JSON AAD header)."""
    if not passphrase:
        raise ValueError("Encryption passphrase must be non-empty")
    if len(plaintext) > MAX_ARCHIVE_BYTES:
        raise ValueError(f"Archive exceeds maximum supported size ({MAX_ARCHIVE_BYTES} bytes)")
    salt = secrets.token_bytes(V2_SALT_LEN)
    nonce = secrets.token_bytes(V2_NONCE_LEN)
    key = _derive_v2_key(
        passphrase, salt, n=V2_SCRYPT_N, r=V2_SCRYPT_R, p=V2_SCRYPT_P
    )
    header_obj: dict[str, Any] = {
        "format": "MXBK02",
        "aead": "AES-256-GCM",
        "kdf": "scrypt",
        "kdf_n": V2_SCRYPT_N,
        "kdf_r": V2_SCRYPT_R,
        "kdf_p": V2_SCRYPT_P,
        "salt_hex": salt.hex(),
        "nonce_hex": nonce.hex(),
        "key_id": str(key_id or "k1"),
        "created_at": datetime.now(UTC).isoformat(),
    }
    if metadata:
        header_obj["meta"] = metadata
    header_bytes = json.dumps(header_obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(header_bytes) > MAX_HEADER_BYTES:
        raise ValueError("Authenticated archive header exceeds maximum allowed size")
    aad = MAGIC_V2 + struct.pack(">I", len(header_bytes)) + header_bytes
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
    return aad + ciphertext


def inspect_archive_header(blob: bytes) -> dict[str, Any]:
    """Inspect version and unencrypted header metadata without decrypting."""
    if len(blob) < 6:
        raise BackupIntegrityError("Truncated archive header")
    magic = blob[:6]
    if magic == MAGIC_V2:
        if len(blob) < 10:
            raise BackupIntegrityError("Truncated MXBK02 header length")
        hdr_len = struct.unpack(">I", blob[6:10])[0]
        if hdr_len == 0 or hdr_len > MAX_HEADER_BYTES or len(blob) < 10 + hdr_len + 16:
            raise BackupIntegrityError("Invalid or truncated MXBK02 header")
        try:
            hdr = json.loads(blob[10 : 10 + hdr_len].decode("utf-8"))
        except Exception as exc:
            raise BackupIntegrityError("Malformed MXBK02 JSON header") from exc
        if not isinstance(hdr, dict) or hdr.get("format") != "MXBK02":
            raise BackupIntegrityError("Unexpected MXBK02 header content")
        return hdr
    if magic == MAGIC_V1:
        return {"format": "MXBK01", "legacy": True}
    raise BackupIntegrityError(f"Unsupported backup archive magic: {magic!r}")


# ---------------------------------------------------------------------------
# Legacy MXBK01 decryption (read/migrate compatibility only)
# ---------------------------------------------------------------------------


def _derive_v1_keys(passphrase: str, salt: bytes) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, _V1_PBKDF2_ITERATIONS, dklen=64
    )
    return dk[:32], dk[32:]


def _xor_v1_keystream(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    mv = memoryview(data)
    counter = 0
    pos = 0
    total = len(data)
    while pos < total:
        block = hmac.new(
            enc_key, nonce + struct.pack(">Q", counter), hashlib.sha256
        ).digest()
        n = min(32, total - pos)
        for i in range(n):
            out[pos + i] = mv[pos + i] ^ block[i]
        pos += n
        counter += 1
    return bytes(out)


def _encrypt_v1_legacy_for_migration_test(plaintext: bytes, passphrase: str) -> bytes:
    """Create a legacy MXBK01 blob strictly for backward-compatibility migration tests."""
    salt = secrets.token_bytes(_V1_SALT_LEN)
    nonce = secrets.token_bytes(_V1_NONCE_LEN)
    enc_key, mac_key = _derive_v1_keys(passphrase, salt)
    ct = _xor_v1_keystream(enc_key, nonce, plaintext)
    header = MAGIC_V1 + salt + nonce
    tag = hmac.new(mac_key, header + ct, hashlib.sha256).digest()
    return header + ct + tag


def _decrypt_v1(blob: bytes, passphrase: str) -> bytes:
    min_len = len(MAGIC_V1) + _V1_SALT_LEN + _V1_NONCE_LEN + _V1_TAG_LEN
    if len(blob) < min_len:
        raise BackupIntegrityError("Truncated MXBK01 archive")
    s0 = len(MAGIC_V1)
    n0 = s0 + _V1_SALT_LEN
    c0 = n0 + _V1_NONCE_LEN
    t0 = len(blob) - _V1_TAG_LEN
    salt, nonce, ct, provided_tag = blob[s0:n0], blob[n0:c0], blob[c0:t0], blob[t0:]
    enc_key, mac_key = _derive_v1_keys(passphrase, salt)
    expected_tag = hmac.new(mac_key, blob[:t0], hashlib.sha256).digest()
    if not hmac.compare_digest(provided_tag, expected_tag):
        raise BackupIntegrityError(
            "MXBK01 backup authentication failed (wrong passphrase or tampered archive)"
        )
    return _xor_v1_keystream(enc_key, nonce, ct)


def decrypt_archive_bytes(blob: bytes, passphrase: str, *, max_bytes: int = MAX_ARCHIVE_BYTES) -> bytes:
    """Authenticate and decrypt an MXBK02 (AES-256-GCM) or legacy MXBK01 archive."""
    if not passphrase:
        raise BackupIntegrityError("Decryption passphrase must be non-empty")
    if len(blob) > max_bytes:
        raise BackupIntegrityError(f"Archive exceeds maximum allowed size ({max_bytes} bytes)")
    if len(blob) < 6:
        raise BackupIntegrityError("Truncated encrypted archive")
    magic = blob[:6]
    if magic == MAGIC_V1:
        return _decrypt_v1(blob, passphrase)
    if magic != MAGIC_V2:
        raise BackupIntegrityError(f"Unsupported encrypted backup version: {magic!r}")

    hdr = inspect_archive_header(blob)
    hdr_len = struct.unpack(">I", blob[6:10])[0]
    aad_end = 10 + hdr_len
    aad = blob[:aad_end]
    ciphertext = blob[aad_end:]
    if len(ciphertext) < 16:
        raise BackupIntegrityError("Truncated MXBK02 ciphertext/tag")
    try:
        salt = bytes.fromhex(str(hdr["salt_hex"]))
        nonce = bytes.fromhex(str(hdr["nonce_hex"]))
        kdf_n = int(hdr["kdf_n"])
        kdf_r = int(hdr["kdf_r"])
        kdf_p = int(hdr["kdf_p"])
    except Exception as exc:
        raise BackupIntegrityError("Malformed MXBK02 KDF/salt/nonce fields") from exc
    if len(salt) != V2_SALT_LEN or len(nonce) != V2_NONCE_LEN:
        raise BackupIntegrityError("Invalid MXBK02 salt or nonce length")
    key = _derive_v2_key(passphrase, salt, n=kdf_n, r=kdf_r, p=kdf_p)
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise BackupIntegrityError(
            "MXBK02 AES-256-GCM authentication failed (wrong passphrase, tampered ciphertext, or tampered header)"
        ) from exc


def migrate_backup_archive(
    src_archive: Path,
    dst_archive: Path,
    *,
    old_passphrase: str,
    new_passphrase: str | None = None,
    key_id: str = "k2",
) -> dict[str, Any]:
    """Controlled migration from legacy MXBK01 -> MXBK02 or key rotation on MXBK02 -> MXBK02."""
    src_archive = Path(src_archive).resolve()
    dst_archive = Path(dst_archive).resolve()
    if src_archive == dst_archive:
        raise ValueError("Migration destination must be distinct from source archive")
    raw = src_archive.read_bytes()
    src_hdr = inspect_archive_header(raw)
    plaintext = decrypt_archive_bytes(raw, old_passphrase)
    # Verify inner tar & manifest integrity before writing migrated archive
    with tarfile.open(fileobj=io.BytesIO(plaintext), mode="r:gz") as tf:
        tf.getmember("backup_manifest.json")
    out_bytes = encrypt_archive_bytes(
        plaintext,
        new_passphrase or old_passphrase,
        key_id=key_id,
        metadata={"migrated_from": src_hdr.get("format", "unknown")},
    )
    dst_archive.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst_archive.with_suffix(dst_archive.suffix + ".tmp")
    tmp.write_bytes(out_bytes)
    os.replace(tmp, dst_archive)
    sha = _sha256_file(dst_archive)
    dst_archive.with_suffix(dst_archive.suffix + ".sha256").write_text(
        f"{sha}  {dst_archive.name}\n", encoding="utf-8"
    )
    return {
        "source_format": src_hdr.get("format"),
        "target_format": "MXBK02",
        "key_id": key_id,
        "archive_path": str(dst_archive),
        "archive_sha256": sha,
        "archive_bytes": len(out_bytes),
    }


def _is_expired(iso_str: str | None, now_dt: datetime) -> bool:
    if not iso_str:
        return False
    try:
        dt = datetime.fromisoformat(str(iso_str))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt <= now_dt
    except ValueError:
        return False


def _disallowed_owners(conn: sqlite3.Connection, now_dt: datetime) -> set[str]:
    blocked: set[str] = set()
    tables = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    if "workspaces" in tables:
        for row in conn.execute("SELECT owner, expires_at, revoked_at FROM workspaces"):
            if row["revoked_at"] is not None or _is_expired(row["expires_at"], now_dt):
                blocked.add(row["owner"])
    if "workspace_suspensions" in tables:
        for row in conn.execute("SELECT owner FROM workspace_suspensions"):
            blocked.add(row["owner"])
    return blocked


def _valid_grant_jobs(conn: sqlite3.Connection) -> set[str]:
    tables = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    if "generation_grants" not in tables or "consent_records" not in tables:
        return set()
    rows = conn.execute(
        """SELECT g.job_id FROM generation_grants g
           JOIN consent_records c ON c.id = g.grant_id"""
    ).fetchall()
    return {str(r["job_id"]) for r in rows}


def _collect_active_media(
    conn: sqlite3.Connection, now_dt: datetime
) -> tuple[list[dict[str, str]], int]:
    blocked = _disallowed_owners(conn, now_dt)
    valid_grants = _valid_grant_jobs(conn)
    objects: list[dict[str, str]] = []
    seen_keys: set[str] = set()
    excluded = 0

    tables = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }

    if "media" in tables:
        for row in conn.execute("SELECT id, owner, kind, expires_at FROM media"):
            if row["owner"] in blocked or _is_expired(row["expires_at"], now_dt):
                excluded += 1
                continue
            folder = "uploads" if row["kind"] == "video" else "references"
            rel = f"{folder}/{row['id']}"
            if rel not in seen_keys:
                seen_keys.add(rel)
                objects.append(
                    {
                        "storage_key": rel,
                        "category": folder,
                        "object_id": str(row["id"]),
                        "suffix": "",
                        "owner_hash": str(row["owner"]),
                    }
                )

    if "generation_jobs" in tables:
        for row in conn.execute(
            "SELECT id, owner, state, output_media_id FROM generation_jobs WHERE state='completed'"
        ):
            jid = str(row["id"])
            if row["owner"] in blocked or jid not in valid_grants:
                excluded += 1
                continue
            rel = f"outputs/{jid}.mp4"
            if rel not in seen_keys:
                seen_keys.add(rel)
                objects.append(
                    {
                        "storage_key": rel,
                        "category": "outputs",
                        "object_id": jid,
                        "suffix": ".mp4",
                        "owner_hash": str(row["owner"]),
                    }
                )

    if "exports" in tables:
        for row in conn.execute(
            "SELECT id, owner, job_id, state, expires_at FROM exports WHERE state='completed'"
        ):
            eid = str(row["id"])
            jid = str(row["job_id"])
            if (
                row["owner"] in blocked
                or _is_expired(row["expires_at"], now_dt)
                or jid not in valid_grants
            ):
                excluded += 1
                continue
            rel = f"outputs/{eid}.mp4"
            if rel not in seen_keys:
                seen_keys.add(rel)
                objects.append(
                    {
                        "storage_key": rel,
                        "category": "outputs",
                        "object_id": eid,
                        "suffix": ".mp4",
                        "owner_hash": str(row["owner"]),
                    }
                )

    return objects, excluded


def create_media_backup(
    storage_dir: Path,
    archive_path: Path,
    *,
    passphrase: str | None = None,
    key_id: str = "k1",
    s3_backend: Any | None = None,
) -> dict[str, Any]:
    """Create a manifest-verified, optionally MXBK02-encrypted media-inclusive backup archive."""
    import sqlite3

    storage_dir = Path(storage_dir).resolve()
    archive_path = Path(archive_path).resolve()
    db_src = storage_dir / "metadata.sqlite3"
    if not db_src.is_file():
        raise FileNotFoundError(f"SQLite database not found at {db_src}")

    now_dt = datetime.now(UTC)
    with tempfile.TemporaryDirectory(prefix="morphix-backup-") as td:
        work = Path(td)
        db_snap = work / "metadata.sqlite3"
        src_conn = sqlite3.connect(str(db_src), timeout=30)
        dst_conn = sqlite3.connect(str(db_snap))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        snap_conn = sqlite3.connect(str(db_snap))
        snap_conn.row_factory = sqlite3.Row
        try:
            schema_ver = int(snap_conn.execute("PRAGMA user_version").fetchone()[0])
            active_objs, excluded_count = _collect_active_media(snap_conn, now_dt)
        finally:
            snap_conn.close()

        db_sha = _sha256_file(db_snap)
        db_bytes = db_snap.stat().st_size

        manifest_objects: list[dict[str, Any]] = []
        missing_at_backup: list[str] = []

        tar_buf = io.BytesIO()
        with tarfile.open(fileobj=tar_buf, mode="w:gz") as tf:
            tf.add(db_snap, arcname="db/metadata.sqlite3")
            for obj in active_objs:
                rel = obj["storage_key"]
                local_file = storage_dir / rel
                staged_tmp: Path | None = None
                if s3_backend is not None:
                    if s3_backend.exists(obj["category"], obj["object_id"], obj["suffix"]):
                        staged_tmp = work / f"s3_{obj['object_id']}{obj['suffix']}"
                        s3_backend.download_to_file(
                            obj["category"], obj["object_id"], staged_tmp, obj["suffix"]
                        )
                        src_file = staged_tmp
                    else:
                        missing_at_backup.append(rel)
                        continue
                elif local_file.is_file() and not local_file.is_symlink():
                    src_file = local_file
                else:
                    missing_at_backup.append(rel)
                    continue

                sha = _sha256_file(src_file)
                size = src_file.stat().st_size
                tf.add(src_file, arcname=f"media/{rel}")
                manifest_objects.append({**obj, "sha256": sha, "size_bytes": size})
                if staged_tmp is not None:
                    staged_tmp.unlink(missing_ok=True)

            manifest = {
                "format": "morphix-media-backup-v2",
                "created_at": now_dt.isoformat(),
                "db_engine": "sqlite",
                "schema_version": schema_ver,
                "db_sha256": db_sha,
                "db_bytes": db_bytes,
                "object_count": len(manifest_objects),
                "excluded_revoked_or_expired_count": excluded_count,
                "missing_at_backup": missing_at_backup,
                "objects": manifest_objects,
            }
            manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
            ti = tarfile.TarInfo(name="backup_manifest.json")
            ti.size = len(manifest_bytes)
            tf.addfile(ti, io.BytesIO(manifest_bytes))

        raw_archive = tar_buf.getvalue()
        encrypted = bool(passphrase)
        final_bytes = (
            encrypt_archive_bytes(
                raw_archive,
                passphrase,
                key_id=key_id,
                metadata={"db_engine": "sqlite", "schema_version": schema_ver},
            )
            if passphrase
            else raw_archive
        )
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = archive_path.with_suffix(archive_path.suffix + ".tmp")
        tmp_out.write_bytes(final_bytes)
        os.replace(tmp_out, archive_path)
        archive_sha = _sha256_file(archive_path)
        (archive_path.with_suffix(archive_path.suffix + ".sha256")).write_text(
            f"{archive_sha}  {archive_path.name}\n", encoding="utf-8"
        )
        return {
            "archive_path": str(archive_path),
            "archive_sha256": archive_sha,
            "archive_bytes": len(final_bytes),
            "encrypted": encrypted,
            "archive_format": "MXBK02" if encrypted else "tar.gz",
            "key_id": key_id if encrypted else None,
            "schema_version": schema_ver,
            "db_sha256": db_sha,
            "object_count": len(manifest_objects),
            "excluded_revoked_or_expired_count": excluded_count,
            "missing_at_backup": missing_at_backup,
        }


def _open_verified_tar(
    archive_path: Path, passphrase: str | None
) -> tuple[tarfile.TarFile, io.BytesIO, str]:
    size = archive_path.stat().st_size
    if size > MAX_ARCHIVE_BYTES:
        raise BackupIntegrityError("Archive exceeds maximum allowed size")
    raw = archive_path.read_bytes()
    fmt = "tar.gz"
    if raw.startswith(MAGIC_V2) or raw.startswith(MAGIC_V1):
        fmt = "MXBK02" if raw.startswith(MAGIC_V2) else "MXBK01"
        if not passphrase:
            raise BackupIntegrityError("Archive is encrypted; supply passphrase to decrypt")
        raw = decrypt_archive_bytes(raw, passphrase)
    elif raw.startswith(b"MXBK"):
        raise BackupIntegrityError(f"Unsupported backup archive version: {raw[:6]!r}")
    buf = io.BytesIO(raw)
    try:
        tf = tarfile.open(fileobj=buf, mode="r:gz")
    except Exception as exc:
        raise BackupIntegrityError(f"Malformed backup archive: {type(exc).__name__}") from exc
    return tf, buf, fmt


def verify_media_backup(
    archive_path: Path, *, passphrase: str | None = None
) -> dict[str, Any]:
    """Authenticate and verify every file SHA-256 inside the archive without restoring."""
    archive_path = Path(archive_path).resolve()
    tf, _, fmt = _open_verified_tar(archive_path, passphrase)
    with tf:
        try:
            m_member = tf.getmember("backup_manifest.json")
            manifest = json.loads(tf.extractfile(m_member).read().decode("utf-8"))
        except Exception as exc:
            raise BackupIntegrityError("Missing or corrupt backup_manifest.json") from exc

        db_member = tf.getmember("db/metadata.sqlite3")
        db_data = tf.extractfile(db_member).read()
        if hashlib.sha256(db_data).hexdigest() != manifest["db_sha256"]:
            raise BackupIntegrityError("Database snapshot SHA-256 mismatch")

        for obj in manifest.get("objects", []):
            arcname = f"media/{obj['storage_key']}"
            try:
                member = tf.getmember(arcname)
                data = tf.extractfile(member).read()
            except Exception as exc:
                raise BackupIntegrityError(f"Missing media object in archive: {arcname}") from exc
            if hashlib.sha256(data).hexdigest() != obj["sha256"]:
                raise BackupIntegrityError(f"Media object SHA-256 mismatch: {arcname}")

        return {
            "verified": True,
            "archive_format": fmt,
            "schema_version": manifest["schema_version"],
            "object_count": len(manifest.get("objects", [])),
            "excluded_revoked_or_expired_count": manifest.get(
                "excluded_revoked_or_expired_count", 0
            ),
            "db_sha256": manifest["db_sha256"],
        }


def enforce_post_restore_revocations(
    target_dir: Path,
    *,
    revoked_owners: set[str] | None = None,
    deleted_media_ids: set[str] | None = None,
    revoked_grant_ids: set[str] | None = None,
    prune_orphans: bool = True,
) -> dict[str, Any]:
    """Re-verify restored DB & filesystem: purge revoked/deleted media, detect missing & orphans."""
    import sqlite3

    target_dir = Path(target_dir).resolve()
    db_path = target_dir / "metadata.sqlite3"
    now_dt = datetime.now(UTC)
    now_iso = now_dt.isoformat()

    revoked_owners = set(revoked_owners or set())
    deleted_media_ids = set(deleted_media_ids or set())
    revoked_grant_ids = set(revoked_grant_ids or set())

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    purged_files: list[str] = []
    try:
        for owner in revoked_owners:
            conn.execute(
                "UPDATE workspaces SET revoked_at = COALESCE(revoked_at, ?) WHERE owner = ?",
                (now_iso, owner),
            )
        for gid in revoked_grant_ids:
            conn.execute("DELETE FROM consent_records WHERE id = ?", (gid,))
        for mid in deleted_media_ids:
            conn.execute("DELETE FROM media WHERE id = ?", (mid,))
        conn.commit()

        active_objs, excluded_count = _collect_active_media(conn, now_dt)
        expected_keys = {o["storage_key"] for o in active_objs}

        present_keys: set[str] = set()
        for folder in ("uploads", "references", "outputs"):
            fdir = target_dir / folder
            if not fdir.is_dir():
                continue
            for item in fdir.iterdir():
                if item.is_file() and not item.is_symlink():
                    present_keys.add(f"{folder}/{item.name}")

        missing_objects = sorted(expected_keys - present_keys)
        orphan_or_revoked = sorted(present_keys - expected_keys)

        if prune_orphans:
            for rel in orphan_or_revoked:
                p = target_dir / rel
                if p.is_file() and not p.is_symlink():
                    p.unlink(missing_ok=True)
                    purged_files.append(rel)

        for owner in revoked_owners:
            conn.execute("DELETE FROM media WHERE owner = ?", (owner,))
            conn.execute("DELETE FROM generation_jobs WHERE owner = ?", (owner,))
            conn.execute("DELETE FROM exports WHERE owner = ?", (owner,))
        conn.commit()

        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        conn.close()

    return {
        "sqlite_integrity": integrity,
        "active_expected_count": len(expected_keys),
        "excluded_revoked_or_expired_count": excluded_count,
        "missing_objects": missing_objects,
        "orphan_or_revoked_detected": orphan_or_revoked,
        "purged_files": purged_files,
    }


def restore_media_backup(
    archive_path: Path,
    target_dir: Path,
    *,
    passphrase: str | None = None,
    revoked_owners: set[str] | None = None,
    deleted_media_ids: set[str] | None = None,
    revoked_grant_ids: set[str] | None = None,
    prune_orphans: bool = True,
    s3_backend: Any | None = None,
) -> dict[str, Any]:
    """Restore an authenticated backup into an isolated directory and reconcile revocations."""
    archive_path = Path(archive_path).resolve()
    target_dir = Path(target_dir).resolve()
    if target_dir.exists() and any(target_dir.iterdir()):
        raise FileExistsError(
            f"Restore target {target_dir} is not empty; isolated recovery requires a clean directory"
        )
    target_dir.mkdir(parents=True, exist_ok=True)
    for sub in ("uploads", "references", "outputs", "temporary"):
        (target_dir / sub).mkdir(parents=True, exist_ok=True)

    tf, _, fmt = _open_verified_tar(archive_path, passphrase)
    restored_count = 0
    with tf:
        manifest = json.loads(
            tf.extractfile(tf.getmember("backup_manifest.json")).read().decode("utf-8")
        )
        db_bytes = tf.extractfile(tf.getmember("db/metadata.sqlite3")).read()
        if hashlib.sha256(db_bytes).hexdigest() != manifest["db_sha256"]:
            raise BackupIntegrityError("Database snapshot SHA-256 mismatch on restore")
        (target_dir / "metadata.sqlite3").write_bytes(db_bytes)

        for obj in manifest.get("objects", []):
            rel = obj["storage_key"]
            if ".." in rel or rel.startswith("/") or "\\" in rel:
                raise BackupIntegrityError(f"Unsafe archive storage_key: {rel}")
            data = tf.extractfile(tf.getmember(f"media/{rel}")).read()
            if hashlib.sha256(data).hexdigest() != obj["sha256"]:
                raise BackupIntegrityError(f"Media SHA-256 mismatch on restore: {rel}")
            dst = target_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
            if s3_backend is not None:
                s3_backend.put_file_atomic(
                    dst, obj["category"], obj["object_id"], obj["suffix"]
                )
            restored_count += 1

    reconciliation = enforce_post_restore_revocations(
        target_dir,
        revoked_owners=revoked_owners,
        deleted_media_ids=deleted_media_ids,
        revoked_grant_ids=revoked_grant_ids,
        prune_orphans=prune_orphans,
    )
    return {
        "restored_to": str(target_dir),
        "archive_format": fmt,
        "schema_version": manifest["schema_version"],
        "restored_objects": restored_count,
        "reconciliation": reconciliation,
    }


def _load_tombstones(path: str | None) -> tuple[set[str], set[str], set[str]]:
    if not path:
        return set(), set(), set()
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return (
        set(raw.get("revoked_owners") or []),
        set(raw.get("deleted_media_ids") or []),
        set(raw.get("revoked_grant_ids") or []),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Morphix AI media-inclusive backup & restore")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_b = sub.add_parser("backup", help="Create a verified, optionally MXBK02-encrypted backup")
    p_b.add_argument("--storage", required=True, help="Source Morphix storage directory")
    p_b.add_argument("--output", required=True, help="Destination archive file (.mxbk or .tar.gz)")
    p_b.add_argument("--passphrase-env", default=None, help="Env var holding encryption passphrase")
    p_b.add_argument("--key-id", default="k1", help="Logical key identifier stored in AAD header")

    p_v = sub.add_parser("verify", help="Verify archive AEAD/MAC and all SHA-256 digests")
    p_v.add_argument("--archive", required=True, help="Backup archive path")
    p_v.add_argument("--passphrase-env", default=None, help="Env var holding decryption passphrase")

    p_r = sub.add_parser("restore", help="Restore archive into an isolated clean directory")
    p_r.add_argument("--archive", required=True, help="Backup archive path")
    p_r.add_argument("--target", required=True, help="Clean isolated restore directory")
    p_r.add_argument("--passphrase-env", default=None, help="Env var holding decryption passphrase")
    p_r.add_argument("--tombstones", default=None, help="Optional JSON file of post-backup revocations")
    p_r.add_argument("--keep-orphans", action="store_true", help="Report orphans without deleting")

    p_m = sub.add_parser("migrate", help="Migrate legacy MXBK01 -> MXBK02 or rotate encryption key")
    p_m.add_argument("--source", required=True, help="Source MXBK01 or MXBK02 archive")
    p_m.add_argument("--output", required=True, help="Destination MXBK02 archive")
    p_m.add_argument("--old-passphrase-env", required=True, help="Env var for current passphrase")
    p_m.add_argument("--new-passphrase-env", default=None, help="Optional env var for rotated passphrase")
    p_m.add_argument("--key-id", default="k2", help="Key ID for migrated MXBK02 archive")

    args = parser.parse_args(argv)
    if args.cmd == "migrate":
        old_pw = os.environ.get(args.old_passphrase_env)
        new_pw = os.environ.get(args.new_passphrase_env) if args.new_passphrase_env else old_pw
        if not old_pw or not new_pw:
            print("Missing required migration passphrase environment variable", file=sys.stderr)
            return 2
        res = migrate_backup_archive(
            Path(args.source),
            Path(args.output),
            old_passphrase=old_pw,
            new_passphrase=new_pw,
            key_id=args.key_id,
        )
        print(json.dumps(res, indent=2))
        return 0

    passphrase = os.environ.get(args.passphrase_env) if args.passphrase_env else None
    if args.passphrase_env and not passphrase:
        print(f"Environment variable {args.passphrase_env} is unset or empty", file=sys.stderr)
        return 2

    if args.cmd == "backup":
        res = create_media_backup(
            Path(args.storage), Path(args.output), passphrase=passphrase, key_id=args.key_id
        )
    elif args.cmd == "verify":
        res = verify_media_backup(Path(args.archive), passphrase=passphrase)
    else:
        ro, dm, rg = _load_tombstones(args.tombstones)
        res = restore_media_backup(
            Path(args.archive),
            Path(args.target),
            passphrase=passphrase,
            revoked_owners=ro,
            deleted_media_ids=dm,
            revoked_grant_ids=rg,
            prune_orphans=not args.keep_orphans,
        )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
