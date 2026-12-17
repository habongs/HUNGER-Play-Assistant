"""Interactive local PNG map with zoom/pan, category layers, quest/item focus, hover tooltips, and routing.

Zero copyrighted map tiles, scraped coordinate datasets, or in-game GPS/memory reading:
operates strictly on user-provided/local PNG maps and personal profile-scoped markers.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import sqlite3
import struct
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from planner_ui import table
from quest_names import QuestNames
from recommendation import ACTIVE_QUEST_STATUSES, evaluate_item

from core import vision_ops as cv2

if cv2.HAS_NATIVE_VISION:
    import numpy as np
    HAS_CV2 = True
else:  # pragma: no cover
    cv2 = None
    np = None
    HAS_CV2 = False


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

MAP_CATEGORIES: dict[str, tuple[str, str]] = {
    "quest": ("퀘스트 목표", "#F59E0B"),
    "item": ("파밍 아이템", "#53F291"),
    "container": ("컨테이너/획득처", "#38BDF8"),
    "key": ("열쇠/잠금문", "#EAB308"),
    "extract": ("탈출구", "#14B8A6"),
    "bookmark": ("개인 북마크", "#F97316"),
}

FLOORS: tuple[tuple[int | None, str], ...] = (
    (None, "전체 층"),
    (0, "지상 (0F)"),
    (-1, "지하 (-1F)"),
    (1, "상층 (1F)"),
)


class FarmingMap:
    """Backward-compatible personal pin model + v0.7.0 profile-scoped interactive bookmarks."""

    def __init__(self, store, data, *, map_name: str = ""):
        if not 24 <= len(data) <= MAX_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"):
            raise ValueError("32 MB 이하의 PNG 지도를 선택하세요.")
        self.width, self.height = struct.unpack(">II", data[16:24])
        if (
            not self.width
            or not self.height
            or max(self.width, self.height) > 8192
            or self.width * self.height > 4096**2
        ):
            raise ValueError("지도는 한 변 8192px, 전체 4096 × 4096 픽셀 이하만 지원합니다.")
        self.map_id = hashlib.sha256(data).hexdigest()
        self.map_name = map_name or self.map_id[:12]
        self.store = store
        self.db = store.db
        self.db.execute(SCHEMA)

    def contains(self, x, y):
        return (
            type(x) is int
            and type(y) is int
            and 0 <= x < self.width
            and 0 <= y < self.height
        )

    # --- Legacy HA_map_pins API (preserved 100% intact) ---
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
            self.db.execute("DELETE FROM HA_map_pins WHERE map_id=? AND pin_id=?", (self.map_id, pin_id))

    def pins(self):
        return list(
            self.db.execute(
                """SELECT p.*, i.ko, i.active FROM HA_map_pins p LEFT JOIN items i ON i.id=p.item_id
                   WHERE p.map_id=? ORDER BY p.pin_id""",
                (self.map_id,),
            )
        )

    # --- v0.7.0 Profile-Scoped Interactive Markers (HA_MapBookmark) ---
    def add_marker(
        self,
        x: int,
        y: int,
        label: str,
        *,
        category: str = "bookmark",
        floor_level: int = 0,
        related_item_id: str | None = None,
        related_quest_id: str | None = None,
        memo: str = "",
        color_hex: str | None = None,
        source: str = "manual",
    ) -> int:
        if not self.contains(x, y):
            raise ValueError("지도 안에서 지점을 선택하세요.")
        if category not in MAP_CATEGORIES:
            raise ValueError(f"지원하지 않는 마커 분류입니다: {category}")
        cleaned = " ".join((label or "").split())
        if not 1 <= len(cleaned) <= 80:
            raise ValueError("장소/마커 이름을 1~80자로 입력하세요.")
        if related_item_id:
            if not self.db.execute(
                "SELECT 1 FROM items WHERE id=? AND active=1", (related_item_id,)
            ).fetchone():
                raise ValueError("현재 DB에 있는 활성 아이템을 선택하세요.")
        color = color_hex or MAP_CATEGORIES[category][1]
        pid = self.store.active_profile_id
        with self.db:
            cur = self.db.execute(
                """INSERT INTO HA_MapBookmark(
                    profile_id, map_key, floor_level, category, label, color_hex,
                    pos_x, pos_y, related_item_id, related_quest_id, memo, source
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    pid,
                    self.map_id,
                    int(floor_level),
                    category,
                    cleaned,
                    color,
                    float(x),
                    float(y),
                    related_item_id or None,
                    related_quest_id or None,
                    (memo or "").strip()[:300],
                    source,
                ),
            )
            return int(cur.lastrowid)

    def remove_marker(self, bookmark_id: int) -> None:
        pid = self.store.active_profile_id
        with self.db:
            self.db.execute(
                "DELETE FROM HA_MapBookmark WHERE bookmark_id=? AND map_key=? AND profile_id IN (?, 0)",
                (int(bookmark_id), self.map_id, pid),
            )

    def all_markers(
        self,
        *,
        categories: set[str] | None = None,
        floor_level: int | None = None,
        quest_id: str | None = None,
        item_id: str | None = None,
        query: str = "",
        deficit_only: bool = False,
        active_quests_only: bool = False,
    ) -> list[dict]:
        """Return unified list of profile HA_MapBookmark markers + legacy HA_map_pins with live deficit metadata."""
        pid = self.store.active_profile_id
        journal = self.store.planner.journal()
        active_qids = {k for k, q in journal.items() if q["state"] in ACTIVE_QUEST_STATUSES}
        q_items = {
            k: set(q["requirements"].keys())
            for k, q in journal.items()
        }

        out: list[dict] = []
        # 1. HA_MapBookmark rows for this profile (plus shared profile_id=0 imported map packs)
        for r in self.db.execute(
            """SELECT b.*, i.ko AS item_ko, i.en AS item_en, i.active AS item_active
               FROM HA_MapBookmark b
               LEFT JOIN items i ON i.id = b.related_item_id
               WHERE b.map_key=? AND b.profile_id IN (?, 0)
               ORDER BY b.bookmark_id""",
            (self.map_id, pid),
        ).fetchall():
            out.append({
                "uid": f"bm:{r['bookmark_id']}",
                "store_kind": "bookmark",
                "raw_id": int(r["bookmark_id"]),
                "x": int(round(r["pos_x"])),
                "y": int(round(r["pos_y"])),
                "floor": int(r["floor_level"]),
                "category": r["category"],
                "label": r["label"],
                "color_hex": r["color_hex"],
                "item_id": r["related_item_id"],
                "item_ko": r["item_ko"] or "",
                "item_active": bool(r["item_active"]) if r["related_item_id"] else True,
                "quest_id": r["related_quest_id"],
                "memo": r["memo"] or "",
                "source": r["source"] or "manual",
            })

        # 2. Legacy HA_map_pins rows (exposed as 'item' markers)
        for p in self.pins():
            out.append({
                "uid": f"pin:{p['pin_id']}",
                "store_kind": "legacy_pin",
                "raw_id": int(p["pin_id"]),
                "x": int(p["x"]),
                "y": int(p["y"]),
                "floor": 0,
                "category": "item",
                "label": p["location"],
                "color_hex": MAP_CATEGORIES["item"][1],
                "item_id": p["item_id"],
                "item_ko": p["ko"] or "",
                "item_active": bool(p["active"]),
                "quest_id": None,
                "memo": "",
                "source": "legacy_pin",
            })

        # Enrich with active character recommendation state (zero N+1 scans via shared cache!)
        qnorm = query.strip().lower()
        filtered: list[dict] = []
        for m in out:
            iid = m["item_id"]
            dec = None
            deficit = 0
            badge = ""
            linked_qids = set()
            if m["quest_id"]:
                linked_qids.add(m["quest_id"])
            if iid and m["item_active"]:
                try:
                    dec = evaluate_item(self.store, iid)
                    badge = dec.badge
                    if dec.has_active_quest and not dec.quest_uncertain and dec.additional_needed:
                        deficit = dec.additional_needed
                    elif dec.personal_target and dec.total_known_qty is not None and dec.total_known_qty < dec.personal_target:
                        deficit = dec.personal_target - dec.total_known_qty
                    for qk, req_ids in q_items.items():
                        if iid in req_ids:
                            linked_qids.add(qk)
                except ValueError:
                    pass
            m["decision"] = dec
            m["deficit"] = deficit
            m["badge"] = badge
            m["is_active_quest"] = bool(linked_qids & active_qids)
            m["linked_quests"] = tuple(sorted(linked_qids))

            if categories is not None and m["category"] not in categories:
                continue
            if floor_level is not None and m["floor"] != floor_level:
                continue
            if quest_id and quest_id not in linked_qids:
                continue
            if item_id and m["item_id"] != item_id:
                continue
            if deficit_only and deficit <= 0 and not m["is_active_quest"]:
                continue
            if active_quests_only and not m["is_active_quest"]:
                continue
            if qnorm:
                hay = f"{m['label']} {m['item_ko']} {m['item_id'] or ''} {m['quest_id'] or ''} {m['memo']}".lower()
                if qnorm not in hay:
                    continue
            filtered.append(m)
        return filtered

    def export_markers_json(self, path: str | Path) -> int:
        markers = [m for m in self.all_markers() if m["store_kind"] == "bookmark"]
        payload = {
            "schema_version": 1,
            "map_id": self.map_id,
            "map_name": self.map_name,
            "markers": [
                {
                    "x": m["x"],
                    "y": m["y"],
                    "floor": m["floor"],
                    "category": m["category"],
                    "label": m["label"],
                    "color_hex": m["color_hex"],
                    "item_id": m["item_id"],
                    "quest_id": m["quest_id"],
                    "memo": m["memo"],
                }
                for m in markers
            ],
        }
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return len(markers)

    def import_markers_json(self, path: str | Path) -> int:
        p = Path(path)
        if p.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("마커 JSON 파일 크기가 4MB를 초과합니다.")
        obj = json.loads(p.read_text(encoding="utf-8-sig"))
        if not isinstance(obj, dict) or obj.get("schema_version") != 1 or not isinstance(obj.get("markers"), list):
            raise ValueError("마커 JSON 형식이 올바르지 않습니다 (schema_version=1 필요).")
        added = 0
        for row in obj["markers"]:
            x, y = int(row["x"]), int(row["y"])
            if not self.contains(x, y):
                continue
            cat = row.get("category", "bookmark")
            if cat not in MAP_CATEGORIES:
                cat = "bookmark"
            iid = row.get("item_id")
            if iid and not self.db.execute("SELECT 1 FROM items WHERE id=? AND active=1", (iid,)).fetchone():
                iid = None
            self.add_marker(
                x,
                y,
                str(row.get("label", "마커")),
                category=cat,
                floor_level=int(row.get("floor", 0)),
                related_item_id=iid,
                related_quest_id=row.get("quest_id"),
                memo=str(row.get("memo", "")),
                color_hex=row.get("color_hex"),
                source="json_import",
            )
            added += 1
        return added

    def route(self, start):
        """Nearest remaining stop per needed item, assuming the bag is extracted."""
        if not self.contains(*start):
            raise ValueError("지도 안에서 출발점을 선택하세요.")
        deficits = {
            item["id"]: missing
            for item, _, _, _, missing, _, _, uncertain in self.store.planner.shopping_list()
            if not uncertain and missing is not None and missing > 0
        }
        # Collect candidate pins from both legacy HA_map_pins and interactive HA_MapBookmark
        candidates = [
            {"pin_id": p["pin_id"], "uid": f"pin:{p['pin_id']}", "x": p["x"], "y": p["y"],
             "location": p["location"], "item_id": p["item_id"], "ko": p["ko"], "active": p["active"]}
            for p in self.pins()
            if p["active"] and p["item_id"] in deficits
        ]
        for m in self.all_markers():
            if m["store_kind"] == "bookmark" and m["item_id"] in deficits and m["item_active"]:
                candidates.append({
                    "pin_id": m["raw_id"], "uid": m["uid"], "x": m["x"], "y": m["y"],
                    "location": m["label"], "item_id": m["item_id"], "ko": m["item_ko"], "active": 1,
                })
        stops = []
        x, y = start
        while candidates:
            pin = min(candidates, key=lambda p: (p["x"] - x) ** 2 + (p["y"] - y) ** 2)
            stops.append((pin, deficits[pin["item_id"]]))
            x, y = pin["x"], pin["y"]
            candidates = [p for p in candidates if p["item_id"] != pin["item_id"]]
        return stops


