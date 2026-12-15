"""One bounded tooltip request per deliberate mouse pause, plus one delayed retry."""

from dataclasses import replace
from datetime import datetime, timezone
import queue
import threading

from hover_target import capture_box, contains
from loot_hint import evaluate
from tooltip_icons import resolve_hover


DWELL = 0.32
RETRY = 0.30
JITTER = 5
VISIBLE = 10.0
WATCH_INTERVAL = 0.45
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


def valid_slot(sample, slot):
    x, y, w, h = slot
    return ((w, h) in ((80, 80), (164, 80)) and contains(slot, sample.point)
            and contains(sample.bounds, (x, y)) and contains(sample.bounds, (x + w - 1, y + h - 1)))


def _compose_top(store, item_id, bag, stack_qty):
    if type(stack_qty) is not int or not 1 <= stack_qty <= 9999:
        return bag
    row = store.db.execute("SELECT price FROM items WHERE id=?", (item_id,)).fetchone()
    price = row["price"] if row else None
    total_cost = f" (기준가 {price * stack_qty:,}동)" if price is not None else ""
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
        self.probe_pending = None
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

    def _reset(self):
        self.generation += 1
        self._hide()
        self.slot = self.slot_icon = self.slot_qty_sig = self.anchor = None
        self.probe_pending = None
        if self.worker:
            self.worker.close()
            self.worker = self.pending = None

    def close(self):
        self.closed = True
        self._reset()

    def _record_diag(self, *, ok, reason, request, retry, slot=None, lines=None, alt="",
                     stack_qty=None, bag_note="", item_id=None):
        self.last_diag = {
            "version": "0.6.0",
            "ts_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "ok": ok,
            "reason": reason,
            "retry": bool(retry),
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
        }

    def _submit(self, sample):
        # The thread never holds a Tk object, a database connection or a work backlog.
        worker, result = self.worker, queue.SimpleQueue()
        retry = sample is not None and self.tries > 1
        self.pending = (self.generation, sample, retry, result)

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
        if self.tries == 1 and reason not in ("conflict", "ambiguous"):
            self.due = now + RETRY
        else:
            self.last_problem = _problem_text(reason, raw_line)
            self.status(self.last_problem)

    def _receive(self, current, now):
        generation, request, retry, result = self.pending
        try:
            value = result.get_nowait()
        except queue.Empty:
            return
        self.pending = None
        if isinstance(value, Exception):
            raise value
        if request is None or generation != self.generation:
            return
        if not value:
            reason = self.worker.last_reason or "panel"
            self._record_diag(ok=False, reason=reason, request=request, retry=retry)
            self._miss(reason, now)
            return
        lines, icon, slot = value
        if not valid_slot(request, slot) or not valid_slot(current, slot):
            self._record_diag(ok=False, reason="slot", request=request, retry=retry, slot=slot, lines=lines)
            return
        alt = self.worker.alternative
        stack_qty = getattr(self.worker, "stack_qty", None)
        if type(stack_qty) is not int or not 1 <= stack_qty <= 9999:
            stack_qty = None
        item_id, reason = resolve_hover(self.store, icon, lines, alt)
        if not item_id:
            self._record_diag(ok=False, reason=reason, request=request, retry=retry,
                              slot=slot, lines=lines, alt=alt, stack_qty=stack_qty)
            self._miss(reason, now, lines[0] if lines else "")
            return
        hint = evaluate(self.store, item_id, self.price)
        self.last_problem = ""
        if reason == "" and callable(getattr(self.worker, "learn_confirmed", None)):
            try:
                self.worker.learn_confirmed(item_id)
            except Exception:
                pass
        if reason == "spelling":
            hint = replace(hint, title=f"{hint.title} (표기 추정)")
        bag = self.worker.bag_note
        top_line = _compose_top(self.store, item_id, bag, stack_qty)
        if top_line:
            hint = replace(hint, detail=f"{top_line}\n{hint.detail}")
        self.identities.add(item_id)
        if slot[2] != 80 and reason == "dim":
            mode = "넓은 칸 · 이름만 조회"
        elif reason:
            mode = "이름만 조회 · 그림 기억 보류"
        else:
            mode = "재고 변경 없음"
        self._record_diag(ok=True, reason=reason or "ok", request=request, retry=retry,
                          slot=slot, lines=lines, alt=alt, stack_qty=stack_qty,
                          bag_note=bag, item_id=item_id)
        self.status("   ·   ".join(s for s in (hint.title, top_line, f"이번 세션 {len(self.identities)}종 인식", mode) if s))
        self.border.show(slot, hint, current.bounds)
        self.slot = slot
        self.slot_icon = icon
        self.slot_qty_sig = getattr(self.worker, "qty_sig", None)
        self.displayed = True
        self.until = now + VISIBLE
        self.next_probe = now + WATCH_INTERVAL
        self.probe_pending = None

    def _submit_probe(self, sample):
        worker, slot, icon, qty_sig = self.worker, self.slot, self.slot_icon, self.slot_qty_sig
        result = queue.SimpleQueue()
        self.probe_pending = (self.generation, result)

        def run():
            try:
                result.put(bool(worker.probe_slot(slot, icon, hwnd=sample.hwnd, point=sample.point,
                                                  qty_sig=qty_sig)))
            except Exception:
                result.put(True)

        threading.Thread(target=run, daemon=True).start()

    def tick(self, now):
        if self.closed:
            return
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
                if now >= self.until:
                    self._hide()
                    self.slot = self.slot_icon = self.slot_qty_sig = None
                    self.probe_pending = None
                    self.anchor = sample  # Re-arm only on fresh motion, even within this square.
                    return
                if self.probe_pending:
                    gen, res = self.probe_pending
                    try:
                        same = res.get_nowait()
                    except queue.Empty:
                        return
                    self.probe_pending = None
                    if gen == self.generation and not same:
                        # The item or quantity under a stationary pointer changed; refresh immediately.
                        self._hide()
                        self.slot = self.slot_icon = self.slot_qty_sig = None
                        self.anchor = sample
                        self.generation += 1
                        self.due = now + DWELL
                        self.tries = 0
                        return
                    self.next_probe = now + WATCH_INTERVAL
                elif getattr(self.worker, "can_probe", False) is True and now >= self.next_probe:
                    self._submit_probe(sample)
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
