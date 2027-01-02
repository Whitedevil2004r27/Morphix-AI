import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

VERSION = "1.0.0"
EDITION = "Local Research Preview"

BASE = Path(__file__).resolve().parents[1]
LOCAL = Path(os.getenv("LOCALAPPDATA", str(Path.home() / ".local/share")))


def _valid_staging_postgres_url(value: str | None) -> bool:
    """Check the private staging connection contract without opening a socket."""
    if not value or not value.startswith(("postgresql://", "postgres://")):
        return False
    if any(c.isspace() or ord(c) < 32 for c in value) or "#" in value:
        return False
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        return False
    # Keep the role, host and database in the URI authority/path. In particular,
    # do not allow query parameters to override them or repeat TLS options.
    options = url.query.split("&")
    required = {"sslmode=verify-full", "sslrootcert=system"}
    return (
        url.username == "morphix_app"
        and url.netloc.count("@") == 1
        and port != 0
        and re.fullmatch(r"[a-z0-9-]+-pooler(?:\.[a-z0-9-]+)+", url.hostname or "") is not None
        and re.fullmatch(r"/[A-Za-z0-9_.-]+", url.path) is not None
        and len(options) == len(set(options))
        and required <= set(options) <= required | {"channel_binding=require"}
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE / ".env", env_prefix="MORPHIX_", extra="ignore", hide_input_in_errors=True
    )
    deployment_profile: Literal["local", "public"] = "local"
    storage: Path = LOCAL / "MorphixAI" / "storage"
    origins: list[str] = [
        f"http://{h}:{p}" for h in ("127.0.0.1", "localhost") for p in (5173, 5174, 4173, 8000)
    ]
    allowed_hosts: list[str] = ["127.0.0.1", "localhost", "[::1]"]
    trusted_proxies: list[str] = []

    retention_hours: int = Field(168, ge=1, le=8760)
    session_ttl_hours: int = Field(168, ge=1, le=8760)
    strict_sessions: bool = False
    session_cookie_enabled: bool = False
    session_cookie_name: str = "morphix_ws"
    session_cookie_secure: bool = False
    session_cookie_samesite: Literal["lax", "strict"] = "strict"

    video_limit: int = Field(500 * 1024**2, ge=1, le=500 * 1024**2)
    reference_limit: int = Field(20 * 1024**2, ge=1, le=20 * 1024**2)
    max_video_duration_seconds: int = Field(7200, ge=1, le=7200)

    workspace_storage_quota_bytes: int = Field(2 * 1024**3, ge=0)
    workspace_max_projects: int = Field(100, ge=0)
    workspace_max_media: int = Field(200, ge=0)
    workspace_max_active_jobs: int = Field(2, ge=1, le=16)

    rate_limit_enabled: bool = True
    rate_limit_backend: Literal["memory", "redis"] = "memory"
    redis_url: str | None = None
    rate_limit_fail_closed: bool = True
    rate_limit_requests_per_min: int = Field(600, ge=0)
    rate_limit_uploads_per_min: int = Field(60, ge=0)
    rate_limit_jobs_per_min: int = Field(60, ge=0)
    rate_limit_sessions_per_min: int = Field(60, ge=0)

    # Opt in only on the hosted Neon runtime. Studio and migration tools stay independent.
    require_postgres: bool = False
    database_url: str | None = Field(default=None, repr=False)
    db_pool_min_size: int = Field(1, ge=0, le=20)
    db_pool_max_size: int = Field(10, ge=1, le=100)
    db_connect_timeout_seconds: int = Field(15, ge=2, le=60)
    db_statement_timeout_ms: int = Field(10000, ge=1000, le=120000)
    db_prepare_threshold: int | None = Field(None, ge=0, le=100)

    # API-level private staging authorization (defense-in-depth beyond Cloudflare Access / CORS)
    staging_auth_mode: Literal["off", "edge_secret", "cloudflare_access", "both"] = "off"
    staging_edge_secret: str | None = None
    cf_access_team_domain: str | None = None
    cf_access_aud: str | None = None
    cf_access_jwks_json: str | None = None
    cf_access_allowed_emails: list[str] = []
    storage_backend: Literal["local", "s3"] = "local"
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_prefix: str = "morphix-private"
    s3_acl: Literal["private"] | None = None
    s3_sse: Literal["AES256", "aws:kms"] | None = "AES256"
    worker_mode: Literal["inline", "external"] = "inline"

    public_ai_enabled: bool = False
    deployment_config_id: str = ""
    authorization_scope: str = ""
    deployment_approved: bool = False
    production_config_verified: bool = False
    public_release_authorization: str | None = None
    abuse_reporting_enabled: bool = True

    detection_device: Literal["auto", "cpu", "cuda", "dml"] = "cpu"
    device: Literal["auto", "dml", "cuda", "cpu"] = "auto"

    @model_validator(mode="after")
    def restrict(self):
        for origin in self.origins:
            u = urlsplit(origin)
            valid_scheme = ("https",) if self.deployment_profile == "public" else ("http", "https")
            local_only = self.deployment_profile == "local"
            if (
                (local_only and u.hostname not in ("localhost", "127.0.0.1"))
                or not u.hostname
                or u.scheme not in valid_scheme
                or u.username is not None
                or u.password is not None
                or u.port == 0
                or origin != f"{u.scheme}://{u.hostname}" + (f":{u.port}" if u.port else "")
                or u.path
                or u.query
                or u.fragment
            ):
                msg = (
                    "Use explicit HTTPS origins for public profile"
                    if self.deployment_profile == "public"
                    else "Use explicit loopback origins"
                )
                raise ValueError(msg)
        if self.deployment_profile == "public":
            if not self.strict_sessions:
                raise ValueError("Public profile requires strict_sessions=True")
            if self.session_cookie_enabled and not self.session_cookie_secure:
                raise ValueError("Public profile requires session_cookie_secure=True")
            if not self.allowed_hosts:
                raise ValueError("Public profile requires explicit allowed_hosts")
        if self.rate_limit_backend == "redis" and not self.redis_url:
            raise ValueError("rate_limit_backend='redis' requires MORPHIX_REDIS_URL")
        if self.staging_auth_mode in ("edge_secret", "both"):
            secret = (self.staging_edge_secret or "").strip()
            if len(secret) < 32:
                raise ValueError(
                    "staging_auth_mode requires MORPHIX_STAGING_EDGE_SECRET (>= 32 characters)"
                )
            self.staging_edge_secret = secret
        if self.staging_auth_mode in ("cloudflare_access", "both"):
            domain = (self.cf_access_team_domain or "").strip().lower()
            if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.cloudflareaccess\.com", domain):
                raise ValueError(
                    "staging_auth_mode requires bare MORPHIX_CF_ACCESS_TEAM_DOMAIN (*.cloudflareaccess.com)"
                )
            aud = (self.cf_access_aud or "").strip()
            if not aud:
                raise ValueError("staging_auth_mode requires MORPHIX_CF_ACCESS_AUD")
            emails = [email.strip().lower() for email in self.cf_access_allowed_emails]
            if not emails or any(
                not re.fullmatch(r"[^@\s*]+@[^@\s*]+", email) for email in emails
            ):
                raise ValueError(
                    "MORPHIX_CF_ACCESS_ALLOWED_EMAILS requires explicit email addresses"
                )
            self.cf_access_allowed_emails = list(dict.fromkeys(emails))
            self.cf_access_team_domain = domain
            self.cf_access_aud = aud
        if self.require_postgres and not _valid_staging_postgres_url(self.database_url):
            raise ValueError(
                "MORPHIX_REQUIRE_POSTGRES requires a pooled MORPHIX_DATABASE_URL "
                "for morphix_app with a database name, sslmode=verify-full and sslrootcert=system"
            )
        if self.db_pool_min_size > self.db_pool_max_size:
            raise ValueError("db_pool_min_size cannot exceed db_pool_max_size")
        if self.storage_backend == "s3" and not self.s3_bucket:
            raise ValueError("storage_backend='s3' requires MORPHIX_S3_BUCKET")
        if str(self.storage).startswith(("\\\\", "//")):
            raise ValueError("Use local storage")
        self.storage = self.storage.resolve()
        if (
            self.storage.parent == self.storage
            or self.storage.is_relative_to(BASE.parent)
            or BASE.parent.is_relative_to(self.storage)
        ):
            raise ValueError("Private storage must be outside the web root")
        return self
