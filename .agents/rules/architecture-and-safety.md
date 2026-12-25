---
description: >-
  Play Assistant 북극성 아키텍처(Single-Screen First · 안 B 네이티브 사이드카 → 안 C 타 게임 범용 완전 네이티브 엔진) 및 멀티 PC 안전 가드레일
---

# 북극성 아키텍처 · 성능 · 멀티 PC 안전 가드레일

루트 `AGENTS.md`의 5대 절대 규칙과 함께 아래 기술 가드레일을 항상 최우선으로 준수합니다.

## 0. 북극성 아키텍처 & UX 불변 원칙 (절대 배제 금지)
1. **단일 모니터 완결 UX 최우선 (`Single-Screen First` · `안 D` 배제):**
   - 사용자의 최초 목적이자 불변 기준은 **"단 하나의 게임 모니터 화면 안에서 시선 이탈 없이 모든 정보를 해결"**하는 것입니다.
   - 보조 모니터 대시보드/미러 보드는 어디까지나 선택적 부가 뷰이며, 프레임 드랍이나 DWM 제약 해결을 명분으로 보조 모니터 위주 UX(`안 D`)를 제안하거나 인게임 오버레이 기능을 축소·대체해서는 안 됩니다.
2. **`안 B` → `안 C` 타 게임 범용 네이티브 엔진 운영 및 하위 호환:**
   - **주력 런타임(`안 C` — Pure-Rust Multi-Game Native Engine):** `dist\PlayAssistant.exe` (`native_engine/` 7-Crate 워크스페이스: `pa-protocol`, `pa-capture`, `pa-compositor`, `pa-sidecar`, `pa-db`, `pa-vision`, `pa-app` · `tao + wry` WebView2 + 번들 `rusqlite`)가 기본 배포·실행 본체로 동작합니다.
   - **하위 호환/오프라인 도구 계층(`안 B-2`):** Python `core/` + `pa_overlay_sidecar.exe` 계층은 시드 동기화(`tools/*.py`), 오프라인 회귀 검증, 프로토콜 패리티 유지를 위해 함께 보존합니다.
   - **코드 작성 가드레일:**
     - `native_engine/` 및 `core/`에는 특정 게임 아이템·NPC·지명·캐릭터 키(`"gabriel"` 등)·고정 비율을 절대 하드코딩하지 않으며, 캐릭터 유무·안전 포켓·사망 정산 규칙·지도 축척 등은 반드시 `GameSpec.rules` / `capabilities` JSON과 IPC 파라미터로 선언 주입합니다.
     - 게임 팩별 SQLite 파일은 `HA_AppSetting('db.owner_game_id')`로 소유 게임을 격리하며, 미등록 `--game` 요청이나 타 게임 백업/DB 교차 마운트는 즉시 거부합니다(무단 `"hunger"` 폴백 금지).
     - 새로운 UI/관리 기능은 Tkinter(`*_ui.py`)에 추가하지 않고, `안 C` WebView2 프론트엔드로 직접 임베딩되는 `web_ui/`(표준 ES Module) + 언어 중립 REST/IPC 계약 위에만 작성합니다.
     - 네이티브 사이드카 계약(`pa_overlay_ipc.v1` JSON-Lines + `PASM` 공유메모리 레이아웃)은 하위 호환을 유지하여 `pa-sidecar`와 `pa-app` 인프로세스 컴포지터가 1:1 호환되도록 관리합니다.

## 1. Zero-OpenCV & DWM 친화적 캡처/렌더링 원칙
- Python 보조 비전 연산은 `core/vision_ops.py`(`NumPy + Pillow`)를 유지하며 `opencv-python`(`cv2`) 의존성을 추가하지 않습니다. 주력 실시간 비전/HUD는 Rust `pa-vision` + `pa-compositor`에서 수행합니다.
- 실시간 루프에서 `IDXGIOutputDuplication`과 `WDA_EXCLUDEFROMCAPTURE(0x11)`를 동시에 상시 결합하지 않습니다(Windows 11 DWM 보호 재합성 스터터 유발).
- **기하학적 캡처 친화도(`auto_disjoint`) & 변경 프레임만 합성:** 오버레이 레이어 영역이 활성 캡처 ROI와 기하학적으로 겹치지 않을 때는 `WDA_NONE(0x00)`을 우선 적용하고, 겹칠 때만 `WDA_EXCLUDEFROMCAPTURE(0x11)`로 승격해 자가 캡처 루프를 차단합니다. 동일한 시각 상태 프레임에서는 `UpdateLayeredWindow` 및 중복 `ShowWindow` 호출을 생략합니다.

## 2. 인게임 오버레이 · 입력 무개입 안전 원칙
- 모든 오버레이 창은 **클릭 통과(`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`)**, **즉시 완전 숨김(`F6`/`Esc`/`M`/`Tab`/포커스 이탈 시 `<15ms` `SW_HIDE` 전환 & 유휴 CPU 0%)**, **부모 프로세스 종료 시 `<100ms` 자동 정리(고아 창 방지)**를 보장해야 합니다.
- 저수준 전역 키보드/마우스 훅(`WH_KEYBOARD_LL`, `WH_MOUSE_LL`) 및 게임 프로세스 개입(메모리/DLL/패킷/매크로)은 절대 사용하지 않습니다.

## 3. 실사용 개인 DB 보호 (테스트 · 진단 시 필수)
- 자동 테스트(`cargo test`, `unittest`), 스크린샷 재현, 벤치마크 스크립트는 반드시 임시 디렉터리(`tempfile.TemporaryDirectory()` / `std::env::temp_dir()`) 또는 읽기 전용 임시 복제본 DB에서만 실행하며, 사용자의 실사용 DB(`%LOCALAPPDATA%\HungerLocalAssistant\hunger.sqlite3`)를 직접 수정하지 않습니다.
- 불확실한 OCR/비전 매칭 결과는 재고나 아이콘 템플릿으로 자동 저장하지 않고 보류(`uncertain`/`occluded`) 처리하며, 수동 편집 이후 도착한 지연 스캔이나 타 프로필 지연 요청(`409 Conflict`)이 사용자 데이터를 덮어쓰지 않도록 보호합니다.

## 4. 멀티 PC(회사 ↔ 집) 버전 · Git 위생
- 버전 변경 시 `VERSION`, `native_engine/crates/pa-db/src/store.rs`(`ENGINE_VERSION`), `app.py`, `mini_bar.py`, `core/api_service.py`의 버전 문자열과 `README.md`, `CHANGELOG.md`, `ROADMAP.md`, `TEST_RESULTS.txt`를 함께 동기화합니다.
- 커밋 전 항상 `git status -s`로 작업 트리의 다른 미커밋 변경을 확인하고, 바이너리/개인 자료(`.exe`, `.pyd`, `.vault`, `.db`, `.sqlite3`, `.zip`, `.locres`, `.png`, `.jpg`, `.mp4`, `.log`, `OFF.json`, `ON.json`, `off2.json`, `on2.json`, `native_engine/target/`)가 스테이징되지 않았는지 검증합니다.
- 원격 저장소 동기화 시 강제 푸시(`git push --force`)로 기존 이력을 덮어쓰지 않습니다.
