"""Lazy, frozen-EXE-aware JSON dataset loader for declarative game packs (`games/<game_id>/data/*.json`).

Keeps inactive game packs at 0 bytes of RAM overhead and allows updating game quests,
maps, and progression data on patch days by editing JSON files without touching Python code.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.paths import resolve_resource

_DATA_CACHE: dict[tuple[str, str], Any] = {}


def game_data_path(game_id: str, filename: str) -> Path:
    clean_gid = (game_id or "").strip().lower()
    if not clean_gid or "/" in clean_gid or "\\" in clean_gid or ".." in clean_gid:
        raise ValueError(f"Invalid game_id: {game_id!r}")
    if "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError(f"Invalid data filename: {filename!r}")
    return resolve_resource("games", clean_gid, "data", filename)


def load_game_json(game_id: str, filename: str, *, reload: bool = False) -> Any:
    """Lazily load and cache ``games/<game_id>/data/<filename>``."""
    key = ((game_id or "").strip().lower(), filename)
    if not reload and key in _DATA_CACHE:
        return _DATA_CACHE[key]
    path = game_data_path(key[0], filename)
    if not path.is_file():
        raise FileNotFoundError(f"Game data JSON not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    _DATA_CACHE[key] = data
    return data


def clear_game_data_cache(game_id: str | None = None) -> None:
    """Clear cached JSON datasets (all games or a specific ``game_id``) for hot reload."""
    if game_id is None:
        _DATA_CACHE.clear()
        return
    clean = game_id.strip().lower()
    for k in [ck for ck in _DATA_CACHE if ck[0] == clean]:
        del _DATA_CACHE[k]
