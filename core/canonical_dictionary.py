"""Unified Canonical Data Dictionary (`HA_CanonicalDictionary`) & Bilingual Normalization.

Provides an immutable English + UE5 `source_hash` (`FTextLocalizationResource::HashString` /
UTF-32-LE IEEE CRC32) anchor across all HUNGER domain entities:
  - `item`       : 907+ catalog items (`ID_*`)
  - `quest`      : story chains & expedition quests
  - `skill`      : Mastery & character skills (`mastery_*`, etc.)
  - `branch`     : Mastery categories (`cunning`, `physiology`, `survival`, `arms`, `martial`)
  - `profession` : 9 Gathering & Crafting professions (`scavenger`, `conservator`, `artificer`, ...)
  - `place`      : Expedition maps & printed/HUD landmarks (`jacques_bridge`, `Well of Stars`, ...)
  - `cosmetic`   : Character & shared skins (`HA_CosmeticSchema`)
  - `container`  : Loot containers & gathering nodes (`HA_ItemDropSource`)

Design guarantees (`AGENTS.md` Rules 2, 3, 4, 5):
  - Strictly read-only on personal user tables (`HA_UserProfile`, `HA_StashInventory`, etc.).
  - Preserves every historical Korean translation in `aliases_json` whenever a Korean patch changes
    terminology (e.g. `수집가` <-> `수색꾼`, `보존가` <-> `보존 관리인`, `장인` <-> `기술공`, `기본 앰풀` -> new term).
  - Dual-redundant `split_bilingual_smart` turns `한글명 (English Name)` into an error-correcting pair:
    canonical `(English Name)` resolves even if Korean was re-translated or OCR-garbled, while `한글명`
    resolves even if `(English...` was truncated at a 2-line tooltip wrap.
"""

from __future__ import annotations

from collections import defaultdict
import json
import re
import sqlite3
from typing import Any, Sequence
import zlib

from locres import clean_text, norm, split_bilingual

CANONICAL_DICTIONARY_SCHEMA = """
CREATE TABLE IF NOT EXISTS HA_CanonicalDictionary (
    dict_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type       TEXT NOT NULL
                      CHECK(entity_type IN ('item', 'quest', 'skill', 'branch', 'place', 'profession', 'cosmetic', 'container')),
    canonical_id      TEXT NOT NULL,
    name_en           TEXT NOT NULL,
    ue_source_hash    INTEGER NOT NULL,
    locres_ns         TEXT NOT NULL DEFAULT '',
    locres_key        TEXT NOT NULL DEFAULT '',
    name_ko_current   TEXT NOT NULL DEFAULT '',
    name_zh           TEXT NOT NULL DEFAULT '',
    name_ja           TEXT NOT NULL DEFAULT '',
    bilingual_display TEXT NOT NULL DEFAULT '',
    aliases_json      TEXT NOT NULL DEFAULT '[]',
    patch_hash        TEXT NOT NULL DEFAULT '',
    updated_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(entity_type, canonical_id)
);

CREATE INDEX IF NOT EXISTS IDX_HA_CanonDict_TypeHash
    ON HA_CanonicalDictionary(entity_type, ue_source_hash);
CREATE INDEX IF NOT EXISTS IDX_HA_CanonDict_TypeEn
    ON HA_CanonicalDictionary(entity_type, name_en COLLATE NOCASE);
"""

# Canonical 9 HUNGER professions (English source string -> canonical key & known Korean variants).
CANONICAL_PROFESSIONS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("scavenger", "Scavenger", "수집가", ("수색꾼", "스캐빈저", "고물상", "약탈자")),
    ("naturalist", "Naturalist", "박물학자", ("자연학자",)),
    ("conservator", "Conservator", "보존가", ("보존 관리인", "보존관리인", "복원가")),
    ("outfitter", "Outfitter", "복식 제작자", ("장비 장인", "장비장인", "복식제작자", "장비 제작자", "의상제작자", "재봉사")),
    ("physician", "Physician", "의사", ("의무관", "치료사", "약제사")),
    ("cook", "Cook", "요리사", ("조리사",)),
    ("artificer", "Artificer", "장인", ("기술공", "기술자", "발명가")),
    ("metallurgist", "Metallurgist", "야금술사", ("금속공예가", "금속 공예가", "금속공", "대장장이")),
    ("gunsmith", "Gunsmith", "총기 장인", ("총기장인", "총포제작자", "총포 제작자", "총포공")),
)

