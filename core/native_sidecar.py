"""Game-Agnostic Native Capture & Overlay Sidecar Bridge (`pa_overlay_ipc.v1` + `PASM`).

Implements Phase B (out-of-process Zero-GIL Native Capture & Overlay Sidecar Daemon) on the
direct architectural path to Phase C (Multi-Game Full Native Rust/Tauri Engine):

* **100% Game-Agnostic**: Contains zero HUNGER-specific rules, ratios, or strings. Any game pack
  (`HUNGER`, `Escape from Tarkov`, future extraction/looter titles) drives capture ROIs and
  click-through ARGB overlay layers through identical `CaptureRoi` / `OverlayLayer` primitives.
* **Zero-Copy Win32 Named Shared Memory (`PASM` 64-byte `<4s7I4Q` header)**:
  Python writes premultiplied BGRA32 overlay surfaces and reads BGR24 captured screen strips
  directly through `mmap.mmap(-1, size, tagname="Local\\PA_Shm_...")` (`~0.02 ms`, zero pipe copy).
* **Geometric DisplayAffinity (`auto_disjoint`)**:
  Sidecar automatically sets `WDA_NONE (0x00)` on overlay HWNDs that are geometrically disjoint
  from all active capture ROIs (eliminating Windows 11 DWM protected-recomposition stalls), while
  automatically promoting overlapping overlay HWNDs to `WDA_EXCLUDEFROMCAPTURE (0x11)` (preventing
  self-capture feedback loops).
* **Zero Orphan Windows**: Passes `--parent-pid <os.getpid()>` so the native sidecar destroys all
  overlay HWNDs and terminates within `<100ms` even if the host process crashes.
"""

from __future__ import annotations

import atexit
from dataclasses import dataclass
import json
import mmap
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time
from typing import Any

import numpy as np

from core.app_log import get_logger

_LOG = get_logger("native_sidecar")

PROTOCOL_VERSION = "pa_overlay_ipc.v1"
PASM_MAGIC = b"PASM"
PASM_VERSION = 1
PASM_HEADER_STRUCT = struct.Struct("<4s7I4Q")  # Exactly 64 bytes, 0 padding in C / Rust #[repr(C)]
PASM_HEADER_SIZE = PASM_HEADER_STRUCT.size
assert PASM_HEADER_SIZE == 64

PIXEL_FMT_BGRA32_PREMUL = 1
PIXEL_FMT_BGR24 = 2
PIXEL_FMT_BGRX32 = 3

PASM_FLAG_READY = 1 << 0
PASM_FLAG_FRESH = 1 << 1

WDA_NONE = 0x00
WDA_EXCLUDEFROMCAPTURE = 0x11
SIDECAR_EXE_NAME = "pa_overlay_sidecar.exe"


@dataclass(frozen=True)
class ScreenRectSpec:
    x: int
    y: int
    w: int
    h: int

    def intersects(self, other: ScreenRectSpec) -> bool:
        if self.w <= 0 or self.h <= 0 or other.w <= 0 or other.h <= 0:
            return False
        return (
            self.x < other.x + other.w
            and self.x + self.w > other.x
            and self.y < other.y + other.h
            and self.y + self.h > other.y
        )


def resolve_geometric_affinity_py(
    policy: str,
    layer_rect: ScreenRectSpec,
    active_rois: list[tuple[str, ScreenRectSpec]],
) -> int:
    """Mirror of `pa_protocol::resolve_geometric_affinity` for deterministic Python unit verification."""
    pol = (policy or "auto_disjoint").strip().lower()
    if pol == "none":
        return WDA_NONE
    if pol == "exclude":
        return WDA_EXCLUDEFROMCAPTURE
    for _roi_id, r_rect in active_rois:
        if layer_rect.intersects(r_rect):
            return WDA_EXCLUDEFROMCAPTURE
    return WDA_NONE


