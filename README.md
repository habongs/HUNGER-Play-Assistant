# HUNGER Play Assistant
*HUNGER* 개인 맞춤형 창고·퀘스트·장비 DB·인터랙티브 맵 플레이 어시스턴트

로컬 우선(Local-First) **SQLite** 데이터베이스와 **외부 공개 DB(MetaForge · HUNGER Companion · TH.GL) 자동 동기화**, **비공식 한글 패치 3중 번역 매핑**, **듀얼 모니터 컴패니언 + 완전 숨김 토글 오버레이**를 결합한 비전투형 개인 맞춤형 플레이 보조 시스템입니다.

> **현재 상태:** `Phase 0 (초기 설계 · DB 스키마 · Git 원격 동기화 구성 완료)` — 본 개발은 게이밍 PC에서 본 저장소를 `git clone`하여 이어서 진행합니다.

---

## 주요 기능 및 아키텍처

- **핵심 원칙 (비전투 · EAC 무개입):** 실시간 전투 보조, 패링 알림, 발소리 시각화, 피해량 계산기, 교전 리플레이 복기 등 **모든 전투 관련 기능을 제외**하고, 게임 메모리·패킷·파일·입력에 일절 개입하지 않습니다.
- **디스플레이 전략 (프레임 손실 0% 지향):**
  - **기본 모드 (듀얼 모니터 컴패니언):** 보조 모니터에 로컬 대시보드(`http://localhost:4173`)를 상시 표시하여 게임 모니터의 DX12 `Independent Flip`과 프레임에 영향을 주지 않습니다.
  - **보조 모드 (완전 숨김 토글 오버레이):** 필요 시 단축키(`F6~F8`)로만 호출하고, 닫을 때는 단순 투명이 아니라 **`Hide`(렌더링 0)** 상태로 완전히 비활성화합니다.
- **개인 맞춤형 루팅·창고 판단 엔진 (`HA_V_LootDecision`):**
  - 내 창고 보유량(`owned_qty`)과 미완료 퀘스트(메인/일간/주간/월간)·스캐빈저 직업 재료·개인 목표 수량을 실시간 비교하여 **「창고에 이미 충분함(먹지 말기)」** vs **「몇 개 부족함(필수 획득)」**을 자동 판별합니다.
  - 1칸당 최대 가치(동화 기준 `100C = 1S`, `100S = 1G`), 최대 스택, 칸성비 티어(`S~D`)를 함께 표시합니다.
- **무기·방어구·가방·제작법 DB 체크리스트 (`HA_V_EquipmentChecklistSummary`):**
  - 전투 계산 없이 무기(58종+), 방어구(13종+), 가방(30종+), 제작법(292종+) 스펙과 드롭처를 DB로 조회하고, **내 창고 보유 수량 · 제작법 등록 여부 · 파밍 목표(찜)**를 직접 체크·관리합니다.
- **인터랙티브 파밍 맵:** Leaflet.js 기반으로 부족한 퀘스트 아이템 스폰 컨테이너, 금·은·청동 열쇠 사용처, 탈출구, 스캐빈저 채집 노드, 영구 북마크(★) 및 5단계 경유지 동선을 관리합니다.
- **비공식 한글 패치 대응 (`HA_ItemLocalization`):**
  - 영문 정규 키(`item_id`)를 PK로 유지하고 `비공식 한패명 ↔ MetaForge 한글명 ↔ 영문 원문 ↔ 초성/줄임말`을 3중 매핑합니다.
  - 게임 PC의 `Game.locres`를 **읽기 전용**으로 로컬 파싱해 최신 한패(수정판 포함) 번역명을 앱에 즉시 반영합니다.

---

## 로컬 운영 ↔ 외부 DB 동기화 및 PC 간 Git 협업 파이프라인

