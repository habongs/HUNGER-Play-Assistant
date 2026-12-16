"""Unit & integration tests for Step 2: Icon-First hover decision gate and local 127.0.0.1 REST API."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from core import IconCandidate, IconFirstSpec, decide_icon_first_hover, get_game_spec
from local_api import create_local_api_server
from store import Store


def _seed_store(tmp_dir: str) -> Store:
    db_path = Path(tmp_dir) / "test.sqlite3"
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
                        "id": "ID_Weap_Rifle_Legendary02",
                        "en": "Drak",
                        "ko": "드라크",
                        "category": "Weapons",
                        "rarity": "Legendary",
                        "base_price": 42500,
                        "max_stack": 1,
                        "tier": "S",
                        "quests": [],
                    },
                    {
                        "id": "ID_Rec_Ammo_Exotic",
                        "en": "Gunsmith Recipe - Exotic Ammunition",
                        "ko": "총기 제작자 제작법 - 특수 탄약",
                        "category": "Recipes",
                        "rarity": "Legendary",
                        "base_price": 1200000,
                        "max_stack": 1,
                        "tier": "S",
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


class IconFirstDecisionTests(unittest.TestCase):
    def setUp(self):
        self.policy = get_game_spec("hunger").vision.icon_first

    def test_high_confidence_unique_item_skips_ocr(self):
        cand = IconCandidate(item_id="ID_Food_FreshEgg", score=0.95, margin=0.14, uncertain=False, source="v2_template")
        dec = decide_icon_first_hover(cand, self.policy, slot_is_square=True, item_category="Food")
        self.assertTrue(dec.skip_ocr)
        self.assertEqual(dec.item_id, "ID_Food_FreshEgg")
        self.assertEqual(dec.reason, "icon_hit_skip_ocr")

    def test_visually_duplicated_categories_never_skip_ocr(self):
        cand = IconCandidate(item_id="ID_Rec_Ammo_Exotic", score=0.99, margin=0.30, uncertain=False, source="v2_template")
        for cat in ("Recipes", "LoreItems"):
            dec = decide_icon_first_hover(cand, self.policy, slot_is_square=True, item_category=cat)
            self.assertFalse(dec.skip_ocr)
            self.assertEqual(dec.reason, f"forced_ocr_category:{cat}")

    def test_ambiguous_low_confidence_or_wide_slot_falls_back_to_ocr(self):
        amb = IconCandidate(item_id="ID_Food_FreshEgg", score=0.93, margin=0.08, uncertain=True, source="uncertain")
        self.assertEqual(decide_icon_first_hover(amb, self.policy, item_category="Food").reason, "ambiguous_collision")

        low_score = IconCandidate(item_id="ID_Food_FreshEgg", score=0.84, margin=0.10, uncertain=False)
        self.assertEqual(decide_icon_first_hover(low_score, self.policy, item_category="Food").reason, "low_confidence")

        low_margin = IconCandidate(item_id="ID_Food_FreshEgg", score=0.92, margin=0.03, uncertain=False)
        self.assertEqual(decide_icon_first_hover(low_margin, self.policy, item_category="Food").reason, "low_margin")

        wide = decide_icon_first_hover(None, self.policy, slot_is_square=False)
        self.assertFalse(wide.skip_ocr)
        self.assertEqual(wide.reason, "wide_slot_requires_ocr")

        disabled = IconFirstSpec(enabled=False)
        self.assertEqual(decide_icon_first_hover(low_score, disabled).reason, "disabled")


class LocalAPIServerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = _seed_store(self._tmp.name)
        self.server = create_local_api_server(self.store, host="127.0.0.1", port=0)
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.store.db.close()
        self._tmp.cleanup()

    def _req(self, method: str, path: str, payload: dict | None = None, headers: dict | None = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req_headers = {"Content-Type": "application/json"}
        if headers:
            req_headers.update(headers)
        req = Request(self.base + path, data=data, method=method, headers=req_headers)
        with urlopen(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), json.loads(resp.read().decode("utf-8"))

    def test_loopback_security_and_cors(self):
        with self.assertRaises(ValueError):
            create_local_api_server(self.store, host="0.0.0.0", port=0)

        status, hdrs, body = self._req("GET", "/api/health", headers={"Origin": "http://127.0.0.1:5173"})
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("Access-Control-Allow-Origin"), "http://127.0.0.1:5173")
        self.assertEqual(body["game"]["game_id"], "hunger")
        self.assertTrue(body["game"]["icon_first_enabled"])
        self.assertIn("Recipes", body["game"]["always_ocr_categories"])

        _, hdrs_evil, _ = self._req("GET", "/api/health", headers={"Origin": "https://evil.example.com"})
        self.assertIsNone(hdrs_evil.get("Access-Control-Allow-Origin"))

    def test_items_quests_stock_pref_equipment_and_profile_isolation(self):
        # 1. Activate main quest -> Fresh Egg becomes Q! essential (needs 5)
        status, _, quests = self._req("GET", "/api/quests")
        self.assertEqual(status, 200)
        self.assertEqual(quests["total"], 1)
        qkey = quests["quests"][0]["key"]

        status, _, upd = self._req("PATCH", "/api/quests/status", {"quest_key": qkey, "state": "in_progress"})
        self.assertEqual(status, 200)
        self.assertTrue(upd["ok"])

        # 2. Update stash to 2 -> still essential (3 short)
        status, _, item_resp = self._req("PATCH", "/api/items/ID_Food_FreshEgg/stock", {"stash": 2, "bag": 0})
        self.assertEqual(status, 200)
        self.assertEqual(item_resp["item"]["stash_qty"], 2)
        self.assertEqual(item_resp["item"]["decision"]["kind"], "essential")

        # 3. Update stash to 5 -> satisfied (quest_ready)
        _, _, item_full = self._req("PATCH", "/api/items/ID_Food_FreshEgg/stock", {"stash": 5})
        self.assertEqual(item_full["item"]["decision"]["kind"], "quest_ready")

        # 4. Equipment endpoint filters Weapons & Recipes and reflects recipe_known
        _, _, pref_resp = self._req("PATCH", "/api/items/ID_Rec_Ammo_Exotic/pref", {"recipe_known": True, "locked": True})
        self.assertTrue(pref_resp["item"]["recipe_known"])
        self.assertTrue(pref_resp["item"]["locked"])

        _, _, equip = self._req("GET", "/api/equipment")
        equip_ids = {i["id"] for i in equip["items"]}
        self.assertEqual(equip_ids, {"ID_Weap_Rifle_Legendary02", "ID_Rec_Ammo_Exotic"})

        # 5. Summary endpoint & multi-profile isolation
        _, _, summary1 = self._req("GET", "/api/summary")
        self.assertEqual(summary1["total_items"], 3)
        self.assertEqual(summary1["quests"]["active"], 1)

        status, _, created = self._req(
            "POST",
            "/api/profiles",
            {"profile_name": "부캐 휴고", "character_key": "hugo", "character_level": 12, "activate": True},
        )
        self.assertEqual(status, 201)
        new_pid = created["profile"]["profile_id"]

        # New profile has isolated stash (None, not 5!)
        _, _, egg_p2 = self._req("GET", "/api/items/ID_Food_FreshEgg")
        self.assertIsNone(egg_p2["item"]["stash_qty"])

        # Switch back to profile 1 -> stash 5 preserved
        _, _, profs = self._req("GET", "/api/profiles")
        orig_pid = next(p["profile_id"] for p in profs["profiles"] if p["profile_id"] != new_pid)
        _, _, sw = self._req("POST", "/api/profiles/switch", {"profile_id": orig_pid})
        self.assertEqual(sw["active_profile_id"], orig_pid)
        _, _, egg_p1 = self._req("GET", "/api/items/ID_Food_FreshEgg")
        self.assertEqual(egg_p1["item"]["stash_qty"], 5)

        # Invalid item returns 404 JSON
        with self.assertRaises(HTTPError) as ctx:
            self._req("GET", "/api/items/NO_SUCH_ITEM")
        self.assertEqual(ctx.exception.code, 404)

    def test_growth_api_and_static_web_ui_serving(self):
        # Growth endpoint returns builds and steps, and updates skill rank cleanly
        status, _, growth = self._req("GET", "/api/growth")
        self.assertEqual(status, 200)
        self.assertTrue(len(growth["builds"]) >= 1)
        self.assertTrue(len(growth["steps"]) >= 1)
        first_skill = growth["steps"][0]["skill_id"]
        status, _, updated_g = self._req("PATCH", "/api/growth/skill", {"skill_id": first_skill, "rank": 1})
        self.assertEqual(status, 200)
        self.assertEqual(next(s for s in updated_g["steps"] if s["skill_id"] == first_skill)["current_rank"], 1)

        # Static Web UI assets served with zero external CDN dependencies
        for asset, expected_mime, needle in (
            ("/", "text/html", "Content-Security-Policy"),
            ("/styles.css", "text/css", "--bg-0"),
            ("/app.js", "javascript", "loadCoreState"),
            ("/api.js", "javascript", "/api/health"),
            ("/icons.js", "javascript", "<svg"),
        ):
            with urlopen(self.base + asset, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                ctype = resp.headers.get("Content-Type", "")
                self.assertIn(expected_mime, ctype)
                text = resp.read().decode("utf-8")
                self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
