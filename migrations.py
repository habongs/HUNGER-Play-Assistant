"""Versioned transactional SQLite migrations with automatic backup & integrity verification.

- Never blindly executes the conceptual Phase 0 Master SQL onto a personal DB.
- Uses HA_ prefix for all tables and HA_V_ prefix for all views, synchronized verbatim
  with Database/00_HungerAssistant_Schema_Master.sql.
- Preserves all legacy user data (stock, preferences, quest_state) once into a legacy
  character profile and keeps unmappable rows intact.
- Supports safe re-runs (idempotent) and rollback/backup restoration on failure.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3

from growth_seed import SEED_BUILDS, SEED_PREREQUISITES, SEED_SKILLS
from quest_chain_seed import seed_quest_chains_db


SCHEMA_VERSION = 5

# Exact HA_ table definitions shared verbatim with Database/00_HungerAssistant_Schema_Master.sql
SCHEMA_TABLES = """
CREATE TABLE IF NOT EXISTS HA_SchemaMigration(
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    backup_path TEXT,
    checksum TEXT
);
CREATE TABLE IF NOT EXISTS HA_UserProfile(
    profile_id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_name TEXT NOT NULL UNIQUE,
    character_key TEXT NOT NULL DEFAULT 'gabriel',
    character_level INTEGER NOT NULL DEFAULT 1 CHECK(character_level BETWEEN 1 AND 100),
    mastery_points INTEGER NOT NULL DEFAULT 0 CHECK(mastery_points >= 0),
    active_build_id TEXT,
    primary_profession TEXT NOT NULL DEFAULT '',
    primary_prof_level INTEGER NOT NULL DEFAULT 0 CHECK(primary_prof_level >= 0),
    secondary_profession TEXT NOT NULL DEFAULT '',
    secondary_prof_level INTEGER NOT NULL DEFAULT 0 CHECK(secondary_prof_level >= 0),
    preferred_lang TEXT NOT NULL DEFAULT 'kr_patch',
    is_legacy INTEGER NOT NULL DEFAULT 0 CHECK(is_legacy IN (0,1)),
    is_active INTEGER NOT NULL DEFAULT 0 CHECK(is_active IN (0,1)),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_StashInventory(
    profile_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    location TEXT NOT NULL CHECK(location IN ('stash','bag','shared_stash')),
    owned_qty INTEGER NOT NULL CHECK(owned_qty >= 0),
    shared_usable INTEGER NOT NULL DEFAULT 0 CHECK(shared_usable IN (0,1)),
    source TEXT NOT NULL DEFAULT 'manual',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, item_id, location)
);
CREATE TABLE IF NOT EXISTS HA_ProfilePreference(
    profile_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    custom_target_qty INTEGER CHECK(custom_target_qty IS NULL OR custom_target_qty >= 0),
    locked INTEGER NOT NULL DEFAULT 0 CHECK(locked IN (0,1)),
    recipe_known INTEGER NOT NULL DEFAULT 0 CHECK(recipe_known IN (0,1)),
    manual_rule TEXT NOT NULL DEFAULT 'AUTO',
    memo TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, item_id)
);
CREATE TABLE IF NOT EXISTS HA_QuestObjective(
    objective_id TEXT PRIMARY KEY,
    quest_id TEXT NOT NULL,
    giver TEXT NOT NULL DEFAULT '',
    item_id TEXT,
    condition_type TEXT NOT NULL DEFAULT 'collect' CHECK(condition_type IN ('collect','submit','hold','interact')),
    required_qty INTEGER CHECK(required_qty IS NULL OR required_qty >= 0),
    consumable INTEGER NOT NULL DEFAULT 1 CHECK(consumable IN (0,1)),
    description_ko TEXT NOT NULL DEFAULT '',
    description_en TEXT NOT NULL DEFAULT '',
    repeat_cycle TEXT NOT NULL DEFAULT 'main' CHECK(repeat_cycle IN ('main','daily','weekly','monthly','side','unknown')),
    step_order INTEGER NOT NULL DEFAULT 1,
    is_unmapped INTEGER NOT NULL DEFAULT 0 CHECK(is_unmapped IN (0,1)),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_UserQuestProgress(
    profile_id INTEGER NOT NULL,
    quest_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'reference_candidate' CHECK(status IN ('in_progress','pinned','satisfied','ready_to_turn_in','completed','excluded','unknown','reference_candidate')),
    manual_confirmed INTEGER NOT NULL DEFAULT 0 CHECK(manual_confirmed IN (0,1)),
    repeat_count INTEGER NOT NULL DEFAULT 0 CHECK(repeat_count >= 0),
    last_source TEXT NOT NULL DEFAULT 'catalog',
    conflict_note TEXT NOT NULL DEFAULT '',
    completed_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, quest_id)
);
CREATE TABLE IF NOT EXISTS HA_UserObjectiveProgress(
    profile_id INTEGER NOT NULL,
    objective_id TEXT NOT NULL,
    quest_id TEXT NOT NULL,
    required_qty INTEGER CHECK(required_qty IS NULL OR required_qty >= 0),
    submitted_qty INTEGER CHECK(submitted_qty IS NULL OR submitted_qty >= 0),
    game_progress_qty INTEGER CHECK(game_progress_qty IS NULL OR game_progress_qty >= 0),
    status TEXT NOT NULL DEFAULT 'in_progress' CHECK(status IN ('in_progress','pinned','satisfied','ready_to_turn_in','completed','excluded','unknown')),
    manual_confirmed INTEGER NOT NULL DEFAULT 0 CHECK(manual_confirmed IN (0,1)),
    conflict_flag INTEGER NOT NULL DEFAULT 0 CHECK(conflict_flag IN (0,1)),
    conflict_detail TEXT NOT NULL DEFAULT '',
    last_source TEXT NOT NULL DEFAULT 'catalog',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, objective_id)
);
CREATE TABLE IF NOT EXISTS HA_QuestChangeLog(
    change_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    profile_id INTEGER NOT NULL,
    entity_type TEXT NOT NULL CHECK(entity_type IN ('quest','objective')),
    entity_id TEXT NOT NULL,
    before_json TEXT,
    after_json TEXT,
    evidence TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    reverted INTEGER NOT NULL DEFAULT 0 CHECK(reverted IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_Skill(
    skill_id TEXT PRIMARY KEY,
    branch TEXT NOT NULL,
    menu_kind TEXT NOT NULL DEFAULT 'mastery' CHECK(menu_kind IN ('mastery','ability','xp_unlock','profession')),
    tier INTEGER NOT NULL DEFAULT 1 CHECK(tier >= 0),
    max_rank INTEGER NOT NULL DEFAULT 1 CHECK(max_rank >= 1),
    allocatable INTEGER NOT NULL DEFAULT 1 CHECK(allocatable IN (0,1)),
    character_restriction TEXT NOT NULL DEFAULT '',
    name_en TEXT NOT NULL,
    name_ko TEXT NOT NULL,
    effect_summary TEXT NOT NULL,
    min_branch_points INTEGER NOT NULL DEFAULT 0 CHECK(min_branch_points >= 0),
    min_level INTEGER NOT NULL DEFAULT 1 CHECK(min_level >= 1),
    is_capstone INTEGER NOT NULL DEFAULT 0 CHECK(is_capstone IN (0,1)),
    source_url TEXT NOT NULL DEFAULT '',
    verified_date TEXT NOT NULL DEFAULT '',
    game_build TEXT NOT NULL DEFAULT '',
    license_note TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'candidate' CHECK(verification_status IN ('verified','candidate','rule'))
);
CREATE TABLE IF NOT EXISTS HA_SkillPrerequisite(
    skill_id TEXT NOT NULL,
    prereq_skill_id TEXT NOT NULL,
    min_rank INTEGER NOT NULL DEFAULT 1 CHECK(min_rank >= 1),
    PRIMARY KEY(skill_id, prereq_skill_id)
);
CREATE TABLE IF NOT EXISTS HA_Build(
    build_id TEXT PRIMARY KEY,
    profile_id INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL,
    role_kind TEXT NOT NULL DEFAULT 'farming',
    color_hex TEXT NOT NULL DEFAULT '#14B8A6',
    character_type TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    is_preset INTEGER NOT NULL DEFAULT 0 CHECK(is_preset IN (0,1)),
    source_url TEXT NOT NULL DEFAULT '',
    verified_date TEXT NOT NULL DEFAULT '',
    game_build TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'candidate' CHECK(verification_status IN ('verified','candidate','custom')),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_BuildStep(
    build_id TEXT NOT NULL,
    step_order INTEGER NOT NULL CHECK(step_order >= 1),
    skill_id TEXT NOT NULL,
    target_rank INTEGER NOT NULL DEFAULT 1 CHECK(target_rank >= 1),
    reason TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(build_id, step_order)
);
CREATE TABLE IF NOT EXISTS HA_UserSkill(
    profile_id INTEGER NOT NULL,
    skill_id TEXT NOT NULL,
    current_rank INTEGER NOT NULL DEFAULT 0 CHECK(current_rank >= 0),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, skill_id)
);
CREATE TABLE IF NOT EXISTS HA_UserBuild(
    profile_id INTEGER NOT NULL,
    build_id TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 0 CHECK(is_active IN (0,1)),
    compare_visible INTEGER NOT NULL DEFAULT 0 CHECK(compare_visible IN (0,1)),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, build_id)
);
CREATE TABLE IF NOT EXISTS HA_MapBookmark(
    bookmark_id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL DEFAULT 0,
    map_key TEXT NOT NULL,
    floor_level INTEGER NOT NULL DEFAULT 0,
    category TEXT NOT NULL DEFAULT 'bookmark' CHECK(category IN ('quest','item','container','key','extract','bookmark')),
    label TEXT NOT NULL,
    color_hex TEXT NOT NULL DEFAULT '#EF4444',
    pos_x REAL NOT NULL,
    pos_y REAL NOT NULL,
    related_item_id TEXT,
    related_quest_id TEXT,
    route_order INTEGER,
    memo TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_QuestChain(
    quest_id TEXT PRIMARY KEY,
    chain_key TEXT NOT NULL UNIQUE,
    giver TEXT NOT NULL DEFAULT '',
    chain_group TEXT NOT NULL,
    chain_order INTEGER NOT NULL CHECK(chain_order >= 1),
    title_en TEXT NOT NULL,
    title_ko_patch TEXT NOT NULL DEFAULT '',
    title_ko_companion TEXT NOT NULL DEFAULT '',
    map_id TEXT NOT NULL DEFAULT 'multi',
    source_url TEXT NOT NULL DEFAULT '',
    verified_date TEXT NOT NULL DEFAULT '',
    game_build TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'cross_checked',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_QuestPrerequisite(
    quest_id TEXT NOT NULL,
    prereq_quest_id TEXT NOT NULL,
    relation_type TEXT NOT NULL DEFAULT 'strict_chain' CHECK(relation_type IN ('strict_chain','unlock_branch')),
    verified_date TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(quest_id, prereq_quest_id)
);
"""

SCHEMA_INDEXES = """
CREATE INDEX IF NOT EXISTS IDX_HA_Stash_ProfileItemLoc ON HA_StashInventory(profile_id, item_id, location);
CREATE INDEX IF NOT EXISTS IDX_HA_QuestObj_ItemQuest ON HA_QuestObjective(item_id, quest_id);
CREATE INDEX IF NOT EXISTS IDX_HA_QuestObj_QuestItem ON HA_QuestObjective(quest_id, item_id);
CREATE INDEX IF NOT EXISTS IDX_HA_UserQuest_ProfileStatus ON HA_UserQuestProgress(profile_id, status);
CREATE INDEX IF NOT EXISTS IDX_HA_UserObj_ProfileStatus ON HA_UserObjectiveProgress(profile_id, status);
CREATE INDEX IF NOT EXISTS IDX_HA_BuildStep_Order ON HA_BuildStep(build_id, step_order);
CREATE INDEX IF NOT EXISTS IDX_HA_MapBookmark_ProfileMap ON HA_MapBookmark(profile_id, map_key, category);
CREATE INDEX IF NOT EXISTS IDX_HA_QuestChain_GiverOrder ON HA_QuestChain(giver, chain_group, chain_order);
CREATE INDEX IF NOT EXISTS IDX_HA_QuestPrereq_Prereq ON HA_QuestPrerequisite(prereq_quest_id, quest_id);
"""

SCHEMA_VIEWS = """
CREATE VIEW IF NOT EXISTS HA_V_ProfileStockSummary AS
SELECT
    p.profile_id,
    s.item_id,
    MAX(CASE WHEN s.profile_id = p.profile_id AND s.location = 'stash' THEN s.owned_qty END) AS stash_qty,
    MAX(CASE WHEN s.profile_id = p.profile_id AND s.location = 'bag' THEN s.owned_qty END) AS bag_qty,
    MAX(CASE WHEN s.profile_id = 0 AND s.location = 'shared_stash' AND s.shared_usable = 1 THEN s.owned_qty END) AS shared_usable_qty
FROM HA_UserProfile p
JOIN HA_StashInventory s
  ON (s.profile_id = p.profile_id AND s.location IN ('stash', 'bag'))
  OR (s.profile_id = 0 AND s.location = 'shared_stash' AND s.shared_usable = 1)
GROUP BY p.profile_id, s.item_id;

CREATE VIEW IF NOT EXISTS HA_V_ActiveObjectiveNeeds AS
SELECT
    uqp.profile_id,
    uqp.quest_id,
    uqp.status AS quest_status,
    uqp.manual_confirmed AS quest_manual_confirmed,
    qo.objective_id,
    qo.giver,
    qo.item_id,
    qo.condition_type,
    COALESCE(uop.required_qty, qo.required_qty) AS required_qty,
    COALESCE(uop.submitted_qty, 0) AS submitted_qty,
    uop.game_progress_qty,
    qo.consumable,
    qo.description_ko,
    qo.repeat_cycle,
    COALESCE(uop.status, uqp.status) AS objective_status,
    COALESCE(uop.conflict_flag, 0) AS conflict_flag,
    COALESCE(uop.conflict_detail, '') AS conflict_detail
FROM HA_UserQuestProgress uqp
JOIN HA_QuestObjective qo ON qo.quest_id = uqp.quest_id
LEFT JOIN HA_UserObjectiveProgress uop
       ON uop.profile_id = uqp.profile_id
      AND uop.objective_id = qo.objective_id
WHERE uqp.status IN ('in_progress', 'pinned', 'satisfied', 'ready_to_turn_in');

CREATE VIEW IF NOT EXISTS HA_V_BuildNextSteps AS
SELECT
    ub.profile_id,
    ub.build_id,
    ub.is_active,
    b.name AS build_name,
    b.color_hex,
    bs.step_order,
    bs.skill_id,
    sk.branch,
    sk.tier,
    sk.name_ko,
    sk.name_en,
    sk.max_rank,
    sk.min_branch_points,
    sk.is_capstone,
    bs.target_rank,
    COALESCE(us.current_rank, 0) AS current_rank,
    bs.reason
FROM HA_UserBuild ub
JOIN HA_Build b ON b.build_id = ub.build_id
JOIN HA_BuildStep bs ON bs.build_id = b.build_id
JOIN HA_Skill sk ON sk.skill_id = bs.skill_id
LEFT JOIN HA_UserSkill us
       ON us.profile_id = ub.profile_id
      AND us.skill_id = bs.skill_id;

CREATE VIEW IF NOT EXISTS HA_V_QuestChainProgress AS
SELECT
    p.profile_id,
    qc.quest_id,
    qc.chain_key,
    qc.giver,
    qc.chain_group,
    qc.chain_order,
    qc.title_en,
    qc.title_ko_patch,
    qc.title_ko_companion,
    qc.map_id,
    COALESCE(uqp.status, 'reference_candidate') AS status,
    COALESCE(uqp.manual_confirmed, 0) AS manual_confirmed,
    COALESCE(uqp.last_source, 'catalog') AS last_source
FROM HA_UserProfile p
CROSS JOIN HA_QuestChain qc
LEFT JOIN HA_UserQuestProgress uqp
       ON uqp.profile_id = p.profile_id
      AND uqp.quest_id = qc.quest_id;
"""

SCHEMA = SCHEMA_TABLES + SCHEMA_INDEXES + SCHEMA_VIEWS


def _schema_checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()[:16]


def check_integrity(db: sqlite3.Connection) -> tuple[bool, str]:
    """Run PRAGMA integrity_check and return (ok, detail)."""
    row = db.execute("PRAGMA integrity_check").fetchone()
    detail = row[0] if row else "empty"
    return detail == "ok", str(detail)


def _applied_versions(db: sqlite3.Connection) -> set[int]:
    has_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_SchemaMigration'"
    ).fetchone()
    if not has_table:
        return set()
    return {int(r[0]) for r in db.execute("SELECT version FROM HA_SchemaMigration")}


def create_backup(db_path: Path) -> Path:
    """Create a safe timestamped SQLite backup beside db_path before schema migration."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup = db_path.with_name(f"{db_path.name}.bak_{stamp}")
    counter = 1
    while backup.exists():
        backup = db_path.with_name(f"{db_path.name}.bak_{stamp}_{counter}")
        counter += 1
    # Use SQLite online backup API so WAL state is captured cleanly.
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(backup))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return backup


def _table_exists(db: sqlite3.Connection, name: str) -> bool:
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
    )


def _legacy_quest_status(state: str) -> str:
    return {
        "tracking": "in_progress",
        "completed": "completed",
        "ignored": "excluded",
    }.get(state, "unknown")


def _apply_v1_schema(db: sqlite3.Connection, backup_path: str) -> None:
    """Version 1: Create v0.7.0 HA_ tables, composite indexes, and HA_V_ views."""
    for block in (SCHEMA_TABLES, SCHEMA_INDEXES, SCHEMA_VIEWS):
        for stmt in block.split(";"):
            cleaned = stmt.strip()
            if cleaned:
                db.execute(cleaned)
    db.execute(
        "INSERT INTO HA_SchemaMigration(version, name, backup_path, checksum) VALUES(1, ?, ?, ?)",
        ("v0.7.0_multi_profile_quest_growth_schema", backup_path, _schema_checksum(SCHEMA)),
    )


def _apply_v2_legacy_migration(db: sqlite3.Connection, backup_path: str) -> None:
    """Version 2: Preserve legacy stock/preferences/quest_state once into legacy profile 1."""
    has_profiles = db.execute("SELECT COUNT(*) FROM HA_UserProfile").fetchone()[0] > 0
    legacy_stock = (
        db.execute("SELECT id, place, qty, seen FROM stock").fetchall()
        if _table_exists(db, "stock")
        else []
    )
    legacy_prefs = (
        db.execute("SELECT id, target, locked, recipe_known FROM preferences").fetchall()
        if _table_exists(db, "preferences")
        else []
    )
    legacy_quests = (
        db.execute("SELECT qkey, state FROM quest_state").fetchall()
        if _table_exists(db, "quest_state")
        else []
    )
    had_legacy_data = bool(legacy_stock or legacy_prefs or legacy_quests)

    if not has_profiles:
        profile_name = "기존 기록 (기본 프로필)" if had_legacy_data else "기본 캐릭터"
        cur = db.execute(
            """INSERT INTO HA_UserProfile(
                profile_name, character_key, character_level, mastery_points,
                active_build_id, is_legacy, is_active
            ) VALUES(?, 'gabriel', 1, 0, 'preset_farming_efficiency', 1, 1)""",
            (profile_name,),
        )
        profile_id = int(cur.lastrowid)
        if _table_exists(db, "settings"):
            # Flag first-run setup prompt for brand-new profiles (or unclaimed legacy profile).
            db.execute(
                "INSERT OR IGNORE INTO settings(k, v) VALUES('profile.setup_needed', ?)",
                ("1",),
            )
            db.execute(
                "INSERT OR REPLACE INTO settings(k, v) VALUES('profile.active_id', ?)",
                (str(profile_id),),
            )
    else:
        row = db.execute(
            "SELECT profile_id FROM HA_UserProfile WHERE is_active=1 ORDER BY profile_id LIMIT 1"
        ).fetchone()
        if row is None:
            row = db.execute("SELECT profile_id FROM HA_UserProfile ORDER BY profile_id LIMIT 1").fetchone()
            db.execute("UPDATE HA_UserProfile SET is_active=1 WHERE profile_id=?", (row[0],))
        profile_id = int(row[0])

    # Copy legacy stock once without overwriting any newer profile stock rows.
    for row in legacy_stock:
        item_id, place, qty, seen = row[0], row[1], row[2], row[3]
        if place not in ("stash", "bag"):
            continue
        db.execute(
            """INSERT OR IGNORE INTO HA_StashInventory(
                profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
            ) VALUES(?, ?, ?, ?, 0, 'legacy_migration', COALESCE(?, CURRENT_TIMESTAMP))""",
            (profile_id, item_id, place, qty, seen),
        )

    # Copy legacy preferences once (preserve unmappable item IDs too).
    for row in legacy_prefs:
        item_id, target, locked, recipe_known = row[0], row[1], row[2], row[3]
        db.execute(
            """INSERT OR IGNORE INTO HA_ProfilePreference(
                profile_id, item_id, custom_target_qty, locked, recipe_known, manual_rule
            ) VALUES(?, ?, ?, ?, ?, ?)""",
            (
                profile_id,
                item_id,
                target,
                int(bool(locked)),
                int(bool(recipe_known)),
                "ALWAYS_KEEP" if locked else "AUTO",
            ),
        )

    # Copy legacy quest_state once (preserve unmappable quest keys with manual_confirmed=1).
    for row in legacy_quests:
        qkey, state = row[0], row[1]
        mapped = _legacy_quest_status(state)
        db.execute(
            """INSERT OR IGNORE INTO HA_UserQuestProgress(
                profile_id, quest_id, status, manual_confirmed, last_source
            ) VALUES(?, ?, ?, 1, 'legacy_migration')""",
            (profile_id, qkey, mapped),
        )

    db.execute(
        "INSERT INTO HA_SchemaMigration(version, name, backup_path, checksum) VALUES(2, ?, ?, ?)",
        ("v0.7.0_legacy_personal_data_migration", backup_path, _schema_checksum("v2_legacy")),
    )


def seed_growth_catalog(db: sqlite3.Connection) -> None:
    """Upsert reviewed local non-combat skill & preset build seeds. Never touches personal tables."""
    for sk in SEED_SKILLS:
        db.execute(
            """INSERT INTO HA_Skill(
                skill_id, branch, menu_kind, tier, max_rank, allocatable, character_restriction,
                name_en, name_ko, effect_summary, min_branch_points, min_level, is_capstone,
                source_url, verified_date, game_build, license_note, verification_status
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(skill_id) DO UPDATE SET
                branch=excluded.branch, menu_kind=excluded.menu_kind, tier=excluded.tier,
                max_rank=excluded.max_rank, allocatable=excluded.allocatable,
                character_restriction=excluded.character_restriction,
                name_en=excluded.name_en, name_ko=excluded.name_ko,
                effect_summary=excluded.effect_summary, min_branch_points=excluded.min_branch_points,
                min_level=excluded.min_level, is_capstone=excluded.is_capstone,
                source_url=excluded.source_url, verified_date=excluded.verified_date,
                game_build=excluded.game_build, license_note=excluded.license_note,
                verification_status=excluded.verification_status""",
            (
                sk["skill_id"], sk["branch"], sk["menu_kind"], sk["tier"], sk["max_rank"],
                sk["allocatable"], sk["character_restriction"], sk["name_en"], sk["name_ko"],
                sk["effect_summary"], sk["min_branch_points"], sk["min_level"], sk["is_capstone"],
                sk["source_url"], sk["verified_date"], sk["game_build"], sk["license_note"],
                sk["verification_status"],
            ),
        )
    for skill_id, prereq_id, min_rank in SEED_PREREQUISITES:
        db.execute(
            """INSERT OR REPLACE INTO HA_SkillPrerequisite(skill_id, prereq_skill_id, min_rank)
               VALUES(?, ?, ?)""",
            (skill_id, prereq_id, min_rank),
        )
    for b in SEED_BUILDS:
        # Insert presets only if missing so user edits to preset builds are preserved!
        existing = db.execute(
            "SELECT 1 FROM HA_Build WHERE build_id=?", (b["build_id"],)
        ).fetchone()
        if not existing:
            db.execute(
                """INSERT INTO HA_Build(
                    build_id, profile_id, name, role_kind, color_hex, character_type,
                    description, is_preset, source_url, verified_date, game_build, verification_status
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    b["build_id"], b["profile_id"], b["name"], b["role_kind"], b["color_hex"],
                    b["character_type"], b["description"], b["is_preset"], b["source_url"],
                    b["verified_date"], b["game_build"], b["verification_status"],
                ),
            )
            for order, skill_id, target_rank, reason in b["steps"]:
                db.execute(
                    """INSERT OR IGNORE INTO HA_BuildStep(build_id, step_order, skill_id, target_rank, reason)
                       VALUES(?, ?, ?, ?, ?)""",
                    (b["build_id"], order, skill_id, target_rank, reason),
                )


def _apply_v3_growth_seeds(db: sqlite3.Connection, backup_path: str) -> None:
    """Version 3: Seed reviewed local non-combat skills/builds and link presets to active profile."""
    seed_growth_catalog(db)
    # Link default preset builds to all existing profiles that don't have HA_UserBuild rows yet.
    for row in db.execute("SELECT profile_id, active_build_id FROM HA_UserProfile").fetchall():
        pid = int(row[0])
        active_bid = row[1] or "preset_farming_efficiency"
        has_links = db.execute(
            "SELECT 1 FROM HA_UserBuild WHERE profile_id=? LIMIT 1", (pid,)
        ).fetchone()
        if not has_links:
            for b in SEED_BUILDS:
                bid = b["build_id"]
                db.execute(
                    """INSERT OR IGNORE INTO HA_UserBuild(profile_id, build_id, is_active, compare_visible)
                       VALUES(?, ?, ?, 0)""",
                    (pid, bid, 1 if bid == active_bid else 0),
                )
    db.execute(
        "INSERT INTO HA_SchemaMigration(version, name, backup_path, checksum) VALUES(3, ?, ?, ?)",
        ("v0.7.0_growth_seed_catalog", backup_path, _schema_checksum("v3_growth")),
    )


def _has_column(db: sqlite3.Connection, table: str, column: str) -> bool:
    if not _table_exists(db, table):
        return False
    return any(r[1] == column for r in db.execute(f"PRAGMA table_info({table})").fetchall())


def _apply_v4_isolation_and_objective_backfill(db: sqlite3.Connection, backup_path: str) -> None:
    """Version 4: Isolate HA_InventoryChange/HA_raids/HA_professions/HA_recipe_jobs per profile
    and idempotently backfill missing HA_QuestObjective rows on already-migrated DBs.
    """
    from economy import SCHEMA as ECONOMY_SCHEMA
    from inventory import SCHEMA as INVENTORY_SCHEMA
    from recommendation import sync_catalog_objectives_db

    profiles = [
        int(r[0]) for r in db.execute("SELECT profile_id FROM HA_UserProfile ORDER BY profile_id").fetchall()
    ]
    # Single profile -> unambiguous owner; multiple profiles -> preserve under profile_id=0 (no duplication).
    owner_pid = profiles[0] if len(profiles) == 1 else 0

    # 1. HA_InventoryChange -> ensure profile_id column
    if _table_exists(db, "HA_InventoryChange") and not _has_column(db, "HA_InventoryChange", "profile_id"):
        db.execute("ALTER TABLE HA_InventoryChange RENAME TO HA_InventoryChange_v3_old")
        for stmt in INVENTORY_SCHEMA.split(";"):
            cleaned = stmt.strip()
            if cleaned:
                db.execute(cleaned)
        db.execute(
            """INSERT INTO HA_InventoryChange(
                batch, profile_id, place, item_id, before_qty, before_seen,
                after_qty, seen, source, automatic, undone
            )
            SELECT batch, ?, place, item_id, before_qty, before_seen,
                   after_qty, seen, source, automatic, undone
            FROM HA_InventoryChange_v3_old""",
            (owner_pid,),
        )
        db.execute("DROP TABLE HA_InventoryChange_v3_old")
    elif not _table_exists(db, "HA_InventoryChange"):
        for stmt in INVENTORY_SCHEMA.split(";"):
            cleaned = stmt.strip()
            if cleaned:
                db.execute(cleaned)

    # 2. HA_raids, HA_professions, HA_recipe_jobs -> ensure profile_id column
    need_rebuild = {}
    for tbl in ("HA_raids", "HA_professions", "HA_recipe_jobs"):
        if _table_exists(db, tbl) and not _has_column(db, tbl, "profile_id"):
            db.execute(f"ALTER TABLE {tbl} RENAME TO {tbl}_v3_old")
            need_rebuild[tbl] = True

    for stmt in ECONOMY_SCHEMA.split(";"):
        cleaned = stmt.strip()
        if cleaned:
            db.execute(cleaned)

    if need_rebuild.get("HA_raids"):
        db.execute(
            """INSERT INTO HA_raids(id, profile_id, seen, area, outcome, revenue, cost)
               SELECT id, ?, seen, area, outcome, revenue, cost FROM HA_raids_v3_old""",
            (owner_pid,),
        )
        db.execute("DROP TABLE HA_raids_v3_old")

    if need_rebuild.get("HA_professions"):
        db.execute(
            """INSERT INTO HA_professions(profile_id, name, level)
               SELECT ?, name, level FROM HA_professions_v3_old""",
            (owner_pid,),
        )
        db.execute("DROP TABLE HA_professions_v3_old")

    if need_rebuild.get("HA_recipe_jobs"):
        db.execute(
            """INSERT INTO HA_recipe_jobs(profile_id, item_id, profession)
               SELECT ?, item_id, profession FROM HA_recipe_jobs_v3_old""",
            (owner_pid,),
        )
        db.execute("DROP TABLE HA_recipe_jobs_v3_old")

    # 3. Profile-scoped indexes
    db.execute(
        "CREATE INDEX IF NOT EXISTS IDX_HA_InvChange_ProfileUndone ON HA_InventoryChange(profile_id, undone)"
    )
    db.execute("CREATE INDEX IF NOT EXISTS IDX_HA_Raids_Profile ON HA_raids(profile_id, id)")

    # 4. Sync existing profile primary/secondary professions into HA_professions (non-destructive)
    for row in db.execute(
        """SELECT profile_id, primary_profession, primary_prof_level,
                  secondary_profession, secondary_prof_level
           FROM HA_UserProfile"""
    ).fetchall():
        pid = int(row[0])
        for pname, plvl in ((row[1], row[2]), (row[3], row[4])):
            cleaned = (pname or "").strip()
            if cleaned:
                db.execute(
                    """INSERT OR IGNORE INTO HA_professions(profile_id, name, level)
                       VALUES(?, ?, ?)""",
                    (pid, cleaned, max(0, int(plvl or 0))),
                )

    # 5. Backfill missing HA_QuestObjective rows from active catalog items (preserves all user progress)
    sync_catalog_objectives_db(db)

    db.execute(
        "INSERT INTO HA_SchemaMigration(version, name, backup_path, checksum) VALUES(4, ?, ?, ?)",
        (
            "v0.7.1_profile_isolation_and_objective_backfill",
            backup_path,
            _schema_checksum("v4_isolation_backfill"),
        ),
    )


def _apply_v5_quest_chains(db: sqlite3.Connection, backup_path: str) -> None:
    """Version 5: Add HA_QuestChain & HA_QuestPrerequisite catalog tables + 48 story quests."""
    for stmt in (SCHEMA_TABLES + SCHEMA_INDEXES + SCHEMA_VIEWS).split(";"):
        cleaned = stmt.strip()
        if cleaned:
            db.execute(cleaned)
    seed_quest_chains_db(db)
    db.execute(
        "INSERT INTO HA_SchemaMigration(version, name, backup_path, checksum) VALUES(5, ?, ?, ?)",
        (
            "v0.8.3_story_quest_chain_and_prerequisites",
            backup_path,
            _schema_checksum("v5_quest_chains_48"),
        ),
    )


def _apply_v6_growth_catalog_korean_sync(db: sqlite3.Connection, backup_path: str) -> None:
    """Version 6: Refresh non-combat HA_Skill catalog with exact Korean patch labels & verified tiers.

    Strictly updates catalog tables (HA_Skill / HA_SkillPrerequisite); NEVER modifies user tables.
    """
    seed_growth_catalog(db)
    db.execute(
        "INSERT INTO HA_SchemaMigration(version, name, backup_path, checksum) VALUES(6, ?, ?, ?)",
        (
            "v1.0.2_growth_korean_patch_catalog_sync",
            backup_path,
            _schema_checksum("v6_growth_ko_patch"),
        ),
    )


def _apply_v7_growth_tier4_8_live_sync(db: sqlite3.Connection, backup_path: str) -> None:
    """Version 7: Add EA 1.0 (52195-20261219) live-patch Tier 3-8 Mastery nodes to HA_Skill catalog.

    Strictly upserts HA_Skill / HA_SkillPrerequisite catalog rows; NEVER touches HA_UserSkill or user builds.
    """
    seed_growth_catalog(db)
    db.execute(
        "INSERT INTO HA_SchemaMigration(version, name, backup_path, checksum) VALUES(7, ?, ?, ?)",
        (
            "v3.5.3_growth_tier4_8_live_patch_sync",
            backup_path,
            _schema_checksum("v7_growth_tier4_8_live"),
        ),
    )


MIGRATIONS = (
    (1, _apply_v1_schema),
    (2, _apply_v2_legacy_migration),
    (3, _apply_v3_growth_seeds),
    (4, _apply_v4_isolation_and_objective_backfill),
    (5, _apply_v5_quest_chains),
    (6, _apply_v6_growth_catalog_korean_sync),
    (7, _apply_v7_growth_tier4_8_live_sync),
)


def migrate(
    db: sqlite3.Connection,
    db_path: str | Path | None = None,
    *,
    fail_on_version: int | None = None,
) -> dict:
    """Run pending versioned migrations inside explicit transactions with pre-backup & integrity check.

    `fail_on_version` is a test hook to verify transactional rollback & backup restoration.
    """
    applied = _applied_versions(db)
    pending = [(ver, fn) for ver, fn in MIGRATIONS if ver not in applied]
    if not pending:
        return {"migrated": [], "backup_path": "", "integrity": "ok"}

    ok, detail = check_integrity(db)
    if not ok:
        raise sqlite3.DatabaseError(f"이관 전 DB 무결성 확인 실패: {detail}")

    backup_file: Path | None = None
    path_obj = Path(db_path) if db_path and str(db_path) != ":memory:" else None
    if path_obj is not None and path_obj.is_file() and path_obj.stat().st_size > 0:
        backup_file = create_backup(path_obj)

    backup_str = str(backup_file) if backup_file else ""
    ran: list[int] = []

    try:
        for ver, fn in pending:
            # Explicit transactional migration per version.
            db.execute("BEGIN IMMEDIATE")
            try:
                fn(db, backup_str)
                if fail_on_version == ver:
                    raise RuntimeError(f"Simulated migration failure at version {ver}")
                db.execute("COMMIT")
                ran.append(ver)
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        ok_after, detail_after = check_integrity(db)
        if not ok_after:
            raise sqlite3.DatabaseError(f"이관 후 DB 무결성 확인 실패: {detail_after}")
    except Exception:
        # Restore pre-migration backup on disk if any earlier version committed before a later failure.
        if backup_file is not None and path_obj is not None and backup_file.is_file() and ran:
            db.close()
            shutil.copy2(backup_file, path_obj)
        raise

    return {"migrated": ran, "backup_path": backup_str, "integrity": "ok"}
