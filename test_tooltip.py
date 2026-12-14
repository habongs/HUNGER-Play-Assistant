"""Exercise tooltip isolation with generated panels. No desktop or game assets."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from grid import Slot
from slot_scan import signature
import win_ocr


@unittest.skipUnless(sys.platform == "win32", "Windows OCR integration")
class TooltipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.panel = Path(folder.name) / "panel.png"
        cls.stack = Path(folder.name) / "stack.png"
        cls.hover = Path(folder.name) / "hover.png"
        cls.pair = Path(folder.name) / "pair.png"
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        render = """
        $ErrorActionPreference = 'Stop'
        Add-Type -AssemblyName System.Drawing
        $image = [Drawing.Bitmap]::new(780,400)
        $g = [Drawing.Graphics]::FromImage($image)
        $font = [Drawing.Font]::new('Malgun Gothic',15)
        $small = [Drawing.Font]::new('Arial',11,[Drawing.FontStyle]::Bold)
        $g.Clear([Drawing.Color]::Black)
        $g.DrawString('설탕 x20', $font, [Drawing.Brushes]::White, 12, 20)
        $g.TranslateTransform(180,97)
        $g.FillRectangle([Drawing.Brushes]::DarkSlateGray, 0, 0, 435, 1)
        $g.DrawString('재료', $font, [Drawing.Brushes]::Gray, 20, 14)
        $g.DrawString('밀가루', $font, [Drawing.Brushes]::White, 20, 48)
        $g.DrawString('용량 15개', $font, [Drawing.Brushes]::White, 20, 128)
        $image.Save($env:PANEL, [Drawing.Imaging.ImageFormat]::Png)
        $g.FillRectangle([Drawing.Brushes]::White, 94, 50, 34, 26)
        $g.DrawString('x12', $small, [Drawing.Brushes]::Black, 97, 54)
        $image.Save($env:STACK, [Drawing.Imaging.ImageFormat]::Png)
        $g.FillRectangle([Drawing.Brushes]::LightYellow, -85, 9, 80, 80)
        $g.FillRectangle([Drawing.Brushes]::Black, -84, 10, 78, 78)
        $g.FillRectangle([Drawing.Brushes]::CornflowerBlue, -68, 27, 26, 31)
        $image.Save($env:HOVER, [Drawing.Imaging.ImageFormat]::Png)
        $g.TranslateTransform(0, 190)
        $g.FillRectangle([Drawing.Brushes]::DarkSlateGray, 0, 0, 435, 1)
        $g.DrawString('재료', $font, [Drawing.Brushes]::Gray, 20, 14)
        $g.DrawString('소금', $font, [Drawing.Brushes]::White, 20, 48)
        $image.Save($env:PAIR, [Drawing.Imaging.ImageFormat]::Png)
        $g.Dispose()
        $font.Dispose()
        $small.Dispose()
        $image.Dispose()
        """
        subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", render],
            env={**os.environ, "PANEL": str(cls.panel), "STACK": str(cls.stack),
                 "HOVER": str(cls.hover), "PAIR": str(cls.pair)},
            check=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def read(self, image, tooltip=True, **options):
        try:
            lines = win_ocr.recognize(path=image, language="ko", tooltip=tooltip, **options)
        except RuntimeError as exc:
            if str(exc) == win_ocr._ERRORS[10]:
                self.skipTest(str(exc))
            raise
        return ["".join(line.split()) for line in lines]

    def test_capacity_and_neighboring_items_ignored(self):
        self.assertEqual(self.read(self.panel), ["밀가루"])

    def test_stack_in_translated_selection(self):
        icons = []
        self.assertEqual(self.read(self.stack, region=(76, 68, 600, 256), icon_out=icons), ["밀가루x12"])
        self.assertEqual(icons, [])

    def test_hover_matches_slot_scan_rgb_signature(self):
        icons = []
        self.assertEqual(self.read(self.hover, region=(76, 68, 600, 256), icon_out=icons), ["밀가루x12"])
        rgb = b"".join(bytes((100, 149, 237)) if 17 <= x < 43 and 18 <= y < 49 else bytes(3)
                       for y in range(80) for x in range(80))
        slot = Slot(0, 0, 80, 0, 0, None, False, False)
        self.assertEqual(icons, [signature(rgb, 80, slot)])
        self.assertIsInstance(icons[0], bytes)

    def test_partial_slot_or_multiple_tooltips_emit_no_signature(self):
        icons = []
        self.assertEqual(self.read(self.hover, region=(96, 68, 600, 256), icon_out=icons), ["밀가루x12"])
        self.read(self.pair, icon_out=icons)
        self.assertEqual(icons, [])

    def test_stock_scan_rejects_tooltip_panel(self):
        with self.assertRaisesRegex(RuntimeError, "툴팁"):
            self.read(self.stack, tooltip=False, reject_tooltip=True)

    def test_plain_label_falls_back_to_ordinary_ocr(self):
        text = self.read(self.panel, region=(0, 0, 740, 90))
        self.assertIn("설탕", "".join(text))
        self.assertIn("20", "".join(text))


if __name__ == "__main__":
    unittest.main()
