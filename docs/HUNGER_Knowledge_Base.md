# HUNGER 프로젝트 지식 베이스 (v1.0)

- 조사일: 2026-12-14 KST
- 기준: Early Access, Hotfix 2 (2026-12-10, Steam Build 27261870)
- 목적: 교전, 생존, 파밍, 퀘스트, 숙련도, 설정 질문에 답하기 전 확인하는 기준 문서.
- 사용자 프로필: 가브리엘(Gabriel), 스캐빈저(Scavenger). PC는 Ryzen 5 5600X, Radeon RX 9060 XT 16GB, DDR4 48GB(혼용), FHD 240Hz로 이전에 알려진 구성. 변경 여부 확인 필요.
- 상태: 웹 조사 결과에 기반한 요약이며 직접 인게임 실험은 수행하지 않음. 숫자와 번역명은 클라이언트 우선.

## 00. 답변 시 적용 규칙 (프로젝트 운영 지침)

1. 질문을 교전/PvE/아이템/퀘스트/직업/숙련도/설정/패치 중 분류하고 해당 항목 ID를 먼저 읽는다.
2. 현재 사용자 스크린샷, 완료 퀘스트, 보유량, 장비, 캐릭터, 플레이 목적을 확인한다. 과거 정보가 현재에도 동일하다고 단정하지 않는다.
3. 공식 최신 패치와 문서 기준 버전을 비교한다. 변경 가능성이 높은 수치, 가격, 티어, 퀘스트 수량, 드롭률은 실시간 확인한다.
4. 충돌이 있으면 최신 공식 패치 > 현행 인게임 툴팁/직접 확인 > 빌드가 명시된 데이터베이스 > 복수 공략 > 개인 경험 순으로 판단한다. 동일한 DB를 재인용한 여러 사이트는 독립 검증으로 세지 않는다.
5. 모순되는 정보는 숨기지 말고 기존 팁 ID, 변경 내용, 근거, 적용 여부를 제시한다. 불명확한 번역명은 영문 원문으로 매핑한다.
6. 인벤토리 질문에서는 아이템별 유지/판매/버림/사용을 구분한다. 현재/후속 퀘스트, 직업 재료, 다음 출격 보급, 판매 가치/칸을 순서대로 확인한다. 아이템 이름이 안 보이면 단정하지 않는다.
7. 단순 질문에는 내부 검토 과정을 장황하게 반복하지 않는다. 충돌이 있는 경우에만 '기존 기준과 달라진 점'을 설명한다. 정확한 출처와 패치 날짜가 필요한 경우 명시한다.
8. 신규 자료를 반영할 때 버전과 조사일을 올리고 변경 로그를 기록한다. 패치 전 팁은 삭제하지 않고 구버전/무효로 표기한다. 실제 파일 업데이트는 사용자 요청 또는 파일 편집이 가능한 경우에 수행한다.
9. 핵, 설정 파일 악용, 무한 소비 버그, 맵 밖/잠금 우회 등은 유효한 팁으로 분류하지 않는다. 정상적인 인게임 옵션 및 조작만 권장한다.

### 신뢰도
- S: 공식 공지로 확인. A: 인게임 데이터/툴팁 또는 버전이 명시된 데이터 기반. B: 여러 공략 또는 실전 일반 원칙. C: 단일 개인 경험/미검증/테스트 권장. X: 패치로 무효 또는 제외. 아래 등급은 현재 조사 범위의 판단이며 사이트 자체의 공식 인증이 아니다.

## 01. 패치 우선 확인 (PATCH)

| ID | 변경 | 적용 |
|---|---|---|
| PATCH-01 S | 12/3 얼리 액세스, 12/5 Hotfix 1, 12/10 Hotfix 2 | 11월 베타 정보는 보조 자료로만 사용 |
| PATCH-02 S | 창 돌진 거리 축소, Auster 피해 감소 | 기존 사거리/원콤/티어 추천 재검증 |
| PATCH-03 S | 전반적 무기 교체 시간 증가, Pistol Quickdraw/Open Scabbard 보너스 하향 | 공격받는 도중 연속 교체에 의존하지 않기 |
| PATCH-04 S | 퀘스트 Missive 판매가 감소, 제작법/외형 도안/무기 스폰율 감소 | 과거 돈벌이 기대값이나 드롭 수치 그대로 쓰지 않기 |
| PATCH-05 S/X | 음식·음료 미차감 버그 및 The Pit, Backwood Mill 잠금방, Undercroft 출구 비정상 진입 수정 | 악용 방법 제외 |
| PATCH-06 S | 서버 크래시, 퀘스트 완료 오류, 연결 끊김 관련 개선 | 해결 완료 단정 금지; 재발 시 버전·로그·상황 확인 |

