"""v2.8.0 Regression & Feature Tests:
  1. Live GrowthScanOverlayController._finish_ok Mastery persistence fix (ocr_boxes_override + dynamic tile scan)
  2. 2nd-stage skill description numeric verifier (universal arrow `cur->nxt` & per-rank scaling `100%/20%=5`)
  3. Live Mastery click-triggered & Esc/Back auto-rescan classifier & lifecycle
  4. Automatic bag capacity (`18 -> 24 -> 29`) & stash capacity (`93/114`) scan, persistence & API wiring
"""

from __future__ import annotations

from pathlib import Path
import tempfile
import tkinter as tk
import unittest

import numpy as np

from auto_stock_sync import _parse_capacity_ratio, extract_inventory_capacities
from core.api_service import APP_VERSION, AssistantAPIService
from core.mastery_roadmap import build_full_mastery_roadmap
from games.hunger.growth_ocr import (
    _detect_mastery_branch_header,
    _infer_rank_from_description,
    _ocr_bgr_boxes,
    _read_mastery_points_from_right_panel,
    scan_growth_screen_bgr,
)
from growth import GrowthGuide
from growth_scan_overlay import GrowthScanOverlayController, classify_mastery_click_action
from stash_planner import get_stash_config, plan_stash_cleanup, record_observed_capacities
from store import Store


