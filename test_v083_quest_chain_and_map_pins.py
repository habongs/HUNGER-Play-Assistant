"""Regression & integration tests for v0.8.3:
- Migration v5 (`HA_QuestChain` 48 story quests, `HA_QuestPrerequisite` 47 acyclic DAG edges, `HA_V_QuestChainProgress`)
- Automatic strict-prerequisite inference: when Eloise #6 (`꼭 필요한 것들`) is active,
  #2 (`반죽 만들기`) and #4 (`마지막 불씨`) are excluded from future quests, active OCR leftovers,
  and map pins, while #8 (`어둠 밀어내기`) remains a true future quest — and explicit manual_confirmed
  active overrides are still preserved.
- `apply_quest_sync(..., auto_complete_prereqs=True)` + 1-click Undo + Journal Completed tab (`observed_tab='completed'`).
- Future-quest border opacity tuned to ~70% (`FUTURE_LAYER_ALPHA == 179`).
- Corrected Sarlat Farm / Jacques Bridge / Sombre Forest spring coordinates (`물 떠보기 · 분위기를 살피다`),
  personal `HA_MapBookmark` coordinate override, and edge-protrusion trimming in `detect_ingame_map_rect()`.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from core.api_service import AssistantAPIService
from full_slot_overlay import FUTURE_LAYER_ALPHA
from map_overlay import detect_ingame_map_rect
from quest_chain_seed import (
    SEED_QUEST_CHAINS,
    SEED_QUEST_PREREQUISITES,
    get_strict_ancestors,
    infer_passed_prerequisites_db,
    load_quest_prereq_graph_db,
)
from quest_map_guide import QUEST_MAP_PINS, resolve_map_quest_pins
from quest_ocr import ObservedQuest, apply_quest_sync, match_quest_observation, plan_quest_sync
from recommendation import evaluate_item, sync_catalog_objectives
from store import Store


def _seed_chain_store(db_path: Path) -> Store:
    s = Store(db_path, check_same_thread=True)
    rows = [
        ("ID_Mat_Flour", "Flour", "밀가루", "밀가루", "Materials", "Common", 30, 10, "C",
         json.dumps(["[메인] 엘루아즈 · 반죽 만들기 ×10"], ensure_ascii=False), 1),
        ("ID_Mat_Charcoal", "Charcoal", "목탄", "목탄", "Materials", "Common", 45, 20, "C",
         json.dumps(["[메인] 엘루아즈 · 마지막 불씨 ×15"], ensure_ascii=False), 1),
        ("ID_Mat_Rag", "Damp Rag", "축축한 헝겊", "축축한 헝겊", "Materials", "Common", 60, 10, "C",
         json.dumps(["[메인] 엘루아즈 · 최소한의 생필품 ×5"], ensure_ascii=False), 1),
        ("ID_Mat_Candle", "Votive Candle", "봉헌 초", "봉헌 초", "Quest", "Rare", 120, 5, "B",
         json.dumps(["[메인] 엘루아즈 · 그림자를 밀어내며 ×1"], ensure_ascii=False), 1),
        ("ID_Quest_SpringJB", "Jacques Bridge Spring Sample", "자크 다리 샘물 표본", "자크 다리 샘물 표본", "Quest", "Rare", 10, 1, "B",
         json.dumps(["[메인] 피로 · 표본 채취 ×1"], ensure_ascii=False), 1),
    ]
    with s.db:
        s.db.executemany(
            "INSERT INTO items(id,en,ko,base_ko,category,rarity,price,stack,tier,quests,active) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        for iid, en, ko, *_ in rows:
            s.db.execute("INSERT OR IGNORE INTO aliases(id,name,normalized) VALUES(?,?,?)", (iid, en, en.lower()))
            s.db.execute("INSERT OR IGNORE INTO aliases(id,name,normalized) VALUES(?,?,?)", (iid, ko, ko))
        s.set(
            "quest_titles",
            json.dumps(
                {
                    "t1:1": {"ko": "반죽 만들기", "en": "Making Dough", "aliases": []},
                    "t2:2": {"ko": "마지막 불씨", "en": "Last Embers", "aliases": []},
                    "t3:3": {"ko": "꼭 필요한 것들", "en": "Bare Necessities", "aliases": []},
                    "t4:4": {"ko": "어둠 밀어내기", "en": "Pushing Back The Shadows", "aliases": []},
                    "t5:5": {"ko": "물 떠보기", "en": "Testing The Waters", "aliases": []},
                },
                ensure_ascii=False,
            ),
        )
        sync_catalog_objectives(s)
    s.invalidate_caches()
    return s


class TestV083QuestChainAndMapPins(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = _seed_chain_store(Path(self.tmp.name) / "v083.sqlite3")
        self.addCleanup(self.store.db.close)

    def test_migration_v5_seeds_48_story_quests_and_acyclic_prerequisite_dag(self):
        self.assertEqual(len(SEED_QUEST_CHAINS), 48)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM HA_QuestChain").fetchone()[0], 48)
        self.assertEqual(
            self.store.db.execute("SELECT COUNT(*) FROM HA_QuestPrerequisite").fetchone()[0],
            len(SEED_QUEST_PREREQUISITES),
        )
        # Verify DAG has zero cycles (no quest is an ancestor of itself)
        graph = load_quest_prereq_graph_db(self.store.db)
        for qid in graph:
            self.assertNotIn(qid, get_strict_ancestors(graph, [qid]), f"Cycle detected at {qid}")
        # Verify HA_V_QuestChainProgress view works cleanly
        view_cnt = self.store.db.execute(
            "SELECT COUNT(*) FROM HA_V_QuestChainProgress WHERE profile_id=?",
            (self.store.active_profile_id,),
        ).fetchone()[0]
        self.assertEqual(view_cnt, 48)

    def test_downstream_active_quest_suppresses_passed_prerequisites_in_recommendations_map_and_api(self):
        # User is on Eloise #6 (꼭 필요한 것들) + Piro #4 (물 떠보기);
        # simulate past Eloise #2 (반죽 만들기) left as OCR-only in_progress & #4 (마지막 불씨) untouched.
        self.store.planner.set_state(
            "[메인] 엘루아즈 · 최소한의 생필품", "pinned", manual_confirmed=False, source="tracker_ocr"
        )
        self.store.planner.set_state(
            "[메인] 엘루아즈 · 반죽 만들기", "in_progress", manual_confirmed=False, source="journal_ocr"
        )
        self.store.planner.set_state(
            "[메인] 피로 · 표본 채취", "in_progress", manual_confirmed=False, source="journal_ocr"
        )

        # 1. Recommendation engine: Flour (#2) & Charcoal (#4) must NOT appear as active or future quests;
        #    Damp Rag (#6) MUST stay active; Votive Candle (#8) MUST stay future quest!
        dec_flour = evaluate_item(self.store, "ID_Mat_Flour")
        dec_charcoal = evaluate_item(self.store, "ID_Mat_Charcoal")
        dec_rag = evaluate_item(self.store, "ID_Mat_Rag")
        dec_candle = evaluate_item(self.store, "ID_Mat_Candle")

        self.assertEqual(dec_flour.quest_names, ())
        self.assertEqual(dec_flour.future_quests, ())
        self.assertEqual(dec_charcoal.quest_names, ())
        self.assertEqual(dec_charcoal.future_quests, ())
        self.assertTrue(dec_rag.has_active_quest)
        self.assertEqual(len(dec_candle.future_quests), 1)
        self.assertEqual(dec_candle.future_quests[0].quest_id, "[메인] 엘루아즈 · 그림자를 밀어내며")

        # 2. Map pins on Sarlat Farm: ONLY 물 떠보기 (Testing The Waters) should show; 반죽 만들기 MUST NOT show!
        pins, others = resolve_map_quest_pins(self.store, "sarlat_farm")
        self.assertEqual(len(pins), 1)
        self.assertEqual(pins[0].quest_id, "[메인] 피로 · 표본 채취")
        self.assertIn("분위기를 살피다", pins[0].title_ko)
        self.assertAlmostEqual(pins[0].nx, 0.2541, places=3)
        self.assertAlmostEqual(pins[0].ny, 0.9139, places=3)
        self.assertIn("피로 메인 #4/9", pins[0].chain_label)
        self.assertGreaterEqual(others.get("jacques_bridge", 0), 2)

        # 3. Local API exposes chain order and marks passed prerequisites completed (inferred_completed=True)
        api = AssistantAPIService(self.store)
        qlist = {q["key"]: q for q in api.list_quests()["quests"]}
        self.assertEqual(qlist["[메인] 엘루아즈 · 최소한의 생필품"]["chain_order"], 6)
        self.assertEqual(qlist["[메인] 엘루아즈 · 최소한의 생필품"]["chain_total"], 10)
        self.assertEqual(qlist["[메인] 엘루아즈 · 반죽 만들기"]["state"], "completed")
        self.assertTrue(qlist["[메인] 엘루아즈 · 반죽 만들기"]["inferred_completed"])

    def test_auto_complete_prereqs_on_sync_and_undo_and_journal_completed_tab(self):
        # Companion Korean alias '분위기를 살피다' must also resolve cleanly to Testing The Waters
        obs_comp = ObservedQuest(source="journal_ocr", title_raw="분위기를 살피다", giver_raw="피로")
        m_comp = match_quest_observation(self.store, obs_comp)
        self.assertEqual(m_comp.confidence, "confirmed")
        self.assertEqual(m_comp.matched_quest_id, "[메인] 피로 · 표본 채취")

        # Syncing Eloise #6 with auto_complete_prereqs=True advances #1..#5 to completed and is 1-click undoable
        obs = [ObservedQuest(source="journal_ocr", title_raw="꼭 필요한 것들", giver_raw="엘루아즈")]
        prop = plan_quest_sync(self.store, obs, screen_type="journal")
        batch_id, applied = apply_quest_sync(
            self.store, prop, apply_conflicts=False, auto_complete_prereqs=True
        )
        self.assertGreaterEqual(applied, 6)  # #6 in_progress + #1..#5 chain_inferred completed
        j = self.store.planner.journal()
        self.assertEqual(j["[메인] 엘루아즈 · 최소한의 생필품"]["state"], "in_progress")
        self.assertEqual(j["[메인] 엘루아즈 · 반죽 만들기"]["state"], "completed")
        self.assertEqual(j["[메인] 엘루아즈 · 마지막 불씨"]["state"], "completed")

        # 1-click Undo restores everything cleanly
        reverted = self.store.planner.undo_change_batch(batch_id)
        self.assertEqual(reverted, applied)
        j_after = self.store.planner.journal()
        self.assertEqual(j_after["[메인] 엘루아즈 · 최소한의 생필품"]["state"], "reference_candidate")
        self.assertEqual(j_after["[메인] 엘루아즈 · 반죽 만들기"]["state"], "reference_candidate")

        # Journal Completed tab observation marks quest 'completed' instead of 'in_progress'
        obs_done = [
            ObservedQuest(
                source="journal_ocr",
                title_raw="반죽 만들기",
                giver_raw="엘루아즈",
                observed_tab="completed",
            )
        ]
        prop_done = plan_quest_sync(self.store, obs_done, screen_type="journal")
        self.assertEqual(prop_done.changes[0].proposed_status, "completed")
        apply_quest_sync(self.store, prop_done, apply_conflicts=False)
        self.assertEqual(self.store.planner.journal()["[메인] 엘루아즈 · 반죽 만들기"]["state"], "completed")

    def test_future_alpha_70_percent_and_map_border_protrusion_trim_and_bookmark_override(self):
        self.assertEqual(FUTURE_LAYER_ALPHA, 179)

        # Verify all 3 Testing The Waters spring coordinates updated
        springs = {
            p.map_id: (p.nx, p.ny)
            for p in QUEST_MAP_PINS
            if p.quest_id == "[메인] 피로 · 표본 채취"
        }
        self.assertEqual(springs["sarlat_farm"], (0.2541, 0.9139))
        self.assertEqual(springs["jacques_bridge"], (0.3436, 0.8787))
        self.assertEqual(springs["sombre_forest"], (0.7882, 0.4487))

        # Square map at (448, 27, 1024, 1024) with a stray 18px bright HUD icon sticking out on left & top
        screen = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        screen[27:1051, 448:1472] = (176, 190, 200)
        screen[40:72, 430:448] = (180, 192, 202)   # stray left HUD protrusion (32px tall, < 4% height)
        screen[11:27, 500:540] = (180, 192, 202)   # stray top HUD protrusion (40px wide, < 4% width)
        rect = detect_ingame_map_rect(screen)
        self.assertIsNotNone(rect)
        mx, my, mw, mh = rect
        self.assertAlmostEqual(mx, 448, delta=6)
        self.assertAlmostEqual(my, 27, delta=6)
        self.assertAlmostEqual(mw, 1024, delta=10)
        self.assertAlmostEqual(mh, 1024, delta=10)

        # Personal HA_MapBookmark linked to a quest overrides its default pin coordinates cleanly
        self.store.planner.set_state("[메인] 피로 · 표본 채취", "in_progress", manual_confirmed=True)
        with self.store.db:
            self.store.db.execute(
                """INSERT INTO HA_MapBookmark(profile_id, map_key, category, label, pos_x, pos_y, related_quest_id)
                   VALUES(?, 'Sarlat Farm', 'quest', '내 샘물 보정', 0.281, 0.872, ?)""",
                (self.store.active_profile_id, "[메인] 피로 · 표본 채취"),
            )
        pins, _ = resolve_map_quest_pins(self.store, "sarlat_farm")
        self.assertEqual(len(pins), 1)
        self.assertAlmostEqual(pins[0].nx, 0.281, places=3)
        self.assertAlmostEqual(pins[0].ny, 0.872, places=3)
        self.assertEqual(pins[0].precision, "user_bookmark")


if __name__ == "__main__":
    unittest.main()