근거: [S01–S03]. 공식 노트는 Auster 변경을 소폭 하향이라고만 설명하므로 비공식 피해량 48→36 같은 수치는 현행 아이템별 검증 전 채택하지 않는다.

## 02. 교전 (PVP)

### 출격 준비
- PVP-01 [B] 총기와 근접 무기를 각자 역할이 겹치지 않도록 구성한다. 주무기 장전, 해당 탄종, 보조무기, 회복제/방어구 복구품, 음식과 음료를 확인한다. 예비 장비는 창고에 둔다. [S04,S05]
- PVP-02 [B] 전투 전 이동 자원과 공격 자원을 모두 남긴다. Stamina는 이동 위주, Energy는 근접 공격·방어 위주 자원이다. 돌진/회피 등 정확한 개별 비용은 툴팁 확인. [S04,S06]
- PVP-03 [B] 퀘스트 완료나 고가 아이템 반출이 목적이면 교전 회피가 합리적이다. 승리해도 보급 비용과 제3자 개입 위험을 따져야 한다.

### 총기·근접 전환
- PVP-04 [B] 상대를 발견하면 엄폐와 후퇴 경로를 먼저 확인한다. 유리한 거리에서 사격 후 다른 각으로 움직인다. 같은 머리 높이·같은 위치에서 반복적으로 얼굴을 내밀지 않는다. [S05,S07]
- PVP-05 [B] 상대의 발사/재장전 구간을 이용해 거리를 조절한다. 상대가 보조 총기를 갖고 있을 수 있으므로 재장전=무조건 안전으로 보지 않는다. [S04,S05]
- PVP-06 [B] 무기 전환은 엄폐에서 한다. 배낭 속 무기를 장착하는 것과 이미 장착한 슬롯 간 전환은 다르다. Hotfix 2 이후 전환 애니메이션을 과소평가하지 않는다. [S01,S08]
- PVP-07 [B] 근접은 방향·거리·타이밍 싸움이다. 상대 공격 방향에 맞춰 짧게 방어하고, 패링이 성공해 빈틈이 생기면 반격한다. 막기 유지와 무분별한 연타는 Energy를 소모한다. 강공격은 빗나가면 취약하다. [S04,S06]
- PVP-08 [C] R로 근접 공격 취소(페인트)를 할 수 있다는 공략이 있다. 현재 키 설정/동작 검증 후 이용한다. 상대의 선방어를 유도하되 무한 무료 취소라고 단정하지 않는다. [S06]
- PVP-09 [C] 베타 커뮤니티 기본 입력: 좌클릭 약공격, 휠 위 찌르기, 휠 아래 내려치기, 좌클릭 홀드 강공격. 무기와 사용자 키 설정별 확인. 무기마다 유리한 공격 방향이 다르다. [S09]
- PVP-10 [C] 히트마커 색상과 방어구 파괴 아이콘으로 상대 상태를 추정할 수 있다는 공략이 있다. 색과 희귀도 대응표가 정확한지 현행 클라이언트에서 확인하기 전에는 숫자로 체력을 계산하지 않는다. [S06]
- PVP-11 [B] 팀에서는 사선과 근접 휘두름이 겹치지 않도록 분산한다. 아군 피해가 가능한 상황을 전제로 하고, 정확한 배율은 확인 필요. [S06]

### 교전 후 및 제3자
- PVP-12 [B] 킬 후에는 즉시 전리품을 열지 않는다. 주변 확인→엄폐에서 회복/장전/방어구 복구→수색→이탈. 전투 소음은 다른 플레이어를 부른다. [S07]
- PVP-13 [B] 시체/상자 수색은 출입구와 접근 방향을 볼 수 있는 쪽에서 진행한다. 스쿼드는 한 명이 경계하고 한 명이 수색하는 방식이 유리하다. [S07]
- PVP-14 [B] 적이 여럿이거나 불리한 거리, 빈 자원, 탄 부족, 회복 불가 상태이면 싸움을 끊는다. 교전의 목적은 킬 수가 아니라 안전한 반출이다.
- PVP-15 [C] 장비를 교체하면 방어구가 즉시 충전된다는 국내 게시글은 현재 버전 및 정상 동작 미검증. 추천 루틴에서 제외한다. [S10]

### 가브리엘 (GAB)

| ID | 능력 | DB 기준 | 적용 |
|---|---|---|---|
| GAB-01 A | Charge, Lv3 | 달리기 속도 +6% | 거리 조절, 후퇴, 측면 접근 |
| GAB-02 A | Line Infantry, Lv6, Q | 15초간 원거리 피해 25% 감소 | 사격 교환이 예상될 때 미리 사용, 근접 피해까지 감소한다고 간주 금지 |
| GAB-03 A | Sadist, Lv9, E | 15초간 가한 피해의 30% 회복 | 실제로 피해를 줄 수 있는 타이밍에 사용. 즉시 회복기/무적기가 아님 |

