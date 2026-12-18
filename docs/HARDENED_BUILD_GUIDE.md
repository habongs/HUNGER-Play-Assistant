# Play Assistant 보안 배포(`--hardened`) 아키텍처 & 집 PC 작업 이어하기 가이드 (`v3.1.0`)

이 문서는 여러 PC(설계/사무실 PC ↔ 집 게이밍 PC)를 오가며 **AI 및 디컴파일러 기반 리버스 엔지니어링을 방지하는 보안 배포용 단일 설치 파일(`PlayAssistant_Setup_Hardened.exe`)**을 동일하게 빌드·유지보수하기 위한 마스터 가이드입니다.

---

## 1. 왜 EXE 패커(VMProtect/UPX) 대신 `Cython .pyd + 암호화 볼트`인가?

| 항목 | 일반 PyInstaller 기본 빌드 | 상용 EXE 암호화 패커 (`UPX`/`VMProtect` 등) | 본 프로젝트 `--hardened` 3중 보호 빌드 |
|---|---|---|---|
| **파이썬 코드 형태** | `.pyc` 바이트코드 (`pycdc` + AI로 90%+ 복원) | 메모리 런타임 언패킹 (`RWX` 메모리 변조) | **순수 x64 C++ 기계어 DLL (`.pyd`)** — `.pyc` 소멸 |
| **JSON·웹 UI 형태** | `_internal/` 폴더 내 평문 `.json`, `.js` 노출 | 디스크 평문 노출 또는 패커 의존 | **`assets.vault` 256-bit 인증 암호화(RAM 직접 서빙)** |
| **파일 크기** | ~31.6 MB | 비슷하거나 증가 | **~31~34 MB (거의 동일)** |
| **실행·비전 속도** | 기준 (1.0×) | 복호화 훅으로 5~20% 저하 | **네이티브 기계어 실행으로 10~30% 향상 (루프 오버헤드 0ms)** |
| **백신 & EAC 안전성** | 안전 | **위험** (비서명 패킹 EXE 백신 오탐·EAC 패커 의심) | **매우 안전** (`numpy`/`Pillow`와 동일한 표준 Windows C++ DLL) |

---

## 2. 3중 역공학 방어 파이프라인 구조

`BUILD_HARDENED_INSTALLER.bat` (`python build_tools/build_installer.py --hardened`) 실행 시 **원본 Git 소스는 전혀 건드리지 않고** 격리된 임시 스테이징 폴더(`build/hardened_stage/`)에서 아래 7단계가 자동 수행됩니다:

1. **일회성(Ephemeral) 256-bit 빌드 전용 키 생성 (`build_tools/harden_build.py`)**
   - 빌드할 때마다 `os.urandom(32)`로 새로운 32바이트 키 배열(`_BUILD_KEY_WORDS`)을 생성해 스테이징된 `core/asset_vault.py`에 주입합니다.
   - 따라서 공개 저장소의 기본 시드를 알아도 `--hardened`로 빌드된 배포본의 `assets.vault`는 복호화할 수 없으며, 이 키 복원 코드는 직후 `.pyd` 기계어로 컴파일됩니다.
2. **AST 독스트링·주석·함수 타입힌트 완전 소거 (`_AstMetadataStripper`)**
   - 모든 모듈·클래스·함수의 독스트링(`"""..."""`)과 주석, 로컬/함수 어노테이션을 제거합니다.
   - 단, `@dataclass` 런타임 필드 인식을 위해 클래스 본문의 필드 어노테이션(`AnnAssign`)은 안전하게 보존합니다.
3. **사전 AST Import 그래프 전수 스캔 (`discover_ast_imports`)**
   - `.py` 파일들이 `.pyd` 기계어로 변환되면 PyInstaller가 내부 `import` 구문을 정적 분석할 수 없으므로, 컴파일 직전 전체 AST에서 표준 라이브러리·외부 패키지 의존성을 자동 추출해 `--hidden-import`로 주입합니다.
4. **프론트엔드 JS/CSS/HTML 주석 제거·심볼 난독화 & 구문 검증 (`build_tools/obfuscate_web.py`)**
   - ES2022 상태 머신 토크나이저가 정규식·템플릿 리터럴(`${...}`)을 보존한 채 모든 주석을 제거하고 모듈 내부 비공개 함수·상수명을 `_0x...` 형태로 치환한 뒤 `node --check`로 전체 JS 구문을 검증합니다.
5. **인증 암호화 인메모리 볼트 생성 (`assets.vault`, `core/asset_vault.py`)**
   - 난독화된 `web_ui/*` 전체와 압축된 `games/*/game_spec.json`, `games/*/data/*.json`(퀘스트 체인·지도 60핀·숙련 시드·직업/외형 데이터·스타터 시드)을 `zlib(level=9)` 압축 → `PBKDF2-HMAC-SHA256` 키 파생 → `BLAKE2b-512` CTR 스트림 암호화 → `HMAC-SHA256` 무결성 서명(`PAKV1` 포맷)으로 단일 `assets.vault`에 봉인합니다.
   - 런타임(`core/game_data_loader.py`, `core/game_spec.py`, `core/profession_cosmetics.py`, `local_api.py`)은 디스크에 평문 파일이 없어도 첫 접근 시 RAM에서 ~1~3ms 만에 복호화해 직접 서빙합니다.
