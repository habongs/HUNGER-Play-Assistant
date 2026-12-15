"""Layout and native window tests using a synthetic slot away from the desktop."""

import ctypes
from ctypes import wintypes
import sys
import tkinter as tk
from types import SimpleNamespace
import unittest

from hover_border import Border, _card_position


class CardPlacementTests(unittest.TestCase):
    def test_card_stays_inside_client_and_clear_of_corner_slots(self):
        bounds = (-1920, -450, 1920, 1080)
        for x in (-1920, -1450, -80):
            for y in (-450, -300, 550):
                with self.subTest(x=x, y=y):
                    a, b = _card_position((x, y, 80, 80), bounds, (340, 96))
                    self.assertTrue(-1920 <= a <= -340)
                    self.assertTrue(-450 <= b <= 630 - 96)
                    self.assertTrue(a + 340 <= x or x + 80 <= a or b + 96 <= y or y + 80 <= b)
                    if y > -450:
                        self.assertLessEqual(b + 96, y - 18)

    def test_no_space_for_label_keeps_only_the_border(self):
        self.assertIsNone(_card_position((0, 0, 80, 80), (0, 0, 320, 110), (300, 72)))
        self.assertIsNone(_card_position((0, 0, 80, 80), (0, 0, 320, 240), (400, 72)))


@unittest.skipUnless(sys.platform == "win32", "Windows overlay")
class BorderWindowTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.border = Border(self.root)
        self.addCleanup(self.border.destroy)
        self.user = self.border.api
        self.user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.user.GetLayeredWindowAttributes.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.COLORREF), ctypes.POINTER(wintypes.BYTE),
            ctypes.POINTER(wintypes.DWORD),
        ]
        self.user.IsWindowVisible.argtypes = [wintypes.HWND]
        self.hwnd = self.user.GetAncestor(self.border.win.winfo_id(), 2)
        self.hint = SimpleNamespace(title="밀가루 · 퀘스트 필요", color="#18f989",
                                    detail="창고 4개 · 가방 2개\n퀘스트 부족 1개")
        self.bounds = (-22000, -22000, 1920, 1080)

    def assert_painted(self, canvas, a, b):
        # Read only our offscreen Tk child's drawing surface. COLORREF is BGR.
        u = self.user
        u.GetDC.argtypes = [wintypes.HWND]
        u.GetDC.restype = wintypes.HDC
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        gdi = ctypes.WinDLL("gdi32")
        gdi.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        gdi.GetPixel.restype = wintypes.COLORREF
        child = canvas.winfo_id()
        dc = u.GetDC(child)
        self.assertTrue(dc)
        try:
            self.assertEqual(gdi.GetPixel(dc, a, b + 20), 0x89f918)
            # The four outer edge samples and the 4 px inner samples must see
            # the game through the transparent key, even on the quantity side.
            for offset in (0, 4, 75, 79):
                self.assertEqual(gdi.GetPixel(dc, a - 2 + offset, b + 20), 0xff00ff)
                self.assertEqual(gdi.GetPixel(dc, a + 20, b - 2 + offset), 0xff00ff)
            self.assertEqual(gdi.GetPixel(dc, a - 2 + 75, b - 2 + 75), 0xff00ff)
            self.assertEqual(gdi.GetPixel(dc, a + 40, b + 20), 0xff00ff)
            x, y, _, _ = canvas.bbox("card")
            self.assertEqual(gdi.GetPixel(dc, x + 3, y + 10), 0x89f918)
        finally:
            u.ReleaseDC(child, dc)

    def test_click_through_styles_negative_coordinates_and_hide(self):
        self.assertFalse(self.user.IsWindowVisible(self.hwnd))
        for x, y in [(-22000, -22000), (-20160, -21000)]:
            self.border.show((x, y, 80, 80), self.hint, self.bounds)
            self.root.update()
            self.assertTrue(self.user.IsWindowVisible(self.hwnd))
            styles = self.user.GetWindowLongW(self.hwnd, -20)
            for flag in (0x08000000, 0x80000, 0x20, 0x80, 0x8):
                self.assertTrue(styles & flag)
            key, flags = wintypes.COLORREF(), wintypes.DWORD()
            self.assertTrue(self.user.GetLayeredWindowAttributes(
                self.hwnd, ctypes.byref(key), None, ctypes.byref(flags)
            ))
            self.assertTrue(flags.value & 1)  # LWA_COLORKEY
            self.assertEqual(key.value, 0xff00ff)
            rect = wintypes.RECT()
            self.assertTrue(self.user.GetWindowRect(self.hwnd, ctypes.byref(rect)))
            canvas = self.border.canvas
            self.assertTrue(canvas.winfo_ismapped() and canvas.winfo_viewable())
            self.assertEqual(canvas.winfo_width(), rect.right - rect.left)
            self.assertEqual(canvas.winfo_height(), rect.bottom - rect.top)
            a, b, _, _ = map(int, canvas.coords("slot"))
            self.assertEqual((a + rect.left - 2, b + rect.top - 2), (x, y))
            self.assertEqual(canvas.itemcget("slot", "outline"), self.hint.color)
            self.assertTrue(canvas.find_withtag("card"))
            self.assert_painted(canvas, a, b)
            self.border.hide()
            self.assertFalse(self.user.IsWindowVisible(self.hwnd))
            self.assertFalse(canvas.winfo_viewable())

    def test_invalid_slot_replaces_previous_result_with_hidden_window(self):
        self.border.show((-22000, -22000, 80, 80), self.hint, self.bounds)
        self.assertTrue(self.user.IsWindowVisible(self.hwnd))
        self.border.show((-22001, -22000, 80, 80), self.hint, self.bounds)
        self.assertFalse(self.user.IsWindowVisible(self.hwnd))

    def test_native_hit_testing_reaches_window_beneath_slot_stroke_and_card(self):
        # No input is generated. Query only points on a second test window.
        under = tk.Toplevel(self.root)
        under.withdraw()
        under.overrideredirect(True)
        under.update_idletasks()
        u = self.user
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.WindowFromPoint.restype = wintypes.HWND
        hwnd = u.GetAncestor(under.winfo_id(), 2)
        x, y = self.bounds[:2]
        self.assertTrue(u.SetWindowPos(hwnd, -1, x, y, 400, 250, 0x10 | 0x40))
        self.border.show((x, y, 80, 80), self.hint, self.bounds)
        self.root.update()
        for dx, dy in [(40, 40), (1, 40), (25, 115)]:
            point = wintypes.POINT(x + dx, y + dy)
            self.assertEqual(u.GetAncestor(u.WindowFromPoint(point), 2), hwnd)


if __name__ == "__main__":
    unittest.main()
