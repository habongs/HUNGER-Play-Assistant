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
import json
import math
from typing import Any

from recommendation import DEFAULT_PRICE, evaluate_item

DEFAULT_STASH_CAPACITY = 114
DEFAULT_BAG_CAPACITY = 18
DEFAULT_TARGET_FREE_SLOTS = 15
_FOOTPRINT_OVERRIDES_KEY = "stash.item_cells.v1"
_CATEGORY_DEFAULT_CELLS: dict[str, int] = {
    "Weapons": 2,
    "Armor": 2,
    "Bags": 2,
}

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
    cells_per_stack: int = 1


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
    use_real_footprint: bool = False
    full_stacks_only: bool = False
    bag_capacity: int = DEFAULT_BAG_CAPACITY
    bag_observed_used: int | None = None
    bag_free_slots: int | None = None


def _cfg_key(profile_id: int, field: str) -> str:
    return f"stash.{field}.p{int(profile_id)}"


# Ephemeral in-memory live observed slot usage cache `(id(store), profile_id) -> {"bag_used": int, "stash_used": int}`
# so 1Hz overlay / hover ticks during chest looting update live free-slot math with ZERO disk SQLite commits.
_LIVE_OBSERVED_USED: dict[tuple[int, int], dict[str, int]] = {}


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

    def _opt_int_pref(field: str, lo: int, hi: int) -> int | None:
        raw = str(store.get(_cfg_key(pid, field), "")).strip()
        if not raw:
            return None
        try:
            v = int(raw)
            if lo <= v <= hi:
                return v
        except (TypeError, ValueError):
            pass
        return None

    live_mem = _LIVE_OBSERVED_USED.get((id(store), pid)) or {}
    bag_obs = live_mem.get("bag_used")
    if bag_obs is None:
        bag_obs = _opt_int_pref("bag_observed_used", 0, 200)
    stash_obs = live_mem.get("stash_used")
    if stash_obs is None:
        stash_obs = _opt_int_pref("stash_observed_used", 0, 10000)

    return {
        "profile_id": pid,
        "capacity": _int_pref("capacity", DEFAULT_STASH_CAPACITY, 1, 10000),
        "bag_capacity": _int_pref("bag_capacity", DEFAULT_BAG_CAPACITY, 4, 200),
        "bag_observed_used": bag_obs,
        "stash_observed_used": stash_obs,
        "target_free": _int_pref("target_free", DEFAULT_TARGET_FREE_SLOTS, 0, 10000),
        "protect_future_quests": _bool_pref("protect_future", True),
        "protect_high_value": _bool_pref("protect_high_value", False),
        "use_real_footprint": _bool_pref("use_footprint", False),
        "full_stacks_only": _bool_pref("full_stacks_only", False),
    }


def get_item_footprint_overrides(store) -> dict[str, int]:
    """Return user/catalog per-item grid cell overrides (e.g. ``{'eft_rig': 4, 'ID_Rifle': 2}``)."""
    raw = store.get(_FOOTPRINT_OVERRIDES_KEY, "")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return {}
        return {
            str(k): max(1, min(64, int(v)))
            for k, v in parsed.items()
            if str(k).strip() and isinstance(v, int) and not isinstance(v, bool)
        }
    except Exception:
        return {}


def set_item_footprint_override(store, item_id: str, cells: int | None) -> dict[str, int]:
    """Set or clear an explicit grid-cell footprint (`1..64`) for ``item_id``."""
    clean_id = (item_id or "").strip()
    if not clean_id:
        raise ValueError("item_id가 필요합니다.")
    cur = get_item_footprint_overrides(store)
    if cells is None:
        cur.pop(clean_id, None)
    else:
        if isinstance(cells, bool) or type(cells) is not int or not 1 <= cells <= 64:
            raise ValueError("아이템 칸 크기는 1~64 사이의 정수여야 합니다.")
        cur[clean_id] = cells
    with store.db:
        store.set(_FOOTPRINT_OVERRIDES_KEY, json.dumps(cur, ensure_ascii=False, separators=(",", ":")))
    return cur


def estimate_item_cells(
    category: str,
    item_id: str = "",
    *,
    use_real_footprint: bool = False,
    overrides: dict[str, int] | None = None,
) -> int:
    """Resolve grid cells occupied by 1 stack of ``item_id``."""
    if overrides and item_id in overrides:
        return max(1, int(overrides[item_id]))
    if not use_real_footprint:
        return 1
    return _CATEGORY_DEFAULT_CELLS.get(category or "", 1)


