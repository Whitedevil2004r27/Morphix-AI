# Morphix AI v1.0.0 Local Research Preview · Phase 2.8

## Audit and implementation order

Reviewed AGENTS, project context, status, roadmap, Phases 2.5–2.7, the workspace capability, routes, SQLite constraints, AI pipeline, media lifecycle, UI, dependencies and tests. Worked in the existing dirty checkout. Kept the homepage, 3D portrait, Studio, Player, timeline, genuine local inference, MP4 path and one FIFO worker.

1. Address authorization, request and storage boundaries first. Earlier code compared current project values, so restoring an earlier assignment could restore access. It also trusted a still-present output of the right size and allocated multipart rollover under the OS default. Grant identity, preview digest verification, private spooling and bounded requests address these gaps.
2. Reconcile retention and failed work. The old orphan sweep could retain an expired input's renders when its job still existed. Deletion now removes the dependent job and export rows. The sweep recognizes managed partial files and checks active states. Schema changes and recovery avoid replacing live projects.
3. Instrument rather than assume a cause for the slowdown. Record frame windows and external samples. Keep detection, uncertainty gates, identity validation, audio and disclosure. Compare the cold and warm cases separately.
4. Verify launcher ownership, diagnostics, dependency limits, release documentation and actual browser recovery before assessing local use.

## Route review

| Route family under /api/v1 | Enforcement and remaining boundary |
|---|---|
| health, system/capabilities | Loopback only. Hardware and software inventory is readable without a key. Static /docs and /openapi.json use no CDN. |
| media POST, metadata, content, clock, DELETE | Workspace and upload consent, bounded multipart and type decoding, per-owner expiry, UUID-only paths, range reads and dependent cleanup. Typed filenames are checked. The Studio uses the opaque media sentinel. Binary API streams ignore the filename, even if hostile, and validate bytes. |
| projects list, create, get, patch, delete | Owner filtering, explicit permission for selected media, one matching detection, validated portrait choice, strict configuration and bounded pagination. Shared files survive deletion of another snapshot. |
| detections, portrait validation, faces, events, thumbnails, cancellation | Key, owner, current media permission for reads and processing, bounded queue and explicit submission. Tracks must belong to the supplied detection. Uncertain or ambiguous matches remain conservative. |
| jobs, status, events, cancel, output | Submit consent and exact selected assignment, grant binding, media recheck before publishing, owner on operations, digest verification for hashed masters. Retry is a new request. |
| exports, history, events, cancel, delete, download | Explicit approval on submit and reuse. Owner, final state, current project, media, consent and integrity checks. Active entries require cancellation before deletion. |
| workspace GET, PUT, DELETE, cleanup | Scoped jobs, retention, managed file usage, typed reset confirmation, active-work guard. The normal janitor policy also runs on demand and can remove already expired files across workspaces. It grants no access to their contents. |

Exact origin checks run before CORS. Duplicate authority and capability headers fail closed. Public listeners and proxy headers are disabled by the launcher. Request values are parameters in SQL. The table selections used in queries are internal constants. Limits include 64 KiB for structured mutations, two upload slots, 500 MiB video and 20 MiB reference ceilings. The browser rejects unsupported suffixes before preview. Errors omit raw model exceptions and routine app logs use route templates. The development server and local OS remain trusted. There is no claim of external penetration testing, robust proof of consent, application-level encryption or tamper-proof disclosure.

## Data and lifecycle

See [privacy](../PRIVACY.md) and [security](../SECURITY.md). Schema 28 adds generation and export permission associations plus lookup indexes. Revoking the project consent record clears the generation grant through a foreign key. Reapplying a former assignment cannot resurrect that grant. Legacy grants reference the current matching project approval without fabricating an attestation timestamp. Existing jobs still face project and media checks. Permission follows the media UUID, not proof of who created a file. Keep the store protected from local modification.

