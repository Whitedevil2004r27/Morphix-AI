# Morphix AI — Development Roadmap

## Phase 1 — Frontend Foundation (Completed)
- Premium dark-only cinematic landing page, Three.js visualizations, AI Studio, video player, timeline, IndexedDB persistence.

## Phase 2.1 — Backend Foundation (Completed)
- FastAPI loopback API, SQLite schema, private local media storage, workspace key isolation, server-side consent validation, media & project CRUD.

## Phase 2.2 — Real Face Detection, Tracking & Portrait Validation (Completed)
- SHA-256-verified OpenCV YuNet + MediaPipe Face Landmarker (478 landmarks + 3D head pose).
- Streaming PyAV decoding, persistent multi-face tracking with Hungarian assignment, scene-cut guards, occlusion re-acquisition, uncertainty scoring, dynamic private thumbnails, synchronized Studio canvas overlays, timeline face tracks, and reference portrait validation.

## Phase 2.3 — Minimum Viable AI Video Face Replacement (Completed)
- SHA-256-verified GHOST 1.0 (256×256, weight rights unverified) + ArcFace converter (weight rights unverified) + ArcFace R50 encoder (non-commercial R&D) via `onnxruntime-directml`.
- Verified RTX 2050 GPU (`DmlExecutionProvider`) and automatic CPU fallback.
- Landmark-guided masking, LAB skin-tone/lighting blending, confidence-aware temporal smoothing, streaming H.264/AAC MP4 rendering with mandatory AI-generated content disclosure, asynchronous `/api/v1/jobs` API, and live Original vs. Generated comparison + download in Studio.

## Phase 2.4 and 2.5

Adaptive blending, selected-face protection, expression masks, temporal stabilization, presets, optional bounded recovery, foreground heuristics and synthetic benchmarks. See [results](backend/PHASE-2.5.md).

## Phase 2.6 — Local export

Verified private MP4 delivery, export history, retry, timing and audio with synthetic inputs. See [measurements](backend/PHASE-2.6.md).

## Phase 2.7 original priorities

Repeat 30 and 60 second trials at full frame rate with more aspect ratios. Profile DirectML stalls and CPU detection under controlled power and thermal conditions. Add bounded browser downloads and generation reattachment after refresh.

1. Obtain authorized conversational clips and annotate hands, transparent glasses, teeth, blinks, pose, motion and track ambiguity. Separate real and synthetic reporting.
2. Evaluate licensed semantic segmentation against those annotations. Validate long occlusions and same-position cuts before increasing coverage.
3. Measure motion-compensated flicker and use independent identity review. Profile the detector and GHOST on repeated cold and warm runs.
4. Keep alternative export formats pending. Require verified rights for every weight, stronger authorization and abuse controls, authentication and storage review before considering deployment.

## Phase 2.8 recommendations

1. Collect explicitly authorized adult conversational clips with documented consent scope. Compare artifacts, identity, timing and skipped segments against the synthetic baseline.
2. Exercise longer variable-rate portrait and landscape footage, seek offsets, detached tabs and disk pressure. Page long frame metadata and stream authenticated previews.
3. Benchmark under controlled power and thermal conditions. Measure GPU memory per process where trustworthy telemetry is available. Review model licenses and authorization risks before any change to local research scope.

## Phase 2.8 · Local Research Preview

Next, compare repeated cold and warm runs under controlled power and memory conditions. Validate a clean locked environment, especially the two OpenCV distributions, using current advisory data when authorized. Evaluate private authorized conversational adult footage only after consent review. Keep public and commercial distribution blocked pending verified weight rights, independent safeguards and deployment review.

## Phase 2.9 · Open-Source Licensing Prep, Clean Environment, Repositories & Pre-Public Readiness (Completed)

- Upstream AI model licensing audit + alternative model evaluation (`MODEL_LICENSES.md`) and fail-closed `public_release_eligibility()` gate (`manifest.json` v2.9).
- Live `pip-audit` (0 vulns) + live `npm audit` (0 vulns), CycloneDX 1.5 SBOM (`docs/SBOM.json`), `THIRD_PARTY_NOTICES.md`, and draft Apache-2.0 `LICENSE`/`NOTICE` awaiting owner approval.
- Clean single-OpenCV Python 3.11 environment (`opencv-contrib-python==5.1.0.95` only) verified against the full regression suite.
- SQLite Schema 30 (32 tables: `worker_leases`, `workspace_suspensions`, `abuse_report_actions`), repository layer (`backend/app/repositories/`), reference PostgreSQL DDL (`postgres_schema.sql`), optional fail-closed `RedisRateLimiter`, `StorageBackend` (`local`/`s3`), public health minimization, strict public sessions, expanded `app.admin` triage/metrics CLI, Studio abuse-reporting UI, and `deploy/` container configs.

## Phase 3.0 · Scalable Staging Infrastructure, Durable Leases & Public Beta Preparation (Completed)