def save_stash_config(
    store,
    *,
    capacity: int | None = None,
    bag_capacity: int | None = None,
    target_free: int | None = None,
    protect_future_quests: bool | None = None,
    protect_high_value: bool | None = None,
    use_real_footprint: bool | None = None,
    full_stacks_only: bool | None = None,
    profile_id: int | None = None,
) -> dict[str, Any]:
    """Persist per-profile stash/bag capacity & cleanup preferences (never touches stock)."""
    pid = int(profile_id if profile_id is not None else store.active_profile_id)
    with store.db:
        if capacity is not None:
            if isinstance(capacity, bool) or type(capacity) is not int or not 1 <= capacity <= 10000:
                raise ValueError("창고 총 칸수는 1~10,000 사이의 정수로 입력하세요.")
            store.set(_cfg_key(pid, "capacity"), str(capacity))
        if bag_capacity is not None:
            if isinstance(bag_capacity, bool) or type(bag_capacity) is not int or not 4 <= bag_capacity <= 200:
                raise ValueError("가방 총 칸수는 4~200 사이의 정수로 입력하세요.")
            store.set(_cfg_key(pid, "bag_capacity"), str(bag_capacity))
        if target_free is not None:
            if isinstance(target_free, bool) or type(target_free) is not int or not 0 <= target_free <= 10000:
                raise ValueError("목표 여유 칸수는 0~10,000 사이의 정수로 입력하세요.")
            store.set(_cfg_key(pid, "target_free"), str(target_free))
        if protect_future_quests is not None:
            store.set(_cfg_key(pid, "protect_future"), "1" if protect_future_quests else "0")
        if protect_high_value is not None:
            store.set(_cfg_key(pid, "protect_high_value"), "1" if protect_high_value else "0")
        if use_real_footprint is not None:
            store.set(_cfg_key(pid, "use_footprint"), "1" if use_real_footprint else "0")
        if full_stacks_only is not None:
            store.set(_cfg_key(pid, "full_stacks_only"), "1" if full_stacks_only else "0")
    return get_stash_config(store, pid)