The migration test copied the Phase 2.7 synthetic database by SQLite backup, applied initialization twice, backed up and recovered into a separate directory. Counts remained 3 projects, 8 media, 11 consent records, 3 assignments, 4 detections, 3 generations and 2 exports. Integrity and foreign-key checks passed. Metadata recovery does not copy source files, active browser credentials or downloads. Database connections are closed after transactional reads or immediate writes. Restart marks interrupted work failed or cancelled, clears partial outputs and keeps valid snapshots. A scoped reset spans two independent stores. Windows locks can defer file deletion.

## Local application and build

Use [the root launcher](../README.md) or [the backend setup guide](README.md). The supervisor owns two loopback server threads, checks health before opening the browser and recognizes a shutdown request only for the recorded local instance. It checks process creation time and command identity and never kills a port owner. The stop signal blocks mutations and waits for work to finish. For diagnosis, check model and package availability first. Retry on CPU after an inference failure, reduce clip size for memory pressure, free disk space for storage errors, and regenerate a damaged master. A delivery failure can retry from a still-authorized master.

Studio asks for the exact target and portrait pairing at generation. Refresh can reconnect to existing work. Authorization is not saved as a browser checkbox. Settings distinguishes configured and loaded providers and exports allowlisted diagnostics. Media probes release decoder sources and temporary canvases. The scene releases its WebGL context on disposal. Focus returns after dialogs, focus outlines are visible and reduced-motion CSS complements the scene preference.

The two Lucide 1.91.0 warnings came from the module-level "use client" directive immediately following "use strict" in dist/esm/Icon.mjs and context.mjs. The Vite production transform removes only those two redundant browser boundaries before bundling. It preserves line breaks, license text and other warnings and skips SSR. Route-level lazy loading and the Three.js split remain. The measured build transformed 2,234 modules. Approximate compressed sizes were 76.46 kB for the main JS, 20.70 kB for Studio, 3.36 kB for Studio tools, 48.18 kB for Three core and 85.88 kB for the scene.

## Dependency and license review

Local Node 24.14.0, npm 11.19.0, React and React DOM 19.3.1, Vite 8.4.2, Three 0.187 and Python 3.11.9. npm ls --all --offline passed. The lock listed no nested duplicate installs or deprecated markers. Vite, Sharp and Prettier moved to devDependencies using an offline lock-only update. pip check passed and all 54 Python pins matched installed versions and applicable Python metadata. Both opencv-contrib-python and opencv-python-headless supply cv2 at 5.1.0.95. Shared package ownership is a maintenance risk. Do not uninstall one in place. Reproduce the environment in isolation before consolidating.

Offline npm audit returned an empty vulnerability object. Advisory cache date and coverage were unavailable and pip-audit was absent. No current vulnerability or vendor support assessment can be inferred. No dependency upgrades, driver changes, replacement models, external research, media transfer or repository network operations were performed. The five local artifacts total 714,276,168 bytes. See [model inventory and weight restrictions](../MODEL_LICENSES.md). Public deployment, commercial use and redistribution of restricted weights remain blocked.

## Verification method

The private evidence directory is %LOCALAPPDATA%\MorphixAI\storage\verification\phase28. Keep it separate from user projects. Synthetic sources are loops of public/original.mp4 paired with public/result.webp, encoded at 24 FPS. Source dimensions are square. Analysis samples 12 FPS and the renderer visits every source frame. Benchmarks use a genuine in-process FastAPI client, private SQLite, the real worker and the installed models. Browser checks use the Windows launcher and real Edge downloads. They have different scopes.

The long matrix began after adding renderer instrumentation and before the final hardening edits. It measures that instrumented pipeline. Do not interpret the differences as an isolated effect of the final code. Final checks use the updated renderer with bounded encoder threads, frame-by-frame master disclosure verification and per-render input reuse. SHA-256 checks, protected faces and quality gates are retained. A 20-sample moving estimate excludes initial setup from live FPS. Completed FPS includes job setup and finalization. The renderer records up to 128 windows of 120 frames, with a final short window if needed. Process working set is sampled every 12 frames. Separate benchmark samples record system CPU, reported frequency, GPU usage, clock, temperature and device-wide VRAM, available memory, process RSS and disk counters approximately every three seconds. These are sampled values, not exact maxima. System counters include other applications.

