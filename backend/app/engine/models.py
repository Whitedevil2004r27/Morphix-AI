"""Verified lightweight model asset loader with SHA-256 integrity checks."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DEFAULT_MODELS_DIR = Path(__file__).resolve().parents[2] / "models"


@dataclass(frozen=True)
class ModelSpec:
    key: str
    name: str
    role: str
    filename: str
    version: str
    license: str
    commercial_use: str
    source_url: str
    size_bytes: int
    sha256: str
    path: Path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


@lru_cache(maxsize=4)
def load_manifest(models_dir: Path = DEFAULT_MODELS_DIR) -> dict[str, ModelSpec]:
    manifest_path = models_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Model manifest not found: {manifest_path}")
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    specs: dict[str, ModelSpec] = {}
    for key, entry in raw.get("models", {}).items():
        model_path = (models_dir / entry["filename"]).resolve()
        if model_path.parent != models_dir.resolve() or model_path.is_symlink():
            raise ValueError(f"Unsafe model path for {key}")
        specs[key] = ModelSpec(
            key=key,
            name=entry["name"],
            role=entry.get("role", "unknown"),
            filename=entry["filename"],
            version=entry["version"],
            license=entry["license"],
            commercial_use=entry.get("commercial_use", "unspecified"),
            source_url=entry["source_url"],
            size_bytes=int(entry["size_bytes"]),
            sha256=entry["sha256"].lower(),
            path=model_path,
        )
    return specs


@lru_cache(maxsize=8)
def verify_model(key: str, models_dir: Path = DEFAULT_MODELS_DIR) -> ModelSpec:
    specs = load_manifest(models_dir)
    if key not in specs:
        raise KeyError(f"Unknown model key: {key}")
    spec = specs[key]
    if not spec.path.is_file():
        raise FileNotFoundError(f"Missing model file for {key}: {spec.path}")
    actual_size = spec.path.stat().st_size
    if actual_size != spec.size_bytes:
        raise ValueError(
            f"Size mismatch for {key}: expected {spec.size_bytes}, got {actual_size}"
        )
    actual_hash = _sha256(spec.path)
    if actual_hash != spec.sha256:
        raise ValueError(
            f"SHA-256 mismatch for {key}: expected {spec.sha256}, got {actual_hash}"
        )
    return spec


def model_inventory(models_dir: Path = DEFAULT_MODELS_DIR) -> dict[str, dict]:
    inventory: dict[str, dict] = {}
    try:
        specs = load_manifest(models_dir)
    except Exception:
        return inventory
    for key, spec in specs.items():
        verified = False
        try:
            verify_model(key, models_dir)
            verified = True
        except Exception:
            verified = False
        inventory[key] = {
            "name": spec.name,
            "role": spec.role,
            "version": spec.version,
            "license": spec.license,
            "commercial_use": spec.commercial_use,
            "size_bytes": spec.size_bytes,
            "sha256": spec.sha256,
            "verified": verified,
        }
    return inventory
