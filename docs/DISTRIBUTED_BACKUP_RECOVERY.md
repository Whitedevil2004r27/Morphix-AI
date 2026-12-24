# Morphix AI — Distributed PostgreSQL + S3 Backup & Recovery Report (Phase 3.4 → Phase 3.7)

**Latest Verified Drill Date:** 2026-12-22 (Phase 3.7 PostgreSQL-only Distroless + Go `1.27.5` VersityGW + PostgreSQL 16 `su-exec` TLS + Valkey `--requirepass` stack)  
**Gate Satisfied:** **Gate 9 (`G09_BACKUP_AND_RECOVERY`) — `PASSED` (`distributed_pg_s3_verified: true`)**  
**Implementation:** [`backend/distributed_backup.py`](../backend/distributed_backup.py) + [`backend/media_backup.py`](../backend/media_backup.py) (`MXBK02` AEAD archive format)

---

## 1. Architecture & Privacy-Preserving Guarantees

1. **Audited `MXBK02` Authenticated Encryption:** Uses PyCA `cryptography==51.0.1` **`AES-256-GCM`** with `scrypt(N=32768, r=8, p=1)`, 128-bit random salt, 96-bit random nonce, and the JSON metadata header bound as authenticated associated data (AAD).
2. **Pre-Backup Exclusion of Unauthorized Data:** `_collect_pg_active_objects()` queries PostgreSQL in FK order and automatically excludes expired media, revoked workspaces, suspended workspaces, unpublished outputs, and outputs whose underlying consent grant was revoked.
3. **Fail-Closed Validation Before Target Mutation:** Restore decrypts and validates the archive header, `db/pg_snapshot.json` SHA-256, and every bundled S3 object's SHA-256 in memory before mutating target PostgreSQL or target S3, and refuses any non-empty target database.
4. **Post-Restore Revocation Tombstones:** Applying `revoked_owners`, `revoked_grant_ids`, and `deleted_media_ids` inside PostgreSQL **first** prevents revoked or deleted media from ever being uploaded to target S3.
5. **S3 Prefix Reconciliation & Orphan Pruning:** Reconciles the target S3 prefix against PostgreSQL's authoritative post-tombstone active object set and purges pre-existing orphans (`prune_orphans=True`).

---

## 2. Timing Scope Reconciliation (Resolution of Phase 3.5 `0.425 s` vs. `421.6 ms` Discrepancy)

Phase 3.5 printed two closely related recovery numbers (`0.425 s` and `421.6 ms`) without distinguishing their scope. Direct inspection of [`backend/distributed_backup.py`](../backend/distributed_backup.py) (`rto_ms`, lines 316 & 426) vs. the outer caller script (`drill_distributed_backup_p34.py`, `restore_rto_seconds`, lines 222–233) confirms **no transcription error — they measure two nested intervals**:
- **Internal Function Duration (`rto_ms` / `elapsed_ms`):** Measured inside `restore_distributed_backup()` / `create_distributed_backup()` (`t0` at function entry to `t1` right before `return`), reported in **milliseconds** (e.g., Phase 3.5 `421.6 ms` restore / `959.0 ms` backup; Phase 3.6 **`312.0 ms`** restore / **`708.4 ms`** backup).
- **Outer Caller Wall-Clock Duration (`restore_rto_seconds` / `backup_duration_seconds`):** Measured by the caller wrapping the function invocation and summary dict return, rounded to 3 decimal **seconds** (e.g., Phase 3.5 `0.425 s` = `425.0 ms` [`+3.4 ms` wrapper overhead]; Phase 3.6 **`0.314 s`** = `314.0 ms` [`+2.0 ms` wrapper overhead]).

All tables below now separate internal (`ms`) and outer caller (`s`) measurements explicitly.

---

## 3. Live Isolated Staging Drill Results (Phase 3.4, Phase 3.5, Phase 3.6 & Fresh Phase 3.7)

Executed against isolated ephemeral PostgreSQL 16 databases (`morphix_bk_src` → `morphix_bk_dst`, `sslmode=verify-full`) and isolated VersityGW S3 prefixes (`dist-src/` → `dist-dst/`):

| Metric / Verification Check | Phase 3.5 Historical | Phase 3.6 Historical | **Phase 3.7 Fresh (2026-12-22, PG-Only Distroless + Go 1.27.5 S3)** | Verdict |
|---|---|---|---|---|
| **Valkey `--requirepass` Enforcement** | Unauth rejected (`AuthenticationError`) | Unauth rejected (`AuthenticationError`) | **Unauth rejected (`AuthenticationError`)** | **PASS** |
| **Archive Format & Cipher** | `MXBK02` · `AES-256-GCM` · `scrypt(32768,8,1)` | `MXBK02` · `AES-256-GCM` · `scrypt(32768,8,1)` | **`MXBK02` · `AES-256-GCM` · `scrypt(32768,8,1)`** | **PASS** |
| **Backup — Outer Caller Wall-Clock** | `0.961 s` | `0.709 s` | **`0.878 s`** | **PASS** |
| **Backup — Internal Function (`elapsed_ms`)** | `959.0 ms` | `708.4 ms` | **`876.6 ms`** | **PASS** |
| **Archive Size & Scope** | `4,533,668 B`, `27` tables, `19` rows, `4` active S3 objs | `4,533,662 B`, `27` tables, `19` rows, `4` active S3 objs | **`4,533,667 B`, `27` tables, `19` rows, `4` active S3 objs** (`sha256:9ccc7471...`) | **PASS** |
| **Revoked / Expired / Unpublished Excluded at Backup** | `4` excluded, `0` missing | `4` excluded, `0` missing | **`4` excluded, `0` missing** | **PASS** |
| **Negative Checks (Truncated / Tampered / Wrong PW / Non-Empty DB)** | `4/4` rejected | `4/4` rejected | **`4/4` rejected** | **PASS** |
| **Restore RTO — Outer Caller Wall-Clock** | `0.425 s` | `0.314 s` | **`0.297 s`** | **PASS** |
| **Restore RTO — Internal Function (`rto_ms`)** | `421.6 ms` | `312.0 ms` | **`295.3 ms`** | **PASS** |
| **Post-Restore Revocation Tombstones Applied** | `3` blocked; `1` active restored | `3` blocked; `1` active restored (`6` excluded total) | **`3` blocked; `1` active restored (`6` excluded total)** | **PASS** |
| **Target S3 Orphan Reconciliation & Purge** | `1` orphan purged; `missing=[]` | `1` orphan purged; `missing=[]` | **`1` orphan purged; `missing=[]`** | **PASS** |

---

## 4. Backup Scalability & Operational Recovery Procedure

- **Archive Bounds (`media_backup.py`):** `MAX_ARCHIVE_BYTES = 2 GiB`, `MAX_SCRYPT_N = 2**18`, `MAX_HEADER_BYTES = 65,536 B`. For future production scale-out (`>1 GiB` private S3), separate `MXBK02` PostgreSQL metadata snapshots from streaming per-object S3 replication/versioning with SSE while keeping an independent durable revocation tombstone ledger mandatory before serving restored prefixes.
- **Recovery Steps:** Provision clean PostgreSQL 16 DB (`postgres_schema.sql`) + clean private S3 prefix → supply passphrase out-of-band + post-backup revocation tombstone list → run `restore_distributed_backup(..., prune_orphans=True)` → verify `missing_objects == []` and confirm revoked sessions/grants return `401`/`404` before routing traffic.
