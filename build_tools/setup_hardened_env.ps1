# Play Assistant — 1-Time Hardened Build Toolchain Setup (Home / Dev PC)
# Installs `cython` + `setuptools` into the active Python / `.venv`, and checks (or installs via winget)
# Microsoft Visual Studio 2022 C++ Build Tools (MSVC x64 `cl.exe`) required for `.pyd` machine-code compilation.

param(
    [switch]$InstallMsvc
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

Write-Host "========================================================================" -ForegroundColor Cyan
Write-Host "  PLAY ASSISTANT — 보안 배포(--hardened · Cython .pyd) 빌드 환경 점검" -ForegroundColor Cyan
Write-Host "========================================================================" -ForegroundColor Cyan

# 1. Resolve target Python
$pyExe = $null
if (Test-Path ".venv\Scripts\python.exe") {
    $pyExe = (Resolve-Path ".venv\Scripts\python.exe").Path
} elseif (Test-Path "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe") {
    $pyExe = "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe"
} elseif (Test-Path "$env:LOCALAPPDATA\Programs\DevTools\Python312\python.exe") {
    $pyExe = "$env:LOCALAPPDATA\Programs\DevTools\Python312\python.exe"
} else {
    $pyExe = "python"
}
Write-Host "[1/3] 사용 Python: $pyExe"

# 2. Ensure Cython & Setuptools & PyInstaller are installed
Write-Host "[2/3] Python 빌드 패키지(cython, setuptools, pyinstaller) 설치 확인 중..."
& $pyExe -m pip install --upgrade cython setuptools pyinstaller

# 3. Check MSVC cl.exe via harden_build.py --doctor
Write-Host "[3/3] Cython + MSVC x64 컴파일러 상태 진단 중..."
$docJson = & $pyExe build_tools\harden_build.py --doctor
$doc = $docJson | ConvertFrom-Json
Write-Host $docJson

if (-not $doc.has_msvc_cl) {
    if ($InstallMsvc) {
        Write-Host "`n[설치] winget으로 Microsoft Visual Studio 2022 C++ Build Tools(x64)를 설치합니다..." -ForegroundColor Yellow
        winget install --id Microsoft.VisualStudio.2022.BuildTools --exact --accept-package-agreements --accept-source-agreements --override "--quiet --wait --norestart --nocache --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
        Write-Host "`n[재진단] 설치 후 상태:" -ForegroundColor Green
        & $pyExe build_tools\harden_build.py --doctor
    } else {
        Write-Host "`n[안내] 현재 PC에 MSVC C++ 컴파일러(cl.exe)가 아직 설치되어 있지 않습니다." -ForegroundColor Yellow
        Write-Host "집 PC에서 최초 1회 아래 명령을 실행하면 무료 MSVC x64 컴파일러가 자동 설치됩니다:" -ForegroundColor Yellow
        Write-Host "  powershell -ExecutionPolicy Bypass -File build_tools\setup_hardened_env.ps1 -InstallMsvc" -ForegroundColor Green
    }
} else {
    Write-Host "`n[준비 완료] Cython + MSVC x64 네이티브(.pyd) 컴파일 환경이 100% 준비되었습니다!" -ForegroundColor Green
    Write-Host "이제 BUILD_HARDENED_INSTALLER.bat 을 실행하면 역공학 방지 단일 설치 EXE가 생성됩니다." -ForegroundColor Green
}
