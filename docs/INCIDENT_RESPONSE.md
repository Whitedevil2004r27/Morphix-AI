# Morphix AI — Incident Response & Operator Runbook (Phase 3.4)

**Scope:** Local self-hosted operators and future free public-beta incident responders.
**Privacy Rule:** Logs, diagnostics, and incident tickets must **never** contain raw workspace keys, session cookies, database passwords, S3 secret keys, private media files, or facial embeddings.

---

## 1. Severity Classification & Response SLAs

| Severity | Examples | Target Ack | Containment Action |
|---|---|---:|---|
| **P0 — Critical** | Nonconsensual intimate content / minor exploitation report; unauthorized cross-workspace media access (BOLA); signing key / DB / S3 credential compromise | **≤ 1 hour** | Immediate workspace suspension (`app.admin`), kill-switch (`MORPHIX_PUBLIC_AI_ENABLED=false`), credential/key revocation |
| **P1 — High** | Fraud/impersonation abuse report; active DoS bypassing rate limits; PostgreSQL/S3 outage; critical CVE in exposed container | **≤ 4 hours** | Suspend abusive workspace, tighten Valkey limits, fail over/restore isolated backup, rebuild patched `@sha256` image |
| **P2 — Medium** | GPU worker crash loop; stuck lease accumulation; non-critical CVE; elevated 5xx error rate | **≤ 24 hours** | Restart worker, run `app.worker --role maintenance --once`, inspect redacted metrics |
| **P3 — Low** | UI defect, cosmetic issue, general consent/privacy inquiry | **≤ 72 hours** | Triage into standard release cycle |

---

## 2. Playbooks by Incident Class

### 2.1 Abusive Content Report or Consent Dispute (P0 / P1)
1. Review open reports via operator CLI: `python -m app.admin reports --status open`.
2. Verify the target independently from authorized resource records. The redacted list omits owner hashes and the reporter may be a different person. Suspend the verified workspace to restrict access (`403`).
   ```powershell
   python -m app.admin suspend-workspace <owner_hash> --reason "P0 abuse takedown #<report_id>"
   ```
3. Suspension alone does not establish erasure. Cancel or drain jobs, revoke affected grants and, for an approved deletion, use `python -m app.admin revoke-workspace <owner_hash> --delete-data`. HTTP 409 requires resolving active jobs and retrying. Verify removal, then record `<owner_hash>` and deleted media/grant IDs into the **post-restore revocation tombstone ledger** so future disaster-recovery restores never resurrect deleted content!
4. Record triage with `python -m app.admin triage-report <report_id> --status reviewed` and close only after containment and verification. Keep minimal redacted audit history.
5. Before beta, test inbox routing and missed acknowledgements to a backup across every shift. Exercise the [moderation targets and second-operator appeal review](PUBLIC_BETA_OPERATIONS.md) within 48 hours for eligible appeals. Record a dated rehearsal and handoff. Both operators and the inbox remain unassigned.

### 2.2 Credential or Signing Key Compromise (P0)
1. **Ed25519 Release Authorization Signing Key:** Immediately add compromised `key_id` to `MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS` (or set `MORPHIX_PUBLIC_AI_ENABLED=false`) and restart API replicas; rotate to a fresh offline Ed25519 keypair in `MORPHIX_RELEASE_AUTHORIZATION_PUBKEYS`.
2. **PostgreSQL / Valkey / S3 Credentials:** Rotate `MORPHIX_PG_APP_PASSWORD`, `MORPHIX_VALKEY_PASSWORD`, `MORPHIX_S3_PASSWORD` in external secret store (never in Git), reload containers, and verify `pg_stat_activity` / S3 access logs for anomalies.
3. **Backup Passphrase Compromise:** Rotate encrypted backups immediately via `python backend/media_backup.py migrate --source old.mxbk --output new.mxbk --old-passphrase-env OLD_PW --new-passphrase-env NEW_PW --key-id k_new` and destroy compromised archive copies.

### 2.3 Unauthorized Media Access / BOLA / Vulnerability Disclosure (P0)
1. Activate fail-closed kill-switch (`MORPHIX_PUBLIC_AI_ENABLED=false`) or take Nginx gateway into maintenance mode (`503`).
2. Inspect redacted Nginx/FastAPI access logs for affected workspace hashes (never log workspace tokens).
3. Patch, add a permanent regression test in `backend/tests/`, run `.\verify-release.ps1`, rebuild pinned containers, and re-verify before restoring service.
4. Coordinate responsible disclosure per [SECURITY.md](../SECURITY.md).

### 2.4 Database, Object Storage, or GPU Worker Failure (P1 / P2)
- **PostgreSQL Failure:** Verify container health, inspect `pg_stat_ssl`, restore latest verified `MXBK02` distributed backup into a clean isolated DB (`backend/distributed_backup.py`) applying the current revocation tombstone list, verify row parity & `missing_objects == []`, then promote.
- **S3 Storage Failure:** Verify VersityGW/S3 health and bucket ACL (`403` unauth); run `reconcile_staged_publications()` after storage recovers to clean up orphaned uncommitted `.part.mp4` uploads.
- **GPU Worker Crash / Stale Leases:** `WorkerLeaseGuard` leases expire automatically; `maintenance` worker runs `reclaim_stale_leases()` and `reconcile_staged_publications()` idempotently without duplicate output publication.
