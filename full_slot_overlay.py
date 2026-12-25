"""v0.7.5 Real-time full-slot priority color border overlay (read-only, click-through, change-driven).

Renders crisp color-coded inset borders + corner tags over every recognized Stash / Bag /
Field Container slot using the shared `recommendation.evaluate_item()` engine:
  - Green (#53F291, 'Q!') : active quest shortage or personal lock / target shortage
  - Red   (#FF6068, 'Q?') : active quest needing qty/stock/conflict verification
  - Amber (#FBBF24, '미') : upcoming future main quest ('reference_candidate') item
  - Blue  (#53B4FF, '₩')  : high-value item (catalog unit price >= threshold)
  - Purple(#C084FC, '스') : cosmetic skin required material or unlearned cosmetic blueprint
  - Teal  (#2DD4BF, '직') : equipped profession crafting material (current & next tier) or unlearned recipe
  - Gray  (optional)      : neutral/satisfied items (hidden by default to avoid clutter)

Strictly non-combat & EAC-safe:
  - Single transparent click-through Win32/Tk overlay (`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`)
  - Immediately hides (`withdraw()`) and stops ALL capture/analysis when HUNGER is inactive,
    minimized, or hidden via F6/Esc
  - Frame-fingerprint change detection skips analysis completely on static screens
  - Never writes to personal inventory DB
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from functools import lru_cache
import queue
import sys
import threading
import time
import tkinter as tk
from typing import Any, Callable

from core.app_log import get_logger
from core.frame_broker import SharedFrameBroker
from core.inventory_mirror import SHARED_INVENTORY_MIRROR
from core.overlay_engine import ArgbOverlaySurface, ArgbPainter, HAS_PIL, enforce_clickthrough_hwnd
from hover_border import _MASK, _window_api, exclude_from_capture
from quest_auto_sync import (
    capture_window_region_bgr_fast,
    frame_fingerprint,
    frame_thumbnail_u8,
    is_thumbnail_visually_same,
)
from recommendation import COSMETIC_COLOR, DEFAULT_PRICE, FUTURE_COLOR, PROFESSION_COLOR, evaluate_item
from vision_v2 import HAS_OPENCV

_LOG = get_logger("full_slot_overlay")
FUTURE_LAYER_ALPHA = 179  # ~70% opacity (179 / 255) for balanced future-quest borders

if HAS_OPENCV:
    from vision_v2.engine import ScreenAnalysis, VisionV2Engine
else:
    ScreenAnalysis = Any  # type: ignore[misc,assignment]
    VisionV2Engine = None  # type: ignore[misc,assignment]


_INVENTORY_SCREENS = frozenset({"stash_split", "weapon_locker", "standalone_inventory", "field_container", "shop"})
_SECONDARY_OVERLAY_TAGS = frozenset({"미", "스", "직"})


@dataclass(frozen=True)
class SlotOverlayMark:
    x: int              # Absolute physical screen X
    y: int              # Absolute physical screen Y
    w: int
    h: int
    region: str         # 'stash' | 'bag' | 'field_container'
    item_id: str
    name_ko: str
    kind: str           # 'essential' | 'quest' | 'quest_ready' | 'valuable' | 'neutral'
    color: str
    tag: str            # 'Q!' | 'Q?' | '미' | '₩' | '보' | '스' | '직' | ''
    qty: int | None
    score: float


def build_slot_marks(
    store,
    analysis: ScreenAnalysis,
    bounds: tuple[int, int, int, int],
    *,
    high_price: int = DEFAULT_PRICE,
    show_neutral: bool = False,
) -> tuple[SlotOverlayMark, ...]:
    """Convert a VisionV2 ScreenAnalysis into prioritized screen-space overlay marks."""
    if analysis is None or analysis.screen_type not in _INVENTORY_SCREENS:
        return ()
    ox, oy, _bw, _bh = bounds
    tip_rect = analysis.tooltip.panel_rect if getattr(analysis, "tooltip", None) is not None else None
    marks: list[SlotOverlayMark] = []
    for slot_id in analysis.identified:
        cell = slot_id.cell
        match = slot_id.match
        if cell.empty or cell.blocked or cell.occluded:
            continue
        # Never paint a slot border visually over an open game tooltip panel.
        if tip_rect is not None:
            tx, ty, tw, th = tip_rect
            inter_w = min(cell.x + cell.w, tx + tw) - max(cell.x, tx)
            inter_h = min(cell.y + cell.h, ty + th) - max(cell.y, ty)
            if inter_w > 4 and inter_h > 4:
                continue
        if not match.item_id or match.uncertain:
            continue
        try:
            dec = evaluate_item(store, match.item_id, high_price)
        except ValueError:
            continue

        is_future = bool(dec.kind == "neutral" and dec.future_quests)
        is_prof_use = bool(
            (dec.profession_material or dec.profession_next_tier)
            and not (dec.category == "Recipes" and dec.recipe_known)
        )
        if dec.kind == "essential":
            tag = "Q!" if dec.has_active_quest else "보"
            color = dec.color
        elif dec.kind == "quest":
            tag = "Q?"
            color = dec.color
        elif is_future:
            tag = "미"
            color = FUTURE_COLOR
        elif dec.kind == "valuable":
            tag = "₩"
            color = dec.color
        elif dec.cosmetic_needed:
            tag = "스"
            color = COSMETIC_COLOR
        elif is_prof_use:
            tag = "직"
            color = PROFESSION_COLOR
        elif show_neutral:
            tag = ""
            color = dec.color
        else:
            continue

        marks.append(
            SlotOverlayMark(
                x=ox + int(cell.x),
                y=oy + int(cell.y),
                w=int(cell.w),
                h=int(cell.h),
                region=slot_id.region,
                item_id=dec.item_id,
                name_ko=dec.name_ko,
                kind=dec.kind,
                color=color,
                tag=tag,
                qty=cell.qty,
                score=round(float(match.score), 3),
            )
        )
    return tuple(marks)


@lru_cache(maxsize=64)
def _render_cached_slot_tag_pill_rgba(tag: str, color_hex: str, alpha: int) -> Any:
    """Pre-render anti-aliased RGBA corner badge (`Q!`, `Q?`, `미`, `₩`, `보`, `스`, `직`) once per color/alpha."""
    pw = 23 if len(tag) >= 2 else 19
    ph = 17
    p = ArgbPainter(pw, ph)
    bg_a = max(48, min(238, int(round(230 * (alpha / 255.0)))))
    p.rounded_panel(
        0,
        0,
        pw - 1,
        ph - 1,
        radius=3,
        fill="#0F1B20",
        fill_alpha=bg_a,
        outline=color_hex,
        outline_alpha=alpha,
        width=1,
    )
    p.text(pw // 2, ph // 2, tag, color=color_hex, alpha=alpha, size=11, bold=True, anchor="mm", return_bbox=False)
    return p.image


class FullSlotOverlayWindow:
    """Click-through transparent slot-priority border overlay (`WDA_EXCLUDEFROMCAPTURE`):
      - Primary Win32 backend (`_use_argb=True`): Single 32-bit Per-Pixel Premultiplied ARGB
        `ArgbOverlaySurface` (`UpdateLayeredWindow`, ZERO `LWA_COLORKEY` so Windows 11 DX12
        Independent Flip / MPO is never broken during chest looting or stash/shop browsing).
      - Fallback backend (`_use_argb=False`): Two-layer Tk Canvas when Pillow is unavailable.
    """

    def __init__(self, root: tk.Misc, *, future_alpha: int = FUTURE_LAYER_ALPHA):
        self.future_alpha = max(32, min(255, int(future_alpha)))
        self._use_argb = bool(sys.platform == "win32" and HAS_PIL)
        self._surface: ArgbOverlaySurface | None = (
            ArgbOverlaySurface("full_slot_argb", exclude_capture=True, lazy_hwnd=True)
            if self._use_argb
            else None
        )
        self.win: tk.Toplevel | None = None
        self.canvas: tk.Canvas | None = None
        self.future_win: tk.Toplevel | None = None
        self.future_canvas: tk.Canvas | None = None
        self._visible = False
        self._last_signature: tuple | None = None
        self._layer_alpha: dict[int, int] = {}
        self._layer_rect: dict[int, tuple[int, int, int, int]] = {}
        self._layer_shown: set[int] = set()
        if not self._use_argb:
            self.win, self.canvas = self._make_layer(root)
            self.future_win, self.future_canvas = self._make_layer(root)
            if sys.platform == "win32":
                self.api = _window_api()
                for w in (self.win, self.future_win):
                    w.attributes("-transparentcolor", _MASK)
                    w.update_idletasks()
            else:
                self.api = None
        else:
            self.api = None

    @staticmethod
    def _make_layer(root: tk.Misc) -> tuple[tk.Toplevel, tk.Canvas]:
        w = tk.Toplevel(root, bg=_MASK, takefocus=False)
        w.withdraw()
        w.overrideredirect(True)
        w.geometry("1x1")
        c = tk.Canvas(w, bg=_MASK, highlightthickness=0, borderwidth=0)
        c.pack(fill="both", expand=True)
        return w, c

    @property
    def visible(self) -> bool:
        return self._visible

    def _paint_layer(
        self,
        win: tk.Toplevel,
        canvas: tk.Canvas,
        marks: list[SlotOverlayMark],
        bounds: tuple[int, int, int, int],
        *,
        alpha: int = 255,
    ) -> bool:
        if not marks:
            self._layer_shown.discard(id(win))
            try:
                win.withdraw()
            except tk.TclError:
                pass
            return False

        left, top, width, height = bounds
        canvas.delete("all")
        min_x = min(m.x for m in marks)
        min_y = min(m.y for m in marks)
        max_x = max(m.x + m.w for m in marks)
        max_y = max(m.y + m.h for m in marks)
        ox = max(left, min_x)
        oy = max(top, min_y)
        ow = min(left + width, max_x) - ox
        oh = min(top + height, max_y) - oy
        if ow < 10 or oh < 10:
            self._layer_shown.discard(id(win))
            try:
                win.withdraw()
            except tk.TclError:
                pass
            return False

        canvas.configure(width=ow, height=oh)
        for m in marks:
            rx = m.x - ox
            ry = m.y - oy
            canvas.create_rectangle(
                rx + 2, ry + 2, rx + m.w - 3, ry + m.h - 3,
                outline=m.color, width=2, tags="mark",
            )
            if m.tag:
                pw = 22 if len(m.tag) >= 2 else 18
                canvas.create_rectangle(
                    rx + 3, ry + 3, rx + 3 + pw, ry + 19,
                    fill="#0F1B20", outline=m.color, width=1, tags="mark",
                )
                canvas.create_text(
                    rx + 3 + pw // 2, ry + 11,
                    text=m.tag, fill=m.color,
                    font=("맑은 고딕", -11, "bold"), tags="mark",
                )

        user = self.api
        hwnd = int(user.GetAncestor(win.winfo_id(), 2) or 0)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        # WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
        required = 0x08000000 | 0x80000 | 0x80 | 0x20
        cur_style = int(user.GetWindowLongW(hwnd, -20))
        if (cur_style & required) != required:
            user.SetWindowLongW(hwnd, -20, cur_style | required)
            if (int(user.GetWindowLongW(hwnd, -20)) & required) != required:
                self.hide()
                raise RuntimeError("클릭 통과 스타일을 적용할 수 없어 전체 슬롯 오버레이를 숨겼습니다.")
        # Apply color-key + per-layer alpha only when changed to avoid DWM layered-bitmap resets.
        eff_alpha = int(alpha) if alpha < 255 else 255
        if self._layer_alpha.get(hwnd) != eff_alpha:
            try:
                if eff_alpha < 255:
                    user.SetLayeredWindowAttributes(hwnd, 0x00FF00FF, eff_alpha, 0x03)
                else:
                    user.SetLayeredWindowAttributes(hwnd, 0x00FF00FF, 255, 0x01)
                self._layer_alpha[hwnd] = eff_alpha
            except Exception:
                pass
        exclude_from_capture(user, hwnd)
        win_key = id(win)
        was_shown = win_key in self._layer_shown
        rect_now = (ox, oy, ow, oh)
        if (not was_shown) or (self._layer_rect.get(win_key) != rect_now):
            flags = 0x10 | (0x40 if not was_shown else 0)
            if not user.SetWindowPos(hwnd, -1, ox, oy, ow, oh, flags):
                raise ctypes.WinError(ctypes.get_last_error())
            self._layer_rect[win_key] = rect_now
            self._layer_shown.add(win_key)
        return True

    def show(self, marks: tuple[SlotOverlayMark, ...], bounds: tuple[int, int, int, int]) -> None:
        if not marks:
            self.hide()
            return
        if sys.platform != "win32":
            raise RuntimeError("전체 슬롯 오버레이는 Windows에서만 사용할 수 있습니다.")
        left, top, width, height = bounds
        if width < 64 or height < 64:
            self.hide()
            return

        sig = (bounds, self.future_alpha, tuple((m.x, m.y, m.w, m.h, m.color, m.tag) for m in marks))
        if self._visible and sig == self._last_signature:
            return

        if self._use_argb and self._surface is not None:
            min_x = min(m.x for m in marks)
            min_y = min(m.y for m in marks)
            max_x = max(m.x + m.w for m in marks)
            max_y = max(m.y + m.h for m in marks)
            ox = max(left, min_x)
            oy = max(top, min_y)
            ow = min(left + width, max_x) - ox
            oh = min(top + height, max_y) - oy
            if ow < 10 or oh < 10:
                self.hide()
                return
            painter = ArgbPainter(ow, oh)
            sec_alpha = max(32, min(248, int(self.future_alpha)))
            for m in marks:
                rx = m.x - ox
                ry = m.y - oy
                if rx + m.w <= 2 or ry + m.h <= 2 or rx >= ow - 2 or ry >= oh - 2:
                    continue
                is_sec = m.tag in _SECONDARY_OVERLAY_TAGS
                m_alpha = sec_alpha if is_sec else 248
                painter.rect(
                    rx + 2,
                    ry + 2,
                    rx + m.w - 3,
                    ry + m.h - 3,
                    fill=None,
                    outline=m.color,
                    outline_alpha=m_alpha,
                    width=2,
                )
                if m.tag:
                    badge_im = _render_cached_slot_tag_pill_rgba(m.tag, m.color, m_alpha)
                    bx = max(0, min(ow - badge_im.width, rx + 3))
                    by = max(0, min(oh - badge_im.height, ry + 3))
                    painter.image.alpha_composite(badge_im, (bx, by))
            if self._surface.present(painter.image, x=ox, y=oy, global_alpha=255):
                self._visible = True
                self._last_signature = sig
            else:
                self.hide()
            return

        assert self.win is not None and self.canvas is not None
        assert self.future_win is not None and self.future_canvas is not None
        future_marks = [m for m in marks if m.tag in _SECONDARY_OVERLAY_TAGS]
        primary_marks = [m for m in marks if m.tag not in _SECONDARY_OVERLAY_TAGS]

        shown_primary = self._paint_layer(self.win, self.canvas, primary_marks, bounds, alpha=255)
        shown_future = self._paint_layer(
            self.future_win, self.future_canvas, future_marks, bounds, alpha=self.future_alpha,
        )
        self._visible = bool(shown_primary or shown_future)
        self._last_signature = sig if self._visible else None

    def hide(self) -> None:
        self._visible = False
        self._last_signature = None
        if self._surface is not None:
            self._surface.hide()
        self._layer_shown.clear()
        self._layer_rect.clear()
        for w in (self.win, self.future_win):
            if w is not None:
                try:
                    w.withdraw()
                except tk.TclError:
                    pass

    def destroy(self) -> None:
        self._visible = False
        if self._surface is not None:
            self._surface.destroy()
            self._surface = None
        for w in (self.win, self.future_win):
            if w is not None:
                try:
                    w.destroy()
                except tk.TclError:
                    pass


class OverlayToastWindow:
    """Brief, non-activating click-through toast pill rendered via PlayAssistant's native Win32 ARGB engine."""

    def __init__(self, root: tk.Misc):
        self.root = root
        self._use_argb = bool(sys.platform == "win32" and HAS_PIL)
        self._surface: ArgbOverlaySurface | None = ArgbOverlaySurface("toast") if self._use_argb else None
        self.win: tk.Toplevel | None = None
        self.canvas: tk.Canvas | None = None
        self._visible = False
        self._hide_job: str | None = None
        if not self._use_argb:
            self.win = tk.Toplevel(root, bg=_MASK, takefocus=False)
            self.win.withdraw()
            self.win.overrideredirect(True)
            self.win.geometry("1x1")
            self.canvas = tk.Canvas(self.win, bg=_MASK, highlightthickness=0, borderwidth=0)
            self.canvas.pack(fill="both", expand=True)
            if sys.platform == "win32":
                self.api = _window_api()
                self.win.attributes("-transparentcolor", _MASK)
                self.win.update_idletasks()

    @property
    def hwnd(self) -> int:
        return self._surface.hwnd if self._surface is not None else 0

    @property
    def visible(self) -> bool:
        return self._visible

    def show(
        self,
        text: str,
        *,
        bounds: tuple[int, int, int, int] | None = None,
        color: str = "#53F291",
        duration_ms: int = 2600,
    ) -> None:
        if sys.platform != "win32" or not text:
            return
        if self._hide_job is not None:
            try:
                self.root.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None

        msg = str(text).strip()[:96]
        if self._use_argb and self._surface is not None:
            probe = ArgbPainter(16, 16)
            txt_w, _txt_h = probe.measure_text(msg, size=13, bold=True)
            tw = max(220, min(660, txt_w + 38))
            th = 38
            p = ArgbPainter(tw, th)
            # Smooth rounded glass pill with anti-aliased border and glowing accent strip
            p.rounded_panel(
                0, 0, tw - 1, th - 1,
                radius=9, fill="#0D181E", fill_alpha=236, outline=color, outline_alpha=235, width=1,
            )
            p.rounded_panel(
                3, 5, 7, th - 6,
                radius=2, fill=color, fill_alpha=255, outline=None, width=0,
            )
            p.text(18, th // 2, msg, color="#F4F9FB", alpha=255, size=13, bold=True, anchor="lm")

            if bounds is not None:
                bx, by, bw, _bh = bounds
                ox = bx + max(12, (bw - tw) // 2)
                oy = by + 18
            else:
                sw = self.root.winfo_screenwidth()
                ox = max(12, (sw - tw) // 2)
                oy = 22
            if not self._surface.present(p.image, x=ox, y=oy, global_alpha=245):
                self.hide()
                return
            self._visible = True
            if duration_ms > 0:
                self._hide_job = self.root.after(duration_ms, self.hide)
            return

        assert self.canvas is not None and self.win is not None
        canvas = self.canvas
        canvas.delete("all")
        tid = canvas.create_text(
            18, 18, text=msg, anchor="w", fill="#F4F9FB",
            font=("맑은 고딕", -13, "bold"), tags="toast",
        )
        bb = canvas.bbox(tid) or (18, 8, 220, 28)
        tw = max(210, min(640, (bb[2] - bb[0]) + 32))
        th = 36
        canvas.create_rectangle(0, 0, tw - 1, th - 1, fill="#111E24", outline=color, width=1, tags="toast")
        canvas.create_rectangle(0, 0, 5, th, fill=color, outline="", tags="toast")
        canvas.tag_raise(tid)
        canvas.configure(width=tw, height=th)

        if bounds is not None:
            bx, by, bw, _bh = bounds
            ox = bx + max(12, (bw - tw) // 2)
            oy = by + 18
        else:
            sw = self.win.winfo_screenwidth()
            ox = max(12, (sw - tw) // 2)
            oy = 22

        user = self.api
        hwnd = user.GetAncestor(self.win.winfo_id(), 2)
        if not hwnd or not enforce_clickthrough_hwnd(hwnd):
            self.hide()
            return
        user.SetWindowPos(hwnd, -1, ox, oy, tw, th, 0x10 | 0x40)
        self._visible = True
        if duration_ms > 0:
            self._hide_job = self.root.after(duration_ms, self.hide)

    def hide(self) -> None:
        self._visible = False
        if self._hide_job is not None:
            try:
                self.root.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None
        if self._surface is not None:
            self._surface.hide()
        if self.win is not None:
            try:
                self.win.withdraw()
            except tk.TclError:
                pass

    def destroy(self) -> None:
        self.hide()
        if self._surface is not None:
            self._surface.destroy()
            self._surface = None
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass


class FullSlotOverlaySession:
    """Event/change-driven background analyzer + overlay coordinator for v0.7.5.

    Tick from the Tk main loop (e.g. every 250ms). Zero work when HUNGER is inactive or screen is static.
    """

    def __init__(
        self,
        store,
        target,
        overlay: FullSlotOverlayWindow,
        high_price: int,
        status: Callable[[str], None],
        *,
        interval_sec: float = 0.95,
        idle_interval_sec: float = 1.8,
        show_neutral: bool = False,
        capture_fn: Callable[..., Any] | None = None,
        engine=None,
        on_analysis: Callable[[ScreenAnalysis, tuple[int, int, int, int]], None] | None = None,
        is_busy_fn: Callable[[], bool] | None = None,
        frame_broker: SharedFrameBroker | None = None,
    ):
        self.store = store
        self.target = target
        self.overlay = overlay
        self.high_price = high_price
        self.status = status
        self.interval_sec = max(0.35, float(interval_sec))
        self.idle_interval_sec = max(self.interval_sec, float(idle_interval_sec))
        self.show_neutral = bool(show_neutral)
        self.capture_fn = capture_fn or capture_window_region_bgr_fast
        self.frame_broker = frame_broker
        self.engine = engine or (VisionV2Engine(store, high_price=high_price, allow_ocr_fallback=False) if HAS_OPENCV else None)
        self.on_analysis = on_analysis
        self.is_busy_fn = is_busy_fn

        self.closed = False
        self.generation = 0
        self._next_check = 0.0
        self._suppressed_until = 0.0
        self._last_fp = ""
        self._last_thumb = None
        self._last_epoch = -1
        self._last_cache_ver = -1
        self._last_db_changes = -1
        self._last_lib_ver = -1
        self._unchanged_streak = 0
        self._empty_marks_streak = 0
        self._pending: tuple[int, int, tuple[int, int, int, int], queue.SimpleQueue] | None = None
        self.last_analysis: ScreenAnalysis | None = None
        self.last_marks: tuple[SlotOverlayMark, ...] = ()
        self.stats = {"captures": 0, "skipped_unchanged": 0, "analyses": 0, "marks_shown": 0}

    def close(self) -> None:
        self.closed = True
        self.generation += 1
        self._pending = None
        self.overlay.hide()

    def _invalidate(self) -> None:
        self.generation += 1
        self._pending = None
        self._last_fp = ""
        self._last_thumb = None
        self.overlay.hide()

    def suppress_for(self, duration_sec: float = 0.65, *, now: float | None = None) -> None:
        """Immediately hide full-slot borders & suppress re-scan briefly (e.g. Tab/Esc menu close)."""
        cur = time.monotonic() if now is None else float(now)
        self._invalidate()
        self.last_marks = ()
        self._unchanged_streak = 0
        until = cur + max(0.0, float(duration_sec))
        self._suppressed_until = max(self._suppressed_until, until)
        self._next_check = max(self._next_check, until)

    def _submit(
        self,
        hwnd: int,
        bounds: tuple[int, int, int, int],
        *,
        cursor_pt: tuple[int, int] | None = None,
    ) -> None:
        if self.engine is None:
            return
        self.generation += 1
        gen = self.generation
        epoch = getattr(self.store, "profile_epoch", 0)
        q: queue.SimpleQueue = queue.SimpleQueue()
        self._pending = (gen, epoch, bounds, q)
        prev_fp = self._last_fp
        prev_thumb = self._last_thumb
        cur_lib_ver = getattr(self.store, "icon_template_version", self.store.db.total_changes)
        force_reval = (
            epoch != self._last_epoch
            or getattr(self.store, "_cache_version", 0) != self._last_cache_ver
            or cur_lib_ver != self._last_lib_ver
        )

        # Reload learned templates ONLY when icon/template settings actually changed
        # (prevents 115ms reload & 800ms layout-cache invalidation on capacity/quest/stash writes!).
        if cur_lib_ver != self._last_lib_ver:
            self.engine.library.reload()
            self._last_lib_ver = cur_lib_ver
        eng_ver = getattr(self.engine.library, "version", cur_lib_ver)
        takes_cursor = bool(
            VisionV2Engine is not None and isinstance(self.engine, VisionV2Engine)
        )

        def _run_analyze(img: Any) -> ScreenAnalysis:
            if takes_cursor:
                return self.engine.analyze_screen(
                    img,
                    evaluate_hints=False,
                    use_cache=True,
                    read_qty=False,
                    read_bag_qty=True,
                    cursor_pt=cursor_pt,
                )
            return self.engine.analyze_screen(
                img, evaluate_hints=False, use_cache=True, read_qty=False, read_bag_qty=True
            )

        def run() -> None:
            try:
                if self.frame_broker is not None:
                    if self.frame_broker.is_hover_busy():
                        q.put(("unchanged", None, prev_fp))
                        return
                    snap = self.frame_broker.get_frame(hwnd, bounds)
                    if snap is None:
                        q.put(("inactive", None, ""))
                        return
                    bgr = snap.bgr
                    thumb = frame_thumbnail_u8(bgr, size=(64, 36))
                    if not force_reval and is_thumbnail_visually_same(
                        thumb, prev_thumb, max_mean_diff=2.2, max_p98_diff=14.0
                    ):
                        q.put(("unchanged", thumb, prev_fp))
                        return
                    fp = frame_fingerprint(thumb if thumb is not None else bgr)
                    if fp and fp == prev_fp and not force_reval:
                        q.put(("unchanged", thumb, fp))
                        return
                    analysis, _hit = self.frame_broker.get_or_analyze_layout(
                        snap,
                        _run_analyze,
                        engine_version=eng_ver,
                    )
                    q.put(("ok", (analysis, thumb), fp))
                    return

                bgr = self.capture_fn(bounds, expected_hwnd=hwnd)
                if bgr is None:
                    q.put(("inactive", None, ""))
                    return
                thumb = frame_thumbnail_u8(bgr, size=(64, 36))
                if not force_reval and is_thumbnail_visually_same(
                    thumb, prev_thumb, max_mean_diff=2.2, max_p98_diff=14.0
                ):
                    q.put(("unchanged", thumb, prev_fp))
                    return
                fp = frame_fingerprint(thumb if thumb is not None else bgr)
                if fp and fp == prev_fp and not force_reval:
                    q.put(("unchanged", thumb, fp))
                    return
                # Skip 114-slot stash digit OCR (read_qty=False), while reading pure-NumPy bag stack qty (<0.8ms).
                analysis = _run_analyze(bgr)
                q.put(("ok", (analysis, thumb), fp))
            except Exception as exc:
                q.put(("error", exc, ""))

        threading.Thread(target=run, daemon=True, name="FullSlotOverlayWorker").start()

    def _receive(self, active_sample) -> None:
        assert self._pending is not None
        gen, epoch, bounds, q = self._pending
        try:
            kind, payload, fp = q.get_nowait()
        except queue.Empty:
            return
        self._pending = None

        if self.closed or gen != self.generation or epoch != getattr(self.store, "profile_epoch", 0):
            return
        if active_sample is None or active_sample.bounds != bounds:
            self.overlay.hide()
            return

        if kind == "inactive":
            self.overlay.hide()
            return
        if kind == "unchanged":
            if payload is not None:
                self._last_thumb = payload
            self.stats["captures"] += 1
            self.stats["skipped_unchanged"] += 1
            self._unchanged_streak = min(10, self._unchanged_streak + 1)
            return
        if kind == "error":
            self.overlay.hide()
            self._unchanged_streak = 0
            _LOG.error("Full-slot overlay worker error: %s", payload)
            self.status(f"전체 슬롯 분석 오류: {payload}")
            return

        if isinstance(payload, tuple) and len(payload) == 2:
            analysis, new_thumb = payload
            self._last_thumb = new_thumb
        else:
            analysis = payload
        self.stats["captures"] += 1
        self.stats["analyses"] += 1
        self._unchanged_streak = 0
        self._last_fp = fp
        self._last_epoch = epoch
        self.last_analysis = analysis
        # Auto-record clean unobstructed bag capacity BEFORE snapshotting total_changes so it won't trigger a spurious re-analysis!
        try:
            bag_g = next((g for g in analysis.grids if g.region == "bag"), None)
            if bag_g is not None and len(bag_g.cells) >= 4:
                b_occ = sum(1 for c in bag_g.cells if c.blocked or c.occluded)
                if b_occ == 0:
                    b_used = sum(1 for c in bag_g.cells if not c.empty and not c.blocked and not c.occluded)
                    from stash_planner import record_observed_capacities

                    record_observed_capacities(
                        self.store, bag_capacity=len(bag_g.cells), bag_used=b_used, persist_used=False
                    )
        except Exception:
            pass
        self._last_cache_ver = getattr(self.store, "_cache_version", 0)
        self._last_db_changes = self.store.db.total_changes
        try:
            SHARED_INVENTORY_MIRROR.record_analysis(
                analysis,
                profile_id=int(getattr(self.store, "active_profile_id", 1)),
                source="live_overlay",
            )
        except Exception:
            pass

        marks = build_slot_marks(
            self.store,
            analysis,
            bounds,
            high_price=self.high_price,
            show_neutral=self.show_neutral,
        )
        if marks:
            self._empty_marks_streak = 0
            self.last_marks = marks
            self.overlay.show(marks, bounds)
            self.stats["marks_shown"] = len(marks)
            q_cnt = sum(1 for m in marks if m.tag in ("Q!", "Q?"))
            f_cnt = sum(1 for m in marks if m.tag == "미")
            v_cnt = sum(1 for m in marks if m.tag == "₩")
            s_cnt = sum(1 for m in marks if m.tag == "스")
            p_cnt = sum(1 for m in marks if m.tag == "직")
            self.status(
                f"전체 슬롯 표시 중 ({analysis.screen_type}) · 강조 {len(marks)}칸 "
                f"[Q {q_cnt} / 미래 {f_cnt} / 고가 {v_cnt} / 스킨 {s_cnt} / 직업 {p_cnt}] · {analysis.elapsed_ms:.0f}ms"
            )
            _LOG.info(
                "Full-slot overlay shown: screen=%s marks=%d (Q=%d future=%d val=%d skin=%d prof=%d) %.1fms",
                analysis.screen_type, len(marks), q_cnt, f_cnt, v_cnt, s_cnt, p_cnt, analysis.elapsed_ms,
            )
        else:
            self._empty_marks_streak += 1
            has_open_tooltip = getattr(analysis, "tooltip", None) is not None
            if self.overlay.visible and has_open_tooltip and self._empty_marks_streak <= 1:
                # Hold existing slot borders through 1 transient tooltip-occlusion frame to prevent blink
                pass
            else:
                self.last_marks = ()
                self.overlay.hide()
                self.stats["marks_shown"] = 0
        if self.on_analysis is not None:
            self.on_analysis(analysis, bounds)

    def tick(self, now: float) -> None:
        if self.closed:
            return
        if now < self._suppressed_until:
            if self.overlay.visible or self._pending is not None:
                self._invalidate()
            return
        sample = self.target()
        if sample is None:
            if self.overlay.visible or self._pending is not None:
                self._invalidate()
            return
        if self._pending is not None:
            self._receive(sample)
            return
        if now >= self._next_check:
            if self.is_busy_fn is not None and self.is_busy_fn():
                # Pause full-slot capture while Hover OCR is actively running to prevent CPU spikes.
                self._next_check = now + 0.35
                return
            delay = self.idle_interval_sec if self._unchanged_streak >= 2 else self.interval_sec
            self._next_check = now + delay
            pt = getattr(sample, "point", None)
            local_pt = (
                (int(pt[0] - sample.bounds[0]), int(pt[1] - sample.bounds[1]))
                if (pt is not None and len(pt) == 2 and len(sample.bounds) == 4)
                else None
            )
            self._submit(sample.hwnd, sample.bounds, cursor_pt=local_pt)
