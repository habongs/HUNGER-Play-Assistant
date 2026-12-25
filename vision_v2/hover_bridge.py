"""OpenCV v0.6.1 hover worker bridge compatible with hover.Session.

Works identically for BOTH live desktop hover (`path=None`) and saved image tests:
  - Reuses the single foreground-checked capture from HoverOCR (ZERO extra screen captures)
  - Transfers only the 80x80 slot patch (25 KB) in memory on legacy success
  - Transfers the already-captured hover region in memory when legacy fails ->
    runs scale-adaptive OpenCV tooltip detection + warm in-memory Windows OCR (+ optional fallback)
  - Strictly read-only on personal inventory DB; zero screenshots written to disk
  - Preserves 10-second tooltip hold with icon + quantity-region (`QtySig`) change probing
  - Auto-learns unique non-conflicting masked OpenCV templates on confirmed exact matches
"""

from __future__ import annotations

from concurrent.futures import CancelledError
import ctypes
from ctypes import wintypes
import re
import sys
import threading
import time

import numpy as np

from core import vision_ops as cv2

from core.game_spec import GameSpec, get_active_game_spec
from core.icon_first import IconCandidate, decide_icon_first_hover
from core.inventory_mirror import SHARED_INVENTORY_MIRROR
from core.vision_rules import qty_crop_bounds
from core.win32_window import is_os_cursor_visible
from hover_ocr import HoverOCR, _probe_icon_same
from quest_auto_sync import capture_window_region_bgr_fast
from vision_v2.geometry import GridGeometry, estimate_grid_geometry, read_slot_quantity
from vision_v2.landmarks import analyze_layout
from vision_v2.matcher import IconLibrary, legacy_signature_75_array, normalize_slot
from vision_v2.ocr_adapter import HybridOCR
from vision_v2.tooltip import detect_tooltip, find_highlighted_slot


ENGINE_LEGACY = "legacy"
ENGINE_OPENCV = "opencv_v2"
ENGINE_OPENCV_ICON_FIRST = "opencv_icon_first"
ENGINE_KEY = "vision.engine.v1"

_QTY_RE = re.compile(r"(?:QTY\s*)?[x×]\s*([1-9][0-9]{0,3})\b", re.IGNORECASE)


def _slot_probe_sig75(bgr_patch: np.ndarray) -> bytes | None:
    """Compute exact 75-byte interior probe signature matching C# SlotSig for 80x80 and 164x80."""
    h, w = bgr_patch.shape[:2]
    if h != 80 or w not in (80, 164):
        return None
    if w == 80:
        return legacy_signature_75_array(bgr_patch).tobytes()
    out = bytearray(75)
    idx = 0
    for r in range(5):
        dy = 16 + r * 8
        for col in range(5):
            dx = 25 + col * 22
            sub = bgr_patch[dy + 1:dy + 8:2, dx + 2:dx + 9:2]
            for c in (2, 1, 0):
                out[idx] = int(sub[:, :, c].sum()) // 64
                idx += 1
    return bytes(out)


def _compute_qty_sig(bgr_patch: np.ndarray, *, spec: GameSpec | None = None) -> tuple[int, ...] | None:
    """Compute the bottom-right ink fingerprint from the active GameSpec's qty_region."""
    h, w = bgr_patch.shape[:2]
    if h < 24 or w < 24:
        return None
    qspec = (spec or get_active_game_spec()).vision.qty_region
    target_w, target_h, y0, y1, x0, x1 = qty_crop_bounds(w, h, qspec)
    if (w, h) != (target_w, target_h):
        interp = cv2.INTER_AREA if h > target_h else cv2.INTER_LINEAR
        patch = cv2.resize(bgr_patch, (target_w, target_h), interpolation=interp)
    else:
        patch = bgr_patch
    sub = patch[y0:y1, x0:x1]
    rh = (y1 - y0) // qspec.grid_rows
    cw = (x1 - x0) // qspec.grid_cols
    ink = (sub.min(axis=2) >= qspec.ink_min_channel).reshape(qspec.grid_rows, rh, qspec.grid_cols, cw).sum(axis=(1, 3))
    return tuple(int(v) for v in ink.ravel())


def _bag_summary_from_layout(bgr: np.ndarray, slot: tuple[int, int, int, int]) -> tuple[str, int | None, int | None, str]:
    """Build a read-only bag summary + counts + screen_type via landmark-anchored v2 restoration."""
    stype, _, grids, _, _ = analyze_layout(bgr, detect_tip=True, read_qty=True)
    bag_grids = [g for g in grids if g.region == "bag"]
    if not bag_grids:
        return "", None, None, stype
    cells = bag_grids[0].cells
    total_slots = len(cells)
    occupied = [c for c in cells if not c.blocked and not c.empty]
    occluded = [c for c in cells if c.blocked or c.occluded]
    occ_count = len(occluded)
    current = next(
        (c for c in occupied
         if slot is not None and len(slot) == 4
         and abs(c.x - slot[0]) <= 2 and abs(c.y - slot[1]) <= 2),
        None,
    )
    if occ_count and not current:
        return "", total_slots, occ_count, stype
    summary = "화면 가방 · 일부 가림" if occ_count else f"화면 가방 {len(occupied)}/{total_slots}칸"
    if current:
        if current.marker and current.number is not None:
            label = "용량" if current.marker == "capacity" else "기호"
            return f"{summary} · 현재 칸 {label} {current.number}", total_slots, occ_count, stype
        if current.qty is not None:
            return f"{summary} · 현재 칸 {current.qty}개", total_slots, occ_count, stype
        return f"{summary} · 현재 칸", total_slots, occ_count, stype
    return summary, total_slots, occ_count, stype


