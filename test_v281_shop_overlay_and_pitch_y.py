"""v2.8.1 Regression & Feature Tests:
  1. Shop/Merchant variable vertical price-row pitch (`pitch_y = 114px` vs `pitch_x = 84px`)
  2. Multi-row merchant wares + 3-row 26-slot Shop bag + Shop -> Stash sell tab (no bag landmark)
  3. Full-Slot Overlay enabled on `screen_type == 'shop'` (marks on both player bag/stash & merchant items)
  4. Real Steam Shop screenshot (`20261217232003_1.jpg`) 26/26 bag + 4 shop + legacy `scan_bag` parity
"""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

import numpy as np

from auto_stock_sync import extract_inventory_capacities
from core.api_service import APP_VERSION
from full_slot_overlay import _INVENTORY_SCREENS, build_slot_marks
from grid import scan_bag
from store import Store
from vision_v2.engine import IdentifiedSlot, ScreenAnalysis, VisionV2Engine
from vision_v2.geometry import DetectedCell, DetectedGrid, GridGeometry
from vision_v2.landmarks import analyze_layout
from vision_v2.matcher import MatchResult


def _draw_slot(bgr: np.ndarray, x: int, y: int, sw: int = 80, *, fill=(48, 62, 54), border=(110, 125, 118)) -> None:
    bgr[y : y + sw, x : x + sw] = fill
    bgr[y, x : x + sw] = border
    bgr[y + sw - 1, x : x + sw] = border
    bgr[y : y + sw, x] = border
    bgr[y : y + sw, x + sw - 1] = border
    # Small inner art contrast so slot is non-empty
    bgr[y + 22 : y + 58, x + 22 : x + 58] = (min(255, fill[0] + 65), min(255, fill[1] + 55), min(255, fill[2] + 45))
    # Draw simulated price text pixels 10px below slot (characteristic of Shop screens)
    bgr[y + sw + 8 : y + sw + 18, x + 20 : x + 58] = (75, 155, 205)


def _draw_bag_landmark(bgr: np.ndarray, cx: int, cy: int) -> None:
    """Draw the exact 3x3 mosaic '아이템' header icon centered at (cx, cy)."""
    from core.game_spec import get_active_game_spec
    from core.vision_rules import synthesize_mosaic_base

    lm = get_active_game_spec().vision.landmark
    base = np.asarray(synthesize_mosaic_base(lm), dtype=np.uint8)
    th, tw = base.shape[:2]
    x0 = cx - tw // 2
    y0 = cy - th // 2
    for ch in range(3):
        bgr[y0 : y0 + th, x0 : x0 + tw, ch] = base


