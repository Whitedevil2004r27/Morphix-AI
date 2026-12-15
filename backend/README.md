# Morphix local API • Windows development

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

From backend, check the supplied models and run the tests.

~~~powershell
.\.venv\Scripts\python.exe -c "from app.engine.models import load_manifest,verify_model; print([verify_model(k).key for k in load_manifest()])"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check .
~~~

Use [Phase 2.5](PHASE-2.5.md) for performance, preset settings and reproduction steps. Use a single API process. Keep authorized adult fixtures in %LOCALAPPDATA%\MorphixAI\storage\test_media\authorized_adults outside the checkout. This manually managed directory and verification copies require separate deletion. Never commit media, credentials, embeddings, or local job logs.

## Run the API in window one

```powershell
Set-Location 'C:\path\to\Morphix-AI\backend'
.\.venv\Scripts\python.exe -m app.main
```

This starts one Uvicorn process at [127.0.0.1 on port 8000](http://127.0.0.1:8000/api/v1/health). Stop with Ctrl+C. Restart after changing Python files or backend/.env. [Swagger UI](http://127.0.0.1:8000/docs), [ReDoc](http://127.0.0.1:8000/redoc) and [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) are available. The interactive docs load their UI assets from a CDN. The API and PowerShell checks work without those assets. Use a disposable test key and synthetic files for interactive documentation.

## Run the existing frontend in window two

```powershell
Set-Location 'C:\path\to\Morphix-AI'
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8000/api/v1'
npm.cmd run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

Open [AI Studio](http://127.0.0.1:5174/#studio). Keep the same browser origin and port to retain access to current drafts. The root .env.example documents the optional Vite variable. Vite variables are public. Never put access keys there. The client restricts API targets to localhost or 127.0.0.1 and refuses redirects.

1. Choose **Try synthetic sample** or select authorized files. Local previews require no API connection.
2. **Save draft** persists the regular IndexedDB draft only. Confirm permission and choose **Review workflow** to see the planned stages, retention and server status.
3. **Save to local server** uploads the video and active references, then creates a separate project. Each save creates a new snapshot. **Configure export** remains a settings screen.
4. Open **Settings → Local server copies** to open or delete a snapshot. Reopening creates an unsaved editor draft with consent cleared. Save current work before replacing it.
5. Delete any unwanted server copies before clearing browser data. Each browser origin holds a random 256-bit key in localStorage. Clearing it removes access, without deleting server files. The API stores a hash of the key. This is local workspace separation only. Anyone with the key, same-origin script access or disk access may be able to read the media.

## Exercise the live API

The following PowerShell example uses a new workspace and the included synthetic files. Run it in a separate window. It deletes only its own test project, including its unshared media. For Swagger use Authorize with a separate 64-character random lowercase hexadecimal key. If calling media POST, set kind and the X-Consent header to the literal string true. For application requests, a JSON consent value must be a boolean.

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
- A 401 indicates a missing or malformed key. A 403 indicates an untrusted origin or missing permission. A 404 can indicate another workspace or expired media. A 413 indicates the size policy. A 415 indicates unsupported content or decoding. A 422 indicates invalid fields. Check the response error fields and request ID. A 501 on a future route is deliberate.
- If the browser cannot preview a file that the backend accepts, try a browser-compatible MP4. If the API reports limited storage, check free space in both the Windows temporary directory and the private storage drive. Do not remove metadata.sqlite3 to clear individual projects.
- If an interrupted upload leaves an unattached object, known media IDs can be deleted through the API. Otherwise the retention sweep cleans it up. If an upload finishes during cancellation, check Settings before retrying.
- `MORPHIX_DEVICE` accepts `auto` (default — selects verified DirectML/CUDA GPU with automatic CPU fallback), `dml`, `cuda`, or `cpu`. GPU execution is only reported when live ONNX Runtime inference verification passes.
- See [PHASE-2.1.md](PHASE-2.1.md), [PHASE-2.2.md](PHASE-2.2.md), and [PHASE-2.3.md](PHASE-2.3.md) for model checksums, licenses, API contracts, and hardware benchmarks.
