"""Build or locate the Phase B Native Capture & Overlay Sidecar (`pa_overlay_sidecar.exe`).

Priority order (100% protocol-compatible `pa_overlay_ipc.v1` + `PASM` Shared Memory):
  1. Rust `pa-sidecar` release binary (`native_engine/target/release/pa_overlay_sidecar.exe`) when
     `cargo` is installed (the direct Phase C native engine crate).
  2. Pre-deployed `build/bin/pa_overlay_sidecar.exe` or PyInstaller frozen `_internal/pa_overlay_sidecar.exe`.
  3. Zero-dependency Windows built-in 64-bit compiler (`csc.exe /platform:x64 /optimize+ /unsafe`)
     compiling `build_tools/native_sidecar_bootstrap.cs` in ~0.9s on any clean Windows 10/11 PC.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

SIDECAR_EXE_NAME = "pa_overlay_sidecar.exe"


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def find_csc_x64() -> Path | None:
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    candidates = [
        windir / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe",
        windir / "Microsoft.NET" / "Framework" / "v4.0.30319" / "csc.exe",
    ]
    for c in candidates:
        if c.is_file():
            return c
    found = shutil.which("csc")
    return Path(found) if found else None


def build_sidecar_binary(*, prefer_rust: bool = True, force_rebuild: bool = False) -> Path:
    root = repo_root()
    out_dir = root / "build" / "bin"
    out_dir.mkdir(parents=True, exist_ok=True)
    target_exe = out_dir / SIDECAR_EXE_NAME

    # 1. Prefer Rust `pa-sidecar` crate whenever `cargo` is available
    cargo = shutil.which("cargo")
    if not cargo:
        user_cargo = Path.home() / ".cargo" / "bin" / "cargo.exe"
        if user_cargo.is_file():
            cargo = str(user_cargo)

    rust_manifest = root / "native_engine" / "Cargo.toml"
    rust_release_exe = root / "native_engine" / "target" / "release" / SIDECAR_EXE_NAME
    if prefer_rust and cargo and rust_manifest.is_file():
        if force_rebuild or not rust_release_exe.is_file():
            res = subprocess.run(
                [cargo, "build", "--manifest-path", str(rust_manifest), "--release", "-p", "pa-sidecar"],
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=180,
            )
            if res.returncode == 0 and rust_release_exe.is_file():
                shutil.copy2(rust_release_exe, target_exe)
                return target_exe
        elif rust_release_exe.is_file():
            shutil.copy2(rust_release_exe, target_exe)
            return target_exe

    # 2. Fallback: compile `native_sidecar_bootstrap.cs` via built-in x64 `csc.exe`
    cs_src = root / "build_tools" / "native_sidecar_bootstrap.cs"
    if not force_rebuild and target_exe.is_file() and cs_src.is_file():
        if target_exe.stat().st_mtime >= cs_src.stat().st_mtime:
            return target_exe

    csc = find_csc_x64()
    if csc is None or not cs_src.is_file():
        raise RuntimeError("Neither Rust cargo nor Windows x64 csc.exe was found to build pa_overlay_sidecar.exe")

    cmd = [
        str(csc),
        "/nologo",
        "/target:exe",
        "/platform:x64",
        "/optimize+",
        "/unsafe",
        f"/out:{target_exe}",
        str(cs_src),
    ]
    res = subprocess.run(
        cmd,
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if res.returncode != 0 or not target_exe.is_file():
        raise RuntimeError(f"Failed to build {SIDECAR_EXE_NAME}:\n{res.stdout}\n{res.stderr}")
    return target_exe


if __name__ == "__main__":
    force = "--force" in sys.argv
    built = build_sidecar_binary(force_rebuild=force)
    print(f"Built native sidecar: {built} ({built.stat().st_size:,} bytes)")
