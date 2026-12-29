# HUNGER Play Assistant `v4.8.20-native` 검증 보고서
## `v4.8.18-native` 독립 코드 리뷰 후속 안정화 (`[P0]` 안전 주머니 신뢰도 · `[P1]` 개인 목표/잠금 보호↔추가 획득 분리 · `[P1]` 레거시 DB 신뢰도 판정 보완)

- **검증 일자:** `2026-12-29`
- **기준 버전:** `v4.8.19-native` (`62b6ace`, `v4.8.18` `Live Bag First` 동일 엔진) → **`v4.8.20-native`**
- **작업 원칙:** 신규 기능 추가 `0건` · 불필요한 구조 변경 `0건`. 현재 `Live Bag First` 아키텍처와 1~2줄 미니멀 UX를 그대로 유지한 상태에서 `v4.8.18-native` 독립 코드 리뷰에서 지적된 3개 안정성 항목(`[P0]` 1건, `[P1]` 2건)을 정밀 보완하고, 신규 필수 회귀 테스트 `T26`~`T32`의 **수정 전 실패(`0 passed; 7 failed`) 및 수정 후 통과(`7/7 PASS`)**와 기존 `T01`~`T25` 재실행을 검증했습니다. 미실행 항목은 절대 `PASS`로 기록하지 않고 별도 분리했습니다.

---

## 1. 독립 코드 리뷰 지적 사항 및 수정 전 실제 원인

| 구분 | 지적 사항 | 수정 전 실제 원인 (파일 · 위치) | 수정 전 부작용 |
|---|---|---|---|
| **`[P0]`** | **안전 주머니 신뢰도 관리** (`store.rs` `2702~2712`행 및 파이프라인 전반) | 1) `pa-db/src/store.rs:2704-2713` — `live_safe_pocket: Option<&HashMap<String, i64>>`가 `None`일 때 기존 DB `safe_map` 값을 무조건 `StockConfidence::TrustedRecentSync`로 분류함.<br>2) `pa-app/src/overlay_runtime.rs:4281` — `is_safe_grid`에서 `read_slot_quantity_with_uncertainty`의 불확실성 플래그(`q_unc`)를 `_`로 버리고 확정 수량으로 합산하며, 점유 슬롯 미식별(`ItemUnidentified`)을 보존하지 않음.<br>3) `pa-db/src/recommend.rs` — `ItemEvaluation`에 `safe_pocket_confidence` / `reference_safe_pocket_qty`가 보존되지 않음. | 과거 DB 안전 주머니 기록(`3개`)이 실제 `0개` + 현재 실시간 인식 실패 상황에서 현재 퀘스트 획득 추천(`Q!`)을 `quest_ready`로 지우거나(`T26`), 가방 내 필수 퀘스트 아이템의 보호를 해제하며, 안전 주머니 수량 OCR 실패 상태가 유실됨(`T31`). |
| **`[P1]`** | **개인 목표 보호와 추가 획득 우선순위 분리** (`recommend.rs` `priority_rank_for_swap()`) | 1) `pa-db/src/recommend.rs:961` — `if ev.locked \|\| (ev.personal_target.unwrap_or(0) > 0 && ev.safe_dispose_qty == 0) { 80 }` 조건이 **기존 보유분 보호**와 **외부 신규 아이템 추가 획득 우선순위**를 동일시하여, 이미 목표를 달성한(`5/5`) 아이템과 단순 잠금(`locked = true`) 아이템에도 외부 획득 우선순위 `80`을 부여함.<br>2) `recommend.rs:844` — `personal_req > 0 && safe_dispose_qty == 0` 조건 때문에 목표 초과(`6/5`, `safe_dispose_qty == 1`) 아이템이 목표 보호 안내를 잃고 일반(`neutral`) 문구로 떨어짐. | `5/5` 목표 달성 상태에서 외부 `₩50` 동일 아이템 호버 시 가방 내 더 비싼 `₩100` 아이템을 버리고 교체하라고 오추천(`T28`), `locked + 목표 미달(4/5)`에서 `+1` 부족분 대신 잠금 문구만 노출(`T27`), `6/5`에서 목표 5개 보호 + 잉여 1개 구분 누락(`T29`), 단순 개인 잠금이 더 비싼 가방 아이템 희생을 유도(`T32`). |
| **`[P1]`** | **기존 DB 신뢰도 판정 보완** (`store.rs` `compute_item_stash_confidence()`) | `pa-db/src/store.rs:2644-2668` — `stash.item_sync_seq`나 명시적 동기화 출처가 없는 이전 버전 레거시 `HA_StashInventory` 행(`source='manual'` 등)에서 `item_seq = 0`, `global_stale_floor = 0`이 되어 `0 < 0 == false`로 통과하며 자동으로 `StockConfidence::TrustedRecentSync`로 분류됨. | 동기화 메타데이터가 없는 구버전 창고 DB 기록이 검증된 최신 창고 재고로 오인되어 레이드 중 필요한 퀘스트 아이템 획득 추천을 억제할 수 있음(`T30`). |

