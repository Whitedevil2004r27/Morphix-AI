# Morphix AI — Approved Container Security Remediation Report (Phase 3.4 → Phase 3.7)

**Phase 3.7 Execution Date:** 2026-12-22  
**Owner Authorization:** Approved private container security hardening (zero-cost public image refresh, PostgreSQL-only Distroless backend omitting unneeded `libsqlite3.so.0`/`libuuid.so.1`, verified Go `1.27.5` VersityGW `v1.12.0` rebuild, authoritative 5-image Trivy rescan + copied-library SHA-256/dpkg/SBOM reconciliation — persistent PostgreSQL and S3 volumes preserved).  
**Scanner:** Digest-pinned `aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36` (**Trivy `0.77.0`**, Aqua Vulnerability DB `UpdatedAt: 2026-12-21 13:07:03.888668872 +0000 UTC`) invoked via [`backend/container_scan.py`](../backend/container_scan.py).

---

## 1. Four-Phase Vulnerability Progression (All 5 Staging Images)

| Image | Phase 3.4 Baseline (`CRIT/HIGH/MED/LOW/UNK=TOT`) | Phase 3.5 (`CRIT/HIGH/MED/LOW/UNK=TOT`) | Phase 3.6 (`CRIT/HIGH/MED/LOW/UNK=TOT`) | **Phase 3.7 Final (`CRIT/HIGH/MED/LOW/UNK=TOT`)** | Immutable Phase 3.7 Image ID & Size |
|---|---:|---:|---:|---:|---|
| **`morphix-staging-frontend:latest`** | `3/75/109/49/0 = 236` | `0/0/0/0/0 = 0` | `0/0/0/0/0 = 0` | **`0 / 0 / 0 / 0 / 0 = 0`** (`0` unique) | `sha256:1b30e2c7ba97...` (`52.2 MB`) |
| **`morphix-staging-postgres:16`** | `1/32/38/7/1 = 79` | `0/0/0/0/0 = 0` | `0/0/0/0/0 = 0` | **`0 / 0 / 0 / 0 / 0 = 0`** (`0` unique) | `sha256:c5928ed3292d...` (`431 MB`) |
| **`morphix-staging-valkey:8`** | `0/3/6/3/0 = 12` | `0/0/0/0/0 = 0` | `0/0/0/0/0 = 0` | **`0 / 0 / 0 / 0 / 0 = 0`** (`0` unique) | `sha256:577e5a0668a9...` (`64.0 MB`) |
| **`morphix-staging-s3:latest`** | `0/9/8/3/0 = 20` | `0/6/2/0/0 = 8` | `0/0/0/0/0 = 0` | **`0 / 0 / 0 / 0 / 0 = 0`** (`0` unique) | `sha256:815172817e44...` (`86.1 MB`) |
| **`morphix-backend:staging`** | `1/67/118/106/20 = 312` | `0/51/88/71/20 = 230` | `0/0*/29/12/0 = 41` (`+6` unfixed `libsqlite3.so.0` outside dpkg) | **`0 / 0 / 30 / 12 / 3 = 45`** (`24` unique; **100% of copied libs scanned natively via `dpkg/status.d`!**) | `sha256:5ba2c3fcb469...` (`1.32 GB`) |
| **COMBINED TOTAL (5 Images)** | **`5 CRIT / 186 HIGH = 659`** | **`0 CRIT / 57 HIGH = 238`** | **`0 CRIT / 0* HIGH (+6 SQLite) = 41`** | **`0 CRIT / 0 HIGH (scanner + copied libs) / 30 MED / 12 LOW / 3 UNK = 45` (`24` unique)** | **4 of 5 images at literal ZERO CVEs; `g10_clean_eligible=True`** |

---

## 2. Phase 3.7 SQLite & Copied-Library Resolution (Evidence-Driven)

### A. Official Debian 13 (`trixie`) Advisory Evidence (Verified `2026-12-22`)
- **Inspected Phase 3.6 Binary:** `/usr/lib/x86_64-linux-gnu/libsqlite3.so.0 -> libsqlite3.so.0.8.6` (`1,571,096 B`, `sha256:317d80bf5d592f98a71e14d2330591d6a339f631f37c5977835af748a1f26715`), Debian package `libsqlite3-0` (source `sqlite3`, `amd64`, `3.46.1-7+deb13u2`) from `python:3.11-slim@sha256:d53230ba...`.
- **`apt-cache policy libsqlite3-0` & Debian Security Tracker (`security-tracker.debian.org`):** Confirmed `Installed: 3.46.1-7+deb13u2`, `Candidate: 3.46.1-7+deb13u2` — no patched Debian 13 package exists yet. All 6 advisories (`CVE-2026-119373` FTS5 `fts5MergeRowidLists`, `CVE-2026-119374` FTS5 `fts5DoSecureDelete`, `CVE-2026-119379` session `sqlite3changeset_apply`, `CVE-2026-119586` CLI `.recover`, `CVE-2026-154739` FTS5 `NEAR` `pgsz=65536`, `CVE-2026-154740` FTS5 `fts5MergePrefixLists`) remain unfixed `<no-dsa>` (Debian Bug `#1152790`; upstream fixed in SQLite `3.54.0`–`3.55.x`).
- **Bonus Phase 3.7 Audit Finding:** Full ELF reference audit across all 13 previously copied `.so` files also caught that `libuuid.so.1` (`libuuid1` `2.41.5-0+deb13u1`, source `util-linux`, `4` unfixed HIGH CVEs: `CVE-2026-76642`, `78408`, `78409`, `78410`) was only referenced by Python's optional `_uuid` C extension (`uuid.py` cleanly falls back to pure-Python `os.urandom(16)` RFC 4122!), and that `libglib-2.0.so.0`, `libpcre2-8.so.0`, `libexpat.so.1`, `libmpdec.so.4`, and `libatomic.so.1` had **`0` binary references** across the entire container.

