"""One bounded tooltip request per deliberate mouse pause, plus one delayed retry."""

from concurrent.futures import CancelledError
from dataclasses import replace
from datetime import datetime, timezone
import queue
import re
import threading
import time

from core.app_log import get_logger
from core.currency import format_currency
from core.game_spec import GameSpec, get_active_game_spec
from core.inventory_mirror import (
    SHARED_INVENTORY_MIRROR,
    locate_slot_in_live_bag,
    locate_slot_in_live_safe_pocket,
)
from core.shop_passive_reader import SHARED_SHOP_TRACKER
from core.window_match import is_valid_slot_rect
from hover_target import capture_box, contains
from loot_hint import evaluate, full_bag_swap_line
from tooltip_icons import resolve_hover

_LOG = get_logger("hover")


DWELL = 0.32
RETRY = 0.30
JITTER = 5
VISIBLE = 10.0
WATCH_INTERVAL = 0.45
PROBE_RECHECK = 0.10
PROBLEMS = {
    "frame": "창이나 마우스가 움직여 인식을 멈췄습니다. 칸 중앙에서 잠시 멈춰 주세요.",
    "panel": "커서 옆에 툴팁이 보이지 않습니다. 칸 중앙으로 옮겨 이름이 뜰 때까지 기다려 주세요.",
    "multiple": "툴팁이 여럿 겹쳐 있습니다. 비교 창을 닫고 다시 올려 주세요.",
    "clipped": "툴팁이 잘렸습니다. 칸과 툴팁 전체가 보이도록 위치를 조정해 주세요.",
    "slot": "툴팁은 찾았지만 커서 아래 강조 칸을 확인하지 못했습니다. 아이템 칸의 중앙에 올려 주세요.",
    "title": "강조 칸은 찾았지만 제목을 읽지 못했습니다. 툴팁을 가리는 창을 치워 주세요.",
    "name": "읽은 이름과 일치하는 현재 품목이 없습니다. 아이템 DB와 한글패치를 확인해 주세요.",
    "ambiguous": "이름에 맞는 품목이 여럿이라 추천을 보류했습니다. 슬롯 분석에서 ID를 확인해 주세요.",
    "conflict": "기억한 그림과 제목이 충돌합니다. 슬롯 분석에서 연결한 ID를 확인해 주세요.",
}


def valid_slot(sample, slot, *, allow_scaled=False, spec: GameSpec | None = None):
    active = spec or get_active_game_spec()
    return is_valid_slot_rect(slot, sample.bounds, sample.point, active.vision, allow_scaled=allow_scaled)


def _safe_str(obj, attr, default=""):
    val = getattr(obj, attr, default)
    return val if isinstance(val, str) else default


def _safe_num(obj, attr, default=None):
    val = getattr(obj, attr, default)
    return round(float(val), 4) if isinstance(val, (int, float)) and not isinstance(val, bool) else default


def _safe_int(obj, attr, default=None):
    val = getattr(obj, attr, default)
    return val if type(val) is int else default


def _compose_top(store, item_id, bag, stack_qty, *, spec: GameSpec | None = None):
    if type(stack_qty) is not int or not 1 <= stack_qty <= 9999:
        return bag
    active = spec or get_active_game_spec()
    row = store.db.execute("SELECT price FROM items WHERE id=?", (item_id,)).fetchone()
    price = row["price"] if row else None
    total_cost = f" (기준가 {format_currency(price * stack_qty, active.currency)})" if price is not None else ""
    if bag and f"현재 칸 {stack_qty}개" in bag:
        return bag.replace(f"현재 칸 {stack_qty}개", f"현재 칸 {stack_qty}개{total_cost}", 1)
    stack_note = f"현재 묶음 ×{stack_qty}{total_cost}"
    return f"{bag} · {stack_note}" if bag else stack_note


def _problem_text(reason, raw_line=""):
    label = " ".join(raw_line.split())[:40] if raw_line else ""
    if label and reason == "name":
        return f"읽은 이름 '{label}'과 일치하는 현재 품목이 없습니다. 아이템 DB와 한글패치를 확인해 주세요."
    if label and reason == "ambiguous":
        return f"읽은 이름 '{label}'에 맞는 품목이 여럿이라 추천을 보류했습니다. 슬롯 분석에서 ID를 확인해 주세요."
    return PROBLEMS.get(reason, PROBLEMS["panel"])


