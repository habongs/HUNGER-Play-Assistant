"""Read-only, per-item hints for hover outline, overlay cards, and full-slot diagnostics.

Delegates 100% of recommendation logic to the shared recommendation engine
(`recommendation.evaluate_item`) so Store, Planner, Hover, Bag Swap, and
Full-Slot Diagnostics always agree on the active character's priorities.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from recommendation import COLORS, DEFAULT_PRICE, LEGEND, evaluate_item
from valuation import plan_bag


_BAG_FULL_RE = re.compile(r"화면 가방\s+(\d+)\s*/\s*(\d+)\s*칸")

_PROTECTED_BAG_CATEGORIES: frozenset[str] = frozenset({
    "Keys",
    "Maps",
    "Quest",
    "Money",
    "Bags",
    "Weapons",
    "Armor",
    "Medicine",
    "Food",
    "Drink",
    "Ammunition",
    "ArmorPatches",
})


@dataclass(frozen=True)
class Hint:
    color: str
    title: str
    detail: str
    kind: str


@dataclass(frozen=True)
class _SafeDropCandidate:
    item_id: str
    name: str
    qty: int
    unit_price: int
    slot_val: int
    row: int
    col: int


def _is_bag_item_protected(dec, category: str) -> bool:
    """Return True if an item currently in the player's bag must NEVER be suggested for dropping."""
    if category in _PROTECTED_BAG_CATEGORIES:
        return True
    if category == "Recipes" and not bool(getattr(dec, "recipe_known", False)):
        return True
    if dec.do_not_dispose:
        return True
    en_low = str(getattr(dec, "name_en", "") or "").lower()
    if any(tok in en_low for tok in (" bar", "bolt of ", "cloth", "scrap metal")):
        return True
    if getattr(dec, "advice_detail", "") == "현재 번역 매핑 미확정":
        return True
    if dec.has_active_quest or dec.quest_uncertain:
        return True
    if dec.locked or (dec.personal_target and dec.personal_target > 0):
        return True
    if dec.future_quests:
        return True
    if dec.cosmetic_needed:
        return True
    if dec.profession_material or dec.profession_next_tier:
        return True
    return False


def _incoming_keep_reason(dec, category: str, *, live_bag_qty: int = 0) -> str:
    """Classify non-monetary must-keep priority for a hovered loot item outside the bag.

    Strictly grants forced swap priority ONLY when remaining required quantity > 0!
    """
    if dec.has_active_quest:
        if dec.quest_uncertain or dec.kind == "quest_ready":
            return ""
        if dec.additional_needed is not None:
            return "퀘스트" if dec.additional_needed > 0 else ""
        if dec.required_total is not None and live_bag_qty >= dec.required_total:
            return ""
        return "퀘스트"
    if category in ("Keys", "Maps", "Quest"):
        return "열쇠/특수"
    if category == "Recipes" and not bool(getattr(dec, "recipe_known", False)):
        return "미습득도안"
    if dec.cosmetic_needed:
        return "외형재료"
    if dec.profession_material:
        return "내직업"
    if dec.locked:
        return "보관목표"
    if dec.personal_target and dec.personal_target > 0:
        if dec.total_known_qty is None or dec.total_known_qty < dec.personal_target:
            return "보관목표"
        return ""
    if dec.future_quests:
        if dec.future_additional_needed is None or dec.future_additional_needed > 0:
            return "미래퀘"
        return ""
    return ""


