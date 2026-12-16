"""Game-agnostic quest-tag grammar and priority-tier pure helper functions."""

from __future__ import annotations

from functools import lru_cache
import re

from core.game_spec import QuestTagRuleSpec


@lru_cache(maxsize=32)
def _compile_tag_regex(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern)


def parse_quest_tag_with_spec(
    tag: str,
    rule_spec: QuestTagRuleSpec,
) -> tuple[str, str, str, str, int | None] | None:
    """Parse a catalog quest tag into (quest_id, cadence, giver, title, required_qty)."""
    rx = _compile_tag_regex(rule_spec.tag_regex)
    m = rx.fullmatch((tag or "").strip())
    if not m:
        return None
    cadence, body, qty_s = m.groups()
    quest_id = f"[{cadence}] {body}"
    sep = rule_spec.giver_separator
    if sep and sep in body:
        giver, title = body.split(sep, 1)
    else:
        giver, title = "", body
    return quest_id, cadence, giver.strip(), title.strip(), (int(qty_s) if qty_s else None)


def cadence_to_cycle_with_spec(cadence: str, rule_spec: QuestTagRuleSpec) -> str:
    """Map a localized cadence label to a canonical cycle identifier (main/daily/weekly/monthly/side)."""
    return rule_spec.cadence_to_cycle.get(cadence, "unknown")
