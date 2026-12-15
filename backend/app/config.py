import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE = Path(__file__).resolve().parents[1]
LOCAL = Path(os.getenv("LOCALAPPDATA", str(Path.home() / ".local/share")))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE / ".env", env_prefix="MORPHIX_", extra="ignore"
    )
    storage: Path = LOCAL / "MorphixAI" / "storage"
    origins: list[str] = [
        f"http://{h}:{p}" for h in ("127.0.0.1", "localhost") for p in (5173, 5174, 4173, 8000)
    ]
    retention_hours: int = Field(168, ge=1, le=8760)
    video_limit: int = Field(500 * 1024**2, ge=1, le=500 * 1024**2)
    reference_limit: int = Field(20 * 1024**2, ge=1, le=20 * 1024**2)
    detection_device: Literal["auto", "cpu", "cuda", "dml"] = "cpu"
    device: Literal["auto", "dml", "cuda", "cpu"] = "auto"

    @model_validator(mode="after")
    def restrict(self):
        for origin in self.origins:
            u = urlsplit(origin)
            if (
                u.hostname not in ("localhost", "127.0.0.1")
                or u.scheme not in ("http", "https")
                or u.username
                or u.path
                or u.query
                or u.fragment
            ):
                raise ValueError("Use explicit loopback origins")
        self.storage = self.storage.resolve()
        if self.storage.is_relative_to(BASE.parent):
            raise ValueError("Private storage must be outside the web root")
        return self
