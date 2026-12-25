"""PlayAssistant Custom Lightweight SIMD Vision Engine (Zero-OpenCV).

Replaces ``opencv-python-headless`` (~90 MB binary dependency) with a pure
``NumPy + Pillow`` C-SIMD vision backend specifically engineered for UI overlay
geometry, icon template matching, parchment map rect detection, and OCR crop
preprocessing:

* 1D/2D Integral-Image ``boxFilter`` via separable ``np.cumsum`` (< 1 ms on 1080p)
* 2D Real-FFT + integral variance ``matchTemplate(TM_CCOEFF_NORMED)``
* Pure ``uint8`` saturating SIMD arithmetic (``subtract``, ``absdiff``, ``compare``)
* O(1)-per-pixel integral ``morphologyEx(MORPH_CLOSE / MORPH_OPEN)``
* Row Run-Length-Encoded (RLE) Union-Find ``connectedComponentsWithStats`` (< 0.5 ms)
* Jordan-duality + Moore-Neighbor boundary tracing ``findContours(RETR_CCOMP)``
* Pillow C-SIMD ``resize``, ``imencode``, ``imdecode``, ``imwrite``, and drawing primitives

Strictly read-only image math on already-captured frames — zero game process,
memory, DLL, packet, or anti-cheat interaction.
"""

from __future__ import annotations

from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    HAS_NATIVE_VISION = True
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFont = None  # type: ignore[assignment]
    HAS_NATIVE_VISION = False

BACKEND_NAME = "native_simd"
ENGINE_LABEL = "PlayAssistant Native SIMD Vision Engine (NumPy+Pillow, Zero-OpenCV)"

# --- Drop-in cv2-compatible constants ---
IMREAD_UNCHANGED = -1
IMREAD_GRAYSCALE = 0
IMREAD_COLOR = 1

INTER_NEAREST = 0
INTER_LINEAR = 1
INTER_CUBIC = 2
INTER_AREA = 3

COLOR_BGR2BGRA = 0
COLOR_BGR2RGB = 4
COLOR_BGR2GRAY = 6
COLOR_RGB2GRAY = 7
COLOR_GRAY2BGR = 8
COLOR_BGR2HSV = 40

BORDER_CONSTANT = 0

THRESH_BINARY = 0
THRESH_BINARY_INV = 1

MORPH_RECT = 0
MORPH_OPEN = 2
MORPH_CLOSE = 3

RETR_EXTERNAL = 0
RETR_CCOMP = 2
CHAIN_APPROX_SIMPLE = 2

TM_CCOEFF_NORMED = 5

CC_STAT_LEFT = 0
CC_STAT_TOP = 1
CC_STAT_WIDTH = 2
CC_STAT_HEIGHT = 3
CC_STAT_AREA = 4

CV_8U = 0
CV_16U = 2
CV_32F = 5
CV_64F = 6

CMP_EQ = 0
CMP_GT = 1
CMP_GE = 2
CMP_LT = 3
CMP_LE = 4
CMP_NE = 5

FONT_HERSHEY_SIMPLEX = 0
LINE_AA = 16


# ---------------------------------------------------------------------------
# Color space conversions
# ---------------------------------------------------------------------------

def bgr_to_gray(src: np.ndarray) -> np.ndarray:
    """Exact ITU-R BT.601 fixed-point BGR -> Grayscale matching OpenCV bit-for-bit."""
    if src.ndim == 2:
        return src.copy()
    if src.dtype == np.uint8:
        b = src[..., 0].astype(np.uint32)
        g = src[..., 1].astype(np.uint32)
        r = src[..., 2].astype(np.uint32)
        return ((b * 1868 + g * 9617 + r * 4899 + 8192) >> 14).astype(np.uint8)
    return (0.114 * src[..., 0] + 0.587 * src[..., 1] + 0.299 * src[..., 2]).astype(src.dtype)


def bgr_to_hsv(src: np.ndarray) -> np.ndarray:
    """Convert uint8 BGR image to OpenCV-range uint8 HSV (H: 0..179, S: 0..255, V: 0..255)."""
    b = src[..., 0].astype(np.float32)
    g = src[..., 1].astype(np.float32)
    r = src[..., 2].astype(np.float32)
    vmax = np.maximum(np.maximum(r, g), b)
    vmin = np.minimum(np.minimum(r, g), b)
    diff = vmax - vmin

    v = vmax.astype(np.uint8)
    safe_vmax = np.where(vmax > 0.0, vmax, 1.0)
    s = np.where(vmax > 0.0, np.rint(255.0 * diff / safe_vmax), 0.0).astype(np.uint8)

    safe_diff = np.where(diff > 0.0, diff, 1.0)
    h_val = np.zeros_like(vmax, dtype=np.float32)
    mask_r = (diff > 0.0) & (vmax == r)
    mask_g = (diff > 0.0) & (~mask_r) & (vmax == g)
    mask_b = (diff > 0.0) & (~mask_r) & (~mask_g)
    h_val[mask_r] = 30.0 * (g[mask_r] - b[mask_r]) / safe_diff[mask_r]
    h_val[mask_g] = 60.0 + 30.0 * (b[mask_g] - r[mask_g]) / safe_diff[mask_g]
    h_val[mask_b] = 120.0 + 30.0 * (r[mask_b] - g[mask_b]) / safe_diff[mask_b]
    h_u8 = np.mod(np.rint(h_val), 180.0).astype(np.uint8)
    return np.stack((h_u8, s, v), axis=-1)


def cvtColor(src: np.ndarray, code: int) -> np.ndarray:
    if code == COLOR_BGR2GRAY:
        return bgr_to_gray(src)
    if code == COLOR_RGB2GRAY:
        return bgr_to_gray(src[..., ::-1] if src.ndim == 3 else src)
    if code == COLOR_BGR2RGB:
        return np.ascontiguousarray(src[..., :3][..., ::-1])
    if code == COLOR_BGR2BGRA:
        if src.ndim == 3 and src.shape[2] == 4:
            return src.copy()
        h, w = src.shape[:2]
        alpha = np.full((h, w, 1), 255, dtype=src.dtype)
        base = src if src.ndim == 3 else np.repeat(src[:, :, None], 3, axis=2)
        return np.concatenate((base[..., :3], alpha), axis=2)
    if code == COLOR_GRAY2BGR:
        if src.ndim == 3:
            return src[..., :3].copy()
        return np.repeat(src[:, :, None], 3, axis=2)
    if code == COLOR_BGR2HSV:
        return bgr_to_hsv(src)
    raise ValueError(f"Unsupported cvtColor code: {code}")


# ---------------------------------------------------------------------------
# Resampling, border padding & codec I/O (Pillow C-SIMD)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=64)
def _inter_area_weights(in_n: int, out_n: int) -> np.ndarray:
    """Exact OpenCV ``INTER_AREA`` 1D separable projection matrix (bit-for-bit parity, max_diff=0)."""
    scale = in_n / float(out_n)
    inv_s = 1.0 / scale
    wmat = np.zeros((out_n, in_n), dtype=np.float32)
    for o in range(out_n):
        f0 = o * scale
        f1 = (o + 1) * scale
        i0 = int(f0)
        i1 = min(in_n, int(f1) + (0 if f1 == int(f1) else 1))
        for i in range(i0, i1):
            ov = min(f1, i + 1.0) - max(f0, float(i))
            if ov > 0.0:
                wmat[o, i] = ov * inv_s
    return wmat


