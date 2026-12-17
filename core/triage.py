"""Game-agnostic Post-Raid Triage (귀환 정산) engine.

Turns the chaotic 30-second post-extraction bag screen into 4 crystal-clear buckets:
  1. turn_in_ready : bag + stash now satisfies an active quest -> turn in immediately!
  2. keep_store    : active quest deficit, future main quest, locked, personal target,
                     unregistered recipe, key/map, or protected profession material.
  3. safe_sell     : confirmed safe-to-sell items sorted by estimated payout + best trader.
  4. verify_needed : active quest items with uncertain qty/stock/OCR conflict (never auto-sell).

Also provides an atomic 1-click ``deposit_bag_to_stash()`` transaction that moves
selected bag items into stash while writing full ``HA_InventoryChange`` undo records.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import uuid
from typing import Any

from core.currency import format_currency
from core.game_spec import GameSpec, get_active_game_spec
from recommendation import DEFAULT_PRICE, evaluate_item

_PROTECTED_CATEGORIES = frozenset({"Keys", "Maps"})


@dataclass(frozen=True)
class TriageItem:
    item_id: str
    name_ko: str
    name_en: str
    category: str
    bucket: str                 # 'turn_in_ready' | 'keep_store' | 'safe_sell' | 'verify_needed'
    bag_qty: int
    stash_qty: int | None
    unit_price: int | None
    est_value: int
    est_value_formatted: str
    best_trader: str
    badge: str
    color: str
    reason: str
    quest_names: tuple[str, ...] = ()


def build_post_raid_triage(
    store,
    *,
    spec: GameSpec | None = None,
    high_price: int | None = None,
) -> dict[str, Any]:
    """Classify all items currently in the active profile's bag (qty > 0) into 4 action buckets."""
    active = spec or get_active_game_spec()
    hp = int(high_price) if high_price is not None else active.recommendation.default_high_price
    pid = store.active_profile_id
    protect_prof = str(store.get("overlay.protect_prof_mats.v1", "0")).strip().lower() in ("1", "true", "yes", "on")

    bag_rows = store.db.execute(
        """SELECT s.item_id, s.owned_qty AS bag_qty, i.ko, i.en, i.category, i.price, i.stack
           FROM HA_StashInventory s
           JOIN items i ON i.id = s.item_id AND i.active = 1
           WHERE s.profile_id = ? AND s.location = 'bag' AND s.owned_qty > 0
           ORDER BY i.ko ASC""",
        (pid,),
    ).fetchall()

    # Legacy fallback if raw `stock` table has bag rows for legacy profile
    if not bag_rows and store.profiles.active().is_legacy:
        bag_rows = store.db.execute(
            """SELECT st.id AS item_id, st.qty AS bag_qty, i.ko, i.en, i.category, i.price, i.stack
               FROM stock st
               JOIN items i ON i.id = st.id AND i.active = 1
               WHERE st.place = 'bag' AND st.qty > 0
               ORDER BY i.ko ASC"""
        ).fetchall()

    buckets: dict[str, list[TriageItem]] = {
        "turn_in_ready": [],
        "keep_store": [],
        "safe_sell": [],
        "verify_needed": [],
    }
    total_sell_value = 0
    total_bag_units = 0

    for row in bag_rows:
        item_id = str(row["item_id"])
        bag_qty = int(row["bag_qty"])
        total_bag_units += bag_qty
        category = str(row["category"] or "")
        dec = evaluate_item(store, item_id, hp)
        pref = store.pref(item_id)
        recipe_known = bool(pref["recipe_known"]) if pref is not None else False
        locked = bool(pref["locked"]) if pref is not None else False

        eff_price = getattr(dec, "effective_unit_price", None)
        if eff_price is None:
            eff_price = row["price"]
        est_val = int(eff_price * bag_qty) if eff_price is not None else 0
        best_trader = str(getattr(dec, "best_trader", "") or "")

        # Determine action bucket strictly prioritizing quest / safety over sell value.
        if dec.quest_uncertain or dec.kind == "quest":
            bucket = "verify_needed"
            reason = dec.advice_detail or "퀘스트 수량·충돌 확인 필요 (임의 판매 금지)"
        elif dec.has_active_quest and (
            dec.kind == "quest_ready"
            or (
                dec.required_total is not None
                and dec.extracted_qty is not None
                and dec.extracted_qty >= dec.required_total
            )
        ):
            bucket = "turn_in_ready"
            reason = f"반출 후 즉시 제출 가능 ({', '.join(dec.quest_names) or dec.quest_reason})"
        elif dec.kind == "essential" or locked:
            bucket = "keep_store"
            reason = dec.advice_detail or dec.badge
        elif getattr(dec, "future_quests", ()):
            bucket = "keep_store"
            reason = f"미래 메인 퀘스트 대비 ({', '.join(dec.future_quests[:2])})"
        elif category in _PROTECTED_CATEGORIES:
            bucket = "keep_store"
            reason = f"{category} 보호 품목 (창고 보관 권장)"
        elif category == "Recipes" and not recipe_known:
            bucket = "keep_store"
            reason = "미등록 제작법 — 샤토에서 등록 우선 확인"
        elif protect_prof and getattr(dec, "profession_material", False):
            bucket = "keep_store"
            reason = str(getattr(dec, "profession_note", "") or "선택 직업 제작 재료 보호")
        else:
            bucket = "safe_sell"
            trader_hint = f" · 최고가 상인: {best_trader}" if best_trader else ""
            reason = f"퀘스트/보호 미해당 안전 판매품{trader_hint}"
            total_sell_value += est_val

        buckets[bucket].append(
            TriageItem(
                item_id=item_id,
                name_ko=str(row["ko"] or row["en"]),
                name_en=str(row["en"]),
                category=category,
                bucket=bucket,
                bag_qty=bag_qty,
                stash_qty=dec.stash_qty,
                unit_price=int(eff_price) if eff_price is not None else None,
                est_value=est_val,
                est_value_formatted=format_currency(est_val, active.currency),
                best_trader=best_trader,
                badge=dec.badge,
                color=dec.color,
                reason=reason,
                quest_names=tuple(dec.quest_names),
            )
        )

    buckets["safe_sell"].sort(key=lambda x: (-x.est_value, x.name_ko))

    return {
        "profile_id": pid,
        "bag_item_types": len(bag_rows),
        "bag_total_units": total_bag_units,
        "safe_sell_total_value": total_sell_value,
        "safe_sell_total_formatted": format_currency(total_sell_value, active.currency),
        "counts": {k: len(v) for k, v in buckets.items()},
        "buckets": {k: [asdict(item) for item in v] for k, v in buckets.items()},
    }