_COMPACT_PUNCT_RE = re.compile(r"[^0-9a-zA-Z가-힣]")
_OPEN_DELIMS = {"(": ")", "[": "]", "{": "}", "（": "）", "【": "】"}
_CLOSE_TO_OPEN = {v: k for k, v in _OPEN_DELIMS.items()}
_LATIN_FRAGMENT_RE = re.compile(r"[A-Za-z]{2,}")
_HANGUL_RE = re.compile(r"[가-힣]")


def ue_str_crc32(text: str) -> int:
    """Compute Unreal Engine `FTextLocalizationResource::HashString` (`FCrc::StrCrc32` over TCHAR32)."""
    if not text:
        return 0
    return zlib.crc32(text.encode("utf-32-le")) & 0xFFFFFFFF


def ue_candidate_hashes(name_en: str) -> tuple[int, ...]:
    """Ordered UE5 DataTable `source_hash` candidates for an English canonical label.

    Index 0 is always the exact `ue_str_crc32(name_en)`. Subsequent entries cover real UE5
    DataTable quirks observed in HUNGER (trailing space on `'Crude Ampoule '` / `'Well of Stars '`,
    recipe separator `' - '` vs `' • '`, Title Case vs ALL-CAPS map landmarks, and `'of the'`).
    """
    base = clean_text(name_en)
    if not base:
        return ()
    variants: list[str] = [base, f"{base} ", f" {base}"]
    if " - " in base:
        variants.append(base.replace(" - ", " • "))
        variants.append(base.replace(" - ", " · "))
    if " • " in base:
        variants.append(base.replace(" • ", " - "))
    if base.isupper() or base.islower():
        tc = base.title().replace("'S", "'s")
        variants.extend([tc, f"{tc} "])
    else:
        tc = base
    if " of " in tc and " of the " not in tc:
        ot = tc.replace(" of ", " of the ", 1)
        variants.extend([ot, f"{ot} "])
    if not tc.lower().startswith("the "):
        variants.extend([f"The {tc}", f"The {tc} "])

    out: list[int] = []
    seen: set[int] = set()
    for v in variants:
        h = ue_str_crc32(v)
        if h and h not in seen:
            seen.add(h)
            out.append(h)
    return tuple(out)


def compact_lookup_key(text: str) -> str:
    """Normalized whitespace/punctuation-insensitive lookup key preserving Hangul & ASCII."""
    return _COMPACT_PUNCT_RE.sub("", norm(text))


def rejoin_wrapped_bilingual_lines(lines: Sequence[str]) -> list[str]:
    """Rejoin 2-line wrapped bilingual titles like `['장인의 제작법 (Artificer', 'Recipe)']`."""
    cleaned = [clean_text(x) for x in lines if clean_text(x)]
    if len(cleaned) <= 1:
        return cleaned
    merged: list[str] = []
    i = 0
    while i < len(cleaned):
        cur = cleaned[i]
        if i + 1 < len(cleaned):
            nxt = cleaned[i + 1]
            # Unclosed '(' / '[' on cur that closes on nxt
            open_cnt = cur.count("(") + cur.count("（") - cur.count(")") - cur.count("）")
            close_nxt = nxt.count(")") + nxt.count("）") - nxt.count("(") - nxt.count("（")
            if open_cnt > 0 and close_nxt > 0:
                joiner = "" if cur.endswith("-") else " "
                merged.append(f"{cur}{joiner}{nxt}".strip())
                i += 2
                continue
        merged.append(cur)
        i += 1
    return merged


