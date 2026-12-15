# Local detection and tracking verification

Run the API with `.venv\Scripts\python.exe -m app.main` in backend and Vite with `npm.cmd run dev -- --host 127.0.0.1 --port 5174 --strictPort` in the project root. Use a single API process. Its analysis queue runs one detection or portrait request at a time with four waiting slots. The existing replacement service has its own worker.

## Studio

Load the synthetic sample or a local video, confirm permission, then analyze. Controls allow a confidence cutoff, minimum size, device, processing edge and sampling rate. Select a track, add a permitted reference, reconfirm permission and validate it. For group portraits choose the intended face. Only the built-in demo can preload a reference on a single track. Save a server copy to persist validated mappings. Restoring assignments reloads observations and private thumbnails and resets permission. Reanalysis starts fresh mappings. Projects without assignments can require reanalysis.

Each track belongs to one analysis. Motion, overlap and visual similarity are heuristics. Check flagged segments manually, especially crossings, long occlusions and cuts. No external identity lookup occurs. The player shows timestamped observations, including YuNet points, with independent overlay and landmark controls. MediaPipe analyzes representative crops on CPU. Dense landmark groups and expressions are available only on success. There is no independent point confidence. Detection confidence and track quality describe different measurements.

## API

Use the local workspace key header for every route below under `/api/v1`. Upload with consent, then POST `/detections` with video_id, consent and optional start, end, sample_fps, min_face, score_threshold, max_dim and device. GET `/detections/{id}?include_frames=false` for status, GET `/detections/{id}/events?after=0` for checkpoints, GET `/detections/{id}/faces` for tracks and POST `/detections/{id}/cancel` to cancel. The authenticated internal GET `/detections/{id}/tracks/{track_id}/thumbnail` returns the crop. POST `/detections/reference` with media_id, consent and optional face_index. Save assignments containing detection_id, track_id, reference_id and face_index. Existing project records remain readable. Schema additions preserve the original job table's state constraints. Interrupted analysis fails on restart and can be submitted again.

## Measurements on the local Windows host

Run `.venv\Scripts\python.exe benchmark_resolutions.py` in backend. Each row represents one 2-second MPEG-4 clip at 12 fps with a moving synthetic portrait. All 24 frames were analyzed and yielded one track. These are observed job timings including initialization where applicable. RSS is sampled process memory, excluding dedicated GPU memory.

| Input | YuNet provider | Job seconds | Analyzed fps | Peak RSS MiB |
|---|---|---:|---:|---:|
| 854×480 | OpenCV CPU | 1.95 | 12.30 | 207 |
| 1280×720 | OpenCV CPU | 1.73 | 13.84 | 218 |
| 1920×1080 | OpenCV CPU | 1.94 | 12.36 | 228 |
| 1280×720 | DirectML | 6.04 | 3.97 | 445 |

Studio defaults to CPU. Auto probes CUDA and DirectML when available. A profiled YuNet forward pass must show work on the requested provider. Larger than 640-pixel processing edges use OpenCV. The installed ONNX Runtime DirectML distribution lacks CUDA. DirectML execution does not prove which physical adapter ran the graph. No driver change or second ONNX Runtime installation is needed. The short runs do not establish sustained throughput.

The detection entries in [the model manifest](models/manifest.json) record URLs, byte counts, versions, licenses and SHA-256 values. See [OpenCV YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) and [Google Face Mesh V2](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20MediaPipe%20Face%20Mesh%20V2.pdf). Separate replacement weights have their own terms.

Run `.venv\Scripts\python.exe -m pytest -q` in backend. From the root run `node verify-detection.mjs` with the API listening, then `npm.cmd run build`. The integration script uses a disposable workspace and removes its synthetic project and uploads.
