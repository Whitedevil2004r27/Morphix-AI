# Morphix AI — CI Pipeline Repair & Slim Control-Plane Readiness Report

**Date:** `2026-12-27`  
**Branch:** `fix/ci-control-plane-readiness` (base commit: `4dd0dcd`)  
**Remote Push Status:** **NOT PUSHED / NOT MERGED** (strictly local verification per execution boundaries)  
**Budget Used:** **₹0 / \$0**  
**Public AI State:** **Fail-closed / Disabled** (`MORPHIX_PUBLIC_AI_ENABLED=false`)

---

## 1. Executive Summary

All CI manifest-tracking issues and slim control-plane dependency-isolation defects have been fixed and verified locally on branch `fix/ci-control-plane-readiness`:

1. **GitHub Actions CI failure root cause resolved:** `.gitignore` rule `.env.*` ignored `deploy/.env.public.example`, `.env.staging.example`, and `.env.production.example`. Explicit negations were added while real `.env` and `backend/.env` files remain ignored.
2. **Slim backend dependency isolation resolved:**
   - **Issue A (`NumPy` import chain):** Deferred `import numpy as np` under `if TYPE_CHECKING:` in `backend/app/engine/interfaces.py`.
   - **Issue B (`PyAV` / `Pillow` import on session revocation):** Moved `import av` and `from PIL import Image` inside `inspect_file()` in `backend/app/services/media_service.py` so `session_service.revoke_session(..., delete_data=True)` executes `sweep()` without heavy media libraries.
3. **Clean isolated Python 3.11 control-plane verification passed:** All **6/6** tests in `backend/tests/test_control_plane.py` passed in a fresh venv containing only `backend/requirements-control-plane.txt` + `pytest==9.2.0` + `httpx==0.29.0` with **zero** heavy CV/AI/media packages installed.
4. **Full backend & frontend suites passed:** Ruff (`All checks passed!`), full backend `pytest` (**`256 passed, 1 skipped`**), frontend telemetry (**`8/8 passed`**), and Vite production build (**`1.45s`**).
5. **Pre-existing user changes preserved:** Existing uncommitted modifications in `FINAL_REPORT.md`, `Studio.jsx`, `backend/README.md`, `backend/app/engine/tracker.py`, `backend/app/engine/video.py`, `backend/app/main.py`, `backend/app/services/detection_service.py`, `backend/app/services/job_service.py`, `backend/tests/test_detection.py`, `backend/app/engine/worker_power.py`, `backend/tests/test_worker_power.py`, `backend/verify_simswap_endurance.py`, `backend/verify_simswap_media.py`, and `DEPLOYMENT_FINAL_REPORT.md` were left untouched.

> **Important:** Local verification passed, **not** remote GitHub Actions. Do not mark GitHub Actions as passed until `fix/ci-control-plane-readiness` is pushed and the remote workflow completes green.

---

## 2. Root Causes Identified

| ID | Root Cause | Impact | Resolution |
| --- | --- | --- | --- |
| **RC-01** | `.gitignore` line 6 (`.env.*`) ignored `deploy/.env.public.example`, `.env.staging.example`, and `.env.production.example` | GitHub Actions failed with `FileNotFoundError` during deployment manifest verification | Added explicit negations (`!/.env.staging.example`, `!/.env.production.example`, `!/deploy/.env.public.example`); kept real `.env` excluded |
| **RC-02** | Top-level `import numpy as np` in `backend/app/engine/interfaces.py` (used only for type hints) | `control_plane.py` → `reports.py` → `abuse_service.py` → `models.py` → `interfaces.py` failed to import without NumPy | Moved `import numpy as np` inside `if TYPE_CHECKING:` (`from __future__ import annotations` already enabled) |
| **RC-03** | Top-level `import av` and `from PIL import Image` in `backend/app/services/media_service.py` | `DELETE /api/v1/session` with `delete_data=True` called `media_service.sweep()`, triggering `ModuleNotFoundError` (HTTP 500) in slim environments | Moved `from PIL import Image` and `import av` into `inspect_file()` where media decoding actually occurs |
| **RC-04** | `.github/workflows/ci.yml` installed `pytest` without running backend tests and used a weak substring check for `MORPHIX_PUBLIC_AI_ENABLED=false` | Silent regressions possible; duplicate or conflicting env keys would not be caught | Split workflow into `frontend`, `backend-lint-and-policy` (strict env parser + forbidden file check), `control-plane-isolation` (clean deps + `pip check` + `pytest`), and manually gated `deploy-staging-gate` |
| **RC-05** | `deploy/.env.public.example` lacked `MORPHIX_WORKER_MODE`, `MORPHIX_DB_POOL_*`, `MORPHIX_DEPLOYMENT_APPROVED`, `MORPHIX_PRODUCTION_CONFIG_VERIFIED`, and commented `MORPHIX_DATABASE_URL` | Template drift relative to actual `Settings` model | Added the missing fields (all secret-free, `MORPHIX_PUBLIC_AI_ENABLED=false`) |

