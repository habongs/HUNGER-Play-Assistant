# 변경 이력

## v3.3.0 — 2026-12-22

### MetaForge 퀘스트(99종 한/영)·컨테이너 드롭률(80종)·탐험 지도(3종 + 던전 3종 · 비전투 9,616핀) 수집 확장 & 안전 비파괴 로컬 DB 최신화
- **저부하 MetaForge 퀘스트·필수 아이템·탐험 지도 수집 확장 (`core/metaforge_collector.py`, `core/metaforge_analyzer.py`)**:
  - `metaforge.app`과 `api.metaforge.app` 도메인별 `robots.txt` 캐싱(RFC 9309, 404 결과 포함 24시간 TTL 캐싱)과 5개 신규 격리 테이블(`HA_MF_Quest`, `HA_MF_QuestNeededItem`, `HA_MF_DropSource`, `HA_MF_Map`, `HA_MF_MapPin` — 총 14테이블 · 7인덱스)을 추가했습니다.
  - 기존 24시간 캐시를 재사용하면서 단 8회 추가 저부하 요청(`≥3.5s` 간격)만으로 **퀘스트 99종(스토리 48 · 일간 32 · 주간 12 · 월간 7, 한국어 설명·목표 단계 포함)**, **퀘스트 필수 아이템 88종 & 컨테이너 개봉당 드롭률 80종**, **탐험 지도 3종(`사를라 농장`·`자크 다리`·`어두운 숲`) + 다층 던전 3종(`The Undercroft` 3층 · `Jacques Folly` 1층 · `The Pit` 2층)의 총 11,856핀 중 비전투 마커 9,616핀**(탈출구 38 · 잠금문 78 · 퀘스트 지점 161 · 채집 노드 1,263 · 루팅 상자 6,497; `AGENTS.md` 2항에 따라 몬스터/보스 2,240핀 자동 제외)을 수집하며, 재실행 시 네트워크 요청 `0회`를 검증했습니다.
  - `consensus_report.json` / `consensus_report.md`에 **8장(퀘스트 99종 & 핵심 파밍 컨테이너 순위)**과 **9장(탐험 지도 3종 · 던전 3종 비전투 물류 요약)**을 추가했습니다.
- **안전 비파괴 로컬 플레이 어시스턴트 DB 최신화 (`core/metaforge_db_sync.py`, `tools/metaforge_sync.py`, `RUN_METAFORGE_ANALYZER.bat`)**:
  - `sync_metaforge_to_local_assistant_db()`를 신설해 `HA_UserProfile`, `HA_StashInventory`, `HA_ProfilePreference`, `HA_UserQuestProgress`, `HA_UserObjectiveProgress`, `HA_MapBookmark`, `HA_CustomItem` 등 **모든 개인화 테이블과 기존 한글패치 번역명(`ko`)·`loc_keys`를 100% 보존**하면서 마스터 참조 정보(`items` 시세/스택/신규 774종, `HA_QuestChain` 영문명 대조로 중복 없는 퀘스트 태그, `HA_MF_MapPin` 컨테이너 분포가 결합된 `loot_sources` 80종, `HA_QuestObjective`)만 안전하게 최신화합니다.
  - `RUN_METAFORGE_ANALYZER.bat`이 기본으로 `--sync-app-db`를 실행하도록 연결해 더블클릭 1회로 최신 수집·합의 분석·로컬 DB 최신화를 완료할 수 있습니다.
- **로컬 REST API & 웹 UI 지도 비전투 레이어·1클릭 DB 최신화 (`core/api_platform_mixin.py`, `local_api.py`, `web_ui/api.js`, `web_ui/app.js`, `web_ui/views/quests_map_view.js`, `web_ui/views/growth_view.js`, `web_ui/styles.css`, `build_tools/build_exe.py`)**:
  - `GET /api/metaforge/maps/<map_id>`(비전투 핀 전용), `GET /api/metaforge/quests`, `POST /api/metaforge/sync`(`sync_app_db: true`)를 추가하고, 웹 `퀘스트 & 지도` 탭에 토글형 MetaForge 비전투 물류 레이어(`▲ 탈출구`·`✦ 잠금문`·`● MF 퀘스트`·`❖ 채집 노드`, MetaForge 출처 링크 포함)와 `캐릭터 & 성장` 탭의 `[저부하 갱신 & DB 최신화]` 버튼을 통합했습니다.

## v3.2.0 — 2026-12-22

### MetaForge 저부하 HUNGER 데이터 수집기 & 고신뢰 빌드 공통점 합의 분석 엔진
- **저부하 MetaForge 공개 데이터 수집기 & 격리 SQLite 캐시 (`core/metaforge_collector.py`)**:
  - `https://metaforge.app/robots.txt` 준수, 강제 요청 간격(`3.5초±0.5초`, CLI 최소 하한 `3.0초`, 분당 15회 이하), 정직한 커스텀 `User-Agent`, 선택 `X-API-Key`, 조건부 요청(`If-None-Match`/`ETag` · `304`), `429 Retry-After` 지수 백오프, anti-bot/CAPTCHA 감지 시 무우회 즉시 중단, 24시간 TTL 로컬 SQLite 캐시를 적용했습니다.
  - SvelteKit `__data.json` 경량 JSON 엔드포인트를 활용해 총 ~21회 초경량 요청만으로 전체 아이템 DB(774종), 숙련 5계열 106노드(영문+한국어 설명), 커뮤니티 숙련 빌드 전 페이지(97건), 로드아웃(14건) 및 장비 포함 상세 슬롯을 수집하며, 재실행 시 캐시 적중으로 네트워크 요청 `0회`를 유지합니다.
  - 모든 수집 캐시와 합의 스냅샷은 개인 `hunger.sqlite3`와 완전히 분리된 `%LOCALAPPDATA%\HungerLocalAssistant\metaforge\metaforge_intel.sqlite3`(`HA_MF_*` 9테이블)에 로컬 저장되며 Git에 절대 커밋되지 않습니다(`AGENTS.md` 규칙 3·4 준수).
- **품질 검증 · 중복 제거 · Wilson 95% 신뢰 합의 분석 엔진 (`core/metaforge_analyzer.py`)**:
  - 미완성 초안(<25pt)·과다 배분(>91pt)·선행 스킬(`requires`)·누적 티어 해금(티어당 5pt)·Tier 8 캡스톤 초과 위반 빌드를 자동 필터링하고, Jaccard 유사도 `≥0.90` 유사 중복 및 단일 작성자 도배(캐릭터당 최대 2건)를 제거합니다.
  - 규칙 정합성·추천수 로그 가중치·완성도·패치 최신성을 반영한 Kish 유효 표본크기(`n_eff`) 기반 **Wilson 95% 신뢰 하한**으로 ① 전 빌드 공통 비전투 핵심 코어(`CORE`/`HIGH`/`COMMON`/`NICHE`) 및 만렙 vs 1pt 가성비 경유 판별, ② 캐릭터(Living 6인)별 공통점 및 특화 스킬(Lift), ③ 비전투 4종 아키타입별 공통 뼈대, ④ 비전투 동시 채택 시너지 쌍(Lift·조건부 확률), ⑤ 로드아웃 비전투 보급품(가방·방어구·의약품·식량·수리도구·열쇠·락박스) 공통점을 산출합니다(`AGENTS.md` 2항 준수: 전투 계열 `Arms`/`Martial` 및 무기 피해량 계산 추천 제외, MetaForge 출처 표기).
- **독립 CLI 실행기 · 로컬 REST API & 웹 `캐릭터 & 성장` 탭 연동 (`tools/metaforge_sync.py`, `RUN_METAFORGE_ANALYZER.bat`, `core/api_platform_mixin.py`, `local_api.py`, `web_ui/api.js`, `web_ui/app.js`, `web_ui/views/growth_view.js`)**:
  - `RUN_METAFORGE_ANALYZER.bat` 또는 `python tools/metaforge_sync.py`(`--analyze-only`, `--interval`, `--force`)로 로컬 JSON/Markdown 리포트를 즉시 생성하고, 웹 `캐릭터 & 성장` 탭에서도 `GET /api/metaforge/consensus` · `POST /api/metaforge/sync`를 통해 비전투 공통 코어와 활성 캐릭터 특화 합의를 확인할 수 있습니다.

## v3.1.0 — 2026-12-18

### 역공학·AI 디컴파일 방지 3중 보안 배포 파이프라인(`--hardened`: Cython x64 `.pyd` + 일회성 256-bit `assets.vault` 인메모리 볼트 + 웹 JS 난독화 + 사후 누출 감사) & 집 PC 이어하기 가이드
- **AST 메타데이터 소거 & Cython AOT x64 `.pyd` 네이티브 기계어 컴파일 파이프라인 (`build_tools/harden_build.py`, `build_tools/setup_hardened_env.ps1`, `BUILD_HARDENED_INSTALLER.bat`, `core/icon_asset.py`)**:
  - 백신 오탐 및 EAC 패커 시그니처 의심을 유발하는 EXE 패커(UPX/VMProtect) 대신, 표준 Windows C++ 기계어 DLL(`.pyd`)을 생성하는 격리 스테이징(`build/hardened_stage/`) 빌드 파이프라인을 구축했습니다.
  - `@dataclass` 클래스 필드는 안전하게 유지하면서 전체 98개 런타임 Python 모듈의 독스트링·주석·함수 어노테이션을 제거하고, `.pyd` 변환 전 AST 전체에서 `import` 그래프를 자동 추출해 PyInstaller `--hidden-import` 누락을 원천 차단했습니다.
  - Cython 3.3.2 기준 전체 **98/98 런타임 모듈 `.py → .c` C 코드 변환 100% 성공**을 검증했으며(`core/icon_asset.py` `math.hypot` 전환 및 `cpow=True`, `binding=True`, `annotation_typing=False`, `embedsignature=False`, `emit_code_comments=False` 적용), 집 PC에서 MSVC 설치를 1줄로 자동화하는 `build_tools/setup_hardened_env.ps1`을 함께 추가했습니다.
- **빌드별 일회성 256-bit 키 주입 & 인메모리 인증 암호화 리소스 볼트 (`core/asset_vault.py`, `core/game_data_loader.py`, `core/game_spec.py`, `core/game_pack.py`, `core/profession_cosmetics.py`, `games/hunger/__init__.py`, `local_api.py`)**:
  - 매 빌드마다 `os.urandom(32)` 기반 새 256-bit 키(`_BUILD_KEY_WORDS`)를 주입하고 `PAKV1` 포맷(`zlib` + `PBKDF2-HMAC-SHA256` + `BLAKE2b-512` CTR + `HMAC-SHA256`)으로 모든 `games/*/game_spec.json`, `games/*/data/*.json`, 난독화된 `web_ui/*`를 단일 `assets.vault`에 암호화 봉인합니다.
  - 배포본 `_internal/` 폴더 내 평문 `.json`, `.js`, `.css`, `.html` 파일을 **0개**로 제거하고 첫 접근 시 RAM에서 ~1~3ms 만에 복호화해 직접 서빙합니다(실시간 오버레이·비전 루프 오버헤드 `0.0ms`).
- **ES2022 상태 머신 웹 프론트엔드 난독화 & 평문 누출 `0건` 자동 감사 (`build_tools/obfuscate_web.py`, `build_tools/build_installer.py`, `docs/HARDENED_BUILD_GUIDE.md`)**:
  - 정규식·템플릿 리터럴(`${...}`)·`export`·객체 축약 속성을 안전하게 보존하면서 주석을 제거하고 내부 비공개 심볼을 `_0x...`로 치환한 뒤 `node --check`로 전수 구문 검증합니다.
  - 빌드 직후 `audit_hardened_bundle()`이 평문 누출 `0건`과 3개 게임 팩 `--smoke-test`(`asset_vault_active: true`)를 검증해 `dist/HARDENED_AUDIT.json`을 기록한 뒤 `dist/PlayAssistant_Setup_v3.1.0_Hardened.exe`를 생성하며, 집 PC 이어하기 절차를 `docs/HARDENED_BUILD_GUIDE.md`에 상세히 문서화했습니다.

## v3.0.0 — 2026-12-18

### 배포용 단일 설치 파일(`PlayAssistant_Setup.exe`) & 필수 구성요소 자동 부트스트래퍼, 웹 1클릭 초기 온보딩(스팀 `Game.locres` 탐색 · 파일 업로드 · 내장 시드) & Tcl/Tk 심 자동 복구
- **배포용 단일 설치 파일 빌더 & 필수 환경 자동 구성 마법사 (`build_tools/installer_bootstrap.cs`, `build_tools/build_installer.py`, `BUILD_INSTALLER.bat`, `BUILD_ALL_HOME.bat`)**:
  - 외부 인스톨러 도구(Inno Setup/NSIS 등) 없이 모든 Windows 10/11에 기본 탑재된 `.NET Framework 4.x csc.exe`를 활용해, Python 3.12 + Tcl/Tk 8.6 + NumPy + Pillow + Native SIMD 비전 + Win32 ARGB 오버레이 + 웹 UI + 3개 게임 팩 전체(1,020개 파일)를 압축 내장한 **단일 배포 파일 `dist/PlayAssistant_Setup_v3.0.0.exe` / `dist/PlayAssistant_Setup.exe` (31.63 MB)**를 생성합니다.
  - 설치 마법사 실행 시 ① **Windows OCR(`ko-KR` 한국어 / `en-US` 영어) 언어 기능 설치 여부 실시간 점검 및 누락 시 `Add-WindowsCapability` 자동 설치 옵션**, ② **Edge/Chrome `--app` 웹 호스트 확인**, ③ **실행 중인 구버전 `POST /api/system/shutdown` 무중단 종료·업그레이드(개인 SQLite 100% 보존)**, ④ **`%LOCALAPPDATA%\Programs\PlayAssistant` 설치(일반 설치 시 UAC 관리자 권한 불필요)**, ⑤ **바탕화면·시작 메뉴 `Play Assistant` 아이콘 및 Windows `설치된 앱` 제거기(`Uninstall_PlayAssistant.exe`, `--uninstall`) 자동 등록 후 즉시 실행**까지 원스톱으로 처리합니다.
  - 패키징 시 `.sqlite3`, `.db`, `.env`, `.log`, `.locres`, `.pak`, `items_db.json`, `samples/` 등 개인 데이터와 서드파티 파일이 설치 파일에 절대 포함되지 않도록 `is_allowed_payload_file()` 보안 필터를 강제했습니다(`AGENTS.md` 규칙 4 준수).
- **웹 1클릭 초기 데이터 온보딩 & 스팀 `Game.locres` 읽기 전용 자동 탐색 (`core/onboarding.py`, `games/hunger/data/starter_items.json`, `core/api_platform_mixin.py`, `local_api.py`, `web_ui/api.js`, `web_ui/views/briefing_view.js`, `web_ui/settings_drawer.js`)**:
  - 구형 Tkinter 고급 관리창을 열지 않고도 웹 `출격 브리핑` 빠른 시작 카드와 `⚙ 설정` 서랍에서 **다운로드/바탕화면 ZIP·JSON(하위 폴더 `items_db.json` 지원) 및 스팀 라이브러리 HUNGER `Game.locres` 읽기 전용 자동 탐색 연결(`POST /api/onboarding/auto-import`)**과 **브라우저 직접 파일 업로드(`POST /api/onboarding/upload`, `.json`/`.zip`/`.locres`)**를 지원합니다.
  - 외부 `items_db.json`이 전혀 없는 사용자도 배포 EXE 설치 직후 즉시 시작할 수 있도록 자체 검증된 핵심 퀘스트·직업·열쇠·의약품 시드(`games/hunger/data/starter_items.json`)를 내장했습니다.
- **WindowsApps Python 심 Tcl/Tk 자동 복구 (`core/tcl_env.py`, `launcher.py`, `app.py`, `build_tools/build_exe.py`, `START.bat`)**:
  - `Microsoft\WindowsApps\python.com` 심 환경에서 발생하던 `init.tcl` 탐색 오류를 자동 복구하고 PyInstaller가 실제 Python 루트의 Tcl/Tk 런타임을 정확히 번들링하도록 보강했습니다(`test_v300_installer_onboarding_and_shortcut.py` 및 실파일 무인 설치·실행·제거 E2E 검증 완료).

## v2.9.0 — 2026-12-18

### 도메인 샌드박스 AI 전술 코파일럿 고도화: 미등록 아이템·OCR 별칭 자연어 등록(`HA_CustomItem`), 다각도 전술 방향 어드바이저, 3중 차단 가드레일 & 1클릭 LIFO 되돌리기(`HA_AiActionLog`)
- **미등록 아이템 & OCR/한글패치 오독 별칭 자연어 즉시 등록 (`core/ai_commander.py`, `store.py`, `Database/00_HungerAssistant_Schema_Master.sql`, `web_ui/views/stash_view.js`)**:
  - 신규 SQLite 테이블 `HA_CustomItem`을 추가하고 `upsert_custom_item`(이름·영문명·기준가·최대 스택·격자 칸 크기·티어·카테고리·별칭·잠금·개인 목표) 및 `add_item_alias`(OCR 오독·신규 한글패치 번역 문자열을 기존 아이템에 즉시 매핑) 액션을 구현했습니다.
  - `store.import_items()`가 외부 `items_db.json` 재동기화(`UPDATE items SET active=0`) 직후 `reapply_custom_items(self)`를 자동 실행해 사용자가 AI로 추가한 미등록 아이템과 커스텀 별칭이 외부 DB 업데이트에도 절대 유실되지 않도록 보장했습니다(`AGENTS.md` 규칙 3 준수).
  - 카테고리·직업 재료 일괄 보호/목표 설정(`batch_update_items`), 퀘스트 진행 상태 변경(`update_quest_status`), 영구 지도 북마크 추가(`upsert_map_bookmark`)를 포함해 총 **14종 허용 액션 화이트리스트**로 확장했으며, 웹 `창고 & 루팅` 탭에서 검색 결과가 0건일 때 **`✦ AI로 "<검색어>" 신규 아이템 등록 / 별칭 연결`** 1클릭 버튼을 표시합니다.
- **육성 빌드를 넘어선 다각도 전술 방향 어드바이저 (`build_tactical_advisory`, `web_ui/ai_command_modal.js`)**:
  - 캐릭터 숙련 빌드 외에도 실시간 프로필 데이터를 교차 분석해 ① **다음 출격 추천 맵·필수 열쇠·부족 파밍품(`raid_briefing`)**, ② **퀘스트·잠금·직업 재료를 보호한 안전한 창고 여유 칸 정리 & 최고가 매입 상인 추천(`stash_planner` + `HA_quotes`)**, ③ **귀환 가방 4버킷 정산 & 지역별 생존율·평균 순이익 분석(`triage` + `raid_analytics`)**, ④ **장착 2직업 다음 등급(Lv.75~300) 및 발견 외형(스킨) 부족 재료(`profession_cosmetics`)**, ⑤ **솔로 돈벌이·은신 파밍 등 비전투 플레이스타일 세팅**을 조언하고 1클릭 제안 액션 버튼으로 바로 실행할 수 있습니다.
- **3중 도메인 샌드박스 가드레일 (`evaluate_prompt_guardrail`)**:
  - ① **소스코드·시스템 차단(`code_or_system`)**: 프로그램 소스코드(`.py`/`.js`/`.html`/`.css`/`.bat`), 파일 읽기·수정·삭제, Git/터미널/PowerShell 명령, Raw SQL(`DROP`/`DELETE`/`ALTER`), 메모리/DLL/패킷/매크로/치트 관련 요청을 원천 거부합니다.
  - ② **전투 보조 차단(`combat_policy`)**: 실시간 패링·공격 타이밍, 발소리 방향 시각화, 무기 피해량/DPS/TTK 계산기, 교전 리플레이 복기 등 `AGENTS.md` 2항 금지 요청을 즉시 차단합니다(캐릭터 생성 시 전투형 빌드 언급은 비전투 안전 빌드로 우회 안내 유지).
  - ③ **비게임 일상 요청 무시(`off_topic`)**: 날씨, 주식/코인, 요리, 이메일/자소서, 일반 코딩 과제 등 활성 게임 플레이 데이터와 무관한 요청을 모두 무시하며, BYOK(Gemini/OpenAI/Ollama) 모드에서도 차단 시 외부 HTTP 호출을 **0회**로 원천 봉쇄합니다.
- **단건 즉시 반영 옵션 & `HA_AiActionLog` 1클릭 LIFO 되돌리기 (`core/ai_commander.py`, `core/api_service.py`, `local_api.py`, `mini_bar.py`, `companion_runtime.py`, `web_ui/*`)**:
  - 신규 `HA_AiActionLog`(`IDX_HA_AiActionLog_ProfileUndone`)에 14종 모든 액션의 변경 전 상태를 JSON 스냅샷으로 저장하고 `GET /api/ai/history` 및 `POST /api/ai/undo`를 통해 언제든 최근 AI 수정 내역을 1클릭으로 완벽 복원합니다.
  - **`단건 수정은 미리보기 없이 즉시 반영 (1클릭 되돌리기 지원)`**(`auto_apply_single`) 옵션과 데스크톱 미니 컨트롤 바의 **`✦ AI`** 원클릭 호출 버튼(`/?ai=1` 자동 오픈)을 추가했습니다(`test_v290_ai_copilot_custom_items_advisory_and_undo.py` 및 `test_schema.py` 통과).

## v2.8.1 — 2026-12-17

