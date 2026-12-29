"""HUNGER Local Assistant — offline inventory and on-demand OCR."""

import os, sys, ctypes, threading, queue, hashlib
from pathlib import Path

_APP_ROOT = str(Path(__file__).resolve().parent)
if _APP_ROOT not in sys.path:
    sys.path.insert(0, _APP_ROOT)

from core.tcl_env import ensure_tcl_tk_environment

ensure_tcl_tk_environment()

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from core.app_log import close_file_handlers, get_logger, install_tk_exception_hook, setup_logging
from core.game_pack import discover_game_packs, save_launcher_config
from core.game_spec import get_active_game_spec
from core.system_tray import SystemTrayController, TrayStateSnapshot
from radial_menu import (
    DEFAULT_RADIAL_KEY,
    RADIAL_KEY_PRESETS,
    RADIAL_KEY_SETTING,
    normalize_radial_key,
)
from store import Store
from locres import MAX
from planner_ui import PlannerWindow
from hover_ui import HoverBar, OVERLAY_ENABLED_KEY

_LOG = get_logger("app")

GAME_SPEC = get_active_game_spec()
ROOT = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / GAME_SPEC.storage_dir_name
ROOT.mkdir(parents=True, exist_ok=True)
DB = ROOT / GAME_SPEC.db_filename
BG = "#152126"
FG = "#e8eee9"
ACC = "#8fd6ad"
MASK = "#ff00ff"


def detail_panel(pane):
    """Keep the save button reachable with large fonts or long quest lists."""
    frame = ttk.Frame(pane)
    pane.add(frame, weight=2)
    canvas = tk.Canvas(frame, width=390, height=1, highlightthickness=0)
    scrollbar = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    canvas.pack(fill="both", expand=True)
    content = ttk.Frame(canvas, padding=12)
    slot = canvas.create_window(0, 0, window=content, anchor="nw")
    content.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))

    def resize(event):
        canvas.itemconfigure(slot, width=event.width)
        for child in content.winfo_children():
            if isinstance(child, ttk.Label):
                child.configure(wraplength=max(100, event.width - 30))

    def wheel(event):
        if str(event.widget).startswith(str(canvas)) and content.winfo_height() > canvas.winfo_height():
            canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    canvas.bind("<Configure>", resize)
    pane.winfo_toplevel().bind("<MouseWheel>", wheel, add=True)
    return content


