"""Unit & HTTP E2E tests for v1.3.0: Win32 System Tray, Tactical ICO asset, LauncherConfig, and Translation Rollback."""

from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
import urllib.request

from build_tools.build_exe import build_command
from core.api_service import APP_VERSION, AssistantAPIService
from core.game_pack import load_launcher_config, save_launcher_config
from core.icon_asset import build_tactical_ico_bytes, ensure_exe_icon_file, render_tactical_emblem_png
from core.system_tray import (
    SystemTrayController,
    TrayStateSnapshot,
    build_tray_menu_spec,
    build_tray_tooltip,
)
from launcher import resolve_launch_options
from local_api import create_local_api_server
from store import Store


class IconAssetAndExeBuildTests(unittest.TestCase):
    def test_png_and_multi_res_ico_generation_and_pyinstaller_icon_flag(self):
        png_idle = render_tactical_emblem_png(32, active=False)
        png_active = render_tactical_emblem_png(32, active=True)
        self.assertTrue(png_idle.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertTrue(png_active.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertNotEqual(png_idle, png_active)

        ico = build_tactical_ico_bytes((16, 32, 48, 64))
        reserved, ico_type, count = struct.unpack("<HHH", ico[:6])
        self.assertEqual((reserved, ico_type, count), (0, 1, 4))

        with tempfile.TemporaryDirectory() as tmp:
            ico_file = ensure_exe_icon_file(Path(tmp) / "sub" / "play_assistant.ico")
            self.assertTrue(ico_file.is_file())
            self.assertGreater(ico_file.stat().st_size, 400)

        cmd = build_command(onefile=False, console=False, name="PlayAssistant")
        self.assertIn("--icon", cmd)
        self.assertIn("core.system_tray", cmd)
        self.assertIn("core.translation_rollback", cmd)


class SystemTrayMenuAndLifecycleTests(unittest.TestCase):
    def test_tray_menu_spec_tooltip_and_action_dispatch(self):
        snap = TrayStateSnapshot(
            game_id="hunger",
            game_name="HUNGER",
            profile_tag="가브리엘 Lv.12",
            dashboard_url="http://127.0.0.1:4173",
            overlay_on=True,
            mini_bar_visible=False,
            hotkey_hud_on=True,
            available_games=(("hunger", "HUNGER"), ("arc_demo", "ARC Demo")),
        )
        tip = build_tray_tooltip(snap)
        self.assertIn("HUNGER Play Assistant", tip)
        self.assertIn("오버레이 ON", tip)
        self.assertLessEqual(len(tip), 127)

        menu = build_tray_menu_spec(snap)
        by_action = {m.action: m for m in menu if not m.is_separator and m.action != "select_game"}
        self.assertTrue(by_action["toggle_overlay"].checked)
        self.assertFalse(by_action["toggle_mini_bar"].checked)
        self.assertTrue(by_action["toggle_hotkey_hud"].checked)
        self.assertIn("quit", by_action)

        game_items = [m for m in menu if m.action == "select_game"]
        self.assertEqual(len(game_items), 2)
        self.assertTrue(game_items[0].checked)
        self.assertFalse(game_items[1].checked)
        self.assertEqual(game_items[1].arg, "arc_demo")

        dispatched: list[tuple[str, str]] = []
        ctrl = SystemTrayController(
            snapshot_provider=lambda: snap,
            on_action=lambda act, arg: dispatched.append((act, arg)),
        )
        ctrl.trigger_action("toggle_mini_bar", "")
        self.assertEqual(dispatched, [("toggle_mini_bar", "")])
        self.assertEqual(ctrl.action_queue.get_nowait(), ("toggle_mini_bar", ""))

        if os.name == "nt":
            started = ctrl.start()
            try:
                if started:
                    self.assertTrue(ctrl.is_running)
                    ctrl.update_snapshot()
            finally:
                ctrl.stop()
                self.assertFalse(ctrl.is_running)


class LauncherConfigAndCliResolutionTests(unittest.TestCase):
    def test_launcher_config_persistence_and_cli_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "launcher_config.json"
            default_cfg = load_launcher_config(cfg_path)
            self.assertEqual(default_cfg.active_game_id, "hunger")
            self.assertEqual(default_cfg.port, 39421)
            self.assertFalse(default_cfg.start_minimized_to_tray)

            saved = save_launcher_config(
                active_game_id="hunger",
                port=4288,
                start_minimized_to_tray=True,
                config_path=cfg_path,
            )
            self.assertTrue(saved.start_minimized_to_tray)
            self.assertEqual(saved.port, 4288)

            with self.assertRaises(ValueError):
                save_launcher_config(active_game_id="nonexistent_game_999", config_path=cfg_path)

            opts = resolve_launch_options([], config_path=cfg_path)
            self.assertEqual(opts.game, "hunger")
            self.assertEqual(opts.port, 4288)
            self.assertTrue(opts.minimized_tray)

            opts_cli = resolve_launch_options(["--port", "4399"], config_path=cfg_path)
            self.assertEqual(opts_cli.port, 4399)
            self.assertTrue(opts_cli.minimized_tray)

            # --smoke-test --game tactical_fps must NEVER overwrite saved active_game_id
            opts_smoke = resolve_launch_options(["--smoke-test", "--game", "tactical_fps"], config_path=cfg_path)
            self.assertTrue(opts_smoke.smoke_test)
            self.assertEqual(opts_smoke.game, "tactical_fps")
            self.assertEqual(load_launcher_config(cfg_path).active_game_id, "hunger")


class TranslationRollbackAndRestApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "test.db", check_same_thread=False)

        items_json = self.root / "items_db.json"
        items_json.write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "id": "ID_Flour",
                            "en": "Flour",
                            "ko": "밀가루(기본)",
                            "category": "Materials",
                            "rarity": "Common",
                            "base_price": 120,
                            "max_stack": 5,
                            "tier": "C",
                            "quests": [],
                        },
                        {
                            "id": "ID_FreshEgg",
                            "en": "Fresh Egg",
                            "ko": "신선한 달걀(기본)",
                            "category": "Food",
                            "rarity": "Common",
                            "base_price": 200,
                            "max_stack": 5,
                            "tier": "B",
                            "quests": [],
                        },
                        {
                            "id": "ID_HungerCore",
                            "en": "Hunger Core",
                            "ko": "헝거 핵(기본)",
                            "category": "Materials",
                            "rarity": "Rare",
                            "base_price": 1800,
                            "max_stack": 1,
                            "tier": "S",
                            "quests": [],
                        },
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.store.import_items(items_json)
        self.store.put("ID_HungerCore", "stash", 7)

        # Simulate 3 sequential Korean patches
        with self.store.db:
            # Patch 1
            self.store.db.execute("UPDATE items SET ko='고운 밀가루' WHERE id='ID_Flour'")
            self.store.db.execute(
                "INSERT INTO translation_history(id, old, new, hash) VALUES(?,?,?,?)",
                ("ID_Flour", "밀가루(기본)", "고운 밀가루", "sha1111111111111"),
            )
            self.store.alias("ID_Flour", "고운 밀가루")

            # Patch 2
            self.store.db.execute("UPDATE items SET ko='싱싱한 달걀' WHERE id='ID_FreshEgg'")
            self.store.db.execute(
                "INSERT INTO translation_history(id, old, new, hash) VALUES(?,?,?,?)",
                ("ID_FreshEgg", "신선한 달걀(기본)", "싱싱한 달걀", "sha2222222222222"),
            )
            self.store.db.execute("UPDATE items SET ko='헝거 코어' WHERE id='ID_HungerCore'")
            self.store.db.execute(
                "INSERT INTO translation_history(id, old, new, hash) VALUES(?,?,?,?)",
                ("ID_HungerCore", "헝거 핵(기본)", "헝거 코어", "sha2222222222222"),
            )

            # Patch 3 (mistranslation: 헝거 -> 허기!)
            self.store.db.execute("UPDATE items SET ko='허기 코어' WHERE id='ID_HungerCore'")
            self.store.db.execute(
                "INSERT INTO translation_history(id, old, new, hash) VALUES(?,?,?,?)",
                ("ID_HungerCore", "헝거 코어", "허기 코어", "sha3333333333333"),
            )
            self.store.set("loc_hash", "sha3333333333333")
        self.store.invalidate_caches()

        self.cfg_path = self.root / "launcher_config.json"
        self.service = AssistantAPIService(
            self.store,
            samples_dir=self.root / "samples",
            launcher_config_path=self.cfg_path,
        )
        self.server = create_local_api_server(self.service, host="127.0.0.1", port=0)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.service.close()
        self.store.db.close()
        self.tmp.cleanup()

    def _req(self, method: str, path: str, payload: dict | None = None) -> dict:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_translation_history_undo_restore_reset_and_game_select_e2e(self):
        health = self._req("GET", "/api/health")
        self.assertEqual(health["version"], APP_VERSION)

        # 1. Inspect initial 3 translation batches
        hist = self._req("GET", "/api/translations/history")
        self.assertEqual(hist["batch_count"], 3)
        self.assertEqual(hist["customized_count"], 3)
        self.assertEqual(hist["batches"][0]["sha"], "sha3333333333333")

        # 2. Undo latest mistranslation batch (Patch 3: 허기 코어 -> 헝거 코어)
        r1 = self._req("POST", "/api/translations/rollback", {"mode": "undo_latest"})
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["reverted_items"], 1)
        self.assertEqual(r1["active_loc_hash"], "sha2222222222222")
        core_item = self._req("GET", "/api/items/ID_HungerCore")["item"]
        self.assertEqual(core_item["ko"], "헝거 코어")

        # 3. Restore to Patch 1 point-in-time (undoes Patch 2 across both Egg and Core)
        r2 = self._req(
            "POST",
            "/api/translations/rollback",
            {"mode": "restore_to", "target_sha": "sha1111111111111"},
        )
        self.assertEqual(r2["reverted_items"], 2)
        self.assertEqual(r2["history"]["batch_count"], 1)
        self.assertEqual(self._req("GET", "/api/items/ID_FreshEgg")["item"]["ko"], "신선한 달걀(기본)")
        self.assertEqual(self._req("GET", "/api/items/ID_Flour")["item"]["ko"], "고운 밀가루")

        # 4. Reset all items back to base catalog names while preserving personal stash inventory!
        r3 = self._req("POST", "/api/translations/rollback", {"mode": "reset_base"})
        self.assertEqual(r3["reverted_items"], 1)
        self.assertEqual(r3["history"]["batch_count"], 0)
        self.assertEqual(r3["history"]["customized_count"], 0)
        self.assertEqual(self._req("GET", "/api/items/ID_Flour")["item"]["ko"], "밀가루(기본)")
        self.assertEqual(self.store.count("ID_HungerCore", "stash"), 7)

        # Historical alias search still resolves!
        resolved = [r["id"] for r in self.store.search("고운 밀가루")]
        self.assertIn("ID_Flour", resolved)

        # 5. Game pack & tray startup preference selection API
        g_sel = self._req(
            "POST",
            "/api/games/select",
            {"game_id": "hunger", "start_minimized_to_tray": True},
        )
        self.assertTrue(g_sel["ok"])
        self.assertFalse(g_sel["requires_restart"])
        self.assertTrue(g_sel["launcher_config"]["start_minimized_to_tray"])
        self.assertTrue(load_launcher_config(self.cfg_path).start_minimized_to_tray)


if __name__ == "__main__":
    unittest.main()
