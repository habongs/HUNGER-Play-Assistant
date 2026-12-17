"""Game-agnostic local sample collector supporting BOTH:
  - Mode A (One-Key Manual Capture: F10 / F11 / \\):
      Uses public Windows RegisterHotKey + 1-shot desktop BitBlt ONLY when the
      user explicitly presses the hotkey AND the foreground window matches the
      active GameSpec. Records exact client bounds, DPI scale, relative cursor
      coordinates, and optional read-only vision_v2 diagnostics.
  - Mode B (Zero-Capture Folder Watch / Import: Steam F12 / Win+PrtScr):
      Uses ZERO screen-capture APIs and ZERO hotkeys. Watches or imports a
      standard screenshot folder, deduplicates by SHA-256, and stores clean
      sample bundles under ``samples/<game_id>/`` (excluded via .gitignore).

Strictly non-combat & EAC-safe: never reads/writes game memory, never injects
DLLs, never hooks DirectX or keyboard streams, and never sends inputs.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import threading
import time
from typing import Any, Callable
import zlib

from core.game_spec import GameSpec, get_active_game_spec
from core.window_match import matches_game_window

VALID_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".bmp"})
VALID_SAMPLE_TAGS = ("auto", "stash", "bag", "container", "tooltip", "journal", "tracker", "mastery", "qhd")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")

# Virtual-key codes for Mode A opt-in one-shot hotkeys (F2/F3/F4 avoid HUNGER's native F9/F10 keys)
HOTKEY_VK_MAP: dict[str, int] = {
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "BACKSLASH": 0xDC,
    "\\": 0xDC,
}


@dataclass(frozen=True)
class SampleMetadata:
    sample_id: str
    game_id: str
    source: str                      # 'hotkey_f10' | 'folder_watch' | 'folder_import'
    captured_at: str
    resolution: str                  # e.g. '1920x1080'
    width: int
    height: int
    dpi: int = 96
    dpi_scale: float = 1.0
    client_rect: list[int] | None = None
    cursor_screen: list[int] | None = None
    cursor_client: list[int] | None = None
    window_title: str = ""
    window_class: str = ""
    tag: str = "auto"
    sha256: str = ""
    original_filename: str = ""
    diag_summary: dict[str, Any] = field(default_factory=dict)


def default_samples_dir(spec: GameSpec | None = None, *, base_dir: str | Path | None = None) -> Path:
    active = spec or get_active_game_spec()
    root = Path(base_dir) if base_dir is not None else (Path(__file__).resolve().parent.parent / "samples")
    target = root / active.game_id
    target.mkdir(parents=True, exist_ok=True)
    return target


def encode_bgra_to_png(bgra: bytes, width: int, height: int) -> bytes:
    """Lossless PNG encoder from top-down 32-bit BGRA bytes (uses OpenCV when available, pure-Python fallback)."""
    if width <= 0 or height <= 0:
        raise ValueError("Invalid image dimensions")
    expected = width * height * 4
    if len(bgra) != expected:
        raise ValueError(f"Expected {expected} BGRA bytes, got {len(bgra)}")

    try:
        import numpy as np
        from core import vision_ops as cv2

        if cv2.HAS_NATIVE_VISION:
            arr = np.frombuffer(bgra, dtype=np.uint8).reshape((height, width, 4))
            ok, enc = cv2.imencode(".png", arr[:, :, :3])
            if ok:
                return enc.tobytes()
    except Exception:
        pass

    stride = width * 4
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # Filter type 0 (None)
        row_start = y * stride
        row = bgra[row_start:row_start + stride]
        # Convert BGRA -> RGB (opaque PNG)
        rgb = bytearray(width * 3)
        rgb[0::3] = row[2::4]  # R
        rgb[1::3] = row[1::4]  # G
        rgb[2::3] = row[0::4]  # B
        raw_rows.extend(rgb)

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _read_jpeg_dimensions(raw: bytes) -> tuple[int, int]:
    """Pure-Python JPEG SOF marker parser (supports baseline/progressive Steam F12 JPEGs)."""
    n = len(raw)
    if n < 4 or raw[:2] != b"\xff\xd8":
        return 0, 0
    i = 2
    sof_markers = {
        0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
        0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
    }
    while i < n:
        while i < n and raw[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = raw[i]
        i += 1
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0xDA:  # Start of Scan
            break
        if i + 2 > n:
            break
        seg_len = struct.unpack(">H", raw[i:i + 2])[0]
        if seg_len < 2 or i + seg_len > n:
            break
        if marker in sof_markers and seg_len >= 7:
            h, w = struct.unpack(">HH", raw[i + 3:i + 7])
            return int(w), int(h)
        i += seg_len
    return 0, 0


def read_image_dimensions(raw: bytes, ext: str = ".png") -> tuple[int, int]:
    """Read (width, height) from PNG/BMP/JPEG bytes without requiring external libraries."""
    if raw[:8] == b"\x89PNG\r\n\x1a\n" and len(raw) >= 24:
        w, h = struct.unpack(">II", raw[16:24])
        return int(w), int(h)
    if raw[:2] == b"BM" and len(raw) >= 26:
        w, h = struct.unpack("<ii", raw[18:26])
        return abs(int(w)), abs(int(h))
    if raw[:2] == b"\xff\xd8":
        w, h = _read_jpeg_dimensions(raw)
        if w > 0 and h > 0:
            return w, h
    # Fallback to custom native vision engine or Pillow
    try:
        import numpy as np
        from core import vision_ops as cv2

        if cv2.HAS_NATIVE_VISION:
            arr = np.frombuffer(raw, dtype=np.uint8)
            im = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if im is not None:
                return int(im.shape[1]), int(im.shape[0])
    except Exception:
        pass
    try:
        import io
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as im:
            return int(im.width), int(im.height)
    except Exception:
        return 0, 0


def run_readonly_vision_diag(
    png_bytes: bytes,
    *,
    cursor_client: tuple[int, int] | None = None,
    spec: GameSpec | None = None,
) -> dict[str, Any]:
    """Read-only vision_v2 summary powered by PlayAssistant's zero-OpenCV SIMD vision engine."""
    try:
        import numpy as np
        from core import vision_ops as cv2
        from vision_v2.geometry import estimate_grid_geometry
        from vision_v2.landmarks import analyze_layout
        from vision_v2.tooltip import detect_tooltip

        if not cv2.HAS_NATIVE_VISION:
            return {"opencv_available": False}
    except Exception:
        return {"opencv_available": False}

    active = spec or get_active_game_spec()
    arr = np.frombuffer(png_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        return {"opencv_available": True, "decode_ok": False}

    t0 = time.perf_counter()
    geom = estimate_grid_geometry(bgr, spec=active)
    stype, lm, grids, _tip_l, _ = analyze_layout(bgr, detect_tip=True, read_qty=False)
    tip = detect_tooltip(bgr, geom=geom, point=cursor_client) if cursor_client else None
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "opencv_available": True,
        "decode_ok": True,
        "elapsed_ms": elapsed_ms,
        "screen_type": stype,
        "pitch": geom.pitch,
        "slot_size": geom.slot_size,
        "scale": round(geom.scale, 3),
        "landmark_found": lm is not None,
        "grid_regions": [g.region for g in grids],
        "total_cells": sum(len(g.cells) for g in grids),
        "tooltip_detected": tip is not None,
    }


