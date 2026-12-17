"""Game-agnostic Context-Aware HUD state resolver.

Determines which UI context the player is currently in so the corner Hotkey HUD
highlights only the relevant actions instead of presenting static visual noise.
"""

from __future__ import annotations

INVENTORY_SCREEN_TYPES = frozenset(
    {"stash_split", "weapon_locker", "standalone_inventory", "field_container", "shop"}
)

HUD_CONTEXT_HEADERS: dict[str, str] = {
    "default": "단축키 안내",
    "inventory": "단축키 · 인벤/창고",
    "map": "단축키 · 지도 핀",
    "growth": "단축키 · 성장 스캔",
}


def resolve_hud_context(
    *,
    map_open: bool = False,
    growth_open: bool = False,
    screen_type: str = "",
    hover_active: bool = False,
) -> str:
    """Resolve current UI context key ('map' | 'growth' | 'inventory' | 'default')."""
    if map_open:
        return "map"
    if growth_open:
        return "growth"
    if hover_active or (screen_type in INVENTORY_SCREEN_TYPES):
        return "inventory"
    return "default"
