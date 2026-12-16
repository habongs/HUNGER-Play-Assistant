"""Game-agnostic Icon-First hover decision gate.

Implements the hybrid hover rule:
  1. Attempt fast (~0.4 ms) masked icon matching first on the highlighted slot.
  2. Skip tooltip OCR ONLY when confidence & margin pass strict thresholds,
     the slot geometry is eligible, and the matched item does NOT belong to a
     visually-duplicated category (e.g. Recipes / LoreItems where 100+ items
     share identical icons).
  3. Otherwise fall back transparently to tooltip OCR and auto-learn on
     confirmed exact matches.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.game_spec import IconFirstSpec


@dataclass(frozen=True)
class IconCandidate:
    """Minimal, engine-agnostic icon match summary accepted by decide_icon_first_hover."""

    item_id: str | None
    score: float
    margin: float
    uncertain: bool
    source: str = ""


@dataclass(frozen=True)
class IconFirstDecision:
    """Decision on whether to short-circuit tooltip OCR using the matched icon."""

    skip_ocr: bool
    item_id: str | None
    reason: str
    score: float = 0.0
    margin: float = 0.0
    source: str = ""


def decide_icon_first_hover(
    candidate: IconCandidate | None,
    policy: IconFirstSpec,
    *,
    slot_is_square: bool = True,
    item_category: str = "",
) -> IconFirstDecision:
    """Pure decision function: determine if an icon match is safe to skip tooltip OCR."""
    if not policy.enabled:
        return IconFirstDecision(skip_ocr=False, item_id=None, reason="disabled")

    if policy.require_square_slot and not slot_is_square:
        return IconFirstDecision(skip_ocr=False, item_id=None, reason="wide_slot_requires_ocr")

    if candidate is None or not candidate.item_id:
        return IconFirstDecision(
            skip_ocr=False,
            item_id=None,
            reason="unmatched",
            score=float(candidate.score) if candidate else 0.0,
            margin=float(candidate.margin) if candidate else 0.0,
            source=candidate.source if candidate else "",
        )

    cat = (item_category or "").strip()
    if cat and cat in policy.always_ocr_categories:
        return IconFirstDecision(
            skip_ocr=False,
            item_id=candidate.item_id,
            reason=f"forced_ocr_category:{cat}",
            score=float(candidate.score),
            margin=float(candidate.margin),
            source=candidate.source,
        )

    if candidate.uncertain:
        return IconFirstDecision(
            skip_ocr=False,
            item_id=candidate.item_id,
            reason="ambiguous_collision",
            score=float(candidate.score),
            margin=float(candidate.margin),
            source=candidate.source,
        )

    if candidate.score < policy.min_ncc:
        return IconFirstDecision(
            skip_ocr=False,
            item_id=candidate.item_id,
            reason="low_confidence",
            score=float(candidate.score),
            margin=float(candidate.margin),
            source=candidate.source,
        )

    if candidate.margin < policy.min_margin:
        return IconFirstDecision(
            skip_ocr=False,
            item_id=candidate.item_id,
            reason="low_margin",
            score=float(candidate.score),
            margin=float(candidate.margin),
            source=candidate.source,
        )

    return IconFirstDecision(
        skip_ocr=True,
        item_id=candidate.item_id,
        reason="icon_hit_skip_ocr",
        score=float(candidate.score),
        margin=float(candidate.margin),
        source=candidate.source,
    )
