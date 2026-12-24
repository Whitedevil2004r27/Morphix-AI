"""Landmark-guided facial masking, color/lighting matching, and confidence-aware temporal smoothing."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Protocol

import cv2
import numpy as np

from .quality import Quality, foreground, recover, validated
from .swapper import AlignedFace


class Blender(Protocol):
    def blend(
        self,
        frame_bgr: np.ndarray,
        swapped_256_bgr: np.ndarray,
        aligned: AlignedFace,
        *,
        settings: dict,
    ) -> np.ndarray: ...


@dataclass
class _TemporalTrackState:
    kps5: np.ndarray
    last_frame_index: int
    lab_mean: np.ndarray | None = None
    lab_std: np.ndarray | None = None
    contour: np.ndarray | None = None
    previous_patch: np.ndarray | None = None
    previous_target: np.ndarray | None = None
    history: float = 0
    clear_crop: np.ndarray | None = None
    risk: np.ndarray | None = None


class TemporalStabilizer:
    """Confidence-aware temporal smoother for alignment keypoints and skin/lighting statistics."""

    def __init__(self, max_gap_frames: int = 2):
        self.max_gap_frames = max_gap_frames
        self._states: dict[str, _TemporalTrackState] = {}

    def reset(self, track_id: str | None = None) -> None:
        if track_id is None:
            self._states.clear()
        else:
            self._states.pop(track_id, None)

    def smooth_keypoints(
        self,
        track_id: str,
        kps5: np.ndarray,
        *,
        frame_index: int,
        confidence: float,
        motion_consistency: float,
    ) -> np.ndarray:
        strength = max(0.0, min(1.0, float(motion_consistency)))
        state = self._states.get(track_id)
        if (
            state is None
            or not 0 < frame_index - state.last_frame_index <= self.max_gap_frames
        ):
            self._states[track_id] = _TemporalTrackState(
                kps5=kps5.astype(np.float32).copy(), last_frame_index=frame_index
            )
            return kps5.astype(np.float32)

        state.history = 0
        if strength <= 0.01:
            state.kps5 = kps5.astype(np.float32).copy()
            state.last_frame_index = frame_index
            return state.kps5.copy()

        # Adaptive responsiveness: smooth micro-jitter heavily, yield quickly on fast head turns
        eye_span = max(16.0, float(np.linalg.norm(kps5[1] - kps5[0])))
        delta_norm = float(np.mean(np.linalg.norm(kps5 - state.kps5, axis=1))) / eye_span
        state.history = float(
            strength * max(0, 1 - delta_norm * 9) * np.clip((confidence - 0.68) * 4, 0, 1)
        )
        if delta_norm > 0.16:
            state.clear_crop = state.risk = None
            state.lab_mean = None
            state.previous_patch = state.previous_target = state.contour = None
            # Large sudden jump -> reset rather than lagging across motion
            state.kps5 = kps5.astype(np.float32).copy()
            state.last_frame_index = frame_index
            return state.kps5.copy()

        # Higher motion_consistency -> lower alpha (stronger smoothing) on small jitter
        base_alpha = 1.0 - 0.65 * strength
        motion_boost = min(0.80, delta_norm * 5.0)
        conf_weight = max(0.4, min(1.0, float(confidence)))
        alpha = min(
            1.0, max(0.20, (base_alpha + motion_boost) * conf_weight + (1 - conf_weight) * 0.2)
        )

        smoothed = (alpha * kps5 + (1.0 - alpha) * state.kps5).astype(np.float32)
        state.kps5 = smoothed
        state.last_frame_index = frame_index
        return smoothed.copy()

    def smooth_contour(self, tid, points):
        state = self._states.get(tid)
        if state is None or points is None:
            return points
        if state.contour is not None and state.contour.shape == points.shape:
            delta = state.contour - points
            weight = np.maximum(0, 1 - np.linalg.norm(delta, axis=1, keepdims=True) / 7)
            points = points + delta * weight * state.history * 0.7
        state.contour = points.copy()
        return points

    def foreground_mask(self, tid, target, mask, gray=None):
        state = self._states.get(tid)
        if state is None:
            return foreground(target, None, mask, gray)
        risk = foreground(target, state.clear_crop, mask, gray)
        # Retain the last unobstructed pixels under an entering object.
        if state.clear_crop is None:
            state.clear_crop = target.copy()
        else:
            cv2.copyTo(target, (risk < 0.1).astype(np.uint8), state.clear_crop)
        if state.risk is not None:
            risk = np.maximum(risk, state.risk * 0.35 * state.history)
        state.risk = risk
        return risk

    def stabilize_patch(self, tid, target, patch, features):
        """Gate aligned history with current motion. Never average blink or lip interiors."""
        state = self._states.get(tid)
        if state is None:
            return patch
        gray = cv2.cvtColor(target, cv2.COLOR_BGR2GRAY)
        if state.previous_patch is not None and state.history > 0:
            change = cv2.blur(cv2.absdiff(gray, state.previous_target), (7, 7))
            shift = cv2.cvtColor(cv2.absdiff(patch, state.previous_patch), cv2.COLOR_BGR2GRAY)
            weight = np.clip(1 - change.astype(np.float32) / 15, 0, 1) * np.clip(
                1 - shift.astype(np.float32) / 32, 0, 1
            )
            weight *= 0.78 * state.history * (1 - features)
            patch = cv2.blendLinear(state.previous_patch, patch, weight, 1 - weight)
        state.previous_patch = patch
        state.previous_target = gray
        return patch

    def smooth_lab_stats(
        self,
        track_id: str,
        mean: np.ndarray,
        std: np.ndarray,
        *,
        frame_index: int,
        flicker_reduction: bool,
    ) -> tuple[np.ndarray, np.ndarray]:
        state = self._states.get(track_id)
        if state is None or not flicker_reduction:
            return mean, std
        if (
            state.lab_mean is None
            or (frame_index - state.last_frame_index) > self.max_gap_frames
        ):
            state.lab_mean = mean.copy()
            state.lab_std = std.copy()
            return mean, std
        # Detect abrupt lighting change and reset rather than smearing across lighting jumps
        if float(np.abs(mean[0] - state.lab_mean[0])) > 22.0:
            state.lab_mean = mean.copy()
            state.lab_std = std.copy()
            return mean, std
        alpha = 0.35
        state.lab_mean = alpha * mean + (1.0 - alpha) * state.lab_mean
        state.lab_std = alpha * std + (1.0 - alpha) * state.lab_std
        return state.lab_mean.copy(), state.lab_std.copy()


def _canonical_face_mask(
    size: int = 256,
    *,
    edge_blending: float = 0.75,
    oval_points_256: np.ndarray | None = None,
) -> np.ndarray:
    """Build a conservative inner-face float32 mask in [0, 1] preserving hair, ears, and neck."""
    mask = np.zeros((size, size), np.uint8)
    if oval_points_256 is not None and len(oval_points_256) >= 12:
        pts = np.rint(oval_points_256).astype(np.int32)
        cv2.fillPoly(mask, [pts], 255)
    else:
        cv2.ellipse(
            mask,
            (size // 2, round(0.53 * size)),
            (round(0.34 * size), round(0.39 * size)),
            0,
            0,
            360,
            255,
            -1,
        )
    # Fade entirely inside the actual silhouette and away from crop boundaries.
    border = max(2, size // 48)
    mask[:border] = mask[-border:] = 0
    mask[:, :border] = mask[:, -border:] = 0
    distance = cv2.distanceTransform(mask, cv2.DIST_L2, 3)
    scale = np.clip(distance.max() / 80, 0.65, 1.25)
    y = np.arange(size, dtype=np.float32)[:, None] / size
    inset = scale * (2 + np.clip((0.38 - y) * 26, 0, 9) + np.clip((y - 0.73) * 14, 0, 4))
    t = np.clip(
        (distance - inset) / (scale * (6 + 15 * float(np.clip(edge_blending, 0, 1)))), 0, 1
    ).astype(np.float32)
    return t * t * (3 - 2 * t)


def _features(landmarks, shape, affine, expressions):
    """Masks follow the current eye and lip polygons independently of alignment smoothing."""
    protect = np.zeros((256, 256), np.float32)
    features = np.zeros_like(protect)
    for name, score in (
        ("left_eye", "eyeBlinkRight"),
        ("right_eye", "eyeBlinkLeft"),
        ("outer_lips", "jawOpen"),
    ):
        pts = (landmarks or {}).get(name)
        if not pts:
            continue
        xy = np.asarray(pts, np.float32)[:, :2] * np.array(shape[:2][::-1], np.float32)
        poly = np.rint(cv2.transform(xy[None], affine)[0]).astype(np.int32)
        activity = float(np.clip((expressions.get(score, 0) - 0.12) * 1.3, 0, 1))
        if name != "outer_lips":
            # Preserve a closed eyelid even when its polygon collapses to a line.
            span = np.ptp(poly, axis=0)
            if span[1] < 0.16 * span[0]:
                activity = max(activity, 0.85)
        hull = cv2.convexHull(poly)
        cv2.fillConvexPoly(features, hull, 1)
        cv2.fillConvexPoly(protect, hull, 0.015 + 0.87 * activity)
    return tuple(
        cv2.GaussianBlur(cv2.dilate(m, np.ones((5, 5), np.uint8)), (11, 11), 2)
        for m in (features, protect)
    )


def _guard_occlusions(target, generated, features, gray=None):
    # Conservative image cues only. Local contrast and strong color disagreement
    # catch dark strands, rims and non-skin objects. Skin-colored hands can be missed.
    if gray is None:
        gray = cv2.cvtColor(target, cv2.COLOR_BGR2GRAY)
    diff = cv2.absdiff(target, generated)
    luma = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)
    dark = cv2.subtract(cv2.blur(gray, (15, 15)), gray)
    # Isolated dark pixels often belong to the target iris, nostrils, or brows.
    # Require spatial support for a foreground object before restoring it.
    candidate = (
        (luma > 98)
        | ((gray < 36) & (luma > 48))
        | ((dark > 44) & (luma > 56) & (features < 0.15))
    ).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(candidate)
    # Evaluate all components in one pass, including highly textured frames.
    _, y, w, h, area = stats.T
    accept = (
        (area >= 650)
        | (h >= 42)
        | ((w >= 60) & (h >= 10))
        | ((area >= 55) & (((h > 29) & (h > 2 * w)) | ((y < 62) & (h >= 16))))
    ).astype(np.float32)
    accept[0] = 0  # Background
    # Dense opaque patches can also darken the generated image. In that case
    # disagreement alone misses the interior. Reject thin brows and lashes.
    opaque = cv2.morphologyEx(
        (gray < 22).astype(np.uint8), cv2.MORPH_OPEN, np.ones((11, 11), np.uint8)
    )
    risk = cv2.dilate(np.maximum(accept[labels], opaque), np.ones((3, 3), np.uint8))
    return np.maximum(risk, cv2.GaussianBlur(risk, (11, 11), 2))


_RAMP_256 = np.arange(256, dtype=np.float32)[:, None]
_DETAIL_LOOKUP_511 = np.arange(-255, 256, dtype=np.float32)
_DETAIL_WEIGHT_511 = _DETAIL_LOOKUP_511 * np.clip(
    (26.0 - np.abs(_DETAIL_LOOKUP_511)) / 17.0, 0.0, 1.0
)


def _match_color_and_lighting(
    swapped_bgr: np.ndarray,
    target_bgr: np.ndarray,
    mask_256: np.ndarray,
    *,
    skin_tone_blending: float,
    lighting_correction: bool,
    local_light_weight: float = 1.0,
    stabilizer: TemporalStabilizer | None = None,
    track_id: str | None = None,
    frame_index: int = 0,
    flicker_reduction: bool = True,
) -> np.ndarray:
    skin_w = max(0.0, min(1.0, float(skin_tone_blending)))
    if skin_w <= 0.01 and not lighting_correction:
        return swapped_bgr

    core = (mask_256 > 0.55).astype(np.uint8)
    tgt_lab = cv2.cvtColor(target_bgr, cv2.COLOR_BGR2LAB)
    swp_lab = cv2.cvtColor(swapped_bgr, cv2.COLOR_BGR2LAB)
    # Reject clipped shadows and highlights from the skin statistics.
    core[(tgt_lab[:, :, 0] < 32) | (tgt_lab[:, :, 0] > 235)] = 0
    if cv2.countNonZero(core) < 64:
        return swapped_bgr
    tgt_mean, tgt_std = (a.ravel() for a in cv2.meanStdDev(tgt_lab, mask=core))
    swp_mean, swp_std = (a.ravel() for a in cv2.meanStdDev(swp_lab, mask=core))
    if stabilizer is not None and track_id is not None:
        tgt_mean, tgt_std = stabilizer.smooth_lab_stats(
            track_id,
            tgt_mean,
            tgt_std,
            frame_index=frame_index,
            flicker_reduction=flicker_reduction,
        )

    weights = np.array([0.72 if lighting_correction else 0, skin_w, skin_w])
    gain = np.clip(np.maximum(tgt_std, 4) / np.maximum(swp_std, 4), 0.82, 1.2)
    offset = np.clip(tgt_mean - swp_mean, -20, 20)
    lut = _RAMP_256 + weights * ((_RAMP_256 - swp_mean) * (gain - 1) + offset)
    lab = cv2.LUT(swp_lab, np.clip(np.rint(lut), 0, 255).astype(np.uint8).reshape(256, 1, 3))
    if lighting_correction and local_light_weight > 0:
        # Match the broad light field without copying nose or eye geometry.
        residual = tgt_lab[:, :, 0].astype(np.float32) - lab[:, :, 0]
        low = cv2.resize(residual, (10, 10), interpolation=cv2.INTER_AREA)
        light = cv2.resize(cv2.blur(low, (3, 3)), (256, 256), interpolation=cv2.INTER_CUBIC)
        lab[:, :, 0] = cv2.addWeighted(
            lab[:, :, 0],
            1,
            np.clip(light, -16, 16),
            0.32 * local_light_weight,
            0,
            dtype=cv2.CV_8U,
        )
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def _restore_detail(original, warped, amount):
    """Only transfer a bounded achromatic high band at the original pixel scale."""
    if amount <= 0:
        return warped
    gray = cv2.cvtColor(original, cv2.COLOR_BGR2GRAY)
    band = cv2.addWeighted(gray, 1, cv2.GaussianBlur(gray, (5, 5), 1.15), -1, 128)
    # Suppress strong edges that could introduce a second set of facial features.
    detail = cv2.LUT(band, np.rint(amount * _DETAIL_WEIGHT_511[127:383]).astype(np.int16))
    return cv2.add(warped, cv2.merge([detail] * 3), dtype=cv2.CV_8U)


DEFAULT_QUALITY = Quality.from_settings({})


class FaceBlender:
    """Blend native 256 or 512 pixel faces with shared 256 pixel protection masks."""

    @staticmethod
    def prepare_masks(
        frame_bgr,
        aligned,
        oval_points_full,
        landmarks,
        expressions,
        edge_blending,
        flicker_reduction,
        quality,
        stabilizer,
        track_id,
        timings,
    ):
        """Compute target-only masks once, independently of generator output."""
        start = time.perf_counter()
        oval_256 = None
        if oval_points_full is not None and len(oval_points_full) >= 12:
            ones = np.ones((len(oval_points_full), 1), dtype=np.float32)
            homog = np.hstack([oval_points_full.astype(np.float32), ones])
            oval_256 = homog @ aligned.affine_matrix.T

        if stabilizer and flicker_reduction:
            oval_256 = stabilizer.smooth_contour(track_id, oval_256)
        features, protect = _features(
            landmarks, frame_bgr.shape, aligned.affine_matrix, expressions or {}
        )
        mask_256 = _canonical_face_mask(
            256, edge_blending=edge_blending, oval_points_256=oval_256
        )
        seg_start = time.perf_counter()
        gray = cv2.cvtColor(aligned.crop_bgr, cv2.COLOR_BGR2GRAY)
        extra = None
        if quality.enhanced:
            extra = (
                stabilizer.foreground_mask(track_id, aligned.crop_bgr, mask_256, gray)
                if stabilizer
                else foreground(aligned.crop_bgr, None, mask_256, gray)
            )

        if timings is not None:
            timings["mask_ms"] += (seg_start - start) * 1000
            timings["occlusion_ms"] = (
                timings.get("occlusion_ms", 0) + (time.perf_counter() - seg_start) * 1000
            )
        return features, protect, mask_256, gray, extra

    def composite(
        self,
        frame_bgr: np.ndarray,
        swapped_256_bgr: np.ndarray,
        aligned: AlignedFace,
        *,
        edge_blending: float = 0.75,
        skin_tone_blending: float = 0.70,
        lighting_correction: bool = True,
        flicker_reduction: bool = True,
        oval_points_full: np.ndarray | None = None,
        exclude_boxes: tuple = (),
        landmarks: dict | None = None,
        expressions: dict | None = None,
        detail: float = 0.55,
        expression_preservation: float = 0.95,
        timings: dict | None = None,
        quality: Quality = DEFAULT_QUALITY,
        score=None,
        counters=None,
        stabilizer: TemporalStabilizer | None = None,
        track_id: str | None = None,
        frame_index: int = 0,
        in_place: bool = False,
        defer_warp: bool = False,
        prepared: tuple | None = None,
    ) -> np.ndarray | Callable[[], np.ndarray]:
        started = time.perf_counter()
        img_h, img_w = frame_bgr.shape[:2]
        native = None
        if swapped_256_bgr.shape[:2] == (512, 512):
            native = swapped_256_bgr
            swapped_256_bgr = cv2.resize(native, (256, 256), interpolation=cv2.INTER_AREA)
        analysis_patch = swapped_256_bgr

        if prepared is None:
            prepared = self.prepare_masks(
                frame_bgr,
                aligned,
                oval_points_full,
                landmarks,
                expressions,
                edge_blending,
                flicker_reduction,
                quality,
                stabilizer,
                track_id,
                timings,
            )
            started = time.perf_counter()
        features, protect, mask_256, gray, extra = prepared
        seg_start = time.perf_counter()
        risk = _guard_occlusions(aligned.crop_bgr, swapped_256_bgr, features, gray)
        if extra is not None:
            risk = np.maximum(risk, extra)
        seg_ms = (time.perf_counter() - seg_start) * 1000
        mask_256 *= 1 - np.clip(risk, 0, 1)
        mask_256 *= 1 - expression_preservation * protect
        # Protect every other detected face, even at the edges of a close pairing.
        for bx, by, bw, bh in exclude_boxes:
            if bx >= img_w or by >= img_h:
                continue
            other = np.array(
                [[bx, by], [bx + bw, by], [bx + bw, by + bh], [bx, by + bh]], np.float32
            )
            poly = cv2.transform(other[None], aligned.affine_matrix)[0]
            hole = np.ones_like(mask_256)
            cv2.fillConvexPoly(hole, np.rint(poly).astype(np.int32), 0)
            mask_256 *= cv2.blur(cv2.erode(hole, np.ones((11, 11), np.uint8)), (7, 7))
        if timings is not None:
            timings["mask_ms"] += (time.perf_counter() - started) * 1000 - seg_ms
            timings["occlusion_ms"] = timings.get("occlusion_ms", 0) + seg_ms
        if cv2.countNonZero((mask_256 > 0.5).astype(np.uint8)) < 512:
            return frame_bgr
        # Below native resolution, local illumination carries too much of the
        # original facial geometry. Retain global matching and fade local transfer.
        native_scale = float(np.linalg.norm(aligned.inv_matrix[:, 0]))
        local_weight = float(np.clip((native_scale - 1) * 2, 0, 1))
        matched_256 = _match_color_and_lighting(
            swapped_256_bgr,
            aligned.crop_bgr,
            mask_256 * (1 - features),
            skin_tone_blending=skin_tone_blending,
            lighting_correction=lighting_correction,
            local_light_weight=0 if quality.fast else local_weight,
            stabilizer=stabilizer,
            track_id=track_id,
            frame_index=frame_index,
            flicker_reduction=flicker_reduction,
        )

        if stabilizer is not None and flicker_reduction:
            t = time.perf_counter()
            if not quality.fast:
                matched_256 = stabilizer.stabilize_patch(
                    track_id, aligned.crop_bgr, matched_256, np.maximum(features, risk)
                )
            if timings is not None:
                timings["temporal_ms"] = (
                    timings.get("temporal_ms", 0) + (time.perf_counter() - t) * 1000
                )
        if quality.restoration > 0:
            t = time.perf_counter()
            support = np.clip((mask_256 - 0.55) / 0.4, 0, 1) * (1 - protect)
            candidate = recover(matched_256, quality.restoration, support, features)
            check_start = time.perf_counter()
            checked = validated(matched_256, candidate, score)
            if timings is not None:
                timings["identity_check_ms"] = (
                    timings.get("identity_check_ms", 0)
                    + (time.perf_counter() - check_start) * 1000
                )
            if checked is matched_256 and counters is not None:
                counters["restoration_rejected"] += 1
            matched_256 = checked
            if timings is not None:
                timings["restoration_ms"] = (
                    timings.get("restoration_ms", 0) + (check_start - t) * 1000
                )
        # Warp only pixels touched by the mask (plus interpolation support).
        x, y, w, h = cv2.boundingRect((mask_256 > 0).astype(np.uint8))
        if w * h == 0:
            return frame_bgr
        corners = np.array(
            [[x, y, 1], [x + w, y, 1], [x + w, y + h, 1], [x, y + h, 1]], np.float32
        )
        warped_corners = corners @ aligned.inv_matrix.T
        x1 = max(0, int(np.floor(warped_corners[:, 0].min())) - 2)
        y1 = max(0, int(np.floor(warped_corners[:, 1].min())) - 2)
        x2 = min(img_w, int(np.ceil(warped_corners[:, 0].max())) + 2)
        y2 = min(img_h, int(np.ceil(warped_corners[:, 1].max())) + 2)
        roi_w = x2 - x1
        roi_h = y2 - y1
        if roi_w <= 2 or roi_h <= 2:
            return frame_bgr

        # Shift inverse matrix into ROI local coordinates to avoid full-frame warps
        roi_inv = aligned.inv_matrix.copy()
        roi_inv[0, 2] -= float(x1)
        roi_inv[1, 2] -= float(y1)

        # All track state has been updated. Only immutable patch data and the
        # exclusively owned frame travel to the existing encoder thread.
        finish = partial(
            _finish_frame,
            frame_bgr,
            matched_256,
            mask_256,
            roi_inv,
            (x1, y1, x2, y2),
            detail,
            in_place,
            features,
            protect,
            quality.fast,
            native,
            analysis_patch,
        )
        return finish if defer_warp else finish()


def _feature_detail(patch, features, protect, mask, amount):
    """Boost existing generated luminance edges without borrowing source eyes."""
    if amount <= 0:
        return patch
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    band = cv2.subtract(gray, cv2.GaussianBlur(gray, (7, 7), 1.25), dtype=cv2.CV_32F)
    # Suppress quantization noise and cap contrast changes at hard contours.
    band = np.sign(band) * np.maximum(np.abs(band) - 1, 0)
    gain = (0.62 + 1.35 * features) * amount
    support = np.clip((mask - 0.6) * 3, 0, 1) * (1 - protect)
    delta = np.rint(np.clip(band * gain, -12, 12) * support).astype(np.int16)
    return cv2.add(patch, cv2.merge([delta] * 3), dtype=cv2.CV_8U)


def _finish_frame(
    frame_bgr,
    matched_256,
    mask_256,
    roi_inv,
    bounds,
    detail,
    in_place,
    features,
    protect,
    fast,
    native,
    analysis_patch,
):
    x1, y1, x2, y2 = bounds
    roi_w, roi_h = x2 - x1, y2 - y1
    if not fast:
        scale = float(np.clip((min(roi_w, roi_h) - 140) / 120, 0, 1))
        matched_256 = _feature_detail(matched_256, features, protect, mask_256, detail * scale)
    face_inv = roi_inv
    if native is not None:
        # Lift the lighting, stabilization and detail corrections only. Preserve
        # the native generator pixels through the final inverse warp.
        correction = cv2.subtract(matched_256, analysis_patch, dtype=cv2.CV_16S)
        matched_256 = cv2.add(native, cv2.resize(correction, (512, 512)), dtype=cv2.CV_8U)
        face_inv = roi_inv.copy()
        face_inv[:, :2] *= 0.5
        face_inv[:, 2] -= 0.5 * face_inv[:, :2].sum(axis=1)
    warped_face = cv2.warpAffine(
        matched_256,
        face_inv,
        (roi_w, roi_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    warped_mask = cv2.warpAffine(
        mask_256,
        roi_inv,
        (roi_w, roi_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0.0,
    )
    out = frame_bgr.view() if in_place else frame_bgr.copy()
    original = frame_bgr[y1:y2, x1:x2]
    # For small target faces the high band carries feature contours rather
    # than fine skin texture. Fade it out below the native model resolution.
    texture_scale = float(np.clip((min(roi_w, roi_h) - 140) / 180, 0, 1))
    textured = _restore_detail(original, warped_face, detail * texture_scale)
    out[y1:y2, x1:x2] = cv2.blendLinear(textured, original, warped_mask, 1 - warped_mask)
    return out
