---
name: native-overlay-engine
description: >-
  Use this skill when developing, building, benchmarking, or migrating the game-agnostic
  Native Capture & Overlay Engine (`native_engine/`, `core/native_sidecar.py`, `pa_overlay_ipc.v1`)
  across Phase B (Native Sidecar Daemon) toward Phase C (Multi-Game Full Native Rust/Tauri Engine).
---

# 범용 네이티브 캡처 · 오버레이 엔진 (`안 B` → `안 C`) 개발 및 검증 절차

이 스킬은 **단일 모니터 완결 UX(`Single-Screen First`)**와 **타 게임 범용 완전 네이티브 전환(`안 B → 안 C`)** 로드맵에 맞춰 네이티브 사이드카 및 Rust 엔진 크레이트를 개발·검증할 때 사용합니다.

## 1. 아키텍처 불변 계층 (`native_engine/` ↔ `core/native_sidecar.py`)

```text
native_engine/                     # 안 B-2 & 안 C 통합 7-Crate Rust Cargo Workspace (100% Game-Agnostic)
├── Cargo.toml
├── PROTOCOL.md                    # 언어 중립 IPC(pa_overlay_ipc.v1) + 공유메모리(PASM) 명세
└── crates/
    ├── pa-protocol/               # JSON-Lines 명령/이벤트 DTO & 64-byte PASM 헤더 규격
    ├── pa-capture/                # 전용 OS 스레드 영구 GDI DIB SRCCOPY
    ├── pa-compositor/             # Win32 Per-Pixel ARGB + 재사용 NativeCanvas & GlyphMaskCache 렌더러 + 기하학적 WDA
    ├── pa-sidecar/                # [안 B-2 실행기] pa_overlay_sidecar.exe (~365 KB, 전 ArgbOverlaySurface 위임)
    ├── pa-db/                     # [안 C 데이터 코어] rusqlite(bundled+backup) + 멀티게임 GameSpec.rules + 원자적 정산·백업·추천 + 5대 육성 플래너
    ├── pa-vision/                 # [안 C 비전 코어] 전경 색차 분리 템플릿/75B 매처 + 고속 360° 나침반 + 경량 지도 열림 지시자 ROI & 3x3 다중 피라미드 줌/팬 + `[` 성장 스캐너 + WinRT OCR
    └── pa-app/                    # [안 C 순수 네이티브 본체] dist/PlayAssistant.exe (~6.5 MB 단일 휴대용 EXE, <10 MB 예산, tao+wry WebView2 + 듀얼 워커 인프로세스 오버레이)
```

### 필수 설계 수칙
1. **게임 도메인 유입 금지**: `native_engine/` 안에는 특정 게임 아이템명(`"ampoule"`), NPC(`"eloise"`, `"jacques"`), 지명(`"sarlat"`), 캐릭터 키(`"gabriel"`), `"tkinter"` 등 하드코딩 문자열을 절대 넣지 않습니다(`test_native_sidecar_engine.py`가 모든 `.rs` 파일을 전수 검사함). 캐릭터·안전 포켓·사망 정산·지도 축척(`GameSpec.rules`), 기능 활성화(`capabilities`), 숙련 트리, 번역 별칭(`HA_CanonicalDictionary`)은 모두 `game_spec.json` / `games/*/data/*.json`과 SQLite에서 선언적으로 주입합니다.
2. **듀얼 워커 분리 & 불필요 캡처·합성 제거**:
   - 나침반 스트립 판독은 전용 저지연 스레드(`pa-phase-c-compass`)에서 수행하여 지도 줌/팬·슬롯 스캔·WinRT OCR(`pa-phase-c-vision`) 작업에 블로킹되지 않도록 격리합니다.
   - 지도가 닫혀 있을 때는 `1080p` 전체 화면(`6.22 MB`) 대신 중앙 양피지 지시자 소형 ROI(`~320×180`, `<0.18 MB`)만 검사하며, 지시자가 양성일 때만 전체 지도 캡처로 승격합니다.
   - `NativeCanvas::resize_or_clear`와 `GlyphMaskCache`로 매 프레임 버퍼 할당 및 GDI 폰트/DC 재생성을 제거하고, 양자화된 시각 상태가 직전 프레임과 같으면 `UpdateLayeredWindow`를 생략합니다. 시야각(`±72°`) 내 표시할 마커가 없거나 방위각이 만료(`>1.8s`)되면 즉시 `SW_HIDE`로 내립니다(내 위치 미관측 시 `(0.5, 0.5)` 중앙 좌표를 임의 대입해 가짜 방위/거리를 표시하지 않고 `"내 위치 미확인(M 지도)"`만 정직하게 안내).
3. **기하학적 캡처 친화도 (`auto_disjoint`) & 중복 `ShowWindow` 차단**:
   - 레이어의 화면 사각형(`layer_rect`)이 활성 등록된 모든 `CaptureRoi` 사각형과 **교집합이 0(`disjoint`)**이면 `SetWindowDisplayAffinity(hwnd, WDA_NONE)`을 적용해 Windows 11 DWM의 보호 표면 재합성 비용을 제거하고, 겹칠 때만 `WDA_EXCLUDEFROMCAPTURE(0x11)`로 승격합니다.
   - `NativeCompositor::set_visible`은 `layer.visible != visible`일 때만 Win32 `ShowWindow`를 호출합니다.
4. **고아 창 0개 보장 & `<15ms` 즉시 숨김**: `F6` / `Esc` / `Tab` / `M` / 포커스 이탈 시 모든 오버레이 레이어(`compass_hud`, `full_slot`, `hover_border`, `hover_card`, `map_pins`, `growth_scan`, `hotkey_hud`)는 `<15ms` 이내 `SW_HIDE`로 전환됩니다.

## 2. 빌드 · 스모크 · E2E 검증 명령

```powershell
# 1) 전체 7-Crate 단위/릴리스 벤치 테스트 + 단일 휴대용 dist\PlayAssistant.exe & dist\PlayAssistant_Native_Setup.exe 빌드
$env:PATH = "$env:USERPROFILE\.cargo\bin;$env:PATH"
cargo test --release --manifest-path native_engine\Cargo.toml
.\.venv\Scripts\python.exe build_tools\build_native_exe.py

# 2) 아키텍처 무결성(게임 도메인 무오염) + 빈 폴더 단독 실행 + 멀티게임/P0 무결성 E2E 검증
.\.venv\Scripts\python.exe -m unittest test_native_sidecar_engine test_phase_c_pure_native_engine -v
```

## 3. 단계별 HUD 지연 진단 (`/api/diagnostics/hud`) & 실게임 FPS 게이트

- `GET /api/diagnostics/hud`로 캡처(`compass_capture_us`), 방향 검출(`compass_detect_us`), 캔버스 렌더링(`compass_render_us`), 레이어 전달(`compass_submit_us`), 동일 프레임 생략 횟수(`compass_skipped_unchanged`), 경량 지도 지시자 검사 횟수(`map_indicator_probes`)를 조회하고, `POST /api/diagnostics/hud` (`{"mode": "full" | "off" | "capture_only" | "render_only" | "compass_only"}`)로 A/B 병목 분리를 수행할 수 있습니다.
- 사이드카 또는 렌더러 수정 후 실게임이 켜져 있다면 반드시 아래 기준을 통과해야 합니다(미실측 시 문서에 실게임 미검증으로 분리 기재):
  - 오버레이 OFF 대비 평균/표시 FPS 저하 **`< 3%`**, 드롭 프레임(`MsBetweenDisplayChange == 0`) 증가 **`0%`**
  - 3초 구간 `> 25ms` 스터터 **`0회`**, `> 40ms` 스터터 **`0회`**
  - `F6` / `Esc` / 포커스 이탈 시 모든 오버레이 레이어 `SW_HIDE` 전환 **`< 15ms`**
