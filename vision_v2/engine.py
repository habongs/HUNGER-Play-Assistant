"""Unified experimental v0.6.0 OpenCV vision engine.

Combines:
  - Automatic pitch/size estimation & relative-contrast grid detection
  - UI landmark & region classification (stash / bag / shop / field_container)
  - Relative-contrast tooltip & highlighted-slot detection
  - RatEye-style masked icon matching + 75-byte legacy compatibility
  - Hover auto-learning with strict uncertainty rejection (no manual F8/PNG)
  - Batch slot priority evaluation (read-only against local SQLite)
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from loot_hint import DEFAULT_PRICE, Hint, evaluate
from tooltip_icons import resolve_hover
from vision_v2.geometry import DetectedCell, DetectedGrid, GridGeometry, detect_slot_grids, estimate_grid_geometry
from vision_v2.landmarks import BagLandmark, classify_regions
from vision_v2.matcher import IconLibrary, MatchResult, legacy_signature_75
from vision_v2.ocr_adapter import HybridOCR
from vision_v2.tooltip import DetectedTooltip, detect_tooltip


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


class VisionV2Engine:
    """Experimental v0.6.0 engine. Operates strictly in memory on provided frames."""

    def __init__(self, store=None, *, references: dict[bytes, str] | None = None,
                 high_price: int = DEFAULT_PRICE, allow_ocr_fallback: bool = True):
        self.store = store
        self.high_price = high_price
        self.library = IconLibrary(store, references=references)
        self.ocr = HybridOCR(allow_fallback=allow_ocr_fallback)

    def analyze_screen(self, bgr: np.ndarray, *, evaluate_hints: bool = True) -> ScreenAnalysis:
        """Analyze one frame: estimate geometry, classify regions, identify all visible items."""
        geom, raw_grids = detect_slot_grids(bgr)
        screen_type, grids, landmark = classify_regions(bgr, geom, raw_grids)
        identified: list[IdentifiedSlot] = []
        for g in grids:
            for cell in g.cells:
                if cell.blocked or cell.empty:
                    continue
                patch = bgr[cell.y:cell.y + cell.h, cell.x:cell.x + cell.w]
                match = self.library.identify(patch, is_hover=cell.highlighted)
                hint = None
                if evaluate_hints and self.store is not None and match.item_id:
                    try:
                        hint = evaluate(self.store, match.item_id, self.high_price)
                    except ValueError:
                        hint = None
                identified.append(IdentifiedSlot(cell=cell, region=g.region, match=match, hint=hint))
        return ScreenAnalysis(
            screen_type=screen_type,
            geometry=geom,
            landmark=landmark,
            grids=tuple(grids),
            identified=tuple(identified),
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
        sig75 = legacy_signature_75(slot_patch) if is_square else None

        # Use existing conservative resolve_hover so legacy 75-byte compatibility & conflict rules hold!
        item_id, reason = resolve_hover(self.store, sig75 if persist else None, [reading.text], alt_text)
        if not item_id:
            # Try 3x Windows OCR or optional fallback before giving up.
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

        # Learn v2 masked template ONLY for square slots with exact, non-ambiguous, non-spelling match!
        learned_v2 = False
        learned_legacy = bool(persist and sig75 is not None and reason == "")
        if is_square and reason in ("", "dim"):
            # Only learn if the title was an exact match (never on spelling guess or conflict!).
            if reason == "" or (not persist and reason == "dim"):
                learned_v2 = self.library.add_template(item_id, slot_patch, persist=persist)
                if persist and sig75 is not None:
                    self.library.reload()
        hint = evaluate(self.store, item_id, self.high_price)
        return HoverAnalysis(tip, reading.text, reading.backend, item_id, learned_legacy, learned_v2, reason or "ok", hint)
