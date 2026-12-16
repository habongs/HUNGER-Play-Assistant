"""Read-only, per-item hints for hover outline, overlay cards, and full-slot diagnostics.

Delegates 100% of recommendation logic to the shared recommendation engine
(`recommendation.evaluate_item`) so Store, Planner, Hover, Bag Swap, and
Full-Slot Diagnostics always agree on the active character's priorities.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from recommendation import COLORS, DEFAULT_PRICE, LEGEND, evaluate_item
from valuation import plan_bag


_BAG_FULL_RE = re.compile(r"화면 가방\s+(\d+)\s*/\s*(\d+)\s*칸")


@dataclass(frozen=True)
class Hint:
    color: str
    title: str
    detail: str
    kind: str


def full_bag_swap_line(store, item_id: str, bag_note: str, stack_qty: int | None = None) -> str:
    """Return a concise 1-line safe swap suggestion when on-screen bag is full (read-only)."""
    m = _BAG_FULL_RE.search(bag_note or "")
    if not m:
        return ""
    used, total = int(m.group(1)), int(m.group(2))
    if total <= 0 or used < total:
        return ""
    try:
        qty = max(1, int(stack_qty)) if (stack_qty and int(stack_qty) > 0) else 1
        plan = plan_bag(store, item_id, qty, 0)
    except Exception:
        return ""
    if not plan.swaps:
        return ""
    sw = plan.swaps[0]
    if plan.quest_priority:
        loss_s = f" · 손실 {plan.expected_loss:,}동" if plan.expected_loss > 0 else ""
        return f"교체 추천(퀘스트): [{sw.name} ×{sw.quantity}] 비우고 확보{loss_s}"
    if plan.gain > 0:
        return f"교체 추천: [{sw.name} ×{sw.quantity}] 비우고 획득 (+{plan.gain:,}동)"
    return ""


def evaluate(store, item_id, high_price=DEFAULT_PRICE) -> Hint:
    """Evaluate active character priority hint without modifying any DB state."""
    decision = evaluate_item(store, item_id, high_price)
    return Hint(
        color=decision.color,
        title=decision.card_title,
        detail=decision.card_detail,
        kind=decision.kind,
    )
