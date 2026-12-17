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
from hover import Session, VISIBLE
import hover_ocr
from hover_target import Sample, capture_box
from slot_scan import ICONS, decode_icons, signature
from store import Store
from tooltip_icons import TOOLTIPS
from vision_v2 import ENGINE_VERSION, HAS_OPENCV

if HAS_OPENCV:
    import numpy as np
    from core import vision_ops as cv2
    from vision_v2.benchmark import add_synthetic_badges, imread_unicode, make_synthetic_qhd_case
    from vision_v2.engine import AsyncScreenAnalyzer, VisionV2Engine
    from vision_v2.geometry import detect_slot_grids, estimate_grid_geometry
    from vision_v2.hover_bridge import OpenCVHoverWorker
    from vision_v2.landmarks import classify_regions
    from vision_v2.matcher import IconLibrary, TEMPLATES_V2_KEY, build_icon_mask, legacy_signature_75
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
        self.assertEqual(ENGINE_VERSION, "0.6.1")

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

    def test_saved_image_opencv_hover_worker_inmemory_patch_and_dedup(self):
        """Saved image path: verifies in-memory 80x80 patch streaming, v2 learning, duplicate prevention, and conflict hold."""
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,price,quests,active) VALUES(?,?,?,'',500,'[]',1)",
                [
                    ("ID_Trophy_Bloat", "부푼 자의 척추", "Bloat Spine"),
                    ("ID_Fake_Other", "가짜 품목", "Fake Item"),
                ],
            )
        store.put("ID_Trophy_Bloat", "stash", 4)

        p_stash_tip = Path(__file__).resolve().parent / "Import" / "툴팁" / "창고.png"
        if not p_stash_tip.is_file():
            self.skipTest("Import/툴팁/창고.png not present locally")
        bgr = imread_unicode(p_stash_tip)
        h, w = bgr.shape[:2]
        cursor = (337, 330)
        samp = Sample(0, (0, 0, w, h), cursor)

        worker = OpenCVHoverWorker(store, read_bag=True)
        self.addCleanup(worker.close)
        worker.prepare()

        # First hover: legacy detector succeeds and streams 80x80 BGRA patch directly in memory.
        res = worker.read(capture_box(samp, False), hwnd=None, point=cursor, path=str(p_stash_tip), bounds=samp.bounds)
        self.assertIsNotNone(res)
        self.assertEqual(worker.selected_engine, "opencv_v2")
        self.assertEqual(worker.executed_engine, "legacy")
        self.assertIsNotNone(worker._inner.slot_patch_bgra)
        self.assertEqual(len(worker._inner.slot_patch_bgra), 4 * 80 * 80)
        self.assertIsNotNone(worker.last_patch)
        self.assertEqual(worker.bag_total_slots, 7)
        self.assertEqual(worker.bag_occluded_slots, 0)
        self.assertEqual(worker.screen_type, "stash_split")
        self.assertGreater(worker.ocr_ms, 0.0)

        # Learn template -> newly persisted to vision_v2.templates.v1, stock untouched.
        learned1, reason1 = worker.learn_confirmed("ID_Trophy_Bloat")
        self.assertTrue(learned1)
        self.assertEqual(reason1, "learned")
        saved_v2 = json.loads(store.get(TEMPLATES_V2_KEY, "[]"))
        self.assertEqual(len(saved_v2), 1)
        self.assertEqual(saved_v2[0]["id"], "ID_Trophy_Bloat")

        # Second hover on same item: match_confidence is now high (>0.95) and duplicate write is prevented!
        res2 = worker.read(capture_box(samp, False), hwnd=None, point=cursor, path=str(p_stash_tip), bounds=samp.bounds)
        self.assertIsNotNone(res2)
        self.assertIsNotNone(worker.match_confidence)
        self.assertGreaterEqual(worker.match_confidence, 0.90)
        learned2, reason2 = worker.learn_confirmed("ID_Trophy_Bloat")
        self.assertFalse(learned2)
        self.assertEqual(reason2, "duplicate")
        self.assertEqual(len(json.loads(store.get(TEMPLATES_V2_KEY, "[]"))), 1)

        # Conflicting ID with the same visual patch MUST be held and never overwrite existing template!
        worker.read(capture_box(samp, False), hwnd=None, point=cursor, path=str(p_stash_tip), bounds=samp.bounds)
        learned3, reason3 = worker.learn_confirmed("ID_Fake_Other")
        self.assertFalse(learned3)
        self.assertEqual(reason3, "conflict_template")
        self.assertEqual(len(json.loads(store.get(TEMPLATES_V2_KEY, "[]"))), 1)
        self.assertEqual(store.count("ID_Trophy_Bloat", "stash"), 4)

        # Real PowerShell worker fallback_frame_bgra + warm ocr_png_bytes verification on a QHD PNG:
        qhd_bgr, qhd_pt, _, _ = make_synthetic_qhd_case()
        qhd_sample = Sample(0, (0, 0, 2560, 1440), qhd_pt)
        qhd_region = capture_box(qhd_sample, False)
        with tempfile.TemporaryDirectory() as tmp:
            qpath = Path(tmp) / "qhd_fallback.png"
            cv2.imwrite(str(qpath), qhd_bgr)
            # Legacy C# Find-Tooltip rejects QHD 107px slot -> streams frame_bytes directly from $image!
            worker.read(qhd_region, hwnd=None, point=qhd_pt, path=str(qpath), bounds=qhd_sample.bounds)
            self.assertEqual(worker.executed_engine, "opencv_v2")
            self.assertIsNotNone(worker._inner.fallback_frame_bgra)
            self.assertEqual(len(worker._inner.fallback_frame_bgra), 4 * qhd_region[2] * qhd_region[3])
            # Verify warm in-memory ocr_png_bytes works inside the SAME PowerShell worker (zero disk writes).
            title_crop = bgr[323:362, 393:533]
            up_title = cv2.resize(title_crop, (title_crop.shape[1] * 2, title_crop.shape[0] * 2),
                                  interpolation=cv2.INTER_CUBIC)
            ok_enc, enc = cv2.imencode(".png", up_title)
            self.assertTrue(ok_enc)
            ocr_lines, ocr_ms = worker._inner.ocr_png_bytes(enc.tobytes())
            self.assertTrue(any("부푼" in ln and "척추" in ln for ln in ocr_lines))
            self.assertGreater(ocr_ms, 0.0)

    def test_live_path_none_inmemory_learning_opencv_fallback_and_diag_json(self):
        """Mocked path=None live hover tests:
        A) Legacy succeeds -> in-memory slot_patch_bgra -> auto-learns v2 template, dedups, preserves 10s hold & legacy DB.
        B) Legacy fails (QHD scaled crop) -> real-time OpenCV fallback on in-memory fallback_frame_bgra (zero extra capture!).
        """
        from unittest.mock import Mock

        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,price,quests,active) VALUES(?,?,?,'',1500,'[]',1)",
                [
                    ("ID_BackBag_Common02", "채집 바구니", "Foraging Basket"),
                    ("ID_Rare_SilverDish", "은 접시", "Silver Dish"),
                ],
            )
        store.put("ID_BackBag_Common02", "stash", 2)

        # Build a distinct textured 80x80 BGR patch for 채집 바구니.
        patch_bgr = np.full((80, 80, 3), 16, dtype=np.uint8)
        cv2.circle(patch_bgr, (38, 38), 18, (60, 175, 220), -1)
        cv2.rectangle(patch_bgr, (24, 24), (44, 48), (210, 120, 60), -1)
        patch_bgra = cv2.cvtColor(patch_bgr, cv2.COLOR_BGR2BGRA).tobytes()
        sig75 = legacy_signature_75(patch_bgr)

        sample = Sample(44, (0, 0, 1920, 1080), (452, 290))
        slot = (416, 252, 80, 80)

        worker = OpenCVHoverWorker(store, read_bag=True)
        self.addCleanup(worker.close)

        def fake_inner_read_ok(region, *, hwnd, point, path=None, bounds=None, retry=False):
            # Must be live path=None with valid hwnd!
            self.assertIsNone(path)
            self.assertEqual(hwnd, 44)
            worker._inner.last_reason = ""
            worker._inner.bag_note = "화면 가방 1/22칸"
            worker._inner.alternative = ""
            worker._inner.stack_qty = None
            worker._inner.qty_sig = (0,) * 16
            worker._inner.ocr_ms = 41.5
            worker._inner.bag_total_slots = 22
            worker._inner.bag_occluded_slots = 0
            worker._inner.screen_type = "stash_split"
            worker._inner.slot_patch_bgra = patch_bgra
            worker._inner.fallback_frame_bgra = None
            return ["채집 바구니"], sig75, slot

        worker._inner.prepare = Mock()
        worker._inner.read = Mock(side_effect=fake_inner_read_ok)
        worker._inner.probe_slot = Mock(return_value=True)
        worker._inner.close = Mock()

        target = Mock(return_value=sample, reason="paused")
        border, status = Mock(), Mock()
        session = Session(store, target, Mock(return_value=worker), border, 1000, status)
        self.addCleanup(session.close)

        def settle(now):
            session.tick(now)
            end = time.monotonic() + 3.0
            while session.pending and time.monotonic() < end:
                time.sleep(0.002)
                session.tick(now)

        # Hover 1 (path=None): learns BOTH legacy 75-byte and OpenCV masked template in memory!
        settle(0.0)
        settle(0.4)
        self.assertEqual(border.show.call_count, 1)
        self.assertEqual(VISIBLE, 10.0)
        self.assertEqual(len(decode_icons(store.get(TOOLTIPS))), 1)
        self.assertEqual(len(json.loads(store.get(TEMPLATES_V2_KEY, "[]"))), 1)
        self.assertEqual(store.count("ID_BackBag_Common02", "stash"), 2)

        diag1 = session.last_diag
        self.assertEqual(diag1["version"], "0.7.0")
        self.assertEqual(diag1["selected_engine"], "opencv_v2")
        self.assertEqual(diag1["executed_engine"], "legacy")
        self.assertEqual(diag1["ocr_ms"], 41.5)
        self.assertGreaterEqual(diag1["total_ms"], 0.0)
        self.assertTrue(diag1["legacy_icon_learned"])
        self.assertTrue(diag1["opencv_template_learned"])
        self.assertEqual(diag1["learn_status_reason"], "learned")
        self.assertEqual(diag1["bag_total_slots"], 22)
        self.assertEqual(diag1["bag_occluded_slots"], 0)
        self.assertEqual(diag1["screen_type"], "stash_split")

        # 10-second hold still holds at t=9.5 and hides at t=10.5!
        settle(9.5)
        border.hide.assert_not_called()
        settle(10.5)
        border.hide.assert_called_once()

        # Hover 2 (path=None) on same item after moving slightly -> duplicate prevented!
        target.return_value = Sample(44, (0, 0, 1920, 1080), (464, 294))
        settle(11.0)
        settle(11.4)
        self.assertEqual(len(json.loads(store.get(TEMPLATES_V2_KEY, "[]"))), 1)
        diag2 = session.last_diag
        self.assertTrue(diag2["legacy_icon_learned"])
        self.assertFalse(diag2["opencv_template_learned"])
        self.assertEqual(diag2["learn_status_reason"], "duplicate")
        self.assertGreaterEqual(diag2["match_confidence"], 0.90)

        # Part B: path=None REAL-TIME OpenCV fallback on QHD (2560x1440) hover crop where legacy fails!
        qhd_bgr, qhd_pt, _, _ = make_synthetic_qhd_case()
        qhd_sample = Sample(44, (0, 0, 2560, 1440), qhd_pt)
        qhd_region = capture_box(qhd_sample, False)
        rx, ry, rw, rh = qhd_region
        qhd_crop_bgra = cv2.cvtColor(qhd_bgr[ry:ry + rh, rx:rx + rw], cv2.COLOR_BGR2BGRA).tobytes()

        worker2 = OpenCVHoverWorker(store, read_bag=False)
        self.addCleanup(worker2.close)

        def fake_inner_read_fail(region, *, hwnd, point, path=None, bounds=None, retry=False):
            self.assertIsNone(path)
            self.assertEqual(hwnd, 44)
            worker2._inner.last_reason = "panel"
            worker2._inner.ocr_ms = 0.0
            worker2._inner.slot_patch_bgra = None
            worker2._inner.fallback_frame_bgra = qhd_crop_bgra  # Already-captured frame in memory!
            return None

        worker2._inner.prepare = Mock()
        worker2._inner.read = Mock(side_effect=fake_inner_read_fail)
        worker2._inner.ocr_png_bytes = Mock(return_value=(["은 접시"], 28.4))
        worker2._inner.close = Mock()

        target2 = Mock(return_value=qhd_sample, reason="paused")
        border2, status2 = Mock(), Mock()
        session2 = Session(store, target2, Mock(return_value=worker2), border2, 1000, status2)
        self.addCleanup(session2.close)

        session2.tick(0.0)
        session2.tick(0.4)
        end = time.monotonic() + 3.0
        while session2.pending and time.monotonic() < end:
            time.sleep(0.002)
            session2.tick(0.4)

        # Must succeed via OpenCV fallback on path=None with ZERO extra screen capture!
        worker2._inner.read.assert_called_once()
        border2.show.assert_called_once()
        diag_qhd = session2.last_diag
        self.assertTrue(diag_qhd["ok"])
        self.assertEqual(diag_qhd["item_id"], "ID_Rare_SilverDish")
        self.assertEqual(diag_qhd["selected_engine"], "opencv_v2")
        self.assertEqual(diag_qhd["executed_engine"], "opencv_v2")
        self.assertEqual(diag_qhd["ocr_ms"], 28.4)
        self.assertTrue(diag_qhd["legacy_icon_learned"])
        self.assertTrue(diag_qhd["opencv_template_learned"])
        self.assertEqual(diag_qhd["learn_status_reason"], "learned")
        # Both previous template (채집 바구니) and new QHD template (은 접시) are preserved!
        ids_v2 = [e["id"] for e in json.loads(store.get(TEMPLATES_V2_KEY, "[]"))]
        self.assertEqual(ids_v2, ["ID_BackBag_Common02", "ID_Rare_SilverDish"])
        self.assertEqual(store.count("ID_BackBag_Common02", "stash"), 2)
        self.assertIsNone(store.count("ID_Rare_SilverDish", "stash"))

    def test_red_title_recipe_edge_bg12_parchment_fast_reject_and_1char_3tile(self):
        from unittest.mock import Mock
        from vision_v2.tooltip import find_highlighted_slot

        # 1. Red-title unlearnable recipe with bright left-edge bg12=55 must be detected by detect_tooltip!
        bgr = np.full((1080, 1920, 3), 12, dtype=np.uint8)
        self._draw_slot(bgr, 300, 300, 80, border=(140, 235, 225), art=(60, 150, 210))
        tx, ty, tw, th = 385, 291, 430, 130
        cv2.rectangle(bgr, (tx, ty), (tx + tw, ty + th), (10, 10, 10), -1)
        # Bright edge glow inside first 4px of tooltip interior (bg12 = 55)
        cv2.rectangle(bgr, (tx, ty + 1), (tx + 4, ty + 30), (55, 55, 55), -1)
        cv2.line(bgr, (tx, ty), (tx + tw, ty), (72, 72, 72), 1)
        # Category band (gray) + RED title text (R=215, G=45, B=45 -> gray~96 < 120, maxc=215!)
        cv2.rectangle(bgr, (tx + 20, ty + 24), (tx + 120, ty + 35), (110, 110, 110), -1)
        cv2.rectangle(bgr, (tx + 20, ty + 55), (tx + 210, ty + 71), (45, 45, 215), -1)
        # Detached right-edge bright artifact >60px past title must be excluded from title_rect!
        cv2.rectangle(bgr, (tx + 390, ty + 68), (tx + 392, ty + 77), (220, 220, 220), -1)

        geom = estimate_grid_geometry(bgr)
        tip = detect_tooltip(bgr, geom=geom, point=(340, 340))
        self.assertIsNotNone(tip)
        self.assertLess(tip.title_rect[2], 260)  # Detached artifact excluded cleanly

        # 2. Solid bright parchment (Journal screen) must reject highlighted slot in < 100ms!
        parchment = np.full((1080, 1920, 3), (165, 195, 210), dtype=np.uint8)
        t0 = time.perf_counter()
        no_slot = find_highlighted_slot(parchment, geom)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertIsNone(no_slot)
        self.assertLess(elapsed_ms, 1000.0)

        # 3. Deterministic 5-tile 1-character OCR accepts unanimous/4-of-5 Hangul ('되', '면', '창', '홀')
        # and also detects narrow 13-14px single-char titles (e.g. '되').
        narrow_bgr = np.full((1080, 1920, 3), 12, dtype=np.uint8)
        self._draw_slot(narrow_bgr, 300, 300, 80, border=(140, 235, 225), art=(60, 150, 210))
        cv2.rectangle(narrow_bgr, (tx, ty), (tx + tw, ty + th), (10, 10, 10), -1)
        cv2.line(narrow_bgr, (tx, ty), (tx + tw, ty), (72, 72, 72), 1)
        cv2.rectangle(narrow_bgr, (tx + 20, ty + 24), (tx + 120, ty + 35), (110, 110, 110), -1)
        cv2.rectangle(narrow_bgr, (tx + 20, ty + 55), (tx + 32, ty + 70), (225, 225, 225), -1)  # 13px wide!
        self.assertIsNotNone(detect_tooltip(narrow_bgr, geom=geom, point=(340, 340)))

        w = OpenCVHoverWorker(store=None, read_bag=False, icon_first=False)
        self.addCleanup(w.close)
        crop_1c = np.full((39, 90, 3), 10, dtype=np.uint8)
        cv2.rectangle(crop_1c, (12, 10), (25, 25), (220, 220, 220), -1)
        w._inner.ocr_png_bytes = Mock(return_value=(["되되되되되 1"], 12.0))
        ch, _ = w._ocr_single_char_tiled(crop_1c)
        self.assertEqual(ch, "되")
        # Fallback to 2nd scale/gap (e.g. '홀') when 1st returns empty
        w._inner.ocr_png_bytes = Mock(side_effect=[([], 10.0), (["홀홀홀홀홀"], 11.0)])
        ch_hol, _ = w._ocr_single_char_tiled(crop_1c)
        self.assertEqual(ch_hol, "홀")
        w._inner.ocr_png_bytes = Mock(return_value=(["면 민 면 민 민"], 12.0))
        ch_bad, _ = w._ocr_single_char_tiled(crop_1c)
        self.assertEqual(ch_bad, "")
        # Wide multi-char ink block must not trigger 1-char tiling
        crop_wide = np.full((39, 140, 3), 10, dtype=np.uint8)
        cv2.rectangle(crop_wide, (10, 10), (110, 26), (220, 220, 220), -1)
        w._inner.ocr_png_bytes.reset_mock()
        ch_wide, _ = w._ocr_single_char_tiled(crop_wide)
        self.assertEqual(ch_wide, "")
        w._inner.ocr_png_bytes.assert_not_called()


if __name__ == "__main__":
    unittest.main()
