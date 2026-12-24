# Morphix AI — Expanded Reproducible Local CI Pipeline (Phase 3.8)

**Script:** [`verify-release.ps1`](../verify-release.ps1)  
**Machine Report Output (Outside Checkout):** `%TEMP%\morphix-ci\verify-release-report.json`  
**Policy:** A passing local CI result (`ci_status: PASS`) covers only executed checks in the selected mode. Local mode includes neither staging nor live audits. Check the report’s `release_gate_status` separately against the registry. A passing run conveys no public authorization.

---

## 1. Separated Verification Modes

| Command | Mode | Steps Executed |
|---|---|---|
| `.\verify-release.ps1 -Mode Local` | **Local Application** | `system_preflight`, `ruff_lint`, `pip_check`, `backend_pytest`, `vite_production_build`, `sbom_artifacts_valid` |
| `.\verify-release.ps1 -Mode Staging` | **Private Staging** | All Local checks + `staging_preflight` (`check-staging.ps1`) |
| `.\verify-release.ps1 -Mode Security [-RunTrivy]` | **Security & Supply Chain** | All Local checks + live `pip_audit_live`, `npm_audit_prod`, `supply_chain_and_secret_scan` (`@sha256` Dockerfile pinning + secret scan + model SHA-256), and optional live digest-pinned `trivy_container_scan_live` |
| `.\verify-release.ps1 -Mode Release [-RunTrivy]` | **Full Release Eligibility** | All Local + Staging + Security + `release_gate_lifecycle` (validates 14-gate invariants, non-circular `lifecycle_state`, and canonical `G01`–`G13` `evidence_snapshot_sha256`) |

---

Use a unique `-ReportPath` outside the checkout for each run. Preflight needs ports 8000 and 5174 free. Reuse a healthy launcher and run independent offline checks directly if those ports are occupied.

## 2. Explicit Reporting of Skipped / Separate Heavy Checks

To avoid confusing artifact-presence checks with live execution, `verify-release.ps1` explicitly logs `status: "SKIPPED"` with reason strings whenever optional heavy suites (`trivy_container_scan_live` without `-RunTrivy`, `browser_e2e`, `distributed_backup_drill`, `hybrid_gpu_verification`) are executed in separate dedicated runs.
