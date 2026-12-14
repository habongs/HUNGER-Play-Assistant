"""Explicit, one-shot OCR jobs and an editable review of inventory totals."""

import ctypes
import queue
import sqlite3
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import inventory
import tooltip_icons
from planner_ui import table, fmt
from win_ocr import recognize


MODES = {"툴팁 조회": None, "창고 총량": "stash", "가방 총량": "bag"}
LANGS = {"자동": "auto", "한국어": "ko", "영어": "en"}


class ScanWindow:
    def __init__(self, app):
        self.app, self.s = app, app.s
        self.win = win = tk.Toplevel(app.root)
        win.title("HUNGER · 툴팁 및 재고 인식")
        win.geometry("1000x660")
        win.minsize(860, 570)
        self.job = self.draft = self.region = self.picker = None
        self.updating = False
        self.editor = None
        self.items = {}
        self.mode = tk.StringVar(value="툴팁 조회")
        self.lang = tk.StringVar(value="자동")
        self.auto = tk.BooleanVar()
        self.remember_icons = tk.BooleanVar()
        self.armed = tk.BooleanVar()
        self.armed.trace_add("write", lambda *_: self.app.arm_hotkey(self.armed.get()))
        self.status = tk.StringVar(value="이미지를 선택하거나 아이템 이름과 수량을 한 줄씩 입력하세요.")
        self.area = tk.StringVar(value="영역 미지정")

        def bar():
            row = ttk.Frame(win, padding=(12, 5))
            row.pack(fill="x")
            return row

        def button(parent, text, command):
            b = ttk.Button(parent, text=text, command=command)
            b.pack(side="left", padx=(0, 6))
            return b

        row = bar()
        ttk.Label(row, text="로컬 OCR", style="Heading.TLabel").pack(side="left", padx=(0, 18))
        button(row, "슬롯 분석", self.app.open_slots)
        for mode in MODES:
            ttk.Radiobutton(row, text=mode, variable=self.mode, value=mode, command=self.reset).pack(
                side="left", padx=5
            )
        ttk.Combobox(row, textvariable=self.lang, values=list(LANGS), width=8, state="readonly").pack(
            side="right"
        )
        ttk.Label(row, text="인식 언어  ").pack(side="right")
        row = bar()
        button(row, "이미지 열기", self.file)
        button(row, "화면 영역 지정", self.select_area)
        ttk.Checkbutton(row, text="F8 허용", variable=self.armed, command=self.arm).pack(side="left", padx=6)
        button(row, "영역 1회 인식 F8", self.capture)
        button(row, "중지", self.stop)
        ttk.Label(row, textvariable=self.area).pack(side="left")
        ttk.Label(
            bar(),
            text="이 창은 F8로 한 번씩 인식합니다. 마우스만으로 인식하려면 관리창의 마우스 인식 모드를 켜세요.",
        ).pack(anchor="w")
        row = bar()
        self.automatic = ttk.Checkbutton(row, text="총량 자동 반영", variable=self.auto, state="disabled")
        self.automatic.pack(side="left")
        self.remember = ttk.Checkbutton(row, text="툴팁 아이콘 기억", variable=self.remember_icons)
        self.remember.pack(side="left", padx=(8, 2))
        self.forget = button(row, "툴팁 기억 지우기", self.forget_icons)
        ttk.Label(
            row,
            text="기억을 켜면 이미지를 여러 장 선택할 수 있습니다. 총량은 전체 수량만 사용하세요.",
            wraplength=465,
        ).pack(side="left")
        row = bar()
        self.text = tk.Text(row, height=3, width=50, wrap="none", undo=True, font=("맑은 고딕", 10))
        self.text.pack(side="left", fill="x", expand=True, padx=(0, 8))
        button(row, "입력 내용 분석", self.parse_text)
        button(row, "초기화", self.reset)
        self.tree = table(
            win,
            [
                ("raw", "인식한 행", 210),
                ("name", "아이템", 160),
                ("old", "기존", 64),
                ("new", "총량", 64),
                ("state", "상태", 235),
            ],
            height=7,
        )
        self.tree.bind("<<TreeviewSelect>>", self.choose)
        row = bar()
        self.filter = ttk.Entry(row, width=14)
        self.filter.pack(side="left")
        self.filter.bind("<Return>", self.lookup)
        button(row, "ID 검색", self.lookup)
        self.names = ttk.Combobox(row, state="readonly", width=12)
        self.names.pack(side="left", fill="x", expand=True, padx=6)
        self.qty = ttk.Entry(row, width=9)
        self.qty.pack(side="left", padx=(0, 6))
        button(row, "행 수정", self.correct)
        button(row, "행 제외", self.exclude)
        row = bar()
        button(row, "선택 아이템 조회", self.show_item)
        self.apply_button = button(row, "검토한 총량 반영", self.commit)
        self.apply_button.configure(state="disabled")
        button(row, "최근 동기화 되돌리기", self.undo)
        ttk.Label(win, textvariable=self.status, foreground="#16543e", padding=12, wraplength=820).pack(
            fill="x"
        )
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Unmap>", self.unmap)
        win.bind("<Escape>", lambda _: self.stop())

    def unmap(self, event):
        if event.widget == self.win:
            self.stop()

    def reset(self):
        self.stop()
        self.clear()
        self.automatic.configure(state="disabled" if self.tooltip else "normal")
        for widget in (self.remember, self.forget):
            widget.configure(state="normal" if self.tooltip else "disabled")
        self.status.set(
            "툴팁은 조회만 합니다."
            if self.tooltip
            else "표시된 각 행의 수량이 해당 품목의 전체 수량인지 확인하세요."
        )

    def clear(self):
        self.draft = None
        self.tree.delete(*self.tree.get_children())
        self.text.delete("1.0", "end")
        self.names.set("")
        self.names["values"] = ()
        self.qty.delete(0, "end")
        self.apply_button.configure(state="disabled")

    @property
    def tooltip(self):
        return MODES[self.mode.get()] is None

    def stop(self):
        if self.job:
            self.job.set()
            self.job = None
            self.text.configure(state="normal")
        if self.picker:
            self.picker.destroy()
            self.picker = None
        self.armed.set(False)
        self.auto.set(False)
        self.status.set("인식 중지 · F8과 자동 반영이 꺼졌습니다.")

    def close(self):
        self.stop()
        self.win.destroy()

    def file(self):
        if self.job:
            return
        folder = Path(__file__).resolve().parent / "Import" / "툴팁"
        multi = self.tooltip and self.remember_icons.get()
        select = filedialog.askopenfilenames if multi else filedialog.askopenfilename
        paths = select(
            initialdir=str(folder) if self.tooltip and folder.is_dir() else None,
            parent=self.win, title="툴팁과 선택한 칸이 함께 있는 이미지 1~80장" if multi else "툴팁 또는 총량 이미지",
            filetypes=[("이미지", "*.png *.jpg *.jpeg *.bmp")]
        )
        if not paths:
            return
        if not multi or len(paths) == 1:
            self.start(path=paths[0] if multi else paths)
        elif len(paths) > 80:
            self.status.set("한 번에 80장까지 선택하세요.")
        else:
            self.start(batch=paths)

    def forget_icons(self):
        if self.job or self.app.pending:
            return
        if messagebox.askyesno("툴팁 기억 지우기", "자동으로 기억한 툴팁 아이콘 후보만 지울까요?\n"
                               "직접 확인한 ID, 참고 파일과 개인 재고는 유지됩니다.", parent=self.win):
            with self.s.db:
                self.s.set(tooltip_icons.TOOLTIPS, "{}")
            self.status.set("툴팁 기억을 지웠습니다. 열려 있는 슬롯 화면은 다시 분석하세요.")

    def arm(self):
        if not self.armed.get():
            self.stop()
        else:
            self.app.hover.stop()
            if not self.region:
                self.armed.set(False)
                self.select_area()

    def select_area(self):
        if sys.platform != "win32" or self.job or self.picker:
            return
        self.app.hover.stop()
        self.armed.set(False)
        user = ctypes.windll.user32
        x, y, w, h = [user.GetSystemMetrics(i) for i in (76, 77, 78, 79)]
        popup = self.picker = tk.Toplevel(self.win)
        popup.overrideredirect(True)
        popup.geometry(f"{w}x{h}+{x}+{y}")
        popup.attributes("-topmost", True)
        popup.attributes("-alpha", 0.38)
        canvas = tk.Canvas(popup, cursor="crosshair", bg="#112b27", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        canvas.create_text(
            30 - x,
            30 - y,
            text="인식할 영역을 드래그하세요  ·  Esc 취소",
            fill="white",
            anchor="nw",
            font=("맑은 고딕", 16, "bold"),
        )
        origin = []

        def drag(event):
            if origin:
                canvas.delete("rect")
                canvas.create_rectangle(*origin, event.x, event.y, outline="white", width=3, tags="rect")

        def finish(event):
            if not origin:
                return
            left, right = sorted((origin[0], event.x))
            top, bottom = sorted((origin[1], event.y))
            region = (canvas.winfo_rootx() + left, canvas.winfo_rooty() + top, right - left, bottom - top)
            popup.destroy()
            self.picker = None
            if min(region[2:]) < 10:
                self.status.set("너비와 높이가 각각 10픽셀 이상인 영역을 선택하세요.")
                return
            self.region = region
            self.area.set(f"{region[0]}, {region[1]}  ·  {region[2]} × {region[3]} px")
            self.armed.set(True)
            self.status.set("영역 지정 완료 · F8을 누를 때마다 한 번만 인식합니다.")

        canvas.bind("<ButtonPress-1>", lambda e: origin.extend([e.x, e.y]))
        canvas.bind("<B1-Motion>", drag)
        canvas.bind("<ButtonRelease-1>", finish)
        popup.bind("<Escape>", lambda _: self.stop())
        popup.grab_set()
        popup.focus_force()

    def capture(self):
        if self.armed.get() and self.region and not self.picker:
            self.start(region=self.region)
        else:
            self.status.set("먼저 화면 영역을 지정하고 F8을 허용하세요.")

    def version(self):
        return self.s.db.total_changes, self.s.db.execute("PRAGMA data_version").fetchone()[0]

    def start(self, *, batch=None, **request):
        if self.job or self.updating or not self.win.winfo_viewable() or self.app.pending:
            self.status.set("인식 창을 표시하고 진행 중인 작업이 끝난 후 시도하세요.")
            return
        learning = self.tooltip and self.remember_icons.get()
        if batch and not learning:
            return
        self.app.hover.stop()
        self.clear()
        self.text.configure(state="disabled")
        if self.tooltip and not batch:
            self.app.hudtext.configure(text="툴팁 확인 중…")
        self.status.set("이 기기에서 한 번 인식 중…  ·  Esc 중지")
        result = queue.SimpleQueue()
        cancel = self.job = threading.Event()
        language = LANGS[self.lang.get()]
        request["tooltip" if self.tooltip else "reject_tooltip"] = True
        version, auto = self.version(), self.auto.get()
        observations = []
        progress = queue.SimpleQueue()

        def run():
            try:
                for index, path in enumerate(batch or [None], 1):
                    if cancel.is_set():
                        return
                    if batch:
                        request["path"] = path
                        progress.put(index)
                    icons = []
                    if learning:
                        request["icon_out"] = icons
                    try:
                        lines = recognize(**request, language=language, cancel=cancel)
                    except (ValueError, RuntimeError, OSError):
                        if not batch:
                            raise
                        continue
                    if len(icons) == 1:
                        observations.append((icons[0], lines))
                result.put([] if batch else lines)
            except Exception as error:
                result.put(error)

        def finish():
            if self.job is not cancel:
                return
            if not self.win.winfo_viewable():
                self.stop()
                return
            while not progress.empty():
                self.status.set(f"툴팁 {progress.get_nowait()}/{len(batch)}장 대조 중 · Esc로 전체 취소")
            try:
                lines = result.get_nowait()
            except queue.Empty:
                self.app.root.after(60, finish)
                return
            self.job = None
            self.text.configure(state="normal")
            if self.tooltip and not batch:
                self.app.hudtext.configure(text="툴팁을 확인하세요. 인식 창에서 후보 선택")
            if isinstance(lines, Exception):
                self.status.set(str(lines))
                return
            self.text.insert("1.0", "\n".join(lines))
            if self.version() != version or self.app.pending:
                self.status.set("인식 중 DB가 바뀌었습니다. 입력 내용을 다시 분석하세요.")
                return
            if not batch:
                self.analyze(lines, "image" if "path" in request else "screen", auto and self.auto.get())
            if learning and self.tooltip and self.remember_icons.get():
                try:
                    n = tooltip_icons.learn(self.s, observations)
                except (ValueError, sqlite3.Error) as exc:
                    self.status.set(f"툴팁 아이콘 기억 실패 · {exc}")
                    return
                if batch:
                    self.status.set(f"입력 {len(batch)}장 · 아이콘 후보 {n}종 · 중복·미확인·실패 제외 · "
                                    "재고 변경 없음 · 슬롯을 다시 분석하세요.")
                else:
                    self.status.set(self.status.get() + (" · 아이콘 기억 완료" if n else " · 아이콘 연결 보류"))
            elif batch:
                self.status.set("툴팁 기억이 꺼져 저장하지 않았습니다.")

        threading.Thread(target=run, daemon=False).start()
        self.app.root.after(60, finish)

    def parse_text(self):
        if not self.job:
            self.analyze(self.text.get("1.0", "end-1c").splitlines(), "text", False)

    def analyze(self, lines, source, auto):
        self.draft = None
        self.raw = self.text.get("1.0", "end-1c")
        self.tree.delete(*self.tree.get_children())
        self.apply_button.configure(state="disabled")
        try:
            self.draft = inventory.preview(self.s, lines, MODES[self.mode.get()] or "stash", source)
        except ValueError as error:
            self.status.set(str(error))
            return
        if not self.draft.entries:
            self.status.set("인식된 문자가 없습니다. 영역 또는 언어를 확인하세요.")
            return
        self.items = {r["id"]: r for r in self.s.db.execute("SELECT * FROM items WHERE active=1")}
        self.draw()
        if self.tooltip:
            matches = [e.item_id for e in self.draft.entries if e.item_id]
            if len(matches) == 1:
                self.app.display_item(matches[0])
                self.status.set("툴팁 일치 · " + self.items[matches[0]]["ko"] + " · 재고 변경 없음")
            else:
                self.status.set("조회할 행과 아이템 ID를 선택하세요. 재고 변경 없음")
        elif auto and len(self.draft.entries) == 1:
            self.status.set("단일 행은 툴팁이나 일부 묶음일 수 있습니다. 전체 보유량인지 확인 후 직접 반영하세요.")
        elif auto and not any(self.draft.problems(automatic=True)):
            self.commit(automatic=True)

    def draw(self):
        self.editor = None
        self.tree.delete(*self.tree.get_children())
        issues = list(self.draft.problems(automatic=self.auto.get()))
        for i, e in enumerate(self.draft.entries):
            item = self.items.get(e.item_id)
            old = "—" if self.tooltip else fmt(self.draft.before(e.item_id))
            reason = e.reason if self.tooltip or not e.item_id else issues[i] or e.reason
            label = f"{item['ko']} · {e.item_id}" if e.corrected else item["ko"] if item else "검토"
            self.tree.insert("", "end", iid=str(i), values=(e.text, label, old, fmt(e.qty), reason))
        if self.draft.entries:
            self.tree.selection_set("0")
        ready = self.draft.entries and not self.tooltip and not any(self.draft.problems())
        self.apply_button.configure(state="normal" if ready else "disabled")
        self.status.set(
            f"{self.mode.get()} · {len(issues)}행 · 검토 필요 {sum(map(bool, issues))}행 · 표의 총량만 반영합니다."
        )

    def index(self):
        sel = self.tree.selection()
        return int(sel[0]) if self.draft and sel else None

    def candidates(self, keys, confirmed=False):
        self.keys = list(keys)
        self.names["values"] = [f"{self.items[k]['ko']}  ·  {self.items[k]['en']}  ·  {k}" for k in self.keys]
        self.names.set("")
        if self.keys and confirmed:
            self.names.current(0)

    def choose(self, *_):
        i = self.index()
        if i is None:
            return
        e = self.draft.entries[i]
        self.filter.delete(0, "end")
        self.candidates([e.item_id] if e.item_id else e.candidates, confirmed=bool(e.item_id))
        self.qty.delete(0, "end")
        if e.qty is not None:
            self.qty.insert(0, str(e.qty))
        self.editor = self.edit_state()

    def edit_state(self):
        return self.index(), self.names.get(), self.qty.get()

    def lookup(self, *_):
        if self.index() is not None:
            self.candidates(r["id"] for r in self.s.search(self.filter.get()) if r["id"] in self.items)

    def show_item(self):
        if self.index() is not None and self.names.current() >= 0:
            self.app.display_item(self.keys[self.names.current()])

    def correct(self):
        i = self.index()
        if i is None or self.tooltip:
            self.status.set("창고 또는 가방 모드에서 수정할 행을 선택하세요.")
            return
        if self.names.current() < 0:
            self.status.set("먼저 아이템을 검색해 선택하세요.")
            return
        try:
            self.draft.correct(i, self.keys[self.names.current()], int(self.qty.get()))
            self.draw()
        except ValueError:
            self.status.set("0~1,000,000 사이의 정수 수량을 입력하세요.")

    def exclude(self):
        i = self.index()
        if i is not None:
            self.draft.entries.pop(i)
            self.draw()

    def commit(self, automatic=False):
        if self.tooltip or not self.draft or self.job or self.app.pending:
            return
        draft = self.draft
        if not automatic and self.text.get("1.0", "end-1c") != self.raw:
            self.status.set("입력 내용이 변경되었습니다. 입력 내용 분석을 다시 누르세요.")
            return
        if not automatic and self.editor and self.editor != self.edit_state():
            self.status.set("선택 아이템 또는 수량의 수정 내용을 먼저 행 수정으로 반영하세요.")
            return
        self.updating = True
        try:
            if not automatic and not messagebox.askyesno(
                "재고 총량 확인",
                f"{self.mode.get()} {len(draft.entries)}행을 표의 수량으로 바꿉니까?\n"
                "보이지 않는 스택을 포함한 품목별 총량이어야 합니다.",
                parent=self.win,
            ):
                return
            if self.draft is not draft or self.app.pending:
                return
            n = inventory.apply(self.s, draft, automatic=automatic)
        except (ValueError, sqlite3.Error) as error:
            self.status.set(str(error))
            return
        finally:
            self.updating = False
        self.clear()
        self.app.stock_changed()
        self.status.set(f"{self.mode.get()} · {'자동' if automatic else '검토 후'} 반영 완료 · {n}품목 변경")

    def undo(self):
        if self.job:
            return
        rows = inventory.last_batch(self.s)
        if not rows:
            self.status.set("되돌릴 동기화가 없습니다.")
            return
        row = rows[0]
        place = "창고" if row["place"] == "stash" else "가방"
        if messagebox.askyesno(
            "최근 동기화 취소",
            f"{row['seen'][:19]} UTC · {place} {len(rows)}품목을 이전 수량으로 되돌립니까?",
            parent=self.win,
        ):
            try:
                n = inventory.undo(self.s, row["batch"])
            except (ValueError, sqlite3.Error) as error:
                self.status.set(str(error))
                return
            self.reset()
            self.app.stock_changed()
            self.status.set(f"{place} {n}품목을 이전 상태로 되돌렸습니다.")
