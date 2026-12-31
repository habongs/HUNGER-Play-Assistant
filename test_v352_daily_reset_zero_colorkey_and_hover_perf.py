"""v3.5.2 regression & performance suite:
1. Daily / Weekly / Repeatable quest reset & 1-click Undo (including non-catalog `[일간]` / `[탐험]` rows)
2. Zero `LWA_COLORKEY` overlays (`FullSlotOverlayWindow` & `Border(use_argb=True)` on 32-bit `ArgbOverlaySurface`)
3. Zero PowerShell `CopyFromScreen` (`GetDC(0)`) during live hover probe & OCR fallback + zero `slot.tooltips.v1` MainThread writes on `opencv_icon_first` + `'정교한사스'` OCR alias
4. DXGI 3-slot ring steady-state `(1, 2, 0)` probe order (`0` steady-state `still_drawing_skips`), zero transient GDI fallback, and `WS_POPUP` fullscreen bounds fallback
"""

from __future__ import annotations

from contextlib import ExitStack
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import Mock, patch

import numpy as np

from core import dxgi_capture as dx
from core import overlay_engine as engine
from core import win32_window as w32
from core.api_service import AssistantAPIService
from core.inventory_mirror import SHARED_INVENTORY_MIRROR
import compass_overlay as cp
import full_slot_overlay as fso
import hover
import hover_border
from hover_ocr import HoverOCR
from raid_briefing import build_raid_briefing
from slot_scan import ICONS
from store import Store
from tooltip_icons import TOOLTIPS, resolve_hover
from vision_v2.hover_bridge import (
    ENGINE_OPENCV,
    OpenCVHoverWorker,
    _compute_qty_sig,
    _slot_probe_sig75,
)