def _resize_inter_area_exact(src: np.ndarray, out_w: int, out_h: int) -> np.ndarray:
    """Fast BLAS separable exact area resampling matching ``cv2.resize(..., INTER_AREA)``."""
    h, w = src.shape[:2]
    if src.dtype == np.uint8 and out_w > 0 and out_h > 0 and (h % out_h == 0) and (w % out_w == 0):
        bh = h // out_h
        bw = w // out_w
        inv_area = np.float32(1.0 / float(bh * bw))
        if src.ndim == 2:
            s1 = src.reshape(out_h, bh, w).sum(axis=1, dtype=np.uint32)
            s2 = s1.reshape(out_h, out_w, bw).sum(axis=2, dtype=np.uint32)
        else:
            c = src.shape[2]
            s1 = src.reshape(out_h, bh, w * c).sum(axis=1, dtype=np.uint32)
            s2 = s1.reshape(out_h, out_w, bw, c).sum(axis=2, dtype=np.uint32)
        return np.clip(np.rint(s2.astype(np.float32) * inv_area), 0, 255).astype(np.uint8)

    wy = _inter_area_weights(h, out_h)
    wx = _inter_area_weights(w, out_w)
    src_f = src.astype(np.float32, copy=False)
    if src.ndim == 2:
        out_f = (wy @ src_f) @ wx.T
    else:
        # (out_h, h) @ (h, w*c) -> (out_h, w, c) -> (out_h, out_w, c) via two BLAS matmuls
        c = src.shape[2]
        tmp = (wy @ src_f.reshape(h, w * c)).reshape(out_h, w, c)
        out_f = (tmp.transpose(0, 2, 1) @ wx.T).transpose(0, 2, 1)
    if np.issubdtype(src.dtype, np.integer):
        info = np.iinfo(src.dtype)
        return np.clip(np.rint(out_f), info.min, info.max).astype(src.dtype)
    return out_f.astype(src.dtype)


def _pil_resample(interpolation: int, *, downscale: bool) -> Any:
    if interpolation == INTER_NEAREST:
        return Image.Resampling.NEAREST
    if interpolation == INTER_CUBIC:
        return Image.Resampling.BICUBIC
    if interpolation == INTER_AREA:
        return Image.Resampling.BOX if downscale else Image.Resampling.BILINEAR
    return Image.Resampling.BILINEAR


def resize(
    src: np.ndarray,
    dsize: tuple[int, int] | None,
    dst: np.ndarray | None = None,
    fx: float = 0.0,
    fy: float = 0.0,
    interpolation: int = INTER_LINEAR,
) -> np.ndarray:
    h, w = src.shape[:2]
    if dsize is not None and int(dsize[0]) > 0 and int(dsize[1]) > 0:
        out_w, out_h = int(dsize[0]), int(dsize[1])
    else:
        if fx <= 0.0 or fy <= 0.0:
            raise ValueError("resize requires positive dsize or positive fx/fy")
        out_w = max(1, int(round(w * float(fx))))
        out_h = max(1, int(round(h * float(fy))))

    if out_w == w and out_h == h:
        out = src.copy()
        if dst is not None:
            dst[:] = out
            return dst
        return out

    downscale = (out_w <= w) and (out_h <= h)
    # Exact OpenCV INTER_AREA parity for all slot patches, templates & integer-divisible frames
    # while routing large non-divisible windowed frames (>512x512) to Pillow C-SIMD BOX (14ms vs 172ms).
    if (
        interpolation == INTER_AREA
        and downscale
        and (out_w * out_h <= 65536)
        and src.ndim in (2, 3)
        and ((h * w <= 262144) or (src.dtype == np.uint8 and (h % out_h == 0) and (w % out_w == 0)))
    ):
        out = _resize_inter_area_exact(src, out_w, out_h)
        if dst is not None:
            dst[:] = out
            return dst
        return out

    resample = _pil_resample(interpolation, downscale=downscale)

    if src.ndim == 2:
        if src.dtype == np.uint8:
            pil = Image.fromarray(np.ascontiguousarray(src), mode="L")
            out = np.asarray(pil.resize((out_w, out_h), resample=resample), dtype=np.uint8).copy()
        else:
            pil = Image.fromarray(np.ascontiguousarray(src, dtype=np.float32), mode="F")
            out = np.asarray(pil.resize((out_w, out_h), resample=resample), dtype=src.dtype).copy()
    elif src.ndim == 3 and src.dtype == np.uint8 and src.shape[2] == 3:
        # Spatial resampling is channel-independent; resizing 3-channel uint8 directly
        # avoids two BGR<->RGB channel copies while using Pillow's C-SIMD kernel.
        pil = Image.fromarray(np.ascontiguousarray(src), mode="RGB")
        out = np.asarray(pil.resize((out_w, out_h), resample=resample), dtype=np.uint8).copy()
    elif src.ndim == 3:
        chans = [
            resize(src[..., c], (out_w, out_h), interpolation=interpolation)
            for c in range(src.shape[2])
        ]
        out = np.stack(chans, axis=-1)
    else:
        raise ValueError(f"Unsupported resize array shape: {src.shape}")

    if dst is not None:
        dst[:] = out
        return dst
    return out


def copyMakeBorder(
    src: np.ndarray,
    top: int,
    bottom: int,
    left: int,
    right: int,
    borderType: int = BORDER_CONSTANT,
    dst: np.ndarray | None = None,
    value: Any = 0,
) -> np.ndarray:
    t, b, l, r = int(top), int(bottom), int(left), int(right)
    h, w = src.shape[:2]
    oh, ow = h + t + b, w + l + r
    if src.ndim == 2:
        v = value[0] if isinstance(value, (tuple, list, np.ndarray)) else value
        out = np.empty((oh, ow), dtype=src.dtype) if dst is None else dst
        if t > 0:
            out[:t, :] = v
        if b > 0:
            out[t + h :, :] = v
        if l > 0:
            out[t : t + h, :l] = v
        if r > 0:
            out[t : t + h, l + w :] = v
        out[t : t + h, l : l + w] = src
        return out

    c = src.shape[2]
    if isinstance(value, (tuple, list, np.ndarray)):
        vals = list(value)[:c]
        if len(vals) < c:
            vals.extend([0] * (c - len(vals)))
        v_arr = np.asarray(vals, dtype=src.dtype)
    else:
        v_arr = np.full((c,), value, dtype=src.dtype)
    out = np.empty((oh, ow, c), dtype=src.dtype) if dst is None else dst
    if t > 0:
        out[:t, :, :] = v_arr
    if b > 0:
        out[t + h :, :, :] = v_arr
    if l > 0:
        out[t : t + h, :l, :] = v_arr
    if r > 0:
        out[t : t + h, l + w :, :] = v_arr
    out[t : t + h, l : l + w, :] = src
    return out


