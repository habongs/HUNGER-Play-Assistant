"""v0.8.0 High-confidence stash & bag stock synchronization with scroll deduplication and undo.

Strict safety guarantees (AGENTS.md & roadmap):
  - Opt-in only: never mutates user stock without explicit confirmation or opt-in sync action
  - High-confidence only: excludes uncertain matches, low-confidence scores, occluded cells,
    capacity/symbol markers, and stackable items with unreadable quantities
  - Multi-page stash scroll deduplication: requires an unambiguous overlapping row match
    (>= 2 shared rows when scrolling) and refuses ambiguous merges to prevent double-counting
  - Unseen / occluded / unidentified items are NEVER reset to 0
  - Every commit writes profile-scoped `HA_InventoryChange` history via `inventory.apply()`
    with atomic transaction rollback and 1-click Undo (`inventory.undo()`)
  - Never touches locks, personal targets, quests, or profile settings
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
import re
from typing import Any
import uuid

from core.app_log import get_logger
import inventory
from quest_auto_sync import capture_window_region_bgr_fast
from core.win32_window import find_visible_game_window, get_active_window_bounds
from vision_v2 import HAS_OPENCV

_LOG = get_logger("auto_stock_sync")

if HAS_OPENCV:
    from vision_v2.engine import ScreenAnalysis, VisionV2Engine
else:
    ScreenAnalysis = Any  # type: ignore[misc,assignment]
    VisionV2Engine = None  # type: ignore[misc,assignment]


DEFAULT_MIN_CONFIDENCE = 0.86


@dataclass(frozen=True)
class GridRowCell:
    col: int
    empty: bool
    occluded: bool
    item_id: str | None
    uncertain: bool
    score: float
    source: str
    qty: int | None
    marker: str
    vhash: int = 0


@dataclass(frozen=True)
class SyncCandidateRow:
    item_id: str
    name_ko: str
    place: str
    before_qty: int | None
    observed_qty: int
    stack_count: int
    min_score: float
    changed: bool


@dataclass(frozen=True)
class StockSyncPreview:
    profile_id: int
    profile_tag: str
    place: str
    pages_merged: int
    total_visible_slots: int
    occupied_slots: int
    occluded_slots: int
    unidentified_slots: int
    held_items: tuple[tuple[str, str], ...]     # (item_id, reason)
    candidates: tuple[SyncCandidateRow, ...]
    draft: inventory.Preview | None
    note: str
    safe_pocket_candidates: tuple[SyncCandidateRow, ...] = ()
    safe_pocket_visible_slots: int = 0
    safe_pocket_occupied_slots: int = 0
    safe_pocket_occluded_slots: int = 0
    safe_pocket_unidentified_slots: int = 0
    safe_pocket_held_items: tuple[tuple[str, str], ...] = ()


def _extract_region_rows(
    analysis: ScreenAnalysis,
    region: str,
) -> tuple[list[tuple[GridRowCell, ...]], str]:
    """Extract ordered grid rows for a region ('stash' includes 'weapon_locker'; 'bag')."""
    if region == "stash":
        target_grid = next((g for g in analysis.grids if g.region == "stash"), None)
        if target_grid is None:
            target_grid = next((g for g in analysis.grids if g.region == "weapon_locker"), None)
    else:
        target_grid = next((g for g in analysis.grids if g.region == region), None)
    if target_grid is None or not target_grid.cells:
        return [], ""
    actual_region = target_grid.region

    id_by_xy = {
        (slot.cell.x, slot.cell.y): slot
        for slot in analysis.identified
        if slot.region == actual_region
    }
    by_row: dict[int, list[GridRowCell]] = defaultdict(list)
    for cell in target_grid.cells:
        slot = id_by_xy.get((cell.x, cell.y))
        if slot is not None:
            m = slot.match
            rc = GridRowCell(
                col=cell.col,
                empty=cell.empty,
                occluded=bool(cell.blocked or cell.occluded),
                item_id=m.item_id,
                uncertain=bool(m.uncertain),
                score=float(m.score),
                source=m.source,
                qty=cell.qty,
                marker=cell.marker,
                vhash=int(getattr(cell, "vhash", 0) or 0),
            )
        else:
            rc = GridRowCell(
                col=cell.col,
                empty=cell.empty,
                occluded=bool(cell.blocked or cell.occluded),
                item_id=None,
                uncertain=True,
                score=0.0,
                source="unknown",
                qty=cell.qty,
                marker=cell.marker,
                vhash=int(getattr(cell, "vhash", 0) or 0),
            )
        by_row[cell.row].append(rc)

    rows: list[tuple[GridRowCell, ...]] = []
    for r_idx in sorted(by_row):
        rows.append(tuple(sorted(by_row[r_idx], key=lambda c: c.col)))
    return rows, actual_region


def _vhash_similar(h1: int, h2: int, *, max_hamming: int = 10) -> bool:
    if not h1 or not h2:
        return False
    return int((int(h1) ^ int(h2)).bit_count()) <= max_hamming


def _cells_scroll_match(c1: GridRowCell, c2: GridRowCell) -> tuple[bool, bool]:
    """Return `(matched, strong_non_empty_match)` between two non-occluded cells across scroll frames."""
    if c1.empty and c2.empty:
        return True, False
    if c1.empty or c2.empty:
        return False, False
    qty_compatible = (c1.qty == c2.qty) or (c1.qty is None) or (c2.qty is None)
    if c1.item_id and c2.item_id:
        if c1.item_id == c2.item_id and qty_compatible:
            return True, True
        return False, False
    # One or both cells unlearned or borderline-uncertain: compare 64-bit central icon dHash if available!
    if c1.vhash and c2.vhash:
        if _vhash_similar(c1.vhash, c2.vhash) and qty_compatible:
            return True, True
        return False, False
    # Legacy synthetic fallback when vhash is absent (0)
    if c1.item_id is None and c2.item_id is None and c1.qty == c2.qty:
        return True, False
    return False, False


def _rows_compatible(r1: tuple[GridRowCell, ...], r2: tuple[GridRowCell, ...]) -> tuple[int, int]:
    """Return (matched_cells, comparable_cells) between two grid rows, skipping occluded cells."""
    by_c2 = {c.col: c for c in r2}
    matched = 0
    comparable = 0
    for c1 in r1:
        c2 = by_c2.get(c1.col)
        if c2 is None or c1.occluded or c2.occluded:
            continue
        comparable += 1
        ok_m, _ = _cells_scroll_match(c1, c2)
        if ok_m:
            matched += 1
    return matched, comparable


def merge_scrolled_rows(
    existing_rows: list[tuple[GridRowCell, ...]],
    new_rows: list[tuple[GridRowCell, ...]],
    *,
    min_overlap_rows: int = 2,
) -> tuple[bool, list[tuple[GridRowCell, ...]], str]:
    """Deduplicate and append a scrolled stash page using exact unambiguous row overlap.

    Returns (ok, merged_rows, message). Never appends when overlap is absent or ambiguous.
    """
    if not new_rows:
        return False, existing_rows, "새 화면에서 유효한 슬롯 행을 찾지 못했습니다."
    if not existing_rows:
        return True, list(new_rows), f"첫 페이지 {len(new_rows)}줄 등록됨."

    # Check exact or in-place-updated same page (zero vertical scroll)
    if len(existing_rows) >= len(new_rows):
        tail = existing_rows[-len(new_rows):]
        tot_m, tot_c = 0, 0
        tot_id_same = 0
        any_cell_updated = False
        refreshed_tail: list[tuple[GridRowCell, ...]] = []
        for a, b in zip(tail, new_rows):
            m, c = _rows_compatible(a, b)
            tot_m += m
            tot_c += c
            by_b = {cb.col: cb for cb in b}
            new_row_cells: list[GridRowCell] = []
            for ca in a:
                cb = by_b.get(ca.col)
                if cb is None:
                    new_row_cells.append(ca)
                    continue
                if not ca.occluded and not cb.occluded:
                    if (ca.empty and cb.empty) or (not ca.empty and not cb.empty and ca.item_id and ca.item_id == cb.item_id):
                        tot_id_same += 1
                if cb.occluded and not ca.occluded:
                    new_row_cells.append(ca)
                else:
                    if ca != cb:
                        any_cell_updated = True
                    new_row_cells.append(cb)
            refreshed_tail.append(tuple(new_row_cells))
        if tot_c >= 4 and (tot_m / tot_c >= 0.95 or tot_id_same / tot_c >= 0.95):
            if any_cell_updated:
                updated_all = list(existing_rows[:-len(new_rows)]) + refreshed_tail
                return True, updated_all, "이전 페이지와 동일한 위치의 수량·가림 갱신을 반영했습니다."
            return True, existing_rows, "이전 페이지와 동일한 화면입니다 (중복 생략)."

    max_k = min(len(existing_rows), len(new_rows))
    min_k = min(min_overlap_rows, max_k)
    valid_overlaps: list[tuple[int, float, int]] = []
    for k in range(min_k, max_k + 1):
        tot_m, tot_c, non_empty_m = 0, 0, 0
        for a, b in zip(existing_rows[-k:], new_rows[:k]):
            m, c = _rows_compatible(a, b)
            tot_m += m
            tot_c += c
            non_empty_m += sum(1 for cell in a if not cell.empty and not cell.occluded)
        if tot_c >= max(4, k * 3) and non_empty_m >= 1 and (tot_m / tot_c) >= 0.85:
            valid_overlaps.append((k, tot_m / tot_c, tot_c))

    # Fallback: unambiguous 1-row overlap when user scrolled almost a full page (or top/bottom clip left 1 shared row)
    # Requires >=6 comparable columns, >=2 strong non-empty item/vhash matches, >=90% agreement, and zero competing row in existing_rows!
    if len(valid_overlaps) == 0 and min_k >= 2 and len(existing_rows) >= 1 and len(new_rows) >= 1:
        r_last = existing_rows[-1]
        r_first = new_rows[0]
        m1, c1 = _rows_compatible(r_last, r_first)
        by_f = {c.col: c for c in r_first}
        strong_ne = sum(
            1
            for ca in r_last
            if (cb := by_f.get(ca.col)) is not None
            and not ca.occluded
            and not cb.occluded
            and _cells_scroll_match(ca, cb)[1]
        )
        if c1 >= 6 and strong_ne >= 2 and (m1 / c1) >= 0.90:
            competing = any(
                (mc := _rows_compatible(prev_r, r_first))[1] >= 4 and (mc[0] / mc[1]) >= 0.80
                for prev_r in existing_rows[:-1]
            )
            if not competing:
                valid_overlaps.append((1, m1 / c1, c1))

    if len(valid_overlaps) == 0:
        return (
            False,
            existing_rows,
            f"스크롤 겹침 구간을 찾지 못해 병합을 보류했습니다. 이전 화면의 마지막 줄이 1~2줄 이상 보이도록 조금 덜 스크롤해 F4를 눌러 주세요.",
        )
    if len(valid_overlaps) > 1:
        # Allow unique highest-ratio match only if clearly ahead, else abstain conservatively
        valid_overlaps.sort(key=lambda x: (-x[1], -x[0]))
        if valid_overlaps[0][1] - valid_overlaps[1][1] < 0.08:
            return (
                False,
                existing_rows,
                "스크롤 겹침 후보가 둘 이상이라 중복 합산 방지를 위해 병합을 보류했습니다.",
            )

    overlap_k = valid_overlaps[0][0]
    added = new_rows[overlap_k:]
    # Merge non-occluded / unclipped cells into overlapping rows when newly revealed on the scrolled page
    merged = list(existing_rows)
    for i in range(overlap_k):
        old_idx = len(existing_rows) - overlap_k + i
        old_by_c = {c.col: c for c in merged[old_idx]}
        for nc in new_rows[i]:
            oc = old_by_c.get(nc.col)
            if oc is None or (oc.occluded and not nc.occluded):
                old_by_c[nc.col] = nc
            elif not nc.occluded and not nc.empty:
                # Upgrade bottom-clipped cell (qty=None or lower confidence) with newly unclipped cell
                if (oc.qty is None and nc.qty is not None) or (oc.item_id is None and nc.item_id is not None):
                    old_by_c[nc.col] = nc
        merged[old_idx] = tuple(sorted(old_by_c.values(), key=lambda c: c.col))
    merged.extend(added)
    return True, merged, f"겹침 {overlap_k}줄 확인 · 신규 {len(added)}줄 병합 완료 (누적 {len(merged)}줄)."


class StashPageAccumulator:
    """Multi-page scrolled stash (일반 보관함 + 무기 보관함) & bag accumulator for deduplicated stock sync."""

    def __init__(self, place: str = "stash"):
        if place not in ("stash", "bag"):
            raise ValueError("place는 'stash' 또는 'bag'여야 합니다.")
        self.place = place
        self.rows: list[tuple[GridRowCell, ...]] = []
        self.rows_by_tab: dict[str, list[tuple[GridRowCell, ...]]] = {}
        self.safe_pocket_rows: list[tuple[GridRowCell, ...]] = []
        self.pages: int = 0

    def reset(self) -> None:
        self.rows = []
        self.rows_by_tab = {}
        self.safe_pocket_rows = []
        self.pages = 0

    def _rebuild_rows(self) -> None:
        combined: list[tuple[GridRowCell, ...]] = []
        for tab in ("stash", "weapon_locker", "bag"):
            combined.extend(self.rows_by_tab.get(tab, ()))
        self.rows = combined

    def add_analysis(self, analysis: ScreenAnalysis) -> tuple[bool, str]:
        page_rows, actual_region = _extract_region_rows(analysis, self.place)
        safe_rows: list[tuple[GridRowCell, ...]] = []
        if self.place == "bag":
            safe_rows, _ = _extract_region_rows(analysis, "safe_pocket")
        if not page_rows and not safe_rows:
            return False, f"현재 화면에서 '{self.place}' 영역 슬롯을 찾지 못했습니다."
        if self.place == "bag":
            # Ordinary bag & safe_pocket do not scroll vertically across pages; replace with latest clean snapshot.
            self.rows_by_tab["bag"] = list(page_rows)
            self.safe_pocket_rows = list(safe_rows)
            self._rebuild_rows()
            self.pages = 1
            bag_cnt = sum(len(r) for r in page_rows)
            safe_cnt = sum(len(r) for r in safe_rows)
            if safe_cnt > 0:
                return True, f"가방 {bag_cnt}칸 · 금고 {safe_cnt}칸 분석 완료."
            return True, f"가방 {bag_cnt}칸 분석 완료."
        existing = self.rows_by_tab.get(actual_region, [])
        ok, merged, msg = merge_scrolled_rows(existing, page_rows)
        if ok:
            self.rows_by_tab[actual_region] = merged
            self._rebuild_rows()
            self.pages += 1
            if actual_region == "weapon_locker":
                msg = f"[무기 보관함] {msg}"
        return ok, msg


def _aggregate_grid_rows(
    rows: list[tuple[GridRowCell, ...]],
    items_catalog: dict[str, Any],
    min_confidence: float,
) -> tuple[int, int, int, int, dict[str, list[tuple[int, float]]], dict[str, str]]:
    total_slots = 0
    occupied = 0
    occluded = 0
    unidentified = 0
    stacks_by_id: dict[str, list[tuple[int, float]]] = defaultdict(list)
    held_reasons: dict[str, str] = {}

    for row in rows:
        for cell in row:
            total_slots += 1
            if cell.occluded:
                occluded += 1
                continue
            if cell.empty:
                continue
            occupied += 1
            if not cell.item_id:
                unidentified += 1
                continue
            item = items_catalog.get(cell.item_id)
            if item is None:
                unidentified += 1
                continue
            if cell.uncertain:
                unidentified += 1
                held_reasons[cell.item_id] = f"불확실 슬롯 포함 ({cell.score:.2f}) — 과소 집계 방지를 위해 보류"
                continue

            is_confirmed_source = cell.source == "legacy_confirmed"
            if not is_confirmed_source and cell.score < min_confidence:
                held_reasons[cell.item_id] = f"신뢰도 부족 ({cell.score:.2f} < {min_confidence:.2f})"
                continue
            if cell.marker:
                held_reasons[cell.item_id] = f"특수 표식({cell.marker}) 포함 — 수동 확인"
                continue

            max_stack = max(1, int(item["stack"] or 1))
            if cell.qty is not None:
                qty = int(cell.qty)
                if qty < 1 or qty > max_stack:
                    held_reasons[cell.item_id] = f"슬롯 수량 상한 초과 ({qty} > 최대 {max_stack}) — 판독 보류"
                    continue
            elif max_stack == 1:
                # Non-stackable 1-unit items (weapons/armor/keys/recipes) never render a stack digit.
                qty = 1
            else:
                held_reasons[cell.item_id] = "스택 수량 미판독 — 과소 집계 방지를 위해 보류"
                continue

            stacks_by_id[cell.item_id].append((qty, cell.score))
    return total_slots, occupied, occluded, unidentified, stacks_by_id, held_reasons


def build_stock_sync_preview(
    store,
    rows: list[tuple[GridRowCell, ...]],
    *,
    place: str = "stash",
    pages_merged: int = 1,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    source: str = "screen",
    safe_pocket_rows: list[tuple[GridRowCell, ...]] | None = None,
) -> StockSyncPreview:
    """Aggregate high-confidence multi-stack totals without touching DB or zeroing unseen items."""
    if place not in ("stash", "bag"):
        raise ValueError("place는 'stash' 또는 'bag'여야 합니다.")
    cache = store._rec_cache
    cache.ensure_loaded()
    prior_map = inventory._observed(store, place)

    total_slots, occupied, occluded, unidentified, stacks_by_id, held_reasons = _aggregate_grid_rows(
        rows, cache.items, min_confidence
    )

    candidates: list[SyncCandidateRow] = []
    entries: list[inventory.Entry] = []
    has_partial_coverage = (occluded > 0 or unidentified > 0)

    for iid in sorted(stacks_by_id):
        if iid in held_reasons:
            continue
        item = cache.items[iid]
        stack_list = stacks_by_id[iid]
        obs_qty = sum(q for q, _ in stack_list)
        min_sc = min(sc for _, sc in stack_list)
        before_q = prior_map.get(iid, (None, None))[0]
        if has_partial_coverage and before_q is not None and obs_qty < before_q:
            held_reasons[iid] = (
                f"화면 가림/미인식 칸 존재로 수량 감소 보류 (최소 {obs_qty}개 확인 · 기존 {before_q}개 유지)"
            )
            continue
        changed = before_q != obs_qty
        candidates.append(
            SyncCandidateRow(
                item_id=iid,
                name_ko=item["ko"],
                place=place,
                before_qty=before_q,
                observed_qty=obs_qty,
                stack_count=len(stack_list),
                min_score=round(min_sc, 3),
                changed=changed,
            )
        )
        entries.append(
            inventory.Entry(
                text=f"{item['ko']} x{obs_qty}",
                candidates=(iid,),
                item_id=iid,
                qty=obs_qty,
                reason=f"고신뢰 슬롯 합산 ({len(stack_list)}칸 · 최소신뢰 {min_sc:.2f})",
                corrected=False,
            )
        )

    # Ordinary bag does not scroll vertically across pages: when the entire bag grid is cleanly visible
    # (total_slots >= 1, 0 occluded, 0 unidentified, 0 held), any previously recorded bag item absent from the bag
    # (e.g. moved into safe_pocket or stash!) transitions cleanly to 0 so it is never double-counted.
    if place == "bag" and total_slots >= 1 and not has_partial_coverage and not held_reasons:
        for iid, (prev_q, _prev_seen) in sorted(prior_map.items()):
            if prev_q is not None and int(prev_q) > 0 and iid not in stacks_by_id:
                item = cache.items.get(iid)
                if item is None:
                    continue
                name_ko = item["ko"]
                candidates.append(
                    SyncCandidateRow(
                        item_id=iid,
                        name_ko=name_ko,
                        place="bag",
                        before_qty=int(prev_q),
                        observed_qty=0,
                        stack_count=0,
                        min_score=1.0,
                        changed=True,
                    )
                )
                entries.append(
                    inventory.Entry(
                        text=f"{name_ko} x0",
                        candidates=(iid,),
                        item_id=iid,
                        qty=0,
                        reason="비가림 전체 가방 확인 (현재 가방 슬롯 부재 → 0개)",
                        corrected=False,
                    )
                )

    draft = (
        inventory.Preview(
            place=place,
            source=source,
            catalog=inventory._catalog(store),
            prior=prior_map,
            entries=entries,
            profile_id=store.active_profile_id,
        )
        if entries
        else None
    )

    safe_candidates: list[SyncCandidateRow] = []
    safe_total = 0
    safe_occupied = 0
    safe_occluded = 0
    safe_unidentified = 0
    safe_held: dict[str, str] = {}
    if place == "bag" and safe_pocket_rows:
        (
            safe_total,
            safe_occupied,
            safe_occluded,
            safe_unidentified,
            safe_stacks,
            safe_held,
        ) = _aggregate_grid_rows(safe_pocket_rows, cache.items, min_confidence)
        prior_safe = store.safe_pocket_map() if hasattr(store, "safe_pocket_map") else {}
        has_partial_safe = (safe_occluded > 0 or safe_unidentified > 0)
        for iid in sorted(safe_stacks):
            if iid in safe_held:
                continue
            item = cache.items[iid]
            stack_list = safe_stacks[iid]
            obs_sq = sum(q for q, _ in stack_list)
            min_sc = min(sc for _, sc in stack_list)
            before_sq = prior_safe.get(iid)
            if has_partial_safe and before_sq is not None and obs_sq < before_sq:
                safe_held[iid] = (
                    f"금고 가림/미인식 칸 존재로 수량 감소 보류 (최소 {obs_sq}개 확인 · 기존 {before_sq}개 유지)"
                )
                continue
            safe_candidates.append(
                SyncCandidateRow(
                    item_id=iid,
                    name_ko=item["ko"],
                    place="safe_pocket",
                    before_qty=before_sq,
                    observed_qty=obs_sq,
                    stack_count=len(stack_list),
                    min_score=round(min_sc, 3),
                    changed=(before_sq != obs_sq),
                )
            )
        # Safe pocket does not scroll: when every safe slot is cleanly visible (0 occluded, 0 unidentified, 0 held),
        # any previously recorded safe-pocket item no longer inside the safe pocket transitions cleanly to 0.
        if safe_total >= 1 and not has_partial_safe and not safe_held:
            for iid, prev_sq in sorted(prior_safe.items()):
                if prev_sq > 0 and iid not in safe_stacks:
                    item = cache.items.get(iid)
                    name_ko = item["ko"] if item is not None else iid
                    safe_candidates.append(
                        SyncCandidateRow(
                            item_id=iid,
                            name_ko=name_ko,
                            place="safe_pocket",
                            before_qty=int(prev_sq),
                            observed_qty=0,
                            stack_count=0,
                            min_score=1.0,
                            changed=True,
                        )
                    )

    changed_cnt = sum(1 for c in candidates if c.changed)
    safe_changed_cnt = sum(1 for c in safe_candidates if c.changed)
    place_ko = "창고" if place == "stash" else "가방"
    parts = [
        f"[{cache.profile_tag}] {place_ko} {pages_merged}페이지 분석: "
        f"고신뢰 {len(candidates)}종 (변경 {changed_cnt}종)"
    ]
    if safe_total > 0:
        parts.append(f"금고 {safe_total}칸 · 고신뢰 {len(safe_candidates)}종 (변경 {safe_changed_cnt}종)")
    if held_reasons or safe_held:
        parts.append(f"보류 {len(held_reasons) + len(safe_held)}종")
    if occluded or unidentified or safe_occluded or safe_unidentified:
        parts.append(
            f"가림 {occluded + safe_occluded}칸 · 미인식 {unidentified + safe_unidentified}칸은 기존 재고 유지"
        )

    if place == "bag":
        try:
            store._preview_safe_snapshot = (
                int(cache.profile_id),
                int(store.db.total_changes),
                {c.item_id: int(c.observed_qty) for c in safe_candidates},
            )
        except Exception:
            pass

    return StockSyncPreview(
        profile_id=cache.profile_id,
        profile_tag=cache.profile_tag,
        place=place,
        pages_merged=pages_merged,
        total_visible_slots=total_slots,
        occupied_slots=occupied,
        occluded_slots=occluded,
        unidentified_slots=unidentified,
        held_items=tuple(sorted(held_reasons.items())),
        candidates=tuple(candidates),
        draft=draft,
        note=" · ".join(parts),
        safe_pocket_candidates=tuple(safe_candidates),
        safe_pocket_visible_slots=safe_total,
        safe_pocket_occupied_slots=safe_occupied,
        safe_pocket_occluded_slots=safe_occluded,
        safe_pocket_unidentified_slots=safe_unidentified,
        safe_pocket_held_items=tuple(sorted(safe_held.items())),
    )


def commit_stock_sync(store, sync_preview: StockSyncPreview) -> int:
    """Atomically apply high-confidence stock totals (+ safe_pocket when present) with full LIFO Undo."""
    has_main = bool(sync_preview.draft is not None and sync_preview.candidates)
    has_safe = bool(sync_preview.safe_pocket_candidates)
    if not has_main and not has_safe:
        return 0
    if sync_preview.profile_id != store.active_profile_id:
        raise ValueError("캐릭터 프로필이 변경되어 이전 동기화 미리보기를 적용할 수 없습니다.")
    pid = int(store.active_profile_id)
    cur_safe = dict(store.safe_pocket_map(pid)) if hasattr(store, "safe_pocket_map") else {}
    if has_safe:
        for sc in sync_preview.safe_pocket_candidates:
            if cur_safe.get(sc.item_id) != sc.before_qty:
                raise ValueError("미리보기 후 금고 재고가 바뀌었습니다. 다시 스캔하세요.")

    changed_main = 0
    batch_id = ""
    if has_main:
        changed_main = inventory.apply(store, sync_preview.draft, automatic=False)
        if changed_main > 0:
            rows_b = inventory.last_batch(store, pid)
            if rows_b:
                batch_id = inventory._logical_batch_prefix(str(rows_b[0]["batch"]))

    changed_safe = 0
    if has_safe and hasattr(store, "_safe_pocket_key"):
        after_safe = dict(cur_safe)
        for sc in sync_preview.safe_pocket_candidates:
            if sc.observed_qty <= 0:
                if sc.item_id in after_safe:
                    after_safe.pop(sc.item_id, None)
                    changed_safe += 1
            else:
                if after_safe.get(sc.item_id) != int(sc.observed_qty):
                    after_safe[sc.item_id] = int(sc.observed_qty)
                    changed_safe += 1
        if changed_safe > 0:
            if not batch_id:
                batch_id = f"safe_only::{uuid.uuid4().hex}"
            inv_max_rid = inventory.current_unundone_max_rowid(store, pid)
            with store.db:
                store.set(
                    store._safe_pocket_key(pid),
                    json.dumps(after_safe, ensure_ascii=False, separators=(",", ":")),
                )
                inventory.append_safe_pocket_log(
                    store,
                    batch=batch_id,
                    place=sync_preview.place,
                    before_map=cur_safe,
                    after_map=after_safe,
                    changed=changed_safe,
                    inv_max_rowid=inv_max_rid,
                    raid_id=None,
                    profile_id=pid,
                )
            store.invalidate_caches()

    total_changed = int(changed_main) + int(changed_safe)
    _LOG.info(
        "Stock sync committed: profile=%d place=%s pages=%d candidates=%d safe=%d changed=%d",
        sync_preview.profile_id, sync_preview.place, sync_preview.pages_merged,
        len(sync_preview.candidates), len(sync_preview.safe_pocket_candidates), total_changed,
    )
    return total_changed


def _rollback_safe_entry_in_tx(store, pid: int, entries: list[dict], idx: int) -> int:
    entry = entries[idx]
    before_safe = dict(entry.get("before") or {})
    restored_safe = int(entry.get("changed", 0) or 0)
    raid_id = entry.get("raid_id")
    entry["undone"] = True
    store.set(
        store._safe_pocket_key(pid),
        json.dumps(before_safe, ensure_ascii=False, separators=(",", ":")),
    )
    inventory.save_safe_pocket_log(store, entries, pid)
    if raid_id is not None:
        store.db.execute("DELETE FROM HA_raids WHERE id=? AND profile_id=?", (int(raid_id), pid))
    store.set(f"triage.last_settlement.p{pid}.v1", "{}")
    return restored_safe


def undo_last_stock_sync(store) -> tuple[str, int]:
    """Undo the most recent profile-scoped inventory/safe_pocket/settlement batch in strict LIFO order."""
    pid = int(store.active_profile_id)
    rows = inventory.last_batch(store, pid)
    safe_hit = inventory.latest_active_safe_pocket_entry(store, pid) if hasattr(store, "_safe_pocket_key") else None

    if not rows and safe_hit is None:
        raise ValueError("되돌릴 최근 재고 동기화 기록이 없습니다.")

    inv_batch = inventory._logical_batch_prefix(str(rows[0]["batch"])) if rows else ""
    inv_max_rid = max(int(r["_rowid"]) for r in rows) if rows else 0

    if safe_hit is not None:
        s_idx, s_entry, s_entries = safe_hit
        s_batch = str(s_entry.get("batch", "") or "")
        s_rid = int(s_entry.get("inv_max_rowid", 0) or 0)

        # Case A: Paired atomic batch (e.g. bag+safe sync or Escape/Death raid settlement)
        if rows and s_batch == inv_batch:
            cur_safe = dict(store.safe_pocket_map(pid))
            if cur_safe != dict(s_entry.get("after") or {}):
                raise ValueError("동기화 후 금고 재고가 수정되어 되돌리기를 취소했습니다.")
            place = str(rows[0]["place"])
            restored = int(inventory.undo(store, inv_batch))
            with store.db:
                restored += _rollback_safe_entry_in_tx(store, pid, s_entries, s_idx)
            store.invalidate_caches()
            _LOG.info("Stock sync undone (paired): profile=%d place=%s batch=%s restored=%d", pid, place, inv_batch, restored)
            return place, int(restored)

        # Case B: Safe-pocket-only operation occurred AFTER the latest HA_InventoryChange batch (or no inv rows exist)
        if not rows or s_rid >= inv_max_rid:
            cur_safe = dict(store.safe_pocket_map(pid))
            if cur_safe != dict(s_entry.get("after") or {}):
                raise ValueError("동기화 후 금고 재고가 수정되어 되돌리기를 취소했습니다.")
            with store.db:
                restored_safe = max(1, _rollback_safe_entry_in_tx(store, pid, s_entries, s_idx))
            store.invalidate_caches()
            _LOG.info("Stock sync undone (safe_pocket LIFO): profile=%d batch=%s restored=%d", pid, s_batch, restored_safe)
            return "safe_pocket", int(restored_safe)

    # Case C: Latest HA_InventoryChange batch is newer than any safe_pocket change -> undo only HA_InventoryChange!
    place = str(rows[0]["place"])
    restored = int(inventory.undo(store, inv_batch))
    _LOG.info("Stock sync undone: profile=%d place=%s batch=%s restored=%d", pid, place, inv_batch, restored)
    return place, int(restored)


def capture_live_inventory_bgr(
    *,
    target=None,
    window_provider=None,
    capture_fn=None,
    allow_visible_non_foreground: bool = False,
    avoid_rect: tuple[int, int, int, int] | None = None,
) -> tuple[Any | None, str]:
    """Worker-thread-safe BitBlt capture of the HUNGER window (ZERO SQLite calls)."""
    if not HAS_OPENCV:
        return None, "OpenCV(cv2)가 설치되지 않아 화면 슬롯 분석을 실행할 수 없습니다."
    require_fg = True
    if window_provider is not None:
        win_info = window_provider()
    else:
        win_info = get_active_window_bounds(target)
        if win_info is None and allow_visible_non_foreground:
            vis = find_visible_game_window(target, avoid_rect=avoid_rect)
            if vis is None:
                return None, "화면에 표시된 HUNGER 게임 창을 찾지 못했습니다. 게임을 창모드/전체 창모드로 띄운 뒤 다시 시도하세요."
            if vis[2]:
                return None, "OVERLAPPED"
            win_info = (vis[0], vis[1])
            require_fg = False
    if win_info is None:
        return None, "HUNGER 게임 창이 활성 상태일 때만 스캔할 수 있습니다."
    hwnd, bounds = win_info
    cap = capture_fn or capture_window_region_bgr_fast
    if cap is capture_window_region_bgr_fast:
        bgr = cap(bounds, expected_hwnd=hwnd, require_foreground=require_fg)
    else:
        bgr = cap(bounds, expected_hwnd=hwnd)
    if bgr is None:
        return None, "화면 캡처 중 대상 창 상태가 바뀌어 중단했습니다."
    return bgr, f"캡처 완료 ({bounds[2]}x{bounds[3]})"


def capture_and_analyze_live_inventory(
    store,
    *,
    target=None,
    high_price: int = 1000,
    window_provider=None,
    capture_fn=None,
    engine=None,
    allow_visible_non_foreground: bool = False,
    avoid_rect: tuple[int, int, int, int] | None = None,
) -> tuple[ScreenAnalysis | None, str]:
    """One-shot capture & OpenCV ScreenAnalysis for live stash/bag stock sync."""
    bgr, cap_msg = capture_live_inventory_bgr(
        target=target,
        window_provider=window_provider,
        capture_fn=capture_fn,
        allow_visible_non_foreground=allow_visible_non_foreground,
        avoid_rect=avoid_rect,
    )
    if bgr is None:
        if cap_msg == "OVERLAPPED":
            return None, "어시스턴트 창이 HUNGER 창을 가리고 있습니다. 게임 창을 보이게 둔 뒤 다시 시도하세요."
        return None, cap_msg
    eng = engine or VisionV2Engine(store, high_price=high_price, allow_ocr_fallback=False)
    eng.library.reload()
    analysis = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=False)
    _LOG.info(
        "Live inventory analyzed: screen=%s slots=%d identified=%d occluded=%d elapsed=%.1fms",
        analysis.screen_type, analysis.total_slots, len(analysis.identified),
        analysis.occluded_slots, analysis.elapsed_ms,
    )
    caps = extract_inventory_capacities(bgr, analysis, run_header_ocr=True)
    if any(v is not None for v in caps.values()):
        from stash_planner import record_observed_capacities

        record_observed_capacities(
            store,
            stash_capacity=caps["stash_capacity"],
            stash_used=caps["stash_used"],
            bag_capacity=caps["bag_capacity"],
            bag_used=caps["bag_used"],
        )
    return analysis, f"화면 유형: {analysis.screen_type} ({analysis.elapsed_ms:.0f}ms)"


_CAP_RATIO_RE = re.compile(r"(?<!\d)(\d{1,4})\s*/\s*(\d{1,4})(?!\d)")


def _parse_capacity_ratio(text: str, *, min_cap: int, max_cap: int) -> tuple[int, int] | None:
    """Parse an 'used/total' inventory capacity ratio (e.g. '3/24', '105/114', '132/144')."""
    if not text:
        return None
    for m in _CAP_RATIO_RE.finditer(text):
        used = int(m.group(1))
        total = int(m.group(2))
        if min_cap <= total <= max_cap and 0 <= used <= total:
            return used, total
    return None


def extract_inventory_capacities(
    bgr: Any | None,
    analysis: ScreenAnalysis | None,
    *,
    run_header_ocr: bool = False,
) -> dict[str, int | None]:
    """Extract live bag capacity/used and stash capacity/used from ScreenAnalysis (+ optional header OCR).

    - When ``run_header_ocr=False`` (zero OCR, <0.1ms): reads clean unobstructed bag grid slot count
      directly from ``analysis.grids`` (adapts dynamically to 18 -> 24 -> 29+ bag upgrades!).
    - When ``run_header_ocr=True`` (one-shot F4/API scan, off Tk thread): also OCRs the stash
      '용량 N/M' header box and the '아이템 · N/M' bag header strip so scrolled/upgraded capacities
      (e.g. 132/144 stash, 3/24 bag) are captured accurately even when tooltips partially cover slots.
    """
    out: dict[str, int | None] = {
        "stash_capacity": None,
        "stash_used": None,
        "bag_capacity": None,
        "bag_used": None,
        "safe_pocket_capacity": None,
        "safe_pocket_used": None,
    }
    bag_grid = None
    safe_grid = None
    stype = ""
    if analysis is not None:
        stype = str(getattr(analysis, "screen_type", "") or "")
        bag_grid = next((g for g in getattr(analysis, "grids", ()) if g.region == "bag"), None)
        if bag_grid is not None and len(bag_grid.cells) >= 4:
            total_b = len(bag_grid.cells)
            occ_b = sum(1 for c in bag_grid.cells if c.blocked or c.occluded)
            used_b = sum(1 for c in bag_grid.cells if not c.empty and not c.blocked and not c.occluded)
            if occ_b == 0 and 4 <= total_b <= 200:
                out["bag_capacity"] = total_b
                out["bag_used"] = used_b
        safe_grid = next((g for g in getattr(analysis, "grids", ()) if g.region == "safe_pocket"), None)
        if safe_grid is not None and len(safe_grid.cells) >= 1:
            total_s = len(safe_grid.cells)
            occ_s = sum(1 for c in safe_grid.cells if c.blocked or c.occluded)
            used_s = sum(1 for c in safe_grid.cells if not c.empty and not c.blocked and not c.occluded)
            if occ_s == 0 and 1 <= total_s <= 16:
                out["safe_pocket_capacity"] = total_s
                out["safe_pocket_used"] = used_s

    if not run_header_ocr or bgr is None or getattr(bgr, "size", 0) == 0:
        return out

    try:
        import numpy as np
        from core import vision_ops as cv2
        from games.hunger.growth_ocr import _ocr_crop_simple

        h, w = bgr.shape[:2]
        # 1. Stash capacity pill ('용량... 93/114', '191/193', '22/30') — white box with black ASCII digits!
        if stype in ("stash_split", "weapon_locker") and w >= 800 and h >= 500:
            min_c = 10 if stype == "weapon_locker" else 30
            max_c = 180 if stype == "weapon_locker" else 600
            sx0, sx1 = int(w * 0.34), int(w * 0.50)
            sy0, sy1 = int(h * 0.10), int(h * 0.21)
            scrop = bgr[sy0:sy1, sx0:sx1]
            if scrop.size > 0:
                sgray = cv2.cvtColor(scrop, cv2.COLOR_BGR2GRAY)
                wm = (sgray >= 185).astype(np.uint8) * 255
                n_lbl, _lbl, stats, _ = cv2.connectedComponentsWithStats(wm, connectivity=8)
                best_i = (
                    max(range(1, n_lbl), key=lambda i: int(stats[i, cv2.CC_STAT_AREA]))
                    if n_lbl > 1
                    else 0
                )
                if best_i > 0 and int(stats[best_i, cv2.CC_STAT_AREA]) >= 400:
                    # Isolate largest white CC (excludes adjacent '+' button cross) and bleach 1px perimeter
                    # so outer box borders ('|22/30|' -> '122/301', '191/193|' -> '191/1931') never become '1'!
                    px = int(stats[best_i, cv2.CC_STAT_LEFT])
                    py = int(stats[best_i, cv2.CC_STAT_TOP])
                    pw = int(stats[best_i, cv2.CC_STAT_WIDTH])
                    ph = int(stats[best_i, cv2.CC_STAT_HEIGHT])
                    inner = scrop[py:py + ph, px:px + pw].copy()
                    if inner.shape[0] >= 6 and inner.shape[1] >= 6:
                        inner[0, :] = 255
                        inner[-1, :] = 255
                        inner[:, 0] = 255
                        inner[:, -1] = 255
                    pill = cv2.copyMakeBorder(
                        inner, 16, 16, 24, 24, cv2.BORDER_CONSTANT, value=(255, 255, 255)
                    )
                else:
                    pill = scrop
                slines = _ocr_crop_simple(pill, scale=3, invert=False, language="en")
                ratio = _parse_capacity_ratio(" ".join(slines), min_cap=min_c, max_cap=max_c)
                if ratio is None:
                    slines2 = _ocr_crop_simple(pill, scale=2, invert=False, language="en")
                    ratio = _parse_capacity_ratio(" ".join(slines2), min_cap=min_c, max_cap=max_c)
                if ratio is None:
                    slines3 = _ocr_crop_simple(scrop, scale=2, invert=False, language="en")
                    ratio = _parse_capacity_ratio(" ".join(slines3), min_cap=min_c, max_cap=max_c)
                if ratio is not None:
                    out["stash_used"], out["stash_capacity"] = ratio

        # 2. Bag capacity header ('아이템 · 1/18', '3/24', '26/26') right above bag grid (English OCR avoids Hanja!)
        if stype in ("stash_split", "standalone_inventory", "field_container", "shop") and w >= 800 and h >= 500:
            if bag_grid is not None and bag_grid.origin:
                gx, gy = int(bag_grid.origin[0]), int(bag_grid.origin[1])
                bx0 = max(0, gx - 20)
                bx1 = min(w, gx + max(320, int(w * 0.20)))
                by0 = max(0, gy - max(48, int(h * 0.055)))
                by1 = max(by0 + 16, gy - 4)
            elif stype == "standalone_inventory":
                bx0, bx1 = int(w * 0.02), int(w * 0.26)
                by0, by1 = int(h * 0.09), int(h * 0.18)
            else:
                bx0, bx1 = int(w * 0.50), int(w * 0.74)
                by0, by1 = int(h * 0.42), int(h * 0.58)
            bcrop = bgr[by0:by1, bx0:bx1]
            if bcrop.size > 0:
                blines = _ocr_crop_simple(bcrop, scale=3, invert=True, language="en")
                ratio_b = _parse_capacity_ratio(" ".join(blines), min_cap=4, max_cap=200)
                if ratio_b is None:
                    blines2 = _ocr_crop_simple(bcrop, scale=3, invert=False, language="en")
                    ratio_b = _parse_capacity_ratio(" ".join(blines2), min_cap=4, max_cap=200)
                if ratio_b is not None:
                    out["bag_used"], out["bag_capacity"] = ratio_b
    except Exception:
        _LOG.debug("Header capacity OCR skipped", exc_info=True)
    return out
