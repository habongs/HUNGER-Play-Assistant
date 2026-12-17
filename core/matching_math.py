"""Pure-NumPy lighting-, gamma-, and HDR-resilient icon feature extraction.

Combines three complementary signals on the unmasked interior art pixels into a
SINGLE unit-norm vector (`6 * M` floats) for single-BLAS-call similarity (`mat @ q`):
  1. Zero-mean BGR appearance (`w = 0.62`)
  2. Percentile-clamped Luma Gradient Magnitude silhouette (`w = 0.23`)
     -> invariant to uniform brightness, HDR specular bloom, and dark dungeon background
  3. Exposure-normalized Opponent Chromaticity `R-G`, `0.5*(R+G)-B` (`w = 0.15`)
     -> invariant to multiplicative exposure/gamma scaling while separating similarly
        shaped items of different materials (e.g. copper vs iron vs gold bars)

Zero OpenCV dependency: testable and usable in any NumPy environment.
"""

from __future__ import annotations

import math
import numpy as np

W_BGR = 0.62
W_EDGE = 0.23
W_OPP = 0.15

_SQ_BGR = math.sqrt(W_BGR)
_SQ_EDGE = math.sqrt(W_EDGE)
_SQ_OPP = math.sqrt(W_OPP)


def _unit_zero_mean(vec: np.ndarray) -> np.ndarray:
    zm = vec - np.mean(vec, axis=0, keepdims=True)
    flat = zm.ravel()
    norm = float(np.linalg.norm(flat))
    if norm <= 1e-6:
        return np.zeros_like(flat, dtype=np.float32)
    return (flat / norm).astype(np.float32)


def extract_fused_template_features(
    tmpl_bgr: np.ndarray,
    mask_bool: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(raw_masked_bgr_float32, fused_unit_vector_float32)``.

    ``raw_masked_bgr_float32`` has shape ``(M, 3)`` for tint-adjusted L1 residual verification.
    ``fused_unit_vector_float32`` has shape ``(6 * M,)`` with unit L2 norm (1.0), so the dot
    product of two identical templates is always 1.0000 while lighting/gamma/HDR variations
    retain high similarity and shape/material mismatches are sharply penalized.
    """
    f_bgr = tmpl_bgr.astype(np.float32)
    raw = f_bgr[mask_bool]  # (M, 3)

    # 1. Classic zero-mean BGR unit vector (3*M,)
    bgr_unit = _unit_zero_mean(raw)

    # 2. Percentile-clamped perceptual luma + 2D central-difference gradient magnitude (M,)
    b = f_bgr[:, :, 0]
    g = f_bgr[:, :, 1]
    r = f_bgr[:, :, 2]
    luma = 0.114 * b + 0.587 * g + 0.299 * r
    masked_luma = luma[mask_bool]
    if masked_luma.size >= 8:
        p_lo, p_hi = np.percentile(masked_luma, (5.0, 95.0))
        if p_hi - p_lo > 4.0:
            luma_clamped = np.clip(luma, p_lo, p_hi)
            luma_norm = (luma_clamped - p_lo) * (255.0 / (p_hi - p_lo))
        else:
            luma_norm = luma
    else:
        luma_norm = luma

    pad = np.pad(luma_norm, 1, mode="edge")
    gx = 0.5 * (pad[1:-1, 2:] - pad[1:-1, :-2])
    gy = 0.5 * (pad[2:, 1:-1] - pad[:-2, 1:-1])
    grad_mag = np.hypot(gx, gy)
    edge_unit = _unit_zero_mean(grad_mag[mask_bool][:, None])

    # 3. Exposure-normalized opponent chroma (2*M,)
    denom = raw[:, 0] * 0.114 + raw[:, 1] * 0.587 + raw[:, 2] * 0.299 + 28.0
    opp_rg = (raw[:, 2] - raw[:, 1]) / denom
    opp_yb = (0.5 * (raw[:, 2] + raw[:, 1]) - raw[:, 0]) / denom
    opp = np.stack((opp_rg, opp_yb), axis=1)
    opp_unit = _unit_zero_mean(opp)

    fused = np.concatenate(
        (
            _SQ_BGR * bgr_unit,
            _SQ_EDGE * edge_unit,
            _SQ_OPP * opp_unit,
        )
    ).astype(np.float32)
    f_norm = float(np.linalg.norm(fused))
    if f_norm > 1e-6:
        fused /= f_norm
    return raw, fused


def fused_descriptor_dim(mask_pixel_count: int) -> int:
    return int(mask_pixel_count) * 6