---

## 2. 수정 구현 상세

1. **`[P0]` 안전 주머니(`Safe Pocket`) 창고 동급 신뢰도 체계 및 OCR 불확실성 보존 (`pa-db/src/{recommend.rs,store.rs,lib.rs}`, `pa-app/src/overlay_runtime.rs`)**:
   - `LiveSafePocketObservation` (`totals: HashMap<String, (i64, bool)>`, `has_unidentified_slot: bool`) 구조체를 도입해 실시간 안전 주머니 관측 결과를 **① 확정 `0개`(`empty_confirmed()` → `LiveRecognized`, `Some(0)`)**, **② 확정 수량 `N`(`LiveRecognized`, `Some(N)`)**, **③ 스택 수량 OCR 불확실(`QuantityUncertain`)**, **④ 점유 슬롯 아이콘 미식별/가림(`ItemUnidentified`, `None`)**, **⑤ 미스캔(`Unscanned`)**, **⑥ 과거 동기화 기록(`StaleSyncRecord`)**으로 엄격히 구분했습니다.
   - DB 안전 주머니에도 `safe_pocket.{item_sync_seq,updated_at,source}.p<pid>.v1` 메타데이터와 `compute_item_safe_pocket_confidence()`를 적용하고, 특히 안전 주머니는 레이드 중 캐릭터가 소지한 채 수시로 비울 수 있으므로 `EvaluationMode::RaidLiveBagFirst`에서 실시간 안전 주머니 인식이 실패(`live_safe_pocket == None`)한 경우 DB 안전 주머니 기록은 이벤트 발생 여부와 무관하게 절대 `TrustedRecentSync`로 취급하지 않고 `StaleSyncRecord`(참고값 `reference_safe_pocket_qty` 보존, 레이드 확정 수량 `0`)로 강등합니다.
   - `evaluate_item_with_trust`와 `evaluate_live_bag_swap_lang`(`trusted_safe_for_disposal`)은 `TrustedRecentSync | LiveRecognized`가 아닌 안전 주머니 수량을 부족분 차감이나 가방 처분 허용 계산에 절대 합산하지 않으며, `ItemEvaluation.safe_pocket_confidence` 및 `Alt` 상세 호버 카드(`금고 ?(수량확인)` / `금고 N개(참고)`)까지 종단 보존합니다.
