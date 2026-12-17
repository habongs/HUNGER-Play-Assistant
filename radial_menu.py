"""Clickless 6-slice Hold-and-Release Radial Action Wheel (v1.0.1).

Game-UX & EAC-safe design:
  - Triggered via official Win32 RegisterHotKey (ZERO WH_KEYBOARD_LL / WH_MOUSE_LL low-level hooks).
  - 100% click-through (WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW)
    and invisible to BitBlt capture (WDA_EXCLUDEFROMCAPTURE 0x11) for its ENTIRE lifetime.
  - Zero focus theft and zero mouse click interception:
      * Hold trigger key (default `\\` backslash) -> wheel opens centered at the cursor.
      * Flick cursor >= 34 px toward any of the 6 slices and release trigger key -> executes immediately.
      * Release inside center deadzone -> cancels cleanly (or enters brief Tap-Select mode on a quick tap < 260ms,
        where aiming + pressing trigger key once more executes and Esc / 6s idle cancels).
  - 0% background CPU when hidden; 16ms cursor-angle poll runs ONLY while the wheel is open.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import math
import sys
import time
import tkinter as tk
from typing import Callable

from core.app_log import get_logger
from hover_border import _MASK, _window_api, exclude_from_capture

_LOG = get_logger("radial_menu")

RADIAL_KEY_SETTING = "overlay.radial_key.v1"
DEFAULT_RADIAL_KEY = "backslash"

RADIAL_KEY_PRESETS: dict[str, dict] = {
    "backslash": {"label": "\\ (백슬래시 · 기본)", "short": "\\", "vk": 0xDC, "mod": 0, "kind": "keyboard", "tk_seq": "<backslash>"},
    "mouse_back": {"label": "마우스 뒤로가기 (MB4 · 추천)", "short": "마우스 뒤로", "vk": 0x05, "mod": 0, "kind": "mouse", "tk_seq": ""},
    "mouse_forward": {"label": "마우스 앞으로가기 (MB5)", "short": "마우스 앞으로", "vk": 0x06, "mod": 0, "kind": "mouse", "tk_seq": ""},
    "grave": {"label": "~ / ` (물결 키)", "short": "~", "vk": 0xC0, "mod": 0, "kind": "keyboard", "tk_seq": "<grave>"},
    "f4": {"label": "F4 (창고 스캔 기본키와 공유 주의)", "short": "F4", "vk": 0x73, "mod": 0, "kind": "keyboard", "tk_seq": "<F4>"},
    "f3": {"label": "F3", "short": "F3", "vk": 0x72, "mod": 0, "kind": "keyboard", "tk_seq": "<F3>"},
    "alt_q": {"label": "Alt + Q (게임 Alt 회피 주의)", "short": "Alt+Q", "vk": 0x51, "mod": 0x0001, "kind": "keyboard", "tk_seq": "<Alt-q>"},
    "alt_e": {"label": "Alt + E (게임 Alt 회피 주의)", "short": "Alt+E", "vk": 0x45, "mod": 0x0001, "kind": "keyboard", "tk_seq": "<Alt-e>"},
    "off": {"label": "사용 안 함 (OFF)", "short": "OFF", "vk": 0, "mod": 0, "kind": "off", "tk_seq": ""},
}


def is_mouse_radial_key(key_name: str | None) -> bool:
    preset = RADIAL_KEY_PRESETS.get(normalize_radial_key(key_name), {})
    return preset.get("kind") == "mouse"

_WHEEL_R = 148
_HUB_R = 44
_DEADZONE_R = 36
_CANVAS_W = 340
_CANVAS_H = 368
_CX = _CANVAS_W // 2
_CY = 166

_PIE_BG = "#0D171D"
_PIE_HOVER = "#162C37"
_PIE_BORDER = "#243A46"
_HUB_BG = "#0A1216"
_TEXT_FG = "#EFF7F8"
_MUTED_FG = "#8EA8B3"
_DIM_FG = "#637C87"

_VK_ESCAPE = 0x1B
_VK_MENU = 0x12
_VK_CONTROL = 0x11
_VK_SHIFT = 0x10


@dataclass(frozen=True)
class RadialSlice:
    action_id: str
    title: str
    subtitle: str
    icon: str
    color: str
    shortcut: str


def normalize_radial_key(raw: str | None) -> str:
    key = (raw or "").strip().lower()
    return key if key in RADIAL_KEY_PRESETS else DEFAULT_RADIAL_KEY


def compute_radial_slice(
    dx: float,
    dy: float,
    *,
    count: int = 6,
    deadzone: float = _DEADZONE_R,
) -> int | None:
    """Return clockwise 0-based slice index (0 = 12 o'clock) or None inside the center deadzone."""
    if count <= 0:
        return None
    if math.hypot(dx, dy) < deadzone:
        return None
    # Rotate atan2 so 12 o'clock (dx=0, dy<0) maps to 0 deg and increases clockwise.
    deg = (math.degrees(math.atan2(dy, dx)) + 90.0) % 360.0
    step = 360.0 / float(count)
    return int(((deg + step * 0.5) % 360.0) // step) % count


def clamp_wheel_center(
    cx: int,
    cy: int,
    monitor_rect: tuple[int, int, int, int],
    *,
    half_w: int = _CX,
    top_pad: int = _CY,
    bot_pad: int = _CANVAS_H - _CY,
) -> tuple[int, int]:
    """Clamp wheel center so the full circular canvas remains inside the active monitor."""
    mx, my, mw, mh = monitor_rect
    min_x = mx + half_w + 6
    max_x = mx + mw - half_w - 6
    min_y = my + top_pad + 6
    max_y = my + mh - bot_pad - 6
    clamped_x = min_x if min_x > max_x else max(min_x, min(max_x, int(cx)))
    clamped_y = min_y if min_y > max_y else max(min_y, min(max_y, int(cy)))
    return clamped_x, clamped_y


def _get_cursor_pos() -> tuple[int, int] | None:
    if sys.platform != "win32":
        return None
    pt = wintypes.POINT()
    if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return None


def _get_monitor_rect_for_point(x: int, y: int) -> tuple[int, int, int, int]:
    if sys.platform != "win32":
        return 0, 0, 1920, 1080
    try:
        class _MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        u = ctypes.windll.user32
        u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        u.MonitorFromPoint.restype = wintypes.HMONITOR
        hmon = u.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)  # MONITOR_DEFAULTTONEAREST
        if hmon:
            mi = _MONITORINFO()
            mi.cbSize = ctypes.sizeof(_MONITORINFO)
            if u.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = mi.rcMonitor
                return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)
    except Exception:
        pass
    return 0, 0, 1920, 1080


