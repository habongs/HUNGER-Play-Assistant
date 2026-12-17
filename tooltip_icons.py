"""Match confirmed and user-supplied hints with opt-in local tooltip observations."""

from collections import defaultdict
import json
import re
from statistics import median

from recognition import _key, parse_lines
from slot_scan import decode_icons, difference, ICONS, MATCH

TOOLTIPS = "slot.tooltips.v1"
LIMIT = 1500


def learn(store, observations):
    """Save unconfirmed suggestions, never stock. Require a single trusted title per frame."""
    return len(_remember(store, observations))


def learn_hover(store, icon, lines):
    """Return only a verified and remembered ID."""
    if not isinstance(icon, bytes) or len(icon) != 75:
        return None
    item_id, reason = resolve_hover(store, icon, lines)
    return None if reason else item_id


def _split_hangul_jamo(ch: str) -> tuple[int, int, int] | None:
    code = ord(ch)
    if 0xAC00 <= code <= 0xD7A3:
        off = code - 0xAC00
        return off // 588, (off % 588) // 28, off % 28
    return None


def _hangul_jamo_diff_is_one(a: str, b: str) -> bool:
    """True iff two equal-length keys differ by exactly 1 Hangul Jamo component."""
    if len(a) != len(b) or len(a) < 2:
        return False
    jamo_diffs = 0
    for ca, cb in zip(a, b):
        if ca == cb:
            continue
        ja = _split_hangul_jamo(ca)
        jb = _split_hangul_jamo(cb)
        if ja is None or jb is None:
            return False
        jamo_diffs += (ja[0] != jb[0]) + (ja[1] != jb[1]) + (ja[2] != jb[2])
        if jamo_diffs > 1:
            return False
    return jamo_diffs == 1


def _dropped_coda_match(query: str, target: str) -> bool:
    """True iff equal-length Hangul keys share identical cho+jung and query only dropped 1-2 codas (e.g. '고보' -> '곤봉')."""
    if len(query) != len(target) or len(query) < 2:
        return False
    diffs = 0
    for ca, cb in zip(query, target):
        if ca == cb:
            continue
        ja = _split_hangul_jamo(ca)
        jb = _split_hangul_jamo(cb)
        if ja is None or jb is None:
            return False
        if ja[0] == jb[0] and ja[1] == jb[1] and ja[2] == 0 and jb[2] != 0:
            diffs += 1
            if diffs > 2:
                return False
        else:
            return False
    return 1 <= diffs <= 2


def _unique_jamo_preview_match(store, readings) -> str | None:
    """Preview-only fallback: strictly 1 active item within 1 Hangul Jamo or dropped codas (never teaches icons)."""
    rows = list(store.db.execute("SELECT id, ko FROM items WHERE active=1"))
    for matcher in (_hangul_jamo_diff_is_one, _dropped_coda_match):
        hits: set[str] = set()
        ambiguous = False
        for r in readings:
            k = _key(r.text)
            if len(k) < 2:
                continue
            local_hits = {
                str(item_id)
                for item_id, ko in rows
                if ko and matcher(k, _key(ko))
            }
            if len(local_hits) > 1:
                non_tut = {i for i in local_hits if not i.startswith("Tutorial_")}
                if len(non_tut) == 1:
                    local_hits = non_tut
            if len(local_hits) > 1:
                ambiguous = True
                break
            hits.update(local_hits)
        if not ambiguous and len(hits) == 1:
            return next(iter(hits))
    return None


_TRAILING_OCR_NOISE = re.compile(r"\s+[Il|!\]\[]$")
_ZERO_SPLIT_RE = re.compile(r"[0oO]([가-힣])")


def _zero_split_preview_match(store, readings) -> str | None:
    """Preview-only recovery when Windows OCR splits an 'ㅇ'-initial Hangul syllable into '0'+syllable
    (e.g. '조잡한 0법풀' -> '조잡한 앰풀'). Strictly requires EXACTLY ONE active item match.
    """
    rows = list(store.db.execute("SELECT id, ko FROM items WHERE active=1"))
    hits: set[str] = set()
    for r in readings:
        k = _key(r.text)
        if not _ZERO_SPLIT_RE.search(k):
            continue
        # Replace each 0/o/O + Hangul pair with a wildcard matching any single 'ㅇ'-initial syllable (아..잏)
        parts = _ZERO_SPLIT_RE.split(k)
        # re.split with 1 capture group yields [lit0, grp0, lit1, grp1, ...]
        pat_parts = [re.escape(parts[0])]
        for idx in range(2, len(parts), 2):
            pat_parts.append(r"[\uC544-\uC78F]")
            pat_parts.append(re.escape(parts[idx]))
        pat = re.compile("^" + "".join(pat_parts) + "$")
        local_hits = {str(iid) for iid, ko in rows if ko and pat.match(_key(ko))}
        if len(local_hits) > 1:
            non_tut = {i for i in local_hits if not i.startswith("Tutorial_")}
            if len(non_tut) == 1:
                local_hits = non_tut
        if len(local_hits) > 1:
            return None
        hits.update(local_hits)
    return next(iter(hits)) if len(hits) == 1 else None


