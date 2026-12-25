"""v0.7.0 automated tests: multi-profile isolation, safe SQLite migration/rollback,
unified quest-over-price recommendation, Eloise/Louis mandatory regression scenarios,
and Journal/Field Tracker OCR (synthetic vs original Temp PNGs clearly separated).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from hover import Session
from hover_target import Sample
from loot_hint import evaluate
from migrations import check_integrity, migrate
from quest_ocr import (
    ObservedObjective,
    ObservedQuest,
    apply_quest_sync,
    match_quest_observation,
    parse_objective_line,
    plan_quest_sync,
    read_field_tracker_screen,
    read_journal_screen,
)
from recommendation import evaluate_item
from store import Store
from valuation import plan_bag


TEMP_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Temp"
ORIG_JOURNAL = TEMP_DIR / "codex-clipboard-5bec4a47-48f4-498f-8595-e7fd0a8dfa83.png"
ORIG_TRACKER = TEMP_DIR / "codex-clipboard-0cdbf4c4-9fe4-459d-ad2a-68f50271df6d.png"
LIVE_DB = Path(os.environ.get("LOCALAPPDATA", "")) / "HungerLocalAssistant" / "hunger.sqlite3"


def _sqlite_clone(src: Path, dst: Path) -> None:
    con_src = sqlite3.connect(str(src))
    con_dst = sqlite3.connect(str(dst))
    try:
        con_src.backup(con_dst)
    finally:
        con_dst.close()
        con_src.close()


def _seed_regression_items(store: Store) -> None:
    items = [
        ("ID_Common_DampRag", "Damp Rag", "축축한 헝겊", "Generic", 4, 5,
         ["[메인] 엘루아즈 · 최소한의 생필품 ×5"]),
        ("ID_Common_TallowBalm", "Tallow Balm", "우지 연고", "Generic", 6, 10,
         ["[메인] 엘루아즈 · 최소한의 생필품 ×10", "[일간] 피로 · 그을음과 연고 ×1"]),
        ("ID_Common_Saltpetre", "Saltpetre", "초석", "Generic", 3, 20,
         ["[메인] 엘루아즈 · 최소한의 생필품 ×20"]),
        ("ID_Common_ThickBranch", "Thick Branch", "굵은 나뭇가지", "Generic", 18, 10,
         ["[메인] 루이 · 아이 장난 ×2"]),
        ("ID_Valuable_Goblet", "Silver Goblet", "은 잔", "Trophies", 1500, 1, []),
        ("ID_Neutral_Relic", "Old Locket", "낡은 로켓", "Trophies", 400, 1, []),
        ("ID_Shared_Coal", "Charcoal", "목탄", "Generic", 10, 15,
         ["[메인] 엘루아즈 · 마지막 불씨 ×15", "[일간] 엘루아즈 · 추가 연료 ×5"]),
    ]
    with store.db:
        for iid, en, ko, cat, price, stack, quests in items:
            store.db.execute(
                "INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                (iid, en, ko, ko, cat, "Common", price, stack, "C", json.dumps(quests, ensure_ascii=False)),
            )
            store.alias(iid, en)
            store.alias(iid, ko)
        # Seed patch title mapping for Bare Necessities & Child's Play
        store.set(
            "quest_titles",
            json.dumps(
                {
                    "tok_bare": {"ko": "꼭 필요한 것들", "en": "Bare Necessities", "aliases": []},
                    "tok_child": {"ko": "애들 장난", "en": "Child's Play", "aliases": []},
                },
                ensure_ascii=False,
            ),
        )
    store.invalidate_caches()


class MigrationSafetyTests(unittest.TestCase):
    def test_legacy_migration_creates_backup_preserves_data_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "legacy.sqlite3"
            # Build a pre-v0.7.0 database with legacy user data + unmappable row
            con = sqlite3.connect(db_path)
            con.executescript(
                """
                CREATE TABLE items(id TEXT PRIMARY KEY,en TEXT NOT NULL,ko TEXT NOT NULL,base_ko TEXT NOT NULL,category TEXT,rarity TEXT,price INTEGER,stack INTEGER,tier TEXT,quests TEXT,active INTEGER DEFAULT 1);
                CREATE TABLE aliases(id TEXT,name TEXT,normalized TEXT,PRIMARY KEY(id,normalized));
                CREATE TABLE loc_keys(id TEXT,ns TEXT,k TEXT,source_hash INTEGER,PRIMARY KEY(id,ns,k));
                CREATE TABLE stock(id TEXT,place TEXT,qty INTEGER,seen TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(id,place));
                CREATE TABLE preferences(id TEXT PRIMARY KEY,target INTEGER,locked INTEGER DEFAULT 0,recipe_known INTEGER DEFAULT 0);
                CREATE TABLE quest_state(qkey TEXT PRIMARY KEY,state TEXT NOT NULL);
                CREATE TABLE settings(k TEXT PRIMARY KEY,v TEXT);
                CREATE TABLE history(ts TEXT DEFAULT CURRENT_TIMESTAMP,kind TEXT,detail TEXT);
                CREATE TABLE translation_history(ts TEXT DEFAULT CURRENT_TIMESTAMP,id TEXT,old TEXT,new TEXT,hash TEXT);
                INSERT INTO items VALUES('ID_A','Apple','사과','사과','Food','',10,5,'','["[메인] 루이 · 테스트 ×3"]',1);
                INSERT INTO stock VALUES('ID_A','stash',7,'2026-12-10 00:00:00');
                INSERT INTO stock VALUES('UNMAPPED_OLD_ID','bag',2,'2026-12-10 00:00:00');
                INSERT INTO preferences VALUES('ID_A',10,1,0);
                INSERT INTO quest_state VALUES('[메인] 루이 · 테스트','tracking');
                INSERT INTO quest_state VALUES('[구버전] 삭제된 퀘스트','completed');
                """
            )
            con.commit()
            con.close()

            store = Store(db_path)
            try:
                info = store.migration_info
                self.assertEqual(info["migrated"], [1, 2, 3, 4, 5, 6, 7])
                self.assertEqual(info["integrity"], "ok")
                self.assertTrue(Path(info["backup_path"]).is_file())
                self.assertEqual(store.count("ID_A", "stash"), 7)
                self.assertEqual(store.count("UNMAPPED_OLD_ID", "bag"), 2)  # Unmappable row preserved!
                self.assertEqual(store.pref("ID_A")["locked"], 1)
                j = store.planner.journal()
                self.assertEqual(j["[메인] 루이 · 테스트"]["state"], "in_progress")
                self.assertEqual(j["[구버전] 삭제된 퀘스트"]["state"], "completed")  # Unmappable quest preserved!

                # Re-running migrate is strictly idempotent and creates no extra backup
                info2 = migrate(store.db, db_path)
                self.assertEqual(info2["migrated"], [])
                self.assertEqual(info2["backup_path"], "")
                self.assertTrue(check_integrity(store.db)[0])
            finally:
                store.db.close()

    def test_migration_failure_rolls_back_and_restores_backup(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "rollback.sqlite3"
            con = sqlite3.connect(db_path)
            con.executescript(
                """
                CREATE TABLE stock(id TEXT,place TEXT,qty INTEGER,seen TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(id,place));
                CREATE TABLE settings(k TEXT PRIMARY KEY,v TEXT);
                INSERT INTO stock VALUES('ID_KEEP','stash',42,'2026-12-10');
                """
            )
            con.commit()
            with self.assertRaises(RuntimeError):
                migrate(con, db_path, fail_on_version=2)

            # Backup restored cleanly — DB has zero partial migration tables and preserves original stock
            con2 = sqlite3.connect(db_path)
            try:
                self.assertTrue(check_integrity(con2)[0])
                self.assertEqual(con2.execute("SELECT qty FROM stock WHERE id='ID_KEEP'").fetchone()[0], 42)
                self.assertIsNone(
                    con2.execute("SELECT 1 FROM sqlite_master WHERE name='HA_SchemaMigration'").fetchone()
                )
            finally:
                con2.close()


class MandatoryRegressionScenarioTests(unittest.TestCase):
    """Covers all 6 mandatory Eloise/Louis/Profile regression cases from the specification."""

    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        _seed_regression_items(self.s)
        self.prof_a = self.s.profiles.create("가브리엘 본캐", "gabriel", 22, activate=True)
        self.prof_b = self.s.profiles.create("가브리엘 부캐", "gabriel", 12, activate=False)  # Same character type allowed!

    def test_eloise_bare_necessities_shortage_then_bag_increase_without_auto_complete(self):
        qid = "[메인] 엘루아즈 · 최소한의 생필품"
        self.s.planner.set_state(qid, "in_progress")
        # Case 1: Damp Rag need 5, submitted 0, stash 2, bag 1 -> +2 priority, unextracted bag 1 noted
        self.s.put("ID_Common_DampRag", "stash", 2)
        self.s.put("ID_Common_DampRag", "bag", 1)
        d1 = evaluate_item(self.s, "ID_Common_DampRag")
        self.assertEqual(d1.kind, "essential")
        self.assertIn("Q! 필수 획득", d1.badge)
        self.assertEqual(d1.additional_needed, 2)
        self.assertEqual(d1.extracted_deficit, 3)
        self.assertIn("가방 1개", d1.unextracted_bag_note)
        self.assertIn("가브리엘 본캐", d1.profile_tag)

        # Case 2: bag 1 -> 3 -> additional_needed=0, scheduled to fulfill after extraction, NEVER auto-completed!
        self.s.put("ID_Common_DampRag", "bag", 3)
        d2 = evaluate_item(self.s, "ID_Common_DampRag")
        self.assertEqual(d2.kind, "quest_ready")
        self.assertEqual(d2.additional_needed, 0)
        self.assertEqual(d2.extracted_deficit, 3)
        self.assertIn("확보·제출 대기", d2.badge)
        self.assertIn("반출 후 충족 예정", d2.unextracted_bag_note)
        self.assertEqual(self.s.planner.journal()[qid]["state"], "in_progress")  # NEVER auto-completed!

    def test_quest_deficit_beats_higher_priced_neutral_items_in_full_bag_swap(self):
        qid = "[메인] 엘루아즈 · 최소한의 생필품"
        self.s.planner.set_state(qid, "in_progress")
        self.s.put("ID_Common_DampRag", "stash", 2)
        self.s.put("ID_Common_DampRag", "bag", 0)
        # Fill bag with expensive neutral items (400 copper and 1500 copper) vs cheap quest item (4 copper)!
        self.s.put("ID_Neutral_Relic", "stash", 0)
        self.s.put("ID_Neutral_Relic", "bag", 1)
        self.s.put("ID_Valuable_Goblet", "stash", 0)
        self.s.put("ID_Valuable_Goblet", "bag", 1)
        # Also put a locked/protected item that MUST NOT be swapped!
        self.s.put("ID_Common_ThickBranch", "stash", 0)
        self.s.put("ID_Common_ThickBranch", "bag", 1)
        self.s.save_pref("ID_Common_ThickBranch", None, True, False)

        plan = plan_bag(self.s, "ID_Common_DampRag", 3, free_slots=0)
        self.assertTrue(plan.quest_priority)
        self.assertEqual(plan.take, 3)
        # Must pick cheapest safe neutral item (Old Locket 400 copper), NOT locked Thick Branch or expensive Goblet!
        self.assertEqual([sw.item_id for sw in plan.swaps], ["ID_Neutral_Relic"])
        self.assertEqual(plan.expected_loss, 400)
        self.assertIn("400동", plan.note)

    def test_unregistered_stock_or_ocr_conflict_forbids_sell_or_discard(self):
        qid = "[메인] 엘루아즈 · 최소한의 생필품"
        self.s.planner.set_state(qid, "in_progress")
        # Unregistered stock -> Q? 확인 필요, sell/discard forbidden
        d_unknown = evaluate_item(self.s, "ID_Common_Saltpetre")
        self.assertEqual(d_unknown.kind, "quest")
        self.assertIn("Q? 확인 필요", d_unknown.badge)
        self.assertFalse(d_unknown.allow_sell_or_discard)

        # Known stock but OCR conflict flagged on objective -> Q? 확인 필요, sell/discard forbidden
        self.s.put("ID_Common_DampRag", "stash", 10)
        self.s.put("ID_Common_DampRag", "bag", 0)
        self.s.planner.set_objective_progress(
            qid,
            f"cat:{qid}:ID_Common_DampRag",
            item_id="ID_Common_DampRag",
            required_qty=5,
            conflict_flag=True,
            conflict_detail="OCR 숫자 오독",
        )
        d_conf = evaluate_item(self.s, "ID_Common_DampRag")
        self.assertEqual(d_conf.kind, "quest")
        self.assertFalse(d_conf.allow_sell_or_discard)

    def test_childs_play_misread_alone_ambiguous_but_giver_and_objective_confirm(self):
        # Misread title '아들 장난' ALONE without giver or objective MUST NOT auto-confirm!
        obs_alone = ObservedQuest(source="journal_ocr", title_raw="아들 장난", giver_raw="")
        m_alone = match_quest_observation(self.s, obs_alone)
        self.assertEqual(m_alone.confidence, "ambiguous")
        self.assertIsNone(m_alone.matched_quest_id)
        self.assertTrue(m_alone.candidates)
        self.assertEqual(m_alone.candidates[0].quest_id, "[메인] 루이 · 아이 장난")

        # Corroborated with giver 'Louis' + objective '굵은 나뭇가지 2개' -> confirmed!
        obs_corrob = ObservedQuest(
            source="journal_ocr",
            title_raw="아들 장난",
            giver_raw="Louis",
            objectives=(parse_objective_line("굵은 나뭇가지 2개를 찾으세요."),),
        )
        m_corrob = match_quest_observation(self.s, obs_corrob)
        self.assertEqual(m_corrob.confidence, "confirmed")
        self.assertEqual(m_corrob.matched_quest_id, "[메인] 루이 · 아이 장난")

    def test_profile_isolation_and_account_shared_stash_and_multi_quest_aggregation(self):
        qid = "[메인] 엘루아즈 · 최소한의 생필품"
        # Character A accepts Bare Necessities
        self.s.planner.set_state(qid, "in_progress")
        self.s.put("ID_Common_DampRag", "stash", 1)
        self.s.put("ID_Common_DampRag", "bag", 0)
        self.assertEqual(evaluate_item(self.s, "ID_Common_DampRag").kind, "essential")

        # Shared stash unconfirmed -> NOT counted yet; confirmed usable -> counted ONCE (never duplicated!)
        self.s.profiles.set_shared_stash("ID_Common_DampRag", 2, shared_usable=False)
        self.assertEqual(evaluate_item(self.s, "ID_Common_DampRag").additional_needed, 4)
        self.s.profiles.set_shared_stash("ID_Common_DampRag", 2, shared_usable=True)
        self.assertEqual(evaluate_item(self.s, "ID_Common_DampRag").additional_needed, 2)

        # Multi-quest consumable aggregation (15 + 5 = 20 Charcoal needed; stash 6 allocated ONCE -> 14 needed)
        self.s.planner.set_state("[메인] 엘루아즈 · 마지막 불씨", "in_progress")
        self.s.planner.set_state("[일간] 엘루아즈 · 추가 연료", "in_progress")
        self.s.put("ID_Shared_Coal", "stash", 6)
        self.s.put("ID_Shared_Coal", "bag", 0)
        dc = evaluate_item(self.s, "ID_Shared_Coal")
        self.assertEqual(dc.required_total, 20)
        self.assertEqual(dc.additional_needed, 14)

        # Switch to Character B -> ZERO active essential indicator leaked from Character A!
        prev_epoch = self.s.profile_epoch
        self.s.profiles.switch(self.prof_b.profile_id)
        self.assertGreater(self.s.profile_epoch, prev_epoch)
        db_rag = evaluate_item(self.s, "ID_Common_DampRag")
        self.assertEqual(db_rag.kind, "neutral")
        self.assertFalse(db_rag.has_active_quest)
        self.assertIn("가브리엘 부캐", db_rag.profile_tag)

    def test_profile_switch_discards_late_hover_ocr_result(self):
        class FakeBorder:
            def __init__(self):
                self.shown = []
            def show(self, slot, hint, bounds):
                self.shown.append((slot, hint))
            def hide(self):
                pass

        class SlowWorker:
            last_reason = ""
            alternative = ""
            bag_note = ""
            can_probe = False
            def prepare(self):
                pass
            def read(self, *_a, **_kw):
                return (["축축한 헝겊"], None, (10, 10, 80, 80))
            def close(self):
                pass

        sample = Sample(1, (0, 0, 800, 600), (30, 30))
        border = FakeBorder()
        sess = Session(self.s, lambda: sample, SlowWorker, border, 1000, lambda _m: None)
        sess.worker = SlowWorker()
        sess.tries = 1
        sess._submit(sample)
        # Switch profile BEFORE receiving result -> stale result must be discarded!
        self.s.profiles.switch(self.prof_b.profile_id)
        # Wait briefly for worker thread to put result into queue
        import time
        time.sleep(0.05)
        sess._receive(sample, time.monotonic())
        self.assertEqual(border.shown, [])
        sess.close()


class QuestSyncRulesTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        _seed_regression_items(self.s)

    def test_dedup_journal_and_tracker_protect_completed_and_undo(self):
        qid = "[메인] 엘루아즈 · 최소한의 생필품"
        # Same quest observed in BOTH Journal and Field Tracker -> deduplicated into ONE update!
        obs = [
            ObservedQuest(
                source="journal_ocr",
                title_raw="꼭 필요한 것들",
                giver_raw="Eloise",
                selected=True,
                objectives=(
                    parse_objective_line("엘로이즈를 위해 축축한 헝겊 5개를 찾으세요."),
                    parse_objective_line("엘로이즈를 위해 우지 연고 10개를 찾으세요."),
                ),
            ),
            ObservedQuest(
                source="tracker_ocr",
                title_raw="꼭 필요한 것들",
                pinned=True,
                objectives=(parse_objective_line("엘로이즈를 위해 축축한 헝겊 5개를 찾으세요."),),
            ),
        ]
        prop = plan_quest_sync(self.s, obs, screen_type="journal")
        quest_updates = [c for c in prop.changes if c.entity_type == "quest"]
        self.assertEqual(len(quest_updates), 1)
        self.assertEqual(quest_updates[0].proposed_status, "pinned")

        batch_id, count = apply_quest_sync(self.s, prop)
        self.assertEqual(count, 1)
        self.assertEqual(self.s.planner.journal()[qid]["state"], "pinned")

        # Undo restores previous reference_candidate state cleanly!
        reverted = self.s.planner.undo_change_batch(batch_id)
        self.assertEqual(reverted, 1)
        self.assertEqual(self.s.planner.journal()[qid]["state"], "reference_candidate")

        # Completed quest is NEVER overwritten by OCR!
        self.s.planner.set_state(qid, "completed", manual_confirmed=True)
        prop2 = plan_quest_sync(self.s, obs)
        self.assertEqual(prop2.changes[0].action, "skip_protected")
        apply_quest_sync(self.s, prop2)
        self.assertEqual(self.s.planner.journal()[qid]["state"], "completed")

    def test_strikethrough_and_qty_mismatch_never_auto_complete_or_overwrite(self):
        qid = "[메인] 엘루아즈 · 최소한의 생필품"
        self.s.planner.set_state(qid, "in_progress")
        obs = [
            ObservedQuest(
                source="tracker_ocr",
                title_raw="꼭 필요한 것들",
                giver_raw="Eloise",
                pinned=True,
                objectives=(
                    parse_objective_line("축축한 헝겊 5개를 찾으세요.", strikethrough=True),
                    parse_objective_line("우지 연고 8개를 찾으세요."),  # Mismatch vs DB 10!
                ),
            )
        ]
        prop = plan_quest_sync(self.s, obs, screen_type="field_tracker")
        obj_changes = [c for c in prop.changes if c.entity_type == "objective"]
        self.assertEqual(len(obj_changes), 2)
        self.assertTrue(all(c.action == "flag_conflict" for c in obj_changes))
        apply_quest_sync(self.s, prop)
        # Quest MUST NOT be auto-completed by strikethrough!
        self.assertEqual(self.s.planner.journal()[qid]["state"], "pinned")
        # Local DB qty 10 was NOT overwritten by mismatching 8!
        self.assertEqual(self.s.planner.journal()[qid]["requirements"]["ID_Common_TallowBalm"]["qty"], 10)
        self.assertTrue(self.s.planner.journal()[qid]["requirements"]["ID_Common_TallowBalm"]["conflict_flag"])


class OriginalScreenshotQuestOCRTests(unittest.TestCase):
    """Real original PNG tests (strictly separated from synthetic tests; skipped if files absent)."""

    @unittest.skipUnless(ORIG_JOURNAL.is_file() and LIVE_DB.is_file(), "Original Temp journal PNG or local DB not present")
    def test_original_journal_png_reads_five_quests_and_excludes_narrative(self):
        with tempfile.TemporaryDirectory() as td:
            clone = Path(td) / "clone.sqlite3"
            _sqlite_clone(LIVE_DB, clone)
            s = Store(clone)
            try:
                stype, obs = read_journal_screen(ORIG_JOURNAL)
                self.assertEqual(stype, "journal")
                self.assertEqual(len(obs), 5)
                prop = plan_quest_sync(s, obs, screen_type=stype)
                confirmed = [m.matched_quest_id for m in prop.observations if m.confidence == "confirmed"]
                self.assertEqual(len(confirmed), 5)
                # Selected Eloise card must have ONLY the 3 objectives (zero narrative/reward lines)
                selected = [o for o in obs if o.selected]
                self.assertEqual(len(selected), 1)
                self.assertEqual(len(selected[0].objectives), 3)
                # Garbled '5' on Damp Rag must be flagged uncertain rather than invented as 0/1
                self.assertIsNone(selected[0].objectives[0].required_qty)
                self.assertTrue(selected[0].objectives[0].qty_uncertain)
                self.assertEqual(selected[0].objectives[1].required_qty, 10)
                self.assertEqual(selected[0].objectives[2].required_qty, 20)
            finally:
                s.db.close()

    @unittest.skipUnless(ORIG_TRACKER.is_file() and LIVE_DB.is_file(), "Original Temp tracker PNG or local DB not present")
    def test_original_field_tracker_png_segments_groups_and_detects_strikethrough(self):
        with tempfile.TemporaryDirectory() as td:
            clone = Path(td) / "clone.sqlite3"
            _sqlite_clone(LIVE_DB, clone)
            s = Store(clone)
            try:
                stype, obs = read_field_tracker_screen(ORIG_TRACKER)
                self.assertEqual(stype, "field_tracker")
                self.assertEqual(len(obs), 5)
                # Strikethrough line detected inside Under the Skin without auto-completing quest
                any_strike = any(o.strikethrough for q in obs for o in q.objectives)
                self.assertTrue(any_strike)
                # Ensure the temporary clone starts from an active state even if the user already completed it live
                s.planner.set_state("[메인] 피로 · 피부 아래", "in_progress")
                prop = plan_quest_sync(s, obs, screen_type=stype)
                apply_quest_sync(s, prop)
                self.assertNotEqual(s.planner.journal()["[메인] 피로 · 피부 아래"]["state"], "completed")
            finally:
                s.db.close()


if __name__ == "__main__":
    unittest.main()
