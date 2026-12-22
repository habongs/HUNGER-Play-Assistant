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

## v3.2.0 · MetaForge 저부하 데이터 수집기 & 고신뢰 빌드 공통점 합의 분석 엔진 (2026-12-22)

- [x] **저부하 MetaForge 수집기 & 격리 로컬 캐시 DB (`core/metaforge_collector.py`, `metaforge_intel.sqlite3`)**: `robots.txt` 준수, `3.5초±0.5초` 강제 간격(분당 15회 이하), 커스텀 `User-Agent`, 선택 `X-API-Key`, `ETag`/`304`, `429 Retry-After` 지수 백오프, 봇 차단 감지 시 무우회 즉시 중단 및 24시간 로컬 SQLite 캐시(`HA_MF_*` 9테이블, 개인 `hunger.sqlite3` 완전 격리)로 약 21회 경량 SvelteKit `__data.json` 요청만에 DB 774종 · 숙련 106종(한/영) · 커뮤니티 빌드 전 페이지 · 로드아웃 상세 슬롯 수집
- [x] **품질 검증·중복 제거·Wilson 95% 신뢰 합의 분석 엔진 (`core/metaforge_analyzer.py`)**: 미완성(<25pt)·과다(>91pt)·선행 조건/티어 해금/Tier 8 캡스톤 규칙 위반 빌드 필터링, Jaccard `≥0.90` 유사 중복 및 작성자 도배 제거, Kish 유효 표본크기(`n_eff`) 기반 Wilson 95% 신뢰 하한·만렙 vs 1pt 경유 판별·캐릭터별 특화(Lift)·아키타입별 뼈대·동시 채택 시너지 쌍·로드아웃 비전투 보급품 공통점 산출(`AGENTS.md` 2항 준수: 전투 계열 및 무기 피해량 계산 제외, MetaForge 출처 표기, 로컬 JSON/Markdown 출력)
- [x] **독립 CLI 실행기 & 웹 `캐릭터 & 성장` 탭 연동 (`tools/metaforge_sync.py`, `RUN_METAFORGE_ANALYZER.bat`, `/api/metaforge/*`, `web_ui/views/growth_view.js`)**: 원클릭 CLI/배치 실행 및 웹 대시보드 내 비전투 공통 코어·활성 캐릭터 특화·시너지·출격 보급품 요약 표시(`test_v320_metaforge_collector_and_analyzer.py` 및 실데이터 109건→유효 88건 수집 검증 통과)

## v3.3.0 · MetaForge 퀘스트(99종 한/영)·드롭률(80종)·탐험 지도(3종 + 던전 3종 · 비전투 9,616핀) 수집 확장 & 비파괴 로컬 DB 최신화 (2026-12-22)

- [x] **퀘스트·필수 아이템 드롭률·탐험 지도 저부하 수집 확장 (`core/metaforge_collector.py`, `core/metaforge_analyzer.py`, `metaforge_intel.sqlite3`)**: 도메인별 `robots.txt` 캐싱(RFC 9309), 5개 신규 `HA_MF_*` 테이블(`HA_MF_Quest`, `HA_MF_QuestNeededItem`, `HA_MF_DropSource`, `HA_MF_Map`, `HA_MF_MapPin` — 총 14테이블 · 7인덱스)을 추가해 퀘스트 99종(스토리 48·일간 32·주간 12·월간 7, 한/영 설명·단계), 필수품 88종·비전투 컨테이너 드롭률 80종, 3개 원정 지도+3개 다층 던전 비전투 물류 마커 9,616핀(몬스터/보스 전투 마커 2,240핀 제외)을 수집하고 합의 리포트 8·9장 생성
- [x] **안전 비파괴 로컬 DB 최신화 (`core/metaforge_db_sync.py`, `tools/metaforge_sync.py --sync-app-db`, `RUN_METAFORGE_ANALYZER.bat`)**: `AGENTS.md` 규칙 3·4를 엄격 준수해 6종+ 개인화 테이블·기존 한글패치 번역명(`ko`)·`loc_keys`·`HA_CustomItem`을 100% 보존하면서 마스터 아이템(774종)·`HA_QuestChain` 연계 퀘스트 태그·지도별 컨테이너 밀집도가 반영된 `loot_sources`(80종)·`HA_QuestObjective`만 최신화
- [x] **로컬 REST API & 웹 인터랙티브 지도 비전투 레이어 연동 (`core/api_platform_mixin.py`, `local_api.py`, `web_ui/views/quests_map_view.js`, `web_ui/views/growth_view.js`)**: `GET /api/metaforge/maps/<id>`, `GET /api/metaforge/quests`, `POST /api/metaforge/sync`(`sync_app_db: true`)와 웹 지도 토글 레이어(`▲ 탈출구`·`✦ 잠금문`·`● MF 퀘스트`·`❖ 채집 노드`) 연동(`test_v330_metaforge_quests_maps_and_db_sync.py` 및 실데이터 DB 최신화 검증 완료)

## 최우선 실기 점검 항목 (집 게이밍 PC)

- [ ] 실게임 라이브 검증: 집 PC에서 `git pull` → `powershell -ExecutionPolicy Bypass -File build_tools\setup_hardened_env.ps1 -InstallMsvc`(최초 1회) → `BUILD_HARDENED_INSTALLER.bat`으로 `full_cython_pyd_and_vault` 빌드 확인, 상점(가방 3행 `26/26`·상인 품목·판매 탭) 전체 슬롯 테두리, `Ctrl+K` / 미니 바 `✦ AI` 코파일럿, `[` 동적 숙련 자동 재스캔, `F4`/호버 용량 자동 갱신, QHD 배율 및 게임사 정책 허용 여부 확인

## 후속 개발

- [ ] **듀얼 모드 공존 UX (인게임 직접 오버레이[기본] + 선택형 보조 모니터 인터랙티브 인벤토리 미러 보드[ON/OFF 토글])**: 시선 이동 없는 기존 인게임 오버레이를 기본 유지하면서, 사용자가 원할 때 보조 모니터 웹 대시보드에도 실시간 슬롯 격자 미러 보드를 함께 켜거나 끌 수 있는 하이브리드 뷰 추가
- [x] 실제 크기와 분할 제약, 상인 단가·직업 재료까지 고려한 처분 후보. 미확인·보호 품목 제외 유지 (`v2.1.0` 완료)
- [ ] 허가된 지도·컨테이너별 수량 분포, 지형을 반영한 이동 비용과 수익 비교
- [x] 제작 재료와 숙련도 변화(`v1.0.0~v1.0.2`), 출격별 품목·손익 통계·정산 및 Windows 멀티 프로필 배포 패키지 구축 (`v2.1.0` 완료)

항상 로컬 수동 사용을 유지합니다. 네트워크 동기화와 제3자 데이터 재배포는 별도 권한 검증 전까지 적용하지 않습니다. 게임 프로세스·패킷·파일·입력 개입과 전투 보조는 제외합니다.
