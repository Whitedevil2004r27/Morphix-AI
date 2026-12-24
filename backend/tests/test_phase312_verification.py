"""Phase 3.12 regression suite: timing reconciliation, checkpointed evidence, and workspace withdrawal.

Zero GPU jobs, zero modifications to production authorization/CORS, and zero access to real storage.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import db, initialize, now, uid
from app.engine.export import digest
from app.main import create_app
from app.services.media_service import output_path, path_for
from tests.test_exports import fixture as make_synthetic_mp4
from tests.verification_evidence import (
    CSRF_HEADER,
    HISTORICAL_LIVE_DRIFT_NOTE,
    UNAVAILABLE,
    WORKSPACE_HEADER,
    EvidenceCheckpointer,
    reconcile_generation_timing,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _seed_completed_job_and_export(cfg: Settings, workspace_key: str) -> dict[str, str]:
    """Seed an isolated synthetic video, portrait, detection, project, completed job, and export.

    Avoids launching any GPU or CPU worker inference while exercising real authorization checks.
    """
    owner = hashlib.sha256(workspace_key.encode()).hexdigest()
    initialize(cfg)
    ts = now()
    expires = (datetime.now(UTC) + timedelta(hours=24)).isoformat()

    vid_id = uid()
    ref_id = uid()
    det_id = uid()
    proj_id = uid()
    assign_id = uid()
    job_id = uid()
    exp_id = uid()
    proj_consent_id = uid()

    # Write real synthetic MP4/reference files inside tmp storage
    master_path = output_path(cfg, job_id)
    master_path.parent.mkdir(parents=True, exist_ok=True)
    make_synthetic_mp4(master_path)
    master_bytes = master_path.read_bytes()
    master_sha = digest(master_path)
    master_size = len(master_bytes)

    vid_path = path_for(cfg, vid_id, "video")
    vid_path.parent.mkdir(parents=True, exist_ok=True)
    vid_path.write_bytes(master_bytes)
    vid_size = master_size

    ref_path = path_for(cfg, ref_id, "reference")
    ref_path.parent.mkdir(parents=True, exist_ok=True)
    ref_bytes = (REPO_ROOT / "public" / "result.webp").read_bytes()
    ref_path.write_bytes(ref_bytes)
    ref_size = len(ref_bytes)

    export_path = output_path(cfg, exp_id)
    export_path.write_bytes(master_bytes)
    export_sha = digest(export_path)
    export_size = export_path.stat().st_size

    settings_dict = {
        "identity_strength": 0.85,
        "expression_preservation": 0.95,
        "skin_tone_blending": 0.70,
        "facial_detail_enhancement": 0.55,
        "motion_consistency": 0.90,
        "edge_blending": 0.75,
        "lighting_correction": True,
        "flicker_reduction": True,
        "face_restoration": True,
        "restoration_strength": 0.45,
        "quality_preset": "balanced",
        "occlusion_protection": "enhanced",
    }
    output_opts = {
        "resolution": "Original",
        "frame_rate": "Original",
        "format": "MP4",
        "quality": "High",
        "aspect_ratio": "Original",
        "preserve_audio": True,
        "ai_generated_label": True,
    }
    assignments = [
        {
            "track_id": "track-1",
            "reference_id": ref_id,
            "detection_id": det_id,
            "face_index": 0,
        }
    ]
    benchmark = {
        "model": "ghost_1_256",
        "sha256": master_sha,
        "output_size_bytes": master_size,
        "device": "cpu",
        "execution_provider": "CPUExecutionProvider",
    }
    export_details = {
        "width": 384,
        "height": 256,
        "frames": 12,
        "duration": 0.48,
        "audio": True,
        "source_size": [384, 256],
        "passthrough": True,
        "preset": "balanced",
        "replaced_frames": 12,
        "skipped_frames": 0,
        "device": "CPU · file copy",
        "generation_device": "cpu",
        "audio_note": None,
        "restoration_rejected": 0,
        "max_pts_error": 0.0,
        "audio_samples": 13230,
        "size_bytes": export_size,
        "sha256": export_sha,
    }

    with db(cfg, True) as c:
        c.execute(
            """INSERT INTO media(id,owner,kind,mime,size,width,height,duration,fps,has_audio,created_at,expires_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (vid_id, owner, "video", "video/mp4", vid_size, 384, 256, 0.48, 25.0, 1, ts, expires),
        )
        c.execute(
            """INSERT INTO media(id,owner,kind,mime,size,width,height,duration,fps,has_audio,created_at,expires_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ref_id, owner, "reference", "image/webp", ref_size, 635, 840, None, None, 0, ts, expires),
        )
        c.execute("INSERT INTO reference_photographs(id,created_at) VALUES(?,?)", (ref_id, ts))
        c.execute(
            "INSERT INTO reference_choices(media_id,face_index,analysis) VALUES(?,?,?)",
            (ref_id, 0, json.dumps({"valid": True, "face_index": 0})),
        )
        c.execute(
            """INSERT INTO consent_records(id,owner,media_id,project_id,accepted,created_at)
               VALUES(?,?,?,NULL,1,?)""",
            (uid(), owner, vid_id, ts),
        )
        c.execute(
            """INSERT INTO consent_records(id,owner,media_id,project_id,accepted,created_at)
               VALUES(?,?,?,NULL,1,?)""",
            (uid(), owner, ref_id, ts),
        )
        c.execute(
            """INSERT INTO detection_jobs(id,owner,video_id,state,frames_done,frames_total,sample_fps,created_at,updated_at)
               VALUES(?,?,?,'completed',12,12,25.0,?,?)""",
            (det_id, owner, vid_id, ts, ts),
        )
        c.execute(
            """INSERT INTO face_tracks(
                   id,detection_id,owner,track_id,label,best_frame,best_time,confidence,
                   uncertainty_score,appearance_count,total_duration,bbox,bbox_norm,
                   segments,quality_flags,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                uid(),
                det_id,
                owner,
                "track-1",
                "Face 1",
                0,
                0.0,
                0.95,
                0.02,
                12,
                0.48,
                json.dumps([10, 10, 80, 80]),
                json.dumps([0.1, 0.1, 0.2, 0.3]),
                json.dumps([{"start": 0.0, "end": 0.48, "uncertain": False}]),
                json.dumps([]),
                ts,
            ),
        )
        c.execute(
            """INSERT INTO projects(id,owner,name,video_id,start,end,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (proj_id, owner, "Synthetic Withdrawal Test", vid_id, 0.0, 0.48, ts, ts),
        )
        c.execute(
            """INSERT INTO face_assignments(id,project_id,owner,track_id,reference_id,created_at)
               VALUES(?,?,?,?,?,?)""",
            (assign_id, proj_id, owner, "track-1", ref_id, ts),
        )
        c.execute(
            "INSERT INTO assignment_sources(assignment_id,detection_id,face_index) VALUES(?,?,?)",
            (assign_id, det_id, 0),
        )
        c.execute(
            "INSERT INTO transformation_configs(project_id,settings,updated_at) VALUES(?,?,?)",
            (proj_id, json.dumps(settings_dict), ts),
        )
        c.execute(
            "INSERT INTO export_configs(project_id,settings,updated_at) VALUES(?,?,?)",
            (proj_id, json.dumps(output_opts), ts),
        )
        c.execute(
            """INSERT INTO consent_records(id,owner,media_id,project_id,accepted,created_at)
               VALUES(?,?,NULL,?,1,?)""",
            (proj_consent_id, owner, proj_id, ts),
        )
        c.execute(
            """INSERT INTO generation_jobs(
                   id,owner,project_id,video_id,detection_id,state,assignments_json,settings_json,
                   start_sec,end_sec,preserve_audio,requested_device,active_device,execution_provider,
                   frames_done,frames_total,replaced_frames,skipped_frames,uncertain_frames,
                   fps,elapsed_ms,audio_preserved,output_media_id,output_rel,benchmark,created_at,updated_at
               ) VALUES(?,?,?,?,?,'completed',?,?,?,?,1,'cpu','cpu','CPUExecutionProvider',12,12,12,0,0,25.0,480.0,1,?,?,?,?,?)""",
            (
                job_id,
                owner,
                proj_id,
                vid_id,
                det_id,
                json.dumps(assignments),
                json.dumps(settings_dict),
                0.0,
                0.48,
                job_id,
                f"{job_id}.mp4",
                json.dumps(benchmark),
                ts,
                ts,
            ),
        )
        c.execute(
            "INSERT INTO generation_grants(job_id,grant_id,attested_at) VALUES(?,?,?)",
            (job_id, proj_consent_id, ts),
        )
        c.execute(
            "INSERT INTO generation_inputs(job_id,settings) VALUES(?,?)",
            (job_id, json.dumps(settings_dict)),
        )
        c.execute(
            """INSERT INTO exports(
                   id,owner,job_id,project_name,options,details,state,frames_done,
                   elapsed_ms,cancel,created_at,updated_at,expires_at
               ) VALUES(?,?,?,?,?,?,'completed',12,120.0,0,?,?,?)""",
            (
                exp_id,
                owner,
                job_id,
                "Synthetic Withdrawal Test",
                json.dumps(output_opts, sort_keys=True),
                json.dumps(export_details),
                ts,
                ts,
                expires,
            ),
        )
        c.execute("INSERT INTO export_grants(export_id,attested_at) VALUES(?,?)", (exp_id, ts))

    return {
        "owner": owner,
        "project_id": proj_id,
        "job_id": job_id,
        "export_id": exp_id,
    }


# ---------------------------------------------------------------------------
# 1. Performance reconciliation tests (Phase 3.11 exact figures + edge cases)
# ---------------------------------------------------------------------------


def test_reconcile_phase311_exact_figures():
    """Verify exact reconciliation of Phase 3.11 11.13 fps vs 10.07 fps vs 6.25 fps."""
    rec = reconcile_generation_timing(
        frames_processed=96,
        elapsed_ms=15352.31,
        load_ms=4514.35,
        reference_extract_ms=252.20,
        output_video_fps=24.0,
        timing_ms={
            "encode_ms": 1467.64,
            "audio_ms": 408.85,
            "finalize_ms": 382.07,
            "total_ms": 9530.67,
        },
        windows=[
            {
                "end": 96,
                "fps": 11.13,
                "ms_per_frame": {
                    "encode_ms": 14.617,
                    "audio_ms": 0.0,
                    "finalize_ms": 0.0,
                    "swap_ms": 55.657,
                },
            }
        ],
        export_elapsed_ms=1531.0,
        export_encode_s=0.992,
        export_validate_s=0.489,
    )
    assert rec["output_stream_fps"] == 24.0
    assert rec["cold_job_wall"]["reported_fps"] == 6.25
    assert rec["full_render"]["derived_fps"] == 10.07
    assert rec["full_render"]["derived"] is True

    win0 = rec["video_loop_windows"][0]
    assert win0["window_frames"] == 96
    assert win0["reported_fps"] == 11.13
    assert win0["implied_duration_s"] == pytest.approx(8.6253, abs=0.001)
    assert win0["audio_ms_per_frame_in_window"] == 0.0
    assert win0["finalize_ms_per_frame_in_window"] == 0.0

    post = rec["full_render"]["post_window_breakdown_ms"]
    assert post["h264_flush_ms"] == pytest.approx(64.41, abs=0.05)
    assert post["audio_ms"] == 408.85
    assert post["finalize_ms"] == 382.07
    # Post-window delta (~905.3 ms) explains the exact gap between 8.625 s and 9.531 s
    assert post["total_post_window_delta_ms"] == pytest.approx(905.37, abs=1.0)
    assert rec["export"]["elapsed_ms"] == 1531.0
    assert rec["export"]["derived_fps"] == 62.7


def test_reconcile_zero_and_missing_durations():
    """Zero or missing durations never divide by zero and report UNAVAILABLE explicitly."""
    rec = reconcile_generation_timing(
        frames_processed=96,
        elapsed_ms=0.0,
        timing_ms={"total_ms": 0.0},
        windows=[{"end": 96, "fps": 0.0, "ms_per_frame": {}}],
        output_video_fps=None,
        export_elapsed_ms=None,
    )
    assert rec["output_stream_fps"] == UNAVAILABLE
    assert rec["cold_job_wall"]["elapsed_ms"] == UNAVAILABLE
    assert rec["cold_job_wall"]["reported_fps"] == UNAVAILABLE
    assert rec["full_render"]["total_ms"] == UNAVAILABLE
    assert rec["full_render"]["derived_fps"] == UNAVAILABLE
    assert rec["video_loop_windows"][0]["reported_fps"] == UNAVAILABLE
    assert rec["video_loop_windows"][0]["implied_duration_s"] == UNAVAILABLE
    assert rec["export"]["elapsed_ms"] == UNAVAILABLE
    assert rec["export"]["derived_fps"] == UNAVAILABLE


def test_reconcile_multiple_rolling_timing_windows():
    """Multiple 120-frame rolling windows compute per-window frame deltas and durations."""
    rec = reconcile_generation_timing(
        frames_processed=216,
        elapsed_ms=24000.0,
        timing_ms={"total_ms": 20000.0, "audio_ms": 500.0, "finalize_ms": 400.0},
        windows=[
            {"end": 120, "fps": 10.0, "ms_per_frame": {"audio_ms": 0.0, "finalize_ms": 0.0}},
            {"end": 216, "fps": 12.0, "ms_per_frame": {"audio_ms": 0.0, "finalize_ms": 0.0}},
        ],
    )
    assert len(rec["video_loop_windows"]) == 2
    assert rec["video_loop_windows"][0]["window_frames"] == 120
    assert rec["video_loop_windows"][0]["implied_duration_s"] == 12.0
    assert rec["video_loop_windows"][1]["window_frames"] == 96
    assert rec["video_loop_windows"][1]["implied_duration_s"] == 8.0
    assert rec["full_render"]["derived_fps"] == 10.8
    assert rec["cold_job_wall"]["reported_fps"] == 9.0


# ---------------------------------------------------------------------------
# 2. Checkpointed evidence, redaction, and failure preservation tests
# ---------------------------------------------------------------------------


def test_late_failed_request_preserves_prior_checkpoints_and_closes_only_owned(tmp_path):
    """A late failure retains earlier stage evidence, preserves the exception, and runs owned cleanup."""
    closed: list[str] = []
    unrelated_resource = {"open": True}

    cp = EvidenceCheckpointer(
        test_mode="in_process_testclient",
        build_info={"bundle": "Studio-cthQxRGO.js"},
        base_dir=tmp_path,
        repo_root=REPO_ROOT,
    )
    cp.register_cleanup("disposable_browser", lambda: closed.append("disposable_browser"))
    cp.register_cleanup("disposable_server", lambda: closed.append("disposable_server"))

    with cp.stage("generation", units={"duration": "ms"}) as st:
        cp.set_provider("DmlExecutionProvider")
        cp.record_gpu(
            engine_peak_vram_mib=1957,
            external_samples=[{"mem_used_mib": 1900, "util_gpu_pct": 88}],
            sampler_available=True,
        )
        st["counters"] = {"frames_done": 96}

    with cp.stage("comparison", units={"drift": "ms"}) as st:
        cp.record_comparison(
            drift_samples_ms=[12.4, 24.8, 31.1],
            paused_before_drift_ms=0.0,
            paused_after_drift_ms=0.5,
            trim_offset_s=1.0,
            single_audible_track=True,
            ab_toggle_playhead_s=[2.0, 2.08, 2.21],
        )
        st["counters"] = {"samples": 3}

    with pytest.raises(RuntimeError, match="late fetch failed"):
        with cp.stage("withdrawal_access_control"):
            raise RuntimeError("late fetch failed")

    saved = json.loads(cp.checkpoint_path.read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
    assert saved["failure"]["stage"] == "withdrawal_access_control"
    assert saved["failure"]["error_type"] == "RuntimeError"
    assert "generation" in saved["stages"] and saved["stages"]["generation"]["status"] == "passed"
    assert "comparison" in saved["stages"] and saved["stages"]["comparison"]["status"] == "passed"
    assert saved["stages"]["withdrawal_access_control"]["status"] == "failed"
    assert saved["gpu"]["engine_peak_vram_mib"] == 1957
    assert saved["gpu"]["external_nvidia_smi"]["peak_mem_used_mib"] == 1900
    assert saved["comparison"]["max_playing_drift_ms"] == 31.1
    assert saved["comparison"]["historical_live_drift_note"] == HISTORICAL_LIVE_DRIFT_NOTE
    # LIFO cleanup closed ONLY test-owned resources
    assert closed == ["disposable_server", "disposable_browser"]
    assert unrelated_resource["open"] is True


def test_interrupted_evidence_write_preserves_previous_valid_checkpoint(tmp_path, monkeypatch):
    """An OSError during atomic replace leaves the prior valid checkpoint.json intact on disk."""
    cp = EvidenceCheckpointer(
        test_mode="simulated",
        build_info={"bundle": "candidate"},
        base_dir=tmp_path,
        repo_root=REPO_ROOT,
    )
    with cp.stage("interface") as st:
        st["counters"] = {"viewports": 5}

    before_bytes = cp.checkpoint_path.read_bytes()

    def boom_replace(src, dst):
        raise OSError("Simulated disk interruption during os.replace")

    monkeypatch.setattr("tests.verification_evidence.os.replace", boom_replace)
    with pytest.raises(OSError, match="Simulated disk interruption"):
        cp.checkpoint_stage("export", status="passed", elapsed_ms=100.0)

    # Prior committed checkpoint remains byte-for-byte valid and no temp files remain
    assert cp.checkpoint_path.read_bytes() == before_bytes
    saved = json.loads(cp.checkpoint_path.read_text(encoding="utf-8"))
    assert saved["stages"]["interface"]["status"] == "passed"
    assert "export" not in saved["stages"]
    assert list(cp.run_dir.glob("*.tmp")) == []


def test_missing_gpu_sampler_keeps_engine_vram_separate(tmp_path):
    """Unavailable external nvidia-smi is marked UNAVAILABLE without erasing engine VRAM."""
    cp = EvidenceCheckpointer(
        test_mode="in_process_testclient",
        build_info={"bundle": "Studio-cthQxRGO.js"},
        base_dir=tmp_path,
        repo_root=REPO_ROOT,
    )
    cp.record_gpu(engine_peak_vram_mib=1957, external_samples=None, sampler_available=False)
    final = cp.finalize_success()
    assert final["status"] == "passed"
    assert final["gpu"]["engine_peak_vram_mib"] == 1957
    assert final["gpu"]["external_nvidia_smi"]["status"] == UNAVAILABLE
    assert final["gpu"]["external_nvidia_smi"]["peak_mem_used_mib"] == UNAVAILABLE
    assert final["gpu"]["external_nvidia_smi"]["peak_util_gpu_pct"] == UNAVAILABLE


def test_evidence_redaction_and_outside_git_guard(tmp_path):
    """Rejects run directories inside Git and redacts secrets, headers, cookies, URIs, and model hashes."""
    with pytest.raises(ValueError, match="outside the Git repository"):
        EvidenceCheckpointer(
            test_mode="simulated",
            build_info={},
            base_dir=REPO_ROOT / "backend",
            repo_root=REPO_ROOT,
        )

    secret_key = "ab" * 32
    model_hash = "cd" * 32
    cp = EvidenceCheckpointer(
        test_mode="simulated",
        build_info={"model_sha256": model_hash},
        base_dir=tmp_path,
        repo_root=REPO_ROOT,
    )
    cp.checkpoint_stage(
        "privacy_probe",
        status="passed",
        elapsed_ms=12.5,
        details={
            "X-Workspace-Key": secret_key,
            "X-CSRF-Token": "csrf-secret-value",
            "Cookie": "morphix_ws=supersecret",
            "Authorization": "Bearer topsecret",
            "embedding": [0.1, 0.2, 0.3],
            "preview_uri": "blob:http://127.0.0.1:5174/1234",
            "thumb_uri": "data:image/jpeg;base64,/9j/4AAQ",
            "raw_row": {"id": "row-1", "owner": secret_key},
            "media_bytes": b"\x00\x01\x02",
        },
    )
    raw_text = cp.checkpoint_path.read_text(encoding="utf-8")
    assert secret_key not in raw_text
    assert model_hash not in raw_text
    assert "csrf-secret-value" not in raw_text
    assert "supersecret" not in raw_text
    assert "topsecret" not in raw_text
    assert "blob:http" not in raw_text
    assert "data:image/jpeg" not in raw_text
    assert "row-1" not in raw_text


def test_successful_synthetic_checkpoint_run(tmp_path):
    """Complete synthetic run records passed status, units, drift samples, and historical note."""
    cp = EvidenceCheckpointer(
        test_mode="simulated",
        build_info={"bundle": "Studio-cthQxRGO.js"},
        base_dir=tmp_path,
        repo_root=REPO_ROOT,
    )
    cp.set_provider("DmlExecutionProvider")
    with cp.stage("synthetic_preview", units={"drift": "ms"}) as st:
        cp.record_comparison(
            drift_samples_ms=[10.2, 42.4, 71.32],
            paused_before_drift_ms=0.0,
            paused_after_drift_ms=0.0,
            trim_offset_s=1.0,
            single_audible_track=True,
        )
        st["counters"] = {"viewports_checked": 6}
    final = cp.finalize_success()
    assert final["status"] == "passed"
    assert final["finished_utc"] is not None
    assert final["comparison"]["max_playing_drift_ms"] == 71.32
    assert final["comparison"]["historical_live_drift_note"] == HISTORICAL_LIVE_DRIFT_NOTE


# ---------------------------------------------------------------------------
# 3. Frontend request contract & in-process FastAPI TestClient withdrawal tests
# ---------------------------------------------------------------------------


def test_frontend_client_uses_canonical_workspace_and_csrf_headers():
    """Verify src/api/client.js preserves X-Workspace-Key, X-CSRF-Token, and safe fetch options."""
    client_js = (REPO_ROOT / "src" / "api" / "client.js").read_text(encoding="utf-8")
    assert f'reqHeaders["{WORKSPACE_HEADER}"] = workspaceKey' in client_js
    assert f'reqHeaders["{CSRF_HEADER}"] = csrf' in client_js
    assert 'credentials: "omit"' in client_js
    assert 'cache: "no-store"' in client_js
    assert 'redirect: "error"' in client_js
    assert "X-Morphix-Workspace" not in client_js


def test_in_process_cors_workspace_and_withdrawal_lifecycle(tmp_path):
    """In-process TestClient proof: CORS contract, valid access -> withdrawal -> 403 denial."""
    ws_key = "a" * 64
    other_key = "b" * 64
    cfg = Settings(storage=tmp_path)
    seeded = _seed_completed_job_and_export(cfg, ws_key)
    jid = seeded["job_id"]
    eid = seeded["export_id"]
    pid = seeded["project_id"]
    origin_hdr = {"Origin": "http://127.0.0.1:5174"}

    with TestClient(
        create_app(cfg),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 54120),
    ) as client:
        # 1. Production CORS accepts X-Workspace-Key and rejects legacy X-Morphix-Workspace
        ok_preflight = client.options(
            f"/api/v1/jobs/{jid}/output",
            headers={
                **origin_hdr,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": WORKSPACE_HEADER,
            },
        )
        assert ok_preflight.status_code == 200
        assert WORKSPACE_HEADER.lower() in ok_preflight.headers.get(
            "access-control-allow-headers", ""
        ).lower()

        bad_preflight = client.options(
            f"/api/v1/jobs/{jid}/output",
            headers={
                **origin_hdr,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "X-Morphix-Workspace",
            },
        )
        assert bad_preflight.status_code == 400

        # 2. Missing or wrong workspace cannot read the result BEFORE withdrawal
        assert client.get(f"/api/v1/jobs/{jid}/output?access_only=true").status_code == 401
        assert client.get(f"/api/v1/jobs/{jid}/output").status_code == 401
        assert client.get(f"/api/v1/exports/{eid}/download").status_code == 401
        assert client.get("/api/v1/exports").status_code == 401

        other_hdr = {**origin_hdr, WORKSPACE_HEADER: other_key}
        assert client.get(f"/api/v1/jobs/{jid}/output?access_only=true", headers=other_hdr).status_code == 404
        assert client.get(f"/api/v1/jobs/{jid}/output", headers=other_hdr).status_code == 404
        assert client.get(f"/api/v1/exports/{eid}/download", headers=other_hdr).status_code == 404
        assert client.get("/api/v1/exports", headers=other_hdr).json()["items"] == []

        # 3. Same workspace has valid access BEFORE withdrawal
        same_hdr = {**origin_hdr, WORKSPACE_HEADER: ws_key}
        assert client.get(f"/api/v1/jobs/{jid}/output?access_only=true", headers=same_hdr).status_code == 204
        r_prev = client.get(f"/api/v1/jobs/{jid}/output", headers=same_hdr)
        assert r_prev.status_code == 200 and r_prev.headers["content-type"].startswith("video/mp4")
        r_exp = client.get(f"/api/v1/exports/{eid}/download", headers=same_hdr)
        assert r_exp.status_code == 200 and r_exp.headers["content-type"].startswith("video/mp4")
        before_items = client.get("/api/v1/exports", headers=same_hdr).json()["items"]
        assert len(before_items) == 1 and before_items[0]["id"] == eid and before_items[0]["state"] == "completed"

        # 4. Withdraw consent for the exact same workspace
        r_withdraw = client.patch(f"/api/v1/projects/{pid}", headers=same_hdr, json={"consent": False})
        assert r_withdraw.status_code == 200
        assert r_withdraw.json()["consent"] is False

        # 5. Same workspace is denied (403) on preview, preview download, export download,
        #    and export history switches to `unavailable`
        r_after_probe = client.get(f"/api/v1/jobs/{jid}/output?access_only=true", headers=same_hdr)
        r_after_prev = client.get(f"/api/v1/jobs/{jid}/output", headers=same_hdr)
        r_after_exp = client.get(f"/api/v1/exports/{eid}/download", headers=same_hdr)
        assert r_after_probe.status_code == 403
        assert r_after_prev.status_code == 403
        assert r_after_exp.status_code == 403
        assert "permission" in r_after_probe.json()["error"]["message"].lower()

        after_items = client.get("/api/v1/exports", headers=same_hdr).json()["items"]
        assert len(after_items) == 1 and after_items[0]["id"] == eid and after_items[0]["state"] == "unavailable"


def test_cookie_and_csrf_preserved_across_withdrawal(tmp_path):
    """Cookie + CSRF strict-session flow enforces CSRF on withdrawal and denies access afterward."""
    cfg = Settings(storage=tmp_path, strict_sessions=True, session_cookie_enabled=True)
    origin_hdr = {"Origin": "http://127.0.0.1:5174"}
    with TestClient(
        create_app(cfg),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 54121),
    ) as client:
        sess = client.post("/api/v1/session", headers=origin_hdr)
        assert sess.status_code == 201
        body = sess.json()
        ws_key = body["workspace_key"]
        csrf_token = body["csrf_token"]
        seeded = _seed_completed_job_and_export(cfg, ws_key)
        jid, eid, pid = seeded["job_id"], seeded["export_id"], seeded["project_id"]

        # Valid access using cookie only on GET
        assert client.get(f"/api/v1/jobs/{jid}/output?access_only=true", headers=origin_hdr).status_code == 204
        # Withdrawal via cookie WITHOUT CSRF token must be rejected (403)
        no_csrf = client.patch(f"/api/v1/projects/{pid}", headers=origin_hdr, json={"consent": False})
        assert no_csrf.status_code == 403
        # Still authorized because withdrawal was rejected
        assert client.get(f"/api/v1/jobs/{jid}/output?access_only=true", headers=origin_hdr).status_code == 204

        # Withdrawal WITH valid CSRF token succeeds and revokes preview + export access
        with_csrf = client.patch(
            f"/api/v1/projects/{pid}",
            headers={**origin_hdr, CSRF_HEADER: csrf_token},
            json={"consent": False},
        )
        assert with_csrf.status_code == 200
        assert client.get(f"/api/v1/jobs/{jid}/output?access_only=true", headers=origin_hdr).status_code == 403
        assert client.get(f"/api/v1/exports/{eid}/download", headers=origin_hdr).status_code == 403
        items = client.get("/api/v1/exports", headers=origin_hdr).json()["items"]
        assert items and items[0]["state"] == "unavailable"


def test_repaired_scratch_harness_uses_correct_header_and_checkpointer():
    """Guard against regression if the Phase 3.11/3.12 scratch harness exists on disk."""
    scratch = Path(
        r"C:\Users\ravik\.gemini\antigravity\brain\1397914c-aafe-46ed-9c88-2897ceaaf975\scratch\live_p311_verify.py"
    )
    if not scratch.is_file():
        pytest.skip("Scratch harness not present in this environment")
    src = scratch.read_text(encoding="utf-8")
    assert "X-Morphix-Workspace" not in src
    assert "WORKSPACE_HEADER" in src
    assert "EvidenceCheckpointer" in src
    assert "reconcile_generation_timing" in src
    assert str(uuid4()) != ""  # trivial sanity
