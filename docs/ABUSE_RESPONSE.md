# Morphix AI — Abuse Response & Responsible AI Operations Runbook

> **Consent Reality:** Anonymous uploader self-attestation (`consent=true`) records a declaration and timestamp; it **cannot independently prove** that depicted individuals consented. Public deployment remains blocked until staffed abuse operations and stronger safeguards are in place.

## Prohibited Uses

- Nonconsensual intimate content.
- Deceptive impersonation, fraud, or defamation.
- Harassment or unauthorized transformation of private individuals.
- Stripping mandatory visible or metadata AI disclosure.

## Intake & Triage Workflow

1. **Report Intake (`POST /api/v1/reports` or Settings → Report misuse or safety concern):**
   - No login required; rate-limited to 10/min per IP.
   - Stores privacy-minimized category (`nonconsensual`, `impersonation`, `harassment`, `fraud`, `illegal`, `other`), optional resource kind/UUID, summary (10–2000 chars), and optional workspace owner hash.
2. **Operator Inspection (`backend/`):**
   ```powershell
   .\.venv\Scripts\python.exe -m app.admin reports --status open
   ```
3. **Prioritization SLA (Target for Future Public Hosting):**
   - **P0 (Immediate):** `nonconsensual`, `illegal` → suspend workspace immediately, preserve minimal audit metadata, purge infringing outputs.
   - **P1 (Urgent):** `impersonation`, `fraud`, `harassment` → review, suspend or revoke workspace, record action.
4. **Temporary Processing Suspension (blocks all API access with `403`):**
   ```powershell
   .\.venv\Scripts\python.exe -m app.admin suspend-workspace <owner_sha256> --reason "Pending P0/P1 abuse review"
   ```
5. **Permanent Revocation & Data Takedown:**
   ```powershell
   .\.venv\Scripts\python.exe -m app.admin revoke-workspace <owner_sha256> --delete-data
   ```
6. **Audit Trail Recording:**
   ```powershell
   .\.venv\Scripts\python.exe -m app.admin triage-report <report_id> --status reviewed --notes "Workspace suspended pending takedown verification"
   ```
   Every triage step is recorded in `abuse_report_actions` without storing media bytes, raw keys, or PII.
7. **Consent Revocation Propagation:**
   - Deleting a media item or project consent record invalidates `generation_grants.grant_id` (`ON DELETE SET NULL`), blocking preview streaming and MP4 export/download immediately.
