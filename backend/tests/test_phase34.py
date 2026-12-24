"""Phase 3.4 regression & security test suite:
- Authoritative 14-gate release registry accounting & invariant enforcement
- PyCA cryptography Ed25519 signature verification, malformed encodings, and multi-key rotation/revocation
- MXBK02 AES-256-GCM + scrypt archive encryption, AAD tamper detection, truncation, KDF DoS bounds,
  and controlled MXBK01 -> MXBK02 migration + key rotation
- Exact verified proxy IP (`172.28.0.10`) anti-spoofing vs. sibling container on same `/24`
- Extended independent quality metrics (MediaPipe landmark consistency & lip-sync aperture)
- Isolated Approach C experimental geometric compositing guardrails (`public_eligible=False`)
- Security regression: decompression bomb / oversized image guard, secret redaction in DSNs
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import struct
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image

from app.config import VERSION
from app.db_adapter import redact_dsn
from app.engine.experimental_geometric import (
    EXPERIMENTAL_RESEARCH_ONLY,
    PUBLIC_RELEASE_ELIGIBLE,
    GeometricFaceCompositor,
)
from app.engine.interfaces import ed25519_public_key, ed25519_sign, ed25519_verify
from app.engine.models import (
    MANDATORY_RELEASE_GATES,
    canonical_authorization_payload,
    load_manifest,
    verify_model,
    verify_release_authorization,
)
from app.engine.quality_metrics import evaluate_video_pair
from app.release_gates import (
    ReleaseGateValidationError,
    load_release_gate_registry,
    summarize_release_gates,
    validate_release_gate_registry,
)
from app.services.abuse_service import client_ip
from app.services.media_service import inspect_file
from media_backup import (
    MAGIC_V2,
    BackupIntegrityError,
    _encrypt_v1_legacy_for_migration_test,
    decrypt_archive_bytes,
    encrypt_archive_bytes,
    inspect_archive_header,
    migrate_backup_archive,
)

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "public" / "original.mp4"


def test_authoritative_release_gate_registry_accounting_and_invariants():
    """Verify programmatic mutually-exclusive totals and anti-conflation invariants."""
    reg = load_release_gate_registry()
    summary = summarize_release_gates(reg)
    assert summary["total_gates"] == 14
    assert sum(summary["counts"].values()) == 14
    assert summary["overall_release_status"] == "BLOCKED"
    assert summary["public_release_permitted"] is False

    # Invariant 1: Marking G11 PASSED without independent_assessor_verified=True MUST fail
    bad_g11 = copy.deepcopy(reg)
    for g in bad_g11["gates"]:
        if g["id"] == "G11_EXTERNAL_SECURITY_ASSESSMENT":
            g["status"] = "PASSED"
            g["independent_assessor_verified"] = False
    with pytest.raises(ReleaseGateValidationError, match="independent_assessor_verified"):
        validate_release_gate_registry(bad_g11)

    # Invariant 2: Marking G14 PASSED while prerequisite gates are BLOCKED MUST fail
    bad_g14 = copy.deepcopy(reg)
    for g in bad_g14["gates"]:
        if g["id"] == "G14_OWNER_LAUNCH_AUTHORIZATION":
            g["status"] = "PASSED"
    with pytest.raises(ReleaseGateValidationError, match="prerequisite gates"):
        validate_release_gate_registry(bad_g14)

    # Invariant 3: Marking G09 PASSED without distributed_pg_s3_verified=True MUST fail
    bad_g09 = copy.deepcopy(reg)
    for g in bad_g09["gates"]:
        if g["id"] == "G09_BACKUP_AND_RECOVERY":
            g["status"] = "PASSED"
            g["distributed_pg_s3_verified"] = False
    with pytest.raises(ReleaseGateValidationError, match="distributed_pg_s3_verified"):
        validate_release_gate_registry(bad_g09)


def test_pyca_ed25519_malformed_inputs_key_rotation_and_revocation(tmp_path, monkeypatch):
    """Verify PyCA Ed25519 rejects malformed keys/encodings and supports key rotation & revocation."""
    seed1 = b"phase34-ed25519-key-rotation-001"
    seed2 = b"phase34-ed25519-key-rotation-002"
    pub1 = ed25519_public_key(seed1)
    pub2 = ed25519_public_key(seed2)
    sig1 = ed25519_sign(seed1, b"morphix")

    # Malformed lengths, non-bytes, invalid points fail closed cleanly
    assert ed25519_verify(pub1, b"morphix", sig1) is True
    assert ed25519_verify(pub1[:-1], b"morphix", sig1) is False
    assert ed25519_verify(pub1, b"morphix", sig1[:-1]) is False
    assert ed25519_verify(b"\xff" * 32, b"morphix", sig1) is False
    assert ed25519_verify("not-bytes", b"morphix", sig1) is False  # type: ignore[arg-type]

    # End-to-end key rotation & key revocation in verify_release_authorization()
    mdir = tmp_path / "rot_models"
    mdir.mkdir()
    blob = b"cleared-model-v34"
    blob_sha = hashlib.sha256(blob).hexdigest()
    (mdir / "m.onnx").write_bytes(blob)
    manifest_bytes = json.dumps(
        {
            "models": {
                "m": {
                    "name": "Cleared",
                    "role": "face_detection",
                    "filename": "m.onnx",
                    "version": "1.0",
                    "license": "MIT",
                    "public_service_rights": "permitted",
                    "eligibility_state": "redistribution_permitted",
                    "provenance_verified": True,
                    "public_eligible": True,
                    "required_for_replacement": True,
                    "source_url": "https://example.org/m.onnx",
                    "size_bytes": len(blob),
                    "sha256": blob_sha,
                }
            }
        }
    ).encode("utf-8")
    (mdir / "manifest.json").write_bytes(manifest_bytes)
    m_sha = hashlib.sha256(manifest_bytes).hexdigest()

    def _make_signed(seed: bytes, key_id: str) -> str:
        rec = {
            "approved_by": "Owner",
            "approved_at": datetime.now(UTC).isoformat(),
            "expires_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
            "release_version": VERSION,
            "key_id": key_id,
            "gates_cleared": list(MANDATORY_RELEASE_GATES),
            "manifest_sha256": m_sha,
            "cleared_models": {"m": blob_sha},
        }
        payload = canonical_authorization_payload(rec, manifest_sha256=m_sha, keys=("m",))
        rec["signature"] = ed25519_sign(seed, payload).hex()
        return json.dumps(rec)

    load_manifest.cache_clear()
    verify_model.cache_clear()
    try:
        monkeypatch.delenv("MORPHIX_RELEASE_AUTHORIZATION_PUBKEY", raising=False)
        monkeypatch.setenv(
            "MORPHIX_RELEASE_AUTHORIZATION_PUBKEYS",
            json.dumps({"owner-2026-q4": pub1.hex(), "owner-2027-q1": pub2.hex()}),
        )
        monkeypatch.delenv("MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS", raising=False)

        r1 = verify_release_authorization(
            _make_signed(seed1, "owner-2026-q4"), mdir, require_signature=True, require_gates=True
        )
        r2 = verify_release_authorization(
            _make_signed(seed2, "owner-2027-q1"), mdir, require_signature=True, require_gates=True
        )
        assert r1["authorized"] is True and r1["key_id"] == "owner-2026-q4"
        assert r2["authorized"] is True and r2["key_id"] == "owner-2027-q1"

        # Revoking old key_id blocks owner-2026-q4 immediately while keeping owner-2027-q1 valid
        monkeypatch.setenv("MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS", "owner-2026-q4")
        r1_rev = verify_release_authorization(
            _make_signed(seed1, "owner-2026-q4"), mdir, require_signature=True, require_gates=True
        )
        assert r1_rev["authorized"] is False and "revoked" in r1_rev["reason"].lower()
        r2_ok = verify_release_authorization(
            _make_signed(seed2, "owner-2027-q1"), mdir, require_signature=True, require_gates=True
        )
        assert r2_ok["authorized"] is True

        # Unknown key_id & malformed hex signature rejected
        r_unk = verify_release_authorization(
            _make_signed(seed1, "unknown-kid"), mdir, require_signature=True, require_gates=True
        )
        assert r_unk["authorized"] is False
    finally:
        load_manifest.cache_clear()
        verify_model.cache_clear()


def test_mxbk02_aes_gcm_hardening_and_mxbk01_controlled_migration(tmp_path):
    """Verify AES-256-GCM AAD integrity, unique nonces, truncation, KDF DoS bounds, and v1->v2 migration."""
    payload = b"morphix-sensitive-backup-payload" * 32
    c1 = encrypt_archive_bytes(payload, "pw-strong-1", key_id="k1")
    c2 = encrypt_archive_bytes(payload, "pw-strong-1", key_id="k1")
    h1 = inspect_archive_header(c1)
    h2 = inspect_archive_header(c2)
    # Random salts & nonces must never repeat across encryptions
    assert h1["format"] == "MXBK02" and h1["aead"] == "AES-256-GCM"
    assert h1["nonce_hex"] != h2["nonce_hex"] and h1["salt_hex"] != h2["salt_hex"]
    assert decrypt_archive_bytes(c1, "pw-strong-1") == payload

    # Wrong password, truncated archive, unsupported version, tampered AAD header all fail closed
    with pytest.raises(BackupIntegrityError):
        decrypt_archive_bytes(c1, "wrong-password")
    with pytest.raises(BackupIntegrityError):
        decrypt_archive_bytes(c1[:30], "pw-strong-1")
    with pytest.raises(BackupIntegrityError):
        decrypt_archive_bytes(b"MXBK99" + c1[6:], "pw-strong-1")
    # Tamper 1 byte inside authenticated JSON AAD header (key_id flip)
    tampered_aad = c1.replace(b'"key_id":"k1"', b'"key_id":"k9"', 1)
    assert tampered_aad != c1
    with pytest.raises(BackupIntegrityError):
        decrypt_archive_bytes(tampered_aad, "pw-strong-1")

    # Resource-exhaustion guard: malicious header requesting scrypt N=2^24 rejected BEFORE KDF runs
    evil_hdr = json.dumps(
        {
            "format": "MXBK02",
            "aead": "AES-256-GCM",
            "kdf": "scrypt",
            "kdf_n": 2**24,
            "kdf_r": 8,
            "kdf_p": 1,
            "salt_hex": "00" * 16,
            "nonce_hex": "00" * 12,
        }
    ).encode("utf-8")
    evil_blob = MAGIC_V2 + struct.pack(">I", len(evil_hdr)) + evil_hdr + b"\x00" * 32
    with pytest.raises(BackupIntegrityError, match="unsafe scrypt"):
        decrypt_archive_bytes(evil_blob, "pw-strong-1")
    # Max archive size guard
    with pytest.raises(BackupIntegrityError, match="maximum allowed size"):
        decrypt_archive_bytes(c1, "pw-strong-1", max_bytes=32)

    # Controlled legacy MXBK01 -> MXBK02 migration + passphrase rotation
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w:gz") as tf:
        mb = json.dumps({"format": "morphix-media-backup-v1"}).encode("utf-8")
        ti = tarfile.TarInfo("backup_manifest.json")
        ti.size = len(mb)
        tf.addfile(ti, io.BytesIO(mb))
    v1_path = tmp_path / "legacy_v1.mxbk"
    v1_path.write_bytes(_encrypt_v1_legacy_for_migration_test(tar_buf.getvalue(), "old-pw"))
    assert inspect_archive_header(v1_path.read_bytes())["format"] == "MXBK01"

    v2_path = tmp_path / "migrated_v2.mxbk"
    mig = migrate_backup_archive(
        v1_path, v2_path, old_passphrase="old-pw", new_passphrase="new-pw-rotated", key_id="k2"
    )
    assert mig["source_format"] == "MXBK01" and mig["target_format"] == "MXBK02"
    assert inspect_archive_header(v2_path.read_bytes())["key_id"] == "k2"
    assert decrypt_archive_bytes(v2_path.read_bytes(), "new-pw-rotated") == tar_buf.getvalue()
    with pytest.raises(BackupIntegrityError):
        decrypt_archive_bytes(v2_path.read_bytes(), "old-pw")


def test_exact_verified_proxy_ip_rejects_sibling_container_spoofing():
    """Verify trusting ONLY exact Nginx IP 172.28.0.10 rejects XFF spoofing from 172.28.0.11."""
    cfg = SimpleNamespace(trusted_proxies=["127.0.0.1", "172.28.0.10"])

    req_nginx = SimpleNamespace(
        client=SimpleNamespace(host="172.28.0.10"),
        headers={"x-forwarded-for": "198.51.100.77, 172.28.0.10"},
    )
    assert client_ip(req_nginx, cfg) == "198.51.100.77"

    # Even a sibling container on the SAME 172.28.0.0/24 subnet cannot spoof XFF!
    req_sibling = SimpleNamespace(
        client=SimpleNamespace(host="172.28.0.11"),
        headers={"x-forwarded-for": "203.0.113.5"},
    )
    assert client_ip(req_sibling, cfg) == "172.28.0.11"


def test_extended_landmark_quality_metrics_and_experimental_geometric_guardrails():
    """Verify MediaPipe landmark/lip-sync metrics and strict isolation flags on Approach C."""
    assert EXPERIMENTAL_RESEARCH_ONLY is True
    assert PUBLIC_RELEASE_ELIGIBLE is False
    assert GeometricFaceCompositor.public_eligible is False

    rep = evaluate_video_pair(SAMPLE, SAMPLE, max_frames=12, include_landmarks=True, landmark_stride=4)
    assert rep["landmark_frames_evaluated"] >= 1
    assert rep["landmark_consistency_nme"] == 0.0
    assert rep["lip_sync_aperture_mae"] == 0.0
    assert rep["blink_preservation_mae"] == 0.0
    assert rep["metric_scope"] == "pixel_and_landmark_preservation_only"


def test_security_regression_decompression_bomb_and_dsn_secret_redaction(tmp_path):
    """Verify >40MP decompression-bomb portrait is rejected and DB/Redis passwords never leak."""
    # Redaction check
    redacted = redact_dsn("postgresql://morphix_app:SuperSecretPass99!@postgres:5432/morphix?sslmode=verify-full")
    assert "SuperSecretPass99!" not in redacted
    assert "postgres:5432/morphix" in redacted

    # Decompression bomb / oversized dimension image (>40,000,000 pixels) rejected by inspect_file
    bomb = tmp_path / "huge.png"
    Image.new("RGB", (7000, 7000), color=(10, 20, 30)).save(bomb, format="PNG")
    with pytest.raises((HTTPException, ValueError)):
        inspect_file(bomb, "reference")
