# Play Assistant - Native Rust Overlay Engine (Phase B Sidecar -> Phase C Pure Rust) Toolchain Setup
param(
    [switch]$InstallToolchains
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

Write-Host "========================================================================" -ForegroundColor Cyan
Write-Host "  PLAY ASSISTANT - Native Rust Engine (Phase B -> Phase C) Build Check" -ForegroundColor Cyan
Write-Host "  Workspace: $repoRoot" -ForegroundColor DarkCyan
Write-Host "========================================================================" -ForegroundColor Cyan

function Find-Cargo {
    $c = Get-Command cargo -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
    if (-not $c -and (Test-Path "$env:USERPROFILE\.cargo\bin\cargo.exe")) {
        $env:PATH = "$env:USERPROFILE\.cargo\bin;$env:PATH"
        $c = "$env:USERPROFILE\.cargo\bin\cargo.exe"
    }
    return $c
}

function Test-MsvcInstalled {
    $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    if (Test-Path $vswhere) {
        $vcPath = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
        if ($vcPath) { return $true }
    }
    return $false
}

$cargoExe = Find-Cargo
$hasMsvc = Test-MsvcInstalled

Write-Host ("[CHECK] Rust Cargo : " + $(if ($cargoExe) { $cargoExe } else { "NOT INSTALLED" }))
Write-Host ("[CHECK] MSVC x64   : " + $(if ($hasMsvc) { "INSTALLED" } else { "NOT INSTALLED" }))

if ((-not $hasMsvc -or -not $cargoExe) -and $InstallToolchains) {
    if (-not $hasMsvc) {
        Write-Host "`n[1/2] Installing Microsoft Visual Studio 2022 C++ Build Tools (x64)..." -ForegroundColor Yellow
        winget install --id Microsoft.VisualStudio.2022.BuildTools --exact --accept-package-agreements --accept-source-agreements --override "--quiet --wait --norestart --nocache --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
        $hasMsvc = Test-MsvcInstalled
    }
    if (-not $cargoExe) {
        Write-Host "`n[2/2] Installing Rustup (stable-x86_64-pc-windows-msvc)..." -ForegroundColor Yellow
        $rustupInit = Join-Path $env:TEMP "rustup-init.exe"
        Invoke-WebRequest -Uri "https://win.rustup.rs/x86_64" -OutFile $rustupInit -UseBasicParsing
        & $rustupInit -y --default-toolchain stable-x86_64-pc-windows-msvc --profile minimal
        $cargoExe = Find-Cargo
    }
}

if ($cargoExe -and (Test-Path $cargoExe) -and $hasMsvc) {
    Write-Host "`n[BUILD] Compiling Rust workspace release binaries..." -ForegroundColor Green
    & $cargoExe build --manifest-path (Join-Path $repoRoot "native_engine\Cargo.toml") --release
    if ($LASTEXITCODE -ne 0) {
        throw "cargo build failed with exit code $LASTEXITCODE"
    }
    $outDir = Join-Path $repoRoot "build\bin"
    New-Item -ItemType Directory -Force -Path $outDir | Out-Null

    $builtSidecar = Join-Path $repoRoot "native_engine\target\release\pa_overlay_sidecar.exe"
    if (Test-Path $builtSidecar) {
        $destExe = Join-Path $outDir "pa_overlay_sidecar.exe"
        Get-Process -Name "pa_overlay_sidecar" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 150
        Copy-Item -Path $builtSidecar -Destination $destExe -Force
        $sizeKb = [math]::Round((Get-Item $destExe).Length / 1KB, 1)
        Write-Host "[DEPLOY] Rust sidecar deployed: $destExe ($sizeKb KB)" -ForegroundColor Green
        $pong = '{"id":1,"cmd":"ping"}' | & $destExe
        Write-Host "[VERIFY] Sidecar pong: $pong" -ForegroundColor Cyan
    }

    $builtApp = Join-Path $repoRoot "native_engine\target\release\PlayAssistant.exe"
    if (Test-Path $builtApp) {
        Get-Process -Name "PlayAssistant","PlayAssistantNative" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 150
        Copy-Item -Path $builtApp -Destination (Join-Path $outDir "PlayAssistant.exe") -Force
        Copy-Item -Path $builtApp -Destination (Join-Path $outDir "PlayAssistantNative.exe") -Force
        $distDir = Join-Path $repoRoot "dist"
        New-Item -ItemType Directory -Force -Path $distDir | Out-Null
        $destDist = Join-Path $distDir "PlayAssistant.exe"
        Copy-Item -Path $builtApp -Destination $destDist -Force
        $appMb = [math]::Round((Get-Item $destDist).Length / 1MB, 2)
        Write-Host "[DEPLOY] Standalone Pure Native EXE deployed: $destDist ($appMb MB)" -ForegroundColor Green
    }
} elseif (-not $hasMsvc) {
    Write-Host "`n[INFO] MSVC C++ Build Tools (x64) not installed yet. Run in Admin PowerShell:" -ForegroundColor Yellow
    Write-Host "  powershell -ExecutionPolicy Bypass -File `"$repoRoot\build_tools\setup_native_rust.ps1`" -InstallToolchains" -ForegroundColor Green
}