HUNGER Play Assistant는 **외부 마스터 DB(시세·퀘스트·장비·맵)**와 **로컬 개인 데이터(내 창고·퀘스트 진행·장비 체크·북마크)**를 엄격히 분리하며, 모든 설계·스키마·진행 이력은 본 `README.md`와 GitHub 원격 저장소(`habongs/HUNGER-Play-Assistant`)에 항상 동기화합니다.

### 1. 전체 아키텍처 및 데이터 흐름

```mermaid
flowchart LR
    subgraph EXT ["1. 외부 공개 DB & 로컬 한글 패치 (Read-Only)"]
        MetaForge["MetaForge HUNGER (한국어/패치/퀘스트)"]
        Companion["HUNGER Companion (아이템/드롭/지도)"]
        THGL["TH.GL HUNGER (지도 핀/장비 스펙)"]
        Locres["로컬 비공식 한패 (Game.locres 읽기 전용)"]
    end

    subgraph LOCAL ["2. 로컬 PC 코어 & SQLite (Local-First)"]
        SyncJob["외부 DB 동기화 & 한패 임포터 (npm run db:sync)"]
        MasterTbl[("마스터 테이블 10종 (HA_Item / Quest / Spec / MapPin)")]
        PersonalTbl[("개인화 테이블 6종 (HA_Stash / Progress / Equipment / Bookmark)")]
        Views["스마트 판단 뷰 3종 (HA_V_LootDecision / QuestDeficit / Equipment)"]
        SyncJob -->|"Upsert 갱신"| MasterTbl
        MasterTbl --> Views
        PersonalTbl -->|"외부 동기화 시 영구 보존"| Views
    end

    subgraph UI ["3. 사용자 화면 (프레임 손실 0% 구성)"]
        DualMon["보조 모니터 컴패니언 웹 (http://localhost:4173)"]
        ToggleOvl["게임 모니터 완전 숨김 토글 오버레이 (F6~F8, 기본 Hide)"]
        Views --> DualMon
        Views --> ToggleOvl
    end

    subgraph GIT ["4. PC 간 작업 동기화 (GitHub)"]
        Repo["github.com/habongs/HUNGER-Play-Assistant (코드 · SQL · README 상시 동기화)"]
        Backup["개인 창고 JSON 백업 (선택적 수동 이관)"]
    end

    MetaForge --> SyncJob
    Companion --> SyncJob
    THGL --> SyncJob
    Locres --> SyncJob
    PersonalTbl -.->|"Export / Import"| Backup
```

---

### 2. 표준 PC 간 개발 ➔ 동기화 ➔ 플레이 절차 (5단계)

#### Step 1. 다른 PC(게이밍 PC)에서 저장소 복제 및 초기 세팅
```powershell
git clone https://github.com/habongs/HUNGER-Play-Assistant.git
cd HUNGER-Play-Assistant
copy .env.example .env
notepad .env   # 로컬 SQLite 경로, 게임 한패 Game.locres 경로(선택), 단축키 확인
```

#### Step 2. 로컬 SQLite DB 초기화 및 외부 마스터 DB 동기화
`Database/00_HungerAssistant_Schema_Master.sql`로 로컬 DB를 생성한 뒤, 외부 공개 DB와 로컬 한글 패치 명칭을 동기화합니다. *(구현 단계에서 스크립트 제공 예정)*
```powershell
# (Phase 1 구현 예정)
npm run db:init          # Database/00_HungerAssistant_Schema_Master.sql 적용
npm run db:sync          # MetaForge / Companion / TH.GL 마스터 데이터 Upsert
npm run db:import-locres # (선택) 내 PC 한패 Game.locres 읽기 전용 스캔 → HA_ItemLocalization 반영
```

#### Step 3. 신규 테이블·뷰·모듈 추가 시 마스터 SQL 및 README 동시 반영
개발 중 SQLite 스키마나 핵심 모듈을 변경한 경우, 다음 작업 PC에서 컨텍스트가 끊기지 않도록 반드시 아래 파일을 함께 갱신합니다.
- **신규 테이블/뷰:** `Database/00_HungerAssistant_Schema_Master.sql` 및 `Database/README.md` 반영 (`HA_` / `HA_V_` 접두사 필수)
- **문서·진행상태 동기화:** 루트 `README.md`의 **현재 상태 · DB 객체 현황 · 로드맵 체크박스** 즉시 업데이트

