# 개발 로드맵

[현재 실행 방법](README.md) · [검증 기록](TEST_RESULTS.txt) · [초기 설계와 장기 계획](docs/ROADMAP_AND_SYNC.md)

## v0.2.0 · 기존 기반

- [x] SQLite 재고·개인 보호·목표·제작법, 한글패치 Compact v1 읽기와 변경 감시
- [x] 퀘스트 추적·완료, 미확인 수량과 부족량 구분, 획득처 입력과 독립 확률 계산

## v0.3.0 · 구현 및 로컬 검증

- [x] 파일 입력 기반 한글·영문 툴팁 OCR, 현재 이름·ID 대조, 중복·과거 번역 후보 확인
- [x] F8 지정 영역 1회 인식 코드, 중지·최소화·닫기 시 취소. 캡처 호출은 모의 입력으로 검사
- [x] 창고·가방 총량 행의 선택적 자동 반영, 수동 보정, 트랜잭션과 변경 이력·되돌리기
- [x] 한 스택 한 칸 기준 교체 비교, 품목별 수색 기대가치
- [x] 상인별 관측 단가, 출격 손익, 수동 직업 레벨·제작법 연결
- [x] 사용자 PNG 지도·개인 북마크, 반출 가정 부족 품목별 직선거리 경로
- [x] v0.2 DB 보존, Windows 합성 이미지와 Tk 검증, Companion 로그인 화면 및 내보내기 조사

## v0.4.0 · 저장된 게임 화면과 임시 DB 검증

- [x] 한글 툴팁의 이름·묶음 수 인식, 용량 제외, 상점 툴팁과 단일 행 자동 반영 차단
- [x] 창고·일반 가방의 80 px 슬롯과 수량 표식 구분, 10열 창고 스크롤 중복 제거와 가림 보류
- [x] 그림별 검토, 확인한 ID의 전체 수량만 반영·취소, 선택적 로컬 아이콘 기억
- [x] 한글패치 퀘스트 제목 후보와 기존 태그 연결, 일지 PNG 필터, 공개 퀘스트 목록 링크
- [x] 빈 DB의 두 ZIP 등록, 로컬 지도 선택, 선택이 없을 때 빈 HUD 노출 방지

## v0.4.1 · 아이콘 자동 연결과 일괄 검토

- [x] 한 번의 툴팁 인식에서 강조 칸의 특징과 고유 ID를 연결하고 다음 슬롯 분석에 후보로 표시
- [x] 이미지 묶음 처리와 취소, 자동 기억 지우기, 직접 확인한 ID 우선 적용
- [x] 수량이 있는 후보 일괄 선택, 모호한 ID 보류, 페이지별 변경 검토와 전체 취소

## v0.5.0 · 마우스 인식과 현재 칸 표시

- [x] 선택한 활성 창과 표시된 포인터가 있을 때만 커서 주변 인식. 정지 대기·최대 1회 재시도·늦은 결과 폐기
- [x] 마우스 인식 전용 OCR 프로세스 재사용, F6·관리창 최소화·창 이탈 시 캡처와 OCR 중지
- [x] 제목과 강조 칸의 특징 자동 연결, 슬롯 분석 창으로 돌아오면 후보 갱신, 수동 입력 보존
- [x] 저장된 재고·퀘스트·개인 목표·보호·개당 기준가에 따른 색상 테두리와 설명 카드
- [x] 첨부한 툴팁 3장과 창고 2장 대조. Windows 테스트 창에서 클릭 통과와 완전 숨김 검증

## v0.5.1 · 툴팁 재시도와 가방 표시

- [x] 커서 옆에 있는 패널과 네 변 확인, 재시도 범위 확대, 같은 제목의 두 확대율 대조와 단계별 안내
- [x] 가방 칸을 함께 읽는 옵션과 저장 수량 구분, 그림이 불확실할 때 이름만 조회
- [x] 첨부 화면에서 가방 18칸 중 1칸 사용, 별도 기호 17, 숫자 7·8 판독. 합성 화면에서 기본 앰풀 및 왼쪽 위 툴팁 검증

## v0.5.2 · OCR 안정화, 10초 유지와 단독 소지품·무기 칸 대응

- [x] 마우스 인식 카드·테두리 유지 시간 10초 연장(이탈·비활성화 시 즉시 숨김, 유지 중 추가 캡처 없음)
- [x] 툴팁 상단 선 밝은 끊김(최대 3 px) 보강, 인접 행 중복 패널 오인 제거, 제목 영역 분리 복사로 3배 OCR 배지 테두리 노이즈 제거
- [x] 마우스 인식에서 툴팁 묶음 배지(`×N`) 및 기준가 합계 표시(읽기 전용), 공구 벨트·보관 무기 164 × 80 px 넓은 무기 칸 조회 지원
- [x] 단독 소지품 화면 왼쪽 상단 12열 가방(`아이템`) 인식 지원 및 워커 내 가방 헤더 사전 판별
- [x] `앰플→앰풀` 표기 추정 일반화(조회 전용), 실패 시 OCR 판독 문자열 표시, 사용자 선택 기반 메타데이터 진단 JSON 저장

## v0.5.3 · 단독 소지품·필드 상자 보강 및 정지 커서 변경 감지

- [x] 반투명 3D 배경 위 가방 슬롯·3×3 헤더·좁은 필드 상자 툴팁 상대 대비 검출 보강
- [x] 10초 유지 중 단일 슬롯 경량 확인(`SlotProbe`, OCR 없음)으로 실제 아이템 변경 시 즉시 숨김·재인식

## v0.6.0-exp · OpenCV 기반 실험용 비전 엔진 및 벤치마크

- [x] 5개 오픈소스/기술 스택(Hunger Field Guide, RatScanner, RatEye, OpenCV, PaddleOCR) 공개 아키텍처 벤치마킹
- [x] 기존 엔진과 분리된 `vision_v2/` 구축: 자동 피치·크기 추정, UI 기준점·영역 분류, 상대 대비 툴팁 검출, 배지 마스킹 템플릿 매칭, 75바이트 DB 호환, Windows OCR 우선 + 선택적 PaddleOCR/RapidOCR 보조 어댑터
- [x] 기존 v0.5.3 vs v0.6.0-exp 실측 성능 비교(툴팁/슬롯 검출률, 교차·변형 식별 정확도, 오인식률, 평균/P95 시간, CPU/RAM, 용량)

## v0.5.4 + v0.6.0 · 랜드마크 복원, 하이브리드 매칭 본선 통합 및 읽기 전용 진단

- [x] 원본 단독 소지품(`1912×1023`, 12+6=18) 및 필드 상자(`1919×1079`, 10+8=18) 회귀 오류 해결: `아이템` 3×3 랜드마크 기준 격자 복원, 툴팁 가림(`occluded`) 보존(빈칸·0개 처리 금지), 영역 오분류 제거
- [x] 10초 툴팁 유지 보완: `SlotProbe`에 우하단 수량 영역 16-bin 잉크 지문(`QtySig`) 추가해 동일 아이콘 수량 변경 및 다른 아이템 교체 즉시 감지(비활성 시 캡처·OCR 전면 중단)
- [x] 독립 정답셋 기반 벤치마크(`vision_v2/benchmark.py`) 재작성: 실사 8장·합성 QHD/배지 변형 분리 보고, 검출 실패 분모 포함, E2E 시간·정확도·가림·수량·CPU·RAM 실측
- [x] v0.6.0 본선 통합(읽기 전용): 기존 엔진(v0.5.4) / OpenCV 엔진(v0.6.0) 선택 UI, 2단계 하이브리드 매칭(평균 0.39 ms/슬롯), 레이아웃·슬롯 캐싱(FHD 최초 평균 182.5 ms / 변경 1칸 43.4 ms), `AsyncScreenAnalyzer`(GUI 스레드 분리 + 오래된 결과 폐기)
- [x] 읽기 전용 전체 슬롯 진단 모드(`diag_ui.py`): 저장 이미지/독립 관리창에서 화면 유형·영역·슬롯별 아이템명·미인식/불확실/가림·신뢰도·처리시간 확인(재고 DB 무변경)
- [x] v0.6.1 실시간 호버(`path=None`) OpenCV 연결: 추가 캡처 없는 메모리 패치/폴백 프레임 스트리밍, 중복 방지·충돌 보류 OpenCV 템플릿 자동 학습, 진단 JSON 확장(엔진·시간·신뢰도·학습 사유·가방 슬롯 수·화면 유형) 및 타임스탬프 저장·`diagnostic/` `.gitignore` 추가

## v0.7.0 · 다중 캐릭터 프로필, 퀘스트 최우선 추천, 일지·추적기 OCR, 성장 가이드 및 인터랙티브 지도

- [x] 다중 캐릭터 프로필(생성·즉시 전환·동일 캐릭터 다중 등록·프로필별 재고/퀘스트/빌드 격리·계정 공용 보관함 확인 합산) 및 안전한 SQLite 버전 이관(사전 백업·무결성 검사·트랜잭션·롤백 복구·기존 기록 1회 보존)
- [x] 프로필 전환 시 대기 중 OCR/캐시 즉시 무효화 및 복합 인덱스(7종)·배치 캐시 기반 쿼리 계획/성능 벤치마크(`benchmark_db.py`)
- [x] 퀘스트 부족분 시세 최우선 공통 추천 엔진(`recommendation.py`): 참고 후보(`reference_candidate`) 분리, 초록 `Q!` / 빨강 `Q?` / 확보·제출 대기 / 개인 목표(0이어도 퀘스트 유지) / 파랑 고가 / 회색 일반, 다중 퀘스트 합산, 가방 가득 참 시 퀘스트 우선 최소 손실 교체 판단
- [x] 일지(`일지`) 및 필드 우측 추적기(`우측 추적기`) 1회 읽기 OCR(`quest_ocr.py`): 상대 영역·앵커·자모/의뢰인/목표 교차 검증·취소선 구분·중복 병합·수동확정/완료/충돌 보호·변경 전후 검토 및 되돌리기
- [x] 캐릭터별·빌드별 비전투 성장 가이드(`growth.py`, `growth_ui.py`): 편집 가능 빌드·색상 분리·선행 조건/Capstone/포인트 0 검증·숙련 개요 화면 판별(노드 미추정)·능력/경험치/직업 규칙·출처/권한 메타데이터
- [x] 인터랙티브 로컬 파밍 지도(`farming_map.py`): 휠 확대/축소·드래그 이동·층/6종 레이어 필터·퀘스트/아이템 집중 보기·호버 툴팁·부족분 `Q!` 강조·동선·핀 JSON 입출력

## v0.7.0 · 호버 수정 1

- [x] 표시 테두리와 검사 픽셀 분리, 일시적인 캡처 실패·밝기 변화 처리, 2회 연속 변화 확인 후 재인식 및 진단 횟수 기록
- [x] 정지 커서에서 10초 만료, 칸 이탈·창 비활성 즉시 숨김, 저장 화면과 합성 테두리 조합 회귀 검사
- [ ] 실게임에서 색상별 정지 표시와 루팅·수량 변경·스크롤 후 갱신을 확인하고 QHD 및 DPI 배율별로 점검

## v0.7.1 · 안정화, 프로필 완전 격리, 활성 창 1회 읽기 및 확인된 노드 성장 오버레이

- [x] 완료·수동 확정 퀘스트 및 하위 목표 OCR 덮어쓰기 차단, 단일 트랜잭션 적용·롤백, 동시 수정 스냅샷 검증, 충돌 해제(재읽기 + 플래너 UI 교정), 레거시 `quest_state` 되돌리기 정리
- [x] 개인 빌드 소유권 강제 및 독립 복제, `HA_InventoryChange`·`HA_raids`·`HA_professions`·`HA_recipe_jobs` 프로필 격리(Migration v4, 다중 프로필 기존 기록 `profile_id=0` 보존), 제작법 `HA_ProfilePreference` 전환
- [x] 이미 이관된 DB의 `HA_QuestObjective` 멱등 백필(136건) 및 정규 `item_id` 기반 한글 카탈로그 태그 변경 1:1 승계
- [x] 활성 게임 창 1회 일지/우측 추적기 읽기(메모리 캡처·비활성/전환 즉시 중단), 확인된 숙련 노드 전용 클릭 통과·완전 숨김 오버레이(`growth_overlay.py`, 개요 화면 미표시), 지도 직선거리 안내 문구 보완 및 WAL 온라인 백업 복제
- [ ] 실게임 활성 창 일지/우측 추적기 1회 읽기 및 숙련 세부 노드 툴팁 오버레이 실제 화면 검증

## v0.7.2 · 범용 코어(`core/`) 분리, Icon-First 호버 및 모던 로컬 웹 UI 리뉴얼

- [x] **1단계 · 범용 함수 집합(`core/`) & 선언적 게임 프로필(`games/hunger/game_spec.json`) 분리**: 창 매칭, 캡처/가방 크롭 비율, 슬롯 피치·넓은 칸, 강조색 BGR, 아이콘 배지 마스크, 3×3 모자이크 랜드마크, 수량 지문 영역, 통화 포맷, 퀘스트 태그 문법을 `GameSpec`으로 이관하고 `hover_target.py`·`hover.py`·`recommendation.py`·`vision_v2/`·`app.py` 연결 완료 (`test_core_game_spec.py`에서 타 게임 목 프로필 재사용 및 픽셀 단위 동등성 검증)
- [x] **2단계 · `Icon-First` OpenCV 호버 엔진 전환 및 로컬 API 노출**: `core/icon_first.py` 정책 게이트와 `vision_v2/hover_bridge.py` 연결 완료(고유 학습 아이콘은 OCR 생략·`Recipes`/`LoreItems` 시각 중복 카테고리 및 충돌/넓은 칸은 자동 OCR 폴백), 무의존 `127.0.0.1:4173` 로컬 REST API(`core/api_service.py`, `local_api.py`) 구현 및 `test_step2_icon_first_and_api.py` 통과
- [x] **3단계 · 모던 로컬 웹 UI 신설 (`web_ui/`, `START_WEB.bat`, 무의존 로컬 번들 전용)**: 외부 CDN·npm 의존성 0개(CSP `default-src 'self'`·인라인 MIT SVG 아이콘)로 듀얼 모니터용 7탭 다크 택티컬 대시보드(대시보드·창고/루팅·퀘스트·무기/방어구 DB·성장 가이드·표본 수집·프로필/시스템)와 슬라이드 상세 드로어·인라인 수량 스테퍼 구현 (게임 모니터 오버레이는 초경량 Win32/Tk 클릭통과 유지)
- [x] **4단계 준비 · 실게임 표본 수집기 방식 A & B 구축 (`core/sample_collector.py`, `sample_collector.py`)**: 방식 A(`F10` 등 원키 1회 캡처·게임 창 한정·DPI/커서 상대좌표/진단 JSON 자동 저장)와 방식 B(스팀 `F12`/Windows 스크린샷 폴더 자동 감시·SHA-256 중복 제거·캡처 API 0%) 동시 구현 및 웹 UI 통합 (`samples/` `.gitignore` 제외, `test_sample_collector.py` 통과)

## v0.7.3 · 실게임 애니메이션 깜빡임 제거, 65장 표본 OCR 100% 개선 및 한글패치 907/907 매핑

- [x] 실게임 녹화(156프레임) 기반 호버 애니메이션 깜빡임 해결: Gray/Green NCC 결합 프로브(`_probe_icon_same`)로 빨간 깜빡임 0/132 · 보라 스윕 0/155 끊김 달성 (서로 다른 창고 아이콘 2,211쌍 오탐 0건)
- [x] 실게임 65장 표본 회귀 감사 및 툴팁 OCR 41/41(100.0%, 정확 일치 40건 + 1자모 추정 1건) 달성: 붉은 제목 제작법, 좌측 `bg12` 완화, 60px 분리 아티팩트 차단, 패딩 2×/3× 재시도, 1글자 3-타일링(`면`), 양피지 고속 C++ SIMD 필터링, PowerShell 32KB 명령줄 압축
- [x] 한글패치 제로폭 공백(`\u200b`)·후행 공백 11종 거짓 충돌 전면 해소(907/907 매핑, 보류 0건), `Tutorial_` 더미 배제(`대구경 탄약`), 제작법 `•` 정규화, 재시도 한정 1자모 조회 전용 추정, 숙련 실게임명(`무쇠 척추`)·표본 수집기 JPEG 해상도/64비트 ctypes/웹 UI 자동 갱신 보강
- [ ] 실게임 재실행 후 호버 깜빡임 해결·한글패치 재가져오기(11종 반영)·QHD/DPI 배율 최종 확인

## v0.7.4 · 미래 퀘스트 통합 계산 및 창고 여유 칸 기반 정리/처분 추천 계산기

- [x] `recommendation.py`에 미수락 메인 퀘스트(`reference_candidate`) 예정 수량·합산 부족량·초과량 계산 추가(진행 중 `Q!`와 엄격 분리, 호버 카드·관리창·API·웹 UI 동시 표시)
- [x] `stash_planner.py` 신설: 프로필별 총 칸수·화면 사용 칸(선택)·목표 여유 칸 기준 안전 정리/처분 추천(진행/미래 퀘스트·잠금·열쇠/지도·미등록 제작법 보호, 실제 1칸 이상 확보 가능한 부분·전체 스택 최저 기준가 순 계산, 읽기 전용)
- [x] Tkinter `ValuationWindow` **창고 정리 · 칸수 계산** 탭, REST API(`/api/stash/cleanup`, `/api/stash/config`) 및 다크 웹 UI 인라인 계산기 통합 (`test_stash_planner.py` 5건 통과)

## v0.7.5 + v0.8.0 · 자동 퀘스트 동기화, 실시간 전체 슬롯 색상 오버레이 및 고신뢰 창고·가방 재고 동기화

- [x] 실게임 호버 피드백 3건 해결: 어두운/넓은 무기 칸(`되`) 내부 프로브 분리 및 저대비 빨간 깜빡임 허용, 재시도 한정 종성 탈락 OCR 교정(`곤봉`→`'고보'`, 조회 전용), 의미별 색상 코딩 호버 카드 및 미래 퀘스트 주황/금색(`#FBBF24`) 구분
- [x] v0.7.5 자동 퀘스트 동기화(`quest_auto_sync.py`, `F9` 원키·선택적 활성 창 자동 추적, 워커 OCR/메인 SQLite 분리, 완료·수동 확정 보호, 되돌리기) 및 실시간 전체 슬롯 우선순위 색상 테두리 오버레이(`full_slot_overlay.py`, `recommendation.evaluate_item()` 공통 엔진 연결, 단일 클릭 통과 캔버스, 프레임 변화 시에만 재분석, `F6`/`Esc`/비활성 즉시 숨김)
- [x] v0.8.0 고신뢰 창고·가방 재고 동기화(`auto_stock_sync.py`, `valuation_ui.py`, `local_api.py`, `web_ui/`): 신뢰도 `≥ 0.86` 다중 스택 합산, 스크롤 2줄 이상 겹침 중복 제거(모호 시 보류), 가림/미인식 기존 재고 보존(0 덮어쓰기 금지), 원자적 반영 및 `HA_InventoryChange` 1클릭 되돌리기 (`test_v080_overlay_and_sync.py` 15건 포함 244/244 통과)

## v0.8.1 · 로컬 회전 로그, F9/우측 추적기 수정, 데스크톱↔웹 실시간 자동 동기화 및 비동기 창고 스캔

- [x] 경량 프로세스별 로컬 회전 로그(`core/app_log.py`: `desktop.log`, `web_api.log`) 및 `sys`/`threading`/Tk 미처리 예외 훅 추가
- [x] `F9`/우측 추적기 `is_already_cropped` 크래시 수정, 일지 카드 의뢰인+한글 제목 분리(5/5 확정), `F9` 대기열·클릭 통과 토스트 피드백(`OverlayToastWindow`) 추가
- [x] `PRAGMA data_version` 기반 데스크톱(`START.bat`)↔웹(`START_WEB.bat`) 실시간 SQLite 자동 동기화 및 웹 UI 3초 경량 변경 감지
- [x] `ValuationWindow` `활성 창 페이지 추가`/`PNG 파일 분석` 백그라운드 워커 비동기화(UI 멈춤 제거) 및 듀얼 모니터 즉시 캡처/단일 모니터 3초 카운트다운 지원

