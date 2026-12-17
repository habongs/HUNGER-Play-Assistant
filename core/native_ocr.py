"""Game-agnostic, zero-PowerShell Native WinRT / ONNX / Fallback OCR pipeline.

Eliminates PowerShell subprocess & disk-tempfile overhead when Python WinRT
(`winrt-Windows.Media.Ocr` or `winsdk`) or ONNX (`rapidocr`) bindings are
installed, while falling back seamlessly to `win_ocr` on stock Python installs.

Tier priority:
  1. native_winrt : In-process Windows.Media.Ocr via SoftwareBitmap (~15-35 ms, 0 MB model, 0 disk I/O)
  2. rapidocr     : In-process ONNX PP-OCR (~25-45 ms, 0 disk I/O)
  3. paddleocr    : In-process PaddleOCR mobile rec
  4. powershell   : Built-in Windows PowerShell WinRT worker (0 pip deps, universal fallback)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import importlib.util
from typing import Any


@dataclass(frozen=True)
class OcrWordBox:
    text: str
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class OcrLineBox:
    text: str
    x: int
    y: int
    w: int
    h: int
    words: tuple[OcrWordBox, ...] = ()


@dataclass(frozen=True)
class NativeOcrResult:
    text: str
    lines: tuple[OcrLineBox, ...]
    backend: str
    confidence: float


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def detect_ocr_backends() -> dict[str, Any]:
    """Inspect installed in-process and fallback OCR runtimes without importing heavy engines."""
    has_pywinrt = (
        _has_module("winrt.windows.media.ocr")
        and _has_module("winrt.windows.graphics.imaging")
        and _has_module("winrt.windows.storage.streams")
    )
    has_winsdk = _has_module("winsdk.windows.media.ocr")
    has_rapid = _has_module("rapidocr")
    has_paddle = _has_module("paddleocr")

    if has_pywinrt:
        primary = "native_winrt"
    elif has_winsdk:
        primary = "native_winsdk"
    elif has_rapid:
        primary = "rapidocr"
    elif has_paddle:
        primary = "paddleocr"
    else:
        primary = "powershell_winrt"

    return {
        "primary": primary,
        "native_winrt": bool(has_pywinrt or has_winsdk),
        "rapidocr": has_rapid,
        "paddleocr": has_paddle,
        "powershell_winrt": True,
        "install_hint": (
            ""
            if (has_pywinrt or has_winsdk)
            else "pip install winrt-runtime winrt-Windows.Media.Ocr winrt-Windows.Graphics.Imaging winrt-Windows.Storage.Streams winrt-Windows.Globalization"
        ),
    }


def _bgr_to_bgra_bytes(bgr: Any) -> tuple[bytes, int, int]:
    """Convert a 2D gray / 3D BGR / 4D BGRA NumPy array into contiguous BGRA8 bytes."""
    import numpy as np

    arr = np.asarray(bgr, dtype=np.uint8)
    if arr.ndim == 2:
        h, w = arr.shape
        bgra = np.empty((h, w, 4), dtype=np.uint8)
        bgra[:, :, 0] = arr
        bgra[:, :, 1] = arr
        bgra[:, :, 2] = arr
        bgra[:, :, 3] = 255
        return bgra.tobytes(), int(w), int(h)
    if arr.ndim == 3 and arr.shape[2] == 3:
        h, w, _ = arr.shape
        bgra = np.empty((h, w, 4), dtype=np.uint8)
        bgra[:, :, :3] = arr
        bgra[:, :, 3] = 255
        return bgra.tobytes(), int(w), int(h)
    if arr.ndim == 3 and arr.shape[2] == 4:
        h, w, _ = arr.shape
        return np.ascontiguousarray(arr).tobytes(), int(w), int(h)
    raise ValueError(f"Unsupported image array shape for OCR: {arr.shape!r}")


class NativeWinRtOcrEngine:
    """In-process Windows.Media.Ocr runner supporting both `winrt` and `winsdk` bindings."""

    def __init__(self, preferred_languages: tuple[str, ...] = ("ko", "ko-KR", "en-US", "en")):
        self.preferred_languages = preferred_languages
        self._binding: str = ""
        self._engines: dict[str, Any] = {}
        self._available: bool | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def available(self) -> bool:
        if self._available is None:
            self._init_binding()
        return bool(self._available)

    def _init_binding(self) -> None:
        info = detect_ocr_backends()
        if info["primary"] == "native_winrt":
            self._binding = "winrt"
        elif info["primary"] == "native_winsdk":
            self._binding = "winsdk"
        else:
            self._available = False
            return

        try:
            if self._binding == "winrt":
                from winrt.windows.globalization import Language  # type: ignore[import-not-found]
                from winrt.windows.media.ocr import OcrEngine  # type: ignore[import-not-found]
            else:
                from winsdk.windows.globalization import Language  # type: ignore[import-not-found]
                from winsdk.windows.media.ocr import OcrEngine  # type: ignore[import-not-found]

            for tag in self.preferred_languages:
                try:
                    lang = Language(tag)
                    if OcrEngine.is_language_supported(lang):
                        eng = OcrEngine.try_create_from_language(lang)
                        if eng is not None:
                            self._engines[tag] = eng
                except Exception:
                    continue
            if not self._engines:
                eng = OcrEngine.try_create_from_user_profile_languages()
                if eng is not None:
                    self._engines["default"] = eng
            self._available = len(self._engines) > 0
        except Exception:
            self._available = False

    def _run_coro(self, coro: Any) -> Any:
        if self._loop is None or self._loop.is_closed():
            self._loop = asyncio.new_event_loop()
        return self._loop.run_until_complete(coro)

    def _select_engine(self, language: str = "auto") -> Any | None:
        if not self.available:
            return None
        if language and language != "auto":
            for k, eng in self._engines.items():
                if k.lower().startswith(language.lower()):
                    return eng
        return next(iter(self._engines.values()), None)

    def recognize_bgr(self, bgr: Any, *, language: str = "auto") -> NativeOcrResult | None:
        """Recognize text + word/line bounding boxes directly from an in-memory BGR array."""
        eng = self._select_engine(language)
        if eng is None:
            return None

        bgra_bytes, w, h = _bgr_to_bgra_bytes(bgr)
        if w <= 0 or h <= 0:
            return NativeOcrResult("", (), f"native_{self._binding}", 0.0)

        try:
            if self._binding == "winrt":
                from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap  # type: ignore[import-not-found]
                from winrt.windows.storage.streams import DataWriter  # type: ignore[import-not-found]
            else:
                from winsdk.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap  # type: ignore[import-not-found]
                from winsdk.windows.storage.streams import DataWriter  # type: ignore[import-not-found]

            writer = DataWriter()
            writer.write_bytes(bgra_bytes)
            ibuf = writer.detach_buffer()
            bmp = SoftwareBitmap.create_copy_from_buffer(ibuf, BitmapPixelFormat.BGRA8, w, h)
            raw_res = self._run_coro(eng.recognize_async(bmp))
        except Exception:
            return None

        line_boxes: list[OcrLineBox] = []
        for ln in getattr(raw_res, "lines", ()) or ():
            words: list[OcrWordBox] = []
            x0, y0, x1, y1 = w, h, 0, 0
            for wd in getattr(ln, "words", ()) or ():
                rc = wd.bounding_rect
                wx, wy = int(round(rc.x)), int(round(rc.y))
                ww, wh = int(round(rc.width)), int(round(rc.height))
                wt = str(getattr(wd, "text", "") or "").strip()
                if wt:
                    words.append(OcrWordBox(wt, wx, wy, ww, wh))
                    x0 = min(x0, wx)
                    y0 = min(y0, wy)
                    x1 = max(x1, wx + ww)
                    y1 = max(y1, wy + wh)
            ltxt = str(getattr(ln, "text", "") or "").strip()
            if not ltxt and words:
                ltxt = " ".join(wd.text for wd in words)
            if ltxt:
                lx = x0 if x1 > x0 else 0
                ly = y0 if y1 > y0 else 0
                lw = max(0, x1 - x0)
                lh = max(0, y1 - y0)
                line_boxes.append(OcrLineBox(ltxt, lx, ly, lw, lh, tuple(words)))

        full_txt = " ".join(lb.text for lb in line_boxes).strip()
        return NativeOcrResult(
            text=full_txt,
            lines=tuple(line_boxes),
            backend=f"native_{self._binding}",
            confidence=1.0 if full_txt else 0.0,
        )
