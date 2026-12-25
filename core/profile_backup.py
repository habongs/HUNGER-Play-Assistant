"""Cross-PC Personal Data 1-Click JSON Backup & Restore (`Phase 5` · `v3.3.0`).

Exports and restores ONLY the player's personal tables and safe local preferences
(`schema = "play_assistant.personal_backup.v1"`), strictly complying with `AGENTS.md`:
  - Never exports or redistributes proprietary master catalogs (`items`, `loc_keys`, `.locres`)
    or secret API keys (`ai.api_key*`, `*secret*`, `*token*`).
  - Automatically snapshots a pre-restore `.sqlite3.bak_before_import_*` backup before writing.
  - Supports both `'merge'` (safe cross-PC union by `profile_name`, combining learned icon templates
    and taking max cosmetic `submitted_qty`) and `'replace'` (clean personal state overwrite).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

BACKUP_SCHEMA_ID = "play_assistant.personal_backup.v1"
BACKUP_FORMAT_VERSION = 1

_FORBIDDEN_SETTING_PREFIXES: tuple[str, ...] = (
    "loc_",
    "catalog_",
    "ai.api_key",
    "stash.safe_pocket_undo.",
    "stash.safe_pocket_log.",
    "triage.last_settlement.",
    "economy.raid_draft.",
    "economy.raid_dedup.",
)
_FORBIDDEN_SETTING_SUBSTRINGS: tuple[str, ...] = (
    "api_key",
    "secret",
    "token",
    "password",
)
_JSON_DICT_MERGE_SETTINGS: frozenset[str] = frozenset({
    "slot.icons.v1",
    "slot.tooltips.v1",
})

_COSMETIC_STATUS_RANK: dict[str, int] = {
    "locked_level": 0,
    "locked_drop": 1,
    "discovered": 2,
    "excluded": 3,
    "crafted": 4,
}


def _is_safe_personal_setting_key(key: str) -> bool:
    k = (key or "").strip().lower()
    if not k:
        return False
    for pfx in _FORBIDDEN_SETTING_PREFIXES:
        if k.startswith(pfx):
            return False
    for sub in _FORBIDDEN_SETTING_SUBSTRINGS:
        if sub in k:
            return False
    return True


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _fetch_rows_as_dicts(db: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    cur = db.execute(sql, params)
    cols = [d[0] for d in (cur.description or ())]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _create_pre_import_sqlite_backup(store) -> str:
    """Create a timestamped SQLite backup file before mutating personal tables (keeps latest 5)."""
    raw_path = getattr(store, "path", None)
    if not raw_path or str(raw_path) == ":memory:":
        return ""
    db_path = Path(raw_path)
    if not db_path.is_file():
        return ""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_path = db_path.with_name(f"{db_path.name}.bak_before_import_{stamp}")
    dst = sqlite3.connect(str(bak_path))
    try:
        store.db.backup(dst)
    finally:
        dst.close()
    # Prune older pre-import backups beyond latest 5
    old_baks = sorted(
        db_path.parent.glob(f"{db_path.name}.bak_before_import_*"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for stale in old_baks[5:]:
        try:
            stale.unlink(missing_ok=True)
        except OSError:
            pass
    return str(bak_path)


def export_personal_backup(store, *, app_version: str = "3.3.0", game_id: str = "hunger") -> dict[str, Any]:
    """Export all personal tables & safe settings into a portable JSON-serializable dict."""
    db: sqlite3.Connection = store.db
    tables: dict[str, list[dict[str, Any]]] = {}

    ordered_queries: list[tuple[str, str]] = [
        ("HA_UserProfile", "SELECT * FROM HA_UserProfile ORDER BY profile_id ASC"),
        ("HA_StashInventory", "SELECT * FROM HA_StashInventory ORDER BY profile_id ASC, location ASC, item_id ASC"),
        ("HA_ProfilePreference", "SELECT * FROM HA_ProfilePreference ORDER BY profile_id ASC, item_id ASC"),
        ("HA_UserQuestProgress", "SELECT * FROM HA_UserQuestProgress ORDER BY profile_id ASC, quest_id ASC"),
        ("HA_UserObjectiveProgress", "SELECT * FROM HA_UserObjectiveProgress ORDER BY profile_id ASC, objective_id ASC"),
        ("HA_UserSkill", "SELECT * FROM HA_UserSkill ORDER BY profile_id ASC, skill_id ASC"),
        ("HA_UserBuild", "SELECT * FROM HA_UserBuild ORDER BY profile_id ASC, build_id ASC"),
        ("HA_Build_Custom", "SELECT * FROM HA_Build WHERE is_preset=0 ORDER BY build_id ASC"),
        (
            "HA_BuildStep_Custom",
            "SELECT bs.* FROM HA_BuildStep bs JOIN HA_Build b ON b.build_id=bs.build_id "
            "WHERE b.is_preset=0 ORDER BY bs.build_id ASC, bs.step_order ASC",
        ),
        ("HA_professions", "SELECT * FROM HA_professions ORDER BY profile_id ASC, name ASC"),
        ("HA_recipe_jobs", "SELECT * FROM HA_recipe_jobs ORDER BY profile_id ASC, item_id ASC"),
        ("HA_MapBookmark", "SELECT * FROM HA_MapBookmark ORDER BY bookmark_id ASC"),
        ("HA_quotes", "SELECT * FROM HA_quotes ORDER BY item_id ASC, trader ASC"),
        ("HA_raids", "SELECT * FROM HA_raids ORDER BY id ASC"),
        ("HA_CustomItem", "SELECT * FROM HA_CustomItem ORDER BY item_id ASC"),
        ("HA_CosmeticSchema", "SELECT * FROM HA_CosmeticSchema ORDER BY schema_id ASC"),
        (
            "HA_CosmeticRequirement_Progress",
            "SELECT * FROM HA_CosmeticRequirement WHERE submitted_qty > 0 ORDER BY schema_id ASC, item_id ASC",
        ),
    ]
    # Optional future/companion personal tables from master DDL
    optional_tables = ("HA_EquipmentChecklist", "HA_AppSetting")

    for key_name, sql in ordered_queries:
        base_tbl = key_name.split("_Custom")[0].split("_Progress")[0]
        if _table_exists(db, base_tbl):
            tables[key_name] = _fetch_rows_as_dicts(db, sql)
        else:
            tables[key_name] = []

    for opt_tbl in optional_tables:
        if _table_exists(db, opt_tbl):
            tables[opt_tbl] = _fetch_rows_as_dicts(db, f"SELECT * FROM {opt_tbl}")

    safe_settings: dict[str, str] = {}
    if _table_exists(db, "settings"):
        for k, v in db.execute("SELECT k, v FROM settings ORDER BY k ASC").fetchall():
            ks = str(k or "")
            if _is_safe_personal_setting_key(ks):
                safe_settings[ks] = "" if v is None else str(v)

    counts = {k: len(rows) for k, rows in tables.items() if rows}
    counts["settings"] = len(safe_settings)

    active_prof_name = ""
    for p in tables.get("HA_UserProfile", ()):
        if int(p.get("is_active") or 0) == 1:
            active_prof_name = str(p.get("profile_name") or "")
            break

    return {
        "schema": BACKUP_SCHEMA_ID,
        "format_version": BACKUP_FORMAT_VERSION,
        "app_version": str(app_version),
        "game_id": str(game_id),
        "exported_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "active_profile_name": active_prof_name,
        "counts": counts,
        "tables": tables,
        "settings": safe_settings,
    }


def import_personal_backup(
    store,
    payload: dict[str, Any],
    *,
    mode: str = "merge",
) -> dict[str, Any]:
    """Import a personal JSON backup (`mode` = `'merge'` or `'replace'`)."""
    clean_mode = str(mode or "merge").strip().lower()
    if clean_mode not in ("merge", "replace"):
        raise ValueError("복원 모드는 'merge'(병합) 또는 'replace'(덮어쓰기)여야 합니다.")
    if not isinstance(payload, dict):
        raise ValueError("올바른 백업 JSON 객체가 아닙니다.")
    if payload.get("schema") != BACKUP_SCHEMA_ID:
        raise ValueError(f"지원하지 않는 백업 스키마입니다 ({payload.get('schema')!r}).")
    tables = payload.get("tables")
    if not isinstance(tables, dict):
        raise ValueError("백업 JSON에 'tables' 항목이 없습니다.")

    backup_file = _create_pre_import_sqlite_backup(store)
    db: sqlite3.Connection = store.db
    incoming_profiles = list(tables.get("HA_UserProfile") or [])
    if not incoming_profiles and clean_mode == "replace":
        raise ValueError("덮어쓰기 복원에는 최소 1개 이상의 프로필(HA_UserProfile)이 포함되어야 합니다.")

    restored_counts: dict[str, int] = {}
    pid_map: dict[int, int] = {0: 0}

    with db:
        if clean_mode == "replace":
            for tbl in (
                "HA_StashInventory",
                "HA_ProfilePreference",
                "HA_UserQuestProgress",
                "HA_UserObjectiveProgress",
                "HA_UserSkill",
                "HA_UserBuild",
                "HA_professions",
                "HA_recipe_jobs",
                "HA_MapBookmark",
                "HA_quotes",
                "HA_raids",
                "HA_CustomItem",
            ):
                if _table_exists(db, tbl):
                    db.execute(f"DELETE FROM {tbl}")
            if _table_exists(db, "HA_Build") and _table_exists(db, "HA_BuildStep"):
                db.execute("DELETE FROM HA_BuildStep WHERE build_id IN (SELECT build_id FROM HA_Build WHERE is_preset=0)")
                db.execute("DELETE FROM HA_Build WHERE is_preset=0")
            if _table_exists(db, "HA_CosmeticRequirement"):
                db.execute("UPDATE HA_CosmeticRequirement SET submitted_qty=0")
            if _table_exists(db, "HA_UserProfile"):
                db.execute("DELETE FROM HA_UserProfile")

            active_assigned = False
            for idx, p in enumerate(incoming_profiles):
                src_pid = int(p.get("profile_id") or (idx + 1))
                pname = str(p.get("profile_name") or f"프로필 {src_pid}").strip() or f"프로필 {src_pid}"
                is_act = 1 if (int(p.get("is_active") or 0) == 1 and not active_assigned) else 0
                if is_act:
                    active_assigned = True
                db.execute(
                    """INSERT INTO HA_UserProfile(
                        profile_id, profile_name, character_key, character_level, mastery_points,
                        active_build_id, primary_profession, primary_prof_level,
                        secondary_profession, secondary_prof_level, preferred_lang, is_legacy, is_active
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        src_pid,
                        pname,
                        str(p.get("character_key") or "gabriel"),
                        max(1, min(100, int(p.get("character_level") or 1))),
                        max(0, int(p.get("mastery_points") or 0)),
                        p.get("active_build_id"),
                        str(p.get("primary_profession") or ""),
                        max(0, int(p.get("primary_prof_level") or 0)),
                        str(p.get("secondary_profession") or ""),
                        max(0, int(p.get("secondary_prof_level") or 0)),
                        str(p.get("preferred_lang") or "kr_patch"),
                        1 if int(p.get("is_legacy") or 0) else 0,
                        is_act,
                    ),
                )
                pid_map[src_pid] = src_pid
            if not active_assigned and incoming_profiles:
                first_pid = int(incoming_profiles[0].get("profile_id") or 1)
                db.execute("UPDATE HA_UserProfile SET is_active=1 WHERE profile_id=?", (first_pid,))
            restored_counts["HA_UserProfile"] = len(incoming_profiles)
        else:
            # Merge mode: match existing profiles by profile_name; insert missing ones
            existing_by_name = {
                str(r[1]): int(r[0])
                for r in db.execute("SELECT profile_id, profile_name FROM HA_UserProfile").fetchall()
            }
            prof_touched = 0
            for idx, p in enumerate(incoming_profiles):
                src_pid = int(p.get("profile_id") or (idx + 1))
                pname = str(p.get("profile_name") or f"프로필 {src_pid}").strip() or f"프로필 {src_pid}"
                ckey = str(p.get("character_key") or "gabriel")
                clvl = max(1, min(100, int(p.get("character_level") or 1)))
                mpts = max(0, int(p.get("mastery_points") or 0))
                abid = p.get("active_build_id")
                p1 = str(p.get("primary_profession") or "")
                p1_lvl = max(0, int(p.get("primary_prof_level") or 0))
                p2 = str(p.get("secondary_profession") or "")
                p2_lvl = max(0, int(p.get("secondary_prof_level") or 0))
                lang = str(p.get("preferred_lang") or "kr_patch")

                if pname in existing_by_name:
                    dst_pid = existing_by_name[pname]
                    cur_row = db.execute(
                        "SELECT character_level FROM HA_UserProfile WHERE profile_id=?",
                        (dst_pid,),
                    ).fetchone()
                    merged_lvl = max(clvl, int(cur_row[0]) if cur_row else 1)
                    db.execute(
                        """UPDATE HA_UserProfile
                           SET character_key=?, character_level=?, mastery_points=?,
                               active_build_id=COALESCE(?, active_build_id),
                               primary_profession=CASE WHEN ?!='' THEN ? ELSE primary_profession END,
                               primary_prof_level=MAX(primary_prof_level, ?),
                               secondary_profession=CASE WHEN ?!='' THEN ? ELSE secondary_profession END,
                               secondary_prof_level=MAX(secondary_prof_level, ?),
                               preferred_lang=?, updated_at=CURRENT_TIMESTAMP
                           WHERE profile_id=?""",
                        (ckey, merged_lvl, mpts, abid, p1, p1, p1_lvl, p2, p2, p2_lvl, lang, dst_pid),
                    )
                else:
                    cur = db.execute(
                        """INSERT INTO HA_UserProfile(
                            profile_name, character_key, character_level, mastery_points,
                            active_build_id, primary_profession, primary_prof_level,
                            secondary_profession, secondary_prof_level, preferred_lang, is_legacy, is_active
                        ) VALUES(?,?,?,?,?,?,?,?,?,?,0,0)""",
                        (pname, ckey, clvl, mpts, abid, p1, p1_lvl, p2, p2_lvl, lang),
                    )
                    dst_pid = int(cur.lastrowid)
                    existing_by_name[pname] = dst_pid
                pid_map[src_pid] = dst_pid
                prof_touched += 1
            active_name = str(payload.get("active_profile_name") or "").strip()
            if active_name and active_name in existing_by_name:
                db.execute("UPDATE HA_UserProfile SET is_active=0")
                db.execute("UPDATE HA_UserProfile SET is_active=1 WHERE profile_id=?", (existing_by_name[active_name],))
            restored_counts["HA_UserProfile"] = prof_touched

        fallback_pid_row = db.execute(
            "SELECT profile_id FROM HA_UserProfile ORDER BY is_active DESC, profile_id ASC LIMIT 1"
        ).fetchone()
        default_dst_pid = int(fallback_pid_row[0]) if fallback_pid_row else 1

        def _map_pid(raw_pid: Any) -> int:
            if raw_pid is None:
                return default_dst_pid
            ip = int(raw_pid)
            if ip == 0:
                return 0
            return pid_map.get(ip, default_dst_pid)

        # 1. HA_StashInventory
        stash_rows = list(tables.get("HA_StashInventory") or [])
        if _table_exists(db, "HA_StashInventory"):
            cnt = 0
            for r in stash_rows:
                iid = str(r.get("item_id") or "").strip()
                loc = str(r.get("location") or "stash").strip()
                if not iid or loc not in ("stash", "bag", "shared_stash"):
                    continue
                db.execute(
                    """INSERT INTO HA_StashInventory(profile_id, item_id, location, owned_qty, shared_usable, source)
                       VALUES(?,?,?,?,?,?)
                       ON CONFLICT(profile_id, item_id, location) DO UPDATE SET
                           owned_qty=excluded.owned_qty,
                           shared_usable=excluded.shared_usable,
                           source=excluded.source,
                           updated_at=CURRENT_TIMESTAMP""",
                    (
                        _map_pid(r.get("profile_id")),
                        iid,
                        loc,
                        max(0, int(r.get("owned_qty") or 0)),
                        1 if int(r.get("shared_usable") or 0) else 0,
                        str(r.get("source") or "backup"),
                    ),
                )
                cnt += 1
            restored_counts["HA_StashInventory"] = cnt

        # 2. HA_ProfilePreference
        pref_rows = list(tables.get("HA_ProfilePreference") or [])
        if _table_exists(db, "HA_ProfilePreference"):
            cnt = 0
            for r in pref_rows:
                iid = str(r.get("item_id") or "").strip()
                if not iid:
                    continue
                tgt = r.get("custom_target_qty")
                clean_tgt = max(0, int(tgt)) if tgt is not None else None
                db.execute(
                    """INSERT INTO HA_ProfilePreference(
                           profile_id, item_id, custom_target_qty, locked, recipe_known, manual_rule, memo
                       ) VALUES(?,?,?,?,?,?,?)
                       ON CONFLICT(profile_id, item_id) DO UPDATE SET
                           custom_target_qty=COALESCE(excluded.custom_target_qty, HA_ProfilePreference.custom_target_qty),
                           locked=MAX(HA_ProfilePreference.locked, excluded.locked),
                           recipe_known=MAX(HA_ProfilePreference.recipe_known, excluded.recipe_known),
                           manual_rule=excluded.manual_rule,
                           memo=CASE WHEN excluded.memo!='' THEN excluded.memo ELSE HA_ProfilePreference.memo END,
                           updated_at=CURRENT_TIMESTAMP""",
                    (
                        _map_pid(r.get("profile_id")),
                        iid,
                        clean_tgt,
                        1 if int(r.get("locked") or 0) else 0,
                        1 if int(r.get("recipe_known") or 0) else 0,
                        str(r.get("manual_rule") or "AUTO"),
                        str(r.get("memo") or ""),
                    ),
                )
                cnt += 1
            restored_counts["HA_ProfilePreference"] = cnt

        # 3. HA_UserQuestProgress & HA_UserObjectiveProgress
        uqp_rows = list(tables.get("HA_UserQuestProgress") or [])
        if _table_exists(db, "HA_UserQuestProgress"):
            cnt = 0
            for r in uqp_rows:
                qid = str(r.get("quest_id") or "").strip()
                if not qid:
                    continue
                db.execute(
                    """INSERT INTO HA_UserQuestProgress(
                           profile_id, quest_id, status, manual_confirmed, repeat_count,
                           last_source, conflict_note, completed_at
                       ) VALUES(?,?,?,?,?,?,?,?)
                       ON CONFLICT(profile_id, quest_id) DO UPDATE SET
                           status=excluded.status,
                           manual_confirmed=MAX(HA_UserQuestProgress.manual_confirmed, excluded.manual_confirmed),
                           repeat_count=MAX(HA_UserQuestProgress.repeat_count, excluded.repeat_count),
                           last_source=excluded.last_source,
                           conflict_note=excluded.conflict_note,
                           completed_at=COALESCE(excluded.completed_at, HA_UserQuestProgress.completed_at),
                           updated_at=CURRENT_TIMESTAMP""",
                    (
                        _map_pid(r.get("profile_id")),
                        qid,
                        str(r.get("status") or "reference_candidate"),
                        1 if int(r.get("manual_confirmed") or 0) else 0,
                        max(0, int(r.get("repeat_count") or 0)),
                        str(r.get("last_source") or "backup"),
                        str(r.get("conflict_note") or ""),
                        r.get("completed_at"),
                    ),
                )
                cnt += 1
            restored_counts["HA_UserQuestProgress"] = cnt

        uop_rows = list(tables.get("HA_UserObjectiveProgress") or [])
        if _table_exists(db, "HA_UserObjectiveProgress"):
            cnt = 0
            for r in uop_rows:
                oid = str(r.get("objective_id") or "").strip()
                qid = str(r.get("quest_id") or "").strip()
                if not oid or not qid:
                    continue
                req_q = r.get("required_qty")
                sub_q = r.get("submitted_qty")
                gp_q = r.get("game_progress_qty")
                db.execute(
                    """INSERT INTO HA_UserObjectiveProgress(
                           profile_id, objective_id, quest_id, required_qty, submitted_qty,
                           game_progress_qty, status, manual_confirmed, conflict_flag, conflict_detail, last_source
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(profile_id, objective_id) DO UPDATE SET
                           required_qty=COALESCE(excluded.required_qty, HA_UserObjectiveProgress.required_qty),
                           submitted_qty=MAX(COALESCE(HA_UserObjectiveProgress.submitted_qty, 0), COALESCE(excluded.submitted_qty, 0)),
                           game_progress_qty=COALESCE(excluded.game_progress_qty, HA_UserObjectiveProgress.game_progress_qty),
                           status=excluded.status,
                           manual_confirmed=MAX(HA_UserObjectiveProgress.manual_confirmed, excluded.manual_confirmed),
                           last_source=excluded.last_source,
                           updated_at=CURRENT_TIMESTAMP""",
                    (
                        _map_pid(r.get("profile_id")),
                        oid,
                        qid,
                        max(0, int(req_q)) if req_q is not None else None,
                        max(0, int(sub_q)) if sub_q is not None else None,
                        max(0, int(gp_q)) if gp_q is not None else None,
                        str(r.get("status") or "in_progress"),
                        1 if int(r.get("manual_confirmed") or 0) else 0,
                        1 if int(r.get("conflict_flag") or 0) else 0,
                        str(r.get("conflict_detail") or ""),
                        str(r.get("last_source") or "backup"),
                    ),
                )
                cnt += 1
            restored_counts["HA_UserObjectiveProgress"] = cnt

        # 4. Custom Builds + HA_UserSkill + HA_UserBuild
        if _table_exists(db, "HA_Build") and _table_exists(db, "HA_BuildStep"):
            cb_cnt = 0
            for b in list(tables.get("HA_Build_Custom") or []):
                bid = str(b.get("build_id") or "").strip()
                if not bid:
                    continue
                db.execute(
                    """INSERT INTO HA_Build(
                           build_id, profile_id, name, role_kind, color_hex, character_type,
                           description, is_preset, source_url, verified_date, game_build, verification_status
                       ) VALUES(?,?,?,?,?,?,?,0,?,?,?,'custom')
                       ON CONFLICT(build_id) DO UPDATE SET
                           profile_id=excluded.profile_id, name=excluded.name,
                           role_kind=excluded.role_kind, color_hex=excluded.color_hex,
                           character_type=excluded.character_type, description=excluded.description,
                           updated_at=CURRENT_TIMESTAMP""",
                    (
                        bid,
                        _map_pid(b.get("profile_id")),
                        str(b.get("name") or "커스텀 빌드"),
                        str(b.get("role_kind") or "custom"),
                        str(b.get("color_hex") or "#14B8A6"),
                        str(b.get("character_type") or ""),
                        str(b.get("description") or ""),
                        str(b.get("source_url") or ""),
                        str(b.get("verified_date") or ""),
                        str(b.get("game_build") or ""),
                    ),
                )
                db.execute("DELETE FROM HA_BuildStep WHERE build_id=?", (bid,))
                cb_cnt += 1
            for bs in list(tables.get("HA_BuildStep_Custom") or []):
                bid = str(bs.get("build_id") or "").strip()
                sid = str(bs.get("skill_id") or "").strip()
                if not bid or not sid:
                    continue
                db.execute(
                    """INSERT OR REPLACE INTO HA_BuildStep(build_id, step_order, skill_id, target_rank, reason)
                       VALUES(?,?,?,?,?)""",
                    (
                        bid,
                        max(1, int(bs.get("step_order") or 1)),
                        sid,
                        max(1, int(bs.get("target_rank") or 1)),
                        str(bs.get("reason") or ""),
                    ),
                )
            if cb_cnt:
                restored_counts["HA_Build_Custom"] = cb_cnt

        if _table_exists(db, "HA_UserSkill"):
            cnt = 0
            for r in list(tables.get("HA_UserSkill") or []):
                sid = str(r.get("skill_id") or "").strip()
                if not sid:
                    continue
                rk = max(0, int(r.get("current_rank") or 0))
                if clean_mode == "replace":
                    db.execute(
                        """INSERT OR REPLACE INTO HA_UserSkill(profile_id, skill_id, current_rank, updated_at)
                           VALUES(?,?,?,CURRENT_TIMESTAMP)""",
                        (_map_pid(r.get("profile_id")), sid, rk),
                    )
                else:
                    db.execute(
                        """INSERT INTO HA_UserSkill(profile_id, skill_id, current_rank, updated_at)
                           VALUES(?,?,?,CURRENT_TIMESTAMP)
                           ON CONFLICT(profile_id, skill_id) DO UPDATE SET
                               current_rank=MAX(HA_UserSkill.current_rank, excluded.current_rank),
                               updated_at=CURRENT_TIMESTAMP""",
                        (_map_pid(r.get("profile_id")), sid, rk),
                    )
                cnt += 1
            restored_counts["HA_UserSkill"] = cnt

        if _table_exists(db, "HA_UserBuild"):
            cnt = 0
            for r in list(tables.get("HA_UserBuild") or []):
                bid = str(r.get("build_id") or "").strip()
                if not bid:
                    continue
                db.execute(
                    """INSERT INTO HA_UserBuild(profile_id, build_id, is_active, compare_visible, updated_at)
                       VALUES(?,?,?,?,CURRENT_TIMESTAMP)
                       ON CONFLICT(profile_id, build_id) DO UPDATE SET
                           is_active=excluded.is_active,
                           compare_visible=excluded.compare_visible,
                           updated_at=CURRENT_TIMESTAMP""",
                    (
                        _map_pid(r.get("profile_id")),
                        bid,
                        1 if int(r.get("is_active") or 0) else 0,
                        1 if int(r.get("compare_visible") or 0) else 0,
                    ),
                )
                cnt += 1
            restored_counts["HA_UserBuild"] = cnt

        # 5. HA_professions & HA_recipe_jobs
        if _table_exists(db, "HA_professions"):
            cnt = 0
            for r in list(tables.get("HA_professions") or []):
                pname = str(r.get("name") or "").strip()
                if not pname:
                    continue
                lvl = max(0, int(r.get("level") or 0))
                db.execute(
                    """INSERT INTO HA_professions(profile_id, name, level) VALUES(?,?,?)
                       ON CONFLICT(profile_id, name) DO UPDATE SET
                           level=MAX(HA_professions.level, excluded.level)""",
                    (_map_pid(r.get("profile_id")), pname, lvl),
                )
                cnt += 1
            restored_counts["HA_professions"] = cnt

        if _table_exists(db, "HA_recipe_jobs"):
            cnt = 0
            for r in list(tables.get("HA_recipe_jobs") or []):
                iid = str(r.get("item_id") or "").strip()
                prof_n = str(r.get("profession") or "").strip()
                if not iid or not prof_n:
                    continue
                db.execute(
                    """INSERT OR REPLACE INTO HA_recipe_jobs(profile_id, item_id, profession)
                       VALUES(?,?,?)""",
                    (_map_pid(r.get("profile_id")), iid, prof_n),
                )
                cnt += 1
            restored_counts["HA_recipe_jobs"] = cnt

        # 6. HA_MapBookmark (deduplicate by (profile_id, map_key, floor_level, label, rounded pos))
        if _table_exists(db, "HA_MapBookmark"):
            existing_bm = {
                (
                    int(r[0]),
                    str(r[1]),
                    int(r[2]),
                    str(r[3]),
                    round(float(r[4]), 4),
                    round(float(r[5]), 4),
                )
                for r in db.execute(
                    "SELECT profile_id, map_key, floor_level, label, pos_x, pos_y FROM HA_MapBookmark"
                ).fetchall()
            }
            cnt = 0
            for r in list(tables.get("HA_MapBookmark") or []):
                mkey = str(r.get("map_key") or "").strip()
                lbl = str(r.get("label") or "").strip()
                if not mkey or not lbl:
                    continue
                dpid = _map_pid(r.get("profile_id"))
                fl = int(r.get("floor_level") or 0)
                px = float(r.get("pos_x") or 0.0)
                py = float(r.get("pos_y") or 0.0)
                sig = (dpid, mkey, fl, lbl, round(px, 4), round(py, 4))
                if sig in existing_bm:
                    continue
                cat = str(r.get("category") or "bookmark")
                if cat not in ("quest", "item", "container", "key", "extract", "bookmark"):
                    cat = "bookmark"
                db.execute(
                    """INSERT INTO HA_MapBookmark(
                           profile_id, map_key, floor_level, category, label, color_hex,
                           pos_x, pos_y, related_item_id, related_quest_id, route_order, memo, source
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        dpid,
                        mkey,
                        fl,
                        cat,
                        lbl,
                        str(r.get("color_hex") or "#EF4444"),
                        px,
                        py,
                        r.get("related_item_id"),
                        r.get("related_quest_id"),
                        r.get("route_order"),
                        str(r.get("memo") or ""),
                        str(r.get("source") or "backup"),
                    ),
                )
                existing_bm.add(sig)
                cnt += 1
            restored_counts["HA_MapBookmark"] = cnt

        # 7. HA_quotes & HA_raids
        if _table_exists(db, "HA_quotes"):
            cnt = 0
            for r in list(tables.get("HA_quotes") or []):
                iid = str(r.get("item_id") or "").strip()
                tr = str(r.get("trader") or "").strip()
                if not iid or not tr:
                    continue
                db.execute(
                    """INSERT OR REPLACE INTO HA_quotes(item_id, trader, price, seen)
                       VALUES(?,?,?,?)""",
                    (
                        iid,
                        tr,
                        max(0, int(r.get("price") or 0)),
                        str(r.get("seen") or datetime.now(timezone.utc).isoformat(timespec="seconds")),
                    ),
                )
                cnt += 1
            restored_counts["HA_quotes"] = cnt

        if _table_exists(db, "HA_raids"):
            existing_raids = {
                (int(r[0]), str(r[1]), str(r[2]), str(r[3]), int(r[4] or 0), int(r[5] or 0))
                for r in db.execute(
                    "SELECT profile_id, seen, area, outcome, COALESCE(revenue,0), COALESCE(cost,0) FROM HA_raids"
                ).fetchall()
            }
            cnt = 0
            for r in list(tables.get("HA_raids") or []):
                area = str(r.get("area") or "").strip()
                outcome = str(r.get("outcome") or "미확인").strip()
                if not area or outcome not in ("탈출", "사망", "미확인"):
                    continue
                dpid = _map_pid(r.get("profile_id"))
                seen = str(r.get("seen") or "")
                rev = max(0, int(r.get("revenue") or 0)) if r.get("revenue") is not None else 0
                cost = max(0, int(r.get("cost") or 0)) if r.get("cost") is not None else 0
                sig = (dpid, seen, area, outcome, rev, cost)
                if sig in existing_raids:
                    continue
                db.execute(
                    "INSERT INTO HA_raids(profile_id, seen, area, outcome, revenue, cost) VALUES(?,?,?,?,?,?)",
                    (dpid, seen or datetime.now(timezone.utc).isoformat(timespec="seconds"), area, outcome, rev, cost),
                )
                existing_raids.add(sig)
                cnt += 1
            restored_counts["HA_raids"] = cnt

        # 8. HA_CustomItem
        if _table_exists(db, "HA_CustomItem"):
            cnt = 0
            for r in list(tables.get("HA_CustomItem") or []):
                iid = str(r.get("item_id") or "").strip()
                if not iid:
                    continue
                db.execute(
                    """INSERT OR REPLACE INTO HA_CustomItem(
                           item_id, en, ko, category, rarity, price, stack, tier,
                           quests_json, aliases_json, note, source, updated_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)""",
                    (
                        iid,
                        str(r.get("en") or iid),
                        str(r.get("ko") or iid),
                        str(r.get("category") or "Generic"),
                        str(r.get("rarity") or "Common"),
                        max(0, int(r["price"])) if r.get("price") is not None else None,
                        max(1, int(r.get("stack") or 1)),
                        str(r.get("tier") or ""),
                        str(r.get("quests_json") or "[]"),
                        str(r.get("aliases_json") or "[]"),
                        str(r.get("note") or ""),
                        str(r.get("source") or "backup"),
                    ),
                )
                cnt += 1
            restored_counts["HA_CustomItem"] = cnt

        # 9. HA_CosmeticSchema & HA_CosmeticRequirement progress
        if _table_exists(db, "HA_CosmeticSchema"):
            existing_status = {
                str(r[0]): str(r[1])
                for r in db.execute("SELECT schema_id, status FROM HA_CosmeticSchema").fetchall()
            }
            cnt = 0
            for r in list(tables.get("HA_CosmeticSchema") or []):
                sc_id = str(r.get("schema_id") or "").strip()
                inc_st = str(r.get("status") or "discovered").strip()
                if not sc_id or inc_st not in _COSMETIC_STATUS_RANK:
                    continue
                if sc_id in existing_status:
                    cur_st = existing_status[sc_id]
                    chosen_st = (
                        inc_st
                        if (clean_mode == "replace" or _COSMETIC_STATUS_RANK[inc_st] >= _COSMETIC_STATUS_RANK.get(cur_st, 0))
                        else cur_st
                    )
                    if chosen_st != cur_st:
                        db.execute(
                            "UPDATE HA_CosmeticSchema SET status=?, updated_at=CURRENT_TIMESTAMP WHERE schema_id=?",
                            (chosen_st, sc_id),
                        )
                        cnt += 1
                else:
                    slot = str(r.get("slot_type") or "outfit")
                    if slot not in ("outfit", "bag", "weapon", "emblem"):
                        slot = "outfit"
                    db.execute(
                        """INSERT INTO HA_CosmeticSchema(
                               schema_id, character_key, slot_type, name_ko, name_en, status, unlock_level, source_note
                           ) VALUES(?,?,?,?,?,?,?,?)""",
                        (
                            sc_id,
                            str(r.get("character_key") or "all"),
                            slot,
                            str(r.get("name_ko") or sc_id),
                            str(r.get("name_en") or ""),
                            inc_st,
                            r.get("unlock_level"),
                            str(r.get("source_note") or ""),
                        ),
                    )
                    cnt += 1
            restored_counts["HA_CosmeticSchema"] = cnt

        if _table_exists(db, "HA_CosmeticRequirement"):
            cnt = 0
            for r in list(tables.get("HA_CosmeticRequirement_Progress") or []):
                sc_id = str(r.get("schema_id") or "").strip()
                iid = str(r.get("item_id") or "").strip()
                sub_q = max(0, int(r.get("submitted_qty") or 0))
                if not sc_id or not iid or sub_q <= 0:
                    continue
                if clean_mode == "replace":
                    db.execute(
                        "UPDATE HA_CosmeticRequirement SET submitted_qty=? WHERE schema_id=? AND item_id=?",
                        (sub_q, sc_id, iid),
                    )
                else:
                    db.execute(
                        "UPDATE HA_CosmeticRequirement SET submitted_qty=MAX(submitted_qty, ?) WHERE schema_id=? AND item_id=?",
                        (sub_q, sc_id, iid),
                    )
                cnt += 1
            restored_counts["HA_CosmeticRequirement_Progress"] = cnt

        # 10. Safe personal settings (union-merging learned icon dictionaries & remapping .p<pid> keys!)
        inc_settings = payload.get("settings")
        if isinstance(inc_settings, dict) and _table_exists(db, "settings"):
            scnt = 0
            pid_key_re = re.compile(r"\.p(\d+)(?=\.|$)")
            for raw_k, raw_v in inc_settings.items():
                ks = str(raw_k or "")
                if not _is_safe_personal_setting_key(ks):
                    continue
                m_pid = pid_key_re.search(ks)
                if m_pid is not None:
                    src_p = int(m_pid.group(1))
                    if clean_mode == "merge" and src_p not in pid_map:
                        # Skip orphaned profile-scoped setting keys that belong to no exported profile
                        continue
                    dst_p = pid_map.get(src_p, src_p)
                    ks = pid_key_re.sub(f".p{dst_p}", ks, count=1)
                vs = "" if raw_v is None else str(raw_v)
                if clean_mode == "merge" and (ks in _JSON_DICT_MERGE_SETTINGS or ks.startswith("stash.safe_pocket.p")):
                    cur_row = db.execute("SELECT v FROM settings WHERE k=?", (ks,)).fetchone()
                    if cur_row and cur_row[0]:
                        try:
                            cur_d = json.loads(str(cur_row[0]))
                            inc_d = json.loads(vs)
                            if isinstance(cur_d, dict) and isinstance(inc_d, dict):
                                if ks.startswith("stash.safe_pocket.p"):
                                    merged_d = dict(cur_d)
                                    for ik, iv in inc_d.items():
                                        if isinstance(iv, int) and not isinstance(iv, bool):
                                            merged_d[str(ik)] = max(int(merged_d.get(str(ik), 0) or 0), iv)
                                else:
                                    merged_d = dict(cur_d)
                                    merged_d.update(inc_d)
                                vs = json.dumps(merged_d, ensure_ascii=False)
                        except Exception:
                            pass
                db.execute("INSERT OR REPLACE INTO settings(k, v) VALUES(?, ?)", (ks, vs))
                scnt += 1
            restored_counts["settings"] = scnt

    # Re-apply custom items & refresh Store active profile + caches
    try:
        from core.ai_commander import reapply_custom_items

        reapply_custom_items(store)
    except Exception:
        pass
    try:
        if hasattr(store, "_restore_active_profile_id"):
            act_pid = store._restore_active_profile_id()
            store.active_profile_id = act_pid
            if hasattr(store, "_on_profile_changed"):
                store._on_profile_changed(act_pid)
        elif hasattr(store, "invalidate_caches"):
            store.invalidate_caches()
    except Exception:
        if hasattr(store, "invalidate_caches"):
            store.invalidate_caches()

    return {
        "ok": True,
        "mode": clean_mode,
        "pre_restore_backup_path": backup_file,
        "restored_counts": restored_counts,
        "active_profile_id": getattr(store, "active_profile_id", 1),
    }
