# Morphix AI — Owner-Reviewable Grant & Sponsorship Application Drafts (Phase 3.5)

**Overall Status:** **`DRAFT_READY_FOR_OWNER_REVIEW` — ZERO APPLICATIONS SUBMITTED**  
**Historical research date:** 2026-12-22 (Verified via live primary-source search on `nlnet.nl` and `ostif.org`)  
Recheck deadlines, program availability, geographic eligibility, human authorship rules, permitted uses and costs before consideration. No award, submission or publication is authorized.

**Zero-Spend Compliance:** `₹0 / $0` spent; no forms submitted; no applicant identity, legal entity, or financial commitments fabricated.

> **CRITICAL OWNER ELIGIBILITY NOTES (VERIFIED 2026-12-22):**
> 1. **NLnet Human-Authored Proposal Policy:** NLnet explicitly requires submitted proposals to be **written by humans (not submitted verbatim as AI-generated text)**. Use Draft 1 below strictly as a structured technical reference and rewrite the narrative in your own words before submitting at `https://nlnet.nl/propose/`.
> 2. **NLnet European Dimension Rule:** EU-funded Open Internet Stack calls (`Restack`, `CodeSupply`) require a strong European dimension (typically applicants residing in Horizon Europe-eligible countries, or ≥60% of project funding directed to team members residing there, barring exceptional expertise). Confirm your eligibility or partner with a European co-applicant before submitting.

---

## 1. Verified Funding Opportunities & Deadlines (As of 2026-12-22)

| Program | Official Portal | Verified Next Deadline | Typical Grant Size | Eligibility & Fit for Morphix AI | Status |
|---|---|---|---:|---|---|
| **NLnet — Restack Fund** *(Open Internet Stack)* | `https://nlnet.nl/propose/` | **2027-01-03 12:00 CET** *(recurring 3rd of every odd month: Jan 3, Mar 3, May 3, ...)* | **€5,000 – €50,000** (scalable on milestone delivery) | Individuals, informal groups, non-profits, SMEs; 100% FOSS outputs required; Horizon Europe dimension rule applies. Strong fit for local-first, privacy-preserving, consent-enforced open video commons & clean-room Apache-2.0 weights. | **`DRAFT_READY_FOR_OWNER_REVIEW`** |
| **NLnet — CodeSupply Fund** *(Software Supply Chain)* | `https://nlnet.nl/propose/` | **2027-01-03 12:00 CET** *(3rd of every odd month)* | **€5,000 – €50,000** | Focused on FOSS supply-chain security, verifiable provenance, SBOM/model-provenance registries. Fit for Morphix's cryptographic `ModelRegistry`, Ed25519 release-gate provenance, and open AI weight-licensing verification tooling. | **`DRAFT_READY_FOR_OWNER_REVIEW`** |
| **OSTIF Independent FOSS Security Audit** | `https://ostif.org/get-an-audit/` (`contactus@ostif.org`) | **Rolling intake** | **\$30,000 – \$200,000+ audit value** (`\$0` to project when sponsored via OpenSSF / Alpha-Omega / Sovereign Tech) | Open-source projects with meaningful public security/privacy impact that have completed internal hardening & threat modeling. Direct fit for clearing **Gate 11**. | **`SUBMISSION_WORKFLOW_READY`** (See [`SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md`](SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md)) |
| **Academic / Public-Interest GPU Compute Partnerships** *(e.g., NAIRR Pilot / EuroHPC AI Access / University Media Ethics Labs)* | Program-specific calls | Quarterly / Rolling | `500–5,000` GPU-hours donated | Requires an academic PI co-applicant or non-profit research sponsor; ideal for Approach B clean-room training without cash cloud bills. | **`DRAFT_READY_FOR_OWNER_REVIEW`** |

---

## 2. Draft 1 — NLnet `Restack` / `CodeSupply` Proposal Reference Outline (`DRAFT_READY_FOR_OWNER_REVIEW`)

*Owner must insert personal/team legal details and rewrite prose in their own voice to comply with NLnet's human-authoring policy.*

