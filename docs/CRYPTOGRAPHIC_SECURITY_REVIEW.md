# Morphix AI — Cryptographic Security Review (Phase 3.4)

**Audit Date:** 2026-12-21
**Reviewed Modules:**
- `backend/app/engine/interfaces.py` (Ed25519 signing & verification)
- `backend/app/engine/models.py` (Multi-key Ed25519 release authorization keyring & revocation)
- `backend/media_backup.py` (`MXBK02` AES-256-GCM + scrypt backup archive encryption & `MXBK01` controlled migration)
- `backend/distributed_backup.py` (Distributed PostgreSQL + S3 encrypted backups)

---

## 1. Phase 3.3 Custom Cryptography Findings & Remediation

Phase 3.3 implemented custom pure-Python RFC 8032 Ed25519 arithmetic (`interfaces.py`) and a custom stdlib HMAC-SHA256-CTR + Encrypt-then-MAC (`MXBK01`) stream cipher (`media_backup.py`) to avoid adding dependencies. **Phase 3.4 audit verdict:** custom cryptographic primitives carry avoidable side-channel, edge-case encoding, and maintenance risk and should not be retained in a security-critical release gate or encrypted media backup tool.

**Remediation Completed (Phase 3.4):**
- Adopted audited **PyCA `cryptography==51.0.1`** (dual-licensed `Apache-2.0 OR BSD-3-Clause`, Rust/OpenSSL backend, zero transitive bloat since `cffi==2.1.1` & `pycparser==3.12` were already installed, live `pip-audit` = **0 vulnerabilities**).
- Replaced all custom Ed25519 arithmetic with `cryptography.hazmat.primitives.asymmetric.ed25519` (`Ed25519PrivateKey` / `Ed25519PublicKey`), adding strict key-length/hex validation, multi-key rotation (`MORPHIX_RELEASE_AUTHORIZATION_PUBKEYS`), and immediate key revocation (`MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS`).
- Replaced default `MXBK01` with **`MXBK02`** (`AES-256-GCM` AEAD via `AESGCM` + memory-hard `scrypt` KDF + authenticated JSON AAD header + strict header/KDF/size resource-exhaustion bounds).

---

## 2. `MXBK02` Authenticated Archive Specification

| Component | Specification | Security Purpose |
|---|---|---|
| **Magic / Version** | `MXBK02` (`6` bytes) | Explicit format versioning; unknown versions (`MXBK99`, etc.) fail closed |
| **Header Length** | 4-byte big-endian `uint32` (`<= 65,536` bytes) | Prevents malformed header memory exhaustion |
| **Authenticated Header (AAD)** | Canonical UTF-8 JSON (`format`, `aead`, `kdf`, `kdf_n`, `kdf_r`, `kdf_p`, `salt_hex`, `nonce_hex`, `key_id`, `created_at`, `meta`) | Bound into GCM AAD (`magic \|\| hdr_len \|\| header_bytes`); any 1-bit metadata edit causes `InvalidTag` |
| **KDF** | `scrypt(N=32768, r=8, p=1)` (~32 MiB RAM), 16-byte CSPRNG salt | Memory-hard resistance against GPU brute-force; enforces `2^14 <= N <= 2^18`, power-of-two, `1 <= r <= 32`, `1 <= p <= 8` to prevent malicious-header KDF OOM DoS |
| **AEAD Cipher** | `AES-256-GCM`, 12-byte CSPRNG nonce (`secrets.token_bytes(12)`), 128-bit GCM auth tag | Industry-standard NIST-standardized AEAD; fresh unique salt & nonce per archive |
| **Archive Size Bound** | `MAX_ARCHIVE_BYTES = 2 GiB` (overridable in tests) | Protects restore workers from unbounded memory allocation |

---

## 3. Controlled Migration From Legacy `MXBK01`

Existing Phase 3.3 `MXBK01` archives are **never silently discarded**:
- `decrypt_archive_bytes()` and `verify_media_backup()` / `restore_media_backup()` remain backward-compatible with authenticated `MXBK01` archives.
- Operators upgrade legacy `MXBK01` archives to `MXBK02` (or rotate passphrases & `key_id` on `MXBK02` archives) via:
  ```powershell
  .\backend\.venv\Scripts\python.exe backend\media_backup.py migrate `
    --source old.mxbk --output new_v2.mxbk `
    --old-passphrase-env OLD_PW --new-passphrase-env NEW_PW --key-id k2
  ```

---

## 4. Cryptographic Test Coverage Verified (`test_phase33.py` & `test_phase34.py`)

- RFC 8032 Section 7.1 Test Vector #1 exact key/signature verification & bit-flip rejection
- Invalid Ed25519 signatures, malformed key lengths, invalid curve points (`0xff*32`), non-bytes inputs, malformed hex encodings
- Multi-key Ed25519 rotation (`MORPHIX_RELEASE_AUTHORIZATION_PUBKEYS`) & immediate `key_id` revocation (`MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS`)
- `MXBK02` unique random salts/nonces, wrong passphrases, truncated archives, unsupported versions (`MXBK99`), 1-bit ciphertext tampering, 1-bit authenticated AAD header tampering, malicious `scrypt N=2^24` OOM DoS header rejection, `max_bytes` bound rejection, and `MXBK01 -> MXBK02` migration + passphrase rotation.
- **Public AI remains disabled (`MORPHIX_PUBLIC_AI_ENABLED=false`) throughout.**
