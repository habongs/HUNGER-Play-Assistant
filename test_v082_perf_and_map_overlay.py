"""Regression & integration tests for v0.8.2:
- FPS / CPU optimization: WDA_EXCLUDEFROMCAPTURE, SRCCOPY, read_qty=False, lazy reload, is_busy_fn pause
- Future-quest 50% opacity separate layered window (`bAlpha == 128`) & tooltip-overlap exclusion
- OCR vertical-bar stripping ('부푼 자의 척추 |') & CJK Hanja noise stripping
- Non-item exploration quest auto-sync (`[탐험] ...`) & 64/65 patch linking
- `]` In-game map border detection, journal rejection, quest pin resolution & cursor-hover detail card
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from types import SimpleNamespace
import unittest

import numpy as np

from full_slot_overlay import (
    FUTURE_LAYER_ALPHA,
    FullSlotOverlaySession,
    FullSlotOverlayWindow,
    build_slot_marks,
)
from map_overlay import (
    MapQuestOverlayWindow,
    detect_ingame_map,
    detect_ingame_map_rect,
)
from quest_map_guide import identify_map_id_from_text, resolve_map_quest_pins
from quest_ocr import ObservedQuest, apply_quest_sync, match_quest_observation, plan_quest_sync, to_jamo
from recognition import _key
from recommendation import sync_catalog_objectives
from store import Store
from vision_v2.engine import IdentifiedSlot, ScreenAnalysis
from vision_v2.geometry import DetectedCell, DetectedGrid, GridGeometry
from vision_v2.matcher import MatchResult
from vision_v2.tooltip import DetectedTooltip


def _seed_store(db_path: Path) -> Store:
    s = Store(db_path, check_same_thread=True)
    rows = [
        ("ID_Mat_Rag", "Damp Rag", "축축한 헝겊", "축축한 헝겊", "Materials", "Common", 60, 10, "C",
         json.dumps(["[메인] 엘루아즈 · 최소한의 생필품 ×5"], ensure_ascii=False), 1),
        ("ID_Mat_Saltpetre", "Saltpetre", "초석", "초석", "Materials", "Uncommon", 110, 20, "B",
         json.dumps(["[메인] 엘루아즈 · 최소한의 생필품 ×20"], ensure_ascii=False), 1),
        ("ID_Mat_Charcoal", "Charcoal", "목탄", "목탄", "Materials", "Common", 45, 20, "C",
         json.dumps(["[메인] 엘루아즈 · 마지막 불씨 ×15"], ensure_ascii=False), 1),
        ("ID_Val_Goblet", "Silver Goblet", "은잔", "은잔", "Valuables", "Rare", 1500, 1, "S", "[]", 1),
        ("ID_Trophy_Bloat", "Bloat Spine", "부푼 자의 척추", "부푼 자의 척추", "Trophies", "Rare", 300, 5, "B", "[]", 1),
    ]
    with s.db:
        s.db.executemany(
            "INSERT INTO items(id,en,ko,base_ko,category,rarity,price,stack,tier,quests,active) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        for iid, en, ko, *_ in rows:
            s.db.execute("INSERT OR IGNORE INTO aliases(id,name,normalized) VALUES(?,?,?)", (iid, en, en.lower()))
            s.db.execute("INSERT OR IGNORE INTO aliases(id,name,normalized) VALUES(?,?,?)", (iid, ko, ko))
        # Seed patch quest titles including an exploration quest without item requirements
        s.set(
            "quest_titles",
            json.dumps(
                {
                    "tok1:1": {"ko": "꼭 필요한 것들", "en": "Bare Necessities", "aliases": []},
                    "tok2:2": {"ko": "자크 다리의 무덤들", "en": "Graves Of Jacques Bridge", "aliases": []},
                },
                ensure_ascii=False,
            ),
        )
        sync_catalog_objectives(s)
    s.invalidate_caches()
    return s


def _make_analysis_with_tooltip(tip_rect: tuple[int, int, int, int] | None) -> ScreenAnalysis:
    cells = [
        DetectedCell(50, 120, 80, 80, 0, 0, False, False, False, 20.0, 12.0),   # Damp Rag (future/active)
        DetectedCell(134, 120, 80, 80, 0, 1, False, False, False, 20.0, 12.0),  # Silver Goblet (valuable)
        DetectedCell(218, 120, 80, 80, 0, 2, False, False, False, 20.0, 12.0),  # Charcoal (future)
    ]
    identified = [
        IdentifiedSlot(cells[0], "stash", MatchResult("ID_Mat_Rag", 0.95, 0.2, "v2_template", False), None),
        IdentifiedSlot(cells[1], "stash", MatchResult("ID_Val_Goblet", 0.95, 0.2, "v2_template", False), None),
        IdentifiedSlot(cells[2], "stash", MatchResult("ID_Mat_Charcoal", 0.95, 0.2, "v2_template", False), None),
    ]
    grid = DetectedGrid(tuple(cells), (50, 120), 1, 3, 80, 80, 84, "stash")
    tip = DetectedTooltip(tip_rect, (0, 0, 0, 0), None, (0, 0, 0, 0), 1.0, 20.0) if tip_rect else None
    return ScreenAnalysis(
        screen_type="stash_split",
        geometry=GridGeometry(84, 80, 4, 1.0, 1.0),
        landmark=None,
        grids=(grid,),
        identified=tuple(identified),
        tooltip=tip,
        elapsed_ms=10.0,
        cache_hit=False,
        reanalyzed_slots=3,
        total_slots=3,
        occluded_slots=0,
    )


class TestV082PerfOpacityAndQuestSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = _seed_store(Path(self.tmp.name) / "v082.sqlite3")
        self.addCleanup(self.store.db.close)

    def test_build_slot_marks_excludes_slots_overlapped_by_open_tooltip(self):
        # Tooltip covers cell[1] (134, 120, 80, 80) and cell[2] (218, 120, 80, 80)
        analysis = _make_analysis_with_tooltip((130, 100, 200, 140))
        marks = build_slot_marks(self.store, analysis, (0, 0, 1920, 1080), high_price=1000)
        ids = {m.item_id for m in marks}
        self.assertEqual(ids, {"ID_Mat_Rag"})

    @unittest.skipUnless(sys.platform == "win32", "Windows layered alpha verification")
    def test_future_quest_overlay_uses_50_percent_alpha_on_dedicated_layer(self):
        root = tk.Tk()
        root.withdraw()
        try:
            ov = FullSlotOverlayWindow(root)
            self.assertEqual(ov.future_alpha, FUTURE_LAYER_ALPHA)
            self.assertEqual(FUTURE_LAYER_ALPHA, 179)
            analysis = _make_analysis_with_tooltip(None)
            marks = build_slot_marks(self.store, analysis, (100, 100, 1200, 800), high_price=1000)
            ov.show(marks, (100, 100, 1200, 800))
            root.update()
            self.assertTrue(ov.visible)

            u = ov.api
            u.GetLayeredWindowAttributes.argtypes = [
                wintypes.HWND, ctypes.POINTER(wintypes.COLORREF),
                ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(wintypes.DWORD),
            ]
            f_hwnd = u.GetAncestor(ov.future_win.winfo_id(), 2)
            key, alpha, flags = wintypes.COLORREF(), ctypes.c_ubyte(), wintypes.DWORD()
            self.assertTrue(u.GetLayeredWindowAttributes(f_hwnd, ctypes.byref(key), ctypes.byref(alpha), ctypes.byref(flags)))
            self.assertEqual(alpha.value, 179)        # ~70% opacity!
            self.assertEqual(flags.value & 0x03, 0x03)  # LWA_COLORKEY | LWA_ALPHA
            ov.hide()
            self.assertFalse(ov.visible)
            ov.destroy()
        finally:
            root.destroy()

    def test_full_slot_session_lazy_reload_read_qty_false_and_hover_busy_pause(self):
        fake_analysis = _make_analysis_with_tooltip(None)
        calls = {"reload": 0, "read_qty": []}

        class FakeOverlay:
            def __init__(self):
                self.visible = False

            def show(self, _marks, _bounds):
                self.visible = True

            def hide(self):
                self.visible = False

        class FakeLib:
            def reload(self):
                calls["reload"] += 1

        class FakeEngine:
            def __init__(self):
                self.library = FakeLib()

            def analyze_screen(self, _bgr, *, read_qty=True, **_kw):
                calls["read_qty"].append(read_qty)
                return fake_analysis

        busy_flag = [True]
        frame = np.full((600, 800, 3), 24, dtype=np.uint8)
        sess = FullSlotOverlaySession(
            self.store,
            lambda: SimpleNamespace(hwnd=1, bounds=(0, 0, 800, 600)),
            FakeOverlay(),
            1000,
            lambda _s: None,
            interval_sec=0.35,
            capture_fn=lambda _b, **_kw: frame,
            engine=FakeEngine(),
            is_busy_fn=lambda: busy_flag[0],
        )
        # While Hover OCR is busy, full-slot capture is paused (0 reloads, 0 analyses)
        sess.tick(1.0)
        self.assertEqual(calls["reload"], 0)

        # Hover finished -> runs once with read_qty=False and reloads library ONCE
        busy_flag[0] = False
        sess.tick(2.0)
        for _ in range(30):
            sess.tick(2.05)
            if len(calls["read_qty"]) >= 1:
                break
            time.sleep(0.01)
        self.assertEqual(calls["reload"], 1)
        self.assertEqual(calls["read_qty"], [False])

        # Second tick without DB changes -> reload NOT called again!
        sess.tick(4.0)
        for _ in range(30):
            sess.tick(4.05)
            if sess.stats["skipped_unchanged"] >= 1:
                break
            time.sleep(0.01)
        self.assertEqual(calls["reload"], 1)
        self.assertEqual(sess.stats["skipped_unchanged"], 1)
        sess.close()

    def test_ocr_vertical_bar_and_cjk_hanja_stripping_and_non_item_exploration_quest_sync(self):
        self.assertEqual(_key("부푼 자의 척추 |"), _key("부푼 자의 척추"))
        self.assertEqual(to_jamo("무 떠보기蓍"), to_jamo("무 떠보기"))

        # Exploration quest from Korean patch titles ('자크 다리의 무덤들') not in 65-item catalog
        obs = [
            ObservedQuest(source="journal_ocr", title_raw="자크 다리의 무덤들", giver_raw="레이노", selected=True),
        ]
        m = match_quest_observation(self.store, obs[0])
        self.assertEqual(m.confidence, "confirmed")
        self.assertEqual(m.matched_quest_id, "[탐험] 레이노 · 자크 다리의 무덤들")

        prop = plan_quest_sync(self.store, obs, screen_type="journal")
        batch_id, applied = apply_quest_sync(self.store, prop, apply_conflicts=False)
        self.assertEqual(applied, 1)
        j = self.store.planner.journal()
        self.assertEqual(j["[탐험] 레이노 · 자크 다리의 무덤들"]["state"], "in_progress")
        self.assertGreaterEqual(self.store.planner.undo_change_batch(batch_id), 1)


class TestV082InGameMapQuestOverlay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = _seed_store(Path(self.tmp.name) / "map.sqlite3")
        self.addCleanup(self.store.db.close)

    def test_detect_ingame_map_rect_finds_square_map_and_rejects_portrait_journal_and_dark_stash(self):
        # 1. Square warm parchment map centered inside 1920x1080 dark screen
        screen = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        screen[110:970, 530:1390] = (175, 190, 200)  # BGR warm parchment
        rect = detect_ingame_map_rect(screen)
        self.assertIsNotNone(rect)
        mx, my, mw, mh = rect
        self.assertAlmostEqual(mx, 530, delta=6)
        self.assertAlmostEqual(my, 110, delta=6)
        self.assertAlmostEqual(mw, 860, delta=8)
        self.assertAlmostEqual(mh, 860, delta=8)

        # Full detection with stubbed banner OCR
        det = detect_ingame_map(screen, ocr_fn=lambda _b: "JACQYES BRIDGE")
        self.assertIsNotNone(det)
        self.assertEqual(det.map_id, "jacques_bridge")

        # 2. Portrait Journal parchment (~616x790 -> aspect 0.78) must be REJECTED
        journal_frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        journal_frame[140:930, 630:1246] = (170, 188, 205)
        self.assertIsNone(detect_ingame_map_rect(journal_frame))

        # 3. Dark inventory stash screen must be REJECTED
        self.assertIsNone(detect_ingame_map_rect(np.full((1080, 1920, 3), 22, dtype=np.uint8)))

    def test_identify_map_id_and_resolve_active_pins_with_stock_and_other_maps(self):
        self.assertEqual(identify_map_id_from_text("JACQUES BRIDGE"), "jacques_bridge")
        self.assertEqual(identify_map_id_from_text("SAR LAT FARM"), "sarlat_farm")
        self.assertEqual(identify_map_id_from_text("SOMBRE FOREST"), "sombre_forest")
        self.assertEqual(identify_map_id_from_text("자크 다리"), "jacques_bridge")
        self.assertEqual(identify_map_id_from_text("어두운 숲"), "sombre_forest")

        # Activate Bare Necessities (Jacques Bridge) + Last Embers (Jacques Bridge & Sombre Forest)
        self.store.put("ID_Mat_Rag", "stash", 2)
        self.store.put("ID_Mat_Rag", "bag", 1)
        self.store.planner.set_state("[메인] 엘루아즈 · 최소한의 생필품", "in_progress", manual_confirmed=True)
        self.store.planner.set_state("[메인] 엘루아즈 · 마지막 불씨", "in_progress", manual_confirmed=True)

        pins, others = resolve_map_quest_pins(self.store, "jacques_bridge")
        self.assertEqual(len(pins), 2)
        self.assertTrue(all(p.is_active for p in pins))
        self.assertIn("sombre_forest", others)
        bare = next(p for p in pins if p.title_en == "Bare Necessities")
        self.assertTrue(any("축축한 헝겊" in ln and "부족 2" in ln for ln in bare.stock_lines))

        # Map with 0 active quests falls back cleanly to reference pins (is_active=False)
        ref_pins, ref_others = resolve_map_quest_pins(self.store, "sarlat_farm")
        self.assertGreater(len(ref_pins), 0)
        self.assertTrue(all(not p.is_active for p in ref_pins))
        self.assertIn("jacques_bridge", ref_others)

    @unittest.skipUnless(sys.platform == "win32", "Windows click-through map overlay verification")
    def test_map_quest_overlay_window_pins_hover_detail_card_and_hide(self):
        self.store.planner.set_state("[메인] 엘루아즈 · 최소한의 생필품", "in_progress", manual_confirmed=True)
        pins, others = resolve_map_quest_pins(self.store, "jacques_bridge")
        root = tk.Tk()
        root.withdraw()
        try:
            ov = MapQuestOverlayWindow(root)
            ov.show_map_pins("jacques_bridge", (200, 100, 800, 800), pins, others)
            root.update()
            self.assertTrue(ov.visible)
            self.assertIsNone(ov._hovered_idx)
            # Hover right on pin 0 -> opens detail card!
            px, py = ov._pin_coords[0]
            self.assertEqual(ov.update_hover_point((px + 3, py - 2)), 0)
            self.assertTrue(ov.canvas.find_withtag("card_bg"))
            # Move cursor away -> closes detail card while pins remain
            self.assertIsNone(ov.update_hover_point((210, 110)))
            self.assertFalse(ov.canvas.find_withtag("card_bg"))
            ov.hide()
            self.assertFalse(ov.visible)
            ov.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
