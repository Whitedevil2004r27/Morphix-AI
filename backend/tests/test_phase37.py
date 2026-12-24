"""Phase 3.7 regression tests: copied-library reconciliation, missing evidence, & PostgreSQL-only Distroless build."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from container_scan import (
    REQUIRED_STAGING_IMAGES,
    ContainerScanValidationError,
    reconcile_copied_libraries_and_evidence,
)

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_SHA = "a" * 64
SAMPLE_IMG_ID = "sha256:" + "1" * 64


def _clean_scan_report() -> dict:
    images = {}
    for idx, (name, _) in enumerate(REQUIRED_STAGING_IMAGES):
        images[name] = {
            "image": name,
            "image_id": SAMPLE_IMG_ID if name == "morphix-backend:staging" else f"sha256:{str(idx + 2) * 64}",
            "total_findings": 0,
            "unique_cves": 0,
            "counts": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "UNKNOWN": 0},
            "fixable_critical": 0,
            "fixable_high": 0,
            "unfixed_critical": 0,
            "unfixed_high": 0,
            "app_findings": 0,
            "os_findings": 0,
            "critical_high_details": [],
        }
    return {
        "scanner_image": "aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36",
        "scanner_version": "0.77.0",
        "db_updated_at": "2026-12-21 13:07:03 UTC",
        "scanned_at_utc": "2026-12-22T00:00:00+00:00",
        "unique_cves_across_all_images": 0,
        "images": images,
    }


def _clean_sbom() -> dict:
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "components": [
            {
                "type": "library",
                "name": "libffi8",
                "version": "3.4.8-2",
                "hashes": [{"alg": "SHA-256", "content": SAMPLE_SHA}],
            }
        ],
    }


def _clean_evidence() -> dict:
    return {
        "image_id": SAMPLE_IMG_ID,
        "manifest_libraries": [
            {
                "soname": "libffi.so.8",
                "installed_path": "/usr/lib/x86_64-linux-gnu/libffi.so.8.1.4",
                "sha256": SAMPLE_SHA,
                "debian_package": "libffi8",
                "source_package": "libffi",
                "version": "3.4.8-2",
                "architecture": "amd64",
                "dpkg_status_file": "/var/lib/dpkg/status.d/libffi8",
                "dpkg_status_present": True,
            }
        ],
        "actual_shipped_files": {
            "/usr/lib/x86_64-linux-gnu/libffi.so.8.1.4": SAMPLE_SHA,
        },
        "additional_package_findings": [],
    }


def test_reconcile_copied_libraries_clean_pass():
    res = reconcile_copied_libraries_and_evidence(
        _clean_scan_report(),
        sbom_doc=_clean_sbom(),
        copied_libs_evidence=_clean_evidence(),
    )
    assert res["reconciled"] is True
    assert res["copied_libraries_verified"] == 1
    assert res["g10_clean_eligible"] is True
    assert res["blocking_reasons"] == []


def test_reconcile_rejects_untracked_copied_library():
    ev = _clean_evidence()
    ev["actual_shipped_files"]["/usr/lib/x86_64-linux-gnu/libsqlite3.so.0.8.6"] = "b" * 64
    with pytest.raises(ContainerScanValidationError, match="Untracked copied library"):
        reconcile_copied_libraries_and_evidence(
            _clean_scan_report(), sbom_doc=_clean_sbom(), copied_libs_evidence=ev
        )


def test_reconcile_rejects_missing_version():
    ev = _clean_evidence()
    ev["manifest_libraries"][0]["version"] = ""
    with pytest.raises(ContainerScanValidationError, match="Missing or unknown version"):
        reconcile_copied_libraries_and_evidence(
            _clean_scan_report(), sbom_doc=_clean_sbom(), copied_libs_evidence=ev
        )


def test_reconcile_rejects_image_id_and_file_hash_mismatch():
    # Image ID mismatch
    ev_img = _clean_evidence()
    ev_img["image_id"] = "sha256:" + "9" * 64
    with pytest.raises(ContainerScanValidationError, match="Image ID mismatch"):
        reconcile_copied_libraries_and_evidence(
            _clean_scan_report(), sbom_doc=_clean_sbom(), copied_libs_evidence=ev_img
        )

    # Shipped binary SHA-256 mismatch against manifest
    ev_sha = _clean_evidence()
    ev_sha["actual_shipped_files"]["/usr/lib/x86_64-linux-gnu/libffi.so.8.1.4"] = "c" * 64
    with pytest.raises(ContainerScanValidationError, match="SHA-256 mismatch"):
        reconcile_copied_libraries_and_evidence(
            _clean_scan_report(), sbom_doc=_clean_sbom(), copied_libs_evidence=ev_sha
        )

    # SBOM hash mismatch against shipped binary
    sbom_bad = copy.deepcopy(_clean_sbom())
    sbom_bad["components"][0]["hashes"][0]["content"] = "d" * 64
    with pytest.raises(ContainerScanValidationError, match="SBOM SHA-256 mismatch"):
        reconcile_copied_libraries_and_evidence(
            _clean_scan_report(), sbom_doc=sbom_bad, copied_libs_evidence=_clean_evidence()
        )


def test_reconcile_blocks_g10_on_unresolved_additional_high_despite_clean_scanner():
    ev = _clean_evidence()
    ev["additional_package_findings"] = [
        {
            "id": "CVE-2026-119373",
            "pkg": "libsqlite3-0",
            "severity": "HIGH",
            "status": "unresolved",
        }
    ]
    res = reconcile_copied_libraries_and_evidence(
        _clean_scan_report(), sbom_doc=_clean_sbom(), copied_libs_evidence=ev
    )
    assert res["scanner_high"] == 0
    assert res["additional_unresolved_high"] == 1
    assert res["g10_clean_eligible"] is False
    assert any("unresolved additional HIGH" in r for r in res["blocking_reasons"])


def test_reconcile_fails_closed_on_missing_evidence_or_missing_dpkg_status():
    with pytest.raises(ContainerScanValidationError, match="Missing copied-library"):
        reconcile_copied_libraries_and_evidence(
            _clean_scan_report(), sbom_doc=_clean_sbom(), copied_libs_evidence=None
        )

    with pytest.raises(ContainerScanValidationError, match="CycloneDX SBOM"):
        reconcile_copied_libraries_and_evidence(
            _clean_scan_report(), sbom_doc=None, copied_libs_evidence=_clean_evidence()
        )

    ev_no_dpkg = _clean_evidence()
    ev_no_dpkg["manifest_libraries"][0]["dpkg_status_present"] = False
    with pytest.raises(ContainerScanValidationError, match="dpkg/status.d"):
        reconcile_copied_libraries_and_evidence(
            _clean_scan_report(), sbom_doc=_clean_sbom(), copied_libs_evidence=ev_no_dpkg
        )


def test_phase37_dockerfile_omits_sqlite_and_libuuid_and_exports_dpkg_status():
    backend_df = (ROOT / "deploy" / "Dockerfile.backend").read_text(encoding="utf-8")
    assert "_sqlite3*.so" in backend_df
    assert "_uuid*.so" in backend_df
    assert "copied_libs_manifest.json" in backend_df
    assert "/var/lib/dpkg/status.d/" in backend_df
    assert "libsqlite3.so.0" not in backend_df
    assert "libuuid.so.1" not in backend_df

    verify_ps1 = (ROOT / "verify-release.ps1").read_text(encoding="utf-8")
    assert "--reconcile-copied-libs" in verify_ps1
    assert "--sbom-path" in verify_ps1
