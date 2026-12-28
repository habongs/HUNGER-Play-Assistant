"""v3.2.0 Regression & Feature Tests:
- Player Red-Arrow Visual Detection on Expedition Parchment Maps (`detect_player_arrow_on_map`)
- Zero-OCR Real-Time Top Compass Heading Tracker (`detect_compass_heading`, Korean + English, 575p..1080p)
- Native 32-bit Per-Pixel ARGB Top Direction HUD (`render_compass_hud_rgba`, `build_compass_targets`, `CompassHudController`)
- Session-Only Temporary Raid Bookmarks & One-Key In-Game Hover Bookmark Deletion (`SessionMapNavigationState`, `MapQuestOverlayController`)
- Map Overlay Auto-Open ↔ Manual Mode (`Alt+]` toggle, held-`M` open latch, manual `]` suppression, `F6` mute) & REST API E2E
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from build_tools.build_exe import HIDDEN_IMPORTS
from compass_overlay import (
    CompassHudController,
    build_compass_targets,
    detect_compass_heading,
    render_compass_hud_rgba,
    shortest_angle_delta,
)
from core.api_service import APP_VERSION, AssistantAPIService
from core.map_bookmarks import (
    SessionMapNavigationState,
    compute_target_vector,
    format_distance_m,
    list_permanent_bookmarks,
    save_permanent_bookmark,
)
from core.overlay_engine import CLICKTHROUGH_EX_STYLES, GWL_EXSTYLE, OverlayDismissKeyWatcher, _get_api
from hotkey_hud import build_collapsed_whisper_text, build_hotkey_hud_entries
from local_api import create_local_api_server
from map_overlay import (
    MapQuestOverlayController,
    MapQuestOverlayWindow,
    detect_player_arrow_on_map,
    project_norm_to_screen,
)
from quest_map_guide import QUEST_MAP_PINS
from store import Store


def _seed_store(db_path: Path, *, check_same_thread: bool = True) -> Store:
    st = Store(db_path, check_same_thread=check_same_thread)
    with st.db:
        st.db.execute(
            "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) "
            "VALUES('ID_Wood_Plank', 'Plank', '판자', '판자', 'Generic', 'Common', 150, 5, 'C', '[]', 1)"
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


def _synthesize_parchment_map_with_arrow(
    width: int = 1920,
    height: int = 1080,
    *,
    arrow_norm_xy: tuple[float, float] | None = (0.604, 0.261),
    viewport: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    map_rect: tuple[int, int, int, int] = (450, 34, 1020, 992),
    add_sidebar_red_decoy: bool = True,
) -> np.ndarray:
    """Create a realistic 1080p frame with black sidebars, warm parchment sheet, sepia lines, and crimson player arrow."""
    bgr = np.full((height, width, 3), 12, dtype=np.uint8)
    mx, my, mw, mh = map_rect
    # Warm parchment RGB ~(195, 186, 174) -> BGR (174, 186, 195)
    bgr[my : my + mh, mx : mx + mw] = np.array([174, 186, 195], dtype=np.uint8)
    # Draw sepia/brown contour lines that must NEVER false-trigger crimson detection
    for row_off in range(60, mh - 60, 90):
        bgr[my + row_off : my + row_off + 2, mx + 30 : mx + mw - 30] = np.array([68, 78, 92], dtype=np.uint8)

    if add_sidebar_red_decoy:
        # Red rectangle on the black sidebar outside parchment — must be rejected!
        bgr[920:936, 90:108] = np.array([25, 22, 160], dtype=np.uint8)

    if arrow_norm_xy is not None:
        sx, sy, on = project_norm_to_screen(arrow_norm_xy[0], arrow_norm_xy[1], viewport, map_rect)
        if on:
            pil = Image.fromarray(bgr[:, :, ::-1])
            dr = ImageDraw.Draw(pil)
            # Draw 16x16 crimson arrowhead matching real HUNGER RGB=(115, 26, 44)
            pts = [(sx - 8, sy + 5), (sx + 4, sy - 9), (sx + 8, sy + 6), (sx + 1, sy + 2)]
            dr.polygon(pts, fill=(118, 24, 42))
            bgr = np.asarray(pil, dtype=np.uint8)[:, :, ::-1].copy()
    return bgr


def _synthesize_compass_gameplay_frame(
    heading_deg: float,
    *,
    width: int = 1920,
    height: int = 1080,
    lang: str = "ko",
) -> np.ndarray:
    """Synthesize a 3D raid frame with rocky/sky background and HUNGER's top compass HUD at `heading_deg`."""
    # Mixed background: left dark rock, center-right misty sky (attenuated by HUD vignette ~160), right pine forest
    im = Image.new("RGB", (width, height), (46, 42, 38))
    dr = ImageDraw.Draw(im)
    dr.rectangle([int(width * 0.44), 0, int(width * 0.62), int(height * 0.25)], fill=(156, 162, 168))
    dr.rectangle([int(width * 0.62), 0, width - 1, int(height * 0.25)], fill=(48, 66, 46))

    s_factor = float(height) / 1080.0
    px_per_deg = (997.84 / 360.0) * s_factor
    y_base = int(round(height * 0.07235))
    cx = width // 2
    caret_gap = max(5, int(round(width * 0.006)))

    # Horizontal compass baseline (with subtle 1px dark drop-shadow like Unreal UMG) interrupted by center '^' caret
    line_x0 = int(round(width * 0.26))
    line_x1 = int(round(width * 0.74))
    dr.line([(line_x0, y_base + 1), (cx - caret_gap, y_base + 1)], fill=(24, 28, 32), width=1)
    dr.line([(cx + caret_gap, y_base + 1), (line_x1, y_base + 1)], fill=(24, 28, 32), width=1)
    dr.line([(line_x0, y_base), (cx - caret_gap, y_base)], fill=(235, 238, 240), width=max(1, int(round(s_factor))))
    dr.line([(cx + caret_gap, y_base), (line_x1, y_base)], fill=(235, 238, 240), width=max(1, int(round(s_factor))))
    dr.line([(cx - 4, y_base + 3), (cx, y_base - 3), (cx + 4, y_base + 3)], fill=(240, 244, 246), width=2)

    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    font_file = win_fonts / ("batang.ttc" if lang == "ko" else "times.ttf")
    if not font_file.is_file():
        font_file = win_fonts / "malgun.ttf"
    f_big = ImageFont.truetype(str(font_file), max(12, int(round((38 if lang == "ko" else 36) * s_factor))))
    f_sml = ImageFont.truetype(str(font_file), max(10, int(round((28 if lang == "ko" else 26) * s_factor))))

    specs = (
        ((0, "북", True), (45, "북동", False), (90, "동", True), (135, "남동", False), (180, "남", True), (225, "남서", False), (270, "서", True), (315, "북서", False))
        if lang == "ko"
        else ((0, "N", True), (45, "NE", False), (90, "E", True), (135, "SE", False), (180, "S", True), (225, "SW", False), (270, "W", True), (315, "NW", False))
    )
    for deg, txt, is_big in specs:
        delta = shortest_angle_delta(deg, heading_deg)
        if abs(delta) > 98.0:
            continue
        lx = cx + delta * px_per_deg
        ly = y_base - int(round((27 if is_big else 25) * s_factor))
        font = f_big if is_big else f_sml
        # Subtle 1px drop-shadow + crisp bright silver glyph matching HUNGER's compass HUD
        dr.text((lx + 1, ly + 1), txt, fill=(20, 22, 24), font=font, anchor="mm")
        dr.text((lx, ly), txt, fill=(242, 245, 247), font=font, anchor="mm")

    return np.asarray(im, dtype=np.uint8)[:, :, ::-1].copy()


