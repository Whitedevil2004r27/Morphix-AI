"""Fail-closed API-level private staging authorization (Edge Secret + Cloudflare Access JWT).

Prevents direct-origin bypass against hosted control-plane origins (e.g., *.onrender.com)
when the frontend is gated behind Cloudflare Access. Uses only Python stdlib plus PyCA
`cryptography` (already pinned in `backend/requirements-control-plane.txt`) — zero extra
runtime dependencies.
"""

from __future__ import annotations

import base64
import hmac
import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa


def _b64url_decode(segment: str) -> bytes:
    if not segment or any(ch.isspace() for ch in segment):
        raise ValueError("Invalid base64url segment")
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _jwk_to_rsa_public_key(jwk: dict) -> rsa.RSAPublicKey:
    if jwk.get("kty") != "RSA":
        raise ValueError("Unsupported JWK key type")
    n_bytes = _b64url_decode(str(jwk["n"]))
    e_bytes = _b64url_decode(str(jwk["e"]))
    n_int = int.from_bytes(n_bytes, "big")
    e_int = int.from_bytes(e_bytes, "big")
    if n_int <= 0 or e_int <= 1:
        raise ValueError("Invalid RSA JWK parameters")
    return rsa.RSAPublicNumbers(e_int, n_int).public_key()


def _parse_jwks(raw: str) -> dict[str, rsa.RSAPublicKey]:
    payload = json.loads(raw)
    keys = payload.get("keys")
    if not isinstance(keys, list):
        raise ValueError("JWKS payload missing 'keys' list")
    out: dict[str, rsa.RSAPublicKey] = {}
    for item in keys:
        if not isinstance(item, dict):
            continue
        kid = item.get("kid")
        if not isinstance(kid, str) or not kid:
            continue
        if item.get("kty") != "RSA":
            continue
        try:
            out[kid] = _jwk_to_rsa_public_key(item)
        except Exception:
            continue
    if not out:
        raise ValueError("No usable RSA public keys found in JWKS")
    return out


@dataclass(frozen=True)
class StagingAuthResult:
    ok: bool
    status_code: int = 200
    message: str = ""
    subject: str | None = None