def record_observed_capacities(
    store,
    *,
    stash_capacity: int | None = None,
    stash_used: int | None = None,
    bag_capacity: int | None = None,
    bag_used: int | None = None,
    profile_id: int | None = None,
    persist_used: bool = True,
) -> dict[str, int | None]:
    """Idempotently persist auto-scanned stash/bag total & used slot counts (zero stock mutation).

    When ``persist_used=False`` (passive hover / 1Hz full-slot looting ticks), total capacities
    still persist to SQLite if changed, while rapidly fluctuating ``bag_used`` / ``stash_used``
    counts update in memory only — eliminating SQLite WAL commits and cross-thread cache reloads.
    """
    pid = int(profile_id if profile_id is not None else store.active_profile_id)
    cur = get_stash_config(store, pid)
    mem_key = (id(store), pid)
    mem_entry = _LIVE_OBSERVED_USED.get(mem_key)
    updates: dict[str, str] = {}
    if isinstance(stash_capacity, int) and not isinstance(stash_capacity, bool) and 30 <= stash_capacity <= 10000:
        if cur["capacity"] != stash_capacity:
            updates[_cfg_key(pid, "capacity")] = str(stash_capacity)
    if isinstance(stash_used, int) and not isinstance(stash_used, bool) and 0 <= stash_used <= 10000:
        if persist_used:
            if mem_entry is not None:
                mem_entry.pop("stash_used", None)
            if cur["stash_observed_used"] != stash_used or store.get(_cfg_key(pid, "stash_observed_used"), "") != str(stash_used):
                updates[_cfg_key(pid, "stash_observed_used")] = str(stash_used)
        else:
            if mem_entry is None:
                mem_entry = {}
                _LIVE_OBSERVED_USED[mem_key] = mem_entry
            mem_entry["stash_used"] = stash_used
    if isinstance(bag_capacity, int) and not isinstance(bag_capacity, bool) and 4 <= bag_capacity <= 200:
        if cur["bag_capacity"] != bag_capacity:
            updates[_cfg_key(pid, "bag_capacity")] = str(bag_capacity)
    if isinstance(bag_used, int) and not isinstance(bag_used, bool) and 0 <= bag_used <= 200:
        if persist_used:
            if mem_entry is not None:
                mem_entry.pop("bag_used", None)
            if cur["bag_observed_used"] != bag_used or store.get(_cfg_key(pid, "bag_observed_used"), "") != str(bag_used):
                updates[_cfg_key(pid, "bag_observed_used")] = str(bag_used)
        else:
            if mem_entry is None:
                mem_entry = {}
                _LIVE_OBSERVED_USED[mem_key] = mem_entry
            mem_entry["bag_used"] = bag_used
    if updates:
        with store.db:
            for k, v in updates.items():
                store.set(k, v)
    after = get_stash_config(store, pid)
    return {
        "stash_capacity": after["capacity"],
        "stash_used": after["stash_observed_used"],
        "bag_capacity": after["bag_capacity"],
        "bag_used": after["bag_observed_used"],
    }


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
    use_real_footprint: bool | None = None,
    full_stacks_only: bool | None = None,
    high_price: int = DEFAULT_PRICE,
) -> StashCleanupPlan:
    """Compute read-only stash space usage and lowest-value safe disposal candidates."""
    cfg = get_stash_config(store)
    cap = cfg["capacity"] if capacity is None else capacity
    tgt_free = cfg["target_free"] if target_free is None else target_free
    prot_future = cfg["protect_future_quests"] if protect_future_quests is None else bool(protect_future_quests)
    prot_high = cfg["protect_high_value"] if protect_high_value is None else bool(protect_high_value)
    real_fp = cfg["use_real_footprint"] if use_real_footprint is None else bool(use_real_footprint)
    only_full = cfg["full_stacks_only"] if full_stacks_only is None else bool(full_stacks_only)
    fp_overrides = get_item_footprint_overrides(store)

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

    # Per-stack freeable chunks: (tier, value_per_cell, stack_total_value, name_ko, item_id, units, cells_freed, is_partial)
    slot_chunks: list[tuple[int, float, int, str, str, int, int, bool]] = []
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
        cells_per_stack = estimate_item_cells(
            item["category"],
            iid,
            use_real_footprint=real_fp,
            overrides=fp_overrides,
        )
        occ_stacks = math.ceil(stash_qty / stack)
        occ_slots = occ_stacks * cells_per_stack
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

        # 2. Quantity-based protection (exact active + optional future quest + personal target + discovered skins)
        active_keep = dec.required_total if (dec.has_active_quest and dec.required_total is not None) else 0
        future_keep = dec.future_known_qty_sum if (prot_future and dec.future_known_qty_sum > 0) else 0
        cosmetic_keep = dec.cosmetic_required_qty if (dec.cosmetic_needed and dec.cosmetic_required_qty) else 0
        quest_keep = active_keep + future_keep
        personal_keep = dec.personal_target if (dec.personal_target is not None and dec.personal_target > 0) else 0
        needed_keep = max(quest_keep + cosmetic_keep, personal_keep)
        keep_qty = min(stash_qty, needed_keep)
        keep_stacks = math.ceil(keep_qty / stack) if keep_qty > 0 else 0
        keep_slots = keep_stacks * cells_per_stack
        freeable_stacks = max(0, occ_stacks - keep_stacks)
        tail = stash_qty % stack
        if only_full and stack > 1 and tail > 0 and freeable_stacks > 0:
            # Under full_stacks_only constraint, exclude the partial tail stack from disposal
            freeable_stacks = max(0, freeable_stacks - 1)
            keep_slots += cells_per_stack
        freeable_slots = freeable_stacks * cells_per_stack

        protected_slot_count += keep_slots
        if freeable_slots <= 0:
            reasons = []
            if active_keep > 0:
                reasons.append(f"진행 중 퀘스트 필요 {active_keep}개")
            if future_keep > 0:
                reasons.append(f"미래 퀘스트 예정 {future_keep}개")
            if cosmetic_keep > 0:
                reasons.append(f"외형(스킨) 재료 {cosmetic_keep}개")
            if personal_keep > 0 and personal_keep >= quest_keep:
                reasons.append(f"개인 목표 {personal_keep}개")
            if only_full and stack > 1 and tail > 0:
                reasons.append("완전 스택 제약(자투리 스택 제외)")
            elif stash_qty > keep_qty:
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
            "cells_per_stack": cells_per_stack,
        }

        rem_stacks = freeable_stacks
        if (not only_full) and tail > 0 and rem_stacks > 0:
            st_val = tail * unit_price
            slot_chunks.append(
                (tier, st_val / cells_per_stack, st_val, item["ko"], iid, tail, cells_per_stack, True)
            )
            rem_stacks -= 1
        for _ in range(rem_stacks):
            st_val = stack * unit_price
            slot_chunks.append(
                (tier, st_val / cells_per_stack, st_val, item["ko"], iid, stack, cells_per_stack, False)
            )

    # Sort chunks: non-supply/non-gear loot first, then lowest currency value per freed grid cell!
    slot_chunks.sort(key=lambda c: (c[0], c[1], c[3], 0 if c[7] else 1))

    effective_used = observed_used if observed_used is not None else registered_used_slots
    unreg_gap = (observed_used - registered_used_slots) if observed_used is not None else 0
    current_free = max(0, cap - effective_used)
    slots_to_free = max(0, tgt_free - current_free)

    def _merge_chunks(
        chunks: list[tuple[int, float, int, str, str, int, int, bool]]
    ) -> tuple[CleanupCandidate, ...]:
        acc: dict[str, list[int]] = {}  # iid -> [remove_qty, freed_slots, est_value]
        order: list[str] = []
        for _tier, _vpc, sval, _name, iid, units, c_freed, _partial in chunks:
            if iid not in acc:
                acc[iid] = [0, 0, 0]
                order.append(iid)
            acc[iid][0] += units
            acc[iid][1] += c_freed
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
                    cells_per_stack=m["cells_per_stack"],
                )
            )
        return tuple(out)

    selected_chunks: list[tuple[int, float, int, str, str, int, int, bool]] = []
    acc_freed = 0
    if slots_to_free > 0:
        for ch in slot_chunks:
            if acc_freed >= slots_to_free:
                break
            selected_chunks.append(ch)
            acc_freed += ch[6]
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

    bag_cap = int(cfg.get("bag_capacity", DEFAULT_BAG_CAPACITY))
    bag_obs = cfg.get("bag_observed_used")
    bag_free = max(0, bag_cap - bag_obs) if bag_obs is not None else None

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
        use_real_footprint=real_fp,
        full_stacks_only=only_full,
        bag_capacity=bag_cap,
        bag_observed_used=bag_obs,
        bag_free_slots=bag_free,
    )
