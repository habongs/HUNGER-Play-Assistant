"""Synthetic hover colours and test catalog. No connection to the live application."""

import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from slot_scan import decode_icons
from store import Store
from tooltip_icons import identify, learn, same_art, TOOLTIPS


class HoverMatches(unittest.TestCase):
    def setUp(self):
        self.base = bytes([8, 18, 10, 25, 20, 19, 6, 2, 1, 5, 28, 23, 14, 3, 5] * 5)
        self.hover = bytes(v + [4, 2, 2][i % 3] + (i % 5 == 0) for i, v in enumerate(self.base))
        self.group = SimpleNamespace(key=self.base)
        self.active = {"wheat", "oats"}

    def test_tint_adjustment_and_texture_rejection(self):
        self.assertTrue(same_art(self.hover, self.base))
        self.assertFalse(same_art(self.hover, self.base[::-1]))
        self.assertFalse(same_art(self.base, self.hover))
        self.assertEqual(identify([self.group], self.active, {}, {self.hover: "wheat"}, {}),
                         ({0: "wheat"}, {0: "툴팁"}))

    def test_conflicts_and_inactive_ids_stay_unassigned(self):
        hover = {self.hover: "wheat"}
        refs = {self.base: "oats"}
        self.assertEqual(identify([self.group], self.active, {}, hover, refs), ({}, {}))
        self.assertEqual(identify([self.group], self.active, refs, hover, {}), ({0: "oats"}, {0: "확인"}))
        self.assertEqual(identify([self.group], {"rye"}, {}, hover, refs), ({}, {}))
        self.assertEqual(identify([self.group] * 2, self.active, {}, hover, {}), ({}, {}))

    def test_competing_observations_do_not_replace_earlier_ids(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / "input.json"
        path.write_text(json.dumps({"items": [{"id": key, "en": key, "ko": key} for key in self.active]}))
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        store.import_items(path)
        self.assertEqual(learn(store, [(self.hover, ["wheat x10"])]), 1)
        self.assertEqual(learn(store, [(self.hover, ["oats"])]), 0)
        self.assertEqual(learn(store, [(self.hover, ["wheat"])]), 0)
        records = decode_icons(store.get(TOOLTIPS))
        self.assertEqual(identify([self.group], self.active, {}, records, {self.base: "oats"}), ({}, {}))
        self.assertEqual(learn(store, [(self.base, ["oatz"]), (self.base, [""]), (self.base, ["oats", "wheat"])]), 0)
        self.assertEqual(records, decode_icons(store.get(TOOLTIPS)))
        self.assertIsNone(store.count("wheat", "stash"))
