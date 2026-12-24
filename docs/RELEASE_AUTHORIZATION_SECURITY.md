# Morphix AI — Release Authorization Security & Threat Model (Phase 3.8)

**Implementation:** `backend/app/engine/models.py::verify_release_authorization()`, `backend/app/engine/interfaces.py` (PyCA Ed25519), `backend/app/services/abuse_service.py::require_ai_enabled()`, `backend/app/api/health.py::health()`.

---

## 1. Threat Model & Problem Statement

In Phase 3.1/3.2, `verify_release_authorization()` bound approvals to the `manifest.json` SHA-256 and every required model weight SHA-256, and supported optional HMAC-SHA256 verification when `MORPHIX_RELEASE_AUTHORIZATION_KEY` was configured. Three residual threats remained:
1. **Conditional Signing Risk:** If an operator deployed in `public` mode and accidentally omitted the signing key env var, an unsigned JSON approval file could have been accepted.
2. **Symmetric Key Exposure Risk:** With HMAC-SHA256, the application process holds the same secret key that signs approvals—meaning a compromised backend container or leaked runtime env var could forge a new approval JSON.
3. **Version/Gate Drift & Loose File ACLs:** An old approval could be replayed across a new software release version or before all mandatory release gates were cleared, or an approval file on Windows/Linux with overly permissive write ACLs could be modified by an unprivileged local user.

---

## 2. Phase 3.8 Mandatory Signed Public Release Controls

Public health and AI requests share `require_ai_enabled()`. The [release lifecycle](RELEASE_LIFECYCLE.md) requires the live 14-gate registry, approved deployment and verified configuration. The guard passes the current G01–G13 digest, expected deployment configuration ID and scope to `verify_release_authorization()` with both `require_signature` and `require_gates` enabled. A missing registry or target binding blocks processing.

Every single one of the following checks **MUST** pass or the system **fails closed (HTTP 503 / `ai_available=false`)**:

| Control | Enforcement Rule | Failure Behavior |
|---|---|---|
| **Asymmetric Ed25519 Verification (Required)** | `MORPHIX_RELEASE_AUTHORIZATION_PUBKEY` (64 hex chars / 32-byte Ed25519 public key) verifies `signature` over `canonical_authorization_payload(...)`. The Ed25519 **private signing key NEVER exists** on application servers or in container env vars! | Invalid/missing signature or malformed key -> `authorized=False` (HTTP 503) |
| **Legacy HMAC-SHA256** | The lower-level verifier retains compatibility. Public processing requires an Ed25519 result. | A legacy result alone cannot authorize public service. |
| **Mandatory Expiry (`expires_at`)** | Required in signed public mode; ISO-8601 UTC timestamp must be strictly in the future. | Missing, malformed, or expired -> `authorized=False` (HTTP 503) |
| **Revocation Flag (`revoked`)** | Any record with `"revoked": true` is immediately rejected. | `authorized=False` (HTTP 503) |
| **Exact Release Version Binding** | `release_version` in the signed payload MUST equal `app.config.VERSION`. | Missing or mismatched version -> `authorized=False` (HTTP 503) |
| **Mandatory Release Gates (`gates_cleared`)** | The seven signed categories below supplement the current registry and evidence digest. | Any missing gate -> `authorized=False` (HTTP 503) |
| **Manifest & Weight Digest Binding** | `manifest_sha256` must match live SHA-256 of `backend/models/manifest.json` AND `cleared_models[k]` must match every required model's SHA-256. Any edit to `manifest.json` or weights immediately invalidates the signature. | Mismatch -> `authorized=False` (HTTP 503) |
| **File Permission / ACL Guard** | When `MORPHIX_PUBLIC_RELEASE_AUTHORIZATION` points to a file path: rejects symlinks, rejects POSIX world-writable (`mode & 0o002`), and on Windows inspects `icacls` to reject `Everyone` or `BUILTIN\Users` write/modify/full-control ACLs. | Unsafe path or broad write ACL -> `authorized=False` (HTTP 503) |
| **Implementation** | PyCA `cryptography` in `backend/app/engine/interfaces.py`. Local test vectors cover verification. | Verification failures deny processing. |

---

## 3. Canonical Signed Payload Structure

```json
{
  "approved_at": "2026-12-21T00:00:00+00:00",
  "approved_by": "Project Owner",
  "cleared_models": {
    "model_key": "<64-hex-sha256>"
  },
  "expires_at": "2027-03-21T00:00:00+00:00",
  "authorization_scope": "<approved-scope>",
  "deployment_config_id": "<approved-config-id>",
  "evidence_snapshot_sha256": "<current-prerequisite-digest>",
  "key_id": "<approved-key-id>",
  "gates_cleared": [
    "abuse_response_staffing",
    "application_license",
    "independent_security_test",
    "live_infrastructure",
    "model_weight_clearance",
    "real_world_quality",
    "sustainable_funding"
  ],
  "manifest_sha256": "<64-hex-sha256-of-manifest.json>",
  "release_version": "1.0.0"
}
```
Serialized via `json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")` and signed offline with the owner's Ed25519 private seed. Only the resulting JSON (with `"signature": "<128-hex-ed25519-sig>"`) and the 32-byte public key (`MORPHIX_RELEASE_AUTHORIZATION_PUBKEY`) are deployed to staging/production servers.

---

## 4. Current Production / Staging Status

- **No owner release authorization file or signing key has been created.**
- `MORPHIX_PUBLIC_AI_ENABLED=false` and `MORPHIX_PUBLIC_RELEASE_AUTHORIZATION=""` remain enforced across all staging manifests.
- Even if an attacker or misconfiguration sets `MORPHIX_PUBLIC_AI_ENABLED=true`, public AI remains **double-locked** by both `verify_release_authorization(..., require_signature=True, require_gates=True)` and `public_release_eligibility()`.
