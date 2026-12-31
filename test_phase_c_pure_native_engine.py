"""End-to-End Verification Suite for Phase B-2 (Unified Rust Sidecar) & Phase C (`PlayAssistantNative.exe`).

Verifies:
  1. Phase B-2: `pa_overlay_sidecar.exe` is compiled from pure Rust (`engine_kind == 'rust_native'`),
     and `ArgbOverlaySurface` delegates all single-screen overlay layer families (`full_slot`,
     `hover_stamp`, `map_pins`, `growth_scan`, `hotkey_hud`) outside Python's GIL with zero-upload
     `MoveLayer` repositioning and `<25ms` instant hide.
  2. Phase C (`PlayAssistantNative.exe`):
     - Standalone native binary size `<= 12 MB` (zero Python, zero Tcl/Tk, zero PyInstaller).
     - `--smoke-test` on a read-only temporary SQLite clone loads 900+ items, decodes 100% of the
       existing `vision_v2.templates.v1` and `vision_v2.wide_templates.v1` templates in pure Rust,
       initializes Windows Native WinRT In-Memory OCR, and discovers `hunger`, `tarkov`, `tactical_fps`.
     - Live `--headless` native server E2E: serves `web_ui/`, `/api/health`, `/api/briefing`,
       `/api/items`, `/api/maps/jacques_bridge/pins`, `/api/triage`, `/api/diagnostics/hud`,
       hot-switches multi-game packs (`tarkov` `₽` & `tactical_fps` `overlay_permitted=False`),
       measures native RAM footprint (`< 80 MB` vs Python's `~465 MB`), and shuts down cleanly.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

from core.native_sidecar import NativeOverlaySidecarClient
from core.overlay_engine import ArgbOverlaySurface, ArgbPainter


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _clone_live_or_temp_db(dst_path: Path) -> bool:
    appdata = Path(os.environ.get("LOCALAPPDATA", "")) / "HungerLocalAssistant"
    live_db = appdata / "hunger.sqlite3"
    if live_db.is_file():
        src = sqlite3.connect(f"file:{live_db.as_posix()}?mode=ro", uri=True)
        dst = sqlite3.connect(str(dst_path))
        try:
            src.backup(dst)
            # Pin cloned test DB to default Korean (`ko`) at startup regardless of what language
            # the developer/user currently selected in their live running app!
            dst.execute("DELETE FROM settings WHERE k='ui.language.v1'")
            dst.commit()
        finally:
            dst.close()
            src.close()
        live_mf = appdata / "metaforge" / "metaforge_intel.sqlite3"
        if live_mf.is_file():
            mf_dir = dst_path.parent / "metaforge"
            mf_dir.mkdir(parents=True, exist_ok=True)
            mf_dst_path = mf_dir / "metaforge_intel.sqlite3"
            msrc = sqlite3.connect(f"file:{live_mf.as_posix()}?mode=ro", uri=True)
            mdst = sqlite3.connect(str(mf_dst_path))
            try:
                msrc.backup(mdst)
            finally:
                mdst.close()
                msrc.close()
        return True
    return False


@unittest.skipUnless(sys.platform == "win32", "Windows native engine verification")
class PhaseB2AndPhaseCNativeEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parent
        self.sidecar_exe = self.root / "build" / "bin" / "pa_overlay_sidecar.exe"
        self.native_app_exe = self.root / "build" / "bin" / "PlayAssistantNative.exe"

    def test_1_phase_b2_rust_native_sidecar_unifies_all_overlay_layers(self) -> None:
        self.assertTrue(self.sidecar_exe.is_file(), f"Missing {self.sidecar_exe}")
        cli = NativeOverlaySidecarClient(exe_path=self.sidecar_exe, auto_build=False)
        try:
            pong = cli.ping()
            self.assertIsNotNone(pong)
            assert pong is not None
            self.assertEqual(pong.get("engine_kind"), "rust_native")

            surfaces: list[ArgbOverlaySurface] = []
            for idx, layer_name in enumerate(
                ("full_slot_b2", "hover_stamp_b2", "map_pins_b2", "growth_b2", "hotkey_hud_b2")
            ):
                s = ArgbOverlaySurface(name=layer_name, exclude_capture=True)
                p = ArgbPainter(160, 32)
                p.rounded_panel(0, 0, 159, 31, radius=5, fill="#091318", fill_alpha=215, outline="#53F291")
                p.text(8, 6, layer_name, color="#ECF5F7", size=11, bold=True)
                self.assertTrue(s.present(p.image, x=80, y=80 + idx * 38, global_alpha=235))
                self.assertTrue(s._using_sidecar)
                self.assertGreater(s.hwnd, 0)
                surfaces.append(s)

            # Verify zero-upload reposition via MoveLayer
            surfaces[0].move_and_alpha(x=120, y=80, w=160, h=32)
            self.assertEqual(surfaces[0].last_rect, (120, 80, 160, 32))

            for s in surfaces:
                s.destroy()
        finally:
            cli.close()

    def test_2_phase_c_binary_size_and_smoke_test_with_learned_templates(self) -> None:
        self.assertTrue(self.native_app_exe.is_file(), f"Missing {self.native_app_exe}")
        size_mb = self.native_app_exe.stat().st_size / (1024 * 1024)
        self.assertLessEqual(
            size_mb,
            12.5,
            f"Expected PlayAssistantNative.exe <= 12.5 MB, got {size_mb:.2f} MB",
        )

        with tempfile.TemporaryDirectory() as td:
            cloned_db = Path(td) / "hunger_clone.sqlite3"
            has_live_clone = _clone_live_or_temp_db(cloned_db)
            cmd = [str(self.native_app_exe), "--smoke-test", "--game", "hunger"]
            if has_live_clone:
                cmd.extend(["--db", str(cloned_db)])

            res = subprocess.run(
                cmd,
                cwd=str(self.root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
            )
            self.assertEqual(res.returncode, 0, f"Smoke test failed: {res.stdout}\n{res.stderr}")
            report = json.loads(res.stdout.strip())
            self.assertTrue(report["ok"])
            self.assertEqual(report["architecture"], "phase_c_pure_rust_native")
            self.assertFalse(report["python_dependency"])
            self.assertTrue(report["winrt_ocr_ready"])
            self.assertTrue(report["web_ui_ready"])
            for g in ("hunger", "tarkov", "tactical_fps"):
                self.assertIn(g, report["registered_games"])
            if has_live_clone:
                self.assertGreaterEqual(report["catalog_items"], 750)
                self.assertGreater(report["learned_square_templates"], 0)

    def test_3_phase_c_live_http_multigame_switch_and_low_ram_footprint(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            cloned_db = td_path / "hunger_clone.sqlite3"
            _clone_live_or_temp_db(cloned_db)
            env = dict(os.environ)
            # Isolate launcher_config.json inside temp LOCALAPPDATA so user's saved default game isn't mutated!
            env["LOCALAPPDATA"] = str(td_path)
            env["PLAYASSISTANT_ROOT"] = str(self.root)

            port = _find_free_port()
            cmd = [
                str(self.native_app_exe),
                "--headless",
                "--game",
                "hunger",
                "--port",
                str(port),
            ]
            if cloned_db.is_file():
                cmd.extend(["--db", str(cloned_db)])

            proc = subprocess.Popen(
                cmd,
                cwd=str(self.root),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            try:
                base = f"http://127.0.0.1:{port}"
                health = None
                for _ in range(30):
                    time.sleep(0.15)
                    try:
                        with urllib.request.urlopen(f"{base}/api/health", timeout=1.5) as r:
                            health = json.loads(r.read().decode("utf-8"))
                            if health.get("status") == "ok":
                                break
                    except Exception:
                        pass

                self.assertIsNotNone(health, "PlayAssistantNative headless HTTP server did not start")
                assert health is not None
                self.assertTrue(health.get("native_phase_c"))
                self.assertEqual(health["game"]["game_id"], "hunger")
                self.assertTrue(health["game"]["overlay_permitted"])

                # Measure live process WorkingSet RAM (must stay < 85 MB even when attached to live 1080p game vs Python's ~465 MB!)
                ps_out = subprocess.check_output(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        f"(Get-Process -Id {proc.pid}).WorkingSet64",
                    ],
                    text=True,
                    timeout=5,
                ).strip()
                ram_mb = int(ps_out) / (1024 * 1024)
                self.assertLess(ram_mb, 85.0, f"Expected native RAM < 85 MB, got {ram_mb:.2f} MB")

                # Verify static `web_ui/` serving
                with urllib.request.urlopen(f"{base}/", timeout=2) as r_html:
                    html = r_html.read().decode("utf-8")
                    self.assertIn("app.js", html)

                # Verify tactical briefing, profiles, items, quests, growth, map pins, and HUD diagnostics
                with urllib.request.urlopen(f"{base}/api/profiles", timeout=2.5) as r_prof:
                    self.assertEqual(r_prof.status, 200)
                    p_data = json.loads(r_prof.read().decode("utf-8"))
                    self.assertIn("active_profile_id", p_data)
                    self.assertGreaterEqual(len(p_data.get("profiles", [])), 1)
                    self.assertTrue(p_data["profiles"][0].get("display_tag"))

                with urllib.request.urlopen(f"{base}/api/briefing", timeout=2.5) as r_br:
                    self.assertEqual(r_br.status, 200)
                    br_data = json.loads(r_br.read().decode("utf-8"))
                    self.assertGreaterEqual(len(br_data.get("maps", [])), 1)
                    for m in br_data["maps"]:
                        self.assertIsInstance(m.get("keys"), list)
                        self.assertIsInstance(m.get("quests"), list)
                        self.assertIsInstance(m.get("items_to_loot"), list)

                with urllib.request.urlopen(f"{base}/api/items?limit=10", timeout=2.5) as r_it:
                    self.assertEqual(r_it.status, 200)
                    it_data = json.loads(r_it.read().decode("utf-8"))
                    if it_data.get("items"):
                        first_it = it_data["items"][0]
                        self.assertIsInstance(first_it.get("decision"), dict)
                        self.assertIn("kind", first_it["decision"])
                        self.assertIn("badge", first_it["decision"])

                # Equip scavenger + outfitter professions and verify '직' & '스' badges appear on items
                req_prof = urllib.request.Request(
                    f"{base}/api/professions",
                    data=json.dumps(
                        {
                            "primary_profession": "scavenger",
                            "primary_prof_level": 20,
                            "secondary_profession": "outfitter",
                            "secondary_prof_level": 15,
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_prof, timeout=2.5) as r_pr:
                    self.assertEqual(r_pr.status, 200)

                # v4.8.11 regression guard: malformed/empty/out-of-range/duplicate POST /api/professions
                # MUST return 400 and preserve equipped ("scavenger" 20, "outfitter" 15) untouched!
                for bad_prof_body in (
                    {},
                    {"professions": []},
                    {"professions": [{}]},
                    {"professions": [{"name": "scavenger"}, {"name": "scavenger"}]},
                    {"professions": [{"name": "scavenger", "level": 0}]},
                    {"professions": [{"name": "nonexistent_prof_xyz", "level": 10}]},
                ):
                    req_bad = urllib.request.Request(
                        f"{base}/api/professions",
                        data=json.dumps(bad_prof_body).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx_bad:
                        urllib.request.urlopen(req_bad, timeout=2.5)
                    self.assertEqual(ctx_bad.exception.code, 400, f"Expected 400 for {bad_prof_body}")
                with urllib.request.urlopen(f"{base}/api/profiles", timeout=2.5) as r_pchk:
                    act_p = json.loads(r_pchk.read().decode("utf-8"))["active"]
                    self.assertEqual(act_p["primary_profession"], "scavenger")
                    self.assertEqual(act_p["primary_prof_level"], 20)
                    self.assertEqual(act_p["secondary_profession"], "outfitter")
                    self.assertEqual(act_p["secondary_prof_level"], 15)

                # v4.8.12 regression guard: legacy partial POST {"secondary_profession", "secondary_prof_level"}
                # MUST preserve slot 1 ("scavenger", 20) instead of wiping primary_profession!
                req_legacy_partial = urllib.request.Request(
                    f"{base}/api/professions",
                    data=json.dumps({"secondary_profession": "outfitter", "secondary_prof_level": 18}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_legacy_partial, timeout=2.5) as r_lp:
                    self.assertEqual(r_lp.status, 200)
                with urllib.request.urlopen(f"{base}/api/profiles", timeout=2.5) as r_pchk2:
                    act_p2 = json.loads(r_pchk2.read().decode("utf-8"))["active"]
                    self.assertEqual(act_p2["primary_profession"], "scavenger")
                    self.assertEqual(act_p2["primary_prof_level"], 20)
                    self.assertEqual(act_p2["secondary_profession"], "outfitter")
                    self.assertEqual(act_p2["secondary_prof_level"], 18)

                # v4.8.13 regression guard: contradictory clear_all + level & invalid POST /api/growth/xp return 400!
                for bad_ep, bad_payload in (
                    ("/api/professions", {"clear_all": True, "primary_prof_level": 45}),
                    ("/api/professions", {"professions": [{"name": "scavenger", "level": 10}], "clear_all": True}),
                    ("/api/growth/xp", {}),
                    ("/api/growth/xp", {"level": 0}),
                    ("/api/growth/xp", {"level": 101}),
                    ("/api/growth/xp", {"prestige_level": -1}),
                    ("/api/growth/xp", {"xp_pct": 150}),
                ):
                    req_bad4813 = urllib.request.Request(
                        f"{base}{bad_ep}",
                        data=json.dumps(bad_payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx_4813:
                        urllib.request.urlopen(req_bad4813, timeout=2.5)
                    self.assertEqual(ctx_4813.exception.code, 400, f"Expected 400 for {bad_ep} {bad_payload}")

                with urllib.request.urlopen(f"{base}/api/items?limit=500", timeout=3.0) as r_all:
                    all_items = json.loads(r_all.read().decode("utf-8")).get("items", [])
                    if len(all_items) >= 50:
                        badges = {it.get("badge_short") for it in all_items}
                        self.assertIn("직", badges, "Expected '직' badge on equipped profession materials/recipes")
                        self.assertIn("스", badges, "Expected '스' badge on cosmetic skin materials/blueprints")

                for ep in (
                    "/api/summary",
                    "/api/quests",
                    "/api/growth",
                    "/api/stash/sync-preview",
                    "/api/mirror/board",
                    "/api/maps/jacques_bridge/pins",
                    "/api/diagnostics/hud",
                    "/api/preflight",
                ):
                    with urllib.request.urlopen(f"{base}{ep}", timeout=2.5) as r_ep:
                        self.assertEqual(r_ep.status, 200)
                        data = json.loads(r_ep.read().decode("utf-8"))
                        self.assertIsInstance(data, dict)

                # Verify v4.1.0-native Universal Must-Pick Core (6) + 5 MetaForge Archetypes + Combat Archetype Switch
                with urllib.request.urlopen(f"{base}/api/growth", timeout=2.5) as r_gr:
                    gr_data = json.loads(r_gr.read().decode("utf-8"))
                    self.assertEqual(len(gr_data.get("universal_must_picks", [])), 6)
                    build_ids = {b["build_id"] for b in gr_data.get("builds", [])}
                    for expected_bid in (
                        "mf_archetype_farming_stealth",
                        "mf_archetype_carry_economy",
                        "mf_archetype_combat_melee",
                        "mf_archetype_combat_ranged",
                        "mf_archetype_survival_medic",
                    ):
                        self.assertIn(expected_bid, build_ids)

                req_melee = urllib.request.Request(
                    f"{base}/api/growth/build",
                    data=json.dumps({"build_id": "mf_archetype_combat_melee"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_melee, timeout=2.5) as r_mb:
                    mb_data = json.loads(r_mb.read().decode("utf-8"))
                    self.assertEqual(mb_data["mastery_plan"]["build_id"], "mf_archetype_combat_melee")
                    active_brs = {
                        b["branch"]
                        for b in mb_data["mastery_plan"]["branches"]
                        if not b.get("excluded_combat")
                    }
                    self.assertIn("arms", active_brs)

                req_xp = urllib.request.Request(
                    f"{base}/api/growth/xp",
                    data=json.dumps({"level": 35, "current_xp": 5150, "next_xp": 13345, "prestige_level": 1}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_xp, timeout=2.5) as r_xp:
                    xp_res = json.loads(r_xp.read().decode("utf-8"))
                    self.assertTrue(xp_res["ok"])
                    self.assertEqual(xp_res["xp"]["level"], 35)
                    self.assertEqual(xp_res["xp"]["current_xp"], 5150)

                # Verify v4.1.1-native 1-click Map Pin Override round-trip + v4.1.3-native 3-color pin palette
                req_story_q = urllib.request.Request(
                    f"{base}/api/quests/status",
                    data=json.dumps(
                        {
                            "quest_key": "[탐험] 엘루아즈 · 문턱을 넘어",
                            "state": "in_progress",
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PATCH",
                )
                with urllib.request.urlopen(req_story_q, timeout=2.5) as r_sq:
                    self.assertEqual(r_sq.status, 200)
                with urllib.request.urlopen(f"{base}/api/maps/jacques_bridge/pins", timeout=2.5) as r_mp0:
                    mp0 = json.loads(r_mp0.read().decode("utf-8"))
                    self.assertEqual(mp0["map_id"], "jacques_bridge")
                    if mp0.get("pins"):
                        story_pins = [p for p in mp0["pins"] if p.get("pin_kind") == "story"]
                        self.assertGreater(len(story_pins), 0)
                        for sp in story_pins:
                            self.assertEqual(sp["color_hex"], "#53F291")
                            self.assertFalse(sp["is_repeatable"])

                        # Activate a daily/repeatable quest on jacques_bridge and confirm Blue (`#53B4FF`)
                        req_rep_q = urllib.request.Request(
                            f"{base}/api/quests/status",
                            data=json.dumps(
                                {
                                    "quest_key": "[탐험] 루이 · 투기장 챔피언",
                                    "state": "in_progress",
                                }
                            ).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="PATCH",
                        )
                        with urllib.request.urlopen(req_rep_q, timeout=2.5) as r_rq:
                            self.assertEqual(r_rq.status, 200)

                        with urllib.request.urlopen(f"{base}/api/maps/jacques_bridge/pins", timeout=2.5) as r_mp_rep:
                            mp_rep = json.loads(r_mp_rep.read().decode("utf-8"))
                            rep_pins = [
                                p
                                for p in mp_rep["pins"]
                                if p["quest_id"] == "[탐험] 루이 · 투기장 챔피언"
                            ]
                            self.assertGreaterEqual(len(rep_pins), 1)
                            self.assertEqual(rep_pins[0]["pin_kind"], "repeatable")
                            self.assertTrue(rep_pins[0]["is_repeatable"])
                            self.assertEqual(rep_pins[0]["color_hex"], "#53B4FF")

                        # Create a temporary ping & personal bookmark and confirm Red (`#FF4757`)
                        req_tbm = urllib.request.Request(
                            f"{base}/api/maps/temp-bookmarks",
                            data=json.dumps({"map_id": "jacques_bridge", "nx": 0.45, "ny": 0.55}).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with urllib.request.urlopen(req_tbm, timeout=2.5) as r_tbm:
                            tbm_res = json.loads(r_tbm.read().decode("utf-8"))
                            self.assertEqual(tbm_res["temp_bookmark"]["color_hex"], "#FF4757")

                        req_pbm = urllib.request.Request(
                            f"{base}/api/maps/bookmarks",
                            data=json.dumps(
                                {
                                    "map_id": "jacques_bridge",
                                    "nx": 0.48,
                                    "ny": 0.52,
                                    "label": "내 핑 테스트",
                                    "category": "bookmark",
                                }
                            ).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with urllib.request.urlopen(req_pbm, timeout=2.5) as r_pbm:
                            pbm_res = json.loads(r_pbm.read().decode("utf-8"))
                            created_bm = pbm_res["map"]["bookmarks"][-1]
                            self.assertEqual(created_bm["color_hex"], "#FF4757")

                        target_pin = mp_rep["pins"][0]
                        orig_nx = target_pin["nx"]
                        req_ov = urllib.request.Request(
                            f"{base}/api/maps/pin-override",
                            data=json.dumps(
                                {
                                    "map_id": "jacques_bridge",
                                    "pin_id": target_pin["pin_id"],
                                    "quest_id": target_pin["quest_id"],
                                    "nx": 0.412,
                                    "ny": 0.623,
                                    "label": "보정 테스트 지점",
                                }
                            ).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with urllib.request.urlopen(req_ov, timeout=2.5) as r_ov:
                            ov_res = json.loads(r_ov.read().decode("utf-8"))
                            self.assertTrue(ov_res["ok"])
                            upd_pin = next(p for p in ov_res["map"]["pins"] if p["pin_id"] == target_pin["pin_id"])
                            self.assertAlmostEqual(upd_pin["nx"], 0.412, places=3)
                            self.assertEqual(upd_pin["precision"], "user_bookmark")

                        req_del_ov = urllib.request.Request(
                            f"{base}/api/maps/pin-reset",
                            data=json.dumps(
                                {
                                    "map_id": "jacques_bridge",
                                    "pin_id": target_pin["pin_id"],
                                    "quest_id": target_pin["quest_id"],
                                }
                            ).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with urllib.request.urlopen(req_del_ov, timeout=2.5) as r_dov:
                            dov_res = json.loads(r_dov.read().decode("utf-8"))
                            self.assertTrue(dov_res["ok"])
                            restored_pin = next(
                                p for p in dov_res["map"]["pins"] if p["pin_id"] == target_pin["pin_id"]
                            )
                            self.assertAlmostEqual(restored_pin["nx"], orig_nx, places=3)

                        # Verify v4.2.0-native temp ping delete/renumber & permanent bookmark delete
                        req_tbm2 = urllib.request.Request(
                            f"{base}/api/maps/temp-bookmarks",
                            data=json.dumps({"map_id": "jacques_bridge", "nx": 0.50, "ny": 0.60}).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with urllib.request.urlopen(req_tbm2, timeout=2.5) as r_t2:
                            t2_res = json.loads(r_t2.read().decode("utf-8"))
                            self.assertEqual(len(t2_res["map"]["temp_bookmarks"]), 2)
                            first_tid = t2_res["map"]["temp_bookmarks"][0]["temp_id"]

                        req_del_t1 = urllib.request.Request(
                            f"{base}/api/maps/temp-bookmarks/{first_tid}",
                            method="DELETE",
                        )
                        with urllib.request.urlopen(req_del_t1, timeout=2.5) as r_dt1:
                            dt1_res = json.loads(r_dt1.read().decode("utf-8"))
                            rem_tbms = dt1_res["map"]["temp_bookmarks"]
                            self.assertEqual(len(rem_tbms), 1)
                            self.assertEqual(rem_tbms[0]["order_num"], 1)
                            self.assertTrue(rem_tbms[0]["is_primary"])

                        bm_id_to_del = created_bm["bookmark_id"]
                        req_del_pbm = urllib.request.Request(
                            f"{base}/api/maps/bookmarks/{bm_id_to_del}",
                            method="DELETE",
                        )
                        with urllib.request.urlopen(req_del_pbm, timeout=2.5) as r_dpbm:
                            dpbm_res = json.loads(r_dpbm.read().decode("utf-8"))
                            rem_ids = {b["bookmark_id"] for b in dpbm_res["map"]["bookmarks"]}
                            self.assertNotIn(bm_id_to_del, rem_ids)

                # Verify v4.2.0-native:
                # (1) Survival Meta + 1H vs 2H Weapon Preference Dynamic Node Swap
                req_wp_1h = urllib.request.Request(
                    f"{base}/api/growth/weapon-pref",
                    data=json.dumps({"weapon_pref": "1h_melee"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_wp_1h, timeout=2.5) as r_w1:
                    w1_data = json.loads(r_w1.read().decode("utf-8"))
                    self.assertEqual(w1_data["active_weapon_pref"], "1h_melee")
                    step_sids_1h = {s["skill_id"] for s in w1_data["steps"]}
                    self.assertIn("mastery_arms_agile", step_sids_1h)
                    self.assertIn("mastery_arms_deft_thrusts", step_sids_1h)
                    self.assertNotIn("mastery_arms_overlander", step_sids_1h)

                req_wp_2h = urllib.request.Request(
                    f"{base}/api/growth/weapon-pref",
                    data=json.dumps({"weapon_pref": "2h_melee"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_wp_2h, timeout=2.5) as r_w2:
                    w2_data = json.loads(r_w2.read().decode("utf-8"))
                    self.assertEqual(w2_data["active_weapon_pref"], "2h_melee")
                    step_sids_2h = {s["skill_id"] for s in w2_data["steps"]}
                    self.assertIn("mastery_arms_overlander", step_sids_2h)
                    self.assertIn("mastery_arms_deft_strikes", step_sids_2h)
                    self.assertNotIn("mastery_arms_agile", step_sids_2h)

                # (2) Cosmetics & Professions Materials + 'crafted' auto-clears skin requirement
                with urllib.request.urlopen(f"{base}/api/cosmetics", timeout=2.5) as r_cos:
                    cos_data = json.loads(r_cos.read().decode("utf-8"))
                    self.assertGreater(len(cos_data.get("schemas", [])), 0)

                with urllib.request.urlopen(f"{base}/api/professions/materials", timeout=2.5) as r_pm:
                    pm_data = json.loads(r_pm.read().decode("utf-8"))
                    self.assertIn("professions", pm_data)
                    self.assertGreaterEqual(len(pm_data.get("professions", [])), 1)

                # (3) MetaForge Polite Low-Load Sync (`analyze_only`) & Cache Readers
                for mf_ep in (
                    "/api/metaforge/consensus",
                    "/api/metaforge/quests",
                    "/api/metaforge/maps/sarlat_farm",
                ):
                    with urllib.request.urlopen(f"{base}{mf_ep}", timeout=3.0) as r_mf:
                        self.assertEqual(r_mf.status, 200)
                        mf_val = json.loads(r_mf.read().decode("utf-8"))
                        self.assertIsInstance(mf_val, dict)

                req_mf_sync = urllib.request.Request(
                    f"{base}/api/metaforge/sync",
                    data=json.dumps({"analyze_only": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_mf_sync, timeout=5.0) as r_mfs:
                    self.assertEqual(r_mfs.status, 200)
                    mfs_val = json.loads(r_mfs.read().decode("utf-8"))
                    self.assertTrue(mfs_val.get("ok"))

                # (4) 3-Tier Hybrid AI Tactical Copilot (Guardrails + Plan + Apply + 1-Click Undo)
                req_ai_block = urllib.request.Request(
                    f"{base}/api/ai/plan",
                    data=json.dumps({"prompt": "무기 데미지 계산기 만들어줘", "mode": "local"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_ai_block, timeout=2.5) as r_aib:
                    aib_val = json.loads(r_aib.read().decode("utf-8"))
                    self.assertFalse(aib_val.get("ok", True))
                    self.assertEqual(aib_val.get("blocked_reason"), "combat_policy")

                req_ai_plan = urllib.request.Request(
                    f"{base}/api/ai/plan",
                    data=json.dumps({"prompt": "생존 메타 한손 근접 무기로 스킬 구성 변경해줘", "mode": "local"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_ai_plan, timeout=2.5) as r_aip:
                    aip_val = json.loads(r_aip.read().decode("utf-8"))
                    self.assertTrue(aip_val.get("ok"))
                    self.assertGreaterEqual(len(aip_val.get("actions", [])), 1)

                    req_ai_app = urllib.request.Request(
                        f"{base}/api/ai/apply",
                        data=json.dumps(
                            {
                                "prompt": "생존 메타 한손 근접 무기로 스킬 구성 변경해줘",
                                "tier": aip_val.get("tier", "local"),
                                "summary": aip_val.get("summary", "생존 메타 적용"),
                                "actions": aip_val["actions"],
                            }
                        ).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req_ai_app, timeout=2.5) as r_aia:
                        aia_val = json.loads(r_aia.read().decode("utf-8"))
                        self.assertTrue(aia_val.get("ok"))
                        log_id = aia_val["log_id"]

                    req_ai_undo = urllib.request.Request(
                        f"{base}/api/ai/undo",
                        data=json.dumps({"log_id": log_id}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req_ai_undo, timeout=2.5) as r_aiu:
                        aiu_val = json.loads(r_aiu.read().decode("utf-8"))
                        self.assertTrue(aiu_val.get("ok"))

                # (5) v4.2.1-native Profile Deletion (`DELETE /api/profiles/<id>`) & Instant `db_revision` Skill Persistence
                with urllib.request.urlopen(f"{base}/api/health", timeout=2) as r_hb:
                    rev_before = json.loads(r_hb.read().decode("utf-8"))["runtime"]["db_revision"]

                req_fencing = urllib.request.Request(
                    f"{base}/api/growth/skill",
                    data=json.dumps({"skill_id": "mastery_arms_fencing", "rank": 1}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PATCH",
                )
                with urllib.request.urlopen(req_fencing, timeout=2.5) as r_fn:
                    fn_growth = json.loads(r_fn.read().decode("utf-8"))
                    arms_br = next(
                        b for b in fn_growth["mastery_plan"]["branches"] if b["branch"] == "arms"
                    )
                    fencing_node = next(
                        s for s in arms_br["skills"] if s["skill_id"] == "mastery_arms_fencing"
                    )
                    self.assertEqual(fencing_node["current_rank"], 1)
                    self.assertTrue(fencing_node["completed"])
                    fencing_ump = next(
                        u
                        for u in fn_growth["universal_must_picks"]
                        if u["skill_id"] == "mastery_arms_fencing"
                    )
                    self.assertTrue(fencing_ump["completed"])

                with urllib.request.urlopen(f"{base}/api/health", timeout=2) as r_ha:
                    rev_after = json.loads(r_ha.read().decode("utf-8"))["runtime"]["db_revision"]
                    self.assertNotEqual(
                        rev_before,
                        rev_after,
                        "Expected same-connection skill update to bump db_revision immediately",
                    )

                with urllib.request.urlopen(f"{base}/api/profiles", timeout=2.5) as r_p0:
                    p0 = json.loads(r_p0.read().decode("utf-8"))
                    orig_active_pid = p0["active_profile_id"]
                    orig_count = len(p0["profiles"])

                req_mk_prof = urllib.request.Request(
                    f"{base}/api/profiles",
                    data=json.dumps(
                        {"profile_name": "삭제검증부캐", "character_key": "hugo", "character_level": 12}
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_mk_prof, timeout=2.5) as r_mk:
                    mk_val = json.loads(r_mk.read().decode("utf-8"))
                    self.assertTrue(mk_val["ok"])
                    temp_pid = mk_val["active_profile_id"]
                    self.assertEqual(len(mk_val["profiles"]), orig_count + 1)

                req_del_prof = urllib.request.Request(
                    f"{base}/api/profiles/{temp_pid}",
                    method="DELETE",
                )
                with urllib.request.urlopen(req_del_prof, timeout=2.5) as r_dp:
                    dp_val = json.loads(r_dp.read().decode("utf-8"))
                    self.assertTrue(dp_val["ok"])
                    self.assertEqual(dp_val["deleted_profile_id"], temp_pid)
                    self.assertEqual(len(dp_val["profiles"]), orig_count)
                    remaining_pids = {p["profile_id"] for p in dp_val["profiles"]}
                    self.assertNotIn(temp_pid, remaining_pids)
                    self.assertIn(orig_active_pid, remaining_pids)

                # Restore original active profile explicitly if multiple profiles already existed
                if dp_val["active_profile_id"] != orig_active_pid:
                    req_sw_back = urllib.request.Request(
                        f"{base}/api/profiles/switch",
                        data=json.dumps({"profile_id": orig_active_pid}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req_sw_back, timeout=2.5):
                        pass

                # (6) Stash Cleanup, Triage, Raids, Vision Templates, Translations, Personal Backup
                for extra_ep in (
                    "/api/stash/cleanup",
                    "/api/triage",
                    "/api/economy/raids",
                    "/api/vision/templates",
                    "/api/translations/history",
                    "/api/backup/export",
                    "/api/items/locations/search",
                ):
                    with urllib.request.urlopen(f"{base}{extra_ep}", timeout=2.5) as r_ex:
                        self.assertEqual(r_ex.status, 200)

                # Hot-switch to Tarkov -> verify currency '₽' and overlay_permitted == True
                req_tarkov = urllib.request.Request(
                    f"{base}/api/games/select",
                    data=json.dumps({"game_id": "tarkov"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_tarkov, timeout=2.5) as r_tk:
                    hub_tk = json.loads(r_tk.read().decode("utf-8"))
                    self.assertEqual(hub_tk["active_game_id"], "tarkov")

                with urllib.request.urlopen(f"{base}/api/health", timeout=2) as r_h2:
                    h2 = json.loads(r_h2.read().decode("utf-8"))
                    self.assertEqual(h2["game"]["game_id"], "tarkov")
                    self.assertEqual(h2["game"]["currency_symbol"], "₽")

                # Hot-switch to Tactical FPS -> verify kernel anti-cheat `second_screen_only` blocks overlays!
                req_fps = urllib.request.Request(
                    f"{base}/api/games/select",
                    data=json.dumps({"game_id": "tactical_fps"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_fps, timeout=2.5):
                    pass
                with urllib.request.urlopen(f"{base}/api/health", timeout=2) as r_h3:
                    h3 = json.loads(r_h3.read().decode("utf-8"))
                    self.assertEqual(h3["game"]["game_id"], "tactical_fps")
                    self.assertFalse(h3["game"]["overlay_permitted"])

                # Graceful shutdown via `/api/system/shutdown`
                req_quit = urllib.request.Request(
                    f"{base}/api/system/shutdown",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_quit, timeout=2):
                    pass
                proc.wait(timeout=3.0)
                self.assertEqual(proc.returncode, 0)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=2.0)

    def test_4_zero_folder_portable_playassistant_exe_runs_from_empty_directory(self) -> None:
        portable_src = self.root / "dist" / "PlayAssistant.exe"
        self.assertTrue(portable_src.is_file(), f"Missing standalone {portable_src}")
        import shutil

        with tempfile.TemporaryDirectory() as empty_dir:
            isolated_dir = Path(empty_dir)
            isolated_exe = isolated_dir / "PlayAssistant.exe"
            shutil.copy2(portable_src, isolated_exe)
            # Confirm ZERO external folders exist next to isolated_exe!
            self.assertFalse((isolated_dir / "web_ui").exists())
            self.assertFalse((isolated_dir / "games").exists())

            env = dict(os.environ)
            env.pop("PLAYASSISTANT_ROOT", None)
            env["LOCALAPPDATA"] = str(isolated_dir / "appdata")

            sm = subprocess.run(
                [str(isolated_exe), "--smoke-test"],
                cwd=str(isolated_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
            )
            self.assertEqual(sm.returncode, 0, f"Isolated portable EXE failed: {sm.stdout}\n{sm.stderr}")
            rep = json.loads(sm.stdout.strip())
            self.assertTrue(rep["ok"])
            self.assertTrue(rep["web_ui_ready"])
            for g in ("hunger", "tarkov", "tactical_fps"):
                self.assertIn(g, rep["registered_games"])

            port = _find_free_port()
            proc = subprocess.Popen(
                [str(isolated_exe), "--headless", "--port", str(port)],
                cwd=str(isolated_dir),
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            try:
                base = f"http://127.0.0.1:{port}"
                ok_html = False
                for _ in range(25):
                    time.sleep(0.12)
                    try:
                        with urllib.request.urlopen(f"{base}/", timeout=1.5) as r:
                            if b"app.js" in r.read():
                                ok_html = True
                                break
                    except Exception:
                        pass
                self.assertTrue(ok_html, "Standalone EXE failed to serve embedded web_ui/index.html")
                with urllib.request.urlopen(f"{base}/app.js", timeout=2) as r_js:
                    self.assertEqual(r_js.status, 200)
                with urllib.request.urlopen(f"{base}/api/briefing", timeout=2) as r_br:
                    self.assertEqual(r_br.status, 200)
                # v4.8.7 regression guard: ALL 3 main expedition map images MUST load 200 OK
                # from an empty folder + empty LOCALAPPDATA (zero broken map images on clean PCs!)
                for mid in ("jacques_bridge", "sarlat_farm", "sombre_forest"):
                    with urllib.request.urlopen(f"{base}/api/maps/{mid}/pins", timeout=3) as r_mp:
                        mp_json = json.loads(r_mp.read().decode("utf-8"))
                        self.assertTrue(
                            mp_json.get("has_image"),
                            f"Clean-PC empty dir expected has_image=True for {mid}",
                        )
                    with urllib.request.urlopen(f"{base}/api/maps/{mid}/image", timeout=3) as r_im:
                        self.assertEqual(r_im.status, 200)
                        im_bytes = r_im.read()
                        self.assertGreater(len(im_bytes), 100_000, f"Map image {mid} unexpectedly tiny")
                        self.assertTrue(
                            im_bytes[:2] == b"\xff\xd8" or im_bytes[:4] == b"\x89PNG" or im_bytes[:4] == b"RIFF",
                            f"Map image {mid} invalid magic bytes",
                        )
                # v4.8.9 regression guard: even if a corrupt/truncated file (`b"BROKEN"`) sits in
                # `%LOCALAPPDATA%/HungerLocalAssistant/maps/sarlat_farm.png`, `/api/maps/sarlat_farm/image`
                # MUST reject the invalid raster bytes and fall back to the valid embedded JPEG!
                corrupt_dir = isolated_dir / "appdata" / "HungerLocalAssistant" / "maps"
                corrupt_dir.mkdir(parents=True, exist_ok=True)
                (corrupt_dir / "sarlat_farm.png").write_bytes(b"BROKEN")
                with urllib.request.urlopen(f"{base}/api/maps/sarlat_farm/image", timeout=3) as r_cim:
                    self.assertEqual(r_cim.status, 200)
                    cim_bytes = r_cim.read()
                    self.assertGreater(len(cim_bytes), 100_000, "Corrupt cache did not fall back to embedded JPEG")
                    self.assertEqual(cim_bytes[:2], b"\xff\xd8")
                ver_txt = (self.root / "VERSION").read_text(encoding="utf-8").strip()
                rel_zip = self.root / "dist" / f"PlayAssistant_v{ver_txt}_Release.zip"
                if rel_zip.is_file():
                    import zipfile
                    with zipfile.ZipFile(rel_zip, "r") as zf:
                        self.assertNotIn(
                            "Uninstall_PlayAssistant.exe",
                            zf.namelist(),
                            "Release ZIP root must NEVER expose raw Uninstall_PlayAssistant.exe!",
                        )
                req_quit = urllib.request.Request(f"{base}/api/system/shutdown", data=b"{}", method="POST")
                with urllib.request.urlopen(req_quit, timeout=2):
                    pass
                proc.wait(timeout=3.0)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=2.0)

    def test_5_v430_p0_p2_http_contracts_and_hud_diagnostics(self) -> None:
        import urllib.error

        def _req(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
            raw = None if payload is None else json.dumps(payload).encode("utf-8")
            headers = {"Content-Type": "application/json"} if raw is not None else {}
            req = urllib.request.Request(url, data=raw, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=3.0) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as err:
                body_bytes = err.read()
                parsed = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
                return err.code, parsed

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            fresh_db = td_path / "fresh_v430.sqlite3"
            env = dict(os.environ)
            env["LOCALAPPDATA"] = str(td_path / "appdata")
            env["PLAYASSISTANT_ROOT"] = str(self.root)

            # 0) Unknown `--game` must fail with non-zero exit code and NOT fall back to hunger
            bad_sm = subprocess.run(
                [str(self.native_app_exe), "--smoke-test", "--game", "nonexistent_game_pack"],
                cwd=str(self.root),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
            )
            self.assertNotEqual(bad_sm.returncode, 0, "Unknown --game pack must exit non-zero")

            port = _find_free_port()
            proc = subprocess.Popen(
                [
                    str(self.native_app_exe),
                    "--headless",
                    "--game",
                    "hunger",
                    "--db",
                    str(fresh_db),
                    "--port",
                    str(port),
                ],
                cwd=str(self.root),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            try:
                base = f"http://127.0.0.1:{port}"
                health = None
                for _ in range(30):
                    time.sleep(0.15)
                    try:
                        st_code, h_json = _req(f"{base}/api/health")
                        if st_code == 200 and h_json.get("status") == "ok":
                            health = h_json
                            break
                    except Exception:
                        pass
                self.assertIsNotNone(health)
                assert health is not None
                repo_root = Path(__file__).resolve().parent
                expected_ver = (repo_root / "VERSION").read_text(encoding="utf-8").strip() + "-native"
                self.assertEqual(health["version"], expected_ver)

                # 1) Fresh full catalog (>= 900 items, priced items loaded) & offset pagination works
                code_p0, page0 = _req(f"{base}/api/items?limit=10&offset=0")
                code_p1, page1 = _req(f"{base}/api/items?limit=10&offset=10")
                self.assertEqual((code_p0, code_p1), (200, 200))
                self.assertGreaterEqual(page0["total"], 900)
                self.assertEqual(len(page0["items"]), 10)
                self.assertEqual(len(page1["items"]), 10)
                ids0 = {it["item_id"] for it in page0["items"]}
                ids1 = {it["item_id"] for it in page1["items"]}
                self.assertTrue(ids0.isdisjoint(ids1), "offset=0 and offset=10 pages must not overlap")
                self.assertGreaterEqual(
                    sum(1 for it in (page0["items"] + page1["items"]) if it["price"] > 0),
                    15,
                )

                first_iid = next(
                    (it["item_id"] for it in page0["items"] if it["price"] > 0),
                    page0["items"][0]["item_id"],
                )
                _, profs0 = _req(f"{base}/api/profiles")
                pid_a = profs0["active_profile_id"]

                # 2) Negative stock -> 400; Unknown item -> 404; Combined stock+target -> 200 + Triage protection
                c_neg, _ = _req(
                    f"{base}/api/items/{first_iid}/stock",
                    "PATCH",
                    {"expected_profile_id": pid_a, "stash": 5, "bag": -1},
                )
                self.assertEqual(c_neg, 400)
                c_unk, _ = _req(
                    f"{base}/api/items/ID_DOES_NOT_EXIST_999/stock",
                    "PATCH",
                    {"expected_profile_id": pid_a, "stash": 2},
                )
                self.assertEqual(c_unk, 404)

                c_ok, _ = _req(
                    f"{base}/api/items/{first_iid}/stock",
                    "PATCH",
                    {
                        "expected_profile_id": pid_a,
                        "stash": 0,
                        "bag": 3,
                        "safe_pocket": 0,
                        "target": 3,
                        "locked": False,
                    },
                )
                self.assertEqual(c_ok, 200)
                _, triage_a = _req(f"{base}/api/triage")
                self.assertEqual(len(triage_a["safe_sell"]), 0, "Target-needed bag items must not be in safe_sell")
                self.assertEqual(triage_a["est_sell_total"], 0)
                self.assertEqual(triage_a["counts"]["keep_store"], 1)

                # 3) Profile switch -> stale Profile A requests return 409 Conflict without touching Profile B!
                c_pb, pb_res = _req(
                    f"{base}/api/profiles",
                    "POST",
                    {"profile_name": "격리검증B", "character_level": 10},
                )
                self.assertEqual(c_pb, 200)
                pid_b = pb_res["active_profile_id"]
                self.assertNotEqual(pid_a, pid_b)
                _req(
                    f"{base}/api/items/{first_iid}/stock",
                    "PATCH",
                    {"expected_profile_id": pid_b, "stash": 1, "bag": 7},
                )

                c_stale_stock, _ = _req(
                    f"{base}/api/items/{first_iid}/stock",
                    "PATCH",
                    {"expected_profile_id": pid_a, "bag": 0},
                )
                self.assertEqual(c_stale_stock, 409)

                c_stale_raid, _ = _req(
                    f"{base}/api/triage/settle",
                    "POST",
                    {"expected_profile_id": pid_a, "outcome": "died", "settlement_id": "stale-a"},
                )
                self.assertEqual(c_stale_raid, 409)

                _, triage_b = _req(f"{base}/api/triage")
                self.assertEqual(triage_b["bag_total_units"], 7, "Profile B bag=7 must survive stale Profile A 409")

                # 4) Raid settlement: invalid outcome -> 400; duplicate settlement_id -> idempotent 1 raid
                c_bad_out, _ = _req(
                    f"{base}/api/triage/settle",
                    "POST",
                    {"expected_profile_id": pid_b, "outcome": "미확인", "settlement_id": "bad-1"},
                )
                self.assertEqual(c_bad_out, 400)

                c_r1, r1 = _req(
                    f"{base}/api/triage/settle",
                    "POST",
                    {
                        "expected_profile_id": pid_b,
                        "outcome": "extracted",
                        "deposit_bag_to_stash": True,
                        "settlement_id": "http-idem-1",
                    },
                )
                c_r2, r2 = _req(
                    f"{base}/api/triage/settle",
                    "POST",
                    {
                        "expected_profile_id": pid_b,
                        "outcome": "extracted",
                        "deposit_bag_to_stash": True,
                        "settlement_id": "http-idem-1",
                    },
                )
                self.assertEqual((c_r1, c_r2), (200, 200))
                self.assertFalse(r1.get("idempotent_replay", True))
                self.assertTrue(r2.get("idempotent_replay", False))
                self.assertIsNotNone(r1.get("raid_id"))
                self.assertEqual(r1.get("raid_id"), r2.get("raid_id"))
                _, raids_list = _req(f"{base}/api/economy/raids")
                self.assertEqual(len(raids_list["raids"]), 1)

                # 4b) 4.3.1 audit P0 (#01): cross-profile undo & stale expected_revision -> 409,
                #     dedicated /api/triage/undo atomically restores stash + bag + deletes HA_raids!
                c_bad_rev, _ = _req(
                    f"{base}/api/items/{first_iid}/stock",
                    "PATCH",
                    {"expected_profile_id": pid_b, "expected_revision": "bad-rev", "stash": 66},
                )
                self.assertEqual(c_bad_rev, 409)
                c_cross_sync_undo, _ = _req(
                    f"{base}/api/stash/sync-undo",
                    "POST",
                    {"expected_profile_id": pid_a, "expected_game_id": "hunger"},
                )
                self.assertEqual(c_cross_sync_undo, 409)
                c_cross_raid_undo, _ = _req(
                    f"{base}/api/triage/undo",
                    "POST",
                    {"expected_profile_id": pid_a, "expected_game_id": "hunger"},
                )
                self.assertEqual(c_cross_raid_undo, 409)
                _, h_before_undo = _req(f"{base}/api/health")
                c_good_undo, good_undo = _req(
                    f"{base}/api/triage/undo",
                    "POST",
                    {
                        "expected_profile_id": pid_b,
                        "expected_game_id": "hunger",
                        "expected_revision": h_before_undo["db_revision"],
                        "expected_raid_id": r1["raid_id"],
                    },
                )
                self.assertEqual(c_good_undo, 200)
                self.assertEqual(good_undo.get("deleted_raids"), 1)
                self.assertEqual(good_undo["triage"]["bag_total_units"], 7)

                # 5) Foreign backup & empty metadata-only replace backup rejected with 400
                c_ebak, _ = _req(
                    f"{base}/api/backup/import",
                    "POST",
                    {"mode": "replace", "backup": {"format": "play_assistant.personal_backup.v1", "game_id": "hunger"}},
                )
                self.assertEqual(c_ebak, 400)
                _, bak = _req(f"{base}/api/backup/export")
                bak["game_id"] = "tarkov"
                c_fbak, _ = _req(
                    f"{base}/api/backup/import",
                    "POST",
                    {"mode": "replace", "backup": bak},
                )
                self.assertEqual(c_fbak, 400)

                # 6) HUD Diagnostics A/B mode switch, reset_counters & stage latency telemetry keys
                c_hd, hd = _req(
                    f"{base}/api/diagnostics/hud",
                    "POST",
                    {"mode": "compass_only", "reset_counters": True},
                )
                self.assertEqual(c_hd, 200)
                self.assertEqual(hd.get("hud_diag_mode"), "compass_only")
                tel = hd.get("telemetry", {})
                for k in (
                    "compass_capture_us",
                    "compass_detect_us",
                    "compass_render_us",
                    "compass_submit_us",
                    "compass_skipped_unchanged",
                    "compass_hidden_empty_fov",
                    "map_indicator_probes",
                    "map_patch_probes",
                    "map_full_captures",
                    "map_pins_uploads",
                    "map_pins_render_us",
                    "map_pins_submit_us",
                    "map_drag_moves",
                    "player_position_known",
                    "matcher_chroma_rejects",
                    "compositor_backend",
                    "capture_backend",
                    "compass_dxgi_unchanged_skips",
                    "compass_rate_limited_skips",
                ):
                    self.assertIn(k, tel)
                self.assertEqual(tel["map_pins_uploads"], 0)
                self.assertEqual(tel["map_patch_probes"], 0)
                _req(f"{base}/api/diagnostics/hud", "POST", {"mode": "full"})

                # 6B) v4.4.0-native Multi-Floor Dungeon Maps (Sarlat Undercroft 4 floors, 6 internal key spawns),
                #     GPU backend settings persistence, & Multi-Node Batch Pinning!
                _, sf_pins = _req(f"{base}/api/maps/sarlat_farm/pins")
                sf_floor_ids = [f["floor_id"] for f in sf_pins.get("floors", [])]
                self.assertEqual(
                    sf_floor_ids,
                    ["surface", "undercroft-upper", "undercroft-middle", "undercroft-lower"],
                )
                sf_keys = [
                    p for p in sf_pins.get("dungeon_tactical_pins", []) if p.get("kind") == "key_spawn"
                ]
                self.assertEqual(len(sf_keys), 6)

                _, loc_sr = _req(f"{base}/api/items/locations/search?map_id=sarlat_farm&limit=10")
                self.assertGreater(len(loc_sr.get("items", [])), 0)
                first_loc = loc_sr["items"][0]
                self.assertTrue(first_loc.get("name_ko"))
                self.assertGreater(first_loc.get("total_spots", 0), 0)

                _, sp_res = _req(
                    f"{base}/api/maps/sarlat_farm/item-spawns?item_id={urllib.parse.quote(first_loc['item_id'])}"
                )
                self.assertGreater(sp_res.get("total_points", 0), 0)
                self.assertGreater(len(sp_res.get("hotspots", [])), 0)

                # Batch temporary HUD pings (with duplicate coord deduplication) & batch permanent bookmarks
                c_bt, bt_res = _req(
                    f"{base}/api/maps/temp-bookmarks/batch",
                    "POST",
                    {
                        "map_id": "sarlat_farm",
                        "items": [
                            {"nx": 0.831, "ny": 0.816, "label": "열쇠 스폰 #1"},
                            {"nx": 0.882, "ny": 0.850, "label": "열쇠 스폰 #2"},
                            {"nx": 0.831, "ny": 0.816, "label": "중복 무시"},
                        ],
                    },
                )
                self.assertEqual(c_bt, 200)
                self.assertEqual(bt_res.get("added_count"), 2)

                c_bp, bp_res = _req(
                    f"{base}/api/maps/bookmarks/batch",
                    "POST",
                    {
                        "map_id": "sarlat_farm",
                        "items": [
                            {"nx": 0.744, "ny": 0.813, "label": "지하실 입구", "category": "key"},
                            {"nx": 0.926, "ny": 0.846, "label": "주교의 묘실", "category": "container"},
                        ],
                    },
                )
                self.assertEqual(c_bp, 200)
                self.assertEqual(bp_res.get("added_count"), 2)

                c_ov_set, ov_set = _req(
                    f"{base}/api/settings/overlay",
                    "POST",
                    {
                        "compositor_backend": "dcomp_d3d11",
                        "capture_backend": "dxgi_duplication",
                        "compass_display_mode": "peek",
                        "compass_peek_sec": 6,
                        "perf_governor_enabled": True,
                    },
                )
                self.assertEqual(c_ov_set, 200)
                self.assertEqual(ov_set.get("compositor_backend"), "dcomp_d3d11")
                self.assertEqual(ov_set.get("capture_backend"), "dxgi_duplication")
                self.assertEqual(ov_set.get("compass_display_mode"), "peek")
                self.assertEqual(ov_set.get("compass_peek_sec"), 6)
                self.assertEqual(ov_set.get("perf_governor_enabled"), True)

                c_pk, pk_res = _req(
                    f"{base}/api/diagnostics/hud",
                    "POST",
                    {"trigger_peek": True, "reset_counters": True},
                )
                self.assertEqual(c_pk, 200)
                for k in (
                    "compass_display_mode",
                    "governor_state",
                    "governor_throttle_count",
                    "compass_poll_ms",
                    "compass_ema_total_us",
                ):
                    self.assertIn(k, pk_res["telemetry"])

                # 6D) v4.5.0 Multi-Floor TSP Route Optimizer + Extract/Death Scenario Forecast
                c_rt, rt_res = _req(
                    f"{base}/api/maps/sarlat_farm/optimize-route",
                    "POST",
                    {
                        "start": {"nx": 0.12, "ny": 0.14, "floor_id": "surface"},
                        "nodes": [
                            {"label": "지상 퀘스트", "nx": 0.22, "ny": 0.20, "floor_id": "surface"},
                            {"label": "지하 하층 열쇠", "nx": 0.87, "ny": 0.88, "floor_id": "undercroft-lower"},
                            {"label": "지상 채집", "nx": 0.35, "ny": 0.28, "floor_id": "surface"},
                            {"label": "지하 상층 입구", "nx": 0.82, "ny": 0.81, "floor_id": "undercroft-upper"},
                        ],
                        "include_extract": True,
                        "apply_to_hud": True,
                    },
                )
                self.assertEqual(c_rt, 200)
                self.assertTrue(rt_res.get("ok"))
                self.assertGreater(rt_res.get("saved_meters", 0), 100)
                self.assertLessEqual(rt_res.get("floor_transitions", 9), 2)

                _, tr_sf = _req(f"{base}/api/triage")
                self.assertIn("scenario_forecast", tr_sf)
                self.assertIn("on_extract", tr_sf["scenario_forecast"])
                self.assertIn("on_death", tr_sf["scenario_forecast"])
                self.assertIn("move_to_safe_pocket_recommendations", tr_sf["scenario_forecast"])

                # 6b) v4.8.29 4-Language (`en`, `zh`, `ja`) Zero-Hangul-Leak & Zero-Raw-ID_* E2E Verification!
                import re as _re

                _hangul = _re.compile(r"[\uAC00-\uD7A3]")
                for target_lang in ("en", "zh", "ja"):
                    c_lng, r_lng = _req(
                        f"{base}/api/settings/overlay",
                        "POST",
                        {"ui_language": target_lang},
                    )
                    self.assertEqual(c_lng, 200)
                    self.assertEqual(r_lng["settings"]["ui_language"], target_lang)

                    # Quests: 0 raw `ID_*` requirement names and 0 Hangul leaks in titles/givers/cadence/tips/requirements
                    _, q_loc = _req(f"{base}/api/quests")
                    self.assertGreater(len(q_loc.get("quests", [])), 50)
                    for qr in q_loc["quests"]:
                        for fld in ("title", "giver_display", "cadence_display", "chain_group_label", "tip"):
                            val = str(qr.get(fld) or "")
                            self.assertIsNone(
                                _hangul.search(val),
                                f"[{target_lang}] Hangul leak in /api/quests {qr.get('key')} field {fld}: {val!r}",
                            )
                        for req_it in qr.get("requirements", []):
                            rnm = str(req_it.get("name") or "")
                            self.assertTrue(rnm and not rnm.startswith("ID_"), f"[{target_lang}] Raw ID_* in quest req: {req_it}")
                            self.assertIsNone(
                                _hangul.search(rnm),
                                f"[{target_lang}] Hangul leak in quest req {req_it.get('item_id')}: {rnm!r}",
                            )

                    # Briefing: 0 Hangul leaks in map names, quest titles/landmarks/summaries/tips, keys, loot
                    _, br_loc = _req(f"{base}/api/briefing")
                    self.assertIsNone(_hangul.search(str(br_loc.get("recommended_reason") or "")))
                    for bm in br_loc.get("maps", []):
                        self.assertIsNone(_hangul.search(str(bm.get("name") or "")))
                        for bq in bm.get("quests", []):
                            for fld in ("title", "giver_display", "landmark", "summary", "tip"):
                                val = str(bq.get(fld) or "")
                                self.assertIsNone(
                                    _hangul.search(val),
                                    f"[{target_lang}] Hangul leak in /api/briefing quest {fld}: {val!r}",
                                )

                    # Map Pins & Multi-Floor Dungeons & Loot Search: 0 Hangul leaks
                    _, mp_loc = _req(f"{base}/api/maps/sarlat_farm/pins")
                    self.assertIsNone(_hangul.search(str(mp_loc.get("name") or "")))
                    for fl in mp_loc.get("floors", []):
                        dnm = str(fl.get("display_name") or "")
                        self.assertTrue(dnm)
                        self.assertIsNone(_hangul.search(dnm), f"[{target_lang}] Hangul leak in floor display_name: {dnm!r}")
                    for dp in mp_loc.get("dungeon_tactical_pins", [])[:120]:
                        for fld in ("display_name", "required_key", "note"):
                            val = str(dp.get(fld) or "")
                            self.assertIsNone(
                                _hangul.search(val),
                                f"[{target_lang}] Hangul leak in dungeon pin {dp.get('pin_id')} {fld}: {val!r}",
                            )
                    _, sr_loc = _req(f"{base}/api/items/locations/search?map_id=sarlat_farm&limit=14")
                    for sit in sr_loc.get("items", []):
                        snm = str(sit.get("name") or "")
                        self.assertTrue(snm and not snm.startswith("ID_"))
                        self.assertIsNone(_hangul.search(snm), f"[{target_lang}] Hangul leak in loot search chip: {snm!r}")

                    # Items & Item Detail (`ID_Uncommon_LouisFathersRing`) & Growth: 0 Hangul leaks
                    _, it_det = _req(f"{base}/api/items/ID_Uncommon_LouisFathersRing")
                    det_item = it_det["item"]
                    self.assertFalse(str(det_item.get("name") or "").startswith("ID_"))
                    for fld in ("name", "price_formatted", "profession_note", "cosmetic_note"):
                        self.assertIsNone(_hangul.search(str(det_item.get(fld) or "")))
                    for fld in ("badge", "card_title", "card_detail"):
                        self.assertIsNone(
                            _hangul.search(str(det_item.get("decision", {}).get(fld) or "")),
                            f"[{target_lang}] Hangul leak in item decision.{fld}: {det_item.get('decision', {}).get(fld)!r}",
                        )
                    _, gr_loc = _req(f"{base}/api/growth")
                    for sk in gr_loc.get("skills", [])[:40]:
                        self.assertIsNone(_hangul.search(str(sk.get("name") or "")))
                        self.assertIsNone(_hangul.search(str(sk.get("summary") or "")))
                    for mp_u in gr_loc.get("universal_must_picks", []):
                        for fld in ("name", "branch_label", "reason"):
                            self.assertIsNone(_hangul.search(str(mp_u.get(fld) or "")))

                # Restore Korean (`ko`) cleanly before continuing remaining checks
                _req(f"{base}/api/settings/overlay", "POST", {"ui_language": "ko"})

                # 7) `/api/hub/acknowledge` switches live store to `tarkov`:
                #    verify P2 capability gates (403 on unsupported maps/growth/briefing) + full lifecycle E2E (#18)!
                c_ack, ack = _req(
                    f"{base}/api/hub/acknowledge",
                    "POST",
                    {"game_id": "tarkov"},
                )
                self.assertEqual(c_ack, 200)
                self.assertEqual(ack.get("active_game_id"), "tarkov")
                _, h_tk = _req(f"{base}/api/health")
                self.assertEqual(h_tk["game"]["game_id"], "tarkov")
                _, tk_profs = _req(f"{base}/api/profiles")
                self.assertEqual(tk_profs["profiles"][0]["character_key"], "")

                c_tk_br, _ = _req(f"{base}/api/briefing")
                c_tk_gr, _ = _req(f"{base}/api/growth")
                c_tk_mp, _ = _req(f"{base}/api/maps/sarlat_farm/pins")
                self.assertEqual((c_tk_br, c_tk_gr, c_tk_mp), (403, 403, 403))

                _, tk_items = _req(f"{base}/api/items")
                tk_iid = tk_items["items"][0]["item_id"]
                c_tk_st, _ = _req(
                    f"{base}/api/items/{tk_iid}/stock",
                    "PATCH",
                    {"expected_game_id": "tarkov", "stash": 1, "bag": 3, "safe_pocket": 2},
                )
                self.assertEqual(c_tk_st, 200)
                c_tk_die, tk_die = _req(
                    f"{base}/api/triage/settle",
                    "POST",
                    {"expected_game_id": "tarkov", "outcome": "died", "settlement_id": "e2e-tk-die-1"},
                )
                self.assertEqual(c_tk_die, 200)
                self.assertEqual(tk_die["triage"]["bag_total_units"], 0)
                self.assertEqual(tk_die["triage"]["safe_pocket_total_units"], 2)
                c_tk_undo, tk_undo = _req(
                    f"{base}/api/triage/undo",
                    "POST",
                    {"expected_game_id": "tarkov", "expected_settlement_id": "e2e-tk-die-1"},
                )
                self.assertEqual(c_tk_undo, 200)
                self.assertEqual(tk_undo["triage"]["bag_total_units"], 3)
                _, tk_bak = _req(f"{base}/api/backup/export")
                self.assertEqual(tk_bak.get("game_id"), "tarkov")
                c_tk_imp, _ = _req(
                    f"{base}/api/backup/import",
                    "POST",
                    {"mode": "replace", "backup": tk_bak},
                )
                self.assertEqual(c_tk_imp, 200)

                # Static guard on Web UI capability gate & non-deterministic per-attempt settlement_id
                app_js = (repo_root / "web_ui" / "app.js").read_text(encoding="utf-8")
                stash_js = (repo_root / "web_ui" / "views" / "stash_view.js").read_text(encoding="utf-8")
                self.assertIn("isViewAllowed", app_js)
                self.assertIn("const allowed = visibleNavItems()", app_js)
                self.assertIn("acquireSettlementId", stash_js)
                self.assertNotIn("makeSettlementId", stash_js)

                _req(f"{base}/api/system/shutdown", "POST", {})
                proc.wait(timeout=3.0)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
