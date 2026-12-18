"""1-Click Desktop Shortcut Installer, Startup Self-Verifier & Seamless Version-Upgrade Handoff (v2.3.1).

Eliminates manual folder navigation and tray-hunting when updating:
  - `verify_runtime_integrity()`: fast (<30ms) startup check of game packs, web_ui, and vision engine.
  - `probe_running_instance(port)`: inspects running local companion version & game via `/api/health`.
  - `should_replace_running_instance(...)`: decides whether to gracefully replace an older/different
    running version instead of silently bouncing back to the stale dashboard.
  - `request_graceful_shutdown(port)`: sends loopback-only `POST /api/system/shutdown` and waits
    cleanly for the older instance to release the port and single-instance mutex.
  - `create_desktop_shortcut(...)`: installs a single dark-tactical `Play Assistant.lnk` icon on
    the Windows Desktop pointing to `START.bat` (minimized, zero black window clutter).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any
from urllib.request import Request, urlopen

from core.icon_asset import ensure_exe_icon_file
from core.paths import is_frozen, resolve_resource


def verify_runtime_integrity() -> dict[str, Any]:
    """Fast (<30ms) self-check before launching GUI/overlay runtime (disk + encrypted vault aware)."""
    from core.api_service import APP_VERSION
    from core.asset_vault import has_vault_asset, is_vault_active
    from core.game_spec import list_registered_games
    from core.vision_ops import BACKEND_NAME, HAS_NATIVE_VISION

    missing: list[str] = []
    registered = list(list_registered_games())
    if not registered:
        missing.append("games/*/game_spec.json")
    if not (resolve_resource("web_ui", "index.html").is_file() or has_vault_asset("web_ui/index.html")):
        missing.append("web_ui/index.html")
    if not (resolve_resource("web_ui", "app.js").is_file() or has_vault_asset("web_ui/app.js")):
        missing.append("web_ui/app.js")
    if not HAS_NATIVE_VISION:
        missing.append("core.vision_ops (numpy/Pillow)")

    return {
        "ok": len(missing) == 0,
        "version": APP_VERSION,
        "frozen": is_frozen(),
        "asset_vault_active": is_vault_active(),
        "vision_backend": BACKEND_NAME,
        "registered_games": registered,
        "missing": missing,
    }


def probe_running_instance(port: int, *, timeout_sec: float = 0.6) -> dict[str, Any] | None:
    """Return health metadata of a currently running local PlayAssistant instance, or None."""
    try:
        with urlopen(f"http://127.0.0.1:{int(port)}/api/health", timeout=timeout_sec) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
            if not isinstance(data, dict) or data.get("status") != "ok":
                return None
            game = data.get("game") if isinstance(data.get("game"), dict) else {}
            return {
                "version": str(data.get("version") or ""),
                "game_id": str(game.get("game_id") or ""),
                "integrated": bool(data.get("integrated", False)),
                "pid": int(data["pid"]) if isinstance(data.get("pid"), int) else None,
            }
    except Exception:
        return None


def should_replace_running_instance(
    running: dict[str, Any] | None,
    *,
    current_version: str,
    target_game_id: str,
) -> bool:
    """True when an older/different version (or different game pack) is occupying the port."""
    if not running:
        return False
    run_ver = str(running.get("version") or "").strip()
    run_game = str(running.get("game_id") or "").strip().lower()
    cur_ver = str(current_version or "").strip()
    tgt_game = str(target_game_id or "").strip().lower()
    if run_ver and cur_ver and run_ver != cur_ver:
        return True
    if run_game and tgt_game and run_game != tgt_game:
        return True
    return False


def request_graceful_shutdown(
    port: int,
    *,
    reason: str = "upgrade_restart",
    wait_sec: float = 4.5,
    probe_fn=None,
) -> bool:
    """Ask a running local companion to exit cleanly via loopback HTTP and wait until port frees."""
    probe = probe_fn or probe_running_instance
    payload = json.dumps({"reason": reason}).encode("utf-8")
    req = Request(
        f"http://127.0.0.1:{int(port)}/api/system/shutdown",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(req, timeout=1.0) as resp:
            _ = resp.read()
    except Exception:
        # Older pre-v2.3.1 instances may not have /api/system/shutdown; caller checks probe result.
        pass

    deadline = time.monotonic() + max(0.3, float(wait_sec))
    while time.monotonic() < deadline:
        if probe(port) is None:
            return True
        time.sleep(0.12)
    return probe(port) is None


def get_windows_desktop_dir() -> Path:
    """Resolve the user's real Windows Desktop folder (supports OneDrive redirected Desktop too)."""
    if sys.platform == "win32":
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "[Environment]::GetFolderPath('Desktop')",
                ],
                capture_output=True,
                text=True,
                timeout=4,
            )
            out = (proc.stdout or "").strip()
            if out and Path(out).is_dir():
                return Path(out)
        except Exception:
            pass
    return Path.home() / "Desktop"