### 상점(상인) 화면 전체 슬롯 오버레이 활성화 & 가격표 행(`pitch_y=114px`) 다중 행 검출 복구
- **상점 화면 전체 슬롯 오버레이·용량·`F4` 가방 스캔 활성화 (`full_slot_overlay.py`, `auto_stock_sync.py`, `hover_ui.py`)**:
  - `full_slot_overlay.py`의 `_INVENTORY_SCREENS`에서 `"shop"`이 빠져 상점 화면 진입 시 전체 슬롯 테두리가 항상 0개로 차단되던 문제를 해결해, 상점 화면의 플레이어 가방·보관함·상인 품목 모두에 `Q!`/`Q?`/`미`/`₩`/`스`/`직` 테두리와 1글자 태그가 실시간 표시되도록 복구했습니다.
  - `auto_stock_sync.extract_inventory_capacities()`에 `"shop"` 가방 용량(`26/26` 등) 자동 스캔을 추가하고, `hover_ui.py`에서 상점 화면 `F4` 시 플레이어 가방만 안전하게 스캔(좌측 상인 판매 목록을 창고 재고로 오인 금지)하도록 연결했습니다.
- **상점 가격표 행(`pitch_y=114px`) 가변 세로 간격 복원 (`vision_v2/geometry.py`, `vision_v2/landmarks.py`, `grid.py`)**:
  - 상점 화면은 모든 슬롯 아래에 가격 행(`~30px`)이 들어가 가로 간격(`84px`)과 세로 간격(`114px`, 비율 `SHOP_PRICE_PITCH_RATIO = 114/84`)이 달라 기존 `84px` 단일 간격 검출기가 1행(10칸)만 잡고 2~3행(16칸)을 누락하던 근본 원인을 해결했습니다.
  - `DetectedGrid.pitch_y` 및 `_find_lattice_grids(..., pitch_y=...)`, `restore_bag_grid()` 동적 114px(최대 6행) 탐지, `analyze_layout()` 분할 상점 및 `상점 → 보관함` 판매 탭(좌·우 패널 독립 위상 탐색으로 10열 우측 보관함이 4열 좌측 상인 위상을 가리는 현상 방지), 레거시 `grid.py` 114px 폴백까지 일괄 적용했습니다.
  - 실제 스팀 상점 스크린샷(`20261217232003_1.jpg`, 루이 상점 + `26/26` 가방)에서 `bag=(3행×10열, 26/26칸, pitch_y=114)`, `shop=(1×4)`, `equipment=9`, `tool_belt=4` 전체 43/43 슬롯 검출, `21/26` 템플릿 매칭(`0.904~0.987`), 실시간 오버레이 마크 4건(`미` 2 · `직` 2), 가방 용량 `26/26` 및 레거시 `scan_bag` 26칸을 검증했습니다.

## v2.8.0 — 2026-12-17

### 실게임 `[` 동적 숙련 타일 스캔 버그 수정, 스킬 설명값 2차 검증 장치, 숙련 좌클릭/`Esc`/`뒤로` 자동 재스캔 & 가방·창고 현재 칸수 자동 스캔
- **실게임 `[` 숙련 타일 스캔 복구 & 스킬 설명값 2차 검증 장치 (`games/hunger/growth_ocr.py`, `growth_scan_overlay.py`)**:
  - 라이브 `desktop.log` 및 실DB 분석으로 밝혀진 `안목 5/5` 미인식 근본 원인(`GrowthScanOverlayController._finish_ok()`가 `ocr_boxes_override=boxes`를 전달할 때 `growth_ocr.py`의 `_detect_mastery_branch_header`·`_scan_mastery_tile_grid_dynamic`이 `ocr_boxes_override is None` 조건에 막혀 실게임에서 한 번도 실행되지 않고 `HA_UserSkill`이 0행으로 비어 있던 버그)을 완전 해결했습니다.
  - `GrowthScanOverlayController._worker()`에서 헤더 3× OCR(`_detect_mastery_branch_header`)과 우측 잔여 포인트 OCR(`_read_mastery_points_from_right_panel`)을 백그라운드 선계산해 전달하고, `< 8ms` 순수 NumPy 동적 타일 스캐너는 `bgr`이 있으면 항상 실행되며, 우측 패널 텍스트가 `node_boxes`를 덮어쓰지 않도록 분리하고 라이브 `desktop.log`에 스캔 결과를 기록합니다.
  - **스킬 설명값 2차 검증 장치(`_infer_rank_from_description`)**를 추가했습니다: (2A) `15% → 20%`, `24% → 30%`, `4 → 5`처럼 화살표가 있는 모든 선형 스킬은 하드코딩 없이 `cur / (nxt - cur)` 비율로 현재 랭크를 산출하고, (2B) 단일 만렙 수치(`안목 100% / 20% = 5`, `무쇠 척추 5 / 1 = 5`, `지구력 30% / 6% = 5`)는 랭크당 증가율로 역산하되 `0/5` 미리보기(`1 × per_rank`, 예: `들이켜기 5%`)를 오판하지 않도록 엄격히 가드했습니다.
- **숙련 메뉴 마우스 좌클릭 · 좌하단 `뒤로` · `Esc` 자동 재스캔 트리거 (`growth_scan_overlay.py`, `hover_ui.py`)**:
  - 저수준 훅 없이(`GetAsyncKeyState(VK_LBUTTON)` 상승 에지, 오버레이 표시 & 게임 활성 시 60ms 폴링, 숨김 시 CPU 0%) `classify_mastery_click_action()`으로 숙련 해골 화면의 계열 클릭(`enter_branch`), 세부 계열 화면의 타일·`강화`/`초기화` 클릭(`branch_interact`), 좌하단 `뒤로` 클릭(`back_to_overview`), 상단 탭 클릭(`top_tab`)을 감지해 `340~380ms` 디바운스 자동 재스캔을 수행합니다.
  - `hover_ui.py`의 `Esc` 즉시 숨김 분기에서 현재 숙련 세부 계열(`기교`/`신체`/`생존`/전투 제외)을 보고 있으면 잔상 없이 즉시 숨긴 뒤 `380ms` 후 해골 개요를 자동 재스캔하며, 메뉴를 완전히 벗어난 경우(`unknown`) 자동으로 숨김을 유지합니다.
- **가방 현재 칸수(`18 → 24 → 29+`) & 창고 총 용량(`93/114`, `132/144`) 자동 스캔·저장 (`stash_planner.py`, `auto_stock_sync.py`, `hover.py`, `full_slot_overlay.py`, `hover_ui.py`, `core/api_service.py`, `web_ui/views/stash_view.js`)**:
  - `extract_inventory_capacities()`가 가방 격자(오류/가림 없을 때 0ms)와 `F4`·웹 스캔 시 영문 숫자 헤더 OCR(`용량 93/114` 흰색 박스 · `아이템 · 1/18`/`3/24` 헤더)로 창고·가방 총 칸수와 사용 칸수를 정확히 읽고, `record_observed_capacities()`로 프로필별 설정에 변경 시에만 1회 기록합니다(기존 `HA_StashInventory` 재고 무변경).
  - `/api/dashboard`, `/api/stash/cleanup`, `/api/stash/cleanup/config`와 웹 **`창고 & 루팅`** 탭에 `가방 U/B칸` 표시 및 편집 입력을 연동했습니다.

## v2.7.0 — 2026-12-17

### 고정 좌표 없는 동적 숙련 타일 검출(전 계열 `0~5` 정확 판독), 지도 심층 확대 OCR 지명 앵커 실시간 자동 복구 & 3개 원정 지도 퀘스트 핀 60곳 전수 1:1 시각 검증·보정
- **고정 좌표 없는 동적 숙련 타일 검출기 & 전 계열 `0~5` 글리프 분류기 (`games/hunger/growth_ocr.py`, `games/hunger/data/growth_seed.json`, `growth.py`, `core/mastery_roadmap.py`)**:
  - 기존 3×3 고정 비율(`_MASTERY_GRID_X_RATIOS`/`_MASTERY_GRID_Y_RATIOS`)을 완전 제거하고, 국소 배경 차감(`(mx - boxFilter(mx, 31)) >= 17 & mx >= 55`) + 연결요소·수평 행 클러스터링(`_detect_mastery_tile_rows_dynamic`)으로 2·3·4칸 가변 행(`기교 [3,3,3]`, `신체 [3,2,3]`, `생존 [3,3,4]`)과 16:9/21:9 해상도를 동적으로 자동 검출합니다.
  - 좌측 로마 숫자(`I~VIII`) 행 정렬(`_detect_visible_tier_numbers`)을 도입해 스크롤된 상위 티어(`IV~VIII`)가 Tier I~III에 덮어쓰이지 않도록 보호했습니다.
  - 계열 색상(금·분홍·보라·파랑)에 무관한 채도 분리(`r_sat >= 56` 또는 `art_s >= 64`)와 좌/우 노이즈를 배제한 분자 전용 창(`0.28..0.68 x`, `0.10..0.62 y`) 실게임 이탤릭 `12×8` 글리프 NCC 매칭(`0/1/2/3/4/5`)을 적용해 부분 투자(`신체 지구력 4/5`)가 만렙(`5/5`)으로 오인되거나 호버된 미투자(`생존 들이켜기 0/5`)가 투자로 오인되는 문제를 해결했습니다.
  - `신체`/`생존` Tier I~III 12종 비전투 스킬(`휴식`, `필사`, `물 헤치기`, `도약`, `안정된 발디딤`, `들이켜기`, `외과의`, `포화 속에서`, `다리 방어구`, `흩날리는 부스러기`, `빠른 꺼내 들기`, `냉혈`)을 `growth_seed.json`과 `core/mastery_roadmap.py`에 추가하고(`growth.py` 기존 DB 자동 카탈로그 백필 · `HA_UserSkill` 무손실 보존), 전투 2계열(`근접 전투`·`총기술`)은 `mastery_combat_excluded`로 안전 제외합니다(실제 Steam 6종 스크린샷 27/27 비전투 타일 100% 정확 판독 · 로드맵 `지구력 4→5` 자동 진행).
- **지도 심층 확대 OCR 지명 앵커 실시간 자동 복구 (`map_overlay.py`)**:
  - `MapQuestOverlayController._submit_viewport_refresh()`에 2D FFT 실패 또는 신뢰도 `< 0.52` 시 `1.2s` 쿨다운 제어 하에 전체 게임 화면 영문 지명 OCR → `solve_camera_from_ocr_landmarks` 카메라 자동 복구 경로(`_ocr_landmark_camera_from_bgr`)를 연결했습니다(정상 FFT 추적 시 OCR 비용 0ms).
- **3개 원정 지도 퀘스트 핀 60곳 전수 1:1 시각 검증·보정 (`games/hunger/data/map_guides.json`)**:
  - `자크 다리`(22곳) · `사를라 농장`(16곳) · `어두운 숲`(22곳) 전체 60핀을 `0.02` 격자 4분면 확대 대조로 1:1 전수 검수·교정했습니다:
    - **자크 다리**: `Return to the Convoy` (`Overrun Rearguard` → `Piro's Convoy 0.206, 0.768`), `Graves Of Jacques Bridge` 2개 실묘지 분리(`0.732, 0.215` · `0.758, 0.545`), `Making Dough`(`Sleeping Eye Mill 0.672, 0.452` 강 밖 교정), `Eat The Messenger`(북쪽 강둑 `0.305, 0.348`), `The Gavroche Family`(`Northern Bluff 0.362, 0.200`), `Jacques Folly` 3종(`0.452, 0.125`), `Seeing Clearly`(`Southern Bluff` 감시탑 `0.312, 0.842`), `Down From Mount Sinai` 2곳 분리(`Carriage House` · `Jacques Bridge Tower`).
    - **사를라 농장**: 경계 밖 빗금 숲에 있던 `A Walk In The Woods`(`0.692, 0.855`)·`The Preserves of Old`(`0.695, 0.895`)를 플레이 가능 남동쪽 숲/협곡 안으로 교정, `Down From Mount Sinai` 3곳 분리(`Garnier's Farm` · `Garnier's Windmill` · `Chapel`), `Testing The Waters` 동쪽 합류 지점(`0.264, 0.858`)·`Returning Home`(`0.500, 0.596`) 등 건물 정밀 정렬.
    - **어두운 숲**: 경계 밖 빗금 절벽에 있던 `The Hide`(`0.322, 0.305`)를 플레이 가능 북서쪽 협곡 고지대로 교정, `Brother In Arms (Voltigeur Billet)` 텍스트가 아닌 실제 막사 건물(`0.202, 0.550`), `Along The Watchtowers` 4개 감시탑 도안 정중앙 정렬, `A Sombre Revelation`(`0.855, 0.512`), `Testing The Waters`(`0.848, 0.445`), `Down From Mount Sinai` 2곳 분리(`Outskirts Quarantine Camp` · `Black Wood Mill`).

## v2.6.0 — 2026-12-17

