"""Single-File Distributable Windows Installer Builder (`PlayAssistant_Setup.exe`, `v3.0.0`).

Packages the self-contained Zero-OpenCV PyInstaller `--onedir` bundle (`dist/PlayAssistant/`)
into ONE standalone Windows installer executable (`dist/PlayAssistant_Setup_v<ver>.exe` and
`dist/PlayAssistant_Setup.exe`) using Windows' built-in `.NET Framework 4.x` `csc.exe` compiler
(zero external installer software such as Inno Setup or NSIS required!).

What the resulting single `.exe` does on any clean Windows 10/11 x64 PC:
  1. Checks prerequisites (Windows `ko`/`en-US` OCR language packs, Edge/Chrome `--app` host,
     running older PlayAssistant instance) and offers automatic installation of missing Windows OCR.
  2. Gracefully shuts down any running older PlayAssistant instance (`POST /api/system/shutdown`).
  3. Extracts the complete self-contained runtime (`Python + Tcl/Tk + NumPy + Pillow + Native SIMD
     Vision + Win32 ARGB Overlay + Web UI + Game Packs`) into `%LOCALAPPDATA%\\Programs\\PlayAssistant`.
  4. Creates Desktop & Start Menu `Play Assistant` shortcuts + registers `Uninstall_PlayAssistant.exe`
     in Windows `Settings -> Apps -> Installed Apps` (`HKCU\\...\\Uninstall\\PlayAssistant`).
  5. Launches `PlayAssistant.exe` immediately (preserving 100% of personal SQLite data on upgrades).

Security & AGENTS.md Rule #4 Guard:
  - Strictly blocks `.sqlite3`, `.db`, `.env`, `.log`, `.locres`, `.pak`, `.ucas`, `.utoc` from ever
    entering the distributable payload archive.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.api_service import APP_VERSION
from core.icon_asset import ensure_exe_icon_file
from core.tcl_env import ensure_tcl_tk_environment

ensure_tcl_tk_environment()

FORBIDDEN_PAYLOAD_SUFFIXES: frozenset[str] = frozenset(
    {
        ".sqlite",
        ".sqlite3",
        ".db",
        ".db-wal",
        ".db-shm",
        ".env",
        ".log",
        ".locres",
        ".pak",
        ".ucas",
        ".utoc",
    }
)
FORBIDDEN_PAYLOAD_NAMES: frozenset[str] = frozenset(
    {
        "items_db.json",
        ".env",
        "launcher_config.json",
    }
)


def find_csc_compiler() -> Path:
    """Locate Windows' built-in 64-bit .NET Framework 4.x C# compiler (`csc.exe`)."""
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    candidates = [
        windir / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe",
        windir / "Microsoft.NET" / "Framework" / "v4.0.30319" / "csc.exe",
    ]
    which_csc = shutil.which("csc")
    if which_csc:
        candidates.append(Path(which_csc))
    for cand in candidates:
        if cand.is_file():
            return cand
    raise FileNotFoundError(
        "Windows 내장 C# 컴파일러(csc.exe)를 찾을 수 없습니다: "
        r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    )


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def is_allowed_payload_file(rel_path: Path) -> bool:
    """Ensure personal DBs, `.env`, logs, and third-party `.locres`/`.pak` never leak into installer."""
    name_low = rel_path.name.lower()
    if name_low in FORBIDDEN_PAYLOAD_NAMES:
        return False
    for suf in FORBIDDEN_PAYLOAD_SUFFIXES:
        if name_low.endswith(suf):
            return False
    parts_low = {p.lower() for p in rel_path.parts}
    if "samples" in parts_low or "logs" in parts_low:
        return False
    return True


