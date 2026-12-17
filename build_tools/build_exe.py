"""One-command PyInstaller builder for ``PlayAssistant.exe`` (no .bat needed).

Usage:
    python build_tools/build_exe.py             # Fast onedir build -> dist/PlayAssistant/PlayAssistant.exe
    python build_tools/build_exe.py --onefile   # Single-file portable EXE -> dist/PlayAssistant.exe
    python build_tools/build_exe.py --console   # Keep console attached for debugging
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.icon_asset import ensure_exe_icon_file


def build_command(*, onefile: bool = False, console: bool = False, name: str = "PlayAssistant") -> list[str]:
    sep = ";" if sys.platform.startswith("win") else ":"
    ico_path = ensure_exe_icon_file(ROOT / "build" / "play_assistant.ico")
    datas = [
        (ROOT / "web_ui", "web_ui"),
        (ROOT / "games", "games"),
        (ROOT / "Database", "Database"),
    ]
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--name",
        name,
        "--icon",
        str(ico_path),
        "--onefile" if onefile else "--onedir",
        "--console" if console else "--windowed",
    ]
    for src, dst in datas:
        if src.exists():
            cmd.extend(["--add-data", f"{src}{sep}{dst}"])
    # Ensure optional local modules dynamically imported are bundled cleanly
    for hidden in (
        "app",
        "local_api",
        "companion_runtime",
        "core.api_platform_mixin",
        "core.capture_backends",
        "core.frame_broker",
        "core.game_data_loader",
        "core.game_pack",
        "core.hud_context",
        "core.icon_asset",
        "core.icon_override",
        "core.matching_math",
        "core.native_ocr",
        "core.safety_gate",
        "core.system_tray",
        "core.translation_rollback",
        "core.triage",
        "core.sample_collector",
        "games.hunger",
        "vision_v2",
    ):
        cmd.extend(["--hidden-import", hidden])
    cmd.append(str(ROOT / "launcher.py"))
    return cmd


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone PlayAssistant.exe via PyInstaller.")
    parser.add_argument("--onefile", action="store_true", help="Build a single-file portable EXE")
    parser.add_argument("--console", action="store_true", help="Attach console window for debug logging")
    parser.add_argument("--name", default="PlayAssistant", help="Output executable name")
    parser.add_argument("--dry-run", action="store_true", help="Print the PyInstaller command without executing")
    args = parser.parse_args()

    cmd = build_command(onefile=args.onefile, console=args.console, name=args.name)
    print("PyInstaller command:")
    print(" ", " ".join(cmd))
    if args.dry_run:
        return 0

    proc = subprocess.run(cmd, cwd=str(ROOT))
    if proc.returncode != 0:
        return proc.returncode

    out_exe = (
        ROOT / "dist" / f"{args.name}.exe"
        if args.onefile
        else ROOT / "dist" / args.name / f"{args.name}.exe"
    )
    print(f"\n[OK] Built executable: {out_exe}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
