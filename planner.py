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
_QUEST_KEY_PREFIX_RE = re.compile(r"^\[(메인|탐험|일간|주간|월간)\]\s*(?:([^·]+?)\s*·\s*)?(.+)$")

# Backward-compatible status aliases from v0.2–v0.6.1
_LEGACY_STATE_MAP = {
    "tracking": "in_progress",
    "completed": "completed",
    "ignored": "excluded",
}

UNSET = object()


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
                    "manual_confirmed": bool(op["manual_confirmed"]) if op else False,
                    "conflict_flag": bool(op["conflict_flag"]) if op else False,
                    "conflict_detail": op["conflict_detail"] if op else "",
                    "condition_type": "collect",
                }

        # Preserve any unmapped / exploration / daily quest rows that exist in HA_UserQuestProgress for this profile
        pin_cadence_map: dict[str, tuple[str, str]] = {}
        pin_bare_map: dict[str, tuple[str, str]] = {}
        try:
            from locres import norm as _norm_q
            from quest_chain_seed import CHAIN_BY_QID
            from quest_map_guide import QUEST_MAP_PINS

            chain_bare = {
                _norm_q(c.get("title_ko_patch") or "").replace(" ", "")
                for c in CHAIN_BY_QID.values()
            } | {
                _norm_q(c.get("title_ko_companion") or "").replace(" ", "")
                for c in CHAIN_BY_QID.values()
            }
            for pin in QUEST_MAP_PINS:
                if pin.quest_id not in CHAIN_BY_QID and pin.cadence in ("일간", "주간", "월간"):
                    pin_cadence_map.setdefault(pin.quest_id, (pin.cadence, pin.giver))
                    for lbl in (pin.title_ko, *pin.aliases):
                        nb = _norm_q(lbl.split("(", 1)[0]).replace(" ", "")
                        if nb and nb not in chain_bare:
                            pin_bare_map.setdefault(nb, (pin.cadence, pin.giver))
        except Exception:
            pass

        for qid, pinfo in progress.items():
            if qid not in result:
                m_pref = _QUEST_KEY_PREFIX_RE.match(str(qid).strip())
                cad_parsed = m_pref.group(1) if m_pref else "미분류"
                giver_parsed = (m_pref.group(2) or "").strip() if m_pref else ""
                bare_title = (m_pref.group(3) or "").strip() if m_pref else ""
                if cad_parsed == "탐험":
                    meta_pin = pin_cadence_map.get(qid)
                    if meta_pin is None and bare_title:
                        from locres import norm as _norm_q2

                        meta_pin = pin_bare_map.get(_norm_q2(bare_title).replace(" ", ""))
                    if meta_pin is not None:
                        cad_parsed = meta_pin[0]
                        if not giver_parsed and meta_pin[1]:
                            giver_parsed = meta_pin[1]
                result[qid] = {
                    "key": qid,
                    "cadence": cad_parsed,
                    "giver": giver_parsed,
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

    def _write_quest_state_in_tx(
        self,
        key: str,
        norm_state: str,
        *,
        manual_confirmed: bool,
        source: str,
        evidence: str,
        batch: str,
    ) -> None:
        pid = self._pid()
        before_row = self.db.execute(
            """SELECT status, manual_confirmed, repeat_count, last_source, conflict_note
               FROM HA_UserQuestProgress WHERE profile_id=? AND quest_id=?""",
            (pid, key),
        ).fetchone()
        before_json = json.dumps(dict(before_row), ensure_ascii=False) if before_row else None
        completed_expr = "CURRENT_TIMESTAMP" if norm_state == "completed" else "NULL"

        self.db.execute(
            f"""INSERT INTO HA_UserQuestProgress(
                profile_id, quest_id, status, manual_confirmed, last_source,
                completed_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, {completed_expr}, CURRENT_TIMESTAMP)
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
        # Mirror legacy quest_state ONLY for legacy profile
        if self.s.profiles.active().is_legacy:
            if norm_state in ("in_progress", "pinned", "completed", "excluded"):
                legacy_val = {
                    "in_progress": "tracking",
                    "pinned": "tracking",
                    "completed": "completed",
                    "excluded": "ignored",
                }[norm_state]
                self.db.execute("INSERT OR REPLACE INTO quest_state VALUES(?, ?)", (key, legacy_val))
            elif norm_state == "reference_candidate":
                self.db.execute("DELETE FROM quest_state WHERE qkey=?", (key,))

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
        in_tx: bool = False,
    ) -> str:
        """Update quest status for the active profile with change-log entry for undo."""
        norm_state = normalize_quest_status(state)
        if not allow_unknown_quest and key not in self.journal():
            raise ValueError("퀘스트 또는 상태 오류")
        batch = batch_id or uuid.uuid4().hex
        if in_tx:
            self._write_quest_state_in_tx(
                key, norm_state, manual_confirmed=manual_confirmed,
                source=source, evidence=evidence, batch=batch,
            )
            return batch
        with self.db:
            self._write_quest_state_in_tx(
                key, norm_state, manual_confirmed=manual_confirmed,
                source=source, evidence=evidence, batch=batch,
            )
        self.s.invalidate_caches()
        return batch

    def _write_objective_progress_in_tx(
        self,
        quest_id: str,
        objective_id: str,
        *,
        item_id: str | None,
        required_qty,
        submitted_qty,
        game_progress_qty,
        status,
        condition_type: str,
        consumable: bool,
        manual_confirmed,
        conflict_flag: bool,
        conflict_detail: str,
        source: str,
        evidence: str,
        batch: str,
    ) -> None:
        pid = self._pid()
        before_row = self.db.execute(
            """SELECT quest_id, required_qty, submitted_qty, game_progress_qty, status,
                      manual_confirmed, conflict_flag, conflict_detail, last_source
               FROM HA_UserObjectiveProgress WHERE profile_id=? AND objective_id=?""",
            (pid, objective_id),
        ).fetchone()
        before_json = json.dumps(dict(before_row), ensure_ascii=False) if before_row else None

        # Preserve any field not explicitly provided by the caller (prevents OCR clobbering!)
        eff_req = (before_row["required_qty"] if before_row else None) if required_qty is UNSET else required_qty
        eff_sub = (before_row["submitted_qty"] if before_row else 0) if submitted_qty is UNSET else submitted_qty
        eff_prog = (before_row["game_progress_qty"] if before_row else None) if game_progress_qty is UNSET else game_progress_qty
        if status is UNSET:
            eff_st = before_row["status"] if before_row else "in_progress"
        else:
            eff_st = normalize_quest_status(status)
            if eff_st == "reference_candidate":
                eff_st = "in_progress"
        eff_manual = (
            bool(before_row["manual_confirmed"]) if before_row else False
        ) if manual_confirmed is UNSET else bool(manual_confirmed)

        exists = self.db.execute(
            "SELECT 1 FROM HA_QuestObjective WHERE objective_id=?", (objective_id,)
        ).fetchone()
        if not exists:
            self.db.execute(
                """INSERT INTO HA_QuestObjective(
                    objective_id, quest_id, item_id, condition_type, required_qty,
                    consumable, repeat_cycle
                ) VALUES(?, ?, ?, ?, ?, ?, 'main')""",
                (objective_id, quest_id, item_id, condition_type, eff_req, int(bool(consumable))),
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
                eff_req,
                eff_sub,
                eff_prog,
                eff_st,
                int(eff_manual),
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

    def set_objective_progress(
        self,
        quest_id: str,
        objective_id: str,
        *,
        item_id: str | None = None,
        required_qty=UNSET,
        submitted_qty=UNSET,
        game_progress_qty=UNSET,
        status=UNSET,
        condition_type: str = "collect",
        consumable: bool = True,
        manual_confirmed=UNSET,
        conflict_flag: bool = False,
        conflict_detail: str = "",
        source: str = "manual",
        evidence: str = "",
        batch_id: str | None = None,
        in_tx: bool = False,
    ) -> str:
        """Create/update per-objective quantities & state, preserving unprovided fields."""
        batch = batch_id or uuid.uuid4().hex
        if in_tx:
            self._write_objective_progress_in_tx(
                quest_id, objective_id, item_id=item_id,
                required_qty=required_qty, submitted_qty=submitted_qty,
                game_progress_qty=game_progress_qty, status=status,
                condition_type=condition_type, consumable=consumable,
                manual_confirmed=manual_confirmed, conflict_flag=conflict_flag,
                conflict_detail=conflict_detail, source=source, evidence=evidence, batch=batch,
            )
            return batch
        with self.db:
            self._write_objective_progress_in_tx(
                quest_id, objective_id, item_id=item_id,
                required_qty=required_qty, submitted_qty=submitted_qty,
                game_progress_qty=game_progress_qty, status=status,
                condition_type=condition_type, consumable=consumable,
                manual_confirmed=manual_confirmed, conflict_flag=conflict_flag,
                conflict_detail=conflict_detail, source=source, evidence=evidence, batch=batch,
            )
        self.s.invalidate_caches()
        return batch

    def resolve_objective_manual(
        self,
        quest_id: str,
        objective_id: str,
        *,
        item_id: str | None,
        required_qty: int | None,
        submitted_qty: int = 0,
        game_progress_qty: int | None = None,
        clear_conflict: bool = True,
    ) -> str:
        """Explicit user correction for an objective's quantities & conflict resolution."""
        if required_qty is not None and (type(required_qty) is not int or not 0 <= required_qty <= 1_000_000):
            raise ValueError("요구 수량은 0~1,000,000 사이의 정수로 입력하세요.")
        if type(submitted_qty) is not int or not 0 <= submitted_qty <= 1_000_000:
            raise ValueError("제출 수량은 0~1,000,000 사이의 정수로 입력하세요.")
        if game_progress_qty is not None and (type(game_progress_qty) is not int or not 0 <= game_progress_qty <= 1_000_000):
            raise ValueError("게임 진행도는 0~1,000,000 사이의 정수로 입력하세요.")
        return self.set_objective_progress(
            quest_id,
            objective_id,
            item_id=item_id,
            required_qty=required_qty,
            submitted_qty=submitted_qty,
            game_progress_qty=game_progress_qty,
            manual_confirmed=True,
            conflict_flag=not clear_conflict,
            conflict_detail="" if clear_conflict else "사용자 검토 대기",
            source="manual",
            evidence="사용자 목표 수량 교정 및 충돌 해제" if clear_conflict else "사용자 목표 수량 교정",
        )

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
        is_legacy = self.s.profiles.active().is_legacy
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for r in rows:
                before = json.loads(r["before_json"]) if r["before_json"] else None
                if r["entity_type"] == "quest":
                    if before is None:
                        self.db.execute(
                            "DELETE FROM HA_UserQuestProgress WHERE profile_id=? AND quest_id=?",
                            (pid, r["entity_id"]),
                        )
                        if is_legacy:
                            self.db.execute("DELETE FROM quest_state WHERE qkey=?", (r["entity_id"],))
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
                        if is_legacy:
                            prev_st = before["status"]
                            if prev_st in ("in_progress", "pinned", "completed", "excluded"):
                                legacy_val = {
                                    "in_progress": "tracking",
                                    "pinned": "tracking",
                                    "completed": "completed",
                                    "excluded": "ignored",
                                }[prev_st]
                                self.db.execute(
                                    "INSERT OR REPLACE INTO quest_state VALUES(?, ?)",
                                    (r["entity_id"], legacy_val),
                                )
                            else:
                                self.db.execute("DELETE FROM quest_state WHERE qkey=?", (r["entity_id"],))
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

    def reset_repeatable_quests(
        self,
        *,
        cadences: tuple[str, ...] = ("일간",),
        include_completed: bool = False,
        quest_keys: list[str] | None = None,
        source: str = "daily_reset",
    ) -> dict:
        """Reset expired/unfinished daily/weekly/monthly (or explicitly chosen) quests cleanly.

        Clears `manual_confirmed` (`0`) and objective progress (`submitted_qty=0`) in a single
        logged batch so future `F5` OCR scans can freely re-activate the quest when it rotates
        back in-game, and 1-click Undo (`undo_change_batch`) can restore the pre-reset state.
        """
        pid = self._pid()
        allowed_cadences = {"일간", "주간", "월간"}
        clean_cadences = tuple(dict.fromkeys(c for c in cadences if c in allowed_cadences))
        explicit_keys = [str(k).strip() for k in (quest_keys or []) if str(k).strip()]
        if not explicit_keys and not clean_cadences:
            raise ValueError("초기화할 반복 퀘스트 주기(일간/주간/월간) 또는 quest_keys가 필요합니다.")

        journal_map = self.journal()
        target_states = {"in_progress", "pinned", "completed"} if include_completed else {"in_progress", "pinned"}
        candidates: list[tuple[str, dict]] = []
        if explicit_keys:
            for qk in explicit_keys:
                qinfo = journal_map.get(qk)
                if qinfo is None:
                    raise ValueError(f"존재하지 않는 퀘스트입니다: {qk}")
                candidates.append((qk, qinfo))
        else:
            for qk, qinfo in journal_map.items():
                cad = str(qinfo.get("cadence") or "")
                matches_cad = (cad in clean_cadences) or any(str(qk).startswith(f"[{c}]") for c in clean_cadences)
                if not matches_cad:
                    continue
                has_dirty_obj = any(
                    int(r.get("submitted_qty") or 0) > 0 or bool(r.get("conflict_flag"))
                    for r in (qinfo.get("requirements") or {}).values()
                )
                if qinfo.get("state") in target_states or (include_completed and bool(qinfo.get("manual_confirmed"))) or has_dirty_obj:
                    candidates.append((qk, qinfo))

        if not candidates:
            return {"ok": True, "reset_count": 0, "quest_keys": [], "batch_id": None}

        batch = uuid.uuid4().hex
        reset_keys: list[str] = []
        with self.db:
            for qk, qinfo in candidates:
                cad = str(qinfo.get("cadence") or "")
                reset_state = "reference_candidate" if cad == "메인" else "excluded"
                self._write_quest_state_in_tx(
                    qk,
                    reset_state,
                    manual_confirmed=False,
                    source=source,
                    evidence="만료·미완료 퀘스트 리셋 (다음 F5 스캔 시 자동 재인식 가능)",
                    batch=batch,
                )
                obj_rows = self.db.execute(
                    """SELECT objective_id, required_qty
                       FROM HA_UserObjectiveProgress
                       WHERE profile_id=? AND quest_id=?""",
                    (pid, qk),
                ).fetchall()
                seen_oids: set[str] = set()
                for orow in obj_rows:
                    oid = str(orow["objective_id"])
                    seen_oids.add(oid)
                    self._write_objective_progress_in_tx(
                        qk,
                        oid,
                        item_id=None,
                        required_qty=orow["required_qty"],
                        submitted_qty=0,
                        game_progress_qty=None,
                        status="excluded" if reset_state == "excluded" else "in_progress",
                        condition_type="collect",
                        consumable=True,
                        manual_confirmed=False,
                        conflict_flag=False,
                        conflict_detail="",
                        source=source,
                        evidence="퀘스트 리셋에 따른 목표 진행도 초기화",
                        batch=batch,
                    )
                for iid, req in (qinfo.get("requirements") or {}).items():
                    oid = str(req.get("objective_id") or f"cat:{qk}:{iid}")
                    if oid in seen_oids:
                        continue
                    if int(req.get("submitted_qty") or 0) > 0 or bool(req.get("conflict_flag")) or bool(req.get("manual_confirmed")):
                        self._write_objective_progress_in_tx(
                            qk,
                            oid,
                            item_id=iid,
                            required_qty=req.get("qty"),
                            submitted_qty=0,
                            game_progress_qty=None,
                            status="excluded" if reset_state == "excluded" else "in_progress",
                            condition_type="collect",
                            consumable=True,
                            manual_confirmed=False,
                            conflict_flag=False,
                            conflict_detail="",
                            source=source,
                            evidence="퀘스트 리셋에 따른 목표 진행도 초기화",
                            batch=batch,
                        )
                reset_keys.append(qk)
        self.s.invalidate_caches()
        return {
            "ok": True,
            "reset_count": len(reset_keys),
            "quest_keys": reset_keys,
            "batch_id": batch,
        }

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
