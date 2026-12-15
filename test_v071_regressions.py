"""v0.7.1 regression test suite reproducing every issue reported in Import/Antigravity/HUNGER_v070_review.md.

Tests are run BEFORE and AFTER fixes to verify each defect is genuinely reproduced and resolved.
Uses SQLite online backup API whenever cloning live DBs so WAL state is captured safely.
"""

from __future__ import annotations

from concurrent.futures import CancelledError
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from economy import Economy
from farming_map import FarmingMap
from growth import (
    GrowthGuide,
    MasteryHoverCard,
    analyze_mastery_screen,
    capture_active_window_mastery_node,
    match_mastery_node_bgr,
    match_mastery_node_path,
)
import inventory
from migrations import check_integrity, migrate
from quest_ocr import (
    ObservedQuest,
    apply_quest_sync,
    capture_active_window_quest,
    parse_objective_line,
    plan_quest_sync,
    tracker_crop_region,
)
from recommendation import evaluate_item
from store import Store


LIVE_DB = Path(os.environ.get("LOCALAPPDATA", "")) / "HungerLocalAssistant" / "hunger.sqlite3"
ORIG_MASTERY = (
    Path(os.environ.get("LOCALAPPDATA", ""))
    / "Temp"
    / "codex-clipboard-fbe5a041-f927-473c-bf77-38010be0df92.png"
)


