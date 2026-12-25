"""Native Windows DirectComposition + D3D11 Single-Window GPU Visual Compositor for Top Compass HUD.

Replaces multi-HWND `UpdateLayeredWindow` / `DeferWindowPos` churn during 3D camera rotation with
Microsoft's official GPU visual tree composition (`dcomp.dll` + `d3d11.dll`):
  - Single fixed click-through overlay HWND (`WS_EX_NOREDIRECTIONBITMAP | WS_EX_TRANSPARENT |
    WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`) with zero GDI redirection
    bitmap, zero `UpdateLayeredWindow`, and zero per-frame `SetWindowPos` / `DeferWindowPos`.
  - Each pin (`pin_id`) maps persistently to a dedicated GPU `IDCompositionVisual` group containing:
      1. `pill_visual` (`IDCompositionSurface` in D3D11 VRAM) — uploaded ONLY when text or focus
         tier changes (canonical full alpha; never re-uploaded for peripheral alpha fade!).
      2. `tick_visual` (`12x8` `IDCompositionSurface`) — slides independently on GPU at clamp edges
         so edge clamping never re-uploads the pill texture.
      3. `effect_group` (`IDCompositionEffectGroup::SetOpacity(float)`) — applies smooth peripheral
         alpha fade purely in DWM's GPU composition shader.
  - Sub-pixel floating-point positioning (`SetOffsetX(float)`, `SetOffsetY(float)`) committed across
    all pins in a single atomic `IDCompositionDevice::Commit()` (~0.011 ms).
  - Includes a Single-Fixed-Window Win32 ARGB presenter (`SingleWindowArgbCompassPresenter`) for
    A/B isolation testing and environments without hardware DirectComposition.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import ctypes
from ctypes import wintypes
from functools import lru_cache
import os
import sys
import time
from typing import Any

from core.app_log import get_logger
from core.dxgi_capture import (
    _D3D11_BOX,
    _D3D11_CREATE_DEVICE_BGRA_SUPPORT,
    _D3D11_SDK_VERSION,
    _GUID,
    _S_OK,
    _com_query_interface,
    _com_release,
    _u32_hr,
    _vtable_fn,
)
from core.overlay_engine import (
    ArgbOverlaySurface,
    ArgbPainter,
    HAS_PIL,
    SW_HIDE,
    SWP_NOACTIVATE,
    SWP_NOSIZE,
    SWP_NOZORDER,
    SWP_SHOWWINDOW,
    HWND_TOPMOST,
    enforce_clickthrough_hwnd,
    parse_hex_rgba,
    rgba_to_premultiplied_bgra,
)

_LOG = get_logger("dcomp_hud")

_IID_IDXGIDevice = _GUID.from_hex("54ec77fa-1377-44e6-8c32-88fd5f44c84c")
_IID_IDCompositionDevice = _GUID.from_hex("C37EA93A-E7AA-450D-B16F-9746CB0407F3")
_IID_ID3D11Texture2D = _GUID.from_hex("6f15aaf2-d208-4e89-9ab4-489535d34f9c")

_D3D_DRIVER_TYPE_HARDWARE = 1
_DXGI_FORMAT_B8G8R8A8_UNORM = 87
_DXGI_ALPHA_MODE_PREMULTIPLIED = 1

_WS_POPUP = 0x80000000
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_LAYERED = 0x00080000
_WS_EX_NOREDIRECTIONBITMAP = 0x00200000
_WS_EX_NOACTIVATE = 0x08000000

_TICK_SURF_W = 12
_TICK_SURF_H = 8
_LWA_ALPHA = 0x00000002
_DCOMP_WNDPROC_TYPE = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)
_DCOMP_WNDCLASS_ATOM: int = 0
_DCOMP_WNDPROC_REF: Any = None


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", _DCOMP_WNDPROC_TYPE),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


def _ensure_dcomp_window_class(u32: Any, hinst: Any) -> str:
    """Register a clean zero-background Win32 window class for DirectComposition targets."""
    global _DCOMP_WNDCLASS_ATOM, _DCOMP_WNDPROC_REF
    cls_name = "PlayAssistantDCompOverlayCls"
    if _DCOMP_WNDCLASS_ATOM:
        return cls_name
    u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.DefWindowProcW.restype = ctypes.c_ssize_t

    @_DCOMP_WNDPROC_TYPE
    def _proc(hwnd: int, msg: int, wp: int, lp: int) -> int:
        return int(u32.DefWindowProcW(hwnd, msg, wp, lp))

    _DCOMP_WNDPROC_REF = _proc
    wc = _WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
    wc.style = 0
    wc.lpfnWndProc = _proc
    wc.cbClsExtra = 0
    wc.cbWndExtra = 0
    wc.hInstance = hinst
    wc.hIcon = None
    wc.hCursor = None
    wc.hbrBackground = None
    wc.lpszMenuName = None
    wc.lpszClassName = cls_name
    wc.hIconSm = None
    u32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
    u32.RegisterClassExW.restype = wintypes.ATOM
    atom = int(u32.RegisterClassExW(ctypes.byref(wc)) or 0)
    if atom:
        _DCOMP_WNDCLASS_ATOM = atom
    return cls_name


@dataclass(frozen=True)
class CompassVisualItem:
    """Resolution-independent GPU composition descriptor for one visible compass pin."""

    pin_id: str
    pill_bgra: bytes          # Premultiplied BGRA bytes of size `(pill_surf_w, pill_surf_h)` at full alpha
    pill_surf_w: int
    pill_surf_h: int
    pill_hash: int
    pill_x: float             # Sub-pixel X inside strip `[0..strip_w]`
    pill_y: float             # Sub-pixel Y inside strip `[0..strip_h]`
    opacity: float            # `0.0..1.0` applied via GPU `IDCompositionEffectGroup::SetOpacity`
    has_tick: bool
    tick_x: float             # Sub-pixel center X of directional chevron inside strip
    tick_y: float
    tick_color_hex: str
    is_aligned: bool


@lru_cache(maxsize=64)
def _render_tick_chevron_bgra(color_hex: str, is_aligned: bool) -> tuple[bytes, int]:
    """Render a tiny 12x8 premultiplied BGRA upward chevron texture once per `(color_hex, is_aligned)`."""
    p = ArgbPainter(_TICK_SURF_W, _TICK_SURF_H)
    cx = _TICK_SURF_W // 2
    col = parse_hex_rgba(color_hex, 250)
    p.line(cx, 2, cx, _TICK_SURF_H - 1, color=col, width=2 if is_aligned else 1)
    p.draw.polygon([(cx, 0), (cx - 3, 5), (cx + 3, 5)], fill=col)
    raw = rgba_to_premultiplied_bgra(p.image)
    return raw, hash(raw)


def assign_items_to_slots(
    items: list[Any],
    slot_pin_ids: list[str],
    slot_hashes: list[int],
    max_slots: int,
    *,
    get_pin_id: Any,
    get_hash: Any,
) -> list[tuple[int, Any]]:
    """Assign visible items to persistent visual/window slots prioritizing zero-upload reuse.

    Priority order:
      1. Exact `(pin_id, bitmap_hash)` match -> zero upload, continuous pin identity.
      2. Exact `bitmap_hash` match -> zero upload.
      3. Same `pin_id` -> continuous pin slot when label expands/collapses.
      4. Empty/unused slot before evicting a cached slot.
    """
    trimmed = items[:max_slots]
    available = list(range(max_slots))
    assigned: list[tuple[int, Any] | None] = [None] * len(trimmed)

    # Pass 1: exact pin_id + exact bitmap hash
    for idx, it in enumerate(trimmed):
        pid = get_pin_id(it)
        bh = get_hash(it)
        hit = next(
            (s for s in available if slot_pin_ids[s] == pid and slot_hashes[s] == bh and bh != 0),
            None,
        )
        if hit is not None:
            available.remove(hit)
            assigned[idx] = (hit, it)

    # Pass 2: exact bitmap hash
    for idx, it in enumerate(trimmed):
        if assigned[idx] is not None:
            continue
        bh = get_hash(it)
        hit = next((s for s in available if slot_hashes[s] == bh and bh != 0), None)
        if hit is not None:
            available.remove(hit)
            assigned[idx] = (hit, it)

    # Pass 3: same pin_id
    for idx, it in enumerate(trimmed):
        if assigned[idx] is not None:
            continue
        pid = get_pin_id(it)
        hit = next((s for s in available if pid and slot_pin_ids[s] == pid), None)
        if hit is not None:
            available.remove(hit)
            assigned[idx] = (hit, it)

    # Pass 4: empty slot first, else oldest available
    available.sort(key=lambda s: (0 if slot_hashes[s] == 0 else 1, s))
    for idx, it in enumerate(trimmed):
        if assigned[idx] is not None:
            continue
        s = available.pop(0)
        assigned[idx] = (s, it)

    return [pair for pair in assigned if pair is not None]


class _DCompPinSlot:
    """Persistent GPU visual unit for one compass pin inside `DirectCompositionCompassPresenter`."""

    def __init__(self) -> None:
        self.group_vis = ctypes.c_void_p()
        self.pill_vis = ctypes.c_void_p()
        self.tick_vis = ctypes.c_void_p()
        self.effect_grp = ctypes.c_void_p()
        self.pill_surf = ctypes.c_void_p()
        self.tick_surf = ctypes.c_void_p()

        self.pill_surf_size: tuple[int, int] = (0, 0)
        self.pin_id: str = ""
        self.pill_hash: int = 0
        self.tick_hash: int = 0
        self.attached: bool = False
        self.tick_attached: bool = False
        self.last_pill_xy: tuple[float, float] = (-9999.0, -9999.0)
        self.last_tick_xy: tuple[float, float] = (-9999.0, -9999.0)
        self.last_opacity: float = -1.0
        self.fn_pill_ox: Any = None
        self.fn_pill_oy: Any = None
        self.fn_pill_content: Any = None
        self.fn_tick_ox: Any = None
        self.fn_tick_oy: Any = None
        self.fn_opacity: Any = None
        self.fn_grp_add: Any = None
        self.fn_grp_rem: Any = None

    def release(self) -> None:
        _com_release(self.tick_surf)
        _com_release(self.pill_surf)
        _com_release(self.effect_grp)
        _com_release(self.tick_vis)
        _com_release(self.pill_vis)
        _com_release(self.group_vis)
        self.pill_surf_size = (0, 0)
        self.pill_hash = 0
        self.tick_hash = 0
        self.attached = False
        self.tick_attached = False
        self.last_pill_xy = (-9999.0, -9999.0)
        self.last_tick_xy = (-9999.0, -9999.0)
        self.last_opacity = -1.0


class DirectCompositionCompassPresenter:
    """Single-HWND DirectComposition + D3D11 GPU visual tree presenter (thread-local to RenderThread)."""

    def __init__(self, max_slots: int = 6) -> None:
        self.max_slots = max(1, int(max_slots))
        self.available = (os.name == "nt" and sys.platform == "win32" and HAS_PIL)
        self._initialized = False
        self._hwnd: int = 0
        self._visible: bool = False
        self._window_rect: tuple[int, int, int, int] = (0, 0, 0, 0)

        self._u32: Any = None
        self._k32: Any = None
        self._d3d11_dll: Any = None
        self._dcomp_dll: Any = None

        self._d3d_dev = ctypes.c_void_p()
        self._d3d_ctx = ctypes.c_void_p()
        self._dxgi_dev = ctypes.c_void_p()
        self._dcomp_dev = ctypes.c_void_p()
        self._dcomp_target = ctypes.c_void_p()
        self._root_vis = ctypes.c_void_p()
        self._slots: list[_DCompPinSlot] = [_DCompPinSlot() for _ in range(self.max_slots)]

        # Telemetry counters (pure in-memory, zero disk I/O)
        self.stats: dict[str, int] = {
            "commits": 0,
            "pill_uploads": 0,
            "tick_uploads": 0,
            "offset_updates": 0,
            "opacity_updates": 0,
            "window_moves": 0,
            "reinit_count": 0,
        }
        self._present_ms: deque[float] = deque(maxlen=240)

    @property
    def visible(self) -> bool:
        return self._visible

    def _init_device_and_hwnd(self, sx: int, sy: int, sw: int, sh: int) -> bool:
        if not self.available:
            return False
        if self._initialized and self._hwnd and self._dcomp_dev.value:
            return True
        self._teardown_com_only()
        try:
            if self._d3d11_dll is None:
                self._d3d11_dll = ctypes.WinDLL("d3d11")
                self._dcomp_dll = ctypes.WinDLL("dcomp")
                self._u32 = ctypes.WinDLL("user32", use_last_error=True)
                self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)

                self._d3d11_dll.D3D11CreateDevice.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_uint32,
                    wintypes.HMODULE,
                    ctypes.c_uint32,
                    ctypes.c_void_p,
                    ctypes.c_uint32,
                    ctypes.c_uint32,
                    ctypes.POINTER(ctypes.c_void_p),
                    ctypes.POINTER(ctypes.c_uint32),
                    ctypes.POINTER(ctypes.c_void_p),
                ]
                self._d3d11_dll.D3D11CreateDevice.restype = ctypes.c_int32
                self._dcomp_dll.DCompositionCreateDevice.argtypes = [
                    ctypes.c_void_p,
                    ctypes.POINTER(_GUID),
                    ctypes.POINTER(ctypes.c_void_p),
                ]
                self._dcomp_dll.DCompositionCreateDevice.restype = ctypes.c_int32
                self._u32.CreateWindowExW.argtypes = [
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
                self._u32.CreateWindowExW.restype = wintypes.HWND
                self._u32.DestroyWindow.argtypes = [wintypes.HWND]
                self._u32.DestroyWindow.restype = wintypes.BOOL
                self._u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
                self._u32.ShowWindow.restype = wintypes.BOOL
                self._u32.SetWindowPos.argtypes = [
                    wintypes.HWND,
                    wintypes.HWND,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    wintypes.UINT,
                ]
                self._u32.SetWindowPos.restype = wintypes.BOOL
                self._u32.SetLayeredWindowAttributes.argtypes = [
                    wintypes.HWND,
                    wintypes.COLORREF,
                    wintypes.BYTE,
                    wintypes.DWORD,
                ]
                self._u32.SetLayeredWindowAttributes.restype = wintypes.BOOL
                self._k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
                self._k32.GetModuleHandleW.restype = wintypes.HMODULE

            if not self._hwnd:
                hinst = self._k32.GetModuleHandleW(None)
                cls_name = _ensure_dcomp_window_class(self._u32, hinst)
                ex_style = (
                    _WS_EX_NOREDIRECTIONBITMAP
                    | _WS_EX_TOPMOST
                    | _WS_EX_TRANSPARENT
                    | _WS_EX_TOOLWINDOW
                    | _WS_EX_LAYERED
                    | _WS_EX_NOACTIVATE
                )
                hwnd = self._u32.CreateWindowExW(
                    ex_style,
                    cls_name,
                    "PlayAssistantOverlay:compass_dcomp",
                    _WS_POPUP,
                    int(sx),
                    int(sy),
                    max(16, int(sw)),
                    max(16, int(sh)),
                    None,
                    None,
                    hinst,
                    None,
                )
                if not hwnd:
                    self.available = False
                    return False
                self._hwnd = int(hwnd)
                self._window_rect = (int(sx), int(sy), max(16, int(sw)), max(16, int(sh)))
                if not enforce_clickthrough_hwnd(self._hwnd, exclude_capture=False):
                    self._u32.DestroyWindow(self._hwnd)
                    self._hwnd = 0
                    self.available = False
                    return False
                # Required on Windows 10/11 when WS_EX_LAYERED is combined with WS_EX_NOREDIRECTIONBITMAP:
                # initializes layered alpha=255 so DWM composites the DirectComposition tree while preserving click-through.
                self._u32.SetLayeredWindowAttributes(self._hwnd, 0, 255, _LWA_ALPHA)
                self._u32.ShowWindow(self._hwnd, SW_HIDE)

            dev = ctypes.c_void_p()
            ctx = ctypes.c_void_p()
            fl = ctypes.c_uint32()
            hr = _u32_hr(
                self._d3d11_dll.D3D11CreateDevice(
                    None,
                    _D3D_DRIVER_TYPE_HARDWARE,
                    None,
                    _D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                    None,
                    0,
                    _D3D11_SDK_VERSION,
                    ctypes.byref(dev),
                    ctypes.byref(fl),
                    ctypes.byref(ctx),
                )
            )
            if hr != _S_OK or not dev.value or not ctx.value:
                _com_release(ctx)
                _com_release(dev)
                self.available = False
                return False
            self._d3d_dev = dev
            self._d3d_ctx = ctx

            hr_qi, dxgi_dev = _com_query_interface(dev, _IID_IDXGIDevice)
            if hr_qi != _S_OK or not dxgi_dev.value:
                self._teardown_com_only()
                self.available = False
                return False
            self._dxgi_dev = dxgi_dev

            dcomp_dev = ctypes.c_void_p()
            hr_dc = _u32_hr(
                self._dcomp_dll.DCompositionCreateDevice(
                    dxgi_dev, ctypes.byref(_IID_IDCompositionDevice), ctypes.byref(dcomp_dev)
                )
            )
            if hr_dc != _S_OK or not dcomp_dev.value:
                self._teardown_com_only()
                self.available = False
                return False
            self._dcomp_dev = dcomp_dev

            # Bind hot vtable functions
            self._fn_commit = _vtable_fn(dcomp_dev, 3, ctypes.c_int32)
            self._fn_create_target = _vtable_fn(
                dcomp_dev, 6, ctypes.c_int32, wintypes.HWND, wintypes.BOOL, ctypes.POINTER(ctypes.c_void_p)
            )
            self._fn_create_visual = _vtable_fn(dcomp_dev, 7, ctypes.c_int32, ctypes.POINTER(ctypes.c_void_p))
            self._fn_create_surface = _vtable_fn(
                dcomp_dev,
                8,
                ctypes.c_int32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_void_p),
            )
            self._fn_create_effect_group = _vtable_fn(dcomp_dev, 23, ctypes.c_int32, ctypes.POINTER(ctypes.c_void_p))
            self._fn_update_sub = _vtable_fn(
                ctx,
                48,
                None,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.POINTER(_D3D11_BOX),
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
            )

            tgt = ctypes.c_void_p()
            if _u32_hr(self._fn_create_target(dcomp_dev, self._hwnd, True, ctypes.byref(tgt))) != _S_OK or not tgt.value:
                self._teardown_com_only()
                self.available = False
                return False
            self._dcomp_target = tgt

            rvis = ctypes.c_void_p()
            if _u32_hr(self._fn_create_visual(dcomp_dev, ctypes.byref(rvis))) != _S_OK or not rvis.value:
                self._teardown_com_only()
                self.available = False
                return False
            self._root_vis = rvis

            fn_set_root = _vtable_fn(tgt, 3, ctypes.c_int32, ctypes.c_void_p)
            if _u32_hr(fn_set_root(tgt, rvis)) != _S_OK:
                self._teardown_com_only()
                self.available = False
                return False

            self._fn_root_add = _vtable_fn(
                rvis, 16, ctypes.c_int32, ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p
            )
            self._fn_root_remove = _vtable_fn(rvis, 17, ctypes.c_int32, ctypes.c_void_p)

            # Pre-create visual nodes + effect groups + 12x8 tick surfaces for all 6 pin slots
            for sl in self._slots:
                if _u32_hr(self._fn_create_visual(dcomp_dev, ctypes.byref(sl.group_vis))) != _S_OK:
                    raise RuntimeError("CreateVisual(group) failed")
                if _u32_hr(self._fn_create_visual(dcomp_dev, ctypes.byref(sl.pill_vis))) != _S_OK:
                    raise RuntimeError("CreateVisual(pill) failed")
                if _u32_hr(self._fn_create_visual(dcomp_dev, ctypes.byref(sl.tick_vis))) != _S_OK:
                    raise RuntimeError("CreateVisual(tick) failed")
                if _u32_hr(self._fn_create_effect_group(dcomp_dev, ctypes.byref(sl.effect_grp))) != _S_OK:
                    raise RuntimeError("CreateEffectGroup failed")
                if (
                    _u32_hr(
                        self._fn_create_surface(
                            dcomp_dev,
                            _TICK_SURF_W,
                            _TICK_SURF_H,
                            _DXGI_FORMAT_B8G8R8A8_UNORM,
                            _DXGI_ALPHA_MODE_PREMULTIPLIED,
                            ctypes.byref(sl.tick_surf),
                        )
                    )
                    != _S_OK
                ):
                    raise RuntimeError("CreateSurface(tick) failed")

                # IDCompositionVisual::SetEffect is vtable slot 10 (slot 14 is SetClip, which clips visual to empty!)
                fn_set_eff = _vtable_fn(sl.group_vis, 10, ctypes.c_int32, ctypes.c_void_p)
                sl.fn_grp_add = _vtable_fn(
                    sl.group_vis, 16, ctypes.c_int32, ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p
                )
                sl.fn_grp_rem = _vtable_fn(sl.group_vis, 17, ctypes.c_int32, ctypes.c_void_p)
                fn_tick_content = _vtable_fn(sl.tick_vis, 15, ctypes.c_int32, ctypes.c_void_p)
                sl.fn_pill_ox = _vtable_fn(sl.pill_vis, 4, ctypes.c_int32, ctypes.c_float)
                sl.fn_pill_oy = _vtable_fn(sl.pill_vis, 6, ctypes.c_int32, ctypes.c_float)
                sl.fn_pill_content = _vtable_fn(sl.pill_vis, 15, ctypes.c_int32, ctypes.c_void_p)
                sl.fn_tick_ox = _vtable_fn(sl.tick_vis, 4, ctypes.c_int32, ctypes.c_float)
                sl.fn_tick_oy = _vtable_fn(sl.tick_vis, 6, ctypes.c_int32, ctypes.c_float)
                sl.fn_opacity = _vtable_fn(sl.effect_grp, 4, ctypes.c_int32, ctypes.c_float)
                if _u32_hr(fn_set_eff(sl.group_vis, sl.effect_grp)) != _S_OK:
                    raise RuntimeError("IDCompositionVisual::SetEffect failed")
                if _u32_hr(fn_tick_content(sl.tick_vis, sl.tick_surf)) != _S_OK:
                    raise RuntimeError("IDCompositionVisual::SetContent(tick) failed")
                if _u32_hr(sl.fn_grp_add(sl.group_vis, sl.pill_vis, False, None)) != _S_OK:
                    raise RuntimeError("IDCompositionVisual::AddVisual(pill) failed")

            self._initialized = True
            return True
        except Exception as exc:
            _LOG.warning("DirectComposition initialization failed, falling back to single ARGB surface: %s", exc)
            self._teardown_com_only()
            self.available = False
            return False

    def _upload_dcomp_surface(self, surf: ctypes.c_void_p, bgra_bytes: bytes, w: int, h: int) -> bool:
        fn_begin = _vtable_fn(
            surf,
            3,
            ctypes.c_int32,
            ctypes.POINTER(wintypes.RECT),
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.POINT),
        )
        fn_end = _vtable_fn(surf, 4, ctypes.c_int32)
        atlas_tex = ctypes.c_void_p()
        off = wintypes.POINT()
        rc = wintypes.RECT(0, 0, int(w), int(h))
        hr = _u32_hr(
            fn_begin(surf, ctypes.byref(rc), ctypes.byref(_IID_ID3D11Texture2D), ctypes.byref(atlas_tex), ctypes.byref(off))
        )
        if hr != _S_OK or not atlas_tex.value:
            return False
        try:
            raw_buf = (ctypes.c_ubyte * len(bgra_bytes)).from_buffer_copy(bgra_bytes)
            box = _D3D11_BOX(int(off.x), int(off.y), 0, int(off.x + w), int(off.y + h), 1)
            self._fn_update_sub(
                self._d3d_ctx,
                atlas_tex,
                0,
                ctypes.byref(box),
                ctypes.cast(raw_buf, ctypes.c_void_p),
                int(w * 4),
                0,
            )
        finally:
            _com_release(atlas_tex)
        return _u32_hr(fn_end(surf)) == _S_OK

    def present_frame(
        self,
        *,
        strip_screen_rect: tuple[int, int, int, int],
        items: list[CompassVisualItem],
    ) -> bool:
        """Update GPU visual offsets, opacities, and changed textures, then execute 1 atomic `Commit()`."""
        if not items:
            self.hide()
            return True
        sx, sy, sw, sh = (int(v) for v in strip_screen_rect)
        t0 = time.perf_counter()
        if not self._init_device_and_hwnd(sx, sy, sw, sh):
            return False

        dirty = False

        # Move/resize the single container HWND ONLY if the game window bounds changed (0 calls in steady play)
        if self._window_rect != (sx, sy, sw, sh):
            if self._u32.SetWindowPos(
                self._hwnd,
                HWND_TOPMOST,
                sx,
                sy,
                sw,
                sh,
                SWP_NOACTIVATE | (SWP_SHOWWINDOW if not self._visible else 0),
            ):
                self._window_rect = (sx, sy, sw, sh)
                self._visible = True
                self.stats["window_moves"] += 1
        elif not self._visible:
            if self._u32.SetWindowPos(
                self._hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOSIZE | (0x0002),  # SWP_NOMOVE
            ):
                self._visible = True

        slot_pids = [s.pin_id for s in self._slots]
        slot_hashes = [s.pill_hash for s in self._slots]
        assignments = assign_items_to_slots(
            items,
            slot_pids,
            slot_hashes,
            self.max_slots,
            get_pin_id=lambda it: it.pin_id,
            get_hash=lambda it: it.pill_hash,
        )
        used_indices: set[int] = set()

        for slot_idx, item in assignments:
            used_indices.add(slot_idx)
            sl = self._slots[slot_idx]
            sl.pin_id = item.pin_id

            # 1. Ensure pill surface exists at fixed `(pill_surf_w, pill_surf_h)` and upload ONLY if hash changed
            req_sz = (int(item.pill_surf_w), int(item.pill_surf_h))
            if not sl.pill_surf.value or sl.pill_surf_size != req_sz:
                _com_release(sl.pill_surf)
                hr_cs = _u32_hr(
                    self._fn_create_surface(
                        self._dcomp_dev,
                        req_sz[0],
                        req_sz[1],
                        _DXGI_FORMAT_B8G8R8A8_UNORM,
                        _DXGI_ALPHA_MODE_PREMULTIPLIED,
                        ctypes.byref(sl.pill_surf),
                    )
                )
                if hr_cs != _S_OK or not sl.pill_surf.value:
                    self._handle_device_loss()
                    return False
                sl.fn_pill_content(sl.pill_vis, sl.pill_surf)
                sl.pill_surf_size = req_sz
                sl.pill_hash = 0
                dirty = True

            if sl.pill_hash != item.pill_hash:
                if not self._upload_dcomp_surface(sl.pill_surf, item.pill_bgra, req_sz[0], req_sz[1]):
                    self._handle_device_loss()
                    return False
                sl.pill_hash = item.pill_hash
                self.stats["pill_uploads"] += 1
                dirty = True

            # 2. Sub-pixel GPU visual offset for pill
            px_f = round(float(item.pill_x), 2)
            py_f = round(float(item.pill_y), 2)
            if sl.last_pill_xy != (px_f, py_f):
                sl.fn_pill_ox(sl.pill_vis, ctypes.c_float(px_f))
                sl.fn_pill_oy(sl.pill_vis, ctypes.c_float(py_f))
                sl.last_pill_xy = (px_f, py_f)
                self.stats["offset_updates"] += 1
                dirty = True

            # 3. Directional chevron tick visual (uploaded once per color/align; slides on GPU!)
            if item.has_tick:
                t_bytes, t_hash = _render_tick_chevron_bgra(item.tick_color_hex, item.is_aligned)
                if sl.tick_hash != t_hash:
                    if not self._upload_dcomp_surface(sl.tick_surf, t_bytes, _TICK_SURF_W, _TICK_SURF_H):
                        self._handle_device_loss()
                        return False
                    sl.tick_hash = t_hash
                    self.stats["tick_uploads"] += 1
                    dirty = True
                tx_f = round(float(item.tick_x) - (_TICK_SURF_W * 0.5), 2)
                ty_f = round(float(item.tick_y), 2)
                if sl.last_tick_xy != (tx_f, ty_f):
                    sl.fn_tick_ox(sl.tick_vis, ctypes.c_float(tx_f))
                    sl.fn_tick_oy(sl.tick_vis, ctypes.c_float(ty_f))
                    sl.last_tick_xy = (tx_f, ty_f)
                    dirty = True
                if not sl.tick_attached:
                    sl.fn_grp_add(sl.group_vis, sl.tick_vis, True, sl.pill_vis)
                    sl.tick_attached = True
                    dirty = True
            elif sl.tick_attached:
                sl.fn_grp_rem(sl.group_vis, sl.tick_vis)
                sl.tick_attached = False
                dirty = True

            # 4. GPU composition shader opacity (`IDCompositionEffectGroup::SetOpacity(float)`)
            op_f = round(max(0.05, min(1.0, float(item.opacity))), 3)
            if abs(sl.last_opacity - op_f) >= 0.012:
                sl.fn_opacity(sl.effect_grp, ctypes.c_float(op_f))
                sl.last_opacity = op_f
                self.stats["opacity_updates"] += 1
                dirty = True

            if not sl.attached:
                self._fn_root_add(self._root_vis, sl.group_vis, False, None)
                sl.attached = True
                dirty = True

        # Detach any unused pin visuals (preserving their VRAM textures & hashes for zero-upload re-entry!)
        for idx_unused in range(self.max_slots):
            if idx_unused not in used_indices:
                sl_u = self._slots[idx_unused]
                if sl_u.attached:
                    self._fn_root_remove(self._root_vis, sl_u.group_vis)
                    sl_u.attached = False
                    dirty = True

        if dirty:
            if _u32_hr(self._fn_commit(self._dcomp_dev)) != _S_OK:
                self._handle_device_loss()
                return False
            self.stats["commits"] += 1

        self._present_ms.append((time.perf_counter() - t0) * 1000.0)
        return True

    def _handle_device_loss(self) -> None:
        self.stats["reinit_count"] += 1
        self._teardown_com_only()

    def hide(self) -> None:
        if not self._visible:
            return
        self._visible = False
        if self._initialized and self._dcomp_dev.value and self._root_vis.value:
            any_detached = False
            for sl in self._slots:
                if sl.attached:
                    self._fn_root_remove(self._root_vis, sl.group_vis)
                    sl.attached = False
                    any_detached = True
            if any_detached:
                try:
                    self._fn_commit(self._dcomp_dev)
                    self.stats["commits"] += 1
                except Exception:
                    pass
        if self._hwnd and self._u32 is not None:
            try:
                self._u32.ShowWindow(self._hwnd, SW_HIDE)
            except Exception:
                pass

    def _teardown_com_only(self) -> None:
        self._initialized = False
        for sl in self._slots:
            sl.release()
        _com_release(self._root_vis)
        _com_release(self._dcomp_target)
        _com_release(self._dcomp_dev)
        _com_release(self._dxgi_dev)
        _com_release(self._d3d_ctx)
        _com_release(self._d3d_dev)

    def destroy(self) -> None:
        self.hide()
        self._teardown_com_only()
        if self._hwnd and self._u32 is not None:
            hwnd = self._hwnd
            self._hwnd = 0
            try:
                self._u32.DestroyWindow(hwnd)
            except Exception:
                pass

    def get_diagnostics(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "backend": "dcomp_d3d11",
            "available": self.available,
            "initialized": self._initialized,
            "visible": self._visible,
            **self.stats,
        }
        if self._present_ms:
            vals = sorted(self._present_ms)
            n = len(vals)
            out["present_p50_ms"] = round(vals[n // 2], 4)
            out["present_p95_ms"] = round(vals[min(n - 1, int(n * 0.95))], 4)
            out["present_max_ms"] = round(vals[-1], 4)
        return out


class SingleWindowArgbCompassPresenter:
    """Single fixed-size Win32 ARGB strip presenter (zero multi-window DeferWindowPos churn)."""

    def __init__(self) -> None:
        self.surface = ArgbOverlaySurface(name="compass_single_strip", exclude_capture=False, lazy_hwnd=True)
        self.stats: dict[str, int] = {"presents": 0}

    @property
    def visible(self) -> bool:
        return self.surface.visible

    def present_rgba(self, rgba_img: Any, *, x: int, y: int) -> bool:
        ok = self.surface.present(rgba_img, x=x, y=y, global_alpha=245)
        if ok:
            self.stats["presents"] += 1
        return ok

    def hide(self) -> None:
        if self.surface.visible:
            self.surface.hide()

    def destroy(self) -> None:
        self.surface.destroy()

    def get_diagnostics(self) -> dict[str, Any]:
        return {"backend": "single_argb", "visible": self.visible, **self.stats}