class StagingAuthVerifier:
    """Enforces private staging API authorization in `edge_secret`, `cloudflare_access`, or `both` mode."""

    _JWKS_TTL_SECONDS = 3600.0
    _JWKS_REFRESH_COOLDOWN_SECONDS = 60.0
    _CLOCK_LEEWAY_SECONDS = 30.0

    def __init__(self, cfg):
        self._mode = cfg.staging_auth_mode
        self._edge_secret = cfg.staging_edge_secret or ""
        self._team_domain = (cfg.cf_access_team_domain or "").strip().lower()
        self._aud = (cfg.cf_access_aud or "").strip()
        self._allowed_emails = frozenset(e.strip().lower() for e in cfg.cf_access_allowed_emails if e.strip())
        self._static_jwks_json = cfg.cf_access_jwks_json
        self._lock = threading.Lock()
        self._jwks: dict[str, rsa.RSAPublicKey] = {}
        self._jwks_loaded_at = 0.0
        self._last_refresh_attempt = 0.0
        if self._static_jwks_json:
            self._jwks = _parse_jwks(self._static_jwks_json)
            self._jwks_loaded_at = time.monotonic()

    @property
    def enabled(self) -> bool:
        return self._mode != "off"

    def _fetch_remote_jwks(self) -> dict[str, rsa.RSAPublicKey]:
        url = f"https://{self._team_domain}/cdn-cgi/access/certs"
        req = urllib.request.Request(
            url,
            headers={"Accept": "application/json", "User-Agent": "MorphixControlPlane/1.0"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            if getattr(resp, "status", 200) != 200:
                raise ValueError(f"Unexpected JWKS HTTP status: {getattr(resp, 'status', 'unknown')}")
            raw = resp.read(262144).decode("utf-8")
        return _parse_jwks(raw)

    def _get_public_key(self, kid: str) -> rsa.RSAPublicKey | None:
        now = time.monotonic()
        with self._lock:
            if self._static_jwks_json:
                return self._jwks.get(kid)
            stale = (not self._jwks) or (now - self._jwks_loaded_at > self._JWKS_TTL_SECONDS)
            if not stale and kid in self._jwks:
                return self._jwks[kid]
            if not stale and (now - self._last_refresh_attempt < self._JWKS_REFRESH_COOLDOWN_SECONDS):
                return self._jwks.get(kid)
            self._last_refresh_attempt = now
        # Fetch outside lock to avoid blocking concurrent requests on network I/O.
        try:
            fresh = self._fetch_remote_jwks()
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            with self._lock:
                return self._jwks.get(kid)
        with self._lock:
            self._jwks = fresh
            self._jwks_loaded_at = time.monotonic()
            return self._jwks.get(kid)

    def _verify_edge_secret(self, request) -> StagingAuthResult:
        values = request.headers.getlist("x-morphix-edge-secret")
        if not values:
            return StagingAuthResult(False, 401, "Private staging authorization required.")
        if len(values) > 1:
            return StagingAuthResult(False, 403, "Invalid staging authorization headers.")
        supplied = values[0]
        if not supplied or not hmac.compare_digest(supplied, self._edge_secret):
            return StagingAuthResult(False, 403, "Private staging authorization rejected.")
        return StagingAuthResult(True)

    def _extract_cf_jwt(self, request) -> tuple[str | None, bool]:
        header_vals = request.headers.getlist("cf-access-jwt-assertion")
        if len(header_vals) > 1:
            return None, True
        if len(header_vals) == 1 and header_vals[0].strip():
            return header_vals[0].strip(), False
        cookie_val = request.cookies.get("CF_Authorization")
        if cookie_val and cookie_val.strip():
            return cookie_val.strip(), False
        return None, False

    def _verify_cf_access_jwt(self, request) -> StagingAuthResult:
        token, duplicate = self._extract_cf_jwt(request)
        if duplicate:
            return StagingAuthResult(False, 403, "Invalid Cloudflare Access assertion headers.")
        if not token:
            return StagingAuthResult(False, 401, "Cloudflare Access authentication required.")

        parts = token.split(".")
        if len(parts) != 3:
            return StagingAuthResult(False, 401, "Invalid Cloudflare Access token.")
        h_b64, p_b64, s_b64 = parts
        try:
            header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
            claims = json.loads(_b64url_decode(p_b64).decode("utf-8"))
            signature = _b64url_decode(s_b64)
        except Exception:
            return StagingAuthResult(False, 401, "Malformed Cloudflare Access token.")

        if not isinstance(header, dict) or not isinstance(claims, dict):
            return StagingAuthResult(False, 401, "Invalid Cloudflare Access token structure.")
        if header.get("alg") != "RS256":
            return StagingAuthResult(False, 401, "Unsupported Cloudflare Access token algorithm.")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            return StagingAuthResult(False, 401, "Missing Cloudflare Access key identifier.")

        pub = self._get_public_key(kid)
        if pub is None:
            return StagingAuthResult(False, 401, "Unable to verify Cloudflare Access signing key.")

        signing_input = f"{h_b64}.{p_b64}".encode("ascii")
        try:
            pub.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
        except InvalidSignature:
            return StagingAuthResult(False, 401, "Invalid Cloudflare Access token signature.")

        now = time.time()
        exp = claims.get("exp")
        if not isinstance(exp, (int, float)) or exp <= now - self._CLOCK_LEEWAY_SECONDS:
            return StagingAuthResult(False, 401, "Cloudflare Access token expired.")
        nbf = claims.get("nbf")
        if nbf is not None and (not isinstance(nbf, (int, float)) or nbf > now + self._CLOCK_LEEWAY_SECONDS):
            return StagingAuthResult(False, 401, "Cloudflare Access token not yet valid.")

        expected_iss = f"https://{self._team_domain}"
        iss = str(claims.get("iss") or "").rstrip("/")
        if not hmac.compare_digest(iss, expected_iss):
            return StagingAuthResult(False, 401, "Invalid Cloudflare Access token issuer.")

        aud_claim = claims.get("aud")
        aud_list = [aud_claim] if isinstance(aud_claim, str) else list(aud_claim) if isinstance(aud_claim, list) else []
        if not any(isinstance(a, str) and hmac.compare_digest(a, self._aud) for a in aud_list):
            return StagingAuthResult(False, 401, "Invalid Cloudflare Access token audience.")

        raw_email = claims.get("email")
        email = raw_email.strip().lower() if isinstance(raw_email, str) else ""
        if not email or email not in self._allowed_emails:
            return StagingAuthResult(False, 403, "Authenticated identity is not authorized for this staging environment.")

        subject = str(claims.get("sub") or email or "")
        return StagingAuthResult(True, subject=subject or None)

    def verify_request(self, request) -> StagingAuthResult:
        if self._mode == "off":
            return StagingAuthResult(True)
        if self._mode in ("edge_secret", "both"):
            edge_res = self._verify_edge_secret(request)
            if not edge_res.ok:
                return edge_res
        if self._mode in ("cloudflare_access", "both"):
            cf_res = self._verify_cf_access_jwt(request)
            if not cf_res.ok:
                return cf_res
            return cf_res
        return StagingAuthResult(True)
