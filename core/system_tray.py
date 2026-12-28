"""Zero-dependency Windows System Tray controller (`shell32.Shell_NotifyIconW`).

Designed for `PlayAssistant.exe` and integrated desktop runs:
  - Runs its own lightweight Win32 hidden message-pump window on a daemon thread
  - Zero external packages (`pystray` / `Pillow` not required; uses `core.icon_asset` PNG->HICON)
  - Thread-safe action dispatch: Win32 menu commands enqueue action tokens or invoke
    a thread-safe dispatcher (e.g. `root.after(0, ...)`) without touching Tk/SQLite on the tray thread
  - Clean `NIM_DELETE` teardown on exit so ghost icons never linger in the Windows tray
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
import queue
import threading
from typing import Callable

from core.icon_asset import render_tactical_emblem_png

# Win32 constants
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 21
WM_APP_SYNC_ICON = WM_USER + 22

WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_CHECKED = 0x00000008
MF_GRAYED = 0x00000001
MF_POPUP = 0x00000010

TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080

IDI_APPLICATION = 32512


@dataclass(frozen=True)
class TrayMenuItem:
    """Declarative menu item specification (testable on any OS without Win32 GUI)."""

    cmd_id: int
    action: str
    label: str
    checked: bool = False
    enabled: bool = True
    is_separator: bool = False
    arg: str = ""


@dataclass(frozen=True)
class TrayStateSnapshot:
    game_id: str = "hunger"
    game_name: str = "HUNGER"
    profile_tag: str = ""
    dashboard_url: str = "http://127.0.0.1:39421"
    overlay_on: bool = False
    mini_bar_visible: bool = True
    hotkey_hud_on: bool = True
    available_games: tuple[tuple[str, str], ...] = (("hunger", "HUNGER"),)


def build_tray_tooltip(snap: TrayStateSnapshot) -> str:
    """Build a concise <=127-char Windows tray tooltip string."""
    state_ko = "오버레이 ON" if snap.overlay_on else "대기 중"
    prof = f" · {snap.profile_tag}" if snap.profile_tag else ""
    tip = f"{snap.game_name} Play Assistant ({state_ko}{prof})"
    return tip[:127]


def build_tray_menu_spec(snap: TrayStateSnapshot) -> list[TrayMenuItem]:
    """Build the right-click context menu items from the live `TrayStateSnapshot`."""
    items: list[TrayMenuItem] = [
        TrayMenuItem(
            cmd_id=1001,
            action="open_dashboard",
            label=f"웹 대시보드 열기 ({snap.dashboard_url or '127.0.0.1:39421'})",
        ),
        TrayMenuItem(
            cmd_id=1000,
            action="open_hub",
            label="게임 선택 · 안티치트 안전 허브 열기",
        ),
        TrayMenuItem(
            cmd_id=1002,
            action="toggle_mini_bar",
            label="미니 컨트롤 바 표시",
            checked=snap.mini_bar_visible,
        ),
        TrayMenuItem(
            cmd_id=1003,
            action="toggle_overlay",
            label="인게임 오버레이 (F6)",
            checked=snap.overlay_on,
        ),
        TrayMenuItem(
            cmd_id=1004,
            action="toggle_hotkey_hud",
            label="우측 하단 단축키 안내 HUD",
            checked=snap.hotkey_hud_on,
        ),
        TrayMenuItem(cmd_id=0, action="", label="", is_separator=True),
    ]

    base_game_cmd = 1100
    for idx, (gid, gname) in enumerate(snap.available_games[:15]):
        items.append(
            TrayMenuItem(
                cmd_id=base_game_cmd + idx,
                action="select_game",
                label=f"게임 팩: {gname} ({gid})",
                checked=(gid == snap.game_id),
                arg=gid,
            )
        )

    items.extend(
        [
            TrayMenuItem(cmd_id=0, action="", label="", is_separator=True),
            TrayMenuItem(cmd_id=1005, action="open_advanced", label="고급 관리창 열기 (Tkinter)"),
            TrayMenuItem(cmd_id=0, action="", label="", is_separator=True),
            TrayMenuItem(cmd_id=1099, action="quit", label="Play Assistant 완전 종료"),
        ]
    )
    return items


if os.name == "nt":
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uTimeoutOrVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
        ]


def _create_hicon_from_png(user32, png_bytes: bytes, size: int = 32) -> int:
    """Create a Win32 `HICON` directly from in-memory PNG bytes (`CreateIconFromResourceEx`)."""
    try:
        buf = (ctypes.c_ubyte * len(png_bytes)).from_buffer_copy(png_bytes)
        user32.CreateIconFromResourceEx.argtypes = [
            ctypes.POINTER(ctypes.c_ubyte),
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.CreateIconFromResourceEx.restype = wintypes.HICON
        hicon = user32.CreateIconFromResourceEx(buf, len(png_bytes), True, 0x00030000, size, size, 0)
        if hicon:
            return int(hicon)
    except Exception:
        pass
    return int(user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION)))


class SystemTrayController:
    """Thread-safe Windows System Tray icon manager."""

    def __init__(
        self,
        *,
        snapshot_provider: Callable[[], TrayStateSnapshot],
        on_action: Callable[[str, str], None],
    ):
        self._snapshot_provider = snapshot_provider
        self._on_action = on_action
        self._lock = threading.Lock()
        self._cached_snapshot = TrayStateSnapshot()
        self._thread: threading.Thread | None = None
        self._hwnd: int = 0
        self._running = False
        self._ready_evt = threading.Event()
        self.action_queue: queue.Queue[tuple[str, str]] = queue.Queue()

    @property
    def is_running(self) -> bool:
        return bool(self._running)

    def update_snapshot(self, snap: TrayStateSnapshot | None = None) -> None:
        """Refresh cached snapshot and ask the tray thread to update tooltip/icon color."""
        if snap is None:
            try:
                snap = self._snapshot_provider()
            except Exception:
                return
        with self._lock:
            self._cached_snapshot = snap
        if os.name == "nt" and self._hwnd:
            try:
                ctypes.windll.user32.PostMessageW(wintypes.HWND(self._hwnd), WM_APP_SYNC_ICON, 0, 0)
            except Exception:
                pass

    def trigger_action(self, action: str, arg: str = "") -> None:
        """Dispatch a tray action safely to the registered callback and queue."""
        self.action_queue.put((action, arg))
        try:
            self._on_action(action, arg)
        except Exception:
            pass

    def start(self) -> bool:
        if os.name != "nt" or self._running:
            return False
        try:
            self._cached_snapshot = self._snapshot_provider()
        except Exception:
            pass
        self._ready_evt.clear()
        self._thread = threading.Thread(target=self._win32_loop, name="PlayAssistantTray", daemon=True)
        self._thread.start()
        self._ready_evt.wait(timeout=1.5)
        return self._running

    def stop(self) -> None:
        hwnd = self._hwnd
        self._running = False
        if os.name == "nt" and hwnd:
            try:
                ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.2)
        self._thread = None
        self._hwnd = 0

    def _win32_loop(self) -> None:  # pragma: no cover - exercised on live Windows desktop
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        user32.RegisterClassW.restype = wintypes.ATOM
        user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
        user32.UnregisterClassW.restype = wintypes.BOOL
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.DestroyWindow.restype = wintypes.BOOL
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = wintypes.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.TranslateMessage.restype = wintypes.BOOL
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.restype = LRESULT
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        user32.PostQuitMessage.restype = None
        user32.CreatePopupMenu.argtypes = []
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        user32.AppendMenuW.restype = wintypes.BOOL
        user32.TrackPopupMenu.argtypes = [
            wintypes.HMENU,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.LPVOID,
        ]
        user32.TrackPopupMenu.restype = wintypes.BOOL
        user32.DestroyMenu.argtypes = [wintypes.HMENU]
        user32.DestroyMenu.restype = wintypes.BOOL
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.GetCursorPos.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        user32.LoadIconW.restype = wintypes.HICON
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        user32.DestroyIcon.restype = wintypes.BOOL
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        hicon_standby = _create_hicon_from_png(user32, render_tactical_emblem_png(32, active=False), 32)
        hicon_active = _create_hicon_from_png(user32, render_tactical_emblem_png(32, active=True), 32)

        def _make_nid(hwnd_val: int) -> NOTIFYICONDATAW:
            with self._lock:
                snap = self._cached_snapshot
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = wintypes.HWND(hwnd_val)
            nid.uID = 1
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_TRAYICON
            nid.hIcon = wintypes.HICON(hicon_active if snap.overlay_on else hicon_standby)
            nid.szTip = build_tray_tooltip(snap)
            return nid

        def _show_context_menu(hwnd_val: int) -> None:
            try:
                snap = self._snapshot_provider()
                with self._lock:
                    self._cached_snapshot = snap
            except Exception:
                with self._lock:
                    snap = self._cached_snapshot

            menu_items = build_tray_menu_spec(snap)
            hmenu = user32.CreatePopupMenu()
            if not hmenu:
                return
            cmd_lookup: dict[int, TrayMenuItem] = {}
            try:
                for item in menu_items:
                    if item.is_separator:
                        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                    else:
                        flags = MF_STRING
                        if item.checked:
                            flags |= MF_CHECKED
                        if not item.enabled:
                            flags |= MF_GRAYED
                        user32.AppendMenuW(hmenu, flags, item.cmd_id, item.label)
                        cmd_lookup[item.cmd_id] = item

                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                user32.SetForegroundWindow(wintypes.HWND(hwnd_val))
                chosen = int(
                    user32.TrackPopupMenu(
                        hmenu,
                        TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                        pt.x,
                        pt.y,
                        0,
                        wintypes.HWND(hwnd_val),
                        None,
                    )
                )
                user32.PostMessageW(wintypes.HWND(hwnd_val), 0, 0, 0)
                if chosen in cmd_lookup:
                    hit = cmd_lookup[chosen]
                    self.trigger_action(hit.action, hit.arg)
            finally:
                user32.DestroyMenu(hmenu)

        def _wnd_proc(hwnd_val, msg, wparam, lparam):
            if msg == WM_TRAYICON:
                ev = int(lparam) & 0xFFFF
                if ev == WM_LBUTTONDBLCLK:
                    self.trigger_action("open_dashboard", "")
                    return 0
                if ev == WM_LBUTTONUP:
                    self.trigger_action("show_mini_bar", "")
                    return 0
                if ev in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    _show_context_menu(hwnd_val)
                    return 0
            elif msg == WM_APP_SYNC_ICON:
                nid_upd = _make_nid(hwnd_val)
                shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid_upd))
                return 0
            elif msg == WM_CLOSE:
                nid_del = _make_nid(hwnd_val)
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid_del))
                user32.DestroyWindow(wintypes.HWND(hwnd_val))
                return 0
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd_val, msg, wparam, lparam)

        wnd_proc_cb = WNDPROC(_wnd_proc)
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"PlayAssistantTrayWnd_{os.getpid()}_{id(self)}"

        wc = WNDCLASSW()
        wc.lpfnWndProc = wnd_proc_cb
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(
            0, cls_name, "PlayAssistantTray", 0, 0, 0, 0, 0, None, None, hinst, None
        )
        if not hwnd:
            self._ready_evt.set()
            return

        self._hwnd = int(hwnd)
        nid = _make_nid(self._hwnd)
        added = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        self._running = added
        self._ready_evt.set()

        if not added:
            user32.DestroyWindow(wintypes.HWND(self._hwnd))
            self._hwnd = 0
            return

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            self._running = False
            nid_cleanup = _make_nid(self._hwnd)
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid_cleanup))
            for h_ico in (hicon_standby, hicon_active):
                if h_ico and h_ico != IDI_APPLICATION:
                    try:
                        user32.DestroyIcon(wintypes.HICON(h_ico))
                    except Exception:
                        pass
            user32.UnregisterClassW(cls_name, hinst)
            self._hwnd = 0