- **Working Title:** *Morphix AI: Consent-Enforced, Privacy-First Open-Source Video Replacement with Clean-Room Apache-2.0 Model Weights and Cryptographic Release Governance*
- **Applicant Information:** `[OWNER TO COMPLETE — Name, Country/Horizon Europe Status, Contact Email, Git Repository URL]`
- **Public Benefit & Problem Statement:** Consumer face-replacement tools are overwhelmingly closed-source, account-gated, paywalled, privacy-invasive, or rely on non-commercial/scraped weights lacking consent safeguards. Morphix AI proves that ethical AI video synthesis can be 100% free, login-free, self-hostable, privacy-preserving (anonymous 256-bit workspace isolation, ephemeral storage, zero biometric persistence), and fail-closed on explicit revocable consent and mandatory visible + metadata AI disclosure on every frame.
- **Technical Architecture Already Built (Apache-2.0 Source):** Complete React/Vite/Three.js Studio + FastAPI backend + dual SQLite/PostgreSQL 16 TLS Schema 31 + authenticated Valkey 8 + private VersityGW S3 + fenced distributed workers + PyCA `cryptography` Ed25519 non-circular release authorization + `MXBK02` AES-256-GCM recovery + `198` automated backend tests in Phase 3.7.
- **Deliverables & Milestones (Proposed 6–8 Month Grant Scope — Estimated €35,000–€48,000):**
  1. **M1 — Open Provenance & Consent-Cleared Dataset Pipeline (€8,000):** Build reproducible synthetic multi-view facial dataset + IRB/consented adult capture protocol with verifiable consent ledger.
  2. **M2 — Clean-Room Apache-2.0 512-D Identity Encoder (€10,000):** Train and publish ONNX FP32/FP16 identity encoder with clean dataset provenance cards.
  3. **M3 — Clean-Room Apache-2.0 256×256 Neural Generator (€15,000):** Train 4 GiB VRAM-compatible expression-preserving generator (DirectML + CUDA + CPU ONNX) plugged directly into `ModelRegistry`.
  4. **M4 — Independent Security Audit & Consented 14-Scenario Quality Validation (€10,000):** Complete external penetration test + real-world consented validation, clearing Gates `G02`, `G07`, and `G11`.
- **Sustainability & Maintenance Plan:** Apache-2.0 application source and proposed independently cleared clean-room weights only. Existing restricted weights are excluded; zero paywalls or accounts; sustainable community self-hosting plus grant/donation-backed public beta bounded by strict FIFO fair-use quotas (`docs/PUBLIC_BETA_CAPACITY.md`).
- **Risk Assessment:** Dataset diversity gaps (mitigated via stratified consented recruitment + synthetic balancing); non-consensual misuse (mitigated via mandatory visible/metadata disclosure, revocable consent grants, abuse reporting, and operator suspension runbooks).

---

## 3. Draft 2 — Academic / Public-Interest GPU Compute Partnership Brief (`DRAFT_READY_FOR_OWNER_REVIEW`)

- **Objective:** Partner with a university computer-vision or digital-media ethics lab to co-author an open-science benchmark and train Apache-2.0 clean-room weights (`~1,800–3,400` A100 GPU-hours) using ethically consented adult studio datasets and synthetic data.
- **What Morphix AI Contributes:** Production-grade Apache-2.0 Studio, modular `ModelRegistry` protocols, independent zero-restricted-weight pixel + MediaPipe landmark evaluator (`quality_metrics.py`), full consent-grant & mandatory AI-disclosure enforcement, and reproducible local CI (`verify-release.ps1`).
- **Requested Contribution:** Ethical IRB adult dataset collaboration + donated academic GPU cluster allocation (`\$0` commercial expenditure).

---

## 4. Owner Pre-Submission Checklist

- [ ] Confirm Horizon Europe / program geographic eligibility (or identify European / academic co-applicant).
- [ ] Rewrite Draft 1 in the project owner's own human prose (mandatory for NLnet).
- [ ] Publish clean public Apache-2.0 source repository (excluding all restricted weights, `.env` secrets, and private media).
- [ ] Attach `docs/SBOM.json`, `docs/CRYPTOGRAPHIC_SECURITY_REVIEW.md`, `docs/CLEAN_ROOM_MODEL_DEVELOPMENT.md`, and `docs/RELEASE_LIFECYCLE.md`.
- [ ] Record submission date & tracking ID in [`docs/EXTERNAL_SUBMISSION_TRACKER.md`](EXTERNAL_SUBMISSION_TRACKER.md).
