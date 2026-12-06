"""Image-only features for the bonus model.

Every feature is computed from the three 8-bit bands of the Sentinel-2
true-colour clip and nothing else, so the model sees the satellite image
alone. Colour ratios describe the pixel; box-filter means, standard
deviations and edge strength at 30 m to 610 m describe its neighbourhood
(roof texture, block pattern, park canopy, open ground).
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi

WINDOWS = (3, 7, 15, 31)   # pixels; 30 m, 70 m, 150 m, 310 m
CONTEXT = (61,)            # 610 m, block and district scale
EPS = 1e-3


def _mean(a: np.ndarray, w: int) -> np.ndarray:
    return ndi.uniform_filter(a, size=w, mode="reflect")


def _std(a: np.ndarray, w: int, mean: np.ndarray | None = None) -> np.ndarray:
    m = _mean(a, w) if mean is None else mean
    return np.sqrt(np.maximum(_mean(a * a, w) - m * m, 0.0))


def image_features(rgb: np.ndarray) -> tuple[np.ndarray, list[str]]:
    """rgb: uint8 array (3, H, W). Returns float32 (F, H, W) and feature names."""
    x = rgb.astype(np.float32) / 255.0
    r, g, b = x
    light = (r + g + b) / 3.0
    g_r = (g - r) / (g + r + EPS)
    g_b = (g - b) / (g + b + EPS)
    r_b = (r - b) / (r + b + EPS)
    hi, lo = x.max(axis=0), x.min(axis=0)
    sat = (hi - lo) / (hi + EPS)
    grad = np.hypot(ndi.sobel(light, axis=1), ndi.sobel(light, axis=0))
    local_range = ndi.maximum_filter(light, 5) - ndi.minimum_filter(light, 5)

    feats = [r, g, b, light, g_r, g_b, r_b, sat, grad, local_range]
    names = ["r", "g", "b", "light", "g_r", "g_b", "r_b", "sat", "grad", "range5"]
    for w in WINDOWS:
        m = _mean(light, w)
        feats += [_mean(r, w), _mean(g, w), _mean(b, w), _std(light, w, m),
                  _mean(g_r, w), _mean(grad, w), light - m]
        names += [f"r_m{w}", f"g_m{w}", f"b_m{w}", f"light_sd{w}",
                  f"g_r_m{w}", f"grad_m{w}", f"light_dev{w}"]
    for w in CONTEXT:
        m = _mean(light, w)
        feats += [m, _mean(g_r, w), _std(light, w, m), _mean(grad, w)]
        names += [f"light_m{w}", f"g_r_m{w}", f"light_sd{w}", f"grad_m{w}"]
    return np.stack(feats).astype(np.float32), names


def context_features(proba: np.ndarray, classes: list[str]) -> tuple[np.ndarray, list[str]]:
    """Neighbourhood shares of the stage-1 classes (still image-only inputs).

    proba: float (C, H, W) stage-1 class probabilities predicted from the image.
    """
    feats, names = [], []
    for i, cls in enumerate(classes):
        for w in (5, 11, 21, 41):
            feats.append(_mean(proba[i].astype(np.float32), w))
            names.append(f"p_{cls}_m{w}")
    return np.stack(feats).astype(np.float32), names


def match_histogram(src: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """Map each band of src (3, H, W) onto the value distribution of ref."""
    out = np.empty(src.shape, np.float32)
    for i in range(src.shape[0]):
        s_vals, s_idx, s_cnt = np.unique(src[i].ravel(), return_inverse=True, return_counts=True)
        r_vals, r_cnt = np.unique(ref[i].ravel(), return_counts=True)
        s_q = np.cumsum(s_cnt) / src[i].size
        r_q = np.cumsum(r_cnt) / ref[i].size
        out[i] = np.interp(s_q, r_q, r_vals)[s_idx].reshape(src[i].shape)
    return out


def change_features(rgb_now: np.ndarray, rgb_before: np.ndarray) -> dict[str, np.ndarray]:
    """Change between two dates of the same place, from the images only.

    The earlier image is first matched to the colour distribution of the later
    one, so that sun angle and sensor differences do not count as change.
    Returns the colour distance (8-bit units, 30 m smoothing) and the earlier
    image's greenness and lightness (30 m means).
    """
    now = rgb_now.astype(np.float32)
    before = match_histogram(rgb_before.astype(np.float32), now)
    diff = ndi.uniform_filter(now, (1, 3, 3)) - ndi.uniform_filter(before, (1, 3, 3))
    r, g = before[0], before[1]
    return {
        "change": np.sqrt((diff ** 2).sum(axis=0)),
        "before_g_r": _mean((g - r) / (g + r + EPS), 3),
        "before_light": _mean(before.mean(axis=0) / 255.0, 3),
    }
