"""Two-stage hybrid icon matcher: Stage 1 fast 75-byte candidate search -> Stage 2 masked OpenCV/NumPy NCC."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import zlib

import numpy as np

from core import vision_ops as cv2

from core.game_spec import GameSpec, get_active_game_spec
from core.matching_math import (
    extract_fused_template_features,
    extract_fused_template_features_batch,
    fused_descriptor_dim,
)
from core.vision_rules import build_slot_mask_rows
from slot_scan import ICONS as LEGACY_ICONS_KEY, MATCH as LEGACY_MATCH, decode_icons
from tooltip_icons import TOOLTIPS as LEGACY_TOOLTIPS_KEY, same_art

_ACTIVE_VSPEC = get_active_game_spec().vision

TEMPLATES_V2_KEY = "vision_v2.templates.v1"
WIDE_TEMPLATES_V2_KEY = "vision_v2.wide_templates.v1"
CANONICAL = _ACTIVE_VSPEC.canonical_slot_size
WIDE_CANONICAL_W = _ACTIVE_VSPEC.reference_wide_width
WIDE_CANONICAL_H = _ACTIVE_VSPEC.canonical_slot_size
TEMPLATE_SIZE = _ACTIVE_VSPEC.template_size
WIDE_TEMPLATE_W = TEMPLATE_SIZE * 2
WIDE_TEMPLATE_H = TEMPLATE_SIZE
WIDE_ASPECT_RATIO = 1.4
MIN_NCC = _ACTIVE_VSPEC.min_ncc
MIN_MARGIN = _ACTIVE_VSPEC.min_margin
MAX_COLOR_DIFF = _ACTIVE_VSPEC.max_color_diff
HYBRID_TOP_K = _ACTIVE_VSPEC.hybrid_top_k


@dataclass(frozen=True)
class MatchResult:
    item_id: str | None
    score: float
    margin: float
    source: str  # "v2_template" | "legacy_confirmed" | "legacy_tooltip" | "legacy_ref" | "uncertain"
    uncertain: bool


def build_icon_mask(size: int = CANONICAL, *, spec: GameSpec | None = None) -> np.ndarray:
    """Binary uint8 mask (255 = item art, 0 = excluded UI overlay regions) built from GameSpec."""
    active = spec or get_active_game_spec()
    rows = build_slot_mask_rows(size, active.vision.icon_mask)
    return np.asarray(rows, dtype=np.uint8)


_MASK_80 = build_icon_mask(CANONICAL)
_MASK_36 = build_icon_mask(TEMPLATE_SIZE)
_MASK_36_BOOL = _MASK_36 > 0
_MASK_PIXEL_COUNT = int(np.sum(_MASK_36_BOOL))
_FUSED_DIM = fused_descriptor_dim(_MASK_PIXEL_COUNT)


def build_wide_icon_mask(w: int = WIDE_TEMPLATE_W, h: int = WIDE_TEMPLATE_H) -> np.ndarray:
    """Binary uint8 mask (255 = weapon art, 0 = excluded border/rarity dots/hand icon/ammo text)."""
    mask = np.zeros((h, w), dtype=np.uint8)
    bx = max(2, int(round(w * 0.045)))
    by = max(2, int(round(h * 0.085)))
    mask[by:h - by, bx:w - bx] = 255
    # Top-left rarity dots
    mask[:int(round(h * 0.28)), :int(round(w * 0.14))] = 0
    # Top-right weapon-hand / equip icon
    mask[:int(round(h * 0.34)), int(round(w * 0.78)):] = 0
    # Bottom-right loaded/reserve ammo counter ('● 0/264', '● 1/110')
    mask[int(round(h * 0.64)):, int(round(w * 0.56)):] = 0
    # Bottom-left corner
    mask[int(round(h * 0.80)):, :int(round(w * 0.10))] = 0
    return mask


_WIDE_MASK_72x36 = build_wide_icon_mask(WIDE_TEMPLATE_W, WIDE_TEMPLATE_H)
_WIDE_MASK_BOOL = _WIDE_MASK_72x36 > 0
_WIDE_MASK_PIXEL_COUNT = int(np.sum(_WIDE_MASK_BOOL))
_WIDE_FUSED_DIM = fused_descriptor_dim(_WIDE_MASK_PIXEL_COUNT)


def is_wide_patch(bgr_patch: np.ndarray) -> bool:
    if bgr_patch is None or bgr_patch.ndim < 2 or bgr_patch.shape[0] <= 0:
        return False
    return (bgr_patch.shape[1] / float(bgr_patch.shape[0])) >= WIDE_ASPECT_RATIO


def normalize_wide_slot(bgr_patch: np.ndarray) -> np.ndarray:
    """Resize any wide 2:1 weapon slot patch to canonical 164x80 BGR."""
    if bgr_patch.shape[0] == WIDE_CANONICAL_H and bgr_patch.shape[1] == WIDE_CANONICAL_W:
        return bgr_patch
    interp = cv2.INTER_AREA if bgr_patch.shape[1] > WIDE_CANONICAL_W else cv2.INTER_LINEAR
    return cv2.resize(bgr_patch, (WIDE_CANONICAL_W, WIDE_CANONICAL_H), interpolation=interp)


def extract_wide_template(bgr_patch: np.ndarray) -> np.ndarray:
    """Extract a compact 72x36 BGR template for masked wide weapon NCC matching."""
    patch = normalize_wide_slot(bgr_patch)
    return cv2.resize(patch, (WIDE_TEMPLATE_W, WIDE_TEMPLATE_H), interpolation=cv2.INTER_AREA)


def _preprocess_wide_template(tmpl: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return extract_fused_template_features(tmpl, _WIDE_MASK_BOOL)


def decode_wide_template(text: str) -> np.ndarray | None:
    try:
        raw = zlib.decompress(base64.b64decode(text.encode("ascii")))
        if len(raw) != WIDE_TEMPLATE_H * WIDE_TEMPLATE_W * 3:
            return None
        return np.frombuffer(raw, dtype=np.uint8).reshape((WIDE_TEMPLATE_H, WIDE_TEMPLATE_W, 3)).copy()
    except Exception:
        return None

# Precomputed index arrays for vectorized byte-for-byte slot_scan.signature() parity.
_SIG_YS = np.array([dy + j for dy in range(16, 56, 8) for j in (1, 3, 5, 7)], dtype=np.intp)
_SIG_XS = np.array([dx + i for dx in range(15, 65, 10) for i in (2, 4, 6, 8)], dtype=np.intp)


def normalize_slot(bgr_patch: np.ndarray) -> np.ndarray:
    """Resize any detected slot patch to canonical 80x80 BGR."""
    if bgr_patch.shape[0] == CANONICAL and bgr_patch.shape[1] == CANONICAL:
        return bgr_patch
    interp = cv2.INTER_AREA if bgr_patch.shape[0] > CANONICAL else cv2.INTER_LINEAR
    return cv2.resize(bgr_patch, (CANONICAL, CANONICAL), interpolation=interp)


def legacy_signature_75_array(bgr_patch: np.ndarray) -> np.ndarray:
    """Vectorized exact 75-byte quantized RGB signature (uint8 array of shape (75,))."""
    patch = normalize_slot(bgr_patch)
    # Sample (20, 20, 3) grid -> reshape (5, 4, 5, 4, 3) -> sum over the two 4x4 axes -> (5, 5, 3) BGR.
    sampled = patch[_SIG_YS][:, _SIG_XS]
    blocks = sampled.reshape(5, 4, 5, 4, 3).sum(axis=(1, 3), dtype=np.uint16) // 64
    # Reorder BGR -> RGB to match slot_scan.signature() byte-for-byte.
    return blocks[:, :, ::-1].astype(np.uint8).reshape(75)


def legacy_signature_75(bgr_patch: np.ndarray) -> bytes:
    """Compute the EXACT 75-byte quantized RGB signature compatible with slot_scan.signature()."""
    return legacy_signature_75_array(bgr_patch).tobytes()


def extract_template(bgr_patch: np.ndarray) -> np.ndarray:
    """Extract a compact 36x36 BGR template for masked NCC matching."""
    patch = normalize_slot(bgr_patch)
    return cv2.resize(patch, (TEMPLATE_SIZE, TEMPLATE_SIZE), interpolation=cv2.INTER_AREA)


def _preprocess_template(tmpl: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Precompute masked raw float32 pixels (M, 3) and lighting-resilient fused unit vector (6*M,)."""
    return extract_fused_template_features(tmpl, _MASK_36_BOOL)