class TestV320VersionAndPackaging(unittest.TestCase):
    def test_version_320_and_pyinstaller_hidden_imports(self):
        ver_tuple = tuple(int(p) for p in APP_VERSION.split(".")[:3])
        self.assertGreaterEqual(ver_tuple, (3, 2, 0))
        ver_file = (Path(__file__).resolve().parent / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(ver_file, APP_VERSION)
        self.assertIn("compass_overlay", HIDDEN_IMPORTS)


class TestV290PlayerRedArrowDetection(unittest.TestCase):
    def test_detect_player_arrow_1x_zoom_and_sidebar_rejection(self):
        frame = _synthesize_parchment_map_with_arrow(arrow_norm_xy=(0.604, 0.261), add_sidebar_red_decoy=True)
        arrow = detect_player_arrow_on_map(frame, (0.0, 0.0, 1.0, 1.0), (450, 34, 1020, 992))
        self.assertIsNotNone(arrow)
        assert arrow is not None
        self.assertAlmostEqual(arrow.nx, 0.604, delta=0.012)
        self.assertAlmostEqual(arrow.ny, 0.261, delta=0.012)
        self.assertGreaterEqual(arrow.area, 40)

        # No player arrow on map (even with red decoy on black sidebar!) -> strictly None!
        no_arrow_frame = _synthesize_parchment_map_with_arrow(arrow_norm_xy=None, add_sidebar_red_decoy=True)
        self.assertIsNone(detect_player_arrow_on_map(no_arrow_frame, (0.0, 0.0, 1.0, 1.0), (450, 34, 1020, 992)))

    def test_detect_player_arrow_on_zoomed_2x_viewport(self):
        vp = (0.20, 0.40, 0.50, 0.50)
        full_rect = (0, 0, 1920, 1080)
        frame = _synthesize_parchment_map_with_arrow(
            arrow_norm_xy=(0.42, 0.68),
            viewport=vp,
            map_rect=full_rect,
            add_sidebar_red_decoy=False,
        )
        arrow = detect_player_arrow_on_map(frame, vp, full_rect)
        self.assertIsNotNone(arrow)
        assert arrow is not None
        self.assertAlmostEqual(arrow.nx, 0.42, delta=0.012)
        self.assertAlmostEqual(arrow.ny, 0.68, delta=0.012)


class TestV290CompassHeadingAndArgbDirectionHud(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = _seed_store(Path(self.tmp.name) / "v290_compass.sqlite3")
        self.nav = SessionMapNavigationState()

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_compass_heading_accuracy_across_angles_resolutions_and_english_fallback(self):
        for target_deg in (0.0, 92.5, 215.5, 249.0):
            bgr = _synthesize_compass_gameplay_frame(target_deg, width=1920, height=1080, lang="ko")
            reading = detect_compass_heading(bgr)
            self.assertIsNotNone(reading, f"Expected compass detection at {target_deg}°")
            assert reading is not None
            err = abs(shortest_angle_delta(reading.heading_deg, target_deg))
            self.assertLessEqual(err, 2.2, f"Heading {reading.heading_deg}° too far from {target_deg}°")
            self.assertEqual(reading.language, "ko")

        # Resolution invariance check at 1024x575 (matching user's uploaded 575p screenshot!)
        bgr_575 = _synthesize_compass_gameplay_frame(238.4, width=1024, height=575, lang="ko")
        r_575 = detect_compass_heading(bgr_575)
        self.assertIsNotNone(r_575)
        assert r_575 is not None
        self.assertLessEqual(abs(shortest_angle_delta(r_575.heading_deg, 238.4)), 2.5)

        # English compass bar automatic fallback
        bgr_en = _synthesize_compass_gameplay_frame(135.0, width=1920, height=1080, lang="en")
        r_en = detect_compass_heading(bgr_en, preferred_lang="en")
        self.assertIsNotNone(r_en)
        assert r_en is not None
        self.assertLessEqual(abs(shortest_angle_delta(r_en.heading_deg, 135.0)), 3.0)

        # Open map & dark inventory screens MUST return None
        map_bgr = _synthesize_parchment_map_with_arrow()
        self.assertIsNone(detect_compass_heading(map_bgr))
        dark_inv = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        self.assertIsNone(detect_compass_heading(dark_inv))

    def test_compass_targets_priority_distance_and_argb_render(self):
        # Activate one Sombre Forest quest, one permanent bookmark, and one temporary bookmark
        sf_pin = next(p for p in QUEST_MAP_PINS if p.map_id == "sombre_forest")
        with self.store.db:
            self.store.db.execute(
                "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source) "
                "VALUES(?, ?, 'in_progress', 1, 'manual')",
                (self.store.active_profile_id, sf_pin.quest_id),
            )
        self.store.invalidate_caches()

        # Before player red arrow is locked -> empty target list (no bogus bearings in Chateau!)
        self.assertEqual(build_compass_targets(self.store, self.nav), [])

        self.nav.set_player_position("sombre_forest", 0.60, 0.26)
        save_permanent_bookmark(
            self.store,
            map_id="sombre_forest",
            nx=0.52,
            ny=0.40,
            label="여관 금고",
            category="key",
        )
        self.nav.add_temp_bookmark(map_id="sombre_forest", nx=0.48, ny=0.30, label="임시 교전핑")

        targets = build_compass_targets(self.store, self.nav, show_quests=True)
        self.assertGreaterEqual(len(targets), 3)
        self.assertEqual(targets[0].kind, "temp")
        self.assertEqual(targets[1].kind, "perm")
        self.assertTrue(any(t.kind == "quest" for t in targets))

        # Verify distance vector math (dx=-0.12, dy=+0.04 on 1000m span -> ~126m)
        b_ko, b_deg, _nd, meters = compute_target_vector((0.60, 0.26), (0.48, 0.30), map_id="sombre_forest")
        self.assertEqual(b_ko, "서")
        self.assertTrue(245.0 <= b_deg <= 255.0)
        self.assertTrue(122 <= meters <= 130)
        self.assertEqual(format_distance_m(meters), f"{meters}m")
        self.assertEqual(format_distance_m(1250), "1.25km")

        # Render 32-bit Per-Pixel ARGB compass HUD image
        bgr = _synthesize_compass_gameplay_frame(250.0)
        reading = detect_compass_heading(bgr)
        assert reading is not None
        rendered = render_compass_hud_rgba(reading, targets, full_w=1920, full_h=1080)
        self.assertIsNotNone(rendered)
        rgba_img, (rx, ry, sw, sh) = rendered
        self.assertEqual(rgba_img.mode, "RGBA")
        self.assertEqual(rgba_img.size, (sw, sh))
        self.assertGreater(ry, reading.baseline_y)
        alpha_arr = np.asarray(rgba_img)[:, :, 3]
        self.assertGreater(int((alpha_arr > 0).sum()), 400)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only Win32 ARGB CompassHudController test")
    def test_compass_hud_controller_win32_clickthrough_and_f6_mute(self):
        root = tk.Tk()
        root.withdraw()
        ctrl = CompassHudController(root, self.store, session_nav=self.nav)
        try:
            self.nav.set_player_position("sombre_forest", 0.60, 0.26)
            self.nav.add_temp_bookmark(map_id="sombre_forest", nx=0.48, ny=0.30, label="핑1")
            bgr = _synthesize_compass_gameplay_frame(250.0)
            reading = detect_compass_heading(bgr)
            assert reading is not None
            ctrl._queue.put(("ok", ((0, 0, 1920, 1080), reading), "fp1"))
            ctrl._drain_queue()
            self.assertTrue(ctrl.visible)
            ex = int(_get_api().user32.GetWindowLongW(ctrl.surface.hwnd, GWL_EXSTYLE))
            self.assertEqual(ex & CLICKTHROUGH_EX_STYLES, CLICKTHROUGH_EX_STYLES)

            # F6 Master Hide mute hides immediately
            ctrl.set_muted(True)
            self.assertFalse(ctrl.visible)
        finally:
            ctrl.destroy()
            root.destroy()


class _DummyApp:
    def __init__(self, root: tk.Misc, store: Store):
        self.root = root
        self.s = store


class TestV290TempBookmarksInGameDeletionAutoModeAndApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "v290_map.sqlite3"
        self.store = _seed_store(self.db_path, check_same_thread=False)
        self.nav = SessionMapNavigationState()

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_temporary_bookmarks_never_touch_sqlite_db(self):
        before_cnt = int(self.store.db.execute("SELECT COUNT(*) FROM HA_MapBookmark").fetchone()[0])
        t1 = self.nav.add_temp_bookmark(map_id="sarlat_farm", nx=0.33, ny=0.44)
        t2 = self.nav.add_temp_bookmark(map_id="sarlat_farm", nx=0.66, ny=0.55, label="보스방")
        after_cnt = int(self.store.db.execute("SELECT COUNT(*) FROM HA_MapBookmark").fetchone()[0])
        self.assertEqual(before_cnt, after_cnt)
        self.assertEqual([t.label for t in self.nav.list_temp_bookmarks("sarlat_farm")], ["임시 #1", "보스방"])
        self.assertIsNotNone(self.nav.delete_temp_bookmark(t1.temp_id))
        self.assertEqual([t.temp_id for t in self.nav.list_temp_bookmarks("sarlat_farm")], [t2.temp_id])
        self.assertEqual(self.nav.clear_temp_bookmarks("sarlat_farm"), 1)
        self.assertEqual(self.nav.list_temp_bookmarks("sarlat_farm"), [])

    @unittest.skipUnless(sys.platform == "win32", "Windows-only MapQuestOverlayController CRUD test")
    def test_ingame_overlay_temp_ping_toggle_hover_delete_and_auto_mode_toggle(self):
        root = tk.Tk()
        root.withdraw()
        app = _DummyApp(root, self.store)
        statuses: list[str] = []
        toasts: list[str] = []
        ctrl = MapQuestOverlayController(
            app,
            status=statuses.append,
            toast=lambda msg, **_kw: toasts.append(msg),
            session_nav=self.nav,
        )
        try:
            # Seed 2 permanent bookmarks + 1 quest pin calibration override (must NEVER be deleted!)
            bm1 = save_permanent_bookmark(
                self.store, map_id="sombre_forest", nx=0.30, ny=0.40, label="영구1", category="extract"
            )
            bm2 = save_permanent_bookmark(
                self.store, map_id="sombre_forest", nx=0.70, ny=0.60, label="영구2", category="container"
            )
            with self.store.db:
                self.store.db.execute(
                    "INSERT INTO HA_MapBookmark(profile_id, map_key, floor_level, category, label, color_hex, pos_x, pos_y, related_quest_id, memo, source) "
                    "VALUES(1, 'Sombre Forest', 0, 'quest', '보정핀', '#53F291', 0.30, 0.40, 'quest_1', '', 'user_calibrated')"
                )

            ctrl._map_id = "sombre_forest"
            ctrl._bounds = (0, 0, 1000, 1000)
            ctrl._map_screen_rect = (0, 0, 1000, 1000)
            ctrl.overlay = MapQuestOverlayWindow(root)
            self.nav.set_player_position("sombre_forest", 0.60, 0.26)
            ctrl.overlay.show_map_pins(
                "sombre_forest",
                (0, 0, 1000, 1000),
                [],
                {},
                bookmarks=list_permanent_bookmarks(self.store, "sombre_forest"),
                temp_bookmarks=[],
                player_pos=self.nav.get_player_position("sombre_forest"),
                viewport=(0.0, 0.0, 1.0, 1.0),
            )

            # 1. Drop temporary bookmark at (500, 500) -> (0.50, 0.50)
            self.assertTrue(ctrl.toggle_temp_bookmark_at_cursor((500, 500)))
            self.assertEqual(len(self.nav.list_temp_bookmarks("sombre_forest")), 1)

            # 2. Pressing temporary bookmark key again right on top of (500, 500) toggle-removes it!
            self.assertTrue(ctrl.toggle_temp_bookmark_at_cursor((503, 498)))
            self.assertEqual(len(self.nav.list_temp_bookmarks("sombre_forest")), 0)

            # 3. Drop temporary bookmark at (500, 500), then hover-delete it via delete_hovered_bookmark
            self.assertTrue(ctrl.toggle_temp_bookmark_at_cursor((500, 500)))
            self.assertTrue(ctrl.delete_hovered_bookmark((500, 500)))
            self.assertEqual(len(self.nav.list_temp_bookmarks("sombre_forest")), 0)

            # 4. Hover-delete Permanent Bookmark #1 at (300, 400)!
            self.assertTrue(ctrl.delete_hovered_bookmark((300, 400)))
            remaining_perm = list_permanent_bookmarks(self.store, "sombre_forest")
            self.assertEqual([b.bookmark_id for b in remaining_perm], [bm2.bookmark_id])
            # Quest calibration override at exact same (0.30, 0.40) MUST still exist untouched!
            cal_cnt = int(
                self.store.db.execute(
                    "SELECT COUNT(*) FROM HA_MapBookmark WHERE source='user_calibrated'"
                ).fetchone()[0]
            )
            self.assertEqual(cal_cnt, 1)

            # 5. Auto-Open <-> Manual mode toggle (`Alt+]`) persists in SQLite
            self.assertTrue(ctrl.auto_open_enabled)
            self.assertFalse(ctrl.toggle_auto_open(announce=True))
            self.assertEqual(self.store.get("overlay.map_auto_open.v1"), "0")
            self.assertTrue(ctrl.toggle_auto_open(announce=True))
            self.assertEqual(self.store.get("overlay.map_auto_open.v1"), "1")
        finally:
            ctrl.destroy()
            root.destroy()

    def test_dismiss_watcher_held_m_open_latch_and_hotkey_hud_map_entries(self):
        # Simulate player holding 'M' down BEFORE map overlay becomes visible, then releasing & pressing 'M' again
        state = {"m": True, "map_vis": False}
        dismissed: list[str] = []
        watcher = OverlayDismissKeyWatcher(
            None,
            is_game_foreground=lambda: True,
            is_map_visible=lambda: state["map_vis"],
            is_menu_overlay_visible=lambda: False,
            on_dismiss_map=dismissed.append,
            on_dismiss_menu=lambda _k: None,
            key_state_fn=lambda vk: state["m"] if vk == 0x4D else False,
        )
        # Tick 1: M is held while map is opening (map_vis still False)
        self.assertEqual(watcher.poll_once(), [])
        # Tick 2: Auto-open makes map_vis True while M is STILL held -> must NOT dismiss!
        state["map_vis"] = True
        self.assertEqual(watcher.poll_once(), [])
        self.assertEqual(dismissed, [])
        # Tick 3: Player releases M
        state["m"] = False
        self.assertEqual(watcher.poll_once(), [])
        # Tick 4: Player presses M again to close map -> MUST dismiss immediately!
        state["m"] = True
        self.assertEqual(watcher.poll_once(), ["map:M"])
        self.assertEqual(dismissed, ["M"])

        # Verify Hotkey HUD map context includes temporary, permanent, delete, and Alt+] mode rows
        entries = build_hotkey_hud_entries(
            radial_short="\\",
            overlay_on=True,
            context="map",
            bookmark_short="Alt+B",
            temp_bookmark_short="휠클릭/Alt+T",
            delete_bookmark_short="Del/Alt+X",
            map_auto_open=True,
        )
        keys = [e.key for e in entries]
        self.assertIn("휠클릭/Alt+T", keys)
        self.assertIn("Alt+B", keys)
        self.assertIn("Del/Alt+X", keys)
        self.assertIn("Alt+]", keys)
        whisper = build_collapsed_whisper_text(
            radial_short="\\",
            overlay_on=True,
            context="map",
            bookmark_short="Alt+B",
            temp_bookmark_short="휠클릭/Alt+T",
            delete_bookmark_short="Del/Alt+X",
        )
        self.assertIn("임시", whisper)
        self.assertIn("삭제", whisper)

    def test_rest_api_temp_bookmarks_player_pos_and_overlay_settings_e2e(self):
        svc = AssistantAPIService(self.store, session_nav=self.nav)
        server = create_local_api_server(svc, host="127.0.0.1", port=0)
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            # 1. Verify overlay settings defaults (v4.8.2: pings-only default) & update round-trip
            code, ov = _http_json(f"{base}/api/settings/overlay")
            self.assertEqual(code, 200)
            self.assertTrue(ov["map_auto_open"])
            self.assertTrue(ov["compass_hud_enabled"])
            self.assertEqual(ov["compass_filter_mode"], "pings")
            self.assertTrue(ov["compass_show_pings"])
            self.assertFalse(ov["compass_show_quests"])
            self.assertEqual(ov["map_temp_bookmark_key"], "mmb")
            self.assertEqual(ov["map_bookmark_delete_key"], "del_or_alt_x")

            code, upd = _http_json(
                f"{base}/api/settings/overlay",
                method="POST",
                payload={
                    "map_auto_open": False,
                    "compass_hud_enabled": True,
                    "compass_show_quests": True,
                    "map_temp_bookmark_key": "alt_t",
                    "map_bookmark_delete_key": "alt_x",
                },
            )
            self.assertEqual(code, 200)
            self.assertFalse(upd["settings"]["map_auto_open"])
            self.assertTrue(upd["settings"]["compass_show_quests"])
            self.assertEqual(upd["settings"]["compass_filter_mode"], "all_split")
            self.assertEqual(upd["settings"]["map_temp_bookmark_key"], "alt_t")
            self.assertEqual(upd["settings"]["map_bookmark_delete_key"], "alt_x")

            # 2. Player position & temporary bookmarks via /api/maps/*
            self.nav.set_player_position("sombre_forest", 0.604, 0.261)
            code, created = _http_json(
                f"{base}/api/maps/temp-bookmarks",
                method="POST",
                payload={"map_id": "sombre_forest", "nx": 0.48, "ny": 0.32, "label": "웹 임시 핑"},
            )
            self.assertEqual(code, 200)
            tid = created["temp_bookmark"]["temp_id"]
            self.assertEqual(created["map"]["player_position"]["nx"], 0.604)
            self.assertEqual(len(created["map"]["temp_bookmarks"]), 1)

            # Create second temp bookmark, delete first individually, then clear remaining
            _http_json(
                f"{base}/api/maps/temp-bookmarks",
                method="POST",
                payload={"map_id": "sombre_forest", "nx": 0.55, "ny": 0.42},
            )
            code, del_res = _http_json(f"{base}/api/maps/temp-bookmarks/{tid}", method="DELETE")
            self.assertEqual(code, 200)
            self.assertEqual(len(del_res["map"]["temp_bookmarks"]), 1)

            code, clr_res = _http_json(f"{base}/api/maps/sombre_forest/temp-bookmarks", method="DELETE")
            self.assertEqual(code, 200)
            self.assertEqual(clr_res["cleared"], 1)
            self.assertEqual(clr_res["map"]["temp_bookmarks"], [])
        finally:
            server.shutdown()
            server.server_close()
            svc.close()


class TestV320AntiFlickerSkyBranchesAndTemporalStability(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = _seed_store(Path(self.tmp.name) / "v320_antiflicker.sqlite3")
        self.nav = SessionMapNavigationState()
        self.nav.set_active_map("jacques_bridge")
        self.nav.set_player_position("jacques_bridge", 0.622, 0.309)
        self.nav.add_temp_bookmark(map_id="jacques_bridge", nx=0.45, ny=0.15, label="탈출 핑")

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_bright_overcast_sky_with_dark_tree_branches_and_autumn_leaves_zero_miss(self):
        # Synthesize bright white overcast sky (RGB ~228,232,236) + dark black branches + orange autumn leaves
        width, height = 1920, 1080
        im = Image.new("RGB", (width, height), (226, 231, 236))
        dr = ImageDraw.Draw(im)
        # Draw dense dark tree trunks/twigs & autumn foliage crossing right behind the top compass area
        for bx in range(620, 1380, 26):
            dr.line([(bx, 0), (bx + 18, 175)], fill=(18, 18, 20), width=4)
            dr.line([(bx + 14, 10), (bx - 22, 160)], fill=(22, 20, 18), width=2)
            dr.ellipse([bx - 8, 28, bx + 12, 52], fill=(168, 82, 24))
        # Apply HUNGER's subtle dark horizontal HUD vignette band behind compass glyphs
        for vy in range(36, 92):
            dist = abs(vy - 64) / 28.0
            alpha = max(0.0, 0.38 * (1.0 - dist * dist))
            row_arr = np.asarray(im.crop((460, vy, 1460, vy + 1)), dtype=np.float32)
            darkened = np.clip(row_arr * (1.0 - alpha), 0, 255).astype(np.uint8)
            im.paste(Image.fromarray(darkened), (460, vy))

        # Overlay HUNGER's outlined white serif compass glyphs & baseline at heading 286.5°
        y_base = int(round(height * 0.07235))
        cx = width // 2
        px_per_deg = 997.84 / 360.0
        dr.line([(500, y_base + 1), (cx - 11, y_base + 1)], fill=(22, 24, 28), width=1)
        dr.line([(cx + 11, y_base + 1), (1420, y_base + 1)], fill=(22, 24, 28), width=1)
        dr.line([(500, y_base), (cx - 11, y_base)], fill=(238, 240, 242), width=1)
        dr.line([(cx + 11, y_base), (1420, y_base)], fill=(238, 240, 242), width=1)

        win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        font_file = win_fonts / "batang.ttc"
        if not font_file.is_file():
            font_file = win_fonts / "malgun.ttf"
        f_big = ImageFont.truetype(str(font_file), 36)
        f_sml = ImageFont.truetype(str(font_file), 27)
        target_heading = 286.5
        for deg, txt, is_big in (
            (0, "북", True), (45, "북동", False), (90, "동", True), (135, "남동", False),
            (180, "남", True), (225, "남서", False), (270, "서", True), (315, "북서", False),
        ):
            delta = shortest_angle_delta(deg, target_heading)
            if abs(delta) > 95.0:
                continue
            lx = int(round(cx + delta * px_per_deg))
            ly = y_base - 21
            font = f_big if is_big else f_sml
            for ox_s, oy_s in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
                dr.text((lx + ox_s, ly + oy_s), txt, fill=(24, 26, 28), font=font, anchor="mm")
            dr.text((lx, ly), txt, fill=(240, 243, 246), font=font, anchor="mm")

        bgr = np.asarray(im, dtype=np.uint8)[:, :, ::-1].copy()
        reading = detect_compass_heading(bgr)
        self.assertIsNotNone(reading)
        assert reading is not None
        self.assertLessEqual(abs(shortest_angle_delta(reading.heading_deg, target_heading)), 2.5)
        self.assertGreaterEqual(reading.confidence, 0.30)

    def test_controller_glare_hold_1800ms_decoupled_60fps_lerp_spike_filter_and_cursor_hide(self):
        from compass_overlay import CompassReading

        ctrl = CompassHudController(None, self.store, session_nav=self.nav)
        try:
            present_calls = []
            orig_present = ctrl.surface.present

            def _spy_present(*args, **kwargs):
                present_calls.append((args, kwargs))
                return orig_present(*args, **kwargs)

            ctrl.surface.present = _spy_present  # type: ignore[method-assign]
            clock = {"t": 10.0}
            cursor_vis = {"on": False}
            ctrl._now_fn = lambda: clock["t"]
            ctrl._cursor_visible_fn = lambda _b=None: cursor_vis["on"]
            bounds = (0, 0, 1920, 1080)

            # 1. Initial lock at 280.0° -> presents once immediately
            r1 = CompassReading(280.0, "서", 0.58, 78, 2.7718, "ko", 4.2)
            ctrl._queue.put(("ok", (bounds, r1), "fp1"))
            ctrl._drain_queue()
            self.assertTrue(ctrl.visible)
            self.assertEqual(len(present_calls), 1)
            self.assertAlmostEqual(ctrl._display_heading or 0.0, 280.0, places=2)

            # 2. Sub-0.16° stationary micro-jitter (280.10°) -> deadband skips redundant DWM present!
            clock["t"] = 10.08
            r_jitter = CompassReading(280.10, "서", 0.57, 78, 2.7718, "ko", 4.1)
            ctrl._queue.put(("ok", (bounds, r_jitter), "fp2"))
            ctrl._drain_queue()
            self.assertTrue(ctrl.visible)
            self.assertEqual(len(present_calls), 1)

            # 3. Single-frame unconfirmed 170° low-confidence spike within 450ms -> rejected, heading stays ~280°!
            clock["t"] = 10.16
            r_outlier = CompassReading(110.0, "동", 0.16, 78, 2.7718, "ko", 4.3)
            ctrl._queue.put(("ok", (bounds, r_outlier), "fp3"))
            ctrl._drain_queue()
            self.assertTrue(ctrl.visible)
            assert ctrl._last_reading is not None
            self.assertLess(abs(shortest_angle_delta(ctrl._last_reading.heading_deg, 280.0)), 1.0)
            # Rejected spike must NOT refresh _last_good_at
            self.assertAlmostEqual(ctrl._last_good_at, 10.08, places=2)

            # 4. Decoupled 16ms (60fps) UI interpolation: camera turns to 310.0°, display glides smoothly then auto-stops!
            clock["t"] = 10.24
            r_turn = CompassReading(310.0, "북서", 0.62, 78, 2.7718, "ko", 4.0)
            ctrl._queue.put(("ok", (bounds, r_turn), "fp4"))
            ctrl._drain_queue()
            # First step advances ~36% toward 310.0° (~290.8°) rather than snapping 30° in one jarring jump
            assert ctrl._display_heading is not None
            self.assertTrue(288.0 <= ctrl._display_heading <= 295.0)
            steps = 0
            while ctrl.step_smooth_heading():
                steps += 1
                self.assertLess(steps, 40)
            self.assertGreaterEqual(steps, 5)
            self.assertAlmostEqual(ctrl._display_heading or 0.0, 310.0, places=1)
            # Once converged, step_smooth_heading() returns False and emits 0 extra DWM presents!
            before_idle = len(present_calls)
            self.assertFalse(ctrl.step_smooth_heading())
            self.assertEqual(len(present_calls), before_idle)

            # 5. 1.80s time-based glare/washout hold: even when blinding sun washes out glyphs AND baseline,
            #    HUD never flickers for up to 1.80s during 1st-person 3D gameplay!
            for dt in (0.40, 0.95, 1.45, 1.78):
                clock["t"] = 10.24 + dt
                ctrl._queue.put(("miss", False, f"fp_glare_{dt}"))
                ctrl._drain_queue()
                self.assertTrue(ctrl.visible)

            # 6. Fade-to-loading / cutscene exceeding 1.80s without reading -> hides cleanly!
            clock["t"] = 10.24 + 1.85
            ctrl._queue.put(("miss", False, "fp_loading"))
            ctrl._drain_queue()
            self.assertFalse(ctrl.visible)

            # 7. Instant <16ms menu/UI hide when OS cursor becomes visible (Map/Inventory/Stash/Shop/Esc)
            clock["t"] = 20.0
            ctrl._queue.put(("ok", (bounds, r1), "fp_reopen"))
            ctrl._drain_queue()
            self.assertTrue(ctrl.visible)
            cursor_vis["on"] = True
            ctrl._anim_tick()
            self.assertFalse(ctrl.visible)
        finally:
            ctrl.destroy()

    def test_focus_expand_slim_hud_and_visual_first_zero_ocr_map_open(self):
        from map_overlay import _find_ref_map_path, detect_ingame_map
        import win_ocr

        # 1. Focus-Expand slim 58px HUD height & peripheral declutter
        self.nav.add_temp_bookmark(map_id="jacques_bridge", nx=0.80, ny=0.45, label="주변부 원거리 핑")
        targets = build_compass_targets(self.store, self.nav, show_quests=True)
        bgr = _synthesize_compass_gameplay_frame(315.0)
        reading = detect_compass_heading(bgr)
        assert reading is not None
        rendered = render_compass_hud_rgba(reading, targets, full_w=1920, full_h=1080)
        self.assertIsNotNone(rendered)
        rgba_img, (_rx, _ry, _sw, sh) = rendered
        self.assertLessEqual(sh, 60)
        self.assertEqual(rgba_img.size[1], sh)

        # 2. Visual-First zero-OCR map detection (~15-35ms, 0 PowerShell OCR calls!)
        ref_path = _find_ref_map_path("jacques_bridge")
        if ref_path is not None:
            ref_im = Image.open(ref_path).convert("RGB").resize((880, 880), Image.Resampling.BILINEAR)
            canvas_im = Image.new("RGB", (1920, 1080), (14, 14, 16))
            canvas_im.paste(ref_im, ((1920 - 880) // 2, (1080 - 880) // 2))
            frame_bgr = np.asarray(canvas_im, dtype=np.uint8)[:, :, ::-1].copy()

            orig_recognize = win_ocr.recognize

            def _forbid_ocr(*_a, **_kw):
                raise AssertionError("Visual-First map detection must NOT spawn win_ocr.recognize!")

            win_ocr.recognize = _forbid_ocr  # type: ignore[assignment]
            try:
                det_cold = detect_ingame_map(frame_bgr, ocr_fn=None)
                self.assertIsNotNone(det_cold)
                assert det_cold is not None
                self.assertEqual(det_cold.map_id, "jacques_bridge")
                self.assertTrue(det_cold.title_raw.startswith("visual:"))

                det_fast = detect_ingame_map(frame_bgr, ocr_fn=None, preferred_map_id="jacques_bridge")
                self.assertIsNotNone(det_fast)
                assert det_fast is not None
                self.assertEqual(det_fast.map_id, "jacques_bridge")
                self.assertEqual(det_fast.title_raw, "visual_fast:jacques_bridge")
            finally:
                win_ocr.recognize = orig_recognize  # type: ignore[assignment]


if __name__ == "__main__":
    unittest.main()
