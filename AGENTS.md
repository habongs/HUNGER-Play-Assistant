# HUNGER Play Assistant — AI & 개발자 작업 규칙 (`AGENTS.md`)

이 저장소는 여러 PC(설계 PC ↔ 게이밍 PC)를 오가며 개발합니다. 본 저장소에서 작업하는 모든 개발자와 AI 에이전트는 아래 규칙을 준수합니다.

## 0. 핵심 개발 철학 및 10대 UX·엔진 원칙 (필수 준수)
- **핵심 모토:**
  - **"쉽고, 가볍고, 직관적으로."**
  - **"100가지 정보를 분석하더라도 사용자에게는 지금 필요한 한 가지 판단만 보여준다."**
  - 사용자가 프로그램을 사용하고 있다는 사실을 잊을 정도로 게임에 자연스럽게 녹아들어야 하며, 프로그램을 종료했을 때 비로소 불편함을 느끼는 완성형을 지향합니다.
- **10대 정식 개발 원칙 (향후 모든 기능·UI 변경 시 필수 준수):**
  1. **Single-Screen First:** 게임 화면 하나에서 모든 핵심 판단을 완료할 수 있어야 합니다.
  2. **Minimal by Default:** 기본 상태에서는 최소한의 필수 정보만 표시합니다.
  3. **Context-Aware UI:** 현재 게임 상황과 사용자의 행동에 따라 필요한 정보만 표시합니다.
  4. **Decision First:** 판단 근거보다 사용자가 취해야 할 행동을 우선 표시합니다.
  5. **Progressive Disclosure:** 상세 정보는 사용자가 명시적으로 요청할 때만 표시합니다.
  6. **Game-Native Design:** 게임 자체의 시각적 분위기와 조화를 이루며 원본 UI의 가독성과 시인성을 훼손하지 않습니다.
  7. **Silent by Default:** 정상적으로 작동하는 기능은 성공 여부를 지속적으로 알리지 않습니다.
  8. **Performance First:** UI 개선을 이유로 기존 CPU, GPU, RAM 사용량 및 프레임타임 성능을 악화시키지 않습니다.
  9. **Fail-Safe:** 인식이 불확실하거나 정보가 부족할 경우 잘못된 처분 및 교체 추천을 하지 않습니다.
  10. **No Combat Assistance:** 기존 비전투, 비개입 개발 원칙을 그대로 유지합니다.

## 1. README.md 상시 동기화 (필수)
- `README.md`는 **DuksanBI 스타일**의 프로젝트 마스터 문서입니다.
- 아래 변경이 발생할 때마다 커밋 전 반드시 `README.md`를 함께 업데이트합니다:
  1. 새로운 기능/모듈 구현 또는 Phase 진척 (로드맵 체크박스 및 상단 `현재 상태` 갱신)
  2. SQLite 테이블·뷰 추가/변경 (`Database/00_HungerAssistant_Schema_Master.sql`과 `README.md`의 DB 객체 현황 동기화)
  3. 실행 스크립트(`npm run ...`) 또는 `.env.example` 항목 변경

## 2. 기능 범위, 단일 화면 UX 원칙 및 EAC 안전 수칙 (절대 준수)
- **전투 관련 기능 전면 제외:** 실시간 패링/공격 보조, 발소리 시각화, 무기 피해량 계산기, 교전 리플레이 복기 등 전투 보조 기능은 구현하지 않습니다.
- **EAC 무개입:** 게임 메모리 읽기/쓰기, DLL 인젝션, 패킷 분석, 게임 파일 수정, 입력 자동화(매크로)는 일절 금지합니다.
- **단일 모니터 완결 UX 최우선 (`Single-Screen First` · 보조 모니터 회피 금지):** 본 프로젝트의 본질적 목적은 **게임 모니터 화면 하나만으로 모든 파밍·퀘스트·내비게이션·성장 판단을 시선 분산 없이 해결**하는 것입니다. 보조 모니터 웹 대시보드/미러 보드는 부가 편의 기능일 뿐이며, 성능이나 구현 난이도를 이유로 보조 모니터 전용 UX(`2nd-Screen Only`)로 회피·타협하지 않습니다. 모든 인게임 오버레이는 프레임 무손실과 **즉시 완전 숨김(`Hide`) 토글**을 보장해야 합니다.

## 3. 데이터베이스 규칙
- 모든 자체 테이블은 `HA_` 접두사, 뷰는 `HA_V_` 접두사를 사용합니다.
- 외부 동기화 스크립트는 **외부 마스터 테이블(10종)**만 Upsert하며, **로컬 개인화 테이블(6종: `HA_UserProfile`, `HA_StashInventory`, `HA_UserQuestProgress`, `HA_EquipmentChecklist`, `HA_MapBookmark`, `HA_AppSetting`)**은 절대 초기화하거나 덮어쓰지 않습니다.
- 아이템 식별은 항상 영문 정규 키(`item_id`)를 PK로 하고, 비공식 한글 패치 번역명은 `HA_ItemLocalization`으로 분리 매핑합니다.

## 4. 서드파티 파일 및 보안 수칙
- 타인이 배포한 비공식 한글 패치(`.zip`, `.pak`, `.ucas`, `.utoc`, `.locres`), 외부 `.exe`, `.env`, 로컬 `.db` 파일은 절대 Git에 커밋하지 않습니다.
- 한글 패치 대응은 로컬 PC의 `Game.locres`를 **읽기 전용**으로 파싱하는 임포터 코드만 저장소에 포함합니다.

## 5. 엔진 아키텍처 북극성 (`안 B` 네이티브 사이드카 → `안 C` 타 게임 범용 완전 네이티브 엔진)
- **현재 이행 단계 (`안 B` — Native Capture & Overlay Sidecar):** 실시간 화면 캡처와 인게임 오버레이 렌더링은 CPython(GIL/Tkinter) 프로세스에서 분리된 **전용 네이티브 사이드카 데몬(`native_engine/` · `core/native_sidecar.py`)**이 담당합니다.
- **최종 목표 아키텍처 (`안 C` — Multi-Game Pure Native Engine):** HUNGER 단일 게임이나 Python/Tkinter/PyInstaller 런타임에 머물지 않고, **다른 게임(`GameSpec`/`GamePack` 기반 다중 게임)에서도 그대로 사용할 수 있는 완전 네이티브 엔진(Rust + Tauri v2/WebView2 등 단일 경량 네이티브 앱)**으로 전환합니다.
- **모든 신규 개발 시 필수 설계 제약 (역행 금지):**
  1. **게임 비종속성(Game-Agnostic):** 캡처·오버레이·비전·IPC 계층에 특정 게임명, 고정 해상도 좌표, 하드코딩 문자열을 절대 넣지 않으며 모든 게임 규칙은 선언적 `GameSpec`/JSON 데이터로 주입합니다.
  2. **런타임 비종속성(Python/Tkinter 결합 금지):** 엔진 간 통신과 상태 모델은 언어 중립 표준 계약(`pa_overlay_ipc.v1` JSON-Lines + `PASM` Win32 Named Shared Memory + SQLite `HA_*` 스키마)만 사용하여, `안 B`에서 작성한 네이티브 크레이트(`pa-protocol`, `pa-capture`, `pa-compositor`)가 `안 C` 전환 시 재작성 없이 그대로 본체 라이브러리에 링크되도록 유지합니다.