def create_payload_zip(source_app_dir: Path, out_zip_path: Path) -> dict[str, int]:
    """Compress `dist/PlayAssistant/` into `build/installer_payload.zip` with strict privacy filtering."""
    if not (source_app_dir / "PlayAssistant.exe").is_file():
        raise FileNotFoundError(f"패키징 원본 PlayAssistant.exe가 없습니다: {source_app_dir}")

    out_zip_path.parent.mkdir(parents=True, exist_ok=True)
    file_count = 0
    skipped_count = 0
    uncompressed_bytes = 0

    with zipfile.ZipFile(out_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for item in sorted(source_app_dir.rglob("*")):
            if not item.is_file():
                continue
            rel = item.relative_to(source_app_dir)
            if not is_allowed_payload_file(rel):
                skipped_count += 1
                continue
            arcname = rel.as_posix()
            zf.write(item, arcname=arcname)
            file_count += 1
            uncompressed_bytes += item.stat().st_size

    return {
        "file_count": file_count,
        "skipped_count": skipped_count,
        "uncompressed_bytes": uncompressed_bytes,
        "compressed_bytes": out_zip_path.stat().st_size,
    }


def compile_bootstrapper_exe(
    *,
    csc_path: Path,
    cs_source: Path,
    ico_path: Path,
    version_txt: Path,
    out_exe: Path,
    payload_zip: Path | None = None,
    uninstaller_only: bool = False,
) -> None:
    """Compile `installer_bootstrap.cs` into a native WinForms x64 `.exe`."""
    out_exe.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(csc_path),
        "/nologo",
        "/target:winexe",
        "/platform:x64",
        "/optimize+",
        f"/win32icon:{ico_path}",
        "/r:System.dll",
        "/r:System.Core.dll",
        "/r:System.Drawing.dll",
        "/r:System.Windows.Forms.dll",
        "/r:System.IO.Compression.dll",
        "/r:System.IO.Compression.FileSystem.dll",
        f"/resource:{version_txt},PlayAssistantVersion.txt",
    ]
    if uninstaller_only:
        cmd.append("/define:UNINSTALLER_ONLY")
    elif payload_zip is not None:
        cmd.append(f"/resource:{payload_zip},PlayAssistantPayload.zip")
    cmd.extend([f"/out:{out_exe}", str(cs_source)])

    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    if proc.returncode != 0 or not out_exe.is_file():
        err = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        raise RuntimeError(f"단일 설치 EXE 컴파일 실패 (csc.exe exit {proc.returncode}):\n{err}")


