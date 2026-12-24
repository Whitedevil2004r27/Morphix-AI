# Morphix AI — Private Object Storage Architecture (Phase 3.1)

**Status:**
- **`LocalStorageBackend` (Operational & Benchmarked):** Verified UUID-only paths, symlink/reparse-point guards, atomic `os.replace()` publication; re-benchmarked in Phase 3.1 at **`1,303.3 MiB/s` median write** and **`387.0 MiB/s` median read** (8 MiB synthetic blobs, 5 iterations on local NVMe; Phase 3.0 baseline: `1,065.3` W / `291.9` R MiB/s).
- **`S3StorageBackend` (Provider-Compatible Adapter Ready, Live Bucket Pending):** Upgraded in Phase 3.1 (`backend/app/services/storage_backend.py`) so `MORPHIX_S3_ACL` defaults to `None` (required for AWS S3 BucketOwnerEnforced and Cloudflare R2; optional `"private"` for legacy ACL buckets), configurable `MORPHIX_S3_SSE` (`"AES256"` / `"aws:kms"` / `None`), and `download_to_file()`. Unit-tested with injectable client (`test_phase31.py`); live MinIO/S3 integration tests await staging infrastructure approval (`docs/INFRASTRUCTURE_INSTALLATION.md`).

## Mandatory Private Bucket Controls

1. **Block all public access:** Enable `BlockPublicAcls`, `IgnorePublicAcls`, `BlockPublicPolicy`, and `RestrictPublicBuckets`.
2. **Server-side credentials only:** Never expose S3 keys or bucket credentials to the React frontend.
3. **Authorization & Revocation:** Prefer server-proxied streaming (`GET /api/v1/media/{id}?content=true`, `GET /api/v1/jobs/{id}/output`, `GET /api/v1/exports/{id}/download`) so consent revocation, workspace suspension, and session revocation take effect immediately. If short-lived presigned URLs (e.g., 60 s TTL) are ever adopted at scale, document that an already-issued URL remains valid until expiry unless the underlying object is deleted immediately upon revocation.
4. **Lifecycle TTL:** Configure S3 bucket expiration rules matching `MORPHIX_RETENTION_HOURS` (24–72 h in public mode) as a defense-in-depth safety net behind the maintenance worker sweeper.
