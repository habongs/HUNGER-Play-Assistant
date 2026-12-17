"""Resource and writable-data path resolution (source tree & PyInstaller frozen EXE compatible)."""

from __future__ import annotations

import os
from pathlib import Path
import sys


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def resource_root() -> Path:
    """Return read-only bundled resource root (repo root in dev, sys._MEIPASS in frozen EXE)."""
    if is_frozen():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def app_home_dir(storage_dir_name: str = "HungerLocalAssistant") -> Path:
    """Return persistent per-user writable data directory under %LOCALAPPDATA%."""
    base = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / storage_dir_name
    base.mkdir(parents=True, exist_ok=True)
    return base


def resolve_resource(*parts: str) -> Path:
    """Resolve a bundled read-only asset (e.g. 'web_ui', 'games/hunger/game_spec.json')."""
    return resource_root().joinpath(*parts)
