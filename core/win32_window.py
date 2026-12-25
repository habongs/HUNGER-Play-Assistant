"""GameSpec-aware Win32 window geometry & foreground-checked region capture helpers.

Decouples active/visible game window discovery from HUNGER-specific ``quest_ocr.py``
so all generic overlays, hotkeys, and stock/triage tools work across any registered
``GameSpec`` (HUNGER, Escape from Tarkov, Tactical FPS, or custom game packs).

Strictly EAC-safe: uses ONLY public ``user32`` window geometry queries and
in-memory screen region capture — zero process memory reads, hooks, or injection.
"""

from __future__ import annotations

from concurrent.futures import CancelledError
import json
import os
import re
import subprocess
import sys

from core import vision_ops as cv2
from core.game_spec import GameSpec, get_active_game_spec

if cv2.HAS_NATIVE_VISION:
    import numpy as np
    HAS_CV2 = True
else:  # pragma: no cover
    np = None  # type: ignore[assignment]
    HAS_CV2 = False


# Constant local PowerShell script for one-shot foreground-checked in-memory capture (zero disk PNGs).
_CAPTURE_REGION_PS = r"""
$ErrorActionPreference = 'Stop'
$data = ConvertFrom-Json -InputObject $env:HUNGER_CAP_INPUT
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms
if (-not ("Hunger.CapWin" -as [type])) {
    Add-Type -Name CapWin -Namespace Hunger -MemberDefinition '
        [System.Runtime.InteropServices.DllImport("user32.dll")]
        public static extern System.IntPtr SetThreadDpiAwarenessContext(System.IntPtr value);
        [System.Runtime.InteropServices.DllImport("user32.dll")]
        public static extern System.IntPtr GetForegroundWindow();'
}
[void][Hunger.CapWin]::SetThreadDpiAwarenessContext([IntPtr](-4))
$expected = [long]$data.hwnd
if ($expected -gt 0 -and [Hunger.CapWin]::GetForegroundWindow().ToInt64() -ne $expected) { exit 20 }
$r = $data.region
$rect = [Drawing.Rectangle]::new([int]$r[0], [int]$r[1], [int]$r[2], [int]$r[3])
$bounds = [Windows.Forms.SystemInformation]::VirtualScreen
if ($rect.Width -lt 32 -or $rect.Height -lt 32 -or -not $bounds.Contains($rect)) { exit 13 }
if ($rect.Width * [long]$rect.Height -gt 16777216) { exit 12 }
$bmp = [Drawing.Bitmap]::new($rect.Width, $rect.Height, [Drawing.Imaging.PixelFormat]::Format24bppRgb)
$g = [Drawing.Graphics]::FromImage($bmp)
try {
    $g.CopyFromScreen($rect.Location, [Drawing.Point]::Empty, $rect.Size)
    if ($expected -gt 0 -and [Hunger.CapWin]::GetForegroundWindow().ToInt64() -ne $expected) { exit 20 }
    $ms = [IO.MemoryStream]::new()
    try {
        $bmp.Save($ms, [Drawing.Imaging.ImageFormat]::Png)
        $bytes = $ms.ToArray()
        $out = [Console]::OpenStandardOutput()
        $out.Write($bytes, 0, $bytes.Length)
        $out.Flush()
    } finally {
        $ms.Dispose()
    }
} finally {
    $g.Dispose()
    $bmp.Dispose()
}
"""


def matches_game_window(class_name: str, title: str, spec: GameSpec | None = None) -> bool:
    """Check whether a Win32 window class and title match the active (or provided) GameSpec."""
    wspec = (spec or get_active_game_spec()).window
    if wspec.window_classes and class_name not in wspec.window_classes:
        return False
    if wspec.title_regex and not re.search(wspec.title_regex, title or "", re.I):
        return False
    return True


_SHARED_WT: object | None = None


