# Morphix AI — Public Beta Operations, Moderation & Free-Service Model (Phase 3.5)

> **Non-Negotiable Platform Policy:** Morphix AI is and remains **100% free, login-free, registration-free, subscription-free, and paywall-free**. All users receive identical features and fair-use quotas; there are no paid tiers, credits, or paid processing priority. **Free software does not mean zero infrastructure cost** — public GPU hosting, storage, bandwidth, and human safety moderation must be funded sustainably (e.g., open-source grants, institutional sponsorships, or donated compute) before public launch.
> **Honest Staffing Status (Gate 12 `PARTIAL`):** Zero moderation personnel are fabricated or claimed active. Technical controls (`POST /api/v1/reports`, `python -m app.admin`, revocable grants, emergency kill-switch) and tabletop procedures are ready, while real human on-call staffing remains unstaffed (`G12 PARTIAL`) prior to any public beta.

## 1. Three Operating Scenarios & Monthly Cost Estimates

All figures below are **estimates** (distinguished from locally measured laptop metrics) based on current cloud market rates for private PostgreSQL, managed Redis, private S3-compatible object storage, egress, monitoring, and GPU workers.

| Metric | Scenario 1: Private Development (Current) | Scenario 2: Small Controlled Free Beta | Scenario 3: Growing Free Public Service |
|---|---|---|---|
| **Target Audience** | Single developer / local self-hosters | Invite/bounded free beta (~50–150 daily users) | Open free public service (~1,000–2,500 daily users) |
| **GPU Capacity** | Local RTX 2050 (4 GiB VRAM, DirectML) | 1× L4 / T4 GPU node (16–24 GiB VRAM, ~15–25 FPS full pipeline est.) | 4–6× L4 / A10G GPU workers (autoscaled queue) |
| **Max Clip / Fair-Use Limit** | Local configurable (up to 300 s tested at 480p24) | 15–30 s max clip · 1080p max · 2 active jobs/workspace · 24h retention | 15–30 s max clip · 1080p max · 2 active jobs/workspace · 12–24h retention |
| **Estimated Daily Clip Capacity** | Local single-user | ~800–1,400 clips/day | ~5,000–9,000 clips/day |
| **Compute (API + Workers + GPU)** | \$0 (owned laptop) | ~\$380–\$550 / mo (1× GPU VM + 2× API/worker VMs) | ~\$2,200–\$3,800 / mo (GPU pool + API cluster) |
| **Private PostgreSQL + Backups** | \$0 (SQLite) | ~\$45–\$80 / mo (managed Postgres + encrypted PITR) | ~\$220–\$400 / mo (HA primary + replica + backups) |
| **Private Redis / Valkey** | \$0 (in-memory) | ~\$20–\$35 / mo | ~\$80–\$150 / mo |
| **Private Object Storage + Egress** | \$0 (local disk) | ~\$25–\$60 / mo (R2/B2 zero-egress preferred; 24h TTL) | ~\$150–\$450 / mo (aggressive 12–24h TTL + R2/CDN) |
| **Monitoring, Logs & TLS** | \$0 | ~\$25–\$50 / mo | ~\$120–\$250 / mo |
| **Abuse Moderation & Ops Tooling** | Developer only | Part-time human on-call rotation (funded/volunteer) | Dedicated safety/moderation coverage (24h SLA) |
| **One-Time Pre-Launch Costs** | \$0 | External pentest (~\$8k–\$20k est.) + legal/model clearance (TBD) | Ongoing annual security review + legal counsel |
| **Estimated Recurring Monthly Total** | **\$0 / mo** | **~\$495–\$775 / mo** (excl. human staffing) | **~\$2,770–\$5,050 / mo** (excl. human staffing) |

### Sustainable Free-Service Funding Approaches (Zero User Paywalls)
1. **Open-Source / Public-Interest AI Grants** (e.g., Mozilla, NLnet, Sovereign Tech Fund, academic media-forensics grants).
2. **Donated Cloud/GPU Compute Credits** (academic or open-source infrastructure sponsorships with strict zero-user-data-access terms).
3. **Voluntary Institutional or Community Sponsorships** (GitHub Sponsors / Open Collective — never tied to priority queues, higher resolution, or feature gates).

## 2. Abuse Triage, Moderation & Takedown Workflow

Anonymous self-attestation (`X-Consent: true` + consent checkbox) is a **legal/audit declaration, not independent verification of third-party permission**. Before any public beta opens, the following operational workflow and staffing baseline MUST be active:

### Severity Classification & Response SLAs

| Severity | Categories | Target First Response | Immediate Operator CLI Action (`python -m app.admin`) |
|---|---|---|---|
| **P0 (Critical)** | Nonconsensual intimate content (NCII), CSAM/minor indicators, active illegal harm | **< 1 hour** (24/7 escalation) | `suspend-workspace <owner_hash> --reason ...` blocks workspace access. Separately stop processing, revoke grants and verify erasure under the incident runbook. |
| **P1 (High)** | Fraud, deceptive impersonation, targeted harassment, election/financial scams | **< 4 hours** | `triage-report <id> --status reviewed` and separately suspend the verified offending workspace when warranted |
| **P2 (Standard)** | Policy ambiguity, spam/abuse of fair-use limits, technical misuse | **< 24 hours** | `triage-report <id> --status reviewed`, check quotas, escalate as needed and use `--status closed` only after resolution |

Follow the [incident runbook](INCIDENT_RESPONSE.md) to verify the subject independently before acting. Report status changes alone have no enforcement effect.

### Privacy-Preserving Incident Handling
- Abuse reports (`abuse_reports` + `abuse_report_actions`) store only hashed workspace identifiers, category, bounded summary, and operator action history — **never** raw workspace tokens, reference images, or identity embeddings.
- Takedowns revoke `generation_grants` and `export_grants`, suspend the workspace in `workspace_suspensions`, delete private media objects from storage, and exclude deleted workspaces from future backup retention windows (`docs/BACKUP_RECOVERY.md`).

### Minimum Pre-Beta Staffing, Escalation & Appeals Gate (Phase 3.5)
- **Responsible & Backup Operators (Required Before Launch — Currently Unassigned):** Minimum 2 named human operators (primary + backup) covering staggered 12h shifts for P0 (<1h) and P1 (<4h) triage, plus a published legal/takedown inbox (`abuse@<domain>`).
- **Escalation & Appeals:** P0 NCII / minor-exploitation indicators trigger immediate workspace suspension, permanent media purge, and preservation of minimal hashed audit logs only where legally required; non-P0 erroneous suspensions may be appealed via the published moderation inbox with hashed report ID, reviewed by a second operator within 48 hours (`python -m app.admin unsuspend-workspace <owner_hash>`).
- **Synthetic Incident-Response Exercise (Verified Phase 3.4 & 3.5):** Automated E2E and unit tests (`verify_e2e_phase30.py`, `test_phase34.py`, `drill_distributed_backup_p34.py`) exercised end-to-end abuse submission → operator workspace suspension (`403`) → consent revocation blocking active downloads (`404`) → distributed backup tombstone blocking revoked media from S3 restore → operator suspension lift.
- **Public beta remains BLOCKED** until human staffing (`G12`), model clearance (`G02`), consented adult quality (`G07`), external pentest (`G11`), zero-paywall hosting (`G13`), and owner Ed25519 launch authorization (`G14`) are all cleared in `docs/RELEASE_CHECKLIST.md`.
