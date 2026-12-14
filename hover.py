"""One bounded tooltip request per deliberate mouse pause, plus one delayed retry."""

import queue
import threading

from hover_target import capture_box, contains
from loot_hint import evaluate
from tooltip_icons import learn_hover


DWELL = 0.32
RETRY = 0.30
JITTER = 5
VISIBLE = 3.0


def valid_slot(sample, slot):
    x, y, w, h = slot
    return ((w, h) == (80, 80) and contains(slot, sample.point)
            and contains(sample.bounds, (x, y)) and contains(sample.bounds, (x + w - 1, y + h - 1)))


class Session:
    """Only the worker touches pixels. All UI and SQLite operations run on Tk's thread."""

    def __init__(self, store, target, factory, border, price, status):
        self.store, self.target, self.factory = store, target, factory
        self.border, self.price, self.status = border, price, status
        self.worker = self.pending = self.anchor = self.slot = None
        self.closed = False
        self.displayed = False
        self.generation = 0
        self.identities = set()

    def _hide(self):
        if self.displayed:
            self.displayed = False
            self.border.hide()

    def _reset(self):
        self.generation += 1
        self._hide()
        self.slot = self.anchor = None
        if self.worker:
            self.worker.close()
            self.worker = self.pending = None

    def close(self):
        self.closed = True
        self._reset()

    def _submit(self, sample):
        # The thread never holds a Tk object, a database connection or a work backlog.
        worker, result = self.worker, queue.SimpleQueue()
        self.pending = (self.generation, sample, result)

        def run():
            try:
                if sample is None:
                    worker.prepare()
                    result.put(None)
                else:
                    result.put(worker.read(capture_box(sample), hwnd=sample.hwnd, point=sample.point))
            except Exception as exc:
                result.put(exc)

        threading.Thread(target=run, daemon=True).start()

    def _receive(self, current, now):
        generation, request, result = self.pending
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
            if self.tries == 1:
                self.due = now + RETRY
            else:
                self.status("강조된 칸과 툴팁을 함께 찾지 못했습니다. 다음 칸으로 옮겨 보세요.")
            return
        lines, icon, slot = value
        if not valid_slot(request, slot) or not valid_slot(current, slot):
            return
        item_id = learn_hover(self.store, icon, lines)
        if not item_id:
            self.status("이름 또는 그림이 불확실해 기억과 추천을 보류했습니다.")
            return
        hint = evaluate(self.store, item_id, self.price)
        self.identities.add(item_id)
        self.status(f"{hint.title}   ·   이번 세션 {len(self.identities)}종 인식   ·   재고 변경 없음")
        self.border.show(slot, hint, current.bounds)
        self.slot = slot
        self.displayed = True
        self.until = now + VISIBLE

    def tick(self, now):
        if self.closed:
            return
        sample = self.target()
        if sample is None:
            if self.anchor:
                self._reset()
            self.status(self.target.reason)
            return
        if self.anchor and (self.anchor.hwnd, self.anchor.bounds) != (sample.hwnd, sample.bounds):
            self._reset()
        if self.slot:
            if contains(self.slot, sample.point):
                # A stationary pointer is not evidence that the underlying screen is unchanged.
                if now >= self.until:
                    self._hide()
                    self.slot = None
                    self.anchor = sample  # Re-arm only on fresh motion, even within this square.
                return
            self._hide()
            self.slot = self.anchor = None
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
