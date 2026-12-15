"""Windows OCR primary adapter + optional lazy PaddleOCR / RapidOCR Korean fallback."""

from __future__ import annotations

from dataclasses import dataclass
import tempfile
from pathlib import Path

import cv2
import numpy as np

import win_ocr


@dataclass(frozen=True)
class OcrReading:
    text: str
    backend: str  # "windows_ocr" | "rapidocr" | "paddleocr" | "none"
    confidence: float


def _check_optional_fallback() -> str:
    """Detect whether RapidOCR (ONNX PP-OCR) or native PaddleOCR is installed."""
    try:
        import rapidocr  # noqa: F401
        return "rapidocr"
    except ImportError:
        pass
    try:
        import paddleocr  # noqa: F401
        return "paddleocr"
    except ImportError:
        pass
    return "unavailable"


class HybridOCR:
    """Windows OCR first (0 MB extra); optional PaddleOCR/RapidOCR Korean fallback only on failure."""

    def __init__(self, *, allow_fallback: bool = True):
        self.allow_fallback = allow_fallback
        self.fallback_kind = _check_optional_fallback() if allow_fallback else "disabled"
        self._fallback_engine = None

    def read_title_windows(self, bgr_crop: np.ndarray, *, scale: int = 2) -> OcrReading:
        """Run Windows built-in OCR on an isolated title BGR crop."""
        if bgr_crop.size == 0:
            return OcrReading("", "windows_ocr", 0.0)
        up = cv2.resize(bgr_crop, (bgr_crop.shape[1] * scale, bgr_crop.shape[0] * scale),
                        interpolation=cv2.INTER_CUBIC)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "title.png"
            cv2.imwrite(str(p), up)
            lines = win_ocr.recognize(path=p, language="auto", tooltip=False)
        text = " ".join(lines).strip() if lines else ""
        return OcrReading(text, "windows_ocr", 1.0 if text else 0.0)

    def read_title_fallback(self, bgr_crop: np.ndarray) -> OcrReading:
        """Optional lazy Korean PaddleOCR / RapidOCR fallback. Never loaded unless needed."""
        if not self.allow_fallback or self.fallback_kind in ("unavailable", "disabled"):
            return OcrReading("", "none", 0.0)
        if bgr_crop.size == 0:
            return OcrReading("", self.fallback_kind, 0.0)
        if self._fallback_engine is None:
            if self.fallback_kind == "rapidocr":
                from rapidocr import RapidOCR
                self._fallback_engine = RapidOCR()
            elif self.fallback_kind == "paddleocr":
                from paddleocr import TextRecognition
                self._fallback_engine = TextRecognition(model_name="korean_PP-OCRv5_mobile_rec")
        if self.fallback_kind == "rapidocr":
            out = self._fallback_engine(bgr_crop)
            txts = getattr(out, "txts", None) or ()
            scores = getattr(out, "scores", None) or ()
            if txts:
                return OcrReading(" ".join(txts).strip(), "rapidocr", float(scores[0]) if scores else 0.8)
        elif self.fallback_kind == "paddleocr":
            res = self._fallback_engine.predict(input=bgr_crop)
            if res and isinstance(res[0], dict):
                return OcrReading(str(res[0].get("rec_text", "")).strip(), "paddleocr",
                                  float(res[0].get("rec_score", 0.0)))
        return OcrReading("", self.fallback_kind, 0.0)
