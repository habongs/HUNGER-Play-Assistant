"""Read-only stash capacity & cleanup planner powered by the shared recommendation engine (v0.7.4).

Calculates exact freeable stash slots and optimal lowest-value disposal recommendations
without EVER automating clicks/sales or mutating inventory.

Hard protection rules (never recommended for disposal):
  - Locked / protected items
  - Active quest requirements (or uncertain quest qty/conflict/link)
  - Future (unaccepted main 'reference_candidate') quest requirements when protect_future_quests=True
  - Positive personal target quantities
  - Keys, Maps, Quest-category items, and unlearned Recipes
  - Items with unknown price or unresolved localization
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from recommendation import DEFAULT_PRICE, evaluate_item

DEFAULT_STASH_CAPACITY = 114
DEFAULT_TARGET_FREE_SLOTS = 15

_LOOT_TIER_0 = frozenset({"Generic", "Herbal", "Spice", "Mechanisms", "Trophies", "Recipes", "LoreItems", "Money"})
_SUPPLY_TIER_1 = frozenset({"Food", "Drink", "Medicine", "ArmorPatches", "Ammunition"})


@dataclass(frozen=True)
class CleanupCandidate:
    item_id: str
    name_ko: str
    name_en: str
    category: str
    rarity: str
    stash_qty: int
    stack: int
    occupied_slots: int
    protected_qty: int
    remove_qty: int
    keep_after_qty: int
    freed_slots: int
    unit_price: int
    est_value: int
    value_per_slot: int
    tier: int                     # 0 = loot/surplus, 1 = supplies, 2 = gear
    reason: str
    caution: str
    best_trader: str = ""
    profession_note: str = ""


@dataclass(frozen=True)
class ProtectedStashItem:
    item_id: str
    name_ko: str
    category: str
    stash_qty: int
    occupied_slots: int
    protected_qty: int
    reason: str


@dataclass(frozen=True)
class StashCleanupPlan:
    profile_id: int
    profile_tag: str
    capacity: int
    registered_used_slots: int
    observed_used_slots: int | None
    effective_used_slots: int
    unregistered_slot_gap: int
    current_free_slots: int
    target_free_slots: int
    slots_to_free: int
    recommended_free_slots: int
    shortfall_slots: int
    total_est_value: int
    protect_future_quests: bool
    protect_high_value: bool
    high_price: int
    active_quest_slots: int
    future_quest_slots: int
    protected_slot_count: int
    recommended: tuple[CleanupCandidate, ...]
    all_candidates: tuple[CleanupCandidate, ...]
    protected_items: tuple[ProtectedStashItem, ...]
    note: str


def _cfg_key(profile_id: int, field: str) -> str:
    return f"stash.{field}.p{int(profile_id)}"


def get_stash_config(store, profile_id: int | None = None) -> dict[str, Any]:
    """Read per-profile stash capacity & cleanup preferences from local settings."""
    pid = int(profile_id if profile_id is not None else store.active_profile_id)

    def _int_pref(field: str, default: int, lo: int, hi: int) -> int:
        raw = store.get(_cfg_key(pid, field), "")
        try:
            v = int(raw)
            if lo <= v <= hi:
                return v
        except (TypeError, ValueError):
            pass
        return default

    def _bool_pref(field: str, default: bool) -> bool:
        raw = str(store.get(_cfg_key(pid, field), "")).strip().lower()
        if raw in ("1", "true", "yes", "on"):
            return True
        if raw in ("0", "false", "no", "off"):
            return False
        return default

    return {
        "profile_id": pid,
        "capacity": _int_pref("capacity", DEFAULT_STASH_CAPACITY, 1, 10000),
        "target_free": _int_pref("target_free", DEFAULT_TARGET_FREE_SLOTS, 0, 10000),
        "protect_future_quests": _bool_pref("protect_future", True),
        "protect_high_value": _bool_pref("protect_high_value", False),
    }


def save_stash_config(
    store,
    *,
    capacity: int | None = None,
    target_free: int | None = None,
    protect_future_quests: bool | None = None,
    protect_high_value: bool | None = None,
    profile_id: int | None = None,
) -> dict[str, Any]:
    """Persist per-profile stash capacity & cleanup preferences (never touches stock)."""
    pid = int(profile_id if profile_id is not None else store.active_profile_id)
    with store.db:
        if capacity is not None:
            if isinstance(capacity, bool) or type(capacity) is not int or not 1 <= capacity <= 10000:
                raise ValueError("창고 총 칸수는 1~10,000 사이의 정수로 입력하세요.")
            store.set(_cfg_key(pid, "capacity"), str(capacity))
        if target_free is not None:
            if isinstance(target_free, bool) or type(target_free) is not int or not 0 <= target_free <= 10000:
                raise ValueError("목표 여유 칸수는 0~10,000 사이의 정수로 입력하세요.")
            store.set(_cfg_key(pid, "target_free"), str(target_free))
        if protect_future_quests is not None:
            store.set(_cfg_key(pid, "protect_future"), "1" if protect_future_quests else "0")
        if protect_high_value is not None:
            store.set(_cfg_key(pid, "protect_high_value"), "1" if protect_high_value else "0")
    return get_stash_config(store, pid)


def _category_tier(category: str) -> tuple[int, str]:
    if category in _LOOT_TIER_0:
        return 0, ""
    if category in _SUPPLY_TIER_1:
        return 1, "보급품 확인"
    return 2, "장비·칸 크기 직접 확인"


def plan_stash_cleanup(
    store,
    *,
    capacity: int | None = None,
    observed_used: int | None = None,
    target_free: int | None = None,
    protect_future_quests: bool | None = None,
    protect_high_value: bool | None = None,
    high_price: int = DEFAULT_PRICE,
) -> StashCleanupPlan:
    """Compute read-only stash space usage and lowest-value safe disposal candidates."""
    cfg = get_stash_config(store)
    cap = cfg["capacity"] if capacity is None else capacity
    tgt_free = cfg["target_free"] if target_free is None else target_free
    prot_future = cfg["protect_future_quests"] if protect_future_quests is None else bool(protect_future_quests)
    prot_high = cfg["protect_high_value"] if protect_high_value is None else bool(protect_high_value)

    if isinstance(cap, bool) or type(cap) is not int or not 1 <= cap <= 10000:
        raise ValueError("창고 총 칸수는 1~10,000 사이의 정수로 입력하세요.")
    if isinstance(tgt_free, bool) or type(tgt_free) is not int or not 0 <= tgt_free <= 10000:
        raise ValueError("목표 여유 칸수는 0~10,000 사이의 정수로 입력하세요.")
    if observed_used is not None:
        if isinstance(observed_used, bool) or type(observed_used) is not int or not 0 <= observed_used <= 10000:
            raise ValueError("화면 사용 칸수는 0~10,000 사이의 정수로 입력하세요.")
    if isinstance(high_price, bool) or type(high_price) is not int or high_price < 1:
        raise ValueError("고가 기준은 1동 이상의 정수로 입력하세요.")

    cache = store._rec_cache
    cache.ensure_loaded()

    registered_used_slots = 0
    active_quest_slots = 0
    future_quest_slots = 0
    protected_slot_count = 0
    protected_items: list[ProtectedStashItem] = []

    # Per-slot freeable chunks: (tier, slot_value, name_ko, item_id, units, is_partial)
    slot_chunks: list[tuple[int, int, str, str, int, bool]] = []
    # Metadata per item for merging chunks cleanly
    item_meta: dict[str, dict[str, Any]] = {}

    for iid, locs in cache.stock.items():
        stash_qty = locs.get("stash", 0)
        if stash_qty <= 0:
            continue
        item = cache.items.get(iid)
        if item is None:
            continue
        dec = evaluate_item(store, iid, high_price)
        stack = max(1, int(item["stack"] or 1))
        occ_slots = math.ceil(stash_qty / stack)
        registered_used_slots += occ_slots

        if dec.has_active_quest:
            active_quest_slots += occ_slots
        elif dec.future_quests:
            future_quest_slots += occ_slots

        # 1. Hard full-item protection rules
        eff_price = dec.effective_unit_price if dec.effective_unit_price is not None else item["price"]
        hard_reason = ""
        if dec.locked:
            hard_reason = "개인 보호(잠금)"
        elif dec.quest_uncertain:
            hard_reason = "퀘스트 수량·연결 미확인"
        elif cache.protect_prof_mats and dec.profession_material:
            hard_reason = dec.profession_note or "직업 제작 재료 보호"
        elif item["category"] in ("Keys", "Maps", "Quest"):
            hard_reason = "열쇠·지도·퀘스트 전용"
        elif item["category"] == "Recipes" and not dec.recipe_known:
            hard_reason = "미등록 제작법"
        elif item["en"] in cache.unresolved_en:
            hard_reason = "번역 미확정"
        elif eff_price is None:
            hard_reason = "기준가 미확인"
        elif prot_future and dec.future_qty_uncertain:
            hard_reason = "미래 퀘스트 수량 미확인"
        elif prot_high and eff_price >= high_price:
            hard_reason = f"고가 품목 보호 ({eff_price:,}동 ≥ {high_price:,}동)"

        if hard_reason:
            protected_slot_count += occ_slots
            protected_items.append(
                ProtectedStashItem(
                    item_id=iid,
                    name_ko=item["ko"],
                    category=item["category"],
                    stash_qty=stash_qty,
                    occupied_slots=occ_slots,
                    protected_qty=stash_qty,
                    reason=hard_reason,
                )
            )
            continue

        # 2. Quantity-based protection (exact active + optional future quest + personal target)
        active_keep = dec.required_total if (dec.has_active_quest and dec.required_total is not None) else 0
        future_keep = dec.future_known_qty_sum if (prot_future and dec.future_known_qty_sum > 0) else 0
        quest_keep = active_keep + future_keep
        personal_keep = dec.personal_target if (dec.personal_target is not None and dec.personal_target > 0) else 0
        needed_keep = max(quest_keep, personal_keep)
        keep_qty = min(stash_qty, needed_keep)
        keep_slots = math.ceil(keep_qty / stack) if keep_qty > 0 else 0
        freeable_slots = max(0, occ_slots - keep_slots)

        protected_slot_count += keep_slots
        if freeable_slots <= 0:
            reasons = []
            if active_keep > 0:
                reasons.append(f"진행 중 퀘스트 필요 {active_keep}개")
            if future_keep > 0:
                reasons.append(f"미래 퀘스트 예정 {future_keep}개")
            if personal_keep > 0 and personal_keep >= quest_keep:
                reasons.append(f"개인 목표 {personal_keep}개")
            if stash_qty > keep_qty:
                reasons.append("초과분이 1칸 미만")
            protected_items.append(
                ProtectedStashItem(
                    item_id=iid,
                    name_ko=item["ko"],
                    category=item["category"],
                    stash_qty=stash_qty,
                    occupied_slots=occ_slots,
                    protected_qty=keep_qty,
                    reason=" · ".join(reasons) or "보호 필요",
                )
            )
            continue

        # 3. Build 1-slot freeable chunks (partial tail slot first -> cheapest copper per freed slot!)
        unit_price = int(eff_price)
        tier, caution = _category_tier(item["category"])
        if quest_keep > 0:
            if active_keep > 0 and future_keep > 0:
                reason = f"진행({active_keep})+미래({future_keep}) 보호 후 초과분"
            elif active_keep > 0:
                reason = f"진행 퀘스트 {active_keep}개 보호 후 초과분"
            else:
                reason = f"미래 퀘스트 {future_keep}개 보호 후 초과분"
        elif personal_keep > 0:
            reason = f"개인 목표 {personal_keep}개 보호 후 초과분"
        elif item["category"] == "Recipes" and dec.recipe_known:
            reason = "등록 완료 제작법"
        elif tier == 1:
            reason = "보급품 (칸당 실매입/기준가 순)"
        elif tier == 2:
            reason = "장비·장신구 (칸 크기·성능 확인)"
        else:
            reason = f"일반 정리 후보 ({dec.best_trader} 실매입 반영)" if dec.best_trader else "일반 정리 후보 (칸당 기준가 순)"

        item_meta[iid] = {
            "name_ko": item["ko"],
            "name_en": item["en"],
            "category": item["category"],
            "rarity": item["rarity"],
            "stash_qty": stash_qty,
            "stack": stack,
            "occupied_slots": occ_slots,
            "protected_qty": keep_qty,
            "unit_price": unit_price,
            "tier": tier,
            "reason": reason,
            "caution": caution,
            "best_trader": dec.best_trader,
            "profession_note": dec.profession_note,
        }

        tail = stash_qty % stack
        rem_slots = freeable_slots
        if tail > 0 and rem_slots > 0:
            slot_chunks.append((tier, tail * unit_price, item["ko"], iid, tail, True))
            rem_slots -= 1
        for _ in range(rem_slots):
            slot_chunks.append((tier, stack * unit_price, item["ko"], iid, stack, False))

    # Sort all 1-slot chunks: non-supply/non-gear loot first, then lowest copper value per freed slot.
    slot_chunks.sort(key=lambda c: (c[0], c[1], c[2], 0 if c[5] else 1))

    effective_used = observed_used if observed_used is not None else registered_used_slots
    unreg_gap = (observed_used - registered_used_slots) if observed_used is not None else 0
    current_free = max(0, cap - effective_used)
    slots_to_free = max(0, tgt_free - current_free)

    def _merge_chunks(chunks: list[tuple[int, int, str, str, int, bool]]) -> tuple[CleanupCandidate, ...]:
        acc: dict[str, list[int]] = {}  # iid -> [remove_qty, freed_slots, est_value]
        order: list[str] = []
        for _tier, sval, _name, iid, units, _partial in chunks:
            if iid not in acc:
                acc[iid] = [0, 0, 0]
                order.append(iid)
            acc[iid][0] += units
            acc[iid][1] += 1
            acc[iid][2] += sval
        out: list[CleanupCandidate] = []
        for iid in order:
            m = item_meta[iid]
            r_qty, f_slots, e_val = acc[iid]
            out.append(
                CleanupCandidate(
                    item_id=iid,
                    name_ko=m["name_ko"],
                    name_en=m["name_en"],
                    category=m["category"],
                    rarity=m["rarity"],
                    stash_qty=m["stash_qty"],
                    stack=m["stack"],
                    occupied_slots=m["occupied_slots"],
                    protected_qty=m["protected_qty"],
                    remove_qty=r_qty,
                    keep_after_qty=m["stash_qty"] - r_qty,
                    freed_slots=f_slots,
                    unit_price=m["unit_price"],
                    est_value=e_val,
                    value_per_slot=int(round(e_val / f_slots)) if f_slots else 0,
                    tier=m["tier"],
                    reason=m["reason"],
                    caution=m["caution"],
                    best_trader=m["best_trader"],
                    profession_note=m["profession_note"],
                )
            )
        return tuple(out)

    selected_chunks = slot_chunks[:slots_to_free] if slots_to_free > 0 else []
    recommended = _merge_chunks(selected_chunks)
    all_candidates = _merge_chunks(slot_chunks)
    rec_free = sum(c.freed_slots for c in recommended)
    shortfall = max(0, slots_to_free - rec_free)
    total_val = sum(c.est_value for c in recommended)

    protected_items.sort(key=lambda p: (-p.occupied_slots, p.name_ko))

    # Build concise, honest user guidance note
    notes: list[str] = []
    if registered_used_slots == 0:
        notes.append("등록된 창고 수량이 0건입니다. [창고·루팅] 또는 [슬롯 분석]에서 창고 수량을 등록하면 정확한 정리 목록이 계산됩니다.")
    elif slots_to_free == 0:
        notes.append(f"현재 여유 {current_free}칸으로 목표({tgt_free}칸)를 이미 충족했습니다. 추가 정리가 필요하면 아래 전체 후보를 참고하세요.")
    elif shortfall == 0:
        notes.append(
            f"목표 여유 {tgt_free}칸 달성에 {slots_to_free}칸 정리 필요 → "
            f"{len(recommended)}종(총 {rec_free}칸, 예상 기준가 {total_val:,}동) 처분 추천."
        )
    else:
        notes.append(
            f"목표 {slots_to_free}칸 중 안전 정리 가능 {rec_free}칸 (부족 {shortfall}칸은 퀘스트/보호/미등록 칸)."
        )
    if observed_used is not None and unreg_gap > 0:
        notes.append(f"화면 사용({observed_used}칸) 대비 미등록 창고 항목 약 {unreg_gap}칸이 있습니다.")
    elif observed_used is not None and unreg_gap < 0:
        notes.append(f"DB 등록({registered_used_slots}칸)이 화면 사용({observed_used}칸)보다 {-unreg_gap}칸 많습니다(재고 갱신 권장).")

    return StashCleanupPlan(
        profile_id=cache.profile_id,
        profile_tag=cache.profile_tag,
        capacity=cap,
        registered_used_slots=registered_used_slots,
        observed_used_slots=observed_used,
        effective_used_slots=effective_used,
        unregistered_slot_gap=unreg_gap,
        current_free_slots=current_free,
        target_free_slots=tgt_free,
        slots_to_free=slots_to_free,
        recommended_free_slots=rec_free,
        shortfall_slots=shortfall,
        total_est_value=total_val,
        protect_future_quests=prot_future,
        protect_high_value=prot_high,
        high_price=high_price,
        active_quest_slots=active_quest_slots,
        future_quest_slots=future_quest_slots,
        protected_slot_count=protected_slot_count,
        recommended=recommended,
        all_candidates=all_candidates,
        protected_items=tuple(protected_items),
        note=" ".join(notes),
    )
