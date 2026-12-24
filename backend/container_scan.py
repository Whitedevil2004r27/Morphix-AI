"""Authoritative 5-image container vulnerability scan & copied-library reconciliation (Phase 3.7).

Prevents silent omission of any staging container image (including morphix-staging-s3:latest),
records Trivy version, vulnerability DB timestamp, immutable image IDs, severity counts,
unique CVE counts, fixable vs. unfixed counts, and application vs. OS findings, AND reconciles
every copied runtime shared library against the built image's SHA-256 manifest, dpkg status,
CycloneDX SBOM, and additional out-of-scanner advisories.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TRIVY_IMAGE_PINNED = (
    "aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36"
)

REQUIRED_STAGING_IMAGES: tuple[tuple[str, str], ...] = (
    ("morphix-backend:staging", "backend.json"),
    ("morphix-staging-frontend:latest", "frontend.json"),
    ("morphix-staging-postgres:16", "postgres.json"),
    ("morphix-staging-valkey:8", "valkey.json"),
    ("morphix-staging-s3:latest", "s3.json"),
)


class ContainerScanValidationError(ValueError):
    """Raised when a 5-image container scan or copied-library reconciliation fails."""


def summarize_trivy_json(image_name: str, image_id: str, raw: dict[str, Any]) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    unique_cves: set[str] = set()
    app_counts: Counter[str] = Counter()
    os_counts: Counter[str] = Counter()
    fixable_by_sev: Counter[str] = Counter()
    unfixed_by_sev: Counter[str] = Counter()
    findings: list[dict[str, Any]] = []

    for res in raw.get("Results") or []:
        tgt = str(res.get("Target") or "")
        rtype = str(res.get("Type") or "")
        is_os = rtype in ("debian", "alpine", "ubuntu", "redhat", "apk", "dpkg")
        for v in res.get("Vulnerabilities") or []:
            sev = str(v.get("Severity") or "UNKNOWN").upper()
            cid = str(v.get("VulnerabilityID") or "")
            fixed = str(v.get("FixedVersion") or "").strip()
            counts[sev] += 1
            unique_cves.add(cid)
            if is_os:
                os_counts[sev] += 1
            else:
                app_counts[sev] += 1
            if fixed:
                fixable_by_sev[sev] += 1
            else:
                unfixed_by_sev[sev] += 1
            if sev in ("CRITICAL", "HIGH"):
                findings.append(
                    {
                        "id": cid,
                        "severity": sev,
                        "pkg": v.get("PkgName"),
                        "installed": v.get("InstalledVersion"),
                        "fixed": fixed or "unfixed",
                        "target": tgt,
                        "type": rtype,
                        "title": str(v.get("Title") or "")[:100],
                    }
                )

    return {
        "image": image_name,
        "image_id": image_id,
        "total_findings": sum(counts.values()),
        "unique_cves": len(unique_cves),
        "counts": {
            "CRITICAL": counts["CRITICAL"],
            "HIGH": counts["HIGH"],
            "MEDIUM": counts["MEDIUM"],
            "LOW": counts["LOW"],
            "UNKNOWN": counts["UNKNOWN"],
        },
        "fixable_critical": fixable_by_sev["CRITICAL"],
        "fixable_high": fixable_by_sev["HIGH"],
        "unfixed_critical": unfixed_by_sev["CRITICAL"],
        "unfixed_high": unfixed_by_sev["HIGH"],
        "app_findings": sum(app_counts.values()),
        "os_findings": sum(os_counts.values()),
        "critical_high_details": findings,
    }


def validate_five_image_scan_report(
    report: dict[str, Any],
    *,
    required_images: tuple[str, ...] = tuple(name for name, _ in REQUIRED_STAGING_IMAGES),
    fail_on_critical: bool = True,
    fail_on_fixable_high: bool = False,
) -> dict[str, Any]:
    """Validate that ALL 5 staging images were scanned with valid metadata and zero omissions."""
    if not isinstance(report, dict):
        raise ContainerScanValidationError("Scan report must be a JSON object")
    for meta_field in ("scanner_image", "scanner_version", "db_updated_at", "scanned_at_utc"):
        if not str(report.get(meta_field) or "").strip():
            raise ContainerScanValidationError(f"Missing required scan metadata: {meta_field}")

    images = report.get("images")
    if not isinstance(images, dict):
        raise ContainerScanValidationError("Scan report missing 'images' map")

    missing = [img for img in required_images if img not in images]
    if missing:
        raise ContainerScanValidationError(
            f"Incomplete container scan — omitted required staging image(s): {', '.join(missing)}"
        )

    total_crit = 0
    total_high = 0
    total_fixable_high = 0
    total_findings = 0
    for img in required_images:
        entry = images[img]
        if not isinstance(entry, dict):
            raise ContainerScanValidationError(f"Malformed scan entry for {img}")
        img_id = str(entry.get("image_id") or "")
        if not img_id.startswith("sha256:") or len(img_id) < 20:
            raise ContainerScanValidationError(f"Missing immutable sha256 image_id for {img}")
        cnt = entry.get("counts") or {}
        total_crit += int(cnt.get("CRITICAL", 0))
        total_high += int(cnt.get("HIGH", 0))
        total_fixable_high += int(entry.get("fixable_high", 0))
        total_findings += int(entry.get("total_findings", 0))

    passed = True
    reasons: list[str] = []
    if fail_on_critical and total_crit > 0:
        passed = False
        reasons.append(f"{total_crit} CRITICAL finding(s) remain")
    if fail_on_fixable_high and total_fixable_high > 0:
        passed = False
        reasons.append(f"{total_fixable_high} fixable HIGH finding(s) remain")

    return {
        "valid": True,
        "images_scanned": len(required_images),
        "total_findings": total_findings,
        "total_critical": total_crit,
        "total_high": total_high,
        "total_fixable_high": total_fixable_high,
        "policy_passed": passed,
        "reasons": reasons,
    }


def reconcile_copied_libraries_and_evidence(
    report: dict[str, Any],
    *,
    sbom_doc: dict[str, Any] | None,
    copied_libs_evidence: dict[str, Any] | None,
    target_image: str = "morphix-backend:staging",
) -> dict[str, Any]:
    """Reconcile shipped copied shared libraries against the image manifest, SBOM, and advisories.

    Fails closed (raises ContainerScanValidationError or marks g10_clean_eligible=False) on:
      - missing copied-library evidence or missing SBOM
      - image_id mismatch between scan report and inspected image evidence
      - any untracked shipped shared library not present in manifest or SBOM
      - missing/unknown package version
      - SHA-256 hash mismatch between shipped file, manifest, or SBOM
      - missing dpkg_status_file coverage
      - any unresolved CRITICAL or HIGH advisory in additional_package_findings even if Trivy reports 0
    """
    base_verdict = validate_five_image_scan_report(
        report, fail_on_critical=True, fail_on_fixable_high=True
    )

    if not isinstance(sbom_doc, dict) or sbom_doc.get("bomFormat") != "CycloneDX":
        raise ContainerScanValidationError("Missing or invalid CycloneDX SBOM document")
    sbom_components = sbom_doc.get("components")
    if not isinstance(sbom_components, list) or not sbom_components:
        raise ContainerScanValidationError("SBOM document contains no components")

    if not isinstance(copied_libs_evidence, dict):
        raise ContainerScanValidationError(
            "Missing copied-library reconciliation evidence; cannot verify G10 cleanly"
        )

    ev_image_id = str(copied_libs_evidence.get("image_id") or "")
    scan_image_id = str((report.get("images") or {}).get(target_image, {}).get("image_id") or "")
    if not ev_image_id.startswith("sha256:") or ev_image_id != scan_image_id:
        raise ContainerScanValidationError(
            f"Image ID mismatch for {target_image}: evidence={ev_image_id!r} vs scan={scan_image_id!r}"
        )

    manifest_libs = copied_libs_evidence.get("manifest_libraries")
    actual_files = copied_libs_evidence.get("actual_shipped_files")
    if not isinstance(manifest_libs, list) or not isinstance(actual_files, dict):
        raise ContainerScanValidationError(
            "Copied-library evidence missing 'manifest_libraries' list or 'actual_shipped_files' map"
        )

    # Index SBOM entries by Debian package name and by explicit copied-library path/hash
    sbom_by_pkg: dict[str, list[dict[str, Any]]] = {}
    for comp in sbom_components:
        name = str(comp.get("name") or "").strip()
        if name:
            sbom_by_pkg.setdefault(name, []).append(comp)

    manifest_by_path: dict[str, dict[str, Any]] = {}
    for item in manifest_libs:
        if not isinstance(item, dict):
            raise ContainerScanValidationError("Malformed copied-library manifest entry")
        path = str(item.get("installed_path") or "").strip()
        pkg = str(item.get("debian_package") or "").strip()
        ver = str(item.get("version") or "").strip()
        sha = str(item.get("sha256") or "").strip().lower()
        if not path or not pkg:
            raise ContainerScanValidationError(f"Copied-library entry missing path/package: {item}")
        if not ver or ver.lower() in ("unknown", "none", "n/a"):
            raise ContainerScanValidationError(
                f"Missing or unknown version for copied library {pkg} ({path})"
            )
        if len(sha) != 64:
            raise ContainerScanValidationError(f"Invalid SHA-256 in manifest for {pkg} ({path})")
        if not item.get("dpkg_status_present", False):
            raise ContainerScanValidationError(
                f"Copied library {pkg} ({path}) is missing verified /var/lib/dpkg/status.d/ coverage"
            )
        manifest_by_path[path] = item

    # Every actual shipped non-base shared library MUST be tracked in the manifest with matching SHA-256
    for shipped_path, actual_sha in sorted(actual_files.items()):
        if shipped_path not in manifest_by_path:
            raise ContainerScanValidationError(
                f"Untracked copied library present in {target_image}: {shipped_path}"
            )
        expected_sha = str(manifest_by_path[shipped_path]["sha256"]).lower()
        if str(actual_sha).lower() != expected_sha:
            raise ContainerScanValidationError(
                f"SHA-256 mismatch for {shipped_path}: actual={actual_sha} vs manifest={expected_sha}"
            )

    # Every manifest library MUST exist in actual_files and match SBOM package + version (+ hash if recorded)
    reconciled_libs: list[dict[str, Any]] = []
    for path, item in sorted(manifest_by_path.items()):
        if path not in actual_files:
            raise ContainerScanValidationError(
                f"Manifest library missing from built image {target_image}: {path}"
            )
        pkg = str(item["debian_package"])
        ver = str(item["version"])
        sha = str(item["sha256"]).lower()
        candidates = sbom_by_pkg.get(pkg) or []
        matching_ver = [c for c in candidates if str(c.get("version") or "").strip() == ver]
        if not matching_ver:
            raise ContainerScanValidationError(
                f"SBOM missing or version-mismatched entry for copied library {pkg}@{ver}"
            )
        # If any matching SBOM entry records a SHA-256 hash, it MUST match exact shipped binary hash
        for comp in matching_ver:
            for h in comp.get("hashes") or []:
                if str(h.get("alg") or "").upper() in ("SHA-256", "SHA256"):
                    if str(h.get("content") or "").lower() != sha:
                        raise ContainerScanValidationError(
                            f"SBOM SHA-256 mismatch for {pkg}@{ver}: "
                            f"sbom={h.get('content')} vs shipped={sha}"
                        )
        reconciled_libs.append(
            {
                "installed_path": path,
                "debian_package": pkg,
                "version": ver,
                "sha256": sha,
                "dpkg_status_present": True,
                "sbom_matched": True,
            }
        )

    # Additional out-of-scanner findings (e.g., manual advisory tracking) MUST remain distinct and block G10 if HIGH/CRITICAL
    additional = copied_libs_evidence.get("additional_package_findings")
    if additional is None:
        additional = []
    if not isinstance(additional, list):
        raise ContainerScanValidationError("additional_package_findings must be a list")

    unresolved_add_crit = 0
    unresolved_add_high = 0
    for f in additional:
        sev = str((f or {}).get("severity") or "").upper()
        status = str((f or {}).get("status") or "unresolved").lower()
        if status not in ("fixed", "removed", "not_present"):
            if sev == "CRITICAL":
                unresolved_add_crit += 1
            elif sev == "HIGH":
                unresolved_add_high += 1

    reasons = list(base_verdict["reasons"])
    if base_verdict["total_high"] > 0:
        reasons.append(f"{base_verdict['total_high']} scanner HIGH finding(s) remain")
    if unresolved_add_crit > 0:
        reasons.append(f"{unresolved_add_crit} unresolved additional CRITICAL finding(s) remain")
    if unresolved_add_high > 0:
        reasons.append(f"{unresolved_add_high} unresolved additional HIGH finding(s) remain")

    g10_clean = (
        base_verdict["policy_passed"]
        and base_verdict["total_critical"] == 0
        and base_verdict["total_high"] == 0
        and unresolved_add_crit == 0
        and unresolved_add_high == 0
    )

    return {
        "reconciled": True,
        "target_image": target_image,
        "image_id": scan_image_id,
        "copied_libraries_verified": len(reconciled_libs),
        "copied_libraries": reconciled_libs,
        "scanner_critical": base_verdict["total_critical"],
        "scanner_high": base_verdict["total_high"],
        "additional_unresolved_critical": unresolved_add_crit,
        "additional_unresolved_high": unresolved_add_high,
        "g10_clean_eligible": g10_clean,
        "blocking_reasons": reasons,
    }


def _wsl_run(cmd: list[str]) -> str:
    proc = subprocess.run(
        ["wsl", "-d", "Ubuntu-24.04", "-u", "root", "--", *cmd],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def inspect_backend_copied_libs(image_name: str = "morphix-backend:staging") -> dict[str, Any]:
    """Inspect the live built Distroless backend image for copied libraries, SHA-256 hashes, & dpkg status."""
    img_id = _wsl_run(["docker", "inspect", "--format", "{{.Id}}", image_name])
    probe = "\n".join(
        [
            "import glob, hashlib, json, os, pathlib",
            "m = json.loads(pathlib.Path('/etc/morphix/copied_libs_manifest.json').read_text(encoding='utf-8'))",
            "libs = m.get('copied_libraries') or []",
            "actual = {}",
            "for e in libs:",
            "    p = e['installed_path']",
            "    e['dpkg_status_present'] = os.path.isfile(e.get('dpkg_status_file', ''))",
            "    if os.path.isfile(p):",
            "        actual[p] = hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()",
            "sqlite_hits = sorted(glob.glob('/usr/lib/x86_64-linux-gnu/*sqlite*') + glob.glob('/usr/local/lib/python3.11/lib-dynload/*sqlite*'))",
            "uuid_hits = sorted(glob.glob('/usr/lib/x86_64-linux-gnu/*libuuid*') + glob.glob('/usr/local/lib/python3.11/lib-dynload/*uuid*'))",
            "for extra in sqlite_hits + uuid_hits:",
            "    if os.path.isfile(extra) and not os.path.islink(extra):",
            "        actual[extra] = hashlib.sha256(pathlib.Path(extra).read_bytes()).hexdigest()",
            "print(json.dumps({'manifest_libraries': libs, 'actual_shipped_files': actual, 'sqlite_files_present': sqlite_hits, 'libuuid_files_present': uuid_hits, 'additional_package_findings': []}))",
        ]
    )
    out = _wsl_run(
        [
            "docker",
            "run",
            "--rm",
            "--entrypoint",
            "/opt/morphix-venv/bin/python",
            image_name,
            "-c",
            probe,
        ]
    )
    data = json.loads(out)
    data["image_id"] = img_id
    return data


def run_five_image_scan(
    out_dir: Path,
    *,
    fail_on_fixable_high: bool = False,
    sbom_path: Path | None = None,
    reconcile_copied_libs: bool = False,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    drive = out_dir.drive[0].lower()
    rel_parts = out_dir.parts[1:]
    wsl_out = f"/mnt/{drive}/" + "/".join(rel_parts)

    ver_out = _wsl_run(
        [
            "docker",
            "run",
            "--rm",
            "-v",
            "morphix_trivy_cache:/root/.cache/trivy",
            TRIVY_IMAGE_PINNED,
            "--version",
        ]
    )
    scanner_version = "unknown"
    db_updated_at = "unknown"
    for line in ver_out.splitlines():
        if line.startswith("Version:"):
            scanner_version = line.split(":", 1)[1].strip()
        elif "UpdatedAt:" in line:
            db_updated_at = line.split("UpdatedAt:", 1)[1].strip()

    images_out: dict[str, Any] = {}
    all_unique_cves: set[str] = set()
    for img_name, json_file in REQUIRED_STAGING_IMAGES:
        img_id = _wsl_run(["docker", "inspect", "--format", "{{.Id}}", img_name])
        _wsl_run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                "/var/run/docker.sock:/var/run/docker.sock",
                "-v",
                "morphix_trivy_cache:/root/.cache/trivy",
                "-v",
                f"{wsl_out}:/out",
                TRIVY_IMAGE_PINNED,
                "image",
                "--format",
                "json",
                "--output",
                f"/out/{json_file}",
                "--quiet",
                img_name,
            ]
        )
        raw = json.loads((out_dir / json_file).read_text(encoding="utf-8"))
        for r in raw.get("Results") or []:
            for v in r.get("Vulnerabilities") or []:
                if v.get("VulnerabilityID"):
                    all_unique_cves.add(str(v["VulnerabilityID"]))
        images_out[img_name] = summarize_trivy_json(img_name, img_id, raw)

    report: dict[str, Any] = {
        "scanner_image": TRIVY_IMAGE_PINNED,
        "scanner_version": scanner_version,
        "db_updated_at": db_updated_at,
        "scanned_at_utc": datetime.now(UTC).isoformat(),
        "unique_cves_across_all_images": len(all_unique_cves),
        "images": images_out,
    }
    verdict = validate_five_image_scan_report(
        report, fail_on_critical=True, fail_on_fixable_high=fail_on_fixable_high
    )
    report["verdict"] = verdict

    if reconcile_copied_libs:
        sbom_doc = json.loads(sbom_path.read_text(encoding="utf-8")) if sbom_path and sbom_path.is_file() else None
        ev = inspect_backend_copied_libs("morphix-backend:staging")
        recon = reconcile_copied_libraries_and_evidence(
            report, sbom_doc=sbom_doc, copied_libs_evidence=ev
        )
        report["copied_libraries_reconciliation"] = recon
        if not recon["g10_clean_eligible"]:
            verdict["policy_passed"] = False
            verdict["reasons"].extend(recon["blocking_reasons"])

    (out_dir / "five_image_scan_summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Morphix AI 5-Image Container Vulnerability Scanner")
    parser.add_argument("--out-dir", required=True, help="Output directory outside Git checkout")
    parser.add_argument(
        "--fail-on-fixable-high",
        action="store_true",
        help="Return non-zero if any fixable HIGH CVE remains",
    )
    parser.add_argument(
        "--reconcile-copied-libs",
        action="store_true",
        help="Verify copied runtime .so hashes, dpkg status, and SBOM parity on morphix-backend:staging",
    )
    parser.add_argument(
        "--sbom-path",
        default=None,
        help="Path to docs/STAGING_SBOM.json for copied-library reconciliation",
    )
    args = parser.parse_args()
    report = run_five_image_scan(
        Path(args.out_dir),
        fail_on_fixable_high=args.fail_on_fixable_high,
        sbom_path=Path(args.sbom_path) if args.sbom_path else None,
        reconcile_copied_libs=args.reconcile_copied_libs,
    )
    for name, info in report["images"].items():
        c = info["counts"]
        print(
            f"{name:34s} | {info['image_id'][:19]} | TOT={info['total_findings']:3d} "
            f"(uniq={info['unique_cves']:3d}) | CRIT={c['CRITICAL']} | HIGH={c['HIGH']} "
            f"(fix={info['fixable_high']}) | MED={c['MEDIUM']} | LOW={c['LOW']} | "
            f"APP={info['app_findings']} OS={info['os_findings']}"
        )
    v = report["verdict"]
    print(
        f"FIVE_IMAGE_SCAN_SUMMARY | scanned={v['images_scanned']}/5 | "
        f"CRIT={v['total_critical']} | HIGH={v['total_high']} (fixable={v['total_fixable_high']}) | "
        f"TOT={v['total_findings']} | UNIQUE_ALL={report['unique_cves_across_all_images']} | "
        f"DB_UPDATED={report['db_updated_at']}"
    )
    if "copied_libraries_reconciliation" in report:
        r = report["copied_libraries_reconciliation"]
        print(
            f"COPIED_LIBS_RECONCILED | verified={r['copied_libraries_verified']} | "
            f"additional_unresolved_crit={r['additional_unresolved_critical']} | "
            f"additional_unresolved_high={r['additional_unresolved_high']} | "
            f"g10_clean_eligible={r['g10_clean_eligible']}"
        )
    return 0 if v["policy_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