def build_distributable_installer(
    *,
    skip_pyinstaller: bool = False,
    hardened: bool = False,
    require_cython: bool = False,
    dist_dir: Path | None = None,
    build_dir: Path | None = None,
    source_app_dir: Path | None = None,
) -> dict:
    """End-to-end builder producing `dist/PlayAssistant_Setup_v<ver>.exe` (or `*_Hardened.exe`)."""
    dist_root = Path(dist_dir) if dist_dir is not None else (ROOT / "dist")
    work_root = Path(build_dir) if build_dir is not None else (ROOT / "build")
    app_dir = Path(source_app_dir) if source_app_dir is not None else (dist_root / "PlayAssistant")

    hardened_audit: dict | None = None
    if hardened and not skip_pyinstaller:
        from build_tools.harden_build import build_hardened_onedir

        hardened_audit = build_hardened_onedir(
            require_cython=require_cython,
            dist_dir=dist_root,
            build_dir=work_root,
            exe_name=app_dir.name,
        )
    elif not skip_pyinstaller:
        from build_tools import build_exe

        rc = build_exe.main(["--profile", "standard"])
        if rc != 0:
            raise RuntimeError(f"PyInstaller 표준 빌드 실패 (exit code {rc})")

    if not (app_dir / "PlayAssistant.exe").is_file():
        raise FileNotFoundError(
            f"패키징할 '{app_dir / 'PlayAssistant.exe'}'가 없습니다. --skip-pyinstaller 없이 실행하세요."
        )

    csc = find_csc_compiler()
    cs_source = ROOT / "build_tools" / "installer_bootstrap.cs"
    ico_path = ensure_exe_icon_file(work_root / "play_assistant.ico")
    work_root.mkdir(parents=True, exist_ok=True)
    ver_file = work_root / "installer_version.txt"
    ver_file.write_text(f"{APP_VERSION}\n", encoding="utf-8")

    # 1. Compile tiny (~28 KB) standalone Uninstaller into the app folder before archiving
    uninstaller_exe = app_dir / "Uninstall_PlayAssistant.exe"
    compile_bootstrapper_exe(
        csc_path=csc,
        cs_source=cs_source,
        ico_path=ico_path,
        version_txt=ver_file,
        out_exe=uninstaller_exe,
        uninstaller_only=True,
    )

    # 2. Compress `dist/PlayAssistant/` into `build/installer_payload.zip`
    payload_zip = work_root / "installer_payload.zip"
    zip_stats = create_payload_zip(app_dir, payload_zip)

    # 3. Compile single-file distributable `PlayAssistant_Setup_v<ver>[_Hardened].exe`
    suffix = "_Hardened" if hardened else ""
    versioned_setup = dist_root / f"PlayAssistant_Setup_v{APP_VERSION}{suffix}.exe"
    latest_setup = dist_root / ("PlayAssistant_Setup_Hardened.exe" if hardened else "PlayAssistant_Setup.exe")
    compile_bootstrapper_exe(
        csc_path=csc,
        cs_source=cs_source,
        ico_path=ico_path,
        version_txt=ver_file,
        out_exe=versioned_setup,
        payload_zip=payload_zip,
        uninstaller_only=False,
    )
    shutil.copy2(versioned_setup, latest_setup)
    if hardened:
        # Also keep `dist/PlayAssistant_Setup.exe` pointing to the latest hardened installer for 1-file sharing
        shutil.copy2(versioned_setup, dist_root / "PlayAssistant_Setup.exe")

    # 4. Run built-in `--self-test` on the compiled single-file installer
    probe = subprocess.run(
        [str(versioned_setup), "--self-test"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if probe.returncode != 0:
        raise RuntimeError(f"단일 설치 EXE 자가검증(--self-test) 실패: {probe.stdout} {probe.stderr}")
    self_test_report = json.loads((probe.stdout or "{}").strip())

    setup_bytes = versioned_setup.stat().st_size
    manifest = {
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "version": APP_VERSION,
        "hardened": bool(hardened),
        "hardened_level": hardened_audit.get("hardened_level") if hardened_audit else "standard",
        "installer_exe": str(versioned_setup),
        "installer_alias_exe": str(latest_setup),
        "installer_size_mb": round(setup_bytes / (1024 * 1024), 2),
        "installer_sha256": _sha256_file(versioned_setup),
        "payload_stats": zip_stats,
        "self_test": self_test_report,
        "hardened_audit": hardened_audit,
    }
    manifest_path = dist_root / "INSTALLER_MANIFEST.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build single-file distributable PlayAssistant_Setup.exe installer."
    )
    parser.add_argument(
        "--skip-pyinstaller",
        action="store_true",
        help="Reuse existing dist/PlayAssistant folder without re-running PyInstaller",
    )
    parser.add_argument(
        "--hardened",
        action="store_true",
        help="Enable anti-reverse-engineering hardened build (Cython .pyd + Ephemeral Encrypted Vault + JS Obfuscation)",
    )
    parser.add_argument(
        "--require-cython",
        action="store_true",
        help="With --hardened, fail if Cython or MSVC cl.exe is missing instead of falling back to AST+Vault mode",
    )
    args = parser.parse_args(argv)

    mode_str = "HARDENED Anti-RE" if args.hardened else "Standard"
    print(f"=== Building Single-File Distributable Installer (v{APP_VERSION} · {mode_str}) ===")
    manifest = build_distributable_installer(
        skip_pyinstaller=args.skip_pyinstaller,
        hardened=args.hardened,
        require_cython=args.require_cython,
    )
    print(f"[OK] Single-File Setup EXE : {manifest['installer_exe']} ({manifest['installer_size_mb']} MB)")
    print(f"[OK] Convenience Copy      : {manifest['installer_alias_exe']}")
    print(f"[OK] Payload Entries       : {manifest['self_test'].get('payload_entries')} files")
    print(f"[OK] SHA-256               : {manifest['installer_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
