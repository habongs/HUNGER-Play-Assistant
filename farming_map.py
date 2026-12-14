"""Personal PNG maps. No map tiles, spawn data or in-game location tracking."""
import hashlib
import math
from pathlib import Path
import sqlite3
import struct
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from planner_ui import table

SCHEMA = """
CREATE TABLE IF NOT EXISTS HA_map_pins(
    pin_id INTEGER PRIMARY KEY AUTOINCREMENT,
    map_id TEXT NOT NULL,
    x INTEGER NOT NULL, y INTEGER NOT NULL,
    location TEXT NOT NULL,
    item_id TEXT NOT NULL,
    UNIQUE(map_id, x, y, item_id)
);
"""
MAX_BYTES = 32 * 1024**2


class FarmingMap:
    def __init__(self, store, data):
        if not 24 <= len(data) <= MAX_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"):
            raise ValueError("32 MB 이하의 PNG 지도를 선택하세요.")
        self.width, self.height = struct.unpack(">II", data[16:24])
        if (not self.width or not self.height or max(self.width, self.height) > 8192
                or self.width * self.height > 4096**2):
            raise ValueError("지도는 한 변 8192px, 전체 4096 × 4096 픽셀 이하만 지원합니다.")
        self.map_id = hashlib.sha256(data).hexdigest()
        self.store = store
        self.db = store.db
        self.db.execute(SCHEMA)

    def contains(self, x, y):
        return (type(x) is int and type(y) is int
                and 0 <= x < self.width and 0 <= y < self.height)

    def add(self, x, y, location, item_id):
        if not self.contains(x, y):
            raise ValueError("지도 안에서 지점을 선택하세요.")
        if not isinstance(location, str) or not 1 <= len(location.strip()) <= 80 or not location.isprintable():
            raise ValueError("장소 이름을 1~80자로 입력하세요.")
        if not isinstance(item_id, str) or not self.db.execute(
            "SELECT 1 FROM items WHERE id=? AND active=1", (item_id,)
        ).fetchone():
            raise ValueError("현재 DB에 있는 아이템을 선택하세요.")
        with self.db:
            result = self.db.execute(
                """INSERT INTO HA_map_pins(map_id,x,y,location,item_id) VALUES(?,?,?,?,?)
                   ON CONFLICT(map_id,x,y,item_id) DO NOTHING""",
                (self.map_id, x, y, location.strip(), item_id),
            )
            if not result.rowcount:
                raise ValueError("이 지점에 같은 아이템이 이미 등록되어 있습니다.")
            return result.lastrowid

    def remove(self, pin_id):
        with self.db:
            self.db.execute("DELETE FROM HA_map_pins WHERE map_id=? AND pin_id=?",
                            (self.map_id, pin_id))

    def pins(self):
        return list(self.db.execute(
            """SELECT p.*, i.ko, i.active FROM HA_map_pins p LEFT JOIN items i ON i.id=p.item_id
               WHERE p.map_id=? ORDER BY p.pin_id""", (self.map_id,)
        ))

    def route(self, start):
        """Nearest remaining stop per needed item, assuming the bag is extracted."""
        if not self.contains(*start):
            raise ValueError("지도 안에서 출발점을 선택하세요.")
        deficits = {
            item["id"]: missing
            for item, _, _, _, missing, _, _, uncertain in self.store.planner.shopping_list()
            if not uncertain and missing is not None and missing > 0
        }
        pins = [p for p in self.pins() if p["active"] and p["item_id"] in deficits]
        stops = []
        x, y = start
        while pins:
            pin = min(pins, key=lambda p: (p["x"] - x)**2 + (p["y"] - y)**2)
            stops.append((pin, deficits[pin["item_id"]]))
            x, y = pin["x"], pin["y"]
            pins = [p for p in pins if p["item_id"] != pin["item_id"]]
        return stops


