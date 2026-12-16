"""Verified HUNGER expedition map quest guide & landmark coordinates for the `]` map overlay.

Rights & data hygiene (AGENTS.md & HUNGER Companion / community reference policy):
  - Original concise Korean summaries compiled from public factual walkthroughs
    (HUNGER Companion, TH.GL, Space4Games, MetaForge, eGamersWorld; checked 2026-12-16).
  - Zero copied images, zero scraped proprietary datasets, zero private API calls.
  - Landmark normalized coordinates (nx, ny in 0..1) were visually measured against the
    3 expedition maps (Jacques Bridge, Sarlat Farm, Sombre Forest) and distinguish:
      * 'exact_landmark' : verified specific building / camp / spring landmark
      * 'farm_zone'      : high-yield farming zone for collectible quest items
      * 'variable_spawn' : landmark whose exact spot shifts slightly per raid
  - Also merges the active profile's personal `HA_MapBookmark` entries when available.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any

from locres import norm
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


# Cross-checked main & exploration quest locations across the 3 expedition maps.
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
        quest_id="[메인] 스위트 씨 · 기묘한 목걸이",
        title_ko="특이한 목걸이",
        title_en="An Unusual Necklace",
        giver="스위트 씨",
        map_id="jacques_bridge",
        nx=0.380,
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
        quest_id="[메인] 피로 · 표본 채취",
        title_ko="물 떠보기 (자크 다리 샘)",
        title_en="Testing The Waters",
        giver="피로",
        map_id="jacques_bridge",
        nx=0.205,
        ny=0.765,
        landmark_ko="피로의 야영지 인근 샘 (상 루주 남서쪽)",
        landmark_en="Piro's Camp Spring",
        summary_ko=(
            "3개 맵의 샘물 표본을 모으는 퀘스트 중 자크 다리 구간입니다.\n"
            "상 루주 요새(Fort Sang Rouge) 남서쪽 'Piro's camp' 표기 부근 샘에서 "
            "자크 다리 샘물 표본을 채취해 반출하세요."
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
        nx=0.405,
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
        nx=0.340,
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
        nx=0.470,
        ny=0.895,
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
            "봉헌 초(Votive Candle) 목표를 진행합니다."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 피로 · 표본 채취",
        title_ko="물 떠보기 (사를라 강 샘)",
        title_en="Testing The Waters",
        giver="피로",
        map_id="sarlat_farm",
        nx=0.365,
        ny=0.760,
        landmark_ko="사를라 마을 남쪽 강 동편 샘",
        landmark_en="Sarlat River East Spring",
        summary_ko=(
            "3개 맵 샘물 채취 중 사를라 농장 구간입니다.\n"
            "사를라 마을 남쪽 강줄기를 따라 내려가며 동쪽 강변의 샘에서 "
            "사를라 농장 샘물 표본을 채취하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 피로 · 옛 시대의 보존물",
        title_ko="옛 보존물",
        title_en="The Preserves of Old",
        giver="피로",
        map_id="sarlat_farm",
        nx=0.600,
        ny=0.840,
        landmark_ko="뒤퐁 장제소 동쪽 지하 납골당(Undercroft)",
        landmark_en="Undercroft (East of Dupont Farrier)",
        summary_ko=(
            "남쪽 뒤퐁 장제소(Dupont Farrier) 동쪽 지하 통로(Undercroft)로 진입합니다.\n"
            "초입의 부술 수 있는 벽을 파괴하고 아래 작업대 방에서 보존된 손(Preserved Hand)을 "
            "획득해 안전 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 레이노 · 일기 챙기기",
        title_ko="일기 챙기기",
        title_en="Filthy François' Secret Diary",
        giver="레이노",
        map_id="sarlat_farm",
        nx=0.360,
        ny=0.790,
        landmark_ko="장제사 건널목 북서쪽 정찰병 야영지",
        landmark_en="Scout Camp (NW of Farrier's Crossing)",
        summary_ko=(
            "남서쪽 장제사 건널목(Farrier's Crossing) 북서쪽 정찰병 야영지에서 "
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
        nx=0.300,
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
        title_ko="물 떠보기 (어두운 숲 샘)",
        title_en="Testing The Waters",
        giver="피로",
        map_id="sombre_forest",
        nx=0.790,
        ny=0.460,
        landmark_ko="콘스탄티우스 감시탑 북쪽 샘",
        landmark_en="Spring North of Constantius Tower",
        summary_ko=(
            "3개 맵 샘물 채취 중 어두운 숲 구간입니다.\n"
            "동쪽 오몽 호수(Aumont Lake) 인근 콘스탄티우스 감시탑 바로 북쪽 샘에서 "
            "어두운 숲 샘물 표본을 채취해 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 레이노 · 은신처",
        title_ko="은신처",
        title_en="The Hide",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.220,
        ny=0.260,
        landmark_ko="북서쪽 협곡 외곽 (에티엔의 은신처)",
        landmark_en="NW Ravine (Captain Etienne's Hide)",
        summary_ko=(
            "어두운 숲 북서쪽 협곡(L자 지형 북동쪽 숲)에서 에티엔 대위의 은신처를 찾아 "
            "항해 일지(Logbook)를 회수합니다.\n"
            "※ 원정마다 정확한 캠프 위치가 소폭 변동될 수 있습니다."
        ),
        precision="variable_spawn",
    ),
    QuestMapPin(
        quest_id="[메인] 레이노 · 샤코 모자",
        title_ko="샤코",
        title_en="The Shako",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.590,
        ny=0.445,
        landmark_ko="보병 주둔지 · 북동쪽 숲길",
        landmark_en="Fusiliers Garrison / Forest Paths",
        summary_ko=(
            "에티엔의 흔적을 추적해 스페인식 샤코(Spanish Shako)를 회수하는 후반 임무입니다.\n"
            "단일 스폰 퀘스트 아이템이므로 획득 즉시 안전하게 탈출하세요."
        ),
        precision="variable_spawn",
    ),
    QuestMapPin(
        quest_id="[메인] 루이 · 음울한 진실",
        title_ko="암울한 진실",
        title_en="A Sombre Revelation",
        giver="루이",
        map_id="sombre_forest",
        nx=0.835,
        ny=0.535,
        landmark_ko="오몽 호수변 버려진 배 (Abandoned Boat)",
        landmark_en="Abandoned Boat (Aumont Lake Shore)",
        summary_ko=(
            "물가를 따라 버려진 배(Abandoned Boat) 지점으로 이동해 "
            "루이 어머니의 로켓(Locket)과 마지막 편지를 회수해 반출하세요."
        ),
        precision="exact_landmark",
    ),
    QuestMapPin(
        quest_id="[메인] 스위트 씨 · 길쭉한 녀석",
        title_ko="롱 보이",
        title_en="A Long Boy",
        giver="스위트 씨",
        map_id="sombre_forest",
        nx=0.590,
        ny=0.445,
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
        title_ko="애들 장난",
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
        quest_id="[탐험] 감시탑을 따라",
        title_ko="감시탑을 따라",
        title_en="Along The Watchtowers",
        giver="레이노",
        map_id="sombre_forest",
        nx=0.260,
        ny=0.370,
        landmark_ko="디오클레티아누스 · 갈레리우스 · 막시미아누스 · 콘스탄티우스 감시탑",
        landmark_en="Watchtowers (Diocletian / Galerius / Maximian / Constantius)",
        summary_ko=(
            "어두운 숲 사방의 4개 감시탑(디오클레티아누스·갈레리우스·콘스탄티우스·막시미아누스)을 "
            "순회 점검하는 탐험 임무입니다."
        ),
        precision="exact_landmark",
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
        nx=0.715,
        ny=0.545,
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
    # General character overlap fallback for noisy spaced uppercase OCR (e.g. 'J A C Q U E S B R I D G E')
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
    t_ko_c = norm(pin.title_ko.split("(")[0]).replace(" ", "")
    t_en_c = norm(pin.title_en).replace(" ", "")
    for akey in active_keys:
        ak_c = norm(akey).replace(" ", "")
        if t_ko_c and len(t_ko_c) >= 2 and t_ko_c in ak_c:
            return akey
        if akey in qnames.links:
            t = qnames.titles[qnames.links[akey]]
            if norm(t.get("en", "")).replace(" ", "") == t_en_c and t_en_c:
                return akey
            if norm(t.get("ko", "")).replace(" ", "") == t_ko_c and t_ko_c:
                return akey
    return None


def resolve_map_quest_pins(
    store,
    map_id: str,
    *,
    include_reference_when_empty: bool = True,
) -> tuple[list[ResolvedMapPin], dict[str, int]]:
    """Return prioritized map pins for `map_id` plus active quest counts on other maps.

    - Always shows all active (`in_progress` / `pinned`) quests for the active character on `map_id`.
    - Also includes the active character's personal `HA_MapBookmark` pins matching `map_id`.
    - If 0 active quests match `map_id` and `include_reference_when_empty=True`, returns reference
      pins on `map_id` marked `is_active=False` so the overlay remains informative.
    """
    if hasattr(store, "sync_external_changes"):
        store.sync_external_changes()
    qnames = QuestNames(store)
    journal = qnames.journal
    active_keys = {k for k, q in journal.items() if q["state"] in ACTIVE_QUEST_STATUSES}

    active_pins: list[ResolvedMapPin] = []
    ref_pins: list[ResolvedMapPin] = []
    other_maps_active: dict[str, set[str]] = {}

    for pin in QUEST_MAP_PINS:
        matched_key = _match_active_pin(pin, active_keys, qnames)
        if pin.map_id != map_id:
            if matched_key is not None:
                other_maps_active.setdefault(pin.map_id, set()).add(matched_key)
            continue
        is_act = matched_key is not None
        eff_qid = matched_key or pin.quest_id
        q_state = journal[eff_qid]["state"] if eff_qid in journal else "reference_candidate"
        stock_lines = _quest_stock_lines(store, eff_qid, journal)
        resolved = ResolvedMapPin(
            quest_id=eff_qid,
            title_ko=pin.title_ko,
            title_en=pin.title_en,
            giver=pin.giver,
            status=q_state,
            is_active=is_act,
            map_id=map_id,
            nx=pin.nx,
            ny=pin.ny,
            landmark_ko=pin.landmark_ko,
            landmark_en=pin.landmark_en,
            precision=pin.precision,
            summary_ko=pin.summary_ko,
            stock_lines=stock_lines,
            source_note=pin.source_note,
        )
        if is_act:
            active_pins.append(resolved)
        else:
            ref_pins.append(resolved)

    # Include user's personal HA_MapBookmark pins for this profile & map (when normalized or known dims)
    pid = store.active_profile_id
    try:
        bm_rows = store.db.execute(
            """SELECT bookmark_id, map_name, x_norm, y_norm, category, label, note, quest_id, item_id
               FROM HA_MapBookmark WHERE profile_id=? AND x_norm IS NOT NULL AND y_norm IS NOT NULL""",
            (pid,),
        ).fetchall()
    except Exception:
        bm_rows = []
    for r in bm_rows:
        bm_mid = identify_map_id_from_text(r["map_name"] or "")
        if bm_mid != map_id:
            continue
        nx, ny = float(r["x_norm"]), float(r["y_norm"])
        if not (0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0):
            continue
        bm_qid = r["quest_id"] or f"bookmark:{r['bookmark_id']}"
        is_act = bool(bm_qid in active_keys or (r["category"] == "quest"))
        active_pins.append(
            ResolvedMapPin(
                quest_id=bm_qid,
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
                summary_ko=(r["note"] or "파밍 지도에서 직접 저장한 개인 북마크입니다."),
                stock_lines=_quest_stock_lines(store, bm_qid, journal) if bm_qid in journal else (),
                source_note="사용자 개인 북마크 (HA_MapBookmark)",
            )
        )

    other_counts = {mid: len(qs) for mid, qs in other_maps_active.items() if qs}
    if active_pins:
        return active_pins, other_counts
    if include_reference_when_empty:
        return ref_pins, other_counts
    return [], other_counts
