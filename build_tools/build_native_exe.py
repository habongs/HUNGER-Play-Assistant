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
    return summary


if __name__ == "__main__":
    no_setup = "--no-setup" in sys.argv
    build_pure_native_executables(build_setup=not no_setup)
