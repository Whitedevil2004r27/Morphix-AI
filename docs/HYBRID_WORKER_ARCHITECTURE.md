# Morphix AI — Hybrid Windows + WSL 2 Staging Architecture (Phase 3.2)

## 1. Architectural Boundary

Windows DirectML (`DmlExecutionProvider` for the NVIDIA RTX 2050 4 GiB GPU) relies on native Windows DirectX 12 and **does not operate inside Linux containers**. Morphix AI therefore uses a clean hybrid architecture on Windows 11 development hosts:

```text
+-------------------------------------------------------------------+
| Windows 11 Host (Native DirectML GPU Runtime)                     |
|  - Native Launcher (start-morphix.ps1): 127.0.0.1:5174 & :8000    |
|  - Native DirectML Worker (backend/.venv): RTX 2050 4 GiB, 1 GPU  |
|  - Connects over loopback 127.0.0.1 ONLY to WSL backing services  |
+-----------------------------+-------------------------------------+
                              | 127.0.0.1 loopback ONLY (hybrid override)
+-----------------------------v-------------------------------------+
| WSL 2 Ubuntu-24.04 (.wslconfig: 4 GiB RAM / 4 CPU / 2 GiB swap)   |
|  - Nginx (non-root, TLS 1.2/1.3): 127.0.0.1:8443                  |
|  - FastAPI Replicas (backend-1, backend-2): public profile, AI=OFF|
|  - Maintenance Worker (app.worker --role maintenance)             |
|  - PostgreSQL 16 (TLS + morphix_app) : internal (+127.0.0.1:5432) |
|  - Valkey 8 (BSD-3-Clause)           : internal (+127.0.0.1:6379) |
|  - VersityGW S3 (Apache-2.0)         : internal (+127.0.0.1:9000) |
+-------------------------------------------------------------------+
```

## 2. Verified Loopback Connectivity (`verify_hybrid_and_browsers_p32.py`)

Verified live from Windows Python 3.14 to the running WSL 2 Docker Compose stack (`docker-compose.yml` + `docker-compose.hybrid.yml`):
- `127.0.0.1:8443` (Nginx HTTPS reverse proxy): **Connected & Verified** (`deployment_profile: "public"`, `ai_available: false`)
- `127.0.0.1:5432` (PostgreSQL 16 TLS): **Connected & Verified**
- `127.0.0.1:6379` (Valkey 8): **Connected & Verified**
- `127.0.0.1:9000` (VersityGW S3): **Connected & Verified**

## 3. Security Rules

- Production `deploy/docker-compose.yml` keeps `postgres`, `valkey`, and `s3` on `internal: true` with **zero host port bindings**.
- `deploy/docker-compose.hybrid.yml` is strictly for private single-host development and binds ONLY to `127.0.0.1` (never `0.0.0.0`).
- Public AI processing stays fail-closed (`MORPHIX_PUBLIC_AI_ENABLED=false`) on the staging stack; GPU inference runs exclusively in authorized local research mode on the native Windows host with `max_workers=1`.