class MapWindow:
    def __init__(self, app):
        self.app = app
        self.s = app.s
        self.map = self.point = self.start = None
        self.win = tk.Toplevel(app.root)
        self.win.title("HUNGER · 개인 파밍 지도")
        self.win.geometry("1080x700")
        self.win.minsize(820, 560)
        self.win.bind("<Destroy>", self.release_images)
        bar = ttk.Frame(self.win, padding=10)
        bar.pack(fill="x")
        ttk.Button(bar, text="지도 PNG 열기", command=self.open_map).pack(side="left")
        folder = Path(__file__).resolve().parent / "Import" / "지도"
        library = sorted(folder.glob("*.png"))
        if library:
            menu = ttk.Menubutton(bar, text="내 지도")
            choices = tk.Menu(menu, tearoff=False)
            for path in library:
                choices.add_command(label=path.stem, command=lambda p=path: self.open_map(p))
            menu.configure(menu=choices)
            menu.pack(side="left", padx=(5, 0))
        self.fit = tk.BooleanVar(self.win, True)
        ttk.Checkbutton(bar, text="축소 보기", variable=self.fit, command=self.render).pack(side="left", padx=8)
        ttk.Button(bar, text="재고·경로 새로 고침", command=self.refresh).pack(side="right")
        self.status = tk.StringVar(self.win, "사용 권한이 있는 PNG 지도를 열어 주세요.")
        ttk.Label(bar, textvariable=self.status).pack(side="left", padx=6)
        side = ttk.Frame(self.win, padding=(0, 0, 10, 8))
        side.pack(side="right", fill="y")
        frame = ttk.Frame(self.win, padding=(10, 0, 10, 10))
        frame.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(frame, bg="#152126", highlightthickness=0, width=1, height=1)
        self.canvas.bind("<Button-1>", self.pick)
        self.canvas.bind("<Button-3>", lambda e: self.canvas.scan_mark(e.x, e.y))
        self.canvas.bind("<B3-Motion>", lambda e: self.canvas.scan_dragto(e.x, e.y, gain=1))
        self.canvas.pack(fill="both", expand=True)
        ttk.Label(frame, text="왼쪽 클릭으로 지점 선택 · 오른쪽 드래그로 지도 이동").pack(pady=(6, 0))

        ttk.Label(side, text="내 북마크", style="Heading.TLabel").pack(anchor="w")
        self.coords = tk.StringVar(self.win, "지도에서 지점을 선택하세요.")
        ttk.Label(side, textvariable=self.coords, wraplength=330).pack(anchor="w", pady=5)
        ttk.Button(side, text="선택 지점을 출발점으로 지정", command=self.set_start).pack(fill="x")
        ttk.Label(side, text="장소 이름").pack(anchor="w", pady=(10, 2))
        self.location = ttk.Entry(side)
        self.location.pack(fill="x")
        search = ttk.Frame(side)
        search.pack(fill="x", pady=5)
        self.query = ttk.Entry(search)
        self.query.pack(side="left", fill="x", expand=True)
        self.query.bind("<Return>", self.lookup)
        ttk.Button(search, text="아이템 검색", command=self.lookup).pack(side="left", padx=(4, 0))
        self.combo = ttk.Combobox(side, state="readonly", width=38)
        self.combo.pack(fill="x")
        ttk.Button(side, text="북마크 추가", command=self.add).pack(fill="x", pady=5)
        self.tree = table(side, [("order", "순서", 46), ("location", "장소", 100),
                                 ("item", "아이템", 126), ("qty", "부족", 50)], height=5)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        ttk.Button(side, text="선택한 북마크 삭제", command=self.remove).pack(fill="x")
        ttk.Label(side, wraplength=330, text=(
            "출발점에서 직선거리로 가까운 순서입니다. 창고와 가방 합계가 목표보다 적은 품목마다 "
            "한 곳만 표시합니다. 미확인 수량, 지형, 실제 출현 여부는 반영하지 않습니다."
        )).pack(anchor="w", pady=6)
        self.lookup()

    def release_images(self, event):
        # The main window can retain this controller after its Toplevel is closed.
        if event.widget is self.win:
            self.image = self.photo = None

    def lookup(self, *_):
        self.catalog = self.s.get("item_source_sha"), self.s.get("loc_hash")
        rows = self.s.search(self.query.get(), limit=9070)
        self.ids = [i["id"] for i in rows]
        self.combo["values"] = [f"{i['ko']} · {i['id']}" for i in rows]
        if len(rows) == 1:
            self.combo.current(0)
        elif not self.query.get() and self.app.selected in self.ids:
            self.combo.current(self.ids.index(self.app.selected))
        else:
            self.combo.set("목록에서 아이템 선택" if rows else "검색 결과 없음")

    def open_map(self, path=None):
        if path is None:
            path = filedialog.askopenfilename(parent=self.win, filetypes=[("PNG 지도", "*.png")])
        if not path:
            return
        try:
            with open(path, "rb") as file:
                data = file.read(MAX_BYTES + 1)
            model = FarmingMap(self.s, data)
            photo = tk.PhotoImage(master=self.win, data=data, format="png")
        except (OSError, ValueError, sqlite3.Error, tk.TclError) as exc:
            messagebox.showerror("지도 열기 실패", str(exc), parent=self.win)
            return
        self.map, self.photo = model, photo
        self.start = self.point = None
        self.coords.set("지도에서 지점을 선택하세요.")
        self.render()

    def render(self):
        if self.map is None:
            return
        c = self.canvas
        c.update_idletasks()
        self.scale = 1
        if self.fit.get():
            self.scale = math.ceil(max(self.map.width / c.winfo_width(), self.map.height / c.winfo_height()))
        self.image = self.photo.subsample(self.scale) if self.scale > 1 else self.photo
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self.image)
        c.configure(scrollregion=(0, 0, self.image.width(), self.image.height()))
        c.xview_moveto(0)
        c.yview_moveto(0)
        self.refresh()

    def pick(self, event):
        if self.map:
            x = int(self.canvas.canvasx(event.x)) * self.scale
            y = int(self.canvas.canvasy(event.y)) * self.scale
            if self.map.contains(x, y):
                self.mark(x, y)

    def mark(self, x, y):
        self.point = (x, y)
        self.coords.set(f"선택 지점  ({x}, {y})")
        self.canvas.delete("cursor")
        x, y = x / self.scale, y / self.scale
        self.canvas.create_oval(x-11, y-11, x+11, y+11, outline="white", width=2, tags="cursor")

    def set_start(self):
        if not self.point:
            self.coords.set("먼저 지도에서 출발점을 선택하세요.")
            return
        self.start = self.point
        self.refresh()

    def add(self):
        index = self.combo.current()
        if self.point is None or index < 0:
            self.coords.set("지도 지점과 아이템을 먼저 선택하세요.")
            return
        try:
            self.map.add(*self.point, self.location.get(), self.ids[index])
        except (ValueError, sqlite3.Error) as exc:
            messagebox.showerror("북마크 추가 실패", str(exc), parent=self.win)
            return
        self.location.delete(0, "end")
        self.refresh()

    def select(self, *_):
        selected = self.tree.selection()
        if selected:
            pin = self.pins[int(selected[0])]
            c = self.canvas
            c.xview_moveto(max(0, pin["x"] / self.scale - c.winfo_width() / 2) / self.image.width())
            c.yview_moveto(max(0, pin["y"] / self.scale - c.winfo_height() / 2) / self.image.height())
            self.mark(pin["x"], pin["y"])
            self.coords.set(f"({pin['x']}, {pin['y']}) · {pin['item_id']}")

    def remove(self):
        selected = self.tree.selection()
        if selected and messagebox.askyesno("북마크 삭제", "선택한 북마크를 삭제할까요?", parent=self.win):
            self.map.remove(int(selected[0]))
            self.refresh()

    def refresh(self):
        if self.catalog != (self.s.get("item_source_sha"), self.s.get("loc_hash")):
            self.lookup()
        if not self.map:
            return
        self.pins = {p["pin_id"]: p for p in self.map.pins()}
        stops = self.map.route(self.start) if self.start else []
        order = {p["pin_id"]: (n, qty) for n, (p, qty) in enumerate(stops, 1)}
        self.tree.delete(*self.tree.get_children())
        c = self.canvas
        c.delete("pins")
        if self.start:
            x, y = (v / self.scale for v in self.start)
            for p, _ in stops:
                nx, ny = p["x"] / self.scale, p["y"] / self.scale
                c.create_line(x, y, nx, ny, width=3, fill="#84f7dc", arrow="last", tags="pins")
                x, y = nx, ny
            x, y = (v / self.scale for v in self.start)
            c.create_text(x, y, text="출발", fill="white", anchor="s", tags="pins")
        ordered = [*order, *(k for k in self.pins if k not in order)]
        for pin_id in ordered:
            p = self.pins[pin_id]
            n, qty = order.get(pin_id, ("", ""))
            name = p["ko"] if p["active"] else "비활성"
            self.tree.insert("", "end", iid=str(pin_id), values=(n, p["location"], name, qty))
        # Draw recommended stops last so another item at the same point cannot obscure them.
        for pin_id in reversed(ordered):
            p = self.pins[pin_id]
            n = order.get(pin_id, ("", ""))[0]
            x, y = p["x"] / self.scale, p["y"] / self.scale
            r = 9 if n else 5
            c.create_oval(x-r, y-r, x+r, y+r, fill="#84f7dc" if n else "#f7b24c", tags="pins")
            if n:
                c.create_text(x, y, text=n, tags="pins")
        if self.point:
            self.mark(*self.point)
        route = f"추천 경유지 {len(stops)}곳" if self.start else "출발점을 지정하면 경로가 표시됩니다."
        self.status.set(f"북마크 {len(self.pins)}개 · {route}")
