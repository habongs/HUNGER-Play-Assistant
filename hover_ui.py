"""Opt-in hover mode, independent of the manual item editor and stock review."""

from datetime import datetime
from functools import partial
import json
from pathlib import Path
import sqlite3
import sys
import time
import tkinter as tk
from tkinter import filedialog, ttk

from hover import Session
from hover_border import Border
from hover_ocr import HoverOCR
from hover_target import WindowsTarget
from loot_hint import COLORS, DEFAULT_PRICE, LEGEND
from vision_v2 import HAS_OPENCV


AUTO = "HUNGER 자동 선택"
PRICE_KEY = "hover.price.v1"
ENGINE_KEY = "vision.engine.v1"
ENGINE_LABELS = {
    "legacy": "기본 엔진 (v0.5.4)",
    "opencv_v2": "OpenCV 엔진 (v0.6.1)",
}
LABEL_TO_ENGINE = {v: k for k, v in ENGINE_LABELS.items()}


class HoverBar:
    def __init__(self, app):
        self.app = app
        self.mode = tk.BooleanVar(value=False)
        self.bag = tk.BooleanVar(value=True)
        self.session = self.border = self.timer = None
        self.last_diag = None
        self.targets = {}
        self.message = tk.StringVar(value="마우스 인식 모드를 켜면 툴팁의 아이템 이름과 아이콘 특징을 이 PC에 연결합니다.")
        panel = ttk.Frame(app.root, padding=(12, 9, 12, 0))
        panel.pack(fill="x")
        self.switch = ttk.Checkbutton(panel, text="마우스 인식 모드", variable=self.mode,
                                      command=self.change_mode)
        self.switch.grid(row=0, column=0, sticky="w")
        self.combo = ttk.Combobox(panel, state="readonly", width=16, values=[AUTO],
                                  postcommand=self.choices)
        self.combo.set(AUTO)
        self.combo.grid(row=0, column=1, padx=8)
        self.combo.bind("<<ComboboxSelected>>", self.retarget)
        ttk.Label(panel, text="고가 기준").grid(row=0, column=2)
        self.price = tk.StringVar(value=app.s.get(PRICE_KEY, str(DEFAULT_PRICE)))
        self.entry = ttk.Entry(panel, width=7, textvariable=self.price, justify="right")
        self.entry.grid(row=0, column=3, padx=4)
        ttk.Label(panel, text="동/개").grid(row=0, column=4)
        self.bag_toggle = ttk.Checkbutton(panel, text="가방 칸 함께 읽기", variable=self.bag)
        self.bag_toggle.grid(row=0, column=5, sticky="w", padx=(10, 0))
        saved_engine = app.s.get(ENGINE_KEY, "legacy")
        if saved_engine == "opencv_v2" and not HAS_OPENCV:
            saved_engine = "legacy"
        self.engine_var = tk.StringVar(value=ENGINE_LABELS.get(saved_engine, ENGINE_LABELS["legacy"]))
        engine_choices = [ENGINE_LABELS["legacy"], ENGINE_LABELS["opencv_v2"]] if HAS_OPENCV else [ENGINE_LABELS["legacy"]]
        self.engine_combo = ttk.Combobox(panel, state="readonly", width=18, values=engine_choices,
                                         textvariable=self.engine_var)
        self.engine_combo.grid(row=0, column=6, padx=(8, 0))
        self.engine_combo.bind("<<ComboboxSelected>>", self.change_engine)
        self.diag_button = ttk.Button(panel, text="진단 저장", command=self.save_diag)
        self.diag_button.grid(row=0, column=7, padx=(6, 0))
        key = tk.Frame(panel, bg="#132126", padx=4, pady=3)
        key.grid(row=0, column=8, sticky="e", padx=(8, 0))
        for kind, label in LEGEND.items():
            tk.Label(key, text=f"□ {label}", background="#132126", foreground=COLORS[kind],
                     font=("맑은 고딕", 10, "bold"), padx=3).pack(side="left")
        panel.columnconfigure(8, weight=1)
        ttk.Label(panel, textvariable=self.message, wraplength=920, foreground="#175f50").grid(
            row=1, column=0, columnspan=9, sticky="w", pady=(4, 0))
        app.root.bind("<Unmap>", self.unmap, add=True)
        app.root.bind("<Escape>", lambda _: self.stop(), add=True)

    def save_diag(self):
        """Opt-in local diagnostic export: metadata only, never screenshots or inventory."""
        diag = (self.session.last_diag if self.session and self.session.last_diag else self.last_diag)
        if not diag:
            self.status("저장할 직전 마우스 인식 진단 기록이 없습니다. 먼저 마우스 인식을 시도하세요.")
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(
            parent=self.app.root,
            title="직전 마우스 인식 진단 정보 저장 (이미지·재고 제외)",
            defaultextension=".json",
            initialfile=f"hover_diagnostic_{stamp}.json",
            filetypes=[("JSON 진단 파일", "*.json")],
        )
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(diag, ensure_ascii=False, indent=2), encoding="utf-8")
            self.status(f"직전 인식 진단 메타데이터를 저장했습니다 ({diag.get('reason', '')}).")
        except OSError as exc:
            self.status(f"진단 저장 실패 · {exc}")

    def choices(self):
        if sys.platform != "win32":
            return
        windows = WindowsTarget().choices()
        self.targets = {f"{w.title[:60]}  ·  {w.hwnd}": w for w in windows}
        self.combo.configure(values=[AUTO, *self.targets])

    def selected_engine(self) -> str:
        code = LABEL_TO_ENGINE.get(self.engine_var.get(), "legacy")
        return code if (code != "opencv_v2" or HAS_OPENCV) else "legacy"

    def change_engine(self, _event=None):
        code = self.selected_engine()
        try:
            with self.app.s.db:
                self.app.s.set(ENGINE_KEY, code)
        except sqlite3.Error:
            pass
        if self.session:
            self.stop()
            self.start()
        else:
            self.status(f"인식 엔진 선택됨: {ENGINE_LABELS[code]} (재고 자동 저장 꺼짐)")

    def retarget(self, _):
        if self.session:
            self.stop()
            self.start()

    def change_mode(self):
        self.app.hide_hud()
        if self.mode.get():
            self.start()
        else:
            self.app.hud_button.configure(text="오버레이 F6")
            self.message.set("마우스 인식 꺼짐 · F6은 선택한 아이템의 오버레이를 전환합니다.")

    def unmap(self, event):
        if event.widget is self.app.root:
            self.stop()

    def status(self, text):
        if self.message.get() != text:
            self.message.set(text)

    def start(self):
        if self.session:
            return
        self.app.hud_button.configure(text="인식 시작 F6")
        if sys.platform != "win32":
            self.status("마우스 인식은 Windows 10/11에서 사용할 수 있습니다.")
            return
        if not self.app.root.winfo_viewable() or self.app.pending:
            self.status("관리창을 열고 번역 갱신이 끝나면 F6을 누르세요.")
            return
        if not self.app.s.db.execute("SELECT 1 FROM items WHERE active=1 LIMIT 1").fetchone():
            self.status("데이터 관리에서 아이템 DB를 가져온 후 F6을 누르세요.")
            return
        raw = self.price.get().strip()
        if not raw.isdecimal() or len(raw) > 9 or int(raw) < 1:
            self.status("고가 기준은 1~999999999동 사이의 정수입니다. 수정 후 F6을 누르세요.")
            return
        target = self.targets.get(self.combo.get())
        if self.combo.get() != AUTO and not target:
            self.status("대상 창을 다시 선택한 후 F6을 누르세요.")
            return
        try:
            if self.app.s.get(PRICE_KEY, str(DEFAULT_PRICE)) != str(int(raw)):
                with self.app.s.db:
                    self.app.s.set(PRICE_KEY, int(raw))
            if not self.border:
                self.border = Border(self.app.root)
            if scan := self.app.tool("scan"):
                scan.stop()
            engine_code = self.selected_engine()
            if engine_code == "opencv_v2" and HAS_OPENCV:
                from vision_v2.hover_bridge import OpenCVHoverWorker
                factory = partial(OpenCVHoverWorker, self.app.s, read_bag=self.bag.get())
            else:
                factory = partial(HoverOCR, read_bag=self.bag.get())
            self.session = Session(self.app.s, WindowsTarget(target), factory, self.border, int(raw), self.status)
            self.entry.configure(state="disabled")
            self.bag_toggle.configure(state="disabled")
            self.engine_combo.configure(state="disabled")
            self.app.hud_button.configure(text="인식 중지 F6")
            self.poll()
        except (OSError, sqlite3.Error, tk.TclError) as exc:
            self.stop()
            self.status(f"인식 시작 실패 · {exc}")

    def poll(self):
        self.timer = None
        if not self.session:
            return
        try:
            self.session.tick(time.monotonic())
        except Exception as exc:
            self.stop(f"인식 중지 · {exc} · F6으로 다시 시작")
            return
        if self.session:
            self.timer = self.app.root.after(50 if self.session.anchor else 180, self.poll)

    def stop(self, reason="마우스 인식 중지 · F6을 누르면 다시 시작합니다."):
        if self.timer is not None:
            self.app.root.after_cancel(self.timer)
            self.timer = None
        if self.session:
            session, self.session = self.session, None
            if session.last_diag:
                self.last_diag = session.last_diag
            session.close()
            self.entry.configure(state="normal")
            self.bag_toggle.configure(state="normal")
            self.engine_combo.configure(state="readonly")
            self.app.hud_button.configure(text="인식 시작 F6")
            count = len(session.identities)
            self.status(reason + (f"   ·   이번 세션 {count}종 인식" if count else ""))

    def close(self):
        self.stop()
        if self.border:
            self.border.destroy()
