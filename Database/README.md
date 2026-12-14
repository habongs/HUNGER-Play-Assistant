# Local Assistant v0.3.0 데이터베이스

실행 앱은 기존 v0.2 SQLite 파일을 그대로 엽니다. 아래 Phase 0의 프로필·뷰와 앱의 실제 재고 테이블은 별도 설계입니다. 개인 DB에 마스터 SQL 전체를 수동 적용할 필요가 없습니다.

| 런타임 객체 | 저장 내용 |
|---|---|
| 기존 10개 | `items`, `aliases`, `loc_keys`, `stock`, `preferences`, `settings`, `history`, `translation_history`, `quest_state`, `loot_sources` |
| `HA_InventoryChange` | 동기화 묶음별 창고·가방, 품목 ID, 이전 수량과 시각, 새 수량과 UTC 시각, 입력 종류, 자동 여부, 취소 여부 |
| `HA_quotes`, `HA_raids` | 품목·상인별 마지막 관측 단가, 출격별 지도·결과·수입·비용 |
| `HA_professions`, `HA_recipe_jobs` | 직업별 레벨, 등록한 제작법 ID와 직업의 연결 |
| `HA_map_pins` | PNG SHA-256별 픽셀 좌표, 장소명, 품목 ID |

신규 6개 테이블은 마스터 SQL 5절과 동일합니다. 동기화 이력은 앱 시작 시, 경제와 지도 테이블은 각 도구를 처음 사용할 때 생성됩니다. `test_schema.py`는 SQL과 런타임의 차이를 검사합니다. 마스터 SQL에는 기존 설계 16개와 새 테이블 6개, 기존 뷰 3개가 있습니다. 기존 10개 테이블은 `store.py`와 `planner.py`가 관리합니다.

- 재고는 `stock(id, place)`에 총량을 저장합니다. 행이 없으면 미확인이고 0은 확인한 값입니다. 자동 반영에서 관찰하지 않은 행은 변경하지 않습니다.
- 개인 데이터는 아이템 재수입 때 삭제하지 않습니다. 비활성 ID는 자동 인식과 추천에서 제외합니다.
- 변경 묶음 적용과 취소는 쓰기 트랜잭션 안에서 이전 수량과 시각을 확인합니다. 충돌 시 묶음 전체를 보류합니다.
- 원본 이미지와 OCR 원문은 SQLite에 남기지 않습니다. 로컬 파일 경로·재고·개인 이력은 Git에서 제외합니다.

아래는 초기 웹 설계 자료입니다. 외부 동기화와 프로필 기반 뷰는 Python 앱의 실행 경로에 연결하지 않았습니다.

---

# Database 명세 및 로컬-외부 동기화 정책 (`Database/`)

본 폴더는 **HUNGER Play Assistant**의 로컬 SQLite 데이터베이스 마스터 스키마 및 동기화 규칙을 관리합니다.

---

## 1. 데이터베이스 이원화 원칙 (Master vs Personal)

외부 패치(Hotfix)로 시세·퀘스트 수량·장비 스펙이 수시로 바뀌더라도 **내 창고 보유량·완료 퀘스트·장비 체크리스트·맵 북마크가 절대 유실되지 않도록** 테이블을 두 영역으로 엄격히 분리합니다.

| 영역 | 테이블 목록 | 갱신 주체 | 동기화 동작 |
| :--- | :--- | :--- | :--- |
| **외부 마스터 DB (10종)** | `HA_Item`, `HA_ItemLocalization`, `HA_WeaponSpec`, `HA_ArmorSpec`, `HA_Quest`, `HA_QuestRequirement`, `HA_ProfessionRecipe`, `HA_ContainerDrop`, `HA_MapPin`, `HA_SyncLog` | 외부 동기화 스크립트 / 로컬 한패 임포터 | **Upsert(갱신)** — 최신 패치 데이터로 자동 업데이트 |
| **로컬 개인화 DB (6종)** | `HA_UserProfile`, `HA_StashInventory`, `HA_UserQuestProgress`, `HA_EquipmentChecklist`, `HA_MapBookmark`, `HA_AppSetting` | 사용자 본인 (UI 조작) | **영구 보존** — 외부 동기화 시 절대 초기화·덮어쓰기 금지 |
| **스마트 판단 뷰 (3종)** | `HA_V_QuestDeficit`, `HA_V_LootDecision`, `HA_V_EquipmentChecklistSummary` | SQLite View (실시간 계산) | 마스터 + 개인화 데이터를 조인해 파밍 판단 즉시 산출 |

---

## 2. 핵심 루팅 판단 로직 (`HA_V_LootDecision`)

창고 보유량(`owned_qty`)과 미완료 퀘스트/직업/사용자 목표 합계(`total_target_qty`)를 비교하여 6단계 상태를 자동 판정합니다.

| 판정 코드 (`loot_action`) | 의미 | UI 안내 예시 |
| :--- | :--- | :--- |
| `MUST_LOOT` | 목표 수량 > 창고 보유량 (`deficit_qty > 0`) | **필수 획득** (보유 3 / 필요 5 · 2개 부족) |
| `STASH_SUFFICIENT` | 창고 보유량 ≥ 목표 수량 (이미 충족!) | **창고 충분 — 먹지 말기 / 남으면 판매** |
| `KEEP_PINNED` | 사용자가 수동으로 `ALWAYS_KEEP` 고정 | **고정 보관** (개인 지정) |
| `HIGH_VALUE_SELL` | 퀘스트/목표 불필요하지만 1칸 가치 티어 `S`/`A` | **고가 판매용** (칸성비 우수) |
| `SELL_PRIORITY` | 사용자가 `SELL` 지정 | **판매 우선** |
| `SKIP_IGNORED` / `OPTIONAL_OR_SKIP` | 불필요 + 저가치 또는 무시 지정 | **패스 (버리기)** |

---

## 3. 비공식 한글 패치 3중 매핑 구조 (`HA_ItemLocalization`)

외부 사이트(MetaForge, HUNGER Companion, TH.GL)의 영문·한국어 번역명과 유저 비공식 한글 패치(`EA_1.0_51749` 및 수정판 등)의 인게임 번역명이 서로 다를 수 있습니다.

- 모든 테이블의 기본 키(PK)는 **영문 정규 키(`item_id`)**를 사용합니다.
- `HA_ItemLocalization`에서 `source_type`으로 출처별 번역명을 분리 보관합니다:
  - `kr_patch`: 기본 비공식 한글패치(`Game.locres` 로컬 파싱)
  - `kr_patch_mod`: 파생/수정판 한글패치
  - `metaforge_ko`: MetaForge 한국어 DB
  - `alias`: 사용자 줄임말·오타·초성 검색 키(`chosung_key`)
- UI는 `HA_UserProfile.preferred_lang` 설정(기본값 `kr_patch`)에 따라 인게임에서 보이는 한글패치 이름 그대로 표시하고 검색합니다.

---

## 4. 스키마 변경 규칙 (DuksanBI 스타일 준수)

1. 모든 자체 테이블은 `HA_` 접두사, 뷰는 `HA_V_` 접두사를 유지합니다.
2. 새 테이블·컬럼·뷰를 추가할 때는 반드시 `Database/00_HungerAssistant_Schema_Master.sql`에 반영하고, 루트 `README.md`의 **데이터베이스 객체 현황** 섹션을 동시에 업데이트합니다.
3. 개인 창고 데이터 백업은 `data/backup/personal_state.json`으로 내보내기/가져오기하여 PC 간 이동 시 복원합니다 (`.db` 바이너리는 Git 커밋 금지).
