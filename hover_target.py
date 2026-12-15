"""Read only the foreground window's public desktop geometry and visible pointer."""

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import os
import re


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
    x, y, width, height = rect
    return x <= point[0] < x + width and y <= point[1] < y + height


def capture_box(sample, retry=False):
    """Bound the label, the shifted panel near the bottom and its 80 px square."""
    x, y = sample.point
    left, top, width, height = sample.bounds
    reach, above = (850, 720) if retry else (620, 410)
    x1, y1 = max(x - reach, left), max(y - above, top)
    x2, y2 = min(x + reach, left + width), min(y + 100, top + height)
    return x1, y1, x2 - x1, y2 - y1


def bag_box(bounds):
    """Include the right-side '아이템' header and up to four rows (stash, shop, field container)."""
    left, top, w, h = bounds
    if not (1500 <= w <= 2304 and 800 <= h <= 1296):
        return None
    # Field container screens place the right inventory column at ~43.6% width (x~837 at FHD).
    x = max(0, w * 40 // 100 - 24)
    y = max(0, h * 36 // 100 - 48)
    bottom = min(h, h * 60 // 100 + 4 * 84 + 2)
    return left + x, top + y, w - x, bottom - y


def standalone_bag_box(bounds):
    """Include the standalone inventory screen's top-left header and up to four rows at FHD."""
    left, top, w, h = bounds
    if not (1500 <= w <= 2304 and 800 <= h <= 1296):
        return None
    x = max(0, w * 2 // 100 - 20)
    y = max(0, h * 8 // 100 - 48)
    right = min(w, w * 10 // 100 + 12 * 84 + 24)
    bottom = min(h, h * 26 // 100 + 4 * 84 + 2)
    return left + x, top + y, right - x, bottom - y


class CursorInfo(c.Structure):
    _fields_ = [("size", w.DWORD), ("flags", w.DWORD), ("cursor", w.HANDLE), ("pos", w.POINT)]


class WindowsTarget:
    """Bind one window per session. No input hooks or access to process memory."""

    def __init__(self, target=None):
        self.target = target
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
            self.reason = "HUNGER로 전환하세요. 자동 선택이 안 되면 목록에서 게임 창을 선택하세요."
            name = c.create_unicode_buffer(128)
            u.GetClassNameW(hwnd, name, len(name))
            if name.value != "UnrealWindow" or not re.match(r"^HUNGER\b", current.title, re.I):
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
        if contains(bounds, point) and rect.right >= 455 and rect.bottom >= 90:
            return Sample(hwnd, bounds, point)
        return None
