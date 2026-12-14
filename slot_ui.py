"""Review one or more local PNG viewports. All writes require verified totals."""

from pathlib import Path
import sqlite3
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import inventory
import slot_scan as scan
from quest_names import QuestNames


LOCAL = Path(__file__).resolve().parent / "Import"
PLACE = {"stash": "창고", "bag": "가방"}


def read_view(master, path, place):
    photo = tk.PhotoImage(master=master, data=scan.png_bytes(path), format="png")
    raw = master.tk.call(str(photo), "data", "-format", "ppm").split(b"\n", 3)[-1]
    return scan.viewport(raw, photo.width(), photo.height(), place)


class SlotWindow:
    def __init__(self, app):
        self.app, self.s = app, app.s
        self.win = win = tk.Toplevel(app.root)
        win.title("HUNGER · 창고와 가방 슬롯 분석")
        win.geometry("990x720")
        win.minsize(850, 590)
        win.bind("<Escape>", lambda _: self.reset())
        win.bind("<Unmap>", self.stop)
        self.token = None
        self.status = tk.StringVar()
        self.summary = tk.StringVar()
        self.detail = tk.StringVar()
        self.keep = tk.BooleanVar(value=True)

        def bar():
            line = ttk.Frame(win, padding=(12, 5))
            line.pack(fill="x")
            return line

        row = bar()
        ttk.Label(row, text="슬롯 분석", style="Heading.TLabel").pack(side="left", padx=(0, 16))
        for name, command in (
            ("창고 PNG 선택", lambda: self.pick("stash")),
            ("가방 PNG 선택", lambda: self.pick("bag")),
            ("창고 폴더 분석", self.folder),
            ("초기화", self.reset),
        ):
            ttk.Button(row, text=name, command=command).pack(side="left", padx=3)
        ttk.Label(bar(), text="창고는 같은 시점의 화면을 위에서 아래로 두 줄 이상 겹쳐 저장하세요. "
                  "파일명 순으로 연결합니다. 가방은 한 장만 선택하세요.").pack(anchor="w")
        ttk.Label(bar(), textvariable=self.summary, foreground="#15524b").pack(anchor="w")
        footer = ttk.Frame(win, padding=12)
        footer.pack(side="bottom", fill="x")
        ttk.Label(footer, textvariable=self.status, wraplength=790).pack(anchor="w", pady=(0, 5))
        ttk.Label(footer, textvariable=self.detail, foreground="#15524b", wraplength=800).pack(anchor="w", pady=(0, 5))
        row = ttk.Frame(footer)
        row.pack(fill="x")
        ttk.Label(row, text="아이템명 / ID").pack(side="left")
        self.query = ttk.Entry(row, width=17)
        self.query.pack(side="left", padx=6)
        self.query.bind("<Return>", self.lookup)
        ttk.Button(row, text="검색", command=self.lookup).pack(side="left")
        self.names = ttk.Combobox(row, state="readonly", width=32)
        self.names.pack(side="left", fill="x", expand=True, padx=6)
        self.names.bind("<<ComboboxSelected>>", self.describe)
        ttk.Label(row, text="전체 보유량").pack(side="left")
        self.qty = ttk.Entry(row, width=8)
        self.qty.pack(side="left", padx=6)
        ttk.Button(row, text="행 확인", command=self.confirm).pack(side="left")
        row = ttk.Frame(footer, padding=(0, 9, 0, 0))
        row.pack(fill="x")
        ttk.Checkbutton(row, text="반영할 때 아이콘 특징과 ID를 이 PC에 기억", variable=self.keep).pack(side="left")
        self.save = ttk.Button(row, text="확인한 총량만 반영", command=self.commit)
        self.save.pack(side="right")
        ttk.Button(row, text="선택 행 확인 취소", command=self.uncheck).pack(side="right", padx=6)
        body = ttk.Frame(win, padding=(12, 0))
        body.pack(fill="both", expand=True)
        ttk.Style(win).configure("Slot.Treeview", rowheight=46)
        self.tree = ttk.Treeview(body, style="Slot.Treeview", selectmode="browse",
                                 columns=("name", "count", "numbers", "total", "final"))
        for key, title, width in (
            ("#0", "그림", 76), ("name", "아이템 후보", 250), ("count", "칸", 55),
            ("numbers", "칸별 표시", 155), ("total", "표시 합", 80), ("final", "확인한 전체 보유량", 155)
        ):
            self.tree.column(key, width=width, anchor="w" if key == "name" else "center")
            self.tree.heading(key, text=title)
        scroll = ttk.Scrollbar(body, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.choose)
        self.tree.tag_configure("checked", background="#def1e7")
        self.reset()

    def stop(self, event):
        if event.widget == self.win and self.token:
            self.reset()

    def reset(self):
        self.token = self.draft = None
        self.tree.delete(*self.tree.get_children())
        self.images, self.groups, self.keys = [], [], []
        self.checked, self.hints = {}, {}
        self.save.configure(state="disabled")
        self.clear_editor()
        self.summary.set("화면에 온전히 보이는 80 px 칸만 읽습니다. 가려진 화면은 제외하세요.")
        self.status.set("그림이 비슷한 묶음은 직접 대조하세요. 숫자가 없거나 용량 등 다른 표시가 있으면 합계를 비워 둡니다.")

    def clear_editor(self):
        self.detail.set("")
        self.qty.delete(0, "end")
        self.query.delete(0, "end")
        self.names.set("")
        self.names.configure(values=())
        self.keys = []

    def folder(self):
        paths = list((LOCAL / "창고").glob("*.png"))
        if paths:
            self.start(paths, "stash")
        else:
            self.status.set("Import/창고 폴더에 PNG가 없습니다. 창고 PNG 선택으로 파일을 지정하세요.")

    def pick(self, place):
        base = LOCAL / ("창고" if place == "stash" else "변경 후")
        paths = filedialog.askopenfilenames(
            parent=self.win, initialdir=str(base) if base.is_dir() else None,
            title=PLACE[place] + " 화면 선택", filetypes=[("로컬 PNG", "*.png")],
        )
        if paths:
            self.start(paths, place)

    def start(self, paths, place):
        if self.app.pending:
            self.status.set("번역 갱신 후 시도하세요.")
            return
        paths = sorted(map(Path, paths), key=lambda p: p.name.casefold())
        if not 1 <= len(paths) <= (8 if place == "stash" else 1):
            self.status.set("창고는 1~8장, 가방은 1장을 선택하세요.")
            return
        if any(p.drive.startswith("\\") for p in paths):
            self.status.set("로컬 PNG만 선택하세요.")
            return
        self.reset()
        self.draft = inventory.preview(self.s, [], place, "image")
        token = self.token = object()
        self.summary.set("분석 중 · Esc로 취소")
        self.status.set("파일명 순서  " + " → ".join(p.name for p in paths))

        def step(i, cells, overlap):
            if token is not self.token:
                return
            try:
                incoming = read_view(self.win, paths[i], place)
                cells, count = scan.merge(cells, incoming) if cells else (incoming, 0)
                overlap += count
                if i + 1 < len(paths):
                    self.win.after(1, step, i + 1, cells, overlap)
                    return
                self.token = None
                self.present(cells, overlap)
            except (ValueError, OSError, tk.TclError, sqlite3.Error) as exc:
                self.reset()
                self.summary.set("분석 보류 · 재고 변경 없음")
                self.status.set(f"{paths[i].name} · {exc}")

        self.win.after(1, step, 0, [], 0)

    def present(self, cells, overlap):
        filled = sum(not c.slot.empty for c in cells)
        place = PLACE[self.draft.place]
        self.summary.set(f"{place}  ·  보이는 칸 {len(cells)}  ·  사용 {filled}  ·  빈칸 {len(cells) - filled}"
                         f"  ·  중복 제거 {overlap}칸  ·  화면 밖 수량은 미확인")
        if not filled:
            self.status.set("확인한 범위가 비었습니다. 기존 재고는 그대로 유지합니다.")
            return
        self.items = {r["id"]: r["ko"] for r in self.s.db.execute("SELECT id,ko FROM items WHERE active=1")}
        self.quests = QuestNames(self.s)
        learned = scan.decode_icons(self.s.get(scan.ICONS, "{}"))
        refs = {}
        path = LOCAL / "아이콘 후보.json"
        if path.is_file() and path.stat().st_size <= 1_000_000:
            refs = scan.decode_icons(path.read_text(encoding="utf-8"))
        self.groups = scan.group_icons(cells)
        for i, group in enumerate(self.groups):
            key = scan.suggestion(group, learned) or scan.suggestion(group, refs)
            if key in self.items:
                self.hints[i] = key
        order = sorted(range(len(self.groups)), key=lambda i: i not in self.hints)
        for i in order:
            image = tk.PhotoImage(master=self.win, data=self.groups[i].cells[0].image, format="ppm").subsample(2)
            self.images.append(image)
            self.tree.insert("", "end", iid=str(i), image=image)
            self.draw(i)
        self.tree.selection_set(str(order[0]))
        self.status.set(f"그림 {len(order)}종 · ID 후보 {len(self.hints)}종 · 같은 품목의 화면 밖 수량까지 확인한 후 행 확인을 누르세요."
                        if self.items else "데이터 관리에서 아이템 DB를 먼저 등록하세요.")

    def draw(self, i):
        group = self.groups[i]
        key, qty = self.checked.get(i, (self.hints.get(i), None))
        def label(s):
            if s.marker:
                return ("용량" if s.marker == "capacity" else "기타") + str(s.number or "")
            return str(s.qty) if s.qty is not None else "?"
        shown = " + ".join(label(c.slot) for c in group.cells)
        values = (self.items.get(key, "직접 검색"), len(group.cells), shown,
                  group.total if group.total is not None else "?", qty if qty is not None else "미확인")
        self.tree.item(str(i), values=values, tags=("checked",) if i in self.checked else ())
        self.save.configure(state="normal" if self.checked else "disabled")

    def index(self):
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def options(self, keys):
        self.keys = keys
        self.names.configure(values=[f"{self.items[k]} · {k}" for k in keys])
        self.names.set("")
        if len(keys) == 1:
            self.names.current(0)
        self.describe()

    def describe(self, *_):
        j = self.names.current()
        if j < 0 or not self.draft:
            self.detail.set("")
            return
        key = self.keys[j]
        before = self.draft.before(key)
        info = [f"저장된 {PLACE[self.draft.place]} 보유량  {before if before is not None else '?'}"]
        for quest, need in self.s.planner.requirements(key):
            amount = need["qty"]
            info.append(f"{self.quests.label(quest['key'])}  ×{amount if amount is not None else '?'}")
        self.detail.set("   /   ".join(info[:3]) + (f" 외 {len(info)-3}건" if len(info) > 3 else ""))

    def choose(self, *_):
        self.clear_editor()
        i = self.index()
        if i is None:
            return
        key, qty = self.checked.get(i, (self.hints.get(i), self.groups[i].total))
        if key:
            self.options([key])
        if qty is not None:
            self.qty.insert(0, str(qty))

    def lookup(self, *_):
        if self.index() is None:
            return
        self.options([r["id"] for r in self.s.search(self.query.get(), 100) if r["id"] in self.items])
        self.status.set(f"검색 결과 {len(self.keys)}개 · 아이템과 전체 보유량을 선택하고 행 확인을 누르세요.")

    def confirm(self):
        i, j = self.index(), self.names.current()
        amount = self.qty.get().strip()
        if i is None or j < 0 or not (1 <= len(amount) <= 7 and amount.isdecimal() and 1 <= int(amount) <= 1_000_000):
            self.status.set("아이템과 1~1,000,000 사이의 전체 보유량을 지정하세요. 0개는 관리창에서 직접 저장합니다.")
            return
        key = self.keys[j]
        if any(k == key for n, (k, _) in self.checked.items() if n != i):
            self.status.set("이미 확인한 ID입니다. 해당 품목은 한 행에 합친 전체 수량으로 확인하세요.")
            return
        self.checked[i] = (key, int(amount))
        self.qty.delete(0, "end")
        self.qty.insert(0, str(int(amount)))
        self.draw(i)
        self.status.set(f"{len(self.checked)}종 확인 · 아직 저장되지 않았습니다. 수정한 경우 행 확인을 다시 누르세요.")

    def uncheck(self):
        i = self.index()
        if i is not None:
            self.checked.pop(i, None)
            self.draw(i)
            self.choose()
            self.status.set(f"{len(self.checked)}종 확인 · 아직 저장되지 않았습니다.")

    def commit(self):
        if not self.checked or self.app.pending:
            return
        i, j = self.index(), self.names.current()
        if i in self.checked:
            key, qty = self.checked[i]
            if j < 0 or self.keys[j] != key or self.qty.get().strip() != str(qty):
                self.status.set("변경한 아이템 또는 수량을 행 확인으로 확정하세요.")
                return
        draft = self.draft
        draft.entries = [inventory.Entry("", (key,), key, qty, "슬롯 확인", True)
                         for key, qty in self.checked.values()]
        changes = []
        for key, qty in self.checked.values():
            before = draft.before(key)
            changes.append(f"{self.items[key]}   {before if before is not None else '?'} → {qty}")
        preview = "\n".join(changes[:12])
        if len(changes) > 12:
            preview += f"\n외 {len(changes)-12}종"
        if not messagebox.askyesno(
            "확인한 전체 보유량 반영",
            f"{PLACE[draft.place]} {len(changes)}종의 전체 수량을 교체합니다.\n"
            f"행 확인을 누른 값만 저장합니다. 화면 밖 수량도 포함했습니까?\n\n{preview}", parent=self.win
        ):
            return
        if self.draft is not draft or self.app.pending:
            return
        try:
            changed = inventory.apply(self.s, draft)
        except (ValueError, sqlite3.Error) as exc:
            self.status.set(str(exc))
            return
        note = ""
        if self.keep.get():
            try:
                scan.remember(self.s, [(self.groups[i].key, key) for i, (key, _) in self.checked.items()])
            except (ValueError, sqlite3.Error):
                note = " · 아이콘 기억 실패"
        self.reset()
        self.app.stock_changed()
        self.summary.set(f"재고 {changed}종 변경{note} · 툴팁 · 재고 OCR에서 최근 동기화 되돌리기 가능")
