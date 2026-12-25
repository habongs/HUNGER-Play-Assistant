# HUNGER · 3.5.3 → 4.0.0 → 4.2.1-native 검증 자료

버전별 폴더는 서로 다른 시점의 기록이다. 3.5.3은 보존한 기존 기준 자료, 4.0.0은 당시 생성한 결과, 4.2.1은 현재판 전용 재검증이다. tests의 성공은 검사 프로그램의 실행 완료일 수 있으므로 출력의 실제 값까지 확인한다. 이전 실행 경로를 현재판에 대입하지 않는다.

## 무엇부터 볼까

- 4.2.1/results/smoke.txt는 배포 EXE와 신규 SQLite, results/web.txt는 별도 소스 빌드에서 실제 서비스·JS·DB를 연결한 시험이다. 사용자의 게임 창, 실사용 장부, 개인 학습 파일을 쓰지 않았다. UI 캡처는 테스트 데이터 화면이다.
- db/python_profile.json은 두 Python 경로다. db/sql_parity.json은 설계 차이와 역방향 열기 기록이다. ddl.native는 SQL 발췌 시험이며 완성된 Rust 신규 DB 수치는 reopen.rust_native.before를 사용한다. db/native_probe.json은 Rust 함수별 상태다.
- results/list.json의 P는 3.5.3 Python, R은 4.2.1 Rust release다. 각 ms 배열은 900종과 5,001종 순이다. rust/trial-clean.txt는 수정 가능성을 보여주는 별도 실험이다. trial.py는 별도 복사본을 만든다. 배포 소스는 바꾸지 않았다.
- product/contract_matrix.csv는 정적 연결표다. matched_unverified는 경로 대응, fixed_core_payload는 고정 응답이 의심되는 경우다. 참조·호출 가능성과 저장 성공을 구별한다.
- 4.0.0/perf/runs.json에 있는 기존 게임 기록은 4.0.0 배포보다 앞선 별도 자료다. 현재 빌드의 실전 측정에 사용할 수 없다.
- 목록과 화면 검사 코드의 경로는 분석 작업 폴더를 기준으로 한다. 원 프로젝트, 바이너리, 실제 DB, 종속 패키지와 생성된 빌드 폴더는 포함하지 않았다. 이 파일들은 검토와 재현 설계를 위한 자료다. 단독 설치 패키지가 아니다.

## 재현 조건

Windows, Python 3.13, SQLite, Rust Cargo 잠금 파일, Chromium 및 Playwright, 합성 영상은 NumPy와 OpenCV를 사용했다. 별도 빈 디렉터리에 해당 버전의 원본 복제본을 두고 사용자 홈, 임시 폴더와 앱 데이터 경로를 전부 임시 공간으로 설정한다. 시험 도구에 실사용 데이터 경로를 주지 않는다.

1. smoke.py에 배포 EXE 경로를 전달한다. 원본 복제본과 별도로 env, results 폴더를 만들어 둔다. 생성된 임시 DB에서만 확인한다.
2. 원본 복제본의 native_engine/crates 아래 pa-db/tests에 native_probe.rs와 list.rs, pa-vision/tests에 shapes.rs, pa-app/tests에 web.rs를 둔다. PROBE_ROOT는 복제본 최상위 폴더, PROBE_DATA는 빈 시험 폴더다. gen_shapes.py가 생성한 env 폴더를 PROBE_SHAPES에 지정한다. 사전 준비된 종속성을 이용해 cargo test --offline --locked --release -p 패키지명 --test 시험명 -- --nocapture 방식으로 실행한다.
3. web.rs는 webcheck.py가 PROBE_WEB 임시 공간과 종료 신호를 관리한다. 컴파일된 전용 테스트 EXE를 인자로 전달한다. 게임이나 일반 앱의 실행 모드와 다르다. 결과에는 의도적으로 실패시킨 데이터베이스 요청이 포함된다.
4. compare.py는 구버전 복제본, check_product.py, Rust 목록 시험 EXE를 인자로 받는다. 같은 데이터 크기와 실행 순서를 유지한다. 경로를 조정하는 경우 원본 대신 폐기 가능한 사본을 사용한다.
5. 기기와 백그라운드 부하에 따라 시간이 달라질 수 있다. 실제 게임 FPS는 별도의 조건 교차 시험으로 수집한다.

경로 개인정보를 줄이기 위해 빌드 로그 일부에서 컴파일 및 실행 경로 줄을 생략했다. snapshot.txt는 SHA-256과 상대 경로만 포함한다. roadmap.csv는 제안 작업과 합격 기준이다.

