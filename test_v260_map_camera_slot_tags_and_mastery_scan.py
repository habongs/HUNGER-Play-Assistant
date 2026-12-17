"""v2.6.0 Regression & Feature Tests:
  1. Map Overlay 2D Similarity Camera, Wide 16:9 Zoom Tracking, OCR Landmark Solver,
     Frozen-EXE Reference Map Discovery, and 4x Magnified Pin Preview Thumbnail.
  2. Full-Slot Overlay Colored Borders + 1-Char Tags ('직' Teal, '스' Lavender) on Calm
     Secondary Layer + Cohesive Hover Badges (Active/Future Quest & High-Value Priority Intact).
  3. Mastery 3x3 Visual Tile Rank Scanner (Gold/Padlock/Hollow-0), Description Fallback,
     Unsynced-Branch Guard (Never Falsely Nag Unscanned Branch), and Real Steam Regression.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import tkinter as tk
import unittest

import numpy as np

from core.api_service import APP_VERSION
from core.mastery_roadmap import build_full_mastery_roadmap
from economy import Economy
from full_slot_overlay import (
    FullSlotOverlayWindow,
    _SECONDARY_OVERLAY_TAGS,
    build_slot_marks,
)
from games.hunger.growth_ocr import (
    _classify_mastery_tile_bgr,
    _match_right_panel_skill_id,
    scan_growth_screen_bgr,
)
from growth import GrowthGuide
from growth_scan_overlay import GrowthScanOverlayWindow
import map_overlay as mo
from recommendation import COSMETIC_COLOR, FUTURE_COLOR, PROFESSION_COLOR, evaluate_item
from store import Store
from vision_v2.engine import IdentifiedSlot, ScreenAnalysis
from vision_v2.geometry import DetectedCell, DetectedGrid, GridGeometry
from vision_v2.matcher import MatchResult


def _seed_store(db_path: Path) -> Store:
    st = Store(db_path)
    items = [
        ("ID_Common_LeadOre", "Lead Ore", "납광석", "납광석", "Generic", "Common", 120, 10, "D", "[]"),
        ("ID_Uncommon_CopperOre", "Copper Ore", "구리 광석", "구리 광석", "Generic", "Uncommon", 350, 10, "C", "[]"),
        ("ID_Common_FilthyBritches", "Filthy Britches", "더러운 바지", "더러운 바지", "Generic", "Common", 150, 5, "D", "[]"),
        ("ID_Recipe_Outfitter_Knapsack", "Outfitter Recipe - Damp Knapsack", "복식 제작자의 제작법 - 축축한 배낭", "복식 제작자의 제작법 - 축축한 배낭", "Recipes", "Uncommon", 450, 1, "C", "[]"),
        ("ID_Recipe_Cosmetic_Noble", "Noble", "귀족", "귀족", "Recipes", "Rare", 900, 1, "B", "[]"),
        ("ID_Common_DampRag", "Damp Rag", "축축한 헝겊", "축축한 헝겊", "Generic", "Common", 60, 10, "D", '["[메인] 엘로이즈 · 꼭 필요한 것들 ×5"]'),
        ("ID_Mat_Saltpetre", "Saltpetre", "초석", "초석", "Generic", "Uncommon", 110, 20, "C", '["[메인] 루이 · 미래 화약 ×10"]'),
        ("ID_Val_Goblet", "Silver Goblet", "은잔", "은잔", "Valuables", "Rare", 1500, 1, "S", "[]"),
        ("ID_Junk_Pebble", "Pebble", "돌멩이", "돌멩이", "Generic", "Common", 10, 20, "D", "[]"),
    ]
    with st.db:
        st.db.executemany(
            "INSERT OR REPLACE INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,1)",
            items,
        )
    st.invalidate_caches()
    return st


def _make_analysis(item_ids: list[str]) -> ScreenAnalysis:
    cells: list[DetectedCell] = []
    ident: list[IdentifiedSlot] = []
    for col, iid in enumerate(item_ids):
        c = DetectedCell(
            x=40 + col * 84, y=140, w=80, h=80, row=0, col=col,
            empty=False, blocked=False, highlighted=False,
            border_contrast=24.0, interior_std=22.0, occluded=False, qty=2,
        )
        cells.append(c)
        ident.append(
            IdentifiedSlot(
                cell=c,
                region="stash",
                match=MatchResult(item_id=iid, score=0.95, margin=0.25, source="v2_template", uncertain=False),
                hint=None,
            )
        )
    grid = DetectedGrid(tuple(cells), (40, 140), 1, len(cells), 80, 80, 84, "stash")
    return ScreenAnalysis(
        screen_type="stash_split",
        geometry=GridGeometry(84, 80, 4, 1.0, 1.0),
        landmark=None,
        grids=(grid,),
        identified=tuple(ident),
        tooltip=None,
        elapsed_ms=11.0,
        total_slots=len(cells),
        occluded_slots=0,
    )


class TestV260MapCameraAndPinPreview(unittest.TestCase):
    def test_version_is_2_6_0(self):
        ver = tuple(int(p) for p in APP_VERSION.split(".")[:3])
        self.assertGreaterEqual(ver, (2, 6, 0))

    def test_map_camera_viewport_roundtrip_and_wide_zoom_rect_detection(self):
        # 1. MapCamera <-> viewport roundtrip
        cam = mo.MapCamera(tx=-260.0, ty=-210.0, sx=1500.0, sy=1460.0, score=0.91, method="fft")
        vp = cam.to_viewport(1920, 1080)
        cam2 = mo.MapCamera.from_viewport(vp, 1920, 1080, score=0.91)
        self.assertAlmostEqual(cam2.tx, cam.tx, delta=1.0)
        self.assertAlmostEqual(cam2.ty, cam.ty, delta=1.0)
        self.assertAlmostEqual(cam2.sx, cam.sx, delta=1.0)
        self.assertAlmostEqual(cam2.sy, cam.sy, delta=1.0)

        # Projection roundtrip matches camera math
        sx, sy, on = mo.project_norm_to_screen(0.735, 0.625, vp, (0, 0, 1920, 1080))
        self.assertTrue(on)
        self.assertAlmostEqual(sx, round(cam.tx + 0.735 * cam.sx), delta=2)
        self.assertAlmostEqual(sy, round(cam.ty + 0.625 * cam.sy), delta=2)
        nx, ny = mo.screen_to_norm_map((sx, sy), vp, (0, 0, 1920, 1080))
        self.assertAlmostEqual(nx, 0.735, delta=0.002)
        self.assertAlmostEqual(ny, 0.625, delta=0.002)

        # 2. Zoomed full-screen 16:9 parchment (aspect ~1.78) is ACCEPTED, while portrait Journal is REJECTED
        wide_map = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        wide_map[10:1070, 0:1920] = (172, 188, 198)  # Warm zoomed parchment spanning 16:9
        wrect = mo.detect_ingame_map_rect(wide_map)
        self.assertIsNotNone(wrect)
        self.assertGreaterEqual(wrect[2], 1800)
        self.assertGreaterEqual(wrect[3], 1000)

        journal = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        journal[140:930, 630:1246] = (170, 188, 205)
        self.assertIsNone(mo.detect_ingame_map_rect(journal))

    def test_synthetic_2d_similarity_camera_and_ocr_landmark_solver(self):
        # Build richly textured synthetic reference map (512x512) so 2D FFT locks cleanly
        rng = np.random.default_rng(42)
        ref_big = np.full((512, 512, 3), 182, dtype=np.uint8)
        for _ in range(160):
            x0 = int(rng.integers(10, 460))
            y0 = int(rng.integers(10, 460))
            rw = int(rng.integers(12, 48))
            rh = int(rng.integers(12, 48))
            shade = int(rng.integers(55, 145))
            ref_big[y0 : y0 + rh, x0 : x0 + rw] = (shade, shade + 8, shade + 14)
        ref_gray = mo.prepare_ref_map_gray(ref_big)

        # Simulate a 1.6x zoomed, panned 960x540 game viewport viewing norm [0.20..0.80, 0.25..0.5875]
        # True sx = 540 / 0.3375 = 1600? Let's keep aspect 1.0: crop (102:410, 128:301) -> resize to (960, 540)
        vx0, vy0, vw, vh = 0.20, 0.25, 0.60, 0.3375
        x0, x1 = int(round(vx0 * 512)), int(round((vx0 + vw) * 512))
        y0, y1 = int(round(vy0 * 512)), int(round((vy0 + vh) * 512))
        crop = ref_big[y0:y1, x0:x1]
        from core import vision_ops as cv2
        sim_frame = cv2.resize(crop, (960, 540), interpolation=cv2.INTER_LINEAR)

        cam = mo.estimate_map_camera(sim_frame, ref_gray, frame_size=(960, 540), ref_aspect=1.0)
        self.assertIsNotNone(cam)
        self.assertGreater(cam.score, 0.78)
        vp = cam.to_viewport(960, 540)
        self.assertAlmostEqual(vp[0], vx0, delta=0.025)
        self.assertAlmostEqual(vp[1], vy0, delta=0.025)
        self.assertAlmostEqual(vp[2], vw, delta=0.04)
        self.assertAlmostEqual(vp[3], vh, delta=0.04)

        # OCR Landmark Anchor Solver (2+ printed place-name boxes -> exact similarity camera!)
        true_tx, true_ty, true_sx, true_sy = -200.0, -140.0, 1500.0, 1460.0
        boxes = []
        for lm in mo.MAP_LANDMARKS["sarlat_farm"][:4]:
            cx = true_tx + lm["nx"] * true_sx
            cy = true_ty + lm["ny"] * true_sy
            boxes.append({"text": lm["label"], "x": int(cx - 40), "y": int(cy - 10), "w": 80, "h": 20})
        ocr_cam = mo.solve_camera_from_ocr_landmarks(boxes, "sarlat_farm", ref_aspect=1460.0 / 1500.0)
        self.assertIsNotNone(ocr_cam)
        self.assertAlmostEqual(ocr_cam.sx, true_sx, delta=15.0)
        self.assertAlmostEqual(ocr_cam.tx, true_tx, delta=12.0)
        self.assertAlmostEqual(ocr_cam.ty, true_ty, delta=12.0)

    def test_ref_dirs_include_frozen_exe_ancestors_and_pin_preview_thumbnail(self):
        cands = mo._candidate_ref_dirs()
        self.assertGreaterEqual(len(cands), 3)
        self.assertTrue(any(p.name == "지도" for p in cands))
        self.assertTrue(any(p.name == "maps" for p in cands))

        # Unknown map gracefully returns None
        dummy_pin = mo.ResolvedMapPin(
            quest_id="q", title_ko="t", title_en="t", giver="g", map_id="no_such_map",
            nx=0.5, ny=0.5, precision="exact", landmark_ko="l", landmark_en="l",
            summary_ko="s", status="in_progress", is_active=True, stock_lines=(), source_note="",
        )
        self.assertIsNone(mo.build_pin_preview_pil("no_such_map", dummy_pin))

        # When local Sarlat Farm reference map is present, preview renders crisp 236x136 inset
        if mo._find_ref_map_path("sarlat_farm") is not None:
            pin = mo.ResolvedMapPin(
                quest_id="[메인] 루이 · 귀족적인 악덕",
                title_ko="귀족적인 악덕",
                title_en="An Aristocratic Vice",
                giver="루이",
                map_id="sarlat_farm",
                nx=0.735,
                ny=0.625,
                precision="exact",
                landmark_ko="우는 처녀들의 예배당 남쪽 입구",
                landmark_en="Chapel of Weeping Virgins",
                summary_ko="예배당 남쪽 현관",
                status="in_progress",
                is_active=True,
                stock_lines=(),
                source_note="",
            )
            thumb = mo.build_pin_preview_pil("sarlat_farm", pin)
            self.assertIsNotNone(thumb)
            self.assertEqual(thumb.size, (236, 136))


class TestV260FullSlotProfessionAndSkinTags(unittest.TestCase):
    def test_full_slot_tags_emit_prof_and_skin_with_strict_quest_and_value_priority(self):
        with tempfile.TemporaryDirectory() as td:
            st = _seed_store(Path(td) / "slot_tags.sqlite3")
            try:
                prof = st.profiles.active()
                st.profiles.update(prof.profile_id, character_key="gabriel", character_level=24)
                Economy(st).set_equipped_professions([("수색꾼", 3), ("장비 장인", 2)], replace_slots=True)
                st.planner.set_state("[메인] 엘로이즈 · 꼭 필요한 것들", "in_progress", manual_confirmed=True)
                st.put("ID_Common_DampRag", "stash", 1)
                st.put("ID_Common_DampRag", "bag", 0)
                st.invalidate_caches()

                analysis = _make_analysis([
                    "ID_Common_DampRag",             # Active quest deficit -> Q!
                    "ID_Mat_Saltpetre",              # Future main quest -> 미
                    "ID_Val_Goblet",                 # High value -> ₩
                    "ID_Common_FilthyBritches",      # Cosmetic skin material -> 스
                    "ID_Recipe_Cosmetic_Noble",      # Cosmetic blueprint -> 스
                    "ID_Common_LeadOre",             # Equipped profession current-tier material -> 직
                    "ID_Uncommon_CopperOre",         # Equipped profession next-tier material -> 직
                    "ID_Recipe_Outfitter_Knapsack",  # Unlearned own-profession recipe -> 직
                    "ID_Junk_Pebble",                # Neutral junk -> skipped
                ])
                marks = build_slot_marks(st, analysis, (0, 0, 1920, 1080), high_price=1000, show_neutral=False)
                by_id = {m.item_id: m for m in marks}

                self.assertNotIn("ID_Junk_Pebble", by_id)
                self.assertEqual(by_id["ID_Common_DampRag"].tag, "Q!")
                self.assertEqual(by_id["ID_Mat_Saltpetre"].tag, "미")
                self.assertEqual(by_id["ID_Mat_Saltpetre"].color, FUTURE_COLOR)
                self.assertEqual(by_id["ID_Val_Goblet"].tag, "₩")
                self.assertEqual(by_id["ID_Common_FilthyBritches"].tag, "스")
                self.assertEqual(by_id["ID_Common_FilthyBritches"].color, COSMETIC_COLOR)
                self.assertEqual(by_id["ID_Recipe_Cosmetic_Noble"].tag, "스")
                self.assertEqual(by_id["ID_Common_LeadOre"].tag, "직")
                self.assertEqual(by_id["ID_Common_LeadOre"].color, PROFESSION_COLOR)
                self.assertEqual(by_id["ID_Uncommon_CopperOre"].tag, "직")
                self.assertEqual(by_id["ID_Uncommon_CopperOre"].color, PROFESSION_COLOR)
                self.assertEqual(by_id["ID_Recipe_Outfitter_Knapsack"].tag, "직")

                # Verify hover decision colors & badges align cohesively
                self.assertEqual(evaluate_item(st, "ID_Common_FilthyBritches").color, COSMETIC_COLOR)
                self.assertEqual(evaluate_item(st, "ID_Common_LeadOre").color, PROFESSION_COLOR)
                self.assertEqual(evaluate_item(st, "ID_Uncommon_CopperOre").badge, "직업(다음 등급)")

                # Marking recipe as already known removes its '직' slot highlight!
                st.save_pref("ID_Recipe_Outfitter_Knapsack", None, False, True)
                marks_after = build_slot_marks(st, analysis, (0, 0, 1920, 1080), high_price=1000)
                self.assertNotIn("ID_Recipe_Outfitter_Knapsack", {m.item_id for m in marks_after})

                # Secondary calm overlay layer holds '미', '스', '직'
                self.assertEqual(_SECONDARY_OVERLAY_TAGS, frozenset({"미", "스", "직"}))
                if sys.platform == "win32":
                    root = tk.Tk()
                    root.withdraw()
                    try:
                        ov = FullSlotOverlayWindow(root)
                        ov.show(marks, (0, 0, 1920, 1080))
                        root.update()
                        self.assertTrue(ov.visible)
                        ov.hide()
                        ov.destroy()
                    finally:
                        root.destroy()
            finally:
                st.db.close()


class TestV260Mastery3x3ScannerAndDynamicRoadmap(unittest.TestCase):
    def test_unsynced_branch_guard_prevents_false_nag_and_advances_once_synced(self):
        with tempfile.TemporaryDirectory() as td:
            st = _seed_store(Path(td) / "mastery.sqlite3")
            try:
                # Lv.24 with 2 remaining points and 0 synced ranks -> 13 unaccounted points spent!
                st.profiles.update(st.active_profile_id, character_key="gabriel", character_level=24, mastery_points=2)
                guide = GrowthGuide(st)
                guide.set_active_build("preset_gather_craft")

                rm_unsynced = build_full_mastery_roadmap(st)
                phys_bg = rm_unsynced.branch_guides["physiology"]
                self.assertTrue(phys_bg.switch_banner.startswith("⚠"))
                self.assertIn("미스캔", phys_bg.switch_banner)
                self.assertNotIn("안목 0→5", phys_bg.switch_banner)
                self.assertEqual(phys_bg.active_skill_id, "mastery_phys_iron_spine")

                # Once Cunning ranks are actually synced (Discerning 5/5, Sling 1/1, Alternate Escape 1/1):
                guide.set_user_skill_rank("mastery_cunning_discerning", 5)
                guide.set_user_skill_rank("mastery_cunning_sling", 1)
                guide.set_user_skill_rank("mastery_cunning_alternate_escape", 1)
                self.assertIn("cunning", guide.synced_branches())

                rm_synced = build_full_mastery_roadmap(st)
                self.assertEqual(rm_synced.active_stage.branch, "physiology")
                self.assertEqual(rm_synced.active_stage.skill_id, "mastery_phys_iron_spine")
                self.assertEqual(rm_synced.branch_guides["physiology"].switch_banner, "")
            finally:
                st.db.close()

    def test_synthetic_tile_classifier_and_right_panel_description_fallback(self):
        # 1. Uniform blank frame -> no_tile
        blank = np.full((103, 103, 3), 24, dtype=np.uint8)
        self.assertEqual(_classify_mastery_tile_bgr(blank, 5)[1], "no_tile")

        # 2. Gold ornate outer border -> maxed (5/5)
        gold_tile = np.full((103, 103, 3), 38, dtype=np.uint8)
        gold_tile[:6, :] = (60, 165, 210)     # BGR warm gold (H~22, S~180, V~210)
        gold_tile[-6:, :] = (60, 165, 210)
        gold_tile[:, :6] = (60, 165, 210)
        gold_tile[:, -6:] = (60, 165, 210)
        rk_g, st_g, gold_r, _ = _classify_mastery_tile_bgr(gold_tile, 5)
        self.assertEqual((rk_g, st_g), (5, "maxed"))
        self.assertGreater(gold_r, 0.5)

        # 3. Red padlock top-right -> locked (0)
        lock_tile = np.full((103, 103, 3), 30, dtype=np.uint8)
        lock_tile[:5, :] = (115, 115, 115)    # Silver border contrast
        lock_tile[-5:, :] = (115, 115, 115)
        lock_tile[:, :5] = (115, 115, 115)
        lock_tile[:, -5:] = (115, 115, 115)
        lock_tile[8:26, 78:94] = (75, 80, 190)  # Crimson padlock
        rk_l, st_l, _, _ = _classify_mastery_tile_bgr(lock_tile, 5)
        self.assertEqual((rk_l, st_l), (0, "locked"))

        # 4. Silver border + hollow white '0' in bottom-right badge -> zero (0)
        zero_tile = np.full((103, 103, 3), 26, dtype=np.uint8)
        zero_tile[:5, :] = (120, 120, 120)
        zero_tile[-5:, :] = (120, 120, 120)
        zero_tile[:, :5] = (120, 120, 120)
        zero_tile[:, -5:] = (120, 120, 120)
        # Draw hollow 6x8 white '0' inside badge (y:74..98, x:58..98)
        zero_tile[80:88, 74:80] = (235, 235, 235)
        zero_tile[82:86, 76:78] = (20, 20, 20)  # Hollow center!
        rk_z, st_z, _, _ = _classify_mastery_tile_bgr(zero_tile, 5)
        self.assertEqual((rk_z, st_z), (0, "zero"))

        # 5. Right-panel description fallback recovers Discerning even when OCR drops '안목' -> '안모'
        with tempfile.TemporaryDirectory() as td:
            st = _seed_store(Path(td) / "desc.sqlite3")
            try:
                guide = GrowthGuide(st)
                skills = [s for s in guide.list_skills("mastery") if int(s["allocatable"])]
                boxes = [
                    {"text": "안모", "x": 1330, "y": 235, "w": 45, "h": 22},
                    {"text": "보관 용기 안 전리품의 식별 속도가 100% 증가합니다.", "x": 1330, "y": 280, "w": 420, "h": 22},
                ]
                self.assertEqual(_match_right_panel_skill_id(boxes, 1920, 1080, skills), "mastery_cunning_discerning")
            finally:
                st.db.close()

    def test_real_steam_cunning_screenshot_reads_all_9_tiles_and_advances_roadmap(self):
        shot = Path(r"D:\steam\userdata\33304713\760\remote\1752080\screenshots\20261217212453_1.jpg")
        if not shot.is_file():
            self.skipTest("Local Steam Mastery screenshot not present on this machine")
        from PIL import Image

        bgr = np.array(Image.open(shot).convert("RGB"))[:, :, ::-1].copy()
        with tempfile.TemporaryDirectory() as td:
            st = _seed_store(Path(td) / "real_mastery.sqlite3")
            try:
                st.profiles.update(st.active_profile_id, character_key="gabriel", character_level=24, mastery_points=0)
                guide = GrowthGuide(st)
                guide.set_active_build("preset_gather_craft")

                res = scan_growth_screen_bgr(bgr, st, persist_scan=True)
                self.assertEqual(res.screen_kind, "mastery_branch")
                self.assertEqual(res.detected_branch, "cunning")
                self.assertEqual(res.remaining_points, 2)
                self.assertEqual(len(res.node_boxes), 9)
                self.assertEqual(res.scanned_skill_ranks["mastery_cunning_discerning"], 5)
                self.assertEqual(res.scanned_skill_ranks["mastery_cunning_sling"], 1)
                self.assertEqual(res.scanned_skill_ranks["mastery_cunning_alternate_escape"], 1)
                for zero_sid in (
                    "mastery_cunning_softly_softly",
                    "mastery_cunning_scavenge",
                    "mastery_cunning_efficient",
                    "mastery_cunning_money_grubber",
                    "mastery_cunning_sneaky",
                    "mastery_cunning_pinpoint",
                ):
                    self.assertEqual(res.scanned_skill_ranks[zero_sid], 0, f"{zero_sid} must be 0")

                rm = build_full_mastery_roadmap(st)
                self.assertEqual(rm.active_stage.branch, "physiology")
                self.assertEqual(rm.active_stage.skill_id, "mastery_phys_iron_spine")

                if sys.platform == "win32":
                    root = tk.Tk()
                    root.withdraw()
                    try:
                        ov = GrowthScanOverlayWindow(root)
                        ov.show(res, (0, 0, 1920, 1080), roadmap=rm)
                        root.update()
                        self.assertTrue(ov.visible)
                        ov.destroy()
                    finally:
                        root.destroy()
            finally:
                st.db.close()


if __name__ == "__main__":
    unittest.main()
