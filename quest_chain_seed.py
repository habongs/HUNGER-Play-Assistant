"""Verified HUNGER story quest chains & prerequisite DAG seed (48 story quests, 5 NPCs).

Rights & data hygiene (AGENTS.md):
  - Factual progression order & title metadata cross-checked from public guides
    (HUNGER Companion, Space4Games, MetaForge, Mobalytics, eGamersWorld, HungerGuide;
    checked 2026-12-16, EA 1.0-51930).
  - Zero copied proprietary prose, zero scraped images, zero private API calls.
  - Seeded into `HA_QuestChain` and `HA_QuestPrerequisite` via Migration v5;
    never overwrites or deletes any personal `HA_UserQuestProgress` row.
"""

from __future__ import annotations

from collections import defaultdict, deque
import sqlite3
from typing import Iterable

VERIFIED_DATE = "2026-12-16"
GAME_BUILD = "EA 1.0-51930"
DEFAULT_SOURCE_URL = "https://hunger-companion.com/ko/quests"

CHAIN_GROUP_LABELS: dict[str, str] = {
    "eloise_main": "엘루아즈 메인",
    "louis_main": "루이 메인",
    "piro_main": "피로 메인",
    "reynauld_main": "레이노 메인",
    "sweet_main": "스위트 씨 메인",
    "sweet_side": "스위트 씨 사이드",
}


