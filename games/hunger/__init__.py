"""Declarative game profile for HUNGER (Early Access 1.0)."""

from pathlib import Path

from core.asset_vault import get_vault_json
from core.game_spec import GameSpec, game_spec_from_dict, load_game_spec, register_game_spec

SPEC_PATH = Path(__file__).resolve().parent / "game_spec.json"


def _load_hunger_spec() -> GameSpec:
    vault_raw = get_vault_json("games/hunger/game_spec.json")
    if isinstance(vault_raw, dict):
        return game_spec_from_dict(vault_raw)
    return load_game_spec(SPEC_PATH)


HUNGER_SPEC: GameSpec = register_game_spec(_load_hunger_spec(), make_active=True)


def get_hunger_spec() -> GameSpec:
    return HUNGER_SPEC


__all__ = ["HUNGER_SPEC", "SPEC_PATH", "get_hunger_spec"]
