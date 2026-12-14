"""Exercise tooltip isolation with generated panels. No desktop or game assets."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import win_ocr


@unittest.skipUnless(sys.platform == "win32", "Windows OCR integration")
class TooltipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.panel = Path(folder.name) / "panel.png"
        cls.stack = Path(folder.name) / "stack.png"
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
        $g.Dispose()
        $font.Dispose()
        $small.Dispose()
        $image.Dispose()
        """
        subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", render],
            env={**os.environ, "PANEL": str(cls.panel), "STACK": str(cls.stack)},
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
        self.assertEqual(self.read(self.stack, region=(144, 68, 500, 256)), ["밀가루x12"])

    def test_stock_scan_rejects_tooltip_panel(self):
        with self.assertRaisesRegex(RuntimeError, "툴팁"):
            self.read(self.stack, tooltip=False, reject_tooltip=True)

    def test_plain_label_falls_back_to_ordinary_ocr(self):
        text = self.read(self.panel, region=(0, 0, 740, 90))
        self.assertIn("설탕", "".join(text))
        self.assertIn("20", "".join(text))


if __name__ == "__main__":
    unittest.main()