Hardware was Windows 11 Home Single Language build 26300, Core i5-12450H with 8 cores and 12 logical processors, 16,024 MiB visible RAM, RTX 2050 4,096 MiB, driver 610.91 and ONNX Runtime DirectML 1.24.4. The power scheme was Balanced. A spot check showed AC connected. No reliable CPU temperature or per-process VRAM reading was available. The GPU probe verifies a converter pass. Generation reports its actual provider separately. CPU YuNet and MediaPipe remain in the frame path.

Before each matrix case the harness waits for at least 1,500 MiB available RAM and 2 GiB free disk. Polling requests cancellation below 650 MiB available, below 2 GiB free disk, above 86°C GPU or above 3,920 MiB device-wide GPU memory. These are local test guardrails. An initial 480×480 minute analysis hit the guard at 460 MiB available, requested cancellation and stopped. A fresh process resumed after memory recovered. No user processes were closed. There was other local activity, including development checks, during measurements.

## Full-rate measurements

Balanced preset, DirectML. Generation time covers worker setup through MP4 validation. The combined rate divides frame count by the sum of measured analysis, generation and export seconds. It excludes upload, user interaction, network time, queue wait, fixture preparation and the separate cancellation test. The 6-second export used Standard compression. Other matrix cases used High at original size with AAC and the verified copy path. Every case submitted a second matching export and checked reuse and a range download.

| Source and duration | Phase 2.7 gen s / FPS | Analysis s | Gen s / FPS | Export s | Combined s / FPS | Replaced / skipped | Export bytes |
|---|---|---:|---|---:|---|---|---:|
| 480² × 6s | 19.95 / 7.22 cold | 5.767 | 34.82 / 4.14 | 1.250 | 41.84 / 3.44 | 144 / 0 | 157,510 |
| 480² × 30s | 68.61 / 10.49 | 17.985 | 105.97 / 6.79 | 1.578 | 125.53 / 5.74 | 720 / 0 | 1,789,731 |
| 480² × 60s | 264.56 / 5.44 | 23.061 | 200.45 / 7.18 | 9.360 | 232.88 / 6.18 | 1440 / 0 | 3,631,258 |
| 720² × 15s | — | 35.349 | 88.51 / 4.07 | 1.782 | 125.64 / 2.87 | 360 / 0 | 1,836,519 |
| 720² × 30s | — | 36.258 | 131.78 / 5.46 | 2.390 | 170.43 / 4.22 | 720 / 0 | 3,639,172 |
| 720² × 60s | — | 48.661 | 286.96 / 5.02 | 6.500 | 342.12 / 4.21 | 1440 / 0 | 7,262,223 |

The earlier 480² warm 6s result was 15.22 s / 9.46 FPS. The new matrix 6s run includes cold load. The 60s run restarted cold after the guard. Phase 2.7's 15s 480² and 6s 720² measurements have no new same-duration matrix comparison. The older isolated 26.39 FPS measures only inference. Neither that figure nor an export upscale measures sustained source rendering.

| Source | Load s | RSS peak MiB | Min available MiB | GPU peak MiB | Min free GiB | Mean CPU / GPU % | Mean GPU MHz / max °C | Read / write MiB/s |
|---|---:|---:|---:|---:|---:|---|---|---|
| 480² × 6s | 7.46 | 1157 | 1126 | 1965 | 194.9 | 43.9 / 13 | 1127 / 52 | 65.41 / 0.94 |
| 480² × 30s | 0.00 | 1122 | 1236 | 1965 | 194.9 | 44.6 / 24.8 | 1155.2 / 56 | 2.14 / 1.57 |
| 480² × 60s | 4.22 | 1136 | 1096 | 1956 | 187.0 | 54.7 / 30.0 | 1240.5 / 63 | 30.68 / 4.43 |
| 720² × 15s | 0.00 | 437 | 1508 | 1995 | 187.0 | 43.6 / 33.6 | 476.9 / 54 | 21.26 / 1.99 |
| 720² × 30s | 0.00 | 467 | 1721 | 1999 | 186.9 | 48.6 / 36.1 | 785.7 / 56 | 17.84 / 1.98 |
| 720² × 60s | 0.00 | 473 | 1429 | 1956 | 186.9 | 38.8 / 29.3 | 777.4 / 57 | 4.92 / 1.14 |

