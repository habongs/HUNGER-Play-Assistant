"""Match confirmed and user-supplied hints with opt-in local tooltip observations."""

from collections import defaultdict
import json
import re
from statistics import median

from recognition import _key, parse_lines
from slot_scan import decode_icons, difference, ICONS, MATCH

TOOLTIPS = "slot.tooltips.v1"
LIMIT = 1500
MAX_PER_ITEM = 4
NEAR_DUPLICATE_DIFF = 12


def compact_tooltip_icons(
    mapping: dict[bytes, str],
    *,
    limit: int = LIMIT,
    max_per_item: int = MAX_PER_ITEM,
    preserve: set[bytes] | None = None,
) -> dict[bytes, str]:
    """Deduplicate per-item hover brightness variants and enforce `limit` via FIFO eviction (never raises)."""
    keep_set = preserve or set()
    kept_by_item: dict[str, list[bytes]] = defaultdict(list)
    selected: set[bytes] = set()

    # Walk newest-first so recent observations win; preserved keys are always retained within limit.
    items_rev = list(mapping.items())
    items_rev.reverse()
    for icon, item_id in items_rev:
        if not isinstance(icon, bytes) or len(icon) != 75:
            continue
        if not item_id:
            # Retain explicit conflict tombstones ("") unless total capacity requires pruning below.
            selected.add(icon)
            continue
        bucket = kept_by_item[item_id]
        if icon in keep_set:
            bucket.append(icon)
            selected.add(icon)
            continue
        if len(bucket) >= max_per_item:
            continue
        if any(difference(icon, prev_icon) <= NEAR_DUPLICATE_DIFF for prev_icon in bucket):
            continue
        bucket.append(icon)
        selected.add(icon)

    compacted = {
        icon: item_id
        for icon, item_id in mapping.items()
        if icon in selected
    }
    if len(compacted) > limit:
        # 1) Prune oldest conflict tombstones ("") first.
        for icon in list(compacted.keys()):
            if len(compacted) <= limit:
                break
            if compacted[icon] == "" and icon not in keep_set:
                del compacted[icon]
    if len(compacted) > limit:
        # 2) FIFO-evict oldest non-preserved entries.
        for icon in list(compacted.keys()):
            if len(compacted) <= limit:
                break
            if icon not in keep_set:
                del compacted[icon]
    if len(compacted) > limit:
        # 3) Hard cap even if a single batch exceeded limit.
        excess = len(compacted) - limit
        for icon in list(compacted.keys())[:excess]:
            del compacted[icon]
    return compacted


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


_LEADING_OCR_NOISE = re.compile(r"^[!¡|¦•·\-+*\[【\]】\s]+")
_TRAILING_OCR_NOISE = re.compile(r"(?:\s+[1Il|!\]】\[【]|(?<=[가-힣])[1Il|!\]】\[【])$")
_POSSESSIVE_PARTICLE_RE = re.compile(r"([가-힣])의\s*([가-힣])")
_ZERO_SPLIT_RE = re.compile(r"[0oO]([가-힣])")

# Curated real-gameplay WinRT OCR preview aliases (verified from live HUNGER desktop.log).
# Always resolved through parse_lines(store, [canonical_ko]) with spelling=True (preview-only; never teaches icons).
# Note: '셀락' and '밀람' are intentionally excluded here so 1-Jamo retry tests in test_hover.py remain unchanged.
_OCR_PREVIEW_ALIASES: dict[str, str] = {
    "화려한은피": "화려한 은패",
    "마대잡당": "마대 잡낭",
    "비를거리는자의손": "비틀거리는 자의 손",
    "슨집게": "녹슨 집게",
    "숫양의뿔": "숫양 뿔",
    "축축한형겊": "축축한 헝겊",
    "사승쁠": "사슴뿔",
    "브라운베디": "브라운 베티",
    "연골일람": "연골 밀랍",
    "가축방어판": "가죽 방어판",
    "척탄병의전투배당": "척탄병의 전투 배낭",
    "전학말뚝": "천막 말뚝",
    "역한사과": "익힌 사과",
    "마저렁구": "마저럼",
    "조잡한단약": "조잡한 탄약",
    "로스머n리": "로즈메리",
    "정교한사스": "정교한 사슬",
    "의사제작법-조잡한혈액주다": "의사 제작법 - 조잡한 혈액 주머니",
}

_DECODE_CACHE: dict[str, tuple[str, dict[bytes, str]]] = {}


def _cached_decode_icons(store, key: str) -> dict[bytes, str]:
    raw = store.get(key, "{}") or "{}"
    hit = _DECODE_CACHE.get(key)
    if hit is not None and hit[0] == raw:
        return hit[1]
    decoded = decode_icons(raw)
    _DECODE_CACHE[key] = (raw, decoded)
    return decoded