6. **Cython AOT x64 `.pyd` 기계어 컴파일 (`compile_stage_with_cython`)**
   - `Cython 3.x` + MSVC `cl.exe`(`/O2 /DNDEBUG /W0`, `binding=True`, `cpow=True`, `annotation_typing=False`, `embedsignature=False`, `emit_code_comments=False`)로 약 80여 개 프로젝트 모듈 전체를 x64 `.pyd` 바이너리로 병렬 컴파일한 뒤 `.py`, `.c`, `.obj`, `.pdb`, `.lib`, `.exp` 파일을 모두 즉시 파기합니다.
7. **사후 보안 누출 감사 및 스모크 검증 (`audit_hardened_bundle` → `dist/HARDENED_AUDIT.json`)**
   - 생성된 `dist/PlayAssistant/` 폴더에 평문 `.js`/`.css`/`.html`, 게임 `.json`, `.py`/`.c`, `.pdb`, 개인 `.sqlite3`/`.locres`가 **단 1개라도 남아 있으면 빌드를 즉시 실패 처리**합니다.
   - 이후 `PlayAssistant.exe --smoke-test`를 3개 게임 팩(`hunger`, `tarkov`, `tactical_fps`)에 대해 실행해 `asset_vault_active: true` 및 정상 구동을 확인한 뒤 단일 설치 파일(`dist/PlayAssistant_Setup_v3.1.0_Hardened.exe`)로 패키징합니다.

---

## 3. 집 게이밍 PC에서 이어서 작업 & 빌드하는 방법

### A. 최초 1회 Cython + MSVC x64 컴파일러 세팅 (집 PC 1회만 실행)

PowerShell을 열고 저장소 폴더에서 아래 두 줄만 실행합니다:

```powershell
git pull
powershell -ExecutionPolicy Bypass -File build_tools\setup_hardened_env.ps1 -InstallMsvc
```

- `setup_hardened_env.ps1`이 자동으로 활성 Python(`.venv` 우선)에 `cython`, `setuptools`, `pyinstaller`를 설치하고, Visual Studio C++ Build Tools(`cl.exe`)가 없으면 `winget`으로 무료 공식 **Microsoft Visual Studio 2022 Build Tools (VCTools x64)**를 설치한 뒤 `--doctor` 진단 결과를 출력합니다.
- 진단 JSON에서 `"cython_aot_ready": true`가 출력되면 준비 완료입니다:
  ```powershell
  python build_tools\harden_build.py --doctor
  ```

### B. 보안 배포용 단일 설치 파일 생성 (1클릭)

- 탐색기에서 **`BUILD_HARDENED_INSTALLER.bat`** 더블클릭  
  *(또는 터미널에서严格 모드 실행: `python build_tools\build_installer.py --hardened --require-cython`)*
- 빌드 완료 시 `dist\` 폴더에 아래 파일이 생성됩니다:
  - **`dist\PlayAssistant_Setup_v3.1.0_Hardened.exe`** (및 `dist\PlayAssistant_Setup_Hardened.exe`, `dist\PlayAssistant_Setup.exe`) → **외부 공유 시 이 `.exe` 파일 1개만 배포하면 됩니다.**
  - **`dist\HARDENED_AUDIT.json`** → `"hardened_level": "full_cython_pyd_and_vault"`, `"passed": true`, 컴파일된 `.pyd` 개수 및 누출 파일 `0건` 감사 증적.

> **참고 (MSVC 미설치 PC에서의 자동 폴백)**: 사무실 PC처럼 `cl.exe`가 아직 없는 환경에서 `--require-cython` 없이 `--hardened`를 실행하면, 자동으로 `ast_wipe_oo_and_vault` 모드(AST 주석/독스트링 제거 + `-OO` 최적화 + 일회성 256-bit `assets.vault` 암호화 + 웹 JS 난독화)로 빌드되며, `--require-cython` 옵션을 주면 Cython `.pyd` 미적용 빌드를 원천 차단합니다.

---

## 4. 일상 개발 시 주의사항 (유지보수 규칙)

1. **평소 기능 개발·실게임 테스트는 기존과 동일하게 `START.bat` 사용**:
   - Git 작업 트리의 `.py`, `.js`, `.json` 원본은 절대 암호화·난독화되지 않으므로 평소처럼 코드를 수정하고 바로 실행해 테스트할 수 있습니다.
2. **신규 게임 JSON 데이터 추가 시**:
   - `Path(...).read_text()`로 직접 읽지 말고 반드시 `core.game_data_loader.load_game_json(game_id, "파일명.json")` 또는 `core.asset_vault.get_vault_json(...)`을 사용하세요. 그래야 로컬 개발 모드(디스크)와 보안 배포 모드(암호화 RAM 볼트) 양쪽에서 코드 수정 없이 모두 작동합니다.
3. **신규 Python 모듈 작성 시 Cython 호환 팁**:
   - 실수 거듭제곱 제곱근(`x ** 0.5`) 대신 `math.sqrt(x)` 또는 `math.hypot(x, y)`를 권장합니다(`harden_build.py`에 `cpow=True`가 이미 적용되어 있으나 `math.sqrt`가 C 레벨에서 더 빠르고 명확합니다).
   - MSVC 없는 PC에서도 `python -m unittest discover -s . -p "test_v310_*.py"`를 실행하면 Cython `.py → .c` 변환 호환성까지 사전 검증할 수 있습니다.
4. **Git 커밋 금지 항목 (`AGENTS.md` 규칙 4)**:
   - `dist/`, `build/`, `*.exe`, `*.pyd`, `*.c`, `*.vault`, `*.sqlite3`, `*.locres`는 `.gitignore`로 차단되어 있으며 절대 Git에 커밋하지 않습니다.
