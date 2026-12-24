# Morphix AI · Phase 2.9 Verification & Readiness Report

**Date:** 2026-12-19
**Edition:** v1.0.0 Local Research Preview + Phase 2.9 (Open-Source Licensing Prep, Clean Single-OpenCV Environment, Schema 30, Repositories, Security Hardening & Pre-Public Readiness)

## Summary of Phase 2.9 Changes

1. **Open-Source Licensing Preparation (Pending Owner Approval):**
   - Prepared draft Apache-2.0 text ([docs/LICENSE.Apache-2.0.draft](../docs/LICENSE.Apache-2.0.draft)), draft `NOTICE` ([docs/NOTICE.draft](../docs/NOTICE.draft)), [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md), [docs/DEPENDENCY_LICENSES.md](../docs/DEPENDENCY_LICENSES.md), and CycloneDX 1.5 SBOM ([docs/SBOM.json](../docs/SBOM.json)).
   - Strictly separated application source licensing from pretrained AI model weights. No root `LICENSE` committed without project-owner approval.

2. **AI Model Licensing Audit, Alternative Research & Fail-Closed Eligibility Gate:**
   - Audited all 5 models against official upstream sources ([MODEL_LICENSES.md](../MODEL_LICENSES.md)): OpenCV YuNet (MIT) and MediaPipe Face Landmarker (Apache-2.0) are cleared; InsightFace ArcFace R50 (non-commercial research only) and converted GHOST 1.0 + identity converter weights (unverified conversion + VGGFace2/CelebA-HQ non-commercial dataset provenance) remain blocked.
   - Evaluated OpenCV SFace (Apache-2.0 weights — cleared encoder, requires retrained generator/converter), AdaFace (non-commercial weights), `inswapper_128` (non-commercial weights), SimSwap (CC-BY-NC), and GHOST 2.0 (heavy PyTorch3D/EMOCA pipeline + research datasets). No drop-in cleared generator exists yet.
   - Upgraded `backend/models/manifest.json` to `schema_version: 2.9` with per-model provenance and `public_eligible` flags; implemented fail-closed `public_release_eligibility()` in `backend/app/engine/models.py` and enforced it inside `require_ai_enabled()` (`backend/app/services/abuse_service.py`) so enabling `MORPHIX_PUBLIC_AI_ENABLED=true` alone cannot expose uncleared weights publicly.

3. **Clean Single-OpenCV Environment & Live Dependency Audits:**
   - Live `pip-audit` (PyPI/OSV): **0 known vulnerabilities** across all pinned Python packages.
   - Live `npm audit`: **0 vulnerabilities** across 90 Node packages.
   - Resolved duplicate `opencv-contrib-python` + `opencv-python-headless` installation by verifying `mediapipe==1.4.0` requires `opencv-contrib-python` while `opencv-python-headless` had zero dependents, testing the full 157-test suite inside an isolated clean venv (`.venv-clean`), removing `opencv-python-headless==5.1.0.95` from `backend/requirements.txt`, and rebuilding canonical `backend/.venv` cleanly (53 packages, `pip check` exit 0, `check-system.ps1` verified).

4. **Database Schema 30, Table Count Verification & Repository Abstraction:**
   - Verified exact SQLite table inventory: corrected earlier "21 tables" note to **29 tables (Schema 29)** and **32 tables (Schema 30)** after adding `worker_leases`, `workspace_suspensions`, and `abuse_report_actions` (`backend/app/models/migrations/030_worker_leases_and_audit.sql`).
   - Extracted parameterized repositories under `backend/app/repositories/` (`WorkspaceRepository`, `ProjectRepository`, `MediaRepository`, `JobRepository`).
   - Authored reference PostgreSQL 16 DDL ([backend/app/models/postgres_schema.sql](app/models/postgres_schema.sql)) — live PostgreSQL execution remains pending because `psql`/Docker are not installed on this host.

5. **Production Security Hardening, Distributed Rate Limiting, Storage & Operator Workflow:**
   - Public profile (`MORPHIX_DEPLOYMENT_PROFILE=public`) now enforces `strict_sessions=True` at startup, minimizes `/api/v1/health` output, and blocks `/api/v1/system/capabilities` (`403`).
   - Added `RedisRateLimiter` (atomic Lua sliding-window script with **fail-closed `503`** outage policy) in `backend/app/services/abuse_service.py`.
   - Added `StorageBackend` (`LocalStorageBackend` + private `S3StorageBackend` adapter) in `backend/app/services/storage_backend.py`.
   - Expanded `backend/app/admin.py` with `verify-models`, `metrics`, `triage-report`, `suspend-workspace`, and `unsuspend-workspace`.
   - Updated `src/api/client.js` for same-origin `/api/v1` and HTTPS production targets, and added abuse reporting (`POST /api/v1/reports`) + model release status into Studio Settings (`src/StudioTools.jsx`).
   - Prepared optional container/deployment configs under `deploy/` (pending live Docker build/test because Docker is absent on this host).

## Verification Scope & Limitations

- Local research mode remains fully operational on Windows 11 DirectML (`127.0.0.1:5174` / `8000`) with 1 concurrent GPU worker.
- Real authorized conversational footage, external penetration testing, live PostgreSQL/Redis/Docker verification, owner `LICENSE` approval, and legally cleared replacement AI model weights remain open public release gates ([docs/RELEASE_CHECKLIST.md](../docs/RELEASE_CHECKLIST.md)).
