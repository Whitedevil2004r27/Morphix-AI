# Morphix AI — Free Public Service Capacity & Operating Cost Model (Phase 3.5)

> **Non-Negotiable Philosophy:** Morphix AI will remain **100% free and login-free** with zero subscriptions, paywalls, or paid priority queues. Free-to-use software still has real cloud hosting costs — all figures below are **order-of-magnitude estimates** (`₹0 / $0` spent; zero cloud accounts, domains, or hosting provisioned; `G13 BLOCKED`). See also [`PUBLIC_BETA_CAPACITY.md`](PUBLIC_BETA_CAPACITY.md) for throughput math calibrated directly from Phase 3.4/3.5 RTX 2050 DirectML measurements (`11.03–12.75 FPS`).

## 1. Fair-Use Limits for a Free Public Service

To keep a free public beta sustainable without paid tiers, every anonymous visitor shares equal fair-use limits:
- Max clip duration: **15–30 seconds** (initial public beta; hard cap 60 s)
- Max resolution: **720p** source processing (exports up to 1080p)
- Max active jobs per anonymous workspace: **1**
- Upload & output retention: **24 hours** (automatic janitor purge + S3 lifecycle TTL)
- Rate limits: `120 req/min` per IP, `10 uploads/min`, `6 jobs/min`, `10 sessions/min` per IP

## 2. Estimated GPU Throughput & Daily Clip Capacity

Measured on RTX 2050 4 GiB laptop (`720×720 × 15 s` = `88.5 s` gen + `35.3 s` analysis ≈ `125 s` combined).
On a dedicated cloud inference GPU (e.g., **NVIDIA L4 24 GiB** or **T4 16 GiB**, ~3–4× faster sustained throughput with no laptop thermal throttling, estimated):
- Estimated combined time per 15-second 720p clip: **~35–50 seconds** (1 job per GPU)
- **Sustained capacity per 1× L4 GPU (at 70% utilization):** ~1,200–1,700 clips/day (~36,000–50,000 clips/month)

## 3. Estimated Monthly Infrastructure Costs (Order-of-Magnitude USD Estimates)

| Tier | Small Free Public Beta (1× GPU) | Growing Free Public Service (4× GPUs) | Notes |
|---|---:|---:|---|
| **GPU Worker Pool** (1× vs 4× NVIDIA L4 / A10G spot/reserved) | \$280 – \$550 / mo | \$1,100 – \$2,200 / mo | Largest cost driver; spot/preemptible + durable lease recovery reduces cost ~50% |
| **Web / API Tier** (2× 2 vCPU / 4 GiB stateless FastAPI + Edge Proxy) | \$40 – \$80 / mo | \$100 – \$180 / mo | Static frontend via Cloudflare/CDN near \$0 |
| **Private PostgreSQL 16 + Automated Backups** | \$30 – \$75 / mo | \$120 – \$250 / mo | Managed private DB with PITR |
| **Private Redis / Valkey** (256 MiB–1 GiB internal) | \$15 – \$30 / mo | \$30 – \$60 / mo | Atomic sliding-window rate limits + queue |
| **Private Object Storage + Egress** (24 h TTL, R2/B2 zero-egress or S3) | \$15 – \$60 / mo | \$60 – \$250 / mo | Zero-egress S3-compatible store (e.g., Cloudflare R2) avoids MP4 bandwidth spikes |
| **Monitoring, Logs & Alerts** | \$0 – \$30 / mo | \$30 – \$100 / mo | Prometheus/Grafana self-hosted or free tier |
| **Estimated Infrastructure Subtotal** | **~\$380 – \$825 / mo** | **~\$1,440 – \$3,040 / mo** | Excludes legal/model licensing & human moderation staffing |

## 4. Non-Infrastructure Operational Costs to Budget Separately

- **Model licensing or training** (see [docs/MODEL_STRATEGY.md](MODEL_STRATEGY.md)).
- **Independent penetration testing** prior to public launch.
- **Abuse & takedown moderation staffing** for `POST /api/v1/reports` (P0/P1 SLA).
- **Funding options compatible with free open-source:** community sponsorships, grants, research institution hosting, or bring-your-own-hardware self-hosting (never paywalls or selling user data).
