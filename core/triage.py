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
import json
import uuid
from typing import Any

from core.currency import format_currency
from core.game_spec import GameSpec, get_active_game_spec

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
    safe_pocket_qty: int = 0
    reserved_qty: int = 0
    protected_in_bag: int = 0
    sellable_in_bag: int = 0
    shortage_if_extracted: int | None = None
    shortage_if_died: int | None = None


def build_post_raid_triage(
    store,
    *,
    spec: GameSpec | None = None,
    high_price: int | None = None,
) -> dict[str, Any]:
    """Classify all items currently in the active profile's bag (qty > 0) into 4 action buckets."""
    import hashlib
    from recommendation import evaluate_disposal_plan

    active = spec or get_active_game_spec()
    hp = int(high_price) if high_price is not None else active.recommendation.default_high_price
    pid = store.active_profile_id

    bag_rows = store.db.execute(
        """SELECT s.item_id, s.owned_qty AS bag_qty, s.updated_at, i.ko, i.en, i.category, i.price, i.stack
           FROM HA_StashInventory s
           JOIN items i ON i.id = s.item_id AND i.active = 1
           WHERE s.profile_id = ? AND s.location = 'bag' AND s.owned_qty > 0
           ORDER BY i.ko ASC""",
        (pid,),
    ).fetchall()

    # Legacy fallback if raw `stock` table has bag rows for legacy profile
    if not bag_rows and store.profiles.active().is_legacy:
        bag_rows = store.db.execute(
            """SELECT st.id AS item_id, st.qty AS bag_qty, st.seen AS updated_at, i.ko, i.en, i.category, i.price, i.stack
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
    sig_parts: list[str] = [f"p{pid}"]

    safe_map = store.safe_pocket_map(pid) if hasattr(store, "safe_pocket_map") else {}
    pos_safe_map = {str(k): int(v) for k, v in safe_map.items() if int(v or 0) > 0}
    seen_bag_ids: set[str] = set()

    for row in bag_rows:
        item_id = str(row["item_id"])
        seen_bag_ids.add(item_id)
        bag_qty = int(row["bag_qty"])
        total_bag_units += bag_qty
        category = str(row["category"] or "")
        sig_parts.append(f"{item_id}:{bag_qty}:{row['updated_at'] or ''}")
        dec, plan = evaluate_disposal_plan(store, item_id, bag_override=bag_qty, high_price=hp)
        bucket = plan.bucket
        est_val = int(plan.sellable_value) if bucket == "safe_sell" else int((plan.unit_price or 0) * bag_qty)
        if bucket == "safe_sell":
            total_sell_value += plan.sellable_value

        buckets[bucket].append(
            TriageItem(
                item_id=item_id,
                name_ko=str(row["ko"] or row["en"]),
                name_en=str(row["en"]),
                category=category,
                bucket=bucket,
                bag_qty=bag_qty,
                stash_qty=plan.stash_qty,
                unit_price=plan.unit_price,
                est_value=est_val,
                est_value_formatted=format_currency(est_val, active.currency),
                best_trader=plan.best_trader,
                badge=dec.badge,
                color=dec.color,
                reason=plan.reason,
                quest_names=tuple(dec.quest_names),
                safe_pocket_qty=plan.safe_pocket_qty,
                reserved_qty=plan.reserved_qty,
                protected_in_bag=plan.protected_in_bag,
                sellable_in_bag=plan.sellable_in_bag,
                shortage_if_extracted=plan.shortage_if_extracted,
                shortage_if_died=plan.shortage_if_died,
            )
        )

    # Also include items carried solely inside safe_pocket (bag_qty == 0, safe_pocket_qty > 0)
    for sid_k in sorted(pos_safe_map.keys()):
        if sid_k in seen_bag_ids:
            continue
        i_row = store.db.execute(
            "SELECT id, ko, en, category FROM items WHERE id=? AND active=1",
            (sid_k,),
        ).fetchone()
        if i_row is None:
            continue
        sp_qty = pos_safe_map[sid_k]
        dec, plan = evaluate_disposal_plan(
            store, sid_k, bag_override=0, safe_pocket_override=sp_qty, high_price=hp
        )
        bucket = "turn_in_ready" if plan.bucket == "turn_in_ready" else ("verify_needed" if plan.bucket == "verify_needed" else "keep_store")
        est_val = int((plan.unit_price or 0) * sp_qty)
        buckets[bucket].append(
            TriageItem(
                item_id=sid_k,
                name_ko=str(i_row["ko"] or i_row["en"]),
                name_en=str(i_row["en"]),
                category=str(i_row["category"] or ""),
                bucket=bucket,
                bag_qty=0,
                stash_qty=plan.stash_qty,
                unit_price=plan.unit_price,
                est_value=est_val,
                est_value_formatted=format_currency(est_val, active.currency),
                best_trader=plan.best_trader,
                badge=dec.badge,
                color=dec.color,
                reason=plan.reason,
                quest_names=tuple(dec.quest_names),
                safe_pocket_qty=sp_qty,
                reserved_qty=plan.reserved_qty,
                protected_in_bag=0,
                sellable_in_bag=0,
                shortage_if_extracted=plan.shortage_if_extracted,
                shortage_if_died=plan.shortage_if_died,
            )
        )

    buckets["safe_sell"].sort(key=lambda x: (-x.est_value, x.name_ko))
    for sid_k in sorted(pos_safe_map.keys()):
        sig_parts.append(f"safe:{sid_k}:{pos_safe_map[sid_k]}")
    triage_sig = hashlib.blake2b("|".join(sig_parts).encode("utf-8"), digest_size=10).hexdigest()

    return {
        "profile_id": pid,
        "triage_signature": triage_sig,
        "bag_item_types": len(bag_rows),
        "bag_total_units": total_bag_units,
        "safe_pocket_item_types": len(pos_safe_map),
        "safe_pocket_total_units": sum(pos_safe_map.values()),
        "safe_pocket_items": dict(pos_safe_map),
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
    """Atomically move bag quantities into stash for the active profile with single-batch undo history."""
    from datetime import datetime, timezone
    import inventory as inv_mod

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
    stamp = datetime.now(timezone.utc).isoformat(sep=" ", timespec="microseconds")

    with store.db:
        prior_stash = inv_mod._observed(store, "stash")
        prior_bag = inv_mod._observed(store, "bag")
        has_hist = store.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_InventoryChange'"
        ).fetchone()

        for item_id in sorted(target_ids):
            old_bag, old_bag_seen = prior_bag.get(item_id, (None, None))
            if old_bag is None or old_bag <= 0:
                continue
            old_stash, old_stash_seen = prior_stash.get(item_id, (None, None))
            new_stash = (old_stash or 0) + old_bag

            store.db.execute(
                """INSERT INTO HA_StashInventory(
                    profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
                ) VALUES(?, ?, 'stash', ?, 0, 'triage_deposit', ?)
                ON CONFLICT(profile_id, item_id, location) DO UPDATE SET
                    owned_qty=excluded.owned_qty, source='triage_deposit', updated_at=excluded.updated_at""",
                (pid, item_id, new_stash, stamp),
            )
            store.db.execute(
                """INSERT INTO HA_StashInventory(
                    profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
                ) VALUES(?, ?, 'bag', 0, 0, 'triage_deposit', ?)
                ON CONFLICT(profile_id, item_id, location) DO UPDATE SET
                    owned_qty=0, source='triage_deposit', updated_at=excluded.updated_at""",
                (pid, item_id, stamp),
            )
            if is_legacy:
                store.db.execute(
                    "INSERT OR REPLACE INTO stock(id,place,qty,seen) VALUES(?,?,?,?)",
                    (item_id, "stash", new_stash, stamp),
                )
                store.db.execute(
                    "INSERT OR REPLACE INTO stock(id,place,qty,seen) VALUES(?,?,?,?)",
                    (item_id, "bag", 0, stamp),
                )

            if has_hist:
                store.db.execute(
                    """INSERT OR REPLACE INTO HA_InventoryChange(
                        batch, profile_id, place, item_id, before_qty, before_seen, after_qty, seen, source, automatic, undone
                    ) VALUES(?, ?, 'stash', ?, ?, ?, ?, ?, 'text', 0, 0)""",
                    (f"{batch_id}::stash", pid, item_id, old_stash, old_stash_seen, new_stash, stamp),
                )
                store.db.execute(
                    """INSERT OR REPLACE INTO HA_InventoryChange(
                        batch, profile_id, place, item_id, before_qty, before_seen, after_qty, seen, source, automatic, undone
                    ) VALUES(?, ?, 'bag', ?, ?, ?, 0, ?, 'text', 0, 0)""",
                    (f"{batch_id}::bag", pid, item_id, old_bag, old_bag_seen, stamp),
                )

            moved_types += 1
            moved_units += old_bag

    store.invalidate_caches()
    return {
        "ok": True,
        "moved_types": moved_types,
        "moved_units": moved_units,
        "batch_id": batch_id if moved_types else None,
    }


def summarize_live_bag_triage(
    store,
    observed_qty_by_item: dict[str, int],
    *,
    live_safe_counts: dict[str, int] | None = None,
    spec: GameSpec | None = None,
    high_price: int | None = None,
) -> dict[str, Any]:
    """Compute a zero-DB-mutation Triage preview for an `F4` bag scan using identical disposal rules."""
    from recommendation import evaluate_disposal_plan

    active = spec or get_active_game_spec()
    hp = int(high_price) if high_price is not None else active.recommendation.default_high_price

    eff_safe_map: dict[str, int] | None = live_safe_counts
    if eff_safe_map is None:
        snap = getattr(store, "_preview_safe_snapshot", None)
        if (
            isinstance(snap, tuple)
            and len(snap) == 3
            and snap[0] == getattr(store, "active_profile_id", None)
            and snap[1] == getattr(getattr(store, "db", None), "total_changes", None)
        ):
            eff_safe_map = dict(snap[2])

    bag_dict = {str(k): int(v or 0) for k, v in (observed_qty_by_item or {}).items()}
    safe_dict = (
        {str(k): int(v or 0) for k, v in eff_safe_map.items()}
        if eff_safe_map is not None
        else {}
    )
    all_ids = sorted({k for k, v in bag_dict.items() if v > 0} | {k for k, v in safe_dict.items() if v > 0})

    counts = {"turn_in_ready": 0, "keep_store": 0, "safe_sell": 0, "verify_needed": 0}
    safe_sell_total = 0
    for item_id in all_ids:
        b_qty = max(0, int(bag_dict.get(item_id, 0)))
        sp_override = max(0, int(safe_dict.get(item_id, 0))) if eff_safe_map is not None else None
        try:
            _dec, plan = evaluate_disposal_plan(
                store,
                item_id,
                bag_override=b_qty,
                safe_pocket_override=sp_override,
                high_price=hp,
            )
        except ValueError:
            continue
        bucket = plan.bucket
        if b_qty == 0 and bucket == "safe_sell":
            bucket = "keep_store"
        counts[bucket] += 1
        if bucket == "safe_sell":
            safe_sell_total += plan.sellable_value

    return {
        "counts": counts,
        "safe_sell_total_value": safe_sell_total,
        "safe_sell_total_formatted": format_currency(safe_sell_total, active.currency),
    }


def _last_settlement_key(profile_id: int) -> str:
    return f"triage.last_settlement.p{int(profile_id)}.v1"


def settle_raid_outcome(
    store,
    *,
    outcome: str,
    area: str = "",
    deposit_keep_only: bool = False,
    record_analytics: bool = True,
    expected_triage_signature: str | None = None,
    settlement_id: str | None = None,
    spec: GameSpec | None = None,
) -> dict[str, Any]:
    """Settle a completed raid in one atomic step honoring HUNGER's safe-pocket (`금고`) survival rules."""
    from datetime import datetime, timezone
    from economy import _name as _validate_area_name
    import inventory as inv_mod
    from core.raid_analytics import build_raid_analytics, record_raid_entry

    clean_out = (outcome or "탈출").strip()
    if clean_out not in ("탈출", "사망", "미확인", "중단"):
        raise ValueError("outcome은 '탈출', '사망', '미확인', '중단' 중 하나여야 합니다.")

    clean_area = (area or "").strip()
    # Pre-validate area length/format BEFORE touching any inventory or safe-pocket rows!
    if record_analytics and clean_area:
        clean_area = _validate_area_name(clean_area)

    active = spec or get_active_game_spec()
    triage_before = build_post_raid_triage(store, spec=active)
    pid = int(store.active_profile_id)
    is_legacy = store.profiles.active().is_legacy
    safe_map = dict(store.safe_pocket_map(pid)) if hasattr(store, "safe_pocket_map") else {}
    pos_safe_units = sum(int(v) for v in safe_map.values() if int(v or 0) > 0)

    if clean_out in ("미확인", "중단"):
        analytics = None
        if record_analytics and clean_area:
            rec = record_raid_entry(
                store,
                {
                    "area": clean_area,
                    "outcome": "미확인",
                    "revenue": None,
                    "cost": None,
                    "dedup_key": f"settle:{clean_out}:{triage_before['triage_signature']}",
                },
                spec=active,
            )
            analytics = rec.get("analytics")
        return {
            "ok": True,
            "outcome": clean_out,
            "saved_to_stash_units": 0,
            "safe_pocket_preserved_units": pos_safe_units,
            "lost_bag_units": 0,
            "batch_id": None,
            "held": True,
            "message": "연결 중단/미확인 원정은 자동 소실을 방지하기 위해 현재 가방·금고 수량을 그대로 유지했습니다.",
            "analytics": analytics,
            "triage": triage_before,
        }

    # Check idempotent duplicate retry of the most recent settlement (prevents duplicate death/escape runs!)
    last_settle: dict[str, Any] = {}
    if hasattr(store, "get"):
        try:
            raw_ls = store.get(_last_settlement_key(pid), "{}")
            parsed_ls = json.loads(raw_ls or "{}")
            if isinstance(parsed_ls, dict):
                last_settle = parsed_ls
        except Exception:
            last_settle = {}

    cur_sig = str(triage_before.get("triage_signature") or "")
    has_positive_loot = bool(int(triage_before.get("bag_total_units", 0)) > 0 or pos_safe_units > 0)
    is_idempotent_retry = bool(
        last_settle
        and last_settle.get("outcome") == clean_out
        and last_settle.get("area") == clean_area
        and (
            (settlement_id and last_settle.get("settlement_id") == settlement_id)
            or (expected_triage_signature and last_settle.get("pre_sig") == expected_triage_signature and cur_sig == last_settle.get("post_sig"))
            or (not expected_triage_signature and not has_positive_loot and cur_sig == last_settle.get("post_sig"))
        )
    )
    if is_idempotent_retry:
        analytics = build_raid_analytics(store, spec=active) if (record_analytics and clean_area) else None
        return {
            "ok": True,
            "deduplicated": True,
            "outcome": clean_out,
            "touched_items": int(last_settle.get("touched_items", 0)),
            "saved_to_stash_units": int(last_settle.get("saved_units", 0)),
            "safe_pocket_preserved_units": int(last_settle.get("preserved_safe_units", 0)),
            "lost_bag_units": int(last_settle.get("lost_bag_units", 0)),
            "batch_id": last_settle.get("batch_id"),
            "held": False,
            "message": str(last_settle.get("message") or ""),
            "analytics": analytics,
            "triage": triage_before,
        }

    if expected_triage_signature and expected_triage_signature != cur_sig:
        from core.api_service import ProfileConflictError

        raise ProfileConflictError(
            "정산 화면 이후 가방·금고 수량이 변경되었습니다. 최신 정산 내역을 확인한 뒤 다시 실행하세요."
        )

    batch_id = f"settle_{clean_out}_{uuid.uuid4().hex[:10]}"
    stamp = datetime.now(timezone.utc).isoformat(sep=" ", timespec="microseconds")

    keep_bag_ids: set[str] | None = None
    if clean_out == "탈출" and deposit_keep_only:
        keep_bag_ids = {
            item["item_id"]
            for b in ("turn_in_ready", "keep_store")
            for item in triage_before["buckets"][b]
        }

    saved_units = 0
    preserved_safe_units = 0
    lost_bag_units = 0
    touched_items = 0

    with store.db:
        prior_stash = inv_mod._observed(store, "stash")
        prior_bag = inv_mod._observed(store, "bag")
        has_hist = store.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_InventoryChange'"
        ).fetchone()

        candidate_ids = sorted(set(prior_bag.keys()) | set(safe_map.keys()))
        for item_id in candidate_ids:
            old_bag, old_bag_seen = prior_bag.get(item_id, (None, None))
            bag_q = int(old_bag or 0)
            safe_q = int(safe_map.get(item_id, 0) or 0)
            if bag_q <= 0 and safe_q <= 0:
                continue

            if clean_out == "탈출":
                move_bag = bag_q if (keep_bag_ids is None or item_id in keep_bag_ids) else 0
                rem_bag = bag_q - move_bag
                add_stash = move_bag + safe_q
            else:
                # Death: ordinary bag is lost, safe_pocket survives into stash!
                move_bag = 0
                rem_bag = 0
                lost_bag_units += bag_q
                add_stash = safe_q

            preserved_safe_units += safe_q
            saved_units += add_stash

            old_stash, old_stash_seen = prior_stash.get(item_id, (None, None))
            new_stash = (int(old_stash or 0) + add_stash) if add_stash > 0 else old_stash

            if add_stash > 0 and new_stash is not None:
                store.db.execute(
                    """INSERT INTO HA_StashInventory(
                        profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
                    ) VALUES(?, ?, 'stash', ?, 0, 'raid_settle', ?)
                    ON CONFLICT(profile_id, item_id, location) DO UPDATE SET
                        owned_qty=excluded.owned_qty, source='raid_settle', updated_at=excluded.updated_at""",
                    (pid, item_id, new_stash, stamp),
                )
                if is_legacy:
                    store.db.execute(
                        "INSERT OR REPLACE INTO stock(id,place,qty,seen) VALUES(?,?,?,?)",
                        (item_id, "stash", new_stash, stamp),
                    )
                if has_hist:
                    store.db.execute(
                        """INSERT OR REPLACE INTO HA_InventoryChange(
                            batch, profile_id, place, item_id, before_qty, before_seen, after_qty, seen, source, automatic, undone
                        ) VALUES(?, ?, 'stash', ?, ?, ?, ?, ?, 'text', 0, 0)""",
                        (f"{batch_id}::stash", pid, item_id, old_stash, old_stash_seen, new_stash, stamp),
                    )

            if old_bag is not None and rem_bag != bag_q:
                store.db.execute(
                    """INSERT INTO HA_StashInventory(
                        profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
                    ) VALUES(?, ?, 'bag', ?, 0, 'raid_settle', ?)
                    ON CONFLICT(profile_id, item_id, location) DO UPDATE SET
                        owned_qty=excluded.owned_qty, source='raid_settle', updated_at=excluded.updated_at""",
                    (pid, item_id, rem_bag, stamp),
                )
                if is_legacy:
                    store.db.execute(
                        "INSERT OR REPLACE INTO stock(id,place,qty,seen) VALUES(?,?,?,?)",
                        (item_id, "bag", rem_bag, stamp),
                    )
                if has_hist:
                    store.db.execute(
                        """INSERT OR REPLACE INTO HA_InventoryChange(
                            batch, profile_id, place, item_id, before_qty, before_seen, after_qty, seen, source, automatic, undone
                        ) VALUES(?, ?, 'bag', ?, ?, ?, ?, ?, 'text', 0, 0)""",
                        (f"{batch_id}::bag", pid, item_id, old_bag, old_bag_seen, rem_bag, stamp),
                    )
            touched_items += 1

        cleared_safe = {str(k): 0 for k in safe_map.keys()} if safe_map else {}
        if safe_map and hasattr(store, "set") and hasattr(store, "_safe_pocket_key"):
            store.set(
                store._safe_pocket_key(pid),
                json.dumps(cleared_safe, ensure_ascii=False, separators=(",", ":")),
            )

    store.invalidate_caches()
    analytics = None
    saved_raid_id: int | None = None
    if record_analytics and clean_area:
        from core.raid_analytics import clear_raid_estimate_draft, load_raid_estimate_draft

        draft = load_raid_estimate_draft(store, pid)
        eff_area = clean_area
        if eff_area == "미확인" and draft and draft.get("area") and draft.get("area") != "미확인":
            if not draft.get("dedup_key") or draft.get("dedup_key") == cur_sig:
                eff_area = str(draft["area"])
        if clean_out == "탈출":
            if draft and isinstance(draft.get("revenue"), int) and (not draft.get("dedup_key") or draft.get("dedup_key") == cur_sig):
                rev = int(draft["revenue"])
            else:
                rev = int(triage_before["safe_sell_total_value"])
        else:
            rev = 0
        rec = record_raid_entry(
            store,
            {
                "area": eff_area,
                "outcome": clean_out,
                "revenue": rev,
                "cost": None,
                "dedup_key": f"settle:{pid}:{clean_out}:{cur_sig}",
            },
            spec=active,
        )
        clear_raid_estimate_draft(store, pid, dedup_key=cur_sig)
        analytics = rec.get("analytics")
        if rec.get("raid_id") is not None:
            saved_raid_id = int(rec["raid_id"])

    triage_after = build_post_raid_triage(store, spec=active)
    msg = (
        f"[탈출 정산] 창고 반입 {saved_units}개 (금고 {preserved_safe_units}개 포함)"
        if clean_out == "탈출"
        else f"[사망 정산] 금고 보호품 {preserved_safe_units}개 창고 보존 · 일반 가방 {lost_bag_units}개 손실 처리 (되돌리기 가능)"
    )

    if hasattr(store, "set") and (touched_items > 0 or pos_safe_units > 0 or saved_raid_id is not None):
        inv_max_rid = inv_mod.current_unundone_max_rowid(store, pid) if has_hist else 0
        with store.db:
            if pos_safe_units > 0 or (not touched_items and saved_raid_id is not None) or touched_items > 0:
                inv_mod.append_safe_pocket_log(
                    store,
                    batch=batch_id,
                    place="raid_settle",
                    before_map=safe_map,
                    after_map=cleared_safe,
                    changed=sum(1 for k in safe_map if safe_map.get(k) != cleared_safe.get(k)),
                    inv_max_rowid=inv_max_rid,
                    raid_id=saved_raid_id,
                    profile_id=pid,
                )
            store.set(
                _last_settlement_key(pid),
                json.dumps(
                    {
                        "outcome": clean_out,
                        "area": clean_area,
                        "settlement_id": settlement_id or "",
                        "pre_sig": cur_sig,
                        "post_sig": str(triage_after.get("triage_signature") or ""),
                        "batch_id": batch_id if touched_items else None,
                        "raid_id": saved_raid_id,
                        "touched_items": touched_items,
                        "saved_units": saved_units,
                        "preserved_safe_units": preserved_safe_units,
                        "lost_bag_units": lost_bag_units,
                        "message": msg,
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            )

    return {
        "ok": True,
        "outcome": clean_out,
        "touched_items": touched_items,
        "saved_to_stash_units": saved_units,
        "safe_pocket_preserved_units": preserved_safe_units,
        "lost_bag_units": lost_bag_units,
        "batch_id": batch_id if touched_items else None,
        "held": False,
        "message": msg,
        "analytics": analytics,
        "triage": triage_after,
    }