### 2D 유사 변환 지도 카메라(1.0×~4.5× 와이드 줌 추적 · 4× 지점 썸네일), 전체 슬롯 `'직'`/`'스'` 색상 테두리 & 숙련 3×3 타일 자동 랭크 스캐너
- **2D 유사 변환 지도 카메라, 16:9 와이드 줌 실시간 추적 & 핀 호버 4× 확대 지점 썸네일 (`map_overlay.py`, `quest_map_guide.py`, `games/hunger/data/map_guides.json`)**:
  - 실게임 영상(`녹음_2026-12-17_211714.mp4`, `212208.mp4`) 및 `desktop.log` 분석으로 밝혀진 3가지 근본 원인을 모두 수정했습니다: (1) Frozen `PlayAssistant.exe`에서 `Import\지도` 경로가 누락되어 `vp=(0,0,1,1)`로 영구 동결되던 문제 → 실행 파일 상위 경로 다중 탐색 + 최초 `1.0×` 캡처 자동 캐시(`%LOCALAPPDATA%\HungerLocalAssistant\maps\`); (2) HUNGER가 지도 확대 시 정사각형 경계를 16:9 전체 화면으로 확장할 때 기존 종횡비 필터(`<=1.18`)가 탈락하던 문제 → 16:9 와이드 양피지 수용 + 전체 게임 창 캔버스 `geometry()` 동기화; (3) 고정 오프셋 대신 `MapCamera(tx, ty, sx, sy)` 다중 스케일 2D FFT 중앙 `480×480` 패치 증분 추적(`~25~113ms`) 및 3개 원정 맵 39개 지명 OCR 앵커 솔버(`solve_camera_from_ocr_landmarks`) 도입.
  - 실제 게임 영상 `1.0×`(score `0.8817`) · `1.5×`(`0.8227`~`0.9739`) · `2.0×`(`0.8077`~`0.9498`)에서 `우는 처녀들의 예배당` 등 모든 지형에 핀이 정확히 고정되며, 퀘스트 핀 호버 시 카드 안에 **4× 확대 전술 지도 썸네일(`236×136`, 표적 조준선 포함 · 사용자 커스텀 이미지 `%LOCALAPPDATA%\HungerLocalAssistant\pin_thumbs\` 우선 표시)**을 함께 렌더링합니다.
- **창고·가방 전체 슬롯 `'직'`(청록 `#2DD4BF`) · `'스'`(보라 `#C084FC`) 색상 테두리 & 1글자 태그 (`full_slot_overlay.py`, `recommendation.py`)**:
  - 기존 제작법에만 제한되었던 `'직'` 표시를 장착 2직업의 현재·다음 등급 활용 재료 전체와 미등록 제작법으로 확장하고(이미 익힌 제작법은 제외), 외형(스킨) 필요 재료 및 도안에 `'스'` 태그를 연결했습니다.
  - `FullSlotOverlayWindow`의 차분한 70% 반투명 보조 레이어(`_SECONDARY_OVERLAY_TAGS = {'미', '스', '직'}`)에 배치해 화면 혼잡도를 줄였으며, 호버 카드 배지·색상(`스킨 재료`, `직업 재료`, `직업(다음 등급)`, `직업 제작법`)도 동일하게 통일했습니다(진행 중 `Q!` > `Q?` > `미` > `₩` 우선순위 엄격 유지).
- **숙련 3×3 타일 자동 랭크 스캐너 & 미동기화 계열 보호 (`games/hunger/growth_ocr.py`, `games/hunger/data/growth_seed.json`, `growth.py`, `core/mastery_roadmap.py`, `growth_scan_overlay.py`)**:
  - 실제 Steam `기교` 스크린샷(`20261217212453_1.jpg`)에서 1× 전체 OCR이 좌상단 `'기교'`와 우측 `'안목'`(`'안모'` 오독) 및 9개 타일 숫자를 놓쳐 `HA_UserSkill`이 0행으로 비어 있던 원인을 해결했습니다.
  - 좌상단 3× 최대채널 반전 헤더 OCR(`_detect_mastery_branch_header`), 공식 `Game.locres` 기반 우측 설명문 폴백(`_SKILL_DESCRIPTION_TOKENS`), **0.2ms 3×3 타일 시각 판독기(`_classify_mastery_tile_bgr`: 금색 테두리 만렙 · 빨간 자물쇠 잠금 · 중앙 2×2 밀도 `0.00` 빈 `'0'` 구분 · `소비 K 포인트` 교차 검증)**를 구축해 실제 `기교` 스크린샷 9/9 타일(`안목 5/5`, `슬링 1/1`, `대체 탈출로 1/1`, `Tier II·III 0`)과 잔여 포인트 `2`를 100% 정확히 동기화합니다(`기교` Tier 1~3 신규 4종 스킬 시드 및 `살금살금` 최대 5랭크 반영).
  - `mastery.synced_branches.p{pid}` 추적을 추가해, 미스캔 타 계열이 있고 캐릭터 레벨 대비 미반영 투자 포인트가 존재하는 상태에서 `신체` 탭을 열면 이미 찍은 `안목 0→5`를 잘못 강요하지 않고 동기화 안내 배너와 현재 계열(`신체`) 추천을 표시하며, 동기화 완료 후에는 완료된 타일에 `✔ 5/5` 배지를 띄우고 다음 단계(`신체 → 무쇠 척추`)로 동적 진행합니다.

## v2.5.0 — 2026-12-17

### `M`/`Tab`/`Esc` 30ms 무지연 오버레이 즉시 숨김, 선택 직업 현재·다음 등급(Lv.75~300) 재료 & 외형(스킨) 재료 추적 + `[` 외형·샤토 제작/정제 자동 스캔
- **`M` / `Tab` / `Esc` 30ms 무지연 오버레이 즉시 숨김 (`core/overlay_engine.py`, `map_overlay.py`, `hover.py`, `full_slot_overlay.py`, `hover_ui.py`)**:
  - 저수준 키보드 훅 없이(`GetAsyncKeyState` 상승 에지 전용, 비활성·미표시 시 220ms 절전) `OverlayDismissKeyWatcher`를 구현했습니다.
  - 인게임에서 `]` 지도 오버레이가 열린 상태에서 **`M` 또는 `Esc`**를 누르면 즉시 지도 오버레이를 종료하고, 창고·가방(`Tab`)·호버·전체 슬롯·성장 오버레이가 뜬 상태에서 **`Tab` 또는 `Esc`**를 누르면 다음 캡처 틱을 기다리지 않고 `<30ms` 내에 즉시 숨기며(`FullSlotOverlaySession.suppress_for(0.65)`), 닫힘 애니메이션 중 잔상 재표시를 방지합니다.
- **선택 2직업 현재·다음 등급(Lv.1/75/150/225/300) 활용 재료 & 외형(스킨) 재료 추적 (`core/profession_cosmetics.py`, `games/hunger/data/profession_and_cosmetics.json`, `recommendation.py`, `hover_border.py`, `full_slot_overlay.py`, `stash_planner.py`, `economy.py`, `games/hunger/growth_ocr.py`, `Database/00_HungerAssistant_Schema_Master.sql`)**:
  - 신규 SQLite 테이블 4종(`HA_CosmeticSchema`, `HA_CosmeticRequirement`, `HA_CraftingRecipe`, `HA_CraftingRequirement`) 및 복합 인덱스 4종을 추가하고(`INSERT OR IGNORE` 멱등 시드 · 외부 동기화 비대상), 한글패치 별칭(`수색꾼`→`scavenger`, `장비 장인`→`outfitter`)을 보강했습니다.
  - 9개 공식 직업의 5등급(`견습생 Lv.1` / `숙련공 Lv.75` / `전문가 Lv.150` / `장인 Lv.225` / `대가 Lv.300`) 검증 재료와 카탈로그 `Recipes` 292종(직업 제작법 163종 + 외형 도안 129종)을 자동 분류해, 아이템 호버 카드·전체 슬롯 오버레이(`스` 보라 `#C084FC` / `직` 틸 `#2DD4BF`)·창고 정리 보호 계산·아이템 상세 서랍에 표시합니다(진행 중 퀘스트 `Q!` 최우선 원칙 100% 유지, 잠금 스킨 재료 임의 생성 금지).
- **`[` 키 인게임 `외형` 및 `샤토 제작/정제` OCR 자동 스캔 & 웹 로드맵 UI (`games/hunger/cosmetic_craft_ocr.py`, `growth_scan_overlay.py`, `core/api_service.py`, `local_api.py`, `web_ui/api.js`, `web_ui/app.js`, `web_ui/views/growth_view.js`)**:
  - 인게임 `외형` 화면에서 `[` 키를 누르면 도안 발견 스킨의 흰색 `재료 추가` 카드(`더러운 바지 ×2`, `걸쇠 갈고리 ×2`, WinRT `乂` 오독 보정 포함) 및 성장 외형 레벨업 해제 기준(`Lv.40`)·발견 외형을 자동 저장합니다.
  - 인게임 `샤토 제작/정제` 화면에서 `[` 키를 누르면 직업명(`장비 장인`/`수색꾼`)·실시간 기술 레벨(`Lv.2`/`Lv.3`)·선택 제작품과 한/영 Y축 정렬 `Required Materials`(`삼베 원단 한 필 0/3`, `납광석 0/2`)를 자동 저장합니다(실제 Steam 스크린샷 5/5 100% 정확 검증 완료).
  - REST API(`GET/POST/DELETE /api/cosmetics`, `GET /api/professions/materials`, `POST /api/professions/recipes`)와 웹 `캐릭터 & 성장` 탭의 **직업 현재·다음 등급 예정 재료 로드맵** + **외형(스킨) 재료 추적기**(1클릭 제작 완료 토글·필터)를 통합했습니다.

## v2.4.1 — 2026-12-17

### 60%/텐키리스 키보드 호환 인게임 지도 북마크 단축키 개선 (`Alt+B` 기본 · 7종 선택형)
- **인게임 지도 북마크 단축키 변경 및 사용자 설정 추가 (`core/map_bookmarks.py`, `map_overlay.py`, `hotkey_hud.py`, `hover_ui.py`, `core/api_service.py`, `web_ui/settings_drawer.js`, `web_ui/views/quests_map_view.js`)**:
  - `Insert` 키가 없는 60%/65%/75%/텐키리스(TKL) 키보드에서도 바로 사용할 수 있도록 기본 단축키를 **`Alt + B`**로 변경했습니다.
  - 웹 **`⚙ 설정 → 인게임 지도 영구 북마크 단축키`**(`overlay.map_bookmark_key.v1`)에서 **`Alt + B`(권장)** · **`B`(단독)** · **`마우스 휠 클릭(가운데 버튼)`** · **`;`(세미콜론)** · **`F2`** · **`Insert`** · **`사용 안 함`** 중 자유롭게 선택할 수 있으며, `]` 지도가 열린 동안에만 동작해 일반 플레이·타 앱과 충돌이 없습니다.

## v2.4.0 — 2026-12-17

### 자체 범용 Win32 Per-Pixel ARGB 오버레이 엔진, 자체 SIMD 비전 `INTER_AREA` 0-오차 정밀화 & 숫자/조잡한 앰풀 복구, 영구 지도 북마크 & 확대·이동 자동 추적 `]` 지도
- **자체 범용 Win32 Per-Pixel ARGB 오버레이 엔진 (`core/overlay_engine.py`, `full_slot_overlay.py`, `hotkey_hud.py`, `map_overlay.py`, `core/api_service.py`, `web_ui/settings_drawer.js`, `hover_ui.py`)**:
  - 기존 여러 파일에 분산돼 있던 Tkinter `-transparentcolor #ff00ff` 마젠타 키잉의 한계를 넘어, **Tkinter 없이 타 게임·앱에서도 독립 재사용 가능한 순수 Win32 32비트 Premultiplied ARGB(`UpdateLayeredWindow` + `ULW_ALPHA` + `WDA_EXCLUDEFROMCAPTURE` + `WS_EX_TRANSPARENT|NOACTIVATE`)** 오버레이 엔진(`ArgbOverlaySurface`, `ArgbPainter`, `OverlayEngine`, `enforce_clickthrough_hwnd`)을 구축했습니다.
  - `OverlayToastWindow`를 네이티브 ARGB 둥근 글래스 토스트로 전환하고 공통 클릭 통과 가드를 통합했으며, `/api/health`에 `runtime.overlay_engine: "native_argb_layered"`를 노출하고 설정 UI의 혼동되던 `"OpenCV 엔진"` 표기를 **`자체 경량 비전 엔진 (Native SIMD · 권장)`**으로 명확히 정리했습니다.
- **자체 SIMD 비전 엔진 OpenCV 0-오차 정밀화, 숫자 판별 복구 & `조잡한 앰풀`/`해진 자루`/`아편` 호버 수정 (`core/vision_ops.py`, `vision_v2/geometry.py`, `vision_v2/tooltip.py`, `vision_v2/engine.py`, `vision_v2/hover_bridge.py`, `tooltip_icons.py`, `hover.py`)**:
  - `core/vision_ops.py`의 `INTER_AREA` 축소가 Pillow `BOX`(`max_diff=54, MAE=10.065`)를 사용해 기존 학습 템플릿 NCC를 `-0.015~-0.025` 떨어뜨리던 근본 원인을 찾아, 캐시 행렬 투영 기반 exact `INTER_AREA`(`max_diff=0, MAE=0.0` 비트 동일)로 교체해 실사 A/B 테스트에서 `real cv2` 대비 차이 `0건`을 달성했습니다.
  - `vision_v2/geometry.py` `read_slot_quantity`에 일관된 `±1px` 수직/수평 정렬 허용과 3자리 스택(`1..999`) 지원을 추가해 가방·공구 벨트 숫자(`5`, `1` 등) 누락을 복구했습니다.
  - `vision_v2/tooltip.py` `find_highlighted_slot`에 활성 강조 픽셀 타이트 ROI 크롭(30배 가속)을 적용하고, `vision_v2/engine.py` `_layout_still_valid`가 호버 툴팁 이동 시 전체 레이아웃 캐시를 버리지 않고 가림(`occluded`)만 제자리 갱신하도록 최적화했습니다.
  - 실게임 `desktop.log`에서 확인된 Windows OCR 오독 `'조잡한 0법풀'`(`ㅇ` 초성 분할)→`조잡한 앰풀`(`ID_Med_Ampoule_Common`), 끝 테두리 노이즈 `'해진자루 I'`→`해진 자루`, 동명이인 `'아편'`(`ID_Med_Epic02` vs `ID_Rare_Opium`)의 시각 아이콘 분별을 조회 전용(템플릿 오염 금지)으로 추가했습니다.
- **영구 지도 북마크(`HA_MapBookmark`) & 확대·이동(줌/팬) 자동 추적 인터랙티브 지도 (`core/map_bookmarks.py`, `quest_map_guide.py`, `map_overlay.py`, `core/api_service.py`, `local_api.py`, `web_ui/api.js`, `web_ui/views/quests_map_view.js`, `web_ui/styles.css`, `hotkey_hud.py`)**:
  - 기존 `HA_MapBookmark` 테이블을 스키마 변경 없이 재사용(`source='user_bookmark'`, `related_quest_id=''`, 퀘스트 좌표 보정과 완전 격리)해 6종 카테고리(`탈출구 ▲`·`파밍 ◆`·`열쇠 ✦`·`주요 아이템 ▲`·`거점 ★`·`퀘스트 ●`), 계정 공용/캐릭터 전용 스코프, 8방위/각도(`남 180°` 등), 메모를 저장하는 영구 북마크 CRUD API(`/api/maps/<map_id>/bookmarks`, `POST/DELETE`)를 구현했습니다.
  - 웹 `퀘스트 & 지도` 탭에 **마우스 휠 확대(100%~350%)·드래그 이동 + `+ 영구 북마크` 1클릭 배치·위치 이동·삭제**를 추가했고, 인게임 `]` 지도 오버레이에서는 **다중 스케일 2D FFT 뷰포트 추정(`estimate_map_viewport`, 1.0×~3.5× 줌·팬 오차 `< 0.009`)**으로 확대·이동 시 모든 퀘스트 핀과 영구 북마크가 지형에 정확히 연동되며, 화면 밖 핀 가장자리 화살표, `Insert` 키 커서 위치 즉시 북마크 저장, `M` 지도 닫기 자동 숨김을 지원합니다(`test_v240_overlay_engine_bookmarks_zoom_and_vision.py` 11건 포함 331/331 통과).

## v2.3.1 — 2026-12-17

### 바탕화면 1클릭 실행 아이콘, 자동 검증·버전 교체 런처, 좌상단 비침범 단축키 HUD & 전체 슬롯 캔버스 보강
- **바탕화면 1클릭 `Play Assistant` 아이콘 & 자동 검증·무중단 버전 교체 런처 (`core/desktop_launcher.py`, `launcher.py`, `companion_runtime.py`, `app.py`, `core/api_service.py`, `local_api.py`, `START.bat`, `VERSION`, `build_tools/build_exe.py`, `web_ui/settings_drawer.js`)**:
  - 바탕화면에 커스텀 전술 아이콘이 적용된 단일 **`Play Assistant`** 바로가기를 생성(`create_desktop_shortcut` / `POST /api/system/desktop-shortcut` / 웹 `⚙ 설정 → 바탕화면 아이콘`)해 폴더 탐색 없이 1클릭으로 실행할 수 있습니다.
  - `START.bat`이 저장소 `VERSION`과 `dist/PlayAssistant/VERSION.txt` 및 게임 팩 무결성을 즉시 비교해 최신 EXE 또는 최신 소스를 자동 선택하며, `launcher.py`가 사전 자가검증(`verify_runtime_integrity`) 후 구버전(또는 타 게임 팩)이 실행 중이면 루프백 `POST /api/system/shutdown`으로 안전 종료를 요청해 구버전 창으로 되돌아가는 문제 없이 신버전으로 바로 교체 기동합니다.
- **단축키 안내 HUD 좌상단 기본 배치(4모서리 선택) (`hotkey_hud.py`, `hover_ui.py`, `core/api_service.py`, `core/ai_commander.py`, `web_ui/settings_drawer.js`)**:
  - 실게임 영상(`녹음_2026-12-17_181939.mp4`) 분석으로 우측 하단이 파티/캐릭터 초상화(`Lv.28`) 및 무기 슬롯(`1`/`2`)과 겹치는 것을 확인해 기본 앵커를 비침범 **좌상단(`top_left`, `margin 18, 14`)**으로 변경하고, 웹 `⚙ 설정`과 AI 명령에서 `좌상단 / 우상단 / 좌하단 / 우하단`을 자유롭게 전환할 수 있게 했습니다.
- **전체 슬롯 오버레이 첫 프레임 캔버스 보강 & 실시간 재도장 (`full_slot_overlay.py`, `hover_ui.py`)**:
  - `_paint_layer`에 `canvas.configure(width=ow, height=oh)`를 추가하고, 웹 설정에서 고가 기준·미래 테두리 불투명도 변경 시 `FullSlotOverlaySession._last_fp`를 초기화해 정지 화면에서도 즉시 재도장되도록 보강했습니다(Zero-OpenCV `core/vision_ops.py`는 실제 창고 표본 `01 상단.png`에서 81/90칸 매칭·미래 퀘스트 `미` 마크 3건·웜 분석 36ms 검증 완료).

## v2.3.0 — 2026-12-17

### 전체 슬롯·미래 퀘스트 테두리 실게임 오류 수정, `F4` 창고 스캔, 단축키 HUD 1줄 자동 접기, Lv.10→100(91pt) 단계별 숙련 로드맵·화살표 오버레이 & 3단계 하이브리드 AI 명령(`Ctrl+K`)
- **전체 슬롯·미래 퀘스트 노란 테두리 미표시 긴급 수정 (`core/capture_backends.py`, `core/frame_broker.py`, `quest_auto_sync.py`, `full_slot_overlay.py`, `growth_scan_overlay.py`)**:
  - 실게임 로그(`desktop.log`) 추적 결과 `SharedFrameBroker.get_frame()` → `GDISrccopyCaptureBackend.capture(bounds)` 호출 시 `capture_window_region_bgr_fast()`의 필수 인자 `expected_hwnd`가 전달되지 않아 매 틱 `TypeError`로 전체 슬롯 오버레이가 자동 숨김되던 근본 원인을 수정했습니다.
  - `SharedFrameBroker`, `GDISrccopyCaptureBackend`, `DXGIDxcamCaptureBackend`가 `expected_hwnd`를 안전하게 전달(기존 1인자 모의 백엔드 하위 호환 유지)하도록 보강하고, `FullSlotOverlayWindow` 서명에 `future_alpha`를 포함해 웹 불투명도 슬라이더 변경 즉시 재도장되도록 수정했으며, `growth_scan_overlay.py` 버튼 클릭 캡처(`require_foreground=not from_button`)도 함께 보강했습니다.
- **`F4` 창고·가방 1키 스캔 단축키 & 웹 미리보기 자동 연동 (`app.py`, `hover_ui.py`, `mini_bar.py`, `companion_runtime.py`, `core/api_service.py`, `local_api.py`, `web_ui/app.js`)**:
  - 게임 키와 충돌 없는 `F4`(id=607, 라디얼 키가 `f4`가 아닐 때 자동 등록) 전역 단축키와 미니 바 `F4 창고` 버튼·라디얼 휠 8시(`F4`) 동작을 연결해, 게임 포커스를 빼앗지 않고 백그라운드 스레드에서 창고·무기 보관함·가방 페이지를 누적 스캔합니다.
  - 스캔된 미리보기는 `CompanionRuntime.service.inject_stock_sync_analysis()`와 `GET /api/stash/sync-preview`를 통해 웹 `창고 & 루팅` 탭으로 자동 전달되어 1클릭 `[반영]` 및 되돌리기를 지원합니다(자동 DB 덮어쓰기 금지 유지).
- **우측 하단 단축키 HUD 1줄 자동 접기 (`hotkey_hud.py`, `hover_ui.py`, `core/api_service.py`, `web_ui/settings_drawer.js`)**:
  - `overlay.hotkey_hud_auto_collapse_sec.v1`(기본 7초, `0~30초`, `0`=항상 펼침)을 추가했습니다. HUNGER 활성 후 지정 시간이 지나면 전체 단축키 카드가 초슬림 1줄 반투명 안내 바(`F6 키를 눌러 오버레이 펼치기 · [라디얼] · F4 창고`)로 자동 접히고, 오버레이 ON/OFF·화면 문맥 전환·단축키 조작 시 다시 펼쳐집니다.
- **Lv.10→Lv.100(91pt) 단계별 숙련 로드맵, 세부 화면 프레임 강조·방향 화살표·카테고리 전환 배너 & 잔여 포인트 서브 추천 (`core/mastery_roadmap.py`, `growth_scan_overlay.py`, `core/api_service.py`, `local_api.py`, `web_ui/views/growth_view.js`)**:
  - 활성 빌드와 현재 랭크·장착 2직업을 바탕으로 Lv.10→100 총 91pt까지의 상위 카테고리→하위 스킬 단계별 로드맵(티어 해금 누적 포인트 마일스톤, 카테고리 전환 지점, 목표 레벨, 만렙 잔여 포인트 서브 추천)을 계산하는 `build_full_mastery_roadmap()` 및 `GET /api/growth/roadmap`을 구현했습니다.
  - `[` 키 숙련 세부 화면 오버레이에서 대상 스킬 프레임 강조 + 현재→다음 스킬 방향 화살표(`①→②`) + 해당 계열 핵심 단계가 끝나 타 카테고리로 이동해야 할 때 상단 전환 배너(`✔ 기교 핵심 단계 완료! → [뒤로] → [신체] 계열로 이동해 '무쇠 척추 0→5' 투자!`)를 표시하고, 웹 `캐릭터 & 성장` 탭에도 전체 91pt 단계별 로드맵과 서브 추천을 통합했습니다.
- **3단계 하이브리드 AI 자연어 명령 (`core/ai_commander.py`, `web_ui/ai_command_modal.js`, `web_ui/index.html`, `web_ui/app.js`, `/api/ai/*`, `build_tools/build_exe.py`)**:
  - **1단계 무료 로컬 한국어 파서(0ms·오프라인)**: 캐릭터 프로필 생성/전환, 레벨·숙련 포인트, 비전투 빌드/커스텀 스킬 순서, 2직업 레벨, 아이템 목표/보호, 오버레이 설정을 자연어로 즉시 해석합니다(전투 빌드 요청 시 비전투 정책을 안내하고 안전한 비전투 대안 제시).
  - **2단계 무료 웹 AI 프롬프트 브릿지(토큰 0원)**: 현재 프로필·공식 직업·허용 비전투 스킬 ID 스키마가 담긴 프롬프트를 1클릭 복사해 무료 ChatGPT/Gemini/Claude에 묻고, 돌아온 JSON을 엄격 검증·미리보기 후 1클릭 적용합니다.
  - **3단계 선택형 BYOK / 로컬 Ollama**: 무의존 `urllib.request`로 Google Gemini(AI Studio 무료 티어)·OpenAI 호환 API·로컬 Ollama(`127.0.0.1:11434`)를 직접 호출합니다. API 키는 로컬 SQLite에만 저장되며 응답에서는 마스킹되고, 모든 AI 출력은 허용 작업 화이트리스트 검증과 사용자 미리보기 확인을 거쳐야만 적용됩니다(`test_v230_future_fix_roadmap_hud_and_ai.py` 통과).
- **EXE 빌드 파일 잠금 사전 차단 & `START.bat` 불완전 번들 폴백 (`build_tools/build_exe.py`, `START.bat`)**:
  - 실행 중인 `PlayAssistant.exe`가 파일을 잠그고 있을 때 PyInstaller가 `_internal/games/`를 절반만 삭제하다 중단되지 않도록 사전 잠금 검사(`_check_target_unlocked`)를 추가했고, `START.bat`이 `_internal/games/hunger/game_spec.json` 존재 여부를 확인한 뒤 누락 시 소스 실행(`.venv\Scripts\pythonw.exe launcher.py`)으로 안전하게 폴백하도록 보강했습니다.

## v2.2.0 — 2026-12-17

### 자체 경량 SIMD 비전 엔진(`Zero-OpenCV` · ~90MB 감량) 제작 & 핵심 모듈 구조 리팩토링
- **Zero-OpenCV 자체 경량 C-SIMD 비전 엔진 (`core/vision_ops.py`, `vision_v2/*`, `map_overlay.py`, `quest_ocr.py`, `quest_auto_sync.py`, `diag_ui.py`, `farming_map.py`, `core/sample_collector.py`, `core/game_pack.py`)**:
  - 인게임 화면 위 직접 오버레이 경험을 그대로 유지하면서 약 90MB에 달하는 `opencv-python-headless`(`cv2`) 바이너리 의존성을 완전히 제거하고, 오버레이 UI 격자·아이콘·양피지 지도 검출에 특화된 순수 `NumPy + Pillow` C-SIMD 비전 백엔드(`core/vision_ops.py`)를 자체 제작했습니다.
  - `uint8 -> uint16` `mod-2^16` 링 누적합 고속 1D/2D 적분 `boxFilter`(1080p ~5ms, `int64` 기준 비트 단위 동일), 2D Real-FFT + 적분 분산 정규화 상호상관 `matchTemplate(TM_CCOEFF_NORMED)`, 언더플로 없는 포화 `uint8` SIMD 연산(`subtract`/`absdiff`/`compare`), 적분 형태학 연산(`MORPH_CLOSE`/`MORPH_OPEN`), 행 RLE Union-Find `connectedComponentsWithStats`(< 0.5ms), Jordan 8/4 쌍대성 + Jacob 단일 루프 Moore 경계 추적 `findContours(RETR_CCOMP)`를 구현해 기존 `test_vision_v2.py`·`test_v100`(무기 보관함)·`test_v083`(지도 테두리) 스위트를 `cv2` 미설치 환경에서도 100% 통과시켰습니다.
- **거대 단일 파일 분할 & `GameSpec` 창 탐색 결합도 해소 리팩토링 (`core/win32_window.py`, `games/hunger/growth_ocr.py`, `growth.py`, `quest_ocr.py`, `web_ui/views/*.js`, `web_ui/app.js`, `local_api.py`)**:
  - 10개 UI/오버레이 모듈(`hotkey_hud.py`, `hover_ui.py`, `map_overlay.py`, `auto_stock_sync.py` 등)이 HUNGER 전용 `quest_ocr.py`를 import하던 구조를 해소하고, 활성 `GameSpec.window` 규칙(`HUNGER`/`Tarkov`/`Tactical FPS`)을 자동 적용하는 `core/win32_window.py`로 독립시켰습니다(`quest_ocr.py` 재수출 하위 호환 100% 유지).
  - `growth.py`(2,354줄 → 1,408줄)에서 HUNGER 4탭·숙련 화면 OCR 스캐너 930여 줄을 `games/hunger/growth_ocr.py`로 분리했습니다(양방향 import 순환 참조 방지 검증 완료).
  - `web_ui/app.js`(1,796줄 → 576줄)에서 4개 탭 렌더러를 `web_ui/views/{briefing_view,stash_view,quests_map_view,growth_view}.js` ES 모듈로 분할하고, Windows 레지스트리의 `.js -> text/plain` 오매핑에 영향받지 않도록 `local_api.py`에 고정 `text/javascript; charset=utf-8` MIME 매핑을 적용했습니다.
- **Zero-OpenCV 슬림 `.exe` 패키징 기본화 (`build_tools/build_exe.py`, `build_tools/verify_home_builds.py`, `launcher.py`, `BUILD_ALL_HOME.bat`)**:
  - PyInstaller 빌더가 기본적으로 `--exclude-module cv2`를 적용해 전역/가상환경에 OpenCV가 설치된 PC에서 빌드하더라도 약 90MB의 불필요한 OpenCV DLL이 `.exe`에 포함되지 않도록 경량화했습니다(`test_v220_native_vision_engine_and_refactoring.py` 11건 통과).

## v2.1.0 — 2026-12-17

### 기동 전 네이티브 게임·안전 동의 허브, 3종 멀티 빌드 검증 키트(`BUILD_ALL_HOME.bat`), 다중 칸/분할 제약 처분 계산 & 출격 손익 통계
- **기동 전 네이티브 게임 선택·안티치트 동의 허브 & 실시간 게임 전환 재기동 (`core/launch_hub_tk.py`, `launcher.py`, `core/system_tray.py`, `app.py`, `companion_runtime.py`, `mini_bar.py`, `web_ui/`)**:
  - `PlayAssistant.exe` 기동 시(첫 실행, 미동의 게임, 또는 `--hub` 옵션) 게임 DB나 오버레이를 올리기 전에 경량 다크 네이티브 허브(`run_native_launch_hub`)를 먼저 띄워 게임 선택(`HUNGER` / `Escape from Tarkov` / `Call of Duty · Tactical FPS`), 안티치트 위험성 필수 동의, `다음부터 바로 시작`, `시스템 트레이로 조용히 상주`를 선택받고 즉시 해당 게임 모드로 진입합니다.
  - 시스템 트레이 우클릭 메뉴(`게임 선택 · 안티치트 안전 허브 열기` / `게임 팩 전환`)와 웹 허브 모달(`relaunch_now: true`)에서 다른 게임 선택 시 현재 세션을 안전 종료하고 새 게임 인스턴스를 즉시 기동(`relaunch_assistant`)합니다.
  - 게임 팩의 `capabilities`에 따라 `MiniControlBar`와 웹 네비게이션이 비지원 기능(예: 타르코프/FPS 팩의 HUNGER 전용 지도·성장 버튼)을 자동 정리하고, `second_screen_only` 팩에서는 `🛡 보조모니터 전용` 상태 배지를 표시합니다.
- **3종 `.exe` 멀티 프로필 빌더 & 집 게이밍 PC 원클릭 자동 검증 키트 (`build_tools/build_exe.py`, `build_tools/verify_home_builds.py`, `BUILD_ALL_HOME.bat`)**:
  - `--profile standard|portable|diag|all`을 지원해 `dist/PlayAssistant/PlayAssistant.exe`(표준 폴더형), `dist/PlayAssistant_Portable.exe`(단일파일 포터블), `dist/PlayAssistant_Diag/PlayAssistant_Diag.exe`(콘솔 진단형) 3종을 충돌 없이 나란히 생성하고 `dist/BUILD_MANIFEST.json`과 5종 시나리오 테스트 실행기(`dist/TEST_1~5_*.bat`)를 자동 작성합니다.
  - `launcher.py --smoke-test`와 `verify_home_builds.py`가 빌드된 모든 `.exe`에 대해 3개 게임 팩·JSON 시드·SQLite 마이그레이션·Win32 트레이 초기화/해제를 자동 검증하고 `dist/HOME_TEST_REPORT.txt`를 출력합니다.
- **실제 격자 크기(`2×1`·커스텀 셀)·스택 분할 제약 처분 계산 & 출격 손익 통계 (`stash_planner.py`, `core/raid_analytics.py`, `core/api_platform_mixin.py`, `core/api_service.py`, `local_api.py`, `web_ui/app.js`)**:
  - `use_real_footprint`(무기·방어구·가방 2칸 및 아이템별 커스텀 셀 크기 오버라이드)와 `full_stacks_only`(자투리 부분 스택 제외·완전 스택만 처분) 옵션을 `plan_stash_cleanup` 및 웹 정리 계산기에 추가했습니다.
  - `GET/POST /api/economy/raids`, `DELETE /api/economy/raids/<id>`와 웹 `창고 & 루팅 → 출격 통계` 패널을 추가해 귀환 정산 예상 판매액 연동 기록과 지역별 출격 횟수·생존율·누적/평균 순이익 통계를 제공합니다(`test_v210_build_profiles_hub_footprint_and_raids.py` 4건 통과).

## v2.0.0 — 2026-12-17

### 다중 게임 범용 플레이 어시스턴트 프레임워크 완성: 안티치트 안전 허브, 보조모니터 전용 정책 강제, 시드 데이터 JSON 외부화 & 모듈 분해
- **안티치트 위험도 고지 & 다중 게임 선택 허브 (`core/safety_gate.py`, `core/game_spec.py`, `core/game_pack.py`, `web_ui/hub.js`, `web_ui/index.html`, `web_ui/styles.css`)**:
  - `GameSpec`에 선언적 `SafetyProfileSpec`(`anti_cheat_name`, `genre`, `risk_level`, `overlay_policy`, `policy_version`, `summary_ko`, `bullet_warnings`)을 도입했습니다.
  - `GET /api/hub`, `POST /api/hub/acknowledge`, `POST /api/hub/bootstrap-starter` 엔드포인트와 다크 전술 허브 모달 UI(`web_ui/hub.js`)를 구현해 최초 실행 및 게임 전환 시 안티치트 위험성과 비개입 원칙을 투명하게 고지·동의받으며, **`다음 실행부터 바로 시작(skip_hub_on_startup)`** 체크로 반복 실행 시 클릭 마찰을 없앴습니다(선택된 단 1개 게임만 메모리에 로드해 비활성 게임 오버헤드 0%).
- **장르별 레퍼런스 게임 팩 2종 신설 및 커널 AC 보조모니터 전용 모드 강제 (`games/tarkov/`, `games/tactical_fps/`, `hover_ui.py`)**:
  - `games/tarkov/game_spec.json` (`Escape from Tarkov`: BattlEye 고지, 루블 `₽` 통화, 64px 슬롯 격자, `[메인/카파/하이드아웃]` 태그 문법, 샘플 카탈로그) 및 `games/tactical_fps/game_spec.json` (`Call of Duty / Tactical FPS`: RICOCHET 커널 AC 엄격 고지, XP 단위, 위장/총기해금 체크리스트 문법)을 추가했습니다.
  - `overlay_policy == "second_screen_only"`인 게임 팩에서는 `HoverBar.start()`와 `start_full_slot()`이 인게임 오버레이·화면 캡처를 코드 레벨에서 자동 차단하고 웹 UI도 `2ND-SCREEN SAFE MODE`로 전환됩니다.
- **정적 게임 데이터 2,390줄 JSON 외부화 & 대형 파일 모듈 분해 (`core/game_data_loader.py`, `games/hunger/data/*.json`, `core/api_platform_mixin.py`, `web_ui/settings_drawer.js`)**:
  - `quest_chain_seed.py`(845→238줄), `growth_seed.py`(916→61줄), `quest_map_guide.py`(1,240→310줄)의 순수 데이터를 `games/hunger/data/quest_chains.json`·`growth_seed.json`·`map_guides.json`으로 분리하고 PyInstaller `_MEIPASS` 호환 Lazy 로더로 연결했습니다.
  - `core/api_service.py`에서 `core/api_platform_mixin.py`를, `web_ui/app.js`에서 `web_ui/hub.js`와 `web_ui/settings_drawer.js`를 각각 분리하고 `core/*`의 상위 모듈 순환 import 가능성을 제거했습니다(`test_v200_multigame_hub_json_data_and_safety.py` 4건 통과).

## v1.3.0 — 2026-12-17

### `.exe` 시스템 트레이 상주, 다해상도 아이콘 임베딩, 게임 팩 런타임 전환 & 한글패치 1클릭 번역 롤백
- **무의존 64비트 Win32 시스템 트레이 컨트롤러 & 다해상도 `.ico` 생성기 (`core/system_tray.py`, `core/icon_asset.py`, `app.py`, `mini_bar.py`, `build_tools/build_exe.py`)**:
  - 외부 패키지(`pystray`/`Pillow`) 없이 표준 `struct`+`zlib`만으로 다크 전술 엠블럼 PNG 및 다해상도(16/32/48/64px) `.ico`를 생성해 PyInstaller `--icon`과 Win32 `CreateIconFromResourceEx` 인메모리 트레이 아이콘(활성 민트색 / 대기 시안색)에 공통 활용합니다.
  - 미니 컨트롤 바에 **`▽` (트레이로 숨김)** 버튼을 추가해 화면에 플로팅 바를 띄우지 않고도 전역 단축키(`F5`/`F6`/`[`/`]`/라디얼 휠)와 내장 웹 컴패니언(`127.0.0.1:4173`)을 그대로 사용할 수 있으며, 트레이 우클릭 메뉴(웹 대시보드 / 미니 바 표시 / 오버레이 토글 / 단축키 HUD 토글 / 게임 팩 선택 / 고급 관리창 / 종료)와 종료 시 `NIM_DELETE` 깔끔한 정리를 지원합니다.
- **영구 런처 설정 & 무콘솔 기동 (`core/game_pack.py`, `launcher.py`, `core/api_service.py`, `local_api.py`, `START.bat`)**:
  - `%LOCALAPPDATA%\PlayAssistant\launcher_config.json`에 기본 게임 팩(`active_game_id`), 포트, **실행 시 트레이로 조용히 시작(`start_minimized_to_tray`)** 옵션을 영구 저장하고 `POST /api/games/select` 및 웹 `⚙ 설정` UI와 연결했습니다.
  - `launcher.py`의 중복 실행 브라우저 재활성화 호출(`open_browser`)을 보완하고, `START.bat`이 빌드된 `PlayAssistant.exe` 또는 `.venv\Scripts\pythonw.exe`를 우선 기동해 검은 CMD 콘솔 창이 남지 않도록 개선했습니다.
- **한글패치 번역 이력 조회 & 1클릭 롤백 엔진 (`core/translation_rollback.py`, `core/api_service.py`, `local_api.py`, `web_ui/api.js`, `web_ui/app.js`)**:
  - `GET /api/translations/history`, `POST /api/translations/rollback` API와 웹 `⚙ 설정 · 고급` 서랍의 **한글패치 번역 이력 & 1클릭 롤백** 섹션을 신설했습니다.
  - 개인 창고/가방 보유량(`HA_StashInventory`), 퀘스트 진행도(`HA_UserQuestProgress`), 과거 검색 별칭(`aliases`)을 100% 보존한 채 **`직전 패치 취소(undo_latest)`**, **`특정 패치 시점 복원(restore_to)`**, **`원본 기본명 초기화(reset_base)`**를 단일 트랜잭션으로 수행합니다(`test_v130_tray_rollback_and_launcher.py` 4건 통과).

## v1.2.0 — 2026-12-17

### OpenCV/OCR 인식 엔진 2차 고도화, 맥락형 단축키 HUD & 1클릭 아이콘 오인식 교정
- **네이티브 Python WinRT OCR & 고속 캡처 백엔드 어댑터 (`core/native_ocr.py`, `core/capture_backends.py`, `vision_v2/ocr_adapter.py`, `vision_v2/hover_bridge.py`, `core/game_pack.py`)**:
  - `winrt` / `winsdk` 설치 시 PowerShell 프로세스·임시 PNG 없이 인메모리 BGRA8 `SoftwareBitmap`으로 ~15~35ms에 직접 OCR을 수행하며, 미설치 환경에서는 기존 상주 PowerShell WinRT 워커로 자동 폴백합니다.
  - `dxcam`(DXGI Desktop Duplication) 설치 시 자동 활용하고 미설치·멀티모니터 경계에서는 순수 `SRCCOPY` Win32 BitBlt로 안전 폴백하는 `create_best_capture_backend()`를 구축했습니다.
- **조명/감마/HDR 내성 3중 결합 매칭 (`core/matching_math.py`, `vision_v2/matcher.py`)**:
  - 기존 SQLite 템플릿(`vision_v2.templates.v1` / `wide_templates.v1`) 저장 포맷을 변경하지 않고, 런타임 인덱스에서 `Zero-mean BGR(0.62) + 5~95% 백분위 클램핑 Luma 에지 실루엣(0.23) + 노출 정규화 반대색도(0.15)`를 단일 단위 노름 벡터(`6*M`)로 결합해 단일 BLAS 연산 속도를 유지하면서 어두운 배경·HDR 하이라이트·유사 형상 타 재질 구분력을 크게 높였습니다.
- **1클릭 아이콘 템플릿 초기화·오인식 이전 (`core/icon_override.py`, `core/api_service.py`, `local_api.py`, `web_ui/api.js`, `web_ui/app.js`)**:
  - `GET /api/vision/templates`, `POST /api/vision/forget`, `POST /api/vision/reassign` API와 웹 아이템 상세 서랍의 **인식 아이콘 교정** 섹션을 추가해 오학습된 아이콘을 1클릭으로 비우거나 올바른 아이템 ID로 즉시 이동할 수 있습니다.
- **`HoverBar` 공유 프레임 브로커 연결 & 맥락형(Context-Aware) 단축키 HUD (`core/hud_context.py`, `hotkey_hud.py`, `hover_ui.py`)**:
  - `HoverBar`가 단일 `SharedFrameBroker`를 보유해 호버 OCR 진행 중 전체 슬롯 스캔을 자동 양보하고 프레임을 공유합니다.
  - 우측 하단 반투명 단축키 HUD가 현재 활성 문맥(`필드` / `인벤·창고` / `지도 핀` / `성장 스캔`)을 자동 감지해 헤더와 핵심 단축키 배지를 강조 표시합니다(`test_v120_vision_ocr_and_context_hud.py` 5건 통과).

## v1.1.0 — 2026-12-17

### 타 게임 범용 프레임워크 1차 고도화, 귀환 정산(Post-Raid Triage) UX, 환경 자가진단 & 원클릭 EXE 빌더
- **공유 프레임 · 레이아웃 캐시 버스 (`core/frame_broker.py`, `full_slot_overlay.py`)**:
  - `CaptureBackend` 프로토콜과 `SharedFrameBroker`(TTL 프레임 캐시, 256바이트 지문 기반 레이아웃 캐시, `mark_hover_busy` 호버 우선권 양보, 성능 텔레메트리)를 구현하고 `FullSlotOverlaySession`에 선택적 브로커 연결을 추가했습니다.
- **다중 게임 팩 계약 & 1초 환경 자가진단 (`core/game_pack.py`, `core/paths.py`, `core/game_spec.py`, `games/_template/game_spec.json`)**:
  - PyInstaller `_MEIPASS`와 소스 실행을 모두 지원하는 `core/paths.py`와 `games/*/game_spec.json` 자동 탐색(`discover_game_packs`), 제2의 게임 제작용 표준 템플릿(`games/_template/game_spec.json`)을 추가했습니다.
  - 런타임·OpenCV·아이템/한패 매핑·학습 템플릿·게임 팩 상태를 50ms 이내로 점검하는 `run_preflight_check()` 및 `/api/preflight`·`/api/games` 엔드포인트를 구축하고 웹 `⚙ 설정 · 고급` 서랍에 통합했습니다.
- **귀환 정산(Post-Raid Triage) 엔진 & 1클릭 창고 반출 (`core/triage.py`, `core/api_service.py`, `local_api.py`, `web_ui/api.js`, `web_ui/app.js`)**:
  - 탈출 직후 가방 아이템을 `제출 가능(turn_in_ready)` · `창고 보관(keep_store)` · `즉시 판매(safe_sell, 예상 수익 합계·최고가 상인)` · `확인 필요(verify_needed)` 4버킷으로 자동 분류합니다.
  - `POST /api/triage/deposit`으로 보관품만 또는 가방 전체를 원자적으로 창고에 합산 반출하며 `HA_InventoryChange` 되돌리기 이력을 함께 기록합니다.
- **무콘솔 원클릭 `.exe` 런처 & PyInstaller 빌더 (`launcher.py`, `build_tools/build_exe.py`)**:
  - Per-Monitor DPI Awareness v2, Windows 단일 인스턴스 뮤텍스(중복 실행 시 기존 대시보드 활성화), `--game <game_id>` 전환을 지원하는 `launcher.py`와 원커맨드 `PlayAssistant.exe` 빌더(`python build_tools/build_exe.py`)를 추가했습니다(`test_v110_framework_triage_and_packaging.py` 통과).

## v1.0.3 — 2026-12-17

### HUNGER 기본 키 완전 무충돌 키맵 정리, 마우스 뒤로/앞으로 라디얼 휠 및 우측 하단 반투명 단축키 안내 HUD
- **HUNGER 기본 키 설정 대조 · 무충돌 키맵 개편 (`app.py`, `hover_ui.py`, `mini_bar.py`, `core/sample_collector.py`, `core/api_service.py`, `local_api.py`, `web_ui/`)**:
  - HUNGER 기본 키인 **`F9`(퀘스트 추적기 모드 변경)**와 **`F10`(HUD 전환)** 및 `WASD/Alt/Q/E/I/J/M/V/L/1~6/0`·스팀 `F12`와 일절 충돌하지 않도록 전역 퀘스트 동기화 키를 **`F5` (`0x74`)**로, 옵트인 표본 수집기 기본 키를 **`F3` (`0x72`)**으로 변경했습니다(`F5` 퀘스트 · `F6` 오버레이 · `F7` 관리창 · `[` 성장 · `]` 지도 핀 · `\` 또는 마우스 측면 라디얼 휠).
- **마우스 뒤로가기(`MB4`) · 앞으로가기(`MB5`) 라디얼 휠 트리거 추가 (`radial_menu.py`, `app.py`, `hover_ui.py`, `core/api_service.py`, `web_ui/app.js`)**:
  - `RADIAL_KEY_PRESETS`에 **`mouse_back` (마우스 뒤로가기 · `VK_XBUTTON1 0x05`)**, **`mouse_forward` (마우스 앞으로가기 · `VK_XBUTTON2 0x06`)**, **`f3` (`0x72`)**를 추가했습니다.
  - 저수준 마우스 훅(`WH_MOUSE_LL`)을 전혀 사용하지 않는 읽기 전용 `GetAsyncKeyState` 상승 에지 감시자(`RadialMouseTriggerWatcher`)를 구현해, **HUNGER 창이 활성 상태일 때만** 동작합니다(웹 브라우저·탐색기 등 게임 외부에서는 일반 뒤로/앞으로 버튼 그대로 유지 · 키보드 키/`OFF` 선택 시 백그라운드 CPU 0%).
- **우측 하단 반투명 단축키 안내 HUD 신설 (`hotkey_hud.py`, `hover_ui.py`, `mini_bar.py`, `core/api_service.py`, `web_ui/app.js`)**:
  - 클릭 통과(`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`) · 캡처 제외(`WDA_EXCLUDEFROMCAPTURE`) · 부드러운 전체 투명도(`LWA_ALPHA`, 기본 `58%`, 웹 설정에서 `20%~95%` 슬라이더 조절 및 ON/OFF 가능)를 적용한 소형 다크 안내 카드를 게임 창 우측 하단(하단 바 위 여백)에 표시합니다.
  - 현재 선택한 라디얼 휠 키(마우스 측면 버튼 포함)와 오버레이 상태(`● ON` / `● 대기`)를 실시간 반영하며, HUNGER 창 비활성화 시 즉시 숨기고 미니 컨트롤 바의 **`⌨`** 버튼으로도 1클릭 토글할 수 있습니다(`284/284` 자동 테스트 통과).

## v1.0.2 — 2026-12-17

### 무기 보관함 실시간 호버 학습 수정, `[` 키 4탭 통합 동기화(능력·숙련·경험치·2직업) 및 캐릭터/직업별 비전투 능력 추천
- **무기 보관함 실시간 호버 학습 근본 원인 수정 (`hover_ocr.py`, `test_v102_weapon_hover_and_growth_sync.py`)**:
  - PowerShell 호버 워커가 넓은 무기 칸(`164×80px`, `52,480`바이트) BGRA 패치를 전송할 때 `hover_ocr.py:375`가 `4 * 80 * 80`만 허용해 워커를 중단시키던 오류를 수정했습니다(`not in (4 * 80 * 80, 4 * 164 * 80)`).
  - 실제 스팀 스크린샷(`리온`·`볼랑`)으로 `HoverOCR` → `OpenCVHoverWorker` → `72×36` 무기 템플릿 자동 학습(`vision_v2.wide_templates.v1`) → 깨끗한 무기 보관함 매칭 및 창고 재고 동기화(`리온 1`, `볼랑 3`) E2E 회귀 검증을 완료했습니다.
- **`[` 키 4탭 통합 동기화 — `경험치` 탭 & `직업` 2슬롯(채집+제작) 공식 한글패치 대응 (`growth.py`, `economy.py`, `growth_scan_overlay.py`, `recommendation.py`)**:
  - 별도 단축키를 추가하지 않고 **`[` 키 하나**로 `능력`·`숙련(해골/세부)`·`경험치`·`직업` 4개 캐릭터 탭을 자동 판별·동기화합니다.
  - **2직업 동기화**: 공식 한글패치 9개 직업명(`수집가`·`박물학자`·`보존가`·`복식 제작자`·`의사`·`요리사`·`장인`·`야금술사`·`총기 장인` + 기존 별칭 호환)을 반영하고, 복합어 우선 매칭으로 `총기 장인`→`장인` 오매칭을 차단했습니다. `Economy.set_equipped_professions()`로 채집+제작 2슬롯을 `HA_professions`와 `HA_UserProfile` 주/보조 컬럼에 원자적으로 동기화합니다.
  - **경험치(`경험치`) 탭 동기화**: `프레스티지` 문구가 `능력` 탭으로 오분류되던 문제를 수정하고, 레벨(`1..100`)·현재/목표 경험치(`N / M`)·진행률(%)·프레스티지 레벨을 `HA_UserProfile`과 `profile.xp.p{id}` 설정에 저장합니다.
  - **숙련 세부 계열(`mastery_branch`) 개선**: 실제 스팀 `생존` 세부 화면(`함정 탐지` Tier II `0/5` + `숙련 포인트 3`) 검증을 반영해 우측 패널 스캔 범위를 확장(`y=36%..92%`, `초기화`/`강화` 버튼 비용 제외)해 해골 개요(`0pt`)와 세부 계열(`3pt`) 모두 잔여 포인트를 정확히 읽고, 세부 계열 순서 카드는 좌측 스킬 트리를 가리지 않는 우하단 여백에 배치했습니다.
- **캐릭터 6인·직업별 비전투 능력 선행 가이드, Migration v6 및 웹 UI 강화 (`growth_seed.py`, `migrations.py`, `core/api_service.py`, `local_api.py`, `web_ui/api.js`, `web_ui/app.js`)**:
  - `_LIVING_SCAN_ALIASES`를 공식 6인(`가브리엘`·`에바`·`휴고`·`마리`·`오토`·`세린`)으로 바로잡고 `label_ko` → `name_ko` `KeyError`를 수정했습니다.
  - 각 캐릭터별 Lv.3/6/9 자동 해금(포인트 배분 없음)·추천 2직업 조합·장착 직업별 우선 팁·추천 비전투 빌드·Lv.100 프레스티지 교차 능력 1순위(비전투 유틸리티 한정)를 추가했습니다.
  - **Migration v6 (`_apply_v6_growth_catalog_korean_sync`)**: 개인 테이블을 일절 건드리지 않고 `HA_Skill` 카탈로그를 공식 한글패치 숙련명(`대체 탈출로`·`살금살금`·`숨 고르기`·`강철 척추`·`블러드하운드`·`함정 탐지` Tier 2 `0/5` + 생존 Tier 1 `신중한 처치`/`재주 좋은 손` 등)으로 갱신합니다.
  - REST API(`GET /api/growth`에 `xp_snapshot`·`ability_guide` 포함, `POST /api/growth/xp`, `POST /api/professions` 2슬롯 동시 저장) 및 웹 `캐릭터 & 성장` 탭(경험치/프레스티지 진행 바·캐릭터 능력/추천 조합 카드·2직업 동시 저장 UI)을 업데이트했습니다(`281/281` 자동 테스트 통과).

## v1.0.1 — 2026-12-16

### 프레임리스 다크 플로팅 미니 바 & 클릭리스 6방향 홀드-앤-릴리즈 라디얼 휠
- **프레임리스 다크 플로팅 미니 컨트롤 바 (`mini_bar.py`)**:
  - `overrideredirect(True)`를 적용해 Windows 기본 하얀색 제목 표시줄을 완전히 제거하고, 1px 다크 테두리·좌측 실시간 상태 스트라이프·자유 드래그 그립(`⋮⋮`, 다중 모니터 좌표 `mini_bar.pos.v1` 저장)·컴팩트 알약 접기/펼치기(`◀`/`▶`)·항상 위 고정(`📌`, `mini_bar.topmost.v1`)·깔끔한 종료(`×`) 버튼으로 전면 개선했습니다(`WDA_EXCLUDEFROMCAPTURE` 유지).
- **클릭리스 6방향 홀드-앤-릴리즈 라디얼 휠 (`radial_menu.py`, `app.py`, `hover_ui.py`, `core/api_service.py`, `web_ui/app.js`)**:
  - 저수준 키보드/마우스 훅(`WH_KEYBOARD_LL`) 없이 공식 Win32 `RegisterHotKey`(id=606) + `GetCursorPos()`/`GetAsyncKeyState()`만으로 동작하며, 표시 중에도 `WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`와 `WDA_EXCLUDEFROMCAPTURE`를 유지해 게임 포커스 탈취 및 클릭 오발을 원천 차단합니다(비표시 시 백그라운드 CPU 0%).
  - 기본 트리거 키 **`\` (백슬래시)**를 누른 채 커서를 원하는 방향으로 살짝(≥ 36px) 옮기고 떼면 즉시 실행(12시 오버레이 ON/OFF · 2시 지도 핀 · 4시 성장·숙련 순위 · 6시 대시보드 · 8시 창고 스캔 · 10시 퀘스트 동기화), 중앙 데드존에서 떼거나 `Esc` 입력 시 취소되며, 짧게 탭(`260ms` 미만)한 경우 탭 선택 모드로 자연스럽게 이어집니다.
  - 웹 `⚙ 설정 · 고급` 서랍에서 트리거 키(`\` / `~` / `Alt+Q` / `Alt+E` / `F4` / `OFF`)를 재시작 없이 실시간 변경할 수 있습니다(`PostThreadMessageW 0x8002`).

## v1.0.0 — 2026-12-16

### 무기 보관함 인식, `[` 키 캐릭터 성장 스캔·숙련 해골 순위 오버레이 및 Sprint 4 상인 시세·직업 재료·온보딩 통합
- **무기 보관함(`무기 보관함` / `weapon_locker`) 전면 지원 (`vision_v2/geometry.py`, `vision_v2/landmarks.py`, `vision_v2/matcher.py`, `vision_v2/hover_bridge.py`, `vision_v2/engine.py`, `hover_ocr.py`, `hover.py`, `full_slot_overlay.py`, `auto_stock_sync.py`, `diag_ui.py`)**:
  - 좌측 5열×6행 넓은 2:1 무기 슬롯(`164×80px`, 가로 피치 `2×pitch`, 해상도 비례)을 고속 SIMD 테두리 맵으로 자동 검출(`_find_wide_lattice_grids`)해 기존에 `shop`으로 오분류되던 무기 보관함을 `weapon_locker`로 정확히 분류했습니다(실제 스팀 스크린샷 `24/30` 슬롯·가방 `0/22` 100% 일치, 웜 캐시 `9.86ms`).
  - 총기 우하단 탄약 표기(`0/110`, `0/264`)를 스택 수량으로 오독하지 않도록 넓은 무기 슬롯을 `qty=1` 고정 + 우하단 탄약·우상단 손 아이콘·좌상단 등급 점 마스킹(`_WIDE_MASK_72x36`) 처리했습니다.
  - 전용 `72×36` 마스킹 NCC 무기 템플릿 저장소(`vision_v2.wide_templates.v1`)와 실시간 호버 `164×80` 메모리 패치 스트리밍 자동 학습을 추가해 기존 정사각형 템플릿·75바이트 DB를 100% 보존하면서 무기 보관함 전체 슬롯 색상 테두리(`full_slot_overlay`) 및 일반 보관함+무기 보관함 다중 탭 창고 재고 동기화(`StashPageAccumulator`)를 지원합니다.
- **`[` 키 캐릭터 성장 스캔 & 숙련(해골) 카테고리·하위 스킬 순위 오버레이 (`win_ocr.py`, `growth.py`, `growth_scan_overlay.py`, `app.py`, `hover_ui.py`, `mini_bar.py`)**:
  - `win_ocr.recognize_boxes()`로 WinRT OCR 줄 단위 픽셀 바운딩 박스를 반환해 해상도에 무관하게 게임 UI 텍스트 좌표를 정확히 복원합니다.
  - 전역 단축키 **`[` (`VK_OEM_4 = 0xDB`, id=605)** 및 미니 컨트롤 바 `[ 성장 가이드` 버튼 추가:
    - `능력` 탭: 캐릭터명·레벨(`Lv.1~100`) 스캔 후 활성 프로필 자동 갱신 + Lv.3/6/9 해금 요약 표시.
    - `직업` 탭: 채집/제작 직업 2종 및 레벨(`1~300`) 스캔 후 `HA_professions`·프로필 자동 저장 + 시너지/재료 구간 안내.
    - `숙련 개요(해골)` 탭: `기교`·`신체`·`생존`·`근접 전투`·`총기술` 5개 계열 실좌표 및 잔여 숙련 포인트 자동 판별, 이미 투자했거나 빌드 외로 잘못 찍은 스킬이 있어도 남은 스킬·계열 누적 포인트를 반영해 비전투 계열 옆에 **`①②③` 순위 배지**를, 좌측 여백에 **카테고리별 하위 스킬 투자 순서(`1→2→3...`) 로드맵 카드**를 표시합니다(마우스 호버 시 해당 계열 실시간 강조 · `근접 전투`/`총기술`은 `전투 제외` 명시 배제 · `WDA_EXCLUDEFROMCAPTURE` + 클릭 통과 + 비표시 시 0% CPU).
    - `숙련 세부 계열` 탭: 관측된 노드 옆 순위 배지·`X/Y` 랭크 반영 및 해당 계열 전체 하위 투자 순서 카드 표시.
- **Sprint 4 · 상인 실매입가, `동/칸`, 선택 직업 제작 재료 연동 & 3단계 온보딩 (`recommendation.py`, `stash_planner.py`, `core/api_service.py`, `local_api.py`, `web_ui/api.js`, `web_ui/app.js`)**:
  - `ProfileRecommendationCache`가 `HA_quotes`(최고 매입 상인/단가), `HA_professions`, `HA_recipe_jobs`를 배치 로드해 `ItemDecision`과 `plan_stash_cleanup()`에 `best_trader`, `best_trader_price`, `effective_unit_price`, `value_per_slot(동/칸)`, `profession_material`, `profession_note`를 반영합니다(진행 중 `Q!` 최우선 원칙 유지).
  - 옵트인 설정 **`내 직업 제작 재료 자동 보호`(`overlay.protect_prof_mats.v1`)** 추가: 활성화 시 선택 직업 재료의 처분·판매 추천을 차단하고 보호 대상으로 분류합니다.
  - REST API 확장(`GET /api/growth/mastery-plan`, `POST /api/economy/quotes`, `GET/POST /api/professions`) 및 웹 UI 통합(`출격 브리핑` 3단계 온보딩 가이드 · `창고 & 루팅` 실매입가/`동/칸`/직업 재료 배지 · `아이템 상세` 인라인 매입가 기록 · `캐릭터 & 성장` 해골 카테고리/하위 스킬 순위 및 직업 관리 · `⚙ 설정` 직업 재료 보호 토글).

## v0.9.0 — 2026-12-16

### 게이머 중심 UX/UI 전면 개편 및 단일 실행 통합 (Agile Sprints 1–3)
- **Sprint 1 · `START.bat` 단일 실행 통합 & 초소형 다크 미니 컨트롤 바 (`companion_runtime.py`, `mini_bar.py`, `app.py`, `local_api.py`, `hover_ui.py`, `START_WEB.bat`)**:
  - `START.bat` 1회 실행으로 데스크톱 오버레이·단축키 호스트와 내장 `127.0.0.1:4173` 로컬 웹 서버(`CompanionRuntime`, `integrated=True`, 포트 충돌 자동 회피)가 단일 프로세스로 기동되고 Edge/Chrome `--app` 무테두리 창이 자동 오픈됩니다.
  - 기존 1160×780 회색 Tkinter 관리창은 기본 숨김(`⚙ 고급` 버튼 또는 `--legacy`로 언제든 열람 가능)으로 전환하고, 1줄 다크 미니 컨트롤 바(`F6 오버레이` · `F9 퀘스트` · `] 지도 핀` · `대시보드 열기` · `⚙ 고급`, `WDA_EXCLUDEFROMCAPTURE` 적용)로 대체했습니다. 미니 바를 닫으면 서버·오버레이·단축키가 동시에 깔끔히 종료됩니다.
  - `START_WEB.bat`은 실행 중인 통합 서버를 감지해 웹 창만 포커스하거나 미실행 시 `START.bat`을 호출하는 단일 진입점으로 통일했습니다.
- **Sprint 2 · 게임 루프 4탭 웹 UX 개편, 출격 브리핑 & 1클릭 지도 핀 보정 (`raid_briefing.py`, `core/api_service.py`, `local_api.py`, `web_ui/index.html`, `web_ui/styles.css`, `web_ui/api.js`, `web_ui/icons.js`, `web_ui/app.js`)**:
  - 기존 7탭 ERP형 웹 화면을 익스트랙션 코어 루프에 맞춘 **4탭(`1. 출격 브리핑` · `2. 창고 & 루팅` · `3. 퀘스트 & 지도` · `4. 캐릭터 & 성장`)**으로 재설계하고, 오버레이 설정(고가 기준·미래 테두리 불투명도 슬라이더 10~100%·0.8초 컴팩트/상세 전환·인식 엔진)·프로필 생성·표본 수집(개발자 도구)은 좌하단 **`⚙ 설정 · 고급` 서랍**으로 완전 격리했습니다.
  - **출격 브리핑 (`raid_briefing.py`, `GET /api/briefing`)**: 3개 원정 맵별 활성 퀘스트 묶음(지나간 선행 제외), 필요 열쇠(자크 폴리·납골당·은/청동 열쇠 등 실시간 창고 보유 여부 확인), 부족 파밍 품목 및 추천 1순위 맵을 한 화면에 집계합니다.
  - **퀘스트 & 지도 1클릭 좌표 보정 (`GET /api/maps/<id>/pins`, `GET /api/maps/<id>/image`, `POST /api/maps/pin-override`, `POST /api/maps/pin-reset`)**: NPC 체인 타임라인(`#1→#10`, 완료/선행 자동 접기) 옆 인터랙티브 지도에서 핀 클릭 → `핀 위치 보정` → 지도 클릭만으로 `HA_MapBookmark` 좌표를 저장해 다음 `]` 인게임 오버레이에 즉시 반영합니다(경로 순회 차단 화이트리스트 적용).
  - **실시간 오버레이 설정 (`GET/POST /api/settings/overlay`)**: 웹 `⚙ 설정`에서 조절한 불투명도·컴팩트 모드·고가 기준이 SQLite 변경 감지를 통해 실행 중인 데스크톱 오버레이에 자동 반영됩니다.
- **Sprint 3 · 0.8초 Verdict 컴팩트 호버 HUD, 가방 꽉 참 실시간 교체 추천 & 지도 핀 겹침 분산 (`hover_border.py`, `loot_hint.py`, `hover.py`, `map_overlay.py`)**:
  - `Border(compact=True)` 기본 0.8초 Verdict 모드로 핵심 3줄(교체/퀘스트/미래 퀘스트 → 중복 프로필 태그를 제거한 창고·가방·기준가 → 가방/묶음)만 간결하게 표시합니다(설정에서 전체 상세 모드 전환 가능).
  - 화면 가방이 가득 찼을 때(`18/18칸` 등) `loot_hint.full_bag_swap_line()`이 안전한 교체 후보(`교체 추천(퀘스트)` 또는 `+N동 순증`)를 호버 카드 최상단에 1줄로 안내합니다(보호·퀘스트·미확인 품목 제외, 읽기 전용).
  - `map_overlay.declutter_pin_positions()`로 같은 건물에 몰린 `]` 지도 핀들을 방사형(반경 18px + 점선 연결선)으로 자동 분산해 번호 가림을 없앴습니다(`test_v090_ux_redesign.py` 4건 포함 전체 **264/264 통과**).

## v0.8.3 — 2026-12-16

### 스토리 퀘스트 순서·선행 DAG SQLite DB화(Migration v5), 완료 탭 판별, 지도 퀘스트 핀 정밀 보정 및 미래 퀘스트 테두리 70% 조정
- **스토리 퀘스트 순서·선행 관계 SQLite 이관 v5 (`quest_chain_seed.py`, `migrations.py`, `Database/00_HungerAssistant_Schema_Master.sql`, `Database/README.md`)**:
  - 5개 NPC 스토리 퀘스트 전체 48종(엘루아즈 10 · 루이 10 · 피로 9 · 레이노 9 · 스위트 씨 9 + 사이드 `약간의 뇌물` 1)과 엄격한 선행 관계 47간선을 `HA_QuestChain`, `HA_QuestPrerequisite`, 복합 인덱스 2종, `HA_V_QuestChainProgress` 뷰로 구축했습니다(개인화 테이블 무변경 · 이관 전 자동 백업 · `test_schema.py` 마스터 SQL 완전 일치 검증).
  - `quest_names.py`에 `Sweet Secrets`(`일기 챙기기`) 매핑을 추가해 카탈로그 퀘스트 한글 연결을 **65/65 (100%)**로 완성하고, HUNGER Companion 한글 별칭(`분위기를 살피다`, `식은 죽 먹기` 등) 매칭을 추가했습니다.
- **선행 퀘스트 자동 제외/완료 추론 및 일지 완료 탭 오인식 차단 (`recommendation.py`, `quest_ocr.py`, `quest_auto_sync.py`, `core/api_service.py`, `web_ui/app.js`)**:
  - 후행 퀘스트(예: 엘루아즈 #6 `꼭 필요한 것들`)가 진행 중이면 미동기화 또는 OCR로 남았던 선행 퀘스트(#1~#5 `반죽 만들기`, `마지막 불씨` 등)를 미래 퀘스트 강조·전체 슬롯·지도 핀에서 즉시 제외합니다(수동 확정 `manual_confirmed=1` 항목은 항상 보존).
  - `F9` / 자동 퀘스트 동기화 시 `auto_complete_prereqs=True`로 지나간 선행 퀘스트를 동일 트랜잭션·되돌리기 배치 안에서 `completed (chain_inferred)`로 정리합니다.
  - 일지 상단 `[!]`(진행 중) vs `[✓]`(완료한 퀘스트) 탭을 자동 판별(`_detect_journal_tab`)해 완료 탭을 스캔했을 때 `in_progress`가 아닌 `completed`로 반영되도록 수정했습니다.
  - 로컬 API(`/api/quests`) 및 다크 웹 UI 퀘스트 카드에 체인 단계 배지(`엘루아즈 메인 #6/10`), `선행 자동 완료` 배지, Companion 별칭 표시를 추가했습니다.
- **`]` 인게임 지도 퀘스트 핀 정밀 보정 및 테두리 잠금 안정화 (`quest_map_guide.py`, `map_overlay.py`, `hover_ui.py`)**:
  - 3개 공식 원정 지도 0.02 격자 실측 대조로 **물 떠보기 · 분위기를 살피다** 3개 샘 위치(사를라 농장 `(0.275, 0.865)` 장제사 건널목 서쪽 동편 강변 합류지 · 자크 다리 `(0.415, 0.880)` 함락된 후위대 직전 · 어두운 숲 `(0.815, 0.435)` 콘스탄티우스 북쪽)와 납골당(`0.760, 0.885`), 구덩이(`0.645, 0.500`), 정찰병 야영지(`0.330, 0.818`)를 수정하고, 누락됐던 스토리 퀘스트 핀(건라인 요새, 가르니에 농장, 가브로슈 캠프, 상 루주 요새, 피로의 수송대/동굴, 감시탑 4종, 검은 나무 방앗간, 숲속 별장 등)을 모두 보강했습니다.
  - `resolve_map_quest_pins()`에서 완료·제외·선행 완료 퀘스트를 완전히 제외하고, 개인 `HA_MapBookmark` 컬럼 쿼리 수정 및 퀘스트 연결 북마크 좌표 오버라이드(사용자별 미세 보정)를 지원합니다.
  - `detect_ingame_map_rect()`에 행/열 42% 점유율 트리밍을 추가해 테두리 16px 흔들림을 제거했고, 지도 오버레이가 열려 있을 때는 아이템 호버/전체 슬롯 스캔을 자동 일시 정지합니다.
- **미래 퀘스트 테두리 불투명도 70% 상향 (`full_slot_overlay.py`)**:
  - 실게임 피드백을 반영해 미래 퀘스트 전용 레이어 불투명도를 `50% (128)` → **`70% (179)`**로 상향했습니다(`test_v083_quest_chain_and_map_pins.py` 4건 포함 전체 **260/260 통과**).

## v0.8.2 — 2026-12-16

### FPS/CPU 병목·오버레이 자가 꺼짐 해결, 미래 퀘스트 테두리 50% 반투명화, 다중 퀘스트 8~12배 고속 인식 및 `]` 인게임 지도 퀘스트 핀 오버레이
- **FPS 하락·오버레이 자가 꺼짐 근본 원인 제거 (`hover_border.py`, `full_slot_overlay.py`, `quest_auto_sync.py`, `vision_v2/engine.py`, `vision_v2/tooltip.py`, `growth_overlay.py`, `app.py`, `hover_ui.py`)**:
  - 실게임 로그(`desktop.log`) 및 녹화 영상 분석 결과, `CAPTUREBLT` BitBlt가 자체 오버레이 테두리를 재캡처해 `frame_fingerprint`를 깨뜨리며 0.75초마다 `12 ↔ 9` 마크 진동·300~592ms 연속 OpenCV 분석·Tk 메인 스레드 700KB 템플릿 재로드를 반복하고, 열린 게임 툴팁 위에 노란 테두리를 덮어 호버 OCR을 방해(`부푼 자의 척추 |`, `skipped:panel`)하던 원인을 확인했습니다.
  - 모든 오버레이 창(`Border`, `FullSlotOverlayWindow` 2종, `OverlayToastWindow`, `MapQuestOverlayWindow`, `GrowthOverlay`, `app.hud`)에 Win32 `WDA_EXCLUDEFROMCAPTURE (0x11)`를 적용하고 `capture_window_region_bgr_fast()`에서 `CAPTUREBLT`를 제거(순수 `SRCCOPY`)해 자가 캡처 루프를 완전히 차단했습니다(정지 화면 OpenCV **0ms**).
  - `vision_v2/engine.py::_layout_still_valid()`의 매 프레임 전체 화면 강조 슬롯 스캔(87ms)을 캐시 셀 직접 확인(`< 1ms`)으로 대체하고, `vision_v2/tooltip.py::detect_tooltip()`의 1920×1080 전체 `bgr.max(axis=2)` 할당(55ms)을 19×350px 헤더 슬라이스 계산(`0.05ms`)으로 축소해 실게임 녹화 프레임 웜 캐시 분석을 **169.7ms → 12.9ms(13.2배 단축)**로 개선했습니다.
  - `FullSlotOverlaySession`에 `read_qty=False`, `store.db.total_changes` 기반 지연 `library.reload()`, 호버 OCR 중 일시 대기(`is_busy_fn`), 유휴 시 적응형 백오프(`0.95s → 1.8s`), 및 열린 게임 툴팁과 겹치는 슬롯(`inter_w > 4 and inter_h > 4`) 테두리 제외를 적용했습니다.
- **미래 퀘스트 테두리 50% 반투명 전용 레이어 (`full_slot_overlay.py`)**:
  - `FullSlotOverlayWindow`를 주 우선순위 레이어(100% 불투명도: `Q!`/`Q?`/`₩`/`보`)와 미래 퀘스트 전용 레이어(`FUTURE_LAYER_ALPHA = 128`, `SetLayeredWindowAttributes` `LWA_COLORKEY | LWA_ALPHA`, 정확히 50% 불투명도)로 분리했습니다.
- **다중 퀘스트 인식률 확장 및 8~12배 고속화 (`quest_names.py`, `quest_ocr.py`, `quest_auto_sync.py`, `recognition.py`)**:
  - 단일 상주 PowerShell WinRT OCR 워커(`_QuestOcrBatch`)를 도입해 매 `F9`당 11~14회 PowerShell 콜드 스타트를 1회로 통합했습니다(일지 `14.9s → 1.77s` **8.4배**, 필드 우측 추적기 `18.2s → 1.50s` **12.1배**).
  - `quest_names.py` `_KB`를 5종 → 33종 검증 매핑으로 확장해 카탈로그 퀘스트 한글 연결을 **36/65 → 64/65(98.5%)**로 끌어올렸으며, 비품목 탐험/스토리 퀘스트(`자크 다리의 무덤들`, `감시탑을 따라`, `우물에서 마시기` 등)도 `[탐험] ...`으로 자동 매칭·동기화·되돌리기가 가능하게 했습니다.
  - `recognition.py` `_PUNCT`에서 세로줄(`|¦`) 노이즈를 제거(`부푼 자의 척추 |` 1회 통과)하고, `quest_ocr.py::to_jamo()`에서 CJK 한자 오독(`무 떠보기蓍`)을 제거했습니다.
- **`]` 키 인게임 지도 테두리 인식 & 퀘스트 위치 핀·호버 공략 오버레이 (`quest_map_guide.py`, `map_overlay.py`, `hover_ui.py`, `app.py`)**:
  - 인게임 원정 지도(M)를 연 상태에서 전역 단축키 `]`(또는 관리창 **맵 퀘스트 핀 (])**)를 누르면 1회 캡처로 정사각형 양피지 지도 테두리(세로형 일지·어두운 창고 화면 자동 거절)와 좌상단 지역명(자크의 다리·사를라 농장·어두운 숲)을 자동 판별합니다(공식 지도 3종 1920×1080 테스트 오차 ≤ 1px).
  - 현재 캐릭터의 진행 중 퀘스트 + 해당 원정 지도 퀘스트 위치에 번호 핀을 표시하고, 핀 위에 마우스를 올리면 클릭 통과 상세 공략 카드(의뢰인·진행 상태·단계별 공략 요약·목표 아이템 실시간 창고/가방 보유·부족량·출처)를 띄웁니다. 비표시 시 백그라운드 CPU 0%, `]`/`Esc`/`F6`/창 이탈/프로필 전환 시 즉시 완전 숨김됩니다(`test_v082_perf_and_map_overlay.py` 7건 포함 전체 256/256 통과).

## v0.8.1 — 2026-12-16

### 로컬 회전 로그 추가, F9/우측 추적기 버그 수정, 데스크톱↔웹 실시간 자동 동기화 및 비동기 창고 스캔
- **경량 로컬 회전 로그 및 예외 훅 신설 (`core/app_log.py`, `app.py`, `local_api.py`, `hover.py`, `hover_ui.py`, `quest_auto_sync.py`, `full_slot_overlay.py`, `auto_stock_sync.py`, `valuation_ui.py`, `.gitignore`)**:
  - Windows 크로스 프로세스 회전 잠금을 피하기 위해 `desktop.log` / `web_api.log` 분리 회전 로그(`%LOCALAPPDATA%\HungerLocalAssistant\logs\`, 파일당 최대 2 MB × 백업 3개, UTF-8, 스크린샷/재고 미기록)를 도입했습니다.
  - `sys.excepthook`, `threading.excepthook`, Tk `report_callback_exception` 훅을 연결해 워커 스레드 예외가 조용히 사라지지 않도록 방지했습니다.
- **`F9` 무반응 · 필드 우측 추적기 크래시 수정 및 일지 5/5 매칭 개선 (`quest_auto_sync.py`, `quest_ocr.py`, `hover_ui.py`, `full_slot_overlay.py`, `app.py`)**:
  - `quest_auto_sync.py::read_quests_from_bgr()`에서 필드 화면 호출 시 `already_cropped=True` 인자 오타로 `TypeError`가 발생하던 결함을 `is_already_cropped=True`로 수정했습니다(실게임 필드 표본 `cb223a`에서 `[메인] 엘루아즈 · 최소한의 생필품` 자동 확정 확인).
  - `quest_ocr.py::read_journal_bgr()`에서 영문 의뢰인 접두와 한글 제목이 한 줄로 합쳐진 카드(`M R S W T 롱보이`, `RE YNA IILD 무장`)를 일반 패턴으로 분리하고 끝단 마커 노이즈(`0`)를 제거해 `Import/일지/진행 중인 퀘스트.png` 확정률을 **3/5 → 5/5(100%)**로 개선했습니다.
  - `F9` 입력 시 백그라운드 자동 추적이 실행 중이어도 누락되지 않도록 `_quest_force_pending` 대기열을 추가하고, 게임 화면 상단 클릭 통과 토스트(`OverlayToastWindow`)로 진행·완료·오류 상태를 즉시 표시하며, 단축키 충돌 시 원인 코드(`GetLastError`) 로그 및 안내를 출력합니다.
- **데스크톱(`START.bat`) ↔ 웹 UI(`START_WEB.bat`) 실시간 자동 동기화 (`store.py`, `core/api_service.py`, `web_ui/app.js`, `app.py`)**:
  - `Store.sync_external_changes()`(`PRAGMA data_version` 변경 감지 + `PRAGMA busy_timeout=3000`)와 `db_revision_token()`을 추가해 별도 프로세스가 SQLite를 갱신하면 즉시 인메모리 추천 캐시와 활성 프로필을 재동기화합니다.
  - `web_ui/app.js`가 화면 활성 시 3초 간격으로 `/api/health`의 `db_revision`만 경량 확인해 변경 시 대시보드·창고·퀘스트 화면을 자동 갱신합니다(입력 중 방해 없음).
- **창고 동기화 `활성 창 페이지 추가` UI 멈춤 제거 (`valuation_ui.py`, `auto_stock_sync.py`, `quest_ocr.py`)**:
  - `_capture_sync_page()`와 `_import_sync_png()`를 백그라운드 데몬 워커 스레드(`InventorySyncWorker`) + `VisionV2Engine` 인스턴스 재사용으로 전환해 Tkinter 메인 스레드 프리징을 제거했습니다.
  - `find_visible_game_window()`로 듀얼 모니터 비겹침 HUNGER 창은 버튼 클릭 즉시 캡처하고, 단일 모니터 겹침 환경에서는 3초 비차단 카운트다운 후 안전하게 캡처하도록 개선했습니다.

## v0.8.0 & v0.7.5 — 2026-12-16

### 실게임 호버 피드백 3건 해결, 자동 퀘스트 동기화, 실시간 전체 슬롯 오버레이(v0.7.5) 및 고신뢰 창고·가방 재고 동기화(v0.8.0)
- **실게임 호버 피드백 3건 수정 (`win_ocr.py`, `hover_ocr.py`, `hover.py`, `vision_v2/hover_bridge.py`, `tooltip_icons.py`, `recommendation.py`, `hover_border.py`, `hover_ui.py`)**:
  - **1글자 어두운/넓은 무기 칸(`되` `ID_Weap_Pistol_Rare01`) 깜빡임 제거**: C# `SlotSig` 및 `_slot_probe_sig75()`로 `80×80` 저대비 슬롯과 `164×80` 넓은 무기 칸 모두에서 학습용 `icon`과 분리된 75바이트 내부 `probe_icon`을 추출하고(`icon=None` 유지로 저대비/넓은 칸 학습 차단 유지), `SlotProbe(requireHighlight=false)` 시 취약한 외곽선 검사를 생략하며 `_probe_icon_same()`에 저대비 슬롯 빨간 깜빡임 내성(녹색 채널 안정성 검사, `[0]*75`·타 아이콘 차단 유지)을 추가했습니다.
  - **한글 종성 탈락 OCR 교정 (`곤봉` → `'고보'`)**: `tooltip_icons.py::_dropped_coda_match()`를 재시도 한정(`allow_fuzzy=True`) 조회 전용(`reason="spelling"`, 아이콘 학습 절대 금지)으로 추가해, 활성 907개 카탈로그 중 초성·중성이 일치하고 받침만 탈락한 유일 품목(`곤봉` `ID_Weap_2HMelee_Common01`)을 안전하게 표시합니다.
  - **호버 카드 시인성(색상 코딩) 개선**: `recommendation.py`에 미래 퀘스트 주황/금색(`FUTURE_COLOR = "#FBBF24"`, 배지 `미래 퀘스트 ×N`, `kind="neutral"` 하위 호환 유지)을 추가하고, `hover_border.py` 카드 각 행을 의미별 색상(제목 백색 + 우선순위 색상 배지, 구분선, 가방/묶음 하늘색 `#7DD3FC`, 보유/기준가 밝은 회백색, 진행 중 `Q!` 초록·`Q?` 빨강·미래 퀘스트 주황/금색 강조)으로 재구성했습니다.
- **2단계 (v0.7.5) · 자동 퀘스트 인식 (`quest_auto_sync.py`) 및 실시간 전체 슬롯 우선순위 색상 오버레이 (`full_slot_overlay.py`, `hover_ui.py`, `app.py`)**:
  - **자동 퀘스트 동기화 (`quest_auto_sync.py`)**: 플래너 체크박스를 수동으로 누르지 않아도 `F9` 원키 또는 선택적 활성 창 자동 추적(12초 쿨다운 + 프레임 지문 중복 차단, 비활성 창 시 캡처 0회)으로 일지/우측 추적기를 자동 판별해 `confirmed` 비충돌 항목만 안전하게 반영합니다. 완료·수동 확정 퀘스트는 절대 덮어쓰지 않으며, 워커 스레드(BitBlt+OCR)와 메인 스레드(SQLite 반영)를 분리해 `check_same_thread=True` 안전성과 프로필 전환 폐기·되돌리기를 보장합니다.
  - **실시간 전체 슬롯 색상 테두리 오버레이 (`full_slot_overlay.py`)**: 창고·가방·필드 상자 화면에서 인식된 모든 슬롯에 `recommendation.evaluate_item()` 기반 초록(`Q!`/`보`)·빨강(`Q?`)·주황(`미`)·파랑(`₩`) 테두리와 좌상단 태그를 단일 클릭 통과 Win32/Tk 캔버스(`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_LAYERED`)로 표시합니다. 프레임 지문이 같으면 OpenCV 분석을 생략하며 `F6`/`Esc`/창 비활성/프로필 전환 시 즉시 숨기고 재고 DB를 변경하지 않습니다.
- **3단계 (v0.8.0) · 고신뢰 창고·가방 재고 동기화 (`auto_stock_sync.py`, `valuation_ui.py`, `core/api_service.py`, `local_api.py`, `web_ui/api.js`, `web_ui/app.js`)**:
  - 신뢰도 `≥ 0.86`(또는 수동 확인 아이콘 `legacy_confirmed`)이면서 수량이 명확한 슬롯(비중첩 `stack==1`은 `1`로 계산)만 다중 스택 합산하고, 저신뢰·스택 수량 미판독·특수 표식은 자동 보류합니다.
  - 스크롤 창고 다중 페이지는 2줄 이상 일치하는 유일한 겹침 구간만 병합해 중복 합산을 차단하며(모호하거나 겹침 없으면 병합 보류, 새로 드러난 가림 칸은 복원), 화면에 안 보이거나 가려진 기존 재고는 절대 0으로 덮어쓰지 않습니다.
  - Tkinter `ValuationWindow`의 **실시간 재고 동기화 (v0.8.0)** 탭, REST API(`POST /api/quests/auto-sync`, `POST /api/stash/sync-preview`, `POST /api/stash/sync-commit`, `POST /api/stash/sync-undo`) 및 다크 웹 UI(창고/퀘스트 탭 버튼)에 통합하고, `inventory.apply()`/`inventory.undo()` 기반 원자적 반영 및 1클릭 되돌리기를 연결했습니다(`test_v080_overlay_and_sync.py` 15건 포함 전체 244건 통과).

## v0.7.4 — 2026-12-16

### 1단계: 미래 퀘스트 필요량 통합 계산 및 창고 여유 칸 기반 정리/처분 추천 계산기
- **미래 퀘스트(미수락 메인 `reference_candidate`) 통합 계산 (`recommendation.py`, `app.py`)**:
  - `FutureQuestNeed` 및 `ItemDecision` 확장 필드(`future_quests`, `future_required_total`, `future_known_qty_sum`, `future_qty_uncertain`, `future_additional_needed`, `combined_quest_required`)를 추가했습니다.
  - 미수락 메인 퀘스트를 진행 중 `Q!`와 엄격히 분리(오활성화 방지)하면서도 호버 카드·관리창 상세·API·웹 UI에 예정 필요 총량·추가 보관 권장량·확보 후 초과량을 바로 표시합니다.
- **창고 여유 칸 기반 안전 정리/처분 추천 계산기 (`stash_planner.py`, `valuation_ui.py`, `app.py`)**:
  - 프로필별 창고 총 칸수(`stash.capacity.p{id}`), 목표 여유 칸(`stash.target_free.p{id}`), 미래 퀘스트 보호(`protect_future_quests`), 고가 보호(`protect_high_value`) 설정을 로컬 `settings`에 분리 저장합니다(DB 스키마 변경 없음).
  - 진행 중 퀘스트 필요분, 미래 퀘스트 예정분(옵션), 개인 잠금, 개인 목표, 열쇠·지도·퀘스트 전용, 미등록 제작법, 수량/가격/번역 미확인 품목을 절대 보호하고, 실제 **1칸 이상 확보 가능한 초과 스택**(부분 잔여 스택 우선, 잡화→보급품→장비 순, 칸당 최저 기준가 순)만 처분 추천으로 계산합니다.
  - 선택적 화면 표시 사용 칸(`observed_used`, 예: `132/136`) 입력 시 등록 재고 점유 칸과의 미등록 차이 및 부족 칸수를 투명하게 안내합니다.
  - Tkinter `ValuationWindow`에 **창고 정리 · 칸수 계산** 탭(메인 아이템 미선택 상태에서도 즉시 계산)을 추가했습니다.
- **로컬 REST API & 모던 다크 웹 UI 연동 (`core/api_service.py`, `local_api.py`, `web_ui/api.js`, `web_ui/app.js`, `test_stash_planner.py`)**:
  - `GET /api/stash/cleanup`, `POST /api/stash/config` 엔드포인트와 `/api/summary`(`stash_overview`, `future_quest_items_count`)·`/api/items` 미래 퀘스트 필드를 추가했습니다.
  - 웹 UI 대시보드에 미래 퀘스트/창고 칸수 KPI를 추가하고, **창고 · 루팅** 탭 상단에 인라인 창고 정리 계산기 및 품목별 `미래 ×N` 배지·상세 드로어 미래 퀘스트 섹션을 연결했습니다.

## v0.7.3 — 2026-12-16

### 실게임 애니메이션 깜빡임 제거, 65장 표본 OCR 41/41(100%) 개선, 한글패치 907/907 매핑 및 표본 수집기 보강
- **호버 애니메이션 깜빡임 완전 제거 (`hover_ocr.py`, `test_hover_ocr.py`)**:
  - 실게임 녹화(156프레임)에서 정지 커서 위 우상단/좌하단 빨간 깜빡임(L1 최대 175)과 보라색(에픽) 테두리 스윕(L1 최대 56)이 기존 L1 ≤ 36 임계값을 초과해 오버레이가 0.8~1.5초마다 끊기던 원인을 확인했습니다.
  - `_probe_icon_same()`에 Gray/Green 25셀 제로-평균 상관계수(`NCC ≥ 0.96`)·표준편차 비율(`≥ 0.80`)·녹색 평균 편차(`≤ 3.5`) 결합 판정을 도입하고 `QtySig` 미세 반사광 여유(합 `> 10` 또는 최대 `> 5`)를 조정해, **빨간 깜빡임 132/132 끊김 → 0/132**, **보라 스윕 147/155 끊김 → 0/155**, 서로 다른 창고 아이템 **2,211쌍 오탐 0건**을 달성했습니다.
- **실게임 툴팁 OCR·검출 정확도 개선 (`win_ocr.py`, `hover_ocr.py`, `vision_v2/tooltip.py`, `vision_v2/hover_bridge.py`)**:
  - 미습득 붉은 제목 제작법(`요리사의 조리법 - 양배추 수프` 등)을 검출하도록 C# `Find()`(`G > 150 || R > 150`)와 `vision_v2/tooltip.py`(`maxc = max(B,G,R)`)를 확장했습니다.
  - 툴팁 좌측 6px 밝은 슬롯 글로우(`bg12 < 65`) 허용 및 제목 우측 60px 초과 분리 아티팩트 차단(`화려한 은패` 우측 세로선 오독 제거)을 양쪽 엔진에 적용했습니다.
  - `win_ocr.py` `Read-Label`은 기본 무패딩 2배 판독을 유지하면서, 판독 누락 또는 재시도 시 어두운 여백 패딩(`18×10px`) 2배/3배 교차 판독을 추가해 짧은 2~4자 제목(`곡괭이`, `롱소드`, `고운 줄`, `서양톱풀`, `마저럼`, `정제된 탄약`, `로마니 신발`, `공병의 흉갑`)을 복구했습니다.
  - 1글자 한글 제목(`면`, `되`, `창`, `홀`) 전용 결정적 5-타일링(`_ocr_single_char_tiled`, 최소 제목 폭 `16px → 10px` 완화 및 `4/5` 이상 합의 시 채택)을 `OpenCVHoverWorker`에 추가했습니다.
  - `vision_v2/tooltip.py::find_highlighted_slot()`에 C++ SIMD 내부 대비 사전 필터(`cv2.boxFilter`, `≥ 34.0`)를 추가해 밝은 양피지 일지 화면에서 발생하던 수십 초 지연을 `< 150 ms`로 제거했습니다.
  - `win_ocr.py::_compact_ps_script()`로 PowerShell 워커 명령줄을 32,767자 상한 아래(~21KB)로 안전하게 압축하고, `OpenCVHoverWorker.learn_confirmed()`가 Icon-First 적중 후 중복/충돌 사유(`duplicate`/`conflict_template`)를 일관되게 반환하도록 수정했습니다.
- **한글패치 907/907 매핑 및 이름 매칭 강화 (`locres.py`, `store.py`, `recognition.py`, `tooltip_icons.py`, `hover.py`, `verify.py`)**:
  - `locres.clean_text()`/`norm()`에서 제로폭 공백(`\u200b\u200c\u200d\ufeff\u2060`)과 후행 공백을 제거해, 기존에 거짓 충돌로 보류되던 11종(`침흘리개의 턱`, `골탄`, `매머드 화약`, `조잡한 앰풀`, `납골당 열쇠`, `자크 폴리 열쇠` 및 제작법 5종)을 모두 정상 매핑했습니다(**907/907 매핑, 290건 변경, 보류 0건**).
  - `recognition.py`에서 제작법 구분자 `•`/`·`/`∙`/`・`를 `-`로 정규화하고, `Tutorial_*` 더미와 실제 아이템이 겹칠 때(`대구경 탄약`) 실제 아이템 1건으로 자동 해소하도록 개선했습니다(실제 중복 11그룹은 계속 보류).
  - `tooltip_icons.py::resolve_hover()`에 재시도 한정(`allow_fuzzy=retry`) 유일 1-자모 조회 전용 추정(`셀락` → `셸락`, `reason="spelling"`, 아이콘 자동 학습 절대 금지)을 추가했습니다.
- **숙련 한글명, 표본 수집기 및 웹 UI 버그 수정 (`growth_seed.py`, `core/sample_collector.py`, `web_ui/app.js`, `START.bat`)**:
  - 실게임 숙련 표본에 맞춰 `mastery_phys_iron_spine` 한글명을 `무쇠 척추 (Iron Spine)`로 갱신하고(`안목 (Discerning)`과 함께 실제 숙련 세부 화면 매칭 확인), `START.bat` 끝줄 오타(`1 `)를 제거했습니다.
  - `core/sample_collector.py`에 순수 Python JPEG SOF 해상도 파서(스팀 `F12` `.jpg` `0x0` 해결), OpenCV 고속 PNG 인코딩 경로, 64비트 안전 Win32 `ctypes` 시그니처 및 Per-Monitor DPI v2(`SetThreadDpiAwarenessContext(-4)`)를 적용했습니다.
  - `web_ui/app.js` 표본 수집 탭에서 방식 A/B 실행 중일 때만 2초 자동 갱신(상태 변화 시에만 DOM 갱신, 탭 이탈·중지 시 타이머 해제)을 추가했습니다.

## v0.7.2 — 2026-12-16

### 4단계 준비: 실게임 표본 수집기 방식 A (`F10` 원키 캡처) & 방식 B (스팀 `F12` 폴더 감시)
- **범용 표본 수집 라이브러리 (`core/sample_collector.py`, `sample_collector.py`, `games/hunger/game_spec.json`, `.gitignore`)**:
  - **방식 A (`WindowsHotkeySampleCollector`)**: `RegisterHotKey`(`F10`/`F11`/`F9`/`\`) 기반 1회 수동 캡처. `matches_game_window()`로 게임 창이 활성일 때만 PNG + DPI 배율 + 커서 상대좌표 + 선택적 `vision_v2` 읽기 전용 진단을 `samples/<game_id>/`에 저장하며, 비게임 창은 무시합니다.
  - **방식 B (`FolderWatchSampleCollector`, `import_folder_screenshots`, `detect_screenshot_dirs`)**: 화면 캡처 API·단축키를 전혀 사용하지 않고 스팀 `F12` (`steam_app_id=1752080`) 및 Windows `Win+PrtScr` 폴더를 감시·가져오기하며 SHA-256 중복을 자동 제거합니다.
  - `samples/` 디렉터리를 `.gitignore`에 추가해 개인 스크린샷의 Git 유출을 원천 차단했습니다.
- **로컬 API & 웹 UI 통합 (`core/api_service.py`, `local_api.py`, `web_ui/`, `test_sample_collector.py`)**:
  - `/api/samples`, `/api/samples/hotkey`, `/api/samples/watch`, `/api/samples/import-folder`, `/api/samples/<id>/image`, `DELETE /api/samples/<id>` 및 웹 UI **표본 수집 (F10·F12)** 탭(7번 단축키)을 추가하고 단위·API 통합 테스트 4건을 통과했습니다.

### 3단계: 모던 다크 로컬 웹 대시보드 (`web_ui/`, `START_WEB.bat`) 및 성장 가이드 API 확장
- **외부 의존성 0개 · 로컬 전용 다크 택티컬 웹 UI (`web_ui/index.html`, `web_ui/styles.css`, `web_ui/icons.js`, `web_ui/api.js`, `web_ui/app.js`)**:
  - 엄격한 CSP(`default-src 'self'`), 외부 CDN/폰트 0개, 인라인 MIT SVG 아이콘만으로 듀얼 모니터용 6탭 통합 대시보드(대시보드 · 창고/루팅 · 퀘스트 플래너 · 무기/방어구 DB · 성장 가이드 · 프로필/시스템)를 구축했습니다.
  - `/` 빠른 검색 단축키, `1~6` 탭 전환, 인라인 창고/가방 `−/+` 수량 스테퍼, 슬라이드 아이템 상세 편집 드로어, 제작법 등록/보호 토글, 다중 캐릭터 프로필 생성·즉시 전환을 지원합니다.
  - `START_WEB.bat`을 추가해 `local_api.py --port 4173` 기동 후 Edge/Chrome `--app=http://127.0.0.1:4173` 보더리스 컴패니언 창을 원클릭으로 열 수 있도록 구성했습니다(게임 모니터 오버레이는 초경량 Win32/Tk 유지).
- **성장 가이드 API 확장 (`core/api_service.py`, `local_api.py`, `test_step2_icon_first_and_api.py`)**:
  - `GET /api/growth`, `POST /api/growth/build`, `PATCH /api/growth/skill` 엔드포인트와 `web_ui/` 정적 자산 서빙 E2E 검증을 추가했습니다.

### 2단계: `Icon-First` OpenCV 호버 게이트 및 로컬 전용 REST API (`127.0.0.1:4173`) 구축
- **`Icon-First` 호버 결정 게이트 (`core/icon_first.py`, `core/game_spec.py`, `games/hunger/game_spec.json`, `vision_v2/hover_bridge.py`)**:
  - `IconFirstSpec` (`min_ncc=0.88`, `min_margin=0.06`, `require_square_slot=True`, `always_ocr_categories=["Recipes", "LoreItems"]`)을 게임별 선언적 스펙에 추가했습니다.
  - `OpenCVHoverWorker.try_icon_first_on_frame()`이 강조 슬롯에서 학습된 고유 아이콘을 0.4ms 매칭해 조건을 충족하면 Windows OCR을 완전히 생략(`opencv_icon_first`, `ocr_ms=0.0`)하고, 시각 중복 카테고리(`Recipes`/`LoreItems`)·충돌·낮은 신뢰도·넓은 무기 칸은 자동으로 툴팁 OCR로 폴백합니다.
- **무의존 로컬 전용 REST API 서버 (`core/api_service.py`, `local_api.py`, `store.py`)**:
  - `Store(..., check_same_thread=False)` 지원 및 `threading.RLock()` 직렬화 서비스(`AssistantAPIService`)를 추가했습니다.
  - Python 표준 라이브러리(`ThreadingHTTPServer`)만으로 `127.0.0.1` 루프백 전용 API(`/api/health`, `/api/summary`, `/api/profiles`, `/api/profiles/switch`, `/api/categories`, `/api/items`, `/api/items/<id>/stock`, `/api/items/<id>/pref`, `/api/quests`, `/api/quests/status`, `/api/equipment`)와 `web_ui/dist/` 정적 파일 서빙을 제공합니다(비-루프백 바인딩 및 외부 Origin CORS 차단).
- **통합 테스트 (`test_step2_icon_first_and_api.py`)**:
  - `Icon-First` 6종 분기(고신뢰 스킵·제작법/문서 강제 OCR·충돌·저신뢰·저마진·넓은 칸) 및 실제 `127.0.0.1` HTTP 요청 E2E(프로필 격리·퀘스트 수락→창고 충족 판정 변화·장비 필터·CORS 보안) 검증 완료.

### 1단계: 게임 무관 범용 함수 집합(`core/`) 및 선언적 게임 프로필(`games/hunger/`) 분리
- **범용 코어 패키지 신설 (`core/game_spec.py`, `core/currency.py`, `core/window_match.py`, `core/vision_rules.py`, `core/decision_rules.py`)**:
  - 모든 게임 종속 상수를 불변 `GameSpec` 데이터클래스 및 레지스트리(`load_game_spec`, `register_game_spec`, `get_active_game_spec`)로 추상화했습니다.
  - 통화 포맷/분해(`format_currency`, `decompose_currency`, `value_per_slot`), 창 매칭·ROI/크롭·슬롯 검증(`matches_game_window`, `compute_hover_capture_box`, `compute_region_crop_box`, `is_valid_slot_rect`), 비전 피치·배지 마스크·랜드마크 모자이크·수량 영역(`expected_pitch_for_width`, `slot_size_from_pitch`, `build_slot_mask_rows`, `synthesize_mosaic_base`, `qty_crop_bounds`), 퀘스트 태그 파서(`parse_quest_tag_with_spec`, `cadence_to_cycle_with_spec`)를 순수 함수로 분리했습니다.
- **HUNGER 선언적 프로필 분리 (`games/hunger/game_spec.json`, `games/hunger/__init__.py`)**:
  - `UnrealWindow`/`^HUNGER\b`, 1920 기준 `84px` 피치/`80px` 슬롯/`164px` 넓은 무기 칸, 강조 테두리 BGR `(65,130,115)`, 3종 배지 제외 마스크, `아이템` 3×3 모자이크 타일, 가방 크롭 비율, `100C=1S=100S=1G` 통화, 한글 퀘스트 태그 정규식을 JSON 스펙으로 이관했습니다.
- **기존 엔진 연결 및 하위 호환 유지 (`hover_target.py`, `hover.py`, `recommendation.py`, `app.py`, `vision_v2/geometry.py`, `vision_v2/tooltip.py`, `vision_v2/landmarks.py`, `vision_v2/matcher.py`, `vision_v2/hover_bridge.py`)**:
  - 기존 API 시그니처와 HUNGER 기본 동작(픽셀 단위 마스크·크롭·DB 경로)을 100% 보존하면서 선택적 `spec: GameSpec | None = None` 주입으로 타 게임 재사용이 가능하도록 리팩토링했습니다.
- **회귀·타 게임 확장 단위 테스트 추가 (`test_core_game_spec.py`)**:
  - HUNGER 레거시 수식과의 비트/픽셀 동등성 및 완전히 다른 규칙(64px Unity 격자, Credits 통화, 영문 태그, 커스텀 마스크)을 가진 가상 2번째 게임이 코어 코드 수정 없이 동일 함수로 동작함을 검증했습니다.

## v0.7.1 — 2026-12-15

### 안정화, 프로필 완전 격리, 이관 v4 백필, 활성 창 1회 읽기 및 확인된 노드 성장 오버레이
(`v0.7.0 · 호버 수정 1`의 테두리 안쪽 오프셋·2회 연속 변화 확인·10초 유지 동작과 기존 사용자 데이터·아이콘 학습 기록을 그대로 유지합니다.)

- **1순위 · 퀘스트 진행 보호, 충돌 해제, 단일 트랜잭션 및 레거시 되돌리기 정리 (`planner.py`, `quest_ocr.py`, `planner_ui.py`)**:
  - 완료(`completed`) 또는 수동 확정(`manual_confirmed=1`)된 퀘스트의 모든 하위 목표와 개별 수동 확정 목표에 대한 OCR 덮어쓰기를 차단했습니다(보호 대상 충돌은 DB를 변경하지 않는 읽기 전용 관측 메모 `skip_protected`로만 표시).
  - OCR 반영 시 전달되지 않은 기존 `submitted_qty`·`game_progress_qty`·`status`·`manual_confirmed` 값을 `UNSET` 센티널로 보존하며, 반영 트랜잭션 내부에서 `profile_id`·`profile_epoch` 및 사전 스냅샷(`before_snapshots`)을 재검증해 동시 수동 수정이 발생한 오래된 제안을 안전하게 거부합니다.
  - 오독 후 정확한 숫자를 재관측하면 `clear_conflict` 제안으로 충돌을 해제해 `Q!` 부족 추천을 즉시 복구하며, `PlannerWindow` 하단에 **목표 교정(요구·제출·진행도 저장 및 충돌 해제)** UI를 추가했습니다.
  - `apply_quest_sync`를 단일 `BEGIN IMMEDIATE ... COMMIT` 트랜잭션으로 묶어 목표 기록 실패 시 퀘스트 상태·`HA_QuestChangeLog`·캐시가 전체 롤백되도록 수정하고, `undo_change_batch`가 레거시 프로필의 `quest_state` 잔여 행까지 함께 정리하도록 보완했습니다.
- **2순위 · 빌드 소유권·경제·재고 되돌리기 프로필 격리 (`growth.py`, `profiles.py`, `profile_ui.py`, `economy.py`, `economy_ui.py`, `inventory.py`, `migrations.py`, `Database/00_HungerAssistant_Schema_Master.sql`)**:
  - `GrowthGuide`와 `ProfileManager`에서 공유 프리셋(`profile_id=0, is_preset=1`)과 본인 소유 빌드만 선택·수정할 수 있도록 소유권 검사를 강제했습니다. `ProfileManagerDialog`는 선택 중인 프로필(`editing_id`) 기준으로 빌드 목록을 다시 불러오며, 다른 프로필의 개인 빌드를 바탕으로 새 프로필을 만들면 새 `build_id`와 독립 `HA_BuildStep`으로 복제합니다.
  - `HA_InventoryChange`, `HA_raids`, `HA_professions`, `HA_recipe_jobs`에 `profile_id`를 도입(Migration v4)하고 `economy.py`의 제작법 조회·연결을 레거시 `preferences` 대신 프로필별 `HA_ProfilePreference`로 전환했으며, 직업 레벨을 `HA_UserProfile`과 양방향 동기화했습니다(`HA_quotes` 시세는 공용 유지). 다중 프로필 환경의 기존 미분류 기록은 `profile_id=0`으로 보존해 캐릭터 간 중복 복사를 막았습니다.
- **3순위 · 이미 이관된 DB의 `HA_QuestObjective` 백필 및 한글 태그 변경 연속성 (`migrations.py`, `recommendation.py`)**:
  - Migration v4가 이미 v3까지 이관된 실행 DB에서도 누락된 카탈로그 `HA_QuestObjective`를 멱등 백필합니다(실제 DB WAL 온라인 백업 복제본 기준 136건 복원, 기존 `submitted_qty`·`manual_confirmed`·`conflict_flag`·재고 보존).
  - `items_db.json`의 한글 NPC/제목 태그가 바뀌어도 정규 `item_id` 집합과 주기가 1:1로 유일하게 일치하면(`예: 엘루아즈 · 최소한의 생필품 → 엘로이즈 · 꼭 필요한 것들`) `HA_UserQuestProgress`·`HA_UserObjectiveProgress` 진행과 제출 수량을 자동 승계합니다(모호한 경우 원상태 유지).
- **4순위 · 활성 게임 창 1회 읽기, 확인된 숙련 노드 오버레이, 지도 문구 및 WAL 온라인 백업 (`quest_ocr.py`, `planner_ui.py`, `growth.py`, `growth_overlay.py`, `growth_ui.py`, `farming_map.py`, `benchmark_db.py`, `app.py`)**:
  - `PlannerWindow`에 대상 게임 창 선택과 **활성 창 일지 1회 읽기**·**활성 창 추적기 1회 읽기**(우측 좁은 영역만 메모리 캡처, 디스크 PNG 미저장, 비활성·숨김·취소·프로필 전환 시 즉시 중단)를 추가했습니다.
  - `GrowthOverlay` (`growth_overlay.py`)를 추가해 숙련 메뉴와 비전투 개별 노드가 유일하게 확인된 경우에만 빌드 색 테두리·우선순위·랭크·선행 조건을 클릭 통과·완전 숨김 오버레이로 표시합니다(숙련 개요 화면에서는 절대 열지 않으며 `Esc`·`F6`·비활성·프로필 전환 시 즉시 숨김).
  - `farming_map.py` 경로 문구를 **`가까운 순 추천 경로 (직선거리 기준 · 지형/층 이동 미반영)`**으로 명확화하고, 테스트·벤치마크의 실행 DB 복제를 모두 SQLite 온라인 백업 API(`backup()`)로 전환했습니다.

## v0.7.0 · 호버 수정 1 — 2026-12-15

- 색 테두리를 1픽셀 안쪽으로 옮겼습니다. 이미 확인한 80×80 아이콘은 유지 검사에서 중앙 그림과 수량을 비교합니다. 최초 툴팁 검출과 그림이 불분명한 칸·넓은 칸의 강조선 검사는 유지합니다.
- 캡처 실패와 작은 밝기 변화를 구분하고, 변화가 의심될 때 0.10초 뒤 재확인합니다. 같은 칸에서 한 번의 불일치로 카드가 깜빡이고 OCR이 반복되는 문제를 수정했습니다. 기존 10초 만료와 커서 이탈·창 비활성화 시 즉시 숨김을 유지합니다.
- 사용자가 저장한 진단 JSON의 `session_probes`에 세션 동안 유지 검사 횟수(`checks`), 판정 불가(`unavailable`), 불일치(`mismatches`), 변경 확인 후 갱신(`refreshes`) 횟수를 기록합니다.

## v0.7.0 — 2026-12-15

### 다중 캐릭터 프로필, 퀘스트 최우선 공통 추천, 일지·우측 추적기 OCR, 성장 가이드 및 인터랙티브 지도
- **다중 캐릭터 프로필 및 안전한 SQLite 버전 이관 (`migrations.py`, `profiles.py`, `profile_ui.py`)**:
  - 최초 실행 프로필 설정/선택 및 관리창 상단 즉시 전환을 추가했습니다(별명·캐릭터 종류·레벨·잔여 포인트·활성 빌드·주/보조 직업; 동일 캐릭터 종류 중복 프로필 지원; 마지막 활성 프로필 자동 복원).
  - 캐릭터별 퀘스트·목표 진행·가방·개인 창고·보호·목표·스킬 랭크·직업·빌드·지도 마커를 완전히 분리했습니다. 계정 공용 보관함(`profile_id=0, location='shared_stash'`)은 캐릭터별로 복제하지 않으며, 사용 가능 확인(`shared_usable=1`) 시에만 합산하고 중복 배정하지 않습니다.
  - 이관 전 자동 타임스탬프 백업(`.bak_YYYYMMDD_HHMMSS`) + `PRAGMA integrity_check` + 버전별 트랜잭션 + 재실행 멱등성 + 실패 시 백업 자동 복원을 구현했습니다. 기존 개인 기록(`stock`/`preferences`/`quest_state`)은 최초 1회 기존 프로필로 보존하며 매핑 불가 행도 유지합니다.
  - 프로필 전환 시 `profile_epoch`를 증가시켜 진행 중이던 호버·스캔·일지·진단 OCR 결과를 즉시 무효화해 늦은 결과가 다른 캐릭터에 기록되지 않도록 보호합니다.
  - 복합 인덱스 7종(`(profile_id, status)`, `(item_id, quest_id)`, `(quest_id, item_id)`, `(profile_id, item_id, location)`, `(build_id, step_order)` 등)과 배치 캐시(`ProfileRecommendationCache`)를 도입해 호버당 평균 33~38 μs, 114칸 일괄 평가 평균 3.1~4.1 ms, `HA_V_ActiveObjectiveNeeds` 풀스캔 0건을 달성했습니다.
- **퀘스트 부족분 시세 최우선 공통 추천 엔진 (`recommendation.py`, `store.py`, `planner.py`, `loot_hint.py`, `valuation.py`, `diag_ui.py`)**:
  - `store.py`, 파밍 플래너, 호버, 가방 교체, 전체 슬롯 진단, 인터랙티브 지도가 모두 동일한 `recommendation.evaluate_item()` 판정을 공유합니다.
  - 기존 메인 퀘스트 기본 추적(31개)을 **참고 후보(`reference_candidate`)**로 분리하고, 현재 캐릭터가 실제 수락한 **`in_progress` / `pinned` / `satisfied` / `ready_to_turn_in`** 퀘스트만 필수 획득 판단에 반영합니다.
  - 우선순위: 잠금/보호(처분 금지 + 퀘스트 부족 병기) → **초록 `Q!` 필수 획득**(확정 부족분 > 0, 가격보다 최우선) → **빨강 `Q?` 확인 필요**(수량·재고·연결·충돌 확인 요청, 과잉 판매/폐기 금지) → **확보·제출 대기**(추가 획득 강조 종료, 필요분만 보호, 가방 보유분 반출 전 표기·완료 자동 처리 금지) → 개인 목표 → **파랑 고가** → **회색 일반**. **개인 목표가 0이어도 진행 중 퀘스트의 필요량을 지우지 않습니다.**
  - 여러 퀘스트가 같은 소모품을 요구하면 미제출 요구량을 합산하고 보유 재고를 한 번만 배정하며, 비소모 보유(`hold`) 조건을 별도 처리합니다.
  - **가방 가득 참 교체 판단(`valuation.py`)**: 확인된 퀘스트 부족분 확보를 최우선 평가하여 더 비싼 안전 일반품이라도 최소 시세 손실 후보와 예상 손실을 안내합니다(보호·퀘스트·개인 목표·미확인 품목 제외, 불가 시 사유만 표시, 자동 조작 없음).
- **일지(`일지`) 및 필드 우측 퀘스트 추적기(`우측 추적기`) OCR 연동 (`quest_ocr.py`, `planner_ui.py`)**:
  - 상대 영역·앵커 기반으로 일지 좌측 카드(의뢰인+제목, 선택 강조 카드 판별), 중앙 양피지(`◈` 목표 행만 추출, 본문 서술·보상 제외), 우측 의뢰인을 읽고, 선택된 카드에만 중앙 목표와 우측 의뢰인을 연결합니다.
  - 필드 우측 추적기는 우측 좁은 영역의 퀘스트 밑줄을 기준으로 묶음 분리하며 흐릿한 취소선 행을 별도 감지하되 **취소선만으로 퀘스트 전체를 완료하지 않습니다**.
  - 특정 오독 문자열이나 고정 좌표를 하드코딩하지 않고 한글 자모 유사도 + 의뢰인 + 목표 품목 + 패치 별칭 다중 신호로 후보를 좁히며, 모호한 경우 후보 선택지를 제공합니다.
  - 일지·HUD 중복 관측을 1회로 병합하고, 수동 확정·완료 상태·충돌 수량은 자동 덮어쓰지 않으며, 변경 전후·근거 검토 창(`SyncReviewDialog`)과 `HA_QuestChangeLog` 기반 되돌리기(`직전 변경 되돌리기`)를 제공합니다.
- **캐릭터별·빌드별 비전투 성장 가이드 (`growth_seed.py`, `growth.py`, `growth_ui.py`)**:
  - 프로필당 여러 편집 가능 빌드(이름·색상·순서·목표 랭크)와 기본색(파밍 효율형 청록 `#14B8A6`, 보관·운반형 보라 `#A855F7`, 채집·제작형 주황 `#F97316`)을 제공하며, 빌드 색상은 성장 메뉴 전용으로 퀘스트 테두리와 구분했습니다.
  - 실제 게임 규칙(능력 Lv3/6/9 자동 해금·비배분, 숙련 Lv10~100 91pt·5pt/티어·Tier8 Capstone 35pt 누적 및 계열당 1/전체 2 제한, 경험치 해금 구간, 직업 2슬롯·1/75/150/225/300 등급)과 출처·확인일·빌드·사용 권한·검증 상태(`verified`/`candidate`/`rule`)를 로컬 시드에 분리 기록했습니다.
  - 숙련 개요 화면(예: 잔여 포인트 0)을 판별해 **'다음 포인트 획득 시 추천'**으로 표시하며 세부 노드 좌표나 투자 완료 여부를 추정하지 않습니다.
- **인터랙티브 로컬 파밍 지도 (`farming_map.py`)**:
  - HUNGER Companion 퀘스트 지도 UX 패턴을 참고해 로컬 PNG 위에서 **마우스 휠 부드러운 확대/축소(`25%~400%`)**, 좌/우 드래그 이동, 층 필터(`0F`/`-1F`/`1F`), 6종 레이어 토글(`퀘스트 목표`·`파밍 아이템`·`컨테이너`·`열쇠`·`탈출구`·`개인 북마크`), 퀘스트·아이템 집중 검색 및 플래너/메인창 **`지도에서 보기` 딥링크**, 마커 호버 툴팁, 현재 캐릭터 부족분 `Q!` 링 강조, 최단 동선, 마커 JSON 가져오기/내보내기를 구현했습니다(저작권 타일·외부 좌표 복제 없음).

## v0.6.1 — 2026-12-15

### 실시간 호버(`path=None`) OpenCV 연결, 메모리 패치 자동 학습 및 진단 JSON 확장
- **실시간 호버 메모리 스트리밍 (추가 전체 화면 캡처 없음)**: `hover_ocr.py`의 워커가 이미 캡처한 단일 호버 프레임(`$image`)에서 바로 80×80 BGRA 아이콘 패치(`patch_bytes = 25,600`) 또는 기존 검출 실패 시 호버 영역 프레임(`frame_bytes`)을 메모리 스트림으로 전달하고, 같은 워커에서 디스크 쓰기 없이 웜 Windows OCR(`ocr_png`)을 실행하도록 확장했습니다.
- **실시간(`path=None`) OpenCV 폴백 및 자동 템플릿 학습**: `vision_v2/hover_bridge.py`에서 `path=None` 실시간 호버 시에도 `slot_patch_bgra`로 즉시 OpenCV 마스크 템플릿을 자동 학습하고, 기존 검출 실패(비-FHD/QHD 등) 시 `fallback_frame_bgra`에 `estimate_grid_geometry(viewport_width=bounds[2])` + `detect_tooltip`을 실시간 적용합니다.
- **중복 방지·충돌 보류 및 기존 데이터 보존**: `vision_v2/matcher.py`에 `learn_template()`을 추가해 동일 ID 유사 템플릿(`NCC ≥ 0.94`, `cdiff ≤ 10`)은 `duplicate`로 중복 저장을 차단하고, 다른 ID와 충돌(`conflict_manual` / `conflict_template`)하거나 저대비(`low_contrast`)이면 학습을 보류합니다. 기존 `slot.icons.v1`·`slot.tooltips.v1`과 개인 재고(`stock`)는 그대로 보존되며 10초 툴팁 유지(`VISIBLE = 10.0`)도 유지됩니다.
- **진단 JSON 확장 및 덮어쓰기 방지**: `hover.py`·`bag_preview.py` 진단 기록에 `selected_engine`, `executed_engine`, `ocr_ms`, `total_ms`, `match_confidence`, `match_source`, `legacy_icon_learned`, `opencv_template_learned`, `learn_status_reason`, `bag_total_slots`, `bag_occluded_slots`, `screen_type`을 추가했습니다. `hover_ui.py`는 기본 저장 파일명을 `hover_diagnostic_YYYYMMDD_HHMMSS.json`으로 생성하며, `.gitignore`에 `diagnostic/`을 추가했습니다.
- 저장 이미지 기반 실제 워커 테스트(`patch_bytes`/`frame_bytes`/`ocr_png_bytes`)와 `path=None` 실시간 호버 모의 테스트(FHD 학습·중복 차단·10초 유지 + QHD OpenCV 폴백)를 별도 추가했습니다. 자동 재고 저장은 계속 보류하며 DB 스키마 변경은 없습니다.

## v0.6.0 (+ v0.5.4 긴급 오류 수정) — 2026-12-15

### 1. v0.5.4 긴급 오류 수정 및 10초 툴팁 유지 보완
- 원본 단독 소지품(`1912×1023`, 가방 12+6=18칸)과 필드 상자(`1919×1079`, 가방 10+8=18칸)에서 발생하던 `bag_note` 공백 및 영역 오분류를 해결했습니다.
  - `hover_target.bag_box`·`grid.scan_bag`·`win_ocr.HasBagHeader`가 필드 상자 분할 가방(`x ≈ 43.6%`)까지 포함하고, `HasBagHeader`는 2행 검증으로 흰 글자 오탐을 차단합니다.
  - `grid._frame`은 밝은 강조 테두리와 창 모드 ±1 px 미세 배율 드리프트를 수용하고, `grid._slots`는 툴팁에 가려진 칸(행 내부 공백 및 하단 테두리가 보이는 행 끝 칸)을 `occluded=True, empty=False`로 보존합니다(빈칸·재고 0 처리 금지). `win_ocr.Find`는 흰 `×N` 배지 좌측 경계를 추적해 제목 끝 `]` 노이즈를 줄였습니다.
- 10초 툴팁 유지(`VISIBLE = 10.0`)를 유지하면서, `win_ocr.Tooltip.QtySig` 및 `SlotProbe`에 우하단 수량/탄약 영역의 16-bin 잉크 지문을 추가했습니다. 커서가 정지해 있는 동안 동일 아이콘의 수량만 바뀌거나 다른 아이템으로 교체되면 즉시 카드를 숨기고 재인식합니다(비활성·숨김 시 캡처·OCR 완전 중단).

### 2. v0.6.0 OpenCV 하이브리드 엔진 본선 통합 (읽기 전용 · 자동 재고 동기화 보류)
- `vision_v2/landmarks.py`: 전역 coarse-to-fine `아이템` 3×3 랜드마크 검출 후 가방(12열/10열)·장비·공구 벨트를 랜드마크 기준으로 복원하고, 좌측 외부 영역(`x < lm.x - gap`)만 분리 분석해 단독 소지품·필드 상자·상점·창고를 100% 구분합니다. `vision_v2/tooltip.py`는 전체 툴팁 패널 하단 경계까지 검출해 가려진 슬롯을 `occluded`로 정확히 표시합니다.
- `vision_v2/matcher.py`: 2단계 하이브리드 매칭(1차 75바이트 트리밍 L1 고속 후보 검색 → 2차 사전 전처리 OpenCV/NumPy 마스킹 NCC 정밀 검증)으로 슬롯당 매칭 시간을 21.7 ms → **0.39 ms**로 단축하면서 배지+호버 변형 100% 정확도와 오인식률 0%를 유지했습니다.
- `vision_v2/geometry.py`, `vision_v2/engine.py`: 2축 SIMD 경계 맵 + `cv2.boxFilter` 최적화, 레이아웃·슬롯 썸네일 캐싱(변경된 슬롯만 증분 재분석), GUI 스레드 분리 `AsyncScreenAnalyzer`(오래된 세대 결과 폐기)를 구현했습니다. FHD 최초 전체 분석 평균 **182.5 ms**(최대 243.0 ms, 목표 ≤ 300 ms), 변경 1칸 재분석 평균 **43.4 ms**(최대 53.4 ms, 목표 ≤ 100 ms)를 달성했습니다.
- `hover_ui.py`, `vision_v2/hover_bridge.py`: 기존 엔진(v0.5.4, 기본값)을 유지하면서 OpenCV 엔진(v0.6.0)을 드롭다운에서 선택할 수 있게 통합했습니다(`settings["vision.engine.v1"]`).
- `diag_ui.py`, `app.py`: 저장된 스크린샷과 독립 관리창에서 화면 유형, 창고/가방/전리품/상점/장비 영역, 슬롯별 아이템명, 미인식·불확실·가림 상태, 매칭 신뢰도, 처리시간을 검증하는 **읽기 전용 전체 슬롯 진단 모드(`전체 슬롯 진단`)**를 추가했습니다(사용자 재고 DB 무변경).
- `vision_v2/benchmark.py`: 순환 참조를 제거하고 사전 정의된 독립 정답셋(실사 원본 8장 vs 합성 QHD/배지 변형 분리 보고, 검출 실패 분모 포함, 80칸 수동 전사 수량 정답 포함)으로 재작성했습니다. 자동 재고 저장은 보류하며 DB 스키마 변경은 없습니다.

## v0.5.3 + v0.6.0-exp — 2026-12-15

### 1단계 · v0.5.3 오류 수정 (본선 엔진)
- 단독 **소지품** 및 **필드 상자** 화면의 반투명 3D 배경 대응을 보강했습니다. `grid._frame`은 어두운 외부 여백뿐 아니라 슬롯 내부 2 px 대비로 테두리를 판정해 밝은 배경 위 슬롯이 가림(`blocked`)으로 오인되지 않도록 수정했고, 가방 3×3 헤더 검출(`grid._scan_bag_region`, `win_ocr.HasBagHeader`)은 절대 임계값 대신 상대 대비(`c - 70`)와 확장된 분할/단독 범위를 사용합니다.
- 툴팁 상단 선 검출(`win_ocr.Find`)에서 반투명 3D 배경 위 좁은 필드 상자 툴팁(최소 260 px)과 상단 대비(`y+3`·`y+12`) 검증을 추가해 밝은 배경 위 오탐·미탐을 줄였습니다.
- 10초 카드 유지 기능을 유지하면서, 카드가 표시 중인 동안에만 0.45초 간격으로 해당 단일 슬롯(`80×80` / `164×80`)만 초경량 확인(`SlotProbe`, OCR 없음)해 루팅·스크롤 등으로 아이템이 실제로 바뀌면 즉시 숨기고 새 아이템을 다시 인식합니다.

### 2~3단계 · v0.6.0-exp 실험용 OpenCV 비전 엔진 및 벤치마크
- 기존 v0.5.3 엔진과 사용자 DB를 그대로 유지한 채 별도 실험 패키지 `vision_v2/`(OpenCV + NumPy)를 구현했습니다.
  - Sobel 에지 투영 + 1D 자기상관 기반 슬롯 피치·크기 자동 추정(FHD·QHD·축소 화면 대응)
  - `TM_CCOEFF_NORMED` UI 기준점 검출 및 창고·가방·상점·필드 상자·장비·공구 벨트 자동 분류
  - RatEye 방식의 배지 마스킹(테두리·우상단 `!`/잠금/`X`·우하단 수량/용량/탄약·좌하단 내구도 바 제외) `TM_CCOEFF_NORMED` 템플릿 매칭 + 기존 75바이트 특징 100% 바이트 호환
  - Windows OCR 우선 + 선택적 PaddleOCR/RapidOCR 지연 보조 어댑터, 불확실·중복 결과 자동 저장 차단
- 동일 실제 스크린샷 + QHD 합성 기준 헤드투헤드 벤치마크(`vision_v2/benchmark.py`)를 수행하고 5개 참조 프로젝트(Hunger Field Guide, RatScanner, RatEye, OpenCV, PaddleOCR) 기술 분석을 `RESEARCH.md`에 정리했습니다. DB 스키마 변경은 없습니다.

## v0.5.2 — 2026-12-15

- 마우스 인식 카드와 테두리의 표시 유지 시간을 **3초에서 10초**로 늘렸습니다. 커서가 같은 칸에 머무르는 동안 추가 화면 캡처 없이 최대 10초까지 표시하며, 칸을 벗어나거나 창이 비활성화되면 즉시 숨깁니다.
- 툴팁 상단 선 검출을 보강했습니다. 어두운 내부를 유지한 채 최대 3 px 밝은 끊김을 잇고(최대 10 px), 같은 툴팁의 인접 행(±4 px)이 중복 패널(`multiple`)로 오인되는 문제를 제거했습니다. 제목 영역을 `Clone` 후 확대해 흰 묶음 배지 테두리가 3배 OCR에 섞이던 노이즈(`천 방어판 I` 등)를 없앴습니다.
- 마우스 인식에서 툴팁의 흰 묶음 배지(`×N`)를 함께 읽어 카드에 **현재 묶음 ×N (기준가 합계)**을 읽기 전용으로 표시합니다(저장 재고 변경 없음). 공구 벨트·보관 무기·상점의 **164 × 80 px 넓은 무기 칸**도 제목 조회와 테두리를 지원합니다(80 × 80 아이콘 사전에는 저장하지 않음).
- **단독 소지품 화면**의 왼쪽 상단 12열 가방(`아이템 · N/18`)을 `grid.scan_bag`, `hover_target.standalone_bag_box`, `hover_ocr`에서 함께 지원합니다. 가방 헤더 유무를 워커 내부에서 먼저 판별해 가방이 없는 화면에서는 불필요한 픽셀 전송을 생략합니다.
- `앰플` → `앰풀` 표기 추정 조회를 기본 앰풀 외 모든 앰풀 계열 활성 품목(조회 전용, 아이콘 기억 제외)으로 일반화했습니다. 이름 불일치·중복 실패 시 실제 OCR이 읽은 문자열을 안내하고, 관리창에 사용자 동의 기반 **진단 저장** 버튼(이미지·재고 제외, 메타데이터 JSON만 저장)을 추가했습니다. DB 스키마 변경은 없습니다.
- Windows 테스트 154개, 기존 ZIP 검증 2종, 저장된 실제 툴팁 3장 재검증을 통과했습니다. 실게임 단독 소지품·무기 칸 호버·QHD 배율·FPS 측정은 검증이 남아 있습니다.

## v0.5.1 — 2026-12-15

- 마우스 인식에서 강조 칸의 네 변과 커서를 확인하면서 테두리 밝기, 칸과의 간격, 툴팁 너비와 상단 선의 작은 끊김을 허용합니다. 실패하면 범위를 넓혀 한 번 재시도하고 같은 제목을 두 확대율로 대조합니다.
- 관리창에 인식이 멈춘 단계와 직전 실패 원인을 표시합니다. 저대비 그림과 조건을 만족하는 ‘기본 앰플’ 표기 추정은 조회만 하며 아이콘으로 기억하지 않습니다.
- **가방 칸 함께 읽기**를 추가했습니다. 카드에서 보이는 가방 사용 칸, 현재 칸 수량 또는 별도 기호, 저장 수량을 구분합니다. 미등록 수량은 재고 0으로 처리하지 않습니다.
- 슬롯 분석에서 7·8과 폭이 좁은 9의 판독을 보완했습니다. 원형 기호와 용량 옆 숫자는 수량 합계에서 계속 제외합니다. DB 변경은 없습니다.
- Windows 테스트 149개와 기존 ZIP 검증 2종을 통과했습니다. 실제 게임의 기본 앰풀 툴팁과 가방 호버는 검증이 남아 있습니다.

## v0.5.0 — 2026-12-14

- **마우스 인식 모드**를 추가했습니다. 대상 창에서 커서를 잠시 멈추면 툴팁과 강조 칸을 읽고, 이름이 명확하면 아이콘 특징을 로컬에 기억합니다. F6으로 중지·재시작합니다.
- 인식한 한 칸에 초록·빨강·파랑·회색 테두리를 표시합니다. 창고와 가방의 저장 수량, 퀘스트 상태·부족분, 개인 목표 및 개당 기준가를 카드로 보여 줍니다. 고가 기준 기본값은 1,000동입니다.
- 인식 중 이동·창 전환·최소화·중지 시 오래된 결과를 버립니다. 포인터가 멈춰 있어도 화면을 계속 읽지 않습니다. 수동 입력과 기존 재고는 유지합니다.
- **슬롯 분석** 창으로 돌아올 때 새 아이콘 후보를 대조하고 연결이 바뀐 일괄 선택을 해제합니다. 기존 DB 구조와 F8 수동 인식을 유지합니다.
- Windows 테스트 134개와 기존 ZIP 검증 2종 통과. 저장된 툴팁 3장과 테스트 창에서 확인했습니다. 미식별 28종 전체, 실게임 인식과 프레임 영향은 미검증입니다.

## v0.4.1 — 2026-12-14

- **툴팁 아이콘 기억**을 켜면 한 번의 OCR에서 강조된 칸과 고유 ID를 함께 연결합니다. 여러 이미지를 선택해 처리하거나 중지할 수 있습니다.
- 다음 슬롯 분석에서 직접 확인한 ID, 툴팁, 로컬 참고 후보를 구분합니다. 그림과 이름이 충돌하면 자동 제안을 보류합니다.
- **후보 일괄 선택**과 **수량 검토 후 반영**을 추가했습니다. 중복 및 미판독 수량을 제외하고 모든 페이지 검토가 끝나야 한 번에 저장합니다. 직접 확인한 그림과 추정 후보는 별도로 관리합니다.
- 외부 사이트의 아이콘을 수집하지 않았습니다. 툴팁 왼쪽에 강조된 칸이 보이는 80 px 화면을 시험했습니다. 실시간 게임과 다른 배율은 미검증입니다.

## v0.4.0 — 2026-12-14

- FHD 크기 한글 툴팁의 이름과 묶음 수를 분리했습니다. 총량 모드는 툴팁이 감지되면 중단하며 한 줄만 인식한 경우 직접 확인을 요구합니다.
- **슬롯 분석**에서 창고 스크롤 PNG를 연결하고 일반 가방 영역을 분리합니다. 그림별 수량 후보, 미확인 표시, 검토 후 저장, 아이콘 기억을 추가했습니다. 빈칸과 가림에서 개인 재고를 지우지 않습니다.
- **파밍 플래너**에서 한글패치 제목을 연결하고 일지 PNG로 목록을 좁힐 수 있습니다. 공개 목록은 브라우저 링크로 제공합니다. 퀘스트 진행 상태는 직접 관리합니다.
- 빈 DB의 첫 설정, 개인 지도 폴더 메뉴, 선택한 아이템이 없을 때 F6 안내와 일지 취소 처리도 개선했습니다. 기존 테이블과 진행 키를 유지합니다.
- Windows 자동 테스트 83개와 기존 ZIP 검사 2개가 통과했습니다. 첨부된 16장으로 동작을 확인했습니다. 실시간 게임 화면, 다른 배율, 내용물이 있는 가방은 미검증입니다.

## v0.3.0 — 2026-12-14

- Windows 내장 한글·영문 OCR을 이미지 또는 명시적으로 선택한 화면 영역에서 한 번씩 실행합니다. 전역 F8은 화면 인식을 활성화한 동안만 등록합니다. 중지·최소화·닫기와 HUD 숨김 시 작업을 취소합니다.
- 툴팁 조회와 창고·가방 총량 동기화를 분리했습니다. 글자 간격, 한영 병기와 수량 표기를 해석하고 이름 충돌과 이전 번역, 감소·0·중복은 검토로 보냅니다. 묶음 단위로 이전 재고와 시각을 보존하고 충돌 없는 경우 되돌릴 수 있습니다.
- 검색에서 제외된 선택 항목의 오래된 저장값, 잘못된 ID·빈 목록 가져오기, 검토 도중 발생한 재고 변경과 OCR 종료 후 지연 콜백을 처리했습니다. 설정만 바꾸면 재고 시각을 유지합니다.
- 스택 기준 가방 교체·품목별 기대가치, 상인별 단가 비교, 출격 손익, 직업 레벨·등록 제작법 연결, 로컬 PNG 북마크와 부족 품목 경로를 추가했습니다.
- 데이터 관리 메뉴, 스크롤 가능한 상세 화면, 반투명 HUD, 사용자별 Python 3.13 경로 지원을 추가했습니다. 기존 사용자의 SQLite 테이블을 유지하고 신규 테이블 6개를 설계 SQL에 반영했습니다.
- GitHub 초기 설계 문서 및 지식 베이스를 통합하고 Companion 로그인 화면·내보내기와 국내 도구 비교를 RESEARCH.md에 정리했습니다. 외부 API 및 게임 연동은 추가하지 않았습니다.
- Windows 자동 테스트 51개와 기존 두 원본 ZIP 회귀 검사 통과. 아이콘·전체 슬롯 동기화는 미구현입니다. 실제 게임 OCR·클릭 전달·FPS·정책 허용은 미확인입니다.

## v0.2.0 — 2026-12-14

- Companion의 저널과 획득처 시뮬레이션을 참고하여 로컬 플래너 독립 구현.
- 원본 퀘스트 태그 기반 수동 추적/완료, 반복 퀘스트 선택, 창고·가방 부족량 분리.
- 관측 재고 및 기준가 요약, 허가된 획득처 JSON 입력, 출처·버전 보존.
- 독립 확률 가정 수색 계산기 추가. 미확인 수량과 기존 보호 규칙 유지.
- v0.1 DB 호환, 원본 두 파일 통합 테스트 및 Xvfb UI 확인. Windows/FPS/OCR 미검증.

## v0.1.0 — 2026-12-14

- Python/Tkinter/SQLite 기반 초기 프로토타입.
- 아이템 검색, 원본 DB 직접 가져오기, 한글·영문·이전 번역명 매핑.
- Compact v1 LocRes 분석, 등록된 파일 변경 감지, 변경 알림, 이력 기록.
- 수동 창고·가방 기록, 목표 수량, 보호 설정, 제작법 등록, 기초 추천.
- 소형 HUD와 토글 단축키 구현; Windows 게임 환경 검증 미완료.
- Git 초기 등록용 README, 개발 로드맵, 제외 규칙 작성 및 통합 테스트 재실행.
