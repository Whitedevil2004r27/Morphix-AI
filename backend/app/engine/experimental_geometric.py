"""Approach C — Isolated Experimental Legally Cleared Geometric Face Compositing.

Uses ONLY legally cleared components:
  - OpenCV Zoo YuNet (MIT)
  - Google MediaPipe Face Landmarker 478-pt (Apache-2.0)
  - OpenCV Delaunay piecewise-affine mesh warping + CIE-LAB color transfer (Apache-2.0)

STRICT POLICY BOUNDARY:
  - Isolated experimental research mode ONLY (`EXPERIMENTAL_RESEARCH_ONLY = True`).
  - NOT exposed on any public API route (`PUBLIC_RELEASE_ELIGIBLE = False`).
  - NOT equivalent to neural identity-conditioned face replacement (cannot synthesize
    unseen 3D profile geometry, realistic skin specular highlights, or neural relighting).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np

from .detector import MediaPipeLandmarker, YuNetDetector
from .renderer import _draw_disclosure_badge
from .video import iter_video_frames, probe_video

EXPERIMENTAL_RESEARCH_ONLY = True
PUBLIC_RELEASE_ELIGIBLE = False

# Curated 68-landmark subset indices from MediaPipe 478 mesh for stable Delaunay warping
# (face oval + eyebrows + eyes + nose + outer lips — avoids degenerate micro-triangles)
MESH_KEYPOINT_INDICES: tuple[int, ...] = (
    # Face oval (24 points)
    10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288,
    397, 365, 379, 152, 148, 176, 149, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109,
    # Eyebrows
    70, 63, 105, 66, 107, 336, 296, 334, 293, 300,
    # Eyes
    33, 160, 158, 133, 153, 144, 362, 385, 387, 263, 373, 380,
    # Nose bridge & tip
    168, 6, 197, 195, 5, 4, 1, 98, 327,
    # Outer lips
    61, 40, 37, 0, 267, 270, 291, 321, 314, 17, 84, 91,
)
OVAL_COUNT = 32


@dataclass
class GeometricReference:
    image_bgr: np.ndarray
    points: np.ndarray  # (N, 2) float32 pixel coords
    triangles: list[tuple[int, int, int]]


def _extract_mesh_points(
    bgr: np.ndarray, detector: YuNetDetector, landmarker: MediaPipeLandmarker
) -> tuple[np.ndarray | None, dict[str, float] | None]:
    faces = detector.detect(bgr)
    if not faces:
        return None, None
    face = max(faces, key=lambda f: f.bbox[2] * f.bbox[3] * f.confidence)
    img_h, img_w = bgr.shape[:2]
    x, y, w, h = face.bbox
    x1 = max(0, int(np.floor(x - w * 0.45)))
    y1 = max(0, int(np.floor(y - h * 0.45)))
    x2 = min(img_w, int(np.ceil(x + w * 1.45)))
    y2 = min(img_h, int(np.ceil(y + h * 1.45)))
    crop = bgr[y1:y2, x1:x2]
    if crop.size == 0:
        return None, None
    ch, cw = crop.shape[:2]
    import mediapipe as mp

    rgb = np.ascontiguousarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
    res = landmarker._landmarker.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
    if not res.face_landmarks:
        return None, None
    lm = res.face_landmarks[0]
    pts = np.array(
        [[x1 + lm[idx].x * cw, y1 + lm[idx].y * ch] for idx in MESH_KEYPOINT_INDICES],
        dtype=np.float32,
    )
    pose = None
    if res.facial_transformation_matrixes:
        from .detector import _pose_from_matrix

        pose = _pose_from_matrix(res.facial_transformation_matrixes[0])
    return pts, pose


def _build_delaunay_triangles(points: np.ndarray, img_w: int, img_h: int) -> list[tuple[int, int, int]]:
    subdiv = cv2.Subdiv2D((0, 0, img_w, img_h))
    clamped = np.column_stack(
        [np.clip(points[:, 0], 1, img_w - 2), np.clip(points[:, 1], 1, img_h - 2)]
    )
    for pt in clamped:
        subdiv.insert((float(pt[0]), float(pt[1])))
    raw_tris = subdiv.getTriangleList()
    triangles: list[tuple[int, int, int]] = []
    seen: set[tuple[int, int, int]] = set()
    for t in raw_tris:
        v_pts = np.array([[t[0], t[1]], [t[2], t[3]], [t[4], t[5]]], dtype=np.float32)
        idxs: list[int] = []
        valid = True
        for vp in v_pts:
            dists = np.linalg.norm(clamped - vp, axis=1)
            nearest = int(np.argmin(dists))
            if dists[nearest] > 2.5:
                valid = False
                break
            idxs.append(nearest)
        if valid and len(set(idxs)) == 3:
            key = tuple(sorted(idxs))
            if key not in seen:
                seen.add(key)
                triangles.append((idxs[0], idxs[1], idxs[2]))
    return triangles


def _warp_triangle(src: np.ndarray, dst: np.ndarray, t_src: np.ndarray, t_dst: np.ndarray) -> None:
    r1 = cv2.boundingRect(t_src.astype(np.float32))
    r2 = cv2.boundingRect(t_dst.astype(np.float32))
    if r1[2] <= 0 or r1[3] <= 0 or r2[2] <= 0 or r2[3] <= 0:
        return
    h_s, w_s = src.shape[:2]
    h_d, w_d = dst.shape[:2]
    if r1[0] < 0 or r1[1] < 0 or r1[0] + r1[2] > w_s or r1[1] + r1[3] > h_s:
        return
    if r2[0] < 0 or r2[1] < 0 or r2[0] + r2[2] > w_d or r2[1] + r2[3] > h_d:
        return

    t1_rect = np.array([[p[0] - r1[0], p[1] - r1[1]] for p in t_src], dtype=np.float32)
    t2_rect = np.array([[p[0] - r2[0], p[1] - r2[1]] for p in t_dst], dtype=np.float32)

    mask = np.zeros((r2[3], r2[2]), dtype=np.uint8)
    cv2.fillConvexPoly(mask, np.int32(np.rint(t2_rect)), 255)
    src_crop = src[r1[1] : r1[1] + r1[3], r1[0] : r1[0] + r1[2]]
    M = cv2.getAffineTransform(t1_rect, t2_rect)
    warped = cv2.warpAffine(
        src_crop,
        M,
        (r2[2], r2[3]),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT_101,
    )
    dst_roi = dst[r2[1] : r2[1] + r2[3], r2[0] : r2[0] + r2[2]]
    cv2.copyTo(warped, mask, dst_roi)


class GeometricFaceCompositor:
    """Experimental non-neural Delaunay mesh compositor (MIT YuNet + Apache-2.0 MediaPipe only)."""

    public_eligible = False
    experimental = True

    def __init__(self, detector: YuNetDetector, landmarker: MediaPipeLandmarker):
        self.detector = detector
        self.landmarker = landmarker
        self._prev_pts: np.ndarray | None = None

    def prepare_reference(self, ref_bgr: np.ndarray) -> GeometricReference:
        pts, _ = _extract_mesh_points(ref_bgr, self.detector, self.landmarker)
        if pts is None:
            raise ValueError("No face landmarks detected in reference portrait")
        h, w = ref_bgr.shape[:2]
        tris = _build_delaunay_triangles(pts, w, h)
        if len(tris) < 20:
            raise ValueError("Insufficient Delaunay triangles for geometric compositing")
        return GeometricReference(image_bgr=ref_bgr.copy(), points=pts, triangles=tris)

    def composite_frame(
        self,
        frame_bgr: np.ndarray,
        ref: GeometricReference,
        *,
        blend_strength: float = 0.85,
        max_yaw_deg: float = 35.0,
    ) -> tuple[np.ndarray, bool]:
        """Warp reference mesh onto target frame geometry; skips steep profiles (>35 deg yaw)."""
        pts, pose = _extract_mesh_points(frame_bgr, self.detector, self.landmarker)
        if pts is None or (pose and abs(pose.get("yaw", 0.0)) > max_yaw_deg):
            self._prev_pts = None
            return frame_bgr.copy(), False

        # Light temporal landmark EMA to reduce frame-to-frame mesh jitter
        if self._prev_pts is not None and self._prev_pts.shape == pts.shape:
            pts = (0.65 * pts + 0.35 * self._prev_pts).astype(np.float32)
        self._prev_pts = pts.copy()

        warped = frame_bgr.copy()
        for i0, i1, i2 in ref.triangles:
            _warp_triangle(
                ref.image_bgr,
                warped,
                ref.points[[i0, i1, i2]],
                pts[[i0, i1, i2]],
            )

        # Build feathered inner-oval mask
        h, w = frame_bgr.shape[:2]
        oval_poly = np.rint(pts[:OVAL_COUNT]).astype(np.int32)
        raw_mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillConvexPoly(raw_mask, cv2.convexHull(oval_poly), 255)
        dist = cv2.distanceTransform(raw_mask, cv2.DIST_L2, 3)
        feather = max(8.0, float(dist.max()) * 0.22)
        alpha = np.clip(dist / feather, 0.0, 1.0).astype(np.float32) * float(
            np.clip(blend_strength, 0.0, 1.0)
        )

        # Match CIE-LAB mean/std of warped face to live target face lighting
        core = (alpha > 0.5).astype(np.uint8)
        if cv2.countNonZero(core) >= 64:
            tgt_lab = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
            wrp_lab = cv2.cvtColor(warped, cv2.COLOR_BGR2LAB).astype(np.float32)
            t_m, t_s = (a.ravel() for a in cv2.meanStdDev(tgt_lab, mask=core))
            w_m, w_s = (a.ravel() for a in cv2.meanStdDev(wrp_lab, mask=core))
            gain = np.clip(np.maximum(t_s, 4.0) / np.maximum(w_s, 4.0), 0.75, 1.25)
            adj = np.clip((wrp_lab - w_m) * gain + t_m, 0, 255).astype(np.uint8)
            warped = cv2.cvtColor(adj, cv2.COLOR_LAB2BGR)

        out = cv2.blendLinear(warped, frame_bgr, alpha, 1.0 - alpha)
        return out, True

    def render_experimental_clip(
        self,
        video_path: Path,
        reference_path: Path,
        output_path: Path,
        *,
        max_seconds: float = 6.0,
    ) -> dict:
        """Render an isolated experimental geometric composite clip with AI disclosure."""
        info = probe_video(video_path)
        ref_bgr = cv2.imread(str(reference_path))
        if ref_bgr is None:
            raise ValueError("Failed to read reference image")
        ref = self.prepare_reference(ref_bgr)
        out_w = info.width - (info.width % 2)
        out_h = info.height - (info.height % 2)
        t0 = time.perf_counter()
        processed = 0
        replaced = 0
        skipped = 0

        with av.open(str(output_path), mode="w", format="mp4", options={"movflags": "+faststart"}) as oc:
            oc.metadata["comment"] = "AI-generated content (Morphix AI)"
            vs = oc.add_stream("libx264", rate=Fraction(info.fps).limit_denominator(1001))
            vs.width = out_w
            vs.height = out_h
            vs.pix_fmt = "yuv420p"
            vs.options = {"crf": "20", "preset": "veryfast"}
            vs.time_base = Fraction(1, 90000)
            for fr in iter_video_frames(video_path, start=0.0, end=min(info.duration, max_seconds)):
                bgr = fr.bgr[:out_h, :out_w]
                comp, ok = self.composite_frame(bgr, ref)
                if ok:
                    replaced += 1
                else:
                    skipped += 1
                _draw_disclosure_badge(comp)
                vf = av.VideoFrame.from_ndarray(comp, format="bgr24")
                vf.pts = int(round(fr.timestamp * 90000.0))
                vf.time_base = vs.time_base
                for pkt in vs.encode(vf):
                    oc.mux(pkt)
                processed += 1
            for pkt in vs.encode():
                oc.mux(pkt)

        elapsed = time.perf_counter() - t0
        return {
            "pipeline": "experimental_geometric_delaunay_v1",
            "experimental_research_only": True,
            "public_release_eligible": False,
            "cleared_models_only": ["yunet (MIT)", "mediapipe_face_landmarker (Apache-2.0)"],
            "frames_processed": processed,
            "replaced_frames": replaced,
            "skipped_frames": skipped,
            "elapsed_s": round(elapsed, 2),
            "fps": round(processed / max(elapsed, 1e-6), 2),
            "limitations": [
                "Piecewise-affine 2D mesh warping cannot synthesize 3D profile geometry beyond ~35 deg yaw.",
                "Does not generate neural lighting specularities, teeth, or inner-mouth articulation.",
                "Not equivalent to neural identity-conditioned face replacement; research mode only.",
            ],
        }
