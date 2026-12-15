"""On-demand bag and container comparisons. No inventory writes or game input."""

import tkinter as tk
from tkinter import ttk

from planner_ui import table
from valuation import container_estimates, plan_bag


def _field(parent, label, initial):
    ttk.Label(parent, text=label).pack(side="left")
    value = tk.StringVar(parent, initial)
    ttk.Entry(parent, textvariable=value, width=9).pack(side="left", padx=(5, 15))
    return value


class ValuationWindow:
    def __init__(self, app):
        self.app, self.s = app, app.s
        self.win = tk.Toplevel(app.root)
        self.win.title("HUNGER · 가방 교체와 컨테이너 기대값")
        self.win.geometry("940x600")
        self.win.minsize(760, 480)
        self.item_id = None

        top = ttk.Frame(self.win, padding=12)
        top.pack(fill="x")
        ttk.Button(top, text="메인 선택 불러오기", command=self.refresh).pack(side="right")
        self.title = tk.StringVar(self.win)
        ttk.Label(top, textvariable=self.title, style="Heading.TLabel").pack(anchor="w")
        self.info = tk.StringVar(self.win)
        ttk.Label(top, textvariable=self.info, wraplength=585).pack(anchor="w")
        tabs = ttk.Notebook(self.win)
        tabs.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        bag, sources = ttk.Frame(tabs), ttk.Frame(tabs)
        tabs.add(bag, text="가방 교체")
        tabs.add(sources, text="컨테이너 기대값")

        controls = ttk.Frame(bag, padding=10)
        controls.pack(fill="x")
        self.amount = _field(controls, "획득할 수량", "1")
        self.free = _field(controls, "현재 빈칸", "")
        ttk.Button(controls, text="교체 비교", command=self.refresh).pack(side="left")
        self.summary = tk.StringVar(self.win)
        ttk.Label(bag, textvariable=self.summary, wraplength=700, padding=10,
                  foreground="#196444").pack(fill="x")
        ttk.Label(
            bag, padding=10, wraplength=700,
            text="같은 품목을 합치고 한 스택이 한 칸을 차지한다고 가정합니다. "
                 "잠금, 양수 목표, 퀘스트 연관, 미확인 재고와 특수 용도 품목은 교체에서 제외합니다. "
                 "실제 크기와 수량을 직접 확인하세요. 재고는 바뀌지 않습니다.",
        ).pack(side="bottom", fill="x")
        self.swaps = table(bag, [
            ("name", "교체 검토 품목", 180), ("id", "아이템 ID", 235),
            ("qty", "덜어낼 수량", 90), ("slots", "확보 칸", 75), ("loss", "차감 기준가(동)", 120),
        ], height=7)

        controls = ttk.Frame(sources, padding=10)
        controls.pack(fill="x")
        self.mean = _field(controls, "획득 성공 시 평균 수량", "1")
        ttk.Button(controls, text="기대값 계산", command=self.refresh).pack(side="left")
        self.source_note = tk.StringVar(self.win)
        ttk.Label(sources, textvariable=self.source_note, padding=10, wraplength=700).pack(fill="x")
        ttk.Label(
            sources, padding=10, wraplength=700,
            text="수색 1회당 해당 품목의 기대 기준가 = 1개 이상 얻을 확률 × 성공 시 평균 수량 × 기준 단가. "
                 "출처별로 따로 계산하며 다른 전리품, 실제 매입가, 이동 비용은 반영하지 않습니다.",
        ).pack(side="bottom", fill="x")
        self.sources = table(sources, [
            ("area", "위치", 120), ("container", "컨테이너", 155), ("prob", "성공률", 70),
            ("value", "기대값(동/회)", 110), ("source", "출처", 140), ("version", "버전", 105),
        ], height=7)
        for var in (self.amount, self.free, self.mean):
            var.trace_add("write", self._clear)
        self.win.bind("<Return>", lambda _: self.refresh())
        self.refresh()

    def _clear(self, *_):
        for tree in (self.swaps, self.sources):
            tree.delete(*tree.get_children())
        self.summary.set("현재 빈칸을 입력하고 교체 비교를 누르세요.")
        self.source_note.set("기대값 계산을 누르세요.")

    def refresh(self):
        self._clear()
        item = self.s.db.execute(
            "SELECT * FROM items WHERE active=1 AND id=?", (self.app.selected,)
        ).fetchone()
        if not item:
            self.title.set("메인 화면에서 아이템을 선택하세요.")
            self.info.set("")
            self.item_id = None
            return
        key = item["id"]
        if self.item_id != key:
            self.item_id = key
            self.amount.set("1")
            self.free.set("")
            self.mean.set("1")
        prof = self.s.profiles.active()
        self.title.set(f'{item["ko"]}  ·  {item["en"]}  [{prof.display_tag}]')
        goal, _ = self.s.target(item)
        stash, bag = self.s.count(key, "stash"), self.s.count(key, "bag")
        value = lambda n: "미확인" if n is None else f"{n:,}"
        self.info.set(
            f'{key}   ·   기준 단가(동) {value(item["price"])}   ·   최대 스택 {item["stack"]}\n'
            f'창고 {value(stash)}   ·   가방 {value(bag)}   ·   목표 {goal if goal is not None else "미설정/미확인"}'
            f'   ·   {self.s.advice(item)[0]}'
        )
        if self.free.get().strip():
            try:
                plan = plan_bag(self.s, key, int(self.amount.get()), int(self.free.get()))
            except ValueError:
                self.summary.set("획득 수량은 1 이상, 빈칸은 0 이상인 100만 이하 정수로 입력하세요.")
            else:
                mode_tag = "퀘스트 우선 · " if getattr(plan, "quest_priority", False) else ""
                loss_val = getattr(plan, "expected_loss", 0)
                self.summary.set(
                    f"{mode_tag}교체 없이 {value(plan.fits)}   ·   교체 포함 {value(plan.take)}"
                    f"   ·   예상 시세 손실 {loss_val:,}동   ·   기준가 순변동 {plan.gain:+,}동\n{plan.note}"
                )
                for swap in plan.swaps:
                    self.swaps.insert("", "end", values=(
                        swap.name, swap.item_id, swap.quantity, swap.slots, f"{swap.loss:,}",
                    ))
        try:
            rows = container_estimates(self.s, key, float(self.mean.get()))
        except ValueError:
            self.source_note.set("성공 시 평균 수량은 1 이상 100만 이하로 입력하세요.")
            return
        self.source_note.set("가격이나 확률을 모르는 행은 미확인으로 표시합니다." if rows else
                             "파밍 플래너에서 사용 권한이 있는 획득처 JSON을 가져오세요.")
        for row in rows:
            p, expected = row["probability"], row["expected"]
            self.sources.insert("", "end", values=(
                row["location"], row["container"], "미확인" if p is None else f"{p:.2%}",
                "미확인" if expected is None else f"{expected:,.2f}", row["source"], row["version"],
            ))
