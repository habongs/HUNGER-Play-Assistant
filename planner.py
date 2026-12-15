"""Offline quest journal, per-objective tracker, change log/undo, and source planner."""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
import uuid

from recommendation import (
    ACTIVE_QUEST_STATUSES,
    ALL_QUEST_STATUSES,
    cadence_to_cycle,
    evaluate_all_needed,
    evaluate_item,
    parse_quest_tag,
)


SCHEMA = """
CREATE TABLE IF NOT EXISTS quest_state(qkey TEXT PRIMARY KEY,state TEXT NOT NULL CHECK(state IN ('tracking','completed','ignored')));
CREATE TABLE IF NOT EXISTS loot_sources(item_id TEXT NOT NULL,location TEXT NOT NULL,container TEXT NOT NULL,probability REAL,source TEXT NOT NULL,version TEXT NOT NULL,PRIMARY KEY(item_id,location,container,source));
"""
TAG = re.compile(r"^\[(메인|일간|주간|월간)\]\s*(.+?)(?:\s+×\s*(\d+))?$")

# Backward-compatible status aliases from v0.2–v0.6.1
_LEGACY_STATE_MAP = {
    "tracking": "in_progress",
    "completed": "completed",
    "ignored": "excluded",
}


def parse_tag(tag):
    m = TAG.fullmatch(tag.strip())
    if not m:
        return None
    cadence, title, qty = m.groups()
    # No multiplier is not proof that the item is consumed once.
    return f"[{cadence}] {title}", cadence, int(qty) if qty else None


def normalize_quest_status(state: str) -> str:
    mapped = _LEGACY_STATE_MAP.get(state, state)
    if mapped not in ALL_QUEST_STATUSES:
        raise ValueError(f"지원하지 않는 퀘스트 상태입니다: {state}")
    return mapped


