"""v3.5.3 Regression Suite:
1. Top Compass Direction HUD (`core/dcomp_hud.py`, `compass_overlay.py`, `map_overlay.py`):
   - DirectComposition `IDCompositionVisual::SetEffect` vtable slot 10 + dedicated WNDCLASSEXW + LWA_ALPHA
     verified to composite visible pixels on Windows 11 while staying 100% click-through.
   - `CompassHudController` active-quest fallback when `player_pos is None` or leftover `Alt+C` (`show_quests=False`)
     with zero user pings/bookmarks, while preserving pings-only filtering whenever >=1 bookmark exists.
   - `detect_player_arrow_on_map` bright-parchment scarlet anti-aliased arrowhead detection (Sarlat Farm / Jacques Bridge).
2. Mastery Tier 4-8 Scrolled Tile Recognition (`games/hunger/growth_ocr.py`, `growth_seed.json`, `migrations.py`):
   - Exact Tier 4-8 row-width-verified grid slot mapping across Cunning, Physiology, and Survival.
   - Roman numeral OCR normalization (`1V`->`IV`, `V1`->`VI`, `V11`->`VII`, `V111`->`VIII`), row-width signature
     inference, hovered right-panel skill tier anchor, and bottom-clipped tile rejection.
3. Mastery Skull Overview (`mastery_overview`) Priority Badges & Build Prerequisite Propagation (`growth.py`, `growth_scan_overlay.py`):
   - Lv.45 high-level active-build prerequisite & tier-gate priority propagation (`기교 · 후각 0->5` ranked #1 for Bloodhound).
   - Resilient Skull Overview detection with 3 non-combat skull anchor backfill, prominent top directive banner,
     and right-panel single-digit points isolation (no false `0` from lower panel ornamental contours).
4. 152-Pin & 75-Landmark Sub-Pixel Map Calibration (`games/hunger/data/map_guides.json`).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
import unittest

import numpy as np

from compass_overlay import CompassHudController, build_compass_targets
from core.dcomp_hud import CompassVisualItem, DirectCompositionCompassPresenter
from core.dxgi_capture import SHARED_DXGI_CAPTURER
from core.game_data_loader import load_game_json
from core.map_bookmarks import COMPASS_SHOW_QUESTS_SETTING, SessionMapNavigationState, save_permanent_bookmark
from core.mastery_roadmap import build_full_mastery_roadmap
from core.overlay_engine import ArgbPainter, rgba_to_premultiplied_bgra
from games.hunger.growth_ocr import (
    _detect_mastery_tile_rows_dynamic,
    _detect_visible_tier_numbers,
    _normalize_roman_ocr_tokens,
    _read_mastery_points_from_right_panel,
    _scan_mastery_tile_grid_dynamic,
    scan_growth_screen_bgr,
)
from growth import GrowthGuide
from growth_scan_overlay import GrowthScanOverlayWindow
from map_overlay import detect_player_arrow_on_map
from quest_map_guide import QUEST_MAP_PINS
from store import Store


def _draw_mastery_tile(
    canvas: np.ndarray,
    x: int,
    y: int,
    size: int = 96,
    *,
    invested_gold: bool = False,
    selected_white: bool = False,
) -> None:
    border_col = (55, 185, 230) if invested_gold else (95, 92, 90)
    art_col = (48, 110, 125) if invested_gold else (42, 42, 44)
    canvas[y : y + size, x : x + size] = art_col
    bw = 5
    canvas[y : y + bw, x : x + size] = border_col
    canvas[y + size - bw : y + size, x : x + size] = border_col
    canvas[y : y + size, x : x + bw] = border_col
    canvas[y : y + size, x + size - bw : x + size] = border_col
    if selected_white:
        canvas[y : y + 2, x : x + size] = (245, 245, 245)
        canvas[y + size - 2 : y + size, x : x + size] = (245, 245, 245)
        canvas[y : y + size, x : x + 2] = (245, 245, 245)
        canvas[y : y + size, x + size - 2 : x + size] = (245, 245, 245)


class TestV353Fixes(unittest.TestCase):
    def test_dcomp_presenter_renders_visible_clickthrough_pixels_on_win32(self):
        if sys.platform != "win32":
            self.skipTest("Win32 DirectComposition test")
        p = ArgbPainter(160, 30)
        p.rounded_panel(0, 0, 159, 29, radius=4, fill="#FF00CC", fill_alpha=255, outline="#00FF66", outline_alpha=255, width=2)
        bgra = rgba_to_premultiplied_bgra(p.image)

        pres = DirectCompositionCompassPresenter(max_slots=2)
        self.addCleanup(pres.destroy)
        item = CompassVisualItem(
            pin_id="t_v353",
            pill_bgra=bgra,
            pill_surf_w=160,
            pill_surf_h=30,
            pill_hash=hash(bgra),
            pill_x=16.0,
            pill_y=10.0,
            opacity=1.0,
            has_tick=True,
            tick_x=96.0,
            tick_y=2.0,
            tick_color_hex="#53F291",
            is_aligned=True,
        )
        ok = pres.present_frame(strip_screen_rect=(180, 130, 200, 56), items=[item])
        self.assertTrue(ok)
        if not pres.available:
            self.skipTest("DirectComposition hardware unavailable on this VM")

        msg = wintypes.MSG()
        end = time.time() + 0.14
        while time.time() < end:
            while ctypes.windll.user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
                ctypes.windll.user32.TranslateMessage(ctypes.byref(msg))
                ctypes.windll.user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.015)

        pt = wintypes.POINT(240, 150)
        hit = int(ctypes.windll.user32.WindowFromPoint(pt) or 0)
        self.assertNotEqual(hit, int(pres._hwnd), "DComp overlay HWND must remain 100% click-through")

        bgr = None
        for _ in range(5):
            bgr, _ = SHARED_DXGI_CAPTURER.capture_with_info((180, 130, 200, 56))
            time.sleep(0.02)
        if bgr is not None:
            b, g, r = bgr[:, :, 0], bgr[:, :, 1], bgr[:, :, 2]
            mag_px = int(((r > 180) & (g < 80) & (b > 140)).sum())
            self.assertGreater(mag_px, 2000, "DComp SetEffect(slot 10) + LWA_ALPHA must render visible pixels")

    def _make_temp_store(self, db_name: str) -> Store:
        td_obj = tempfile.TemporaryDirectory()
        self.addCleanup(td_obj.cleanup)
        store = Store(Path(td_obj.name) / db_name)
        self.addCleanup(store.db.close)
        return store

    def test_compass_controller_center_and_zero_bookmark_quest_fallbacks(self):
        store = self._make_temp_store("compass_v353.sqlite3")
        nav = SessionMapNavigationState()
        sf_pin = next(p for p in QUEST_MAP_PINS if p.map_id == "sarlat_farm")
        with store.db:
            store.db.execute(
                "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source) "
                "VALUES(?, ?, 'in_progress', 1, 'manual')",
                (store.active_profile_id, sf_pin.quest_id),
            )
            # Simulate leftover persisted 'Alt+C' (pings-only = 0) from previous session
            store.set(COMPASS_SHOW_QUESTS_SETTING, "0")
        store.invalidate_caches()

        # Before any expedition map is opened -> still 0 targets (never activates in Chateau before map open)
        ctrl = CompassHudController(None, store, session_nav=nav)
        self.addCleanup(ctrl.destroy)
        self.assertEqual(ctrl._refresh_targets_if_needed(), [])

        # Map opened with player=offscreen AND 0 bookmarks AND leftover show_quests=False -> active quest still shows!
        nav.set_active_map("sarlat_farm")
        t_fallback = ctrl._refresh_targets_if_needed()
        self.assertGreaterEqual(len(t_fallback), 1)
        self.assertEqual(t_fallback[0].kind, "quest")
        self.assertIn("위치갱신", t_fallback[0].distance_text)

        # Once >=1 user ping/bookmark exists, pings-only (show_quests=False) isolates user pings cleanly
        nav.set_player_position("sarlat_farm", 0.50, 0.50)
        nav.add_temp_bookmark(map_id="sarlat_farm", nx=0.60, ny=0.55, label="내핑")
        t_pings_only = ctrl._refresh_targets_if_needed()
        self.assertEqual(len(t_pings_only), 1)
        self.assertEqual(t_pings_only[0].kind, "temp")

        # And default build_compass_targets(allow_center_fallback=False) keeps strict contract
        nav2 = SessionMapNavigationState()
        self.assertEqual(build_compass_targets(store, nav2), [])

    def test_player_arrow_detected_on_bright_sarlat_parchment(self):
        # Bright cream wheat-field parchment (R=218, G=206, B=182) + anti-aliased triangular scarlet arrowhead (R=228, G=140, B=126)
        frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        frame[28:1052, 448:1472] = (182, 206, 218)
        for dy in range(15):
            half_w = max(1, dy // 2)
            frame[519 + dy, 946 - half_w : 946 + half_w + 1] = (126, 140, 228)
        det = detect_player_arrow_on_map(frame, (0.0, 0.0, 1.0, 1.0), (448, 28, 1024, 1024))
        self.assertIsNotNone(det)
        assert det is not None
        self.assertAlmostEqual(det.nx, (946 - 448) / 1024.0, delta=0.012)
        self.assertAlmostEqual(det.ny, (526 - 28) / 1024.0, delta=0.012)

    def test_tier4_to_8_scrolled_mastery_recognition_and_roman_normalization(self):
        self.assertEqual(_normalize_roman_ocr_tokens("1V"), ["IV"])
        self.assertEqual(_normalize_roman_ocr_tokens("|V"), ["IV"])
        self.assertEqual(_normalize_roman_ocr_tokens("V1"), ["VI"])
        self.assertEqual(_normalize_roman_ocr_tokens("V11"), ["VII"])
        self.assertEqual(_normalize_roman_ocr_tokens("V111"), ["VIII"])

        store = self._make_temp_store("tier48.sqlite3")
        skills = [s for s in GrowthGuide(store).list_skills("mastery") if int(s["allocatable"])]

        # 1. Cunning scrolled to Tiers IV, V, VI ([3, 2, 2]) with garbled Roman '1V' AND clipped bottom noise at y=940
        frame_c = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        for cx in (420, 600, 780):
            _draw_mastery_tile(frame_c, cx, 220, 96, invested_gold=(cx == 600))  # Tier 4 col 1 = Sense of Smell maxed!
        for cx in (510, 690):
            _draw_mastery_tile(frame_c, cx, 430, 96, invested_gold=(cx == 690))  # Tier 5 col 1 = Fox Foot maxed!
        for cx in (510, 690):
            _draw_mastery_tile(frame_c, cx, 640, 96, invested_gold=False)        # Tier 6: Improved Smell, Sensitive Hearing
        # Clipped bottom tile overlapping '[뒤로]' zone (940 + 96 = 1036 > 0.885*1080) -> MUST be rejected!
        _draw_mastery_tile(frame_c, 510, 940, 96, invested_gold=True)

        rows_c = _detect_mastery_tile_rows_dynamic(frame_c)
        self.assertEqual([len(r) for r in rows_c], [3, 2, 2])
        garbled_boxes = [{"text": "1V", "x": 112, "y": 255, "w": 28, "h": 26}]
        self.assertEqual(_detect_visible_tier_numbers(rows_c, garbled_boxes, 1920, 1080, branch="cunning"), [4, 5, 6])

        nboxes_c, ranks_c, _ = _scan_mastery_tile_grid_dynamic(
            frame_c, "cunning", skills, garbled_boxes, "1V V V1", allow_badge_ocr=False
        )
        self.assertIn("mastery_cunning_sense_of_smell", nboxes_c)
        self.assertIn("mastery_cunning_fox_foot", nboxes_c)
        self.assertIn("mastery_cunning_sensitive_hearing", nboxes_c)
        self.assertEqual(ranks_c.get("mastery_cunning_sense_of_smell"), 5)
        self.assertEqual(ranks_c.get("mastery_cunning_fox_foot"), 5)
        # Never mis-mapped onto Tier 1 skills!
        self.assertNotIn("mastery_cunning_discerning", nboxes_c)

        # 2. Cunning scrolled to Tiers VI, VII, VIII ([2, 2, 2]) with ZERO Roman OCR boxes + hovered Bloodhound (Tier 7) on row 1!
        frame_c2 = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        for r_y, r_idx in ((220, 0), (440, 1), (660, 2)):
            for c_idx, cx in enumerate((510, 690)):
                _draw_mastery_tile(
                    frame_c2,
                    cx,
                    r_y,
                    96,
                    invested_gold=(r_idx == 2 and c_idx == 0),  # Hidden Sherpa maxed!
                    selected_white=(r_idx == 1 and c_idx == 1), # Bloodhound selected!
                )
        rp_boxes = [{"text": "블러드하운드", "x": 1350, "y": 210, "w": 160, "h": 34}]
        nboxes_c2, ranks_c2, hov_c2 = _scan_mastery_tile_grid_dynamic(
            frame_c2, "cunning", skills, rp_boxes, "블러드하운드", allow_badge_ocr=False
        )
        self.assertEqual(hov_c2, "mastery_cunning_bloodhound")
        self.assertIn("mastery_cunning_bloodhound", nboxes_c2)
        self.assertIn("mastery_cunning_hidden_sherpa", nboxes_c2)
        self.assertEqual(ranks_c2.get("mastery_cunning_hidden_sherpa"), 1)

        # 3a. Physiology scrolled to Tiers IV, V, VI ([2, 3, 2]) anchored by hovered Steel Spine (Tier 5) on row 1!
        frame_p = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        for cx in (510, 690):
            _draw_mastery_tile(frame_p, cx, 220, 96, invested_gold=(cx == 510))  # Oxygenation maxed!
        for cx in (420, 600, 780):
            _draw_mastery_tile(frame_p, cx, 440, 96, invested_gold=(cx == 420), selected_white=(cx == 420))  # Steel Spine maxed & hovered!
        for cx in (510, 690):
            _draw_mastery_tile(frame_p, cx, 660, 96, invested_gold=False)
        rp_phys = [{"text": "강철 척추", "x": 1350, "y": 210, "w": 150, "h": 34}]
        nboxes_p, ranks_p, hov_p = _scan_mastery_tile_grid_dynamic(
            frame_p, "physiology", skills, rp_phys, "강철 척추", allow_badge_ocr=False
        )
        self.assertEqual(hov_p, "mastery_phys_steel_spine")
        self.assertEqual(ranks_p.get("mastery_phys_oxygenation"), 5)
        self.assertEqual(ranks_p.get("mastery_phys_steel_spine"), 5)
        self.assertIn("mastery_phys_impervious", nboxes_p)

        # 3b. Physiology scrolled to bottom Tiers VI, VII, VIII ([2, 3, 1]) with ZERO OCR boxes -> unique width signature [6, 7, 8]!
        frame_p2 = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        for cx in (510, 690):
            _draw_mastery_tile(frame_p2, cx, 220, 96, invested_gold=(cx == 510))  # Impervious maxed!
        for cx in (420, 600, 780):
            _draw_mastery_tile(frame_p2, cx, 440, 96, invested_gold=False)       # Tier 7 (3 tiles)
        _draw_mastery_tile(frame_p2, 600, 660, 96, invested_gold=True)           # Tier 8 Capstone Tank maxed!
        nboxes_p2, ranks_p2, _ = _scan_mastery_tile_grid_dynamic(
            frame_p2, "physiology", skills, [], "", allow_badge_ocr=False
        )
        self.assertEqual(ranks_p2.get("mastery_phys_impervious"), 5)
        self.assertEqual(ranks_p2.get("mastery_phys_tank"), 1)

    def test_skull_overview_priority_prereq_propagation_and_overlay_banner(self):
        store = self._make_temp_store("skull_v353.sqlite3")
        pid = store.active_profile_id
        store.profiles.update(pid, character_key="gabriel", character_level=45, mastery_points=1)
        guide = GrowthGuide(store)
        # Custom build where Tier 7 '블러드하운드' (requires '후각 5랭크' + '기교 30pt') is the target step
        # WITHOUT explicitly listing '후각' in the build steps!
        custom_bid = guide.create_build(
            "채집 추적 커스텀",
            "#14B8A6",
            [
                ("mastery_cunning_discerning", 5, "수색 속도"),
                ("mastery_phys_iron_spine", 5, "가방 확장"),
                ("mastery_cunning_bloodhound", 1, "채집 자원 희귀도 식별"),
            ],
            activate=True,
            profile_id=pid,
        )
        self.assertTrue(custom_bid)

        # Reproduce Lv.45 profile with 19pt Cunning + 16pt Physiology = 35pt invested
        for sid, rk in (
            ("mastery_cunning_discerning", 5),
            ("mastery_cunning_sling", 1),
            ("mastery_cunning_alternate_escape", 1),
            ("mastery_cunning_softly_softly", 5),
            ("mastery_cunning_scavenge", 5),
            ("mastery_cunning_efficient", 1),
            ("mastery_cunning_pinpoint", 1),
            ("mastery_phys_iron_spine", 5),
            ("mastery_phys_endurance", 5),
            ("mastery_phys_rest", 1),
            ("mastery_phys_catching_breath", 5),
        ):
            guide.set_user_skill_rank(sid, rk, pid)

        plan = guide.compute_mastery_priority_plan(pid, remaining_points_override=1)
        self.assertIsNotNone(plan.next_overall)
        assert plan.next_overall is not None
        # Must automatically promote unlisted prerequisite '후각 (Sense of Smell)' in Cunning #1, NOT off-build Rest!
        self.assertEqual(plan.next_overall.branch, "cunning")
        self.assertEqual(plan.next_overall.skill_id, "mastery_cunning_sense_of_smell")
        top_branch = next(b for b in plan.branches if b.rank == 1)
        self.assertEqual(top_branch.branch, "cunning")

        # Skull Overview OCR where '기교' was missed by downscaled OCR (only '신체' + '생존' + '숙련 포인트' read)
        partial_skull_boxes = [
            {"text": "숙련", "x": 540, "y": 42, "w": 56, "h": 26},
            {"text": "신체", "x": 640, "y": 465, "w": 58, "h": 28},
            {"text": "생존", "x": 1120, "y": 465, "w": 58, "h": 28},
            {"text": "숙련 포인트", "x": 1480, "y": 430, "w": 130, "h": 28},
            {"text": "1", "x": 1530, "y": 475, "w": 24, "h": 36},
        ]
        res = scan_growth_screen_bgr(None, store, persist_scan=False, ocr_boxes_override=partial_skull_boxes)
        self.assertEqual(res.screen_kind, "mastery_overview")
        self.assertEqual(res.remaining_points, 1)
        for req_br in ("cunning", "physiology", "survival"):
            self.assertIn(req_br, res.branch_boxes)

        # Render GrowthScanOverlayWindow and verify top directive banner + 3 numbered badges exist on canvas
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        ov = GrowthScanOverlayWindow(root)
        self.addCleanup(ov.destroy)
        rm = build_full_mastery_roadmap(store, profile_id=pid, remaining_points_override=1)
        ov._result = res
        ov._roadmap = rm
        ov._bounds = (0, 0, 1920, 1080)
        ov._render()
        all_texts = [
            str(ov.canvas.itemcget(cid, "text"))
            for cid in ov.canvas.find_all()
            if ov.canvas.type(cid) == "text"
        ]
        joined_canvas = " | ".join(all_texts)
        self.assertIn("지금 찍을 1순위", joined_canvas)
        self.assertIn("후각", joined_canvas)
        self.assertIn("1순위 · 후각", joined_canvas)

    def test_calibrated_152_map_pins_and_app_js_line_budget(self):
        mg = load_game_json("hunger", "map_guides.json")
        pins = mg["quest_map_pins"]
        self.assertGreaterEqual(len(pins), 150)
        for p in pins:
            self.assertIn(p["map_id"], ("jacques_bridge", "sarlat_farm", "sombre_forest"))
            self.assertTrue(0.005 <= float(p["nx"]) <= 0.995, f"Out of bounds nx: {p}")
            self.assertTrue(0.005 <= float(p["ny"]) <= 0.995, f"Out of bounds ny: {p}")

        by_en = {(p["map_id"], p["title_en"]): p for p in pins}
        self.assertAlmostEqual(by_en[("sombre_forest", "Mountain Echo")]["nx"], 0.291, places=3)
        self.assertAlmostEqual(by_en[("sombre_forest", "Mountain Echo")]["ny"], 0.514, places=3)
        self.assertAlmostEqual(by_en[("sarlat_farm", "Wake the Pasture")]["nx"], 0.386, places=3)
        self.assertAlmostEqual(by_en[("sarlat_farm", "Wake the Pasture")]["ny"], 0.540, places=3)
        self.assertAlmostEqual(by_en[("jacques_bridge", "Crossing The Threshold")]["nx"], 0.339, places=3)

        hidden_cache_pins = [p for p in pins if p["map_id"] == "sombre_forest" and p["title_en"] == "The Hidden Cache"]
        self.assertEqual(len(hidden_cache_pins), 3)

        app_js = Path(__file__).resolve().parent / "web_ui" / "app.js"
        line_cnt = len(app_js.read_text(encoding="utf-8").splitlines())
        self.assertLess(line_cnt, 650)

    def test_korean_only_bitter_draught_alias_and_repeatable_daily_reactivation(self):
        import json
        from quest_ocr import ObservedQuest, apply_quest_sync, match_quest_observation, plan_quest_sync

        store = self._make_temp_store("bitter_pit_v353.sqlite3")
        with store.db:
            store.db.execute(
                """INSERT OR REPLACE INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
                   VALUES(?,?,?,?,?,?,?,?,?,?,1)""",
                (
                    "ID_Common_Bezoar",
                    "Bezoar",
                    "위석",
                    "위석",
                    "Generic",
                    "Uncommon",
                    120,
                    3,
                    "2",
                    json.dumps(["[일간] 피로 · 쓴 약 한 모금 ×1", "[메인] 피로 · 역병과 위석 ×3"], ensure_ascii=False),
                ),
            )
            # Simulate pure Korean-only patch user (NO bilingual quest_titles imported!)
            store.set("quest_titles", "{}")
        store.invalidate_caches()

        # 1. '쓴 물약' resolves 100% to '[일간] 피로 · 쓴 약 한 모금' without bilingual quest_titles
        obs_bitter = ObservedQuest(source="journal_ocr", title_raw="쓴 물약", giver_raw="PIRO")
        m_bitter = match_quest_observation(store, obs_bitter)
        self.assertEqual(m_bitter.confidence, "confirmed")
        self.assertEqual(m_bitter.matched_quest_id, "[일간] 피로 · 쓴 약 한 모금")

        # 2. Previously completed repeatable daily ('[탐험] 루이 · 투기장 챔피언' + '[일간] 피로 · 쓴 약 한 모금')
        #    re-activates to 'in_progress' when observed again on active Journal tab, while '[메인]' stays protected!
        store.set(
            "quest_titles",
            json.dumps({"tok_pit": {"ko": "투기장 챔피언", "en": "Pit Champion", "aliases": []}}, ensure_ascii=False),
        )
        store.planner.set_state("[탐험] 루이 · 투기장 챔피언", "completed", manual_confirmed=False, allow_unknown_quest=True)
        store.planner.set_state("[일간] 피로 · 쓴 약 한 모금", "completed", manual_confirmed=True)
        store.planner.set_state("[메인] 피로 · 역병과 위석", "completed", manual_confirmed=True)

        obs_list = [
            obs_bitter,
            ObservedQuest(source="journal_ocr", title_raw="투기장 챔피언", giver_raw="LOIIIS"),
            ObservedQuest(source="journal_ocr", title_raw="역병과 위석", giver_raw="PIRO"),
        ]
        prop = plan_quest_sync(store, obs_list, screen_type="journal")
        _batch, applied = apply_quest_sync(store, prop, apply_conflicts=False)
        self.assertEqual(applied, 2)
        j = store.planner.journal()
        self.assertEqual(j["[일간] 피로 · 쓴 약 한 모금"]["state"], "in_progress")
        self.assertEqual(j["[탐험] 루이 · 투기장 챔피언"]["state"], "in_progress")
        self.assertEqual(j["[탐험] 루이 · 투기장 챔피언"]["cadence"], "일간")
        # Main story quest MUST remain strictly protected as 'completed'
        self.assertEqual(j["[메인] 피로 · 역병과 위석"]["state"], "completed")


if __name__ == "__main__":
    unittest.main()
