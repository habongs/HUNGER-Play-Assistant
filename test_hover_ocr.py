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
from hover_target import Sample, capture_box
from win_ocr import _ERRORS


class HoverRequestTests(unittest.TestCase):
    def test_probe_distinguishes_unreadable_frame_from_change_and_ignores_small_brightness_drift(self):
        worker = hover_ocr.HoverOCR()
        icon = bytes([10, 20, 30, 40, 50] * 15)
        with patch.object(worker, "_process", object()), patch.object(worker, "_exchange") as exchange:
            def compare(reply):
                exchange.return_value = (reply, None, None, None)
                return worker.probe_slot((0, 0, 80, 80), icon, hwnd=1, point=(30, 30), qty_sig=(0,) * 16)

            self.assertIsNone(compare({"reason": "frame"}))
            self.assertIs(compare({"probe": [x + 1 for x in icon] + [0] * 16}), True)
            self.assertIs(compare({"probe": [0] * 91}), False)
            self.assertIs(compare({"probe": list(icon) + [0] * 15 + [12]}), False)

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
        self.assertEqual(
            hover_ocr._decode(json.dumps(dict(line=" 무기 ", x=-1000, y=-48, w=164, dim=True)), region, point),
            (["무기"], None, (-1000, -48, 164, 80)),
        )
        for updates in (dict(y=-90), dict(x=-990), dict(icon=[64]*75), dict(icon=[]),
                        dict(w=120), dict(w=164), dict(x=0.0), dict(line=" ")):
            with self.subTest(updates=updates):
                self.assertIsNone(decode(**updates))


