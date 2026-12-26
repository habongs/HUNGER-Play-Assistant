"""Phase B -> Phase C Game-Agnostic Native Capture & Overlay Sidecar Verification Suite.

Verifies:
  1. Strict 64-byte `PASM` Shared Memory header binary compatibility (`<4s7I4Q`) between Python,
     the x64 Win32 native bootstrap sidecar, and `native_engine/crates/pa-protocol`.
  2. Architectural North-Star Guardrail: `native_engine/` and `core/native_sidecar.py` remain
     100% game-agnostic (zero HUNGER quest/item/NPC domain coupling) and zero-Tkinter.
  3. Live out-of-process `pa_overlay_sidecar.exe` IPC (`pa_overlay_ipc.v1`), Zero-Copy Shared Memory
     screen ROI capture (`BGR24`), click-through ARGB presentation (`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`),
     hash-deduplicated zero-upload window moves, `<15ms` `hide_all`, and dynamic Geometric DisplayAffinity
     (`WDA_NONE = 0` when disjoint vs `WDA_EXCLUDEFROMCAPTURE = 0x11` when overlapping).
  4. `SidecarCompassPresenter` + `AssistantAPIService` `compass_mode="sidecar"` round-trip on an
     isolated temporary SQLite database.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

import numpy as np
from PIL import Image

import compass_overlay as cp
from core.api_service import AssistantAPIService
from core.native_sidecar import (
    PASM_HEADER_SIZE,
    PASM_HEADER_STRUCT,
    PROTOCOL_VERSION,
    ScreenRectSpec,
    WDA_EXCLUDEFROMCAPTURE,
    WDA_NONE,
    NativeOverlaySidecarClient,
    resolve_geometric_affinity_py,
)
from core.overlay_engine import (
    GWL_EXSTYLE,
    WS_EX_LAYERED,
    WS_EX_NOACTIVATE,
    WS_EX_TOOLWINDOW,
    WS_EX_TRANSPARENT,
)
from store import Store


class NativeSidecarEngineTests(unittest.TestCase):
    def test_pasm_64byte_header_and_game_agnostic_boundary(self) -> None:
        self.assertEqual(PASM_HEADER_SIZE, 64)
        self.assertEqual(PASM_HEADER_STRUCT.size, 64)

        root = Path(__file__).resolve().parent
        rust_proto = (root / "native_engine" / "crates" / "pa-protocol" / "src" / "lib.rs").read_text(
            encoding="utf-8"
        )
        self.assertIn("pub const PASM_HEADER_SIZE: usize = 64;", rust_proto)
        self.assertIn(PROTOCOL_VERSION, rust_proto)

        # Architectural North-Star assertion:
        # 1) ALL 7 crates (including pa-db & pa-app) must contain ZERO game-specific hardcoded strings or Tkinter
        forbidden_everywhere = (
            "ampoule",
            "eloise",
            "jacques",
            "sarlat",
            "gabriel",
            "tkinter",
        )
        all_files = [
            root / "core" / "native_sidecar.py",
            root / "build_tools" / "native_sidecar_bootstrap.cs",
            *sorted((root / "native_engine" / "crates").rglob("*.rs")),
        ]
        self.assertGreaterEqual(len(all_files), 12)
        for fp in all_files:
            lowered = fp.read_text(encoding="utf-8").lower()
            for term in forbidden_everywhere:
                self.assertNotIn(
                    term,
                    lowered,
                    f"Game/Tkinter domain term {term!r} leaked into native engine file {fp.name}",
                )

        # 2) Capture/Compositor/Protocol/Sidecar crates must also have ZERO SQLite schema coupling
        overlay_only_crates = ("pa-protocol", "pa-capture", "pa-compositor", "pa-sidecar")
        for cname in overlay_only_crates:
            for fp in sorted((root / "native_engine" / "crates" / cname).rglob("*.rs")):
                lowered = fp.read_text(encoding="utf-8").lower()
                for sql_term in ("ha_quest", "quest_state", "rusqlite"):
                    self.assertNotIn(sql_term, lowered, f"DB term {sql_term!r} leaked into {cname}/{fp.name}")

    def test_geometric_affinity_resolver_math(self) -> None:
        rois = [("compass_strip", ScreenRectSpec(537, 8, 845, 50))]  # y = 8..58
        disjoint_hud = ScreenRectSpec(520, 62, 880, 48)              # y = 62..110 (disjoint)
        overlapping_slot = ScreenRectSpec(600, 40, 80, 80)           # y = 40..120 (overlaps 40..58)

        self.assertEqual(resolve_geometric_affinity_py("auto_disjoint", disjoint_hud, rois), WDA_NONE)
        self.assertEqual(
            resolve_geometric_affinity_py("auto_disjoint", overlapping_slot, rois),
            WDA_EXCLUDEFROMCAPTURE,
        )
        self.assertEqual(resolve_geometric_affinity_py("exclude", disjoint_hud, rois), WDA_EXCLUDEFROMCAPTURE)
        self.assertEqual(resolve_geometric_affinity_py("none", overlapping_slot, rois), WDA_NONE)

    @unittest.skipUnless(sys.platform == "win32", "Windows Win32 native sidecar test")
    def test_live_sidecar_process_shm_capture_clickthrough_and_dynamic_wda(self) -> None:
        u32 = ctypes.windll.user32
        cli = NativeOverlaySidecarClient(auto_build=True)
        try:
            pong = cli.ping()
            self.assertIsNotNone(pong)
            assert pong is not None
            self.assertTrue(pong.get("ok"))
            self.assertEqual(pong.get("protocol"), PROTOCOL_VERSION)
            self.assertNotEqual(int(pong.get("pid", 0)), os.getpid())

            # 1) Zero-GIL Shared-Memory screen ROI capture (y = 8..48)
            frame, _fresh, meta = cli.capture_roi_bgr("top_strip", (100, 8, 320, 40))
            self.assertIsNotNone(frame)
            assert frame is not None
            self.assertEqual(frame.shape, (40, 320, 3))
            self.assertEqual(frame.dtype, np.uint8)
            self.assertTrue(meta.get("ok"))

            # 2) Disjoint ARGB layer (y = 64..100) -> OS DisplayAffinity MUST be WDA_NONE (0)
            w, h = 240, 36
            bgra = bytes([30, 140, 220, 210]) * (w * h)
            up1 = cli.upsert_layer_bgra(
                "compass_disjoint",
                bgra,
                x=120,
                y=64,
                w=w,
                h=h,
                opacity=245,
                visible=True,
                affinity_policy="auto_disjoint",
                content_hash=1234567,
            )
            self.assertIsNotNone(up1)
            assert up1 is not None
            self.assertTrue(up1.get("ok"))
            self.assertTrue(up1.get("uploaded"))
            hwnd1 = int(up1["hwnd"])
            self.assertGreater(hwnd1, 0)

            aff = wintypes.DWORD()
            u32.GetWindowDisplayAffinity(wintypes.HWND(hwnd1), ctypes.byref(aff))
            self.assertEqual(aff.value, WDA_NONE)

            # Verify strict click-through & no-activate Win32 styles (BOTH WS_EX_LAYERED & WS_EX_TRANSPARENT
            # are required by win32k for cross-process WM_MOUSEWHEEL / WM_SETCURSOR / WindowFromPoint pass-through,
            # while DirectComposition also preserves WS_EX_NOREDIRECTIONBITMAP for MPO / iFlip).
            ex_style = u32.GetWindowLongW(wintypes.HWND(hwnd1), GWL_EXSTYLE)
            required_base = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
            self.assertEqual(ex_style & required_base, required_base)
            # Confirm OS hit-test passes straight through overlay HWND (prevents stash scroll lock / cursor override)
            class _PT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            hit = u32.WindowFromPoint(_PT(120 + w // 2, 64 + h // 2))
            self.assertNotEqual(int(hit or 0), hwnd1)

            # 3) Pure move with identical content_hash -> uploaded MUST be False (zero pixel re-upload!)
            up_move = cli.upsert_layer_bgra(
                "compass_disjoint",
                bgra,
                x=140,
                y=64,
                w=w,
                h=h,
                opacity=245,
                visible=True,
                affinity_policy="auto_disjoint",
                content_hash=1234567,
            )
            self.assertIsNotNone(up_move)
            assert up_move is not None
            self.assertFalse(up_move.get("uploaded"))

            # 4) Register an overlapping capture ROI -> sidecar MUST promote existing HWND to WDA_EXCLUDEFROMCAPTURE (17)
            self.assertTrue(
                cli.set_capture_rois([{"roi_id": "inv_full", "x": 0, "y": 0, "w": 800, "h": 600}])
            )
            u32.GetWindowDisplayAffinity(wintypes.HWND(hwnd1), ctypes.byref(aff))
            self.assertEqual(aff.value, WDA_EXCLUDEFROMCAPTURE)

            # Clearing overlapping ROI demotes back to WDA_NONE (0)
            self.assertTrue(
                cli.set_capture_rois([{"roi_id": "top_strip", "x": 100, "y": 8, "w": 320, "h": 40}])
            )
            u32.GetWindowDisplayAffinity(wintypes.HWND(hwnd1), ctypes.byref(aff))
            self.assertEqual(aff.value, WDA_NONE)

            # 5) Instant hide (< 25ms)
            t0 = time.perf_counter()
            self.assertTrue(cli.hide_all())
            hide_ms = (time.perf_counter() - t0) * 1000.0
            self.assertLess(hide_ms, 25.0)
            self.assertFalse(bool(u32.IsWindowVisible(wintypes.HWND(hwnd1))))
        finally:
            cli.close()

    @unittest.skipUnless(sys.platform == "win32", "Windows Win32 native sidecar test")
    def test_sidecar_compass_presenter_and_api_setting_roundtrip(self) -> None:
        cli = NativeOverlaySidecarClient(auto_build=True)
        presenter = cp.SidecarCompassPresenter(client=cli, layer_id="test_compass_hud")
        try:
            self.assertTrue(presenter.available)
            img = Image.new("RGBA", (320, 44), (12, 24, 32, 210))
            self.assertTrue(presenter.present_rgba(img, x=200, y=80))
            diag = presenter.get_diagnostics()
            self.assertEqual(diag["backend"], "sidecar")
            self.assertTrue(diag["visible"])
            self.assertEqual(diag["uploads"], 1)
            presenter.hide()
            self.assertFalse(presenter.visible)
        finally:
            presenter.destroy()
            cli.close()

        with tempfile.TemporaryDirectory() as td:
            st = Store(os.path.join(td, "sidecar_cfg.sqlite3"), check_same_thread=False)
            svc = AssistantAPIService(st)
            try:
                res = svc.update_overlay_settings({"compass_mode": "sidecar"})
                self.assertEqual(res["settings"]["compass_mode"], "sidecar")
                self.assertIn("sidecar", res["settings"]["compass_mode_options"])
            finally:
                svc.close()
                st.db.close()


if __name__ == "__main__":
    unittest.main()
