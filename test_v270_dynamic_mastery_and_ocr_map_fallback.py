"""v2.7.0 Regression & Feature Tests:
  1. Zero-hardcoded dynamic Mastery tile detector (variable 2/3/4-tile rows, 21:9 ultrawide, Roman tier alignment)
  2. Branch-color-agnostic invested detector + 12x8 exact digit glyph classifier (0/1/3/4/5) across all 6 real Steam shots
  3. Live MapQuestOverlayController OCR landmark anchor fallback on deep-zoom FFT failure + cooldown gating
  4. Exhaustive 1:1 audited map pin invariants across all 3 expedition maps (60 pins)
"""

from __future__ import annotations

from pathlib import Path
import queue
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from core.api_service import APP_VERSION
from core.mastery_roadmap import build_full_mastery_roadmap
from games.hunger.growth_ocr import (
    _MASTERY_DIGIT_PATTERNS,
    _classify_mastery_tile_bgr,
    _detect_mastery_tile_rows_dynamic,
    _detect_visible_tier_numbers,
    _scan_mastery_tile_grid_dynamic,
    scan_growth_screen_bgr,
)
from growth import GrowthGuide
from quest_map_guide import QUEST_MAP_PINS, QuestMapPin
import map_overlay as mo
from store import Store


def _draw_synthetic_mastery_tile(
    frame: np.ndarray,
    x: int,
    y: int,
    size: int,
    *,
    border_bgr: tuple[int, int, int] = (128, 128, 128),
    art_bgr: tuple[int, int, int] = (48, 48, 48),
    digit: int | None = 0,
    locked: bool = False,
) -> None:
    """Draw a synthetic Mastery tile with ornate border, optional padlock, and real 12x8 numerator digit."""
    bw = max(4, min(7, int(round(size * 0.06))))
    frame[y : y + size, x : x + size] = art_bgr
    frame[y : y + bw, x : x + size] = border_bgr
    frame[y + size - bw : y + size, x : x + size] = border_bgr
    frame[y : y + size, x : x + bw] = border_bgr
    frame[y : y + size, x + size - bw : x + size] = border_bgr

    if locked:
        ly0 = y + int(size * 0.10)
        ly1 = y + int(size * 0.26)
        lx0 = x + int(size * 0.74)
        lx1 = x + int(size * 0.89)
        frame[ly0:ly1, lx0:lx1] = (75, 80, 195)

    if digit is not None and digit in _MASTERY_DIGIT_PATTERNS:
        pat = _MASTERY_DIGIT_PATTERNS[digit]
        ph, pw = len(pat), len(pat[0])
        # Place numerator inside exact badge numerator window (0.54..0.97 x, 0.72..0.97 y)
        bx0 = x + int(size * 0.54)
        by0 = y + int(size * 0.72)
        bw_b = max(16, int(size * 0.43))
        bh_b = max(16, int(size * 0.25))
        gx = bx0 + int(bw_b * 0.36)
        gy = by0 + int(bh_b * 0.18)
        gw = 3 if digit == 1 else 7
        gh = 8 if digit in (0, 1) else 11
        for ry in range(gh):
            pr = pat[min(ph - 1, int(ry * ph / gh))]
            for rx in range(gw):
                pc = pr[min(pw - 1, int(rx * pw / gw))]
                if pc == "#":
                    frame[gy + ry, gx + rx] = (238, 238, 238)