def resolve_hover(
    store,
    icon,
    lines,
    alternative="",
    *,
    allow_fuzzy: bool = False,
    visual_item_id: str | None = None,
):
    """Distinguish a lookup from a new, reusable association."""
    if (len(lines) != 1 or not 0 < len(lines[0].strip()) <= 500
            or (icon is not None and (not isinstance(icon, bytes) or len(icon) != 75))):
        return None, "title"
    readings = parse_lines(store, [lines[0], alternative])
    exact = [r for r in readings if r.exact]
    if len({r.candidates for r in exact}) > 1:
        return None, "ambiguous"
    reading = exact[0] if exact else readings[0]
    spelling = False
    matched_id = None
    if not reading.exact:
        # Handle duplicate active Korean names (e.g. '아편' -> Epic Medicine vs Rare Generic)
        # safely when our visual icon matcher already uniquely identifies one of the candidates.
        ambig_cands: set[str] = set()
        for r in readings:
            if len(r.candidates) > 1:
                ambig_cands.update(r.candidates)
        if ambig_cands:
            if visual_item_id and visual_item_id in ambig_cands:
                spelling = True
                matched_id = visual_item_id
            else:
                return None, "ambiguous"
        if not spelling:
            for r in readings:
                # 1. Strip isolated trailing OCR border artifacts (e.g. '해진자루 I' -> '해진자루').
                cleaned_edge = _TRAILING_OCR_NOISE.sub("", r.text.strip())
                if cleaned_edge and cleaned_edge != r.text.strip():
                    c_edge, = parse_lines(store, [cleaned_edge])
                    if c_edge.exact and len(c_edge.candidates) == 1:
                        spelling = True
                        reading = c_edge
                        break
                # 2. Korean patch spells Ampoule with 풀; OCR/spelling often reads 플.
                if "앰플" in r.text:
                    canonical, = parse_lines(store, [r.text.replace("앰플", "앰풀")])
                    if canonical.exact and len(canonical.candidates) == 1:
                        spelling = True
                        reading = canonical
                        break
        if not spelling:
            # 3. Hangul 'ㅇ'-initial syllable OCR split ('조잡한 0법풀' -> '조잡한 앰풀').
            z_id = _zero_split_preview_match(store, readings)
            if z_id:
                spelling = True
                matched_id = z_id
        if not spelling and allow_fuzzy:
            fuzzy_id = _unique_jamo_preview_match(store, readings)
            if fuzzy_id:
                spelling = True
                matched_id = fuzzy_id
        if not spelling:
            return None, "name"
    item_id = matched_id if matched_id is not None else reading.candidates[0]
    if icon is None:
        return item_id, "spelling" if spelling else "dim"
    manual = decode_icons(store.get(ICONS, "{}"))
    confirmed = {v for k, v in manual.items() if same_art(icon, k)}
    if confirmed and confirmed != {item_id}:
        return None, "conflict"
    if spelling:
        prior = decode_icons(store.get(TOOLTIPS, "{}"))
        if prior.get(icon, item_id) != item_id:
            return None, "conflict"
        return item_id, "spelling"
    accepted = _save(store, [(icon, reading)])
    return (item_id, "") if icon in accepted else (None, "conflict")


def _remember(store, observations):
    pairs = [(icon, lines[0]) for icon, lines in observations
             if isinstance(icon, bytes) and len(icon) == 75 and len(lines) == 1
             and 0 < len(lines[0].strip()) <= 500]
    if not pairs:
        return {}
    readings = parse_lines(store, [line for _, line in pairs])
    return _save(store, ((pair[0], reading) for pair, reading in zip(pairs, readings, strict=True)))


def _save(store, observations):
    previous = decode_icons(store.get(TOOLTIPS, "{}"))
    updated = previous.copy()
    accepted = {}
    for icon, reading in observations:
        if not reading.exact or len(reading.candidates) != 1:
            continue
        item_id = reading.candidates[0]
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
