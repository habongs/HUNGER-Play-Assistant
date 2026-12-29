# HUNGER Play Assistant `v4.8.18-native` 검증 보고서
## 안정성 개선 및 `Live Bag First` 재고 판단 체계 확립

- **검증 일자:** `2026-12-29`
- **기준 버전:** `v4.8.17-native` (`8dcd3b3`) → **`v4.8.18-native`**
- **작업 원칙:** 신규 기능 추가 `0건`. `v4.8.17-native`의 1~2줄 미니멀 UX를 그대로 유지하면서 **창고 스캔 무의존 실시간 가방 우선(`Live Bag First`) 판단**, **4종 불확실성의 독립 안전 처리**, **정지 커서·비동기 역전·세션 경계 실시간 무효화**, **다중/부분 스택 합치기 정밀 용량 계산**, **렌더링 중복 업로드 제거 및 3계층 지표 분리**를 확립했습니다.

---

## 1. 수정 전(`v4.8.17-native`) 발견된 문제 및 실제 코드 원인

| # | 발견된 문제 | `v4.8.17-native` 실제 원인 (파일 · 위치) | 영향 범위 |
|---|---|---|---|
| **1** | 창고를 한 번도 스캔하지 않은 사용자(`stash_qty == None`)에게 진행 중 퀘스트 부족 아이템이 `Q!`(`획득 +N 필요`) 대신 `Q?`(`수량 확인 필요`)로 강등됨 | `pa-db/src/recommend.rs:548` — `let stock_uncertain = !inp.active_quests.is_empty() && (!stash_known \|\| inp.active_unknown);`가 창고 미스캔(`!stash_known`)과 퀘스트 요구량 자체 미상(`inp.active_unknown`)을 동일하게 묶어 `active_missing > 0`보다 먼저 `quest_uncertain`으로 분기함 | 호버 카드, 좌상단 코너 마커(`◤+` → `◤!`), 미러 보드 전체 (`T01`) |
| **2** | 인게임 슬롯 마커와 호버 평가가 실시간 화면 가방 대신 SQLite 저장 재고(`stash` + 과거 `bag`)를 그대로 신뢰함 | `pa-app/src/overlay_runtime.rs:3469, 3718` — `st.evaluate_all_items()`가 과거 DB `bag`을 실시간 가방으로 대체하지 않고, 레이드/퀘스트 완료/제작 이후 오래된 창고 기록(`StaleSyncRecord`)도 최신 확정 재고처럼 차감함 | 오래된 창고 기록으로 인한 획득 추천 누락(`T02`), 필수 가방 아이템 처분 유도 위험(`T07`), DB 가방 중복/불일치(`T04`) |
| **3** | 요구 수량(`×N`)이 명시되지 않은 퀘스트 태그가 `1개` 확정 요구량으로 처리되거나, 스택 수량 판독 실패가 확정 `1개`로 간주됨 | `pa-db/src/store.rs:519` — `parse_quest_tag_entry`가 `×N` 부재 시 무조건 `1`을 반환하고 `active_unknown = false`를 전달함. `overlay_runtime.rs:3433, 3691` — `read_slot_quantity(...).0.unwrap_or(1)`가 우하단 숫자 배지 판독 실패를 확정 `1×`과 구분하지 않음 | 미상 퀘스트 요구량의 가짜 `+1` 부족 표시(`[P0-2.4]`), 수량 미확인 스택의 잘못된 처분·교체 순이익(`+₩delta`) 계산(`T19`) |
| **4** | 가방 일부 슬롯 미식별(`?`/가림) 누락 및 부분·복수 스택 합치기 과대 계산 | `overlay_runtime.rs:3398` — 가림/미매칭 가방 셀이 `live_bag_slots`에서 누락됨. `recommend.rs:1464` — `cur_qty < max_stack`이면 `hovered_qty`나 잔여 용량(`max_stack - cur_qty`)과 무관하게 전량 합치기(`+h_slot_val`)로 판정하고 첫 슬롯만 선택함 | 부분 합치기 초과분·수익 과대 계산(`T17`), 복수 스택 최적 슬롯 오선택(`T18`) |
| **5** | 정지 화면 `4초` 경과 시 Focus Mode 만료 및 정지 커서 중 가방/프로필/DB 변경 미반영 | `overlay_runtime.rs:3369, 3855` — `!thumb_changed`일 때 `live_bag_cache` 타임스탬프가 갱신되지 않아 정지 인벤토리 화면에서 `4초` 후 Focus Mode가 꺼짐(`T16`). 또한 마우스 정지 중 가방 슬롯/빈칸/잠금/프로필(`profile_epoch`)이 바뀌어도 `active_hover`·`swap_focus`가 최대 `10초`간 갱신되지 않음 | `T10`~`T16`, `T24` 실시간 상태 불일치 및 이전 교체 테두리 잔존 |
| **6** | 외부→내부 가방 빠른 이동(`< 260ms`) 시 Focus Mode 고착 및 동일 마커 재인식 시 `full_slot` 중복 재업로드 | `overlay_runtime.rs:7982, 8122` — `if is_focus`에 `else` 해제 분기가 없어 `260ms` 유예 창 안에 가방 내부 슬롯으로 진입하면 `focus_mode_active = true`가 유지됨(`T20`). `overlay_runtime.rs:4719` — `FullSlotScanned`마다 `marks` 동일 여부와 무관하게 `last_full_draw_sig = 0`으로 초기화함(`T21`) | Focus Mode 잔존(`T20`), 동일 슬롯 반복 스캔 시 불필요한 `full_slot` GPU 재업로드(`T21`) |

