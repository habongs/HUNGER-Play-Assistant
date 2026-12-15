"""OpenCV v0.6.0 hover worker bridge compatible with hover.Session.

Keeps all existing safety guarantees:
  - Foreground + cursor verification via the same HoverOCR PowerShell worker
  - Strictly read-only on personal inventory DB
  - Zero screenshots written to disk
  - 10-second tooltip hold with icon + quantity-region change probing
  - Automatic learning of BOTH 75-byte legacy signatures and v2 masked templates
    when hover OCR matches an exact, non-conflicting item (no manual F8/PNG)
"""

from __future__ import annotations

from concurrent.futures import CancelledError
import threading

import cv2
import numpy as np

from hover_ocr import HoverOCR
from vision_v2.landmarks import analyze_layout
from vision_v2.matcher import IconLibrary, legacy_signature_75_array
from vision_v2.ocr_adapter import HybridOCR
from vision_v2.tooltip import detect_tooltip


ENGINE_LEGACY = "legacy"
ENGINE_OPENCV = "opencv_v2"
ENGINE_KEY = "vision.engine.v1"


def _bag_summary_from_layout(bgr: np.ndarray, icon: bytes | None, slot: tuple[int, int, int, int]) -> str:
    """Build a read-only bag status string using landmark-anchored v2 layout restoration."""
    _, _, grids, _, _ = analyze_layout(bgr, detect_tip=True, read_qty=True)
    bag_grids = [g for g in grids if g.region == "bag"]
    if not bag_grids:
        return ""
    cells = bag_grids[0].cells
    occupied = [c for c in cells if not c.blocked and not c.empty]
    occluded = [c for c in cells if c.blocked or c.occluded]
    current = next(
        (c for c in occupied
         if slot is not None and len(slot) == 4
         and abs(c.x - slot[0]) <= 2 and abs(c.y - slot[1]) <= 2),
        None,
    )
    if occluded and not current:
        return ""
    summary = "화면 가방 · 일부 가림" if occluded else f"화면 가방 {len(occupied)}/{len(cells)}칸"
    if current:
        if current.marker and current.number is not None:
            label = "용량" if current.marker == "capacity" else "기호"
            return f"{summary} · 현재 칸 {label} {current.number}"
        if current.qty is not None:
            return f"{summary} · 현재 칸 {current.qty}개"
        return f"{summary} · 현재 칸"
    return summary


class OpenCVHoverWorker:
    """Selectable v0.6.0 hover worker combining HoverOCR foreground safety + v2 template learning.

    Delegates desktop capture, foreground/cursor verification, Windows OCR, and
    lightweight slot+quantity probing to HoverOCR, while additionally capturing
    only the confirmed 80x80 square patch in memory to teach the v2 masked
    template library when an exact hover match succeeds.
    """

    can_probe = True

    def __init__(self, store=None, *, read_bag: bool = False):
        self.store = store
        self.read_bag = read_bag
        self._inner = HoverOCR(read_bag=read_bag)
        self._library = IconLibrary(store) if store is not None else None
        self._ocr = HybridOCR(allow_fallback=True)
        self._closed = threading.Event()
        self.last_reason = ""
        self.bag_note = ""
        self.alternative = ""
        self.stack_qty = None
        self.qty_sig = None
        self.last_patch: np.ndarray | None = None

    def prepare(self) -> None:
        if self._closed.is_set():
            raise CancelledError()
        self._inner.prepare()

    def probe_slot(self, slot, icon, *, hwnd, point, path=None, qty_sig=None) -> bool:
        if self._closed.is_set():
            raise CancelledError()
        return self._inner.probe_slot(slot, icon, hwnd=hwnd, point=point, path=path, qty_sig=qty_sig)

    def read(self, region, *, hwnd, point, path=None, bounds=None, retry=False):
        if self._closed.is_set():
            raise CancelledError()
        self.last_reason = self.bag_note = self.alternative = ""
        self.stack_qty = None
        self.qty_sig = None
        self.last_patch = None

        result = self._inner.read(region, hwnd=hwnd, point=point, path=path, bounds=bounds, retry=retry)
        self.last_reason = self._inner.last_reason
        self.bag_note = self._inner.bag_note
        self.alternative = self._inner.alternative
        self.stack_qty = self._inner.stack_qty
        self.qty_sig = self._inner.qty_sig

        # Fallback to v2 scale-adaptive tooltip detector on file/non-FHD frames when legacy returns None.
        if result is None and path is not None:
            buf = np.fromfile(str(path), dtype=np.uint8)
            bgr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            if bgr is not None:
                tip = detect_tooltip(bgr, point=tuple(point))
                if tip is not None:
                    tx, ty, tw, th = tip.title_rect
                    title_crop = bgr[ty:ty + th, tx:tx + tw]
                    rd = self._ocr.read_title_windows(title_crop, scale=3 if retry else 2)
                    if not rd.text and self._ocr.allow_fallback:
                        rd = self._ocr.read_title_fallback(title_crop)
                    if rd.text:
                        sx, sy, sw, sh = tip.slot_rect
                        patch = bgr[sy:sy + sh, sx:sx + sw]
                        is_sq = abs(sw - sh) <= max(2, int(round(sh * 0.05)))
                        sig = legacy_signature_75_array(patch).tobytes() if is_sq else None
                        self.last_patch = patch.copy() if is_sq else None
                        if self.read_bag:
                            self.bag_note = _bag_summary_from_layout(bgr, sig, tip.slot_rect)
                        self.last_reason = ""
                        return [rd.text], sig, tip.slot_rect

        # If reading from a local file succeeded, retain the 80x80 patch in memory for v2 template learning.
        if result is not None and path is not None:
            _, _, slot = result
            if slot[2] == 80 and slot[3] == 80:
                buf = np.fromfile(str(path), dtype=np.uint8)
                bgr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
                if bgr is not None:
                    sx, sy, sw, sh = slot
                    if 0 <= sx and 0 <= sy and sx + sw <= bgr.shape[1] and sy + sh <= bgr.shape[0]:
                        self.last_patch = bgr[sy:sy + sh, sx:sx + sw].copy()
        return result

    def learn_confirmed(self, item_id: str) -> bool:
        """Persist the masked v2 template after Session confirms an exact non-conflicting hover match."""
        if self._library is None or self.last_patch is None:
            return False
        ok = self._library.add_template(item_id, self.last_patch, persist=True)
        self.last_patch = None
        return ok

    def close(self) -> None:
        self._closed.set()
        self.last_patch = None
        self._inner.close()
