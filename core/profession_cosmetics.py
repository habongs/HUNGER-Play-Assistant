"""Profession Usable Materials (Current & Next-Tier Progression) & Cosmetic Skin Tracker (v2.5.0).

Maintains four additive, local-first SQLite tables (never overwritten by external syncs):
  - ``HA_CosmeticSchema``       : Discovered, level-up locked, drop-locked, or crafted cosmetic schemas
  - ``HA_CosmeticRequirement``  : Exact crafting materials per cosmetic schema (never fabricated for locked skins)
  - ``HA_CraftingRecipe``       : Verified & ``[``-scanned Château crafting/refining recipes by profession & tier
  - ``HA_CraftingRequirement``  : Ingredients per crafting/refining recipe

Also automatically classifies:
  - All 163 Profession Recipe items in ``items`` (``category='Recipes'``) by English/Korean profession prefix
  - All 129 Cosmetic Schema Blueprint drop items in ``items`` (``category='Recipes'`` without profession prefix)
  - All 9 professions' verified 5-tier (Lv.1/75/150/225/300) material progressions from
    ``games/hunger/data/profession_and_cosmetics.json``
"""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import json
import re
import sqlite3
from typing import Any

from core.paths import resolve_resource
from economy import canonical_profession_key

PROFESSION_COSMETICS_SCHEMA = """
CREATE TABLE IF NOT EXISTS HA_CosmeticSchema (
    schema_id     TEXT PRIMARY KEY,
    character_key TEXT NOT NULL DEFAULT 'all',
    slot_type     TEXT NOT NULL DEFAULT 'outfit'
                  CHECK(slot_type IN ('outfit', 'bag', 'weapon', 'emblem')),
    name_ko       TEXT NOT NULL,
    name_en       TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'discovered'
                  CHECK(status IN ('discovered', 'locked_level', 'locked_drop', 'crafted', 'excluded')),
    unlock_level  INTEGER CHECK(unlock_level IS NULL OR unlock_level >= 1),
    source_note   TEXT NOT NULL DEFAULT '',
    updated_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS HA_CosmeticRequirement (
    schema_id     TEXT NOT NULL,
    item_id       TEXT NOT NULL,
    required_qty  INTEGER CHECK(required_qty IS NULL OR required_qty >= 1),
    submitted_qty INTEGER NOT NULL DEFAULT 0 CHECK(submitted_qty >= 0),
    PRIMARY KEY (schema_id, item_id)
);

CREATE TABLE IF NOT EXISTS HA_CraftingRecipe (
    recipe_key      TEXT PRIMARY KEY,
    profession      TEXT NOT NULL,
    rank_tier       TEXT NOT NULL DEFAULT 'apprentice'
                    CHECK(rank_tier IN ('apprentice', 'journeyman', 'expert', 'artisan', 'mastercrafter')),
    min_skill_level INTEGER NOT NULL DEFAULT 1 CHECK(min_skill_level >= 1),
    output_item_id  TEXT NOT NULL DEFAULT '',
    name_ko         TEXT NOT NULL,
    name_en         TEXT NOT NULL DEFAULT '',
    learned         INTEGER NOT NULL DEFAULT 0 CHECK(learned IN (0, 1)),
    source          TEXT NOT NULL DEFAULT 'seed',
    updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS HA_CraftingRequirement (
    recipe_key    TEXT NOT NULL,
    item_id       TEXT NOT NULL,
    required_qty  INTEGER CHECK(required_qty IS NULL OR required_qty >= 1),
    PRIMARY KEY (recipe_key, item_id)
);

CREATE INDEX IF NOT EXISTS IDX_HA_CosmeticSchema_CharStatus
    ON HA_CosmeticSchema(character_key, status);
CREATE INDEX IF NOT EXISTS IDX_HA_CosmeticReq_Item
    ON HA_CosmeticRequirement(item_id, schema_id);
CREATE INDEX IF NOT EXISTS IDX_HA_CraftingRecipe_ProfTier
    ON HA_CraftingRecipe(profession, min_skill_level);
CREATE INDEX IF NOT EXISTS IDX_HA_CraftingReq_Item
    ON HA_CraftingRequirement(item_id, recipe_key);
"""

COSMETIC_STATUSES = frozenset({"discovered", "locked_level", "locked_drop", "crafted", "excluded"})
COSMETIC_SLOT_TYPES = frozenset({"outfit", "bag", "weapon", "emblem"})
RANK_TIERS: tuple[tuple[int, str, str, int, int], ...] = (
    (1, "apprentice", "견습생", 1, 74),
    (2, "journeyman", "숙련공", 75, 149),
    (3, "expert", "전문가", 150, 224),
    (4, "artisan", "장인", 225, 299),
    (5, "mastercrafter", "대가", 300, 375),
)
RANK_KEY_TO_TIER = {k: t for t, k, _ko, _lo, _hi in RANK_TIERS}
RANK_KO_TO_KEY = {ko: k for _t, k, ko, _lo, _hi in RANK_TIERS}

PROF_DISPLAY_KO: dict[str, str] = {
    "scavenger": "수집가(수색꾼)",
    "outfitter": "복식 제작자(장비 장인)",
    "metallurgist": "야금술사",
    "naturalist": "박물학자",
    "physician": "의사",
    "cook": "요리사",
    "conservator": "보존가",
    "gunsmith": "총기 장인",
    "artificer": "장인",
}