# 48 story quests (Eloise 10, Louis 10, Piro 9, Reynauld 9, Mr. Sweet 9 + 1 side)
# Fields:
#   chain_key, quest_id, giver, chain_group, chain_order,
#   title_en, title_ko_patch, title_ko_companion, map_id, prereq_keys
_RAW_CHAINS: tuple[tuple[str, str, str, str, int, str, str, str, str, tuple[str, ...]], ...] = (
    # ==================== 1. ELOISE (10) ====================
    (
        "eloise:a_warm_welcome",
        "[탐험] 엘루아즈 · 따뜻한 환영",
        "엘루아즈",
        "eloise_main",
        1,
        "A Warm Welcome",
        "따뜻한 환영",
        "따뜻한 환영",
        "chateau",
        (),
    ),
    (
        "eloise:making_dough",
        "[메인] 엘루아즈 · 반죽 만들기",
        "엘루아즈",
        "eloise_main",
        2,
        "Making Dough",
        "반죽 만들기",
        "반죽 만들기",
        "sarlat_farm",
        ("eloise:a_warm_welcome",),
    ),
    (
        "eloise:the_gavroche_family",
        "[탐험] 엘루아즈 · 가브로슈 가족",
        "엘루아즈",
        "eloise_main",
        3,
        "The Gavroche Family",
        "가브로슈 가족",
        "가브로슈 가족",
        "jacques_bridge",
        ("eloise:making_dough",),
    ),
    (
        "eloise:last_embers",
        "[메인] 엘루아즈 · 마지막 불씨",
        "엘루아즈",
        "eloise_main",
        4,
        "Last Embers",
        "마지막 불씨",
        "마지막 불씨",
        "jacques_bridge",
        ("eloise:the_gavroche_family",),
    ),
    (
        "eloise:mapping_the_front",
        "[탐험] 엘루아즈 · 전선 지도 그리기",
        "엘루아즈",
        "eloise_main",
        5,
        "Mapping The Front",
        "전선 지도 그리기",
        "전선 지도 작성",
        "sarlat_farm",
        ("eloise:last_embers",),
    ),
    (
        "eloise:bare_necessities",
        "[메인] 엘루아즈 · 최소한의 생필품",
        "엘루아즈",
        "eloise_main",
        6,
        "Bare Necessities",
        "꼭 필요한 것들",
        "최소한의 생필품",
        "jacques_bridge",
        ("eloise:mapping_the_front",),
    ),
    (
        "eloise:ink_in_the_ashes",
        "[탐험] 엘루아즈 · 잿더미 속의 잉크",
        "엘루아즈",
        "eloise_main",
        7,
        "Ink In The Ashes",
        "잿더미 속의 잉크",
        "잿더미 속의 잉크",
        "chateau",
        ("eloise:bare_necessities",),
    ),
    (
        "eloise:pushing_back_the_shadows",
        "[메인] 엘루아즈 · 그림자를 밀어내며",
        "엘루아즈",
        "eloise_main",
        8,
        "Pushing Back The Shadows",
        "어둠 밀어내기",
        "그림자를 밀어내며",
        "sarlat_farm",
        ("eloise:ink_in_the_ashes",),
    ),
    (
        "eloise:down_from_mount_sinai",
        "[메인] 엘루아즈 · 시나이산에서 내려와",
        "엘루아즈",
        "eloise_main",
        9,
        "Down From Mount Sinai",
        "시나이산에서 내려와",
        "시나이산에서 내려와",
        "multi",
        ("eloise:pushing_back_the_shadows",),
    ),
    (
        "eloise:crossing_the_threshold",
        "[탐험] 엘루아즈 · 문턱을 넘어",
        "엘루아즈",
        "eloise_main",
        10,
        "Crossing The Threshold",
        "문턱을 넘어",
        "문턱을 넘어",
        "jacques_bridge",
        ("eloise:down_from_mount_sinai",),
    ),

    # ==================== 2. LOUIS (10) ====================
    (
        "louis:still_alive",
        "[탐험] 루이 · 아직 살아 있다",
        "루이",
        "louis_main",
        1,
        "Still Alive",
        "아직 살아 있다",
        "아직 살아 있다",
        "multi",
        ("eloise:a_warm_welcome",),
    ),
    (
        "louis:gardons_gambit",
        "[메인] 루이 · 가르동의 승부수",
        "루이",
        "louis_main",
        2,
        "Gardon's Gambit",
        "가르동의 책략",
        "가르동의 승부수",
        "jacques_bridge",
        ("louis:still_alive",),
    ),
    (
        "louis:a_friend_in_need",
        "[탐험] 루이 · 곤경에 처한 친구",
        "루이",
        "louis_main",
        3,
        "A Friend In Need",
        "곤경에 처한 친구",
        "곤경에 처한 친구",
        "chateau",
        ("louis:gardons_gambit",),
    ),
    (
        "louis:a_gift_for_the_giver",
        "[메인] 루이 · 베푸는 이를 위한 선물",
        "루이",
        "louis_main",
        4,
        "A Gift For The Giver",
        "베푸는 이를 위한 선물",
        "베푸는 이를 위한 선물",
        "sarlat_farm",
        ("louis:a_friend_in_need",),
    ),
    (
        "louis:childs_play",
        "[메인] 루이 · 아이 장난",
        "루이",
        "louis_main",
        5,
        "Child's Play",
        "애들 장난",
        "식은 죽 먹기",
        "multi",
        ("louis:a_gift_for_the_giver",),
    ),
    (
        "louis:returning_home",
        "[메인] 루이 · 집으로 돌아가기",
        "루이",
        "louis_main",
        6,
        "Returning Home",
        "집으로 돌아가기",
        "집으로 돌아가기",
        "sarlat_farm",
        ("louis:childs_play",),
    ),
    (
        "louis:sleeping_eye_mill",
        "[메인] 루이 · 잠든 눈 제분소",
        "루이",
        "louis_main",
        7,
        "Sleeping Eye Mill",
        "잠든 눈 방앗간",
        "잠든 눈 제분소",
        "jacques_bridge",
        ("louis:returning_home",),
    ),
    (
        "louis:a_sombre_revelation",
        "[메인] 루이 · 음울한 진실",
        "루이",
        "louis_main",
        8,
        "A Sombre Revelation",
        "암울한 진실",
        "음울한 진실",
        "sombre_forest",
        ("louis:sleeping_eye_mill",),
    ),
    (
        "louis:the_black_swordsman",
        "[탐험] 루이 · 검은 검객",
        "루이",
        "louis_main",
        9,
        "The Black Swordsman",
        "검은 검객",
        "검은 검객",
        "chateau",
        ("louis:a_sombre_revelation",),
    ),
    (
        "louis:the_last_prisoner",
        "[메인] 루이 · 마지막 포로",
        "루이",
        "louis_main",
        10,
        "The Last Prisoner",
        "마지막 포로",
        "마지막 포로",
        "jacques_bridge",
        ("louis:the_black_swordsman",),
    ),

    # ==================== 3. PIRO (9) ====================
    (
        "piro:remains_of_the_day",
        "[탐험] 피로 · 남아 있는 나날",
        "피로",
        "piro_main",
        1,
        "Remains Of The Day",
        "남아 있는 나날",
        "남아 있는 나날",
        "jacques_bridge",
        ("eloise:a_warm_welcome",),
    ),
    (
        "piro:seeing_clearly",
        "[메인] 피로 · 선명한 시야",
        "피로",
        "piro_main",
        2,
        "Seeing Clearly",
        "또렷하게 보기",
        "선명한 시야",
        "jacques_bridge",
        ("piro:remains_of_the_day",),
    ),
    (
        "piro:under_the_skin",
        "[메인] 피로 · 피부 아래",
        "피로",
        "piro_main",
        3,
        "Under The Skin",
        "피부 아래",
        "피부 아래",
        "jacques_bridge",
        ("piro:seeing_clearly",),
    ),
    (
        "piro:testing_the_waters",
        "[메인] 피로 · 표본 채취",
        "피로",
        "piro_main",
        4,
        "Testing The Waters",
        "물 떠보기",
        "분위기를 살피다",
        "multi",
        ("piro:under_the_skin",),
    ),
    (
        "piro:of_blight_and_bezoars",
        "[메인] 피로 · 역병과 위석",
        "피로",
        "piro_main",
        5,
        "Of Blight and Bezoars",
        "역병과 위석",
        "역병과 위석",
        "multi",
        ("piro:testing_the_waters",),
    ),
    (
        "piro:notes_of_experiments",
        "[메인] 피로 · 실험 기록",
        "피로",
        "piro_main",
        6,
        "Notes of Experiments",
        "실험 기록",
        "실험 기록",
        "jacques_bridge",
        ("piro:of_blight_and_bezoars",),
    ),
    (
        "piro:tissue_and_blood",
        "[메인] 피로 · 조직과 혈액",
        "피로",
        "piro_main",
        7,
        "Tissue and Blood",
        "조직과 피",
        "조직과 혈액",
        "multi",
        ("piro:notes_of_experiments",),
    ),
    (
        "piro:the_preserves_of_old",
        "[메인] 피로 · 옛 시대의 보존물",
        "피로",
        "piro_main",
        8,
        "The Preserves of Old",
        "옛 보존물",
        "옛 시대의 보존물",
        "sarlat_farm",
        ("piro:tissue_and_blood",),
    ),
    (
        "piro:a_lucid_dream",
        "[메인] 피로 · 자각몽",
        "피로",
        "piro_main",
        9,
        "A Lucid Dream",
        "자각몽",
        "자각몽",
        "jacques_bridge",
        ("piro:the_preserves_of_old",),
    ),

    # ==================== 4. REYNAULD (9) ====================
    (
        "reynauld:along_the_watchtowers",
        "[탐험] 레이노 · 감시탑을 따라",
        "레이노",
        "reynauld_main",
        1,
        "Along The Watchtowers",
        "감시탑을 따라",
        "감시탑을 따라",
        "sombre_forest",
        ("eloise:making_dough",),
    ),
    (
        "reynauld:bearing_arms",
        "[메인] 레이노 · 무장",
        "레이노",
        "reynauld_main",
        2,
        "Bearing Arms",
        "무장",
        "무장",
        "multi",
        ("reynauld:along_the_watchtowers",),
    ),
    (
        "reynauld:call_to_the_fallen",
        "[탐험] 레이노 · 쓰러진 자들을 향한 부름",
        "레이노",
        "reynauld_main",
        3,
        "Call to the Fallen",
        "쓰러진 자들을 향한 부름",
        "쓰러진 자들을 향한 부름",
        "jacques_bridge",
        ("reynauld:bearing_arms",),
    ),
    (
        "reynauld:eat_the_messenger",
        "[메인] 레이노 · 전령을 먹어라",
        "레이노",
        "reynauld_main",
        4,
        "Eat The Messenger",
        "전령을 먹어라",
        "전령을 먹어라",
        "jacques_bridge",
        ("reynauld:call_to_the_fallen",),
    ),
    (
        "reynauld:brother_in_arms",
        "[메인] 레이노 · 전우",
        "레이노",
        "reynauld_main",
        5,
        "Brother In Arms",
        "전우",
        "전우",
        "sombre_forest",
        ("reynauld:eat_the_messenger",),
    ),
    (
        "reynauld:the_hide",
        "[메인] 레이노 · 은신처",
        "레이노",
        "reynauld_main",
        6,
        "The Hide",
        "은신처",
        "은신처",
        "sombre_forest",
        ("reynauld:brother_in_arms",),
    ),
    (
        "reynauld:sweet_secrets",
        "[메인] 레이노 · 일기 챙기기",
        "레이노",
        "reynauld_main",
        7,
        "Sweet Secrets",
        "달콤한 비밀",
        "일기 챙기기",
        "sarlat_farm",
        ("reynauld:the_hide",),
    ),
    (
        "reynauld:the_hidden_cache",
        "[탐험] 레이노 · 숨겨진 저장고",
        "레이노",
        "reynauld_main",
        8,
        "The Hidden Cache",
        "숨겨진 저장고",
        "숨겨진 저장고",
        "sombre_forest",
        ("reynauld:sweet_secrets",),
    ),
    (
        "reynauld:the_shako",
        "[메인] 레이노 · 샤코 모자",
        "레이노",
        "reynauld_main",
        9,
        "The Shako",
        "샤코",
        "샤코 모자",
        "sombre_forest",
        ("reynauld:the_hidden_cache",),
    ),

    # ==================== 5. MR. SWEET (9 main + 1 side) ====================
    (
        "sweet:sweet_lubrication",
        "[메인] 스위트 씨 · 달콤한 윤활유",
        "스위트 씨",
        "sweet_main",
        1,
        "Sweet Lubrication",
        "달콤한 윤활유",
        "달콤한 윤활유",
        "multi",
        ("eloise:a_warm_welcome",),
    ),
    (
        "sweet:a_long_boy",
        "[메인] 스위트 씨 · 길쭉한 녀석",
        "스위트 씨",
        "sweet_main",
        2,
        "A Long Boy",
        "롱 보이",
        "길쭉한 녀석",
        "sombre_forest",
        ("sweet:sweet_lubrication",),
    ),
    (
        "sweet:a_walk_in_the_woods",
        "[탐험] 스위트 씨 · 숲속 산책",
        "스위트 씨",
        "sweet_main",
        3,
        "A Walk In The Woods",
        "숲속 산책",
        "숲속 산책",
        "sarlat_farm",
        ("sweet:a_long_boy",),
    ),
    (
        "sweet:an_unusual_necklace",
        "[메인] 스위트 씨 · 기묘한 목걸이",
        "스위트 씨",
        "sweet_main",
        4,
        "An Unusual Necklace",
        "특이한 목걸이",
        "기묘한 목걸이",
        "jacques_bridge",
        ("sweet:a_walk_in_the_woods",),
    ),
    (
        "sweet:an_aristocratic_vice",
        "[탐험] 스위트 씨 · 귀족적인 악덕",
        "스위트 씨",
        "sweet_main",
        5,
        "An Aristocratic Vice",
        "귀족적인 악덕",
        "귀족의 악습",
        "sarlat_farm",
        ("sweet:an_unusual_necklace",),
    ),
    (
        "sweet:sweet_sylvette",
        "[탐험] 스위트 씨 · 달콤한 실베트",
        "스위트 씨",
        "sweet_main",
        6,
        "Sweet Sylvette",
        "달콤한 실베트",
        "달콤한 실베트",
        "sombre_forest",
        ("sweet:an_aristocratic_vice",),
    ),
    (
        "sweet:golden_smoke",
        "[메인] 스위트 씨 · 시체 수색",
        "스위트 씨",
        "sweet_main",
        7,
        "Golden Smoke",
        "황금빛 연기",
        "시체 수색",
        "sarlat_farm",
        ("sweet:sweet_sylvette",),
    ),
    (
        "sweet:the_garrison",
        "[탐험] 스위트 씨 · 주둔지",
        "스위트 씨",
        "sweet_main",
        8,
        "The Garrison",
        "주둔지",
        "주둔지",
        "sombre_forest",
        ("sweet:golden_smoke",),
    ),
    (
        "sweet:a_token_of_remembrance",
        "[탐험] 스위트 씨 · 추모의 징표",
        "스위트 씨",
        "sweet_main",
        9,
        "A Token of Remembrance",
        "추모의 징표",
        "추모의 징표",
        "sombre_forest",
        ("sweet:the_garrison",),
    ),
    (
        "sweet:a_touch_of_bribery",
        "[메인] 스위트 씨 · 약간의 뇌물",
        "스위트 씨",
        "sweet_side",
        1,
        "A Touch Of Bribery",
        "약간의 뇌물",
        "약간의 뇌물",
        "multi",
        ("eloise:pushing_back_the_shadows",),
    ),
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
    """Return all strict prerequisite ancestor `quest_id`s of `quest_ids` (excluding inputs themselves unless another input requires them)."""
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
    """Return strict prerequisite `quest_id`s provably already passed for `profile_id`.

    Rules:
      - Any quest with status in (`in_progress`, `pinned`, `satisfied`, `ready_to_turn_in`,
        `completed`) — plus any `extra_active_qids` — implies all of its strict prerequisite
        ancestors in `HA_QuestPrerequisite` have already been completed.
      - NEVER suppresses a quest that the user explicitly manually confirmed as active
        (`manual_confirmed = 1` AND status in active statuses).
      - Automatically supersedes OCR-only (`manual_confirmed = 0`) past quests accidentally
        scanned from the Journal Completed tab or left active from earlier play.
    """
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