class WarmHoverBackend:
    """Reusable warm HoverOCR subprocess + cached IconLibrary across chest/bag open-close cycles."""

    def __init__(self, store=None):
        self.store = store
        self._library: IconLibrary | None = None
        self._lib_template_ver: int = -1
        self._item_meta: dict[str, tuple[str, str]] = {}
        self._meta_sig: tuple | None = None
        self._ocr_adapter: HybridOCR | None = None
        self._inner_lock = threading.Lock()
        self._inner: HoverOCR | None = None
        self._inner_cfg: tuple[bool, bool, bool] | None = None
        self._geom_cache: dict[tuple[int | None, tuple[int, int]], Any] = {}

    def get_library_and_meta(self) -> tuple[IconLibrary | None, dict[str, tuple[str, str]], HybridOCR]:
        if self.store is not None:
            cur_ver = int(getattr(self.store, "icon_template_version", 0))
            if self._library is None:
                self._library = IconLibrary(self.store)
                self._lib_template_ver = cur_ver
            elif self._lib_template_ver != cur_ver:
                self._library.reload()
                self._lib_template_ver = cur_ver

            meta_sig = (
                self.store.get("item_source_sha", ""),
                self.store.get("loc_hash", ""),
                len(self._library.active),
            )
            if self._meta_sig != meta_sig or not self._item_meta:
                meta: dict[str, tuple[str, str]] = {}
                for row in self.store.db.execute("SELECT id, ko, en, category FROM items WHERE active=1").fetchall():
                    meta[str(row["id"])] = (str(row["ko"] or row["en"]), str(row["category"] or ""))
                self._item_meta = meta
                self._meta_sig = meta_sig
        if self._ocr_adapter is None:
            self._ocr_adapter = HybridOCR(allow_fallback=True)
        return self._library, self._item_meta, self._ocr_adapter

    def checkout_inner(self, *, read_bag: bool, want_patch: bool, want_fallback_frame: bool) -> HoverOCR:
        cfg = (bool(read_bag), bool(want_patch), bool(want_fallback_frame))
        old: HoverOCR | None = None
        with self._inner_lock:
            if self._inner is not None and not self._inner._closed.is_set() and self._inner_cfg == cfg:
                return self._inner
            old, self._inner = self._inner, None
            self._inner = HoverOCR(
                read_bag=read_bag,
                want_patch=want_patch,
                want_fallback_frame=want_fallback_frame,
            )
            self._inner_cfg = cfg
            cur = self._inner
        if old is not None:
            old.close()
        return cur

    def release_inner(self, inner: HoverOCR, *, abort: bool) -> None:
        to_close: HoverOCR | None = None
        with self._inner_lock:
            if abort:
                if self._inner is inner:
                    self._inner = None
                    self._inner_cfg = None
                to_close = inner
        if to_close is not None:
            to_close.close()

    def shutdown(self) -> None:
        with self._inner_lock:
            old, self._inner, self._inner_cfg = self._inner, None, None
        if old is not None:
            old.close()


