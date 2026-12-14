"""OCR tests use synthetic labels only, never the user's desktop."""

from concurrent.futures import CancelledError
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import win_ocr


class RequestTests(unittest.TestCase):
    def test_invalid_requests_never_start_capture(self):
        with patch.object(subprocess, "Popen") as start:
            for options in (
                {}, {"path": "invalid.gif"}, {"region": (1, 1, 0, 5)},
                {"region": (0, 0, 10)}, {"region": (0, 0, True, 10)},
                {"region": (0, 0, 10, 10), "language": "unsupported"},
            ):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    win_ocr.recognize(**options)
            start.assert_not_called()

    def test_cancel_before_start(self):
        stop = threading.Event()
        stop.set()
        with patch.object(subprocess, "Popen") as start, self.assertRaises(CancelledError):
            win_ocr.recognize(region=(0, 0, 10, 10), cancel=stop)
        start.assert_not_called()


@unittest.skipUnless(sys.platform == "win32", "Windows OCR integration")
class WindowsOcrTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.label = Path(folder.name) / "한글 ' 테스트 [1].png"
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        render = """
        $ErrorActionPreference = 'Stop'
        Add-Type -AssemblyName System.Drawing
        $image = [Drawing.Bitmap]::new(540,132)
        $graphics = [Drawing.Graphics]::FromImage($image)
        $graphics.Clear([Drawing.Color]::Black)
        $font = [Drawing.Font]::new('Malgun Gothic',24)
        $graphics.DrawString('밀가루 x12', $font, [Drawing.Brushes]::White, 10, 8)
        $graphics.DrawString('Fresh Egg x9', $font, [Drawing.Brushes]::White, 10, 66)
        $graphics.Dispose()
        $font.Dispose()
        $image.Save($env:LABEL, [Drawing.Imaging.ImageFormat]::Png)
        $image.Save($env:LABEL+'.bmp', [Drawing.Imaging.ImageFormat]::Bmp)
        $image.Save($env:LABEL+'.jpg', [Drawing.Imaging.ImageFormat]::Jpeg)
        $image.Dispose()
        """
        subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", render],
            env={**os.environ, "LABEL": str(cls.label)}, check=True, timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def read_label(self, extension="", **options):
        try:
            lines = win_ocr.recognize(path=str(self.label) + extension, **options)
        except RuntimeError as exc:
            if str(exc) == win_ocr._ERRORS[10]:
                self.skipTest(str(exc))
            raise
        return "".join("".join(lines).casefold().split())

    def test_korean_crop(self):
        text = self.read_label(region=(0, 0, 540, 62), language="ko-KR")
        self.assertIn("밀가루", text)
        self.assertIn("12", text)
        self.assertNotIn("9", text)

    def test_english_bmp_and_jpeg(self):
        for ext in (".bmp", ".jpg"):
            with self.subTest(ext=ext):
                text = self.read_label(ext, region=(0, 60, 540, 72), language="en-US")
                self.assertIn("freshegg", text)
                self.assertIn("9", text)
                self.assertNotIn("12", text)

    def test_auto_and_blank_crop(self):
        self.assertTrue(self.read_label())
        self.assertEqual(self.read_label(region=(400, 0, 140, 132)), "")

    def test_out_of_bounds_crop(self):
        with self.assertRaisesRegex(RuntimeError, "범위"):
            self.read_label(region=(-1, 0, 540, 132))

    def test_cancel_running_worker(self):
        stop = threading.Event()
        timer = threading.Timer(0.2, stop.set)
        timer.start()
        try:
            with patch.object(win_ocr, "_SCRIPT", "Start-Sleep -Seconds 3"):
                with self.assertRaises(CancelledError):
                    win_ocr.recognize(path=self.label, cancel=stop)
        finally:
            timer.cancel()


if __name__ == "__main__":
    unittest.main()
