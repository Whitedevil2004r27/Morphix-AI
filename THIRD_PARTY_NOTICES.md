# Third-Party Software Notices

Morphix AI incorporates open-source packages from the Python (PyPI) and JavaScript (npm) ecosystems. Full machine-readable package metadata is exported in [docs/SBOM.json](docs/SBOM.json) (CycloneDX 1.5, 144 components verified on 2026-12-21) and [docs/STAGING_SBOM.json](docs/STAGING_SBOM.json) (CycloneDX 1.5, 363 host+container components).

> **Important Separation:** Pretrained AI model weights are **NOT** included in this repository and are governed separately by their upstream weight licenses. See [MODEL_LICENSES.md](MODEL_LICENSES.md).

## Direct Frontend Dependencies (`package.json`)

| Package | Version | License | Scope |
|---|---:|---|---|
| `react` / `react-dom` | `19.3.1` | MIT | Production |
| `three` | `0.187.0` | MIT | Production |
| `lucide-react` | `1.91.0` | ISC | Production |
| `idb-keyval` | `6.3.0` | Apache-2.0 | Production |
| `@fontsource-variable/inter` | `5.3.2` | OFL-1.1 | Production |
| `vite` | `8.4.2` | MIT | Dev |
| `sharp` | `0.35.6` | Apache-2.0 | Dev |
| `prettier` | `3.10.2` | MIT | Dev |
| `@ffmpeg-installer/ffmpeg` | `1.1.0` | LGPL-2.1 (wrapper; check binary build flags) | Dev (fixture generator only) |

## Key Backend Dependencies (`backend/requirements.txt`)

| Package | Version | License | Notes |
|---|---:|---|---|
| `fastapi` | `0.168.0` | MIT | Web framework |
| `starlette` | `1.10.0` | BSD-3-Clause | ASGI toolkit |
| `uvicorn` | `0.56.0` | BSD-3-Clause | ASGI server |
| `pydantic` / `pydantic-settings` / `pydantic_core` | `2.14.4` / `2.16.4` / `2.50.5` | MIT | Schema & settings validation |
| `av` (PyAV) | `18.1.1` | BSD-3-Clause | Python bindings BSD-3-Clause; prebuilt wheels bundle FFmpeg (`libavcodec 62.28.103`, `libx264` is GPL-2.0+). Keep Morphix source-only unless binary redistribution compliance is verified. |
| `onnxruntime-directml` | `1.24.4` | MIT | ONNX Runtime DirectML + CPU inference |
| `opencv-contrib-python` | `5.1.0.95` | Apache-2.0 | Required by `mediapipe==1.4.0`; provides YuNet & image ops |
| `mediapipe` | `1.4.0` | Apache-2.0 | 478-point Face Landmarker |
| `numpy` | `2.4.6` | BSD-3-Clause (and 0BSD/MIT/Zlib/CC0-1.0) | Array math |
| `pillow` | `13.0.0` | MIT-CMU | Image validation |
| `psutil` | `7.2.2` | BSD-3-Clause | System diagnostics |
| `python-multipart` | `0.0.34` | Apache-2.0 | Multipart parsing |
| `certifi` | `2026.11.20` | MPL-2.0 | Root CA bundle (weak copyleft; file-level MPL-2.0 compatible with Apache-2.0/MIT) |
| `cryptography` | `51.0.1` | Apache-2.0 OR BSD-3-Clause | PyCA audited Ed25519 release-authorization signatures, AES-256-GCM AEAD, and scrypt KDF for `MXBK02` backups |
| `matplotlib` | `3.11.2` | PSF License | Transitive dependency of `mediapipe` |
| `pytest` / `ruff` | `9.2.0` / `0.17.7` | MIT | Testing & linting |

All remaining transitive packages (`54` Python packages after OpenCV deduplication + `90` npm packages) use permissive licenses (MIT, BSD-2/3-Clause, Apache-2.0, ISC, PSF-2.0, OFL-1.1, MPL-2.0, 0BSD, CC0-1.0). See [docs/DEPENDENCY_LICENSES.md](docs/DEPENDENCY_LICENSES.md) and [docs/SBOM.json](docs/SBOM.json).
