"""GHOST 1.0 + ArcFace ONNX face replacement engine with verified GPU/CPU execution."""

from __future__ import annotations

import gc
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np
import onnxruntime as ort

from .detector import (
    DetectedFace,
    MediaPipeLandmarker,
    YuNetDetector,
    validate_reference_portrait,
)
from .device import resolve_execution_device
from .models import DEFAULT_MODELS_DIR, verify_model

# Standard ArcFace 112x112 5-point alignment template (viewer left-to-right eye/mouth order)
ARCFACE_112_V2 = np.array(
    [
        [38.2946, 51.6963],
        [73.5318, 51.5014],
        [56.0252, 71.7366],
        [41.5493, 92.3655],
        [70.7299, 92.2041],
    ],
    dtype=np.float32,
)

# Canonical GHOST 1.0 256x256 5-point alignment template (arcface_112_v1 normalized * 256)
GHOST_256_TEMPLATE = (
    np.array(
        [
            [0.35473214, 0.45658929],
            [0.64526786, 0.45658929],
            [0.50000000, 0.61154464],
            [0.37913393, 0.77687500],
            [0.62086607, 0.77687500],
        ],
        dtype=np.float32,
    )
    * 256.0
)


class SwapperError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class Swapper(Protocol):
    def swap(self, frame: np.ndarray, *, context: dict) -> np.ndarray: ...


@dataclass
class ReferenceIdentity:
    embedding: np.ndarray  # (1, 512) float32 GHOST latent identity vector
    arcface_embedding: np.ndarray  # (1, 512) float32 raw ArcFace vector
    validation: dict
    face_index: int
    extract_ms: float


@dataclass
class AlignedFace:
    crop_bgr: np.ndarray  # (256, 256, 3) uint8
    affine_matrix: np.ndarray  # (2, 3) float32 src -> 256x256
    inv_matrix: np.ndarray  # (2, 3) float32 256x256 -> src
    kps5: np.ndarray  # (5, 2) float32


def keypoints_from_face(face: DetectedFace) -> np.ndarray:
    """Extract 5 keypoints in canonical viewer left-to-right order."""
    return np.array(
        [
            face.keypoints["right_eye"],
            face.keypoints["left_eye"],
            face.keypoints["nose_tip"],
            face.keypoints["right_mouth"],
            face.keypoints["left_mouth"],
        ],
        dtype=np.float32,
    )


def keypoints_from_norm_dict(
    kp_norm: dict[str, list[float] | tuple[float, float]], img_w: int, img_h: int
) -> np.ndarray:
    return np.array(
        [
            (kp_norm["right_eye"][0] * img_w, kp_norm["right_eye"][1] * img_h),
            (kp_norm["left_eye"][0] * img_w, kp_norm["left_eye"][1] * img_h),
            (kp_norm["nose_tip"][0] * img_w, kp_norm["nose_tip"][1] * img_h),
            (kp_norm["right_mouth"][0] * img_w, kp_norm["right_mouth"][1] * img_h),
            (kp_norm["left_mouth"][0] * img_w, kp_norm["left_mouth"][1] * img_h),
        ],
        dtype=np.float32,
    )


def validate_kps5(kps5: np.ndarray, img_w: int, img_h: int) -> bool:
    """Check that 5 facial keypoints form a finite, non-degenerate face geometry."""
    if kps5.shape != (5, 2) or not bool(np.isfinite(kps5).all()):
        return False
    # Allow slight margin outside frame for partially turning faces, reject wildly invalid coords
    if (
        kps5[:, 0].min() < -img_w * 0.25
        or kps5[:, 0].max() > img_w * 1.25
        or kps5[:, 1].min() < -img_h * 0.25
        or kps5[:, 1].max() > img_h * 1.25
    ):
        return False
    eye_dist = float(np.linalg.norm(kps5[1] - kps5[0]))
    if eye_dist < 10.0:
        return False
    eye_mid = 0.5 * (kps5[0] + kps5[1])
    mouth_mid = 0.5 * (kps5[3] + kps5[4])
    vertical_span = float(np.linalg.norm(mouth_mid - eye_mid))
    if vertical_span < 8.0 or vertical_span > eye_dist * 3.5:
        return False
    return True