- Dialect-aware `DatabaseAdapter` (`db_adapter.py`) + non-destructive SQLite Schema 30 → PostgreSQL dry-run/export/import parity CLI (`migrate_pg.py`).
- Durable `WorkerLeaseGuard` atomic claim, heartbeat renewal, pre-publication authorization checks (blocking stale leases, suspensions, session/consent revocations), stale-lease recovery (`worker_runtime.py`), and logical worker entrypoint (`app.worker`).
- Triple-lock model eligibility gate (`provenance_verified` + `MORPHIX_PUBLIC_RELEASE_AUTHORIZATION` + SHA-256) and long-term model clearance strategy (`docs/MODEL_STRATEGY.md`).
- Hardened `deploy/docker-compose.yml`, Studio queue/quota UI, live private HTTPS loopback staging (`https://127.0.0.1:8443`), live 2-process multi-instance session/load benchmarks, storage throughput benchmarks, and free public operating cost estimates (`docs/OPERATING_COSTS.md`).

## Phase 3.1 · Dialect Extraction, Fenced Distributed Workers, Digest-Bound Gates & Release Validation (Completed)

- Complete SQLite-to-ANSI/PostgreSQL dialect extraction (`backend/app/repositories/dialect.py`) with automated regression guard across all services and repositories.
- SQLite Schema 31 (`031_fencing_and_publication.sql`, 34 tables: `worker_lease_fences`, `published_outputs`) matched in `postgres_schema.sql` and `migrate_pg.py`, with automatic pre-migration backups.
- Real distributed job execution in `backend/app/worker.py` (`detection`, `generation`, `export`, `maintenance`, `all`) with monotonic fence tokens and recoverable staged atomic publication (`WorkerLeaseGuard.publish_staged_output`).
- Digest-bound owner release authorization (`verify_release_authorization()`), provider-compatible `S3StorageBackend` (`s3_acl` optional), local-only `OperationalMetrics`, and public-profile-safe Studio Diagnostics UI.
- Complete Phase 3.1 infrastructure installation plan (`docs/INFRASTRUCTURE_INSTALLATION.md`), database parity report, distributed worker verification, external security test scope, and free public-beta operations & funding plan.

## Phase 3.2 · Approved Live Infrastructure Integration, Crash Recovery & License Adoption (Live Staging Completed; External Gates Deferred)

- Adopted root `LICENSE` (Apache-2.0) and `NOTICE` (`Copyright 2026 Morphix AI Contributors`) with owner approval.
- Installed headless Docker Engine `29.10.2` + Docker Compose `v5.8.1` inside WSL 2 `Ubuntu-24.04` with `4 GiB` `.wslconfig` cap.
- Completed true PostgreSQL 16 runtime integration (`database.py`, `db_adapter.py`, `"end"` & boolean dialect fixes), crash-consistent `reconcile_staged_publications()`, signed/expirable/revocable `verify_release_authorization()`, strict-session first-visit browser bootstrap (`src/api/client.js`), and real external-worker `detection` + `generation` + `export` execution (`test_phase32.py`).
- Verified live 7-container private staging stack (PostgreSQL 16 TLS + `morphix_app`, Valkey 8, VersityGW Apache-2.0 S3, 2 FastAPI replicas, maintenance worker, non-root Nginx TLS on `127.0.0.1:8443`), live SQLite→PostgreSQL migration, live `pg_dump`/`pg_restore` (`RTO 11.51 s`), `207.51 req/s` HTTPS load, all 4 failover drills, hybrid Windows-to-WSL networking, and Edge + Chrome desktop & mobile checks.

## Phase 3.3 · AI Model Independence, GPU Optimization, Hybrid DirectML Worker, Mandatory Ed25519 Release Auth & Media-Inclusive Recovery (Completed — Zero-Spend Mode)

- Completed primary-source 5-model provenance register, unsent owner-review inquiry drafts (`docs/MODEL_LICENSING_INQUIRIES.md`), and cleared alternative model research (`docs/MODEL_ALTERNATIVES_REPORT.md`).
- Added modular engine protocols & zero-dependency RFC 8032 Ed25519 (`backend/app/engine/interfaces.py`), independent zero-restricted-weight quality evaluator (`backend/app/engine/quality_metrics.py`), `ModelRegistry` with compatibility & explicit eligibility states (`manifest.json` v3.3), and mandatory signed/version-bound/gate-bound public release authorization (`verify_release_authorization(..., require_signature=True, require_gates=True)`).
- Pipelined RTX 2050 DirectML GPU rendering (`renderer.py`, `blender.py`, `swapper.py`) achieving `+48.6%` to `+71.9%` speedups (`11.48–12.47 FPS` 480p, `10.41 FPS` 720p 6s, `7.55 FPS` 720p 60s sustained, `7.97 FPS` 1080p 6s) with identical VRAM (`1,956–1,968 MiB`) and zero quality regression.
- Implemented encrypted media-inclusive backup & isolated recovery with post-restore revocation enforcement (`backend/media_backup.py`, `2.24 s` RTO), `@sha256`-pinned staging containers, PostgreSQL `sslmode=verify-full` + narrowed `172.28.0.0/24` proxy CIDR, 362-component `docs/STAGING_SBOM.json`, safe Windows staging launchers (`check-staging.ps1`, `start-staging.ps1`, `stop-staging.ps1`), 15-step hybrid Windows RTX 2050 DirectML GPU worker verification (`13.45 FPS`), 14/14 live staging security controls, and 178/178 pytest + multi-browser + 27-step live Edge E2E.

