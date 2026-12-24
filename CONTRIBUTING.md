# Contributing to Morphix AI

Morphix AI is a free, open-source AI video face-transformation Studio. No accounts, logins, paywalls, or commercial tiers are planned or accepted.

## Ground Rules

1. **Preserve the core philosophy:** No login/registration walls, no paid feature gates, no covert telemetry, no fabricated AI outputs or progress.
2. **Never commit restricted or private data:**
   - No private videos, portraits, generated outputs, or verification captures.
   - No AI model weights (`backend/models/*.onnx`, `*.task`). Only `backend/models/manifest.json` belongs in git.
   - No SQLite databases, backups, `.env` secrets, workspace keys, or identity embeddings.
3. **Preserve responsible AI and consent safeguards:**
   - Explicit authorization for uploads, detection, validation, generation, and export.
   - Revoking or changing inputs invalidates stale grants.
   - Mandatory visible and metadata AI-generated disclosure on every generated/exported frame.
   - Never auto-replace unselected or uncertain faces.
4. **Keep local and self-hosted workflows working:** Do not require external cloud services or paid APIs to run Morphix AI locally.

## Development Setup

See [README.md](README.md) and [backend/README.md](backend/README.md) for Windows setup with Python 3.11 and Node 24.

## Verification Checklist Before Submitting Changes

Run all four checks from the repository root / `backend`:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\python.exe -m pip check
Set-Location ..
npm.cmd run build
```

All tests must pass using the bundled synthetic fixtures (`public/original.mp4` and `public/result.webp`) without network dependencies.

## Security Issues

Do not open public issues for security vulnerabilities. Follow [SECURITY.md](SECURITY.md).

## Licensing & Dependencies

Application source code licensing is pending project-owner approval (draft Apache-2.0 text in [docs/LICENSE.Apache-2.0.draft](docs/LICENSE.Apache-2.0.draft) and [docs/NOTICE.draft](docs/NOTICE.draft); evaluation in [docs/OPEN_SOURCE_LICENSE_EVALUATION.md](docs/OPEN_SOURCE_LICENSE_EVALUATION.md)) and is always kept strictly separate from third-party AI model weight licenses ([MODEL_LICENSES.md](MODEL_LICENSES.md)). Third-party software attributions and CycloneDX SBOM live in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [docs/SBOM.json](docs/SBOM.json). Keep Python environments single-OpenCV (`opencv-contrib-python` only, required by `mediapipe`).
