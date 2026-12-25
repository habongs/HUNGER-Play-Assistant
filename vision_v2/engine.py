"""Unified v0.6.0 OpenCV vision engine with layout/slot caching, hybrid matching, and async worker.

Read-only with respect to personal inventory: never modifies user stash/bag stock.
Only high-confidence hover OCR matches may auto-learn icon templates when explicitly enabled.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import queue
import threading
import time

import numpy as np

from core import vision_ops as cv2

from loot_hint import DEFAULT_PRICE, Hint, evaluate
from tooltip_icons import resolve_hover
from vision_v2.geometry import (
    DetectedCell,
    DetectedGrid,
    GridGeometry,
    _cell_occupancy,
    _edge_response_score,
    _is_highlighted_slot,
    estimate_grid_geometry,
    read_slot_quantity,
    rect_overlap_fraction,
)
from vision_v2.landmarks import BagLandmark, _bag_icon_template, analyze_layout
from vision_v2.matcher import IconLibrary, MatchResult, legacy_signature_75_array
from vision_v2.ocr_adapter import HybridOCR
from vision_v2.tooltip import DetectedTooltip, detect_tooltip, find_highlighted_slot


@dataclass(frozen=True)
class IdentifiedSlot:
    cell: DetectedCell
    region: str
    match: MatchResult
    hint: Hint | None


@dataclass(frozen=True)
class ScreenAnalysis:
    screen_type: str
    geometry: GridGeometry
    landmark: BagLandmark | None
    grids: tuple[DetectedGrid, ...]
    identified: tuple[IdentifiedSlot, ...]
    tooltip: DetectedTooltip | None = None
    elapsed_ms: float = 0.0
    cache_hit: bool = False
    reanalyzed_slots: int = 0
    total_slots: int = 0
    occluded_slots: int = 0


@dataclass(frozen=True)
class HoverAnalysis:
    tooltip: DetectedTooltip | None
    ocr_text: str
    ocr_backend: str
    item_id: str | None
    learned_legacy: bool
    learned_v2: bool
    reason: str
    hint: Hint | None


@dataclass
class _LayoutCache:
    shape: tuple[int, int]
    screen_type: str
    geom: GridGeometry
    landmark: BagLandmark | None
    grids: tuple[DetectedGrid, ...]
    tooltip_rect: tuple[int, int, int, int] | None
    library_version: int
    # Per-slot cached thumbnail (16x16x3 uint8) + DetectedCell + IdentifiedSlot (or None if empty/occluded)
    slot_thumbs: dict[tuple[str, int, int], np.ndarray]
    slot_cells: dict[tuple[str, int, int], DetectedCell]
    slot_results: dict[tuple[str, int, int], IdentifiedSlot | None]
    structural_blocked: set[tuple[str, int, int]]


def _slot_thumbnail(bgr: np.ndarray, x: int, y: int, w: int, h: int) -> np.ndarray:
    """Compact 16x16 strided art slice + dense bottom-right quantity badge (detects 1->2 digit changes)."""
    step_y = max(1, h // 16)
    step_x = max(1, w // 16)
    art = bgr[y + 4 : y + h - 2 : step_y, x + 4 : x + w - 2 : step_x].ravel()
    qy0 = y + max(2, int(h * 0.70))
    qy1 = y + max(4, int(h * 0.97))
    qx0 = x + max(2, int(w * 0.62))
    qx1 = x + max(4, int(w * 0.97))
    qty_patch = bgr[qy0:qy1, qx0:qx1, 1].ravel()
    return np.concatenate((art, qty_patch))


def _thumbs_unchanged(a: np.ndarray, b: np.ndarray) -> bool:
    if a.shape != b.shape:
        return False
    # Fast exact equality first, then tight tolerance (Linf <= 3) for minor compression/shimmer.
    if np.array_equal(a, b):
        return True
    diff = cv2.absdiff(a, b)
    return int(diff.max()) <= 3 and float(diff.mean()) <= 0.6


class VisionV2Engine:
    """v0.6.0 OpenCV+NumPy recognition engine (strictly read-only on personal inventory)."""

    def __init__(self, store=None, *, references: dict[bytes, str] | None = None,
                 high_price: int = DEFAULT_PRICE, allow_ocr_fallback: bool = True):
        self.store = store
        self.high_price = high_price
        self.library = IconLibrary(store, references=references)
        self.ocr = HybridOCR(allow_fallback=allow_ocr_fallback)
        self._cache: _LayoutCache | None = None

    def invalidate_cache(self) -> None:
        self._cache = None

    def _layout_still_valid(self, bgr: np.ndarray, gray_u8: np.ndarray, cache: _LayoutCache) -> bool:
        """Verify in < 3 ms that the cached screen layout & tooltip occlusion state still hold."""
        if bgr.shape[:2] != cache.shape or not cache.grids:
            return False

        # 1. Locate current highlighted slot & tooltip rectangle first (< 1 ms on cached grid cells)
        #    so a left-panel item tooltip covering the '아이템' landmark never wipes _LayoutCache!
        hl = None
        for g in cache.grids:
            for c in g.cells:
                if _is_highlighted_slot(bgr, c.x, c.y, c.w, c.h):
                    hl = (c.x, c.y, c.w, c.h)
                    break
            if hl is not None:
                break
        if hl is None:
            cur_rect = None
        else:
            tip = detect_tooltip(bgr, geom=cache.geom, slot=hl)
            cur_rect = tip.panel_rect if tip is not None else None

        # 2. Verify '아이템' landmark still sits at the cached coordinates (or verify grid borders when landmark is None/occluded).
        lm = cache.landmark
        need_border_verify = lm is None
        if lm is not None:
            tmpl = _bag_icon_template(cache.geom.scale)
            th, tw = tmpl.shape[:2]
            x0, y0 = lm.x - tw // 2, lm.y - th // 2
            h, w = gray_u8.shape
            if x0 < 0 or y0 < 0 or x0 + tw > w or y0 + th > h:
                return False
            patch = gray_u8[y0:y0 + th, x0:x0 + tw].astype(np.float32)
            res = cv2.matchTemplate(patch, tmpl, cv2.TM_CCOEFF_NORMED)
            if float(res[0, 0]) < 0.80:
                if hl is None:
                    return False
                need_border_verify = True

        # 2b. Even when the right-hand '아이템' landmark stays stationary, a scrollable left panel
        # ('stash' / 'weapon_locker' / 'shop') may have scrolled by a fractional row (shifting its Y-phase!).
        for g in cache.grids:
            if g.region not in ("stash", "weapon_locker", "shop"):
                continue
            middle_cands = [
                c for c in g.cells
                if (0 < c.row < max(1, g.rows - 1) or g.rows <= 2)
                and (g.region, c.x, c.y) not in cache.structural_blocked
                and (cur_rect is None or rect_overlap_fraction((c.x, c.y, c.w, c.h), cur_rect) == 0.0)
            ]
            if len(middle_cands) >= 3:
                step_m = max(1, len(middle_cands) // 6)
                sampled_m = middle_cands[::step_m][:6]
                ok_m = sum(1 for c in sampled_m if _edge_response_score(gray_u8, c.x, c.y, c.w, c.h)[0])
                if ok_m < max(2, int(len(sampled_m) * 0.5)):
                    return False

        if need_border_verify:
            total_checked = 0
            total_ok = 0
            for g in cache.grids:
                if g.region == "safe_pocket":
                    continue
                cands = [
                    c for c in g.cells
                    if (g.region, c.x, c.y) not in cache.structural_blocked
                    and (cur_rect is None or rect_overlap_fraction((c.x, c.y, c.w, c.h), cur_rect) == 0.0)
                ]
                if not cands:
                    continue
                step = max(1, len(cands) // 8)
                sampled = cands[::step][:8]
                ok_g = sum(1 for c in sampled if _edge_response_score(gray_u8, c.x, c.y, c.w, c.h)[0])
                if len(sampled) >= 3 and ok_g < max(2, int(len(sampled) * 0.5)):
                    return False
                total_checked += len(sampled)
                total_ok += ok_g
            if total_checked < 4 or total_ok < max(3, int(total_checked * 0.55)):
                return False

        # 3. If IconLibrary learned a new template on hover, keep grid geometry intact and only refresh slot matches!
        if cache.library_version != self.library.version:
            cache.library_version = self.library.version
            cache.slot_thumbs.clear()

        # 4. Track hover tooltip movement in-place without throwing away the grid layout cache!
        if cur_rect != cache.tooltip_rect:
            cache.tooltip_rect = cur_rect
            updated_grids: list[DetectedGrid] = []
            for g in cache.grids:
                new_cells: list[DetectedCell] = []
                for c in g.cells:
                    key = (g.region, c.x, c.y)
                    is_struct = key in cache.structural_blocked
                    overlaps_tip = (
                        cur_rect is not None
                        and rect_overlap_fraction((c.x, c.y, c.w, c.h), cur_rect) >= 0.08
                    )
                    if is_struct or overlaps_tip:
                        occ_cell = replace(c, blocked=True, occluded=True, empty=False)
                        cache.slot_cells[key] = occ_cell
                        cache.slot_results[key] = None
                        cache.slot_thumbs.pop(key, None)
                        new_cells.append(occ_cell)
                    elif c.blocked or c.occluded:
                        # Tooltip moved away: clear occlusion so the fast loop re-analyzes ONLY this cell!
                        uncovered = replace(c, blocked=False, occluded=False)
                        cache.slot_cells[key] = uncovered
                        cache.slot_thumbs.pop(key, None)
                        new_cells.append(uncovered)
                    else:
                        new_cells.append(c)
                updated_grids.append(replace(g, cells=tuple(new_cells)))
            cache.grids = tuple(updated_grids)
        return True

    def _evaluate_hint(self, item_id: str | None, evaluate_hints: bool) -> Hint | None:
        if not evaluate_hints or self.store is None or not item_id:
            return None
        try:
            return evaluate(self.store, item_id, self.high_price)
        except ValueError:
            return None

    def analyze_screen(self, bgr: np.ndarray, *, evaluate_hints: bool = True,
                       use_cache: bool = True, read_qty: bool = True,
                       read_bag_qty: bool = False,
                       cursor_pt: tuple[int, int] | None = None) -> ScreenAnalysis:
        """Analyze one frame: estimate geometry, classify regions, identify all visible items.

        When `use_cache=True` and the screen layout has not changed, re-analyzes ONLY
        the slots whose pixels changed since the previous frame (< 15 ms typical).
        """
        t0 = time.perf_counter()
        gray_u8 = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

        if use_cache and self._cache is not None and self._layout_still_valid(bgr, gray_u8, self._cache):
            cache = self._cache
            updated_grids: list[DetectedGrid] = []
            identified: list[IdentifiedSlot] = []
            reanalyzed = 0
            total_slots = 0
            occluded_slots = 0

            pending_slots: list[tuple[tuple[str, int, int], str, DetectedCell, np.ndarray, bool]] = []
            ordered_entries: list[Any] = []
            for g in cache.grids:
                new_cells: list[DetectedCell] = []
                for c in g.cells:
                    total_slots += 1
                    key = (g.region, c.x, c.y)
                    if c.blocked or c.occluded:
                        occluded_slots += 1
                        new_cells.append(c)
                        continue
                    thumb = _slot_thumbnail(bgr, c.x, c.y, c.w, c.h)
                    prev_thumb = cache.slot_thumbs.get(key)
                    if prev_thumb is not None and _thumbs_unchanged(thumb, prev_thumb):
                        cached_cell = cache.slot_cells[key]
                        new_cells.append(cached_cell)
                        cached_res = cache.slot_results.get(key)
                        if cached_res is not None:
                            ordered_entries.append(cached_res)
                        continue

                    # Slot changed! Queue for coalesced batch identification.
                    reanalyzed += 1
                    cache.slot_thumbs[key] = thumb
                    empty, std = _cell_occupancy(bgr, c.x, c.y, c.w, c.h)
                    lit = _is_highlighted_slot(bgr, c.x, c.y, c.w, c.h)
                    if empty:
                        new_cell = replace(c, empty=True, blocked=False, highlighted=lit,
                                           interior_std=std, occluded=False, qty=None, marker="", number=None)
                        cache.slot_cells[key] = new_cell
                        cache.slot_results[key] = None
                        new_cells.append(new_cell)
                    else:
                        if read_qty or (read_bag_qty and g.region in ("bag", "safe_pocket")):
                            qty, marker, number = read_slot_quantity(bgr, c.x, c.y, c.w, c.h)
                        else:
                            qty, marker, number = None, "", None
                        new_cell = replace(c, empty=False, blocked=False, highlighted=lit,
                                           interior_std=std, occluded=False, qty=qty, marker=marker, number=number)
                        patch = bgr[c.y:c.y + c.h, c.x:c.x + c.w]
                        cache.slot_cells[key] = new_cell
                        new_cells.append(new_cell)
                        slot_idx = len(pending_slots)
                        pending_slots.append((key, g.region, new_cell, patch, lit))
                        ordered_entries.append(slot_idx)
                updated_grids.append(replace(g, cells=tuple(new_cells)))

            if pending_slots:
                batch_fn = getattr(self.library, "identify_batch", None)
                if callable(batch_fn):
                    matches = batch_fn(
                        [p[3] for p in pending_slots],
                        is_hover_flags=[p[4] for p in pending_slots],
                        grid_aligned=True,
                    )
                else:
                    matches = [self.library.identify(p[3], is_hover=p[4]) for p in pending_slots]
                resolved_pending: list[IdentifiedSlot] = []
                for (key, region_name, new_cell, _patch, _lit), match in zip(pending_slots, matches):
                    hint = self._evaluate_hint(match.item_id, evaluate_hints)
                    item_slot = IdentifiedSlot(cell=new_cell, region=region_name, match=match, hint=hint)
                    cache.slot_results[key] = item_slot
                    resolved_pending.append(item_slot)
                for entry in ordered_entries:
                    identified.append(resolved_pending[entry] if isinstance(entry, int) else entry)
            else:
                identified = list(ordered_entries)

            cache.grids = tuple(updated_grids)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return ScreenAnalysis(
                screen_type=cache.screen_type,
                geometry=cache.geom,
                landmark=cache.landmark,
                grids=cache.grids,
                identified=tuple(identified),
                tooltip=None if cache.tooltip_rect is None else DetectedTooltip(
                    cache.tooltip_rect, (0, 0, 0, 0), None, (0, 0, 0, 0), cache.geom.scale, 0.0,
                ),
                elapsed_ms=elapsed_ms,
                cache_hit=True,
                reanalyzed_slots=reanalyzed,
                total_slots=total_slots,
                occluded_slots=occluded_slots,
            )

        # Full initial layout & slot analysis.
        screen_type, geom, grids, landmark, tooltip = analyze_layout(
            bgr, gray_u8=gray_u8, detect_tip=True, read_qty=read_qty, cursor_pt=cursor_pt
        )
        if not read_qty and read_bag_qty:
            upgraded_grids: list[DetectedGrid] = []
            for g in grids:
                if g.region in ("bag", "safe_pocket"):
                    bag_cells: list[DetectedCell] = []
                    for cell in g.cells:
                        if not cell.blocked and not cell.occluded and not cell.empty:
                            q_val, q_mark, q_num = read_slot_quantity(bgr, cell.x, cell.y, cell.w, cell.h)
                            bag_cells.append(replace(cell, qty=q_val, marker=q_mark, number=q_num))
                        else:
                            bag_cells.append(cell)
                    upgraded_grids.append(replace(g, cells=tuple(bag_cells)))
                else:
                    upgraded_grids.append(g)
            grids = upgraded_grids
        identified = []
        slot_thumbs: dict[tuple[str, int, int], np.ndarray] = {}
        slot_cells: dict[tuple[str, int, int], DetectedCell] = {}
        slot_results: dict[tuple[str, int, int], IdentifiedSlot | None] = {}
        total_slots = 0
        occluded_slots = 0
        reanalyzed = 0

        cold_pending: list[tuple[tuple[str, int, int], str, DetectedCell, np.ndarray, bool]] = []
        for g in grids:
            for cell in g.cells:
                total_slots += 1
                key = (g.region, cell.x, cell.y)
                slot_cells[key] = cell
                if cell.blocked or cell.occluded:
                    occluded_slots += 1
                    slot_results[key] = None
                    continue
                if use_cache:
                    slot_thumbs[key] = _slot_thumbnail(bgr, cell.x, cell.y, cell.w, cell.h)
                if cell.empty:
                    slot_results[key] = None
                    continue
                reanalyzed += 1
                patch = bgr[cell.y:cell.y + cell.h, cell.x:cell.x + cell.w]
                cold_pending.append((key, g.region, cell, patch, bool(cell.highlighted)))

        if cold_pending:
            batch_fn = getattr(self.library, "identify_batch", None)
            if callable(batch_fn):
                cold_matches = batch_fn(
                    [p[3] for p in cold_pending],
                    is_hover_flags=[p[4] for p in cold_pending],
                    grid_aligned=True,
                )
            else:
                cold_matches = [self.library.identify(p[3], is_hover=p[4]) for p in cold_pending]
            for (key, region_name, cell, _patch, _lit), match in zip(cold_pending, cold_matches):
                hint = self._evaluate_hint(match.item_id, evaluate_hints)
                item_slot = IdentifiedSlot(cell=cell, region=region_name, match=match, hint=hint)
                slot_results[key] = item_slot
                identified.append(item_slot)

        if use_cache:
            tip_rect0 = tooltip.panel_rect if tooltip is not None else None
            struct_blocked: set[tuple[str, int, int]] = set()
            for g in grids:
                for cell in g.cells:
                    if cell.blocked or cell.occluded:
                        overlaps = (
                            tip_rect0 is not None
                            and rect_overlap_fraction((cell.x, cell.y, cell.w, cell.h), tip_rect0) >= 0.08
                        )
                        if not overlaps:
                            struct_blocked.add((g.region, cell.x, cell.y))
            self._cache = _LayoutCache(
                shape=bgr.shape[:2],
                screen_type=screen_type,
                geom=geom,
                landmark=landmark,
                grids=tuple(grids),
                tooltip_rect=tip_rect0,
                library_version=self.library.version,
                slot_thumbs=slot_thumbs,
                slot_cells=slot_cells,
                slot_results=slot_results,
                structural_blocked=struct_blocked,
            )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return ScreenAnalysis(
            screen_type=screen_type,
            geometry=geom,
            landmark=landmark,
            grids=tuple(grids),
            identified=tuple(identified),
            tooltip=tooltip,
            elapsed_ms=elapsed_ms,
            cache_hit=False,
            reanalyzed_slots=reanalyzed,
            total_slots=total_slots,
            occluded_slots=occluded_slots,
        )

    def learn_from_hover(self, bgr: np.ndarray, point: tuple[int, int] | None = None,
                         *, persist: bool = False) -> HoverAnalysis:
        """Detect tooltip & slot, run Windows OCR (+ optional fallback), and auto-learn on certainty."""
        geom = estimate_grid_geometry(bgr)
        tip = detect_tooltip(bgr, geom=geom, point=point)
        if tip is None:
            return HoverAnalysis(None, "", "none", None, False, False, "panel_or_slot", None)

        tx, ty, tw, th = tip.title_rect
        title_crop = bgr[ty:ty + th, tx:tx + tw]
        reading = self.ocr.read_title_windows(title_crop, scale=2)
        alt_text = ""
        if not reading.text:
            reading = self.ocr.read_title_windows(title_crop, scale=3)
        if not reading.text and self.ocr.allow_fallback:
            fb = self.ocr.read_title_fallback(title_crop)
            if fb.text:
                reading = fb
        if not reading.text:
            return HoverAnalysis(tip, "", reading.backend, None, False, False, "title", None)

        if self.store is None:
            return HoverAnalysis(tip, reading.text, reading.backend, None, False, False, "no_store", None)

        sx, sy, sw, sh = tip.slot_rect
        slot_patch = bgr[sy:sy + sh, sx:sx + sw]
        is_square = abs(sw - sh) <= max(2, int(round(sh * 0.05)))
        sig75 = legacy_signature_75_array(slot_patch).tobytes() if is_square else None

        item_id, reason = resolve_hover(self.store, sig75 if persist else None, [reading.text], alt_text)
        if not item_id:
            r3 = self.ocr.read_title_windows(title_crop, scale=3)
            if r3.text and r3.text != reading.text:
                alt_text = r3.text
                item_id, reason = resolve_hover(self.store, sig75 if persist else None, [reading.text], alt_text)
            if not item_id and self.ocr.allow_fallback:
                fb = self.ocr.read_title_fallback(title_crop)
                if fb.text and fb.text != reading.text:
                    item_id, reason = resolve_hover(self.store, sig75 if persist else None, [fb.text], "")
                    if item_id:
                        reading = fb
        if not item_id:
            return HoverAnalysis(tip, reading.text, reading.backend, None, False, False, reason or "name", None)

        learned_v2 = False
        learned_legacy = bool(persist and sig75 is not None and reason == "")
        is_wide = sh > 0 and (sw / float(sh)) >= 1.4
        if (is_square or is_wide) and reason in ("", "dim"):
            if reason == "" or is_wide or (not persist and reason == "dim"):
                learned_v2 = self.library.add_template(item_id, slot_patch, persist=persist)
                if persist and sig75 is not None:
                    self.library.reload()
                self.invalidate_cache()
        hint = evaluate(self.store, item_id, self.high_price)
        return HoverAnalysis(tip, reading.text, reading.backend, item_id, learned_legacy, learned_v2, reason or "ok", hint)


class AsyncScreenAnalyzer:
    """Offloads VisionV2Engine screen analysis off the GUI thread and discards stale results."""

    def __init__(self, engine: VisionV2Engine):
        self.engine = engine
        self._lock = threading.Lock()
        self._generation = 0
        self._closed = False
        self._latest_job: tuple[int, np.ndarray, bool, bool] | None = None
        self._wake = threading.Event()
        self._results: queue.SimpleQueue[tuple[int, ScreenAnalysis | Exception]] = queue.SimpleQueue()
        self._thread = threading.Thread(target=self._run, name="VisionV2Analyzer", daemon=True)
        self._thread.start()

    def submit(self, bgr: np.ndarray, *, evaluate_hints: bool = True, use_cache: bool = True) -> int:
        """Schedule frame analysis. Replaces any queued unstarted job; returns generation token."""
        with self._lock:
            if self._closed:
                return self._generation
            self._generation += 1
            gen = self._generation
            self._latest_job = (gen, bgr, evaluate_hints, use_cache)
            self._wake.set()
            return gen

    def cancel_pending(self) -> int:
        """Invalidate any in-flight or queued result without killing the worker."""
        with self._lock:
            self._generation += 1
            self._latest_job = None
            return self._generation

    def poll(self) -> tuple[int, ScreenAnalysis] | None:
        """Non-blocking GUI-thread poll. Discards stale results and evaluates SQLite hints on the caller thread."""
        latest: tuple[int, ScreenAnalysis, bool] | None = None
        with self._lock:
            cur_gen = self._generation
        while True:
            try:
                gen, payload, want_hints = self._results.get_nowait()
            except queue.Empty:
                break
            if gen != cur_gen:
                continue  # Discard stale result!
            if isinstance(payload, Exception):
                raise payload
            latest = (gen, payload, want_hints)
        if latest is None:
            return None
        gen, analysis, want_hints = latest
        if want_hints and self.engine.store is not None and analysis.identified:
            enriched = tuple(
                replace(item, hint=self.engine._evaluate_hint(item.match.item_id, True))
                for item in analysis.identified
            )
            analysis = replace(analysis, identified=enriched)
        return gen, analysis

    def _run(self) -> None:
        while True:
            self._wake.wait()
            with self._lock:
                if self._closed:
                    return
                job = self._latest_job
                self._latest_job = None
                self._wake.clear()
            if job is None:
                continue
            gen, bgr, eval_hints, use_cache = job
            try:
                # Never access SQLite from the worker thread; hints are evaluated on the caller thread in poll().
                analysis = self.engine.analyze_screen(bgr, evaluate_hints=False, use_cache=use_cache)
                with self._lock:
                    if not self._closed and gen == self._generation:
                        self._results.put((gen, analysis, eval_hints))
            except Exception as exc:
                with self._lock:
                    if not self._closed and gen == self._generation:
                        self._results.put((gen, exc, False))

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._generation += 1
            self._latest_job = None
            self._wake.set()
