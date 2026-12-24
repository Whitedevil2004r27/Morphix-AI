"""Real CPU-friendly face detection, facial landmarks, and reference portrait validation."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

from .models import DEFAULT_MODELS_DIR, verify_model

# Curated MediaPipe 478-landmark indices representing facial silhouette & key features
LANDMARK_GROUPS: dict[str, tuple[int, ...]] = {
    "face_oval": (
        10,
        338,
        297,
        332,
        284,
        251,
        389,
        356,
        454,
        323,
        361,
        288,
        397,
        365,
        379,
        378,
        400,
        377,
        152,
        148,
        176,
        149,
        150,
        136,
        172,
        58,
        132,
        93,
        234,
        127,
        162,
        21,
        54,
        103,
        67,
        109,
    ),
    "jawline": (
        234,
        93,
        132,
        58,
        172,
        136,
        150,
        149,
        176,
        148,
        152,
        377,
        400,
        378,
        379,
        365,
        397,
        288,
        361,
        323,
        454,
    ),
    "left_eye": (33, 160, 158, 133, 153, 144),
    "right_eye": (362, 385, 387, 263, 373, 380),
    "left_eyebrow": (70, 63, 105, 66, 107),
    "right_eyebrow": (336, 296, 334, 293, 300),
    "nose": (168, 6, 197, 195, 5, 4, 1, 98, 327),
    "outer_lips": (
        61,
        185,
        40,
        39,
        37,
        0,
        267,
        269,
        270,
        409,
        291,
        375,
        321,
        405,
        314,
        17,
        84,
        181,
        91,
        146,
    ),
}


class Detector(Protocol):
    def detect(
        self, frame: np.ndarray, *, context: dict | None = None
    ) -> list[DetectedFace]: ...


@dataclass
class DetectedFace:
    bbox: tuple[float, float, float, float]  # x, y, w, h in pixels
    bbox_norm: tuple[float, float, float, float]  # x, y, w, h in [0, 1]
    confidence: float
    keypoints: dict[str, tuple[float, float]]
    keypoints_norm: dict[str, tuple[float, float]]
    sharpness: float = 0.0
    brightness: float = 0.0
    appearance: np.ndarray | None = field(default=None, repr=False)
    pose: dict[str, float] | None = None
    landmarks: dict[str, list[list[float]]] | None = None
    dense_landmark_count: int = 0

    def to_dict(self) -> dict:
        data = {
            "bbox": [round(v, 2) for v in self.bbox],
            "bbox_norm": [round(v, 5) for v in self.bbox_norm],
            "confidence": round(float(self.confidence), 4),
            "keypoints": {
                k: [round(v[0], 2), round(v[1], 2)] for k, v in self.keypoints.items()
            },
            "keypoints_norm": {
                k: [round(v[0], 5), round(v[1], 5)] for k, v in self.keypoints_norm.items()
            },
            "sharpness": round(float(self.sharpness), 2),
            "brightness": round(float(self.brightness), 2),
        }
        if self.pose is not None:
            data["pose"] = self.pose
        if self.landmarks is not None:
            data["landmarks"] = self.landmarks
            data["dense_landmark_count"] = self.dense_landmark_count
        return data


def _clamp_box(
    x: float, y: float, w: float, h: float, img_w: int, img_h: int
) -> tuple[float, float, float, float]:
    x1 = max(0.0, min(float(img_w - 1), x))
    y1 = max(0.0, min(float(img_h - 1), y))
    x2 = max(x1 + 1.0, min(float(img_w), x + w))
    y2 = max(y1 + 1.0, min(float(img_h), y + h))
    return (x1, y1, x2 - x1, y2 - y1)


def _crop_metrics_and_descriptor(
    bgr: np.ndarray, bbox: tuple[float, float, float, float]
) -> tuple[float, float, np.ndarray]:
    img_h, img_w = bgr.shape[:2]
    x, y, w, h = bbox
    x1 = max(0, int(math.floor(x)))
    y1 = max(0, int(math.floor(y)))
    x2 = min(img_w, int(math.ceil(x + w)))
    y2 = min(img_h, int(math.ceil(y + h)))
    crop = bgr[y1:y2, x1:x2]
    if crop.size == 0:
        return 0.0, 0.0, np.zeros(48, dtype=np.float32)

    resized = cv2.resize(crop, (64, 64), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(gray.mean())

    # Compact 2x2 spatial Lab + HSV descriptor on inner face region (reduces background bleed)
    inner = resized[8:56, 8:56]
    hsv = cv2.cvtColor(inner, cv2.COLOR_BGR2HSV)
    lab = cv2.cvtColor(inner, cv2.COLOR_BGR2LAB)
    feats: list[np.ndarray] = []
    for row in (slice(0, 24), slice(24, 48)):
        for col in (slice(0, 24), slice(24, 48)):
            h_hist = cv2.calcHist([hsv[row, col]], [0], None, [6], [0, 180]).flatten()
            a_hist = cv2.calcHist([lab[row, col]], [1], None, [3], [64, 192]).flatten()
            b_hist = cv2.calcHist([lab[row, col]], [2], None, [3], [64, 192]).flatten()
            feats.extend((h_hist, a_hist, b_hist))
    vec = np.concatenate(feats).astype(np.float32)
    norm = float(np.linalg.norm(vec))
    if norm > 1e-6:
        vec /= norm
    return sharpness, brightness, vec


def _suppress_nested(
    faces: list[DetectedFace], containment_thresh: float = 0.72
) -> list[DetectedFace]:
    """Remove lower-confidence nested/duplicate detections of the same face."""
    ordered = sorted(faces, key=lambda f: f.confidence, reverse=True)
    kept: list[DetectedFace] = []
    for cand in ordered:
        cx1, cy1, cw, ch = cand.bbox
        cx2, cy2 = cx1 + cw, cy1 + ch
        c_area = max(1.0, cw * ch)
        duplicate = False
        for ref in kept:
            rx1, ry1, rw, rh = ref.bbox
            rx2, ry2 = rx1 + rw, ry1 + rh
            ix1, iy1 = max(cx1, rx1), max(cy1, ry1)
            ix2, iy2 = min(cx2, rx2), min(cy2, ry2)
            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            if inter <= 0.0:
                continue
            r_area = max(1.0, rw * rh)
            iou = inter / max(1.0, c_area + r_area - inter)
            containment = inter / min(c_area, r_area)
            if iou > 0.45 or containment > containment_thresh:
                duplicate = True
                break
        if not duplicate:
            kept.append(cand)
    return kept


class YuNetDetector:
    """Verified OpenCV YuNet face detector optimized for bounded CPU execution."""

    def __init__(
        self,
        *,
        models_dir: Path = DEFAULT_MODELS_DIR,
        score_threshold: float = 0.62,
        nms_threshold: float = 0.30,
        max_dim: int = 640,
        min_face: int = 16,
        device: str = "cpu",
    ):
        self.spec = verify_model("yunet", models_dir)
        self.score_threshold = score_threshold
        self.nms_threshold = nms_threshold
        self.max_dim = max_dim
        self.min_face = min_face
        self.provider = "OpenCV CPU"
        self.fallback = None
        self.accel = None
        if device != "cpu":
            from .device import available_onnx_providers
            from .yunet_runtime import AcceleratedYuNet

            choices = {"cuda": "CUDAExecutionProvider", "dml": "DmlExecutionProvider"}
            for kind, provider in choices.items():
                if device not in ("auto", kind):
                    continue
                if provider not in available_onnx_providers() or max_dim > 640:
                    self.fallback = (
                        "Provider unavailable or resolution exceeds static model input"
                    )
                    continue
                try:
                    self.accel = AcceleratedYuNet(self.spec.path, provider)
                    self.provider = provider
                    self.fallback = None
                    break
                except Exception as exc:
                    self.fallback = type(exc).__name__
        self._detector = cv2.FaceDetectorYN.create(
            str(self.spec.path),
            "",
            (320, 320),
            score_threshold,
            nms_threshold,
            5000,
        )

    def detect(self, frame: np.ndarray, *, context: dict | None = None) -> list[DetectedFace]:
        if frame is None or frame.size == 0:
            return []
        img_h, img_w = frame.shape[:2]
        scale = min(1.0, self.max_dim / float(max(img_h, img_w)))
        if scale < 1.0:
            small_w = max(32, int(round(img_w * scale)))
            small_h = max(32, int(round(img_h * scale)))
            work = cv2.resize(frame, (small_w, small_h), interpolation=cv2.INTER_AREA)
            scale_x = img_w / float(small_w)
            scale_y = img_h / float(small_h)
        else:
            work = frame
            small_w, small_h = img_w, img_h
            scale_x = scale_y = 1.0

        if self.accel:
            try:
                raw = self.accel.infer(work, self.score_threshold, self.nms_threshold)
            except Exception as exc:
                self.accel = None
                self.fallback = type(exc).__name__
                self.provider = "OpenCV CPU"
        if not self.accel:
            self._detector.setInputSize((small_w, small_h))
            _, raw = self._detector.detect(work)
        if raw is None or len(raw) == 0:
            return []

        faces: list[DetectedFace] = []
        kp_names = ("right_eye", "left_eye", "nose_tip", "right_mouth", "left_mouth")
        for row in raw:
            conf = float(row[14])
            if not np.isfinite(row).all() or not self.score_threshold <= conf <= 1:
                continue
            bx, by, bw, bh = _clamp_box(
                float(row[0]) * scale_x,
                float(row[1]) * scale_y,
                float(row[2]) * scale_x,
                float(row[3]) * scale_y,
                img_w,
                img_h,
            )
            if min(bw, bh) < self.min_face:
                continue
            keypoints: dict[str, tuple[float, float]] = {}
            keypoints_norm: dict[str, tuple[float, float]] = {}
            for idx, name in enumerate(kp_names):
                kx = max(0.0, min(float(img_w), float(row[4 + idx * 2]) * scale_x))
                ky = max(0.0, min(float(img_h), float(row[5 + idx * 2]) * scale_y))
                keypoints[name] = (kx, ky)
                keypoints_norm[name] = (kx / img_w, ky / img_h)

            sharpness, brightness, appearance = _crop_metrics_and_descriptor(
                frame, (bx, by, bw, bh)
            )
            faces.append(
                DetectedFace(
                    bbox=(bx, by, bw, bh),
                    bbox_norm=(bx / img_w, by / img_h, bw / img_w, bh / img_h),
                    confidence=conf,
                    keypoints=keypoints,
                    keypoints_norm=keypoints_norm,
                    sharpness=sharpness,
                    brightness=brightness,
                    appearance=appearance,
                )
            )
        return _suppress_nested(faces)


def _pose_from_matrix(matrix: np.ndarray) -> dict[str, float]:
    """Extract yaw, pitch, roll in degrees from MediaPipe 4x4 facial transformation matrix."""
    r = np.asarray(matrix, dtype=np.float64)[:3, :3]
    sy = math.sqrt(r[0, 0] * r[0, 0] + r[1, 0] * r[1, 0])
    if sy > 1e-6:
        pitch = math.degrees(math.atan2(r[2, 1], r[2, 2]))
        yaw = math.degrees(math.atan2(-r[2, 0], sy))
        roll = math.degrees(math.atan2(r[1, 0], r[0, 0]))
    else:
        pitch = math.degrees(math.atan2(-r[1, 2], r[1, 1]))
        yaw = math.degrees(math.atan2(-r[2, 0], sy))
        roll = 0.0
    return {
        "yaw": round(float(yaw), 2),
        "pitch": round(float(pitch), 2),
        "roll": round(float(roll), 2),
    }


class MediaPipeLandmarker:
    """Verified MediaPipe Face Landmarker for dense 478 landmarks and 3D head pose."""

    def __init__(
        self,
        *,
        models_dir: Path = DEFAULT_MODELS_DIR,
        num_faces: int = 4,
        min_confidence: float = 0.5,
    ):
        self.spec = verify_model("mediapipe_face_landmarker", models_dir)
        opts = vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(self.spec.path)),
            output_face_blendshapes=True,
            output_facial_transformation_matrixes=True,
            num_faces=num_faces,
            min_face_detection_confidence=min_confidence,
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(opts)

    def close(self) -> None:
        self._landmarker.close()

    def __enter__(self) -> MediaPipeLandmarker:
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def enrich_face(
        self, frame_bgr: np.ndarray, face: DetectedFace
    ) -> tuple[dict[str, list[list[float]]] | None, dict[str, float] | None, int]:
        """Run MediaPipe on a padded crop around a detected face and remap to full image coords."""
        img_h, img_w = frame_bgr.shape[:2]
        x, y, w, h = face.bbox
        pad_x = w * 0.45
        pad_y = h * 0.45
        x1 = max(0, int(math.floor(x - pad_x)))
        y1 = max(0, int(math.floor(y - pad_y)))
        x2 = min(img_w, int(math.ceil(x + w + pad_x)))
        y2 = min(img_h, int(math.ceil(y + h + pad_y)))
        crop = frame_bgr[y1:y2, x1:x2]
        grouped, pose, count = self.enrich_crop(crop, (x1, y1, img_w, img_h))
        face.landmarks = grouped
        face.pose = pose
        face.dense_landmark_count = count
        return grouped, pose, count

    def enrich_crop(
        self, crop_bgr: np.ndarray, origin_meta: tuple[int, int, int, int]
    ) -> tuple[dict[str, list[list[float]]] | None, dict[str, float] | None, int]:
        """Run MediaPipe on a pre-extracted padded crop and remap to normalized full-frame coords."""
        self.expressions = {}
        if crop_bgr is None or crop_bgr.size == 0:
            return None, None, 0
        x1, y1, img_w, img_h = origin_meta
        crop_h, crop_w = crop_bgr.shape[:2]
        scale = min(1.0, 512.0 / float(max(crop_h, crop_w)))
        if scale < 1.0:
            work = cv2.resize(
                crop_bgr,
                (max(32, int(round(crop_w * scale))), max(32, int(round(crop_h * scale)))),
                interpolation=cv2.INTER_AREA,
            )
        else:
            work = crop_bgr

        rgb = np.ascontiguousarray(cv2.cvtColor(work, cv2.COLOR_BGR2RGB))
        result = self._landmarker.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
        if not result.face_landmarks:
            return None, None, 0

        best_idx = 0
        best_dist = float("inf")
        for idx, lm_list in enumerate(result.face_landmarks):
            nose = lm_list[1]
            dist = (nose.x - 0.5) ** 2 + (nose.y - 0.5) ** 2
            if dist < best_dist:
                best_dist = dist
                best_idx = idx

        lm_list = result.face_landmarks[best_idx]
        grouped: dict[str, list[list[float]]] = {}
        for group_name, indices in LANDMARK_GROUPS.items():
            pts: list[list[float]] = []
            for pt_idx in indices:
                if pt_idx < len(lm_list):
                    pt = lm_list[pt_idx]
                    full_x = (x1 + pt.x * crop_w) / float(img_w)
                    full_y = (y1 + pt.y * crop_h) / float(img_h)
                    pts.append(
                        [
                            round(max(0.0, min(1.0, full_x)), 5),
                            round(max(0.0, min(1.0, full_y)), 5),
                        ]
                    )
            grouped[group_name] = pts

        pose = None
        if result.facial_transformation_matrixes and best_idx < len(
            result.facial_transformation_matrixes
        ):
            pose = _pose_from_matrix(result.facial_transformation_matrixes[best_idx])
        if result.face_blendshapes and best_idx < len(result.face_blendshapes):
            self.expressions = {
                s.category_name: round(float(s.score), 4)
                for s in result.face_blendshapes[best_idx]
                if s.category_name and s.category_name != "_neutral"
            }
        return grouped, pose, len(lm_list)


def encode_face_thumbnail(
    frame_bgr: np.ndarray,
    bbox: tuple[float, float, float, float],
    *,
    size: int = 192,
    quality: int = 86,
) -> bytes:
    """Crop a square padded portrait thumbnail and encode it as JPEG bytes."""
    img_h, img_w = frame_bgr.shape[:2]
    x, y, w, h = bbox
    cx = x + w * 0.5
    cy = y + h * 0.48
    side = max(w, h) * 1.45
    x1 = int(round(cx - side * 0.5))
    y1 = int(round(cy - side * 0.5))
    x2 = int(round(cx + side * 0.5))
    y2 = int(round(cy + side * 0.5))

    pad_l = max(0, -x1)
    pad_t = max(0, -y1)
    pad_r = max(0, x2 - img_w)
    pad_b = max(0, y2 - img_h)

    crop = frame_bgr[max(0, y1) : min(img_h, y2), max(0, x1) : min(img_w, x2)]
    if crop.size == 0:
        crop = np.zeros((size, size, 3), dtype=np.uint8)
    elif any((pad_l, pad_t, pad_r, pad_b)):
        crop = cv2.copyMakeBorder(crop, pad_t, pad_b, pad_l, pad_r, cv2.BORDER_REFLECT_101)
    thumb = cv2.resize(crop, (size, size), interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".jpg", thumb, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("Failed to encode face thumbnail")
    return encoded.tobytes()


def validate_reference_portrait(
    image_bgr: np.ndarray,
    detector: YuNetDetector,
    landmarker: MediaPipeLandmarker,
    face_index: int | None = None,
) -> dict:
    """Validate a reference photograph for face replacement suitability."""
    return validate_portrait_faces(
        image_bgr, detector.detect(image_bgr), landmarker, face_index
    )


def validate_portrait_faces(
    image_bgr: np.ndarray,
    faces: list[DetectedFace],
    landmarker: MediaPipeLandmarker,
    face_index: int | None,
) -> dict:
    """Sort detections in selection order and validate the chosen portrait."""
    img_h, img_w = image_bgr.shape[:2]
    issues: list[dict[str, str]] = []

    if not faces:
        issues.append(
            {
                "code": "no_face_detected",
                "severity": "error",
                "message": "No clear human face was detected in this reference photograph.",
            }
        )
        return {
            "valid": False,
            "face_count": 0,
            "primary_face": None,
            "faces": [],
            "quality": {
                "score": 0.0,
                "image_width": img_w,
                "image_height": img_h,
                "face_width": 0,
                "face_height": 0,
                "coverage_ratio": 0.0,
                "sharpness": 0.0,
                "brightness": 0.0,
                "pose": None,
                "landmarks_detected": False,
            },
            "issues": issues,
        }

    # Sort by combined area and confidence so primary subject comes first
    faces.sort(key=lambda f: (f.bbox[2] * f.bbox[3]) * f.confidence, reverse=True)
    if (len(faces) > 1 and face_index is None) or (
        face_index is not None and not 0 <= face_index < len(faces)
    ):
        return {
            "valid": False,
            "selection_required": True,
            "face_count": len(faces),
            "primary_face": None,
            "faces": [f.to_dict() for f in faces],
            "quality": {"score": 0},
            "issues": [
                {
                    "code": "multiple_faces_detected"
                    if len(faces) > 1
                    else "invalid_face_index",
                    "severity": "error",
                    "message": "Choose the intended face before assigning this portrait.",
                }
            ],
        }
    primary = faces[face_index or 0]
    landmarker.enrich_face(image_bgr, primary)
    bx, by, bw, bh = primary.bbox
    min_side = min(bw, bh)
    coverage = (bw * bh) / max(1.0, float(img_w * img_h))
    valid = True

    if min_side < 48:
        valid = False
        issues.append(
            {
                "code": "face_too_small",
                "severity": "error",
                "message": f"Detected face is too small ({int(bw)}x{int(bh)} px). Use a clearer closer portrait.",
            }
        )
    elif min_side < 96:
        issues.append(
            {
                "code": "low_face_resolution",
                "severity": "warning",
                "message": f"Face resolution is modest ({int(bw)}x{int(bh)} px). Higher-resolution portraits improve detail.",
            }
        )

    if primary.confidence < 0.72:
        issues.append(
            {
                "code": "low_confidence",
                "severity": "warning",
                "message": f"Face detection confidence is moderate ({primary.confidence:.0%}).",
            }
        )

    if primary.sharpness < 25.0:
        issues.append(
            {
                "code": "blurry_face",
                "severity": "warning",
                "message": "Reference face appears soft or blurry.",
            }
        )

    if primary.brightness < 38.0:
        issues.append(
            {
                "code": "too_dark",
                "severity": "warning",
                "message": "Reference portrait is underexposed or dark.",
            }
        )
    elif primary.brightness > 228.0:
        issues.append(
            {
                "code": "overexposed",
                "severity": "warning",
                "message": "Reference portrait appears overexposed.",
            }
        )

    margin_clip = bx <= 2 or by <= 2 or (bx + bw) >= img_w - 2 or (by + bh) >= img_h - 2
    if margin_clip:
        issues.append(
            {
                "code": "partially_cropped",
                "severity": "warning",
                "message": "Face sits right against the image edge and may be partially cropped.",
            }
        )

    pose_penalty = 0.0
    if primary.pose:
        yaw = abs(primary.pose["yaw"])
        pitch = abs(primary.pose["pitch"])
        roll = abs(primary.pose["roll"])
        if yaw > 35.0 or pitch > 25.0 or roll > 30.0:
            pose_penalty = 0.25
            issues.append(
                {
                    "code": "extreme_head_pose",
                    "severity": "warning",
                    "message": (
                        f"Strong head angle detected (yaw {primary.pose['yaw']:.0f}°, "
                        f"pitch {primary.pose['pitch']:.0f}°). A near-frontal portrait works best."
                    ),
                }
            )
    else:
        issues.append(
            {
                "code": "landmarks_unavailable",
                "severity": "warning",
                "message": "Dense facial landmarks could not be extracted; alignment may be reduced.",
            }
        )

    if (
        not primary.landmarks
        or primary.sharpness < 5
        or not 15 < primary.brightness < 247
        or (primary.pose and abs(primary.pose["yaw"]) > 60)
    ):
        valid = False
        issues.append(
            {
                "code": "unsuitable_reference",
                "severity": "error",
                "message": "Choose a sharper, evenly lit portrait with visible facial landmarks.",
            }
        )
    # Composite quality score in [0, 1]
    res_score = min(1.0, min_side / 220.0)
    sharp_score = min(1.0, primary.sharpness / 140.0)
    conf_score = max(0.0, min(1.0, primary.confidence))
    lm_bonus = 0.1 if primary.dense_landmark_count >= 468 else 0.0
    quality_score = max(
        0.0,
        min(
            1.0,
            0.35 * conf_score
            + 0.30 * res_score
            + 0.25 * sharp_score
            + lm_bonus
            - pose_penalty,
        ),
    )

    return {
        "valid": valid,
        "face_index": face_index or 0,
        "expressions": landmarker.expressions,
        "face_count": len(faces),
        "primary_face": primary.to_dict(),
        "faces": [f.to_dict() for f in faces],
        "quality": {
            "score": round(quality_score, 3),
            "image_width": img_w,
            "image_height": img_h,
            "face_width": int(round(bw)),
            "face_height": int(round(bh)),
            "coverage_ratio": round(coverage, 4),
            "sharpness": round(primary.sharpness, 2),
            "brightness": round(primary.brightness, 2),
            "pose": primary.pose,
            "landmarks_detected": primary.dense_landmark_count > 0,
            "dense_landmark_count": primary.dense_landmark_count,
        },
        "issues": issues,
    }
