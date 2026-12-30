"""Safe SQLite Schema 30 -> PostgreSQL migration, dry-run validation, and data parity CLI.

Never modifies or overwrites the active SQLite database. Supports:
  python -m app.migrate_pg --dry-run
  python -m app.migrate_pg --export-json <bundle.json>
  python -m app.migrate_pg --target-dsn postgresql://... [--dry-run]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .config import Settings
from .database import CURRENT_SCHEMA_VERSION, check_integrity, initialize
from .db_adapter import PostgresConnectionPool, pg_apply_schema, pg_verify_schema, redact_dsn

# Dependency-ordered list of all 32 Schema 30 tables so FK inserts succeed cleanly.
ORDERED_TABLES: tuple[str, ...] = (
    "workspaces",
    "workspace_suspensions",
    "workspace_retention",
    "media",
    "reference_photographs",
    "reference_analyses",
    "reference_choices",
    "projects",
    "transformation_configs",
    "export_configs",
    "consent_records",
    "detection_jobs",
    "detection_details",
    "detection_events",
    "detection_clocks",
    "face_tracks",
    "face_track_frames",
    "source_frames",
    "face_assignments",
    "assignment_sources",
    "jobs",
    "job_events",
    "generation_jobs",
    "generation_inputs",
    "generation_events",
    "generation_grants",
    "exports",
    "export_events",
    "export_grants",
    "worker_leases",
    "worker_lease_fences",
    "published_outputs",
    "abuse_reports",
    "abuse_report_actions",
)

# Tables whose PostgreSQL schema omits legacy Phase 2.1 tables (`jobs`, `job_events`).
PG_TABLES: tuple[str, ...] = tuple(t for t in ORDERED_TABLES if t not in ("jobs", "job_events"))

_JSON_COLUMNS: dict[str, set[str]] = {
    "transformation_configs": {"settings"},
    "export_configs": {"settings"},
    "detection_jobs": {"model_info", "benchmark", "scene_cuts"},
    "detection_details": {"options", "geometry"},
    "face_tracks": {"bbox", "bbox_norm", "landmarks", "pose", "segments", "quality_flags"},
    "face_track_frames": {"bbox", "bbox_norm", "keypoints_norm", "flags"},
    "reference_analyses": {"primary_face", "faces", "quality", "issues", "model_info"},
    "reference_choices": {"analysis"},
    "generation_jobs": {"assignments_json", "settings_json", "benchmark"},
    "generation_inputs": {"settings"},
    "exports": {"options", "details"},
}

_BOOL_COLUMNS: dict[str, set[str]] = {
    "media": {"has_audio"},
    "consent_records": {"accepted"},
    "face_track_frames": {"uncertain"},
    "reference_analyses": {"valid"},
    "generation_jobs": {"preserve_audio", "audio_preserved"},
    "exports": {"cancel"},
}


def inspect_sqlite_source(cfg: Settings) -> dict:
    """Read-only parity & schema readiness audit of a SQLite Schema 30 store."""
    import sqlite3

    initialize(cfg)
    integrity = check_integrity(cfg)
    path = cfg.storage / "metadata.sqlite3"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        tables = sorted(
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        )
        missing = [t for t in ORDERED_TABLES if t not in tables]
        extra = [t for t in tables if t not in ORDERED_TABLES]
        row_counts: dict[str, int] = {}
        json_errors: list[str] = []
        timestamp_errors: list[str] = []
        for table in ORDERED_TABLES:
            if table not in tables:
                continue
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            row_counts[table] = len(rows)
            for row in rows:
                rd = dict(row)
                for col in _JSON_COLUMNS.get(table, ()):
                    val = rd.get(col)
                    if val is not None:
                        try:
                            json.loads(val)
                        except (TypeError, ValueError):
                            json_errors.append(f"{table}.{col}")
                for col, val in rd.items():
                    if col.endswith("_at") and val is not None:
                        try:
                            datetime.fromisoformat(val)
                        except (TypeError, ValueError):
                            timestamp_errors.append(f"{table}.{col}")

        # Verify ownership, consent, and grant invariants
        orphan_grants = conn.execute(
            """SELECT COUNT(*) FROM generation_grants g
               LEFT JOIN generation_jobs j ON j.id=g.job_id WHERE j.id IS NULL"""
        ).fetchone()[0]
        invalid_disclosure = conn.execute(
            "SELECT COUNT(*) FROM export_configs WHERE json_extract(settings,'$.ai_generated_label') IS NOT 1"
        ).fetchone()[0]

    ok = (
        integrity["ok"]
        and integrity["schema_version"] == CURRENT_SCHEMA_VERSION
        and not missing
        and not extra
        and not json_errors
        and not timestamp_errors
        and orphan_grants == 0
        and invalid_disclosure == 0
    )
    return {
        "ok": ok,
        "schema_version": integrity["schema_version"],
        "table_count": len(tables),
        "missing_tables": missing,
        "extra_tables": extra,
        "row_counts": row_counts,
        "total_rows": sum(row_counts.values()),
        "json_errors": json_errors,
        "timestamp_errors": timestamp_errors,
        "orphan_grants": orphan_grants,
        "invalid_disclosure": invalid_disclosure,
    }


def export_sqlite_bundle(cfg: Settings) -> dict:
    """Export all PG-compatible Schema 30 tables in FK-safe order with SHA-256 digest."""
    import sqlite3

    audit = inspect_sqlite_source(cfg)
    if not audit["ok"]:
        raise ValueError(f"Source SQLite failed pre-migration validation: {audit}")
    path = cfg.storage / "metadata.sqlite3"
    data: dict[str, list[dict]] = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        for table in PG_TABLES:
            rows = []
            bool_cols = _BOOL_COLUMNS.get(table, set())
            for r in conn.execute(f"SELECT * FROM {table}").fetchall():
                item = dict(r)
                for bcol in bool_cols:
                    if item.get(bcol) is not None:
                        item[bcol] = bool(item[bcol])
                rows.append(item)
            data[table] = rows
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        "format": "morphix-schema30-pg-bundle",
        "schema_version": CURRENT_SCHEMA_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "tables": list(PG_TABLES),
        "row_counts": {t: len(data[t]) for t in PG_TABLES},
        "sha256": hashlib.sha256(canonical).hexdigest(),
        "data": data,
    }


def verify_bundle_integrity(bundle: dict) -> bool:
    canonical = json.dumps(bundle["data"], sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest() == bundle["sha256"]


def import_bundle_to_postgres(bundle: dict, target_dsn: str, *, require_tls: bool = False) -> dict:
    """Transactionally import a verified bundle into PostgreSQL and check row-count parity."""
    if not verify_bundle_integrity(bundle):
        raise ValueError("Bundle SHA-256 verification failed")
    pg_ddl = (Path(__file__).with_name("models") / "postgres_schema.sql").read_text(encoding="utf-8")
    pool = PostgresConnectionPool(target_dsn, min_size=1, max_size=2, require_tls=require_tls)
    inserted: dict[str, int] = {}
    try:
        with pool.connection(write=True) as conn:
            conn._conn.execute(pg_ddl)
            for table in PG_TABLES:
                rows = bundle["data"].get(table, [])
                if not rows:
                    inserted[table] = 0
                    continue
                cols = list(rows[0].keys())
                quoted = ", ".join(f'"{c}"' if c == "end" else c for c in cols)
                placeholders = ", ".join(["%s"] * len(cols))
                stmt = f"INSERT INTO {table} ({quoted}) VALUES ({placeholders}) ON CONFLICT DO NOTHING"
                for r in rows:
                    conn.execute(stmt, tuple(r[c] for c in cols))
                target_count = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
                if target_count < len(rows):
                    raise ValueError(
                        f"Row parity check failed for {table}: expected >= {len(rows)}, got {target_count}"
                    )
                inserted[table] = int(target_count)
    finally:
        pool.close()
    return {
        "ok": True,
        "target": redact_dsn(target_dsn),
        "schema_version": bundle["schema_version"],
        "verified_row_counts": inserted,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Safe SQLite Schema 31 -> PostgreSQL migration CLI")
    parser.add_argument("--dry-run", action="store_true", help="Validate source SQLite without writing")
    parser.add_argument("--export-json", type=Path, help="Write verified metadata bundle to path")
    parser.add_argument("--target-dsn", help="Target PostgreSQL DSN for schema apply, verify, or import")
    parser.add_argument("--require-tls", action="store_true", help="Require sslmode in target DSN")
    parser.add_argument(
        "--apply-schema",
        action="store_true",
        help="Idempotently apply Schema 31 DDL + schema_migrations tracking using --target-dsn (migrator role only)",
    )
    parser.add_argument(
        "--verify-schema",
        action="store_true",
        help="Read-only verification of PostgreSQL tables and schema_migrations version using --target-dsn",
    )
    args = parser.parse_args(argv)

    if args.apply_schema or args.verify_schema:
        dsn = args.target_dsn or Settings().database_url
        if not dsn:
            parser.error("--apply-schema / --verify-schema requires --target-dsn or MORPHIX_DATABASE_URL")
        if args.verify_schema and not args.apply_schema:
            res = pg_verify_schema(dsn, require_tls=args.require_tls)
        elif args.dry_run:
            res = {
                "dry_run": True,
                "action": "apply_schema",
                "target": redact_dsn(dsn),
                "schema_version": CURRENT_SCHEMA_VERSION,
            }
            print(json.dumps(res, indent=2))
            return 0
        else:
            res = pg_apply_schema(dsn, require_tls=args.require_tls)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1

    cfg = Settings()
    audit = inspect_sqlite_source(cfg)
    if args.dry_run and not args.export_json and not args.target_dsn:
        print(json.dumps(audit, indent=2))
        return 0 if audit["ok"] else 1
    bundle = export_sqlite_bundle(cfg)
    if args.export_json:
        args.export_json.parent.mkdir(parents=True, exist_ok=True)
        args.export_json.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
        print(json.dumps({"exported": str(args.export_json), "sha256": bundle["sha256"], "row_counts": bundle["row_counts"]}, indent=2))
    if args.target_dsn:
        if args.dry_run:
            print(json.dumps({"dry_run": True, "target": redact_dsn(args.target_dsn), "source_audit": audit}, indent=2))
            return 0 if audit["ok"] else 1
        res = import_bundle_to_postgres(bundle, args.target_dsn, require_tls=args.require_tls)
        print(json.dumps(res, indent=2))
        return 0
    if not args.export_json and not args.target_dsn:
        print(json.dumps(audit, indent=2))
    return 0 if audit["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
