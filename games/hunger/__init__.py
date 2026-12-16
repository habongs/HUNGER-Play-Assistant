"""Declarative game profile for HUNGER (Early Access 1.0)."""

from pathlib import Path

from core.game_spec import GameSpec, load_game_spec, register_game_spec

SPEC_PATH = Path(__file__).resolve().parent / "game_spec.json"
HUNGER_SPEC: GameSpec = register_game_spec(load_game_spec(SPEC_PATH), make_active=True)


def get_hunger_spec() -> GameSpec:
    return HUNGER_SPEC


__all__ = ["HUNGER_SPEC", "SPEC_PATH", "get_hunger_spec"]