class PasmSharedMemorySlot:
    """Win32 Named Shared Memory slot (`CreateFileMappingW` via `mmap` tagname) with 64-byte `PASM` header."""

    def __init__(self, shm_name: str, payload_capacity: int) -> None:
        self.shm_name = shm_name
        self.payload_capacity = max(4096, int(payload_capacity))
        self.total_size = PASM_HEADER_SIZE + self.payload_capacity
        self._mmap: mmap.mmap | None = mmap.mmap(-1, self.total_size, tagname=self.shm_name)
        self._seq: int = 0

    def ensure_capacity(self, needed_payload: int) -> None:
        if self._mmap is not None and needed_payload <= self.payload_capacity:
            return
        self.close()
        self.payload_capacity = max(4096, int(needed_payload * 5 // 4))
        self.total_size = PASM_HEADER_SIZE + self.payload_capacity
        self._mmap = mmap.mmap(-1, self.total_size, tagname=self.shm_name)

    def write_bgra32_premul(self, bgra_bytes: bytes, w: int, h: int, *, content_hash: int = 0) -> int:
        payload_len = int(w) * int(h) * 4
        if len(bgra_bytes) < payload_len:
            raise ValueError(f"BGRA buffer too short ({len(bgra_bytes)} < {payload_len})")
        self.ensure_capacity(payload_len)
        mm = self._mmap
        if mm is None:
            raise RuntimeError("Shared memory slot is closed")
        self._seq += 1
        seq = self._seq
        now_us = int(time.monotonic() * 1_000_000)
        h64 = int(content_hash) & 0xFFFFFFFFFFFFFFFF
        mm[PASM_HEADER_SIZE : PASM_HEADER_SIZE + payload_len] = bgra_bytes[:payload_len]
        hdr = PASM_HEADER_STRUCT.pack(
            PASM_MAGIC,
            PASM_VERSION,
            PIXEL_FMT_BGRA32_PREMUL,
            int(w),
            int(h),
            int(w) * 4,
            payload_len,
            PASM_FLAG_READY | PASM_FLAG_FRESH,
            seq,
            h64,
            now_us,
            0,
        )
        mm[0:PASM_HEADER_SIZE] = hdr
        return seq

    def read_bgr24_frame(self) -> tuple[np.ndarray, dict[str, int]] | None:
        mm = self._mmap
        if mm is None:
            return None
        magic, ver, fmt, w, h, stride, payload_len, flags, seq, h64, ts_us, _res = (
            PASM_HEADER_STRUCT.unpack_from(mm, 0)
        )
        if magic != PASM_MAGIC or ver != PASM_VERSION or fmt != PIXEL_FMT_BGR24:
            return None
        if w <= 0 or h <= 0 or payload_len <= 0 or PASM_HEADER_SIZE + payload_len > self.total_size:
            return None
        view = np.frombuffer(mm, dtype=np.uint8, offset=PASM_HEADER_SIZE, count=payload_len)
        if stride == w * 3:
            arr = view.reshape((h, w, 3)).copy()
        else:
            arr = view.reshape((h, stride))[:, : w * 3].reshape((h, w, 3)).copy()
        meta = {
            "seq": int(seq),
            "hash64": int(h64),
            "flags": int(flags),
            "timestamp_us": int(ts_us),
        }
        return arr, meta

    def close(self) -> None:
        mm = self._mmap
        self._mmap = None
        if mm is not None:
            try:
                mm.close()
            except BufferError:
                pass
            except Exception:
                pass


def locate_or_build_sidecar_exe(*, auto_build: bool = True) -> Path | None:
    """Locate `pa_overlay_sidecar.exe` (Rust release -> frozen bundle -> `build/bin` -> auto-compile)."""
    if sys.platform != "win32":
        return None
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
        candidates.extend([exe_dir / SIDECAR_EXE_NAME, meipass / SIDECAR_EXE_NAME])

    root = Path(__file__).resolve().parent.parent
    candidates.extend(
        [
            root / "native_engine" / "target" / "release" / SIDECAR_EXE_NAME,
            root / "build" / "bin" / SIDECAR_EXE_NAME,
        ]
    )
    for c in candidates:
        if c.is_file():
            return c

    if auto_build and not getattr(sys, "frozen", False):
        try:
            from build_tools.build_native_sidecar import build_sidecar_binary

            return build_sidecar_binary(prefer_rust=True, force_rebuild=False)
        except Exception as exc:
            _LOG.warning("Auto-build of %s skipped/failed: %s", SIDECAR_EXE_NAME, exc)
    return None


class NativeOverlaySidecarClient:
    """Thread-safe IPC & Shared-Memory controller for `pa_overlay_sidecar.exe`."""

    def __init__(self, exe_path: str | Path | None = None, *, auto_build: bool = True) -> None:
        self._explicit_exe = Path(exe_path) if exe_path else None
        self._auto_build = auto_build
        self._io_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._req_id: int = 0
        self._engine_kind: str = "stopped"
        self._sidecar_pid: int = 0
        self._shm_slots: dict[str, PasmSharedMemorySlot] = {}
        self._layer_uploaded_hashes: dict[str, tuple[int, int, int, int]] = {}
        self._closed: bool = False

    @property
    def is_running(self) -> bool:
        p = self._proc
        return p is not None and p.poll() is None

    @property
    def engine_kind(self) -> str:
        return self._engine_kind

    @property
    def sidecar_pid(self) -> int:
        return self._sidecar_pid

    def ensure_started(self) -> bool:
        with self._io_lock:
            return self._ensure_started_locked()

    def _ensure_started_locked(self) -> bool:
        if self._closed or sys.platform != "win32":
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True

        exe = self._explicit_exe or locate_or_build_sidecar_exe(auto_build=self._auto_build)
        if exe is None or not exe.is_file():
            return False

        try:
            proc = subprocess.Popen(
                [str(exe), "--parent-pid", str(os.getpid())],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        except OSError as exc:
            _LOG.warning("Failed to launch native sidecar %s: %s", exe, exc)
            return False

        self._proc = proc
        self._layer_uploaded_hashes.clear()
        pong = self._rpc_locked({"cmd": "ping"})
        if not pong or not pong.get("ok"):
            self._terminate_locked()
            return False
        self._engine_kind = str(pong.get("engine_kind") or "native_sidecar")
        self._sidecar_pid = int(pong.get("pid") or proc.pid or 0)
        _LOG.info(
            "Native sidecar ready: engine=%s pid=%d protocol=%s",
            self._engine_kind,
            self._sidecar_pid,
            pong.get("protocol"),
        )
        return True

    def _rpc_locked(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None or proc.stdout is None:
            return None
        self._req_id += 1
        req_id = self._req_id
        msg = {"id": req_id, **payload}
        try:
            proc.stdin.write(json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            if not line:
                return None
            return json.loads(line)
        except (OSError, ValueError, BrokenPipeError) as exc:
            _LOG.warning("Sidecar RPC error (%s): %s", payload.get("cmd"), exc)
            self._terminate_locked()
            return None

    def _get_shm_slot_locked(self, key: str, capacity: int) -> PasmSharedMemorySlot:
        slot = self._shm_slots.get(key)
        if slot is None:
            safe_key = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in key)
            shm_name = f"Local\\PA_Shm_{os.getpid()}_{safe_key}"
            slot = PasmSharedMemorySlot(shm_name, capacity)
            self._shm_slots[key] = slot
        else:
            slot.ensure_capacity(capacity)
        return slot

    def ping(self) -> dict[str, Any] | None:
        with self._io_lock:
            if not self._ensure_started_locked():
                return None
            return self._rpc_locked({"cmd": "ping"})

    def set_capture_rois(self, rois: list[dict[str, Any]]) -> bool:
        with self._io_lock:
            if not self._ensure_started_locked():
                return False
            resp = self._rpc_locked({"cmd": "set_capture_rois", "rois": rois})
            return bool(resp and resp.get("ok"))

    def capture_roi_bgr(
        self,
        roi_id: str,
        rect: tuple[int, int, int, int],
        *,
        expected_hwnd: int = 0,
    ) -> tuple[np.ndarray | None, bool, dict[str, Any]]:
        """Capture screen `rect=(x, y, w, h)` outside Python's GIL via native persistent DIB + Shared Memory."""
        x, y, w, h = (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
        if w <= 0 or h <= 0:
            return None, False, {"ok": False, "error": "invalid_rect"}
        needed = w * h * 3
        with self._io_lock:
            if not self._ensure_started_locked():
                return None, False, {"ok": False, "error": "sidecar_unavailable"}
            slot = self._get_shm_slot_locked(f"cap_{roi_id}", needed)
            resp = self._rpc_locked(
                {
                    "cmd": "capture_roi",
                    "roi_id": roi_id,
                    "x": x,
                    "y": y,
                    "w": w,
                    "h": h,
                    "expected_hwnd": int(expected_hwnd or 0),
                    "shm_name": slot.shm_name,
                }
            )
            if not resp or not resp.get("ok"):
                return None, False, resp or {"ok": False, "error": "rpc_failed"}
            read_out = slot.read_bgr24_frame()
            if read_out is None:
                return None, False, {"ok": False, "error": "shm_read_failed"}
            arr, _meta = read_out
            is_fresh = not bool(resp.get("same", False))
            return arr, is_fresh, resp

    def upsert_layer_bgra(
        self,
        layer_id: str,
        pre_bgra_bytes: bytes,
        *,
        x: int,
        y: int,
        w: int,
        h: int,
        opacity: int = 255,
        visible: bool = True,
        affinity_policy: str = "auto_disjoint",
        content_hash: int = 0,
    ) -> dict[str, Any] | None:
        """Present or move a 32-bit premultiplied BGRA overlay layer on the native Win32 UI thread."""
        if w <= 0 or h <= 0:
            return None
        eff_hash = int(content_hash) if content_hash else hash(pre_bgra_bytes)
        op = max(0, min(255, int(opacity)))
        with self._io_lock:
            if not self._ensure_started_locked():
                return None
            slot = self._get_shm_slot_locked(f"layer_{layer_id}", w * h * 4)
            prev = self._layer_uploaded_hashes.get(layer_id)
            if prev is not None and prev[:3] == (eff_hash, w, h):
                seq = prev[3]
            else:
                seq = slot.write_bgra32_premul(pre_bgra_bytes, w, h, content_hash=eff_hash)
                self._layer_uploaded_hashes[layer_id] = (eff_hash, w, h, seq)

            return self._rpc_locked(
                {
                    "cmd": "upsert_layer",
                    "layer_id": layer_id,
                    "x": int(x),
                    "y": int(y),
                    "w": int(w),
                    "h": int(h),
                    "opacity": op,
                    "visible": bool(visible),
                    "affinity_policy": affinity_policy,
                    "shm_name": slot.shm_name,
                    "seq": int(seq),
                }
            )

    def move_layer(self, layer_id: str, *, x: int, y: int, w: int = 0, h: int = 0) -> bool:
        with self._io_lock:
            if self._proc is None or self._proc.poll() is not None:
                return False
            resp = self._rpc_locked(
                {
                    "cmd": "move_layer",
                    "layer_id": layer_id,
                    "x": int(x),
                    "y": int(y),
                    "w": int(w),
                    "h": int(h),
                }
            )
            return bool(resp and resp.get("ok"))

    def set_layer_visible(self, layer_id: str, visible: bool) -> bool:
        with self._io_lock:
            if self._proc is None or self._proc.poll() is not None:
                return False
            resp = self._rpc_locked(
                {"cmd": "set_layer_visible", "layer_id": layer_id, "visible": bool(visible)}
            )
            return bool(resp and resp.get("ok"))

    def hide_all(self) -> bool:
        with self._io_lock:
            if self._proc is None or self._proc.poll() is not None:
                return True
            resp = self._rpc_locked({"cmd": "hide_all"})
            return bool(resp and resp.get("ok"))

    def destroy_layer(self, layer_id: str) -> bool:
        with self._io_lock:
            self._layer_uploaded_hashes.pop(layer_id, None)
            slot = self._shm_slots.pop(f"layer_{layer_id}", None)
            if slot is not None:
                slot.close()
            if self._proc is None or self._proc.poll() is not None:
                return True
            resp = self._rpc_locked({"cmd": "destroy_layer", "layer_id": layer_id})
            return bool(resp and resp.get("ok"))

    def get_stats(self) -> dict[str, Any]:
        with self._io_lock:
            if self._proc is None or self._proc.poll() is not None:
                return {
                    "running": False,
                    "engine_kind": self._engine_kind,
                    "protocol": PROTOCOL_VERSION,
                    "pid": 0,
                    "layers": [],
                }
            resp = self._rpc_locked({"cmd": "get_stats"})
            if not resp:
                return {"running": False, "engine_kind": self._engine_kind, "pid": 0, "layers": []}
            return {"running": True, **resp}

    def _terminate_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._sidecar_pid = 0
        if proc is not None:
            try:
                if proc.poll() is None and proc.stdin is not None:
                    proc.stdin.write('{"cmd":"shutdown"}\n')
                    proc.stdin.flush()
                    proc.wait(timeout=0.35)
            except Exception:
                pass
            try:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=0.25)
            except Exception:
                pass
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass

    def close(self) -> None:
        with self._io_lock:
            self._closed = True
            self._terminate_locked()
            for slot in self._shm_slots.values():
                slot.close()
            self._shm_slots.clear()
            self._layer_uploaded_hashes.clear()


SHARED_NATIVE_SIDECAR = NativeOverlaySidecarClient(auto_build=True)
atexit.register(SHARED_NATIVE_SIDECAR.close)
