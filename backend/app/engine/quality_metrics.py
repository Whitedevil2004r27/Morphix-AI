"""Independent, legally permitted video face-replacement quality evaluation metrics.

Operates strictly with Apache-2.0 / MIT / BSD tools (OpenCV, MediaPipe, NumPy, PyAV)
and NEVER depends on the generator's own restricted ArcFace encoder.

Distinguishes pixel/landmark preservation metrics from subjective human perceptual
photorealism and identity likeness.
"""

from __future__ import annotations

from pathlib import Path

import av
import cv2
import numpy as np


def _iter_bgr(video_path: Path, max_frames: int = 120) -> list[np.ndarray]:
    frames: list[np.ndarray] = []
    with av.open(str(video_path)) as container:
        stream = container.streams.video[0]
        for idx, frame in enumerate(container.decode(stream)):
            if idx >= max_frames:
                break
            frames.append(frame.to_ndarray(format="bgr24"))
    return frames


def _extract_landmark_summary(
    bgr: np.ndarray, detector, landmarker
) -> dict | None:
    faces = detector.detect(bgr)
    if not faces:
        return None
    face = max(faces, key=lambda f: f.bbox[2] * f.bbox[3] * f.confidence)
    grouped, _, _ = landmarker.enrich_face(bgr, face)
    if not grouped:
        return None
    le = np.asarray(grouped.get("left_eye", []), dtype=np.float32)
    re = np.asarray(grouped.get("right_eye", []), dtype=np.float32)
    lips = np.asarray(grouped.get("outer_lips", []), dtype=np.float32)
    nose = np.asarray(grouped.get("nose", []), dtype=np.float32)
    if len(le) < 4 or len(re) < 4 or len(lips) < 6 or len(nose) < 3:
        return None
    iod = max(1e-4, float(np.linalg.norm(le.mean(axis=0) - re.mean(axis=0))))
    anchors = np.vstack([le, re, nose, lips])
    lip_aperture = float(lips[:, 1].max() - lips[:, 1].min()) / iod
    expr = dict(getattr(landmarker, "expressions", {}) or {})
    return {
        "iod": iod,
        "anchors": anchors,
        "lip_aperture": lip_aperture,
        "blink_mean": 0.5 * (float(expr.get("eyeBlinkLeft", 0.0)) + float(expr.get("eyeBlinkRight", 0.0))),
        "expr_vec": np.array(
            [
                float(expr.get("jawOpen", 0.0)),
                float(expr.get("mouthSmileLeft", 0.0)),
                float(expr.get("mouthSmileRight", 0.0)),
                float(expr.get("browInnerUp", 0.0)),
            ],
            dtype=np.float32,
        ),
    }


