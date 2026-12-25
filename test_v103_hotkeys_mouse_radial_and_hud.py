"""v1.0.3 tests:
  1. Zero-conflict HUNGER keymap: F5 quest sync & F3 sample collector default (liberates native F9/F10).
  2. Mouse Back (XBUTTON1 0x05) & Mouse Forward (XBUTTON2 0x06) Radial Wheel presets +
     hook-free HUNGER-foreground-only RadialMouseTriggerWatcher + Hold-Flick-Release execution.
  3. Compact translucent bottom-right Hotkey Cheat-Sheet HUD (click-through, LWA_ALPHA opacity,
     auto-hide on game focus loss, live radial-key & overlay status sync, Mini Bar toggle, REST API).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from core.api_service import APP_VERSION
from hotkey_hud import (
    DEFAULT_HOTKEY_HUD_ALPHA_PCT,
    HotkeyHudController,
    build_hotkey_hud_entries,
    compute_corner_geometry,
)
from hover_border import _window_api
from local_api import create_local_api_server
from radial_menu import (
    RADIAL_KEY_PRESETS,
    RadialMenuController,
    RadialMouseTriggerWatcher,
    RadialSlice,
    is_mouse_radial_key,
)
from store import Store


def _http_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class TestV103HotkeysMouseRadialAndHud(unittest.TestCase):
    def test_mouse_side_button_radial_presets_and_foreground_only_watcher(self):
        self.assertTrue(is_mouse_radial_key("mouse_back"))
        self.assertTrue(is_mouse_radial_key("mouse_forward"))
        self.assertFalse(is_mouse_radial_key("backslash"))
        self.assertEqual(RADIAL_KEY_PRESETS["mouse_back"]["vk"], 0x05)
        self.assertEqual(RADIAL_KEY_PRESETS["mouse_forward"]["vk"], 0x06)

        root = tk.Tk()
        root.withdraw()
        try:
            game_fg = [False]
            down = [False]
            wheel_open = [False]
            fired: list[str] = []

            watcher = RadialMouseTriggerWatcher(
                root,
                on_trigger=fired.append,
                is_game_foreground=lambda: game_fg[0],
                is_wheel_visible=lambda: wheel_open[0],
                vk_down_provider=lambda _vk: down[0],
                poll_ms=50,
            )
            try:
                # Keyboard preset -> watcher stays completely idle (0% CPU)
                watcher.set_key("backslash")
                self.assertFalse(watcher.active)

                # Switch to Mouse Back (MB4)
                watcher.set_key("mouse_back")
                self.assertTrue(watcher.active)

                # Outside HUNGER (browser/Explorer foreground): pressing Mouse Back MUST NOT trigger!
                down[0] = True
                watcher._tick()
                self.assertEqual(fired, [])
                down[0] = False
                watcher._tick()

                # Inside HUNGER foreground: rising edge triggers once; holding does NOT double-fire!
                game_fg[0] = True
                down[0] = True
                watcher._tick()
                watcher._tick()
                self.assertEqual(fired, ["mouse_back"])

                # Release and switch to Mouse Forward (MB5) -> triggers cleanly
                down[0] = False
                watcher._tick()
                watcher.set_key("mouse_forward")
                down[0] = True
                watcher._tick()
                self.assertEqual(fired, ["mouse_back", "mouse_forward"])

                # Switching back to OFF deactivates watcher
                watcher.set_key("off")
                self.assertFalse(watcher.active)
            finally:
                watcher.destroy()

            # Verify RadialMenuController Hold-Flick-Release works with mouse_back (vk=0x05)
            slices = (
                RadialSlice("overlay", "오버레이", "토글", "●", "#53F291", "F6"),
                RadialSlice("map_pins", "지도 핀", "원정 지도", "◈", "#38BDF8", "]"),
                RadialSlice("growth", "성장·숙련", "해골 순위", "✦", "#14B8A6", "["),
                RadialSlice("dashboard", "대시보드", "웹 열기", "▤", "#A855F7", "Web"),
                RadialSlice("stock_sync", "창고 스캔", "재고 동기화", "◫", "#F97316", "Sync"),
                RadialSlice("quest_sync", "퀘스트", "일지·추적기", "↻", "#53F291", "F5"),
            )
            cur_pt = [960, 540]
            held = [True]
            actions: list[str] = []
            ctrl = RadialMenuController(
                root,
                slices_provider=lambda: slices,
                on_action=actions.append,
                cursor_provider=lambda: (cur_pt[0], cur_pt[1]),
                trigger_held_provider=lambda vk, _mod: held[0] and vk == 0x05,
                escape_pressed_provider=lambda: False,
            )
            try:
                self.assertTrue(ctrl.trigger("mouse_back"))
                self.assertTrue(ctrl.visible)
                self.assertEqual(ctrl._active_vk, 0x05)
                # Flick to 10 o'clock (quest_sync) and release Mouse Back
                cur_pt[0], cur_pt[1] = ctrl.window.center[0] - 80, ctrl.window.center[1] - 42
                ctrl._poll()
                held[0] = False
                ctrl._poll()
                self.assertFalse(ctrl.visible)
                self.assertEqual(actions, ["quest_sync"])
            finally:
                ctrl.destroy()
        finally:
            root.destroy()

    def test_bottom_right_translucent_hotkey_hud_geometry_alpha_and_focus_hide(self):
        # Default anchor sits cleanly in unobstructed top-left; bottom-right clears bottom footer bar
        tl_x, tl_y = compute_corner_geometry((0, 0, 1920, 1080), 216, 132)
        self.assertEqual((tl_x, tl_y), (18, 14))
        x, y = compute_corner_geometry((0, 0, 1920, 1080), 216, 132, corner="bottom_right")
        self.assertEqual(x, 1920 - 216 - 18)
        self.assertEqual(y, 1080 - 132 - 62)

        # Entries show F5/F4 (never F9/F10!) + live Radial key (or omit when OFF)
        rows = build_hotkey_hud_entries(radial_short="마우스 뒤로", overlay_on=True)
        keys = [r.key for r in rows]
        self.assertEqual(keys, ["F6", "F5", "F4", "[", "]", "Alt+C", "마우스 뒤로"])
        self.assertNotIn("F9", keys)
        self.assertNotIn("F10", keys)
        rows_off = build_hotkey_hud_entries(radial_short="OFF", overlay_on=False)
        self.assertEqual([r.key for r in rows_off], ["F6", "F5", "F4", "[", "]", "Alt+C"])

        root = tk.Tk()
        root.withdraw()
        try:
            active_win = [(12345, (0, 0, 1920, 1080))]
            rad_short = ["마우스 뒤로"]
            ov_on = [False]
            ctrl = HotkeyHudController(
                root,
                enabled=True,
                alpha_pct=55,
                radial_short_provider=lambda: rad_short[0],
                overlay_on_provider=lambda: ov_on[0],
                window_provider=lambda _t: active_win[0],
            )
            try:
                self.assertTrue(ctrl.refresh_now())
                self.assertTrue(ctrl.visible)
                if sys.platform == "win32":
                    user = _window_api()
                    hwnd = user.GetAncestor(ctrl.window.win.winfo_id(), 2)
                    ex = user.GetWindowLongW(hwnd, -20)
                    # Click-through + no-activate + layered
                    self.assertEqual(ex & (0x08000000 | 0x80000 | 0x20), 0x08000000 | 0x80000 | 0x20)
                    # Smooth whole-window translucency (LWA_ALPHA = 0x02)
                    cr = wintypes.DWORD()
                    alpha = ctypes.c_ubyte()
                    flags = wintypes.DWORD()
                    ok = ctypes.windll.user32.GetLayeredWindowAttributes(
                        hwnd, ctypes.byref(cr), ctypes.byref(alpha), ctypes.byref(flags)
                    )
                    self.assertTrue(ok)
                    self.assertEqual(flags.value & 0x02, 0x02)
                    self.assertAlmostEqual(alpha.value, int(round(55 * 2.55)), delta=2)

                # Game loses focus -> hides immediately
                active_win[0] = None
                self.assertFalse(ctrl.refresh_now())
                self.assertFalse(ctrl.visible)

                # Regains focus + disable toggle -> stays hidden
                active_win[0] = (12345, (0, 0, 1920, 1080))
                ctrl.configure(enabled=False)
                self.assertFalse(ctrl.visible)
            finally:
                ctrl.destroy()
        finally:
            root.destroy()

    def test_rest_api_v103_mouse_radial_and_hotkey_hud_settings(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "api103.sqlite3", check_same_thread=False)
            try:
                server = create_local_api_server(store, host="127.0.0.1", port=0)
                port = server.server_address[1]
                th = threading.Thread(target=server.serve_forever, daemon=True)
                th.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    st, h = _http_json(f"{base}/api/health")
                    self.assertEqual(st, 200)
                    self.assertEqual(h["version"], APP_VERSION)
                    self.assertRegex(APP_VERSION, r"^\d+\.\d+\.\d+")

                    st, s0 = _http_json(f"{base}/api/settings/overlay")
                    self.assertEqual(st, 200)
                    self.assertTrue(s0["hotkey_hud_enabled"])
                    self.assertEqual(s0["hotkey_hud_alpha_pct"], DEFAULT_HOTKEY_HUD_ALPHA_PCT)
                    opt_keys = {o["key"] for o in s0["radial_key_options"]}
                    self.assertIn("mouse_back", opt_keys)
                    self.assertIn("mouse_forward", opt_keys)

                    # Save mouse_back + custom HUD opacity & toggle
                    st, s1 = _http_json(
                        f"{base}/api/settings/overlay",
                        "POST",
                        {
                            "radial_key": "mouse_back",
                            "hotkey_hud_enabled": False,
                            "hotkey_hud_alpha_pct": 40,
                        },
                    )
                    self.assertEqual(st, 200)
                    self.assertEqual(s1["settings"]["radial_key"], "mouse_back")
                    self.assertFalse(s1["settings"]["hotkey_hud_enabled"])
                    self.assertEqual(s1["settings"]["hotkey_hud_alpha_pct"], 40)

                    # Save mouse_forward
                    st, s2 = _http_json(
                        f"{base}/api/settings/overlay",
                        "POST",
                        {"radial_key": "mouse_forward", "hotkey_hud_enabled": True, "hotkey_hud_alpha_pct": 75},
                    )
                    self.assertEqual(st, 200)
                    self.assertEqual(s2["settings"]["radial_key"], "mouse_forward")
                    self.assertTrue(s2["settings"]["hotkey_hud_enabled"])
                    self.assertEqual(s2["settings"]["hotkey_hud_alpha_pct"], 75)

                    # Out-of-range alpha rejected (400)
                    with self.assertRaises(HTTPError) as ctx:
                        _http_json(f"{base}/api/settings/overlay", "POST", {"hotkey_hud_alpha_pct": 5})
                    self.assertEqual(ctx.exception.code, 400)
                finally:
                    server.shutdown()
                    server.server_close()
            finally:
                store.db.close()


if __name__ == "__main__":
    unittest.main()
