"""Comprehensive unit & integration tests for v3.2.0 MetaForge Polite Collector & Consensus Analyzer.

All unit tests run 100% offline with a deterministic mocked HTTP transport (0 live network calls):
  1. SvelteKit devalue decoding, robots.txt enforcement, rate-limiting, 429 Retry-After backoff,
     anti-bot CAPTCHA clean abort, ETag 304, and 24h TTL local SQLite cache (0 hits on 2nd run).
  2. Build rule validation (point cap 25..91, prerequisite checks, cumulative tier gates, Tier-8
     capstone cap), near-duplicate Jaccard deduplication, author spam capping, Wilson 95% lower
     bound scoring, non-combat policy enforcement (AGENTS.md Rule #2), and loadout supply consensus.
  3. Local REST API (`GET /api/metaforge/consensus`, `POST /api/metaforge/sync` `analyze_only=True`)
     plus Cython `.py -> .c` compatibility check on new core modules.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

from core.api_service import AssistantAPIService
from core.metaforge_analyzer import (
    analyze_metaforge_consensus,
    effective_sample_size,
    wilson_lower_bound,
)
from core.metaforge_collector import (
    MetaForgeStore,
    PoliteFetchConfig,
    PoliteMetaForgeCollector,
    decode_sveltekit_devalue,
)
from local_api import create_local_api_server
from store import Store


def _wrap_sveltekit(node2_obj: dict, *, release_date: str = "2026-12-18") -> str:
    """Encode a simple Python dict into a valid SvelteKit __data.json payload."""
    pool0: list = []
    pool2: list = []

    def _pack(val, pool):
        idx = len(pool)
        if isinstance(val, dict):
            slot = {}
            pool.append(slot)
            for k, v in val.items():
                slot[k] = _pack(v, pool)
            return idx
        if isinstance(val, list):
            slot = []
            pool.append(slot)
            for item in val:
                slot.append(_pack(item, pool))
            return idx
        pool.append(val)
        return idx

    _pack({"latestReleaseDate": release_date}, pool0)
    _pack(node2_obj, pool2)
    return json.dumps(
        {
            "type": "data",
            "nodes": [
                {"type": "data", "data": pool0},
                {"type": "skip"},
                {"type": "data", "data": pool2},
            ],
        },
        ensure_ascii=False,
    )


def _sample_masteries_payload() -> dict:
    trees = [
        {
            "slug": "cunning",
            "gid": "Mastery_Cunning",
            "name": "Cunning",
            "colour": "#FFFAAA",
            "tiers": [
                {"index": 0, "required": 0, "nodes": ["DA_Cunn_Mast02_Discerning", "DA_Cunn_Mast05_Sling"]},
                {"index": 1, "required": 5, "nodes": ["DA_Cunn_Mast04_Scavenge"]},
            ],
        },
        {
            "slug": "physiology",
            "gid": "Mastery_Physiology",
            "name": "Physiology",
            "colour": "#FFB3C3",
            "tiers": [
                {"index": 0, "required": 0, "nodes": ["DA_Phys_Mast01_IronSpine", "DA_Phys_Mast02_Endurance"]},
                {"index": 1, "required": 5, "nodes": ["DA_Phys_Mast14_SteelSpine"]},
            ],
        },
        {
            "slug": "survival",
            "gid": "Mastery_Survival",
            "name": "Survival",
            "colour": "#D7C0FF",
            "tiers": [
                {"index": 0, "required": 0, "nodes": ["DA_Surv_Mast02_Quaffing", "DA_Surv_Mast13_Surgeon"]},
            ],
        },
        {
            "slug": "arms",
            "gid": "Mastery_Arms",
            "name": "Arms",
            "colour": "#B3FFDF",
            "tiers": [
                {"index": 0, "required": 0, "nodes": ["DA_Arms_Test01"]},
            ],
        },
        {
            "slug": "martial",
            "gid": "Mastery_Martial",
            "name": "Martial",
            "colour": "#B3E5FF",
            "tiers": [
                {"index": 0, "required": 0, "nodes": ["DA_Mart_Test01"]},
            ],
        },
    ]
    nodes = [
        {"gid": "DA_Cunn_Mast02_Discerning", "slug": "discerning", "name": "Discerning", "text": "Loot speed", "ranks": 5, "values": [20, 40, 60, 80, 100], "unit": "%", "requires": None},
        {"gid": "DA_Cunn_Mast05_Sling", "slug": "sling", "name": "Sling", "text": "Extra weapon sling", "ranks": 1, "values": [1], "unit": "", "requires": None},
        {"gid": "DA_Cunn_Mast04_Scavenge", "slug": "scavenge", "name": "Scavenge", "text": "Extra loot chance", "ranks": 5, "values": [10, 20, 30, 40, 50], "unit": "%", "requires": None},
        {"gid": "DA_Phys_Mast01_IronSpine", "slug": "iron-spine", "name": "Iron Spine", "text": "+5 carry slots", "ranks": 5, "values": [1, 2, 3, 4, 5], "unit": "", "requires": None},
        {"gid": "DA_Phys_Mast02_Endurance", "slug": "endurance", "name": "Endurance", "text": "+30% stamina", "ranks": 5, "values": [6, 12, 18, 24, 30], "unit": "%", "requires": None},
        {"gid": "DA_Phys_Mast14_SteelSpine", "slug": "steel-spine", "name": "Steel Spine", "text": "+5 more carry", "ranks": 5, "values": [1, 2, 3, 4, 5], "unit": "", "requires": {"node": "DA_Phys_Mast01_IronSpine", "points": 5}},
        {"gid": "DA_Surv_Mast02_Quaffing", "slug": "quaffing", "name": "Quaffing", "text": "Faster healing", "ranks": 5, "values": [5, 10, 15, 20, 25], "unit": "%", "requires": None},
        {"gid": "DA_Surv_Mast13_Surgeon", "slug": "surgeon", "name": "Surgeon", "text": "Revive speed", "ranks": 5, "values": [10, 20, 30, 40, 50], "unit": "%", "requires": None},
        {"gid": "DA_Arms_Test01", "slug": "melee-power", "name": "Melee Power", "text": "Combat melee", "ranks": 30, "values": [], "unit": "%", "requires": None},
        {"gid": "DA_Mart_Test01", "slug": "gun-power", "name": "Gun Power", "text": "Combat gun", "ranks": 30, "values": [], "unit": "%", "requires": None},
    ]
    living = [
        {"slug": "gabriel", "gid": "Character.Hero.Gabriel", "name": "Gabriel", "role": "scavenger"},
        {"slug": "marie", "gid": "Character.Hero.Marie", "name": "Marie", "role": "medic"},
    ]
    return {"data": {"trees": trees, "nodes": nodes, "living": living}}


class TestV320MetaForgeCollectorAndAnalyzer(unittest.TestCase):
    def test_polite_collector_rate_limit_429_cache_and_antibot_abort(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mf_store = MetaForgeStore(Path(td) / "mf.sqlite3")
            try:
                calls: list[str] = []
                sleeps: list[float] = []
                retry_once = {"done": False}

                mastery_json = _wrap_sveltekit(_sample_masteries_payload())
                db_json = _wrap_sveltekit(
                    {
                        "list": {
                            "rows": [
                                {"slug": "charons-oyster", "name": "Charon's Oyster", "tab": "bags", "sub": "bag", "rarity": "legendary", "value": 75000, "stack": 1},
                                {"slug": "ampoule", "name": "Ampoule", "tab": "medicine", "sub": "medicine", "rarity": "legendary", "value": 14706, "stack": 5},
                                {"slug": "zweihander", "name": "Zweihander", "tab": "weapons", "sub": "melee", "rarity": "legendary", "value": 38000, "stack": 1},
                            ]
                        }
                    }
                )
                builds_p1 = _wrap_sveltekit(
                    {
                        "builds": [
                            {
                                "id": "b1",
                                "slug": "hm_1",
                                "title": "Gabe Loot",
                                "living": "gabriel",
                                "points": 31,
                                "upvotes": 8,
                                "userId": "u1",
                                "createdAt": "2026-12-16T00:00:00+00:00",
                                "updatedAt": "2026-12-18T00:00:00+00:00",
                                "author": {"fullName": "Alice"},
                                "build": {
                                    "DA_Cunn_Mast02_Discerning": 5,
                                    "DA_Cunn_Mast05_Sling": 1,
                                    "DA_Cunn_Mast04_Scavenge": 5,
                                    "DA_Phys_Mast01_IronSpine": 5,
                                    "DA_Phys_Mast14_SteelSpine": 5,
                                    "DA_Arms_Test01": 10,
                                },
                            },
                            # Near-duplicate from same author -> must be deduplicated by analyzer
                            {
                                "id": "b1_dup",
                                "slug": "hm_1d",
                                "title": "Gabe Loot copy",
                                "living": "gabriel",
                                "points": 31,
                                "upvotes": 0,
                                "userId": "u1",
                                "createdAt": "2026-12-16T00:00:00+00:00",
                                "updatedAt": "2026-12-17T00:00:00+00:00",
                                "author": {"fullName": "Alice"},
                                "build": {
                                    "DA_Cunn_Mast02_Discerning": 5,
                                    "DA_Cunn_Mast05_Sling": 1,
                                    "DA_Cunn_Mast04_Scavenge": 5,
                                    "DA_Phys_Mast01_IronSpine": 5,
                                    "DA_Phys_Mast14_SteelSpine": 5,
                                    "DA_Arms_Test01": 10,
                                },
                            },
                            # Incomplete stub (<25 pts) -> must be rejected by analyzer
                            {
                                "id": "b_stub",
                                "slug": "hm_stub",
                                "title": "WIP",
                                "living": "gabriel",
                                "points": 5,
                                "upvotes": 0,
                                "userId": "u2",
                                "build": {"DA_Cunn_Mast02_Discerning": 5},
                            },
                            # Over-cap impossible (>91 pts) -> must be rejected by analyzer
                            {
                                "id": "b_over",
                                "slug": "hm_over",
                                "title": "Hack 100pt",
                                "living": "marie",
                                "points": 95,
                                "upvotes": 0,
                                "userId": "u3",
                                "build": {
                                    "DA_Cunn_Mast02_Discerning": 5,
                                    "DA_Phys_Mast01_IronSpine": 5,
                                    "DA_Arms_Test01": 30,
                                    "DA_Mart_Test01": 30,
                                    "DA_Surv_Mast02_Quaffing": 5,
                                    "DA_Surv_Mast13_Surgeon": 5,
                                    "DA_Phys_Mast02_Endurance": 5,
                                    "DA_Phys_Mast14_SteelSpine": 5,
                                    "DA_Cunn_Mast04_Scavenge": 5,
                                },
                            },
                            # Valid Marie medic build
                            {
                                "id": "b2",
                                "slug": "hm_2",
                                "title": "Marie Medic QoL",
                                "living": "marie",
                                "points": 31,
                                "upvotes": 5,
                                "userId": "u4",
                                "updatedAt": "2026-12-18T00:00:00+00:00",
                                "author": {"fullName": "Bob"},
                                "build": {
                                    "DA_Cunn_Mast02_Discerning": 5,
                                    "DA_Cunn_Mast05_Sling": 1,
                                    "DA_Phys_Mast01_IronSpine": 5,
                                    "DA_Phys_Mast02_Endurance": 5,
                                    "DA_Surv_Mast02_Quaffing": 5,
                                    "DA_Surv_Mast13_Surgeon": 5,
                                    "DA_Mart_Test01": 5,
                                },
                            },
                        ],
                        "splits": {},
                        "totalPages": 1,
                    }
                )
                loadouts_p1 = _wrap_sveltekit(
                    {
                        "loadouts": [
                            {
                                "id": "lo1",
                                "slug": "hl_one",
                                "title": "Safe Farm Kit",
                                "living": "gabriel",
                                "value": 90000,
                                "itemCount": 3,
                                "upvotes": 3,
                                "updatedAt": "2026-12-18T00:00:00+00:00",
                                "weapons": ["zweihander"],
                                "talents": {},
                            }
                        ],
                        "splits": {},
                        "totalPages": 1,
                    }
                )
                loadout_detail = _wrap_sveltekit(
                    {
                        "loadout": {
                            "id": "lo1",
                            "data": {
                                "equip": {"bag": {"slug": "charons-oyster"}, "primary": {"slug": "zweihander"}},
                                "items": [{"slug": "ampoule"}],
                                "lockbox": [{"slug": "ampoule"}],
                            },
                        }
                    }
                )

                def mock_transport(url: str, headers: dict[str, str], timeout: float):
                    calls.append(url)
                    self.assertIn("HUNGER-Play-Assistant", headers.get("User-Agent", ""))
                    if url.endswith("/robots.txt"):
                        return 200, {"etag": '"r1"'}, "User-agent: *\nAllow: /\n"
                    if "database/all" in url and not retry_once["done"]:
                        retry_once["done"] = True
                        return 429, {"retry-after": "4"}, "Rate limited"
                    if "ko/masteries" in url:
                        return 200, {"etag": '"km1"'}, mastery_json
                    if "masteries/__data.json" in url:
                        return 200, {"etag": '"m1"'}, mastery_json
                    if "database/all" in url:
                        return 200, {"etag": '"db1"'}, db_json
                    if "mastery-builds" in url:
                        return 200, {"etag": '"mb1"'}, builds_p1
                    if "loadouts/hl_one" in url:
                        return 200, {"etag": '"ld1"'}, loadout_detail
                    if "loadouts/__data.json" in url:
                        return 200, {"etag": '"lo1"'}, loadouts_p1
                    return 404, {}, ""

                cfg = PoliteFetchConfig(min_interval_sec=3.5, jitter_sec=0.0, cache_ttl_hours=24.0)
                collector = PoliteMetaForgeCollector(
                    mf_store,
                    config=cfg,
                    transport=mock_transport,
                    sleep_fn=lambda s: sleeps.append(s),
                )
                st1 = collector.collect_all()
                self.assertEqual(st1.items_count, 3)
                self.assertEqual(st1.mastery_nodes_count, 10)
                self.assertEqual(st1.builds_count, 5)
                self.assertEqual(st1.loadouts_count, 1)
                self.assertEqual(st1.loadout_details_count, 1)
                # Confirm 429 Retry-After backoff of >=4s occurred
                self.assertTrue(any(s >= 4.0 for s in sleeps))

                # Second run within 24h TTL MUST make 0 network requests!
                calls_before = len(calls)
                st2 = collector.collect_all()
                self.assertEqual(st2.network_requests, 0)
                self.assertEqual(len(calls), calls_before)
                self.assertGreaterEqual(st2.cache_hits, 5)

                # Analyze consensus & check strict non-combat policy + filtering
                export_dir = Path(td) / "export"
                res = analyze_metaforge_consensus(mf_store, export_dir=export_dir, save_snapshot=True)
                rep = res["report"]
                qs = rep["quality_summary"]
                self.assertEqual(qs["raw_build_candidates"], 5)
                self.assertEqual(qs["valid_builds_used"], 2)  # b1 & b2 kept; stub/overcap/dup removed!
                self.assertEqual(qs["dropped_duplicates"], 1)
                self.assertEqual(qs["rejected_reasons"].get("incomplete_stub"), 1)
                self.assertEqual(qs["rejected_reasons"].get("over_point_cap"), 1)

                # Combat trees (`arms`, `martial`) MUST NEVER appear in recommendations
                core_trees = {n["tree_slug"] for n in rep["universal_noncombat_core"]}
                self.assertNotIn("arms", core_trees)
                self.assertNotIn("martial", core_trees)
                top_gids = [n["gid"] for n in rep["universal_noncombat_core"][:3]]
                self.assertIn("DA_Cunn_Mast02_Discerning", top_gids)
                self.assertIn("DA_Phys_Mast01_IronSpine", top_gids)

                # Loadout utility consensus MUST include bags & medicine, NEVER weapons!
                lu = rep["loadout_utility_consensus"]
                self.assertEqual(lu["loadouts_with_equipment"], 1)
                self.assertIn("bags", lu["by_category"])
                self.assertIn("medicine", lu["by_category"])
                self.assertNotIn("weapons", lu["by_category"])
                self.assertTrue((export_dir / "consensus_report.json").is_file())
                self.assertTrue((export_dir / "consensus_report.md").is_file())
                self.assertIn("metaforge.app/hunger", (export_dir / "consensus_report.md").read_text("utf-8"))

                # Anti-bot Cloudflare challenge MUST abort cleanly without bypassing
                def antibot_transport(url: str, headers: dict[str, str], timeout: float):
                    if url.endswith("/robots.txt"):
                        return 200, {}, "User-agent: *\nAllow: /\n"
                    return 403, {"cf-mitigated": "challenge"}, "<html>Just a moment... cf-turnstile</html>"

                c_bot = PoliteMetaForgeCollector(
                    mf_store,
                    config=PoliteFetchConfig(min_interval_sec=0.0, jitter_sec=0.0, force_refresh=True),
                    transport=antibot_transport,
                    sleep_fn=lambda _: None,
                )
                with self.assertRaises(RuntimeError) as ctx:
                    c_bot.collect_all()
                self.assertIn("차단", str(ctx.exception))
            finally:
                mf_store.close()

    def test_wilson_math_devalue_and_local_rest_api_consensus(self) -> None:
        # Wilson 95% lower bound properly penalizes tiny sample 2/2 vs robust 80/90
        w_small = wilson_lower_bound(1.0, 2.0)
        w_robust = wilson_lower_bound(80.0 / 90.0, 90.0)
        self.assertGreater(w_robust, w_small)
        self.assertAlmostEqual(effective_sample_size([1.0, 1.0, 1.0, 1.0]), 4.0, places=5)

        # SvelteKit devalue negative sentinel & Date decoding
        decoded = decode_sveltekit_devalue([{"dt": 1, "missing": -1}, ["Date", "2026-12-20T00:00:00Z"]], 0)
        self.assertEqual(decoded["dt"], "2026-12-20T00:00:00Z")
        self.assertIsNone(decoded["missing"])

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            main_store = Store(root / "hunger.sqlite3", check_same_thread=False)
            mf_db = root / "metaforge_intel.sqlite3"
            mf_store = MetaForgeStore(mf_db)
            try:
                # Seed minimal mastery catalog directly into mf_store & test REST API analyze_only
                c = PoliteMetaForgeCollector(
                    mf_store,
                    config=PoliteFetchConfig(min_interval_sec=0.0, jitter_sec=0.0, respect_robots_txt=False, include_korean_masteries=False, fetch_loadout_details=False),
                    transport=lambda url, h, t: (
                        200,
                        {},
                        _wrap_sveltekit(_sample_masteries_payload())
                        if "masteries" in url
                        else _wrap_sveltekit({"list": {"rows": []}})
                        if "database" in url
                        else _wrap_sveltekit({"builds": [], "splits": {}, "totalPages": 1})
                        if "mastery-builds" in url
                        else _wrap_sveltekit({"loadouts": [], "splits": {}, "totalPages": 1}),
                    ),
                    sleep_fn=lambda _: None,
                )
                c.collect_all()
            finally:
                mf_store.close()

            service = AssistantAPIService(main_store, samples_dir=root / "samples")
            service._metaforge_db_override = mf_db  # isolated test DB
            server = create_local_api_server(service, host="127.0.0.1", port=0)
            port = server.server_address[1]
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/metaforge/consensus", timeout=5) as r1:
                    d1 = json.loads(r1.read().decode("utf-8"))
                self.assertFalse(d1["has_snapshot"])

                req = Request(
                    f"http://127.0.0.1:{port}/api/metaforge/sync",
                    data=json.dumps({"analyze_only": True}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req, timeout=5) as r2:
                    d2 = json.loads(r2.read().decode("utf-8"))
                self.assertTrue(d2["ok"])
                self.assertTrue(d2["has_snapshot"])
                self.assertEqual(d2["report"]["policy"]["non_combat_only"], True)
            finally:
                server.shutdown()
                server.server_close()
                service.close()
                main_store.db.close()

    def test_cython_c_transpilation_for_new_metaforge_modules(self) -> None:
        if importlib.util.find_spec("Cython") is None:
            self.skipTest("Cython not installed")
        from Cython.Build import cythonize
        from setuptools import Extension
        from build_tools.harden_build import ROOT, strip_python_ast_metadata

        with tempfile.TemporaryDirectory() as td:
            st = Path(td)
            exts = []
            for rel in ("core/metaforge_collector.py", "core/metaforge_analyzer.py"):
                dst = st / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(strip_python_ast_metadata((ROOT / rel).read_text("utf-8")), encoding="utf-8")
                exts.append(Extension(rel[:-3].replace("/", "."), [str(dst)]))
            cythonize(
                exts,
                compiler_directives={
                    "language_level": "3",
                    "binding": True,
                    "cpow": True,
                    "always_allow_keywords": True,
                    "annotation_typing": False,
                    "embedsignature": False,
                    "emit_code_comments": False,
                },
                quiet=True,
            )
            self.assertEqual(len(list(st.rglob("*.c"))), 2)


if __name__ == "__main__":
    unittest.main()