#### Step 4. 듀얼 모니터 컴패니언 + 토글 오버레이 실행
```powershell
# (Phase 1~2 구현 예정)
npm run dev              # 로컬 SQLite API + 듀얼 모니터 컴패니언(:4173) 실행
npm run dev:overlay      # (선택) 게임 모니터 완전 숨김 토글 오버레이 래퍼 동시 실행
```
- **기본 운용:** 듀얼 모니터 중 보조 모니터에 컴패니언 창을 띄워 두고 창고 수량·퀘스트·무기/방어구 DB·지도를 확인합니다.
- **게임 모니터 토글:** 필요할 때만 `F6`(전체 숨김/표시) 또는 `F7`(빠른 검색)으로 잠깐 띄우고 즉시 숨깁니다.

#### Step 5. 작업 종료 후 Git 커밋 · Push (README 동기화 게이트)
```powershell
git status               # .env, *.db, *.zip, *.exe 등 제외 파일 혼입 여부 확인
git add .
git commit -m "feat(stash): ..."
git push origin main
```

---

## 환경 변수 및 로컬 경로 설정 (`.env`)

로컬 환경 설정은 `.env.example` 템플릿을 복사해 `.env`로 관리합니다(`.env`는 Git 커밋 금지).

```env
APP_ENV="development"

# 1. 로컬 SQLite 데이터베이스 경로 (Git 미추적)
SQLITE_DB_PATH="./data/hunger_assistant.db"
PERSONAL_BACKUP_PATH="./data/backup/personal_state.json"

# 2. 듀얼 모니터 컴패니언 서버 및 토글 오버레이 설정
COMPANION_HOST="127.0.0.1"
COMPANION_PORT="4173"
OVERLAY_DEFAULT_HIDDEN="true"
HOTKEY_TOGGLE_OVERLAY="F6"
HOTKEY_QUICK_SEARCH="F7"
HOTKEY_MAP_VIEW="F8"

# 3. 외부 공개 DB 동기화 소스 (Read-Only)
SYNC_METAFORGE_BASE_URL="https://metaforge.app/hunger"
SYNC_COMPANION_BASE_URL="https://hunger-companion.com"
SYNC_THGL_BASE_URL="https://hunger.th.gl"
SYNC_ON_STARTUP="true"

# 4. (선택) 내 PC 비공식 한글 패치 Game.locres 읽기 전용 경로
# 타인의 한패 파일은 Git에 올리지 않으며, 로컬 PC에서만 읽기 전용으로 번역명 매핑에 활용합니다.
LOCAL_KR_PATCH_LOCRES_PATH=""
```

---

## 데이터베이스 객체 현황 및 동기화 도구

상세 명세는 [`Database/README.md`](Database/README.md) 및 [`Database/00_HungerAssistant_Schema_Master.sql`](Database/00_HungerAssistant_Schema_Master.sql)에서 확인할 수 있습니다.

### 1. 데이터 동기화 및 개인 백업 스크립트 (계획)

| 구분 | 예정 명령어 | 방향 | 동작 내용 및 안전 장치 |
| :--- | :--- | :---: | :--- |
| **로컬 DB 초기화** | `npm run db:init` | `SQL Master` ➔ `SQLite` | `00_HungerAssistant_Schema_Master.sql` 실행 (WAL 모드, 기본 프로필·설정 시드) |
| **외부 마스터 동기화** | `npm run db:sync` | `외부 공개 DB` ➔ `마스터 10종` | 시세·퀘스트·무기/방어구 스펙·맵 핀만 안전 Upsert (**개인화 테이블 6종 영구 보존**) |
| **한글 패치 명칭 매핑** | `npm run db:import-locres` | `로컬 Game.locres` ➔ `HA_ItemLocalization` | 게임 설치 폴더의 한패 파일을 읽기 전용 파싱하여 인게임 번역명과 100% 일치시킴 |
| **개인 상태 백업/복원** | `npm run db:export-personal` / `import` | `개인화 6종` ↔ `JSON` | 창고 보유량·완료 퀘스트·장비 체크리스트·맵 북마크를 다른 PC로 안전하게 이관 |