근거 [S11]. 추천 운용은 Q로 원거리 교환의 위험을 줄이고, E로 공격 기회가 확실한 구간에 회복을 노리는 방식. 두 능력은 항상 동시에 쓸 필요 없음. 방어구 피해·PvE 피해 포함 여부, 쿨다운, 적용 방식은 인게임 확인. 레벨과 능력 활성 여부 확인 후 안내.

## 03. 몬스터/PvE (PVE)

- PVE-01 [B] 일반 몬스터는 근접 위주로 처리하면 탄약과 총성 노출을 아낄 수 있다. 머리 공격 경직을 노리되 공격 실패 시 후퇴할 자원을 남긴다. [S09,S12,S13]
- PVE-02 [C] 여러 몬스터가 붙으면 안전한 공간으로 분리한다. 베타 글의 구체적 어그로 해제 거리나 헤드 연속 경직 보장은 현행 재검증 필요. [S12]
- PVE-03 [B] 광역 근접은 좁은 공간/아군 인접 시 위험하다. 다수를 한 번에 처리하려는 시도보다 개별 처리, 시야 확보 우선.
- PVE-04 [B] 강한 몬스터나 던전은 소모품과 소요 시간, 목표 아이템의 반출 가치를 비교한다. 처치가 목적이 아닌 경우 우회 가능.

## 04. 아이템 파밍/판매 (LOOT)

### 우선순위

| ID | 우선순위 | 행동 |
|---|---|---|
| LOOT-01 | 최우선 | 현재 미완료 퀘스트의 필요품, 희소한 선행 퀘스트품, 지도/퀘스트 전용 열쇠 |
| LOOT-02 | 매우 높음 | 본인에게 필요한 회복품, 방어구 복구품, 맞는 탄종, 더 좋은 가방/장비 |
| LOOT-03 | 높음 | 미등록 도안·제작법, 금/은/던전 열쇠, 자신의 직업 재료, 유용한 음식 |
| LOOT-04 | 가변 | 높은 판매가 또는 스택으로 가치가 올라가는 귀중품 |
| LOOT-05 | 낮음 | 필요 없는 저가 단품, 남아도는 저등급 장비, 무관한 재료 |

근거 [S14,S15,S16]. 이 순위는 기본 전략이며 상황에 따라 달라진다(탈출 직전인지, 체력이 부족한지 등). 가방 공간 부족 시 무조건 희귀도가 낮은 것을 버리지 않는다. 새로 얻은 장비는 안전한 상황에서만 장착 검토.

### 가치 계산 (LOOT-06 B)
- 기본 순판매가/칸 = 실제 상인 매입 단가(동화) × 현재 수량 / 차지하는 인벤토리 칸.
- 스택이 합쳐질 수 있는지, 장비/아이템 크기, 현재 스택 잔여 용량을 고려한다.
- 100 Copper = 1 Silver 기준. 예: 같은 1칸이라면 77동×9=693동, 340동×1=340동이므로 전자가 판매가가 높다(예시 수치, 특정 현행 아이템 아님).
- 퀘스트 대체 비용과 제작·실사용 가치가 판매가보다 큰 경우 판매가 비교에서 제외한다. 상인별 실가격 확인. [S14,S17]

### 컨테이너별 탐색 (LOOT-07 B)

| 필요한 것 | 우선 탐색 대상 |
|---|---|
| 음식/음료 | 식료품 바구니, 주방, 관련 통/양조 시설 |
| 밀가루 | Flour Sack(수색 대상 포대) |
| 달걀 | Chicken Coop |
| 귀중품 | 벽찬장, 보석함, 옷장, 금고 |
| 의료 | 의사 가방, 의료 상자, 관련 약품 컨테이너 |
| 탄약/총 | 탄약 상자, 무기 상자 |
| 직업 재료 | 직업 전용 채집 노드 및 해당 재료 컨테이너 |
| 열쇠/편지/기타 | 현장 시체/안장, 책상/선반, 잠긴 상자 등 |

- LOOT-08 [B/C] 상자 외 선반·책상·마차·말 시체·마당의 바닥 스폰도 살핀다. 단, 베타 목격 사례는 드롭 보장이 아니며 위험 대비 효율 판단. [S12]
- LOOT-09 [B] 지도/아이템 DB에서 필요한 아이템의 컨테이너를 역검색한다. 1 in X 수치는 표본/DB 버전과 스폰 방식에 의존하므로 확정 드롭으로 읽지 않는다. [S15,S18]
- LOOT-10 [B] 미등록 Schema/Recipe는 샤토에서 사용/등록 가능 여부부터 검토한다. 중복 등록품은 판매 후보. [S14]
- LOOT-11 [B/C] 열쇠는 현재 진행 목적에 맞춰 사용. 금/은/전용 열쇠는 성급히 판매하지 않는다. Bronze Key 사용처도 퀘스트 우선. 특정 잠긴 방/상자 기대값은 아직 통계 검증 불가. [S14,S16,S19]
- LOOT-12 [B] Lockbox를 얻었다면 보호 슬롯 허용 품목 및 크기를 확인하고 희귀 퀘스트/열쇠/도안을 우선 검토. 보관 슬롯 자체의 조건은 현행 확인. [S08,S14]

