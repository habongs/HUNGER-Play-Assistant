"""Read-only full-slot diagnostic window (v0.6.0).

Allows offline verification on saved screenshots (and engine comparison)
before live-game policy confirmation. Strictly read-only: NEVER writes to
personal stash/bag inventory tables.
"""

from __future__ import annotations

from pathlib import Path
import time
import tkinter as tk
from tkinter import filedialog, ttk

import grid
from loot_hint import COLORS, DEFAULT_PRICE, evaluate
import slot_scan
from tooltip_icons import TOOLTIPS, identify
from vision_v2 import HAS_OPENCV

if HAS_OPENCV:
    import numpy as np
    from core import vision_ops as cv2
    from vision_v2.engine import AsyncScreenAnalyzer, ScreenAnalysis, VisionV2Engine


LOCAL_IMPORT = Path(__file__).resolve().parent / "Import"

SCREEN_LABELS = {
    "stash_split": "창고 + 소지품",
    "weapon_locker": "무기 보관함 + 소지품",
    "standalone_inventory": "단독 소지품",
    "field_container": "필드 상자 (전리품)",
    "shop": "상점",
    "shop_or_container": "상점 / 상자",
    "unknown": "미확인 화면",
}

REGION_LABELS = {
    "stash": "창고",
    "weapon_locker": "무기 보관함",
    "bag": "가방",
    "field_container": "전리품",
    "shop": "상점",
    "equipment": "장비",
    "tool_belt": "공구 벨트",
    "unknown": "미분류",
}

STATUS_LABELS = {
    "matched": "인식",
    "uncertain": "미인식·불확실",
    "occluded": "가림",
    "empty": "빈칸",
}


def _load_local_refs() -> dict[bytes, str]:
    refs_path = LOCAL_IMPORT / "아이콘 후보.json"
    if refs_path.is_file():
        try:
            return slot_scan.decode_icons(refs_path.read_text(encoding="utf-8"))
        except OSError:
            return {}
    return {}


def _item_display_name(store, item_id: str | None) -> str:
    if not item_id:
        return ""
    row = store.db.execute("SELECT ko, en FROM items WHERE id=?", (item_id,)).fetchone()
    if not row:
        return item_id
    return row["ko"] or row["en"] or item_id