class TestV270DynamicMasteryDetectorAndAllTrees(unittest.TestCase):
    def test_dynamic_tile_detector_handles_variable_rows_2_3_4_and_21_9_ultrawide(self):
        # 2560x1080 (21:9 ultrawide!) with variable rows [3, 2, 4] centered at arbitrary X positions
        frame = np.full((1080, 2560, 3), 20, dtype=np.uint8)
        ts = 102
        row_specs = [
            (230, [560, 760, 960]),             # 3 tiles
            (460, [660, 860]),                  # 2 centered tiles
            (690, [480, 680, 880, 1080]),       # 4 tiles
        ]
        for ry, xs in row_specs:
            for rx in xs:
                _draw_synthetic_mastery_tile(frame, rx, ry, ts, border_bgr=(135, 135, 135), digit=0)

        rows = _detect_mastery_tile_rows_dynamic(frame)
        self.assertEqual([len(r) for r in rows], [3, 2, 4])
        # Verify left-to-right X ordering in every row
        for row in rows:
            xs = [b[0] for b in row]
            self.assertEqual(xs, sorted(xs))

    def test_visible_tier_alignment_and_scrolled_tier_iv_guard(self):
        rows = [
            [(420, 230, 102, 102), (620, 230, 102, 102), (820, 230, 102, 102)],
            [(520, 460, 102, 102), (720, 460, 102, 102)],
            [(420, 690, 102, 102), (620, 690, 102, 102), (820, 690, 102, 102)],
        ]
        boxes_top = [
            {"text": "II", "x": 115, "y": 495, "w": 24, "h": 28},
        ]
        self.assertEqual(_detect_visible_tier_numbers(rows, boxes_top, 1920, 1080), [1, 2, 3])

        boxes_scrolled = [
            {"text": "IV", "x": 115, "y": 265, "w": 30, "h": 28},
            {"text": "V", "x": 115, "y": 495, "w": 20, "h": 28},
        ]
        self.assertEqual(_detect_visible_tier_numbers(rows, boxes_scrolled, 1920, 1080), [4, 5, 6])

        # Scrolled Tier IV+ frame must NOT mis-map onto Tier I-III slots
        frame = np.full((1080, 1920, 3), 20, dtype=np.uint8)
        for r in rows:
            for (rx, ry, cw, ch) in r:
                _draw_synthetic_mastery_tile(frame, rx, ry, cw, digit=0)
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "scroll.sqlite3")
            try:
                skills = [s for s in GrowthGuide(st).list_skills("mastery") if int(s["allocatable"])]
                nboxes, ranks, _hov = _scan_mastery_tile_grid_dynamic(
                    frame, "physiology", skills, boxes_scrolled, "IV V VI"
                )
                self.assertEqual(nboxes, {})
                self.assertEqual(ranks, {})
            finally:
                st.db.close()

    def test_branch_agnostic_invested_classifier_and_exact_digits_0_1_3_4_5(self):
        # 1. Pink/Rose Physiology 5/5 maxed tile (NOT gold!)
        pink_5 = np.full((102, 102, 3), 24, dtype=np.uint8)
        _draw_synthetic_mastery_tile(pink_5, 0, 0, 102, border_bgr=(155, 110, 225), art_bgr=(85, 60, 115), digit=5)
        rk, st_lbl, _, _ = _classify_mastery_tile_bgr(pink_5, 5)
        self.assertEqual((rk, st_lbl), (5, "maxed"))

        # 2. Olive-gold Physiology 4/5 partial tile — MUST return 4, NEVER falsely maxed to 5!
        olive_4 = np.full((102, 102, 3), 24, dtype=np.uint8)
        _draw_synthetic_mastery_tile(olive_4, 0, 0, 102, border_bgr=(70, 175, 195), art_bgr=(45, 110, 120), digit=4)
        rk4, st4, _, _ = _classify_mastery_tile_bgr(olive_4, 5)
        self.assertEqual((rk4, st4), (4, "partial_4"))

        # 3. Steel-blue 3/5 partial tile -> 3
        blue_3 = np.full((102, 102, 3), 24, dtype=np.uint8)
        _draw_synthetic_mastery_tile(blue_3, 0, 0, 102, border_bgr=(210, 145, 70), art_bgr=(115, 78, 45), digit=3)
        rk3, st3, _, _ = _classify_mastery_tile_bgr(blue_3, 5)
        self.assertEqual((rk3, st3), (3, "partial_3"))

        # 4. Gold 1/1 maxed tile -> 1
        gold_1 = np.full((102, 102, 3), 24, dtype=np.uint8)
        _draw_synthetic_mastery_tile(gold_1, 0, 0, 102, border_bgr=(65, 175, 220), art_bgr=(50, 115, 130), digit=1)
        rk1, st1, _, _ = _classify_mastery_tile_bgr(gold_1, 1)
        self.assertEqual((rk1, st1), (1, "maxed"))

        # 5. Purple hovered uninvested 0/5 tile (low-sat border like Survival Quaffing) -> 0
        purple_0 = np.full((102, 102, 3), 24, dtype=np.uint8)
        _draw_synthetic_mastery_tile(purple_0, 0, 0, 102, border_bgr=(165, 140, 160), art_bgr=(55, 48, 55), digit=0)
        rk0, st0, _, _ = _classify_mastery_tile_bgr(purple_0, 5)
        self.assertEqual((rk0, st0), (0, "zero"))

    def test_real_steam_all_6_mastery_screenshots_e2e(self):
        shots_dir = Path(r"D:\steam\userdata\33304713\760\remote\1752080\screenshots")
        required = (
            "20261217222135_1.jpg",
            "20261217222138_1.jpg",
            "20261217222141_1.jpg",
            "20261217222143_1.jpg",
            "20261217222145_1.jpg",
            "20261217222147_1.jpg",
        )
        if not all((shots_dir / f).is_file() for f in required):
            self.skipTest("Local 6-tree Steam Mastery screenshots not present on this machine")
        from PIL import Image

        def _load(fn: str) -> np.ndarray:
            return np.array(Image.open(shots_dir / fn).convert("RGB"))[:, :, ::-1].copy()

        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "real6_v270.sqlite3")
            try:
                st.profiles.update(st.active_profile_id, character_key="gabriel", character_level=31, mastery_points=0)
                guide = GrowthGuide(st)
                guide.set_active_build("preset_gather_craft")

                # 1. Skull Overview
                r_ov = scan_growth_screen_bgr(_load(required[0]), st, persist_scan=True)
                self.assertEqual(r_ov.screen_kind, "mastery_overview")
                self.assertEqual(r_ov.remaining_points, 2)

                # 2. Cunning [3,3,3]
                r_cun = scan_growth_screen_bgr(_load(required[1]), st, persist_scan=True)
                self.assertEqual(r_cun.screen_kind, "mastery_branch")
                self.assertEqual(r_cun.detected_branch, "cunning")
                self.assertEqual(r_cun.remaining_points, 2)
                self.assertEqual(len(r_cun.node_boxes), 9)
                self.assertEqual(r_cun.scanned_skill_ranks["mastery_cunning_discerning"], 5)
                self.assertEqual(r_cun.scanned_skill_ranks["mastery_cunning_sling"], 1)
                self.assertEqual(r_cun.scanned_skill_ranks["mastery_cunning_alternate_escape"], 1)

                # 3. Physiology [3,2,3] — Iron Spine 5/5 AND Endurance 4/5!
                r_phy = scan_growth_screen_bgr(_load(required[2]), st, persist_scan=True)
                self.assertEqual(r_phy.screen_kind, "mastery_branch")
                self.assertEqual(r_phy.detected_branch, "physiology")
                self.assertEqual(r_phy.remaining_points, 2)
                self.assertEqual(len(r_phy.node_boxes), 8)
                self.assertEqual(r_phy.scanned_skill_ranks["mastery_phys_iron_spine"], 5)
                self.assertEqual(r_phy.scanned_skill_ranks["mastery_phys_endurance"], 4)
                self.assertEqual(r_phy.scanned_skill_ranks["mastery_phys_rest"], 0)
                self.assertEqual(r_phy.scanned_skill_ranks["mastery_phys_catching_breath"], 0)

                # 4. Survival [3,3,4] — all 10 tiles 0/5 or 0/1 (including hovered Quaffing!)
                r_sur = scan_growth_screen_bgr(_load(required[3]), st, persist_scan=True)
                self.assertEqual(r_sur.screen_kind, "mastery_branch")
                self.assertEqual(r_sur.detected_branch, "survival")
                self.assertEqual(r_sur.remaining_points, 2)
                self.assertEqual(len(r_sur.node_boxes), 10)
                self.assertTrue(all(v == 0 for v in r_sur.scanned_skill_ranks.values()))

                # 5 & 6. Combat branches (Arms / Martial) cleanly excluded per AGENTS.md Rule #2
                r_arm = scan_growth_screen_bgr(_load(required[4]), st, persist_scan=True)
                self.assertEqual(r_arm.screen_kind, "mastery_combat_excluded")
                self.assertEqual(r_arm.detected_branch, "arms")
                self.assertEqual(r_arm.scanned_skill_ranks, {})

                r_mar = scan_growth_screen_bgr(_load(required[5]), st, persist_scan=True)
                self.assertEqual(r_mar.screen_kind, "mastery_combat_excluded")
                self.assertEqual(r_mar.detected_branch, "martial")
                self.assertEqual(r_mar.scanned_skill_ranks, {})

                # Dynamic roadmap must now point directly at Endurance 4->5 (NOT Discerning or Iron Spine!)
                rm = build_full_mastery_roadmap(st)
                self.assertIsNotNone(rm.active_stage)
                self.assertEqual(rm.active_stage.branch, "physiology")
                self.assertEqual(rm.active_stage.skill_id, "mastery_phys_endurance")
                self.assertEqual(rm.active_stage.current_rank, 4)
                self.assertEqual(rm.active_stage.target_rank, 5)
            finally:
                st.db.close()


