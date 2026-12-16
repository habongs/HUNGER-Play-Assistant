"""Game-agnostic currency formatting and slot-value pure functions."""

from __future__ import annotations

from core.game_spec import CurrencySpec


def format_currency(amount: int | float | None, spec: CurrencySpec) -> str:
    """Format an integer/numeric currency amount according to the game's CurrencySpec."""
    if amount is None:
        return "-"
    val = int(round(amount))
    return spec.display_template.format(amount=val, symbol=spec.base_unit_symbol)


def decompose_currency(amount: int, spec: CurrencySpec) -> dict[str, int]:
    """Break a base-unit amount into hierarchical sub-units (e.g. gold/silver/copper)."""
    remaining = max(0, int(amount))
    if not spec.sub_units:
        return {spec.base_unit_name: remaining}
    out: dict[str, int] = {}
    for unit_name, multiplier in sorted(spec.sub_units, key=lambda kv: kv[1], reverse=True):
        if multiplier <= 0:
            continue
        count, remaining = divmod(remaining, multiplier)
        out[unit_name] = count
    if remaining and spec.base_unit_name not in out:
        out[spec.base_unit_name] = remaining
    return out


def value_per_slot(unit_price: int | float | None, max_stack: int = 1, slot_size: int = 1) -> float | None:
    """Pure function: compute full-stack value per single inventory grid cell."""
    if unit_price is None or max_stack <= 0 or slot_size <= 0:
        return None
    return (float(unit_price) * int(max_stack)) / float(slot_size)
