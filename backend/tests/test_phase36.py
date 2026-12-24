"""Phase 3.6 regression tests: 5-image Trivy scan completeness, container hardening, & honesty gates."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from container_scan import (
    REQUIRED_STAGING_IMAGES,
    ContainerScanValidationError,
    summarize_trivy_json,
    validate_five_image_scan_report,
)

ROOT = Path(__file__).resolve().parents[2]


def _synthetic_complete_report() -> dict:
    images = {}
    for idx, (name, _) in enumerate(REQUIRED_STAGING_IMAGES):
        images[name] = {
            "image": name,
            "image_id": f"sha256:{str(idx) * 64}",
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


def test_five_image_scan_validator_rejects_omitted_s3_or_any_missing_image():
    """Regression for Phase 3.5 G10 gap: omitting morphix-staging-s3:latest MUST fail loudly."""
    complete = _synthetic_complete_report()
    verdict = validate_five_image_scan_report(complete, fail_on_critical=True, fail_on_fixable_high=True)
    assert verdict["valid"] is True
    assert verdict["images_scanned"] == 5
    assert verdict["policy_passed"] is True

    # Specifically verify omitting morphix-staging-s3:latest raises ContainerScanValidationError
    omitted_s3 = copy.deepcopy(complete)
    del omitted_s3["images"]["morphix-staging-s3:latest"]
    with pytest.raises(ContainerScanValidationError, match="morphix-staging-s3:latest"):
        validate_five_image_scan_report(omitted_s3)

    # Verify omitting ANY of the 5 required images raises ContainerScanValidationError
    for img_name, _ in REQUIRED_STAGING_IMAGES:
        broken = copy.deepcopy(complete)
        del broken["images"][img_name]
        with pytest.raises(ContainerScanValidationError, match=img_name):
            validate_five_image_scan_report(broken)


def test_five_image_scan_validator_requires_immutable_sha256_and_enforces_severity_policy():
    """Verify immutable image IDs, DB metadata, CRITICAL blocking, and fixable HIGH blocking."""
    complete = _synthetic_complete_report()

    # Missing immutable sha256 image_id must fail
    bad_id = copy.deepcopy(complete)
    bad_id["images"]["morphix-backend:staging"]["image_id"] = "latest"
    with pytest.raises(ContainerScanValidationError, match="image_id"):
        validate_five_image_scan_report(bad_id)

    # Missing DB timestamp must fail
    bad_meta = copy.deepcopy(complete)
    bad_meta["db_updated_at"] = ""
    with pytest.raises(ContainerScanValidationError, match="db_updated_at"):
        validate_five_image_scan_report(bad_meta)

    # CRITICAL finding fails policy
    with_crit = copy.deepcopy(complete)
    with_crit["images"]["morphix-backend:staging"]["counts"]["CRITICAL"] = 1
    v_crit = validate_five_image_scan_report(with_crit, fail_on_critical=True)
    assert v_crit["policy_passed"] is False
    assert any("CRITICAL" in r for r in v_crit["reasons"])

    # Fixable HIGH fails policy when fail_on_fixable_high=True
    with_fix_high = copy.deepcopy(complete)
    with_fix_high["images"]["morphix-staging-s3:latest"]["counts"]["HIGH"] = 1
    with_fix_high["images"]["morphix-staging-s3:latest"]["fixable_high"] = 1
    v_fix = validate_five_image_scan_report(with_fix_high, fail_on_fixable_high=True)
    assert v_fix["policy_passed"] is False
    assert any("fixable HIGH" in r for r in v_fix["reasons"])

    # summarize_trivy_json distinguishes app vs OS and fixable vs unfixed accurately
    raw_trivy = {
        "Results": [
            {
                "Target": "usr/local/bin/versitygw",
                "Type": "gobinary",
                "Vulnerabilities": [
                    {
                        "VulnerabilityID": "CVE-2026-97044",
                        "Severity": "HIGH",
                        "PkgName": "stdlib",
                        "InstalledVersion": "1.27.4",
                        "FixedVersion": "1.27.5",
                        "Title": "Go stdlib issue",
                    }
                ],
            },
            {
                "Target": "debian 13.8",
                "Type": "debian",
                "Vulnerabilities": [
                    {
                        "VulnerabilityID": "CVE-2025-99999",
                        "Severity": "HIGH",
                        "PkgName": "libexpat1",
                        "InstalledVersion": "2.9.0-1~deb13u1",
                        "FixedVersion": "",
                        "Title": "Unfixed upstream OS issue",
                    }
                ],
            },
        ]
    }
    summary = summarize_trivy_json("morphix-test:latest", "sha256:" + "a" * 64, raw_trivy)
    assert summary["total_findings"] == 2
    assert summary["unique_cves"] == 2
    assert summary["app_findings"] == 1
    assert summary["os_findings"] == 1
    assert summary["fixable_high"] == 1
    assert summary["unfixed_high"] == 1


def test_phase36_hardened_dockerfiles_and_verify_release_script():
    """Verify Distroless backend, verified Go 1.27.5 VersityGW commit pin, and 5-image CI script."""
    backend_df = (ROOT / "deploy" / "Dockerfile.backend").read_text(encoding="utf-8")
    assert "gcr.io/distroless/cc-debian13@sha256:" in backend_df
    assert "USER 65532:65532" in backend_df
    assert "MORPHIX_DISTROLESS_RUNTIME_OK" in backend_df

    s3_df = (ROOT / "deploy" / "Dockerfile.s3").read_text(encoding="utf-8")
    assert "golang:alpine@sha256:" in s3_df
    assert "830eaa9e09dc69ac2c9305d27bc1682d264f83c9" in s3_df
    assert "golang.org/x/net@v0.64.0" in s3_df
    assert "FROM scratch" in s3_df

    verify_ps1 = (ROOT / "verify-release.ps1").read_text(encoding="utf-8")
    assert "container_scan.py" in verify_ps1
    assert "--fail-on-fixable-high" in verify_ps1