@unittest.skipUnless(sys.platform == "win32", "Windows OCR integration")
class HoverWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.image = Path(folder.name) / "마우스 ' 위치.png"
        cls.inventory = Path(folder.name) / "창고와 가방.png"
        cls.standalone = Path(folder.name) / "단독 소지품.png"
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        render = """
        $ErrorActionPreference = 'Stop'
        Add-Type -AssemblyName System.Drawing
        $panel = [Drawing.Bitmap]::new(800, 460)
        $g = [Drawing.Graphics]::FromImage($panel)
        $g.Clear([Drawing.Color]::Black)
        $font = [Drawing.Font]::new('Malgun Gothic', 15)
        $small = [Drawing.Font]::new('Arial', 11, [Drawing.FontStyle]::Bold)
        function Draw-Panel($y, $x=180, $w=435, $name='밀가루') {
            $g.FillRectangle([Drawing.Brushes]::DarkSlateGray, $x, $y, $w, 1)
            $g.DrawString('재료', $font, [Drawing.Brushes]::Gray, ($x+20), ($y+14))
            $g.DrawString($name, $font, [Drawing.Brushes]::White, ($x+20), ($y+48))
        }
        function Draw-Icon($x, $y, $border=[Drawing.Brushes]::LightYellow, $art=[Drawing.Brushes]::CornflowerBlue, $w=80) {
            $g.FillRectangle($border, $x, $y, $w, 80)
            $g.FillRectangle([Drawing.Brushes]::Black, ($x+1), ($y+1), ($w-2), 78)
            $g.FillRectangle($art, ($x+17), ($y+18), 26, 31)
        }
        Draw-Panel 100
        Draw-Icon 95 109
        Draw-Icon 620 173
        # Same artwork behind an assistant-colored border and an unlit edge.
        Draw-Icon 95 220 ([Drawing.Brushes]::Red)
        Draw-Icon 95 310 ([Drawing.Brushes]::DimGray)
        Draw-Panel 320
        $panel.Save($env:LABEL, [Drawing.Imaging.ImageFormat]::Png)
        $g.Dispose()
        $panel.Dispose()

        $panel = [Drawing.Bitmap]::new(1920, 1080)
        $g = [Drawing.Graphics]::FromImage($panel)
        $g.Clear([Drawing.Color]::Black)
        $dim = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(155, 155, 130))
        $dark = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(16, 16, 16))
        Draw-Panel 100 191 435 '기본 앰풀'
        $panel.SetPixel(400, 100, [Drawing.Color]::Black)
        Draw-Icon 100 109 $dim
        Draw-Panel 311 185
        Draw-Icon 100 320 ([Drawing.Brushes]::LightYellow) $dark
        Draw-Panel 542 185
        Draw-Icon 100 551
        $g.FillRectangle([Drawing.Brushes]::Black, 100, 551, 1, 80)
        Draw-Panel 820 185 385 '타작 바구니'
        Draw-Panel 820 580 385 '밀가루'
        Draw-Icon 100 829
        # A bag with an 18th slot under the pointer, and a wide tooltip to its left.
        foreach ($x in 1001, 1010, 1019) {
            $g.FillRectangle([Drawing.Brushes]::White, $x, 487, 8, 8)
        }
        for ($i=0; $i -lt 17; $i++) {
            $x = 1014 + ($i % 10) * 84
            $y = 529 + [Math]::Floor($i / 10) * 84
            $g.FillRectangle([Drawing.Brushes]::Gray, $x, $y, 80, 80)
            $g.FillRectangle([Drawing.Brushes]::Black, ($x+1), ($y+1), 78, 78)
        }
        Draw-Panel 110 1047 550 '타작 바구니'
        Draw-Icon 1602 613
        $panel.Save($env:INVENTORY, [Drawing.Imaging.ImageFormat]::Png)
        $g.Dispose()
        $panel.Dispose()

        $panel = [Drawing.Bitmap]::new(1920, 1080)
        $g = [Drawing.Graphics]::FromImage($panel)
        $g.Clear([Drawing.Color]::Black)
        # Standalone top-left 12-column inventory (12 + 6 = 18 slots).
        foreach ($x in 63, 72, 81) {
            $g.FillRectangle([Drawing.Brushes]::White, $x, 141, 8, 8)
        }
        for ($i=0; $i -lt 18; $i++) {
            $x = 76 + ($i % 12) * 84
            $y = 183 + [Math]::Floor($i / 12) * 84
            $g.FillRectangle([Drawing.Brushes]::Gray, $x, $y, 80, 80)
            $g.FillRectangle([Drawing.Brushes]::Black, ($x+1), ($y+1), 78, 78)
        }
        # Slot (0,11) at (1000,183) highlighted with 2px thick top rule, 2px bright break and x5 badge.
        Draw-Icon 1000 183
        Draw-Panel 174 1085 435 '기본 앰풀'
        $g.FillRectangle([Drawing.Brushes]::DarkSlateGray, 1085, 175, 435, 1)
        $g.FillRectangle([Drawing.Brushes]::White, 1250, 174, 2, 2)
        $g.FillRectangle([Drawing.Brushes]::White, 1225, 224, 34, 26)
        $g.DrawString('x5', $small, [Drawing.Brushes]::Black, 1228, 228)
        # Wide 164x80 weapon slot with tooltip to its left.
        Draw-Panel 541 760 435 '밀가루'
        Draw-Icon 1200 550 ([Drawing.Brushes]::LightYellow) ([Drawing.Brushes]::CornflowerBlue) 164
        # Field-container style narrow tooltip (290px) over bright 3D background (bg~28, rule~115).
        $semiBg = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(28, 28, 28))
        $brightRule = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(115, 115, 115))
        $worldBg = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(85, 85, 85))
        $g.FillRectangle($worldBg, 60, 740, 520, 180)
        Draw-Icon 100 790
        $g.FillRectangle($semiBg, 185, 781, 290, 120)
        $g.FillRectangle($brightRule, 185, 781, 290, 1)
        $g.DrawString('재료', $font, [Drawing.Brushes]::Gray, 205, 795)
        $g.DrawString('밀가루', $font, [Drawing.Brushes]::White, 205, 829)
        $panel.Save($env:STANDALONE, [Drawing.Imaging.ImageFormat]::Png)
        $worldBg.Dispose()
        $brightRule.Dispose()
        $semiBg.Dispose()
        $dark.Dispose()
        $dim.Dispose()
        $small.Dispose()
        $g.Dispose()
        $font.Dispose()
        $panel.Dispose()
        """
        subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", render],
            env={**os.environ, "LABEL": str(cls.image), "INVENTORY": str(cls.inventory),
                 "STANDALONE": str(cls.standalone)},
            check=True, timeout=15,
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

    def test_visible_probe_uses_known_art_when_highlight_is_obscured(self):
        _, icon, _ = self.read()
        for y in (220, 310):
            with self.subTest(y=y):
                def check(art):
                    return self.worker.probe_slot((95, y, 80, 80), art, hwnd=None, point=(135, y+40),
                                                  path=self.image, qty_sig=self.worker.qty_sig)
                self.assertTrue(check(icon))
                self.assertFalse(check(bytes(75)))
                self.assertFalse(check(None))

    def test_wrong_slot_truncation_and_multiple_panels_abstain(self):
        self.assertIsNone(self.read((175, 130)))
        self.assertIsNone(self.read((140, 188), (96, 80, 650, 200)))
        self.assertIsNone(self.read(region=(65, 80, 512, 200)))
        self.assertIsNone(self.read(region=(65, 80, 687, 370)))

    def test_dim_outline_wider_gap_and_broken_rule(self):
        result = self.worker.read((0, 50, 720, 200), hwnd=None, point=(140, 149),
                                  path=self.inventory, retry=True)
        self.assertIsNotNone(result)
        lines, icon, slot = result
        self.assertEqual("".join(lines[0].split()), "기본앰풀")
        self.assertEqual(slot, (100, 109, 80, 80))
        self.assertEqual(len(icon), 75)

    def test_high_left_facing_bag_tooltip_needs_larger_retry_region(self):
        sample = Sample(0, (0, 0, 1920, 1080), (1642, 653))
        options = dict(hwnd=None, point=sample.point, path=self.inventory, bounds=sample.bounds)
        with patch.object(self.worker, "read_bag", True):
            self.assertIsNone(self.worker.read(capture_box(sample), **options))
            self.assertEqual(self.worker.last_reason, "panel")
            self.assertFalse(self.worker.bag_note)
            result = self.worker.read(capture_box(sample, retry=True), retry=True, **options)
        self.assertIsNotNone(result)
        lines, icon, slot = result
        self.assertEqual("".join(lines[0].split()), "타작바구니")
        self.assertEqual(slot, (1602, 613, 80, 80))
        self.assertEqual(len(icon), 75)
        self.assertEqual(self.worker.bag_note, "화면 가방 1/18칸 · 현재 칸")

    def test_comparison_panel_is_not_the_title_of_the_hovered_slot(self):
        result = self.worker.read((0, 780, 990, 200), hwnd=None, point=(140, 869),
                                  path=self.inventory)
        self.assertIsNotNone(result)
        self.assertEqual("".join(result[0][0].split()), "타작바구니")
        self.assertEqual(result[2], (100, 829, 80, 80))

    def test_low_contrast_art_allows_title_only(self):
        result = self.worker.read((0, 270, 720, 180), hwnd=None, point=(140, 360),
                                  path=self.inventory, retry=True)
        self.assertIsNotNone(result)
        lines, icon, slot = result
        self.assertTrue(lines[0].strip())
        self.assertIsNone(icon)
        self.assertEqual(slot, (100, 320, 80, 80))

    def test_retry_rejects_missing_edge_and_clipped_title_panel(self):
        for point, region, reason in (
            ((140, 591), (0, 500, 720, 200), "slot"),
            ((140, 360), (0, 270, 600, 180), "clipped"),
        ):
            with self.subTest(point=point):
                self.assertIsNone(self.worker.read(region, hwnd=None, point=point,
                                                   path=self.inventory, retry=True))
                self.assertEqual(self.worker.last_reason, reason)

    def test_standalone_bag_thick_broken_rule_badge_and_wide_slot(self):
        sample = Sample(0, (0, 0, 1920, 1080), (1040, 223))
        with patch.object(self.worker, "read_bag", True):
            result = self.worker.read(capture_box(sample), hwnd=None, point=sample.point,
                                      path=self.standalone, bounds=sample.bounds)
        self.assertIsNotNone(result)
        lines, icon, slot = result
        self.assertEqual("".join(lines[0].split()), "기본앰풀")
        self.assertEqual(slot, (1000, 183, 80, 80))
        self.assertEqual(len(icon), 75)
        self.assertEqual(self.worker.stack_qty, 5)
        self.assertEqual(self.worker.bag_note, "화면 가방 1/18칸 · 현재 칸")

        wide_sample = Sample(0, (0, 0, 1920, 1080), (1340, 590))
        wide_result = self.worker.read(capture_box(wide_sample), hwnd=None, point=wide_sample.point,
                                       path=self.standalone, bounds=wide_sample.bounds)
        self.assertIsNotNone(wide_result)
        wlines, wicon, wslot = wide_result
        self.assertEqual("".join(wlines[0].split()), "밀가루")
        self.assertIsNone(wicon)
        self.assertEqual(wslot, (1200, 550, 164, 80))
        self.assertTrue(self.worker.probe_slot(wslot, wicon, hwnd=None, point=wide_sample.point,
                                               path=self.standalone, qty_sig=self.worker.qty_sig))

        # Field-container narrow tooltip over bright semi-transparent 3D background + slot probe.
        field_sample = Sample(0, (0, 0, 1920, 1080), (140, 830))
        field_result = self.worker.read(capture_box(field_sample), hwnd=None, point=field_sample.point,
                                        path=self.standalone, bounds=field_sample.bounds)
        self.assertIsNotNone(field_result)
        flines, ficon, fslot = field_result
        self.assertEqual("".join(flines[0].split()), "밀가루")
        self.assertEqual(fslot, (100, 790, 80, 80))
        self.assertIsNotNone(self.worker.qty_sig)
        self.assertEqual(len(self.worker.qty_sig), 16)
        self.assertTrue(self.worker.probe_slot(fslot, ficon, hwnd=None, point=field_sample.point,
                                               path=self.standalone, qty_sig=self.worker.qty_sig))
        # Different item in same slot -> probe returns False.
        self.assertFalse(self.worker.probe_slot(fslot, bytes(75), hwnd=None, point=field_sample.point,
                                                path=self.standalone, qty_sig=self.worker.qty_sig))
        # Same icon, only bottom-right quantity changed -> probe returns False!
        changed_qty = tuple(v + (12 if i == 14 else 0) for i, v in enumerate(self.worker.qty_sig))
        self.assertFalse(self.worker.probe_slot(fslot, ficon, hwnd=None, point=field_sample.point,
                                                path=self.standalone, qty_sig=changed_qty))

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

    def test_probe_tolerates_red_flash_and_purple_sweep_but_rejects_other_items(self):
        # Structured 5x5 icon signature (values 0..63, RGB triples)
        base = []
        for r in range(5):
            for c in range(5):
                # Distinct diagonal/center armor silhouette
                v = 36 if (1 <= r <= 3 and 1 <= c <= 3) else 8
                if r == 2 and c == 2:
                    v = 50
                base.extend([v, max(4, v - 2), max(2, v - 5)])

        # Additive red hover-corner flash + mild overall tint (L1 >> 36, structure intact)
        red_flash = list(base)
        for i in range(0, 75, 3):
            red_flash[i] = min(63, red_flash[i] + 4)      # +R across slot
            red_flash[i + 1] = min(63, red_flash[i + 1] + 1)
        # Stronger red pulse on top-right & bottom-left cells
        for cell in (3, 4, 20, 21):
            red_flash[cell * 3] = min(63, red_flash[cell * 3] + 8)
        self.assertGreater(sum(abs(a - b) for a, b in zip(base, red_flash)), 90)
        self.assertTrue(hover_ocr._probe_icon_same(base, red_flash))

        # Purple epic sweeping glow (uniform mild +R/+B)
        purple_sweep = list(base)
        for i in range(0, 75, 3):
            purple_sweep[i] = min(63, purple_sweep[i] + 2)
            purple_sweep[i + 2] = min(63, purple_sweep[i + 2] + 3)
        self.assertGreater(sum(abs(a - b) for a, b in zip(base, purple_sweep)), 40)
        self.assertTrue(hover_ocr._probe_icon_same(base, purple_sweep))

        # Different item silhouette & flat black empty slot MUST be rejected!
        other = [50 - v if i % 3 == 1 else max(0, 45 - v) for i, v in enumerate(base)]
        self.assertFalse(hover_ocr._probe_icon_same(base, other))
        self.assertFalse(hover_ocr._probe_icon_same(base, [0] * 75))

    def test_compact_ps_script_stays_well_below_win32_command_limit(self):
        from win_ocr import _compact_ps_script

        compact = _compact_ps_script(hover_ocr._SCRIPT)
        self.assertLess(len(compact), 25000)
        self.assertIn("Read-Hover", compact)
        self.assertIn("Read-SlotProbe", compact)


if __name__ == "__main__":
    unittest.main()