## Phase 3.4 · Release-Gate Governance, Audited PyCA Cryptography, Distributed PG+S3 Recovery, Trivy CVE Scans & Sustained GPU Diagnostics (Completed — Zero-Spend Mode)

- Built authoritative 14-gate JSON registry (`docs/RELEASE_GATE_REGISTRY.json`) & programmatic validator (`backend/app/release_gates.py`) enforcing mutually exclusive statuses (`PASSED=7, PARTIAL=2, BLOCKED=5, NOT VERIFIED=0`).
- Migrated Ed25519 release verification (with multi-key rotation & revocation) and `MXBK02` backup encryption (`AES-256-GCM` + `scrypt` + AAD header + DoS bounds + `MXBK01 -> MXBK02` migration) to audited PyCA `cryptography==51.0.1`.
- Hardened staging with Valkey `--requirepass`, static Nginx edge IP `172.28.0.10`, narrowed `MORPHIX_TRUSTED_PROXIES`, and zero backend host ports; executed live `aquasec/trivy 0.77.0` scans across all 5 staging images (`docs/CONTAINER_VULNERABILITY_REPORT.md`) and updated SBOMs (`144` / `363` components).
- Implemented and live-verified distributed PostgreSQL 16 + VersityGW S3 recovery (`backend/distributed_backup.py`, `0.991 s` backup, `0.469 s` RTO, post-restore revocation tombstones & orphan pruning).
- Extended `quality_metrics.py` with Apache-2.0 MediaPipe landmark/lip-sync/blink/expression metrics, evaluated isolated Approach C experimental geometric compositing (`experimental_geometric.py`, NOT adopted), diagnosed sustained RTX 2050 DirectML GPU performance across 8,460 frames (`11.03–12.75 FPS`, `0.0%` thermal/power throttling, `1,956 -> 49 MiB` VRAM release), and added reproducible local CI (`verify-release.ps1`, `184/184` pytest).

## Phase 3.5 · Approved Container Remediation, Non-Circular Lifecycle, Studio Estimator & Zero-Spend Pre-Beta Packages (Completed — ₹0 / $0 Spend)

- Remediated all 5 staging container images under Owner Approval A: `0` CRITICAL CVEs (`5 -> 0`), `frontend`/`postgres 16 (su-exec)`/`valkey 8` at literal `0` CVEs, multi-stage headless-OpenCV backend (`-470 MB`, `0` Python CVEs, `0` fixable HIGHs), `read_only: true`, 420-component `docs/STAGING_SBOM.json`, live 7-container distributed backup/browser regression (keeping G10 honestly `PARTIAL` pending upstream VersityGW Go `1.27.5` & owner review of unfixed Debian 13 OS advisories).
- Implemented 6-state non-circular release lifecycle & canonical `G01`–`G13` `evidence_snapshot_sha256` (`release_gates.py`, `models.py`), hardware-calibrated Studio processing time estimator (`estimator.py`, `GET /api/v1/system/estimate`, `Studio.jsx`), extended 480p24 for 5 min (7,200 frames) and 1080p60 for 15 s (900 frames) benchmarks (`0.0 s` export PTS error, `34.2 ms` cancel latency, `1,954 -> 49 MiB` VRAM unload), synthetic occlusion validation (`-21.5%` flicker Δ), multi-mode `verify-release.ps1 -Mode Release -RunTrivy`, and complete unsent preparation packages for Approaches A & B, NLnet grants, and OSTIF security audit sponsorship.

## Next Milestone (Pre-Public Launch — Owner-Authorized External Submissions & Upstream Updates)

1. Monitor upstream VersityGW Go `1.27.5+` release & Debian 13 security updates (or owner review of unfixed unreachable Debian OS advisories) to clear **Gate 10 (`PARTIAL → PASSED`)**.
2. Execute owner-approved external submissions tracked in `docs/EXTERNAL_SUBMISSION_TRACKER.md`: send Approach A inquiries (`docs/MODEL_LICENSING_INQUIRIES.md`), rewrite & submit NLnet `Restack`/`CodeSupply` grant (`docs/GRANT_APPLICATION_DRAFTS.md`), and submit the 14-item OSTIF audit sponsorship workflow (`docs/SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md`).
3. Execute 14-scenario real-world perceptual review (`G07`) once consented adult footage becomes available later.
4. Staff 24h moderation (`G12`), secure zero-paywall beta hosting (`G13`), verify `READY_FOR_OWNER_AUTHORIZATION`, and issue offline Ed25519 launch authorization (`G14`) bound to the canonical `evidence_snapshot_sha256`.