def sqlite_clone(src_path: Path, dst_path: Path) -> None:
    """Clone an active SQLite WAL database safely via SQLite online backup API."""
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    dst = sqlite3.connect(str(dst_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _seed_eloise_items(store: Store) -> None:
    rows = [
        ("ID_Common_DampRag", "Damp Rag", "축축한 헝겊", "Generic", 4, 5,
         ["[메인] 엘루아즈 · 최소한의 생필품 ×5"]),
        ("ID_Common_TallowBalm", "Tallow Balm", "우지 연고", "Generic", 6, 10,
         ["[메인] 엘루아즈 · 최소한의 생필품 ×10"]),
        ("ID_Common_Saltpetre", "Saltpetre", "초석", "Generic", 3, 20,
         ["[메인] 엘루아즈 · 최소한의 생필품 ×20"]),
        ("ID_Recipe_Coat", "Outfitter Recipe - Coat", "장비 제작법 - 코트", "Recipes", 200, 1, []),
    ]
    with store.db:
        for iid, en, ko, cat, price, stack, quests in rows:
            store.db.execute(
                "INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                (iid, en, ko, ko, cat, "Common", price, stack, "C", json.dumps(quests, ensure_ascii=False)),
            )
            store.alias(iid, en)
            store.alias(iid, ko)
        store.set(
            "quest_titles",
            json.dumps(
                {"tok_bare": {"ko": "꼭 필요한 것들", "en": "Bare Necessities", "aliases": []}},
                ensure_ascii=False,
            ),
        )
    store.invalidate_caches()


class Bug1QuestPreservationAndAtomicityTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        _seed_eloise_items(self.s)
        self.qid = "[메인] 엘루아즈 · 최소한의 생필품"
        self.oid = f"cat:{self.qid}:ID_Common_DampRag"

    def test_1a_completed_quest_and_manual_objective_are_never_overwritten_by_ocr(self):
        """Reproduces Bug 1.1: OCR misread '9' must NOT overwrite completed/manual objective or clear submitted/progress."""
        self.s.planner.set_state(self.qid, "completed", manual_confirmed=True)
        self.s.planner.set_objective_progress(
            self.qid,
            self.oid,
            item_id="ID_Common_DampRag",
            required_qty=5,
            submitted_qty=2,
            game_progress_qty=3,
            status="completed",
            manual_confirmed=True,
        )
        obs = [
            ObservedQuest(
                source="journal_ocr",
                title_raw="꼭 필요한 것들",
                giver_raw="Eloise",
                selected=True,
                objectives=(parse_objective_line("엘로이즈를 위해 축축한 헝겊 9개를 찾으세요."),),
            )
        ]
        prop = plan_quest_sync(self.s, obs, screen_type="journal")
        apply_quest_sync(self.s, prop, apply_conflicts=True)

        row = self.s.db.execute(
            "SELECT * FROM HA_UserObjectiveProgress WHERE profile_id=? AND objective_id=?",
            (self.s.active_profile_id, self.oid),
        ).fetchone()
        self.assertEqual(self.s.planner.journal()[self.qid]["state"], "completed")
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["required_qty"], 5)
        self.assertEqual(row["submitted_qty"], 2)
        self.assertEqual(row["game_progress_qty"], 3)
        self.assertEqual(row["manual_confirmed"], 1)
        self.assertEqual(row["conflict_flag"], 0)

    def test_1b_ocr_conflict_preserves_unprovided_fields_and_reread_clears_conflict_to_q_bang(self):
        """Reproduces Bug 1.2 & 1.3: non-protected conflict preserves submitted_qty/game_progress,
        and re-reading accurate '5' (or manual clear) restores Q! +2."""
        self.s.planner.set_state(self.qid, "in_progress", manual_confirmed=False)
        self.s.planner.set_objective_progress(
            self.qid,
            self.oid,
            item_id="ID_Common_DampRag",
            required_qty=5,
            submitted_qty=0,
            game_progress_qty=3,
            status="in_progress",
            manual_confirmed=False,
        )
        self.s.put("ID_Common_DampRag", "stash", 2)
        self.s.put("ID_Common_DampRag", "bag", 1)

        # Misread 9 -> flags conflict (Q?) while preserving submitted_qty=0 and game_progress_qty=3
        obs_bad = [
            ObservedQuest(
                source="journal_ocr",
                title_raw="꼭 필요한 것들",
                giver_raw="Eloise",
                selected=True,
                objectives=(parse_objective_line("엘로이즈를 위해 축축한 헝겊 9개를 찾으세요."),),
            )
        ]
        apply_quest_sync(self.s, plan_quest_sync(self.s, obs_bad, screen_type="journal"))
        row_bad = self.s.db.execute(
            "SELECT * FROM HA_UserObjectiveProgress WHERE profile_id=? AND objective_id=?",
            (self.s.active_profile_id, self.oid),
        ).fetchone()
        self.assertEqual(row_bad["submitted_qty"], 0)
        self.assertEqual(row_bad["game_progress_qty"], 3)
        self.assertEqual(row_bad["conflict_flag"], 1)
        self.assertEqual(evaluate_item(self.s, "ID_Common_DampRag").kind, "quest")  # Q?

        # Re-read accurate '5' -> must propose clearing conflict and restore Q! +2!
        obs_good = [
            ObservedQuest(
                source="journal_ocr",
                title_raw="꼭 필요한 것들",
                giver_raw="Eloise",
                selected=True,
                objectives=(parse_objective_line("엘로이즈를 위해 축축한 헝겊 5개를 찾으세요."),),
            )
        ]
        prop_good = plan_quest_sync(self.s, obs_good, screen_type="journal")
        self.assertTrue(len(prop_good.changes) >= 1, "Re-reading accurate 5 must emit a conflict-clearing proposal")
        apply_quest_sync(self.s, prop_good)
        dec = evaluate_item(self.s, "ID_Common_DampRag")
        self.assertEqual(dec.kind, "essential")
        self.assertIn("Q!", dec.badge)
        self.assertEqual(dec.additional_needed, 2)

    def test_1c_apply_quest_sync_is_single_atomic_transaction_and_undo_cleans_legacy_quest_state(self):
        """Reproduces Bug 1.4: failure during objective write must roll back quest state + changelog,
        and undo on legacy profile must not leave orphaned 'tracking' in legacy quest_state."""
        obs = [
            ObservedQuest(
                source="journal_ocr",
                title_raw="꼭 필요한 것들",
                giver_raw="Eloise",
                selected=True,
                objectives=(parse_objective_line("엘로이즈를 위해 축축한 헝겊 9개를 찾으세요."),),
            )
        ]
        prop = plan_quest_sync(self.s, obs, screen_type="journal")
        # Inject failure on HA_UserObjectiveProgress INSERT
        with self.s.db:
            self.s.db.execute(
                """CREATE TEMP TRIGGER fail_uop BEFORE INSERT ON HA_UserObjectiveProgress
                   BEGIN SELECT RAISE(ABORT, 'injected_failure'); END;"""
            )
        with self.assertRaises(sqlite3.IntegrityError):
            apply_quest_sync(self.s, prop)
        with self.s.db:
            self.s.db.execute("DROP TRIGGER temp.fail_uop")

        # Must have ZERO partial quest state and ZERO partial changelog entries!
        self.assertEqual(self.s.planner.journal()[self.qid]["state"], "reference_candidate")
        self.assertEqual(
            self.s.db.execute("SELECT COUNT(*) FROM HA_QuestChangeLog").fetchone()[0], 0
        )

        # Now apply cleanly on legacy profile, then undo -> legacy quest_state MUST also be cleaned!
        batch_id, applied = apply_quest_sync(self.s, prop)
        self.assertGreaterEqual(applied, 1)
        self.s.planner.undo_change_batch(batch_id)
        self.assertEqual(self.s.planner.journal()[self.qid]["state"], "reference_candidate")
        legacy_row = self.s.db.execute(
            "SELECT state FROM quest_state WHERE qkey=?", (self.qid,)
        ).fetchone()
        self.assertIsNone(legacy_row)

    def test_1d_concurrent_manual_change_before_apply_rejects_stale_proposal(self):
        """Applying a proposal after underlying quest/objective state changed must reject safely."""
        obs = [
            ObservedQuest(
                source="journal_ocr",
                title_raw="꼭 필요한 것들",
                giver_raw="Eloise",
                selected=True,
                objectives=(parse_objective_line("엘로이즈를 위해 축축한 헝겊 5개를 찾으세요."),),
            )
        ]
        prop = plan_quest_sync(self.s, obs, screen_type="journal")
        # User manually completes quest before hitting Apply in review dialog!
        self.s.planner.set_state(self.qid, "completed", manual_confirmed=True)
        with self.assertRaises(ValueError):
            apply_quest_sync(self.s, prop)
        self.assertEqual(self.s.planner.journal()[self.qid]["state"], "completed")


class Bug2ProfileIsolationTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        _seed_eloise_items(self.s)
        self.prof_a = self.s.profiles.create("캐릭터A", "gabriel", 22, activate=True)
        self.prof_b = self.s.profiles.create("캐릭터B", "eva", 15, activate=False)

    def test_2a_custom_build_owned_by_profile_a_cannot_be_mutated_by_profile_b(self):
        """Reproduces Bug 2.1: Profile B must NEVER share or rename Profile A's custom build."""
        guide = GrowthGuide(self.s)
        a_bid = guide.create_build(
            "A 전용 빌드",
            "#14B8A6",
            [("mastery_cunning_discerning", 5, "A용")],
            profile_id=self.prof_a.profile_id,
        )
        # Assigning A's private build directly to B must be rejected (or isolated)
        with self.assertRaises(ValueError):
            self.s.profiles.update(self.prof_b.profile_id, active_build_id=a_bid)
        with self.assertRaises(ValueError):
            guide.set_active_build(a_bid, profile_id=self.prof_b.profile_id)
        with self.assertRaises(ValueError):
            guide.update_build(a_bid, name="B가 덮어쓴 이름", profile_id=self.prof_b.profile_id)

        # A's build name remains completely intact!
        a_row = self.s.db.execute("SELECT name FROM HA_Build WHERE build_id=?", (a_bid,)).fetchone()
        self.assertEqual(a_row["name"], "A 전용 빌드")

    def test_2b_economy_professions_raids_recipes_and_inventory_undo_are_isolated_per_profile(self):
        """Reproduces Bug 2.2: A's profession 33, raid, recipe link, and inventory batch must NOT appear in B."""
        econ = Economy(self.s)
        self.s.save_pref("ID_Recipe_Coat", None, False, True)
        econ.save_profession("scavenger", 33, recipe_id="ID_Recipe_Coat")
        econ.record_raid("Sombre Forest", "탈출", 1200, 300)
        draft = inventory.preview(self.s, ["축축한 헝겊 x4"], "bag", "text")
        inventory.apply(self.s, draft)

        self.assertEqual(len(econ.professions()), 1)
        self.assertEqual(len(econ.raids()), 1)
        self.assertEqual(len(econ.recipes()), 1)
        self.assertEqual(len(inventory.last_batch(self.s)), 1)
        # Profile fields synced with Economy profession!
        self.assertEqual(self.s.profiles.active().primary_profession, "scavenger")
        self.assertEqual(self.s.profiles.active().primary_prof_level, 33)

        # Switch to Profile B -> MUST see zero of A's professions, raids, recipes, or undo batches!
        self.s.profiles.switch(self.prof_b.profile_id)
        self.assertEqual(econ.professions(), [])
        self.assertEqual(econ.raids(), [])
        self.assertEqual(econ.recipes(), [])
        self.assertEqual(inventory.last_batch(self.s), [])
        self.assertIsNone(self.s.count("ID_Common_DampRag", "bag"))

    def test_2c_v4_migration_multi_profile_preserves_ambiguous_records_under_profile_0(self):
        """Pre-v4 DB with >1 profiles preserves ambiguous legacy records under profile_id=0 without duplicating."""
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "multi_v3.sqlite3"
            s1 = Store(db_path)
            s1.profiles.create("둘째", "eva", 10, activate=False)
            # Simulate pre-v4 tables without profile_id and schema version 3
            with s1.db:
                for tbl in ("HA_InventoryChange", "HA_raids", "HA_professions", "HA_recipe_jobs"):
                    s1.db.execute(f"DROP TABLE IF EXISTS {tbl}")
                s1.db.executescript(
                    """
                    CREATE TABLE HA_InventoryChange(
                        batch TEXT NOT NULL, place TEXT NOT NULL, item_id TEXT NOT NULL,
                        before_qty INTEGER, before_seen TEXT, after_qty INTEGER NOT NULL,
                        seen TEXT NOT NULL, source TEXT NOT NULL, automatic INTEGER NOT NULL,
                        undone INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(batch,item_id)
                    );
                    CREATE TABLE HA_raids(
                        id INTEGER PRIMARY KEY, seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        area TEXT NOT NULL, outcome TEXT NOT NULL, revenue INTEGER, cost INTEGER
                    );
                    CREATE TABLE HA_professions(name TEXT PRIMARY KEY COLLATE NOCASE, level INTEGER NOT NULL);
                    CREATE TABLE HA_recipe_jobs(item_id TEXT PRIMARY KEY, profession TEXT NOT NULL COLLATE NOCASE);
                    INSERT INTO HA_raids(area, outcome, revenue, cost) VALUES('OldMap', '탈출', 500, 100);
                    INSERT INTO HA_professions(name, level) VALUES('tailor', 45);
                    INSERT INTO HA_InventoryChange(batch, place, item_id, after_qty, seen, source, automatic)
                        VALUES('oldb', 'stash', 'ID_X', 3, '2026-12-10', 'text', 0);
                    DELETE FROM HA_SchemaMigration WHERE version >= 4;
                    """
                )
            s1.db.close()

            s2 = Store(db_path)
            try:
                econ = Economy(s2)
                # Neither profile received silent duplicated rows!
                self.assertEqual(econ.raids(), [])
                self.assertEqual(econ.professions(), [])
                # Ambiguous records preserved cleanly under profile_id=0!
                unassigned = econ.unassigned_legacy_counts()
                self.assertEqual(unassigned["HA_raids"], 1)
                self.assertEqual(unassigned["HA_professions"], 1)
                self.assertEqual(unassigned["HA_InventoryChange"], 1)
            finally:
                s2.db.close()

    def test_2d_profile_dialog_reloads_builds_per_editing_profile_and_clones_on_create(self):
        """ProfileManagerDialog loads builds for selected editing_id and clones private builds independently."""
        try:
            import tkinter as tk
            from profile_ui import ProfileManagerDialog
        except ImportError:
            self.skipTest("Tk unavailable")
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("No Tk display")
        self.addCleanup(root.destroy)
        root.withdraw()

        guide = GrowthGuide(self.s)
        a_bid = guide.create_build(
            "A 커스텀",
            "#14B8A6",
            [("mastery_cunning_discerning", 5, "A용")],
            profile_id=self.prof_a.profile_id,
        )
        app = SimpleNamespace(root=root, s=self.s, on_profile_switched=Mock())
        dlg = ProfileManagerDialog(app)
        dlg.win.withdraw()
        self.addCleanup(dlg.win.destroy)

        # Selecting Profile B MUST NOT expose Profile A's custom build in the combo!
        dlg.tree.selection_set(str(self.prof_b.profile_id))
        dlg._on_select()
        self.assertNotIn(a_bid, dlg._build_ids)

        # Selecting Profile A exposes A's custom build; creating Profile C clones it independently!
        dlg.tree.selection_set(str(self.prof_a.profile_id))
        dlg._on_select()
        self.assertIn(a_bid, dlg._build_ids)
        dlg.build_combo.current(dlg._build_ids.index(a_bid))
        dlg.name_var.set("캐릭터C")
        dlg._create_new()

        prof_c = self.s.profiles.active()
        self.assertEqual(prof_c.profile_name, "캐릭터C")
        self.assertNotEqual(prof_c.active_build_id, a_bid)
        # Mutating C's cloned build must NOT affect A's build!
        guide.update_build(prof_c.active_build_id, name="C 전용 수정본", profile_id=prof_c.profile_id)
        a_row = self.s.db.execute("SELECT name FROM HA_Build WHERE build_id=?", (a_bid,)).fetchone()
        self.assertEqual(a_row["name"], "A 커스텀")


class Bug3MigratedObjectiveBackfillAndContinuityTests(unittest.TestCase):
    def test_3a_already_migrated_v3_db_backfills_objectives_idempotently_preserving_progress(self):
        """Reproduces Bug 3: DB migrated at schema v3 with empty HA_QuestObjective must backfill cleanly."""
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "v3_migrated.sqlite3"
            # Build a v0.7.0 (v3) DB where items existed before migration and HA_QuestObjective was 0 rows!
            s1 = Store(db_path)
            _seed_eloise_items(s1)
            qid = "[메인] 엘루아즈 · 최소한의 생필품"
            oid = f"cat:{qid}:ID_Common_DampRag"
            s1.planner.set_state(qid, "in_progress", manual_confirmed=True)
            s1.planner.set_objective_progress(
                qid, oid, item_id="ID_Common_DampRag", required_qty=5, submitted_qty=2,
                manual_confirmed=True, conflict_flag=False,
            )
            # Simulate the v0.7.0 bug state: HA_QuestObjective emptied and only versions 1..3 recorded
            with s1.db:
                s1.db.execute("DELETE FROM HA_QuestObjective")
                s1.db.execute("DELETE FROM HA_SchemaMigration WHERE version > 3")
            s1.db.close()

            # Reopen -> v4 migration must backfill HA_QuestObjective without losing personal progress!
            s2 = Store(db_path)
            try:
                total_obj = s2.db.execute("SELECT COUNT(*) FROM HA_QuestObjective").fetchone()[0]
                self.assertEqual(total_obj, 3)
                active_rows = s2.db.execute(
                    "SELECT * FROM HA_V_ActiveObjectiveNeeds WHERE profile_id=?",
                    (s2.active_profile_id,),
                ).fetchall()
                self.assertEqual(len(active_rows), 3)
                damp = next(r for r in active_rows if r["item_id"] == "ID_Common_DampRag")
                self.assertEqual(damp["submitted_qty"], 2)
                self.assertEqual(damp["required_qty"], 5)

                # Re-running migrate is strictly idempotent with zero duplicates!
                migrate(s2.db, db_path)
                self.assertEqual(s2.db.execute("SELECT COUNT(*) FROM HA_QuestObjective").fetchone()[0], 3)
            finally:
                s2.db.close()

    def test_3b_quest_progress_survives_korean_catalog_tag_rename(self):
        """Reproduces Bug 3 continuity: renaming Korean NPC/title in items_db.json must preserve quest progress."""
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "rename_test.sqlite3"
            p1 = Path(td) / "items_v1.json"
            p2 = Path(td) / "items_v2.json"
            p1.write_text(
                json.dumps({
                    "items": [
                        {"id": "ID_Common_DampRag", "en": "Damp Rag", "ko": "축축한 헝겊", "base_price": 4, "max_stack": 5,
                         "quests": ["[메인] 엘루아즈 · 최소한의 생필품 ×5"]},
                        {"id": "ID_Common_TallowBalm", "en": "Tallow Balm", "ko": "우지 연고", "base_price": 6, "max_stack": 10,
                         "quests": ["[메인] 엘루아즈 · 최소한의 생필품 ×10"]},
                        {"id": "ID_Common_Saltpetre", "en": "Saltpetre", "ko": "초석", "base_price": 3, "max_stack": 20,
                         "quests": ["[메인] 엘루아즈 · 최소한의 생필품 ×20"]},
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            p2.write_text(
                json.dumps({
                    "items": [
                        {"id": "ID_Common_DampRag", "en": "Damp Rag", "ko": "축축한 헝겊", "base_price": 4, "max_stack": 5,
                         "quests": ["[메인] 엘로이즈 · 꼭 필요한 것들 ×5"]},
                        {"id": "ID_Common_TallowBalm", "en": "Tallow Balm", "ko": "우지 연고", "base_price": 6, "max_stack": 10,
                         "quests": ["[메인] 엘로이즈 · 꼭 필요한 것들 ×10"]},
                        {"id": "ID_Common_Saltpetre", "en": "Saltpetre", "ko": "초석", "base_price": 3, "max_stack": 20,
                         "quests": ["[메인] 엘로이즈 · 꼭 필요한 것들 ×20"]},
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            s = Store(db_path)
            try:
                s.import_items(p1)
                old_qid = "[메인] 엘루아즈 · 최소한의 생필품"
                new_qid = "[메인] 엘로이즈 · 꼭 필요한 것들"
                s.planner.set_state(old_qid, "in_progress", manual_confirmed=True)
                s.planner.set_objective_progress(
                    old_qid, f"cat:{old_qid}:ID_Common_DampRag",
                    item_id="ID_Common_DampRag", required_qty=5, submitted_qty=2, manual_confirmed=True,
                )
                # Import updated items_db where the Korean NPC & title changed!
                s.import_items(p2)
                self.assertEqual(s.planner.journal()[new_qid]["state"], "in_progress")
                self.assertEqual(
                    s.planner.journal()[new_qid]["requirements"]["ID_Common_DampRag"]["submitted_qty"], 2
                )
            finally:
                s.db.close()

    @unittest.skipUnless(LIVE_DB.is_file(), "Live user DB not present")
    def test_3c_live_db_clone_via_wal_backup_backfills_136_objectives(self):
        """Real cloned live DB check via SQLite online backup API."""
        with tempfile.TemporaryDirectory() as td:
            clone = Path(td) / "live_clone.sqlite3"
            sqlite_clone(LIVE_DB, clone)
            s = Store(clone)
            try:
                self.assertTrue(check_integrity(s.db)[0])
                cnt = s.db.execute("SELECT COUNT(*) FROM HA_QuestObjective").fetchone()[0]
                self.assertEqual(cnt, 136)
                qid = "[메인] 엘루아즈 · 최소한의 생필품"
                s.planner.set_state(qid, "in_progress")
                active = s.db.execute(
                    "SELECT * FROM HA_V_ActiveObjectiveNeeds WHERE profile_id=? AND quest_id=?",
                    (s.active_profile_id, qid),
                ).fetchall()
                self.assertEqual(len(active), 3)
            finally:
                s.db.close()


class Priority4LiveCaptureAndGrowthOverlayTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        _seed_eloise_items(self.s)
        self.qid = "[메인] 엘루아즈 · 최소한의 생필품"

    def test_4a_live_window_one_shot_quest_capture_guards_inactive_cancel_and_narrow_tracker_crop(self):
        """Live capture aborts with zero capture when inactive/cancelled and crops ONLY right strip for tracker."""
        cap_calls = []

        def fake_capture(region, *, expected_hwnd=None, cancel=None):
            cap_calls.append((region, expected_hwnd))
            import numpy as np
            return np.zeros((region[3], region[2], 3), dtype=np.uint8)

        # 1. Inactive window -> returns 'inactive_window' with ZERO captures!
        stype, obs = capture_active_window_quest(
            "tracker", window_provider=lambda: None, capture_fn=fake_capture
        )
        self.assertEqual(stype, "inactive_window")
        self.assertEqual(obs, [])
        self.assertEqual(cap_calls, [])

        # 2. Pre-cancelled event -> raises CancelledError with ZERO captures!
        ev = Event()
        ev.set()
        with self.assertRaises(CancelledError):
            capture_active_window_quest(
                "journal",
                window_provider=lambda: (1234, (0, 0, 1920, 1080)),
                capture_fn=fake_capture,
                cancel=ev,
            )
        self.assertEqual(cap_calls, [])

        # 3. Active window 'tracker' captures ONLY narrow right-side tracker region (not full screen!)
        bounds = (100, 50, 1920, 1080)
        stype, _obs = capture_active_window_quest(
            "tracker",
            window_provider=lambda: (777, bounds),
            capture_fn=fake_capture,
        )
        self.assertEqual(len(cap_calls), 1)
        self.assertEqual(cap_calls[0][0], tracker_crop_region(bounds))
        self.assertEqual(cap_calls[0][1], 777)

        # 4. Active window 'journal' captures full client bounds
        cap_calls.clear()
        capture_active_window_quest(
            "journal",
            window_provider=lambda: (888, bounds),
            capture_fn=fake_capture,
        )
        self.assertEqual(cap_calls, [(bounds, 888)])

    def test_4b_planner_ui_objective_edit_clears_conflict_and_restores_q_bang(self):
        """PlannerWindow manual objective editor resolves OCR conflicts and restores Q! +2 immediately."""
        try:
            import tkinter as tk
            from planner_ui import PlannerWindow
        except ImportError:
            self.skipTest("Tk unavailable")
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("No Tk display")
        self.addCleanup(root.destroy)
        root.withdraw()

        self.s.planner.set_state(self.qid, "in_progress")
        self.s.put("ID_Common_DampRag", "stash", 2)
        self.s.put("ID_Common_DampRag", "bag", 1)
        # Flag conflict from OCR misread 9
        oid = f"cat:{self.qid}:ID_Common_DampRag"
        self.s.planner.set_objective_progress(
            self.qid, oid, item_id="ID_Common_DampRag", required_qty=5,
            submitted_qty=0, conflict_flag=True, conflict_detail="OCR=9 vs DB=5",
        )
        self.assertEqual(evaluate_item(self.s, "ID_Common_DampRag").kind, "quest")  # Q? while conflicted

        app = SimpleNamespace(
            root=root, s=self.s, selected=None, stock_changed=Mock(),
            open_map=Mock(), show_main=Mock(), refresh=Mock(), choose=Mock(),
        )
        pw = PlannerWindow(app)
        pw.win.withdraw()
        self.addCleanup(pw.win.destroy)

        pw.qt.selection_set(self.qid)
        pw.quest_detail()
        # Conflicted objective is auto-selected in obj_combo
        pw.obj_req_var.set("5")
        pw.obj_sub_var.set("0")
        pw.obj_prog_var.set("3")
        pw.save_objective_manual()

        dec = evaluate_item(self.s, "ID_Common_DampRag")
        self.assertEqual(dec.kind, "essential")
        self.assertEqual(dec.additional_needed, 2)
        self.assertFalse(
            self.s.planner.journal()[self.qid]["requirements"]["ID_Common_DampRag"]["conflict_flag"]
        )

    def test_4c_growth_overlay_refuses_overview_and_shows_only_for_verified_mastery_node(self):
        """GrowthOverlay NEVER opens on Mastery Overview; shows only for confirmed non-combat Mastery node."""
        try:
            import tkinter as tk
            from growth_overlay import GrowthOverlay
        except ImportError:
            self.skipTest("Tk unavailable")
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("No Tk display")
        self.addCleanup(root.destroy)
        root.withdraw()

        # 1. Synthetic Mastery Overview -> strictly refuses overlay!
        ov_match = match_mastery_node_bgr(
            None,
            self.s,
            ocr_lines_override=["숙련", "기교", "신체", "생존", "근접 전투", "총기술", "숙련 포인트 0"],
        )
        self.assertEqual(ov_match.screen_kind, "mastery_overview")
        self.assertFalse(ov_match.can_show_overlay)
        self.assertIsNone(ov_match.card)

        # 2. Original Attachment 3 (if present) -> strictly refuses overlay!
        if ORIG_MASTERY.is_file():
            orig_match = match_mastery_node_path(ORIG_MASTERY, self.s)
            self.assertEqual(orig_match.screen_kind, "mastery_overview")
            self.assertFalse(orig_match.can_show_overlay)
            self.assertIsNone(orig_match.card)

        # 3. Non-mastery random screen -> refuses overlay!
        rand_match = match_mastery_node_bgr(None, self.s, ocr_lines_override=["아이템 보관함", "축축한 헝겊"])
        self.assertFalse(rand_match.can_show_overlay)

        # 4. Confirmed non-combat Mastery node tooltip -> allows click-through growth overlay!
        node_match = match_mastery_node_bgr(
            None,
            self.s,
            ocr_lines_override=["숙련 · 기교", "Discerning (감별안)", "Rank 1/5", "상자 검색 속도 증가"],
        )
        self.assertEqual(node_match.screen_kind, "mastery_node")
        self.assertTrue(node_match.can_show_overlay)
        self.assertEqual(node_match.skill_id, "mastery_cunning_discerning")
        self.assertEqual(node_match.detected_rank, 1)
        self.assertIsNotNone(node_match.card)

        fg_state = [True]
        overlay = GrowthOverlay(root, foreground_checker=lambda _hwnd: fg_state[0])
        self.addCleanup(overlay.close)

        # Refuses non-growth card
        bad_card = MasteryHoverCard(
            skill_id="x", color_hex="#14B8A6", title="t", priority_label="p",
            reason="r", rank_text="0/5", prereq_text="ok", compare_badges=(), menu_only="quest",
        )
        self.assertFalse(overlay.show_card(bad_card))
        self.assertFalse(overlay.visible)

        # Shows for verified growth card & hides cleanly on inactive/hide!
        shown = overlay.show_card(node_match.card, bounds=(0, 0, 1920, 1080), hwnd=999, auto_hide_ms=5000)
        self.assertTrue(shown)
        self.assertTrue(overlay.visible)
        self.assertEqual(overlay.current_skill_id, "mastery_cunning_discerning")
        fg_state[0] = False
        self.assertFalse(overlay._is_bound_window_active())
        overlay.hide()
        self.assertFalse(overlay.visible)

        # 5. Active-window capture refuses when target game window is inactive
        inactive_res, bnd, hw = capture_active_window_mastery_node(
            self.s, window_provider=lambda: None
        )
        self.assertFalse(inactive_res.can_show_overlay)
        self.assertEqual(inactive_res.screen_kind, "inactive_window")
        self.assertIsNone(bnd)
        self.assertIsNone(hw)

    def test_4d_map_route_wording_explicitly_states_straight_line_nearest_neighbor(self):
        """Map UI uses '가까운 순 추천 경로 (직선거리 기준 · 지형/층 이동 미반영)', never '최단 동선'."""
        src = Path(__file__).with_name("farming_map.py").read_text(encoding="utf-8")
        self.assertNotIn("최단 동선", src)
        self.assertIn("가까운 순 추천 경로", src)
        self.assertIn("직선거리 기준 · 지형/층 이동 미반영", src)


if __name__ == "__main__":
    unittest.main()
