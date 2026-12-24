# Morphix AI — Dependency License Inventory & Audit Summary

**Verified:** 2026-12-19
**SBOM:** [docs/SBOM.json](SBOM.json) (CycloneDX 1.5, regenerated post-OpenCV deduplication)

## Live Vulnerability Audit Results

| Ecosystem | Tool | Scope | Result |
|---|---|---|---|
| Python (`backend/requirements.txt`) | `pip-audit` (live PyPI/OSV) | All pinned packages | **0 known vulnerabilities** (`No known vulnerabilities found`, exit 0) |
| Node.js (`package-lock.json`) | `npm audit` (live npm registry) | 90 packages (8 prod, 83 dev, 65 optional) | **0 vulnerabilities** (`0 info / 0 low / 0 moderate / 0 high / 0 critical`, exit 0) |
| Python consistency | `pip check` (clean `.venv`) | 53 single-OpenCV packages | **No broken requirements found** (exit 0) |

## License Family Breakdown

- **Permissive (MIT, ISC, BSD-2/3-Clause, Apache-2.0, PSF-2.0, 0BSD, MIT-CMU, OFL-1.1, CC0-1.0):** Covers 100% of direct runtime dependencies except `certifi` (MPL-2.0, weak file-level copyleft, Apache-2.0 compatible).
- **Copyleft / Binary Attention Items:**
  - `av==18.1.1` (PyAV): Python wrapper is BSD-3-Clause; prebuilt wheels bundle FFmpeg (`libavcodec 62.28.103`) compiled with `libx264` (GPL-2.0+). Morphix AI stays **source-only** (users install wheels themselves) so it does not redistribute GPL binaries.
  - `@ffmpeg-installer/ffmpeg@1.1.0`: `devDependency` only (used exclusively by `npm run samples` to generate synthetic test videos, never shipped in the frontend bundle).
- **Separate AI Model Weights:** Not software packages and NOT included in `SBOM.json` or git. See [MODEL_LICENSES.md](../MODEL_LICENSES.md).