def split_bilingual_smart(text: str) -> tuple[str, str | None, bool]:
    """Split `한글명 (English Name)` into `(ko_part, en_part, is_closed_complete)`.

    Handles:
      1. Balanced `한글명 (English Name)` (including nested parens like `(Foo (Bar))` and
         OCR bracket substitutions `[English Name]` / `{English Name}`) -> `(ko, en, True)`.
      2. Unclosed 1st-line wrapped tooltip titles like `장인의 제작법 - 녹슨 집게 (Artificer`
         where Hangul precedes `(` + Latin letters -> `(ko, en_fragment, False)`.
      3. Non-bilingual strings (`기본 앰풀` or `Basic Ampoule`) -> `(cleaned, None, False)`.
    """
    s = clean_text(text)
    if not s:
        return "", None, False

    # 1. Standard balanced ')' via locres.split_bilingual
    std = split_bilingual(s)
    if std is not None:
        left, right = std[0].strip(), std[1].strip()
        if left and right and _LATIN_FRAGMENT_RE.search(right):
            return left, right, True

    # 2. Balanced OCR bracket variants: '[English]', '{English}', '（English）', '【English】'
    last_ch = s[-1]
    if last_ch in _CLOSE_TO_OPEN:
        open_ch = _CLOSE_TO_OPEN[last_ch]
        depth = 0
        for idx in range(len(s) - 1, -1, -1):
            ch = s[idx]
            if ch == last_ch:
                depth += 1
            elif ch == open_ch:
                depth -= 1
                if depth == 0:
                    left = s[:idx].strip()
                    right = s[idx + 1 : -1].strip()
                    if left and right and _HANGUL_RE.search(left) and _LATIN_FRAGMENT_RE.search(right):
                        return left, right, True
                    break

    # 3. Unclosed trailing '(' / '[' / '{' on line-wrapped bilingual title
    for open_ch in ("(", "（", "[", "{"):
        pos = s.rfind(open_ch)
        if pos > 0:
            close_ch = _OPEN_DELIMS[open_ch]
            if close_ch not in s[pos + 1 :]:
                left = s[:pos].strip()
                right = s[pos + 1 :].strip()
                if left and _HANGUL_RE.search(left) and (not right or _LATIN_FRAGMENT_RE.search(right)):
                    return left, (right or None), False

    return s, None, False


def format_bilingual(name_ko: str, name_en: str) -> str:
    """Format `한글명 (English)` without duplicating `(English)` if already present."""
    ko = clean_text(name_ko)
    en = clean_text(name_en)
    if not ko:
        return en
    if not en or norm(ko) == norm(en):
        return ko
    sp = split_bilingual(ko)
    if sp and norm(sp[1]) == norm(en):
        return ko
    return f"{ko} ({en})"


def ensure_canonical_dictionary_schema(db: sqlite3.Connection) -> None:
    db.executescript(CANONICAL_DICTIONARY_SCHEMA)
    cols = {
        str(r[1]).lower()
        for r in db.execute("PRAGMA table_info(HA_CanonicalDictionary)").fetchall()
    }
    if "name_zh" not in cols:
        db.execute("ALTER TABLE HA_CanonicalDictionary ADD COLUMN name_zh TEXT NOT NULL DEFAULT ''")
    if "name_ja" not in cols:
        db.execute("ALTER TABLE HA_CanonicalDictionary ADD COLUMN name_ja TEXT NOT NULL DEFAULT ''")


def _load_bundled_i18n_dictionary() -> tuple[dict[tuple[str, str], tuple[str, str]], dict[str, tuple[str, str]]]:
    """Load bundled 4-language `i18n_dictionary.json` `(zh, ja)` mappings by `(entity_type, canonical_id)` and `name_en`."""
    from pathlib import Path

    by_id: dict[tuple[str, str], tuple[str, str]] = {}
    by_en: dict[str, tuple[str, str]] = {}
    dict_path = Path(__file__).resolve().parent.parent / "games" / "hunger" / "data" / "i18n_dictionary.json"
    if not dict_path.is_file():
        return by_id, by_en
    try:
        payload = json.loads(dict_path.read_text(encoding="utf-8"))
        for row in payload.get("entries", []):
            if not isinstance(row, dict):
                continue
            et = str(row.get("entity_type") or "").strip()
            cid = str(row.get("canonical_id") or "").strip()
            en = clean_text(row.get("en") or "")
            zh = clean_text(row.get("zh") or "")
            ja = clean_text(row.get("ja") or "")
            if et and cid and (zh or ja):
                by_id[(et, cid)] = (zh, ja)
            if en and (zh or ja) and en.lower() not in by_en:
                by_en[en.lower()] = (zh, ja)
    except Exception:
        pass
    return by_id, by_en