class TestV280LiveMasteryControllerAndDescriptionVerifier(unittest.TestCase):
    def test_version_is_2_8_0(self):
        ver = tuple(int(p) for p in APP_VERSION.split(".")[:3])
        self.assertGreaterEqual(ver, (2, 8, 0))

    def test_description_2nd_stage_arrow_and_per_rank_scaling(self):
        # 2A. Universal linear arrow formula (works for ANY linear skill without hardcoding!)
        rk, src = _infer_rank_from_description(
            "any_linear_skill", "장전봉을 사용하는 원거리 무기의 재장전 시간이 15% → 20% 감소합니다.", 5,
        )
        self.assertEqual(rk, 3)
        self.assertTrue(src.startswith("arrow:"))

        rk1, _ = _infer_rank_from_description("mastery_cunning_discerning", "식별 속도가 20% -> 40% 증가합니다.", 5)
        self.assertEqual(rk1, 1)

        rk4, _ = _infer_rank_from_description("mastery_phys_endurance", "달리기 기력 소모가 24% → 30% 감소합니다.", 5)
        self.assertEqual(rk4, 4)

        rk4_int, _ = _infer_rank_from_description("mastery_phys_iron_spine", "일반 아이템 수가 4 → 5 증가합니다.", 5)
        self.assertEqual(rk4_int, 4)

        # 2B. Per-rank scaling rate for single-value maxed descriptions
        rk_d5, src_d5 = _infer_rank_from_description(
            "mastery_cunning_discerning", "보관 용기 안 전리품의 식별 속도가 100% 증가합니다.", 5,
        )
        self.assertEqual(rk_d5, 5)
        self.assertTrue(src_d5.startswith("rate:"))

        rk_is5, _ = _infer_rank_from_description(
            "mastery_phys_iron_spine", "휴대할 수 있는 일반 아이템 수가 5 증가합니다.", 5,
        )
        self.assertEqual(rk_is5, 5)

        rk_e5, _ = _infer_rank_from_description(
            "mastery_phys_endurance", "달리기 스태미나 소모가 30% 감소합니다.", 5,
        )
        self.assertEqual(rk_e5, 5)

        # CRITICAL: Rank-0 preview shows `1 * per_rank` (e.g. Quaffing 0/5 shows '5%') -> MUST NOT guess rank 1!
        rk_q0, _ = _infer_rank_from_description(
            "mastery_surv_quaffing", "음식과 음료를 섭취하는 시간이 5% 감소합니다.", 5,
        )
        self.assertIsNone(rk_q0)

    def test_scan_growth_screen_uses_description_2nd_stage_when_badge_unavailable(self):
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "desc_v2.sqlite3")
            try:
                boxes = [
                    {"text": "기교", "x": 80, "y": 118, "w": 60, "h": 28},
                    {"text": "안모", "x": 1330, "y": 235, "w": 55, "h": 24},
                    {"text": "보관 용기 안 전리품의 식별 속도가 100% 증가합니다.", "x": 1330, "y": 280, "w": 420, "h": 24},
                    {"text": "숙련 포인트", "x": 1480, "y": 465, "w": 110, "h": 22},
                    {"text": "2", "x": 1560, "y": 510, "w": 22, "h": 24},
                ]
                res = scan_growth_screen_bgr(
                    None, st, persist_scan=True, ocr_boxes_override=boxes,
                )
                self.assertEqual(res.screen_kind, "mastery_branch")
                self.assertEqual(res.detected_branch, "cunning")
                # No badge pixels at all (bgr=None), yet 2nd-stage description formula recovers Discerning 5/5!
                self.assertEqual(res.scanned_skill_ranks.get("mastery_cunning_discerning"), 5)
                self.assertEqual(GrowthGuide(st).user_skill_ranks().get("mastery_cunning_discerning"), 5)
            finally:
                st.db.close()

    def test_live_controller_finish_ok_writes_ha_userskill_on_real_screenshots(self):
        shots = Path(r"D:\steam\userdata\33304713\760\remote\1752080\screenshots")
        f_cun = shots / "20261217222138_1.jpg"
        f_phy = shots / "20261217222141_1.jpg"
        if not (f_cun.is_file() and f_phy.is_file()):
            self.skipTest("Local Steam Mastery screenshots not present on this machine")
        from PIL import Image

        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "live_ctrl_v280.sqlite3")
            st.profiles.update(st.active_profile_id, character_key="gabriel", character_level=31, mastery_points=0)
            GrowthGuide(st).set_active_build("preset_gather_craft")
            root = tk.Tk()
            root.withdraw()
            try:
                ctrl = GrowthScanOverlayController(root, st)
                for p in (f_cun, f_phy):
                    bgr = np.array(Image.open(p).convert("RGB"))[:, :, ::-1].copy()
                    boxes = _ocr_bgr_boxes(bgr, scale=1, language="ko")
                    hdr = _detect_mastery_branch_header(bgr)
                    pts = _read_mastery_points_from_right_panel(bgr)
                    ctrl._generation += 1
                    ctrl._finish_ok(ctrl._generation, 999, (0, 0, 1920, 1080), bgr, boxes, pts, hdr_hint=hdr)

                ranks = GrowthGuide(st).user_skill_ranks()
                self.assertEqual(ranks.get("mastery_cunning_discerning"), 5)
                self.assertEqual(ranks.get("mastery_cunning_sling"), 1)
                self.assertEqual(ranks.get("mastery_cunning_alternate_escape"), 1)
                self.assertEqual(ranks.get("mastery_phys_iron_spine"), 5)
                self.assertEqual(ranks.get("mastery_phys_endurance"), 4)
                self.assertEqual(st.profiles.active().mastery_points, 2)

                rm = build_full_mastery_roadmap(st)
                self.assertEqual(rm.active_stage.branch, "physiology")
                self.assertEqual(rm.active_stage.skill_id, "mastery_phys_endurance")
                self.assertEqual(rm.active_stage.current_rank, 4)
                self.assertEqual(rm.active_stage.target_rank, 5)
                ctrl.destroy()
            finally:
                root.destroy()
                st.db.close()


