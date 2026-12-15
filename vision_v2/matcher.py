"""RatEye-inspired masked icon template matcher with 75-byte legacy DB compatibility."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
from statistics import median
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
    # Top-right badge (quest !, padlock, X)
    mask[:int(round(size * 29 / 80)), int(round(size * 51 / 80)):] = 0
    # Bottom-right digits, capacity 4-square, ammo circle
    mask[int(round(size * 54 / 80)):, int(round(size * 38 / 80)):] = 0
    # Bottom-left durability bar
    mask[int(round(size * 62 / 80)):, :int(round(size * 26 / 80))] = 0
    return mask


_MASK_80 = build_icon_mask(CANONICAL)
_MASK_36 = build_icon_mask(TEMPLATE_SIZE)
_MASK_36_BOOL = _MASK_36 > 0


def normalize_slot(bgr_patch: np.ndarray) -> np.ndarray:
    """Resize any detected slot patch to canonical 80x80 BGR."""
    if bgr_patch.shape[0] == CANONICAL and bgr_patch.shape[1] == CANONICAL:
        return bgr_patch
    interp = cv2.INTER_AREA if bgr_patch.shape[0] > CANONICAL else cv2.INTER_LINEAR
    return cv2.resize(bgr_patch, (CANONICAL, CANONICAL), interpolation=interp)


def legacy_signature_75(bgr_patch: np.ndarray) -> bytes:
    """Compute the EXACT 75-byte quantized RGB signature compatible with slot_scan.signature()."""
    patch = normalize_slot(bgr_patch)
    # Exact sampling grid from slot_scan.py: dy in (16,24,32,40,48), dx in (15,25,35,45,55)
    # j in (1,3,5,7), i in (2,4,6,8), RGB order, sum // 64.
    out = bytearray(75)
    idx = 0
    for dy in range(16, 56, 8):
        ys = (dy + 1, dy + 3, dy + 5, dy + 7)
        for dx in range(15, 65, 10):
            xs = (dx + 2, dx + 4, dx + 6, dx + 8)
            block = patch[np.ix_(ys, xs)]  # (4, 4, 3) BGR
            out[idx] = int(block[:, :, 2].sum()) // 64      # R
            out[idx + 1] = int(block[:, :, 1].sum()) // 64  # G
            out[idx + 2] = int(block[:, :, 0].sum()) // 64  # B
            idx += 3
    return bytes(out)


def extract_template(bgr_patch: np.ndarray) -> np.ndarray:
    """Extract a compact 36x36 BGR template for masked NCC matching."""
    patch = normalize_slot(bgr_patch)
    return cv2.resize(patch, (TEMPLATE_SIZE, TEMPLATE_SIZE), interpolation=cv2.INTER_AREA)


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
    """Return (masked_ncc, tint_adjusted_color_diff) on the unmasked item art region.

    Combining illumination-invariant masked NCC (TM_CCOEFF_NORMED) with
    tint-adjusted Lab/BGR chroma agreement distinguishes items that have
    similar silhouettes but different colors (e.g. colored powders or bottles),
    while remaining invariant to hover-border brightening!
    """
    res = cv2.matchTemplate(query_tmpl, ref_tmpl, cv2.TM_CCOEFF_NORMED, mask=_MASK_36)
    ncc = float(res[0, 0])
    if not np.isfinite(ncc):
        ncc = -1.0
    # Subtract per-channel median brightness delta (same idea as tooltip_icons.same_art)
    # so hover highlight glow does not penalize color agreement.
    q_px = query_tmpl[_MASK_36_BOOL].astype(np.float32)
    r_px = ref_tmpl[_MASK_36_BOOL].astype(np.float32)
    delta = q_px - r_px
    tint = np.median(delta, axis=0)
    # Reject huge opposite color shifts (e.g. hover glow only shifts mildly ~0..28).
    color_diff = float(np.mean(np.abs(delta - tint)))
    tint_mag = float(np.max(np.abs(tint)))
    if tint_mag > 38.0:
        color_diff += (tint_mag - 38.0) * 0.5
    return ncc, color_diff


class IconLibrary:
    """Hybrid library combining v2 masked templates with existing 75-byte legacy icon stores."""

    def __init__(self, store=None, references: dict[bytes, str] | None = None):
        self.store = store
        self.active: set[str] = set()
        self.v2_templates: list[tuple[str, np.ndarray]] = []
        self.legacy_confirmed: dict[bytes, str] = {}
        self.legacy_tooltips: dict[bytes, str] = {}
        self.legacy_refs: dict[bytes, str] = dict(references or {})
        if store is not None:
            self.reload()

    def reload(self) -> None:
        if self.store is None:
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

    def add_template(self, item_id: str, bgr_patch: np.ndarray, *, persist: bool = False) -> bool:
        """Register a high-confidence template. Never overwrites conflicting manual IDs."""
        if self.store is not None and self.active and item_id not in self.active:
            return False
        tmpl = extract_template(bgr_patch)
        # Reject near-duplicate or conflicting templates already mapped to another ID.
        for existing_id, existing_tmpl in self.v2_templates:
            ncc, cdiff = masked_similarity(tmpl, existing_tmpl)
            if ncc >= 0.94 and cdiff <= 10.0:
                if existing_id != item_id:
                    return False
                return True  # Already learned
        self.v2_templates.append((item_id, tmpl))
        if persist and self.store is not None:
            payload = [{"id": iid, "t": encode_template(t)} for iid, t in self.v2_templates[:1500]]
            with self.store.db:
                self.store.set(TEMPLATES_V2_KEY, json.dumps(payload, separators=(",", ":")))
        return True

    def identify(self, bgr_patch: np.ndarray, *, is_hover: bool = False) -> MatchResult:
        """Identify one slot patch using masked v2 templates first, then 75-byte legacy records."""
        sig75 = legacy_signature_75(bgr_patch)
        query_tmpl = extract_template(bgr_patch)

        # 1. Direct confirmed manual 75-byte icons always have highest authority.
        direct = self._match_legacy_dict(sig75, self.legacy_confirmed, is_hover=is_hover)
        if direct:
            if len(direct) == 1:
                return MatchResult(next(iter(direct)), 1.0, 1.0, "legacy_confirmed", False)
            return MatchResult(None, 0.0, 0.0, "uncertain", True)

        # 2. Masked OpenCV template matching (illumination- & badge-invariant).
        if self.v2_templates:
            scores_by_id: dict[str, float] = {}
            for item_id, ref_tmpl in self.v2_templates:
                ncc, cdiff = masked_similarity(query_tmpl, ref_tmpl)
                if cdiff > MAX_COLOR_DIFF:
                    continue
                # Combine NCC and mild color penalty into a bounded [0, 1] confidence score.
                combined = ncc - max(0.0, cdiff - 8.0) * 0.008
                if item_id not in scores_by_id or combined > scores_by_id[item_id]:
                    scores_by_id[item_id] = combined
            if scores_by_id:
                ranked = sorted(scores_by_id.items(), key=lambda kv: kv[1], reverse=True)
                top_id, top_score = ranked[0]
                second_score = ranked[1][1] if len(ranked) > 1 else 0.0
                margin = top_score - second_score
                if top_score >= MIN_NCC and margin >= MIN_MARGIN:
                    return MatchResult(top_id, round(top_score, 4), round(margin, 4), "v2_template", False)

        # 3. Fallback to legacy 75-byte tooltip memory & optional local reference hints.
        tip_hits = self._match_legacy_dict(sig75, self.legacy_tooltips, is_hover=not is_hover, reverse_hover=True)
        ref_hits = self._match_legacy_dict(sig75, self.legacy_refs, is_hover=is_hover)
        combined_hits = tip_hits | ref_hits
        if len(combined_hits) == 1 and "" not in combined_hits:
            hit_id = next(iter(combined_hits))
            src = "legacy_tooltip" if hit_id in tip_hits else "legacy_ref"
            return MatchResult(hit_id, 0.85, 0.15, src, False)

        return MatchResult(None, 0.0, 0.0, "uncertain", True)

    def _match_legacy_dict(self, sig: bytes, mapping: dict[bytes, str], *,
                           is_hover: bool = False, reverse_hover: bool = False) -> set[str]:
        hits: set[str] = set()
        for k, v in mapping.items():
            if self.active and v and v not in self.active:
                continue
            l1 = sum(abs(a - b) for a, b in zip(sig, k))
            if l1 <= LEGACY_MATCH:
                hits.add(v)
            elif is_hover and same_art(sig, k):
                hits.add(v)
            elif reverse_hover and same_art(k, sig):
                hits.add(v)
        return hits
