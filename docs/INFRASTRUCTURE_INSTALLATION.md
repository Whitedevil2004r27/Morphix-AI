# Morphix AI — Local Staging Infrastructure Installation Plan (Phase 3.1)

> **Approval Gate:** No system-level software, Windows optional features, firewall rules, or GPU drivers have been installed or modified automatically. Owner approval is required before executing any installation command below.

## 1. Verified Host Inventory (Phase 3.1 Recheck)

| Component | Verified Status on Development Host |
|---|---|
| OS | Windows 11 Build 26300 |
| CPU / RAM | Intel Core i5-12450H · 15.65 GiB RAM |
| GPU | NVIDIA GeForce RTX 2050 · 4 GiB VRAM · DirectML (`onnxruntime-directml 1.24.4`) |
| Disk | ~185.6 GiB free on `C:\` |
| WSL 2 | Enabled · `Ubuntu-24.04` installed (includes `/usr/bin/openssl`, `/usr/bin/python3`) |
| Python / Node | Python 3.11.9 (`backend/.venv`, single OpenCV) · Node.js 24.14.0 |
| Docker / Compose | **Not installed** (neither Windows nor WSL `Ubuntu-24.04`) |
| PostgreSQL (`psql`) | **Not installed** |
| Redis / Valkey | **Not installed** |
| MinIO / RustFS / S3-local | **Not installed** |
| Nginx / Caddy | **Not installed** |

## 2. Provisioning Options Compared

| Dimension | Option A: Docker Desktop (WSL 2 backend) | Option B: Docker Engine inside existing WSL 2 `Ubuntu-24.04` (**Recommended**) | Option C: Native Isolated Windows Services |
|---|---|---|---|
| **Idle RAM overhead** | ~1.2–2.0 GiB (Desktop GUI + VM) | **~350–600 MiB** (headless `dockerd` inside existing WSL 2 VM) | ~400–700 MiB across 4 native daemons |
| **Disk footprint** | ~2.5 GiB + container images (~1.2 GiB) | **~450 MiB** + container images (~1.2 GiB) | ~1.0 GiB across native installers |
| **Licensing** | Docker Subscription Service Agreement (free for personal/small business <250 employees & <\$10M revenue) | **Apache-2.0** (`docker-ce`, `containerd`, `docker-compose-plugin`) | Per-package (PostgreSQL License, BSD-3 Valkey, AGPL-3.0 MinIO, BSD-2 Nginx) |
| **Reproducibility** | High (`deploy/docker-compose.yml` directly) | **High** (`deploy/docker-compose.yml` directly from WSL 2) | Low (OS-specific service configs; diverges from Linux staging/prod) |
| **Networking & Isolation** | Private Docker bridge (`morphix-internal`) | **Private Docker bridge (`morphix-internal`)**, loopback port binding only (`127.0.0.1:8443`) | Requires manual Windows Firewall rules & per-service bind hardening |
| **Maintenance** | GUI auto-updates | Standard `apt` updates inside `Ubuntu-24.04` | Manual upgrades across 4 independent Windows installers |
| **Native DirectML AI Compatibility** | Containerized Linux lacks DirectML; keep native Windows AI worker outside Docker | **Containerized Linux lacks DirectML; keep native Windows AI worker outside Docker** | Native Windows AI engine stays directly accessible |

### Key Hardware Constraint — DirectML & Containers

ONNX Runtime DirectML (`DmlExecutionProvider`) relies on the Windows DirectX 12 runtime and **does not operate inside Linux containers**. In Options A and B:
- The containerized staging stack runs **Nginx (HTTPS) + React static frontend + FastAPI API (2 replicas) + PostgreSQL 16 + Valkey 8 (Redis-compatible) + MinIO/S3 staging + maintenance/detection/export workers** with `MORPHIX_DEPLOYMENT_PROFILE=public` and `MORPHIX_PUBLIC_AI_ENABLED=false`.
- For private local research with GPU acceleration, the native Windows launcher (`start-morphix.ps1`) and native Windows `backend/.venv` worker remain the canonical DirectML execution path.

## 3. Recommended Conservative Resource Budget (15.65 GiB Host)

Cap WSL 2 in `%USERPROFILE%\.wslconfig` before starting the full staging stack so Windows + DirectML retain headroom:

```ini
[wsl2]
memory=4GB
processors=4
swap=2GB
```

Per-service Compose limits (already encoded in `deploy/docker-compose.yml`):
- `postgres`: 512 MiB RAM, 1.0 CPU
- `redis` / `valkey`: 128 MiB RAM, 0.5 CPU
- `minio` (private S3 staging): 384 MiB RAM, 0.5 CPU
- `api` (×2): 512 MiB RAM each, 1.0 CPU
- `worker` (maintenance/detection/export): 512 MiB RAM, 1.0 CPU
- `nginx`: 128 MiB RAM, 0.5 CPU
- **Total staging stack ceiling:** ~2.7 GiB RAM (well inside 4 GiB WSL 2 cap).

## 4. Exact Installation Steps (Run ONLY After Owner Approval)

### Option B — Docker Engine + Compose Plugin inside WSL 2 `Ubuntu-24.04`

```bash
# Inside `wsl -d Ubuntu-24.04` (requires sudo & owner approval):
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo usermod -aG docker "$USER"
sudo service docker start
docker compose version
```

### Post-Install Live Staging Verification Commands

Once approved and installed:
```bash
cd '/mnt/c/Users/ravik/Morphix AI/deploy'
cp .env.public.example .env.staging   # populate random passwords/secrets locally (never commit)
docker compose --env-file .env.staging up -d --build
docker compose --env-file .env.staging ps
```

Then run live integration verification against the running staging services:
1. PostgreSQL Schema 31 initialization + `python -m app.migrate_pg --target-dsn ...` parity import + live API workflow against PostgreSQL.
2. Live Redis/Valkey `RedisRateLimiter` multi-process sliding-window + restart + fail-closed tests.
3. Live S3-compatible bucket upload/download/ACL/encryption/deletion/quota tests.
4. Full private HTTPS reverse-proxy check at `https://127.0.0.1:8443` with `public_ai_enabled=false`.
