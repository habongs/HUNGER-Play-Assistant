# Local Assistant v3.3.0 데이터베이스 (`Database/`)

실행 앱은 기존 v0.2~v0.8.2 SQLite 파일(`%LOCALAPPDATA%\HungerLocalAssistant\hunger.sqlite3`)을 그대로 열며, **`migrations.py`가 버전별 트랜잭션(v1~v5)으로 안전하게 이관**합니다. **마스터 SQL(`00_HungerAssistant_Schema_Master.sql`) 전체를 개인 DB에 수동 실행하지 마십시오.**

## 1. 안전한 버전별 SQLite 이관 정책 (`migrations.py`)

- 이관 전 자동 타임스탬프 백업(`hunger.sqlite3.bak_YYYYMMDD_HHMMSS`, SQLite 온라인 백업 API 사용) 및 `PRAGMA integrity_check` 수행
- 버전별 명시적 트랜잭션(`BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK`) 및 재실행 멱등성 보장
- 중간 버전 실패 시 롤백 및 사전 백업 자동 복원
- 기존 개인 기록(`stock`, `preferences`, `quest_state`)은 **최초 1회만 기존 프로필(`is_legacy=1`)로 보존**하며 매핑 불가 행도 유지
- **Migration v4 (`v0.7.1`)**:
  - `HA_InventoryChange`, `HA_raids`, `HA_professions`, `HA_recipe_jobs`에 `profile_id`를 추가해 캐릭터별 완전 격리(단일 프로필이면 해당 프로필 귀속, 다중 프로필이면 `profile_id=0`으로 보존해 중복 복사 방지)
  - 이미 v3까지 이관된 DB에서 누락된 카탈로그 `HA_QuestObjective`를 멱등 백필(기존 `submitted_qty`·`manual_confirmed`·`conflict_flag`·재고 무변경)
  - `HA_UserProfile`의 주/보조 직업을 `HA_professions`에 비파괴 동기화
- **Migration v5 (`v0.8.3`)**:
  - 스토리 퀘스트 순서·선행 관계 마스터 테이블 `HA_QuestChain`(5개 NPC 스토리 48종: 영문·한글패치·HUNGER Companion 별칭·순서·지역·출처 메타데이터), `HA_QuestPrerequisite`(비순환 선행 DAG 47간선), 복합 인덱스 2종(`IDX_HA_QuestChain_GiverOrder`, `IDX_HA_QuestPrereq_Prereq`), 및 뷰 `HA_V_QuestChainProgress`를 추가하고 시드(`quest_chain_seed.py`)를 멱등 업서트합니다(개인화 테이블 무변경).
- 외부/시드 동기화는 검토된 로컬 시드(`HA_Skill`, `HA_SkillPrerequisite`, 미수정 프리셋 `HA_Build`, `HA_QuestChain`, `HA_QuestPrerequisite`)에만 적용하고 **개인화 테이블은 절대 덮어쓰지 않음**

## 2. 런타임 DB 객체 현황 (`HA_` 테이블 / `HA_V_` 뷰)

