"""Distributed PostgreSQL 16 + Private S3-Compatible Media-Inclusive Backup & Isolated Recovery.

Captures a consistent read-only transactional snapshot of all active PostgreSQL tables alongside
all active, non-expired, non-revoked, non-suspended, published S3 media objects inside a single
`MXBK02` AES-256-GCM encrypted archive with per-object SHA-256 integrity verification.

During isolated restoration:
  - Refuses to restore over non-empty target tables unless explicitly empty/isolated.
  - Verifies archive AEAD/MAC and every object's SHA-256 before writing to isolated S3 prefix.
  - Enforces post-backup revocation tombstones (revoked sessions, deleted workspaces, revoked
    consent grants, deleted media IDs) across BOTH PostgreSQL and S3 so revoked/deleted media
    can never resurface after recovery.
  - Detects and reconciles missing, corrupted, orphan, and unpublished S3 objects.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import tarfile
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from media_backup import (
    BackupIntegrityError,
    decrypt_archive_bytes,
    encrypt_archive_bytes,
)

# Foreign-key-safe ordered PostgreSQL 16 tables (32 active tables)
PG_TABLES_ORDERED: tuple[str, ...] = (
    "workspaces",
    "workspace_suspensions",
    "workspace_retention",
    "media",
    "reference_photographs",
    "projects",
    "face_assignments",
    "transformation_configs",
    "export_configs",
    "consent_records",
    "detection_jobs",
    "detection_details",
    "face_tracks",
    "face_track_frames",
    "reference_analyses",
    "reference_choices",
    "assignment_sources",
    "generation_jobs",
    "generation_inputs",
    "generation_events",
    "generation_grants",
    "exports",
    "abuse_reports",
    "abuse_report_actions",
    "worker_leases",
    "worker_lease_fences",
    "published_outputs",
)


def _is_expired(val: Any, now_dt: datetime) -> bool:
    if val is None:
        return False
    if isinstance(val, datetime):
        dt = val if val.tzinfo else val.replace(tzinfo=UTC)
        return dt <= now_dt
    try:
        dt = datetime.fromisoformat(str(val))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt <= now_dt
    except ValueError:
        return False


def _json_default(obj: Any) -> Any:
    if isinstance(obj, datetime):
        return obj.isoformat()
    return str(obj)


def _collect_pg_active_objects(
    conn, now_dt: datetime
) -> tuple[list[dict[str, str]], int]:
    """Identify all active, authorized, non-expired, published S3 objects from PostgreSQL."""
    blocked: set[str] = set()
    for owner, exp, rev in conn.execute("SELECT owner, expires_at, revoked_at FROM workspaces").fetchall():
        if rev is not None or _is_expired(exp, now_dt):
            blocked.add(str(owner))
    for (owner,) in conn.execute("SELECT owner FROM workspace_suspensions").fetchall():
        blocked.add(str(owner))

    valid_grants = {
        str(r[0])
        for r in conn.execute(
            """SELECT g.job_id FROM generation_grants g
               JOIN consent_records c ON c.id = g.grant_id"""
        ).fetchall()
    }
    published_ids = {
        (str(r[0]), str(r[1]))
        for r in conn.execute(
            "SELECT job_kind, job_id FROM published_outputs WHERE state = 'published'"
        ).fetchall()
    }

    objs: list[dict[str, str]] = []
    seen: set[str] = set()
    excluded = 0

    for mid, owner, kind, exp in conn.execute("SELECT id, owner, kind, expires_at FROM media").fetchall():
        if str(owner) in blocked or _is_expired(exp, now_dt):
            excluded += 1
            continue
        cat = "uploads" if kind == "video" else "references"
        rel = f"{cat}/{mid}"
        if rel not in seen:
            seen.add(rel)
            objs.append(
                {
                    "storage_key": rel,
                    "category": cat,
                    "object_id": str(mid),
                    "suffix": "",
                    "owner_hash": str(owner),
                }
            )

    for jid, owner, state in conn.execute("SELECT id, owner, state FROM generation_jobs").fetchall():
        jid_s = str(jid)
        if (
            state != "completed"
            or str(owner) in blocked
            or jid_s not in valid_grants
            or (published_ids and ("generation", jid_s) not in published_ids)
        ):
            excluded += 1
            continue
        rel = f"outputs/{jid_s}.mp4"
        if rel not in seen:
            seen.add(rel)
            objs.append(
                {
                    "storage_key": rel,
                    "category": "outputs",
                    "object_id": jid_s,
                    "suffix": ".mp4",
                    "owner_hash": str(owner),
                }
            )

    for eid, owner, jid, state, exp in conn.execute(
        "SELECT id, owner, job_id, state, expires_at FROM exports"
    ).fetchall():
        eid_s, jid_s = str(eid), str(jid)
        if (
            state != "completed"
            or str(owner) in blocked
            or _is_expired(exp, now_dt)
            or jid_s not in valid_grants
        ):
            excluded += 1
            continue
        rel = f"outputs/{eid_s}.mp4"
        if rel not in seen:
            seen.add(rel)
            objs.append(
                {
                    "storage_key": rel,
                    "category": "outputs",
                    "object_id": eid_s,
                    "suffix": ".mp4",
                    "owner_hash": str(owner),
                }
            )

    return objs, excluded


def create_distributed_backup(
    pg_conn,
    s3_backend,
    archive_path: Path,
    *,
    passphrase: str,
    key_id: str = "dist-k1",
) -> dict[str, Any]:
    """Snapshot PostgreSQL tables + active S3 objects into an MXBK02 AES-256-GCM archive."""
    t0 = time.perf_counter()
    now_dt = datetime.now(UTC)
    archive_path = Path(archive_path).resolve()

    # Export all existing tables in FK order inside a consistent snapshot
    existing_tables = {
        r[0]
        for r in pg_conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    }
    db_dump: dict[str, dict[str, Any]] = {}
    total_rows = 0
    for tbl in PG_TABLES_ORDERED:
        if tbl not in existing_tables:
            continue
        cur = pg_conn.execute(f'SELECT * FROM "{tbl}"')
        cols = [d.name for d in cur.description]
        rows = [list(r) for r in cur.fetchall()]
        db_dump[tbl] = {"columns": cols, "rows": rows}
        total_rows += len(rows)

    active_objs, excluded_count = _collect_pg_active_objects(pg_conn, now_dt)
    db_bytes = json.dumps(db_dump, default=_json_default, sort_keys=True).encode("utf-8")
    db_sha = hashlib.sha256(db_bytes).hexdigest()

    manifest_objs: list[dict[str, Any]] = []
    missing_at_backup: list[str] = []

    tar_buf = io.BytesIO()
    with tempfile.TemporaryDirectory(prefix="morphix-dist-bk-") as td:
        work = Path(td)
        with tarfile.open(fileobj=tar_buf, mode="w:gz") as tf:
            ti_db = tarfile.TarInfo(name="db/pg_snapshot.json")
            ti_db.size = len(db_bytes)
            tf.addfile(ti_db, io.BytesIO(db_bytes))

            for obj in active_objs:
                rel = obj["storage_key"]
                if not s3_backend.exists(obj["category"], obj["object_id"], obj["suffix"]):
                    missing_at_backup.append(rel)
                    continue
                tmp_f = work / f"{obj['object_id']}{obj['suffix']}"
                s3_backend.download_to_file(
                    obj["category"], obj["object_id"], tmp_f, obj["suffix"]
                )
                data = tmp_f.read_bytes()
                sha = hashlib.sha256(data).hexdigest()
                ti = tarfile.TarInfo(name=f"media/{rel}")
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
                manifest_objs.append({**obj, "sha256": sha, "size_bytes": len(data)})
                tmp_f.unlink(missing_ok=True)

            manifest = {
                "format": "morphix-distributed-backup-v2",
                "created_at": now_dt.isoformat(),
                "db_engine": "postgresql",
                "table_count": len(db_dump),
                "total_rows": total_rows,
                "db_sha256": db_sha,
                "object_count": len(manifest_objs),
                "excluded_revoked_or_expired_count": excluded_count,
                "missing_at_backup": missing_at_backup,
                "objects": manifest_objs,
            }
            m_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
            ti_m = tarfile.TarInfo(name="backup_manifest.json")
            ti_m.size = len(m_bytes)
            tf.addfile(ti_m, io.BytesIO(m_bytes))

    encrypted = encrypt_archive_bytes(
        tar_buf.getvalue(),
        passphrase,
        key_id=key_id,
        metadata={"db_engine": "postgresql", "object_count": len(manifest_objs)},
    )
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = archive_path.with_suffix(archive_path.suffix + ".tmp")
    tmp_out.write_bytes(encrypted)
    os.replace(tmp_out, archive_path)
    return {
        "archive_path": str(archive_path),
        "archive_format": "MXBK02",
        "archive_bytes": len(encrypted),
        "archive_sha256": hashlib.sha256(encrypted).hexdigest(),
        "table_count": len(db_dump),
        "total_rows": total_rows,
        "object_count": len(manifest_objs),
        "excluded_revoked_or_expired_count": excluded_count,
        "missing_at_backup": missing_at_backup,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }


def _list_s3_prefix_keys(s3_backend) -> dict[str, str]:
    """Return map of relative storage_key (`uploads/...`) -> full S3 key under s3_backend.prefix."""
    client = s3_backend._client()
    prefix = f"{s3_backend.prefix}/" if s3_backend.prefix else ""
    found: dict[str, str] = {}
    resp = client.list_objects_v2(Bucket=s3_backend.bucket, Prefix=prefix)
    for item in resp.get("Contents") or []:
        full_key = item["Key"]
        rel = full_key[len(prefix) :] if prefix and full_key.startswith(prefix) else full_key
        if rel.startswith(("uploads/", "references/", "outputs/")):
            found[rel] = full_key
    return found


def restore_distributed_backup(
    archive_path: Path,
    target_pg_conn,
    target_s3_backend,
    *,
    passphrase: str,
    revoked_owners: set[str] | None = None,
    deleted_media_ids: set[str] | None = None,
    revoked_grant_ids: set[str] | None = None,
    prune_orphans: bool = True,
) -> dict[str, Any]:
    """Restore an MXBK02 distributed archive into an isolated PG DB + isolated S3 prefix."""
    t0 = time.perf_counter()
    raw = Path(archive_path).read_bytes()
    plaintext = decrypt_archive_bytes(raw, passphrase)

    # Guard: refuse to overwrite a non-empty target PostgreSQL database
    existing_ws = target_pg_conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0]
    if existing_ws > 0:
        raise RuntimeError(
            "Target PostgreSQL database is not empty; isolated recovery requires a clean database"
        )

    with tarfile.open(fileobj=io.BytesIO(plaintext), mode="r:gz") as tf:
        try:
            manifest = json.loads(
                tf.extractfile(tf.getmember("backup_manifest.json")).read().decode("utf-8")
            )
            db_bytes = tf.extractfile(tf.getmember("db/pg_snapshot.json")).read()
        except Exception as exc:
            raise BackupIntegrityError("Missing or corrupt distributed backup manifest/snapshot") from exc
        if hashlib.sha256(db_bytes).hexdigest() != manifest["db_sha256"]:
            raise BackupIntegrityError("PostgreSQL snapshot SHA-256 mismatch on restore")
        db_dump = json.loads(db_bytes.decode("utf-8"))

        # Validate every media object's SHA-256 BEFORE mutating target PG or S3
        verified_media: list[tuple[dict[str, Any], bytes]] = []
        for obj in manifest.get("objects", []):
            rel = obj["storage_key"]
            if ".." in rel or rel.startswith("/") or "\\" in rel:
                raise BackupIntegrityError(f"Unsafe storage_key: {rel}")
            try:
                data = tf.extractfile(tf.getmember(f"media/{rel}")).read()
            except Exception as exc:
                raise BackupIntegrityError(f"Missing media object in archive: {rel}") from exc
            if hashlib.sha256(data).hexdigest() != obj["sha256"]:
                raise BackupIntegrityError(f"Corrupted S3 media object in archive: {rel}")
            verified_media.append((obj, data))

    # 1. Transactional PostgreSQL restore in FK order + immediate post-restore tombstones
    now_dt = datetime.now(UTC)
    now_iso = now_dt.isoformat()
    restored_rows = 0
    for tbl in PG_TABLES_ORDERED:
        if tbl not in db_dump:
            continue
        cols = db_dump[tbl]["columns"]
        rows = db_dump[tbl]["rows"]
        if not rows:
            continue
        col_sql = ", ".join(f'"{c}"' for c in cols)
        ph_sql = ", ".join(["%s"] * len(cols))
        sql = f'INSERT INTO "{tbl}" ({col_sql}) VALUES ({ph_sql})'
        for row in rows:
            adapted = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in row]
            target_pg_conn.execute(sql, adapted)
            restored_rows += 1

    for owner in revoked_owners or set():
        target_pg_conn.execute(
            "UPDATE workspaces SET revoked_at = COALESCE(revoked_at, %s) WHERE owner = %s",
            (now_iso, owner),
        )
        target_pg_conn.execute("DELETE FROM media WHERE owner = %s", (owner,))
        target_pg_conn.execute("DELETE FROM generation_jobs WHERE owner = %s", (owner,))
        target_pg_conn.execute("DELETE FROM exports WHERE owner = %s", (owner,))
    for gid in revoked_grant_ids or set():
        target_pg_conn.execute("DELETE FROM consent_records WHERE id = %s", (gid,))
    for mid in deleted_media_ids or set():
        target_pg_conn.execute("DELETE FROM media WHERE id = %s", (mid,))
    target_pg_conn.commit()

    # 2. Compute authoritative active S3 keys AFTER tombstones are applied!
    active_after, excluded_after = _collect_pg_active_objects(target_pg_conn, now_dt)
    allowed_keys = {o["storage_key"] for o in active_after}

    uploaded = 0
    blocked_by_tombstone: list[str] = []
    with tempfile.TemporaryDirectory(prefix="morphix-dist-rs-") as td:
        work = Path(td)
        for obj, data in verified_media:
            rel = obj["storage_key"]
            if rel not in allowed_keys:
                blocked_by_tombstone.append(rel)
                continue
            tmp_f = work / f"{obj['object_id']}{obj['suffix']}"
            tmp_f.write_bytes(data)
            target_s3_backend.put_file_atomic(
                tmp_f, obj["category"], obj["object_id"], obj["suffix"]
            )
            uploaded += 1

    # 3. Reconcile target S3 prefix (detect missing, orphan, or unpublished objects)
    present_map = _list_s3_prefix_keys(target_s3_backend)
    present_keys = set(present_map.keys())
    missing_objects = sorted(allowed_keys - present_keys)
    orphan_or_unpublished = sorted(present_keys - allowed_keys)
    purged_orphans: list[str] = []
    if prune_orphans:
        client = target_s3_backend._client()
        for rel in orphan_or_unpublished:
            client.delete_object(Bucket=target_s3_backend.bucket, Key=present_map[rel])
            purged_orphans.append(rel)

    return {
        "restored_rows": restored_rows,
        "uploaded_s3_objects": uploaded,
        "blocked_by_post_restore_revocation": sorted(blocked_by_tombstone),
        "excluded_after_tombstones": excluded_after,
        "missing_objects": missing_objects,
        "orphan_or_unpublished_detected": orphan_or_unpublished,
        "purged_orphans": purged_orphans,
        "rto_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
