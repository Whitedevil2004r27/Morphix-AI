# Morphix AI — Non-Circular Release Lifecycle Specification (Phase 3.8)

**Implementation:** [`backend/app/release_gates.py`](../backend/app/release_gates.py) · [`backend/app/engine/models.py`](../backend/app/engine/models.py)  
**Authoritative Registry:** [`docs/RELEASE_GATE_REGISTRY.json`](RELEASE_GATE_REGISTRY.json)  
**Current Lifecycle State:** **`EXTERNAL_GATES_PENDING`** (all 8 local engineering gates `G01`, `G03`, `G04`, `G05`, `G06`, `G08`, `G09`, and `G10` are now genuinely `PASSED`; external gates `G02`, `G07`, `G11`, `G12`, `G13` remain open; `G14` remains `BLOCKED` and unsigned)

---

## 1. Breaking the G14 Circular Dependency

In earlier drafts, overall release clearance required `G14` (Final Owner Launch Authorization), while `G14` required overall release clearance. Phase 3.5 breaks that circularity cleanly by introducing a deterministic **prerequisite evidence snapshot** covering **only `G01`–`G13`** (`build_prerequisite_evidence_snapshot()`):

1. Canonical JSON serialization of gates `1` through `13` (`gate_number`, `id`, `status`, `verification_date`, `evidence_sha256`, plus registry metadata) produces an immutable 64-hex **`evidence_snapshot_sha256`**.
2. Modifying `G14` never changes `evidence_snapshot_sha256`; changing a covered field in G01–G13 invalidates prior bindings. The evidence hash covers the registry evidence string. Linked documents and artifacts require separate inspection.
3. The project owner signs the `evidence_snapshot_sha256` **offline** with their Ed25519 private key only after `ready_for_owner_authorization == True` (`G01`–`G13` all `PASSED`).

---

## 2. Six Mutually Exclusive Lifecycle States

| Lifecycle State | Exact Programmatic Entry Condition | Public AI Permitted? |
|---|---|---|
| **`ENGINEERING_IN_PROGRESS`** | Any local engineering gate (`G01`, `G03`, `G04`, `G05`, `G06`, `G08`, `G09`, `G10`) is not `PASSED` | **No (Fail-Closed `503`)** |
| **`EXTERNAL_GATES_PENDING`** | All local engineering gates `PASSED`, but any external gate (`G02`, `G07`, `G11`, `G12`, `G13`) is not `PASSED` | **No (Fail-Closed `503`)** |
| **`READY_FOR_OWNER_AUTHORIZATION`** | All 13 prerequisite gates (`G01`–`G13`) are `PASSED`; `G14` not yet signed/verified | **No (Fail-Closed `503`)** |
| **`AUTHORIZED_FOR_RELEASE`** | All 14 gates `PASSED` AND `verify_release_authorization(..., require_signature=True, require_gates=True)` succeeds | **No. Separate deployment approval and verified production configuration are pending.** |
| **`RELEASED`** | `AUTHORIZED_FOR_RELEASE` PLUS separate explicit deployment approval AND verified production configuration | **Only with the independent public AI switch enabled and runtime checks satisfied** |
| **`SUSPENDED_OR_REVOKED`** | Explicit `suspended_or_revoked=True` in lifecycle calculation. The runtime independently rejects revoked approvals and disabled processing. | **No (Immediate Fail-Closed `503`)** |

---

The lifecycle calculator consumes explicit inputs. The kill switch independently denies public processing and does not rewrite registry status. Only `RELEASED` sets `public_release_permitted=true`. G14 changes cannot complete the prerequisite snapshot. All 14 exact IDs must match their numbers and G09–G11 verification flags must be literal JSON true for a pass.

Public health and processing share `require_ai_enabled`. Public mode requires the validated registry at `docs/RELEASE_GATE_REGISTRY.json` relative to the project root, all 14 passes, a matching signed release and eligible models. The staging image currently omits this registry and stays closed. The expected `MORPHIX_DEPLOYMENT_CONFIG_ID` and `MORPHIX_AUTHORIZATION_SCOPE` default to empty. `MORPHIX_DEPLOYMENT_APPROVED` and `MORPHIX_PRODUCTION_CONFIG_VERIFIED` are separate operator attestations, both false by default. They cannot establish authority by themselves. Keep `MORPHIX_PUBLIC_AI_ENABLED=false`. No production configuration or approval is supplied.

## 3. Bound Fields in Offline Ed25519 Owner Authorization (`verify_release_authorization()`)

The canonical payload includes `approved_by` and `approved_at` in addition to the release fields below. The public guard requires Ed25519 via PyCA `cryptography==51.0.1`.
- `release_version` (exact application version)
- `evidence_snapshot_sha256` (canonical SHA-256 of prerequisite gates `G01`–`G13`)
- `manifest_sha256` (exact SHA-256 of `backend/models/manifest.json`)
- `cleared_models` (exact SHA-256 of every required model artifact)
- `deployment_config_id` (immutable target environment configuration identifier)
- `authorization_scope` (e.g., `public-beta-v1`)
- `key_id` (include explicitly for rotation, legacy records default to `default`, checked against `MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS`)
- `expires_at` (mandatory bounded UTC expiration timestamp)
- `gates_cleared` (complete mandatory gate list)

*Private signing keys are NEVER generated automatically and NEVER stored inside application runtimes or containers.*