PROF_SHORT_KO: dict[str, str] = {
    "scavenger": "수색꾼",
    "outfitter": "장비 장인",
    "metallurgist": "야금술사",
    "naturalist": "박물학자",
    "physician": "의사",
    "cook": "요리사",
    "conservator": "보존가",
    "gunsmith": "총기 장인",
    "artificer": "장인",
}

# Ordered longest-prefix-first so compound prefixes match before '장인'.
_EN_RECIPE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("outfitter recipe", "outfitter"),
    ("gunsmith recipe", "gunsmith"),
    ("metallurgist recipe", "metallurgist"),
    ("naturalist recipe", "naturalist"),
    ("conservator recipe", "conservator"),
    ("scavenger recipe", "scavenger"),
    ("physician recipe", "physician"),
    ("artificer recipe", "artificer"),
    ("cook recipe", "cook"),
)
_KO_RECIPE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("복식 제작자", "outfitter"),
    ("복식제작자", "outfitter"),
    ("장비 장인", "outfitter"),
    ("장비장인", "outfitter"),
    ("장비 제작자", "outfitter"),
    ("총기 장인", "gunsmith"),
    ("총기장인", "gunsmith"),
    ("총포 제작자", "gunsmith"),
    ("야금술사", "metallurgist"),
    ("금속 공예가", "metallurgist"),
    ("박물학자", "naturalist"),
    ("보존가", "conservator"),
    ("수집가", "scavenger"),
    ("수색꾼", "scavenger"),
    ("의사", "physician"),
    ("요리사", "cook"),
    ("장인", "artificer"),
)


@lru_cache(maxsize=1)
def load_profession_cosmetics_data() -> dict[str, Any]:
    """Load and cache externalized 9-profession & cosmetic seed JSON (vault-first, disk fallback)."""
    from core.asset_vault import get_vault_json

    vault_obj = get_vault_json("games/hunger/data/profession_and_cosmetics.json")
    if isinstance(vault_obj, dict):
        return vault_obj
    path = resolve_resource("games", "hunger", "data", "profession_and_cosmetics.json")
    if not path.is_file():
        return {"rank_tiers": [], "professions": {}, "seed_recipes": [], "seed_cosmetics": []}
    return json.loads(path.read_text(encoding="utf-8"))


def skill_level_to_tier(level: int | None) -> tuple[int, str, str, int | None, str]:
    """Map profession skill level (1..375) to (tier_num, rank_key, rank_ko, next_min_level, next_rank_ko)."""
    lv = max(1, int(level or 1))
    for idx, (tnum, rkey, rko, lo, hi) in enumerate(RANK_TIERS):
        if lo <= lv <= hi or idx == len(RANK_TIERS) - 1:
            if idx + 1 < len(RANK_TIERS):
                nxt = RANK_TIERS[idx + 1]
                return tnum, rkey, rko, nxt[3], nxt[2]
            return tnum, rkey, rko, None, ""
    return 1, "apprentice", "견습생", 75, "숙련공"


def detect_recipe_item_profession(item_en: str, item_ko: str = "") -> str | None:
    """Detect the owning profession key for a ``category='Recipes'`` catalog item.

    Returns ``None`` for non-profession Recipes items (which in HUNGER EA 1.0 are
    Cosmetic Schema Blueprint drop items like 'Noble', 'Austerlitz', etc.).
    """
    en_low = (item_en or "").strip().lower()
    for pref, pkey in _EN_RECIPE_PREFIXES:
        if en_low.startswith(pref):
            return pkey
    ko_clean = " ".join((item_ko or "").strip().split())
    if "제작법" in ko_clean or "도안" in ko_clean or "레시피" in ko_clean:
        for pref, pkey in _KO_RECIPE_PREFIXES:
            if ko_clean.startswith(pref):
                return pkey
    return None


def ensure_profession_cosmetics_schema(db: sqlite3.Connection, *, seed: bool = True) -> None:
    """Idempotently create HA_Cosmetic* and HA_Crafting* tables and seed baseline rows.

    Checks table/row existence via read-only SELECT first so opening a concurrent second
    SQLite connection never takes an unnecessary write lock.
    """
    existing = {
        str(r[0])
        for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
            "('HA_CosmeticSchema','HA_CosmeticRequirement','HA_CraftingRecipe','HA_CraftingRequirement')"
        ).fetchall()
    }
    if len(existing) < 4:
        db.executescript(PROFESSION_COSMETICS_SCHEMA)
    if seed:
        data = load_profession_cosmetics_data()
        target_rc = len(data.get("seed_recipes", ()))
        target_cc = len(data.get("seed_cosmetics", ()))
        target_req_c = sum(len(c.get("ingredients", ())) for c in data.get("seed_cosmetics", ()))
        rc = int(db.execute("SELECT COUNT(*) FROM HA_CraftingRecipe").fetchone()[0])
        cc = int(db.execute("SELECT COUNT(*) FROM HA_CosmeticSchema").fetchone()[0])
        req_c = int(db.execute("SELECT COUNT(*) FROM HA_CosmeticRequirement").fetchone()[0])
        if rc < target_rc or cc < target_cc or req_c < target_req_c:
            seed_default_professions_and_cosmetics(db)