def _existing_sha256_set(samples_dir: Path) -> set[str]:
    seen: set[str] = set()
    if not samples_dir.is_dir():
        return seen
    for meta_file in samples_dir.glob("*/meta.json"):
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            sha = data.get("sha256")
            if sha:
                seen.add(str(sha))
        except Exception:
            continue
    return seen


def save_sample_bundle(
    image_bytes: bytes,
    *,
    samples_dir: Path,
    source: str,
    spec: GameSpec | None = None,
    width: int = 0,
    height: int = 0,
    dpi: int = 96,
    client_rect: tuple[int, int, int, int] | None = None,
    cursor_screen: tuple[int, int] | None = None,
    cursor_client: tuple[int, int] | None = None,
    window_title: str = "",
    window_class: str = "",
    tag: str = "auto",
    original_filename: str = "",
    ext: str = ".png",
    run_diag: bool = True,
) -> SampleMetadata:
    """Persist one sample bundle (``frame.<ext>`` + ``meta.json``) under ``samples_dir``."""
    active = spec or get_active_game_spec()
    samples_dir.mkdir(parents=True, exist_ok=True)
    if width <= 0 or height <= 0:
        width, height = read_image_dimensions(image_bytes, ext=ext)

    now = datetime.now(timezone.utc)
    ts_str = now.strftime("%Y%m%d_%H%M%S")
    sha = hashlib.sha256(image_bytes).hexdigest()
    dpi_pct = int(round((dpi / 96.0) * 100)) if dpi > 0 else 100
    clean_tag = re.sub(r"[^a-zA-Z0-9_-]", "", (tag or "auto").strip().lower()) or "auto"
    sample_id = f"{ts_str}_{clean_tag}_{width}x{height}_dpi{dpi_pct}_{sha[:6]}"

    bundle_dir = samples_dir / sample_id
    bundle_dir.mkdir(parents=True, exist_ok=True)
    norm_ext = ext.lower() if ext.lower() in VALID_IMAGE_EXTS else ".png"
    img_path = bundle_dir / f"frame{norm_ext}"
    img_path.write_bytes(image_bytes)

    diag = run_readonly_vision_diag(image_bytes, cursor_client=cursor_client, spec=active) if run_diag else {}
    meta = SampleMetadata(
        sample_id=sample_id,
        game_id=active.game_id,
        source=source,
        captured_at=now.isoformat(),
        resolution=f"{width}x{height}",
        width=width,
        height=height,
        dpi=dpi,
        dpi_scale=round(dpi / 96.0, 3) if dpi > 0 else 1.0,
        client_rect=list(client_rect) if client_rect is not None else None,
        cursor_screen=list(cursor_screen) if cursor_screen is not None else None,
        cursor_client=list(cursor_client) if cursor_client is not None else None,
        window_title=window_title,
        window_class=window_class,
        tag=clean_tag,
        sha256=sha,
        original_filename=original_filename,
        diag_summary=diag,
    )
    (bundle_dir / "meta.json").write_text(
        json.dumps(asdict(meta), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return meta


def list_samples(samples_dir: Path, *, limit: int = 100) -> list[dict[str, Any]]:
    if not samples_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for meta_file in sorted(samples_dir.glob("*/meta.json"), reverse=True):
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            bundle = meta_file.parent
            img_file = next((p for p in bundle.iterdir() if p.stem == "frame" and p.suffix.lower() in VALID_IMAGE_EXTS), None)
            data["has_image"] = img_file is not None
            data["image_filename"] = img_file.name if img_file else ""
            data["bundle_path"] = str(bundle)
            out.append(data)
            if len(out) >= limit:
                break
        except Exception:
            continue
    return out


def resolve_sample_image_path(samples_dir: Path, sample_id: str) -> Path:
    if not sample_id or not _SAFE_ID_RE.fullmatch(sample_id):
        raise ValueError("잘못된 표본 ID입니다.")
    bundle = (samples_dir / sample_id).resolve()
    root_resolved = samples_dir.resolve()
    if not str(bundle).startswith(str(root_resolved)) or not bundle.is_dir():
        raise KeyError(f"표본을 찾을 수 없습니다: {sample_id}")
    img = next((p for p in bundle.iterdir() if p.stem == "frame" and p.suffix.lower() in VALID_IMAGE_EXTS), None)
    if img is None:
        raise KeyError(f"표본 이미지가 없습니다: {sample_id}")
    return img


def delete_sample(samples_dir: Path, sample_id: str) -> bool:
    if not sample_id or not _SAFE_ID_RE.fullmatch(sample_id):
        raise ValueError("잘못된 표본 ID입니다.")
    bundle = (samples_dir / sample_id).resolve()
    root_resolved = samples_dir.resolve()
    if not str(bundle).startswith(str(root_resolved)) or not bundle.is_dir():
        raise KeyError(f"표본을 찾을 수 없습니다: {sample_id}")
    for child in bundle.iterdir():
        if child.is_file():
            child.unlink()
    bundle.rmdir()
    return True


def detect_screenshot_dirs(spec: GameSpec | None = None) -> list[dict[str, str]]:
    """Discover standard Steam F12 and Windows Win+PrtScr screenshot directories (read-only)."""
    active = spec or get_active_game_spec()
    app_id = str(active.metadata.get("steam_app_id", "")).strip()
    found: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(label: str, path: Path) -> None:
        key = str(path).lower()
        if path.is_dir() and key not in seen:
            seen.add(key)
            found.append({"label": label, "path": str(path)})

    if app_id:
        for base in (
            Path(os.getenv("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam" / "userdata",
            Path(os.getenv("PROGRAMFILES", r"C:\Program Files")) / "Steam" / "userdata",
            Path(r"D:\Steam\userdata"),
            Path(r"D:\SteamLibrary\userdata"),
        ):
            if base.is_dir():
                for user_dir in sorted(base.iterdir()):
                    cand = user_dir / "760" / "remote" / app_id / "screenshots"
                    _add(f"Steam F12 ({active.display_name} · {user_dir.name})", cand)

    home = Path.home()
    for pic_cand in (
        home / "Pictures" / "Screenshots",
        home / "OneDrive" / "Pictures" / "Screenshots",
        home / "OneDrive" / "사진" / "스크린샷",
    ):
        _add("Windows 스크린샷 (Win+PrtScr)", pic_cand)
    return found


def import_folder_screenshots(
    source_dir: str | Path,
    *,
    samples_dir: Path,
    spec: GameSpec | None = None,
    tag: str = "folder",
    source_label: str = "folder_import",
    max_files: int = 50,
    run_diag: bool = True,
) -> dict[str, Any]:
    """Mode B: import new screenshots from a local directory with SHA-256 deduplication."""
    src = Path(source_dir)
    if not src.is_dir():
        raise ValueError(f"폴더를 찾을 수 없습니다: {src}")

    seen_hashes = _existing_sha256_set(samples_dir)
    imported: list[dict[str, Any]] = []
    skipped = 0

    candidates = [
        p for p in sorted(src.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)
        if p.is_file() and p.suffix.lower() in VALID_IMAGE_EXTS and p.stat().st_size <= 32 * 1024 * 1024
    ]
    for img_path in candidates[:max_files]:
        raw = img_path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if sha in seen_hashes:
            skipped += 1
            continue
        meta = save_sample_bundle(
            raw,
            samples_dir=samples_dir,
            source=source_label,
            spec=spec,
            tag=tag,
            original_filename=img_path.name,
            ext=img_path.suffix.lower(),
            run_diag=run_diag,
        )
        seen_hashes.add(sha)
        imported.append(asdict(meta))

    return {
        "source_dir": str(src),
        "imported_count": len(imported),
        "skipped_duplicates": skipped,
        "imported": imported,
    }


# ---------------------------------------------------------------------------
# Mode B: Zero-Capture Background Folder Watcher
# ---------------------------------------------------------------------------

class FolderWatchSampleCollector:
    """Mode B daemon: watches a Steam F12 / Windows screenshot folder (zero capture APIs)."""

    def __init__(
        self,
        samples_dir: Path,
        *,
        spec: GameSpec | None = None,
        poll_interval: float = 2.0,
        on_saved: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.samples_dir = samples_dir
        self.spec = spec or get_active_game_spec()
        self.poll_interval = max(0.25, float(poll_interval))
        self.on_saved = on_saved
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.watch_dir: Path | None = None
        self.tag: str = "f12"
        self.imported_total: int = 0
        self.last_error: str = ""
        self.last_sample_id: str = ""

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "watch_dir": str(self.watch_dir) if self.watch_dir else "",
            "tag": self.tag,
            "imported_total": self.imported_total,
            "last_sample_id": self.last_sample_id,
            "last_error": self.last_error,
        }

    def start(self, watch_dir: str | Path, *, tag: str = "f12") -> dict[str, Any]:
        target = Path(watch_dir)
        if not target.is_dir():
            raise ValueError(f"감시할 스크린샷 폴더를 찾을 수 없습니다: {target}")
        self.stop()
        self.watch_dir = target
        self.tag = tag or "f12"
        self.last_error = ""
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="SampleFolderWatcher")
        self._thread.start()
        return self.status()

    def stop(self) -> dict[str, Any]:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        return self.status()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                assert self.watch_dir is not None
                res = import_folder_screenshots(
                    self.watch_dir,
                    samples_dir=self.samples_dir,
                    spec=self.spec,
                    tag=self.tag,
                    source_label="folder_watch",
                    max_files=10,
                )
                if res["imported_count"] > 0:
                    self.imported_total += res["imported_count"]
                    self.last_sample_id = res["imported"][0]["sample_id"]
                    if self.on_saved:
                        for item in res["imported"]:
                            self.on_saved(item)
            except Exception as exc:
                self.last_error = str(exc)
            self._stop.wait(self.poll_interval)


# ---------------------------------------------------------------------------
# Mode A: Windows On-Demand Hotkey Collector (F10 / F11 / \)
# ---------------------------------------------------------------------------

def capture_foreground_game_sample(
    *,
    samples_dir: Path,
    spec: GameSpec | None = None,
    tag: str = "auto",
    source: str = "hotkey_f10",
    provider: Callable[[], dict[str, Any] | None] | None = None,
) -> SampleMetadata | None:
    """Capture ONE lossless PNG + metadata ONLY if the foreground window matches GameSpec.

    ``provider`` can be injected in unit tests to verify the foreground-window guard
    and metadata pipeline without touching the live desktop.
    """
    active = spec or get_active_game_spec()
    snap = provider() if provider is not None else _windows_capture_snapshot()
    if snap is None:
        return None
    title = str(snap.get("window_title", ""))
    cls = str(snap.get("window_class", ""))
    if not matches_game_window(title, cls, active.window):
        return None

    png_bytes = snap.get("png_bytes")
    if png_bytes is None:
        bgra = snap["bgra"]
        w, h = int(snap["width"]), int(snap["height"])
        png_bytes = encode_bgra_to_png(bgra, w, h)
    else:
        w = int(snap.get("width", 0))
        h = int(snap.get("height", 0))

    return save_sample_bundle(
        png_bytes,
        samples_dir=samples_dir,
        source=source,
        spec=active,
        width=w,
        height=h,
        dpi=int(snap.get("dpi", 96)),
        client_rect=tuple(snap["client_rect"]) if snap.get("client_rect") else None,
        cursor_screen=tuple(snap["cursor_screen"]) if snap.get("cursor_screen") else None,
        cursor_client=tuple(snap["cursor_client"]) if snap.get("cursor_client") else None,
        window_title=title,
        window_class=cls,
        tag=tag,
    )


def _configure_win32_capture_api(user32: Any, gdi32: Any) -> None:
    """Bind 64-bit-safe ctypes signatures so Win32 handles never truncate on x64 Windows."""
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClientRect.restype = wintypes.BOOL
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.ClientToScreen.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    try:
        user32.GetDpiForWindow.argtypes = [wintypes.HWND]
        user32.GetDpiForWindow.restype = wintypes.UINT
    except AttributeError:
        pass
    try:
        user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    except AttributeError:
        pass

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.BitBlt.argtypes = [
        wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
    ]
    gdi32.BitBlt.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL


def _windows_capture_snapshot() -> dict[str, Any] | None:
    """Read foreground window public geometry, DPI, cursor, and 1-shot BitBlt client bitmap."""
    if os.name != "nt":
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _configure_win32_capture_api(user32, gdi32)
    try:
        # Per-Monitor DPI Aware v2 (-4) so QHD/4K DPI scaling captures physical client pixels.
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass

    hwnd = user32.GetForegroundWindow()
    if not hwnd or user32.IsIconic(hwnd):
        return None

    tbuf = ctypes.create_unicode_buffer(256)
    cbuf = ctypes.create_unicode_buffer(128)
    user32.GetWindowTextW(hwnd, tbuf, len(tbuf))
    user32.GetClassNameW(hwnd, cbuf, len(cbuf))

    rect = wintypes.RECT()
    origin = wintypes.POINT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)) or not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        return None
    w, h = int(rect.right), int(rect.bottom)
    if w <= 0 or h <= 0:
        return None

    dpi = 96
    try:
        dpi_val = int(user32.GetDpiForWindow(hwnd))
        if dpi_val > 0:
            dpi = dpi_val
    except Exception:
        dpi = 96

    cur_pt = wintypes.POINT()
    cursor_screen = None
    cursor_client = None
    if user32.GetCursorPos(ctypes.byref(cur_pt)):
        cursor_screen = (int(cur_pt.x), int(cur_pt.y))
        cx, cy = int(cur_pt.x - origin.x), int(cur_pt.y - origin.y)
        if 0 <= cx < w and 0 <= cy < h:
            cursor_client = (cx, cy)

    # 1-shot BitBlt of client screen rect
    hdc_screen = user32.GetDC(0)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
    old_obj = gdi32.SelectObject(hdc_mem, hbmp)
    SRCCOPY = 0x00CC0020
    CAPTUREBLT = 0x40000000
    try:
        ok = gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, origin.x, origin.y, SRCCOPY | CAPTUREBLT)
        if not ok:
            return None

        class _BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h  # Top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0  # BI_RGB
        buf = ctypes.create_string_buffer(w * h * 4)
        lines = gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), 0)
        if lines != h:
            return None
        bgra = buf.raw
    finally:
        gdi32.SelectObject(hdc_mem, old_obj)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)

    return {
        "window_title": tbuf.value.strip(),
        "window_class": cbuf.value.strip(),
        "width": w,
        "height": h,
        "dpi": dpi,
        "client_rect": (int(origin.x), int(origin.y), w, h),
        "cursor_screen": cursor_screen,
        "cursor_client": cursor_client,
        "bgra": bgra,
    }


