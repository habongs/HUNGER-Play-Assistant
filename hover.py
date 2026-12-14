"""One bounded tooltip request per deliberate mouse pause, plus one delayed retry."""

import queue
import threading
from dataclasses import replace

from hover_target import capture_box, contains
from loot_hint import evaluate
from tooltip_icons import resolve_hover


DWELL = 0.32
RETRY = 0.30
JITTER = 5
VISIBLE = 3.0
PROBLEMS = {
    "frame": "창이나 마우스가 움직여 인식을 멈췄습니다. 칸 중앙에서 잠시 멈춰 주세요.",
    "panel": "커서 옆에 툴팁이 보이지 않습니다. 칸 중앙으로 옮겨 이름이 뜰 때까지 기다려 주세요.",
    "multiple": "툴팁이 여럿 겹쳐 있습니다. 비교 창을 닫고 다시 올려 주세요.",
    "clipped": "툴팁이 잘렸습니다. 칸과 툴팁 전체가 보이도록 위치를 조정해 주세요.",
    "slot": "툴팁은 찾았지만 커서 아래 강조 칸을 확인하지 못했습니다. 80 px 칸의 중앙에 올려 주세요.",
    "title": "강조 칸은 찾았지만 제목을 읽지 못했습니다. 툴팁을 가리는 창을 치워 주세요.",
    "name": "읽은 이름과 일치하는 현재 품목이 없습니다. 아이템 DB와 한글패치를 확인해 주세요.",
    "ambiguous": "이름에 맞는 품목이 여럿이라 추천을 보류했습니다. 슬롯 분석에서 ID를 확인해 주세요.",
    "conflict": "기억한 그림과 제목이 충돌합니다. 슬롯 분석에서 연결한 ID를 확인해 주세요.",
}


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
        self.last_problem = ""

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
        retry = sample is not None and self.tries > 1
        self.pending = (self.generation, sample, result)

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

    def _miss(self, reason, now):
        if self.tries == 1 and reason not in ("conflict", "ambiguous"):
            self.due = now + RETRY
        else:
            self.last_problem = PROBLEMS.get(reason, PROBLEMS["panel"])
            self.status(self.last_problem)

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
            self._miss(self.worker.last_reason, now)
            return
        lines, icon, slot = value
        if not valid_slot(request, slot) or not valid_slot(current, slot):
            return
        item_id, reason = resolve_hover(self.store, icon, lines, self.worker.alternative)
        if not item_id:
            self._miss(reason, now)
            return
        hint = evaluate(self.store, item_id, self.price)
        self.last_problem = ""
        if reason == "spelling":
            hint = replace(hint, title=f"{hint.title} (표기 추정)")
        bag = self.worker.bag_note
        if bag:
            hint = replace(hint, detail=f"{bag}\n{hint.detail}")
        self.identities.add(item_id)
        mode = "이름만 조회 · 그림 기억 보류" if reason else "재고 변경 없음"
        self.status("   ·   ".join(s for s in (hint.title, bag, f"이번 세션 {len(self.identities)}종 인식", mode) if s))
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
            message = self.target.reason
            if self.last_problem:
                message += "   ·   직전 결과  " + self.last_problem
            self.status(message)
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