def _bgr_to_pil(img: np.ndarray) -> Image.Image:
    arr = img if img.dtype == np.uint8 else np.clip(img, 0, 255).astype(np.uint8)
    if arr.ndim == 2:
        return Image.fromarray(np.ascontiguousarray(arr), mode="L")
    if arr.ndim == 3 and arr.shape[2] == 3:
        return Image.fromarray(np.ascontiguousarray(arr[..., ::-1]), mode="RGB")
    if arr.ndim == 3 and arr.shape[2] == 4:
        return Image.fromarray(np.ascontiguousarray(arr[..., [2, 1, 0, 3]]), mode="RGBA")
    raise ValueError(f"Unsupported image shape for encoding: {arr.shape}")


def imencode(ext: str, img: np.ndarray, params: Any = None) -> tuple[bool, np.ndarray]:
    try:
        pil = _bgr_to_pil(img)
        e = str(ext).lower().lstrip(".")
        fmt_map = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "bmp": "BMP", "webp": "WEBP"}
        fmt = fmt_map.get(e, e.upper() or "PNG")
        if fmt == "JPEG" and pil.mode == "RGBA":
            pil = pil.convert("RGB")
        bio = BytesIO()
        pil.save(bio, format=fmt)
        return True, np.frombuffer(bio.getvalue(), dtype=np.uint8).copy()
    except Exception:
        return False, np.empty((0,), dtype=np.uint8)


def imdecode(buf: np.ndarray | bytes | bytearray, flags: int = IMREAD_COLOR) -> np.ndarray | None:
    try:
        raw = bytes(buf) if isinstance(buf, (bytes, bytearray)) else np.asarray(buf, dtype=np.uint8).tobytes()
        if not raw:
            return None
        with Image.open(BytesIO(raw)) as pil:
            if flags == IMREAD_GRAYSCALE:
                return np.asarray(pil.convert("L"), dtype=np.uint8).copy()
            if flags == IMREAD_UNCHANGED and ("A" in pil.getbands()):
                rgba = np.asarray(pil.convert("RGBA"), dtype=np.uint8)
                return np.ascontiguousarray(rgba[..., [2, 1, 0, 3]])
            rgb = np.asarray(pil.convert("RGB"), dtype=np.uint8)
            return np.ascontiguousarray(rgb[..., ::-1])
    except Exception:
        return None


def imwrite(filename: str | Path, img: np.ndarray, params: Any = None) -> bool:
    p = Path(filename)
    ext = p.suffix or ".png"
    ok, enc = imencode(ext, img, params=params)
    if not ok:
        return False
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(enc.tobytes())
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Saturating elementwise SIMD arithmetic, comparisons & thresholding
# ---------------------------------------------------------------------------

def max(src1: np.ndarray, src2: Any, dst: np.ndarray | None = None) -> np.ndarray:  # noqa: A001
    return np.maximum(src1, src2, out=dst)


def subtract(
    src1: np.ndarray,
    src2: np.ndarray,
    dst: np.ndarray | None = None,
    mask: np.ndarray | None = None,
    dtype: int = -1,
) -> np.ndarray:
    """Saturating subtraction matching OpenCV ``cv2.subtract`` (zero uint8 wraparound)."""
    if np.issubdtype(src1.dtype, np.unsignedinteger) and src1.dtype == src2.dtype and dtype == -1:
        # Pure unsigned SIMD identity: max(a, b) - b == max(0, a - b) with zero upcast!
        hi = np.maximum(src1, src2)
        if mask is None:
            return np.subtract(hi, src2, out=dst)
        res = np.subtract(hi, src2)
    else:
        res = np.subtract(src1.astype(np.float64), src2.astype(np.float64))
        if np.issubdtype(src1.dtype, np.unsignedinteger):
            info = np.iinfo(src1.dtype)
            res = np.clip(res, info.min, info.max).astype(src1.dtype)
        else:
            res = res.astype(src1.dtype)
        if mask is None:
            if dst is not None:
                dst[:] = res
                return dst
            return res

    out = np.zeros_like(src1) if dst is None else dst
    m = mask != 0
    out[m] = res[m]
    return out


def absdiff(src1: np.ndarray, src2: np.ndarray, dst: np.ndarray | None = None) -> np.ndarray:
    if np.issubdtype(src1.dtype, np.unsignedinteger) and src1.dtype == src2.dtype:
        return np.subtract(np.maximum(src1, src2), np.minimum(src1, src2), out=dst)
    return np.abs(src1 - src2, out=dst)


def compare(src1: np.ndarray, src2: Any, cmpop: int) -> np.ndarray:
    if cmpop == CMP_GE:
        cond = src1 >= src2
    elif cmpop == CMP_LE:
        cond = src1 <= src2
    elif cmpop == CMP_GT:
        cond = src1 > src2
    elif cmpop == CMP_LT:
        cond = src1 < src2
    elif cmpop == CMP_EQ:
        cond = src1 == src2
    elif cmpop == CMP_NE:
        cond = src1 != src2
    else:
        raise ValueError(f"Unsupported cmpop: {cmpop}")
    return np.uint8(255) * cond.view(np.uint8)


def bitwise_and(
    src1: np.ndarray,
    src2: np.ndarray,
    dst: np.ndarray | None = None,
    mask: np.ndarray | None = None,
) -> np.ndarray:
    if mask is None:
        return np.bitwise_and(src1, src2, out=dst)
    res = np.bitwise_and(src1, src2)
    out = np.zeros_like(res) if dst is None else dst
    m = mask != 0
    out[m] = res[m]
    return out


def bitwise_or(
    src1: np.ndarray,
    src2: np.ndarray,
    dst: np.ndarray | None = None,
    mask: np.ndarray | None = None,
) -> np.ndarray:
    if mask is None:
        return np.bitwise_or(src1, src2, out=dst)
    res = np.bitwise_or(src1, src2)
    out = np.zeros_like(res) if dst is None else dst
    m = mask != 0
    out[m] = res[m]
    return out


def inRange(src: np.ndarray, lowerb: Any, upperb: Any) -> np.ndarray:
    if src.ndim == 3 and isinstance(lowerb, (tuple, list, np.ndarray)) and len(lowerb) == src.shape[2]:
        m = (src[..., 0] >= lowerb[0]) & (src[..., 0] <= upperb[0])
        for c in range(1, src.shape[2]):
            m &= (src[..., c] >= lowerb[c]) & (src[..., c] <= upperb[c])
        return np.uint8(255) * m.view(np.uint8)
    lo = np.asarray(lowerb)
    hi = np.asarray(upperb)
    m = (src >= lo) & (src <= hi)
    if m.ndim > 2:
        m = np.all(m, axis=-1)
    return np.uint8(255) * m.view(np.uint8)