class WindowsHotkeySampleCollector:
    """Mode A daemon: registers a single Windows hotkey (e.g. F10) for 1-shot sample capture."""

    HOTKEY_ID = 0x4841  # 'HA'
    WM_HOTKEY = 0x0312
    WM_QUIT = 0x0012

    def __init__(
        self,
        samples_dir: Path,
        *,
        spec: GameSpec | None = None,
        cooldown_sec: float = 1.0,
        on_saved: Callable[[SampleMetadata], None] | None = None,
    ):
        self.samples_dir = samples_dir
        self.spec = spec or get_active_game_spec()
        self.cooldown_sec = max(0.2, float(cooldown_sec))
        self.on_saved = on_saved
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self.hotkey_name: str = "F10"
        self.tag: str = "auto"
        self.captured_total: int = 0
        self.ignored_non_game: int = 0
        self.last_sample_id: str = ""
        self.last_error: str = ""
        self._last_trigger_ts: float = 0.0

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "hotkey": self.hotkey_name,
            "tag": self.tag,
            "captured_total": self.captured_total,
            "ignored_non_game": self.ignored_non_game,
            "last_sample_id": self.last_sample_id,
            "last_error": self.last_error,
        }

    def start(self, hotkey: str = "F10", *, tag: str = "auto") -> dict[str, Any]:
        key_upper = (hotkey or "F10").strip().upper()
        if key_upper not in HOTKEY_VK_MAP:
            raise ValueError(f"지원하는 단축키는 {', '.join(HOTKEY_VK_MAP.keys())} 입니다.")
        if os.name != "nt":
            raise RuntimeError("전역 단축키 수집은 Windows에서만 지원됩니다.")
        self.stop()
        self.hotkey_name = key_upper
        self.tag = tag or "auto"
        self.last_error = ""
        self._ready.clear()
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop,
            args=(HOTKEY_VK_MAP[key_upper],),
            daemon=True,
            name="SampleHotkeyCollector",
        )
        self._thread.start()
        self._ready.wait(timeout=2.0)
        return self.status()

    def stop(self) -> dict[str, Any]:
        self._stop.set()
        if os.name == "nt" and self._thread_id:
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                user32.PostThreadMessageW.restype = wintypes.BOOL
                user32.PostThreadMessageW(
                    self._thread_id, self.WM_QUIT, 0, 0
                )
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._thread_id = None
        return self.status()

    def _loop(self, vk_code: int) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = wintypes.BOOL
        try:
            user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        self._thread_id = int(kernel32.GetCurrentThreadId())
        MOD_NOREPEAT = 0x4000
        if not user32.RegisterHotKey(None, self.HOTKEY_ID, MOD_NOREPEAT, vk_code):
            self.last_error = f"단축키 {self.hotkey_name} 등록 실패 (다른 프로그램에서 사용 중일 수 있음)"
            self._ready.set()
            return
        self._ready.set()
        msg = wintypes.MSG()
        try:
            while not self._stop.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == self.WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                    now = time.monotonic()
                    if now - self._last_trigger_ts < self.cooldown_sec:
                        continue
                    self._last_trigger_ts = now
                    try:
                        meta = capture_foreground_game_sample(
                            samples_dir=self.samples_dir,
                            spec=self.spec,
                            tag=self.tag,
                            source=f"hotkey_{self.hotkey_name.lower()}",
                        )
                        if meta is None:
                            self.ignored_non_game += 1
                        else:
                            self.captured_total += 1
                            self.last_sample_id = meta.sample_id
                            try:
                                import winsound
                                winsound.MessageBeep(winsound.MB_OK)
                            except Exception:
                                pass
                            if self.on_saved:
                                self.on_saved(meta)
                    except Exception as exc:
                        self.last_error = str(exc)
        finally:
            user32.UnregisterHotKey(None, self.HOTKEY_ID)