### 2. HUNGER Play Assistant 데이터베이스 객체 현황 (16 테이블 · 3 뷰)

1. **외부 마스터 테이블 (10종 — 외부 DB 동기화 Upsert 대상):**
   - **아이템 & 다국어 (2종):** `HA_Item` (아이템·가격·스택·칸성비·티어), `HA_ItemLocalization` (비공식 한패/MetaForge/영문/초성 3중 매핑)
   - **장비 상세 DB (2종):** `HA_WeaponSpec` (무기 유형·탄종·기본 스펙·제작법), `HA_ArmorSpec` (방어구 부위·방어력·내구도·가방 슬롯)
   - **퀘스트 & 직업 (3종):** `HA_Quest` (메인/일간/주간/월간), `HA_QuestRequirement` (퀘스트별 필요 수량), `HA_ProfessionRecipe` (스캐빈저 등 숙련 구간별 가공 재료)
   - **파밍 & 맵 & 이력 (3종):** `HA_ContainerDrop` (컨테이너별 드롭 역검색), `HA_MapPin` (열쇠·탈출구·던전·채집 노드), `HA_SyncLog` (외부 동기화·빌드 이력)
2. **로컬 개인화 테이블 (6종 — 외부 동기화 시 절대 보존):**
   - `HA_UserProfile` (가브리엘 / 스캐빈저 / 숙련도 / 선호 언어 설정)
   - `HA_StashInventory` (내 창고 보유 수량, 추가 목표 수량, 수동 보관/무시/판매 규칙)
   - `HA_UserQuestProgress` (퀘스트 완료 체크 및 반복 퀘스트 추적 설정)
   - `HA_EquipmentChecklist` (무기·방어구·가방·제작법 보유 수량, 제작법 등록 체크, 파밍 찜 ⭐)
   - `HA_MapBookmark` (맵별 영구 북마크 ★ 및 5단계 파밍 경유지)
   - `HA_AppSetting` (듀얼 모니터·완전 숨김 토글·단축키 설정)
3. **스마트 판단 뷰 (3종):**
   - `HA_V_QuestDeficit` (미완료 퀘스트 기준 아이템별 필요 총량 자동 합산)
   - `HA_V_LootDecision` (창고 보유량 vs 필요량 비교 → `MUST_LOOT` / `STASH_SUFFICIENT` / `HIGH_VALUE_SELL` 등 자동 판정)
   - `HA_V_EquipmentChecklistSummary` (무기·방어구·가방·제작법 스펙 + 내 보유/찜 상태 통합 조회)

---

## 프로젝트 구조

```text
HUNGER-Play-Assistant/
├── Database/
│   ├── 00_HungerAssistant_Schema_Master.sql   # SQLite 전체 테이블(16종)·뷰(3종)·기본 시드 마스터 DDL
│   └── README.md                              # DB 이원화·루팅 판단 로직·한패 3중 매핑 명세
├── docs/
│   ├── ARCHITECTURE.md                        # 듀얼 모니터/토글 오버레이·4대 모듈 상세 설계서
│   ├── HUNGER_Knowledge_Base.md               # Hotfix 2 기준 퀘스트·파밍·직업·설정 공략 지식 베이스
│   └── ROADMAP_AND_SYNC.md                    # v0.1~v1.0 개발 로드맵 및 PC 간 README 동기화 체크리스트
├── src/                                       # (Phase 1부터 구현: 코어 백엔드, 듀얼 모니터 웹 UI, 토글 쉘)
├── scripts/                                   # (Phase 1부터 구현: 외부 DB 동기화, Game.locres 임포터, 백업)
├── AGENTS.md                                  # 타 PC AI 에이전트 작업 시 자동 준수 규칙 (README 동기화 등)
├── .env.example                               # 로컬 환경 변수 템플릿
├── .gitignore                                 # 서드파티 zip/exe/한패, 로컬 .db, .env 철저 제외
└── README.md                                  # 프로젝트 마스터 문서 (항상 최신 상태 동기화)
```

