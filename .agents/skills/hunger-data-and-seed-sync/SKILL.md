---
name: hunger-data-and-seed-sync
description: >-
  Use this skill when syncing or auditing HUNGER item drop locations, container loot
  probabilities, cosmetic/skin materials, crafting recipes, MetaForge build consensus,
  quest chains, or expedition map pins (`SYNC_ITEM_LOCATIONS.bat`, `SYNC_COSMETICS.bat`,
  `tools/metaforge_sync.py`, `games/hunger/data/*.json`).
---

# HUNGER 외부 가이드 · 시드 데이터 안전 동기화 절차

이 스킬은 아이템 획득처·컨테이너 확률, 외형(스킨)·제작 레시피, MetaForge 통계, 퀘스트·지도 핀 시드를 갱신할 때 사용합니다.

## 핵심 안전 원칙 (`AGENTS.md` 규칙 3 · 4 & 보안 가이드라인)
1. **로컬 개인화 테이블 6종 절대 보존 & 게임별 DB 격리**: `HA_UserProfile`, `HA_StashInventory`, `HA_UserQuestProgress`, `HA_EquipmentChecklist`, `HA_MapBookmark`, `HA_AppSetting`(및 `HA_UserSkill`, `HA_UserBuild`)은 외부 동기화 시 절대 초기화하거나 덮어쓰지 않습니다. 각 게임 팩 DB는 `db.owner_game_id`로 소유 게임을 검증하여 타 게임 시드나 백업이 혼입되지 않도록 차단합니다.
2. **영문 정규 키 기준 매핑 & 교차 엔진 DDL 호환**: 모든 연결은 `item_id`, `quest_id`, `skill_id` 기준이며 한글 번역명은 로컬라이제이션/별칭 레이어로 분리합니다. `HA_ItemDropSource` 등 마스터 테이블 Upsert는 Rust/Python 양측에서 동일하게 `INTEGER PRIMARY KEY AUTOINCREMENT` + `UNIQUE(item_id, source_kind, source_slug, map_id)` 제약을 사용합니다.
3. **봇 차단 · CAPTCHA 우회 금지 & 무네트워크 오프라인 검증 우선**: Cloudflare Turnstile 등 봇 인증에 막힐 경우 우회하지 않고 즉시 중단한 뒤, 사용자가 브라우저에서 `Ctrl+S`로 저장한 로컬 HTML 오프라인 임포트 모드를 안내합니다(저장한 원본 HTML은 Git에 커밋하지 않음). 자동 테스트 및 CI 검증은 항상 네트워크 요청이 0회인 오프라인 모드(`--from-dir`, `--analyze-only`)만 사용합니다.

## 1. 아이템 드롭 위치 · 채집 노드 · 컨테이너 확률 동기화

- **전체/증분 수집 및 시드 갱신 (`games/hunger/data/item_locations.json`)**:
  ```powershell
  .\.venv\Scripts\python.exe tools\sync_companion_item_locations.py --write-seed
  ```
  (또는 `SYNC_ITEM_LOCATIONS.bat` 실행)
- **특정 품목 심층 조사 (월드 루즈 스폰·상인·몬스터 드롭 포함)**:
  ```powershell
  .\.venv\Scripts\python.exe tools\sync_companion_item_locations.py --write-seed --item "위석"
  ```
