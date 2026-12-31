"""Game-agnostic currency formatting and slot-value pure functions."""

from __future__ import annotations

from core.game_spec import CurrencySpec


def format_currency(amount: int | float | None, spec: CurrencySpec, lang: str = "ko") -> str:
    """Format an integer/numeric currency amount according to the game's CurrencySpec."""
    if amount is None:
        return "-"
    val = int(round(amount))
    if spec.tiered_display and spec.tiers:
        valid_tiers = sorted((t for t in spec.tiers if t.divisor > 0), key=lambda t: t.divisor, reverse=True)
        if valid_tiers:
            sign = "-" if val < 0 else ""
            rem = abs(val)
            if rem == 0:
                sym = valid_tiers[-1].symbol_for_lang(lang, spec.base_unit_symbol)
                return f"0{sym}"
            parts: list[str] = []
            for tier in valid_tiers:
                if rem >= tier.divisor:
                    q, rem = divmod(rem, tier.divisor)
                    sym = tier.symbol_for_lang(lang, spec.base_unit_symbol)
                    parts.append(f"{q:,}{sym}")
            if rem > 0:
                sym = valid_tiers[-1].symbol_for_lang(lang, spec.base_unit_symbol)
                parts.append(f"{rem:,}{sym}")
            return f"{sign}{' '.join(parts)}"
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
