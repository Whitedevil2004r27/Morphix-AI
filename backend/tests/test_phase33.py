"""Phase 3.3 verification tests: RFC 8032 Ed25519 mandatory signed release authorization,
ModelRegistry compatibility & eligibility states, independent quality_metrics, encrypted
media-inclusive backup/restore with post-restore revocation enforcement, and narrow
Docker proxy CIDR anti-spoofing.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.config import VERSION, Settings
from app.database import db, initialize, now
from app.engine.interfaces import ed25519_public_key, ed25519_sign, ed25519_verify
from app.engine.models import (
    ELIGIBILITY_STATES,
    MANDATORY_RELEASE_GATES,
    ModelRegistry,
    canonical_authorization_payload,
    load_manifest,
    public_release_eligibility,
    verify_model,
    verify_release_authorization,
)
from app.engine.quality_metrics import evaluate_video_pair
from app.repositories import WorkspaceRepository
from app.services.abuse_service import client_ip
from app.services.session_service import hash_workspace_key
from media_backup import (
    BackupIntegrityError,
    create_media_backup,
    decrypt_archive_bytes,
    encrypt_archive_bytes,
    enforce_post_restore_revocations,
    restore_media_backup,
    verify_media_backup,
)

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "public" / "original.mp4"


def test_ed25519_rfc8032_vector_and_tamper_rejection():
    """RFC 8032 Section 7.1 TEST 1 (empty message) verifies exact Ed25519 correctness."""
    seed = bytes.fromhex(
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
    )
    expected_pub = bytes.fromhex(
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
    )
    expected_sig = bytes.fromhex(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
    )
    pub = ed25519_public_key(seed)
    assert pub == expected_pub
    sig = ed25519_sign(seed, b"")
    assert sig == expected_sig
    assert ed25519_verify(pub, b"", sig) is True
    assert ed25519_verify(pub, b"x", sig) is False
    bad_sig = bytes([sig[0] ^ 0x01]) + sig[1:]
    assert ed25519_verify(pub, b"", bad_sig) is False


def test_model_registry_eligibility_states_and_compatibility(tmp_path):
    """Verify explicit eligibility states, revoked-model rejection, and 128-D vs 512-D guard."""
    assert {
        "research_only",
        "verification_pending",
        "public_inference_permitted",
        "redistribution_permitted",
        "blocked",
        "revoked",
    } == set(ELIGIBILITY_STATES)

    # Real bundled manifest must have compatible latent dims (512->512->512) yet FAIL public eligibility
    reg = ModelRegistry()
    compat = reg.check_pipeline_compatibility()
    assert compat["compatible"] is True
    elig = public_release_eligibility()
    assert elig["eligible"] is False
    assert "arcface_w600k_r50" in elig["blocked_models"]
    assert "ghost_1_256" in elig["blocked_models"]
    assert "arcface_converter_ghost" in elig["blocked_models"]

    # Synthetic manifest pairing a 128-D SFace encoder with a 512-D GHOST generator MUST fail compatibility!
    mdir = tmp_path / "incompatible"
    mdir.mkdir()
    b_enc = b"sface-128d"
    b_gen = b"ghost-512d"
    (mdir / "sface.onnx").write_bytes(b_enc)
    (mdir / "ghost.onnx").write_bytes(b_gen)
    (mdir / "manifest.json").write_text(
        json.dumps(
            {
                "models": {
                    "sface": {
                        "name": "OpenCV SFace",
                        "role": "identity_encoder",
                        "filename": "sface.onnx",
                        "version": "2021dec",
                        "license": "Apache-2.0",
                        "public_service_rights": "permitted",
                        "eligibility_state": "public_inference_permitted",
                        "provenance_verified": True,
                        "public_eligible": True,
                        "required_for_replacement": True,
                        "compatibility": {"input_size": 112, "output_latent_dim": 128},
                        "source_url": "https://example.org/sface.onnx",
                        "size_bytes": len(b_enc),
                        "sha256": hashlib.sha256(b_enc).hexdigest(),
                    },
                    "ghost": {
                        "name": "GHOST",
                        "role": "face_replacement",
                        "filename": "ghost.onnx",
                        "version": "1.0",
                        "license": "Apache-2.0",
                        "public_service_rights": "permitted",
                        "eligibility_state": "revoked",
                        "revoked": True,
                        "provenance_verified": True,
                        "public_eligible": True,
                        "required_for_replacement": True,
                        "compatibility": {"input_size": 256, "requires_latent_dim": 512},
                        "source_url": "https://example.org/ghost.onnx",
                        "size_bytes": len(b_gen),
                        "sha256": hashlib.sha256(b_gen).hexdigest(),
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    load_manifest.cache_clear()
    verify_model.cache_clear()
    try:
        reg2 = ModelRegistry(mdir)
        c2 = reg2.check_pipeline_compatibility(
            encoder_key="sface", converter_key=None, generator_key="ghost"
        )
        assert c2["compatible"] is False
        assert any("128" in err and "512" in err for err in c2["errors"])
        # Revoked model MUST be blocked even if public_eligible=True
        e2 = public_release_eligibility(mdir)
        assert e2["eligible"] is False
        assert "ghost" in e2["blocked_models"]
        assert "revoked" in e2["reasons"]["ghost"].lower()
    finally:
        load_manifest.cache_clear()
        verify_model.cache_clear()


def test_mandatory_ed25519_signed_release_authorization_all_guards(tmp_path, monkeypatch):
    """Verify Ed25519 mandatory signing, release_version, expires_at, gates_cleared, and revocation."""
    mdir = tmp_path / "signed_models"
    mdir.mkdir()
    blob = b"cleared-model-artifact"
    blob_sha = hashlib.sha256(blob).hexdigest()
    (mdir / "m.onnx").write_bytes(blob)
    manifest_bytes = json.dumps(
        {
            "models": {
                "m": {
                    "name": "Cleared Model",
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
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

    seed = b"phase33-offline-ed25519-key-0001"
    pub = ed25519_public_key(seed)

    def _sign(rec: dict) -> str:
        payload = canonical_authorization_payload(rec, manifest_sha256=manifest_sha, keys=("m",))
        rec_copy = dict(rec)
        rec_copy["signature"] = ed25519_sign(seed, payload).hex()
        return json.dumps(rec_copy)

    base = {
        "approved_by": "Project Owner",
        "approved_at": datetime.now(UTC).isoformat(),
        "expires_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
        "release_version": VERSION,
        "gates_cleared": list(MANDATORY_RELEASE_GATES),
        "manifest_sha256": manifest_sha,
        "cleared_models": {"m": blob_sha},
    }

    load_manifest.cache_clear()
    verify_model.cache_clear()
    try:
        # 1. No signing env var configured -> MUST fail closed when require_signature=True
        monkeypatch.delenv("MORPHIX_RELEASE_AUTHORIZATION_PUBKEY", raising=False)
        monkeypatch.delenv("MORPHIX_RELEASE_AUTHORIZATION_KEY", raising=False)
        r_nokey = verify_release_authorization(
            _sign(base), mdir, require_signature=True, require_gates=True
        )
        assert r_nokey["authorized"] is False

        # 2. Valid Ed25519 pubkey + signed record passes
        monkeypatch.setenv("MORPHIX_RELEASE_AUTHORIZATION_PUBKEY", pub.hex())
        r_ok = verify_release_authorization(
            _sign(base), mdir, require_signature=True, require_gates=True
        )
        assert r_ok["authorized"] is True
        assert r_ok["signed"] is True
        assert r_ok["signature_scheme"] == "ed25519"

        # 3. Release version mismatch fails closed
        r_ver = verify_release_authorization(
            _sign({**base, "release_version": "9.9.9"}),
            mdir,
            require_signature=True,
            require_gates=True,
        )
        assert r_ver["authorized"] is False
        assert "release_version" in r_ver["reason"]

        # 4. Missing mandatory gate fails closed
        r_gate = verify_release_authorization(
            _sign({**base, "gates_cleared": list(MANDATORY_RELEASE_GATES)[:-1]}),
            mdir,
            require_signature=True,
            require_gates=True,
        )
        assert r_gate["authorized"] is False
        assert "mandatory gates" in r_gate["reason"].lower()

        # 5. Missing expires_at fails closed in signed mode
        no_exp = {k: v for k, v in base.items() if k != "expires_at"}
        r_noexp = verify_release_authorization(
            _sign(no_exp), mdir, require_signature=True, require_gates=True
        )
        assert r_noexp["authorized"] is False

        # 6. Wrong pubkey fails closed
        other_pub = ed25519_public_key(b"different-offline-key-seed-00002")
        monkeypatch.setenv("MORPHIX_RELEASE_AUTHORIZATION_PUBKEY", other_pub.hex())
        r_badkey = verify_release_authorization(
            _sign(base), mdir, require_signature=True, require_gates=True
        )
        assert r_badkey["authorized"] is False
        assert "ed25519" in r_badkey["reason"].lower()
    finally:
        load_manifest.cache_clear()
        verify_model.cache_clear()


def test_independent_quality_metrics_on_synthetic_video():
    """Verify quality_metrics evaluates identical synthetic pair cleanly without restricted models."""
    rep = evaluate_video_pair(SAMPLE, SAMPLE, max_frames=24)
    assert rep["frames_evaluated"] >= 1
    assert rep["background_psnr_db"] >= 80.0
    assert rep["unselected_preservation_mad"] == 0.0
    assert rep["temporal_flicker_delta_mad"] == 0.0
    assert "zero restricted weights" in rep["independent_evaluator"]


def test_encrypted_media_backup_restore_reconciliation_and_post_restore_revocation(tmp_path):
    """End-to-end encrypted media backup, tamper check, isolated restore & revocation enforcement."""
    # Quick encryption/tamper unit check
    ct = encrypt_archive_bytes(b"morphix-secret-payload", "strong-passphrase-33")
    assert decrypt_archive_bytes(ct, "strong-passphrase-33") == b"morphix-secret-payload"
    with pytest.raises(BackupIntegrityError):
        decrypt_archive_bytes(ct, "wrong-passphrase")
    tampered = ct[:-5] + bytes([ct[-5] ^ 0xFF]) + ct[-4:]
    with pytest.raises(BackupIntegrityError):
        decrypt_archive_bytes(tampered, "strong-passphrase-33")

    # Build a synthetic Morphix storage directory with active + revoked + expired + suspended items
    src_storage = tmp_path / "src_storage"
    cfg = Settings(storage=src_storage)
    initialize(cfg)
    for sub in ("uploads", "references", "outputs", "temporary"):
        (src_storage / sub).mkdir(parents=True, exist_ok=True)

    ts = now()
    future = (datetime.now(UTC) + timedelta(hours=24)).isoformat()
    past = (datetime.now(UTC) - timedelta(hours=2)).isoformat()

    owner_active = hash_workspace_key("a" * 64)
    owner_revoked = hash_workspace_key("b" * 64)
    owner_suspended = hash_workspace_key("c" * 64)

    vid_active = str(uuid4())
    ref_active = str(uuid4())
    vid_expired = str(uuid4())
    vid_revoked_owner = str(uuid4())
    vid_suspended_owner = str(uuid4())
    pid_active = str(uuid4())
    did_active = str(uuid4())
    cid_valid = str(uuid4())
    jid_valid = str(uuid4())
    jid_revoked_consent = str(uuid4())
    eid_valid = str(uuid4())

    (src_storage / "uploads" / vid_active).write_bytes(b"active-video-bytes")
    (src_storage / "references" / ref_active).write_bytes(b"active-ref-bytes")
    (src_storage / "uploads" / vid_expired).write_bytes(b"expired-video-bytes")
    (src_storage / "uploads" / vid_revoked_owner).write_bytes(b"revoked-owner-bytes")
    (src_storage / "uploads" / vid_suspended_owner).write_bytes(b"suspended-owner-bytes")
    (src_storage / "outputs" / f"{jid_valid}.mp4").write_bytes(b"valid-gen-mp4-bytes")
    (src_storage / "outputs" / f"{jid_revoked_consent}.mp4").write_bytes(b"revoked-gen-mp4")
    (src_storage / "outputs" / f"{eid_valid}.mp4").write_bytes(b"valid-export-mp4-bytes")
    (src_storage / "outputs" / f"{uuid4()}.part.mp4").write_bytes(b"temp-uncommitted-part")

    with db(cfg, True) as c:
        WorkspaceRepository.create_session(c, owner_active, ts, future, "csrf-a")
        WorkspaceRepository.create_session(c, owner_revoked, ts, future, "csrf-b")
        c.execute("UPDATE workspaces SET revoked_at=? WHERE owner=?", (ts, owner_revoked))
        WorkspaceRepository.create_session(c, owner_suspended, ts, future, "csrf-c")
        WorkspaceRepository.suspend_workspace(c, owner_suspended, "Abuse takedown")

        for mid, own, kind, exp in (
            (vid_active, owner_active, "video", future),
            (ref_active, owner_active, "reference", future),
            (vid_expired, owner_active, "video", past),
            (vid_revoked_owner, owner_revoked, "video", future),
            (vid_suspended_owner, owner_suspended, "video", future),
        ):
            c.execute(
                """INSERT INTO media(id, owner, kind, mime, size, width, height, has_audio, created_at, expires_at)
                   VALUES(?,?,?,?,18,640,480,0,?,?)""",
                (mid, own, kind, "video/mp4" if kind == "video" else "image/png", ts, exp),
            )
        c.execute(
            "INSERT INTO projects(id, owner, name, video_id, created_at, updated_at) VALUES(?,?,?,?,?,?)",
            (pid_active, owner_active, "Active Proj", vid_active, ts, ts),
        )
        c.execute(
            "INSERT INTO consent_records(id, owner, project_id, accepted, created_at) VALUES(?,?,?,1,?)",
            (cid_valid, owner_active, pid_active, ts),
        )
        for jid in (jid_valid, jid_revoked_consent):
            c.execute(
                """INSERT INTO generation_jobs(
                    id, owner, project_id, video_id, detection_id, state,
                    assignments_json, settings_json, created_at, updated_at
                ) VALUES(?,?,?,?,?,'completed','[]','{}',?,?)""",
                (jid, owner_active, pid_active, vid_active, did_active, ts, ts),
            )
        # Only jid_valid has an active consent grant; jid_revoked_consent has NULL grant
        c.execute("INSERT INTO generation_grants VALUES(?,?,?)", (jid_valid, cid_valid, ts))
        c.execute("INSERT INTO generation_grants VALUES(?,NULL,?)", (jid_revoked_consent, ts))
        c.execute(
            """INSERT INTO exports(
                id, owner, job_id, project_name, options, details, state, created_at, updated_at, expires_at
            ) VALUES(?,?,?,'Active Proj','{}','{}','completed',?,?,?)""",
            (eid_valid, owner_active, jid_valid, ts, ts, future),
        )

    archive = tmp_path / "morphix_backup.mxbk"
    passphrase = "test-backup-encryption-passphrase"
    summary = create_media_backup(src_storage, archive, passphrase=passphrase)
    assert summary["encrypted"] is True
    # Only the 4 active authorized files (vid_active, ref_active, jid_valid.mp4, eid_valid.mp4) backed up
    assert summary["object_count"] == 4
    assert summary["excluded_revoked_or_expired_count"] == 4

    ver = verify_media_backup(archive, passphrase=passphrase)
    assert ver["verified"] is True and ver["object_count"] == 4

    # Isolated restore with a post-backup revocation tombstone (user deleted ref_active & revoked cid_valid AFTER backup)
    restore_dir = tmp_path / "isolated_restore"
    restored = restore_media_backup(
        archive,
        restore_dir,
        passphrase=passphrase,
        deleted_media_ids={ref_active},
        revoked_grant_ids={cid_valid},
    )
    assert restored["restored_objects"] == 4
    rec = restored["reconciliation"]
    assert rec["sqlite_integrity"] == "ok"
    assert rec["missing_objects"] == []
    # ref_active, jid_valid.mp4, and eid_valid.mp4 MUST all be purged after post-backup revocation!
    assert f"references/{ref_active}" in rec["purged_files"]
    assert f"outputs/{jid_valid}.mp4" in rec["purged_files"]
    assert f"outputs/{eid_valid}.mp4" in rec["purged_files"]
    assert not (restore_dir / "references" / ref_active).exists()
    assert not (restore_dir / "outputs" / f"{jid_valid}.mp4").exists()
    assert not (restore_dir / "outputs" / f"{eid_valid}.mp4").exists()
    # Active non-revoked video remains intact
    assert (restore_dir / "uploads" / vid_active).read_bytes() == b"active-video-bytes"

    # Inject an orphan file and delete an expected file -> reconciliation detects both
    orphan_path = restore_dir / "uploads" / str(uuid4())
    orphan_path.write_bytes(b"rogue-orphan")
    (restore_dir / "uploads" / vid_active).unlink()
    recheck = enforce_post_restore_revocations(restore_dir, prune_orphans=True)
    assert f"uploads/{vid_active}" in recheck["missing_objects"]
    assert not orphan_path.exists()

    # Refuses to overwrite non-empty target directory
    with pytest.raises(FileExistsError):
        restore_media_backup(archive, restore_dir, passphrase=passphrase)


def test_narrow_edge_subnet_trusted_proxy_anti_spoofing():
    """Verify narrowed 172.28.0.0/24 Docker edge CIDR blocks X-Forwarded-For spoofing from 172.17.0.0/16."""
    cfg = SimpleNamespace(trusted_proxies=["127.0.0.1", "172.28.0.0/24"])

    # Trusted Nginx peer on dedicated 172.28.0.0/24 edge subnet -> honors XFF
    req_nginx = SimpleNamespace(
        client=SimpleNamespace(host="172.28.0.10"),
        headers={"x-forwarded-for": "198.51.100.42, 172.28.0.10"},
    )
    assert client_ip(req_nginx, cfg) == "198.51.100.42"

    # Untrusted container on default Docker bridge 172.17.0.5 -> MUST ignore spoofed XFF!
    req_spoof = SimpleNamespace(
        client=SimpleNamespace(host="172.17.0.5"),
        headers={"x-forwarded-for": "203.0.113.99"},
    )
    assert client_ip(req_spoof, cfg) == "172.17.0.5"
