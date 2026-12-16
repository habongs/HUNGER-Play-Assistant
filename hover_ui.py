"""Opt-in hover mode, independent of the manual item editor and stock review."""

from datetime import datetime
from functools import partial
import json
from pathlib import Path
import queue
import sqlite3
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

from core.app_log import get_logger
from full_slot_overlay import FullSlotOverlaySession, FullSlotOverlayWindow, OverlayToastWindow
from hover import Session
from hover_border import Border
from hover_ocr import HoverOCR
from hover_target import WindowsTarget
from loot_hint import COLORS, DEFAULT_PRICE, LEGEND
from map_overlay import MapQuestOverlayController
from quest_auto_sync import AutoQuestSyncController
from quest_ocr import get_active_window_bounds
from recommendation import FUTURE_COLOR
from vision_v2 import HAS_OPENCV

_LOG = get_logger("hover_ui")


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
        self.full_slot_var = tk.BooleanVar(value=False)
        self.auto_quest_var = tk.BooleanVar(value=False)
        self.session = self.border = self.timer = None
        self.full_overlay = self.full_session = self.full_timer = None
        self.toast = None
        self.map_ctrl = MapQuestOverlayController(app, self.status, self._show_toast)
        self.quest_sync = AutoQuestSyncController(app.s, cooldown_sec=12.0)
        self._quest_queue = queue.SimpleQueue()
        self._quest_busy = False
        self._quest_force_pending = False
        self._quest_timer = None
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
        tk.Label(key, text="□ 미래 퀘스트", background="#132126", foreground=FUTURE_COLOR,
                 font=("맑은 고딕", 10, "bold"), padx=3).pack(side="left")
        panel.columnconfigure(8, weight=1)
        ttk.Label(panel, textvariable=self.message, wraplength=920, foreground="#175f50").grid(
            row=1, column=0, columnspan=9, sticky="w", pady=(4, 0))
        row2 = ttk.Frame(panel)
        row2.grid(row=2, column=0, columnspan=9, sticky="w", pady=(4, 2))
        self.full_slot_toggle = ttk.Checkbutton(
            row2,
            text="전체 슬롯 색상 테두리 (v0.7.5)",
            variable=self.full_slot_var,
            command=self.toggle_full_slot,
            state="normal" if HAS_OPENCV else "disabled",
        )
        self.full_slot_toggle.pack(side="left")
        self.auto_quest_toggle = ttk.Checkbutton(
            row2,
            text="퀘스트 자동 추적 (일지·추적기)",
            variable=self.auto_quest_var,
            command=self.toggle_auto_quest,
            state="normal" if HAS_OPENCV else "disabled",
        )
        self.auto_quest_toggle.pack(side="left", padx=(10, 0))
        ttk.Button(
            row2,
            text="퀘스트 지금 읽기 (F9)",
            command=lambda: self.sync_quests_now(from_button=True),
            state="normal" if HAS_OPENCV else "disabled",
        ).pack(side="left", padx=(8, 0))
        ttk.Button(
            row2,
            text="맵 퀘스트 핀 (])",
            command=lambda: self.toggle_map_overlay(from_button=True),
            state="normal" if HAS_OPENCV else "disabled",
        ).pack(side="left", padx=(6, 0))
        ttk.Button(
            row2,
            text="창고·가방 재고 동기화 (v0.8.0)",
            command=self.open_stock_sync,
        ).pack(side="left", padx=(8, 0))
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

    def open_stock_sync(self):
        self.app.open_valuation()
        win = self.app.tool("valuation")
        if win and hasattr(win, "select_sync_tab"):
            win.select_sync_tab()

    def toggle_map_overlay(self, *, from_button: bool = False):
        if not HAS_OPENCV:
            self.status("OpenCV(cv2)가 없어 맵 퀘스트 오버레이를 실행할 수 없습니다.")
            return
        target = self.targets.get(self.combo.get()) if self.combo.get() != AUTO else None
        self.map_ctrl.toggle(target=target, allow_visible=from_button)

    def _show_toast(self, text: str, *, bounds=None, color: str = "#53F291", duration_ms: int = 2600):
        if sys.platform != "win32":
            return
        try:
            if self.toast is None:
                self.toast = OverlayToastWindow(self.app.root)
            self.toast.show(text, bounds=bounds, color=color, duration_ms=duration_ms)
        except Exception as exc:
            _LOG.debug("Toast display skipped: %s", exc)

    def _poll_quest_results(self):
        self._quest_timer = None
        processed = False
        while True:
            try:
                kind, payload, force = self._quest_queue.get_nowait()
            except queue.Empty:
                break
            processed = True
            self._quest_busy = False
            if kind == "err":
                _LOG.error("Quest auto-sync worker error (force=%s): %s", force, payload)
                if force:
                    self.status(f"퀘스트 자동 읽기 오류 · {payload}")
                    self._show_toast(f"[F9] 퀘스트 읽기 오류: {payload}", color="#FF6068")
                continue
            bounds = payload.get("bounds") if isinstance(payload, dict) else None
            res = self.quest_sync.commit_read_packet(payload)
            if res.applied_count > 0:
                self.status(res.message)
                self._show_toast(res.message, bounds=bounds, color="#53F291")
                self.app.stock_changed()
            elif force:
                self.status(res.message)
                t_color = "#53B4FF" if res.ok else "#FBBF24"
                self._show_toast(f"[F9] {res.message}", bounds=bounds, color=t_color)
        if self._quest_force_pending and not self._quest_busy:
            self._quest_force_pending = False
            self._launch_quest_sync(force=True, allow_visible=False)
            return
        if self._quest_busy or self.auto_quest_var.get():
            if self.auto_quest_var.get() and not self._quest_busy and not processed:
                self._launch_quest_sync(force=False, allow_visible=False)
            self._quest_timer = self.app.root.after(1500 if self.auto_quest_var.get() else 200, self._poll_quest_results)

    def _launch_quest_sync(self, *, force: bool, allow_visible: bool = False):
        if not HAS_OPENCV or sys.platform != "win32":
            return
        if self._quest_busy:
            if force:
                self._quest_force_pending = True
                _LOG.info("F9/manual quest sync queued behind in-flight worker")
                self.status("진행 중인 퀘스트 읽기가 끝나면 즉시 재실행합니다...")
            return
        target = self.targets.get(self.combo.get()) if self.combo.get() != AUTO else None
        pid = self.app.s.active_profile_id
        epoch = getattr(self.app.s, "profile_epoch", 0)
        self._quest_busy = True
        if force:
            _LOG.info("Manual/F9 quest sync started (profile=%s, allow_visible=%s)", pid, allow_visible)
            self.status("활성 HUNGER 창에서 일지 / 우측 퀘스트 추적기를 읽는 중...")
            win_info = get_active_window_bounds(target)
            self._show_toast(
                "[F9] 일지·퀘스트 추적기 읽는 중...",
                bounds=win_info[1] if win_info else None,
                color="#53B4FF",
                duration_ms=2200,
            )

        def run():
            try:
                packet = self.quest_sync.capture_and_read_once(
                    expected_profile_id=pid,
                    expected_profile_epoch=epoch,
                    target=target,
                    force=force,
                    allow_visible_non_foreground=allow_visible,
                )
                self._quest_queue.put(("ok", packet, force))
            except Exception as exc:
                _LOG.exception("Quest sync background worker crashed")
                self._quest_queue.put(("err", exc, force))

        threading.Thread(target=run, daemon=True, name="AutoQuestSyncWorker").start()
        if self._quest_timer is None:
            self._quest_timer = self.app.root.after(200, self._poll_quest_results)

    def sync_quests_now(self, *, from_button: bool = False):
        if not HAS_OPENCV:
            self.status("OpenCV(cv2)가 없어 퀘스트 자동 읽기를 실행할 수 없습니다.")
            return
        self._launch_quest_sync(force=True, allow_visible=from_button)

    def toggle_auto_quest(self):
        if self.auto_quest_var.get():
            self.status("퀘스트 자동 추적 켜짐 · HUNGER 활성 화면의 일지/우측 추적기 변화 시 자동 반영합니다.")
            self._launch_quest_sync(force=False)
        else:
            if self._quest_timer is not None:
                self.app.root.after_cancel(self._quest_timer)
                self._quest_timer = None
            self.status("퀘스트 자동 추적 꺼짐 · 필요할 때 [퀘스트 지금 읽기 (F9)]를 누르세요.")

    def toggle_full_slot(self):
        if self.full_slot_var.get():
            self.start_full_slot()
        else:
            self.stop_full_slot("전체 슬롯 색상 테두리를 숨겼습니다.")

    def start_full_slot(self):
        if self.full_session:
            return
        if not HAS_OPENCV or sys.platform != "win32":
            self.full_slot_var.set(False)
            self.status("전체 슬롯 색상 테두리는 Windows + OpenCV 환경에서만 사용할 수 있습니다.")
            return
        raw = self.price.get().strip()
        if not raw.isdecimal() or len(raw) > 9 or int(raw) < 1:
            self.full_slot_var.set(False)
            self.status("고가 기준은 1~999999999동 사이의 정수입니다.")
            return
        target = self.targets.get(self.combo.get())
        if self.combo.get() != AUTO and not target:
            self.full_slot_var.set(False)
            self.status("대상 창을 다시 선택하세요.")
            return
        try:
            if not self.full_overlay:
                self.full_overlay = FullSlotOverlayWindow(self.app.root)
            self.full_session = FullSlotOverlaySession(
                self.app.s,
                WindowsTarget(target),
                self.full_overlay,
                int(raw),
                self.status,
                is_busy_fn=lambda: bool(self.session and self.session.pending),
            )
            self.status("전체 슬롯 색상 테두리 대기 중 · 창고/가방/상자를 열면 자동으로 우선순위 테두리를 표시합니다 (F6/Esc로 숨김).")
            self._poll_full_slot()
        except (OSError, sqlite3.Error, tk.TclError) as exc:
            self.stop_full_slot()
            self.status(f"전체 슬롯 오버레이 시작 실패 · {exc}")

    def _poll_full_slot(self):
        self.full_timer = None
        if not self.full_session:
            return
        try:
            self.full_session.tick(time.monotonic())
        except Exception as exc:
            self.stop_full_slot(f"전체 슬롯 오버레이 중지 · {exc}")
            return
        if self.full_session:
            self.full_timer = self.app.root.after(220, self._poll_full_slot)

    def stop_full_slot(self, reason: str | None = None):
        if self.full_timer is not None:
            self.app.root.after_cancel(self.full_timer)
            self.full_timer = None
        if self.full_session:
            sess, self.full_session = self.full_session, None
            sess.close()
        if self.full_slot_var.get():
            self.full_slot_var.set(False)
        if reason:
            self.status(reason)

    def stop(self, reason="마우스 인식 중지 · F6을 누르면 다시 시작합니다."):
        self.stop_full_slot()
        self.map_ctrl.hide()
        self.quest_sync.reset_for_profile_switch()
        if self.toast:
            self.toast.hide()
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
        self.auto_quest_var.set(False)
        if self._quest_timer is not None:
            self.app.root.after_cancel(self._quest_timer)
            self._quest_timer = None
        self.stop()
        if self.full_overlay:
            self.full_overlay.destroy()
        self.map_ctrl.destroy()
        if self.toast:
            self.toast.destroy()
        if self.border:
            self.border.destroy()