## v0.8.2 · FPS/CPU 병목 해결, 미래 퀘스트 50% 반투명화, 다중 퀘스트 고속화 및 `]` 인게임 지도 퀘스트 핀 오버레이

- [x] 모든 오버레이 `WDA_EXCLUDEFROMCAPTURE (0x11)` + 순수 `SRCCOPY` BitBlt로 자가 캡처 무한 루프·오버레이 꺼짐 제거(정지 화면 OpenCV 0ms), 웜 캐시 분석 169.7ms → 12.9ms(13.2배 단축), `read_qty=False`·지연 리로드·호버 OCR 중 일시 대기·열린 툴팁 겹침 슬롯 제외
- [x] 미래 퀘스트 전용 50% 반투명 클릭 통과 레이어(`FUTURE_LAYER_ALPHA = 128`, `LWA_COLORKEY | LWA_ALPHA`) 분리
- [x] 단일 상주 배치 OCR(`_QuestOcrBatch`, `F9` 15~18초 → 1.5~1.8초 8~12배 단축), 카탈로그 퀘스트 한글 연결 36/65 → 64/65(98.5%), `[탐험]` 비품목 퀘스트 자동 동기화 및 `|`·한자 노이즈 제거
- [x] `]` 키 인게임 지도 정사각형 양피지 테두리·지역명 감지(`detect_ingame_map_rect`), 진행 중+현재 원정 지도 퀘스트 핀 표시 및 핀 호버 상세 공략·실시간 보유/부족량 카드 오버레이(`quest_map_guide.py`, `map_overlay.py`, 256/256 통과)

## v0.8.3 · 스토리 퀘스트 체인·선행 DAG DB화(v5), 완료 탭 판별, 지도 핀 정밀 보정 및 미래 테두리 70%

- [x] SQLite Migration v5(`HA_QuestChain` 48종 · `HA_QuestPrerequisite` 47간선 · `HA_V_QuestChainProgress`) 및 `quest_chain_seed.py` 구축, 카탈로그 한글 연결 65/65(100%) 완성
- [x] 후행 퀘스트 기준 지나간 선행 퀘스트 자동 제외(`recommendation.py`, `quest_map_guide.py`, `core/api_service.py`) 및 `F9` 선행 자동 완료(1클릭 되돌리기) + 일지 `[!]`/`[✓]` 완료 탭 자동 판별
- [x] 3개 원정 지도 퀘스트 핀 정밀 보정(`물 떠보기·분위기를 살피다` 3개 샘·납골당·구덩이·전체 스토리 퀘스트), 개인 북마크 좌표 오버라이드, `detect_ingame_map_rect` 테두리 42% 점유율 트리밍 및 지도 표시 중 호버 일시 정지
- [x] 미래 퀘스트 전용 레이어 불투명도 50% → 70%(`FUTURE_LAYER_ALPHA = 179`) 상향 (전체 260/260 통과)

## v0.9.0 · 게이머 중심 UX/UI 전면 개편 및 단일 실행 통합 (Agile Sprints 1–3)

- [x] **Sprint 1 · 단일 실행 통합 & 다크 미니 컨트롤 바**: `START.bat` 1회 실행으로 오버레이 엔진 + 내장 `127.0.0.1:4173` 웹 서버(`companion_runtime.py`) + `--app` 창 동시 기동·종료, 기존 1160×780 관리창 기본 숨김(`⚙ 고급` 호출) 및 1줄 다크 미니 바(`mini_bar.py`) 신설
- [x] **Sprint 2 · 게임 루프 4탭 UX · 출격 브리핑 · 1클릭 지도 핀 보정**: 7탭 → 4탭(`출격 브리핑`·`창고 & 루팅`·`퀘스트 & 지도`·`캐릭터 & 성장`) + `⚙ 설정·고급` 서랍 격리, `raid_briefing.py`(추천 맵·열쇠 보유 확인·부족 품목), 웹 인터랙티브 지도 1클릭 핀 좌표 보정(`/api/maps/pin-override`) 및 실시간 오버레이 불투명도/컴팩트 설정 API(`/api/settings/overlay`)
- [x] **Sprint 3 · 0.8초 Verdict 호버 HUD · 가방 꽉 참 교체 추천 · 지도 핀 겹침 분산**: 컴팩트 Verdict 호버 카드(`hover_border.py`), 가방 가득 참(`18/18`) 안전한 교체 1줄 추천(`loot_hint.py` + `hover.py`), `]` 인게임 지도 동일 건물 핀 방사형 자동 분산(`map_overlay.py`, 전체 264/264 통과)

## v1.0.0 · 무기 보관함 인식, `[` 캐릭터 성장 스캔·숙련 순위 오버레이 및 Sprint 4 완료