## 05. 꼭 보관할 퀘스트품 (QUEST)

아래는 스토리 퀘스트 우선 체크리스트. 완료한 퀘스트는 제외하고 후속/반복 퀘스트와 제작 사용처가 남았는지 확인. 전부를 영구 보관하라는 뜻 아님. [S15,S18,S19,S20]

| 영문 아이템 | 기본 목표 수량 | 관련 퀘스트/유의 |
|---|---:|---|
| Flour | 10 | Making Dough. Flour Sack 자체는 컨테이너명일 수 있음 |
| Fresh Egg | 5 | Gardon's Gambit (가르동의 책략) |
| Longboy | 1 | A Long Boy (롱보이) |
| Thin Mead / Tavern Wine | 각 3 | Sweet Lubrication |
| Charcoal | 15 | Last Embers |
| Thick Branch | 2 | Child's Play |
| Damp Rag / Tallow Balm / Saltpetre | 5 / 10 / 20 | Bare Necessities |
| Heavy Ammunition | 10 | Bearing Arms. 실전 탄약도 별도 확보 |
| Glass Vial / Sealed Bloodbag / Silver Dish | 각 1 | Under the Skin. Bloodbag 등급은 현행 확인 |
| Seamstress Needle | 최소 5 | Under the Skin 및 추가 사용처 확인 |
| Arsenic / Bezoar / Hartshorn | 1 / 3 / 2~3 | Of Blight and Bezoars. Hartshorn은 출처 불일치, 일단 3 보관 후 확인 |
| Opium / Opium Pipe / China Bowl | 각 1 | A Touch of Bribery |
| Dreg Head / Waif Head | 각 10 | Tissue and Blood |
| Bloat Spine / Shambler Hand | 각 5 | Tissue and Blood |
| Brute Foot / Drooler Jaw | 각 1 | Tissue and Blood |
| Bronze Key | 1 이상 | A Gift for the Giver 등. 추가 필요 확인 |

- QUEST-01 [A/B] MetaForge Needed Items는 완료된 퀘스트를 체크하면 미완료 필요품을 추적할 수 있다. 일회성/반복 분리. 12/14 조사 당시 27종 스토리 품목과 반복 포함 88종으로 표시되지만 수치는 바뀔 수 있다. [S15]
- QUEST-02 [B] 반복 퀘스트용은 해당 퀘스트를 실제 수행하는 경우에만 계획 수량을 남긴다. 예: Woodchips 40, Distilled Water 4, Grey Ham 5, Doll Toy 1, Impeccable Twine 3. [S19,S20]
- QUEST-03 [C] 이전 사용자 퀘스트명(가르동의 책략, 가브로슈 가족, 롱보이, 감시탑을 따라, 또렷하게 보기)은 진행 상태가 바뀔 수 있음. 가르동의 책략과 롱보이는 위 영문과 대응하는 것으로 보이나 나머지는 한글패치 원문 매핑/현재 스크린샷 확인 후 답변한다.
- QUEST-04 [B] 판매 전 확인 URL: https://metaforge.app/hunger/needed-items (스토리/반복), https://metaforge.app/hunger/database (제작/상점/드롭). 보조 안전판매 목록 [S21]은 현재 DB 버전 기준일 뿐, 사용자 개인 직업/보급 필요를 판단하지 못한다.

## 06. 음식과 출격 보급 (FOOD)

- FOOD-01 [A/B] 음식은 단순 회복품이 아니라 재장전, 수색, 자원 관련 버프를 제공할 수 있다. 출격 목적과 맞는 효과를 선택하고 퀘스트 제출용 음식은 따로 둔다. [S22,S23]
- FOOD-02 [A] 재장전 속도 버프 DB 예시: Mouldy Baguette +10%/4분, Fresh Baguette +15%/8분, Fougasse Bread +20%/12분, Spiced Bread +25%/20분, Brioche +30%/30분. 현재 인게임 툴팁 확인. [S22]
- FOOD-03 [C] 음식 버프와 숙련도 버프가 단순 합산되는지, 동일/다른 버프 중첩 여부 및 지속시간 덮어쓰기 규칙은 검증되지 않음. 15%+25%=40% 실제 시간 절감으로 단정하지 않는다. [S23]
- FOOD-04 [B] 가브리엘 교전용은 재장전 및 이동/자원 유지 효과를 검토하고, 파밍용은 수색 및 이동 효과를 검토한다. 음식 종류별 구체 추천은 DB 조회.
- FOOD-05 [B] 회복/방어구 복구는 각각 다른 필요 자원이다. 소량 피해에 고급 회복제를 낭비하지 않는 방식으로 준비하되 긴박하면 생존 우선.