def seed_default_professions_and_cosmetics(db: sqlite3.Connection) -> tuple[int, int]:
    """Insert verified baseline crafting recipes & cosmetic schemas without overwriting user edits."""
    data = load_profession_cosmetics_data()
    recipes_added = 0
    cosmetics_added = 0
    with db:
        for rec in data.get("seed_recipes", []):
            rkey = str(rec.get("recipe_key") or "").strip()
            if not rkey:
                continue
            cur = db.execute(
                """INSERT OR IGNORE INTO HA_CraftingRecipe(
                       recipe_key, profession, rank_tier, min_skill_level,
                       output_item_id, name_ko, name_en, learned, source
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rkey,
                    canonical_profession_key(str(rec.get("profession") or "")),
                    str(rec.get("rank_tier") or "apprentice"),
                    max(1, int(rec.get("min_skill_level") or 1)),
                    str(rec.get("output_item_id") or ""),
                    str(rec.get("name_ko") or ""),
                    str(rec.get("name_en") or ""),
                    1 if rec.get("learned") else 0,
                    str(rec.get("source") or "seed"),
                ),
            )
            if cur.rowcount:
                recipes_added += 1
            for ing in rec.get("ingredients", []):
                iid = str(ing.get("item_id") or "").strip()
                if not iid:
                    continue
                qty = ing.get("required_qty")
                req_qty = int(qty) if isinstance(qty, int) and qty >= 1 else None
                db.execute(
                    """INSERT OR IGNORE INTO HA_CraftingRequirement(recipe_key, item_id, required_qty)
                       VALUES (?, ?, ?)""",
                    (rkey, iid, req_qty),
                )

        for cos in data.get("seed_cosmetics", []):
            sid = str(cos.get("schema_id") or "").strip()
            if not sid:
                continue
            st = str(cos.get("status") or "discovered")
            if st not in COSMETIC_STATUSES:
                st = "discovered"
            slot = str(cos.get("slot_type") or "outfit")
            if slot not in COSMETIC_SLOT_TYPES:
                slot = "outfit"
            ulv = cos.get("unlock_level")
            unlock_lv = int(ulv) if isinstance(ulv, int) and ulv >= 1 else None
            cur = db.execute(
                """INSERT OR IGNORE INTO HA_CosmeticSchema(
                       schema_id, character_key, slot_type, name_ko, name_en,
                       status, unlock_level, source_note
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    sid,
                    str(cos.get("character_key") or "all").strip().lower(),
                    slot,
                    str(cos.get("name_ko") or ""),
                    str(cos.get("name_en") or ""),
                    st,
                    unlock_lv,
                    str(cos.get("source_note") or ""),
                ),
            )
            if cur.rowcount:
                cosmetics_added += 1
            for ing in cos.get("ingredients", []):
                iid = str(ing.get("item_id") or "").strip()
                if not iid:
                    continue
                qty = ing.get("required_qty")
                req_qty = int(qty) if isinstance(qty, int) and qty >= 1 else None
                db.execute(
                    """INSERT OR IGNORE INTO HA_CosmeticRequirement(schema_id, item_id, required_qty, submitted_qty)
                       VALUES (?, ?, ?, 0)""",
                    (sid, iid, req_qty),
                )
    return recipes_added, cosmetics_added


def _slugify(text: str) -> str:
    clean = re.sub(r"[^0-9a-zA-Z가-힣]+", "_", (text or "").strip().lower()).strip("_")
    return clean[:48] or "custom"