def _build_live_drop_candidates(
    store,
    cells: list[dict[str, Any]],
    *,
    high_price: int = DEFAULT_PRICE,
) -> tuple[list[_SafeDropCandidate], bool]:
    """Evaluate visible/freshly-restored live bag cells and return (safe_drop_slots, has_unverified_stack)."""
    eval_cache: dict[str, tuple[Any, str, str, int]] = {}
    candidates: list[_SafeDropCandidate] = []
    has_unverified_stack = False
    for ce in cells:
        if ce.get("empty") or ce.get("blocked") or ce.get("occluded") or ce.get("is_wide"):
            continue
        if ce.get("uncertain"):
            has_unverified_stack = True
            continue
        # Never dispose a cell restored from a stale (>8s) occluded snapshot!
        if ce.get("restored_from_clean") and float(ce.get("clean_age_sec", 0.0) or 0.0) > 8.0:
            has_unverified_stack = True
            continue
        iid = str(ce.get("item_id") or "").strip()
        if not iid:
            continue
        cached = eval_cache.get(iid)
        if cached is None:
            row = store.db.execute(
                "SELECT ko, en, category, stack FROM items WHERE id=? AND active=1",
                (iid,),
            ).fetchone()
            if row is None:
                continue
            try:
                dec = evaluate_item(store, iid, high_price)
            except Exception:
                continue
            name = str(row["ko"] or row["en"] or iid)
            cat = str(row["category"] or "")
            item_stack = max(1, int(row["stack"] or 1))
            cached = (dec, name, cat, item_stack)
            eval_cache[iid] = cached
        dec, name, cat, item_stack = cached
        if _is_bag_item_protected(dec, cat):
            continue
        eff_unit = dec.effective_unit_price
        if eff_unit is None or eff_unit < 0:
            continue
        q_raw = ce.get("qty")
        if isinstance(q_raw, int) and q_raw >= 1:
            if q_raw > item_stack:
                has_unverified_stack = True
                continue
            qty = int(q_raw)
        elif item_stack == 1:
            qty = 1
        else:
            # Never assume qty=1 on a stackable item whose stack count is unknown!
            has_unverified_stack = True
            continue
        r_idx = int(ce.get("row", 0) or 0)
        c_idx = int(ce.get("col", 0) or 0)
        candidates.append(
            _SafeDropCandidate(
                item_id=iid,
                name=name,
                qty=qty,
                unit_price=int(eff_unit),
                slot_val=int(eff_unit) * qty,
                row=r_idx,
                col=c_idx,
            )
        )
    candidates.sort(key=lambda s: (s.slot_val, s.unit_price, s.row, s.col))
    return candidates, has_unverified_stack