def _table_exists(db: sqlite3.Connection, name: str) -> bool:
    return bool(
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,),
        ).fetchone()
    )


def _merge_aliases(existing_json: str, *candidates: str, exclude: Sequence[str] = ()) -> list[str]:
    try:
        arr = json.loads(existing_json or "[]")
        if not isinstance(arr, list):
            arr = []
    except Exception:
        arr = []
    excl_norm = {norm(x) for x in exclude if clean_text(x)}
    out: list[str] = []
    seen: set[str] = set()
    for raw in [*arr, *candidates]:
        c = clean_text(raw)
        if not c:
            continue
        nk = norm(c)
        if not nk or nk in seen or nk in excl_norm:
            continue
        seen.add(nk)
        out.append(c)
    return out


def _resolve_from_locres(
    name_en: str,
    explicit_keys: Sequence[tuple[str, str, int]],
    locres_records: dict[tuple[str, str], tuple[int, str]] | None,
    by_hash: dict[int, list[tuple[tuple[str, str], str]]],
    *,
    prefer_namespaces: tuple[str, ...] = ("", "Herbs"),
) -> tuple[str, str, int, str] | None:
    """Resolve `(ns, key, source_hash, pure_ko)` from `locres_records` via explicit key or `ue_str_crc32`."""
    if not locres_records:
        return None

    # 1. Explicit `(ns, key, source_hash)` binding (e.g. from `loc_keys` or previous dictionary sync)
    valid_explicit: list[tuple[tuple[str, str], int, str]] = []
    for ns, k, h in explicit_keys:
        if not k:
            continue
        hit = locres_records.get((ns, k))
        if hit is not None and (not h or int(hit[0]) == int(h)):
            txt = clean_text(hit[1])
            if txt:
                valid_explicit.append(((ns, k), int(hit[0]), txt))

    if not valid_explicit:
        # 2. Deterministic Unreal `source_hash` (`UTF-32-LE CRC32`) lookup!
        for cand_h in ue_candidate_hashes(name_en):
            entries = by_hash.get(cand_h)
            if not entries:
                continue
            # Filter to preferred namespaces if multiple namespaces share the string, else accept all
            pref = [e for e in entries if e[0][0] in prefer_namespaces]
            chosen = pref if pref else entries
            valid_explicit = [(nk, cand_h, txt) for nk, txt in chosen if txt]
            if valid_explicit:
                break

    if not valid_explicit:
        return None

    # Extract pure Korean text (strip trailing `(English)` if `locres_records` came from a bilingual file)
    pure_texts: dict[str, tuple[tuple[str, str], int]] = {}
    for nk, h, raw_t in valid_explicit:
        sp = split_bilingual(raw_t)
        pure = clean_text(sp[0]) if (sp and clean_text(sp[0])) else clean_text(raw_t)
        if pure:
            # Prefer namespace '' as primary representative key
            if pure not in pure_texts or nk[0] == "":
                pure_texts[pure] = (nk, h)

    if len(pure_texts) == 1:
        pure_ko, (best_nk, best_h) = next(iter(pure_texts.items()))
        return best_nk[0], best_nk[1], best_h, pure_ko

    # If multiple distinct translations exist for the same short English word, pick namespace '' only if unanimous there
    ns0 = {
        (clean_text(split_bilingual(t)[0]) if split_bilingual(t) else clean_text(t)): (nk, h)
        for nk, h, t in valid_explicit
        if nk[0] == ""
    }
    if len(ns0) == 1:
        pure_ko, (best_nk, best_h) = next(iter(ns0.items()))
        if pure_ko:
            return best_nk[0], best_nk[1], best_h, pure_ko
    return None