---

## 2. 변경 파일 및 주요 함수·구조체

| 파일 | 주요 변경 함수 · 구조체 | 역할 |
|---|---|---|
| `AGENTS.md` | `0. 핵심 개발 철학` — `Live Bag First & 관리 부담 제로 원칙` | 창고 스캔 무의존 완결성, 6단계 재고 우선순위, 강제 알림·상시 상태창 금지 원칙 명문화 |
| `native_engine/crates/pa-vision/src/{grid.rs,lib.rs}` | `read_slot_quantity_with_uncertainty` | 단일 품목(`1×`, 우하단 숫자 획 부재)과 판독 불가 스택 배지(`(None, true, "qty_uncertain")`) 분리 |
| `native_engine/crates/pa-db/src/{recommend.rs,lib.rs}` | `StockConfidence`, `EvaluationMode`, `StockTrustContext`, `evaluate_item_with_trust`, `LiveBagSlotInput::{identified,unidentified,uncertain_qty}`, `evaluate_live_bag_swap_lang`, `format_compact_hover_card` | 6종 재고 신뢰도 분리, `RaidLiveBagFirst` vs `TownComprehensive` 평가, 4종 불확실성 독립 안전 처리, 단일/복수/부분 스택 합치기 정밀 용량·경제 가치 계산 |
| `native_engine/crates/pa-db/src/{store.rs,logistics_extra.rs,cosmetics_prof.rs}` | `ENGINE_VERSION` (`4.8.18-native`), `parse_quest_tag_entry`, `compute_item_stash_confidence`, `mark_stash_stale_after_event`, `mark_quest_items_stash_stale`, `mark_cosmetic_items_stash_stale`, `evaluate_all_items_with_live_bag` | 이벤트 기반(레이드 전환·퀘스트 완료·외형 제작·재고 동기화 시퀀스) 창고 신뢰도 추적, 실시간 가방·금고 치환(DB 가방 중복 합산 `0`), 미상 퀘스트 요구량 분리, 부분 창고 스캔 비초기화 보존 |
| `native_engine/crates/pa-app/src/overlay_runtime.rs` | `LiveBagSlotSnapshot`, `LiveBagSnapshot` (`bag_revision`), `build_hover_hit_payload`, `LiveInventoryOverlayCoordinator`, `OverlayRuntimeTelemetry` | 정지 커서 실시간 재평가(`0` 캡처/`0` OCR), 비동기 도착 순서 역전 폐기(`job_seq`/`session_gen`), 정지 화면 `1.8s` 실격자 재검증·하트비트, `0ms` `swap_focus` 즉시 해제, 동일 `marks` 재업로드 스킵, `Alt` 상세 카드 참고 창고·시각 표시 |
| `VERSION`, `app.py`, `mini_bar.py`, `core/api_service.py`, `build_tools/installer_bootstrap.cs`, `test_v480_i18n_port_and_feedback.py` | 버전 상수 `4.8.18` / `4.8.18-native` 동기화 | 네이티브 엔진·설치/제거기·보조 Python 호환 계층 버전 일치 |

