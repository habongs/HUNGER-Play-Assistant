"""Regression & integration tests for v0.7.5 + v0.8.0:
- Fix 1: Dark/wide slot hover flicker (`되` ID_Weap_Pistol_Rare01)
- Fix 2: Dropped-coda Korean OCR matching (`곤봉` misread as `고보`, preview-only)
- Fix 3: Color-coded hover card + Amber/Gold future-quest indicator
- Stage 2 (v0.7.5): Auto Quest Sync (Journal/Tracker) & Full-Slot Priority Color Border Overlay
- Stage 3 (v0.8.0): High-Confidence Stash & Bag Stock Sync (scroll dedup, hold, undo, REST API)
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib import request as urlreq

import numpy as np

from auto_stock_sync import (
    GridRowCell,
    StashPageAccumulator,
    build_stock_sync_preview,
    commit_stock_sync,
    merge_scrolled_rows,
    undo_last_stock_sync,
)
from core.api_service import APP_VERSION, AssistantAPIService
from core.app_log import close_file_handlers, get_logger, setup_logging
from full_slot_overlay import (
    FullSlotOverlaySession,
    FullSlotOverlayWindow,
    OverlayToastWindow,
    build_slot_marks,
)
from hover_border import Border
from hover_ocr import HoverOCR, _SCRIPT as HOVER_OCR_SCRIPT, _probe_icon_same
from local_api import create_local_api_server
from loot_hint import evaluate as evaluate_hint
from quest_auto_sync import AutoQuestSyncController, read_quests_from_bgr, sync_quests_from_bgr
from quest_ocr import ObservedQuest
from recommendation import FUTURE_COLOR, evaluate_item, sync_catalog_objectives
from store import Store
from tooltip_icons import TOOLTIPS, resolve_hover
from vision_v2.geometry import DetectedCell, DetectedGrid, GridGeometry
from vision_v2.hover_bridge import _slot_probe_sig75
from vision_v2.matcher import MatchResult
from vision_v2.engine import IdentifiedSlot, ScreenAnalysis
from win_ocr import _compact_ps_script


def _seed_store(db_path: Path, *, check_same_thread: bool = True) -> Store:
    s = Store(db_path, check_same_thread=check_same_thread)
    rows = [
        ("ID_Weap_Pistol_Rare01", "Doi", "되", "되", "Weapons", "Rare", 850, 1, "B", "[]", 1),
        ("ID_Weap_2HMelee_Common01", "Club", "곤봉", "곤봉", "Weapons", "Common", 120, 1, "D", "[]", 1),
        ("ID_Mat_Rag", "Damp Rag", "축축한 헝겊", "축축한 헝겊", "Materials", "Common", 60, 10, "C",
         json.dumps(["[메인] 엘로이즈 · 꼭 필요한 것들 ×5"], ensure_ascii=False), 1),
        ("ID_Mat_Charcoal", "Charcoal", "목탄", "목탄", "Materials", "Common", 45, 20, "C",
         json.dumps(["[메인] 엘로이즈 · 마지막 불씨 ×15"], ensure_ascii=False), 1),
        ("ID_Mat_Saltpetre", "Saltpetre", "초석", "초석", "Materials", "Uncommon", 110, 20, "B",
         json.dumps(["[메인] 루이 · 미래 화약 ×10"], ensure_ascii=False), 1),
        ("ID_Val_Goblet", "Silver Goblet", "은잔", "은잔", "Valuables", "Rare", 1500, 1, "S", "[]", 1),
        ("ID_Junk_Scrap", "Scrap Metal", "고철", "고철", "Materials", "Common", 20, 10, "D", "[]", 1),
        ("ID_Ammo_Heavy", "Heavy Ammunition", "대구경 탄약", "대구경 탄약", "Ammo", "Rare", 200, 20, "B",
         json.dumps(["[메인] 루이 · 무장"], ensure_ascii=False), 1),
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
    sync_catalog_objectives(s)
    s.invalidate_caches()
    return s


def _make_analysis(
    region: str,
    cells_spec: list[tuple[int, int, str | None, int | None, float, str, bool, bool, str]],
    *,
    screen_type: str = "stash_split",
) -> ScreenAnalysis:
    """Build a synthetic ScreenAnalysis.

    Each tuple: (row, col, item_id, qty, score, source, empty, occluded, marker)
    """
    cells: list[DetectedCell] = []
    identified: list[IdentifiedSlot] = []
    for row, col, iid, qty, score, source, empty, occluded, marker in cells_spec:
        x = 50 + col * 84
        y = 120 + row * 84
        cell = DetectedCell(
            x=x,
            y=y,
            w=80,
            h=80,
            row=row,
            col=col,
            empty=empty,
            blocked=occluded,
            highlighted=False,
            border_contrast=22.0,
            interior_std=12.0 if not empty else 1.0,
            occluded=occluded,
            qty=qty,
            marker=marker,
            number=None,
        )
        cells.append(cell)
        if not empty and not occluded:
            match = MatchResult(
                item_id=iid,
                score=score,
                margin=0.25 if iid else 0.0,
                source=source,
                uncertain=(iid is None),
            )
            identified.append(IdentifiedSlot(cell=cell, region=region, match=match, hint=None))
    grid = DetectedGrid(
        cells=tuple(cells),
        origin=(50, 120),
        rows=max((c.row for c in cells), default=0) + 1,
        cols=max((c.col for c in cells), default=0) + 1,
        cell_w=80,
        cell_h=80,
        pitch=84,
        region=region,
    )
    return ScreenAnalysis(
        screen_type=screen_type,
        geometry=GridGeometry(pitch=84, slot_size=80, gutter=4, scale=1.0, confidence=1.0),
        landmark=None,
        grids=(grid,),
        identified=tuple(identified),
        tooltip=None,
        elapsed_ms=12.5,
        cache_hit=False,
        reanalyzed_slots=len(identified),
        total_slots=len(cells),
        occluded_slots=sum(1 for c in cells if c.occluded),
    )


class TestV075FixesAndColorCard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.sqlite3"
        self.store = _seed_store(self.db_path)

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_compact_ps_script_well_below_win32_limit(self):
        compact = _compact_ps_script(HOVER_OCR_SCRIPT)
        self.assertLess(len(compact), 25000)

    def test_dim_pistol_slot_probe_ignores_red_flash_and_rejects_zeros_or_different_art(self):
        # Simulate dark pistol ("되") 75-byte probe signature with low green std (< 2.0)
        base = bytearray()
        for i in range(25):
            r = 18 + (i % 3)
            g = 19 + (i % 2)
            b = 18 + (i % 2)
            base.extend((r, g, b))
        # Red hover corner flash boosts red on a few cells while green remains stable
        flashed = bytearray(base)
        for idx in (0, 4, 20, 24):
            flashed[idx * 3] = min(255, flashed[idx * 3] + 24)
            flashed[idx * 3 + 1] = min(255, flashed[idx * 3 + 1] + 1)
        self.assertTrue(_probe_icon_same(bytes(base), bytes(flashed)))
        # All-zero invalid signature must be rejected
        self.assertFalse(_probe_icon_same(bytes(base), bytes(75)))
        # Different artwork with bright interior must be rejected
        other = bytes([80, 120, 60] * 25)
        self.assertFalse(_probe_icon_same(bytes(base), other))

    def test_slot_probe_sig75_supports_80x80_and_164x80_wide_slots(self):
        frame = np.full((300, 500, 3), 24, dtype=np.uint8)
        frame[40:120, 40:120, 1] = 45
        frame[40:120, 200:364, 2] = 65
        sig_sq = _slot_probe_sig75(frame[40:120, 40:120])
        sig_wide = _slot_probe_sig75(frame[40:120, 200:364])
        self.assertIsNotNone(sig_sq)
        self.assertIsNotNone(sig_wide)
        self.assertEqual(len(sig_sq), 75)
        self.assertEqual(len(sig_wide), 75)
        self.assertNotEqual(sig_sq, sig_wide)

    def test_dropped_coda_gobo_matches_gonbong_preview_only_without_teaching_icon(self):
        icon = bytes([30 + (i % 50) for i in range(75)])
        # First pass (allow_fuzzy=False): must NOT match on raw typo
        item_strict, reason_strict = resolve_hover(self.store, icon, ["고보"], allow_fuzzy=False)
        self.assertIsNone(item_strict)
        self.assertEqual(reason_strict, "name")
        # Retry pass (allow_fuzzy=True): uniquely resolves '고보' -> '곤봉', preview-only (no learning!)
        item_fuzzy, reason_fuzzy = resolve_hover(self.store, icon, ["고보"], allow_fuzzy=True)
        self.assertEqual(item_fuzzy, "ID_Weap_2HMelee_Common01")
        self.assertEqual(reason_fuzzy, "spelling")
        # Verify icon was NOT persisted into TOOLTIPS
        self.assertEqual(self.store.get(TOOLTIPS, ""), "")

    def test_future_quest_gets_amber_gold_color_and_neutral_kind(self):
        # ID_Mat_Saltpetre is linked only to unaccepted reference_candidate main quest (x10)
        dec = evaluate_item(self.store, "ID_Mat_Saltpetre", 1000)
        self.assertEqual(dec.kind, "neutral")
        self.assertEqual(dec.color, FUTURE_COLOR)
        self.assertEqual(dec.badge, "미래 퀘스트 ×10")
        self.assertIn("미래 퀘스트", dec.card_detail)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only Border paint verification")
    def test_hover_border_renders_amber_future_quest_card_cleanly(self):
        root = tk.Tk()
        root.withdraw()
        try:
            border = Border(root)
            hint = evaluate_hint(self.store, "ID_Mat_Saltpetre", 1000)
            self.assertEqual(hint.color, FUTURE_COLOR)
            border.show((120, 120, 80, 80), hint, (0, 0, 1920, 1080))
            root.update()
            self.assertEqual(border.canvas.itemcget("slot", "outline"), FUTURE_COLOR)
            border.hide()
            border.destroy()
        finally:
            root.destroy()


class TestV075AutoQuestSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "quest_sync.sqlite3"
        self.store = _seed_store(self.db_path, check_same_thread=True)

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_inactive_window_and_cooldown_and_unchanged_frame_skip_ocr(self):
        capture_calls = 0

        def fake_capture(_bounds, **_kw):
            nonlocal capture_calls
            capture_calls += 1
            return np.full((1080, 1920, 3), 30, dtype=np.uint8)

        # 1. Inactive window -> 0 captures
        ctrl = AutoQuestSyncController(
            self.store, cooldown_sec=10.0, window_provider=lambda: None, capture_fn=fake_capture,
        )
        res = ctrl.sync_once(force=False, now=100.0)
        self.assertEqual(res.skipped_reason, "inactive_window")
        self.assertEqual(capture_calls, 0)

        # 2. Active window, first forced sync -> captures once; second non-forced inside cooldown -> 0 captures
        ctrl2 = AutoQuestSyncController(
            self.store, cooldown_sec=10.0, window_provider=lambda: (1234, (0, 0, 1920, 1080)),
            capture_fn=fake_capture,
        )
        with patch("quest_auto_sync.read_quests_from_bgr", return_value=("field_tracker", [])) as mock_ocr:
            ctrl2.sync_once(force=True, now=100.0)
            self.assertEqual(capture_calls, 1)
            self.assertEqual(mock_ocr.call_count, 1)

            r_cool = ctrl2.sync_once(force=False, now=105.0)
            self.assertEqual(r_cool.skipped_reason, "cooldown")
            self.assertEqual(capture_calls, 1)
            self.assertEqual(mock_ocr.call_count, 1)

            # After cooldown on identical frame -> fingerprint skips OCR!
            r_same = ctrl2.sync_once(force=False, now=120.0)
            self.assertEqual(r_same.skipped_reason, "unchanged_frame")
            self.assertEqual(capture_calls, 2)
            self.assertEqual(mock_ocr.call_count, 1)

    def test_auto_sync_promotes_confirmed_quest_preserves_completed_and_respects_profile_switch(self):
        q_ess = "[메인] 엘로이즈 · 꼭 필요한 것들"
        q_emb = "[메인] 엘로이즈 · 마지막 불씨"
        # Register known stock (stash=2, bag=0) so confirmed shortage -> Q! 필수 획득
        self.store.put("ID_Mat_Rag", "stash", 2)
        self.store.put("ID_Mat_Rag", "bag", 0)
        # Mark '마지막 불씨' as completed manually -> MUST NOT be overwritten
        self.store.planner.set_state(q_emb, "completed", manual_confirmed=True, source="user")
        obs = [
            ObservedQuest(
                source="journal_ocr",
                title_raw="꼭 필요한 것들",
                giver_raw="엘로이즈",
                selected=True,
                pinned=False,
            ),
            ObservedQuest(
                source="journal_ocr",
                title_raw="마지막 불씨",
                giver_raw="엘로이즈",
                selected=False,
                pinned=False,
            ),
        ]
        frame = np.full((1080, 1920, 3), 25, dtype=np.uint8)
        with patch("quest_auto_sync.read_quests_from_bgr", return_value=("journal", obs)):
            res = sync_quests_from_bgr(self.store, frame)
        self.assertTrue(res.ok)
        self.assertEqual(res.applied_count, 1)
        self.assertIsNotNone(res.batch_id)

        j = self.store.planner.journal()
        self.assertEqual(j[q_ess]["state"], "in_progress")
        # Completed quest preserved untouched!
        self.assertEqual(j[q_emb]["state"], "completed")

        # Now Damp Rag automatically becomes Q! 필수 획득 without manual planner checkbox!
        dec = evaluate_item(self.store, "ID_Mat_Rag", 1000)
        self.assertEqual(dec.kind, "essential")
        self.assertTrue(dec.has_active_quest)

        # Undo restores prior state
        restored = self.store.planner.undo_change_batch(res.batch_id)
        self.assertGreaterEqual(restored, 1)
        self.assertEqual(self.store.planner.journal()[q_ess]["state"], "reference_candidate")

    def test_worker_thread_capture_and_main_thread_commit_safe_with_check_same_thread_true(self):
        q_ess = "[메인] 엘로이즈 · 꼭 필요한 것들"
        obs = [
            ObservedQuest(
                source="tracker_ocr",
                title_raw="꼭 필요한 것들",
                giver_raw="엘로이즈",
                selected=False,
                pinned=True,
            ),
        ]
        ctrl = AutoQuestSyncController(
            self.store,
            window_provider=lambda: (999, (0, 0, 1920, 1080)),
            capture_fn=lambda _b, **_kw: np.full((720, 1280, 3), 40, dtype=np.uint8),
        )
        packet_holder = {}
        err_holder = []

        def worker():
            try:
                with patch("quest_auto_sync.read_quests_from_bgr", return_value=("field_tracker", obs)):
                    packet_holder["pkt"] = ctrl.capture_and_read_once(
                        expected_profile_id=self.store.active_profile_id,
                        expected_profile_epoch=self.store.profile_epoch,
                        force=True,
                    )
            except Exception as exc:
                err_holder.append(exc)

        t = threading.Thread(target=worker)
        t.start()
        t.join(timeout=5.0)
        self.assertEqual(err_holder, [])
        # Switch profile BEFORE main-thread commit -> stale result discarded!
        p2 = self.store.profiles.create("부캐", character_key="edmund", activate=True)
        res_stale = ctrl.commit_read_packet(packet_holder["pkt"])
        self.assertEqual(res_stale.skipped_reason, "profile_switched")
        self.assertEqual(self.store.planner.journal()[q_ess]["state"], "reference_candidate")
        # Switch back to profile 1 and commit cleanly
        self.store.profiles.switch(1)
        packet_holder["pkt"]["pid"] = 1
        packet_holder["pkt"]["epoch"] = self.store.profile_epoch
        res_ok = ctrl.commit_read_packet(packet_holder["pkt"])
        self.assertTrue(res_ok.ok)
        self.assertEqual(self.store.planner.journal()[q_ess]["state"], "pinned")
        self.assertNotEqual(p2.profile_id, 1)


class TestV075FullSlotOverlay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "overlay.sqlite3"
        self.store = _seed_store(self.db_path, check_same_thread=True)
        self.addCleanup(self.store.db.close)
        # Active quest with known qty (Damp Rag x5 -> Green Q!) and unknown qty (Heavy Ammo -> Red Q?)
        self.store.planner.set_state("[메인] 엘로이즈 · 꼭 필요한 것들", "in_progress", manual_confirmed=True)
        self.store.planner.set_state("[메인] 루이 · 무장", "in_progress", manual_confirmed=True)
        self.store.put("ID_Mat_Rag", "stash", 2)  # shortage 3 -> Green Q!
        self.store.put("ID_Mat_Rag", "bag", 0)

    def tearDown(self):
        pass

    def test_build_slot_marks_prioritizes_green_red_amber_blue_and_skips_occluded_and_neutral(self):
        analysis = _make_analysis(
            "stash",
            [
                (0, 0, "ID_Mat_Rag", 2, 0.94, "v2_template", False, False, ""),       # Green Q!
                (0, 1, "ID_Ammo_Heavy", 5, 0.92, "v2_template", False, False, ""),     # Red Q?
                (0, 2, "ID_Mat_Saltpetre", 4, 0.91, "v2_template", False, False, ""),  # Amber 미
                (0, 3, "ID_Val_Goblet", 1, 0.95, "v2_template", False, False, ""),     # Blue ₩
                (0, 4, "ID_Junk_Scrap", 3, 0.93, "v2_template", False, False, ""),     # Neutral (skipped)
                (0, 5, "ID_Mat_Rag", 2, 0.95, "v2_template", False, True, ""),         # Occluded (skipped)
                (0, 6, None, None, 0.0, "unknown", False, False, ""),                  # Unidentified (skipped)
            ],
        )
        marks = build_slot_marks(self.store, analysis, (100, 50, 1920, 1080), high_price=1000, show_neutral=False)
        by_id = {m.item_id: m for m in marks}
        self.assertEqual(set(by_id.keys()), {"ID_Mat_Rag", "ID_Ammo_Heavy", "ID_Mat_Saltpetre", "ID_Val_Goblet"})
        self.assertEqual(by_id["ID_Mat_Rag"].tag, "Q!")
        self.assertEqual(by_id["ID_Mat_Rag"].x, 150)  # ox(100) + cell.x(50)
        self.assertEqual(by_id["ID_Ammo_Heavy"].tag, "Q?")
        self.assertEqual(by_id["ID_Mat_Saltpetre"].tag, "미")
        self.assertEqual(by_id["ID_Mat_Saltpetre"].color, FUTURE_COLOR)
        self.assertEqual(by_id["ID_Val_Goblet"].tag, "₩")

        # With show_neutral=True, Scrap Metal appears too
        marks_all = build_slot_marks(self.store, analysis, (100, 50, 1920, 1080), high_price=1000, show_neutral=True)
        self.assertIn("ID_Junk_Scrap", {m.item_id for m in marks_all})

    def test_full_slot_session_skips_unchanged_hides_on_focus_loss_and_never_mutates_stock(self):
        fake_analysis = _make_analysis(
            "stash", [(0, 0, "ID_Mat_Rag", 2, 0.95, "v2_template", False, False, "")]
        )

        class FakeOverlay:
            def __init__(self):
                self.visible = False
                self.shown = []
                self.hide_count = 0

            def show(self, marks, bounds):
                self.visible = True
                self.shown.append((marks, bounds))

            def hide(self):
                self.visible = False
                self.hide_count += 1

        class FakeEngine:
            def __init__(self):
                self.analyze_calls = 0
                self.library = SimpleNamespace(reload=lambda: None)

            def analyze_screen(self, _bgr, **_kw):
                self.analyze_calls += 1
                return fake_analysis

        sample_holder = [SimpleNamespace(hwnd=42, bounds=(0, 0, 1920, 1080))]
        frame = np.full((1080, 1920, 3), 20, dtype=np.uint8)
        overlay = FakeOverlay()
        engine = FakeEngine()
        statuses = []

        sess = FullSlotOverlaySession(
            self.store,
            lambda: sample_holder[0],
            overlay,
            1000,
            statuses.append,
            interval_sec=0.35,
            capture_fn=lambda _b, **_kw: frame,
            engine=engine,
        )
        # First tick submits worker; wait briefly & receive
        sess.tick(1.0)
        for _ in range(30):
            sess.tick(1.05)
            if overlay.visible:
                break
            time.sleep(0.01)
        self.assertTrue(overlay.visible)
        self.assertEqual(engine.analyze_calls, 1)
        self.assertEqual(len(overlay.shown[-1][0]), 1)

        # Second tick after interval on identical frame -> fingerprint skips OpenCV analysis!
        sess.tick(2.0)
        for _ in range(30):
            sess.tick(2.05)
            if sess.stats["skipped_unchanged"] >= 1:
                break
            time.sleep(0.01)
        self.assertEqual(engine.analyze_calls, 1)
        self.assertEqual(sess.stats["skipped_unchanged"], 1)

        # Focus lost -> immediately hides overlay
        sample_holder[0] = None
        sess.tick(2.5)
        self.assertFalse(overlay.visible)
        # Stock untouched
        self.assertEqual(self.store.count("ID_Mat_Rag", "stash"), 2)
        sess.close()

    @unittest.skipUnless(sys.platform == "win32", "Windows-only click-through WS_EX verification")
    def test_full_slot_overlay_window_click_through_and_hide(self):
        root = tk.Tk()
        root.withdraw()
        try:
            ov = FullSlotOverlayWindow(root)
            analysis = _make_analysis(
                "stash", [(0, 0, "ID_Mat_Rag", 2, 0.95, "v2_template", False, False, "")]
            )
            marks = build_slot_marks(self.store, analysis, (100, 100, 800, 600), high_price=1000)
            ov.show(marks, (100, 100, 800, 600))
            root.update()
            self.assertTrue(ov.visible)
            ov.hide()
            self.assertFalse(ov.visible)
            ov.destroy()
        finally:
            root.destroy()


class TestV080HighConfidenceStockSyncAndAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "stock_sync.sqlite3"
        self.store = _seed_store(self.db_path, check_same_thread=False)
        # Prior known stock: ID_Mat_Charcoal=7 (will NOT appear on scanned pages -> MUST stay 7!)
        self.store.put("ID_Mat_Charcoal", "stash", 7)
        self.store.put("ID_Mat_Rag", "stash", 1)

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_scroll_deduplication_merges_overlap_reveals_occluded_and_rejects_bad_scroll(self):
        def rc(col, iid, qty, *, empty=False, occluded=False):
            return GridRowCell(
                col=col, empty=empty, occluded=occluded, item_id=iid,
                uncertain=(iid is None and not empty), score=0.95 if iid else 0.0,
                source="v2_template", qty=qty, marker="",
            )

        page1 = [
            (rc(0, "ID_Mat_Rag", 5), rc(1, "ID_Junk_Scrap", 3), rc(2, None, None, empty=True), rc(3, None, None, empty=True)),
            (rc(0, "ID_Mat_Saltpetre", 4), rc(1, "ID_Val_Goblet", 1), rc(2, None, None, empty=True), rc(3, None, None, empty=True)),
            (rc(0, "ID_Weap_Pistol_Rare01", 1), rc(1, "ID_Junk_Scrap", 2, occluded=True), rc(2, "ID_Mat_Rag", 2), rc(3, None, None, empty=True)),
        ]
        # Page 2 overlaps rows 1 & 2 from Page 1 (and un-occludes row 2 col 1!), plus adds 1 new row
        page2 = [
            (rc(0, "ID_Mat_Saltpetre", 4), rc(1, "ID_Val_Goblet", 1), rc(2, None, None, empty=True), rc(3, None, None, empty=True)),
            (rc(0, "ID_Weap_Pistol_Rare01", 1), rc(1, "ID_Junk_Scrap", 2, occluded=False), rc(2, "ID_Mat_Rag", 2), rc(3, None, None, empty=True)),
            (rc(0, "ID_Mat_Rag", 3), rc(1, None, None, empty=True), rc(2, None, None, empty=True), rc(3, None, None, empty=True)),
        ]
        ok, merged, _msg = merge_scrolled_rows(page1, page2)
        self.assertTrue(ok)
        self.assertEqual(len(merged), 4)
        # Previously occluded cell in row 2 col 1 is now revealed!
        self.assertFalse(merged[2][1].occluded)
        self.assertEqual(merged[2][1].item_id, "ID_Junk_Scrap")

        # Non-overlapping page3 must be rejected safely
        page3_bad = [
            (rc(0, "ID_Ammo_Heavy", 10), rc(1, "ID_Weap_2HMelee_Common01", 1), rc(2, None, None, empty=True), rc(3, None, None, empty=True)),
            (rc(0, "ID_Ammo_Heavy", 5), rc(1, None, None, empty=True), rc(2, None, None, empty=True), rc(3, None, None, empty=True)),
        ]
        ok_bad, merged_bad, _ = merge_scrolled_rows(merged, page3_bad)
        self.assertFalse(ok_bad)
        self.assertEqual(len(merged_bad), 4)

    def test_multi_stack_sum_holds_uncertain_preserves_unseen_and_supports_atomic_commit_and_undo(self):
        analysis = _make_analysis(
            "stash",
            [
                # Two high-confidence stacks of Damp Rag: 5 + 4 = 9
                (0, 0, "ID_Mat_Rag", 5, 0.94, "v2_template", False, False, ""),
                (0, 1, "ID_Mat_Rag", 4, 0.91, "v2_template", False, False, ""),
                # Non-stackable (stack=1) Silver Goblet with qty=None -> counts as 1
                (0, 2, "ID_Val_Goblet", None, 0.93, "v2_template", False, False, ""),
                # Low-confidence Saltpetre -> HELD (must not write!)
                (0, 3, "ID_Mat_Saltpetre", 8, 0.72, "v2_template", False, False, ""),
                # Stackable Scrap Metal with unreadable qty -> HELD (prevent undercount!)
                (0, 4, "ID_Junk_Scrap", None, 0.95, "v2_template", False, False, ""),
                # Special marker on Heavy Ammo -> HELD
                (0, 5, "ID_Ammo_Heavy", 10, 0.95, "v2_template", False, False, "capacity"),
                # Occluded cell -> skipped
                (0, 6, "ID_Mat_Charcoal", 1, 0.95, "v2_template", False, True, ""),
            ],
        )
        acc = StashPageAccumulator("stash")
        ok, _ = acc.add_analysis(analysis)
        self.assertTrue(ok)
        prev = build_stock_sync_preview(self.store, acc.rows, place="stash", pages_merged=acc.pages)

        cands = {c.item_id: c for c in prev.candidates}
        self.assertEqual(set(cands.keys()), {"ID_Mat_Rag", "ID_Val_Goblet"})
        self.assertEqual(cands["ID_Mat_Rag"].observed_qty, 9)
        self.assertEqual(cands["ID_Mat_Rag"].stack_count, 2)
        self.assertEqual(cands["ID_Val_Goblet"].observed_qty, 1)

        held = dict(prev.held_items)
        self.assertIn("ID_Mat_Saltpetre", held)
        self.assertIn("ID_Junk_Scrap", held)
        self.assertIn("ID_Ammo_Heavy", held)

        # Profile switch blocks stale preview commit
        self.store.profiles.create("부캐", character_key="edmund", activate=True)
        with self.assertRaises(ValueError):
            commit_stock_sync(self.store, prev)
        self.store.profiles.switch(1)

        # Atomic commit updates ONLY high-confidence items; unseen Charcoal stays 7!
        changed = commit_stock_sync(self.store, prev)
        self.assertEqual(changed, 2)
        self.assertEqual(self.store.count("ID_Mat_Rag", "stash"), 9)
        self.assertEqual(self.store.count("ID_Val_Goblet", "stash"), 1)
        self.assertEqual(self.store.count("ID_Mat_Charcoal", "stash"), 7)  # Never zeroed!
        self.assertIsNone(self.store.count("ID_Mat_Saltpetre", "stash"))   # Held!

        # 1-click Undo restores exact prior stock
        place, restored = undo_last_stock_sync(self.store)
        self.assertEqual(place, "stash")
        self.assertEqual(restored, 2)
        self.assertEqual(self.store.count("ID_Mat_Rag", "stash"), 1)
        self.assertIsNone(self.store.count("ID_Val_Goblet", "stash"))
        self.assertEqual(self.store.count("ID_Mat_Charcoal", "stash"), 7)

    def test_local_rest_api_v080_endpoints_end_to_end(self):
        service = AssistantAPIService(self.store)
        fake_analysis = _make_analysis(
            "bag",
            [(0, 0, "ID_Mat_Rag", 3, 0.95, "v2_template", False, False, "")],
            screen_type="standalone_inventory",
        )
        service._inventory_capture_provider = lambda: (fake_analysis, "mock bag")
        service._quest_sync = AutoQuestSyncController(self.store, window_provider=lambda: None)

        server = create_local_api_server(service, host="127.0.0.1", port=0)
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            def call(method: str, path: str, body: dict | None = None):
                data = json.dumps(body).encode("utf-8") if body is not None else None
                req = urlreq.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=data,
                    method=method,
                    headers={"Content-Type": "application/json"},
                )
                with urlreq.urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))

            st, health = call("GET", "/api/health")
            self.assertEqual(st, 200)
            self.assertEqual(health["version"], APP_VERSION)
            self.assertRegex(APP_VERSION, r"^\d+\.\d+\.\d+")
            self.assertTrue(health["runtime"].get("db_revision"))

            # Auto quest sync when window inactive -> clean JSON response (no 500)
            st, qres = call("POST", "/api/quests/auto-sync", {})
            self.assertEqual(st, 200)
            self.assertFalse(qres["ok"])
            self.assertEqual(qres["skipped_reason"], "inactive_window")

            # Stock sync preview -> commit -> undo
            st, prev = call("POST", "/api/stash/sync-preview", {"place": "bag", "reset": True})
            self.assertEqual(st, 200)
            self.assertTrue(prev["ok"])
            self.assertEqual(prev["preview"]["candidates"][0]["observed_qty"], 3)

            st, com = call("POST", "/api/stash/sync-commit", {})
            self.assertEqual(st, 200)
            self.assertEqual(com["changed"], 1)
            self.assertEqual(self.store.count("ID_Mat_Rag", "bag"), 3)

            st, und = call("POST", "/api/stash/sync-undo", {})
            self.assertEqual(st, 200)
            self.assertEqual(und["restored"], 1)
            self.assertIsNone(self.store.count("ID_Mat_Rag", "bag"))
        finally:
            server.shutdown()
            server.server_close()
            service.close()


class TestV081LoggingSyncAndStability(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "v081.sqlite3"
        self.store = _seed_store(self.db_path, check_same_thread=False)
        self.addCleanup(self.store.db.close)

    def test_rotating_local_logger_writes_and_closes_cleanly(self):
        log_dir = Path(self.tmp.name) / "logs"
        try:
            path1 = setup_logging("test_desktop", log_dir=log_dir, install_hooks=False)
            path2 = setup_logging("test_desktop", log_dir=log_dir, install_hooks=False)
            self.assertEqual(path1, path2)
            get_logger("unit").info("v0.8.1 smoke log line")
            close_file_handlers()
            content = path1.read_text(encoding="utf-8")
            self.assertIn("v0.8.1 smoke log line", content)
        finally:
            close_file_handlers()

    def test_read_quests_from_bgr_non_parchment_uses_valid_kwarg_no_typeerror(self):
        # Regression: previously called read_field_tracker_bgr(already_cropped=True) -> TypeError
        dark = np.full((1080, 1920, 3), 12, dtype=np.uint8)
        stype, obs = read_quests_from_bgr(dark)
        self.assertEqual(stype, "not_tracker")
        self.assertEqual(obs, [])

    def test_cross_process_sqlite_data_version_syncs_web_service_immediately(self):
        # Simulate START.bat (store_desktop) and START_WEB.bat (store_web) sharing one SQLite WAL DB
        store_web = Store(self.db_path, check_same_thread=False)
        self.addCleanup(store_web.db.close)
        svc = AssistantAPIService(store_web)
        self.addCleanup(svc.close)

        # Warm web cache before desktop writes
        rev1 = svc.health()["runtime"]["db_revision"]
        s1 = svc.summary()
        self.assertEqual(s1["quests"]["active"], 0)
        self.assertEqual(svc.get_item("ID_Mat_Rag")["item"]["decision"]["kind"], "neutral")

        # Desktop process writes quest progress & stock directly to SQLite
        self.store.put("ID_Mat_Rag", "stash", 2)
        self.store.put("ID_Mat_Rag", "bag", 0)
        self.store.planner.set_state("[메인] 엘로이즈 · 꼭 필요한 것들", "in_progress", manual_confirmed=False, source="journal_ocr")

        # Web service must immediately detect PRAGMA data_version bump & invalidate stale cache!
        rev2 = svc.health()["runtime"]["db_revision"]
        self.assertNotEqual(rev1, rev2)
        s2 = svc.summary()
        self.assertEqual(s2["quests"]["active"], 1)
        dec_web = svc.get_item("ID_Mat_Rag")["item"]["decision"]
        self.assertEqual(dec_web["kind"], "essential")
        self.assertTrue(dec_web["has_active_quest"])

    @unittest.skipUnless(sys.platform == "win32", "Windows-only click-through toast verification")
    def test_overlay_toast_window_show_and_hide(self):
        root = tk.Tk()
        root.withdraw()
        try:
            toast = OverlayToastWindow(root)
            toast.show("[F9] 퀘스트 동기화 완료", bounds=(100, 100, 800, 600), color="#53F291", duration_ms=5000)
            root.update()
            self.assertTrue(toast.visible)
            toast.hide()
            self.assertFalse(toast.visible)
            toast.destroy()
        finally:
            root.destroy()

    def test_valuation_window_live_capture_runs_on_background_worker_thread(self):
        from valuation_ui import ValuationWindow

        root = tk.Tk()
        root.withdraw()
        try:
            dummy_app = SimpleNamespace(root=root, s=self.store, selected=None, stock_changed=lambda: None)
            win = ValuationWindow(dummy_app)
            win.win.withdraw()
            worker_threads = []
            fake_analysis = _make_analysis(
                "stash",
                [(0, 0, "ID_Mat_Rag", 5, 0.95, "v2_template", False, False, "")],
            )

            class FakeEng:
                def __init__(self):
                    self.library = SimpleNamespace(reload=lambda: None)

                def analyze_screen(self, _bgr, **_kw):
                    worker_threads.append(threading.current_thread().name)
                    return fake_analysis

            win._sync_engine = FakeEng()
            with patch(
                "valuation_ui.capture_live_inventory_bgr",
                return_value=(np.zeros((200, 200, 3), dtype=np.uint8), "ok"),
            ):
                win._run_live_capture_worker(allow_visible=True, avoid_rect=None)
                deadline = time.monotonic() + 3.0
                while win._sync_busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.02)
            self.assertEqual(worker_threads, ["InventorySyncWorker"])
            self.assertIsNotNone(win._sync_preview)
            self.assertEqual(win._sync_preview.candidates[0].observed_qty, 5)
            win.win.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