def deposit_bag_to_stash(
    store,
    *,
    item_ids: list[str] | None = None,
    only_keep_buckets: bool = False,
    spec: GameSpec | None = None,
) -> dict[str, Any]:
    """Atomically move bag quantities into stash for the active profile with undo history."""
    triage = build_post_raid_triage(store, spec=spec)
    if item_ids is not None:
        target_ids = {str(i) for i in item_ids if i}
    elif only_keep_buckets:
        target_ids = {
            item["item_id"]
            for b in ("turn_in_ready", "keep_store")
            for item in triage["buckets"][b]
        }
    else:
        target_ids = {
            item["item_id"]
            for items in triage["buckets"].values()
            for item in items
        }

    if not target_ids:
        return {"ok": True, "moved_types": 0, "moved_units": 0, "batch_id": None}

    pid = store.active_profile_id
    is_legacy = store.profiles.active().is_legacy
    batch_id = f"triage_{uuid.uuid4().hex[:12]}"
    moved_types = 0
    moved_units = 0

    with store.db:
        for item_id in sorted(target_ids):
            bag_qty = store.count(item_id, "bag")
            if bag_qty is None or bag_qty <= 0:
                continue
            old_stash = store.count(item_id, "stash")
            new_stash = (old_stash or 0) + bag_qty

            # Update stash (+bag_qty) and set bag to 0
            store.db.execute(
                """INSERT INTO HA_StashInventory(
                    profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
                ) VALUES(?, ?, 'stash', ?, 0, 'triage_deposit', CURRENT_TIMESTAMP)
                ON CONFLICT(profile_id, item_id, location) DO UPDATE SET
                    owned_qty=excluded.owned_qty, source='triage_deposit', updated_at=CURRENT_TIMESTAMP""",
                (pid, item_id, new_stash),
            )
            store.db.execute(
                """INSERT INTO HA_StashInventory(
                    profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
                ) VALUES(?, ?, 'bag', 0, 0, 'triage_deposit', CURRENT_TIMESTAMP)
                ON CONFLICT(profile_id, item_id, location) DO UPDATE SET
                    owned_qty=0, source='triage_deposit', updated_at=CURRENT_TIMESTAMP""",
                (pid, item_id),
            )
            if is_legacy:
                store.db.execute("INSERT OR REPLACE INTO stock(id,place,qty) VALUES(?,?,?)", (item_id, "stash", new_stash))
                store.db.execute("INSERT OR REPLACE INTO stock(id,place,qty) VALUES(?,?,?)", (item_id, "bag", 0))

            # Record undo entries in HA_InventoryChange if table exists
            has_hist = store.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_InventoryChange'"
            ).fetchone()
            if has_hist:
                from datetime import datetime, timezone
                now_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                store.db.execute(
                    """INSERT OR REPLACE INTO HA_InventoryChange(
                        batch, profile_id, place, item_id, before_qty, before_seen, after_qty, seen, source, automatic, undone
                    ) VALUES(?, ?, 'stash', ?, ?, NULL, ?, ?, 'text', 0, 0)""",
                    (f"{batch_id}_stash", pid, item_id, old_stash, new_stash, now_ts),
                )
                store.db.execute(
                    """INSERT OR REPLACE INTO HA_InventoryChange(
                        batch, profile_id, place, item_id, before_qty, before_seen, after_qty, seen, source, automatic, undone
                    ) VALUES(?, ?, 'bag', ?, ?, NULL, 0, ?, 'text', 0, 0)""",
                    (f"{batch_id}_bag", pid, item_id, bag_qty, now_ts),
                )

            moved_types += 1
            moved_units += bag_qty

    store.invalidate_caches()
    return {
        "ok": True,
        "moved_types": moved_types,
        "moved_units": moved_units,
        "batch_id": batch_id if moved_types else None,
    }