def _resolve_project_root() -> Path:
    if is_frozen():
        # dist/PlayAssistant/PlayAssistant.exe -> repo root two levels up if START.bat exists, else exe dir
        exe_dir = Path(sys.executable).resolve().parent
        for cand in (exe_dir.parent.parent, exe_dir.parent, exe_dir):
            if (cand / "START.bat").is_file():
                return cand
        return exe_dir
    return Path(__file__).resolve().parent.parent


def create_desktop_shortcut(
    *,
    project_root: str | Path | None = None,
    desktop_dir: str | Path | None = None,
    shortcut_name: str = "Play Assistant",
) -> dict[str, Any]:
    """Create a 1-click Desktop `.lnk` shortcut with the custom tactical icon pointing to START.bat."""
    if sys.platform != "win32":
        raise RuntimeError("바탕화면 바로가기 생성은 Windows에서만 지원됩니다.")

    root = Path(project_root).resolve() if project_root is not None else _resolve_project_root()
    desk = Path(desktop_dir).resolve() if desktop_dir is not None else get_windows_desktop_dir()
    desk.mkdir(parents=True, exist_ok=True)

    target = root / "START.bat"
    if not target.is_file():
        exe_cand = root / "PlayAssistant.exe"
        if exe_cand.is_file():
            target = exe_cand
        else:
            raise FileNotFoundError(f"실행 대상(START.bat / PlayAssistant.exe)을 찾지 못했습니다: {root}")

    ico_path = ensure_exe_icon_file(root / "build" / "play_assistant.ico")
    safe_name = "".join(ch for ch in (shortcut_name or "Play Assistant") if ch not in '\\/:*?"<>|').strip() or "Play Assistant"
    lnk_path = desk / f"{safe_name}.lnk"

    def _ps_quote(val: str) -> str:
        return "'" + val.replace("'", "''") + "'"

    # WindowStyle=7 starts START.bat minimized so zero black console window flashes on screen!
    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$sc = $ws.CreateShortcut({_ps_quote(str(lnk_path))}); "
        f"$sc.TargetPath = {_ps_quote(str(target))}; "
        f"$sc.WorkingDirectory = {_ps_quote(str(root))}; "
        f"$sc.IconLocation = {_ps_quote(str(ico_path) + ',0')}; "
        "$sc.WindowStyle = 7; "
        "$sc.Description = 'HUNGER / Play Assistant — 1-Click Auto-Verify Launcher'; "
        "$sc.Save()"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if proc.returncode != 0 or not lnk_path.is_file():
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"바탕화면 바로가기 생성 실패: {err or '알 수 없는 오류'}")

    return {
        "ok": True,
        "shortcut_path": str(lnk_path),
        "target_path": str(target),
        "icon_path": str(ico_path),
        "message": f"바탕화면에 '{safe_name}' 실행 아이콘을 만들었습니다.",
    }
