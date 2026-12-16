"""Opt-in click-through, full-hide Growth Guide overlay for verified Mastery nodes only.

Safety & design rules:
- Strictly scoped to Mastery menu (`card.menu_only == 'growth'`) — never shown on Mastery Overview
  or unverified screens, and uses build colors completely distinct from quest borders.
- Transparent, click-through (`WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT`),
  full-hide via `withdraw()` (protects Independent Flip / game framerate).
- Immediately hides on Esc, explicit Hide, target game window losing focus, profile switch,
  or GrowthWindow closing.
- Zero auto-input, zero combat helpers, zero continuous screen capture or OCR.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import tkinter as tk

from hover_border import exclude_from_capture


_MASK = "#ff00ff"
_CARD_BG = "#111c21"


def _win_user32():
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetAncestor.restype = wintypes.HWND
    user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    user.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user.GetForegroundWindow.restype = wintypes.HWND
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    try:
        user.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        user.SetWindowDisplayAffinity.restype = wintypes.BOOL
    except AttributeError:
        pass
    return user


class GrowthOverlay:
    """Click-through, full-hide Tk overlay showing verified Mastery node build guidance."""

    def __init__(self, root, *, foreground_checker=None):
        self.root = root
        self._fg_checker = foreground_checker
        self._watch_timer = None
        self._bound_hwnd: int | None = None
        self.visible = False
        self.current_skill_id: str | None = None

        self.win = tk.Toplevel(root, bg=_MASK, takefocus=False)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.geometry("1x1")
        self.canvas = tk.Canvas(self.win, bg=_MASK, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)

        self.api = None
        if sys.platform == "win32":
            self.api = _win_user32()
            self.win.attributes("-transparentcolor", _MASK)
            self.win.update_idletasks()

    def show_card(
        self,
        card,
        bounds: tuple[int, int, int, int] | None = None,
        *,
        hwnd: int | None = None,
        profile_tag: str = "",
        auto_hide_ms: int = 10_000,
    ) -> bool:
        """Display the overlay ONLY for a verified growth card (`card.menu_only == 'growth'`)."""
        self.hide()
        if card is None or getattr(card, "menu_only", None) != "growth":
            return False

        canvas = self.canvas
        canvas.delete("all")

        box_w = 390
        y = 10
        header = f"[성장 가이드 · 숙련 전용]{(' · ' + profile_tag) if profile_tag else ''}"
        lines = [
            (header, ("맑은 고딕", -12, "bold"), "#94a3b8"),
            (card.title, ("맑은 고딕", -16, "bold"), "#f4faf7"),
            (card.priority_label, ("맑은 고딕", -14, "bold"), card.color_hex),
            (f"현재→목표: {card.rank_text}", ("맑은 고딕", -13), "#d3dfdf"),
            (f"필요 조건: {card.prereq_text}", ("맑은 고딕", -13), "#d3dfdf"),
            (f"추천 이유: {card.reason}", ("맑은 고딕", -13), "#cbd5e1"),
        ]
        for text, font, fg in lines:
            tid = canvas.create_text(
                16, y, anchor="nw", text=text, fill=fg, font=font, width=box_w - 28, tags="card"
            )
            bbox = canvas.bbox(tid)
            if bbox:
                y = bbox[3] + 4

        for bname, col, lbl in getattr(card, "compare_badges", ()):
            tid = canvas.create_text(
                16,
                y,
                anchor="nw",
                text=f"■ {bname}: {lbl}",
                fill=col,
                font=("맑은 고딕", -12, "bold"),
                width=box_w - 28,
                tags="card",
            )
            bbox = canvas.bbox(tid)
            if bbox:
                y = bbox[3] + 3

        ch = max(120, y + 10)
        cw = box_w
        panel = canvas.create_rectangle(
            1, 1, cw - 2, ch - 2, fill=_CARD_BG, outline=card.color_hex, width=3, tags="card"
        )
        canvas.tag_lower(panel)
        canvas.create_rectangle(0, 0, 6, ch, fill=card.color_hex, outline="", tags="card")

        if bounds is not None:
            left, top, width, height = bounds
            ox = left + max(16, width - cw - 24)
            oy = top + max(64, int(height * 0.12))
        else:
            ox, oy = 60, 80

        if sys.platform == "win32" and self.api is not None:
            user = self.api
            root_hwnd = user.GetAncestor(self.win.winfo_id(), 2)
            if root_hwnd:
                # WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
                required = 0x08000000 | 0x80000 | 0x80 | 0x20
                user.SetWindowLongW(root_hwnd, -20, user.GetWindowLongW(root_hwnd, -20) | required)
                exclude_from_capture(user, root_hwnd)
                self.win.geometry(f"{cw}x{ch}+{ox}+{oy}")
                self.win.deiconify()
                # HWND_TOPMOST (-1), SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_FRAMECHANGED
                user.SetWindowPos(root_hwnd, -1, ox, oy, cw, ch, 0x0010 | 0x0040 | 0x0020)
        else:
            self.win.geometry(f"{cw}x{ch}+{ox}+{oy}")
            self.win.deiconify()

        self.visible = True
        self.current_skill_id = card.skill_id
        self._bound_hwnd = hwnd
        self._start_watch(auto_hide_ms)
        return True

    def _is_bound_window_active(self) -> bool:
        if self._bound_hwnd is None:
            return True
        if self._fg_checker is not None:
            return bool(self._fg_checker(self._bound_hwnd))
        if sys.platform != "win32" or self.api is None:
            return True
        fg = int(self.api.GetForegroundWindow() or 0)
        if fg != int(self._bound_hwnd):
            return False
        if not self.api.IsWindowVisible(self._bound_hwnd) or self.api.IsIconic(self._bound_hwnd):
            return False
        return True

    def _start_watch(self, auto_hide_ms: int) -> None:
        self._cancel_watch()
        remaining = [max(500, int(auto_hide_ms))]

        def tick():
            self._watch_timer = None
            if not self.visible:
                return
            remaining[0] -= 250
            if remaining[0] <= 0 or not self._is_bound_window_active():
                self.hide()
                return
            if self.win.winfo_exists():
                self._watch_timer = self.root.after(250, tick)

        if self.win.winfo_exists():
            self._watch_timer = self.root.after(250, tick)

    def _cancel_watch(self) -> None:
        if self._watch_timer is not None:
            try:
                self.root.after_cancel(self._watch_timer)
            except Exception:
                pass
            self._watch_timer = None

    def hide(self) -> None:
        self._cancel_watch()
        self.visible = False
        self.current_skill_id = None
        self._bound_hwnd = None
        if self.win.winfo_exists():
            self.win.withdraw()

    def close(self) -> None:
        self.hide()
        if self.win.winfo_exists():
            self.win.destroy()