2. **`[P1]` 개인 목표(`personal_target`)·개인 잠금(`locked`)의 보유분 보호와 신규 획득 우선순위 완전 분리 (`pa-db/src/recommend.rs`, `pa-app/src/overlay_runtime.rs`)**:
   - `ItemEvaluation`에 `personal_target_missing`과 `is_valuable`을 명시적으로 분리하고, `priority_rank_for_swap()`은 오직 **목표 미달(`ev.personal_target_missing > 0`)일 때만** 추가 획득 우선순위 `80`을 부여합니다(`locked` 단독 및 `5/5`·`6/5` 목표 달성 아이템의 무조건 획득 우선순위 제거).
   - 보유 아이템 보호 측면에서는:
     - `4/5`(`T27`): 기존 보유 `4개` 100% 보호 + 외부 `5번째` 아이템에 목표 미달 획득 우선순위(`+1 필요`) 및 `CornerAcquire`(`◤+`) 부여(`locked = true`와 병행 시에도 `+1개 부족` 정확히 표시).
     - `5/5`(`T28`): 기존 보유 `5개` 100% 보호(`safe_dispose_qty = 0`, `CornerLock`) 유지 + 외부 `6번째` 저가 아이템 호버 시 더 비싼 가방 아이템 희생 추천 차단(`drop_pass`).
     - `6/5`(`T29`): 목표 `5개` 보호(`protected_qty = 5`) 유지 + 초과 잉여 **`1개`만** 처분 허용(`safe_dispose_qty = 1`, `[5, 1]` 분리 슬롯 중 `1개` 슬롯만 교체 추천, 단일 `6개` 스택 통째 폐기 시 잔여 `0 < 5`이므로 `no_safe_swap` 보호, 슬롯 코너 마커 무표시).
     - `locked = true`(`T32`): 가방/창고 내 보유분은 가격과 무관하게 매각·폐기·교체에서 100% 보호(`CornerLock`, `"보유분 보호 (매각·폐기·교체 제외)"`)하되, 가방 밖 저가 동일 아이템을 보기만 했을 때 가방 내 고가 아이템을 버리고 주우라고 유도하지 않습니다.
3. **`[P1]` 동기화 근거 없는 레거시 창고 DB의 보수적 `StaleSyncRecord` 분류 및 명시적 동기화 복원 (`pa-db/src/{store.rs,logistics_extra.rs}`)**:
   - `compute_item_stash_confidence()`에 `is_trusted_explicit_sync_source()`(`"manual_native"`, `"native_f4_scan"`, `"triage_deposit"`, `"raid_settle"`, `"safe_pocket_return"`, `"backup_restore"`), `last_sync_at.is_some()`, `item_seq > 0` 3중 신뢰 근거 검사를 추가해, 메타데이터가 없는 이전 버전 창고 DB 행을 자동으로 `TrustedRecentSync`로 분류하지 않고 `StaleSyncRecord`로 분류합니다.
   - 기존 DB 행은 절대 삭제하거나 `0`으로 초기화하지 않고 `reference_stash_qty`로 보존하며, 이후 `F4`/`Shift+F4`(`commit_stash_sync_checked` — 수량 동일 재확인 행도 `source='native_f4_scan'` 갱신) 또는 수동 재고 확정(`update_item_stock`) 시 즉시 `TrustedRecentSync`로 정상 복원됩니다.

---

## 3. 신규 필수 회귀 테스트(`T26`~`T32`) 수정 전 실패(`FAIL`) 및 수정 후 통과(`PASS`) 증명

구현 수정 적용 **직전**, 신규 테스트 7종(`cargo test --release --manifest-path native_engine/Cargo.toml -p pa-db --lib test_t`)을 먼저 단독 실행하여 **7건 전수 실패(`0 passed; 7 failed`)**를 로그로 채증한 뒤, 수정 적용 후 **전수 통과(`7 passed; 0 failed`)**를 확인했습니다.

