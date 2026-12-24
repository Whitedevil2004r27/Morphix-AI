# Open-Source License Evaluation (Phase 2.9 — Pending Project-Owner Approval)

> **No final license has been applied to the repository root.** Project-owner approval is required before copying a draft license to `LICENSE` and `NOTICE`.

## Prepared Artifacts Ready for Adoption

- [docs/LICENSE.Apache-2.0.draft](LICENSE.Apache-2.0.draft) — Ready-to-adopt Apache-2.0 draft (preferred candidate)
- [docs/NOTICE.draft](NOTICE.draft) — Ready-to-adopt Apache-2.0 `NOTICE` file draft
- [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) — Verified third-party dependency attributions
- [docs/DEPENDENCY_LICENSES.md](DEPENDENCY_LICENSES.md) — Ecosystem license & audit summary
- [docs/SBOM.json](SBOM.json) — Machine-readable CycloneDX 1.5 SBOM

## Separation of Source Code vs. Model Weights

Any open-source license selected for Morphix AI applies **exclusively** to Morphix AI's own source code and documentation. Pretrained AI model weights are never distributed in git and remain governed by their upstream licenses ([MODEL_LICENSES.md](../MODEL_LICENSES.md)).

## License Comparison (Verified Against Full 143-Component Dependency Tree)

| Criterion | **Apache-2.0 (Preferred Candidate)** | **MIT** | **AGPL-3.0** |
|---|---|---|---|
| Compatible with all runtime Python & JS deps? | Yes (MIT, BSD, ISC, Apache-2.0, PSF, OFL-1.1, MPL-2.0) | Yes | Requires review of Apache-2.0/MPL interactions & user expectations |
| Explicit patent grant & retaliation protection | **Yes** | No | Yes |
| Free self-hosting & modification | Yes | Yes | Yes (must publish network-service modifications) |
| Contributor friction | Low | Lowest | Higher |
| Binary distribution obligation (`av` / `libx264` GPL-2.0+) | Keep Morphix **source-only** (users install PyAV wheels directly); never bundle GPL-2.0-only binaries under Apache-2.0 | Keep source-only or honor GPL-2.0+ notices if shipping wheels | Compatible with GPL-3.0, verify `libx264` version |

## Project-Owner Decision Required

1. Approve **Apache-2.0** (recommended) or **MIT** as the final source-code license.
2. Confirm copyright holder name and year for `LICENSE` and `NOTICE`.
3. Confirm Morphix AI will remain a **source-only** distribution (no bundled PyAV/FFmpeg binaries or pretrained weights).
