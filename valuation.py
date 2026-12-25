"""Read-only, on-demand bag swap & container estimates powered by the shared recommendation engine.

Priority order when bag is full:
  1. Secure confirmed active-quest deficit FIRST (even if safe neutral bag items have higher price),
     picking minimal-copper-loss safe swap candidates and displaying the expected loss.
  2. Never swap out locked/protected items, active-quest needed items, positive personal targets,
     uncertain stock/quest/localization items, keys, or unknown recipes.
  3. If no safe swap exists, leave swaps empty and explain the reason clearly.
  4. For non-quest units (or units beyond quest deficit), require positive marginal price gain.
  5. Users decide all item moves, sales, or discards — zero automation.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import math

from locres import norm
from recommendation import evaluate_item


@dataclass(frozen=True)
class Swap:
    item_id: str
    name: str
    quantity: int
    slots: int
    loss: int


@dataclass(frozen=True)
class BagPlan:
    fits: int | None
    take: int | None
    gain: int
    swaps: tuple[Swap, ...]
    note: str
    quest_priority: bool = False
    expected_loss: int = 0


def _item(store, item_id):
    row = store.db.execute("SELECT * FROM items WHERE active=1 AND id=?", (item_id,)).fetchone()
    if row is None:
        raise ValueError("메인 화면에서 현재 아이템을 선택하세요.")
    return row


def _uncertain_ids(store):
    unresolved = set(json.loads(store.get("loc_unresolved", "[]") or "[]"))
    rows = list(store.db.execute("SELECT id,ko,en FROM items WHERE active=1"))
    names = {r["id"]: {norm(r["ko"]), norm(r["en"])} for r in rows}
    counts = Counter(name for pair in names.values() for name in pair)
    return {
        r["id"]
        for r in rows
        if r["en"] in unresolved or any(not n or counts[n] > 1 for n in names[r["id"]])
    }


def _safe_bag_slots(store, exclude):
    """Yield (slot_loss, item_id, units_in_slot, slot_count, name) for SAFE swappable bag items only.

    Uses the shared recommendation engine on the active profile. Strictly excludes:
    - locked / protected items
    - active quest items (deficit, uncertain, or protected needed qty)
    - unparsed quest items or Keys / Maps / Quest / unlearned Recipes
    - items with positive personal targets
    - items with unknown stash/bag count or unknown price
    """
    cache = store._rec_cache
    cache.ensure_loaded()
    for iid, locs in cache.stock.items():
        bag_qty = locs.get("bag", 0)
        if bag_qty <= 0 or iid in exclude:
            continue
        item = cache.items.get(iid)
        if item is None or item["price"] is None:
            continue
        if item["category"] not in {"Generic", "Herbal", "Spice", "Mechanisms", "Trophies", "Recipes"}:
            continue
        dec = evaluate_item(store, iid)
        # Strictly exclude any protected, quest-linked/uncertain, future-quest, cosmetic, profession, targeted, or uncertain-stock item.
        if (
            dec.do_not_dispose
            or dec.has_active_quest
            or dec.quest_uncertain
            or dec.stock_uncertain
            or bool(dec.future_quests)
            or dec.cosmetic_needed
            or dec.profession_material
            or dec.profession_next_tier
            or not dec.allow_sell_or_discard
        ):
            continue
        # Also keep raw-quest-tagged items excluded if any unparsed tag remained
        if item["quests"] and any(q for q in item["quests"] if dec.has_active_quest or dec.quest_uncertain):
            continue
        full, tail = divmod(bag_qty, item["stack"])
        if tail:
            yield item["price"] * tail, iid, tail, 1, item["ko"]
        if full:
            yield item["price"] * item["stack"], iid, item["stack"], full, item["ko"]


def plan_bag(store, item_id, amount, free_slots):
    """Evaluate quest-priority-first bag swaps with minimal copper loss."""
    if (
        type(amount) is not int
        or not 1 <= amount <= 1_000_000
        or type(free_slots) is not int
        or not 0 <= free_slots <= 1_000_000
    ):
        raise ValueError("획득 수량은 1 이상, 빈칸은 0 이상인 100만 이하 정수로 입력하세요.")

    item = _item(store, item_id)
    dec = evaluate_item(store, item_id)
    bag, stash = dec.bag_qty, dec.stash_qty
    if bag is None:
        return BagPlan(None, None, 0, (), f"[{dec.profile_tag}] 가방 수량을 먼저 확인하세요.")

    stack, price = item["stack"], item["price"]
    fits = min(amount, (-bag) % stack + free_slots * stack)
    if fits == amount:
        return BagPlan(fits, fits, 0, (), f"[{dec.profile_tag}] 교체 없이 전량을 담을 수 있습니다.")

    uncertain = _uncertain_ids(store)
    is_confirmed_quest_deficit = bool(
        dec.has_active_quest
        and not dec.quest_uncertain
        and not dec.stock_uncertain
        and dec.additional_needed is not None
        and dec.additional_needed > 0
        and item_id not in uncertain
    )

    if not is_confirmed_quest_deficit:
        if stash is None or price is None or item_id in uncertain or dec.quest_uncertain:
            return BagPlan(
                fits,
                fits,
                0,
                (),
                f"[{dec.profile_tag}] 재고, 가격, 이름 또는 퀘스트 수량을 확인한 뒤 교체를 비교하세요.",
            )

    safe_slots = sorted(_safe_bag_slots(store, uncertain | {item_id}))
    take = fits
    gain = 0
    total_loss = 0
    swaps: dict[str, Swap] = {}
    quest_swapped = False

    # Phase 1: Prioritize securing confirmed active-quest deficit FIRST (even over higher-priced neutral items).
    quest_target_take = min(amount, dec.additional_needed) if is_confirmed_quest_deficit else 0
    quest_remaining = max(0, quest_target_take - take)

    idx = 0
    slot_pool = [[cost, key, units, count, name] for cost, key, units, count, name in safe_slots]
    while quest_remaining > 0 and idx < len(slot_pool):
        cost, key, units, count, name = slot_pool[idx]
        if count <= 0:
            idx += 1
            continue
        slots_needed = min(count, math.ceil(quest_remaining / stack))
        added = min(amount - take, slots_needed * stack)
        slot_loss = slots_needed * cost
        take += added
        quest_remaining = max(0, quest_target_take - take)
        total_loss += slot_loss
        if price is not None:
            gain += added * price - slot_loss
        else:
            gain -= slot_loss
        prev = swaps.get(key, Swap(key, name, 0, 0, 0))
        swaps[key] = Swap(
            key, name, prev.quantity + slots_needed * units, prev.slots + slots_needed, prev.loss + slot_loss
        )
        slot_pool[idx][3] -= slots_needed
        quest_swapped = True
        if slot_pool[idx][3] <= 0:
            idx += 1

    # Phase 2: For remaining non-quest excess units, require strict positive marginal catalog value gain.
    if price is not None:
        for entry in slot_pool:
            cost, key, units, count, name = entry
            if count <= 0:
                continue
            remaining = amount - take
            if remaining == 0 or min(remaining, stack) * price <= cost:
                break
            full, tail = divmod(remaining, stack)
            slots = min(count, full + int(tail * price > cost))
            if slots <= 0:
                continue
            added = min(remaining, slots * stack)
            slot_loss = slots * cost
            take += added
            total_loss += slot_loss
            gain += added * price - slot_loss
            prev = swaps.get(key, Swap(key, name, 0, 0, 0))
            swaps[key] = Swap(
                key, name, prev.quantity + slots * units, prev.slots + slots, prev.loss + slot_loss
            )

    if is_confirmed_quest_deficit:
        if quest_swapped and quest_remaining == 0:
            note = (
                f"[{dec.profile_tag}] 퀘스트 부족분({dec.quest_reason}) 우선 확보 · "
                f"최소 손실 교체 후보 {len(swaps)}종 (예상 시세 손실 {total_loss:,}동, 이동·폐기는 직접 결정)."
            )
        elif quest_swapped and quest_remaining > 0:
            note = (
                f"[{dec.profile_tag}] 퀘스트 부족분 일부만 교체 가능 (예상 손실 {total_loss:,}동) · "
                f"남은 가방 품목은 보호·퀘스트·미확인으로 교체 불가."
            )
        else:
            note = (
                f"[{dec.profile_tag}] 퀘스트 부족분({dec.quest_reason}) 확보가 우선이나 "
                f"안전하게 교체할 일반 가방 품목이 없어 교체가 불가능합니다 (보호·퀘스트·미확인 품목 제외)."
            )
    else:
        note = (
            f"[{dec.profile_tag}] 아래 초과분의 교체를 검토하세요 (예상 차감 기준가 {total_loss:,}동)."
            if swaps
            else f"[{dec.profile_tag}] 기준가가 증가하는 안전한 교체 후보가 없습니다."
        )

    return BagPlan(
        fits=fits,
        take=take,
        gain=gain,
        swaps=tuple(swaps.values()),
        note=note,
        quest_priority=is_confirmed_quest_deficit,
        expected_loss=total_loss,
    )


def container_estimates(store, item_id, mean_units=1):
    """Value per search for one item and one source. Never add conflicting data."""
    if type(mean_units) not in (int, float) or not 1 <= mean_units <= 1_000_000:
        raise ValueError("성공 시 평균 수량은 1 이상 100만 이하로 입력하세요.")
    price = _item(store, item_id)["price"]
    rows = []
    for source in store.planner.sources(item_id):
        p = source["probability"]
        estimate = None
        if price is not None and p is not None and math.isfinite(p) and 0 <= p <= 1:
            estimate = p * mean_units * price
        rows.append({**source, "expected": estimate})
    return rows
