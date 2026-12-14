"""Exercise candidate review with a hidden Tk window and synthetic local icons."""

import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from grid import Slot
import inventory
import slot_scan as scan
import slot_ui
from store import Store


class CandidateReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.root.withdraw()
        cls.addClassCleanup(cls.root.destroy)

    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.db = self.store.db
        with self.db:
            self.db.executemany("INSERT INTO items(id, ko, en, base_ko, quests) VALUES (?, ?, ?, '', '[]')",
                                [(f"id{i}", f"품목{i}", f"item{i}") for i in range(20)])
            self.db.execute("INSERT INTO stock(id, place, qty) VALUES ('id0', 'stash', 30)")
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(slot_ui, "LOCAL", self.folder))
        self.ask = self.enterContext(patch.object(slot_ui.messagebox, "askyesno", return_value=False))
        self.app = SimpleNamespace(root=self.root, s=self.store, pending=False, stock_changed=Mock())
        self.w = slot_ui.SlotWindow(self.app)
        self.w.win.withdraw()
        self.addCleanup(self.w.win.destroy)

    def show(self, amounts, hints=None):
        cells = []
        refs = {}
        for i, qty in enumerate(amounts):
            slot = Slot(84 * (i % 10), 84 * (i // 10), 80, i // 10, i % 10, qty, False, False)
            key = bytes([i]) * 75
            cells.append(scan.Cell(slot, key, b"P6\n2 2\n255\n" + bytes([i]) * 12))
            item_id = f"id{i}" if hints is None else hints[i]
            if item_id:
                refs[key.hex()] = item_id
        (self.folder / "아이콘 후보.json").write_text(json.dumps(refs), encoding="utf-8")
        self.w.draft = inventory.preview(self.store, [], "stash", "image")
        self.w.present(cells, 0)
        self.root.update()

    def stock(self):
        return dict(self.db.execute("SELECT id,qty FROM stock WHERE place='stash'"))

    def test_new_hover_memory_updates_open_review_without_replacing_user_edits(self):
        from tooltip_icons import learn_hover, TOOLTIPS
        self.show([3], hints=[None])
        event = SimpleNamespace(widget=self.w.win)
        self.w.qty.delete(0, "end")
        self.w.qty.insert(0, "9")
        self.assertEqual(learn_hover(self.store, bytes([2]) * 75, ["품목2"]), "id2")
        self.w.refresh_tooltips(event)
        self.assertEqual(self.w.hints, {0: "id2"})
        self.assertEqual(self.w.qty.get(), "9")
        self.w.choose()
        self.w.stage_all()
        self.assertIn(0, self.w.staged)
        with self.db:
            self.store.set(TOOLTIPS, "{}")
        self.w.refresh_tooltips(event)
        self.assertFalse(self.w.staged)
        self.assertFalse(self.w.checked)
        self.assertEqual(self.stock(), {"id0": 30})

    def quantity(self, value):
        self.w.qty.delete(0, "end")
        self.w.qty.insert(0, str(value))

    def test_only_unique_active_candidates_with_positive_counts(self):
        self.show([1, 2, None, 0, 5, 1_000_001, 7, 8, 9],
                  ["id0", "id1", "id1", "id3", "id4", "id5", None, "missing", "id8"])
        with self.db:
            self.db.execute("UPDATE items SET active=0 WHERE id='id4'")
        before = self.db.total_changes
        self.w.stage_all()
        self.w.stage_all()
        self.assertEqual(self.w.checked, {0: ("id0", 1), 8: ("id8", 9)})
        self.assertEqual(self.w.staged, {0, 8})
        self.assertIn("staged", self.w.tree.item("0", "tags"))
        self.assertIn("검토", self.w.tree.set("0", "final"))
        self.w.uncheck()
        self.assertEqual(self.w.checked, {8: ("id8", 9)})
        self.w.clear_staged()
        self.assertFalse(self.w.checked)
        self.assertFalse(self.w.staged)
        self.assertTrue(self.w.save.instate(["disabled"]))
        self.assertEqual(self.db.total_changes, before)

    def test_manual_choice_precedes_hints_and_survives_clear(self):
        self.show([1, 2, 3])
        self.w.options(["id1"])
        self.quantity(42)
        self.w.confirm()
        self.w.stage_all()
        self.assertEqual(self.w.checked, {0: ("id1", 42), 2: ("id2", 3)})
        self.assertEqual(self.w.staged, {2})
        self.w.clear_staged()
        self.assertEqual(self.w.checked, {0: ("id1", 42)})
        self.assertTrue(self.w.save.instate(["!disabled"]))
        self.assertEqual(self.stock(), {"id0": 30})

    def test_pending_edits_block_bulk_or_commit_without_erasing_input(self):
        self.show([1, 2])
        self.quantity(17)
        self.w.stage_all()
        self.assertFalse(self.w.checked)
        self.assertEqual(self.w.qty.get(), "17")
        self.quantity(1)
        self.w.options(["id3"])
        self.w.stage_all()
        self.assertFalse(self.w.checked)
        self.assertEqual(self.w.keys, ["id3"])
        self.w.choose()
        self.w.stage_all()
        self.quantity(22)
        self.w.commit()
        self.ask.assert_not_called()
        self.assertEqual(self.w.qty.get(), "22")
        self.assertEqual(self.stock(), {"id0": 30})

    def test_reject_late_page_cancels_all_changes(self):
        self.show([5] * 13)
        self.w.stage_all()
        self.ask.side_effect = [True, False]
        before = self.db.total_changes
        self.w.commit()
        self.assertEqual(self.db.total_changes, before)
        self.assertIn("id12", self.ask.call_args.args[1])
        self.assertEqual(len(self.w.staged), 13)
        self.app.stock_changed.assert_not_called()

    def test_bulk_commit_does_not_learn_unconfirmed_icons(self):
        self.show([5, 6])
        self.w.stage_all()
        self.ask.return_value = True
        self.w.commit()
        self.assertIn("후보", self.ask.call_args.args[1])
        self.assertEqual(self.stock(), {"id0": 5, "id1": 6})
        self.assertFalse(self.store.get(scan.ICONS))
        self.assertFalse(self.w.staged)
        self.app.stock_changed.assert_called_once()
        batch = inventory.last_batch(self.store)
        inventory.undo(self.store, batch[0]["batch"])
        self.assertEqual(self.stock(), {"id0": 30})

    def test_reviewed_row_only_is_remembered(self):
        self.show([5, 6])
        self.w.stage_all()
        self.quantity(12)
        self.w.confirm()
        self.assertEqual(self.w.staged, {1})
        self.assertIn("checked", self.w.tree.item("0", "tags"))
        self.ask.return_value = True
        self.w.commit()
        self.assertEqual(self.stock(), {"id0": 12, "id1": 6})
        self.assertEqual(scan.decode_icons(self.store.get(scan.ICONS)), {bytes(75): "id0"})

    def test_manual_only_and_no_icon_persistence(self):
        self.show([5])
        self.w.keep.set(False)
        self.w.confirm()
        self.ask.return_value = True
        self.w.commit()
        self.assertEqual(self.stock(), {"id0": 5})
        self.assertFalse(self.store.get(scan.ICONS))


if __name__ == "__main__":
    unittest.main()
