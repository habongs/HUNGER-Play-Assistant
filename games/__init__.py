"""Built-in game profile registry package."""

from core.game_spec import get_active_game_spec, get_game_spec, list_registered_games, set_active_game_spec

__all__ = [
    "get_active_game_spec",
    "get_game_spec",
    "list_registered_games",
    "set_active_game_spec",
]