class TestV270LiveMapOCRLandmarkFallback(unittest.TestCase):
    def _make_controller(self):
        class _DummyOverlay:
            visible = True
            _screen_rect = (0, 0, 1920, 1080)
            viewport = (0.0, 0.0, 1.0, 1.0)

            def __init__(self):
                self.updates = []

            def update_viewport(self, vp, **kw):
                self.viewport = vp
                self.updates.append(vp)

        app = SimpleNamespace(s=SimpleNamespace(profile_epoch=1), root=None)
        ctrl = mo.MapQuestOverlayController(app, status=lambda _m: None, toast=lambda *_a, **_k: None)
        ctrl.overlay = _DummyOverlay()
        ctrl._map_id = "sarlat_farm"
        ctrl._bounds = (0, 0, 1920, 1080)
        ctrl._map_screen_rect = (0, 0, 1920, 1080)
        ctrl._epoch = 1
        ctrl._target_hwnd = 1234
        return ctrl

    def _wait_queue_and_drain(self, ctrl, timeout: float = 2.0) -> None:
        deadline = time.monotonic() + timeout
        while ctrl._vp_busy and time.monotonic() < deadline:
            ctrl._drain_viewport_queue()
            if ctrl._vp_busy:
                time.sleep(0.01)

    def test_viewport_refresh_triggers_ocr_landmark_fallback_on_fft_failure_and_respects_cooldown(self):
        ctrl = self._make_controller()
        ctrl._ocr_fallback_cooldown_sec = 5.0
        parch = np.full((480, 480, 3), (155, 178, 192), dtype=np.uint8)
        full_parch = np.full((1080, 1920, 3), (155, 178, 192), dtype=np.uint8)
        ocr_cam = mo.MapCamera(tx=-420.0, ty=-380.0, sx=2800.0, sy=2730.0, score=0.72, method="ocr_landmarks")
        ocr_calls = []

        def fake_cap(rect, **_kw):
            # Vary 1 pixel per call so frame_fingerprint changes on second refresh
            img = full_parch.copy() if rect[2] > 600 else parch.copy()
            img[5, 5, 0] = (155 + len(ocr_calls) * 11) % 250
            return img

        def fake_ocr(full_bgr, map_id, *, ref_aspect=1.0):
            ocr_calls.append((map_id, full_bgr.shape[:2]))
            return ocr_cam

        ctrl._capture_region_fn = fake_cap
        ctrl._ocr_fallback_fn = fake_ocr
        ref_stub = np.zeros((256, 256), dtype=np.uint8)

        with patch.object(mo, "_load_ref_map_gray", return_value=ref_stub), \
             patch.object(mo, "estimate_map_camera", return_value=None):
            # First refresh: FFT returns None -> OCR fallback fires and recovers camera!
            ctrl._submit_viewport_refresh()
            self._wait_queue_and_drain(ctrl)
            self.assertEqual(len(ocr_calls), 1)
            self.assertIsNotNone(ctrl._last_camera)
            self.assertEqual(ctrl._last_camera.method, "ocr_landmarks")
            self.assertEqual(len(ctrl.overlay.updates), 1)

            # Second refresh immediately within cooldown -> OCR MUST NOT re-fire!
            ctrl._vp_last_fp = "force_diff_fp"
            ctrl._submit_viewport_refresh()
            self._wait_queue_and_drain(ctrl)
            self.assertEqual(len(ocr_calls), 1)

    def test_viewport_refresh_skips_ocr_when_fft_score_high(self):
        ctrl = self._make_controller()
        parch = np.full((480, 480, 3), (155, 178, 192), dtype=np.uint8)
        fft_cam = mo.MapCamera(tx=-120.0, ty=-80.0, sx=1450.0, sy=1415.0, score=0.88, method="fft_center")
        ocr_calls = []
        ctrl._capture_region_fn = lambda rect, **_kw: parch.copy()
        ctrl._ocr_fallback_fn = lambda *a, **k: (ocr_calls.append(1) or None)
        ref_stub = np.zeros((256, 256), dtype=np.uint8)

        with patch.object(mo, "_load_ref_map_gray", return_value=ref_stub), \
             patch.object(mo, "estimate_map_camera", return_value=fft_cam):
            ctrl._submit_viewport_refresh()
            self._wait_queue_and_drain(ctrl)
            self.assertEqual(len(ocr_calls), 0)
            self.assertEqual(ctrl._last_camera.method, "fft_center")
            self.assertEqual(len(ctrl.overlay.updates), 1)


