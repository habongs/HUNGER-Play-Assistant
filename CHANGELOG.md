# 변경 이력

## v4.8.32-native (`M`·`Esc` 지도 즉시 종료 상태 머신[잔상 제거 & 3D 상단 길안내 보존] · 상단 나침반 HUD 단조 기한[`next_present_due_at`] 갱신 스케줄러[`26.31 → 50.68 Hz`, 제한 건너뜀 `417 → 29`] 및 채택 표본 나이/`DeferWindowPos` 복구/`40~60초` 급회전 채점 · 귀환 정산 5대 보호품 자동 판매 노출 `520 → 0종` · 한국어 스토리 체인 `summary_ko` 48종 완비 · `ui.language.v1` 트랜잭션 저장·실패 롤백 · 95개 4개국어 문장 카탈로그[`ui_messages.json` + `build.rs` 검증기] · 나침반/`M` 지도/호버/`[` 성장 스캔 현지화 단일화[`121/121` 핀 일치]) — 2027-01-01

- **[1. `M`·`Esc` 지도 종료 단일 상태 머신 및 커서 잔류 재오픈·지연 응답 차단] (`native_engine/crates/pa-app/src/overlay_runtime.rs`, `native_engine/crates/pa-compositor/src/lib.rs`)**:
  - `MapOverlayCoordinator`(`Closed → Probing → Open → Closing → Closed`), 포커스 재진입 키 래치 동기화(`RisingKeyTracker::sync_on_focus_gain`), 이벤트 배수 직전 `Esc` 최우선 폴링(`Esc` > `M`), RAII `MapProbeTokenGuard` 및 `ProbeJob::MapClosingCheck`(`ConfirmedNonMap` / `MapObserved` / `CaptureFailed`)를 도입했습니다.
  - `Open` 또는 `Probing`(`1.6초` 대기 중) 상태에서 `M` 재입력 또는 `Esc` 감지 즉시 `map_pins`, `map_status`, `map_hover` 3개 레이어만 같은 틱에 `SW_HIDE`(실제 Win32 `IsWindowVisible` 확인 포함)하고, 3D 상단 나침반 길안내(`Always`/`Peek`/`Off`/`Menu Only`)와 저장 핀·임시 핀·북마크·경로·플레이어 위치·퀘스트는 그대로 보존합니다(`Closing` 중 신규 자동 탐색·지연 워커 DB/위치 기록·지도 재그리기 전면 차단, 해제 후 새 정상 `M`/`]` 재열기 즉시 허용).
- **[2. 상단 나침반 HUD 단조 기한 스케줄러(`deadline`) · 채택 표본 나이 분리 · `DeferWindowPos` 복구 · `40~60초` 급회전 분리 채점] (`native_engine/crates/pa-capture/src/{lib.rs,dxgi.rs}`, `native_engine/crates/pa-compositor/src/{lib.rs,canvas.rs}`, `native_engine/crates/pa-app/src/{overlay_runtime.rs,http_api.rs}`, `tools/{analyze.py,score_pairs.py,Read-HudSample.ps1}`)**:
  - `4.8.23` 기본 `GdiSpritePoolLayer` + `DXGI Hold`(`BeforeNextAcquire`) + 임시 핀 5후보를 유지하고 `14ms` 강제 고정이나 `timeBeginPeriod` 없이, Windows 11 프로세스별 `15.625ms`(`64 Hz`) 타이머 틱에서 `8ms` 고정 재대기가 매 2번째 틱을 건너뛰던 문제를 단조 `next_present_due_at` 기한 스케줄러(`pacing_mode_override: "deadline" | "legacy_8ms"` 가역 비교 지원)와 진단 세대 스레드 레이스 제거로 해결했습니다.
  - 격리 비공개 데스크톱 3회 교차(`AB/BA/AB`) 모의 시험 결과: 기존 `legacy_8ms @ 16ms` 중앙값 `26.31 Hz`(제출 간격 P50 `30.98ms`, 제한 건너뜀 `417회`) → 신규 기본 `deadline @ 16ms` 중앙값 **`50.68 Hz`**(제출 간격 P50 `15.51ms`, 제한 건너뜀 `29회`, 스프라이트 업로드 `9회`, 이동 `801회`, 제출 P99 `789 µs`, 실패 `0회`, `render_static` 3/3회 정확히 `1프레임 / 0이동`)를 확인했습니다.
  - 채택된 방위 표본 전용 계보(`AcceptedHeadingLineage`: `copied_at → first_submit`, `accepted_at → first_submit`), DXGI 6분류 슬롯 카운터, 회전 시작 시 `steady_streak` 즉시 해제, `total_gdi_batches` vs `total_dcomp_real_commits` 분리, `EndDeferWindowPos` 실패 시 `SetWindowPos` + `GetWindowRect`/`IsWindowVisible` 동기 복구 및 `score_pairs.py`의 `10~40s`·`0~end`·`0~20s`·`20~40s`·**`40~60s`(빠른 회전)** 분리 채점을 추가했습니다. *(모의 시험 수치를 실게임 FPS로 환산하지 않으며, 실게임 CapFrameX 60초 측정 전까지 `실게임 미검증`으로 분리합니다.)*
- **[3. 귀환 정산 5대 보호품 전 경로 통일 (`520 → 0종` 노출)] (`native_engine/crates/pa-db/src/{recommend.rs,logistics_extra.rs}`, `native_engine/crates/pa-db/tests/v430_audit_regression.rs`, `web_ui/views/stash_view.js`)**:
  - `ItemEvaluation::is_auto_disposal_blocked` 및 `auto_sellable_bag_qty` 단일 규칙을 `recommend.rs`(`safe_dispose_qty = 0` 및 `교체 가능` 문구 차단), `/api/stash/cleanup`, 실시간 가방 버리기/포화 교체, `/api/triage`, `/api/triage/deposit`, `/api/triage/settle`(`clear_surplus_as_sold=true` 포함) 전 경로에 통합했습니다(`'회복템'`은 `Medicine` 27종 유지).
  - 908종 전체 카탈로그 시험(`stash=10, bag=2`)에서 5대 보호 부류 합집합 `651종`(전체 보호 플래그 `688종`, `0동` 미확인 `45종` `verify_needed` 보류)의 `safe_sell`·창고 정리(`default`/`strict`/`recommended`) 노출이 **`0건`**이며, 6보호품+`무쇠 냄비(8동×2)` 샘플 정산 및 되돌리기가 정확히 동작함을 배포 ZIP과 헤드리스 Chrome UI 클릭으로 검증했습니다.
- **[4. 한국어 스토리·탐험 체인 `summary_ko` 48종 완비 · `ui.language.v1` 트랜잭션 저장/롤백 · 95개 4개국어 문장 카탈로그(`ui_messages.json`) · 오버레이 현지화 단일화(`121/121` 핀)] (`games/hunger/data/{quest_chains.json,i18n_dictionary.json,item_locations.json,map_guides.json,growth_seed.json}`, `native_engine/crates/pa-db/src/store.rs`, `native_engine/crates/pa-vision/src/{growth_scan.rs,cosmetic_scan.rs}`, `native_engine/crates/pa-app/{build.rs,src/http_api.rs,src/overlay_runtime.rs}`, `web_ui/{ui_messages.json,ui_messages.js,i18n.js,app.js,item_locations_ui.js,settings_drawer.js,views/*}`, `tools/validate_i18n.py`)**:
  - `quest_chains.json` 48개 전 체인의 `summary_en` 전체 본문을 충실히 번역한 `summary_ko`를 수록(`ko` 모드 영어 요약 `48 → 0건`)하고, 지명·열쇠 스폰(`ID_Key_*` 노출 제거)·숙련 설명 `zh`/`ja` 영문 폴백 `0건` 및 다중 핀 퀘스트 위치 요약을 보강했습니다.
  - `set_ui_language_checked`를 SQLite `SAVEPOINT` + 영향 행 `1` + 재조회 일치 검증(실패 시 HTTP `500` `{"ok":false}` 및 기존 언어·revision 보존)으로 강화하고, `switchUiLanguage` 직렬화·롤백으로 HTTP `500` 주입 시 선택기·서버·토스트 모두 기존 언어(`ko`)를 유지하며 허위 성공 토스트가 `0건`임을 검증했습니다.
  - `web_ui/ui_messages.json`(95개 4개국어 완결 문장 템플릿)과 `pa-app/build.rs` 컴파일 타임 검증기(누락 키·빈 문자열·`{인자}` 불일치·비한국어 한글 혼입 시 빌드 실패)를 도입하고, 나침반·`M` 지도·호버·`[` 성장 스캔(`GrowthScanStatusKind`) 현지화 및 픽셀 폭 기반 UTF-8 안전 절단을 단일화했습니다(`GET /api/diagnostics/overlay-locale`: `121/121` 핀 4개국어 일치, 영어 `Daily 62 / Weekly 16 / Monthly 7 / Repeatable 21` 구분, 헤드리스 Chrome CDP `en/zh/ja` 전 탭·드로어·공유 입력창 한글 누수 `0건`).

## v4.8.31-native (저가치 처분·버리기 추천 5대 필수 품목군[탄약 · 회복/의료품 · 수리·방어 도구 · 일일/반복 포함 전체 퀘스트 품목 · 미장착 직업 포함 전체 제작·정제·외형 재료 및 도안 + 기준가 미확인 `0동` 품목] 무설정 자동 제외 & 4개국어 보호 사유 동기화) — 2026-12-31

- **[1. 저가치 처분·가방 버리기/교체 추천 5대 필수 품목군 선언적 자동 제외 (`Minimal by Default` · 관리 부담 제로)] (`games/hunger/game_spec.json`, `native_engine/crates/pa-db/src/{game_pack.rs,recommend.rs,store.rs,logistics_extra.rs}`)**:
  - 별도 제외 설정 창을 관리할 필요 없이 `GameSpec.rules`(`disposal_excluded_categories`, `disposal_excluded_item_ids`, `exclude_all_quest_items_from_disposal`, `exclude_all_crafting_materials_from_disposal`, `disposal_category_reasons`)를 선언적으로 확장해 아래 5대 필수 품목군과 기준가 미확인(`0동`) 품목을 인게임 가방 **`버리기 1순위 후보` / `정리 시 'OO' 먼저 비우기` / 가방 포화 `⇄ 교체` 희생 후보** 및 대시보드·AI 코파일럿 **`창고 안전 정리 추천`**에서 자동 제외했습니다:
    1. **탄약 (`Ammunition`)**: 조잡한/중형/대구경/정제된/특수 탄약 전종
    2. **회복템 (`Medicine`)**: 앰풀, 붕대, 드레싱, 혈액 주머니, 부목, 보조기, 해독제, 지혈대 전종
    3. **수리·방어 도구 (`ArmorPatches` + `Tools`)**: 천/가죽/세라믹/강철/다마스쿠스 방어판 전종 및 녹슨/숙련공/기계공/정교한/태엽 집게 등 수리·유틸 도구 전종
    4. **퀘스트 품목 (일일·주간·반복 의뢰 포함 전체)**: `Quest` 분류뿐만 아니라 현재 미수락 상태인 `[일간]`·`[주간]`·`[월간]`·`[서브]` 반복 의뢰 및 스토리 의뢰에 연결된 전체 품목(`약전 ID_Uncommon_QuarantineDiary` 변형 ID 포함)
    5. **제작·정제·외형 재료 및 도안 (`Recipes` + 9직업 전 티어·샤토 제작·외형 재료 전체)**: 직업을 아직 스캔·선택하지 않았거나 다른 직업/상위 티어에 속한 재료(`Herbal`, `Spice`, `Mechanisms` 및 `profession_and_cosmetics.json`·`HA_CraftingRequirement`·`HA_CosmeticRequirement` 전 재료 263종 + 도안 292종)
  - **보유 보호와 외부 신규 획득 우선순위 분리 유지 (`Minimal by Default` & `Fail-Safe`)**: 외부 상자·시체의 일반 탄약이나 비장착 직업 재료에 불필요한 획득 강조 테두리를 띄우지 않으며, 가방 내 동일 품목 부분 스택 `0칸 합치기`(`stack`)와 귀환 정산 `보관품만 창고 반출`(`deposit_keep_only`) 정량 목표 분할 수식은 기존 그대로 보존했습니다.
- **[2. 4개국어(`KO / EN / ZH-CN / JA`) 보호 사유 및 창고 정리 안내 동기화] (`games/hunger/game_spec.json`, `web_ui/views/stash_view.js`, `web_ui/i18n.js`, `native_engine/crates/pa-db/tests/v430_audit_regression.rs`)**:
  - 품목군별 처분 제외 사유와 창고 정리 계산기 상단 자동 제외 안내 문구를 한국어·영어·중국어(간체)·일본어 4개국어로 완비하고 `en`/`zh`/`ja` 한글 누수 `0건` 및 Rust `92/92` 회귀 테스트 통과를 검증했습니다.

## v4.8.30-native (단일 버전 원천[`VERSION`] & 빌드별 `release_build_id`/원자적 설치·롤백 검증 · 매입가[`HA_quotes`] 트랜잭션 쓰기 검증[`check_quotes.py 6/6`] · 상단 나침반 5후보 내 6~25번째 주 핀 포함 및 타 핀 삭제 시 주 목표 보존 · 읽기 전용 층 목록[`/api/maps/{id}/floors`] 타 지도 공유 검증 & 유니코드 Grapheme 절단[`25/25`] · 손상 지하 타일 실제 WebP 디코딩 단건 복구 · 6종 전 해상도 지도 가시 공간 확보 · 대시보드 경량 조회 & 4개국어[`KO / EN / ZH-CN / JA`] API·DOM 한글/영문 폴백/`ID_*` 누수 `0건`) — 2026-12-31

- **[P0-0. 상단 나침반 HUD 무끊김 합성·캡처 경로 보존 및 3쌍 교차 모의 검증] (`native_engine/crates/{pa-compositor,pa-capture,pa-app}`)**:
  - 기본 `GdiSpritePoolLayer`(`BeginDeferWindowPos / EndDeferWindowPos` 0-업로드 이동), `DXGI Hold`(`BeforeNextAcquire`), 최신 슬롯 우선 조회, `CompassHeadingOneEuroFilter`, 표시 주기·FOV·Focus/Peek/`F6`·절전을 그대로 유지하고 `4.8.29` 최종본 대비 독립 데스크톱 3쌍 교차 모의 시험 **`MOCK_ONLY_PASS`**(렌더 P99 중앙값 `286 → 280 µs`, 제출 P99 중앙값 `978 → 823 µs`, 16초 제출 `444 → 442`, 이동 `435 → 433`, 실패 `0`)를 확인했습니다.
- **[P0-1. 단일 버전 원천(`VERSION`), `release_build_id` 전파, 원자적 설치·롤백 및 시맨틱 버전/빌드 확인] (`VERSION`, `native_engine/crates/pa-db/build.rs`, `native_engine/crates/pa-app/{build.rs,src/http_api.rs}`, `build_tools/{build_native_exe.py,installer_bootstrap.cs}`, `web_ui/settings_drawer.js`)**:
  - 루트 `VERSION`을 유일한 버전 원천으로 통합하고 빌드마다 생성한 `release_build_id`를 `PlayAssistant.exe`(`/api/health`, `/api/system/build-identity`), `PlayAssistant_Native_Setup.exe`, `BUILD_TRUST_MANIFEST.json`, `INSTALL_MANIFEST.json` 및 설정 드로어(복사·해시 진단 버튼 포함)에 일관 전달하며, `build/staging/<release_build_id>/` 격리로 `--no-setup` 후보 빌드가 최종 배포 ZIP을 덮어쓰지 않도록 분리했습니다.
  - Setup에 동일 볼륨 임시 스테이징 → 크기·SHA-256 사전 검증 → 구버전 백업 → 원자적 교체 및 디스크 재검증 → 매니페스트·레지스트리 갱신(실패 시 자동 롤백)과 프로세스 소유 확인 후 포트 종료를 적용하고, `/api/system/check-update`가 숫자 버전 대소·동일 버전 다른 빌드(`복구 설치 가능`)·확인 불가를 정확히 구분하도록 개선했습니다.
- **[P0-2. 매입가(`POST /api/economy/quotes`) 실제 DB 반영 검증 및 허위 성공 차단] (`native_engine/crates/pa-db/src/logistics_extra.rs`, `native_engine/crates/pa-app/src/http_api.rs`, `web_ui/{api.js,app.js}`)**:
  - 입력 검증 오류(`400`)와 DB 쓰기 실패(`500`, `{"ok":false,"error":"매입가를 저장하지 못했습니다."}`)를 분리하고 `SAVEPOINT` 트랜잭션 안에서 영향 행 `== 1` 및 동일 `(item_id, trader)` 행 재조회 일치 확인 후에만 커밋·revision 갱신을 수행하도록 수정했습니다(`ABORT`/`IGNORE` 트리거에서도 기존 가격·revision 보존, `check_quotes.py` **`6/6 PASS`**).
  - 상세 서랍에 중복 클릭 차단, 응답 필드 검증, 응답 유실 시 해당 거래처 단건 재확인 및 세션(프로필·게임) 전환 가드를 추가했습니다.
- **[P0-3. 표시 후보 5개 상한 내 6~25번째 주 핀 포함 및 타 핀 삭제 시 생존 주 핀 보존] (`native_engine/crates/pa-app/src/overlay_runtime.rs`, `native_engine/crates/pa-db/src/store.rs`)**:
  - 힙 할당 없는 고정 5슬롯 `select_temp_waypoint_candidates`로 6번째 이후 주 핀 선택 시 `[1,2,3,4,주핀]`을 유지하고(`wp:{temp_id}` 식별자로 동일 XY 다른 층 보존·중복 주 플래그 결정적 단일 선택), `remove_temp_waypoint`에서 주 핀이 아닌 항목을 지워도 살아 있는 기존 주 핀 `temp_id`가 초기화되지 않도록 수정했습니다.
- **[P0-4 & P1-4.1. 활성 지도 부작용 없는 타 지도 공유 코드 층 검증 및 유니코드 Grapheme 안전 절단] (`native_engine/crates/pa-db/src/logistics_extra.rs`, `native_engine/crates/pa-app/src/http_api.rs`, `web_ui/{api.js,item_locations_ui.js}`)**:
  - `active_map_id`와 revision을 전혀 변경하지 않는 읽기 전용 `GET /api/maps/{id}/floors`를 추가해 다른 지도 공유 코드(`PA-ROUTE:v1:`)도 대상 지도의 실제 층 목록으로 원자적 검증하고(`wrong_map_floor`·`last_invalid` 전체 거부, `valid_other` `undercroft-lower` 허용), `Intl.Segmenter` Grapheme 단위 절단과 `raw_label` 우선 재공유로 이모지 서로게이트 깨짐 및 `[스쿼드]` 중복 누적을 제거했습니다(`check_share` **`25/25`** + 추가 경계 **`5/5`**).
- **[P1-5, P1-6, P2-7 & 4개국어 전수 보완. 손상 지하 타일 실제 WebP 디코딩 복구 · 6종 해상도 지도 가시성 · 대시보드 조회 최적화 · 4개국어 누수 `0건`]**:
  - **지하 타일 단건 복구 (`pa-vision/src/ocr.rs`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `web_ui/views/quests_map_view.js`)**: 타일 워커에서 WIC `WebpDecoderId` 실제 픽셀 디코딩(`<=4MB`, `16..=2048px`)과 `(len, mtime)` 캐시로 `0바이트`·비-WebP·절단 WebP를 모두 차단(`502` + `Cache-Control: no-store`, 기존 정상 캐시 원자적 보존, `?retry=` 실패 타일 단건 우회 재요청, 검증 유효 타일 수/파일 존재 수 분리)했습니다.
  - **중간 화면 지도 가시성 (`web_ui/views/quests_map_view.js`, `web_ui/styles.css`)**: 자동 접기와 사용자 수동 선택을 분리하고 스크롤 `0` 보정 가시 높이가 `<240 CSS px`일 때만 자동 접어 `1280×720`(`400px`)·`1366×768`(`448px`)·`1536×864`(`545px`)·`1600×900`(`581px`)·`1920×1080`(`478px ≥ 457px`)·`2560×1440`(`872px ≥ 852px`) **6/6 전 해상도 합격** 및 수동 선택 보존을 확인했습니다.
  - **조회 최적화 및 4개국어 완결 (`pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `tools/build_4lang_dictionary.py`, `games/hunger/data/*.json`, `web_ui/*`)**: 정적 별칭/던전 핀 캐시와 `?view=dashboard` 선택형 경량 조회로 `quests` P50 `-30.5%`(경량 `-62.1%`, 바이트 `-65.3%`)·`briefing` P50 `-67.8%`·`maps/pins` P50 `-13.4%`(경량 바이트 `-63.6%`)를 달성하고, `en`/`zh`/`ja` 전 API 응답과 5개 탭·상세/설정/피드백/AI 전 화면 라이브 DOM에서 **한글 누수 `0건`, 중·일 영문 폴백 `0건`, `ID_*` 노출 `0건`**을 전수 검증했습니다.

## v4.8.29-native (지상·지하 다층 경로 계산·음수 좌표·출발점 층 수정[`check_routes.py 16/16`] · 스쿼드 공유 코드[`PA-ROUTE:v1:`]/임시 핀 층·24곳 원자적 보존 · 보스런 트랜잭션 DB 쓰기 검증 및 허위 성공 `0건` · `1366×768` 소형 창 초기 지도 가시 높이 `0 → 442.22 CSS px` 확보 · 기록 매입가↔평판 기준 예상가 출처 분리 & 지하 타일 재시도 배너 · 4개국어[`KO / EN / ZH-CN / JA`] 정규 데이터 딕셔너리 `1,680건` 및 의뢰 재료 `ID_*` 노출 `0건`) — 2026-12-31

- **[P0-0. 상단 나침반 HUD 무끊김 합성·캡처 경로 보존] (`native_engine/crates/{pa-compositor,pa-capture,pa-app}`)**:
  - 기본 `Auto → GdiSpritePoolLayer`(`BeginDeferWindowPos / EndDeferWindowPos` 고정 라벨 회전 중 0-업로드), `DXGI Hold`(`BeforeNextAcquire`), 최신 슬롯 우선 조회, `CompassHeadingOneEuroFilter`, 60Hz 표시 주기 및 Focus/Peek/`F6` 정책을 그대로 유지하고 프레임당 DB/파일/라우팅 작업을 일절 추가하지 않았습니다.
- **[P0-1. 지상·지하 다층 경로 계산, 음수 좌표 및 출발점 층 검증] (`native_engine/crates/pa-db/src/logistics_extra.rs`, `native_engine/crates/pa-app/src/http_api.rs`)**:
  - `resolve_map_floors` 공통 해석기를 도입해 `floor_idx` 우선·구형 `floor_index` 호환·양쪽 불일치 및 지하 순번 누락 거부·단층 맵 `surface=0` 호환을 구현하고, `start`의 `clamp(0.0, 1.0)`을 제거해 자크의 별채 북부 음수 좌표(`ny = -0.06198`)와 동일 좌표 입구(`R07` 2지점 유지·`85m`·층 이동 `1회`, `R09` `0m`·`0회`, `R10` 지하→지상 `85m`·`1회`)를 정확히 복원했습니다.
  - 미등록 지도/층, 범위 외 좌표(`-0.10..=1.02` 밖), `25개` 이상 노드를 조용한 `.take(24)` 절삭 없이 HTTP `400`과 오류 설명으로 원자적 거부하며(`apply_to_hud=true` 실패 시 기존 임시 핀 100% 보존), 방문 구간 `total_meters`와 `recommended_extract.leg_meters`를 명확히 분리해 `추천 동선 · 예상 거리`로 표시합니다(`check_routes.py`: `4.8.28` `3/16` → `4.8.29` **`16/16 PASS`**).
- **[P0-2. 스쿼드 공유 코드(`PA-ROUTE:v1:`), 경로 바구니 및 임시 핀 층·개수 왕복 보존] (`native_engine/crates/pa-db/src/store.rs`, `native_engine/crates/pa-app/src/http_api.rs`, `web_ui/{item_locations_ui.js,views/quests_map_view.js}`)**:
  - `TempWaypoint`와 `RawMapNode`에 `floor_id`를 보존하고, `PA-ROUTE:v1:` 공유·가져오기·경로 최적화·임시 핀 배치 상한을 **`24곳`**으로 통일했습니다(`slice(0, 20)` 절삭 제거, `21`·`24`곳 한글/이모지/음수 좌표/동일 좌표 이층 지점 100% 왕복 보존, `25`곳 및 손상 항목 명시적 거부·무변경).
  - 층을 표현하지 않는 SQLite 영구 북마크(`HA_MapBookmark`, 배치 상한 `30곳`)는 `31곳` 이상 절삭 없이 거부하고 지하 층 지점을 지상으로 오저장하지 않도록 명확한 안내와 함께 거부합니다.
- **[P0-3. 보스런(`set_preset`) 및 인게임 지도 노드 설정 트랜잭션 동기화] (`native_engine/crates/pa-db/src/{store.rs,logistics_extra.rs}`, `native_engine/crates/pa-app/src/{http_api.rs,overlay_runtime.rs}`, `web_ui/{api.js,item_locations_ui.js,views/quests_map_view.js}`)**:
  - `POST /api/maps/ingame-nodes`에 멱등 `set_preset: {"key": "bosses", "active": true|false}`(`toggle_preset` 동시 지정 거부)와 `set_setting_checked` SQLite 쓰기 검증을 적용해 쓰기 실패(`PRAGMA query_only=ON` 등) 시 HTTP `500` 반환 및 revision·상태 무변경을 보장합니다(`Alt+G` 실패 시에도 허위 성공 토스트 차단).
  - 웹의 세 보스런 진입점(`#btn-toggle-boss-run`, `[data-dg-layer="boss_spawn"]`, `[data-ig-preset="bosses"]`)을 단일 확인 함수(`applyConfirmedBossRunState`)로 통합하고 `_bossLayerManualOff` 상태 가림과 `web_ui/api.js`의 깨진 200 JSON 빈 객체 반환을 제거해, HTTP `500`·`200+ok:false`·손상 JSON(단 1회 `GET` 재확인)·타임아웃 시 허위 성공 안내 `0건`을 검증했습니다.
- **[P1-4~6 & P2-7. 의뢰 재료명 `ID_*` 노출 `0건`, `1366×768` 지도 가시성, 매입가 출처 분리, 지하 타일 재시도 배너, 오프라인 사용설명서 & API/마이그레이션 보강]**:
  - **의뢰 재료명 (`web_ui/i18n.js`, `web_ui/views/quests_map_view.js`, `pa-app/src/http_api.rs`)**: 공백 전용 문자열을 빈 값으로 처리하는 `localizedItemName`을 재사용하고 `HA_CanonicalDictionary` `1,680`건 4개국어(`KO/EN/ZH-CN/JA`) 및 한글 음절 경계 RegExp를 결합해 전체 의뢰 펼침 상태에서 `ID_*` 노출 `0건`을 확인했습니다.
  - **소형 창 지도 접근성 (`web_ui/views/quests_map_view.js`, `web_ui/styles.css`)**: 사용자 미선택 상태에서 뷰포트 높이 `≤850px` 또는 지도 패널 폭 `<680px`일 때 `#map-controls-fold`를 자동 접고 소형 창 상단 여백을 정돈해 `1366×768` 스크롤 `0` 초기 지도 가시 높이를 **`0px → 442.22 CSS px`**(기준 `≥240px`)로 확보하면서 `1920×1080` 기본 펼침 가시 높이와 사용자 수동 접기 선택을 그대로 유지했습니다.
  - **매입가 출처·지하 타일·첫 사용 안내·성능 (`pa-db/src/store.rs`, `pa-app/src/main.rs`, `web_ui/{app.js,views/stash_view.js,views/quests_map_view.js}`, `build_tools/build_native_exe.py`)**: `기록 매입가`와 `평판 기준 예상가`(`80%~120%` 주기 변동 참고폭)를 API·목록·상세 서랍에서 분리 표시하고(`ID_Med_Ampoule_Rare` 피로 `I→IV→V→I` `623→716→748→623동` 유지), 지하 던전 타일 로드 실패 시 지도 패널 내 원인 안내 및 `[↻ 타일 다시 불러오기]` 배너를 제공하며, `사용설명서.txt`에 `F4/Shift+F4` 창고 스캔이 선택 기능(`Live Bag First`)임을 명시하고, `/api/items`의 품목별 반복 언어 SQLite 조회 180회를 단일 조회로 호이스팅(P95 `18.72ms → 6.98ms`) 및 기동 시 저장된 `overlay.compass_filter_mode.v1` 복원을 보강했습니다.

## v4.8.28-native (배포 직전 전 계층 전수조사 · 병목 최적화 · 상단 나침반 HUD 탈출핀(`◇↗ ###M`) 삼각측량 정밀화 & 1-Euro 민감도/히스테리시스 보정 · 기능 간 오버레이 상태 충돌(불능) 해소 · 퀘스트 체인 DAG/핀 누락/리셋 수정 · 샤토 5인 상인 평판[`I~V단계`, `+0%~+20%` & `80%~120%` 주기 변동폭] 실시간 매입가 연동 · 4개국어 전 화면 동기화) — 2026-12-30

- **[1. 상단 나침반 HUD 탈출핀(`◇↗ ###M`) 수학식 정밀화 & 민감도·떨림 근본 개선 (눈속임 없는 물리·신호처리 보정)] (`native_engine/crates/pa-capture/src/dxgi.rs`, `native_engine/crates/pa-vision/src/compass.rs`, `native_engine/crates/pa-db/src/store.rs`, `native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - **DXGI 1폴링 지연 제거 & 물리적 `580px` 헤어라인 시야각 일치**: `DxgiRoiCapturer` 슬롯 조회 순서를 `[last_written, prev_1, prev_2]`로 교정해 불필요한 `33ms` 파이프라인 지연을 제거하고, HUD 창 가로폭을 실제 인게임 나침반 헤어라인 폭(`hud_w = (580 * s_factor) & !3`, `CANON_PX_PER_DEG = 2.7718` → 약 `±104.6°`)에 정확히 맞춰 마커가 화면 중앙 공중에서 가장자리 화살표(`◀/▶`)로 순간이동하던 이질감을 제거하고 합성 표면 면적을 `42%~57%` 절감했습니다.
  - **이방성(`(cw/4096, ch/4096)`) 탈출구 극좌표·축척·방위 보정 & 미확인 맵 자동 식별**: 여백 크롭 지도 비율을 `compute_bearing_and_meters_with_aspect`와 `BeaconPolarNavigator`에 반영해 남북/동서 거리 왜곡을 없애고, 캐럿(`^`) 탐색 폭 축소(`±3*s_factor` + EMA 잠금)·폰트/베이스라인 히스테리시스·비콘 가림 방위 감쇠·3단계 통합 포물선 피크 보간을 적용했으며, 나침반이 비활성인 순간에도 `1200ms` 저빈도 무평면 비콘 추적과 2비콘 미확인 원정 맵 자동 식별(`try_identify_unconfirmed_raid_map`)을 유지합니다.
  - **3표본 방향 일관성($c_k$) 기반 1-Euro 방위 필터 & 슈미트 히스테리시스**: 정지 중 미세 픽셀 노이즈(`≤0.28°`, 교번 $c_k < 0.25$)는 완전히 고정하면서 의도적인 저속 조준과 급회전($c_k \to 1.0$)은 지연 없이 즉시 따라붙는 `CompassHeadingOneEuroFilter`와 마커별 `CompassMarkerVisualState`(`260ms` 위치 보정 스무딩, `±0.82px` 위치 데드밴드, 정렬/시선/엣지/병합 슈미트 히스테리시스, `1m/5m/10m` 거리 양자화, 퀘스트당 나침반 최대 2핀 제한, 신규 기본 `all_split` 2단 분리)를 적용했습니다.
- **[2. 기능 간 상태 충돌(`불능 상태`) 전수 해소 & 울트라와이드/듀얼모니터 보강] (`native_engine/crates/pa-app/src/overlay_runtime.rs`, `native_engine/crates/pa-vision/src/{map_detect.rs,ops.rs}`, `web_ui/{app.js,settings_drawer.js}`)**:
  - 수동 `]` 지도 오버레이가 인게임 지도를 닫은 뒤에도 화면에 남던 문제를 해결(`map_miss_streak >= 3`, 3D 커서 소거, `Tab`/`I`/`F4`/`F5`/`[` 전환 시 자동 종료)하고, 호버 툴팁에 가려진 빈 가방 슬롯이 사용 칸수로 합산되어 가방 `100%` 포화 Focus Mode가 오발동하던 버그(`confirmed_occupied` / `confirmed_empty` / `occluded` 3분할)를 수정했습니다.
  - `F6` 숨김 토글 시 4개국어 상태 토스트 표시 및 숨김 상태에서 `F4`/`F5`/`[`/`]` 입력 시 안내 토스트·`Alt+/` 홀드 단축키 바가 정상 표시되도록 개선했고, `[` 미인식 화면 `14초` 입력 잠금 해제, 플레이어 위치 TTL `45분`(`2700초`) 확장, `21:9`/`32:9` 울트라와이드 자동 지도/추적기 높이 기준 탐색, 보조 모니터 브라우저 클릭 시(`<10%` 겹침) 주 모니터 패시브 오버레이 깜빡임 방지 + 백그라운드 `FullSlot` `1500ms` 절전 스캔, 웹 개발자 모드 해제 시 `hud_diag_mode` `"full"` 자동 복원을 적용했습니다.
- **[3. 퀘스트 체인 DAG · 핀 표시 누락 · 단건 리셋 버그 & 데이터 정규화 수정] (`games/hunger/data/{quest_chains.json,starter_items.json,map_guides.json}`, `native_engine/crates/pa-vision/src/quest_scan.rs`, `native_engine/crates/pa-db/src/{store.rs,logistics_extra.rs}`, `native_engine/crates/pa-app/src/{http_api.rs,overlay_runtime.rs}`)**:
  - 순수 Rust `NativeStore` 기동 시 `HA_QuestChain`(48종)·`HA_QuestPrerequisite`(47간선)을 자체 시드하고 `F5` 스캔·수동 상태 변경 시 엄격 선행 스토리 퀘스트를 자동 완료 처리하며, 웹에서 개별 퀘스트 1건(`quest_keys: [qk]`)을 초기화할 때 진행 중인 일일 퀘스트 전체가 리셋되던 버그를 수정했습니다.
  - 한/영 이중 태그 품목의 요구량 중복 합산(`1+1=2`)을 정규화 키 중복 제거로 차단하고, 수량 충족(`satisfied` / `ready_to_turn_in`) 상태에서도 반납·상호작용 전까지 지도·나침반 핀이 사라지지 않도록 유지했으며, 인게임 `M` 지도는 활성 퀘스트 핀만 표시해 혼잡을 제거하고, 분리되어 있던 5개 퀘스트 ID 통합·`조직과 혈액`/`피부 아래` 충돌 분리·`추모의 증표` 맵 교정·`아직 살아있다(Still Alive)` 핀 추가(`203곳`)를 완료했습니다.
- **[4. 샤토 5인 상인 평판(`I~V단계`, `+0%~+20%` & `80%~120%` 주기 변동폭) 실시간 매입가 엔진] (`games/hunger/game_spec.json`, `core/game_spec.py`, `native_engine/crates/pa-db/src/{game_pack.rs,store.rs,ai_copilot.rs}`, `native_engine/crates/pa-app/src/http_api.rs`, `web_ui/{api.js,app.js,views/stash_view.js}`)**:
  - `AGENTS.md` 게임 비종속성 원칙(`.rs` 내 게임 고유 문자열 `0건`)을 준수하여 `games/hunger/game_spec.json`에 샤토 상인 5인(`엘루아즈`·`루이`·`피로`·`레이노`·`스위트 씨`, 4개국어 명칭·역할·전문 분류)과 평판 5단계(`I ×1.00`, `II ×1.05`, `III ×1.10`, `IV ×1.15`, `V ×1.20`) 및 주기 변동폭(`80%~120%`)을 선언적으로 정의했습니다.
  - 웹 `2번 탭: 창고 & 루팅` 상단 평판 바 또는 아이템 상세 서랍에서 상인별 평판 등급과 기준 상인(`자동 최고가` / 개별 상인)을 바꾸면 인게임 호버 카드·가방 포화 교체(`swap_verdict`)·귀환 정산·창고 정리 계산기·아이템 상세 5인 상인 매입가 표(`expected` + `80%~120%` 범위)·AI 코파일럿·개인 데이터 백업/복원에 즉시 반영됩니다(`창고 미러 보드` `[✔ 창고 DB 반영]` 핸들러 오타 수정 포함).
- **[5. DB · HTTP · 비전 · WebView2 핫패스 최적화 & 4개국어(`KO/EN/ZH-CN/JA`) 완전 동기화] (`native_engine/crates/pa-db/src/store.rs`, `native_engine/crates/pa-compositor/src/canvas.rs`, `native_engine/crates/pa-vision/src/{ocr.rs,ops.rs}`, `native_engine/crates/pa-app/src/http_api.rs`, `web_ui/{i18n.js,app.js,views/quests_map_view.js,item_locations_ui.js}`)**:
  - `CatalogItem` 퀘스트/검색어 사전 파싱 + `AtomicBool` 스키마 가드 + `(profile_epoch, data_version, mutation_count, total_changes)` 키 기반 `Arc<EvalSharedContext>` / `Arc<HashMap<String, ItemEvaluation>>` 캐시로 `5,001`품목 페이징 지연을 `<15ms`로 단축하고, 4-워커 무잠금 정적 자산 서빙 & `try_lock` `/api/health` 스냅샷(종료 시 전 워커 즉시 합류 보장), `0`-할당 `GlyphMaskCache` 50% LRU 퇴거, 스레드 로컬 WinRT `OcrEngine` & 창 정규식 캐시, 백그라운드 포커스 이탈 시 WebView2 DOM 리빌드 스로틀링(`12s`) 및 단일 CSS 변수 `--map-pin-scale` + `requestAnimationFrame` `O(1)` 지도 드래그/줌을 적용했습니다.
  - 인게임 `M` 지도 범례·노드 순환·핑 추가/삭제/`F6` 토스트와 웹 전 탭·서랍·모달·동적 수량 접미사(`N종/건/칸/곳/줄/회/개/초/포인트`)의 4개국어 번역을 완비했습니다.

## v4.8.27-native (3개 원정 지도·지하 6층 9,100+개 전체 맵핀 픽셀 단위 전수조사 및 `0.00px` 크롭 정밀 보정: 양대 사이트 `4096×4096`↔내장 지도 서브픽셀 정합 · 자크의 별채 북부 음수 좌표 `z=4` 타일 8장 & 지하 핀 32곳/채집 14곳 복원 · 구덩이 야외 분화구↔지하 갱도 층 분리 · 탈출구 38곳 `0.001m` 정밀 보정 · 퀘스트 핀 202곳 다단계 누락 보강 및 `>2m` 오차 `0건` · 웹 지도 `object-fit: cover` 좌우 잘림 제거 · 기존 DB 스폰 좌표 무손실 자동 갱신) — 2026-12-30

- **[1. 기준 지도 이미지↔양대 사이트(`4096×4096`) 서브픽셀 2D NCC 정합 및 남단 `15~22m`·웹 좌우 `±15m` 좌표 밀림 근본 해결] (`tools/{sync_dungeon_maps.py,sync_companion_item_locations.py,audit_and_fix_map_guides.py}`, `web_ui/{styles.css,views/quests_map_view.js}`, `native_engine/crates/pa-db/src/metaforge_native.rs`)**:
  - HUNGER Companion·MetaForge의 원본 `4096×4096`(`1024×1024 × 4`) 정사각 캔버스와 우리 툴의 여백 제거 기준 지도(`사를라 농장 1021×995` · `자크 다리 1020×1006` · `어두운 숲 1023×999`)를 89개 패치 2D NCC로 정밀 정합(`최대 잔차 0.00px`)하여 정확한 정수 크롭 변환식(`sarlat_farm: [12, 16, 4084, 3980]`, `jacques_bridge: [8, 0, 4080, 4024]`, `sombre_forest: [4, 8, 4092, 3996]`)을 도출했습니다.
  - 기존 단순 `/ 4096.0` 나눗셈으로 지도 하단부(지하 납골당·창백한 채석장·남부 절벽 등)에서 발생하던 **`15~22m` 상향 오차**와, 웹 대시보드 `.map-canvas-img { object-fit: cover }` + `1:1` 고정 박스로 지도 좌우 가장자리에서 발생하던 **`±15m` 수평 오차** 및 `z=4` 지하 타일 어긋남(`18.2px`)을 모두 `0.00px`로 일치시켰습니다.
- **[2. 자크의 별채(`jacques-folly-main`) 북부 음수 좌표(`y ∈ [-310, 0)`) `z=4` 타일 8장 및 북부 지하실 핀 32곳·채집 14곳 완전 복원 + 어두운 숲 `구덩이` 야외 분화구 층 분리] (`games/hunger/data/{dungeon_maps.json,item_locations.json}`, `web_ui/views/quests_map_view.js`, `native_engine/crates/pa-db/src/{logistics_extra.rs,store.rs}`)**:
  - 지도 상단 경계(`y = 0`) 북쪽으로 뻗어 있는 자크의 별채 지하 북부 구역의 음수 타일 **`4/4_-2.webp ~ 4/7_-1.webp`(8장, 총 20장)**을 복원하고, 기존 `max(0.0, ny)` 클램핑 때문에 상단 경계선에 일렬로 눌려 있던 **`혈액 상자(전설 금고)`·`혈액실 열쇠`·`제국 무기고`·`제국 갑옷고`·`아이언 리디머`·북부 지하 보스 4곳 등 32개 전술 핀**과 누락됐던 **북부 지하 채집 노드 14곳**을 실제 북부 지하실 방 위치로 정확히 복원했습니다(웹 던전 확대·드래그 팬·인게임 `M` 지도 노드·임시/영구 북마크·최단 동선 계산기 전 구간 음수 `ny` 지원).
  - 어두운 숲 `구덩이(The Pit)`에서 HUNGER Companion `dungeon_level="camp"`(`Z > +1750`, 야외 상부 분화구 캠프) 핀들이 지하 `구덩이 상층(the-pit-upper)` 터널 핀으로 섞이던 문제를 시각 합성 검수로 발견해 지상(`surface`)과 지하 상·하층 터널을 `z=4` 실타일 기준으로 100% 정확히 분리했습니다.
- **[3. 비행선 탈출구 38곳(`최대 오차 0.001m`) · 퀘스트 핀 202곳 전수 교차검증 및 누락 다단계/다지점 목표 보강] (`tools/audit_and_fix_map_guides.py`, `games/hunger/data/map_guides.json`)**:
  - 상단 나침반 탈출구(`◇↗ ###M`) 삼각측량의 기준점이 되는 3개 맵 **38곳 비행선 탈출구(`extraction_points`)** 전체를 UE5 `BP_RaidExtractionPoint_Dirigible_C` 크롭 보정 좌표로 갱신(`기존 12~20m 오차 → 최대 오차 0.001m`)했습니다.
  - 전체 퀘스트 핀을 HUNGER Companion `objective` 액터 및 MetaForge `hg-quest` 핀과 1:1 전수 대조해 어긋나 있던 퀘스트 핀(`기이한 목걸이` 여관 내부 · `전사자를 향한 부름` 뿔피리 성벽 · `전선 지도 제작` 요새 전술 지도 책상 · `달콤한 실베트` 2단계 제재소 장부 · `약간의 달콤함` 북부 양봉통 · `옛 시대의 보존물` 남단 발견 지점 등)을 모두 실제 액터 위치로 스냅하고, 빠져 있던 다단계·다지점 퀘스트 핀(**`자각몽` 사를라 납골당 표본 및 자크의 별채 6개 표본 방별 개별 핀 · `생존의 흔적`(벨퐁텐) · `전령을 먹어라` 1·2단계 · `선명한 시야` 동굴 입구 · `잠든 눈 제분소` 2차 단서 시신 · `베푸는 이를 위한 선물` 붉은 리본 별채 · `숨겨진 저장고` 소총/탄약 은닉처 포함 전 지점 · `샤코 모자` 구덩이 내부 에티엔 · `은신처` 협곡 전 후보지 · `협곡 소탕` 협곡 5개 출현 지점 · `잿더미 속의 잉크` 3개 맵 두 번째 건물 · `버섯 사냥` & `벽에 적힌 이름들` 지역별 실좌표**)을 보강해 총 **202곳**(`사이트 목표 대비 >2.0m 오차 0건`, 빈 숲 중간값 평균 핀 `0건`)으로 완성했습니다.
- **[4. 채집·컨테이너·열쇠·보스·루즈 스폰 `7,730곳` 보정 & 기존 사용자 DB 무손실 자동 마이그레이션] (`games/hunger/data/item_locations.json`, `native_engine/crates/pa-db/src/logistics_extra.rs`)**:
  - `item_locations.json`의 전체 **7,730개** 스폰 좌표를 `crop_4096_v1` 기준으로 보정하고 지하 채집·컨테이너 **711곳**에 정확한 지하 `floor_id`를 부여했으며, 기존 사용자 `hunger.sqlite3` 기동 시 개인화 테이블 6종(`창고/가방/금고 재고`·`퀘스트 진행도`·`북마크`·`프로필`·`체크리스트`·`설정`)은 **100% 보존**한 채 단일 `SAVEPOINT` 트랜잭션(`~6ms`)으로 마스터 스폰 좌표만 최신 보정본으로 자동 갱신합니다.

## v4.8.26-native (HUNGER Companion ∪ MetaForge 전술 지도 핀 1,187곳 전면 통합: 탈출구 38곳 · 시작 스폰 50곳 · 지상/지하 전체 잠금문 78곳 & 열쇠 금고/무기고 161곳 · 바닥 고정 도안/전설무기/성유물함 루즈 스폰 341곳[명명 품목 76종 아이템 위치 검색 직결] · 위험 함정 180곳 · 파괴 지름길 136곳 · 컴패니언 미표기 MetaForge 전용 모닥불/사다리/추출자 은닉처/루즈 스폰 + 인게임 `M` 지도 `Alt+G` 10종 전술 순환) — 2026-12-30

- **[1. 우리 툴에 빠져 있던 지도 핀 + HUNGER Companion에 없는 MetaForge 전용 핀 합집합(`1,187곳`) 시드 통합] (`tools/sync_dungeon_maps.py`, `games/hunger/data/{dungeon_maps.json,item_locations.json}`)**:
  - HUNGER Companion과 MetaForge 3개 원정 지도 데이터를 교차 공간 정렬(`z=4` 지하 던전 타일 층 일치 · 중복 `0건`)해 오프라인 내장 전술 핀을 기존 던전 위주에서 지상·지하 전 층 **1,187곳**으로 대폭 확장했습니다(지도 가독성 보호를 위해 잡몹 `ai-spawn` 및 소음 함정 810곳은 기본 제외 유지):
    - **탈출구 비행선 (`extraction`, 38곳: 사를라 11 · 자크 14 · 어두운 숲 13)** 및 **레이드 시작 스폰 (`player_spawn`, 50곳: 18 · 16 · 16)**: 온라인 MetaForge 동기화 없이도 즉시 오프라인 표시 및 한글 비행선 지명 완비.
    - **지상·지하 전체 잠금문 (`locked_door` 72곳 + 던전 입구 `entrance` 6곳×2층 = 총 78곳)** 및 **열쇠 필요 금고·무기고·장부 책상 (`locked_chest` 158곳 + 전설 금고 `vault` 3곳 = 161곳)**: 실제 열쇠가 필요한 잠금 상자만 엄격 분리해 `금 열쇠`·`은 열쇠`·`청동 열쇠`·`슈발리에 마차고 지하실 열쇠` 등 요구 열쇠를 정확히 표기합니다.
    - **월드 바닥 고정 전리품·도안 루즈 스폰 (`loose_loot`, 341곳 — 컴패니언 미표기 MetaForge 전용 19곳 포함)**: `예거`·`츠바이헨더`·`볼칸`·`봉인된 금 성유물함`·요리/직업 제작 도안·외형 도안 등 **명명된 76종 품목(84개 소스 · 99개 월드 좌표)**을 `item_locations.json`(`source_kind: "loose"`)에 연결하고 기존 사용자 DB(`hunger.sqlite3`)에도 무파괴 자동 보강하여 아이템 검색 시 월드 바닥 스폰 위치가 바로 표시됩니다.
    - **위험 함정 (`trap`, 180곳: 폭발·출혈·폭발출혈·독가스)**, **지상·지하 파괴 가능 지름길 (`breakable`, 136곳: 다리·벽·우물 덮개·예배당/목조 창문)**, 그리고 **HUNGER Companion에 없는 MetaForge 전용 핀**(`타오르는 모닥불` `station` 6곳 · 어두운 숲 지상 `사다리` · 3개 맵 `추출자의 은닉처 Extractor's Cache` 퀘스트 지점 · 던전 고가 상자 `dungeon_loot` 89곳 · `Pierrot's Holm`/`Vautrin's Orchard`/`Corbelle's Copse` 지명)을 빠짐없이 통합했습니다.
- **[2. 인게임 `M` 지도 `Alt+G` 10종 전술 프리셋 확장 & 탈출구/함정 식별 마커] (`native_engine/crates/pa-db/src/logistics_extra.rs`, `native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - 인게임 `M` 지도에서 **`Alt + G`**로 `부족 재료 → 보스 스폰 → 탈출구·스폰 → 열쇠·잠금·금고 → 바닥 도안·전리품 → 위험 함정 → 약초·향신료 → 광석·채광 → 섬유·화약·기계 → 파괴 지름길·모닥불 → 숨김` 10종 전술 레이어를 즉시 순환하며, 탈출구(에메랄드+백색 코어 이중 마커)·함정(로즈 경고 코어 마커)·명명 도안/장비(황금 우선 표기)를 한눈에 구분하고 `휠클릭`/`Alt+T`로 60fps 상단 나침반 HUD에 바로 스냅할 수 있습니다.
- **[3. 웹 대시보드 지상·지하 15종 전술 마커 칩 & 4개국어 번역 동기화] (`web_ui/views/quests_map_view.js`, `web_ui/item_locations_ui.js`, `web_ui/i18n.js`)**:
  - `3번 탭: 퀘스트 & 지도`의 `🏰 층·전술 마커` 바가 지상(`Surface`)과 지하 던전 모든 층에서 해당 층에 존재하는 15종 핀 개수를 정확히 집계해 1클릭 토글로 제공하며(`Minimal by Default` 기본 숨김 유지), 인게임 `M` 지도 프리셋 칩과 양방향 실시간 연동 및 4개국어(`ko`/`en`/`zh`/`ja`) 번역을 완료했습니다.

## v4.8.25-native (HUNGER Companion 보스런 스폰 위치 61곳 & 보스 전리품 획득처 통합: 지상·다층 지하 던전 전 층 보스 마커 · 인게임 `M` 지도 `Alt+G` 보스 스폰 순환 & 60fps 나침반 핑 스냅 · 웹 `💀 보스런` 1클릭 양방향 동기화 및 현재 층 보스런 최단 동선 일괄 담기) — 2026-12-30

- **[1. HUNGER Companion 최신 지도·도감(`EA 1.0 52423`) 기반 3개 맵 61곳 보스 스폰 & 보스 전리품 5종 시드 통합] (`tools/sync_dungeon_maps.py`, `games/hunger/data/{dungeon_maps.json,item_locations.json}`, `native_engine/crates/pa-db/src/logistics_extra.rs`)**:
  - HUNGER Companion `/api/maps/{1,2,3}/points` 및 `/ko/bestiary` 공식 데이터를 정밀 교차 대조하고 `z=4` 고해상도 지하 던전 타일과 정렬해 3개 원정 지도 전체 **61곳 보스 스폰 위치**(사를라 농장 23곳[지상 14 · 지하 납골당 상층 1 · 중층 8], 자크 다리 19곳[지상 14 · 자크의 망상 5], 어두운 숲 19곳[지상 13 · 구덩이 상층 4 · 하층 2])와 지점별 보스 출현 확률(`야수 49% · 침흘리개 49% · 정예 역청피부/창백한 귀부인 2%`)을 `dungeon_maps.json`(`kind: "boss_spawn"`)에 통합했습니다(일반 잡몹 `ai-spawn`은 지도 시인성 보호를 위해 계속 제외).
  - 보스 전리품 5종(`야수의 발`, `침흘리개의 턱`, `역청피부의 발`, `창백한 귀부인의 눈`, `야수의 대퇴골 - 곤봉`)의 드롭 확률과 61곳 출현 지점을 `item_locations.json`에 추가하고, 기존 사용자 DB(`hunger.sqlite3`)에서도 개인화 테이블 6종 무손실 상태로 자동 보충(`cur_bs == 0` 비파괴 Upsert)되도록 구현했습니다.
- **[2. 인게임 `M` 지도 `Alt+G` 보스 스폰 순환 & 지상/지하 구분 이중 링 마커] (`native_engine/crates/pa-db/src/logistics_extra.rs`, `native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - 인게임 `M` 지도가 열린 상태에서 **`Alt + G`**를 누르면 `부족 재료 → 보스 스폰 → 약초·향신료 → 광석·채광 → 섬유·화약·기계 → 열쇠·금고 → 숨김` 순으로 즉시 전환됩니다.
  - 지상 보스(`#FF5A6E` 크림슨 + 금색 코어 이중 다이아몬드)와 지하 던전 보스(`#E879F9` 마젠타-바이올렛 + 금색 코어)를 색상으로 즉시 구분하고, 마우스 호버 시 출현 확률·주요 드롭 카드를 띄우며 **`휠클릭` / `Alt+T`**로 60fps 상단 나침반 경유지(`◈1 보스·...`)에 바로 스냅할 수 있습니다.
- **[3. 웹 대시보드 `💀 보스런` 1클릭 양방향 토글 · 다층 지하 던전 보스 마커 · 보스런 최단 동선 일괄 담기] (`web_ui/views/quests_map_view.js`, `web_ui/item_locations_ui.js`, `web_ui/i18n.js`)**:
  - `3번 탭: 퀘스트 & 지도` 상단에 **`[💀 보스런]`** 1클릭 토글 버튼을 추가해 웹 지도(지상 + 지하 던전 모든 층)와 인게임 `M` 지도(`bosses` 프리셋)를 동시에 켜고 끌 수 있습니다.
  - 보스런 활성 시 **`[🧭 현재 층 보스 N곳 동선 담기]`** 버튼으로 현재 층의 보스 출현 지점을 한 번에 다중 선택 바구니에 담아 TSP 최단 보스런 루트를 계산하고 60fps 상단 나침반 HUD로 즉시 전송할 수 있습니다.

## v4.8.24-native (3단 동화 계산법(`100동 = 1실`, `100실 = 1금`) 전면 적용 및 금·실·동 단위별 고유 색상 렌더링: 선언적 `GameSpec.currency.tiers` · 인게임 호버 카드 2패스 외곽선 보존 다중 색상 `draw_spans_outlined` · 웹 대시보드 전 탭/서랍/정산/통계/설정 미리보기/AI 코파일럿 4개국어 색상 동기화) — 2026-12-30

- **[1. 선언적 3단 화폐 환산(`100동 = 1실`, `100실 = 1금`) 및 4개국어·타 게임 비종속 스키마] (`games/hunger/game_spec.json`, `native_engine/crates/pa-db/src/{game_pack.rs,lib.rs,ai_copilot.rs}`, `core/{game_spec.py,currency.py,api_service.py}`)**:
  - `AGENTS.md` 게임 비종속성 수칙에 따라 `native_engine/` 내부에 HUNGER 화폐 계산을 하드코딩하지 않고 `GameSpec.currency`(`tiered_display: true`, `tiers`)에 선언적으로 정의했습니다(`1금 = 10,000동` · `1실 = 100동` · `1동 = 1동`, `ko`: `금/실/동` · `en`: `g/s/c` · `zh`: `金/银/铜` · `ja`: `金/銀/銅`; `tiered_display: false`인 타르코프 `650,000₽` 및 전술 FPS `10,000 Cr`은 단일 단위 포맷 100% 보존).
  - `0` → `0동`, `85` → `85동`, `100` → `1실`, `120` → `1실 20동`, `1250` → `12실 50동`, `10000` → `1금`, `10005` → `1금 5동`, `12345` → `1금 23실 45동`, 음수/손익 증감 `-250` → `-2실 50동` / `+1실 20동`으로 간결하게 환산하며, AI 전술 코파일럿(`Ctrl+K`)에서도 `18실`, `1금 50실`, `2,600동` 자연어 입력을 모두 동화 기준 정수로 자동 파싱합니다.
- **[2. 인게임 호버 오버레이 금·실·동 단위별 고유 색상 렌더링] (`native_engine/crates/pa-compositor/src/canvas.rs`, `native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - `GlyphMaskCache::draw_spans_outlined()`에 2패스 렌더링(1패스 전 구간 `1px` 어두운 외곽선 통합 합성 → 2패스 단위별 전경색 합성)을 도입해 인접 스팬 간 외곽선 침범 없이 금화(`#FFD24D`)·은화(`#DCE6F2`)·동화(`#E08B58`)를 각각의 실제 동전 금속 색상으로 선명하게 렌더링합니다.
  - 미니멀·스마트 1~2줄 칩(`line1` 단가·고가·교체 차액, `line2` 가방 교체/합치기 이득), `Alt` 상세 4~5줄 카드(단가·칸당 스택 가치·가방 교체 줄) 전체에 적용했으며, 영문/한글/한자 경계 검사로 `0 slots`, `100ms`, `MP5s`, `제1실습실`, `1금고`, `1金庫` 같은 비화폐 문자열 오매칭을 원천 차단했습니다.
- **[3. 웹 대시보드 전 탭·상세 서랍·설정 미리보기 색상 화폐 포맷 동기화] (`web_ui/{i18n.js,styles.css,app.js,settings_drawer.js,ai_command_modal.js}`, `web_ui/views/stash_view.js`)**:
  - `/api/health`의 `game.currency` 메타데이터를 기반으로 XSS 이스케이프가 보장된 `colorizeCurrencyHtml` / `formatCurrencyAmountHtml`을 구현해 창고 미러 보드 호버 바, 품목 카탈로그 단가·상인 최고가·칸당 가치, 안전 정리 계산기, 귀환 정산(예상 수익·가방 총 가치·사망 손실·금고 보존), 출격 손익 통계, 아이템 상세 서랍(상인 매입가 기록 실시간 환산 미리보기 포함), 설정 화면(프리셋 미리보기 카드 3종 & 고가 판단 기준 실시간 환산 표시), AI 코파일럿 실행 미리보기에 모두 금·실·동 고유 색상을 적용했습니다.

## v4.8.23-native (상단 HUD `render_only` 프레임 드랍 해결 패치: Zero-D3D11/Zero-DComp `GdiSpritePoolLayer` 무업로드 `BeginDeferWindowPos` 합성 기본 전환 · `DXGI BeforeNextAcquire` Hold 기본 승격 · 무배경 전용 `PA_OverlayWindowCls` & `dcomp_layered` `LWA_ALPHA` 초기화 보강 · `MsgWaitForMultipleObjectsEx` 즉시 응답 & 3D 진단 모드 2D 스캔 동결) — 2026-12-29

- **[1. `render_only` 프레임 드랍 원인 해소 — Zero-D3D11 / Zero-DirectComposition Win32 `GdiSpritePoolLayer` 기본(`auto`) 전환] (`native_engine/crates/pa-compositor/src/{lib.rs,dcomp.rs}`)**:
  - `v4.8.22` 실기 3종 분리 시험(`capture_only` DXGI Hold 무드랍 vs `render_only` `dcomp_sprite` 강한 프레임 드랍) 및 60초 CapFrameX(`on-hud.json` 정지 구간 `14.34 FPS`, GPU 부하 `97.6% / 169W`) 교차 분석 결과, `HAGS: Disabled` 환경에서 98% GPU 부하 DX12 게임 위에 별도 하드웨어 `ID3D11Device` + `IDCompositionDevice` 시각 트리(`IDCompositionTarget` + `WS_EX_NOREDIRECTIONBITMAP`)가 표시될 때 DWM 프레임 전달이 정체되는 현상을 확인했습니다.
  - 이에 따라 `CompositorBackendMode::Auto`(`gdi_layered` 기본)가 합성 스레드에서 `ID3D11Device`와 `IDCompositionDevice`를 **단 한 개도 생성하지 않고(`dcomp = None`)**, 활성 나침반 마커별로 소형 `WS_EX_LAYERED | WS_EX_TRANSPARENT` + `WDA_NONE(0)` 표면(`GdiSpritePoolLayer`, 최대 12슬롯 지연 생성 + 초과 자동 병합)에 고유 비트맵을 최초 1회만 `UpdateLayeredWindow`로 업로드한 뒤 60 FPS 카메라 회전 중에는 단일 `BeginDeferWindowPos` / `EndDeferWindowPos` 배치 이동(`0 byte` 비트맵 재업로드, 시야 재진입 웜 히트 시에도 `0` 재업로드)만 수행하도록 재설계했습니다.
  - 또한 레거시 `"STATIC"` GDI 컨트롤 클래스를 제거하고 전용 무배경 클래스 **`PA_OverlayWindowCls`**(`hbrBackground = NULL`, `WM_ERASEBKGND => 1`, `WM_NCHITTEST => HTTRANSPARENT`)를 전 백엔드에 공통 적용했으며, 개발자 프로파일러에서 1-HWND 타이트 창(`gdi_single`), 알파 초기화(`SetLayeredWindowAttributes(LWA_ALPHA)`)를 보강한 `dcomp_layered`, 순수 MPO `dcomp_d3d11`을 1클릭 임시 오버라이드로 즉시 A/B 비교할 수 있도록 유지했습니다.
- **[2. `DXGI BeforeNextAcquire` (`dxgi_duplication_hold`) 캡처 기본값 승격] (`native_engine/crates/pa-capture/src/dxgi.rs`, `native_engine/crates/pa-app/src/http_api.rs`, `web_ui/settings_drawer.js`)**:
  - 실기 `capture_only` 시험에서 체감 프레임 드랍이 없었고(`p50 162µs / p99 741µs`) 즉시 반환(`dxgi_duplication`)에서 관찰된 초반 스파이크까지 제거된 Microsoft 권장 지연 반환(`DxgiReleasePolicy::BeforeNextAcquire`)을 `auto` 기본 캡처 정책으로 승격했습니다(즉시 반환 `dxgi_duplication`은 명시적 A/B 옵션으로 유지).
- **[3. 교차 프로세스 메시지 무지연 응답(`MsgWaitForMultipleObjectsEx`) & 3D 진단 중 2D 전체 스캔 동결] (`native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - 오버레이 합성 스레드(`pa-phase-c-present`)의 고정 `thread::sleep`을 `MsgWaitForMultipleObjectsEx(..., QS_ALLINPUT, MWMO_INPUTAVAILABLE)` + 즉시 `PeekMessageW` 드레인으로 교체해 외부 프로세스의 동기 Win32 메시지(`QS_SENDMESSAGE`)가 `15.6ms` 타이머 슬립에 묶이지 않고 마이크로초 단위로 즉시 처리되도록 보강했습니다.
  - 3D HUD 분리 진단 모드(`capture_only` · `detect_only` · `compass_only` · `render_static` · `render_only`) 활성 중 브라우저 알트탭(`cursor_vis == true`) 시 2D 인벤토리 `FullSlot`/`Hover` 스캔을 자동 동결해 진단 세션의 `full_screen_captures` 오염을 차단했습니다.

## v4.8.22-native (인게임 `M` 지도 채집·자원 노드 오버레이 & 연속 채집 장소 등록: `Alt+G` 인게임 프리셋 순환 · 웹 아이템 검색 양방향 자동 동기화 · 확대 시 격자 충돌 없는 라벨 노출 · 호버 상세 카드 & 휠클릭 60fps 나침반 핑 스냅 · `Alt+Shift+B` 및 웹 `❖ 채집 장소 찍기` 연속 등록) — 2026-12-29

- **[1. 인게임 `M` 지도 채집·자원·열쇠 노드 오버레이 & `Alt+G` 단일 화면 순환] (`native_engine/crates/pa-db/src/{logistics_extra.rs,store.rs}`, `native_engine/crates/pa-app/src/{overlay_runtime.rs,http_api.rs}`)**:
  - `Minimal by Default` 및 `Single-Screen First` 원칙에 맞춰 평상시에는 혼잡 없이 숨겨 두었다가 사용자가 선택한 품목이나 프리셋 노드만 인게임 `M` 지도(`map_pins` 타이트 BBox 레이어, 3D 전투 중 오버헤드 `0%`)에 투영하는 `map.ingame_nodes.v1` 엔진 및 `GET/POST /api/maps/ingame-nodes` API를 추가했습니다.
  - 인게임 `M` 지도가 열린 상태에서 **`Alt + G`**를 누르면 알트탭 없이 `선택 아이템 노드(있을 때) → 부족 재료(진행 퀘스트 Q!·직업 직·외형 스·개인 목표) → 약초·향신료 채집 → 광석·채광 노드 → 섬유·화약·기계 채집 → 열쇠·던전 입구·금고 → 숨김`을 즉시 순환합니다.
  - `1.0×` 전체 지도에서는 `4px` 마름모(`❖`)·원형 마커만 깔끔하게 표시해 텍스트 겹침을 원천 차단하고, `1.42×` 이상 확대하거나 소수(`<= 18곳`) 선택 시 `58×18px` 셀 충돌 방지 격자로 짧은 품목명을 선명하게 노출하며, 노드 위에 마우스를 올리면 `map_hover` 상세 카드(`[채집 노드] 금광석 · 채집 확정`)를 띄우고 **`휠클릭` / `Alt+T`** 입력 시 해당 노드의 정확한 좌표와 이름으로 60fps 상단 나침반 경유지(`◈1 금광석`)를 즉시 스냅합니다.
- **[2. 내가 발견한 채집 장소 직접 추가 (`❖ 채집 · 자원` 영구 북마크 & 웹 연속 찍기) + 웹 아이템 검색 실시간 연동] (`web_ui/{api.js,app.js,item_locations_ui.js,views/quests_map_view.js}`)**:
  - `HA_MapBookmark`에 청록 마름모 **`❖ 채집 · 자원`(`gathering`, `#2DD4BF`)** 카테고리를 신설해 인게임 `M` 지도 위에서 **`Alt + Shift + B`**로 커서 위치에 영구 채집 장소를 바로 찍고 `Delete` / `Alt + X`로 삭제할 수 있습니다.
  - 웹 대시보드 `3번 탭: 퀘스트 & 지도` 상단에 **`[❖ 채집 장소 찍기]`** 버튼과 **`연속 찍기 유지`** 체크박스(채집 모드 기본 활성)를 추가해 채집물 이름(예: `라벤더 군락`, `금광석 바위`)을 한 번 입력한 뒤 지도를 여러 번 클릭해 연속으로 등록할 수 있으며, 1클릭 인게임 프리셋 칩(`🎯 부족 재료` · `🌿 약초·향신료` · `⛏ 광석·채광` · `🧵 섬유·화약·기계` · `🔑 열쇠·입구·금고`)과 개별 검색 품목(`+ 라벤더` 등)이 인게임 `M` 지도와 실시간 양방향 동기화됩니다.

## v4.8.21-native (`PlayAssistant-4.8.20-HUD` & `HUD_4.8.21.md` 전수 구현: `capture_only` 비전/DB `0건` 완전 격리 · 세대(`generation`) 태그·DXGI 링 슬롯 격리 & RAII 토큰 가드 · `MonotonicDeltaCounter` 초기화 기준선 · 링 슬롯 원본 복사 시각 기반 E2E 지연 · 인메모리 임시 백엔드 오버라이드 · `top_hud_off` · 무할당 `AVX2+FMA` 나침반 검출 · `record_hud.py`/`analyze.py`/`score_pairs.py`) — 2026-12-29

- **[0. `HUD_4.8.21.md` 정밀 감사 추가 보완 (오염 차단 · 세대 격리 · 기준선 초기화 · 진정한 슬롯 나이 E2E · 인메모리 임시 백엔드 오버라이드)]**:
  - **`capture_only` 완전 격리 (`VisionEvent::CompassCaptureOnly`)**: `capture_only` 모드에서 `VisionEvent::CompassHeading`으로 흐르던 방위 추정(`estimate_heading`), 세션 공백 검사(`check_session_gap_and_map`), 실시간 가방 정리, SQLite `store` 잠금을 원천 차단해 순수 화면 캡처 비용과 통계만 집계하고 즉시 종료하도록 분리했습니다.
  - **진단 세대(`generation`) 격리 & RAII `CompassBusyTokenGuard` (`pa-capture/src/dxgi.rs`, `pa-app/src/{overlay_runtime.rs,http_api.rs}`)**: 모드·임시 백엔드/주기·비콘/보정 스위치·`reset_counters` 변경 시마다 `generation`을 증가시켜 이전 세대의 지연 결과(`compass_stale_gen_discards`)와 DXGI 스테이징 링 슬롯(`invalidate_stale_generation`)을 즉시 폐기하고, `AtomicU64` 토큰 기반 `CompassBusyTokenGuard`(`compare_exchange`)로 조기 종료/오류 시에도 플래그 고착이나 신세대 작업 플래그 침범이 발생하지 않도록 보장했습니다.
  - **개발 비교 모드 고정 주기(`33ms` poll / `16ms` display) & `top_hud_off` 추가**: `capture_only`·`detect_only`·`compass_only`·`render_static`·`render_only`에서 `steady_heading_streak -> 66ms` 주기 이완을 비활성화해 모든 단계 비교가 동일한 호출 빈도로 수행되게 했고, 앱과 2D 기능은 켠 채 상단 나침반만 끄는 `top_hud_off`(`off3` 동등 조건)를 추가했습니다(`detect_only`에서는 DB 위치 기록 `0건`·HUD 제출 `0건` 보장).
  - **`MonotonicDeltaCounter` 기준선 초기화 (`pa-compositor/src/lib.rs`, `pa-app/src/overlay_runtime.rs`)**: `reset_counters: true` 또는 모드 전환 시 레이어(`uploads`, `moves`, `commits`) 및 DXGI(`access_lost`)의 현재 누적값을 기준선으로 잡아 이후 증분(`0, 1, 2...`)만 보고하고, 레이어 재생성으로 원시 카운터가 `0`으로 리셋될 때도 언더플로 없이 단조 합산되도록 수정했습니다.
  - **DXGI 스테이징 링 슬롯 원본 복사 시각(`frame_copied_at`) 기반 슬롯 나이 & E2E 지연 (`pa-capture/src/dxgi.rs`, `pa-app/src/overlay_runtime.rs`)**: `DxgiSlotMeta { generation, frame_seq, copied_at }`로 이전 폴링 슬롯(`prev_1`/`prev_2`) 재사용 여부(`compass_prev_slot_reuses`)와 슬롯 체류 시간(`slot_age_us`, `compass_slot_age_p99_us`), 워커 큐 대기(`queue_wait`), 그리고 **실제 복사 시각(`frame_origin_at`)부터 합성 제출 완료까지**의 종단 지연(`e2e_capture_to_submit`)을 분리 계측합니다.
  - **사용자 DB 무변경 인메모리 임시 백엔드 오버라이드 & 공식 분석 도구 3종 (`pa-app/src/http_api.rs`, `web_ui/settings_drawer.js`, `tools/{record_hud.py,analyze.py,score_pairs.py}`)**: SQLite `HA_AppSetting`을 수정하지 않고 메모리에서만 캡처·합성 백엔드 및 주기를 임시 전환/복원(`[↩ 복원]`)할 수 있는 UI·API를 연결하고, CapFrameX 3쌍 판정 도구 `tools/score_pairs.py`, 구간 분석기 `tools/analyze.py`, 읽기 전용 텔레메트리 샘플러 `tools/record_hud.py`를 통합했습니다.
  - **프레임당 힙 할당 `0회` `CompassDetectorScratch` & 런타임 `AVX2 + FMA` 벡터화 (`pa-vision/src/compass.rs`)**: 프레임마다 18회 발생하던 `Vec` 힙 할당을 `CompassDetectorScratch` 재사용 버퍼로 제거하고, 16-레인 글리프 내적 및 `23×22` 비콘 템플릿 내적에 런타임 `AVX2 + FMA` 벡터화와 코사인 6차 다항식 근사를 적용했습니다.

- **[1. 화면 복제 경로 하위 단계 분리 & Microsoft 권장 지연 `ReleaseFrame`] (`native_engine/crates/pa-capture/src/{dxgi.rs,lib.rs}`, `native_engine/crates/pa-app/src/{overlay_runtime.rs,http_api.rs}`)**:
  - `DxgiRoiCapturer`에 `DxgiReleasePolicy::BeforeNextAcquire`(`dxgi_duplication_hold`)를 추가해 `CopySubresourceRegion` 직후 `ID3D11Texture2D` 참조만 즉시 해제하고 복제 프레임 잠금은 다음 `AcquireNextFrame` 직전까지 유지(유휴 `<=200ms`·모드 전환·오류·`reset()`·`Drop` 시 즉시 `ReleaseFrame()` 보장)하여 33~66ms 대기 구간 동안 OS의 매 프레임 바탕화면 복사 비용을 줄일 수 있는 시험군을 마련했습니다.
  - 기존 즉시 반환(`dxgi_duplication`), 획득·반환 단독(`dxgi_acquire_only`), GPU 복사 단독(`dxgi_copy_no_map`), 바탕화면 GDI(`gdi_bitblt`), 게임 창 클라이언트 DC(`gdi_window_dc`)를 분리해 병목 지점을 즉시 특정할 수 있게 했습니다.
- **[2. 합성 경로 및 정적/이동 표시 분리] (`native_engine/crates/pa-compositor/src/{dcomp.rs,lib.rs}`, `native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - `DCompSpriteLayer` 및 `DCompLayer`의 `DComposition::Commit()` 횟수(`compass_dcomp_commits`)를 `uploads`·`moves`와 독립 집계하고, `dcomp_d3d11`(`WS_EX_LAYERED` 제외)·`dcomp_layered`(`WS_EX_LAYERED` 포함 커널 클릭통과)·`gdi_layered` 백엔드를 런타임 전환 가능하도록 확장했습니다.
  - 회전 표시(`render_only`, `24°/s`) 외에 고정 방위에서 실제 다중 마커 스프라이트 평면만 유지하는 정적 표시(`render_static`, 초기 업로드 후 `0 Commit`) 진단 모드를 추가했습니다.
- **[3. `detect_only` 진단 모드 및 비콘·극좌표 보정 독립 토글 + 적분영상/무분기 SIMD 최적화] (`native_engine/crates/pa-vision/src/compass.rs`, `native_engine/crates/pa-app/src/{http_api.rs,overlay_runtime.rs}`, `web_ui/settings_drawer.js`)**:
  - 동일 폴링 주기에서 캡처·방위 판독만 수행하고 HUD 표시를 완전 차단하는 `detect_only` 모드를 추가하고, `capture_only`/`detect_only`에서도 `compass_visible=false` 및 폴링·백엔드 상태가 매 틱 정확히 갱신되도록 수정했습니다.
  - 탈출구 비콘(`◇↗+###M`) 판독(`beacon_detect_enabled`)과 극좌표 위치·축척 자동보정(`polar_calibration_enabled`)을 독립적으로 켜고 끌 수 있게 하고, 비콘 탐색에 `f64` 적분영상 `O(1)` 에너지 사전 게이트와 글리프 상관 루프의 무분기 SIMD 벡터화를 적용했습니다.
- **[4. 렌더·제출 중복 집계 제거 & 단조 `job_seq` 기반 단계별 `P50/P95/P99`·E2E 계측] (`native_engine/crates/pa-app/src/overlay_runtime.rs`, `tools/record_hud_diag.py`)**:
  - 스프라이트 캐시 미스 클로저의 CPU 래스터라이징 시간을 `submit_us`에서 차감해 `render_us`와 `submit_us`의 중복 집계를 완전 제거했습니다.
  - 캡처 작업마다 단조 `job_seq`와 `captured_at` 시각을 부여해 `capture`·`detect`·`e2e_capture_to_submit`을 작업당 1회씩만 집계(60Hz 보간 제출에서 이전 캡처 비용 재합산 제거)하고, 5개 단계별 `samples / last / p50 / p95 / p99 / max (µs)`를 메모리에 기록하며 기존 `record_hud.py` 호환 기록 도구 `tools/record_hud_diag.py`를 추가했습니다.
- **[5. 상단 나침반 자체 추종 지연 단축] (`native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - 각도 변화량에 따른 속도 적응형 보간 이득(`k = 26 → 66`)을 적용해 정지 중 미세 떨림 억제력을 유지하면서 카메라 회전 시 90% 계단 응답 시간을 이론상 `~89ms`에서 `~35ms` 수준으로 단축했습니다.

## v4.8.20-native (`v4.8.18` 독립 코드 리뷰 후속 안정화: `[P0]` 안전 주머니 신뢰도·수량 OCR 불확실성 종단 관리 · `[P1]` 개인 목표·잠금 보유 보호↔외부 추가 획득 우선순위 분리 · `[P1]` 레거시 창고 DB 보수적 신뢰도 판정 및 복원 — `T26`~`T32` 수정 전 실패/수정 후 통과 및 `T01`~`T25` 재검증) — 2026-12-29

- **[P0] 안전 주머니(`Safe Pocket`) 창고 동급 신뢰도 관리 및 수량 OCR 불확실성 보존 (`native_engine/crates/pa-db/src/{recommend.rs,store.rs,lib.rs}`, `native_engine/crates/pa-app/src/overlay_runtime.rs`, `docs/validation/v4.8.20/README.md`)**:
  - 실시간 안전 주머니 데이터가 없을 때(`live_safe_pocket == None`) 기존 DB 안전 주머니 기록을 무조건 `TrustedRecentSync`로 처리하던 `store.rs` 평가 경로를 수정해, 안전 주머니에도 `safe_pocket.{item_sync_seq,updated_at,source}.p<pid>.v1` 기반 `compute_item_safe_pocket_confidence()`를 적용하고, 특히 레이드(`RaidLiveBagFirst`) 중 실시간 안전 주머니 인식이 실패한 경우에는 DB 안전 주머니 기록을 항상 `StaleSyncRecord`(참고값 보존·확정 수량 `0`)로 강등했습니다.
  - `LiveSafePocketObservation`을 도입해 실시간 안전 주머니의 **확정 수량 `0`(`empty_confirmed()` → `LiveRecognized`, `Some(0)`)**과 **실시간 인식 실패(`ItemUnidentified` / `None`)** 및 **스택 수량 OCR 불확실(`QuantityUncertain`)**을 분리 보존하고, 과거 안전 주머니 기록이나 불확실한 수량이 현재 퀘스트 획득 추천(`Q!`)을 지우거나 가방 내 필수 아이템의 처분 보호를 해제하지 못하도록 차단했습니다(`T26`, `T31`).
- **[P1] 개인 목표(`personal_target`) 및 개인 잠금(`locked`)의 보유 보호와 추가 획득 우선순위 완전 분리 (`native_engine/crates/pa-db/src/recommend.rs`, `native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - `ItemEvaluation.personal_target_missing`을 분리하고 `priority_rank_for_swap()`이 오직 **목표 미달(`personal_target_missing > 0`)일 때만** 추가 획득 우선순위(`80`)를 부여하도록 수정했습니다.
  - 목표 미달(`4/5`, `T27`) 시에는 보유분 보호 + 외부 부족분 획득 추천(`CornerAcquire` `◤+`, `locked` 병행 시에도 `+1개 부족` 표시)을 제공하고, 목표 충족(`5/5`, `T28`) 및 단순 개인 잠금(`T32`) 시에는 기존 보유분만 100% 보호(`CornerLock`)한 채 외부 저가 동일 품목이 가방 내 고가 품목을 밀어내지 않도록(`drop_pass`) 분리했으며, 목표 초과(`6/5`, `T29`) 시에는 목표 `5개` 보호를 유지하고 실제 초과 잉여 `1개`만 처분 허용합니다.
- **[P1] 동기화 신뢰 근거가 없는 이전 버전 창고 DB 판정 보완 (`native_engine/crates/pa-db/src/{store.rs,logistics_extra.rs}`)**:
  - `compute_item_stash_confidence()`가 동기화 시각(`last_sync_at`), 명시적 신뢰 출처(`is_trusted_explicit_sync_source`), 동기화 시퀀스(`item_seq > 0`)가 없는 기존 레거시 DB 기록을 자동으로 `TrustedRecentSync`로 분류하지 않고 `StaleSyncRecord`로 분류하도록 보완했습니다(기존 DB 수량은 삭제하지 않고 `reference_stash_qty`로 보존하며, `F4`/`Shift+F4` `commit_stash_sync` 등 명시적 동기화 시 `TrustedRecentSync`로 즉시 정상 복원 — `T30`).

## v4.8.19-native (초기 창·게임 선택 허브·설치 마법사 여유 크기 확장[하단 잘림 영구 제거] & 퀵 셋업 한글패치 자동 감지 선택 파일명·전체 경로·ZIP 내부 엔트리 상시 표시 및 1클릭 후보/파일 전환) — 2026-12-29

- **[UX-1] 초기 실행 창 · 게임 선택 허브 · 단일 파일 설치 마법사 여유 크기 확장 및 하단 버튼 잘림 해결 (`native_engine/crates/pa-app/src/main.rs`, `web_ui/styles.css`, `core/launch_hub_tk.py`, `build_tools/installer_bootstrap.cs`)**:
  - 네이티브 WebView2 초기 창을 고정 `1280×860`에서 모니터 해상도·DPI 배율 및 Windows 작업표시줄 여백(`76px` 확보)을 반영한 `1380×920`(소형/고배율 화면 자동 안전 클램핑, 최소 `960×620`)으로 확장했습니다.
  - 웹 게임 선택 및 안티치트 안전 고지 허브(`.hub-dialog`)를 `940px` 너비 · `min(880px, calc(100vh - 32px))` 높이로 넓히고 `.hub-header`/`.hub-footer`에 `flex-shrink: 0`과 `.hub-body`에 `flex: 1 1 auto; min-height: 0`을 적용해 하단 `[동의 후 HUNGER 시작]` 버튼이 어떤 배율에서도 밀려 잘리지 않도록 고정했습니다.
  - 데스크톱 Tkinter 사전 실행 게임 선택 허브(`core/launch_hub_tk.py`)의 창 크기를 `760×585 → 880×700`(화면 높이 안전 클램핑)으로 넓히고, 하단 `footer`(`side="bottom"`)를 `body`(`expand=True`)보다 먼저 패킹해 고배율 폰트에서 하단 버튼 줄이 압축·절단되던 원인을 제거했습니다.
  - 단일 파일 설치 마법사(`SetupWizardForm` in `build_tools/installer_bootstrap.cs`) 기본 캔버스를 `588×544 → 660×624`로 확장하고 DPI 비례 폰트 보정(`MakeFont`), 체크박스 행간(`31px`, 높이 `28px`), 하단 `[설치 및 실행]` 버튼 크기(`180×42`, 하단 여백 `32px`)를 넉넉하게 확보했습니다(`csc.exe --self-test` `100%~200%` 및 `1366×768` 경계 검증 통과).
- **[UX-2] 퀵 셋업(`QUICK SETUP`) 한글패치 자동 감지 성공·실패 및 실제 선택된 파일·경로 투명 표시 & 1클릭 파일 변경 (`native_engine/crates/pa-db/src/{locres_native.rs,store.rs,logistics_extra.rs}`, `native_engine/crates/pa-app/src/http_api.rs`, `core/{onboarding.py,api_platform_mixin.py,api_service.py}`, `web_ui/{app.js,i18n.js,views/briefing_view.js}`)**:
  - 신규 설치 DB에서 Rust 백엔드가 `onboarding.dismissed.v1` 기본값을 `"1"`(숨김)로 반환하던 불일치를 `"0"`(표시)으로 바로잡고(기존 사용자 DB는 `"1"` 유지), 퀵 셋업을 닫은 뒤에도 출격 브리핑 상단 `[⚙ 초기 설정 · 한패 확인]` 버튼으로 언제든 다시 열어 확인할 수 있도록 했습니다.
  - 자동 감지(`onboarding_auto_import`) 및 파일 가져오기(`onboarding_upload`) 시 실제 선택된 전체 파일 경로(`loc_selected_path`), 파일명(`loc_selected_name`), ZIP 내부 `Game.locres` 엔트리(`loc_selected_entry`), 번역판 종류(`한영 병기`/`한글 전용`), 매칭·갱신 요약(`loc_last_summary`)을 SQLite에 영구 기록하고 `/api/onboarding/*` 및 `/api/settings/overlay`로 즉시 노출합니다(`원본 기본명 초기화` 시 해당 메타데이터도 함께 초기화).
  - 퀵 셋업 1단계 카드에서 미연결 상태의 고정 `✓` 문구를 제거해 실제 상태(`미연결 · 기본 내장명 908종` / `✓ 연결됨 · 한영 병기` / `! 자동 감지 확인 필요`)를 정직하게 표시하고, 카드 내부 상태 박스에 **선택된 파일명 · 전체 경로 · ZIP 내부 적용본 · 매칭 결과(또는 실패 사유)**를 상시 보여주며, 잘못된 파일이 선택됐을 때 감지된 후보 파일 드롭다운(`[이 파일로 변경]`), 번역판 선택(`자동`/`한영 병기`/`한글 전용`), `[다른 파일 직접 선택 (.zip/.locres)]`으로 즉시 교체할 수 있습니다(`69/69` Rust 릴리스 + `16/16` Python/C#/온보딩 통과).

## v4.8.18-native (안정성 개선 및 `Live Bag First` 재고 판단 체계 확립: 창고 미스캔 무의존 6단계 실시간 가방 우선 판단 · 이벤트 기반 `StockConfidence` 6상태 & 4종 불확실성 독립 안전 처리 · 정지 커서/비동기 도착 역전/세션 경계 실시간 무효화 · 단일·복수·부분 스택 합치기 정밀 용량 계산 · Focus Mode `0ms` 잔상 제거 & 정지 화면 `1.8s` 실격자 재검증 · 동일 슬롯 `full_slot` 재업로드 `0 B` 억제 & 3계층 성능 지표 분리) — 2026-12-29

- **[원칙 명문화] `Live Bag First` 및 관리 부담 제로 원칙 제정 (`AGENTS.md`, `docs/validation/v4.8.18/README.md`)**:
  - `"사용자가 프로그램을 관리하기 위해 게임을 하는 상황을 절대 만들지 않는다."`는 핵심 모토와 창고 스캔 무의존 완결성(`Live Bag First`: `① 실시간 가방 → ② 신뢰 가능한 안전 주머니 → ③ 진행 퀘스트·목표 → ④ 신뢰 가능한 최신 창고 → ⑤ 과거 참고 창고 기록 → ⑥ 경제성`), 강제 스캔 알림·상시 신뢰도 HUD 금지 원칙을 `AGENTS.md`에 정식 규칙으로 추가했습니다.
- **[P0-1] `Live Bag First` 재고 판단 체계 & 이벤트 기반 `StockConfidence` (`pa-db/src/{recommend.rs,store.rs,logistics_extra.rs,cosmetics_prof.rs}`, `pa-app/src/overlay_runtime.rs`)**:
  - 재고 신뢰도를 `LiveRecognized`, `TrustedRecentSync`, `StaleSyncRecord`, `Unscanned`(`None != Some(0)`), `ItemUnidentified`, `QuantityUncertain` 6상태로 분리하고, 단순 시간 경과가 아닌 레이드 세션 전환·퀘스트 완료/제출·외형 제작·창고 동기화 시퀀스(`stash.event_clock` / `stale_floor` / `HA_raids`) 기반으로 최신 창고와 과거 기록을 구분했습니다.
  - 실시간 가방 스냅샷이 존재할 때 과거 DB `bag`을 완전 대체(중복 합산 `0`, 실시간 `safe_pocket` 격자 분리 합산)하며, 창고 미스캔 또는 과거 창고 기록 때문에 퀘스트 획득 추천(`Q!` `◤+`)이 `Q?`로 강등되거나 가방 내 필수 아이템의 보호가 해제되는 결함을 제거했습니다(부분 창고 스캔 시 미관측 품목 기존 수량 보존, 과거 참고 창고 수량·시각은 `Alt` 홀드 상세 카드에서만 표시).
- **[P0-2] 4종 불확실성 독립 안전 처리 (`pa-vision/src/grid.rs`, `pa-db/src/{recommend.rs,store.rs}`)**:
  - ① 창고 미스캔/과거 기록(실시간 가방 기준 정상 추천 유지), ② 가방 일부 슬롯 식별 실패(`?`/가림 — 해당 슬롯만 처분 후보에서 제외하고 타 슬롯 추천 지속), ③ 스택 수량 판독 불확실(`read_slot_quantity_with_uncertainty`가 우하단 미판독 배지를 확정 `1개`로 오인하지 않고 처분 보류 및 가짜 순이익 `+₩delta` 계산 차단), ④ 퀘스트 요구 수량 자체 미상(`parse_quest_tag_entry` + `HA_QuestObjective` 대조로 가짜 `+1` 부족 수량 미표시·중요성 및 처분 차단 유지)을 각각 분리했습니다.
  - 가방 내 모든 슬롯이 보호 대상이거나 안전 처분 후보가 없을 때 고가 외부 아이템 호버 시 `"패스(가방 아이템이 더 유리)"`로 오안내하던 분기를 `no_safe_swap`(`! 보류 · 교체 가능한 아이템 없음`)으로 바로잡았습니다.
- **[P0-3 / P1-2] 정지 커서 실시간 무효화 · 비동기 역전 폐기 · 정지 화면 `1.8s` 재검증 · Focus Mode `0ms` 해제 (`pa-app/src/overlay_runtime.rs`)**:
  - `LiveInventoryOverlayCoordinator`(`bag_revision`, `session_gen`, `job_seq`)를 도입해 마우스가 정지한 상태에서도 슬롯 구성·수량·위치·가방 `100% → 빈칸`·잠금/보호·퀘스트·목표·프로필(`profile_epoch`)·인벤토리 종료/재진입·`F6` 전환 시 `active_hover`와 `swap_focus`를 추가 캡처/OCR 없이 즉시 재평가·무효화하고 순서가 역전된 지연 비동기 이벤트를 폐기합니다.
  - 정지 화면에서 `!thumb_changed`로 `4초` 후 실시간 가방 캐시가 만료되던 버그를 `1.8s` 주기 실제 격자 재검증 + 경량 하트비트로 해결했고(미검증 데이터 무조건 승격 금지), 마우스 이동 시 이전 `swap_focus`를 `0ms` 즉시 제거하며 외부 상자에서 가방 내부 슬롯으로 `<260ms` 내 이동 시 Focus Mode가 남던 고착 현상을 수정했습니다.
- **[P1-1 / P1-3] 스택 합치기 정밀 용량 계산 · 동일 슬롯 재업로드 `0 B` 억제 · 3계층 지표 분리 (`pa-db/src/recommend.rs`, `pa-app/src/overlay_runtime.rs`, `docs/validation/v4.8.18/README.md`)**:
  - `max_stack`·현재 스택·획득 수량·동일 `item_id` 복수 부분 스택·전체 잔여 용량·빈 슬롯 수를 모두 반영해 전량 수용 가능한 최적 스택 우선 추천(`[9/10, 5/10] + 3 → 슬롯 1`), 복수 스택 분배 수용(`[9/10, 7/10] + 4`), 부분 합치기 공간 부족(`9/10 + 3 → 1개 합치기 가능 / 2개 공간 부족`, 수용 가능한 `1개` 기준 가치만 산출)을 구현했습니다.
  - 동일 슬롯 마커와 `tip_rect` 재인식 시 `last_full_draw_sig = 0` 초기화를 제거해 불필요한 `full_slot` 재업로드(`0 B`)를 차단하고 `/api/diagnostics/hud` 텔레메트리(`full_slot_skipped_identical`, `hover_card_renders`, `full_screen_captures`, `ocr_invocations`, `focus_mode_entries`/`exits`)를 추가했으며, 이론적 버퍼 비율(`-99.74%`)·자동화 벤치마크 측정값·실게임 미측정 항목을 문서에 엄격히 분리했습니다(`68/68` Rust 릴리스 + `12/12` Python/C#/Node 통과).

## v4.8.17-native (Minimal UX & Context-Aware Overlay Update: 10대 UX·엔진 원칙 명문화 · 행동 중심 좌상단 코너 슬롯 마커 & 타이트 BBox `-99.74%` GPU 업로드 최적화 · 가방 포화 `100%` 1:1 교체 Focus Mode · 1~2줄 초소형 호버 카드[FHD `28px`/`46px`] & `Alt` 홀드 상세 확장 · 단축키 HUD/토스트 분리 · 나침반 우선 목표 집중 & `[일일] [일일]` 중복 제거 · 저채도 중세 디자인 토큰 `UiThemeSpec` · `Minimal`/`Smart`/`Detailed` 3프리셋 & 기존 사용자 DB 100% 보존) — 2026-12-29

- **[원칙 정립] 핵심 모토 및 10대 UX·엔진 원칙 명문화 (`AGENTS.md`, `docs/v4.8.17_MINIMAL_UX_PLAN.md`, `docs/validation/v4.8.17/README.md`)**:
  - `"쉽고, 가볍고, 직관적으로."` / `"100가지 정보를 분석하더라도 사용자에게는 지금 필요한 한 가지 판단만 보여준다."` 핵심 모토와 10대 정식 개발 원칙(`Single-Screen First`, `Minimal by Default`, `Context-Aware UI`, `Decision First`, `Progressive Disclosure`, `Game-Native Design`, `Silent by Default`, `Performance First`, `Fail-Safe`, `No Combat Assistance`)을 `AGENTS.md` 최상단 규칙으로 제정했습니다. 기존 비전·캡처·추천·나침반·DB 계산 기능은 단 하나도 삭제하지 않고 표현 계층만 정밀 개편했습니다.
- **[P0-1 / P1] 상황 인식 행동 중심 코너 슬롯 마커 & `full_slot` 타이트 BBox GPU 업로드 `-99.74%` 최적화 (`pa-compositor/src/canvas.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - 기본 4면 사각형 슬롯 테두리와 다중 분류 배지를 제거하고, 좌상단 코너 표식 3종(`CornerAcquire` `◤+` `#91C99B` 획득 필요 · `CornerVerify` `◤!` `#D7B16C` 수량 확인 필요 · `CornerLock` 벡터 자물쇠 `#B8B0A0` 보호 대상)으로 단순화했습니다. 일반(`neutral`), 충족 완료(`quest_ready`), 미래 퀘스트(`future_quest`), 고가(`valuable`), 미추적 직업/외형 재료는 기본 슬롯 테두리를 그리지 않고 호버 시 표시하여 게임 원본 희귀도 테두리·우상단 배지·우하단 수량·하단 내구도 바와 중첩이 `0px`입니다.
  - `full_slot` 렌더링 시그니처를 마우스 호버 위치와 완전 분리해 호버 이동 시 전체 화면 재업로드(`0 byte`)를 제거하고, 실제 그려지는 코너 마커들의 타이트 합집합 영역(`compute_tight_marks_bbox`)만 업로드하도록 최적화했습니다(FHD 마커 4개 · 호버 10회 이동 시 누적 업로드 `91.24 MB → 0.24 MB`, `-99.74%`).
- **[P0-2] 가방 포화(`100%`) Focus Mode & `quest_ready` 가방 스택 잔여 수량 보호 (`pa-db/src/recommend.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - 실시간 가방이 가득 찬 상태(`used >= capacity`)에서 외부 아이템(상자·시체·상점·창고)에 마우스를 올리면 배경 `full_slot` 마커를 `SW_HIDE`(`0 byte` 업로드)로 일시 숨기고, 획득 대상 슬롯 1개(`hover_border`)와 교체 후보 가방 슬롯 최대 1개(`swap_focus`, 코퍼 오렌지 `#D99559` + `⇄` 아이콘)만 강조합니다(`260ms` 안티 플리커 유예 창 적용).
  - 문자열 파싱 없이 구조화된 `LiveBagSlotInput.slot_index` → `FullBagSwapVerdict.replace_slot_index` / `merge_slot_index`로 동일 아이템 다중 스택(`×5` vs `×2`) 중 정확한 최저가 슬롯을 식별하며, 가방 보유분 덕에 `quest_ready`가 된 필수 스택을 버려 퀘스트 요구량이 무너지는 일이 없도록 슬롯별 잔여 수량 검사(`eff_total - slot_qty >= protected_qty`)를 추가했습니다.
- **[P0-3] 1~2줄 초소형 호버 카드(FHD `28px` / `46px`) & `Alt` 홀드 점진적 상세 확장 (`pa-db/src/recommend.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - `let _ = cfg.compact_verdict;` 미작동 코드를 수정하고 호버 스킨(배경 톤)과 정보 밀도(`hover_density`)를 분리했습니다. 기본 호버 카드는 게임 툴팁에 이미 있는 아이템명 중복을 생략하고 가격·보유/부족량·행동 결론만 1줄(FHD `28px`)~최대 2줄(FHD `46px`)로 게임 툴팁 옆에 경계 침범 없이 밀착 배치합니다.
  - 기본 **`Alt` 키**(설정에서 `Shift`/`Ctrl`/`V`/`끔` 변경 가능)를 누르고 있는 동안에만 추가 캡처나 OCR `0회`로 즉시 기존 4~5줄 전체 분석 카드(퀘스트명·창고/가방/금고·직업/외형·상인·교체 상세 근거)를 펼칩니다.
- **[P0-4] 좌상단 상시 단축키 배너 기본 숨김 & 독립 `toast_hud` 알림 레이어 분리 (`pa-app/src/overlay_runtime.rs`)**:
  - 프로그램명·캐릭터명/레벨·상시 단축키 목록을 기본 숨김으로 전환하고(최초 설치 `10초` 1회 안내 + `Alt+/` 또는 `F1` 홀드 시 표시), 결과/경고 알림을 독립 `toast_hud` 레이어로 분리해 단축키 안내 OFF 상태에서도 오류·독점 전체화면 경고·한글패치 변경 알림과 간결한 완료 토스트(`1.8초`: `✓ 퀘스트 N건 동기화`, `✓ 재고 N종 반영`)가 정상 표시되도록 했습니다(`"스캔 중..."` 및 무변경 자동 재스캔 알림 생략).
- **[P1 / P2] 상단 나침반 미니멀화 · 저채도 중세 디자인 토큰(`UiThemeSpec`) · 3종 프리셋(`Minimal`/`Smart`/`Detailed`) & 웹 미러보드 정리 (`games/hunger/game_spec.json`, `pa-db/src/{game_pack.rs,store.rs}`, `core/api_service.py`, `web_ui/*`)**:
  - 상단 나침반에서 `[일일] [일일]` 중복 접두사를 자동 제거하고, 영구 북마크 기본 숨김(`compass_show_bookmarks = false`), `25m` 히스테리시스 고정 우선 목표 1개 이름·거리 집중 표시, 부차 경유지 다이아몬드 점(`•`) 및 동방향(`<= 5.5°`) `(+N)` 병합을 적용했습니다.
  - 게임 분위기와 조화되는 저채도 다크 양피지 팔레트(`#181713` 배경 · `#E8E2D4` 본문 · `#91C99B` 긍정 · `#D7B16C` 주의 · `#D99559` 교체 후보 · `3px` 모서리 · `GlyphMaskCache::draw_outlined` 1px 외곽선)를 `GameSpec.theme`으로 중앙 집중화했습니다.
  - 신규 설치는 `Smart` 기본값, 기존 사용자 DB는 기존 설정을 **100% 그대로 보존**(`Detailed` 호환 + 대시보드 원클릭 `Smart` 전환 배너)하며, 웹 미러보드의 `"neutral"` 영어 배지·일반 아이템 원색 테두리 제거, 장문 설명문 `? 도움말` 접기, 출격 브리핑 3단계 간편 설정 및 설정 서랍 실시간 프리셋 미리보기를 추가했습니다.

## v4.8.16-native (`v4.8.15` 정밀 감사 P0/P1 전수 해결: 방위·위치·축척 3계층 독립 분리 — 플레이어 이동↔카메라 회전 시차 분리 · 단일 비콘 축척 DB 저장 금지 및 5표본 동시 다중 비콘 축척 보정 · 38개 탈출구 오매칭 `0.00%` 무편향 매처 · `40m+` 급점프 3회 격리 · 우상단 `M-지도확인필요` 4.5초 단발 글자 알림 · 개방 확인 탈출구 우선 추천) — 2026-12-29

- **[P0-1] 플레이어 이동(시차)과 카메라 회전 완전 분리 (`estimate_heading` ↔ `solve_polar_and_scale` in `native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - `v4.8.15`에서 하늘 역광 등으로 방위 글자가 안 보일 때 이전 탈출구 월드 방위각을 고정 자이로처럼 사용해 시선 회전을 역산하고 그 결과를 다시 위치 추정에 넣어, 탈출구 `100m` 앞에서 카메라 회전 없이 동쪽으로 `20m` 횡이동할 때 `+11.31°` 회전으로 오인하던 순환 구조를 제거했습니다.
  - 방위 글자가 직접 관측된 프레임(`cardinal_direct = true`)에서는 비콘 방위각을 시선에 역혼합하지 않고 무한원점 방위 글자를 우선해 이동 시차를 즉시 트랙에 반영하며(프레임당 1:1 이분 매칭으로 중복 트랙 갱신 차단), 방위 글자 미관측 시 단일 비콘 보조는 물리적 최대 보행 시차 한계(`<= 0.60s`, `D >= 75m`, 최대 시차 `<= 2.0°`) 내에서만 허용하고 위치·축척 추정기에는 절대 전달하지 않습니다(중고신뢰 `< 0.52` `±45°/±90°` 양자화 고조파 오인식 기각 및 2개 확정 비콘 동시 관측 시 삼변측량 기반 이동 불변 방위 복원 지원).
- **[P0-2 / P1] 단일 비콘 축척 DB 영구 저장 전면 금지 · 구형 `.v1` 키 자동 정리 · 5표본 동시 다중 비콘 축척 보정기 (`MultiBeaconScaleCalibrator`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`)**:
  - `M` 지도 확인 후 이동 오차가 유입되는 단일 탈출구 축척 계산 및 DB 저장을 전면 제거하고, 기동 시 구형 `map.calibrated_scale.*.v1` 키를 자동 삭제합니다.
  - 오직 동일 프레임(`<= 120ms`) 동시 관측 다중 비콘(`기선 >= 180m`, 개별 `D >= 110m`)에서 최소 `5`회(`>= 2.0s`, 상대 편차 `<= 3.5%`) 수렴한 축척만 `60s` 간격 제한 하에 `map.calibrated_scale_v2.<map_id>`에 기록하며, `POST /api/maps/calibrated-scale/reset`(`DELETE /api/maps/calibrated-scale`) 초기화 API를 추가했습니다.
- **[P0-3 / P1] 38개 탈출구 무편향 매처(`오매칭 0.00%`) · 동시 시점(`<= 0.85s`) 신선 거리(`<= 1.2s`) · `40m+` 점프 3회 격리 · 동일 맵 재진입(`>= 25s`) 세션 초기화 (`overlay_runtime.rs`)**:
  - 미보정 상태에서 초기 축척(`1000m`) 근접 페널티를 제거하고 후보 탐색 시 `s_cand` 자체로 보행 반경을 검증해, 내장 38개 실좌표 전수 테스트(`1,250m` 실축척 가정 · 무-`M` 조건 `2,111`쌍)에서 오매칭을 `83건(1.8%) → 0건(0.00%)`으로 제거했습니다.
  - `8초` 비동기 비콘 조합을 `<= 0.85s` 동시 시점 + `<= 1.2s` 신선 `###M` 전용으로 강화(숫자 미판독 시 과거 거리 재사용 금지)하고, `40m+` 위치 급변 시 즉시 반영 대신 3회(`>= 0.75s`) 일관 재현 격리 검증, 로비 복귀 후 동일 맵 재진입(`>= 25s` 공백) 시 트랙 전면 초기화, 위치 커밋 `~1Hz` 속도 제한을 적용했습니다.
- **[UX / P2] 우상단 `M-지도확인필요` 4.5초 단발 글자 알림 & 개방 확인 탈출구 우선 경로 추천 (`overlay_runtime.rs`, `pa-db/src/logistics_extra.rs`)**:
  - 불확실한 위치 추정치나 상시 상태 배지를 띄우지 않고, 활성 목표가 있으나 위치 확인이 필요한 시점에만 상단 HUD 우측 위에 박스 없는 `M-지도확인필요` 글자 알림만 `4.5초`간 잠깐 표시한 뒤 완전히 숨기며(`SW_HIDE`), 최적 경로 추천(`/api/maps/.../route`)도 현재 판 개방이 확인된 탈출구(`open_confirmed: true`)를 우선 추천하고 미확인 후보와 명확히 구분합니다.

## v4.8.15-native (상단 나침반 HUD 탈출구 표식 `◇↗` · 거리 `###M` · 중앙 캐럿 `^` 기준 360° 자이로 방위 고정 & `M` 지도 미개방 실시간 극좌표 내 위치·맵 축척 자동 보정 — 1·2·`Cunning` 3탈출구 지원 · 무렉 Zero-Upload 100% 유지) — 2026-12-29

- **상단 나침반 HUD 탈출구 표식(`◇↗`)·중앙 캐럿(`^`)·거리(`###M`) 초고속 순수 Rust 검출 및 방위 글자 가림 제거 (`native_engine/crates/pa-vision/src/compass.rs`)**:
  - 추가 캡처 ROI나 WinRT OCR 없이 기존 `303 KB` 상단 나침반 스트립 안에서 `23×22` 중공 마름모+우상단 탈출 화살표(`◇↗`) 템플릿 상관, 4정점 중공 위상 검증, 기준선 단절(`gap`), 하단 `###M`(`1M~2500M`) 다중 계곡 분리 `8×12` 마이크로 숫자 판독기를 결합해 최대 3개(`Cunning` 퍽 포함) 탈출구 표식을 `< 0.12 ms`에 정밀 검출합니다(실게임 `356M` 스크린샷에서 `heading=40.80°`, `caret_x=339.29`, `rel_deg=-55.15°`, `distance_m=356` 즉시 검출 검증).
  - 중앙 `^` 캐럿의 부화소 X 중심(`detect_center_caret_x`)과 실게임 `45°` 간격(`STEP_45_CANON = 62.49`, `2.7773 px/deg`)을 동기화해 중심 오프셋 편향을 제거하고, 방위 투표 직전 검출된 `◇↗` 박스를 `feat_img`에서 마스킹(`de-occlusion`)해 `◇↗`가 `북/동/남/서` 바로 옆이나 위에 겹쳐도 상관 피크가 끌리지 않도록 보강했습니다.
- **비주기 360° 자이로 방위 앵커: 하늘 역광 방위 글자 소실 복원 & `±45°` 고조파 오정렬 기각 (`native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - `45°`마다 반복되는 8방위 글자와 달리 월드 고유 방위각과 고유 거리(`###M`)를 갖는 탈출구 비콘 트랙(`CompassBeaconNavigator::fuse_heading`)을 유지하여, 시선을 밝은 구름/수풀로 기울여 방위 글자가 전부 지워진 프레임에서도 `◇↗` 표식만으로 카메라 방위각을 끊김 없이 복원하고 빠른 마우스 회전 중 `±45°` 이웃 방위 고조파 튐을 차단합니다.
- **`M` 지도 미개방 실시간 극좌표(`VOR/DME`) 내 위치 추적 · 맵별 실제 미터 축척 자동 보정 · 38개 탈출구 시드 내장 (`games/hunger/data/map_guides.json`, `pa-db/src/{store.rs,logistics_extra.rs}`, `pa-app/src/overlay_runtime.rs`)**:
  - 3개 원정 맵의 비전투 탈출 비행선 좌표 38곳(`jacques_bridge` 14 · `sarlat_farm` 11 · `sombre_forest` 13)을 선언적 시드(`extraction_points`)로 내장하고 최적 경로 플래너(`recommended_extract`)에도 연결했습니다.
  - 최소 2회 이상 일치(`±14m`) 검증된 `###M` 거리값만 사용하여, **1개 탈출구 개방(~5분~)** 시 초기 1회 `M` 지도 확인 후 `M`을 다시 열지 않고 이동해도 `(방위각, ###M)` 극좌표 역산으로 실시간 `(nx, ny)` 위치와 모든 핑·북마크·퀘스트 거리를 자동 갱신하며, **2개 이상(또는 `Cunning` 3개) 탈출구 개방** 시 플레이어 위치와 무관한 비콘 간 벡터 $\vec{V}_{12,m}$ 매칭으로 `M` 지도 미개방 삼각측량과 맵별 실제 UE5 미터 축척(`map.calibrated_scale.<map_id>.v1`) 자동 보정을 수행합니다.

## v4.8.14-native (무렉 Zero-Upload 아키텍처 100% 유지 · 상단 나침반 HUD 핑 인식률 대폭 강화: 1.0× 양방향 외곽선 획 `..##..` 분리 + 적분 `2×2−9×9` 고역통과 + 세리프/산세리프 이중 폰트 뱅크 `std20`/`std28` + 역광·구름 기준선 소실 폴백 + `±94°` 광각·포물선 `0.05°` 보간 + `33ms` 각속도 예측·스파이크 방어) — 2026-12-29

- **1.0× 양방향 외곽선 획(`..##..`) 분리 및 적분 `boxFilter(2×2) - boxFilter(9×9)` 고역통과 적용 (`native_engine/crates/pa-vision/src/compass.rs`)**:
  - 기존 Rust 나침반 검출기가 축소된 원시 중성 밝기(`neu`)를 그대로 상관 연산에 넣어 시선이 조금만 위로 기울어 밝은 하늘/구름·지평선 계단 에지·나뭇가지 실루엣이 상단에 들어오면 방위 글자 상관도가 급락하던 근본 원인을 해결했습니다.
  - 축소 전 1.0× 해상도에서 다중 반경(`{d1, d2, d3}`) 양방향 어두운 배경/외곽선 대비(`extract_outlined_stroke_ridge`)를 추출해 균일한 밝은 하늘, 지평선 경계선, 나뭇가지 암부를 모두 `0.0`으로 제거하고, 템플릿과 실시간 스트립 양쪽에 동일한 `O(W*H)` 적분 `2×2 − 9×9` 고역통과 필터를 적용했습니다(전용 백그라운드 스레드 단일 코어 `< 1.0 ms`, GPU 업로드 `0 byte` 그대로 유지).
- **세리프(`Batang` / `Times New Roman` 19·14px) + 산세리프(`Malgun Gothic` 14·11px) 이중 폰트 패킹 및 주방위 `20px` 타이트 정규화(`std20`) (`pa-compositor/src/canvas.rs`, `pa-vision/src/compass.rs`)**:
  - `NativeCanvas::measure_text_font` / `draw_text_font`를 추가해 실게임 기본 세리프 나침반 글꼴과 커스텀 한글패치 산세리프 글꼴을 `[f32; 16]` 패킹 내적 1회로 동시 지원합니다.
  - 1글자 주방위(`북/동/남/서`, `N/E/S/W`)는 중앙 `20px`(`x = 4..24`, `std20`)만 정규화해 인접 눈금·각도 숫자의 상관도 희석을 차단했습니다.
- **중앙 `^` 간격 분리 · 편측 역광 수용 · 전면 백색 하늘 기준선 잠금 폴백 & `±94°` 포물선 `0.05°` 보간 (`pa-vision/src/compass.rs`)**:
  - 가로 기준선 탐색 시 중앙 `^` 캐럿 구간을 제외하고 좌·우 반쪽 중 한쪽만 어두운 배경 위에 보여도 기준선을 유지하며, 전면 백색 구름(`RGB 240+`)으로 반투명 기준선이 완전히 지워져도 직전 잠금 `baseline_y`에서 외곽선 방위 글자 격자(`raw >= 0.22, hits >= 2`)만으로 끊김 없이 방위를 추적합니다.
  - 캡처 폭을 `0.46 W → 0.52 W`(`±86° → ±94°`, 4~5개 방위 동시 투표)로 넓히고 부화소 선형 열 보간 + 3점 포물선 피크 보간을 추가했으며, 언어 잠금 저신뢰(`< 0.24`) 시 즉시 동일 프레임 교차 언어 폴백을 수행합니다.
- **`33ms`(~30Hz) 각속도 예측 추적 · 2프레임 저신뢰 스파이크 방어 · 지도 화살표 소형 회전 내성 (`pa-app/src/overlay_runtime.rs`, `pa-vision/src/map_detect.rs`)**:
  - 정지 시 DXGI `< 15µs` 무복사 스킵과 `SetOffsetX2` 무업로드 합성은 그대로 유지하면서, 카메라 회전 중 폴링 주기를 `60ms/125ms` → `33ms(회전)/66ms(직진)`로 높이고 각속도 선행 예측(`heading_vel_dps`) 및 Stage-1 무편향 3-피크 탐색을 결합해 빠른 마우스 회전 시 `±45°` 고조파 오정렬(`북동 ↔ 남동` 등)을 해소했습니다.
  - 저신뢰(`< 0.30`) 단발 `> 42°` 급점프에 2프레임 확인 가드를 두어 총구 화염/수풀 노이즈 튐을 막고, `M` 지도 빨간 내 위치 화살표 최소 클러스터 임계를 보강했습니다.

## v4.8.13-native (`docs/validation/v4.8.12_IMPROVEMENT_REPORT.md` 도출 P0/P1 전수 구현: 대시보드 전 숫자 입력폼 덮어쓰기 차단 & 성장·직업 API `400` 패리티 · QHD 가로 무기 슬롯 `±1px` 사각지대 및 `score_bank` 색차 역전 해결 · 격자 행/열 공선 합의 스냅 · 밝은 아이콘 창고 내부 셀 복원 · QHD 야외 `field_container` 오인식 차단 · 제거기 잠금 파일 5회 지연 재시도 & 검증 하네스 범용화) — 2026-12-29

- **[P0-1] 대시보드 숫자 입력폼 공란/`0` 덮어쓰기 전수 차단 및 `/api/growth/xp`·`/api/growth/prestige` `400` 경계 검증 (`web_ui/views/{growth_view.js,stash_view.js}`, `web_ui/settings_drawer.js`, `pa-app/src/http_api.rs`, `core/api_service.py`)**:
  - `growth_view.js`의 `#btn-save-xp`(`1..=100` / `0..=99`) 및 `#btn-save-prestige-t7`(`0..=99`), `settings_drawer.js`의 `#btn-create-prof`(`1..=100`), `stash_view.js`의 `#btn-cl-apply`(용량·목표 여유 칸)에 남아 있던 `Number(val || 1)` / `|| 0` 강제 치환을 제거하고 `parseStrictInt`/`parseCapInt` 검증으로 통일했습니다.
  - `POST /api/growth/xp` 및 `POST /api/growth/prestige`가 빈 요청(`{}`)이나 범위 외/잘못된 타입 값을 조용히 무시하고 `200 OK`를 반환하던 문제를 `400 Bad Request` 거부로 보강했습니다.
- **[P0-2] QHD 가로 무기함 Y축 `±1px` 사각지대 절벽(`14/20 → 3/20`) 해소 및 `score_bank` 색차(`cdiff`) 덮어쓰기 역전 수정 (`native_engine/crates/pa-vision/src/matcher.rs`)**:
  - `match_wide_core` 폴백 시프트에 1차 `±1px`(`(0,-1),(0,1),(-1,0),(1,0)`, 페널티 `0.005`)를 추가해 `offsets.csv`의 `dy = -1, +2` 오프셋 사각지대 급락을 제거하고, 미확정 가로 슬롯 합의도 X/Y 양축 3위치 동일 ID 합의로 확장했습니다.
  - `score_bank`가 `(best_combined, best_cdiff, best_sole_cdiff_le15_combined)`를 함께 추적해 `cdiff > 15.0`인 미세 고점 시프트가 유효한 `cdiff <= 15.0` 통과 시프트를 덮어써 `uncertain=true`로 탈락시키던 역전 현상을 해결했습니다(단위 테스트 2종 추가).
- **[P1-1 / P1-2 / P1-3] 격자 행·열 공선 합의 스냅 · 창고 밝은 아이콘 내부 셀 복원 · QHD 야외 `field_container` 오인식 차단 (`native_engine/crates/pa-vision/src/grid.rs`)**:
  - 개별 셀 독립 `±1px` 스냅을 행 단위 Y 합의(`row_y`) + 열 단위 X 합의(`col_x`)로 교체해 같은 행/열의 좌표 일관성을 보장하고 개별 아트워크에 의한 1px 끌림을 제거했습니다.
  - 확정된 `stash` 격자 내부에서 툴팁 겹침이 없고 상하·좌우 유효 이웃에 둘러싸인 밝은 아이콘 셀(`border_sides_count >= 2` 또는 원시 대비 `>= 3.5`)이 `occluded: true`로 누락되던 문제를 복원했습니다.
  - 우측 가방 랜드마크(`has_right_bag`) 없이 QHD `dilate5`에서 검출된 소형 `field_container`에 어두운 UI 거터(`med_bg_luma <= 52`)·원시 1px 테두리 대비(`avg_raw_sc >= 10.0`)·강한 테두리 비율(`>= 0.60`) 2차 검증을 적용해 야외 장면 오인식을 차단했습니다(단위 테스트 3종 추가).
- **[P1-4 / P1-5 / P2-2] 직업 API `clear_all` 모순 방어·Python 카탈로그 패리티 · 제거기 잠금 파일 재시도 · 검증 하네스 범용화 (`http_api.rs`, `core/api_service.py`, `build_tools/installer_bootstrap.cs`, `docs/validation/v4.8.11/harness/*`)**:
  - `POST /api/professions`에서 `clear_all=true`와 직업/레벨 동시 전달 모순 요청을 `400`으로 거부하고, Python `api_service.py`에도 공식 직업 카탈로그 검증 및 한글 별칭 정규화(`scavenger` ↔ `수색꾼`)를 적용했습니다.
  - 제거기(`PerformUninstall`)에 동기 4회(`150ms`) + 지연 `cmd.exe` 5회 재시도 루프, 소유 하위 폴더 비재귀 정리, 파일 삭제 완료 후 레지스트리 제거 순서를 적용하고 실제 배타 잠금(`CreateFileW` 공유 0) 실제거 회귀 테스트를 추가했습니다.
  - `docs/validation/v4.8.11/harness/{run.py,release.py,replay.py}`가 기존 `4.8.9`/`4.8.11` 재현성을 100% 유지하면서 `4.8.13+` 임의 버전 및 마커 기반 추출도 지원하도록 확장했습니다.

## v4.8.12-native (`docs/validation/v4.8.11` 잔여 3건 후속 수정: 대시보드 직업 레벨 빈칸/`0` `Lv.1` 덮어쓰기 차단 · 구형 `POST /api/professions` 부분 요청 시 주 직업 보존 · QHD 격자 원점 `BTreeSet` 결정론적 표본 추출 & 미확정 가로 무기 슬롯 한정 `±1px` 동일 ID 합의 복구) — 2026-12-29

- **[우선 수정 1] 대시보드 직업 기술 레벨 빈칸/`0`/비정수 입력 시 `Lv.1` 덮어쓰기 원천 차단 (`web_ui/views/growth_view.js`)**:
  - `#btn-save-prof` 클릭 시 기존 `Math.max(1, Math.min(300, Math.round(Number(val || 1))))`가 빈 문자열(`""`)이나 `"0"`을 클라이언트에서 `1`로 조용히 치환해 전송하여 기존 `Lv.40` 직업을 `Lv.1`로 덮어쓰던 문제를 해결했습니다.
  - `parseStrictProfLevel`이 선택된 슬롯별 `/^\d+$/` 및 `1..=300` 정수를 엄격히 검증해 빈칸·`0`·음수·소수·`>300` 입력 시 경고 토스트만 표시하고 API 요청을 전송하지 않으며(DB 2슬롯 100% 보존), 명시적으로 입력한 유효 정수(`1~300`)는 정상 저장합니다.
- **[우선 수정 2] 구형 `POST /api/professions` 부분 요청 시 미전달 슬롯 보존 및 경계 검증 (`native_engine/crates/pa-app/src/http_api.rs`, `core/api_service.py`)**:
  - 레거시 객체 형태(`{"secondary_profession": "outfitter", "secondary_prof_level": 73}` 등)로 일부 슬롯만 전달했을 때 생략된 `primary_profession`을 빈 문자열로 처리해 주 직업(`scavenger 40`)이 지워지고 보조 직업이 1번 슬롯으로 이동하던 버그를 수정했습니다.
  - 생략된 슬롯은 활성 프로필의 현재 장착 슬롯·레벨과 병합하고, 빈 슬롯에 레벨만 단독 지정한 요청·병합 후 동일 직업 중복·`clear_all=true` 없는 전체 비움·비문자열/범위 외 레벨(`0`, `>300`)은 모두 `400 Bad Request`로 거부합니다.
- **[후속 개선] QHD 격자 원점 `BTreeSet` 결정론적 표본 추출 & 미확정 가로 무기 슬롯 한정 `±1px` 동일 ID 합의 복구 (`native_engine/crates/pa-vision/src/{grid.rs,matcher.rs}`)**:
  - `detect_left_lattice`의 비결정적 `HashSet<(i32, i32)>` 시드 추출 및 앞 16개 표본을 `BTreeSet::pop_first()` + `comp.sort_unstable()` + 전체 연결 성분 균등 간격 16표본으로 교체해 재빌드/프로세스 간 `SipHash` 순서 차이에 의한 격자 원점 `(ox, oy)` 편차를 제거했습니다.
  - `matcher.rs`에서 이미 확정된 가로 슬롯(`!base_res.uncertain`)은 전혀 건드리지 않고, 미확정(`uncertain == true && !ambiguous_scroll`) 가로 슬롯에 한해 원해상도 `±1px` 수평 이동(`dx = -1, 0, +1`) 3위치 모두 동일한 `item_id`를 반환하고 이웃 위치 중 최소 1곳이 확정(`!cand.uncertain && cand.score >= 0.785`)된 경우에만 확정 승격하도록 보강했습니다(`66·67·69·70`번 첫 줄 5번째 소총 칸 복구 대상).

## v4.8.11-native (`PlayAssistant-4.8.9` 정밀 재검증 전수 해결: 제거기 명세 경로·소유 목록 엄격 검증 · 대시보드 직업 중복 선택 유실/빈 요청 400 차단 · QHD 가로 무기 보관함 원시 테두리 피크 정렬 & 지도 양피지 창고 오인식 차단 · 아이콘 타 ID 충돌 감지/정정 · 제품 전용 포트 표식) — 2026-12-29

- **[P0-1] 제거기 `INSTALL_MANIFEST.json` 경로 일치·명세 소유 목록 엄격 검증 및 명세 외 동명 파일 보호 (`build_tools/installer_bootstrap.cs`)**:
  - `TryReadValidInstallManifest`가 `INSTALL_MANIFEST.json`의 `install_dir`과 실제 대상 폴더 일치를 대조해 다른 경로의 명세(`moved`)를 거부하고, `owned_files` 배열 및 핵심 실행파일 항목이 누락된 명세(`no-list`)도 거부하도록 강화했습니다.
  - 명세가 존재하는 설치 폴더에서는 `KnownManagedFileNames`(`VERSION.txt`·`PlayAssistant.ico`·`BUILD_TRUST_MANIFEST.json`)를 임의로 합치지 않고 명세에 기록된 설치 파일만 삭제해 사용자 동명 파일(`mixed`)을 100% 보존합니다(`test_v480_i18n_port_and_feedback.py` 5종 dry-run 전수 검증).
- **[P0-2] 대시보드 직업 중복 선택 슬롯 유실 차단 · API 경계 `400` 검증 · 인게임 지속 카드 상태 구분 (`web_ui/views/growth_view.js`, `pa-app/src/{http_api.rs,overlay_runtime.rs}`)**:
  - `growth_view.js`에서 주/보조 직업에 동일 직업을 선택하고 저장할 때 두 번째 항목을 조용히 빼고 1개만 `replace_slots: true`로 전송해 기존 보조 직업을 소실시키던 버그를 차단(즉시 경고 토스트 및 전송 거부, 전체 해제는 `clear_all: true` 명시)했습니다.
  - `POST /api/professions`에서 빈 객체(`{}`), `clear_all: true` 없는 빈 배열(`{"professions":[]}`), 이름 누락 항목(`[{}]`), 미등록 직업명, 범위 밖 레벨(`level: 0` 등 `1..=300` 외 값)을 모두 `400 Bad Request`로 거부하고 두 테이블을 보존합니다.
  - 인게임 `[` 성장 오버레이 지속 카드 제목이 저장 결과에 맞춰 `동기화 완료` / `일부 판독 반영(기존 슬롯/레벨 유지)` / `레벨 미판독(기존 Lv 유지)` / `교체 보류(기존 2슬롯 보호)`를 정확히 구분 표시합니다.
- **[P1-1] QHD(`2560×1440`) 가로 무기 보관함(`2:1`)·창고 원시 테두리 피크 정렬 & 양피지 지도 창고 오인식 차단 (`pa-vision/src/{grid.rs,matcher.rs}`)**:
  - `BorderPrefixMaps::build`의 무조건적 `|| b >= 140` 조건을 내측 프레임 대비(`idn <= 118 && b - idn >= 12`) 조건부로 교체하고 격자 배경 밝기 상한(`median <= 88`)을 추가해, 고휘도 양피지 지도(`#63`, `#65`)가 `stash_split`으로 오인되던 현상(`89칸 → 0칸`)을 완전 차단했습니다.
  - `detect_left_lattice`가 `dilate5`로 인해 `-2px` 선행 모서리(`y=272`)로 쏠리던 격자 원점과 각 셀 좌표를 비팽창 원시 1px 테두리 대비 피크(`raw_cell_border_contrast`)로 정밀 정렬(`y=274`)하고, `matcher.rs`의 가로 무기 매칭도 초기 매칭 실패 시에만 `164×80` 기준 `±2~3px` 소폭 위치 보정을 수행하도록 개선했습니다(무기 보관함 표본 `#70` `2560×1440` 확대 입력 확정 `1칸 → 13칸` 복구).
- **[P1-2] 아이콘 타 품목 충돌 감지·수동 정정 · 제품 전용 `/api/health` 표식 · 온보딩 기본 모드 통일 (`pa-db/src/store.rs`, `pa-app/src/main.rs`, `core/api_service.py`, `web_ui/views/briefing_view.js`, `build_tools/build_native_exe.py`)**:
  - `learn_hover_template_outcome_ex`가 기존 템플릿의 `item_id`까지 대조해 타 품목과 동일 이미지일 때 자동 학습은 `ConflictHeld`로 보호하고, 사용자 수동 `?` 지정(`manual_override=true`)은 비도안 충돌을 새 품목으로 재연결(`ReboundConflict`)하여 안내합니다.
  - `/api/health`에 `"product": "play_assistant"` 전용 표식을 추가하고 `main.rs` 및 설치기가 제품 전용 표식 확인 후에만 기존 인스턴스 종료를 요청하며, 출격 브리핑과 설정 서랍의 패치 가져오기 기본 모드를 `"auto"`로 통일하고 내장 지도 JPEG 최적화를 통해 `PlayAssistant.exe` 크기를 `9.91 MB`로 경량화했습니다.

## v4.8.10-native (설치 마법사 `Windows OCR 미설치 감지` 허위 경고 · `Add-WindowsCapability` 120초 멈춤 · 고배율 DPI 버튼 잘림 근본 해결 — 관리자 권한 없이 1~2초 즉시 설치) — 2026-12-28

- **한국어 Windows(`en-US` OCR 미설치) 허위 경고 및 본체 설치 전 120초 DISM 멈춤 제거 (`build_tools/installer_bootstrap.cs`)**:
  - 일반 한국어 Windows PC(`ko-KR` OCR 기본 탑재, `en-US` 언어팩 미설치)에서도 무조건 `en-US` 누락을 검사해 `⚠ Windows OCR 미설치 감지: en-US` 경고를 띄우고, 기본 체크(`AutoInstallOcr = true`) 상태로 `[설치 및 시작]` 클릭 시 `PlayAssistant.exe` 압축 해제 전에 관리자 권한(`runas` 숨김 PowerShell) + `Add-WindowsCapability -Online`을 최대 120초 동기 대기하며 `14%`에서 멈추던 설치 차단 버그를 수정했습니다.
  - Windows CBS 레지스트리(`LanguageFeatures-OCR-*`, `CurrentState == 112`) `<2ms` 무-PowerShell 즉시 판독을 우선 적용하고, 선택한 UI 언어(`ko`→`ko-KR`, `en`→`en-US`, `zh`→`zh-CN`, `ja`→`ja-JP`)만 준비되어 있으면 즉시 `✔ Windows OCR 준비 완료`로 판정합니다(`ko-KR` WinRT OCR이 영문/숫자를 겸용하며 `pa-vision/src/ocr.rs`가 `TryCreateFromUserProfileLanguages()`로 자동 폴백).
  - `AutoInstallOcr` 기본값을 `false`(해제)로 변경하고, Windows OCR 언어팩이 전혀 없는 트윅/경량 Windows PC에서도 항상 `PlayAssistant.exe` 본체·바탕화면 아이콘·제거기 등록을 관리자 권한 없이 1~2초 내 100% 먼저 완료하도록 순서를 역전했습니다(사용자가 선택 옵션을 직접 체크한 경우에만 설치 완료 후 비동기로 언어팩 추가를 시작하며 본체 실행을 절대 막지 않음).
- **고배율(`125%` / `150%` / `200%` QHD·4K) 및 `1366×768` 노트북 모니터 설치 창 DPI 스케일링 (`build_tools/installer_bootstrap.cs`)**:
  - `SetProcessDPIAware()` 환경에서 고정 96-DPI 픽셀 좌표로 인해 고배율 모니터에서 글자 겹침이나 하단 `[설치 및 시작]` 버튼 잘림이 발생하지 않도록 `ComputeSafeDpiScale`(모니터 `WorkingArea` 상한 클램핑 포함) 기반 전 컨트롤 비례 스케일링을 적용했습니다(`--self-test` 5개 해상도/DPI 경계 검증 통과).
- **실시간 WinRT OCR 언어 목록 진단 연동 (`pa-vision/src/{ocr.rs,lib.rs}`, `pa-app/src/{http_api.rs,main.rs}`)**:
  - `available_winrt_ocr_languages()`를 추가해 `/api/preflight`가 실제 설치된 WinRT OCR 언어 태그를 반환하고, OCR 미탑재 OS에서도 `--smoke-test` 및 아이콘·지도·나침반 기능이 정상 구동되도록 보강했습니다.

## v4.8.9-native (`PlayAssistant-4.8.8` 정밀 감사 P0/P1 전수 해결: 안전 제거기 매니페스트 보호 · 직업 부분 관측 원자적 보존 · 숙련 보유 스킬 1포인트 개별 증감 `[− / +]` & 좌·우클릭 · 압축 해제 패치 폴더 깊이 8 탐색 · 손상 지도 캐시 폴백 · 지연 툴팁 재시도 & 정직한 상태 표기) — 2026-12-28

- **[P0-1] 제거기 사용자 폴더 오삭제 위험 원천 봉쇄 (`build_tools/{installer_bootstrap.cs,build_native_exe.py}`)**:
  - 배포용 `PlayAssistant_v4.8.9_Release.zip` 루트에서 단독 `Uninstall_PlayAssistant.exe`를 제거(설치 마법사 `PlayAssistant_Native_Setup.exe` 내부 페이로드로만 관리 설치 경로에 배포)해 `Downloads`·`Desktop` 등에서 압축 해제 직후 제거기를 실행하는 위험 경로를 제거했습니다.
  - 설치 시 `INSTALL_MANIFEST.json`(`managed_by`, `install_dir`, `owned_files`)을 기록하고, 제거기는 매니페스트/레지스트리 일치 검증 및 보호 경로 차단(`Downloads`, `Desktop`, `Documents`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `ProgramFiles`, `Windows`, 드라이브 루트 등)을 통과한 경우에만 설치 소유 파일만 개별 삭제(`del /f /q` + 빈 폴더 `rmdir`, 재귀 `rmdir /s /q` 및 `Directory.Delete(..., true)` 완전 제거)합니다(`--uninstall-dry-run` 회귀 테스트 추가).
- **[P0-2] 2직업 부분 스캔/단건 갱신 시 타 슬롯·기존 레벨 원자적 보존 (`pa-db/src/store.rs`, `pa-vision/src/growth_scan.rs`, `pa-app/src/http_api.rs`)**:
  - `NativeStore::apply_profession_observations`를 도입해 단일 SQLite 트랜잭션(`BEGIN IMMEDIATE`) 안에서 `HA_UserProfile`과 `HA_professions`를 동기 갱신합니다.
  - `[` 직업 스캔이나 API에서 1개 직업만 관측되거나 레벨이 미판독(`None`)이어도 반대쪽 장착 슬롯과 기존 레벨을 덮어쓰거나 중복(`outfitter, outfitter`)시키지 않고 보존하며, 1개만 인식됐을 때도 `en-US` OCR 병합을 실행하고, 2슬롯이 이미 찬 상태에서 제3 직업 1개만 부분 관측되면 안전하게 보류(`HeldThirdProfession`)하며, 동일 직업 중복 지정은 `400`으로 거부합니다.
- **[UX] 숙련 보유 스킬 일괄 초기화 제거 → 1포인트 개별 증감(`[− / +]` & 좌클릭 `+1` / 우클릭 `−1`) 전환 (`web_ui/{views/growth_view.js,mastery_planner_ui.js,i18n.js}`, `pa-db/src/store.rs`)**:
  - 극단적인 전체 스캔 스킬 삭제 버튼 대신, `5. 숙련 플래너` 상단에 `🎯 목표 트리 계획` ↔ `🎮 내 현재 인게임 보유 스킬 조절` 모드 토글과 타일별 인라인 `[−]`/`[+]` 버튼(및 좌클릭 `+1` / 우클릭 `−1`)을 추가하고, `4. 캐릭터 & 성장`에도 보유 스킬 칩(좌·우클릭 + `−`/`+`)과 계열별 스킬 스테퍼를 추가했습니다(`set_skill_rank_single(sid, 0)` 시 `HA_UserSkill` `0`랭크 행 즉시 삭제).
- **[P1] 압축 해제 패치 폴더 깊이 8 탐색 · 손상 지도 캐시 폴백 · 정직한 판독/포트 검증/툴팁 재시도 (`pa-db/src/{locres_native.rs,store.rs}`, `pa-vision/src/growth_scan.rs`, `pa-app/src/{http_api.rs,main.rs,overlay_runtime.rs}`, `docs/COMMUNITY_POSTS_v4.8.9.md`)**:
  - `scan_unpacked_patch_dir`이 `Downloads`/`Desktop` 내 깊이 8까지 탐색 + 래퍼 깊이 `0..=3` `locres_rel_paths` 직탐을 수행해 압축 해제된 `12.23` 2폴더 패치(깊이 7)를 자동 감지하며, 한영 병기 형제 `.locres` 인덱스를 함께 연결합니다.
  - `is_valid_raster_image_bytes`로 로컬 캐시 지도 파일(`PNG`/`JPEG`/`WebP` 헤더·해상도 `>=64×64`·종단 마커)을 검증해 손상된 파일(`b"BROKEN"`)이 있어도 깨진 HTTP 200 대신 내장 원정 지도 JPEG로 즉시 폴백합니다.
  - 경험치 스캔 레벨 미판독 시 `scanned_level: None` + `"레벨 미판독 (기존 Lv 유지)"`로 정직하게 표기하고, `?` 수동 학습 결과를 `saved` / `already_learned` / `applied_screen_only`로 구분 반환하며, 지연 출현 호버 툴팁은 커서 정지 중 `+180ms` 간격으로 최대 2회 자동 재확인하고, 종료 요청 전 `/api/health`로 Play Assistant 프로세스 신원을 확인하며, 나침반 위치 경과 시간(`>=2분` 시 `·N분전`) 및 안내문 네트워크·프레임 고지를 정확하게 정리했습니다.

## v4.8.8-native (숙련 `0/M` 타일 오인식·가짜 만렙 제거 · `할당 0pt`/티어 잠금 가드 & `0/M` 자가치유 · 1클릭 스캔 스킬 초기화 & 직업 `[` 자동 저장 안내 명확화) — 2026-12-28

- **안 찍은 `0/M` 숙련 타일 가짜 랭크(`1~5`/`5/5`) 원천 차단 (`native_engine/crates/pa-vision/src/growth_scan.rs`)**:
  - `match_badge_digit_glyph()`에서 고채도 일러스트/따뜻한 테두리(`is_invested`)일 때 `0` 매칭을 금지하던 분기(`if is_invested && d == 0 { continue; }`)를 제거하고, `'4'` 가로막대가 없는 속빈 `'0'`은 항상 `0`으로 판정하도록 수정했습니다.
  - `classify_mastery_tile()`에서 숫자 검출 실패 시 `gold_ratio >= 0.20`만으로 `max_rank`(`5/5`)를 임의 생성하던 폴백을 삭제하고, 색상/글리프 불일치 시 4× 반전 `N/M` WinRT OCR로 교차 검증해 명시적 `0/M`이 색상 추정보다 최우선하도록 개선했습니다(단위 테스트 `colorful_uninvested_zero_tile_never_fabricates_positive_or_max_rank` 추가).
- **`할당 포인트 0pt`/티어 잠금 가드 & `0/M` 확정 시 자동 하향 자가치유 (`pa-vision/src/growth_scan.rs`, `pa-db/src/store.rs`)**:
  - 알려진 계열 `allocated_points`가 `0pt`이거나 상위 티어 요구 포인트 미만일 때 비프레스티지 스킬의 가짜 양수 랭크 저장을 원천 차단했습니다.
  - `store.set_skill_ranks_batch_with_exact_zeros()`를 도입해 빨간 자물쇠·확정 `0/M` OCR/속빈 `'0'` 타일은 일반 `[` 스캔(`monotonic=true`)에서도 기존 잘못 저장된 랭크를 `0`으로 자동 하향 정정합니다.
- **1클릭 스캔 스킬 초기화 API/UI & 직업 `[` 자동 저장 완료 토스트 명확화 (`pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `web_ui/{api.js,views/growth_view.js,mastery_planner_ui.js,i18n.js}`)**:
  - `POST /api/growth/skills/reset`(`store.reset_user_skill_ranks`) 및 웹 `캐릭터 & 성장`·`숙련 플래너` 1클릭 `🧹 스캔된 인게임 스킬 초기화` 버튼(4개국어)을 추가했습니다.
  - 직업 `[` 스캔 결과 토스트에 영문 키 대신 선언적 한글 직업명과 `"직업 N개 자동 저장 완료 (별도 저장 불필요): ..."` 문구를 표시하고, 웹 직업 패널 안내도 수동 수정용임을 명확히 표기했습니다.

## v4.8.7-native (클린 PC 원정 지도 3종 EXE 내장·자동 구체화 — 404 깨진 지도 & 인게임 `M` 지도 감지 복구) — 2026-12-28

- **원정 지도 3종(`자크 다리`·`사를라 농장`·`어두운 숲`) 빌드 스테이징 & 단일 `PlayAssistant.exe` 내장 (`build_tools/build_native_exe.py`, `native_engine/crates/pa-app/build.rs`)**:
  - 기존에는 개발 PC의 로컬 `Import/지도/*.png`에만 의존하고 `pa-app/build.rs`가 이미지를 임베딩하지 않아, 타 사용자 클린 PC에서 `퀘스트 & 지도` 탭의 3대 메인 지도가 404 깨진 이미지(검은 바탕 위 핀만 표시)로 보이고 인게임 `M` 지도 자동 감지 참조 이미지도 비어 있던 근본 버그를 수정했습니다.
  - `build_native_exe.py`의 `stage_embedded_map_assets()`가 `games/*/data/map_guides.json`에 선언된 지도를 고화질 최적화 JPEG(`q=74`, 3종 합계 `~885 KB`, `.gitignore` 보호 `build/map_assets/<game_id>/<map_id>.jpg` · Git 바이너리 미유입)로 스테이징하고, `pa-app/build.rs`가 `embedded_assets.zlib`에 압축 내장합니다(`PlayAssistant.exe` `9.95 MB < 10 MB`).
- **클린 PC 자동 구체화, RAM 직접 폴백 & 브라우저 404 캐시 무효화 (`native_engine/crates/pa-db/src/store.rs`, `native_engine/crates/pa-app/src/http_api.rs`, `test_phase_c_pure_native_engine.py`)**:
  - `store.rs::resolve_map_image_path()`가 로컬 사용자 커스텀 PNG/JPG/WebP 오버라이드를 우선 존중하되, 클린 PC에서는 EXE 내장 지도를 `<db_dir>/maps/<map_id>.jpg`로 1회 원자적 구체화해 웹 UI(`/api/maps/<id>/image`)와 인게임 `M` `MapAutoDetector`(Windows 내장 `BitmapDecoder` JPEG 네이티브 디코드) 양쪽을 외부 폴더 없이 100% 오프라인으로 복구합니다.
  - 쓰기 불가 경로에서도 깨지지 않도록 `http_api.rs`에 `get_embedded_map_image_bytes` RAM 직접 응답·정확한 `mime_for_path()`·`Cache-Control`을 추가하고, `image_url`에 `?v=4.8.7-native` 버전 쿼리를 부여해 구버전에서 404가 캐시된 브라우저도 즉시 정상 표시되도록 보장합니다.
  - `test_phase_c_pure_native_engine.py::test_4_zero_folder_portable_playassistant_exe_runs_from_empty_directory`에 빈 폴더·빈 `LOCALAPPDATA` 클린 PC 환경에서 3종 지도 전부 `has_image=True`, `200 OK`, `> 100 KB`, 유효 JPEG/PNG 매직 바이트 회귀 검증을 영구 추가했습니다.

## v4.8.6-native (일지 4개 탭 `완료한 시간제한 퀘스트` · 카드 초록 체크마크 · 우측 추적기 사라진 일퀘 자동 완료 정리 & 창고 미스캔 무관 실시간 화면 가방 기준 획득/스택/교체/버리기 판정) — 2026-12-28

- **일지 4개 탭(`[!] [✓] [⏳] [⏳✓]`) 시간제한 퀘스트 진행/완료 판별 & 우측 추적기 완료 자동 정리 (`pa-vision/src/quest_scan.rs`, `pa-db/src/logistics_extra.rs`)**:
  - 기존 2탭(`진행`/`완료`) 가정을 **4개 탭(`active` / `completed` / `timed_active` / `timed_completed`)**으로 확장하고, 상단 헤더 4분할 아이콘 밝기 분석(`Q0..Q3`)과 각 카드 우측 **초록 체크마크 원(`✓`)** 픽셀 감지(`card_has_green_checkmark`)를 결합해 `완료한 시간제한 퀘스트` 탭을 100% 정확히 구분합니다.
  - 스크롤 마키로 좌측이 잘린 카드(`: 전리품`, `두장이의 부탁`)에 대해 의뢰인 일치 접미사 보정을 추가했습니다.
  - `apply_scanned_quests_batch_with_scope`를 도입해 (1) 완료 탭 스캔 시 영문/별칭 중복 DB 행까지 동시 완료 처리, (2) `진행 중 시간제한 퀘스트`(3번 탭)에 없는 기존 일퀘/주퀘 자동 완료 정리, (3) **우측 HUD 추적기(`field_tracker`, 1~5건 인식 시)**에서 사라진 자동 동기화 일퀘/주퀘를 자동 완료 정리(스토리·수동 고정 보호, `HA_QuestChangeLog` 1클릭 되돌리기 지원)하도록 구현했습니다.
- **실시간 화면 가방(`LiveBagContext`) 우선 획득/스택/교체/버리기 판정 — 창고 미스캔 무관 (`pa-db/src/recommend.rs`, `pa-db/src/lib.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - 과거 DB에 저장된 창고/가방 스냅샷 대신, 인게임 레이드 중 화면에 보이는 **실시간 가방 격자(`region == "bag"`)**의 점유 칸수·각 슬롯 아이템·실제 스택 수량(`read_slot_quantity`, `<0.4ms`)을 직접 추적해 **실제 슬롯 가치(`단가 × 수량`)** 기준으로 즉시 판정합니다.
  - 상자/시체/상점 호버 시 **기존 가방 스택 합치기(칸 소모 0)** → **가방 여유 칸 바로 획득** → **가방 꽉 참 시 최저가 비보호 슬롯 교체 추천(`+N동` / 퀘스트 우선) 또는 패스 권장**을 4개국어로 안내하며, 내 가방 안 슬롯에 마우스를 올리면 **`버리기 1순위 후보` / `보관 필수`**를 즉시 알려줍니다(창고를 아예 스캔하지 않은 유저도 100% 정상 동작).

## v4.8.5-native (공개 베타 피드백 7대 해결 패키지: 다중 드라이브 스팀·다중폴더 ZIP 한글패치 실임포터 · 클린 PC 첫날 ~300종 아이콘 사전 내장 · QHD 테두리·`Tab/Esc/I/WASD` 잔상 제거 · `직업` `[` 스캔 복구 · 해골 `할당된 포인트` & 프레스티지 7티어 0pt · 기본 빈 숙련 플래너 · 제거기 EXE 동봉) — 2026-12-28

- **다중 드라이브(`C:`~`Z:`) 스팀 자동 감지 & 다중폴더 ZIP/CP949/단독 `.locres` 순수 Rust 한글패치 임포터 (`pa-db/src/locres_native.rs`, `game_pack.rs`, `games/hunger/game_spec.json`, `pa-app/src/http_api.rs`, `pa-db/src/logistics_extra.rs`, `web_ui/settings_drawer.js`)**:
  - 빈 스텁이던 `/api/onboarding/status`, `/api/onboarding/auto-import`, `/api/onboarding/upload`를 순수 Rust(`flate2` + Win32 Registry + `libraryfolders.vdf` + 전체 고정 드라이브 `C:`~`Z:` 스캔 + UE Compact v1/v2/v3 파서 + IEEE CRC32 UTF-32-LE `source_hash` 매처)로 완전 실구현했습니다.
  - ALZip/Windows CP949 비UTF-8 경로와 2폴더(한글/한영 병기) 동봉 ZIP을 내용 기반으로 자동 분류·선택 적용(실제 `Hunger 한글패치 (1).zip` `908/908종` 100% 매칭 검증, 개인 테이블 6종 100% 무손상)하며, 설정 UI에 번역판 선택기(`자동`/`한영 병기`/`한글 전용`), 감지된 스팀/ZIP별 1클릭 `[적용]` 버튼, 실카운트 번역 이력(`total_active_items`, `customized_count`, `can_reset_to_base`)을 복구했습니다.
- **클린 PC 첫날 `?` 해소 — 익명 수치 아이콘 특징 벡터 사전 내장 (`games/hunger/data/starter_icon_templates.json`, `pa-db/src/store.rs`, `logistics_extra.rs`)**:
  - 저작권 이미지·개인 경로 0건의 익명 수학 특징 벡터(`square 383` · `wide 22` · `75B 872` = 약 300종)를 단일 `PlayAssistant.exe`(`9.03 MB < 10 MB`)에 내장하고, `load_all_learned_vision_blobs()`에서 사용자 학습본 우선·스타터 폴백으로 자동 병합합니다(`다시 학습` 시 `vision_v2.ignored_starter_ids.v1` 툼스톤 존중).
- **QHD `full_slot` 테두리 깜빡임 해결 & `Tab`/`Esc`/`I`/`W`/`A`/`S`/`D`/커서 숨김 즉시 소거 + 투명 1회 재검증 (`pa-vision/src/grid.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - `BorderPrefixMaps::build`를 상하좌우 대칭 팽창(`±1px` FHD · `±2px` QHD/4K)으로 교체해 QHD 소수점 슬롯(`105/106/107px` 1px 헤어라인) 누락을 제거했습니다(`qhd_1440p_fractional_1px_hairline_stash_lattice_no_flicker` 회귀 테스트 통과).
  - `full_slot_session_gen` 세대 토큰으로 닫기 직전 진행 중이던 스캔 프레임의 뒤늦은 재그리기를 원천 폐기하고, `Tab`/`Esc`/`I`/`W`/`A`/`S`/`D` 입력 및 3D 복귀(`!cursor_vis`) 시 `<10ms` 즉시 숨김 후 `160ms` 뒤 투명 상태로 1회만 재검증해 인벤토리가 실제로 열려 있을 때만 다시 표시합니다.
- **`직업` `[` 스캔 복구 · 숙련 해골 호버 `할당된 포인트` · 프레스티지(Lv.100 7티어 0pt) · 기본 빈 숙련 플래너 (`pa-vision/src/{cosmetic_scan.rs,growth_scan.rs}`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `games/hunger/data/profession_and_cosmetics.json`, `web_ui/{api.js,mastery_planner_ui.js,views/growth_view.js}`)**:
  - `cosmetic_scan.rs`가 캐릭터 메뉴 `직업` 탭의 `기술 레벨`/`채집 직업` 문자열을 `chateau_crafting`으로 오인 가로채기하던 버그를 수정하고, 9개 직업 구/신 한글패치·영문 별칭(`aliases`) 및 `en-US` 폴백을 추가했습니다.
  - 숙련 해골 화면 호버 툴팁의 `N 할당된 포인트`를 자동 스캔·저장(`/api/growth/branch-allocated`)하고, Lv.100 프레스티지 영구 계승 7티어 스킬(`/api/growth/prestige` · 91pt 예산 `0pt` · 티어 잠금 해제)을 캐릭터 & 성장 및 숙련 플래너에 통합했습니다.
  - 신규·미설정 프로필의 기본 숙련 계획을 빈 상태(`has_active_plan=false`, `steps=[]`)로 전환해 찍지 않은 추천 스킬이 자동으로 채워져 보이던 혼란을 제거하고, 커뮤니티 추천 프리셋은 선택형 드롭다운/접이식 패널로 분리했습니다.
- **제거기 `Uninstall_PlayAssistant.exe` 공개 배포팩 동봉 & 시작 메뉴 제거 단축키 (`build_tools/{installer_bootstrap.cs,build_native_exe.py}`)**:
  - `PlayAssistant_v4.8.5_Release.zip` 루트에 `Uninstall_PlayAssistant.exe`를 직접 포함하고, 설치 시 시작 메뉴 `Play Assistant Uninstall` 단축키 자동 등록 및 `사용설명서.txt` 초기 세팅/한글패치/제거 안내를 업데이트했습니다.

## v4.8.4-native (Zero-Upload DirectComposition 하드웨어 스프라이트 나침반 · 3D `WS_EX_LAYERED` 제거 · 유휴 DXGI 자동 해제 & 적응형 폴링 · 나침반 2단계/언어 잠금 가속 · 일일 퀘스트 영문/한글 중복 매칭 및 사를라 농장 실측 핫스팟 복구) — 2026-12-28

- **Zero-Upload DirectComposition 하드웨어 스프라이트 엔진 & 3D `WS_EX_LAYERED` 제거 (`native_engine/crates/pa-compositor/src/{dcomp.rs,lib.rs}`, `pa-app/src/{overlay_runtime.rs,http_api.rs}`)**:
  - `v4.8.3` 실게임 전수 검사(AMD RX 9060 XT 239Hz · Win11 26300)에서 포착된 **"60Hz `D3D11 UpdateSubresource` + `IDXGISwapChain1::Present(0, 0)`의 초당 60회 D3D11↔DX12 GPU 컨텍스트 스위치"**와 **"`compass_hud`의 `WS_EX_LAYERED`로 인한 Windows 11 Hardware MPO/Independent Flip 강등"**을 구조적으로 해결했습니다.
  - 신규 `DCompSpriteLayer` / `NativeCompositor::present_sprites`를 도입해 각 나침반 마커 알약을 정적 `IDCompositionSurface`에 최초 1회만 업로드·캐시(최대 64슬롯 LRU)하고, 3D 카메라 회전 중에는 **`0`회 CPU 재렌더 · `0`회 `D3D11 UpdateSubresource` · `0`회 `IDXGISwapChain::Present()`** 상태로 순수 DWM 하드웨어 변환(`IDCompositionVisual::SetOffsetX2`/`SetOffsetY2` + `Commit()`)만 수행합니다(`gdi_layered` 폴백 호환).
  - 3D 비대화형 레이어(`compass_hud`, `hotkey_hud`)에서 `WS_EX_LAYERED`를 제거하고 2D 커서 표시 레이어(`full_slot`, `hover_*`, `map_*`, `growth_scan`, `radial_wheel`)만 유지해 창고 휠 스크롤 통과와 3D DX12 MPO 자격을 동시에 확보했습니다.
  - `/api/diagnostics/hud`에 `compass_sprite_uploads` / `compass_sprite_moves` 실시간 계측 필드를 추가했습니다.
- **유휴 `IDXGIOutputDuplication` 자동 해제 · 적응형 캡처 주기(`60ms`/`125ms`) · 나침반 2단계/언어 잠금 가속 (`pa-vision/src/compass.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - `spawn_compass_worker_thread`가 `1.2초` 이상 유휴 상태(2D 메뉴/창고/지도, `F6` 숨김, `idle_no_targets`, `Peek` 절전, `menu_only`)이거나 `gdi_bitblt` 전환 시 `dxgi_cap.reset()`으로 DXGI 데스크톱 복제 세션을 완전 해제합니다.
  - `CompassPerfGovernor` 기본 캡처 주기를 회전 중 `60ms`(~16.6Hz)·직진 유지 시(`|Δheading| < 0.8°` 3회 연속) `125ms`(~8Hz)로 적응 완화해 DXGI GPU 복사 횟수를 `v4.8.3`(`32ms`) 대비 2~4배 줄이면서 시각 이동은 60 FPS(`16ms`) `SetOffsetX2`로 부드럽게 유지합니다.
  - `CompassPanoramaDetector`에 3프레임 언어 잠금(`ko`/`en`)과 2단계 coarse-to-fine 열 탐색을 도입해 한국어 클라이언트의 불필요한 영문 이중 연산(`compass_detect_us = 2.05ms`, `pa-phase-c-compass` CPU 과다 소모)과 어두운 배경의 영문 오인식 방위 튐을 제거했습니다(`288/288` `max_err = 0.50°`).
- **일일 퀘스트 영문/한글 중복 매칭 · 사를라 농장 MetaForge 실측 핫스팟 보강 · `[일일·파밍] ~Nm` 정밀도 구분 (`pa-vision/src/quest_scan.rs`, `pa-db/src/store.rs`, `pa-app/src/overlay_runtime.rs`, `games/hunger/data/map_guides.json`)**:
  - `items.quests`의 영문 중복 태그(`Cobbler's Request`, `Clean Water`, `A Clean Reaction`)로 인해 `F5`가 영문 키를 저장하고 `build_map_pins_json`이 이를 누락하던 버그를 `QuestScanCatalog` 영문/별칭 자동 통합 및 `build_map_pins_json` 정규 별칭 매칭으로 양측 동시 해결했습니다(기존 사용자 DB 무초기화 즉시 적용).
  - MetaForge 11,856-Pin 실측 밀집도 기준으로 `응석받이의 전리품`(상한 럼주: 사를라 마을 20곳 13% · 어두운 숲 구덩이/주둔지 19곳), `깨끗한 물`(증류수: 사를라 마을 27곳), `깨끗한 반응`(골탄: 뒤퐁 편자공 잿더미 7곳 23.1%) 핀을 보강하고, `precision == "farm_zone"` 일퀘는 나침반에 `[일일·파밍]` · `~Nm`으로 구분 표기해 고정 퀘스트 지점과 추천 파밍 구역을 직관적으로 구분합니다.

## v4.8.3-native (긴급 성능 핫픽스: 상단 나침반 12.8ms DXGI 동기 스톨 제거 · 3-슬롯 비동기 `DO_NOT_WAIT` 링 · 트리플 버퍼 DirectComposition · 무타깃 3D 자동 절전 `0 캡처 · 0 평면` & `SetWindowPos` 흔들림 잠금) — 2026-12-28

- **3-슬롯 비동기 `D3D11_MAP_FLAG_DO_NOT_WAIT` DXGI 스테이징 링 버퍼 (`native_engine/crates/pa-capture/src/dxgi.rs`)**:
  - 실게임 텔레메트리에서 확인된 `compass_capture_us = 12,813 µs (12.8ms)` 병목의 원인인 단일 스테이징 텍스처 동기 `ctx.Map(..., 0)` 호출을 **3-슬롯 링 버퍼 + `D3D11_MAP_FLAG_DO_NOT_WAIT`** 구조로 전면 교체했습니다.
  - 이전 틱에 이미 GPU 복사가 끝난 슬롯을 논블로킹으로 읽고(`DXGI_ERROR_WAS_STILL_DRAWING` 시 즉시 비대기 스킵), 커서만 이동한 프레임(`LastPresentTime == 0`)은 GPU 복사 자체를 생략해 DX12 게임 파이프라인 스톨을 제거했습니다.
- **무핑/무타깃 3D 자동 절전(`idle_no_targets`) & 정적 위치 미확인 배지 (`native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - `v4.8.2` 기본 `"내 핑만"` 모드에서 핑이 0개일 때도 `남 180° · [내 핑] Alt+C`가 매 1°마다 60Hz로 재업로드되며 DWM 재합성과 12.8ms 캡처 스톨을 증폭시키던 회귀를 해결했습니다. 표시할 타깃이 0건이면 즉시 **`compass_hud` 숨김 · DXGI 캡처 0회 · DWM 평면 0개(`0.00%` 부하)**로 절전하며, 핑 추가 또는 `Alt+C` 전환 시 즉시 깨어납니다.
  - `!player_pos_known` 시에도 실시간 각도 숫자 대신 정적 배지(`[{모드}] 내 위치 미확인(M 지도)`)를 1회만 업로드해 회전 중 재업로드를 0회로 낮췄습니다.
- **트리플 버퍼 DirectComposition(`BufferCount=3`) · `opacity=255` 제로카피 · `last_baseline_y` 4px 잠금 (`pa-compositor/src/{dcomp.rs,lib.rs}`, `overlay_runtime.rs`)**:
  - `dcomp.rs` 플립 스왑체인을 `BufferCount: 2 → 3`으로 확장해 `compass_submit_us = 3.2 ms` 플립 큐 대기를 해소했고, 정상 프레임 `opacity=255`로 `dcomp.rs`의 250KB+ CPU 스칼라 스케일 루프를 우회했습니다.
  - `last_baseline_y`에 `>= 4px` 히스테리시스 데드밴드를 적용해 `±1px` 흔들림으로 매 프레임 `SetWindowPos(HWND_TOPMOST)`가 호출되어 Windows 11 Independent Flip이 깨지던 현상을 차단했고, `set_capture_rois` 동일 ROI 조기 반환을 추가했습니다.

## v4.8.2-native (상단 나침반 HUD 4단계 필터 순환 `Alt+C` · 2종 이상 자동 2단 레인 분리 · 기본 `내 핑만` 깔끔 시작 & 웹 개별 체크박스 3종) — 2026-12-28

- **상단 방향 HUD 기본 `내 핑만` 정돈 & `Alt+C` 4단계 인게임 순환 (`native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - `CompassFilterConfig` (`show_pings`, `show_story`, `show_daily`)와 `SharedOverlayState::compass_filter_mask`를 도입하고 기본값을 **`"pings"`(내 핑만: 임시 핑 `◈` · 영구 북마크 `★`)**로 변경했습니다. 기존 `if show_q || list.is_empty()`로 핑이 없을 때 퀘스트가 강제 노출되던 동작을 제거해, 핑이 없을 때는 1줄 슬림 방위 배지(`남 180° · [내 핑] Alt+C`)만 깔끔하게 표시합니다.
  - 인게임 **`Alt + C`** 단축키를 2단 토글에서 **4단계 순환(`내 핑만 → 스토리 퀘스트만 → 일일·주간 퀘스트만 → 전체 2단 분리 → 내 핑만`)**으로 업그레이드하고, 전환 시 4개국어 토스트(`[Alt+C] 나침반 필터: ...`) 출력과 SQLite 영구 저장을 동시에 수행합니다.
  - 스토리·일퀘 핀은 거리순(가까운 순) 정렬 후 유형별 최대 4건까지 표시하며, 영어 UI에서는 `title_en`과 짧은 주기 태그(`[D]`/`[W]`)를 사용합니다.
- **2종 이상 조합 시 적응형 2단 레인 자동 분리 (`assign_compass_lanes`, `overlay_runtime.rs`)**:
  - 단일 유형만 활성화된 경우 슬림 1단 높이(`44·s`)를 유지하고, 2종 이상이 함께 표시될 때는 자동으로 **2단 높이(`72·s`, QHD/4K 비례 스케일)**로 확장해 서로 겹치지 않게 분리합니다.
  - 레인 배치 규칙: `일퀘/주간`이 포함되면 **1단 = 내 핑 + 스토리 / 2단 = 일퀘·주간**, `내 핑 + 스토리` 조합이면 **1단 = 내 핑 / 2단 = 스토리**. 각 레인은 독립적인 화면 밖 좌/우 방향 화살표(`◀`/`▶`)를 가지며, 2단 알약 상단에는 방위 정렬 틱을 그려 직관적으로 위치를 매칭합니다.
- **웹 `⚙ 설정` 프리셋 드롭다운 + 색상별 개별 체크박스 3종 & API 패리티 (`http_api.rs`, `web_ui/settings_drawer.js`, `web_ui/i18n.js`, `core/api_service.py`)**:
  - `GET/POST /api/settings/overlay`에 `compass_filter_mode`, `compass_filter_mode_options`, `compass_show_pings`, `compass_show_story`, `compass_show_daily`를 추가(기존 `compass_show_quests` 하위 호환 유지)하고, 설정 서랍에 프리셋 드롭다운과 3색 개별 체크박스(`#FF4757` 내 핑 · `#53F291` 스토리 · `#53B4FF` 일퀘/주간) 양방향 동기화 및 4개국어 번역을 연결했습니다.

## v4.8.1-native (인게임 슬롯 배지·호버 카드 5줄·화폐 단위[안 A]·웹 창고 미러 보드 4개국어 완전 동기화 & 초보자 친화 안내서) — 2026-12-28

- **인게임 전체 슬롯 배지 & 호버 카드 앞머리 4개국어화 (`pa-db/src/recommend.rs`, `pa-app/src/overlay_runtime.rs`, `web_ui/i18n.js`, `web_ui/views/stash_view.js`)**:
  - 언어별 1~2글자 배지 자동 전환: `Q!`/`Q?` 공통 + `제출 → OK/交/済`, `보 → LK/保/保`, `미 → F/后/後`, `₩ → $/¥/¥`, `스 → S/皮/外`, `직 → P/职/職`.
  - 인게임 `full_slot` 테두리 코너 배지, 호버 카드 1줄 앞머리/보조 태그(`[P Prof]`/`[S Skin]`/`[F +N]`), 웹 `창고 & 루팅` 미러 보드 요약/셀 배지가 모두 1:1 일치하도록 통일했습니다.
- **호버 카드 1~5줄 전체 4개국어화 & 영/중/일 `name_en` 우선 표시 (`pa-db/src/recommend.rs`, `store.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - `localize_hover_verdict` 및 `evaluate_full_bag_swap_lang`을 추가해 호버 카드 제목(영/중/일 모드에서 불변 영문 원문 `name_en` 우선), 상태 판정(`Must Keep` / `任务急需` / `必須回収`), 4줄 상세 사유(의뢰/직업/스킨/후속 퀘스트), 5줄 가방 꽉 참 교체 추천까지 전부 4개국어로 출력합니다.
- **게임 화폐 단위 4개국어 안 A 적용 (`pa-db/src/game_pack.rs`, `web_ui/i18n.js`, `stash_view.js`)**:
  - `GameSpec::format_currency_lang`으로 Copper 화폐를 한국어 `250동(/칸)` · 영어 `250c(/slot)` · 중국어 `250铜(/格)` · 일본어 `250銅(/枠)`로 표기하고(고가 배지는 `₩ / $ / ¥ / ¥`), 비-Copper 타 게임(`₽` 등)은 원래 `GameSpec` 단위를 그대로 유지합니다.
- **초보자 친화 한국어 안내문 & 동봉 `사용설명서.txt` 개편 (`docs/COMMUNITY_POSTS_v4.8.0.md`, `build_tools/build_native_exe.py`)**:
  - 처음 보는 유저 기준 10초 요약, 3분 컷 4단계 시작 순서, 7대 기능 상세 가이드, FAQ 5종을 반영하고 영/중/일 홍보글의 배지·화폐 표기를 실제 `v4.8.1`과 100% 일치시켰습니다.

## v4.8.0-native (4개국어 공식 지원 한국어·English·简体中文·日本語 [설치 마법사 + 출격 브리핑 첫 화면 + 설정 + 인게임 HUD] · 기본 로컬 포트 `4173 → 39421` 변경 & 기존 설치 무중단 자동 전환 · 인앱 `[제보]` 1클릭 복사 모달 · 국가별 활성 커뮤니티 & 4개국어 상세 사용 안내글) — 2026-12-28

- **4개국어 공식 지원 (`ko` 한국어 · `en` English · `zh` 简体中文 · `ja` 日本語)**:
  - **C# 단일 설치 마법사 & 제거기 (`build_tools/installer_bootstrap.cs`)**: Windows OS UI 언어 자동 감지 + 설치 첫 화면 4개국어 버튼 즉시 전환, 4개 언어 Windows OCR(`ko-KR`/`en-US`/`zh-CN`/`ja-JP`) 점검, 선택한 언어와 새 포트(`39421`)를 `%LOCALAPPDATA%\PlayAssistant\launcher_config.json`에 영구 저장하고 `PlayAssistant.exe --lang <lang>`으로 즉시 기동합니다.
  - **웹 대시보드 최초 화면(`출격 브리핑`) · 상단바 · `⚙ 설정` (`web_ui/i18n.js`, `index.html`, `app.js`, `views/briefing_view.js`, `settings_drawer.js`)**: 출격 브리핑 첫 화면 상단에 4개국어 선택 바를 배치해 설치 직후에도 1클릭으로 언어를 전환할 수 있으며, `POST /api/settings/overlay` (`ui_language`)로 SQLite(`ui.language.v1`)와 런처 설정에 동시 영구 저장됩니다.
  - **순수 Rust 네이티브 오버레이 HUD 다국어 연동 (`pa-db/src/{game_pack.rs,lib.rs,store.rs}`, `pa-app/src/{main.rs,http_api.rs,overlay_runtime.rs}`)**: `--lang` CLI 인수 처리, 6방향 라디얼 액션 휠, 호버 카드(`단가/창고/가방/금고/[직]/[스]/[미]`), 상단 나침반 8방위(`N..NW` / `北..西北`) 및 `내 위치 미확인` 안내 문구를 게임 비종속 4개국어로 실시간 동기화합니다.
- **기본 로컬 포트 `4173 → 39421` 변경 및 기존 `v4.7.x` 무중단 자동 마이그레이션**:
  - TCP 16비트 표준 포트 상한(`1..65535`)을 준수하는 고유 포트 `39421`로 Rust(`pa-db`, `pa-app`), Python(`core/game_pack.py`, `local_api.py`, `companion_runtime.py`, `app.py`, `core/system_tray.py`, `START_WEB.bat`), `games/hunger/game_spec.json`, `build_tools/installer_bootstrap.cs`·`build_native_exe.py`를 일괄 전환했습니다.
  - 기존 `v4.7.x`(`4173`)가 설정 파일에 남아 있거나 백그라운드에서 실행 중인 경우 자동으로 `4173` 안전 종료 및 `39421` 마이그레이션을 수행합니다.
- **인앱 `[제보 / 버그·의견]` 1클릭 복사 모달 (`web_ui/feedback_modal.js`, `index.html`, `app.js`, `views/briefing_view.js`, `settings_drawer.js`, `pa-db/src/store.rs`, `core/api_service.py`)**:
  - 상단바·출격 브리핑·설정에서 클릭 한 번으로 버그 제보 창을 열어 개발자 이메일(`gasigogi14@gmail.com`)·디스코드 ID(`thirty30.`)·비개인 진단 정보(버전/언어/포트/현재 탭/화면 해상도)를 클립보드에 복사하거나 기본 메일 앱(`mailto:`)으로 바로 작성할 수 있으며, `capture_visible` 오버레이 스크린샷 촬영 팁을 4개국어로 안내합니다.
- **국가별 활성 HUNGER 커뮤니티 조사 & 4개국어 상세 홍보·사용 안내글 (`docs/COMMUNITY_POSTS_v4.8.0.md`)**:
  - KR(디시인사이드 헝거 마이너 갤러리)·EN(Reddit `r/GOODFUNHUNGER`, Steam, Official Discord)·ZH-CN(小黑盒 HeyBox, Bilibili, NGA, 贴吧)·JA(Steam 日本語ガイド, note.com, X, 5ch) 맞춤 안내글과 `F5` 퀘스트 스캔·`[` 외형(스킨)/숙련/샤토 제작 스캔·`F4` 창고 스크롤·`M`/나침반·`capture_visible` 스크린샷 촬영법을 `[이미지 N]` 배치 표식과 함께 수록했습니다.

## v4.7.2-native (QHD·울트라와이드·4K·16:10 9개 서브시스템 전수 감사 & 추가 6대 버그 완결: 나침반 4K 높이/두꺼운 가로선/영문 `N..NW` · 지도 QHD/4K 빨간 화살표 · 가방 랜드마크 `step_by(2)` 위상 누락 수정 · 호버 카드/슬롯 태그/나침반/라디얼 휠 비례 스케일링 · `F5`/`[` QHD·4K 최적화) — 2026-12-28

- **상단 나침반 QHD/4K/16:10 & 영문(`N..NW`) 전면 보강 (`pa-vision/src/compass.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - `strip_h` 상한을 `120 → 260px`로 확장해 4K(`2160p`)에서 나침반 바가 캡처 하단 밖으로 잘리던 치명 버그를 해소했습니다.
  - 가로선 검출 간격을 고정 `±2px`에서 스케일 비례 `off = (2·s).clamp(2, 5)`로 변경해 QHD(`3px`)/4K(`4px`) 두꺼운 나침반 선에서도 안정적으로 감지됩니다.
  - UE5 `ShortestSide` 스케일과 영문 8방위(`N, NE, E, SE, S, SW, W, NW`) 자동 폴백 뱅크를 추가했습니다(`test_compass_detects_qhd_korean_and_4k_english_thick_hairlines` 통과).
- **원정 지도 QHD/4K 빨간 플레이어 화살표 거부 버그 수정 (`pa-vision/src/map_detect.rs`, `overlay_runtime.rs`)**:
  - `detect_crimson_player_arrow`의 FHD 고정 픽셀 면적(`<= 220`)·박스 폭(`<= 32`) 상한을 `ui_s²`/`ui_s` 비례로 확장해 QHD/4K 확대 지도에서도 내 위치 화살표를 놓치지 않도록 수정했고, 지도 인디케이터 ROI 상한도 `(640×380)`으로 확장했습니다.
- **QHD/임의 좌표 가방 랜드마크 `step_by(4)` 위상 누락 수정 & QHD/4K 풀스캔 가속 (`pa-vision/src/grid.rs`)**:
  - `find_bag_landmark` 1차 탐색 보폭을 `step_by(4) → step_by(2)`(최대 오차 `±1px`)로 정밀화해 QHD(`2560×1440`) 및 임의 좌표에서 가방 격자(`F4`/전체 슬롯)를 놓치던 버그를 해결했고(`test_detect_inventory_grids_at_qhd_2560x1440` 통과), 전체 화면 툴팁 탐색(`cursor_x < 0`)의 QHD/4K CPU 부하도 8배 경량화했습니다.
- **QHD/4K 인게임 오버레이 가독성 전면 스케일링 (`pa-app/src/overlay_runtime.rs`)**:
  - 호버 카드(`cw`/`ch`/폰트/줄간격), 전체 슬롯 테두리·코너 태그(`Q!`/`미`/`스`/`직`/`₩`), 상단 나침반 알약/화살표, 6방향 라디얼 휠(데드존 포함)이 QHD/4K 모니터에서도 FHD와 동일한 체감 크기로 선명하게 렌더링됩니다.
- **`F5` 퀘스트 OCR QHD/4K 상한 최적화 & 16:10 숙련 타일 보정 (`pa-vision/src/quest_scan.rs`, `growth_scan.rs`)**:
  - `ocr_white_hud_text_lines` / `ocr_crop_lines`에 `<= 2200px` 업스케일 상한을 두어 QHD/4K `F5` 스캔 메모리·속도를 보호했고, `growth_scan` 타일 크기 기준을 `ShortestSide` 높이로 보정했습니다.

## v4.7.1-native (긴급 핫픽스: 신규 설치 908종 전체 마스터 카탈로그 즉시 내장 & v4.7.0 자동 업그레이드 · QHD/울트라와이드/4K UI 스케일링 및 호버 ROI/테두리 보정 · 3단계 호버 OCR 폴백 · OBS/녹화 오버레이 표시 토글 실배선) — 2026-12-28

- **신규 설치 PC 24종 제한 → 908종 전체 카탈로그 즉시 내장 & v4.7.0 무파괴 자동 업그레이드 (`games/hunger/data/starter_items.json`, `native_engine/crates/pa-db/src/store.rs`, `v430_audit_regression.rs`)**:
  - 공개 배포 직후 제보된 *"조잡한 앰풀·천 방어판만 뜨고 나머지 대부분 아이템이 안 뜬다"* 현상의 주원인이 신규 설치 기본 카탈로그가 24종 스텁뿐이었던 점임을 확인하고, **908종 전체 아이템(시세 863종 · 다중 스택 320종 · 퀘스트 연결 127종 · 한/영/구번역/병기 별칭 907종)**을 선언적 `starter_items.json`에 완전 내장했습니다.
  - 이미 `v4.7.0`을 설치해 24종만 들어 있는 사용자 DB도 `v4.7.1` 첫 실행 시 `starter_catalog.full_seed_v471.v1` 게이트가 기존 개인 재고·사용자 수정 가격·수동 `price=0` 편집을 1바이트도 건드리지 않고 누락된 ~884종 + 별칭만 자동 보강(`INSERT OR IGNORE`)합니다.
- **QHD(`2560×1440`) · 울트라와이드(`3440×1440`) · 4K(`3840×2160`) 비전·호버 스케일링 전면 보강 (`native_engine/crates/pa-vision/src/grid.rs`, `pa-vision/src/lib.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - **UE5 표준 `ShortestSide` 스케일 (`compute_ui_scale`)**: 기존 `w / 1920` 대신 `min(w / 1920, h / 1080)`을 적용해 16:9 QHD(`1.333`), 21:9 울트라와이드 QHD(`3440×1440 → 1.333`), 16:10(`2560×1600 → 1.333`), 4K(`2.0`) 전 비율에서 정확한 슬롯 크기를 계산합니다.
  - **해상도 비례 호버 캡처 ROI**: 고정 `±620 × (-420..+300)` ROI를 `(±680·s × -500·s..+340·s)`로 확장해 QHD/4K에서 넓은 툴팁이나 화면 하단 툴팁이 잘려 나가던 현상을 제거했습니다.
  - **QHD/4K 3px 테두리 팽창 & `±2px` 슬롯 허용치**: `scale >= 1.20`에서 강조 테두리/격자 프레임을 3px로 팽창하고 `sq ± 2px`/`wide ± 2px`, 툴팁 갭(`12·s`), 폴백 패널 상한(`920×440`), 가방 랜드마크 탐색 반경 및 `cell_ok_near` `±2px` 지터를 확장했습니다(합성 FHD/QHD/울트라와이드/4K 단위 테스트 `test_hover_slot_and_tooltip_at_qhd_ultrawide_and_4k` 통과).
  - **3단계 강건 호버 OCR 폴백**: 1배 `"ko"` 미일치 시 **2배 확대 `"ko"`** 재시도 → 그래도 미일치 시 **2배 `"en-US"`** 폴백을 자동 실행해 얇은 글꼴·한영 병기(`한글 (English)`)·영문 클라이언트·한국어 OCR 팩 미설치 PC에서도 인식률을 끌어올렸습니다.
- **녹화·화면공유(OBS/Windows 녹화) 오버레이 표시 토글 실배선 (`pa-app/src/http_api.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - 기존 스텁이던 `overlay.capture_visible.v1`을 호버 테두리/카드·전체 슬롯·숙련·라디얼 휠에 실제 연동했고, `protect_prof_mats` GET 기본값을 `store.rs`와 일치(`!= "0"`)시켰습니다.

## v4.7.0-native (전 화면 엑셀식 테두리 드래그 리사이징 · 상단 나침반 HUD 60 FPS 업그레이드 & 중간 사라짐 해소 · 일반 사용자 깔끔 설정 + 숨겨진 개발자 모드 · 기억된 창고 재고 기반 교체/폐기 판정 & 외형/직업 재료 감사 버그 4건 수정 · 개인정보 무유출 공개 배포팩) — 2026-12-27

### 1. 전 화면 엑셀식 테두리 드래그 레이아웃 리사이징 (`web_ui/layout_resizer.js`, `web_ui/styles.css`, `web_ui/app.js`, `web_ui/views/*.js`, `web_ui/mastery_planner_ui.js`)
- **경계선 드래그 자유 조절 (`layout_resizer.js`)**: 좌측 사이드바(`180~400px`), `출격 브리핑` 2단 카드, `창고 & 루팅` 미러 보드 카드(우측 경계 드래그로 셀 크기 `380~960px` 실시간 비례 확대/축소), `퀘스트 & 지도` 분할 패널, `캐릭터 & 성장` 상단 2단, `숙련 플래너` 좌우 패널의 경계선을 엑셀 셀처럼 드래그해 조절할 수 있습니다.
- **영구 저장 & 1클릭 복구**: 드래그 중 실시간 픽셀/비율 툴팁이 표시되며 `localStorage("pa_layout_sizes.v1")`에 자동 저장됩니다. 경계선 **더블클릭**으로 개별 패널을, `⚙ 설정`의 **`↺ 화면 크기 초기화`**로 전체 레이아웃을 원복할 수 있습니다.

### 2. 상단 나침반 HUD 60 FPS 업그레이드 & 중간 사라짐 근본 해소 (`native_engine/crates/pa-app/src/overlay_runtime.rs`)
- **30Hz 뚝뚝 끊김 → 진성 60 FPS 부드러운 추적**:
  - `CompassPerfGovernor` 기본(`nominal`) 주기를 `85ms 폴링 / 33ms 프레젠트(30Hz)`에서 **`32ms 폴링 / 16ms 프레젠트(60 FPS)`**로 상향했습니다(`throttled_l1 = 80ms/33ms`, `throttled_l2 = 160ms/50ms`).
  - 3D 나침반 루프의 대기 시간을 `16ms → 8ms`로 단축해 Windows 기본 15.6ms 타이머 반올림으로 실제 31ms(32Hz)로 떨어지던 현상을 차단했고, 가로 `2px` 스냅을 제거(`1px` 정밀 이동)하며 각도 보간을 `gain 18→26`, 수렴 임계 `0.35°→0.15°`로 다듬었습니다.
- **중간중간 HUD가 사라지던 2가지 원인 해결**:
  1. 시야 각도(`±72°`) 밖으로 시선을 돌렸을 때 `visible_pills.is_empty()`가 곧바로 `SW_HIDE`로 창을 숨기던 로직을 제거하고, 화면 밖 북마크·퀘스트를 **좌/우 끝 방향 화살표(`◀ 라벨 거리m` / `라벨 거리m ▶`)**로 상시 안내하도록 변경했습니다.
  2. 밝은 하늘/역광 프레임에서 각도 인식이 일시 끊길 때의 유지 시간을 `1.8초 → 3.8초`(2초 경과 후 은은한 반투명 유지)로 늘려 시야 전환 중 깜빡 사라지는 현상을 해소했습니다.

### 3. 일반 사용자 중심 깔끔한 설정 & 숨겨진 개발자 모드 (`web_ui/settings_drawer.js`, `web_ui/layout_resizer.js`, `web_ui/app.js`, `web_ui/api.js`, `native_engine/crates/pa-app/src/http_api.rs`)
- **일반 사용자 화면 정돈**: 그래픽 합성기(`DirectComposition/GDI`), 캡처 백엔드(`DXGI/BitBlt`), Performance Governor, `µs` 자가 성능 프로파일러, 5종 A/B 모드, 비전 엔진 선택, 기술 프리플라이트, `F3` 표본 수집기, 원시 `item_id` 템플릿 이전 UI를 기본 화면에서 완전히 숨기고 쉬운 한국어 설정(오버레이·단축키·화면 크기 초기화·최신 버전 확인·바탕화면 아이콘·개인 백업/복원·게임 데이터 불러오기)만 남겼습니다.
- **개발자 모드 비밀 해제**: `⚙ 설정` 맨 아래 버전 문자열을 **5회 연속 클릭**하거나 **`Ctrl + Shift + D`**를 누르면 개발자 패널이 즉시 열리며, 패널 상단 `개발자 모드 끄기`로 언제든 일반 모드로 복귀할 수 있습니다.
- **선택형 온라인 최신 버전 확인 (`GET /api/system/check-update?repo=<owner>/<repo>`)**: 게임 비종속 화이트리스트 저장소 검증(`..`/경로 역참조 `400` 차단)을 통해 사용자가 버튼을 클릭할 때만 GitHub Releases 최신 태그를 확인합니다(평소 오프라인 0요청).
- **잠재 버그 수정**: `settings_drawer.js` 내 `openSettingsDrawer(ctx)` 미정의 참조(`ReferenceError`)를 `reopenSelf()`로 수정했습니다.

### 4. 기억된 창고 재고 기반 가방 교체·폐기 판정 및 외형·직업 재료 감사 버그 4건 수정 (`pa-db/src/recommend.rs`, `cosmetics_prof.rs`, `store.rs`, `logistics_extra.rs`, `pa-app/src/overlay_runtime.rs`, `http_api.rs`, `pa-db/tests/v430_audit_regression.rs`)
- **기억된 창고 재고 기반 가방 꽉 참 교체·유지·패스 판정 (`FullBagSwapVerdict`, `evaluate_full_bag_swap`)**: 창고·가방·금고 보유 수량과 우선순위 등급(`Q! > Q? > 잠금/개인목표 > 미래퀘 > 외형 > 직업 > 고가 > 일반`)을 종합해, 가방에 아이템이 있을 때 **무엇을 버리고 먹을지 / 획득 추천 / 창고 충분(패스)** 1줄 판정을 인게임 호버 카드(`92→112px` 확장)와 웹 아이템 상세 서랍에 실시간 표시합니다.
- **감사에서 발견·수정한 4건의 버그**:
  1. **미래 퀘스트 ↔ 외형 재료 창고 수량 중복 차감 버그**: 기존에는 둘 다 `remaining_after_active`에서 따로 차감해 창고 1개로 두 요구를 동시에 충족한 것처럼 오판 → `현재 퀘스트 → 미래 퀘스트 → 외형(스킨)` 순차 차감으로 교정.
  2. **외형/직업 보유 수량 계산에서 금고(`safe_pocket`) 누락 버그**: `profile_owned_totals_map()`이 `HA_StashInventory`만 읽어 금고 보관분이 빠져 있던 문제 수정.
  3. **장착 직업 재료 보호(`protected_qty`) 미반영 버그**: `EvalInput.protect_prof_mats` + `overlay.protect_prof_mats.v1`(기본 `"1"`)를 평가기·창고 정리·귀환 정산에 통일 연동하고, 외형 필요 품목도 `move_to_safe_pocket_recommendations`에 가중치(`+35,000`) 반영.
  4. **웹 아이템 상세 API(`GET /api/items/<id>`) 필드 누락**: `profession_material`, `profession_note`, `is_cosmetic_needed`, `cosmetic_need_qty`, `cosmetic_note`, `swap_verdict`를 응답 JSON에 완비.

### 5. 개인정보 자동 감사 공개 배포팩 빌더 (`build_tools/build_native_exe.py`)
- 빌드 파이프라인 `[4/4]` 단계에 **`dist/PlayAssistant_v4.7.0_Release.zip` (`6.96 MB`)** 자동 패키징을 추가했습니다. `PlayAssistant_Native_Setup.exe`, `PlayAssistant.exe`, `BUILD_TRUST_MANIFEST.json`, 일반 사용자용 `사용설명서.txt` 4개 파일만 엄선해 담고 `.db`/`.sqlite3`/`.locres`/`.pak`/`.env`/`.log`/이미지 혼입 시 빌드를 즉시 차단합니다.

## v4.6.1-native (실사용 UX 정돈: 창고 미러 보드 1.25× 확대 · `숙련 플래너` 왼쪽 사이드바 독립 메뉴 분리 · 지도 핀/노드/핫스팟 50% 축소 & 보조 레이어 접이식 정돈) — 2026-12-27

- **창고 미러 보드 크기 1.25× 상향 (`web_ui/styles.css`, `web_ui/views/stash_view.js`)**: `v4.6.0`의 70% 축소 격자가 너무 작게 느껴지던 피드백을 반영해 기본 폭·셀 크기를 정확히 1.25배(`max-width: 445px → 558px`, `min-height: 36px → 45px`, 무기 칸 `34px → 43px`, 라벨 `9px → 10.5px`, 배지/수량 `8~8.5px → 9~10px`)로 조정하고 토글 표기를 `크기: 기본 / 크게`로 정리했습니다.
- **커스텀 숙련 플래너 왼쪽 사이드바 독립 탭 분리 (`web_ui/app.js`, `web_ui/index.html`, `web_ui/icons.js`, `web_ui/mastery_planner_ui.js`, `web_ui/views/growth_view.js`)**: `캐릭터 & 성장` 탭 상단에 붙어 있어 화면이 번잡하던 5계열 사각 타일 숙련 플래너를 왼쪽 탐색 메뉴 **5번째 독립 탭(`숙련 플래너` · 단축키 `5` · `capabilities.growth` 단일 게이트)**으로 분리하고 항상 펼친 전용 페이지(`renderMasteryPlannerView`)로 제공합니다. `캐릭터 & 성장`에는 1클릭 이동 버튼(`🧩 커스텀 숙련 플래너 →`)만 유지해 화면을 깔끔하게 정돈했습니다.
- **지도 핀·노드·핫스팟 크기 50% 축소 & 접이식 필터 정돈 (`web_ui/styles.css`, `web_ui/views/quests_map_view.js`, `web_ui/item_locations_ui.js`)**:
  - 퀘스트 핀(`28px → 14px`), 던전 마커(`24px → 12px`), 영구·임시 북마크(`24px → 12px`), 내 위치(`24px → 13px`), MetaForge 점(`16px → 8px`), 아이템 스폰 점(`11/15px → 6/8px`), 핫스팟 배지(`10px 긴 텍스트 → 7px 초슬림 H1 알약`, 상세명 호버 툴팁)를 전면 ~50% 축소하고 확대 시 역스케일(`zoom^-0.72`)로 고배율에서도 비대해지지 않도록 개선했습니다.
  - 지도 상단의 아이템 검색·던전 마커·MetaForge 레이어 필터를 깔끔한 접이식 바(`<details class="map-controls-fold">`, 던전/검색 중 자동 펼침)로 정리해 지도 시인성을 높였습니다.

## v4.6.0-native (70% 컴팩트 다중 스크롤 이어붙이기 미러 보드 & `?` 실제 아이콘 1클릭 영구 학습 + 매처 정밀 튜닝 + 5계열 사각 타일 인터랙티브 커스텀 숙련 플래너 + 게이머 실전형 AI 전술 코파일럿 고도화) — 2026-12-26

### 0. 스팀 실사 스크린샷 18장 정밀 분석 및 `?` 미인식 3대 원인 규명
- 실제 창고(`244/257`, 26행)·가방 스팀 스크린샷(`20261226235341_1.jpg`..`235457_1.jpg`)과 라이브 SQLite 학습 템플릿(`282` 정사각 · `17` 와이드 · `299` 75B)을 읽기 전용 진단해 `?` 미인식의 3대 원인을 확인했습니다:
  1. **호버 광원 vs 언호버 어두운 슬롯 차이**: 마우스 호버 시 밝은 광원/테두리 쉬머 상태에서 학습된 아이템(`묵주`, `약용 버섯`, `폴룩스의 카메오`, `고운 줄`, `상아`, `캐시미어 숄`, `청동 열쇠`, `힘줄 끈`, `은 접시`, `코치닐` 등)이 언호버 창고에서 2위 후보 없이 단독 `0.78~0.84`로 떨어져 `min_ncc=0.85`에 걸림.
  2. **동명 이희귀도 아이템 충돌**: `아편 (Opium)`이 영웅(`ID_Med_Epic02`)과 희귀(`ID_Rare_Opium`) 2종으로 공존해 영문 단독 매핑이 누락됨.
  3. **최초 미학습 아이템**: 한 번도 호버 학습되지 않은 품목(예: 2페이지 분홍 동전 주머니류)은 기존에 `?` 문자만 표시되어 사용자가 어떤 품목인지 알기 어려웠음.

### 1. 패키지 A — 70% 컴팩트 다중 스크롤 이어붙이기 미러 보드 · `?` 1클릭 영구 학습 · 매처 튜닝 (`pa-vision/src/matcher.rs`, `pa-db/src/store.rs`, `pa-app/src/overlay_runtime.rs`, `pa-app/src/http_api.rs`, `web_ui/views/stash_view.js`, `web_ui/styles.css`, `web_ui/api.js`)
- **미러 보드 셀 ~70% 컴팩트 기본화 (`[크기: 70%/100%]` 토글)**: 창고 1스크롤(`10×9`)이 세로 스크롤 없이 한눈에 들어오도록 `max-width: 445px`, `min-height: 36px`, `gap: 2.5px` 컴팩트 격자를 기본값으로 전환하고 1클릭 `70%/100%` 전환을 제공합니다.
- **다중 스크롤 자동 행 겹침 이어붙이기 (`stitch_scrollable_rows`)**: `[1페이지 새로 스캔]` 후 창고를 내리며 **`[+ 스크롤 이어붙이기 (F4)]`**를 누르면 이전·신규 페이지의 겹치는 행을 품목 ID 및 미인식 슬롯 64-bit 시각 dHash(`compute_slot_visual_sig64`)로 자동 정렬·병합해 중복 집계 없이 전체 창고(26행+)를 하나의 미러 보드로 누적 복원합니다(아래/위 양방향 스크롤 및 겹침 없는 연속 페이지 지원, `POST /api/mirror/config` `reset_pages`/`clear_mirror`).
- **`?` 슬롯 실제 게임 아이콘 BMP 썸네일 & 1클릭 영구 학습 (`POST /api/vision/teach-unknown`)**: 미인식 `?` 슬롯을 무의존 34×34 BMP 데이터 URL(`encode_bgr_bmp_data_url`, 100% CSP `img-src 'self' data:` 안전)로 미러 보드에 직접 표시합니다. 클릭하면 인라인 검색 서랍이 열리며 품목 1회 선택으로 **깨끗한 언호버 정본 템플릿**을 SQLite에 영구 학습하고, 동일 아이콘을 가진 미러 보드 `?` 칸 전체와 라이브 인게임 오버레이 템플릿을 즉시 갱신합니다.
- **매처 정밀 튜닝 & 동명 이희귀도 호버 분별**: `score_bank`에서 0.55 이상 전 후보의 진성 2위 점수를 추적하는 `sole_unambiguous_ok`(`top_score >= 0.795 && true_margin >= 0.135 && top_cdiff <= 15.0`, 64-shape `novel_fa = 0/64 · tint_fa = 0/64` 완벽 유지)와 `MAX_COLOR_DIFF = 19.5`를 적용했고, 호버 툴팁 상단 희귀도 힌트(`extract_tooltip_rarity_hint` + `match_ocr_title_to_item_with_rarity`)로 `아편` 희귀/영웅 등 동명 이희귀도 아이템을 정확히 분리 학습합니다.

### 2. 패키지 B — 5계열 사각 타일 인터랙티브 커스텀 숙련 플래너 (`web_ui/mastery_planner_ui.js`, `web_ui/views/growth_view.js`, `web_ui/styles.css`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`)
- **가상 스킬 투자 사각 타일 UI (`mastery_planner_ui.js`)**: 인게임 `tier_row_slots` 배치와 일치하는 5계열(`기교`/`신체`/`생존`/`근접 전투`/`총기술`) × `I–VIII` 티어 사각 타일 그리드를 제공합니다.
  - **좌클릭 `+1` / 우클릭 `-1`**: 클릭 모션 애니메이션과 함께 Lv.10→Lv.100 투자 순서(`#1, #2...`)를 실시간 기록하며, 티어 해금 조건(`(tier-1)*5`), 선행 스킬, 최대 랭크 및 `91pt` 예산 상한을 즉시 검증합니다.
  - **프리셋 복제 · `[` 인게임 스캔 랭크 불러오기 · `PA-BUILD:v1:...` 코드 공유**: 기존 추천 트리를 불러와 수정하거나 현재 캐릭터의 실제 스캔 랭크에서 이어 찍을 수 있으며, 서버 없이 1줄 공유 코드로 지인과 커스텀 트리를 주고받을 수 있습니다.
- **SQLite 영구 저장 및 인게임 `[` 오버레이 직결 (`POST /api/growth/custom-build`, `DELETE /api/growth/custom-build/<id>`)**: 기존 스키마(`HA_Build` · `HA_BuildStep`)를 그대로 재사용해 커스텀 트리를 저장·활성화하며, 활성화 즉시 인게임 `[` 숙련 오버레이가 내가 설계한 순서대로 안내합니다(기본 내장 프리셋 삭제 방지 보호 포함).

### 3. 패키지 C — 게이머 실전형 AI 전술 코파일럿 고도화 (`pa-db/src/ai_copilot.rs`, `pa-app/src/http_api.rs`, `web_ui/ai_command_modal.js`, `web_ui/views/briefing_view.js`, `web_ui/views/stash_view.js`, `web_ui/views/growth_view.js`)
- **2대 신규 실행 액션 + 1클릭 되돌리기 (`save_custom_mastery_build`, `optimize_and_apply_raid_route`)**:
  - `"생존 메타 Lv.45 양손 근접 커스텀 숙련 트리 조립해줘"` 같은 자연어로 레벨·아키타입·선호 무기 맞춤 커스텀 숙련 트리를 자동 생성·저장·활성화합니다(1클릭 되돌리기 시 생성 빌드 삭제 및 직전 빌드 복원).
  - `"사를라 농장 최적 동선 HUD에 세팅해줘"`로 해당 맵의 진행 중 퀘스트 + 던전 열쇠 스폰을 자동 수집해 다층 TSP 최단 경로 + 최단 탈출구를 인게임 나침반 HUD 경유지(`①→②→③→🏁탈출`)에 즉시 적용합니다(1클릭 되돌리기 시 직전 임시 핑 완전 복원).
- **토큰 비용 0원 무료 웹 AI 1클릭 컨텍스트 팩 (`POST /api/ai/context-pack`) & 제로 타이핑 `✦ AI` 버튼**:
  - 현재 캐릭터·실제 스캔 숙련·진행 중 퀘스트·창고 정리 추천·발견 외형·직업 진행도를 구조화 프롬프트로 1클릭 복사해 무료 ChatGPT/Gemini에 바로 질문할 수 있으며, 출격 브리핑(`✦ AI 최적 동선 → HUD 세팅`)·창고(`✦ AI 창고 정리 추천`)·성장(`✦ AI 맞춤 트리 자동 조립`) 각 화면에 컨텍스트 자동 연결 버튼을 추가했습니다.

## v4.5.1-native (DirectComposition 창고 스크롤·커서 통과 수정 + CSP-안전 오프라인 캐싱 `z=4` 고해상도 다층 지하 던전 지도 전면 개편 + 독점 전체화면 자동 경고) — 2026-12-26

### 1. DirectComposition 오버레이 창고 마우스 휠 스크롤 먹통 · 윈도우 화살표 커서 노출 근본 수정 (`pa-compositor/src/dcomp.rs`, `pa-compositor/tests/v430_glyph_cache_bench.rs`, `test_native_sidecar_engine.py`)
- **원인**: `v4.4.0`에서 도입한 GPU DirectComposition 창(`DCompLayer`)에 `WS_EX_NOREDIRECTIONBITMAP | WS_EX_TRANSPARENT`만 지정하고 `WS_EX_LAYERED`를 생략하여, Windows `win32k`가 크로스 프로세스 `WindowFromPoint` / `WM_MOUSEWHEEL` / `WM_SETCURSOR`를 게임 창이 아닌 전체화면 `full_slot` 오버레이 HWND로 라우팅하는 현상이 발생했습니다.
- **해결 및 실증**: `ex_style`을 `WS_EX_NOACTIVATE | WS_EX_NOREDIRECTIONBITMAP | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_TOPMOST`(`0x082800A8`)로 결합해 GPU MPO/iFlip 무리디렉션 특성을 유지하면서 타 프로세스 입력을 100% 통과시켰습니다.
- Windows 11 24H2 실기 단위 테스트에서 `WindowFromPoint(220, 220) != overlay_hwnd` 통과와 동시에 데스크톱 픽셀 리드백 `RGB(255, 0, 255)`로 GPU 합성 가시성을 동시 검증했으며, `test_native_sidecar_engine.py`에도 회귀 차단을 추가했습니다.

### 2. 다층 지하 던전 지도 전면 개편 — CSP 차단 해소 · `z=4` 고해상도(`4096×4096`) · 동종 출처 오프라인 자동 캐싱 프록시 (`pa-db/src/winhttp_client.rs`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `tools/sync_dungeon_maps.py`, `games/hunger/data/dungeon_maps.json`, `web_ui/views/quests_map_view.js`, `web_ui/styles.css`)
- **원인**: `web_ui/index.html`의 보안 정책(`img-src 'self' data:; script-src 'self';`)이 외부 타일 이미지(`https://static.metaforge.app/...`)와 인라인 `onerror=`를 차단하여 지하 층 선택 시 복도 지도가 전혀 그려지지 않았습니다.
- **동종 출처 비블로킹 캐싱 프록시 (`GET /api/maps/<id>/floors/<fid>/tile/<z>/<x>_<y>.webp`)**:
  - `pa-db`에 바이너리 `winhttp_get_bytes`와 선언적 `dungeon_maps.json` 화이트리스트 검증기(`resolve_dungeon_tile_spec` — 미등록 좌표·잘못된 줌·경로 역참조 `404` 차단)를 추가했습니다.
  - 첫 조회 시 병렬 워커 스레드가 타일을 받아 `%LOCALAPPDATA%\HungerLocalAssistant\cache\dungeon_tiles\...`에 원자 저장하고, 이후 모든 조회는 디스크 캐시에서 `<0.2ms` 100% 오프라인 즉시 응답합니다(외부 CSP 완화 0건).
- **4배 선명한 `z=4` 타일 승격 & 지하 지도 UX 개편**:
  - 사를라 지하 납골당(상/중/하층 각 20타일), 자크의 별채(12타일), 어두운 숲 구덩이(상/하층 각 16타일) 전 6개 지하 층을 `z=4`(`16×16` 그리드, `4096×4096` 원본 해상도, 104타일)로 업그레이드했습니다.
  - 이미 타 층 실루엣이 내장된 타일 위에 중복으로 쌓이던 `ghostTiles`와 `loading="lazy"`·인라인 `onerror`를 제거하고, 지도 상단 1클릭 **`🗺️ 층 전환`** 탭 바, 최대 `6.5×` 줌·`4.8×` 자동 던전 확대, 지하 모드 지상 퀘스트 핀 자동 숨김(토글 가능), 층별 입구·열쇠·금고 빠른 목록 및 오프라인 캐시 완료 배지를 추가했습니다.

### 3. 독점 전체화면(`Exclusive Fullscreen`) 자동 감지 경고 (`pa-capture/src/dxgi.rs`, `pa-app/src/overlay_runtime.rs`, `web_ui/settings_drawer.js`)
- 전체 창 화면(`Borderless Windowed`)에서 `Always`/`Peek` 모두 프레임 저하가 없음을 확인한 결과를 바탕으로, 게임이 독점 전체화면으로 실행된 경우 OS 공식 `SHQueryUserNotificationState(QUNS_RUNNING_D3D_FULL_SCREEN)` + `DXGI_ERROR_ACCESS_LOST` 카운터로 감지해 인게임 1회 안내 토스트 및 웹 `⚙ 설정 · 고급` HUD 자가 프로파일러 경고 배지를 자동 표시합니다.

## v4.5.0-native (Phase 1 Strategic Blueprint: Zero-3D-Plane `Peek Mode` (`Alt+V`) + `Adaptive Performance Governor` + In-App HUD Self-Profiler + Multi-Floor TSP Route Optimizer + Zero-Server Squad `PA-ROUTE` Share Code + Extract/Death Risk Simulator & Safe-Pocket Grid Split + `BUILD_TRUST_MANIFEST.json`) — 2026-12-26

### 1. Zero-3D-Plane `Peek Mode` (`Alt+V`), `Adaptive Performance Governor` & 앱 내 HUD 자가 성능 프로파일러 (`pa-app/src/overlay_runtime.rs`, `pa-app/src/http_api.rs`, `web_ui/settings_drawer.js`)
- **3D 전투 중 상단 HUD 표시 정책 3종 (`overlay.compass_display_mode.v1`)**:
  - `always`: 기존 GPU `DirectComposition + D3D11` + `DXGI Duplication` 상시 표시
  - `peek` (**Zero-3D-Plane 피크 모드**): 평소 3D 전투 중에는 상단 HUD 창을 완전 `SW_HIDE` + 캡처 `0회`(DWM/MPO 오버레이 평면 `0개` = 프레임 손실 `0.00%`)로 슬립시키고, **`Alt + V`**(또는 웹/API `trigger_peek`) 입력 시 설정 시간(`overlay.compass_peek_sec.v1`, `2~15초`, 기본 `4초`)만 즉시 표시한 뒤 다시 자동 완전 숨김
  - `menu_only`: 3D 전투 중 나침반 캡처·오버레이 완전 `0회`, 2D 메뉴·창고·지도 전용
- **`Adaptive Performance Governor` (`CompassPerfGovernor`, `overlay.perf_governor.v1`)**:
  - 나침반 사이클 지연(`capture + detect + render + submit` EWMA)과 GPU 제출 실패를 상시 감시해 3회 연속 `>12ms` 스파이크 시 `nominal(85ms/33ms) → throttled_l1(200ms/66ms) → throttled_l2(350ms/100ms)`로 자동 절전하고, 정상 지연(`<6ms`) 4회 연속 확인 시 자동 복구합니다(진단 A/B 모드에서는 원시 성능 측정을 위해 `nominal` 고정).
- **앱 내 HUD 자가 성능 투명성 프로파일러 (`web_ui/settings_drawer.js`, `/api/diagnostics/hud`)**:
  - `⚙ 설정 · 고급`에서 `compositor_backend`·`capture_backend`·`governor_state`·`compass_poll_ms`·`compass_ema_total_us`·단계별 `µs`·DXGI 생략 횟수를 실시간 조회하고, 5종 A/B 모드(`full`/`off`/`capture_only`/`render_only`/`compass_only`) 1클릭 전환·피크 깨우기·카운터 초기화·PresentMon 대조용 타임스탬프 JSON 복사를 지원합니다.

### 2. 다층 던전 연동 최단 동선 최적화 (Floor-Aware TSP) & 서버 없는 스쿼드 `PA-ROUTE` 공유 코드 (`pa-db/src/logistics_extra.rs`, `pa-app/src/http_api.rs`, `web_ui/item_locations_ui.js`, `web_ui/api.js`)
- **다층-인식 최단 파밍 동선 솔버 (`POST /api/maps/<map_id>/optimize-route`)**:
  - 선택한 다중 노드(퀘스트·누적 아이템 핫스팟·던전 열쇠 스폰·북마크)를 **던전 입구(`entrance`) 경유 및 층 이동 패널티(`+85m/층`)**를 반영한 다중 시드 Nearest-Neighbor + 2-Opt TSP로 최단 정렬(100% 게임 비종속 · `GameSpec.rules.map_scale_meters` 및 `dungeon_maps.json` 선언적 참조)하고, 마지막 거점 기준 최단 비전투 탈출구(`recommended_extract`)를 자동 연결해 1클릭으로 HUD 경유지(`①→②→③→🏁탈출`)에 반영합니다.
- **로그인·서버 없는 스쿼드 루트 공유 코드 (`PA-ROUTE:v1:...`)**:
  - 선택 바구니의 다층 노드 목록을 Base64URL 1줄 코드로 복사해 디스코드 등으로 공유하고, 파티원이 `📥 스쿼드 코드`로 붙여넣어 자신의 지도에 즉시 합산·최단 동선 최적화할 수 있습니다.

### 3. 탈출 vs 사망 리스크 시뮬레이터 & 순수 Rust 금고(`safe_pocket`) 격자 분리 (`pa-db/src/logistics_extra.rs`, `pa-vision/src/grid.rs`, `web_ui/views/stash_view.js`)
- **폐루프 탈출·사망 시나리오 예측 (`GET /api/triage` → `scenario_forecast`)**:
  - `4.2.1` 정밀 감사 보고서 07절의 핵심 제안 구현: **`on_extract`**(총 확보 가치 + 이번 탈출로 새로 충족되어 다음 브리핑에서 자동 소거될 의뢰 목록), **`on_death`**(게임 팩 `death_safe_pocket_behavior` 기반 일반 가방 손실액·위험 노출 퀘스트/잠금 품목·금고 보존 가치·사망 후에도 유지되는 의뢰), **`move_to_safe_pocket_recommendations`**(금고로 옮길 때 리스크 절감 효과가 가장 큰 상위 5품목 및 구체적 사유)를 웹 `창고 & 루팅` 귀환 정산 패널에 실시간 표시합니다.
- **순수 Rust 금고(`safe_pocket`) 격자 시각 분리 (`pa-vision/src/grid.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - `detect_inventory_grids`가 일반 가방 하단 자물쇠 금고 슬롯 행을 별도 `region = "safe_pocket"` (`safe_pocket_used` / `safe_pocket_capacity`)으로 분리 검출합니다(`test_detect_inventory_grids_separates_safe_pocket_from_bag` 통과).

### 4. 비난독화 투명 배포 매니페스트 (`build_tools/build_native_exe.py`)
- 안티치트 오탐 위험이 있는 패킹/난독화 대신 표준 Rust 단일 실행파일 배포 투명성을 검증할 수 있도록 매 빌드 시 SHA-256, 용량, 비개입·비전투 선언 및 활성 백엔드 목록을 담은 **`dist/BUILD_TRUST_MANIFEST.json`**을 자동 생성합니다.

## v4.4.0-native (GPU `DirectComposition + D3D11` & `DXGI Desktop Duplication` Top HUD Lag Elimination + Multi-Floor Dungeon Maps [Undercroft 4-Floor / Jacques Folly / The Pit] & Key Spawns + Cumulative Multi-Item Node Search & Batch Pinning) — 2026-12-26

### 1. 상단 방향 HUD(`compass_hud`) 렉 근본 해결 — GPU DirectComposition + D3D11 + DXGI Duplication 엔진 업그레이드 (`pa-compositor`, `pa-capture`, `pa-app`, `web_ui/settings_drawer.js`)
- **GPU DirectComposition + D3D11 Flip-Model 합성기 (`pa-compositor/src/dcomp.rs`, `pa-compositor/src/lib.rs`)**:
  - Windows 10/11에서 `WS_EX_LAYERED` + `UpdateLayeredWindow`의 GDI 리디렉션 비트맵이 UE5 DX12 게임 위의 **Hardware MPO / Independent Flip을 강등**시켜 상단 HUD가 켜질 때마다 스터터를 유발하던 구조적 한계를 해결했습니다.
  - `WS_EX_NOREDIRECTIONBITMAP` 창 위에 `D3D11CreateDevice` + `DCompositionCreateDevice` + `CreateSwapChainForComposition`(`DXGI_FORMAT_B8G8R8A8_UNORM`, `DXGI_SWAP_EFFECT_FLIP_DISCARD`, `DXGI_ALPHA_MODE_PREMULTIPLIED`)을 바인딩해 `Present(0, 0)` + `Commit()`(VSync 블로킹 없음)으로 직접 GPU 합성합니다(실측 웜 Present `320×44`: **`p50 = 131 µs`**, `p95 = 321 µs`; 호환성 문제 시 기존 GDI `UpdateLayeredWindow`로 자동 무중단 폴백).
  - `overlay.compositor_backend.v1`(`auto` | `dcomp_d3d11` | `gdi_layered`) 설정으로 런타임 동적 전환을 지원합니다.
- **GPU DXGI Desktop Duplication 소형 ROI 캡처 (`pa-capture/src/dxgi.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - 3D 나침반 전용 워커(`pa-phase-c-compass`)가 `GDI GetDC(0) + BitBlt`(DX12→GDI 동기화 플러시 유발) 대신 `IDXGIOutput1::DuplicateOutput` + `CopySubresourceRegion`으로 상단 나침반 스트립(`883×86` = `303 KB`)만 GPU 스테이징 텍스처로 복사합니다.
  - `DXGI_ERROR_WAIT_TIMEOUT` 시 `0` GPU 복사로 즉시 스킵(`compass_dxgi_unchanged_skips`)하고, Alt-Tab/해상도 전환 등 `DXGI_ERROR_ACCESS_LOST` 발생 시 자동 복구하며 `overlay.capture_backend.v1`(`auto` | `dxgi_duplication` | `gdi_bitblt`)로 A/B 비교가 가능합니다.
- **3D 유휴 `AutoMap` `BitBlt` 제거 & 30Hz 나침반 페이스 캡 (`pa-app/src/overlay_runtime.rs`, `pa-app/src/http_api.rs`)**:
  - 순수 3D 전투 중(`!cursor_vis && !cur_map_vis && !m_probe_active`) 불필요하게 돌던 `750ms` 주기 `AutoMap` `BitBlt` 프로브를 완전 차단했습니다.
  - 기존 `12ms`(83 Hz) 지수 꼬리 업로드 폭주를 **`33ms`(~30 Hz) 페이스 캡 + `2px` 수평 양자화 + `16ms` 유휴 슬립**으로 제한하고, `/api/diagnostics/hud`에 `compositor_backend`, `capture_backend`, `compass_dxgi_unchanged_skips`, `compass_rate_limited_skips` 지표를 추가했습니다.

### 2. 다층(층별) 던전 지도 & MetaForge + HUNGER Companion 입구·내부 열쇠 스폰 통합 (`tools/sync_dungeon_maps.py`, `core/metaforge_collector.py`, `games/hunger/data/dungeon_maps.json`, `games/hunger/data/item_locations.json`, `pa-db`, `core/item_locations.py`, `Database/00_HungerAssistant_Schema_Master.sql`, `web_ui/views/quests_map_view.js`)
- **MetaForge `zlayers` 비트마스크 버그 수정 및 3대 던전 전수 수집 (`tools/sync_dungeon_maps.py`, `core/metaforge_collector.py`)**:
  - MetaForge `p[5]` 0-기반 층 인덱스가 누락 시 `1`로 잘못 치환돼 지상 핀과 지하 상층/자크 별채 619핀이 섞이던 버그를 `1 << floor_idx`로 교정하고, 비전투(몬스터/보스 0건) 전술 마커만 수집해 선언적 `games/hunger/data/dungeon_maps.json`을 생성했습니다.
  - **사를라 농장 — 지하 납골당 (`The Undercroft`)**: **4층**(`지상` · `Undercroft upper` · `Undercroft middle` · `Undercroft lower`), 비전투 84핀, **내부 `Bishop's Crypt Key` 스폰 6곳**(Companion 3D Z고도 매핑: 상층 2 · 중층 3 · 하층 1), `Undercroft Key` 입구, `Bishop's Crypt` 전설 금고, 승강기/파괴벽/던전 퀘스트 및 검증된 MetaForge `z=3` WebP 타일(6매/층) + 오프라인 SVG 통로 백업.
  - **자크 다리 — 자크의 별채 (`Jacques Folly`)**: **2층**(`지상` · `별채 내부`), 75핀, 내부 열쇠 스폰 **9곳**(`Bloodbox Key` ×4 · `Bloodrooms Key` ×5), `Jacques Folly Key` 입구 3곳, `Bloodbox` 금고.
  - **어두운 숲 — 구덩이 (`The Pit`)**: **3층**(`지상` · `구덩이 상층` · `구덩이 하층`), 52핀, 내부 열쇠 스폰 **5곳**(`Ambrose's Tithe Key` ×1 · `Gold Key` ×4), `The Pit Key` 입구 2곳, `Ambrose's Tithe` 금고.
  - `games/hunger/data/item_locations.json`에 `key_spawn` 5개 출처와 층별(`floor_id`) 던전 열쇠 스폰 20곳을 추가하고 `HA_ItemDropSource`·`HA_ItemSpawnPoint`(`floor_id`, `source_kind='key_spawn'`) 스키마를 Rust(`pa-db`)·Python(`core/item_locations.py`)·마스터 SQL에 동기화했습니다.
- **웹 지도 층별 전환 UI (`web_ui/views/quests_map_view.js`, `web_ui/styles.css`, `pa-app/src/http_api.rs`)**:
  - 우측 상단 MetaForge 스타일 플로팅 층 선택 드롭다운 + 1클릭 **`🔍 던전 확대`**(`box_norm` 자동 줌/센터링), 지하 선택 시 지상 지도 자동 감광(`dimmed-for-dungeon`) + 타 층 반투명 고스트 + 활성 층 타일(로컬 PNG → MetaForge `z=3` WebP → 오프라인 SVG 폴백) 렌더링, 7종 던전 전술 레이어 토글(`🚪 입구` · `🔑 열쇠 스폰` · `👑 전설 금고` · `⇅ 층 이동` · `📜 던전 퀘스트` · `🔒 잠금문` · `📦 고가 상자`) 및 `GET /api/maps/<id>/floors/<floor_id>/image` 라우트를 구현했습니다.

### 3. 누적 다중 아이템 노드 검색 & 다중 노드 일괄 핑 선택 바구니 (`pa-db/src/logistics_extra.rs`, `pa-app/src/http_api.rs`, `web_ui/item_locations_ui.js`, `web_ui/app.js`, `web_ui/api.js`)
- **네이티브 `pa-db` 컨테이너 조인 스폰 & 핫스팟 엔진 복구 (`pa-db/src/logistics_extra.rs`)**:
  - 기존 `get_map_item_spawns_json`이 직접 스폰(`item_id = ?`)만 조회해 컨테이너 드롭 아이템과 `H1~H4` 핫스팟이 누락되던 문제를 해결해, 직접 스폰(채집·루즈·열쇠)과 `HA_ItemDropSource` 조인 컨테이너 스폰을 함께 반환하고 반경 `0.068` 밀집 핫스팟(`H1~H4`, 랜드마크·층 라벨 포함) 및 `search_location_items_json`(`name_ko`, `total_spots`, `max_drop_chance_pct`)을 완비했습니다.
- **누적 다중 아이템 레이어 & 다중 노드 일괄 핑 (`POST /api/maps/temp-bookmarks/batch`, `POST /api/maps/bookmarks/batch`)**:
  - 단일 `mapLootItemId`를 8색 구분 누적 **`state.mapLootLayers`**로 확장해 여러 아이템을 검색하며 계속 `+ 추가` / `+ 상위 3종 한번에 추가` / `⚡ 전체 핫스팟 일괄 핑`할 수 있습니다.
  - 지도의 개별 스폰 점, `H1~H4` 핫스팟 배지, 던전 전술 핀(`Shift+클릭` 또는 상세 카드 `[+ 선택 바구니]`)을 연속 클릭해 **`state.selectedMapNodes`** 바구니에 모은 뒤, **`◈ 선택 N개 → HUD 임시 핑 일괄 추가`**(근접 중복 좌표 자동 제거) 또는 **`★ 영구 북마크 일괄 저장`**으로 한 번에 반영합니다.

## v4.3.2-native (`4.3.1` Audit Full P0·P1·P2 Counterexample Resolution: Cross-Profile/Revision Undo Isolation + Atomic Raid Undo + `price=0` Preservation + Per-Raid `settlement_id` + Strict Backup/Mixed-DB Guards + Map/Compass Edge Cases + `shift4` `64/64` + Unified Capability Gate) — 2026-12-26

### `HUNGER-4.3.1-review` 재평가 반례 전수 해결 (P0 5건 · P1 5건 · P2 3건)
- **1. [P0 `#01`] 프로필·게임·기준 버전(`expected_revision`) 검증 확대 및 원자적 원정 정산 취소(`POST /api/triage/undo`) 분리 (`pa-db/src/store.rs`, `pa-db/src/logistics_extra.rs`, `pa-app/src/http_api.rs`, `web_ui/api.js`, `web_ui/views/stash_view.js`)**:
  - `validate_mutation_context`에 `expected_revision` 대조(`current_db_revision()`)를 추가해 `PATCH /api/items/:id/stock`·`/pref`, `POST /api/stash/sync-commit`·`/sync-undo`, `POST /api/triage/deposit`·`/settle`·`/undo` 전 쓰기·취소 경로에서 불일치 시 `409 Conflict`로 차단합니다.
  - `undo_stash_sync_checked`는 `source = 'screen'`(`F4` 창고 스캔)으로만 제한하여 원정 정산의 창고만 절반 되돌리고 가방을 유실하던 버그를 제거했고, 탈출·사망·반출 전용 LIFO 스냅샷(`stash.raid_undo_log.p{pid}.v1`) 기반 `POST /api/triage/undo`(`↩ 원정 정산 되돌리기`)가 창고·가방·금고·`HA_raids` 레코드를 단일 트랜잭션으로 동시 복구합니다(웹 버튼 이름도 `스캔 반영`/`스캔 되돌리기`와 `↩ 원정 정산 되돌리기`로 분리).
- **2. [P0 `#02`] 의도적 수동 `price = 0` 보존 (`pa-db/src/store.rs`)**:
  - `seed_starter_items_if_empty`에 1회성 치유 플래그(`starter_catalog.repaired_v43.v1`)와 구버전 미초기화 시그니처(`price=0 AND stack<=1 AND tier=''`) 조건을 도입해 `v4.0~4.2.1` 누락 DB는 자동 복구하면서도 사용자가 의도적으로 지정한 `price=0`(예: `stack=5, tier='custom'`)은 재개방 시 절대 덮어쓰지 않습니다.
- **3. [P0 `#05`] 원정별 고유 `settlement_id` 발급 및 `deposit_keep_only` 잉여 수량 보호 (`pa-db/src/logistics_extra.rs`, `web_ui/views/stash_view.js`)**:
  - 웹 `stash_view.js`의 가방 서명 기반 결정론적 `settlement_id`를 원정 클릭당 고유 UUID/난수(`acquireSettlementId`, 일시 네트워크 오류 재시도 시에만 재사용)로 교체해 같은 가방 구성으로 치른 두 번째 원정이 중복 처리로 사라지던 버그를 해결했고, `settle_raid_outcome_checked` 첫 응답에도 `raid_id` 및 `raid` 객체를 반환합니다.
  - `deposit_keep_only: true` 시 `clear_surplus_as_sold`가 명시되지 않으면 보관 수량만 창고로 옮기고 판매 가능 잉여는 가방에 그대로 유지(`remaining_in_bag_units` 반환)하여 앱 재고에서 임의 소실되지 않도록 개선했습니다.
- **4. [P0 `#07, #08`] 불완전 `replace` 백업 차단 · `HA_UserObjectiveProgress` 왕복 복원 · 미소유 혼합 게임 DB 거부 (`pa-db/src/logistics_extra.rs`, `pa-db/src/store.rs`)**:
  - `replace` 백업은 필수 섹션(`profiles` 비어있지 않음 + `stash_inventory` + `profile_preferences` + `quest_progress`)이 하나라도 누락되면 사전 백업이나 삭제 전에 `400`으로 거부합니다.
  - 개인 백업 내보내기/복원에 `HA_UserObjectiveProgress`, `HA_EquipmentChecklist`, `HA_CustomItem`, `HA_CosmeticSchema`/`HA_CosmeticRequirement`를 포함해 전 항목 무손실 왕복 복원을 보장합니다.
  - `verify_db_game_ownership`에서 `db.owner_game_id`가 없는 DB가 타 게임 시드 품목을 하나라도 포함하면(`mixed421.sqlite3`처럼 양 게임 혼재 포함) 쓰기 개방을 즉시 거부합니다.
- **5. [P1 `#10, #11, #12, #14, #15`] 지도·나침반·진단·아이콘 매처·단일 팩 스모크·스킬 정합 (`pa-vision`, `pa-app`, `.agents/skills/*`)**:
  - **지도 감지·자동 닫힘 (`#11`)**: `parchment_roi_warmth_ratio`·`central_parchment_warmth_ratio`에 세피아 채도 조건(`r - b >= 8 && g >= b + 2`)을 적용해 무채색 회색(`101/102/128/245`)을 `0.00`으로 기각하고, 지도 열림 중 `warmth < 0.16` 또는 `map_miss_streak > 0`이면 정적 화면 스킵을 우회해 어두운 비지도 화면에서 3회 만에 정상 자동 닫힘되도록 수정했습니다. `map_hover` 영역 마스킹, `2.5s` 저빈도 외곽 확인, 마스킹 과다 패치 안정화, 업로드 성공 확인 후 시그니처/카운터 커밋, 전 닫기 경로 공통 초기화 및 `map_session_gen` 지연 응답 폐기를 적용했습니다.
  - **나침반 포커스 복귀·만료 페이드·위치 TTL·진단 모드 (`#10, #11, #12`)**: 포커스 이탈/지도 진입 시 `last_compass_visual_key = None` 및 `compass_layer_shown = false` 이중 초기화로 같은 각도 복귀 시 숨김 잔존 위험을 제거했고, `0.9s~1.8s` 만료 직전 투명도 페이드(`148`) 및 DB 무변경 시간 경과 위치 TTL 만료(`expire_player_pos_if_stale`)를 추가했습니다. `render_only`는 `24°/s` 연속 회전 시퀀스를 재생하고, `capture_only`/`compass_only`/`render_only`는 지도 탐색을 격리·종료하며 `/api/diagnostics/hud` `reset_counters`가 모든 신규 지도·매처 카운터를 초기화합니다.
  - **아이콘 매처 `shift4` `64/64` (`#14`) & 스킬/스모크 (`#15`)**: `matcher.rs`에 신뢰 마진 기반 3차 `(±4, 0)/(0, ±4)` 시프트 보정과 `0.92` 동일 실루엣 색차 조기차단을 적용해 64도형 `shift4` **`64/64`**(`novel_fa=0/64`, `tint_fa=0/64`)을 달성했습니다. `--smoke-test`의 팩 수 하한을 `>= 3`에서 `>= 1`로 일반화하고, `compass.rs` 주석(`~1.55 ms`)과 `hunger-vision-and-perf-bench`·`hunger-data-and-seed-sync` 스킬 2종을 현행 코드에 맞췄습니다.
- **6. [P2 `#16, #17, #18`] 멀티게임 지원 기능 단일 게이트 · 비캐릭터/비금고 문구 정리 · `tarkov` 자동화 완주 E2E (`pa-db/src/game_pack.rs`, `pa-app/src/http_api.rs`, `web_ui/*`)**:
  - `GameSpec::supports`로 `/api/briefing`, `/api/growth*`, `/api/maps/*`, `/api/professions*`, `/api/cosmetics*` 미지원 요청을 서버에서 `403`(`supported: false`)으로 차단하고, 비금고 게임의 0 초과 `safe_pocket` 입력을 `400`으로 거부합니다.
  - `web_ui/app.js`의 사이드바, `switchView`, 숫자키 `1–4`를 `visibleNavItems()`/`isViewAllowed()` 단일 게이트로 통합해 `tarkov`에서 `1`/`4` 키로 숨겨진 브리핑·성장 탭이 열리던 문제를 차단했고, 비캐릭터/비금고 게임의 드롭다운·금고 문구·고정 통화/지역명을 제거했습니다.
  - `tarkov` 격리 자동화 완주 시나리오(팩 기동 → 획득 → 사망 `keep_in_pocket` → 정산 취소 → 탈출 → 백업/교체 복원 → `403` 게이트)를 Rust/HTTP 회귀 테스트에 고정했습니다.

## v4.3.1-native (Map HUD Frame-Drop Root-Cause Fix: Zero-`WDA_EXCLUDE` 3-Layer Tight BBox + `0.10MB` Static Motion Gate + Zero-Upload Drag `MoveLayer`) — 2026-12-26

### 실게임 지도 HUD(`M`/`]`) 활성화 시 프레임 저하 4대 근본 원인 해결 (`pa-app/src/overlay_runtime.rs`, `pa-vision/src/map_detect.rs`)
- **1. 정적 지도 열람 중 `18.2Hz`(`55ms`) `1920×1080`(`6.22MB`) 전체 화면 캡처 폭주 제거**: 실기 텔레메트리에서 확인된 `map_full_captures: 500` 원인을 해결했습니다. `DirectDibCapturer::capture_bgr_into`로 캡처 힙 할당을 `0`으로 제거하고, 지도가 잠금 표시 중일 때는 `240×140`(`0.10MB`, 62배 경량) 중앙 양피지 변화 게이트(`140ms → 정지 시 360ms`)만 검사해 휠 줌·드래그 해제·지도 닫힘 시에만 1회 전체 캡처로 승격합니다.
- **2. Windows 11 DWM `WDA_EXCLUDEFROMCAPTURE(0x11)` 보호 재합성 스톨(`14.4ms`) 원천 제거**: 실기 텔레메트리의 `compass_capture_us: 14,424µs` 및 지도 오픈 시 DWM 강등 원인이었던 `map_pins`(`1920×1080`)의 `AffinityPolicy::Exclude`를 `AffinityPolicy::None`(`WDA_NONE = 0`)으로, `hotkey_hud`를 `AffinityPolicy::AutoDisjoint`로 전환했습니다. 동시에 `detect_map_view_tracked_masked`가 그려진 핀·빨간 핑·범례 영역(`overlay_mask_rects`)을 2D FFT·`3×3` 그리드·붉은 플레이어 화살표 검출에서 마스킹해 `WDA_NONE` 상태에서도 자가 오인식 `0건`을 보장합니다.
- **3. 3레이어 타이트 바운딩 박스 분리 · `GlyphMaskCache` · 드래그 무업로드 `MoveLayer`**: 지도 오버레이를 `map_status`(`~380×24` 우상단 범례) · `map_hover`(`336×72` 핀 상세 카드) · `map_pins`(표시 핀 최소 바운딩 박스) 3개 경량 레이어로 분리하고 재사용 캔버스 + `GlyphMaskCache`를 적용해 핀 호버 시 `8.29MB` 풀스크린 재도장/업로드를 `0회`로 없앴습니다. 좌클릭 드래그 중에는 `compositor.move_layer`(`0.02ms`, 업로드 `0 bytes`)로 즉시 평행이동하고, 정지 상태의 100Hz JSON 클론 및 O(N²) 핀 분산 재계산을 캐싱으로 제거했습니다.
- **4. HUD 진단 텔레메트리 확장 (`/api/diagnostics/hud`)**: `map_patch_probes`, `map_pins_uploads`, `map_pins_render_us`, `map_pins_submit_us`, `map_drag_moves` 지표를 추가해 실게임 중 지도 캡처·업로드 빈도를 즉시 검증할 수 있습니다.

## v4.3.0-native (`4.2.1` Full Audit P0·P1·P2 18-Item Resolution & Overwolf-Style Compass/HUD Optimization) — 2026-12-26

### `HUNGER-4.2.1-review`(18건 로드맵) 및 `HUNGER-4.2.1-HUD-overwolf` 기술 감사 전 항목 해결: P0 DB 무결성·프로필 `409` 보호·원정 `settlement_id` 멱등성·백업 안전성 8건 복구, `5,001`품목 페이징 `83~90%` 가속(`5.5~9.4ms`), 나침반 전용 스레드 분리·`GlyphMaskCache`·동일 프레임 `UpdateLayeredWindow` 생략·미표시 지도 `0.17MB` ROI(`9.3µs`), 동형 이색 아이콘 오인식 `0/64`, 선언적 `GameSpec.rules` 완전 게임 비종속화
- **1. [P0 `#01~#08`] DB 무결성 · 원자적 트랜잭션 · 귀환 정산 보호 · 백업 및 멀티게임 경계 완전 복구 (`pa-db/src/store.rs`, `pa-db/src/logistics_extra.rs`, `pa-db/src/recommend.rs`, `pa-app/src/http_api.rs`)**:
  - **신규 DB 시드 가격·스택·티어 적재 및 구버전 자동 치유 (`#02`)**: `starter_items.json`의 `base_price`/`max_stack`/`tier` 키를 모두 인식해 신규 DB 생성 시 3개 게임 팩(`hunger` 24종, `tarkov` 3종, `tactical_fps` 2종) **`29/29` 전 품목 양수 가격**을 적재하며, 구버전 `v4.0~4.2.1`에서 `price=0`으로 초기화된 시드 행은 사용자 수정가를 보존한 채 자동 복구하고 레거시 nullable `items.tier = NULL` 행도 누락 없이 로드합니다.
  - **보호 대상 판매 오추천 제거 및 웹 귀환 정산 스키마 통합 (`#03`)**: `build_triage_json`이 `evaluate_item`의 `safe_dispose_qty`를 단일 기준으로 사용하도록 일원화해 `stash=0, bag=3, personal_target=3` 상황에서 보호 대상 3개가 판매 후보로 잘못 분류되던 오류를 해결(`safe_sell = []`, `est_sell_total = 0`, `keep_store = 1`)하고, 웹 `stash_view.js`가 참조하는 `buckets`/`counts`/`bag_item_types`/`safe_pocket_total_units` 계약을 동시에 제공합니다.
  - **타 프로필·타 게임 지연 요청 `409 Conflict` 침범 차단 (`#01`)**: `PATCH /api/items/<id>/stock`·`/pref`, `POST /api/triage/deposit`·`/api/triage/settle`, `POST /api/stash/sync-commit`·`/sync-undo` 전반에 `expected_profile_id`·`expected_game_id`·`expected_triage_signature` 검증을 강제하고 웹 `app.js`·`stash_view.js`가 요청 시작 시점의 프로필/서명을 고정 캡처해 전달함으로써, 프로필 전환 직후 도착한 이전 캐릭터의 사망 정산이나 재고 저장이 새 캐릭터의 가방을 삭제하지 못하도록 원천 차단했습니다.
  - **단일 SQLite 트랜잭션 원자성 및 사전 입력 검증 (`#04`)**: 복합 `/stock`(창고+가방+안전포켓+목표+잠금+제작법) 저장과 `commit_stash_sync`·`undo_stash_sync` 전체를 사전 음수/존재 검증(`400`/`404`) 및 에러 전파(`?`) 단일 트랜잭션으로 묶어 트리거나 중간 쓰기 실패 시 부분 반영이 절대 남지 않습니다.
  - **`F4` 창고 동기화·되돌리기 수동 편집 충돌 보호 (`#06`)**: 스캔 시점의 DB 기준 수량(`baseline_qty`)을 함께 기록해 스캔 이후 사용자가 수동 편집한 품목은 커밋 및 되돌리기 시 덮어쓰지 않고 `held_conflicts`(`held_count`)로 안전 보류합니다.
  - **원정 정산 `settlement_id` 멱등성 및 유효성 검증 (`#05`)**: `HA_raids.settlement_id` 부분 유니크 인덱스(`WHERE settlement_id != ''`)를 도입해 동일한 정산 요청이 중복 전송되어도 원정 기록 1건과 재고 이동 1회만 수행(`idempotent_replay: true`)하며, `"미확인"` 등 허용되지 않은 `outcome`은 `400 BadRequest`로 즉시 거부합니다.
  - **개인 백업 완전성·타 게임 차단 및 온라인 일관성 스냅샷 (`#07`)**: 백업 내보내기/복원에 `safe_pocket`과 레거시 `play_assistant.personal_backup.v1`(`tables`) 호환을 완비하고, 타 게임(`game_id` 불일치) 백업은 `merge`/`replace` 모두 `400`으로 차단하며, 복원 직전 파일 단순 복사가 아닌 SQLite Online Backup API(`rusqlite::backup::Backup`)로 테이블 무결성이 검증된 `.bak_before_import_*`를 생성합니다.
  - **게임별 DB 소유권 격리 및 스키마 패리티 (`#08`)**: 미등록 `--game` 실행 시 `"hunger"`로 조용히 폴백하지 않고 즉시 비정상 종료하며, `HA_AppSetting('db.owner_game_id')`(및 구버전 시드 ID 교차 대조)로 타 게임 DB 마운트를 차단하고 `HA_SchemaMigration`·`HA_AppSetting`·`HA_EquipmentChecklist`·`HA_ItemDropSource`(`AUTOINCREMENT` + 복합 `UNIQUE`)·`HA_V_ItemBestDropSource` DDL 패리티를 맞췄습니다.
- **2. [P1 `#09~#12, #14`] `5,001`품목 페이징 가속 · Overwolf식 나침반/HUD 최적화 · 정직한 내 위치 표기 & 전경 색차 아이콘 매칭 (`pa-db/src/store.rs`, `pa-vision/src/compass.rs`, `pa-compositor/src/canvas.rs`, `pa-compositor/src/lib.rs`, `pa-vision/src/matcher.rs`, `pa-vision/src/map_detect.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - **대용량 품목 지연 슬라이스 직렬화 (`#09`)**: `GET /api/items` 및 `/api/equipment`에 `offset` 페이지네이션을 연결하고 요청 페이지 슬라이스만 JSON 직렬화하여 `5,001`개 품목 조회 시간을 **`53.67ms → p50 5.54~9.40ms`(`-82.5% ~ -89.7%`)**로 단축했습니다.
  - **나침반 검출 알고리즘 가속 및 `GlyphMaskCache`·동일 프레임 렌더링 생략 (`#10`)**: `[f32; 8]` 픽셀 패킹 템플릿과 유효 시야각 투표 범위 제한으로 288각도 전수 일치(`max_err = 0.50°`)를 유지한 채 검출 시간을 **`p50 2.40ms`(`-62.9%`)**로 줄였고, `GdiFlush()`가 보강된 `GlyphMaskCache`(최대 512엔트리)와 `NativeCanvas::resize_or_clear` 재사용으로 5마커 HUD 렌더링을 **`p50 0.201ms`**(직접 GDI 렌더링 대비 36회전 프레임 **픽셀 불일치 `0건`**)로 줄였습니다. 또한 양자화된 표시 상태가 동일할 때는 `UpdateLayeredWindow`를 생략(`compass_skipped_unchanged`)하고 시야(`±72°`) 내 마커가 0개이거나 방위각이 만료(`>1.8s`)되면 `SW_HIDE`로 전환하며 `NativeCompositor::set_visible`의 중복 `ShowWindow` 호출을 제거했습니다.
  - **나침반 전용 스레드 분리 · 미표시 지도 `0.17MB` 지시자 ROI · HUD A/B 진단 API (`#11`)**: 무거운 지도 FFT/슬롯/WinRT OCR 워커(`pa-phase-c-vision`)와 분리된 전용 저지연 나침반 스레드(`pa-phase-c-compass`)를 신설하고, 지도가 닫혀 있을 때는 `1080p` 전체 화면(`6.22MB`) 대신 중앙 `320×180`(`0.17MB`, `9.3µs`) 양피지 지시자 ROI만 검사합니다. `GET/POST /api/diagnostics/hud`에서 단계별 `µs` 지연과 5종 A/B 모드(`full`/`off`/`compass_only`/`capture_only`/`render_only`)를 실시간 제어할 수 있습니다.
  - **미확인 내 위치 가짜 방위/거리 제거 (`#12`)**: 지도를 열어 붉은 플레이어 화살표를 관측하기 전에는 `(0.5, 0.5)` 중앙 좌표를 임의 대입해 허위 방위각·거리를 만들지 않고 `"내 위치 미확인(M 지도)"` 알약만 정직하게 안내합니다.
  - **아이콘 매처 전경 색차 분리 및 2단계 정렬 탐색 (`#14`)**: `exposure_chroma_diff`에 전경 픽셀 분리 색차 검증(`fg_spread`)과 4방향 우선 시프트 재시도·고상관 색차 기각 시 불필요 시프트 생략을 추가해 64도형 벤치마크에서 `4px` 이동 `63/64`, 암부/명부 `64/64`를 유지하면서 **미학습 도형 오인식 `0/64` 및 동형 색조 변형(`tint`) 오인식 `0/64`**을 달성했습니다.
- **3. [P1 `#13, #15` & P2 `#16~#17`] `1366×768` 웹 초기 뷰 정리 · 안전 허브 즉시 전환 · 선언적 `GameSpec.rules` 및 안티그라비티 스킬 현행화 (`web_ui/*`, `games/*/game_spec.json`, `pa-db/src/game_pack.rs`, `.agents/*`)**:
  - `quests_map_view.js`에서 진행 중 의뢰와 NPC별 다음 1단계만 기본 노출하고 후속 체인은 `<details>`로 접었으며, `growth_view.js`에서 현재 아키타입·즉시 투자 순서를 상단에 두고 5아키타입 비교 및 6필수코어 수동 스테퍼를 `<details>`로 정리했습니다.
  - `/api/hub/acknowledge` 호출만으로 런타임 활성 게임 스토어와 `launcher_config.json`이 즉시 전환되도록 일원화하고, 캐릭터·안전 포켓·사망 정산·지도 축척 규칙을 `GameSpec.rules`로 완전 분리해 `native_engine/` 내 `"gabriel"` 등 특정 게임 상수를 `0건`으로 제거했습니다(`test_native_sidecar_engine.py` 자동 검증 등록).
  - `.agents/rules/architecture-and-safety.md`와 4개 `SKILL.md`를 순수 네이티브 `v4.3.0-native` 빌드·`<15ms` 숨김 게이트·무네트워크 오프라인 검증 기준에 맞춰 현행화했습니다.

## v4.2.1-native (Live 5-Bug Fix: `F5` Quest OCR Recovery, Zero Dual-Monitor Flicker & `Alt+X` Ping Delete, Profile Deletion, `검술 1/1` Mastery Persistence & `<10ms` Non-Blocking Vision Architecture) — 2026-12-25

### 실게임 5대 불편·오류 근본 해결: `F5`/웹 퀘스트 스캔 완전 복구(일지 `5/5` · 추적기 `4/4`), 듀얼 모니터 오버레이 켜짐/꺼짐 제거·어두운 확대 지도 자동 오픈·`Alt+X` 핑 삭제 복구, 캐릭터 프로필 삭제 UI/API, 숙련 `검술 1/1` 인식·단조 영구 보존·양방향 즉시 동기화 및 `100Hz`(`<10ms`) 입력/비전 스레드 완전 분리
- **1. `F5` 및 웹 `[F5 퀘스트 동기화]` 퀘스트 스캔 완전 복구 (`pa-vision/src/quest_scan.rs`, `games/hunger/data/quest_chains.json`, `pa-db/src/logistics_extra.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - 웹 `app.js`가 참조하는 `ok`·`message` 필드를 `NativeQuestSyncResult`에 정합해 성공 토스트가 빈 문자열·에러 스타일로 뜨던 문제를 해결했습니다.
  - 기존 아이템 태그 퀘스트 위주로만 구성돼 비품목·별칭 의뢰를 놓치던 카탈로그를 **`QuestScanCatalog::from_store`(스토리 체인 `title_ko_patch`/`title_ko_companion` + 선언적 패치 별칭 35종/`npc_synonyms` + 원정 지도 핀 152곳 + `settings['quest_titles']` 공식 `Game.locres` 99쌍 + `HA_CanonicalDictionary` 중복 병합 + `metaforge_intel.sqlite3` `HA_MF_Quest` 99종)**로 확장했습니다.
  - 일지(`일지`) 좌측 어두운 카드에서 우측 모래시계·난이도 아이콘을 제외한 좌측 `76%` 텍스트 영역만 분리해 `p10..p99.5` 명암 스트레칭 반전 `3×` OCR을 수행(실제 일지 스크린샷 `5/5` 100% 매칭: `꼭 필요한 것들`·`롱 보이`·`피부 아래`·`무장`·`애들 장난`)하고, 야외 우측 추적기(`우측 추적기`)에는 적분 배경 기반 흰색 획 추출 필터(`ocr_white_hud_text_lines`, 바위·수풀 배경 노이즈 제거)와 `12.23` 시간제한 일퀘 말머리 제거(`strip_tracker_timed_prefix`) 및 열린 괄호 다음 행 목표문 병합 차단(`rejoin_wrapped_bilingual`)을 적용했습니다(실제 FHD 우측 추적기 `4/4` 100% 매칭). 또한 이전 주기에 완료했던 일일/주간/반복 의뢰가 재수락될 때 `apply_scanned_quests_batch`가 즉시 `in_progress`로 재활성화합니다.
- **2. 오버레이 켜짐/꺼짐 깜빡임 제거 · 지도 자동 표시 복구 · `Alt + X` 지도 핑 삭제 수정 (`pa-vision/src/ops.rs`, `pa-vision/src/map_detect.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - **`Alt + X` 삭제 수정**: `overlay.map_bookmark_delete_key.v1` 런타임 기본값이 `"delete"`로 잘못 지정돼 `Alt+X`가 무시되던 문제를 `"del_or_alt_x"`로 교정하고, `100Hz` `GetAsyncKeyState` 래치(`0x8001`) 감지로 짧은 `Alt+X` 탭도 100% 포착합니다.
  - **듀얼 모니터 깜빡임 3대 원인 제거**: ① `get_game_window_visibility_state(&win_spec, self_pid)`로 보조 모니터의 컴패니언 창을 클릭해도 주 모니터 오버레이가 꺼지지 않게 유지하면서 게임 단축키는 `game_foreground == true`일 때만 폴링하고, ② `is_os_cursor_visible(bounds)` 대신 전역 `is_system_cursor_showing()`으로 2D 메뉴/3D 전투를 구분해 커서가 보조 모니터(`x < 0`)로 넘어가도 `full_slot`·`growth_scan`·`hotkey_hud`가 깜빡이지 않으며, ③ `full_client` 캡처 ROI 등록을 제거해 런타임 `SetWindowDisplayAffinity` 왕복 토글을 `0회`로 만들고 3프레임 연속 빈 격자 히스테리시스를 추가했습니다.
  - **지도 자동 표시 복구**: `detect_parchment_rect_tracked`에서 좁은 세로형 일지 양피지를 배제하고, 어두운 숲·확대 지도의 콜드 오픈 임계값(`fill: 0.54 → 0.34` + 다크 포레스트 양피지 허용)을 완화했으며, 지도 종료/3D 복귀 시 `manual_map_muted`를 자동 해제합니다.
- **3. 캐릭터 프로필 삭제 기능 추가 (`pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `web_ui/index.html`, `web_ui/api.js`, `web_ui/app.js`, `web_ui/settings_drawer.js`)**:
  - `DELETE /api/profiles/<id>`(및 `POST /api/profiles/delete`)를 구현해 최소 1개 프로필 보존 안전장치 하에 선택한 캐릭터 프로필과 해당 프로필 전용 데이터·설정을 단일 SQLite 트랜잭션으로 깨끗이 정리하고 남은 프로필로 자동 전환합니다.
  - 웹 대시보드 **좌측 사이드바 `활성 캐릭터 프로필` 우측 `[삭제]` 버튼**(프로필 2개 이상일 때 자동 노출)과 **`⚙ 설정 · 고급 → 보유 캐릭터 프로필 관리` 카드** 양쪽에서 즉시 삭제할 수 있습니다.
- **4. 숙련(`[` / 웹) DB 영구 보존 · `검술 (Fencing 1/1)` 인식 복구 & 웹↔인게임 즉시 동기화 (`pa-vision/src/growth_scan.rs`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - `classify_mastery_tile`과 `match_badge_digit_glyph`가 채도가 낮은 적갈색·강철색 전투 타일(`근접 전투` `검술 1/1`·`민첩 3/5`, `총기술` `교련관 1/1`)을 `is_invested = false`로 분류해 `1..5` 글리프 검사를 건너뛰고 `0`으로 덮어쓰던 버그와, `[` 수동 스캔 시 `monotonic_ranks`에 `auto_rescan_due(false)`가 전달돼 기존 확인된 양수 랭크가 `0`으로 초기화되던 버그를 모두 해결했습니다(`has_enclosed_dark_hole` 기반 중앙 솔리드 숫자 `1..5` 전 타일 평가 + 일반 `[` 스캔 `monotonic = !shift_down` 적용; 스킬 초기화 반영 시 `Shift+[` 지원).
  - SQLite `PRAGMA data_version`이 동일 커넥션 쓰기에서 증가하지 않아 웹 UI와 인게임 오버레이가 서로의 변경을 즉시 감지하지 못하던 문제를 원자적 `mutation_seq`(`db_revision` `:m{N}`)로 해결해, 웹에서 `검술` 랭크나 선호 무기를 바꾸면 다음 `10ms` 틱에 인게임 숙련 오버레이가 즉시 갱신됩니다.
- **5. `~0.5초` 입력 지연 해소 — `10ms`(`100Hz`) 입력·합성 스레드 & 무잠금 비전 워커 스레드 분리 (`pa-app/src/overlay_runtime.rs`, `pa-vision/src/map_detect.rs`, `pa-vision/src/growth_scan.rs`)**:
  - 단축키 스레드에서 매 틱 실행되던 초당 `465회` SQLite `SELECT`를 인메모리 `CachedOverlayConfig`(`mutation_seq` 변경 시에만 갱신, 평상시 `0 SQL/tick`)로 대체하고, 비지도 메뉴에서 300ms마다 호출되던 `map_detect.rs` Step 3/4 WinRT 배너 OCR 스톨(`400~600ms`)을 차단했습니다.
  - GDI 화면 캡처·2D FFT·슬롯 매칭·WinRT OCR 전체를 `store.lock()` 바깥에서 동작하는 전용 백그라운드 비전 워커(`pa-phase-c-vision`, 사용자 단축키 `action_rx` 최우선 처리)로 완전 분리해 `F5`·`[`·`F4`·`]`·`Alt+X`·`Delete`·`\`·`Esc`·`M`·`Tab` 입력이 **`<10ms` 이내 즉시 반응·토스트 피드백**을 제공합니다.

## v4.2.0-native (Full Legacy Feature Parity, 2026 Survival Meta & 1H/2H Weapon Switch, Pure-Rust Cosmetics/MetaForge/AI/F5/Radial Engine) — 2026-12-25

### 네이티브 전환 과정 누락 기능 전수 복원: 인게임 지도 핑 삭제·토글, 2026 커뮤니티 `생존 메타` & `양손/한손 선호 무기` 맞춤 스위치, 순수 Rust `[` `외형`·`샤토 제작` 재료 스캐너, `WinHTTP` MetaForge 저부하 수집(`/api/metaforge/sync`), 3단계 하이브리드 AI 코파일럿(`Ctrl+K`), `F5` 일지/추적기 OCR & `\`/`MB4`/`MB5` 6방향 라디얼 휠 통합
- **1. 인게임 지도 내 핑 삭제·토글 및 웹 핀 보정 초기화 라우트 복원 (`pa-db/src/store.rs`, `pa-app/src/overlay_runtime.rs`, `pa-app/src/http_api.rs`)**:
  - `휠클릭`(`MMB`) / `Alt+T` / 설정된 임시 핑 단축키 입력 시 커서 `30px` 이내 기존 임시 핑이 있으면 즉시 토글 삭제하고 남은 경유지 번호를 `①..N`으로 자동 재정렬합니다.
  - `Delete` / `Backspace` / `Alt+X` 입력 시 커서 아래 임시 핑 또는 개인 영구 북마크(`source = 'user_bookmark'`만 대상 · `source = 'user_calibrated'` 퀘스트 보정 핀 보호)를 1키로 삭제하며, 호버 핀이 없으면 현재 맵의 최근 임시 핑을 제거합니다(`Alt+Shift+X`는 현재 맵 임시 핑 전체 초기화).
  - `Alt+B` 등 영구 북마크 키 토글 저장/삭제와 웹 `api.js`가 호출하는 `POST /api/maps/pin-reset`(+ `DELETE /api/maps/pin-override`) 및 `GET /api/maps/<id>/bookmarks` 라우트를 모두 지원합니다.
- **2. 2026 커뮤니티 `생존 메타`(`기교` 한정 + `생존 36pt`) & 캐릭터별 `⚔ 선호 무기 맞춤 스위치` (`games/hunger/data/growth_seed.json`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `web_ui/api.js`, `web_ui/views/growth_view.js`)**:
  - 최신 Reddit(`r/GOODFUNHUNGER`)·MetaForge 커뮤니티 합의에 맞춰 비전투 파밍 계열(`기교`) 투자를 필수 `6pt`(`슬링 1pt + 안목 5pt`, 운반 경제형 `12pt`)로 한정하고, **`생존 36pt`(`외과의 → 다리 방어구 → 신중한 처치 → 빠른 꺼내 들기 → 고정[방어판 수리 +50%] → 아나스타시스/끈질김/살 냄새 → 수술[치유 +24%] → 필멸자의 기지[조준 경보] + 충격 → 두 번째 기회[치명상 불사]`)** 중심의 6종 생존 메타 아키타입(`생존·한손 근접 결투가` 신규 포함)으로 개편했습니다.
  - 프로필별 **선호 무기 맞춤 스위치(`POST /api/growth/weapon-pref`: `auto` 빌드 기본 · `2h_melee` 양손 근접[창·롱소드] · `1h_melee` 한손 근접[사브르·숏소드] · `2h_ranged` 양손 장총 · `1h_ranged` 한손 권총 · `noncombat` 최소 무장)**를 추가해, 선택한 무기군에 맞춰 선언적 `weapon_step_adapters`가 양손(`무거운 손`·`긴 사거리`·`대담한 전진`) ↔ 한손(`가벼운 손`·`결투가`·`회피술`) ↔ 화기(`사격술`·`빠른 손`·`명사수`) 노드를 실시간 치환하여 웹 탭 4와 인게임 `[` 숙련 오버레이에 즉시 반영합니다.
- **3. 순수 Rust `[` 키 `외형` & `샤토 제작/정제` 스캐너 + 웹 외형/직업 재료 로드맵 (`pa-vision/src/cosmetic_scan.rs`, `pa-db/src/cosmetics_prof.rs`, `pa-app/src/overlay_runtime.rs`, `pa-app/src/http_api.rs`)**:
  - 인게임 `외형` 탭에서 `[` 키를 누르면 우하단 흰 `'재료 추가'` 양피지 카드를 검출하고 우측 어두운 `'◇✓'` 기투입 체크마크 행을 배경색으로 마스킹해 남은 재료를 정밀 판독하며, 이미 투입한 재료를 역산 반영합니다. 보유/제작 완료(`crafted`) 스킨을 스캔하면 즉시 완료 상태로 전환되어 인벤토리 `'스'` 보라 테두리가 자동으로 꺼지며, `성장 외형`(`Lv.N`)·`발견 외형` 상태와 무기 스킨 기본명(`슐라크 → 슐라크 - 숏소드`)까지 정확히 매칭합니다.
  - 샤토 제작/정제 화면에서도 `[` 키로 직업명·기술 레벨(`(lv, lv+1)` 쌍 검증)·레시피명·한/영 Y축 정렬 `Required Materials`(`0/3`)를 스캔해 인게임 ARGB 카드로 띄우고, 웹 `/api/growth`·`/api/cosmetics*`·`/api/professions*`에 실시간 연동합니다.
- **4. 순수 Rust `WinHTTP` MetaForge 저부하 수집기 & 로컬 분석/동기화 API (`pa-db/src/winhttp_client.rs`, `pa-db/src/metaforge_native.rs`, `pa-app/src/http_api.rs`)**:
  - 외부 런타임 없이 Windows 내장 `winhttp.dll` FFI로 `POST /api/metaforge/sync`, `GET /api/metaforge/consensus`, `GET /api/metaforge/quests`, `GET /api/metaforge/maps/<id>`를 구현했습니다(`robots.txt` 확인, 요청 간 `≥3.5초` 저부하 대기, `24시간` `HA_MF_HttpCache` `ETag`/`If-None-Match` 304 캐시, 안티봇 감지 시 무우회 즉시 중단, Wilson 95% 하한 합의 산출 및 개인화 테이블 6종을 100% 보존하는 비파괴 마스터 DB 동기화).
- **5. 3단계 하이브리드 AI 전술 코파일럿(`Ctrl+K` / `✦ AI`) 네이티브 엔진 (`pa-db/src/ai_copilot.rs`, `pa-app/src/http_api.rs`)**:
  - `GET/POST /api/ai/config`, `POST /api/ai/plan`(로컬 즉시 규칙 + BYOK Gemini/OpenAI/Ollama `winhttp.dll`), `POST /api/ai/bridge-prompt`(프로필명 익명화 무료 웹 AI 브릿지), `POST /api/ai/parse-json`, `POST /api/ai/apply`, `GET /api/ai/history`, `POST /api/ai/undo`를 완비했습니다.
  - 3중 도메인 가드레일(`code_or_system`, `combat_policy`, `off_topic`)로 소스코드·전투 보조·비게임 요청을 네트워크 호출 전 원천 차단하고, 미등록 아이템(`HA_CustomItem`)/OCR 별칭 등록, 생존 메타·한손/양손 무기 전환, 다각도 전술 어드바이저 및 전 액션 `HA_AiActionLog` 스냅샷 1클릭 되돌리기를 지원합니다.
- **6. 순수 Rust `F5` 일지/추적기 OCR · `\`/`MB4`/`MB5` 6방향 라디얼 휠 & 전 웹 관리 API 완성 (`pa-vision/src/quest_scan.rs`, `pa-db/src/logistics_extra.rs`, `pa-app/src/overlay_runtime.rs`, `pa-app/src/http_api.rs`)**:
  - 인게임 `F5` 키 및 웹 `POST /api/quests/auto-sync`에서 일지(`[!] 진행`/`[✓] 완료` 탭, 시간제한 일퀘, 수동 확정·1회성 완료 보호)와 필드 우측 추적기를 순수 Rust로 동기화하고 `POST /api/quests/undo`(`HA_QuestChangeLog`) 되돌리기를 지원합니다.
  - 클릭리스 6방향 라디얼 액션 휠(`\`/`~`/`Alt+Q`/`Alt+E`/`MB4`/`MB5`), 실시간 오버레이 세부 설정(4모서리 단축키 HUD·자동 접기 시간·나침반 HUD·숙련 투명도·호버 스킨), 창고 여유 칸 정리 계산기(`/api/stash/cleanup`), 귀환 정산 반출·탈출/사망 정산(`/api/triage/*`), 출격 손익(`/api/economy/raids*`), 아이템 드롭 위치·스폰(`/api/items/*/locations`, `/api/maps/*/item-spawns`), 아이콘 템플릿 초기화·이전(`/api/vision/*`), 번역 이력·롤백(`/api/translations/*`), 개인 JSON 백업(`/api/backup/*`), 바탕화면 바로가기(`/api/system/desktop-shortcut`)까지 전수 구현했습니다.

## v4.1.3-native (3-Color Quest & Tactical Ping Palette across In-Game Map, 3D Compass HUD & Web Map) — 2026-12-25

### 인게임 지도(`map_pins`) · 상단 3D 나침반 방향 HUD(`compass_hud`) · 웹 인터랙티브 지도 통합 3색 핀 구분 체계 적용 (`스토리 퀘스트 = 초록 #53F291` · `일일/주간/반복 퀘스트 = 파랑 #53B4FF` · `내 핑 = 빨강 #FF4757`)
- **퀘스트 유형별 & 내 핑 3원색 시각 분리 (`pa-db/src/store.rs`, `pa-app/src/overlay_runtime.rs`, `pa-app/src/http_api.rs`, `web_ui/views/quests_map_view.js`, `web_ui/styles.css`, `core/api_service.py`, `core/map_bookmarks.py`, `map_overlay.py`, `compass_overlay.py`)**:
  - 🟩 **스토리 퀘스트 (`pin_kind = "story"`, 초록 `#53F291`)**: 48종 NPC 스토리 체인(`quest_chains.json`) 및 1회성 메인 퀘스트 핀을 선명한 초록색으로 통일했습니다.
  - 🟦 **일일 · 주간 · 월간 · 일반 반복 퀘스트 (`pin_kind = "repeatable"`, 파랑 `#53B4FF`)**: `[탐험]` 접두어를 쓰더라도 `cadence`가 `일간`/`주간`/`월간`이거나 스토리 체인 외 반복 계약인 퀘스트를 전수 분류해 파란색으로 표시하고, 핀 라벨과 호버 상세 카드에 **`[일일]` / `[주간]` / `[월간]` / `[반복]`** 말머리를 함께 표기합니다.
  - 🟥 **내 핑 (`pin_kind = "ping"`, 빨강 `#FF4757`)**: 이번 세션 임시 핑(`◈` `휠클릭`/`Alt+T`)과 개인 거점 북마크(`★` `Alt+B`/웹 북마크, 기존 `#38BDF8` 북마크 자동 재매핑 포함)를 모두 선명한 빨간색으로 통일해 파란색 반복 퀘스트 핀과 절대 혼동되지 않도록 분리했습니다.
  - 인게임 지도 우상단 상태 알약에도 **`● 스토리`(초록) · `● 일일·주간·반복`(파랑) · `● 내 핑`(빨강)** 실시간 3색 도트 범례를 추가하고, 3D 상단 나침반 방향 HUD(`compass_hud`) 마커 색상도 동일한 3색 규칙으로 동기화했습니다.

## v4.1.2-native (Precomputed 2D Radix-2 FFT `TM_CCOEFF_NORMED` + `1024×1024` `3×3` Grid Sub-Pixel Map Solver & Live Drag Tracking) — 2026-12-25

### 실게임 자크 다리 확대 화면(`1920×1080`) 미검출 원인 해결: 무손실 원본 Area 디코딩 + 전 픽셀(`stride=1`) 사전계산 2D Radix-2 FFT(`128→256`) + `512/1024` `3×3` 그리드 서브픽셀 삼각측량(`1~2px` 정밀도) + 좌클릭 드래그 `0ms` 실시간 추종 + 우상단 배율 알약 & 전 핀 테두리 방향 배지
- **실게임 자크 다리 확대 미검출 2대 실기 원인 규명 및 무손실 Area 디코더 + 순수 Rust 2D FFT 엔진 도입 (`pa-vision/src/ocr.rs`, `pa-vision/src/map_detect.rs`)**:
  - ① Windows WIC `BitmapTransform`이 기본 `NearestNeighbor` 모드로 `1020×1006` 원본 지도 PNG를 축소하면서 1픽셀 대각선 밭 해칭(`////`)과 도로 잉크선을 무작위 탈락시켜 모아레 노이즈를 유발하던 문제를 **`orig_w × orig_h` 1:1 무손실 디코딩 후 연속 박스 필터(`INTER_AREA` 동치) 축소**로 해결했습니다.
  - ② 성긴 공간 보폭(`stride=4`) 에지 매칭이 1픽셀 폭의 도로 상관 피크를 건너뛰거나 주기적 대각선 해칭 무늬에 간섭받던 문제를 해결하기 위해, 참조 지도 로드 시 주파수 스펙트럼(`fft128`, `fft256`)과 적분 분산 테이블을 사전 계산하고 런타임에는 **순수 Rust Cooley-Tukey 2D Radix-2 FFT(`TM_CCOEFF_NORMED`)로 모든 픽셀(`stride=1`)을 누락 없이 동시 평가**합니다.
  - ③ 2D FFT가 전역 카메라를 확정(`실게임 자크 다리 확대 화면 score = 0.8720`, 추적 `28ms`)한 뒤, **`512×512`/`1024×1024` `3×3` 그리드 다중 구역 서브픽셀 보정(`polish_camera_with_3x3_grid`)**이 툴팁 비가림 구역들의 쌍별 삼각측량으로 배율·위치를 정밀 연마하되, 숲/강물 심층 확대에서 일부 구역 특징이 부족해도 FFT 기준 카메라를 절대 폐기하지 않습니다(`실제 자크 다리 1.4× / 2.2× / 3.1× / 3.8× 연속 확대 테스트 투영 오차 1~2px`).
- **좌클릭 드래그 `0ms` 실시간 핀 추종 · 양피지 열림 보호 · 우상단 배율 상태 알약 (`pa-app/src/overlay_runtime.rs`)**:
  - 지도를 좌클릭(`화면 이동`)으로 드래그하는 동안 커서 변위만큼 핀 좌표를 즉시 평행이동(`24ms` UI 루프, 지연 `0ms`)하고 마우스를 놓는 순간 2D FFT + `3×3` 그리드 서브픽셀 좌표로 정밀 스냅합니다.
  - 양피지 온기 비율(`central_parchment_warmth_ratio >= 0.18`)이 유지되는 동안에는 일시적인 줌 전환 블러 프레임에서도 오버레이를 절대 끄지 않으며(`M`/`Esc` 입력 시에는 기존대로 `<15ms` 즉시 숨김), 우상단에 **`🗺 자크 다리 · 1.7× 추적 중 (핀 N개 · ] 숨김)`** 상태 알약과 화면 밖 모든 핀의 테두리 방향 화살표(`◀`/`▶`/`▲`/`▼`)를 표시합니다.

## v4.1.0-native (12.23 Bilingual Sync · Stash `?` Root-Cause Fix · Pure-Rust `[` Growth/XP/Mastery Scanner · MetaForge+Reddit 5 Archetypes) — 2026-12-25

### `Hunger 한글패치 - 12.23`(`한영 병기`) 폴더 직독 & 106종 전 트리 숙련 정규화, 창고 스캔 `?` 미인식 4대 원인 근본 해결, 순수 Rust `[` 경험치·숙련(해골/5계열/좌클릭 재스캔)·직업 스캔 오버레이, MetaForge(`n=105`)+Reddit ★전 캐릭 공통 필수 코어 6종 & 5대 육성 아키타입 및 v4.0+ 로드맵 수립
- **`Hunger 한글패치 - 12.23`(`한영 병기`) 검증·동기화 및 폴더 직독 지원 (`locres.py`, `HA_CanonicalDictionary`, `games/hunger/data/growth_seed.json`)**:
  - `locres.patch_sources()`가 `.zip`·단일 `.locres`뿐 아니라 압축 해제된 패치 폴더(`Hunger 한글패치 - 12.23`)를 직접 탐색·파싱하도록 확장했습니다.
  - `12.23` 패치 변경점(총 `11,398` 엔트리 · 한영 병기 `993`건 · `기력 → 이동 기력/전투 기력`, `명예 → 프레스티지` 등 32개 밸런스/용어 갱신, 숙련 스킬명은 한영 병기판에서도 순수 한글 유지 확인)을 감사하고, 개인화 테이블 6종(`HA_UserProfile`, `HA_StashInventory`, `HA_UserQuestProgress`, `HA_ProfilePreference`, `HA_MapBookmark`, `HA_UserSkill`) 손실 `0건` 상태로 `907/907` 표준 아이템과 5계열 `106/106` 전체 숙련 노드를 UE5 `StrCrc32` 기반 `HA_CanonicalDictionary`에 동기화했습니다.
- **창고 스캔(`F4` / 미러 보드) `?` 미인식 원인 분석 및 4중 해결 (`native_engine/crates/pa-vision/src/matcher.rs`, `pa-db/src/store.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - 실게임 창고 점유 슬롯 분석 결과 `?` 미인식의 4대 원인을 규명해 모두 해결했습니다:
    1. **`slot.tooltips.v1`(874건) / `slot.icons.v1` 레거시 학습 기억 미사용**: v0.6.1 이전 마우스 호버로 학습되어 75바이트 특징으로만 저장돼 있던 39종 아이템(`신선한 달걀`, `돼지기름`, `주황색 점토`, `참나무 혹`, `차빌`, `타라곤` 등)을 `NativeIconLibrary::from_spec_and_all_blobs`에서 `same_art_75` 규칙으로 즉시 매칭하도록 통합했습니다.
    2. **단순 BGR NCC 조명 민감도 & L1 상위 16개 프리필터 손실**: `0.62 BGR + 0.23 백분위 Luma 에지 + 0.15 노출 정규화 반대색도`(`6*M` 결합 특징) + `exposure_chroma_diff` 색조 검증으로 업그레이드하고, 415+ 템플릿 전수 대조 및 `80×80` 슬롯 `±2px` 서브슬롯 정렬 복원을 추가했습니다.
    3. **공용 양피지 도안(`ID_Rec_*` / `ID_Lore_*`) 마진 충돌**: 동일한 두루마리 아이콘을 공유하는 여러 제작법 도안이 서로 경쟁해 `margin < 0.045` → `?`로 떨어지던 현상을 `ambiguous_scroll` 상태로 감지해 미러 보드에 **`📜도안`**(인게임 마우스 호버 시 즉시 제목 WinRT OCR 실행)으로 명확히 표시합니다.
- **순수 Rust `[` 키 실시간 경험치·숙련(해골 개요 & 5계열 세부 타일 & 좌클릭 자동 재스캔)·직업·능력 스캐너 (`pa-vision/src/ocr.rs`, `pa-vision/src/growth_scan.rs`, `pa-app/src/overlay_runtime.rs`)**:
  - `recognize_bgr_winrt_boxes` 인메모리 구문 바운딩 박스 추출기를 추가하고, `PlayAssistant.exe` 네이티브 오버레이 루프에 `[`(`VK_OEM_4`) 토글 및 메뉴 내 좌클릭(`VK_LBUTTON`, `380ms` 디바운스 `monotonic_ranks`) 자동 재스캔을 구현했습니다.
  - **`경험치` 탭**: 가로 다이아몬드 타임라인(`y = 24.5%~33.5% H`) 금색 도달 판정 + 맨해튼 마스크 `3×` 반전 숫자 스트립 OCR 등차수열 합의 + 명암 분리 `현재/다음 XP` 판독으로 캐릭터 레벨과 경험치를 자동 동기화하고 다음 해금 카드를 띄웁니다.
  - **`숙련` 탭(해골 개요 & 5계열 세부)**: 해골 개요 위 활성 아키타입 기준 `①②③...` 순위 배지(마우스 호버 강조)와 필수 코어 체크 카드를 표시하고, 세부 계열 진입 시 `31×31` 적분 배경 차분 동적 타일 검출 + `12×8` 이탤릭 숫자 글리프(`0~5`) + 우측 설명값 2차 검증(`cur → nxt` 비율 및 `100%/20%=5` 증가율)으로 타일별 `#1순위` 테두리와 타 계열 이동 안내 배너를 렌더링합니다.
- **MetaForge(`n=105`) + Reddit/Steam 합의 기반 ★전 캐릭 공통 필수 코어 6종 & 5대 육성 방향 아키타입 (`games/hunger/data/growth_seed.json`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `web_ui/views/growth_view.js`)**:
  - 어떤 캐릭터·아키타입을 고르든 최우선 확보해야 하는 **전 캐릭 공통 필수 코어 6종(`슬링 1pt · 83.9%`, `교련관 1pt · 83.0%`, `검술 1pt · 79.8%`, `안목 5pt · 75.7%`, `지구력 5pt · 77.0%`, `숨 고르기 5pt · 71.7%`)**을 전 로드맵 최상단에 배치하고, **`파밍·은신·금고 탈출형` / `대량 운반(+10칸)·채집 경제형` / `전투 집중형 — 근접·브루저` / `전투 집중형 — 사격·화기 마크스맨` / `생존·조준 경보·의무 지속형`** 5대 검증 아키타입을 웹 탭 4와 인게임 `[` 오버레이에 연동했습니다.

## v3.5.3 (Patch 3 · Canonical Data Dictionary & Full Bilingual/Re-Translation Resilience) — 2026-12-25

### 통합 정규 데이터 딕셔너리(`HA_CanonicalDictionary` · UE5 `UTF-32-LE CRC32` 불변 원문 앵커), Python & 순수 Rust(`PlayAssistant.exe`) 전 화면 한영 병기(`한글 (English)`)·줄바꿈·한패 재번역 무결성 보강 및 EAC 안전 오프라인 `Game.locres` 한영 병기 프리뷰·빌더(`tools/locres_bilingual_builder.py`)
- **8대 도메인 통합 정규 데이터 딕셔너리 & UE5 `source_hash` 자동 추적 (`HA_CanonicalDictionary`, `core/canonical_dictionary.py`, `store.py`, `Database/00_HungerAssistant_Schema_Master.sql`)**:
  - `item`(907+종), `quest`(스토리 체인 48종·탐험 핀), `skill`(숙련·성장 91종), `branch`(숙련 5계열), `profession`(9대 채집·제작 직업), `place`(원정 지도 3종·지형 지명), `cosmetic`(외형 도안), `container`(루팅 컨테이너·채집 노드) 전체를 불변 영문 원문(`name_en`)과 Unreal Engine `FTextLocalizationResource::HashString`(`UTF-32-LE IEEE CRC32` `ue_source_hash`) 기준으로 묶는 **`HA_CanonicalDictionary`** 테이블 및 복합 인덱스 2종을 추가했습니다(`AGENTS.md` 규칙 3 준수: 개인화 테이블 6종+ 절대 무변경).
  - 향후 비공식 한글패치가 한글 명칭을 변경하거나 단독 순수 한글 `Game.locres`만 가져오더라도 `ue_source_hash` 대조로 변경된 한글명을 자동 반영하면서 이전 번역어를 모두 `aliases_json`에 영구 누적 보존합니다(실제 `Game.locres` 전수 대조를 통해 `Conservator → 보존 관리인`, `Artificer → 기술공`, `Scavenger → 수색꾼`, `Retinal Fortitude → 강인한 망막` 등 실제 패치 번역어 자동 검출·연동 확인).
- **한영 병기(`한글명 (English)`) · 2줄 줄바꿈 괄호 · 미등록 재번역에 대한 Python & 순수 Rust(`PlayAssistant.exe`) 이중 오류정정 매칭 (`recognition.py`, `hover_ocr.py`, `games/hunger/cosmetic_craft_ocr.py`, `quest_ocr.py`, `games/hunger/growth_ocr.py`, `quest_map_guide.py`, `native_engine/crates/pa-db/src/store.rs`, `native_engine/crates/pa-app/src/overlay_runtime.rs`)**:
  - `split_bilingual_smart()` 및 `rejoin_wrapped_bilingual_lines()`를 Python과 Rust 양쪽에 구현해 ① 닫힌 `(English)`가 있을 때는 불변 영문 원문 앵커를 최우선 대조(한글 오독이나 아직 가져오지 않은 신규 한패 번역명이어도 100% 정확 매칭)하고, ② 긴 한영 병기 툴팁이 2줄로 나뉘어 1행이 `장인의 제작법 - 녹슨 집게 (Artificer`처럼 열린 괄호로 잘렸을 때는 2줄 재결합 및 앞쪽 순수 한글명 대조로 복원합니다.
  - 외형·샤토 제작 `[` 스캐너(`cosmetic_craft_ocr.py`의 `더러운 바지 (Dirty Trousers)` 연결 문자열 비교 실패 버그 수정), 일지·우측 추적기 `F5` 스캐너(`quest_ocr.py`의 한영 병기 제목·목표 아이템 자모 유사도 저하 해결), 숙련·직업 `[` 스캐너(`growth_ocr.py`의 `기교 (Cunning)`, `보존 관리인 (Conservator)`, `기술공 (Artificer)` 길이 필터·별칭 보강), 인게임 `]` 지도 배너(`quest_map_guide.py`), 그리고 순수 Rust 단일 실행 파일 **`dist/PlayAssistant.exe` (`4.51 MB`)** / **`dist/PlayAssistant_Native_Setup.exe` (`2.34 MB`)**까지 동일하게 반영·재빌드했습니다.
- **게임 폴더 무접근 오프라인 Compact v1 `Game.locres` 직렬화 & 비대사 한영 병기 프리뷰·빌더 (`locres.py`, `tools/locres_bilingual_builder.py`)**:
  - `locres.serialize()` 무손실 Compact v1 직렬화기(`parse(serialize(records)) == records` 100% 검증)와 `tools.locres_bilingual_builder` CLI를 추가해 대사·서술문(`5,773`건)은 순수 한글로 보존하고 비대사 지명(`115`건)·컨테이너(`144`건)·스킬(`80`건)·직업(`60`건)·외형(`26`건)·계열(`8`건) 등에 `(English)`를 자동 병기한 오프라인 `Game.locres` 및 변경 리포트를 생성합니다(`steamapps`·`Content/Paks` 등 게임 설치 폴더 출력은 `PermissionError`로 원천 차단).

## v3.5.3 (Patch 2 · Native Sidecar & FPS Recovery) — 2026-12-25

### 실게임 CapFrameX(`off2`/`on2`) 프레임 붕괴(`81.9 → 17.6 FPS`) 근본 해결, `find_highlighted_slot` 258배 가속(`331.2ms → 1.28ms`), 단일 화면(`Single-Screen First`)·타 게임 범용 네이티브 전환 지침화 및 `안 B` 네이티브 캡처·오버레이 사이드카(`native_engine/` + `pa_overlay_sidecar.exe`) 구축
- **실게임 `off2.json` vs `on2.json` 포렌식 원인 규명 & 프레임 완전 복구 (`compass_overlay.py`, `quest_auto_sync.py`, `hotkey_hud.py`, `mini_bar.py`, `vision_v2/tooltip.py`, `vision_v2/landmarks.py`, `vision_v2/engine.py`, `full_slot_overlay.py`)**:
  - Windows 11 24H2 + Radeon RX 9060 XT + `240Hz + 60Hz` 듀얼 모니터 환경에서 `IDXGIOutputDuplication` 상시 세션과 `WDA_EXCLUDEFROMCAPTURE(0x11)` 창, `62.5Hz DirectComposition Commit`이 결합될 때 `dwm.exe` 보호 표면 재합성 스톨로 인해 게임 제출 프레임의 `38.1%`가 드롭되고 UE5 DX12 스왑체인이 블로킹되던 현상(`81.88/77.78 FPS → 28.47/17.63 FPS`, `p99 297.3ms`)을 9단계 `CX-PresentMon` 격리 측정으로 규명하고, 실시간 기본 캡처를 스레드별 영구 재사용 `CreateDIBSection` + `BitBlt(SRCCOPY)`(Zero-Alloc)로 전환해 **`92.13 FPS` (`>25ms` 스터터 `0회`, 드롭 프레임 `0%`)**로 복구했습니다.
  - 반투명 나침반 뒤쪽 나뭇잎·구름 배경 변화로 인해 `same_skips`가 `1.8%`에 그치던 문제를 은백색 글리프 잉크 마스크(`_compass_ink_thumb`)로 해결하고, 1인칭 3D 전투 중 접힌 단축키 HUD 8초 후 `SW_HIDE` 및 비-최상위 미니 바 `WDA_NONE(0)` 전환으로 불필요한 보호 합성 플래그를 제거했습니다.
  - 전체 슬롯 분석 시 실시간 커서 좌표 전달 및 `uint16` 경계선 사전 필터링을 적용해 `find_highlighted_slot` 소요 시간을 **`331.2ms → 1.28ms` (`258×` 단축)**로 줄였습니다.
- **`안 B-2 → 안 C` 멀티게임 순수 네이티브 Rust 엔진(`PlayAssistantNative.exe` `4.09 MB` · RAM `45.1 MB`) 및 전 오버레이 Rust 사이드카(`362.5 KB`) 완성 (`native_engine/crates/{pa-protocol,pa-capture,pa-compositor,pa-sidecar,pa-db,pa-vision,pa-app}`, `START_NATIVE.bat`, `SETUP_NATIVE_RUST.bat`, `core/overlay_engine.py`, `core/native_sidecar.py`)**:
  - **단일 모니터 완결 UX 최우선(`Single-Screen First` · 보조 모니터 회피 `안 D` 배제)** 및 **`안 B → 안 C` 타 게임 범용 네이티브 전환** 원칙을 `AGENTS.md` 규칙 2·5와 `.agents/rules/`·`.agents/skills/`에 영구 지침화했습니다.
  - **`안 B-2` 완료**: 순수 Rust 릴리즈 바이너리 `pa_overlay_sidecar.exe`(`362.5 KB`, `"engine_kind": "rust_native"`)에 무-`GetDC(0)` `UpdateLayeredWindow`와 무업로드 `MoveLayer`를 추가하고, `ArgbOverlaySurface` 전체 레이어(전체 슬롯·호버 스탬프·지도 핀·성장·단축키 HUD·나침반)가 Rust 컴포지터로 위임되도록 통합했습니다.
  - **`안 C` 완료 (단일 휴대용 `dist\PlayAssistant.exe` `4.50 MB` + 설치기 `dist\PlayAssistant_Native_Setup.exe` `2.33 MB`)**: Python/Tkinter/PyInstaller/`_internal` 폴더 의존성 `0개`인 단일 독립 실행 파일 **`dist/PlayAssistant.exe` (`4.50 MB`, 실측 RAM `45.12 MB` — 기존 Python `465.6 MB` 대비 `10.3배` 메모리 절감)**와 바탕화면·시작 메뉴 아이콘·제거기까지 생성하는 **`dist/PlayAssistant_Native_Setup.exe` (`2.33 MB`, 기존 `31.63 MB` 대비 `13.5배` 경량화)**를 `BUILD_NATIVE_EXE.bat`으로 원클릭 생성했습니다. `pa-app/build.rs`에서 다해상도 전술 `.ico` 아이콘·PE 버전 메타데이터와 `web_ui/*`(13파일) 및 `games/*`(21파일)을 Zlib 압축 내장(`474 KB`)하여 `PlayAssistant.exe` 파일 단 1개만 빈 폴더나 바탕화면에 복사해 더블클릭해도 100% 독립 구동됩니다(`test_4_zero_folder_portable_playassistant_exe_runs_from_empty_directory` 포함 8/8 통과).

## v3.5.3 — 2026-12-23

### 상단 방향 HUD `DirectComposition` 실픽셀 합성 복구(`SetEffect` vtable `10` + `LWA_ALPHA` + 무북마크/오프스크린 퀘스트 폴백), 숙련(`[`) `Tier IV~VIII` 스크롤 하단 동적 인식 정밀화(8티어 전 열 매핑·잘린 타일 차단·로마 숫자 보정·선택 스킬 티어 역산·이관 v7), 해골 개요 탭(`기교`·`신체`·`생존`) 우선 투자 안내 배너 & 선행 스킬 자동 승격 복구, 3개 원정 지도 152핀·75지명 `4x~5x` 확대 전수 보정
- **상단 방향 HUD `DirectComposition + D3D11` 렌더링 복구 & 화살표/무북마크 폴백 (`core/dcomp_hud.py`, `compass_overlay.py`, `map_overlay.py`)**:
  - `DirectCompositionCompassPresenter`에서 `IDCompositionVisual::SetEffect` COM vtable 슬롯이 `14`(`SetClip`)로 바인딩되어 핀 비주얼이 0픽셀로 클리핑되던 버그를 정확한 슬롯 `10`(`SetEffect`)으로 수정하고, 전용 제로 배경 Win32 클래스(`PlayAssistantDCompOverlayCls`)와 `SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)`를 적용해 Windows 11 DWM에서 100% 클릭 통과(`WS_EX_TRANSPARENT | WS_EX_NOREDIRECTIONBITMAP`) 상태를 유지하며 선명하게 합성되도록 복구했습니다(실제 DXGI 데스크톱 캡처 검증 `magenta_px: 0 → 4,924`).
  - 밝은 밀밭·양피지(`사를라 농장`·`자크 다리`) 위에서 반투명 안티앨리어싱된 붉은 내 위치 화살표(`R >= 135, G <= 156, B <= 152, R - max(G,B) >= 34`) 검출을 보강하고, 원정 지도가 열려 활성 맵이 확정된 뒤 내 화살표가 화면 밖이더라도 지도 중심 기준 근사 방위(`~거리 (M 위치갱신)`)를 표시하도록 `allow_center_fallback=True`를 연결했습니다.
  - 이전 세션에서 `Alt+C`(`내 핑만 보기 = 0`)가 DB에 남아 있고 현재 맵에 임시·영구 북마크가 `0개`일 때 상단 방향 HUD가 아예 빈 상태로 꺼져 보이던 문제를 해결해, 북마크가 0개일 때는 진행 중 퀘스트 방위를 자동 표시하고 북마크를 1개 이상 찍으면 기존처럼 `내 핑만 보기` 필터가 동작합니다.
- **숙련(`[`) `Tier IV~VIII` 스크롤 하단 오인식 해결 & 라이브 스킬 카탈로그 이관 v7 (`games/hunger/growth_ocr.py`, `games/hunger/data/growth_seed.json`, `migrations.py`)**:
  - 최신 라이브 패치(`EA 1.0 52195-20261219`) 기준 비전투 3계열 8티어 실제 타일 배치(`기교 [3,3,3,3,2,2,2,2]` · `신체 [3,2,3,2,3,2,3,1]` · `생존 [3,3,4,3,3,3,4,3]`)를 전수 반영해 누락되어 있던 12종 스킬을 `growth_seed.json` 및 비파괴 마이그레이션 `v7`(`_apply_v7_growth_tier4_8_live_sync`, 개인 `HA_UserSkill` 100% 보존)로 동기화하고 `_MASTERY_TIER_ROW_SLOTS`에 `Tier I~VIII` 전 행 좌→우 매핑을 구축했습니다.
  - 스크롤 하단 `[뒤로]` 버튼 경계에 걸쳐 일부만 보이는 잘린 타일이 오검출되지 않도록 `abs_y + ch <= 0.885 * H` 필터를 추가했고, 어두운 로마 숫자(`IV~VIII`)의 WinRT OCR 오독 정규화(`1V`/`|V`→`IV`, `V1`→`VI`, `V11`→`VII`, `V111`→`VIII`), 좌측 로마 숫자 여백 전용 `2x` 고대비 보강 OCR, 저채도 흰색 선택 테두리 분리(`V >= 210 & S <= 85`, 금색 마스터 테두리 간섭 차단) 기반 우측 패널 호버 스킬 티어 역산(`hov_tier - sel_row_idx`) 및 행 폭 부분수열 추론을 결합해 `Tier IV~VIII` 스크롤 화면이 `Tier I~III`로 밀려 인식되던 버그를 해결했습니다.
- **숙련 해골 개요(`기교`·`신체`·`생존`) 우선 투자 안내 복구 & 고레벨 빌드 선행 스킬 자동 승격 (`growth.py`, `growth_scan_overlay.py`, `games/hunger/growth_ocr.py`)**:
  - `GrowthGuide.compute_mastery_priority_plan()`에서 활성 빌드의 다음 목표 스킬(예: `블러드하운드`)이 요구하는 미달성 선행 스킬(`후각 5랭크`)과 계열 누적 포인트(`기교 30pt`)에 빌드 우선순위를 전파하여, 고레벨(예: `Lv.45`, `Tier I~III` 마스터 완료) 상태에서도 빌드 외 1티어 스킬(`휴식` 등) 대신 **`① 1순위 · 기교 · 후각 0→5`**를 정확히 안내합니다.
  - 해골 개요 화면에서 우측 `숙련 포인트` 아래 장식 고리가 숫자 `'1'`과 합쳐져 `0pt`로 오독되던 크롭 높이를 `0.115 * H` + 중심 주 글리프 분리로 수정했고, 다운스케일 OCR에서 일부 계열명이 누락되어도 고대비 중앙 재판독 + 비전투 3계열 정준 좌표 백필로 `①②③` 배지와 상단 **`▶ 지금 찍을 1순위: [계열] 스킬명`** 배너가 항상 표시되도록 복구했습니다.
- **3개 원정 지도 152곳 퀘스트 핀 & 75곳 지명 `4x~5x` 확대 서브픽셀 전수 보정 및 시간제한 일퀘(`쓴 물약`·`투기장 챔피언`) `F5` 동기화 수정 (`games/hunger/data/map_guides.json`, `quest_ocr.py`, `quest_names.py`, `planner.py`)**:
  - MetaForge `4096×4096` 공식 `hg-quest` 핀·지명 좌표와 HUNGER Companion, `Import/지도/{Jacques Bridge, Sarlat Farm, Sombre Forest}.png` 실제 양피지 트림 비율을 `< 1px` 오차로 정합하고 `4x~5x` 확대 이미지로 전수 육안 검수하여 75개 지명과 152개 퀘스트 핀(`산울림` 감시탑 `(0.291, 0.514)`, `목초지 깨우기` 강 감시탑 `(0.386, 0.540)`, `문턱을 넘다` 다리 관문 `(0.339, 0.3785)`, `일기 챙기기` 스위트 저택 `(0.3294, 0.8023)`, `표본 채취` 3대 실제 샘물, `숨겨진 은닉처` 어두운 숲 3개소 등)을 실제 건물·목표물 중심에 배치했습니다.
  - 일지 `진행 중인 시간제한 퀘스트` 좌측 카드의 우측 모래시계·난이도 아이콘(`⌛`·`❖`)이 짧은 제목(`쓴 물약`)과 한 줄로 섞여 깨지던 문제를 좌측 텍스트 영역(`76%`) 분리 + 백분위 명암 반전 OCR로 해결하고, 우측 2열 상세 패널의 남은 시간 타이머(`9H 38M`) 의뢰인 오독을 차단했으며, 한글 전용 패치 내장 별칭(`PATCH_KO_TITLE_ALIASES`: `쓴 물약`→`[일간] 피로 · 쓴 약 한 모금` 등, 한영 병기 패치 불필요) 및 이전 로테이션에서 `completed` 상태였던 반복 퀘스트(`[일간]`/`[주간]`/`[월간]`/`투기장 챔피언` 등 비스토리 시간제한 의뢰)가 진행 탭에 다시 등장했을 때 자동으로 `in_progress` 재활성화되도록 개선했습니다(1회성 `[메인]`·스토리 체인 완료 보호는 100% 유지).

## v3.5.2 — 2026-12-22 (오피스 MetaForge `fa2f1b0` + 게이밍 PC 통합)

### 일일·주간 반복 퀘스트 1클릭 리셋/되돌리기, 전 오버레이 `LWA_COLORKEY` 완전 제거(DX12 전체화면/전체 창 모드 DWM Independent Flip 보존), 실시간 호버 PowerShell `CopyFromScreen` & `133KB` SQLite 메인스레드 병목 0회화, DXGI 3-슬롯 링 완료 슬롯 우선 조회 및 일시 GDI 폴백 차단
- **일일·주간 반복 의뢰 1클릭 리셋 · 개별 해제 · 되돌리기 & 비품목 `[일간]`/`[탐험]` 표시 복구 (`planner.py`, `raid_briefing.py`, `core/api_service.py`, `local_api.py`, `web_ui/api.js`, `web_ui/views/quests_map_view.js`, `web_ui/views/briefing_view.js`, `planner_ui.py`)**:
  - 아이템 태그 카탈로그에 없고 `HA_UserQuestProgress`에만 저장된 비품목 `[일간]`/`[주간]`/`[탐험]` 의뢰(예: `[일간] 루이 · 가르동의 요새`, `[일간] 스위트 씨 · 제대로 된 연기`)가 `Planner.journal()`에서 `cadence="미분류"`로 분류되고 `퀘스트 & 지도` 기본 스토리 체인 필터에서 숨겨져 리셋조차 할 수 없던 문제를 해결했습니다.
  - `Planner.reset_repeatable_quests()`와 `POST /api/quests/reset`·`POST /api/quests/undo`를 추가해 웹 `출격 브리핑`, `퀘스트 & 지도`, Tk 파밍 플래너에서 **`🔄 일퀘 리셋 (N)` · `🔄 주간 리셋 (N)` · 퀘스트별 `✕ 해제` · `↩ 되돌리기`**를 1클릭으로 실행할 수 있습니다(`is_active=0`, `manual_confirmed=0`, `submitted_qty=0`, `game_progress_qty=NULL`로 초기화되어 추후 인게임 로테이션 재등장 시 `F5` 스캔으로 정상 재활성화되며, `HA_QuestChangeLog` 단일 배치로 언제든 1클릭 복구 가능).
- **전 오버레이 `LWA_COLORKEY`(`#ff00ff`) 창 0개화 & DX12 `WS_POPUP` 전체화면 전환 보강 (`full_slot_overlay.py`, `hover_border.py`, `hover_ui.py`, `core/win32_window.py`)**:
  - 프로세스 내에 마지막으로 남아 창고·상자·상점·호버 표시 순간 DWM 하드웨어 플립(Independent Flip / MPO) 해제를 유발하던 `FullSlotOverlayWindow`(마젠타 컬러키 Tk Canvas 2개)와 라이브 `Border`(호버 카드)를 32-bit Premultiplied ARGB `ArgbOverlaySurface`(`UpdateLayeredWindow(ULW_ALPHA)` + `@lru_cache` 알약 태그 캐시 + `WDA_EXCLUDEFROMCAPTURE`)로 전면 전환했습니다.
  - `get_active_window_bounds()`와 `find_visible_game_window()`에 DX12 `WS_POPUP` 무테두리/전체화면 전환 중 `GetClientRect` 일시 지연 시 `GetWindowRect`로 안전하게 좌표를 복원하는 폴백을 추가했습니다.
- **실게임 로그(`20:39~20:48`) 기반 호버 `CopyFromScreen`(`GetDC(0)`) 0회화 · `opencv_icon_first` `133KB` 메인스레드 SQLite 무쓰기 · DXGI 링 완료 슬롯 우선 매핑 (`vision_v2/hover_bridge.py`, `hover.py`, `tooltip_icons.py`, `core/dxgi_capture.py`, `compass_overlay.py`)**:
  - 호버 카드 유지 검사(`OpenCVHoverWorker.probe_slot`, `0.45s` 주기)와 툴팁 제목 OCR 진입(`_read_locked`) 시 이미 `0.05ms` DXGI 프레임(`live_captured_bgr`)을 획득하고도 PowerShell `.NET Graphics.CopyFromScreen`(`GetDC(0)` + `BitBlt`, `78~230ms` 스톨 + `5.6MB` BGRA 파이프 전송)을 중복 호출하던 경로를 완전히 제거하고 `SHARED_INVENTORY_MIRROR` 인메모리 가방 요약을 즉시 재사용하도록 수정했습니다.
  - `opencv_icon_first` 호버(이미 학습된 아이콘 `~0.4ms` 즉시 매칭)마다 `resolve_hover()` → `tooltip_icons._save()`가 호출되어 `133KB` `slot.tooltips.v1` JSON을 메인스레드에서 파싱·재저장하고 1초 뒤 `External SQLite write detected` → `FullSlotOverlay` `580~650ms` 콜드 재분석을 연쇄 유발하던 병목을 `resolve_icon_first_hover()`(`slot.icons.v1` 수동 충돌 검증 유지 · SQLite 쓰기 `0회`)와 1-엔트리 디코드 캐시로 제거했으며, 실게임 OCR 오독 `'정교한사스'` → `'정교한 사슬'`(`ID_Rare_DelicateChain`) 별칭을 추가했습니다.
  - `capture_subrect_nonblocking()`에서 방금 GPU 복사를 제출한 `self._ring_head`(`2µs` 경과) 대신 직전 틱에 DMA가 완료된 슬롯(`probe_backs = (1, 2, 0)`)을 먼저 `DO_NOT_WAIT`로 매핑해 정상 스트리밍 구간의 `still_drawing_skips`(`2,518회`)를 `0회`로 줄였고, DXGI 지원 환경에서 창 포커스/전체화면 전환 순간 GDI `GetDC(0)`로 폴백하던 경로(`gdi_fallbacks: 37 → 0`)를 차단했습니다.
  - 어두운 숲 `[탐험] 피로 · 정화의 불` 1번(`갈레리우스 남동쪽 나무 군락`, `0.502, 0.278 → 0.493, 0.298`) 및 2번(`서쪽 길 마구간 북동쪽 · 디오클레티아누스 남쪽 개울 건너편`, `0.222, 0.422 → 0.278, 0.437`) 지도 핀을 실게임 스팀 스크린샷 플레이어 위치 화살표 기준으로 1:1 실측 보정했습니다(`games/hunger/data/map_guides.json`, `games/hunger/data/quest_tips.json`).

## v3.5.1 — 2026-12-20

### `HUNGER-HUD-3.5` 성능 분석 전면 반영: `DirectComposition + D3D11` 단일 고정 창 GPU 합성 상단 방향 HUD, 비동기 3-슬롯 스테이징 링 버퍼(`DO_NOT_WAIT`) 부분 영역 DXGI 캡처, 캡처/비전 ↔ 렌더링 스레드 분리 & 웹 설정 동기화/유휴 SQL/타이머 누수/급회전 스파이크 정지 해결
- **`DirectComposition + D3D11` 단일 고정 창 GPU 합성 표시 엔진 도입 (`core/dcomp_hud.py`, `compass_overlay.py`, `build_tools/build_exe.py`)**:
  - 기존 최대 6개의 투명 Win32 창(`WS_EX_LAYERED`)이 화면 회전 시 `UpdateLayeredWindow`(`10초 388~684회`)와 `SetWindowPos`/`DeferWindowPos`(`607회`)를 반복 호출하던 다중 윈도우 구조를 OS 공식 GPU 합성 엔진인 **`DirectComposition + D3D11`(`dcomp.dll` + `d3d11.dll`) 단일 고정 투명 창(`WS_EX_NOREDIRECTIONBITMAP`)**으로 교체했습니다.
  - 각 핀(`pin_id`)이 영속 `IDCompositionVisual` 그룹(`pill_visual` + 독립 슬라이딩 `12×8` `tick_visual` + `IDCompositionEffectGroup`)에 매핑되어, 주변부 알파 감쇠(`36°~72°`)는 텍스처 재업로드 없이 GPU 합성 셰이더 `SetOpacity(float)`로 처리되고, 가장자리 클램프 시 방향 화살촉(`tick_visual`)도 GPU 오프셋만으로 미끄러지듯 이동한 뒤 단일 원자적 `IDCompositionDevice::Commit()`으로 제출됩니다.
  - 6핀 `360°` 연속 회전 실측 기준 **`UpdateLayeredWindow` `0회` · 창 위치 이동(`SetWindowPos`) `0회` · 주변부 페이드 텍스처 재업로드 `0회` · `present_frame` p50 `0.046ms` / p95 `0.253ms`**를 확인했으며, 하드웨어 DirectComposition 미지원 환경용 `SingleWindowArgbCompassPresenter`(단일 고정 ARGB 창) 및 `assign_items_to_slots`(핀 ID·비트맵 해시 우선 슬롯 재사용, 다중 ARGB 업로드 `388 → 284회` 감소) 폴백을 함께 갖췄습니다.
- **8.29MB 전체 화면 복사 제거 & 3-슬롯 스테이징 링 버퍼 `D3D11_MAP_FLAG_DO_NOT_WAIT` 비동기 DXGI 캡처 (`core/dxgi_capture.py`)**:
  - FHD 기준 `0.169MB`(`845×50`) 나침반 영역만 필요한 상황에서 직전에 수행되던 `8.29MB` 전체 화면 `CopyResource`를 제거(`direct_subregion=True`)하고, `D3D11_BOX` 서브 영역만 3-슬롯 스테이징 링 버퍼에 직접 `CopySubresourceRegion`으로 복사합니다.
  - 동기식 `Map(READ, 0)` 블로킹 대신 `D3D11_MAP_FLAG_DO_NOT_WAIT`(`0x100000`)로 완료된 슬롯만 읽고 `DXGI_ERROR_WAS_STILL_DRAWING`(`0x887A000A`) 발생 시 GPU를 기다리지 않고 즉시 이전 완료 프레임을 사용하며, 마우스 커서만 움직인 프레임(`LastPresentTime == 0`)은 GPU 복사 자체를 생략합니다(단계별 실측 p50: `acquire 0.009ms`, `gpu_copy 0.029ms`, `map 0.018ms`).
- **캡처/비전 스레드 ↔ 렌더링 스레드 완전 분리 · 급회전 저신뢰 스파이크 정지 버그 · 상태 동기화 경합 · 타이머 누수 해결 & `A~F` 분리 진단 API (`compass_overlay.py`, `store.py`, `hover_ui.py`, `core/overlay_engine.py`, `map_overlay.py`, `app.py`, `core/api_service.py`, `core/api_platform_mixin.py`, `local_api.py`)**:
  - `CompassCaptureWorker`(캡처 + 파노라마 NCC 방위 판독)와 `CompassNativeSpriteHUD`(렌더링 + `dt` 보간 + `PeekMessageW`)를 스레드 안전 최신값 메일박스로 완전 분리하여 캡처에 `45ms` 지연이 주입되어도 HUD 보간 프레임이 멈추지 않습니다.
  - `0°→90°` 또는 `180°→270°` 급회전 직후 정지 시 저신뢰(`conf=0.30~0.35`) 스파이크 보류 프레임의 썸네일이 `last_strip_thumb`에 캐시되어 다음 프레임부터 `is_same`으로 영구 정지하던 버그를 해결해 즉시 다음 프레임(`65~85ms`)에서 재판독·확정(`90.0°` / `270.0°`)되도록 수정했습니다(연속 판독 실패 시 `1.80초` 만료 숨김 유지).
  - `Store.sync_external_changes(consumer)` 소비자별 외부 변경 시퀀스를 도입해 나침반의 `db_revision_token()`이 `PRAGMA data_version` 변경을 가로채 웹에서 나침반 HUD를 `OFF`로 저장해도 데스크톱에서 계속 `ON`으로 남던 버그를 해결했고(`111 → 000`), 활성 지도·내 위치가 없는 유휴 틱의 SQL 조회를 **`5회 → 0회`**로 제거했으며 HUD `OFF` 전환 시 유휴 DXGI 캡처 세션을 즉시 닫습니다.
  - 자동 퀘스트 추적(`HoverBar._poll_quest_results`)의 중복 `root.after` 예약 누수(`10초 대기 타이머 50개 → 1개`)와 `ArgbOverlaySurface.present` / `batch_reposition_surfaces`의 Win32 실패 반환값(`0`) 무시로 인한 위치 불일치·미재시도 버그를 수정하고, `]` 지도 드래그 중 무업로드 `SetWindowPos` 즉시 평행이동을 추가했습니다.
  - 실게임 CapFrameX 원인 분리 실험(조건 `A~F`: `off`, `capture_only`, `capture_and_detect`, `render_only`, `multi_argb`, `single_argb`, `dcomp`)과 인메모리 지연 통계를 코드 수정 없이 제어·조회할 수 있는 `GET/POST /api/diagnostics/hud`를 추가했습니다.

## v3.5.0 — 2026-12-20

### 창고 스크롤 부분 테두리 복원 & `vhash` 병합, 순수 `ctypes` DXGI GPU 캡처 + 고정 크기 하드웨어 스프라이트 상단 방향 HUD(임시 핑 1Hz 프레임 드랍 해결), 퀘스트별 비전투 실전 공략 팁 62종 & 아이템별 드롭 위치·확률 표시/수집기(`SYNC_ITEM_LOCATIONS.bat`)
- **창고 스크롤 상·하단 잘린 테두리 복원 · 64-bit `vhash` 스크롤 겹침 병합 · 워커 스레드 안전 `IconLibrary` (`vision_v2/geometry.py`, `vision_v2/engine.py`, `vision_v2/matcher.py`, `auto_stock_sync.py`, `store.py`)**:
  - 일반 보관함(10열)·무기 보관함(5열) 스크롤 뷰포트 경계에서 위/아래 테두리가 일부 잘린 행과 밝은 아이콘 아트워크에 1변이 가려진 내부 슬롯(`3/4` 변 유효성 검증)을 격자 위상 기반으로 복원했습니다(하단 잘림 슬롯은 수량 숫자 잘림 오독을 막기 위해 `qty=None`으로 보류 후 다음 페이지에서 승격).
  - 우측 `'아이템'` 랜드마크가 고정된 상태에서 좌측 보관함만 미세 스크롤될 때 이전 Y좌표 캐시가 남지 않도록 스크롤 격자 중간 행 테두리 정합을 검증하며, 중앙 `20%~78%` 아이콘 코어 기반 64-bit 지각 해시(`vhash`, `~4µs`) 대조와 비중복 `1줄` 엄격 폴백(`≥6칸 비교 · ≥90% 일치 · 타 행 경쟁 0건`)으로 `"스크롤 겹침 구간(2줄 이상 일치)을 찾지 못해 병합을 보류했습니다"` 오류를 해소했습니다.
  - 또한 백그라운드 호버/전체슬롯 스레드에서 `IconLibrary._sync_from_store_if_stale()` 진입 시 발생하던 `sqlite3.ProgrammingError: SQLite objects created in a thread can only be used in that same thread`를 별도 읽기 전용 파일 커넥션으로 근본 수정했습니다.
- **순수 `ctypes` D3D11 + DXGI Desktop Duplication GPU 캡처(`0.021ms`) & 전용 Win32 하드웨어 스프라이트 풀 방향 HUD (`core/dxgi_capture.py`, `core/overlay_engine.py`, `compass_overlay.py`, `hotkey_hud.py`, `quest_auto_sync.py`)**:
  - 임시 핑 활성화 시 매초 주기적 프레임 드랍을 일으키던 3대 원인(① `GetDC(0)` + `BitBlt(SRCCOPY)`의 Windows 11 DX12 Independent Flip 스왑체인 동기화 `78ms` 블로킹, ② 다중 핀 간격 `±1px` 변화에 따른 `tight_crop` 가변 폭 `CreateDIBSection` 재할당 + `GetDC(None)` + `UpdateLayeredWindow` 재업로드, ③ Tkinter `MainThread` 단일 스레드 타이머 경합)을 전면 재설계했습니다.
  - 외부 패키지 설치 없이 OS 내장 `d3d11.dll`/`dxgi.dll`만 사용하는 `DxgiRegionCapturer`(`IDXGIOutput1::DuplicateOutput` VRAM 캐시 텍스처 + `CopySubresourceRegion`, 30회 실측 평균 `0.021ms` · GDI 대비 평균 오차 `0.01` · `WDA_EXCLUDEFROMCAPTURE` 누출 `0.0000` · Auto-HDR FP16/R10G10B10A2 자동 톤매핑 · 헤드리스 자동 GDI 폴백)를 구현해 방향 HUD와 `capture_window_region_bgr_fast` 전역 캡처 경로에서 `GetDC(0)`/`BitBlt`을 제거했습니다.
  - `ArgbOverlaySurface.present`의 `GetDC(None)`/`ReleaseDC`를 제거하고, 상단 방향 HUD를 전용 네이티브 Win32 스레드(`_NativeCompassSpriteRuntime` + 자체 `PeekMessageW`)가 소유하는 고정 크기(`264×32`, DIB 재할당 `0회`) 하드웨어 스프라이트 6개 풀(`BeginDeferWindowPos` 원자적 위치 이동, 120프레임 회전 중 `114/120` 프레임 무업로드 이동)로 전환했으며, 단축키 안내 HUD도 상태 미변경 시 Win32 호출 `0회` 및 접힘 상태 `900ms` 유휴 백오프를 적용했습니다.
- **퀘스트별 비전투 실전 공략 팁(`tip_ko`) 62종 통합 (`games/hunger/data/quest_tips.json`, `quest_map_guide.py`, `raid_briefing.py`, `core/api_service.py`, `map_overlay.py`, `web_ui/views/briefing_view.js`, `web_ui/views/quests_map_view.js`)**:
  - HUNGER Companion 공식 가이드와 웹 커뮤니티 검증 워크스루(MetaForge · GMTreks · Space4Games · Mobalytics)를 교차 조사해 상인/후반 지역 해금 선행 의뢰(`약간의 뇌물`→`시나이산에서 내려와`, `그림자를 밀어내며`→`지하 납골당 열쇠`), 열쇠/창문 우회로, 동굴·지하실 인계철선 함정 우회, 금고 분할 반출, 동일 구역 묶음 동선 등 비전투 실전 팁을 한패 별칭(`꼭 필요한 것들` 등)까지 매핑해 웹 `출격 브리핑`, `퀘스트 & 지도` 타임라인/핀 상세, 인게임 `]` 지도 핀 호버 카드에 함께 표시합니다.
- **아이템별 드롭 위치·확률(`%`/`1/N`) 표시 · 지도 파밍 핫스팟 레이어 & HUNGER Companion 자동 수집기 (`core/item_locations.py`, `tools/sync_companion_item_locations.py`, `SYNC_ITEM_LOCATIONS.bat`, `Database/00_HungerAssistant_Schema_Master.sql`, `core/api_platform_mixin.py`, `local_api.py`, `web_ui/item_locations_ui.js`, `games/hunger/data/item_locations.json`)**:
  - 외부 마스터 테이블 `HA_ItemDropSource`·`HA_ItemSpawnPoint` 및 뷰 `HA_V_ItemBestDropSource`를 추가하고, 채집 노드 32종 + 핵심 컨테이너 18종의 전 등급(`b1~b4`, `v`/`vr` 카드 전체) 드롭 확률과 `4096×4096` 정규화 좌표를 추출한 초기 시드(**아이템 314종 · 획득처 2,200건 · 지도 스폰 좌표 5,400곳**)를 기본 탑재했습니다.
  - 아이템 상세 서랍에서 컨테이너·채집·월드 배치·상인별 확률 배지(`%` · `1/N` · `직업 Lv.` · 수량 범위)와 맵별 스폰 지점 수를 바로 확인하고 1클릭으로 `퀘스트 & 지도` 파밍 위치 레이어로 이동할 수 있으며, 지도 탭 상단 검색창에서 원하는 아이템의 스폰 지점과 밀집 핫스팟(`H1~H4`, 클릭 시 인게임 상단 방향 HUD 임시 핑 즉시 등록)을 표시합니다.
  - 사용자가 언제든 전체 69종 컨테이너나 특정 아이템(`SYNC_ITEM_LOCATIONS.bat --item "위석"`) 또는 브라우저 `Ctrl+S` 저장 HTML(`Import\아이템위치` 폴더 또는 웹 UI `[+ HTML 추가]` 버튼)로 데이터를 안전하게 확장할 수 있는 수집 프로그램을 함께 제공합니다(403/429 감지 시 우회 없이 즉시 안전 저장·중단, 개인화 테이블 무변경).

## v3.4.0 — 2026-12-20

### 외부 독립 코드 리뷰 및 재현 스위트(`HUNGER-review` / `HUNGER-reproduction`) 전 항목 해결: 공통 처분·금고 위험 분리 엔진, 캐릭터 격리(HTTP 409)·개인 목표 보호·반출 쌍 되돌리기, 단일 슬롯 변경 감지·`±2~4px`/`×0.60`/이색 변별·O(1) 템플릿 등록, 다중 핀 개별 보정·나침반 잔상 만료·숙련 규칙 정합 & 반응형/WCAG AA/자율성 UX
- **1순위 — 모든 화면의 판매·보호·교체 판단 단일 엔진 통합 및 금고(`safe_pocket`) 위험 분리 (`recommendation.py`, `core/triage.py`, `loot_hint.py`, `valuation.py`, `store.py`)**:
  - `evaluate_disposal_plan()`과 프로필별 금고 수량(`stash.safe_pocket.p{pid}.v1`, DDL 변경 없음)을 추가해 **창고 확정 수량 · 일반 가방(사망 시 손실) · 금고 보호(사망 시 보존) · 탈출 성공 시 총 확보량 · 퀘스트/제작/개인 목표 예약 수량**을 분리 계산합니다.
  - 귀환 정산(`build_post_raid_triage`), 인게임 `F4` 가방 정산 미리보기(`summarize_live_bag_triage`), 원정 가방 교체 추천(`full_bag_swap_line`), 수동 가치 평가(`valuation._safe_bag_slots`)를 모두 동일 엔진에 통합해 ① 개인 목표 설정 품목 안전 판매 오분류, ② 미래 퀘스트(`FutureQuestNeed`) 직렬화 `TypeError`, ③ 의약품·미확인 품목 판매 허용 불일치, ④ 이미 충족한 퀘스트 때문에 고가 물품을 버리라는 손해 교체 추천, ⑤ 미습득 제작법(`recipe_known`) 속성 예외 및 수량 미상(`qty=None`) 묶음 칸 추측 교체를 전수 해결했습니다.
  - `HA_quotes` 상인 시세 조회 시 최근 7일 내 관측 시세를 30일 전 노후 이상치보다 우선 선택하도록 개선했습니다.
- **2순위 — 캐릭터 데이터 격리 · 개인 목표 보존 · 원자적 저장/반출 되돌리기 (`core/api_service.py`, `local_api.py`, `inventory.py`, `core/triage.py`, `core/raid_analytics.py`, `web_ui/app.js`, `web_ui/views/stash_view.js`)**:
  - `GET /api/health` 최상위 `db_revision`·`active_profile_id` 노출 및 `PATCH /api/items/<id>/stock`·`/pref`의 `expected_profile_id` 검증(`ProfileConflictError` → HTTP `409 Conflict`)으로 서랍 편집 도중 프로필이 전환되어도 타 캐릭터에 오기록되지 않습니다.
  - `update_item_stock`에서 모든 필드를 쓰기 전에 사전 검증하고 단일 트랜잭션으로 묶어 일부 값 오류 시 부분 저장이 발생하지 않으며, 상세 서랍에서 재고만 수정할 때 `personal_target`이 초기화되지 않도록 보호했습니다(`해제` 명시 버튼 분리).
  - `deposit_bag_to_stash`와 `inventory.undo`를 쌍 배치(`{batch}::stash` + `{batch}::bag`, `before_seen` 보존)로 연결해 반출 직후 1회 되돌리기로 창고와 가방 양쪽이 `NOT NULL` 무결성 오류 없이 정확히 복원됩니다.
  - 귀환 정산 출격 기록에 `triage_signature` 기반 `dedup_key` 멱등 갱신을 추가하고 미입력 비용을 `0`이 아닌 `null`로 기록해 중복 클릭 시 탈출 횟수·순이익이 부풀려지지 않습니다.
  - `list_items`가 최대 5,000종 전체 카탈로그에서 서버측 `category`·`macro`(`NEEDED`/`FUTURE`/`VALUABLE`/`EQUIP`) 선필터를 수행하고 웹 목록이 반환된 행을 숨김 잘림(`.slice(0, 180)`) 없이 정직하게 렌더링하며 분류 드롭다운 `[object Object]` 버그를 수정했습니다.
- **3·4·5순위 — 부분 인식/가림/오래된 미러 보호 · 단일 슬롯 변경 감지 · `F4` 복구 · 아이콘 정렬/저조도/색상 변별 & O(1) 템플릿 등록 (`quest_auto_sync.py`, `core/frame_broker.py`, `hover.py`, `hover_ui.py`, `core/inventory_mirror.py`, `auto_stock_sync.py`, `core/matching_math.py`, `vision_v2/matcher.py`)**:
  - `is_thumbnail_visually_same`(`max_peak_diff=24.0`)과 `compute_fast_fingerprint`(`32×18 INTER_AREA` 면적 평균)로 720p~4K 전 해상도에서 단일 `80×80` 슬롯 교체를 즉시 감지합니다.
  - `hover.Session`에서 `opencv_icon_first` 엔진의 `56/96/120px` 배율 슬롯 검증과 실패 시 재시도 예약을 복구하고, `HoverBar.scan_stash_now` 예외 콜백의 `exc` 자유변수 `NameError` 및 `_stash_scan_busy` 영구 잠금을 해결했습니다.
  - `SharedInventoryMirror`의 가림 칸 클린 복원 유효시간을 `8.0초`로 제한해 40초 전 구형 슬롯이 교체 후보로 노출되지 않게 했으며 `build_board_payload`를 활성 `profile_id`로 격리했습니다. `auto_stock_sync`는 같은 품목의 불확실(`uncertain`) 칸·가림 칸 존재 시 수량 감소를 보류하고 `max_stack` 초과 오독을 차단하며 무스크롤 단일 칸 수량 변경을 병합합니다. 일지/추적기 OCR 수량 충돌은 `"conflict_pending"`(`Q?`)으로 즉시 전달합니다.
  - `IconLibrary`에 무채색 노출 이득·바이어스 정규화 + `p10` 배경 분리 전경 색차 검증(`_exposure_chroma_diff`)과 미확정 시 `±2~4px` 배치 정렬 탐색(단일 BLAS SGEMM)을 도입해 합성 64종 기준 `±1~4px` 이동 **`64/64`**, 밝기 `×0.60` **`64/64`**, 미등록 동형 이색 오채택 **`0/64`**를 달성했습니다. 또한 `store.icon_template_version`(blake2b 다이제스트 포함) 사전 동기화로 수동 아이콘 재할당 덮어쓰기를 방지하고, 용량 버퍼 + 인코딩/특징 캐시로 `N=1,499` 신규 등록 비용을 **`692ms → 64ms`**, 재로드를 **`586ms → 44ms`**로 단축했습니다.
- **6·7·8순위 — 다중 핀 개별 보정 · 나침반 잔상 만료 · 열쇠 휴대 판별 · 숙련 규칙 정합 · 반응형/WCAG AA/정책 문구 정리 (`quest_map_guide.py`, `core/map_bookmarks.py`, `compass_overlay.py`, `map_overlay.py`, `hotkey_hud.py`, `raid_briefing.py`, `core/mastery_roadmap.py`, `growth.py`, `web_ui/*`, `games/hunger/game_spec.json`, `core/launch_hub_tk.py`)**:
  - 모든 지도 퀘스트 핀에 고유 `pin_id`를 부여해 다중 지점 퀘스트(예: 감시탑 4곳) 보정 시 선택한 지점 1곳만 이동하도록 수정했고, 웹 계획용 임시 핀(`activate_map=False`)이 인게임 나침반 활성 맵을 덮어쓰지 않으며 영구 북마크 방위각도 감지된 플레이어 위치를 기준으로 계산합니다(`45초` 경과 시 `~거리 (지도 재확인)` 표시).
  - `CompassHudController`가 판독 실패(`miss`) 프레임을 기준 썸네일/지문으로 저장하지 않도록 수정해 검은 화면 연속 시 `1.80초` 뒤 정확히 숨겨지며, 인게임 북마크 호버 삭제는 현재 그려진 객체의 고유 `bookmark_id`/`temp_id`로 삭제합니다.
  - 라디얼 키를 `F4`로 설정했을 때 단축키 HUD의 중복 `F4` 표기를 제거하고, 출격 브리핑은 실제 휴대(`bag`+`safe_pocket`) 열쇠만 `지참 확인`으로 분류(`창고에서 챙기기` 분리)·중복 없는 고유 의뢰 총계·0건 시 `선택 대기(F5 안내)`를 표시하며, `Lv.1(0pt)` 즉시 투자 오표시 제거 및 91pt 3종 프리셋 전 단계의 계열 누적 포인트·캡스톤 규칙 정합을 완료했습니다.
  - 웹 UI에 `800×900` 좁은 창 상단 반응형 내비게이션·프로필 바 유지, `.btn-primary` WCAG AA 명도 대비(`>7.2:1`), `28×28px` 스텝 버튼(`aria-label` 및 키보드 `Enter`/`Space` 지원), `1–180 / N` 서버 페이지네이션·필터 초기화·정리 후보 열(`처분 수량`/`보존`/`확보 칸`) 수정, 자율성 존중 문구, 그리고 미실측 `"프레임 저하 0%"`·`"0ms"` 제거 및 공식 EULA 책임 고지 정밀화를 반영했습니다.
- **실게임 지도 HUD 렉 근본 해결 및 루팅·호버 프레임 드랍 5대 병목 추가 제거 (`map_overlay.py`, `core/overlay_engine.py`, `core/vision_ops.py`, `vision_v2/matcher.py`, `vision_v2/engine.py`, `vision_v2/geometry.py`, `vision_v2/hover_bridge.py`, `hover.py`, `hover_ui.py`, `full_slot_overlay.py`, `stash_planner.py`, `hotkey_hud.py`, `core/triage.py`, `core/ai_commander.py`)**:
  - **듀얼 네이티브 Win32 ARGB 지도 HUD 전환**: Windows DWM 하드웨어 플립(Independent Flip/MPO)을 해제해 지도 오픈 내내 프레임 드랍을 유발하던 `1920×1080` `Tkinter Canvas` 컬러키(`LWA_COLORKEY`) 창과 25회 동기 `canvas.bbox()` 측정을 제거하고, 정적 핀 베이스(`map_pins`)와 국소 호버 카드(`map_hover`) 두 개의 32-bit Premultiplied ARGB `UpdateLayeredWindow` 표면 + 희소 알파(`alpha > 0`) 변환(`22ms → 1.5ms`)으로 전환했습니다(마우스 이동 시 베이스 재도장 `0ms`).
  - **지도 패닝 `Pan-First` 2D FFT & 동시 스캔 경합 차단**: 지도 패닝 시 직전 배율을 우선 검증해 19개 스케일 FFT 대신 3개 미세 스케일만 정밀 탐색(`320×320` 패치 `~22.7ms`)하고 단일 상주 데몬 스레드로 뷰포트를 추적하며, 지도 탐지/표시 중 `HoverOCR`(`170~232ms` 충돌)·`FullSlotOverlay`·`CompassHud`·자동 퀘스트 스캔을 즉시 중단합니다.
  - **전 해상도 `1080p~4K` 썸네일/지문 무할당 블록 합산**: `1920×1080` 전체 프레임에서 `25MB float32` 버퍼를 두 번 할당하던 `frame_thumbnail_u8` + `frame_fingerprint` 경로를 2단 정수 블록 합산 + 썸네일 재사용으로 통합해 프레임 변경 판정 비용을 **`345.4ms → ~10ms` (`34×` 단축)**로 줄였습니다.
  - **다중 슬롯 벡터 배치 매칭(`identify_batch`) & 빈 커서 호버 `<4ms` 기각 & 루팅 중 SQLite 무쓰기**: `np.partition` O(M) 분위수 계산 + 2-SGEMM 배치 리사이저 + 다중 슬롯 단일 행렬곱 매칭(`identify_batch`) 및 무랜드마크(`landmark=None`) 슬롯 테두리 캐시 유지로 80칸 미인식 분석을 콜드 **`3,052ms → ~380ms`** / 캐시 **`2,540ms → ~59.5ms`**로 단축했습니다. 호버에서는 파이프 전송 전 네이티브 `BitBlt` 하이라이트·툴팁 사전 게이트와 무-IPC `try_icon_first_on_frame`으로 빈 공간 `Hover MISS`(`156ms + 78ms`)를 **`<4ms`**로 줄였고, 패시브 호버/전체슬롯의 `bag_observed_used` SQLite 쓰기를 인메모리 캐시(`persist_used=False`)로 전환해 루팅 중 `External SQLite write detected` 연쇄 재분석을 차단했습니다.
  - **상단 방향 HUD(`compass_hud`) 핑 활성화 시 3D 시점 회전 프레임 드랍 해결 & 실게임 CapFrameX JSON / 신규 스크린샷 검증 반영 (`compass_overlay.py`, `core/overlay_engine.py`, `vision_v2/hover_bridge.py`, `vision_v2/geometry.py`, `auto_stock_sync.py`, `tools/measure_live_perf.py`)**: 수직 비겹침 캡처 기하(`locked_baseline_y` `845×50` 상주 Win32 `CreateDIBSection` 재사용 `9.77ms → 5.46ms`, 픽셀량 `65%` 감소)로 `WDA_EXCLUDEFROMCAPTURE` 없이 자가 가림을 원천 차단해 Windows 11 Hardware MPO / Independent Flip(`99.75%` 실측 유지)을 보존하고, 알약 RGBA 스프라이트 캐시(`@lru_cache`) + 국소 타이트 크롭(`564×44 → 107×44`) + 무업로드 `SetWindowPos` 수평 이동(`0.95ms`) + 시야각(`±72°`) 밖 목표 `0.026ms` 무렌더링 단락을 적용했습니다. 또한 CapFrameX `ON.json`/`OFF.json` 및 신규 스팀 스크린샷 8종(4쌍) 실측에서 발견된 ① 보관함 흰색 용량 입력창 외곽선·`[+]` 버튼 간섭 오독(`191/1931`·`122/301` → 최대 연결요소 분리 + 1px 백색 블리칭으로 `191/193`·`22/30` 4/4 정확 판독), ② 무기 보관함 빈 칸 호버 그라데이션 비어 있음 오판(`23 → 22/30` 정확 일치), ③ 실시간 화면 호버 시 무툴팁 슬롯의 PowerShell `CopyFromScreen`(`78~237ms`) 사전 차단(`detect_tooltip` 선검증 `~5ms`), ④ `tools/measure_live_perf.py` CapFrameX `.json` 네이티브 파싱을 반영했습니다.
  - **원정 결과 정산(`POST /api/triage/settle`) · 인게임 금고(`safe_pocket`) 자물쇠 격자 자동 시각 분리 · `F6` 단축키 HUD 완전 숨김 · AI 코파일럿 잔여 감사 보완 (`vision_v2/landmarks.py`, `vision_v2/engine.py`, `vision_v2/hover_bridge.py`, `auto_stock_sync.py`, `core/inventory_mirror.py`, `loot_hint.py`, `hover.py`, `hover_ui.py`, `core/api_service.py`, `web_ui/views/stash_view.js`)**: 실게임 금고 장착 전/후 스크린샷(`20261220165434_1.jpg`, `20261220173258_1.jpg`) 픽셀 계측을 바탕으로 `보관 무기`(`164×80` 와이드) 아래 하단 중앙 다이아몬드 자물쇠 배지가 달린 `80×80` 정사각형 `금고` 격자를 자동 복원하는 `restore_safe_pocket_grid`(`region="safe_pocket"`, 비장착 9종 오탐 `0건`, 장착본 `(80, 588)` 정확 복원, 자물쇠 중첩 60종 아이콘 매칭 `60/60` 및 오수량 `0/60`)를 추가했습니다. `F4` 및 웹 가방 동기화가 일반 `가방`(`bag`)과 `금고`(`safe_pocket`)를 분리 집계·반영·1클릭 되돌리기(가림 시 감소 보류, 비가림 빈 금고 시 `0` 정리)하며, 2D 미러 보드(`🔒 금고 격자 (사망 시 보존)`), 전체 슬롯 테두리, 실시간 호버(`🔒 금고 보호 슬롯` 처분 제외 + 가방 만석 시 `🔒 금고 빈칸 보관 가능` 안내), `settle_raid_outcome`(`탈출` 전량 반입 / `사망` 금고 보존·일반 가방 손실 + 1클릭 쌍 되돌리기 / `중단·미확인` 보류), `OpenCVHoverWorker` 캐시 기하 재사용(`else:` 누락으로 인한 빈 슬롯 호버 `77.6ms` 자기상관 재실행 제거 → `~5ms`), `F6` 단축키 HUD 완전 `Hide`, AI 전술 브리핑 0-퀘스트 중립 안내·열쇠 `status_ko` 정합·외부 프롬프트 기본 익명화(`include_all_profiles=False`)를 완성했습니다.
  - **3.4.0 독립 재분석(`HUNGER-3.4-comparison` / `HUNGER-3.4-reproduction` 12종) P0·P1·P2 전 항목 안정화 마무리 (`store.py`, `core/api_service.py`, `core/api_platform_mixin.py`, `core/profile_backup.py`, `inventory.py`, `auto_stock_sync.py`, `core/triage.py`, `core/raid_analytics.py`, `recommendation.py`, `loot_hint.py`, `raid_briefing.py`, `vision_v2/hover_bridge.py`, `vision_v2/matcher.py`, `vision_v2/engine.py`, `quest_auto_sync.py`, `core/frame_broker.py`, `core/map_bookmarks.py`, `compass_overlay.py`, `map_overlay.py`, `core/mastery_roadmap.py`, `core/ai_commander.py`, `web_ui/*`)**:
    1. **정산 캐릭터·버전 충돌 차단 & 단일 외부 트랜잭션 원자성 (`P0-1`)**: `POST /api/triage/deposit`·`/api/triage/settle`·`/api/economy/raids` 전체에 `expected_profile_id` 및 `expected_triage_signature` 검증(HTTP `409 Conflict`)을 확대하고, `Store.put`/`save_pref`에 `_commit=False` 옵션을 추가해 `update_item_stock`과 웹 상세 서랍이 변경된 필드만 사전 검증 후 단일 SQLite 트랜잭션으로 커밋·롤백합니다(동일 프로필 동시 가방/금고 변경 보존 및 잘못된 목표 입력 시 부분 저장 차단).
    2. **금고 포함 LIFO 통합 복구 · 중복 정산 멱등성 · PC 간 백업 금고 격리 (`P0-2`)**: `HA_InventoryChange` rowid 및 `raid_id`와 짝지은 프로필별 LIFO 금고 이력(`stash.safe_pocket_log.p{pid}.v1`)으로 `탈출`·`사망`·단독/동시 스캔 취소 시 창고·가방·금고가 `(5, 2, 1)`로 정확히 복원되며, `area` 사전 검증·동일 사망/탈출 요청 멱등 차단·`import_personal_backup` 시 `.p<pid>` 금고 키 리매핑을 적용했습니다.
    3. **가방→금고 이동 중복 집계 제거 & 화면·저장 재고 시점 통합 (`P0-3`)**: 무가림 전체 가방 스캔의 `0` 전이로 가방→금고 이동 후 탈출 시 이중 합산(`7`→`6`)을 해결하고, `F4` 미리보기 임시 금고 스냅샷·실시간 화면 가방+금고 기반 `evaluate_item` 재평가·`"Medical"`/`"Medicine"` 및 미확인 재고(`disposal_stock_uncertain`) 처분 허가 1:1 일치를 완성했습니다.
    4. **V2 실시간 호버 속성 수정 & 수량 변화 감지·배치 위치 탐색·즉시 재할당 동기화 (`P0-4` & `P1`)**: `vision_v2/hover_bridge.py`의 `vspec0.reference_width` 속성 오류를 해결하고, 무필름그레인 고대비 밝은 숫자 획 위상 서명으로 `1→2` 수량 변경 즉시 감지(`max_diff=101`), `identify_batch(grid_aligned=True)` 미확정 슬롯 한정 `±2~4px`/`(2,2)` 2단계 위치 복원(`12/12`), `identify`/`identify_batch` 진입 시 `icon_template_version` 자동 동기화를 적용했습니다.
    5. **경로·예산·견적 분리·익명화·대규모 목록 & 보조 모니터 UX (`P1` & `P2`)**: 구버전(v3.3) 퀘스트 단위 보정 복원, 나침반 `45초` 만료 경계 캐시 무효화, 임시 북마크 위치 재계산(`270°`) 및 `temp_id` 삭제, 정지 커서+지도 이동 즉시 핀 재선택, 기존 오프빌드 투자 시 `91pt` 예산 상한 엄수, 예상 수익 초안(`is_estimate_draft`)과 실제 생환율 통계 분리(미확인 지역 임의 추정 제거), 열쇠 우회 경로(`측면 창문 우회`) 반영 및 조건부 의뢰 분리, 외부 AI 프롬프트 활성·비활성 프로필명 전체 제거, 무제한(`5,001+`) SQL 서버 페이지네이션(`~16ms`) 및 보조 모니터 접이식 성장 로드맵·정산 분류 근거 펼침 UX를 반영했습니다.

## v3.3.0 — 2026-12-19

### 보조 모니터 인터랙티브 2D 인벤토리 격자 미러 보드(ON/OFF 공존), 설계↔게이밍 PC 개인 데이터 1클릭 JSON 백업·복원, 비전투 숙련 `Tier IV~VIII` 37종 공식 `Game.locres` 시드·동적 인식, 실게임 호버 미인식 보정 & 귀환 `F4` 정산·출격 원스톱 기록
- **보조 모니터 실시간 2D 인벤토리 격자 미러 보드 (`core/inventory_mirror.py`, `full_slot_overlay.py`, `hover_ui.py`, `core/api_service.py`, `local_api.py`, `web_ui/views/stash_view.js`, `web_ui/styles.css`)**:
  - 이미지 바이트를 메모리에 남기지 않는 경량 `SharedInventoryMirror`와 `GET /api/mirror/board`, `POST /api/mirror/config`를 추가했습니다.
  - 인게임 `F6` 전체 슬롯 오버레이와 동시에 작동할 뿐 아니라, **`F6` 오버레이를 완전히 끈 0-간섭 상태에서도 인게임 `F4` 또는 보조 모니터 `[지금 미러 스캔]`만으로** 창고(10열)·무기 보관함(`5×6` `2:1` 와이드)·가방·원정 필드 상자·상점 2D 슬롯 격자를 그대로 보조 모니터에 미러링합니다.
  - 각 셀에 실시간 추천 엔진(`Q!`/`Q?`/`보`/`미`/`₩`/`스`/`직`) 색상 테두리·태그·수량(`×N`)·잠금(`🔒`) 배지를 표시하며, 마우스 호버 슬롯 인스펙터 바와 1클릭 아이템 서랍 열기 / `🔒 보관 잠금` 즉시 토글을 지원합니다.
- **설계 PC ↔ 게이밍 PC 개인 데이터 1클릭 JSON 백업·복원 (`core/profile_backup.py`, `core/api_platform_mixin.py`, `local_api.py`, `web_ui/settings_drawer.js`)**:
  - 마스터 아이템 카탈로그(`items`), 서드파티 `.locres`, BYOK API 키(`ai.api_key*`)를 일절 내보내지 않고 모든 개인화 테이블(`HA_UserProfile`, `HA_StashInventory`, `HA_ProfilePreference`, `HA_UserQuestProgress`, `HA_UserObjectiveProgress`, `HA_UserSkill`, `HA_UserBuild`, 커스텀 `HA_Build`/`HA_BuildStep`, `HA_professions`, `HA_recipe_jobs`, `HA_MapBookmark`, `HA_quotes`, `HA_raids`, `HA_CustomItem`, 외형 제작·부분 소모 `submitted_qty`, 안전 설정 및 학습 아이콘 사전)만 직렬화하는 `play_assistant.personal_backup.v1` 포맷을 구현했습니다.
  - 복원 직전 자동으로 `.sqlite3.bak_before_import_*` 백업(최신 5개 유지)을 생성하며, 양쪽 PC의 학습 아이콘(`slot.icons.v1`)과 외형 제출량을 합치는 **안전 병합(`merge`)** 및 **전체 덮어쓰기(`replace`)** 모드를 웹 `⚙ 설정`에서 1클릭으로 제공합니다.
- **비전투 숙련 상위 티어(`Tier IV ~ VIII` 37종 · 총 68종) 공식 `Game.locres` 시드 & 스크롤·캡스톤 동적 인식 (`games/hunger/data/growth_seed.json`, `games/hunger/growth_ocr.py`, `growth.py`, `core/mastery_roadmap.py`)**:
  - 스팀 설치본 공식 `Game.locres` 읽기 전용 대조로 기교(`자물쇠 따기`·`후각`·`능숙한 채집가`·`강행군`·`여우 발`·`황금 손가락`·`빠른 따기`·`열쇠공`·`향상된 후각`·`향상된 정밀 포착`·`치장`·`채집의 달인`·`노련한 수색꾼`·`숨은 짐꾼`·`무기상`), 신체(`산소 공급`·`도자기 피부`·`부드러운 착지`·`혈액 순환`·`아드레날린`·`동맥 근육`·`독성`·`안정된 착지`·`미끄러운 피부`·`요령 있는 짐 꾸리기`·`탱크`), 생존(`예지`·`고정`·`수술`·`아나스타시스`·`신속한 버팀`·`장치 부수기`·`흔적 감추기`·`부분 회복`·`완전 회복`·`원거리 구호`·`두 번째 기회`·`강해지기`·`기적술사`) 37종과 선행 조건 8간선·`Lv.10→100(91pt)` 로드맵을 추가했습니다.
  - `_scan_mastery_tile_grid_dynamic`에서 스크롤된 `Tier IV+` 화면의 단일 타일 캡스톤 행(예: `탱크`), 온캔버스 라벨 앵커, 우측 상세 패널 설명문 매칭을 개방했습니다.
- **실게임 호버 미인식 보정 · 숙련 클릭 역행 방지 · 외형 부분 소모(`◇✓`) 반영 & 귀환 `F4` 정산·출격 수익 1클릭 기록 (`tooltip_icons.py`, `quest_ocr.py`, `games/hunger/cosmetic_craft_ocr.py`, `games/hunger/growth_ocr.py`, `growth_scan_overlay.py`, `core/triage.py`, `hover_ui.py`, `web_ui/views/stash_view.js`)**:
  - 실게임 `desktop.log` 분석으로 확인된 선행 `!`/`|`(`! 시큼한 마늘`, `! 조잡한 0법풀`), 후행 등급/경계 노이즈(`화려한 은피1`→`화려한 은패`, `타작 바구니 1`, `납골당 열쇠 1`, `신선한바게트 I` — 실제 로마 숫자 `납골당 I` 보존), 소유격 조사 `의`(`숫양의 뿔`→`숫양 뿔`), OCR 오독 별칭 17종(`마대 잡당`, `비를거리는 자의 손`, `슨집게` 등)을 프리뷰 안전 매칭으로 해소했습니다.
  - 외형(`[`) 스캔 시 제작 완료 스킨(`crafted`) 및 부분 소모 재료(`◇✓`, `~~×0~~` → `submitted_qty = required_qty`) 감지를 추가하고, 귀환 정산(`core/triage.py`)에서도 미소모 외형 재료를 `창고 보관` 버킷으로 자동 보호하며, 가방 `F4` 스캔 즉시 인게임 정산 요약 토스트 표시 및 웹 `창고 & 루팅` 1클릭 `[₩ 이번 정산 수익으로 출격 기록]` 버튼을 연동했습니다.
- **실시간 화면 가방 기반 원정 교체·합치기·패스·버리기 1순위 어드바이저 & 상단 방향 HUD 방위·각도 배지 제거 (`compass_overlay.py`, `map_overlay.py`, `vision_v2/engine.py`, `vision_v2/hover_bridge.py`, `full_slot_overlay.py`, `core/inventory_mirror.py`, `loot_hint.py`, `hover.py`, `hover_border.py`)**:
  - **상단 방향 HUD 중앙 방위·각도 표기 제거**: 인게임 상단 나침반 바(`남 · 남서 · 서`)와 중복되어 시선을 분산시키던 중앙 `000° 방위` 마이크로 알약을 제거하고 스트립 높이를 `58px → 44px`로 슬림화해 북마크·퀘스트 핀과 거리(`m`)만 깔끔하게 표시합니다.
  - **실시간 화면 가방(`SharedInventoryMirror`) 기반 교체·버리기 계산 복구**: 기존 `full_bag_swap_line`이 수동 동기화된 SQLite `bag` 재고만 참조하고 `opencv_icon_first`/좌측 상자 호버 시 가방 포화 여부를 놓치던 문제를 해결했습니다. `FullSlotOverlaySession`에서 가방 영역 한정 초경량 순수 NumPy 수량 판독(`read_bag_qty=True`, `<0.8ms`)과 툴팁 가림 전 클린 셀 복원 캐시를 결합해, 원정 중 수동 스캔 없이도 ① 상자 호버 시 **`교체 추천(퀘스트/외형재료/내직업/보관목표/미래퀘/+동)` · `묶음 합치기 가능` · `패스 권장`**(`2×1` 와이드 아이템 2칸 최저가 합산 비교 포함), ② 가득 찬 가방 내부 호버 시 **`버리기 1순위` · `버리기 보류`**(`Q!`/`Q?`/`보`/`미`/`스`/`직`/미습득 도안/열쇠/무기/방어구/약품 자동 보호)를 1~2줄 인-툴팁 스탬프에 즉시 표시합니다.
  - **`F6` 마스터 오버레이 토글 반전·재시작 OFF 초기화·중복 실행 충돌·원정 중 자가 종료 수정 (`hover_ui.py`, `hover.py`, `hover_ocr.py`, `win_ocr.py`, `vision_v2/hover_bridge.py`, `app.py`, `mini_bar.py`, `launcher.py`, `START.bat`, `local_api.py`)**: 상단 방향 HUD/지도 자동 감지가 먼저 켜진 상태에서 `F6` 또는 미니 바 `[F6 오버레이 OFF]` 클릭 시 슬롯·호버 오버레이가 켜지지 않고 반대로 전체 숨김(`hide_hud`)만 호출되던 반전 버그를 단일 `HoverBar.toggle_master_overlay()`로 통합 해결하고, 기동·재시작·프로필 전환 시 직전 `F6` 활성 상태(`overlay.enabled.v1`, 기본 ON) 자동 복원을 적용했습니다. 또한 원정 상자(`field_container`) 종료·화면 전환 시 일시적 `CopyFromScreen`/`HoverOCR` 예외나 `MiniControlBar` 포커스 상태의 `Esc`/`Unmap` 이벤트가 `HoverBar.stop()`을 호출해 전체 오버레이(슬롯 테두리·호버·지도·방향 HUD)를 통째로 꺼버리던 문제를 근본 수정하여, 명시적인 `F6` 토글 외에는 오버레이가 절대 스스로 꺼지지 않고 워커만 자동 재초기화·유지되도록 보강했습니다.
  - **`경험치` 다이아몬드 타임라인 캐릭터 레벨·XP 자동 동기화(`[` & `{` `Shift+[`) 및 비게임 창 전역 단축키 자동 해제 (`games/hunger/growth_ocr.py`, `growth_scan_overlay.py`, `app.py`, `mini_bar.py`)**: 인게임 `경험치` 탭의 수평 다이아몬드 이정표(`<39> <40> <41> <42>`, 금색 달성 테두리 판별 + 맨해튼 마스킹 `3×` 숫자 OCR + 등차수열 합의 투표)와 하단 휘도 분리 `cur_xp / next_xp`(`5,150 / 13,345`)를 실시간 판독해 `[` 또는 `{`(`Shift+[`) 입력 즉시 활성 프로필의 `character_level`과 경험치를 동기화합니다. 또한 저수준 훅 없이 게임 창 포그라운드 전환(`0x8003`)에 맞춰 `RegisterHotKey`/`UnregisterHotKey`를 동적 제어해 디스코드·카카오톡·브라우저 등 일반 채팅이나 타 프로그램 사용 중에는 `[`·`{`·`]`·`\`·`F4`~`F7` 키가 일절 가로채이지 않도록 개선했습니다.
  - **HUNGER Companion 도감 외형(스킨) 195/195종 재료 100% 전수 시드 및 DB 동기화 (`SYNC_COSMETICS.bat`, `tools/sync_companion_cosmetics.py`, `core/profession_cosmetics.py`, `recommendation.py`, `games/hunger/data/profession_and_cosmetics.json`)**: `hunger-companion.com` 전 페이지(43개 카테고리: 6캐릭터 의상 67종 · 18무기 외형 76종 · 19가방 외형 52종)와 `Import/외형` · `Import/companion_html` 하위 저장 HTML을 재귀 병합하고, 악센트 문자 NFKD 정규화(`Attachés Fold` → `음유시인의 동전 주머니 - 수행원의 접이식 가방`) 및 레벨 해금 구간(`존경받는 전설 Lv.80`, `도망치는 애송이 Lv.10`~`당찬 숙련공 Lv.30`) 보정을 적용해 제작 가능한 **195/195종 전체 외형(총 603건 재료 요건, 미매핑 `0건`)**을 개인 상태(`discovered`/`crafted`/`submitted_qty`) 손실 없이 완벽히 반영했습니다. 또한 `build_cosmetic_item_index`가 활성 캐릭터의 현재 레벨(`unlock_level <= character_level`)을 자동 판별해 해금 완료된 레벨업 의상을 즉시 활성 `외형(스킨)`으로 격상하되, 아직 도안을 획득하지 않은 131종의 랜덤 드랍 도안(`locked_drop`) 재료는 발견/추적 전까지 창고 정리·귀환 정산을 과도하게 잠그지 않도록 정밀 분리했습니다.
  - **호버 오버레이 미작동(`slot.tooltips.v1` 1,500건 한도 초과) 영구 해결 및 원정 상자·창고 프레임 드랍 4대 병목 제거 (`tooltip_icons.py`, `vision_v2/hover_bridge.py`, `vision_v2/engine.py`, `vision_v2/matcher.py`, `store.py`, `full_slot_overlay.py`, `hover_ui.py`, `map_overlay.py`, `compass_overlay.py`)**:
    1. **호버 카드 먹통 + 연속 프로세스 재스폰 원인 해결 (`tooltip_icons.py`)**: 실게임 37분간 `slot.tooltips.v1`이 동일 아이템 밝기 미세 변종(예: `조잡한 탄약` 52건)으로 `LIMIT = 1500`에 도달해 `ValueError("툴팁 기록 한도에 도달했습니다...")`가 50회 연속 발생하며 호버 카드를 띄우기 전에 중단시키고 매번 `powershell.exe`+`csc.exe` 재기동을 유발하던 문제를 해결했습니다. `compact_tooltip_icons()`로 아이템당 최신 4개 변종 상한·근접 중복(`L1 ≤ 12`) 무쓰기·FIFO 자동 정리를 도입(충돌 마커 `""` 보호 100% 유지, 실사용자 DB `1,500 → 749`건 / `267KB → 133KB` 즉시 압축 · `261`종 전수 보존)하여 한도 예외가 절대 발생하지 않습니다.
    2. **상자·가방 닫을 때(`Tab`)마다 발생하던 `powershell.exe` 재기동 & `115.7ms` Tk 메인 스레드 멈춤 제거 (`WarmHoverBackend`, `vision_v2/hover_bridge.py`, `hover_ui.py`)**: OS 커서가 숨겨지는 3D 이동 복귀(`Session._reset()`) 시에도 유휴 `HoverOCR`(`powershell.exe`) 프로세스와 메모리에 로드된 `IconLibrary`를 종료하지 않고 `WarmHoverBackend` 풀에 상주 유지해, 다음 상자 오픈 시 프로세스 기동 `0회` · 라이브러리 로드 `0.01ms`로 즉시 반응합니다(`F6` 마스터 OFF 시에만 완전 종료).
    3. **비템플릿 DB 쓰기 자가 무효화 및 `'아이템'` 랜드마크 툴팁 가림 시 `800ms` 콜드 2D FFT 제거 (`store.py`, `full_slot_overlay.py`, `vision_v2/engine.py`)**: `store.icon_template_version`을 분리해 가방 관측 칸수(`record_observed_capacities`)·상점 시세·퀘스트·재고 기록 시 `IconLibrary.reload()`(`115.7ms`)와 레이아웃 캐시 무효화가 발생하지 않도록 차단했고, 좌측 패널·비교 툴팁이 우측 `'아이템'` 모자이크 아이콘을 가릴 때도 활성 하이라이트 슬롯 + 캐시 격자 테두리 정합 검증으로 `_LayoutCache`를 유지해 `750~814ms` 콜드 재분석 대신 `~40ms` 웜 캐시 히트로 처리합니다.
    4. **백그라운드 캡처 스레드 중복 제거 (`compass_overlay.py`, `map_overlay.py`)**: 3D 이동 중 초당 7.4회(`444회/분`) 스레드를 생성·소멸하던 `CompassHudController`를 단일 상주 데몬 스레드(`SimpleQueue`)로 전환하고, 전체 슬롯·성장·라디얼 오버레이가 이미 열려 있을 때 `MapAutoOpenProbe`의 주기적 `160×160` `BitBlt` 탐지를 억제했습니다.

## v3.2.0 — 2026-12-18

### 지도 내 위치(빨간 화살표) 자동 시각 감지, 상단 방향 HUD(나침반) 실시간 ARGB 내비게이션, 이번 판 한정 임시 북마크(`휠클릭`/`Alt+T`), 인게임 북마크 호버 1키 삭제(`Delete`/`Alt+X`) & `M` 지도 자동 표시(`Alt+]` 자동/수동 전환)
- **원정 지도 내 위치(빨간 화살표) 자동 시각 감지 (`detect_player_arrow_on_map`, `core/map_bookmarks.py`, `map_overlay.py`)**:
  - 게임 메모리를 일절 읽지 않고(EAC 무개입), 지도를 열 때마다 1.0× 기본 배율부터 4.5× 확대/이동 뷰포트까지 양피지 배경 위의 진홍색 플레이어 위치 화살표(`R-G ≥ 52`, `R-B ≥ 62`, 양피지 주변 밝기 검증으로 좌우 검은 사이드바의 적색 UI 요소 완전 배제)를 시각적으로 검출해 `SessionMapNavigationState`의 맵별 기준 위치(`PlayerMapPosition`)를 자동 갱신합니다.
  - 감지된 내 위치를 기준으로 모든 영구 북마크·임시 북마크·진행 중 퀘스트 핀까지의 실시간 방위각(`0°~360°`, 8방위 한글)과 거리(`m`)를 계산해 인게임 지도 핀 호버 카드, 상단 방향 HUD, 보조 모니터 웹 지도에 동시 반영합니다.
- **상단 방향 HUD(나침반) 무-OCR 실시간 ARGB 오버레이 & 실게임 무깜박임(Anti-Flicker) 보강 (`compass_overlay.py`, `core/overlay_engine.py`, `hover_border.py`, `full_slot_overlay.py`, `map_overlay.py`, `hotkey_hud.py`)**:
  - 화면 최상단 나침반 바(`북 · 북동 · 동 · 남동 · 남 · 남서 · 서 · 북서` 또는 영문 `N..NW`)의 양측 흑색 윤곽 흰색 획(`..##..`)을 `1.0×` 원본 해상도에서 분리하는 `_extract_outlined_stroke_ridge()`와 단일 BLAS 8-글리프 국소 NCC 투표를 결합해 밝은 흐린 하늘·검은 나뭇가지·단풍 배경에서도 미스 `0건`(실게임 점멸 제보 영상 `186/186` 프레임 100% 연속 추적, 점멸 `14회 → 0회`)을 달성했습니다.
  - `CompassHudController`에 **`1.80초` 시간 기반 역광 홀드(`COMPASS_HOLD_TIMEOUT_SEC=1.80`)**(태양·구름 완전 역광 시에도 깜박임 0건 · OS 커서가 표시되는 인게임 메뉴/지도 진입 시 `is_os_cursor_visible()`로 `<16ms` 내 즉시 숨김), **`80ms` 백그라운드 캡처와 완전 분리된 `16ms(60fps)` UI 보간 타이머(`step_smooth_heading`, `Lerp=0.36`, 수렴 시 자동 정지 · 유휴 CPU `0%`)**, **`450ms / 34° / ±16°` 2프레임 스파이크 필터**, 그리고 정면(`±15°`) 타깃만 전체 지명을 표시하고 주변부 타깃은 초소형 알약(`Q1 340m`)+알파 감쇠로 줄이는 **중심 시선 집중(Focus-Expand) 슬림 시야 UX(`58px`)**를 적용했습니다.
  - `core/win32_window.py`·`map_overlay.py`에 1인칭 전투 중(`is_os_cursor_visible() == False`) 백그라운드 지도 탐지 캡처를 **0회**로 차단하는 하드웨어 커서 게이트와 `M` 지도 오픈 시 파워셸 OCR 프로세스 기동 없이 2D FFT 시각 매칭으로 **`~15~35ms` 만에 즉시 오픈**하는 Visual-First 패스트패스(기존 `1,745~2,628ms` 대비 50배 이상 단축), `core/overlay_engine.py`·`hover_border.py`·`full_slot_overlay.py`의 `HWND`당 1회 `WDA_EXCLUDEFROMCAPTURE` 캐싱 및 `0.90s` 지도 종료 후 재오픈 쿨다운을 함께 적용했습니다.
  - 나침반 바 바로 아래에 자체 32비트 Per-Pixel Premultiplied ARGB `ArgbOverlaySurface`(`UpdateLayeredWindow` + 클릭 통과 `WS_EX_TRANSPARENT` + 자가 가림 없는 `WDA_EXCLUDEFROMCAPTURE`)로 **이번 판 임시 북마크(`◆` 시안 `#38BDF8`) · 영구 북마크(`★` 카테고리 색상) · 현재 맵 진행 중 퀘스트(`Q!` 에메랄드 `#53F291`)** 방향 핀과 거리(`m`), 시야각(`±92°`) 밖 좌/우 가장자리 방향 배지를 실시간 정렬 표시하며, 지도·인벤토리·상점·일지·Esc 메뉴 진입, 창 비활성화, `F6` 전체 숨김 시 즉시 완전 숨겨집니다(유휴 CPU/GPU `0%`).
- **이번 판 한정 임시 북마크 & 인게임 핀 호버 1키 간편 삭제 (`core/map_bookmarks.py`, `core/overlay_engine.py`, `map_overlay.py`, `core/api_service.py`, `local_api.py`, `web_ui/*`)**:
  - SQLite에 기록되지 않고 현재 실행 세션에서만 유지되는 `TemporaryMapBookmark`를 추가했습니다: 인게임 지도 위에서 **`마우스 휠 클릭` 또는 `Alt+T`**(웹 `⚙ 설정` 변경 가능)로 커서 위치에 즉시 핑을 찍고, 같은 임시 핀 위에서 다시 누르면 즉시 해제되며, **`Alt+Shift+X`**로 현재 맵 임시 북마크를 한 번에 비울 수 있습니다(`POST /api/maps/temp-bookmarks`, `DELETE /api/maps/temp-bookmarks/<id>`, `DELETE /api/maps/<map_id>/temp-bookmarks` 및 웹 `퀘스트 & 지도` 탭 `◆ 임시 북마크` 모드 연동).
  - 인게임 지도에서 **영구 북마크(`★`) 또는 임시 북마크(`◆`) 핀 위에 마우스를 올린 채 `Delete` 또는 `Alt+X`**(60%/텐키리스 호환)를 누르면 확인 창이나 포커스 탈취 없이 즉시 삭제됩니다.
- **인게임 지도 오버레이 자동 표시(`M`) ↔ 수동(`]`) 모드 실시간 전환 (`map_overlay.py`, `app.py`, `mini_bar.py`, `hotkey_hud.py`, `web_ui/settings_drawer.js`)**:
  - 지도를 열 때마다 `]`를 누를 필요 없이 인게임 원정 지도가 감지되면 자동으로 오버레이가 켜지고(`M` 길게 누름 홀드 열기 래치 및 수동 `]` 닫기 시 해당 지도 닫힐 때까지 재오픈 억제 포함) 닫으면 `<30ms` 내 숨겨지는 **자동 모드(`map_auto_open=True`)**를 기본 활성화했으며, **`Alt+]` 전역 단축키** · 미니 바 **`] 지도(자동)` 우클릭** · 웹 `⚙ 설정`에서 언제든 수동 모드로 전환할 수 있습니다.
- **초슬림 `인-툴팁 스탬프(1~2줄 미니 배지)` 호버 스킨 & 상점 패시브 매입 배율·입고 타이머 자동 수집/알림 (`hover_border.py`, `core/shop_passive_reader.py`, `hover.py`, `hover_ui.py`, `core/api_service.py`, `local_api.py`, `web_ui/settings_drawer.js`)**:
  - 인게임 툴팁 다크 톤(`#0D1317`)과 일체화된 1~2줄 초소형 스탬프 스킨(`overlay.hover_skin.v1="stamp"` 기본, `compact`/`full` 선택 지원)을 추가해 기존 다줄 카드 대비 시야 가림 면적을 약 72% 줄였습니다.
  - 상점 슬롯 호버 시 추가 키 입력 없이 상단 상인 헤더·남은 입고 시간(`0시간 4분 25초` 및 서체 OCR 변형 대응)과 우측 플레이어 판매 칸 하단 주화 가격(`금/은/동 → 동` 환산, 묶음 수량 자동 정규화 및 상인 판매가 이상치 배제)을 비동기 백그라운드로 읽어 `HA_quotes`에 자동 기록하고, 고배율(`≥ 1.05×`) 상인의 물품 갱신 **3분 전(`≤ 180초`) 1회 클릭 통과 알림 토스트** 및 `GET /api/economy/shop-status`를 제공합니다.
- **방향 HUD `내 핑만 보기(Alt+C)` 1키 토글 & 임시 경유지 번호 루트(`◈①→◈②→◈③`, `Alt+N`) (`core/map_bookmarks.py`, `compass_overlay.py`, `map_overlay.py`, `app.py`, `hover_ui.py`, `hotkey_hud.py`)**:
  - **`Alt+C`** 한 번으로 상단 방향 HUD에서 퀘스트 핀을 일시 숨기고 내 북마크(임시·영구)만 남기는 미니멀 모드를 즉시 전환합니다.
  - 임시 북마크에 생성 순서대로 `① → ② → ③` 경유지 번호와 지도 위 점선 루트 연결선을 자동 부여하고, **`Alt+N`**으로 현재 우선 경유지를 순환 전환합니다(다중 경유지 존재 시 우선 경유지만 상단 방향 HUD 주변부에서 상시 확장 표시).
- **숙련(`[`) 잔여·투자 후 잔여 포인트 자동 계산, 우측 `[강화]` 버튼 비가림 좌측 반투명(`74%`) 배치 & 화면 녹화 오버레이 노출 토글 (`growth.py`, `growth_scan_overlay.py`, `core/overlay_engine.py`, `web_ui/views/growth_view.js`, `web_ui/settings_drawer.js`)**:
  - 캐릭터 레벨 누적 획득 포인트(`max(0, Lv - 9)`) 대비 동기화 투자 합계·미동기화/전투 계열 추정분·현재 잔여 포인트·추천 스킬 단계별 배분 후 남는 잔여 포인트를 자동 계산해 인게임 `[` 오버레이와 웹 `캐릭터 & 성장` 탭에 동시 표시합니다.
  - 숙련 세부 계열 추천 카드를 우측 하단(`숙련 포인트`·`[초기화]`·`[강화]` 버튼 위치)에서 **좌측 안전 여백(`x = 12 .. min_tile_x - 22`, 좌하단 `[뒤로]` 위)**으로 완전 이전하고 `SetLayeredWindowAttributes(LWA_COLORKEY | LWA_ALPHA)` 반투명도(기본 `74%`, 웹 설정 `35~95%`)를 적용했습니다.
  - 기존 자가 캡처 피드백 방지용 `WDA_EXCLUDEFROMCAPTURE(0x11)` 때문에 OBS/Windows 화면 녹화에 오버레이가 찍히지 않던 동작을 웹 `⚙ 설정`의 **`녹화·화면공유에 오버레이 표시` 토글(`overlay.capture_visible.v1`, `WDA_NONE 0x00` 실시간 전환)**로 제어할 수 있게 추가했습니다.
- **일간·주간·월간·탐험 일일 퀘스트 지도 오버레이 표시 복구 및 3개 맵 148곳 핀 전수 1:1 감사·보정 (`games/hunger/data/map_guides.json`, `quest_map_guide.py`, `map_overlay.py`)**:
  - 스팀 설치본 공식 한글패치 `Game.locres` 원문(11,398개 문자열, 읽기 전용 분석)과 3개 원정 지도 `0.02` 정밀 격자 이미지를 전수 대조해 카탈로그 **65/65(100%) 모든 퀘스트(`메인` 31 · `일간` 18 · `주간` 11 · `월간` 5)**와 비아이템 **`탐험`/일일 순찰 퀘스트 15종**까지 총 **148개 핀**을 구축했습니다(진행 중인 `[일간]`/`[주간]`/`[월간]` 핀은 하늘색 `#38BDF8` 링으로 구분 표시하며 미수락 반복 퀘스트는 지도를 어지럽히지 않도록 자동 숨김).
  - 전수조사로 발견된 오배치 퀘스트 핀을 일괄 교정했습니다: `투기장 챔피언`(`어두운 숲` 오배치 → `자크 다리 바리옹 채석장 0.512, 0.114` · 의뢰인 `루이`), `마지막 불씨`(`공허의 계곡` → `어두운 숲 벌목꾼 촌락 0.532, 0.520`), `달콤한 비밀 / 일기 챙기기`(`빈 숲` → `사를라 농장 별의 우물 동쪽 폐허 0.352, 0.746`), `분지 순찰`(단일 임의 점 → `분지 다리 보루`·`검은 숲 제재소`·`콘스탄티우스 탑` 3개 검문소 전원 표시), `달콤한 실베트`(1단계 `검은 숲 제재소` + 2단계 `퓌질리에 주둔지`), 텍스트 라벨로 밀려 있던 건물 핀(`잠든 눈 방앗간`, `가르니에 농장`, `외곽 격리 야영지`, `마차 차고`, `자크 다리의 무덤들 북부/동부`, `상 루주 요새`, `라자레 야영지`, `자크 폴리`)을 실제 건물 옥상 중심으로 스냅 보정했습니다.
- **6캐릭터 의상 66종 + 공용 무기 외형 도안 4종(`슐라크 - 숏소드` 포함) 총 70종 외형(스킨) 재료 전수 시드 (`games/hunger/data/profession_and_cosmetics.json`, `core/profession_cosmetics.py`, `games/hunger/cosmetic_craft_ocr.py`)**:
  - 실게임 외형 스크린샷 90장 전수 분석으로 6캐릭터(`가브리엘`·`에바`·`타이라`·`모리스`·`할로우`·`클레어`) 전체 의상 슬롯 66종(`Lv.10~80` 레벨업 해금 · 프레스티지 I/II · 공용 `발롱 헌병`)과 도안 발견 공용 무기 외형 4종(`프로이센 독수리 - 브라운 베티` · `지휘봉 - 메이스` · `하이랜더 - 롱소드` · 신규 추가 **`슐라크 - 숏소드`: `무두질한 가죽 ×1`, `역청 ×2`, `늪철 ×5`**) 총 70종을 영구 시드했습니다.
  - 무기·가방 외형 OCR 스캔 시 캐릭터 공용(`character_key="all"`)으로 저장되도록 수정했고, 미래 레벨업 예정 외형 재료도 보라색 `스`로 선제 보호하면서 이미 발견·제작한 외형 도안 아이템(`Recipes`)은 중복 파밍 추천에서 자동 제외됩니다.
- **숙련(`[`)·퀘스트(`F5`) 스캔 초고속화 및 호버·북마크 동시 실행 프레임 드랍 해결 (`win_ocr.py`, `quest_ocr.py`, `quest_auto_sync.py`, `core/overlay_engine.py`, `compass_overlay.py`, `map_overlay.py`, `full_slot_overlay.py`, `hover_ui.py`, `games/hunger/growth_ocr.py`, `growth_scan_overlay.py`)**:
  - **호버 + 북마크(방향 HUD / 지도 / 전체 슬롯) 프레임 드랍 제거**: ① UE5 배경 미세 애니메이션(필름 그레인/먼지)으로 기존 `SHA-1` 프레임 지문이 매 틱 불일치해 창고·상자·지도에서 매초 `500~600ms`씩 전체 재분석이 반복되던 병목을 **지각적 L1 썸네일 비교(`is_thumbnail_visually_same`: `mean ≤ 2.2`, `p98 ≤ 14.0`)**로 해결했고, ② `ArgbOverlaySurface` 영구 `MemoryDC + DIBSection` 재사용·픽셀 해시 중복 `UpdateLayeredWindow` 생략·텍스트 치수 캐시 및 방향 HUD `33ms(30fps)` / `0.45°` 데드밴드 / `135ms` 캡처 주기로 DWM 스왑체인 락을 해소했으며, ③ 지도 핀·북마크 호버 시 `1920×1080` 전체 `delete("all")` 대신 호버 링·카드만 부분 갱신(`_redraw_hover_only`, `<0.5ms`)하고 정지 시 불필요한 2D FFT를 차단했습니다.
  - **숙련(`[`) 및 퀘스트(`F5`) 체감 스캔 가속**: 상주형 인메모리 WinRT OCR 파이프 데몬(`SHARED_WARM_OCR`)에 `1360w` 경량 레이아웃 박스 스케일링, `0pt` 저대비 회색 숫자 2단 임계값(`130 → 80`) 검출, 숙련 세부 화면 클릭(`branch_interact`) 시 우측 상세 패널 부분 크롭(`~75ms`), 그리고 `quest_ocr.py`(`F5` 일지/추적기 `3.6초 → ~0.2초`) 인메모리 직결을 통합했습니다.

## v3.3.0 (Office) — 2026-12-22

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

## v3.2.0 (Office) — 2026-12-22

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