---

## 3. 재고 판단 우선순위 및 불확실성 정책 변경 전후 비교

### 3-1. 레이드 중 재고 판단 우선순위 (`v4.8.17` vs `v4.8.18`)

| 구분 | `v4.8.17-native` (변경 전) | `v4.8.18-native` (`Live Bag First`, 변경 후) |
|---|---|---|
| **1순위 데이터** | SQLite `HA_StashInventory` (`stash` + 과거 `bag`) | **① 현재 화면 실시간 가방(`Live Bag`)** — 과거 DB `bag`을 완전 대체(중복 합산 `0`) |
| **2순위 데이터** | DB `safe_pocket` | **② 신뢰 가능한 실시간/최신 안전 주머니(`Safe Pocket`)** — 가방 격자와 분리 집계 |
| **3순위 데이터** | 진행 퀘스트 (`stash == None`이면 `Q?`로 강등) | **③ 진행 중 퀘스트 & 사용자 목표** — 창고 미스캔이어도 부족분 `Q!`(`◤+`) 정상 추천 |
| **4순위 데이터** | 창고 스캔 시점/이벤트 무관하게 저장된 `stash` 전량 신뢰 | **④ 신뢰 가능한 최신 창고 재고(`TrustedRecentSync`)만** 부족분 충족·잉여 계산에 반영 |
| **5순위 데이터** | 구분 없음 | **⑤ 과거 참고 창고 기록(`StaleSyncRecord`)** — 레이드 획득 추천 제거·가방 필수품 처분 해제에 **절대 사용 금지** (`Alt` 상세 카드에서만 참고 표시) |
| **6순위 데이터** | 슬롯 단가 × 수량 (수량 미판독 시 `1`로 계산) | **⑥ 확인된 수용 가능 수량 기준 경제성** (수량 불확실 시 확정 이익 `+₩delta` 산출 보류) |

### 3-2. 4종 불확실성 독립 안전 처리 매트릭스 (`[P0-2]`)

| 불확실성 유형 | 내부 상태 | 획득·교체 추천 동작 | 처분·보호 안전장치 (`Fail-Safe`) |
|---|---|---|---|
| **① 창고 미스캔 / 과거 기록** | `Unscanned` / `StaleSyncRecord` | 실시간 가방 기준으로 **획득·퀘스트·교체·직업·외형·목표 추천 100% 정상 유지** | 과거 창고 재고를 근거로 가방 내 필수 아이템 보호를 해제하지 않음 |
| **② 현재 가방 슬롯 식별 실패** | `ItemUnidentified` (`?` / 가림 / 저신뢰) | **해당 슬롯만 처분 후보에서 제외**하고 나머지 정상 인식 슬롯의 교체 추천은 계속 수행 | 미식별 슬롯은 절대 교체(`swap_focus`) 대상으로 지정하지 않음 |
| **③ 스택 수량 판독 실패** | `QuantityUncertain` (`×?`) | 확정 `1개`로 단정하지 않음; 가짜 확정 순이익(`+₩delta`) 계산·경제성 교체 추천 차단 | 수량에 따라 보호 여부가 달라지는 슬롯 처분 보류 (`! 교체 보류 · 수량 확인 필요`) |
| **④ 퀘스트 요구 수량 자체 미상** | `active_quest_unknown == true` | 퀘스트 중요성(`CornerVerify` `◤!`) 유지, 가짜 확정 부족 수량(`+1`) 미표시 | 요구량 확인 전 처분 전면 보류 (`! 수량 확인 필요 · 처분 보류`) |

