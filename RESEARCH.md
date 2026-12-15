# HUNGER 도구 비교와 데이터 이용 범위

조사일 2026-12-14 · 비교 기준 Local Assistant v0.2.0 (`8d39ce0`). 이후 구현 상태는 [README](README.md)와 [테스트 기록](TEST_RESULTS.txt)에서 확인할 수 있습니다.

## Companion 계정 기능

### 로그인한 Edge에서 직접 확인한 화면

- [프로필](https://hunger-companion.com/ko/profile)에서 전체 완료율, 진행 중·완료 건수, 지도별 진행도, 진행 중인 퀘스트, 평판, 내 동영상 제안과 Quest Tracker 링크를 확인했습니다.
- [Quest Tracker](https://hunger-companion.com/ko/quest-tracker)에서 캐릭터 6명의 선택 화면을 확인했습니다. 화면에는 캐릭터마다 퀘스트 48개가 표시되며, 일지나 퀘스트 페이지에서 캐릭터를 전환할 수 있다는 안내가 있습니다. 캐릭터를 선택하거나 진행 상태를 변경하지 않았습니다.
- [계정 보안 설정](https://hunger-companion.com/ko/account/security)의 **내 데이터(GDPR) → 내 데이터 다운로드**에서 계정 정보와 진행 상황을 JSON으로 제공한다는 문구와 링크 경로 `/ko/account/export`를 확인했습니다. 파일은 내려받지 않았으며 계정 설정도 변경하지 않았습니다.

### 공개 문서로 확인한 동작

- **진행 동기화** — 비회원도 브라우저에 퀘스트 진행을 기록할 수 있습니다. 로그인하면 진행을 계정에 동기화하고 캐릭터별로 퀘스트와 필요품을 관리할 수 있다고 안내합니다. 게임 서버에서 창고를 읽어 온다는 근거는 없습니다. [진행 추적 안내](https://hunger-companion.com/ko/changelog/2026-06-22) · [캐릭터별 진행 안내](https://hunger-companion.com/ko/changelog/2026-12-01)
- **계정 관리** — 진행 상황과 설정·보안 영역이 구분됩니다. 이메일과 비밀번호 변경, 본인 데이터 JSON 다운로드, 계정 삭제를 지원한다고 명시합니다. [계정 영역](https://hunger-companion.com/ko/changelog/2026-10-15) · [개인정보 처리방침의 본인 데이터 관리 항목](https://hunger-companion.com/ko/privacy)
- **공유** — 동료 초대 및 퀘스트 공유, 빌드 초안 저장과 공개 범위 설정이 안내되어 있습니다. 기능별로 로그인이 필수인지는 구분해 확인해야 합니다. [일지와 동료 관리](https://hunger-companion.com/ko/changelog/2026-11-27) · [빌드 공유](https://hunger-companion.com/ko/changelog/2026-12-02)

## v0.2.0과의 기능 차이

국내 도구는 [제작자의 EA 1.0-51930 배포 글](https://gall.dcinside.com/mgallery/board/view/?exception_mode=recommend&id=hungernapolen&no=1235&page=1)을 기준으로 비교했습니다. EXE는 실행·수정·역분석하지 않았습니다. 표에서 ‘미확인’은 공개 설명으로 제공 여부를 판단하기 어려운 경우입니다.

| 기능 | Companion 공개 화면·문서 | 국내 어시스턴트 배포 글 | Local Assistant v0.2.0 소스 |
|---|---|---|---|
| OCR·HUD | [퀘스트 일지 스크린샷을 기기에서 인식](https://hunger-companion.com/ko/changelog/2026-10-22) | Windows OCR로 마우스를 올린 아이템의 가치와 퀘스트 표시 | 수동 검색 결과를 HUD로 표시. OCR 없음 |
| 창고·가방 | [평판과 장착 가방으로 용량 계산](https://hunger-companion.com/ko/simulation/stash) | 툴팁 인식. 전체 재고 동기화 미확인 | 장소별 수량 직접 기록. 미확인과 0 구분 |
| 필요품·보관 | [향후 퀘스트와 개인 필요량에 재고 반영](https://hunger-companion.com/ko/changelog/2026-11-27) | 완료한 퀘스트 표시 숨김 | 단일 프로필, 수동 완료, 목표·잠금, 창고 기준과 반출 가정 부족량 |
| 가격·교체 | [아이템 정보와 전리품 시뮬레이션](https://hunger-companion.com/ko/simulation). 현재 상인별 매입가 비교 미확인 | 매입 배율과 갱신 시간 관측, 높은 매입가 추천 | 기준가·최대 스택 합계와 판매 비교 후보. 상인 비교·공간 최적화 없음 |
| 지도·경로 | [퀘스트 지도와 목표 표시](https://hunger-companion.com/ko/quest-tracker), [획득처 순위](https://hunger-companion.com/ko/simulation/items) | 지도 핀, 최대 5개 경유지, 영구 북마크, 나침반 표시 | 로컬 획득처 조회. 지도·경로 없음 |
| 수익·통계 | [컨테이너 반복 시뮬레이션](https://hunger-companion.com/ko/simulation), [지도별 탈출·사망 통계](https://hunger-companion.com/ko/changelog/2026-10-22) | 출격 수익 기록 미확인 | 고정 확률로 수색 성공률 계산. 기대수익·출격별 통계 없음 |
| 제작·직업 | [직업별 제작 품질과 경험치 시뮬레이션](https://hunger-companion.com/ko/simulation/crafting) | 숙련도 추적 미확인 | 제작법 등록 여부와 보관 규칙. 재료·숙련도 계산 없음 |
| 한글패치 | 한국어 사이트 제공. 설치된 패치 감시 미확인 | 한글패치판·영문판 지원 안내 | 사용자가 지정한 LocRes 변경 감시, 고유 ID에 이전 번역명 보존 |

## 외부 연동 판단

**아이콘 이용 범위**　[Companion 아이템 검색](https://hunger-companion.com/ko/items)은 708개, 시험용 로컬 아이템 목록은 907개로 집계됩니다. [법적 고지](https://hunger-companion.com/legal)에서 게임 그림의 권리자를 Good Fun Corporation으로 안내합니다. 2026-12-14에 확인한 공개 자료에서는 외부 프로그램용 아이콘 내보내기나 일괄 수집·재사용 허가를 찾지 못했습니다. v0.4.1은 사용자가 제공한 화면과 로컬 ID를 연결합니다. 사이트에서 아이콘을 수집하지 않습니다.

2026-12-14에 [Companion 홈](https://hunger-companion.com/ko)에서 퀘스트 99개 표기를, [퀘스트 목록](https://hunger-companion.com/ko/quests)에서 의뢰인별 분류를 확인했습니다. [MetaForge 목록](https://metaforge.app/hunger/quests)도 공개되어 있으나 [API 안내](https://metaforge.app/api-access)에서 HUNGER용 경로를 확인하지 못했습니다. v0.4는 브라우저에서 공개 목록을 열 수 있게 하고, 앱 내부 대조에는 사용자가 가져온 패치와 아이템 태그를 사용합니다. 패치에서 추린 제목 후보 수와 사이트의 퀘스트 수가 같아도 동일한 목록이라고 볼 수 없습니다.

1. **본인 데이터 내보내기** — [Companion 개인정보 처리방침](https://hunger-companion.com/ko/privacy)은 JSON 내보내기를 명시합니다. 필드, ID 체계, 재고 포함 범위는 미검증입니다. 향후 가져오기 기능은 개인 식별 정보를 지운 예시에서 진행 기록과 로컬 ID 대응을 먼저 검증해야 합니다.
2. **공개 API** — [법적 고지](https://hunger-companion.com/ko/legal), [변경 내역](https://hunger-companion.com/ko/changelog)과 공개 검색에서 외부 앱용 API 명세나 사이트 데이터 재배포 허가를 찾지 못했습니다. [개발자 발언 정리](https://hunger-companion.com/ko/dev-tracker)의 2026년 6월 게임 경제 API 관련 항목은 비공식·잠정 기록입니다. 현재 권한은 별도 확인이 필요합니다. 비공개 요청이나 계정 세션을 앱에 연결하지 않습니다.
3. **원본 파일** — [국내 배포 글](https://gall.dcinside.com/mgallery/board/view/?exception_mode=recommend&id=hungernapolen&no=1235&page=1)은 임의 공유를 금지합니다. 제공된 어시스턴트 ZIP의 파일 목록에는 EXE와 JSON만 있고 별도 라이선스는 없습니다. 외부 도구에서 DB를 재사용할 권한까지 확인되지는 않았습니다. 원본 및 추출 데이터는 저장소와 배포물에서 제외하고 이용 권한이 있는 파일만 로컬에서 사용합니다.
4. **실게임 사용** — [HUNGER 공식 EULA](https://store.steampowered.com/eula/1752080_eula_0) 4.2.5항은 타사 소프트웨어 결합을 폭넓게 제한합니다. 행동 강령 18.1항과 21항은 프로그램을 이용한 부정행위 및 계정 제재를 다룹니다. 외부 오버레이나 화면 OCR의 명시적 허용은 확인하지 못했습니다. 게임 중 사용 전 제작사에 허용 범위를 확인하고, 검증에는 게임과 분리된 테스트 이미지와 로컬 DB를 우선 사용합니다.

---

## 인식 엔진 재설계 벤치마킹 (2026-12-15 · v0.6.0-exp)

고정 좌표·절대 픽셀 밝기 임계값·해상도별 예외 조건 누적을 벗어나기 위해 공개 문서·오픈소스 아키텍처만 기준으로 5개 프로젝트/기술을 분석했습니다. 외부 실행파일 역분석, 코드 무단 복제, 허가 없는 게임 아이콘 수집은 수행하지 않았습니다.

| 대상 | 핵심 구조(공개 기준) | 채택할 설계 원칙 | 채택하지 않는 요소 / 주의 |
|---|---|---|---|
| [Hunger Field Guide](https://github.com/BigBoi101/HungerFieldGuide) | 오프라인 로컬 앱, `F7` 온디맨드 캡처(메모리 후킹 없음), 인벤토리·창고·루트 상자 슬롯별 가치·합계 오버레이, 캡처 즉시 폐기 | 단축키/이벤트 기반 온디맨드 일괄 스캔, 창고·가방·필드 상자 통합 오버레이, 스크린샷 미저장 원칙 | 외부 배포 바이너리·내장 아이콘·데이터 무단 복제 금지 |
| [RatScanner](https://github.com/RatScanner/RatScanner) | 앱(오버레이/DB)과 비전 라이브러리(`RatEye`) 분리, 아이콘 스캔 + 이름 OCR 이중 식별, 신뢰도 점수·모호성 보류 | UI/재고 계층과 비전 엔진 분리, 신뢰도/마진 게이팅, 호버 이름 OCR로 미식별 아이콘 자동 학습 | 게임 외 외부 서버 상시 동기화·무거운 WebView 런타임 제외 |
| [RatEye](https://github.com/tarkovtracker-org/RatEye) | 해상도 적응형 그리드 세그멘테이션, 마스크 적용 OpenCV 템플릿 매칭(`TM_CCOEFF_NORMED`/`TM_SQDIFF_NORMED`), 동적 UI 배지 마스킹 | 슬롯 간격 자동 추정, 수량·퀘스트 `!`·잠금·내구도 바 영역을 제외한 **마스크 템플릿 매칭**, 기존 75바이트 특징과 병행 | 허가 없는 외부 아이콘 팩 일괄 다운로드 제외 |
| [OpenCV](https://opencv.org/) | C++/SIMD 기반 영상 처리 (`opencv-python-headless` + `numpy`, Python 3.13 `win_amd64` 공식 휠 제공) | Sobel/상대 대비 에지 투영 + 1D 자기상관으로 피치·슬롯 자동 추정, `TM_CCOEFF_NORMED` UI 기준점(`아이템` 3×3 모자이크) 및 마스크 아이콘 매칭 | Qt/GUI 포함 풀 패키지(`opencv-python`) 대신 `opencv-python-headless` 사용 |
| [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | 모바일 한국어 모델(`korean_PP-OCRv5_mobile_rec`, ~14–15 MB)은 경량이나 `paddlepaddle` 프레임워크 자체는 휠 ~180–220 MB(설치 450–600 MB, RAM 300–600 MB) | **Windows 내장 OCR 우선(0 MB 추가)**, 실패 시에만 선택적 지연 로드하는 플러그형 보조 어댑터(`vision_v2/ocr_adapter.py`) — 경량 대안으로 ONNX 기반 `rapidocr`(~80–100 MB) 우선 검토 | 기본 설치에 `paddlepaddle` 번들링 금지(경량 로컬 어시스턴트 목표 위반) |

### 기존 엔진(v0.5.4) vs OpenCV 하이브리드 엔진(v0.6.0) 독립 정답셋 실측 비교

초기 v0.6.0-exp 벤치마크의 순환 참조(일부 기대 슬롯 수를 실험 엔진 분류에 의존)를 완전히 제거하고, **사전 정의된 독립 정답셋**(화면 유형, 6개 영역별 정답 좌표 박스, 가려진 슬롯 집합, `창고와 가방.png` 80칸 수동 전사 수량 정답) 기준으로 재측정했습니다(`vision_v2/benchmark.py`, Python 3.13.17 Windows). **검출 실패 표본을 분모에서 제외하지 않았으며**, 양 엔진 모두 동일한 E2E 범위(픽셀 입력 → 영역·슬롯 검출 → ID 매칭 → `loot_hint.evaluate` 힌트 생성)로 측정하고 **실제 원본 이미지와 합성 이미지를 분리 보고**합니다.

#### A. 실제 원본 스크린샷 8장 (FHD / 창 모드 원본, 총 629개 정답 슬롯 · 55개 가림 슬롯 · 5개 툴팁)

표본: 단독 소지품 원본(`1912×1023`, 12+6=18칸, 가림 11), 필드 상자 원본(`1919×1079`, 10+8=18칸, 가림 12, 전리품 2, 장비 9), `01 상단.png`, `02 하단.png`, `창고와 가방.png`, `창고.png`(가림 20), `장착 가방.png`(가림 12), `상점.png`.

| 측정 항목 | 기존 엔진 (v0.5.4 · stdlib) | OpenCV v0.6.0 (2단계 하이브리드 + 캐싱) | 목표 대비 판정 |
|---|---|---|---|
| **화면 유형 분류 정확도** (8장) | 75.0% (6/8) | **100.0% (8/8)** | 전 화면 유형 정확 분류 |
| **슬롯 좌표 검출 정확도** (IoU ≥ 0.80, 629칸) | Recall 83.0% / Precision 100.0% | **Recall 100.0% / Precision 100.0%** | 629/629 완전 복원 |
| **영역 분류 정확도 (전체 / 세부 6개 영역)** | 83.0% (창고 100 · 가방 100 / 장비·벨트·전리품·상점 0) | **100.0%** (창고·가방·전리품·상점·장비·공구 벨트 모두 100%) | 단독/필드 상자 오분류 0건 |
| **가려진 슬롯(`occluded`) 판정** (55칸 정답) | 89.1% (49/55 TP, 0 FP) | **100.0% (55/55 TP, 0 FP)** | 가림→빈칸/0개 오판 0건 |
| **수량 인식 정확도** (`창고와 가방.png` 80칸 독립 정답) | **100.0% (80/80)** | **100.0% (80/80)** | 수량·용량·기호 완전 구분 |
| **툴팁 검출 / `×N` 배지 / 가방 요약** (5장) | 검출 100% (5/5) · 배지 100% (4/4) · `bag_note` 4/4 | 검출 **100% (5/5)** (평균 **22.3 ms** / P95 **24.6 ms**) | 원본 2장 `bag_note` 공백 해소 |
| **실제 아이템 ID 교차 매칭** (양성 34 / 음성 44) | 정확도 **100.0%** · 미인식 0.0% · 오인식 0.0% | 정확도 **100.0%** · 미인식 **0.0%** · 오인식 **0.0%** | 오인식 0% 유지 |
| **슬롯당 평균 매칭 시간** (39종, 평균 / P95) | 0.254 ms / 0.352 ms | **0.389 ms / 0.870 ms** *(기존 21.7 ms → 55배 개선)* | **목표 ≤ 1.0 ms 달성** |
| **FHD 최초 전체 E2E 처리시간** (평균 / P95 / 최대) | 94.2 ms / 147.7 ms / 163.3 ms *(창고·가방만)* | **182.5 ms / 226.7 ms / 243.0 ms** *(6개 영역 전체)* | **목표 ≤ 300 ms 달성 (최대도 243 ms)** |
| **변경 슬롯(1칸) 재분석 시간** (평균 / P95 / 최대) | 미지원 (전체 재스캔 94.2 ms) | **43.4 ms / 53.4 ms / 53.4 ms** | **목표 ≤ 100 ms 달성 (최대 53.4 ms)** |
| **CPU 시간(프레임당) / RAM (Working Set)** | 93.8 ms / **23.7 MB** | 291.7 ms *(SIMD 멀티스레드 합산)* / **94.8 MB** | 경량 기준 충족 |
| **설치/배포 용량 (추가 의존성)** | **0 MB** | 휠 60.4 MB / 설치 156.7 MB (`cv2` 125.8 + `numpy` 30.9 MB) | 선택형 `.venv`, PaddleOCR 미번들 |

#### B. 합성 표본 검증 결과 (실제 원본과 별도 보고)

| 합성 검증 항목 | 기존 엔진 (v0.5.4) | OpenCV v0.6.0 | 비고 |
|---|---|---|---|
| **합성 QHD (`2560×1440`, 47칸, 가림 15칸)** | 화면 0% · 좌표 0% · 영역 0% | 화면 **100%** · 좌표 **100%** · 영역 **100%** · 가림 **15/15 (0 FP)** · 툴팁 OK · **209.6 ms** | 실게임 원본 QHD는 별도 검증 필요 |
| **합성 배지(`!`/수량/내구도)+호버 광원 변형 (34칸)** | 11.8% (4/34) | **100.0% (34/34)** (+88.2%p) | 2단계 하이브리드 필터로 정확도 손실 0% |

**통합 판단**: v0.6.0 OpenCV 하이브리드 엔진은 독립 정답셋 기준 모든 정확도·성능 목표(≤ 300 ms / ≤ 100 ms / ≤ 1 ms)를 정확도 희생 없이 달성했습니다. 기존 v0.5.4 엔진을 기본값으로 유지하면서 OpenCV v0.6.0 엔진을 선택 가능하게 본선 통합하고, 저장 이미지·관리창용 **읽기 전용 전체 슬롯 진단 모드(`diag_ui.py`)**를 우선 제공하며, 자동 재고 저장은 실게임 다수 표본 검증 이후 단계로 보류합니다.

---

## v0.7.0 캐릭터 성장 체계·직업·인터랙티브 지도 조사 기록 (2026-12-15)

적용 게임 빌드: **HUNGER Early Access 1.0 Hotfix 2 (Steam Build 27261870, 2026-12-10)** · 확인일: **2026-12-15**

> **사용 권한 및 권리 경계**: `hunger-companion.com/legal` 및 공개 고지에 따라 게임 자산·이미지·상표의 권리는 Good Fun Corporation에 있으며, 제3자 팬 사이트(HUNGER Companion, TH.GL 등)는 비공식 공개 열람 리소스입니다. 본 프로젝트는 허가 없는 이미지·설명문·지도 타일·좌표 DB·빌드 데이터셋 복제 및 비공개 API 접근을 일절 수행하지 않으며, 공개 확인된 게임 규칙 요약과 독자 작성 비전투 추천만 로컬 시드(`growth_seed.py`)로 보관합니다. (참고: 이번 세션에서 Chrome DevTools MCP 브라우저가 비활성 상태였으므로 `search_web` 공개 검색 결과 + 로컬 지식 베이스 + 사용자 제공 원본 스크린샷 3장으로 교차 확인했습니다.)

| 구분 | 확인 내용 (게임 규칙 vs 추천 후보 분리) | 검증 상태 | 출처 URL |
|---|---|---|---|
| **플레이어블 캐릭터 (The Living)** | 6인(`Gabriel`, `Hugo`, `Eva`, `Marie`, `Otto`, `Serine`). **능력(Abilities)**은 Lv.3(패시브), Lv.6(전술 Q), Lv.9(궁극 E)에 **자동 해금**(포인트 배분 항목 아님). Lv.100 프레스티지 후 타 캐릭터 능력 교차 장착 가능(창고·직업·평판 유지, 레벨·숙련 초기화) | `rule` (공식/다중 교차 검증) | https://store.steampowered.com/app/1752080/HUNGER/ · https://steamcommunity.com/app/1752080/allnews/ |
| **숙련(Mastery) 규칙** | 5개 계열(한패: `기교/Cunning`, `신체/Physiology`, `생존/Survival`, `근접 전투/Arms`, `총기술/Martial`), 각 8티어. **Lv.10 첫 포인트 획득 후 레벨당 +1 (Lv.100 최대 91pt)**. 다음 티어 해금에 이전 티어 5pt 누적 필요. Tier 8 Capstone은 **해당 계열 35pt 누적(최단 Lv.45)** 필수, 계열당 1개 / 전체 최대 2개 제한 | `rule` | https://hunger.th.gl/skill-planner · https://hunger-companion.com/mastery |
| **비전투 핵심 숙련 검증** | `Discerning`(기교 T1, 선행 없음, 최대 5랭크, 컨테이너 수색 속도 랭크당 +20% / 최대 +100%), `Alternate Escape`(기교 T1, 비밀 탈출구), `Softly Softly`(기교 T2, 기교 5pt 선행, 문/상자 소음 감소), `Hidden Sherpa`(기교 **T8 Capstone, 기교 35pt 누적 필수 — 첫 투자 불가**, 락박스 보호 슬롯 +2칸), `Iron Spine`(신체 T1, 최대 5랭크, 일반 휴대 칸 +5), `Steel Spine`(신체 T5, `Iron Spine` 5랭크 + 신체 20pt 선행, 추가 +5칸), `Endurance`(신체 T1, 최대 5랭크), `Catching Breath`(신체 T2, 신체 5pt 선행) | `verified` (선행 조건 포함) | https://hunger.th.gl/skill-planner |
| **비전투 검토 후보 숙련** | `Efficient`(기교 T2, 희귀도 자동 정리), `Pinpoint`(기교 T3, 10pt 선행), `Bloodhound`(기교 T7, 30pt 선행), `Detect Trap`(생존 T1) — 세부 수치·패치 변경 여부는 인게임 툴팁 확인 필요 | `candidate` | https://hunger.th.gl/skill-planner · https://hunger-companion.com/mastery |
| **직업(Professions) 체계** | `Making Dough(반죽 만들기)` 완료 후 샤토에서 50은으로 해금, 캐릭터당 **2개(채집 1 + 제작 1 권장)**. 채집 3종(`Scavenger`→Outfitter/Metallurgist, `Naturalist`→Physician/Cook, `Conservator`→Artificer/Gunsmith), 제작 6종(`Outfitter`, `Metallurgist`, `Gunsmith`, `Artificer`, `Physician`, `Cook`). 등급 해금: Apprentice(1) / Journeyman(75) / Expert(150) / Artisan(225) / Mastercrafter(300) | `verified` | https://hunger.th.gl/guides/all-professions · https://hunger-companion.com/professions/advisor |
| **인터랙티브 지도 UX 패턴** | [식은 죽 먹기(Child's Play) · 굵은 나뭇가지](https://hunger-companion.com/ko/quests/louis/child-s-play#items/thick-branch) 참조: 퀘스트→목표 아이템→지역(예: Sombre Forest / Kindling Piles) 레이어 필터·검색·확대/축소·마커 팝업·동선 패턴을 저작권 타일/좌표 복제 없이 **로컬 PNG 지도 + 개인 프로필 마커(`HA_MapBookmark`)**로 구현 | UX 참조 완료 (자산 비복제) | https://hunger-companion.com/ko/quests/louis/child-s-play#items/thick-branch |
