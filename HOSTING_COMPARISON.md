# Morphix AI — Free Hosting Provider Comparison (₹0 Budget)

**Verification Date:** `2026-12-25` (cross-referenced with [docs/FREE_HOSTING_RESEARCH.md](docs/FREE_HOSTING_RESEARCH.md) and live vendor docs)  
**Hard Constraint:** Strict **₹0 / \$0 spend**. Providers that **require a payment card** are flagged explicitly even if their free tier is \$0.

---

## 1. Frontend Hosting (Static React 19 + Vite 8 SPA)

| Provider | Cost | Card Required? | Key Free-Tier Limits (Verified 2026) | Private Staging Gate | Verdict |
| --- | --- | :---: | --- | --- | --- |
| **Cloudflare Pages** | ₹0 | **No** | Unlimited bandwidth & static requests, 500 builds/mo (1 concurrent), 20 min build timeout, max 25 MiB/file; Workers Functions 100K req/day | **Cloudflare Access** (free up to 50 users) | **RECOMMENDED** |
| **Vercel Hobby** | ₹0 | **No** | 100 GB Fast Data Transfer, 1M CDN req, 1M fn invocations, 100 deploys/day, 1 h logs; **non-commercial/personal only** | Password/Deployment Protection limited on Hobby | Good backup option |
| **GitHub Pages** | ₹0 | **No** | Public repo required on Free plan; 1 GB site, 100 GB soft bandwidth/mo | Public by default (no private auth gate) | Not ideal for private staging |
| **Self-Hosted Nginx (`deploy/Dockerfile.frontend`)** | ₹0 | No | Local/Docker only; `0` CVEs, `512M` streaming upload proxy | Isolated loopback / VPN | **DEFAULT FOR LOCAL/DOCKER** |

---

## 2. Backend Hosting (FastAPI Control Plane — AI Disabled)

| Provider | Cost | Card Required? | Key Free-Tier Limits (Verified 2026) | Fit for Morphix Backend | Verdict |
| --- | --- | :---: | --- | --- | --- |
| **Render Free Web Service** | ₹0 | **No** | **512 MB RAM**, 750 shared hrs/mo, spins down after 15 min idle (~30–60 s cold start), **5 GB outbound/mo** (suspends rather than charges if exceeded without card) | Fits **control-plane-only** image (`< 250 MB` RAM) once `cv2`/`onnxruntime` are split out. Cannot run full 1.32 GB CV image. | **RECOMMENDED (with slim image)** |
| **Oracle Cloud Always Free (ARM)** | ₹0 | **Yes (card required for ID verification)** | Up to 4 OCPUs / 24 GB RAM ARM Ampere + 200 GB block storage (temporary ~\$1/₹100 auth hold, strict fraud filter) | Technically strongest free compute (runs full Docker Compose stack 24/7 with zero cold starts) | **DEFERRED** (violates strict no-card rule) |
| **Hugging Face Spaces Free CPU** | ₹0 | **No** | 2 vCPU / 16 GB RAM CPU-only | Public Space policies & Gradio orientation; unsuitable for private API + cannot legally host restricted InsightFace/GHOST weights | Not recommended |
| **Google Colab / Kaggle** | ₹0 | **No** | Ephemeral 12 h notebooks | **Prohibits permanent web service hosting in ToS**; no static networking or private storage | **DISQUALIFIED** |

---

## 3. Managed PostgreSQL 16 Database

| Provider | Cost | Card Required? | Key Free-Tier Limits (Verified 2026) | Expiration / Caveats | Verdict |
| --- | --- | :---: | --- | --- | --- |
| **Neon PostgreSQL Free** | ₹0 | **No** | **1 GB storage/project**, **100 CU-hours/mo** (autoscales to 2 CU), scales to zero after 5 min idle, 5 GB egress, 6 h restore window, up to 100 projects | **Does NOT expire after 30 days**; supports TLS `sslmode=verify-full` | **RECOMMENDED** |
| **Supabase Free** | ₹0 | **No** | 500 MB DB, shared CPU (~500 MB RAM), 5 GB egress, 2 active projects | Auto-pauses after 7 days low activity; free direct PG is IPv6-only (IPv4 must use Supavisor Session Mode `5432`); must disable PostgREST `anon` access | Solid alternative |
| **Render Free Postgres** | ₹0 | **No** | 1 GB storage | **Hard-expires after 30 days** (data deleted if not upgraded) | **NOT RECOMMENDED** |

---

## 4. Redis / Valkey (Distributed Rate Limiting)

| Provider | Cost | Card Required? | Key Free-Tier Limits (Verified 2026) | Persistence / TLS | Verdict |
| --- | --- | :---: | --- | --- | --- |
| **Upstash Redis Free** | ₹0 | **No** | **250 MB data**, **500K commands/mo**, 10K cmd/s max, 10 GB bandwidth/mo, 1 free DB | Persistent, TLS `rediss://`, supports Lua `EVAL` (`RedisRateLimiter`) | **RECOMMENDED** |
| **Render Free Key Value** | ₹0 | **No** | In-memory only | Data wiped on restart; no persistence | Backup only |
| **Self-Hosted Valkey 8 (`deploy/Dockerfile.valkey`)** | ₹0 | No | Local/Docker only; `0` CVEs, `--requirepass` | Internal Docker bridge only | **DEFAULT FOR LOCAL/DOCKER** |

---

## 5. Private Object Storage (S3-Compatible)

| Provider | Cost | Card Required? | Free-Tier Limits | Verdict |
| --- | --- | :---: | --- | --- |
| **Cloudflare R2** | ₹0 base | **Yes (card required on file)** | 10 GB storage, 1M Class A ops, 10M Class B ops, **\$0 egress** | **Best future option** once card/grant approved; blocked under strict no-card ₹0 policy |
| **Self-Hosted VersityGW (`deploy/Dockerfile.s3`)** | ₹0 | No | Limited by local disk; Apache-2.0, `0` CVEs | **DEFAULT FOR LOCAL/DOCKER** |

---

## 6. Recommended ₹0 No-Card Private Staging Stack

| Layer | Choice | Monthly Cost | Card Required? |
| --- | --- | :---: | :---: |
| **Frontend** | Cloudflare Pages (+ Cloudflare Access private gate) | **₹0** | **No** |
| **Backend (Control Plane)** | Render Free Web Service *(requires slim image split)* | **₹0** | **No** |
| **PostgreSQL 16** | Neon Free PostgreSQL (1 GB, TLS) | **₹0** | **No** |
| **Redis (Rate Limiter)** | Upstash Redis Free (250 MB, 500K cmds/mo, TLS) | **₹0** | **No** |
| **CI/CD** | GitHub Actions | **₹0** | **No** |
| **AI GPU Inference** | Local Windows RTX 2050 (`start-morphix.ps1`) | **₹0** | **No** |
| **Total** | | **₹0 / month** | **None** |
