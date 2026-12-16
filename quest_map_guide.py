"""Verified HUNGER expedition map quest guide & landmark coordinates for the `]` map overlay.

Rights & data hygiene (AGENTS.md & HUNGER Companion / community reference policy):
  - Original concise Korean summaries compiled from public factual walkthroughs
    (HUNGER Companion, TH.GL, Space4Games, MetaForge, Mobalytics, eGamersWorld, HungerGuide;
    checked 2026-12-16, EA 1.0-51930).
  - Zero copied images, zero scraped proprietary datasets, zero private API calls.
  - Landmark normalized coordinates (nx, ny in 0..1) were visually measured against 0.02-grid
    overlays of the 3 expedition maps (Jacques Bridge, Sarlat Farm, Sombre Forest) and distinguish:
      * 'exact_landmark' : verified specific building / camp / spring landmark
      * 'farm_zone'      : high-yield farming zone for collectible quest items
      * 'variable_spawn' : landmark whose exact spot shifts slightly per raid
  - Integrates `HA_QuestChain` / `HA_QuestPrerequisite` so completed or strictly superseded
    earlier chain quests NEVER clutter active or reference pins.
  - Merges the active profile's personal `HA_MapBookmark` entries (and lets a quest-linked
    personal bookmark override default pin coordinates for per-user fine-tuning).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from locres import norm
from quest_chain_seed import (
    infer_passed_prerequisites_db,
    load_quest_chain_meta_db,
)
from quest_names import QuestNames
from recommendation import ACTIVE_QUEST_STATUSES, evaluate_item

VERIFIED_DATE = "2026-12-16"
GAME_BUILD = "EA 1.0-51930"
DEFAULT_SOURCE_NOTE = (
    "출처: HUNGER Companion(hunger-companion.com) · 공개 커뮤니티 가이드 교차 확인 "
    f"({VERIFIED_DATE} · {GAME_BUILD})"
)


@dataclass(frozen=True)
class ExpeditionMapInfo:
    map_id: str
    name_ko: str
    name_en: str
    aliases: tuple[str, ...]


EXPEDITION_MAPS: dict[str, ExpeditionMapInfo] = {
    "jacques_bridge": ExpeditionMapInfo(
        map_id="jacques_bridge",
        name_ko="자크 다리",
        name_en="Jacques Bridge",
        aliases=("jacques bridge", "jaques bridge", "jacquesbridge", "자크 다리", "자크다리"),
    ),
    "sarlat_farm": ExpeditionMapInfo(
        map_id="sarlat_farm",
        name_ko="사를라 농장",
        name_en="Sarlat Farm",
        aliases=("sarlat farm", "sarlatfarm", "sarlat", "사를라 농장", "사를라농장"),
    ),
    "sombre_forest": ExpeditionMapInfo(
        map_id="sombre_forest",
        name_ko="어두운 숲",
        name_en="Sombre Forest",
        aliases=("sombre forest", "sombreforest", "sombre", "어두운 숲", "어두운숲", "솜브르 숲", "음울한 숲"),
    ),
}


@dataclass(frozen=True)
class QuestMapPin:
    quest_id: str
    title_ko: str
    title_en: str
    giver: str
    map_id: str
    nx: float
    ny: float
    landmark_ko: str
    landmark_en: str
    summary_ko: str
    precision: str = "exact_landmark"   # 'exact_landmark' | 'farm_zone' | 'variable_spawn' | 'user_bookmark'
    item_ids: tuple[str, ...] = ()
    source_note: str = DEFAULT_SOURCE_NOTE


PRECISION_LABELS: dict[str, str] = {
    "exact_landmark": "정확 지점",
    "farm_zone": "추천 파밍 구역",
    "variable_spawn": "변동 스폰 주의",
    "user_bookmark": "내 북마크",
}


# Cross-checked main & exploration quest locations across all 3 expedition maps.
# Coordinates visually measured on 0.02-step grids of Jacques Bridge, Sarlat Farm, and Sombre Forest.
QUEST_MAP_PINS: tuple[QuestMapPin, ...] = (
    # ==================== JACQUES BRIDGE (자크 다리) ====================
    QuestMapPin(
        quest_id="[메인] 엘루아즈 · 최소한의 생필품",
        title_ko="꼭 필요한 것들",
        title_en="Bare Necessities",
        giver="엘루아즈",
        map_id="jacques_bridge",
        nx=0.795,
        ny=0.805,
        landmark_ko="캠프 라자레트 (남동쪽 의무 캠프)",
        landmark_en="Camp Lazaret",
        summary_ko=(
            "축축한 헝겊 5개 · 우지 연고 10개 · 초석 20개 수집.\n"
            "남동쪽 의무 캠프(Camp Lazaret)의 의무 상자·의사 가방·캐비닛과 "
            "낡은 양동이에서 집중적으로 파밍할 수 있습니다."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[탐험] 엘루아즈 · 가브로슈 가족",
        title_ko="가브로슈 가족",
        title_en="The Gavroche Family",
        giver="엘루아즈",
        map_id="jacques_bridge",
        nx=0.385,
        ny=0.175,
        landmark_ko="가브로슈 가족 캠프 (젠틀 핸드 여관 북쪽 언덕)",
        landmark_en="Gavroche Family Camp",
        summary_ko=(
            "젠틀 핸드 여관(Gentle Hand Inn) 바로 북쪽, 자크 폴리 남쪽 언덕 일대에서 "
            "가브로슈 가족 야영지를 찾아 조사합니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 엘루아즈 · 문턱을 넘어",
        title_ko="문턱을 넘어",
        title_en="Crossing The Threshold",
        giver="엘루아즈",
        map_id="jacques_bridge",
        nx=0.345,
        ny=0.375,
        landmark_ko="자크 다리 (카스티엘 주교)",
        landmark_en="Jacques Bridge (Prelate Castiel)",
        summary_ko=(
            "자크 다리 일대에서 카스티엘 주교(Prelate Castiel)와 대화해 "
            "후반 지역(The Cauldron) 진입 단계를 진행합니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 엘루아즈 · 시나이산에서 내려와",
        title_ko="시나이산에서 내려와 (마차 보관소 · 다리 탑)",
        title_en="Down From Mount Sinai",
        giver="엘루아즈",
        map_id="jacques_bridge",
        nx=0.500,
        ny=0.340,
        landmark_ko="마차 보관소(Natural History) · 자크 다리 탑(Spirit of the Laws)",
        landmark_en="Carriage House & Jacques Bridge Tower",
        summary_ko=(
            "7권 서적 수집 중 자크 다리 구간 2권:\n"
            "• 마차 보관소(Carriage House, 중앙 북쪽) — Natural History\n"
            "• 자크 다리 탑(서쪽 다리) — The Spirit of the Laws"
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 루이 · 잠든 눈 제분소",
        title_ko="잠든 눈 방앗간",
        title_en="Sleeping Eye Mill",
        giver="루이",
        map_id="jacques_bridge",
        nx=0.670,
        ny=0.440,
        landmark_ko="잠든 눈 방앗간 (동쪽 다리 남단)",
        landmark_en="Sleeping Eye Mill",
        summary_ko=(
            "동쪽 다리(East Bridge) 바로 아래 잠든 눈 방앗간 주변을 조사합니다.\n"
            "방앗간 부지 내 깃발과 단서(Going For Help 등) 4곳이 밀집해 있으며 "
            "상호작용 후 안전하게 탈출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 루이 · 마지막 포로",
        title_ko="마지막 포로",
        title_en="The Last Prisoner",
        giver="루이",
        map_id="jacques_bridge",
        nx=0.515,
        ny=0.115,
        landmark_ko="자크 폴리 지하 던전 (북부 채석장 · 3번 감방)",
        landmark_en="Jacques Folly Dungeon (Subject Cell Three)",
        summary_ko=(
            "맵 북쪽 언덕 자크 폴리(Jacques Folly) 지하 던전 진입(자크 폴리 열쇠 필요).\n"
            "3번 감방(Subject Cell Three)에서 가족 반지·손수건·편지를 회수해 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 스위트 씨 · 기묘한 목걸이",
        title_ko="특이한 목걸이",
        title_en="An Unusual Necklace",
        giver="스위트 씨",
        map_id="jacques_bridge",
        nx=0.385,
        ny=0.275,
        landmark_ko="젠틀 핸드 여관 (자크 다리 북쪽)",
        landmark_en="Gentle Hand Inn",
        summary_ko=(
            "자크 다리 북쪽·가스파르 다리 동쪽의 젠틀 핸드 여관으로 이동합니다.\n"
            "객실 내부의 매달린 시신을 수색해 침향 목걸이(Agarwood Necklace)를 획득한 뒤 "
            "안전하게 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 피로 · 남아 있는 나날",
        title_ko="남아 있는 나날",
        title_en="Remains Of The Day",
        giver="피로",
        map_id="jacques_bridge",
        nx=0.205,
        ny=0.770,
        landmark_ko="피로의 수송대 (상 루주 요새 남서쪽)",
        landmark_en="Piro's Convoy",
        summary_ko=(
            "상 루주 요새(Fort Sang Rouge)에서 남쪽 고지길(High Fort Path)을 따라 내려가 "
            "지도에 'Piro's Convoy'로 표시된 마차 잔해와 나무꾼 오두막 일대를 조사하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 피로 · 선명한 시야",
        title_ko="또렷하게 보기",
        title_en="Seeing Clearly",
        giver="피로",
        map_id="jacques_bridge",
        nx=0.375,
        ny=0.865,
        landmark_ko="남부 절벽 하단 동굴 (함락된 후위대 서쪽)",
        landmark_en="Southern Cliff Cave (West of Overrun Rearguard)",
        summary_ko=(
            "피로의 수송대/남부 절벽(Southern Bluff)에서 동쪽 절벽 아래를 따라 이동해 "
            "함락된 후위대(Overrun Rearguard) 직전 동굴 안 쥐 둥지에서 피로의 렌즈(Piro's Lens)를 찾으세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 피로 · 표본 채취",
        title_ko="물 떠보기 · 분위기를 살피다 (자크 다리 샘)",
        title_en="Testing The Waters",
        giver="피로",
        map_id="jacques_bridge",
        nx=0.415,
        ny=0.880,
        landmark_ko="남부 절벽 하단 개울 샘 (함락된 후위대 직전)",
        landmark_en="Jacques Bridge Spring (Before Overrun Rearguard)",
        summary_ko=(
            "3개 맵 샘물 채취 중 자크 다리 구간입니다.\n"
            "피로의 수송대·남부 절벽 아래 개울가를 따라 동쪽으로 이동해 "
            "함락된 후위대(Overrun Rearguard) 초소 직전의 샘에서 표본을 채취해 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 피로 · 실험 기록",
        title_ko="실험 기록",
        title_en="Notes of Experiments",
        giver="피로",
        map_id="jacques_bridge",
        nx=0.515,
        ny=0.115,
        landmark_ko="자크 폴리 던전 (북부 채석장)",
        landmark_en="Jacques Folly Dungeon",
        summary_ko=(
            "북부 자크 폴리(Jacques Folly) 던전 내부에서 "
            "드 몰레 원수의 일지(Marshal de Molay's Diary)를 회수해 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 피로 · 자각몽",
        title_ko="자각몽",
        title_en="A Lucid Dream",
        giver="피로",
        map_id="jacques_bridge",
        nx=0.515,
        ny=0.115,
        landmark_ko="자크 폴리 던전 (혈액 표본 6종)",
        landmark_en="Jacques Folly Dungeon",
        summary_ko=(
            "자크 폴리 던전 내부에서 혈액 표본 6종을 채취해 안전하게 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 레이노 · 쓰러진 자들을 향한 부름",
        title_ko="쓰러진 자들을 향한 부름",
        title_en="Call to the Fallen",
        giver="레이노",
        map_id="jacques_bridge",
        nx=0.245,
        ny=0.660,
        landmark_ko="상 루주 요새 (Fort Sang Rouge 신호 나팔)",
        landmark_en="Fort Sang Rouge",
        summary_ko=(
            "서남쪽 성채 상 루주 요새(Fort Sang Rouge)에 진입해 요새 위 신호 나팔(Signal Horn)과 "
            "상호작용한 뒤 탈출하세요. 완료 시 레이노의 일간/주간/월간 퀘스트가 해금됩니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 레이노 · 전령을 먹어라",
        title_ko="전령을 먹어라",
        title_en="Eat The Messenger",
        giver="레이노",
        map_id="jacques_bridge",
        nx=0.305,
        ny=0.365,
        landmark_ko="자크 다리 서쪽 강변 갈대밭 (전령 시신)",
        landmark_en="Riverbank West of Jacques Bridge",
        summary_ko=(
            "벨퐁텐 마을과 자크 다리를 지나 다리 바로 서쪽 강변 갈대밭에서 "
            "전령과 말의 잔해를 조사하고 단서를 회수하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 루이 · 가르동의 승부수",
        title_ko="가르동의 책략",
        title_en="Gardon's Gambit",
        giver="루이",
        map_id="jacques_bridge",
        nx=0.415,
        ny=0.560,
        landmark_ko="벨퐁텐 마을 닭장·농가",
        landmark_en="Bellefontaine Village",
        summary_ko=(
            "신선한 달걀 5개 수집. 벨퐁텐 마을과 인근 농가의 닭장(Chicken Coop) "
            "및 보급 상자를 우선 수색하세요."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[메인] 엘루아즈 · 마지막 불씨",
        title_ko="마지막 불씨",
        title_en="Last Embers",
        giver="엘루아즈",
        map_id="jacques_bridge",
        nx=0.415,
        ny=0.740,
        landmark_ko="다리 아래 대장간 (화덕·재더미)",
        landmark_en="Smith of the Underbridge",
        summary_ko=(
            "목탄 15개 수집. 자크 다리에서는 다리 아래 대장간 화덕과 재더미에서 "
            "초반 파밍이 수월합니다(어두운 숲 불탄 마을도 고효율)."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[메인] 피로 · 피부 아래",
        title_ko="피부 아래",
        title_en="Under The Skin",
        giver="피로",
        map_id="jacques_bridge",
        nx=0.780,
        ny=0.775,
        landmark_ko="캠프 라자레트 의무 텐트",
        landmark_en="Camp Lazaret Medical Tents",
        summary_ko=(
            "밀봉된 혈액팩 1 · 유리병 1 · 재봉사 바늘 5 · 은접시 1 수집.\n"
            "혈액팩·유리병은 캠프 라자레트 의사 캐비닛/의무 텐트에서, "
            "바늘·은접시는 벨퐁텐 민가 옷장·재봉 상자에서 파밍하세요."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[메인] 엘루아즈 · 반죽 만들기",
        title_ko="반죽 만들기",
        title_en="Making Dough",
        giver="엘루아즈",
        map_id="jacques_bridge",
        nx=0.640,
        ny=0.460,
        landmark_ko="잠든 눈 방앗간 · 벨퐁텐 곡물 창고",
        landmark_en="Sleeping Eye Mill / Bellefontaine",
        summary_ko=(
            "밀가루 10개 수집. 방앗간·곡물 창고·농가 주방의 밀가루 포대에서 "
            "집중적으로 확보할 수 있습니다."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[탐험] 자크 다리의 무덤들",
        title_ko="자크 다리의 무덤들",
        title_en="Graves Of Jacques Bridge",
        giver="레이노",
        map_id="jacques_bridge",
        nx=0.345,
        ny=0.375,
        landmark_ko="자크 다리 및 강변 묘지 일대",
        landmark_en="Jacques Bridge Crossing",
        summary_ko=(
            "자크 다리 주변 강변과 묘지 지점을 순회하며 표식을 확인하는 원정 임무입니다."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[탐험] 수송대로 돌아가기",
        title_ko="수송대로 돌아가기",
        title_en="Return to the Convoy",
        giver="레이노",
        map_id="jacques_bridge",
        nx=0.475,
        ny=0.905,
        landmark_ko="함락된 후위대 · 남부 수송로",
        landmark_en="Overrun Rearguard",
        summary_ko=(
            "맵 남단 함락된 후위대(Overrun Rearguard) 일대의 습격당한 수송대 흔적을 "
            "조사하고 탈출하세요."
        ),
        precision="exact_landmark",
    ),

    # ==================== SARLAT FARM (사를라 농장) ====================
    QuestMapPin(
        quest_id="[메인] 피로 · 표본 채취",
        title_ko="물 떠보기 · 분위기를 살피다 (사를라 농장 샘)",
        title_en="Testing The Waters",
        giver="피로",
        map_id="sarlat_farm",
        nx=0.275,
        ny=0.865,
        landmark_ko="장제사 건널목 서쪽 · 동편 강변 샘물 합류지",
        landmark_en="Sarlat Farm Spring (East Bank, West of Farrier's Crossing)",
        summary_ko=(
            "3개 맵 샘물 채취 중 사를라 농장 구간입니다.\n"
            "사를라 마을 남쪽 강을 따라 내려가 장제사 건널목(Farrier's Crossing) 바로 서쪽의 "
            "동편 강변(언덕에서 샘물 지류가 강으로 흘러드는 지점)에서 표본을 채취해 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 엘루아즈 · 전선 지도 그리기",
        title_ko="전선 지도 그리기",
        title_en="Mapping The Front",
        giver="엘루아즈",
        map_id="sarlat_farm",
        nx=0.285,
        ny=0.325,
        landmark_ko="건라인 요새 (가르니에 풍차 남쪽)",
        landmark_en="Gunline Fort",
        summary_ko=(
            "북서쪽 가르니에 풍차 바로 아래의 건라인 요새(Gunline Fort) 내부로 들어가 "
            "남서 방어 전술 지도(Southwest Defence Tactical Map)를 조사하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 엘루아즈 · 그림자를 밀어내며",
        title_ko="어둠 밀어내기",
        title_en="Pushing Back The Shadows",
        giver="엘루아즈",
        map_id="sarlat_farm",
        nx=0.735,
        ny=0.625,
        landmark_ko="눈물 흘리는 성녀 예배당 (남동쪽)",
        landmark_en="Chapel of Weeping Virgins",
        summary_ko=(
            "사를라 농장 남동쪽의 예배당(Chapel of Weeping Virgins)을 찾아 진입·조사하고 "
            "붉은 봉헌 초(Red Votive Candle) 목표를 진행합니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 엘루아즈 · 시나이산에서 내려와",
        title_ko="시나이산에서 내려와 (사를라 서적 3권)",
        title_en="Down From Mount Sinai",
        giver="엘루아즈",
        map_id="sarlat_farm",
        nx=0.555,
        ny=0.390,
        landmark_ko="가르니에 농장 · 가르니에 풍차 · 예배당",
        landmark_en="Garnier's Farm / Windmill / Chapel",
        summary_ko=(
            "7권 서적 수집 중 사를라 농장 3권:\n"
            "• 가르니에 농장 잠긴 방 — Census of 1806\n"
            "• 가르니에 풍차 꼭대기 층(은 열쇠) — Course in Agriculture\n"
            "• 눈물 흘리는 성녀 예배당 — Catechism"
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 루이 · 베푸는 이를 위한 선물",
        title_ko="베푸는 이를 위한 선물",
        title_en="A Gift For The Giver",
        giver="루이",
        map_id="sarlat_farm",
        nx=0.555,
        ny=0.390,
        landmark_ko="가르니에 농장 (중앙 북측)",
        landmark_en="Garnier's Farm",
        summary_ko=(
            "사를라 다리 북쪽의 가르니에 농장(Garnier's Farm) 건물군을 탐색해 "
            "붉은 리본 등 목표 물품을 확보하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 루이 · 집으로 돌아가기",
        title_ko="집으로 돌아가기",
        title_en="Returning Home",
        giver="루이",
        map_id="sarlat_farm",
        nx=0.495,
        ny=0.560,
        landmark_ko="사를라 마을 주택 지하실",
        landmark_en="Sarlat Village (Family House Basement)",
        summary_ko=(
            "사를라 마을 주택 지하실로 내려가(함정·트립와이어 주의) "
            "구겨진 편지(Crumpled Letter)와 가족의 흔적을 확인하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 스위트 씨 · 숲속 산책",
        title_ko="숲속 산책",
        title_en="A Walk In The Woods",
        giver="스위트 씨",
        map_id="sarlat_farm",
        nx=0.775,
        ny=0.865,
        landmark_ko="스위트 씨의 숲속 별장 (남동쪽 숲길)",
        landmark_en="Mr. Sweet's Woodland Retreat",
        summary_ko=(
            "장제사 건널목·뒤퐁 장제소에서 동쪽 도로를 따라 나무꾼 오두막 부근 숲으로 들어가 "
            "스위트 씨의 별장(Woodland Retreat)을 발견하세요. 완료 시 일간/주간 퀘스트가 해금됩니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 스위트 씨 · 귀족적인 악덕",
        title_ko="귀족적인 악덕",
        title_en="An Aristocratic Vice",
        giver="스위트 씨",
        map_id="sarlat_farm",
        nx=0.735,
        ny=0.625,
        landmark_ko="눈물 흘리는 성녀 예배당 (우측 벤치)",
        landmark_en="Chapel of Weeping Virgins",
        summary_ko=(
            "눈물 흘리는 성녀 예배당 내부 우측 나무 벤치에서 "
            "마레 주교의 일기(Diary of Bishop Marais)를 찾아 조사하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 스위트 씨 · 시체 수색",
        title_ko="황금빛 연기",
        title_en="Golden Smoke",
        giver="스위트 씨",
        map_id="sarlat_farm",
        nx=0.715,
        ny=0.720,
        landmark_ko="예배당 남쪽 협곡 동굴",
        landmark_en="Ravine Cave South of Chapel",
        summary_ko=(
            "눈물 흘리는 성녀 예배당 남쪽 협곡 끝의 동굴 입구로 진입해(함정 주의) "
            "황금잎 담배(Golden Leaf Tobacco)를 회수해 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 피로 · 옛 시대의 보존물",
        title_ko="옛 보존물",
        title_en="The Preserves of Old",
        giver="피로",
        map_id="sarlat_farm",
        nx=0.760,
        ny=0.885,
        landmark_ko="지하 납골당 동굴 입구 (남동쪽 숲속 별장 인근)",
        landmark_en="Undercroft Cave (SE Near Woodland Retreat)",
        summary_ko=(
            "남동쪽 스위트 씨의 숲속 별장 부근 동굴 입구(납골당 열쇠 필요)로 지하 납골당(Undercroft)에 진입해 "
            "작업대 방에서 보존된 손(Preserved Hand)을 획득해 안전 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 레이노 · 일기 챙기기",
        title_ko="달콤한 비밀 (일기 챙기기)",
        title_en="Sweet Secrets",
        giver="레이노",
        map_id="sarlat_farm",
        nx=0.330,
        ny=0.818,
        landmark_ko="정찰병 야영지 (장제사 건널목 북서쪽 동편 강변)",
        landmark_en="Scout Camp (NW of Farrier's Crossing)",
        summary_ko=(
            "남서쪽 장제사 건널목(Farrier's Crossing) 북서쪽 동편 강변 정찰병 야영지에서 "
            "더러운 프랑수아의 비밀 일기(Filthy François' Secret Diary)를 수거하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 엘루아즈 · 반죽 만들기",
        title_ko="반죽 만들기",
        title_en="Making Dough",
        giver="엘루아즈",
        map_id="sarlat_farm",
        nx=0.295,
        ny=0.235,
        landmark_ko="가르니에 풍차 · 가르니에 농장",
        landmark_en="Garnier's Windmill & Farm",
        summary_ko=(
            "밀가루 10개 수집. 북서쪽 가르니에 풍차와 중앙 북측 가르니에 농장 곡물고의 "
            "밀가루 포대를 우선 확인하세요."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[탐험] 우물에서 마시기",
        title_ko="우물에서 마시기",
        title_en="Drinking from the Well",
        giver="엘루아즈",
        map_id="sarlat_farm",
        nx=0.235,
        ny=0.700,
        landmark_ko="남서쪽 우물 (Well)",
        landmark_en="Well (Southwest Sarlat)",
        summary_ko=(
            "사를라 농장 남서쪽 강 서편의 우물 지점으로 이동해 목표를 확인합니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 생존의 흔적",
        title_ko="생존의 흔적",
        title_en="Signs Of Life",
        giver="루이",
        map_id="sarlat_farm",
        nx=0.495,
        ny=0.560,
        landmark_ko="사를라 마을 중심가",
        landmark_en="Sarlat Village",
        summary_ko=(
            "사를라 마을 건물군 내부를 수색하며 생존자 단서를 확인하는 임무입니다."
        ),
        precision="farm_zone",
    ),

    # ==================== SOMBRE FOREST (어두운 숲) ====================
    QuestMapPin(
        quest_id="[메인] 피로 · 표본 채취",
        title_ko="물 떠보기 · 분위기를 살피다 (어두운 숲 샘)",
        title_en="Testing The Waters",
        giver="피로",
        map_id="sombre_forest",
        nx=0.815,
        ny=0.435,
        landmark_ko="콘스탄티우스 감시탑 북쪽 · 오몽 호수 인근 샘",
        landmark_en="Spring North of Constantius Tower (Aumont Lake)",
        summary_ko=(
            "3개 맵 샘물 채취 중 어두운 숲 구간입니다.\n"
            "동쪽 콘스탄티우스 감시탑(Constantius)에서 북쪽 오몽 호수(Aumont Lake) 물가 방향으로 이동해 "
            "어두운 숲 샘물 표본을 채취해 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 레이노 · 감시탑을 따라",
        title_ko="감시탑을 따라 (디오클레티아누스)",
        title_en="Along The Watchtowers",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.260,
        ny=0.375,
        landmark_ko="디오클레티아누스 감시탑 (서북쪽)",
        landmark_en="Diocletian Watchtower",
        summary_ko=(
            "4개 감시탑(디오클레티아누스·갈레리우스·콘스탄티우스·막시미아누스) 중 서북쪽 탑입니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 레이노 · 감시탑을 따라",
        title_ko="감시탑을 따라 (갈레리우스)",
        title_en="Along The Watchtowers",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.455,
        ny=0.275,
        landmark_ko="갈레리우스 감시탑 (북중앙)",
        landmark_en="Galerius Watchtower",
        summary_ko=(
            "4개 감시탑 중 북중앙 갈레리우스 탑입니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 레이노 · 감시탑을 따라",
        title_ko="감시탑을 따라 (콘스탄티우스)",
        title_en="Along The Watchtowers",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.800,
        ny=0.505,
        landmark_ko="콘스탄티우스 감시탑 (동쪽)",
        landmark_en="Constantius Watchtower",
        summary_ko=(
            "4개 감시탑 중 동쪽 오몽 호수 서편의 콘스탄티우스 탑입니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 레이노 · 감시탑을 따라",
        title_ko="감시탑을 따라 (막시미아누스)",
        title_en="Along The Watchtowers",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.250,
        ny=0.750,
        landmark_ko="막시미아누스 감시탑 (남서쪽)",
        landmark_en="Maximian Watchtower",
        summary_ko=(
            "4개 감시탑 중 남서쪽 채석장 인근 막시미아누스 탑입니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 레이노 · 전우",
        title_ko="전우 (볼티죄르 주둔지)",
        title_en="Brother In Arms",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.255,
        ny=0.555,
        landmark_ko="볼티죄르 주둔지 (서부 도로 남측)",
        landmark_en="Voltigeur Billet",
        summary_ko=(
            "서부 도로 아래 볼티죄르 주둔지(Voltigeur Billet)에서 매달린 시신과 포고문 테이블을 조사하고, "
            "보병 주둔지(Fusiliers Garrison)의 앰브로즈 일지까지 함께 확인하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 레이노 · 전우",
        title_ko="전우 (보병 주둔지)",
        title_en="Brother In Arms",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.585,
        ny=0.450,
        landmark_ko="보병 주둔지 (벌목꾼 마을 북쪽)",
        landmark_en="Fusiliers Garrison",
        summary_ko=(
            "벌목꾼 마을 북쪽 보병 주둔지(Fusiliers Garrison) 안뜰 흰 상자 위에서 "
            "앰브로즈의 일지(Ambrose's Journal)를 조사하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 레이노 · 은신처",
        title_ko="은신처",
        title_en="The Hide",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.240,
        ny=0.250,
        landmark_ko="북서쪽 협곡 숲 (에티엔의 은신처)",
        landmark_en="NW Forest (Captain Etienne's Hide)",
        summary_ko=(
            "어두운 숲 북서쪽 협곡 외곽 숲에서 에티엔 대위의 은신처를 찾아 "
            "항해 일지(Logbook)를 회수합니다.\n"
            "※ 원정마다 정확한 캠프 위치가 소폭 변동될 수 있습니다."
        ),
        precision="variable_spawn",
    ),
    QuestMapPin(
        quest_id="[탐험] 레이노 · 숨겨진 저장고",
        title_ko="숨겨진 저장고",
        title_en="The Hidden Cache",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.645,
        ny=0.500,
        landmark_ko="어두운 숲 지하 동굴망 (구덩이 일대)",
        landmark_en="Underground Caves (The Pit / Basin)",
        summary_ko=(
            "어두운 숲 지하 동굴망 내부에 숨겨진 군용 밀봉 상자 5종"
            "(화약·소총·탄약·신관·보급품)을 찾아 표시하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 레이노 · 샤코 모자",
        title_ko="샤코",
        title_en="The Shako",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.645,
        ny=0.500,
        landmark_ko="구덩이 던전 (The Pit)",
        landmark_en="The Pit Dungeon",
        summary_ko=(
            "벌목꾼 마을 동쪽의 구덩이(The Pit) 던전 깊은 곳에서 "
            "에티엔의 마지막 유언과 스페인식 샤코(Spanish Shako)를 회수해 안전 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 루이 · 음울한 진실",
        title_ko="암울한 진실",
        title_en="A Sombre Revelation",
        giver="루이",
        map_id="sombre_forest",
        nx=0.855,
        ny=0.530,
        landmark_ko="오몽 호수변 버려진 배 (Abandoned Boat)",
        landmark_en="Abandoned Boat (Aumont Lake Shore)",
        summary_ko=(
            "동쪽 오몽 호수(Aumont Lake) 물가를 따라 버려진 배(Abandoned Boat) 지점으로 이동해 "
            "루이 어머니의 로켓(Locket)과 마지막 편지를 회수해 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 스위트 씨 · 달콤한 실베트",
        title_ko="달콤한 실베트",
        title_en="Sweet Sylvette",
        giver="스위트 씨",
        map_id="sombre_forest",
        nx=0.785,
        ny=0.600,
        landmark_ko="검은 나무 방앗간 상층 (Black Wood Mill)",
        landmark_en="Black Wood Mill",
        summary_ko=(
            "남동쪽 강변의 검은 나무 방앗간(Black Wood Mill) 최상층으로 올라가 "
            "라쿠르의 장부(Lacourt's Ledger)를 회수해 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 스위트 씨 · 주둔지",
        title_ko="주둔지",
        title_en="The Garrison",
        giver="스위트 씨",
        map_id="sombre_forest",
        nx=0.585,
        ny=0.450,
        landmark_ko="보병 주둔지 (Fusiliers Garrison)",
        landmark_en="Fusiliers Garrison",
        summary_ko=(
            "어두운 숲 중앙 북쪽 보병 주둔지(Fusiliers Garrison)로 진입해 "
            "실베트(Sylvette)의 행방을 조사하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 엘루아즈 · 시나이산에서 내려와",
        title_ko="시나이산에서 내려와 (어두운 숲 서적 2권)",
        title_en="Down From Mount Sinai",
        giver="엘루아즈",
        map_id="sombre_forest",
        nx=0.635,
        ny=0.755,
        landmark_ko="외곽 격리 야영지 · 검은 나무 방앗간 상층",
        landmark_en="Outskirts Quarantine Camp & Black Wood Mill",
        summary_ko=(
            "7권 서적 수집 중 어두운 숲 2권:\n"
            "• 외곽 격리 야영지 — Codex Medicamentarius\n"
            "• 검은 나무 방앗간 상층 — Course in Civil Architecture"
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 스위트 씨 · 길쭉한 녀석",
        title_ko="롱 보이",
        title_en="A Long Boy",
        giver="스위트 씨",
        map_id="sombre_forest",
        nx=0.585,
        ny=0.450,
        landmark_ko="보병 주둔지 (원거리 무기 상자 밀집)",
        landmark_en="Fusiliers Garrison",
        summary_ko=(
            "롱보이 권총 1정 조달. 보병 주둔지(Fusiliers Garrison)의 원거리 무기 상자 "
            "(드랍률 약 21%)를 집중 탐색하거나 상인·총포 제작으로 구할 수 있습니다."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[메인] 루이 · 아이 장난",
        title_ko="애들 장난 · 식은 죽 먹기",
        title_en="Child's Play",
        giver="루이",
        map_id="sombre_forest",
        nx=0.515,
        ny=0.525,
        landmark_ko="벌목꾼 마을 · 불쏘시개 더미",
        landmark_en="Cutter's Hamlet (Kindling Piles)",
        summary_ko=(
            "굵은 나뭇가지 2개 수집. 벌목꾼 마을(Cutter's Hamlet) 및 숲 야영지의 "
            "불쏘시개 더미(Kindling Piles)를 수색하거나 레이노 상점에서 구매할 수 있습니다."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[메인] 엘루아즈 · 마지막 불씨",
        title_ko="마지막 불씨",
        title_en="Last Embers",
        giver="엘루아즈",
        map_id="sombre_forest",
        nx=0.435,
        ny=0.705,
        landmark_ko="속 빈 계곡 야영지 · 화덕/재더미",
        landmark_en="Hollow Valley Camp / Burnt Areas",
        summary_ko=(
            "목탄 15개 수집. 숲 속 불탄 건물과 화덕·재더미 일대에서 집중 파밍할 수 있습니다."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[메인] 피로 · 피부 아래",
        title_ko="피부 아래",
        title_en="Under The Skin",
        giver="피로",
        map_id="sombre_forest",
        nx=0.635,
        ny=0.755,
        landmark_ko="외곽 격리 야영지 (의무 캐비닛)",
        landmark_en="Outskirts Quarantine Camp",
        summary_ko=(
            "밀봉된 혈액팩 1 · 유리병 1 · 재봉사 바늘 5 · 은접시 1 수집.\n"
            "남동쪽 외곽 격리 야영지(검은 숲 제재소 남쪽)의 의무 텐트에서 혈액팩과 유리병을 노리세요."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[메인] 레이노 · 무장",
        title_ko="무장",
        title_en="Bearing Arms",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.680,
        ny=0.635,
        landmark_ko="분지 다리 보루 · 보병 주둔지 탄약 상자",
        landmark_en="Basin Bridge Redoubt / Garrison",
        summary_ko=(
            "대구경 탄약 10발 납품. 군용 보루·주둔지의 탄약 상자(Munitions Crates)에서 "
            "확보하거나 총포 제작·상인 재고를 활용하세요(전투 중 소모 주의)."
        ),
        precision="farm_zone",
    ),
    QuestMapPin(
        quest_id="[탐험] 투기장 챔피언",
        title_ko="투기장 챔피언",
        title_en="Pit Champion",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.645,
        ny=0.500,
        landmark_ko="구덩이 (The Pit)",
        landmark_en="The Pit",
        summary_ko=(
            "어두운 숲 중앙 동편의 구덩이(The Pit) 던전·투기장 구역 임무입니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[탐험] 분지 순찰",
        title_ko="분지 순찰",
        title_en="Patrol The Basin",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.720,
        ny=0.550,
        landmark_ko="분지 (The Basin)",
        landmark_en="The Basin",
        summary_ko=(
            "구덩이 남동쪽 분지(The Basin) 일대를 순찰하며 목표를 처리하는 임무입니다."
        ),
        precision="exact_landmark",
    ),
)


@dataclass(frozen=True)
class ResolvedMapPin:
    quest_id: str
    title_ko: str
    title_en: str
    giver: str
    status: str                  # 'in_progress' | 'pinned' | 'reference_candidate' | 'user_bookmark'
    is_active: bool
    map_id: str
    nx: float
    ny: float
    landmark_ko: str
    landmark_en: str
    precision: str
    summary_ko: str
    stock_lines: tuple[str, ...]
    source_note: str
    chain_label: str = ""


def identify_map_id_from_text(text: str) -> str | None:
    """Resolve OCR text from the map title banner into a canonical map_id."""
    cleaned = norm(text).replace(" ", "")
    if not cleaned or len(cleaned) < 4:
        return None
    for mid, info in EXPEDITION_MAPS.items():
        for alias in info.aliases:
            ac = norm(alias).replace(" ", "")
            if ac and (ac in cleaned or cleaned in ac):
                return mid
    from difflib import SequenceMatcher

    best_id = None
    best_score = 0.0
    for mid, info in EXPEDITION_MAPS.items():
        for alias in info.aliases:
            ac = norm(alias).replace(" ", "")
            sc = SequenceMatcher(None, cleaned, ac).ratio()
            if sc > best_score:
                best_score = sc
                best_id = mid
    return best_id if best_score >= 0.65 else None


def _quest_stock_lines(store, quest_id: str, journal: dict[str, Any]) -> tuple[str, ...]:
    q = journal.get(quest_id)
    if not q or not q.get("requirements"):
        return ()
    lines: list[str] = []
    for iid, req in list(q["requirements"].items())[:5]:
        try:
            dec = evaluate_item(store, iid)
            st = "미등록" if dec.stash_qty is None else f"{dec.stash_qty}"
            bg = "미등록" if dec.bag_qty is None else f"{dec.bag_qty}"
            need = req.get("qty")
            need_s = f"×{need}" if need is not None else "수량 미확인"
            short_s = ""
            if dec.additional_needed is not None:
                short_s = f" (부족 {dec.additional_needed})" if dec.additional_needed > 0 else " (충족)"
            lines.append(f"• {dec.name_ko} {need_s} — 창고 {st} · 가방 {bg}{short_s}")
        except Exception:
            lines.append(f"• {req.get('ko', iid)}")
    return tuple(lines)


def _match_active_pin(pin: QuestMapPin, active_keys: set[str], qnames: QuestNames) -> str | None:
    """Check whether `pin` corresponds to any currently active quest in `active_keys`."""
    if pin.quest_id in active_keys:
        return pin.quest_id
    # Split optional parenthetical suffix and Companion middle-dot aliases
    base_titles = [
        p.strip()
        for p in pin.title_ko.split("(")[0].split("·")
        if p.strip()
    ]
    t_en_c = norm(pin.title_en).replace(" ", "")
    for akey in active_keys:
        ak_c = norm(akey).replace(" ", "")
        for bt in base_titles:
            bc = norm(bt).replace(" ", "")
            if bc and len(bc) >= 2 and bc in ak_c:
                return akey
        if akey in qnames.links:
            t = qnames.titles[qnames.links[akey]]
            if norm(t.get("en", "")).replace(" ", "") == t_en_c and t_en_c:
                return akey
            for bt in base_titles:
                bc = norm(bt).replace(" ", "")
                if bc and norm(t.get("ko", "")).replace(" ", "") == bc:
                    return akey
    return None


def _normalize_bookmark_xy(x_val: float, y_val: float) -> tuple[float, float] | None:
    if 0.0 <= x_val <= 1.0 and 0.0 <= y_val <= 1.0:
        return (x_val, y_val)
    # Support pixel coordinates saved against standard 1024x1024 map PNGs in farming_map.py
    if 1.0 < x_val <= 1100.0 and 1.0 < y_val <= 1100.0:
        return (min(0.99, max(0.01, x_val / 1024.0)), min(0.99, max(0.01, y_val / 1024.0)))
    return None


def resolve_map_quest_pins(
    store,
    map_id: str,
    *,
    include_reference_when_empty: bool = True,
) -> tuple[list[ResolvedMapPin], dict[str, int]]:
    """Return prioritized map pins for `map_id` plus active quest counts on other maps.

    - Strictly excludes completed, excluded, AND chain-superseded prerequisite quests
      (`infer_passed_prerequisites_db`) from BOTH active and reference pins!
    - Includes personal `HA_MapBookmark` entries (and uses quest-linked personal bookmarks
      to override default pin coordinates when present).
    - Attaches story chain progress (e.g. `엘루아즈 메인 #6/10`) to each pin.
    """
    if hasattr(store, "sync_external_changes"):
        store.sync_external_changes()
    pid = store.active_profile_id
    qnames = QuestNames(store)
    journal = qnames.journal
    chain_meta = load_quest_chain_meta_db(store.db)
    passed_prereqs = infer_passed_prerequisites_db(store.db, pid)

    # Effective active quests exclude any non-manual OCR quest already superseded by a downstream quest
    active_keys: set[str] = set()
    suppressed_keys: set[str] = set(passed_prereqs)
    for k, q in journal.items():
        st = q["state"]
        man = bool(q.get("manual_confirmed"))
        if st in ("completed", "excluded"):
            suppressed_keys.add(k)
            continue
        if k in passed_prereqs and not man:
            suppressed_keys.add(k)
            continue
        if st in ACTIVE_QUEST_STATUSES:
            active_keys.add(k)

    # Load user's personal HA_MapBookmark pins for this profile & map (for extra pins + coordinate overrides)
    quest_override_xy: dict[str, tuple[float, float, str]] = {}
    extra_bookmarks: list[ResolvedMapPin] = []
    try:
        bm_rows = store.db.execute(
            """SELECT bookmark_id, map_key, pos_x, pos_y, category, label, memo, related_quest_id
               FROM HA_MapBookmark WHERE profile_id IN (?, 0)""",
            (pid,),
        ).fetchall()
    except Exception:
        bm_rows = []
    for r in bm_rows:
        bm_mid = identify_map_id_from_text(r["map_key"] or "")
        if bm_mid != map_id:
            continue
        norm_xy = _normalize_bookmark_xy(float(r["pos_x"]), float(r["pos_y"]))
        if norm_xy is None:
            continue
        nx, ny = norm_xy
        bm_qid = (r["related_quest_id"] or "").strip()
        if bm_qid:
            quest_override_xy[bm_qid] = (nx, ny, (r["label"] or "").strip())
            if bm_qid in suppressed_keys and bm_qid not in active_keys:
                continue
        if not bm_qid or bm_qid not in {p.quest_id for p in QUEST_MAP_PINS if p.map_id == map_id}:
            is_act = bool(bm_qid in active_keys or (r["category"] == "quest" and not bm_qid))
            extra_bookmarks.append(
                ResolvedMapPin(
                    quest_id=bm_qid or f"bookmark:{r['bookmark_id']}",
                    title_ko=r["label"] or "내 북마크",
                    title_en="Personal Bookmark",
                    giver="내 북마크",
                    status="user_bookmark",
                    is_active=is_act,
                    map_id=map_id,
                    nx=nx,
                    ny=ny,
                    landmark_ko=r["label"] or "개인 지점",
                    landmark_en="",
                    precision="user_bookmark",
                    summary_ko=(r["memo"] or "파밍 지도에서 직접 저장한 개인 북마크입니다."),
                    stock_lines=_quest_stock_lines(store, bm_qid, journal) if bm_qid in journal else (),
                    source_note="사용자 개인 북마크 (HA_MapBookmark)",
                )
            )

    active_pins: list[ResolvedMapPin] = []
    ref_pins: list[ResolvedMapPin] = []
    other_maps_active: dict[str, set[str]] = {}

    for pin in QUEST_MAP_PINS:
        matched_key = _match_active_pin(pin, active_keys, qnames)
        if pin.map_id != map_id:
            if matched_key is not None:
                other_maps_active.setdefault(pin.map_id, set()).add(matched_key)
            continue

        eff_qid = matched_key or pin.quest_id
        # Strictly filter out completed / excluded / prerequisite-passed quests!
        if matched_key is None and (pin.quest_id in suppressed_keys or eff_qid in suppressed_keys):
            continue

        is_act = matched_key is not None
        q_state = journal[eff_qid]["state"] if eff_qid in journal else "reference_candidate"
        stock_lines = _quest_stock_lines(store, eff_qid, journal)

        cinfo = chain_meta.get(eff_qid) or chain_meta.get(pin.quest_id)
        chain_lbl = (
            f"{cinfo['chain_group_label']} #{cinfo['chain_order']}/{cinfo['chain_total']}"
            if cinfo
            else ""
        )
        pin_nx, pin_ny = pin.nx, pin.ny
        pin_prec = pin.precision
        pin_lm_ko = pin.landmark_ko
        pin_src = pin.source_note
        override = quest_override_xy.get(eff_qid) or quest_override_xy.get(pin.quest_id)
        if override is not None:
            pin_nx, pin_ny, ov_lbl = override
            pin_prec = "user_bookmark"
            if ov_lbl:
                pin_lm_ko = f"{ov_lbl} (내 보정 좌표)"
            pin_src = "사용자 북마크 보정 좌표 · " + pin.source_note

        summary_full = f"[{chain_lbl}] {pin.summary_ko}" if chain_lbl else pin.summary_ko
        resolved = ResolvedMapPin(
            quest_id=eff_qid,
            title_ko=pin.title_ko,
            title_en=pin.title_en,
            giver=pin.giver,
            status=q_state,
            is_active=is_act,
            map_id=map_id,
            nx=pin_nx,
            ny=pin_ny,
            landmark_ko=pin_lm_ko,
            landmark_en=pin.landmark_en,
            precision=pin_prec,
            summary_ko=summary_full,
            stock_lines=stock_lines,
            source_note=pin_src,
            chain_label=chain_lbl,
        )
        if is_act:
            active_pins.append(resolved)
        else:
            ref_pins.append(resolved)

    active_pins.extend(extra_bookmarks)
    other_counts = {mid: len(qs) for mid, qs in other_maps_active.items() if qs}
    if active_pins:
        return active_pins, other_counts
    if include_reference_when_empty:
        return ref_pins, other_counts
    return [], other_counts
