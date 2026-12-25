"""Regression & live DirectComposition HUD verification suite for v3.5.1.

Covers every issue & architectural upgrade from `HUNGER-HUD-3.5`:
  1. Per-consumer SQLite `PRAGMA data_version` change tracking (`App.watch` vs `CompassHudController`)
     + 0-SQL idle tick when no map/player position is active.
  2. `HoverBar._poll_quest_results` exponential `root.after` timer leak fix.
  3. `ArgbOverlaySurface.present` & `batch_reposition_surfaces` Win32 return-value verification.
  4. Rapid-turn low-confidence spike-filter confirmation (`90°`/`270°` stop after >34° turn).
  5. DXGI 3-slot staging ring buffer, `D3D11_MAP_FLAG_DO_NOT_WAIT`, `DXGI_ERROR_WAS_STILL_DRAWING`,
     cursor-only `LastPresentTime == 0` skip, and `reused` vs `ok` status separation.
  6. Native `DirectCompositionCompassPresenter` (`dcomp.dll` + `d3d11.dll`) single-window GPU visual
     composition (0 `UpdateLayeredWindow`, 0 `SetWindowPos` moves during 360° rotation).
  7. Multi-threaded capture/render decoupling under injected 45 ms capture latency + `/api/diagnostics/hud`.
"""

from __future__ import annotations

from contextlib import ExitStack, closing
import heapq
from http.client import HTTPConnection
import json
import os
import queue
import sqlite3
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

import compass_overlay as cp
from core import dxgi_capture as dx
from core import overlay_engine as engine
from core.api_service import AssistantAPIService
from core.dcomp_hud import DirectCompositionCompassPresenter, assign_items_to_slots
from core.map_bookmarks import SessionMapNavigationState
import hover_ui
from local_api import create_local_api_server
from store import Store