def align_face_to_template(
    frame_bgr: np.ndarray,
    kps5: np.ndarray,
    template: np.ndarray,
    output_size: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Warp face to canonical template and return (crop_bgr, M, inv_M) or None if unstable."""
    img_h, img_w = frame_bgr.shape[:2]
    if not validate_kps5(kps5, img_w, img_h):
        return None
    matrix, _ = cv2.estimateAffinePartial2D(
        kps5.astype(np.float32), template.astype(np.float32), method=cv2.LMEDS
    )
    if matrix is None or not bool(np.isfinite(matrix).all()):
        return None
    scale = math.hypot(float(matrix[0, 0]), float(matrix[0, 1]))
    if not (0.04 <= scale <= 14.0):
        return None
    inv_matrix = cv2.invertAffineTransform(matrix)
    if inv_matrix is None or not bool(np.isfinite(inv_matrix).all()):
        return None
    crop = cv2.warpAffine(
        frame_bgr,
        matrix,
        (output_size, output_size),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return crop, matrix.astype(np.float32), inv_matrix.astype(np.float32)


class GhostFaceSwapper:
    """Modular GHOST 1.0 (256x256) ONNX face replacement engine with automatic CPU fallback."""

    def __init__(self, models_dir: Path = DEFAULT_MODELS_DIR):
        self.models_dir = models_dir
        self._arcface: ort.InferenceSession | None = None
        self._converter: ort.InferenceSession | None = None
        self._generator: ort.InferenceSession | None = None
        self.active_device: str = "cpu"
        self.active_provider: str = "CPUExecutionProvider"
        self.load_ms: float = 0.0
        self.fallback_reason: str | None = None

    @property
    def is_loaded(self) -> bool:
        return (
            self._arcface is not None
            and self._converter is not None
            and self._generator is not None
        )

    def _create_session(self, model_path: Path, providers: list[str]) -> ort.InferenceSession:
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        if providers == ["CPUExecutionProvider"]:
            opts.intra_op_num_threads = 4
            opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        if "DmlExecutionProvider" in providers:
            opts.enable_mem_pattern = False
        session = ort.InferenceSession(str(model_path), sess_options=opts, providers=providers)
        session.disable_fallback()
        if session.get_providers()[0] != providers[0]:
            raise RuntimeError("Requested execution provider did not initialize")
        return session

    def load(self, requested_device: str = "auto") -> dict:
        """Verify SHA-256 checksums and lazily initialize all three ONNX sessions."""
        device, providers = resolve_execution_device(requested_device, self.models_dir)
        if self.is_loaded and self.active_device == device:
            return {
                "device": self.active_device,
                "execution_provider": self.active_provider,
                "load_ms": 0.0,
                "fallback_reason": self.fallback_reason,
            }

        self.unload()
        t0 = time.perf_counter()
        try:
            arc_spec = verify_model("arcface_w600k_r50", self.models_dir)
            conv_spec = verify_model("arcface_converter_ghost", self.models_dir)
            gen_spec = verify_model("ghost_1_256", self.models_dir)
        except Exception as exc:
            raise SwapperError(
                "model_verification_failed", f"Model integrity check failed: {exc}"
            ) from exc

        try:
            self._arcface = self._create_session(arc_spec.path, providers)
            self._converter = self._create_session(conv_spec.path, providers)
            self._generator = self._create_session(gen_spec.path, providers)
            active_eps = self._generator.get_providers()
            self.active_provider = active_eps[0] if active_eps else "CPUExecutionProvider"
            if self.active_provider == "CUDAExecutionProvider":
                self.active_device = "cuda"
            elif self.active_provider == "DmlExecutionProvider":
                self.active_device = "dml"
            else:
                self.active_device = "cpu"
            self.fallback_reason = None
        except Exception as exc:
            # Automatic fallback to CPU if GPU initialization fails (e.g. VRAM OOM)
            if providers != ["CPUExecutionProvider"]:
                self.unload()
                self.fallback_reason = (
                    f"{providers[0]} init failed ({type(exc).__name__}); fell back to CPU"
                )
                cpu_providers = ["CPUExecutionProvider"]
                self._arcface = self._create_session(arc_spec.path, cpu_providers)
                self._converter = self._create_session(conv_spec.path, cpu_providers)
                self._generator = self._create_session(gen_spec.path, cpu_providers)
                self.active_device = "cpu"
                self.active_provider = "CPUExecutionProvider"
            else:
                raise SwapperError(
                    "model_load_failed", f"Failed to load models: {exc}"
                ) from exc

        self.load_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "device": self.active_device,
            "execution_provider": self.active_provider,
            "load_ms": self.load_ms,
            "fallback_reason": self.fallback_reason,
        }

    def unload(self) -> None:
        self._arcface = None
        self._converter = None
        self._generator = None
        gc.collect()

    def _fallback_to_cpu(self, reason: str) -> None:
        if self.active_device == "cpu":
            raise SwapperError("inference_failed", reason)
        self.load("cpu")
        self.fallback_reason = reason

    def extract_reference_identity(
        self,
        image_bgr: np.ndarray,
        detector: YuNetDetector,
        landmarker: MediaPipeLandmarker,
        *,
        face_index: int | None = None,
        require_explicit_selection: bool = False,
    ) -> ReferenceIdentity:
        """Validate reference portrait and extract reusable GHOST 1.0 identity embedding."""
        if not self.is_loaded:
            self.load()
        t0 = time.perf_counter()
        validation = validate_reference_portrait(image_bgr, detector, landmarker, face_index)
        if validation.get("selection_required"):
            raise SwapperError(
                "multiple_reference_faces"
                if face_index is None
                else "invalid_reference_face_index",
                "Explicit valid reference face required",
            )
        if not validation["valid"] or validation["face_count"] == 0:
            msg = (
                validation["issues"][0]["message"]
                if validation.get("issues")
                else "Reference portrait is unsuitable for identity extraction."
            )
            raise SwapperError("invalid_reference_portrait", msg)

        faces = detector.detect(image_bgr)
        faces.sort(key=lambda f: (f.bbox[2] * f.bbox[3]) * f.confidence, reverse=True)
        if len(faces) > 1 and require_explicit_selection and face_index is None:
            raise SwapperError(
                "multiple_reference_faces",
                f"Reference image contains {len(faces)} faces; specify face_index explicitly.",
            )
        chosen_idx = 0 if face_index is None else int(face_index)
        if not (0 <= chosen_idx < len(faces)):
            raise SwapperError(
                "invalid_reference_face_index",
                f"Selected face_index {chosen_idx} is out of range for {len(faces)} detected faces.",
            )

        selected_face = faces[chosen_idx]
        kps5 = keypoints_from_face(selected_face)
        aligned = align_face_to_template(image_bgr, kps5, ARCFACE_112_V2, 112)
        if aligned is None:
            raise SwapperError(
                "reference_alignment_failed",
                "Could not align reference face landmarks cleanly.",
            )
        crop_112, _, _ = aligned
        rgb_in = ((crop_112[:, :, ::-1].astype(np.float32) - 127.5) / 127.5).transpose(
            2, 0, 1
        )[None]

        try:
            arc_emb = self._arcface.run(["output"], {"input": rgb_in})[0]
            ghost_emb = self._converter.run(["output"], {"input": arc_emb.astype(np.float32)})[
                0
            ]
        except Exception as exc:
            self._fallback_to_cpu(f"Reference extraction GPU error ({type(exc).__name__})")
            arc_emb = self._arcface.run(["output"], {"input": rgb_in})[0]
            ghost_emb = self._converter.run(["output"], {"input": arc_emb.astype(np.float32)})[
                0
            ]

        if ghost_emb.shape != (1, 512) or not bool(np.isfinite(ghost_emb).all()):
            raise SwapperError(
                "invalid_identity_embedding", "Identity embedding contains NaN/Inf."
            )

        return ReferenceIdentity(
            embedding=ghost_emb.astype(np.float32),
            arcface_embedding=arc_emb.astype(np.float32),
            validation=validation,
            face_index=chosen_idx,
            extract_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    def reference_similarity(self, patch, identity):
        """Score a GHOST-aligned crop using the session already loaded for this job."""
        aligned = align_face_to_template(patch, GHOST_256_TEMPLATE, ARCFACE_112_V2, 112)
        if aligned is None:
            raise ValueError("Unusable restoration alignment")
        data = ((aligned[0][:, :, ::-1].astype(np.float32) - 127.5) / 127.5).transpose(
            2, 0, 1
        )[None]
        v = self._arcface.run(["output"], {"input": data})[0].ravel()
        ref = identity.arcface_embedding.ravel()
        denom = float(np.linalg.norm(v) * np.linalg.norm(ref))
        if not np.isfinite(denom) or denom < 1e-8:
            raise ValueError("Invalid identity vector")
        return float(v @ ref / denom)

    def align_target(self, frame_bgr: np.ndarray, kps5: np.ndarray) -> AlignedFace | None:
        aligned = align_face_to_template(frame_bgr, kps5, GHOST_256_TEMPLATE, 256)
        if aligned is None:
            return None
        crop, m, inv_m = aligned
        return AlignedFace(crop_bgr=crop, affine_matrix=m, inv_matrix=inv_m, kps5=kps5.copy())

    def swap_aligned(
        self,
        aligned: AlignedFace,
        identity: ReferenceIdentity,
        *,
        identity_strength: float = 0.85,
    ) -> np.ndarray:
        """Run genuine GHOST 1.0 ONNX inference on an aligned 256x256 target face."""
        if not self.is_loaded:
            self.load()
        strength = max(0.0, min(1.0, float(identity_strength)))
        if strength <= 0.0:
            return aligned.crop_bgr.copy()

        target_tensor = (
            (aligned.crop_bgr[:, :, ::-1].astype(np.float32) / 127.5) - 1.0
        ).transpose(2, 0, 1)[None]
        feeds = {"target": target_tensor, "source": identity.embedding}

        try:
            raw_out = self._generator.run(["0"], feeds)[0]
        except Exception as exc:
            self._fallback_to_cpu(f"Generator GPU error ({type(exc).__name__})")
            raw_out = self._generator.run(["0"], feeds)[0]

        if raw_out.shape != (1, 3, 256, 256) or not bool(np.isfinite(raw_out).all()):
            raise SwapperError(
                "invalid_swap_output", "Model produced non-finite or malformed output."
            )

        swapped_rgb = np.clip(
            (raw_out[0].transpose(1, 2, 0) + 1.0) * 127.5, 0.0, 255.0
        ).astype(np.uint8)
        swapped_bgr = swapped_rgb[:, :, ::-1]
        if strength < 0.999:
            swapped_bgr = cv2.addWeighted(
                swapped_bgr, strength, aligned.crop_bgr, 1.0 - strength, 0.0
            )
        return swapped_bgr
