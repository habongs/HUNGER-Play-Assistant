"""Synthetic geometry only. No game images, user database or OCR engine needed."""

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

    def test_non_inventory_or_bad_input(self):
        self.stash(rows=1)
        self.assertEqual(self.scan(), [])
        self.assertEqual(scan_grid(b"", 1920, 1080), [])
        self.assertEqual(scan_bag(b"", 1920, 1080), [])
        self.assertEqual(scan_grid(bytes(80 * 80 * 3), 80, 80), [])
        self.assertEqual(scan_bag(bytes(80 * 80 * 3), 80, 80), [])


if __name__ == "__main__":
    unittest.main()