class TestV280MasteryClickAndEscAutoRescan(unittest.TestCase):
    def test_classify_mastery_click_action_zones(self):
        wh = (1920, 1080)
        rects = [("cunning", 850, 260, 960, 300), ("physiology", 1040, 420, 1140, 460)]
        # Skull overview -> click branch label or skeleton body enters sub-branch
        self.assertEqual(classify_mastery_click_action("mastery_overview", (890, 280), wh, rects), ("enter_branch", 380))
        self.assertEqual(classify_mastery_click_action("mastery_overview", (620, 500), wh, rects), ("enter_branch", 380))
        # Outside right blank panel on skull overview -> None
        self.assertIsNone(classify_mastery_click_action("mastery_overview", (1680, 620), wh, rects))

        # Mastery sub-tree -> bottom-left '뒤로' button
        self.assertEqual(classify_mastery_click_action("mastery_branch", (110, 1010), wh), ("back_to_overview", 380))
        # Mastery sub-tree -> clicking tile or right-panel '강화' button
        self.assertEqual(classify_mastery_click_action("mastery_branch", (520, 280), wh), ("branch_interact", 340))
        self.assertEqual(classify_mastery_click_action("mastery_branch", (1520, 600), wh), ("branch_interact", 340))
        # Top menu tab switch
        self.assertEqual(classify_mastery_click_action("mastery_branch", (810, 45), wh), ("top_tab", 380))
        # Outside window bounds
        self.assertIsNone(classify_mastery_click_action("mastery_branch", (-10, 50), wh))

    def test_escape_inside_mastery_subbranch_hides_and_schedules_overview_rescan(self):
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "esc_rescan.sqlite3")
            root = tk.Tk()
            root.withdraw()
            try:
                ctrl = GrowthScanOverlayController(root, st)
                ctrl.overlay._visible = True
                ctrl._hwnd = 1234
                ctrl._bounds = (0, 0, 1920, 1080)

                # Inside Mastery sub-tree: Esc hides immediately & schedules Skull Overview rescan!
                ctrl._last_screen_kind = "mastery_branch"
                self.assertTrue(ctrl.is_in_mastery_subbranch())
                handled = ctrl.handle_escape_key()
                self.assertTrue(handled)
                self.assertFalse(ctrl.visible)
                self.assertIsNotNone(ctrl._rescan_job)
                ctrl._cancel_pending_rescan()

                # On Skull Overview: Esc hides cleanly with NO rescan scheduled
                ctrl.overlay._visible = True
                ctrl._last_screen_kind = "mastery_overview"
                self.assertFalse(ctrl.is_in_mastery_subbranch())
                handled_ov = ctrl.handle_escape_key()
                self.assertFalse(handled_ov)
                self.assertFalse(ctrl.visible)
                self.assertIsNone(ctrl._rescan_job)

                # Auto-triggered rescan landing on 'unknown' (menu exited) hides cleanly
                ctrl.overlay._visible = True
                ctrl._generation += 1
                blank = np.full((1080, 1920, 3), 18, dtype=np.uint8)
                ctrl._finish_ok(ctrl._generation, 1234, (0, 0, 1920, 1080), blank, [], None, auto_trigger=True, reason="esc_back_to_overview")
                self.assertFalse(ctrl.visible)

                # Full _start_scan background worker thread E2E test (catches any missing import or worker exception!)
                import time
                from unittest.mock import patch

                fake_frame = np.full((240, 360, 3), 20, dtype=np.uint8)
                with patch("growth_scan_overlay.capture_window_region_bgr_fast", return_value=fake_frame), patch(
                    "games.hunger.growth_ocr._ocr_bgr_boxes",
                    return_value=[
                        {"text": "기교", "x": 40, "y": 40, "w": 50, "h": 24},
                        {"text": "신체", "x": 120, "y": 40, "w": 50, "h": 24},
                        {"text": "생존", "x": 200, "y": 40, "w": 50, "h": 24},
                    ],
                ), patch("games.hunger.growth_ocr._read_mastery_points_from_right_panel", return_value=2):
                    ctrl._start_scan(1234, (0, 0, 360, 240), from_button=True, auto_trigger=False, reason="unit_worker_e2e")
                    deadline = time.monotonic() + 3.0
                    while ctrl._busy and time.monotonic() < deadline:
                        root.update()
                        time.sleep(0.02)
                    root.update()
                    self.assertFalse(ctrl._busy)
                    self.assertEqual(ctrl._last_screen_kind, "mastery_overview")
                ctrl.destroy()
            finally:
                root.destroy()
                st.db.close()