class OpenCVHoverWorker:
    """Selectable v0.6.1 hover worker: real-time OpenCV fallback + in-memory template learning."""

    can_probe = True
    can_learn_v2 = True
    selected_engine = ENGINE_OPENCV

    def __init__(
        self,
        store=None,
        *,
        read_bag: bool = False,
        spec: GameSpec | None = None,
        icon_first: bool = True,
        warm_backend: WarmHoverBackend | None = None,
    ):
        self.store = store
        self.read_bag = read_bag
        self.spec = spec or get_active_game_spec()
        self.icon_first = bool(icon_first and self.spec.vision.icon_first.enabled)
        self._warm_backend = warm_backend
        if warm_backend is not None:
            self._inner = warm_backend.checkout_inner(
                read_bag=read_bag, want_patch=True, want_fallback_frame=True,
            )
            self._library, self._item_meta, self._ocr = warm_backend.get_library_and_meta()
        else:
            self._inner = HoverOCR(read_bag=read_bag, want_patch=True, want_fallback_frame=True)
            # Load IconLibrary & lightweight item metadata on creator (Tk) thread for lock-free worker reads.
            self._library = IconLibrary(store) if store is not None else None
            self._item_meta: dict[str, tuple[str, str]] = {}
            if store is not None:
                for row in store.db.execute("SELECT id, ko, en, category FROM items WHERE active=1").fetchall():
                    self._item_meta[str(row["id"])] = (str(row["ko"] or row["en"]), str(row["category"] or ""))
            self._ocr = HybridOCR(allow_fallback=True)
        self._closed = threading.Event()
        self._op_lock = threading.Lock()
        self._local_geom_cache: dict[tuple[int | None, tuple[int, int]], Any] = {}
        self.last_reason = ""
        self.bag_note = ""
        self.alternative = ""
        self.stack_qty = None
        self.qty_sig = None
        self.probe_icon = None
        self.executed_engine = ENGINE_LEGACY
        self.icon_first_reason = ""
        self.icon_first_skipped_ocr = False
        self._icon_first_item_id: str | None = None
        self.ocr_ms = 0.0
        self.total_ms = 0.0
        self.match_confidence: float | None = None
        self.match_source = ""
        self.visual_match_id: str | None = None
        self.bag_total_slots: int | None = None
        self.bag_occluded_slots: int | None = None
        self.screen_type = "unknown"
        self.last_patch: np.ndarray | None = None
        self.no_highlight_near_cursor: bool = False

    def prepare(self) -> None:
        if self._closed.is_set():
            raise CancelledError()
        with self._op_lock:
            if self._closed.is_set():
                raise CancelledError()
            self._inner.prepare()

    def probe_slot(self, slot, icon, *, hwnd, point, path=None, qty_sig=None) -> bool | None:
        if self._closed.is_set():
            raise CancelledError()
        # Legacy single-slot probe expects 80x80 or 164x80; non-FHD scaled slots hold cleanly until exit/timeout.
        if slot[2] not in (80, 164) or slot[3] != 80:
            return True
        with self._op_lock:
            if self._closed.is_set():
                raise CancelledError()
            if (
                path is None
                and sys.platform == "win32"
                and isinstance(hwnd, int)
                and hwnd > 0
                and getattr(getattr(self._inner, "probe_slot", None), "__func__", None) is HoverOCR.probe_slot
            ):
                x, y, w, h = (int(v) for v in slot)
                px, py = int(point[0]), int(point[1])
                if not (x <= px < x + w and y <= py < y + h) or not self._cursor_still_near(point, None):
                    return None
                patch = capture_window_region_bgr_fast(
                    (x, y, w, h), expected_hwnd=hwnd, require_foreground=True
                )
                if patch is None or patch.shape[:2] != (h, w) or not self._cursor_still_near(point, None):
                    return None
                has_art = w in (80, 164) and isinstance(icon, (bytes, bytearray)) and len(icon) == 75
                if not has_art:
                    hl = self.spec.vision.highlight
                    if cv2.countNonZero(cv2.inRange(patch, hl.bgr_low, hl.bgr_high)) < 12:
                        return False
                else:
                    cur_icon = _slot_probe_sig75(patch)
                    if cur_icon is None or not _probe_icon_same(icon, cur_icon):
                        return False
                cur_q = _compute_qty_sig(patch, spec=self.spec)
                if qty_sig is not None and cur_q is not None and len(qty_sig) == 16 and len(cur_q) == 16:
                    diffs = [abs(a - b) for a, b in zip(qty_sig, cur_q)]
                    if sum(diffs) > 10 or max(diffs) > 5:
                        return False
                return True
            return self._inner.probe_slot(slot, icon, hwnd=hwnd, point=point, path=path, qty_sig=qty_sig)

    def _ocr_crop_warm(self, bgr_crop: np.ndarray, *, scale: int = 2, prefix_qty: bool = False) -> tuple[str, float]:
        """OCR an in-memory BGR crop via the warm PowerShell worker (zero disk writes)."""
        if bgr_crop.size == 0:
            return "", 0.0
        interp = cv2.INTER_LINEAR if (scale == 2 and not prefix_qty) else cv2.INTER_CUBIC
        up = cv2.resize(bgr_crop, (bgr_crop.shape[1] * scale, bgr_crop.shape[0] * scale),
                        interpolation=interp)
        if prefix_qty:
            # Add white canvas with bold 'QTY' baseline so isolated 'x17' is reliably read by Windows OCR.
            pad_w = 160
            canvas = np.full((max(up.shape[0], 48), up.shape[1] + pad_w, 3), 255, dtype=np.uint8)
            cv2.putText(canvas, "QTY", (78, 34), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2, cv2.LINE_AA)
            canvas[:up.shape[0], pad_w:pad_w + up.shape[1]] = up
            up = canvas
        else:
            bg = tuple(int(v) for v in np.median(bgr_crop[:3, :3].reshape(-1, 3), axis=0))
            up = cv2.copyMakeBorder(up, 10, 10, 20, 20, cv2.BORDER_CONSTANT, value=bg)
        if getattr(self._ocr, "native_available", False) and self._ocr._native is not None:
            t_nat = time.perf_counter()
            nat = self._ocr._native.recognize_bgr(up)
            ms_nat = round((time.perf_counter() - t_nat) * 1000.0, 2)
            if nat is not None and nat.text:
                return nat.text, ms_nat
        ok, enc = cv2.imencode(".png", up)
        if not ok:
            return "", 0.0
        lines, ms = self._inner.ocr_png_bytes(enc.tobytes())
        return " ".join(lines).strip(), ms

    def _ocr_single_char_tiled(self, bgr_crop: np.ndarray) -> tuple[str, float]:
        """Deterministic 5-tile rescue for 1-character Korean titles ('면', '되', '창', '홀').

        Windows OCR drops isolated single Hangul glyphs. Tiling the exact captured glyph
        5 times horizontally and accepting Hangul character C ONLY when >=4 tiled copies
        agree (or all 3 in a 3-char unanimous read) yields 1-char recognition with zero guessing.
        """
        if bgr_crop.size == 0 or bgr_crop.shape[0] < 10 or bgr_crop.shape[1] < 8:
            return "", 0.0
        bg_arr = np.median(bgr_crop[:3, :3].reshape(-1, 3), axis=0)
        bg = tuple(int(v) for v in bg_arr)
        bg_lum = float(np.max(bg_arr))
        ink = bgr_crop.max(axis=2) > max(110.0, bg_lum + 70.0)
        ys, xs = np.where(ink)
        if len(xs) < 12:
            return "", 0.0
        x0, x1 = int(xs.min()), int(xs.max())
        y0, y1 = int(ys.min()), int(ys.max())
        ink_w = x1 - x0 + 1
        ink_h = y1 - y0 + 1
        if not (5 <= ink_w <= 32 and 8 <= ink_h <= 36):
            return "", 0.0
        gx0 = max(0, x0 - 2)
        gx1 = min(bgr_crop.shape[1], x1 + 3)
        gy0 = max(0, y0 - 2)
        gy1 = min(bgr_crop.shape[0], y1 + 3)
        glyph = bgr_crop[gy0:gy1, gx0:gx1]
        total_ms = 0.0
        for gap_w, sc in ((2, 3), (0, 2)):
            if gap_w > 0:
                gap = np.full((glyph.shape[0], gap_w, 3), bg, dtype=np.uint8)
                tiled = np.hstack([glyph, gap, glyph, gap, glyph, gap, glyph, gap, glyph])
            else:
                tiled = np.hstack([glyph, glyph, glyph, glyph, glyph])
            up = cv2.resize(
                tiled,
                (tiled.shape[1] * sc, tiled.shape[0] * sc),
                interpolation=cv2.INTER_LINEAR,
            )
            up = cv2.copyMakeBorder(up, 12, 12, 24, 24, cv2.BORDER_CONSTANT, value=bg)
            ok, enc = cv2.imencode(".png", up)
            if not ok:
                continue
            lines, ms = self._inner.ocr_png_bytes(enc.tobytes())
            total_ms += ms
            text = " ".join(lines).strip()
            hangul = [c for c in text if 0xAC00 <= ord(c) <= 0xD7A3]
            if 3 <= len(hangul) <= 6:
                top_char = max(set(hangul), key=hangul.count)
                cnt = hangul.count(top_char)
                if cnt >= 4 or (len(hangul) == 3 and cnt == 3):
                    return top_char, round(total_ms, 2)
        return "", round(total_ms, 2)

    def _evaluate_match_confidence(self, patch: np.ndarray | None) -> None:
        self.match_confidence = None
        self.match_source = ""
        self.visual_match_id = None
        if patch is None or self._library is None:
            return
        res = self._library.identify(patch, is_hover=True)
        self.match_confidence = round(float(res.score), 4)
        self.match_source = res.source
        if res.item_id and not res.uncertain and float(res.score) >= 0.84:
            self.visual_match_id = res.item_id

    def _has_highlight_near_point(self, region_bgr: np.ndarray, local_pt: tuple[int, int]) -> bool:
        """Ultra-fast (< 0.3 ms) SIMD check for bright slot highlight border pixels near cursor."""
        h, w = region_bgr.shape[:2]
        px, py = int(local_pt[0]), int(local_pt[1])
        x0 = max(0, px - 260)
        x1 = min(w, px + 260)
        y0 = max(0, py - 140)
        y1 = min(h, py + 140)
        if x1 - x0 < 32 or y1 - y0 < 32:
            return False
        hl_spec = self.spec.vision.highlight
        sub = region_bgr[y0:y1, x0:x1]
        mask = cv2.inRange(sub, hl_spec.bgr_low, hl_spec.bgr_high)
        return cv2.countNonZero(mask) >= 24

    @staticmethod
    def _has_dark_tooltip_near_point(region_bgr: np.ndarray, local_pt: tuple[int, int]) -> bool:
        """Ultra-fast (< 0.3 ms) check for a dark tooltip header box + bright horizontal rule beside cursor."""
        h, w = region_bgr.shape[:2]
        px, py = int(local_pt[0]), int(local_pt[1])
        x0 = max(0, px - 420)
        x1 = min(w, px + 420)
        y0 = max(0, py - 320)
        y1 = min(h, py + 120)
        if x1 - x0 < 140 or y1 - y0 < 36:
            return False
        # Subsample horizontally by 4px for < 0.2ms scan across the cursor neighborhood
        sub_g = region_bgr[y0:y1, x0:x1:4, 1].astype(np.int16)
        if sub_g.shape[0] < 16 or sub_g.shape[1] < 32:
            return False
        rule = sub_g[:-10, :]
        bg = sub_g[10:, :]
        hit = (bg <= 38) & (rule >= 22) & (rule - bg >= 11)
        return bool(np.any(np.sum(hit, axis=1) >= 24))

    @staticmethod
    def _cursor_still_near(point: tuple[int, int], bounds: tuple[int, int, int, int] | None) -> bool:
        if sys.platform != "win32":
            return True
        if bounds is not None and not is_os_cursor_visible(bounds):
            return False
        pt = wintypes.POINT()
        if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return False
        return abs(int(pt.x) - int(point[0])) <= 6 and abs(int(pt.y) - int(point[1])) <= 6

    def try_icon_first_on_frame(
        self,
        region_bgr: np.ndarray,
        *,
        local_pt: tuple[int, int],
        region: tuple[int, int, int, int],
        bounds: tuple[int, int, int, int] | None = None,
        full_bgr: np.ndarray | None = None,
        geom: GridGeometry | None = None,
    ):
        """Fast Icon-First path: match highlighted slot icon in ~0.4 ms and skip OCR when safe."""
        if not self.icon_first or self._library is None:
            self.icon_first_reason = "disabled"
            return None
        rx, ry, _rw, _rh = region
        if geom is None:
            viewport_w = bounds[2] if (bounds and len(bounds) == 4 and bounds[2] > 0) else None
            geom = estimate_grid_geometry(region_bgr, viewport_width=viewport_w, spec=self.spec)
        slot_local = find_highlighted_slot(region_bgr, geom, point=local_pt, spec=self.spec)
        if slot_local is None:
            self.icon_first_reason = "no_highlighted_slot"
            return None

        sx, sy, sw, sh = slot_local
        is_sq = abs(sw - sh) <= max(2, int(round(sh * 0.05)))
        patch = region_bgr[sy:sy + sh, sx:sx + sw]
        if not is_sq:
            decision = decide_icon_first_hover(None, self.spec.vision.icon_first, slot_is_square=False)
            self.icon_first_reason = decision.reason
            return None

        norm_patch = normalize_slot(patch)
        res = self._library.identify(norm_patch, is_hover=True)
        meta = self._item_meta.get(res.item_id) if res.item_id else None
        item_name, item_cat = meta if meta is not None else ("", "")
        candidate = IconCandidate(
            item_id=res.item_id,
            score=float(res.score),
            margin=float(res.margin),
            uncertain=bool(res.uncertain),
            source=res.source,
        )
        decision = decide_icon_first_hover(
            candidate,
            self.spec.vision.icon_first,
            slot_is_square=True,
            item_category=item_cat,
        )
        self.icon_first_reason = decision.reason
        if not decision.skip_ocr or not item_name:
            return None

        sig75 = legacy_signature_75_array(norm_patch).tobytes()
        screen_slot = (sx + rx, sy + ry, sw, sh)
        self.executed_engine = ENGINE_OPENCV_ICON_FIRST
        self.icon_first_skipped_ocr = True
        self._icon_first_item_id = res.item_id
        self.match_confidence = round(decision.score, 4)
        self.match_source = decision.source
        self.qty_sig = _compute_qty_sig(patch, spec=self.spec)
        q_val, _q_mark, _q_num = read_slot_quantity(region_bgr, sx, sy, sw, sh)
        if isinstance(q_val, int) and 1 <= q_val <= 9999:
            self.stack_qty = q_val
        self.probe_icon = sig75
        self.last_patch = None  # Already matched in IconLibrary; learn_confirmed reports duplicate/conflict without DB writes.
        self.ocr_ms = 0.0
        self.last_reason = ""
        if self.read_bag and full_bgr is not None:
            self.bag_note, self.bag_total_slots, self.bag_occluded_slots, self.screen_type = (
                _bag_summary_from_layout(full_bgr, screen_slot)
            )
        elif self.read_bag and self.store is not None:
            live_bag = SHARED_INVENTORY_MIRROR.get_live_bag_state(
                profile_id=getattr(self.store, "active_profile_id", None)
            )
            if live_bag is not None:
                occ = int(live_bag.get("unknown_occluded", 0) or 0)
                tot = int(live_bag.get("total_slots", 0) or 0)
                used = int(live_bag.get("used_slots", 0) or 0)
                if tot > 0:
                    self.bag_total_slots = tot
                    self.bag_occluded_slots = occ
                    self.screen_type = str(live_bag.get("screen_type") or "unknown")
                    self.bag_note = "화면 가방 · 일부 가림" if occ else f"화면 가방 {used}/{tot}칸"
        return [item_name], sig75, screen_slot

    def read(self, region, *, hwnd, point, path=None, bounds=None, retry=False):
        if self._closed.is_set():
            raise CancelledError()
        with self._op_lock:
            return self._read_locked(region, hwnd=hwnd, point=point, path=path, bounds=bounds, retry=retry)

    def _read_locked(self, region, *, hwnd, point, path=None, bounds=None, retry=False):
        t0 = time.perf_counter()
        if self._closed.is_set():
            raise CancelledError()
        self.last_reason = self.bag_note = self.alternative = ""
        self.stack_qty = None
        self.qty_sig = None
        self.probe_icon = None
        self.executed_engine = ENGINE_LEGACY
        self.icon_first_reason = ""
        self.icon_first_skipped_ocr = False
        self._icon_first_item_id: str | None = None
        self.ocr_ms = 0.0
        self.total_ms = 0.0
        self.match_confidence = None
        self.match_source = ""
        self.visual_match_id = None
        self.bag_total_slots = None
        self.bag_occluded_slots = None
        self.screen_type = "unknown"
        self.last_patch = None
        self.no_highlight_near_cursor = False

        # Live desktop fast pre-gate & zero-IPC Icon-First path (cuts 156ms+156ms empty Hover MISS -> <4ms,
        # and cuts 180ms known-icon hover -> ~6ms without touching PowerShell CopyFromScreen or 5.6MB pipes!).
        live_captured_bgr: np.ndarray | None = None
        live_geom: GridGeometry | None = None
        if (
            path is None
            and sys.platform == "win32"
            and isinstance(hwnd, int)
            and hwnd > 0
            and getattr(getattr(self._inner, "read", None), "__func__", None) is HoverOCR.read
        ):
            rx, ry, rw, rh = region
            if not self._cursor_still_near(point, bounds):
                self.last_reason = "frame"
                self.executed_engine = "none"
                self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return None
            live_captured_bgr = capture_window_region_bgr_fast(
                region, expected_hwnd=hwnd, require_foreground=True
            )
            if live_captured_bgr is None or not self._cursor_still_near(point, bounds):
                self.last_reason = "frame"
                self.executed_engine = "none"
                self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return None
            local_pt0 = (int(point[0] - rx), int(point[1] - ry))
            has_hl = self._has_highlight_near_point(live_captured_bgr, local_pt0)
            if not has_hl:
                self.last_reason = "panel"
                self.no_highlight_near_cursor = True
                self.executed_engine = ENGINE_OPENCV
                self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return None
            viewport_w0 = bounds[2] if (bounds and len(bounds) == 4 and bounds[2] > 0) else None
            g_key = (viewport_w0, (int(live_captured_bgr.shape[0]), int(live_captured_bgr.shape[1])))
            geom_cache = self._warm_backend._geom_cache if self._warm_backend is not None else self._local_geom_cache
            cached_geom = geom_cache.get(g_key)
            if cached_geom is not None:
                live_geom = cached_geom
                if self.icon_first and self._library is not None and not retry:
                    fast_live = self.try_icon_first_on_frame(
                        live_captured_bgr,
                        local_pt=local_pt0,
                        region=region,
                        bounds=bounds,
                        geom=live_geom,
                    )
                    if fast_live is not None:
                        self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                        return fast_live
            else:
                # Nominal scale geometry (<0.01ms) rejects non-slot/non-tooltip bright UI elements in ~1.5ms
                # without running 72ms full-frame autocorrelation on lobby/map/HUD frames!
                vspec0 = self.spec.vision
                ref_vw = max(640, int(getattr(vspec0, "reference_width", 1920) or 1920))
                eff_vw = int(viewport_w0) if (viewport_w0 and viewport_w0 >= 640) else max(1280, int(live_captured_bgr.shape[1]))
                nom_scale = max(0.5, min(2.5, eff_vw / float(ref_vw)))
                nom_sw = max(24, int(round(vspec0.canonical_slot_size * nom_scale)))
                nom_pitch = max(nom_sw + 1, int(round(vspec0.reference_pitch * nom_scale)))
                probe_geom = GridGeometry(
                    pitch=nom_pitch,
                    slot_size=nom_sw,
                    gutter=max(1, nom_pitch - nom_sw),
                    scale=nom_scale,
                    confidence=0.35,
                )
                has_slot_or_tip = (
                    find_highlighted_slot(live_captured_bgr, probe_geom, point=local_pt0, spec=self.spec) is not None
                    or detect_tooltip(live_captured_bgr, geom=probe_geom, point=local_pt0) is not None
                )
                if not has_slot_or_tip:
                    self.last_reason = "panel"
                    self.executed_engine = ENGINE_OPENCV
                    self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    return None
                live_geom = estimate_grid_geometry(live_captured_bgr, viewport_width=viewport_w0, spec=self.spec)
                if live_geom is not None and getattr(live_geom, "confidence", 0.0) >= 0.45:
                    if len(geom_cache) >= 16:
                        geom_cache.clear()
                    geom_cache[g_key] = live_geom
                if self.icon_first and self._library is not None and not retry:
                    fast_live = self.try_icon_first_on_frame(
                        live_captured_bgr,
                        local_pt=local_pt0,
                        region=region,
                        bounds=bounds,
                        geom=live_geom,
                    )
                    if fast_live is not None:
                        self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                        return fast_live

            # Before paying ~80ms for PowerShell CopyFromScreen + 3.6MB BGRA stdout transfer,
            # verify in ~1.5ms that a real dark tooltip box actually exists on the already-captured frame!
            if detect_tooltip(live_captured_bgr, geom=live_geom, point=local_pt0) is None:
                self.last_reason = "panel"
                self.executed_engine = ENGINE_OPENCV
                self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return None

        # Path 0 (Icon-First on saved image/memory): skip Windows OCR entirely if a unique icon matches.
        if path is not None and self.icon_first and self._library is not None and not retry:
            rx, ry, rw, rh = region
            buf = np.fromfile(str(path), dtype=np.uint8)
            full_bgr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            if full_bgr is not None and rx >= 0 and ry >= 0 and rx + rw <= full_bgr.shape[1] and ry + rh <= full_bgr.shape[0]:
                region_bgr0 = full_bgr[ry:ry + rh, rx:rx + rw].copy()
                fast_hit = self.try_icon_first_on_frame(
                    region_bgr0,
                    local_pt=(int(point[0] - rx), int(point[1] - ry)),
                    region=region,
                    bounds=bounds,
                    full_bgr=full_bgr,
                )
                if fast_hit is not None:
                    self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    return fast_hit

        # Live DXGI capture already acquired `live_captured_bgr`: never call PowerShell CopyFromScreen (`self._inner.read`)!
        if live_captured_bgr is not None:
            result = None
        else:
            result = self._inner.read(region, hwnd=hwnd, point=point, path=path, bounds=bounds, retry=retry)
            self.last_reason = self._inner.last_reason
            self.bag_note = self._inner.bag_note
            self.alternative = self._inner.alternative
            self.stack_qty = self._inner.stack_qty
            self.qty_sig = self._inner.qty_sig
            self.probe_icon = self._inner.probe_icon
            self.ocr_ms = self._inner.ocr_ms
            self.bag_total_slots = self._inner.bag_total_slots
            self.bag_occluded_slots = self._inner.bag_occluded_slots
            self.screen_type = self._inner.screen_type

        # Path 1: Legacy HoverOCR succeeded — extract 80x80 or 164x80 patch directly from in-memory BGRA.
        if result is not None:
            self.executed_engine = ENGINE_LEGACY
            raw_patch = self._inner.slot_patch_bgra
            if raw_patch is not None and len(raw_patch) == 4 * 80 * 80:
                bgra = np.frombuffer(raw_patch, dtype=np.uint8).reshape((80, 80, 4))
                self.last_patch = bgra[:, :, :3].copy()
            elif raw_patch is not None and len(raw_patch) == 4 * 164 * 80:
                bgra = np.frombuffer(raw_patch, dtype=np.uint8).reshape((80, 164, 4))
                self.last_patch = bgra[:, :, :3].copy()
            elif path is not None:
                _, _, slot = result
                if slot[2] in (80, 164) and slot[3] == 80:
                    buf = np.fromfile(str(path), dtype=np.uint8)
                    bgr_file = cv2.imdecode(buf, cv2.IMREAD_COLOR)
                    if bgr_file is not None:
                        sx, sy, sw, sh = slot
                        if 0 <= sx and 0 <= sy and sx + sw <= bgr_file.shape[1] and sy + sh <= bgr_file.shape[0]:
                            self.last_patch = bgr_file[sy:sy + sh, sx:sx + sw].copy()
            self._evaluate_match_confidence(self.last_patch)
            self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return result

        # Never run fallback if foreground/cursor guard aborted the capture.
        if self.last_reason == "frame":
            self.executed_engine = "none"
            self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None

        # Path 2: Real-time OpenCV fallback on the ALREADY-captured hover region (works for BOTH path=None & files!).
        # Zero additional screen captures!
        region_bgr: np.ndarray | None = live_captured_bgr
        rx, ry, rw, rh = region
        raw_frame = self._inner.fallback_frame_bgra
        if region_bgr is None and raw_frame is not None and len(raw_frame) == 4 * rw * rh:
            region_bgr = np.frombuffer(raw_frame, dtype=np.uint8).reshape((rh, rw, 4))[:, :, :3].copy()
        elif region_bgr is None and path is not None:
            buf = np.fromfile(str(path), dtype=np.uint8)
            full_bgr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            if full_bgr is not None and rx >= 0 and ry >= 0 and rx + rw <= full_bgr.shape[1] and ry + rh <= full_bgr.shape[0]:
                region_bgr = full_bgr[ry:ry + rh, rx:rx + rw].copy()

        if region_bgr is None:
            self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None

        self.executed_engine = ENGINE_OPENCV
        local_pt = (int(point[0] - rx), int(point[1] - ry))
        if not self._has_highlight_near_point(region_bgr, local_pt):
            self.no_highlight_near_cursor = True
            self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None

        viewport_w = bounds[2] if (bounds and len(bounds) == 4 and bounds[2] > 0) else None
        geom = live_geom or estimate_grid_geometry(region_bgr, viewport_width=viewport_w, spec=self.spec)
        if self.icon_first and self._library is not None and not retry and live_captured_bgr is None:
            fast_hit = self.try_icon_first_on_frame(
                region_bgr,
                local_pt=local_pt,
                region=region,
                bounds=bounds,
                geom=geom,
            )
            if fast_hit is not None:
                self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return fast_hit

        tip = detect_tooltip(region_bgr, geom=geom, point=local_pt)
        if tip is None:
            self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None

        rh_img, rw_img = region_bgr.shape[:2]
        tx, ty, tw, th = tip.title_rect
        tx0, ty0 = max(0, int(tx)), max(0, int(ty))
        tx1, ty1 = min(rw_img, int(tx + tw)), min(rh_img, int(ty + th))
        if tx1 - tx0 < 4 or ty1 - ty0 < 4:
            self.last_reason = "title"
            self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None
        title_crop = region_bgr[ty0:ty1, tx0:tx1]
        ocr_total = self.ocr_ms
        title_text, ms1 = self._ocr_crop_warm(title_crop, scale=2)
        ocr_total += ms1
        alt_text = ""
        if retry or not title_text:
            t3, ms3 = self._ocr_crop_warm(title_crop, scale=3)
            ocr_total += ms3
            if not title_text:
                title_text = t3
            elif t3 and t3 != title_text:
                alt_text = t3
        if not title_text:
            t1, ms_t1 = self._ocr_single_char_tiled(title_crop)
            ocr_total += ms_t1
            if t1:
                title_text = t1
        if not title_text and self._ocr.allow_fallback:
            t_fb0 = time.perf_counter()
            fb = self._ocr.read_title_fallback(title_crop)
            ocr_total += (time.perf_counter() - t_fb0) * 1000.0
            if fb.text:
                title_text = fb.text

        self.ocr_ms = round(ocr_total, 2)
        if not title_text:
            self.last_reason = "title"
            self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None

        if tip.badge_rect is not None:
            bx, by, bw, bh = tip.badge_rect
            bx0, by0 = max(0, int(bx)), max(0, int(by))
            bx1, by1 = min(rw_img, int(bx + bw)), min(rh_img, int(by + bh))
            badge_crop = region_bgr[by0:by1, bx0:bx1] if (bx1 > bx0 and by1 > by0) else region_bgr[0:0, 0:0]
            qty_text, ms_q = self._ocr_crop_warm(badge_crop, scale=2, prefix_qty=True)
            self.ocr_ms = round(self.ocr_ms + ms_q, 2)
            m = _QTY_RE.search(qty_text)
            if m:
                val = int(m.group(1))
                if 1 <= val <= 9999:
                    self.stack_qty = val

        sx, sy, sw, sh = tip.slot_rect
        if sx < 0 or sy < 0 or sx + sw > rw_img or sy + sh > rh_img or sw < 16 or sh < 16:
            self.last_reason = "slot"
            self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None
        if self.stack_qty is None:
            q_val, _q_mark, _q_num = read_slot_quantity(region_bgr, sx, sy, sw, sh)
            if isinstance(q_val, int) and 1 <= q_val <= 9999:
                self.stack_qty = q_val
        patch = region_bgr[sy:sy + sh, sx:sx + sw]
        is_sq = abs(sw - sh) <= max(2, int(round(sh * 0.05)))
        is_wide = sh > 0 and (sw / float(sh)) >= 1.4
        norm_patch = normalize_slot(patch) if is_sq else None
        raw_sig75 = legacy_signature_75_array(norm_patch).tobytes() if norm_patch is not None else None
        sig75 = raw_sig75
        if sig75 is not None:
            # Match HoverOCR dim-art guard: never learn flat/dim descriptors.
            green_sig = sig75[1::3]
            if max(green_sig) - min(green_sig) < 6:
                sig75 = None
        self.probe_icon = _slot_probe_sig75(patch) or raw_sig75
        self.last_patch = (
            norm_patch.copy() if (norm_patch is not None and sig75 is not None)
            else (patch.copy() if is_wide else None)
        )
        self.qty_sig = _compute_qty_sig(patch)
        self.alternative = alt_text
        self._evaluate_match_confidence(self.last_patch)

        screen_slot = (sx + rx, sy + ry, sw, sh)
        # If reading from a saved file and bag summary requested, compute layout from file without capturing screen.
        if self.read_bag and path is not None:
            buf = np.fromfile(str(path), dtype=np.uint8)
            full_bgr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            if full_bgr is not None:
                self.bag_note, self.bag_total_slots, self.bag_occluded_slots, self.screen_type = (
                    _bag_summary_from_layout(full_bgr, screen_slot)
                )
        elif self.read_bag and self.store is not None:
            live_bag = SHARED_INVENTORY_MIRROR.get_live_bag_state(
                profile_id=getattr(self.store, "active_profile_id", None)
            )
            if live_bag is not None:
                occ = int(live_bag.get("unknown_occluded", 0) or 0)
                tot = int(live_bag.get("total_slots", 0) or 0)
                used = int(live_bag.get("used_slots", 0) or 0)
                if tot > 0:
                    self.bag_total_slots = tot
                    self.bag_occluded_slots = occ
                    self.screen_type = str(live_bag.get("screen_type") or "unknown")
                    self.bag_note = "화면 가방 · 일부 가림" if occ else f"화면 가방 {used}/{tot}칸"

        self.last_reason = ""
        self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return [title_text], sig75, screen_slot

    def learn_confirmed(self, item_id: str) -> tuple[bool, str]:
        """Persist unique non-conflicting masked v2 template on Tk's thread after exact hover match."""
        if self._library is None:
            self.last_patch = None
            return False, "no_library"
        if self.icon_first_skipped_ocr and self._icon_first_item_id is not None:
            matched_id = self._icon_first_item_id
            self._icon_first_item_id = None
            self.last_patch = None
            if matched_id == item_id:
                return False, "duplicate"
            return False, "conflict_template"
        if self.last_patch is None:
            return False, "no_patch"
        patch = self.last_patch
        self.last_patch = None
        learned, status = self._library.learn_template(item_id, patch, persist=True)
        return learned, status

    def close(self) -> None:
        self._closed.set()
        self.last_patch = None
        if self._warm_backend is not None:
            acquired = self._op_lock.acquire(blocking=False)
            if acquired:
                try:
                    self._warm_backend.release_inner(self._inner, abort=False)
                finally:
                    self._op_lock.release()
            else:
                self._warm_backend.release_inner(self._inner, abort=True)
        else:
            self._inner.close()
