"""Stock updates must preserve every unobserved ID and all personal settings."""
from pathlib import Path
import tempfile
import unittest

import inventory
from store import Store


class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db.sqlite3"
        self.s = s = Store(self.path)
        self.addCleanup(s.db.close)
        with s.db:
            s.db.executemany("INSERT INTO items(id,en,ko,base_ko,quests) VALUES(?,?,?,?,'[]')",
                             [("A", "Apple", "사과", "사과"), ("B", "Bean", "콩", "콩"),
                              ("C", "Cake", "케이크", "케이크"), ("D", "Cake", "케익", "케익")])
        s.put("A", "stash", 2)
        s.put("A", "bag", 4)
        s.put("D", "stash", 0)
        s.save_pref("A", 11, True, False)

    def preview(self, *lines, place="stash"):
        return inventory.preview(self.s, list(lines), place, "image")

    def test_partial_and_idempotent(self):
        s = self.s
        lines = ["사과 x5", "Bean × 1"]
        self.assertEqual(inventory.apply(s, self.preview(*lines), automatic=True), 2)
        self.assertEqual(inventory.apply(s, self.preview(*lines), automatic=True), 0)
        self.assertEqual(s.count("A", "bag"), 4)
        self.assertEqual(s.count("A", "stash"), 5)
        self.assertIsNone(s.count("B", "bag"))
        self.assertIsNone(s.count("C", "stash"))
        self.assertEqual(s.count("D", "stash"), 0)
        self.assertEqual(s.pref("A")["target"], 11)
        self.assertEqual(s.pref("A")["locked"], 1)
        self.assertEqual(len(inventory.last_batch(s)), 2)

    def test_unknown_duplicate_decrease_and_zero(self):
        for line in ["사과 x1", "Apple x0", "Cake x5", "Bean", "Bean 4", "Baan x4", "없음"]:
            with self.subTest(line=line), self.assertRaises(ValueError):
                inventory.apply(self.s, self.preview(line), automatic=True)
        for lines in (["Apple x5", "사과 × 2"], ["Bean x1", "Cake x4"], []):
            with self.assertRaises(ValueError):
                inventory.apply(self.s, self.preview(*lines))
        self.assertEqual(self.s.count("A", "stash"), 2)
        self.assertIsNone(self.s.count("B", "stash"))
        self.assertFalse(inventory.last_batch(self.s))

    def test_review_and_restore_on_reopen(self):
        d = self.preview("Apple x0", "Cake x5", place="bag")
        for bad in [None, True, -1, 1_000_001, 3.5]:
            with self.assertRaises(ValueError):
                d.correct(1, "C", bad)
        d.correct(1, "C", 3)
        inventory.apply(self.s, d)
        self.s.db.close()
        s = Store(self.path)
        self.addCleanup(s.db.close)
        self.assertEqual(s.count("A", "bag"), 0)
        self.assertEqual(s.count("C", "bag"), 3)
        self.assertIsNone(s.count("D", "bag"))
        batch = inventory.last_batch(s)[0]["batch"]
        self.assertEqual(inventory.undo(s, batch), 2)
        self.assertEqual(s.count("A", "bag"), 4)
        self.assertIsNone(s.count("C", "bag"))
        with self.assertRaises(ValueError):
            inventory.undo(s, batch)

    def test_conflicting_manual_edit_rolls_back_entire_batch(self):
        d = self.preview("Apple x3", "Bean x1")
        self.s.put("B", "stash", 6)
        with self.assertRaises(ValueError):
            inventory.apply(self.s, d)
        self.assertEqual(self.s.count("A", "stash"), 2)
        self.assertEqual(self.s.count("B", "stash"), 6)
        self.assertFalse(inventory.last_batch(self.s))

    def test_guard_undo_with_later_edit(self):
        inventory.apply(self.s, self.preview("Apple × 4", "Bean × 2"))
        batch = inventory.last_batch(self.s)[0]["batch"]
        self.s.put("B", "stash", 2)  # same number, separate observation
        with self.assertRaises(ValueError):
            inventory.undo(self.s, batch)
        self.assertEqual(self.s.count("A", "stash"), 4)
        self.assertEqual(self.s.count("B", "stash"), 2)

    def test_changed_catalog_and_inactive_items(self):
        d = self.preview("Bean ×2")
        with self.s.db:
            self.s.set("loc_hash", "new")
        with self.assertRaises(ValueError):
            inventory.apply(self.s, d)
        d = self.preview("Apple x4", "Bean x1")
        with self.s.db:
            self.s.db.execute("UPDATE items SET active=0 WHERE id='B'")
        with self.assertRaises(ValueError):
            inventory.apply(self.s, d)
        self.assertEqual(self.s.count("A", "stash"), 2)
        self.assertFalse(inventory.last_batch(self.s))


if __name__ == "__main__":
    unittest.main()
