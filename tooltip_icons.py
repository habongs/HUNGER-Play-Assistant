"""Match confirmed and user-supplied hints with opt-in local tooltip observations."""

from collections import defaultdict
import json
from statistics import median

from recognition import parse_lines
from slot_scan import decode_icons, difference, ICONS, MATCH

TOOLTIPS = "slot.tooltips.v1"
LIMIT = 1500


def learn(store, observations):
    """Save unconfirmed suggestions, never stock. Require a single trusted title per frame."""
    return len(_remember(store, observations))


def learn_hover(store, icon, lines):
    """Return an ID for a recommendation only if the current observation is unambiguous."""
    if not isinstance(icon, bytes) or len(icon) != 75:
        return None
    manual = decode_icons(store.get(ICONS, "{}"))
    confirmed = {v for k, v in manual.items() if same_art(icon, k)}
    return _remember(store, [(icon, lines)], confirmed).get(icon)


def _remember(store, observations, confirmed=None):
    pairs = [(icon, lines[0]) for icon, lines in observations
             if isinstance(icon, bytes) and len(icon) == 75 and len(lines) == 1
             and 0 < len(lines[0].strip()) <= 500]
    if not pairs:
        return {}
    readings = parse_lines(store, [line for _, line in pairs])
    previous = decode_icons(store.get(TOOLTIPS, "{}"))
    updated = previous.copy()
    accepted = {}
    for (icon, _), reading in zip(pairs, readings, strict=True):
        if not reading.exact or len(reading.candidates) != 1:
            continue
        item_id = reading.candidates[0]
        if confirmed and confirmed != {item_id}:
            continue
        if icon in updated and updated[icon] != item_id:
            # Keep an explicit conflict marker until these observations are cleared.
            updated[icon] = ""
            accepted.pop(icon, None)
            continue
        updated[icon] = item_id
        accepted[icon] = item_id
    if len(updated) > LIMIT:
        raise ValueError("툴팁 기록 한도에 도달했습니다. 툴팁 기억을 지운 후 다시 시도하세요.")
    if updated != previous:
        with store.db:
            store.set(TOOLTIPS, json.dumps({k.hex(): v for k, v in updated.items()}))
    return accepted


def same_art(hover, plain):
    """Remove the highlight's per-channel tint before comparing the centre texture."""
    total = sum(hover) - sum(plain)
    if total < -12 or total > 265:
        return False
    delta = [x - y for x, y in zip(hover, plain, strict=True)]
    # The border glow brightens the icon. Different objects often have both
    # strong positive and negative differences even with similar mean colours.
    if min(delta) < -2 or max(delta) > 14:
        return False
    tint = [median(delta[ch::3]) for ch in range(3)]
    if any(x < 0 or x > 6 for x in tint):
        return False
    return sum(abs(d - tint[i % 3]) for i, d in enumerate(delta)) <= 90


def identify(groups, active, learned, tooltips, references):
    """A confirmed ID has priority. Keep ambiguous or conflicting suggestions unknown."""
    hints, sources = {}, {}
    by_hover = defaultdict(set)
    for icon, item_id in tooltips.items():
        if item_id and item_id not in active:
            continue
        matched = [i for i, g in enumerate(groups) if same_art(icon, g.key)]
        for i in matched:
            by_hover[i].add(item_id if len(matched) == 1 else "")
    for i, group in enumerate(groups):
        def close_ids(icons):
            return {v for k, v in icons.items() if v in active and difference(k, group.key) <= MATCH}

        direct = close_ids(learned)
        if direct:
            if len(direct) == 1:
                hints[i], sources[i] = direct.pop(), "확인"
            continue
        options = close_ids(references) | by_hover[i]
        if len(options) == 1 and "" not in options:
            hints[i] = options.pop()
            sources[i] = "툴팁" if by_hover[i] else "참고"
    return hints, sources