class App:
    def __init__(
        self,
        root,
        *,
        start_companion: bool = False,
        open_dashboard: bool = True,
        start_minimized_to_tray: bool = False,
        enable_tray: bool = True,
    ):
        self.root = root
        self.game_spec = get_active_game_spec()
        self.s = Store(DB)
        self.selected = None
        self.job = None
        self.watch_sig = None
        self.pending = False
        self.results = queue.Queue()
        self.hotkeys = []
        self.hot_events = queue.Queue()
        self.tray_events = queue.Queue()
        self.hot_thread_id = None
        self._last_fg_hwnd: int = -1
        self._hotkeys_armed_fg: bool | None = None
        self._f8_scan_armed: bool = False
        self.windows = {}
        self.companion = None
        self.mini_bar = None
        self.tray = None
        self._enable_tray = bool(enable_tray)
        self._start_minimized_to_tray = bool(start_minimized_to_tray)
        root.title(f"{self.game_spec.app_title_prefix} · v4.8.18")
        root.geometry("1160x780")
        root.minsize(920, 640)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Treeview", rowheight=26)
        style.configure("Heading.TLabel", font=("맑은 고딕", 15, "bold"))
        root.option_add("*Font", ("맑은 고딕", 10))
        header = ttk.Frame(root, padding=(12, 10, 12, 6))
        header.pack(fill="x")
        ttk.Label(header, text=f"{GAME_SPEC.display_name}  /  LOCAL ASSISTANT", style="Heading.TLabel").pack(side="left")

        prof_bar = ttk.Frame(header)
        prof_bar.pack(side="right")
        ttk.Label(prof_bar, text="활성 캐릭터").pack(side="left", padx=(0, 4))
        self.profile_var = tk.StringVar()
        self.profile_combo = ttk.Combobox(prof_bar, state="readonly", width=26, textvariable=self.profile_var)
        self.profile_combo.pack(side="left", padx=(0, 4))
        self.profile_combo.bind("<<ComboboxSelected>>", self.switch_profile_from_bar)
        ttk.Button(prof_bar, text="프로필 관리", command=self.open_profiles).pack(side="left")
        self._profile_ids = []
        self._sync_profile_bar()

        buttons = ttk.Frame(root, padding=(12, 0))
        buttons.pack(fill="x")
        for label, fn in [
            ("툴팁 · 재고 OCR", self.open_scan),
            ("슬롯 분석", self.open_slots),
            ("전체 슬롯 진단", self.open_diag),
            ("오버레이 F6", self.toggle_hud),
            ("파밍 플래너", self.open_planner),
            ("가방 · 창고정리", self.open_valuation),
            ("성장 가이드", self.open_growth),
            ("상인 · 출격 · 직업", self.open_economy),
            ("인터랙티브 지도", self.open_map),
        ]:
            button = ttk.Button(buttons, text=label, command=fn)
            button.pack(side="left", padx=2)
            if fn == self.toggle_hud:
                self.hud_button = button
        tools = ttk.Menubutton(buttons, text="데이터 관리")
        menu = tk.Menu(tools, tearoff=False)
        for label, fn in [
            ("첫 설정 · 다운로드 ZIP 2개", self.setup_downloads),
            ("아이템 DB 가져오기", self.import_items),
            ("한글패치 가져오기", self.import_patch),
            ("설치된 locres 지정", self.set_watch),
            ("감시 끄기", self.stop_watch),
            ("DB 폴더", self.open_folder),
        ]:
            menu.add_command(label=label, command=fn)
        tools.configure(menu=menu)
        tools.pack(side="right")
        self.hover = HoverBar(self)
        welcome = (
            "아이템을 선택하거나 툴팁을 인식하세요."
            if self.s.get("item_source_sha")
            else "데이터 관리 → 첫 설정 · 다운로드 ZIP 2개로 시작하거나 아이템 DB와 한글패치를 직접 선택하세요."
        )
        self.status = tk.StringVar(value=welcome)
        ttk.Label(root, textvariable=self.status, wraplength=1000, padding=12).pack(fill="x")
        self.q = tk.StringVar()
        row = ttk.Frame(root, padding=(12, 0, 12, 8))
        row.pack(fill="x")
        ttk.Label(row, text="아이템 검색 (한글 / 영문 / 이전 명칭 / ID)").pack(side="left")
        e = ttk.Entry(row, textvariable=self.q)
        e.pack(side="left", fill="x", expand=True, padx=8)
        self.q.trace_add("write", self.schedule_search)
        pane = ttk.Panedwindow(root, orient="horizontal")
        pane.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        left = ttk.Frame(pane)
        pane.add(left, weight=3)
        right = detail_panel(pane)
        self.tree = ttk.Treeview(
            left, columns=("ko", "en", "category", "price", "tier"), show="headings", selectmode="browse"
        )
        for c, n, w in [
            ("ko", "현재 한글명", 180),
            ("en", "English", 180),
            ("category", "분류", 80),
            ("price", "기준가(동)", 85),
            ("tier", "티어", 45),
        ]:
            self.tree.heading(c, text=n)
            self.tree.column(c, width=w, minwidth=45)
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.choose)
        self.title = tk.StringVar(value="아이템을 선택하세요")
        ttk.Label(right, textvariable=self.title, font=("맑은 고딕", 13, "bold"), wraplength=360).pack(
            anchor="w", pady=(0, 8)
        )
        self.info = tk.StringVar()
        ttk.Label(right, textvariable=self.info, wraplength=350, justify="left").pack(anchor="w", fill="x")
        self.fields = {}
        form = ttk.Frame(right)
        form.pack(fill="x", pady=12)
        for j, (key, label) in enumerate(
            [
                ("stash", "개인 창고 보유량"),
                ("bag", "가방 보유량"),
                ("shared", "공용 보관함 (계정)"),
                ("target", "개인 목표 수량"),
            ]
        ):
            ttk.Label(form, text=label).grid(row=j, column=0, sticky="w", pady=3)
            v = tk.StringVar()
            self.fields[key] = v
            ttk.Entry(form, textvariable=v, width=14).grid(row=j, column=1, sticky="w", padx=8)
        ttk.Label(
            right,
            text="빈칸 = 미확인. 개인 목표 0이어도 진행 중 퀘스트 필요량은 유지됩니다. 공용 보관함은 확인 체크 시에만 합산.",
            wraplength=350,
        ).pack(anchor="w")
        self.shared_usable = tk.BooleanVar()
        self.lock = tk.BooleanVar()
        self.known = tk.BooleanVar()
        ttk.Checkbutton(right, text="공용 보관함 현재 캐릭터 사용 가능 확인", variable=self.shared_usable).pack(anchor="w")
        ttk.Checkbutton(right, text="개인 보호 (처분 금지 · 퀘스트 부족과 병기)", variable=self.lock).pack(anchor="w")
        ttk.Checkbutton(right, text="제작법 이미 등록", variable=self.known).pack(anchor="w")
        act_row = ttk.Frame(right)
        act_row.pack(fill="x", pady=8)
        ttk.Button(act_row, text="수동 보유량 및 설정 저장", command=self.save).pack(side="left")
        ttk.Button(act_row, text="지도에서 보기", command=self.open_selected_on_map).pack(side="left", padx=(6, 0))
        self.advice = tk.StringVar()
        ttk.Label(
            right,
            textvariable=self.advice,
            wraplength=350,
            font=("맑은 고딕", 11, "bold"),
            foreground="#196444",
        ).pack(anchor="w", pady=5)
        self.hud = tk.Toplevel(root)
        self.hud.withdraw()
        self.hud.overrideredirect(True)
        self.hud.attributes("-topmost", True)
        self.hud.configure(bg=MASK)
        self.hud.geometry("+24+70")
        self.hud.minsize(340, 75)
        self.hud_visible = False
        self.hud.attributes("-alpha", 0.91)
        if sys.platform == "win32":
            self.hud.attributes("-transparentcolor", MASK)
        self.hudtext = tk.Label(
            self.hud,
            bg=BG,
            fg=FG,
            text="아이템 선택 후 F6",
            justify="left",
            anchor="nw",
            wraplength=405,
            padx=14,
            pady=12,
            font=("맑은 고딕", 11),
        )
        self.hudtext.pack(anchor="nw", fill="both", expand=True)
        self.hud.bind("<Escape>", lambda _: self.hide_hud())
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<F6>", lambda _: self.toggle_hud() if 600 not in self.hotkeys else None)
        root.bind("<F7>", lambda _: self.show_main() if 601 not in self.hotkeys else None)
        root.bind_all("<F8>", lambda _: self.scan_once() if 602 not in self.hotkeys else None)
        root.bind("<F5>", lambda _: self.hover.sync_quests_now(from_button=True) if 603 not in self.hotkeys else None)
        root.bind("<F4>", lambda _: self.hover.scan_stash_now(from_button=True) if (607 not in self.hotkeys and self._radial_key_active != "f4") else None)
        root.bind("<bracketright>", lambda _: self.hover.toggle_map_overlay(from_button=True) if 604 not in self.hotkeys else None)
        root.bind("<Alt-bracketright>", lambda _: self.hover.toggle_map_auto_mode() if 608 not in self.hotkeys else None)
        root.bind("<bracketleft>", lambda _: self.hover.toggle_growth_overlay(from_button=True) if 605 not in self.hotkeys else None)
        root.bind("<braceleft>", lambda _: self.hover.toggle_growth_overlay(from_button=True) if 611 not in self.hotkeys else None)
        self._radial_key_active = normalize_radial_key(self.s.get(RADIAL_KEY_SETTING, DEFAULT_RADIAL_KEY))
        self.hover.sync_radial_mouse_watcher(self._radial_key_active)
        self.register_hotkeys()
        self.refresh()
        self.root.after(60, self.poll_hotkeys)
        self.root.after(250, self.poll_results)
        self.root.after(1500, self.watch)
        if start_companion:
            self._start_unified_companion(open_dashboard=open_dashboard)
        elif self.s.profiles.needs_setup():
            self.root.after(200, self._maybe_first_run_profile)

    def _start_unified_companion(self, *, open_dashboard: bool = True):
        """Start embedded 127.0.0.1 Web Companion + sleek Mini Control Bar (single-launch v0.9.0)."""
        from companion_runtime import CompanionRuntime
        from mini_bar import MiniControlBar

        try:
            self.companion = CompanionRuntime(DB).start()
            if self.companion.service is not None:
                self.companion.service.set_shutdown_callback(
                    lambda reason: self.tray_events.put(("quit", reason))
                )
        except Exception as exc:
            _LOG.exception("Failed to start embedded CompanionRuntime")
            self.companion = None
            self.status.set(f"웹 대시보드 내장 서버 시작 실패: {exc}")

        # Hide legacy 1160x780 Tkinter window by default; keep 1-click accessible via '⚙ 고급'
        self.root.withdraw()
        self.root.protocol("WM_DELETE_WINDOW", self.hide_advanced_window)
        self.mini_bar = MiniControlBar(self)
        if self._enable_tray:
            try:
                self.tray = SystemTrayController(
                    snapshot_provider=self._build_tray_snapshot,
                    on_action=lambda act, arg="": self.tray_events.put((act, arg)),
                )
                self.tray.start()
            except Exception:
                _LOG.exception("Failed to start SystemTrayController")
                self.tray = None
        if self._start_minimized_to_tray and self.tray is not None and self.tray.is_running:
            self.mini_bar.hide_to_tray(quiet=True)
        self.hover.sync_live_overlay_settings()
        raw_ov = str(self.s.get(OVERLAY_ENABLED_KEY, "1") or "1").strip().lower()
        want_overlay = raw_ov not in ("0", "false", "no", "off")
        has_catalog = bool(self.s.db.execute("SELECT 1 FROM items WHERE active=1 LIMIT 1").fetchone())
        if want_overlay and has_catalog:
            self.hover.set_master_overlay(True, persist=False, announce_toast=False)
        elif not want_overlay:
            self.hover.set_master_overlay(
                False,
                persist=False,
                announce_toast=False,
                reason_off="오버레이 대기 중 · F6 또는 미니 바에서 켜기",
            )
        if self.companion and open_dashboard:
            self.companion.open_browser()
            self.mini_bar.set_status(
                f"통합 실행 완료 ({self.companion.url}) · F5 퀘스트 · F6 오버레이 · [ 성장 · ] 지도 핀"
            )
        self.sync_mini_bar()

    def _build_tray_snapshot(self) -> TrayStateSnapshot:
        try:
            prof_tag = self.s.profiles.active().display_tag
        except Exception:
            prof_tag = ""
        packs = discover_game_packs(include_templates=False)
        avail = tuple((p.game_id, p.display_name) for p in packs) or ((self.game_spec.game_id, self.game_spec.display_name),)
        ov_on = bool(self.hover.session or self.hover.full_session)
        mb_vis = bool(self.mini_bar is not None and self.mini_bar.winfo_viewable())
        hud_on = bool(getattr(self.hover, "hotkey_hud", None) and self.hover.hotkey_hud.enabled)
        url = self.companion.url if (self.companion and self.companion.url) else "http://127.0.0.1:39421"
        return TrayStateSnapshot(
            game_id=self.game_spec.game_id,
            game_name=self.game_spec.display_name,
            profile_tag=prof_tag,
            dashboard_url=url,
            overlay_on=ov_on,
            mini_bar_visible=mb_vis,
            hotkey_hud_on=hud_on,
            available_games=avail,
        )

    def _handle_tray_action(self, action: str, arg: str = "") -> None:
        if action == "open_dashboard":
            if self.companion and self.companion.url:
                self.companion.open_browser()
            elif self.mini_bar is not None:
                self.mini_bar.show()
        elif action == "open_hub":
            if self.companion and self.companion.url:
                from companion_runtime import open_browser

                open_browser(f"{self.companion.url}/?hub=1")
            else:
                from launcher import relaunch_assistant

                self.close()
                relaunch_assistant(game_id=self.game_spec.game_id, open_hub=True)
                return
        elif action == "show_mini_bar":
            if self.mini_bar is not None:
                self.mini_bar.show()
        elif action == "toggle_mini_bar":
            if self.mini_bar is not None:
                if self.mini_bar.winfo_viewable():
                    self.mini_bar.hide_to_tray()
                else:
                    self.mini_bar.show()
        elif action == "toggle_overlay":
            if self.mini_bar is not None:
                self.mini_bar._toggle_overlay()
            else:
                self.toggle_hud()
        elif action == "toggle_hotkey_hud":
            self.hover.toggle_hotkey_hud()
        elif action == "select_game" and arg:
            try:
                save_launcher_config(active_game_id=arg)
                if arg != self.game_spec.game_id:
                    from launcher import relaunch_assistant

                    min_tray = bool(self.mini_bar is not None and not self.mini_bar.winfo_viewable())
                    self.close()
                    relaunch_assistant(game_id=arg, minimized_tray=min_tray)
                    return
                if self.mini_bar is not None:
                    self.mini_bar.set_status(f"현재 '{arg}' 게임 팩이 실행 중입니다.")
            except Exception as exc:
                _LOG.warning("Failed to switch game pack: %s", exc)
        elif action == "open_advanced":
            self.show_advanced_window()
        elif action == "quit":
            self.close()
            return
        self.sync_mini_bar()

    def is_host_active(self) -> bool:
        """True while the Mini Control Bar, Windows System Tray host, or legacy desktop window is active."""
        if self.tray is not None and self.tray.is_running:
            return True
        if self.mini_bar is not None:
            return bool(self.mini_bar.winfo_viewable() or self.root.winfo_viewable())
        return bool(self.root.winfo_viewable())

    def sync_mini_bar(self) -> None:
        if self.mini_bar is not None:
            try:
                self.mini_bar.refresh()
            except Exception:
                pass
        if self.tray is not None and self.tray.is_running:
            try:
                self.tray.update_snapshot()
            except Exception:
                pass

    def show_advanced_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.sync_mini_bar()

    def hide_advanced_window(self) -> None:
        self.root.withdraw()
        self.sync_mini_bar()

    def _maybe_first_run_profile(self):
        try:
            if self.root.winfo_exists() and self.root.winfo_viewable() and self.s.profiles.needs_setup():
                self.open_profiles(first_run=True)
        except tk.TclError:
            pass

    def _sync_profile_bar(self):
        profiles = self.s.profiles.list_profiles()
        self._profile_ids = [p.profile_id for p in profiles]
        self.profile_combo["values"] = [p.display_tag for p in profiles]
        if self.s.active_profile_id in self._profile_ids:
            self.profile_combo.current(self._profile_ids.index(self.s.active_profile_id))
        elif self._profile_ids:
            self.profile_combo.current(0)

    def switch_profile_from_bar(self, *_):
        idx = self.profile_combo.current()
        if 0 <= idx < len(self._profile_ids):
            pid = self._profile_ids[idx]
            if pid != self.s.active_profile_id:
                self.s.profiles.switch(pid)
                self.on_profile_switched()

    def on_profile_switched(self):
        """Invalidate pending OCR/caches and refresh all open windows on character profile switch."""
        was_overlay_on = bool(self.mini_bar is not None and self.hover.is_master_overlay_on())
        self.hover.stop("프로필 전환으로 이전 마우스 인식을 중지했습니다. F6으로 다시 시작하세요.", mute_nav=False)
        if was_overlay_on:
            self.hover.set_master_overlay(True, persist=False, announce_toast=False)
        if self.tool("scan"):
            self.tool("scan").reset()
        if self.tool("slots"):
            self.tool("slots").reset()
        if self.tool("planner"):
            self.tool("planner").stop_journal()
        if self.tool("growth"):
            self.tool("growth").hide_overlay()
        self._sync_profile_bar()
        prof = self.s.profiles.active()
        self.status.set(f"활성 캐릭터 전환됨: {prof.display_tag} (이전 캐릭터 캐시·OCR 무효화 완료)")
        if self.selected:
            self.choose()
        for name in ("planner", "valuation", "map", "economy", "growth", "diag"):
            window = self.tool(name)
            if window:
                window.refresh()

    def open_profiles(self, *, first_run: bool = False):
        from profile_ui import ProfileManagerDialog

        ProfileManagerDialog(self, first_run=first_run)

    def open_growth(self):
        from growth_ui import GrowthWindow

        self.open_tool("growth", GrowthWindow)

    def tool(self, name):
        window = self.windows.get(name)
        return window if window and window.win.winfo_exists() else None

    def open_tool(self, name, cls):
        window = self.tool(name)
        if window:
            window.win.deiconify()
            window.win.lift()
            if name not in ("scan", "slots"):
                window.refresh()
        else:
            self.windows[name] = cls(self)

    def open_scan(self):
        from scan_ui import ScanWindow

        self.open_tool("scan", ScanWindow)

    def open_slots(self):
        from slot_ui import SlotWindow

        self.open_tool("slots", SlotWindow)

    def open_diag(self):
        from diag_ui import SlotDiagWindow

        self.open_tool("diag", SlotDiagWindow)

    def open_valuation(self):
        from valuation_ui import ValuationWindow

        self.open_tool("valuation", ValuationWindow)

    def open_economy(self):
        from economy_ui import EconomyWindow

        self.open_tool("economy", EconomyWindow)

    def open_map(self, *, focus_quest: str | None = None, focus_item: str | None = None):
        from farming_map import MapWindow

        self.open_tool("map", MapWindow)
        win = self.tool("map")
        if win and (focus_quest or focus_item):
            win.focus_target(quest_id=focus_quest, item_id=focus_item)

    def open_selected_on_map(self):
        if self.selected:
            self.open_map(focus_item=self.selected)

    def display_item(self, key):
        if not self.tree.exists(key):
            self.q.set(key)
            self.refresh()
        if self.tree.exists(key):
            self.tree.selection_set(key)
            self.tree.see(key)
            self.choose()

    def stock_changed(self):
        if self.selected:
            self.choose()
        for name in ("planner", "valuation", "map", "diag"):
            window = self.tool(name)
            if window:
                window.refresh()

    def scan_once(self):
        scan = self.tool("scan")
        if scan and scan.armed.get() and scan.win.winfo_viewable():
            scan.capture()

    def arm_hotkey(self, enabled):
        self._f8_scan_armed = bool(enabled)
        if sys.platform == "win32" and self.hot_thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.hot_thread_id, 0x8001, int(enabled), 0)

    def _should_arm_global_hotkeys(self) -> bool:
        """Register OS-wide hotkeys ONLY while the target game window is foreground so chat/browsers are never blocked."""
        if sys.platform != "win32":
            return False
        try:
            return bool(self.hover._is_game_foreground())
        except Exception:
            return False

    def open_planner(self):
        self.open_tool("planner", PlannerWindow)

    def open_folder(self):
        if sys.platform == "win32":
            os.startfile(ROOT)
        else:
            messagebox.showinfo("DB 경로", str(ROOT))

    def register_hotkeys(self):
        if sys.platform != "win32":
            return
        initial_arm = self._should_arm_global_hotkeys()
        self._hotkeys_armed_fg = initial_arm

        def loop():
            from ctypes import wintypes

            u = ctypes.WinDLL("user32", use_last_error=True)
            k = ctypes.windll.kernel32
            m = wintypes.MSG()
            self.hot_thread_id = k.GetCurrentThreadId()
            u.PeekMessageW(ctypes.byref(m), None, 0, 0, 0)

            r_preset0 = RADIAL_KEY_PRESETS.get(self._radial_key_active, RADIAL_KEY_PRESETS[DEFAULT_RADIAL_KEY])
            cur_rad_mod = int(r_preset0["mod"]) if (r_preset0.get("kind") == "keyboard" and int(r_preset0["vk"]) > 0) else 0
            cur_rad_vk = int(r_preset0["vk"]) if (r_preset0.get("kind") == "keyboard" and int(r_preset0["vk"]) > 0) else 0
            f8_armed = bool(self._f8_scan_armed)
            is_armed = False
            logged_once = False

            def _unregister_all() -> None:
                nonlocal is_armed
                for hid in list(self.hotkeys):
                    u.UnregisterHotKey(None, hid)
                self.hotkeys.clear()
                is_armed = False

            def _register_all(*, first_log: bool = False) -> None:
                nonlocal is_armed
                if is_armed:
                    return
                specs: list[tuple[int, int, int, str, int | None]] = [
                    (600, 0x4000, 0x75, "F6", None),
                    (601, 0x4000, 0x76, "F7", None),
                    (603, 0x4000, 0x74, "F5", -3),
                    (604, 0x4000, 0xDD, "]", -4),
                    (608, 0x4000 | 0x0001, 0xDD, "Alt+] map auto/manual toggle", None),
                    (609, 0x4000 | 0x0001, 0x43, "Alt+C compass pings-only toggle", None),
                    (610, 0x4000 | 0x0001, 0x4E, "Alt+N next waypoint route cycle", None),
                    (605, 0x4000, 0xDB, "[", None),
                    (611, 0x4000 | 0x0004, 0xDB, "{ (Shift+[)", None),
                ]
                if cur_rad_vk > 0:
                    specs.append((606, 0x4000 | cur_rad_mod, cur_rad_vk, f"radial 0x{cur_rad_vk:X}", None))
                if cur_rad_vk != 0x73:
                    specs.append((607, 0x4000, 0x73, "F4 stash scan", None))
                if f8_armed:
                    specs.append((602, 0x4000, 0x77, "F8", -2))

                core_ok = 0
                for hid, mod_f, vk_c, lbl, err_evt in specs:
                    if hid in self.hotkeys:
                        continue
                    if u.RegisterHotKey(None, hid, mod_f, vk_c):
                        self.hotkeys.append(hid)
                        if hid in (600, 601):
                            core_ok += 1
                        if first_log:
                            _LOG.info("Global hotkey registered (game-foreground scoped): %s (id=%d)", lbl, hid)
                    else:
                        werr = ctypes.get_last_error()
                        if first_log:
                            _LOG.warning("Global hotkey registration failed: %s (win_err=%d)", lbl, werr)
                        if err_evt is not None:
                            self.hot_events.put(err_evt)
                if core_ok < 2 and 600 not in self.hotkeys and 601 not in self.hotkeys:
                    self.hot_events.put(-1)
                is_armed = True

            if initial_arm:
                _register_all(first_log=True)
                logged_once = True
            else:
                _LOG.info("Global hotkeys standby (foreground-scoped: active only inside game window; normal chat free)")

            try:
                while u.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
                    if m.message == 0x312:
                        self.hot_events.put(int(m.wParam))
                    elif m.message == 0x8003:
                        if int(m.wParam):
                            _register_all(first_log=not logged_once)
                            logged_once = True
                        else:
                            _unregister_all()
                    elif m.message == 0x8001:
                        f8_armed = bool(m.wParam)
                        if is_armed:
                            if f8_armed and 602 not in self.hotkeys:
                                if u.RegisterHotKey(None, 602, 0x4000, 0x77):
                                    self.hotkeys.append(602)
                                else:
                                    self.hot_events.put(-2)
                            elif not f8_armed and 602 in self.hotkeys:
                                u.UnregisterHotKey(None, 602)
                                self.hotkeys.remove(602)
                    elif m.message == 0x8002:
                        cur_rad_mod, cur_rad_vk = int(m.wParam), int(m.lParam)
                        if is_armed:
                            if 606 in self.hotkeys:
                                u.UnregisterHotKey(None, 606)
                                self.hotkeys.remove(606)
                            if cur_rad_vk == 0x73 and 607 in self.hotkeys:
                                u.UnregisterHotKey(None, 607)
                                self.hotkeys.remove(607)
                            if cur_rad_vk > 0:
                                if u.RegisterHotKey(None, 606, 0x4000 | cur_rad_mod, cur_rad_vk):
                                    self.hotkeys.append(606)
                                    _LOG.info("Global radial hotkey updated (vk=0x%X mod=0x%X)", cur_rad_vk, cur_rad_mod)
                                else:
                                    _LOG.warning("Global radial hotkey update failed (win_err=%d)", ctypes.get_last_error())
                            if cur_rad_vk != 0x73 and 607 not in self.hotkeys:
                                if u.RegisterHotKey(None, 607, 0x4000, 0x73):
                                    self.hotkeys.append(607)
            finally:
                _unregister_all()

        threading.Thread(target=loop, daemon=True).start()

    def reload_radial_hotkey(self, key_name: str | None = None):
        """Re-register global radial trigger key (id=606) or mouse side-button watcher live without restarting."""
        target = normalize_radial_key(
            key_name if key_name is not None else self.s.get(RADIAL_KEY_SETTING, DEFAULT_RADIAL_KEY)
        )
        if target == self._radial_key_active:
            return
        self._radial_key_active = target
        preset = RADIAL_KEY_PRESETS[target]
        is_kb = preset.get("kind") == "keyboard" and int(preset["vk"]) > 0
        if sys.platform == "win32" and self.hot_thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(
                    self.hot_thread_id,
                    0x8002,
                    int(preset["mod"]) if is_kb else 0,
                    int(preset["vk"]) if is_kb else 0,
                )
            except Exception:
                pass
        self.hover.sync_radial_mouse_watcher(target)
        self.hover.refresh_hotkey_hud()
        if self.mini_bar and self.mini_bar.winfo_exists():
            self.mini_bar.set_status(
                f"라디얼 휠 키 변경됨: {preset['label']}" if preset["vk"] > 0 else "라디얼 휠 단축키 꺼짐"
            )

    def poll_hotkeys(self):
        if sys.platform == "win32" and self.hot_thread_id:
            try:
                fg = int(ctypes.windll.user32.GetForegroundWindow() or 0)
                if fg != self._last_fg_hwnd or self._hotkeys_armed_fg is None:
                    self._last_fg_hwnd = fg
                    want_arm = self._should_arm_global_hotkeys()
                    if want_arm != self._hotkeys_armed_fg:
                        if ctypes.windll.user32.PostThreadMessageW(
                            self.hot_thread_id, 0x8003, 1 if want_arm else 0, 0
                        ):
                            self._hotkeys_armed_fg = want_arm
            except Exception:
                pass
        try:
            while True:
                event = self.hot_events.get_nowait()
                if event == 600:
                    _LOG.info("Global hotkey F6 pressed")
                    self.toggle_hud()
                elif event == 601:
                    self.show_main()
                elif event == 602:
                    self.scan_once()
                elif event == 603:
                    _LOG.info("Global hotkey F5 pressed")
                    self.hover.sync_quests_now(from_button=False)
                elif event == 604:
                    _LOG.info("Global hotkey ] pressed")
                    self.hover.toggle_map_overlay(from_button=False)
                elif event in (605, 611):
                    _LOG.info("Global hotkey %s pressed", "{" if event == 611 else "[")
                    self.hover.toggle_growth_overlay(from_button=False)
                elif event == 606:
                    _LOG.info("Global radial hotkey pressed (%s)", self._radial_key_active)
                    self.hover.trigger_radial_menu()
                elif event == 607:
                    _LOG.info("Global hotkey F4 stash scan pressed")
                    self.hover.scan_stash_now(from_button=False)
                elif event == 608:
                    _LOG.info("Global hotkey Alt+] map auto/manual mode toggle pressed")
                    self.hover.toggle_map_auto_mode()
                elif event == 609:
                    _LOG.info("Global hotkey Alt+C compass pings-only toggle pressed")
                    self.hover.toggle_compass_pings_only()
                elif event == 610:
                    _LOG.info("Global hotkey Alt+N next temp waypoint pressed")
                    self.hover.advance_temp_waypoint()
                elif event == -3:
                    self.hover.status("전역 F5 단축키가 다른 프로그램과 충돌했습니다 · [퀘스트 지금 읽기] 버튼 또는 자동 추적을 사용하세요.")
                elif event == -4:
                    self.hover.status("전역 ] 단축키가 다른 프로그램과 충돌했습니다 · [맵 퀘스트 핀 (])] 버튼을 사용하세요.")
                elif event == -2 and self.tool("scan"):
                    self.tool("scan").status.set("전역 F8 충돌 · 창 안의 영역 1회 인식 버튼을 사용하세요.")
                elif event == -1:
                    self.status.set("전역 F6/F7 등록 충돌: 창 내부 버튼을 사용하세요.")
        except queue.Empty:
            pass
        try:
            while True:
                t_act, t_arg = self.tray_events.get_nowait()
                self._handle_tray_action(t_act, t_arg)
        except queue.Empty:
            pass
        if not self.root.winfo_exists():
            return
        self.root.after(60, self.poll_hotkeys)

    def show_main(self):
        if self.mini_bar is not None:
            self.mini_bar.show()
            return
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide_hud(self):
        self.hover.stop()
        self.hud.withdraw()
        self.hud_visible = False
        if self.tool("scan"):
            self.tool("scan").stop()
        if self.tool("growth"):
            self.tool("growth").hide_overlay()

    def toggle_hud(self):
        if self.mini_bar is not None:
            if self.hud_visible:
                self.hud.withdraw()
                self.hud_visible = False
            self.hover.toggle_master_overlay(announce_toast=True)
            return
        if self.hud_visible or self.hover.session or self.hover.full_session:
            self.hide_hud()
            return
        if self.hover.mode.get():
            self.hover.start()
            return
        if not self.selected:
            self.status.set("아이템을 선택하거나 툴팁을 인식한 뒤 F6을 누르세요.")
            return
        self.hud.deiconify()
        self.hud_visible = True
        if sys.platform == "win32":
            # Own window only; click-through and no activation. No game handles or hooks.
            self.hud.update_idletasks()
            u = ctypes.windll.user32
            u.GetParent.argtypes = [ctypes.c_void_p]
            u.GetParent.restype = ctypes.c_void_p
            u.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            u.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
            h = u.GetParent(self.hud.winfo_id()) or self.hud.winfo_id()
            u.SetWindowLongW(h, -20, u.GetWindowLongW(h, -20) | 0x20 | 0x08000000 | 0x00080000)
            try:
                u.SetWindowDisplayAffinity(ctypes.c_void_p(h), ctypes.c_uint32(0x11))
            except Exception:
                pass

    def setup_downloads(self):
        if self.pending:
            return
        if self.s.get("item_source_sha") or self.s.get("loc_hash"):
            self.status.set("등록된 데이터가 있습니다. 데이터 관리에서 갱신할 자료만 직접 선택하세요.")
            return
        folder = Path.home() / "Downloads"
        items = folder / "HUNGER_어시스턴트_EA_1.0_51930.zip"
        patch = folder / "Hunger 한글패치.zip"
        if not (items.is_file() and patch.is_file()):
            self.status.set("다운로드 폴더에 두 ZIP이 없습니다. 데이터 관리에서 각각 직접 선택하세요.")
            return
        if not messagebox.askyesno(
            "첫 설정 · 로컬 가져오기",
            f"{items}\n{patch}\n\n두 자료를 사용할 권한이 있고 한글 전용판으로 등록하시겠습니까?\n"
            "아이템 목록과 번역을 순서대로 가져옵니다. 한영 병기판은 개별 가져오기를 이용하세요.",
            parent=self.root,
        ):
            return
        try:
            self.s.import_items(items)
        except Exception as exc:
            messagebox.showerror("아이템 가져오기 실패", str(exc), parent=self.root)
            return
        self.catalog_changed()
        self.start_patch(patch, "korean", False)

    def import_items(self):
        p = filedialog.askopenfilename(filetypes=[("아이템 데이터", "*.zip *.json"), ("모든 파일", "*.*")])
        if not p:
            return
        if self.pending:
            self.status.set("번역 갱신 완료 후 가져오세요.")
            return
        try:
            self.status.set(f"아이템 {self.s.import_items(p)}개 로컬 저장 완료")
            self.catalog_changed()
        except Exception as e:
            messagebox.showerror("가져오기 실패", str(e))

    def catalog_changed(self):
        self.hover.stop("아이템 목록이 변경되었습니다. F6으로 인식을 다시 시작하세요.")
        if self.tool("scan"):
            self.tool("scan").reset()
        if self.tool("slots"):
            self.tool("slots").reset()
        self.refresh()
        for name in ("planner", "valuation", "map", "economy"):
            window = self.tool(name)
            if window:
                window.refresh()

    def import_patch(self):
        p = filedialog.askopenfilename(filetypes=[("한글패치", "*.zip *.locres"), ("모든 파일", "*.*")])
        if not p:
            return
        mode = (
            "korean"
            if messagebox.askyesno(
                "번역판 선택", "한글 전용판을 사용합니까?\n아니오 = 한영 병기판 (단일 locres는 자동 사용)"
            )
            else "bilingual"
        )
        self.start_patch(p, mode, False)

    def start_patch(self, p, mode, automatic):
        if self.pending:
            return
        self.hover.stop("번역 갱신 후 F6으로 인식을 다시 시작하세요.")
        self.pending = True
        self.status.set(
            "한글패치가 변경되었습니다. 변경된 한글패치 파일을 불러옵니다."
            if automatic
            else "한글패치 데이터 분석 중…"
        )
        if automatic:
            self.hide_hud()
            self.root.bell()

        def work():
            s = None
            try:
                s = Store(DB)
                r = s.import_patch(p, mode)
                self.results.put((True, r, automatic))
            except Exception as e:
                self.results.put((False, str(e), automatic))
            finally:
                if s:
                    s.db.close()

        threading.Thread(target=work, daemon=True).start()

    def poll_results(self):
        try:
            ok, r, auto = self.results.get_nowait()
            self.pending = False
            if ok:
                text = f"한글패치 업데이트 완료 · 문자열 {r['entries']:,} · 매핑 {r['matched']} · 이름 변경 {r['changed']} · 미확정 {len(r['missing']) + len(r['ambiguous'])}"
                self.s.planner.invalidate()
                self.status.set(text)
                self.catalog_changed()
                messagebox.showinfo("번역 데이터 갱신", text + "\n보유량 및 개인 설정은 유지됩니다.")
            else:
                self.status.set("한글패치 갱신 실패: 기존 DB 유지 / 새 ZIP을 직접 가져오세요.")
                messagebox.showwarning("번역 확인 필요", r)
        except queue.Empty:
            pass
        self.root.after(250, self.poll_results)

    def set_watch(self):
        p = filedialog.askopenfilename(
            title="게임 설치 폴더의 Hunger/Content/Localization/Game/en/Game.locres 선택",
            filetypes=[("Game.locres", "*.locres")],
        )
        if p:
            with self.s.db:
                self.s.set("watch_path", p)
            self.watch_sig = None
            self.status.set("한글패치 변경 감시 등록: " + p)

    def stop_watch(self):
        with self.s.db:
            self.s.set("watch_path", "")
        self.watch_sig = None
        self.status.set("설치 번역 파일 감시 중지")

    def watch(self):
        try:
            if self.s.sync_external_changes():
                self._sync_profile_bar()
                self.hover.sync_live_overlay_settings()
                self.stock_changed()
                self.sync_mini_bar()
            p = self.s.get("watch_path")
            if p and not self.pending:
                path = Path(p)
                st = path.stat()
                sig = (st.st_size, st.st_mtime_ns)
                if sig != self.watch_sig:
                    if st.st_size > MAX:
                        raise ValueError("번역 파일 크기 초과")
                    data = path.read_bytes()
                    st2 = path.stat()
                    if sig == (st2.st_size, st2.st_mtime_ns):
                        self.watch_sig = sig
                        h = hashlib.sha256(data).hexdigest()
                        if h != self.s.get("loc_hash"):
                            self.start_patch(p, self.s.get("loc_mode", "korean"), True)
        except Exception as e:
            _LOG.warning("Watch loop check error: %s", e)
            self.status.set("번역 파일 감시 확인 필요: " + str(e))
        self.root.after(1500, self.watch)

    def schedule_search(self, *_):
        if self.job:
            self.root.after_cancel(self.job)
        self.job = self.root.after(160, self.refresh)

    def refresh(self):
        if self.job:
            self.root.after_cancel(self.job)
        self.job = None
        selected = self.selected
        self.tree.delete(*self.tree.get_children())
        rows = self.s.search(self.q.get(), limit=9070)
        for i in rows:
            self.tree.insert(
                "",
                "end",
                iid=i["id"],
                values=(
                    i["ko"],
                    i["en"],
                    i["category"],
                    i["price"] if i["price"] is not None else "미확인",
                    i["tier"],
                ),
            )
        if selected and self.tree.exists(selected):
            self.tree.selection_set(selected)
            self.choose()
        elif selected:
            self.clear_selection()

    def clear_selection(self):
        self.selected = None
        if self.hud_visible:
            self.hide_hud()
        self.title.set("아이템을 선택하세요")
        self.info.set("")
        self.advice.set("")
        self.hudtext.configure(text="아이템 선택 후 F6")
        for field in self.fields.values():
            field.set("")
        self.shared_usable.set(False)
        self.lock.set(False)
        self.known.set(False)

    def stock_snapshot(self):
        return {
            k: (self.s.count(self.selected, k), None)
            for k in ("stash", "bag")
        }

    def choose(self, *_):
        ids = self.tree.selection()
        if not ids:
            return
        self.selected = ids[0]
        i = self.s.db.execute("SELECT * FROM items WHERE id=?", (self.selected,)).fetchone()
        p = self.s.pref(self.selected)
        prof = self.s.profiles.active()
        self.title.set(f"{i['ko']}\n{i['en']}  [{prof.display_tag}]")
        import json

        quests = "\n".join(json.loads(i["quests"])) or "기록 없음"
        price = (
            "미확인" if i["price"] is None else f"{i['price']:,}동 / 최대 스택 {i['price'] * i['stack']:,}동"
        )
        self.info.set(
            f"ID: {i['id']}\n{i['category']} / {i['rarity']} / {i['tier']}\n기준가: {price} (실매입가 아님)\n최대 스택: {i['stack']}\n퀘스트 (원본 DB 표기):\n{quests}"
        )
        self.snapshot = self.stock_snapshot()
        for k in ("stash", "bag"):
            n = self.snapshot.get(k, (None, None))[0]
            self.fields[k].set("" if n is None else str(n))
        shared_qty, shared_ok = self.s.profiles.get_shared_stash(self.selected)
        self.fields["shared"].set("" if shared_qty is None else str(shared_qty))
        self.shared_usable.set(bool(shared_ok))
        self.fields["target"].set("" if not p or p["target"] is None else str(p["target"]))
        self.lock.set(bool(p and p["locked"]))
        self.known.set(bool(p and p["recipe_known"]))
        dec = self.s.recommend(self.selected)
        t, why = self.s.target(i)
        future_line = ""
        if dec.future_quests:
            f_qty = (
                f"총 {dec.future_required_total}개 예정"
                if (dec.future_required_total is not None and not dec.future_qty_uncertain)
                else "수량 일부 미확인"
            )
            f_add = (
                f" · 추가 {dec.future_additional_needed}개 보관 권장"
                if (dec.future_additional_needed is not None and dec.future_additional_needed > 0)
                else (" · 필요량 확보됨" if dec.future_additional_needed == 0 else "")
            )
            future_line = f"\n미래 퀘스트: {', '.join(dec.reference_candidates[:3])} ({f_qty}{f_add})"
        self.advice.set(
            f"{dec.badge}  ({dec.advice_label})\n{dec.advice_detail}{future_line}\n"
            f"목표: {t if t is not None else '미설정/확인 필요'} ({why})"
        )
        self.hudtext.configure(text=f"{dec.card_title}\n{dec.card_detail}")

    def save(self):
        if not self.selected:
            return
        try:
            vals = {k: (int(v.get()) if v.get().strip() else None) for k, v in self.fields.items()}
            if any(v is not None and not 0 <= v <= 1000000 for v in vals.values()):
                raise ValueError("0~1,000,000 사이의 정수")
            if self.stock_snapshot() != self.snapshot:
                self.choose()
                raise ValueError("재고가 변경되어 최신 수량을 불러왔습니다. 다시 확인하세요.")
            for k in ("stash", "bag"):
                if vals[k] != self.snapshot.get(k, (None, None))[0]:
                    self.s.put(self.selected, k, vals[k])
            self.s.profiles.set_shared_stash(
                self.selected, vals["shared"], shared_usable=bool(self.shared_usable.get())
            )
            self.s.save_pref(self.selected, vals["target"], bool(self.lock.get()), bool(self.known.get()))
            self.stock_changed()
            self.status.set(f"[{self.s.profiles.active().display_tag}] 수동 보유량 및 개인 설정 저장 완료")
        except Exception as e:
            messagebox.showerror("저장 실패", str(e))

    def close(self):
        self.hover.stop()
        if self.pending:
            messagebox.showinfo("갱신 중", "번역 갱신 완료 후 종료하세요.")
            return
        if self.tool("scan"):
            self.tool("scan").close()
        if self.tool("diag"):
            self.tool("diag").close()
        if self.tool("growth"):
            self.tool("growth").close()
        self.hover.close()
        if self.tray is not None:
            tr, self.tray = self.tray, None
            try:
                tr.stop()
            except Exception:
                _LOG.exception("Error stopping SystemTrayController")
        if self.mini_bar is not None:
            bar, self.mini_bar = self.mini_bar, None
            bar.destroy()
        if self.companion is not None:
            comp, self.companion = self.companion, None
            try:
                comp.close()
            except Exception:
                _LOG.exception("Error closing embedded CompanionRuntime")
        if sys.platform == "win32" and self.hot_thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.hot_thread_id, 0x12, 0, 0)
        self.s.db.close()
        close_file_handlers()
        self.root.destroy()


