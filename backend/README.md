# Morphix AI v1.0.0 Local Research Preview • Windows development

Use PowerShell 5.1 / 7.2+ and 64-bit Python 3.11. This build runs on one trusted Windows account. Keep the server bound to loopback, with no public tunnel, proxy or shared network access. No system CUDA toolkit, GPU driver modification, external FFmpeg executable or paid API key is required. Local AI detection, tracking, portrait validation, and face replacement (GHOST 1.0 via ONNX Runtime DirectML GPU or CPU fallback) run completely locally.

## First installation

Replace C:\path\to\Morphix-AI with your checkout path. On a clean checkout, install the Python and Node dependencies once. Use two PowerShell windows. The commands below call the environment interpreter directly so activation and execution policy changes are unnecessary.

```powershell
Set-Location 'C:\path\to\Morphix-AI'
node -v
npm.cmd ci
Set-Location backend
py -0p
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

## Local models and verification

Review [manifest.json](models/manifest.json) and the upstream license for every artifact. Obtain the exact five files only if permitted for your research. Place them under backend/models using the filenames in the manifest. The app verifies file size and SHA-256. The checks establish integrity only. GHOST converter and generator weight rights remain unverified. InsightFace weights restrict use to noncommercial research. Public deployment remains blocked.

### Optional native 512 px replacement

The five base files support GHOST. For SimSwap, also install `simswap_unofficial_512.onnx` and `arcface_converter_simswap.onnx` from the [FaceFusion models-3.0.0 inventory](https://huggingface.co/facefusion/models-3.0.0/tree/main) under `backend/models` for authorized local research only. The manifest pins both file sizes and SHA-256 hashes. No additional weights are bundled or downloaded at startup.

In Studio, open Settings and choose **Face model → SimSwap · 512 px (unofficial)** before generating. If either optional file fails verification the option is disabled. The model choice travels with project settings. Changing it requires a fresh generation. The source and reference stay on this machine. Review eyes, gaze, teeth and facial motion in the comparison player. The 512 model is slower and may change the expression. GHOST remains the default for speed and existing projects. Pre-generation estimates are specific to GHOST.

For repeatable laptop timings, connect AC power and use the same preset and media. Compare first runs separately from warm runs. Local Studio warns when Windows reports battery power during SimSwap generation. Completion details include time spent in SimSwap and, when available, NVIDIA graphics clocks sampled under load. Samples exclude the first frame and may be absent for short jobs or multiple GPUs. A low clock reading alone cannot identify a power or thermal limit. Inference overlaps CPU work, so stage times do not add up to elapsed time.

### Optional DirectML acceleration for SimSwap 512

On local Windows hosts with at least eight CPUs reported by OpenCV, the launcher sets the process-wide OpenCV pool to four threads before starting the worker. Other configurations keep two. The same FIFO lends the portrait landmarker to SimSwap. Each crop gets new landmarks and expression scores, and the worker clears the scores when it releases the landmarker. DirectML generation overlaps landmark and mask preparation with native crop alignment and inference. No generated frames or face observations are reused between jobs.

For timings, `detect_ms` counts work in the prefetch thread. `landmarks_ms` measures time the render loop waits on the landmark task. It excludes work already completed during alignment and inference, so it cannot measure the total cost of MediaPipe.

The local Windows worker automatically uses a verified `models/simswap_512_dml.onnx` cache alongside the verified original and converter. Only the spatial layers use FP16. Identity projection, normalization and residual arithmetic stay in FP32. The crop remains 512 × 512. Numerical differences are visible in pixel comparisons. Check eye detail and motion before exporting. Studio's timing breakdown reports the precision of the active generator.

To opt out, set `$env:MORPHIX_SIMSWAP_FP32 = '1'` before starting the launcher. Restart the worker when changing precision. CPU and CUDA use the original model. A missing or mismatched cache or a DirectML session initialization failure retries with the original graph. The cache is a local research derivative subject to the same restrictions as the source. Never upload or distribute it.

To reproduce the cache locally, run from `backend` with the original verified files installed and the Windows environment active. The builder uses ONNX Runtime DirectML 1.24.4 and an isolated build-only ONNX package. It rejects unrecognized source and output hashes before installing anything into the model directory.

```powershell
$tools = Join-Path $env:TEMP 'morphix-onnx-1.17.0'
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --no-deps --target $tools onnx==1.17.0
$prior = $env:PYTHONPATH
try {
    $env:PYTHONPATH = $tools
    .\.venv\Scripts\python.exe build_simswap_dml.py
} finally {
    $env:PYTHONPATH = $prior
}
```

To exercise the optional path in the Edge test, set `$env:MORPHIX_VERIFY_SIMSWAP = '1'` before running local browser verification. Remove that variable afterward to exercise GHOST.

For repeated timing tests, use `python verify_simswap_speed.py` with the same separate Playwright interpreter and a fresh isolated `LOCALAPPDATA` outside the checkout. It launches the production app and submits three authorized synthetic jobs with identical final settings. It requires the two optional files and the same free ports as Phase 2.8. Run the full Phase 2.8 verification separately after benchmarking.

From backend, check all seven files when both models are installed and run the tests.

~~~powershell
.\.venv\Scripts\python.exe -c "from app.engine.models import model_inventory; print({k:m['verified'] for k,m in model_inventory().items()})"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check .
~~~

Use [Phase 2.5](PHASE-2.5.md) for performance, preset settings and reproduction steps. Use a single API process. Keep authorized adult fixtures in %LOCALAPPDATA%\MorphixAI\storage\test_media\authorized_adults outside the checkout. This manually managed directory and verification copies require separate deletion. Never commit media, credentials, embeddings, or local job logs.

## Local browser verification

From the checkout root, run `./verify-release.ps1 -Mode Local -IncludeBrowser` in PowerShell with ports 5174 and 8000 free. Finish any benchmarks first. The script uses the backend virtual environment for the application and media validator. The separate `python.exe` on PATH needs Playwright and the machine needs Microsoft Edge. The check runs the production launcher with disposable browser profiles and fresh private storage under the printed temporary directory. It also checks the downloaded video, AAC packet timing and disclosure. The script returns a failure if either the browser journey or media validation fails. Keep the resulting synthetic evidence private.

Balanced and High use bounded contrast enhancement on the generated face before enlargement. The facial detail setting controls the effect. Lower it if eye or lip edges look harsh. Fast skips this step. Export scaling cannot recover missing facial detail.

## Recommended local startup

After provisioning dependencies and weights, return to the checkout root. Run .\check-system.ps1 and then .\start-morphix.ps1 or use start-morphix.cmd. Another PowerShell window can run .\stop-morphix.ps1, or use Ctrl+C in the launcher. Keep ports 8000 and 5174 free. The server uses the production frontend and the same browser origin as the development setup. If script execution is restricted, leave policy unchanged and use .\backend\.venv\Scripts\python.exe .\backend\local_launcher.py start or replace start with check or stop. The launcher uses an instance-specific file and verifies process identity. Stop it with the same storage environment. Manual servers are outside its control.

The following separate terminals are an alternative for development only.

## Run the API in window one

```powershell
Set-Location 'C:\path\to\Morphix-AI\backend'
.\.venv\Scripts\python.exe -m app.main
```

This starts one Uvicorn process at [127.0.0.1 on port 8000](http://127.0.0.1:8000/api/v1/health). Stop with Ctrl+C. Restart after changing Python files or backend/.env. [Local API guide](http://127.0.0.1:8000/docs) and [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) are available without external assets.

## Run the existing frontend in window two

```powershell
Set-Location 'C:\path\to\Morphix-AI'
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8000/api/v1'
npm.cmd run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

