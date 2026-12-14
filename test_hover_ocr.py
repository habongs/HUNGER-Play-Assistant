"""Hover OCR tests use generated panels, never a game or desktop image."""

from concurrent.futures import CancelledError
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import hover_ocr
from win_ocr import _ERRORS


class HoverRequestTests(unittest.TestCase):
    def test_invalid_requests_and_close_do_not_start_worker(self):
        with patch.object(hover_ocr, "_start_worker") as start:
            worker = hover_ocr.HoverOCR()
            for point, hwnd in (((1, 1), 0), ((1, 1), True), ((720, 15), 1),
                                ((10, 25.0), 1), ((10, -1), 1), (None, 1)):
                with self.subTest(point=point, hwnd=hwnd), self.assertRaises(ValueError):
                    worker.read((0, 0, 720, 300), point=point, hwnd=hwnd)
            self.assertIsNone(worker.read((0, 0, 210, 150), point=(80, 45), hwnd=1))
            worker.close()
            worker.close()
            with self.assertRaises(CancelledError):
                worker.read((0, 0, 720, 300), point=(80, 45), hwnd=1)
            with self.assertRaises(CancelledError):
                worker.prepare()
            start.assert_not_called()

    def test_secondary_display_coordinates_and_malformed_response(self):
        region, point = (-1220, -80, 1080, 410), (-991, -44)
        data = dict(line=" 이름 ", x=-1000, y=-48, icon=list(range(25)) * 3)

        def decode(**updates):
            return hover_ocr._decode(json.dumps({**data, **updates}), region, point)

        self.assertEqual(decode(), (["이름"], bytes(data["icon"]), (-1000, -48, 80, 80)))
        for updates in (dict(y=-90), dict(x=-990), dict(icon=[64]*75), dict(icon=[]),
                        dict(x=0.0), dict(line=" ")):
            with self.subTest(updates=updates):
                self.assertIsNone(decode(**updates))


@unittest.skipUnless(sys.platform == "win32", "Windows OCR integration")
class HoverWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.image = Path(folder.name) / "마우스 ' 위치.png"
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        render = """
        $ErrorActionPreference = 'Stop'
        Add-Type -AssemblyName System.Drawing
        $panel = [Drawing.Bitmap]::new(800, 460)
        $g = [Drawing.Graphics]::FromImage($panel)
        $g.Clear([Drawing.Color]::Black)
        $font = [Drawing.Font]::new('Malgun Gothic', 15)
        function Draw-Panel($y) {
            $g.FillRectangle([Drawing.Brushes]::DarkSlateGray, 180, $y, 435, 1)
            $g.DrawString('재료', $font, [Drawing.Brushes]::Gray, 200, ($y+14))
            $g.DrawString('밀가루', $font, [Drawing.Brushes]::White, 200, ($y+48))
        }
        function Draw-Icon($x, $y) {
            $g.FillRectangle([Drawing.Brushes]::LightYellow, $x, $y, 80, 80)
            $g.FillRectangle([Drawing.Brushes]::Black, ($x+1), ($y+1), 78, 78)
            $g.FillRectangle([Drawing.Brushes]::CornflowerBlue, ($x+17), ($y+18), 26, 31)
        }
        Draw-Panel 100
        Draw-Icon 95 109
        Draw-Icon 620 173
        Draw-Panel 320
        $panel.Save($env:LABEL, [Drawing.Imaging.ImageFormat]::Png)
        $g.Dispose()
        $font.Dispose()
        $panel.Dispose()
        """
        subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", render],
            env={**os.environ, "LABEL": str(cls.image)}, check=True, timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        # Even a regression of the foreground guard cannot capture the desktop.
        script = hover_ocr._SCRIPT.replace("$graphics.CopyFromScreen", "throw 'capture'; #")
        with patch.object(hover_ocr, "_SCRIPT", script):
            cls.worker = hover_ocr.HoverOCR()
            cls.addClassCleanup(cls.worker.close)
            try:
                cls.worker.prepare()
            except RuntimeError as exc:
                if str(exc) == _ERRORS[10]:
                    raise unittest.SkipTest(str(exc)) from exc
                raise

    def read(self, point=(100, 130), region=(65, 80, 687, 200)):
        return self.worker.read(region, hwnd=None, point=point, path=self.image)

    def test_one_worker_reused_for_right_and_shifted_left_panels(self):
        process = self.worker._process
        result = self.read()
        other = self.read((669, 178))
        self.assertIs(process, self.worker._process)
        self.assertIsNotNone(result)
        self.assertIsNotNone(other)
        self.assertEqual(result[2], (95, 109, 80, 80))
        self.assertEqual(other[2], (620, 173, 80, 80))
        self.assertEqual(result[:2], other[:2])
        self.assertEqual(len(result[1]), 75)

    def test_wrong_slot_truncation_and_multiple_panels_abstain(self):
        self.assertIsNone(self.read((175, 130)))
        self.assertIsNone(self.read((140, 188), (96, 80, 650, 200)))
        self.assertIsNone(self.read(region=(65, 80, 512, 200)))
        self.assertIsNone(self.read(region=(65, 80, 687, 370)))

    def test_invalid_foreground_aborts_before_capture(self):
        self.assertIsNone(self.worker.read((0, 0, 540, 120), point=(50, 60), hwnd=1))

    def test_cancel_pending_read(self):
        worker = hover_ocr.HoverOCR()
        self.addCleanup(worker.close)
        with patch.object(hover_ocr, "_SCRIPT", "[Console]::WriteLine('ready'); Start-Sleep 10"):
            worker.prepare()
        timer = threading.Timer(0.1, worker.close)
        timer.start()
        try:
            with self.assertRaises(CancelledError):
                worker.read((0, 0, 780, 350), point=(125, 140), hwnd=None, path=self.image)
        finally:
            timer.cancel()


if __name__ == "__main__":
    unittest.main()
