"""Comprehensive offline unit & integration tests for v3.3.0:
  - MetaForge polite collector extension: Quests (EN+KO), Needed Items & Container Drop Probabilities,
    and Expedition Maps + Multi-Floor Dungeons + Non-Combat Pin filtering (`AGENTS.md` Rule #2).
  - Safe non-destructive Local Play Assistant DB refresher (`core/metaforge_db_sync.py`, `AGENTS.md` Rule #3):
    updates master items/prices/stacks/quest tags & `loot_sources` container probabilities while
    preserving 100% of personal tables (`HA_UserProfile`, `HA_StashInventory`, `HA_ProfilePreference`,
    `HA_UserQuestProgress`, `HA_MapBookmark`, `HA_CustomItem`) and existing Korean patch translations (`ko`).
  - Local REST API endpoints: `GET /api/metaforge/maps/<map_id>`, `GET /api/metaforge/quests`,
    and `POST /api/metaforge/sync` (`analyze_only=True, sync_app_db=True`).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

from core.ai_commander import apply_command_plan, parse_local_command
from core.api_service import AssistantAPIService
from core.metaforge_analyzer import analyze_metaforge_consensus
from core.metaforge_collector import (
    MetaForgeStore,
    PoliteFetchConfig,
    PoliteMetaForgeCollector,
)
from core.metaforge_db_sync import METAFORGE_LOOT_SOURCE_LABEL, sync_metaforge_to_local_assistant_db
from local_api import create_local_api_server
from store import Store
from test_v320_metaforge_collector_and_analyzer import _sample_masteries_payload, _wrap_sveltekit


def _sample_quests_en() -> dict:
    return {
        "quests": {
            "givers": [
                {"slug": "eloise", "name": "Eloise", "order": 0},
                {"slug": "piro", "name": "Piro", "order": 1},
            ],
            "quests": [
                {
                    "gid": "Quest.Eloise.Q01",
                    "slug": "making-dough",
                    "name": "Making Dough",
                    "giver": "eloise",
                    "kind": "story",
                    "difficulty": "easy",
                    "line": "eloise-questline01",
                    "linePos": 2,
                    "order": 1,
                    "blurb": "Find 10 Flour for Eloise.",
                    "handIn": "Return to Eloise.",
                    "requires": ["Quest.Eloise.Q00"],
                    "unlocks": ["Quest.Eloise.Q02"],
                    "maps": ["sarlat-farm"],
                    "stages": [[{"id": "S1", "text": "Find 10x Flour.", "count": 10, "item": "flour"}]],
                    "rewards": [{"kind": "currency", "name": "Money", "qty": 100}],
                },
                {
                    "gid": "Quest.Piro.Q02",
                    "slug": "bitter-medicine",
                    "name": "Bitter Medicine",
                    "giver": "piro",
                    "kind": "story",
                    "difficulty": "hard",
                    "line": "piro-questline",
                    "linePos": 3,
                    "order": 2,
                    "blurb": "Bring 1 Arsenic.",
                    "handIn": "Return to Piro.",
                    "requires": [],
                    "unlocks": [],
                    "maps": ["jacques-bridge"],
                    "stages": [[{"id": "S2", "text": "Find 1x Arsenic.", "count": 1, "item": "arsenic"}]],
                    "rewards": [],
                },
                {
                    "gid": "Quest.Eloise.DQ02",
                    "slug": "clean-water",
                    "name": "Clean Water",
                    "giver": "eloise",
                    "kind": "daily",
                    "difficulty": "medium",
                    "line": None,
                    "linePos": None,
                    "order": 2,
                    "blurb": "Find 3 Distilled Water.",
                    "handIn": "Return to Eloise.",
                    "requires": [],
                    "unlocks": [],
                    "maps": [],
                    "stages": [[{"id": "S3", "text": "Find 3x Distilled Water.", "count": 3, "item": "distilled-water"}]],
                    "rewards": [],
                },
            ],
            "items": {},
        }
    }


def _sample_quests_ko() -> dict:
    base = _sample_quests_en()
    base["quests"]["quests"][0]["blurb"] = "엘루아즈를 위해 밀가루 10개를 찾으세요."
    base["quests"]["quests"][0]["handIn"] = "엘루아즈에게 돌아가기."
    base["quests"]["quests"][1]["blurb"] = "비소 1개를 가져오세요."
    base["quests"]["quests"][1]["handIn"] = "피로에게 돌아가기."
    base["quests"]["quests"][2]["blurb"] = "증류수 3개를 찾으세요."
    base["quests"]["quests"][2]["handIn"] = "엘루아즈에게 돌아가기."
    return base


def _sample_needed_items() -> dict:
    return {
        "keep": {
            "givers": [{"slug": "eloise", "name": "Eloise", "order": 0}],
            "quests": [
                {"gid": "Quest.Eloise.Q01", "slug": "making-dough", "name": "Making Dough", "giver": "eloise", "kind": "story"},
                {"gid": "Quest.Piro.Q02", "slug": "bitter-medicine", "name": "Bitter Medicine", "giver": "piro", "kind": "story"},
                {"gid": "Quest.Eloise.DQ02", "slug": "clean-water", "name": "Clean Water", "giver": "eloise", "kind": "daily"},
            ],
            "keep": [
                {"item": "flour", "quests": [{"quest": "Quest.Eloise.Q01", "qty": 10, "repeatable": False}]},
                {"item": "arsenic", "quests": [{"quest": "Quest.Piro.Q02", "qty": 1, "repeatable": False}]},
                {"item": "distilled-water", "quests": [{"quest": "Quest.Eloise.DQ02", "qty": 3, "repeatable": True}]},
            ],
            "items": {
                "flour": {"slug": "flour", "name": "Flour", "tab": "food-and-drink", "sub": "food", "rarity": "common", "value": 95, "stack": 10},
                "arsenic": {"slug": "arsenic", "name": "Arsenic", "tab": "materials", "sub": "crafting", "rarity": "epic", "value": 420, "stack": 10},
                "distilled-water": {"slug": "distilled-water", "name": "Distilled Water", "tab": "food-and-drink", "sub": "drink", "rarity": "uncommon", "value": 180, "stack": 5},
            },
            "sources": {
                "arsenic": {"slug": "large-medical-chest", "name": "Large Medical Chest", "perOpening": 0.1051, "kind": "container"},
                "flour": {"slug": "flour-sack", "name": "Flour Sack", "perOpening": 0.45, "kind": "container"},
                # Creature drop must NOT be synced as a container drop source
                "bloat-spine": {"slug": "bloat", "name": "Bloat", "perOpening": 0.58, "kind": "creature"},
            },
        }
    }


def _sample_map_root() -> dict:
    return {
        "maps": [
            {
                "gid": "Map01",
                "slug": "sarlat-farm",
                "name": "Sarlat Farm",
                "kind": "expedition",
                "points": 4,
                "counts": {"containers": 2, "lockedDoors": 1, "dirigibles": 1, "gathering": 1, "creatures": 1},
                "dungeons": [
                    {
                        "key": "undercroft",
                        "name": "The Undercroft",
                        "floors": [{"key": "upper", "name": "Undercroft upper"}, {"key": "lower", "name": "Undercroft lower"}],
                    }
                ],
            }
        ]
    }


def _sample_map_sarlat_json() -> str:
    return json.dumps(
        {
            "version": "52195-20261216-sarlat-farm",
            "map": {"slug": "sarlat-farm", "name": "Sarlat Farm", "width": 4096, "height": 4096, "metresPerPx": 0.2441},
            "categories": [
                {
                    "key": "hg-navigation",
                    "name": "Navigation",
                    "subs": [
                        {"key": "hg-extraction-dirigibles", "name": "Extraction point", "count": 1},
                        {"key": "hg-lock-locked-doors", "name": "Locked door", "count": 1},
                    ],
                },
                {
                    "key": "hg-loot",
                    "name": "Loot",
                    "subs": [{"key": "hg-loot-large-medical-chest", "name": "Large Medical Chest", "count": 2}],
                },
                {
                    "key": "hg-quest",
                    "name": "Quests",
                    "subs": [{"key": "hg-quest-making-dough", "name": "Making Dough", "count": 1}],
                },
                {
                    "key": "hg-creatures",
                    "name": "Creatures",
                    "subs": [{"key": "hg-creatures-bloat", "name": "Bloat", "count": 1}],
                },
            ],
            "subs": [
                "hg-extraction-dirigibles",
                "hg-lock-locked-doors",
                "hg-loot-large-medical-chest",
                "hg-quest-making-dough",
                "hg-creatures-bloat",
            ],
            "names": ["North Road Dirigible", "Bronze Door", "Large Medical Chest", "Flour Mill", "Bloat Spawn"],
            "pins": [
                ["p_ext", 512.0, 2048.0, 0, 0],
                ["p_lock", 1024.0, 1024.0, 1, 1],
                ["p_med1", 2048.0, 2048.0, 2, 2],
                ["p_med2", 3400.0, 3500.0, 2, 2, 2],
                ["p_q1", 1500.0, 1800.0, 3, 3],
                ["p_mob", 2500.0, 2500.0, 4, 4],
            ],
            "labels": [{"text": "Garnier's Windmill", "lat": 1024.0, "lng": 1228.8}],
            "dungeons": [
                {
                    "key": "undercroft",
                    "name": "The Undercroft",
                    "box": [3082, 3027, 3863, 3872],
                    "floors": [{"key": "upper", "name": "Undercroft upper"}, {"key": "lower", "name": "Undercroft lower"}],
                }
            ],
        },
        ensure_ascii=False,
    )


def _build_mock_transport():
    mastery_json = _wrap_sveltekit(_sample_masteries_payload())
    db_json = _wrap_sveltekit(
        {
            "list": {
                "rows": [
                    {"slug": "flour", "name": "Flour", "tab": "food-and-drink", "sub": "food", "rarity": "common", "value": 95, "stack": 10},
                    {"slug": "arsenic", "name": "Arsenic", "tab": "materials", "sub": "crafting", "rarity": "epic", "value": 420, "stack": 10},
                    {"slug": "distilled-water", "name": "Distilled Water", "tab": "food-and-drink", "sub": "drink", "rarity": "uncommon", "value": 180, "stack": 5},
                ]
            }
        }
    )
    quests_en = _wrap_sveltekit(_sample_quests_en())
    quests_ko = _wrap_sveltekit(_sample_quests_ko())
    needed_json = _wrap_sveltekit(_sample_needed_items())
    map_root = _wrap_sveltekit(_sample_map_root())
    map_sarlat = _sample_map_sarlat_json()
    builds_empty = _wrap_sveltekit({"builds": [], "splits": {}, "totalPages": 1})
    loadouts_empty = _wrap_sveltekit({"loadouts": [], "splits": {}, "totalPages": 1})
    calls: list[str] = []

    def transport(url: str, headers: dict[str, str], timeout: float):
        calls.append(url)
        if url.endswith("api.metaforge.app/robots.txt"):
            return 404, {}, ""
        if url.endswith("/robots.txt"):
            return 200, {"etag": '"r1"'}, "User-agent: *\nAllow: /\n"
        if "ko/masteries" in url or "masteries/__data.json" in url:
            return 200, {"etag": '"m1"'}, mastery_json
        if "database/all" in url:
            return 200, {"etag": '"db1"'}, db_json
        if "ko/quests/__data.json" in url:
            return 200, {"etag": '"qk1"'}, quests_ko
        if "quests/__data.json" in url:
            return 200, {"etag": '"qe1"'}, quests_en
        if "needed-items/__data.json" in url:
            return 200, {"etag": '"ni1"'}, needed_json
        if "hunger/map/__data.json" in url:
            return 200, {"etag": '"mr1"'}, map_root
        if "api.metaforge.app/hunger/map/sarlat-farm" in url:
            return 200, {"etag": '"ms1"'}, map_sarlat
        if "mastery-builds" in url:
            return 200, {"etag": '"mb1"'}, builds_empty
        if "loadouts" in url:
            return 200, {"etag": '"lo1"'}, loadouts_empty
        return 404, {}, ""

    return transport, calls


class TestV330MetaForgeQuestsMapsAndDbSync(unittest.TestCase):
    def test_collect_quests_maps_and_safe_non_destructive_db_sync(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mf_store = MetaForgeStore(Path(td) / "mf.sqlite3")
            app_store = Store(Path(td) / "hunger.sqlite3")
            try:
                # 1. Seed existing personal data & Korean-patched item in local app_store
                with app_store.db:
                    app_store.db.execute(
                        "INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                        (
                            "ID_Food_Flour",
                            "Flour",
                            "한패_고급밀가루",  # MUST be preserved by DB sync!
                            "밀가루",
                            "Consumables",
                            "Common",
                            70,  # outdated price -> should update to 95
                            5,   # outdated stack -> should update to 10
                            "B",
                            json.dumps(["[메인] 엘루아즈 · 반죽 만들기 × 10"], ensure_ascii=False),
                        ),
                    )
                app_store.put("ID_Food_Flour", "stash", 7)
                app_store.put("ID_Food_Flour", "bag", 2)
                app_store.save_pref("ID_Food_Flour", 15, True, False)
                app_store.planner.set_state("[메인] 엘루아즈 · 반죽 만들기", "in_progress")
                with app_store.db:
                    app_store.db.execute(
                        """
                        INSERT INTO HA_MapBookmark(profile_id, map_key, floor_level, category, label, pos_x, pos_y)
                        VALUES (?, 'sarlat_farm', 0, 'extract', '내 단골 탈출구', 0.5, 0.2)
                        """,
                        (app_store.active_profile_id,),
                    )
                    # User-imported custom loot source must NOT be deleted!
                    app_store.db.execute(
                        "INSERT INTO loot_sources VALUES('ID_Food_Flour', '내 메모 위치', '부엌 선반', 0.25, 'USER_MEMO', 'v1')"
                    )
                # User-added custom item via AI copilot (`HA_CustomItem`) must remain intact!
                svc_tmp = AssistantAPIService(app_store)
                try:
                    plan = parse_local_command(app_store, "새 아이템 '신규 패치 유물' (New Patch Relic) 등록 가격 9999")
                    apply_command_plan(svc_tmp, list(plan.actions))
                finally:
                    svc_tmp.close()

                # 2. Run polite MetaForge collector (quests + needed items + maps + pins)
                transport, calls = _build_mock_transport()
                collector = PoliteMetaForgeCollector(
                    mf_store,
                    config=PoliteFetchConfig(min_interval_sec=3.5, jitter_sec=0.0, cache_ttl_hours=24.0),
                    transport=transport,
                    sleep_fn=lambda _s: None,
                )
                st1 = collector.collect_all()
                self.assertEqual(st1.quests_count, 3)
                self.assertEqual(st1.needed_items_count, 3)
                self.assertEqual(st1.drop_sources_count, 3)
                self.assertEqual(st1.maps_count, 1)
                self.assertEqual(st1.map_pins_count, 6)

                # Second run within 24h TTL makes 0 network requests (including api.metaforge.app/robots.txt 404 cache!)
                calls_before = len(calls)
                st2 = collector.collect_all()
                self.assertEqual(st2.network_requests, 0)
                self.assertEqual(len(calls), calls_before)

                # Verify non-combat map intel strictly excludes creature spawns (AGENTS.md Rule #2)
                map_intel = mf_store.get_map_intel("sarlat_farm")
                self.assertTrue(map_intel["has_map_data"])
                self.assertEqual(len(map_intel["pins"]), 5)  # 6 total - 1 bloat creature = 5 non-combat pins!
                self.assertNotIn("hg-creatures", {p["category_key"] for p in map_intel["pins"]})
                self.assertEqual(len(map_intel["labels"]), 1)
                self.assertAlmostEqual(map_intel["labels"][0]["nx"], 0.3, places=3)

                # Verify analyzer includes Sections 8 & 9 (`quest_intel`, `map_intel`)
                analysis = analyze_metaforge_consensus(mf_store, save_snapshot=True)
                self.assertEqual(analysis["report"]["quest_intel"]["total_quests"], 3)
                self.assertEqual(analysis["report"]["map_intel"]["maps_count"], 1)
                self.assertEqual(analysis["report"]["map_intel"]["noncombat_pins_total"], 5)
                self.assertIn("## 8. 퀘스트", analysis["markdown"])
                self.assertIn("## 9. 탐험 지도", analysis["markdown"])

                # 3. Execute Safe Non-Destructive DB Sync!
                sync_res = sync_metaforge_to_local_assistant_db(mf_store, app_store)
                self.assertTrue(sync_res["ok"])
                self.assertEqual(sync_res["items_matched"], 1)  # Flour matched existing ID_Food_Flour
                self.assertEqual(sync_res["items_updated"], 1)  # Price 70->95, stack 5->10
                self.assertEqual(sync_res["items_added"], 2)    # Arsenic + Distilled Water added as MF_*
                self.assertEqual(sync_res["loot_sources_synced"], 2)  # Arsenic & Flour (Bloat creature excluded!)

                # Verify existing Korean patch translation & canonical ID were 100% PRESERVED!
                flour_row = app_store.db.execute("SELECT * FROM items WHERE id='ID_Food_Flour'").fetchone()
                self.assertEqual(flour_row["ko"], "한패_고급밀가루")
                self.assertEqual(flour_row["price"], 95)
                self.assertEqual(flour_row["stack"], 10)
                # No duplicate quest tag added for already-tracked Making Dough!
                self.assertEqual(len(json.loads(flour_row["quests"])), 1)

                # Verify new item Arsenic got container drop rate WITH map container density!
                ars_row = app_store.db.execute("SELECT * FROM items WHERE en='Arsenic'").fetchone()
                self.assertIsNotNone(ars_row)
                self.assertEqual(ars_row["id"], "MF_arsenic")
                self.assertEqual(ars_row["price"], 420)
                ars_src = app_store.db.execute(
                    "SELECT * FROM loot_sources WHERE item_id=? AND source=?",
                    (ars_row["id"], METAFORGE_LOOT_SOURCE_LABEL),
                ).fetchone()
                self.assertIsNotNone(ars_src)
                self.assertEqual(ars_src["container"], "Large Medical Chest")
                self.assertIn("사를라 농장(2)", ars_src["location"])
                self.assertAlmostEqual(float(ars_src["probability"]), 0.1051, places=4)

                # Verify ALL personal tables & custom items are 100% UNTOUCHED!
                stock_rows = {
                    r["location"]: r["owned_qty"]
                    for r in app_store.db.execute(
                        "SELECT location, owned_qty FROM HA_StashInventory WHERE profile_id=? AND item_id='ID_Food_Flour'",
                        (app_store.active_profile_id,),
                    )
                }
                self.assertEqual(stock_rows, {"stash": 7, "bag": 2})
                pref_row = app_store.db.execute(
                    "SELECT custom_target_qty, locked FROM HA_ProfilePreference WHERE profile_id=? AND item_id='ID_Food_Flour'",
                    (app_store.active_profile_id,),
                ).fetchone()
                self.assertEqual(pref_row["custom_target_qty"], 15)
                self.assertEqual(pref_row["locked"], 1)
                q_row = app_store.db.execute(
                    "SELECT status FROM HA_UserQuestProgress WHERE profile_id=? AND quest_id='[메인] 엘루아즈 · 반죽 만들기'",
                    (app_store.active_profile_id,),
                ).fetchone()
                self.assertEqual(q_row["status"], "in_progress")
                bm_cnt = app_store.db.execute("SELECT COUNT(*) FROM HA_MapBookmark WHERE label='내 단골 탈출구'").fetchone()[0]
                self.assertEqual(bm_cnt, 1)
                user_src = app_store.db.execute(
                    "SELECT COUNT(*) FROM loot_sources WHERE item_id='ID_Food_Flour' AND source='USER_MEMO'"
                ).fetchone()[0]
                self.assertEqual(user_src, 1)
                custom_item = app_store.db.execute("SELECT id, ko, price FROM items WHERE ko='신규 패치 유물'").fetchone()
                self.assertIsNotNone(custom_item)
                self.assertEqual(custom_item["price"], 9999)
            finally:
                mf_store.close()
                app_store.db.close()

    def test_local_api_metaforge_maps_quests_and_sync_app_db(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mf_path = Path(td) / "mf.sqlite3"
            mf_store = MetaForgeStore(mf_path)
            transport, _ = _build_mock_transport()
            PoliteMetaForgeCollector(
                mf_store,
                config=PoliteFetchConfig(min_interval_sec=0.0, jitter_sec=0.0),
                transport=transport,
                sleep_fn=lambda _s: None,
            ).collect_all()
            mf_store.close()

            app_store = Store(Path(td) / "app.sqlite3", check_same_thread=False)
            svc = AssistantAPIService(app_store)
            svc._metaforge_db_override = mf_path
            server = create_local_api_server(svc, host="127.0.0.1", port=0)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                # 1. GET /api/metaforge/maps/sarlat_farm (non-combat pins only)
                with urlopen(f"http://127.0.0.1:{port}/api/metaforge/maps/sarlat_farm?categories=hg-navigation,hg-quest") as r:
                    mdata = json.loads(r.read().decode("utf-8"))
                self.assertTrue(mdata["has_map_data"])
                self.assertEqual(len(mdata["pins"]), 3)  # 1 extract + 1 lock + 1 quest
                self.assertNotIn("hg-creatures", {p["category_key"] for p in mdata["pins"]})

                # 2. GET /api/metaforge/quests?kind=story
                with urlopen(f"http://127.0.0.1:{port}/api/metaforge/quests?kind=story") as r:
                    qdata = json.loads(r.read().decode("utf-8"))
                self.assertTrue(qdata["has_quest_data"])
                self.assertEqual(qdata["quests_count"], 2)
                self.assertIn("밀가루", qdata["quests"][0]["blurb_ko"])

                # 3. POST /api/metaforge/sync with analyze_only=True & sync_app_db=True
                req = Request(
                    f"http://127.0.0.1:{port}/api/metaforge/sync",
                    data=json.dumps({"analyze_only": True, "sync_app_db": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req) as r:
                    sdata = json.loads(r.read().decode("utf-8"))
                self.assertTrue(sdata["ok"])
                self.assertTrue(sdata["db_sync"]["ok"])
                self.assertEqual(sdata["db_sync"]["items_added"], 3)
                self.assertEqual(sdata["db_sync"]["loot_sources_synced"], 2)
            finally:
                server.shutdown()
                server.server_close()
                svc.close()
                app_store.db.close()

    def test_cython_compatibility_v330(self) -> None:
        if importlib.util.find_spec("Cython") is None:
            self.skipTest("Cython not installed")
        from Cython.Compiler.Main import CompilationOptions, compile as cy_compile

        with tempfile.TemporaryDirectory() as td:
            for rel in ("core/metaforge_collector.py", "core/metaforge_analyzer.py", "core/metaforge_db_sync.py"):
                out_c = Path(td) / (Path(rel).stem + ".c")
                opts = CompilationOptions(output_file=str(out_c), language_level=3)
                res = cy_compile(str(Path(rel).resolve()), options=opts)
                self.assertEqual(res.num_errors, 0, f"Cython error in {rel}")
                self.assertTrue(out_c.is_file())


if __name__ == "__main__":
    unittest.main()