def encode_template(tmpl: np.ndarray) -> str:
    """Serialize a 36x36 BGR template compactly for SQLite settings JSON."""
    raw = zlib.compress(tmpl.astype(np.uint8).tobytes(), level=6)
    return base64.b64encode(raw).decode("ascii")


_ENCODED_TEMPLATE_CACHE: dict[str, np.ndarray] = {}
_ENCODED_FEATURE_CACHE: dict[str, tuple[np.ndarray, np.ndarray]] = {}
_ENCODED_WIDE_CACHE: dict[str, np.ndarray] = {}
_MAX_DECODE_CACHE = 4096
_MAX_FEATURE_CACHE = 2048

# Sub-slot alignment probe offsets (dx, dy) on 80x80 canonical patch when (0, 0) is below high-confidence match.
_SHIFT_OFFSETS: tuple[tuple[int, int], ...] = (
    (-2, 0), (2, 0), (0, -2), (0, 2),
    (-3, 0), (3, 0), (0, -3), (0, 3),
    (-4, 0), (4, 0), (0, -4), (0, 4),
    (-2, -2), (2, -2), (-2, 2), (2, 2),
)
_GRID_SHIFT_OFFSETS: tuple[tuple[int, int], ...] = (
    (-2, 0), (2, 0), (0, -2), (0, 2),
)
_GRID_EXTENDED_SHIFT_OFFSETS: tuple[tuple[int, int], ...] = tuple(
    off for off in _SHIFT_OFFSETS if off not in _GRID_SHIFT_OFFSETS
)


def _exposure_chroma_diff(
    q_raw: np.ndarray,
    r_raw: np.ndarray,
    *,
    is_hover: bool = False,
) -> float:
    """Compute achromatic-exposure-normalized residual + opponent-chroma divergence penalty.

    Invariant to multiplicative dimming/brightening (e.g. x0.60 .. x1.80) and uniform
    brightness offsets (e.g. +25 or subtle hover highlight), while rejecting items of the
    same silhouette that have different material/foreground colors.
    """
    q_l = np.mean(q_raw, axis=1)
    r_l = np.mean(r_raw, axis=1)
    q_lm = float(np.mean(q_l))
    r_lm = float(np.mean(r_l))
    q_zm = q_l - q_lm
    var_q = float(np.dot(q_zm, q_zm))
    if var_q > 1e-3:
        gain = float(np.clip(np.dot(q_zm, r_l - r_lm) / var_q, 0.48, 2.20))
    else:
        gain = 1.0
    bias = float(np.clip(r_lm - gain * q_lm, -48.0, 48.0))
    q_adj = q_raw * gain + bias

    res = q_adj - r_raw
    wb_cap = 10.0 if is_hover else 4.0
    wb = np.clip(np.median(res, axis=0), -wb_cap, wb_cap)
    res_wb = res - wb
    base_diff = float(np.mean(np.abs(res_wb)))

    # Foreground & global hue/chroma divergence check (measured BEFORE wb clamp so opponent
    # foreground recoloring is never partially hidden by median channel bias).
    all_mean = np.mean(res, axis=0)
    eff_spread = float(np.max(all_mean) - np.min(all_mean))

    n_pix = int(r_raw.shape[0])
    k10 = max(0, min(n_pix - 1, int(round(0.10 * (n_pix - 1)))))
    bg_p10 = np.partition(r_raw, k10, axis=0)[k10]
    fg_mask = np.max(np.abs(r_raw - bg_p10), axis=1) > 12.0
    if int(np.sum(fg_mask)) >= 16:
        fg_mean = np.mean(res[fg_mask], axis=0)
        fg_spread = float(np.max(fg_mean) - np.min(fg_mean))
        if fg_spread > eff_spread:
            eff_spread = fg_spread

    spread_limit = 13.5 if is_hover else 9.0
    if eff_spread > spread_limit:
        base_diff += (eff_spread - spread_limit) * 2.6
    return base_diff


