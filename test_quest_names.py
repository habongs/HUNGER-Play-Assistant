"""Synthetic local data only. No screenshots, game files or online connections."""

import json
from pathlib import Path
import struct
import tempfile
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from planner_ui import PlannerWindow
from quest_names import QuestNames, journal_lines
from store import Store


MAIN = "[메인] 주민 · 사과 찾기"
DAILY = "[일간] 마을 · 새소식"
EGG = "[메인] 루이 · 가르동의 승부수"
QUEST = ("", "a" * 32)
ITEM = ("", "b" * 32)
OTHER = ("", "c" * 32)
KB = ("", "d" * 32)


class QuestNameTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        self.catalog = self.folder / "items.json"
        self.catalog.write_text(json.dumps({"items": [
            dict(id="fruit", ko="사과", en="Apple", quests=[MAIN + " ×3", DAILY]),
            dict(id="egg", ko="달걀", en="Fresh Egg", quests=[EGG + " ×5"]),
        ]}), encoding="utf-8")
        self.s.import_items(self.catalog)
        self.s.planner.set_state(MAIN, "completed")
        self.s.put("fruit", "stash", 1)
        self.s.save_pref("fruit", 8, True, False)
        self.ko = {QUEST: (1, "사과 찾기"), ITEM: (2, "과일"), OTHER: (3, "오늘 소식"), KB: (4, "가르동의 책략")}
        self.bi = {QUEST: (1, "사과 찾기 (Find Apple)"), ITEM: (2, "과일 (Apple)"),
                   OTHER: (3, "오늘 소식 (Daily News)"), KB: (4, "가르동의 책략 (Gardon's Gambit)")}

    def load(self, paired=True, mode="korean"):
        sources = {"korean": b"ko", "bilingual": b"bi"} if paired else {"active": b"ko"}
        with patch("store.patch_sources", return_value=sources), patch(
            "store.parse", side_effect={b"ko": self.ko, b"bi": self.bi}.__getitem__
        ):
            self.s.import_patch("local", mode)
        return QuestNames(self.s)

    def verify_personal_data(self):
        self.assertEqual(self.s.count("fruit", "stash"), 1)
        self.assertEqual(self.s.pref("fruit")["target"], 8)
        self.assertTrue(self.s.pref("fruit")["locked"])
        q = self.s.planner.journal()
        self.assertEqual(q[MAIN]["state"], "completed")
        self.assertEqual(q[DAILY]["state"], "excluded")
        self.assertEqual(q[MAIN]["requirements"]["fruit"]["qty"], 3)
        self.assertIsNone(q[DAILY]["requirements"]["fruit"]["qty"])

    def test_paired_patch_search_and_knowledge_base_alias(self):
        for mode in ("korean", "bilingual"):
            names = self.load(mode=mode)
            self.assertEqual(len(names.titles), 3)
            self.assertEqual(set(names.links), {MAIN, EGG})
            self.assertEqual(names.filter("가르동의승부수"), {EGG})
            self.assertEqual(names.filter("가르동의 책략"), {EGG})
            self.assertEqual(names.filter("FRUIT"), {MAIN, DAILY})
            self.assertEqual(names.filter("findapple"), {MAIN})
            self.assertIn("가르동의 책략", names.label(EGG))
            self.assertEqual(names.match_lines(["가르동의책략", "사과찾기", "사과찾기"]), {MAIN, EGG})
            self.assertFalse(names.match_lines(["사과", "Apple", "find", "오늘 소식", "사과 찾기 ×3"]))
            self.verify_personal_data()

    def test_bad_pair_ui_labels_and_items_are_not_candidates(self):
        self.ko[QUEST] = (123, "사과 찾기")
        self.ko[OTHER] = (3, "오늘 소식 (Daily News)")
        self.ko[("HUD", "e" * 32)] = (5, "표시")
        self.bi[("HUD", "e" * 32)] = (5, "표시 (Display)")
        names = self.load()
        self.assertEqual(len(names.titles), 1)
        self.assertEqual(set(names.links), {EGG})

    def test_single_language_refresh_retains_alias_only_for_matching_source(self):
        self.load()
        self.ko[QUEST] = (1, "과일 수집")
        names = self.load(paired=False)
        self.assertIn("과일 수집", names.label(MAIN))
        self.assertEqual(names.match_lines(["사과 찾기"]), {MAIN})
        self.ko[QUEST] = (999, "다른 내용")
        names = self.load(paired=False)
        self.assertNotIn(MAIN, names.links)
        self.assertFalse(names.match_lines(["다른 내용"]))
        self.verify_personal_data()

    def test_manual_title_survives_item_and_patch_reimport_and_can_be_cleared(self):
        names = self.load()
        token = next(t for t, data in names.titles.items() if data["en"] == "Daily News")
        names.link(self.s, DAILY, token)
        self.s.import_items(self.catalog)
        names = self.load()
        self.assertEqual(names.match_lines(["오늘 소식"]), {DAILY})
        with self.assertRaises(ValueError):
            names.link(self.s, MAIN, token)
        names.link(self.s, DAILY, None)
        self.assertNotIn(DAILY, QuestNames(self.s).links)
        self.verify_personal_data()

    def test_ambiguous_title_never_selects_a_quest(self):
        duplicate = "[주간] 도시 · 사과 찾기"
        self.s.db.execute("UPDATE items SET quests=? WHERE id='fruit'", (json.dumps([MAIN, duplicate]),))
        names = self.load()
        self.assertNotIn(MAIN, names.links)
        self.assertNotIn(duplicate, names.links)
        self.assertFalse(names.match_lines(["사과찾기"]))
        self.assertEqual(names.filter("사과찾기"), {MAIN, duplicate})

    @patch("win_ocr.recognize", return_value=[])
    def test_local_png_region_and_invalid_file(self, recognize):
        path = self.folder / "sample.png"
        for w, h, region in [(2000, 1100, (60, 165, 460, 825)), (430, 620, None)]:
            path.write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", w, h))
            journal_lines(path, None)
            recognize.assert_called_with(path=path, region=region, language="ko", cancel=None)
        path.write_bytes(b"not-a-png")
        with self.assertRaises(ValueError):
            journal_lines(path, None)
        self.assertEqual(recognize.call_count, 2)

    @patch("planner_ui.filedialog.askopenfilename", return_value="sample.png")
    @patch("planner_ui.journal_lines", return_value=["사과찾기", "가르동의 책략"])
    def test_ui_image_only_filters_and_cancel_on_hide(self, reader, chooser):
        self.load()
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.withdraw()
        ui = PlannerWindow(SimpleNamespace(s=self.s, root=root, selected=None))
        ui.win.attributes("-alpha", 0)
        ui.win.geometry("1050x760+20000+20000")
        root.update()
        reader.assert_not_called()
        ui.ocr_button.invoke()
        deadline = time.monotonic() + 2
        while ui.ocr_cancel and time.monotonic() < deadline:
            root.update()
            time.sleep(.01)
        self.assertIsNone(ui.ocr_cancel)
        self.assertEqual(set(ui.qt.get_children()), {MAIN, EGG})
        ui.query.set("find apple")
        self.assertEqual(ui.qt.get_children(), (MAIN,))
        ui.clear_filter()
        self.assertEqual(len(ui.qt.get_children()), 3)
        ui.ocr_button.invoke()
        cancel = ui.ocr_cancel
        ui.win.withdraw()
        root.update()
        self.assertTrue(cancel.is_set())
        self.verify_personal_data()
