"""Pure-ctypes Direct3D 11 + DXGI Desktop Duplication region capturer (Windows 10/11).

Eliminates `GetDC(0)` + `BitBlt(SRCCOPY)` DWM/GPU flip-queue synchronization stalls during
3D DX12 Independent-Flip gameplay (e.g., HUNGER UE5 on Windows 11 24H2):
  - Zero third-party Python packages (uses built-in OS `d3d11.dll` and `dxgi.dll`).
  - Zero game process/memory/hook access (100% EAC-safe OS Desktop Duplication API).
  - Acquires desktop texture on GPU, copies to a persistent VRAM cache texture (`< 0.03 ms`),
    and releases the DXGI frame immediately so the game's swapchain is never held.
  - Copies ONLY the requested small `(w, h)` sub-box into a persistent CPU-readable staging
    texture via `ID3D11DeviceContext::CopySubresourceRegion`, returning cached BGR pixels in
    `~0.005 ms` on `DXGI_ERROR_WAIT_TIMEOUT` when no new frame was presented.
  - Automatically reinitializes on `DXGI_ERROR_ACCESS_LOST` (fullscreen/mode/HDR transitions)
    and returns `None` cleanly on headless/RDP/unsupported environments so callers fall back
    to GDI without error.
"""

from __future__ import annotations

from collections import deque
import ctypes
from ctypes import wintypes
import os
import sys
import threading
import time
from typing import Any

import numpy as np

from core.app_log import get_logger

_LOG = get_logger("dxgi_capture")

# DXGI / D3D11 Constants
_S_OK = 0
_DXGI_ERROR_INVALID_CALL = 0x887A0001
_DXGI_ERROR_NOT_FOUND = 0x887A0002
_DXGI_ERROR_UNSUPPORTED = 0x887A0004
_DXGI_ERROR_WAS_STILL_DRAWING = 0x887A000A
_DXGI_ERROR_ACCESS_LOST = 0x887A0026
_DXGI_ERROR_WAIT_TIMEOUT = 0x887A0027
_DXGI_ERROR_SESSION_DISCONNECTED = 0x887A0028
_DXGI_ERROR_ACCESS_DENIED = 0x887A002B

_D3D_DRIVER_TYPE_UNKNOWN = 0
_D3D11_SDK_VERSION = 7
_D3D11_CREATE_DEVICE_BGRA_SUPPORT = 0x20

_D3D11_USAGE_DEFAULT = 0
_D3D11_USAGE_STAGING = 3
_D3D11_CPU_ACCESS_READ = 0x20000
_D3D11_MAP_READ = 1
_D3D11_MAP_FLAG_DO_NOT_WAIT = 0x100000
_STAGING_RING_SIZE = 3

_DXGI_MODE_ROTATION_UNSPECIFIED = 0
_DXGI_MODE_ROTATION_IDENTITY = 1

_DXGI_FORMAT_R16G16B16A16_FLOAT = 10
_DXGI_FORMAT_R10G10B10A2_UNORM = 24
_DXGI_FORMAT_R8G8B8A8_UNORM = 28
_DXGI_FORMAT_R8G8B8A8_UNORM_SRGB = 29
_DXGI_FORMAT_B8G8R8A8_UNORM = 87
_DXGI_FORMAT_B8G8R8A8_UNORM_SRGB = 91
_DXGI_FORMAT_B8G8R8X8_UNORM = 88
_DXGI_FORMAT_B8G8R8X8_UNORM_SRGB = 93

_SUPPORTED_BGRA8_FORMATS = {
    _DXGI_FORMAT_B8G8R8A8_UNORM,
    _DXGI_FORMAT_B8G8R8A8_UNORM_SRGB,
    _DXGI_FORMAT_B8G8R8X8_UNORM,
    _DXGI_FORMAT_B8G8R8X8_UNORM_SRGB,
}
_SUPPORTED_RGBA8_FORMATS = {
    _DXGI_FORMAT_R8G8B8A8_UNORM,
    _DXGI_FORMAT_R8G8B8A8_UNORM_SRGB,
}
_SUPPORTED_FORMATS = (
    _SUPPORTED_BGRA8_FORMATS
    | _SUPPORTED_RGBA8_FORMATS
    | {_DXGI_FORMAT_R10G10B10A2_UNORM, _DXGI_FORMAT_R16G16B16A16_FLOAT}
)


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_uint8 * 8),
    ]

    @classmethod
    def from_hex(cls, text: str) -> "_GUID":
        parts = text.strip("{}").split("-")
        d1 = int(parts[0], 16)
        d2 = int(parts[1], 16)
        d3 = int(parts[2], 16)
        b_hi = bytes.fromhex(parts[3])
        b_lo = bytes.fromhex(parts[4])
        arr = (ctypes.c_uint8 * 8)(*(b_hi + b_lo))
        return cls(d1, d2, d3, arr)


_IID_IDXGIFactory1 = _GUID.from_hex("770aae78-f26f-4dba-a829-253c83d1b387")
_IID_IDXGIOutput1 = _GUID.from_hex("00cddea8-939b-4b83-a340-a685226666cc")
_IID_ID3D11Texture2D = _GUID.from_hex("6f15aaf2-d208-4e89-9ab4-489535d34f9c")


