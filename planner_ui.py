"""On-demand management windows; no extra polling while closed."""

from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import webbrowser

from planner import loot_estimate
from quest_names import QuestNames, journal_lines


def _read_journal(path, cancel, result):
    # The worker never accesses Tk or the SQLite connection.
    try:
        result.put((journal_lines(path, cancel), None))
    except Exception as error:
        result.put((None, str(error)))


def table(parent, columns, height=13):
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True, padx=10, pady=6)
    tree = ttk.Treeview(
        frame, columns=[x[0] for x in columns], show="headings", height=height, selectmode="browse"
    )
    for k, label, width in columns:
        tree.heading(k, text=label)
        tree.column(k, width=width, minwidth=45)
    scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    tree.pack(fill="both", expand=True)
    return tree


def fmt(n):
    return "?" if n is None else str(n)


class PlannerWindow:
    def __init__(self, app):
        self.app = app
        self.s = app.s
        self.p = app.s.planner
        self.win = tk.Toplevel(app.root)
        self.win.title("HUNGER · 퀘스트 및 파밍 계획")
        self.win.geometry("1050x760")
        self.win.minsize(760, 540)
        self.win.protocol("WM_DELETE_WINDOW", self.win.destroy)
        ttk.Label(self.win, text="로컬 파밍 플래너", style="Heading.TLabel", padding=10).pack(anchor="w")
        ttk.Label(
            self.win,
            text="메인 퀘스트 기본 추적(후속 포함) · 반복은 직접 선택 · ? = 미확인 · 일지 대조는 추적 상태를 바꾸지 않습니다.",
            padding=(10, 0),
        ).pack(anchor="w")
        nb = ttk.Notebook(self.win)
        nb.pack(fill="both", expand=True, padx=10, pady=10)
        quest = ttk.Frame(nb)
        shopping = ttk.Frame(nb)
        stock = ttk.Frame(nb)
        loot = ttk.Frame(nb)
        for page, title in [
            (quest, "퀘스트 저널"),
            (shopping, "필요 아이템"),
            (stock, "창고 / 가방 현황"),
            (loot, "획득처 / 확률"),
        ]:
            nb.add(page, text=title)
        self.ocr_lines = None
        self.ocr_cancel = None
        self.ocr_timer = None
        quest.bind("<Unmap>", self.stop_journal)
        quest.bind("<Destroy>", self.stop_journal)
        bar = ttk.Frame(quest)
        bar.pack(fill="x", padx=10, pady=5)
        ttk.Label(bar, text="제목 / 의뢰인 / 아이템 / ID").pack(side="left")
        self.query = tk.StringVar()
        ttk.Entry(bar, textvariable=self.query).pack(side="left", fill="x", expand=True, padx=5)
        self.query.trace_add("write", self.filter_quests)
        ttk.Button(bar, text="전체 보기", command=self.clear_filter).pack(side="left")
        self.ocr_button = ttk.Button(bar, text="일지 PNG 대조", command=self.read_journal)
        self.ocr_button.pack(side="left", padx=5)
        ttk.Button(bar, text="Companion 퀘스트 ↗", command=lambda: webbrowser.open(
            "https://hunger-companion.com/ko/quests"
        )).pack(side="left")
        bar = ttk.Frame(quest)
        bar.pack(fill="x", padx=10, pady=3)
        for title, state in [("추적 / 재개", "tracking"), ("완료", "completed"), ("추적 제외", "ignored")]:
            ttk.Button(bar, text=title, command=lambda st=state: self.change(st)).pack(side="left", padx=3)
        self.quest_count = tk.StringVar()
        ttk.Label(bar, textvariable=self.quest_count).pack(side="right")
        self.qt = table(
            quest,
            [("name", "퀘스트 (연결된 패치 제목 우선)", 530), ("status", "상태", 100), ("count", "품목 수", 80)],
            height=9,
        )
        self.qdetails = tk.StringVar()
        ttk.Label(quest, textvariable=self.qdetails, wraplength=950, justify="left", padding=10).pack(
            fill="x"
        )
        self.qt.bind("<<TreeviewSelect>>", self.quest_detail)
        self.qt.bind("<Double-1>", lambda _: self.quest_detail())
        bar = ttk.Frame(quest)
        bar.pack(fill="x", padx=10, pady=6)
        self.title_count = tk.StringVar()
        ttk.Label(bar, textvariable=self.title_count).pack(side="left")
        self.title_options = ttk.Combobox(bar, state="readonly")
        self.title_options.pack(side="left", fill="x", expand=True, padx=5)
        ttk.Button(bar, text="선택 퀘스트에 연결", command=self.link_title).pack(side="left", padx=3)
        ttk.Button(bar, text="직접 연결 해제", command=lambda: self.link_title(clear=True)).pack(side="left")
        ttk.Label(
            shopping,
            text="창고 부족 = 안전 확보 기준 / 반출 가정 부족 = 창고+가방 기준. 수량 미확정 퀘스트는 ?.",
            padding=10,
            wraplength=900,
        ).pack(anchor="w")
        self.st = table(
            shopping,
            [
                ("name", "아이템", 240),
                ("goal", "목표", 65),
                ("stash", "창고", 65),
                ("bag", "가방", 65),
                ("safe", "창고 부족", 85),
                ("missing", "반출 가정 부족", 105),
                ("why", "근거", 250),
            ],
        )
        self.st.bind("<Double-1>", lambda _: self.choose(self.st))
        ttk.Button(shopping, text="선택 아이템 메인 화면 열기", command=lambda: self.choose(self.st)).pack(
            anchor="w", padx=10, pady=4
        )
        ttk.Label(
            stock,
            text="수동 및 OCR 기록 · 미관찰 재고는 합계에서 제외 · 기준가는 판매 실수령액과 다를 수 있음",
            padding=10,
            wraplength=900,
        ).pack(anchor="w")
        self.it = table(
            stock,
            [
                ("name", "아이템", 245),
                ("stash", "창고", 70),
                ("bag", "가방", 70),
                ("value", "관측 기준가 합계(동)", 155),
                ("status", "판단", 125),
                ("seen", "최근 기록(UTC)", 145),
            ],
        )
        self.summary = tk.StringVar()
        ttk.Label(stock, textvariable=self.summary, padding=10).pack(anchor="w")
        self.it.bind("<Double-1>", lambda _: self.choose(self.it))
        bar = ttk.Frame(loot)
        bar.pack(fill="x", padx=10, pady=6)
        ttk.Label(bar, text="아이템 이름/ID").pack(side="left")
        self.lq = tk.StringVar()
        ttk.Entry(bar, textvariable=self.lq, width=32).pack(side="left", padx=5)
        ttk.Button(bar, text="조회", command=self.lookup).pack(side="left")
        ttk.Button(bar, text="획득처 JSON 가져오기", command=self.import_sources).pack(side="left", padx=5)
        self.matches = ttk.Combobox(loot, state="readonly")
        self.matches.pack(fill="x", padx=10, pady=4)
        self.matches.bind("<<ComboboxSelected>>", lambda _: self.show_sources())
        self.lt = table(
            loot,
            [
                ("location", "장소", 170),
                ("container", "컨테이너", 220),
                ("prob", "1회 성공률", 105),
                ("source", "출처", 220),
                ("version", "버전", 120),
            ],
            height=8,
        )
        sim = ttk.Frame(loot, padding=10)
        sim.pack(fill="x")
        ttk.Label(sim, text="성공률 (%)").pack(side="left")
        self.prob = tk.StringVar()
        ttk.Entry(sim, textvariable=self.prob, width=9).pack(side="left", padx=4)
        ttk.Label(sim, text="수색 횟수").pack(side="left")
        self.n = tk.StringVar(value="10")
        ttk.Entry(sim, textvariable=self.n, width=8).pack(side="left", padx=4)
        ttk.Button(sim, text="계산", command=self.calc).pack(side="left")
        self.lt.bind("<<TreeviewSelect>>", self.select_source)
        self.lr = tk.StringVar(
            value="획득 확률은 동일하고 독립적인 수색에서 1개 이상 얻는다는 가정으로만 계산합니다."
        )
        ttk.Label(loot, textvariable=self.lr, padding=10, wraplength=930, justify="left").pack(fill="x")
        ttk.Button(self.win, text="새로 고침", command=self.refresh).pack(anchor="e", padx=15, pady=(0, 10))
        self.refresh()
        if app.selected:
            self.lq.set(app.selected)
            self.lookup()

    def filter_quests(self, *_):
        sel = self.qt.selection()
        self.qt.delete(*self.qt.get_children())
        self.qdetails.set("")
        visible = self.names.filter(self.query.get())
        prefix = ""
        if self.ocr_lines is not None:
            matched = self.names.match_lines(self.ocr_lines)
            visible &= matched
            prefix = f"일지와 일치 {len(matched)}개 · "
        self.quest_count.set(f"{prefix}표시 {len(visible)}/{len(self.names.journal)}개 · 제목 연결 {len(self.names.links)}개")
        for key, q in sorted(
            self.names.journal.items(),
            key=lambda x: (x[1]["state"] != "tracking", x[1]["cadence"] != "메인", x[0]),
        ):
            if key not in visible:
                continue
            self.qt.insert(
                "",
                "end",
                iid=key,
                values=(
                    self.names.label(key),
                    {"tracking": "추적 중", "completed": "완료", "ignored": "제외"}[q["state"]],
                    len(q["requirements"]),
                ),
            )
        if sel and self.qt.exists(sel[0]):
            self.qt.selection_set(sel[0])
            self.qt.see(sel[0])
            self.quest_detail()

    def clear_filter(self):
        self.ocr_lines = None
        self.query.set("")

    def stop_journal(self, *_):
        if self.ocr_timer is not None:
            self.app.root.after_cancel(self.ocr_timer)
            self.ocr_timer = None
        if self.ocr_cancel is not None:
            self.ocr_cancel.set()
            self.ocr_cancel = None
            if self.ocr_button.winfo_exists():
                self.ocr_button.configure(state="normal", text="일지 PNG 대조")

    def read_journal(self):
        directory = Path(__file__).resolve().parent / "Import" / "일지"
        path = filedialog.askopenfilename(
            parent=self.win, title="일지 화면 또는 왼쪽 퀘스트 목록을 선택하세요",
            initialdir=str(directory) if directory.is_dir() else None,
            filetypes=[("일지 PNG", "*.png")],
        )
        if not path:
            return
        self.ocr_button.configure(state="disabled", text="대조 중…")
        cancel = self.ocr_cancel = Event()
        result = SimpleQueue()
        Thread(target=_read_journal, args=(path, cancel, result), daemon=False).start()

        def finish():
            self.ocr_timer = None
            if cancel.is_set():
                return
            try:
                lines, error = result.get_nowait()
            except Empty:
                self.ocr_timer = self.app.root.after(80, finish)
                return
            self.stop_journal()
            if error is not None:
                messagebox.showerror("일지 인식 실패", error, parent=self.win)
                return
            self.ocr_lines = lines
            self.query.set("")
            if not self.names.match_lines(lines):
                self.qdetails.set("일치하는 제목이 없습니다. 한글패치 ZIP을 가져오거나 왼쪽 목록만 잘라서 다시 시도하세요.")

        self.ocr_timer = self.app.root.after(80, finish)

    def link_title(self, clear=False):
        sel = self.qt.selection()
        idx = self.title_options.current()
        if not sel or (not clear and idx < 0):
            messagebox.showinfo("제목 연결", "퀘스트와 연결할 패치 제목을 선택하세요.", parent=self.win)
            return
        try:
            self.names.link(self.s, sel[0], None if clear else self.title_tokens[idx])
        except ValueError as error:
            messagebox.showerror("제목 연결", str(error), parent=self.win)
            return
        self.refresh()

    def refresh(self):
        self.p.invalidate()
        self.names = QuestNames(self.s)
        self.title_tokens = sorted(self.names.titles, key=lambda token: self.names.titles[token]["ko"])
        self.title_count.set(f"패치 제목 후보 {len(self.title_tokens)}개")
        self.title_options["values"] = [
            f"{t['ko']} ({t['en']})" for t in (self.names.titles[token] for token in self.title_tokens)
        ]
        self.title_options.set("패치 제목 선택" if self.title_tokens else "한글·한영 병기판이 함께 있는 ZIP을 가져오세요")
        self.filter_quests()
        self.st.delete(*self.st.get_children())
        self.it.delete(*self.it.get_children())
        for i, g, s, b, m, sm, reason, unc in self.p.shopping_list():
            self.st.insert(
                "",
                "end",
                iid=i["id"],
                values=(
                    i["ko"],
                    fmt(g) + ("+" if g is not None and unc else ""),
                    fmt(s),
                    fmt(b),
                    fmt(sm),
                    fmt(m),
                    reason,
                ),
            )
        total = 0
        unknown = 0
        for i in self.s.db.execute(
            "SELECT i.*,max(st.seen) AS last_seen FROM items i JOIN stock st ON st.id=i.id WHERE i.active=1 GROUP BY i.id ORDER BY i.ko"
        ):
            s = self.s.count(i["id"], "stash")
            b = self.s.count(i["id"], "bag")
            v = None if i["price"] is None else (s or 0) * i["price"] + (b or 0) * i["price"]
            total += v or 0
            unknown += int(v is None or s is None or b is None)
            self.it.insert(
                "",
                "end",
                iid=i["id"],
                values=(i["ko"], fmt(s), fmt(b), fmt(v), self.s.advice(i)[0], i["last_seen"][:19]),
            )
        self.summary.set(
            f"관측 수량의 기준가 합계: {total:,}동 / 가격 또는 수량 일부 미확인 품목: {unknown}개"
        )

    def quest_detail(self, *_):
        sel = self.qt.selection()
        if not sel:
            return
        key = sel[0]
        q = self.names.journal[key]
        token = self.names.links.get(key)
        method = "원본 표시"
        if token:
            method = "직접 연결" if key in self.names.manual else "자동 연결"
            self.title_options.current(self.title_tokens.index(token))
        else:
            self.title_options.set("패치 제목 선택" if self.title_tokens else "한글·한영 병기판이 함께 있는 ZIP을 가져오세요")
        requirements = " / ".join(f"{r['ko']} ×{fmt(r['qty'])} ({r['id']})" for r in q["requirements"].values())
        self.qdetails.set(f"원본  {key}  ·  {method}\n{requirements}")

    def change(self, state):
        sel = self.qt.selection()
        if not sel:
            return
        self.p.set_state(sel[0], state)
        self.refresh()
        self.app.refresh()

    def choose(self, tree):
        sel = tree.selection()
        if not sel:
            return
        self.app.q.set(sel[0])
        self.app.refresh()
        self.app.tree.selection_set(sel[0])
        self.app.choose()
        self.app.show_main()

    def lookup(self):
        q = self.lq.get().strip()
        self.items = self.s.search(q, limit=300) if q else []
        self.matches["values"] = [f"{i['ko']} | {i['en']} | {i['id']}" for i in self.items]
        if self.items:
            self.matches.current(0)
            self.show_sources()
        else:
            self.matches.set("검색 결과 없음")
            self.lt.delete(*self.lt.get_children())
            self.rows = []

    def show_sources(self):
        self.lt.delete(*self.lt.get_children())
        self.prob.set("")
        idx = self.matches.current()
        if idx < 0:
            return
        self.rows = self.p.sources(self.items[idx]["id"])
        for j, r in enumerate(self.rows):
            self.lt.insert(
                "",
                "end",
                iid=str(j),
                values=(
                    r["location"],
                    r["container"],
                    "미확인" if r["probability"] is None else f"{r['probability'] * 100:g}%",
                    r["source"],
                    r["version"],
                ),
            )
        self.lr.set(
            "기록 없음: 허가된 획득처 JSON을 가져오세요."
            if not self.rows
            else "표시된 출처와 버전을 확인하세요. 확률 미확인 자료는 수치 계산에 사용하지 않습니다."
        )

    def select_source(self, *_):
        sel = self.lt.selection()
        if sel:
            p = self.rows[int(sel[0])]["probability"]
            self.prob.set("" if p is None else str(p * 100))

    def import_sources(self):
        p = filedialog.askopenfilename(parent=self.win, filetypes=[("획득처 JSON", "*.json")])
        if not p:
            return
        try:
            n = self.p.import_sources(p)
            messagebox.showinfo("가져오기", f"{n}개 획득처 저장", parent=self.win)
            self.show_sources()
        except Exception as e:
            messagebox.showerror("가져오기 실패", str(e), parent=self.win)

    def calc(self):
        try:
            chance, mean, n90 = loot_estimate(float(self.prob.get()) / 100, int(self.n.get()))
            self.lr.set(
                f"1개 이상 획득 확률 {chance:.2%} / 첫 성공 평균 {'불가' if mean is None else f'{mean:.2f}회'} / 90% 이상 필요 횟수 {fmt(n90)}\n독립·고정 확률 가정, 실제 스폰/수량/중복 컨테이너 미반영."
            )
        except ValueError:
            messagebox.showerror("입력 오류", "0~100% 및 1~1,000,000회 정수를 입력하세요.", parent=self.win)
