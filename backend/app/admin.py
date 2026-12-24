"""Local operator administration CLI for DB integrity, model eligibility, metrics, and abuse triage.

Usage (from backend/):
  python -m app.admin integrity
  python -m app.admin verify-models
  python -m app.admin metrics
  python -m app.admin purge-expired
  python -m app.admin reports [--status open|reviewed|closed]
  python -m app.admin triage-report <report_id> --status reviewed|closed [--notes ...]
  python -m app.admin suspend-workspace <owner_sha256> --reason "..."
  python -m app.admin unsuspend-workspace <owner_sha256>
  python -m app.admin revoke-workspace <owner_sha256> [--delete-data]
"""

import argparse
import json
import shutil
import sys

from .config import Settings
from .database import check_integrity, db, initialize
from .engine.models import model_inventory, public_release_eligibility
from .repositories import JobRepository, WorkspaceRepository
from .services.media_service import sweep
from .services.session_service import purge_expired_workspaces, revoke_session


def main(argv=None):
    parser = argparse.ArgumentParser(description="Morphix AI operator administration")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("integrity", help="Run PRAGMA integrity_check and foreign_key_check")
    sub.add_parser("verify-models", help="Check model SHA-256 integrity and public release eligibility")
    sub.add_parser("metrics", help="Print privacy-safe operational metrics")
    sub.add_parser("purge-expired", help="Purge expired/revoked workspaces and orphaned files")

    rep = sub.add_parser("reports", help="List abuse reports (redacted)")
    rep.add_argument("--status", choices=("open", "reviewed", "closed"), default=None)

    tri = sub.add_parser("triage-report", help="Update abuse report status and record audit action")
    tri.add_argument("report_id", help="Report UUID")
    tri.add_argument("--status", choices=("reviewed", "closed"), required=True)
    tri.add_argument("--notes", default="", help="Redacted operator triage note")

    sus = sub.add_parser("suspend-workspace", help="Temporarily suspend an anonymous workspace")
    sus.add_argument("owner", help="64-hex SHA-256 owner hash")
    sus.add_argument("--reason", required=True, help="Suspension reason (3-500 chars)")

    unsus = sub.add_parser("unsuspend-workspace", help="Lift a workspace suspension")
    unsus.add_argument("owner", help="64-hex SHA-256 owner hash")

    rev = sub.add_parser("revoke-workspace", help="Revoke a workspace by SHA-256 owner hash")
    rev.add_argument("owner", help="64-hex SHA-256 owner hash")
    rev.add_argument("--delete-data", action="store_true", help="Delete owned projects/media too")
    args = parser.parse_args(argv)

    cfg = Settings()
    initialize(cfg)

    if args.cmd == "integrity":
        result = check_integrity(cfg)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    if args.cmd == "verify-models":
        inv = model_inventory()
        elig = public_release_eligibility()
        print(json.dumps({"inventory": inv, "public_release_eligibility": elig}, indent=2))
        return 0 if all(m["verified"] for m in inv.values()) else 1
    if args.cmd == "metrics":
        with db(cfg) as c:
            m = JobRepository.operational_metrics(c)
        db_file = cfg.storage / "metadata.sqlite3"
        m["database_bytes"] = db_file.stat().st_size if db_file.is_file() else 0
        m["disk_free_bytes"] = shutil.disk_usage(cfg.storage).free
        m["deployment_profile"] = cfg.deployment_profile
        m["rate_limit_backend"] = cfg.rate_limit_backend
        m["storage_backend"] = cfg.storage_backend
        print(json.dumps(m, indent=2))
        return 0
    if args.cmd == "purge-expired":
        purged = purge_expired_workspaces(cfg)
        sweep(cfg)
        print(json.dumps({"purged_workspaces": purged}))
        return 0
    if args.cmd == "reports":
        with db(cfg) as c:
            rows = WorkspaceRepository.list_abuse_reports(c, status=args.status)
        print(json.dumps({"count": len(rows), "items": rows}, indent=2))
        return 0
    if args.cmd == "triage-report":
        with db(cfg, True) as c:
            res = WorkspaceRepository.triage_abuse_report(
                c, args.report_id, status=args.status, action=args.status, notes=args.notes
            )
        if not res:
            print(json.dumps({"error": "Report not found"}))
            return 1
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "suspend-workspace":
        with db(cfg, True) as c:
            res = WorkspaceRepository.suspend_workspace(c, args.owner, args.reason)
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "unsuspend-workspace":
        with db(cfg, True) as c:
            removed = WorkspaceRepository.unsuspend_workspace(c, args.owner)
        print(json.dumps({"owner": args.owner, "unsuspended": removed}, indent=2))
        return 0
    if args.cmd == "revoke-workspace":
        res = revoke_session(cfg, args.owner, delete_data=args.delete_data)
        print(json.dumps(res, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
