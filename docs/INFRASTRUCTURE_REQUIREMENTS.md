# Morphix AI — Infrastructure Operating Requirements

## 1. Local Research / Single-User Windows Host (Verified)

- **OS:** Windows 11 64-bit (verified on Build 26300)
- **CPU / RAM:** Intel Core i5-12450H (8C/12T) or equivalent, 16 GiB RAM
- **GPU:** NVIDIA GeForce RTX 2050 4 GiB VRAM via DirectML (`onnxruntime-directml==1.24.4`, ~2.0 GiB peak device-wide VRAM) — or CPU fallback
- **Disk:** 10+ GiB free SSD outside repository checkout (`backend/models` uses 714 MB; budget ≥2× max upload size + outputs + backups)
- **Concurrency:** Strictly **1 concurrent GPU job** (shared FIFO executor)

## 2. Self-Hosted Linux CPU/CUDA Node (Reference — Not Live-Benchmarked)

- **Important:** DirectML is Windows-only and unavailable in Linux containers.
- Linux CPU hosts replace `onnxruntime-directml` with `onnxruntime`; NVIDIA Linux GPU hosts use `onnxruntime-gpu` + NVIDIA Container Toolkit (must pass real inference verification before claiming GPU support).
- Private storage volume mounted at `/var/lib/morphix/storage`, non-root UID (`10001`), single Uvicorn worker (`--workers 1`) when running inline SQLite.

## 3. Future Scalable Public Deployment (Target Architecture)

| Tier | Minimum Spec | Networking & Security |
|---|---|---|
| Edge / Reverse Proxy (Nginx/Caddy/LB) | 2 vCPU, 2 GiB RAM | Public HTTPS (TLS 1.3), HSTS, WAF, 512 MiB upload body cap, `X-Forwarded-For` from trusted proxy IP only |
| Stateless API Replicas (FastAPI) | 2× (4 vCPU, 4 GiB RAM) | Private behind proxy; `MORPHIX_DEPLOYMENT_PROFILE=public`, `MORPHIX_STRICT_SESSIONS=true`, `MORPHIX_RATE_LIMIT_BACKEND=redis` |
| PostgreSQL 16 + PgBouncer | 4 vCPU, 8 GiB RAM, SSD | Private VPC subnet only, `sslmode=verify-full`, least-privilege `morphix_app` role, encrypted PITR backups |
| Redis 7 (Rate Limiting / Queue) | 2 vCPU, 1 GiB RAM | Private internal network only, auth enabled, fail-closed API policy |
| Private Object Storage (S3 / R2 / MinIO) | Lifecycle TTL = 24–72 h | All public access blocked, SSE-AES256/KMS encryption, server-authorized downloads only |
| Isolated GPU Worker Pool | N × NVIDIA L4 / T4 / A10G (16–24 GiB VRAM) | **No inbound internet access**, 1 job per GPU, read-only cleared model volume, ephemeral encrypted scratch wiped per job |