---

## 4. 수정 전 실패 재현(`FAIL`) 및 수정 후 통과(`PASS`) 기록

코드 수정 전 `v4.8.17-native` 로직을 대상으로 실패 재현 테스트(`cargo test -p pa-db --lib test_v4818_repro --manifest-path native_engine/Cargo.toml`)를 먼저 실행하여 실제 실패를 확인한 뒤 수정 후 통과를 검증했습니다.

1. **`T01` 창고 미스캔(`stash_qty: None`) + 실시간 가방 퀘스트 부족(`1/4`):**
   - **수정 전 (`FAIL`):**
     `assertion 'left == right' failed: T01 failed: unscanned stash degraded active shortage to quest_uncertain (left: "quest_uncertain", right: "quest_essential")`
   - **수정 후 (`PASS`):**
     `tier == "quest_essential"`, `active_quest_missing == 3`, 기본 1줄 카드 `"● 획득 +3 필요 · 보유 1/4 · ₩120"`.
2. **`T17` 부분 스택 합치기 (`9/10` 보유 + 외부 `3개` 호버, 빈칸 `0`):**
   - **수정 전 (`FAIL`):**
     `action == "stack"`, `net_value_delta == 300` (실제 `1개`만 합쳐지는데 `3개` 전량 가치 `+₩300`으로 과대 계산).
   - **수정 후 (`PASS`):**
     `action == "stack_partial"`, `mergeable_qty == 1`, `overflow_qty == 2`, `net_value_delta == 100` (`"1개 합치기 가능 / 2개 공간 부족 (+₩100)"`).
3. **`T18` 동일 아이템 복수 스택 (`[9/10, 5/10]` 보유 + 외부 `3개` 호버):**
   - **수정 전 (`FAIL`):**
     `assertion 'left == right' failed: T18 failed: picked Some(0) instead of full-fit slot 1 (left: Some(0), right: Some(1))`
   - **수정 후 (`PASS`):**
     전량 수용 가능한 두 번째 스택 `merge_slot_index == Some(1)` 우선 선택, 복수 스택 분배(`9/10` + `7/10` + 외부 `4개` → 총 잔여 용량 `4개`, `multi_stack_merge == true`) 정확 계산.

---

## 5. 필수 회귀 테스트(`T01`~`T25`) 및 기존 검증 스위트 실행 결과

### 5-1. `T01` ~ `T25` 시나리오별 자동화 검증 매핑 (`25 / 25 PASS`)

