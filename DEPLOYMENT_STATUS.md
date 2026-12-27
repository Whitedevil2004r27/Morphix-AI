# Morphix AI — Deployment Status Dashboard

**Last Updated:** `2026-12-27`  
**Active Local Branch:** `fix/ci-control-plane-readiness` (branched from `4dd0dcd`, **NOT pushed / NOT merged**)  
**Budget Used:** **₹0 / \$0**  
**External Resources Created:** **0** (no cloud accounts, no deployments)

---

## 1. Environment Status

| Environment | Status | Endpoint | AI Processing | Database |
| --- | --- | --- | --- | --- |
| **Local Windows Studio** | **VERIFIED & READY** | `http://127.0.0.1:5174` / `:8000` | Enabled locally (RTX 2050 DirectML, 5 models verified) | SQLite Schema 31 (34 tables) |
| **Local Slim Control Plane** | **VERIFIED (ISOLATED VENV)** | TestClient (no heavy deps) | Fail-closed HTTP `503` | SQLite/PG compatible |
| **Local Docker Staging (`deploy/`)** | **VERIFIED HISTORICALLY** (`G10 PASSED` in Phase 3.7) | `https://127.0.0.1:8443` | Disabled (`MORPHIX_PUBLIC_AI_ENABLED=false`) | PostgreSQL 16 TLS (32 tables) |
| **GitHub Actions CI (Remote)** | **PENDING PUSH & REMOTE RUN** | `.github/workflows/ci.yml` | Disabled | N/A |
| **Cloud Private Staging (₹0)** | **NOT DEPLOYED** | Pending owner approval | Disabled | Neon PG Free (proposed) |
| **Public Production** | **BLOCKED (`EXTERNAL_GATES_PENDING`)** | Not provisioned | Fail-closed HTTP `503` | Not provisioned |

---

## 2. Verification Matrix (Verified Locally vs. Remote / Untested)

| Check / Component | Scope | Status | Actual Evidence |
| --- | --- | --- | --- |
| `.gitignore` template exceptions | Local Git | **VERIFIED** | `git check-ignore -v` confirms `.env.staging.example`, `.env.production.example`, `deploy/.env.public.example` unignored; `.env` & `backend/.env` still ignored |
| Strict env template validation | Local Python | **VERIFIED** | `ENV_TEMPLATES_VERIFIED_OK` (all 3 templates exist, no duplicate keys, `MORPHIX_PUBLIC_AI_ENABLED=false`, `public` profile, strict sessions, HTTPS origins) |
| Ruff lint (`backend/app`, `backend/tests`) | Full venv | **VERIFIED** | `All checks passed!` |
| Full backend `pip check` | Full venv | **VERIFIED** | `No broken requirements found.` |
| Slim control-plane `pip check` | Clean Python 3.11 venv | **VERIFIED** | `No broken requirements found.` |
| Heavy-dependency isolation (`numpy`, `cv2`, `av`, `PIL`, `mediapipe`, `onnxruntime`, `torch`) | Clean Python 3.11 venv | **VERIFIED** | `CONTROL_PLANE_DEPS_ISOLATED_OK` |
| Control-plane `pytest` (`test_control_plane.py`) | Clean Python 3.11 venv | **VERIFIED** | `6 passed, 1 warning in 2.90s` (includes session revoke + confirmed `DELETE` cleanup) |
| Full backend `pytest` (`backend/tests`) | Full venv | **VERIFIED** | `256 passed, 1 skipped in 138.82s (0:02:18)` |
| Frontend telemetry tests (`node --test`) | Local Node 24 | **VERIFIED** | `8 / 8 passed` (`162.44ms`) |
| Vite production build (`npm.cmd run build`) | Local Node 24 | **VERIFIED** | `✓ built in 1.45s` (`dist/`) |
| Docker control-plane build & startup | Local machine | **SKIPPED / UNVERIFIED** | `DOCKER_NOT_AVAILABLE` on Windows PATH |
| GitHub Actions remote workflow run | GitHub | **NOT VERIFIED** | Branch `fix/ci-control-plane-readiness` has not been pushed yet |
| Dependabot moderate alert (`#1`) | GitHub | **OPEN** | Reported previously on `main`; review at GitHub Security tab |
| Live Neon / Upstash / Render / Cloudflare Pages | External Cloud | **UNTESTED** | Zero external accounts/resources created |
| Release Gates (`G01`–`G14`) | Registry | **8 PASSED / 1 PARTIAL / 5 BLOCKED** | Unchanged; see [docs/RELEASE_GATE_REGISTRY.json](docs/RELEASE_GATE_REGISTRY.json) |