class V351HudArchitectureAndReproFixesTests(unittest.TestCase):
    def test_per_consumer_external_sync_and_zero_sql_idle_compass_tick(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = os.path.join(td, "hud_sync.sqlite3")
            st_desktop = Store(db_path, check_same_thread=False)
            st_web = Store(db_path, check_same_thread=False)
            api_web = AssistantAPIService(st_web)
            try:
                nav = SessionMapNavigationState()
                fake_root = Mock()
                fake_root.winfo_exists.return_value = True

                with patch.object(cp, "_NativeCompassSpriteRuntime") as rt_cls, patch.object(cp, "ArgbOverlaySurface"):
                    ctl = cp.CompassHudController(fake_root, st_desktop, session_nav=nav)
                    try:
                        self.assertTrue(ctl.enabled)
                        self.assertGreaterEqual(rt_cls.call_count, 1)

                        # Warm-up tick, then verify 0 SQL statements on targetless steady tick
                        ctl._tick()
                        sql_statements: list[str] = []
                        st_desktop.db.set_trace_callback(sql_statements.append)
                        try:
                            ctl._tick()
                        finally:
                            st_desktop.db.set_trace_callback(None)
                        self.assertEqual(len(sql_statements), 0, f"Expected 0 SQL on targetless tick, got: {sql_statements}")

                        # Web turns compass_hud_enabled OFF; even if db_revision_token() or compass consumer polls first,
                        # default consumer (`App.watch`) MUST still observe True!
                        api_web.update_overlay_settings({"compass_hud_enabled": False, "compass_mode": "single_argb"})
                        _ = st_desktop.db_revision_token()
                        self.assertTrue(st_desktop.sync_external_changes("compass_hud"))
                        self.assertTrue(
                            st_desktop.sync_external_changes(),
                            "db_revision_token() and 'compass_hud' consumer must never steal default App.watch() event!",
                        )
                        ctl.reload_settings()
                        self.assertFalse(ctl.enabled)
                        self.assertEqual(ctl.render_mode, "single_argb")
                    finally:
                        ctl.destroy()
            finally:
                api_web.close()
                st_web.db.close()
                st_desktop.db.close()

    def test_auto_quest_poll_never_multiplies_timers(self) -> None:
        todo: list[tuple[int, int, Any]] = []
        now = 0
        timer_id = 0
        calls = 0

        def after(ms: int, func: Any) -> int:
            nonlocal timer_id
            timer_id += 1
            heapq.heappush(todo, (now + int(ms), timer_id, func))
            return timer_id

        bar = hover_ui.HoverBar.__new__(hover_ui.HoverBar)
        bar.app = SimpleNamespace(
            root=SimpleNamespace(after=after),
            s=SimpleNamespace(active_profile_id=1, profile_epoch=0),
        )
        bar.map_ctrl = SimpleNamespace(is_active_or_probing=False)
        bar.growth_ctrl = bar.radial_ctrl = SimpleNamespace(visible=False, _busy=False)
        bar.combo = SimpleNamespace(get=lambda: hover_ui.AUTO)
        bar.auto_quest_var = SimpleNamespace(get=lambda: True)
        bar.status = Mock()
        bar._quest_timer = None
        bar._quest_force_pending = False
        bar._quest_busy = False
        bar._quest_queue = queue.SimpleQueue()
        bar.quest_sync = Mock()
        bar.quest_sync.capture_and_read_once.return_value = {}
        bar.quest_sync.commit_read_packet.return_value = SimpleNamespace(applied_count=0)

        with patch.object(hover_ui.threading, "Thread", lambda target, **kw: SimpleNamespace(start=target)):
            bar.toggle_auto_quest()
            while todo and todo[0][0] <= 10_000 and calls < 500:
                now, _, fn = heapq.heappop(todo)
                fn()
                calls += 1

        self.assertEqual(len(todo), 1, f"Expected exactly 1 pending timer, got {len(todo)}")
        self.assertLessEqual(calls, 15)

    def test_win32_move_and_upload_failures_do_not_commit_stale_rect(self) -> None:
        fake_api = Mock()
        fake_api.user32 = fake_api
        fake_api.gdi32 = fake_api
        fake_api.kernel32 = fake_api
        fake_api.GetModuleHandleW.return_value = 1
        fake_api.GetWindowLongW.return_value = engine.CLICKTHROUGH_EX_STYLES
        fake_api.CreateWindowExW.side_effect = [101, 102]
        fake_api.CreateCompatibleDC.return_value = 1
        fake_api.SelectObject.return_value = 1
        fake_api.ShowWindow.return_value = 1
        fake_api.DestroyWindow.return_value = 1
        fake_api.DeleteDC.return_value = 1
        fake_api.DeleteObject.return_value = 1

        def create_dib(dc: Any, bmi: Any, usage: Any, bits_ptr: Any, sec: Any, off: Any) -> int:
            bits_ptr._obj.value = 1
            return 1

        fake_api.CreateDIBSection.side_effect = create_dib
        actual_pos: dict[int, tuple[int, int]] = {}
        fail_end_once = [True]

        def ulw(hwnd: int, dc: Any, dst: Any, sz: Any, *rest: Any) -> int:
            actual_pos[hwnd] = (dst._obj.x, dst._obj.y)
            return 1

        staged: dict[int, tuple[int, int]] = {}

        def begin_defer(n: int) -> int:
            staged.clear()
            return 1

        def defer_pos(hdwp: int, hwnd: int, after: int, x: int, y: int, *rest: Any) -> int:
            staged[hwnd] = (x, y)
            return 1

        def end_defer(hdwp: int) -> int:
            if fail_end_once[0]:
                fail_end_once[0] = False
                return 0
            actual_pos.update(staged)
            return 1

        fake_api.UpdateLayeredWindow.side_effect = ulw
        fake_api.BeginDeferWindowPos.side_effect = begin_defer
        fake_api.DeferWindowPos.side_effect = defer_pos
        fake_api.EndDeferWindowPos.side_effect = end_defer

        with patch.object(engine, "_get_api", return_value=fake_api), patch.object(
            engine.ctypes, "memmove", lambda *a: None
        ):
            s1 = engine.ArgbOverlaySurface("t1", exclude_capture=False, lazy_hwnd=True)
            s2 = engine.ArgbOverlaySurface("t2", exclude_capture=False, lazy_hwnd=True)
            self.assertTrue(s1.present((bytes(16), 2, 2, 11), x=0, y=5))
            self.assertTrue(s2.present((bytes(16), 2, 2, 22), x=100, y=5))

            # First batch fails (EndDeferWindowPos -> 0): last_rect must NOT advance to [8, 108]!
            self.assertFalse(engine.batch_reposition_surfaces([(s1, 8, 5), (s2, 108, 5)]))
            self.assertEqual([s1.last_rect[0], s2.last_rect[0]], [0, 100])

            # Retry succeeds and commits [8, 108]
            self.assertTrue(engine.batch_reposition_surfaces([(s1, 8, 5), (s2, 108, 5)]))
            self.assertEqual([actual_pos[101][0], actual_pos[102][0]], [8, 108])
            self.assertEqual([s1.last_rect[0], s2.last_rect[0]], [8, 108])

    def test_rapid_turn_low_confidence_spike_confirms_after_camera_stops(self) -> None:
        now = [0.0]
        captures: list[float] = []
        detections: list[float] = []

        with patch.object(cp.threading.Thread, "start", return_value=None):
            rt = cp._NativeCompassSpriteRuntime()
        pin = cp.CompassTargetPin(
            pin_id="temp:1",
            kind="temp",
            priority=-1,
            symbol="◈①",
            label="핑",
            color_hex="#FB7185",
            nx=0.5,
            ny=0.5,
            bearing_ko="동",
            bearing_deg=90.0,
            meters=120,
            distance_text="120m",
            order_num=1,
            is_primary_route=True,
        )
        rt.sync_config(
            active=True,
            target_spec=None,
            targets=[pin],
            nav_rev=1,
            db_rev=1,
            hide_on_cursor=True,
            hold_timeout_sec=1.8,
            preferred_lang="ko",
        )

        def wait(timeout: float) -> None:
            now[0] += timeout
            if now[0] >= 1.5:
                rt._stop = True

        rt._wake = SimpleNamespace(wait=wait, clear=lambda: None)
        fake_u32 = Mock()
        fake_u32.PeekMessageW.return_value = 0

        class FakeSprite:
            def __init__(self, **kw: Any) -> None:
                self.visible = False
                self._dib_size = (0, 0)
                self._last_alpha = 0
                self._uploaded_bgra_hash = 0

            def present(self, pre: Any, **kw: Any) -> bool:
                self.visible = True
                self._dib_size = (pre[1], pre[2])
                self._last_alpha = 245
                self._uploaded_bgra_hash = pre[3]
                return True

            def hide(self) -> None:
                self.visible = False

            def destroy(self) -> None:
                self.visible = False

        def capture(rect: tuple[int, int, int, int], **kw: Any) -> np.ndarray:
            captures.append(now[0])
            val = 32 if len(captures) == 1 else 160
            return np.full((rect[3], rect[2], 3), val, dtype=np.uint8)

        def detect(img: np.ndarray, **kw: Any) -> cp.CompassReading:
            detections.append(now[0])
            deg = 0.0 if len(detections) == 1 else 90.0
            conf = 0.90 if deg == 0.0 else 0.30
            return cp.CompassReading(deg, "북" if deg == 0.0 else "동", conf, 68, 2.77, "ko", 0.5)

        with ExitStack() as st:
            st.enter_context(patch.object(cp.ctypes, "WinDLL", return_value=fake_u32))
            st.enter_context(patch.object(cp, "get_active_window_bounds", return_value=(1, (0, 0, 1920, 1080))))
            st.enter_context(patch.object(cp, "is_os_cursor_visible", return_value=False))
            st.enter_context(patch.object(cp, "time", SimpleNamespace(monotonic=lambda: now[0])))
            st.enter_context(
                patch.object(cp, "_CompassStripCapturer", return_value=SimpleNamespace(capture=capture, close=lambda: None))
            )
            st.enter_context(patch.object(cp, "detect_compass_heading", side_effect=detect))
            st.enter_context(patch.object(cp, "batch_reposition_surfaces", return_value=True))
            st.enter_context(patch.object(cp, "ArgbOverlaySurface", FakeSprite))
            rt._run_loop()

        self.assertEqual(len(detections), 3)
        self.assertAlmostEqual(float(rt.display_heading or 0.0), 90.0, places=2)

    def test_dxgi_ring_buffer_do_not_wait_and_cursor_only_skip(self) -> None:
        sess = object.__new__(dx._DxgiOutputSession)
        sess.rotation = 1
        sess.desktop_rect = (0, 0, 1920, 1080)
        sess._has_cached_frame = True
        sess._last_subrect = (538, 15, 845, 50)
        sess._last_bgr = np.full((50, 845, 3), 77, dtype=np.uint8)
        sess.last_frame_was_fresh = False
        sess._ring_head = -1
        sess._frame_seq = 0
        sess._consumed_seq = 0
        sess._ring_seq = [0, 0, 0]
        sess._ring_subrect = [(0, 0, 0, 0)] * 3
        sess._ring_desc = [(845, 50, dx._DXGI_FORMAT_B8G8R8A8_UNORM)] * 3
        sess._ring_tex = [dx.ctypes.c_void_p(11), dx.ctypes.c_void_p(12), dx.ctypes.c_void_p(13)]
        sess.context = dx.ctypes.c_void_p(99)
        sess.dupl = dx.ctypes.c_void_p(88)
        stats: dict[str, Any] = {}

        # 1. WAIT_TIMEOUT returns ("ok", cached_bgr, False) without GPU copy
        sess._fn_acquire = lambda *a: dx._DXGI_ERROR_WAIT_TIMEOUT
        st_to, arr_to, fresh_to = sess.capture_subrect_nonblocking(538, 15, 845, 50, stats=stats)
        self.assertEqual(st_to, "ok")
        self.assertFalse(fresh_to)
        self.assertIs(arr_to, sess._last_bgr)
        self.assertEqual(stats.get("timeout_reuses"), 1)

        # 2. Cursor-only update (LastPresentTime == 0) releases frame immediately and skips GPU CopySubresourceRegion
        def acquire_cursor_only(dupl: Any, timeout: int, fi_ptr: Any, res_ptr: Any) -> int:
            fi_ptr._obj.LastPresentTime = 0
            res_ptr._obj.value = 444
            return dx._S_OK

        released = [0]
        sess._fn_acquire = acquire_cursor_only
        sess._fn_release_frame = lambda _d: released.__setitem__(0, released[0] + 1) or 0
        with patch.object(dx, "_com_release", lambda *a: None):
            st_cur, arr_cur, fresh_cur = sess.capture_subrect_nonblocking(538, 15, 845, 50, stats=stats)
        self.assertEqual(st_cur, "ok")
        self.assertFalse(fresh_cur)
        self.assertIs(arr_cur, sess._last_bgr)
        self.assertEqual(stats.get("pointer_only_skips"), 1)
        self.assertEqual(released[0], 1)

        # 3. Map(DO_NOT_WAIT) returning DXGI_ERROR_WAS_STILL_DRAWING never stalls and increments still_drawing_skips
        def acquire_real_frame(dupl: Any, timeout: int, fi_ptr: Any, res_ptr: Any) -> int:
            fi_ptr._obj.LastPresentTime = 123456
            res_ptr._obj.value = 555
            return dx._S_OK

        map_flags_seen: list[int] = []

        def fake_map(ctx: Any, tex: Any, sub: int, mtype: int, mflags: int, mapped_ptr: Any) -> int:
            map_flags_seen.append(int(mflags))
            return dx._DXGI_ERROR_WAS_STILL_DRAWING

        def fake_get_desc(tex_ptr: Any, desc_ptr: Any) -> None:
            desc_ptr._obj.Width = 1920
            desc_ptr._obj.Height = 1080
            desc_ptr._obj.Format = dx._DXGI_FORMAT_B8G8R8A8_UNORM

        sess._fn_acquire = acquire_real_frame
        sess._fn_copy_sub = lambda *a: None
        sess._fn_map = fake_map
        sess._fn_unmap = lambda *a: None
        with patch.object(dx, "_com_query_interface", return_value=(dx._S_OK, dx.ctypes.c_void_p(777))), patch.object(
            dx, "_vtable_fn", return_value=fake_get_desc
        ), patch.object(dx, "_com_release", lambda *a: None):
            st_sd, arr_sd, fresh_sd = sess.capture_subrect_nonblocking(538, 15, 845, 50, stats=stats)

        self.assertEqual(map_flags_seen, [dx._D3D11_MAP_FLAG_DO_NOT_WAIT])
        self.assertEqual(st_sd, "ok")
        self.assertFalse(fresh_sd)
        self.assertIs(arr_sd, sess._last_bgr)
        self.assertEqual(stats.get("direct_subregion_copies"), 1)
        self.assertEqual(stats.get("still_drawing_skips"), 1)

    @unittest.skipUnless(sys.platform == "win32", "Windows DirectComposition test")
    def test_live_directcomposition_6pin_rotation_zero_ulw_zero_window_moves(self) -> None:
        presenter = DirectCompositionCompassPresenter(max_slots=6)
        self.addCleanup(presenter.destroy)
        targets = list(cp._synthetic_benchmark_targets())

        for deg in range(0, 360, 3):
            reading = cp.CompassReading(
                heading_deg=float(deg),
                cardinal_ko=cp.heading_to_cardinal_ko(float(deg)),
                confidence=0.95,
                baseline_y=76,
                px_per_deg=2.7718,
                language="ko",
                elapsed_ms=0.2,
            )
            strip_rel, items = cp.plan_compass_visual_items(
                reading,
                targets,
                full_w=1920,
                full_h=1080,
                locked_baseline_y=76,
            )
            ok = presenter.present_frame(
                strip_screen_rect=(strip_rel[0], strip_rel[1], strip_rel[2], strip_rel[3]),
                items=items,
            )
            if not presenter.available:
                self.skipTest("DirectComposition hardware adapter unavailable in headless environment")
            self.assertTrue(ok)

        diag = presenter.get_diagnostics()
        self.assertEqual(diag["backend"], "dcomp_d3d11")
        self.assertEqual(diag["window_moves"], 0, "Single fixed container HWND must never move during 360° rotation")
        self.assertLessEqual(diag["pill_uploads"], 60)
        self.assertGreater(diag["opacity_updates"], 20)

        # Verify zero pill texture re-uploads during pure peripheral fade (20° -> 70°)
        single_pin = [targets[1]]
        uploads_before = None
        for deg in range(int(single_pin[0].bearing_deg) + 20, int(single_pin[0].bearing_deg) + 70, 2):
            reading_p = cp.CompassReading(float(deg % 360), "북", 0.95, 76, 2.7718, "ko", 0.1)
            s_rel, p_items = cp.plan_compass_visual_items(
                reading_p, single_pin, full_w=1920, full_h=1080, locked_baseline_y=76
            )
            self.assertTrue(presenter.present_frame(strip_screen_rect=s_rel, items=p_items))
            if uploads_before is None:
                uploads_before = presenter.stats["pill_uploads"]
        self.assertEqual(
            presenter.stats["pill_uploads"],
            uploads_before,
            "Peripheral fade 20°..70° must use GPU SetOpacity with ZERO pill texture uploads!",
        )
        presenter.hide()
        self.assertFalse(presenter.visible)

    @unittest.skipUnless(sys.platform == "win32", "Windows multi-threaded runtime test")
    def test_decoupled_threads_keep_rendering_smooth_under_45ms_capture_delay_and_api_diag(self) -> None:
        cap_calls = [0]

        def slow_capture_with_info(rect: tuple[int, int, int, int], **kw: Any) -> tuple[np.ndarray, bool]:
            cap_calls[0] += 1
            time.sleep(0.045)  # Inject 45 ms capture stall on CaptureWorker
            val = 40 if cap_calls[0] == 1 else 180
            return np.full((rect[3], rect[2], 3), val, dtype=np.uint8), True

        def fake_detect(img: np.ndarray, **kw: Any) -> cp.CompassReading:
            deg = 0.0 if int(img[0, 0, 0]) == 40 else 120.0
            return cp.CompassReading(deg, cp.heading_to_cardinal_ko(deg), 0.92, 76, 2.7718, "ko", 1.0)

        with patch.object(
            cp,
            "_CompassStripCapturer",
            side_effect=lambda: SimpleNamespace(
                capture_with_info=slow_capture_with_info,
                capture=lambda r, **k: slow_capture_with_info(r, **k)[0],
                close=lambda: None,
            ),
        ), patch.object(cp, "get_active_window_bounds", return_value=(1, (0, 0, 1920, 1080))), patch.object(
            cp, "is_os_cursor_visible", return_value=False
        ), patch.object(cp, "detect_compass_heading", side_effect=fake_detect):
            rt = cp._NativeCompassSpriteRuntime(render_mode="dcomp")
            self.addCleanup(rt.destroy)
            rt.sync_config(
                active=True,
                target_spec=None,
                targets=list(cp._synthetic_benchmark_targets())[:2],
                nav_rev=1,
                db_rev=1,
                hide_on_cursor=False,
                hold_timeout_sec=1.8,
                preferred_lang="ko",
                render_mode="dcomp",
            )
            deadline = time.monotonic() + 1.1
            while time.monotonic() < deadline:
                if rt.display_heading is not None and abs(cp.shortest_angle_delta(120.0, rt.display_heading)) < 1.0:
                    break
                time.sleep(0.03)
            diag = rt.get_diagnostics()
            self.assertTrue(diag["decoupled_capture_thread"])
            self.assertIsNotNone(rt.display_heading)
            self.assertAlmostEqual(float(rt.display_heading or 0.0), 120.0, delta=2.0)
            self.assertGreaterEqual(diag["counters"]["render_frames"], 4)

        # Verify `/api/diagnostics/hud` endpoint mode switching & telemetry payload
        st = Store(":memory:", check_same_thread=False)
        self.addCleanup(st.db.close)
        svc = AssistantAPIService(st)
        self.addCleanup(svc.close)
        srv = create_local_api_server(svc, host="127.0.0.1", port=0)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]

        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("POST", "/api/diagnostics/hud", body=json.dumps({"mode": "render_only", "reset_stats": True}), headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(resp.status, 200)
        self.assertEqual(data["saved_mode"], "render_only")
        self.assertIn("dcomp", data["available_modes"])
        self.assertIn("dxgi", data)


if __name__ == "__main__":
    unittest.main()