| ID | 필수 검증 시나리오 | 검증 테스트 함수 (`--release`) | 결과 |
|---|---|---|---|
| **T01** | 창고 미스캔 + 가방 퀘스트 부족 → 정상 획득 추천 | `pa_db::recommend::i18n_tests::test_v4818_t01_to_t08_and_t19_live_bag_first_and_uncertainty_safety` & `store::tests::test_v4818_store_live_bag_first_*` | **PASS** |
| **T02** | 오래된 창고 기록 충분 + 현재 가방 부족 → 가방 기준 획득 추천 유지 | 동일 (`StockConfidence::StaleSyncRecord`, `mark_stash_stale_after_event("raid_transition")`) | **PASS** |
| **T03** | 신뢰 가능한 최신 창고 + 가방 합산 충족 → 불필요한 획득 추천 제거 | 동일 (`TrustedRecentSync` `3` + `LiveRecognized` `1` = `4/4` → `quest_ready`) | **PASS** |
| **T04** | DB 가방 수량(`9`)과 실시간 가방(`1`) 불일치 → 실시간 우선·중복 합산 방지 | `pa_db::store::tests::test_v4818_store_live_bag_first_t01_t02_t03_t04_t09_t13_t23_and_unknown_quest_qty` | **PASS** |
| **T05** | 창고 미스캔 + 가방 `100%` 포화 → 안전 교체 후보 정상 추천 | `pa_db::recommend::i18n_tests::test_v4818_t01_to_t08_and_t19_*` & `test_live_bag_swap_works_with_zero_stash_*` | **PASS** |
| **T06** | 가방 일부 슬롯 식별 실패(`?`) → 해당 슬롯만 제외하고 추천 유지 | `pa_db::recommend::i18n_tests::test_v4818_t01_to_t08_and_t19_*` (`LiveBagSlotInput::unidentified(0, false)`) | **PASS** |
| **T07** | 현재 가방에 필수 퀘스트 수량만 존재 → 훼손 교체 추천 금지 | 동일 (`4/4` 필수 수량 + 과거 창고 `6` 무시 → `no_safe_swap`, `replace_slot_index == None`) | **PASS** |
| **T08** | 퀘스트 요구량 초과 복수 스택(`4` + `2`, 요구 `4`) → 잉여 스택(`2`)만 추천 | 동일 (`replace_slot_index == Some(1)`, 슬롯 0의 필수 `4개` 보존) | **PASS** |
| **T09** | 부분 창고 스캔 → 미인식 영역 기존 재고(`8개`) `0` 초기화 금지 | `pa_db::store::tests::test_v4818_store_live_bag_first_*` (`ID_Mat_A == Some(8)` 유지) | **PASS** |
| **T10** | 마우스 정지 중 교체 대상 아이템/수량 변경 → 기존 테두리 제거·즉시 재평가 | `pa_app::overlay_runtime::tests::test_v4818_t10_to_t16_and_t20_to_t24_live_sync_focus_mode_and_telemetry` | **PASS** |
| **T11** | 교체 대상 슬롯에 보호 아이템 이동 → 잘못된 교체 추천 즉시 제거 | 동일 (`partner_abs_slot == None`, `action == "no_safe_swap"`) | **PASS** |
| **T12** | 가방 `100%` → 빈칸 발생(`1/2`) → 교체 추천 및 Focus Mode 즉시 해제 | 동일 (`exited_focus == true`, `action == "loot_free"`) | **PASS** |
| **T13** | 프로필 변경 → 이전 프로필 재고·추천 결과 즉시 격리·제거 | `pa_db::store::tests::test_v4818_store_live_bag_first_*` & `LiveInventoryOverlayCoordinator::purge_session` | **PASS** |
| **T14** | 인벤토리 종료 후 재진입 → 이전 세션 교체 결과 재사용 금지 | `pa_app::overlay_runtime::tests::test_v4818_t10_to_t16_and_t20_to_t24_*` | **PASS** |
| **T15** | 비동기 스캔/호버 도착 순서 역전 → 오래된 `job_seq`/`session_gen` 폐기 | 동일 (`seq1 < accepted_scan_seq` 및 구형 `HoverResolved` 기각 검증) | **PASS** |
| **T16** | 정지 화면 `4초` 이상 유지(`5.8s`) → Focus Mode 정상 유지 | 동일 (`1.8s` 주기 재검증/하트비트로 `5.8s` 경과 후에도 Focus Mode 정상 동작) | **PASS** |
| **T17** | 부분 스택(`9/10`) + `3개` 획득 + 빈칸 `0` → 실제 수용 `1개`·가치 `+₩100` 계산 | `pa_db::recommend::i18n_tests::test_v4818_repro_t17_t18_stack_merge_bugs` | **PASS** |
| **T18** | 동일 아이템 복수 스택(`[9/10, 5/10]`, `[9/10, 7/10]`) → 잔여 용량·최적 슬롯 | 동일 (단일 전량 수용 슬롯 `Some(1)` 우선 및 복수 스택 분배 총 용량 `4` 검증) | **PASS** |
| **T19** | 스택 수량 판독 실패 → 확정 이익 산출 및 처분 추천 제한 | `pa_vision::grid::tests::test_read_slot_quantity_with_uncertainty_*` & `pa_db::recommend::i18n_tests::test_v4818_*` | **PASS** |
| **T20** | 가방 포화 연속 `100회+` 호버 이동(외부↔가방 내부 `<260ms` 포함) | `pa_app::overlay_runtime::tests::test_v4818_t10_to_t16_and_t20_to_t24_*` (파트너 `<= 1개`, `0ms` 잔상 제거) | **PASS** |
| **T21** | 동일 슬롯 구성 반복 인식 → 불필요한 `full_slot` 재업로드 방지 | 동일 (`skipped_identical == true`, `last_full_draw_sig` 보존) | **PASS** |
| **T22** | `Alt` 상세 보기 `20회` 반복 전환 → 추가 캡처 `0회` · 추가 OCR `0회` | 동일 (`full_screen_captures == 0`, `ocr_invocations == 0`, 인메모리 재렌더링만 수행) | **PASS** |
| **T23** | `Smart` / `Minimal` / `Detailed` 프리셋 전환 → 정상 적용 및 기존 설정 유지 | `pa_db::store::tests::test_v4818_store_live_bag_first_*` & `test_v480_i18n_port_and_feedback.py` | **PASS** |
| **T24** | `F6` 숨김 및 복귀 → 잔존 레이어·이전 추천 완전 초기화 및 지연 이벤트 차단 | `pa_app::overlay_runtime::tests::test_v4818_t10_to_t16_and_t20_to_t24_*` | **PASS** |
| **T25** | 기존 지도, 나침반, 38개 탈출구 위치·축척 보정 회귀 없음 | `pa_app::overlay_runtime::tests::test_v4816_*` (4종) & `pa_vision::compass::tests::*` (3종) | **PASS** |

