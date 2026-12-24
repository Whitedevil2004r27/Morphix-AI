"""Authoritative 14-gate release readiness registry loader, lifecycle state machine, and evidence snapshotter.

Phase 3.5 enhancements:
- Breaks circular dependency between G14 (Final Owner Launch Authorization) and overall clearance.
- Implements explicit, non-overlapping release lifecycle states:
    ENGINEERING_IN_PROGRESS
    EXTERNAL_GATES_PENDING
    READY_FOR_OWNER_AUTHORIZATION   (G01-G13 all PASSED, independent of G14)
    AUTHORIZED_FOR_RELEASE          (G01-G14 all PASSED + valid owner Ed25519 authorization)
    RELEASED                        (AUTHORIZED_FOR_RELEASE + separate deployment approval + verified prod config)
    SUSPENDED_OR_REVOKED            (explicit suspension or revocation override)
- Generates a deterministic canonical evidence snapshot & SHA-256 digest covering G01-G13
  independently of G14 so owner authorization binds directly to immutable prerequisite evidence.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

VALID_GATE_STATUSES = ("PASSED", "PARTIAL", "BLOCKED", "NOT VERIFIED")

RELEASE_LIFECYCLE_STATES = (
    "ENGINEERING_IN_PROGRESS",
    "EXTERNAL_GATES_PENDING",
    "READY_FOR_OWNER_AUTHORIZATION",
    "AUTHORIZED_FOR_RELEASE",
    "RELEASED",
    "SUSPENDED_OR_REVOKED",
)

# Gates whose remediation is strictly local engineering vs. external/owner-dependent
LOCAL_ENGINEERING_GATE_IDS = frozenset(
    {
        "G01_APP_LICENSE",
        "G03_SIGNED_RELEASE_AUTH",
        "G04_ANONYMOUS_ISOLATION",
        "G05_SCALABLE_DATABASE",
        "G06_DISTRIBUTED_SERVICES_AND_HYBRID_GPU",
        "G08_GPU_SUSTAINED_PERFORMANCE",
        "G09_BACKUP_AND_RECOVERY",
        "G10_CONTAINER_VULN_SCAN",
    }
)
EXTERNAL_PREREQUISITE_GATE_IDS = frozenset(
    {
        "G02_AI_MODEL_CLEARANCE",
        "G07_REAL_WORLD_QUALITY",
        "G11_EXTERNAL_SECURITY_ASSESSMENT",
        "G12_ABUSE_AND_MODERATION_OPS",
        "G13_PUBLIC_HOSTING_AND_FUNDING",
    }
)
OWNER_AUTH_GATE_ID = "G14_OWNER_LAUNCH_AUTHORIZATION"

GATE_IDS = LOCAL_ENGINEERING_GATE_IDS | EXTERNAL_PREREQUISITE_GATE_IDS | {OWNER_AUTH_GATE_ID}

REQUIRED_GATE_FIELDS = (
    "id",
    "gate_number",
    "name",
    "description",
    "mandatory_requirements",
    "status",
    "verification_evidence",
    "verification_date",
    "responsible_party",
    "external_dependency",
    "approval_requirement",
    "revocation_conditions",
)
DEFAULT_REGISTRY_PATH = Path(__file__).resolve().parents[2] / "docs" / "RELEASE_GATE_REGISTRY.json"


class ReleaseGateValidationError(ValueError):
    """Raised when the release gate registry violates schema or accounting invariants."""


def load_release_gate_registry(path: Path = DEFAULT_REGISTRY_PATH) -> dict[str, Any]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_release_gate_registry(raw)
    return raw


def validate_release_gate_registry(registry: dict[str, Any]) -> None:
    if not isinstance(registry, dict):
        raise ReleaseGateValidationError("Registry root must be a JSON object")
    gates = registry.get("gates")
    if not isinstance(gates, list) or len(gates) != 14:
        raise ReleaseGateValidationError(
            f"Authoritative registry must contain exactly 14 gates (got {len(gates) if isinstance(gates, list) else type(gates).__name__})"
        )

    seen_ids: set[str] = set()
    seen_nums: set[int] = set()
    by_id: dict[str, dict[str, Any]] = {}

    for g in gates:
        if not isinstance(g, dict):
            raise ReleaseGateValidationError("Each gate entry must be a JSON object")
        for field in REQUIRED_GATE_FIELDS:
            if field not in g:
                raise ReleaseGateValidationError(
                    f"Gate {g.get('id', '?')} missing required field '{field}'"
                )
        gid = g["id"]
        gnum = g["gate_number"]
        if not isinstance(gid, str) or gid not in GATE_IDS:
            raise ReleaseGateValidationError(f"Unknown gate id: {gid}")
        if type(gnum) is not int or not gid.startswith(f"G{gnum:02d}_"):
            raise ReleaseGateValidationError(f"Invalid gate_number for {gid}")
        for field in ("verification_evidence", "verification_date"):
            if not isinstance(g[field], str) or not g[field].strip():
                raise ReleaseGateValidationError(f"Gate {gid} missing {field}")
        if gid in seen_ids:
            raise ReleaseGateValidationError(f"Duplicate gate id: {gid}")
        if gnum in seen_nums or not (1 <= gnum <= 14):
            raise ReleaseGateValidationError(f"Invalid or duplicate gate_number: {gnum}")
        seen_ids.add(gid)
        seen_nums.add(gnum)

        status = g["status"]
        if status not in VALID_GATE_STATUSES:
            raise ReleaseGateValidationError(
                f"Gate {gid} has invalid status '{status}'; must be one of {VALID_GATE_STATUSES}"
            )
        if not isinstance(g["mandatory_requirements"], list) or not g["mandatory_requirements"]:
            raise ReleaseGateValidationError(f"Gate {gid} must list mandatory_requirements")
        if not isinstance(g["revocation_conditions"], list) or not g["revocation_conditions"]:
            raise ReleaseGateValidationError(f"Gate {gid} must list revocation_conditions")
        by_id[gid] = g

    # Accounting integrity invariants (Phase 3.4 / 3.5)
    # 1. G14 CANNOT be PASSED while any prerequisite gate G01-G13 is not PASSED.
    g14 = by_id.get(OWNER_AUTH_GATE_ID)
    if g14 and g14["status"] == "PASSED":
        unpassed = [g["id"] for g in gates if g["id"] != OWNER_AUTH_GATE_ID and g["status"] != "PASSED"]
        if unpassed:
            raise ReleaseGateValidationError(
                f"G14 cannot be PASSED while prerequisite gates are not PASSED: {unpassed}"
            )

    # 2. Internal testing alone must NEVER mark external pentest gate (G11) PASSED.
    g11 = by_id.get("G11_EXTERNAL_SECURITY_ASSESSMENT")
    if g11 and g11["status"] == "PASSED":
        if g11.get("independent_assessor_verified") is not True:
            raise ReleaseGateValidationError(
                "G11 cannot be PASSED without independent_assessor_verified=true"
            )

    # 3. Distributed media backup gate (G09) cannot be PASSED on local SQLite alone.
    g09 = by_id.get("G09_BACKUP_AND_RECOVERY")
    if g09 and g09["status"] == "PASSED":
        if g09.get("distributed_pg_s3_verified") is not True:
            raise ReleaseGateValidationError(
                "G09 cannot be PASSED until distributed_pg_s3_verified=true"
            )

    # 4. Container vulnerability scan gate (G10) cannot be PASSED if fixable criticals remain.
    g10 = by_id.get("G10_CONTAINER_VULN_SCAN")
    if g10 and g10["status"] == "PASSED":
        if g10.get("container_scan_clean_verified") is not True:
            raise ReleaseGateValidationError(
                "G10 cannot be PASSED without container_scan_clean_verified=true"
            )


def build_prerequisite_evidence_snapshot(registry: dict[str, Any]) -> dict[str, Any]:
    """Build a canonical, deterministic evidence snapshot covering G01-G13 independently of G14.

    This breaks the circular dependency between G14 and overall release eligibility: the project
    owner signs the SHA-256 digest of this G01-G13 snapshot, and verifying that signature clears G14.
    """
    validate_release_gate_registry(registry)
    prereqs = sorted(
        (g for g in registry["gates"] if g["id"] != OWNER_AUTH_GATE_ID),
        key=lambda x: int(x["gate_number"]),
    )
    canonical_items = [
        {
            "gate_number": int(g["gate_number"]),
            "id": str(g["id"]),
            "status": str(g["status"]),
            "verification_date": str(g["verification_date"]),
            "evidence_sha256": hashlib.sha256(
                str(g["verification_evidence"]).encode("utf-8")
            ).hexdigest(),
        }
        for g in prereqs
    ]
    payload = {
        "schema_version": str(registry.get("schema_version", "3.5.0")),
        "project": str(registry.get("project", "Morphix AI")),
        "edition": str(registry.get("edition", "")),
        "prerequisite_gates": canonical_items,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    all_prereqs_passed = all(item["status"] == "PASSED" for item in canonical_items)
    return {
        "evidence_snapshot_sha256": digest,
        "prerequisite_count": len(canonical_items),
        "all_prerequisites_passed": all_prereqs_passed,
        "unpassed_prerequisites": [
            item["id"] for item in canonical_items if item["status"] != "PASSED"
        ],
        "snapshot": payload,
    }


def determine_release_lifecycle_state(
    registry: dict[str, Any],
    *,
    owner_authorized: bool = False,
    deployment_approved: bool = False,
    production_config_verified: bool = False,
    suspended_or_revoked: bool = False,
) -> str:
    """Determine the exact non-circular release lifecycle state."""
    validate_release_gate_registry(registry)
    if suspended_or_revoked:
        return "SUSPENDED_OR_REVOKED"

    by_id = {g["id"]: g for g in registry["gates"]}
    local_unpassed = [
        gid for gid in LOCAL_ENGINEERING_GATE_IDS if gid in by_id and by_id[gid]["status"] != "PASSED"
    ]
    ext_unpassed = [
        gid
        for gid in EXTERNAL_PREREQUISITE_GATE_IDS
        if gid in by_id and by_id[gid]["status"] != "PASSED"
    ]

    if local_unpassed:
        return "ENGINEERING_IN_PROGRESS"
    if ext_unpassed:
        return "EXTERNAL_GATES_PENDING"

    # All G01-G13 prerequisites are PASSED!
    g14_passed = by_id.get(OWNER_AUTH_GATE_ID, {}).get("status") == "PASSED"
    if not (owner_authorized and g14_passed):
        return "READY_FOR_OWNER_AUTHORIZATION"

    if deployment_approved and production_config_verified:
        return "RELEASED"
    return "AUTHORIZED_FOR_RELEASE"


def summarize_release_gates(
    registry: dict[str, Any],
    *,
    owner_authorized: bool = False,
    deployment_approved: bool = False,
    production_config_verified: bool = False,
    suspended_or_revoked: bool = False,
) -> dict[str, Any]:
    """Programmatically derive exact mutually exclusive gate counts, evidence digest, and lifecycle state."""
    validate_release_gate_registry(registry)
    gates = registry["gates"]
    counts = {st: 0 for st in VALID_GATE_STATUSES}
    by_status: dict[str, list[str]] = {st: [] for st in VALID_GATE_STATUSES}
    for g in gates:
        st = g["status"]
        counts[st] += 1
        by_status[st].append(g["id"])

    total = len(gates)
    assert sum(counts.values()) == total
    if counts["BLOCKED"] > 0 or counts["NOT VERIFIED"] > 0:
        overall = "BLOCKED"
    elif counts["PARTIAL"] > 0:
        overall = "PARTIAL"
    else:
        overall = "CLEARED"

    snap = build_prerequisite_evidence_snapshot(registry)
    lifecycle_state = determine_release_lifecycle_state(
        registry,
        owner_authorized=owner_authorized,
        deployment_approved=deployment_approved,
        production_config_verified=production_config_verified,
        suspended_or_revoked=suspended_or_revoked,
    )

    return {
        "total_gates": total,
        "counts": counts,
        "by_status": by_status,
        "overall_release_status": overall,
        "lifecycle_state": lifecycle_state,
        "ready_for_owner_authorization": snap["all_prerequisites_passed"] and not suspended_or_revoked,
        "evidence_snapshot_sha256": snap["evidence_snapshot_sha256"],
        "public_release_permitted": lifecycle_state == "RELEASED",
    }


def render_checklist_markdown(registry: dict[str, Any]) -> str:
    """Render docs/RELEASE_CHECKLIST.md deterministically from the authoritative JSON registry."""
    summary = summarize_release_gates(registry)
    c = summary["counts"]
    lines = [
        f"# Morphix AI — Authoritative Pre-Public Release Readiness Checklist (Schema {registry.get('schema_version', '3.6.0')})",
        "",
        "**Authoritative Source:** [RELEASE_GATE_REGISTRY.json](RELEASE_GATE_REGISTRY.json) (validated programmatically by `backend/app/release_gates.py`)",
        f"**Release Lifecycle State:** **`{summary['lifecycle_state']}`**",
        f"**Overall Public Release Status:** **{summary['overall_release_status']}** (`ready_for_owner_authorization={str(summary['ready_for_owner_authorization']).lower()}`)",
        f"**Mutually Exclusive Gate Totals ({summary['total_gates']} Total):** "
        f"`PASSED={c['PASSED']}` · `PARTIAL={c['PARTIAL']}` · `BLOCKED={c['BLOCKED']}` · `NOT VERIFIED={c['NOT VERIFIED']}`",
        f"**Canonical G01–G13 Evidence Snapshot SHA-256:** `{summary['evidence_snapshot_sha256']}`",
        f"**Last Registry Update:** `{registry.get('updated_at', '2026-12-22')}`",
        "",
        "> **Accounting Integrity & Non-Circular Lifecycle Policy:** Every gate carries exactly one mutually exclusive status (`PASSED`, `PARTIAL`, `BLOCKED`, or `NOT VERIFIED`). Prerequisite readiness (`READY_FOR_OWNER_AUTHORIZATION`) is evaluated strictly across `G01`–`G13` independently of `G14`. Moving to `AUTHORIZED_FOR_RELEASE` additionally requires valid offline Ed25519 owner authorization bound to the canonical `evidence_snapshot_sha256`, manifest/model SHA-256s, deployment config identity, scope, key ID, and expiry. Moving to `RELEASED` additionally requires separate deployment approval and verified production configuration.",
        "",
        "---",
        "",
        "## 14-Gate Authoritative Matrix",
        "",
        "| # | Gate ID | Gate | Status | Responsible | External Dependency | Approval Required | Verified |",
        "|---:|---|---|---|---|---|---|---|",
    ]
    for g in registry["gates"]:
        lines.append(
            f"| **{g['gate_number']}** | `{g['id']}` | {g['name']} | **{g['status']}** | "
            f"{g['responsible_party']} | {g['external_dependency']} | {g['approval_requirement']} | `{g['verification_date']}` |"
        )
    lines.extend(["", "---", "", "## Gate Details, Evidence & Revocation Conditions", ""])
    for g in registry["gates"]:
        lines.extend(
            [
                f"### Gate {g['gate_number']} — `{g['id']}` ({g['name']}) — **{g['status']}**",
                f"- **Description:** {g['description']}",
                f"- **Verification Evidence:** {g['verification_evidence']}",
                f"- **Mandatory Requirements:** {'; '.join(g['mandatory_requirements'])}",
                f"- **Revocation Conditions:** {'; '.join(g['revocation_conditions'])}",
                "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"
