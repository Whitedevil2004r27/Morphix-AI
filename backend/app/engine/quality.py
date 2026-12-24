"""Bounded, non-generative restoration and foreground safeguards on 256px crops."""

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Quality:
    fast: bool
    restoration: float
    enhanced: bool

    @classmethod
    def from_settings(cls, s):
        preset = s.get("quality_preset", "balanced")
        restore = preset == "high" and s.get("face_restoration", True)
        return cls(
            preset == "fast",
            s.get("restoration_strength", 0.45) if restore else 0,
            s.get("occlusion_protection", "enhanced") == "enhanced",
        )


def crossing_objects(gray):
    """Keep connected dark rims or strands even if GHOST darkened the same pixels."""
    dark = (gray < 34).astype(np.uint8)
    # Limit support to the upper inner face to avoid connecting to background hair.
    dark[:32] = dark[175:] = 0
    dark[:, :45] = dark[:, 211:] = 0
    n, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
    keep = np.zeros(n, np.uint8)
    for k in range(1, n):
        x, y, w, h, area = stats[k]
        if area < 150 or y > 116 or y + h < 122:
            continue
        if (w >= 105 and h >= 26 and x < 105 and x + w > 150) or (
            h >= 78 and y < 68 and np.count_nonzero(labels[60:70, 72:184] == k) >= 12
        ):
            keep[k] = 1
    return cv2.dilate(keep[labels], np.ones((5, 5), np.uint8)).astype(np.float32)


def foreground(target, previous, mask, gray=None):
    """Find flat intrusions and coherent moving regions. No skin-tone thresholds."""
    if gray is None:
        gray = cv2.cvtColor(target, cv2.COLOR_BGR2GRAY)
    spread = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((7, 7), np.uint8))
    # Wide uniform surfaces extending into the face (including similar-colored hands).
    flat = cv2.morphologyEx(
        (spread <= 5).astype(np.uint8), cv2.MORPH_OPEN, np.ones((7, 7), np.uint8)
    )
    if previous is not None:
        b, g, r = cv2.split(cv2.absdiff(target, previous))
        delta = cv2.max(cv2.max(b, g), r)
        moving = cv2.blur((delta > 25).astype(np.float32), (13, 13)) > 0.78
        flat |= moving.astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(flat)
    keep = np.zeros(count, np.uint8)
    inside = np.bincount(labels[mask > 0.65], minlength=count)
    outside = np.bincount(labels[mask < 0.12], minlength=count)
    for k in range(1, count):
        area = stats[k, 4]
        if 550 < area < 30000 and inside[k] > 280 and (outside[k] > 50 or inside[k] > 1400):
            keep[k] = 1
    risk = cv2.dilate(keep[labels], np.ones((15, 15), np.uint8)).astype(np.float32)
    risk = np.maximum(risk, crossing_objects(gray))
    return np.clip(np.maximum(risk, cv2.GaussianBlur(risk, (13, 13), 3)), 0, 1)


def recover(patch, strength, support, features):
    """Recover existing mid-band luminance only. Limit overshoot to four code values."""
    y = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    soft = cv2.GaussianBlur(y, (7, 7), 1.4)
    band = y.astype(np.float32) - soft
    gain = (
        np.clip((30 - np.abs(band)) / 20, 0, 1) * strength * support * (0.55 + 0.45 * features)
    )
    delta = np.clip(np.rint(band * gain), -4, 4).astype(np.int16)
    return cv2.add(patch, cv2.merge([delta] * 3), dtype=cv2.CV_8U)


def validated(patch, candidate, score):
    if (
        candidate.shape != patch.shape
        or candidate.dtype != np.uint8
        or cv2.absdiff(patch, candidate).max() > 4
        or score is None
    ):
        return patch
    if np.array_equal(patch, candidate):
        return candidate
    try:
        before, after = score(patch), score(candidate)
    except Exception:
        # Optional inference failure leaves the unenhanced render usable.
        return patch
    if not np.isfinite([before, after]).all() or after < before - 0.01:
        return patch
    return candidate
