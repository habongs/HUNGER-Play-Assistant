"""Compact translucent bottom-right Hotkey Cheat-Sheet HUD (v1.0.3).

Game-UX & EAC-safe guarantees:
  - 100% click-through (WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW)
    with smooth whole-window alpha translucency (LWA_ALPHA 0x02, default 58%, configurable 20%~95%).
  - Completely invisible to screen capture / BitBlt / OCR via WDA_EXCLUDEFROMCAPTURE (0x11).
  - Anchored unobtrusively at the bottom-right corner of the active HUNGER window (above the game's
    bottom 52px footer bar) and automatically hidden the instant HUNGER loses foreground or the user
    toggles the Hotkey HUD OFF (0% rendering when hidden).
  - Dynamically reflects the live Radial Wheel trigger key (including Mouse Back / Mouse Forward)
    and live item-overlay ON/OFF state.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import sys
import tkinter as tk
from typing import Callable

from core.hud_context import HUD_CONTEXT_HEADERS
from hover_border import _window_api, exclude_from_capture
from core.win32_window import get_active_window_bounds

HOTKEY_HUD_ENABLED_KEY = "overlay.hotkey_hud.v1"
HOTKEY_HUD_ALPHA_KEY = "overlay.hotkey_hud_alpha.v1"
DEFAULT_HOTKEY_HUD_ENABLED = True
DEFAULT_HOTKEY_HUD_ALPHA_PCT = 58

_BG = "#0A1216"
_BORDER = "#243A46"
_BADGE_BG = "#14232B"
_BADGE_BORDER = "#2F4C5B"
_FG = "#ECF5F7"
_MUTED = "#92ABB6"
_DIM = "#6A838E"
_GREEN = "#53F291"
_AMBER = "#FBBF24"
_CYAN = "#38BDF8"
_TEAL = "#14B8A6"
_VIOLET = "#C084FC"


@dataclass(frozen=True)
class HotkeyHudEntry:
    key: str
    label: str
    accent: str
    active: bool = False


def build_hotkey_hud_entries(
    *,
    radial_short: str,
    overlay_on: bool,
    context: str = "default",
) -> tuple[HotkeyHudEntry, ...]:
    """Return context-aware zero-conflict hotkey rows for the corner cheat-sheet."""
    r_clean = (radial_short or "").strip()
    has_radial = bool(r_clean and r_clean.upper() != "OFF")

    if context == "map":
        rows = [
            HotkeyHudEntry("]", "지도 핀 닫기", _CYAN, active=True),
            HotkeyHudEntry("Esc", "오버레이 숨김", _AMBER, active=True),
            HotkeyHudEntry("F5", "퀘스트 동기화", _DIM),
        ]
        if has_radial:
            rows.append(HotkeyHudEntry(r_clean, "라디얼 휠 (꾹)", _VIOLET))
        return tuple(rows)

    if context == "growth":
        rows = [
            HotkeyHudEntry("[", "성장 스캔 닫기", _TEAL, active=True),
            HotkeyHudEntry("Esc", "오버레이 숨김", _AMBER, active=True),
            HotkeyHudEntry("F6", "아이템 오버레이", _DIM),
        ]
        if has_radial:
            rows.append(HotkeyHudEntry(r_clean, "라디얼 휠 (꾹)", _VIOLET))
        return tuple(rows)

    inv_active = context == "inventory"
    rows = [
        HotkeyHudEntry(
            "F6",
            "오버레이 ON" if overlay_on else "오버레이 대기",
            _GREEN if overlay_on else _AMBER,
            active=inv_active,
        ),
        HotkeyHudEntry("F5", "퀘스트 동기화", _GREEN if not inv_active else _MUTED),
        HotkeyHudEntry("[", "성장 · 경험치 · 직업", _TEAL if not inv_active else _MUTED),
        HotkeyHudEntry("]", "지도 퀘스트 핀", _CYAN if not inv_active else _MUTED),
    ]
    if has_radial:
        rows.append(
            HotkeyHudEntry(
                r_clean,
                "라디얼 (창고 스캔)" if inv_active else "라디얼 휠 (꾹)",
                _VIOLET,
                active=inv_active,
            )
        )
    return tuple(rows)


def compute_corner_geometry(
    game_bounds: tuple[int, int, int, int],
    card_w: int,
    card_h: int,
    *,
    margin_right: int = 18,
    margin_bottom: int = 62,
) -> tuple[int, int]:
    """Compute bottom-right anchor coordinates inside the game window, clearing the game footer bar."""
    gx, gy, gw, gh = game_bounds
    x = max(gx + 8, gx + gw - card_w - margin_right)
    y = max(gy + 8, gy + gh - card_h - margin_bottom)
    return int(x), int(y)


def clamp_hud_alpha_pct(raw) -> int:
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_HOTKEY_HUD_ALPHA_PCT
    return max(20, min(95, val))


class HotkeyHudWindow:
    """Click-through, capture-excluded, smoothly translucent bottom-right hotkey legend."""

    def __init__(self, root: tk.Misc):
        self.root = root
        self.win = tk.Toplevel(root, bg=_BG, takefocus=False)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.geometry("1x1")
        self.canvas = tk.Canvas(self.win, bg=_BG, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)
        self._visible = False
        self._alpha_pct = DEFAULT_HOTKEY_HUD_ALPHA_PCT
        self._last_sig: tuple | None = None
        self._last_geom: tuple[int, int, int, int] | None = None
        if sys.platform == "win32":
            self.api = _window_api()
            self.win.update_idletasks()
        else:
            self.api = None

    @property
    def visible(self) -> bool:
        return self._visible

    @property
    def alpha_pct(self) -> int:
        return self._alpha_pct

    def show(
        self,
        game_bounds: tuple[int, int, int, int],
        entries: tuple[HotkeyHudEntry, ...],
        *,
        overlay_on: bool = False,
        alpha_pct: int = DEFAULT_HOTKEY_HUD_ALPHA_PCT,
        context: str = "default",
    ) -> None:
        pct = clamp_hud_alpha_pct(alpha_pct)
        self._alpha_pct = pct
        card_w = 216
        row_h = 20
        header_h = 24
        pad_y = 8
        card_h = header_h + len(entries) * row_h + pad_y
        px, py = compute_corner_geometry(game_bounds, card_w, card_h)

        sig = (entries, bool(overlay_on), context)
        need_draw = (not self._visible) or (sig != self._last_sig)
        geom = (px, py, card_w, card_h)

        if need_draw:
            self._render(card_w, card_h, entries, overlay_on=overlay_on, context=context)
            self._last_sig = sig

        if sys.platform != "win32":
            self._visible = True
            self._last_geom = geom
            return

        user = self.api
        hwnd = user.GetAncestor(self.win.winfo_id(), 2)
        if not hwnd:
            self.hide()
            return
        # WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
        required = 0x08000000 | 0x80000 | 0x80 | 0x20
        cur_ex = user.GetWindowLongW(hwnd, -20)
        if (cur_ex & required) != required:
            user.SetWindowLongW(hwnd, -20, cur_ex | required)
            if (user.GetWindowLongW(hwnd, -20) & required) != required:
                self.hide()
                raise RuntimeError("클릭 통과 스타일을 적용할 수 없어 단축키 안내 HUD를 숨겼습니다.")
        exclude_from_capture(user, hwnd)
        alpha_byte = max(40, min(245, int(round(pct * 2.55))))
        ctypes.windll.user32.SetLayeredWindowAttributes(hwnd, 0, alpha_byte, 0x02)  # LWA_ALPHA
        if (not self._visible) or (geom != self._last_geom):
            user.SetWindowPos(hwnd, -1, px, py, card_w, card_h, 0x10 | 0x40)
            self._last_geom = geom
        self._visible = True

    def _render(
        self,
        w: int,
        h: int,
        entries: tuple[HotkeyHudEntry, ...],
        *,
        overlay_on: bool,
        context: str = "default",
    ) -> None:
        c = self.canvas
        c.delete("all")
        c.configure(width=w, height=h)

        # Dark glass frame + subtle top accent hairline
        c.create_rectangle(0, 0, w - 1, h - 1, fill=_BG, outline=_BORDER, width=1)
        c.create_rectangle(1, 1, w - 2, 3, fill=_GREEN if overlay_on else _AMBER, outline="")

        # Context-aware compact header
        hdr = HUD_CONTEXT_HEADERS.get(context, HUD_CONTEXT_HEADERS["default"])
        c.create_text(10, 14, text=hdr, anchor="w", fill=_CYAN if context != "default" else _MUTED, font=("맑은 고딕", -10, "bold"))
        st_txt = "● ON" if overlay_on else "● 대기"
        c.create_text(
            w - 10, 14, text=st_txt, anchor="e",
            fill=_GREEN if overlay_on else _AMBER, font=("맑은 고딕", -10, "bold"),
        )
        c.create_line(8, 24, w - 8, 24, fill="#192A33")

        # Aligned keycap badge + concise action label (highlighted when contextually active)
        y = 28
        for ent in entries:
            key_w = max(34, min(74, 14 + len(ent.key) * 8))
            c.create_rectangle(
                9, y + 1, 9 + key_w, y + 17,
                fill="#1A313D" if ent.active else _BADGE_BG,
                outline=ent.accent if ent.active else _BADGE_BORDER,
                width=1,
            )
            c.create_text(
                9 + key_w // 2, y + 9, text=ent.key,
                fill=ent.accent, font=("맑은 고딕", -10, "bold"),
            )
            c.create_text(
                15 + key_w, y + 9, text=ent.label, anchor="w",
                fill="#FFFFFF" if ent.active else _FG,
                font=("맑은 고딕", -10, "bold" if ent.active else "normal"),
            )
            y += 20

    def hide(self) -> None:
        self._visible = False
        self._last_geom = None
        try:
            self.win.withdraw()
        except tk.TclError:
            pass

    def destroy(self) -> None:
        self.hide()
        try:
            self.win.destroy()
        except tk.TclError:
            pass


class HotkeyHudController:
    """Lightweight foreground-only lifecycle manager for the bottom-right Hotkey Cheat-Sheet HUD."""

    def __init__(
        self,
        root: tk.Misc,
        *,
        enabled: bool = DEFAULT_HOTKEY_HUD_ENABLED,
        alpha_pct: int = DEFAULT_HOTKEY_HUD_ALPHA_PCT,
        radial_short_provider: Callable[[], str],
        overlay_on_provider: Callable[[], bool],
        target_provider: Callable[[], object] | None = None,
        window_provider: Callable[[object], tuple[int, tuple[int, int, int, int]] | None] | None = None,
        context_provider: Callable[[], str] | None = None,
    ):
        self.root = root
        self._enabled = bool(enabled)
        self._alpha_pct = clamp_hud_alpha_pct(alpha_pct)
        self._radial_short_provider = radial_short_provider
        self._overlay_on_provider = overlay_on_provider
        self._target_provider = target_provider or (lambda: None)
        self._window_provider = window_provider or get_active_window_bounds
        self._context_provider = context_provider or (lambda: "default")
        self.window = HotkeyHudWindow(root)
        self._poll_job: str | None = None
        self._destroyed = False
        if self._enabled:
            self._schedule(450)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def alpha_pct(self) -> int:
        return self._alpha_pct

    @property
    def visible(self) -> bool:
        return self.window.visible

    def configure(self, *, enabled: bool | None = None, alpha_pct: int | None = None) -> None:
        if self._destroyed:
            return
        if enabled is not None:
            self._enabled = bool(enabled)
        if alpha_pct is not None:
            self._alpha_pct = clamp_hud_alpha_pct(alpha_pct)
        if not self._enabled:
            self._cancel_poll()
            self.window.hide()
            return
        self.refresh_now()
        self._schedule(450)

    def refresh_now(self) -> bool:
        if self._destroyed or not self._enabled:
            self.window.hide()
            return False
        win_info = self._window_provider(self._target_provider())
        if win_info is None:
            self.window.hide()
            return False
        _hwnd, bounds = win_info
        if bounds[2] < 360 or bounds[3] < 240:
            self.window.hide()
            return False
        overlay_on = bool(self._overlay_on_provider())
        ctx = self._context_provider() or "default"
        entries = build_hotkey_hud_entries(
            radial_short=self._radial_short_provider(),
            overlay_on=overlay_on,
            context=ctx,
        )
        self.window.show(bounds, entries, overlay_on=overlay_on, alpha_pct=self._alpha_pct, context=ctx)
        return True

    def _schedule(self, delay_ms: int) -> None:
        self._cancel_poll()
        if self._destroyed or not self._enabled:
            return
        self._poll_job = self.root.after(delay_ms, self._tick)

    def _cancel_poll(self) -> None:
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None

    def _tick(self) -> None:
        self._poll_job = None
        if self._destroyed or not self._enabled:
            return
        try:
            self.refresh_now()
        except Exception:
            self.window.hide()
        self._schedule(450)

    def hide(self) -> None:
        self.window.hide()

    def destroy(self) -> None:
        self._destroyed = True
        self._enabled = False
        self._cancel_poll()
        self.window.destroy()