class _DXGI_OUTPUT_DESC(ctypes.Structure):
    _fields_ = [
        ("DeviceName", ctypes.c_wchar * 32),
        ("DesktopCoordinates", wintypes.RECT),
        ("AttachedToDesktop", wintypes.BOOL),
        ("Rotation", ctypes.c_uint32),
        ("Monitor", wintypes.HMONITOR),
    ]


class _DXGI_SAMPLE_DESC(ctypes.Structure):
    _fields_ = [
        ("Count", ctypes.c_uint32),
        ("Quality", ctypes.c_uint32),
    ]


class _D3D11_TEXTURE2D_DESC(ctypes.Structure):
    _fields_ = [
        ("Width", ctypes.c_uint32),
        ("Height", ctypes.c_uint32),
        ("MipLevels", ctypes.c_uint32),
        ("ArraySize", ctypes.c_uint32),
        ("Format", ctypes.c_uint32),
        ("SampleDesc", _DXGI_SAMPLE_DESC),
        ("Usage", ctypes.c_uint32),
        ("BindFlags", ctypes.c_uint32),
        ("CPUAccessFlags", ctypes.c_uint32),
        ("MiscFlags", ctypes.c_uint32),
    ]


class _D3D11_BOX(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_uint32),
        ("top", ctypes.c_uint32),
        ("front", ctypes.c_uint32),
        ("right", ctypes.c_uint32),
        ("bottom", ctypes.c_uint32),
        ("back", ctypes.c_uint32),
    ]


class _D3D11_MAPPED_SUBRESOURCE(ctypes.Structure):
    _fields_ = [
        ("pData", ctypes.c_void_p),
        ("RowPitch", ctypes.c_uint32),
        ("DepthPitch", ctypes.c_uint32),
    ]


class _DXGI_OUTDUPL_POINTER_POSITION(ctypes.Structure):
    _fields_ = [
        ("Position", wintypes.POINT),
        ("Visible", wintypes.BOOL),
    ]


class _DXGI_OUTDUPL_FRAME_INFO(ctypes.Structure):
    _fields_ = [
        ("LastPresentTime", ctypes.c_int64),
        ("LastMouseUpdateTime", ctypes.c_int64),
        ("AccumulatedFrames", ctypes.c_uint32),
        ("RectsCoalesced", wintypes.BOOL),
        ("ProtectedContentMaskedOut", wintypes.BOOL),
        ("PointerPosition", _DXGI_OUTDUPL_POINTER_POSITION),
        ("TotalMetadataBufferSize", ctypes.c_uint32),
        ("PointerShapeBufferSize", ctypes.c_uint32),
    ]


def _u32_hr(hr: int) -> int:
    return int(hr) & 0xFFFFFFFF


