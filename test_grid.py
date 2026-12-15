"""Synthetic geometry only. No game images, user database or OCR engine needed."""

from dataclasses import replace
import unittest

from grid import scan_bag, scan_grid


class GridTests(unittest.TestCase):
    width = 1860
    height = 800

    def setUp(self):
        self.rgb = bytearray(self.width * self.height * 3)

    def fill(self, x, y, w, h, value=80):
        self.assertTrue(x >= 0 and y >= 0 and x + w <= self.width and y + h <= self.height)
        for row in range(y, y + h):
            base = (row * self.width + x) * 3
            self.rgb[base:base + 3 * w] = bytes([value]) * (3 * w)

    def frame(self, x, y):
        self.fill(x, y, 80, 80)
        self.fill(x + 1, y + 1, 78, 78, 10)

    def stash(self, rows=4, columns=10):
        for row in range(rows):
            for col in range(columns):
                self.frame(30 + col * 84, 155 + row * 84)

    def scan(self, func=scan_grid):
        return func(bytes(self.rgb), self.width, self.height)

    def one(self, x, y):
        # Synthetic stroke with a short horizontal foot.
        self.fill(x + 70, y + 62, 2, 9, 145)
        self.fill(x + 68, y + 70, 4, 1, 145)

    def seven(self, x, y):
        self.fill(x + 66, y + 62, 7, 1, 145)
        for i in range(9):
            self.fill(x + 71 - 5 * i // 8, y + 63 + i, 2, 1, 145)

    def eight(self, x, y, width):
        for v in (58, 64, 70):
            self.fill(x + 67, y + v, width - 2, 1, 145)
        for u in (66, 66 + width - 1):
            for v in (59, 65):
                self.fill(x + u, y + v, 1, 5, 145)
        self.fill(x + 67, y + 63, 2, 2, 145)
        self.fill(x + 67, y + 65, 2, 1, 145)

    def narrow_nine(self, x, y):
        for v in (62, 68):
            self.fill(x + 66, y + v, 5, 1, 145)
        for u in (65, 70):
            self.fill(x + u, y + 63, 2, 5, 145)
        for i in range(6):
            self.fill(x + 69 - i, y + 69 + i, 2, 1, 145)

    def test_offset_occlusion_and_last_short_row(self):
        self.stash()
        for x in range(30, 870, 84):
            self.fill(x, 130, 80, 21)  # clipped row
        for col in range(4):
            self.frame(30 + col * 84, 155 + 4 * 84)
        self.fill(30 + 84, 155 + 84, 80, 80, 0)  # occluded slot
        self.fill(58, 178, 16, 16)
        slots = self.scan()
        self.assertEqual(len(slots), 44)
        self.assertEqual((slots[0].x, slots[0].y, slots[0].size), (30, 155, 80))
        self.assertFalse(slots[0].empty)
        self.assertIsNone(slots[0].qty)
        self.assertTrue(slots[11].blocked)
        self.assertFalse(slots[11].empty)
        self.assertEqual((slots[-1].row, slots[-1].col), (4, 3))
        self.assertEqual(sum(s.empty for s in slots), 42)

    def test_stack_counter_and_capacity(self):
        self.stash()
        for col in range(5):
            x, y = 30 + col * 84, 155
            self.fill(x + 25, y + 20, 25, 25)
            self.one(x, y)
            if col == 1:
                self.one(x - 7, y)
            elif col == 2:
                for u in (46, 50):
                    for v in (61, 65):
                        self.fill(x + u, y + v, 3, 3, 210)
            elif col == 3:
                self.fill(x + 42, y + 62, 10, 5, 210)
            elif col == 4:
                self.fill(x + 56, y + 62, 8, 7, 145)  # unknown tens digit
        slots = self.scan()
        self.assertEqual([s.qty for s in slots[:5]], [1, 11, None, None, None])
        self.assertEqual([s.marker for s in slots[:5]], ["", "", "capacity", "counter", ""])
        self.assertEqual([s.number for s in slots[:5]], [1, 11, 1, 1, None])

    def test_bag_heading_and_holes(self):
        x, y = 938, 415
        for row, count in ((-2, 8), (0, 10), (1, 7)):
            for col in range(count):
                self.frame(x + 84 * col, y + 84 * row)
        self.assertEqual(self.scan(scan_bag), [])
        for u in (-13, -4, 5):
            self.fill(x + u, y - 42, 8, 8, 210)
        self.fill(x + 168, y, 80, 80, 0)
        self.fill(x + 25, y + 25, 16, 16)
        self.one(x, y)
        slots = self.scan(scan_bag)
        self.assertEqual(len(slots), 17)
        self.assertEqual((slots[0].x, slots[0].y, slots[0].qty), (x, y, 1))
        self.assertTrue(slots[2].blocked)
        self.assertEqual(sum(s.empty for s in slots), 15)
        self.assertEqual(self.scan(), [])

    def test_small_stack_digits_and_marked_capacity(self):
        self.stash()
        x, y = 30, 155
        for i in range(5):
            self.fill(x + i * 84 + 25, y + 25, 16, 16)
        self.seven(x, y)
        self.eight(x + 84, y, 7)
        self.eight(x + 168, y, 8)
        for u in (46, 50):
            for v in (61, 65):
                self.fill(x + 168 + u, y + v, 3, 3, 210)
        self.fill(x + 252 + 66, y + 62, 7, 10, 145)  # Same bounds as 7, too much ink.
        self.narrow_nine(x + 336, y)
        self.fill(x + 336 + 42, y + 62, 10, 5, 210)
        slots = self.scan()
        self.assertEqual([s.number for s in slots[:5]], [7, 8, 8, None, 9])
        self.assertEqual([s.qty for s in slots[:5]], [7, 8, None, None, None])
        self.assertEqual(slots[2].marker, "capacity")
        self.assertEqual(slots[4].marker, "counter")

    def test_occupied_bag_crop_preserves_counter_and_local_positions(self):
        x, y = 986, 398
        for u in (-13, -4, 5):
            self.fill(x + u, y - 42, 8, 8, 210)
        for row, count in ((0, 10), (1, 8)):
            for col in range(count):
                self.frame(x + 84 * col, y + 84 * row)
        self.fill(x + 25, y + 25, 16, 16)
        self.fill(x + 43, y + 60, 9, 9, 210)
        self.one(x - 8, y)
        self.seven(x, y)
        slots = self.scan(scan_bag)
        self.assertEqual((len(slots), sum(s.empty for s in slots)), (18, 17))
        self.assertEqual((slots[0].marker, slots[0].number, slots[0].qty), ("counter", 17, None))

        left, top = self.width * 47 // 100 - 16, self.height * 45 // 100 - 48
        bottom = min(self.height, self.height * 57 // 100 + 4 * 84 + 2)
        crop = b"".join(self.rgb[(row * self.width + left) * 3:(row + 1) * self.width * 3]
                        for row in range(top, bottom))
        args = crop, self.width - left, bottom - top
        found = scan_bag(*args, offset=(left, top), full_size=(self.width, self.height))
        self.assertEqual(found, [replace(s, x=s.x - left, y=s.y - top) for s in slots])
        self.assertEqual(scan_bag(*args), [])
        self.assertEqual(scan_bag(*args, offset=(left + 1, top), full_size=(self.width, self.height)), [])

    def test_standalone_top_left_twelve_column_bag(self):
        x, y = 76, 183
        for u in (-13, -4, 5):
            self.fill(x + u, y - 42, 8, 8, 210)
        for row, count in ((0, 12), (1, 6)):
            for col in range(count):
                self.frame(x + 84 * col, y + 84 * row)
        self.fill(x + 25, y + 25, 16, 16)
        self.fill(x + 43, y + 60, 9, 9, 210)
        self.one(x - 8, y)
        self.seven(x, y)
        slots = self.scan(scan_bag)
        self.assertEqual((len(slots), sum(s.empty for s in slots)), (18, 17))
        self.assertEqual((slots[0].x, slots[0].y, slots[0].marker, slots[0].number), (x, y, "counter", 17))
        self.assertEqual((slots[11].row, slots[11].col), (0, 11))
        self.assertEqual((slots[12].row, slots[12].col), (1, 0))

        left = max(0, self.width * 2 // 100 - 16)
        top = max(0, self.height * 12 // 100 - 48)
        right = min(self.width, self.width * 10 // 100 + 12 * 84 + 2)
        bottom = min(self.height, self.height * 26 // 100 + 4 * 84 + 2)
        crop = b"".join(self.rgb[(row * self.width + left) * 3:(row * self.width + right) * 3]
                        for row in range(top, bottom))
        found = scan_bag(crop, right - left, bottom - top,
                         offset=(left, top), full_size=(self.width, self.height))
        self.assertEqual(found, [replace(s, x=s.x - left, y=s.y - top) for s in slots])

    def test_bright_3d_background_standalone_and_field_bag(self):
        # Simulate semi-transparent raid / field container background (G=75 outside slots).
        self.fill(0, 0, self.width, self.height, 75)
        x, y = 76, 183
        for u in (-13, -4, 5):
            self.fill(x + u, y - 42, 8, 8, 225)
        for row, count in ((0, 12), (1, 6)):
            for col in range(count):
                sx, sy = x + 84 * col, y + 84 * row
                self.fill(sx, sy, 80, 80, 72)
                self.fill(sx + 1, sy + 1, 78, 78, 12)
        self.fill(x + 25, y + 25, 18, 18, 130)
        slots = self.scan(scan_bag)
        self.assertEqual(len(slots), 18)
        self.assertEqual(sum(s.blocked for s in slots), 0)
        self.assertEqual(sum(not s.empty for s in slots), 1)

    def test_field_container_highlighted_slot_and_tooltip_occluded_bag(self):
        # Simulate field container split screen (1919x1079) where bag starts at x=837 (~43.6%),
        # slot (0,0) is bright-highlighted, and a tooltip covers cols 1..6 while row 1 bottom peeks out.
        w, h = 1919, 1079
        rgb = bytearray([68] * (w * h * 3))

        def paint(px, py, rw, rh, val):
            for row in range(py, py + rh):
                s = (row * w + px) * 3
                rgb[s:s + 3 * rw] = bytes([val]) * (3 * rw)

        x0, y0 = 837, 548
        for u in (-13, -4, 5):
            paint(x0 + u, y0 - 42, 8, 8, 225)
        for r, count in ((0, 10), (1, 8)):
            for c in range(count):
                sx, sy = x0 + c * 84, y0 + r * 84
                paint(sx, sy, 80, 80, 70)
                paint(sx + 1, sy + 1, 78, 78, 12)
        # Highlight slot (0,0) with bright border + inner glow + art.
        paint(x0, y0, 80, 80, 240)
        paint(x0 + 2, y0 + 2, 76, 76, 110)
        paint(x0 + 5, y0 + 5, 70, 70, 18)
        paint(x0 + 24, y0 + 22, 26, 26, 150)
        # Dark tooltip occluding cols 1..6 of row 0 and top 58px of row 1 (leaving bottom borders peeking out).
        paint(x0 + 85, y0 - 9, 496, 150, 9)

        slots = scan_bag(bytes(rgb), w, h)
        self.assertEqual(len(slots), 18)
        self.assertFalse(slots[0].blocked)
        self.assertFalse(slots[0].empty)
        occ = [s for s in slots if s.occluded]
        self.assertEqual(len(occ), 12)
        # Occluded slots must NEVER be marked empty or stock 0.
        self.assertTrue(all(s.blocked and not s.empty and s.qty is None for s in occ))
        self.assertEqual(sum(s.empty for s in slots), 5)

    def test_non_inventory_or_bad_input(self):
        self.stash(rows=1)
        self.assertEqual(self.scan(), [])
        self.assertEqual(scan_grid(b"", 1920, 1080), [])
        self.assertEqual(scan_bag(b"", 1920, 1080), [])
        self.assertEqual(scan_grid(bytes(80 * 80 * 3), 80, 80), [])
        self.assertEqual(scan_bag(bytes(80 * 80 * 3), 80, 80), [])


if __name__ == "__main__":
    unittest.main()
