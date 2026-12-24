# Morphix AI — Media-Inclusive Encrypted Backup & Isolated Recovery Report (Phase 3.3)

**Implementation:** [backend/media_backup.py](../backend/media_backup.py) (CLI + library)
**Automated Coverage:** `backend/tests/test_phase33.py::test_encrypted_media_backup_restore_reconciliation_and_post_restore_revocation`

---

## 1. Architecture & Privacy-Preserving Backup Scope

Unlike Phase 3.1/3.2's metadata-only `metadata_backup.py` and `pg_dump` backups, `backend/media_backup.py` provides **complete, manifest-verified, encrypted backup and isolated recovery** covering both database state and active private media:

- **Included:**
  - Consistent online SQLite `.backup()` snapshot of `metadata.sqlite3` (WAL-safe) with recorded `schema_version` (`31`) and `db_sha256`.
  - All active, non-expired, non-revoked, non-suspended media objects across `uploads/`, `references/`, and `outputs/` (supports both local private storage and `S3StorageBackend`).
  - Canonical `backup_manifest.json` storing exact per-object `storage_key`, `size_bytes`, `sha256`, `category`, and `owner_hash`.
- **Strictly Excluded at Backup Time:**
  - Expired media (`media.expires_at <= now` or `exports.expires_at <= now`).
  - Media belonging to revoked anonymous sessions (`workspaces.revoked_at IS NOT NULL`) or expired workspaces.
  - Media belonging to suspended workspaces (`workspace_suspensions`).
  - Generation or export outputs whose consent grant (`generation_grants` -> `consent_records`) has been revoked.
  - Uncommitted staging files (`*.part.mp4`).

---

## 2. Authenticated Encryption Format (`MXBK01` — Zero Extra Dependencies)

To keep `backend/requirements.txt` pinned and minimal, `media_backup.py` implements stdlib Encrypt-then-MAC encryption:
- **Key Derivation:** `PBKDF2-HMAC-SHA256` (`310,000` iterations, `16`-byte CSPRNG salt) -> `32`-byte `enc_key` + `32`-byte `mac_key`.
- **Cipher & Integrity:** `HMAC-SHA256-CTR` keystream (`16`-byte CSPRNG nonce + 64-bit big-endian counter) + Encrypt-then-MAC `HMAC-SHA256(mac_key, MAGIC || salt || nonce || ciphertext)` verified via constant-time `hmac.compare_digest` **before** decryption or extraction.
- **Tamper Resistance:** Any 1-bit flip in the header, ciphertext, or tag, or an incorrect passphrase immediately raises `BackupIntegrityError` without writing to disk. Production deployments may additionally wrap archives with KMS / `age` / S3 SSE-KMS.

---

## 3. Post-Restore Revocation Enforcement & Reconciliation

Restoring a point-in-time backup must **never** resurrect media that a user deleted or revoked after the backup was created. `restore_media_backup()` + `enforce_post_restore_revocations()` enforces:
1. **Isolated Target Guard:** Refuses to extract into any non-empty directory (`FileExistsError`), preventing accidental clobbering of live workspaces.
2. **Per-Object SHA-256 Verification:** Verifies `metadata.sqlite3` and every single media object against `backup_manifest.json` during extraction.
3. **Post-Backup Revocation Tombstones (`--tombstones`):** Applies operator-supplied tombstones (`revoked_owners`, `deleted_media_ids`, `revoked_grant_ids`) to the restored database immediately before exposing the restored storage.
4. **Missing & Orphan Reconciliation:** Scans `uploads/`, `references/`, and `outputs/` against active DB references, reporting `missing_objects` and automatically purging `orphan_or_revoked_detected` files (unless `--keep-orphans` is specified).

---

## 4. Measured Live Synthetic Backup & Restore Drill (2026-12-21)

Executed via `media_backup.py` on an isolated synthetic Schema 31 workspace containing real `public/original.mp4` (`uploads/`), `public/result.webp` (`references/`), and a completed authorized output MP4 (`outputs/`) with a post-backup consent revocation tombstone applied at restore time:

| Metric | Measured Result |
|---|---|
| Source Storage Size (`metadata.sqlite3` + 3 media files) | `3,525,594 bytes` (`3.36 MiB`) |
| Encrypted `MXBK01` Archive Size | `3,126,185 bytes` (`2.98 MiB`) |
| **Backup Time (SQLite snapshot + gzip + PBKDF2 + Encrypt-then-MAC)** | **`2,684.4 ms` (`2.68 s`)** |
| **Archive Verify Time (MAC + decrypt + all SHA-256 digests)** | **`2,248.0 ms` (`2.25 s`)** |
| **Isolated Restore + Revocation Purge + SQLite `integrity_check` (RTO)** | **`2,244.8 ms` (`2.24 s`)** |
| Restored SQLite `PRAGMA integrity_check` | **`ok`** |
| Missing Objects Detected | **`0`** |
| Post-Backup Revoked Output Purged Automatically | **`outputs/<job_id>.mp4` (100% purged)** |
| PostgreSQL 16 Staging `pg_dump` / `pg_restore` RTO (Phase 3.2 verified) | **`11.51 s`** |

---

## 5. Operator CLI Usage

```powershell
# 1. Create encrypted media-inclusive backup
$env:MORPHIX_BACKUP_PASSPHRASE = "<strong-secret>"
.\backend\.venv\Scripts\python.exe backend\media_backup.py backup `
  --storage "$env:LOCALAPPDATA\MorphixAI\storage" `
  --output "D:\morphix-backups\morphix-$(Get-Date -Format yyyyMMdd).mxbk" `
  --passphrase-env MORPHIX_BACKUP_PASSPHRASE

# 2. Verify archive integrity without restoring
.\backend\.venv\Scripts\python.exe backend\media_backup.py verify `
  --archive "D:\morphix-backups\morphix-20261221.mxbk" `
  --passphrase-env MORPHIX_BACKUP_PASSPHRASE

# 3. Restore into a clean isolated directory with optional post-backup revocation tombstones
.\backend\.venv\Scripts\python.exe backend\media_backup.py restore `
  --archive "D:\morphix-backups\morphix-20261221.mxbk" `
  --target "D:\morphix-restore-isolated" `
  --passphrase-env MORPHIX_BACKUP_PASSPHRASE `
  --tombstones "D:\morphix-backups\revocation-tombstones.json"
```