def main(argv: list[str] | None = None) -> None:
    args_list = list(sys.argv[1:] if argv is None else argv)
    setup_logging("desktop")
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
    legacy_flag = "--legacy" in args_list
    no_web_flag = "--no-web" in args_list
    min_tray_flag = "--minimized-tray" in args_list
    _app_mutex = None
    if sys.platform == "win32" and not legacy_flag:
        from companion_runtime import DEFAULT_PORT, open_browser, running_url

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        mutex_name = f"Local\\PlayAssistant_{GAME_SPEC.game_id}_{DEFAULT_PORT}"
        _app_mutex = kernel32.CreateMutexW(None, False, mutex_name)
        already = ctypes.get_last_error() == 183
        existing_url = running_url(DEFAULT_PORT)
        if existing_url:
            _LOG.info("Existing PlayAssistant instance already active at %s; focusing & exiting duplicate.", existing_url)
            if not no_web_flag and not min_tray_flag:
                open_browser(existing_url)
            return
        if already:
            _LOG.info("Single-instance mutex %s already held; proceeding after health probe.", mutex_name)
    root = tk.Tk()
    install_tk_exception_hook(root, _LOG)
    App(
        root,
        start_companion=not legacy_flag,
        open_dashboard=(not legacy_flag and not no_web_flag),
        start_minimized_to_tray=min_tray_flag,
    )
    root.mainloop()


if __name__ == "__main__":
    main()
