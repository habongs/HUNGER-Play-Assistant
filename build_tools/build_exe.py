"""Multi-profile PyInstaller builder for ``PlayAssistant.exe`` (`v2.1.0`).

Supports side-by-side build variants in ``dist/`` so every packaging profile can be
tested independently on the gaming PC:
  - ``standard`` : ``dist/PlayAssistant/PlayAssistant.exe`` (fast `--onedir --windowed`, recommended daily build)
  - ``portable`` : ``dist/PlayAssistant_Portable.exe`` (single-file `--onefile --windowed` portable EXE)
  - ``diag``     : ``dist/PlayAssistant_Diag/PlayAssistant_Diag.exe`` (`--onedir --console` live telemetry/debug build)
  - ``all``      : Builds all 3 profiles side-by-side + writes ``dist/BUILD_MANIFEST.json`` & scenario launchers

Usage:
    python build_tools/build_exe.py                      # Default: standard profile
    python build_tools/build_exe.py --profile all        # Build all 3 EXE variants + test launchers
    python build_tools/build_exe.py --profile portable   # Build single-file portable EXE
    python build_tools/build_exe.py --profile diag       # Build console diagnostic EXE
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.icon_asset import ensure_exe_icon_file
from core.tcl_env import ensure_tcl_tk_environment, resolve_real_python_executable

ensure_tcl_tk_environment()


@dataclass(frozen=True)
class BuildProfile:
    profile_id: str
    exe_stem: str
    onefile: bool
    console: bool
    description_ko: str

    def output_exe_path(self, dist_root: Path | None = None) -> Path:
        d = dist_root if dist_root is not None else (ROOT / "dist")
        if self.onefile:
            return d / f"{self.exe_stem}.exe"
        return d / self.exe_stem / f"{self.exe_stem}.exe"


BUILD_PROFILES: dict[str, BuildProfile] = {
    "standard": BuildProfile(
        profile_id="standard",
        exe_stem="PlayAssistant",
        onefile=False,
        console=False,
        description_ko="표준 폴더형 무콘솔 빌드 (기동 속도 최우선 · 실사용 기본)",
    ),
    "portable": BuildProfile(
        profile_id="portable",
        exe_stem="PlayAssistant_Portable",
        onefile=True,
        console=False,
        description_ko="단일 파일 포터블 무콘솔 빌드 (파일 1개 단독 휴대용)",
    ),
    "diag": BuildProfile(
        profile_id="diag",
        exe_stem="PlayAssistant_Diag",
        onefile=False,
        console=True,
        description_ko="콘솔 진단 빌드 (실게임 QHD/DPI/OCR/트레이 실시간 로그 확인용)",
    ),
}

HIDDEN_IMPORTS: tuple[str, ...] = (
    "app",
    "compass_overlay",
    "local_api",
    "companion_runtime",
    "core.ai_commander",
    "core.api_platform_mixin",
    "core.asset_vault",
    "core.capture_backends",
    "core.dcomp_hud",
    "core.desktop_launcher",
    "core.dxgi_capture",
    "core.frame_broker",
    "core.game_data_loader",
    "core.game_pack",
    "core.hud_context",
    "core.icon_asset",
    "core.icon_override",
    "core.inventory_mirror",
    "core.item_locations",
    "core.launch_hub_tk",
    "core.map_bookmarks",
    "core.mastery_roadmap",
    "core.matching_math",
    "core.metaforge_analyzer",
    "core.metaforge_collector",
    "core.metaforge_db_sync",
    "core.native_ocr",
    "core.native_sidecar",
    "core.onboarding",
    "core.overlay_engine",
    "core.profession_cosmetics",
    "core.profile_backup",
    "core.raid_analytics",
    "core.safety_gate",
    "core.shop_passive_reader",
    "core.system_tray",
    "core.tcl_env",
    "core.translation_rollback",
    "core.triage",
    "core.vision_ops",
    "core.win32_window",
    "core.sample_collector",
    "games.hunger",
    "games.hunger.cosmetic_craft_ocr",
    "games.hunger.growth_ocr",
    "tools.sync_companion_cosmetics",
    "tools.sync_companion_item_locations",
    "vision_v2",
)

# Exclude bloated ~90 MB OpenCV binaries by default — PlayAssistant uses core.vision_ops (NumPy+Pillow SIMD)
EXCLUDED_MODULES: tuple[str, ...] = ("cv2",)


def build_command(
    *,
    onefile: bool = False,
    console: bool = False,
    name: str = "PlayAssistant",
    include_cv2: bool = False,
) -> list[str]:
    sep = ";" if sys.platform.startswith("win") else ":"
    ico_path = ensure_exe_icon_file(ROOT / "build" / "play_assistant.ico")
    datas = [
        (ROOT / "web_ui", "web_ui"),
        (ROOT / "games", "games"),
        (ROOT / "Database", "Database"),
    ]
    try:
        from build_tools.build_native_sidecar import build_sidecar_binary

        sidecar_exe = build_sidecar_binary(prefer_rust=True, force_rebuild=False)
        if sidecar_exe.is_file():
            datas.append((sidecar_exe, "."))
    except Exception:
        pass
    real_py = resolve_real_python_executable(windowless=False)
    cmd = [
        str(real_py),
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
    for hidden in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", hidden])
    if not include_cv2:
        for ex in EXCLUDED_MODULES:
            cmd.extend(["--exclude-module", ex])
    cmd.append(str(ROOT / "launcher.py"))
    return cmd


def resolve_profiles_to_build(profile_arg: str, *, onefile_flag: bool = False, console_flag: bool = False, custom_name: str | None = None) -> list[BuildProfile]:
    key = (profile_arg or "standard").strip().lower()
    if key == "all":
        return [BUILD_PROFILES["standard"], BUILD_PROFILES["portable"], BUILD_PROFILES["diag"]]
    if custom_name or onefile_flag or console_flag:
        base = BUILD_PROFILES.get(key, BUILD_PROFILES["standard"])
        return [
            BuildProfile(
                profile_id=base.profile_id,
                exe_stem=custom_name or base.exe_stem,
                onefile=bool(onefile_flag or base.onefile),
                console=bool(console_flag or base.console),
                description_ko=base.description_ko,
            )
        ]
    if key not in BUILD_PROFILES:
        raise ValueError(f"Unknown build profile: {profile_arg!r}. Choose from {list(BUILD_PROFILES) + ['all']}")
    return [BUILD_PROFILES[key]]


def write_dist_scenario_launchers(dist_dir: Path) -> list[str]:
    """Write 1-click scenario test `.bat` launchers inside ``dist/`` for home PC testing."""
    dist_dir.mkdir(parents=True, exist_ok=True)
    scenarios = {
        "TEST_1_GAME_SAFETY_HUB.bat": (
            '@echo off\r\ncd /d "%~dp0"\r\n'
            'start "" "PlayAssistant\\PlayAssistant.exe" --hub\r\n'
        ),
        "TEST_2_TRAY_RESIDENT_QUIET.bat": (
            '@echo off\r\ncd /d "%~dp0"\r\n'
            'start "" "PlayAssistant\\PlayAssistant.exe" --minimized-tray\r\n'
        ),
        "TEST_3_TARKOV_PACK.bat": (
            '@echo off\r\ncd /d "%~dp0"\r\n'
            'start "" "PlayAssistant\\PlayAssistant.exe" --game tarkov --hub\r\n'
        ),
        "TEST_4_COD_SECOND_SCREEN_SAFE.bat": (
            '@echo off\r\ncd /d "%~dp0"\r\n'
            'start "" "PlayAssistant\\PlayAssistant.exe" --game tactical_fps --hub\r\n'
        ),
        "TEST_5_DIAG_CONSOLE.bat": (
            '@echo off\r\ncd /d "%~dp0"\r\n'
            '"PlayAssistant_Diag\\PlayAssistant_Diag.exe" --hub\r\npause\r\n'
        ),
    }
    written: list[str] = []
    for fname, content in scenarios.items():
        fpath = dist_dir / fname
        fpath.write_text(content, encoding="utf-8")
        written.append(str(fpath))
    return written


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _git_head_short() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT), text=True, timeout=3)
        return out.strip()
    except Exception:
        return "unknown"


def write_build_manifest(dist_dir: Path, built_records: list[dict], *, include_cv2: bool = False) -> Path:
    from core.vision_ops import BACKEND_NAME, HAS_NATIVE_VISION

    manifest = {
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": _git_head_short(),
        "python_executable": sys.executable,
        "python_version": sys.version.split()[0],
        "vision_backend": BACKEND_NAME,
        "native_vision_available": HAS_NATIVE_VISION,
        "excluded_opencv_bloat": not include_cv2,
        "bundled_opencv": bool(include_cv2 and importlib.util.find_spec("cv2") is not None),
        "builds": built_records,
    }
    out = dist_dir / "BUILD_MANIFEST.json"
    dist_dir.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def _check_target_unlocked(out_exe: Path) -> str | None:
    """Return an error message if an existing EXE/folder appears locked by a running process."""
    if not out_exe.exists():
        return None
    try:
        with out_exe.open("r+b"):
            pass
    except PermissionError:
        return (
            f"실행 중인 '{out_exe.name}' 프로세스가 파일을 잠그고 있습니다. "
            "기존 프로그램을 완전히 종료한 뒤 다시 빌드하세요 (불완전 삭제 방지)."
        )
    except OSError:
        pass
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build standalone PlayAssistant.exe variants via PyInstaller.")
    parser.add_argument(
        "--profile",
        default="standard",
        choices=["standard", "portable", "diag", "all"],
        help="Build variant profile (default: standard; use 'all' to build all 3 side-by-side)",
    )
    parser.add_argument("--onefile", action="store_true", help="Override: build a single-file portable EXE")
    parser.add_argument("--console", action="store_true", help="Override: attach console window for debug logging")
    parser.add_argument("--name", default=None, help="Optional custom output executable stem")
    parser.add_argument("--dry-run", action="store_true", help="Print the PyInstaller command(s) without executing")
    args = parser.parse_args(argv)

    profiles = resolve_profiles_to_build(
        args.profile,
        onefile_flag=args.onefile,
        console_flag=args.console,
        custom_name=args.name,
    )

    built_records: list[dict] = []
    dist_dir = ROOT / "dist"

    for prof in profiles:
        cmd = build_command(onefile=prof.onefile, console=prof.console, name=prof.exe_stem)
        print(f"\n=== [{prof.profile_id.upper()}] {prof.description_ko} ===")
        print("PyInstaller command:")
        print(" ", " ".join(cmd))
        if args.dry_run:
            continue

        lock_err = _check_target_unlocked(prof.output_exe_path(dist_dir))
        if lock_err:
            print(f"[BLOCKED] {lock_err}", file=sys.stderr)
            return 2

        proc = subprocess.run(cmd, cwd=str(ROOT))
        if proc.returncode != 0:
            return proc.returncode

        out_exe = prof.output_exe_path(dist_dir)
        if not prof.onefile and out_exe.is_file():
            from core.api_service import APP_VERSION

            (out_exe.parent / "VERSION.txt").write_text(f"{APP_VERSION}\n", encoding="utf-8")
        size_mb = round(out_exe.stat().st_size / (1024 * 1024), 2) if out_exe.is_file() else 0.0
        built_records.append(
            {
                "profile_id": prof.profile_id,
                "description_ko": prof.description_ko,
                "exe_path": str(out_exe),
                "onefile": prof.onefile,
                "console": prof.console,
                "size_mb": size_mb,
                "sha256": _sha256_file(out_exe) if out_exe.is_file() else "",
            }
        )
        print(f"[OK] Built [{prof.profile_id}] executable: {out_exe} ({size_mb} MB)")

    if not args.dry_run and built_records:
        write_dist_scenario_launchers(dist_dir)
        manifest_path = write_build_manifest(dist_dir, built_records)
        print(f"\n[OK] Wrote build manifest & 5 scenario launchers in: {manifest_path.parent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