| ID | 필수 검증 시나리오 | 수정 전 실행 결과 (`FAIL` 원문 요약) | 수정 후 실행 결과 (`PASS`) |
|---|---|---|---|
| **T26** | 과거 안전 주머니 `3개`, 실제 `0개`, 현재 인식 실패 | **FAIL** — `assertion 'left == right' failed: T26: stale safe pocket=3 must NOT suppress active quest shortage when live safe pocket failed recognition, got tier=quest_ready (left: "quest_ready", right: "quest_essential")` | **PASS** — `safe_pocket_confidence == StaleSyncRecord` (이벤트 전/후 모두), `safe_pocket_qty == 0`, `reference_safe_pocket_qty == Some(3)`, `tier == "quest_essential"` (`+3` 부족 유지), 가방 내 필수 `4/4` 스택 처분 차단(`no_safe_swap`), `ItemUnidentified`(`None`) vs 확정 `0`(`empty_confirmed` → `LiveRecognized`, `Some(0)`) 구분 검증 |
| **T27** | 개인 목표 `5개`, 현재 `4개` | **FAIL** — `T27: locked item with unmet target 4/5 must still report +1 target shortage in headline, got: 목표 재료 · 개인 잠금 보호` | **PASS** — 보유 `4개` 슬롯 보호 + 외부 `5번째`(`₩50`)가 `고철`(`₩100`) 대비 교체 추천(`swap`, `+1 필요`), `CornerAcquire`(`◤+`) 표시 |
| **T28** | 개인 목표 `5개`, 현재 `5개` | **FAIL** — `assertion 'left == right' failed: T28: already-satisfied target (5/5) must NOT recommend sacrificing ₩100 scrap for 6th ₩50 unit, got swap (left: "swap", right: "drop_pass")` | **PASS** — 보유 `5개` 보호(`protected_qty = 5`, `safe_dispose_qty = 0`, `CornerLock`) 유지 + 외부 `6번째`(`₩50`) 추가 획득 우선순위 미부여(`drop_pass`) |
| **T29** | 개인 목표 `5개`, 현재 `6개` | **FAIL** — `T29: 6/5 item must retain target-protection + surplus awareness instead of generic neutral, got: 목표 재료 · 일반` | **PASS** — `protected_qty == 5`, `safe_dispose_qty == 1` (`개인 목표 5개 보호 (잉여 +1개)`), `[5, 1]` 중 잉여 `1개` 슬롯만 교체 허용, 단일 `6개` 스택 통째 폐기 차단(`no_safe_swap`), 외부 `7번째` `drop_pass` |
| **T30** | 동기화 메타데이터가 없는 이전 버전 창고 DB | **FAIL** — `assertion 'left == right' failed: T30: legacy stash row without sync metadata must NOT be classified as TrustedRecentSync (left: TrustedRecentSync, right: StaleSyncRecord)` | **PASS** — 레거시 행(`owned_qty=6, source='manual'`) `StaleSyncRecord` 분류, DB 행 삭제 없이 `reference_stash_qty == Some(6)` 보존, 레이드 획득 추천(`+3`) 유지, 명시적 `commit_stash_sync` 후 `TrustedRecentSync` 정상 복원 |
| **T31** | 안전 주머니 수량 인식 실패 | **FAIL** — `assertion 'left == right' failed: T31: ItemEvaluation must preserve safe_pocket_confidence == QuantityUncertain (left: None, right: Some("QuantityUncertain"))` | **PASS** — `safe_pocket_confidence == StockConfidence::QuantityUncertain` JSON 직렬화 및 `overlay_runtime` 호버 페이로드까지 보존, 퀘스트 획득 추천 유지 및 가방 처분 허용 차단(`safe_dispose_qty == 0`) |
| **T32** | 개인 잠금 아이템의 보호 및 추가 획득 판단 분리 | **FAIL** — `T32: pure personal lock without unmet target must not instruct acquisition priority, got: 보관/획득 우선` | **PASS** — 가방 내 잠금 아이템(`₩50`)은 `고철`(`₩100`)보다 저렴해도 100% 보호(`replace_slot_index == Some(1)`), 외부 잠금 동일 아이템(`₩50`) 호버 시 가방 `고철`(`₩100`) 희생 추천 차단(`drop_pass`) |

---

## 4. 기존 `T01`~`T25` 재실행 및 전체 검증 스위트 결과 (실행 vs 미실행 엄격 분리)

### 4-1. 현재 PC에서 직접 실행·통과한 검증 항목 (`EXECUTED & PASS`)