class V352DailyResetZeroColorkeyAndHoverPerfTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "test_v352.sqlite3")
        self.store = Store(self.db_path, check_same_thread=False)
        self.addCleanup(self.store.db.close)
        self._seed_items_and_quests()

    def _seed_items_and_quests(self) -> None:
        with self.store.db:
            self.store.db.executemany(
                """INSERT OR REPLACE INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
                   VALUES(?,?,?,?,?,?,?,?,?,?,1)""",
                [
                    ("ID_Common_Rye", "Rye", "호밀", "호밀", "Generic", "Common", 45, 5, "1", json.dumps(["[일간] 엘루아즈 · 아직 호밀이 자라는 곳 ×4"], ensure_ascii=False)),
                    ("ID_Common_Rag", "Damp Rag", "축축한 헝겊", "축축한 헝겊", "Generic", "Common", 30, 5, "1", json.dumps(["[주간] 루이 · 야영지 보급 ×3"], ensure_ascii=False)),
                    ("ID_Common_Rope", "Rope", "밧줄", "밧줄", "Generic", "Common", 60, 3, "1", json.dumps(["[메인] 에티엔 · 은신처 복구 ×2"], ensure_ascii=False)),
                    ("ID_Rare_DelicateChain", "Delicate Chain", "정교한 사슬", "정교한 사슬", "Generic", "Rare", 260, 3, "2", "[]"),
                ],
            )
            self.store.invalidate_caches()

    # ------------------------------------------------------------------
    # 1. Daily / Weekly / Repeatable Quest Reset & Undo
    # ------------------------------------------------------------------
    def test_daily_quest_reset_clears_catalog_and_noncatalog_dailies_with_one_click_undo(self) -> None:
        pl = self.store.planner
        pid = self.store.active_profile_id
        cat_daily = "[일간] 엘루아즈 · 아직 호밀이 자라는 곳"
        noncat_d1 = "[일간] 스위트 씨 · 제대로 된 연기"
        noncat_d2 = "[일간] 루이 · 가르동의 요새"
        noncat_d3 = "[일간] 스위트 씨 · 응석받이의 전리품"
        weekly_q = "[주간] 루이 · 야영지 보급"
        explore_q = "[탐험] 레이노 · 숨겨진 저장고"
        main_q = "[메인] 에티엔 · 은신처 복구"

        # Activate catalog quests + partial submitted progress + non-catalog quests stored in HA_UserQuestProgress
        pl.set_state(cat_daily, "in_progress")
        cat_obj_id = pl.journal()[cat_daily]["requirements"]["ID_Common_Rye"]["objective_id"]
        pl.set_objective_progress(cat_daily, cat_obj_id, item_id="ID_Common_Rye", submitted_qty=2)
        pl.set_state(weekly_q, "in_progress")
        pl.set_state(main_q, "in_progress")
        for qk in (noncat_d1, noncat_d2, noncat_d3, explore_q):
            pl.set_state(qk, "in_progress", allow_unknown_quest=True)

        journal = pl.journal()
        for qk in (cat_daily, noncat_d1, noncat_d2, noncat_d3):
            self.assertIn(qk, journal)
            self.assertEqual(journal[qk]["cadence"], "일간")
            self.assertEqual(journal[qk]["state"], "in_progress")
        self.assertEqual(journal[explore_q]["cadence"], "탐험")
        self.assertEqual(journal[noncat_d2]["giver"], "루이")

        brief_before = build_raid_briefing(self.store)
        self.assertEqual(brief_before["active_daily_count"], 4)
        self.assertEqual(brief_before["active_weekly_count"], 1)

        svc = AssistantAPIService(self.store, samples_dir=self._tmp.name)
        self.addCleanup(svc.close)
        res = svc.reset_repeatable_quests({"cadences": ["일간"]})
        self.assertTrue(res["ok"])
        self.assertEqual(res["reset_count"], 4)
        self.assertEqual(set(res["quest_keys"]), {cat_daily, noncat_d1, noncat_d2, noncat_d3})

        # Verify all 4 dailies are excluded, progress=0, AND manual_confirmed=0 (so F5 can re-activate them later!)
        journal_after = pl.journal()
        for qk in (cat_daily, noncat_d1, noncat_d2, noncat_d3):
            self.assertNotIn(journal_after[qk]["state"], ("in_progress", "pinned"))
        obj_after = journal_after[cat_daily]["requirements"]["ID_Common_Rye"]
        self.assertEqual(obj_after["submitted_qty"], 0)

        mc_rows = self.store.db.execute(
            """SELECT quest_id, status, manual_confirmed
               FROM HA_UserQuestProgress
               WHERE profile_id=? AND quest_id IN (?,?,?,?)""",
            (pid, cat_daily, noncat_d1, noncat_d2, noncat_d3),
        ).fetchall()
        self.assertEqual(len(mc_rows), 4)
        for r in mc_rows:
            self.assertNotIn(str(r["status"]), ("in_progress", "pinned"))
            self.assertEqual(int(r["manual_confirmed"]), 0)

        # Weekly, Exploration, and Main quests MUST remain active
        self.assertEqual(journal_after[weekly_q]["state"], "in_progress")
        self.assertEqual(journal_after[explore_q]["state"], "in_progress")
        self.assertEqual(journal_after[main_q]["state"], "in_progress")

        # 1-click Undo restores all 4 dailies AND partial submitted progress (2/4 Rye)!
        undo_res = svc.undo_quest_changes()
        self.assertTrue(undo_res["ok"])
        self.assertGreaterEqual(undo_res["restored_count"], 4)

        journal_restored = pl.journal()
        for qk in (cat_daily, noncat_d1, noncat_d2, noncat_d3):
            self.assertEqual(journal_restored[qk]["state"], "in_progress")
        self.assertEqual(journal_restored[cat_daily]["requirements"]["ID_Common_Rye"]["submitted_qty"], 2)

        # Individual quest dismissal (`quest_keys=[explore_q]`) also works cleanly
        single_res = svc.reset_repeatable_quests({"quest_keys": [explore_q]})
        self.assertEqual(single_res["reset_count"], 1)
        self.assertNotIn(pl.journal()[explore_q]["state"], ("in_progress", "pinned"))

    # ------------------------------------------------------------------
    # 2. Zero LWA_COLORKEY Overlays (FullSlotOverlay & Live Hover Border)
    # ------------------------------------------------------------------
    def test_full_slot_overlay_and_live_hover_border_use_argb_without_colorkey(self) -> None:
        fake_surface = Mock()
        fake_surface.visible = False
        fake_surface.present.return_value = True

        with patch.object(fso.sys, "platform", "win32"), patch.object(
            fso, "ArgbOverlaySurface", return_value=fake_surface
        ):
            win = fso.FullSlotOverlayWindow(Mock())
            self.assertTrue(win._use_argb)
            self.assertIsNone(win.win)
            self.assertIsNone(win.canvas)
            self.assertIsNone(win.future_win)
            self.assertIsNone(win.future_canvas)

            mark1 = fso.SlotOverlayMark(
                x=100,
                y=120,
                w=80,
                h=80,
                region="stash",
                item_id="ID_Common_Rye",
                name_ko="호밀",
                kind="essential",
                color="#4ADE80",
                tag="Q!",
                qty=2,
                score=0.95,
            )
            mark2 = fso.SlotOverlayMark(
                x=200,
                y=120,
                w=80,
                h=80,
                region="stash",
                item_id="ID_Common_Rope",
                name_ko="밧줄",
                kind="quest",
                color="#FBBF24",
                tag="미",
                qty=1,
                score=0.91,
            )
            win.show((mark1, mark2), (0, 0, 1920, 1080))
            self.assertTrue(fake_surface.present.called)
            rgba_img = fake_surface.present.call_args[0][0]
            self.assertEqual(rgba_img.mode, "RGBA")
            win.hide()
            self.assertTrue(fake_surface.hide.called)
            win.destroy()
            self.assertTrue(fake_surface.destroy.called)

        # Live Hover Border (`use_argb=True`) uses ArgbOverlaySurface and creates 0 Tkinter Toplevels
        fake_hover_surf = Mock()
        fake_hover_surf.present.return_value = True
        root_mock = Mock()
        with patch.object(hover_border.sys, "platform", "win32"), patch.object(
            engine, "ArgbOverlaySurface", return_value=fake_hover_surf
        ):
            hb = hover_border.Border(root_mock, use_argb=True)
            self.assertTrue(hb._use_argb)
            self.assertIsNone(hb.win)
            self.assertIsNone(hb.canvas)
            hint_obj = SimpleNamespace(
                title="호밀 · Q!",
                detail="퀘스트: 호밀 2개 더 필요\n창고 1 · 가방 2 · 기준가 45동",
                color="#53F291",
            )
            hb.show((500, 400, 80, 80), hint_obj, (0, 0, 1920, 1080))
            self.assertTrue(fake_hover_surf.present.called)
            card_img = fake_hover_surf.present.call_args[0][0]
            self.assertEqual(card_img.mode, "RGBA")
            hb.hide()
            self.assertTrue(fake_hover_surf.hide.called)
            hb.destroy()
            self.assertTrue(fake_hover_surf.destroy.called)

    # ------------------------------------------------------------------
    # 3. Zero CopyFromScreen on Live Hover + Zero MainThread Tooltip SQLite Writes
    # ------------------------------------------------------------------
    def test_live_hover_probe_and_ocr_fallback_never_call_powershell_copyfromscreen(self) -> None:
        worker = OpenCVHoverWorker(self.store, read_bag=True, icon_first=False)
        self.addCleanup(worker.close)

        # Forbid any PowerShell `_exchange` except warm in-memory `ocr_png`!
        ocr_calls: list[int] = []

        def strict_exchange(req: dict[str, Any] | None = None):
            if req is None:
                return
            if "ocr_png" in req:
                ocr_calls.append(len(req["ocr_png"]))
                return {"lines": ["정교한사스"], "ocr_ms": 4.2}, None, None, None
            raise AssertionError(f"PowerShell CopyFromScreen must NEVER be called on live Win32 hover: {req!r}")

        worker._inner._exchange = strict_exchange  # type: ignore[method-assign]
        self.assertIs(getattr(worker._inner.probe_slot, "__func__", None), HoverOCR.probe_slot)
        self.assertIs(getattr(worker._inner.read, "__func__", None), HoverOCR.read)

        # Build a valid 80x80 highlighted slot patch for direct DXGI probe_slot
        slot_patch = np.full((80, 80, 3), 48, dtype=np.uint8)
        slot_patch[16:64, 16:64] = (80, 140, 210)
        slot_patch[:3, :] = (235, 240, 245)
        sig75 = _slot_probe_sig75(slot_patch)
        qsig = _compute_qty_sig(slot_patch, spec=worker.spec)
        self.assertIsNotNone(sig75)
        self.assertIsNotNone(qsig)

        with patch("vision_v2.hover_bridge.sys.platform", "win32"), patch.object(
            OpenCVHoverWorker, "_cursor_still_near", return_value=True
        ), patch("vision_v2.hover_bridge.capture_window_region_bgr_fast", return_value=slot_patch):
            same = worker.probe_slot(
                (200, 300, 80, 80),
                sig75,
                hwnd=999,
                point=(220, 320),
                path=None,
                qty_sig=qsig,
            )
            self.assertTrue(same)

            # Mutating bottom-right quantity ink triggers immediate False re-read without PowerShell IPC!
            changed_patch = slot_patch.copy()
            changed_patch[56:74, 52:74] = (250, 250, 250)
            with patch("vision_v2.hover_bridge.capture_window_region_bgr_fast", return_value=changed_patch):
                same_after_qty = worker.probe_slot(
                    (200, 300, 80, 80),
                    sig75,
                    hwnd=999,
                    point=(220, 320),
                    path=None,
                    qty_sig=qsig,
                )
            self.assertFalse(same_after_qty)

        # Now test live `_read_locked` when tooltip OCR is needed: uses `live_captured_bgr` + `_ocr_crop_warm` ONLY!
        region_bgr = np.full((360, 640, 3), 28, dtype=np.uint8)
        region_bgr[140:220, 120:200] = slot_patch
        fake_tip = SimpleNamespace(
            title_rect=(220, 145, 190, 36),
            badge_rect=None,
            slot_rect=(120, 140, 80, 80),
        )
        live_bag_mock = {
            "profile_id": self.store.active_profile_id,
            "total_slots": 20,
            "used_slots": 11,
            "unknown_occluded": 0,
            "screen_type": "bag_only",
        }
        worker._ocr._native = None
        with ExitStack() as st:
            st.enter_context(patch("vision_v2.hover_bridge.sys.platform", "win32"))
            st.enter_context(patch.object(OpenCVHoverWorker, "_cursor_still_near", return_value=True))
            st.enter_context(patch("vision_v2.hover_bridge.capture_window_region_bgr_fast", return_value=region_bgr))
            st.enter_context(patch("vision_v2.hover_bridge.detect_tooltip", return_value=fake_tip))
            st.enter_context(patch.object(SHARED_INVENTORY_MIRROR, "get_live_bag_state", return_value=live_bag_mock))
            out = worker.read(
                (100, 100, 640, 360),
                hwnd=999,
                point=(250, 270),
                path=None,
                bounds=(0, 0, 1920, 1080),
            )

        self.assertIsNotNone(out)
        assert out is not None
        lines, _out_sig, out_slot = out
        self.assertEqual(lines, ["정교한사스"])
        self.assertEqual(out_slot, (220, 240, 80, 80))
        self.assertEqual(worker.executed_engine, ENGINE_OPENCV)
        self.assertEqual(worker.bag_note, "화면 가방 11/20칸")
        self.assertGreaterEqual(len(ocr_calls), 1)

        # And `'정교한사스'` resolves cleanly to `ID_Rare_DelicateChain`!
        iid, reason = resolve_hover(self.store, None, lines)
        self.assertEqual(iid, "ID_Rare_DelicateChain")
        self.assertEqual(reason, "spelling")

    def test_icon_first_hover_does_not_rewrite_slot_tooltips_on_main_thread(self) -> None:
        sig_a = bytes([18] * 75)
        sig_conflict = bytes([42] * 75)
        with self.store.db:
            self.store.set(ICONS, json.dumps({sig_conflict.hex(): "ID_Common_Rope"}))

        before_tips = self.store.get(TOOLTIPS, "{}")

        class FakeIconFirstWorker:
            can_probe = False
            can_learn_v2 = True
            executed_engine = "opencv_icon_first"
            icon_first_skipped_ocr = True
            _icon_first_item_id = "ID_Common_Rye"
            alternative = ""
            stack_qty = 3
            visual_match_id = "ID_Common_Rye"
            bag_note = "화면 가방 5/20칸"
            bag_total_slots = 20
            bag_occluded_slots = 0
            last_reason = ""

            def prepare(self) -> None:
                pass

            def learn_confirmed(self, item_id: str) -> tuple[bool, str]:
                return False, "duplicate"

            def close(self) -> None:
                pass

        shown: list[Any] = []
        target = SimpleNamespace(
            hwnd=111,
            point=(320, 320),
            region=(200, 200, 500, 300),
            bounds=(0, 0, 1920, 1080),
        )
        w_inst = FakeIconFirstWorker()
        fake_border = SimpleNamespace(
            show=lambda *_a, **_kw: shown.append(True),
            hide=lambda: None,
        )
        sess = hover.Session(
            self.store,
            lambda: target,
            lambda: w_inst,
            fake_border,
            1000,
            lambda _msg: None,
        )
        sess.worker = w_inst
        self.addCleanup(sess.close)

        q: queue.Queue[Any] = queue.Queue()
        q.put((["호밀"], sig_a, (300, 300, 80, 80)))
        sess.generation = 1
        sess.tries = 1
        sess.pending = (1, self.store.profile_epoch, target, False, 0.0, q)

        with patch.object(self.store, "set", wraps=self.store.set) as spy_set:
            sess._receive(target, 10.0)
            tooltip_writes = [c for c in spy_set.call_args_list if c.args and c.args[0] == TOOLTIPS]
            self.assertEqual(len(tooltip_writes), 0, "opencv_icon_first must write 0 bytes to slot.tooltips.v1!")

        self.assertEqual(len(shown), 1)
        self.assertEqual(self.store.get(TOOLTIPS, "{}"), before_tips)

        # Manual conflict in `slot.icons.v1` must STILL be strictly rejected!
        shown.clear()
        q2: queue.Queue[Any] = queue.Queue()
        q2.put((["호밀"], sig_conflict, (300, 300, 80, 80)))
        sess.pending = (1, self.store.profile_epoch, target, False, 0.0, q2)
        sess._receive(target, 11.0)
        self.assertEqual(len(shown), 0)
        self.assertIn("충돌", sess.last_problem)

    # ------------------------------------------------------------------
    # 4. DXGI Ring `(1, 2, 0)` Steady-State Order, Zero Transient GDI, & Fullscreen Bounds
    # ------------------------------------------------------------------
    def test_dxgi_ring_steady_state_probes_completed_previous_slot_before_just_submitted_slot(self) -> None:
        sess = object.__new__(dx._DxgiOutputSession)
        sess.rotation = 1
        sess.desktop_rect = (0, 0, 1920, 1080)
        sess._has_cached_frame = True
        sess._last_subrect = None
        sess._last_bgr = np.full((50, 845, 3), 10, dtype=np.uint8)
        sess.last_frame_was_fresh = False
        sess._ring_head = -1
        sess._frame_seq = 0
        sess._consumed_seq = 0
        sess._ring_seq = [0, 0, 0]
        sess._ring_subrect = [None, None, None]
        sess._ring_desc = [(845, 50, dx._DXGI_FORMAT_B8G8R8A8_UNORM)] * 3
        sess._ring_tex = [dx.ctypes.c_void_p(101), dx.ctypes.c_void_p(102), dx.ctypes.c_void_p(103)]
        sess.context = dx.ctypes.c_void_p(99)
        sess.dupl = dx.ctypes.c_void_p(88)
        sess._ensure_ring_slot_tex = lambda *a: True  # type: ignore[method-assign]
        sess._fn_copy_sub = lambda *a: None
        sess._fn_release_frame = lambda *a: 0

        def acquire_real(dupl: Any, timeout: int, fi_ptr: Any, res_ptr: Any) -> int:
            fi_ptr._obj.LastPresentTime = 999
            res_ptr._obj.value = 555
            return dx._S_OK

        def fake_get_desc(tex_ptr: Any, desc_ptr: Any) -> None:
            desc_ptr._obj.Width = 1920
            desc_ptr._obj.Height = 1080
            desc_ptr._obj.Format = dx._DXGI_FORMAT_B8G8R8A8_UNORM

        # Simulate real GPU DMA pipeline: `_ring_head` (submitted 2us ago) is ALWAYS `still_drawing`,
        # whereas any older slot (`tex.value != _ring_tex[_ring_head].value`) is DMA-complete!
        def fake_try_map(tex: Any, rw: int, rh: int, fmt: int, *, do_not_wait: bool = True):
            cur_head_tex = sess._ring_tex[sess._ring_head].value
            if tex.value == cur_head_tex and do_not_wait:
                return "still_drawing", None
            return "ok", np.full((rh, rw, 3), int(tex.value), dtype=np.uint8)

        sess._fn_acquire = acquire_real
        sess._try_map_staging_to_bgr = fake_try_map  # type: ignore[method-assign]
        stats: dict[str, Any] = {}

        with patch.object(dx, "_com_query_interface", return_value=(dx._S_OK, dx.ctypes.c_void_p(777))), patch.object(
            dx, "_vtable_fn", return_value=fake_get_desc
        ), patch.object(dx, "_com_release", lambda *a: None):
            # Frame 1 (bootstrap): only slot 0 exists -> 1 still_drawing_skip
            st1, _b1, fresh1 = sess.capture_subrect_nonblocking(538, 15, 845, 50, stats=stats)
            self.assertEqual(st1, "timeout")
            self.assertFalse(fresh1)
            self.assertEqual(stats.get("still_drawing_skips"), 1)

            # Frames 2..10 (steady state): `probe_backs=(1, 2, 0)` maps `back=1` FIRST -> 0 new still_drawing_skips!
            for f_idx in range(2, 11):
                st_n, b_n, fresh_n = sess.capture_subrect_nonblocking(538, 15, 845, 50, stats=stats)
                self.assertEqual(st_n, "ok", f"frame {f_idx}")
                self.assertTrue(fresh_n, f"frame {f_idx}")
                self.assertIsNotNone(b_n)

        self.assertEqual(
            stats.get("still_drawing_skips"),
            1,
            "Steady-state streaming must incur 0 redundant still_drawing_skips!",
        )

    def test_compass_strip_capturer_skips_gdi_fallback_when_dxgi_is_supported(self) -> None:
        cap = cp._CompassStripCapturer()
        self.addCleanup(cap.close)
        fake_dxgi = Mock()
        fake_dxgi.capture_with_info.return_value = (None, False)
        fake_dxgi.is_permanently_unavailable = False

        with patch.object(cp, "os", SimpleNamespace(name="nt")), patch.object(
            cp, "SHARED_DXGI_CAPTURER", fake_dxgi
        ):
            bgr, fresh = cap.capture_with_info((538, 15, 845, 50), expected_hwnd=123)

        self.assertIsNone(bgr)
        self.assertFalse(fresh)
        fake_dxgi.note_gdi_fallback.assert_not_called()

    def test_fullscreen_ws_popup_window_bounds_fallback_during_transition(self) -> None:
        fake_u = Mock()
        fake_u.GetForegroundWindow.return_value = 777
        fake_u.IsWindowVisible.return_value = 1
        fake_u.IsIconic.return_value = 0
        fake_u.GetClientRect.return_value = 0  # Simulates momentary GetClientRect failure during fullscreen transition
        fake_u.GetWindowLongW.return_value = 0x80000000  # WS_POPUP without WS_CAPTION

        def fill_cls(hwnd: int, buf: Any, n: int) -> int:
            buf.value = "UnrealWindow"
            return len(buf.value)

        def fill_wrect(hwnd: int, r_ptr: Any) -> int:
            r_ptr._obj.left = 0
            r_ptr._obj.top = 0
            r_ptr._obj.right = 2560
            r_ptr._obj.bottom = 1440
            return 1

        fake_u.GetClassNameW.side_effect = fill_cls
        fake_u.GetWindowRect.side_effect = fill_wrect
        fake_wt = SimpleNamespace(u=fake_u, _window=lambda h: SimpleNamespace(hwnd=h, title="HUNGER  "))

        with patch.object(w32.sys, "platform", "win32"), patch.object(
            w32, "_get_shared_windows_target", return_value=fake_wt
        ):
            res = w32.get_active_window_bounds()

        self.assertEqual(res, (777, (0, 0, 2560, 1440)))

    def test_web_ui_js_modules_balanced_and_endpoints_wired(self) -> None:
        root = Path(__file__).resolve().parent / "web_ui"
        for rel in ("api.js", "app.js", "views/quests_map_view.js", "views/briefing_view.js"):
            src = (root / rel).read_text(encoding="utf-8")
            # Strip comments/strings/template literals (including nested `${...}`) and verify brace balance
            stack: list[str] = []
            tmpl_depths: list[int] = []
            pairs = {")": "(", "]": "[", "}": "{"}
            i = 0
            n = len(src)

            def scan_template(pos: int) -> int:
                while pos < n:
                    if src[pos] == "\\":
                        pos += 2
                        continue
                    if src[pos] == "$" and pos + 1 < n and src[pos + 1] == "{":
                        tmpl_depths.append(len(stack))
                        stack.append("{")
                        return pos + 2
                    if src[pos] == "`":
                        return pos + 1
                    pos += 1
                self.fail(f"Unclosed template literal in {rel}")
                return pos

            while i < n:
                ch = src[i]
                nxt = src[i + 1] if i + 1 < n else ""
                if ch == "/" and nxt == "/":
                    nl = src.find("\n", i + 2)
                    i = n if nl < 0 else nl + 1
                    continue
                if ch == "/" and nxt == "*":
                    end = src.find("*/", i + 2)
                    self.assertGreaterEqual(end, 0, f"Unclosed block comment in {rel}")
                    i = end + 2
                    continue
                if ch in ("'", '"'):
                    q = ch
                    i += 1
                    while i < n:
                        if src[i] == "\\":
                            i += 2
                            continue
                        if src[i] == q:
                            i += 1
                            break
                        i += 1
                    continue
                if ch == "`":
                    i = scan_template(i + 1)
                    continue
                if ch in ("(", "[", "{"):
                    stack.append(ch)
                    i += 1
                    continue
                if ch in pairs:
                    self.assertTrue(stack, f"Extra closing {ch!r} in {rel} at offset {i}")
                    top = stack.pop()
                    self.assertEqual(top, pairs[ch], f"Mismatched {top!r} vs {ch!r} in {rel} at offset {i}")
                    if ch == "}" and tmpl_depths and len(stack) == tmpl_depths[-1]:
                        tmpl_depths.pop()
                        i = scan_template(i + 1)
                        continue
                i += 1
            self.assertEqual(stack, [], f"Unclosed brackets {stack!r} in {rel}")

        self.assertIn("/api/quests/reset", (root / "api.js").read_text(encoding="utf-8"))
        self.assertIn("/api/quests/undo", (root / "api.js").read_text(encoding="utf-8"))
        self.assertIn("resetQuests", (root / "views/quests_map_view.js").read_text(encoding="utf-8"))
        self.assertIn("resetQuests", (root / "views/briefing_view.js").read_text(encoding="utf-8"))

    def test_cleansing_fire_sombre_forest_pins_calibrated_to_steam_screenshots(self) -> None:
        from quest_map_guide import QUEST_MAP_PINS

        cf_pins = [
            p for p in QUEST_MAP_PINS
            if p.map_id == "sombre_forest" and p.quest_id == "[탐험] 피로 · 정화의 불"
        ]
        self.assertEqual(len(cf_pins), 3)
        self.assertAlmostEqual(cf_pins[0].nx, 0.493, delta=0.003)
        self.assertAlmostEqual(cf_pins[0].ny, 0.298, delta=0.004)
        self.assertAlmostEqual(cf_pins[1].nx, 0.278, delta=0.003)
        self.assertAlmostEqual(cf_pins[1].ny, 0.437, delta=0.004)


if __name__ == "__main__":
    unittest.main()
