"""PlayAssistant unified GUI & EXE entry point (no .bat console window required).

Features:
  - Per-Monitor DPI Awareness v2 enabled before any Win32/Tk/capture call
  - Native Pre-Launch Game Selection & Anti-Cheat Consent Hub (`core.launch_hub_tk`)
    shown automatically before loading any game DB when consent is required or `--hub` is passed
  - Persistent zero-arg preferences via `%LOCALAPPDATA%\\PlayAssistant\\launcher_config.json`
  - Single-instance Windows Mutex: double-clicking PlayAssistant.exe a second time
    opens/focuses the already-running local dashboard instead of spawning duplicates
  - `--smoke-test` self-check flag for automated `.exe` build-by-build verification on Home PC
  - 1-click live process relaunch (`relaunch_assistant`) for seamless game switching from Tray/Web
"""

from __future__ import annotations

import argparse
import ctypes
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request

_LAUNCHER_ROOT = str(Path(__file__).resolve().parent)
if _LAUNCHER_ROOT not in sys.path:
    sys.path.insert(0, _LAUNCHER_ROOT)

from core.tcl_env import ensure_tcl_tk_environment

ensure_tcl_tk_environment()

from core.api_service import APP_VERSION
from core.desktop_launcher import (
    probe_running_instance,
    request_graceful_shutdown,
    should_replace_running_instance,
    verify_runtime_integrity,
)
from core.game_pack import discover_game_packs, load_launcher_config, save_launcher_config
from core.game_spec import get_game_spec, list_registered_games, set_active_game_spec
from core.paths import is_frozen, resolve_resource
from core.safety_gate import evaluate_hub_state


def enable_per_monitor_dpi_v2() -> bool:
    """Enable Per-Monitor DPI Awareness v2 on Windows so FHD/QHD/mixed-DPI coords never drift."""
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return True
    except Exception:
        pass
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        shcore.SetProcessDpiAwareness(2)
        return True
    except Exception:
        return False


def acquire_single_instance_mutex(name: str = "Local\\PlayAssistantSingleInstance") -> tuple[int | None, bool]:
    """Return ``(handle, already_running)`` using a Windows named Mutex."""
    if os.name != "nt":
        return None, False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, False, name)
    ERROR_ALREADY_EXISTS = 183
    already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    return int(handle) if handle else None, already


def _probe_running_dashboard(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.6) as resp:
            return resp.status == 200
    except Exception:
        return False


def build_relaunch_command(
    *,
    game_id: str | None = None,
    open_hub: bool = False,
    minimized_tray: bool = False,
    port: int | None = None,
) -> list[str]:
    """Build argv list to relaunch either frozen `PlayAssistant.exe` or `python launcher.py`."""
    if is_frozen():
        cmd = [sys.executable]
    else:
        cmd = [sys.executable, str(Path(__file__).resolve())]
    if game_id:
        cmd.extend(["--game", str(game_id).strip().lower()])
    if port is not None:
        cmd.extend(["--port", str(int(port))])
    if open_hub:
        cmd.append("--hub")
    if minimized_tray:
        cmd.append("--minimized-tray")
    return cmd


def relaunch_assistant(
    *,
    game_id: str | None = None,
    open_hub: bool = False,
    minimized_tray: bool = False,
    port: int | None = None,
) -> bool:
    """Spawn a fresh PlayAssistant process for seamless game-pack switching."""
    cmd = build_relaunch_command(
        game_id=game_id,
        open_hub=open_hub,
        minimized_tray=minimized_tray,
        port=port,
    )
    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )
    try:
        subprocess.Popen(cmd, close_fds=True, creationflags=creationflags)
        return True
    except Exception:
        return False


