"""Tests for v1.0.1 Frameless Dark Floating Mini Bar + Clickless 6-Slice Radial Wheel."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from companion_runtime import CompanionRuntime
from hover_border import _window_api
from local_api import create_local_api_server
from radial_menu import (
    RadialMenuController,
    RadialSlice,
    clamp_wheel_center,
    compute_radial_slice,
)
from store import Store


def _http_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class TestV101RadialWheelAndFramelessMiniBar(unittest.TestCase):
    def test_radial_slice_geometry_and_multimonitor_clamping(self):
        # Center deadzone -> None (cancel)
        self.assertIsNone(compute_radial_slice(0, 0))
        self.assertIsNone(compute_radial_slice(20, -20))

        # 6 clockwise clock directions (12, 2, 4, 6, 8, 10 o'clock)
        self.assertEqual(compute_radial_slice(0, -80), 0)       # 12 o'clock
        self.assertEqual(compute_radial_slice(70, -40), 1)      # 2 o'clock
        self.assertEqual(compute_radial_slice(70, 40), 2)       # 4 o'clock
        self.assertEqual(compute_radial_slice(0, 80), 3)        # 6 o'clock
        self.assertEqual(compute_radial_slice(-70, 40), 4)      # 8 o'clock
        self.assertEqual(compute_radial_slice(-70, -40), 5)     # 10 o'clock

        # Clamping on a negative-X secondary monitor (-1920..0, 0..1080)
        cx, cy = clamp_wheel_center(-1915, 5, (-1920, 0, 1920, 1080))
        self.assertGreaterEqual(cx, -1920 + 170)
        self.assertGreaterEqual(cy, 166)

    def test_clickless_radial_hold_release_cancel_tap_and_escape(self):
        slices = (
            RadialSlice("overlay", "오버레이", "토글", "●", "#53F291", "F6"),
            RadialSlice("map_pins", "지도 핀", "원정 지도", "◈", "#38BDF8", "]"),
            RadialSlice("growth", "성장·숙련", "해골 순위", "✦", "#14B8A6", "["),
            RadialSlice("dashboard", "대시보드", "웹 열기", "▤", "#A855F7", "Web"),
            RadialSlice("stock_sync", "창고 스캔", "재고 동기화", "◫", "#F97316", "Sync"),
            RadialSlice("quest_sync", "퀘스트", "일지·추적기", "↻", "#53F291", "F9"),
        )
        root = tk.Tk()
        root.withdraw()
        try:
            cur_pt = [960, 540]
            held = [True]
            esc = [False]
            actions: list[str] = []

            ctrl = RadialMenuController(
                root,
                slices_provider=lambda: slices,
                on_action=actions.append,
                cursor_provider=lambda: (cur_pt[0], cur_pt[1]),
                trigger_held_provider=lambda _vk, _mod: held[0],
                escape_pressed_provider=lambda: esc[0],
            )
            try:
                # 1. Hold -> flick to 2 o'clock (map_pins) -> release -> executes immediately!
                self.assertTrue(ctrl.trigger("backslash"))
                self.assertTrue(ctrl.visible)
                if sys.platform == "win32":
                    user = _window_api()
                    hwnd = user.GetAncestor(ctrl.window.win.winfo_id(), 2)
                    ex = user.GetWindowLongW(hwnd, -20)
                    # Click-through (WS_EX_TRANSPARENT 0x20) + no-activate (0x08000000) enforced!
                    self.assertEqual(ex & (0x08000000 | 0x20), 0x08000000 | 0x20)

                cur_pt[0], cur_pt[1] = ctrl.window.center[0] + 75, ctrl.window.center[1] - 45
                ctrl._poll()
                held[0] = False
                ctrl._poll()
                self.assertFalse(ctrl.visible)
                self.assertEqual(actions, ["map_pins"])

                # 2. Quick tap inside deadzone (< 260ms) -> switches to Tap-Select mode -> aim 10 o'clock -> 2nd press commits!
                cur_pt[0], cur_pt[1] = 960, 540
                held[0] = True
                self.assertTrue(ctrl.trigger("backslash"))
                held[0] = False
                ctrl._poll()
                self.assertTrue(ctrl.visible)
                self.assertTrue(ctrl._tap_mode)

                cur_pt[0], cur_pt[1] = ctrl.window.center[0] - 80, ctrl.window.center[1] - 42
                ctrl._poll()
                ctrl.trigger("backslash")
                self.assertFalse(ctrl.visible)
                self.assertEqual(actions, ["map_pins", "quest_sync"])

                # 3. Hold >= 300ms inside deadzone -> release cancels with zero action!
                cur_pt[0], cur_pt[1] = 960, 540
                held[0] = True
                self.assertTrue(ctrl.trigger("backslash"))
                ctrl._opened_at -= 0.45
                held[0] = False
                ctrl._poll()
                self.assertFalse(ctrl.visible)
                self.assertEqual(actions, ["map_pins", "quest_sync"])

                # 4. Escape key cancels immediately
                held[0] = True
                self.assertTrue(ctrl.trigger("backslash"))
                esc[0] = True
                ctrl._poll()
                self.assertFalse(ctrl.visible)
                self.assertEqual(actions, ["map_pins", "quest_sync"])
            finally:
                ctrl.destroy()
        finally:
            root.destroy()

    def test_frameless_mini_bar_zero_os_titlebar_collapse_pin_and_radial_setting_api(self):
        import app as app_mod

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "v101.sqlite3"
            # 1. Verify frameless MiniControlBar (overrideredirect=True, collapse, pin persistence)
            root = tk.Tk()
            with patch.object(app_mod, "DB", db_path):
                orig_init = CompanionRuntime.__init__

                def _init_port0(self_rt, db_p, port=4173):
                    orig_init(self_rt, db_p, port=0)

                with patch.object(CompanionRuntime, "__init__", _init_port0):
                    a = app_mod.App(root, start_companion=True, open_dashboard=False)
                    try:
                        root.update()
                        mb = a.mini_bar
                        self.assertIsNotNone(mb)
                        # Zero OS white title bar!
                        self.assertTrue(bool(mb.win.overrideredirect()))
                        self.assertFalse(mb._collapsed)
                        mb._toggle_collapse()
                        self.assertTrue(mb._collapsed)
                        mb._toggle_collapse()
                        self.assertFalse(mb._collapsed)

                        # Topmost pin persists to settings
                        mb._toggle_topmost()
                        self.assertTrue(mb._topmost)
                        self.assertEqual(a.s.get("mini_bar.topmost.v1", ""), "1")
                        mb._toggle_topmost()
                        self.assertFalse(mb._topmost)
                    finally:
                        a.close()

            # 2. Verify radial_key round-trip & validation on /api/settings/overlay
            store = Store(db_path, check_same_thread=False)
            try:
                server = create_local_api_server(store, host="127.0.0.1", port=0)
                port = server.server_address[1]
                th = threading.Thread(target=server.serve_forever, daemon=True)
                th.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    st, s0 = _http_json(f"{base}/api/settings/overlay")
                    self.assertEqual(st, 200)
                    self.assertEqual(s0["radial_key"], "backslash")
                    self.assertTrue(any(o["key"] == "alt_q" for o in s0["radial_key_options"]))

                    st, s1 = _http_json(f"{base}/api/settings/overlay", "POST", {"radial_key": "alt_q"})
                    self.assertEqual(st, 200)
                    self.assertEqual(s1["settings"]["radial_key"], "alt_q")

                    with self.assertRaises(HTTPError) as ctx:
                        _http_json(f"{base}/api/settings/overlay", "POST", {"radial_key": "invalid_key"})
                    self.assertEqual(ctx.exception.code, 400)
                finally:
                    server.shutdown()
                    server.server_close()
            finally:
                store.db.close()


if __name__ == "__main__":
    unittest.main()
