"""Synthetic right-side crops. No desktop, saved game images or database."""

import unittest

from bag_preview import preview
from grid import PITCH, scan_bag
from slot_scan import signature


class BagPreviewTests(unittest.TestCase):
    width, height = 1000, 390
    offset = (900, 430)
    full_size = (1913, 1078)
    x, y = 114, 99
    bag = (1014, 529, 80, 80)
    stash = (131, 717, 80, 80)

    def fill(self, x, y, w, h, level):
        for row in range(y, y + h):
            start = (row * self.width + x) * 3
            self.rgb[start:start + 3 * w] = bytes([level]) * (3 * w)

    def setUp(self):
        self.rgb = bytearray(self.width * self.height * 3)
        for u in (-13, -4, 5):
            self.fill(self.x + u, self.y - 42, 8, 8, 210)
        for i in range(18):
            x, y = self.x + (i % 10) * PITCH, self.y + (i // 10) * PITCH
            self.fill(x, y, 80, 80, 80)
            self.fill(x + 1, y + 1, 78, 78, 10)
        self.fill(self.x + 25, self.y + 20, 25, 25, 100)
        cells = scan_bag(self.rgb, self.width, self.height, offset=self.offset, full_size=self.full_size)
        self.icon = signature(self.rgb, self.width, cells[0])

    def read(self, icon, slot=stash):
        return preview(bytes(self.rgb), self.width, self.height, self.offset, self.full_size, icon, slot)

    def one(self, x):
        self.fill(x + 70, self.y + 62, 2, 9, 145)
        self.fill(x + 68, self.y + 70, 4, 1, 145)

    def test_occupied_crop_with_item_in_stash(self):
        for icon in (None, b"", bytes(75), self.icon[::-1]):
            self.assertEqual(self.read(icon), "화면 가방 1/18칸")
        self.assertEqual(self.read(self.icon), "화면 가방 1/18칸 · 같은 그림 추정 1칸")
        self.fill(self.x + PITCH + 25, self.y + 20, 25, 25, 100)
        brighter = bytes(v + 2 for v in self.icon)
        self.assertEqual(self.read(brighter), "화면 가방 2/18칸 · 같은 그림 추정 2칸")
        self.fill(self.x + PITCH + 1, self.y + 1, 78, 78, 14)
        self.fill(self.x + PITCH + 25, self.y + 20, 25, 25, 104)
        self.assertEqual(self.read(brighter), "화면 가방 2/18칸")

    def test_current_bag_slot_and_special_markers(self):
        self.one(self.x)
        self.assertEqual(self.read(self.icon, self.bag), "화면 가방 1/18칸 · 현재 칸 1개")
        self.assertNotIn("1개", self.read(None, self.bag))
        self.assertNotIn("1개", self.read(self.icon[::-1], self.bag))
        for u in (46, 50):
            for v in (61, 65):
                self.fill(self.x + u, self.y + v, 3, 3, 210)
        self.assertEqual(self.read(self.icon, self.bag), "화면 가방 1/18칸 · 현재 칸 용량 1")
        self.fill(self.x + 40, self.y + 60, 12, 10, 210)
        self.assertEqual(self.read(self.icon, self.bag), "화면 가방 1/18칸 · 현재 칸 기호 1")
        self.fill(self.x + 52, self.y + 58, 24, 19, 10)
        self.one(self.x - 8)
        self.fill(self.x + 66, self.y + 62, 7, 2, 145)
        for row in range(8):
            self.fill(self.x + 71 - row // 2, self.y + 64 + row, 2 if row < 4 else 1, 1, 145)
        self.assertEqual(self.read(self.icon, self.bag), "화면 가방 1/18칸 · 현재 칸 기호 17")

    def test_header_occlusion_and_empty(self):
        self.fill(self.x + 1, self.y + 1, 78, 78, 10)
        self.assertEqual(self.read(self.icon), "화면 가방 0/18칸")
        self.fill(self.x + 25, self.y + 20, 25, 25, 100)
        self.fill(self.x + PITCH, self.y, 80, 80, 0)
        self.assertEqual(self.read(self.icon), "")
        self.assertEqual(self.read(self.icon, self.bag), "화면 가방 · 일부 가림 · 현재 칸")
        self.one(self.x)
        self.assertEqual(self.read(self.icon, self.bag), "화면 가방 · 일부 가림 · 현재 칸 1개")
        self.fill(self.x - 13, self.y - 42, 26, 8, 0)
        self.assertEqual(self.read(self.icon, self.bag), "")

    def test_standalone_top_left_bag_preview(self):
        w, h = 1180, 537
        offset = (22, 81)
        full_size = (1920, 1080)
        rgb = bytearray(w * h * 3)

        def paint(x, y, rw, rh, level):
            for row in range(y, y + rh):
                s = (row * w + x) * 3
                rgb[s:s + 3 * rw] = bytes([level]) * (3 * rw)

        sx, sy = 76 - offset[0], 183 - offset[1]
        for u in (-13, -4, 5):
            paint(sx + u, sy - 42, 8, 8, 210)
        for i in range(18):
            cx, cy = sx + (i % 12) * PITCH, sy + (i // 12) * PITCH
            paint(cx, cy, 80, 80, 80)
            paint(cx + 1, cy + 1, 78, 78, 10)
        paint(sx + 25, sy + 20, 25, 25, 100)
        cells = scan_bag(rgb, w, h, offset=offset, full_size=full_size)
        self.assertEqual(len(cells), 18)
        icon = signature(rgb, w, cells[0])
        self.assertEqual(
            preview(bytes(rgb), w, h, offset, full_size, icon, (76, 183, 80, 80)),
            "화면 가방 1/18칸 · 현재 칸",
        )
        # Wide slot outside ordinary bag still summarizes the standalone bag cleanly.
        self.assertEqual(
            preview(bytes(rgb), w, h, offset, full_size, None, (1300, 700, 164, 80)),
            "화면 가방 1/18칸",
        )
