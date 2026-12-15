"""Tests for the experimental v0.6.0 OpenCV+NumPy vision engine (vision_v2).

Skips cleanly when opencv-python-headless / numpy are not installed so pure
stdlib test runs remain 100% green.
"""

import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import diag_ui
from grid import Slot, scan_bag
import hover_ocr
from hover_target import Sample, capture_box
from slot_scan import ICONS, decode_icons, signature
from store import Store
from tooltip_icons import TOOLTIPS
from vision_v2 import ENGINE_VERSION, HAS_OPENCV

if HAS_OPENCV:
    import cv2
    import numpy as np
    from vision_v2.benchmark import add_synthetic_badges, imread_unicode, make_synthetic_qhd_case
    from vision_v2.engine import AsyncScreenAnalyzer, VisionV2Engine
    from vision_v2.geometry import detect_slot_grids, estimate_grid_geometry
    from vision_v2.landmarks import classify_regions
    from vision_v2.matcher import IconLibrary, build_icon_mask, legacy_signature_75
    from vision_v2.ocr_adapter import OcrReading
    from vision_v2.tooltip import detect_tooltip


@unittest.skipUnless(HAS_OPENCV, "OpenCV + NumPy not installed in this interpreter")
class VisionV2Tests(unittest.TestCase):
    def _draw_slot(self, bgr, x, y, size, *, border=(78, 78, 78), bg=(12, 12, 12), art=None):
        cv2.rectangle(bgr, (x, y), (x + size - 1, y + size - 1), border, 1)
        cv2.rectangle(bgr, (x + 1, y + 1), (x + size - 2, y + size - 2), bg, -1)
        if art is not None:
            cv2.circle(bgr, (x + size // 2, y + size // 2), max(6, size // 4), art, -1)
            cv2.rectangle(bgr, (x + size // 4, y + size // 3), (x + size // 2, y + size // 2), (220, 180, 90), -1)

    def _draw_bag_icon(self, bgr, slot0_x, slot0_y, scale=1.0):
        step = max(4, int(round(9 * scale)))
        sq = max(3, int(round(8 * scale)))
        ox = slot0_x - int(round(13 * scale))
        oy = slot0_y - int(round(42 * scale))
        for r, c in ((0, 0), (0, 1), (0, 2), (1, 1), (2, 0)):
            cv2.rectangle(bgr, (ox + c * step, oy + r * step),
                          (ox + c * step + sq - 1, oy + r * step + sq - 1), (225, 225, 225), -1)

    def test_qhd_resolution_independent_grid_bag_and_tooltip(self):
        bgr, pt, exp_stash, exp_bag = make_synthetic_qhd_case()
        geom, grids = detect_slot_grids(bgr)
        self.assertIn(geom.pitch, (111, 112, 113))
        self.assertIn(geom.slot_size, (106, 107, 108))
        screen_type, classified, landmark = classify_regions(bgr, geom, grids)
        self.assertEqual(screen_type, "stash_split")
        self.assertIsNotNone(landmark)
        self.assertEqual(landmark.side, "right")
        stash_count = sum(len(g.cells) for g in classified if g.region == "stash")
        bag_count = sum(len(g.cells) for g in classified if g.region == "bag")
        self.assertEqual(stash_count, exp_stash)
        self.assertEqual(bag_count, exp_bag)

        tip = detect_tooltip(bgr, geom=geom, point=pt)
        self.assertIsNotNone(tip)
        self.assertGreater(tip.rule_contrast, 25.0)
        self.assertAlmostEqual(tip.scale, 107 / 80.0, delta=0.05)

    def test_bright_3d_standalone_inventory_and_field_container_classification(self):
        # Standalone 12-column inventory over a bright (G=85) raid background.
        w, h = 1920, 1080
        bgr = np.full((h, w, 3), 85, dtype=np.uint8)
        self._draw_bag_icon(bgr, 76, 183, 1.0)
        for i in range(18):
            self._draw_slot(bgr, 76 + (i % 12) * 84, 183 + (i // 12) * 84, 80,
                            art=(60, 170, 210) if i == 0 else None)
        geom, grids = detect_slot_grids(bgr)
        screen_type, classified, landmark = classify_regions(bgr, geom, grids)
        self.assertEqual(screen_type, "standalone_inventory")
        self.assertIsNotNone(landmark)
        self.assertEqual(landmark.side, "left")
        bags = [g for g in classified if g.region == "bag"]
        self.assertEqual(len(bags), 1)
        self.assertEqual(len(bags[0].cells), 18)
        self.assertEqual(sum(not c.empty and not c.blocked for c in bags[0].cells), 1)

        # Field container (left 4x3) + right bag (1x7) over bright background.
        bgr2 = np.full((h, w, 3), 78, dtype=np.uint8)
        for r in range(3):
            for c in range(4):
                self._draw_slot(bgr2, 120 + c * 84, 240 + r * 84, 80, art=(180, 110, 70))
        self._draw_bag_icon(bgr2, 1010, 530, 1.0)
        for c in range(7):
            self._draw_slot(bgr2, 1010 + c * 84, 530, 80)
        geom2, grids2 = detect_slot_grids(bgr2)
        stype2, cls2, lm2 = classify_regions(bgr2, geom2, grids2)
        self.assertEqual(stype2, "field_container")
        self.assertEqual(sum(len(g.cells) for g in cls2 if g.region == "field_container"), 12)
        self.assertEqual(sum(len(g.cells) for g in cls2 if g.region == "bag"), 7)

    def test_legacy_75byte_parity_badge_masking_and_uncertainty_rejection(self):
        # Construct 3 visually distinct 80x80 items + 1 unknown decoy.
        patches = {}
        for name, color, shape in (
            ("item_a", (40, 180, 220), "circle"),
            ("item_b", (210, 90, 50), "tri"),
            ("item_c", (80, 200, 90), "bar"),
            ("unknown", (190, 60, 210), "cross"),
        ):
            p = np.full((80, 80, 3), 12, dtype=np.uint8)
            if shape == "circle":
                cv2.circle(p, (36, 38), 18, color, -1)
            elif shape == "tri":
                pts = np.array([[20, 52], [44, 18], [52, 50]], np.int32)
                cv2.fillPoly(p, [pts], color)
            elif shape == "bar":
                cv2.rectangle(p, (18, 22), (50, 48), color, -1)
                cv2.circle(p, (34, 35), 7, (20, 20, 20), -1)
            else:
                cv2.line(p, (18, 18), (48, 48), color, 6)
                cv2.line(p, (48, 18), (18, 48), color, 6)
            patches[name] = p

        # Verify exact byte-for-byte parity with legacy slot_scan.signature.
        for p in patches.values():
            rgb = cv2.cvtColor(p, cv2.COLOR_BGR2RGB).tobytes()
            self.assertEqual(legacy_signature_75(p), signature(rgb, 80, Slot(0, 0, 80, 0, 0, None, False, False)))

        # Verify mask explicitly zeroes border, top-right badge, bottom-right qty, bottom-left bar.
        mask = build_icon_mask(80)
        self.assertEqual(mask[5, 40], 0)
        self.assertEqual(mask[14, 66], 0)
        self.assertEqual(mask[66, 60], 0)
        self.assertEqual(mask[68, 12], 0)
        self.assertEqual(mask[36, 36], 255)

        lib = IconLibrary()
        for iid in ("item_a", "item_b", "item_c"):
            self.assertTrue(lib.add_template(iid, patches[iid]))

        # Conflicting ID for identical art must be rejected.
        self.assertFalse(lib.add_template("item_b", patches["item_a"]))

        # Badge-occluded + hover-glowed copies must still identify accurately!
        for iid in ("item_a", "item_b", "item_c"):
            perturbed = add_synthetic_badges(patches[iid], hover_glow=True)
            res = lib.identify(perturbed, is_hover=True)
            self.assertEqual(res.item_id, iid)
            self.assertFalse(res.uncertain)
            self.assertEqual(res.source, "v2_template")

        # Unknown decoy must NEVER false-match.
        neg = lib.identify(patches["unknown"])
        self.assertIsNone(neg.item_id)
        self.assertTrue(neg.uncertain)

    def test_hover_auto_learning_preserves_legacy_db_and_rejects_uncertain(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,price,quests) VALUES(?,?,?,'',1500,'[]')",
                [("wax", "밀랍", "Wax"), ("dup1", "초", "Candle A"), ("dup2", "초", "Candle B")],
            )
        store.put("wax", "stash", 2)

        # Build a synthetic FHD frame with 1x3 bag and highlighted slot (0,0) + tooltip.
        bgr = np.full((1080, 1920, 3), 14, dtype=np.uint8)
        self._draw_bag_icon(bgr, 1014, 529, 1.0)
        for i in range(3):
            border = (140, 235, 225) if i == 0 else (75, 75, 75)
            self._draw_slot(bgr, 1014 + i * 84, 529, 80, border=border,
                            art=(50, 175, 230) if i in (0, 2) else None)
        tx, ty, tw, th = 1099, 520, 410, 110
        cv2.rectangle(bgr, (tx, ty), (tx + tw, ty + th), (9, 9, 9), -1)
        cv2.line(bgr, (tx, ty), (tx + tw, ty), (62, 62, 62), 1)
        cv2.rectangle(bgr, (tx + 20, ty + 24), (tx + 120, ty + 35), (110, 110, 110), -1)
        cv2.rectangle(bgr, (tx + 20, ty + 56), (tx + 140, ty + 72), (225, 225, 225), -1)

        engine = VisionV2Engine(store, high_price=1000, allow_ocr_fallback=False)
        # Ambiguous OCR text ("초") must NOT auto-learn or write anything.
        with patch.object(engine.ocr, "read_title_windows", return_value=OcrReading("초", "windows_ocr", 1.0)):
            amb = engine.learn_from_hover(bgr, point=(1054, 569), persist=True)
        self.assertIsNone(amb.item_id)
        self.assertFalse(amb.learned_v2)
        self.assertFalse(amb.learned_legacy)
        self.assertEqual(store.get(TOOLTIPS), "")

        # Exact OCR text ("밀랍") auto-learns BOTH legacy 75-byte and v2 masked template, leaves stock untouched!
        with patch.object(engine.ocr, "read_title_windows", return_value=OcrReading("밀랍", "windows_ocr", 1.0)):
            ok = engine.learn_from_hover(bgr, point=(1054, 569), persist=True)
        self.assertEqual(ok.item_id, "wax")
        self.assertTrue(ok.learned_legacy)
        self.assertTrue(ok.learned_v2)
        self.assertEqual(ok.hint.kind, "valuable")
        self.assertEqual(store.count("wax", "stash"), 2)
        self.assertIsNone(store.count("wax", "bag"))
        self.assertEqual(len(decode_icons(store.get(TOOLTIPS))), 1)

        # Confirmed manual legacy icon still overrides everything cleanly.
        slot_sig = legacy_signature_75(bgr[529:609, 1014:1094])
        with store.db:
            store.set(ICONS, json.dumps({slot_sig.hex(): "dup1"}))
        engine.library.reload()
        overridden = engine.library.identify(bgr[529:609, 1014:1094])
        self.assertEqual(overridden.item_id, "dup1")
        self.assertEqual(overridden.source, "legacy_confirmed")
        self.assertEqual(ENGINE_VERSION, "0.6.0")

    def test_hybrid_two_stage_matcher_caching_async_and_readonly_diag(self):
        # 1. Two-stage hybrid matcher (top_k=6 across 24 distinct templates) retains 100% accuracy under badges.
        lib = IconLibrary(top_k=6)
        patches = {}
        for i in range(24):
            p = np.full((80, 80, 3), 12, dtype=np.uint8)
            color = (30 + (i * 37) % 200, 40 + (i * 59) % 190, 50 + (i * 83) % 180)
            cx = 26 + (i % 4) * 7
            cy = 26 + (i // 4) * 4
            if i % 3 == 0:
                cv2.circle(p, (cx, cy), 12, color, -1)
            elif i % 3 == 1:
                cv2.rectangle(p, (cx - 10, cy - 8), (cx + 12, cy + 10), color, -1)
            else:
                pts = np.array([[cx, cy - 12], [cx + 12, cy + 10], [cx - 12, cy + 10]], np.int32)
                cv2.fillPoly(p, [pts], color)
            iid = f"item_{i:02d}"
            patches[iid] = p
            self.assertTrue(lib.add_template(iid, p))
        for iid in ("item_00", "item_07", "item_15", "item_23"):
            res = lib.identify(add_synthetic_badges(patches[iid], hover_glow=True), is_hover=True)
            self.assertEqual(res.item_id, iid)
            self.assertEqual(res.source, "v2_template")

        # 2. Layout & per-slot incremental cache re-analyzes ONLY changed slots + AsyncScreenAnalyzer discards stale jobs.
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.execute(
                "INSERT INTO items(id,ko,en,base_ko,price,quests,active) VALUES('item_00','아이템0','Item 0','',1500,'[]',1)"
            )
        store.put("item_00", "stash", 3)

        bgr = np.full((1080, 1920, 3), 14, dtype=np.uint8)
        self._draw_bag_icon(bgr, 1014, 529, 1.0)
        for i in range(4):
            self._draw_slot(bgr, 1014 + i * 84, 529, 80)
        bgr[529:609, 1014:1094] = patches["item_00"]
        cv2.rectangle(bgr, (1014, 529), (1093, 608), (78, 78, 78), 1)

        engine = VisionV2Engine(store, allow_ocr_fallback=False)
        engine.library.add_template("item_00", patches["item_00"], persist=False)
        first = engine.analyze_screen(bgr, use_cache=True)
        self.assertFalse(first.cache_hit)
        self.assertEqual(first.total_slots, 4)

        bgr_changed = bgr.copy()
        bgr_changed[529:609, 1014 + 84:1094 + 84] = patches["item_00"]
        cv2.rectangle(bgr_changed, (1014 + 84, 529), (1093 + 84, 608), (78, 78, 78), 1)
        second = engine.analyze_screen(bgr_changed, use_cache=True)
        self.assertTrue(second.cache_hit)
        self.assertEqual(second.reanalyzed_slots, 1)

        # AsyncScreenAnalyzer discards stale generation results cleanly.
        async_runner = AsyncScreenAnalyzer(engine)
        self.addCleanup(async_runner.close)
        async_runner.submit(bgr, use_cache=False)
        gen2 = async_runner.submit(bgr_changed, use_cache=False)
        got = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            polled = async_runner.poll()
            if polled is not None:
                got = polled
                break
            time.sleep(0.01)
        self.assertIsNotNone(got)
        self.assertEqual(got[0], gen2)

        # 3. Read-only diagnostic view model & legacy diagnostic NEVER modify personal inventory DB.
        stock_before = store.db.execute("SELECT id, place, qty FROM stock ORDER BY id, place").fetchall()
        report = diag_ui.format_v2_analysis(store, second, (1920, 1080))
        self.assertEqual(report["screen_type"], "shop")
        self.assertTrue(any(r["status"] == "matched" and r["item_id"] == "item_00" for r in report["rows"]))
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "diag_sample.png"
            cv2.imwrite(str(img_path), bgr_changed)
            lrep = diag_ui.analyze_legacy_readonly(store, img_path)
            self.assertEqual(lrep["region_counts"].get("bag"), (4, 0))
        stock_after = store.db.execute("SELECT id, place, qty FROM stock ORDER BY id, place").fetchall()
        self.assertEqual(stock_before, stock_after)

    def test_real_original_standalone_and_field_container_regressions(self):
        # Local regression against the two user-supplied original PNGs when present in %TEMP%.
        temp_dir = Path(tempfile.gettempdir())
        p_sa = temp_dir / "codex-clipboard-591eb3ae-50a2-4dc8-beb6-1932aeaa48b3.png"
        p_fb = temp_dir / "codex-clipboard-1aa8430d-0057-44da-bd1c-e2491acbe306.png"
        if not (p_sa.is_file() and p_fb.is_file()):
            self.skipTest("Local original PNG regression files not present in Temp")

        engine = VisionV2Engine(allow_ocr_fallback=False)
        bgr_sa = imread_unicode(p_sa)
        a_sa = engine.analyze_screen(bgr_sa, evaluate_hints=False, use_cache=False)
        self.assertEqual(a_sa.screen_type, "standalone_inventory")
        self.assertEqual(sum(len(g.cells) for g in a_sa.grids if g.region == "bag"), 18)
        self.assertEqual(sum(len(g.cells) for g in a_sa.grids if g.region == "field_container"), 0)
        self.assertEqual(a_sa.occluded_slots, 11)
        bag_sa = [g for g in a_sa.grids if g.region == "bag"][0]
        self.assertTrue(all(not c.empty for c in bag_sa.cells if c.occluded))

        bgr_fb = imread_unicode(p_fb)
        a_fb = engine.analyze_screen(bgr_fb, evaluate_hints=False, use_cache=False)
        self.assertEqual(a_fb.screen_type, "field_container")
        self.assertEqual(sum(len(g.cells) for g in a_fb.grids if g.region == "bag"), 18)
        self.assertEqual(sum(len(g.cells) for g in a_fb.grids if g.region == "equipment"), 9)
        self.assertEqual(sum(len(g.cells) for g in a_fb.grids if g.region == "field_container"), 2)
        self.assertEqual(a_fb.occluded_slots, 12)

        # Legacy scan_bag + HoverOCR(read_bag=True) must populate bag_note & x17 on both originals!
        for p, cursor, exp_occ in ((p_sa, (114, 204), 11), (p_fb, (877, 588), 12)):
            bgr = imread_unicode(p)
            h, w = bgr.shape[:2]
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes()
            lslots = scan_bag(rgb, w, h)
            self.assertEqual(len(lslots), 18)
            self.assertEqual(sum(s.occluded for s in lslots), exp_occ)
            self.assertTrue(all(not s.empty for s in lslots if s.occluded))

        wkr = hover_ocr.HoverOCR(read_bag=True)
        wkr.prepare()
        self.addCleanup(wkr.close)
        for p, cursor in ((p_sa, (114, 204)), (p_fb, (877, 588))):
            bgr = imread_unicode(p)
            h, w = bgr.shape[:2]
            samp = Sample(0, (0, 0, w, h), cursor)
            res = wkr.read(capture_box(samp, False), hwnd=None, point=cursor, path=str(p), bounds=samp.bounds)
            self.assertIsNotNone(res)
            self.assertEqual(wkr.stack_qty, 17)
            self.assertTrue(wkr.bag_note.startswith("화면 가방"))


if __name__ == "__main__":
    unittest.main()