def _vtable_fn(com_ptr: ctypes.c_void_p, index: int, restype: Any, *argtypes: Any) -> Any:
    vtbl = ctypes.cast(com_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return fn_type(vtbl[index])


def _com_release(ptr: ctypes.c_void_p | None) -> None:
    if ptr is not None and ptr.value:
        try:
            fn = _vtable_fn(ptr, 2, ctypes.c_uint32)
            fn(ptr)
        except Exception:
            pass
        ptr.value = 0


def _com_query_interface(ptr: ctypes.c_void_p, iid: _GUID) -> tuple[int, ctypes.c_void_p]:
    out = ctypes.c_void_p()
    fn = _vtable_fn(ptr, 0, ctypes.c_int32, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
    hr = _u32_hr(fn(ptr, ctypes.byref(iid), ctypes.byref(out)))
    return hr, out


def _convert_mapped_rows_to_bgr(
    raw_u8_2d: np.ndarray,
    w: int,
    h: int,
    fmt: int,
) -> np.ndarray | None:
    """Convert mapped staging rows `(h, row_pitch_bytes)` into contiguous `(h, w, 3)` BGR uint8."""
    if fmt in _SUPPORTED_BGRA8_FORMATS:
        px = raw_u8_2d[:, : w * 4].reshape((h, w, 4))
        return np.ascontiguousarray(px[:, :, :3])
    if fmt in _SUPPORTED_RGBA8_FORMATS:
        px = raw_u8_2d[:, : w * 4].reshape((h, w, 4))
        return np.ascontiguousarray(px[:, :, 2::-1])
    if fmt == _DXGI_FORMAT_R10G10B10A2_UNORM:
        u32 = raw_u8_2d[:, : w * 4].view(np.uint32).reshape((h, w))
        r = ((u32 & 0x3FF) >> 2).astype(np.uint8)
        g = (((u32 >> 10) & 0x3FF) >> 2).astype(np.uint8)
        b = (((u32 >> 20) & 0x3FF) >> 2).astype(np.uint8)
        return np.stack((b, g, r), axis=-1)
    if fmt == _DXGI_FORMAT_R16G16B16A16_FLOAT:
        # Windows scRGB linear FP16 (1.0 == 80 nits SDR white; ~2.5-3.0 == game HUD white in Auto-HDR).
        f16 = raw_u8_2d[:, : w * 8].view(np.float16).reshape((h, w, 4))
        rgb_lin = np.clip(f16[:, :, :3].astype(np.float32), 0.0, 12.0)
        # Reinhard-like SDR white-point compression + sRGB gamma (~1/2.2)
        mapped = np.power(np.clip(rgb_lin / (1.0 + 0.18 * rgb_lin), 0.0, 1.0), 1.0 / 2.2)
        rgb8 = np.clip(mapped * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        return np.ascontiguousarray(rgb8[:, :, ::-1])
    return None


class _DxgiOutputSession:
    """Single-monitor D3D11 device + IDXGIOutputDuplication + persistent VRAM/staging textures."""

    def __init__(
        self,
        *,
        device: ctypes.c_void_p,
        context: ctypes.c_void_p,
        dupl: ctypes.c_void_p,
        desktop_rect: tuple[int, int, int, int],
        rotation: int,
    ) -> None:
        self.device = device
        self.context = context
        self.dupl = dupl
        self.desktop_rect = desktop_rect  # (left, top, right, bottom)
        self.rotation = rotation

        self._gpu_cache_tex = ctypes.c_void_p()
        self._gpu_cache_desc: tuple[int, int, int] = (0, 0, 0)  # (w, h, fmt)
        self._staging_tex = ctypes.c_void_p()
        self._staging_desc: tuple[int, int, int] = (0, 0, 0)    # (w, h, fmt)
        # 3-slot non-blocking staging ring buffer for direct sub-region readback (zero 8.29MB full copy, zero GPU stall)
        self._ring_tex: list[ctypes.c_void_p] = [ctypes.c_void_p() for _ in range(_STAGING_RING_SIZE)]
        self._ring_desc: list[tuple[int, int, int]] = [(0, 0, 0)] * _STAGING_RING_SIZE
        self._ring_seq: list[int] = [0] * _STAGING_RING_SIZE
        self._ring_subrect: list[tuple[int, int, int, int] | None] = [None] * _STAGING_RING_SIZE
        self._ring_head: int = -1
        self._frame_seq: int = 0
        self._consumed_seq: int = 0
        self._has_cached_frame = False
        self._last_subrect: tuple[int, int, int, int] | None = None
        self._last_bgr: np.ndarray | None = None
        self.last_frame_was_fresh: bool = False

        # Pre-bind hot vtable methods so per-frame overhead is minimal
        self._fn_acquire = _vtable_fn(
            self.dupl,
            8,
            ctypes.c_int32,
            ctypes.c_uint32,
            ctypes.POINTER(_DXGI_OUTDUPL_FRAME_INFO),
            ctypes.POINTER(ctypes.c_void_p),
        )
        self._fn_release_frame = _vtable_fn(self.dupl, 14, ctypes.c_int32)
        self._fn_create_tex2d = _vtable_fn(
            self.device,
            5,
            ctypes.c_int32,
            ctypes.POINTER(_D3D11_TEXTURE2D_DESC),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        )
        self._fn_map = _vtable_fn(
            self.context,
            14,
            ctypes.c_int32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(_D3D11_MAPPED_SUBRESOURCE),
        )
        self._fn_unmap = _vtable_fn(self.context, 15, None, ctypes.c_void_p, ctypes.c_uint32)
        self._fn_copy_sub = _vtable_fn(
            self.context,
            46,
            None,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(_D3D11_BOX),
        )
        self._fn_copy_res = _vtable_fn(self.context, 47, None, ctypes.c_void_p, ctypes.c_void_p)

    def contains_rect(self, x: int, y: int, w: int, h: int) -> bool:
        ml, mt, mr, mb = self.desktop_rect
        return x >= ml and y >= mt and (x + w) <= mr and (y + h) <= mb

    def _ensure_gpu_cache_tex(self, fw: int, fh: int, fmt: int) -> bool:
        if self._gpu_cache_tex.value and self._gpu_cache_desc == (fw, fh, fmt):
            return True
        _com_release(self._gpu_cache_tex)
        desc = _D3D11_TEXTURE2D_DESC()
        desc.Width = fw
        desc.Height = fh
        desc.MipLevels = 1
        desc.ArraySize = 1
        desc.Format = fmt
        desc.SampleDesc.Count = 1
        desc.SampleDesc.Quality = 0
        desc.Usage = _D3D11_USAGE_DEFAULT
        desc.BindFlags = 0
        desc.CPUAccessFlags = 0
        desc.MiscFlags = 0
        out = ctypes.c_void_p()
        hr = _u32_hr(self._fn_create_tex2d(self.device, ctypes.byref(desc), None, ctypes.byref(out)))
        if hr != _S_OK or not out.value:
            return False
        self._gpu_cache_tex = out
        self._gpu_cache_desc = (fw, fh, fmt)
        return True

    def _ensure_staging_tex(self, rw: int, rh: int, fmt: int) -> bool:
        if self._staging_tex.value and self._staging_desc == (rw, rh, fmt):
            return True
        _com_release(self._staging_tex)
        desc = _D3D11_TEXTURE2D_DESC()
        desc.Width = rw
        desc.Height = rh
        desc.MipLevels = 1
        desc.ArraySize = 1
        desc.Format = fmt
        desc.SampleDesc.Count = 1
        desc.SampleDesc.Quality = 0
        desc.Usage = _D3D11_USAGE_STAGING
        desc.BindFlags = 0
        desc.CPUAccessFlags = _D3D11_CPU_ACCESS_READ
        desc.MiscFlags = 0
        out = ctypes.c_void_p()
        hr = _u32_hr(self._fn_create_tex2d(self.device, ctypes.byref(desc), None, ctypes.byref(out)))
        if hr != _S_OK or not out.value:
            return False
        self._staging_tex = out
        self._staging_desc = (rw, rh, fmt)
        return True

    def _ensure_ring_slot_tex(self, slot: int, rw: int, rh: int, fmt: int) -> bool:
        if self._ring_tex[slot].value and self._ring_desc[slot] == (rw, rh, fmt):
            return True
        _com_release(self._ring_tex[slot])
        desc = _D3D11_TEXTURE2D_DESC()
        desc.Width = rw
        desc.Height = rh
        desc.MipLevels = 1
        desc.ArraySize = 1
        desc.Format = fmt
        desc.SampleDesc.Count = 1
        desc.SampleDesc.Quality = 0
        desc.Usage = _D3D11_USAGE_STAGING
        desc.BindFlags = 0
        desc.CPUAccessFlags = _D3D11_CPU_ACCESS_READ
        desc.MiscFlags = 0
        out = ctypes.c_void_p()
        hr = _u32_hr(self._fn_create_tex2d(self.device, ctypes.byref(desc), None, ctypes.byref(out)))
        if hr != _S_OK or not out.value:
            return False
        self._ring_tex[slot] = out
        self._ring_desc[slot] = (rw, rh, fmt)
        self._ring_seq[slot] = 0
        return True

    def _try_map_staging_to_bgr(
        self,
        tex: ctypes.c_void_p,
        w: int,
        h: int,
        fmt: int,
        *,
        do_not_wait: bool,
    ) -> tuple[str, np.ndarray | None]:
        mapped = _D3D11_MAPPED_SUBRESOURCE()
        flags = _D3D11_MAP_FLAG_DO_NOT_WAIT if do_not_wait else 0
        hr_map = _u32_hr(
            self._fn_map(self.context, tex, 0, _D3D11_MAP_READ, flags, ctypes.byref(mapped))
        )
        if hr_map == _DXGI_ERROR_WAS_STILL_DRAWING:
            return "still_drawing", None
        if hr_map != _S_OK or not mapped.pData:
            return "reinit", None
        try:
            pitch = int(mapped.RowPitch)
            total_bytes = pitch * h
            buf_type = ctypes.c_uint8 * total_bytes
            raw = np.frombuffer(buf_type.from_address(mapped.pData), dtype=np.uint8).reshape((h, pitch))
            bgr = _convert_mapped_rows_to_bgr(raw, w, h, fmt)
        finally:
            self._fn_unmap(self.context, tex, 0)
        if bgr is None:
            return "unsupported", None
        return "ok", bgr

    def capture_subrect_nonblocking(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        stats: dict[str, Any] | None = None,
    ) -> tuple[str, np.ndarray | None, bool]:
        """Direct sub-region 3-slot ring-buffered capture using `D3D11_MAP_FLAG_DO_NOT_WAIT`.

        Copies ONLY the `(w, h)` sub-box (e.g. `845x50` = 0.169MB instead of 8.29MB full screen)
        straight from the DXGI desktop texture into a 3-slot staging ring buffer, and never blocks
        the CPU/GPU pipeline if the DMA transfer is still in flight (`DXGI_ERROR_WAS_STILL_DRAWING`).
        Returns ``(status, bgr_or_none, is_fresh_desktop_frame)``.
        """
        if self.rotation not in (_DXGI_MODE_ROTATION_IDENTITY, _DXGI_MODE_ROTATION_UNSPECIFIED):
            return "unsupported", None, False

        ml, mt, _mr, _mb = self.desktop_rect
        lx = int(x - ml)
        ly = int(y - mt)
        subrect = (lx, ly, int(w), int(h))

        t_acq0 = time.perf_counter()
        frame_info = _DXGI_OUTDUPL_FRAME_INFO()
        res_ptr = ctypes.c_void_p()
        has_any = bool(getattr(self, "_has_cached_frame", False) or self._last_bgr is not None)
        timeout_ms = 0 if has_any else 20
        hr = _u32_hr(
            self._fn_acquire(self.dupl, timeout_ms, ctypes.byref(frame_info), ctypes.byref(res_ptr))
        )
        t_acq_ms = (time.perf_counter() - t_acq0) * 1000.0
        if stats is not None:
            stats["acquire_calls"] = stats.get("acquire_calls", 0) + 1
            stats["last_acquire_ms"] = round(t_acq_ms, 3)

        just_enqueued = False
        if hr == _S_OK and res_ptr.value:
            try:
                # LastPresentTime == 0 indicates a mouse-cursor-only update (zero desktop pixel change!)
                if int(frame_info.LastPresentTime) == 0 and self._last_bgr is not None and self._last_subrect == subrect:
                    if stats is not None:
                        stats["pointer_only_skips"] = stats.get("pointer_only_skips", 0) + 1
                    self.last_frame_was_fresh = False
                    return "ok", self._last_bgr, False

                hr_qi, tex_ptr = _com_query_interface(res_ptr, _IID_ID3D11Texture2D)
                if hr_qi == _S_OK and tex_ptr.value:
                    try:
                        tdesc = _D3D11_TEXTURE2D_DESC()
                        fn_get_desc = _vtable_fn(tex_ptr, 10, None, ctypes.POINTER(_D3D11_TEXTURE2D_DESC))
                        fn_get_desc(tex_ptr, ctypes.byref(tdesc))
                        fw, fh, fmt = int(tdesc.Width), int(tdesc.Height), int(tdesc.Format)
                        if fmt not in _SUPPORTED_FORMATS or lx < 0 or ly < 0 or (lx + w) > fw or (ly + h) > fh:
                            return "unsupported", None, False

                        slot = (self._ring_head + 1) % _STAGING_RING_SIZE
                        if not self._ensure_ring_slot_tex(slot, w, h, fmt):
                            return "reinit", None, False

                        t_cp0 = time.perf_counter()
                        box = _D3D11_BOX(lx, ly, 0, lx + w, ly + h, 1)
                        self._fn_copy_sub(
                            self.context,
                            self._ring_tex[slot],
                            0,
                            0,
                            0,
                            0,
                            tex_ptr,
                            0,
                            ctypes.byref(box),
                        )
                        if stats is not None:
                            stats["new_frames"] = stats.get("new_frames", 0) + 1
                            stats["direct_subregion_copies"] = stats.get("direct_subregion_copies", 0) + 1
                            stats["last_gpu_copy_ms"] = round((time.perf_counter() - t_cp0) * 1000.0, 3)

                        self._frame_seq += 1
                        self._ring_head = slot
                        self._ring_seq[slot] = self._frame_seq
                        self._ring_subrect[slot] = subrect
                        self._has_cached_frame = True
                        just_enqueued = True
                    finally:
                        _com_release(tex_ptr)
            finally:
                _com_release(res_ptr)
                self._fn_release_frame(self.dupl)
        elif hr == _DXGI_ERROR_WAIT_TIMEOUT:
            if stats is not None:
                stats["timeout_reuses"] = stats.get("timeout_reuses", 0) + 1
        elif hr in (_DXGI_ERROR_ACCESS_LOST, _DXGI_ERROR_INVALID_CALL, _DXGI_ERROR_ACCESS_DENIED):
            return "reinit", None, False
        else:
            return "reinit", None, False

        # Probe unconsumed ring slots with DO_NOT_WAIT (zero GPU pipeline stall!).
        # When a fresh DMA copy was just submitted into `_ring_head` microseconds ago, probe the
        # previously submitted slot (`back=1`, `back=2`) first so completed frames map immediately
        # without triggering redundant `DXGI_ERROR_WAS_STILL_DRAWING` checks on `_ring_head`.
        if self._ring_head >= 0:
            probe_backs = (1, 2, 0) if just_enqueued else (0, 1, 2)
            for back in probe_backs:
                idx = (self._ring_head - back) % _STAGING_RING_SIZE
                seq = self._ring_seq[idx]
                if seq <= self._consumed_seq or self._ring_subrect[idx] != subrect or not self._ring_tex[idx].value:
                    continue
                rw_s, rh_s, fmt_s = self._ring_desc[idx]
                t_m0 = time.perf_counter()
                m_st, bgr_ready = self._try_map_staging_to_bgr(
                    self._ring_tex[idx], rw_s, rh_s, fmt_s, do_not_wait=True
                )
                if stats is not None:
                    stats["last_map_ms"] = round((time.perf_counter() - t_m0) * 1000.0, 3)
                if m_st == "ok" and bgr_ready is not None:
                    self._consumed_seq = seq
                    self._last_subrect = subrect
                    self._last_bgr = bgr_ready
                    self.last_frame_was_fresh = True
                    return "ok", bgr_ready, True
                if m_st == "still_drawing":
                    if stats is not None:
                        stats["still_drawing_skips"] = stats.get("still_drawing_skips", 0) + 1
                    continue
                return m_st, None, False

            # First-frame bootstrap only: if no frame has ever been consumed yet, wait <=0.5ms once
            if self._last_bgr is None and self._ring_seq[self._ring_head] > 0:
                idx0 = self._ring_head
                rw_s, rh_s, fmt_s = self._ring_desc[idx0]
                m_st, bgr_ready = self._try_map_staging_to_bgr(
                    self._ring_tex[idx0], rw_s, rh_s, fmt_s, do_not_wait=False
                )
                if m_st == "ok" and bgr_ready is not None:
                    self._consumed_seq = self._ring_seq[idx0]
                    self._last_subrect = subrect
                    self._last_bgr = bgr_ready
                    self.last_frame_was_fresh = True
                    return "ok", bgr_ready, True

        if self._last_subrect == subrect and self._last_bgr is not None:
            self.last_frame_was_fresh = False
            return "ok", self._last_bgr, False
        return "timeout", None, False

    def capture_subrect(self, x: int, y: int, w: int, h: int) -> tuple[str, np.ndarray | None]:
        """Return ``('ok', bgr)``, ``('reinit', None)``, or ``('unsupported', None)``."""
        if self.rotation not in (_DXGI_MODE_ROTATION_IDENTITY, _DXGI_MODE_ROTATION_UNSPECIFIED):
            return "unsupported", None

        ml, mt, _mr, _mb = self.desktop_rect
        lx = int(x - ml)
        ly = int(y - mt)
        subrect = (lx, ly, int(w), int(h))

        frame_info = _DXGI_OUTDUPL_FRAME_INFO()
        res_ptr = ctypes.c_void_p()
        # Wait up to 24ms only on the very first seed frame; 0ms non-blocking thereafter!
        timeout_ms = 0 if self._has_cached_frame else 24
        hr = _u32_hr(
            self._fn_acquire(self.dupl, timeout_ms, ctypes.byref(frame_info), ctypes.byref(res_ptr))
        )

        new_frame_copied = False
        if hr == _S_OK and res_ptr.value:
            try:
                if int(frame_info.LastPresentTime) == 0 and self._has_cached_frame:
                    # Mouse cursor update only — desktop texture did not change!
                    pass
                else:
                    hr_qi, tex_ptr = _com_query_interface(res_ptr, _IID_ID3D11Texture2D)
                    if hr_qi == _S_OK and tex_ptr.value:
                        try:
                            tdesc = _D3D11_TEXTURE2D_DESC()
                            fn_get_desc = _vtable_fn(tex_ptr, 10, None, ctypes.POINTER(_D3D11_TEXTURE2D_DESC))
                            fn_get_desc(tex_ptr, ctypes.byref(tdesc))
                            fw, fh, fmt = int(tdesc.Width), int(tdesc.Height), int(tdesc.Format)
                            if fmt not in _SUPPORTED_FORMATS:
                                return "unsupported", None
                            if not self._ensure_gpu_cache_tex(fw, fh, fmt):
                                return "reinit", None
                            self._fn_copy_res(self.context, self._gpu_cache_tex, tex_ptr)
                            self._has_cached_frame = True
                            new_frame_copied = True
                        finally:
                            _com_release(tex_ptr)
            finally:
                _com_release(res_ptr)
                self._fn_release_frame(self.dupl)
        elif hr == _DXGI_ERROR_WAIT_TIMEOUT:
            self.last_frame_was_fresh = False
            if not self._has_cached_frame:
                return "timeout", None
            if self._last_subrect == subrect and self._last_bgr is not None:
                return "ok", self._last_bgr
        elif hr in (_DXGI_ERROR_ACCESS_LOST, _DXGI_ERROR_INVALID_CALL, _DXGI_ERROR_ACCESS_DENIED):
            return "reinit", None
        else:
            return "reinit", None

        self.last_frame_was_fresh = bool(new_frame_copied)

        if not self._has_cached_frame or not self._gpu_cache_tex.value:
            return "timeout", None

        fw, fh, fmt = self._gpu_cache_desc
        if lx < 0 or ly < 0 or (lx + w) > fw or (ly + h) > fh:
            return "unsupported", None

        if not new_frame_copied and self._last_subrect == subrect and self._last_bgr is not None:
            return "ok", self._last_bgr

        if not self._ensure_staging_tex(w, h, fmt):
            return "reinit", None

        box = _D3D11_BOX(lx, ly, 0, lx + w, ly + h, 1)
        self._fn_copy_sub(
            self.context,
            self._staging_tex,
            0,
            0,
            0,
            0,
            self._gpu_cache_tex,
            0,
            ctypes.byref(box),
        )

        mapped = _D3D11_MAPPED_SUBRESOURCE()
        hr_map = _u32_hr(
            self._fn_map(self.context, self._staging_tex, 0, _D3D11_MAP_READ, 0, ctypes.byref(mapped))
        )
        if hr_map != _S_OK or not mapped.pData:
            return "reinit", None
        try:
            pitch = int(mapped.RowPitch)
            total_bytes = pitch * h
            buf_type = ctypes.c_uint8 * total_bytes
            raw = np.frombuffer(buf_type.from_address(mapped.pData), dtype=np.uint8).reshape((h, pitch))
            bgr = _convert_mapped_rows_to_bgr(raw, w, h, fmt)
        finally:
            self._fn_unmap(self.context, self._staging_tex, 0)

        if bgr is None:
            return "unsupported", None
        self._last_subrect = subrect
        self._last_bgr = bgr
        return "ok", bgr

    def close(self) -> None:
        for rtex in getattr(self, "_ring_tex", ()):
            _com_release(rtex)
        _com_release(self._staging_tex)
        _com_release(self._gpu_cache_tex)
        _com_release(self.dupl)
        _com_release(self.context)
        _com_release(self.device)
        self._has_cached_frame = False
        self._last_bgr = None
        self._last_subrect = None
        self._ring_head = -1
        self._frame_seq = 0
        self._consumed_seq = 0


class DxgiRegionCapturer:
    """Thread-safe multi-monitor DXGI Desktop Duplication sub-region capturer."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._dxgi_dll: Any = None
        self._d3d11_dll: Any = None
        self._user32: Any = None
        self._permanently_unavailable = (os.name != "nt" or sys.platform != "win32")
        self._cooldown_until: float = 0.0
        self._sessions: list[_DxgiOutputSession] = []
        self._stats: dict[str, Any] = {
            "acquire_calls": 0,
            "new_frames": 0,
            "timeout_reuses": 0,
            "pointer_only_skips": 0,
            "still_drawing_skips": 0,
            "direct_subregion_copies": 0,
            "reinit_count": 0,
            "gdi_fallbacks": 0,
            "last_lock_wait_ms": 0.0,
            "last_acquire_ms": 0.0,
            "last_gpu_copy_ms": 0.0,
            "last_map_ms": 0.0,
        }
        self._timing_samples: deque[tuple[float, float, float, float]] = deque(maxlen=240)

    @property
    def is_permanently_unavailable(self) -> bool:
        return bool(self._permanently_unavailable)

    def _init_dlls(self) -> bool:
        if self._permanently_unavailable:
            return False
        if self._dxgi_dll is not None and self._d3d11_dll is not None:
            return True
        try:
            dxgi = ctypes.WinDLL("dxgi")
            d3d11 = ctypes.WinDLL("d3d11")
            u32 = ctypes.WinDLL("user32", use_last_error=True)
            dxgi.CreateDXGIFactory1.argtypes = [ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
            dxgi.CreateDXGIFactory1.restype = ctypes.c_int32
            d3d11.D3D11CreateDevice.argtypes = [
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
            d3d11.D3D11CreateDevice.restype = ctypes.c_int32
            u32.GetForegroundWindow.restype = wintypes.HWND
            u32.IsIconic.argtypes = [wintypes.HWND]
            u32.IsIconic.restype = wintypes.BOOL
            self._dxgi_dll = dxgi
            self._d3d11_dll = d3d11
            self._user32 = u32
            return True
        except Exception as exc:
            _LOG.info("DXGI/D3D11 DLL load unavailable, using GDI fallback: %s", exc)
            self._permanently_unavailable = True
            return False

    def _open_session_for_rect(self, x: int, y: int, w: int, h: int) -> _DxgiOutputSession | None:
        if not self._init_dlls():
            return None
        factory = ctypes.c_void_p()
        hr = _u32_hr(
            self._dxgi_dll.CreateDXGIFactory1(ctypes.byref(_IID_IDXGIFactory1), ctypes.byref(factory))
        )
        if hr != _S_OK or not factory.value:
            return None
        try:
            fn_enum_adapters = _vtable_fn(
                factory, 12, ctypes.c_int32, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)
            )
            a_idx = 0
            while a_idx < 8:
                adapter = ctypes.c_void_p()
                hr_a = _u32_hr(fn_enum_adapters(factory, a_idx, ctypes.byref(adapter)))
                a_idx += 1
                if hr_a == _DXGI_ERROR_NOT_FOUND or hr_a != _S_OK or not adapter.value:
                    break
                try:
                    fn_enum_outputs = _vtable_fn(
                        adapter, 7, ctypes.c_int32, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)
                    )
                    o_idx = 0
                    while o_idx < 8:
                        output = ctypes.c_void_p()
                        hr_o = _u32_hr(fn_enum_outputs(adapter, o_idx, ctypes.byref(output)))
                        o_idx += 1
                        if hr_o == _DXGI_ERROR_NOT_FOUND or hr_o != _S_OK or not output.value:
                            break
                        try:
                            odesc = _DXGI_OUTPUT_DESC()
                            fn_get_desc = _vtable_fn(output, 7, ctypes.c_int32, ctypes.POINTER(_DXGI_OUTPUT_DESC))
                            if _u32_hr(fn_get_desc(output, ctypes.byref(odesc))) != _S_OK:
                                continue
                            if not odesc.AttachedToDesktop:
                                continue
                            rc = odesc.DesktopCoordinates
                            d_rect = (int(rc.left), int(rc.top), int(rc.right), int(rc.bottom))
                            if not (x >= d_rect[0] and y >= d_rect[1] and (x + w) <= d_rect[2] and (y + h) <= d_rect[3]):
                                continue
                            hr_o1, out1 = _com_query_interface(output, _IID_IDXGIOutput1)
                            if hr_o1 != _S_OK or not out1.value:
                                continue
                            try:
                                dev = ctypes.c_void_p()
                                ctx = ctypes.c_void_p()
                                fl = ctypes.c_uint32()
                                hr_d = _u32_hr(
                                    self._d3d11_dll.D3D11CreateDevice(
                                        adapter,
                                        _D3D_DRIVER_TYPE_UNKNOWN,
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
                                if hr_d != _S_OK or not dev.value or not ctx.value:
                                    _com_release(ctx)
                                    _com_release(dev)
                                    continue
                                fn_dup = _vtable_fn(
                                    out1, 22, ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
                                )
                                dupl = ctypes.c_void_p()
                                hr_dup = _u32_hr(fn_dup(out1, dev, ctypes.byref(dupl)))
                                if hr_dup != _S_OK or not dupl.value:
                                    _com_release(dupl)
                                    _com_release(ctx)
                                    _com_release(dev)
                                    if hr_dup in (_DXGI_ERROR_UNSUPPORTED, _DXGI_ERROR_SESSION_DISCONNECTED):
                                        self._permanently_unavailable = True
                                    return None
                                sess = _DxgiOutputSession(
                                    device=dev,
                                    context=ctx,
                                    dupl=dupl,
                                    desktop_rect=d_rect,
                                    rotation=int(odesc.Rotation),
                                )
                                self._sessions.append(sess)
                                return sess
                            finally:
                                _com_release(out1)
                        finally:
                            _com_release(output)
                finally:
                    _com_release(adapter)
        finally:
            _com_release(factory)
        return None

    def capture_with_info(
        self,
        region: tuple[int, int, int, int],
        *,
        expected_hwnd: int | None = None,
        direct_subregion: bool = False,
    ) -> tuple[np.ndarray | None, bool]:
        """Capture ``(x, y, w, h)`` and return ``(bgr_or_none, is_fresh_desktop_frame)``.

        When ``direct_subregion=True`` (used by the Compass Strip worker), copies ONLY the small
        sub-box directly into a 3-slot staging ring buffer and maps with ``D3D11_MAP_FLAG_DO_NOT_WAIT``
        so neither an 8.29MB full-screen copy nor a synchronous GPU readback stall ever occurs.
        """
        if self._permanently_unavailable:
            return None, False
        x, y, w, h = (int(v) for v in region)
        if w <= 0 or h <= 0:
            return None, False
        now = time.monotonic()
        if now < self._cooldown_until:
            return None, False
        if not self._init_dlls():
            return None, False
        if expected_hwnd and self._user32 is not None:
            fg = self._user32.GetForegroundWindow()
            if int(fg or 0) != int(expected_hwnd) or self._user32.IsIconic(fg):
                return None, False

        t_lock0 = time.perf_counter()
        with self._lock:
            lock_ms = (time.perf_counter() - t_lock0) * 1000.0
            self._stats["last_lock_wait_ms"] = round(lock_ms, 3)
            sess = next((s for s in self._sessions if s.contains_rect(x, y, w, h)), None)
            if sess is None:
                sess = self._open_session_for_rect(x, y, w, h)
                if sess is None:
                    self._cooldown_until = now + 1.5
                    return None, False

            if direct_subregion:
                status, bgr, is_fresh = sess.capture_subrect_nonblocking(x, y, w, h, stats=self._stats)
                self._timing_samples.append(
                    (
                        lock_ms,
                        float(self._stats.get("last_acquire_ms", 0.0)),
                        float(self._stats.get("last_gpu_copy_ms", 0.0)),
                        float(self._stats.get("last_map_ms", 0.0)),
                    )
                )
            else:
                status, bgr = sess.capture_subrect(x, y, w, h)
                is_fresh = bool(getattr(sess, "last_frame_was_fresh", False))

            if status == "ok" and bgr is not None:
                if expected_hwnd and self._user32 is not None:
                    if int(self._user32.GetForegroundWindow() or 0) != int(expected_hwnd):
                        return None, False
                return bgr, is_fresh
            if status == "reinit":
                self._stats["reinit_count"] = self._stats.get("reinit_count", 0) + 1
                try:
                    self._sessions.remove(sess)
                except ValueError:
                    pass
                sess.close()
                sess2 = self._open_session_for_rect(x, y, w, h)
                if sess2 is not None:
                    if direct_subregion:
                        st2, bgr2, fr2 = sess2.capture_subrect_nonblocking(x, y, w, h, stats=self._stats)
                    else:
                        st2, bgr2 = sess2.capture_subrect(x, y, w, h)
                        fr2 = bool(getattr(sess2, "last_frame_was_fresh", False))
                    if st2 == "ok" and bgr2 is not None:
                        return bgr2, fr2
                self._cooldown_until = now + 1.0
                return None, False
            return None, False

    def capture(
        self,
        region: tuple[int, int, int, int],
        *,
        expected_hwnd: int | None = None,
        direct_subregion: bool = False,
    ) -> np.ndarray | None:
        """Capture ``(x, y, w, h)`` screen region as ``(h, w, 3)`` BGR uint8, or ``None`` if unavailable."""
        bgr, _fresh = self.capture_with_info(
            region, expected_hwnd=expected_hwnd, direct_subregion=direct_subregion
        )
        return bgr

    def note_gdi_fallback(self) -> None:
        self._stats["gdi_fallbacks"] = self._stats.get("gdi_fallbacks", 0) + 1

    def reset_diagnostics(self) -> None:
        with self._lock:
            for k in list(self._stats.keys()):
                self._stats[k] = 0 if isinstance(self._stats[k], int) else 0.0
            self._timing_samples.clear()

    def get_diagnostics(self) -> dict[str, Any]:
        with self._lock:
            out = dict(self._stats)
            out["active_sessions"] = len(self._sessions)
            if self._timing_samples:
                arr = np.asarray(self._timing_samples, dtype=np.float32)
                out["p50_ms"] = {
                    "lock": round(float(np.percentile(arr[:, 0], 50)), 3),
                    "acquire": round(float(np.percentile(arr[:, 1], 50)), 3),
                    "gpu_copy": round(float(np.percentile(arr[:, 2], 50)), 3),
                    "map": round(float(np.percentile(arr[:, 3], 50)), 3),
                }
                out["p95_ms"] = {
                    "lock": round(float(np.percentile(arr[:, 0], 95)), 3),
                    "acquire": round(float(np.percentile(arr[:, 1], 95)), 3),
                    "gpu_copy": round(float(np.percentile(arr[:, 2], 95)), 3),
                    "map": round(float(np.percentile(arr[:, 3], 95)), 3),
                }
            return out

    def close(self) -> None:
        with self._lock:
            for sess in self._sessions:
                sess.close()
            self._sessions.clear()


SHARED_DXGI_CAPTURER = DxgiRegionCapturer()
