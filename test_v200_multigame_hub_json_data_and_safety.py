"""v2.0.0 End-to-End Tests: Multi-Game Safety Gate Hub, Zero-Code-Edit Reference Packs, and JSON Dataset Parity."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request

from core.api_service import APP_VERSION, AssistantAPIService
from core.currency import format_currency
from core.decision_rules import parse_quest_tag_with_spec
from core.game_data_loader import clear_game_data_cache, load_game_json
from core.game_pack import discover_game_packs
from core.game_spec import get_game_spec, set_active_game_spec
from core.safety_gate import acknowledge_game_safety, evaluate_hub_state, is_overlay_permitted
import growth_seed
from local_api import create_local_api_server
import quest_chain_seed
import quest_map_guide
from store import Store


class JsonExternalizedDatasetParityTests(unittest.TestCase):
    def test_hunger_json_datasets_preserve_exact_counts_types_and_dag(self):
        clear_game_data_cache("hunger")
        qc_raw = load_game_json("hunger", "quest_chains.json")
        gs_raw = load_game_json("hunger", "growth_seed.json")
        mg_raw = load_game_json("hunger", "map_guides.json")

        self.assertEqual(len(qc_raw["raw_chains"]), 48)
        self.assertEqual(len(quest_chain_seed.SEED_QUEST_CHAINS), 48)
        self.assertEqual(len(quest_chain_seed.SEED_QUEST_PREREQUISITES), 47)
        self.assertIn("eloise_main", quest_chain_seed.CHAIN_GROUP_LABELS)

        self.assertEqual(len(gs_raw["living_characters"]), 6)
        self.assertEqual(len(growth_seed.LIVING_CHARACTERS), 6)
        self.assertIn("gabriel", growth_seed.LIVING_BY_KEY)
        # Nested integer tier keys and partner tuples must survive JSON round-trip
        self.assertEqual(growth_seed.PROFESSION_PAIRS["scavenger"]["partners"], ("outfitter", "metallurgist"))
        self.assertIn(150, growth_seed.PROFESSION_PAIRS["scavenger"]["materials_by_tier"])
        self.assertIsInstance(growth_seed.SEED_PREREQUISITES[0], tuple)
        self.assertIsInstance(growth_seed.PROFESSION_TIERS[0], tuple)

        self.assertEqual(set(mg_raw["expedition_maps"].keys()), {"jacques_bridge", "sarlat_farm", "sombre_forest"})
        self.assertEqual(set(quest_map_guide.EXPEDITION_MAPS.keys()), {"jacques_bridge", "sarlat_farm", "sombre_forest"})
        self.assertGreaterEqual(len(quest_map_guide.QUEST_MAP_PINS), 25)
        self.assertEqual(quest_map_guide.identify_map_id_from_text("Sarlat Farm"), "sarlat_farm")


class MultiGameReferencePacksAndSafetyGateTests(unittest.TestCase):
    def tearDown(self):
        set_active_game_spec("hunger")

    def test_hunger_tarkov_and_tactical_fps_packs_registered_with_distinct_safety_policies(self):
        packs = {p.game_id: p for p in discover_game_packs(include_templates=False)}
        self.assertIn("hunger", packs)
        self.assertIn("tarkov", packs)
        self.assertIn("tactical_fps", packs)

        hunger_spec = get_game_spec("hunger")
        tarkov_spec = get_game_spec("tarkov")
        fps_spec = get_game_spec("tactical_fps")

        # Overlay policy enforcement: Extraction games allow opt-in overlay; Kernel-AC FPS blocks overlay!
        self.assertTrue(is_overlay_permitted(hunger_spec))
        self.assertTrue(is_overlay_permitted(tarkov_spec))
        self.assertFalse(is_overlay_permitted(fps_spec))
        self.assertFalse(packs["tactical_fps"].capabilities["in_game_overlay"])
        self.assertFalse(packs["tactical_fps"].capabilities["icon_first"])

        # Currency & Quest Tag parsing works cleanly per game without touching core logic!
        self.assertEqual(format_currency(650000, tarkov_spec.currency), "650,000₽")
        self.assertEqual(format_currency(10000, fps_spec.currency), "10,000 XP")

        parsed_eft = parse_quest_tag_with_spec("[하이드아웃] 작업대 Lv.1 × 2", tarkov_spec.quest_tags)
        self.assertIsNotNone(parsed_eft)
        self.assertEqual(parsed_eft[4], 2)

        parsed_cod = parse_quest_tag_with_spec("[위장] 마스터리 · 돌격소총 골드 해금 × 10", fps_spec.quest_tags)
        self.assertIsNotNone(parsed_cod)
        self.assertEqual(parsed_cod[4], 10)

    def test_safety_disclosure_gate_requires_consent_and_supports_fast_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "launcher_config.json"
            hunger_spec = get_game_spec("hunger")

            # First run: unacknowledged -> must_show_hub is True!
            hub0 = evaluate_hub_state(active_spec=hunger_spec, config_path=cfg_path)
            self.assertTrue(hub0["must_show_hub"])
            self.assertFalse(hub0["active_acknowledged"])

            # Refusing consent raises ValueError
            with self.assertRaises(ValueError):
                acknowledge_game_safety(
                    game_id="hunger",
                    accepted_risk=False,
                    config_path=cfg_path,
                )

            # Acknowledging with skip_hub_on_startup=True enables 0-click fast-pass on subsequent launches!
            ack = acknowledge_game_safety(
                game_id="hunger",
                accepted_risk=True,
                skip_hub_on_startup=True,
                config_path=cfg_path,
            )
            self.assertTrue(ack["ok"])
            self.assertFalse(ack["hub"]["must_show_hub"])
            self.assertTrue(ack["hub"]["active_acknowledged"])

            # Switching to unacknowledged 'tarkov' pack re-triggers mandatory safety disclosure!
            tarkov_spec = get_game_spec("tarkov")
            hub_eft = evaluate_hub_state(active_spec=tarkov_spec, config_path=cfg_path)
            self.assertTrue(hub_eft["must_show_hub"])
            self.assertFalse(hub_eft["active_acknowledged"])


class MultiGameHubHttpE2ETests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.tarkov_spec = get_game_spec("tarkov")
        set_active_game_spec(self.tarkov_spec)
        self.store = Store(self.root / "tarkov_test.db", check_same_thread=False)
        self.cfg_path = self.root / "launcher_config.json"
        self.service = AssistantAPIService(
            self.store,
            spec=self.tarkov_spec,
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
        set_active_game_spec("hunger")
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

    def test_tarkov_pack_runs_full_hub_starter_bootstrap_and_triage_over_http_with_zero_core_edits(self):
        health = self._req("GET", "/api/health")
        self.assertEqual(health["version"], APP_VERSION)
        self.assertGreaterEqual(int(APP_VERSION.split(".")[0]), 2)
        self.assertEqual(health["game"]["game_id"], "tarkov")
        self.assertEqual(health["game"]["currency_symbol"], "₽")
        self.assertEqual(health["game"]["anti_cheat_name"], "BattlEye")

        hub = self._req("GET", "/api/hub")
        self.assertTrue(hub["must_show_hub"])
        self.assertTrue(hub["has_starter_catalog"])
        self.assertEqual(hub["active_item_count"], 0)

        # Acknowledge safety disclosure + auto-bootstrap Tarkov starter items in 1 click!
        ack = self._req(
            "POST",
            "/api/hub/acknowledge",
            {
                "game_id": "tarkov",
                "accepted_risk": True,
                "skip_hub_on_startup": True,
                "bootstrap_starter": True,
            },
        )
        self.assertTrue(ack["ok"])
        self.assertEqual(ack["bootstrapped_items"], 3)
        self.assertFalse(ack["hub"]["must_show_hub"])

        # Verify Tarkov items & Ruble formatting & Post-Raid Triage work seamlessly!
        ledx = self._req("GET", "/api/items/eft_ledx")["item"]
        self.assertEqual(ledx["price_formatted"], "650,000₽")

        self._req("PATCH", "/api/items/eft_bolts/stock", {"bag": 2})
        triage = self._req("GET", "/api/triage")
        self.assertEqual(triage["bag_item_types"], 1)
        self.assertEqual(triage["bag_total_units"], 2)
        self.assertEqual(triage["safe_sell_total_formatted"], "56,000₽")


if __name__ == "__main__":
    unittest.main()