### 5-2. 전체 자동화 스위트 요약 및 `v4.8.11` 검증 구분

- **7-Crate 순수 Rust 릴리스 스위트 (`cargo test --release --manifest-path native_engine/Cargo.toml`):** **`68 / 68 PASS`** (`0` errors, `0` warnings — `pa-app` 10, `pa-capture` 1, `pa-compositor` 3, `pa-db` 25 [단위 14 + 통합 11], `pa-vision` 29 [단위 26 + 벤치 3]).
- **프론트엔드 JS · Python · C# 설치/제거기 스위트:** **`12 / 12 PASS`** (`node --check` 7개 ES 모듈, `python -m compileall`, `test_native_sidecar_engine` 4/4 [모든 `.rs` 도메인 하드코딩 문자열 `0건`], `test_v480_i18n_port_and_feedback` 8/8 [`.NET csc.exe` `4.8.18` 컴파일·`--self-test`·잠금 실행파일 지연 제거]).
- **`docs/validation/v4.8.11/verify.py` 실행 결과 (`PASS` — 검증 성격 명확 구분):**
  - **수행 완료(로그 재계산 검증):** 저장소에 커밋된 `v4.8.11` 검증 산출물(`142`행 격자 비교, `9`개 오프셋, `192`개 무기함 슬롯, `220`개 X 프로브, `8`건 제거기 dry-run 로그)의 정합성 재검증 통과.
  - **현재 PC 미수행(원본 이미지 재실행 미검증):** 71장 원본 실게임 스크린샷 세트는 개인 로컬 자산(Git 비커밋)으로 현재 회사 PC에 존재하지 않으므로, `v4.8.18` 바이너리를 통한 71장 원본 이미지 재실행(`harness/run.py`)은 집 게이밍 PC 수행 대상으로 분리합니다.

---

