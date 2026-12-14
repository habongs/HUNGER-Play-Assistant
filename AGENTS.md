# HUNGER Play Assistant — AI & 개발자 작업 규칙 (`AGENTS.md`)

이 저장소는 여러 PC(설계 PC ↔ 게이밍 PC)를 오가며 개발합니다. 본 저장소에서 작업하는 모든 개발자와 AI 에이전트는 아래 규칙을 준수합니다.

## 1. README.md 상시 동기화 (필수)
- `README.md`는 **DuksanBI 스타일**의 프로젝트 마스터 문서입니다.
- 아래 변경이 발생할 때마다 커밋 전 반드시 `README.md`를 함께 업데이트합니다:
  1. 새로운 기능/모듈 구현 또는 Phase 진척 (로드맵 체크박스 및 상단 `현재 상태` 갱신)
  2. SQLite 테이블·뷰 추가/변경 (`Database/00_HungerAssistant_Schema_Master.sql`과 `README.md`의 DB 객체 현황 동기화)
  3. 실행 스크립트(`npm run ...`) 또는 `.env.example` 항목 변경

## 2. 기능 범위 및 EAC 안전 수칙 (절대 준수)
- **전투 관련 기능 전면 제외:** 실시간 패링/공격 보조, 발소리 시각화, 무기 피해량 계산기, 교전 리플레이 복기 등 전투 보조 기능은 구현하지 않습니다.
- **EAC 무개입:** 게임 메모리 읽기/쓰기, DLL 인젝션, 패킷 분석, 게임 파일 수정, 입력 자동화(매크로)는 일절 금지합니다.
- **프레임 보호:** 듀얼 모니터 컴패니언을 기본으로 하며, 게임 모니터 오버레이는 반드시 **완전 숨김(`Hide`) 토글** 방식으로 구현합니다.

## 3. 데이터베이스 규칙
- 모든 자체 테이블은 `HA_` 접두사, 뷰는 `HA_V_` 접두사를 사용합니다.
- 외부 동기화 스크립트는 **외부 마스터 테이블(10종)**만 Upsert하며, **로컬 개인화 테이블(6종: `HA_UserProfile`, `HA_StashInventory`, `HA_UserQuestProgress`, `HA_EquipmentChecklist`, `HA_MapBookmark`, `HA_AppSetting`)**은 절대 초기화하거나 덮어쓰지 않습니다.
- 아이템 식별은 항상 영문 정규 키(`item_id`)를 PK로 하고, 비공식 한글 패치 번역명은 `HA_ItemLocalization`으로 분리 매핑합니다.

## 4. 서드파티 파일 및 보안 수칙
- 타인이 배포한 비공식 한글 패치(`.zip`, `.pak`, `.ucas`, `.utoc`, `.locres`), 외부 `.exe`, `.env`, 로컬 `.db` 파일은 절대 Git에 커밋하지 않습니다.
- 한글 패치 대응은 로컬 PC의 `Game.locres`를 **읽기 전용**으로 파싱하는 임포터 코드만 저장소에 포함합니다.
