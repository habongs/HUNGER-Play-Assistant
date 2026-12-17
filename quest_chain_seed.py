"""Verified HUNGER story quest chains & prerequisite DAG loader (`games/hunger/data/quest_chains.json`).

Rights & data hygiene (AGENTS.md):
  - Factual progression order & title metadata cross-checked from public guides
    (checked 2026-12-16, EA 1.0-51930) and externalized into `games/hunger/data/quest_chains.json`
    so patch updates require zero Python code edits.
  - Seeded into `HA_QuestChain` and `HA_QuestPrerequisite` via Migration v5;
    never overwrites or deletes any personal `HA_UserQuestProgress` row.
"""

from __future__ import annotations

from collections import defaultdict, deque
import sqlite3
from typing import Iterable

from core.game_data_loader import load_game_json

_QC_DATA = load_game_json("hunger", "quest_chains.json")

VERIFIED_DATE: str = str(_QC_DATA["verified_date"])
GAME_BUILD: str = str(_QC_DATA["game_build"])
DEFAULT_SOURCE_URL: str = str(_QC_DATA["default_source_url"])
CHAIN_GROUP_LABELS: dict[str, str] = {str(k): str(v) for k, v in _QC_DATA["chain_group_labels"].items()}

_RAW_CHAINS: tuple[tuple[str, str, str, str, int, str, str, str, str, tuple[str, ...]], ...] = tuple(
    (
        str(c["chain_key"]),
        str(c["quest_id"]),
        str(c["giver"]),
        str(c["chain_group"]),
        int(c["chain_order"]),
        str(c["title_en"]),
        str(c["title_ko_patch"]),
        str(c["title_ko_companion"]),
        str(c["map_id"]),
        tuple(str(pk) for pk in c.get("prereq_keys", ())),
    )
    for c in _QC_DATA["raw_chains"]
)

SEED_QUEST_CHAINS: tuple[dict, ...] = tuple(
    {
        "chain_key": ck,
        "quest_id": qid,
        "giver": giver,
        "chain_group": grp,
        "chain_order": order,
        "title_en": en,
        "title_ko_patch": ko_p,
        "title_ko_companion": ko_c,
        "map_id": map_id,
        "source_url": DEFAULT_SOURCE_URL,
        "verified_date": VERIFIED_DATE,
        "game_build": GAME_BUILD,
        "verification_status": "cross_checked",
    }
    for ck, qid, giver, grp, order, en, ko_p, ko_c, map_id, _prereqs in _RAW_CHAINS
)

_CHAIN_KEY_TO_QID: dict[str, str] = {ck: qid for ck, qid, *_ in _RAW_CHAINS}

SEED_QUEST_PREREQUISITES: tuple[tuple[str, str, str], ...] = tuple(
    (qid, _CHAIN_KEY_TO_QID[pk], "strict_chain")
    for _ck, qid, *_rest, prereqs in _RAW_CHAINS
    for pk in prereqs
)

CHAIN_BY_QID: dict[str, dict] = {row["quest_id"]: row for row in SEED_QUEST_CHAINS}
CHAIN_GROUP_TOTALS: dict[str, int] = {}
for _row in SEED_QUEST_CHAINS:
    CHAIN_GROUP_TOTALS[_row["chain_group"]] = max(
        CHAIN_GROUP_TOTALS.get(_row["chain_group"], 0),
        int(_row["chain_order"]),
    )


def seed_quest_chains_db(db: sqlite3.Connection) -> tuple[int, int]:
    """Upsert reviewed quest chain catalog & prerequisite DAG into SQLite.

    Never touches personal tables (`HA_UserQuestProgress`, `HA_UserObjectiveProgress`, etc.).
    """
    chains_written = 0
    for row in SEED_QUEST_CHAINS:
        db.execute(
            """INSERT INTO HA_QuestChain(
                quest_id, chain_key, giver, chain_group, chain_order,
                title_en, title_ko_patch, title_ko_companion, map_id,
                source_url, verified_date, game_build, verification_status
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(quest_id) DO UPDATE SET
                chain_key=excluded.chain_key,
                giver=excluded.giver,
                chain_group=excluded.chain_group,
                chain_order=excluded.chain_order,
                title_en=excluded.title_en,
                title_ko_patch=excluded.title_ko_patch,
                title_ko_companion=excluded.title_ko_companion,
                map_id=excluded.map_id,
                source_url=excluded.source_url,
                verified_date=excluded.verified_date,
                game_build=excluded.game_build,
                verification_status=excluded.verification_status,
                updated_at=CURRENT_TIMESTAMP""",
            (
                row["quest_id"],
                row["chain_key"],
                row["giver"],
                row["chain_group"],
                row["chain_order"],
                row["title_en"],
                row["title_ko_patch"],
                row["title_ko_companion"],
                row["map_id"],
                row["source_url"],
                row["verified_date"],
                row["game_build"],
                row["verification_status"],
            ),
        )
        chains_written += 1

    edges_written = 0
    for qid, prereq_qid, rel_type in SEED_QUEST_PREREQUISITES:
        db.execute(
            """INSERT INTO HA_QuestPrerequisite(quest_id, prereq_quest_id, relation_type, verified_date)
               VALUES(?, ?, ?, ?)
               ON CONFLICT(quest_id, prereq_quest_id) DO UPDATE SET
                   relation_type=excluded.relation_type,
                   verified_date=excluded.verified_date""",
            (qid, prereq_qid, rel_type, VERIFIED_DATE),
        )
        edges_written += 1
    return chains_written, edges_written


