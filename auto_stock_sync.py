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
from typing import Any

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
            )
        by_row[cell.row].append(rc)

    rows: list[tuple[GridRowCell, ...]] = []
    for r_idx in sorted(by_row):
        rows.append(tuple(sorted(by_row[r_idx], key=lambda c: c.col)))
    return rows, actual_region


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
        if c1.empty and c2.empty:
            matched += 1
        elif not c1.empty and not c2.empty:
            if c1.item_id and c2.item_id and c1.item_id == c2.item_id and c1.qty == c2.qty:
                matched += 1
            elif c1.item_id is None and c2.item_id is None and c1.qty == c2.qty:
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

    # Check exact identical page (zero scroll)
    if len(existing_rows) >= len(new_rows):
        tail = existing_rows[-len(new_rows):]
        tot_m, tot_c = 0, 0
        for a, b in zip(tail, new_rows):
            m, c = _rows_compatible(a, b)
            tot_m += m
            tot_c += c
        if tot_c >= 4 and tot_m / tot_c >= 0.95:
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
        if tot_c >= max(4, k * 3) and non_empty_m >= 1 and (tot_m / tot_c) >= 0.90:
            valid_overlaps.append((k, tot_m / tot_c, tot_c))

    if len(valid_overlaps) == 0:
        return (
            False,
            existing_rows,
            f"스크롤 겹침 구간({min_k}줄 이상 일치)을 찾지 못해 병합을 보류했습니다. 이전 화면과 2줄 이상 겹치게 스크롤하세요.",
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
    # Merge non-occluded cells into overlapping rows when newly revealed
    merged = list(existing_rows)
    for i in range(overlap_k):
        old_idx = len(existing_rows) - overlap_k + i
        old_by_c = {c.col: c for c in merged[old_idx]}
        for nc in new_rows[i]:
            oc = old_by_c.get(nc.col)
            if oc is None or (oc.occluded and not nc.occluded):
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
        self.pages: int = 0

    def reset(self) -> None:
        self.rows = []
        self.rows_by_tab = {}
        self.pages = 0

    def _rebuild_rows(self) -> None:
        combined: list[tuple[GridRowCell, ...]] = []
        for tab in ("stash", "weapon_locker", "bag"):
            combined.extend(self.rows_by_tab.get(tab, ()))
        self.rows = combined

    def add_analysis(self, analysis: ScreenAnalysis) -> tuple[bool, str]:
        page_rows, actual_region = _extract_region_rows(analysis, self.place)
        if not page_rows:
            return False, f"현재 화면에서 '{self.place}' 영역 슬롯을 찾지 못했습니다."
        if self.place == "bag":
            # Ordinary bag does not scroll vertically across pages; replace with latest clean snapshot.
            self.rows_by_tab["bag"] = list(page_rows)
            self._rebuild_rows()
            self.pages = 1
            return True, f"가방 {sum(len(r) for r in page_rows)}칸 분석 완료."
        existing = self.rows_by_tab.get(actual_region, [])
        ok, merged, msg = merge_scrolled_rows(existing, page_rows)
        if ok:
            self.rows_by_tab[actual_region] = merged
            self._rebuild_rows()
            self.pages += 1
            if actual_region == "weapon_locker":
                msg = f"[무기 보관함] {msg}"
        return ok, msg


def build_stock_sync_preview(
    store,
    rows: list[tuple[GridRowCell, ...]],
    *,
    place: str = "stash",
    pages_merged: int = 1,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    source: str = "screen",
) -> StockSyncPreview:
    """Aggregate high-confidence multi-stack totals without touching DB or zeroing unseen items."""
    if place not in ("stash", "bag"):
        raise ValueError("place는 'stash' 또는 'bag'여야 합니다.")
    cache = store._rec_cache
    cache.ensure_loaded()
    prior_map = inventory._observed(store, place)

    total_slots = 0
    occupied = 0
    occluded = 0
    unidentified = 0

    # Per item_id: accumulate clean stack quantities OR mark held on any ambiguous/unreadable stack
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
            if not cell.item_id or cell.uncertain:
                unidentified += 1
                continue
            item = cache.items.get(cell.item_id)
            if item is None:
                unidentified += 1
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
            elif max_stack == 1:
                # Non-stackable 1-unit items (weapons/armor/keys/recipes) never render a stack digit.
                qty = 1
            else:
                held_reasons[cell.item_id] = "스택 수량 미판독 — 과소 집계 방지를 위해 보류"
                continue

            stacks_by_id[cell.item_id].append((qty, cell.score))

    candidates: list[SyncCandidateRow] = []
    entries: list[inventory.Entry] = []

    for iid in sorted(stacks_by_id):
        if iid in held_reasons:
            continue
        item = cache.items[iid]
        stack_list = stacks_by_id[iid]
        obs_qty = sum(q for q, _ in stack_list)
        min_sc = min(sc for _, sc in stack_list)
        before_q = prior_map.get(iid, (None, None))[0]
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

    changed_cnt = sum(1 for c in candidates if c.changed)
    place_ko = "창고" if place == "stash" else "가방"
    parts = [
        f"[{cache.profile_tag}] {place_ko} {pages_merged}페이지 분석: "
        f"고신뢰 {len(candidates)}종 (변경 {changed_cnt}종)"
    ]
    if held_reasons:
        parts.append(f"보류 {len(held_reasons)}종")
    if occluded or unidentified:
        parts.append(f"가림 {occluded}칸 · 미인식 {unidentified}칸은 기존 재고 유지")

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
    )


def commit_stock_sync(store, sync_preview: StockSyncPreview) -> int:
    """Atomically apply high-confidence stock totals via `inventory.apply` (full Undo supported)."""
    if sync_preview.draft is None or not sync_preview.candidates:
        return 0
    if sync_preview.profile_id != store.active_profile_id:
        raise ValueError("캐릭터 프로필이 변경되어 이전 동기화 미리보기를 적용할 수 없습니다.")
    changed = inventory.apply(store, sync_preview.draft, automatic=False)
    _LOG.info(
        "Stock sync committed: profile=%d place=%s pages=%d candidates=%d changed=%d",
        sync_preview.profile_id, sync_preview.place, sync_preview.pages_merged,
        len(sync_preview.candidates), changed,
    )
    return changed


def undo_last_stock_sync(store) -> tuple[str, int]:
    """Undo the most recent profile-scoped inventory sync batch cleanly."""
    rows = inventory.last_batch(store)
    if not rows:
        raise ValueError("되돌릴 최근 재고 동기화 기록이 없습니다.")
    batch = str(rows[0]["batch"])
    place = str(rows[0]["place"])
    restored = inventory.undo(store, batch)
    _LOG.info("Stock sync undone: profile=%d place=%s batch=%s restored=%d", store.active_profile_id, place, batch, restored)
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
    return analysis, f"화면 유형: {analysis.screen_type} ({analysis.elapsed_ms:.0f}ms)"