## 07. 탈출·솔로 운영 (EXT)

- EXT-01 [B] 활성 탈출구 접근→약 30초의 카운트다운→열기구 상호작용이 기본. 타이머 후 가만히 기다리는 것으로 충분하다고 가정하지 않는다. [S06,S24,S25]
- EXT-02 [B] 붉은 Deadsmoke는 별개의 파티가 탈출 구역에 함께 있는 경고라는 설명이 일치한다. 붉은 연기가 없더라도 주변에 적이 없다는 뜻이 아니다. 베타 게시글의 100m/자동 탈출 세부조건은 별도 확인. [S25,S26]
- EXT-03 [B] 지도에 익숙하지 않다면 남은 시간 약 7~10분을 탈출 이동 여유로 계획하는 것이 실용적(절대 규칙 아님). 마지막 열기구에 목숨을 걸지 않는다. [S27]
- EXT-04 [B] Jacques Bridge의 Fort Sang Rouge, 던전 입출구, 활성 탈출구는 접촉 가능성이 큰 구역으로 본다. Sombre Forest에서는 시야 제한, Sarlat Farm에서는 개활지 노출에 특히 유의. [S05]
- EXT-05 [B] 단독 플레이는 목표 1~3개를 정하고 완료/필요품 확보 후 반출한다. 이미 충분한 보상이 있으면 고위험 장소를 추가로 들르지 않는다.
- EXT-06 [C] 탈출 범위 밖으로 나가면 카운트다운이 서서히 되돌아간다는 공략이 있으나 현행 UI 확인 필요. [S06]

## 08. 숙련도 및 스캐빈저 (BUILD/PROF)

- BUILD-01 [A/B] 5계열: Cunning(수색/은신), Martial(총기), Arms(근접), Physiology, Survival. 정확한 노드·선행조건·비용은 플래너/인게임 조회. [S28,S29]
- BUILD-02 [B] 가브리엘 초반 파밍/퀘스트용으로 Cunning의 Sling(추가 무기), Alternate Escape(막판 비밀 탈출구), Discerning(수색 식별 속도)를 후보로 둔다. 고정 필수 빌드는 아님. [S08,S28,S29]
- BUILD-03 [B] 교전 중심이면 주무기와 직접 연계되는 Martial/Arms, 자원 회복 및 생존 노드를 검토. 무기 전환 노드는 12/10 하향 반영. 구체 포인트 배분은 현재 레벨·남은 포인트·무기 확인 후 결정.
- BUILD-04 [A/C] Cunning Fox Foot은 발소리 감소, Sensitive Hearing은 적 발소리 증가 계열. DB마다 수치 표기 방식(배율/퍼센트)이 불일치하는 사례 있으므로 효과 방향만 채택하고 현행 수치 확인. [S28,S29,S30]
- PROF-01 [A] Scavenger는 금속·직물을 채집하고 가공하는 직업. 전용 채집 노드 및 가공으로 숙련을 올리고 상위 등급을 배운다. 단순 일반 아이템 루팅만으로 숙련이 오른다고 단정하지 않는다. [S31,S32]
- PROF-02 [A] 레시피 해금 단계 DB: 1 Lead Bar/Bolt of Burlap Cloth, 75 Copper Bar/Bolt of Linen Cloth, 150 Iron Bar/Bolt of Cotton Cloth, 225 Silver Bar/Bolt of Fine Wool, 300 Gold Bar/Bolt of Silk Cloth. 재료 수량 및 훈련 비용/상한은 현행 확인. [S31,S33]
- PROF-03 [B] 현재 숙련 구간 재료를 우선 확보하고, 실제 가공에 사용할 재료만 보관. 채집 노드 지도와 직업 DB에서 위치 확인. Outfitter 등 조합은 현재 보유한 두 번째 직업과 제작 수요를 보고 평가.

## 09. 사운드 (AUDIO)