class Planner:
    def __init__(self, store):
        self.s = store
        self.db = store.db
        self.db.executescript(SCHEMA)
        self._cache = None
        self._cache_key = None

    def invalidate(self):
        self._cache = None
        self._cache_key = None
        if hasattr(self.s, "_rec_cache") and self.s._rec_cache is not None:
            self.s._rec_cache.invalidate()

    def _pid(self) -> int:
        return getattr(self.s, "active_profile_id", 1)

    def journal(self):
        """Return all catalog + profile-registered quests scoped to the active character.

        Main quests NOT yet accepted by the active character are strictly classified as
        'reference_candidate' (참고 후보), separate from actually accepted 'in_progress'/'pinned' quests.
        """
        key_sig = (self._pid(), self.db.total_changes)
        if self._cache is not None and self._cache_key == key_sig:
            return self._cache

        pid = self._pid()
        progress = {
            r["quest_id"]: dict(r)
            for r in self.db.execute(
                """SELECT quest_id, status, manual_confirmed, repeat_count, last_source, conflict_note
                   FROM HA_UserQuestProgress WHERE profile_id=?""",
                (pid,),
            ).fetchall()
        }
        obj_prog = {
            r["objective_id"]: dict(r)
            for r in self.db.execute(
                """SELECT objective_id, quest_id, required_qty, submitted_qty, game_progress_qty,
                          status, manual_confirmed, conflict_flag, conflict_detail, last_source
                   FROM HA_UserObjectiveProgress WHERE profile_id=?""",
                (pid,),
            ).fetchall()
        }

        result = {}
        for i in self.db.execute("SELECT id, ko, en, quests FROM items WHERE active=1").fetchall():
            for tag in json.loads(i["quests"] or "[]"):
                parsed = parse_quest_tag(tag)
                if parsed is None:
                    continue
                qid, cadence, giver, _title_s, qty = parsed
                pinfo = progress.get(qid)
                default_st = "reference_candidate" if cadence == "메인" else "excluded"
                st = pinfo["status"] if pinfo else default_st
                q = result.setdefault(
                    qid,
                    {
                        "key": qid,
                        "cadence": cadence,
                        "giver": giver,
                        "state": st,
                        "manual_confirmed": bool(pinfo["manual_confirmed"]) if pinfo else False,
                        "repeat_count": int(pinfo["repeat_count"]) if pinfo else 0,
                        "last_source": pinfo["last_source"] if pinfo else "catalog",
                        "conflict_note": pinfo["conflict_note"] if pinfo else "",
                        "requirements": {},
                    },
                )
                oid = f"cat:{qid}:{i['id']}"
                op = obj_prog.get(oid)
                prev = q["requirements"].get(i["id"])
                merged_qty = (
                    qty
                    if prev is None
                    else (
                        max(prev["qty"], qty)
                        if prev["qty"] is not None and qty is not None
                        else None
                    )
                )
                eff_qty = op["required_qty"] if (op and op["required_qty"] is not None) else merged_qty
                q["requirements"][i["id"]] = {
                    "id": i["id"],
                    "objective_id": oid,
                    "ko": i["ko"],
                    "en": i["en"],
                    "qty": eff_qty,
                    "submitted_qty": int(op["submitted_qty"] or 0) if op else 0,
                    "game_progress_qty": op["game_progress_qty"] if op else None,
                    "status": op["status"] if op else st,
                    "conflict_flag": bool(op["conflict_flag"]) if op else False,
                    "conflict_detail": op["conflict_detail"] if op else "",
                    "condition_type": "collect",
                }

        # Preserve any unmapped / custom quest rows that exist in HA_UserQuestProgress for this profile
        for qid, pinfo in progress.items():
            if qid not in result:
                result[qid] = {
                    "key": qid,
                    "cadence": "미분류",
                    "giver": "",
                    "state": pinfo["status"],
                    "manual_confirmed": bool(pinfo["manual_confirmed"]),
                    "repeat_count": int(pinfo["repeat_count"]),
                    "last_source": pinfo["last_source"],
                    "conflict_note": pinfo["conflict_note"],
                    "requirements": {},
                }

        self._cache = result
        self._cache_key = key_sig
        return result

    def set_state(
        self,
        key: str,
        state: str,
        *,
        manual_confirmed: bool = True,
        source: str = "manual",
        evidence: str = "",
        batch_id: str | None = None,
        allow_unknown_quest: bool = False,
    ) -> str:
        """Update quest status for the active profile with change-log entry for undo."""
        norm_state = normalize_quest_status(state)
        if not allow_unknown_quest and key not in self.journal():
            raise ValueError("퀘스트 또는 상태 오류")
        pid = self._pid()
        batch = batch_id or uuid.uuid4().hex
        before_row = self.db.execute(
            """SELECT status, manual_confirmed, repeat_count, last_source, conflict_note
               FROM HA_UserQuestProgress WHERE profile_id=? AND quest_id=?""",
            (pid, key),
        ).fetchone()
        before_json = json.dumps(dict(before_row), ensure_ascii=False) if before_row else None
        completed_at = "CURRENT_TIMESTAMP" if norm_state == "completed" else None

        with self.db:
            self.db.execute(
                f"""INSERT INTO HA_UserQuestProgress(
                    profile_id, quest_id, status, manual_confirmed, last_source,
                    completed_at, updated_at
                ) VALUES(?, ?, ?, ?, ?, {completed_at or 'NULL'}, CURRENT_TIMESTAMP)
                ON CONFLICT(profile_id, quest_id) DO UPDATE SET
                    status=excluded.status,
                    manual_confirmed=excluded.manual_confirmed,
                    last_source=excluded.last_source,
                    completed_at=CASE WHEN excluded.status='completed' THEN CURRENT_TIMESTAMP ELSE completed_at END,
                    updated_at=CURRENT_TIMESTAMP""",
                (pid, key, norm_state, int(bool(manual_confirmed)), source),
            )
            after_row = self.db.execute(
                """SELECT status, manual_confirmed, repeat_count, last_source, conflict_note
                   FROM HA_UserQuestProgress WHERE profile_id=? AND quest_id=?""",
                (pid, key),
            ).fetchone()
            self.db.execute(
                """INSERT INTO HA_QuestChangeLog(
                    batch_id, profile_id, entity_type, entity_id, before_json, after_json, evidence, source
                ) VALUES(?, ?, 'quest', ?, ?, ?, ?, ?)""",
                (
                    batch,
                    pid,
                    key,
                    before_json,
                    json.dumps(dict(after_row), ensure_ascii=False) if after_row else None,
                    evidence,
                    source,
                ),
            )
            # Mirror legacy quest_state for legacy profile backward compatibility
            if self.s.profiles.active().is_legacy and norm_state in ("in_progress", "pinned", "completed", "excluded"):
                legacy_val = {
                    "in_progress": "tracking",
                    "pinned": "tracking",
                    "completed": "completed",
                    "excluded": "ignored",
                }[norm_state]
                self.db.execute("INSERT OR REPLACE INTO quest_state VALUES(?, ?)", (key, legacy_val))
        self.s.invalidate_caches()
        return batch

    def set_objective_progress(
        self,
        quest_id: str,
        objective_id: str,
        *,
        item_id: str | None = None,
        required_qty: int | None = None,
        submitted_qty: int | None = None,
        game_progress_qty: int | None = None,
        status: str = "in_progress",
        condition_type: str = "collect",
        consumable: bool = True,
        manual_confirmed: bool = True,
        conflict_flag: bool = False,
        conflict_detail: str = "",
        source: str = "manual",
        evidence: str = "",
        batch_id: str | None = None,
    ) -> str:
        """Create/update per-objective quantities & state with full change logging."""
        norm_st = normalize_quest_status(status)
        if norm_st == "reference_candidate":
            norm_st = "in_progress"
        pid = self._pid()
        batch = batch_id or uuid.uuid4().hex
        before_row = self.db.execute(
            """SELECT quest_id, required_qty, submitted_qty, game_progress_qty, status,
                      manual_confirmed, conflict_flag, conflict_detail, last_source
               FROM HA_UserObjectiveProgress WHERE profile_id=? AND objective_id=?""",
            (pid, objective_id),
        ).fetchone()
        before_json = json.dumps(dict(before_row), ensure_ascii=False) if before_row else None

        with self.db:
            # Ensure objective definition exists in HA_QuestObjective
            exists = self.db.execute(
                "SELECT 1 FROM HA_QuestObjective WHERE objective_id=?", (objective_id,)
            ).fetchone()
            if not exists:
                self.db.execute(
                    """INSERT INTO HA_QuestObjective(
                        objective_id, quest_id, item_id, condition_type, required_qty,
                        consumable, repeat_cycle
                    ) VALUES(?, ?, ?, ?, ?, ?, 'main')""",
                    (objective_id, quest_id, item_id, condition_type, required_qty, int(bool(consumable))),
                )
            else:
                self.db.execute(
                    """UPDATE HA_QuestObjective
                       SET condition_type=?, consumable=?, updated_at=CURRENT_TIMESTAMP
                       WHERE objective_id=?""",
                    (condition_type, int(bool(consumable)), objective_id),
                )
            self.db.execute(
                """INSERT INTO HA_UserObjectiveProgress(
                    profile_id, objective_id, quest_id, required_qty, submitted_qty,
                    game_progress_qty, status, manual_confirmed, conflict_flag,
                    conflict_detail, last_source, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(profile_id, objective_id) DO UPDATE SET
                    required_qty=excluded.required_qty,
                    submitted_qty=excluded.submitted_qty,
                    game_progress_qty=excluded.game_progress_qty,
                    status=excluded.status,
                    manual_confirmed=excluded.manual_confirmed,
                    conflict_flag=excluded.conflict_flag,
                    conflict_detail=excluded.conflict_detail,
                    last_source=excluded.last_source,
                    updated_at=CURRENT_TIMESTAMP""",
                (
                    pid,
                    objective_id,
                    quest_id,
                    required_qty,
                    submitted_qty,
                    game_progress_qty,
                    norm_st,
                    int(bool(manual_confirmed)),
                    int(bool(conflict_flag)),
                    conflict_detail,
                    source,
                ),
            )
            after_row = self.db.execute(
                """SELECT quest_id, required_qty, submitted_qty, game_progress_qty, status,
                          manual_confirmed, conflict_flag, conflict_detail, last_source
                   FROM HA_UserObjectiveProgress WHERE profile_id=? AND objective_id=?""",
                (pid, objective_id),
            ).fetchone()
            self.db.execute(
                """INSERT INTO HA_QuestChangeLog(
                    batch_id, profile_id, entity_type, entity_id, before_json, after_json, evidence, source
                ) VALUES(?, ?, 'objective', ?, ?, ?, ?, ?)""",
                (
                    batch,
                    pid,
                    objective_id,
                    before_json,
                    json.dumps(dict(after_row), ensure_ascii=False) if after_row else None,
                    evidence,
                    source,
                ),
            )
        self.s.invalidate_caches()
        return batch

    def last_change_batch(self) -> list[dict]:
        pid = self._pid()
        row = self.db.execute(
            """SELECT batch_id FROM HA_QuestChangeLog
               WHERE profile_id=? AND reverted=0 ORDER BY change_id DESC LIMIT 1""",
            (pid,),
        ).fetchone()
        if not row:
            return []
        return [
            dict(r)
            for r in self.db.execute(
                """SELECT * FROM HA_QuestChangeLog
                   WHERE profile_id=? AND batch_id=? AND reverted=0 ORDER BY change_id DESC""",
                (pid, row["batch_id"]),
            ).fetchall()
        ]

    def undo_change_batch(self, batch_id: str | None = None) -> int:
        """Undo a previous quest/objective observation or edit batch safely."""
        pid = self._pid()
        if batch_id is None:
            rows = self.last_change_batch()
        else:
            rows = [
                dict(r)
                for r in self.db.execute(
                    """SELECT * FROM HA_QuestChangeLog
                       WHERE profile_id=? AND batch_id=? AND reverted=0 ORDER BY change_id DESC""",
                    (pid, batch_id),
                ).fetchall()
            ]
        if not rows:
            return 0
        target_batch = rows[0]["batch_id"]
        with self.db:
            for r in rows:
                before = json.loads(r["before_json"]) if r["before_json"] else None
                if r["entity_type"] == "quest":
                    if before is None:
                        self.db.execute(
                            "DELETE FROM HA_UserQuestProgress WHERE profile_id=? AND quest_id=?",
                            (pid, r["entity_id"]),
                        )
                    else:
                        self.db.execute(
                            """INSERT OR REPLACE INTO HA_UserQuestProgress(
                                profile_id, quest_id, status, manual_confirmed, repeat_count,
                                last_source, conflict_note, updated_at
                            ) VALUES(?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
                            (
                                pid,
                                r["entity_id"],
                                before["status"],
                                before["manual_confirmed"],
                                before.get("repeat_count", 0),
                                before.get("last_source", "undo"),
                                before.get("conflict_note", ""),
                            ),
                        )
                elif r["entity_type"] == "objective":
                    if before is None:
                        self.db.execute(
                            "DELETE FROM HA_UserObjectiveProgress WHERE profile_id=? AND objective_id=?",
                            (pid, r["entity_id"]),
                        )
                    else:
                        self.db.execute(
                            """INSERT OR REPLACE INTO HA_UserObjectiveProgress(
                                profile_id, objective_id, quest_id, required_qty, submitted_qty,
                                game_progress_qty, status, manual_confirmed, conflict_flag,
                                conflict_detail, last_source, updated_at
                            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
                            (
                                pid,
                                r["entity_id"],
                                before["quest_id"],
                                before["required_qty"],
                                before["submitted_qty"],
                                before["game_progress_qty"],
                                before["status"],
                                before["manual_confirmed"],
                                before["conflict_flag"],
                                before["conflict_detail"],
                                before["last_source"],
                            ),
                        )
            self.db.execute(
                "UPDATE HA_QuestChangeLog SET reverted=1 WHERE profile_id=? AND batch_id=?",
                (pid, target_batch),
            )
        self.s.invalidate_caches()
        return len(rows)

    def requirements(self, item_id):
        return [(q, r) for q in self.journal().values() if (r := q["requirements"].get(item_id)) is not None]

    def quest_target(self, item_id):
        """Return (active_required_sum, uncertain, all_refs) using the active character's progress."""
        refs = self.requirements(item_id)
        active = [(q, r) for q, r in refs if q["state"] in ACTIVE_QUEST_STATUSES]
        total = 0
        uncertain = False
        for _q, r in active:
            if r.get("conflict_flag") or r["qty"] is None:
                uncertain = True
            else:
                total += max(0, r["qty"] - r.get("submitted_qty", 0))
        return total, uncertain, refs

    def shopping_list(self):
        """Return needed items driven by the shared recommendation engine."""
        decisions = evaluate_all_needed(self.s)
        rows = []
        for d in decisions:
            item_row = self.db.execute("SELECT * FROM items WHERE id=?", (d.item_id,)).fetchone()
            if item_row is None:
                continue
            goal = d.required_total if d.has_active_quest else d.personal_target
            if d.has_active_quest and d.personal_target is not None and d.personal_target > 0:
                goal = max(goal or 0, d.personal_target)
            if not goal and not d.quest_uncertain:
                continue
            missing = (
                None
                if goal is None or d.total_known_qty is None or d.quest_uncertain
                else max(0, goal - d.total_known_qty)
            )
            safe_missing = (
                None
                if goal is None or d.extracted_qty is None or d.quest_uncertain
                else max(0, goal - d.extracted_qty)
            )
            reason = f"{d.badge} · {d.quest_reason or d.advice_detail}"
            rows.append((item_row, goal, d.stash_qty, d.bag_qty, missing, safe_missing, reason, d.quest_uncertain))
        return sorted(rows, key=lambda x: (x[4] == 0, x[4] is None, -(x[4] or 0), x[0]["ko"]))

    def sources(self, item_id):
        rows = [
            dict(r)
            for r in self.db.execute(
                "SELECT * FROM loot_sources WHERE item_id=? ORDER BY probability DESC, location,container",
                (item_id,),
            )
        ]
        i = self.db.execute("SELECT en FROM items WHERE id=? AND active=1", (item_id,)).fetchone()
        kb = {"Flour": "Flour Sack (밀가루 포대)", "Fresh Egg": "Chicken Coop (닭장)"}
        if (
            i
            and i["en"] in kb
            and self.db.execute("SELECT count(*) FROM items WHERE en=? AND active=1", (i["en"],)).fetchone()[0] == 1
        ):
            rows.append(
                dict(
                    item_id=item_id,
                    location="위치 미등록",
                    container=kb[i["en"]],
                    probability=None,
                    source="KB v1.0 LOOT-07",
                    version="Hotfix 2",
                )
            )
        return rows

    def import_sources(self, path):
        p = Path(path)
        if p.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("파일 크기 초과")
        obj = json.loads(p.read_text(encoding="utf-8-sig"))
        if not isinstance(obj, dict) or obj.get("schema_version") != 1 or not isinstance(obj.get("sources"), list):
            raise ValueError("sources JSON 형식 오류")

        def label(v):
            if not isinstance(v, str) or not v.strip() or len(v) > 300:
                raise ValueError("필수 문자열 오류")
            return v.strip()

        rows = []
        keys = set()
        for r in obj["sources"]:
            iid, loc, container, source, version = (
                label(r[k]) for k in ("item_id", "location", "container", "source", "version")
            )
            if not self.db.execute("SELECT 1 FROM items WHERE active=1 AND id=?", (iid,)).fetchone():
                raise ValueError("미등록 아이템 ID: " + iid)
            prob = r.get("probability")
            if prob is not None and (type(prob) not in (int, float) or not math.isfinite(prob) or not 0 <= prob <= 1):
                raise ValueError("확률은 0~1 또는 null")
            key = (iid, loc, container, source)
            if key in keys:
                raise ValueError("중복 파밍 데이터")
            keys.add(key)
            rows.append((iid, loc, container, prob, source, version))
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO loot_sources VALUES(?,?,?,?,?,?)", rows)
        return len(rows)


def loot_estimate(p, n):
    """Independent, constant probability of >=1 item per opening; not a game model."""
    if type(n) != int or n < 1 or n > 1000000 or not 0 <= p <= 1:
        raise ValueError("횟수/확률 오류")
    if p == 0:
        return 0.0, None, None
    if p == 1:
        return 1.0, 1.0, 1
    return -math.expm1(n * math.log1p(-p)), 1 / p, math.ceil(math.log(0.1) / math.log1p(-p))