## 6. 렌더링 텔레메트리 및 성능 지표 3계층 엄격 구분 (`[P1-3]`)

> **주의:** `v4.8.17` 문서에 기재된 `-99.74%` 수치는 특정 조건에서의 **이론적 `full_slot` BGRA 버퍼 전송 바이트 비율**이며, **실제 게임의 GPU 전체 부하 감소율이나 FPS 향상률이 아닙니다.** `v4.8.18`부터 모든 성능 보고는 아래 3가지 계층을 엄격히 분리합니다.

### ① 산술적 추정값 (이론적 버퍼 크기 비교)
- **조건:** FHD(`1920×1080`) 화면에서 활성 코너 마커 4개(`279×214` 타이트 BBox)가 표시된 상태로 최초 1회 스캔 후 슬롯 10회 호버 이동 시 `full_slot` 레이어 단일 버퍼 크기 비교.
- **계산식:** `v4.8.16` 전체 화면 재도장 `1920×1080×4 × 11회 = 91,238,400 B (91.24 MB)` vs `v4.8.17+` 타이트 BBox 1회 `279×214×4 × 1회 + 호버 이동 0 B × 10회 = 238,824 B (0.24 MB)` → **`full_slot` 버퍼 전송 바이트 기준 `-99.74%`** (4K `3840×2160` 동일 비율).

### ② 자동화 벤치마크 및 텔레메트리 측정값 (`OverlayRuntimeTelemetry`, 현재 PC 실측 완료)
- `/api/diagnostics/hud`에 상시 디버그 HUD나 디스크 로그 추가 없이 인메모리 카운터 6종(`full_slot_skipped_identical`, `full_slot_reuploads_identical`, `hover_card_renders`, `full_screen_captures`, `ocr_invocations`, `focus_mode_entries`/`focus_mode_exits`)을 확장하여 검증했습니다:
  - **동일 슬롯 반복 스캔 (`T21`):** `marks`와 `tip_rect`가 동일할 때 `last_full_draw_sig`를 보존하여 `full_slot_reuploads_identical = 0회`, `full_slot_upload_bytes` 추가 증가 **`0 B`**, `full_slot_skipped_identical` 정상 증가 확인(`v4.8.17`에서는 매 스캔마다 `238,824 B` 재업로드 발생 → `v4.8.18`에서 **`0 B`**로 제거).
  - **`Alt` 상세 보기 `20회` 반복 전환 (`T22`):** `hover_card_renders = 20회`, 추가 `full_screen_captures = 0회`, 추가 `ocr_invocations = 0회`.
  - **가방 포화 연속 `100회+` 호버 이동 (`T20`):** 동시 강조 교체/합치기 파트너 슬롯 항상 `<= 1개`, 슬롯 이탈 즉시(`0ms`) 이전 `swap_focus` 해제, Focus Mode 진입/해제 시 `full_slot`은 Win32 `SW_HIDE`/`SW_SHOW`만 호출(추가 업로드 `0 B`).
  - **CPU 캔버스 렌더링 지연 (`--release` 100회 반복 실측):** 코너 마커 4개 + 2줄 외곽선 호버 카드(`232×46`) 웜 캐시 렌더링 중앙값(`p50`) **`< 1.5 ms` 게이트 통과** (수백 `µs` 수준).

### ③ 실제 게임 환경 측정값 (`미검증` — 회사 PC 게임 클라이언트 부재)
- 실제 HUNGER UE5 DX12 클라이언트 구동 중 GPU 사용률, 평균 FPS, `1% Low FPS`, 프레임타임 `p99`, 드롭 프레임(`MsBetweenDisplayChange`)은 현재 회사 PC에 게임이 설치되어 있지 않아 **측정하지 않았습니다(임의 추정치 기재 금지 · 미검증)**.

---

## 7. 미검증 항목 및 남은 위험 요소