class TestV281ShopOverlayAndPitchY(unittest.TestCase):
    def test_version_and_shop_in_inventory_screens(self):
        ver = tuple(int(p) for p in APP_VERSION.split(".")[:3])
        self.assertGreaterEqual(ver, (2, 8, 1))
        self.assertIn("shop", _INVENTORY_SCREENS)

    def test_synthetic_shop_multi_row_pitch_y_114_and_full_slot_marks(self):
        bgr = np.full((1080, 1920, 3), 16, dtype=np.uint8)
        # Draw '아이템' landmark for right-side 10-col bag at (977, 513) -> Row 0 at (977, 542)
        _draw_bag_landmark(bgr, 977, 513)
        # 3-row 26-slot Shop bag (10 + 10 + 6) with 114px vertical price-row pitch!
        for r, cnt in ((0, 10), (1, 10), (2, 6)):
            for c in range(cnt):
                _draw_slot(bgr, 977 + c * 84, 542 + r * 114)
        # Left 2-row merchant wares (2 x 4 = 8 slots) also with 114px vertical price-row pitch!
        for r in range(2):
            for c in range(4):
                _draw_slot(bgr, 60 + c * 84, 257 + r * 114)

        geom = GridGeometry(pitch=84, slot_size=80, gutter=4, scale=1.0, confidence=0.95)
        stype, _g, grids, _lm, _tip = analyze_layout(bgr, geom=geom, detect_tip=False, read_qty=False)
        self.assertEqual(stype, "shop")

        bag = next((g for g in grids if g.region == "bag"), None)
        shop = next((g for g in grids if g.region == "shop"), None)
        self.assertIsNotNone(bag)
        self.assertIsNotNone(shop)
        self.assertEqual((bag.rows, bag.cols, len(bag.cells), bag.pitch_y), (3, 10, 26, 114))
        self.assertEqual((shop.rows, shop.cols, len(shop.cells), shop.pitch_y), (2, 4, 8, 114))

        # Verify build_slot_marks emits priority borders on BOTH bag AND merchant shop slots!
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "shop_marks.sqlite3")
            try:
                with st.db:
                    st.db.execute(
                        "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack) VALUES (?,?,?,?,?,?,?,?)",
                        ("ID_Shop_Val", "Valuable Relic", "귀중한 유물", "귀중한 유물", "Generic", "Epic", 2500, 1),
                    )
                st.invalidate_caches()
                bag_cell = bag.cells[-1]    # Row 2 Col 5 (y=770 — previously missed!)
                shop_cell = shop.cells[-1]  # Row 1 Col 3 (y=371 — previously missed!)
                ident = (
                    IdentifiedSlot(bag_cell, "bag", MatchResult("ID_Shop_Val", 0.96, 0.25, "v2_template", False), None),
                    IdentifiedSlot(shop_cell, "shop", MatchResult("ID_Shop_Val", 0.95, 0.22, "v2_template", False), None),
                )
                fake_an = ScreenAnalysis(
                    screen_type="shop",
                    geometry=geom,
                    landmark=_lm,
                    grids=(bag, shop),
                    identified=ident,
                    tooltip=None,
                    elapsed_ms=12.0,
                    total_slots=34,
                    occluded_slots=0,
                )
                marks = build_slot_marks(st, fake_an, (0, 0, 1920, 1080), high_price=1000)
                self.assertEqual(len(marks), 2)
                self.assertEqual({m.region for m in marks}, {"bag", "shop"})
                self.assertTrue(all(m.tag == "₩" for m in marks))
            finally:
                st.db.close()

    def test_synthetic_shop_stash_sell_tab_no_landmark_pitch_y_114(self):
        # Shop -> Stash ('보관함') sell tab has NO '아이템' bag landmark:
        # left 2x4 merchant + right 3x10 stash, BOTH using 114px vertical price-row pitch!
        bgr = np.full((1080, 1920, 3), 16, dtype=np.uint8)
        for r in range(2):
            for c in range(4):
                _draw_slot(bgr, 60 + c * 84, 257 + r * 114)
        for r in range(3):
            for c in range(10):
                _draw_slot(bgr, 977 + c * 84, 257 + r * 114)

        geom = GridGeometry(pitch=84, slot_size=80, gutter=4, scale=1.0, confidence=0.95)
        stype, _g, grids, lm, _tip = analyze_layout(bgr, geom=geom, detect_tip=False, read_qty=False)
        self.assertIsNone(lm)
        self.assertEqual(stype, "shop")
        shop_g = next((g for g in grids if g.region == "shop"), None)
        stash_g = next((g for g in grids if g.region == "stash"), None)
        self.assertIsNotNone(shop_g)
        self.assertIsNotNone(stash_g)
        self.assertEqual((shop_g.rows, len(shop_g.cells)), (2, 8))
        self.assertEqual((stash_g.rows, len(stash_g.cells)), (3, 30))

    def test_real_steam_shop_screenshot_26_bag_slots_and_overlay_marks(self):
        shot = Path(r"D:\steam\userdata\33304713\760\remote\1752080\screenshots\20261217232003_1.jpg")
        if not shot.is_file():
            self.skipTest("Local Steam Shop screenshot not present on this machine")
        from PIL import Image

        img = Image.open(shot).convert("RGB")
        bgr = np.array(img)[:, :, ::-1].copy()
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "real_shop.sqlite3")
            try:
                eng = VisionV2Engine(st, allow_ocr_fallback=False)
                an = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=False, read_qty=False)
                self.assertEqual(an.screen_type, "shop")
                bag = next((g for g in an.grids if g.region == "bag"), None)
                shop = next((g for g in an.grids if g.region == "shop"), None)
                self.assertIsNotNone(bag)
                self.assertIsNotNone(shop)
                self.assertEqual((bag.rows, bag.cols, len(bag.cells), bag.pitch_y), (3, 10, 26, 114))
                self.assertEqual((shop.rows, shop.cols, len(shop.cells)), (1, 4, 4))

                caps = extract_inventory_capacities(bgr, an, run_header_ocr=True)
                self.assertEqual(caps["bag_capacity"], 26)
                self.assertEqual(caps["bag_used"], 26)

                # Legacy bag_preview scanner must also recover all 26 slots on Shop screens!
                leg_slots = scan_bag(img.tobytes(), img.width, img.height)
                self.assertEqual(len(leg_slots), 26)
            finally:
                st.db.close()


if __name__ == "__main__":
    unittest.main()