---

## 3. Files Created & Modified (By This Task)

### Files Created
- `CI_BACKEND_READINESS_REPORT.md` — this report.

### Files Modified
- `.gitignore` — explicit exceptions for the 3 secret-free environment example templates.
- `.github/workflows/ci.yml` — upgraded CI jobs (`frontend`, `backend-lint-and-policy`, `control-plane-isolation`, gated `deploy-staging-gate`).
- `deploy/.env.public.example` — aligned with `Settings` fields (`MORPHIX_PUBLIC_AI_ENABLED=false`, `MORPHIX_WORKER_MODE=external`, DB pool settings, commented PostgreSQL DSN).
- `backend/app/engine/interfaces.py` — deferred `import numpy as np` under `if TYPE_CHECKING:`.
- `backend/app/services/media_service.py` — moved `import av` and `from PIL import Image` inside `inspect_file()`.
- `backend/tests/test_control_plane.py` — added `test_control_plane_has_no_heavy_imports` and `test_control_plane_session_revoke_with_data_deletion` (verifying `delete_data=True` validation `422`, confirmed deletion `200`, revoked reuse `401`, and zero heavy imports).
- `DEPLOYMENT_STATUS.md` — updated to reflect verified local branch state and distinguish local checks from pending remote CI.

### Existing Example Templates Verified (Not Ignored Anymore)
- `deploy/.env.public.example`
- `.env.staging.example`
- `.env.production.example`

### Dependency Changes
- **None added or upgraded.** `backend/requirements-control-plane.txt` and `backend/requirements.txt` remain unchanged.

---

## 4. Commands Executed & Actual Test Results

| Check | Command | Actual Output / Result | Status |
| --- | --- | --- | :---: |
| Gitignore verification | `git check-ignore -v deploy/.env.public.example .env.staging.example .env.production.example .env backend/.env` | 3 templates negated (`!` rules); `.env` and `backend/.env` still ignored | **PASS** |
| Strict env template check | Python key/value parser verifying no duplicates, `MORPHIX_PUBLIC_AI_ENABLED=false`, `public` profile, strict sessions, secure cookies, HTTPS origins, non-empty hosts | `ENV_TEMPLATES_VERIFIED_OK` | **PASS** |
| Frontend telemetry tests | `node --test src/processingTelemetry.test.mjs` | `8 pass, 0 fail` (`162.44ms`) | **PASS** |
| Vite production build | `npm.cmd run build` | `✓ built in 1.45s` (2235 modules) | **PASS** |
| Backend Ruff lint | `.\backend\.venv\Scripts\ruff.exe check backend\app backend\tests` | `All checks passed!` | **PASS** |
| Full venv `pip check` | `.\backend\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.` | **PASS** |
| Slim venv install + `pip check` | Fresh `%TEMP%\morphix-cp-venv` with `requirements-control-plane.txt` + `pytest==9.2.0` + `httpx==0.29.0` | `No broken requirements found.` | **PASS** |
| Heavy-dep absence check | `importlib.util.find_spec` on `numpy`, `cv2`, `av`, `PIL`, `mediapipe`, `onnxruntime`, `torch` | `CONTROL_PLANE_DEPS_ISOLATED_OK` | **PASS** |
| Control-plane `pytest` (isolated venv) | `%TEMP%\morphix-cp-venv\Scripts\python.exe -m pytest -c backend/pyproject.toml backend/tests/test_control_plane.py -q` | `6 passed, 1 warning in 2.90s` | **PASS** |
| Full backend `pytest` (full venv) | `.\backend\.venv\Scripts\python.exe -m pytest -c backend\pyproject.toml backend\tests -q` | `256 passed, 1 skipped in 138.82s (0:02:18)` | **PASS** |
| Docker control-plane build/run | `Get-Command docker` | `DOCKER_NOT_AVAILABLE` on Windows PATH | **SKIPPED** |
| Remote GitHub Actions CI run | Not pushed per boundary | Pending branch push & PR | **NOT VERIFIED** |

