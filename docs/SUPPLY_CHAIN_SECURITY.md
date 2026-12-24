# Morphix AI — Software Supply-Chain Security Report (Phase 3.5)

**Verified Date:** 2026-12-22  
**Budget:** `₹0 / $0` (100% open-source local supply-chain controls)

---

## 1. Supply-Chain Control Matrix

| Control Area | Implementation & Verification | Status |
|---|---|---|
| **Pinned Python Dependencies** | Exact `==` pins in [`backend/requirements.txt`](../backend/requirements.txt) (54 packages) and [`backend/requirements-staging.txt`](../backend/requirements-staging.txt); verified via `pip check` (`0` conflicts) and live `pip-audit` (`0` vulnerabilities) | **VERIFIED** |
| **Pinned npm Lockfile** | Reproducible [`package-lock.json`](../package-lock.json) installed via `npm ci` in `Dockerfile.frontend`; verified via `npm audit --omit=dev` (`0` vulnerabilities) | **VERIFIED** |
| **Immutable Container `@sha256` Digests** | Every external `FROM` line across all 5 `deploy/Dockerfile.*` files uses an exact `@sha256` digest (automated regression guard in `tests/test_phase35.py::test_supply_chain_dockerfiles_pinned_and_no_embedded_secrets`) | **VERIFIED** |
| **Digest Verification vs. Publisher Signatures** | Immutable `@sha256` digests prove exact content integrity against registry tag mutability, **NOT** cryptographic publisher attestation. Upstream Cosign/Docker Content Trust verification requires installing `cosign` (deferred until CI host setup; explicitly distinguished here) | **DOCUMENTED** |
| **Model Artifact Integrity** | All 5 local research models verified by exact byte size + SHA-256 against `backend/models/manifest.json` (`verify_model()`); restricted weights excluded from Git and container images | **VERIFIED** |
| **CycloneDX 1.5 SBOMs** | Host app SBOM [`docs/SBOM.json`](SBOM.json) (`144` components) + merged 5-image remediated staging SBOM [`docs/STAGING_SBOM.json`](STAGING_SBOM.json) (`420` components generated directly via digest-pinned Trivy) | **VERIFIED** |
| **License Inventories** | Root Apache-2.0 [`LICENSE`](../LICENSE), [`NOTICE`](../NOTICE), [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md), [`docs/DEPENDENCY_LICENSES.md`](DEPENDENCY_LICENSES.md), separate [`MODEL_LICENSES.md`](../MODEL_LICENSES.md) | **VERIFIED** |
| **Secret & Config Scanning** | Automated secret regex scan (`tests/test_phase35.py`) verifies zero private keys or plaintext PG/Valkey passwords inside `backend/app/` and `deploy/`; staging secrets live exclusively outside Git in `/root/morphix-staging/staging.env` | **VERIFIED** |
| **Container Runtime Hardening** | Non-root users (`morphix` 10001, nginx `101`, valkey `999`), `cap_drop: [ALL]`, `no-new-privileges:true`, `read_only: true` + bounded `tmpfs`, zero backend host ports, static Nginx IP `172.28.0.10`, internal-only DB/Valkey/S3 network | **VERIFIED** |
| **Container Vulnerability Scanning** | Live digest-pinned `aquasec/trivy@sha256:6c905f47...` (`0.77.0`) scans recorded in [`CONTAINER_REMEDIATION_REPORT.md`](CONTAINER_REMEDIATION_REPORT.md) (`0` CRITICAL across all 5 images; `3/5` images at `0` total CVEs) | **PARTIAL (G10)** |
