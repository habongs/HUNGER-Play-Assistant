"""Unit & integration tests for v1.1.0: SharedFrameBroker, GamePack/Preflight, Post-Raid Triage, and EXE builder."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

import numpy as np

from core import (
    SharedFrameBroker,
    build_post_raid_triage,
    deposit_bag_to_stash,
    discover_game_packs,
    run_preflight_check,
)
from build_tools.build_exe import build_command
from local_api import create_local_api_server
from store import Store


def _seed_triage_store(tmp_dir: str) -> Store:
    db_path = Path(tmp_dir) / "v110.sqlite3"
    items_json = Path(tmp_dir) / "items_db.json"
    items_json.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "items": [
                    {
                        "id": "ID_Food_FreshEgg",
                        "en": "Fresh Egg",
                        "ko": "신선한 달걀",
                        "category": "Food",
                        "rarity": "Common",
                        "base_price": 120,
                        "max_stack": 5,
                        "tier": "C",
                        "quests": ["[메인] 가르동 · 가르동의 책략 ×5"],
                    },
                    {
                        "id": "ID_Key_Bronze",
                        "en": "Bronze Key",
                        "ko": "청동 열쇠",
                        "category": "Keys",
                        "rarity": "Rare",
                        "base_price": 800,
                        "max_stack": 1,
                        "tier": "B",
                        "quests": [],
                    },
                    {
                        "id": "ID_Trinket_SilverCup",
                        "en": "Silver Cup",
                        "ko": "은잔",
                        "category": "Trinkets",
                        "rarity": "Rare",
                        "base_price": 2500,
                        "max_stack": 1,
                        "tier": "A",
                        "quests": [],
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    store = Store(db_path, check_same_thread=False)
    store.import_items(items_json)
    return store


class SharedFrameBrokerTests(unittest.TestCase):
    def test_ttl_frame_cache_layout_cache_and_hover_busy(self):
        frame = np.full((64, 64, 3), 120, dtype=np.uint8)
        capture_calls = 0
        analyze_calls = 0

        def mock_capture(_bounds):
            nonlocal capture_calls
            capture_calls += 1
            return frame

        def mock_analyze(_bgr):
            nonlocal analyze_calls
            analyze_calls += 1
            return {"cells": 18}

        broker = SharedFrameBroker(mock_capture, ttl_sec=1.0)
        bounds = (0, 0, 1920, 1080)

        snap1 = broker.get_frame(100, bounds)
        snap2 = broker.get_frame(100, bounds)
        self.assertIsNotNone(snap1)
        self.assertIsNotNone(snap2)
        assert snap1 is not None and snap2 is not None
        self.assertFalse(snap1.from_cache)
        self.assertTrue(snap2.from_cache)
        self.assertEqual(capture_calls, 1)

        res1, hit1 = broker.get_or_analyze_layout(snap1, mock_analyze, engine_version=1)
        res2, hit2 = broker.get_or_analyze_layout(snap2, mock_analyze, engine_version=1)
        self.assertFalse(hit1)
        self.assertTrue(hit2)
        self.assertEqual(res1, res2)
        self.assertEqual(analyze_calls, 1)

        # Hover busy coordination
        self.assertFalse(broker.is_hover_busy())
        broker.mark_hover_busy(0.5)
        self.assertTrue(broker.is_hover_busy())
        broker.clear_hover_busy()
        self.assertFalse(broker.is_hover_busy())

        st = broker.stats()
        self.assertEqual(st["captures"], 1)
        self.assertEqual(st["frame_cache_hits"], 1)
        self.assertEqual(st["layout_cache_hits"], 1)


class GamePackPreflightAndExeTests(unittest.TestCase):
    def test_discover_game_packs_and_build_command(self):
        live_packs = discover_game_packs(include_templates=False)
        self.assertIn("hunger", [p.game_id for p in live_packs])
        self.assertNotIn("template_game", [p.game_id for p in live_packs])

        all_packs = discover_game_packs(include_templates=True)
        self.assertIn("template_game", [p.game_id for p in all_packs])

        cmd = build_command(onefile=False, console=False, name="PlayAssistant")
        self.assertIn("PyInstaller", cmd)
        self.assertIn("--windowed", cmd)
        self.assertTrue(any(part.endswith("launcher.py") for part in cmd))


class PostRaidTriageAndAPITests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = _seed_triage_store(self._tmp.name)
        # Activate Gardon's Gambit (needs 5 Fresh Eggs); stash has 3, bag has 2 -> turn_in_ready!
        qkey = next(iter(self.store.planner.journal().keys()))
        self.store.planner.set_state(qkey, "in_progress")
        self.store.put("ID_Food_FreshEgg", "stash", 3)
        self.store.put("ID_Food_FreshEgg", "bag", 2)
        # Bronze Key in bag -> keep_store (protected category)
        self.store.put("ID_Key_Bronze", "bag", 1)
        # Silver Cup in bag (qty 2) -> safe_sell (2 * 2500 = 5,000동)
        self.store.put("ID_Trinket_SilverCup", "bag", 2)

        self.server = create_local_api_server(self.store, host="127.0.0.1", port=0)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self):
        self.server.assistant_service.close()
        self.server.shutdown()
        self.server.server_close()
        self.store.db.close()
        self._tmp.cleanup()

    def _req(self, method: str, path: str, payload: dict | None = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_triage_classification_deposit_and_preflight_api(self):
        status, triage = self._req("GET", "/api/triage")
        self.assertEqual(status, 200)
        self.assertEqual(triage["counts"]["turn_in_ready"], 1)
        self.assertEqual(triage["counts"]["keep_store"], 1)
        self.assertEqual(triage["counts"]["safe_sell"], 1)
        self.assertEqual(triage["safe_sell_total_value"], 5000)

        # Deposit only keep/turn-in buckets -> Fresh Egg (3+2=5) & Bronze Key (1) move to stash; Silver Cup stays in bag!
        status, dep = self._req("POST", "/api/triage/deposit", {"only_keep_buckets": True})
        self.assertEqual(status, 200)
        self.assertEqual(dep["moved_types"], 2)
        self.assertEqual(dep["moved_units"], 3)
        self.assertEqual(self.store.count("ID_Food_FreshEgg", "stash"), 5)
        self.assertEqual(self.store.count("ID_Food_FreshEgg", "bag"), 0)
        self.assertEqual(self.store.count("ID_Key_Bronze", "stash"), 1)
        self.assertEqual(self.store.count("ID_Trinket_SilverCup", "bag"), 2)

        # Preflight & multi-game packs API
        status, pf = self._req("GET", "/api/preflight")
        self.assertEqual(status, 200)
        self.assertEqual(pf["game_id"], "hunger")
        self.assertTrue(len(pf["checks"]) >= 4)

        status, games = self._req("GET", "/api/games?include_templates=1")
        self.assertEqual(status, 200)
        self.assertEqual(games["active_game_id"], "hunger")
        self.assertIn("template_game", [p["game_id"] for p in games["packs"]])


if __name__ == "__main__":
    unittest.main()