def _live_bag_advice_line(
    store,
    item_id: str,
    qty: int,
    live_bag_state: dict[str, Any],
    *,
    bag_note_is_full: bool = False,
    hovering_in_bag: bool = False,
    hovered_bag_rc: tuple[int, int] | None = None,
    hovering_in_safe_pocket: bool = False,
    hover_is_wide: bool = False,
    high_price: int = DEFAULT_PRICE,
) -> str:
    if hovering_in_safe_pocket:
        return "🔒 금고 보호 슬롯: 사망 시에도 보존됨 (처분·교체 대상 제외)"
    row = store.db.execute(
        "SELECT ko, en, category, stack FROM items WHERE id=? AND active=1",
        (item_id,),
    ).fetchone()
    if row is None:
        return ""
    hover_cat = str(row["category"] or "")
    max_stack = max(1, int(row["stack"] or 1))
    cells = list(live_bag_state.get("cells") or ())
    safe_cells = list(live_bag_state.get("safe_pocket_cells") or ())
    unknown_occ = int(live_bag_state.get("unknown_occluded", 0) or 0)
    safe_unknown_occ = int(live_bag_state.get("safe_pocket_unknown_occluded", 0) or 0)
    free_slots = int(live_bag_state.get("free_slots", 0) or 0)
    is_full = bool(live_bag_state.get("is_full")) or (bag_note_is_full and free_slots == 0)

    has_any_unidentified = any(
        not ce.get("empty") and not ce.get("blocked") and not ce.get("occluded") and (ce.get("uncertain") or not ce.get("item_id"))
        for ce in cells
    )
    live_same_qty = sum(
        int(ce.get("qty") or 1)
        for ce in cells
        if not ce.get("empty") and not ce.get("blocked") and not ce.get("occluded") and str(ce.get("item_id") or "") == item_id
    )
    has_live_safe_grid = "safe_pocket_cells" in live_bag_state
    live_safe_same_qty = (
        sum(
            int(ce.get("qty") or 1)
            for ce in safe_cells
            if not ce.get("empty") and not ce.get("blocked") and not ce.get("occluded") and str(ce.get("item_id") or "") == item_id
        )
        if has_live_safe_grid and safe_unknown_occ == 0
        else None
    )
    clean_live_observation = bool(unknown_occ == 0 and not has_any_unidentified)
    try:
        if clean_live_observation:
            hover_dec = evaluate_item(
                store,
                item_id,
                high_price,
                bag_override=live_same_qty,
                safe_pocket_override=live_safe_same_qty,
            )
        else:
            hover_dec = evaluate_item(store, item_id, high_price)
    except Exception:
        return ""

    if hovering_in_bag:
        if not is_full:
            return ""
        safe_slots, has_unverified = _build_live_drop_candidates(store, cells, high_price=high_price)
        if not safe_slots:
            return "버리기 보류 · 가방 수량/가림 칸 재확인 필요" if has_unverified else ""
        worst = safe_slots[0]
        if _is_bag_item_protected(hover_dec, hover_cat):
            return f"버리기 보류(보호됨) · 1순위 처분: [{worst.name} ×{worst.qty} ({worst.slot_val:,}동)]"
        hover_unit = hover_dec.effective_unit_price
        hover_val = (int(hover_unit) * qty) if (hover_unit is not None and hover_unit >= 0) else None
        is_worst_cell = (
            (hovered_bag_rc is not None and (worst.row, worst.col) == hovered_bag_rc)
            or (worst.item_id == item_id and hover_val is not None and hover_val <= worst.slot_val)
        )
        if is_worst_cell:
            val_txt = f"{hover_val:,}동" if hover_val is not None else f"{worst.slot_val:,}동"
            return f"버리기 1순위: 가방 내 최저가 처분 후보 ({val_txt})"
        return f"버리기 보류: 최저가 [{worst.name} ×{worst.qty} ({worst.slot_val:,}동)] 먼저 비우기"

    # Context: Hovering an item OUTSIDE the bag (chest / corpse / shop / stash)
    if hover_dec.quest_uncertain:
        return "교체 보류 · 퀘스트 요구 수량 확인 필요"
    need_slots = 2 if hover_is_wide else 1
    if unknown_occ > 0:
        return "교체 보류 · 가린 가방 칸을 먼저 확인하세요"
    need_clear = max(0, need_slots - (0 if bag_note_is_full else free_slots))
    if need_clear <= 0:
        return ""

    # Check if an unobstructed empty safe-pocket ('금고') slot can secure a 1x1 priority/valuable item directly!
    safe_free = int(live_bag_state.get("safe_pocket_free_slots", 0) or 0)
    if not hover_is_wide and safe_free >= 1:
        live_same_for_safe = sum(
            int(ce.get("qty") or 1)
            for ce in cells
            if not ce.get("empty") and not ce.get("blocked") and str(ce.get("item_id") or "") == item_id
        )
        safe_keep = _incoming_keep_reason(hover_dec, hover_cat, live_bag_qty=live_same_for_safe)
        if safe_keep or hover_dec.kind == "valuable":
            tag_label = safe_keep or "고가"
            return f"🔒 금고 빈칸 보관 가능 ({tag_label} · 사망 시 보존 · 가방 비울 필요 없음)"

    # Check if the incoming stack merges directly into an existing partial stack in the bag without needing a free slot!
    if not hover_is_wide and max_stack > 1:
        merge_cap = 0
        for ce in cells:
            if ce.get("empty") or ce.get("blocked") or ce.get("occluded") or ce.get("uncertain"):
                continue
            if str(ce.get("item_id") or "") == item_id:
                c_qty = ce.get("qty")
                if isinstance(c_qty, int) and 1 <= c_qty < max_stack:
                    merge_cap += (max_stack - c_qty)
        if merge_cap >= qty:
            return "묶음 합치기 가능: 가방 내 기존 묶음에 바로 추가 가능 (비울 필요 없음)"

    safe_slots, has_unverified = _build_live_drop_candidates(store, cells, high_price=high_price)
    if has_unverified and len(safe_slots) < need_clear:
        return "교체 보류 · 가방 내 묶음 수량 미확인 칸 존재"
    if len(safe_slots) < need_clear:
        keep_tag = _incoming_keep_reason(hover_dec, hover_cat, live_bag_qty=live_same_qty)
        if keep_tag:
            return f"가방 가득 참({keep_tag}): 가방 내 자동 처분 가능한 일반 슬롯 없음"
        return ""

    picked = safe_slots[:need_clear]
    drop_desc = " + ".join(f"{s.name} ×{s.qty}" for s in picked)
    drop_val = sum(s.slot_val for s in picked)

    keep_tag = _incoming_keep_reason(hover_dec, hover_cat, live_bag_qty=live_same_qty)
    if keep_tag == "퀘스트":
        if has_unverified:
            return "교체 보류 · 가방 내 묶음 수량 미확인 칸을 먼저 확인하세요"
        loss_s = f" · 손실 {drop_val:,}동" if drop_val > 0 else ""
        return f"교체 추천(퀘스트): [{drop_desc}] 비우고 확보{loss_s}"
    if keep_tag:
        if has_unverified:
            return "교체 보류 · 가방 내 묶음 수량 미확인 칸을 먼저 확인하세요"
        return f"교체 추천({keep_tag}): [{drop_desc}] ({drop_val:,}동) 비우고 확보"

    hover_unit = hover_dec.effective_unit_price
    if hover_unit is None or hover_unit < 0:
        return ""
    eff_take = min(qty, max_stack * need_slots)
    hover_val = int(hover_unit) * eff_take
    if hover_val > drop_val:
        if has_unverified:
            return "교체 보류 · 가방 내 묶음 수량 미확인 칸을 먼저 확인하세요"
        gain = hover_val - drop_val
        return f"교체 추천: [{drop_desc}] 비우고 획득 (+{gain:,}동)"
    return f"패스 권장: 가방 최저가 [{drop_desc} ({drop_val:,}동)] 이하"


