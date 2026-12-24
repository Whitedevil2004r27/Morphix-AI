# Morphix AI — Self-Hosting Guide

> **Licensing Notice:** Morphix AI's default replacement weights include InsightFace (`arcface_w600k_r50.onnx`, noncommercial research only) and converted GHOST weights (redistribution/commercial rights unverified). Self-hosting is currently restricted to **private, local, noncommercial research** unless you supply weights whose license permits your intended deployment. See [MODEL_LICENSES.md](../MODEL_LICENSES.md).

## Requirements

- **OS:** Windows 11 (verified) or Linux/macOS with Python 3.11+ and Node 24+ (GPU acceleration verified on Windows DirectML; Linux CUDA requires matching `onnxruntime-gpu`).
- **Hardware:** 8+ CPU threads, 16 GiB RAM, 4 GiB+ VRAM GPU recommended (CPU fallback works automatically at lower FPS), 10+ GiB free disk space outside the checkout for private storage.

## Step 1 — Install Dependencies

```powershell
git clone <your-local-or-fork-url> morphix-ai
cd morphix-ai
npm.cmd ci
npm.cmd run build

cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
Copy-Item .env.example .env
```

## Step 2 — Provision Verified Model Artifacts

Inspect `backend/models/manifest.json` and [MODEL_LICENSES.md](../MODEL_LICENSES.md). Obtain the five model files only where permitted for your use and place them in `backend/models/`. Verify SHA-256 checksums:

```powershell
.\.venv\Scripts\python.exe -c "from app.engine.models import load_manifest,verify_model; print([verify_model(k).key for k in load_manifest()])"
```

## Step 3 — Configure Private Storage & Limits (`backend/.env`)

Set `MORPHIX_STORAGE` to a dedicated private directory **outside** the repository checkout. Never point it at a shared drive or web root. Review retention, rate limits, and per-workspace quotas in `backend/.env.example`.

## Step 4 — Start Locally

From the repository root:

```powershell
.\check-system.ps1
.\start-morphix.ps1
```

Stop cleanly with `.\stop-morphix.ps1` or `Ctrl+C`.

## Step 5 — Routine Operations

```powershell
Set-Location backend
# Check SQLite integrity & foreign keys
.\.venv\Scripts\python.exe -m app.admin integrity

# Check model SHA-256 integrity & public release eligibility
.\.venv\Scripts\python.exe -m app.admin verify-models

# Inspect privacy-safe operational metrics
.\.venv\Scripts\python.exe -m app.admin metrics

# Manually purge expired/revoked workspaces and orphaned files
.\.venv\Scripts\python.exe -m app.admin purge-expired

# Inspect & triage abuse reports, or suspend/revoke abusive workspaces
.\.venv\Scripts\python.exe -m app.admin reports --status open

# Create an offline verified metadata backup (stop launcher first)
.\.venv\Scripts\python.exe metadata_backup.py
```

## Optional Container Configuration

Linux CPU/CUDA staging files are provided under `deploy/` (`Dockerfile.backend`, `Dockerfile.frontend`, `nginx.conf`, `docker-compose.yml`, `.env.public.example`). Native Windows DirectML acceleration does **not** use Docker; run `.\start-morphix.ps1` directly on Windows. Note that Docker was not installed on the development host so container builds remain pending live verification.