def _get_shared_windows_target():
    global _SHARED_WT
    if _SHARED_WT is None:
        from hover_target import WindowsTarget

        _SHARED_WT = WindowsTarget(None)
    return _SHARED_WT


def is_os_cursor_visible(within_bounds: tuple[int, int, int, int] | None = None) -> bool:
    """Fast (~1 µs, zero capture) check for whether the OS mouse cursor is currently shown.

    In 1st-person games like HUNGER:
      - ``False`` (cursor hidden): player is in 1st-person 3D field/combat freelook.
      - ``True``  (cursor shown):  player has opened Map, Inventory, Stash, Shop, Journal, or Esc menu.
    """
    if sys.platform != "win32":
        return False
    import ctypes as c
    from hover_target import CursorInfo

    wt = _get_shared_windows_target()
    info = CursorInfo(size=c.sizeof(CursorInfo))
    if not wt.u.GetCursorInfo(c.byref(info)) or (int(info.flags) & 1) == 0:
        return False
    if within_bounds is not None:
        bx, by, bw, bh = within_bounds
        px, py = int(info.pos.x), int(info.pos.y)
        if not (bx <= px < bx + bw and by <= py < by + bh):
            return False
    return True


def get_active_window_bounds(
    target=None,
    *,
    spec: GameSpec | None = None,
) -> tuple[int, tuple[int, int, int, int]] | None:
    """Return ``(hwnd, (left, top, width, height))`` ONLY when the target/active game window is foreground.

    Uses public user32 window geometry only (no memory reads, no hooks, no game file access).
    Returns None when the target window is inactive, minimized, hidden, or another app is focused.
    """
    if sys.platform != "win32":
        return None
    import ctypes as c
    from ctypes import wintypes as w

    active_spec = spec or get_active_game_spec()
    min_w = max(480, int(active_spec.window.min_client_width))
    min_h = max(270, int(active_spec.window.min_client_height))

    wt = _get_shared_windows_target()
    u = wt.u
    hwnd = u.GetForegroundWindow()
    if not hwnd or not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
        return None
    if target is not None:
        if not u.IsWindow(target.hwnd) or hwnd != target.hwnd:
            return None
        current = wt._window(hwnd)
        if not current or current != target:
            return None
    else:
        current = wt._window(hwnd)
        if not current:
            return None
        name = c.create_unicode_buffer(128)
        u.GetClassNameW(hwnd, name, len(name))
        if not matches_game_window(name.value, current.title, spec=active_spec):
            return None

    origin, rect = w.POINT(), w.RECT()
    if u.GetClientRect(hwnd, c.byref(rect)) and u.ClientToScreen(hwnd, c.byref(origin)):
        if rect.right >= min_w and rect.bottom >= min_h:
            return int(hwnd), (int(origin.x), int(origin.y), int(rect.right), int(rect.bottom))
    # Fallback for borderless / DX12 fullscreen WS_POPUP windows during mode transitions
    wrect = w.RECT()
    style = int(u.GetWindowLongW(hwnd, -16)) & 0xFFFFFFFF
    if (style & 0x80000000) and not (style & 0x00C00000) and u.GetWindowRect(hwnd, c.byref(wrect)):
        ww, wh = int(wrect.right - wrect.left), int(wrect.bottom - wrect.top)
        if ww >= min_w and wh >= min_h:
            return int(hwnd), (int(wrect.left), int(wrect.top), ww, wh)
    return None