def sync_canonical_dictionary(
    db_or_store: Any,
    locres_records: dict[tuple[str, str], tuple[int, str]] | None = None,
    *,
    patch_hash: str = "",
    propagate_to_catalog: bool = True,
) -> dict[str, int]:
    """Build or update `HA_CanonicalDictionary` across all 8 HUNGER entity domains.

    - Never touches personal tables (`HA_UserProfile`, `HA_StashInventory`, `HA_UserQuestProgress`, etc.).
    - When `locres_records` is provided, automatically discovers any renamed Korean terms via
      Unreal `source_hash` (`ue_str_crc32(name_en)`), updates `name_ko_current`, preserves previous
      Korean names in `aliases_json`, and (when `propagate_to_catalog=True`) registers new item/skill
      aliases so searches and `[` / `F9` / hover OCR immediately recognize both old and new names!
    """
    db: sqlite3.Connection = db_or_store.db if hasattr(db_or_store, "db") else db_or_store
    ensure_canonical_dictionary_schema(db)

    by_hash: dict[int, list[tuple[tuple[str, str], str]]] = defaultdict(list)
    if locres_records:
        for nk, (h, txt) in locres_records.items():
            ct = clean_text(txt)
            if ct:
                by_hash[int(h)].append((nk, ct))

    existing_rows: dict[tuple[str, str], sqlite3.Row | tuple] = {}
    cur = db.execute(
        """SELECT entity_type, canonical_id, locres_ns, locres_key, ue_source_hash,
                  name_ko_current, aliases_json, patch_hash, name_zh, name_ja
           FROM HA_CanonicalDictionary"""
    )
    for r in cur.fetchall():
        existing_rows[(str(r[0]), str(r[1]))] = r
    i18n_by_id, i18n_by_en = _load_bundled_i18n_dictionary()

    loc_keys_by_item: dict[str, list[tuple[str, str, int]]] = defaultdict(list)
    if _table_exists(db, "loc_keys"):
        for r in db.execute("SELECT id, ns, k, source_hash FROM loc_keys").fetchall():
            loc_keys_by_item[str(r[0])].append((str(r[1]), str(r[2]), int(r[3] or 0)))

    item_aliases_map: dict[str, list[str]] = defaultdict(list)
    if _table_exists(db, "aliases"):
        for r in db.execute("SELECT id, name FROM aliases").fetchall():
            if r[0] and r[1]:
                item_aliases_map[str(r[0])].append(str(r[1]))

    # Seed list of `(entity_type, canonical_id, name_en, seed_ko, extra_aliases, explicit_loc_keys)`
    seeds: list[tuple[str, str, str, str, list[str], list[tuple[str, str, int]]]] = []

    # 1. Items (`items`)
    if _table_exists(db, "items"):
        for r in db.execute("SELECT id, en, ko, base_ko FROM items WHERE active=1").fetchall():
            iid, en, ko, base_ko = str(r[0]), clean_text(r[1]), clean_text(r[2]), clean_text(r[3])
            if iid and en:
                extras = [x for x in (base_ko, *item_aliases_map.get(iid, ())) if x]
                seeds.append(("item", iid, en, ko or base_ko, extras, loc_keys_by_item.get(iid, [])))

    # 2. Story & Expedition Quests (`HA_QuestChain` + `quest_map_guide.QUEST_MAP_PINS`)
    seen_quests: set[str] = set()
    if _table_exists(db, "HA_QuestChain"):
        for r in db.execute(
            "SELECT quest_id, title_en, title_ko_patch, title_ko_companion FROM HA_QuestChain"
        ).fetchall():
            qid, ten, tko_p, tko_c = str(r[0]), clean_text(r[1]), clean_text(r[2]), clean_text(r[3])
            if qid and ten:
                seen_quests.add(qid)
                seeds.append(("quest", qid, ten, tko_p or tko_c, [tko_c] if tko_c else [], []))
    try:
        from quest_map_guide import QUEST_MAP_PINS

        for pin in QUEST_MAP_PINS:
            if pin.quest_id and pin.title_en and pin.quest_id not in seen_quests:
                seen_quests.add(pin.quest_id)
                base_ko = clean_text(pin.title_ko.split("(")[0].split("·")[0])
                seeds.append(("quest", pin.quest_id, clean_text(pin.title_en), base_ko, list(pin.aliases), []))
    except Exception:
        pass

    # 3. Skills (`HA_Skill`)
    if _table_exists(db, "HA_Skill"):
        for r in db.execute("SELECT skill_id, name_en, name_ko FROM HA_Skill").fetchall():
            sid, sen, sko = str(r[0]), clean_text(r[1]), clean_text(r[2])
            if sid and sen:
                pure_sko = clean_text(sko.split("(")[0])
                seeds.append(("skill", sid, sen, pure_sko, [sko] if sko != pure_sko else [], []))

    # 4. Mastery Branches (`MASTERY_BRANCHES`)
    try:
        from growth_seed import MASTERY_BRANCHES

        for b in MASTERY_BRANCHES:
            bid = str(b.get("branch") or "").strip()
            ben = clean_text(b.get("name_en") or "")
            bko = clean_text(b.get("name_ko") or "")
            if bid and ben:
                seeds.append(("branch", bid, ben, bko, [], []))
    except Exception:
        pass

    # 5. Professions (9 canonical Gathering & Crafting professions)
    for pkey, pen, pko, pals in CANONICAL_PROFESSIONS:
        seeds.append(("profession", pkey, pen, pko, list(pals), []))

    # 6. Places: Expedition Maps + Landmarks
    try:
        from quest_map_guide import EXPEDITION_MAPS, MAP_LANDMARKS, QUEST_MAP_PINS

        seen_places: set[str] = set()
        seen_place_en: set[str] = set()
        for mid, minfo in EXPEDITION_MAPS.items():
            seen_places.add(mid)
            en_m = clean_text(minfo.name_en)
            seen_place_en.add(norm(en_m))
            seeds.append(("place", mid, en_m, clean_text(minfo.name_ko), list(minfo.aliases), []))
        for mid, lms in MAP_LANDMARKS.items():
            for lm in lms:
                lbl = clean_text(lm.get("label") or "")
                if not lbl:
                    continue
                tc = lbl.title().replace("'S", "'s")
                if norm(tc) in seen_place_en:
                    continue
                cid = f"{mid}:{re.sub(r'[^a-z0-9]+', '_', lbl.lower()).strip('_')}"
                if cid not in seen_places:
                    seen_places.add(cid)
                    seen_place_en.add(norm(tc))
                    seeds.append(("place", cid, tc, "", [lbl, *lm.get("aliases", ())], []))
        for pin in QUEST_MAP_PINS:
            l_en = clean_text(pin.landmark_en)
            l_ko = clean_text(pin.landmark_ko)
            if l_en and norm(l_en) not in seen_place_en:
                cid = f"{pin.map_id}:{re.sub(r'[^a-z0-9]+', '_', l_en.lower()).strip('_')}"
                if cid not in seen_places:
                    seen_places.add(cid)
                    seen_place_en.add(norm(l_en))
                    seeds.append(("place", cid, l_en, l_ko, [], []))
    except Exception:
        pass

    # 7. Cosmetics (`HA_CosmeticSchema`)
    if _table_exists(db, "HA_CosmeticSchema"):
        for r in db.execute("SELECT schema_id, name_en, name_ko FROM HA_CosmeticSchema").fetchall():
            cid, cen, cko = str(r[0]), clean_text(r[1]), clean_text(r[2])
            eff_en = cen or cid
            if cid and (cen or cko):
                seeds.append(("cosmetic", cid, eff_en, cko, [], []))

    # 8. Loot Containers & Gathering Nodes (`HA_ItemDropSource`)
    if _table_exists(db, "HA_ItemDropSource"):
        seen_cont: set[str] = set()
        for r in db.execute(
            "SELECT DISTINCT source_slug, source_name_en, source_name_ko FROM HA_ItemDropSource WHERE source_name_en != ''"
        ).fetchall():
            slug, sen, sko = str(r[0]), clean_text(r[1]), clean_text(r[2])
            if slug and sen and slug not in seen_cont:
                seen_cont.add(slug)
                seeds.append(("container", slug, sen, sko, [], []))

    upserted = 0
    renamed = 0

    for etype, cid, name_en, seed_ko, extra_aliases, explicit_lks in seeds:
        prev = existing_rows.get((etype, cid))
        prev_ns = str(prev[2]) if prev else ""
        prev_k = str(prev[3]) if prev else ""
        prev_h = int(prev[4]) if prev else 0
        prev_ko = clean_text(prev[5]) if prev else ""
        prev_aliases_json = str(prev[6]) if prev else "[]"
        prev_patch = str(prev[7]) if prev else ""
        prev_zh = clean_text(prev[8]) if (prev and len(prev) > 8) else ""
        prev_ja = clean_text(prev[9]) if (prev and len(prev) > 9) else ""

        lks = list(explicit_lks)
        if prev_k:
            lks.insert(0, (prev_ns, prev_k, prev_h))

        loc_hit = _resolve_from_locres(name_en, lks, locres_records, by_hash)
        if loc_hit is not None:
            ns_val, k_val, h_val, resolved_ko = loc_hit
        else:
            ns_val = prev_ns or (explicit_lks[0][0] if explicit_lks else "")
            k_val = prev_k or (explicit_lks[0][1] if explicit_lks else "")
            h_val = prev_h or ue_str_crc32(name_en)
            resolved_ko = prev_ko or seed_ko

        seed_zh, seed_ja = i18n_by_id.get((etype, cid)) or i18n_by_en.get(name_en.lower()) or ("", "")
        resolved_zh = seed_zh or prev_zh or name_en
        resolved_ja = seed_ja or prev_ja or name_en

        bilingual = format_bilingual(resolved_ko, name_en)
        aliases_list = _merge_aliases(
            prev_aliases_json,
            prev_ko,
            seed_ko,
            resolved_ko,
            resolved_zh,
            resolved_ja,
            name_en,
            bilingual,
            *extra_aliases,
        )
        eff_patch = patch_hash or prev_patch

        if prev_ko and resolved_ko and prev_ko != resolved_ko:
            renamed += 1

        db.execute(
            """INSERT INTO HA_CanonicalDictionary(
                   entity_type, canonical_id, name_en, ue_source_hash,
                   locres_ns, locres_key, name_ko_current, name_zh, name_ja,
                   bilingual_display, aliases_json, patch_hash, updated_at
               ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(entity_type, canonical_id) DO UPDATE SET
                   name_en=excluded.name_en,
                   ue_source_hash=excluded.ue_source_hash,
                   locres_ns=CASE WHEN excluded.locres_key != '' THEN excluded.locres_ns ELSE HA_CanonicalDictionary.locres_ns END,
                   locres_key=CASE WHEN excluded.locres_key != '' THEN excluded.locres_key ELSE HA_CanonicalDictionary.locres_key END,
                   name_ko_current=CASE WHEN excluded.name_ko_current != '' THEN excluded.name_ko_current ELSE HA_CanonicalDictionary.name_ko_current END,
                   name_zh=CASE WHEN excluded.name_zh != '' THEN excluded.name_zh ELSE HA_CanonicalDictionary.name_zh END,
                   name_ja=CASE WHEN excluded.name_ja != '' THEN excluded.name_ja ELSE HA_CanonicalDictionary.name_ja END,
                   bilingual_display=CASE WHEN excluded.bilingual_display != '' THEN excluded.bilingual_display ELSE HA_CanonicalDictionary.bilingual_display END,
                   aliases_json=excluded.aliases_json,
                   patch_hash=CASE WHEN excluded.patch_hash != '' THEN excluded.patch_hash ELSE HA_CanonicalDictionary.patch_hash END,
                   updated_at=CURRENT_TIMESTAMP""",
            (
                etype,
                cid,
                name_en,
                int(h_val),
                ns_val,
                k_val,
                resolved_ko,
                resolved_zh,
                resolved_ja,
                bilingual,
                json.dumps(aliases_list, ensure_ascii=False),
                eff_patch,
            ),
        )
        upserted += 1

        # Propagate newly discovered LocRes Korean translations into catalog/alias tables (never personal tables!)
        if propagate_to_catalog and loc_hit is not None and resolved_ko:
            if etype == "item" and _table_exists(db, "items"):
                if k_val and _table_exists(db, "loc_keys"):
                    db.execute(
                        "INSERT OR IGNORE INTO loc_keys(id, ns, k, source_hash) VALUES(?, ?, ?, ?)",
                        (cid, ns_val, k_val, int(h_val)),
                    )
                if _table_exists(db, "aliases"):
                    for al in (resolved_ko, bilingual):
                        if al:
                            db.execute(
                                "INSERT OR IGNORE INTO aliases(id, name, normalized) VALUES(?, ?, ?)",
                                (cid, al, norm(al)),
                            )
            elif etype == "quest" and _table_exists(db, "HA_QuestChain"):
                db.execute(
                    "UPDATE HA_QuestChain SET title_ko_patch=? WHERE quest_id=? AND title_ko_patch != ?",
                    (resolved_ko, cid, resolved_ko),
                )

    return {"upserted": upserted, "renamed": renamed}