---

## 모듈 표준 아키텍처 및 개발·동기화 규칙

### 1. 모듈별 디렉터리 및 도메인 매핑

| 모듈 구분 (한글) | 모듈 영문 키 | UI 폴더 경로 (예정) | 백엔드/서비스 경로 (예정) | 담당 기능 도메인 |
| :--- | :---: | :--- | :--- | :--- |
| **창고·루팅 판단** | `stash` | `src/components/stash/` | `src/services/stash/` | 창고 보유 수량 관리, 부족/충분 자동 판정, 1칸당 가치 검색 |
| **퀘스트 트래커** | `quest` | `src/components/quest/` | `src/services/quest/` | 메인/일간/주간/월간 퀘스트 완료 체크, 잔여 필요품 집계 |
| **장비 DB 체크리스트** | `equipment` | `src/components/equipment/` | `src/services/equipment/` | 무기·방어구·가방·제작법 스펙 조회, 보유/등록/찜 체크 |
| **직업·재료 추적** | `profession` | `src/components/profession/` | `src/services/profession/` | 스캐빈저 등 숙련 구간별 가공 재료 목표량 자동 연동 |
| **인터랙티브 맵** | `map` | `src/components/map/` | `src/services/map/` | Leaflet 기반 파밍 위치, 열쇠, 탈출구, 북마크 및 경유지 동선 |
| **동기화·로컬라이징** | `sync` | `src/components/sync/` | `scripts/sync/` | 외부 공개 DB Upsert, 로컬 한패 `Game.locres` 매핑, JSON 백업 |
| **오버레이·설정** | `overlay` | `src/components/overlay/` | `src/overlay/` | 완전 숨김 토글(`F6~F8`), 듀얼 모니터 창 배치, 프로필 설정 |

---

### 2. 디스플레이 및 비공식 한글 패치 운용 원칙

1. **듀얼 모니터 우선 + 완전 숨김 토글:**
   - 기본 화면은 보조 모니터의 컴패니언 웹/창으로 운용하여 게임 모니터의 DX12 프레임 페이싱을 방해하지 않습니다.
   - 게임 모니터 오버레이는 단축키 호출 시에만 렌더링하고, 숨김 시 창을 완전히 비활성화(`Hide`)합니다.
2. **비공식 한글 패치 호환성 우선:**
   - 커뮤니티 한글 패치(원본 `EA_1.0_51749` 및 수정판)의 번역명이 MetaForge 한국어와 다를 수 있으므로, 모든 검색과 표시 로직은 `HA_ItemLocalization`을 거칩니다.
   - 초성 검색(예: `ㅅㅅㅎㄷㄱ` → `신선한 달걀`)과 영문 원문 검색을 동시에 지원합니다.

---

### 3. 명명 규칙 · README 상시 동기화 · EAC 보안 수칙

1. **데이터베이스 명명 규칙:**
   - 모든 자체 테이블은 **`HA_`** 접두사, 모든 뷰는 **`HA_V_`** 접두사를 사용합니다.
   - 스키마 변경 시 반드시 `Database/00_HungerAssistant_Schema_Master.sql` 마스터 파일을 기준으로 관리합니다.
2. **README 상시 동기화 원칙 (PC 간 협업 필수):**
   - 새로운 모듈 추가, DB 테이블/뷰 변경, 주요 기능 완료, 스크립트 변경 시 **커밋 전 반드시 루트 `README.md`의 해당 섹션과 로드맵 상태를 갱신**합니다.
   - 어떤 PC에서 `git pull`을 받아도 `README.md`만 읽으면 현재 아키텍처·DB 현황·다음 할 일을 즉시 파악할 수 있어야 합니다.