def _shift_patch_80(patch: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """Translate an 80x80 patch by (dx, dy) pixels with edge replication (pure NumPy, zero wrap-around)."""
    pad = max(abs(dx), abs(dy))
    if pad == 0:
        return patch
    h, w = patch.shape[:2]
    bordered = np.pad(patch, ((pad, pad), (pad, pad), (0, 0)), mode="edge")
    x0 = pad - dx
    y0 = pad - dy
    return bordered[y0 : y0 + h, x0 : x0 + w]


_WY_80_TO_36 = cv2._inter_area_weights(CANONICAL, TEMPLATE_SIZE)
_WX_80_TO_36_T = np.ascontiguousarray(_WY_80_TO_36.T)


def _batch_resize_80_to_36(patches_80: np.ndarray) -> np.ndarray:
    """Exact OpenCV INTER_AREA 80x80 -> 36x36 resize for `(B, 80, 80, 3)` via 2 BLAS SGEMM calls."""
    b = int(patches_80.shape[0])
    if b == 0:
        return np.empty((0, TEMPLATE_SIZE, TEMPLATE_SIZE, 3), dtype=np.uint8)
    f32 = patches_80.astype(np.float32, copy=False)
    t1 = (_WY_80_TO_36 @ f32.transpose(1, 0, 2, 3).reshape(CANONICAL, b * CANONICAL * 3)).reshape(
        TEMPLATE_SIZE, b, CANONICAL, 3
    )
    t2 = (
        (t1.transpose(1, 0, 3, 2).reshape(b * TEMPLATE_SIZE * 3, CANONICAL) @ _WX_80_TO_36_T)
        .reshape(b, TEMPLATE_SIZE, 3, TEMPLATE_SIZE)
        .transpose(0, 1, 3, 2)
    )
    return np.clip(np.rint(t2), 0, 255).astype(np.uint8)


def _batch_shifted_36_single(patch_80: np.ndarray) -> np.ndarray:
    """Generate all K shifted 36x36 templates for one 80x80 patch in 2 BLAS SGEMM calls."""
    pad = np.pad(patch_80, ((4, 4), (4, 4), (0, 0)), mode="edge")
    k = len(_SHIFT_OFFSETS)
    batch = np.empty((k, CANONICAL, CANONICAL, 3), dtype=np.float32)
    for idx, (dx, dy) in enumerate(_SHIFT_OFFSETS):
        y0 = 4 - dy
        x0 = 4 - dx
        batch[idx] = pad[y0 : y0 + CANONICAL, x0 : x0 + CANONICAL]
    return _batch_resize_80_to_36(batch)


def decode_template(text: str) -> np.ndarray | None:
    if not text:
        return None
    cached = _ENCODED_TEMPLATE_CACHE.get(text)
    if cached is not None:
        return cached
    try:
        raw = zlib.decompress(base64.b64decode(text.encode("ascii")))
        if len(raw) != TEMPLATE_SIZE * TEMPLATE_SIZE * 3:
            return None
        arr = np.frombuffer(raw, dtype=np.uint8).reshape((TEMPLATE_SIZE, TEMPLATE_SIZE, 3)).copy()
        if len(_ENCODED_TEMPLATE_CACHE) >= _MAX_DECODE_CACHE:
            _ENCODED_TEMPLATE_CACHE.pop(next(iter(_ENCODED_TEMPLATE_CACHE)))
        _ENCODED_TEMPLATE_CACHE[text] = arr
        return arr
    except Exception:
        return None


def masked_similarity(query_tmpl: np.ndarray, ref_tmpl: np.ndarray) -> tuple[float, float]:
    """Return (masked_ncc, exposure_adjusted_color_diff) on the unmasked item art region."""
    q_raw, q_unit = _preprocess_template(query_tmpl)
    r_raw, r_unit = _preprocess_template(ref_tmpl)
    ncc = float(np.dot(q_unit, r_unit))
    if not np.isfinite(ncc):
        ncc = -1.0
    color_diff = _exposure_chroma_diff(q_raw, r_raw)
    return ncc, color_diff


def _sig75_from_template(tmpl: np.ndarray) -> np.ndarray:
    """Approximate 75-byte quantized RGB signature from a stored 36x36 template for Stage-1 indexing."""
    up = cv2.resize(tmpl, (CANONICAL, CANONICAL), interpolation=cv2.INTER_LINEAR)
    return legacy_signature_75_array(up)


class IconLibrary:
    """Two-stage hybrid library with precomputed vectorized indices and 75-byte legacy compatibility."""

    def __init__(self, store=None, references: dict[bytes, str] | None = None, *, top_k: int = HYBRID_TOP_K):
        self.store = store
        self.top_k = max(4, int(top_k))
        self.version = 0
        self.active: set[str] = set()
        self.v2_templates: list[tuple[str, np.ndarray]] = []
        self.v2_wide_templates: list[tuple[str, np.ndarray]] = []
        self.legacy_confirmed: dict[bytes, str] = {}
        self.legacy_tooltips: dict[bytes, str] = {}
        self.legacy_refs: dict[bytes, str] = dict(references or {})

        # Precomputed vectorized indices for < 1 ms/slot hybrid matching.
        self._v2_ids: list[str] = []
        self._v2_encoded: list[str] = []
        self._v2_sig_25x3: np.ndarray | None = None
        self._v2_raw_buf: np.ndarray | None = None
        self._v2_unit_buf: np.ndarray | None = None
        self._v2_unit: np.ndarray | None = None       # (N, 6*M) float32 view for BLAS NCC
        self._v2_raw: np.ndarray | None = None        # (N, M, 3) float32 view for exposure+chroma check
        self._wide_ids: list[str] = []
        self._wide_encoded: list[str] = []
        self._wide_unit: np.ndarray | None = None     # (W, 6*Mw) float32 for wide weapon BLAS NCC
        self._wide_raw: np.ndarray | None = None      # (W, Mw, 3) float32 for wide weapon chroma check
        self._synced_store_icon_ver: Any = None
        self._conf_keys: list[bytes] = []
        self._conf_ids: list[str] = []
        self._conf_mat: np.ndarray | None = None
        self._tip_keys: list[bytes] = []
        self._tip_ids: list[str] = []
        self._tip_mat: np.ndarray | None = None
        self._ref_keys: list[bytes] = []
        self._ref_ids: list[str] = []
        self._ref_mat: np.ndarray | None = None

        if store is not None:
            self.reload()
        else:
            self._rebuild_index()

    def _build_legacy_index(self, mapping: dict[bytes, str]) -> tuple[list[bytes], list[str], np.ndarray | None]:
        keys: list[bytes] = []
        ids: list[str] = []
        for k, v in mapping.items():
            if self.active and v and v not in self.active:
                continue
            if len(k) == 75:
                keys.append(k)
                ids.append(v)
        if not keys:
            return [], [], None
        mat = np.frombuffer(b"".join(keys), dtype=np.uint8).reshape(len(keys), 75).astype(np.int16)
        return keys, ids, mat

    def _rebuild_index(self) -> None:
        self.version += 1
        self._conf_keys, self._conf_ids, self._conf_mat = self._build_legacy_index(self.legacy_confirmed)
        self._tip_keys, self._tip_ids, self._tip_mat = self._build_legacy_index(self.legacy_tooltips)
        self._ref_keys, self._ref_ids, self._ref_mat = self._build_legacy_index(self.legacy_refs)

        if not self.v2_templates:
            self._v2_ids = []
            self._v2_encoded = []
            self._v2_sig_25x3 = self._v2_unit = self._v2_raw = None
            self._v2_raw_buf = self._v2_unit_buf = None
        else:
            n = len(self.v2_templates)
            self._v2_ids = [iid for iid, _ in self.v2_templates]
            if len(self._v2_encoded) != n:
                self._v2_encoded = [""] * n
            cap = n + 32
            raw_buf = np.empty((cap, _MASK_PIXEL_COUNT, 3), dtype=np.float32)
            unit_buf = np.empty((cap, _FUSED_DIM), dtype=np.float32)
            miss_indices: list[int] = []
            miss_tmpls: list[np.ndarray] = []
            for idx_t, ((_, tmpl), enc_key) in enumerate(zip(self.v2_templates, self._v2_encoded)):
                feat = _ENCODED_FEATURE_CACHE.get(enc_key) if enc_key else None
                if feat is not None:
                    raw_buf[idx_t], unit_buf[idx_t] = feat
                else:
                    miss_indices.append(idx_t)
                    miss_tmpls.append(tmpl)
            if miss_tmpls:
                m_raw, m_unit = extract_fused_template_features_batch(np.stack(miss_tmpls, axis=0), _MASK_36_BOOL)
                for loc_i, dst_i in enumerate(miss_indices):
                    r_row = m_raw[loc_i]
                    u_row = m_unit[loc_i]
                    raw_buf[dst_i] = r_row
                    unit_buf[dst_i] = u_row
                    enc_k = self._v2_encoded[dst_i]
                    if enc_k:
                        if len(_ENCODED_FEATURE_CACHE) >= _MAX_FEATURE_CACHE:
                            _ENCODED_FEATURE_CACHE.pop(next(iter(_ENCODED_FEATURE_CACHE)))
                        _ENCODED_FEATURE_CACHE[enc_k] = (r_row.copy(), u_row.copy())
            self._v2_sig_25x3 = None
            self._v2_raw_buf = raw_buf
            self._v2_unit_buf = unit_buf
            self._v2_raw = raw_buf[:n]
            self._v2_unit = unit_buf[:n]

        if not self.v2_wide_templates:
            self._wide_ids = []
            self._wide_encoded = []
            self._wide_unit = self._wide_raw = None
        else:
            self._wide_ids = [iid for iid, _ in self.v2_wide_templates]
            if len(self._wide_encoded) != len(self.v2_wide_templates):
                self._wide_encoded = [""] * len(self.v2_wide_templates)
            w_stacked = np.stack([tmpl for _, tmpl in self.v2_wide_templates], axis=0)
            w_raw, w_unit = extract_fused_template_features_batch(w_stacked, _WIDE_MASK_BOOL)
            self._wide_raw = w_raw
            self._wide_unit = w_unit

    def _sync_from_store_if_stale(self) -> None:
        if self.store is None:
            return
        cur_ver = getattr(self.store, "icon_template_version", None)
        if cur_ver is not None and cur_ver != self._synced_store_icon_ver:
            self.reload()

    def reload(self) -> None:
        if self.store is None:
            self._rebuild_index()
            return
        import sqlite3
        import threading

        owner_tid = getattr(self.store, "_owner_thread_id", None)
        check_same = bool(getattr(self.store, "_check_same_thread", True))
        db_path = getattr(self.store, "path", None)
        need_side_conn = (
            check_same
            and owner_tid is not None
            and threading.get_ident() != owner_tid
        )
        if need_side_conn:
            if not db_path or str(db_path) == ":memory:":
                return
            side_db = sqlite3.connect(db_path, timeout=2.0)
            try:
                self.active = {r[0] for r in side_db.execute("SELECT id FROM items WHERE active=1")}
                kv = dict(
                    side_db.execute(
                        "SELECT k, v FROM settings WHERE k IN (?,?,?,?)",
                        (LEGACY_ICONS_KEY, LEGACY_TOOLTIPS_KEY, TEMPLATES_V2_KEY, WIDE_TEMPLATES_V2_KEY),
                    ).fetchall()
                )
            finally:
                side_db.close()
            raw_icons = str(kv.get(LEGACY_ICONS_KEY) or "{}")
            raw_tips = str(kv.get(LEGACY_TOOLTIPS_KEY) or "{}")
            raw_v2 = str(kv.get(TEMPLATES_V2_KEY) or "[]")
            raw_wide = str(kv.get(WIDE_TEMPLATES_V2_KEY) or "[]")
        else:
            self.active = {r[0] for r in self.store.db.execute("SELECT id FROM items WHERE active=1")}
            raw_icons = self.store.get(LEGACY_ICONS_KEY, "{}")
            raw_tips = self.store.get(LEGACY_TOOLTIPS_KEY, "{}")
            raw_v2 = self.store.get(TEMPLATES_V2_KEY, "[]")
            raw_wide = self.store.get(WIDE_TEMPLATES_V2_KEY, "[]")

        self.legacy_confirmed = {
            k: v for k, v in decode_icons(raw_icons).items()
            if v in self.active
        }
        self.legacy_tooltips = {
            k: v for k, v in decode_icons(raw_tips).items()
            if not v or v in self.active
        }
        self.v2_templates = []
        self._v2_encoded = []
        try:
            raw = json.loads(raw_v2)
            if isinstance(raw, list):
                for entry in raw:
                    if isinstance(entry, dict) and entry.get("id") in self.active:
                        enc_s = str(entry.get("t", "") or "")
                        tmpl = decode_template(enc_s)
                        if tmpl is not None:
                            self.v2_templates.append((entry["id"], tmpl))
                            self._v2_encoded.append(enc_s)
        except (ValueError, TypeError):
            self.v2_templates = []
            self._v2_encoded = []
        self.v2_wide_templates = []
        self._wide_encoded = []
        try:
            raw_w = json.loads(raw_wide)
            if isinstance(raw_w, list):
                for entry in raw_w:
                    if isinstance(entry, dict) and entry.get("id") in self.active:
                        enc_w = str(entry.get("t", "") or "")
                        tmpl = decode_wide_template(enc_w)
                        if tmpl is not None:
                            self.v2_wide_templates.append((entry["id"], tmpl))
                            self._wide_encoded.append(enc_w)
        except (ValueError, TypeError):
            self.v2_wide_templates = []
            self._wide_encoded = []
        self._rebuild_index()
        self._synced_store_icon_ver = getattr(self.store, "icon_template_version", None)

    def _learn_wide_template(self, item_id: str, bgr_patch: np.ndarray, *, persist: bool = False) -> tuple[bool, str]:
        self._sync_from_store_if_stale()
        patch = normalize_wide_slot(bgr_patch)
        green = patch[10:70, 14:146, 1]
        if float(np.std(green)) < 3.5 or int(green.max()) - int(green.min()) < 16:
            return False, "low_contrast"
        tmpl = extract_wide_template(patch)
        q_raw, q_unit = _preprocess_wide_template(tmpl)
        if self._wide_unit is not None and len(self._wide_ids) > 0:
            nccs = self._wide_unit @ q_unit
            for idx in np.where(nccs >= 0.90)[0]:
                gi = int(idx)
                cdiff = _exposure_chroma_diff(q_raw, self._wide_raw[gi])
                existing_id = self._wide_ids[gi]
                if existing_id != item_id and cdiff <= 14.0:
                    return False, "conflict_template"
                if existing_id == item_id and float(nccs[gi]) >= 0.94 and cdiff <= 10.0:
                    return False, "duplicate"
        enc_new = encode_template(tmpl) if persist else ""
        self.v2_wide_templates.append((item_id, tmpl))
        self._wide_ids.append(item_id)
        self._wide_encoded.append(enc_new)
        self._wide_raw = q_raw[None, ...] if self._wide_raw is None else np.vstack((self._wide_raw, q_raw[None, ...]))
        self._wide_unit = q_unit[None, ...] if self._wide_unit is None else np.vstack((self._wide_unit, q_unit[None, ...]))
        self.version += 1
        if persist and self.store is not None:
            if len(self.v2_wide_templates) > 600:
                self.v2_wide_templates = self.v2_wide_templates[-600:]
                self._wide_ids = self._wide_ids[-600:]
                self._wide_encoded = self._wide_encoded[-600:]
                self._wide_raw = self._wide_raw[-600:]
                self._wide_unit = self._wide_unit[-600:]
            for idx_e, (_, t_w) in enumerate(self.v2_wide_templates):
                if not self._wide_encoded[idx_e]:
                    self._wide_encoded[idx_e] = encode_template(t_w)
            payload = [{"id": iid, "t": enc} for iid, enc in zip(self._wide_ids, self._wide_encoded)]
            with self.store.db:
                self.store.set(WIDE_TEMPLATES_V2_KEY, json.dumps(payload, separators=(",", ":")))
            self._synced_store_icon_ver = getattr(self.store, "icon_template_version", None)
        return True, "learned"

    def _identify_wide(self, bgr_patch: np.ndarray) -> MatchResult:
        if self._wide_unit is None or not self._wide_ids:
            return MatchResult(None, 0.0, 0.0, "uncertain", True)
        tmpl = extract_wide_template(bgr_patch)
        q_raw, q_unit = _preprocess_wide_template(tmpl)
        nccs = self._wide_unit @ q_unit
        scores_by_id: dict[str, float] = {}
        for gi in np.where(nccs >= 0.72)[0]:
            idx = int(gi)
            ncc = float(nccs[idx])
            if not np.isfinite(ncc):
                continue
            cdiff = _exposure_chroma_diff(q_raw, self._wide_raw[idx])
            if cdiff > MAX_COLOR_DIFF:
                continue
            combined = ncc - max(0.0, cdiff - 8.0) * 0.008
            iid = self._wide_ids[idx]
            if iid not in scores_by_id or combined > scores_by_id[iid]:
                scores_by_id[iid] = combined
        if scores_by_id:
            ranked = sorted(scores_by_id.items(), key=lambda kv: kv[1], reverse=True)
            top_id, top_score = ranked[0]
            second_score = ranked[1][1] if len(ranked) > 1 else 0.0
            margin = top_score - second_score
            if top_score >= MIN_NCC and margin >= MIN_MARGIN:
                return MatchResult(top_id, round(top_score, 4), round(margin, 4), "v2_wide_template", False)
        return MatchResult(None, 0.0, 0.0, "uncertain", True)

    def learn_template(self, item_id: str, bgr_patch: np.ndarray, *, persist: bool = False) -> tuple[bool, str]:
        """Register a unique, non-conflicting masked template and return (learned_new, status_reason)."""
        self._sync_from_store_if_stale()
        if self.store is not None and self.active and item_id not in self.active:
            return False, "invalid_item"
        if is_wide_patch(bgr_patch):
            return self._learn_wide_template(item_id, bgr_patch, persist=persist)
        patch = normalize_slot(bgr_patch)
        green = patch[10:70, 10:70, 1]
        if float(np.std(green)) < 4.0 or int(green.max()) - int(green.min()) < 18:
            return False, "low_contrast"

        # Never learn a template that conflicts with a confirmed manual 75-byte icon.
        sig_arr = legacy_signature_75_array(patch)
        sig_bytes = sig_arr.tobytes()
        manual_hits = self._match_legacy_indexed(
            sig_arr, sig_bytes, self._conf_keys, self._conf_ids, self._conf_mat, is_hover=True,
        )
        if manual_hits and manual_hits != {item_id}:
            return False, "conflict_manual"

        tmpl = extract_template(patch)
        q_raw, q_unit = _preprocess_template(tmpl)
        if self._v2_unit is not None and len(self._v2_ids) > 0:
            nccs = self._v2_unit @ q_unit
            for idx in np.where(nccs >= 0.90)[0]:
                gi = int(idx)
                cdiff = _exposure_chroma_diff(q_raw, self._v2_raw[gi])
                existing_id = self._v2_ids[gi]
                if existing_id != item_id and cdiff <= 14.0:
                    return False, "conflict_template"
                if existing_id == item_id and float(nccs[gi]) >= 0.94 and cdiff <= 10.0:
                    return False, "duplicate"

        enc_new = ""
        if persist:
            enc_new = encode_template(tmpl)
            if len(_ENCODED_TEMPLATE_CACHE) >= _MAX_DECODE_CACHE:
                _ENCODED_TEMPLATE_CACHE.pop(next(iter(_ENCODED_TEMPLATE_CACHE)))
            _ENCODED_TEMPLATE_CACHE[enc_new] = tmpl.copy()
            if len(_ENCODED_FEATURE_CACHE) >= _MAX_FEATURE_CACHE:
                _ENCODED_FEATURE_CACHE.pop(next(iter(_ENCODED_FEATURE_CACHE)))
            _ENCODED_FEATURE_CACHE[enc_new] = (q_raw.copy(), q_unit.copy())

        old_n = len(self.v2_templates)
        new_n = old_n + 1
        self.v2_templates.append((item_id, tmpl))
        self._v2_ids.append(item_id)
        self._v2_encoded.append(enc_new)
        if (
            self._v2_raw_buf is None
            or self._v2_unit_buf is None
            or self._v2_raw_buf.shape[0] < new_n
        ):
            new_cap = max(64, new_n + 64)
            r_buf = np.empty((new_cap, _MASK_PIXEL_COUNT, 3), dtype=np.float32)
            u_buf = np.empty((new_cap, _FUSED_DIM), dtype=np.float32)
            if old_n > 0 and self._v2_raw is not None and self._v2_unit is not None:
                r_buf[:old_n] = self._v2_raw
                u_buf[:old_n] = self._v2_unit
            self._v2_raw_buf = r_buf
            self._v2_unit_buf = u_buf
        self._v2_raw_buf[old_n] = q_raw
        self._v2_unit_buf[old_n] = q_unit
        self._v2_raw = self._v2_raw_buf[:new_n]
        self._v2_unit = self._v2_unit_buf[:new_n]
        self.version += 1

        if persist and self.store is not None:
            if len(self.v2_templates) > 1500:
                self.v2_templates = self.v2_templates[-1500:]
                self._v2_ids = self._v2_ids[-1500:]
                self._v2_encoded = self._v2_encoded[-1500:]
                self._v2_raw_buf[:1500] = self._v2_raw[-1500:]
                self._v2_unit_buf[:1500] = self._v2_unit[-1500:]
                self._v2_raw = self._v2_raw_buf[:1500]
                self._v2_unit = self._v2_unit_buf[:1500]
            for idx_e, (_, t_v2) in enumerate(self.v2_templates):
                if not self._v2_encoded[idx_e]:
                    self._v2_encoded[idx_e] = encode_template(t_v2)
            payload = [{"id": iid, "t": enc} for iid, enc in zip(self._v2_ids, self._v2_encoded)]
            with self.store.db:
                self.store.set(TEMPLATES_V2_KEY, json.dumps(payload, separators=(",", ":")))
            self._synced_store_icon_ver = getattr(self.store, "icon_template_version", None)
        return True, "learned"

    def add_template(self, item_id: str, bgr_patch: np.ndarray, *, persist: bool = False) -> bool:
        """Backward-compatible wrapper returning True when learned or already present for the same ID."""
        learned, status = self.learn_template(item_id, bgr_patch, persist=persist)
        return learned or status == "duplicate"

    def _match_legacy_indexed(self, sig_arr: np.ndarray, sig_bytes: bytes,
                              keys: list[bytes], ids: list[str], mat: np.ndarray | None,
                              *, is_hover: bool = False, reverse_hover: bool = False) -> set[str]:
        if mat is None:
            return set()
        hits: set[str] = set()
        q16 = sig_arr.astype(np.int16)
        l1 = np.abs(mat - q16).sum(axis=1)
        for idx in np.where(l1 <= LEGACY_MATCH)[0]:
            hits.add(ids[int(idx)])
        if is_hover or reverse_hover:
            # Fast tint-removed prefilter before exact same_art check.
            for idx in np.where((l1 > LEGACY_MATCH) & (l1 <= 260))[0]:
                k = keys[int(idx)]
                if (is_hover and same_art(sig_bytes, k)) or (reverse_hover and same_art(k, sig_bytes)):
                    hits.add(ids[int(idx)])
        return hits

    def _score_v2_query(
        self,
        q_raw: np.ndarray,
        nccs: np.ndarray,
        *,
        is_hover: bool = False,
        scores_by_id: dict[str, float] | None = None,
        shift_penalty: float = 0.0,
    ) -> dict[str, float]:
        out = scores_by_id if scores_by_id is not None else {}
        hit_indices = np.where(nccs >= 0.72)[0]
        if hit_indices.size > self.top_k:
            part = np.argpartition(nccs[hit_indices], -self.top_k)[-self.top_k:]
            hit_indices = hit_indices[part]
        for gi_np in hit_indices:
            gi = int(gi_np)
            ncc = float(nccs[gi])
            if not np.isfinite(ncc):
                continue
            cdiff = _exposure_chroma_diff(q_raw, self._v2_raw[gi], is_hover=is_hover)
            if cdiff > MAX_COLOR_DIFF:
                continue
            combined = ncc - max(0.0, cdiff - 8.0) * 0.008 - shift_penalty
            iid = self._v2_ids[gi]
            if iid not in out or combined > out[iid]:
                out[iid] = combined
        return out

    def identify(self, bgr_patch: np.ndarray, *, is_hover: bool = False,
                 sig75_arr: np.ndarray | None = None) -> MatchResult:
        """Hybrid identification with exposure-invariant chroma verification & sub-slot shift recovery:
          0. Wide 2:1 weapon slots -> dedicated masked 72x36 NCC weapon template library.
          1. Confirmed manual 75-byte overrides (highest authority).
          2. Full-library BLAS masked NCC + achromatic exposure/chroma verification, with batched
             +-2..4px alignment recovery when unshifted similarity is below confident match.
          3. Fallback to legacy 75-byte tooltip memory & optional local reference hints.
        """
        self._sync_from_store_if_stale()
        if is_wide_patch(bgr_patch):
            return self._identify_wide(bgr_patch)
        patch = normalize_slot(bgr_patch)
        if sig75_arr is None:
            sig75_arr = legacy_signature_75_array(patch)
        sig75 = sig75_arr.tobytes()

        # 0. Confirmed manual 75-byte icons always have highest authority.
        direct = self._match_legacy_indexed(
            sig75_arr, sig75, self._conf_keys, self._conf_ids, self._conf_mat, is_hover=is_hover,
        )
        if direct:
            if len(direct) == 1:
                return MatchResult(next(iter(direct)), 1.0, 1.0, "legacy_confirmed", False)
            return MatchResult(None, 0.0, 0.0, "uncertain", True)

        # 1 + 2. Full-library BLAS SGEMV + exposure/chroma verification (+ sub-slot shift recovery).
        if self._v2_unit is not None and self._v2_raw is not None and len(self._v2_ids) > 0:
            query_tmpl = cv2.resize(patch, (TEMPLATE_SIZE, TEMPLATE_SIZE), interpolation=cv2.INTER_AREA)
            q_raw, q_unit = _preprocess_template(query_tmpl)
            nccs = self._v2_unit @ q_unit
            scores_by_id = self._score_v2_query(q_raw, nccs, is_hover=is_hover)

            best_unshifted = max(scores_by_id.values(), default=0.0)
            if best_unshifted < 0.88:
                shifted_tmpls = _batch_shifted_36_single(patch)
                s_raws, s_units = extract_fused_template_features_batch(shifted_tmpls, _MASK_36_BOOL)
                # Single BLAS SGEMM across all shifted candidates: (N, D) @ (D, K)
                s_nccs = self._v2_unit @ s_units.T
                best_per_shift = np.max(s_nccs, axis=0)
                for k_idx in np.where(best_per_shift >= max(MIN_NCC, 0.83))[0]:
                    ki = int(k_idx)
                    self._score_v2_query(
                        s_raws[ki],
                        s_nccs[:, ki],
                        is_hover=is_hover,
                        scores_by_id=scores_by_id,
                        shift_penalty=0.010,
                    )

            if scores_by_id:
                ranked = sorted(scores_by_id.items(), key=lambda kv: kv[1], reverse=True)
                top_id, top_score = ranked[0]
                second_score = ranked[1][1] if len(ranked) > 1 else 0.0
                margin = top_score - second_score
                if top_score >= MIN_NCC and margin >= MIN_MARGIN:
                    return MatchResult(top_id, round(top_score, 4), round(margin, 4), "v2_template", False)

        # 3. Fallback to legacy 75-byte tooltip memory & optional local reference hints.
        tip_hits = self._match_legacy_indexed(
            sig75_arr, sig75, self._tip_keys, self._tip_ids, self._tip_mat,
            is_hover=not is_hover, reverse_hover=True,
        )
        ref_hits = self._match_legacy_indexed(
            sig75_arr, sig75, self._ref_keys, self._ref_ids, self._ref_mat, is_hover=is_hover,
        )
        combined_hits = tip_hits | ref_hits
        if len(combined_hits) == 1 and "" not in combined_hits:
            hit_id = next(iter(combined_hits))
            src = "legacy_tooltip" if hit_id in tip_hits else "legacy_ref"
            return MatchResult(hit_id, 0.85, 0.15, src, False)

        return MatchResult(None, 0.0, 0.0, "uncertain", True)

    def identify_batch(
        self,
        bgr_patches: list[np.ndarray],
        *,
        is_hover_flags: list[bool] | None = None,
        grid_aligned: bool = False,
    ) -> list[MatchResult]:
        """Vectorized multi-slot identification across an entire chest/stash/bag frame (~20-40x faster).

        Produces identical MatchResults to per-slot `identify(...)` while coalescing all 80->36
        resizes, fused feature extractions, and library BLAS SGEMMs across every slot at once.
        """
        total = len(bgr_patches)
        if total == 0:
            return []
        self._sync_from_store_if_stale()
        flags = is_hover_flags if (is_hover_flags is not None and len(is_hover_flags) == total) else [False] * total
        results: list[MatchResult | None] = [None] * total

        sq_indices: list[int] = []
        sq_patches: list[np.ndarray] = []
        sq_sigs: list[tuple[np.ndarray, bytes]] = []
        for idx, patch_in in enumerate(bgr_patches):
            if is_wide_patch(patch_in):
                results[idx] = self._identify_wide(patch_in)
                continue
            p80 = normalize_slot(patch_in)
            sig_arr = legacy_signature_75_array(p80)
            sig_b = sig_arr.tobytes()
            direct = self._match_legacy_indexed(
                sig_arr, sig_b, self._conf_keys, self._conf_ids, self._conf_mat, is_hover=flags[idx]
            )
            if direct:
                if len(direct) == 1:
                    results[idx] = MatchResult(next(iter(direct)), 1.0, 1.0, "legacy_confirmed", False)
                else:
                    results[idx] = MatchResult(None, 0.0, 0.0, "uncertain", True)
                continue
            sq_indices.append(idx)
            sq_patches.append(p80)
            sq_sigs.append((sig_arr, sig_b))

        b_cnt = len(sq_indices)
        if b_cnt == 0:
            return [r if r is not None else MatchResult(None, 0.0, 0.0, "uncertain", True) for r in results]

        scores_per_slot: list[dict[str, float]] = [{} for _ in range(b_cnt)]
        if self._v2_unit is not None and self._v2_raw is not None and len(self._v2_ids) > 0:
            batch_80 = np.stack(sq_patches, axis=0)
            tmpls_36 = _batch_resize_80_to_36(batch_80)
            q_raws, q_units = extract_fused_template_features_batch(tmpls_36, _MASK_36_BOOL)
            all_nccs = self._v2_unit @ q_units.T  # (N, B)

            need_shift_slots: list[int] = []
            for bi in range(b_cnt):
                sc_map = self._score_v2_query(
                    q_raws[bi], all_nccs[:, bi], is_hover=flags[sq_indices[bi]], scores_by_id=scores_per_slot[bi]
                )
                if max(sc_map.values(), default=0.0) < 0.88:
                    need_shift_slots.append(bi)

            def _probe_shift_group(target_slots: list[int], offsets: tuple[tuple[int, int], ...], max_pad: int) -> None:
                if not target_slots or not offsets:
                    return
                k_sh = len(offsets)
                u_cnt = len(target_slots)
                sub_80 = batch_80[target_slots]
                padded = np.pad(sub_80, ((0, 0), (max_pad, max_pad), (max_pad, max_pad), (0, 0)), mode="edge")
                sh_80 = np.empty((u_cnt, k_sh, CANONICAL, CANONICAL, 3), dtype=np.float32)
                for ki, (dx, dy) in enumerate(offsets):
                    y0 = max_pad - dy
                    x0 = max_pad - dx
                    sh_80[:, ki] = padded[:, y0 : y0 + CANONICAL, x0 : x0 + CANONICAL]
                sh_36 = _batch_resize_80_to_36(sh_80.reshape(u_cnt * k_sh, CANONICAL, CANONICAL, 3))
                s_raws, s_units = extract_fused_template_features_batch(sh_36, _MASK_36_BOOL)
                s_nccs = self._v2_unit @ s_units.T  # (N, U*K)
                best_per_col = np.max(s_nccs, axis=0)
                thresh = max(MIN_NCC, 0.83)
                for col_idx in np.where(best_per_col >= thresh)[0]:
                    ci = int(col_idx)
                    ui = ci // k_sh
                    bi = target_slots[ui]
                    self._score_v2_query(
                        s_raws[ci],
                        s_nccs[:, ci],
                        is_hover=flags[sq_indices[bi]],
                        scores_by_id=scores_per_slot[bi],
                        shift_penalty=0.010,
                    )

            if need_shift_slots:
                if grid_aligned:
                    _probe_shift_group(need_shift_slots, _GRID_SHIFT_OFFSETS, 2)
                    still_unresolved = [
                        bi for bi in need_shift_slots if max(scores_per_slot[bi].values(), default=0.0) < 0.88
                    ]
                    if still_unresolved:
                        _probe_shift_group(still_unresolved, _GRID_EXTENDED_SHIFT_OFFSETS, 4)
                else:
                    _probe_shift_group(need_shift_slots, _SHIFT_OFFSETS, 4)

        for bi, orig_idx in enumerate(sq_indices):
            sc_map = scores_per_slot[bi]
            if sc_map:
                ranked = sorted(sc_map.items(), key=lambda kv: kv[1], reverse=True)
                top_id, top_score = ranked[0]
                second_score = ranked[1][1] if len(ranked) > 1 else 0.0
                margin = top_score - second_score
                if top_score >= MIN_NCC and margin >= MIN_MARGIN:
                    results[orig_idx] = MatchResult(top_id, round(top_score, 4), round(margin, 4), "v2_template", False)
                    continue

            sig_arr, sig_b = sq_sigs[bi]
            hov = flags[orig_idx]
            tip_hits = self._match_legacy_indexed(
                sig_arr, sig_b, self._tip_keys, self._tip_ids, self._tip_mat, is_hover=not hov, reverse_hover=True
            )
            ref_hits = self._match_legacy_indexed(
                sig_arr, sig_b, self._ref_keys, self._ref_ids, self._ref_mat, is_hover=hov
            )
            combined_hits = tip_hits | ref_hits
            if len(combined_hits) == 1 and "" not in combined_hits:
                hit_id = next(iter(combined_hits))
                src = "legacy_tooltip" if hit_id in tip_hits else "legacy_ref"
                results[orig_idx] = MatchResult(hit_id, 0.85, 0.15, src, False)
            else:
                results[orig_idx] = MatchResult(None, 0.0, 0.0, "uncertain", True)

        return [r if r is not None else MatchResult(None, 0.0, 0.0, "uncertain", True) for r in results]