- AUDIO-01 [B] 헤드폰 스테레오로 시작. 게임 내 효과음이 음악/대사에 묻히지 않도록 설정. 음악을 줄이는 것은 발소리 청취에 도움이 되지만 음악 자체가 소리의 실제 감지 거리를 바꾸지는 않는다. [S34,S35]
- AUDIO-02 [추천 실험값] Master 60~80%, Sound Effects 100%, Music 0~10%, Dialogue 30~50%, Voice/팀 음성 50~80%. 메뉴 실제 명칭과 슬라이더 존재 여부 확인, 전체 음량은 편안한 수준으로 조절. 이 값은 측정된 최적값이 아니다.
- AUDIO-03 [추천 실험] Windows 공간음향·가상 7.1·헤드셋 자체 서라운드를 우선 끄고 순수 스테레오 테스트. 방향 판단이 실제로 좋아지는 경우에만 하나씩 켠다. 이중 공간화/강한 EQ 금지. 발소리를 위해 큰 총성까지 위험하게 증폭하지 않는다.
- AUDIO-04 [B] 달리기/교전/상자 수색/문/몬스터 및 주변 환경음은 모두 정보를 줄 수 있다. 수색 전 잠시 멈춰 소리를 확인하고 팀 콜을 짧게 유지한다. [S27,S35]
- AUDIO-05 [C] 커뮤니티는 적 발소리 음량이 낮거나 공간 오클루전이 일관적이지 않다고 보고했다. 정확히 8dB 낮다는 주장은 단일 분석으로 공식 확인 아님. 무음=안전으로 해석하지 않으며 사운드 설정만으로 완전 해결을 보장하지 않는다. [S36,S37]
- AUDIO-06 [B] 발소리 감소/증폭 숙련이 실제 청취에 영향을 줄 수 있음. Sensitive Hearing은 후반 노드이므로 포인트 기회비용 평가. [S29,S30]

## 10. 그래픽 및 프레임 (GFX)

목표: 선명한 적 식별, 화면 회전 중 지글거림 감소, 낮은 입력지연, 안정적인 1% low. 이전에 알려진 PC(RX 9060 XT 16GB, Ryzen 5600X, FHD 240Hz)를 기준으로 한 **테스트 시작값**, 실제 FPS 측정값 아님. Destructoid의 테스트는 동일 GPU이나 CPU 5700X, RAM 32GB라 성능 동일 보장 불가. [S34,S35,S38,S39]

| 항목 | 우선 테스트 | 대안 |
|---|---|---|
| 해상도/3D Resolution | 1920×1080 / 100% | GPU 한계일 때만 낮춤 |
| 화면 모드 | 전체화면 또는 경계 없는 창 | 실제 프레임타임 비교 |
| 게임 FPS 제한 | 90 또는 120 중 안정 유지 가능한 값 | 60/144 등 실측으로 조정 |
| 메뉴 FPS 제한 | 60 | 30 |
| Motion Blur | Off | 유지 |
| FOV | 90부터 | 95~100 비교(원거리 표적 작아짐) |
| AMD FSR | Off(네이티브) | GPU 한계면 Quality, 지원 시 FSR 4 테스트 |
| Frame Generation | Off | 경쟁 교전에서는 우선 끔 |
| AA Type | TAA, 또는 TSR 순차 테스트 | FXAA 비교: 선명하지만 이동 시 계단/반짝임 증가 가능 |
| AA Quality | High 등 가용 옵션 | 성능에 따라 조정 |
| Global Illumination | SSGI 등 가벼운 공식 옵션 | 실내 가시성·프레임 비교 후 Lumen 검토 |
| Shadows | Medium | Low |
| Textures | High | Epic은 VRAM/프레임타임 실측 후 |
| Reflections / Effects | Low~Medium | Medium~High |
| Level of Detail | Medium~High | 프레임과 원거리 가시성 비교 |
| Post Processing | Low~Medium | 가시성 및 프레임 확인 |

- GFX-01 [B] 오픈베타 자료에는 Lumen/SSGI(CACAO), TSR/TAA/FXAA, FSR과 프레임 생성 옵션이 등장한다. 현재 EA 메뉴 표기 및 지원 옵션 확인. [S35]
- GFX-02 [B] FPS를 올리기 위해 모든 옵션을 Low로 낮추지 않는다. 그림자·조명·반사·효과 등부터 조절하고 텍스처와 시야 관련 옵션은 가시성 우선. [S34,S38]
- GFX-03 [추천 실험] 회전 시 지글거림 해결 순서: 네이티브 100%→업스케일/FG 끄기→TAA와 TSR 비교→FXAA 비교→FSR Quality 필요성 판단. 드라이버 강제 샤프닝/중복 후처리를 끄고 한 항목씩 바꾼다. TAA/TSR은 고스팅·흐림을 만들 수 있으므로 둘 다 실측/관찰 필요.
- GFX-04 [추천 실험] AMD Software에서 AFMF, Radeon Boost, 강제 샤프닝 등을 우선 비활성화하고 기준 측정. FreeSync는 모니터 지원 시 시험. Anti-Lag는 지원 및 안정성 확인 후 비교. 강제 옵션이 정상적인 게임 지원 설정보다 우선하지 않도록 한다.
- GFX-05 [추천 실험] GPU 사용률이 계속 높으면 조명/해상도 등을 조절한다. GPU 사용률이 낮은데 FPS가 떨어지면 CPU/메모리/엔진/서버 등 구분 필요. RAM 혼용은 잠재 변수일 뿐 현재 HUNGER 지연의 원인으로 단정하지 않는다.
- GFX-06 [추천 실험] 동일 장소·동일 이동 경로에서 60~90초씩 3회 측정(평균 FPS, 1% low, 프레임타임, GPU 사용률, 회전 시 노이즈). 샤토와 탐험은 부하가 다르니 분리한다. 한 옵션씩 바꾸고 셰이더 캐시/첫 로딩 영향 주의.
- GFX-07 [C] Reddit의 그림자/조명 수정, 개별 UE 콘솔·설정 파일 조작 등의 체감은 재현 확인 없음. 경쟁 게임의 가시성 제한을 우회하는 변경이나 게임 파일 수정은 추천하지 않음. [S40]