| 영역 | 객체명 | 저장 내용 및 역할 |
|---|---|---|
| **기존 호환 (10종)** | `items`, `aliases`, `loc_keys`, `stock`, `preferences`, `settings`, `history`, `translation_history`, `quest_state`, `loot_sources` | v0.2~v0.6.1 호환 카탈로그·번역 이력·설정·기존 백업 테이블 |
| **이관·프로필 (4종)** | `HA_SchemaMigration`, `HA_UserProfile`, `HA_StashInventory`, `HA_ProfilePreference` | 버전 이력, 다중 캐릭터 프로필(동일 캐릭터 중복 생성 지원), 프로필별 `stash`/`bag` 및 계정 공용 `shared_stash`(`profile_id=0`, `shared_usable` 확인 시에만 합산), 프로필별 개인 목표·보호·제작법 |
| **퀘스트·체인·목표·이력 (6종)** | `HA_QuestObjective`, `HA_UserQuestProgress`, `HA_UserObjectiveProgress`, `HA_QuestChangeLog`, `HA_QuestChain`, `HA_QuestPrerequisite` | 퀘스트 목표 정의(`collect`/`submit`/`hold`/`interact`, `consumable`), 프로필별 상태(`in_progress`/`pinned`/`satisfied`/`ready_to_turn_in`/`completed`/`excluded`/`unknown`/`reference_candidate`), 목표별 요구·제출·게임진행도·충돌 플래그, 검토·되돌리기 변경 로그, 48개 스토리 퀘스트 체인 순서·별칭(`HA_QuestChain`) 및 선행 DAG(`HA_QuestPrerequisite`) |
| **성장 가이드 (6종)** | `HA_Skill`, `HA_SkillPrerequisite`, `HA_Build`, `HA_BuildStep`, `HA_UserSkill`, `HA_UserBuild` | 비전투 숙련·규칙 로컬 시드(출처·확인일·빌드·권한·검증 상태 포함), 선행 조건, 프로필별 편집 가능 빌드(이름·색상·순서·목표 랭크), 현재 랭크·활성/비교 빌드 |
| **인터랙티브 지도 (2종)** | `HA_MapBookmark`, `HA_map_pins` | 프로필별·층별·분류별(`quest`/`item`/`container`/`key`/`extract`/`bookmark`) 인터랙티브 마커(퀘스트/아이템 연결·메모) 및 기존 호환 `HA_map_pins` |
| **재고·경제 기록 (5종)** | `HA_InventoryChange`, `HA_quotes`, `HA_raids`, `HA_professions`, `HA_recipe_jobs` | 프로필별 재고 동기화 되돌리기 이력(`profile_id`), 공용 상인 단가(`HA_quotes`), 프로필별 출격 손익·직업·제작법 연결(`profile_id`, 미분류 기존 기록 `profile_id=0` 보존) |
| **외형·샤토 제작 (4종 · v2.5.0)** | `HA_CosmeticSchema`, `HA_CosmeticRequirement`, `HA_CraftingRecipe`, `HA_CraftingRequirement` | 캐릭터별 외형(스킨) 도안 발견·레벨업 해제·제작 완료 상태 및 필요 재료(`HA_Cosmetic*`), 9개 직업 5등급 샤토 제작/정제 레시피·`[` 스캔 저장 재료(`HA_Crafting*`, 외부 동기화 비대상·`INSERT OR IGNORE` 시드 보존) |
| **AI 코파일럿·커스텀 아이템 (2종 · v2.9.0)** | `HA_CustomItem`, `HA_AiActionLog` | 사용자·AI가 자연어로 추가한 미등록 패치 아이템 및 커스텀 별칭(`HA_CustomItem`, 외부 `items_db.json` 재동기화 시 `reapply_custom_items`로 100% 보존), AI 명령 실행 전 상태 스냅샷·감사 로그 및 1클릭 LIFO 되돌리기(`HA_AiActionLog`) |
| **아이템 드롭·스폰 좌표 (2종 · v3.5.0 / v4.4.0 확장)** | `HA_ItemDropSource`, `HA_ItemSpawnPoint` | 컨테이너·채집·월드 배치·던전 열쇠 스폰(`key_spawn`) 드롭 확률(`%`/`1/N`·요구 직업) 및 `4096×4096` 정규화 층별(`floor_id`) 맵 스폰 좌표(`HA_V_ItemBestDropSource` 뷰 제공) |
| **통합 4개국어 정규 데이터 딕셔너리 (1종 · v4.0.1 / v4.8.29 확장)** | `HA_CanonicalDictionary` | 8대 비대사 도메인(`item`/`quest`/`skill`/`branch`/`place`/`profession`/`cosmetic`/`container`)의 불변 영문 원문(`name_en`) + UE5 `source_hash`(`UTF-32-LE CRC32`) + `(locres_ns, locres_key)` + 현행 한글(`name_ko_current`) + 간체중문(`name_zh`) + 일본어(`name_ja`) + `한글 (English)` + 역대 한패 별칭(`aliases_json`) 통합 4개국어 사전 (개인화 테이블 무변경) |
| **런타임 뷰 (5종)** | `HA_V_ProfileStockSummary`, `HA_V_ActiveObjectiveNeeds`, `HA_V_BuildNextSteps`, `HA_V_QuestChainProgress`, `HA_V_ItemBestDropSource` | 프로필 재고+사용가능 공용분 요약, 활성 퀘스트·목표 일괄 조회, 빌드 다음 투자 단계 조회, 프로필별 스토리 퀘스트 체인 진행 현황 조회, 아이템별 최우선 획득처 조회 |