- [x] **무기 보관함(`weapon_locker`) 전면 지원**: 5×6 넓은 2:1 무기 슬롯(`164×80px`) 고속 검출, 탄약 표기 마스킹(`qty=1`), `72×36` 마스킹 NCC 무기 템플릿 자동 학습(`vision_v2.wide_templates.v1`), 전체 슬롯 색상 테두리 및 일반+무기 보관함 다중 탭 창고 동기화
- [x] **`[` 키 캐릭터 성장 스캔 & 숙련(해골) 카테고리·하위 스킬 순위 오버레이**: WinRT OCR 바운딩 박스 기반 `능력`/`직업` 1회 스캔 저장, 이미 투자/빌드 외 투자 스킬까지 반영한 동적 비전투 계열(`기교`·`신체`·`생존`) `①②③` 배지 + 카테고리별 하위 스킬 투자 순서 오버레이(`growth_scan_overlay.py`, 전투 계열 제외, `WDA_EXCLUDEFROMCAPTURE` + 클릭 통과 + 0% 유휴 CPU)
- [x] **Sprint 4 경제·UX 완성**: `HA_quotes` 최고 매입 상인/단가 및 `동/칸` 공통 추천·창고 정리 통합, `HA_professions`/`HA_recipe_jobs` 기반 선택 직업 제작 재료 감지 및 옵트인 자동 보호 토글, 웹 `캐릭터 & 성장` 숙련 순위·직업 관리, `출격 브리핑` 최초 실행 3단계 온보딩 가이드
- [x] **v1.0.1 프레임리스 다크 미니 바 & 클릭리스 6방향 라디얼 휠**: Windows 흰색 타이틀바 제거(`mini_bar.py` 자유 드래그·위치 저장·컴팩트 알약 접기·항상 위 고정), 공식 `RegisterHotKey` 기반 포커스 미탈취·클릭 통과 6방향 홀드-앤-릴리즈 라디얼 휠(`radial_menu.py`, 기본 `\` 키 · 웹 설정 실시간 변경 · 실게임 동작 확인 완료)
- [x] **v1.0.2 무기 보관함 실시간 호버 학습 수정, `[` 키 4탭 통합 동기화(능력·숙련·경험치·2직업) 및 캐릭터/직업별 비전투 능력 추천**: `hover_ocr.py` `164×80` 패치 스트리밍 수정(실제 스팀 `리온`·`볼랑` 호버→학습→매칭/동기화 E2E 통과), 공식 한글패치 9개 직업명(`수집가`·`박물학자`·`복식 제작자`·`장인`·`야금술사` 등) 2슬롯 동기화, `경험치` 탭(레벨/XP/프레스티지) `[` 통합 동기화, 캐릭터 6인·직업별 비전투 능력/프레스티지 교차 추천, 숙련 세부 계열 잔여 포인트·우하단 비가림 카드, Migration v6 카탈로그 한글화 및 웹 `캐릭터 & 성장` UI 확장 (`281/281` 통과)
- [x] **v1.0.3 HUNGER 무충돌 키맵 정리, 마우스 측면 버튼 라디얼 휠 & 우측 하단 반투명 단축키 안내 HUD**: 게임 기본 `F9`(퀘스트 추적기)·`F10`(HUD 전환) 해방(`F5` 퀘스트 동기화 · `F3` 표본 수집기), 훅 없는 HUNGER 활성 한정 `마우스 뒤로가기(MB4)`·`앞으로가기(MB5)` 라디얼 휠 트리거(`RadialMouseTriggerWatcher`), 우측 하단 클릭 통과·캡처 제외·투명도 조절(`20%~95%`) 단축키 안내 HUD(`hotkey_hud.py`) 및 미니 바 `⌨` 토글·웹 설정 연동 (`284/284` 통과)

## v1.1.0 · 타 게임 범용 프레임워크 기반, 귀환 정산 UX & 원클릭 EXE 런처 (2026-12-17)

- [x] **공유 프레임·레이아웃 캐시 버스 (`core/frame_broker.py`, `full_slot_overlay.py`)**: 호버·전체 슬롯·자동 재고 동기화가 1회 캡처와 레이아웃 결과를 공유하는 `SharedFrameBroker`(TTL 프레임 캐시·지문 레이아웃 캐시·호버 우선권·교체형 `CaptureBackend` 프로토콜) 구축
- [x] **다중 게임 팩 계약(`GamePack`) & 환경 자가진단 (`core/game_pack.py`, `core/paths.py`, `games/_template/game_spec.json`)**: 타 게임 플러그인 자동 탐색(`discover_game_packs`)·표준 템플릿 팩 신설, 런타임/OpenCV/DB/템플릿/게임 팩 1초 자가진단(`/api/preflight`, `/api/games`) 및 웹 `⚙ 설정` 통합
- [x] **귀환 정산(Post-Raid Triage) 엔진 & 1클릭 창고 반출 (`core/triage.py`, `/api/triage`, `/api/triage/deposit`, `web_ui/app.js`)**: 가방 품목을 `제출 가능 / 창고 보관 / 안전 판매(+예상 수익) / 확인 필요` 4버킷으로 자동 분류하고 `HA_InventoryChange` 되돌리기 이력과 함께 1클릭 창고 일괄 반출 지원
- [x] **원클릭 `.exe` 런처 & PyInstaller 빌드 파이프라인 (`launcher.py`, `build_tools/build_exe.py`)**: Per-Monitor DPI Awareness v2, Windows 단일 인스턴스 뮤텍스(중복 실행 시 기존 웹 창 활성화), `_MEIPASS` 리소스 해석, `--windowed` 무콘솔 `PlayAssistant.exe` 원커맨드 빌드 스크립트(`test_v110_framework_triage_and_packaging.py` 통과)

## v1.2.0 · OpenCV/OCR 인식 엔진 2차 고도화, 맥락형 단축키 HUD & 1클릭 오인식 교정 (2026-12-17)

- [x] **네이티브 Python WinRT OCR 어댑터 (`core/native_ocr.py`, `vision_v2/ocr_adapter.py`, `vision_v2/hover_bridge.py`)**: PowerShell 파이프·디스크 임시 파일 없이 인메모리 BGRA `SoftwareBitmap`으로 즉시 인식(미설치 환경은 기존 PowerShell 워커 자동 폴백, `Preflight` 가속 상태 표시)
- [x] **조명/HDR/감마 내성 3중 결합 매칭 (`core/matching_math.py`, `vision_v2/matcher.py`)**: 기존 SQLite 템플릿 호환 100% 유지 + `BGR + 백분위 클램핑 Luma 에지 + 노출 불변 반대색도` 단일 BLAS 벡터 결합으로 어두운 던전·HDR 하이라이트·재질 구분력 강화
- [x] **1클릭 아이콘 오인식 교정 루프 (`core/icon_override.py`, `/api/vision/templates`, `/api/vision/forget`, `/api/vision/reassign`, `web_ui/app.js`)**: 웹 아이템 상세 서랍에서 특정 품목 템플릿 초기화(재학습) 및 다른 아이템 ID로의 1클릭 이전 지원
- [x] **고속 캡처 백엔드(`core/capture_backends.py`) · `HoverBar` 공유 프레임 브로커 통합 · 맥락형 단축키 HUD(`core/hud_context.py`, `hotkey_hud.py`, `hover_ui.py`)**: `dxcam` DXGI / 순수 `SRCCOPY` 자동 선택, `HoverBar` 전역 `SharedFrameBroker` 연결 및 현재 게임 화면(필드/인벤·창고/지도/성장)별 핵심 단축키 강조(`test_v120_vision_ocr_and_context_hud.py` 통과)

## v1.3.0 · `.exe` 시스템 트레이 상주, 게임 팩 런타임 전환 & 한글패치 번역 롤백 (2026-12-17)

- [x] **무의존 Win32 시스템 트레이 컨트롤러 & 다해상도 `.ico` 생성기 (`core/system_tray.py`, `core/icon_asset.py`, `app.py`, `mini_bar.py`, `build_tools/build_exe.py`)**: 외부 패키지 없이 64비트 안전 `Shell_NotifyIconW` 트레이 상주(우클릭 메뉴: 대시보드 열기 / 미니 바 표시 / 오버레이 토글 / 단축키 HUD 토글 / 게임 팩 전환 / 종료), 미니 바 `▽` 트레이 최소화(단축키·웹 서버 유지), PyInstaller `--icon` 전술 `.ico`(16·32·48·64px) 자동 생성·임베딩
- [x] **영구 런처 설정 & 무콘솔 기동 (`core/game_pack.py`, `launcher.py`, `/api/games/select`, `START.bat`)**: `%LOCALAPPDATA%\PlayAssistant\launcher_config.json`에 기본 게임 팩·트레이 시작 설정 저장, `START.bat`의 `PlayAssistant.exe` / `pythonw.exe` 무콘솔 우선 호출
- [x] **한글패치 번역 이력 조회 & 1클릭 롤백 UI (`core/translation_rollback.py`, `/api/translations/history`, `/api/translations/rollback`, `web_ui/app.js`)**: 패치별 변경 내역 미리보기 및 `직전 패치 취소` / `특정 시점 복원` / `원본 기본명 초기화`(개인 재고·퀘스트 진행도·검색 별칭 100% 보존, `test_v130_tray_rollback_and_launcher.py` 통과)
- [ ] 집 게이밍 PC(`.venv` OpenCV 포함 환경)에서 `python build_tools/build_exe.py`로 실제 `PlayAssistant.exe` 생성·실게임 검증(QHD/혼합 DPI/트레이 상주/단축키 HUD/마우스 측면 라디얼 휠 포함)

## v2.0.0 · 다중 게임 안전 허브, 데이터 JSON 외부화, 모듈 분해 & 다중 게임 팩 실증 (2026-12-17)

- [x] **안티치트 위험도 고지 & 다중 게임 선택 허브 (`core/safety_gate.py`, `SafetyProfileSpec`, `/api/hub`, `/api/hub/acknowledge`, `web_ui/hub.js`)**: 최초 실행/게임 전환 시 게임별 안티치트(`EAC`/`BattlEye`/`RICOCHET`) 위험성과 비전투 무개입 원칙을 객관적으로 고지·동의받고, 동의 후 `다음부터 바로 시작(Fast-Pass)` 및 단일 게임 Lazy-Load(비활성 팩 메모리 점유 0%) 지원
- [x] **`quest_chain_seed.py` · `quest_map_guide.py` · `growth_seed.py` 순수 데이터 JSON 외부화 (`core/game_data_loader.py`, `games/hunger/data/*.json`)**: 2,390여 줄의 하드코딩 시드 데이터를 `quest_chains.json`·`growth_seed.json`·`map_guides.json`으로 무손실 분리해 패치 시 파이썬 코드 수정 없이 JSON만 교체 가능(기존 import 100% 하위 호환)
- [x] **대형 단일 파일 도메인별 모듈 분해**: 시드 모듈 3종 대폭 경량화 + `core/api_service.py`에서 `core/api_platform_mixin.py` 분리 + `web_ui/app.js`에서 `web_ui/hub.js`·`web_ui/settings_drawer.js` 분리 및 `core/*` 순환 참조 전면 해소
- [x] **제2·제3의 실제 게임 팩 연결 및 안전 정책 강제 실증 (`games/tarkov/`, `games/tactical_fps/`, `hover_ui.py`)**: `Escape from Tarkov`(`₽` 통화·하이드아웃/FIR 태그·귀환 정산 HTTP E2E)와 `Call of Duty / Tactical FPS`(`overlay_policy: "second_screen_only"`로 인게임 오버레이·화면 캡처 엔진 자동 차단)를 코어 수정 없이 실증(`test_v200_multigame_hub_json_data_and_safety.py` 통과)

## v2.1.0 · 기동 전 네이티브 게임·안전 허브, 3종 멀티 빌드 검증 키트, 다중 칸/분할 제약 & 출격 손익 통계 (2026-12-17)

- [x] **기동 전 네이티브 데스크톱 게임 선택·안티치트 동의 허브 & 즉시 게임 전환 재기동 (`core/launch_hub_tk.py`, `launcher.py`, `core/system_tray.py`, `app.py`, `mini_bar.py`, `web_ui/`)**: 게임 DB 로드 전 네이티브 다크 허브에서 게임 선택·위험성 동의·`다음부터 바로 시작`·`트레이로 조용히 상주` 선택 지원, 트레이/웹 허브에서 다른 게임 선택 시 1클릭 프로세스 재기동(`relaunch_assistant`) 및 게임별 `capabilities` 적응형 미니 바·웹 탭 전환
- [x] **3종 `.exe` 멀티 프로필 빌더 & 집 게이밍 PC 원클릭 자동 검증 키트 (`build_tools/build_exe.py`, `build_tools/verify_home_builds.py`, `BUILD_ALL_HOME.bat`)**: `standard`(폴더형 무콘솔) · `portable`(단일파일형) · `diag`(콘솔 진단형) 3종 동시 빌드, `--smoke-test` 기반 3개 게임 팩·JSON·SQLite·트레이 자동 검증, `dist/BUILD_MANIFEST.json` 및 5종 시나리오 테스트 실행기(`TEST_1~5_*.bat`) 자동 생성
- [x] **실제 격자 크기(`1×1` vs `2×1`·커스텀 셀) 및 완전 스택 분할 제약 처분 후보 + 출격별 손익·생존율 통계 (`stash_planner.py`, `core/raid_analytics.py`, `/api/economy/raids`, `web_ui/app.js`)**: 장비 다중 칸 면적 기준 칸당 가치 계산, 자투리 부분 스택 제외(`full_stacks_only`) 제약, 지역별 출격 횟수·생존율·누적/평균 순이익 통계 및 귀환 정산 예상액 연동(`test_v210_build_profiles_hub_footprint_and_raids.py` 통과)

## v2.2.0 · 자체 경량 SIMD 비전 엔진(`Zero-OpenCV`) 제작 & 핵심 구조 리팩토링 (2026-12-17)

- [x] **Zero-OpenCV 자체 경량 SIMD 비전 엔진 구축 (`core/vision_ops.py`, `vision_v2/*`, `map_overlay.py`, `quest_ocr.py`, `build_tools/build_exe.py`)**: 인게임 직접 오버레이 방식을 1순위 핵심 경험으로 유지하면서 ~90MB의 `opencv-python-headless`(`cv2`) 의존성을 완전 제거. 순수 `NumPy + Pillow` C-SIMD로 `mod-2^16` 고속 적분 `boxFilter`, 2D Real-FFT `matchTemplate(TM_CCOEFF_NORMED)`, 포화 `uint8` 연산(`subtract`/`absdiff`/`compare`), 적분 `morphologyEx`, 행 RLE Union-Find `connectedComponentsWithStats`, Jordan 쌍대성·Moore 윤곽선 추적 `findContours(RETR_CCOMP)`를 자체 구현하고 PyInstaller 빌드에서 `--exclude-module cv2` 기본 적용
- [x] **`GameSpec` 연동 Win32 창 유틸리티 분리 (`core/win32_window.py`)**: 10개 오버레이·동기화 모듈이 HUNGER 전용 `quest_ocr.py`를 역참조하던 결합도를 제거하고 활성 `GameSpec.window`(`HUNGER` / `Tarkov` / `Tactical FPS`) 규칙을 자동 따르는 범용 창 탐색 모듈로 독립(`quest_ocr.py` 하위 호환 재수출 유지)
- [x] **거대 모듈 도메인 분할 리팩토링 (`games/hunger/growth_ocr.py`, `web_ui/views/*.js`, `local_api.py`)**: `growth.py`(2,354→1,408줄)에서 930줄 규모의 HUNGER 4탭·숙련 OCR 스캐너를 `games/hunger/growth_ocr.py`로 분리하고, `web_ui/app.js`(1,796→576줄)를 4개 뷰 ES 모듈(`briefing_view.js`, `stash_view.js`, `quests_map_view.js`, `growth_view.js`)로 분할 및 Windows 고정 JS MIME 헤더 보강(`test_v220_native_vision_engine_and_refactoring.py` 11건 포함 34개 스위트 연속 통과)

## v2.3.0 · 전체 슬롯·미래 퀘스트 테두리 복구, `F4` 창고 스캔, 단축키 HUD 자동 접기, Lv.100 숙련 로드맵·화살표 & 3단계 하이브리드 AI 명령 (2026-12-17)

- [x] **전체 슬롯·미래 퀘스트 노란 테두리 미표시 복구 (`core/capture_backends.py`, `core/frame_broker.py`, `quest_auto_sync.py`, `full_slot_overlay.py`)**: `SharedFrameBroker` → `GDISrccopyCaptureBackend` `expected_hwnd` 누락 버그 해결 및 `future_alpha` 실시간 재도장 반영
- [x] **`F4` 창고·가방 1키 스캔 & 단축키 HUD 1줄 자동 접기 (`app.py`, `hover_ui.py`, `mini_bar.py`, `hotkey_hud.py`, `companion_runtime.py`, `web_ui/settings_drawer.js`)**: 포커스 미탈취 1키 누적 스캔 + 웹 미리보기 자동 연동, 우측 하단 단축키 HUD 7초(0~30초 설정) 후 슬림 1줄 안내 바 자동 접기·상태 변경 시 재펼침
- [x] **Lv.10→Lv.100(91pt) 단계별 숙련 로드맵 · 세부 화면 프레임/화살표/카테고리 전환 배너 · 잔여 포인트 서브 추천 (`core/mastery_roadmap.py`, `growth_scan_overlay.py`, `web_ui/views/growth_view.js`)**: 티어 해금 누적·타 카테고리 이동 안내·직업 시너지 기반 만렙 잔여 서브 유틸리티 추천 통합
- [x] **3단계 하이브리드 AI 자연어 명령 (`core/ai_commander.py`, `web_ui/ai_command_modal.js`, `/api/ai/*`, `Ctrl+K`)**: 무료 로컬 파서 · 무료 웹 AI 브릿지 · 선택형 BYOK(Gemini/OpenAI) & 로컬 Ollama, 비전투 허용 목록 검증 및 미리보기 확인 후 적용(`319/319` 단위 테스트 통과)

## v2.3.1 · 바탕화면 1클릭 아이콘, 자동 검증·버전 교체 런처 & 좌상단 비침범 단축키 HUD (2026-12-17)

- [x] **바탕화면 1클릭 `Play Assistant` 아이콘 & 무중단 자동 검증·버전 교체 (`core/desktop_launcher.py`, `launcher.py`, `START.bat`, `VERSION`, `POST /api/system/shutdown`, `POST /api/system/desktop-shortcut`)**: 1클릭 자가검증, 구버전 실행 중 자동 안전 종료 후 신버전 기동, `VERSION` 불일치 시 최신 소스 자동 선택
- [x] **좌상단 비침범 단축키 HUD(4모서리 선택) & 전체 슬롯 첫 프레임 캔버스 보강 (`hotkey_hud.py`, `full_slot_overlay.py`, `hover_ui.py`, `web_ui/settings_drawer.js`)**: 무기/캐릭터 HUD 침범 완전 제거 및 `future_alpha`/고가 기준 즉시 재도장 보강

## v2.4.0 · 자체 범용 Win32 ARGB 오버레이 엔진, 비전 0-오차 정밀화 & 숫자/조잡한 앰풀 복구, 영구 북마크 & 줌/팬 연동 지도 (2026-12-17)

- [x] **자체 범용 Win32 Per-Pixel ARGB 오버레이 엔진 구축 (`core/overlay_engine.py`, `full_slot_overlay.py`, `hotkey_hud.py`, `map_overlay.py`)**: Tkinter 마젠타 키잉 없는 32비트 Premultiplied ARGB `UpdateLayeredWindow` + `WDA_EXCLUDEFROMCAPTURE` + `OverlayEngine` 레지스트리(타 게임 독립 재사용 가능), 설정 UI 엔진 표기 명확화
- [x] **자체 SIMD 비전 `INTER_AREA` OpenCV 0-오차 정밀화, `±1px`/3자리 숫자 판별 복구 & `조잡한 앰풀`/`해진 자루`/`아편` 호버 수정 (`core/vision_ops.py`, `vision_v2/*`, `tooltip_icons.py`, `hover.py`)**: 실사 A/B `real cv2` 대비 차이 0건 달성, 30배 빠른 강조 슬롯 탐색 및 툴팁 이동 시 레이아웃 캐시 유지
- [x] **영구 지도 북마크(`HA_MapBookmark`) & 확대·이동(줌/팬) 자동 추적 인터랙티브 지도 (`core/map_bookmarks.py`, `map_overlay.py`, `local_api.py`, `web_ui/views/quests_map_view.js`, `web_ui/settings_drawer.js`)**: 웹 휠 확대/드래그 이동 + 1클릭 북마크 CRUD, 인게임 `]` 지도 다중 스케일 2D FFT 줌/팬 연동 + 60%/텐키리스 호환 **`Alt+B`**(설정에서 `휠클릭`/`B`/`;`/`F2`/`Insert` 선택 가능) 커서 북마크 저장 + 지도 닫기 자동 숨김(`v2.4.1` 완료)

## v2.5.0 · `M`/`Tab`/`Esc` 30ms 무지연 즉시 숨김, 선택 직업 현재·다음 등급 재료 & 외형(스킨) 재료 추적 + `[` 외형·샤토 제작 자동 스캔 (2026-12-17)

- [x] **저수준 훅 없는 `M`/`Tab`/`Esc` 30ms 즉시 오버레이 숨김 (`core/overlay_engine.py`, `map_overlay.py`, `hover.py`, `full_slot_overlay.py`, `hover_ui.py`)**: `OverlayDismissKeyWatcher`(`GetAsyncKeyState` 상승 에지, 비활성 시 220ms 절전)로 `]` 지도 열린 중 `M`/`Esc` 즉시 종료, 인벤토리·창고·호버·성장 오버레이 열린 중 `Tab`/`Esc` 즉시 숨김 및 `suppress_for(0.65)` 잔상 방지
- [x] **9개 직업 5등급(Lv.1/75/150/225/300) 활용·예정 재료 & 외형(스킨) 재료 추적 DB·추천 통합 (`core/profession_cosmetics.py`, `games/hunger/data/profession_and_cosmetics.json`, `recommendation.py`, `hover_border.py`, `full_slot_overlay.py`, `stash_planner.py`, `Database/00_HungerAssistant_Schema_Master.sql`)**: 신규 SQLite 테이블 4종(`HA_CosmeticSchema`, `HA_CosmeticRequirement`, `HA_CraftingRecipe`, `HA_CraftingRequirement`), `수색꾼`/`장비 장인` 별칭 보강, 163종 직업 제작법 + 129종 외형 도안 자동 판별, 호버·전체 슬롯(`스`/`직`)·창고 정리 보호·웹 `캐릭터 & 성장` 로드맵 통합
- [x] **`[` 키 인게임 `외형` 및 `샤토 제작/정제` OCR 자동 스캔 (`games/hunger/cosmetic_craft_ocr.py`, `growth_scan_overlay.py`, `/api/cosmetics`, `/api/professions/materials`)**: 도안 발견 외형 재료(`더러운 바지 ×2`, `걸쇠 갈고리 ×2`), 레벨업 해제(`Lv.40`), 샤토 기술 레벨(`Lv.2`/`Lv.3`) 및 한/영 Y축 정렬 `Required Materials`(`0/3`, `0/2`) 자동 저장 (실제 Steam 스크린샷 5/5 100% 검증 완료)

## v2.6.0 · 2D 유사 변환 지도 카메라(와이드 줌 추적 · 4× 썸네일), 전체 슬롯 `'직'`/`'스'` 태그 & 숙련 3×3 타일 동적 스캐너 (2026-12-17)

- [x] **2D 유사 변환 지도 카메라, 16:9 와이드 줌 실시간 추적 & 핀 호버 4× 확대 지점 썸네일 (`map_overlay.py`, `quest_map_guide.py`, `games/hunger/data/map_guides.json`)**: Frozen EXE 상위 경로 참조 지도 자동 탐색 + 최초 1.0× 자동 캐시, `MapCamera(tx, ty, sx, sy)` 다중 스케일 2D FFT 중앙 패치 증분 추적(실게임 영상 1.0×/1.5×/2.0× 픽셀 고정 검증), 39개 지명 OCR 앵커 솔버, `236×136` 4× 확대 지점 썸네일(로컬 커스텀 `pin_thumbs` 지원)
- [x] **전체 슬롯 `'직'`(청록 `#2DD4BF`) · `'스'`(보라 `#C084FC`) 색상 테두리 & 1글자 태그 (`full_slot_overlay.py`, `recommendation.py`)**: 장착 2직업 현재·다음 등급 재료 전체 및 미등록 제작법(`직`) + 외형(스킨) 재료·도안(`스`)을 70% 반투명 보조 레이어(`미`/`스`/`직`)로 표시, 호버 카드 색상·배지 일치 및 퀘스트/고가 우선순위 유지
- [x] **숙련 3×3 타일 자동 랭크 스캐너 & 미동기화 계열 보호 (`games/hunger/growth_ocr.py`, `games/hunger/data/growth_seed.json`, `growth.py`, `core/mastery_roadmap.py`, `growth_scan_overlay.py`)**: 3× 반전 헤더 OCR + 설명문 폴백 + 금색 테두리/빨간 자물쇠/빈 `'0'` 3×3 시각 판독(실제 `기교` 스크린샷 9/9 타일 100% 정확 동기화), `mastery.synced_branches` 미스캔 보호 배너, 완료 타일 `✔ 5/5` 표시 및 동적 로드맵 진행

## v2.7.0 · 동적 숙련 타일 검출(전 계열 `0~5`), 지도 심층 줌 OCR 지명 앵커 실시간 폴백 & 3개 원정 지도 60핀 전수 1:1 보정 (2026-12-17)

- [x] **고정 좌표 없는 동적 숙련 타일 검출기 & 전 계열 `0~5` 글리프 분류기 (`games/hunger/growth_ocr.py`, `games/hunger/data/growth_seed.json`, `growth.py`, `core/mastery_roadmap.py`)**: 고정 3×3 X/Y 비율 완전 제거, 가변 2/3/4열 행 자동 클러스터링(16:9·21:9 대응), 좌측 로마 숫자(`I~VIII`) 티어 정렬, 계열 색상 무관 채도 분리 + 실게임 이탤릭 `12×8` 숫자 글리프 매칭(`0/1/2/3/4/5`), `신체`/`생존` Tier I~III 12종 스킬 시드 및 전투 2계열 안전 제외(실제 Steam 6종 스크린샷 27/27 비전투 타일 100% 정확 동기화 · `지구력 4/5` → `4→5` 자동 진행)
- [x] **지도 심층 확대 OCR 지명 앵커 실시간 자동 복구 (`map_overlay.py`)**: `MapQuestOverlayController._submit_viewport_refresh()`에서 2D FFT 실패 또는 신뢰도 `< 0.52` 시 `1.2s` 쿨다운 제어 하에 전체 화면 영문 OCR 지명 앵커(`solve_camera_from_ocr_landmarks`) 자동 복구(정상 FFT 시 OCR 비용 0ms)
- [x] **3개 원정 지도 퀘스트 핀 60곳 전수 1:1 시각 검증·보정 (`games/hunger/data/map_guides.json`)**: `자크 다리`(22)·`사를라 농장`(16)·`어두운 숲`(22) 전체 `0.02` 격자 확대 대조로 경계 밖 빗금 숲/강물 이탈·오지명·다중 지점 누락(`Down From Mount Sinai` 7곳 · `Graves Of Jacques Bridge` 2곳) 전수 교정

## v2.8.0 · 실게임 `[` 동적 숙련 스캔 복구, 설명값 2차 검증, 좌클릭/`Esc`/`뒤로` 자동 재스캔 & 가방·창고 현재 칸수 자동 스캔 (2026-12-17)

- [x] **실게임 `[` 동적 숙련 타일 스캔 복구 & 설명값 2차 검증 장치 (`games/hunger/growth_ocr.py`, `growth_scan_overlay.py`)**: `GrowthScanOverlayController._finish_ok`의 `ocr_boxes_override` 전달 시 동적 타일/헤더 스캔이 건너뛰어지던 실게임 버그 해결 + 스킬 설명값 `cur → nxt` 범용 비율 계산 및 `100%/20%=5` 랭크당 증가율 2차 검증 추가(실게임 컨트롤러 경로 E2E 검증 완료)
- [x] **숙련 메뉴 좌클릭 · 좌하단 `뒤로` · `Esc` 자동 재스캔 트리거 (`growth_scan_overlay.py`, `hover_ui.py`)**: 저수준 훅 없이(`GetAsyncKeyState` 상승 에지, 숨김 시 CPU 0%) 해골 계열 클릭·세부 타일/강화 클릭·좌하단 `뒤로` 클릭·세부 탭 `Esc` 복귀 시 디바운스 자동 재스캔 및 메뉴 이탈 자동 숨김 구현
- [x] **가방 현재 칸수(`18 → 24 → 29+`) & 창고 용량(`93/114`) 자동 스캔·프로필별 저장 (`stash_planner.py`, `auto_stock_sync.py`, `hover.py`, `full_slot_overlay.py`, `hover_ui.py`, `core/api_service.py`, `web_ui/views/stash_view.js`)**: `F4` 영문 숫자 헤더 OCR + 호버/전체 슬롯 가방 격자 자동 감지 및 웹 `창고 & 루팅` 탭 실시간 표시

## v2.8.1 · 상점(상인) 화면 전체 슬롯 오버레이 활성화 & 가격표 행(`pitch_y=114px`) 다중 행 검출 (2026-12-17)

- [x] **상점 화면 전체 슬롯 오버레이·용량·`F4` 안전 스캔 (`full_slot_overlay.py`, `auto_stock_sync.py`, `hover_ui.py`)**: `_INVENTORY_SCREENS`에 `"shop"` 추가로 가방·보관함·상인 품목 전체 우선순위 테두리 활성화, 상점 가방 용량(`26/26`) 자동 스캔 및 `F4` 가방 안전 스캔 연동
- [x] **상점 가격표 행(`pitch_y=114px`) 가변 세로 간격 복원 (`vision_v2/geometry.py`, `vision_v2/landmarks.py`, `grid.py`)**: 해상도 독립 `SHOP_PRICE_PITCH_RATIO(114/84)` 탐지로 상점 3행 가방(`26/26칸`), 다중 행 상인 목록, `상점 → 보관함` 판매 탭(좌·우 독립 위상) 및 레거시 `grid.scan_bag` 26칸 복원

## v2.9.0 · 도메인 샌드박스 AI 전술 코파일럿 고도화 (미등록 아이템·별칭 등록 · 다각도 전술 방향 추천 · 3중 차단 가드레일 · 1클릭 되돌리기) (2026-12-18)

- [x] **미등록 아이템 & OCR 오독 별칭 자연어 즉시 등록 및 외부 DB 갱신 보존 (`HA_CustomItem`, `core/ai_commander.py`, `store.py`, `web_ui/views/stash_view.js`)**: DB에 없는 신규 아이템 추가·수정(`upsert_custom_item`: 기준가·최대 스택·칸 크기·티어·별칭·잠금·개인 목표), OCR/한글패치 오독 별칭 매핑(`add_item_alias`), 카테고리/직업 재료 일괄 보호(`batch_update_items`), 퀘스트 진행 상태(`update_quest_status`)·지도 북마크(`upsert_map_bookmark`) 자연어 처리, 외부 `items_db.json` 재가져오기 시 `reapply_custom_items()` 자동 복원 및 `창고 & 루팅` 검색 0건 1클릭 AI 등록 버튼 추가
- [x] **캐릭터 육성을 넘어선 다각도 전술 방향 어드바이저 (`build_tactical_advisory`, `web_ui/ai_command_modal.js`)**: 실시간 프로필 DB를 분석해 ① 다음 출격 최적 맵·필수 열쇠·부족 파밍품(`raid_briefing`), ② 보호 품목 제외 안전한 창고 정리 & 최고 매입 상인 처분(`stash_planner` + `HA_quotes`), ③ 귀환 가방 4버킷 정산 & 지역별 생존율·순이익 통계(`triage` + `raid_analytics`), ④ 장착 2직업 다음 등급(Lv.75~300)·발견 외형(스킨) 부족 재료(`profession_cosmetics`), ⑤ 비전투 플레이스타일(솔로 돈벌이/은신 등) 세팅을 브리핑하고 1클릭 제안 액션으로 즉시 연결
- [x] **3중 도메인 샌드박스 가드레일 & 1클릭 LIFO 되돌리기 (`evaluate_prompt_guardrail`, `HA_AiActionLog`, `/api/ai/history`, `/api/ai/undo`, `mini_bar.py`)**: 프로그램 소스코드·파일·스크립트·Git·SQL·쉘·치트/매크로(`code_or_system`), 전투 계산기·패링·발소리(`combat_policy`, `AGENTS.md` 2항), 게임 외 일반 질문(`off_topic`)을 Tier 0/1/2 전 계층(BYOK 외부 API 호출 0회)에서 원천 차단·무시하며, 단건 즉시 반영(`auto_apply_single`), 14종 전 액션 사전 상태 스냅샷 기반 1클릭 되돌리기 및 데스크톱 미니 바 `✦ AI` 버튼을 통합(`test_v290_ai_copilot_custom_items_advisory_and_undo.py` 통과)

## v3.0.0 · 배포용 단일 설치 파일(`PlayAssistant_Setup.exe`) & 필수 환경 부트스트래퍼, 웹 1클릭 온보딩 & Tcl/Tk 심 자동 복구 (2026-12-18)

- [x] **단일 설치 EXE 빌더 & 필수 구성요소 자동 부트스트래퍼 (`build_tools/installer_bootstrap.cs`, `build_tools/build_installer.py`, `BUILD_INSTALLER.bat`, `BUILD_ALL_HOME.bat`)**: 별도 서드파티 설치 빌더 없이 Windows 내장 `.NET csc.exe`로 `dist/PlayAssistant_Setup_v3.0.0.exe` / `dist/PlayAssistant_Setup.exe`(31.63 MB · 1,020개 파일 내장) 단일 파일 생성, Windows OCR(`ko`/`en-US`) 설치 여부 사전 점검 및 누락 시 `Add-WindowsCapability` 자동 설치 옵션, 실행 중 구버전 `/api/system/shutdown` 무중단 교체, `%LOCALAPPDATA%\Programs\PlayAssistant` 설치(일반 설치 시 관리자 권한 불필요), 바탕화면·시작 메뉴 아이콘 생성, Windows `설치된 앱` 레지스트리 및 `Uninstall_PlayAssistant.exe` 등록(제거 시 개인 SQLite 보존), 개인 DB/서드파티 `.locres`/`.pak` 패키징 유출 원천 차단 필터 구현
- [x] **웹 1클릭 초기 온보딩 · 스팀 `Game.locres` 읽기 전용 탐색 · 브라우저 파일 업로드 (`core/onboarding.py`, `games/hunger/data/starter_items.json`, `/api/onboarding/*`, `web_ui/views/briefing_view.js`, `web_ui/settings_drawer.js`)**: 다운로드/바탕화면 ZIP·JSON(하위 폴더 `items_db.json` 포함) 및 스팀 라이브러리 HUNGER `Game.locres` 읽기 전용 자동 탐색, 브라우저 직접 `.json`/`.zip`/`.locres` 업로드, 외부 데이터 파일 없이 즉시 시작 가능한 내장 핵심 퀘스트·직업 시드 통합
- [x] **WindowsApps Python 심 Tcl/Tk 자동 복구 (`core/tcl_env.py`, `launcher.py`, `app.py`, `build_tools/build_exe.py`, `START.bat`)**: Microsoft Store/심 환경에서 `init.tcl` 누락 없이 네이티브 GUI 실행 및 PyInstaller 빌드가 완벽히 동작하도록 보강(`test_v300_installer_onboarding_and_shortcut.py` 및 실설치/제거 E2E 검증 통과)

## v3.1.0 · 역공학·AI 디컴파일 방지 3중 보안 배포 파이프라인(`--hardened`) & 집 PC 이어하기 마스터 가이드 (2026-12-18)

- [x] **AST 메타데이터 완전 소거 & Cython AOT x64 `.pyd` 네이티브 기계어 컴파일 파이프라인 (`build_tools/harden_build.py`, `build_tools/setup_hardened_env.ps1`, `BUILD_HARDENED_INSTALLER.bat`)**: 원본 Git 소스를 오염시키지 않는 격리 스테이징(`build/hardened_stage/`), `@dataclass` 보존 AST 독스트링·주석·함수 어노테이션 제거, 사전 AST `hiddenimports` 자동 추출, 98/98 전체 런타임 모듈 Cython 3 `.py → .c` 호환 검증(`core/icon_asset.py` `math.hypot` 및 `cpow=True` 적용), MSVC x64 `/O2` `.pyd` 컴파일 후 원본 `.py`/`.c`/`.pdb` 완전 파기(백신 오탐·EAC 의심 유발 패커 미사용)
- [x] **빌드별 일회성 256-bit 키 주입 인메모리 인증 암호화 볼트 (`core/asset_vault.py`, `assets.vault`)**: 매 빌드 `os.urandom(32)` 키 주입 + `PAKV1`(`PBKDF2-HMAC-SHA256` + `BLAKE2b-512` CTR + `HMAC-SHA256`) 암호화로 `web_ui/*` 및 `games/*/*.json` 디스크 평문 노출 `0건` 달성, `core/game_data_loader.py`·`core/game_spec.py`·`core/profession_cosmetics.py`·`local_api.py` RAM 직접 서빙 연동
- [x] **ES2022 상태 머신 웹 난독화(`build_tools/obfuscate_web.py`), 사후 누출 감사(`dist/HARDENED_AUDIT.json`) & 집 PC 이어하기 가이드(`docs/HARDENED_BUILD_GUIDE.md`)**: 주석 제거·비공개 식별자 치환(`_0x...`) + `node --check` 전수 구문 검증, 평문 누출 `0건` 및 3개 게임 팩 `--smoke-test`(`asset_vault_active: true`) 통과 시에만 `PlayAssistant_Setup_v3.1.0_Hardened.exe` 생성(`test_v310_hardened_build_and_vault.py` 통과)

## v3.2.0 (Office) · MetaForge 저부하 데이터 수집기 & 고신뢰 빌드 공통점 합의 분석 엔진 (2026-12-22)

- [x] **저부하 MetaForge 수집기 & 격리 로컬 캐시 DB (`core/metaforge_collector.py`, `metaforge_intel.sqlite3`)**: `robots.txt` 준수, `3.5초±0.5초` 강제 간격(분당 15회 이하), 커스텀 `User-Agent`, 선택 `X-API-Key`, `ETag`/`304`, `429 Retry-After` 지수 백오프, 봇 차단 감지 시 무우회 즉시 중단 및 24시간 로컬 SQLite 캐시(`HA_MF_*` 9테이블, 개인 `hunger.sqlite3` 완전 격리)로 약 21회 경량 SvelteKit `__data.json` 요청만에 DB 774종 · 숙련 106종(한/영) · 커뮤니티 빌드 전 페이지 · 로드아웃 상세 슬롯 수집
- [x] **품질 검증·중복 제거·Wilson 95% 신뢰 합의 분석 엔진 (`core/metaforge_analyzer.py`)**: 미완성(<25pt)·과다(>91pt)·선행 조건/티어 해금/Tier 8 캡스톤 규칙 위반 빌드 필터링, Jaccard `≥0.90` 유사 중복 및 작성자 도배 제거, Kish 유효 표본크기(`n_eff`) 기반 Wilson 95% 신뢰 하한·만렙 vs 1pt 경유 판별·캐릭터별 특화(Lift)·아키타입별 뼈대·동시 채택 시너지 쌍·로드아웃 비전투 보급품 공통점 산출(`AGENTS.md` 2항 준수: 전투 계열 및 무기 피해량 계산 제외, MetaForge 출처 표기, 로컬 JSON/Markdown 출력)
- [x] **독립 CLI 실행기 & 웹 `캐릭터 & 성장` 탭 연동 (`tools/metaforge_sync.py`, `RUN_METAFORGE_ANALYZER.bat`, `/api/metaforge/*`, `web_ui/views/growth_view.js`)**: 원클릭 CLI/배치 실행 및 웹 대시보드 내 비전투 공통 코어·활성 캐릭터 특화·시너지·출격 보급품 요약 표시(`test_v320_metaforge_collector_and_analyzer.py` 및 실데이터 109건→유효 88건 수집 검증 통과)

## v3.3.0 (Office) · MetaForge 퀘스트(99종 한/영)·드롭률(80종)·탐험 지도(3종 + 던전 3종 · 비전투 9,616핀) 수집 확장 & 비파괴 로컬 DB 최신화 (2026-12-22)

- [x] **퀘스트·필수 아이템 드롭률·탐험 지도 저부하 수집 확장 (`core/metaforge_collector.py`, `core/metaforge_analyzer.py`, `metaforge_intel.sqlite3`)**: 도메인별 `robots.txt` 캐싱(RFC 9309), 5개 신규 `HA_MF_*` 테이블(`HA_MF_Quest`, `HA_MF_QuestNeededItem`, `HA_MF_DropSource`, `HA_MF_Map`, `HA_MF_MapPin` — 총 14테이블 · 7인덱스)을 추가해 퀘스트 99종(스토리 48·일간 32·주간 12·월간 7, 한/영 설명·단계), 필수품 88종·비전투 컨테이너 드롭률 80종, 3개 원정 지도+3개 다층 던전 비전투 물류 마커 9,616핀(몬스터/보스 전투 마커 2,240핀 제외)을 수집하고 합의 리포트 8·9장 생성
- [x] **안전 비파괴 로컬 DB 최신화 (`core/metaforge_db_sync.py`, `tools/metaforge_sync.py --sync-app-db`, `RUN_METAFORGE_ANALYZER.bat`)**: `AGENTS.md` 규칙 3·4를 엄격 준수해 6종+ 개인화 테이블·기존 한글패치 번역명(`ko`)·`loc_keys`·`HA_CustomItem`을 100% 보존하면서 마스터 아이템(774종)·`HA_QuestChain` 연계 퀘스트 태그·지도별 컨테이너 밀집도가 반영된 `loot_sources`(80종)·`HA_QuestObjective`만 최신화
- [x] **로컬 REST API & 웹 인터랙티브 지도 비전투 레이어 연동 (`core/api_platform_mixin.py`, `local_api.py`, `web_ui/views/quests_map_view.js`, `web_ui/views/growth_view.js`)**: `GET /api/metaforge/maps/<id>`, `GET /api/metaforge/quests`, `POST /api/metaforge/sync`(`sync_app_db: true`)와 웹 지도 토글 레이어(`▲ 탈출구`·`✦ 잠금문`·`● MF 퀘스트`·`❖ 채집 노드`) 연동(`test_v330_metaforge_quests_maps_and_db_sync.py` 및 실데이터 DB 최신화 검증 완료)

## v3.2.0~v3.5.2 (Gaming PC 통합) · 상단 방향 HUD(`DirectComposition + D3D11`) · 비동기 DXGI 캡처 · 금고/정산 공통 엔진 · 미러 보드 · 퀘스트 팁/드롭 위치 · 일퀘 1클릭 리셋 (2026-12-18 ~ 2026-12-22)

- [x] **지도상 내 위치(빨간 화살표) 자동 시각 감지 (`detect_player_arrow_on_map`, `core/map_bookmarks.py`, `map_overlay.py`)**: 원정 지도를 열 때마다 1.0×~4.5× 확대/이동 뷰포트 양피지 내부의 붉은 플레이어 화살표를 시각적으로 검출(검은 사이드바 적색 UI 디코이 배제)해 세션 내비게이션 기준점(`PlayerMapPosition`)으로 자동 갱신하고 모든 북마크·퀘스트까지의 방위각 및 거리(`m`) 산출
- [x] **상단 방향 HUD(나침반) 무-OCR 실시간 ARGB 오버레이 (`compass_overlay.py`, `hover_ui.py`)**: 최상단 나침반 바(`북 · 북동 · 동 · 남동 · 남 · 남서 · 서 · 북서` / `N..NW`)를 단일 BLAS 8-글리프 국소 NCC 격자 투표(`~4.5ms`, 실게임 115프레임 전수 검증)로 읽어 바라보는 방향(`0°~360°`)을 추적하고, 나침반 바 바로 아래에 32비트 Per-Pixel ARGB 클릭 통과·캡처 제외(`WDA_EXCLUDEFROMCAPTURE`) 바로 임시 북마크(`◆`) · 영구 북마크(`★`) · 진행 퀘스트(`Q!`) 방향 핀·거리(`m`)·화면 밖 좌/우 화살표 배지 표시(`F6`/지도·인벤·메뉴 진입 시 즉시 숨김)
- [x] **이번 판 한정 임시 북마크 · 핀 호버 1키 삭제 & `M` 지도 자동 표시 ↔ 수동 전환 (`map_overlay.py`, `app.py`, `mini_bar.py`, `core/api_service.py`, `local_api.py`, `web_ui/*`)**: SQLite 쓰기 0건 세션 임시 북마크(`휠클릭`/`Alt+T` 추가·재클릭 해제, `Alt+Shift+X` 전체 초기화, 웹 지도 `◆ 임시 북마크` 모드 연동), 인게임 핀 호버 중 `Delete`/`Alt+X` 1키 영구·임시 북마크 즉시 삭제, `M` 지도를 열면 자동 표시되는 `map_auto_open` 기본 ON 및 `Alt+]` / 미니 바 우클릭 실시간 자동·수동 전환(`test_v320_compass_hud_player_arrow_temp_bookmarks_and_auto_map.py` 통과)

## v3.3.0 · 보조 모니터 인터랙티브 2D 인벤토리 격자 미러 보드(ON/OFF 공존) · PC 간 개인 데이터 1클릭 JSON 백업/복원 · 비전투 숙련 `Tier IV~VIII` 37종 확장 & 실게임 호버·정산 안정화 (2026-12-19)

- [x] **실게임 호버 미인식 보정 · 숙련 클릭 애니메이션 역행 방지 & 귀환 `F4` 정산·출격 원스톱 연동 (`tooltip_icons.py`, `games/hunger/growth_ocr.py`, `growth_scan_overlay.py`, `core/triage.py`, `hover_ui.py`, `web_ui/views/stash_view.js`)**: 선행 `!`/`|` 및 후행 `1`/`I`/`|`/`]` 노이즈 제거(`납골당 I` 보존), 소유격 조사 `의` 정규화(`숫양의 뿔`→`숫양 뿔`), 실게임 `desktop.log` 검증 OCR 프리뷰 별칭 17종 추가(아이콘 오학습 0건), `[강화]` 클릭 애니메이션 중 일시적 랭크 역행(`5→2→5`) 방지(`monotonic_ranks`) 및 탭 전환 잔여 포인트 보존(`fallback_points`), 외형 필요 재료 보호 연동 `F4` 가방 정산 토스트 및 웹 1클릭 출격 수익 기록 통합
- [x] **공식 `Game.locres` 기반 비전투 숙련 상위 티어(`Tier IV~VIII` 37종 · 총 68종) 시드 및 스크롤·캡스톤 동적 인식 (`games/hunger/data/growth_seed.json`, `games/hunger/growth_ocr.py`, `growth.py`, `core/mastery_roadmap.py`)**: 기교·신체·생존 `Tier IV~VIII` 비전투 숙련 37종과 선행 조건 8간선·`Lv.10→100(91pt)` 로드맵을 확장하고, 스크롤된 상위 티어의 단일 캡스톤 행·온캔버스 라벨·우측 상세 패널 매칭 개방
- [x] **설계 PC ↔ 게이밍 PC 개인 데이터 1클릭 JSON 백업·복원 (`core/profile_backup.py`, `/api/backup/export`, `/api/backup/import`, `web_ui/settings_drawer.js`)**: 마스터 카탈로그·`.locres`·API 키를 배제한 순수 개인화 데이터 포맷(`play_assistant.personal_backup.v1`), 프로필명 기반 안전 병합(`merge` — 학습 아이콘 사전 합집합·외형 `submitted_qty` 최댓값 보존) 및 전체 교체(`replace`), 복원 전 자동 `.sqlite3.bak_before_import_*` 백업 구현
- [x] **보조 모니터 실시간 2D 인벤토리 격자 미러 보드 (`core/inventory_mirror.py`, `/api/mirror/board`, `/api/mirror/config`, `full_slot_overlay.py`, `hover_ui.py`, `web_ui/views/stash_view.js`, `web_ui/styles.css`)**: 인게임 `F6` 오버레이 ON 실시간 연동 및 `F6` OFF 상태 `F4`/웹 스캔 단독 모드를 모두 지원하는 2D 슬롯 격자 미러링(창고 10열 · 무기함 `2:1` · 가방 · 필드 상자 · 상점, `Q!`/`Q?`/`보`/`미`/`₩`/`스`/`직` 테두리 + 슬롯 인스펙터 바 + 1클릭 `🔒` 잠금 토글)
- [x] **`v3.4.0 ~ v3.5.3` 독립 감사·성능 고도화 & `안 B → 안 C` 범용 네이티브 사이드카 엔진 구축**: 공통 처분·금고(`safe_pocket`) 위험 분리 엔진(`evaluate_disposal_plan`), Windows 11 24H2 `DXGI OutputDuplication × WDA_EXCLUDEFROMCAPTURE` DWM 보호 재합성 프레임 붕괴 해결(`17.6 → 92.1 FPS`, 스터터 `0회`), `find_highlighted_slot` 258배 가속(`331.2ms → 1.28ms`), **단일 모니터 완결 UX(`Single-Screen First`)** 불변 지침화(`AGENTS.md`, `.agents/rules/`) 및 타 게임 범용 완전 네이티브 엔진(`안 C` Rust + Tauri v2)으로 직결되는 **`안 B` Zero-GIL 네이티브 캡처·오버레이 사이드카(`native_engine/` 4개 Rust 크레이트 + `pa_overlay_sidecar.exe` + `core/native_sidecar.py` · `pa_overlay_ipc.v1` + `PASM` 공유메모리 + 기하학적 `WDA_NONE` 자동 전환)** 통합

## 차세대 엔진 로드맵 (`Single-Screen First` · `안 B → 안 C` v4.0+ 타 게임 범용 순수 네이티브 엔진)

- [x] **Phase B-1 & B-2 (완료) · 범용 네이티브 캡처·오버레이 사이드카(`pa_overlay_sidecar.exe` `362.5 KB`, `"rust_native"`)**: 게임 비종속 `pa_overlay_ipc.v1` JSON-Lines + `PASM` 64바이트 공유메모리, 기하학적 `auto_disjoint`(`WDA_NONE` vs `WDA_EXCLUDEFROMCAPTURE`) 동적 전환, 부모 PID 크래시 워치독, 전 `ArgbOverlaySurface` 레이어 GIL 분리
- [x] **v4.0.0-native (`안 C` 본선 전환 완료) · 타 게임 범용 순수 Rust 단일 실행 엔진 (`dist\PlayAssistant.exe` `~4.5 MB` · `dist\PlayAssistant_Native_Setup.exe` `~2.3 MB`)**: Python/Tkinter/PyInstaller/`_internal` 폴더 의존성 `0개` 단일 실행 파일(실측 RAM `45~75 MB`, 기존 Python `465 MB` 대비 6~10배 경량화 · 게임 프레임 무손실 확인 완료), `pa-db`(`rusqlite` 번들 SQLite 3 + `GamePack` + `Q!`/`미`/`₩`/`스`/`직` 공통 평가 + `HA_CanonicalDictionary`), `pa-vision`(360° 나침반 + 2D 줌/팬 자동 지도 감지 + 인메모리 WinRT OCR), `pa-compositor`(`NativeCanvas` TrueType ARGB), `pa-app`(WebView2 4탭 대시보드 + 인프로세스 단일 화면 오버레이)
- [x] **v4.1.0~v4.1.3-native · 전 픽셀 2D Radix-2 FFT + `1024×1024` `3×3` 그리드 지도 확대·이동 핀 추적(`1.0×~4.8×` · 실기 `score=0.872`) + 3색 핀 구분(스토리=초록 `#53F291` · 일일/주간/반복=파랑 `#53B4FF` · 내 핑=빨강 `#FF4757`), `12.23` 한영 병기 패치 완전 동기화, 창고 `?` 미인식 4대 원인 해결, 순수 Rust `[` 성장/숙련/경험치 스캐너 & MetaForge+Reddit 5대 육성 아키타입**:
  - **전 픽셀(`stride=1`) 사전계산 2D Radix-2 FFT(`TM_CCOEFF_NORMED`) + `512/1024` `3×3` 그리드 서브픽셀 지도 줌/팬 추적 & 3색 핀 체계 (`pa-vision/src/ocr.rs`, `pa-vision/src/map_detect.rs`, `pa-db/src/store.rs`, `pa-app/src/overlay_runtime.rs`)**: WIC 1:1 무손실 Area 디코딩, 실게임 자크 다리 확대 `score=0.872`(`1~2px` 오차, `28ms`), 좌클릭 드래그 `0ms` 실시간 추종, 92지명 OCR 앵커 폴백, 그리고 인게임 지도·상단 3D 나침반 HUD·웹 지도 공통 3색 구분(**스토리 퀘스트=초록 `#53F291` · 일일/주간/반복 퀘스트=파랑 `#53B4FF` · 내 핑=빨강 `#FF4757`**) 완성
  - **`Hunger 한글패치 - 12.23` (`한영 병기` 폴더 직독 지원) & `HA_CanonicalDictionary` 106종 전 트리 숙련 동기화 (`locres.py`, `games/hunger/data/growth_seed.json`)**: 압축 해제된 패치 폴더 직접 파싱 지원, 개인화 테이블 6종 100% 보존 상태로 `907/907` 표준 아이템 및 5계열 `106/106` 전체 숙련 노드 UE5 `StrCrc32` 매핑 완료
  - **순수 Rust 창고 스캔(`F4`/미러 보드) `?` 미인식 근본 해결 (`pa-vision/src/matcher.rs`, `pa-db/src/store.rs`, `pa-app/src/overlay_runtime.rs`)**: ① 기존 `slot.tooltips.v1`(874건)·`slot.icons.v1` 75바이트 레거시 학습 기억 통합 폴백(신규 호버 전에도 기존 학습분 즉시 인식), ② 조명/감마 불변 `6*M` 결합 특징(`0.62` BGR + `0.23` Luma 에지 + `0.15` 반대색도) + `exposure_chroma_diff` 적용, ③ 손실형 L1 상위 16개 컷오프 제거(전 템플릿 완전 대조) 및 `±2px` 서브슬롯 정렬 보정, ④ 동일 양피지 아이콘을 공유하는 제작법 도안(`ID_Rec_*`/`ID_Lore_*`)의 `📜도안` 명시 분류(모호 `?` 제거)
  - **순수 Rust `[` 키 통합 스캐너 (`pa-vision/src/growth_scan.rs`)**: `경험치` 탭 가로 다이아몬드 타임라인·맨해튼 마스크 3× 숫자 OCR·명암 분리 `현재/다음 XP` 동기화, `숙련` 해골 개요 `①②③...` 배지(호버 강조) 및 5계열 세부 타일(`0~5` 이탤릭 글리프 + 설명값 `cur→nxt` / `100%/20%=5` 2차 검증 + 좌클릭 `380ms` 자동 재스캔 + 타 계열 전환 배너), `직업` 2슬롯·`능력` 레벨 자동 스캔
  - **전 캐릭 공통 필수 코어 6종 최우선 + 5대 육성 방향성 아키타입 (`growth_seed.json`, `pa-db/src/store.rs`, `web_ui/views/growth_view.js`)**: MetaForge 검증 빌드(`n=105`, Wilson 95% 하한)와 Reddit/Steam 커뮤니티 합의를 교차해 어떤 캐릭터·방향에서도 최우선 투자하는 **공통 필수 코어 6종(`슬링 1pt · 83.9%`, `교련관 1pt · 83.0%`, `검술 1pt · 79.8%`, `안목 5pt · 75.7%`, `지구력 5pt · 77.0%`, `숨 고르기 5pt · 71.7%`)**을 전 아키타입 최상단에 배치하고, **`[파밍·탈출형]` 2종(은신·금고 탈출형 / +10칸 운반·채집 경제형) · `[전투 집중형]` 2종(근접·브루저 / 사격·화기 마크스맨) · `[생존·지속형]` 1종(조준 경보·의무 지속형)** 선택 UX 완성

### v4.2.0-native (현재 릴리즈 · 완료) · 구형 엔진 전 기능 순수 Rust 이식 완결 · 2026 `생존 메타` & `한손/양손 무기` 스위치 · `[` 외형/샤토 제작 · `WinHTTP` MetaForge · 3단계 AI 코파일럿 · `F5` 퀘스트 · `\` 라디얼 휠
- [x] **인게임 지도 내 핑 삭제·토글 & 핀 보정 리셋 (`pa-db/src/store.rs`, `pa-app/src/overlay_runtime.rs`, `pa-app/src/http_api.rs`)**: `휠클릭`/`Alt+T` 근접 토글 해제(`①..N` 자동 재번호), `Alt+B` 영구 북마크 토글, `Delete`/`Backspace`/`Alt+X` 커서 호버 1키 삭제(`source='user_bookmark'` 보호), `Alt+Shift+X` 임시 핑 전체 초기화 및 `POST /api/maps/pin-reset` 복원
- [x] **2026 커뮤니티 `생존 메타`(`기교 6~12pt` 한정 + `생존 36pt`) & 캐릭터별 `⚔ 선호 무기 맞춤 스위치` (`games/hunger/data/growth_seed.json`, `pa-db/src/store.rs`, `web_ui/views/growth_view.js`)**: `r/GOODFUNHUNGER`·MetaForge 합의 반영 6대 생존 중심 아키타입 및 선언적 `weapon_step_adapters`(`자동` / `양손 근접` / `한손 근접` / `양손 장총` / `한손 권총` / `최소 무장`) 실시간 스킬 노드 치환
- [x] **외형(스킨) 도안 & 샤토 제작대 `[` 네이티브 재료 스캔 (`pa-vision/src/cosmetic_scan.rs`, `pa-db/src/cosmetics_prof.rs`, `pa-app/src/overlay_runtime.rs`)**: 흰 `'재료 추가'` 양피지 검출 + `'◇✓'` 기투입 체크마크 마스킹 역산 + 보유/완성 스킨 `'스'` 보라 테두리 자동 해제 + 샤토 제작 기술 레벨/레시피 `Required Materials` 스캔 및 웹 `/api/cosmetics*`·`/api/professions*` 완전 연동
- [x] **순수 Rust `WinHTTP` MetaForge 저부하 수집기 & 3단계 하이브리드 AI 전술 코파일럿 (`pa-db/src/winhttp_client.rs`, `pa-db/src/metaforge_native.rs`, `pa-db/src/ai_copilot.rs`)**: `POST /api/metaforge/sync`(`robots.txt` · `≥3.5s` 간격 · `24h` `ETag/304` · Wilson 95% 합의 · 비전투 지도 9,616핀 · 개인화 테이블 6종 보존) 및 `Ctrl+K` `/api/ai/*`(3중 도메인 가드레일 · 미등록 아이템/별칭 · 생존 메타/무기 전환 · 다각도 전술 추천 · `HA_AiActionLog` 1클릭 되돌리기)
- [x] **순수 Rust `F5` 일지 & 우측 퀘스트 추적기 고속 스캐너 (`pa-vision/src/quest_scan.rs`, `pa-db/src/logistics_extra.rs`)**: `PlayAssistant.exe` 단독으로 일지(`진행`/`완료` 탭 · 시간제한 일퀘)와 필드 우측 퀘스트 추적기를 `recognize_bgr_winrt_boxes` + `HA_CanonicalDictionary` 한영 병기 분해로 즉시 동기화 및 `HA_QuestChangeLog` 1클릭 되돌리기 지원
- [x] **순수 Rust 클릭리스 6방향 라디얼 액션 휠(`\`/`MB4`/`MB5`) & 잔여 웹 물류·백업 API 전수 통합 (`pa-app/src/overlay_runtime.rs`, `pa-db/src/logistics_extra.rs`, `pa-app/src/http_api.rs`)**: 저수준 후킹 없는 ARGB 6방향 전술 휠, 창고 여유 칸 정리 계산기(`/api/stash/cleanup`), 귀환 정산 반출·정산(`/api/triage/*`), 출격 손익(`/api/economy/raids*`), 드롭 위치·스폰(`/api/items/*/locations`), 아이콘 템플릿 초기화·이전(`/api/vision/*`), 번역 롤백(`/api/translations/*`), 개인 JSON 백업(`/api/backup/*`) 및 바탕화면 아이콘 생성 완성

### v4.2.1-native (현재 릴리즈 · 완료) · 실게임 5대 버그 근본 해결 & `<10ms` (`100Hz`) 무지연 입력/비전 분리 엔진
- [x] **`F5` & 웹 `[F5 퀘스트 동기화]` 99종 전체 카탈로그·일지(`5/5`)·야외 추적기(`4/4`) OCR 복구 (`pa-vision/src/quest_scan.rs`, `games/hunger/data/quest_chains.json`)**: 웹 `ok`/`message` 응답 정합, 99종 공식 `Game.locres`·패치 별칭 35종·지도 핀 152곳·`HA_MF_Quest` 통합 `QuestScanCatalog`, 일지 좌측 카드 `76%` 분리 `p10..p99.5` 반전 `3×` OCR, 야외 추적기 흰색 획 로컬 대비 필터(`ocr_white_hud_text_lines`), `12.23` 시간제한 말머리/열린 괄호 목표 병합 오판 차단 및 반복 의뢰 자동 재활성화
- [x] **듀얼 모니터 오버레이 깜빡임 제거 · 어두운/확대 지도 자동 표시 복구 · `Alt+X` 핑 삭제 수정 (`pa-vision/src/ops.rs`, `pa-vision/src/map_detect.rs`, `pa-app/src/overlay_runtime.rs`)**: 보조 모니터 컴패니언 포커스·커서 이동 내성(`get_game_window_visibility_state` + `is_system_cursor_showing`), 런타임 `SetWindowDisplayAffinity` 토글 `0회`화, 3프레임 빈 격자 히스테리시스, 세로 일지 양피지 배제 + 어두운 숲 확대 지도 콜드 오픈(`fill >= 0.34`), `Alt+X` 기본 삭제키(`del_or_alt_x`) 교정
- [x] **캐릭터 프로필 1클릭 삭제 (`pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `web_ui/*`)**: `DELETE /api/profiles/<id>` 트랜잭션 삭제(최소 1개 프로필 보호 + 활성 자동 전환) 및 좌측 사이드바·`⚙ 설정 · 고급` 보유 프로필 관리 카드 추가
- [x] **숙련(`검술 1/1`·`민첩 3/5`) 인식·단조 영구 보존 & 원자적 `mutation_seq` 양방향 즉시 반영 (`pa-vision/src/growth_scan.rs`, `pa-db/src/store.rs`)**: 저채도 적갈색/강철색 전투 타일 중앙 솔리드 숫자(`1..5`) 판독, `[` 스캔 단조 보존(`monotonic = !shift_down`), 동일 커넥션 `mutation_seq` 기반 웹↔인게임 즉시 동기화
- [x] **`10ms`(`100Hz`) 입력·합성 스레드 & 무잠금 비전 워커 스레드 분리 (`pa-app/src/overlay_runtime.rs`)**: 틱당 SQLite 조회 `465회/초 → 0회`, 비지도 배너 OCR 스톨 `0ms`, 사용자 단축키 우선순위 큐 분리로 전 단축키 `<10ms` 즉시 반응 달성

### v4.3.0 ~ v4.3.2-native (현재 릴리즈 · 완료) · `4.2.1` + `4.3.1` 정밀 감사 전수 해결, 지도 HUD 프레임 드랍 근본 수정 & 멀티게임 단일 게이트 완결
- [x] **[P0 `#01~#08`] DB 무결성·원자적 트랜잭션·정산 멱등성·백업·멀티게임 DB 소유권 복구 및 `4.3.1` 반례 5건 봉쇄 (`pa-db`, `pa-app`, `web_ui`)**: 전 쓰기·취소(`expected_profile_id`/`expected_game_id`/`expected_revision` `409 Conflict`), 스캔 취소(`source='screen'`)와 원자적 원정 정산 취소(`POST /api/triage/undo`: 창고·가방·금고·`HA_raids` 동시 복구) 분리, `starter_catalog.repaired_v43.v1` 기반 의도적 단가 `0` 보존, 원정별 고유 UUID `settlement_id` 및 `deposit_keep_only` 잉여 가방 유지, 빈 `replace` 백업 차단 및 `HA_UserObjectiveProgress`/`HA_EquipmentChecklist`/`HA_CustomItem`/`HA_CosmeticSchema` 왕복 복원, 미소유 혼합 게임 DB 쓰기 차단 완료
- [x] **[P1 `#09~#12, #14`] `5,001`품목 고속 페이징(`2.42ms`), Overwolf식 나침반/지도 HUD 최적화 & `shift4` `64/64` (`pa-vision`, `pa-compositor`, `pa-app`)**: 지도 3레이어 타이트 바운딩 박스 `WDA_NONE(0)` + `0.10MB` 정지 게이트 + 무업로드 드래그 `MoveLayer`, 양피지 세피아 필터(무채색 회색 `0.00` 기각), 정적 어두운 화면 자동 닫힘 복구, `map_hover` 마스킹 및 `map_session_gen` 지연 폐기, 포커스 복귀 나침반 표시 보호 + 만료 페이드 + DB 무변경 위치 TTL 만료, `render_only` 연속 회전(`24°/s`) 및 `capture_only` 지도 격리, `matcher.rs` 3차 `±4px` 시프트 보정(`base/corner/shift2/shift4/dark/light` 전원 `64/64` · `novel/tint` `0/64`) 완료
- [x] **[P1 `#13, #15` & P2 `#16~#18`] 단일 팩 스모크, 스킬 현행화, 멀티게임 서버 `403`/웹 단일 게이트 및 `tarkov` 자동화 완주 E2E (`pa-db`, `pa-app`, `web_ui`, `.agents/*`)**: `--smoke-test` 단일 팩 허용, `GameSpec::supports` 서버 `403` 차단 + `web_ui/app.js` 사이드바/`switchView`/숫자키 `1–4` 단일 게이트 통합, 비캐릭터/비금고 문구 제거, `tarkov` 격리 자동 완주 E2E(`획득 → 사망 keep_in_pocket → 취소 → 탈출 → 백업/복원`) 검증 완료(실게임 PresentMon FPS 및 실제 라이브 Tarkov 실기 검증은 아래 v4.4.0 실기 항목으로 분리)

### v4.4.0-native (현재 릴리즈 · 완료) · GPU `DirectComposition + D3D11` & `DXGI Desktop Duplication` 상단 HUD 렉 근본 업그레이드 · 다층(층별) 던전 지도(입구·내부 열쇠 스폰 20곳) · 누적 다중 아이템 노드 검색 & 일괄 핑
- [x] **GPU `DirectComposition + D3D11 Flip-Model` 합성기 & `DXGI Desktop Duplication` 소형 ROI 캡처 (`pa-compositor/src/dcomp.rs`, `pa-capture/src/dxgi.rs`, `pa-app/src/overlay_runtime.rs`, `web_ui/settings_drawer.js`)**: `WS_EX_NOREDIRECTIONBITMAP` + `DXGI_SWAP_EFFECT_FLIP_DISCARD` + `Present(0, 0)`(웜 Present `p50 131µs`, GDI 자동 폴백)으로 Windows 11 Hardware MPO / Independent Flip 보존, 3D 나침반 `GDI BitBlt`를 GPU `IDXGIOutput1::DuplicateOutput` `303 KB` 부분 복사로 대체, 순수 3D 유휴 `750ms` `AutoMap` `BitBlt` 제거 및 `33ms`(~30Hz)·`2px` 페이스 캡 적용(`⚙ 설정` 및 `/api/diagnostics/hud` 실시간 백엔드 전환·계측)
- [x] **다층(층별) 던전 지도 & MetaForge + HUNGER Companion 입구·내부 열쇠 스폰 (`tools/sync_dungeon_maps.py`, `games/hunger/data/dungeon_maps.json`, `games/hunger/data/item_locations.json`, `pa-db`, `web_ui/views/quests_map_view.js`)**: 사를라 농장 `지하 납골당`(4층 · 84핀 · `Bishop's Crypt Key` 6곳), 자크 다리 `자크의 별채`(2층 · 75핀 · 9곳), 어두운 숲 `구덩이`(3층 · 52핀 · 5곳)의 층 드롭다운·`🔍 던전 확대`·MetaForge `z=3` 타일(오프라인 SVG 백업)·7종 전술 토글·`HA_ItemSpawnPoint.floor_id`/`key_spawn` 스키마 동기화
- [x] **누적 다중 아이템 노드 검색 & 다중 노드 일괄 핑 선택 바구니 (`pa-db/src/logistics_extra.rs`, `pa-app/src/http_api.rs`, `web_ui/item_locations_ui.js`, `web_ui/app.js`)**: 네이티브 `pa-db` 컨테이너 조인 스폰·밀집 핫스팟(`H1~H4`) 복구, 8색 누적 멀티 아이템 레이어(`+ 상위 3종 한번에 추가`), 개별 스폰 점·핫스팟·던전 핀 연속 선택 바구니 및 `POST /api/maps/temp-bookmarks/batch`·`/bookmarks/batch` 일괄 등록 완료

### v4.5.0 ~ v4.5.1-native (현재 릴리즈 · 완료 · 전략 청사진 Phase 1 + 실게임 안정화) · Zero-3D-Plane `Peek Mode`(`Alt+V`) · DirectComposition 휠/커서 완전 통과 · CSP-안전 `z=4` 오프라인 지하 던전 지도 · 독점 전체화면 자동 경고 · 다층 TSP 동선 & 스쿼드 공유 · 탈출/사망 시뮬레이터 · 투명성 매니페스트
- [x] **Zero-3D-Plane 3D `Peek Mode`(`Alt+V`) & `Adaptive Performance Governor` & 앱 내 HUD 자가 프로파일러 (`pa-app/src/overlay_runtime.rs`, `pa-app/src/http_api.rs`, `web_ui/settings_drawer.js`)**: `always` / `peek`(평소 평면 0개·캡처 0회 = 0.00% 손실, `Alt+V`로 `2~15초` 표시 후 자동 숨김) / `menu_only`(2D 전용) 3단 정책, 지연 스파이크 감지 시 자동 폴링 절전·복구 가버너(`CompassPerfGovernor`), 웹 5모드 A/B 원클릭 전환·JSON 복사 프로파일러 완성 (실게임 전체 창 화면에서 `Always`/`Peek` 모두 체감 프레임 드랍 0 확인)
- [x] **DirectComposition 창고 휠 스크롤·커서 완전 통과(`v4.5.1`) & 독점 전체화면 자동 감지 경고 (`pa-compositor/src/dcomp.rs`, `pa-capture/src/dxgi.rs`, `pa-app/src/overlay_runtime.rs`)**: `WS_EX_NOREDIRECTIONBITMAP | WS_EX_LAYERED | WS_EX_TRANSPARENT`(`0x082800A8`)로 GPU MPO 보존과 크로스 프로세스 `WM_MOUSEWHEEL`/`WM_SETCURSOR`/`WindowFromPoint` 통과 동시 검증 완료, `SHQueryUserNotificationState` + `DXGI_ERROR_ACCESS_LOST` 기반 독점 전체화면 자동 경고 배지 추가
- [x] **CSP-안전 오프라인 캐싱 `z=4` 고해상도 다층 지하 던전 지도 전면 개편 (`v4.5.1` · `pa-db/src/winhttp_client.rs`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `games/hunger/data/dungeon_maps.json`, `web_ui/views/quests_map_view.js`)**: 화이트리스트 기반 동종 출처 캐싱 프록시(`/api/maps/<id>/floors/<fid>/tile/<z>/<x>_<y>.webp` · SSRF 404 차단 · 첫 조회 후 100% 오프라인), 3대 던전 6개 지하 층 `z=4`(104타일) 업그레이드, 1클릭 상단 층 전환 탭·최대 `6.5×` 줌·지상 핀 숨김·층별 열쇠/금고 빠른 목록 완성
- [x] **다층 던전 연동 최단 동선 최적화 (Floor-Aware TSP) & 서버 없는 스쿼드 `PA-ROUTE:v1` 공유 코드 (`pa-db/src/logistics_extra.rs`, `pa-app/src/http_api.rs`, `web_ui/item_locations_ui.js`)**: `POST /api/maps/<id>/optimize-route` (입구 경유·층 이동 패널티 기반 Nearest-Neighbor + 2-Opt TSP + 최단 비전투 탈출구 연결 + 1클릭 HUD 경유지 적용) 및 로그인·서버 없는 Base64URL 스쿼드 공유·합산 완료
- [x] **탈출 vs 사망 리스크 시뮬레이터 (`scenario_forecast`) & 순수 Rust 금고(`safe_pocket`) 격자 분리 (`pa-db/src/logistics_extra.rs`, `pa-vision/src/grid.rs`, `web_ui/views/stash_view.js`)**: `GET /api/triage` 탈출 충족 의뢰·사망 가방 손실·금고 보존·금고 이동 최우선 추천 5종 실시간 표시 및 `detect_inventory_grids` 하단 `safe_pocket` 슬롯 분리 검출 완료
- [x] **비난독화 투명 배포 매니페스트 (`build_tools/build_native_exe.py`)**: 매 빌드 시 SHA-256·비개입·비전투·백엔드 선언을 기록한 `dist/BUILD_TRUST_MANIFEST.json` 자동 생성

### v4.6.0 ~ v4.6.1-native (현재 릴리즈 · 완료 · 패키지 A·B·C 통합 & 실사용 UX 정돈) · 1.25× 가독성 스크롤 이어붙이기 미러 보드 & `?` 1클릭 영구 학습 · 5번째 사이드바 `숙련 플래너` 독립 · 50% 컴팩트 지도 핀/노드 · 게이머 실전형 AI 전술 코파일럿
- [x] **패키지 A — 1.25× 가독성 다중 스크롤 이어붙이기 미러 보드 · `?` 실제 아이콘 1클릭 학습 · 매처 튜닝 (`pa-vision/src/matcher.rs`, `pa-db/src/store.rs`, `pa-app/src/overlay_runtime.rs`, `pa-app/src/http_api.rs`, `web_ui/views/stash_view.js`, `web_ui/styles.css`)**: 창고 1페이지(`10×9`) 한눈에 보기 + 1.25× 가독성 크기(`445→558px`, 셀 `36→45px`, `[크기: 기본/크게]`), `F4` 스크롤 페이지 행 겹침 자동 정렬·중복 제거(`stitch_scrollable_rows`), `?` 슬롯 34×34 BMP 썸네일 1클릭 검색·영구 학습(`POST /api/vision/teach-unknown`), 진성 2위 마진 호버-언호버 광원 회복(`true_margin >= 0.135, cdiff <= 15.0` · 64-shape `novel_fa = 0/64`) 및 동명 이희귀도(`아편` 희귀/영웅) 분별 완료
- [x] **패키지 B — 5계열 사각 타일 인터랙티브 커스텀 숙련 플래너 & 왼쪽 사이드바 독립 탭 (`web_ui/mastery_planner_ui.js`, `web_ui/app.js`, `web_ui/views/growth_view.js`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`)**: `숙련 플래너` 왼쪽 사이드바 5번째 독립 메뉴 분리(단축키 `5` · `capabilities.growth` 단일 게이트), `tier_row_slots` 일치 5계열 × `I–VIII` 사각 타일 UI(좌클릭 `+1`/우클릭 `-1`, Lv.10→100 순서 기록, `PA-BUILD:v1:...` 공유 코드) 및 SQLite `HA_Build`/`HA_BuildStep` 저장 즉시 인게임 `[` 숙련 오버레이 직결 완료
- [x] **패키지 C & 지도 50% 컴팩트 정돈 (`pa-db/src/ai_copilot.rs`, `pa-app/src/http_api.rs`, `web_ui/ai_command_modal.js`, `web_ui/views/quests_map_view.js`, `web_ui/item_locations_ui.js`, `web_ui/styles.css`)**: 자연어 커스텀 숙련 트리 자동 조립(`save_custom_mastery_build`)·원정 맵 다층 TSP 최적 동선 HUD 자동 세팅(`optimize_and_apply_raid_route` · 1클릭 되돌리기 포함), 무료 웹 AI 1클릭 컨텍스트 팩(`POST /api/ai/context-pack`), 3개 탭 제로 타이핑 `✦ AI` 버튼, 지도 핀/노드/핫스팟 50% 축소(`28→14px`, `24→12px`, `16→8px`, `11→6px`) 및 접이식 보조 필터 정돈 완료

### v4.7.0 ~ v4.7.2-native (현재 릴리즈 · 완료 · 공개 배포 + 908종 즉시 내장 + QHD/울트라와이드/4K 전 서브시스템 전수 감사 완결)
- [x] **QHD(`2560×1440`) · 울트라와이드(`3440×1440`) · 4K(`3840×2160`) · 16:10 전 서브시스템 전수 보강 (`v4.7.2` · `compass.rs`, `map_detect.rs`, `grid.rs`, `quest_scan.rs`, `growth_scan.rs`, `overlay_runtime.rs`)**: 나침반 4K `strip_h <= 260`·두꺼운 가로선 `off=2..5px`·영문(`N..NW`) 폴백, 지도 QHD/4K 빨간 화살표 면적 상한 보정, 가방 랜드마크 `step_by(2)` 위상 누락 해소, 호버 카드·전체 슬롯 태그·나침반 알약·라디얼 휠 비례 스케일링 및 `F5` OCR `<=2200px` 최적화 완료(`33/33` Rust 릴리스 테스트 통과)
- [x] **신규 설치 908종 전체 마스터 카탈로그 내장 & v4.7.0 자동 무파괴 업그레이드 (`v4.7.1` · `games/hunger/data/starter_items.json`, `pa-db/src/store.rs`)**: 신규 설치 시 24종만 로드되던 제한을 해소해 908종(시세 863종 · 퀘스트 127종 · 별칭 907종)을 즉시 내장하고, 기존 v4.7.0 사용자 DB도 개인 데이터·수정 가격 보존 상태로 24→908종 자동 확장 완료
- [x] **QHD(`2560×1440`) · 울트라와이드(`3440×1440`) · 4K(`3840×2160`) UI 스케일링 & 3단계 호버 OCR 폴백 (`v4.7.1` · `pa-vision/src/grid.rs`, `pa-app/src/overlay_runtime.rs`)**: UE5 `ShortestSide` 스케일, 해상도 비례 호버 캡처 ROI, 3px 테두리 팽창/`±2px` 슬롯 허용치, `1× ko → 2× ko → en-US` 3단계 호버 OCR 폴백 및 OBS/녹화 `capture_visible` 토글 실배선 완료(합성 QHD/울트라와이드/4K 단위 검증 완료 · 실제 QHD 모니터 라이브 확인 대기)
- [x] **전 화면 엑셀식 테두리 드래그 레이아웃 리사이징 (`web_ui/layout_resizer.js`, `styles.css`, `app.js`, 5개 탭 뷰)**: 좌측 사이드바·출격 브리핑·창고 미러 보드 카드(셀 비례 확대/축소)·퀘스트/지도·캐릭터/성장·숙련 플래너 경계선 드래그 조절, `localStorage` 영구 저장, 더블클릭/`↺ 화면 크기 초기화` 복구 완료
- [x] **상단 나침반 HUD 60 FPS 업그레이드 & 중간 사라짐 해소 (`pa-app/src/overlay_runtime.rs`)**: `CompassPerfGovernor` `32ms/16ms(60Hz)` 상향, `8ms` 슬립·`1px` 정밀 이동·보간 가속, 시야 밖(`>72°`) 좌/우 엣지 방향 화살표(`◀/▶`) 상시 유지 및 역광/하늘 `3.8초` 홀드 완료(실게임 육안 60 FPS 체감은 라이브 확인 대상)
- [x] **일반 사용자 깔끔 설정 + 숨겨진 개발자 모드 (`web_ui/settings_drawer.js`, `layout_resizer.js`, `pa-app/src/http_api.rs`)**: 그래픽·캡처·가버너·`µs` 프로파일러·A/B 모드·프리플라이트·`F3` 수집기·`item_id` 이전 UI를 숨기고 버전 `5회 클릭`/`Ctrl+Shift+D` 비밀 해제로 격리, 선택형 `🌐 최신 버전 확인`(`GET /api/system/check-update` 경로 검증 `400` 차단 포함) 추가 완료
- [x] **기억된 창고 재고 기반 교체/폐기 판정 & 외형·직업 재료 감사 버그 4건 수정 (`pa-db/src/recommend.rs`, `cosmetics_prof.rs`, `store.rs`, `logistics_extra.rs`, `pa-app/src/overlay_runtime.rs`, `http_api.rs`)**: 호버 카드·웹 상세 `evaluate_full_bag_swap` 가방 꽉 참 교체 추천 연결, 미래퀘↔외형 창고 중복 차감 해소, 금고(`safe_pocket`) 보유량 합산 복구, 장착 직업 재료 `protected_qty` 반영 및 외형 재료 금고 이동 추천 가중치 반영 완료
- [x] **개인정보 자동 감사 공개 배포팩 (`build_tools/build_native_exe.py`)**: `dist/PlayAssistant_v4.7.0_Release.zip`(`6.96 MB`, `PlayAssistant_Native_Setup.exe` + `PlayAssistant.exe` + `BUILD_TRUST_MANIFEST.json` + 일반인용 `사용설명서.txt` 4파일) 자동 빌드 및 개인 파일 유입 차단 검증 완료

### v4.8.0 ~ v4.8.30-native (현재 로컬 후보 · 완료[실게임 HUD 미검증 분리] · 단일 버전 원천/`release_build_id`/원자적 설치 검증 · 매입가 트랜잭션 검증[`6/6`] · 상단 HUD 6~25번째 주 핀 후보 포함 & 삭제 보존 · 읽기 전용 층 목록 타 지도 공유 검증 & Grapheme 절단[`25/25`] · 손상 지하 타일 실제 WebP 디코딩 복구 · 6종 전 해상도 지도 가시성 · 4개국어[`KO/EN/ZH-CN/JA`] API·라이브 DOM 누수 `0건` · 샤토 5인 상인 평판[`I~V단계`] · 9,100+개 맵핀 `0.00px` 크롭 보정 · `GdiSpritePoolLayer` + `DXGI Hold` 무렉 HUD · `Live Bag First` · 포트 `39421`)
- [x] **배포 파일 식별 일치(`release_build_id`), 매입가 실제 DB 저장 검증(`6/6`), 상단 HUD 5후보 내 6~25번째 주 핀 포함·삭제 보존, 타 지도 읽기 전용 층 검증·유니코드 Grapheme 절단(`25/25`), 손상 지하 타일 실제 WebP 디코딩 단건 복구, 6종 전 해상도 지도 가시성 확보, 대시보드 경량 조회 및 4개국어 API·라이브 DOM 누수 `0건` 완결 (`v4.8.30` · `VERSION`, `pa-db/{build.rs,src/logistics_extra.rs,src/store.rs}`, `pa-vision/src/ocr.rs`, `pa-app/{build.rs,src/http_api.rs,src/overlay_runtime.rs}`, `build_tools/{build_native_exe.py,installer_bootstrap.cs}`, `tools/build_4lang_dictionary.py`, `games/hunger/data/*.json`, `web_ui/*`)**: 루트 `VERSION` 단일 원천·`release_build_id` 전파·독립 스테이징(`--no-setup` 격리)·Setup 원자적 스테이징/해시 재검증/롤백/소유 확인 종료·시맨틱 버전/빌드 ID 비교, `record_trader_quote` `SAVEPOINT`+영향 행 `1`+재조회 검증(`ABORT`/`IGNORE` `500`·revision 보존), 고정 5후보 내 6~25번째 주 핀 포함 및 타 핀 삭제 시 생존 주 핀 `temp_id` 보존, 활성 지도 무변경 `GET /api/maps/{id}/floors` 타 지도 공유 검증 및 `Intl.Segmenter` 안전 절단(`25/25`+경계 `5/5`), WIC 실제 WebP 비트스트림 디코딩 손상 타일 차단(`502 no-store`)·단건 `?retry=` 복구, `1280`~`2560` 6종 전 화면 지도 가시 높이 기준 충족·수동 접기 보존, `?view=dashboard` 경량 조회(`quests` P50 `-62.1%`)·독립 데스크톱 3쌍 교차 모의 HUD `MOCK_ONLY_PASS` 및 4개국어 전 API·전 화면 라이브 DOM 누수 `0건` 검증 완료(91/91 Rust + 40/40 Python/C#/Phase C 통과 · 상단 HUD 실게임 60초 3쌍 CapFrameX 비교는 `실게임 HUD 미검증 · 정식 배포 보류` 분리)
- [x] **4개국어(`KO / EN / ZH-CN / JA`) 통합 정규 데이터 딕셔너리(`HA_CanonicalDictionary` 1,680건 · `name_zh`/`name_ja` 스키마 확장) 완비 · 퀘스트 카드 요구 품목 `ID_*` 원시 코드 노출 해결 · 한글 음절 경계 RegExp 부분 치환 오염(`Save고` / `Locked문`) 제거 & 전 도메인 웹/인게임 오버레이 비한국어 한글 누수 `0건` 달성 (`v4.8.29` · `Database/00_HungerAssistant_Schema_Master.sql`, `core/canonical_dictionary.py`, `tools/build_4lang_dictionary.py`, `games/hunger/data/{i18n_dictionary.json,starter_items.json,quest_chains.json,map_guides.json,quest_tips.json,dungeon_maps.json,growth_seed.json,profession_and_cosmetics.json,item_locations.json}`, `pa-db`, `pa-app`, `web_ui/*`)**: `GET /api/quests` 요구 품목 4개국어 명칭 직렬화 통합(`0` `ID_*` 노출), `web_ui/i18n.js` 한글 음절 경계 사전 컴파일 정규식(`COMPILED_PHRASES`) 및 `PATTERN_RULES` 도입, 908품목·99퀘스트(5의뢰인·6체인·65공략팁·203핀)·206드롭처(`source_i18n` 및 개별 검색 칩)·3원정지도/9던전층(`Surface/地面/地上`~지하 각 층)/1,193전술핀·5계열 106숙련(명칭+요약+필수코어 6+무기스위치+아키타입)·9직업/5등급/22제작법·195외형 전 도메인 웹 대시보드 및 인게임 오버레이(`상단 나침반`·`M 지도`·`[ 성장/외형`·`호버 카드`) 4개국어 E2E 한글 누수 `0건` 검증 완료
- [x] **배포 직전 전 계층 심층 감사 · 핫패스 병목 최적화 · 상단 나침반 HUD 탈출핀(`◇↗ ###M`) 삼각측량 정밀화 & 1-Euro 민감도/히스테리시스 보정 · 기능 간 상태 충돌 해소 · 퀘스트 체인 DAG/핀/단건 리셋 수정 · 샤토 5인 상인 평판(`I~V단계`) 매입가 연동 & 4개국어 완전 동기화 (`v4.8.28` · `games/hunger/{game_spec.json,data/*.json}`, `pa-capture`, `pa-compositor`, `pa-vision`, `pa-db`, `pa-app`, `web_ui/*`)**: DXGI 최신 슬롯 우선 조회(`0` 파이프라인 지연), 물리적 `580px` 헤어라인 일치(`CANON_PX_PER_DEG = 2.7718`), 크롭 이방성(`(cw/4096, ch/4096)`) 탈출구 보정·`1200ms` 패시브 비콘 추적·미확인 맵 2비콘 자동 식별, 3표본 방향 일관성($c_k$) 1-Euro 필터 및 슈미트 히스테리시스, 수동 `]` 지도 자동 닫힘·툴팁 가림 빈 가방 슬롯 포화 오발동 차단·`F6` 숨김 토스트/`Alt+/` 도움말·`[` `14s` 잠금 해제·`21:9`/`32:9` 울트라와이드 보정·개발자 모드 해제 `"full"` 자동 복원, 네이티브 스토리 DAG(48/47) 선행 자동 완료·단건 `quest_keys` 리셋 버그 수정·한/영 이중 태그 중복 제거·5개 퀘스트 ID 통합 및 `Still Alive` 핀 추가(`203곳`), 선언적 5인 상인 평판(`I~V` `×1.00~×1.20` + `80%~120%` 주기 변동폭) 전 계층 실시간 연동, `Arc<EvalSharedContext>` 캐시(`5,001`품목 `<15ms`)·4-워커 무잠금 정적 HTTP 풀·`0`-할당 `GlyphMaskCache` LRU·스레드 로컬 WinRT `OcrEngine`·`--map-pin-scale` `O(1)` 지도 줌/팬 및 4개국어(`KO/EN/ZH-CN/JA`) 전체 번역 완료(87/87 Rust + 29/29 Python/C#/Phase C + 4팩 스모크 + 포트 `39421` 라이브 검증 통과)
- [x] **HUNGER Companion ∪ MetaForge 전술 지도 핀 1,187곳 전면 통합 및 명명 월드 바닥 도안·전설무기 76종 아이템 위치 검색 직결 (`v4.8.26` · `tools/sync_dungeon_maps.py`, `games/hunger/data/{dungeon_maps.json,item_locations.json}`, `pa-db/src/logistics_extra.rs`, `pa-app/src/overlay_runtime.rs`, `web_ui/{views/quests_map_view.js,item_locations_ui.js,i18n.js}`)**: 탈출구 비행선 `38곳`·레이드 시작 스폰 `50곳`·지상/지하 전체 잠금문 `78곳` 및 열쇠 금고/무기고/장부 책상 `161곳`·바닥 고정/도안 루즈 스폰 `341곳`(컴패니언 미표기 MetaForge 전용 `19곳` 포함 + 명명 품목 `76종` `99곳` `HA_ItemSpawnPoint` 무파괴 자동 보강)·위험 함정 `180곳`·지상/지하 파괴 지름길 `136곳`·MetaForge 전용 타오르는 모닥불 `6곳`/사다리/추출자 은닉처 통합, 인게임 `M` 지도 `Alt+G` 10단계 전술 순환 및 웹 15종 층별 전술 마커 필터·4개국어 번역 완료
- [x] **경로·표시 신뢰성 회복, `1366×768` 소형 창 지도 가시성, 보스런 트랜잭션 동기화 및 4개국어 정규 데이터 딕셔너리 완비 (`v4.8.29` · `pa-db/src/{logistics_extra.rs,store.rs}`, `pa-app/src/{http_api.rs,main.rs,overlay_runtime.rs}`, `web_ui/{api.js,app.js,i18n.js,item_locations_ui.js,styles.css,views/quests_map_view.js,views/stash_view.js}`, `build_tools/build_native_exe.py`)**: 상단 나침반 HUD 무끊김 경로(`GdiSpritePoolLayer` + `DXGI Hold` + `1-Euro`) 보존, 다층 지상↔지하 경로 계산·음수 `ny`·출발점 층·`24곳` 원자적 검증(`check_routes.py` `3/16 → 16/16 PASS`), `PA-ROUTE:v1:` 스쿼드 공유/바구니/임시 핀 층·개수 왕복 보존, 보스런 `set_preset` SQLite 쓰기 검증 및 오류 주입 허위 성공 `0건`, `1366×768` 초기 지도 가시 높이 `0px → 442.22 CSS px`(FHD 기본 펼침 유지), 기록 매입가↔평판 기준 예상가 출처 분리·지하 타일 재시도 배너·`Live Bag First` 선택 스캔 사용설명서·4개국어 의뢰 재료 `ID_*` 노출 `0건` 완료(88/88 Rust + 38/38 Python/JS/Phase C + 격리 브라우저 검증 통과 · 상단 HUD 실게임 CapFrameX 비교는 `실게임 미검증` 분리)
- [x] **HUNGER Companion(`EA 1.0 52423`) 3개 원정 맵 61곳 보스런(`Boss Run`) 지상·지하 다층 스폰 좌표 및 보스 전리품 5종 통합 (`v4.8.25` · `tools/sync_dungeon_maps.py`, `games/hunger/data/{dungeon_maps.json,item_locations.json}`, `pa-db/src/logistics_extra.rs`, `pa-app/src/overlay_runtime.rs`, `web_ui/{views/quests_map_view.js,item_locations_ui.js,i18n.js}`)**: 사를라 농장 `23곳`(지상 `14` + 지하 납골당 상층 `1` + 중층 `8`)·자크 다리 `19곳`(지상 `14` + 자크의 망상 `5`)·어두운 숲 `19곳`(지상 `13` + 구덩이 상층 `4` + 하층 `2`) 총 `61곳` 보스 스폰과 전리품 5종(`야수의 발`·`침흘리개의 턱`·`역청피부의 발`·`창백한 귀부인의 눈`·`야수의 대퇴골 - 곤봉`) 시드 동기화, 기존 사용자 DB 무파괴 자동 보강, 인게임 `M` 지도 `Alt+G` `보스 스폰` 프리셋(지상 크림슨 `#FF5A6E`/지하 보라 `#E879F9` + 황금 코어 이중 마커, `1.0×` 지명 라벨, 호버 확률·드롭 카드, `휠클릭`/`Alt+T` 60 FPS 상단 나침반 직결) 및 웹 `퀘스트 & 지도` `[💀 보스런]` 토글·`[🧭 현재 층 보스 N곳 동선 담기]` 최단 TSP 루트·4개국어 번역 완료(비전투·무개입 정적 좌표 안내 전용 · 84/84 Rust + 28/28 Python/C#/Phase C 통과)
- [x] **선언적 3단 화폐 단위 환산(`100동 = 1실`, `100실 = 1금` → `1금 = 10,000동`) 및 금·실·동 단위별 고유 색상 렌더링 (`v4.8.24` · `games/hunger/game_spec.json`, `pa-db/src/{game_pack.rs,recommend.rs,store.rs}`, `pa-compositor/src/canvas.rs`, `pa-app/src/overlay_runtime.rs`, `core/{game_spec.py,recommendation.py}`, `web_ui/{i18n.js,styles.css,app.js,views/*}`)**: `CurrencyTierSpec` 데이터 주도 3단 분리(`0`단위 자동 생략, 음수/단위 경계 가드, 자연어 AI 파서 호환, 타르코프 `₽` 비계층 보존), 인게임 오버레이 `GlyphMaskCache::draw_spans_outlined` 2-패스 외곽선 멀티 컬러 렌더러(`#FFD24D` 금 / `#DCE6F2` 실 / `#E08B58` 동) 및 웹 UI 전 탭 4개국어(`동/실/금`, `c/s/g`, `铜/银/金`, `銅/銀/金`) 동시 적용 완료
- [x] **3개 원정 지도·지하 6층 9,100+개 전체 맵핀 픽셀 단위 전수조사 및 `0.00px` 크롭 정밀 보정 (`v4.8.27` · `tools/{sync_dungeon_maps.py,sync_companion_item_locations.py,audit_and_fix_map_guides.py}`, `games/hunger/data/{dungeon_maps.json,item_locations.json,map_guides.json}`, `pa-db/src/{logistics_extra.rs,store.rs,metaforge_native.rs}`, `web_ui/{styles.css,views/quests_map_view.js}`)**: 양대 사이트 `4096×4096`↔여백 제거 기준 지도 2D NCC 정합(`89패치 최대 잔차 0.00px`) 및 웹 `object-fit: cover` 좌우 잘림 제거, 자크의 별채 북부 음수 좌표 `z=4` 타일 8장(`4/4_-2..7_-1.webp`) & 북부 핀 32곳/채집 14곳 복원, 구덩이 야외 분화구(`camp`, `Z > 1750`)↔지하 갱도 층 분리, 비행선 탈출구 38곳(`최대 오차 0.001m`)·퀘스트 핀 202곳(`>2m` 오차 `0건`)·전술 핀 1,193곳·아이템 스폰 7,730곳(지하 층 태그 711곳) 전수 보정 및 기존 사용자 DB 마스터 스폰 무손실 자동 갱신 완료(9장 실타일 합성 시각 검수 통과)
- [x] **`M`·`Esc` 지도 종료 상태 머신, 상단 HUD 단조 기한(`next_present_due_at`) 갱신 스케줄러, 귀환 정산 5대 보호품 전 경로 차단(`520 → 0종`), 48종 체인 `summary_ko` 및 4개국어 문장 카탈로그·오버레이 현지화 단일화 (`v4.8.32` · `pa-capture`, `pa-compositor`, `pa-vision`, `pa-db`, `pa-app/{build.rs,src/*}`, `games/hunger/data/*.json`, `web_ui/{ui_messages.json,i18n.js,app.js,views/*}`, `tools/{score_pairs.py,Read-HudSample.ps1,validate_i18n.py}`)**: `Closed → Probing → Open → Closing → Closed` 상태 머신으로 `M`/`Esc` 즉시 2D 지도 3층만 숨김(3D 상단 길안내·핀 보존, 커서 잔류 재오픈·지연 응답 차단), `14ms` 강제 고정 없이 단조 기한 스케줄링으로 격리 데스크톱 모의 회전 중앙값 `26.31 → 50.68 Hz`(제한 건너뜀 `417 → 29`, `render_static` `1프레임/0이동`, `GdiSpritePoolLayer` + `DXGI Hold` 보존) 달성 및 `40~60초` 급회전 채점기 추가, 908종 전수 시험에서 보호품 `688종` 정산·정리·교체 노출 `0건`, 48종 `summary_ko` 완비(`48 → 0` 영어 노출), `ui.language.v1` `SAVEPOINT` 트랜잭션/롤백, 95개 4개국어 문장 카탈로그 컴파일 검증 및 `121/121` 오버레이 핀 4개국어 일치 완료(96/96 Rust + 20/20 Phase C/B2 + 헤드리스 Chrome CDP 통과 · 실게임 CapFrameX 60초 3쌍 비교는 `실게임 미검증` 분리)
- [x] **저가치 처분·가방 버리기/교체 추천 5대 필수 품목군 무설정 자동 제외 (`v4.8.31` · `games/hunger/game_spec.json`, `pa-db/src/{game_pack.rs,recommend.rs,store.rs,logistics_extra.rs}`, `web_ui/{views/stash_view.js,i18n.js}`)**: 별도 제외 목록 설정 부담 없이 탄약(`Ammunition`), 회복·의료품(`Medicine`), 수리·방어 도구(`ArmorPatches`·`Tools`), 미수락 일일·반복 의뢰 포함 전체 퀘스트 품목, 미장착 직업 포함 전체 제작·정제·외형 재료 및 도안(`Recipes`), 기준가 미확인(`0동`) 품목을 인게임 가방 `버리기 1순위`/`⇄ 교체` 희생 후보 및 창고 `안전 정리 추천`에서 자동 제외하고 4개국어(`KO/EN/ZH-CN/JA`) 보호 사유를 동기화 완료(92/92 Rust + 37/37 Python/C# + Phase C E2E 통과)
- [x] **HUNGER Companion ∪ MetaForge 지상·지하 전술 지도 핀 1,187곳 전면 통합 및 보스런 61곳·3단 금/실/동 화폐 색상 렌더링 (`v4.8.24~v4.8.26` · `games/hunger/{game_spec.json,data/dungeon_maps.json,data/item_locations.json}`, `pa-compositor/src/canvas.rs`, `pa-db/src/{game_pack.rs,logistics_extra.rs}`, `pa-app/src/overlay_runtime.rs`, `web_ui/*`)**: 탈출구 38곳·시작 스폰 50곳·잠금문 78곳·열쇠 금고/무기고 161곳·바닥 고정 도안/전설무기 341곳(명명 76종 아이템 위치 검색 직결)·위험 함정·파괴 지름길·모닥불·보스 스폰 61곳(보스 전리품 5종) 통합 및 `100동=1실 · 100실=1금` 동전 금속 색상 렌더링 완료
- [x] **상단 나침반 HUD `render_only` 프레임 드랍 근본 해결 (`v4.8.23` · `pa-compositor/src/{gdi_pool.rs,dcomp.rs,lib.rs}`, `pa-capture/src/dxgi.rs`, `pa-app/src/overlay_runtime.rs`)**: 98% GPU 포화(비-HAGS DX12) 환경의 제2 D3D11/DirectComposition 디바이스 경합을 제거한 Zero-D3D11/Zero-DComp `GdiSpritePoolLayer`(`BeginDeferWindowPos` 회전 중 0-업로드) 기본 승격, `DXGI BeforeNextAcquire`(`dxgi_duplication_hold`) 기본 승격, `PA_OverlayWindowCls` 및 `MsgWaitForMultipleObjectsEx` 이벤트 기반 UI 루프 적용 완료(실게임 체감 개선 확인 · CapFrameX 3쌍 정량 재측정 대기)
- [x] **인게임 `M` 지도 채집·자원 노드 오버레이 (`v4.8.22` · `pa-db/src/{logistics_extra.rs,store.rs}`, `pa-app/src/{overlay_runtime.rs,http_api.rs}`, `web_ui/{item_locations_ui.js,views/quests_map_view.js}`)**: `Alt+G` 프리셋 순환, 줌 연동 겹침 방지 라벨, 호버 상세 & `휠클릭`/`Alt+T` 상단 나침반 스냅, `Alt+Shift+B` 영구 채집 북마크(`❖`) 및 웹 아이템 위치 검색 양방향 실시간 연동 완료
- [x] **`v4.8.18` 독립 리뷰 후속 안정화: 안전 주머니 신뢰도 관리 · 개인 목표/잠금 보유 보호↔추가 획득 분리 · 레거시 창고 DB 신뢰도 판정 보완 (`v4.8.20` · `docs/validation/v4.8.20/README.md`, `pa-db/src/{recommend.rs,store.rs,logistics_extra.rs,lib.rs}`, `pa-app/src/overlay_runtime.rs`)**: `LiveSafePocketObservation` 및 `compute_item_safe_pocket_confidence`로 실시간 인식 실패(`None`/`ItemUnidentified`)·확정 `0개`(`empty_confirmed`)·수량 OCR 불확실(`QuantityUncertain`)·과거 기록(`StaleSyncRecord`)을 분리해 과거 금고 기록으로 획득 추천 제거 및 필수품 보호 해제 차단(`T26`·`T31`), `priority_rank_for_swap()`에서 목표 미달(`personal_target_missing > 0`)에만 획득 우선순위(`80`)를 부여하도록 보유 보호와 신규 획득을 분리(`4/5` `T27` · `5/5` `T28` · `6/5` 잉여 1개만 처분 `T29` · 개인 잠금 `T32`), 동기화 메타데이터 없는 구버전 창고 DB 행을 무삭제 참고 보존(`StaleSyncRecord`) 후 명시적 동기화 시 `TrustedRecentSync` 복원(`T30`) 완료(신규 `T26`~`T32` 수정 전 `0/7` 실패 → 수정 후 `7/7` 통과 + 기존 `T01`~`T25` 재실행 통과 + 16/16 Python/C#/온보딩 통과 · 집 게이밍 PC `build_native_exe.py` 패키징 및 실게임 PresentMon A/B 미실행 분리)
- [x] **초기 창·게임 선택 허브·설치 마법사 여유 레이아웃 확장 및 퀵 셋업 한글패치 자동 감지 파일 가시화·1클릭 교체 (`v4.8.19` · `pa-app/src/{main.rs,http_api.rs}`, `pa-db/src/{locres_native.rs,store.rs,logistics_extra.rs}`, `build_tools/installer_bootstrap.cs`, `core/{launch_hub_tk.py,onboarding.py,api_platform_mixin.py,api_service.py}`, `web_ui/{styles.css,app.js,i18n.js,views/briefing_view.js}`)**: 모니터·작업표시줄 인식 초기 창(`1380×920` 안전 클램핑), 웹 게임 선택 안전 허브(`940px`, 하단 `flex-shrink: 0` 고정), 데스크톱 게임 선택 허브(`880×700`, `footer` 선패킹), 단일 파일 설치 마법사(`660×624`, DPI 폰트 비례 보정, 하단 버튼 `42px`·여백 `32px`)로 하단 잘림 제거, 신규 설치 퀵 셋업 기본 표시(`onboarding.dismissed.v1 = "0"`) + 상단 `⚙ 초기 설정 · 한패 확인` 재열기 버튼, 자동 감지/업로드 시 실제 선택된 파일명·전체 경로·ZIP 내부 엔트리·적용 요약(또는 실패 사유) 카드 내 상시 표시 및 감지 후보 드롭다운(`[이 파일로 변경]`)·번역판 모드·직접 파일 선택 1클릭 교체 완료(69/69 Rust 릴리스 + 16/16 Python/C#/온보딩 + 6/6 ES 모듈 검증 통과 · 집 게이밍 PC `build_native_exe.py` 패키징 확인 대상)
- [x] **안정성 개선 및 `Live Bag First` 재고 판단 체계 확립 (`v4.8.18` · `AGENTS.md`, `docs/validation/v4.8.18/README.md`, `pa-vision/src/grid.rs`, `pa-db/src/{recommend.rs,store.rs,logistics_extra.rs,cosmetics_prof.rs}`, `pa-app/src/overlay_runtime.rs`)**: 창고 미스캔 상태에서도 실시간 화면 가방(`Live Bag`, 과거 DB `bag` 대체·중복 합산 `0`)과 안전 주머니만으로 획득·퀘스트(`Q!` `◤+`)·보호·교체 추천 100% 완결 동작, 레이드 전환·퀘스트 완료·외형 제작 이벤트 기반 `StockConfidence` 6상태 분리(`StaleSyncRecord`로 인한 획득 추천 누락·가방 필수품 처분 유도 차단, 참고 창고/시각은 `Alt` 상세 카드 전용 표시), 4종 불확실성(창고 미스캔 / 가방 슬롯 미식별 `?` 단독 제외 / `read_slot_quantity_with_uncertainty` 스택 수량 미판독 처분·가짜 이익 차단 / 퀘스트 요구량 미상 가짜 `+1` 차단) 독립 처리, 단일·복수·부분 스택 합치기 정밀 용량·가치 계산(`T17`·`T18`), `LiveInventoryOverlayCoordinator`(`bag_revision`, `session_gen`, `job_seq`) 기반 정지 커서 즉시 재평가·비동기 역전 폐기·정지 화면 `1.8s` 실격자 재검증·`0ms` `swap_focus` 잔상 제거·동일 슬롯 `full_slot` 재업로드 `0 B` 억제 및 산술 추정값/자동화 벤치마크/실게임 미측정 3계층 분리 문서화 완료(68/68 Rust 릴리스[`T01`~`T25` 전수 통과] + 12/12 Python/C#/Node 테스트 통과 · 집 게이밍 PC `build_native_exe.py`, 71장 원본 이미지 재실행 및 실게임 PresentMon A/B 확인 대상)
- [x] **`PlayAssistant-4.8.20-HUD` 상단 HUD 프레임 드랍 원인 분리·계측 정밀화 패키지 (`v4.8.21` · `pa-capture/src/{dxgi.rs,lib.rs}`, `pa-compositor/src/{dcomp.rs,lib.rs}`, `pa-vision/src/compass.rs`, `pa-app/src/{overlay_runtime.rs,http_api.rs}`, `web_ui/settings_drawer.js`, `tools/record_hud_diag.py`)**: Microsoft 권장 지연 `ReleaseFrame`(`dxgi_duplication_hold` · 유휴 `<=200ms`/`reset`/`Drop` 즉시 해제) 및 하위 단계(`dxgi_acquire_only`/`dxgi_copy_no_map`/`gdi_bitblt`/`gdi_window_dc`) 분리, `dcomp_layered`(`WS_EX_LAYERED`)·정적 평면(`render_static`)·`DComp Commit` 독립 카운터 추가, `detect_only` 모드 및 탈출 비콘/극좌표 보정 독립 스위치 + 적분영상/무분기 SIMD 최적화, 렌더·제출 중복 집계 제거 및 `job_seq` 단조 1회 집계 기반 `P50/P95/P99`/E2E 계측, 속도 적응형 방위 보간(`90%` 응답 `~89ms → ~35ms`) 완료(실게임 CapFrameX 4단계 원인 분리 측정 대기)
- [x] **`v4.8.18` 독립 리뷰 후속 안정화 (`v4.8.19~v4.8.20` · `pa-db/src/{recommend.rs,store.rs,locres_native.rs}`, `pa-app/src/{overlay_runtime.rs,http_api.rs,main.rs}`, `web_ui/*`, `build_tools/installer_bootstrap.cs`)**: 안전 주머니(`Safe Pocket`) 신뢰도·수량 OCR 불확실성 종단 관리(`T26`·`T31`), 개인 목표·잠금 보유 보호↔외부 추가 획득 우선순위 분리(`T27`~`T29`, `T32`), 레거시 창고 DB 보수적 신뢰도 판정(`T30`), 설치 창/게임 허브 여유 레이아웃(`660×624`) 및 퀵 셋업 선택 한패 파일·경로 상시 표시 완료
- [x] **Minimal UX & Context-Aware Overlay 전면 개편 (`v4.8.17` · `AGENTS.md`, `docs/v4.8.17_MINIMAL_UX_PLAN.md`, `docs/validation/v4.8.17/README.md`, `games/hunger/game_spec.json`, `pa-compositor/src/canvas.rs`, `pa-db/src/{game_pack.rs,recommend.rs,store.rs}`, `pa-app/src/{http_api.rs,overlay_runtime.rs}`, `core/api_service.py`, `web_ui/*`)**: 10대 정식 UX·엔진 원칙 명문화, 기본 4면 사각형 슬롯 테두리 제거 → 좌상단 행동 코너 마커(`◤+`/`◤!`/자물쇠, 원본 UI 비침범 `0px`) & `full_slot` 호버 분리·타이트 BBox 업로드(`-99.74%`), 가방 포화 `100%` 외부 아이템 호버 시 배경 마커 `SW_HIDE` + 획득 1칸/교체 후보 1칸(`⇄` `#D99559`, 구조화 `slot_index`, `quest_ready` 가방 잔여 수량 보호, `260ms` 스윕 유예) Focus Mode, `compact_verdict` 실배선 복구 및 1~2줄 초소형 호버 카드(FHD `28px`/`46px`) + `Alt` 홀드 상세 확장(추가 캡처/OCR `0회`), 상시 좌상단 배너 기본 숨김(`Alt+/` 홀드 도움말) & 독립 `toast_hud` 분리, 나침반 `[일일] [일일]` 중복 접두사 제거·우선 목표 1개 히스테리시스 집중·영구 북마크 기본 숨김, `#181713` 저채도 중세 디자인 토큰(`UiThemeSpec`), `Minimal`/`Smart`(신규 기본)/`Detailed`(기존 DB 100% 보존 + 원클릭 전환 배너) 3프리셋 및 웹 미러보드 `"neutral"` 배지/원색 테두리 제거 완료(62/62 Rust 릴리스 + 12/12 Python/C#/Node 테스트 통과 · 집 게이밍 PC `build_native_exe.py` 및 실게임 PresentMon A/B 확인 대상)
- [x] **`v4.8.15` 감사 결함(P0/P1) 전수 해결: 방위·위치·축척 3계층 완전 분리 & 우상단 `M-지도확인필요` 단발 글자 알림 (`v4.8.16` · `pa-app/src/{overlay_runtime.rs,http_api.rs}`, `pa-db/src/{store.rs,logistics_extra.rs}`)**: 플레이어 횡이동(`20m East`)↔카메라 회전 시차 분리(`cardinal_direct` 전용 위치·축척 추정 + `<=0.60s / <=2.0°` 물리적 시차 한계 + 1:1 이분 트랙 갱신), 단일 비콘 축척 DB 저장 금지·구형 `.v1` 키 정리·동일 프레임 다중 비콘 5표본 수렴 `.v2` 축척 보정기(`60s` 쓰기 제한 + 초기화 API), 초기 축척(`1000m`) 편향 제거로 38개 실좌표 `2,111`쌍 오매칭 `0건(0.00%)` 달성, `<=0.85s` 동시성·`<=1.2s` 거리 독립 TTL·`40m+` 점프 3회 격리·동일 맵 재진입(`>=25s`) 초기화, 불확실 데이터 미표시 + 우상단 `M-지도확인필요` 4.5초 글자 알림 및 현재 판 개방 확인 탈출구 우선 경로 추천 완료(59/59 Rust 릴리스 테스트 통과)
- [x] **상단 나침반 HUD 탈출구 표식(`◇↗`)·거리(`###M`)·캐럿(`^`) 연동 360° 자이로 방위 고정 & 실시간 극좌표 내 위치·맵 축척 자동 보정 (`v4.8.15` · `games/hunger/data/map_guides.json`, `pa-db/src/{store.rs,logistics_extra.rs}`, `pa-vision/src/compass.rs`, `pa-app/src/{overlay_runtime.rs,http_api.rs}`)**: 추가 캡처 없이 기존 상단 스트립에서 `◇↗` 중공 마름모+화살표·중앙 `^` 캐럿·하단 `###M`(`1M~2500M` 다중 계곡 분리 마이크로 숫자 뱅크) 검출 및 방위 글자 `de-occlusion` 마스킹, 3개 원정 맵 38개 탈출구 선언적 시드 내장, 전면 하늘 역광 방위 글자 소실 복원 및 `±45°` 고조파 오정렬 기각, 1비콘 실시간 보행 위치 갱신(`M` 재개방 불필요) 및 2~3(`Cunning`)비콘 비콘 간 벡터 매칭 기반 무-`M` 삼각측량·맵별 실제 미터 축척(`map.calibrated_scale.<map_id>.v1`) 자동 보정 완료(실게임 `356M` 스크린샷 판독 및 57/57 Rust 릴리스 테스트 통과)
- [x] **무렉(`SetOffsetX2` Zero-Upload) 유지 상단 나침반 HUD 핑 역광·기울임·급회전 인식률 대폭 강화 (`v4.8.14` · `pa-compositor/src/canvas.rs`, `pa-vision/src/{compass.rs,map_detect.rs}`, `pa-app/src/overlay_runtime.rs`)**: 1.0× 양방향 외곽선 획(`..##..`) 추출 + 적분 `2×2−9×9` 고역통과로 밝은 구름/지평선/나뭇가지 노이즈 소거, 세리프(`Batang`/`Times New Roman`)+산세리프(`Malgun Gothic`) 이중 `[f32; 16]` 폰트 뱅크 & 주방위 `std20` 타이트 마스크, 편측 역광 및 전면 백색 하늘 잠금 `baseline_y` 폴백, `0.52 W`(`±94°`) 광각 + 부화소 선형/포물선 `0.05°` 보간, `33ms/66ms` 각속도 예측 추적 및 2프레임 저신뢰 스파이크 방어 완료(역광·기울어진 지평선·전면 백색 하늘 36방위×3모드 108케이스 100% 통과)
- [x] **`docs/validation/v4.8.12_IMPROVEMENT_REPORT.md` 도출 P0/P1 전수 구현 (`v4.8.13` · `growth_view.js`, `settings_drawer.js`, `stash_view.js`, `pa-app/src/http_api.rs`, `core/api_service.py`, `pa-vision/src/{matcher.rs,grid.rs}`, `build_tools/installer_bootstrap.cs`, `docs/validation/v4.8.11/harness/*`)**: `#btn-save-xp`·프레스티지·프로필·창고 용량 엄격 정수 검증 + `POST /api/growth/xp`·`/prestige`·`clear_all` 모순 `400` 거부 + Python 직업 카탈로그/별칭 패리티, `match_wide_core` `±1px` 시프트 사각지대(`dy=-1/+2` 급락) 제거 + `score_bank` `cdiff <= 15.0` 통과 시프트 보존 + X/Y 3위치 동일 ID 합의, 격자 행/열 공선 합의 스냅 + 밝은 아이콘 `stash` 내부 셀 복원 + 우측 가방 없는 QHD 야외 `field_container` 오인식 차단, 제거기 잠금 파일 동기 4회/지연 5회 재시도·하위 폴더 정리·레지스트리 삭제 순서 보강 및 검증 하네스 `4.8.13+` 일반화 완료
- [x] **`docs/validation/v4.8.11` 잔여 3건 후속 수정 (`v4.8.12` · `web_ui/views/growth_view.js`, `pa-app/src/http_api.rs`, `core/api_service.py`, `pa-vision/src/{grid.rs,matcher.rs}`)**: 대시보드 직업 레벨 빈칸/`0`/비정수 입력 시 `Lv.1` 강제 치환 전송 차단(`parseStrictProfLevel` `1..=300` 검증), 구형 `POST /api/professions` 부분 요청(`secondary_profession` 단독 등) 시 현재 프로필 슬롯 병합 보존 및 중복/무효 입력 `400` 거부, `detect_left_lattice` `BTreeSet` 정렬 + 균등 간격 16표본 결정론적 원점 정렬(빌드 간 `SipHash` 편차 제거) 및 미확정 가로 무기 슬롯 한정 원해상도 `±1px` 3위치 동일 `item_id` 합의 복구 반영 완료(집 게이밍 PC `build_native_exe.py` 패키징 및 `docs/validation/v4.8.11/harness/run.py` 재검증 예정)
- [x] **`PlayAssistant-4.8.9` 정밀 재검증(P0/P1) 전수 해결 (`v4.8.11` · `build_tools/{installer_bootstrap.cs,build_native_exe.py}`, `pa-vision/src/{grid.rs,matcher.rs}`, `pa-db/src/store.rs`, `pa-app/src/{http_api.rs,main.rs,overlay_runtime.rs}`, `web_ui/views/{growth_view.js,briefing_view.js}`)**: 제거기 `INSTALL_MANIFEST.json` 경로 불일치(`moved`)·소유 목록 누락(`no-list`) 거부 및 명세 외 동명 파일(`mixed`) 보호, 대시보드 직업 중복 선택 유실 차단 + `POST /api/professions` 빈 요청/범위 외 레벨 `400` 거부 + 인게임 지속 카드 상태 구분, QHD 가로 무기함·창고 원시 테두리 피크 정렬(`#70` `2560×1440` `1칸 → 13칸`) + 가로 슬롯 `±2~3px` 폴백 시프트 + 양피지 지도 창고 오인식 차단(`#63·#65` `89칸 → 0칸`), 아이콘 타 ID 충돌 감지·수동 재연결(`ReboundConflict`), `"product": "play_assistant"` 종료 전 전용 표식 확인 및 `PlayAssistant.exe` `9.91 MB` 경량화 완료(49/49 Rust + 17/17 Python/Phase C + 4팩 스모크 + `2.10s` 실설치 및 포트 `39421` 검증 완료)
- [x] **설치 마법사 `Windows OCR 미설치 감지` 허위 경고 · `Add-WindowsCapability` 120초 블로킹 · 고배율 DPI 버튼 잘림 해결 (`v4.8.10` · `build_tools/installer_bootstrap.cs`, `pa-vision/src/ocr.rs`, `pa-app/src/{http_api.rs,main.rs}`)**: CBS 레지스트리 `<2ms` 판독 + 선택 언어 기준(`ko-KR` 단독 준비 인정, 허위 `en-US` 경고 제거), `AutoInstallOcr=false` 기본 해제 및 본체 100% 선설치(관리자 권한·DISM 대기 없이 `2.04s` 완료, OCR 없는 경량 Windows에서도 즉시 설치·구동), `ComputeSafeDpiScale` `100%~225%` 고배율/노트북 DPI 스케일링, `/api/preflight` 실 WinRT OCR 언어 목록 연동 완료
- [x] **`PlayAssistant-4.8.8` 정밀 감사(P0/P1) 전수 해결 & 숙련 보유 스킬 1포인트 개별 증감(`[− / +]` · 좌클릭 `+1` / 우클릭 `−1`) 전환 (`v4.8.9` · `build_tools/{installer_bootstrap.cs,build_native_exe.py}`, `pa-db/src/{store.rs,locres_native.rs}`, `pa-vision/src/growth_scan.rs`, `pa-app/src/{http_api.rs,main.rs,overlay_runtime.rs}`, `web_ui/{views/growth_view.js,mastery_planner_ui.js,i18n.js}`)**: 배포 ZIP 루트 단독 제거기 제거 + `INSTALL_MANIFEST.json`/레지스트리 검증 및 비재귀 소유 파일 삭제(`--uninstall-dry-run` 검증), 단일 트랜잭션 `apply_profession_observations` 부분 직업/미판독 레벨 원자적 보존·중복 거부·제3 직업 보류, 전체 일괄 초기화 대신 `숙련 플래너` 2모드(`목표 트리` ↔ `내 보유 스킬`) 및 `캐릭터 & 성장`의 스킬별 `[− / +]`·좌/우클릭 `±1` 증감(`0`랭크 행 삭제), 깊이 8 압축 해제 패치 폴더 탐색, `is_valid_raster_image_bytes` 손상 지도 캐시(`b"BROKEN"`) 내장 JPEG 자동 폴백, 지연 툴팁 `+180ms`×2 재시도, `/api/health` 종료 전 신원 확인 및 경험치/학습/나침반 경과 시간 정직 표기 완료(46/46 Rust + 17/17 Python/Phase C + 4팩 스모크 + 포트 `39421` 라이브 설치 검증 완료 · 실게임 PresentMon 프레임타임 및 외부 QHD 실기 확인 대기)
- [x] **숙련 `0/M` 오인식·가짜 만렙 차단, `할당 0pt`/티어 잠금 가드, `0/M` 자동 하향 자가치유, 1클릭 스캔 스킬 초기화 & 직업 자동 저장 안내 명확화 (`v4.8.8` · `pa-vision/src/growth_scan.rs`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `web_ui/{api.js,views/growth_view.js,mastery_planner_ui.js,i18n.js}`)**: 고채도 `0/M` 타일의 `0` 매칭 금지 및 `gold_ratio` `5/5` 임의 생성 제거 + 4× 반전 `N/M` OCR 교차검증, `allocated_points` 0pt/티어 미만 가드 및 확정 `0/M` 자동 하향(`set_skill_ranks_batch_with_exact_zeros`), `POST /api/growth/skills/reset` API, 한글 직업명 자동 저장 완료 토스트 명확화(44/44 Rust + 17/17 Python/Phase C 통과)
- [x] **클린 PC 원정 지도 3종(`자크 다리`·`사를라 농장`·`어두운 숲`) EXE 내장·자동 구체화 (`v4.8.7` · `build_tools/build_native_exe.py`, `pa-app/build.rs`, `pa-db/src/store.rs`, `pa-app/src/http_api.rs`, `test_phase_c_pure_native_engine.py`)**: Git 미추적 `build/map_assets/<game_id>/<map_id>.jpg` 스테이징 → 단일 `PlayAssistant.exe`(`9.95 MB < 10 MB`) Zlib 내장 → 최초 조회 시 `<db_dir>/maps/` 원자적 구체화 + RAM 직접 폴백 + `?v=4.8.7-native` 404 캐시 무효화로 웹 `퀘스트 & 지도` 404 깨진 지도 및 클린 PC 인게임 `M` `MapAutoDetector` 참조 지도 누락 근본 해결(빈 디렉터리·빈 `LOCALAPPDATA` 클린 PC 3종 지도 `200 OK` E2E 통과 · 타 사용자 PC 실기 배포 확인 대기)
- [x] **일지 4개 탭 시간제한 퀘스트 완료 판별 & 실시간 화면 가방(`LiveBagContext`) 기준 교체·버리기 판정 (`v4.8.6` · `pa-vision/src/quest_scan.rs`, `pa-db/src/{logistics_extra.rs,recommend.rs}`, `pa-app/src/overlay_runtime.rs`)**: 일지 4분할 탭 헤더(`완료한 시간제한 퀘스트` + 4개 아이콘 밝기) + 카드 우측 초록 체크마크 원(`✓`) 감지, 우측 추적기(`1~5건`)에서 사라진 자동 동기화 일퀘/주퀘 자동 완료 정리(영문 중복 DB 행 동시 정리·1클릭 되돌리기), 창고 미스캔 상태에서도 화면에 보이는 실시간 가방(`bag`)의 빈칸·스택 합치기·실제 슬롯 가치(`단가×수량`)로 획득/교체/버리기 1순위 즉시 판정 완료(43/43 Rust + 17/17 Python/Phase C 검증 완료 · 실게임 라이브 체감 확인 대기)
- [x] **공개 베타 피드백 7대 해결 패키지 (`v4.8.5` · `pa-db/src/locres_native.rs`, `games/hunger/data/starter_icon_templates.json`, `pa-vision/src/{grid.rs,cosmetic_scan.rs,growth_scan.rs}`, `pa-app/src/{overlay_runtime.rs,http_api.rs}`, `web_ui/{settings_drawer.js,mastery_planner_ui.js,views/growth_view.js}`, `build_tools/{installer_bootstrap.cs,build_native_exe.py}`)**: 다중 드라이브(`C~Z`) 스팀+다중폴더 CP949 ZIP 순수 Rust `Game.locres` 실임포터(`908/908` 매칭), 클린 PC 첫날 ~300종 익명 아이콘 특징 벡터 사전 내장(`9.03 MB < 10 MB`), QHD 대칭 테두리 팽창 & `Tab/Esc/I/WASD`/커서 숨김 `<10ms` 즉시 소거 + `session_gen` + 1회 투명 재검증, `직업` `[` 스캔 가로채기 제거 및 구/신 별칭 보강, 해골 호버 `할당된 포인트` 스캔 + Lv.100 프레스티지 7티어 영구 계승(`0pt`), 신규 프로필 기본 빈 숙련 플래너(추천 프리셋 선택형) 및 `Uninstall_PlayAssistant.exe` 공개 배포팩 동봉·시작 메뉴 제거 단축키 완료(42/42 Rust + 17/17 Python/Phase C + 실 ZIP 업로드 라이브 검증 완료 · QHD 실기 모니터 및 인게임 OCR 체감 확인 대기)
- [x] **4개국어 공식 지원 (`한국어 ko` / `English en` / `简体中文 zh` / `日本語 ja`) (`build_tools/installer_bootstrap.cs`, `web_ui/i18n.js`, `web_ui/views/{briefing_view.js,stash_view.js}`, `web_ui/settings_drawer.js`, `pa-db/src/{game_pack.rs,recommend.rs,store.rs}`, `pa-app/src/overlay_runtime.rs`)**: 설치 마법사·출격 브리핑 첫 화면·설정·웹 창고 미러 보드·인게임 6방향 휠·상단 나침반·전체 슬롯 배지(`Q!/Q?`, `제출→OK/交/済`, `보→LK/保/保`, `미→F/后/後`, `₩→$/¥/¥`, `스→S/皮/外`, `직→P/职/職`)·호버 카드 5줄 전체(`name_en` 우선 + 가방 교체 추천)·화폐 단위 안 A(`동/c/铜/銅`)까지 4개국어 완전 동기화 완료
- [x] **기본 로컬 포트 `4173 → 39421` 전환 & 무중단 자동 마이그레이션 (`pa-db/src/game_pack.rs`, `pa-app/src/main.rs`, `core/game_pack.py`, `local_api.py`, `companion_runtime.py`, `START_WEB.bat`, `build_tools/installer_bootstrap.cs`)**: 기존 `v4.7.x`(`4173`) 설정 자동 변환 및 실행 중 인스턴스 무중단 종료 인계 완비
- [x] **인앱 `[제보 / 버그·의견]` 1클릭 복사 모달 & 국가별 4개국어 상세 커뮤니티 안내글 (`web_ui/feedback_modal.js`, `docs/COMMUNITY_POSTS_v4.8.0.md`)**: `gasigogi14@gmail.com` / `thirty30.` / 비개인 진단 요약 1클릭 복사 및 KR·EN·ZH-CN·JA 커뮤니티별 상세 사용 안내글(`F5`/`[` 외형·숙련·제작/`F4`/`M`/나침반/`capture_visible` 팁) 작성 완료
- [x] **상단 나침반 HUD 4단계 필터(`Alt+C`) · Zero-Upload DirectComposition 하드웨어 스프라이트 엔진 · 유휴 DXGI 자동 해제 · 일일 퀘스트 영문/한글 매칭 & 실측 핫스팟 (`v4.8.2~v4.8.4` · `pa-compositor`, `pa-capture`, `pa-vision`, `pa-db`, `pa-app`, `games/hunger/data/map_guides.json`)**: `DCompSpriteLayer`(`IDCompositionSurface` 캐시 + `SetOffsetX2` 회전 중 0-업로드/0-Present), 3D `WS_EX_LAYERED` 제거(MPO/iFlip 복원), 3-슬롯 `DO_NOT_WAIT` DXGI 링 + `1.2s` 유휴 해제 + `60ms`/`125ms` 적응형 폴링, 나침반 2단계+언어 잠금(`288/288` `max_err=0.50°`), 일퀘 영문/한글 별칭 정규화 및 사를라 농장 실측 핫스팟(`1/4 → 4/4`) + `[일일·파밍] ~Nm` 표기 완료(39/39 Rust + 17/17 Python/Phase C + 실 DB API 검증 완료 · 3D 실게임 239Hz FPS 체감 확인 대기)

### v5.0.0-native (차기 핵심 마일스톤 · 전략 청사진 Phase 2) · 실게임 PresentMon A/B 확정 · Pure GPU Zero-Readback Compute HUD · 3단 `InputAdapter` & 제2 실게임 풀스택 실증
- [ ] **실게임 `PresentMon` / `CapFrameX` A/B 프레임타임 실측 확정**: 실제 HUNGER UE5 DX12 환경에서 `DirectComposition + DXGI` vs `GDI` 및 `always` / `peek` / `off` / `capture_only` / `render_only` 모드별 평균 FPS·`1% Low`·`p99` 실측
- [ ] **Pure GPU Zero-Readback Compute HUD (`pa-capture`, `pa-compositor`)**: DXGI/WGC 텍스처를 CPU Readback 없이 GPU 내부 D3D11 Compute Shader로 4바이트 각도만 산출하고 `IDCompositionVisual::SetOffsetX`로 텍스처 업로드 `0 byte` 회전 합성 구현
- [ ] **3단 무-API `InputAdapter` 아키텍처 분리 (`pa-input`: `FileWatchAdapter` / `ClipboardAdapter` / `VisionAdapter`) & 제2 실게임 풀스택 완주**: `Escape from Tarkov`(스크린샷 파일명 좌표 감시 = 0% FPS 손실) 또는 최신 익스트랙션 타이틀 1종을 코어 Rust 수정 `0줄`로 실게임 완주 검증
- [ ] **상점(`pitch_y=114`) 패시브 시세·입고 타이머 & 레거시 Python 런타임 정리** (스크롤 다중 페이지 창고 이어붙이기는 `v4.6.0-native` 완료)

### v6.0.0-native (장기 북극성 · 전략 청사진 Phase 3) · 오프라인 Extraction OS 커뮤니티 생태계
- [ ] **No-Code `GamePack Studio` (시각적 캘리브레이션 마법사) & `pa-pack-cli` 검증기**: 새 게임 스크린샷 3장만으로 슬롯 격자·툴팁 규칙·지도 축척 `.papack`을 코딩 없이 생성·검증·공유
- [ ] **오프라인 패치 변화 디프 리포터 (`HA_CanonicalDictionary` 범용화) & 코드 서명 무중단 자동 업데이터**

## 최우선 실기 점검 항목 (집 게이밍 PC)

- [ ] 실게임 라이브 검증: 집 PC에서 상단 방향 HUD(나침반) 북마크·퀘스트 방향/거리(`m`), `M` 지도 자동 표시(`Alt+]` 전환) & 빨간 화살표 내 위치 인식, `휠클릭` 임시 북마크 & `Delete`/`Alt+X` 호버 삭제, `powershell -ExecutionPolicy Bypass -File build_tools\setup_hardened_env.ps1 -InstallMsvc`(최초 1회) → `BUILD_HARDENED_INSTALLER.bat` `full_cython_pyd_and_vault` 빌드, 상점(`26/26`) 전체 슬롯 테두리, `Ctrl+K` / 미니 바 `✦ AI` 코파일럿 및 게임사 정책 허용 여부 확인

## 후속 개발

- [x] **듀얼 모드 공존 UX (인게임 직접 오버레이[기본] + 선택형 보조 모니터 인터랙티브 인벤토리 미러 보드[ON/OFF 토글])**: 시선 이동 없는 기존 인게임 오버레이를 기본 유지하면서, 사용자가 원할 때 보조 모니터 웹 대시보드에도 실시간 슬롯 격자 미러 보드를 함께 켜거나 끌 수 있는 하이브리드 뷰 추가 (`v3.3.0` 완료)
- [x] 실제 크기와 분할 제약, 상인 단가·직업 재료까지 고려한 처분 후보. 미확인·보호 품목 제외 유지 (`v2.1.0` 완료)
- [ ] 허가된 지도·컨테이너별 수량 분포, 지형을 반영한 이동 비용과 수익 비교
- [x] 제작 재료와 숙련도 변화(`v1.0.0~v1.0.2`), 출격별 품목·손익 통계·정산 및 Windows 멀티 프로필 배포 패키지 구축 (`v2.1.0` 완료)

항상 로컬 수동 사용을 유지합니다. 네트워크 동기화와 제3자 데이터 재배포는 별도 권한 검증 전까지 적용하지 않습니다. 게임 프로세스·패킷·파일·입력 개입과 전투 보조는 제외합니다.