def _is_vk_down(vk: int) -> bool:
    if sys.platform != "win32" or vk <= 0:
        return False
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(int(vk)) & 0x8000)
    except Exception:
        return False


def _is_trigger_held(vk: int, mod: int) -> bool:
    if vk <= 0 or not _is_vk_down(vk):
        return False
    if (mod & 0x0001) and not _is_vk_down(_VK_MENU):
        return False
    if (mod & 0x0002) and not _is_vk_down(_VK_CONTROL):
        return False
    if (mod & 0x0004) and not _is_vk_down(_VK_SHIFT):
        return False
    return True


class RadialMenuWindow:
    """Transparent, click-through, capture-excluded 6-slice dark pie wheel overlay."""

    def __init__(self, root: tk.Misc):
        self.root = root
        self.win = tk.Toplevel(root, bg=_MASK, takefocus=False)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.geometry("1x1")
        self.canvas = tk.Canvas(
            self.win, bg=_MASK, width=_CANVAS_W, height=_CANVAS_H,
            highlightthickness=0, borderwidth=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self._visible = False
        self._slices: tuple[RadialSlice, ...] = ()
        self._selected: int | None = None
        self._tap_mode = False
        self._trigger_short = "\\"
        self._center: tuple[int, int] = (960, 540)
        if sys.platform == "win32":
            self.api = _window_api()
            self.win.attributes("-transparentcolor", _MASK)
            self.win.update_idletasks()
        else:
            self.api = None

    @property
    def visible(self) -> bool:
        return self._visible

    @property
    def center(self) -> tuple[int, int]:
        return self._center

    def show(
        self,
        center_xy: tuple[int, int],
        slices: tuple[RadialSlice, ...],
        *,
        trigger_short: str = "\\",
        selected: int | None = None,
        tap_mode: bool = False,
    ) -> None:
        self._center = center_xy
        self._slices = slices
        self._selected = selected
        self._tap_mode = tap_mode
        self._trigger_short = trigger_short
        self._render()
        if sys.platform != "win32":
            self._visible = True
            return
        ox = center_xy[0] - _CX
        oy = center_xy[1] - _CY
        user = self.api
        hwnd = user.GetAncestor(self.win.winfo_id(), 2)
        if not hwnd:
            self.hide()
            return
        # WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
        required = 0x08000000 | 0x80000 | 0x80 | 0x20
        user.SetWindowLongW(hwnd, -20, user.GetWindowLongW(hwnd, -20) | required)
        if user.GetWindowLongW(hwnd, -20) & required != required:
            self.hide()
            raise RuntimeError("클릭 통과 스타일을 적용할 수 없어 라디얼 휠을 숨겼습니다.")
        exclude_from_capture(user, hwnd)
        user.SetWindowPos(hwnd, -1, ox, oy, _CANVAS_W, _CANVAS_H, 0x10 | 0x40)
        self._visible = True

    def set_state(self, *, selected: int | None, tap_mode: bool | None = None) -> None:
        new_tap = self._tap_mode if tap_mode is None else bool(tap_mode)
        if selected == self._selected and new_tap == self._tap_mode:
            return
        self._selected = selected
        self._tap_mode = new_tap
        if self._visible:
            self._render()

    def _render(self) -> None:
        c = self.canvas
        c.delete("all")
        n = len(self._slices)
        if n == 0:
            return
        step = 360.0 / float(n)
        x0, y0 = _CX - _WHEEL_R, _CY - _WHEEL_R
        x1, y1 = _CX + _WHEEL_R, _CY + _WHEEL_R

        # Subtle outer halo ring
        c.create_oval(x0 - 3, y0 - 3, x1 + 3, y1 + 3, fill="", outline="#1A2C35", width=2)

        # Draw 6 pie slices (Tk angles are CCW from 3 o'clock; slice 0 centered at 90 deg = 12 o'clock)
        for i, sl in enumerate(self._slices):
            is_sel = self._selected == i
            center_tk_deg = (90.0 - i * step) % 360.0
            start_deg = (center_tk_deg - step * 0.5) % 360.0
            fill_col = _PIE_HOVER if is_sel else _PIE_BG
            out_col = sl.color if is_sel else _PIE_BORDER
            c.create_arc(
                x0, y0, x1, y1,
                start=start_deg, extent=step, style="pieslice",
                fill=fill_col, outline=out_col, width=2 if is_sel else 1,
            )

        # Highlight outer accent arc on selected slice for instant peripheral readability
        if self._selected is not None and 0 <= self._selected < n:
            sl = self._slices[self._selected]
            center_tk_deg = (90.0 - self._selected * step) % 360.0
            start_deg = (center_tk_deg - step * 0.5) % 360.0
            c.create_arc(
                x0 + 2, y0 + 2, x1 - 2, y1 - 2,
                start=start_deg, extent=step, style="arc",
                outline=sl.color, width=4,
            )

        # Slice labels positioned cleanly at mid-radius
        label_r = (_WHEEL_R + _HUB_R) * 0.52
        for i, sl in enumerate(self._slices):
            is_sel = self._selected == i
            rad = math.radians(-90.0 + i * step)
            lx = _CX + math.cos(rad) * label_r
            ly = _CY + math.sin(rad) * label_r
            c.create_text(
                lx, ly - 11, text=sl.icon,
                fill=sl.color if is_sel else "#A8C1CC",
                font=("맑은 고딕", -16, "bold"),
            )
            c.create_text(
                lx, ly + 8, text=sl.title,
                fill=_TEXT_FG if is_sel else "#C7D8DF",
                font=("맑은 고딕", -11, "bold" if is_sel else "normal"),
            )
            c.create_text(
                lx, ly + 22, text=sl.shortcut,
                fill=sl.color if is_sel else _DIM_FG,
                font=("맑은 고딕", -9, "bold"),
            )

        # Center hub (deadzone = cancel / live selection preview)
        sel_slice = self._slices[self._selected] if (self._selected is not None and 0 <= self._selected < n) else None
        hub_outline = sel_slice.color if sel_slice else "#324B57"
        c.create_oval(
            _CX - _HUB_R, _CY - _HUB_R, _CX + _HUB_R, _CY + _HUB_R,
            fill=_HUB_BG, outline=hub_outline, width=2,
        )
        if sel_slice is not None:
            c.create_text(_CX, _CY - 9, text=sel_slice.icon, fill=sel_slice.color, font=("맑은 고딕", -15, "bold"))
            c.create_text(_CX, _CY + 10, text=sel_slice.subtitle, fill=_TEXT_FG, font=("맑은 고딕", -10, "bold"))
        else:
            c.create_text(_CX, _CY - 6, text="취소", fill=_MUTED_FG, font=("맑은 고딕", -12, "bold"))
            c.create_text(_CX, _CY + 11, text="중앙 · Esc", fill=_DIM_FG, font=("맑은 고딕", -9))

        # Bottom compact hint strip
        hint = (
            f"방향 이동 후 {self._trigger_short} 다시 누름 · Esc 취소"
            if self._tap_mode
            else f"방향 이동 후 {self._trigger_short} 키를 떼면 실행 · 중앙 취소"
        )
        c.create_rectangle(24, _CANVAS_H - 34, _CANVAS_W - 24, _CANVAS_H - 8, fill=_HUB_BG, outline=_PIE_BORDER, width=1)
        c.create_text(_CX, _CANVAS_H - 21, text=hint, fill=_MUTED_FG, font=("맑은 고딕", -10, "bold"))

    def hide(self) -> None:
        self._visible = False
        self._selected = None
        self._tap_mode = False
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


class RadialMenuController:
    """Hold-Flick-Release (plus Tap-Aim-Tap fallback) coordinator with 0% idle CPU."""

    def __init__(
        self,
        root: tk.Misc,
        *,
        slices_provider: Callable[[], tuple[RadialSlice, ...]],
        on_action: Callable[[str], None],
        on_status: Callable[[str], None] | None = None,
        cursor_provider: Callable[[], tuple[int, int] | None] | None = None,
        trigger_held_provider: Callable[[int, int], bool] | None = None,
        escape_pressed_provider: Callable[[], bool] | None = None,
    ):
        self.root = root
        self.slices_provider = slices_provider
        self.on_action = on_action
        self.on_status = on_status or (lambda _s: None)
        self._cursor_provider = cursor_provider or _get_cursor_pos
        self._trigger_held_provider = trigger_held_provider or _is_trigger_held
        self._escape_pressed_provider = escape_pressed_provider or (lambda: _is_vk_down(_VK_ESCAPE))

        self.window = RadialMenuWindow(root)
        self._poll_job: str | None = None
        self._slices: tuple[RadialSlice, ...] = ()
        self._selected: int | None = None
        self._opened_at: float = 0.0
        self._tap_mode: bool = False
        self._active_vk: int = RADIAL_KEY_PRESETS[DEFAULT_RADIAL_KEY]["vk"]
        self._active_mod: int = RADIAL_KEY_PRESETS[DEFAULT_RADIAL_KEY]["mod"]
        self._active_short: str = RADIAL_KEY_PRESETS[DEFAULT_RADIAL_KEY]["short"]

    @property
    def visible(self) -> bool:
        return self.window.visible

    def trigger(self, key_name: str = DEFAULT_RADIAL_KEY) -> bool:
        """Handle trigger hotkey press. Opens wheel on first press; commits/cancels if already in tap mode."""
        preset = RADIAL_KEY_PRESETS[normalize_radial_key(key_name)]
        if preset["vk"] <= 0:
            return False

        # Second press while open in Tap-Select Mode -> commit hovered slice or cancel!
        if self.window.visible:
            chosen = self._selected
            slices = self._slices
            self.hide()
            if chosen is not None and 0 <= chosen < len(slices):
                self._dispatch(slices[chosen])
            return False

        cursor = self._cursor_provider() or (960, 540)
        mon = _get_monitor_rect_for_point(cursor[0], cursor[1])
        center = clamp_wheel_center(cursor[0], cursor[1], mon)
        self._slices = tuple(self.slices_provider())
        if not self._slices:
            return False
        self._selected = None
        self._opened_at = time.monotonic()
        self._tap_mode = False
        self._active_vk = int(preset["vk"])
        self._active_mod = int(preset["mod"])
        self._active_short = str(preset["short"])

        self.window.show(
            center, self._slices,
            trigger_short=self._active_short,
            selected=None,
            tap_mode=False,
        )
        self._schedule_poll()
        return True

    def _dispatch(self, sl: RadialSlice) -> None:
        _LOG.info("Radial wheel action executed: %s (%s)", sl.action_id, sl.title)
        try:
            self.on_action(sl.action_id)
        except Exception as exc:
            _LOG.warning("Radial wheel action %s failed: %s", sl.action_id, exc)
            self.on_status(f"라디얼 휠 실행 오류 · {exc}")

    def _schedule_poll(self) -> None:
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        if not self.window.visible:
            return
        self._poll_job = self.root.after(16, self._poll)

    def _poll(self) -> None:
        self._poll_job = None
        if not self.window.visible:
            return
        if self._escape_pressed_provider():
            self.hide()
            return

        cursor = self._cursor_provider()
        if cursor is not None:
            cx, cy = self.window.center
            self._selected = compute_radial_slice(cursor[0] - cx, cursor[1] - cy, count=len(self._slices))

        elapsed = time.monotonic() - self._opened_at
        if not self._tap_mode:
            held = self._trigger_held_provider(self._active_vk, self._active_mod)
            if not held:
                if self._selected is not None and 0 <= self._selected < len(self._slices):
                    sl = self._slices[self._selected]
                    self.hide()
                    self._dispatch(sl)
                    return
                if elapsed < 0.26:
                    # Quick tap inside deadzone -> switch smoothly to Tap-Select mode!
                    self._tap_mode = True
                    self.window.set_state(selected=self._selected, tap_mode=True)
                    self._schedule_poll()
                    return
                # Held >= 260ms and released inside center deadzone -> clean cancel
                self.hide()
                return
        else:
            if elapsed > 6.0:
                self.hide()
                return

        self.window.set_state(selected=self._selected, tap_mode=self._tap_mode)
        self._schedule_poll()

    def hide(self) -> None:
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        self._selected = None
        self._tap_mode = False
        self.window.hide()

    def destroy(self) -> None:
        self.hide()
        self.window.destroy()


class RadialMouseTriggerWatcher:
    """Hook-free passive Win32 watcher for Mouse Back (MB4 / 0x05) & Mouse Forward (MB5 / 0x06).

    - Runs ZERO low-level mouse hooks (no WH_MOUSE_LL / SetWindowsHookEx).
    - Runs ONLY when a mouse-button preset ('mouse_back' / 'mouse_forward') is selected; 0% CPU otherwise.
    - Triggers ONLY when the HUNGER game window is foreground (or while the Radial Wheel is already open),
      so Mouse Back / Forward continues working normally in browsers and Explorer outside the game!
    """

    def __init__(
        self,
        root: tk.Misc,
        *,
        on_trigger: Callable[[str], None],
        is_game_foreground: Callable[[], bool],
        is_wheel_visible: Callable[[], bool] | None = None,
        vk_down_provider: Callable[[int], bool] | None = None,
        poll_ms: int = 35,
    ):
        self.root = root
        self._on_trigger = on_trigger
        self._is_game_foreground = is_game_foreground
        self._is_wheel_visible = is_wheel_visible or (lambda: False)
        self._vk_down = vk_down_provider or _is_vk_down
        self._poll_ms = max(20, int(poll_ms))
        self._key_name: str = "off"
        self._vk: int = 0
        self._was_down: bool = False
        self._job: str | None = None
        self._destroyed: bool = False

    @property
    def active(self) -> bool:
        return self._vk > 0 and not self._destroyed

    def set_key(self, key_name: str | None) -> None:
        if self._destroyed:
            return
        norm = normalize_radial_key(key_name)
        preset = RADIAL_KEY_PRESETS[norm]
        if preset.get("kind") != "mouse" or int(preset["vk"]) <= 0:
            self._key_name = "off"
            self._vk = 0
            self._was_down = False
            self._cancel()
            return
        self._key_name = norm
        self._vk = int(preset["vk"])
        # Snapshot initial state so switching settings while button is down never misfires
        self._was_down = bool(self._vk_down(self._vk))
        self._schedule()

    def _cancel(self) -> None:
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def _schedule(self) -> None:
        self._cancel()
        if self._destroyed or self._vk <= 0:
            return
        self._job = self.root.after(self._poll_ms, self._tick)

    def _tick(self) -> None:
        self._job = None
        if self._destroyed or self._vk <= 0:
            return
        now_down = bool(self._vk_down(self._vk))
        rising = now_down and not self._was_down
        self._was_down = now_down
        if rising and (self._is_wheel_visible() or self._is_game_foreground()):
            try:
                self._on_trigger(self._key_name)
            except Exception as exc:
                _LOG.warning("Mouse radial trigger failed: %s", exc)
        self._schedule()

    def destroy(self) -> None:
        self._destroyed = True
        self._vk = 0
        self._cancel()
