"""PlayAssistant unified GUI & EXE entry point (no .bat console window required).

Features:
  - Per-Monitor DPI Awareness v2 enabled before any Win32/Tk/capture call
  - Single-instance Windows Mutex: double-clicking PlayAssistant.exe a second time
    focuses/opens the already-running local dashboard instead of spawning duplicates
  - Multi-game selector via ``--game <game_id>`` (defaults to active GameSpec: hunger)
  - Supports both source execution (`python launcher.py`) and PyInstaller frozen `.exe`
"""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
import urllib.request

from core.game_spec import list_registered_games, set_active_game_spec
from core.paths import is_frozen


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


def main(argv: list[str] | None = None) -> int:
    enable_per_monitor_dpi_v2()

    parser = argparse.ArgumentParser(description="Play Assistant unified launcher (EXE / source).")
    parser.add_argument("--game", default="hunger", help="Game pack ID to activate (default: hunger)")
    parser.add_argument("--port", type=int, default=4173, help="Local companion web port (default: 4173)")
    parser.add_argument("--legacy", action="store_true", help="Show legacy full Tkinter management window")
    parser.add_argument("--web-only", action="store_true", help="Run local web API + dashboard without Tk overlay host")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser window on startup")
    args = parser.parse_args(argv)

    if args.game in list_registered_games():
        set_active_game_spec(args.game)

    mutex_name = f"Local\\PlayAssistant_{args.game}_{args.port}"
    _mutex_handle, already_running = acquire_single_instance_mutex(mutex_name)
    if already_running and _probe_running_dashboard(args.port):
        if not args.no_browser:
            from companion_runtime import open_web_app
            open_web_app(f"http://127.0.0.1:{args.port}")
        return 0

    if args.web_only:
        import local_api
        from companion_runtime import open_web_app

        if not args.no_browser:
            open_web_app(f"http://127.0.0.1:{args.port}")
        sys.argv = ["local_api.py", "--port", str(args.port)]
        local_api.main()
        return 0

    # Launch full integrated desktop overlay host + embedded local web server
    import app

    forwarded: list[str] = []
    if args.legacy:
        forwarded.append("--legacy")
    if args.no_browser:
        forwarded.append("--no-web")
    sys.argv = ["app.py", *forwarded]
    if hasattr(app, "main"):
        app.main()
    else:
        # Backward compatibility if app.py runs under __main__ guard
        import runpy
        runpy.run_module("app", run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