def find_visible_game_window(
    target=None,
    *,
    avoid_rect: tuple[int, int, int, int] | None = None,
    spec: GameSpec | None = None,
) -> tuple[int, tuple[int, int, int, int], bool] | None:
    """Locate a visible, non-minimized game window matching ``spec`` (for dual-monitor actions).

    Returns ``(hwnd, bounds, is_overlapped_by_avoid)`` or ``None`` if no visible game window exists.
    Uses ONLY public user32 geometry queries (zero memory/process access).
    """
    if sys.platform != "win32":
        return None
    import ctypes as c
    from ctypes import wintypes as w
    from hover_target import WindowsTarget

    active_spec = spec or get_active_game_spec()
    min_w = max(480, int(active_spec.window.min_client_width))
    min_h = max(270, int(active_spec.window.min_client_height))

    wt = WindowsTarget(target)
    u = wt.u

    def _bounds_for(hwnd: int) -> tuple[int, int, int, int] | None:
        if not hwnd or not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
            return None
        origin, rect = w.POINT(), w.RECT()
        if u.GetClientRect(hwnd, c.byref(rect)) and u.ClientToScreen(hwnd, c.byref(origin)):
            if rect.right >= min_w and rect.bottom >= min_h:
                return (int(origin.x), int(origin.y), int(rect.right), int(rect.bottom))
        wrect = w.RECT()
        style = int(u.GetWindowLongW(hwnd, -16)) & 0xFFFFFFFF
        if (style & 0x80000000) and not (style & 0x00C00000) and u.GetWindowRect(hwnd, c.byref(wrect)):
            ww, wh = int(wrect.right - wrect.left), int(wrect.bottom - wrect.top)
            if ww >= min_w and wh >= min_h:
                return (int(wrect.left), int(wrect.top), ww, wh)
        return None

    def _overlaps(a: tuple[int, int, int, int], b: tuple[int, int, int, int] | None) -> bool:
        if b is None:
            return False
        ax1, ay1, aw, ah = a
        bx1, by1, bw, bh = b
        return (ax1 < bx1 + bw) and (ax1 + aw > bx1) and (ay1 < by1 + bh) and (ay1 + ah > by1)

    if target is not None:
        if not u.IsWindow(target.hwnd):
            return None
        b = _bounds_for(target.hwnd)
        return (int(target.hwnd), b, _overlaps(b, avoid_rect)) if b else None

    fg = get_active_window_bounds(None, spec=active_spec)
    if fg is not None:
        return (fg[0], fg[1], False)

    for cand in wt.choices():
        name = c.create_unicode_buffer(128)
        u.GetClassNameW(cand.hwnd, name, len(name))
        if matches_game_window(name.value, cand.title, spec=active_spec):
            b = _bounds_for(cand.hwnd)
            if b is not None:
                return (int(cand.hwnd), b, _overlaps(b, avoid_rect))
    return None


def capture_region_bgr(
    region: tuple[int, int, int, int],
    *,
    expected_hwnd: int | None = None,
    cancel=None,
):
    """Capture a screen rectangle into an in-memory BGR ndarray (zero disk files).

    Returns None if the target window lost focus before/during capture.
    """
    if not HAS_CV2:
        raise RuntimeError("화면 캡처 분석에는 비전 엔진(numpy/Pillow)이 필요합니다.")
    if cancel is not None and cancel.is_set():
        raise CancelledError("취소됨")
    if sys.platform != "win32":
        raise RuntimeError("활성 창 캡처는 Windows에서만 지원됩니다.")

    x, y, w, h = (int(v) for v in region)
    payload = json.dumps({"region": [x, y, w, h], "hwnd": int(expected_hwnd or 0)})
    env = os.environ.copy()
    env["HUNGER_CAP_INPUT"] = payload
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        [
            "powershell",
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-Command",
            _CAPTURE_REGION_PS,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        creationflags=flags,
    )
    try:
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise CancelledError("취소됨")
            try:
                out, err = proc.communicate(timeout=0.05)
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            out, err = proc.communicate()
    except CancelledError:
        raise
    if proc.returncode == 20:
        return None
    if proc.returncode != 0 or not out:
        msg = (err or b"").decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"활성 창 캡처 실패 (code={proc.returncode}): {msg[:180]}")
    arr = np.frombuffer(out, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        raise RuntimeError("캡처 이미지를 디코딩하지 못했습니다.")
    return bgr
