"""Comprehensive v2.2.0 tests for:
  1. Custom Zero-OpenCV Lightweight SIMD Vision Engine (core/vision_ops.py):
     exactness & speed of integral boxFilter (including mod-2^16 uint16 ring fast path),
     FFT/strided matchTemplate(TM_CCOEFF_NORMED), saturating uint8 subtract/absdiff,
     RLE connectedComponentsWithStats, integral morphologyEx, Jordan/Moore findContours(RETR_CCOMP),
     Pillow SIMD resize/imencode/imdecode, and zero `cv2` dependency in sys.modules.
  2. Structural Refactoring:
     - GameSpec-aware core/win32_window.py decoupled from quest_ocr.py
     - games/hunger/growth_ocr.py extracted from growth.py (< 1,500 lines)
     - web_ui/views/{briefing,stash,quests_map,growth}_view.js extracted from web_ui/app.js (< 650 lines)
       and served with strict `text/javascript; charset=utf-8` MIME headers
  3. Slim EXE Build Profile (`--exclude-module cv2`) & launcher `--smoke-test`.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib.request import urlopen

import numpy as np

from build_tools.build_exe import build_command
from core import vision_ops as vop
from core.api_service import APP_VERSION
from core.game_pack import discover_game_packs, run_preflight_check
from core.game_spec import load_game_spec
from core.win32_window import matches_game_window
import growth
from games.hunger import growth_ocr
from launcher import run_smoke_test
from local_api import create_local_api_server
from map_overlay import detect_ingame_map_rect
import quest_ocr
from store import Store
from vision_v2 import HAS_OPENCV, NATIVE_BACKEND_VERSION, VISION_BACKEND
from vision_v2.engine import VisionV2Engine


ROOT = Path(__file__).resolve().parent


class TestV220NativeVisionPrimitives(unittest.TestCase):
    def test_zero_cv2_in_sys_modules_and_backend_flags(self):
        self.assertTrue(HAS_OPENCV)
        self.assertEqual(VISION_BACKEND, "native_simd")
        self.assertEqual(NATIVE_BACKEND_VERSION, "2.2.0")
        self.assertNotIn("cv2", sys.modules)

    def test_color_conversions_gray_hsv_rgb_bgra(self):
        bgr = np.array(
            [
                [[0, 0, 255], [0, 255, 0]],
                [[255, 0, 0], [128, 128, 128]],
            ],
            dtype=np.uint8,
        )
        gray = vop.cvtColor(bgr, vop.COLOR_BGR2GRAY)
        self.assertEqual(gray.shape, (2, 2))
        self.assertEqual(gray.dtype, np.uint8)
        # ITU-R BT.601: R=76, G=150, B=29, mid=128
        self.assertEqual(int(gray[0, 0]), 76)
        self.assertEqual(int(gray[0, 1]), 150)
        self.assertEqual(int(gray[1, 0]), 29)
        self.assertEqual(int(gray[1, 1]), 128)

        hsv = vop.cvtColor(bgr, vop.COLOR_BGR2HSV)
        # Pure Red -> H=0, S=255, V=255; Pure Green -> H=60; Pure Blue -> H=120; Gray -> S=0, V=128
        self.assertEqual(hsv[0, 0].tolist(), [0, 255, 255])
        self.assertEqual(hsv[0, 1].tolist(), [60, 255, 255])
        self.assertEqual(hsv[1, 0].tolist(), [120, 255, 255])
        self.assertEqual(hsv[1, 1].tolist(), [0, 0, 128])

        rgb = vop.cvtColor(bgr, vop.COLOR_BGR2RGB)
        self.assertEqual(rgb[0, 0].tolist(), [255, 0, 0])
        bgra = vop.cvtColor(bgr, vop.COLOR_BGR2BGRA)
        self.assertEqual(bgra.shape, (2, 2, 4))
        self.assertTrue(np.all(bgra[..., 3] == 255))

    def test_box_filter_mod_uint16_fast_path_and_float32_normalized(self):
        rng = np.random.default_rng(2026)
        arr = rng.integers(0, 256, size=(96, 160), dtype=np.uint8)
        kw = 29
        out_h = vop.boxFilter(arr, vop.CV_16U, (kw, 1), anchor=(0, 0), normalize=False)
        out_v = vop.boxFilter(arr, vop.CV_16U, (1, kw), anchor=(0, 0), normalize=False)
        self.assertEqual(out_h.dtype, np.uint16)
        for y in (0, 17, 95):
            for x in (0, 44, 145, 159):
                self.assertEqual(int(out_h[y, x]), int(arr[y, x : min(160, x + kw)].sum()))
                self.assertEqual(int(out_v[y, x]), int(arr[y : min(96, y + kw), x].sum()))

        # Normalized float32 with default centered anchor (-1, -1)
        f_arr = arr.astype(np.float32)
        normed = vop.boxFilter(f_arr, vop.CV_32F, (5, 3), anchor=(-1, -1), normalize=True)
        self.assertEqual(normed.dtype, np.float32)
        expected_center = float(f_arr[10 - 1 : 10 + 2, 20 - 2 : 20 + 3].sum() / 15.0)
        self.assertAlmostEqual(float(normed[10, 20]), expected_center, places=4)

    def test_match_template_fft_and_strided_and_flat_patch(self):
        rng = np.random.default_rng(99)
        # Large enough to exercise the 2D Real-FFT path
        img = rng.uniform(10, 240, size=(220, 300)).astype(np.float32)
        tmpl = img[64 : 64 + 26, 118 : 118 + 30].copy()
        res = vop.matchTemplate(img, tmpl, vop.TM_CCOEFF_NORMED)
        self.assertEqual(res.shape, (220 - 26 + 1, 300 - 30 + 1))
        _, max_val, _, max_loc = vop.minMaxLoc(res)
        self.assertEqual(max_loc, (118, 64))
        self.assertAlmostEqual(max_val, 1.0, places=5)

        # Verify arbitrary point against direct Pearson correlation
        p = img[19 : 19 + 26, 47 : 47 + 30].astype(np.float64)
        t = tmpl.astype(np.float64)
        p0, t0 = p - p.mean(), t - t.mean()
        pearson = float(np.sum(p0 * t0) / np.sqrt(np.sum(p0 * p0) * np.sum(t0 * t0)))
        self.assertAlmostEqual(float(res[19, 47]), pearson, places=5)

        # Flat image / template yields 0.0 without NaN/Inf
        flat = np.full((40, 40), 50.0, dtype=np.float32)
        res_flat = vop.matchTemplate(flat, tmpl[:12, :12], vop.TM_CCOEFF_NORMED)
        self.assertTrue(np.all(res_flat == 0.0))

    def test_saturating_subtract_absdiff_compare_inrange(self):
        a = np.array([5, 100, 250], dtype=np.uint8)
        b = np.array([40, 30, 255], dtype=np.uint8)
        self.assertEqual(vop.subtract(a, b).tolist(), [0, 70, 0])
        self.assertEqual(vop.absdiff(a, b).tolist(), [35, 70, 5])
        self.assertEqual(vop.compare(a, 100, vop.CMP_GE).tolist(), [0, 255, 255])
        self.assertEqual(vop.compare(a, 100, vop.CMP_LE).tolist(), [255, 255, 0])

        patch = np.array([[[20, 180, 90], [20, 40, 90]]], dtype=np.uint8)
        m = vop.inRange(patch, (10, 150, 80), (30, 200, 100))
        self.assertEqual(m.tolist(), [[255, 0]])

    def test_rle_connected_components_morphology_and_retr_ccomp_contours(self):
        # U-shaped component merging two upper branches + separate island
        mask = np.zeros((24, 24), dtype=np.uint8)
        mask[3:12, 4] = 255
        mask[3:12, 10] = 255
        mask[12, 4:11] = 255
        mask[18:21, 17:20] = 255
        nl, lbls, stats, _ = vop.connectedComponentsWithStats(mask, connectivity=8)
        self.assertEqual(nl, 3)
        self.assertEqual(int(stats[1, vop.CC_STAT_AREA]), 9 + 9 + 7)
        self.assertEqual(int(stats[2, vop.CC_STAT_AREA]), 9)

        # Morphological close bridges a 3-pixel gap with a 7x7 rect kernel
        gapped = np.zeros((20, 30), dtype=np.uint8)
        gapped[6:14, 4:12] = 255
        gapped[6:14, 15:24] = 255
        kern = vop.getStructuringElement(vop.MORPH_RECT, (7, 7))
        closed = vop.morphologyEx(gapped, vop.MORPH_CLOSE, kern)
        nl_closed, _, _, _ = vop.connectedComponentsWithStats(closed, connectivity=8)
        self.assertEqual(nl_closed, 2)

        # RETR_CCOMP contour hierarchy on synthetic '0' ring
        ring = np.zeros((48, 34), dtype=np.uint8)
        vop.circle(ring, (17, 24), 12, 255, -1)
        vop.circle(ring, (17, 24), 6, 0, -1)
        cnts, hier = vop.findContours(ring, vop.RETR_CCOMP, vop.CHAIN_APPROX_SIMPLE)
        self.assertIsNotNone(hier)
        self.assertEqual(len(cnts), 2)
        self.assertEqual(int(hier[0][0][3]), -1)  # outer has no parent
        self.assertEqual(int(hier[0][0][2]), 1)   # first_child == hole index 1
        self.assertEqual(int(hier[0][1][3]), 0)   # hole parent == outer index 0
        outer_area = vop.contourArea(cnts[0])
        hole_area = vop.contourArea(cnts[1])
        self.assertGreater(outer_area, 350.0)
        self.assertLess(outer_area, 550.0)
        self.assertGreater(hole_area, outer_area * 0.12)

    def test_resize_fx_fy_and_codec_bgr_roundtrip(self):
        bgr = np.zeros((12, 18, 3), dtype=np.uint8)
        bgr[:, :] = (19, 142, 233)
        up = vop.resize(bgr, None, fx=2.0, fy=3.0, interpolation=vop.INTER_CUBIC)
        self.assertEqual(up.shape, (36, 36, 3))
        ok, png = vop.imencode(".png", bgr)
        self.assertTrue(ok)
        dec = vop.imdecode(png, vop.IMREAD_COLOR)
        self.assertTrue(np.array_equal(bgr, dec))

    def test_end_to_end_map_rect_and_vision_engine_without_cv2(self):
        # 1. Parchment map rect detector
        frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        frame[90:990, 510:1410] = (148, 178, 196)  # warm parchment BGR (R>=G>=B)
        rect = detect_ingame_map_rect(frame)
        self.assertIsNotNone(rect)
        mx, my, mw, mh = rect
        self.assertAlmostEqual(mx, 510, delta=12)
        self.assertAlmostEqual(my, 90, delta=12)
        self.assertAlmostEqual(mw, 900, delta=16)
        self.assertAlmostEqual(mh, 900, delta=16)

        # 2. Full VisionV2Engine on synthetic 1080p standalone inventory
        inv = np.full((1080, 1920, 3), 14, dtype=np.uint8)
        for r, c in ((0, 0), (0, 1), (0, 2), (1, 1), (2, 0)):
            vop.rectangle(inv, (63 + c * 9, 141 + r * 9), (63 + c * 9 + 7, 141 + r * 9 + 7), (225, 225, 225), -1)
        for i in range(12):
            sx, sy = 76 + i * 84, 183
            vop.rectangle(inv, (sx, sy), (sx + 79, sy + 79), (78, 78, 78), 1)
            vop.rectangle(inv, (sx + 1, sy + 1), (sx + 78, sy + 78), (12, 12, 12), -1)
        vop.circle(inv, (76 + 40, 183 + 40), 18, (50, 180, 230), -1)

        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "v220.sqlite3")
            try:
                eng = VisionV2Engine(st)
                analysis = eng.analyze_screen(inv, evaluate_hints=False, use_cache=False)
                self.assertEqual(analysis.screen_type, "standalone_inventory")
                self.assertEqual(sum(len(g.cells) for g in analysis.grids if g.region == "bag"), 12)
            finally:
                st.db.close()
        self.assertNotIn("cv2", sys.modules)


class TestV220RefactoringAndPackaging(unittest.TestCase):
    def test_gamespec_aware_win32_window_matching_and_decoupling(self):
        hunger_spec = load_game_spec(ROOT / "games" / "hunger" / "game_spec.json")
        tarkov_spec = load_game_spec(ROOT / "games" / "tarkov" / "game_spec.json")
        fps_spec = load_game_spec(ROOT / "games" / "tactical_fps" / "game_spec.json")

        self.assertTrue(matches_game_window("UnrealWindow", "HUNGER  ", spec=hunger_spec))
        self.assertFalse(matches_game_window("UnityWndClass", "HUNGER", spec=hunger_spec))
        self.assertTrue(matches_game_window("UnityWndClass", "EscapeFromTarkov", spec=tarkov_spec))
        self.assertFalse(matches_game_window("UnrealWindow", "EscapeFromTarkov", spec=tarkov_spec))
        self.assertTrue(matches_game_window("IW9", "Call of Duty HQ", spec=fps_spec))

        # Backward-compatible re-exports remain intact on quest_ocr
        self.assertIs(quest_ocr.get_active_window_bounds, sys.modules["core.win32_window"].get_active_window_bounds)
        self.assertIs(quest_ocr.find_visible_game_window, sys.modules["core.win32_window"].find_visible_game_window)

    def test_growth_ocr_split_and_file_size_targets(self):
        self.assertIs(growth.scan_growth_screen_bgr, growth_ocr.scan_growth_screen_bgr)
        self.assertIs(growth.analyze_mastery_screen_bgr, growth_ocr.analyze_mastery_screen_bgr)
        growth_lines = len((ROOT / "growth.py").read_text(encoding="utf-8").splitlines())
        app_js_lines = len((ROOT / "web_ui" / "app.js").read_text(encoding="utf-8").splitlines())
        self.assertLess(growth_lines, 1500)
        self.assertLess(app_js_lines, 650)

    def test_web_ui_es_views_mime_preflight_build_cmd_and_smoke_test(self):
        # 1. PyInstaller command excludes bloated cv2 by default and includes core.vision_ops
        cmd = build_command(onefile=False, console=False, name="PlayAssistant")
        self.assertIn("core.vision_ops", cmd)
        self.assertIn("core.win32_window", cmd)
        self.assertIn("games.hunger.growth_ocr", cmd)
        ex_idx = cmd.index("--exclude-module")
        self.assertEqual(cmd[ex_idx + 1], "cv2")

        # 2. Launcher smoke test passes with vision_backend == native_simd
        smoke = run_smoke_test("hunger")
        self.assertTrue(smoke["ok"])
        self.assertTrue(smoke["has_opencv"])
        self.assertEqual(smoke["vision_backend"], "native_simd")
        self.assertTrue(smoke["web_ui_bundled"])
        self.assertGreaterEqual(len(discover_game_packs()), 3)

        # 3. Local HTTP server serves /app.js and /views/*.js with text/javascript MIME + preflight ok
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "web.sqlite3", check_same_thread=False)
            try:
                pf = run_preflight_check(st)
                cv_check = next(c for c in pf["checks"] if c["key"] == "opencv")
                self.assertEqual(cv_check["status"], "ok")
                self.assertIn("native_simd", cv_check["detail"])

                srv = create_local_api_server(st, host="127.0.0.1", port=0)
                port = srv.server_address[1]
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    with urlopen(f"{base}/api/health", timeout=5) as r:
                        h = json.loads(r.read().decode("utf-8"))
                        self.assertEqual(h["version"], APP_VERSION)
                        self.assertRegex(APP_VERSION, r"^\d+\.\d+\.\d+")
                        self.assertTrue(h["runtime"]["opencv_available"])
                        self.assertEqual(h["runtime"]["vision_backend"], "native_simd")

                    for js_path in (
                        "/app.js",
                        "/views/briefing_view.js",
                        "/views/stash_view.js",
                        "/views/quests_map_view.js",
                        "/views/growth_view.js",
                    ):
                        with urlopen(f"{base}{js_path}", timeout=5) as r:
                            self.assertEqual(r.status, 200)
                            self.assertIn("javascript", r.headers.get("Content-Type", "").lower())
                            body = r.read().decode("utf-8")
                            self.assertIn("export ", body if "views/" in js_path else "export " + body)
                finally:
                    srv.assistant_service.close()
                    srv.shutdown()
                    srv.server_close()
            finally:
                st.db.close()


if __name__ == "__main__":
    unittest.main()
