# Morphix AI — Anonymous Workspace Session Architecture

Morphix AI provides private, isolated editing workspaces **without login, registration, passwords, OAuth, or user accounts**.

## Threat Model & Core Mechanism

- Every anonymous workspace is authorized by a **256-bit cryptographically random key** (64 lowercase hex characters, generated via `secrets.token_hex(32)` on the server or `crypto.getRandomValues` in local browser mode).
- The server **never stores the raw workspace key**. It stores only `owner = sha256(workspace_key)` in SQLite.
- Every project, media file, detection job, face track, generation job, export, consent record, and retention preference is scoped by `owner` and enforced on the server via foreign keys (`UNIQUE(id, owner)`) and `WHERE owner=?` predicates.
- Predictable or leaked UUIDs cannot authorize access across workspaces: requesting another workspace's project, media, job, or export returns `404`.

## Session Lifecycle (`workspaces` table — Schema 29)

| Endpoint | Purpose |
|---|---|
| `POST /api/v1/session` | Issues a new 256-bit anonymous `workspace_key`, `workspace_id` (SHA-256 hash), `csrf_token`, `created_at`, and `expires_at`. Optionally sets an `HttpOnly`, `SameSite`, `Secure` cookie when `MORPHIX_SESSION_COOKIE_ENABLED=true`. |
| `GET /api/v1/session` | Returns active session metadata (never returns the raw key). |
| `DELETE /api/v1/session` | Revokes the session immediately. With `{"delete_data": true, "confirm": "DELETE"}`, erases owned projects, media, and retention records and sweeps files (blocked with `409` if jobs are active). |

### Modes

- **Local mode (`MORPHIX_STRICT_SESSIONS=false`, default):** Existing local clients sending a random 64-hex `X-Workspace-Key` are auto-registered in `workspaces` on first use so local workflows and tests work seamlessly. Once registered, expiration and revocation are enforced.
- **Strict mode (`MORPHIX_STRICT_SESSIONS=true`, mandatory when `MORPHIX_DEPLOYMENT_PROFILE=public`):** Only server-issued, unexpired, non-revoked, non-suspended sessions from `POST /api/v1/session` are accepted. Client-generated keys are rejected (`401`). Operator suspension (`workspace_suspensions` table, Schema 30) immediately blocks all access (`403`).
- **Cookie + CSRF mode (`MORPHIX_SESSION_COOKIE_ENABLED=true`):** `POST /api/v1/session` sets an `HttpOnly` cookie scoped to `/api/v1` (with `Secure=true` mandatory in `public` deployment profile and `SameSite=strict` by default). All state-changing methods (`POST`, `PUT`, `PATCH`, `DELETE`) authenticated by cookie require a matching `X-CSRF-Token` header verified with `secrets.compare_digest`.

## Sliding Expiration & Cleanup

- Default TTL: `MORPHIX_SESSION_TTL_HOURS=168` (7 days, configurable 1–8760).
- Active use extends `expires_at` (throttled to at most one write per 60 seconds per workspace to keep read paths lock-free).
- On startup, during the 5-minute background janitor, or via `python -m app.admin purge-expired`, expired or revoked workspaces with no active jobs have their server projects, media, and outputs permanently purged.

## User Expectations & Recovery Boundaries

- **Browser refresh:** Projects and media remain accessible as long as browser storage retains the workspace key (or valid session cookie) and the session has not expired.
- **Clearing browser data / switching devices:** Permanently removes access to the anonymous workspace from that browser. Morphix AI does **not** promise cross-device recovery because no account or identity is collected. Users should download exported MP4s and back up files locally.