def analyze_legacy_readonly(store, path: Path, *, high_price: int = DEFAULT_PRICE) -> dict:
    """Read-only diagnostic analysis using the legacy v0.5.4 stdlib engine."""
    t0 = time.perf_counter()
    if HAS_OPENCV:
        bgr = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError("이미지를 읽지 못했습니다.")
        h, w = bgr.shape[:2]
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes()
    else:
        raise RuntimeError("기본 진단 미리보기에는 PNG 로드 모듈이 필요합니다.")

    stash_slots = grid.scan_grid(rgb, w, h)
    bag_slots = grid.scan_bag(rgb, w, h)

    active = {r[0] for r in store.db.execute("SELECT id FROM items WHERE active=1")}
    confirmed = slot_scan.decode_icons(store.get(slot_scan.ICONS, "{}"))
    tooltips = slot_scan.decode_icons(store.get(TOOLTIPS, "{}"))
    refs = _load_local_refs()

    rows = []
    region_counts: dict[str, tuple[int, int]] = {}
    for region, slots in (("stash", stash_slots), ("bag", bag_slots)):
        if not slots:
            continue
        occ_cnt = sum(1 for s in slots if s.blocked or s.occluded)
        region_counts[region] = (len(slots), occ_cnt)
        # Identify non-empty visible slots using legacy 75-byte matcher.
        vis_cells = []
        vis_indices = []
        for idx, s in enumerate(slots):
            if not s.blocked and not s.empty:
                vis_cells.append(slot_scan.Cell(s, slot_scan.signature(rgb, w, s)))
                vis_indices.append(idx)
        groups = [slot_scan.Group([c]) for c in vis_cells]
        matched_map, sources = identify(groups, active, confirmed, tooltips, refs) if groups else ({}, {})
        by_idx = {}
        for g_idx, slot_idx in enumerate(vis_indices):
            if g_idx in matched_map:
                by_idx[slot_idx] = (matched_map[g_idx], sources.get(g_idx, "legacy"))

        for idx, s in enumerate(slots):
            if s.blocked or s.occluded:
                rows.append(dict(
                    region=region, row=s.row, col=s.col, rect=(s.x, s.y, s.size, s.size),
                    status="occluded", item_id=None, name="가림 (미확인)", qty_text="",
                    confidence="-", source="occluded", priority="",
                ))
            elif s.empty:
                rows.append(dict(
                    region=region, row=s.row, col=s.col, rect=(s.x, s.y, s.size, s.size),
                    status="empty", item_id=None, name="", qty_text="",
                    confidence="-", source="empty", priority="",
                ))
            else:
                iid, src = by_idx.get(idx, (None, "uncertain"))
                qty_text = f"{s.qty}" if s.qty is not None else (f"{s.marker}:{s.number}" if s.number is not None else "")
                prio = ""
                if iid:
                    try:
                        prio = evaluate(store, iid, high_price).kind
                    except ValueError:
                        prio = ""
                rows.append(dict(
                    region=region, row=s.row, col=s.col, rect=(s.x, s.y, s.size, s.size),
                    status="matched" if iid else "uncertain",
                    item_id=iid, name=_item_display_name(store, iid) if iid else "미인식 / 불확실",
                    qty_text=qty_text, confidence="75B 일치" if iid else "0.00",
                    source=src, priority=prio,
                ))

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if stash_slots:
        screen_type = "stash_split"
    elif bag_slots and bag_slots[0].x < w * 0.25:
        screen_type = "standalone_inventory"
    elif bag_slots:
        screen_type = "shop_or_container"
    else:
        screen_type = "unknown"

    return dict(
        engine="기본 엔진 (v0.5.4)",
        screen_type=screen_type,
        region_counts=region_counts,
        rows=rows,
        elapsed_ms=elapsed_ms,
        cache_hit=False,
        reanalyzed=sum(1 for r in rows if r["status"] in ("matched", "uncertain")),
        image_size=(w, h),
    )


def format_v2_analysis(store, analysis: ScreenAnalysis, image_size: tuple[int, int]) -> dict:
    """Convert VisionV2Engine ScreenAnalysis into the read-only diagnostic view model."""
    id_by_pos = {(x.region, x.cell.x, x.cell.y): x for x in analysis.identified}
    region_counts: dict[str, list[int]] = {}
    rows = []
    for g in analysis.grids:
        tot, occ = region_counts.setdefault(g.region, [0, 0])
        region_counts[g.region] = [
            tot + len(g.cells),
            occ + sum(1 for c in g.cells if c.blocked or c.occluded),
        ]
        for c in g.cells:
            if c.blocked or c.occluded:
                rows.append(dict(
                    region=g.region, row=c.row, col=c.col, rect=(c.x, c.y, c.w, c.h),
                    status="occluded", item_id=None, name="가림 (미확인 · 재고 0 아님)", qty_text="",
                    confidence="-", source="occluded", priority="",
                ))
            elif c.empty:
                rows.append(dict(
                    region=g.region, row=c.row, col=c.col, rect=(c.x, c.y, c.w, c.h),
                    status="empty", item_id=None, name="", qty_text="",
                    confidence="-", source="empty", priority="",
                ))
            else:
                info = id_by_pos.get((g.region, c.x, c.y))
                match = info.match if info else None
                hint = info.hint if info else None
                iid = match.item_id if match else None
                qty_text = f"{c.qty}" if c.qty is not None else (f"{c.marker}:{c.number}" if c.number is not None else "")
                conf_text = f"{match.score:.2f} (+{match.margin:.2f})" if (match and iid) else (f"{match.score:.2f}" if match else "0.00")
                rows.append(dict(
                    region=g.region, row=c.row, col=c.col, rect=(c.x, c.y, c.w, c.h),
                    status="matched" if iid else "uncertain",
                    item_id=iid,
                    name=_item_display_name(store, iid) if iid else "미인식 / 불확실",
                    qty_text=qty_text,
                    confidence=conf_text,
                    source=match.source if match else "uncertain",
                    priority=hint.kind if hint else "",
                ))
    return dict(
        engine=f"OpenCV v0.6.0 (피치 {analysis.geometry.pitch}px / 슬롯 {analysis.geometry.slot_size}px)",
        screen_type=analysis.screen_type,
        region_counts={k: (v[0], v[1]) for k, v in region_counts.items()},
        rows=rows,
        elapsed_ms=analysis.elapsed_ms,
        cache_hit=analysis.cache_hit,
        reanalyzed=analysis.reanalyzed_slots,
        image_size=image_size,
    )