def load_entity_alias_index(db: sqlite3.Connection, entity_type: str) -> dict[str, set[str]]:
    """Return `{compact_lookup_key: {canonical_id, ...}}` for a given `entity_type`."""
    out: dict[str, set[str]] = defaultdict(set)
    if not _table_exists(db, "HA_CanonicalDictionary"):
        return out
    rows = db.execute(
        """SELECT canonical_id, name_en, name_ko_current, bilingual_display, aliases_json
           FROM HA_CanonicalDictionary
           WHERE entity_type=?""",
        (entity_type,),
    ).fetchall()
    for cid_raw, en, ko, bi, al_json in rows:
        cid = str(cid_raw)
        try:
            als = json.loads(al_json or "[]")
            if not isinstance(als, list):
                als = []
        except Exception:
            als = []
        for token in (en, ko, bi, *als):
            ck = compact_lookup_key(str(token or ""))
            if ck:
                out[ck].add(cid)
    return out


def resolve_canonical_entity(
    db: sqlite3.Connection,
    entity_type: str,
    raw_text: str,
) -> tuple[str | None, str]:
    """Resolve pure Korean, pure English, or bilingual `한글 (English)` text to `canonical_id`.

    Priority:
      1. Closed parenthesized `(English)` canonical anchor (survives 100% of future Korean re-translations!).
      2. Full string or stripped `ko_part` exact lookup across `name_ko_current`, `name_en`, and `aliases_json`.
    Returns `(canonical_id, match_source)` or `(None, '')` if ambiguous/unmatched.
    """
    s = clean_text(raw_text)
    if not s or not _table_exists(db, "HA_CanonicalDictionary"):
        return None, ""
    idx = load_entity_alias_index(db, entity_type)
    if not idx:
        return None, ""

    ko_part, en_part, is_closed = split_bilingual_smart(s)
    if is_closed and en_part:
        en_ck = compact_lookup_key(en_part)
        hits = idx.get(en_ck, set())
        if len(hits) == 1:
            return next(iter(hits)), "canonical_en_paren"

    for label, source_tag in ((s, "exact_full"), (ko_part, "ko_part")):
        ck = compact_lookup_key(label)
        if not ck:
            continue
        hits = idx.get(ck, set())
        if len(hits) == 1:
            return next(iter(hits)), source_tag

    return None, ""
