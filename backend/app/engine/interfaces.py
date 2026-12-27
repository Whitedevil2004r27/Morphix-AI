"""Modular AI pipeline protocol interfaces and standard PyCA Ed25519 verification.

Protocols wrap existing Morphix AI engine components without duplicating working
implementations, making detector, landmarker, encoder, generator, stabilizer,
and quality evaluator stages cleanly replaceable once cleared weights exist.

Cryptographic verification uses the audited PyCA `cryptography` library
(`Ed25519PrivateKey` / `Ed25519PublicKey`, Apache-2.0 / BSD-3-Clause) rather than
custom elliptic-curve arithmetic.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

if TYPE_CHECKING:
    import numpy as np


@runtime_checkable
class FaceDetectorProtocol(Protocol):
    provider: str

    def detect(self, bgr: np.ndarray) -> list[Any]: ...


@runtime_checkable
class LandmarkEstimatorProtocol(Protocol):
    def enrich_face(self, bgr: np.ndarray, face: Any) -> tuple[Any, Any, int]: ...


@runtime_checkable
class IdentityEncoderProtocol(Protocol):
    latent_dim: int

    def extract_reference_identity(self, *args, **kwargs) -> Any: ...


@runtime_checkable
class FaceGeneratorProtocol(Protocol):
    input_size: int
    latent_dim: int

    def load(self, requested_device: str = "auto") -> dict: ...
    def align_target(self, bgr: np.ndarray, keypoints: np.ndarray) -> Any: ...
    def swap_aligned(self, aligned: Any, identity: Any, *, identity_strength: float) -> np.ndarray: ...


@runtime_checkable
class TemporalStabilizerProtocol(Protocol):
    def reset(self, track_id: str | None = None) -> None: ...
    def smooth_keypoints(self, *args, **kwargs) -> np.ndarray: ...


@runtime_checkable
class QualityEvaluatorProtocol(Protocol):
    def evaluate_pair(self, original_video: Any, generated_video: Any) -> dict: ...


# ---------------------------------------------------------------------------
# Standard RFC 8032 Ed25519 signing & verification backed by PyCA cryptography
# ---------------------------------------------------------------------------


def ed25519_public_key(seed: bytes) -> bytes:
    """Derive 32-byte raw Ed25519 public key from a 32-byte private seed (RFC 8032)."""
    if not isinstance(seed, (bytes, bytearray)) or len(seed) != 32:
        raise ValueError("Ed25519 seed must be exactly 32 bytes")
    priv = Ed25519PrivateKey.from_private_bytes(bytes(seed))
    return priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    """Create a 64-byte RFC 8032 Ed25519 signature via PyCA cryptography."""
    if not isinstance(seed, (bytes, bytearray)) or len(seed) != 32:
        raise ValueError("Ed25519 seed must be exactly 32 bytes")
    if not isinstance(message, (bytes, bytearray)):
        raise ValueError("Message must be bytes")
    priv = Ed25519PrivateKey.from_private_bytes(bytes(seed))
    return priv.sign(bytes(message))


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify a 64-byte Ed25519 signature against a 32-byte raw public key; fails closed."""
    if (
        not isinstance(public_key, (bytes, bytearray))
        or not isinstance(message, (bytes, bytearray))
        or not isinstance(signature, (bytes, bytearray))
        or len(public_key) != 32
        or len(signature) != 64
    ):
        return False
    try:
        pub = Ed25519PublicKey.from_public_bytes(bytes(public_key))
        pub.verify(bytes(signature), bytes(message))
        return True
    except (InvalidSignature, ValueError):
        return False
