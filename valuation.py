"""Read-only, on-demand estimates based on the local catalog and observed stock."""

from collections import Counter
from dataclasses import dataclass
import json
import math

from locres import norm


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


def _item(store, item_id):
    row = store.db.execute("SELECT * FROM items WHERE active=1 AND id=?", (item_id,)).fetchone()
    if row is None:
        raise ValueError("메인 화면에서 현재 아이템을 선택하세요.")
    return row


def _uncertain_ids(store):
    unresolved = set(json.loads(store.get("loc_unresolved", "[]")))
    rows = list(store.db.execute("SELECT id,ko,en FROM items WHERE active=1"))
    names = {r["id"]: {norm(r["ko"]), norm(r["en"])} for r in rows}
    counts = Counter(name for pair in names.values() for name in pair)
    return {r["id"] for r in rows if r["en"] in unresolved or
            any(not n or counts[n] > 1 for n in names[r["id"]])}


def _slot_costs(store, exclude):
    """First clear a partial stack, then full stacks at equal or greater cost."""
    rows = store.db.execute("""
        SELECT i.*, b.qty AS bag FROM items i
        JOIN stock b ON b.id=i.id AND b.place='bag' AND b.qty>0
        JOIN stock s ON s.id=i.id AND s.place='stash' AND s.qty IS NOT NULL
        WHERE active=1 AND price IS NOT NULL
    """)
    for row in rows:
        if row["id"] in exclude or json.loads(row["quests"]):
            continue
        if row["category"] not in {"Generic", "Herbal", "Spice", "Mechanisms", "Trophies", "Recipes"}:
            continue
        # Keep even satisfied positive targets and all existing special-use protections.
        if store.advice(row)[0] != "판매 비교 후보":
            continue
        full, tail = divmod(row["bag"], row["stack"])
        if tail:
            yield row["price"] * tail, row["id"], tail, 1, row["ko"]
        if full:
            yield row["price"] * row["stack"], row["id"], row["stack"], full, row["ko"]


def plan_bag(store, item_id, amount, free_slots):
    """Assume one cell per stack, compact packing and divisible incoming amounts."""
    if (type(amount) is not int or not 1 <= amount <= 1_000_000 or
            type(free_slots) is not int or not 0 <= free_slots <= 1_000_000):
        raise ValueError("획득 수량은 1 이상, 빈칸은 0 이상인 100만 이하 정수로 입력하세요.")
    item = _item(store, item_id)
    bag, stash = store.count(item_id, "bag"), store.count(item_id, "stash")
    if bag is None:
        return BagPlan(None, None, 0, (), "가방 수량을 먼저 확인하세요.")
    stack, price = item["stack"], item["price"]
    fits = min(amount, (-bag) % stack + free_slots * stack)
    if fits == amount:
        return BagPlan(fits, fits, 0, (), "교체 없이 전량을 담을 수 있습니다.")
    uncertain = _uncertain_ids(store)
    if (stash is None or price is None or item_id in uncertain or
            store.planner.quest_target(item_id)[1]):
        return BagPlan(fits, fits, 0, (), "재고, 가격, 이름 또는 퀘스트 수량을 확인한 뒤 교체를 비교하세요.")

    # Marginal value per additional slot never increases, and slot losses are
    # nondecreasing. Compare only the units that would otherwise be left behind.
    take, gain = fits, 0
    swaps = {}
    for cost, key, units, count, name in sorted(_slot_costs(store, uncertain | {item_id})):
        remaining = amount - take
        if remaining == 0 or min(remaining, stack) * price <= cost:
            break
        full, tail = divmod(remaining, stack)
        slots = min(count, full + int(tail * price > cost))
        added = min(remaining, slots * stack)
        take += added
        gain += added * price - slots * cost
        prev = swaps.get(key, Swap(key, name, 0, 0, 0))
        swaps[key] = Swap(key, name, prev.quantity + slots * units,
                          prev.slots + slots, prev.loss + slots * cost)
    note = "아래 초과분의 교체를 검토하세요." if swaps else "기준가가 증가하는 안전한 교체 후보가 없습니다."
    return BagPlan(fits, take, gain, tuple(swaps.values()), note)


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