### B. Verified PostgreSQL-Only Distroless Build (`deploy/Dockerfile.backend`)
- Made `sqlite3` cleanly lazy in [`backend/app/database.py`](../backend/app/database.py), [`backend/app/main.py`](../backend/app/main.py) (also adding `psycopg.errors.IntegrityError` `409` handling), [`backend/media_backup.py`](../backend/media_backup.py), and [`backend/app/migrate_pg.py`](../backend/app/migrate_pg.py), **preserving 100% full SQLite support on Windows/local**.
- Omitted `libsqlite3.so.0*`, `_sqlite3*.so`, `/usr/local/lib/python3.11/sqlite3`, `libuuid.so.1*`, `_uuid*.so`, `libglib-2.0.so.0*`, `libexpat.so.1*`, SQLite-only `metadata_backup.py`, and six additional extension patterns (`_crypt*.so`, `_curses*.so`, `_dbm*.so`, `_gdbm*.so`, `_tkinter*.so`, `readline*.so`). The retained build manifest does not establish an exact file count.
- Verified **`MISSING_SO_IN_PYTHON_DYNLOAD: []`** (zero unresolved shared-library links across every shipped C extension!).
- Shipped ONLY the **3 required non-Distroless runtime libraries** WITH BOTH official `/var/lib/dpkg/status.d/<pkg>` entries (eliminating scanner blind spots!) AND `/etc/morphix/copied_libs_manifest.json`:
  1. `libffi.so.8.1.4` (`libffi8` `3.4.8-2`, `amd64`, `47,576 B`, `sha256:922024ec5a23f7de1095b1cff2f6cbfb377b5d58cd51fd0ec2e8fe35427653e2`) — **`0` CVEs**
  2. `libbz2.so.1.0.4` (`libbz2-1.0` `1.0.8-6`, `amd64`, `74,688 B`, `sha256:c630f057efedc12f848710d71f40283895591e5b4608539f387895c64e0553da`) — **`0` CRIT / `0` HIGH** (`1` unfixed MED)
  3. `liblzma.so.5.8.1` (`liblzma5` `5.8.1-1+deb13u2`, `amd64`, `198,832 B`, `sha256:7ca392e92ebb94b6f8ee094cbd5243185e4452377b94acc657f7ba8c8f9dda2c`) — **`0` CRIT / `0` HIGH** (`3` unfixed UNKNOWN)

---

## 3. Rollback Procedure & Gate 10 Verdict (`PASSED`)

- **Pre-change Rollback Snapshot:** Saved outside Git at `%TEMP%\morphix-p37-rollback\` containing exact Phase 3.6 `deploy/*` files and immutable Phase 3.6 image IDs (`sha256:e00f2ab67dcf...`, `1b30e2c7ba97`, `c5928ed3292d`, `577e5a0668a9`, `815172817e44`).
- **Non-Destructive Rollback Steps:** Run `.\stop-staging.ps1`, restore `deploy/*` from `%TEMP%\morphix-p37-rollback\`, rebuild `backend-1` via `docker compose -p morphix-staging build backend-1`, and start via `.\start-staging.ps1`. Persistent PostgreSQL and S3 volumes are untouched.
- **Gate 10 Verdict (`PASSED`):** With `0` CRITICAL CVEs, `0` HIGH CVEs across BOTH Trivy's 5-image scan AND all 3 copied runtime libraries (now scanned natively via `/var/lib/dpkg/status.d/` and SHA-256 reconciled against `docs/STAGING_SBOM.json` `353` components), `0` unresolved dynamic links, `0` app/dependency CVEs, zero ignore rules, zero owner exceptions, and full live 7-service staging + recovery + hybrid GPU + 27-step local Edge E2E verification, **Gate 10 (`G10_CONTAINER_VULN_SCAN`) is genuinely `PASSED`** (`container_scan_clean_verified=true`).
