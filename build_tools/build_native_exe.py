"""Build Pure-Rust Standalone Single-File `dist/PlayAssistant.exe` & `dist/PlayAssistant_Native_Setup.exe`.

Produces:
  1. `dist/PlayAssistant.exe` (~4.6 MB, 100% standalone single-file portable native executable:
     tactical `.ico` embedded, `web_ui/*` + `games/*` embedded in RAM, zero Python, zero Tcl/Tk,
     zero `_internal/` folder — can be copied anywhere on Windows and double-clicked directly!).
  2. `dist/PlayAssistant_Native/PlayAssistant.exe` + `dist/PlayAssistant_Native_Setup.exe`
     (1-click Windows installer with Windows OCR check, Desktop/Start-Menu shortcuts & Uninstaller).
  3. `build/bin/pa_overlay_sidecar.exe` + `build/bin/PlayAssistant.exe` (+ `PlayAssistantNative.exe` alias).
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.icon_asset import ensure_exe_icon_file


def find_cargo() -> Path:
    which_c = shutil.which("cargo")
    if which_c:
        return Path(which_c)
    home_c = Path.home() / ".cargo" / "bin" / "cargo.exe"
    if home_c.is_file():
        return home_c
    raise FileNotFoundError("Rust cargo.exe not found. Run SETUP_NATIVE_RUST.bat first.")


def build_pure_native_executables(*, build_setup: bool = True) -> dict:
    ico_path = ensure_exe_icon_file(ROOT / "build" / "play_assistant.ico")
    cargo = find_cargo()
    manifest_toml = ROOT / "native_engine" / "Cargo.toml"

    print("[1/3] Compiling 7-crate Pure Rust workspace (--release, LTO, embedded web_ui + games + .ico)...")
    res = subprocess.run(
        [str(cargo), "build", "--manifest-path", str(manifest_toml), "--release"],
        cwd=str(ROOT),
    )
    if res.returncode != 0:
        raise RuntimeError(f"cargo build --release failed (exit code {res.returncode})")

    rel_dir = ROOT / "native_engine" / "target" / "release"
    built_app = rel_dir / "PlayAssistant.exe"
    built_sidecar = rel_dir / "pa_overlay_sidecar.exe"
    if not built_app.is_file():
        raise FileNotFoundError(f"Expected compiled binary not found: {built_app}")

    bin_dir = ROOT / "build" / "bin"
    dist_dir = ROOT / "dist"
    native_pkg_dir = dist_dir / "PlayAssistant_Native"
    bin_dir.mkdir(parents=True, exist_ok=True)
    dist_dir.mkdir(parents=True, exist_ok=True)
    native_pkg_dir.mkdir(parents=True, exist_ok=True)

    # Deploy sidecar + portable single-file PlayAssistant.exe
    if built_sidecar.is_file():
        shutil.copy2(built_sidecar, bin_dir / "pa_overlay_sidecar.exe")

    portable_exe = dist_dir / "PlayAssistant.exe"
    for dst in (
        portable_exe,
        native_pkg_dir / "PlayAssistant.exe",
        bin_dir / "PlayAssistant.exe",
        bin_dir / "PlayAssistantNative.exe",
    ):
        shutil.copy2(built_app, dst)

    portable_mb = round(portable_exe.stat().st_size / (1024 * 1024), 2)
    print(f"[2/3] Standalone Single-File Portable EXE ready: {portable_exe} ({portable_mb} MB)")

    setup_exe_path: Path | None = None
    setup_mb = 0.0
    if build_setup:
        from build_tools.build_installer import (
            compile_bootstrapper_exe,
            create_payload_zip,
            find_csc_compiler,
        )

        csc = find_csc_compiler()
        cs_source = ROOT / "build_tools" / "installer_bootstrap.cs"
        ver_file = ROOT / "build" / "native_installer_version.txt"
        base_ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip() if (ROOT / "VERSION").is_file() else "4.2.0"
        ver_file.write_text(f"{base_ver}-native\n", encoding="utf-8")

        uninstaller_exe = native_pkg_dir / "Uninstall_PlayAssistant.exe"
        compile_bootstrapper_exe(
            csc_path=csc,
            cs_source=cs_source,
            ico_path=ico_path,
            version_txt=ver_file,
            out_exe=uninstaller_exe,
            uninstaller_only=True,
        )
        payload_zip = ROOT / "build" / "native_installer_payload.zip"
        create_payload_zip(native_pkg_dir, payload_zip)

        setup_exe_path = dist_dir / "PlayAssistant_Native_Setup.exe"
        compile_bootstrapper_exe(
            csc_path=csc,
            cs_source=cs_source,
            ico_path=ico_path,
            version_txt=ver_file,
            out_exe=setup_exe_path,
            payload_zip=payload_zip,
            uninstaller_only=False,
        )
        probe = subprocess.run(
            [str(setup_exe_path), "--self-test"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if probe.returncode != 0:
            raise RuntimeError(f"PlayAssistant_Native_Setup.exe --self-test failed: {probe.stdout}")
        setup_mb = round(setup_exe_path.stat().st_size / (1024 * 1024), 2)
        print(f"[3/3] Single-File Native Setup Installer ready: {setup_exe_path} ({setup_mb} MB)")

    def _sha256(p: Path) -> str:
        h = hashlib.sha256()
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest().upper()

    base_ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip() if (ROOT / "VERSION").is_file() else "4.5.0"
    portable_sha = _sha256(portable_exe)
    setup_sha = _sha256(setup_exe_path) if (setup_exe_path and setup_exe_path.is_file()) else None
    summary = {
        "ok": True,
        "version": f"{base_ver}-native",
        "portable_exe": str(portable_exe),
        "portable_size_mb": portable_mb,
        "portable_sha256": portable_sha,
        "setup_exe": str(setup_exe_path) if setup_exe_path else None,
        "setup_size_mb": setup_mb,
        "setup_sha256": setup_sha,
    }
    (dist_dir / "NATIVE_BUILD_MANIFEST.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    trust_manifest = {
        "schema": "play_assistant.build_trust_manifest.v1",
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "version": f"{base_ver}-native",
        "artifacts": {
            "PlayAssistant.exe": {
                "size_bytes": portable_exe.stat().st_size,
                "size_mb": portable_mb,
                "sha256": portable_sha,
            },
            **(
                {
                    "PlayAssistant_Native_Setup.exe": {
                        "size_bytes": setup_exe_path.stat().st_size,
                        "size_mb": setup_mb,
                        "sha256": setup_sha,
                    }
                }
                if (setup_exe_path and setup_exe_path.is_file())
                else {}
            ),
        },
        "transparency_attestation": {
            "obfuscated_or_packed": False,
            "offline_first": True,
            "zero_game_api_required": True,
            "zero_ads_zero_telemetry": True,
            "memory_read_or_write": False,
            "dll_injection_or_dx_hook": False,
            "packet_inspection": False,
            "input_automation_or_macro": False,
            "combat_assist_features": False,
            "compositor_backends": ["dcomp_d3d11", "gdi_layered"],
            "capture_backends": ["dxgi_duplication", "gdi_bitblt"],
            "input_adapters": ["dxgi_duplication", "gdi_bitblt_fallback", "file_locres_readonly"],
        },
    }
    (dist_dir / "BUILD_TRUST_MANIFEST.json").write_text(
        json.dumps(trust_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # [4/4] Clean Public Distribution Bundle (`dist/PlayAssistant_Public_vX.Y.Z/` + Release ZIP)
    # Strictly contains ONLY public binaries, transparency manifest, and consumer Quick-Start guide
    # (0 personal DB, 0 third-party `.locres`/`.zip`, 0 logs, 0 screenshots).
    pub_dir = dist_dir / f"PlayAssistant_Public_v{base_ver}"
    if pub_dir.exists():
        shutil.rmtree(pub_dir)
    pub_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(portable_exe, pub_dir / "PlayAssistant.exe")
    if setup_exe_path and setup_exe_path.is_file():
        shutil.copy2(setup_exe_path, pub_dir / "PlayAssistant_Native_Setup.exe")
    shutil.copy2(dist_dir / "BUILD_TRUST_MANIFEST.json", pub_dir / "BUILD_TRUST_MANIFEST.json")

    user_guide = f"""======================================================================
 Play Assistant v{base_ver}-native (공개 배포판 · 오프라인 로컬 어시스턴트)
