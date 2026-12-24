# Morphix AI — Environment Setup Guide (Local, Staging, Production)

Three strictly separated environments keep local research media isolated from hosted services and ensure production remains fail-closed until all release gates pass.

---

## 1. Environment Matrix

| Setting | Local (`local`) | Private Staging (`staging`) | Future Production (`production`) |
| --- | --- | --- | --- |
| **Config Template** | `.env.example` + `backend/.env.example` | [`.env.staging.example`](.env.staging.example) | [`.env.production.example`](.env.production.example) |
| **`MORPHIX_DEPLOYMENT_PROFILE`** | `local` | `public` | `public` |
| **Database** | SQLite 34 tables (Schema 31) | Neon PostgreSQL 16 (32 tables, TLS) | Managed PostgreSQL 16+ (32 tables, TLS) |
| **Rate Limiter** | In-memory (`memory`) | Upstash Redis (`redis`, fail-closed) | Dedicated Valkey/Redis (`redis`, fail-closed) |
| **Storage Backend** | Local private dir (`%LOCALAPPDATA%\MorphixAI\storage`) | `local` (ephemeral, AI disabled) | Private S3 (`s3`, zero public URLs) |
| **Sessions** | `strict_sessions=false` | `strict_sessions=true`, `Secure`, `SameSite=strict` | `strict_sessions=true`, `Secure`, `SameSite=strict` |
| **AI Inference** | Enabled locally (RTX 2050 DirectML) | **DISABLED** (`MORPHIX_PUBLIC_AI_ENABLED=false`) | **DISABLED / BLOCKED** (`G01`–`G14` required) |
| **API Docs (`/docs`, `/openapi.json`)** | Enabled on loopback | **Disabled** (auto-hidden in `public` profile) | **Disabled** |

---

## 2. Local Windows Environment (Verified)

```powershell
# 1. Verify hardware, Python 3.11, Node 24, dependencies, and 5 model checksums
.\check-system.ps1

# 2. Start local Studio (127.0.0.1:5174 frontend + 127.0.0.1:8000 backend)
.\start-morphix.ps1

# 3. Stop cleanly (waits for active jobs)
.\stop-morphix.ps1
```

**Local storage invariant:** Keep `MORPHIX_STORAGE` outside the repository checkout (default: `%LOCALAPPDATA%\MorphixAI\storage`). Never copy private media, `.sqlite3` files, or `.onnx`/`.task` weights into the repo or cloud.

---

## 3. Private Staging Environment Setup (Proposed — Requires Approval)

### 3.1 PostgreSQL Migrations & Least-Privilege Roles (Neon)
1. Provision a free Neon PostgreSQL 16 database (`morphix`).
2. Create **two separate roles**:
   - `morphix_migrator` — schema owner, used **only** during migrations and backups.
   - `morphix_app` — runtime role with `SELECT, INSERT, UPDATE, DELETE` only (no DDL / superuser).
3. Apply Schema 31 DDL once via migrator role:
   ```powershell
   psql "postgresql://morphix_migrator:<PASS>@<NEON_HOST>/morphix?sslmode=verify-full" -f backend/app/models/postgres_schema.sql
   ```
   (When using Docker Compose locally, `deploy/postgres-init-roles.sh` handles safe escaped creation of `morphix_app`.)
4. Set `MORPHIX_DATABASE_URL` in Render's secret environment panel using `morphix_app` with `sslmode=verify-full`.

### 3.2 Encrypted Backup & Restore Verification (`MXBK02`)
Morphix includes `backend/distributed_backup.py` (AES-256-GCM + scrypt with post-restore revocation tombstones):
- Store backup passphrases **out-of-band** (never in Git or container images).
- Run scheduled encrypted dumps against the staging database using a least-privilege backup job and test restores into an isolated database before relying on backups.
- For local SQLite backups, use `backend/media_backup.py`.

### 3.3 Secret & Variable Rules
- **NEVER** commit `.env`, `.env.local`, `.env.staging`, or `.env.production` (all ignored by `.gitignore`).
- **Frontend variables (`VITE_*`) are public in the JS bundle.** Only put `VITE_API_BASE_URL` in frontend builds — never database URLs, Redis tokens, S3 keys, or signing keys.
- **CORS & Cookies:**
  - Set `MORPHIX_ORIGINS` to the exact HTTPS staging origin (no wildcards).
  - Set `MORPHIX_ALLOWED_HOSTS` to exact hostnames.
  - Pin `MORPHIX_TRUSTED_PROXIES` strictly to your edge reverse-proxy IP/CIDR.
  - Note: If frontend (`*.pages.dev`) and backend (`*.onrender.com`) are on different parent sites, route `/api/v1/*` via a same-origin proxy (Pages Function / custom domain) **or** set `MORPHIX_SESSION_COOKIE_ENABLED=false` (header-only `X-Workspace-Key` + `X-CSRF-Token`) so `SameSite=Strict` does not drop cookies.

---

## 4. Docker Staging Stack (Local Verification — Already Verified in Repo)

```powershell
.\check-staging.ps1
.\start-staging.ps1
.\stop-staging.ps1
```

Uses `deploy/docker-compose.yml` (`@sha256`-pinned, non-root, `read_only: true`, PG 16 TLS, Valkey `--requirepass`, VersityGW private S3, Nginx edge pinned to `172.28.0.10`, `0` CRITICAL/HIGH CVEs).

---

## 5. GitHub Repository Secrets (To Configure Only After Approval)

Keep secrets scoped to **GitHub Environment `staging`** with required manual reviewer approval:
- `CLOUDFLARE_API_TOKEN` / `CLOUDFLARE_ACCOUNT_ID` (Pages deploy only)
- `RENDER_DEPLOY_HOOK_URL` (backend redeploy trigger only)
- `STAGING_API_HEALTH_URL` (smoke test verification)

Never store database passwords, Ed25519 signing private keys, or AI model weights in GitHub Actions.