def resolve_icon_first_hover(store, icon, item_id: str) -> tuple[str | None, str]:
    """Validate an already-matched Icon-First item ID without rewriting `slot.tooltips.v1` on MainThread."""
    if not isinstance(item_id, str) or not item_id:
        return None, "name"
    if icon is not None and (not isinstance(icon, (bytes, bytearray)) or len(icon) != 75):
        return None, "title"
    row = store.db.execute("SELECT 1 FROM items WHERE id=? AND active=1", (item_id,)).fetchone()
    if row is None:
        return None, "name"
    if icon is not None:
        manual = _cached_decode_icons(store, ICONS)
        confirmed = {v for k, v in manual.items() if same_art(bytes(icon), k)}
        if confirmed and confirmed != {item_id}:
            return None, "conflict"
    return item_id, ""


def _strip_edge_ocr_noise(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = _LEADING_OCR_NOISE.sub("", s).strip()
    s = _TRAILING_OCR_NOISE.sub("", s).strip()
    return s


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
        cleaned_readings = list(readings)
        if not spelling:
            for r in readings:
                raw_s = r.text.strip()
                # 1. Strip leading '!' / '|' and trailing '1' / 'I' / '|' / ']' OCR border artifacts
                #    (e.g. '! 시큼한 마늘', '타작 바구니 1', '납골당 열쇠 1', '화려한 은피1', '해진자루 I').
                cleaned_edge = _strip_edge_ocr_noise(raw_s)
                candidates_to_try: list[str] = []
                if cleaned_edge and cleaned_edge != raw_s:
                    candidates_to_try.append(cleaned_edge)
                base_for_variants = cleaned_edge or raw_s
                # 2. Curated real-gameplay OCR alias lookup (e.g. '화려한 은피' -> '화려한 은패', '마대 잡당' -> '마대 잡낭').
                alias_ko = _OCR_PREVIEW_ALIASES.get(_key(base_for_variants))
                if alias_ko:
                    candidates_to_try.append(alias_ko)
                # 3. Korean possessive particle '의' normalization (e.g. '숫양의 뿔' -> '숫양 뿔').
                if "의" in base_for_variants:
                    no_pos = _POSSESSIVE_PARTICLE_RE.sub(r"\1 \2", base_for_variants)
                    if no_pos != base_for_variants:
                        candidates_to_try.append(no_pos)
                # 4. Korean patch spells Ampoule with 풀; OCR/spelling often reads 플.
                if "앰플" in base_for_variants:
                    candidates_to_try.append(base_for_variants.replace("앰플", "앰풀"))

                for cand_txt in candidates_to_try:
                    c_parsed = parse_lines(store, [cand_txt])
                    if not c_parsed:
                        continue
                    c_rd = c_parsed[0]
                    if c_rd not in cleaned_readings:
                        cleaned_readings.append(c_rd)
                    if c_rd.exact and len(c_rd.candidates) == 1:
                        spelling = True
                        reading = c_rd
                        break
                if spelling:
                    break
        if not spelling:
            # 5. Hangul 'ㅇ'-initial syllable OCR split ('조잡한 0법풀' / '! 조잡한 0법풀' -> '조잡한 앰풀').
            z_id = _zero_split_preview_match(store, cleaned_readings)
            if z_id:
                spelling = True
                matched_id = z_id
        if not spelling and allow_fuzzy:
            fuzzy_id = _unique_jamo_preview_match(store, cleaned_readings)
            if fuzzy_id:
                spelling = True
                matched_id = fuzzy_id
        if not spelling:
            return None, "name"
    item_id = matched_id if matched_id is not None else reading.candidates[0]
    if icon is None:
        return item_id, "spelling" if spelling else "dim"
    manual = _cached_decode_icons(store, ICONS)
    confirmed = {v for k, v in manual.items() if same_art(icon, k)}
    if confirmed and confirmed != {item_id}:
        return None, "conflict"
    if spelling:
        prior = _cached_decode_icons(store, TOOLTIPS)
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
    previous = _cached_decode_icons(store, TOOLTIPS)
    updated = previous.copy()
    accepted = {}
    for icon, reading in observations:
        if not reading.exact or len(reading.candidates) != 1:
            continue
        item_id = reading.candidates[0]
        if icon in updated:
            if updated[icon] != item_id:
                # Keep an explicit conflict marker until these observations are cleared.
                updated[icon] = ""
                accepted.pop(icon, None)
                continue
            accepted[icon] = item_id
            continue
        if any(
            prev_id == item_id and difference(icon, prev_icon) <= NEAR_DUPLICATE_DIFF
            for prev_icon, prev_id in updated.items()
        ):
            accepted[icon] = item_id
            continue
        updated[icon] = item_id
        accepted[icon] = item_id
    if updated != previous or len(updated) > LIMIT:
        updated = compact_tooltip_icons(
            updated,
            limit=LIMIT,
            max_per_item=MAX_PER_ITEM,
            preserve=set(accepted),
        )
    if updated != previous:
        raw_saved = json.dumps({k.hex(): v for k, v in updated.items()})
        with store.db:
            store.set(TOOLTIPS, raw_saved)
        _DECODE_CACHE[TOOLTIPS] = (raw_saved, updated)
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
