"""Verified modular model registry, SHA-256 integrity loader, and mandatory signed release gate."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from ..config import VERSION
from .interfaces import ed25519_verify

DEFAULT_MODELS_DIR = Path(__file__).resolve().parents[2] / "models"

ELIGIBILITY_STATES = (
    "research_only",
    "verification_pending",
    "public_inference_permitted",
    "redistribution_permitted",
    "blocked",
    "revoked",
)

PUBLIC_ALLOWED_STATES = ("public_inference_permitted", "redistribution_permitted")

MANDATORY_RELEASE_GATES = (
    "application_license",
    "model_weight_clearance",
    "real_world_quality",
    "live_infrastructure",
    "independent_security_test",
    "abuse_response_staffing",
    "sustainable_funding",
)


@dataclass(frozen=True)
class ModelSpec:
    key: str
    name: str
    role: str
    filename: str
    version: str
    license: str
    commercial_use: str
    source_url: str
    size_bytes: int
    sha256: str
    path: Path
    developer: str = "unspecified"
    software_license: str = "unspecified"
    weight_license: str = "unspecified"
    license_evidence: str = ""
    redistribution_status: str = "prohibited_unverified"
    public_service_rights: str = "unverified"
    eligibility_state: str = "blocked"
    provenance_verified: bool = False
    public_eligible: bool = False
    revoked: bool = False
    required_for_replacement: bool = True
    providers: tuple[str, ...] = ()
    compatibility: dict = field(default_factory=dict)
    vram_estimate_mib: int = 0
    upstream_repo: str = ""
    training_data_notes: str = ""
    required_attribution: str = ""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


@lru_cache(maxsize=4)
def load_manifest(models_dir: Path = DEFAULT_MODELS_DIR) -> dict[str, ModelSpec]:
    manifest_path = models_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Model manifest not found: {manifest_path}")
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    specs: dict[str, ModelSpec] = {}
    for key, entry in raw.get("models", {}).items():
        model_path = models_dir / entry["filename"]
        if model_path.name != entry["filename"] or model_path.is_symlink():
            raise ValueError("Invalid model filename")
        model_path = model_path.resolve()
        if model_path.parent != models_dir.resolve() or model_path.is_symlink():
            raise ValueError(f"Unsafe model path for {key}")
        elig_state = entry.get("eligibility_state")
        if elig_state not in ELIGIBILITY_STATES:
            elig_state = (
                "public_inference_permitted"
                if (
                    bool(entry.get("public_eligible", False))
                    and bool(entry.get("provenance_verified", False))
                    and entry.get("public_service_rights") == "permitted"
                )
                else "blocked"
            )
        specs[key] = ModelSpec(
            key=key,
            name=entry["name"],
            role=entry.get("role", "unknown"),
            filename=entry["filename"],
            version=entry["version"],
            license=entry["license"],
            commercial_use=entry.get("commercial_use", "unspecified"),
            source_url=entry["source_url"],
            size_bytes=int(entry["size_bytes"]),
            sha256=entry["sha256"].lower(),
            path=model_path,
            developer=entry.get("developer", "unspecified"),
            software_license=entry.get("software_license", entry["license"]),
            weight_license=entry.get("weight_license", entry["license"]),
            license_evidence=entry.get("license_evidence", ""),
            redistribution_status=entry.get("redistribution_status", "prohibited_unverified"),
            public_service_rights=entry.get("public_service_rights", "unverified"),
            eligibility_state=elig_state,
            provenance_verified=bool(entry.get("provenance_verified", False)),
            public_eligible=bool(entry.get("public_eligible", False)),
            revoked=bool(entry.get("revoked", False)),
            required_for_replacement=bool(entry.get("required_for_replacement", True)),
            providers=tuple(entry.get("providers", ())),
            compatibility=dict(entry.get("compatibility", {})),
            vram_estimate_mib=int(entry.get("vram_estimate_mib", 0)),
            upstream_repo=entry.get("upstream_repo", ""),
            training_data_notes=entry.get("training_data_notes", ""),
            required_attribution=entry.get("required_attribution", ""),
        )
    return specs


@lru_cache(maxsize=8)
def _verified_hash(path, mtime_ns, size, inode):
    return _sha256(path)


def verify_model(key: str, models_dir: Path = DEFAULT_MODELS_DIR) -> ModelSpec:
    specs = load_manifest(models_dir)
    if key not in specs:
        raise KeyError(f"Unknown model key: {key}")
    spec = specs[key]
    if spec.revoked or spec.eligibility_state == "revoked":
        raise ValueError(f"Model {key} is revoked")
    if spec.path.is_symlink() or not spec.path.is_file():
        raise FileNotFoundError(f"Missing model file for {key}: {spec.path}")
    stat = spec.path.stat()
    actual_size = stat.st_size
    if actual_size != spec.size_bytes:
        raise ValueError(
            f"Size mismatch for {key}: expected {spec.size_bytes}, got {actual_size}"
        )
    actual_hash = _verified_hash(spec.path, stat.st_mtime_ns, stat.st_size, stat.st_ino)
    if actual_hash != spec.sha256:
        raise ValueError(
            f"SHA-256 mismatch for {key}: expected {spec.sha256}, got {actual_hash}"
        )
    return spec


verify_model.cache_clear = _verified_hash.cache_clear


class ModelRegistry:
    """Structured capability, compatibility, and fail-closed eligibility registry."""

    def __init__(self, models_dir: Path = DEFAULT_MODELS_DIR):
        self.models_dir = models_dir

    def specs(self) -> dict[str, ModelSpec]:
        return load_manifest(self.models_dir)

    def check_pipeline_compatibility(
        self,
        *,
        encoder_key: str = "arcface_w600k_r50",
        converter_key: str | None = "arcface_converter_ghost",
        generator_key: str = "ghost_1_256",
        available_providers: tuple[str, ...] | None = None,
    ) -> dict:
        specs = self.specs()
        errors: list[str] = []
        enc = specs.get(encoder_key)
        gen = specs.get(generator_key)
        conv = specs.get(converter_key) if converter_key else None

        if enc is None:
            errors.append(f"Missing identity encoder: {encoder_key}")
        if gen is None:
            errors.append(f"Missing face generator: {generator_key}")
        if enc and gen:
            enc_dim = enc.compatibility.get("output_latent_dim")
            gen_dim = gen.compatibility.get("requires_latent_dim")
            if enc_dim and gen_dim and int(enc_dim) != int(gen_dim):
                errors.append(
                    f"Latent dimension mismatch: {encoder_key} outputs {enc_dim}-D, "
                    f"but {generator_key} requires {gen_dim}-D"
                )
            req_conv = gen.compatibility.get("requires_converter")
            if req_conv and (conv is None or conv.key != req_conv):
                errors.append(f"Generator {generator_key} requires converter {req_conv}")
            if conv and enc_dim and conv.compatibility.get("input_latent_dim") != enc_dim:
                errors.append(f"Converter {conv.key} input dimension mismatch with {encoder_key}")

        vram_total = sum(
            s.vram_estimate_mib for s in (enc, conv, gen) if s is not None
        )
        if available_providers is not None:
            avail = set(available_providers)
            for s in (enc, conv, gen):
                if s and s.providers and not (set(s.providers) & avail):
                    errors.append(f"No compatible execution provider for {s.key}")

        return {
            "compatible": len(errors) == 0,
            "errors": errors,
            "estimated_vram_mib": vram_total,
        }


def model_inventory(models_dir: Path = DEFAULT_MODELS_DIR) -> dict[str, dict]:
    inventory: dict[str, dict] = {}
    try:
        specs = load_manifest(models_dir)
    except Exception:
        return inventory
    for key, spec in specs.items():
        verified = False
        try:
            verify_model(key, models_dir)
            verified = True
        except Exception:
            verified = False
        inventory[key] = {
            "name": spec.name,
            "role": spec.role,
            "developer": spec.developer,
            "version": spec.version,
            "license": spec.license,
            "software_license": spec.software_license,
            "weight_license": spec.weight_license,
            "license_evidence": spec.license_evidence,
            "commercial_use": spec.commercial_use,
            "redistribution_status": spec.redistribution_status,
            "public_service_rights": spec.public_service_rights,
            "eligibility_state": spec.eligibility_state,
            "public_eligible": spec.public_eligible,
            "revoked": spec.revoked,
            "providers": list(spec.providers),
            "compatibility": spec.compatibility,
            "vram_estimate_mib": spec.vram_estimate_mib,
            "size_bytes": spec.size_bytes,
            "sha256": spec.sha256,
            "verified": verified,
        }
    return inventory


def public_release_eligibility(
    models_dir: Path = DEFAULT_MODELS_DIR, *, required_keys: tuple[str, ...] | None = None
) -> dict:
    """Fail-closed public release eligibility check for model assets."""
    try:
        specs = load_manifest(models_dir)
    except Exception as exc:
        return {
            "eligible": False,
            "blocked_models": ["manifest"],
            "reasons": {"manifest": f"Manifest unavailable or invalid: {type(exc).__name__}"},
        }
    keys = (
        required_keys
        if required_keys is not None
        else tuple(k for k, s in specs.items() if s.required_for_replacement)
    )
    if not keys:
        return {
            "eligible": False,
            "blocked_models": ["manifest"],
            "reasons": {"manifest": "No required models declared in manifest"},
        }
    blocked: list[str] = []
    reasons: dict[str, str] = {}
    for key in keys:
        spec = specs.get(key)
        if spec is None:
            blocked.append(key)
            reasons[key] = "Missing from manifest"
            continue
        if spec.revoked or spec.eligibility_state == "revoked":
            blocked.append(key)
            reasons[key] = "Model has been revoked"
            continue
        try:
            verify_model(key, models_dir)
        except Exception as exc:
            blocked.append(key)
            reasons[key] = f"Integrity check failed ({type(exc).__name__})"
            continue
        if (
            spec.eligibility_state not in PUBLIC_ALLOWED_STATES
            or not spec.public_eligible
            or not spec.provenance_verified
            or spec.public_service_rights != "permitted"
        ):
            blocked.append(key)
            reasons[key] = (
                f"Not cleared for public service (state={spec.eligibility_state}, "
                f"public_service_rights={spec.public_service_rights}, "
                f"provenance_verified={spec.provenance_verified})"
            )
    return {
        "eligible": len(blocked) == 0,
        "blocked_models": blocked,
        "reasons": reasons,
    }


def _check_file_acl_safe(path: Path) -> tuple[bool, str]:
    """Reject world-writable release authorization files on both POSIX and Windows."""
    if os.name != "nt":
        if path.stat().st_mode & 0o002:
            return False, "Release authorization file is world-writable"
        return True, ""
    try:
        proc = subprocess.run(
            ["icacls", str(path)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        out = proc.stdout.lower()
        for line in out.splitlines():
            if ("everyone:" in line or "builtin\\users:" in line) and any(
                tok in line for tok in ("(f)", "(m)", "(w)", "(wd)")
            ):
                return False, "Release authorization file grants broad Windows write ACL"
    except Exception:
        return True, ""
    return True, ""


def canonical_authorization_payload(record: dict, *, manifest_sha256: str, keys: tuple[str, ...]) -> bytes:
    cleared = record.get("cleared_models") or {}
    payload: dict = {
        "approved_by": str(record.get("approved_by") or "").strip(),
        "approved_at": str(record.get("approved_at") or "").strip(),
        "expires_at": record.get("expires_at"),
        "manifest_sha256": manifest_sha256,
        "cleared_models": {k: str(cleared[k]).lower() for k in sorted(keys)},
    }
    if "release_version" in record:
        payload["release_version"] = str(record["release_version"])
    if "key_id" in record and record["key_id"] is not None:
        payload["key_id"] = str(record["key_id"]).strip()
    if "gates_cleared" in record and isinstance(record["gates_cleared"], list):
        payload["gates_cleared"] = sorted(str(g) for g in record["gates_cleared"])
    if "evidence_snapshot_sha256" in record and record["evidence_snapshot_sha256"] is not None:
        payload["evidence_snapshot_sha256"] = str(record["evidence_snapshot_sha256"]).strip().lower()
    if "deployment_config_id" in record and record["deployment_config_id"] is not None:
        payload["deployment_config_id"] = str(record["deployment_config_id"]).strip()
    if "authorization_scope" in record and record["authorization_scope"] is not None:
        payload["authorization_scope"] = str(record["authorization_scope"]).strip()
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _load_ed25519_keyring() -> tuple[dict[str, str], set[str]]:
    """Load configured Ed25519 public keys (supporting rotation) and revoked key IDs."""
    ring: dict[str, str] = {}
    multi = os.environ.get("MORPHIX_RELEASE_AUTHORIZATION_PUBKEYS", "").strip()
    if multi:
        if multi.startswith("{"):
            parsed = json.loads(multi)
            if isinstance(parsed, dict):
                for kid, hx in parsed.items():
                    ring[str(kid).strip()] = str(hx).strip()
        else:
            for item in multi.split(","):
                if ":" in item:
                    kid, hx = item.split(":", 1)
                    ring[kid.strip()] = hx.strip()
    single = os.environ.get("MORPHIX_RELEASE_AUTHORIZATION_PUBKEY", "").strip()
    if single and "default" not in ring:
        ring["default"] = single
    revoked_raw = os.environ.get("MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS", "").strip()
    revoked = {k.strip() for k in revoked_raw.split(",") if k.strip()} if revoked_raw else set()
    return ring, revoked


def verify_release_authorization(
    authorization_spec: str | None,
    models_dir: Path = DEFAULT_MODELS_DIR,
    *,
    required_keys: tuple[str, ...] | None = None,
    require_signature: bool = False,
    require_gates: bool = False,
    expected_release_version: str | None = VERSION,
    expected_evidence_snapshot_sha256: str | None = None,
    expected_deployment_config_id: str | None = None,
    expected_scope: str | None = None,
) -> dict:
    """Verify a digest-bound, expirable, optionally/mandatorily signed owner release authorization.

    When `require_signature=True` (enforced in `public` deployment profile):
      - Unsigned approvals and missing signing keys ALWAYS fail closed.
      - Prefers asymmetric Ed25519 (`MORPHIX_RELEASE_AUTHORIZATION_PUBKEY` hex, 32 bytes) so
        the private signing key never exists in the application process; also supports
        `MORPHIX_RELEASE_AUTHORIZATION_KEY` HMAC-SHA256 when configured.
      - Requires explicit non-expired `expires_at` and exact `release_version` match.
    """
    if not authorization_spec or not authorization_spec.strip():
        return {"authorized": False, "reason": "Missing owner release authorization"}
    raw_text = authorization_spec.strip()
    try:
        if raw_text.startswith("{"):
            record = json.loads(raw_text)
        else:
            p = Path(raw_text)
            if not p.is_file() or p.is_symlink():
                return {"authorized": False, "reason": "Release authorization file missing or unsafe"}
            acl_ok, acl_reason = _check_file_acl_safe(p)
            if not acl_ok:
                return {"authorized": False, "reason": acl_reason}
            record = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"authorized": False, "reason": "Malformed release authorization payload"}

    if not isinstance(record, dict):
        return {"authorized": False, "reason": "Release authorization must be a JSON object"}
    if record.get("revoked") is True:
        return {"authorized": False, "reason": "Release authorization has been revoked"}
    approved_by = str(record.get("approved_by") or "").strip()
    approved_at = str(record.get("approved_at") or "").strip()
    if not approved_by:
        return {"authorized": False, "reason": "Release authorization missing approved_by"}
    try:
        datetime.fromisoformat(approved_at)
    except ValueError:
        return {"authorized": False, "reason": "Release authorization has invalid approved_at timestamp"}

    expires_at = record.get("expires_at")
    if require_signature and not expires_at:
        return {"authorized": False, "reason": "Signed release authorization requires expires_at"}
    if expires_at is not None:
        try:
            exp_dt = datetime.fromisoformat(str(expires_at))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=UTC)
            if exp_dt <= datetime.now(UTC):
                return {"authorized": False, "reason": "Release authorization has expired"}
        except ValueError:
            return {"authorized": False, "reason": "Release authorization has invalid expires_at timestamp"}

    rec_version = record.get("release_version")
    if rec_version is not None and expected_release_version and str(rec_version) != expected_release_version:
        return {"authorized": False, "reason": "Release authorization release_version mismatch"}
    if require_signature and expected_release_version and str(rec_version or "") != expected_release_version:
        return {"authorized": False, "reason": "Signed release authorization must bind exact release_version"}

    if require_gates:
        gates = set(record.get("gates_cleared") or [])
        missing_gates = sorted(set(MANDATORY_RELEASE_GATES) - gates)
        if missing_gates:
            return {
                "authorized": False,
                "reason": f"Release authorization missing mandatory gates: {', '.join(missing_gates)}",
            }

    if expected_evidence_snapshot_sha256:
        rec_ev = str(record.get("evidence_snapshot_sha256") or "").strip().lower()
        if rec_ev != expected_evidence_snapshot_sha256.strip().lower():
            return {
                "authorized": False,
                "reason": "Release authorization evidence_snapshot_sha256 mismatch",
            }
    if expected_deployment_config_id:
        rec_cfg = str(record.get("deployment_config_id") or "").strip()
        if rec_cfg != expected_deployment_config_id.strip():
            return {
                "authorized": False,
                "reason": "Release authorization deployment_config_id mismatch",
            }
    if expected_scope:
        rec_scope = str(record.get("authorization_scope") or "").strip()
        if rec_scope != expected_scope.strip():
            return {
                "authorized": False,
                "reason": "Release authorization scope mismatch",
            }

    manifest_path = models_dir / "manifest.json"
    if not manifest_path.is_file():
        return {"authorized": False, "reason": "Model manifest missing"}
    actual_manifest_sha = _sha256(manifest_path)
    if str(record.get("manifest_sha256") or "").lower() != actual_manifest_sha:
        return {"authorized": False, "reason": "Release authorization manifest_sha256 mismatch"}

    try:
        specs = load_manifest(models_dir)
    except Exception:
        return {"authorized": False, "reason": "Failed to load manifest"}
    keys = (
        required_keys
        if required_keys is not None
        else tuple(k for k, s in specs.items() if s.required_for_replacement)
    )
    cleared = record.get("cleared_models")
    if not isinstance(cleared, dict):
        return {"authorized": False, "reason": "Release authorization missing cleared_models map"}
    for key in keys:
        spec = specs.get(key)
        if spec is None or str(cleared.get(key) or "").lower() != spec.sha256:
            return {"authorized": False, "reason": f"Release authorization hash mismatch for {key}"}

    try:
        keyring, revoked_kids = _load_ed25519_keyring()
    except Exception:
        return {"authorized": False, "reason": "Malformed Ed25519 keyring configuration"}
    hmac_key = os.environ.get("MORPHIX_RELEASE_AUTHORIZATION_KEY", "").strip()
    canonical = canonical_authorization_payload(record, manifest_sha256=actual_manifest_sha, keys=keys)
    signed_scheme: str | None = None
    used_key_id: str | None = None

    if keyring:
        req_kid = str(record.get("key_id") or "default").strip()
        if req_kid in revoked_kids:
            return {"authorized": False, "reason": f"Signing key_id '{req_kid}' has been revoked"}
        pubkey_hex = keyring.get(req_kid, "")
        if not pubkey_hex:
            return {"authorized": False, "reason": f"Unknown Ed25519 signing key_id '{req_kid}'"}
        sig_hex = str(record.get("signature") or "").strip().lower()
        if len(pubkey_hex) != 64 or len(sig_hex) != 128:
            return {"authorized": False, "reason": "Malformed Ed25519 key or signature encoding"}
        try:
            pub_bytes = bytes.fromhex(pubkey_hex)
            sig_bytes = bytes.fromhex(sig_hex)
        except ValueError:
            return {"authorized": False, "reason": "Malformed Ed25519 key or signature"}
        if not ed25519_verify(pub_bytes, canonical, sig_bytes):
            return {"authorized": False, "reason": "Release authorization Ed25519 signature invalid"}
        signed_scheme = "ed25519"
        used_key_id = req_kid
    elif hmac_key:
        provided_sig = str(record.get("signature") or "").strip().lower()
        expected_sig = hmac.new(hmac_key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
        if not provided_sig or not hmac.compare_digest(provided_sig, expected_sig):
            return {"authorized": False, "reason": "Release authorization HMAC signature mismatch"}
        signed_scheme = "hmac-sha256"
    elif require_signature:
        return {
            "authorized": False,
            "reason": "Public release mode requires Ed25519 (MORPHIX_RELEASE_AUTHORIZATION_PUBKEY/PUBKEYS) or HMAC signing configuration",
        }

    return {
        "authorized": True,
        "approved_by": approved_by,
        "approved_at": approved_at,
        "expires_at": expires_at,
        "release_version": rec_version,
        "signed": signed_scheme is not None,
        "signature_scheme": signed_scheme,
        "key_id": used_key_id,
        "manifest_sha256": actual_manifest_sha,
        "evidence_snapshot_sha256": record.get("evidence_snapshot_sha256"),
        "deployment_config_id": record.get("deployment_config_id"),
        "authorization_scope": record.get("authorization_scope"),
    }