`test_schema.py`는 런타임의 모든 `HA_` 테이블 및 `HA_V_` 뷰 DDL이 `Database/00_HungerAssistant_Schema_Master.sql`과 정확히 일치하는지 자동 검증합니다.

## 3. 복합 인덱스 및 쿼리 계획 검증 (`benchmark_db.py`)

| 인덱스 | 대상 컬럼 | 용도 |
|---|---|---|
| `IDX_HA_UserQuest_ProfileStatus` | `HA_UserQuestProgress(profile_id, status)` | 활성 프로필 진행 퀘스트 일괄 조회 |
| `IDX_HA_UserObj_ProfileStatus` | `HA_UserObjectiveProgress(profile_id, status)` | 활성 목표 상태·충돌 조회 |
| `IDX_HA_QuestObj_ItemQuest` | `HA_QuestObjective(item_id, quest_id)` | 아이템별 연관 퀘스트 조회 |
| `IDX_HA_QuestObj_QuestItem` | `HA_QuestObjective(quest_id, item_id)` | `HA_V_ActiveObjectiveNeeds` 뷰 조인(풀스캔 제거) |
| `IDX_HA_Stash_ProfileItemLoc` | `HA_StashInventory(profile_id, item_id, location)` | 프로필·공용 재고 일괄 조회 |
| `IDX_HA_BuildStep_Order` | `HA_BuildStep(build_id, step_order)` | 빌드 투자 순서 조회 |
| `IDX_HA_MapBookmark_ProfileMap` | `HA_MapBookmark(profile_id, map_key, category)` | 인터랙티브 지도 레이어·프로필 필터 |
| `IDX_HA_InvChange_ProfileUndone` | `HA_InventoryChange(profile_id, undone)` | 프로필별 최근 재고 동기화 되돌리기 조회 |
| `IDX_HA_Raids_Profile` | `HA_raids(profile_id, id)` | 프로필별 출격 일지 최신순 조회 |
| `IDX_HA_QuestChain_GiverOrder` | `HA_QuestChain(giver, chain_group, chain_order)` | NPC별 스토리 퀘스트 체인 순서 조회 |
| `IDX_HA_QuestPrereq_Prereq` | `HA_QuestPrerequisite(prereq_quest_id, quest_id)` | 선행 퀘스트 DAG 역탐색·후행 판별 |
| `IDX_HA_CosmeticSchema_CharStatus` | `HA_CosmeticSchema(character_key, status)` | 활성 캐릭터 외형(스킨) 상태별 조회 |
| `IDX_HA_CosmeticReq_Item` | `HA_CosmeticRequirement(item_id, schema_id)` | 아이템 호버·슬롯 판정 시 스킨 재료 배치 조회 |
| `IDX_HA_CraftingRecipe_ProfTier` | `HA_CraftingRecipe(profession, min_skill_level)` | 장착 직업별 현재/다음 등급 레시피 조회 |
| `IDX_HA_CraftingReq_Item` | `HA_CraftingRequirement(item_id, recipe_key)` | 아이템별 제작/정제 재료 매핑 배치 조회 |
| `IDX_HA_AiActionLog_ProfileUndone` | `HA_AiActionLog(profile_id, undone, log_id)` | 프로필별 최근 AI 적용 내역 조회 및 1클릭 LIFO 되돌리기 |
| `IDX_HA_CanonDict_TypeHash` | `HA_CanonicalDictionary(entity_type, ue_source_hash)` | `Game.locres` 가져올 때 UE5 `StrCrc32` 원문 해시 기준 비대사 엔티티 자동 매칭 |
| `IDX_HA_CanonDict_TypeEn` | `HA_CanonicalDictionary(entity_type, name_en)` | 한영 병기 `(English)` 불변 원문 앵커 기반 고속 역검색 |

---

## 4. 격리 로컬 분석 캐시 DB (`metaforge_intel.sqlite3` · v3.2.0~v3.3.0) & 비파괴 로컬 DB 최신화

MetaForge 저부하 수집기(`core/metaforge_collector.py`)와 고신뢰 합의 분석 엔진(`core/metaforge_analyzer.py`)은 개인 `hunger.sqlite3`를 보호하기 위해 별도 로컬 SQLite 파일(`%LOCALAPPDATA%\HungerLocalAssistant\metaforge\metaforge_intel.sqlite3`, Git 미포함)에 `HA_MF_` 접두사 테이블 **14종**과 인덱스 **7종**을 격리 관리합니다.

