"""Synthetic slot scans and an isolated, in-memory store. No screenshots required."""

from dataclasses import replace
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from grid import Slot
import slot_scan as scan
from store import Store


def cell(index, *, pos=None, qty=1, empty=False, marker="", number=None):
    """A deterministic 75-value colour key, well separated from other indices."""
    row, col = divmod(index if pos is None else pos, 10)
    key = bytes([index % 8 * 8, index // 8 * 4, 0]) * 25
    count = None if empty or marker else qty
    slot = Slot(col * 84, row * 84, 80, row, col, count, empty, False, marker,
                count if number is None else number)
    return scan.Cell(slot, b"" if empty else key)


def tint(key, amount):
    return bytes([amount]) + key[1:]


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.upper = [cell(i) for i in range(90)]
        self.lower = [cell(i, pos=i - 30, empty=i >= 93) for i in range(30, 114)]

    def test_overlap_of_sixty_including_one_hover(self):
        # The same highlighted item is a little brighter in the lower view.
        selected = self.lower[23]
        self.lower[23] = replace(selected, key=bytes(c + 1 for c in selected.key))
        merged, overlap = scan.merge(self.upper, self.lower)
        self.assertEqual(overlap, 60)
        self.assertEqual(len(merged), 114)
        self.assertEqual([c.key for c in merged if not c.slot.empty],
                         [cell(i).key for i in range(93)])
        self.assertEqual(sum(c.slot.empty for c in merged), 21)
        self.assertEqual((len(self.upper), len(self.lower)), (90, 84))

    def test_ambiguous_or_insufficient_overlap(self):
        repeated = [cell(i % 10, pos=i) for i in range(40)]
        few_distinct = [cell(i % 5, pos=i) for i in range(20)]
        empty = [cell(i, empty=True) for i in range(20)]
        for upper, lower in (
            (repeated, repeated),  # multiple possible row offsets
            (few_distinct, few_distinct),  # no six distinct anchors
            (empty, empty),
            (self.upper, self.upper[-10:]),
            (self.upper[:-1], self.lower),
            ([], self.lower),
            (self.upper, []),
        ):
            with self.subTest(lengths=(len(upper), len(lower))):
                with self.assertRaises(ValueError):
                    scan.merge(upper, lower)

    def test_changed_inventory_or_count(self):
        original = self.lower[5]
        for changed in (
            replace(original, slot=replace(original.slot, qty=2, number=2)),
            cell(120, pos=5),  # a new icon with the same quantity
            cell(35, pos=5, empty=True),
            cell(35, pos=5, marker="capacity", number=1),
        ):
            with self.subTest(slot=changed.slot), self.assertRaises(ValueError):
                scan.merge(self.upper, self.lower[:5] + [changed] + self.lower[6:])
        self.upper[35] = cell(35, marker="counter", number=9)
        self.lower[5] = cell(35, pos=5, marker="counter", number=8)
        with self.assertRaises(ValueError):
            scan.merge(self.upper, self.lower)

    def test_multiple_hover_differences_rejected(self):
        for i in (1, 2):
            self.lower[i] = replace(self.lower[i], key=bytes(c + 1 for c in self.lower[i].key))
        with self.assertRaises(ValueError):
            scan.merge(self.upper, self.lower)


class ViewportTests(unittest.TestCase):
    def test_empty_and_marked_slots(self):
        rgb = bytes([40, 80, 120]) * (164 * 80)
        slots = [cell(0, empty=True).slot, cell(1, marker="capacity", number=5).slot]
        with patch.object(scan, "scan_bag", return_value=slots) as detector:
            blank, occupied = scan.viewport(rgb, 164, 80, "bag")
        detector.assert_called_once_with(rgb, 164, 80)
        self.assertEqual((blank.key, blank.image), (b"", b""))
        self.assertEqual(occupied.key, bytes([10, 20, 30]) * 25)
        self.assertEqual(occupied.image, b"P6\n80 80\n255\n" + bytes([40, 80, 120]) * 6400)
        self.assertIsNone(occupied.slot.qty)
        self.assertEqual(occupied.slot.number, 5)

    def test_missing_or_obstructed_grid_is_rejected(self):
        slots = [cell(0).slot, replace(cell(1).slot, blocked=True)]
        for detected in ([], slots):
            with patch.object(scan, "scan_grid", return_value=detected):
                with self.assertRaises(ValueError):
                    scan.viewport(bytes(164 * 80 * 3), 164, 80, "stash")

    def test_group_totals_preserve_unknowns(self):
        cells = [
            cell(0, qty=4), cell(1, qty=3), cell(0, qty=10), cell(2, empty=True),
            cell(1, qty=None), cell(3, marker="counter", number=25),
            cell(4, marker="capacity", number=6),
        ]
        groups = scan.group_icons(cells)
        self.assertEqual([len(g.cells) for g in groups], [2, 2, 1, 1])
        self.assertEqual([g.total for g in groups], [14, None, None, None])
        self.assertEqual(scan.group_icons([cell(0, empty=True)]), [])

    def test_equally_close_icons_stay_separate(self):
        base = cell(0)
        left, right, middle = [replace(base, key=tint(base.key, i)) for i in (0, 40, 20)]
        groups = scan.group_icons([left, right, middle])
        self.assertEqual(len(groups), 3)
        icons = {left.key: "fruit", right.key: "leaf"}
        self.assertIsNone(scan.suggestion(groups[2], icons))
        self.assertEqual(scan.suggestion(groups[0], icons), "fruit")
        icons[right.key] = "fruit"
        self.assertEqual(scan.suggestion(groups[2], icons), "fruit")


class SuggestionTests(unittest.TestCase):
    def test_remember_confirms_local_ids_without_touching_stock(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.execute("INSERT INTO stock(id,place,qty) VALUES ('fruit','stash',9)")
            store.set("untouched", "yes")
        key, far = cell(0).key, cell(12).key
        scan.remember(store, [(key, "fruit"), (far, "egg")])
        nearby = tint(key, 10)
        scan.remember(store, [(nearby, "leaf")])
        decoded = scan.decode_icons(store.get(scan.ICONS))
        self.assertEqual(decoded, {nearby: "leaf", far: "egg"})
        self.assertEqual(scan.suggestion(scan.Group([cell(0)]), decoded), "leaf")
        self.assertEqual(store.get("untouched"), "yes")
        self.assertEqual([tuple(r) for r in store.db.execute("SELECT id,place,qty FROM stock")],
                         [("fruit", "stash", 9)])
        self.assertFalse(store.db.in_transaction)

    def test_corrupt_or_oversized_mappings_are_ignored(self):
        invalid = [
            None, "{", "[]", json.dumps({"zz" * 75: "fruit"}),
            json.dumps({"aa": "fruit"}), json.dumps({"aa" * 75: 123}),
            json.dumps({f"{i:0150x}": "fruit" for i in range(5001)}),
        ]
        for data in invalid:
            self.assertEqual(scan.decode_icons(data), {})

    def test_icon_limit_does_not_replace_previous_confirmations(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        original = json.dumps({f"{i:0150x}": "fruit" for i in range(5000)})
        with store.db:
            store.set(scan.ICONS, original)
        with self.assertRaises(ValueError):
            scan.remember(store, [(bytes([50]) * 75, "leaf")])
        self.assertEqual(store.get(scan.ICONS), original)


class PngLimitsTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "frame.png"

    @staticmethod
    def header(w, h):
        # Only the reader's header and resource guards are under test here.
        return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", w, h)

    def test_bad_headers_and_dimensions(self):
        for data in (b"", b"?" * 24, self.header(1, 1)[:23], self.header(0, 10),
                     self.header(10, 0), self.header(1, 8193), self.header(8193, 1),
                     self.header(4096, 2160)):
            with self.subTest(data=data):
                self.path.write_bytes(data)
                with self.assertRaises(ValueError):
                    scan.png_bytes(self.path)

    def test_file_size_limit_with_bounded_read(self):
        data = self.header(3840, 2160) + bytes(40)
        with patch.object(scan, "MAX_BYTES", len(data)):
            self.path.write_bytes(data)
            self.assertEqual(scan.png_bytes(self.path), data)
            self.path.write_bytes(data + b"x")
            with self.assertRaises(ValueError):
                scan.png_bytes(self.path)


if __name__ == "__main__":
    unittest.main()