## 11. 충돌/불확실성 기록 (CONFLICT)

| ID | 주제 | 처리 |
|---|---|---|
| C01 | 베타 총기/창 사거리·무기 전환 | Hotfix 2 우선. 이전 수치 보류 |
| C02 | Hartshorn 2개 vs 3개 | 두 퀘스트 가이드 불일치. 3개 임시 보관, 실제 퀘스트 확인 |
| C03 | Fresh Baguette 버프 + 숙련도 합산 | 합산 여부 미검증, 수치 단정 금지 |
| C04 | 방어구 교체 즉시 완충 | 개인 팁 미검증, 추천 제외 |
| C05 | FXAA 추천 vs 회전 시 지글거림 | 같은 GPU의 기사 세팅은 출발점일 뿐. 사용자 증상에는 TAA/TSR도 비교 |
| C06 | 발소리 음량 차이 수치 | 공식 확인 없음. 플레이어 경험만 인정 |
| C07 | 탈출 Deadsmoke 거리/자동 탈출 | 공식 별개 파티 조건 우선; 거리·마지막 순간 자동 탈출 조건 확인 |
| C08 | 숙련도 DB의 배율/퍼센트 혼동 | 인게임 설명 우선 |
| C09 | 무기 티어/판매가/스폰 확률 | 최신 데이터 조회 없이는 절대 티어·수치 단정 금지 |
| C10 | 스캐빈저 분류가 일부 사이트에서 제작 직업으로 표기 | 공식 가이드의 금속·직물 채집 역할과 현행 DB를 우선 |

## 12. 출처 인덱스

아래 URL은 2026-12-14 웹 검색에서 확인한 자료. 기사/커뮤니티는 비공식이며 같은 데이터 원본을 재인용할 수 있음. 출처의 문장을 복제하지 않고 핵심 사실 및 독자적 적용 원칙만 기록했다.