def run_smoke_test(game_id: str = "hunger") -> dict:
    """Fast (< 2s) headless self-test verifying frozen EXE / source runtime integrity."""
    from core.asset_vault import has_vault_asset, is_vault_active
    from core.game_data_loader import load_game_json
    from core.icon_asset import build_tactical_ico_bytes
    from core.system_tray import SystemTrayController, TrayStateSnapshot
    from store import Store

    registered = list(list_registered_games())
    if game_id in registered:
        set_active_game_spec(game_id)

    web_index_ok = resolve_resource("web_ui", "index.html").is_file() or has_vault_asset("web_ui/index.html")
    web_hub_ok = resolve_resource("web_ui", "hub.js").is_file() or has_vault_asset("web_ui/hub.js")
    qc = load_game_json("hunger", "quest_chains.json")
    gs = load_game_json("hunger", "growth_seed.json")
    mg = load_game_json("hunger", "map_guides.json")
    ico_bytes = build_tactical_ico_bytes((16, 32))

    with tempfile.TemporaryDirectory() as tmp:
        st = Store(Path(tmp) / "smoke.db", check_same_thread=False)
        try:
            rev = st.db_revision_token()
        finally:
            st.db.close()

    tray_ok = False
    if os.name == "nt":
        ctrl = SystemTrayController(
            snapshot_provider=lambda: TrayStateSnapshot(game_id=game_id),
            on_action=lambda _a, _b: None,
        )
        try:
            tray_ok = ctrl.start()
        finally:
            ctrl.stop()
    else:
        tray_ok = True

    from core.vision_ops import BACKEND_NAME as VISION_BACKEND_NAME, HAS_NATIVE_VISION

    packs = discover_game_packs(include_templates=False)
    web_views_ok = resolve_resource("web_ui/views/briefing_view.js").is_file() or has_vault_asset(
        "web_ui/views/briefing_view.js"
    )
    has_tk = False
    try:
        import tkinter as _tk

        r = _tk.Tk()
        r.withdraw()
        r.destroy()
        has_tk = True
    except Exception:
        has_tk = False

    report = {
        "ok": bool(
            web_index_ok
            and web_hub_ok
            and web_views_ok
            and HAS_NATIVE_VISION
            and len(qc.get("raw_chains", [])) == 48
            and len(gs.get("living_characters", [])) == 6
            and len(mg.get("expedition_maps", {})) == 3
            and len(ico_bytes) > 200
            and len(packs) >= 3
            and bool(rev)
        ),
        "frozen_exe": is_frozen(),
        "asset_vault_active": is_vault_active(),
        "active_game": game_id,
        "registered_games": registered,
        "web_ui_bundled": web_index_ok and web_hub_ok and web_views_ok,
        "hunger_json_quests": len(qc.get("raw_chains", [])),
        "has_opencv": HAS_NATIVE_VISION,
        "vision_backend": VISION_BACKEND_NAME,
        "has_tkinter": has_tk,
        "win32_tray_tested": tray_ok,
    }
    return report


def resolve_launch_options(
    argv: list[str] | None = None,
    *,
    config_path: str | Path | None = None,
) -> argparse.Namespace:
    """Parse CLI arguments merged over saved `LauncherConfig` defaults."""
    cfg = load_launcher_config(config_path)

    parser = argparse.ArgumentParser(description="Play Assistant unified launcher (EXE / source).")
    parser.add_argument("--game", default=None, help=f"Game pack ID to activate (saved default: {cfg.active_game_id})")
    parser.add_argument("--port", type=int, default=None, help=f"Local companion web port (saved default: {cfg.port})")
    parser.add_argument("--hub", action="store_true", help="Open Game Selection & Anti-Cheat Safety Hub before starting")
    parser.add_argument("--legacy", action="store_true", help="Show legacy full Tkinter management window")
    parser.add_argument("--web-only", action="store_true", help="Run local web API + dashboard without Tk overlay host")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser window on startup")
    parser.add_argument(
        "--minimized-tray",
        action="store_true",
        default=False,
        help="Start quietly in Windows System Tray with Mini Control Bar hidden",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Run automated build self-verification and exit with JSON report",
    )
    args = parser.parse_args(argv)

    explicit_game = args.game
    args.explicit_game = explicit_game
    args.game = (explicit_game or cfg.active_game_id or "hunger").strip().lower()
    args.port = int(args.port if args.port is not None else cfg.port)
    args.minimized_tray = bool(args.minimized_tray or cfg.start_minimized_to_tray)

    if explicit_game and not args.smoke_test and args.game in list_registered_games():
        try:
            save_launcher_config(active_game_id=args.game, config_path=config_path)
        except Exception:
            pass
    return args