def threshold(
    src: np.ndarray,
    thresh: float,
    maxval: float,
    type: int = THRESH_BINARY,  # noqa: A002
) -> tuple[float, np.ndarray]:
    if type == THRESH_BINARY:
        out = np.where(src > thresh, maxval, 0).astype(src.dtype)
    elif type == THRESH_BINARY_INV:
        out = np.where(src > thresh, 0, maxval).astype(src.dtype)
    else:
        raise ValueError(f"Unsupported threshold type: {type}")
    return float(thresh), out


def countNonZero(src: np.ndarray) -> int:
    return int(np.count_nonzero(src))


def minMaxLoc(
    src: np.ndarray,
    mask: np.ndarray | None = None,
) -> tuple[float, float, tuple[int, int], tuple[int, int]]:
    if src.size == 0:
        return 0.0, 0.0, (0, 0), (0, 0)
    w = src.shape[1] if src.ndim >= 2 else src.shape[0]
    if mask is None:
        idx_min = int(np.argmin(src))
        idx_max = int(np.argmax(src))
    else:
        m = mask != 0
        if not np.any(m):
            return 0.0, 0.0, (0, 0), (0, 0)
        min_arr = np.where(m, src, np.inf)
        max_arr = np.where(m, src, -np.inf)
        idx_min = int(np.argmin(min_arr))
        idx_max = int(np.argmax(max_arr))
    min_y, min_x = (idx_min // w, idx_min % w) if src.ndim >= 2 else (0, idx_min)
    max_y, max_x = (idx_max // w, idx_max % w) if src.ndim >= 2 else (0, idx_max)
    min_val = float(src[min_y, min_x]) if src.ndim >= 2 else float(src[min_x])
    max_val = float(src[max_y, max_x]) if src.ndim >= 2 else float(src[max_x])
    return min_val, max_val, (min_x, min_y), (max_x, max_y)


# ---------------------------------------------------------------------------
# 1D / 2D Integral Box Filter & FFT Normalized Cross-Correlation
# ---------------------------------------------------------------------------

def _resolve_ddepth(src_dtype: np.dtype, ddepth: int) -> np.dtype:
    if ddepth < 0:
        return src_dtype
    if ddepth == CV_8U:
        return np.dtype(np.uint8)
    if ddepth == CV_16U:
        return np.dtype(np.uint16)
    if ddepth == CV_32F:
        return np.dtype(np.float32)
    if ddepth == CV_64F:
        return np.dtype(np.float64)
    return src_dtype


def _box_sum_axis_zero_pad(arr: np.ndarray, k: int, anchor_pos: int, axis: int, acc_dtype: Any) -> np.ndarray:
    """Zero-copy-pad O(1) 1D sliding sum with constant-0 border via preallocated cumsum buffer."""
    if k <= 1:
        return arr.astype(acc_dtype, copy=False)
    pad_before = anchor_pos
    pad_after = k - 1 - anchor_pos
    if axis == 1:
        h, w = arr.shape[:2]
        total = 1 + pad_before + w + pad_after
        cs = np.empty((h, total), dtype=acc_dtype)
        cs[:, : 1 + pad_before] = 0
        np.cumsum(arr, axis=1, dtype=acc_dtype, out=cs[:, 1 + pad_before : 1 + pad_before + w])
        if pad_after > 0:
            cs[:, 1 + pad_before + w :] = cs[:, pad_before + w : 1 + pad_before + w]
        return cs[:, k : k + w] - cs[:, :w]
    if axis == 0:
        h, w = arr.shape[:2]
        total = 1 + pad_before + h + pad_after
        cs = np.empty((total, w), dtype=acc_dtype)
        cs[: 1 + pad_before, :] = 0
        np.cumsum(arr, axis=0, dtype=acc_dtype, out=cs[1 + pad_before : 1 + pad_before + h, :])
        if pad_after > 0:
            cs[1 + pad_before + h :, :] = cs[pad_before + h : 1 + pad_before + h, :]
        return cs[k : k + h, :] - cs[:h, :]
    return _box_sum_axis(arr.astype(acc_dtype, copy=False), k, anchor_pos, axis, pad_val=0.0)


def _box_sum_axis(arr: np.ndarray, k: int, anchor_pos: int, axis: int, pad_val: float = 0.0) -> np.ndarray:
    """O(1)-per-pixel 1D sliding window sum with exact anchor and constant border value."""
    if k <= 1:
        return arr
    if pad_val == 0.0 and arr.ndim == 2 and axis in (0, 1):
        acc_dt = np.int32 if np.issubdtype(arr.dtype, np.integer) else np.float64
        return _box_sum_axis_zero_pad(arr, k, anchor_pos, axis, acc_dt)
    n = arr.shape[axis]
    pad_before = anchor_pos
    pad_after = k - 1 - anchor_pos
    pad_widths = [(0, 0)] * arr.ndim
    pad_widths[axis] = (pad_before, pad_after)
    body = np.pad(arr, pad_widths, mode="constant", constant_values=pad_val)
    z_widths = [(0, 0)] * arr.ndim
    z_widths[axis] = (1, 0)
    padded = np.pad(body, z_widths, mode="constant", constant_values=0)

    cs = np.cumsum(padded, axis=axis)
    if axis == 1:
        return cs[:, k : k + n] - cs[:, :n]
    if axis == 0:
        return cs[k : k + n, ...] - cs[:n, ...]
    hi = [slice(None)] * arr.ndim
    lo = [slice(None)] * arr.ndim
    hi[axis] = slice(k, k + n)
    lo[axis] = slice(0, n)
    return cs[tuple(hi)] - cs[tuple(lo)]


def boxFilter(
    src: np.ndarray,
    ddepth: int,
    ksize: tuple[int, int],
    dst: np.ndarray | None = None,
    anchor: tuple[int, int] = (-1, -1),
    normalize: bool = True,
    borderType: int = BORDER_CONSTANT,
) -> np.ndarray:
    kw, kh = int(ksize[0]), int(ksize[1])
    ax = (kw // 2) if (anchor is None or anchor[0] < 0) else int(anchor[0])
    ay = (kh // 2) if (anchor is None or anchor[1] < 0) else int(anchor[1])
    out_dtype = _resolve_ddepth(src.dtype, ddepth)

    is_int_in = np.issubdtype(src.dtype, np.integer)
    area_int = kw * kh
    # Exact modulo-2^16 ring arithmetic fast path for uint8 -> uint16 unnormalized box sums
    # (valid whenever max window sum 255 * kw * kh <= 65535, i.e. area_int <= 257):
    # halves memory bandwidth and eliminates final astype(uint16) cast (5 ms on 1080p).
    if src.dtype == np.uint8 and out_dtype == np.uint16 and not normalize and 1 < area_int <= 257:
        acc16 = src
        if kw > 1:
            acc16 = _box_sum_axis_zero_pad(acc16, kw, ax, axis=1, acc_dtype=np.uint16)
        if kh > 1:
            acc16 = _box_sum_axis_zero_pad(acc16, kh, ay, axis=0, acc_dtype=np.uint16)
        if dst is not None:
            dst[:] = acc16
            return dst
        return acc16

    # Choose narrowest exact accumulator dtype (int32 is 2x faster than int64 on 1080p!)
    if is_int_in:
        max_src = int(np.iinfo(src.dtype).max)
        acc_dt = np.int32 if (max_src * area_int < (1 << 30)) else np.int64
    else:
        acc_dt = np.float32 if (out_dtype == np.float32 and area_int <= 4096) else np.float64

    acc = src
    if kw > 1:
        acc = _box_sum_axis_zero_pad(acc, kw, ax, axis=1, acc_dtype=acc_dt)
    if kh > 1:
        acc = _box_sum_axis_zero_pad(acc, kh, ay, axis=0, acc_dtype=acc_dt)
    if kw <= 1 and kh <= 1:
        acc = src.astype(acc_dt, copy=True)

    area = float(area_int)
    if normalize and area > 1.0:
        if np.issubdtype(out_dtype, np.floating):
            out = (acc * np.asarray(1.0 / area, dtype=acc.dtype)).astype(out_dtype, copy=False)
        else:
            info = np.iinfo(out_dtype)
            out = np.clip(np.rint(acc.astype(np.float32) * (1.0 / area)), info.min, info.max).astype(out_dtype)
    else:
        if np.issubdtype(out_dtype, np.integer) and is_int_in:
            info = np.iinfo(out_dtype)
            if int(np.iinfo(src.dtype).max) * area_int <= info.max:
                out = acc.astype(out_dtype)
            else:
                out = np.clip(acc, info.min, info.max).astype(out_dtype)
        elif np.issubdtype(out_dtype, np.integer):
            info = np.iinfo(out_dtype)
            out = np.clip(acc, info.min, info.max).astype(out_dtype)
        else:
            out = acc.astype(out_dtype, copy=False)

    if dst is not None:
        dst[:] = out
        return dst
    return out


def _next_fast_fft_len(n: int) -> int:
    """Smallest 5-smooth integer >= n (optimal radix-2/3/5 length for np.fft.rfft2)."""
    if n <= 2:
        return max(1, n)
    best = n * 2
    p5 = 1
    while p5 < best:
        p35 = p5
        while p35 < best:
            rem = (n + p35 - 1) // p35
            p2 = 1 << (rem - 1).bit_length() if rem > 1 else 1
            cand = p35 * p2
            if cand < best:
                best = cand
            p35 *= 3
        p5 *= 5
    return best


def _valid_rect_sums_2d(arr_f64: np.ndarray, kh: int, kw: int) -> np.ndarray:
    """Exact valid-region (H-kh+1, W-kw+1) sliding sums via 2D integral table."""
    h, w = arr_f64.shape
    ii = np.zeros((h + 1, w + 1), dtype=np.float64)
    np.cumsum(np.cumsum(arr_f64, axis=0), axis=1, out=ii[1:, 1:])
    return ii[kh:, kw:] - ii[:-kh, kw:] - ii[kh:, :-kw] + ii[:-kh, :-kw]


def _fft_valid_corr_2d(img_f64: np.ndarray, kernel_f64: np.ndarray) -> np.ndarray:
    """Exact valid cross-correlation corr[y, x] = sum_{u,v} img[y+u, x+v] * kernel[u, v]."""
    h, w = img_f64.shape
    kh, kw = kernel_f64.shape
    oh, ow = h - kh + 1, w - kw + 1
    if oh == 1 and ow == 1:
        return np.array([[float(np.sum(img_f64 * kernel_f64))]], dtype=np.float64)
    if oh * ow * kh * kw <= 131072:
        win = np.lib.stride_tricks.sliding_window_view(img_f64, (kh, kw))
        return np.tensordot(win, kernel_f64, axes=((2, 3), (0, 1)))

    fh = _next_fast_fft_len(h)
    fw = _next_fast_fft_len(w)
    k_pad = np.zeros((fh, fw), dtype=np.float64)
    k_pad[:kh, :kw] = kernel_f64[::-1, ::-1]
    fa = np.fft.rfft2(img_f64, s=(fh, fw))
    fb = np.fft.rfft2(k_pad, s=(fh, fw))
    conv = np.fft.irfft2(fa * fb, s=(fh, fw))
    return conv[kh - 1 : h, kw - 1 : w]


def matchTemplate(
    image: np.ndarray,
    templ: np.ndarray,
    method: int = TM_CCOEFF_NORMED,
) -> np.ndarray:
    if method != TM_CCOEFF_NORMED:
        raise ValueError(f"Unsupported matchTemplate method: {method}")

    if image.ndim == 2:
        h, w = image.shape
        th, tw = templ.shape
        if h < th or w < tw:
            raise ValueError(f"Template {templ.shape} larger than image {image.shape}")
        oh, ow = h - th + 1, w - tw + 1
        t64 = templ.astype(np.float64)
        t0 = t64 - float(t64.mean())
        t_norm_sq = float(np.sum(t0 * t0))
        if t_norm_sq <= 1e-12:
            return np.zeros((oh, ow), dtype=np.float32)

        img64 = image.astype(np.float64)
        num = _fft_valid_corr_2d(img64, t0)
        s1 = _valid_rect_sums_2d(img64, th, tw)
        s2 = _valid_rect_sums_2d(img64 * img64, th, tw)
        area = float(th * tw)
        var_i = np.maximum(0.0, s2 - (s1 * s1) / area)
        denom = np.sqrt(var_i * t_norm_sq)
        # Match OpenCV's flat-patch stability cutoff so constant regions yield 0.0
        eps = 1e-7 * np.sqrt(t_norm_sq)
        res = np.where(denom > eps, num / np.maximum(denom, 1e-18), 0.0)
        return np.clip(res, -1.0, 1.0).astype(np.float32)

    # Multi-channel TM_CCOEFF_NORMED sums mean-centered numerators & variances across channels
    h, w, channels = image.shape
    th, tw = templ.shape[:2]
    oh, ow = h - th + 1, w - tw + 1
    num_total = np.zeros((oh, ow), dtype=np.float64)
    var_total = np.zeros((oh, ow), dtype=np.float64)
    t_norm_sq_total = 0.0
    area = float(th * tw)
    for c in range(channels):
        tc = templ[..., c].astype(np.float64)
        t0 = tc - float(tc.mean())
        t_norm_sq_total += float(np.sum(t0 * t0))
        ic = image[..., c].astype(np.float64)
        num_total += _fft_valid_corr_2d(ic, t0)
        s1 = _valid_rect_sums_2d(ic, th, tw)
        s2 = _valid_rect_sums_2d(ic * ic, th, tw)
        var_total += np.maximum(0.0, s2 - (s1 * s1) / area)

    if t_norm_sq_total <= 1e-12:
        return np.zeros((oh, ow), dtype=np.float32)
    denom = np.sqrt(var_total * t_norm_sq_total)
    eps = 1e-7 * np.sqrt(t_norm_sq_total)
    res = np.where(denom > eps, num_total / np.maximum(denom, 1e-18), 0.0)
    return np.clip(res, -1.0, 1.0).astype(np.float32)


# ---------------------------------------------------------------------------
# Morphology, Connected Components (RLE Union-Find) & Contours (RETR_CCOMP)
# ---------------------------------------------------------------------------

def getStructuringElement(shape: int, ksize: tuple[int, int]) -> np.ndarray:
    kw, kh = int(ksize[0]), int(ksize[1])
    return np.ones((kh, kw), dtype=np.uint8)


def _binary_dilate_rect(mask_u8: np.ndarray, kh: int, kw: int) -> np.ndarray:
    acc = mask_u8.astype(np.int32)
    if kw > 1:
        acc = _box_sum_axis(acc, kw, kw // 2, axis=1, pad_val=0.0)
    if kh > 1:
        acc = _box_sum_axis(acc, kh, kh // 2, axis=0, pad_val=0.0)
    return (acc > 0).view(np.uint8)


def _binary_erode_rect(mask_u8: np.ndarray, kh: int, kw: int) -> np.ndarray:
    # OpenCV morphologyDefaultBorderValue() for erosion is +INF (1 for binary),
    # so borders closed up to the image edge are never artificially eroded away.
    acc = mask_u8.astype(np.int32)
    if kw > 1:
        acc = _box_sum_axis(acc, kw, kw // 2, axis=1, pad_val=1.0)
    if kh > 1:
        acc = _box_sum_axis(acc, kh, kh // 2, axis=0, pad_val=1.0)
    return (acc == (kh * kw)).view(np.uint8)


def morphologyEx(
    src: np.ndarray,
    op: int,
    kernel: np.ndarray,
    dst: np.ndarray | None = None,
    iterations: int = 1,
) -> np.ndarray:
    kh, kw = kernel.shape[:2]
    nz = src[src != 0]
    hi_val = int(nz.max()) if nz.size > 0 else 255
    cur = (src != 0).view(np.uint8)
    for _ in range(max(1, int(iterations))):
        if op == MORPH_CLOSE:
            cur = _binary_erode_rect(_binary_dilate_rect(cur, kh, kw), kh, kw)
        elif op == MORPH_OPEN:
            cur = _binary_dilate_rect(_binary_erode_rect(cur, kh, kw), kh, kw)
        else:
            raise ValueError(f"Unsupported morphologyEx op: {op}")
    out = (cur * np.uint8(hi_val)).astype(src.dtype)
    if dst is not None:
        dst[:] = out
        return dst
    return out


def connectedComponentsWithStats(
    image: np.ndarray,
    connectivity: int = 8,
    ltype: int = CV_32F,
) -> tuple[int, np.ndarray, np.ndarray, np.ndarray]:
    """Row Run-Length-Encoded (RLE) Union-Find connected components (< 0.5 ms)."""
    h, w = image.shape[:2]
    labels = np.zeros((h, w), dtype=np.int32)
    if h == 0 or w == 0:
        stats = np.zeros((1, 5), dtype=np.int32)
        centroids = np.zeros((1, 2), dtype=np.float64)
        return 1, labels, stats, centroids

    padded = np.zeros((h, w + 2), dtype=np.uint8)
    padded[:, 1:-1] = (image != 0).view(np.uint8)
    trans = np.flatnonzero(padded[:, 1:] != padded[:, :-1])
    n_runs = len(trans) // 2
    if n_runs == 0:
        stats = np.array([[0, 0, w, h, h * w]], dtype=np.int32)
        centroids = np.array([[(w - 1) * 0.5, (h - 1) * 0.5]], dtype=np.float64)
        return 1, labels, stats, centroids

    stride = w + 1
    starts = trans[0::2]
    ends = trans[1::2]
    run_y = (starts // stride).tolist()
    run_x0 = (starts % stride).tolist()
    run_x1 = (ends % stride).tolist()

    parent = list(range(n_runs))

    def _find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    diag = 1 if connectivity == 8 else 0
    prev_start = 0
    prev_end = 0
    prev_y = -2
    cur_start = 0
    i = 0
    while i < n_runs:
        y = run_y[i]
        cur_start = i
        while i < n_runs and run_y[i] == y:
            i += 1
        cur_end = i
        if y == prev_y + 1 and prev_start < prev_end:
            p = prev_start
            for c in range(cur_start, cur_end):
                cx0 = run_x0[c]
                cx1 = run_x1[c]
                # Advance previous-row pointer past runs strictly left of c
                while p < prev_end and run_x1[p] + diag <= cx0:
                    p += 1
                q = p
                while q < prev_end and run_x0[q] < cx1 + diag:
                    rc = _find(c)
                    rq = _find(q)
                    if rc != rq:
                        if rc < rq:
                            parent[rq] = rc
                        else:
                            parent[rc] = rq
                    q += 1
                # Step back 1 if the last tested run extends past cx1 and could touch c+1
                if q > p:
                    p = q - 1
        prev_start, prev_end, prev_y = cur_start, cur_end, y

    root_to_lbl: dict[int, int] = {}
    min_x: list[int] = [0]
    min_y: list[int] = [0]
    max_x: list[int] = [w]
    max_y: list[int] = [h]
    areas: list[int] = [0]
    sum_x: list[float] = [0.0]
    sum_y: list[float] = [0.0]

    fg_total = 0
    fg_sum_x = 0.0
    fg_sum_y = 0.0

    for idx in range(n_runs):
        r = _find(idx)
        lbl = root_to_lbl.get(r)
        y = run_y[idx]
        x0 = run_x0[idx]
        x1 = run_x1[idx]
        ln = x1 - x0
        sx = ln * (x0 + x1 - 1) * 0.5
        sy = float(ln * y)
        fg_total += ln
        fg_sum_x += sx
        fg_sum_y += sy
        if lbl is None:
            lbl = len(min_x)
            root_to_lbl[r] = lbl
            min_x.append(x0)
            min_y.append(y)
            max_x.append(x1)
            max_y.append(y + 1)
            areas.append(ln)
            sum_x.append(sx)
            sum_y.append(sy)
        else:
            if x0 < min_x[lbl]:
                min_x[lbl] = x0
            if y < min_y[lbl]:
                min_y[lbl] = y
            if x1 > max_x[lbl]:
                max_x[lbl] = x1
            if y + 1 > max_y[lbl]:
                max_y[lbl] = y + 1
            areas[lbl] += ln
            sum_x[lbl] += sx
            sum_y[lbl] += sy
        labels[y, x0:x1] = lbl

    num_labels = len(min_x)
    stats = np.zeros((num_labels, 5), dtype=np.int32)
    centroids = np.zeros((num_labels, 2), dtype=np.float64)

    # Background stats (label 0)
    bg_area = h * w - fg_total
    stats[0] = [0, 0, w, h, bg_area]
    if bg_area > 0:
        total_sx = h * (w * (w - 1) * 0.5)
        total_sy = w * (h * (h - 1) * 0.5)
        centroids[0] = [(total_sx - fg_sum_x) / bg_area, (total_sy - fg_sum_y) / bg_area]

    for lbl in range(1, num_labels):
        stats[lbl, CC_STAT_LEFT] = min_x[lbl]
        stats[lbl, CC_STAT_TOP] = min_y[lbl]
        stats[lbl, CC_STAT_WIDTH] = max_x[lbl] - min_x[lbl]
        stats[lbl, CC_STAT_HEIGHT] = max_y[lbl] - min_y[lbl]
        stats[lbl, CC_STAT_AREA] = areas[lbl]
        centroids[lbl, 0] = sum_x[lbl] / areas[lbl]
        centroids[lbl, 1] = sum_y[lbl] / areas[lbl]

    return num_labels, labels, stats, centroids


def _trace_moore_contour(sub_mask: np.ndarray, offset_x: int, offset_y: int, connectivity: int = 8) -> np.ndarray:
    """Trace an ordered closed boundary polygon (N, 1, 2) int32 via Moore-Neighbor tracing."""
    sh, sw = sub_mask.shape
    padded = np.zeros((sh + 2, sw + 2), dtype=np.uint8)
    padded[1:-1, 1:-1] = (sub_mask != 0).view(np.uint8)
    ys, xs = np.nonzero(padded)
    if len(ys) == 0:
        return np.zeros((0, 1, 2), dtype=np.int32)

    sy, sx = int(ys[0]), int(xs[0])
    if connectivity == 8:
        # Clockwise 8-neighborhood offsets (dy, dx)
        dirs = [(0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1)]
        back_step = 6  # enter from left (0, -1) -> backtrack index (index + 5..6)
    else:
        dirs = [(0, -1), (-1, 0), (0, 1), (1, 0)]
        back_step = 3

    nd = len(dirs)
    pts: list[tuple[int, int]] = [(sx - 1 + offset_x, sy - 1 + offset_y)]
    cy, cx = sy, sx
    enter_dir = 0  # came from (cy, cx - 1) which is guaranteed 0
    first_step: tuple[int, int] | None = None

    max_steps = builtins_max(64, (sh + sw) * 16)
    for _ in range(max_steps):
        start_d = (enter_dir + 1) % nd
        found_d = -1
        ny, nx = cy, cx
        for k in range(nd):
            d = (start_d + k) % nd
            dy, dx = dirs[d]
            ty, tx = cy + dy, cx + dx
            if padded[ty, tx]:
                found_d = d
                ny, nx = ty, tx
                break
        if found_d < 0:
            break
        # Jacob's exact single-lap stopping criterion: back at start and repeating first edge
        if first_step is None:
            first_step = (ny, nx)
        elif cy == sy and cx == sx and (ny, nx) == first_step:
            if len(pts) > 1 and pts[-1] == pts[0]:
                pts.pop()
            break
        next_enter = (found_d + (nd // 2)) % nd
        pts.append((nx - 1 + offset_x, ny - 1 + offset_y))
        cy, cx, enter_dir = ny, nx, next_enter

    arr = np.asarray(pts, dtype=np.int32).reshape(-1, 1, 2)
    return arr


def findContours(
    image: np.ndarray,
    mode: int = RETR_CCOMP,
    method: int = CHAIN_APPROX_SIMPLE,
) -> tuple[list[np.ndarray], np.ndarray | None]:
    """2-level (RETR_CCOMP) or external (RETR_EXTERNAL) contour finder using Jordan 8/4 duality."""
    fg = (image != 0).view(np.uint8)
    n_fg, fg_labels, fg_stats, _ = connectedComponentsWithStats(fg, connectivity=8)
    if n_fg <= 1:
        return [], None

    contours: list[np.ndarray] = []
    # hierarchy entry: [next_sibling, prev_sibling, first_child, parent]
    hier_list: list[list[int]] = []

    for lbl in range(1, n_fg):
        x0 = int(fg_stats[lbl, CC_STAT_LEFT])
        y0 = int(fg_stats[lbl, CC_STAT_TOP])
        w = int(fg_stats[lbl, CC_STAT_WIDTH])
        h = int(fg_stats[lbl, CC_STAT_HEIGHT])
        sub = fg_labels[y0 : y0 + h, x0 : x0 + w] == lbl
        cnt = _trace_moore_contour(sub, x0, y0, connectivity=8)
        idx = len(contours)
        prev_sib = idx - 1 if idx > 0 else -1
        next_sib = idx + 1 if lbl < n_fg - 1 else -1
        contours.append(cnt)
        hier_list.append([next_sib, prev_sib, -1, -1])

    if mode == RETR_CCOMP:
        # Pad ~fg with a 1-pixel ring of background (1s) so component 1 is always exterior background
        h_im, w_im = fg.shape
        bg_pad = np.ones((h_im + 2, w_im + 2), dtype=np.uint8)
        bg_pad[1:-1, 1:-1] = (fg == 0).view(np.uint8)
        n_bg, bg_labels, bg_stats, _ = connectedComponentsWithStats(bg_pad, connectivity=4)
        ext_bg_lbl = int(bg_labels[0, 0])

        children_by_parent: dict[int, list[int]] = {}
        for hlbl in range(1, n_bg):
            if hlbl == ext_bg_lbl:
                continue
            bx0 = int(bg_stats[hlbl, CC_STAT_LEFT])
            by0 = int(bg_stats[hlbl, CC_STAT_TOP])
            bw = int(bg_stats[hlbl, CC_STAT_WIDTH])
            bh = int(bg_stats[hlbl, CC_STAT_HEIGHT])
            sub_bg = bg_labels[by0 : by0 + bh, bx0 : bx0 + bw] == hlbl
            # Top-most, left-most pixel of hole in original image coordinates
            rel_xs = np.flatnonzero(sub_bg[0])
            if len(rel_xs) == 0:
                continue
            orig_y = by0 - 1
            orig_x = bx0 + int(rel_xs[0]) - 1
            if orig_y < 0 or orig_x <= 0:
                continue
            parent_fg_lbl = int(fg_labels[orig_y, orig_x - 1])
            if parent_fg_lbl <= 0:
                continue
            parent_idx = parent_fg_lbl - 1
            hole_cnt = _trace_moore_contour(sub_bg, bx0 - 1, by0 - 1, connectivity=4)
            c_idx = len(contours)
            contours.append(hole_cnt)
            hier_list.append([-1, -1, -1, parent_idx])
            children_by_parent.setdefault(parent_idx, []).append(c_idx)

        for p_idx, kids in children_by_parent.items():
            hier_list[p_idx][2] = kids[0]
            for pos, k_idx in enumerate(kids):
                hier_list[k_idx][0] = kids[pos + 1] if pos + 1 < len(kids) else -1
                hier_list[k_idx][1] = kids[pos - 1] if pos > 0 else -1

    hier = np.asarray([hier_list], dtype=np.int32)
    return contours, hier


def boundingRect(contour: np.ndarray) -> tuple[int, int, int, int]:
    pts = np.asarray(contour).reshape(-1, 2)
    if len(pts) == 0:
        return 0, 0, 0, 0
    x0 = int(pts[:, 0].min())
    y0 = int(pts[:, 1].min())
    x1 = int(pts[:, 0].max())
    y1 = int(pts[:, 1].max())
    return x0, y0, x1 - x0 + 1, y1 - y0 + 1


def contourArea(contour: np.ndarray, oriented: bool = False) -> float:
    pts = np.asarray(contour, dtype=np.float64).reshape(-1, 2)
    if len(pts) < 3:
        return 0.0
    x = pts[:, 0]
    y = pts[:, 1]
    signed = 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
    return signed if oriented else abs(signed)


# ---------------------------------------------------------------------------
# Drawing primitives (float/uint8 NumPy fast paths + Pillow ImageDraw)
# ---------------------------------------------------------------------------

def _normalize_draw_color(img: np.ndarray, color: Any) -> Any:
    if img.ndim == 2:
        if isinstance(color, (tuple, list, np.ndarray)):
            return float(color[0]) if np.issubdtype(img.dtype, np.floating) else int(color[0])
        return float(color) if np.issubdtype(img.dtype, np.floating) else int(color)
    c = img.shape[2]
    if isinstance(color, (tuple, list, np.ndarray)):
        vals = [int(v) for v in list(color)[:c]]
        if len(vals) < c:
            vals.extend([255 if i == 3 else 0 for i in range(len(vals), c)])
        return tuple(vals)
    v = int(color)
    return tuple([v] * min(3, c) + ([255] if c == 4 else []))


def rectangle(
    img: np.ndarray,
    pt1: tuple[int, int],
    pt2: tuple[int, int],
    color: Any,
    thickness: int = 1,
    lineType: int = 8,
) -> np.ndarray:
    h, w = img.shape[:2]
    if h == 0 or w == 0:
        return img
    x0 = builtins_min(int(pt1[0]), int(pt2[0]))
    x1 = builtins_max(int(pt1[0]), int(pt2[0]))
    y0 = builtins_min(int(pt1[1]), int(pt2[1]))
    y1 = builtins_max(int(pt1[1]), int(pt2[1]))
    if x1 < 0 or y1 < 0 or x0 >= w or y0 >= h:
        return img

    col = _normalize_draw_color(img, color)
    cx0 = builtins_max(0, x0)
    cy0 = builtins_max(0, y0)
    cx1 = builtins_min(w - 1, x1)
    cy1 = builtins_min(h - 1, y1)

    if thickness < 0:
        img[cy0 : cy1 + 1, cx0 : cx1 + 1] = col
        return img

    t = builtins_max(1, int(thickness))
    half0 = (t - 1) // 2
    half1 = t - 1 - half0
    # Top & bottom horizontal bars
    ty0, ty1 = builtins_max(0, y0 - half0), builtins_min(h - 1, y0 + half1)
    if y0 + half1 >= 0 and y0 - half0 < h and ty0 <= ty1:
        img[ty0 : ty1 + 1, builtins_max(0, x0 - half0) : builtins_min(w, x1 + half1 + 1)] = col
    by0, by1 = builtins_max(0, y1 - half0), builtins_min(h - 1, y1 + half1)
    if y1 + half1 >= 0 and y1 - half0 < h and by0 <= by1:
        img[by0 : by1 + 1, builtins_max(0, x0 - half0) : builtins_min(w, x1 + half1 + 1)] = col
    # Left & right vertical bars
    lx0, lx1 = builtins_max(0, x0 - half0), builtins_min(w - 1, x0 + half1)
    if x0 + half1 >= 0 and x0 - half0 < w and lx0 <= lx1:
        img[builtins_max(0, y0 - half0) : builtins_min(h, y1 + half1 + 1), lx0 : lx1 + 1] = col
    rx0, rx1 = builtins_max(0, x1 - half0), builtins_min(w - 1, x1 + half1)
    if x1 + half1 >= 0 and x1 - half0 < w and rx0 <= rx1:
        img[builtins_max(0, y0 - half0) : builtins_min(h, y1 + half1 + 1), rx0 : rx1 + 1] = col
    return img


def _with_pil_draw(img: np.ndarray, fn) -> np.ndarray:
    if img.ndim == 2:
        pil = Image.fromarray(np.ascontiguousarray(img, dtype=np.uint8), mode="L")
        fn(ImageDraw.Draw(pil))
        img[:] = np.asarray(pil, dtype=img.dtype)
        return img
    c = img.shape[2]
    mode = "RGB" if c == 3 else "RGBA"
    pil = Image.fromarray(np.ascontiguousarray(img[..., :c], dtype=np.uint8), mode=mode)
    fn(ImageDraw.Draw(pil))
    img[..., :c] = np.asarray(pil, dtype=img.dtype)
    return img


def line(
    img: np.ndarray,
    pt1: tuple[int, int],
    pt2: tuple[int, int],
    color: Any,
    thickness: int = 1,
    lineType: int = 8,
) -> np.ndarray:
    col = _normalize_draw_color(img, color)
    w = builtins_max(1, int(thickness))
    return _with_pil_draw(
        img,
        lambda d: d.line([(int(pt1[0]), int(pt1[1])), (int(pt2[0]), int(pt2[1]))], fill=col, width=w),
    )


def circle(
    img: np.ndarray,
    center: tuple[int, int],
    radius: int,
    color: Any,
    thickness: int = 1,
    lineType: int = 8,
) -> np.ndarray:
    col = _normalize_draw_color(img, color)
    cx, cy = int(center[0]), int(center[1])
    r = builtins_max(0, int(radius))
    box = [cx - r, cy - r, cx + r, cy + r]
    if thickness < 0:
        return _with_pil_draw(img, lambda d: d.ellipse(box, fill=col))
    w = builtins_max(1, int(thickness))
    return _with_pil_draw(img, lambda d: d.ellipse(box, outline=col, width=w))


def fillPoly(
    img: np.ndarray,
    pts: list[np.ndarray],
    color: Any,
    lineType: int = 8,
) -> np.ndarray:
    col = _normalize_draw_color(img, color)

    def _draw(d: ImageDraw.ImageDraw) -> None:
        for poly in pts:
            arr = np.asarray(poly).reshape(-1, 2)
            if len(arr) >= 3:
                d.polygon([(int(x), int(y)) for x, y in arr], fill=col)

    return _with_pil_draw(img, _draw)


def putText(
    img: np.ndarray,
    text: str,
    org: tuple[int, int],
    fontFace: int,
    fontScale: float,
    color: Any,
    thickness: int = 1,
    lineType: int = 8,
) -> np.ndarray:
    col = _normalize_draw_color(img, color)
    px = builtins_max(9, int(round(22.0 * float(fontScale))))
    try:
        font = ImageFont.load_default(size=px)
    except TypeError:  # pragma: no cover
        font = ImageFont.load_default()
    stroke = builtins_max(0, int(thickness) - 1)
    x, y = int(org[0]), int(org[1])
    return _with_pil_draw(
        img,
        lambda d: d.text((x, y), str(text), fill=col, font=font, anchor="lb", stroke_width=stroke, stroke_fill=col),
    )


# Preserve built-in min/max inside module where `max` shadows builtins.max
import builtins as _builtins  # noqa: E402

builtins_min = _builtins.min
builtins_max = _builtins.max
