"""Read-only, per-item hints for hover outline, overlay cards, and full-slot diagnostics.

Delegates 100% of recommendation logic to the shared recommendation engine
(`recommendation.evaluate_item`) so Store, Planner, Hover, Bag Swap, and
Full-Slot Diagnostics always agree on the active character's priorities.
"""

from __future__ import annotations

from dataclasses import dataclass

from recommendation import COLORS, DEFAULT_PRICE, LEGEND, evaluate_item


@dataclass(frozen=True)
class Hint:
    color: str
    title: str
    detail: str
    kind: str


def evaluate(store, item_id, high_price=DEFAULT_PRICE) -> Hint:
    """Evaluate active character priority hint without modifying any DB state."""
    decision = evaluate_item(store, item_id, high_price)
    return Hint(
        color=decision.color,
        title=decision.card_title,
        detail=decision.card_detail,
        kind=decision.kind,
    )
