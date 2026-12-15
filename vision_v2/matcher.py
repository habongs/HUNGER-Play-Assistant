"""Two-stage hybrid icon matcher: Stage 1 fast 75-byte candidate search -> Stage 2 masked OpenCV/NumPy NCC."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import zlib

import cv2
import numpy as np

from slot_scan import ICONS as LEGACY_ICONS_KEY, MATCH as LEGACY_MATCH, decode_icons
from tooltip_icons import TOOLTIPS as LEGACY_TOOLTIPS_KEY, same_art


TEMPLATES_V2_KEY = "vision_v2.templates.v1"
CANONICAL = 80
TEMPLATE_SIZE = 36
MIN_NCC = 0.84
MIN_MARGIN = 0.045
MAX_COLOR_DIFF = 19.0
HYBRID_TOP_K = 12


@dataclass(frozen=True)
class MatchResult:
    item_id: str | None
    score: float
    margin: float
    source: str  # "v2_template" | "legacy_confirmed" | "legacy_tooltip" | "legacy_ref" | "uncertain"
    uncertain: bool


def build_icon_mask(size: int = CANONICAL) -> np.ndarray:
    """Binary uint8 mask (255 = item art, 0 = excluded UI overlay regions).

    Excludes:
      - Outer 10px border / rarity & hover highlight glow
      - Top-right badge corner (quest '!', lock, 'X', equip tag)
      - Bottom-right quantity / capacity / ammo counter corner
      - Bottom-left armor durability bar
    """
    mask = np.zeros((size, size), dtype=np.uint8)
    m = max(4, int(round(size * 10 / 80)))
    mask[m:size - m, m:size - m] = 255
    mask[:int(round(size * 29 / 80)), int(round(size * 51 / 80)):] = 0
    mask[int(round(size * 54 / 80)):, int(round(size * 38 / 80)):] = 0
    mask[int(round(size * 62 / 80)):, :int(round(size * 26 / 80))] = 0
    return mask


_MASK_80 = build_icon_mask(CANONICAL)
_MASK_36 = build_icon_mask(TEMPLATE_SIZE)
_MASK_36_BOOL = _MASK_36 > 0
_MASK_PIXEL_COUNT = int(np.sum(_MASK_36_BOOL))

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
    """Precompute masked raw float32 pixels (M, 3) and zero-mean unit-norm vector (3*M,)."""
    raw = tmpl[_MASK_36_BOOL].astype(np.float32)
    zm = raw - raw.mean(axis=0, keepdims=True)
    flat = zm.ravel()
    norm = float(np.linalg.norm(flat))
    unit = flat / norm if norm > 1e-6 else np.zeros_like(flat)
    return raw, unit


def encode_template(tmpl: np.ndarray) -> str:
    """Serialize a 36x36 BGR template compactly for SQLite settings JSON."""
    raw = zlib.compress(tmpl.astype(np.uint8).tobytes(), level=6)
    return base64.b64encode(raw).decode("ascii")


def decode_template(text: str) -> np.ndarray | None:
    try:
        raw = zlib.decompress(base64.b64decode(text.encode("ascii")))
        if len(raw) != TEMPLATE_SIZE * TEMPLATE_SIZE * 3:
            return None
        return np.frombuffer(raw, dtype=np.uint8).reshape((TEMPLATE_SIZE, TEMPLATE_SIZE, 3)).copy()
    except Exception:
        return None


def masked_similarity(query_tmpl: np.ndarray, ref_tmpl: np.ndarray) -> tuple[float, float]:
    """Return (masked_ncc, tint_adjusted_color_diff) on the unmasked item art region."""
    q_raw, q_unit = _preprocess_template(query_tmpl)
    r_raw, r_unit = _preprocess_template(ref_tmpl)
    ncc = float(np.dot(q_unit, r_unit))
    if not np.isfinite(ncc):
        ncc = -1.0
    delta = q_raw - r_raw
    tint = np.median(delta, axis=0)
    color_diff = float(np.mean(np.abs(delta - tint)))
    tint_mag = float(np.max(np.abs(tint)))
    if tint_mag > 38.0:
        color_diff += (tint_mag - 38.0) * 0.5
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
        self.legacy_confirmed: dict[bytes, str] = {}
        self.legacy_tooltips: dict[bytes, str] = {}
        self.legacy_refs: dict[bytes, str] = dict(references or {})

        # Precomputed vectorized indices for < 1 ms/slot hybrid matching.
        self._v2_ids: list[str] = []
        self._v2_sig_25x3: np.ndarray | None = None   # (N, 25, 3) int16 for Stage-1 trimmed L1
        self._v2_unit: np.ndarray | None = None       # (N, 3*M) float32 for Stage-2 BLAS NCC
        self._v2_raw: np.ndarray | None = None        # (N, M, 3) float32 for Stage-2 chroma check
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
            self._v2_sig_25x3 = self._v2_unit = self._v2_raw = None
            return

        n = len(self.v2_templates)
        self._v2_ids = [iid for iid, _ in self.v2_templates]
        sig_arr = np.empty((n, 25, 3), dtype=np.int16)
        raw_arr = np.empty((n, _MASK_PIXEL_COUNT, 3), dtype=np.float32)
        unit_arr = np.empty((n, _MASK_PIXEL_COUNT * 3), dtype=np.float32)
        for i, (_, tmpl) in enumerate(self.v2_templates):
            sig_arr[i] = _sig75_from_template(tmpl).reshape(25, 3)
            raw, unit = _preprocess_template(tmpl)
            raw_arr[i] = raw
            unit_arr[i] = unit
        self._v2_sig_25x3 = sig_arr
        self._v2_raw = raw_arr
        self._v2_unit = unit_arr

    def reload(self) -> None:
        if self.store is None:
            self._rebuild_index()
            return
        self.active = {r[0] for r in self.store.db.execute("SELECT id FROM items WHERE active=1")}
        self.legacy_confirmed = {
            k: v for k, v in decode_icons(self.store.get(LEGACY_ICONS_KEY, "{}")).items()
            if v in self.active
        }
        self.legacy_tooltips = {
            k: v for k, v in decode_icons(self.store.get(LEGACY_TOOLTIPS_KEY, "{}")).items()
            if not v or v in self.active
        }
        self.v2_templates = []
        try:
            raw = json.loads(self.store.get(TEMPLATES_V2_KEY, "[]"))
            if isinstance(raw, list):
                for entry in raw:
                    if isinstance(entry, dict) and entry.get("id") in self.active:
                        tmpl = decode_template(entry.get("t", ""))
                        if tmpl is not None:
                            self.v2_templates.append((entry["id"], tmpl))
        except (ValueError, TypeError):
            self.v2_templates = []
        self._rebuild_index()

    def learn_template(self, item_id: str, bgr_patch: np.ndarray, *, persist: bool = False) -> tuple[bool, str]:
        """Register a unique, non-conflicting masked template and return (learned_new, status_reason).

        Status reasons:
          - 'learned': newly added (and persisted when persist=True)
          - 'duplicate': visually identical template already learned for the same item_id (not duplicated)
          - 'conflict_manual': conflicts with a confirmed manual 75-byte icon in slot.icons.v1
          - 'conflict_template': visually collides with an existing v2 template of a different item_id
          - 'low_contrast': flat/dim patch unsuitable for visual template learning
          - 'invalid_item': item_id is not active in local DB
        """
        if self.store is not None and self.active and item_id not in self.active:
            return False, "invalid_item"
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
            # Check conflict with another item at a slightly stricter safety margin (NCC >= 0.90, cdiff <= 14).
            for idx in np.where(nccs >= 0.90)[0]:
                gi = int(idx)
                delta = q_raw - self._v2_raw[gi]
                tint = np.median(delta, axis=0)
                cdiff = float(np.mean(np.abs(delta - tint)))
                existing_id = self._v2_ids[gi]
                if existing_id != item_id and cdiff <= 14.0:
                    return False, "conflict_template"
                if existing_id == item_id and float(nccs[gi]) >= 0.94 and cdiff <= 10.0:
                    return False, "duplicate"

        self.v2_templates.append((item_id, tmpl))
        self._rebuild_index()
        if persist and self.store is not None:
            payload = [{"id": iid, "t": encode_template(t)} for iid, t in self.v2_templates[:1500]]
            with self.store.db:
                self.store.set(TEMPLATES_V2_KEY, json.dumps(payload, separators=(",", ":")))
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

    def identify(self, bgr_patch: np.ndarray, *, is_hover: bool = False,
                 sig75_arr: np.ndarray | None = None) -> MatchResult:
        """Two-stage hybrid identification:
          1. Confirmed manual 75-byte overrides (highest authority).
          2. Stage-1 vectorized trimmed-75-byte candidate screening -> Stage-2 masked NCC + chroma check.
          3. Fallback to legacy 75-byte tooltip memory & optional local reference hints.
        """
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

        # 1 + 2. Hybrid 75-byte candidate filter -> Masked OpenCV/NumPy NCC precision verifier.
        if self._v2_unit is not None and self._v2_sig_25x3 is not None:
            n = len(self._v2_ids)
            if n <= self.top_k:
                cand_idx = np.arange(n, dtype=np.intp)
            else:
                # Stage 1: Vectorized 75-byte tint-adjusted trimmed L1 (drops 5 worst of 25 cells
                # so quest '!' / partial badge occlusion / hover glow never evict the true match).
                q_25x3 = sig75_arr.astype(np.int16).reshape(1, 25, 3)
                delta = q_25x3 - self._v2_sig_25x3
                # Fast median across the 25 cells (index 12 after partition) per channel.
                tint = np.partition(delta, 12, axis=1)[:, 12:13, :]
                cell_err = np.abs(delta - tint).sum(axis=2)  # (N, 25)
                trimmed = np.partition(cell_err, 19, axis=1)[:, :20].sum(axis=1)
                cand_idx = np.argpartition(trimmed, self.top_k - 1)[:self.top_k]

            # Stage 2: Exact masked NCC (single BLAS matvec) + tint-adjusted color residual.
            query_tmpl = cv2.resize(patch, (TEMPLATE_SIZE, TEMPLATE_SIZE), interpolation=cv2.INTER_AREA)
            q_raw, q_unit = _preprocess_template(query_tmpl)
            nccs = self._v2_unit[cand_idx] @ q_unit

            scores_by_id: dict[str, float] = {}
            for local_i, ncc_val in enumerate(nccs):
                ncc = float(ncc_val)
                if not np.isfinite(ncc) or ncc < 0.72:
                    continue
                gi = int(cand_idx[local_i])
                delta_c = q_raw - self._v2_raw[gi]
                tint_c = np.median(delta_c, axis=0)
                cdiff = float(np.mean(np.abs(delta_c - tint_c)))
                tint_mag = float(np.max(np.abs(tint_c)))
                if tint_mag > 38.0:
                    cdiff += (tint_mag - 38.0) * 0.5
                if cdiff > MAX_COLOR_DIFF:
                    continue
                combined = ncc - max(0.0, cdiff - 8.0) * 0.008
                iid = self._v2_ids[gi]
                if iid not in scores_by_id or combined > scores_by_id[iid]:
                    scores_by_id[iid] = combined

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
