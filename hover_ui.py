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

from compass_overlay import CompassHudController
from core.app_log import get_logger
from core.game_spec import get_active_game_spec
from core.safety_gate import is_overlay_permitted
from core.capture_backends import create_best_capture_backend
from core.frame_broker import SharedFrameBroker
from core.hud_context import resolve_hud_context
from core.map_bookmarks import (
    DEFAULT_MAP_BOOKMARK_DELETE_KEY,
    DEFAULT_MAP_BOOKMARK_KEY,
    DEFAULT_MAP_TEMP_BOOKMARK_KEY,
    MAP_BOOKMARK_DELETE_KEY_SETTING,
    MAP_BOOKMARK_KEY_SETTING,
    MAP_TEMP_BOOKMARK_KEY_SETTING,
    SHARED_SESSION_NAV,
    compute_target_vector,
    format_distance_m,
    map_bookmark_delete_key_meta,
    map_bookmark_key_meta,
    map_temp_bookmark_key_meta,
    waypoint_order_badge,
)
from core.overlay_engine import (
    OVERLAY_CAPTURE_VISIBLE_SETTING,
    OverlayDismissKeyWatcher,
    set_overlay_capture_visible,
)
from core.shop_passive_reader import SHARED_SHOP_TRACKER
from full_slot_overlay import FullSlotOverlaySession, FullSlotOverlayWindow, OverlayToastWindow
from growth_scan_overlay import GrowthScanOverlayController
from hotkey_hud import (
    DEFAULT_HOTKEY_HUD_ALPHA_PCT,
    DEFAULT_HOTKEY_HUD_AUTO_COLLAPSE_SEC,
    DEFAULT_HOTKEY_HUD_CORNER,
    DEFAULT_HOTKEY_HUD_ENABLED,
    HOTKEY_HUD_ALPHA_KEY,
    HOTKEY_HUD_AUTO_COLLAPSE_KEY,
    HOTKEY_HUD_CORNER_KEY,
    HOTKEY_HUD_ENABLED_KEY,
    HotkeyHudController,
    clamp_hud_alpha_pct,
    clamp_hud_auto_collapse_sec,
    normalize_hud_corner,
)
from hover import Session
from hover_border import Border, DEFAULT_HOVER_SKIN, HOVER_SKIN_KEY, normalize_hover_skin
from hover_ocr import HoverOCR
_ORIG_HOVER_OCR = HoverOCR
from hover_target import WindowsTarget
from loot_hint import COLORS, DEFAULT_PRICE, LEGEND
from map_overlay import MapQuestOverlayController
from quest_auto_sync import AutoQuestSyncController
from core.win32_window import get_active_window_bounds
from radial_menu import (
    DEFAULT_RADIAL_KEY,
    RADIAL_KEY_PRESETS,
    RADIAL_KEY_SETTING,
    RadialMenuController,
    RadialMouseTriggerWatcher,
    RadialSlice,
    normalize_radial_key,
)
from recommendation import FUTURE_COLOR
from vision_v2 import HAS_OPENCV

_LOG = get_logger("hover_ui")


AUTO = "HUNGER 자동 선택"
PRICE_KEY = "hover.price.v1"
ENGINE_KEY = "vision.engine.v1"
OVERLAY_ENABLED_KEY = "overlay.enabled.v1"
ENGINE_LABELS = {
    "legacy": "기본 엔진 (표준)",
    "opencv_v2": "자체 비전 엔진 (Native SIMD)",
}
LABEL_TO_ENGINE = {
    **{v: k for k, v in ENGINE_LABELS.items()},
    "기본 엔진": "legacy",
    "OpenCV 엔진": "opencv_v2",
}