- **오프라인 저장 HTML 반영 (네트워크 요청 0회 명시)**:
  `Import\아이템위치\` 폴더에 페이지 HTML을 저장한 뒤 아래처럼 `--from-dir` 오프라인 플래그로만 파싱합니다:
  ```powershell
  .\.venv\Scripts\python.exe tools\sync_companion_item_locations.py --from-dir "Import\아이템위치" --write-seed
  ```

## 2. 외형(스킨) 도안 및 직업 제작 재료 동기화

- **오프라인 `Import\companion_html\` HTML 우선 반영 (`games/hunger/data/profession_and_cosmetics.json`, 외부 요청 차단 시 `--offline-only` / 로컬 캐시 사용)**:
  ```powershell
  .\.venv\Scripts\python.exe tools\sync_companion_cosmetics.py --offline-only
  ```
  (라이브 웹 갱신이 필요할 때만 `SYNC_COSMETICS.bat` 수동 실행)

## 3. MetaForge 저부하 수집 및 합의 빌드 분석

- **캐시 재분석 (네트워크 요청 0회)**:
  ```powershell
  .\.venv\Scripts\python.exe tools\metaforge_sync.py --analyze-only
  ```
- **저부하 조건부(ETag) 동기화 + 로컬 마스터 DB 안전 갱신**:
  ```powershell
  .\.venv\Scripts\python.exe tools\metaforge_sync.py --sync-app-db
  ```
  - 출력 캐시(`%LOCALAPPDATA%\HungerLocalAssistant\metaforge\*`)는 로컬 전용이며 Git에 커밋하지 않습니다.

## 4. 신규 한글패치(순수 한글 / `한영 병기` 폴더·ZIP) & `HA_CanonicalDictionary` 동기화

- `locres.patch_sources()`는 `.zip`, 단일 `Game.locres`, 또는 **압축 해제된 패치 폴더**(예: `Downloads\Hunger 한글패치 - 12.23`)를 모두 읽기 전용으로 파싱합니다.
- 패치 반영 전 반드시 `sqlite3.Connection.backup()`으로 `%LOCALAPPDATA%\HungerLocalAssistant\backups\`에 백업을 생성하고, `Store.import_patch(path, mode="bilingual" | "ko")` 실행 후 `core.canonical_dictionary.sync_canonical_dictionary(db, propagate_to_catalog=True)`로 8대 엔티티(`item`, `quest`, `skill` 106종, `branch`, `profession`, `place`, `cosmetic`, `container`)의 UE5 `UTF-32-LE CRC32` 원문 해시 사전을 최신화합니다.
- 한영 병기 패치에서도 숙련 스킬명(`안목`, `기교`, `근접 전투`, `총기술`)처럼 원문 한글만 유지되는 도메인이 있으므로 항상 `ue_str_crc32(name_en)` 해시 매칭과 `split_bilingual_smart` 이중 경로를 함께 검증합니다.

## 5. 시드 JSON · `starter_items.json` · `game_spec.json` 변경 후 검증

`games/*/game_spec.json` 및 `games/*/data/*.json`(`starter_items.json`, `item_locations.json`, `profession_and_cosmetics.json`, `map_guides.json`, `quest_tips.json`, `growth_seed.json`, `quest_chains.json`)을 수정한 뒤에는 반드시 아래를 확인합니다:
1. JSON 유효성 및 UTF-8 인코딩, `starter_items.json` 모든 항목의 양수 기준가(`base_price > 0` 또는 `price > 0`)·스택(`max_stack >= 1`)·등급(`tier` 비어 있지 않음), `game_spec.json`의 선언적 `rules`(`has_characters`, `default_character_key`, `has_safe_pocket`, `death_safe_pocket_behavior`, `map_scale_meters`) 및 `capabilities`(`maps`, `growth`, `safe_pocket`, `characters`, `in_game_overlay`) 정합성, 정규화된 지도 좌표 범위(`0.0 <= x, y <= 1.0`), `growth_seed.json`의 `universal_must_picks`·`metaforge_archetypes`(5pt/티어 누적 관문, 선행 노드, 캡스톤 1개, `<= 91pt`) 규칙 무결성 확인
2. `build_tools/build_native_exe.py` 재빌드(`pa-app/build.rs`가 `games/*/data/*.json` 및 `web_ui/*`를 단일 `PlayAssistant.exe` 내부에 Zlib 임베딩함!) 후 `dist\PlayAssistant.exe --smoke-test --game <hunger|tarkov|tactical_fps>` 3종 모두 신규 빈 DB에서 시드 가격·카탈로그가 정상 적재되는지 검증
