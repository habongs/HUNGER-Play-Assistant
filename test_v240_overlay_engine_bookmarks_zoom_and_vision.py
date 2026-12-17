"""v2.4.0 Regression Tests:
- Custom Reusable Win32 Per-Pixel ARGB Overlay Engine (`core/overlay_engine.py`, `OverlayToastWindow`)
- Exact OpenCV `INTER_AREA` Parity, ±1px Digit Reading Recovery, & `조잡한 0법풀`/`해진자루 I`/`아편` Hover Fix
- Permanent User Map Bookmarks (`core/map_bookmarks.py`, `HA_MapBookmark`, REST API E2E)
- Interactive Zoom & Pan-Tracking In-Game `]` Map Overlay (`map_overlay.py`)
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np

from core import vision_ops as cv2
from core.api_service import APP_VERSION
from core.map_bookmarks import (
    BOOKMARK_CATEGORIES,
    DEFAULT_MAP_BOOKMARK_KEY,
    MAP_BOOKMARK_KEY_PRESETS,
    cardinal_bearing_from,
    delete_permanent_bookmark,
    list_permanent_bookmarks,
    map_bookmark_key_meta,
    save_permanent_bookmark,
)
from core.overlay_engine import (
    CLICKTHROUGH_EX_STYLES,
    ENGINE_NAME as OVERLAY_ENGINE_NAME,
    GWL_EXSTYLE,
    ArgbOverlaySurface,
    ArgbPainter,
    OverlayEngine,
    parse_hex_rgba,
    rgba_to_premultiplied_bgra,
)
from full_slot_overlay import OverlayToastWindow
from local_api import create_local_api_server
from map_overlay import (
    MapQuestOverlayWindow,
    estimate_map_viewport,
    prepare_ref_map_gray,
    project_norm_to_screen,
    screen_to_norm_map,
)
from quest_map_guide import resolve_map_quest_pins
from store import Store
from tooltip_icons import TOOLTIPS, resolve_hover
from vision_v2.geometry import read_slot_quantity


def _seed_store(db_path: Path, *, check_same_thread: bool = True) -> Store:
    st = Store(db_path, check_same_thread=check_same_thread)
    with st.db:
        st.db.executemany(
            "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
            [
                ("ID_Med_Ampoule_Common", "Crude Ampoule", "조잡한 앰풀", "조악한 앰풀", "Medicine", "Common", 120, 5, "C", "[]"),
                ("ID_Med_Ampoule_Uncommon", "Basic Ampoule", "기본 앰풀", "기본 앰풀", "Medicine", "Uncommon", 158, 5, "B", "[]"),
                ("ID_HipBag_Uncommon01", "Worn Pouch", "해진 자루", "해진 자루", "Bags", "Uncommon", 320, 1, "B", "[]"),
                ("ID_Med_Epic02", "Opium", "아편", "아편", "Medicine", "Epic", 1200, 3, "A", "[]"),
                ("ID_Rare_Opium", "Opium", "아편", "아편", "Generic", "Rare", 850, 3, "B", "[]"),
                ("ID_Ammunition_01_Crude", "Crude Ammunition", "조잡한 탄약", "조잡한 탄약", "Ammunition", "Common", 20, 30, "C", "[]"),
            ],
        )
    return st


def _http_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class TestV240CustomOverlayEngine(unittest.TestCase):
    def test_rgba_hex_and_premultiplied_bgra_math(self):
        self.assertEqual(parse_hex_rgba("#53F291", 200), (0x53, 0xF2, 0x91, 200))
        self.assertEqual(parse_hex_rgba("#0F0", 128), (0, 255, 0, 128))
        p = ArgbPainter(4, 4)
        # 50% alpha pure red (255, 0, 0, 128) -> premultiplied B=0, G=0, R=128, A=128
        p.rect(0, 0, 3, 3, fill=(255, 0, 0, 128))
        raw = rgba_to_premultiplied_bgra(p.image)
        self.assertEqual(len(raw), 4 * 4 * 4)
        self.assertEqual(tuple(raw[:4]), (0, 0, 128, 128))

    @unittest.skipUnless(sys.platform == "win32", "Windows-only UpdateLayeredWindow test")
    def test_native_argb_surface_present_clickthrough_and_manager(self):
        from core.overlay_engine import _get_api

        eng = OverlayEngine(exclude_capture=True)
        surf = eng.get_or_create("v240_unit")
        try:
            p = ArgbPainter(220, 48)
            p.rounded_panel(0, 0, 219, 47, radius=8, fill="#0A1216", fill_alpha=230, outline="#53F291")
            p.text(14, 24, "자체 ARGB 오버레이", color="#ECF5F7", size=12, bold=True, anchor="lm")
            ok = surf.present(p.image, x=32, y=32, global_alpha=220)
            self.assertTrue(ok)
            self.assertTrue(surf.visible)
            self.assertGreater(surf.hwnd, 0)
            ex = int(_get_api().user32.GetWindowLongW(surf.hwnd, GWL_EXSTYLE))
            self.assertEqual(ex & CLICKTHROUGH_EX_STYLES, CLICKTHROUGH_EX_STYLES)
            summary = eng.status_summary()
            self.assertEqual(summary["engine"], OVERLAY_ENGINE_NAME)
            self.assertIn("v240_unit", summary["visible_surfaces"])
            eng.hide_all()
            self.assertFalse(surf.visible)
        finally:
            eng.destroy_all()

    @unittest.skipUnless(sys.platform == "win32", "Windows-only ARGB toast test")
    def test_overlay_toast_window_uses_native_argb_engine(self):
        root = tk.Tk()
        root.withdraw()
        try:
            toast = OverlayToastWindow(root)
            self.assertTrue(toast._use_argb)
            toast.show("[Ins] 영구 북마크 저장 완료", bounds=(40, 40, 800, 600), color="#38BDF8", duration_ms=5000)
            self.assertTrue(toast.visible)
            self.assertGreater(toast.hwnd, 0)
            toast.hide()
            self.assertFalse(toast.visible)
            toast.destroy()
        finally:
            root.destroy()


class TestV240VisionParityDigitsAndAmpouleRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = _seed_store(Path(self.tmp.name) / "v240_vision.sqlite3")

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_inter_area_exact_box_averaging_and_zero_cv2_runtime(self):
        self.assertNotIn("cv2", sys.modules)
        # Verify exact fractional area integration on 80x80 -> 36x36 constant & gradient patches
        const = np.full((80, 80, 3), 137, dtype=np.uint8)
        out_c = cv2.resize(const, (36, 36), interpolation=cv2.INTER_AREA)
        self.assertEqual(out_c.shape, (36, 36, 3))
        self.assertTrue(np.all(out_c == 137))

        # Exact 2x integer block downscale check
        grid = np.zeros((40, 40), dtype=np.uint8)
        grid[0::2, 0::2] = 200
        down = cv2.resize(grid, (20, 20), interpolation=cv2.INTER_AREA)
        self.assertTrue(np.all(down == 50))

    def test_read_slot_quantity_recovers_1px_vertical_shift_and_3_digits(self):
        # Craft synthetic 80x80 slot matching HUNGER's calibrated glyph '5' (w=7, top=63..75, area=27)
        # shifted down by +1px (top=64..76), reproducing the real-game tool-belt Ampoule miss!
        slot = np.zeros((80, 80, 3), dtype=np.uint8)
        # Draw a connected 7x12 '5'-like stroke with area=27 inside x=[66..73), y=[64..76)
        pts = (
            [(x, 64) for x in range(66, 73)]          # 7 px top bar
            + [(66, y) for y in range(65, 70)]        # 5 px left stem
            + [(x, 69) for x in range(67, 73)]        # 6 px mid bar
            + [(72, y) for y in range(70, 76)]        # 6 px right leg
            + [(x, 75) for x in range(69, 72)]        # 3 px bottom tail -> total 27 px!
        )
        for ux, vy in pts:
            slot[vy, ux] = (210, 210, 210)
        qty, marker, num = read_slot_quantity(slot, 0, 0, 80, 80)
        self.assertEqual(qty, 5)
        self.assertEqual(marker, "")
        self.assertEqual(num, 5)

        # Also verify 3-digit stack ('111', each '1' is w=4, top=62..71, area=18)
        slot3 = np.zeros((80, 80, 3), dtype=np.uint8)
        for base_x in (58, 64, 70):
            # 4x9 connected '1' glyph: vertical 2px spine (9*2=18px) + top-left serif & base
            for vy in range(62, 71):
                slot3[vy, base_x + 2] = (215, 215, 215)
                slot3[vy, base_x + 3] = (215, 215, 215)
            slot3[63, base_x] = (215, 215, 215)
            slot3[63, base_x + 1] = (215, 215, 215)
            # area = 18 + 2 = 20 (within 17..22!)
        qty3, mk3, num3 = read_slot_quantity(slot3, 0, 0, 80, 80)
        self.assertEqual(qty3, 111)
        self.assertEqual(mk3, "")
        self.assertEqual(num3, 111)

    def test_hover_recovery_for_crude_ampoule_zero_split_trailing_noise_and_opium_disambig(self):
        fake_icon = bytes(range(75))

        # 1. Live log failure: Windows OCR split '앰' into '0법' -> '조잡한 0법풀'
        iid, reason = resolve_hover(self.store, fake_icon, ["조잡한 0법풀"], allow_fuzzy=False)
        self.assertEqual(iid, "ID_Med_Ampoule_Common")
        self.assertEqual(reason, "spelling")

        # 2. Live log failure: trailing OCR border noise '해진자루 I'
        iid2, reason2 = resolve_hover(self.store, fake_icon, ["해진자루 I"], allow_fuzzy=False)
        self.assertEqual(iid2, "ID_HipBag_Uncommon01")
        self.assertEqual(reason2, "spelling")

        # 3. Duplicate Korean name '아편' -> stays ambiguous without visual ID, resolves WITH visual ID
        iid3a, reason3a = resolve_hover(self.store, fake_icon, ["아편"], allow_fuzzy=False)
        self.assertIsNone(iid3a)
        self.assertEqual(reason3a, "ambiguous")

        iid3b, reason3b = resolve_hover(
            self.store, fake_icon, ["아편"], allow_fuzzy=False, visual_item_id="ID_Med_Epic02",
        )
        self.assertEqual(iid3b, "ID_Med_Epic02")
        self.assertEqual(reason3b, "spelling")

        # Preview-only OCR recoveries must NEVER teach icons into slot.tooltips.v1
        self.assertEqual(json.loads(self.store.get(TOOLTIPS, "{}")), {})


class TestV240PermanentBookmarksAndZoomMapOverlay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "v240_maps.sqlite3"
        self.store = _seed_store(self.db_path, check_same_thread=False)

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_cardinal_bearing_directions(self):
        self.assertEqual(cardinal_bearing_from((0.5, 0.5), (0.5, 0.1)), ("북", 0))
        self.assertEqual(cardinal_bearing_from((0.5, 0.5), (0.9, 0.5)), ("동", 90))
        self.assertEqual(cardinal_bearing_from((0.5, 0.5), (0.5, 0.9)), ("남", 180))
        self.assertEqual(cardinal_bearing_from((0.5, 0.5), (0.1, 0.5)), ("서", 270))

    def test_permanent_bookmarks_crud_profile_scope_and_quest_override_isolation(self):
        # Create a second profile and stay on profile 1 while creating bookmarks
        p1_id = self.store.active_profile_id
        p2 = self.store.profiles.create("부캐 에바", "eva", 5)
        self.store.profiles.switch(p1_id)

        bm_shared = save_permanent_bookmark(
            self.store,
            map_id="sarlat_farm",
            nx=0.45,
            ny=0.62,
            label="[여관] 부인",
            category="landmark",
            memo="2층 금고 확인",
            shared=True,
        )
        bm_local = save_permanent_bookmark(
            self.store,
            map_id="sarlat_farm",
            nx=0.72,
            ny=0.28,
            label="북동 탈출구",
            category="extract",
            shared=False,
        )
        self.assertEqual(bm_shared.profile_id, 0)
        self.assertEqual(len(list_permanent_bookmarks(self.store, "sarlat_farm")), 2)

        # Switch to p2: sees shared bookmark, does NOT see p1's private bookmark
        self.store.profiles.switch(p2.profile_id)
        p2_bms = list_permanent_bookmarks(self.store, "sarlat_farm")
        self.assertEqual([b.bookmark_id for b in p2_bms], [bm_shared.bookmark_id])

        # Relocate shared bookmark and verify update persists
        moved = save_permanent_bookmark(
            self.store,
            map_id="sarlat_farm",
            nx=0.51,
            ny=0.80,
            label="[여관] 부인",
            category="landmark",
            memo="남쪽 위치",
            shared=True,
            bookmark_id=bm_shared.bookmark_id,
        )
        self.assertAlmostEqual(moved.ny, 0.80, places=3)
        self.assertEqual(moved.bearing_ko, "남")

        # Delete local bookmark, verify shared remains
        self.assertTrue(delete_permanent_bookmark(self.store, bm_local.bookmark_id))
        self.assertEqual(len(list_permanent_bookmarks(self.store, "sarlat_farm")), 1)

    def test_rest_api_bookmarks_e2e_and_health_engine_metadata(self):
        server = create_local_api_server(self.store, host="127.0.0.1", port=0)
        port = server.server_address[1]
        base = f"http://127.0.0.1:{port}"
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            code, health = _http_json(f"{base}/api/health")
            self.assertEqual(code, 200)
            self.assertEqual(health["version"], APP_VERSION)
            self.assertEqual(health["runtime"]["vision_backend"], "native_simd")
            self.assertEqual(health["runtime"]["overlay_engine"], OVERLAY_ENGINE_NAME)

            # Save a quest coordinate override first to prove total isolation from bookmarks
            code_ov, _ = _http_json(
                f"{base}/api/maps/pin-override",
                method="POST",
                payload={"map_id": "jacques_bridge", "quest_id": "[메인] 테스트", "nx": 0.33, "ny": 0.44, "label": "테스트"},
            )
            self.assertEqual(code_ov, 200)

            # Create permanent bookmark
            code_c, created = _http_json(
                f"{base}/api/maps/bookmarks",
                method="POST",
                payload={
                    "map_id": "jacques_bridge",
                    "nx": 0.62,
                    "ny": 0.38,
                    "label": "열쇠 상자",
                    "category": "key",
                    "memo": "지하 계단 옆",
                    "shared": True,
                },
            )
            self.assertEqual(code_c, 200)
            bid = created["bookmark"]["bookmark_id"]
            self.assertEqual(created["bookmark"]["category"], "key")
            self.assertEqual(len(created["map"]["bookmarks"]), 1)
            self.assertEqual(len(created["map"]["bookmark_categories"]), len(BOOKMARK_CATEGORIES))

            # GET /api/maps/jacques_bridge/bookmarks returns only the bookmark, NOT the quest override
            code_g, listed = _http_json(f"{base}/api/maps/jacques_bridge/bookmarks")
            self.assertEqual(code_g, 200)
            self.assertEqual([b["bookmark_id"] for b in listed["bookmarks"]], [bid])

            # DELETE bookmark leaves quest override intact
            code_d, deleted = _http_json(f"{base}/api/maps/bookmarks/{bid}", method="DELETE")
            self.assertEqual(code_d, 200)
            self.assertEqual(deleted["deleted_id"], bid)
            code_g2, listed2 = _http_json(f"{base}/api/maps/jacques_bridge/bookmarks")
            self.assertEqual(code_g2, 200)
            self.assertEqual(listed2["bookmarks"], [])
            ov_count = int(
                self.store.db.execute(
                    "SELECT COUNT(*) FROM HA_MapBookmark WHERE source='user_calibrated'"
                ).fetchone()[0]
            )
            self.assertEqual(ov_count, 1)

            # Configurable 60%/TKL-safe map bookmark key (default Alt+B, plus MMB/B/;/F2/Insert/OFF)
            code_ov0, ov0 = _http_json(f"{base}/api/settings/overlay")
            self.assertEqual(code_ov0, 200)
            self.assertEqual(ov0["map_bookmark_key"], DEFAULT_MAP_BOOKMARK_KEY)
            self.assertEqual(DEFAULT_MAP_BOOKMARK_KEY, "alt_b")
            self.assertEqual(len(ov0["map_bookmark_key_options"]), len(MAP_BOOKMARK_KEY_PRESETS))
            self.assertEqual(map_bookmark_key_meta("mmb")["short"], "휠클릭")
            code_ov1, ov1 = _http_json(
                f"{base}/api/settings/overlay",
                method="POST",
                payload={"map_bookmark_key": "mmb"},
            )
            self.assertEqual(code_ov1, 200)
            self.assertEqual(ov1["settings"]["map_bookmark_key"], "mmb")
            code_bad, _ = _http_json(
                f"{base}/api/settings/overlay",
                method="POST",
                payload={"map_bookmark_key": "nonexistent_key"},
            )
            self.assertEqual(code_bad, 400)
        finally:
            server.shutdown()
            server.server_close()
            t.join(timeout=2)

    def test_zoom_pan_projection_roundtrip_and_viewport_estimation(self):
        map_rect = (200, 100, 800, 800)
        # 2.5x zoom centered around (0.40..0.80, 0.25..0.65)
        vp = (0.40, 0.25, 0.40, 0.40)
        sx, sy, onscreen = project_norm_to_screen(0.60, 0.45, vp, map_rect)
        self.assertTrue(onscreen)
        self.assertEqual((sx, sy), (600, 500))  # exact center of (200..1000, 100..900)
        inv = screen_to_norm_map((sx, sy), vp, map_rect)
        self.assertIsNotNone(inv)
        self.assertAlmostEqual(inv[0], 0.60, places=3)
        self.assertAlmostEqual(inv[1], 0.45, places=3)

        # Off-screen pin clamps cleanly to border
        ox, oy, off_on = project_norm_to_screen(0.05, 0.45, vp, map_rect)
        self.assertFalse(off_on)
        self.assertLessEqual(ox, 230)

        # Multi-scale viewport tracking test on rich synthetic parchment map (non-periodic unique landmarks!)
        rng = np.random.default_rng(2026)
        base_noise = rng.integers(80, 210, size=(64, 64, 3), dtype=np.uint8)
        ref_bgr = cv2.resize(base_noise, (640, 640), interpolation=cv2.INTER_CUBIC)
        # Overlay unique high-contrast roads & landmark circles across quadrants
        for _ in range(35):
            cx, cy = int(rng.integers(30, 610)), int(rng.integers(30, 610))
            rad = int(rng.integers(10, 34))
            val = int(rng.integers(25, 240))
            y0, y1 = max(0, cy - rad), min(640, cy + rad)
            x0, x1 = max(0, cx - rad), min(640, cx + rad)
            ref_bgr[y0:y1, x0:x1] = (val, max(0, val - 10), min(255, val + 12))
        ref_gray = prepare_ref_map_gray(ref_bgr)

        for vx, vy, z in ((0.0, 0.0, 1.0), (0.28, 0.14, 1.75), (0.45, 0.36, 2.60)):
            vw = 1.0 / z
            x0, y0 = int(vx * 640), int(vy * 640)
            x1, y1 = int((vx + vw) * 640), int((vy + vw) * 640)
            view = cv2.resize(ref_bgr[y0:y1, x0:x1], (600, 600), interpolation=cv2.INTER_LINEAR)
            est = estimate_map_viewport(view, ref_gray)
            self.assertIsNotNone(est, f"Failed viewport estimation at z={z}")
            got_vp, sc = est
            self.assertGreater(sc, 0.70)
            self.assertLess(abs(got_vp[0] - vx), 0.03)
            self.assertLess(abs(got_vp[1] - vy), 0.03)
            self.assertLess(abs(got_vp[2] - vw), 0.035)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only map overlay bookmark rendering test")
    def test_map_overlay_window_renders_bookmarks_and_zoom_updates(self):
        bm = save_permanent_bookmark(
            self.store,
            map_id="sarlat_farm",
            nx=0.16,
            ny=0.84,
            label="[여관] 부인",
            category="landmark",
            memo="테스트 메모",
            shared=True,
        )
        pins, others = resolve_map_quest_pins(self.store, "sarlat_farm")
        root = tk.Tk()
        root.withdraw()
        try:
            ov = MapQuestOverlayWindow(root)
            ov.show_map_pins("sarlat_farm", (100, 80, 800, 800), pins, others, bookmarks=[bm])
            root.update()
            self.assertTrue(ov.visible)
            self.assertTrue(ov.canvas.find_withtag("bookmark"))
            bx, by = ov._bm_coords[0]
            # Hover right on the permanent bookmark -> opens bookmark detail card!
            ov.update_hover_point((bx, by))
            self.assertEqual(ov._hovered_bm_idx, 0)
            self.assertTrue(ov.canvas.find_withtag("card_bg"))

            # Zoom in 2x -> bookmark screen coordinate updates cleanly
            old_pos = ov._bm_coords[0]
            ov.update_viewport((0.25, 0.25, 0.50, 0.50))
            self.assertNotEqual(ov._bm_coords[0], old_pos)
            ov.hide()
            ov.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
