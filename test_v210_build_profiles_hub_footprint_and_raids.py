"""v2.1.0 Tests: Multi-Profile EXE Build Matrix, Home Smoke Test, Multi-Cell Footprint & Split Constraints, Raid Analytics."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request

from build_tools.build_exe import (
    BUILD_PROFILES,
    resolve_profiles_to_build,
    write_build_manifest,
    write_dist_scenario_launchers,
)
from build_tools.verify_home_builds import format_home_checklist_ko
from core.api_service import APP_VERSION, AssistantAPIService
from core.system_tray import TrayStateSnapshot, build_tray_menu_spec
from launcher import build_relaunch_command, run_smoke_test
from local_api import create_local_api_server
from stash_planner import plan_stash_cleanup, set_item_footprint_override
from store import Store


class BuildProfilesAndSmokeTestSuite(unittest.TestCase):
    def test_three_build_profiles_manifest_and_five_scenario_launchers(self):
        profs = resolve_profiles_to_build("all")
        self.assertEqual([p.profile_id for p in profs], ["standard", "portable", "diag"])

        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            paths = {p.output_exe_path(dist) for p in profs}
            # All 3 build profiles write to distinct, non-colliding EXE paths!
            self.assertEqual(len(paths), 3)

            bats = write_dist_scenario_launchers(dist)
            self.assertEqual(len(bats), 5)
            self.assertTrue((dist / "TEST_1_GAME_SAFETY_HUB.bat").is_file())
            self.assertTrue((dist / "TEST_2_TRAY_RESIDENT_QUIET.bat").is_file())
            self.assertTrue((dist / "TEST_4_COD_SECOND_SCREEN_SAFE.bat").is_file())

            manifest_file = write_build_manifest(
                dist,
                [{"profile_id": "standard", "exe_path": str(BUILD_PROFILES["standard"].output_exe_path(dist))}],
            )
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            self.assertEqual(len(manifest["builds"]), 1)

            checklist = format_home_checklist_ko(
                [{"profile_id": "standard", "exe": "dist/PlayAssistant/PlayAssistant.exe", "exists": False, "ok": False, "results": {}}]
            )
            self.assertIn("TEST_1_GAME_SAFETY_HUB.bat", checklist)

    def test_smoke_test_passes_across_all_three_game_packs_and_relaunch_cmd(self):
        for gid in ("hunger", "tarkov", "tactical_fps"):
            rep = run_smoke_test(gid)
            self.assertTrue(rep["ok"], msg=f"Smoke test failed for {gid}: {rep}")
            self.assertEqual(rep["active_game"], gid)
            self.assertEqual(rep["hunger_json_quests"], 48)
        # Restore active default
        run_smoke_test("hunger")

        cmd = build_relaunch_command(game_id="tarkov", open_hub=True, minimized_tray=True, port=4173)
        self.assertIn("--game", cmd)
        self.assertIn("tarkov", cmd)
        self.assertIn("--hub", cmd)
        self.assertIn("--minimized-tray", cmd)

        menu = build_tray_menu_spec(TrayStateSnapshot())
        actions = [m.action for m in menu if not m.is_separator]
        self.assertIn("open_hub", actions)


class MultiCellFootprintAndSplitConstraintTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        with self.store.db:
            self.store.db.executemany(
                """INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 1)""",
                [
                    ("ID_Scrap", "Scrap", "고철", "고철", "Generic", "Common", 20, 10, "D"),
                    ("ID_Armor_Heavy", "Heavy Coat", "중형 외투", "중형 외투", "Armor", "Common", 120, 1, "C"),
                    ("ID_Armor_Compact", "Light Vest", "경량 조끼", "경량 조끼", "Armor", "Common", 100, 1, "C"),
                ],
            )
        self.store.invalidate_caches()

    def test_multi_cell_footprint_and_full_stacks_only_constraint(self):
        # Scrap: 14 units (1 full stack of 10 = 200c + 1 partial stack of 4 = 80c)
        self.store.put("ID_Scrap", "stash", 14)
        # Heavy Coat: override to 4 grid cells (120c / 4 cells = 30c per cell!)
        # Light Vest: default Armor 2 grid cells when use_real_footprint=True (100c / 2 cells = 50c per cell!)
        self.store.put("ID_Armor_Heavy", "stash", 1)
        self.store.put("ID_Armor_Compact", "stash", 1)
        set_item_footprint_override(self.store, "ID_Armor_Heavy", 4)

        # 1. With full_stacks_only=True, the partial 4-unit Scrap tail is excluded; only the full 10-stack (1 cell) is freeable!
        plan_full_only = plan_stash_cleanup(
            self.store,
            capacity=20,
            target_free=18,
            use_real_footprint=True,
            full_stacks_only=True,
        )
        # Total occupied cells = Scrap(2*1=2) + HeavyCoat(1*4=4) + LightVest(1*2=2) = 8 cells
        self.assertEqual(plan_full_only.registered_used_slots, 8)
        by_id = {c.item_id: c for c in plan_full_only.all_candidates}
        self.assertEqual(by_id["ID_Scrap"].remove_qty, 10)
        self.assertEqual(by_id["ID_Scrap"].keep_after_qty, 4)
        self.assertEqual(by_id["ID_Armor_Heavy"].freed_slots, 4)
        self.assertEqual(by_id["ID_Armor_Heavy"].value_per_slot, 30)
        self.assertEqual(by_id["ID_Armor_Compact"].freed_slots, 2)
        self.assertEqual(by_id["ID_Armor_Compact"].value_per_slot, 50)

        # Heavy Coat (30c/cell) must rank BEFORE Light Vest (50c/cell) within tier 2 gear!
        gear_order = [c.item_id for c in plan_full_only.all_candidates if c.tier == 2]
        self.assertEqual(gear_order, ["ID_Armor_Heavy", "ID_Armor_Compact"])


class RaidAnalyticsHttpE2ETests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "raid_test.db", check_same_thread=False)
        self.service = AssistantAPIService(
            self.store,
            samples_dir=self.root / "samples",
            launcher_config_path=self.root / "launcher_config.json",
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

    def test_record_aggregate_and_delete_raids_e2e(self):
        health = self._req("GET", "/api/health")
        self.assertEqual(health["version"], APP_VERSION)
        self.assertGreaterEqual(tuple(int(x) for x in APP_VERSION.split(".")), (2, 1, 0))
        self.assertIn("capabilities", health["game"])

        self._req("POST", "/api/economy/raids", {"area": "사를라 농장", "outcome": "탈출", "revenue": 4200, "cost": 600})
        self._req("POST", "/api/economy/raids", {"area": "사를라 농장", "outcome": "탈출", "revenue": 3000, "cost": 400})
        r3 = self._req("POST", "/api/economy/raids", {"area": "어두운 숲", "outcome": "사망", "revenue": 0, "cost": 1200})

        ra = self._req("GET", "/api/economy/raids")
        s = ra["summary"]
        self.assertEqual(s["total_runs"], 3)
        self.assertEqual(s["escaped"], 2)
        self.assertEqual(s["died"], 1)
        self.assertAlmostEqual(s["survival_pct"], 66.7, places=1)
        self.assertEqual(s["total_net"], 5000)
        self.assertEqual(s["best_area"], "사를라 농장")

        # Delete the 3rd raid and verify recalculation
        del_res = self._req("DELETE", f"/api/economy/raids/{r3['raid_id']}")
        self.assertTrue(del_res["ok"])
        self.assertEqual(del_res["analytics"]["summary"]["total_runs"], 2)
        self.assertEqual(del_res["analytics"]["summary"]["survival_pct"], 100.0)


if __name__ == "__main__":
    unittest.main()