- S01 (S) 공식 Hotfix 2, 2026-12-10: https://store.steampowered.com/news/app/1752080/view/684147072684785871 ; 전문 미러 https://steamdb.info/patchnotes/27261870/
- S02 (S) 공식 Steam 공지 모음/Hotfix 1: https://steamcommunity.com/app/1752080/allnews/
- S03 (S) 공식 Early Access 공지, 2026-12-03: https://store.steampowered.com/news/app/1752080/view/678516304865397741
- S04 (B) Combat: https://hungers.wiki/guides/combat/
- S05 (B) PvP, 2026-12-07: https://hungers.wiki/guides/pvp-guide/
- S06 (B/C) 30 Tips, 2026-12-09: https://hungergame.online/guide/30-advanced-tips
- S07 (B/C) PvP beginner tips, 2026-12-04: https://gamesror.com/games/hunger-tips-and-tricks-for-beginner-pvp
- S08 (B) 한국어 입문: https://hungermap.wiki/ko/guides/beginners-guide/
- S09 (C) 국내 근접 가이드(베타): https://gall.dcinside.com/mgallery/board/view/?id=hungernapolen&no=810&page=1
- S10 (C) 국내 방어구 교체 주장: https://gall.dcinside.com/mgallery/board/view/?id=hungernapolen&no=1119&page=1
- S11 (A, DB) Gabriel: https://metaforge.app/hunger/living/gabriel ; https://wikily.gg/hunger/characters/gabriel
- S12 (C) 국내 파밍 가이드(베타 경험, 12/3): https://gall.dcinside.com/mgallery/board/view/?id=hungernapolen&no=1214&page=20
- S13 (C) 국내 파산 방지: https://gall.dcinside.com/mgallery/board/view/?id=hungernapolen&no=1864&page=1
- S14 (B) Sell vs Keep, 12/8: https://hungers.wiki/guides/sell-vs-keep/
- S15 (A, DB) Needed Items: https://metaforge.app/hunger/needed-items
- S16 (C) 국내 입문/경제 팁: https://gall.dcinside.com/mgallery/board/view/?id=hungernapolen&no=1109&page=1
- S17 (A/B) 경제, 12/10 확인: https://beforethehunger.com/en/guides/making-money/
- S18 (A, DB) 아이템/컨테이너: https://metaforge.app/hunger/database ; https://metaforge.app/hunger/database/containers/flour-sack
- S19 (B) Destructoid 퀘스트, 12/3: https://www.destructoid.com/all-quest-items-and-keys-in-hunger/
- S20 (B) 퀘스트 체크리스트: https://space4games.com/en/games-en/hunger-what-to-keep-items-for-quests-guide/ (12/6 갱신, 베타 빌드 기반); https://hunger-game.wiki/guides/hunger-quest-items (12/13)
- S21 (A, DB) 안전 판매 목록: https://hunger.th.gl/db/keep/keep_safe_to_sell
- S22 (A, DB) 음식/의약품: https://wikily.gg/hunger/consumables
- S23 (B) 음식 효과: https://hunger-game.wiki/guides/hunger-food-guide
- S24 (B) 탈출: https://hunger-guide.wiki/guides/hunger-how-to-extract
- S25 (B) 공식 Missive XIII 요약: https://hunger-expedition.com/guides/extraction/index.html
- S26 (B) 탈출/Deadsmoke: https://hunger-game.wiki/guides/hunger-extraction-guide
- S27 (B) 최신 고급 팁, 12/13: https://hungers.wiki/guides/advanced-tips/
- S28 (A, DB) 숙련도 플래너: https://metaforge.app/hunger/masteries?l=hugo ; https://hunger-companion.com/mastery
- S29 (A, DB) 숙련도 한국어: https://hungermap.wiki/ko/masteries/
- S30 (A, DB; 배율 표기 주의) 숙련도: https://beforethehunger.com/en/mastery/planner/ ; https://wikily.gg/ko/hunger/mastery/cunning
- S31 (A, 빌드 27261870) Scavenger: https://beforethehunger.com/en/professions/scavenger/
- S32 (가이드) 직업: https://www.hunger-companion.com/guide ; https://mobalytics.gg/gamebase/profile/phaseshifter/guides/hunger-complete-professions-guide
- S33 (A, DB) Scavenger 레시피: https://hunger.th.gl/db/professions/profession_scavenger ; https://hunger.wikitactics.com/professions/scavenger/
- S34 (B) FPS/오디오 가이드, 12/4: https://hunger-game.wiki/guides/hunger-best-settings
- S35 (B) 한국어 설정: https://hungermap.wiki/ko/guides/system-requirements-best-settings/
- S36 (C) 발소리 분석 주장: https://www.reddit.com/r/GOODFUNHUNGER/comments/1yehj3z/enemy_footsteps_in_hunger_are_mixed_8_db_below/
- S37 (C) 오디오 경험: https://www.reddit.com/r/GOODFUNHUNGER/comments/1ybzw72/how_is_the_audio_design/
- S38 (B) Destructoid 동일 GPU 설정 테스트, 12/3: https://www.destructoid.com/best-hunger-graphics-settings-for-no-lag-and-max-fps/
- S39 (B) 설정 가이드: https://tech.sportskeeda.com/gaming-news/best-graphics-settings-hunger-how-get-max-fps
- S40 (C) Reddit 그림자: https://www.reddit.com/r/GOODFUNHUNGER/comments/1y7tikm/fix_for_shadows_and_lighting_is_this_placebo/
- S41 (추가 조사 후보) PvP 영상 12/11: https://www.youtube.com/watch?v=oS8XAe6wPsw ; 팁 영상 https://www.youtube.com/watch?v=knqTSpM5NZQ (검색 결과만 확인, 전체 영상 직접 시청하지 않음)
- S42 (DB 포털, 한국어) https://metaforge.app/hunger/ko

## 13. 변경 로그

- v1.0 / 2026-12-14: Hotfix 2 기준 조사. 교전/가브리엘/파밍/퀘스트/직업/오디오/그래픽/탈출/충돌 검사 정책 작성.
- 다음 갱신: 새로운 공식 패치, 사용자 인게임 확인, 실제 FPS 테스트 결과 또는 퀘스트 진행 변경 시.
- 미해결: 전체 아이템 가격 및 드롭 확률 스냅샷 미구축, 현행 전체 키 바인딩·무기별 정확 수치·실제 버프 중첩·정확 탈출 타이밍·오디오 실측 미검증. 한글패치 파일의 실제 용어는 이번 조사에서 직접 대조하지 않음.
