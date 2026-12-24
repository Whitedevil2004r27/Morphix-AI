# Morphix AI — Distributed Redis Rate Limiting (Phase 3.0)

**Status:**
- **Implemented & Unit-Tested:** `RedisRateLimiter` in `backend/app/services/abuse_service.py` uses an atomic Lua sorted-set sliding-window script (`ZREMRANGEBYSCORE`, `ZCARD`, `ZRANGE`, `ZADD`, `PEXPIRE`) with a **fail-closed `503`** outage policy (`MORPHIX_RATE_LIMIT_FAIL_CLOSED=true`).
- **Pending Live Server Execution:** `redis-server` / Valkey and Docker are not installed on the Windows development host; unit tests verify sliding-window semantics and fail-closed outage handling via mock/fault-injected clients (`test_redis_rate_limiter_sliding_window_and_fail_closed`).

## Protected Buckets

| Bucket | Principal | Default Local Limit | Recommended Public Limit |
|---|---|---:|---:|
| `global` | Client IP (trusted proxy aware) | 600 / min | 120 / min |
| `session_create` | Client IP | 60 / min | 10 / min |
| `upload` | Workspace SHA-256 `owner` | 60 / min | 10 / min |
| `jobs` | Workspace SHA-256 `owner` | 60 / min | 6 / min |
| `abuse_report` | Client IP | 10 / min | 10 / min |

## Configuration & Security Rules

- Keep Redis bound to a private internal network ONLY (`deploy/docker-compose.yml` `internal: true`), never exposed to the internet.
- Require `redis` Python package (`pip install redis`) only in multi-process staging/production environments.
- Never set `MORPHIX_RATE_LIMIT_FAIL_CLOSED=false` in public deployments; silently disabling abuse limits during a Redis outage exposes GPU workers to exhaustion.
- Valkey 7/8 is protocol-compatible with `ZREMRANGEBYSCORE`/`ZADD`/`PEXPIRE` Lua scripts; verify against a live Valkey instance before production cutover.
