"""Lazy, frozen-EXE-aware JSON dataset loader for declarative game packs (`games/<game_id>/data/*.json`).

Keeps inactive game packs at 0 bytes of RAM overhead and allows updating game quests,
maps, and progression data on patch days by editing JSON files without touching Python code.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.asset_vault import get_vault_json, has_vault_asset
from core.paths import resolve_resource

_DATA_CACHE: dict[tuple[str, str], Any] = {}


def _vault_game_data_key(game_id: str, filename: str) -> str:
    clean_gid = (game_id or "").strip().lower()
    if not clean_gid or "/" in clean_gid or "\\" in clean_gid or ".." in clean_gid:
        raise ValueError(f"Invalid game_id: {game_id!r}")
    if "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError(f"Invalid data filename: {filename!r}")
    return f"games/{clean_gid}/data/{filename}"


def game_data_path(game_id: str, filename: str) -> Path:
    _ = _vault_game_data_key(game_id, filename)
    return resolve_resource("games", (game_id or "").strip().lower(), "data", filename)


def has_game_json(game_id: str, filename: str) -> bool:
    """Return True if ``games/<game_id>/data/<filename>`` exists in the encrypted vault or on disk."""
    vkey = _vault_game_data_key(game_id, filename)
    if has_vault_asset(vkey):
        return True
    return game_data_path(game_id, filename).is_file()


def load_game_json(game_id: str, filename: str, *, reload: bool = False) -> Any:
    """Lazily load and cache ``games/<game_id>/data/<filename>`` (vault-first, disk fallback)."""
    key = ((game_id or "").strip().lower(), filename)
    if not reload and key in _DATA_CACHE:
        return _DATA_CACHE[key]
    vkey = _vault_game_data_key(key[0], filename)
    vault_obj = get_vault_json(vkey)
    if vault_obj is not None:
        _DATA_CACHE[key] = vault_obj
        return vault_obj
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