def evaluate_video_pair(
    original_path: Path,
    generated_path: Path,
    *,
    face_boxes: list[tuple[int, int, int, int]] | None = None,
    max_frames: int = 120,
    include_landmarks: bool = False,
    landmark_stride: int = 4,
) -> dict:
    """Compute independent temporal, boundary, skin-tone, background, and optional landmark metrics.

    Metrics:
      - `background_psnr_db`: PSNR outside face ROI (and outside AI disclosure badge).
      - `unselected_preservation_mad`: Mean pixel delta outside the face ROI & disclosure badge.
      - `temporal_flicker_delta_mad`: Mean frame-to-frame absolute difference delta (gen - orig).
      - `boundary_seam_ratio`: Ratio of gradient energy along the face ROI border vs. interior.
      - `skin_tone_lab_delta_e`: Mean CIE-LAB delta between generated & original face region.
      - Optional (`include_landmarks=True`, MIT YuNet + Apache-2.0 MediaPipe only):
        `landmark_consistency_nme`, `lip_sync_aperture_mae`, `blink_preservation_mae`,
        `expression_preservation_mae`.
    """
    orig = _iter_bgr(original_path, max_frames=max_frames)
    gen = _iter_bgr(generated_path, max_frames=max_frames)
    n = min(len(orig), len(gen))
    if n == 0:
        raise ValueError("No comparable video frames decoded")

    bg_mse_vals: list[float] = []
    unsel_mad_vals: list[float] = []
    seam_ratios: list[float] = []
    lab_deltas: list[float] = []
    orig_diffs: list[float] = []
    gen_diffs: list[float] = []

    lm_nmes: list[float] = []
    lip_maes: list[float] = []
    blink_maes: list[float] = []
    expr_maes: list[float] = []
    det = lm = None
    if include_landmarks:
        from .detector import MediaPipeLandmarker, YuNetDetector

        det = YuNetDetector(device="cpu")
        lm = MediaPipeLandmarker()

    try:
        for i in range(n):
            o = orig[i]
            g = gen[i]
            if o.shape != g.shape:
                g = cv2.resize(g, (o.shape[1], o.shape[0]), interpolation=cv2.INTER_AREA)
            h, w = o.shape[:2]
            if face_boxes and i < len(face_boxes):
                x, y, bw, bh = face_boxes[i]
            else:
                diff = np.mean(np.abs(g.astype(np.float32) - o.astype(np.float32)), axis=2)
                # Exclude bottom-right disclosure badge corner (and top-left legacy corner)
                diff[max(0, h - 64) :, max(0, w - 340) :] = 0.0
                diff[: min(64, h), : min(260, w)] = 0.0
                ys, xs = np.where(diff > 6.0)
                if len(xs) >= 16:
                    x, y = int(xs.min()), int(ys.min())
                    bw, bh = max(8, int(xs.max() - x)), max(8, int(ys.max() - y))
                else:
                    x, y, bw, bh = w // 4, h // 4, w // 2, h // 2

            x1, y1 = max(0, x), max(0, y)
            x2, y2 = min(w, x + bw), min(h, y + bh)

            bg_mask = np.ones((h, w), dtype=bool)
            bg_mask[max(0, y1 - 12) : min(h, y2 + 12), max(0, x1 - 12) : min(w, x2 + 12)] = False
            bg_mask[max(0, h - 64) :, max(0, w - 340) :] = False
            bg_mask[: min(64, h), : min(260, w)] = False
            if bg_mask.any():
                delta_bg = g[bg_mask].astype(np.float32) - o[bg_mask].astype(np.float32)
                bg_mse_vals.append(float(np.mean(delta_bg * delta_bg)))
                unsel_mad_vals.append(float(np.mean(np.abs(delta_bg))))

            gray_g = cv2.cvtColor(g, cv2.COLOR_BGR2GRAY).astype(np.float32)
            gx = cv2.Sobel(gray_g, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(gray_g, cv2.CV_32F, 0, 1, ksize=3)
            mag = np.hypot(gx, gy)
            roi_mag = mag[y1:y2, x1:x2]
            if roi_mag.shape[0] >= 12 and roi_mag.shape[1] >= 12:
                border = np.concatenate(
                    [
                        roi_mag[:3, :].ravel(),
                        roi_mag[-3:, :].ravel(),
                        roi_mag[:, :3].ravel(),
                        roi_mag[:, -3:].ravel(),
                    ]
                )
                inner = roi_mag[3:-3, 3:-3].ravel()
                seam_ratios.append(float(np.mean(border) / max(1e-3, float(np.mean(inner)))))

            lab_g = cv2.cvtColor(g, cv2.COLOR_BGR2LAB).astype(np.float32)
            lab_o = cv2.cvtColor(o, cv2.COLOR_BGR2LAB).astype(np.float32)
            face_g = lab_g[y1:y2, x1:x2]
            face_o = lab_o[y1:y2, x1:x2]
            if face_g.size > 0:
                mean_g = face_g.reshape(-1, 3).mean(axis=0)
                mean_o = face_o.reshape(-1, 3).mean(axis=0)
                lab_deltas.append(float(np.linalg.norm(mean_g - mean_o)))

            if i > 0:
                prev_o = orig[i - 1]
                prev_g = gen[i - 1]
                if prev_g.shape != g.shape:
                    prev_g = cv2.resize(prev_g, (w, h), interpolation=cv2.INTER_AREA)
                orig_diffs.append(
                    float(
                        np.mean(
                            np.abs(
                                o[y1:y2, x1:x2].astype(np.float32)
                                - prev_o[y1:y2, x1:x2].astype(np.float32)
                            )
                        )
                    )
                )
                gen_diffs.append(
                    float(
                        np.mean(
                            np.abs(
                                g[y1:y2, x1:x2].astype(np.float32)
                                - prev_g[y1:y2, x1:x2].astype(np.float32)
                            )
                        )
                    )
                )

            if include_landmarks and det is not None and lm is not None and (i % max(1, landmark_stride) == 0):
                lo = _extract_landmark_summary(o, det, lm)
                lg = _extract_landmark_summary(g, det, lm)
                if lo and lg and lo["anchors"].shape == lg["anchors"].shape:
                    nme = float(np.mean(np.linalg.norm(lo["anchors"] - lg["anchors"], axis=1)) / lo["iod"])
                    lm_nmes.append(nme)
                    lip_maes.append(abs(lo["lip_aperture"] - lg["lip_aperture"]))
                    blink_maes.append(abs(lo["blink_mean"] - lg["blink_mean"]))
                    expr_maes.append(float(np.mean(np.abs(lo["expr_vec"] - lg["expr_vec"]))))
    finally:
        if lm is not None:
            lm.close()

    mean_mse = float(np.mean(bg_mse_vals)) if bg_mse_vals else 0.0
    bg_psnr = round(20.0 * np.log10(255.0 / np.sqrt(max(1e-9, mean_mse))), 2) if mean_mse > 0 else 99.0
    orig_flicker = float(np.mean(orig_diffs)) if orig_diffs else 0.0
    gen_flicker = float(np.mean(gen_diffs)) if gen_diffs else 0.0

    result = {
        "frames_evaluated": n,
        "independent_evaluator": (
            "opencv_lab_sobel_psnr_mediapipe_v2 (zero restricted weights)"
            if include_landmarks
            else "opencv_lab_sobel_psnr_v1 (zero restricted weights)"
        ),
        "metric_scope": "pixel_and_landmark_preservation_only",
        "background_psnr_db": bg_psnr,
        "unselected_preservation_mad": round(float(np.mean(unsel_mad_vals)) if unsel_mad_vals else 0.0, 4),
        "temporal_flicker_orig_mad": round(orig_flicker, 3),
        "temporal_flicker_gen_mad": round(gen_flicker, 3),
        "temporal_flicker_delta_mad": round(gen_flicker - orig_flicker, 3),
        "boundary_seam_ratio": round(float(np.mean(seam_ratios)) if seam_ratios else 1.0, 3),
        "skin_tone_lab_delta_e": round(float(np.mean(lab_deltas)) if lab_deltas else 0.0, 2),
        "limitations": [
            "Background PSNR and pixel preservation alone DO NOT prove face-replacement identity fidelity or subjective photorealism.",
            "Landmark and blendshape consistency measure geometric/expression preservation only, not skin realism or lighting plausibility.",
            "Synthetic fixture scores cannot be interpreted as proof of real-world conversational photorealism; blinded human review on consented adult media is required.",
        ],
    }
    if include_landmarks:
        result["landmark_frames_evaluated"] = len(lm_nmes)
        result["landmark_consistency_nme"] = round(float(np.mean(lm_nmes)), 4) if lm_nmes else None
        result["lip_sync_aperture_mae"] = round(float(np.mean(lip_maes)), 4) if lip_maes else None
        result["blink_preservation_mae"] = round(float(np.mean(blink_maes)), 4) if blink_maes else None
        result["expression_preservation_mae"] = round(float(np.mean(expr_maes)), 4) if expr_maes else None
    return result