def build_profession_item_index(
    db: sqlite3.Connection,
    active_prof_levels: dict[str, int],
    items_map: dict[str, dict[str, Any]],
    manual_recipe_profs: dict[str, str] | None = None,
    prefs_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Batch-build O(1) lookup of current-usable & next-tier profession items for the active profile.

    Parameters
    ----------
    active_prof_levels:
        Mapping ``canonical_profession_key -> current_skill_level`` (e.g. ``{'scavenger': 3, 'outfitter': 2}``).
    """
    if not active_prof_levels:
        return {}
    norm_profs: dict[str, int] = {}
    for k, lv in active_prof_levels.items():
        ck = canonical_profession_key(k)
        if ck:
            norm_profs[ck] = max(norm_profs.get(ck, 1), max(1, int(lv or 1)))
    if not norm_profs:
        return {}

    prof_tiers: dict[str, tuple[int, str, str, int | None, str]] = {
        p: skill_level_to_tier(lv) for p, lv in norm_profs.items()
    }
    data = load_profession_cosmetics_data()
    profs_meta = data.get("professions", {})
    manual_map = manual_recipe_profs or {}
    prefs = prefs_map or {}

    # Per item accumulate structured hits:
    # entry = {"current": list[str], "next": list[str], "own_recipe": str, "prof_keys": set[str]}
    acc: dict[str, dict[str, Any]] = {}

    def _slot(iid: str) -> dict[str, Any]:
        e = acc.get(iid)
        if e is None:
            e = {"current": [], "next": [], "own_recipe": "", "prof_keys": set()}
            acc[iid] = e
        return e

    # 1. Exact SQLite crafting/refining recipe requirements (includes verified seeds + user '[' scans!)
    has_recipes = bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_CraftingRecipe'").fetchone()
    )
    if has_recipes:
        placeholders = ",".join("?" for _ in norm_profs)
        rows = db.execute(
            f"""SELECT r.recipe_key, r.profession, r.rank_tier, r.min_skill_level,
                       r.name_ko, r.learned, q.item_id, q.required_qty
                FROM HA_CraftingRecipe r
                JOIN HA_CraftingRequirement q ON q.recipe_key = r.recipe_key
                WHERE r.profession IN ({placeholders})
                ORDER BY r.min_skill_level ASC, r.name_ko ASC""",
            tuple(norm_profs.keys()),
        ).fetchall()
        for r in rows:
            iid = str(r["item_id"])
            if iid not in items_map:
                continue
            pkey = str(r["profession"])
            cur_lv = norm_profs[pkey]
            cur_t, _cur_rk, cur_rko, next_lv, next_rko = prof_tiers[pkey]
            req_lv = int(r["min_skill_level"] or 1)
            rec_tier = RANK_KEY_TO_TIER.get(str(r["rank_tier"] or "apprentice"), 1)
            qty_s = f" ×{r['required_qty']}" if r["required_qty"] else ""
            plabel = PROF_SHORT_KO.get(pkey, pkey)
            rec_name = str(r["name_ko"] or "")
            entry = _slot(iid)
            entry["prof_keys"].add(pkey)
            if rec_tier <= cur_t or req_lv <= cur_lv + 10:
                txt = f"{plabel} · {rec_name}{qty_s}"
                if txt not in entry["current"]:
                    entry["current"].append(txt)
            elif rec_tier == cur_t + 1:
                lvl_tag = f"Lv.{req_lv}" if req_lv > 1 else (f"Lv.{next_lv}" if next_lv else "")
                txt = f"{plabel} {next_rko or ''}({lvl_tag}) · {rec_name}{qty_s}"
                if txt not in entry["next"]:
                    entry["next"].append(txt)

    # 2. Tiered 9-profession material progression from JSON seed (fills in Lv.1/75/150/225/300 craftables!)
    for pkey, cur_lv in norm_profs.items():
        pmeta = profs_meta.get(pkey)
        if not isinstance(pmeta, dict):
            continue
        cur_t, _cur_rk, cur_rko, next_lv, next_rko = prof_tiers[pkey]
        plabel = PROF_SHORT_KO.get(pkey, pkey)
        tiers_dict = pmeta.get("tiers", {})
        for t_str, tinfo in tiers_dict.items():
            try:
                tnum = int(t_str)
            except ValueError:
                continue
            mats = tinfo.get("materials", []) if isinstance(tinfo, dict) else []
            for iid in mats:
                if iid not in items_map:
                    continue
                entry = _slot(iid)
                entry["prof_keys"].add(pkey)
                if tnum <= cur_t:
                    tag = f"{plabel}({cur_rko})"
                    if not any(plabel in s for s in entry["current"]):
                        entry["current"].append(tag)
                elif tnum == cur_t + 1:
                    lvl_s = f"Lv.{next_lv}" if next_lv else f"T{tnum}"
                    tag = f"{plabel} 다음({next_rko} {lvl_s})"
                    if not any(plabel in s for s in entry["next"]):
                        entry["next"].append(tag)

    # 3. Auto-classify all 163 Profession Recipe items in catalog + manual HA_recipe_jobs links
    for iid, item in items_map.items():
        pkey = None
        if iid in manual_map:
            cand = canonical_profession_key(manual_map[iid])
            if cand in norm_profs:
                pkey = cand
        if pkey is None and item.get("category") == "Recipes":
            detected = detect_recipe_item_profession(item.get("en", ""), item.get("ko", ""))
            if detected and detected in norm_profs:
                pkey = detected
        if pkey:
            known = bool(prefs.get(iid, {}).get("recipe_known"))
            plabel = PROF_SHORT_KO.get(pkey, pkey)
            entry = _slot(iid)
            entry["prof_keys"].add(pkey)
            entry["own_recipe"] = f"내 직업 제작법 ({plabel} · {'등록됨' if known else '미등록'})"

    # Format final compact index
    result: dict[str, dict[str, Any]] = {}
    for iid, entry in acc.items():
        is_own_rec = bool(entry["own_recipe"])
        is_current = bool(entry["current"]) or is_own_rec
        is_next = bool(entry["next"]) and not is_current
        if is_own_rec:
            note = entry["own_recipe"]
        elif entry["current"]:
            head = " · ".join(entry["current"][:2])
            note = f"직업(현재): {head}"
            if entry["next"]:
                note += f" / 다음: {entry['next'][0]}"
        elif entry["next"]:
            head = " · ".join(entry["next"][:2])
            note = f"직업(다음 등급): {head}"
        else:
            continue
        result[iid] = {
            "is_current": is_current,
            "is_next_tier": is_next,
            "is_own_recipe": is_own_rec,
            "prof_keys": tuple(sorted(entry["prof_keys"])),
            "note": note,
        }
    return result


def build_cosmetic_item_index(
    db: sqlite3.Connection,
    character_key: str,
    items_map: dict[str, dict[str, Any]],
    prefs_map: dict[str, dict[str, Any]] | None = None,
    *,
    character_level: int = 1,
) -> dict[str, dict[str, Any]]:
    """Batch-build O(1) lookup of active uncrafted cosmetic skin requirements & blueprint drops.

    Includes:
      - ``discovered`` skins (blueprints found/tracked by the player or scanned via ``[``)
      - ``locked_level`` progression outfits for the active character (automatically treated as
        active unlocked ``외형(스킨)`` once ``unlock_level <= character_level``, and ``외형(예정 스킨)``
        for future character levels)
    Excludes ``locked_drop`` (undiscovered RNG weapon/bag blueprints) until discovered or tracked,
    preventing 130+ unowned drop blueprints from flooding loot borders or blocking Stash Cleanup.
    """
    ckey = (character_key or "all").strip().lower()
    cur_lv = max(1, int(character_level or 1))
    prefs = prefs_map or {}
    out: dict[str, dict[str, Any]] = {}

    has_tbl = bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_CosmeticSchema'").fetchone()
    )
    if has_tbl:
        rows = db.execute(
            """SELECT s.schema_id, s.character_key, s.slot_type, s.name_ko, s.status,
                      s.unlock_level, q.item_id, q.required_qty, q.submitted_qty
               FROM HA_CosmeticSchema s
               JOIN HA_CosmeticRequirement q ON q.schema_id = s.schema_id
               WHERE s.status IN ('discovered', 'locked_level')
                 AND (s.character_key = ? OR s.character_key = 'all')
               ORDER BY CASE s.status WHEN 'discovered' THEN 0 ELSE 1 END,
                        COALESCE(s.unlock_level, 999), s.name_ko""",
            (ckey,),
        ).fetchall()
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            iid = str(r["item_id"])
            if iid not in items_map:
                continue
            req = r["required_qty"]
            sub = int(r["submitted_qty"] or 0)
            rem = max(0, int(req) - sub) if isinstance(req, int) else None
            if rem == 0:
                continue
            st_val = str(r["status"])
            ulv_val = r["unlock_level"]
            is_unlocked = st_val == "discovered" or (
                st_val == "locked_level" and isinstance(ulv_val, int) and ulv_val <= cur_lv
            )
            grouped[iid].append(
                {
                    "schema_id": str(r["schema_id"]),
                    "name_ko": str(r["name_ko"]),
                    "status": st_val,
                    "unlock_level": ulv_val,
                    "unlocked": is_unlocked,
                    "required_qty": rem,
                }
            )
        for iid, entries in grouped.items():
            entries.sort(key=lambda e: (0 if e["unlocked"] else 1, e["unlock_level"] or 999, e["name_ko"]))
            unlocked_list = [e for e in entries if e["unlocked"]]
            active_list = unlocked_list or entries
            total_req = sum(e["required_qty"] for e in active_list if isinstance(e["required_qty"], int))
            parts = []
            for e in entries[:2]:
                q_tag = f" ×{e['required_qty']}" if e["required_qty"] else ""
                lv_tag = f"(Lv.{e['unlock_level']})" if (not e["unlocked"] and e["unlock_level"]) else ""
                parts.append(f"{e['name_ko']}{lv_tag}{q_tag}")
            if len(entries) > 2:
                parts.append(f"외 {len(entries) - 2}종")
            prefix = "외형(스킨)" if unlocked_list else "외형(예정 스킨)"
            out[iid] = {
                "needed": True,
                "future_level_skin": bool(not unlocked_list),
                "required_qty": total_req if total_req > 0 else None,
                "schemas": tuple(e["name_ko"] for e in entries),
                "is_drop_blueprint": False,
                "note": f"{prefix}: {', '.join(parts)}",
            }

    # Also tag unlearned Cosmetic Schema Blueprint drop items in category='Recipes' (129 items!)
    known_skin_names: set[str] = set()
    if has_tbl:
        for (kn_ko, kn_en) in db.execute(
            "SELECT name_ko, name_en FROM HA_CosmeticSchema WHERE status IN ('discovered', 'crafted')"
        ).fetchall():
            if kn_ko:
                known_skin_names.add(re.sub(r"\s+", "", str(kn_ko)).lower())
            if kn_en:
                known_skin_names.add(re.sub(r"\s+", "", str(kn_en)).lower())

    for iid, item in items_map.items():
        if iid in out or item.get("category") != "Recipes":
            continue
        if detect_recipe_item_profession(item.get("en", ""), item.get("ko", "")) is not None:
            continue
        if prefs.get(iid, {}).get("recipe_known"):
            continue
        ko_norm = re.sub(r"\s+", "", str(item.get("ko") or "")).lower()
        en_norm = re.sub(r"\s+", "", str(item.get("en") or "")).lower()
        if (ko_norm and ko_norm in known_skin_names) or (en_norm and en_norm in known_skin_names):
            continue
        out[iid] = {
            "needed": True,
            "future_level_skin": False,
            "required_qty": 1,
            "schemas": (str(item.get("ko") or item.get("en") or iid),),
            "is_drop_blueprint": True,
            "note": "외형(스킨) 도안 · 미등록",
        }
    return out


def list_cosmetic_schemas(
    store,
    *,
    character_key: str | None = None,
    include_all: bool = True,
) -> list[dict[str, Any]]:
    """Return active character's cosmetic schemas (discovered, level-up locked, drop locked, crafted)."""
    ensure_profession_cosmetics_schema(store.db, seed=True)
    prof = store.profiles.active()
    ckey = (character_key or prof.character_key or "all").strip().lower()
    cache = store._rec_cache
    cache.ensure_loaded()

    if include_all:
        rows = store.db.execute(
            """SELECT schema_id, character_key, slot_type, name_ko, name_en,
                      status, unlock_level, source_note, updated_at
               FROM HA_CosmeticSchema
               WHERE character_key = ? OR character_key = 'all'
               ORDER BY CASE status
                   WHEN 'discovered' THEN 0
                   WHEN 'locked_level' THEN 1
                   WHEN 'locked_drop' THEN 2
                   WHEN 'crafted' THEN 3
                   ELSE 4 END,
                   COALESCE(unlock_level, 999), name_ko""",
            (ckey,),
        ).fetchall()
    else:
        rows = store.db.execute(
            """SELECT schema_id, character_key, slot_type, name_ko, name_en,
                      status, unlock_level, source_note, updated_at
               FROM HA_CosmeticSchema
               ORDER BY character_key, name_ko"""
        ).fetchall()

    req_rows = store.db.execute(
        "SELECT schema_id, item_id, required_qty, submitted_qty FROM HA_CosmeticRequirement"
    ).fetchall()
    reqs_by_sid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rr in req_rows:
        iid = str(rr["item_id"])
        item = cache.items.get(iid)
        stock_entry = cache.stock.get(iid, {})
        stash_qty = stock_entry.get("stash")
        bag_qty = stock_entry.get("bag")
        owned_total = (
            (stash_qty or 0) + (bag_qty or 0)
            if (stash_qty is not None or bag_qty is not None)
            else None
        )
        req_qty = rr["required_qty"]
        sub_qty = int(rr["submitted_qty"] or 0)
        rem_need = max(0, int(req_qty) - sub_qty) if isinstance(req_qty, int) else None
        shortage = (
            max(0, rem_need - owned_total)
            if (rem_need is not None and owned_total is not None)
            else rem_need
        )
        reqs_by_sid[str(rr["schema_id"])].append(
            {
                "item_id": iid,
                "name_ko": item["ko"] if item else iid,
                "name_en": item["en"] if item else "",
                "required_qty": req_qty,
                "submitted_qty": sub_qty,
                "stash_qty": stash_qty,
                "bag_qty": bag_qty,
                "owned_total": owned_total,
                "shortage": shortage,
            }
        )

    out: list[dict[str, Any]] = []
    for r in rows:
        sid = str(r["schema_id"])
        ulv = r["unlock_level"]
        lv_rem = max(0, int(ulv) - int(prof.character_level or 1)) if isinstance(ulv, int) else None
        ings = reqs_by_sid.get(sid, [])
        can_craft = bool(
            r["status"] == "discovered"
            and ings
            and all(i["shortage"] == 0 for i in ings if i["required_qty"] is not None)
        )
        out.append(
            {
                "schema_id": sid,
                "character_key": str(r["character_key"]),
                "slot_type": str(r["slot_type"]),
                "name_ko": str(r["name_ko"]),
                "name_en": str(r["name_en"] or ""),
                "status": str(r["status"]),
                "unlock_level": ulv,
                "levels_remaining": lv_rem,
                "source_note": str(r["source_note"] or ""),
                "updated_at": str(r["updated_at"] or ""),
                "ingredients": ings,
                "can_craft_now": can_craft,
            }
        )
    return out


def save_cosmetic_schema(
    store,
    *,
    name_ko: str,
    character_key: str | None = None,
    slot_type: str = "outfit",
    status: str = "discovered",
    unlock_level: int | None = None,
    source_note: str = "",
    name_en: str = "",
    schema_id: str | None = None,
    ingredients: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create or update a cosmetic schema and (when provided) its exact ingredient list."""
    ensure_profession_cosmetics_schema(store.db, seed=True)
    clean_name = " ".join((name_ko or "").split()).strip()
    if not clean_name:
        raise ValueError("외형(스킨) 이름을 입력하세요.")
    prof = store.profiles.active()
    ckey = (character_key or prof.character_key or "all").strip().lower()
    slot = (slot_type or "outfit").strip().lower()
    if slot not in COSMETIC_SLOT_TYPES:
        raise ValueError(f"지원하지 않는 외형 분류입니다: {slot}")
    st = (status or "discovered").strip().lower()
    if st not in COSMETIC_STATUSES:
        raise ValueError(f"지원하지 않는 외형 상태입니다: {st}")
    ulv = int(unlock_level) if (unlock_level is not None and str(unlock_level).strip() != "") else None
    if ulv is not None and ulv < 1:
        raise ValueError("잠금 해제 레벨은 1 이상이어야 합니다.")

    # Reuse existing schema_id if matching by (character_key, name_ko) or high-similarity OCR variant
    sid = (schema_id or "").strip()
    if not sid:
        existing_rows = store.db.execute(
            "SELECT schema_id, name_ko FROM HA_CosmeticSchema WHERE character_key=?",
            (ckey,),
        ).fetchall()
        norm_new = re.sub(r"\s+", "", clean_name)
        matched_row = None
        for er in existing_rows:
            if re.sub(r"\s+", "", str(er["name_ko"])) == norm_new:
                matched_row = er
                break
        if matched_row is None and len(norm_new) >= 3:
            from difflib import SequenceMatcher

            best_r = 0.0
            for er in existing_rows:
                ratio = SequenceMatcher(None, norm_new, re.sub(r"\s+", "", str(er["name_ko"]))).ratio()
                if ratio >= 0.75 and ratio > best_r:
                    best_r = ratio
                    matched_row = er
        if matched_row is not None:
            sid = str(matched_row["schema_id"])
            clean_name = str(matched_row["name_ko"])
        else:
            sid = f"{ckey}:{slot}:{_slugify(clean_name)}"

    with store.db:
        store.db.execute(
            """INSERT INTO HA_CosmeticSchema(
                   schema_id, character_key, slot_type, name_ko, name_en,
                   status, unlock_level, source_note, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(schema_id) DO UPDATE SET
                   character_key=excluded.character_key,
                   slot_type=excluded.slot_type,
                   name_ko=excluded.name_ko,
                   name_en=CASE WHEN excluded.name_en != '' THEN excluded.name_en ELSE HA_CosmeticSchema.name_en END,
                   status=excluded.status,
                   unlock_level=COALESCE(excluded.unlock_level, HA_CosmeticSchema.unlock_level),
                   source_note=CASE WHEN excluded.source_note != '' THEN excluded.source_note ELSE HA_CosmeticSchema.source_note END,
                   updated_at=CURRENT_TIMESTAMP""",
            (sid, ckey, slot, clean_name, (name_en or "").strip(), st, ulv, (source_note or "").strip()),
        )
        if ingredients is not None:
            store.db.execute("DELETE FROM HA_CosmeticRequirement WHERE schema_id=?", (sid,))
            for ing in ingredients:
                iid = str(ing.get("item_id") or "").strip()
                if not iid:
                    continue
                qty = ing.get("required_qty")
                req_qty = int(qty) if (qty is not None and int(qty) >= 1) else None
                sub = max(0, int(ing.get("submitted_qty") or 0))
                store.db.execute(
                    """INSERT OR REPLACE INTO HA_CosmeticRequirement(schema_id, item_id, required_qty, submitted_qty)
                       VALUES (?, ?, ?, ?)""",
                    (sid, iid, req_qty, sub),
                )
    store.invalidate_caches()
    rows = [s for s in list_cosmetic_schemas(store, character_key=ckey, include_all=True) if s["schema_id"] == sid]
    return rows[0] if rows else {"schema_id": sid, "name_ko": clean_name, "status": st}


def set_cosmetic_status(store, schema_id: str, status: str) -> dict[str, Any]:
    """Update status ('discovered' | 'crafted' | 'locked_level' | 'locked_drop' | 'excluded') of a schema."""
    ensure_profession_cosmetics_schema(store.db, seed=True)
    st = (status or "").strip().lower()
    if st not in COSMETIC_STATUSES:
        raise ValueError(f"지원하지 않는 외형 상태입니다: {st}")
    with store.db:
        cur = store.db.execute(
            "UPDATE HA_CosmeticSchema SET status=?, updated_at=CURRENT_TIMESTAMP WHERE schema_id=?",
            (st, (schema_id or "").strip()),
        )
        if not cur.rowcount:
            raise ValueError(f"외형 스킨을 찾을 수 없습니다: {schema_id}")
    store.invalidate_caches()
    rows = [s for s in list_cosmetic_schemas(store, include_all=False) if s["schema_id"] == schema_id]
    return rows[0] if rows else {"schema_id": schema_id, "status": st}


def delete_cosmetic_schema(store, schema_id: str) -> bool:
    ensure_profession_cosmetics_schema(store.db, seed=True)
    sid = (schema_id or "").strip()
    with store.db:
        store.db.execute("DELETE FROM HA_CosmeticRequirement WHERE schema_id=?", (sid,))
        cur = store.db.execute("DELETE FROM HA_CosmeticSchema WHERE schema_id=?", (sid,))
    store.invalidate_caches()
    return bool(cur.rowcount)


def upsert_crafting_recipe(
    store,
    *,
    profession: str,
    name_ko: str,
    ingredients: list[dict[str, Any]],
    rank_tier: str = "apprentice",
    min_skill_level: int = 1,
    output_item_id: str = "",
    name_en: str = "",
    learned: bool = True,
    source: str = "ocr_scan",
    recipe_key: str | None = None,
) -> str:
    """Save a Château crafting/refining recipe & its required materials into SQLite."""
    ensure_profession_cosmetics_schema(store.db, seed=True)
    pkey = canonical_profession_key(profession)
    clean_name = " ".join((name_ko or "").split()).strip()
    if not clean_name:
        raise ValueError("제작품 이름이 필요합니다.")
    rtier = (rank_tier or "apprentice").strip().lower()
    if rtier not in RANK_KEY_TO_TIER:
        rtier = RANK_KO_TO_KEY.get(rank_tier, "apprentice")
    rkey = (recipe_key or "").strip() or f"{pkey}:{_slugify(output_item_id or clean_name)}"
    with store.db:
        store.db.execute(
            """INSERT INTO HA_CraftingRecipe(
                   recipe_key, profession, rank_tier, min_skill_level,
                   output_item_id, name_ko, name_en, learned, source, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(recipe_key) DO UPDATE SET
                   profession=excluded.profession,
                   rank_tier=excluded.rank_tier,
                   min_skill_level=excluded.min_skill_level,
                   output_item_id=CASE WHEN excluded.output_item_id != '' THEN excluded.output_item_id ELSE HA_CraftingRecipe.output_item_id END,
                   name_ko=excluded.name_ko,
                   name_en=CASE WHEN excluded.name_en != '' THEN excluded.name_en ELSE HA_CraftingRecipe.name_en END,
                   learned=MAX(HA_CraftingRecipe.learned, excluded.learned),
                   source=excluded.source,
                   updated_at=CURRENT_TIMESTAMP""",
            (
                rkey,
                pkey,
                rtier,
                max(1, int(min_skill_level or 1)),
                (output_item_id or "").strip(),
                clean_name,
                (name_en or "").strip(),
                1 if learned else 0,
                source,
            ),
        )
        if ingredients:
            store.db.execute("DELETE FROM HA_CraftingRequirement WHERE recipe_key=?", (rkey,))
            for ing in ingredients:
                iid = str(ing.get("item_id") or "").strip()
                if not iid:
                    continue
                qty = ing.get("required_qty")
                req_qty = int(qty) if (qty is not None and int(qty) >= 1) else None
                store.db.execute(
                    """INSERT OR REPLACE INTO HA_CraftingRequirement(recipe_key, item_id, required_qty)
                       VALUES (?, ?, ?)""",
                    (rkey, iid, req_qty),
                )
    store.invalidate_caches()
    return rkey


def get_profession_materials_roadmap(store) -> dict[str, Any]:
    """Return active profile's equipped professions with current-tier & next-tier recipes/materials."""
    ensure_profession_cosmetics_schema(store.db, seed=True)
    cache = store._rec_cache
    cache.ensure_loaded()
    prof = store.profiles.active()
    data = load_profession_cosmetics_data()
    profs_meta = data.get("professions", {})

    active_levels = dict(getattr(cache, "active_profession_levels", {}) or {})
    if not active_levels:
        for pk in (prof.primary_profession, prof.secondary_profession):
            ck = canonical_profession_key(pk) if pk else ""
            if ck:
                active_levels[ck] = 1

    def _hydrate_item(iid: str, required_qty: int | None = None) -> dict[str, Any]:
        it = cache.items.get(iid)
        st = cache.stock.get(iid, {})
        stash_q = st.get("stash")
        bag_q = st.get("bag")
        owned = (stash_q or 0) + (bag_q or 0) if (stash_q is not None or bag_q is not None) else None
        return {
            "item_id": iid,
            "name_ko": it["ko"] if it else iid,
            "name_en": it["en"] if it else "",
            "rarity": it["rarity"] if it else "",
            "required_qty": required_qty,
            "stash_qty": stash_q,
            "bag_qty": bag_q,
            "owned_total": owned,
        }

    prof_cards: list[dict[str, Any]] = []
    for pkey, lv in sorted(active_levels.items()):
        cur_t, cur_rk, cur_rko, next_lv, next_rko = skill_level_to_tier(lv)
        pmeta = profs_meta.get(pkey, {})
        tiers_dict = pmeta.get("tiers", {}) if isinstance(pmeta, dict) else {}

        # Load exact SQLite recipes for this profession
        rec_rows = store.db.execute(
            """SELECT recipe_key, rank_tier, min_skill_level, output_item_id, name_ko, learned, source
               FROM HA_CraftingRecipe WHERE profession=?
               ORDER BY min_skill_level ASC, name_ko ASC""",
            (pkey,),
        ).fetchall()
        req_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
        if rec_rows:
            rkeys = [str(r["recipe_key"]) for r in rec_rows]
            ph = ",".join("?" for _ in rkeys)
            for qr in store.db.execute(
                f"SELECT recipe_key, item_id, required_qty FROM HA_CraftingRequirement WHERE recipe_key IN ({ph})",
                tuple(rkeys),
            ).fetchall():
                req_map[str(qr["recipe_key"])].append(_hydrate_item(str(qr["item_id"]), qr["required_qty"]))

        current_recipes: list[dict[str, Any]] = []
        next_recipes: list[dict[str, Any]] = []
        for r in rec_rows:
            rt = RANK_KEY_TO_TIER.get(str(r["rank_tier"]), 1)
            obj = {
                "recipe_key": str(r["recipe_key"]),
                "name_ko": str(r["name_ko"]),
                "rank_tier": str(r["rank_tier"]),
                "min_skill_level": int(r["min_skill_level"]),
                "output_item_id": str(r["output_item_id"] or ""),
                "learned": bool(r["learned"]),
                "source": str(r["source"] or ""),
                "ingredients": req_map.get(str(r["recipe_key"]), []),
            }
            if rt <= cur_t or int(r["min_skill_level"]) <= lv + 10:
                current_recipes.append(obj)
            elif rt == cur_t + 1:
                next_recipes.append(obj)

        cur_tier_info = tiers_dict.get(str(cur_t), {})
        next_tier_info = tiers_dict.get(str(cur_t + 1), {}) if cur_t < 5 else {}
        current_materials = [_hydrate_item(iid) for iid in cur_tier_info.get("materials", []) if iid in cache.items]
        next_materials = [_hydrate_item(iid) for iid in next_tier_info.get("materials", []) if iid in cache.items]

        # Catalog unlearned Recipes items for this profession
        unlearned_scrolls = []
        for iid, item in cache.items.items():
            if item.get("category") != "Recipes":
                continue
            if detect_recipe_item_profession(item.get("en", ""), item.get("ko", "")) == pkey:
                known = bool(cache.prefs.get(iid, {}).get("recipe_known"))
                if not known:
                    st = cache.stock.get(iid, {})
                    if st.get("stash", 0) > 0 or st.get("bag", 0) > 0:
                        unlearned_scrolls.append(_hydrate_item(iid))

        prof_cards.append(
            {
                "profession": pkey,
                "name_ko": PROF_DISPLAY_KO.get(pkey, pkey),
                "short_ko": PROF_SHORT_KO.get(pkey, pkey),
                "role": pmeta.get("role", ""),
                "summary": pmeta.get("summary", ""),
                "level": lv,
                "tier": cur_t,
                "rank_key": cur_rk,
                "rank_ko": cur_rko,
                "next_min_level": next_lv,
                "next_rank_ko": next_rko,
                "levels_to_next_tier": max(0, next_lv - lv) if next_lv else 0,
                "current_tier_note": cur_tier_info.get("note", ""),
                "next_tier_note": next_tier_info.get("note", ""),
                "current_recipes": current_recipes,
                "next_recipes": next_recipes,
                "current_materials": current_materials,
                "next_materials": next_materials,
                "owned_unlearned_recipes": unlearned_scrolls,
            }
        )

    return {
        "profile_id": prof.profile_id,
        "profile_tag": prof.display_tag,
        "character_key": prof.character_key,
        "level": prof.character_level,
        "professions": prof_cards,
        "tip": "샤토 제작/정제 창에서 [ 키를 누르면 새 레시피와 필요 재료가 자동으로 저장됩니다.",
    }
