# Morphix AI — Container Supply-Chain & Hardened Staging Security Report (Phase 3.3)

**Audit Date:** 2026-12-21
**Staging Stack:** 7 hardened containers (`frontend`, `backend-1`, `backend-2`, `maintenance`, `postgres`, `valkey`, `s3`) running on Docker Engine `29.10.2` / Docker Compose `v5.8.1` inside WSL 2 `Ubuntu-24.04` (`4 GiB` `.wslconfig` cap).
**Live Total Container Memory Footprint:** **`409.5 MiB`** across all 7 healthy containers!

---

## 1. Immutable `@sha256` Container Image Digest Pinning

All mutable tags (`latest`, `3.11-slim`, `16-alpine`, etc.) have been pinned to verified immutable OCI manifest digests in [deploy/docker-compose.yml](../deploy/docker-compose.yml), [deploy/Dockerfile.backend](../deploy/Dockerfile.backend), and [deploy/Dockerfile.frontend](../deploy/Dockerfile.frontend):

| Service / Stage | Image Reference | Pinned Immutable SHA-256 Digest | License |
|---|---|---|---|
| Backend Base | `python:3.11-slim` | `sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf` | PSF-2.0 / Debian |
| Frontend Build Stage | `node:24-alpine` | `sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f` | MIT / Alpine |
| Frontend HTTPS Proxy | `nginxinc/nginx-unprivileged:1.27-alpine` | `sha256:65e3e85dbaed8ba248841d9d58a899b6197106c23cb0ff1a132b7bfe0547e4c0` | BSD-2-Clause |
| Database | `postgres:16-alpine` (PostgreSQL `16.16`) | `sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93` | PostgreSQL License |
| Distributed Rate Limiter | `valkey/valkey:8-alpine` (Valkey `8.1.13`) | `sha256:bed06242130285d540e3ab29a3a4128b72a05aeef0753d89320d5c1bd9a3998f` | BSD-3-Clause |
| Private Object Storage | `versity/versitygw` (`v1.12.0`) | `sha256:6c597c8e9f7aa4ea25ebc1c414349949d1b385a08eac84705e1ec2a876bb8158` | Apache-2.0 |

---

## 2. Phase 3.3 Network & Transport Hardening Upgrades

1. **PostgreSQL TLS Upgraded to `sslmode=verify-full`:**
   - Generated a dedicated private staging root CA (`ca.crt` + `ca.key`, RSA-4096) and CA-signed PostgreSQL server certificate (`server.crt`, SAN=`DNS:postgres,DNS:localhost,IP:127.0.0.1`) stored strictly outside the Git checkout under `/root/morphix-staging/pg-certs/`.
   - Mounted **only the public `ca.crt`** read-only (`/etc/morphix/certs/ca.crt:ro`) into `backend-1`, `backend-2`, and `maintenance`.
   - Updated `MORPHIX_DATABASE_URL` from `sslmode=require` to `sslmode=verify-full&sslrootcert=/etc/morphix/certs/ca.crt`.
   - Verified live on PostgreSQL 16: `pg_stat_ssl` confirmed `ssl=True`, `TLSv1.3`, cipher `TLS_AES_256_GCM_SHA384`, and `morphix_app` DDL denied (`InsufficientPrivilege`).
2. **Narrowed Reverse-Proxy Trusted CIDR (`172.28.0.0/24`):**
   - Configured explicit Docker IPAM subnet `172.28.0.0/24` on the `edge` bridge network in `deploy/docker-compose.yml`.
   - Narrowed `MORPHIX_TRUSTED_PROXIES` from `["127.0.0.1","172.16.0.0/12"]` to `["127.0.0.1","172.28.0.0/24"]`, preventing spoofed `X-Forwarded-For` headers from unrelated Docker bridge networks (unit-tested in `test_phase33.py`).
3. **Runtime Hardening & Zero Restricted Weights:**
   - Non-root execution (`morphix` UID `10001`, Nginx unprivileged UID `101`, Valkey UID `999:999`), `no-new-privileges:true`, `cap_drop: [ALL]` on app/proxy/valkey containers, strict CPU/memory caps, zero restricted AI model weights packaged in any image (`backend/models/manifest.json` only).

---

## 3. Comprehensive Staging SBOM (`docs/STAGING_SBOM.json`)

Generated CycloneDX 1.5 [docs/STAGING_SBOM.json](STAGING_SBOM.json) directly from the live built containers + application manifests (**362 total components**):
- **143** application libraries (local Python 53 + frontend npm 90)
- **17** staging container Python drivers (`psycopg`, `psycopg-pool`, `redis`, `boto3`, `onnxruntime`, etc.)
- **128** Debian slim OS packages inspected live from `morphix-staging-backend-1-1` (`dpkg-query -W`)
- **68** Alpine OS packages inspected live from `morphix-staging-frontend-1` (`apk info -v`)
- **6** `@sha256`-pinned OCI container images

---

## 4. Container Vulnerability Scanner Availability (Honest Disclosure)

- **Host Scanner Check (`which trivy grype syft docker-scout`):** **NONE installed** on the development host or WSL 2 `Ubuntu-24.04` (per Zero-Spend / no unapproved system installs).
- **Application Dependency Audits Completed Live (2026-12-21):** `pip-audit` (`requirements.txt` & `requirements-staging.txt`) and `npm audit` / `npm audit --omit=dev` (90 npm packages) completed live; container OS-layer CVE scanning (`trivy image` / `grype`) remains an explicit pre-public-launch CI requirement recorded in [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md).
- **Safe Windows Staging Launchers Added:** [check-staging.ps1](../check-staging.ps1), [start-staging.ps1](../start-staging.ps1), and [stop-staging.ps1](../stop-staging.ps1) validate prerequisites, preserve persistent volumes, and manage only `morphix-staging` containers.