def main(argv: list[str] | None = None) -> int:
    enable_per_monitor_dpi_v2()
    args = resolve_launch_options(argv)

    if args.smoke_test:
        rep = run_smoke_test(args.game)
        print(json.dumps(rep, ensure_ascii=False))
        return 0 if rep.get("ok") else 1

    # Fast (<30ms) pre-launch integrity verification before opening Hub or game DB
    integrity = verify_runtime_integrity()
    if not integrity["ok"]:
        msg = "필수 실행 파일이 누락되어 시작할 수 없습니다: " + ", ".join(integrity["missing"])
        print(f"[ERROR] {msg}", file=sys.stderr)
        return 2

    registered = list_registered_games()
    if args.game not in registered:
        args.game = "hunger"

    # Check if an older/different version is currently running -> gracefully hand off & upgrade!
    running_before = probe_running_instance(args.port)
    if should_replace_running_instance(running_before, current_version=APP_VERSION, target_game_id=args.game):
        request_graceful_shutdown(args.port, reason=f"upgrade_to_{APP_VERSION}", wait_sec=4.5)
    elif running_before is not None and not args.web_only and not args.legacy:
        if not args.no_browser:
            from companion_runtime import open_browser

            suffix = "/?hub=1" if args.hub else ""
            open_browser(f"http://127.0.0.1:{args.port}{suffix}")
        return 0

    # Pre-launch Native Game Selection & Anti-Cheat Consent Gate (runs BEFORE loading any game DB!)
    if not args.web_only and not args.legacy:
        hub_check = evaluate_hub_state(active_spec=get_game_spec(args.game))
        if args.hub or hub_check["must_show_hub"]:
            from core.launch_hub_tk import run_native_launch_hub

            decision = run_native_launch_hub(initial_game_id=args.game)
            if decision is not None:
                if not decision.accepted:
                    return 0
                args.game = decision.game_id
                args.minimized_tray = bool(args.minimized_tray or decision.minimized_tray)

    if args.game in registered:
        set_active_game_spec(args.game)

    mutex_name = f"Local\\PlayAssistant_{args.game}_{args.port}"
    _mutex_handle, already_running = acquire_single_instance_mutex(mutex_name)
    if already_running:
        running = probe_running_instance(args.port)
        if should_replace_running_instance(running, current_version=APP_VERSION, target_game_id=args.game):
            if request_graceful_shutdown(args.port, reason=f"upgrade_to_{APP_VERSION}", wait_sec=4.5):
                _mutex_handle, already_running = acquire_single_instance_mutex(mutex_name)
        if already_running and _probe_running_dashboard(args.port):
            if not args.no_browser:
                from companion_runtime import open_browser

                suffix = "/?hub=1" if args.hub else ""
                open_browser(f"http://127.0.0.1:{args.port}{suffix}")
            return 0

    if args.web_only:
        from companion_runtime import open_browser
        import local_api

        if not args.no_browser:
            open_browser(f"http://127.0.0.1:{args.port}")
        sys.argv = ["local_api.py", "--port", str(args.port)]
        local_api.main()
        return 0

    # Launch full integrated desktop overlay host + embedded local web server + Windows tray
    import app

    forwarded: list[str] = []
    if args.legacy:
        forwarded.append("--legacy")
    if args.no_browser or args.minimized_tray:
        forwarded.append("--no-web")
    if args.minimized_tray:
        forwarded.append("--minimized-tray")
    sys.argv = ["app.py", *forwarded]
    if hasattr(app, "main"):
        app.main(forwarded)
    else:
        import runpy

        runpy.run_module("app", run_name="__main__")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        import traceback

        try:
            err_dir = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "HungerLocalAssistant" / "logs"
            err_dir.mkdir(parents=True, exist_ok=True)
            with (err_dir / "launcher_crash.log").open("a", encoding="utf-8") as fh:
                fh.write(traceback.format_exc() + "\n")
        except Exception:
            pass
        raise
