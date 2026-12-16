"""Read only the foreground window's public desktop geometry and visible pointer."""

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import os

from core.game_spec import GameSpec, get_active_game_spec
from core.window_match import (
    compute_hover_capture_box,
    compute_region_crop_box,
    matches_game_window,
    rect_contains,
)


@dataclass(frozen=True)
class Target:
    hwnd: int
    pid: int
    title: str


@dataclass(frozen=True)
class Sample:
    hwnd: int
    bounds: tuple[int, int, int, int]
    point: tuple[int, int]


def contains(rect, point):
    return rect_contains(rect, point)


def capture_box(sample, retry=False, *, spec: GameSpec | None = None):
    """Bound the label, the shifted panel near the bottom and its slot square."""
    active = spec or get_active_game_spec()
    return compute_hover_capture_box(sample.bounds, sample.point, active.vision, retry=retry)


def bag_box(bounds, *, spec: GameSpec | None = None):
    """Include the right-side inventory header and up to four rows (stash, shop, field container)."""
    active = spec or get_active_game_spec()
    return compute_region_crop_box(bounds, active.vision.region_crops.get("right_bag"))


def standalone_bag_box(bounds, *, spec: GameSpec | None = None):
    """Include the standalone inventory screen's top-left header and up to four rows."""
    active = spec or get_active_game_spec()
    return compute_region_crop_box(bounds, active.vision.region_crops.get("standalone_bag"))


class CursorInfo(c.Structure):
    _fields_ = [("size", w.DWORD), ("flags", w.DWORD), ("cursor", w.HANDLE), ("pos", w.POINT)]


class WindowsTarget:
    """Bind one window per session. No input hooks or access to process memory."""

    def __init__(self, target=None, *, spec: GameSpec | None = None):
        self.target = target
        self.spec = spec or get_active_game_spec()
        self.reason = ""
        self.u = u = c.WinDLL("user32", use_last_error=True)
        u.GetForegroundWindow.restype = w.HWND
        u.GetAncestor.argtypes = [w.HWND, w.UINT]
        u.GetAncestor.restype = w.HWND
        u.WindowFromPoint.argtypes = [w.POINT]
        u.WindowFromPoint.restype = w.HWND
        u.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
        u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
        u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
        u.ClientToScreen.argtypes = [w.HWND, c.POINTER(w.POINT)]
        u.GetClientRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
        for name in ("IsWindowVisible", "IsIconic", "IsWindow"):
            getattr(u, name).argtypes = [w.HWND]

    def _window(self, hwnd):
        if not hwnd or not self.u.IsWindowVisible(hwnd):
            return None
        pid = w.DWORD()
        if not self.u.GetWindowThreadProcessId(hwnd, c.byref(pid)) or pid.value == os.getpid():
            return None
        buf = c.create_unicode_buffer(256)
        if self.u.GetWindowTextW(hwnd, buf, len(buf)) and buf.value.strip():
            return Target(hwnd, pid.value, buf.value.strip())
        return None

    def choices(self):
        # Enumerate titles only when the user opens the selection list.
        choices = []
        @c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        def add(hwnd, _):
            target = self._window(hwnd)
            if target:
                choices.append(target)
            return True
        self.u.EnumWindows(add, 0)
        return choices

    def __call__(self):
        u = self.u
        spec = getattr(self, "spec", None) or get_active_game_spec()
        hwnd = u.GetForegroundWindow()
        self.reason = "대상 창이 앞에 있을 때만 인식합니다."
        if self.target:
            if not u.IsWindow(self.target.hwnd):
                raise ValueError("대상 창이 닫혔습니다. 창을 다시 선택하세요.")
            if hwnd != self.target.hwnd:
                return None
        current = self._window(hwnd)
        if not current or u.IsIconic(hwnd):
            return None
        if not self.target:
            self.reason = spec.window.switch_prompt
            name = c.create_unicode_buffer(128)
            u.GetClassNameW(hwnd, name, len(name))
            if not matches_game_window(current.title, name.value, spec.window):
                return None
            self.target = current
        elif current != self.target:
            raise ValueError("대상 창 정보가 바뀌어 인식을 중지했습니다. 창을 다시 선택하세요.")

        self.reason = "대상 창에서 아이템 위에 마우스를 잠시 멈추세요."
        info = CursorInfo(size=c.sizeof(CursorInfo))
        if not u.GetCursorInfo(c.byref(info)) or info.flags != 1:
            return None
        if u.GetAncestor(u.WindowFromPoint(info.pos), 2) != hwnd:
            return None
        origin, rect = w.POINT(), w.RECT()
        if not u.GetClientRect(hwnd, c.byref(rect)) or not u.ClientToScreen(hwnd, c.byref(origin)):
            return None
        bounds = origin.x, origin.y, rect.right, rect.bottom
        point = info.pos.x, info.pos.y
        if (
            contains(bounds, point)
            and rect.right >= spec.window.min_client_width
            and rect.bottom >= spec.window.min_client_height
        ):
            return Sample(hwnd, bounds, point)
        return None