class HoverBar:
    def __init__(self, app):
        self.app = app
        self.mode = tk.BooleanVar(value=False)
        self.bag = tk.BooleanVar(value=True)
        self.full_slot_var = tk.BooleanVar(value=False)
        self.auto_quest_var = tk.BooleanVar(value=False)
        self.session = self.border = self.timer = None
        self.full_overlay = self.full_session = self.full_timer = None
        self._warm_hover = None
        self.frame_broker = SharedFrameBroker(create_best_capture_backend(), ttl_sec=0.25)
        self.toast = None
        self.session_nav = SHARED_SESSION_NAV
        active_spec = getattr(app, "game_spec", None) or get_active_game_spec()
        overlay_ok = is_overlay_permitted(active_spec)
        self.map_ctrl = MapQuestOverlayController(
            app,
            self.status,
            self._show_toast,
            session_nav=self.session_nav,
            target_provider=self._selected_window_target,
            is_suppressed_fn=lambda: bool(
                (self.full_overlay and self.full_overlay.visible)
                or self.growth_ctrl.visible
                or self.radial_ctrl.visible
            ),
            on_activated=self._on_map_overlay_activated,
        )
        self.growth_ctrl = GrowthScanOverlayController(
            app.root, app.s, on_status=self.status, on_profile_updated=self._on_growth_profile_updated,
        )
        self.radial_ctrl = RadialMenuController(
            app.root,
            slices_provider=self._radial_slices,
            on_action=self._run_radial_action,
            on_status=self.status,
        )
        self.compass_ctrl = CompassHudController(
            app.root,
            app.s,
            session_nav=self.session_nav,
            target_provider=self._selected_window_target,
            is_suppressed_fn=lambda: bool(
                self.map_ctrl.is_active_or_probing
                or self.growth_ctrl.visible
                or getattr(self.growth_ctrl, "_busy", False)
                or self.radial_ctrl.visible
                or (self.full_overlay and self.full_overlay.visible)
            ),
        )
        if not overlay_ok:
            self.map_ctrl.set_muted(True)
            self.compass_ctrl.set_muted(True)
        self.radial_mouse_watcher = RadialMouseTriggerWatcher(
            app.root,
            on_trigger=self._on_mouse_radial_trigger,
            is_game_foreground=self._is_game_foreground,
            is_wheel_visible=lambda: self.radial_ctrl.visible,
        )
        raw_hud_on = str(app.s.get(HOTKEY_HUD_ENABLED_KEY, "1" if DEFAULT_HOTKEY_HUD_ENABLED else "0")).strip().lower()
        hud_on = raw_hud_on not in ("0", "false", "no", "off")
        hud_alpha = clamp_hud_alpha_pct(app.s.get(HOTKEY_HUD_ALPHA_KEY, str(DEFAULT_HOTKEY_HUD_ALPHA_PCT)))
        hud_collapse = clamp_hud_auto_collapse_sec(
            app.s.get(HOTKEY_HUD_AUTO_COLLAPSE_KEY, str(DEFAULT_HOTKEY_HUD_AUTO_COLLAPSE_SEC))
        )
        hud_corner = normalize_hud_corner(app.s.get(HOTKEY_HUD_CORNER_KEY, DEFAULT_HOTKEY_HUD_CORNER))
        self.hotkey_hud = HotkeyHudController(
            app.root,
            enabled=hud_on,
            alpha_pct=hud_alpha,
            auto_collapse_sec=hud_collapse,
            corner=hud_corner,
            radial_short_provider=self._current_radial_short,
            overlay_on_provider=lambda: bool(self.session or self.full_session),
            target_provider=self._selected_window_target,
            context_provider=self._current_hud_context,
            bookmark_short_provider=self._current_bookmark_short,
            temp_bookmark_short_provider=self._current_temp_bookmark_short,
            delete_bookmark_short_provider=self._current_delete_bookmark_short,
            map_auto_open_provider=lambda: bool(self.map_ctrl.auto_open_enabled),
        )
        self.dismiss_watcher = OverlayDismissKeyWatcher(
            app.root,
            is_game_foreground=self._is_game_foreground,
            is_map_visible=lambda: bool(self.map_ctrl.visible),
            is_menu_overlay_visible=lambda: bool(
                (self.session and self.session.displayed)
                or (self.full_overlay and self.full_overlay.visible)
                or self.growth_ctrl.visible
            ),
            on_dismiss_map=self._on_instant_dismiss_map,
            on_dismiss_menu=self._on_instant_dismiss_menu,
        )
        self.dismiss_watcher.start()
        self.quest_sync = AutoQuestSyncController(app.s, cooldown_sec=12.0)
        self._stash_scan_busy = False
        self._stash_scan_acc = None
        self._stash_scan_profile_id = app.s.active_profile_id
        self._quest_queue = queue.SimpleQueue()
        self._quest_busy = False
        self._quest_force_pending = False
        self._quest_timer = None
        self._shop_alert_timer = None
        raw_cap_vis = str(app.s.get(OVERLAY_CAPTURE_VISIBLE_SETTING, "0")).strip().lower()
        set_overlay_capture_visible(raw_cap_vis in ("1", "true", "yes", "on"))
        if sys.platform == "win32":
            self._shop_alert_timer = app.root.after(4000, self._poll_shop_alerts)
        self.last_diag = None
        self.targets = {}
        self.message = tk.StringVar(value="마우스 인식을 켜면 커서를 올린 아이템의 추천을 표시하고 아이콘을 이 PC에 기억합니다.")
        self.panel = panel = ttk.Frame(app.root, padding=(12, 8, 12, 0))
        panel.pack(fill="x")
        panel.columnconfigure(0, weight=1)
        controls = ttk.Frame(panel)
        controls.grid(row=0, column=0, sticky="ew")
        controls.columnconfigure(0, weight=1)
        modes = ttk.Frame(controls)
        modes.grid(row=0, column=0, sticky="w")
        self.switch = ttk.Checkbutton(modes, text="마우스 인식", variable=self.mode,
                                      command=self.change_mode)
        self.switch.pack(side="left")
        cv_state = "normal" if HAS_OPENCV else "disabled"
        self.full_slot_toggle = ttk.Checkbutton(
            modes, text="전체 칸 테두리", variable=self.full_slot_var,
            command=self.toggle_full_slot, state=cv_state,
        )
        self.full_slot_toggle.pack(side="left", padx=(12, 0))
        self.auto_quest_toggle = ttk.Checkbutton(
            modes, text="퀘스트 자동 추적", variable=self.auto_quest_var,
            command=self.toggle_auto_quest, state=cv_state,
        )
        self.auto_quest_toggle.pack(side="left", padx=(12, 0))

        actions = ttk.Frame(controls)
        actions.grid(row=0, column=1, sticky="e")
        ttk.Button(actions, text="퀘스트 지금 읽기 F5", state=cv_state,
                   command=lambda: self.sync_quests_now(from_button=True)).pack(side="left")
        ttk.Button(actions, text="지도 핀 ]", state=cv_state,
                   command=lambda: self.toggle_map_overlay(from_button=True)).pack(side="left", padx=(6, 0))
        ttk.Button(actions, text="성장 [", state=cv_state,
                   command=lambda: self.toggle_growth_overlay(from_button=True)).pack(side="left", padx=(6, 0))
        ttk.Button(actions, text="재고 동기화 F4", command=lambda: self.scan_stash_now(from_button=True)).pack(side="left", padx=(6, 0))
        self.options_button = ttk.Button(actions, text="인식 설정 ▾", command=self.toggle_options)
        self.options_button.pack(side="left", padx=(6, 0))

        self.options = options = ttk.Frame(panel, padding=(0, 6, 0, 0))
        options.grid(row=1, column=0, sticky="ew")
        options.grid_remove()
        target = ttk.Frame(options)
        target.pack(anchor="w")
        ttk.Label(target, text="대상 창").pack(side="left")
        self.combo = ttk.Combobox(target, state="readonly", width=21, values=[AUTO],
                                  postcommand=self.choices)
        self.combo.set(AUTO)
        self.combo.pack(side="left", padx=(6, 16))
        self.combo.bind("<<ComboboxSelected>>", self.retarget)
        ttk.Label(target, text="인식 방식").pack(side="left")
        default_eng = "opencv_v2" if HAS_OPENCV else "legacy"
        saved_engine = app.s.get(ENGINE_KEY, default_eng) or default_eng
        if saved_engine == "opencv_v2" and not HAS_OPENCV:
            saved_engine = "legacy"
        self.engine_var = tk.StringVar(value=ENGINE_LABELS.get(saved_engine, ENGINE_LABELS["legacy"]))
        engine_choices = [ENGINE_LABELS["legacy"], ENGINE_LABELS["opencv_v2"]] if HAS_OPENCV else [ENGINE_LABELS["legacy"]]
        self.engine_combo = ttk.Combobox(target, state="readonly", width=15, values=engine_choices,
                                         textvariable=self.engine_var)
        self.engine_combo.pack(side="left", padx=(6, 12))
        self.engine_combo.bind("<<ComboboxSelected>>", self.change_engine)
        self.diag_button = ttk.Button(target, text="진단 저장", command=self.save_diag)
        self.diag_button.pack(side="left")
        rules = ttk.Frame(options)
        rules.pack(anchor="w", pady=(5, 0))
        ttk.Label(rules, text="고가 기준").pack(side="left")
        self.price = tk.StringVar(value=app.s.get(PRICE_KEY, str(DEFAULT_PRICE)))
        self.entry = ttk.Entry(rules, width=9, textvariable=self.price, justify="right")
        self.entry.pack(side="left", padx=5)
        ttk.Label(rules, text="동/개").pack(side="left")
        self.bag_toggle = ttk.Checkbutton(rules, text="가방 칸 함께 읽기", variable=self.bag)
        self.bag_toggle.pack(side="left", padx=(16, 0))
        key = tk.Frame(options, bg="#132126", padx=4, pady=3)
        key.pack(anchor="w", pady=(5, 0))
        for kind, label in LEGEND.items():
            tk.Label(key, text=f"□ {label}", background="#132126", foreground=COLORS[kind],
                     font=("맑은 고딕", 10, "bold"), padx=3).pack(side="left")
        tk.Label(key, text="□ 미래 퀘스트", background="#132126", foreground=FUTURE_COLOR,
                 font=("맑은 고딕", 10, "bold"), padx=3).pack(side="left")
        status = ttk.Label(panel, textvariable=self.message, width=1, wraplength=860, foreground="#175f50")
        status.grid(row=2, column=0, sticky="ew", pady=(4, 0))

        def fit_controls(event):
            # Measure rendered text so a larger Windows font can wrap the two groups.
            stacked = modes.winfo_reqwidth() + actions.winfo_reqwidth() + 12 > event.width
            if int(actions.grid_info()["row"]) != int(stacked):
                actions.grid_configure(row=int(stacked), column=0 if stacked else 1,
                                       sticky="w" if stacked else "e", pady=(4 if stacked else 0, 0))
            status.configure(wraplength=max(100, event.width - 4))

        controls.bind("<Configure>", fit_controls)
        app.root.bind("<Unmap>", self.unmap, add=True)
        app.root.bind("<Escape>", self._on_root_escape, add=True)

    def _on_root_escape(self, _event=None):
        # In unified companion mode (MiniControlBar active), Esc must only dismiss visible popups/cards,
        # NEVER shut down the F6 master overlay. Preserve legacy standalone stop() when mini_bar is None.
        if getattr(self.app, "mini_bar", None) is not None:
            self._on_instant_dismiss_map("Esc")
            self._on_instant_dismiss_menu("Esc")
            return
        self.stop()

    def toggle_options(self):
        if self.options.grid_info():
            self.options.grid_remove()
            self.options_button.configure(text="인식 설정 ▾")
        else:
            self.options.grid()
            self.options_button.configure(text="인식 설정 ▴")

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
        if getattr(self.app, "mini_bar", None) is not None:
            return
        if event.widget is self.app.root and not self.app.is_host_active():
            self.stop()

    def status(self, text):
        if self.message.get() != text:
            self.message.set(text)
        if getattr(self.app, "mini_bar", None) is not None:
            self.app.mini_bar.set_status(text)

    def is_master_overlay_on(self) -> bool:
        """Return True when the active in-game item/slot overlay sessions are running."""
        return bool(self.session or self.full_session)

    def set_master_overlay(
        self,
        enabled: bool,
        *,
        persist: bool = True,
        announce_toast: bool = False,
        reason_off: str = "오버레이 전체 숨김 · F6 또는 라디얼 휠로 재시작",
    ) -> bool:
        """Single unified ON/OFF master switch for Hover, Full-Slot, Map, and Compass overlays."""
        active_spec = getattr(self.app, "game_spec", None) or get_active_game_spec()
        if enabled:
            if not is_overlay_permitted(active_spec):
                self.map_ctrl.set_muted(True)
                self.compass_ctrl.set_muted(True)
                self.status(
                    f"[{active_spec.display_name}] 안티치트 안전 정책(보조 모니터 전용 모드)에 의해 인게임 오버레이가 차단되었습니다."
                )
                self.app.sync_mini_bar()
                self.refresh_hotkey_hud()
                return False
            if persist:
                try:
                    with self.app.s.db:
                        self.app.s.set(OVERLAY_ENABLED_KEY, "1")
                except sqlite3.Error:
                    pass
            self.map_ctrl.set_muted(False)
            self.compass_ctrl.set_muted(False)
            self.hotkey_hud.set_master_hidden(False)
            self.mode.set(True)
            self.start()
            if self.full_slot_toggle["state"] != "disabled":
                self.full_slot_var.set(True)
                self.start_full_slot()
            self.sync_live_overlay_settings()
            is_on = self.is_master_overlay_on()
            _LOG.info(
                "Master overlay enabled: hover=%s full_slot=%s map_auto=%s compass=%s",
                bool(self.session),
                bool(self.full_session),
                bool(self.map_ctrl.auto_open_enabled),
                bool(self.compass_ctrl.enabled),
            )
            if announce_toast and is_on:
                win_info = get_active_window_bounds(self._selected_window_target())
                self._show_toast(
                    "[F6] 인게임 오버레이 ON (슬롯 테두리 · 호버 · 지도 · 방향 HUD)",
                    bounds=win_info[1] if win_info else None,
                    color="#53F291",
                    duration_ms=2000,
                )
            self.app.sync_mini_bar()
            self.refresh_hotkey_hud()
            return is_on

        if persist:
            try:
                with self.app.s.db:
                    self.app.s.set(OVERLAY_ENABLED_KEY, "0")
            except sqlite3.Error:
                pass
        self.hotkey_hud.set_master_hidden(True)
        self.stop(reason_off, mute_nav=True)
        _LOG.info("Master overlay disabled (F6 Hide)")
        return False

    def toggle_master_overlay(self, *, announce_toast: bool = True) -> bool:
        """Toggle master overlay ON <-> OFF without getting inverted by passive map/compass visibility."""
        if self.is_master_overlay_on():
            return self.set_master_overlay(False, persist=True, announce_toast=False)
        return self.set_master_overlay(True, persist=True, announce_toast=announce_toast)

    def start(self):
        if self.session:
            return
        active_spec = getattr(self.app, "game_spec", None) or get_active_game_spec()
        if not is_overlay_permitted(active_spec):
            self.status(
                f"[{active_spec.display_name}] 안티치트 안전 정책(보조 모니터 전용 모드)에 의해 인게임 오버레이·화면 캡처가 자동 차단되었습니다."
            )
            return
        self.map_ctrl.set_muted(False)
        self.compass_ctrl.set_muted(False)
        self.app.hud_button.configure(text="인식 시작 F6")
        if sys.platform != "win32":
            self.status("마우스 인식은 Windows 10/11에서 사용할 수 있습니다.")
            return
        if not self.app.is_host_active() or self.app.pending:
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
            raw_compact = self.app.s.get("overlay.hover_compact.v1", "1")
            compact = str(raw_compact).strip().lower() not in ("0", "false", "no", "off")
            eff_skin = normalize_hover_skin(
                self.app.s.get(HOVER_SKIN_KEY, DEFAULT_HOVER_SKIN if compact else "full"),
                hover_compact=compact,
            )
            if not self.border:
                self.border = Border(self.app.root, compact=(eff_skin != "full"), skin=eff_skin, use_argb=True)
            else:
                self.border.skin = eff_skin
            if scan := self.app.tool("scan"):
                scan.stop()
            engine_code = self.selected_engine()
            if engine_code == "opencv_v2" and HAS_OPENCV and HoverOCR is _ORIG_HOVER_OCR:
                from vision_v2.hover_bridge import OpenCVHoverWorker, WarmHoverBackend
                if self._warm_hover is None:
                    self._warm_hover = WarmHoverBackend(self.app.s)
                factory = partial(
                    OpenCVHoverWorker,
                    self.app.s,
                    read_bag=self.bag.get(),
                    warm_backend=self._warm_hover,
                )
            else:
                factory = partial(HoverOCR, read_bag=self.bag.get())
            self.session = Session(self.app.s, WindowsTarget(target), factory, self.border, int(raw), self.status)
            self.entry.configure(state="disabled")
            self.bag_toggle.configure(state="disabled")
            self.engine_combo.configure(state="disabled")
            self.app.hud_button.configure(text="인식 중지 F6")
            self.app.sync_mini_bar()
            self.refresh_hotkey_hud()
            self.poll()
        except (OSError, sqlite3.Error, tk.TclError) as exc:
            self.stop()
            self.status(f"인식 시작 실패 · {exc}")

    def poll(self):
        self.timer = None
        if not self.session:
            return
        backoff_ms = None
        try:
            overlay_modal = bool(
                self.map_ctrl.is_active_or_probing
                or self.growth_ctrl.visible
                or getattr(self.growth_ctrl, "_busy", False)
                or self.radial_ctrl.visible
            )
            if overlay_modal:
                # Pause item-tooltip hover scans & cancel armed dwell/in-flight reads while Map, Growth, or Radial is active
                if self.session and (self.session.displayed or self.session.anchor is not None or self.session.pending is not None):
                    self.session.dismiss_instant()
                elif self.border:
                    self.border.hide()
            else:
                self.session.tick(time.monotonic())
                if self.session and self.session.pending:
                    self.frame_broker.mark_hover_busy(0.35)
        except Exception as exc:
            if self.combo.get() != AUTO and isinstance(exc, ValueError):
                _LOG.warning("Explicit window target closed during hover poll: %s", exc)
                self.stop(f"인식 중지 · {exc} · F6으로 다시 시작")
                return
            is_auto_win_closed = (
                self.combo.get() == AUTO
                and isinstance(exc, ValueError)
                and ("대상 창이 닫혔습니다" in str(exc) or "대상 창 정보가 바뀌어" in str(exc))
            )
            if is_auto_win_closed:
                _LOG.info("Target game window closed in AUTO mode; resetting hover target cleanly")
            else:
                _LOG.warning("Hover session transient error (auto-recovering without stopping overlay): %s", exc, exc_info=True)
            if self.session is not None:
                try:
                    self.session._reset()
                except Exception:
                    pass
                if self.combo.get() == AUTO and hasattr(self.session.target, "target"):
                    self.session.target.target = None
            backoff_ms = 500
        if self.session:
            if backoff_ms is not None:
                delay = backoff_ms
            else:
                overlay_modal = bool(
                    self.map_ctrl.is_active_or_probing
                    or self.growth_ctrl.visible
                    or getattr(self.growth_ctrl, "_busy", False)
                    or self.radial_ctrl.visible
                )
                delay = 240 if overlay_modal else (70 if self.session.anchor else 200)
            self.timer = self.app.root.after(delay, self.poll)

    def open_stock_sync(self):
        self.app.open_valuation()
        win = self.app.tool("valuation")
        if win and hasattr(win, "select_sync_tab"):
            win.select_sync_tab()

    def scan_stash_now(self, *, from_button: bool = False):
        """One-key (F4) non-blocking live stash/bag scan -> accumulates preview safely without auto-overwriting DB."""
        active_spec = getattr(self.app, "game_spec", None) or get_active_game_spec()
        if not is_overlay_permitted(active_spec):
            self.status(f"[{active_spec.display_name}] 보조 모니터 전용 모드에서는 인게임 창고 스캔이 차단됩니다.")
            return
        if not HAS_OPENCV or sys.platform != "win32":
            self.status("창고 스캔은 Windows + 비전 엔진 환경에서 사용할 수 있습니다.")
            return
        if self._stash_scan_busy:
            self.status("이전 창고 스캔이 진행 중입니다...")
            return

        from auto_stock_sync import StashPageAccumulator, build_stock_sync_preview, capture_live_inventory_bgr
        from vision_v2.engine import VisionV2Engine

        target = self._selected_window_target()
        win_info = get_active_window_bounds(target)
        bounds_hint = win_info[1] if win_info else None
        raw_p = self.price.get().strip()
        hp = int(raw_p) if raw_p.isdecimal() and int(raw_p) >= 1 else DEFAULT_PRICE
        pid = self.app.s.active_profile_id
        epoch = getattr(self.app.s, "profile_epoch", 0)

        # Reuse cached template library on the Tk thread unless icon templates actually changed (saves ~120ms per F4 press!)
        cur_lib_ver = getattr(self.app.s, "icon_template_version", self.app.s.db.total_changes)
        eng = getattr(self, "_cached_f4_engine", None)
        if eng is None or getattr(self, "_cached_f4_hp", None) != hp:
            eng = VisionV2Engine(self.app.s, high_price=hp, allow_ocr_fallback=False)
            eng.library.reload()
            self._cached_f4_engine = eng
            self._cached_f4_hp = hp
            self._cached_f4_lib_ver = cur_lib_ver
        elif getattr(self, "_cached_f4_lib_ver", -1) != cur_lib_ver:
            eng.library.reload()
            self._cached_f4_lib_ver = cur_lib_ver
        self._stash_scan_busy = True
        self.hotkey_hud.expand_temporarily()
        self.status("[F4] 창고·가방 화면 스캔 중...")
        self._show_toast("[F4] 창고·가방 화면 스캔 중...", bounds=bounds_hint, color="#F97316", duration_ms=1800)

        def _worker():
            try:
                bgr, cap_msg = capture_live_inventory_bgr(
                    target=target,
                    allow_visible_non_foreground=from_button,
                )
                if bgr is None:
                    self.app.root.after(0, lambda: self._finish_stash_scan(pid, epoch, None, cap_msg, bounds_hint, None))
                    return
                analysis = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=False)
                from auto_stock_sync import extract_inventory_capacities

                caps = extract_inventory_capacities(bgr, analysis, run_header_ocr=True)
                self.app.root.after(0, lambda: self._finish_stash_scan(pid, epoch, analysis, cap_msg, bounds_hint, caps))
            except Exception as exc:
                err_msg = f"스캔 오류 · {exc}"
                _LOG.warning("F4 stash scan worker failed: %s", exc)
                try:
                    self.app.root.after(0, lambda msg=err_msg: self._finish_stash_scan(pid, epoch, None, msg, bounds_hint, None))
                except Exception:
                    self._stash_scan_busy = False

        threading.Thread(target=_worker, daemon=True, name="StashQuickScanWorker").start()

    def _finish_stash_scan(self, pid: int, epoch: int, analysis, msg: str, bounds_hint, caps: dict | None = None):
        self._stash_scan_busy = False
        if pid != self.app.s.active_profile_id or epoch != getattr(self.app.s, "profile_epoch", 0):
            return
        if analysis is None:
            self.status(f"[F4] {msg}")
            self._show_toast(f"[F4] {msg}", bounds=bounds_hint, color="#FBBF24", duration_ms=2600)
            return

        from auto_stock_sync import StashPageAccumulator, build_stock_sync_preview
        from stash_planner import record_observed_capacities

        cap_notes: list[str] = []
        if caps and any(v is not None for v in caps.values()):
            record_observed_capacities(
                self.app.s,
                stash_capacity=caps.get("stash_capacity"),
                stash_used=caps.get("stash_used"),
                bag_capacity=caps.get("bag_capacity"),
                bag_used=caps.get("bag_used"),
                profile_id=pid,
            )
            if caps.get("stash_capacity") is not None:
                su = caps.get("stash_used")
                cap_notes.append(f"창고 {su}/{caps['stash_capacity']}칸" if su is not None else f"창고 {caps['stash_capacity']}칸")
            if caps.get("bag_capacity") is not None:
                bu = caps.get("bag_used")
                cap_notes.append(f"가방 {bu}/{caps['bag_capacity']}칸" if bu is not None else f"가방 {caps['bag_capacity']}칸")
            if caps.get("safe_pocket_capacity") is not None:
                spu = caps.get("safe_pocket_used")
                cap_notes.append(
                    f"금고 {spu}/{caps['safe_pocket_capacity']}칸"
                    if spu is not None
                    else f"금고 {caps['safe_pocket_capacity']}칸"
                )

        stype = str(getattr(analysis, "screen_type", "") or "")
        try:
            from core.inventory_mirror import SHARED_INVENTORY_MIRROR

            SHARED_INVENTORY_MIRROR.record_analysis(analysis, profile_id=pid, source="f4_scan")
        except Exception:
            pass
        if stype in ("stash_split", "weapon_locker"):
            place = "stash"
        elif stype in ("standalone_inventory", "shop"):
            place = "bag"
        elif stype == "field_container":
            note = "원정 상자·가방 격자를 보조 모니터 미러 보드에 반영했습니다."
            self.status(f"[F4] {note}")
            self._show_toast(f"[F4] {note}", bounds=bounds_hint, color="#38BDF8", duration_ms=2600)
            return
        else:
            note = "창고·가방·상점 화면이 감지되지 않았습니다 (창고·소지품·상점을 연 뒤 F4)."
            self.status(f"[F4] {note}")
            self._show_toast(f"[F4] {note}", bounds=bounds_hint, color="#FBBF24", duration_ms=2600)
            return

        if (
            self._stash_scan_acc is None
            or self._stash_scan_acc.place != place
            or self._stash_scan_profile_id != pid
        ):
            self._stash_scan_acc = StashPageAccumulator(place)
            self._stash_scan_profile_id = pid

        ok, merge_msg = self._stash_scan_acc.add_analysis(analysis)
        if not ok:
            self.status(f"[F4] {merge_msg}")
            self._show_toast(f"[F4] {merge_msg}", bounds=bounds_hint, color="#FBBF24", duration_ms=2800)
            return

        prev = build_stock_sync_preview(
            self.app.s,
            self._stash_scan_acc.rows,
            place=place,
            pages_merged=self._stash_scan_acc.pages,
            source="screen",
            safe_pocket_rows=self._stash_scan_acc.safe_pocket_rows,
        )
        # Mirror analyzed page into embedded Web Companion API so Web UI '창고 & 루팅' shows 1-click [반영]
        comp = getattr(self.app, "companion", None)
        svc = getattr(comp, "service", None) if comp is not None else None
        if svc is not None and hasattr(svc, "inject_stock_sync_analysis"):
            try:
                svc.inject_stock_sync_analysis(analysis, place=place)
            except Exception:
                _LOG.debug("Failed to mirror F4 scan to companion API", exc_info=True)

        place_ko = "창고" if place == "stash" else "가방"
        cap_str = f" · {' / '.join(cap_notes)}" if cap_notes else ""
        triage_str = ""
        if place == "bag" and (prev.candidates or prev.safe_pocket_candidates):
            try:
                from core.triage import summarize_live_bag_triage

                tr_live = summarize_live_bag_triage(
                    self.app.s,
                    {c.item_id: c.observed_qty for c in prev.candidates},
                    live_safe_counts={c.item_id: c.observed_qty for c in prev.safe_pocket_candidates},
                )
                tc = tr_live["counts"]
                triage_str = (
                    f" · 정산[제출 {tc['turn_in_ready']} / 보관 {tc['keep_store']} / "
                    f"판매 {tc['safe_sell']}({tr_live['safe_sell_total_formatted']})]"
                )
            except Exception:
                triage_str = ""
        total_cand_cnt = len(prev.candidates) + len(prev.safe_pocket_candidates)
        summary = (
            f"[F4] {place_ko} {prev.pages_merged}p 스캔 ({total_cand_cnt}종{cap_str}){triage_str}"
            f" · 웹에서 [반영]"
        )
        self.status(summary)
        self._show_toast(summary, bounds=bounds_hint, color="#53F291" if total_cand_cnt else "#53B4FF", duration_ms=3600)

    def _on_growth_profile_updated(self):
        try:
            self.app.refresh()
            self.app.sync_mini_bar()
        except Exception:
            pass

    def _on_map_overlay_activated(self) -> None:
        """Immediately silence Hover, Full-Slot, and Compass capture/render when Map HUD opens (`M` or `]`)."""
        if self.session is not None:
            self.session.dismiss_instant()
        elif self.border is not None:
            self.border.hide()
        if self.full_session is not None:
            self.full_session.suppress_for(0.55)
        elif self.full_overlay is not None and self.full_overlay.visible:
            self.full_overlay.hide()
        self.compass_ctrl.hide()
        self.refresh_hotkey_hud()

    def toggle_map_overlay(self, *, from_button: bool = False):
        if not HAS_OPENCV:
            self.status("비전 엔진이 없어 맵 퀘스트 오버레이를 실행할 수 없습니다.")
            return
        self.growth_ctrl.hide()
        self.compass_ctrl.hide()
        target = self.targets.get(self.combo.get()) if self.combo.get() != AUTO else None
        self.map_ctrl.toggle(target=target, allow_visible=from_button)
        self.app.sync_mini_bar()
        self.refresh_hotkey_hud()

    def toggle_map_auto_mode(self) -> bool:
        active_spec = getattr(self.app, "game_spec", None) or get_active_game_spec()
        if not is_overlay_permitted(active_spec):
            self.status(f"[{active_spec.display_name}] 보조 모니터 전용 모드에서는 지도 자동 오버레이가 차단됩니다.")
            return False
        self.map_ctrl.set_muted(False)
        new_state = self.map_ctrl.toggle_auto_open(announce=True)
        self.app.sync_mini_bar()
        self.refresh_hotkey_hud()
        return new_state

    def toggle_compass_pings_only(self) -> bool:
        """1-key (`Alt+C`) minimal toggle: hide/show active quest pins on Top Compass Direction HUD."""
        pings_only = self.compass_ctrl.toggle_pings_only_mode()
        msg = (
            "[Alt+C] 방향 HUD: 내 핑(북마크)만 표시 (퀘스트 핀 일시 숨김)"
            if pings_only
            else "[Alt+C] 방향 HUD: 내 핑 + 진행 중 퀘스트 모두 표시"
        )
        self.status(msg)
        win_info = get_active_window_bounds(self._selected_window_target())
        self._show_toast(
            msg,
            bounds=win_info[1] if win_info else None,
            color="#38BDF8" if pings_only else "#53F291",
            duration_ms=2200,
        )
        self.app.sync_mini_bar()
        self.refresh_hotkey_hud()
        return pings_only

    def advance_temp_waypoint(self):
        """Cycle the active primary waypoint along the numbered session route (`Alt+N`: ① → ② → ③)."""
        nxt = self.session_nav.advance_primary_temp_bookmark()
        win_info = get_active_window_bounds(self._selected_window_target())
        bounds = win_info[1] if win_info else None
        if nxt is None:
            msg = "[Alt+N] 현재 지도에 등록된 임시 경유지가 없습니다."
            self.status(msg)
            self._show_toast(msg, bounds=bounds, color="#FBBF24", duration_ms=2000)
            return None
        self.map_ctrl.refresh_temp_route_now()
        if self.compass_ctrl.visible:
            self.compass_ctrl.step_smooth_heading()
        badge = waypoint_order_badge(nxt.order_num)
        ppos = self.session_nav.get_player_position(nxt.map_id)
        if ppos is not None:
            b_ko, _b_deg, _nd, meters = compute_target_vector((ppos.nx, ppos.ny), (nxt.nx, nxt.ny), map_id=nxt.map_id)
            dist_note = f" ({b_ko} · {format_distance_m(meters)})"
        else:
            dist_note = f" ({nxt.bearing_ko})" if nxt.bearing_ko else ""
        msg = f"[Alt+N] 우선 경유지 전환: {nxt.symbol}{badge} {nxt.label}{dist_note}"
        self.status(msg)
        self._show_toast(msg, bounds=bounds, color="#FB7185", duration_ms=2300)
        return nxt

    def _poll_shop_alerts(self) -> None:
        self._shop_alert_timer = None
        try:
            SHARED_SHOP_TRACKER.drain_to_store(self.app.s)
            alerts = SHARED_SHOP_TRACKER.check_due_restock_alerts()
            if alerts:
                win_info = get_active_window_bounds(self._selected_window_target())
                bounds = win_info[1] if win_info else None
                for msg in alerts:
                    self.status(msg)
                    self._show_toast(msg, bounds=bounds, color="#FBBF24", duration_ms=4500)
        except Exception:
            pass
        if sys.platform == "win32":
            try:
                if self.app.root.winfo_exists():
                    self._shop_alert_timer = self.app.root.after(4000, self._poll_shop_alerts)
            except Exception:
                self._shop_alert_timer = None

    def toggle_growth_overlay(self, *, from_button: bool = False):
        if not HAS_OPENCV:
            self.status("OpenCV(cv2)가 없어 캐릭터 성장 스캔 오버레이를 실행할 수 없습니다.")
            return
        self.map_ctrl.hide()
        target = self.targets.get(self.combo.get()) if self.combo.get() != AUTO else None
        self.growth_ctrl.toggle(target=target, from_button=from_button)

    def _radial_slices(self) -> tuple[RadialSlice, ...]:
        overlay_on = bool(self.session or self.full_session)
        return (
            RadialSlice(
                "overlay",
                "오버레이 끄기" if overlay_on else "오버레이 켜기",
                "숨김" if overlay_on else "시작",
                "●",
                "#FBBF24" if overlay_on else "#53F291",
                "F6",
            ),
            RadialSlice(
                "map_pins",
                "지도 핀",
                "자동 켜짐" if self.map_ctrl.auto_open_enabled else "수동 모드",
                "◈",
                "#38BDF8",
                "]",
            ),
            RadialSlice("growth", "성장·숙련", "해골 순위", "✦", "#14B8A6", "["),
            RadialSlice("dashboard", "대시보드", "웹 열기", "▤", "#A855F7", "Web"),
            RadialSlice("stock_sync", "창고 스캔", "재고 동기화", "◫", "#F97316", "F4"),
            RadialSlice("quest_sync", "퀘스트 동기화", "일지·추적기", "↻", "#53F291", "F5"),
        )

    def _run_radial_action(self, action_id: str) -> None:
        if action_id == "overlay":
            if self.is_master_overlay_on():
                self.set_master_overlay(
                    False,
                    persist=True,
                    announce_toast=False,
                    reason_off="라디얼 휠로 오버레이를 숨겼습니다.",
                )
            else:
                self.set_master_overlay(True, persist=True, announce_toast=True)
        elif action_id == "map_pins":
            self.toggle_map_overlay(from_button=False)
        elif action_id == "growth":
            self.toggle_growth_overlay(from_button=False)
        elif action_id == "dashboard":
            if self.app.companion and self.app.companion.url:
                self.app.companion.open_browser()
                self.status(f"웹 대시보드 열기 ({self.app.companion.url})")
            else:
                self.app.show_main()
        elif action_id == "stock_sync":
            if self._is_game_foreground():
                self.scan_stash_now(from_button=False)
            else:
                self.open_stock_sync()
        elif action_id == "quest_sync":
            self.sync_quests_now(from_button=False)

    def _selected_window_target(self):
        return self.targets.get(self.combo.get()) if self.combo.get() != AUTO else None

    def _is_game_foreground(self) -> bool:
        return get_active_window_bounds(self._selected_window_target()) is not None

    def _current_radial_short(self) -> str:
        rk = normalize_radial_key(self.app.s.get(RADIAL_KEY_SETTING, DEFAULT_RADIAL_KEY))
        return str(RADIAL_KEY_PRESETS[rk]["short"])

    def _current_bookmark_short(self) -> str:
        meta = map_bookmark_key_meta(self.app.s.get(MAP_BOOKMARK_KEY_SETTING, DEFAULT_MAP_BOOKMARK_KEY))
        return str(meta["short"])

    def _current_temp_bookmark_short(self) -> str:
        raw_perm = self.app.s.get(MAP_BOOKMARK_KEY_SETTING, DEFAULT_MAP_BOOKMARK_KEY)
        raw_tmp = self.app.s.get(MAP_TEMP_BOOKMARK_KEY_SETTING, DEFAULT_MAP_TEMP_BOOKMARK_KEY)
        meta = map_temp_bookmark_key_meta(raw_tmp, permanent_key=raw_perm)
        return str(meta["short"])

    def _current_delete_bookmark_short(self) -> str:
        meta = map_bookmark_delete_key_meta(
            self.app.s.get(MAP_BOOKMARK_DELETE_KEY_SETTING, DEFAULT_MAP_BOOKMARK_DELETE_KEY)
        )
        return str(meta["short"])

    def _on_instant_dismiss_map(self, key_name: str) -> None:
        if self.map_ctrl.visible:
            self.map_ctrl.hide(f"인게임 지도 종료({key_name}) 감지 — 맵 오버레이를 즉시 숨겼습니다.")
            self.refresh_hotkey_hud()

    def _on_instant_dismiss_menu(self, key_name: str) -> None:
        if self.session is not None and self.session.displayed:
            self.session.dismiss_instant()
        if self.full_session is not None:
            self.full_session.suppress_for(0.65)
        elif self.full_overlay is not None and self.full_overlay.visible:
            self.full_overlay.hide()
        if self.growth_ctrl.visible:
            if key_name == "Esc" and self.growth_ctrl.is_in_mastery_subbranch():
                # Inside Mastery sub-tree ('기교'/'신체'/'생존'), Esc returns to Skull Overview -> auto-rescan!
                self.growth_ctrl.handle_escape_key()
            else:
                self.growth_ctrl.hide(f"메뉴 종료({key_name}) 감지 — 성장 오버레이를 즉시 숨겼습니다.")
        self.refresh_hotkey_hud()

    def _current_hud_context(self) -> str:
        stype = ""
        if self.full_session is not None and self.full_session.last_analysis is not None:
            stype = str(getattr(self.full_session.last_analysis, "screen_type", "") or "")
        hover_active = bool(self.session and self.session.displayed)
        return resolve_hud_context(
            map_open=bool(self.map_ctrl.visible),
            growth_open=bool(self.growth_ctrl.visible),
            screen_type=stype,
            hover_active=hover_active,
        )

    def _on_mouse_radial_trigger(self, key_name: str) -> None:
        _LOG.info("Mouse side-button radial trigger pressed (%s)", key_name)
        self.radial_ctrl.trigger(key_name)

    def sync_radial_mouse_watcher(self, key_name: str | None = None) -> None:
        rk = normalize_radial_key(
            key_name if key_name is not None else self.app.s.get(RADIAL_KEY_SETTING, DEFAULT_RADIAL_KEY)
        )
        self.radial_mouse_watcher.set_key(rk)

    def refresh_hotkey_hud(self) -> None:
        try:
            self.hotkey_hud.refresh_now()
        except Exception:
            pass

    def toggle_hotkey_hud(self) -> bool:
        new_state = not self.hotkey_hud.enabled
        with self.app.s.db:
            self.app.s.set(HOTKEY_HUD_ENABLED_KEY, "1" if new_state else "0")
        self.hotkey_hud.configure(enabled=new_state)
        self.status("우측 하단 단축키 안내 HUD 켜짐" if new_state else "우측 하단 단축키 안내 HUD 숨김")
        self.app.sync_mini_bar()
        return new_state

    def trigger_radial_menu(self) -> None:
        key_name = normalize_radial_key(self.app.s.get(RADIAL_KEY_SETTING, DEFAULT_RADIAL_KEY))
        self.radial_ctrl.trigger(key_name)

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
                    self._show_toast(f"[F5] 퀘스트 읽기 오류: {payload}", color="#FF6068")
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
                self._show_toast(f"[F5] {res.message}", bounds=bounds, color=t_color)
        if self._quest_force_pending and not self._quest_busy:
            self._quest_force_pending = False
            self._launch_quest_sync(force=True, allow_visible=False)
            return
        if self._quest_busy or self.auto_quest_var.get():
            if self.auto_quest_var.get() and not self._quest_busy and not processed:
                self._launch_quest_sync(force=False, allow_visible=False)
            if self._quest_timer is None:
                self._quest_timer = self.app.root.after(
                    1500 if self.auto_quest_var.get() else 200,
                    self._poll_quest_results,
                )

    def _launch_quest_sync(self, *, force: bool, allow_visible: bool = False):
        if not HAS_OPENCV or sys.platform != "win32":
            return
        if not force and (
            self.map_ctrl.is_active_or_probing
            or self.growth_ctrl.visible
            or getattr(self.growth_ctrl, "_busy", False)
            or self.radial_ctrl.visible
        ):
            return
        if self._quest_busy:
            if force:
                self._quest_force_pending = True
                _LOG.info("F5/manual quest sync queued behind in-flight worker")
                self.status("진행 중인 퀘스트 읽기가 끝나면 즉시 재실행합니다...")
            return
        target = self.targets.get(self.combo.get()) if self.combo.get() != AUTO else None
        pid = self.app.s.active_profile_id
        epoch = getattr(self.app.s, "profile_epoch", 0)
        self._quest_busy = True
        if force:
            _LOG.info("Manual/F5 quest sync started (profile=%s, allow_visible=%s)", pid, allow_visible)
            self.status("활성 HUNGER 창에서 일지 / 우측 퀘스트 추적기를 읽는 중...")
            win_info = get_active_window_bounds(target)
            self._show_toast(
                "[F5] 일지·퀘스트 추적기 읽는 중...",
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
            self.status("퀘스트 자동 추적 꺼짐 · 필요할 때 [퀘스트 지금 읽기 (F5)]를 누르세요.")

    def toggle_full_slot(self):
        if self.full_slot_var.get():
            self.start_full_slot()
        else:
            self.stop_full_slot("전체 슬롯 색상 테두리를 숨겼습니다.")

    def start_full_slot(self):
        if self.full_session:
            return
        active_spec = getattr(self.app, "game_spec", None) or get_active_game_spec()
        if not is_overlay_permitted(active_spec):
            self.full_slot_var.set(False)
            self.status(
                f"[{active_spec.display_name}] 보조 모니터 전용 안전 모드에서는 전체 슬롯 오버레이를 사용할 수 없습니다."
            )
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
                is_busy_fn=lambda: bool(
                    (self.session and self.session.pending)
                    or self.map_ctrl.is_active_or_probing
                    or self.growth_ctrl.visible
                    or getattr(self.growth_ctrl, "_busy", False)
                    or self.radial_ctrl.visible
                ),
                frame_broker=self.frame_broker,
            )
            self.status("전체 슬롯 색상 테두리 대기 중 · 창고/가방/상자를 열면 자동으로 우선순위 테두리를 표시합니다 (F6/Esc로 숨김).")
            self.sync_live_overlay_settings()
            self.app.sync_mini_bar()
            self._poll_full_slot()
        except (OSError, sqlite3.Error, tk.TclError) as exc:
            self.stop_full_slot()
            self.status(f"전체 슬롯 오버레이 시작 실패 · {exc}")

    def sync_live_overlay_settings(self):
        """Apply live overlay preferences saved via Web Companion Settings (opacity, compact card, price)."""
        try:
            s = self.app.s
            raw_price = s.get(PRICE_KEY, "")
            if raw_price and str(raw_price).isdecimal() and int(raw_price) >= 1:
                new_price = int(raw_price)
                if self.price.get() != str(new_price):
                    self.price.set(str(new_price))
                if self.session is not None:
                    self.session.price = new_price
                    self.session.high_price = new_price
                if self.full_session is not None:
                    if self.full_session.high_price != new_price:
                        self.full_session.high_price = new_price
                        self.full_session._last_fp = ""
            raw_pct = s.get("overlay.future_alpha.v1", "")
            if raw_pct and str(raw_pct).isdecimal():
                pct = max(10, min(100, int(raw_pct)))
                alpha = max(25, min(255, int(round(pct * 2.55))))
                if self.full_overlay is not None and self.full_overlay.future_alpha != alpha:
                    self.full_overlay.future_alpha = alpha
                    if self.full_session is not None:
                        self.full_session._last_fp = ""
            raw_cap_vis = str(s.get(OVERLAY_CAPTURE_VISIBLE_SETTING, "0")).strip().lower()
            set_overlay_capture_visible(raw_cap_vis in ("1", "true", "yes", "on"))
            raw_compact = s.get("overlay.hover_compact.v1", "1")
            compact = str(raw_compact).strip().lower() not in ("0", "false", "no", "off")
            eff_skin = normalize_hover_skin(
                s.get(HOVER_SKIN_KEY, DEFAULT_HOVER_SKIN if compact else "full"),
                hover_compact=compact,
            )
            if self.border is not None:
                self.border.skin = eff_skin
            if hasattr(self.app, "reload_radial_hotkey"):
                self.app.reload_radial_hotkey(s.get(RADIAL_KEY_SETTING, DEFAULT_RADIAL_KEY))
            raw_hud_on = str(s.get(HOTKEY_HUD_ENABLED_KEY, "1")).strip().lower()
            hud_on = raw_hud_on not in ("0", "false", "no", "off")
            hud_alpha = clamp_hud_alpha_pct(s.get(HOTKEY_HUD_ALPHA_KEY, str(DEFAULT_HOTKEY_HUD_ALPHA_PCT)))
            hud_collapse = clamp_hud_auto_collapse_sec(
                s.get(HOTKEY_HUD_AUTO_COLLAPSE_KEY, str(DEFAULT_HOTKEY_HUD_AUTO_COLLAPSE_SEC))
            )
            hud_corner = normalize_hud_corner(s.get(HOTKEY_HUD_CORNER_KEY, DEFAULT_HOTKEY_HUD_CORNER))
            self.hotkey_hud.configure(
                enabled=hud_on, alpha_pct=hud_alpha, auto_collapse_sec=hud_collapse, corner=hud_corner
            )
            self.map_ctrl.reload_settings()
            self.compass_ctrl.reload_settings()
            self.growth_ctrl.reload_settings()
            self.app.sync_mini_bar()
        except Exception:
            pass

    def _poll_full_slot(self):
        self.full_timer = None
        if not self.full_session:
            return
        delay = 220
        try:
            self.full_session.tick(time.monotonic())
        except Exception as exc:
            if self.combo.get() != AUTO and isinstance(exc, ValueError):
                _LOG.warning("Explicit window target closed during full-slot poll: %s", exc)
                self.stop_full_slot(f"전체 슬롯 오버레이 중지 · {exc}")
                return
            is_auto_win_closed = (
                self.combo.get() == AUTO
                and isinstance(exc, ValueError)
                and ("대상 창이 닫혔습니다" in str(exc) or "대상 창 정보가 바뀌어" in str(exc))
            )
            if is_auto_win_closed:
                _LOG.info("Target game window closed in AUTO mode; resetting full-slot target cleanly")
            else:
                _LOG.warning("Full-slot overlay transient error (auto-recovering): %s", exc, exc_info=True)
            if self.full_session is not None:
                try:
                    self.full_session._invalidate()
                except Exception:
                    pass
                if self.combo.get() == AUTO and hasattr(self.full_session.target, "target"):
                    self.full_session.target.target = None
            delay = 600
        if self.full_session:
            self.full_timer = self.app.root.after(delay, self._poll_full_slot)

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
        self.app.sync_mini_bar()

    def stop(self, reason="마우스 인식 중지 · F6을 누르면 다시 시작합니다.", *, mute_nav: bool = True):
        if self.session or self.full_session:
            _LOG.info(
                "HoverBar.stop called: reason=%s mute_nav=%s hover=%s full_slot=%s",
                reason,
                mute_nav,
                bool(self.session),
                bool(self.full_session),
            )
        self.frame_broker.invalidate()
        self.stop_full_slot()
        self.map_ctrl.hide()
        self.compass_ctrl.hide()
        if mute_nav:
            self.map_ctrl.set_muted(True)
            self.compass_ctrl.set_muted(True)
        self.growth_ctrl.hide()
        self.radial_ctrl.hide()
        self.quest_sync.reset_for_profile_switch()
        self._stash_scan_acc = None
        self._stash_scan_profile_id = self.app.s.active_profile_id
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
        elif mute_nav:
            self.status(reason)
        if self._warm_hover is not None:
            self._warm_hover.shutdown()
        self.app.sync_mini_bar()
        self.refresh_hotkey_hud()

    def close(self):
        self.auto_quest_var.set(False)
        if self._quest_timer is not None:
            self.app.root.after_cancel(self._quest_timer)
            self._quest_timer = None
        if self._shop_alert_timer is not None:
            try:
                self.app.root.after_cancel(self._shop_alert_timer)
            except Exception:
                pass
            self._shop_alert_timer = None
        self.stop()
        if self.full_overlay:
            self.full_overlay.destroy()
        self.map_ctrl.destroy()
        self.compass_ctrl.destroy()
        self.growth_ctrl.destroy()
        self.radial_mouse_watcher.destroy()
        self.dismiss_watcher.destroy()
        self.radial_ctrl.destroy()
        self.hotkey_hud.destroy()
        if self.toast:
            self.toast.destroy()
        if self.border:
            self.border.destroy()
