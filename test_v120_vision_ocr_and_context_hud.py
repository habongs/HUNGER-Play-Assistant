"""Unit & integration tests for v1.2.0:
  - Lighting / HDR / Gamma-resilient fused matcher (`core/matching_math.py`)
  - Native WinRT OCR & Capture backend adapters (`core/native_ocr.py`, `core/capture_backends.py`)
  - Context-Aware Hotkey HUD (`core/hud_context.py`, `hotkey_hud.py`)
  - 1-Click Icon Template Stats / Reassign / Forget (`core/icon_override.py` + REST API)
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

import numpy as np

from core import (
    HUD_CONTEXT_HEADERS,
    build_slot_mask_rows,
    create_best_capture_backend,
    detect_capture_backends,
    detect_ocr_backends,
    extract_fused_template_features,
    get_game_spec,
    resolve_hud_context,
)
from core.native_ocr import _bgr_to_bgra_bytes
from hotkey_hud import build_hotkey_hud_entries
from local_api import create_local_api_server
from store import Store


class FusedLightingMatcherTests(unittest.TestCase):
    def setUp(self):
        spec = get_game_spec("hunger")
        self.mask = np.asarray(build_slot_mask_rows(36, spec.vision.icon_mask), dtype=np.uint8) > 0

    def test_self_similarity_is_exact_unity_for_color_and_grayscale(self):
        rng = np.random.default_rng(42)
        color_tmpl = rng.integers(20, 230, size=(36, 36, 3), dtype=np.uint8)
        _, u_color = extract_fused_template_features(color_tmpl, self.mask)
        self.assertAlmostEqual(float(np.dot(u_color, u_color)), 1.0, places=5)

        gray_plane = rng.integers(30, 210, size=(36, 36, 1), dtype=np.uint8)
        gray_tmpl = np.repeat(gray_plane, 3, axis=2)
        _, u_gray = extract_fused_template_features(gray_tmpl, self.mask)
        self.assertAlmostEqual(float(np.dot(u_gray, u_gray)), 1.0, places=5)

    def test_resilience_to_hdr_bloom_dark_gamma_and_material_separation(self):
        # Reference icon: copper bar (warm orange diagonal bar on dark slate)
        ref = np.full((36, 36, 3), (28, 30, 34), dtype=np.uint8)
        for y in range(8, 28):
            for x in range(8, 28):
                if abs(x - y) <= 5:
                    ref[y, x] = (55, 125, 220)  # BGR warm copper

        # Query: same copper bar subjected to dark dungeon gamma (x^1.55) + HDR bloom corner
        norm_f = (ref.astype(np.float32) / 255.0) ** 1.55
        distorted = np.clip(norm_f * 230.0 + np.array([6.0, 4.0, -3.0]), 0, 255).astype(np.uint8)
        distorted[14:17, 14:17] = (250, 252, 255)  # Specular HDR highlight

        # Distractor 1: same shape, different material (cold blue/silver bar)
        silver_bar = np.full((36, 36, 3), (28, 30, 34), dtype=np.uint8)
        for y in range(8, 28):
            for x in range(8, 28):
                if abs(x - y) <= 5:
                    silver_bar[y, x] = (225, 195, 150)  # BGR cool silver/blue

        # Distractor 2: same copper color, completely different shape (hollow ring)
        copper_ring = np.full((36, 36, 3), (28, 30, 34), dtype=np.uint8)
        yy, xx = np.ogrid[:36, :36]
        dist = np.sqrt((xx - 18) ** 2 + (yy - 18) ** 2)
        copper_ring[(dist >= 7.0) & (dist <= 11.5)] = (55, 125, 220)

        _, u_ref = extract_fused_template_features(ref, self.mask)
        _, u_q = extract_fused_template_features(distorted, self.mask)
        _, u_silver = extract_fused_template_features(silver_bar, self.mask)
        _, u_ring = extract_fused_template_features(copper_ring, self.mask)

        sim_true = float(np.dot(u_ref, u_q))
        sim_silver = float(np.dot(u_ref, u_silver))
        sim_ring = float(np.dot(u_ref, u_ring))

        self.assertGreater(sim_true, 0.88)
        self.assertGreater(sim_true - sim_silver, 0.10)
        self.assertGreater(sim_true - sim_ring, 0.25)


class NativeOcrCaptureAndContextHudTests(unittest.TestCase):
    def test_bgra_conversion_and_backend_discovery(self):
        bgr = np.zeros((10, 12, 3), dtype=np.uint8)
        bgr[:, :, 2] = 200
        raw, w, h = _bgr_to_bgra_bytes(bgr)
        self.assertEqual((w, h, len(raw)), (12, 10, 12 * 10 * 4))

        gray = np.full((8, 9), 77, dtype=np.uint8)
        raw_g, wg, hg = _bgr_to_bgra_bytes(gray)
        self.assertEqual((wg, hg, len(raw_g)), (9, 8, 9 * 8 * 4))

        ocr_info = detect_ocr_backends()
        self.assertIn(ocr_info["primary"], ("native_winrt", "native_winsdk", "rapidocr", "paddleocr", "powershell_winrt"))
        cap_info = detect_capture_backends()
        self.assertTrue(cap_info["gdi_srccopy"])
        backend = create_best_capture_backend(prefer_dxgi=False, gdi_fn=lambda _b: b"ok")
        self.assertEqual(backend.capture((0, 0, 10, 10)), b"ok")

    def test_context_aware_hotkey_hud_entries(self):
        self.assertEqual(resolve_hud_context(map_open=True, screen_type="stash_split"), "map")
        self.assertEqual(resolve_hud_context(growth_open=True), "growth")
        self.assertEqual(resolve_hud_context(screen_type="weapon_locker"), "inventory")
        self.assertEqual(resolve_hud_context(), "default")
        self.assertIn("인벤/창고", HUD_CONTEXT_HEADERS["inventory"])

        map_rows = build_hotkey_hud_entries(radial_short="MB4", overlay_on=True, context="map")
        self.assertEqual(map_rows[0].key, "]")
        self.assertTrue(map_rows[0].active)

        inv_rows = build_hotkey_hud_entries(radial_short="MB4", overlay_on=True, context="inventory")
        self.assertTrue(inv_rows[0].active)
        self.assertTrue(inv_rows[-1].active)
        self.assertIn("창고 스캔", inv_rows[-1].label)


class IconOverrideAPITests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        db_path = Path(self._tmp.name) / "v120.sqlite3"
        items_json = Path(self._tmp.name) / "items_db.json"
        items_json.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "items": [
                        {"id": "ID_Item_Wrong", "en": "Wrong Item", "ko": "잘못된 아이템", "category": "Generic", "base_price": 50, "max_stack": 1, "quests": []},
                        {"id": "ID_Item_Right", "en": "Right Item", "ko": "올바른 아이템", "category": "Generic", "base_price": 500, "max_stack": 1, "quests": []},
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.store = Store(db_path, check_same_thread=False)
        self.store.import_items(items_json)
        with self.store.db:
            self.store.set("vision_v2.templates.v1", json.dumps([{"id": "ID_Item_Wrong", "t": "dummy_b64"}]))
            self.store.set("vision_v2.wide_templates.v1", json.dumps([{"id": "ID_Item_Wrong", "t": "wide_b64"}]))

        self.server = create_local_api_server(self.store, host="127.0.0.1", port=0)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self):
        self.server.assistant_service.close()
        self.server.shutdown()
        self.server.server_close()
        self.store.db.close()
        self._tmp.cleanup()

    def _req(self, method: str, path: str, payload: dict | None = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_reassign_and_forget_templates_via_api(self):
        status, st0 = self._req("GET", "/api/vision/templates?item_id=ID_Item_Wrong")
        self.assertEqual(status, 200)
        self.assertEqual(st0["item"]["square_templates"], 1)
        self.assertEqual(st0["item"]["wide_templates"], 1)

        # 1-click reassign from Wrong -> Right
        status, moved = self._req(
            "POST",
            "/api/vision/reassign",
            {"from_item_id": "ID_Item_Wrong", "to_item_id": "ID_Item_Right"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(moved["total_moved"], 2)
        self.assertEqual(moved["to_name_ko"], "올바른 아이템")

        _, st_right = self._req("GET", "/api/vision/templates?item_id=ID_Item_Right")
        self.assertEqual(st_right["item"]["square_templates"], 1)
        self.assertEqual(st_right["item"]["wide_templates"], 1)

        # 1-click forget on Right -> cleanly removed
        status, forgot = self._req("POST", "/api/vision/forget", {"item_id": "ID_Item_Right"})
        self.assertEqual(status, 200)
        self.assertEqual(forgot["total_removed"], 2)
        _, st_after = self._req("GET", "/api/vision/templates?item_id=ID_Item_Right")
        self.assertEqual(st_after["item"]["square_templates"], 0)


if __name__ == "__main__":
    unittest.main()