- **기존 `T01` ~ `T25` 회귀 테스트 전수 재실행 (`25 / 25 PASS`):**
  - `pa-db` 단위 테스트 (`22 / 22 PASS`): `T01`~`T09`, `T13`, `T17`~`T19`, `T23`, 신규 `T26`~`T32`, 4개국어 호버/화폐, 한글패치 CP949/선택 파일 메타데이터.
  - `pa-db` 통합 테스트 (`v430_audit_regression`, `11 / 11 PASS`): 안전 포켓 개인 백업·복원, 귀환 정산/사망 금고 회수/원자적 되돌리기, `5,001`품목 페이징, 다층 던전 TSP 동선, 멀티게임 스키마 무결성.
  - `pa-app` 단위 테스트 (`11 / 11 PASS`): `T10`~`T16`, `T20`~`T25`(`0 / 2,111` 38개 탈출구 오매칭 `0.00%` 포함) 및 신규 `test_v4820_t26_to_t32_overlay_slot_marker_and_safe_pocket_hover_integration`.
  - `pa-vision` 단위·벤치 테스트 (`29 / 29 PASS`): `read_slot_quantity_with_uncertainty` 단일(`1×`) vs 판독 불가 배지 분리, `safe_pocket` 격자 분리, QHD/4K 격자·호버·나침반·지도 검출.
  - `pa-capture` (`1 / 1 PASS`), `pa-compositor` (`3 / 3 PASS` — 화면 잠금 전 `17:23 KST` 데스크톱 언락 상태 전체 실행 기준; 참고로 `17:33 KST` 재실행 시에는 회사 PC Windows 잠금 화면 `LockScreenBackstopFrame` `HWND=0x2f0aba` 활성화로 인해 실제 바탕화면 픽셀을 `GetPixel(220, 220)`로 읽는 `gpu_directcomposition_and_gdi_fallback_present_and_hide` 1건만 잠금 배경색 `RGB=(18,18,29)`이 읽혔으며, 잠금 우회나 가짜 통과 처리를 하지 않고 그대로 기록함).
- **Python · C# · 프론트엔드 JS · `v4.8.11` 로그 재계산 스위트 (`PASS`):**
  - `python -m compileall -q -l . core build_tools`: **PASS**
  - `node --check` (`web_ui/{app.js,hub.js,i18n.js,settings_drawer.js,views/briefing_view.js,views/stash_view.js}` 6개 ES 모듈): **PASS**
  - `test_native_sidecar_engine` (`4/4` — 전체 `.rs` 파일 게임 도메인 하드코딩 문자열 `0건`) + `test_v480_i18n_port_and_feedback` (`9/9` — Windows 내장 `.NET csc.exe` `v4.8.20` 설치/제거기 컴파일 및 `--self-test` 통과) + `test_v300_installer_onboarding_and_shortcut` (`3/3`): **`16 / 16 PASS`**
  - `python docs/validation/v4.8.11/verify.py`: **PASS** (저장소에 커밋된 `v4.8.11` CSV/로그 산출물 `142`행 격자·`9`개 오프셋·`192`개 무기함 슬롯·`220`개 X 프로브·`8`건 제거기 dry-run 재검산).

### 4-2. 현재 회사 PC에서 실행하지 않은 항목 (`NOT EXECUTED` — `PASS` 표기 금지)

1. **원본 아카이브 2종 회귀 스크립트 (`verify.py`, `verify_planner.py`):** 현재 PC의 `$HOME\Downloads\`에 `HUNGER_어시스턴트_EA_1.0_51930.zip` 및 `Hunger 한글패치.zip` 파일이 존재하지 않아(`ARCHIVE_ZIPS_PRESENT=False`) **미실행**.
2. **단일 실행파일 패키징 및 4개 게임 팩 EXE 스모크 (`build_tools/build_native_exe.py`):** 배포용 `dist/PlayAssistant.exe` / `dist/PlayAssistant_Native_Setup.exe` 패키징 및 `--smoke-test`는 집 게이밍 PC 릴리스 빌드 단계 대상으로 **현재 PC 미실행**.
3. **비공개 71장 실게임 스크린샷 원본 세트 재실행 (`docs/validation/v4.8.11/harness/run.py`):** 원본 스크린샷 폴더가 Git 비커밋 로컬 자산으로 회사 PC에 존재하지 않아 **미실행**.
4. **실게임 HUNGER DX12 라이브 플레이 및 `PresentMon` / `CapFrameX` 프레임타임 A/B 측정:** 회사 PC에 게임 클라이언트가 설치되어 있지 않아 **미실행**.