Open [AI Studio](http://127.0.0.1:5174/#studio). Keep the same browser origin and port to retain access to current drafts. The root .env.example documents the optional Vite variable. Vite variables are public. Never put access keys there. The client restricts API targets to localhost or 127.0.0.1 and refuses redirects.

1. Choose **Try synthetic sample** or select authorized files. Local previews require no API connection.
2. Use **Analyze video** after confirming permission. Choose an authorized track and validate the portrait. Uploading a new portrait requires renewed permission. Only valid assignments can generate.
3. **Save draft** writes immediately to the browser. Autosave also runs after edits. **Save server copy** and **Generate Video** save separate SQLite snapshots. Review generated frames and configure delivery in **Export**.
4. Use **My Projects** or **Settings** to open, rename, duplicate or delete snapshots. Copies reuse existing uploads and their deadlines. Opening a snapshot creates a browser draft with consent cleared and can recover a matching completed generation.
5. Delete any unwanted server copies before clearing browser data. Each browser origin holds a random 256-bit key in localStorage. Clearing it removes access, without deleting server files. The API stores a hash of the key. This is local workspace separation only. Anyone with the key, same-origin script access or disk access may be able to read the media.

## Exercise the live API

The following PowerShell example uses a new workspace and the included synthetic files. Run it in a separate window. It deletes only its own test project, including its unshared media. If calling media POST, set kind and the X-Consent header to the literal string true. For application requests, a JSON consent value must be a boolean.

```powershell
$ErrorActionPreference = 'Stop'
Set-Location 'C:\path\to\Morphix-AI'
$api = 'http://127.0.0.1:8000/api/v1'
Invoke-RestMethod "$api/health"
Invoke-RestMethod "$api/system/capabilities" | ConvertTo-Json -Depth 4
$bytes = [byte[]]::new(32)
[Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
$key = [Convert]::ToHexString($bytes).ToLowerInvariant()
$headers = @{ 'X-Workspace-Key' = $key }
$upload = @{ 'X-Workspace-Key' = $key; 'X-Consent' = 'true' }
$video = Invoke-RestMethod "$api/media?kind=video" -Method Post -Headers $upload -Form @{file=Get-Item '.\public\original.mp4'}
$photo = Invoke-RestMethod "$api/media?kind=reference" -Method Post -Headers $upload -Form @{file=Get-Item '.\public\result.webp'}
Invoke-RestMethod "$api/media/$($video.id)" -Headers $headers
$body = @{
    name='Synthetic API check'
    consent=$true
    video_id=$video.id
    assignments=@(@{track_id='sample-0';reference_id=$photo.id})
} | ConvertTo-Json -Depth 5
$item = Invoke-RestMethod "$api/projects" -Method Post -Headers $headers -ContentType 'application/json' -Body $body
$uri = "$api/projects/$($item.id)"
Invoke-RestMethod "$api/projects" -Headers $headers
Invoke-RestMethod $uri -Method Patch -Headers $headers -ContentType 'application/json' -Body '{"settings":{"identity_strength":0.8}}'
(Invoke-RestMethod $uri -Headers $headers).settings
Invoke-RestMethod $uri -Method Delete -Headers $headers
```

To fetch private file bytes before deleting that project, use the same headers and append the content query. Choose an unused local filename.

```powershell
$target = Join-Path $env:TEMP ("morphix-" + [guid]::NewGuid() + ".mp4")
Invoke-WebRequest "$api/media/$($video.id)?content=true" -Headers $headers -OutFile $target
```

GET media without that query returns metadata. For an independent upload, DELETE its media URL with the same workspace key. Deleting media removes relevant assignments and clears affected project consent. Project DELETE removes current unshared assets. Media detached by PATCH remains independently addressable until explicit deletion or expiry.

## Configuration and retention

- Backend configuration comes from the process environment and backend/.env. Values are validated at startup. MORPHIX_ORIGINS is a JSON list of exact trusted loopback origins. Restart Vite after changing its API base.
- Default private storage is **%LOCALAPPDATA%\MorphixAI\storage**. It contains metadata.sqlite3, uploads, references, temporary and outputs. MORPHIX_STORAGE must be a dedicated directory outside the web root. Never point it to a shared folder. The cleanup worker removes abandoned UUID-named files there.
- MORPHIX_RETENTION_HOURS defaults to 168 and accepts 1 through 8760. The deadline is recorded at upload. Changing it affects new uploads. Access to expired media is denied immediately. Cleanup runs on startup and every five minutes while running. Files locked by Windows are retried. Stale temporary files are swept after one hour. Project metadata remains until deleted. Browser drafts have separate retention.
- MORPHIX_VIDEO_LIMIT and MORPHIX_REFERENCE_LIMIT use bytes, with hard ceilings of 500 and 20 MiB respectively. One file per request, maximum two concurrent parses. Large uploads use temporary spooling and a separate staged copy. Budget at least twice the upload size plus working space. The server checks media headers and decodes a video frame or a complete still. It does not check every video frame. Images must be static and at most 40 megapixels. Video frames are capped at 33,554,432 pixels.
- Storage is not encrypted by the app. Use a private Windows profile. The consent record captures a declaration and timestamp. It cannot prove identity or permission. No remote inference or media processing is enabled.

## Automated checks

```powershell
Set-Location 'C:\path\to\Morphix-AI\backend'
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\python.exe -m pip check
Set-Location ..
npm.cmd run build
```

Tests use temporary databases and generated synthetic fixtures, plus the bundled synthetic audio/video sample. Run from this repository with public/original.mp4 present.

## Troubleshooting

- If py -3.11 fails, inspect py -0p and select the installed 64-bit 3.11 interpreter. If binary wheels are unavailable, check interpreter architecture and your package index. Avoid switching to a prerelease Python.
- If imports fail, check the current directory and run the explicit environment interpreter. Backend imports expect C:\path\to\Morphix-AI\backend.
- For a busy port, run Get-NetTCPConnection -State Listen -LocalPort 8000,5174 and check the process owner. Reuse the running development servers where possible. Do not stop unrelated processes.
- A 401 indicates a missing or malformed key. A 403 indicates an untrusted origin or missing permission. A 404 can indicate another workspace or expired media. A 413 indicates the size policy. A 415 indicates unsupported content or decoding. A 422 indicates invalid fields. Check the response error fields and request ID. A 409 can mean the preview is unavailable or the project snapshot changed. A 410 means the file can no longer be served.
- If the browser cannot preview a file that the backend accepts, try a browser-compatible MP4. If the API reports limited storage, check free space in both the Windows temporary directory and the private storage drive. Do not remove metadata.sqlite3 to clear individual projects.
- If an interrupted upload leaves an unattached object, known media IDs can be deleted through the API. Otherwise the retention sweep cleans it up. If an upload finishes during cancellation, check Settings before retrying.
- `MORPHIX_DEVICE` accepts `auto` (default — selects verified DirectML/CUDA GPU with automatic CPU fallback), `dml`, `cuda`, or `cpu`. GPU execution is only reported when live ONNX Runtime inference verification passes.
- See [PHASE-2.1.md](PHASE-2.1.md), [PHASE-2.2.md](PHASE-2.2.md), and [PHASE-2.3.md](PHASE-2.3.md) for model checksums, licenses, API contracts, and hardware benchmarks.

## Phase 2.6 export API

With the same X-Workspace-Key, POST /api/v1/exports after generation. Supply job_id, consent set to true and an optional output object. The default copies the labelled High quality MP4 with original timing and audio when present. Use GET /api/v1/exports for local history. Run only one backend process so generation and export share one worker.

See [the API table, test commands and hardware measurements](PHASE-2.6.md). Only the synthetic benchmark fixture builder uses the bundled Windows FFmpeg executable. Edge verification uses a separate Python installation with Playwright. Keep verification logs and copies outside the checkout.

## Phase 2.7 workflow

A single FIFO executor handles detection, portrait work, generation and export. Run only one backend process. GET /api/v1/workspace returns the most recent 25 jobs per type with active jobs first, managed media bytes, loaded provider and workspace retention. PUT the same route with an integer hours field from 1 to the configured ceiling for new uploads. POST /api/v1/workspace/cleanup runs the standard expiry sweep. Browser drafts and verification copies have separate lifetimes.

GET /api/v1/media/{id}?clock=true returns sorted presentation times for up to 120,000 timestamped packets. GET /api/v1/projects/{id} can include master_id for a compatible authorized generation. Job and export reads remain workspace-scoped. See [Phase 2.7](PHASE-2.7.md) for test commands and limitations.

## Phase 2.8 storage and recovery

Keep the launcher stopped during maintenance. From backend, run the following to take a verified private SQLite snapshot. Recovery creates a new directory under private storage and leaves the live database untouched.

~~~powershell
.\.venv\Scripts\python.exe metadata_backup.py
.\.venv\Scripts\python.exe metadata_backup.py --recover BACKUP_ID
~~~

The backup contains sensitive metadata and geometry. It omits uploads, outputs, model files and browser data. Preserve corresponding media separately under the same private controls. Inspect the recovered directory, copy only matching, authorized files into its managed folders while offline and point MORPHIX_STORAGE at that isolated directory to check it. The original browser key and origin are still required. Never replace a live SQLite file or mix WAL files. Recovery cannot extend an expired grant.

Schema 30 (32 verified tables) uses versioned migrations under `backend/app/models/migrations/` (`029_workspaces_and_quotas.sql`, `030_worker_leases_and_audit.sql`), automatic verified pre-migration backups (`<storage>/backups/pre-migration-v<N>-*.sqlite3`), immediate transactions, foreign-key checking, and parameterized repositories (`backend/app/repositories/`). Startup refuses unknown schema versions. Operator commands from `backend/`: `.\.venv\Scripts\python.exe -m app.admin integrity`, `verify-models`, `metrics`, `purge-expired`, `reports`, `triage-report`, `suspend-workspace`, `unsuspend-workspace`, and `revoke-workspace`. Legacy job grant links have no invented attestation times. POST, PATCH, DELETE and PUT JSON bodies are capped at 64 KiB. Video checks bound declared duration to `MORPHIX_MAX_VIDEO_DURATION_SECONDS` (default 7200 s), declared rate to 240 FPS and estimated and decoded frames to 120,000. `DELETE /api/v1/workspace` requires `confirm: "RESET"`; `DELETE /api/v1/session` revokes the anonymous session (and with `delete_data: true, confirm: "DELETE"` erases owned server state). See [docs/ANONYMOUS_SESSIONS.md](../docs/ANONYMOUS_SESSIONS.md), [docs/DATABASE_ARCHITECTURE.md](../docs/DATABASE_ARCHITECTURE.md), [docs/BACKUP_RECOVERY.md](../docs/BACKUP_RECOVERY.md), [PHASE-2.9.md](PHASE-2.9.md), and [FINAL_REPORT.md](../FINAL_REPORT.md).
