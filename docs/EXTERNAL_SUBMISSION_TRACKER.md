# Morphix AI — External Submission & Expenditure Audit Tracker (Phase 3.8)

**Last Verified:** 2026-12-22  
**Total Authorized External Expenditure:** `₹0 / $0`  
**Total Actual External Expenditure:** **`₹0 / $0`**  
**Total External Emails / Forms Transmitted:** **`0`**  
**Total Remote Git Operations Executed:** **`0`**

| Workstream | Target Organization / Program | Artifact Location | Current Status | Sent? | Owner Action Required |
|---|---|---|---|---|---|
| **Model Clearance (Approach A — 1)** | InsightFace AI Technology Limited (`contact@insightface.ai`) | [`docs/MODEL_LICENSING_INQUIRIES.md`](MODEL_LICENSING_INQUIRIES.md) & [`docs/MODEL_PERMISSION_TRACKER.md`](MODEL_PERMISSION_TRACKER.md) | `DRAFT_READY_FOR_OWNER_REVIEW` | **NO** | Owner review & manual transmission |
| **Model Clearance (Approach A — 2)** | AI-Forever / Sber (`github.com/ai-forever/ghost`) | [`docs/MODEL_LICENSING_INQUIRIES.md`](MODEL_LICENSING_INQUIRIES.md) & [`docs/MODEL_PERMISSION_TRACKER.md`](MODEL_PERMISSION_TRACKER.md) | `DRAFT_READY_FOR_OWNER_REVIEW` | **NO** | Owner review & manual transmission |
| **Clean-Room Grant (Approach B — 1)** | NLnet `Restack` / `CodeSupply` (`https://nlnet.nl/propose/`, historical target, recheck `2027-01-03 12:00 CET`) | [`docs/GRANT_APPLICATION_DRAFTS.md`](GRANT_APPLICATION_DRAFTS.md) | `DRAFT_READY_FOR_OWNER_REVIEW` | **NO** | Verify Horizon Europe eligibility, rewrite in owner's own human voice, submit manually |
| **Clean-Room Compute (Approach B — 2)** | Academic / Public-Interest GPU Compute Partnerships | [`docs/GRANT_APPLICATION_DRAFTS.md`](GRANT_APPLICATION_DRAFTS.md) & [`docs/CLEAN_ROOM_MODEL_DEVELOPMENT.md`](CLEAN_ROOM_MODEL_DEVELOPMENT.md) | `DRAFT_READY_FOR_OWNER_REVIEW` | **NO** | Identify academic PI partner & submit manually |
| **Independent Pentest Sponsorship** | OSTIF (`https://ostif.org/get-an-audit/`, `contactus@ostif.org`) | [`docs/SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md`](SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md) | `SUBMISSION_WORKFLOW_READY` | **NO** | Keep private. Recheck terms and request separate publication and outreach decisions |
| **Real-World Consented Adult Footage** | Explicitly Consented Adult Volunteers | [`docs/REAL_WORLD_MEDIA_COLLECTION.md`](REAL_WORLD_MEDIA_COLLECTION.md) & [`docs/REAL_WORLD_QUALITY_REPORT.md`](REAL_WORLD_QUALITY_REPORT.md) | `UNAVAILABLE_GATE_BLOCKED` | **NO** | Deferred per Owner Approval E (`G07 BLOCKED`) |

## Evidence and decisions pending on 22 December 2026

The [release registry](RELEASE_GATE_REGISTRY.json) governs status. These are pending decisions only. No submission, publication, purchase, evaluation, signature or deployment is authorized. Approval to prepare a draft never authorizes transmission.

| Gate | Evidence in hand | Missing proof and supplier | Next owner decision |
|---|---|---|---|
| G02 | [Permission tracker](MODEL_PERMISSION_TRACKER.md) and [provenance](MODEL_PROVENANCE_REGISTER.md) match five local artifacts. YuNet and MediaPipe are cleared in the manifest. Apache-2.0 covers application source. | InsightFace must address R50 hosting. AI-Forever, conversion contributors and relevant rightsholders must establish generator and converter rights, dataset restrictions and the intended hosting and distribution scope. Alternatively obtain independently cleared replacements. | Review the two unsent inquiries or defer in favor of cleared alternatives. Approve each contact separately. |
| G07 | [Rubric and withdrawal protocol](REAL_WORLD_QUALITY_REPORT.md) and synthetic results only. Approval E deferred. | Consenting adults and an evaluator (unassigned) must document scoped consent, 14 human scores with independent metrics, disclosure, bystander preservation and withdrawal handling. | Decide whether to revisit the protocol later. No footage request. |
| G11 | [14-item private package](SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md) and internal controls. | Independent assessor (unassigned) must provide findings, remediation review and written retest with no open critical/high issues and documented medium dispositions. | Decide whether to explore a private, sponsored assessment after terms are rechecked. Approve any engagement and access separately. |
| G12 | [Operator procedures](PUBLIC_BETA_OPERATIONS.md) and [incident plan](INCIDENT_RESPONSE.md). | Primary and backup (unassigned) must demonstrate continuous coverage, working takedown inbox, escalation, independent appeals and a dated rehearsal. | Nominate operators and approve a private rehearsal before activating intake. |
| G13 | [Capacity](PUBLIC_BETA_CAPACITY.md), [cost estimates](OPERATING_COSTS.md) and unsent drafts. | Sponsor and infrastructure operator (unassigned) must reconcile quotas, fund free access and demonstrate domain control, trusted TLS, abuse protection, GPU capacity, database, private storage and recovery. | Choose a sustainable funding scenario only after rechecking terms, dates, staffing and full cost. |
| G14 | [Lifecycle and validation](RELEASE_LIFECYCLE.md). No owner authorization. | Project owner alone may supply valid offline Ed25519 approval for the current prerequisite digest, release, models, deployment identity, scope and expiry after G01–G13 pass. | Defer signing. Require separate go-live approval and production verification before deployment. |