class TestV280BagAndStashCapacityAutoScan(unittest.TestCase):
    def test_record_observed_capacities_profile_isolation_idempotency_and_api(self):
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "bag_cap.sqlite3")
            try:
                p1 = st.active_profile_id
                p2 = st.profiles.create("부캐에바", character_key="eva").profile_id
                st.profiles.switch(p1)

                # Initial defaults
                cfg0 = get_stash_config(st, p1)
                self.assertEqual(cfg0["bag_capacity"], 18)
                self.assertIsNone(cfg0["bag_observed_used"])

                # Record upgraded bag (24 slots, 3 used) and upgraded stash (144 slots, 105 used)
                res = record_observed_capacities(
                    st, stash_capacity=144, stash_used=105, bag_capacity=24, bag_used=3,
                )
                self.assertEqual(res, {"stash_capacity": 144, "stash_used": 105, "bag_capacity": 24, "bag_used": 3})

                # Repeated identical call MUST do zero SQLite writes
                before_changes = st.db.total_changes
                record_observed_capacities(
                    st, stash_capacity=144, stash_used=105, bag_capacity=24, bag_used=3,
                )
                self.assertEqual(st.db.total_changes, before_changes)

                # Profile 2 stays isolated at default 18 / 114
                cfg_p2 = get_stash_config(st, p2)
                self.assertEqual(cfg_p2["bag_capacity"], 18)
                self.assertEqual(cfg_p2["capacity"], 114)

                # API & StashCleanupPlan expose bag_capacity, bag_observed_used, bag_free_slots
                plan = plan_stash_cleanup(st)
                self.assertEqual(plan.capacity, 144)
                self.assertEqual(plan.bag_capacity, 24)
                self.assertEqual(plan.bag_observed_used, 3)
                self.assertEqual(plan.bag_free_slots, 21)

                svc = AssistantAPIService(st)
                cl = svc.get_stash_cleanup()
                self.assertEqual(cl["bag_capacity"], 24)
                self.assertEqual(cl["bag_observed_used"], 3)
                self.assertEqual(cl["bag_free_slots"], 21)

                # Manual bag_capacity update via API works too (e.g. after Iron Spine +5 -> 29)
                upd = svc.update_stash_config({"bag_capacity": 29})
                self.assertEqual(upd["config"]["bag_capacity"], 29)
            finally:
                st.db.close()

    def test_parse_capacity_ratio_and_real_stash_screenshot(self):
        self.assertEqual(_parse_capacity_ratio("용량 93/114", min_cap=30, max_cap=1000), (93, 114))
        self.assertEqual(_parse_capacity_ratio("아이템 · 3/24", min_cap=4, max_cap=200), (3, 24))
        self.assertIsNone(_parse_capacity_ratio("50/10", min_cap=4, max_cap=200))

        sample = Path(r"D:\Hunger어시스턴트 툴\Import\창고\01 상단.png")
        if not sample.is_file():
            self.skipTest("Local stash sample image not present")
        from PIL import Image
        from vision_v2.engine import VisionV2Engine

        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "real_cap.sqlite3")
            try:
                bgr = np.array(Image.open(sample).convert("RGB"))[:, :, ::-1].copy()
                eng = VisionV2Engine(st, allow_ocr_fallback=False)
                an = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=False, read_qty=False)
                caps = extract_inventory_capacities(bgr, an, run_header_ocr=True)
                self.assertEqual(caps["stash_used"], 93)
                self.assertEqual(caps["stash_capacity"], 114)
                self.assertEqual(caps["bag_capacity"], 7)
            finally:
                st.db.close()


if __name__ == "__main__":
    unittest.main()
