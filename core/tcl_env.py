"""Automatic Tcl/Tk & WindowsApps Python Shim Resolver (`v3.0.0`).

Fixes `_tkinter.TclError: Can't find a usable init.tcl` on Windows PCs where `python`
resolves through a `Microsoft\\WindowsApps\\python.com` / `python.exe` App Execution Alias
shim while the real Python distribution (e.g. `Programs\\Python\\Python312` or
`Programs\\DevTools\\Python312`) owns `tcl\\tcl8.6\\init.tcl` and `tcl\\tk8.6\\tk.tcl`.
Also resolves the real `python.exe` / `pythonw.exe` binary for PyInstaller & windowless launch.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys


def resolve_real_python_root() -> Path:
    """Return the real Python installation directory behind any WindowsApps shim."""
    candidates: list[Path] = []
    try:
        tk_spec = importlib.util.find_spec("tkinter")
        if tk_spec and tk_spec.origin:
            candidates.append(Path(tk_spec.origin).resolve().parents[2])
    except Exception:
        pass
    try:
        candidates.append(Path(os.__file__).resolve().parents[1])
    except Exception:
        pass
    candidates.append(Path(sys.base_prefix))
    candidates.append(Path(sys.executable).resolve().parent)

    for root in candidates:
        if (root / "python.exe").is_file() and "windowsapps" not in str(root).lower():
            return root
    return candidates[0]


def resolve_real_python_executable(*, windowless: bool = False) -> Path:
    """Return the real `python.exe` (or `pythonw.exe`) bypassing WindowsApps shims."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    # Respect active virtualenv first if running inside one
    exe_path = Path(sys.executable).resolve()
    if sys.prefix != sys.base_prefix and exe_path.is_file() and "windowsapps" not in str(exe_path).lower():
        if windowless:
            pw = exe_path.with_name("pythonw.exe")
            if pw.is_file():
                return pw
        return exe_path

    root = resolve_real_python_root()
    if windowless:
        pw = root / "pythonw.exe"
        if pw.is_file():
            return pw
    pe = root / "python.exe"
    if pe.is_file():
        return pe
    return exe_path


def ensure_tcl_tk_environment() -> dict[str, str]:
    """Ensure `TCL_LIBRARY` and `TK_LIBRARY` point to valid `init.tcl` / `tk.tcl` dirs."""
    result: dict[str, str] = {}
    if getattr(sys, "frozen", False):
        # PyInstaller runtime hook sets TCL_LIBRARY / TK_LIBRARY automatically; preserve if valid.
        tcl_cur = os.environ.get("TCL_LIBRARY", "")
        tk_cur = os.environ.get("TK_LIBRARY", "")
        if tcl_cur:
            result["TCL_LIBRARY"] = tcl_cur
        if tk_cur:
            result["TK_LIBRARY"] = tk_cur
        return result

    tcl_env = os.environ.get("TCL_LIBRARY", "")
    tk_env = os.environ.get("TK_LIBRARY", "")
    tcl_ok = bool(tcl_env and (Path(tcl_env) / "init.tcl").is_file())
    tk_ok = bool(tk_env and (Path(tk_env) / "tk.tcl").is_file())
    if tcl_ok and tk_ok:
        return {"TCL_LIBRARY": tcl_env, "TK_LIBRARY": tk_env}

    root = resolve_real_python_root()
    search_bases = [root / "tcl", root / "lib", Path(sys.base_prefix) / "tcl", Path(sys.prefix) / "tcl"]
    for base in search_bases:
        if not base.is_dir():
            continue
        if not tcl_ok:
            for d in sorted(base.glob("tcl8*"), reverse=True):
                if (d / "init.tcl").is_file():
                    os.environ["TCL_LIBRARY"] = str(d)
                    tcl_env = str(d)
                    tcl_ok = True
                    break
        if not tk_ok:
            for d in sorted(base.glob("tk8*"), reverse=True):
                if (d / "tk.tcl").is_file():
                    os.environ["TK_LIBRARY"] = str(d)
                    tk_env = str(d)
                    tk_ok = True
                    break
        if tcl_ok and tk_ok:
            break

    if tcl_ok:
        result["TCL_LIBRARY"] = tcl_env
    if tk_ok:
        result["TK_LIBRARY"] = tk_env
    return result