*Note on warning:* The single warning in the isolated control-plane run is a non-fatal `StarletteDeprecationWarning` noting `httpx` with `starlette.testclient` is deprecated in favor of `httpx2`.

---

## 5. Control-Plane Endpoint Verification (Inside Clean Isolated Python 3.11 Venv)

| Endpoint | Expected | Verified |
| --- | :---: | :---: |
| `GET /api/v1/health` | `200`, `ai_available=false`, `public_release_eligible=false` | **PASS** |
| `POST /api/v1/session` | `201` | **PASS** |
| `GET /api/v1/session` (valid key) | `200` | **PASS** |
| `GET /api/v1/session` (missing key) | `401` | **PASS** |
| `DELETE /api/v1/session` (revoke only) | `200` | **PASS** |
| `DELETE /api/v1/session` (`delete_data=true`, missing `confirm`) | `422` | **PASS** |
| `DELETE /api/v1/session` (`delete_data=true`, `confirm="DELETE"`) | `200`, zero heavy imports | **PASS** |
| `GET /api/v1/session` (revoked key) | `401` | **PASS** |
| `POST /api/v1/reports` (valid report + workspace key) | `201` | **PASS** |
| `GET /api/v1/health` (unauthorized `Origin`) | `403` | **PASS** |
| `/api/v1/media`, `/detections`, `/jobs`, `/exports`, `/system/capabilities` | `503` (fail-closed) | **PASS** |
| `/docs`, `/openapi.json` (in `public` profile) | `404` | **PASS** |

---

## 6. Remaining Technical Blockers & External Release Requirements

### Technical Blockers / Items Outside This Scope
- **Docker control-plane image build/startup:** Could not be executed locally because `docker` is not on the Windows PATH (`DOCKER_NOT_AVAILABLE`).
- **GitHub Dependabot alert #1 (Moderate):** Still open on `main`; needs review and patching.
- **Same-origin cookie boundary for cross-site staging:** `*.pages.dev` ↔ `*.onrender.com` requires either a same-origin proxy (`/api/v1/*` Pages Function / custom domain) or `MORPHIX_SESSION_COOKIE_ENABLED=false` (header-only `X-Workspace-Key` + `X-CSRF-Token`).
- **Card-free private S3 storage:** Cloudflare R2 requires a payment card on file; durable shared S3 remains deferred under strict no-card ₹0 policy.
- **Remote GitHub Actions run:** Cannot be marked `PASSED` until this branch is pushed and executed on GitHub.

### External Public Release Gates (Unchanged)
Per `docs/RELEASE_GATE_REGISTRY.json`: **`PASSED=8`, `PARTIAL=1`, `BLOCKED=5`, `NOT VERIFIED=0`**.
- `G02_AI_MODEL_CLEARANCE` (`BLOCKED`)
- `G07_REAL_WORLD_QUALITY` (`BLOCKED`)
- `G11_EXTERNAL_SECURITY_ASSESSMENT` (`BLOCKED`)
- `G12_ABUSE_AND_MODERATION_OPS` (`PARTIAL`)
- `G13_PUBLIC_HOSTING_AND_FUNDING` (`BLOCKED`)
- `G14_OWNER_LAUNCH_AUTHORIZATION` (`BLOCKED`)

---

## 7. Private Staging Readiness Assessment

- **Local Control-Plane Code & Dependencies:** **READY** — clean isolated Python 3.11 venv installs with zero conflicts, zero heavy CV/AI imports, and passes all 6 control-plane tests including confirmed workspace deletion.
- **CI Workflow Definition:** **READY FOR GITHUB CI VERIFICATION** — all three env templates are unignored and strictly validated, and CI runs real control-plane isolation tests.
- **Cloud Deployment:** **NOT DEPLOYED** (requires explicit approval, Docker/Render build verification, and owner sign-in on Neon, Upstash, Render, and Cloudflare Pages).

---

## 8. Recommended Next Step

Review the local diff on `fix/ci-control-plane-readiness`, commit **only** the CI/control-plane files listed in Section 3 (keeping the other unrelated local working-tree edits separate), push `fix/ci-control-plane-readiness` as a PR against `main`, and verify the live GitHub Actions workflow (`frontend`, `backend-lint-and-policy`, `control-plane-isolation`) passes remotely.

---

## Readiness Verdict

**`READY FOR GITHUB CI VERIFICATION`**
