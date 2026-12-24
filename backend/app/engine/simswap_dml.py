"""Optional local DirectML execution cache for one verified SimSwap revision."""

import hashlib
import os
from pathlib import Path

SOURCE_SHA256 = "fe805d1ce7d9e66322e2a8811f593a821e7d92f9ff861dd233794bdb2bb7a586"
CACHE_SHA256 = "6fbc16794d5af3ec837b6d440de3d6b81ef2e11b2d9e6a5a649586fcd4091f92"
CACHE_NAME = "simswap_512_dml.onnx"
CACHE_SIZE = 138522187


def verified_cache(directory: Path, source_sha256: str) -> Path | None:
    """Stream the digest so ORT need not retain a second 132 MiB model buffer."""
    if source_sha256 != SOURCE_SHA256 or os.getenv("MORPHIX_SIMSWAP_FP32") == "1":
        return None
    path = directory / CACHE_NAME
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size != CACHE_SIZE:
            return None
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        return None
    return path if digest == CACHE_SHA256 else None
