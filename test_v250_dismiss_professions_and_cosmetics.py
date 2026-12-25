"""v2.5.0 Regression Tests:
  1. Zero-Lag Instant Overlay Dismiss on M / Tab / Esc (hook-free GetAsyncKeyState)
  2. Equipped Profession Current & Next-Tier Progression Materials + 163 Recipe Prefix Auto-Detection
  3. Cosmetic Skin Required Items (Discovered Owned + Level-Up Locked, never fabricating locked recipes)
  4. '[' OCR Scanner for Appearance ('외형') & Château Crafting/Refining Screens (+ REST API E2E)
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import quote
from urllib.request import Request, urlopen

from core.overlay_engine import OverlayDismissKeyWatcher, VK_ESCAPE, VK_M, VK_TAB
from core.profession_cosmetics import (
    detect_recipe_item_profession,
    get_profession_materials_roadmap,
    list_cosmetic_schemas,
    load_profession_cosmetics_data,
    save_cosmetic_schema,
    set_cosmetic_status,
    skill_level_to_tier,
    upsert_crafting_recipe,
)
from economy import Economy, canonical_profession_key
from full_slot_overlay import FullSlotOverlaySession, build_slot_marks
from games.hunger.cosmetic_craft_ocr import (
    detect_cosmetic_or_crafting_screen,
    parse_cosmetic_ingredient_lines,
    parse_crafting_material_lines,
    resolve_item_name_for_scan,
)
from hover import Session
from hover_border import Border
from local_api import create_local_api_server
from recommendation import COSMETIC_COLOR, PROFESSION_COLOR, evaluate_item
from stash_planner import plan_stash_cleanup
from store import Store


def _seed_store(store: Store) -> None:
    items = [
        ("ID_Common_LeadOre", "Lead Ore", "납광석", "납광석", "Generic", "Common", 120, 10, "D", "[]"),
        ("ID_Common_LeadBar", "Lead Bar", "납괴", "납괴", "Generic", "Common", 300, 10, "D", "[]"),
        ("ID_Uncommon_CopperOre", "Copper Ore", "구리 광석", "구리 광석", "Generic", "Uncommon", 350, 10, "C", "[]"),
        ("ID_Uncommon_CopperBar", "Copper Bar", "구리 주괴", "구리 주괴", "Generic", "Uncommon", 780, 10, "C", "[]"),
        ("ID_Common_BoltOfBurlapCloth", "Bolt Of Burlap Cloth", "삼베 원단 한 필", "삼베 원단 한 필", "Generic", "Common", 260, 5, "D", "[]"),
        ("ID_Uncommon_BoltOfLinenCloth", "Bolt Of Linen Cloth", "리넨 원단 한 필", "리넨 원단 한 필", "Generic", "Uncommon", 620, 5, "C", "[]"),
        ("ID_HipBag_Common01", "Moist Pouch", "눅눅한 주머니", "눅눅한 주머니", "Bags", "Common", 500, 1, "D", "[]"),
        ("ID_Common_FilthyBritches", "Filthy Britches", "더러운 바지", "더러운 바지", "Generic", "Common", 150, 5, "D", "[]"),
        ("ID_Common_LatchHook", "Latch Hook", "걸쇠 갈고리", "걸쇠 갈고리", "Generic", "Common", 180, 10, "D", "[]"),
        ("ID_Common_DampRag", "Damp Rag", "축축한 헝겊", "축축한 헝겊", "Generic", "Common", 100, 10, "D", '["[메인] 엘로이즈 · 꼭 필요한 것들 ×5"]'),
        ("ID_Recipe_Outfitter_Test", "Outfitter Recipe - Damp Knapsack", "복식 제작자의 제작법 - 축축한 배낭", "복식 제작자의 제작법 - 축축한 배낭", "Recipes", "Uncommon", 450, 1, "C", "[]"),
        ("ID_Recipe_Cosmetic_Noble", "Noble", "귀족", "귀족", "Recipes", "Rare", 900, 1, "B", "[]"),
    ]
    with store.db:
        store.db.executemany(
            "INSERT OR REPLACE INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) VALUES(?,?,?,?,?,?,?,?,?,?,1)",
            items,
        )
    store.invalidate_caches()


class TestV250InstantOverlayDismiss(unittest.TestCase):
    def test_dismiss_watcher_fires_rising_edge_for_m_tab_esc_only_when_active(self):
        events: list[str] = []
        pressed: set[int] = set()
        game_active = [True]

        w = OverlayDismissKeyWatcher(
            None,
            is_game_foreground=lambda: game_active[0],
            is_map_visible=lambda: True,
            is_menu_overlay_visible=lambda: True,
            on_dismiss_map=lambda reason: events.append(f"map:{reason}"),
            on_dismiss_menu=lambda reason: events.append(f"menu:{reason}"),
            key_state_fn=lambda vk: vk in pressed,
        )
        # 1. Idle poll -> nothing
        self.assertEqual(w.poll_once(), [])
        # 2. Press M -> dismisses map once, holding M does NOT double-fire
        pressed.add(VK_M)
        self.assertEqual(w.poll_once(), ["map:M"])
        self.assertEqual(w.poll_once(), [])
        pressed.clear()
        w.poll_once()
        # 3. Press Tab -> dismisses menu overlays once
        pressed.add(VK_TAB)
        self.assertEqual(w.poll_once(), ["menu:Tab"])
        self.assertEqual(w.poll_once(), [])
        pressed.clear()
        w.poll_once()
        # 4. Press Esc -> dismisses both map & menu overlays immediately
        pressed.add(VK_ESCAPE)
        fired = w.poll_once()
        self.assertIn("map:Esc", fired)
        self.assertIn("menu:Esc", fired)
        pressed.clear()
        w.poll_once()
        # 5. Inactive game window -> zero triggers even if Tab/M pressed
        game_active[0] = False
        pressed.update({VK_M, VK_TAB, VK_ESCAPE})
        self.assertEqual(w.poll_once(), [])
        self.assertEqual(len(events), 4)

    def test_full_slot_suppress_for_and_hover_dismiss_instant(self):
        class _DummyOverlay:
            def __init__(self):
                self.visible = True
                self.hides = 0

            def hide(self):
                self.visible = False
                self.hides += 1

        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "t.sqlite3")
            try:
                ov = _DummyOverlay()
                sess = FullSlotOverlaySession(
                    store,
                    target=lambda: None,
                    overlay=ov,  # type: ignore[arg-type]
                    high_price=1000,
                    status=lambda _s: None,
                    engine=object(),
                )
                sess.suppress_for(0.65, now=100.0)
                self.assertFalse(ov.visible)
                self.assertGreaterEqual(ov.hides, 1)
                self.assertGreater(sess._suppressed_until, 100.6)
                sess.tick(100.3)  # suppressed -> no submit
                self.assertIsNone(sess._pending)

                hov_ov = _DummyOverlay()
                h_sess = Session(
                    store,
                    target=lambda: None,
                    factory=lambda: None,
                    border=hov_ov,
                    price=lambda: 1000,
                    status=lambda _s: None,
                )
                h_sess.displayed = True
                h_sess.slot = (10, 10, 80, 80)
                h_sess.dismiss_instant()
                self.assertFalse(h_sess.displayed)
                self.assertIsNone(h_sess.slot)
                self.assertGreaterEqual(hov_ov.hides, 1)
            finally:
                store.db.close()


class TestV250ProfessionsAndCosmetics(unittest.TestCase):
    def test_korean_aliases_and_recipe_prefix_detection(self):
        self.assertEqual(canonical_profession_key("수색꾼"), "scavenger")
        self.assertEqual(canonical_profession_key("장비 장인"), "outfitter")
        self.assertEqual(canonical_profession_key("복식 제작자"), "outfitter")
        self.assertEqual(canonical_profession_key("장인"), "artificer")
        self.assertEqual(detect_recipe_item_profession("Outfitter Recipe - Damp Knapsack"), "outfitter")
        self.assertEqual(detect_recipe_item_profession("", "장비 장인의 제작법 - 가방"), "outfitter")
        self.assertIsNone(detect_recipe_item_profession("Noble", "귀족"))
        self.assertEqual(skill_level_to_tier(3)[:3], (1, "apprentice", "견습생"))
        self.assertEqual(skill_level_to_tier(75)[:3], (2, "journeyman", "숙련공"))
        self.assertEqual(skill_level_to_tier(300)[:3], (5, "mastercrafter", "대가"))

    def test_current_vs_next_tier_professions_and_cosmetic_priority_and_stash_protection(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "t.sqlite3")
            try:
                _seed_store(store)
                # Ensure active profile is Gabriel Lv.24 with Scavenger Lv.3 + Outfitter Lv.2
                prof = store.profiles.active()
                store.profiles.update(prof.profile_id, character_key="gabriel", character_level=24)
                Economy(store).set_equipped_professions([("수색꾼", 3), ("장비 장인", 2)], replace_slots=True)
                store.invalidate_caches()

                # 1. Current tier material (Lead Ore -> Scavenger T1)
                dec_lead = evaluate_item(store, "ID_Common_LeadOre")
                self.assertTrue(dec_lead.profession_material)
                self.assertFalse(dec_lead.profession_next_tier)
                self.assertIn("직업(현재)", dec_lead.profession_note)
                self.assertIn("납괴", dec_lead.profession_note)

                # 2. Next-tier upcoming material (Copper Ore -> Scavenger T2 Lv.75!)
                dec_copper = evaluate_item(store, "ID_Uncommon_CopperOre")
                self.assertFalse(dec_copper.profession_material)
                self.assertTrue(dec_copper.profession_next_tier)
                self.assertIn("직업(다음 등급)", dec_copper.profession_note)
                self.assertIn("75", dec_copper.profession_note)

                # 3. Own-profession recipe auto-detected WITHOUT manual HA_recipe_jobs entry!
                dec_rec = evaluate_item(store, "ID_Recipe_Outfitter_Test")
                self.assertTrue(dec_rec.profession_material)
                self.assertIn("내 직업 제작법", dec_rec.profession_note)
                self.assertIn("장비 장인", dec_rec.profession_note)

                # 4. Cosmetic Skin required item (Filthy Britches ×2 for '도망치는 애송이')
                store.put("ID_Common_FilthyBritches", "stash", 1)
                store.put("ID_Common_FilthyBritches", "bag", 0)
                dec_skin = evaluate_item(store, "ID_Common_FilthyBritches")
                self.assertTrue(dec_skin.cosmetic_needed)
                self.assertIn("도망치는 애송이", dec_skin.cosmetic_schemas)
                self.assertIn("외형(스킨)", dec_skin.cosmetic_note)
                self.assertIn("부족 1개", dec_skin.cosmetic_note)
                self.assertIn("외형(스킨)", dec_skin.card_detail)

                # 5. Cosmetic Schema Blueprint drop item (Recipes without profession prefix)
                dec_bp = evaluate_item(store, "ID_Recipe_Cosmetic_Noble")
                self.assertTrue(dec_bp.cosmetic_needed)
                self.assertIn("외형(스킨) 도안", dec_bp.cosmetic_note)

                # 6. Active quest ALWAYS beats Cosmetic/Profession priority!
                store.planner.set_state("[메인] 엘로이즈 · 꼭 필요한 것들", "in_progress")
                store.put("ID_Common_DampRag", "stash", 1)
                store.put("ID_Common_DampRag", "bag", 0)
                save_cosmetic_schema(
                    store,
                    name_ko="테스트 외형",
                    character_key="gabriel",
                    status="discovered",
                    ingredients=[{"item_id": "ID_Common_DampRag", "required_qty": 2}],
                )
                dec_q = evaluate_item(store, "ID_Common_DampRag")
                self.assertEqual(dec_q.kind, "essential")
                self.assertTrue(dec_q.has_active_quest)
                self.assertIn("Q!", dec_q.badge)
                self.assertTrue(dec_q.cosmetic_needed)

                # 7. Stash cleanup protects needed cosmetic qty (Filthy Britches stash=2, need=2 -> protected!)
                store.put("ID_Common_FilthyBritches", "stash", 2)
                store.put("ID_Common_FilthyBritches", "bag", 0)
                plan = plan_stash_cleanup(store, capacity=20, target_free=10)
                prot_ids = {p.item_id: p.reason for p in plan.protected_items}
                self.assertIn("ID_Common_FilthyBritches", prot_ids)
                self.assertIn("외형", prot_ids["ID_Common_FilthyBritches"])

                # 8. Marking skin 'crafted' immediately clears cosmetic_needed!
                set_cosmetic_status(store, "gabriel:outfit:fleeing_fledgling", "crafted")
                dec_after = evaluate_item(store, "ID_Common_FilthyBritches")
                self.assertFalse(dec_after.cosmetic_needed)

                # 9. Level-up locked skin computes exact remaining levels & NEVER fabricates ingredients
                schemas = list_cosmetic_schemas(store, character_key="gabriel")
                traveller = next(s for s in schemas if s["schema_id"] == "gabriel:outfit:clever_traveller")
                self.assertEqual(traveller["status"], "locked_level")
                self.assertEqual(traveller["unlock_level"], 40)
                self.assertEqual(traveller["levels_remaining"], 16)
                self.assertEqual(
                    [(i["item_id"], i["required_qty"]) for i in traveller["ingredients"]],
                    [
                        ("ID_Rare_LeatherTrimmings", 7),
                        ("ID_Uncommon_TannedHide", 5),
                        ("ID_Common_Brassplate", 1),
                    ],
                )

                # 10. Profession roadmap splits current vs next tier cleanly
                roadmap = get_profession_materials_roadmap(store)
                by_p = {p["profession"]: p for p in roadmap["professions"]}
                self.assertIn("scavenger", by_p)
                self.assertIn("outfitter", by_p)
                self.assertEqual(by_p["scavenger"]["next_min_level"], 75)
                self.assertTrue(any(r["name_ko"] == "납괴" for r in by_p["scavenger"]["current_recipes"]))
                self.assertTrue(any(r["name_ko"] == "구리 주괴" for r in by_p["scavenger"]["next_recipes"]))
            finally:
                store.db.close()

    def test_ocr_parsers_and_rest_api_e2e(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "t.sqlite3", check_same_thread=False)
            server = create_local_api_server(store, host="127.0.0.1", port=0)
            port = server.server_address[1]
            import threading

            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                _seed_store(store)
                # OCR parser tests (including WinRT Hanja '乂' for '×')
                self.assertEqual(
                    detect_cosmetic_or_crafting_screen(
                        [{"text": "재료 추가", "x": 1400, "y": 720, "w": 80, "h": 20}], (1080, 1920, 3)
                    ),
                    "cosmetic",
                )
                self.assertEqual(
                    detect_cosmetic_or_crafting_screen(
                        [{"text": "Required Materials", "x": 900, "y": 540, "w": 180, "h": 20}], (1080, 1920, 3)
                    ),
                    "chateau_crafting",
                )
                cos_ings = parse_cosmetic_ingredient_lines(
                    ["재료 추가", "* 더러운 바지 乂2", "* 걸쇠 갈고리 ×2 +", "외형 제작"], store
                )
                self.assertEqual(len(cos_ings), 2)
                self.assertEqual(cos_ings[0]["item_id"], "ID_Common_FilthyBritches")
                self.assertEqual(cos_ings[0]["required_qty"], 2)
                self.assertEqual(cos_ings[1]["item_id"], "ID_Common_LatchHook")
                self.assertEqual(cos_ings[1]["required_qty"], 2)

                craft_ings = parse_crafting_material_lines(
                    ["• Required Materials", "* 삼베 원단한필 0/3", "* 납광석", "0/2"], store
                )
                self.assertEqual(len(craft_ings), 2)
                self.assertEqual(craft_ings[0]["item_id"], "ID_Common_BoltOfBurlapCloth")
                self.assertEqual(craft_ings[0]["required_qty"], 3)
                self.assertEqual(craft_ings[1]["item_id"], "ID_Common_LeadOre")
                self.assertEqual(craft_ings[1]["required_qty"], 2)

                # REST API E2E (/api/cosmetics, /api/professions/materials, /api/professions/recipes)
                def req(method: str, path: str, body=None):
                    data = json.dumps(body).encode("utf-8") if body is not None else None
                    r = Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
                    with urlopen(r, timeout=5) as resp:
                        return json.loads(resp.read().decode("utf-8"))

                c_list = req("GET", "/api/cosmetics")
                self.assertTrue(any(c["name_ko"] == "도망치는 애송이" for c in c_list["cosmetics"]))

                c_new = req("POST", "/api/cosmetics", {
                    "name_ko": "테스트 외형 스킨",
                    "slot_type": "bag",
                    "status": "discovered",
                    "ingredients": [{"item_id": "ID_Common_LatchHook", "required_qty": 3}],
                })
                self.assertTrue(c_new["ok"])
                sid = c_new["cosmetic"]["schema_id"]

                item_d = req("GET", "/api/items/ID_Common_LatchHook")
                self.assertTrue(item_d["item"]["cosmetic_needed"])

                c_del = req("DELETE", f"/api/cosmetics/{quote(sid, safe='')}")
                self.assertTrue(c_del["ok"])

                Economy(store).set_equipped_professions([("scavenger", 3), ("outfitter", 2)])
                pm = req("GET", "/api/professions/materials")
                self.assertEqual(len(pm["professions"]), 2)

                rec_res = req("POST", "/api/professions/recipes", {
                    "profession": "outfitter",
                    "name_ko": "축축한 배낭",
                    "rank_tier": "apprentice",
                    "min_skill_level": 10,
                    "ingredients": [{"item_id": "ID_Common_BoltOfBurlapCloth", "required_qty": 4}],
                })
                self.assertTrue(rec_res["ok"])
            finally:
                server.shutdown()
                server.server_close()
                store.db.close()

    def test_seed_json_has_all_9_professions_and_5_tiers(self):
        data = load_profession_cosmetics_data()
        self.assertEqual(len(data["professions"]), 9)
        for pkey, pmeta in data["professions"].items():
            for t in ("1", "2", "3", "4", "5"):
                self.assertIn(t, pmeta["tiers"], f"Missing tier {t} for {pkey}")
                self.assertTrue(len(pmeta["tiers"][t]["materials"]) >= 2)

    def test_seed_70_cosmetics_schlag_shortsword_and_warm_mastery_ocr(self):
        import sys
        import numpy as np
        from games.hunger.growth_ocr import boxes_already_resolve_mastery_branch

        data = load_profession_cosmetics_data()
        seeds = data["seed_cosmetics"]
        self.assertGreaterEqual(len(seeds), 70)
        by_id = {s["schema_id"]: s for s in seeds}
        self.assertIn("all:weapon:schlag_shortsword", by_id)
        schlag = by_id["all:weapon:schlag_shortsword"]
        self.assertEqual(schlag["name_ko"], "슐라크 - 숏소드")
        self.assertEqual(schlag["name_en"], "Schlag - Short Sword")
        ing_map = {it["item_id"]: it["required_qty"] for it in schlag["ingredients"]}
        self.assertEqual(
            ing_map,
            {
                "ID_Uncommon_TannedHide": 1,
                "ID_Uncommon_Pitch": 2,
                "ID_Common_BogIron": 5,
            },
        )

        # Verify shared weapon blueprint material ('all') highlights for ANY character & suppresses discovered blueprint drop
        from core.profession_cosmetics import ensure_profession_cosmetics_schema

        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "schlag.sqlite3")
            try:
                rows = [
                    ("ID_Uncommon_TannedHide", "Tanned Hide", "무두질한 가죽", "무두질한 가죽", "Generic", "Uncommon", 10, 10, "C", "[]"),
                    ("ID_Uncommon_Pitch", "Pitch", "역청", "역청", "Generic", "Uncommon", 10, 10, "C", "[]"),
                    ("ID_Common_BogIron", "Bog Iron", "늪철", "늪철", "Generic", "Common", 10, 10, "D", "[]"),
                    ("ID_Rec_C_ShortSword_Uncommon01", "Schlag - Short Sword", "슐라크 - 숏소드", "슐라크 - 숏소드", "Recipes", "Uncommon", 10, 1, "C", "[]"),
                ]
                with store.db:
                    store.db.executemany(
                        "INSERT OR REPLACE INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                        rows,
                    )
                store.invalidate_caches()
                store.profiles.update(store.active_profile_id, character_key="eva", character_level=20)
                ensure_profession_cosmetics_schema(store.db, seed=True)
                store.invalidate_caches()

                dec_pitch = evaluate_item(store, "ID_Uncommon_Pitch")
                self.assertTrue(dec_pitch.cosmetic_needed)
                self.assertIn("슐라크 - 숏소드", dec_pitch.cosmetic_note)

                dec_bp = evaluate_item(store, "ID_Rec_C_ShortSword_Uncommon01")
                self.assertFalse(dec_bp.cosmetic_needed)
            finally:
                store.db.close()

        # Verify 0.1ms branch short-circuit helper & warm WinRT OCR daemon
        boxes = [
            {"text": "지구력", "x": 1340, "y": 210, "w": 90, "h": 32},
            {"text": "달리기 기력 소모가 24% -> 30% 감소합니다.", "x": 1340, "y": 268, "w": 420, "h": 24},
        ]
        self.assertTrue(boxes_already_resolve_mastery_branch(boxes, (1080, 1920, 3)))
        self.assertFalse(boxes_already_resolve_mastery_branch([], (1080, 1920, 3)))

        if sys.platform == "win32":
            import win_ocr

            blank = np.full((64, 160, 3), 20, dtype=np.uint8)
            self.assertEqual(win_ocr.recognize_bgr_warm(blank, language="ko", want_boxes=False), [])


if __name__ == "__main__":
    unittest.main()