======================================================================

[1] 설치 및 실행 방법 (택 1)
  - 권장 (설치형): PlayAssistant_Native_Setup.exe 실행
      → Windows 한국어/영어 OCR 자동 점검 · 바탕화면 아이콘 생성 · 제거기 지원
  - 무설치 (휴대용): PlayAssistant.exe 를 원하는 폴더에 두고 바로 더블클릭

[2] 게임 디스플레이 권장 설정 (프레임 저하 0%)
  - 게임 그래픽 설정 → 화면 모드를 반드시 [전체 창 화면 (Borderless Windowed)]으로 설정하세요.
  - 독점 전체화면(Fullscreen)에서는 Windows DWM 정책상 오버레이 시 프레임 저하가 발생할 수 있습니다.

[3] 핵심 단축키
  - F4          : 창고·가방 스캔 (스크롤 내리며 반복 누르면 중복 없이 자동 이어붙이기)
  - Shift + F4  : 스캔한 창고 재고를 내 DB에 반영
  - F5          : 일지 / 우측 퀘스트 추적기 자동 동기화 (게임 F9/F10 무충돌)
  - F6          : 모든 인게임 오버레이 즉시 완전 숨김 / 다시 켜기
  - M / ]       : 지도 열면 퀘스트·북마크 핀 자동 표시 (Alt+] 자동/수동 전환)
  - 휠클릭 / Alt+T : 지도 위 이번 판 임시 핑 찍기/해제 (상단 60fps 나침반 연동)
  - Alt + B     : 영구 북마크 저장 · Delete / Alt+X : 커서 위 핀 삭제
  - [           : 능력·숙련·경험치·직업·외형·샤토 제작 통합 스캔
  - \\ (역슬래시): 클릭 없는 6방향 빠른 액션 휠 (설정에서 마우스 측면 버튼 변경 가능)
  - Alt + V     : 상단 나침반 잠깐 보기 모드(Peek) 즉시 깨우기

[4] 화면 크기 조절 팁 (대시보드 http://127.0.0.1:39421)
  - 모든 화면의 좌우 경계선과 창고 미러 보드 우측 테두리를 엑셀 칸처럼 드래그해 크기를 바꿀 수 있습니다.
  - 경계선을 더블클릭하면 기본 크기로 즉시 복원됩니다.

[5] 안전 및 개인정보 안내
  - 본 프로그램은 게임 메모리 읽기/쓰기, DLL 인젝션, 패킷 분석, 자동 조작(매크로), 전투 보조 기능을 일절 포함하지 않습니다.
  - 모든 재고·퀘스트·프로필 데이터는 사용자 PC 로컬(%LOCALAPPDATA%)에만 저장됩니다.
  - 파일 무결성(SHA-256) 및 비개입 증명서는 함께 동봉된 BUILD_TRUST_MANIFEST.json에서 확인할 수 있습니다.
  - 다국어(한국어 / English / 简体中文 / 日本語): 설치 화면 또는 첫 화면(출격 브리핑)에서 즉시 선택 가능합니다.
  - 버그 제보 / 피드백: gasigogi14@gmail.com · Discord: thirty30. (앱 좌하단 [버그 제보 / 피드백] 버튼에서 1클릭 복사)
"""
    (pub_dir / "사용설명서.txt").write_text(user_guide, encoding="utf-8")

    release_zip = dist_dir / f"PlayAssistant_v{base_ver}_Release.zip"
    if release_zip.exists():
        release_zip.unlink()
    forbidden_exts = {".db", ".sqlite", ".sqlite3", ".locres", ".pak", ".env", ".log", ".png", ".jpg", ".mp4"}
    with zipfile.ZipFile(release_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in sorted(pub_dir.iterdir()):
            if item.suffix.lower() in forbidden_exts:
                raise RuntimeError(f"Blocked forbidden file in public release: {item.name}")
            zf.write(item, arcname=item.name)
    zip_mb = round(release_zip.stat().st_size / (1024 * 1024), 2)
    zip_sha = _sha256(release_zip)
    summary["public_release_dir"] = str(pub_dir)
    summary["public_release_zip"] = str(release_zip)
    summary["public_release_zip_mb"] = zip_mb
    summary["public_release_zip_sha256"] = zip_sha
    (dist_dir / "NATIVE_BUILD_MANIFEST.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[4/4] Public Distribution Release ZIP ready: {release_zip} ({zip_mb} MB)")
    return summary


if __name__ == "__main__":
    no_setup = "--no-setup" in sys.argv
    build_pure_native_executables(build_setup=not no_setup)
