---
name: hunger-vision-and-perf-bench
description: >-
  Use this skill when diagnosing OCR, icon matching, layout/grid detection, or overlay
  issues (hover, full-slot, shop, mastery `[`, map `]`, compass HUD) or measuring live
  FPS, PresentMon/CapFrameX frame times, and p50/p95/p99 subsystem latency.
---

# HUNGER 비전 · 오버레이 진단 및 성능 벤치마크 절차

이 스킬은 실게임 스크린샷·로그 기반 인식 오류 재현과 프레임/지연시간 성능 측정을 수행할 때 사용합니다.

## 1. 실사용 DB 무손상 오프라인 재현 원칙

1. 사용자의 라이브 DB(`%LOCALAPPDATA%\HungerLocalAssistant\hunger.sqlite3`)는 **읽기 전용 복제본**(`sqlite3.Connection.backup()` 또는 임시 폴더 복사)으로만 열어 테스트합니다.
2. 진단 출처 우선순위:
   - `%LOCALAPPDATA%\HungerLocalAssistant\logs\desktop.log` (서브시스템별 소요시간·실패 사유·검출 슬롯 수 확인)
   - `diagnostic\hover_diagnostic_*.json` (선택 엔진·실행 엔진·OCR 시간·학습 보류 사유 확인)
   - 로컬 스팀 스크린샷 또는 `Import\` 표본 이미지 (분석 전용, 절대 Git 커밋 금지)
3. 특정 오독 문자열이나 특정 해상도 픽셀 좌표를 하드코딩하는 대신, 랜드마크 상대 비율(`geom.pitch`, `geom.scale`, `pitch_y`), 자모/별칭 교차 검증, 2차 설명값 공식으로 일반화하고 단위 테스트로 고정합니다.

## 2. 실게임 프레임(FPS) · 지연시간 · 인식률 정량 측정

`tools/measure_live_perf.py`를 사용해 사용자 DB 변경 없이 3가지 지표를 정량 요약합니다:

```powershell
# 0) 실행 중인 v4.3+ 네이티브 엔진의 실시간 캡처/검출/렌더링/ULW µs 지연 및 A/B 진단 모드 점검
Invoke-RestMethod -Uri "http://127.0.0.1:4173/api/diagnostics/hud"
# A/B 병목 분리 모드 전환: full | off | compass_only | capture_only | render_only
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:4173/api/diagnostics/hud" -ContentType "application/json" -Body '{"mode":"compass_only"}'

# 1) desktop.log 기반 서브시스템 p50 / p95 / p99 지연시간 분석
.\.venv\Scripts\python.exe tools\measure_live_perf.py

# 2) CapFrameX / PresentMon 오버레이 OFF vs ON 프레임타임 · 1% Low FPS 비교
.\.venv\Scripts\python.exe tools\measure_live_perf.py --off OFF.json --on ON.json

# 3) 보유 스크린샷 폴더 대상 읽기 전용 슬롯 검출·매칭·보류율 측정 (임시 복제 DB 사용)
.\.venv\Scripts\python.exe tools\measure_live_perf.py --screenshots "Import\창고"
```

## 3. 오버레이 · 캡처 점검 체크리스트

오버레이(`native_engine/crates/pa-compositor`, `pa-vision`, `pa-app/src/overlay_runtime.rs` 및 Python 하위 호환 `core/overlay_engine.py`, `hover_border.py`, `full_slot_overlay.py`, `map_overlay.py`, `compass_overlay.py`) 수정 시 아래 5가지를 반드시 검증합니다:

1. **기하학적 캡처 친화도 (`WDA_NONE(0)` vs `AutoDisjoint` vs `Exclude`) & 중복 합성 억제**:
   - **나침반 HUD(`compass_hud`) · 코너 단축키 HUD(`hotkey_hud`)**: `AffinityPolicy::AutoDisjoint`를 사용하여 활성 `CaptureRoi`(최상단 `compass_strip`)와 겹치지 않는 동안 `WDA_NONE(0x00)`을 유지해 Windows 11 DWM 보호 표면 재합성 부하를 피합니다.
   - **원정 지도 3-레이어(`map_pins`, `map_status`, `map_hover`)**: `AffinityPolicy::None`(`WDA_NONE(0x00)`) + 타이트 바운딩 박스 + `overlay_mask_rects` 픽셀 마스킹으로 DWM 보호 표면 및 전체 화면 재업로드 비용을 제거합니다. (핀/호버 영역은 자체 마스킹되어 플레이어 화살표·변화 감지를 오염시키지 않음)
   - **인벤토리/성장 계층(`full_slot`, `hover_border`, `hover_card`, `growth_scan`)**: 전체 화면 인벤토리 캡처와 겹치므로 `WDA_EXCLUDEFROMCAPTURE(0x11)`를 유지해 자신의 테두리·카드를 게임 화면 변화로 오인(깜빡임)하지 않도록 차단합니다.
   - 동일한 양자화 시각 상태 프레임에서는 `UpdateLayeredWindow`와 중복 `ShowWindow` 호출이 생략되는지 `/api/diagnostics/hud`의 실제 지표(`compass_skipped_unchanged`, `compass_hidden_empty_fov`, `compass_capture_us`, `compass_detect_us`, `compass_render_us`, `compass_submit_us`, `map_indicator_probes`, `map_patch_probes`, `map_full_captures`, `map_pins_uploads`, `map_drag_moves`, `matcher_queries`, `matcher_chroma_rejects`)로 확인합니다.
2. **포커스 · 클릭 통과**: `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` 스타일이 유지되어 게임 입력을 가로채지 않는지 확인.
3. **즉시 숨김(`<15ms` `SW_HIDE`)**: `F6`, `Esc`, 지도 `M`, 인벤토리 `Tab`, 게임 창 비활성화, 프로필 전환 시 잔상 없이 `<15ms` 이내 즉시 숨겨지고 유휴 캡처·OCR이 중지되며, 시야 내 나침반 마커가 0개일 때 `compass_hud`가 `SW_HIDE` 상태인지 확인.
4. **창고 `?` 미인식 · 색조 오인식(`tint`) 차단 및 도안 구분 점검 (`pa-vision/src/matcher.rs`)**:
   - `NativeIconLibrary::from_spec_and_all_blobs`가 `vision_v2.templates.v1`, `vision_v2.wide_templates.v1`뿐 아니라 레거시 75바이트 `slot.tooltips.v1`·`slot.icons.v1` 폴백까지 함께 로드하고 전경 색차 분리(`fg_spread`)로 타 색조 아이콘 오인식을 차단하는지 확인.
   - 호버/창고 ROI 스케일 계산 시 잘라낸 `roi.w`가 아니라 **실제 게임 클라이언트 뷰포트 폭(`bounds.w`, 예: `1920`)**을 전달하는지 확인.
   - 동일한 양피지 아트워크를 공유하는 제작법(`ID_Rec_*`/`ID_Lore_*`)은 `ambiguous_scroll = true`(`📜도안`)로 표시하고 호버 시 반드시 Stage-2 WinRT 제목 OCR을 수행하는지 확인.
5. **실측 보고**: 합성/격리 벤치마크 수치와 실제 게임 스크린샷 검증, 실게임 PresentMon 라이브 검증 여부를 엄격히 구분하여 `TEST_RESULTS.txt`에 기록(미측정 실게임 FPS 개선율을 임의 추정해 기재하지 않음).
