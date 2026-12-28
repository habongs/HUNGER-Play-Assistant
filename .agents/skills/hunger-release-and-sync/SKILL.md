---
name: hunger-release-and-sync
description: >-
  Use this skill when running the full verification suite, building PlayAssistant.exe,
  PlayAssistant_Setup.exe, or hardened distributions, updating release docs, or syncing
  commits between local main and GitHub (company PC <-> home gaming PC).
---

# HUNGER Play Assistant — 검증 · 빌드 · 문서화 · GitHub 동기화 절차

이 스킬은 기능 구현·버그 수정 완료 후 테스트, 실행파일 패키징, 문서 동기화, GitHub 반영을 수행할 때 따릅니다.

## 1. 구문 및 Rust · Python 회귀 테스트 (빌드와 분리해 단독 실행)

빌드와 동시에 실행하면 타이밍 민감 테스트에서 CPU 경합 지연이 발생할 수 있으므로 **단위/통합 테스트를 먼저 단독 완료**합니다.

```powershell
$env:PATH = "$env:USERPROFILE\.cargo\bin;$env:PATH"
cargo test --release --manifest-path native_engine\Cargo.toml
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

.\.venv\Scripts\python.exe -m compileall -q -l .
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

.\.venv\Scripts\python.exe -m unittest discover -v
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

현재 PC의 `$HOME\Downloads\`에 원본 검증 ZIP 2종이 존재하는 경우 아카이브 회귀 검증도 함께 실행합니다(파일이 없는 PC에서는 미실행으로 구분 보고):

```powershell
$z1 = "$HOME\Downloads\HUNGER_어시스턴트_EA_1.0_51930.zip"
$z2 = "$HOME\Downloads\Hunger 한글패치.zip"
if ((Test-Path $z1) -and (Test-Path $z2)) {
    .\.venv\Scripts\python.exe verify.py $z1 $z2
    .\.venv\Scripts\python.exe verify_planner.py $z1 $z2
}
```

## 2. 버전 및 마스터 문서 동기화

버전을 올리거나 기능/스키마를 변경할 때 아래 파일을 함께 맞춥니다:

1. **버전 상수**: `VERSION` (예: `4.3.0`), `native_engine/crates/pa-db/src/store.rs` (`ENGINE_VERSION`, 예: `"4.3.0-native"`), `app.py`, `mini_bar.py`, `core/api_service.py`
2. **문서 4종**: `README.md` (`AGENTS.md` 규칙 1 필수), `CHANGELOG.md`, `ROADMAP.md`, `TEST_RESULTS.txt`
3. **DB 객체 변경 시**: `native_engine/crates/pa-db/src/store.rs`, `migrations.py`, `Database/00_HungerAssistant_Schema_Master.sql`, `Database/README.md` (Rust/Python 양측 DDL·인덱스·`HA_V_*` 뷰 패리티 유지)

보고 및 문서 기록 시 **단위/격리 벤치마크 검증 완료 항목**과 **실게임 PresentMon 라이브 미검증 항목**을 항상 명확히 분리합니다.

## 3. 순수 네이티브 실행파일(`dist\PlayAssistant.exe`) 빌드 및 게임 팩 스모크 테스트

빌드 전 실행 중인 `PlayAssistant.exe` 파일 잠금을 안전하게 해제한 뒤 Rust 단일 실행파일 및 설치본을 빌드합니다.

### 3-1. 실행 중인 인스턴스 안전 종료
```powershell
$p = Get-Process PlayAssistant -ErrorAction SilentlyContinue
if ($p) {
    foreach ($pt in @(39421, 4173)) {
        try { Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$pt/api/system/shutdown" -TimeoutSec 2 | Out-Null } catch {}
    }
    Start-Sleep -Seconds 2
}
```

### 3-2. 주력 네이티브 빌드 (`dist\PlayAssistant.exe` & `dist\PlayAssistant_Native_Setup.exe`)
```powershell
$env:PATH = "$env:USERPROFILE\.cargo\bin;$env:PATH"
.\.venv\Scripts\python.exe build_tools\build_native_exe.py
```
- `pa-app/build.rs`가 `games/*` 시드 JSON/지도와 `web_ui/*` 프론트엔드 자산을 단일 `dist\PlayAssistant.exe` (`< 10 MB` 예산) 내부에 Zlib 압축 임베딩하고, 설치 마법사 `dist\PlayAssistant_Native_Setup.exe` 및 `%LOCALAPPDATA%\Programs\PlayAssistant\` 배포본과 호환됩니다.
- (선택적 레거시 Python 패키징이 명시적으로 필요한 경우에만 `build_tools\build_exe.py` / `build_tools\harden_build.py`를 별도 사용합니다.)

### 3-3. 필수 스모크 테스트 (등록 3종 통과 + 미등록 게임 팩 거부 검증)
```powershell
$exe = "dist\PlayAssistant.exe"
Get-Content "dist\VERSION.txt"
foreach ($g in @("hunger", "tarkov", "tactical_fps")) {
    $pr = Start-Process -FilePath $exe -ArgumentList "--smoke-test","--game",$g -Wait -PassThru -WindowStyle Hidden
    Write-Host "SMOKE $g ExitCode=$($pr.ExitCode)"
    if ($pr.ExitCode -ne 0) { exit $pr.ExitCode }
}
# 미등록 게임 팩은 절대 hunger로 조용히 폴백하지 않고 비정상(non-zero) 종료해야 함
$bad = Start-Process -FilePath $exe -ArgumentList "--smoke-test","--game","absent_game_pack" -Wait -PassThru -WindowStyle Hidden
Write-Host "SMOKE absent_game_pack ExitCode=$($bad.ExitCode)"
if ($bad.ExitCode -eq 0) { throw "Expected non-zero exit code for unknown game pack!" }
```

## 4. 안전한 Git 커밋 및 GitHub 동기화

1. `git status -s` 및 `git diff --stat`을 확인해 의도한 소스·테스트·문서·시드 JSON(`games/*/data/*.json`)만 스테이징합니다.
2. **절대 커밋 금지**: `.exe`, `.msi`, `.pyd`, `.vault`, `.pak`, `.locres`, `.zip`, `.db`, `.sqlite3`, `.env`, `.log`, `.png`, `.jpg`, `.mp4`, `Import/`, `diagnostic/`, `dist/`, `build/`.
3. 원격 `github` (`https://github.com/habongs/HUNGER-Play-Assistant.git`) 상태를 먼저 `git fetch github`로 확인합니다:
   - `main`과 `github/main`이 동일 조상이면 일반 `git push github main`을 사용합니다.
   - 이력이 분리된 상태라면 **강제 푸시(`--force`) 없이** `github/main` 기반 임시 브랜치에 체리픽하여 fast-forward 푸시한 뒤 `(git diff main github/main | Measure-Object -Line).Lines`가 `0`인지 확인합니다.