The table uses the larger of renderer and external RSS observations. GPU memory, disk deltas and processor utilization are system-wide during generation. Reported CPU frequency ranged from 1,520 to 2,000 MHz. These readings do not resolve individual core boost or package temperature. Cancellation after positive progress on the separate 720² 15s job reached cancelled state in 0.812 s including polling.

### Sustained behavior

| Source | Sequential render-loop FPS by 120-frame interval |
|---|---|
| 480² × 6s | 6.67, 6.88 |
| 480² × 30s | 7.33, 6.94, 6.62, 6.83, 6.98, 8.03 |
| 480² × 60s | 10.11, 10.18, 10.17, 10.59, 10.76, 10.76, 10.12, 9.26, 5.01, 4.88, 7.01, 6.63 |
| 720² × 15s | 4.17, 4.2, 4.21 |
| 720² × 30s | 4.36, 4.15, 5.31, 7.64, 6.4, 8.0 |
| 720² × 60s | 6.03, 4.65, 4.8, 5.35, 5.98, 5.97, 6.27, 6.24, 5.29, 5.62, 4.12, 3.51 |

The last 6s window contains 24 frames. On 480² the first seven windows were above 10 FPS. In windows 9–10, detector time rose from about 16 to 48–52 ms/frame, landmarks from 15–17 to 33–36 ms and GHOST from 38–39 to 62–70 ms. Window 11 partly recovered. On 720² the last window reached 84.8 ms for GHOST, 79.3 ms detection and 41.0 ms landmarks. The 720² 30s job actually improved toward the end. No single fixed duration boundary explains all runs. GPU clocks varied substantially and CPU-side costs also rose. Background resource contention, power management and working-set changes merit controlled repeats. Neither thermal throttling nor a leak was established. The minute at 480² was about 24% shorter than the prior run. Other cases regressed. No speed gain is attributed solely to the code changes. The 7.26 FPS sustained engineering target remains open.

| Seconds by stage on 60s source | 480² | 720² |
|---|---:|---:|
| decode | 5.204 | 9.526 |
| detect | 35.807 | 76.001 |
| landmarks | 31.349 | 39.061 |
| track | 2.273 | 7.026 |
| align | 1.368 | 1.674 |
| swap | 64.104 | 88.033 |
| occlusion | 9.257 | 10.973 |
| mask | 3.619 | 4.224 |
| blend | 13.652 | 23.342 |
| temporal | 2.396 | 2.78 |
| encode | 4.149 | 10.458 |
| audio | 13.98 | 7.008 |
| finalize | 0.27 | 0.104 |
| progress db | 4.361 | 4.87 |
| telemetry | 2.799 | 4.113 |

Telemetry can overlap the renderer. Progress DB time covers event callbacks. Counters are not additive. Balanced skips the optional restoration candidate and its paired identity scoring. This does not disable track confidence checks. Quality settings were left intact.

### Delivery verification

All 4,824 matrix frames were replaced. The independent verifier compared every source and master presentation time and every master and delivered frame time. Maximum discrepancy was zero in this matrix. Exports passed the burned-in label and MP4 comment check. AAC packet bytes, PTS and time base matched the master. The first audio channel compared to the synthetic source at the beginning, middle and end yielded 0 samples of lag in all 18 one-second windows, with Pearson correlation 0.99997–0.99999 and a ±20 ms search. These synthetic measurements cannot establish perceived lip sync on dialogue.
