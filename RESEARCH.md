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

### 기존 엔진(v0.5.3) vs 실험용 OpenCV 엔진(v0.6.0-exp) 실측 비교

동일한 로컬 실제 스크린샷(FHD 6장 + 축소 실게임 2장 `1024×531`, `1024×567`) 및 합성 QHD(`2560×1440`, `107 px` 슬롯) 기준 (`vision_v2/benchmark.py`, Python 3.13.17 Windows):

| 측정 항목 | 기존 엔진 (v0.5.3 · stdlib) | 실험용 엔진 (v0.6.0-exp · OpenCV+NumPy) | 판정 / 적용 우선순위 |
|---|---|---|---|
| FHD 슬롯 검출 (창고+가방 486칸) | **486/486 (100.0%)** | **486/486 (100.0%)** + 장비·공구 벨트 추가 검출 | 동등 이상 |
| 비-FHD·단독 소지품·QHD 슬롯 (168칸) | 0/168 (0.0%) | **168/168 (100.0%)** | **v2 압도적 우위 (우선 적용 후보)** |
| 툴팁 검출 성공률 (6건: FHD 3 + 비-FHD/QHD 3) | 3/6 (50.0%, FHD만) | **6/6 (100.0%)** | **v2 우위 (해상도·배경 독립성 확보)** |
| 교차 화면 식별 정확도 (정상 34칸) | 100.0% (34/34) | 100.0% (34/34) | 동등 |
| **배지(`!`/수량/내구도)+호버 광원 변형 식별 (34칸)** | 11.8% (4/34) | **100.0% (34/34)** (+88.2%p) | **v2 압도적 우위 (최우선 적용)** |
| 오인식률 (미학습 음성 44칸) | 0.0% (0/44) | 0.0% (0/44) | 안전 기준 충족 |
| 툴팁 검출 처리시간 (평균 / P95) | 154.2 ms / 452.4 ms (WinRT OCR 포함) | **49.6 ms / 101.9 ms** (검출 단독) | 호버 실시간성 충분 |
| 전체 화면 그리드 분석 (평균 / P95 / CPU) | **56.1 ms / 78.9 ms / 45.1 ms** | 270.9 ms / 328.3 ms / 226.6 ms | v2 최적화 후 전체 스캔 적용 |
| 아이콘 매칭 시간 (40종 기준, 평균 / P95) | **0.29 ms** | 21.7 ms / 28.4 ms | 75바이트 1차 필터 + v2 2차 검증 결합 권장 |
| 프로세스 RAM (Working Set) | **23.7 MB** | 95.6 MB (+71.9 MB) | 경량 범위 내 |
| 설치/배포 용량 (추가 의존성) | **0 MB** | 휠 60.4 MB / 설치 156.7 MB (`cv2` 125.8 + `numpy` 30.9 MB) | 선택형 `.venv` 유지, PaddleOCR은 미번들 |

**단계적 적용 결론**: 실질적 개선이 검증된 ① **배지 마스킹 템플릿 매칭 + 75바이트 1차 필터 하이브리드**, ② **상대 대비 기반 툴팁·기준점(`TM_CCOEFF_NORMED`) 및 다해상도 피치 추정**부터 본선 통합을 추진하고, 전체 그리드 스캔은 벡터화 최적화를 거친 뒤 v0.6.0 본선에 단계 적용합니다.
