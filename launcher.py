"""PlayAssistant unified GUI & EXE entry point (no .bat console window required).

Features:
  - Per-Monitor DPI Awareness v2 enabled before any Win32/Tk/capture call
  - Persistent zero-arg preferences via `%LOCALAPPDATA%\\PlayAssistant\\launcher_config.json`
    (remembers selected game pack, port, and start-minimized-to-tray mode)
  - Single-instance Windows Mutex: double-clicking PlayAssistant.exe a second time
    opens/focuses the already-running local dashboard instead of spawning duplicates
  - Multi-game selector via ``--game <game_id>`` or runtime tray/web game switcher
  - Supports both source execution (`python launcher.py`) and PyInstaller frozen `.exe`
"""

from __future__ import annotations

import argparse
import ctypes
from pathlib import Path
import os
import sys
import urllib.request

from core.game_pack import load_launcher_config, save_launcher_config
from core.game_spec import list_registered_games, set_active_game_spec


def enable_per_monitor_dpi_v2() -> bool:
    """Enable Per-Monitor DPI Awareness v2 on Windows so FHD/QHD/mixed-DPI coords never drift."""
    if os.name != "nt":
        return False
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return True
    except Exception:
        pass
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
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
    parser.add_argument("--legacy", action="store_true", help="Show legacy full Tkinter management window")
    parser.add_argument("--web-only", action="store_true", help="Run local web API + dashboard without Tk overlay host")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser window on startup")
    parser.add_argument(
        "--minimized-tray",
        action="store_true",
        default=False,
        help="Start quietly in Windows System Tray with Mini Control Bar hidden",
    )
    args = parser.parse_args(argv)

    explicit_game = args.game
    args.game = (explicit_game or cfg.active_game_id or "hunger").strip().lower()
    args.port = int(args.port if args.port is not None else cfg.port)
    args.minimized_tray = bool(args.minimized_tray or cfg.start_minimized_to_tray)

    if explicit_game and args.game in list_registered_games():
        try:
            save_launcher_config(active_game_id=args.game, config_path=config_path)
        except Exception:
            pass
    return args


def main(argv: list[str] | None = None) -> int:
    enable_per_monitor_dpi_v2()
    args = resolve_launch_options(argv)

    if args.game in list_registered_games():
        set_active_game_spec(args.game)

    mutex_name = f"Local\\PlayAssistant_{args.game}_{args.port}"
    _mutex_handle, already_running = acquire_single_instance_mutex(mutex_name)
    if already_running and _probe_running_dashboard(args.port):
        if not args.no_browser:
            from companion_runtime import open_browser

            open_browser(f"http://127.0.0.1:{args.port}")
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
        app.main()
    else:
        import runpy

        runpy.run_module("app", run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
