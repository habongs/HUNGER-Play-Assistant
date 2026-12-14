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