def full_bag_swap_line(
    store,
    item_id: str,
    bag_note: str,
    stack_qty: int | None = None,
    *,
    live_bag_state: dict[str, Any] | None = None,
    hovering_in_bag: bool = False,
    hovered_bag_rc: tuple[int, int] | None = None,
    hovering_in_safe_pocket: bool = False,
    hover_is_wide: bool = False,
    high_price: int = DEFAULT_PRICE,
) -> str:
    """Return a concise 1-line safe swap / drop / pass verdict when on-screen bag is full (read-only)."""
    if hovering_in_safe_pocket:
        return "🔒 금고 보호 슬롯: 사망 시에도 보존됨 (처분·교체 대상 제외)"
    qty = max(1, int(stack_qty)) if (stack_qty and int(stack_qty) > 0) else 1
    m = _BAG_FULL_RE.search(bag_note or "")
    bag_note_is_full = bool(m and int(m.group(2)) > 0 and int(m.group(1)) >= int(m.group(2)))

    if live_bag_state is not None and live_bag_state.get("cells") is not None:
        # Live observed bag state is authoritative; NEVER fall through to stale SQLite bag stock!
        return _live_bag_advice_line(
            store,
            item_id,
            qty,
            live_bag_state,
            bag_note_is_full=bag_note_is_full,
            hovering_in_bag=hovering_in_bag,
            hovered_bag_rc=hovered_bag_rc,
            hovering_in_safe_pocket=hovering_in_safe_pocket,
            hover_is_wide=hover_is_wide,
            high_price=high_price,
        )

    if not bag_note_is_full:
        return ""
    try:
        plan = plan_bag(store, item_id, qty, 0)
    except Exception:
        return ""
    if not plan.swaps:
        return ""
    sw = plan.swaps[0]
    if plan.quest_priority:
        loss_s = f" · 손실 {plan.expected_loss:,}동" if plan.expected_loss > 0 else ""
        return f"교체 추천(퀘스트): [{sw.name} ×{sw.quantity}] 비우고 확보{loss_s}"
    if plan.gain > 0:
        return f"교체 추천: [{sw.name} ×{sw.quantity}] 비우고 획득 (+{plan.gain:,}동)"
    return ""


def evaluate(store, item_id, high_price=DEFAULT_PRICE) -> Hint:
    """Evaluate active character priority hint without modifying any DB state."""
    decision = evaluate_item(store, item_id, high_price)
    return Hint(
        color=decision.color,
        title=decision.card_title,
        detail=decision.card_detail,
        kind=decision.kind,
    )
