# Morphix AI — Local Security Audit Report (Phase 2.9)

**Date:** 2026-12-19
**Scope:** Controlled local static review, automated security regression suite (`test_foundation.py`, `test_resilience.py`, `test_phase27_extended.py`, `test_phase29.py`), live `pip-audit` + `npm audit`, and live Edge two-session isolation check.
**Non-Claim:** No external third-party penetration test has been performed. Do not treat local automated testing as an independent security audit.

## Verified Controls by Threat Class

| Threat Class | Control Implemented | Verification |
|---|---|---|
| SQL Injection | 100% parameterized queries (`?`); internal-constant table selection; repository layer (`backend/app/repositories/`) | `test_security_headers_sqli_xss_and_public_profile` |
| XSS | JSON API responses with `X-Content-Type-Options: nosniff`, strict API CSP (`default-src 'none'`), React JSX escaping, SPA CSP in `deploy/nginx.conf` | `test_security_headers_sqli_xss_and_public_profile` |
| CSRF | `X-CSRF-Token` verified with `secrets.compare_digest` on all cookie-backed mutations; `SameSite=strict` default; exact `Origin` check | `test_cookie_session_and_csrf_protection` |
| SSRF | Zero outbound URL fetches in backend; PyAV demuxer sets `protocol_whitelist=pipe`, `enable_drefs=0`; frontend restricts API target to loopback HTTP or explicit HTTPS | `media_service.py`, `src/api/client.js` |
| Path Traversal & Symlinks | UUID-only storage filenames; `resolve()` + `lstat()` non-symlink/non-reparse-point checks on storage, DB, WAL/SHM, and models (`LocalStorageBackend`) | `test_storage_backend_abstraction_and_traversal_protection`, `test_foundation.py` |
| BOLA / Cross-Workspace Access | Server-side SHA-256 `owner`, composite FKs `UNIQUE(id, owner)`, `WHERE owner=?` returning `404` across workspaces | `test_anonymous_session_lifecycle_and_strict_mode`, Edge 2-session E2E |
| Session Fixation / Arbitrary Public Keys | Public profile enforces `strict_sessions=True` at startup; only server-issued 256-bit keys from `POST /api/v1/session` accepted; immediate revocation & suspension | `test_public_profile_strict_sessions_and_health_minimization`, `test_operator_abuse_triage_and_workspace_suspension` |
| Oversized / Malformed Uploads & Decompression Bombs | 64 KiB JSON body cap (header + streaming + 30 s timeout), 2 concurrent upload slots, `LimitedParser` byte ceiling, Pillow static/40 MP check, PyAV decode + 33.55 MP / 240 FPS / 120k frame / duration cap | `test_foundation.py`, `test_workspace_quotas_and_duration_limit` |
| Resource Exhaustion & Shared Abuse | Sliding-window rate limiting (`429` + `Retry-After`), fail-closed `RedisRateLimiter` (`503` on outage), per-workspace storage/project/media/active-job quotas | `test_rate_limiting_and_retry_after`, `test_redis_rate_limiter_sliding_window_and_fail_closed` |
| Information Disclosure | `Cache-Control: no-store`, redacted JSON logs (no raw keys/media/embeddings), allowlisted diagnostics, public `/health` minimization, `/system/capabilities` blocked (`403`) in public mode | `test_safe_system_summary`, `test_public_profile_strict_sessions_and_health_minimization` |
| Public AI Licensing Bypass | Fail-closed `public_release_eligibility()` blocks public AI (`503`) even when `MORPHIX_PUBLIC_AI_ENABLED=true` while any required model has `public_eligible=false` | `test_model_public_release_eligibility_fails_closed` |

## Findings & Remediations (Phase 2.9)

| ID | Severity | Finding | Remediation | Status |
|---|---|---|---|---|
| SEC-29-01 | High | `MORPHIX_PUBLIC_AI_ENABLED=true` alone could enable public AI even if manifest weights lacked cleared licensing | Added fail-closed `public_release_eligibility()` check inside `require_ai_enabled()` and `health.py` | **Fixed & Verified** |
| SEC-29-02 | Medium | Public mode allowed `strict_sessions=False` (client-generated workspace keys) | Enforced `strict_sessions=True` in `Settings.restrict()` when `deployment_profile="public"` | **Fixed & Verified** |
| SEC-29-03 | Medium | `/health` and `/system/capabilities` exposed internal CPU/GPU/provider/disk inventory in public mode | Minimized `/health` output and returned `403` on `/system/capabilities` when `deployment_profile="public"` | **Fixed & Verified** |
| SEC-29-04 | Medium | Duplicate `opencv-contrib-python` + `opencv-python-headless` shared `cv2` namespace | Rebuilt clean single-OpenCV environment (`opencv-contrib-python` only) | **Fixed & Verified** |
| SEC-29-05 | Residual | Untrusted media codecs (`libx264`/FFmpeg/Pillow) run native C code | Mitigated with strict headers/limits; public hosts should isolate decode/render workers in sandboxes | **Documented** |
| SEC-29-06 | Residual | No independent external penetration test conducted yet | Mandatory gate in `docs/RELEASE_CHECKLIST.md`; external test scope defined in `docs/EXTERNAL_SECURITY_TEST_SCOPE.md` | **Open Gate** |

## Findings & Remediations (Phase 3.1)

| ID | Severity | Finding | Remediation | Status |
|---|---|---|---|---|
| SEC-31-01 | High | Bare non-empty `MORPHIX_PUBLIC_RELEASE_AUTHORIZATION` string could satisfy owner-approval gate without proving awareness of exact model checksums | Replaced with digest-bound `verify_release_authorization()` requiring JSON/file with `approved_by`, valid ISO `approved_at`, exact `manifest_sha256`, and exact per-model SHA-256 checksums (`test_phase31.py`) | **Fixed & Verified** |
| SEC-31-02 | Medium | Stale worker could race with lease reclamation or last-moment consent/session revocation during output publication | Added monotonic `worker_lease_fences` + `published_outputs` (Schema 31) and `WorkerLeaseGuard.publish_staged_output()` inside `BEGIN IMMEDIATE` (`test_phase31.py`) | **Fixed & Verified** |
| SEC-31-03 | Low | Operational API telemetry must not leak into public health endpoints | Added privacy-preserving `OperationalMetrics` exposed strictly on local-only `/api/v1/system/capabilities` (returns `403` in `public` mode; `test_phase31.py`) | **Fixed & Verified** |