1. **실게임 `PresentMon` / `CapFrameX` 프레임타임 A/B 미측정:** 정지 화면 `1.8s` 주기 격자 재검증이 실제 DX12 게임 플레이 중 프레임타임 `p99`에 미치는 영향은 집 게이밍 PC에서 실측 확인이 필요합니다.
2. **71장 실게임 스크린샷 원본 세트 최신 바이너리 재실행 미수행:** 특히 우하단 스택 숫자가 배경 광원·내구도·이펙트와 겹치는 실게임 슬롯에서 `read_slot_quantity_with_uncertainty`의 `qty_uncertain` 경계 임계값(`white_stroke_px >= 9`)이 과민하거나 둔감한 사례가 있는지 실사 표본 확인이 필요합니다.
3. **복수 스택 분배/부분 합치기 시 실제 인게임 조작 방식 차이:** 게임 내 우클릭/드래그 루팅이 단일 슬롯 합치기만 즉시 수행하고 잔여분을 상자에 남기는지, 복수 부분 스택에 자동 분배하는지는 집 PC 실게임 상자 루팅에서 육안 확인이 필요합니다(현재 코드는 과장 안내 방지를 위해 단일 전량 수용 슬롯을 최우선 추천하고, 부분 수용 시 `"N개 합치기 가능 / M개 공간 부족"`으로 명확히 분리 표시함).

---

## 8. 사용자(집 게이밍) PC 최종 실게임 검증 절차

```powershell
# 1. 최신 main 동기화 및 순수 네이티브 단일 EXE / Setup 패키징
git pull origin main
$env:PATH = "$env:USERPROFILE\.cargo\bin;$env:PATH"
cargo test --release --manifest-path native_engine\Cargo.toml
.\.venv\Scripts\python.exe build_tools\build_native_exe.py

# 2. 4개 게임 팩 스모크 검증 (등록 3종 0 종료 + 미등록 팩 non-zero 거부)
foreach ($g in @("hunger", "tarkov", "tactical_fps")) {
    $p = Start-Process -FilePath "dist\PlayAssistant.exe" -ArgumentList "--smoke-test","--game",$g -Wait -PassThru -WindowStyle Hidden
    Write-Host "$g => $($p.ExitCode)"
}

# 3. 실행 중 HUD 텔레메트리 실시간 확인 (동일 슬롯 스킵·캡처·OCR·Focus Mode 카운터)
Invoke-RestMethod -Uri "http://127.0.0.1:39421/api/diagnostics/hud" | ConvertTo-Json -Depth 5

# 4. PresentMon / CapFrameX 실게임 프레임타임 A/B 비교
.\.venv\Scripts\python.exe tools\measure_live_perf.py --off OFF.json --on ON.json
```

- **인게임 육안 체크리스트 (5분):**
  1. 창고 스캔(`F4`)을 하지 않은 새 프로필로 레이드에 진입해 가방·상자를 열었을 때 진행 퀘스트 부족 품목에 초록 `◤+`와 `● 획득 +N 필요`가 즉시 뜨는지 확인 (`T01`).
  2. 가방 `100%` 포화 상태에서 상자 아이템에 마우스를 올린 채 가방 아이템을 버리거나 위치를 바꿨을 때 마우스를 움직이지 않아도 교체 강조 칸(`⇄`)이 즉시 갱신·해제되는지 확인 (`T10`~`T12`).
  3. 인벤토리를 열어 둔 채 `5초` 이상 가만히 있다가 외부 상자 아이템에 마우스를 올려도 Focus Mode가 끊기지 않는지 확인 (`T16`).
  4. 부분 스택(`9/10` 등)이 있는 상태에서 동일 아이템 묶음에 호버했을 때 수용 가능 수량과 공간 부족 수량이 정확히 표시되는지 확인 (`T17`~`T18`).
  5. `Alt` 키를 누르고 있는 동안에만 과거 참고 창고 수량·마지막 동기화 시각(`HH:MM`)이 펼쳐지고 추가 렉이 없는지 확인 (`[P0-1.5]`, `T22`).