class SlotDiagWindow:
    """Standalone read-only full-slot diagnostic window. Never writes to user inventory DB."""

    def __init__(self, app):
        self.app = app
        self.s = app.s
        self.win = win = tk.Toplevel(app.root)
        win.title("HUNGER · 읽기 전용 전체 슬롯 진단 (v0.6.0)")
        win.geometry("1160x760")
        win.minsize(920, 620)
        win.protocol("WM_DELETE_WINDOW", self.close)

        self.current_path: Path | None = None
        self.current_bgr = None
        self.last_report: dict | None = None
        self._photo = None
        self._scale = 1.0
        self._poll_id = None
        self._selected_rect = None

        self._engine = VisionV2Engine(self.s, references=_load_local_refs()) if HAS_OPENCV else None
        self._async = AsyncScreenAnalyzer(self._engine) if self._engine is not None else None

        top = ttk.Frame(win, padding=(12, 8, 12, 4))
        top.pack(fill="x")
        ttk.Label(top, text="전체 슬롯 진단 (읽기 전용)", style="Heading.TLabel").pack(side="left", padx=(0, 12))
        ttk.Button(top, text="이미지 열기 (PNG/JPG)", command=self.pick_image).pack(side="left", padx=3)
        ttk.Button(top, text="다시 분석", command=self.rerun).pack(side="left", padx=3)
        ttk.Button(top, text="학습 아이콘 새로고침", command=self.reload_library).pack(side="left", padx=3)

        self.engine_var = tk.StringVar(value="opencv" if HAS_OPENCV else "legacy")
        eng_combo = ttk.Combobox(
            top, state="readonly", width=18,
            values=["opencv", "legacy"] if HAS_OPENCV else ["legacy"],
            textvariable=self.engine_var,
        )
        eng_combo.pack(side="left", padx=(10, 4))
        eng_combo.bind("<<ComboboxSelected>>", lambda _: self.rerun())

        self.filter_var = tk.StringVar(value="비빈칸")
        flt = ttk.Combobox(
            top, state="readonly", width=12,
            values=["비빈칸", "전체", "인식됨", "미인식·불확실", "가림"],
            textvariable=self.filter_var,
        )
        flt.pack(side="right", padx=4)
        flt.bind("<<ComboboxSelected>>", lambda _: self._populate_table())
        ttk.Label(top, text="표시 필터").pack(side="right")

        notice = ttk.Frame(win, padding=(12, 0, 12, 4))
        notice.pack(fill="x")
        ttk.Label(
            notice,
            text="읽기 전용 진단 모드 · 사용자 창고/가방 재고 DB를 절대 수정하지 않습니다. 가려진 칸은 빈칸·0개로 추정하지 않습니다.",
            foreground="#8a4b08",
        ).pack(side="left")

        self.summary_var = tk.StringVar(value="저장된 게임 화면(창고·소지품·필드 상자·상점)을 선택해 전체 슬롯 인식을 검증하세요.")
        self.region_var = tk.StringVar(value="")
        info_frame = ttk.Frame(win, padding=(12, 2, 12, 6))
        info_frame.pack(fill="x")
        ttk.Label(info_frame, textvariable=self.summary_var, font=("맑은 고딕", 10, "bold"),
                  foreground="#15524b", wraplength=1100).pack(anchor="w")
        ttk.Label(info_frame, textvariable=self.region_var, foreground="#264653", wraplength=1100).pack(anchor="w")

        pane = ttk.Panedwindow(win, orient="horizontal")
        pane.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        left = ttk.Frame(pane)
        pane.add(left, weight=3)
        self.canvas = tk.Canvas(left, bg="#10181b", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self._draw_preview())

        right = ttk.Frame(pane)
        pane.add(right, weight=3)
        cols = ("region", "pos", "status", "name", "qty", "conf", "source")
        self.tree = ttk.Treeview(right, columns=cols, show="headings", selectmode="browse")
        for cid, label, width in (
            ("region", "영역", 72),
            ("pos", "행,열", 52),
            ("status", "상태", 86),
            ("name", "인식 아이템명", 165),
            ("qty", "수량", 52),
            ("conf", "신뢰도", 92),
            ("source", "출처", 95),
        ):
            self.tree.heading(cid, text=label)
            self.tree.column(cid, width=width, anchor="w" if cid == "name" else "center")
        scroll = ttk.Scrollbar(right, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select_row)
        self.tree.tag_configure("matched", background="#e3f4ec")
        self.tree.tag_configure("uncertain", background="#fff3d6")
        self.tree.tag_configure("occluded", background="#f1e4f8")
        self.tree.tag_configure("empty", foreground="#6b7280")

        self._row_rects: dict[str, tuple[int, int, int, int]] = {}

    def refresh(self):
        if self._async is not None:
            self._async.cancel_pending()
        self.reload_library()

    def reload_library(self):
        if self._engine is not None:
            self._engine.library.reload()
            self._engine.invalidate_cache()
        if self.current_path is not None:
            self.rerun()

    def pick_image(self):
        initial = str(LOCAL_IMPORT) if LOCAL_IMPORT.is_dir() else str(Path.home())
        selected = filedialog.askopenfilename(
            parent=self.win,
            title="진단할 게임 화면 선택 (읽기 전용 · DB 변경 없음)",
            initialdir=initial,
            filetypes=[("이미지 파일", "*.png *.jpg *.jpeg *.bmp")],
        )
        if selected:
            self.analyze_file(Path(selected))

    def analyze_file(self, path: Path):
        self.current_path = path
        if HAS_OPENCV:
            bgr = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
            if bgr is None:
                self.summary_var.set(f"이미지 로드 실패: {path.name}")
                return
            self.current_bgr = bgr
        self.rerun()

    def rerun(self):
        if self.current_path is None:
            return
        if self.engine_var.get() == "opencv" and self._async is not None and self.current_bgr is not None:
            self.summary_var.set(f"OpenCV v0.6.0 비동기 분석 중 · {self.current_path.name} ...")
            self._engine.invalidate_cache()
            self._async.submit(self.current_bgr, evaluate_hints=True, use_cache=True)
            self._schedule_poll()
        else:
            try:
                report = analyze_legacy_readonly(self.s, self.current_path)
                self._apply_report(report)
            except Exception as exc:
                self.summary_var.set(f"분석 실패 · {exc}")

    def _schedule_poll(self):
        if self._poll_id is not None:
            self.win.after_cancel(self._poll_id)
        self._poll_id = self.win.after(25, self._poll_async)

    def _poll_async(self):
        self._poll_id = None
        if self._async is None or not self.win.winfo_exists():
            return
        try:
            res = self._async.poll()
        except Exception as exc:
            self.summary_var.set(f"분석 오류 · {exc}")
            return
        if res is None:
            self._poll_id = self.win.after(25, self._poll_async)
            return
        _, analysis = res
        h, w = self.current_bgr.shape[:2]
        self._apply_report(format_v2_analysis(self.s, analysis, (w, h)))

    def _apply_report(self, report: dict):
        self.last_report = report
        rows = report["rows"]
        matched = sum(1 for r in rows if r["status"] == "matched")
        uncertain = sum(1 for r in rows if r["status"] == "uncertain")
        occluded = sum(1 for r in rows if r["status"] == "occluded")
        empty = sum(1 for r in rows if r["status"] == "empty")
        stype = SCREEN_LABELS.get(report["screen_type"], report["screen_type"])
        prof_tag = self.s.profiles.active().display_tag if hasattr(self.s, "profiles") else ""
        self.summary_var.set(
            f"[{prof_tag}] 화면 유형: {stype}   |   {report['engine']}   |   처리시간 {report['elapsed_ms']:.1f} ms"
            f"   |   인식 {matched} · 미인식/불확실 {uncertain} · 가림 {occluded} · 빈칸 {empty}"
        )
        parts = []
        for reg, (tot, occ) in report["region_counts"].items():
            label = REGION_LABELS.get(reg, reg)
            parts.append(f"{label} {tot}칸" + (f" (가림 {occ}칸)" if occ else ""))
        self.region_var.set("감지 영역: " + ("  ·  ".join(parts) if parts else "없음"))
        self._populate_table()
        self._draw_preview()

    def _populate_table(self):
        self.tree.delete(*self.tree.get_children())
        self._row_rects.clear()
        if not self.last_report:
            return
        mode = self.filter_var.get()
        for idx, r in enumerate(self.last_report["rows"]):
            st = r["status"]
            if mode == "비빈칸" and st == "empty":
                continue
            if mode == "인식됨" and st != "matched":
                continue
            if mode == "미인식·불확실" and st != "uncertain":
                continue
            if mode == "가림" and st != "occluded":
                continue
            iid = f"r{idx}"
            self._row_rects[iid] = r["rect"]
            self.tree.insert(
                "", "end", iid=iid, tags=(st,),
                values=(
                    REGION_LABELS.get(r["region"], r["region"]),
                    f"{r['row']},{r['col']}",
                    STATUS_LABELS.get(st, st),
                    r["name"],
                    r["qty_text"],
                    r["confidence"],
                    r["source"],
                ),
            )

    def _on_select_row(self, _event=None):
        sel = self.tree.selection()
        self._selected_rect = self._row_rects.get(sel[0]) if sel else None
        self._draw_preview()

    def _draw_preview(self):
        self.canvas.delete("all")
        if self.current_bgr is None or not HAS_OPENCV:
            return
        cw = max(100, self.canvas.winfo_width())
        ch = max(100, self.canvas.winfo_height())
        ih, iw = self.current_bgr.shape[:2]
        scale = min(cw / iw, ch / ih)
        self._scale = scale
        nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
        resized = cv2.resize(self.current_bgr, (nw, nh), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        ppm = f"P6\n{nw} {nh}\n255\n".encode("ascii") + rgb.tobytes()
        self._photo = tk.PhotoImage(master=self.win, data=ppm, format="PPM")
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo)

        if not self.last_report:
            return
        for r in self.last_report["rows"]:
            x, y, w, h = r["rect"]
            x1, y1, x2, y2 = x * scale, y * scale, (x + w) * scale, (y + h) * scale
            st = r["status"]
            if st == "matched":
                color = COLORS.get(r["priority"], "#2ec4b6")
                self.canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=2)
            elif st == "uncertain":
                self.canvas.create_rectangle(x1, y1, x2, y2, outline="#f59e0b", width=2, dash=(4, 2))
            elif st == "occluded":
                self.canvas.create_rectangle(x1, y1, x2, y2, outline="#c084fc", width=2, dash=(3, 3))
            else:
                self.canvas.create_rectangle(x1, y1, x2, y2, outline="#4b5563", width=1)
        if self._selected_rect:
            x, y, w, h = self._selected_rect
            self.canvas.create_rectangle(
                x * scale - 2, y * scale - 2, (x + w) * scale + 2, (y + h) * scale + 2,
                outline="#ffffff", width=3,
            )

    def close(self):
        if self._poll_id is not None:
            self.win.after_cancel(self._poll_id)
            self._poll_id = None
        if self._async is not None:
            self._async.close()
        if self.win.winfo_exists():
            self.win.destroy()
