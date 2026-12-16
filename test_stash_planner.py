"""Automated unit & HTTP/Tk integration tests for v0.7.4 future-quest totals and stash cleanup planner."""

from __future__ import annotations

import gc
import json
from pathlib import Path
import tempfile
import threading
import tkinter as tk
from types import SimpleNamespace
import unittest
from urllib.request import Request, urlopen

from local_api import create_local_api_server
from loot_hint import evaluate
from recommendation import evaluate_item
from stash_planner import get_stash_config, plan_stash_cleanup, save_stash_config
from store import Store


def _seed_store(store: Store) -> None:
    with store.db:
        store.db.executemany(
            """INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            [
                (
                    "ID_Ammo_Heavy",
                    "Heavy Ammunition",
                    "대구경 탄약",
                    "대구경 탄약",
                    "Ammunition",
                    "Rare",
                    200,
                    10,
                    "B",
                    json.dumps(["[메인] 루이 · 무장 ×10"], ensure_ascii=False),
                ),
                (
                    "ID_DampRag",
                    "Damp Rag",
                    "축축한 헝겊",
                    "축축한 헝겊",
                    "Generic",
                    "Common",
                    15,
                    10,
                    "C",
                    json.dumps(
                        ["[메인] 엘로이즈 · 꼭 필요한 것들 ×5", "[메인] 루이 · 추가 정비 ×10"],
                        ensure_ascii=False,
                    ),
                ),
                (
                    "ID_Junk_Scrap",
                    "Rusty Scrap",
                    "녹슨 고철",
                    "녹슨 고철",
                    "Generic",
                    "Common",
                    20,
                    10,
                    "D",
                    "[]",
                ),
                (
                    "ID_Cheap_Herb",
                    "Common Herb",
                    "흔한 약초",
                    "흔한 약초",
                    "Herbal",
                    "Common",
                    15,
                    10,
                    "D",
                    "[]",
                ),
                (
                    "ID_High_Gem",
                    "Royal Ruby",
                    "왕실 루비",
                    "왕실 루비",
                    "Generic",
                    "Epic",
                    1500,
                    5,
                    "S",
                    "[]",
                ),
                (
                    "ID_Med_Bandage",
                    "Field Bandage",
                    "야전 붕대",
                    "야전 붕대",
                    "Medicine",
                    "Common",
                    10,
                    5,
                    "C",
                    "[]",
                ),
                (
                    "ID_Weap_Rusty",
                    "Old Knife",
                    "낡은 칼",
                    "낡은 칼",
                    "Weapons",
                    "Common",
                    5,
                    1,
                    "D",
                    "[]",
                ),
                (
                    "ID_Key_Crypt",
                    "Crypt Key",
                    "납골당 열쇠",
                    "납골당 열쇠",
                    "Keys",
                    "Uncommon",
                    10,
                    1,
                    "B",
                    "[]",
                ),
                (
                    "ID_Rec_Unknown",
                    "Secret Recipe",
                    "미등록 제작법",
                    "미등록 제작법",
                    "Recipes",
                    "Rare",
                    10,
                    1,
                    "A",
                    "[]",
                ),
                (
                    "ID_Rec_Known",
                    "Known Recipe",
                    "등록된 제작법",
                    "등록된 제작법",
                    "Recipes",
                    "Common",
                    12,
                    1,
                    "D",
                    "[]",
                ),
                (
                    "ID_NoPrice",
                    "Mystery Relic",
                    "가격 미확인 유물",
                    "가격 미확인 유물",
                    "Generic",
                    "Rare",
                    None,
                    1,
                    "B",
                    "[]",
                ),
                (
                    "ID_Future_UnknownQty",
                    "Old Compass",
                    "낡은 나침반",
                    "낡은 나침반",
                    "Generic",
                    "Uncommon",
                    30,
                    5,
                    "C",
                    json.dumps(["[메인] 마리 · 길잡이"], ensure_ascii=False),
                ),
            ],
        )
    store.invalidate_caches()


class FutureQuestAndStashPlannerTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        _seed_store(self.store)

    def test_future_quest_calculation_and_hover_card_never_activates_q_bang(self):
        # Unaccepted main quest must stay neutral (not Q!) while reporting exact future need!
        dec0 = evaluate_item(self.store, "ID_Ammo_Heavy")
        self.assertEqual(dec0.kind, "neutral")
        self.assertFalse(dec0.has_active_quest)
        self.assertEqual(dec0.future_required_total, 10)
        self.assertIsNone(dec0.future_additional_needed)  # Stock unregistered -> never invent 0
        self.assertIn("참고 후보", dec0.card_detail)
        self.assertIn("무장 ×10", dec0.card_detail)

        # Register partial stock (stash=4, bag=0) -> future_additional_needed == 6
        self.store.put("ID_Ammo_Heavy", "stash", 4)
        self.store.put("ID_Ammo_Heavy", "bag", 0)
        dec1 = evaluate_item(self.store, "ID_Ammo_Heavy")
        self.assertEqual(dec1.kind, "neutral")
        self.assertEqual(dec1.future_additional_needed, 6)
        self.assertIn("추가 6개 보관 권장", evaluate(self.store, "ID_Ammo_Heavy").detail)

        # Exceed future requirement (stash=12) -> future_additional_needed == 0 + surplus shown
        self.store.put("ID_Ammo_Heavy", "stash", 12)
        dec2 = evaluate_item(self.store, "ID_Ammo_Heavy")
        self.assertEqual(dec2.future_additional_needed, 0)
        self.assertIn("필요량 확보됨 (초과 2개)", dec2.card_detail)

        # Item with BOTH active quest (5) and future unaccepted main quest (10)
        self.store.planner.set_state("[메인] 엘로이즈 · 꼭 필요한 것들", "in_progress")
        self.store.put("ID_DampRag", "stash", 3)
        self.store.put("ID_DampRag", "bag", 0)
        dec_both = evaluate_item(self.store, "ID_DampRag")
        self.assertEqual(dec_both.kind, "essential")
        self.assertEqual(dec_both.required_total, 5)
        self.assertEqual(dec_both.additional_needed, 2)
        self.assertEqual(dec_both.future_required_total, 10)
        self.assertEqual(dec_both.combined_quest_required, 15)
        self.assertEqual(dec_both.future_additional_needed, 12)
        self.assertIn("미래 퀘스트(추가 정비 +10개)", dec_both.card_detail)

        # Completing the future quest clears it from future_quests immediately
        self.store.planner.set_state("[메인] 루이 · 추가 정비", "completed")
        dec_after = evaluate_item(self.store, "ID_DampRag")
        self.assertEqual(dec_after.future_quests, ())
        self.assertIsNone(dec_after.future_required_total)

    def test_stash_cleanup_exact_stack_math_tier_order_and_hard_protections(self):
        # Accept Eloise Bare Necessities (Damp Rag x5 active, plus Louis x10 future = 15 combined)
        self.store.planner.set_state("[메인] 엘로이즈 · 꼭 필요한 것들", "in_progress")
        # Stash contents:
        # 1. Damp Rag: 24 (stack 10 -> 3 slots). Combined active+future = 15 (keep_slots = 2 -> 1 freeable tail slot of 4!)
        self.store.put("ID_DampRag", "stash", 24)
        # 2. Heavy Ammo (future x10): 14 (stack 10 -> 2 slots; keep 10 -> 1 slot -> 1 freeable tail slot of 4, tier 1 supply)
        self.store.put("ID_Ammo_Heavy", "stash", 14)
        # 3. Rusty Scrap: 12 (stack 10 -> 2 slots; tail 2*20=40c cheapest slot, full 10*20=200c)
        self.store.put("ID_Junk_Scrap", "stash", 12)
        # 4. Common Herb: 10 (stack 10 -> 1 slot; 10*15=150c)
        self.store.put("ID_Cheap_Herb", "stash", 10)
        # 5. Royal Ruby: 5 (stack 5 -> 1 slot; 5*1500=7500c high value)
        self.store.put("ID_High_Gem", "stash", 5)
        # 6. Field Bandage (Medicine, tier 1 supply): 5 (stack 5 -> 1 slot; 5*10=50c, must rank AFTER tier 0 loot!)
        self.store.put("ID_Med_Bandage", "stash", 5)
        # 7. Old Knife (Weapons, tier 2 gear): 1 (stack 1 -> 1 slot; 5c, must rank AFTER tier 0 & tier 1!)
        self.store.put("ID_Weap_Rusty", "stash", 1)
        # Hard-protected items (must NEVER appear in all_candidates):
        self.store.put("ID_Key_Crypt", "stash", 1)
        self.store.put("ID_Rec_Unknown", "stash", 1)
        self.store.put("ID_Rec_Known", "stash", 1)
        self.store.save_pref("ID_Rec_Known", None, False, True)  # recipe_known=True -> safe candidate!
        self.store.put("ID_NoPrice", "stash", 1)
        self.store.put("ID_Future_UnknownQty", "stash", 5)
        # Lock Royal Ruby on second check; first check it's unlocked.

        # Capacity 15, registered_used = 3+2+2+1+1+1+1+1+1+1+1+1 = 16 slots -> free=0, target_free=4 -> slots_to_free=4
        plan = plan_stash_cleanup(
            self.store,
            capacity=15,
            target_free=4,
            protect_future_quests=True,
            protect_high_value=True,
        )
        self.assertEqual(plan.registered_used_slots, 16)
        self.assertEqual(plan.current_free_slots, 0)
        self.assertEqual(plan.slots_to_free, 4)
        self.assertEqual(plan.recommended_free_slots, 4)
        self.assertEqual(plan.shortfall_slots, 0)

        # Verify hard-protected items NEVER appear in all_candidates
        cand_ids = {c.item_id for c in plan.all_candidates}
        self.assertNotIn("ID_Key_Crypt", cand_ids)
        self.assertNotIn("ID_Rec_Unknown", cand_ids)
        self.assertNotIn("ID_NoPrice", cand_ids)
        self.assertNotIn("ID_Future_UnknownQty", cand_ids)
        self.assertNotIn("ID_High_Gem", cand_ids)  # protect_high_value=True!
        self.assertIn("ID_Rec_Known", cand_ids)

        # Cheapest 4 tier-0 slots:
        #   1) ID_Rec_Known (12c, 1 slot)
        #   2) ID_Junk_Scrap tail (2*20=40c, 1 slot)
        #   3) ID_DampRag tail (4*15=60c, 1 slot, keeping 20 >= 15 combined active+future!)
        #   4) ID_Cheap_Herb full (10*15=150c, 1 slot)
        rec_map = {c.item_id: c for c in plan.recommended}
        self.assertEqual(
            [c.item_id for c in plan.recommended],
            ["ID_Rec_Known", "ID_Junk_Scrap", "ID_DampRag", "ID_Cheap_Herb"],
        )
        self.assertEqual(rec_map["ID_DampRag"].remove_qty, 4)
        self.assertEqual(rec_map["ID_DampRag"].keep_after_qty, 20)
        self.assertGreaterEqual(rec_map["ID_DampRag"].keep_after_qty, 15)
        # Medicine (50c) and Weapon (5c) must NOT beat Tier-0 loot!
        self.assertNotIn("ID_Med_Bandage", rec_map)
        self.assertNotIn("ID_Weap_Rusty", rec_map)

        # Verify tier ordering across all_candidates: tier 0 -> tier 1 -> tier 2
        tiers = [c.tier for c in plan.all_candidates]
        self.assertEqual(tiers, sorted(tiers))

        # Verify surplus < 1 slot frees 0 slots: Damp Rag = 16 (keep 15 -> keep_slots=2 == occ_slots=2 -> 0 freeable!)
        self.store.put("ID_DampRag", "stash", 16)
        plan_no_slot = plan_stash_cleanup(self.store, capacity=20, target_free=10, protect_future_quests=True)
        self.assertNotIn("ID_DampRag", {c.item_id for c in plan_no_slot.all_candidates})

        # Disabling protect_future_quests releases ID_Future_UnknownQty and drops Damp Rag keep from 15 -> 5 (1 slot freed!)
        plan_no_future = plan_stash_cleanup(self.store, capacity=20, target_free=10, protect_future_quests=False)
        nf_map = {c.item_id: c for c in plan_no_future.all_candidates}
        self.assertIn("ID_Future_UnknownQty", nf_map)
        self.assertIn("ID_DampRag", nf_map)
        self.assertEqual(nf_map["ID_DampRag"].protected_qty, 5)
        self.assertEqual(nf_map["ID_DampRag"].keep_after_qty, 10)  # removes tail 6 to free 1 slot while keeping >= 5

        # Read-only guarantee: stash counts remain untouched!
        self.assertEqual(self.store.count("ID_DampRag", "stash"), 16)
        self.assertEqual(self.store.count("ID_Junk_Scrap", "stash"), 12)

    def test_observed_used_gap_profile_isolation_and_config_persistence(self):
        self.store.put("ID_Junk_Scrap", "stash", 20)  # 2 slots
        save_stash_config(self.store, capacity=136, target_free=15, protect_future_quests=True, protect_high_value=False)
        cfg_a = get_stash_config(self.store)
        self.assertEqual((cfg_a["capacity"], cfg_a["target_free"]), (136, 15))

        plan = plan_stash_cleanup(self.store, observed_used=132)
        self.assertEqual(plan.effective_used_slots, 132)
        self.assertEqual(plan.unregistered_slot_gap, 130)
        self.assertEqual(plan.current_free_slots, 4)
        self.assertEqual(plan.slots_to_free, 11)
        self.assertEqual(plan.recommended_free_slots, 2)
        self.assertEqual(plan.shortfall_slots, 9)
        self.assertIn("미등록 창고 항목 약 130칸", plan.note)

        # Profile B has independent stash config & stock
        prof_b = self.store.profiles.create("부캐에바", character_key="eva", activate=True)
        cfg_b = get_stash_config(self.store)
        self.assertEqual(cfg_b["profile_id"], prof_b.profile_id)
        self.assertEqual(cfg_b["capacity"], 114)  # Default, not Profile A's 136!
        plan_b = plan_stash_cleanup(self.store)
        self.assertEqual(plan_b.registered_used_slots, 0)


class StashPlannerAPIAndUITests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "v074.sqlite3"
        self.store = Store(self.db_path, check_same_thread=False)
        _seed_store(self.store)
        self.store.put("ID_Junk_Scrap", "stash", 15)
        self.store.put("ID_Ammo_Heavy", "stash", 4)
        self.store.put("ID_Ammo_Heavy", "bag", 0)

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

    def test_stash_cleanup_and_future_quest_rest_endpoints(self):
        status, cfg = self._req(
            "POST",
            "/api/stash/config",
            {"capacity": 136, "target_free": 12, "protect_future_quests": True, "protect_high_value": False},
        )
        self.assertEqual(status, 200)
        self.assertEqual(cfg["config"]["capacity"], 136)

        status, cl = self._req("GET", "/api/stash/cleanup?observed_used=130")
        self.assertEqual(status, 200)
        self.assertEqual(cl["capacity"], 136)
        self.assertEqual(cl["current_free_slots"], 6)
        self.assertEqual(cl["slots_to_free"], 6)
        self.assertEqual(cl["recommended_free_slots"], 2)
        self.assertEqual(cl["recommended"][0]["item_id"], "ID_Junk_Scrap")

        status, summary = self._req("GET", "/api/summary")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(summary["future_quest_items_count"], 2)
        self.assertEqual(summary["stash_overview"]["capacity"], 136)

        status, detail = self._req("GET", "/api/items/ID_Ammo_Heavy")
        self.assertEqual(status, 200)
        dec = detail["item"]["decision"]
        self.assertEqual(dec["future_required_total"], 10)
        self.assertEqual(dec["future_additional_needed"], 6)

    def test_tk_valuation_window_stash_cleanup_tab_smoke(self):
        from valuation_ui import ValuationWindow

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(gc.collect)
        self.addCleanup(root.destroy)

        app = SimpleNamespace(root=root, s=self.store, selected=None)
        win = ValuationWindow(app)
        self.addCleanup(win.win.destroy)
        win.stash_cap.set("136")
        win.stash_obs.set("132")
        win.stash_tgt.set("10")
        win.save_and_refresh_stash()
        self.assertIn("132/136칸", win.stash_summary.get())
        self.assertEqual(len(win.cleanup_table.get_children()), 1)


if __name__ == "__main__":
    unittest.main()