3. **EAC 안전 · 저작권 · Git 보안 수칙:**
   - **금지 기능:** 게임 메모리 접근, DLL 인젝션, 패킷 분석/변조, 게임 파일 수정, 입력 매크로, 실시간 전투 보조(패링/에임/적 탐지/발소리 시각화)는 어떤 형태로도 구현하지 않습니다.
   - **저작권/재배포 금지 준수:** 타인이 제작·배포한 비공식 한글 패치(`.zip`, `.pak`, `.ucas`, `.utoc`, `.locres`), 외부 오버레이(`.exe`), 인트로 스킵 파일 등 서드파티 배포물은 절대 Git에 커밋하지 않습니다(`.gitignore` 등록 완료).
   - **개인/환경 파일 제외:** `.env` 및 로컬 SQLite 파일(`*.db`)은 Git에 커밋하지 않으며, `.env.example` 템플릿과 SQL 스키마만 관리합니다.

---

## 개발 로드맵 및 현재 진행 상태

- [x] **Phase 0 — 초기 설계 · DB 스키마 · Git 원격 저장소 구성** *(2026-12-14 완료)*
  - [x] 프로젝트 아키텍처 정의 (비전투·듀얼 모니터·완전 숨김 토글·로컬 우선)
  - [x] SQLite 마스터 스키마 설계 (`HA_` 테이블 16종 · 스마트 판단 뷰 3종)
  - [x] Hotfix 2 기준 공략 지식 베이스 정리 ([`docs/HUNGER_Knowledge_Base.md`](docs/HUNGER_Knowledge_Base.md))
  - [x] DuksanBI 표준 양식 `README.md` 및 타 PC AI 협업 규칙(`AGENTS.md`) 수립
- [ ] **Phase 1 — 코어 DB 엔진 · 외부 DB 동기화 · 로컬 한패 매핑 (`v0.1`)**
  - [ ] 로컬 SQLite 초기화 및 MetaForge / Companion / TH.GL 동기화 스크립트 구현
  - [ ] 로컬 `Game.locres` 읽기 전용 파서 → `HA_ItemLocalization` 매핑 구현
  - [ ] 듀얼 모니터용 로컬 웹 컴패니언 기본 프레임워크 구축 (`:4173`)
- [ ] **Phase 2 — 개인 창고 & 퀘스트 스마트 트래커 (`v0.2`)**
  - [ ] 창고 보유량 빠른 증감 UI & `MUST_LOOT` / `STASH_SUFFICIENT` 자동 판정 화면
  - [ ] 퀘스트(메인/일간/주간/월간) 완료 체크 & 스캐빈저 직업 숙련도 재료 연동
  - [ ] 1칸당 가치(동화/은화/금화) 및 스택 효율 계산기
- [ ] **Phase 3 — 무기·방어구·가방·제작법 DB 체크리스트 (`v0.3`)**
  - [ ] 카테고리/등급/탄종/부위별 장비 DB 검색·비교 화면
  - [ ] 보유 개수·제작법 등록 완료·파밍 찜(⭐)·개인 메모 관리 기능
- [ ] **Phase 4 — 인터랙티브 맵 & 완전 숨김 토글 오버레이 (`v0.4`)**
  - [ ] Leaflet.js 기반 파밍 맵(부족 퀘스트품 스폰, 열쇠, 탈출구, 채집 노드, 5경유지)
  - [ ] 게임 모니터용 경량 완전 숨김 토글 오버레이 쉘(`F6~F8`, 기본 `Hide`)
- [ ] **Phase 5 — 개인 백업/복원 · 안정화 (`v1.0`)**
  - [ ] 개인 창고·퀘스트·체크리스트 JSON 내보내기/가져오기 및 패치 자동 감지