class Session:
    """Only the worker touches pixels. All UI and SQLite operations run on Tk's thread."""

    def __init__(self, store, target, factory, border, price, status):
        self.store, self.target, self.factory = store, target, factory
        self.border, self.price, self.status = border, price, status
        self.worker = self.pending = self.anchor = self.slot = self.slot_icon = None
        self.slot_qty_sig = None
        self._active_item_meta: tuple[str, int | None, str, int | None] | None = None
        self.probe_pending = None
        self.probe_suspect = False
        self.probe_stats = {"checks": 0, "unavailable": 0, "mismatches": 0, "refreshes": 0}
        self.next_probe = 0.0
        self.closed = False
        self.displayed = False
        self.generation = 0
        self.identities = set()
        self.last_problem = ""
        self.last_diag = None

    def _hide(self):
        if self.displayed:
            self.displayed = False
            self.border.hide()

    def dismiss_instant(self):
        """Immediately hide visible hover card/border (e.g., Tab/Esc) while keeping warm worker armed."""
        self.generation += 1
        self._hide()
        self.slot = self.slot_icon = self.slot_qty_sig = self.anchor = None
        self._active_item_meta = None
        self.pending = None
        self.probe_pending = None

    def _reset(self):
        self.generation += 1
        self._hide()
        self.slot = self.slot_icon = self.slot_qty_sig = self.anchor = None
        self._active_item_meta = None
        self.probe_pending = None
        if self.worker:
            self.worker.close()
            self.worker = self.pending = None

    def close(self):
        self.closed = True
        self._reset()

    def _record_diag(self, *, ok, reason, request, retry, slot=None, lines=None, alt="",
                     stack_qty=None, bag_note="", item_id=None,
                     legacy_learned=False, opencv_learned=False, learn_reason="",
                     total_ms=None):
        wkr = self.worker
        selected_engine = _safe_str(wkr, "selected_engine", "legacy") or "legacy"
        executed_engine = _safe_str(wkr, "executed_engine", selected_engine) or selected_engine
        ocr_ms = _safe_num(wkr, "ocr_ms", 0.0)
        if total_ms is None:
            total_ms = _safe_num(wkr, "total_ms", 0.0)
        prof_tag = ""
        prof_id = getattr(self.store, "active_profile_id", 1)
        if hasattr(self.store, "profiles"):
            try:
                prof_tag = self.store.profiles.active().display_tag
            except Exception:
                prof_tag = ""
        self.last_diag = {
            "version": "0.7.0",
            "ts_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "profile_id": prof_id,
            "profile_tag": prof_tag,
            "ok": ok,
            "reason": reason,
            "retry": bool(retry),
            "selected_engine": selected_engine,
            "executed_engine": executed_engine,
            "ocr_ms": round(ocr_ms, 2) if ocr_ms is not None else 0.0,
            "total_ms": round(total_ms, 2) if total_ms is not None else 0.0,
            "match_confidence": _safe_num(wkr, "match_confidence", None),
            "match_source": _safe_str(wkr, "match_source", ""),
            "legacy_icon_learned": bool(legacy_learned),
            "opencv_template_learned": bool(opencv_learned),
            "learn_status_reason": learn_reason or "",
            "bag_total_slots": _safe_int(wkr, "bag_total_slots", None),
            "bag_occluded_slots": _safe_int(wkr, "bag_occluded_slots", None),
            "screen_type": _safe_str(wkr, "screen_type", "unknown") or "unknown",
            "point": list(request.point),
            "bounds": list(request.bounds),
            "region": list(capture_box(request, retry)),
            "slot": list(slot) if slot else None,
            "lines": list(lines) if lines else [],
            "alt": alt or "",
            "stack_qty": stack_qty if type(stack_qty) is int else None,
            "bag_note": bag_note or "",
            "item_id": item_id,
            "visible_sec": VISIBLE,
            "session_probes": self.probe_stats,
        }
        _LOG.info(
            "Hover %s: engine=%s/%s item=%s reason=%s retry=%s lines=%s ocr=%.1fms total=%.1fms learn=%s",
            "OK" if ok else "MISS",
            selected_engine,
            executed_engine,
            item_id or "-",
            reason,
            bool(retry),
            (list(lines)[:2] if lines else []),
            float(ocr_ms or 0.0),
            float(total_ms or 0.0),
            learn_reason or "-",
        )

    def _submit(self, sample):
        # The thread never holds a Tk object, a database connection or a work backlog.
        worker, result = self.worker, queue.SimpleQueue()
        retry = sample is not None and self.tries > 1
        started = time.perf_counter()
        epoch = getattr(self.store, "profile_epoch", 0)
        self.pending = (self.generation, epoch, sample, retry, started, result)

        def run():
            try:
                if sample is None:
                    worker.prepare()
                    result.put(None)
                else:
                    result.put(worker.read(capture_box(sample, retry), hwnd=sample.hwnd, point=sample.point,
                                           bounds=sample.bounds, retry=retry))
            except Exception as exc:
                result.put(exc)

        threading.Thread(target=run, daemon=True).start()

    def _miss(self, reason, now, raw_line=""):
        skip_empty_retry = bool(
            reason == "panel" and getattr(self.worker, "no_highlight_near_cursor", False)
        )
        if self.tries == 1 and reason not in ("conflict", "ambiguous") and not skip_empty_retry:
            self.due = now + RETRY
        else:
            self.last_problem = _problem_text(reason, raw_line)
            self.status(self.last_problem)

    def _receive(self, current, now):
        generation, epoch, request, retry, started, result = self.pending
        try:
            value = result.get_nowait()
        except queue.Empty:
            return
        self.pending = None
        if generation != self.generation or epoch != getattr(self.store, "profile_epoch", 0):
            return
        if isinstance(value, CancelledError):
            return
        if isinstance(value, Exception):
            raise value
        if request is None:
            return
        if not value:
            reason = self.worker.last_reason or "panel"
            elapsed = (time.perf_counter() - started) * 1000.0
            self._record_diag(ok=False, reason=reason, request=request, retry=retry,
                              learn_reason=f"skipped:{reason}", total_ms=elapsed)
            self._miss(reason, now)
            return
        lines, icon, slot = value
        allow_scaled = _safe_str(self.worker, "executed_engine", "") in ("opencv_v2", "opencv_icon_first")
        if not valid_slot(request, slot, allow_scaled=allow_scaled) or not valid_slot(current, slot, allow_scaled=allow_scaled):
            elapsed = (time.perf_counter() - started) * 1000.0
            self._record_diag(ok=False, reason="slot", request=request, retry=retry, slot=slot, lines=lines,
                              learn_reason="skipped:invalid_slot", total_ms=elapsed)
            self._miss("slot", now)
            return
        alt = self.worker.alternative
        stack_qty = getattr(self.worker, "stack_qty", None)
        if type(stack_qty) is not int or not 1 <= stack_qty <= 9999:
            stack_qty = None
        visual_id = getattr(self.worker, "visual_match_id", None)
        fast_item_id = getattr(self.worker, "_icon_first_item_id", None)
        if bool(getattr(self.worker, "icon_first_skipped_ocr", False)) and isinstance(fast_item_id, str) and fast_item_id:
            from tooltip_icons import resolve_icon_first_hover

            item_id, reason = resolve_icon_first_hover(self.store, icon, fast_item_id)
        else:
            item_id, reason = resolve_hover(
                self.store, icon, lines, alt, allow_fuzzy=retry, visual_item_id=visual_id,
            )
        if not item_id:
            elapsed = (time.perf_counter() - started) * 1000.0
            self._record_diag(ok=False, reason=reason, request=request, retry=retry,
                              slot=slot, lines=lines, alt=alt, stack_qty=stack_qty,
                              learn_reason=f"held:{reason}", total_ms=elapsed)
            self._miss(reason, now, lines[0] if lines else "")
            return
        hint = evaluate(self.store, item_id, self.price)
        self.last_problem = ""
        legacy_learned = bool(icon is not None and reason == "")
        opencv_learned = False
        learn_reason = ""
        can_learn_wide = bool(
            slot[2] != slot[3]
            and reason == "dim"
            and getattr(self.worker, "can_learn_v2", False) is True
            and callable(getattr(self.worker, "learn_confirmed", None))
        )
        if reason != "" and not can_learn_wide:
            learn_reason = "held:wide_slot" if (slot[2] != slot[3] and reason == "dim") else f"held:{reason}"
        elif getattr(self.worker, "can_learn_v2", False) is True and callable(getattr(self.worker, "learn_confirmed", None)):
            try:
                out = self.worker.learn_confirmed(item_id)
                if isinstance(out, tuple) and len(out) == 2:
                    opencv_learned, learn_reason = bool(out[0]), str(out[1])
                else:
                    opencv_learned = bool(out)
                    learn_reason = "learned" if opencv_learned else "skipped"
            except Exception as exc:
                opencv_learned = False
                learn_reason = f"error:{type(exc).__name__}"
        else:
            learn_reason = "legacy_engine_only"
        if reason == "spelling":
            hint = replace(hint, title=f"{hint.title} (표기 추정)")
        bag = self.worker.bag_note
        live_bag = SHARED_INVENTORY_MIRROR.get_live_bag_state(
            profile_id=getattr(self.store, "active_profile_id", None)
        )
        if not bag and live_bag is not None and int(live_bag.get("unknown_occluded", 0) or 0) == 0:
            bag = f"화면 가방 {live_bag['used_slots']}/{live_bag['total_slots']}칸"
        # Auto-record live observed bag capacity (e.g. 18 -> 24 -> 29 slots) when unobstructed
        try:
            b_tot = _safe_int(self.worker, "bag_total_slots", None)
            b_occ = _safe_int(self.worker, "bag_occluded_slots", None)
            if (b_tot is None or b_tot < 4) and live_bag is not None and int(live_bag.get("unknown_occluded", 0) or 0) == 0:
                b_tot = int(live_bag["total_slots"])
                b_occ = 0
            if b_tot is not None and 4 <= b_tot <= 200 and (b_occ is None or b_occ == 0):
                m_bag = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})\s*칸", bag or "")
                b_used = int(m_bag.group(1)) if m_bag and int(m_bag.group(2)) == b_tot else None
                from stash_planner import record_observed_capacities

                record_observed_capacities(
                    self.store, bag_capacity=b_tot, bag_used=b_used, persist_used=False
                )
        except Exception:
            pass
        SHARED_SHOP_TRACKER.drain_to_store(self.store, now=now)
        price_row = self.store.db.execute("SELECT price FROM items WHERE id=?", (item_id,)).fetchone()
        base_price = int(price_row["price"]) if (price_row and price_row["price"] is not None) else None
        in_bag, bag_rc = locate_slot_in_live_bag(live_bag, slot, getattr(current, "bounds", None))
        in_safe, _safe_rc = locate_slot_in_live_safe_pocket(live_bag, slot, getattr(current, "bounds", None))
        hover_is_wide = bool(slot[2] >= int(max(1, slot[3]) * 1.45))
        top_line = _compose_top(self.store, item_id, bag, stack_qty)
        swap_line = full_bag_swap_line(
            self.store,
            item_id,
            bag,
            stack_qty,
            live_bag_state=live_bag,
            hovering_in_bag=in_bag,
            hovered_bag_rc=bag_rc,
            hovering_in_safe_pocket=in_safe,
            hover_is_wide=hover_is_wide,
            high_price=self.price,
        )
        shop_line = SHARED_SHOP_TRACKER.format_item_shop_line(self.store, item_id, base_price, now=now)
        extra_prefix = "\n".join(s for s in (swap_line, shop_line, top_line) if s)
        if extra_prefix:
            hint = replace(hint, detail=f"{extra_prefix}\n{hint.detail}")
        self._active_item_meta = (item_id, base_price, bag or "", stack_qty)
        SHARED_SHOP_TRACKER.schedule_hover_probe(
            hwnd=getattr(current, "hwnd", None),
            bounds=getattr(current, "bounds", None),
            slot=slot,
            item_id=item_id,
            base_price=base_price,
            stack_qty=stack_qty,
            screen_type=_safe_str(self.worker, "screen_type", "unknown") or "unknown",
        )
        self.identities.add(item_id)
        if slot[2] != slot[3] and reason == "dim":
            mode = "넓은 칸 · OpenCV 학습" if opencv_learned else "넓은 칸 · 이름만 조회"
        elif reason:
            mode = "이름만 조회 · 그림 기억 보류"
        elif opencv_learned:
            mode = "재고 변경 없음 · OpenCV 학습"
        else:
            mode = "재고 변경 없음"
        elapsed = (time.perf_counter() - started) * 1000.0
        self._record_diag(ok=True, reason=reason or "ok", request=request, retry=retry,
                          slot=slot, lines=lines, alt=alt, stack_qty=stack_qty,
                          bag_note=bag, item_id=item_id,
                          legacy_learned=legacy_learned, opencv_learned=opencv_learned,
                          learn_reason=learn_reason, total_ms=elapsed)
        self.status("   ·   ".join(s for s in (hint.title, top_line, f"이번 세션 {len(self.identities)}종 인식", mode) if s))
        self.border.show(slot, hint, current.bounds)
        self.slot = slot
        probe_art = getattr(self.worker, "probe_icon", None)
        self.slot_icon = probe_art if (isinstance(probe_art, bytes) and len(probe_art) == 75) else icon
        self.slot_qty_sig = getattr(self.worker, "qty_sig", None)
        self.displayed = True
        self.until = now + VISIBLE
        self.next_probe = now + WATCH_INTERVAL
        self.probe_pending = None
        self.probe_suspect = False

    def _submit_probe(self, sample):
        worker, slot, icon, qty_sig = self.worker, self.slot, self.slot_icon, self.slot_qty_sig
        result = queue.SimpleQueue()
        self.probe_pending = (self.generation, result)

        def run():
            try:
                result.put(worker.probe_slot(slot, icon, hwnd=sample.hwnd, point=sample.point,
                                             qty_sig=qty_sig))
            except Exception:
                result.put(None)

        threading.Thread(target=run, daemon=True).start()

    def _watch_slot(self, sample, now):
        if self.probe_pending is None:
            if getattr(self.worker, "can_probe", False) is True and now >= self.next_probe:
                self._submit_probe(sample)
            return
        generation, result = self.probe_pending
        try:
            same = result.get_nowait()
        except queue.Empty:
            return
        self.probe_pending = None
        if generation != self.generation:
            return
        self.probe_stats["checks"] += 1
        if same is not False:
            if same is None:
                self.probe_stats["unavailable"] += 1
            self.probe_suspect = False
            self.next_probe = now + WATCH_INTERVAL
            return

        # A single animated frame must not withdraw the window or restart
        # the 10 s deadline. Confirm against the original slot, without OCR.
        self.probe_stats["mismatches"] += 1
        if not self.probe_suspect:
            self.probe_suspect = True
            self.next_probe = now + PROBE_RECHECK
            return
        self.probe_stats["refreshes"] += 1
        self._hide()
        self.slot = self.slot_icon = self.slot_qty_sig = None
        self.anchor = sample
        self.generation += 1
        self.tries = 0
        # The pointer already dwelled. Let the overlay clear before capture.
        self.due = now + 0.05

    def tick(self, now):
        if self.closed:
            return
        drained = SHARED_SHOP_TRACKER.drain_to_store(self.store, now=now)
        sample = self.target()
        if sample is None:
            if self.anchor:
                self._reset()
            message = self.target.reason
            if self.last_problem:
                message += "   ·   직전 결과  " + self.last_problem
            self.status(message)
            return
        if self.anchor and (self.anchor.hwnd, self.anchor.bounds) != (sample.hwnd, sample.bounds):
            self._reset()
        if self.slot:
            if contains(self.slot, sample.point):
                if drained > 0 and self.displayed and self._active_item_meta is not None:
                    act_id, act_base, act_bag, act_stack = self._active_item_meta
                    refreshed = evaluate(self.store, act_id, self.price)
                    live_bag = SHARED_INVENTORY_MIRROR.get_live_bag_state(
                        profile_id=getattr(self.store, "active_profile_id", None)
                    )
                    eff_bag = act_bag
                    if not eff_bag and live_bag is not None and int(live_bag.get("unknown_occluded", 0) or 0) == 0:
                        eff_bag = f"화면 가방 {live_bag['used_slots']}/{live_bag['total_slots']}칸"
                    in_bag, bag_rc = locate_slot_in_live_bag(live_bag, self.slot, sample.bounds)
                    is_wide = bool(self.slot[2] >= int(max(1, self.slot[3]) * 1.45))
                    t_line = _compose_top(self.store, act_id, eff_bag, act_stack)
                    sw_line = full_bag_swap_line(
                        self.store,
                        act_id,
                        eff_bag,
                        act_stack,
                        live_bag_state=live_bag,
                        hovering_in_bag=in_bag,
                        hovered_bag_rc=bag_rc,
                        hover_is_wide=is_wide,
                        high_price=self.price,
                    )
                    sh_line = SHARED_SHOP_TRACKER.format_item_shop_line(
                        self.store, act_id, act_base, now=now
                    )
                    pref = "\n".join(s for s in (sw_line, sh_line, t_line) if s)
                    if pref:
                        refreshed = replace(refreshed, detail=f"{pref}\n{refreshed.detail}")
                    self.border.show(self.slot, refreshed, sample.bounds)
                if now >= self.until:
                    self._hide()
                    self.slot = self.slot_icon = self.slot_qty_sig = None
                    self.probe_pending = None
                    self.anchor = sample  # Re-arm only on fresh motion, even within this square.
                    return
                self._watch_slot(sample, now)
                return
            self._hide()
            self.slot = self.slot_icon = self.slot_qty_sig = self.anchor = None
            self.probe_pending = None
        if self.anchor is None or max(abs(a - b) for a, b in zip(sample.point, self.anchor.point)) > JITTER:
            self.anchor = sample
            self.generation += 1
            self.due = now + DWELL
            self.tries = 0
        if not self.worker:
            self.worker = self.factory()
            self._submit(None)
            self.status("대상 창 연결 · 아이템 위에 잠시 멈추면 인식합니다. F6으로 중지")
        if self.pending:
            self._receive(sample, now)
        if not self.pending and self.due is not None and now >= self.due:
            self.due = None
            self.tries += 1
            self._submit(sample)