class MapWindow:
    """Interactive Local Map Window (zoom/pan, layers, quest/item focus, hover tooltips, routing)."""

    def __init__(self, app):
        self.app = app
        self.s = app.s
        self.map: FarmingMap | None = None
        self.photo = None
        self.image = None
        self._bgr = None
        self._zoom: float = 1.0
        self.scale: float = 1.0  # image pixels per canvas pixel (1 / zoom)
        self.point: tuple[int, int] | None = None
        self.start: tuple[int, int] | None = None
        self._drag_origin: tuple[int, int] | None = None
        self._dragged: bool = False
        self._focus_quest_id: str | None = None
        self._focus_item_id: str | None = None
        self._marker_by_uid: dict[str, dict] = {}
        self._canvas_pin_pos: list[tuple[float, float, dict]] = []
        self._tooltip_win: tk.Toplevel | None = None

        self.win = tk.Toplevel(app.root)
        self.win.title("HUNGER · 인터랙티브 파밍 지도 (로컬 전용)")
        self.win.geometry("1220x780")
        self.win.minsize(920, 620)
        self.win.bind("<Destroy>", self.release_images)

        # --- Top toolbar ---
        bar = ttk.Frame(self.win, padding=(10, 8, 10, 4))
        bar.pack(fill="x")
        ttk.Button(bar, text="지도 PNG 열기", command=self.open_map).pack(side="left")
        folder = Path(__file__).resolve().parent / "Import" / "지도"
        self._local_maps = sorted(folder.glob("*.png"))
        if self._local_maps:
            menu = ttk.Menubutton(bar, text="로컬 지도 선택")
            choices = tk.Menu(menu, tearoff=False)
            for path in self._local_maps:
                choices.add_command(label=path.stem, command=lambda p=path: self.open_map(p))
            menu.configure(menu=choices)
            menu.pack(side="left", padx=(4, 0))

        ttk.Button(bar, text="−", width=3, command=lambda: self.set_zoom(self._zoom / 1.25)).pack(side="left", padx=(10, 1))
        self.zoom_var = tk.StringVar(self.win, "100%")
        ttk.Label(bar, textvariable=self.zoom_var, width=6, anchor="center").pack(side="left")
        ttk.Button(bar, text="+", width=3, command=lambda: self.set_zoom(self._zoom * 1.25)).pack(side="left", padx=(1, 4))
        ttk.Button(bar, text="화면 맞춤", command=self.fit_view).pack(side="left", padx=2)
        ttk.Button(bar, text="100%", command=lambda: self.set_zoom(1.0)).pack(side="left", padx=2)

        self.fit = tk.BooleanVar(self.win, True)
        ttk.Label(bar, text="층").pack(side="left", padx=(10, 3))
        self.floor_var = tk.StringVar(self.win, FLOORS[0][1])
        floor_cb = ttk.Combobox(bar, state="readonly", width=11, values=[f[1] for f in FLOORS], textvariable=self.floor_var)
        floor_cb.pack(side="left")
        floor_cb.bind("<<ComboboxSelected>>", lambda _: self.refresh())

        ttk.Button(bar, text="핀 JSON 가져오기", command=self.import_json).pack(side="right", padx=2)
        ttk.Button(bar, text="핀 JSON 내보내기", command=self.export_json).pack(side="right", padx=2)
        ttk.Button(bar, text="새로 고침", command=self.refresh).pack(side="right", padx=4)

        self.status = tk.StringVar(self.win, "사용 권한이 있는 PNG 지도를 열거나 상단 '로컬 지도 선택'을 이용하세요.")
        ttk.Label(self.win, textvariable=self.status, padding=(12, 0, 12, 4), foreground="#15524b").pack(anchor="w")

        # --- Interactive Layer & Quest Filter Bar ---
        layers = ttk.Frame(self.win, padding=(10, 2, 10, 6))
        layers.pack(fill="x")
        ttk.Label(layers, text="레이어:").pack(side="left", padx=(0, 4))
        self.layer_vars: dict[str, tk.BooleanVar] = {}
        for cat, (lbl, col) in MAP_CATEGORIES.items():
            var = tk.BooleanVar(self.win, True)
            self.layer_vars[cat] = var
            tk.Label(layers, text="●", fg=col, font=("맑은 고딕", 10, "bold")).pack(side="left")
            ttk.Checkbutton(layers, text=lbl, variable=var, command=self.refresh).pack(side="left", padx=(0, 6))

        self.deficit_only_var = tk.BooleanVar(self.win, False)
        ttk.Checkbutton(layers, text="부족·진행 퀘스트만", variable=self.deficit_only_var, command=self.refresh).pack(
            side="left", padx=(6, 6)
        )
        self.route_var = tk.BooleanVar(self.win, True)
        ttk.Checkbutton(layers, text="가까운 순 경로(직선)", variable=self.route_var, command=self.refresh).pack(side="left")

        # --- Main Paned Body ---
        body = ttk.Panedwindow(self.win, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        map_frame = ttk.Frame(body)
        body.add(map_frame, weight=3)
        self.canvas = tk.Canvas(map_frame, bg="#152126", highlightthickness=0, width=1, height=1)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Button-1>", self._on_left_down)
        self.canvas.bind("<B1-Motion>", self._on_left_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_left_up)
        self.canvas.bind("<Button-3>", lambda e: self.canvas.scan_mark(e.x, e.y))
        self.canvas.bind("<B3-Motion>", lambda e: self.canvas.scan_dragto(e.x, e.y, gain=1))
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Motion>", self._on_hover_motion)
        self.canvas.bind("<Leave>", lambda _: self._hide_tooltip())
        ttk.Label(
            map_frame,
            text="휠 확대/축소 · 좌/우 드래그 이동 · 클릭으로 지점 선택 · 마커 위 마우스 올리면 상세 정보 표시",
        ).pack(pady=(4, 0))

        # --- Right Interactive Sidebar (Quest/Item Focus + Marker Creator + Route Table) ---
        side = ttk.Frame(body, padding=(8, 0, 0, 0))
        body.add(side, weight=2)

        # Focus & Search box (HUNGER Companion quest/item filter pattern)
        flt_box = ttk.LabelFrame(side, text="퀘스트 · 아이템 집중 보기", padding=6)
        flt_box.pack(fill="x", pady=(0, 6))
        self.quest_filter_var = tk.StringVar(self.win, "(전체 퀘스트)")
        self.quest_filter_cb = ttk.Combobox(flt_box, state="readonly", textvariable=self.quest_filter_var)
        self.quest_filter_cb.pack(fill="x", pady=(0, 4))
        self.quest_filter_cb.bind("<<ComboboxSelected>>", self._on_quest_filter)
        self._quest_filter_ids: list[str | None] = [None]

        srow = ttk.Frame(flt_box)
        srow.pack(fill="x")
        self.map_search_var = tk.StringVar(self.win, "")
        se = ttk.Entry(srow, textvariable=self.map_search_var)
        se.pack(side="left", fill="x", expand=True)
        self.map_search_var.trace_add("write", lambda *_: self.refresh())
        ttk.Button(srow, text="필터 해제", command=self.clear_focus).pack(side="left", padx=(4, 0))

        self.focus_info_var = tk.StringVar(self.win, "")
        ttk.Label(flt_box, textvariable=self.focus_info_var, wraplength=340, foreground="#15524b").pack(
            anchor="w", pady=(4, 0)
        )

        # Marker creation box
        add_box = ttk.LabelFrame(side, text="선택 지점 · 마커 등록", padding=6)
        add_box.pack(fill="x", pady=(0, 6))
        self.coords = tk.StringVar(self.win, "지도에서 지점을 선택하세요.")
        ttk.Label(add_box, textvariable=self.coords, wraplength=340).pack(anchor="w")
        ttk.Button(add_box, text="선택 지점을 출발점으로 지정", command=self.set_start).pack(fill="x", pady=(4, 6))

        r1 = ttk.Frame(add_box)
        r1.pack(fill="x", pady=2)
        ttk.Label(r1, text="분류").pack(side="left")
        self.cat_var = tk.StringVar(self.win, MAP_CATEGORIES["item"][0])
        self._cat_keys = list(MAP_CATEGORIES.keys())
        self.cat_cb = ttk.Combobox(
            r1, state="readonly", width=14, values=[MAP_CATEGORIES[k][0] for k in self._cat_keys], textvariable=self.cat_var
        )
        self.cat_cb.pack(side="left", padx=4)
        ttk.Label(r1, text="장소명").pack(side="left")
        self.location = ttk.Entry(r1)
        self.location.pack(side="left", fill="x", expand=True, padx=(4, 0))

        search = ttk.Frame(add_box)
        search.pack(fill="x", pady=3)
        self.query = ttk.Entry(search)
        self.query.pack(side="left", fill="x", expand=True)
        self.query.bind("<Return>", self.lookup)
        ttk.Button(search, text="아이템 검색", command=self.lookup).pack(side="left", padx=(4, 0))
        self.combo = ttk.Combobox(add_box, state="readonly", width=36)
        self.combo.pack(fill="x")

        r2 = ttk.Frame(add_box)
        r2.pack(fill="x", pady=3)
        ttk.Label(r2, text="메모").pack(side="left")
        self.memo_entry = ttk.Entry(r2)
        self.memo_entry.pack(side="left", fill="x", expand=True, padx=(4, 0))
        ttk.Button(add_box, text="마커 / 북마크 추가", command=self.add).pack(fill="x", pady=(4, 0))

        # Pin / Route list
        self.tree = table(
            side,
            [("order", "순서", 42), ("cat", "분류", 70), ("location", "장소", 95), ("item", "아이템/연결", 115), ("qty", "부족", 46)],
            height=7,
        )
        self.tree.bind("<<TreeviewSelect>>", self.select)
        ttk.Button(side, text="선택한 마커 삭제", command=self.remove).pack(fill="x", pady=(2, 4))

        self.lookup()
        self._load_quest_filter_options()
        # Automatically load first local map if available in Import/지도 (never breaks unit tests where none/custom is loaded)
        if self._local_maps and not getattr(app, "_skip_autoload_map", False):
            # Do not auto-open inside headless unit tests if root is withdrawn
            try:
                if app.root.winfo_viewable():
                    self.open_map(self._local_maps[0])
            except tk.TclError:
                pass

    def release_images(self, event):
        if event.widget is self.win:
            self._hide_tooltip()
            self.image = self.photo = self._bgr = None

    def _load_quest_filter_options(self):
        qnames = QuestNames(self.s)
        self._quest_filter_ids = [None]
        labels = ["(전체 퀘스트)"]
        for qkey, q in sorted(
            qnames.journal.items(),
            key=lambda kv: (kv[1]["state"] not in ACTIVE_QUEST_STATUSES, kv[0]),
        ):
            prefix = "★ " if q["state"] in ACTIVE_QUEST_STATUSES else ""
            self._quest_filter_ids.append(qkey)
            labels.append(f"{prefix}{qnames.label(qkey)}")
        self.quest_filter_cb["values"] = labels
        if self._focus_quest_id in self._quest_filter_ids:
            self.quest_filter_cb.current(self._quest_filter_ids.index(self._focus_quest_id))
        else:
            self.quest_filter_cb.current(0)

    def _on_quest_filter(self, *_):
        idx = self.quest_filter_cb.current()
        self._focus_quest_id = self._quest_filter_ids[idx] if 0 <= idx < len(self._quest_filter_ids) else None
        self.refresh()

    def clear_focus(self):
        self._focus_quest_id = None
        self._focus_item_id = None
        self.map_search_var.set("")
        self.quest_filter_cb.current(0)
        self.focus_info_var.set("")
        self.refresh()

    def focus_target(self, *, quest_id: str | None = None, item_id: str | None = None):
        """Deep-link focus from Planner or Main Window (e.g. Child's Play -> Thick Branch)."""
        self._load_quest_filter_options()
        self._focus_quest_id = quest_id
        self._focus_item_id = item_id
        if quest_id and quest_id in self._quest_filter_ids:
            self.quest_filter_cb.current(self._quest_filter_ids.index(quest_id))
        else:
            self.quest_filter_cb.current(0)
        info_parts = []
        if item_id:
            try:
                dec = evaluate_item(self.s, item_id)
                info_parts.append(f"집중 아이템: {dec.name_ko} ({dec.badge})")
                if dec.additional_needed:
                    info_parts.append(f"추가 {dec.additional_needed}개 필요")
                sources = self.s.planner.sources(item_id)
                if sources:
                    info_parts.append("획득처: " + ", ".join(s["container"] for s in sources[:2]))
            except ValueError:
                pass
        if quest_id:
            qnames = QuestNames(self.s)
            info_parts.insert(0, f"집중 퀘스트: {qnames.label(quest_id)}")
        self.focus_info_var.set(" · ".join(info_parts))
        self.refresh()
        # Center on first matching pin if present
        if self._marker_by_uid:
            first_uid = next(iter(self._marker_by_uid))
            self._center_on_marker(self._marker_by_uid[first_uid])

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
            p = Path(path)
            with p.open("rb") as file:
                data = file.read(MAX_BYTES + 1)
            model = FarmingMap(self.s, data, map_name=p.stem)
            photo = tk.PhotoImage(master=self.win, data=data, format="png")
            bgr = None
            if HAS_CV2:
                arr = np.frombuffer(data, dtype=np.uint8)
                bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        except (OSError, ValueError, sqlite3.Error, tk.TclError) as exc:
            messagebox.showerror("지도 열기 실패", str(exc), parent=self.win)
            return
        self.map, self.photo, self._bgr = model, photo, bgr
        self.start = self.point = None
        self.coords.set(f"지도: {model.map_name} ({model.width}×{model.height}) · 지점을 클릭하세요.")
        self.fit_view()

    def fit_view(self):
        if self.map is None:
            return
        self.canvas.update_idletasks()
        cw = max(200, self.canvas.winfo_width())
        ch = max(200, self.canvas.winfo_height())
        if HAS_CV2 and self._bgr is not None:
            z = min(1.0, cw / self.map.width, ch / self.map.height)
            self.set_zoom(max(0.25, z))
        else:
            self.fit.set(True)
            self.render()

    def set_zoom(self, zoom: float):
        if self.map is None:
            return
        z = max(0.25, min(4.0, float(zoom)))
        self._zoom = z
        self.scale = 1.0 / z
        self.zoom_var.set(f"{int(round(z * 100))}%")
        self.render()

    def render(self):
        if self.map is None:
            return
        c = self.canvas
        c.update_idletasks()
        if HAS_CV2 and self._bgr is not None:
            nw = max(16, int(round(self.map.width * self._zoom)))
            nh = max(16, int(round(self.map.height * self._zoom)))
            interp = cv2.INTER_AREA if self._zoom < 1.0 else cv2.INTER_LINEAR
            resized = cv2.resize(self._bgr, (nw, nh), interpolation=interp)
            rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
            ppm = f"P6\n{nw} {nh}\n255\n".encode("ascii") + rgb.tobytes()
            self.image = tk.PhotoImage(master=self.win, data=ppm, format="PPM")
            self.scale = self.map.width / float(nw)
        else:
            step = 1
            if self.fit.get():
                step = max(1, math.ceil(max(self.map.width / max(1, c.winfo_width()), self.map.height / max(1, c.winfo_height()))))
            self.scale = float(step)
            self._zoom = 1.0 / self.scale
            self.zoom_var.set(f"{int(round(self._zoom * 100))}%")
            self.image = self.photo.subsample(step) if step > 1 else self.photo
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self.image)
        c.configure(scrollregion=(0, 0, self.image.width(), self.image.height()))
        self.refresh()

    def _on_wheel(self, event):
        if self.map is None:
            return
        factor = 1.18 if event.delta > 0 else (1.0 / 1.18)
        self.set_zoom(self._zoom * factor)

    def _on_left_down(self, event):
        self._drag_origin = (event.x, event.y)
        self._dragged = False
        self.canvas.scan_mark(event.x, event.y)

    def _on_left_drag(self, event):
        if self._drag_origin is None:
            return
        if max(abs(event.x - self._drag_origin[0]), abs(event.y - self._drag_origin[1])) >= 6:
            self._dragged = True
            self._hide_tooltip()
            self.canvas.scan_dragto(event.x, event.y, gain=1)

    def _on_left_up(self, event):
        if not self._dragged:
            self.pick(event)
        self._drag_origin = None
        self._dragged = False

    def pick(self, event):
        if self.map:
            x = int(round(self.canvas.canvasx(event.x) * self.scale))
            y = int(round(self.canvas.canvasy(event.y) * self.scale))
            if self.map.contains(x, y):
                self.mark(x, y)

    def mark(self, x, y):
        self.point = (x, y)
        self.coords.set(f"선택 지점  ({x}, {y})")
        self.canvas.delete("cursor")
        cx, cy = x / self.scale, y / self.scale
        self.canvas.create_oval(cx - 11, cy - 11, cx + 11, cy + 11, outline="white", width=2, tags="cursor")

    def set_start(self):
        if not self.point:
            self.coords.set("먼저 지도에서 출발점을 선택하세요.")
            return
        self.start = self.point
        self.refresh()

    def add(self):
        if self.map is None or self.point is None:
            self.coords.set("지도와 지점을 먼저 선택하세요.")
            return
        cat_idx = self.cat_cb.current()
        cat = self._cat_keys[cat_idx] if 0 <= cat_idx < len(self._cat_keys) else "bookmark"
        item_idx = self.combo.current()
        item_id = self.ids[item_idx] if 0 <= item_idx < len(self.ids) else None
        loc = self.location.get().strip()
        memo = self.memo_entry.get().strip()
        floor_sel = next((f[0] for f in FLOORS if f[1] == self.floor_var.get()), 0)
        floor_val = 0 if floor_sel is None else floor_sel
        try:
            # Backward-compatible: if simple item pin without quest/memo/floor, add to legacy HA_map_pins too
            if cat == "item" and item_id and not memo and floor_val == 0 and not self._focus_quest_id:
                self.map.add(*self.point, loc, item_id)
            else:
                self.map.add_marker(
                    *self.point,
                    loc or (self.s.db.execute("SELECT ko FROM items WHERE id=?", (item_id,)).fetchone()[0] if item_id else "마커"),
                    category=cat,
                    floor_level=floor_val,
                    related_item_id=item_id,
                    related_quest_id=self._focus_quest_id,
                    memo=memo,
                )
        except (ValueError, sqlite3.Error) as exc:
            messagebox.showerror("마커 추가 실패", str(exc), parent=self.win)
            return
        self.location.delete(0, "end")
        self.memo_entry.delete(0, "end")
        self.refresh()

    def _center_on_marker(self, m: dict):
        if not self.image:
            return
        c = self.canvas
        iw = max(1, self.image.width())
        ih = max(1, self.image.height())
        c.xview_moveto(max(0.0, m["x"] / self.scale - c.winfo_width() / 2.0) / iw)
        c.yview_moveto(max(0.0, m["y"] / self.scale - c.winfo_height() / 2.0) / ih)
        self.mark(m["x"], m["y"])
        extra = f" · {m['badge']}" if m["badge"] else ""
        self.coords.set(f"({m['x']}, {m['y']}) · {m['label']}{extra}")

    def select(self, *_):
        selected = self.tree.selection()
        if selected:
            m = self._marker_by_uid.get(selected[0])
            if m:
                self._center_on_marker(m)

    def remove(self):
        selected = self.tree.selection()
        if not selected:
            return
        m = self._marker_by_uid.get(selected[0])
        if not m:
            return
        if messagebox.askyesno("마커 삭제", f"'{m['label']}' 마커를 삭제할까요?", parent=self.win):
            if m["store_kind"] == "legacy_pin":
                self.map.remove(m["raw_id"])
            else:
                self.map.remove_marker(m["raw_id"])
            self.refresh()

    def import_json(self):
        if self.map is None:
            messagebox.showinfo("지도 필요", "먼저 지도를 열어 주세요.", parent=self.win)
            return
        p = filedialog.askopenfilename(parent=self.win, filetypes=[("마커 JSON", "*.json")])
        if not p:
            return
        try:
            n = self.map.import_markers_json(p)
            messagebox.showinfo("마커 가져오기", f"{n}개 마커를 지도에 추가했습니다.", parent=self.win)
            self.refresh()
        except Exception as exc:
            messagebox.showerror("가져오기 실패", str(exc), parent=self.win)

    def export_json(self):
        if self.map is None:
            return
        p = filedialog.asksaveasfilename(
            parent=self.win,
            defaultextension=".json",
            initialfile=f"{self.map.map_name}_markers.json",
            filetypes=[("마커 JSON", "*.json")],
        )
        if not p:
            return
        try:
            n = self.map.export_markers_json(p)
            messagebox.showinfo("마커 내보내기", f"{n}개 마커를 저장했습니다.", parent=self.win)
        except Exception as exc:
            messagebox.showerror("내보내기 실패", str(exc), parent=self.win)

    def _on_hover_motion(self, event):
        if not self._canvas_pin_pos:
            self._hide_tooltip()
            return
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        hit = None
        best_d2 = 15.0 * 15.0
        for px, py, m in self._canvas_pin_pos:
            d2 = (px - cx) ** 2 + (py - cy) ** 2
            if d2 <= best_d2:
                best_d2 = d2
                hit = m
        if hit is None:
            self._hide_tooltip()
            return
        lines = [f"{hit['label']}  ({MAP_CATEGORIES.get(hit['category'], ('마커', ''))[0]})"]
        if hit["item_ko"]:
            extra = f" · 부족 {hit['deficit']}개" if hit["deficit"] > 0 else ""
            lines.append(f"아이템: {hit['item_ko']} {hit['badge']}{extra}")
        if hit["quest_id"]:
            lines.append(f"퀘스트: {hit['quest_id']}")
        if hit["memo"]:
            lines.append(f"메모: {hit['memo']}")
        self._show_tooltip(event.x_root + 14, event.y_root + 14, "\n".join(lines))

    def _show_tooltip(self, x: int, y: int, text: str):
        if self._tooltip_win is None or not self._tooltip_win.winfo_exists():
            self._tooltip_win = tk.Toplevel(self.win)
            self._tooltip_win.overrideredirect(True)
            self._tooltip_win.attributes("-topmost", True)
            self._tooltip_label = tk.Label(
                self._tooltip_win,
                bg="#132126",
                fg="#f4faf7",
                justify="left",
                padx=8,
                pady=6,
                relief="solid",
                bd=1,
                font=("맑은 고딕", 9),
            )
            self._tooltip_label.pack()
        self._tooltip_label.configure(text=text)
        self._tooltip_win.geometry(f"+{x}+{y}")
        self._tooltip_win.deiconify()

    def _hide_tooltip(self):
        if self._tooltip_win is not None and self._tooltip_win.winfo_exists():
            self._tooltip_win.withdraw()

    def refresh(self):
        if self.catalog != (self.s.get("item_source_sha"), self.s.get("loc_hash")):
            self.lookup()
        self._load_quest_filter_options()
        if not self.map:
            return

        enabled_cats = {k for k, v in self.layer_vars.items() if v.get()}
        floor_sel = next((f[0] for f in FLOORS if f[1] == self.floor_var.get()), None)
        markers = self.map.all_markers(
            categories=enabled_cats,
            floor_level=floor_sel,
            quest_id=self._focus_quest_id,
            item_id=self._focus_item_id,
            query=self.map_search_var.get(),
            deficit_only=self.deficit_only_var.get(),
        )
        self._marker_by_uid = {m["uid"]: m for m in markers}
        stops = self.map.route(self.start) if (self.start and self.route_var.get()) else []
        order = {p["uid"]: (n, qty) for n, (p, qty) in enumerate(stops, 1)}

        self.tree.delete(*self.tree.get_children())
        c = self.canvas
        c.delete("pins")
        self._canvas_pin_pos.clear()

        if self.start and self.route_var.get():
            sx, sy = self.start[0] / self.scale, self.start[1] / self.scale
            for p, _ in stops:
                nx, ny = p["x"] / self.scale, p["y"] / self.scale
                c.create_line(sx, sy, nx, ny, width=3, fill="#84f7dc", arrow="last", tags="pins")
                sx, sy = nx, ny
            sx, sy = self.start[0] / self.scale, self.start[1] / self.scale
            c.create_oval(sx - 6, sy - 6, sx + 6, sy + 6, fill="#ffffff", outline="#14B8A6", width=2, tags="pins")
            c.create_text(sx, sy - 10, text="출발", fill="white", anchor="s", tags="pins")

        ordered_uids = [u for u in order if u in self._marker_by_uid] + [
            u for u in self._marker_by_uid if u not in order
        ]
        for uid in ordered_uids:
            m = self._marker_by_uid[uid]
            n, route_qty = order.get(uid, ("", ""))
            qty_disp = route_qty if route_qty != "" else (m["deficit"] if m["deficit"] > 0 else "")
            item_disp = m["item_ko"] if m["item_active"] else "비활성"
            if not item_disp and m["quest_id"]:
                item_disp = m["quest_id"].rsplit(" · ", 1)[-1]
            self.tree.insert(
                "",
                "end",
                iid=uid,
                values=(n, MAP_CATEGORIES.get(m["category"], ("마커", ""))[0], m["label"], item_disp, qty_disp),
            )

        # Draw distinct interactive marker shapes by category; highlight active-quest deficits with Q! ring
        for uid in reversed(ordered_uids):
            m = self._marker_by_uid[uid]
            n = order.get(uid, ("", ""))[0]
            px, py = m["x"] / self.scale, m["y"] / self.scale
            self._canvas_pin_pos.append((px, py, m))
            col = "#53F291" if (m["deficit"] > 0 and m["is_active_quest"]) else m["color_hex"]
            r = 10 if n else (8 if m["is_active_quest"] else 6)
            cat = m["category"]
            if m["is_active_quest"] and m["deficit"] > 0:
                c.create_oval(px - r - 4, py - r - 4, px + r + 4, py + r + 4, outline="#53F291", width=2, tags="pins")
            if cat == "extract":
                c.create_polygon(px, py - r, px - r, py + r, px + r, py + r, fill=col, outline="#0c1416", width=1, tags="pins")
            elif cat == "container":
                c.create_rectangle(px - r, py - r, px + r, py + r, fill=col, outline="#0c1416", width=1, tags="pins")
            elif cat in ("quest", "key"):
                c.create_polygon(px, py - r - 1, px + r + 1, py, px, py + r + 1, px - r - 1, py,
                                 fill=col, outline="#0c1416", width=1, tags="pins")
            else:
                c.create_oval(px - r, py - r, px + r, py + r, fill=col, outline="#0c1416", width=1, tags="pins")
            if n:
                c.create_text(px, py, text=str(n), fill="#0c1416", font=("맑은 고딕", 8, "bold"), tags="pins")

        if self.point:
            self.mark(*self.point)
        prof = self.s.profiles.active()
        route_msg = (
            f"가까운 순 추천 경로 {len(stops)}곳 (직선거리 기준 · 지형/층 이동 미반영)"
            if self.start
            else "출발점 지정 시 가까운 순 추천 경로 표시 (직선거리 기준 · 지형/층 이동 미반영)"
        )
        self.status.set(f"[{prof.display_tag}] {self.map.map_name} · 표시 마커 {len(markers)}개 · {route_msg}")