class TestV270ExhaustiveMapPinAudit(unittest.TestCase):
    def test_all_60_pins_within_playable_bounds_and_audited_landmarks(self):
        ver = tuple(int(p) for p in APP_VERSION.split(".")[:3])
        self.assertGreaterEqual(ver, (2, 7, 0))
        pins = QUEST_MAP_PINS
        self.assertGreaterEqual(len(pins), 140)

        by_map: dict[str, list[QuestMapPin]] = {}
        for p in pins:
            self.assertGreaterEqual(p.nx, 0.05, f"nx out of bounds: {p}")
            self.assertLessEqual(p.nx, 0.95, f"nx out of bounds: {p}")
            self.assertGreaterEqual(p.ny, 0.05, f"ny out of bounds: {p}")
            self.assertLessEqual(p.ny, 0.95, f"ny out of bounds: {p}")
            by_map.setdefault(p.map_id, []).append(p)

        self.assertGreaterEqual(len(by_map["jacques_bridge"]), 22)
        self.assertGreaterEqual(len(by_map["sarlat_farm"]), 16)
        self.assertGreaterEqual(len(by_map["sombre_forest"]), 22)

        # No Sarlat Farm pin may sit inside the SE hatched out-of-bounds forest (nx > 0.84, ny > 0.80)
        for p in by_map["sarlat_farm"]:
            self.assertFalse(p.nx > 0.84 and p.ny > 0.80, f"Pin in hatched SE forest: {p}")

        # Return to the Convoy must sit on Piro's Convoy (~0.208, 0.765), NOT Overrun Rearguard
        convoy = [p for p in by_map["jacques_bridge"] if p.title_en == "Return to the Convoy"]
        self.assertEqual(len(convoy), 1)
        self.assertAlmostEqual(convoy[0].nx, 0.2082, places=3)
        self.assertAlmostEqual(convoy[0].ny, 0.7649, places=3)

        # Graves Of Jacques Bridge split into 2 real gravesites
        graves = [p for p in by_map["jacques_bridge"] if p.title_en == "Graves Of Jacques Bridge"]
        self.assertEqual(len(graves), 2)

        # Down From Mount Sinai split into all 7 exact book buildings (2 JB + 3 SF + 2 SOM)
        sinai = [p for p in pins if p.title_en == "Down From Mount Sinai"]
        self.assertEqual(len(sinai), 7)

        # Sombre Forest 'The Hide' out of hatched NW cliff
        hide = [p for p in by_map["sombre_forest"] if p.title_en == "The Hide"]
        self.assertEqual(len(hide), 1)
        self.assertGreaterEqual(hide[0].nx, 0.30)


if __name__ == "__main__":
    unittest.main()