def _has_chain_tables(db: sqlite3.Connection) -> bool:
    row = db.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN ('HA_QuestChain','HA_QuestPrerequisite')"
    ).fetchone()
    return bool(row and int(row[0]) == 2)


def load_quest_prereq_graph_db(db: sqlite3.Connection) -> dict[str, tuple[str, ...]]:
    """Return `quest_id -> tuple(prereq_quest_id, ...)` from SQLite (falls back to seed)."""
    edges: dict[str, list[str]] = defaultdict(list)
    if _has_chain_tables(db):
        for r in db.execute(
            "SELECT quest_id, prereq_quest_id FROM HA_QuestPrerequisite WHERE relation_type='strict_chain'"
        ).fetchall():
            edges[str(r[0])].append(str(r[1]))
    if not edges:
        for qid, prereq_qid, rel in SEED_QUEST_PREREQUISITES:
            if rel == "strict_chain":
                edges[qid].append(prereq_qid)
    return {k: tuple(v) for k, v in edges.items()}


def load_quest_chain_meta_db(db: sqlite3.Connection) -> dict[str, dict]:
    """Return `quest_id -> chain metadata dict` including `chain_total` and `prereq_ids`."""
    meta: dict[str, dict] = {}
    totals: dict[str, int] = defaultdict(int)
    if _has_chain_tables(db):
        rows = db.execute(
            """SELECT quest_id, chain_key, giver, chain_group, chain_order,
                      title_en, title_ko_patch, title_ko_companion, map_id,
                      source_url, verified_date, game_build, verification_status
               FROM HA_QuestChain"""
        ).fetchall()
        for r in rows:
            grp = str(r[3])
            order = int(r[4])
            totals[grp] = max(totals[grp], order)
            meta[str(r[0])] = {
                "quest_id": str(r[0]),
                "chain_key": str(r[1]),
                "giver": str(r[2]),
                "chain_group": grp,
                "chain_group_label": CHAIN_GROUP_LABELS.get(grp, grp),
                "chain_order": order,
                "title_en": str(r[5]),
                "title_ko_patch": str(r[6]),
                "title_ko_companion": str(r[7]),
                "map_id": str(r[8]),
                "source_url": str(r[9]),
                "verified_date": str(r[10]),
                "game_build": str(r[11]),
                "verification_status": str(r[12]),
            }
    if not meta:
        for row in SEED_QUEST_CHAINS:
            grp = row["chain_group"]
            totals[grp] = max(totals[grp], int(row["chain_order"]))
            meta[row["quest_id"]] = {
                **row,
                "chain_group_label": CHAIN_GROUP_LABELS.get(grp, grp),
            }
    graph = load_quest_prereq_graph_db(db)
    for qid, info in meta.items():
        info["chain_total"] = totals.get(info["chain_group"], info["chain_order"])
        info["prereq_ids"] = graph.get(qid, ())
    return meta


def get_strict_ancestors(
    graph: dict[str, tuple[str, ...]],
    quest_ids: Iterable[str],
) -> set[str]:
    """Return all strict prerequisite ancestor `quest_id`s of `quest_ids`."""
    visited: set[str] = set()
    queue: deque[str] = deque()
    for qid in quest_ids:
        for prereq in graph.get(qid, ()):
            if prereq not in visited:
                visited.add(prereq)
                queue.append(prereq)
    while queue:
        cur = queue.popleft()
        for prereq in graph.get(cur, ()):
            if prereq not in visited:
                visited.add(prereq)
                queue.append(prereq)
    return visited


def infer_passed_prerequisites_db(
    db: sqlite3.Connection,
    profile_id: int,
    *,
    extra_active_qids: Iterable[str] = (),
) -> set[str]:
    """Return strict prerequisite `quest_id`s provably already passed for `profile_id`."""
    active_statuses = {"in_progress", "pinned", "satisfied", "ready_to_turn_in"}
    evidence_statuses = active_statuses | {"completed"}
    manual_active: set[str] = set()
    downstream_evidence: set[str] = set(extra_active_qids)
    for r in db.execute(
        "SELECT quest_id, status, manual_confirmed FROM HA_UserQuestProgress WHERE profile_id=?",
        (profile_id,),
    ).fetchall():
        qid = str(r[0])
        st = str(r[1])
        man = bool(r[2])
        if st in active_statuses and man:
            manual_active.add(qid)
        if st in evidence_statuses:
            downstream_evidence.add(qid)
    if not downstream_evidence:
        return set()
    graph = load_quest_prereq_graph_db(db)
    ancestors = get_strict_ancestors(graph, downstream_evidence)
    return ancestors - manual_active
