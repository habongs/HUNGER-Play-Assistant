"""Safe, Non-Destructive MetaForge -> Local Play Assistant DB Refresher (`v3.3.0`).

Synchronizes latest MetaForge reference intelligence (Items, Base Prices, Max Stack,
Rarity, Quest Tags, Non-Combat Container Drop Probabilities) from the isolated local
`metaforge_intel.sqlite3` cache into the user's local `hunger.sqlite3` database.

Strict Safety Guarantees (`AGENTS.md` Rule #2, #3, #4):
  - **NEVER resets, deletes, or overwrites ANY personal table**:
      `HA_UserProfile`, `HA_StashInventory`, `HA_ProfilePreference`,
      `HA_UserQuestProgress`, `HA_UserObjectiveProgress`, `HA_QuestChangeLog`,
      `HA_UserSkill`, `HA_UserBuild`, `HA_MapBookmark`, `HA_InventoryChange`,
      `HA_raids`, `HA_professions`, `HA_recipe_jobs`, `HA_CosmeticSchema`,
      `HA_CosmeticRequirement`, `HA_CustomItem`, `HA_AiActionLog`,
      `stock`, `preferences`, `quest_state`.
  - **Preserves existing canonical `item_id`s, `loc_keys`, and Korean patch translations (`ko`)**
    when matching existing items by normalized English name (`locres.norm`).
  - **Reapplies `HA_CustomItem`** at the end so user-created items/aliases always take precedence.
  - **Non-combat drop sources only**: syncs container drop probabilities (`source_kind='container'`)
    into `loot_sources` with explicit MetaForge attribution and expedition map container density.

Attribution: Data source: MetaForge (https://metaforge.app/hunger)
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
import re
from typing import Any

from core.ai_commander import reapply_custom_items
from core.metaforge_collector import (
    METAFORGE_ATTRIBUTION_TEXT,
    METAFORGE_ATTRIBUTION_URL,
    MetaForgeStore,
)
from locres import norm
from recommendation import parse_quest_tag, sync_catalog_objectives

METAFORGE_LOOT_SOURCE_LABEL = "MetaForge (metaforge.app/hunger)"

_TAB_TO_LOCAL_CATEGORY: dict[str, str] = {
    "bags": "Bags",
    "armour": "Armor",
    "medicine": "Medical",
    "food-and-drink": "Consumables",
    "tools": "Tools",
    "keys": "Keys",
    "maps-and-notes": "Maps",
    "materials": "Materials",
    "quest-items": "Quest",
    "valuables": "Valuables",
    "weapons": "Weapons",
    "ammunition": "Ammunition",
}

_RARITY_TITLE: dict[str, str] = {
    "common": "Common",
    "uncommon": "Uncommon",
    "rare": "Rare",
    "epic": "Epic",
    "legendary": "Legendary",
    "unique": "Unique",
}

_GIVER_KO_SHORT: dict[str, str] = {
    "eloise": "엘루아즈",
    "louis": "루이",
    "piro": "피로",
    "reynauld": "레이노",
    "mrsweet": "스위트 씨",
}

_KIND_TO_CADENCE: dict[str, str] = {
    "story": "메인",
    "daily": "일간",
    "weekly": "주간",
    "monthly": "월간",
}

_MAP_KO_SHORT: dict[str, str] = {
    "sarlat-farm": "사를라 농장",
    "jacques-bridge": "자크 다리",
    "sombre-forest": "어두운 숲",
}

_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9]+")


def _compute_value_tier(price: int | None, stack: int) -> str:
    if price is None or price <= 0:
        return "D"
    slot_val = int(price) * max(1, int(stack or 1))
    if slot_val >= 5000:
        return "S"
    if slot_val >= 2000:
        return "A"
    if slot_val >= 800:
        return "B"
    if slot_val >= 300:
        return "C"
    return "D"


def _canonical_mf_item_id(slug: str) -> str:
    cleaned = _SLUG_CLEAN_RE.sub("_", (slug or "").strip().lower()).strip("_")
    return f"MF_{cleaned}" if cleaned else "MF_unknown"


def _build_container_map_density(mf_store: MetaForgeStore) -> dict[str, str]:
    """Map normalized container name -> concise Korean map density string from `HA_MF_MapPin`."""
    per_container: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in mf_store.db.execute(
        """
        SELECT map_slug, sub_name, name, COUNT(*) AS cnt
        FROM HA_MF_MapPin
        WHERE category_key='hg-loot' AND is_combat=0
        GROUP BY map_slug, sub_name, name
        """
    ).fetchall():
        mslug = str(r["map_slug"])
        cnt = int(r["cnt"])
        for label in {str(r["sub_name"] or "").strip(), str(r["name"] or "").strip()}:
            key = norm(label)
            if key:
                per_container[key][mslug] = max(per_container[key][mslug], cnt)

    out: dict[str, str] = {}
    for key, mcounts in per_container.items():
        ranked = sorted(mcounts.items(), key=lambda kv: (-kv[1], kv[0]))
        parts = [f"{_MAP_KO_SHORT.get(ms, ms)}({c})" for ms, c in ranked if c > 0]
        if parts:
            out[key] = " · ".join(parts)
    return out


def _build_quest_tag_by_gid(mf_store: MetaForgeStore, app_store) -> dict[str, str]:
    """Resolve MetaForge quest GID -> local canonical quest_id (avoiding duplicate EN/KO quest tags)."""
    chain_by_en: dict[str, str] = {}
    try:
        for r in app_store.db.execute("SELECT quest_id, title_en FROM HA_QuestChain").fetchall():
            k = norm(str(r["title_en"] or ""))
            if k:
                chain_by_en[k] = str(r["quest_id"])
    except Exception:
        pass

    qid_by_gid: dict[str, str] = {}
    for r in mf_store.db.execute("SELECT gid, name_en, giver, kind FROM HA_MF_Quest").fetchall():
        gid = str(r["gid"])
        en = str(r["name_en"] or "").strip()
        en_norm = norm(en)
        if en_norm and en_norm in chain_by_en:
            qid_by_gid[gid] = chain_by_en[en_norm]
            continue
        cadence = _KIND_TO_CADENCE.get(str(r["kind"] or "").lower(), "메인")
        giver_ko = _GIVER_KO_SHORT.get(str(r["giver"] or "").lower(), str(r["giver"] or ""))
        if giver_ko:
            qid_by_gid[gid] = f"[{cadence}] {giver_ko} · {en}"
        else:
            qid_by_gid[gid] = f"[{cadence}] {en}"
    return qid_by_gid


def sync_metaforge_to_local_assistant_db(
    mf_store: MetaForgeStore,
    app_store,
    *,
    update_prices: bool = True,
    add_missing_items: bool = True,
    sync_quest_tags: bool = True,
    sync_loot_sources: bool = True,
) -> dict[str, Any]:
    """Safely refresh non-personal master reference data in `app_store` from `mf_store`.

    Never touches any personal progress, stash inventory, bookmarks, preferences, or custom items.
    """
    mf_items = list(
        mf_store.db.execute(
            "SELECT slug, name_en, name_ko, tab, sub, rarity, value, max_stack FROM HA_MF_Item ORDER BY slug"
        ).fetchall()
    )
    if not mf_items:
        return {
            "ok": False,
            "items_matched": 0,
            "items_updated": 0,
            "items_added": 0,
            "quest_tags_added": 0,
            "loot_sources_synced": 0,
            "objectives_synced": 0,
            "message": "MetaForge 캐시 DB에 수집된 아이템이 없습니다. 먼저 저부하 수집을 실행하세요.",
        }

    sync_row = mf_store.db.execute(
        "SELECT latest_release_date FROM HA_MF_SyncRun WHERE status='ok' ORDER BY run_id DESC LIMIT 1"
    ).fetchone()
    release_date = (
        str(sync_row["latest_release_date"])
        if sync_row and sync_row["latest_release_date"]
        else datetime.now(timezone.utc).strftime("%Y-%m-%d")
    )

    # 1. Index existing local items by normalized English name (preserving canonical item_id & Korean ko!)
    existing_by_norm_en: dict[str, dict[str, Any]] = {}
    existing_ids: set[str] = set()
    for row in app_store.db.execute(
        "SELECT id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active FROM items"
    ).fetchall():
        iid = str(row["id"])
        existing_ids.add(iid)
        rec = dict(row)
        en_key = norm(str(row["en"] or ""))
        if en_key:
            # Prefer active items & non-MF canonical IDs when multiple rows share an English name
            prev = existing_by_norm_en.get(en_key)
            if prev is None or (int(row["active"]) > int(prev["active"])) or (
                prev["id"].startswith("MF_") and not iid.startswith("MF_")
            ):
                existing_by_norm_en[en_key] = rec

    # 2. Index MetaForge needed quest requirements per item_slug
    qid_by_gid = _build_quest_tag_by_gid(mf_store, app_store)
    mf_quests_by_item: dict[str, list[tuple[str, int | None]]] = defaultdict(list)
    if sync_quest_tags:
        for r in mf_store.db.execute(
            "SELECT item_slug, quest_gid, qty FROM HA_MF_QuestNeededItem ORDER BY item_slug, quest_gid"
        ).fetchall():
            qid = qid_by_gid.get(str(r["quest_gid"]))
            if qid:
                qty = int(r["qty"]) if r["qty"] is not None else None
                mf_quests_by_item[str(r["item_slug"])].append((qid, qty))

    items_matched = 0
    items_updated = 0
    items_added = 0
    quest_tags_added = 0
    loot_sources_synced = 0
    slug_to_local_id: dict[str, str] = {}

    with app_store.db:
        for m in mf_items:
            slug = str(m["slug"])
            en = str(m["name_en"] or "").strip()
            if not en:
                continue
            en_key = norm(en)
            mf_price = int(m["value"]) if m["value"] is not None and int(m["value"]) >= 0 else None
            mf_stack = max(1, int(m["max_stack"] or 1))
            mf_cat = _TAB_TO_LOCAL_CATEGORY.get(str(m["tab"] or "").lower(), "Materials")
            mf_rarity = _RARITY_TITLE.get(str(m["rarity"] or "").lower(), str(m["rarity"] or "").title())

            existing = existing_by_norm_en.get(en_key)
            if existing is not None:
                items_matched += 1
                iid = str(existing["id"])
                slug_to_local_id[slug] = iid

                new_price = existing["price"]
                new_stack = int(existing["stack"] or 1)
                new_rarity = str(existing["rarity"] or "")
                new_cat = str(existing["category"] or "") or mf_cat
                changed = False

                if update_prices and mf_price is not None and mf_price > 0 and new_price != mf_price:
                    new_price = mf_price
                    changed = True
                if mf_stack > 1 and new_stack != mf_stack:
                    new_stack = mf_stack
                    changed = True
                if mf_rarity and not new_rarity:
                    new_rarity = mf_rarity
                    changed = True

                # Merge missing quest tags without duplicating already-tracked quest_ids
                cur_tags: list[str] = json.loads(existing["quests"] or "[]")
                cur_qids: set[str] = set()
                for t in cur_tags:
                    parsed = parse_quest_tag(t)
                    if parsed:
                        cur_qids.add(parsed[0])
                if sync_quest_tags and slug in mf_quests_by_item:
                    for qid, qty in mf_quests_by_item[slug]:
                        if qid not in cur_qids:
                            tag = f"{qid} × {qty}" if qty is not None and qty > 0 else qid
                            cur_tags.append(tag)
                            cur_qids.add(qid)
                            quest_tags_added += 1
                            changed = True

                if changed or not int(existing["active"]):
                    new_tier = str(existing["tier"] or "") or _compute_value_tier(new_price, new_stack)
                    app_store.db.execute(
                        """
                        UPDATE items
                        SET category=?, rarity=?, price=?, stack=?, tier=?, quests=?, active=1
                        WHERE id=?
                        """,
                        (
                            new_cat,
                            new_rarity,
                            new_price,
                            new_stack,
                            new_tier,
                            json.dumps(cur_tags, ensure_ascii=False),
                            iid,
                        ),
                    )
                    app_store.alias(iid, en)
                    items_updated += 1
            elif add_missing_items:
                iid = _canonical_mf_item_id(slug)
                if iid in existing_ids:
                    # Safety guard against rare slug collision
                    suffix = 2
                    while f"{iid}_{suffix}" in existing_ids:
                        suffix += 1
                    iid = f"{iid}_{suffix}"
                existing_ids.add(iid)
                slug_to_local_id[slug] = iid

                ko_name = str(m["name_ko"] or "").strip() or en
                tier = _compute_value_tier(mf_price, mf_stack)
                tags: list[str] = []
                if sync_quest_tags and slug in mf_quests_by_item:
                    seen_q: set[str] = set()
                    for qid, qty in mf_quests_by_item[slug]:
                        if qid not in seen_q:
                            tags.append(f"{qid} × {qty}" if qty is not None and qty > 0 else qid)
                            seen_q.add(qid)
                            quest_tags_added += 1
                app_store.db.execute(
                    """
                    INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (
                        iid,
                        en,
                        ko_name,
                        ko_name,
                        mf_cat,
                        mf_rarity,
                        mf_price,
                        mf_stack,
                        tier,
                        json.dumps(tags, ensure_ascii=False),
                    ),
                )
                app_store.alias(iid, en)
                if ko_name != en:
                    app_store.alias(iid, ko_name)
                items_added += 1

        # 3. Sync non-combat container drop probabilities (`loot_sources`) with map density hints
        if sync_loot_sources:
            density_map = _build_container_map_density(mf_store)
            for r in mf_store.db.execute(
                """
                SELECT item_slug, source_name, source_kind, per_opening_prob
                FROM HA_MF_DropSource
                WHERE source_kind='container'
                ORDER BY item_slug
                """
            ).fetchall():
                islug = str(r["item_slug"])
                local_iid = slug_to_local_id.get(islug)
                if not local_iid:
                    continue
                cname = str(r["source_name"] or "").strip()
                if not cname:
                    continue
                prob = r["per_opening_prob"]
                clean_prob = float(prob) if isinstance(prob, (int, float)) and 0.0 <= float(prob) <= 1.0 else None
                location = density_map.get(norm(cname), "전 지역 컨테이너")
                # Remove stale MetaForge row for same (item_id, container) if location text updated
                app_store.db.execute(
                    """
                    DELETE FROM loot_sources
                    WHERE item_id=? AND container=? AND source=? AND location<>?
                    """,
                    (local_iid, cname, METAFORGE_LOOT_SOURCE_LABEL, location),
                )
                app_store.db.execute(
                    """
                    INSERT OR REPLACE INTO loot_sources(item_id, location, container, probability, source, version)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        local_iid,
                        location,
                        cname,
                        clean_prob,
                        METAFORGE_LOOT_SOURCE_LABEL,
                        f"MetaForge {release_date}",
                    ),
                )
                loot_sources_synced += 1

        # 4. Always reapply user's custom items (`HA_CustomItem`) so personal additions win
        reapply_custom_items(app_store)

        # 5. Idempotently sync catalog quest objectives (`HA_QuestObjective`) without touching user progress
        objectives_synced = int(sync_catalog_objectives(app_store) or 0)

        now_iso = datetime.now(timezone.utc).isoformat()
        app_store.set("metaforge_last_db_sync_at", now_iso)
        app_store.set("metaforge_last_release_date", release_date)
        detail = (
            f"matched={items_matched}, updated={items_updated}, added={items_added}, "
            f"qtags={quest_tags_added}, loot_sources={loot_sources_synced}, release={release_date}"
        )
        app_store.db.execute(
            "INSERT INTO history(kind, detail) VALUES(?, ?)",
            ("metaforge_sync", detail),
        )

    app_store.invalidate_caches()
    return {
        "ok": True,
        "release_date": release_date,
        "items_matched": items_matched,
        "items_updated": items_updated,
        "items_added": items_added,
        "quest_tags_added": quest_tags_added,
        "loot_sources_synced": loot_sources_synced,
        "objectives_synced": objectives_synced,
        "attribution": {
            "name": "MetaForge",
            "url": METAFORGE_ATTRIBUTION_URL,
            "text": METAFORGE_ATTRIBUTION_TEXT,
        },
        "message": (
            f"로컬 DB 최신화 완료 (매칭 {items_matched}종 · 갱신 {items_updated}종 · 신규 {items_added}종 · "
            f"컨테이너 드롭률 {loot_sources_synced}종 · 개인화 데이터 100% 보존)"
        ),
    }