| 객체명 | 저장 내용 및 역할 |
|---|---|
| `HA_MF_HttpCache`, `HA_MF_SyncRun` | 24시간 TTL 도메인별 로컬 HTTP 응답·`ETag`/`Last-Modified` 조건부 캐시(404 `robots.txt` 캐시 포함) 및 동기화 실행 이력 |
| `HA_MF_Item`, `HA_MF_MasteryTree`, `HA_MF_MasteryNode`, `HA_MF_Living` | MetaForge HUNGER 아이템 DB(774종), 숙련 5계열 트리·106개 노드(영문/한국어 설명·선행 조건), 캐릭터 6인 참조 캐시 |
| `HA_MF_Quest`, `HA_MF_QuestNeededItem`, `HA_MF_DropSource` *(v3.3.0)* | 전체 99개 퀘스트(스토리 48·일간 32·주간 12·월간 7, 영문/한국어 설명·목표 단계), 퀘스트 필수 아이템 88종, 컨테이너 개봉당 드롭률(`perOpening`) 80종 |
| `HA_MF_Map`, `HA_MF_MapPin` *(v3.3.0)* | 탐험 지도 3종(`sarlat-farm`, `jacques-bridge`, `sombre-forest`) + 다층 던전 3종 메타데이터·랜드마크·비전투 물류 마커 9,616핀(`is_combat=1` 몬스터/보스 마커는 분석·API·UI에서 자동 제외) |
| `HA_MF_Build`, `HA_MF_Loadout`, `HA_MF_ConsensusSnapshot` | 커뮤니티 숙련 빌드·로드아웃 상세 슬롯 원천 캐시 및 품질 검증·Wilson 95% 합의 분석 스냅샷(JSON/Markdown) |

- **비파괴 로컬 DB 최신화 (`core/metaforge_db_sync.py`, `tools/metaforge_sync.py --sync-app-db`)**: `AGENTS.md` 규칙 3에 따라 6종+ 개인화 테이블(`HA_UserProfile`, `HA_StashInventory`, `HA_ProfilePreference`, `HA_UserQuestProgress`, `HA_UserObjectiveProgress`, `HA_MapBookmark`, `HA_CustomItem` 등)과 기존 한글패치 번역명(`ko`)·`loc_keys`를 절대 초기화하거나 덮어쓰지 않으며, 마스터 참조 데이터(`items` 시세/스택/신규 패치 품목, `HA_QuestChain` 연계 중복 없는 퀘스트 태그, 지도별 컨테이너 밀집도가 반영된 `loot_sources` 드롭률 80종, `HA_QuestObjective`)만 안전하게 최신화합니다.

---

## 5. Phase 0 외부 마스터 설계 영역 (참조용)

`Database/00_HungerAssistant_Schema_Master.sql` 1절의 외부 마스터 10종(`HA_Item`, `HA_ItemLocalization`, `HA_WeaponSpec`, `HA_ArmorSpec`, `HA_Quest`, `HA_QuestRequirement`, `HA_ProfessionRecipe`, `HA_ContainerDrop`, `HA_MapPin`, `HA_SyncLog`) 및 3절의 설계 뷰 3종(`HA_V_QuestDeficit`, `HA_V_LootDecision`, `HA_V_EquipmentChecklistSummary`)은 향후 허가된 외부 동기화 연동용 설계 스키마로 유지됩니다.

## 6. 스키마 변경 규칙

1. 모든 자체 테이블은 `HA_` 접두사, 뷰는 `HA_V_` 접두사를 유지합니다.
2. 영문 정규 키(`item_id`, `quest_id`, `objective_id`, `skill_id`, `build_id`)를 사용하고 한글 번역명·패치 별칭은 분리합니다.
3. 스키마 변경 시 반드시 `migrations.py`, `Database/00_HungerAssistant_Schema_Master.sql`, `Database/README.md`, `README.md`, `test_schema.py`를 동시에 동기화합니다.
4. 개인 `.sqlite3` 파일 및 자동 백업 `.bak_*` 파일은 절대 Git에 커밋하지 않습니다.
