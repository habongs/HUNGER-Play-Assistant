"""Frameless dark gamer floating Mini Control Bar (v1.0.1).

Replaces standard OS window chrome (zero bright white title bar!) with a sleek
1-row dark tactical pill bar that can be dragged freely across monitors, collapsed
into a micro-pill, pinned always-on-top, and excluded from screen capture via
Win32 WDA_EXCLUDEFROMCAPTURE (0x11).
"""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk

from hover_border import _window_api, exclude_from_capture
from radial_menu import RADIAL_KEY_PRESETS, RADIAL_KEY_SETTING, DEFAULT_RADIAL_KEY


_BG = "#0B1215"
_SURFACE = "#132026"
_SURFACE_HOVER = "#1C2F38"
_BORDER = "#2B424D"
_FG = "#ECF5F3"
_MUTED = "#87A0A8"
_DIM = "#647B84"
_GREEN = "#53F291"
_GREEN_BG = "#113624"
_BLUE = "#53B4FF"
_BLUE_BG = "#102C40"
_AMBER = "#FBBF24"
_DANGER = "#EF4444"
_DANGER_BG = "#3B151A"

_POS_KEY = "mini_bar.pos.v1"
_TOPMOST_KEY = "mini_bar.topmost.v1"


def _virtual_screen_rect() -> tuple[int, int, int, int]:
    if sys.platform != "win32":
        return 0, 0, 1920, 1080
    try:
        u = ctypes.windll.user32
        vx = int(u.GetSystemMetrics(76))
        vy = int(u.GetSystemMetrics(77))
        vw = int(u.GetSystemMetrics(78)) or 1920
        vh = int(u.GetSystemMetrics(79)) or 1080
        return vx, vy, vw, vh
    except Exception:
        return 0, 0, 1920, 1080


class MiniControlBar:
    """Frameless dark floating companion controller (zero OS white title bar)."""

    def __init__(self, app):
        self.app = app
        gname = getattr(getattr(app, "game_spec", None), "display_name", "HUNGER")
        self.win = tk.Toplevel(app.root, bg=_BORDER)
        self.win.title(f"{gname} Assistant · v4.8.21")
        self.win.overrideredirect(True)
        self.win.resizable(False, False)
        self.win.protocol("WM_DELETE_WINDOW", self._on_close)

        self._collapsed = False
        self._topmost = str(app.s.get(_TOPMOST_KEY, "0")).strip().lower() in ("1", "true", "yes", "on")
        self._drag_origin: tuple[int, int, int, int] | None = None

        # Outer 1px border frame -> inner dark surface
        self.shell = tk.Frame(self.win, bg=_BG)
        self.shell.pack(fill="both", expand=True, padx=1, pady=1)

        # Left 3px live status accent stripe
        self.accent_bar = tk.Frame(self.shell, bg=_AMBER, width=3)
        self.accent_bar.pack(side="left", fill="y")

        self.body = tk.Frame(self.shell, bg=_BG)
        self.body.pack(side="left", fill="both", expand=True)

        # Row 1: Drag handle + brand + actions + window controls
        self.top = tk.Frame(self.body, bg=_BG, padx=8, pady=5)
        self.top.pack(fill="x")

        # Left drag grip + brand + active profile pill
        self.brand = tk.Frame(self.top, bg=_BG, cursor="fleur")
        self.brand.pack(side="left")
        self.grip = tk.Label(self.brand, text="⋮⋮", bg=_BG, fg=_DIM, font=("맑은 고딕", 10, "bold"), cursor="fleur")
        self.grip.pack(side="left", padx=(0, 4))
        self.dot = tk.Label(self.brand, text="●", bg=_BG, fg=_AMBER, font=("맑은 고딕", 10, "bold"), cursor="fleur")
        self.dot.pack(side="left", padx=(0, 4))
        self.title_lbl = tk.Label(
            self.brand, text=gname, bg=_BG, fg=_FG, font=("맑은 고딕", 9, "bold"), cursor="fleur"
        )
        self.title_lbl.pack(side="left")
        self.profile_var = tk.StringVar(value="")
        self.profile_lbl = tk.Label(
            self.brand,
            textvariable=self.profile_var,
            bg=_SURFACE,
            fg=_MUTED,
            font=("맑은 고딕", 8),
            padx=6,
            pady=2,
            cursor="fleur",
        )
        self.profile_lbl.pack(side="left", padx=(6, 0))

        # Center high-frequency in-game overlay actions (collapsible)
        self.mid = tk.Frame(self.top, bg=_BG)
        self.mid.pack(side="left", padx=(10, 0))

        gspec = getattr(app, "game_spec", None)
        gmeta = (getattr(gspec, "metadata", None) or {}) if gspec is not None else {}
        g_id = getattr(gspec, "game_id", "hunger")
        self._overlay_allowed = (
            getattr(getattr(gspec, "safety", None), "overlay_policy", "allowed_opt_in") != "second_screen_only"
        )
        supports_maps = bool(gmeta.get("supports_maps", g_id == "hunger")) and self._overlay_allowed
        supports_growth = bool(gmeta.get("supports_growth", g_id == "hunger")) and self._overlay_allowed

        self.btn_overlay = self._make_btn(
            self.mid,
            "F6 오버레이 OFF" if self._overlay_allowed else "🛡 보조모니터 전용",
            self._toggle_overlay if self._overlay_allowed else self._open_dashboard,
            fg=_FG if self._overlay_allowed else _GREEN,
            bg=_SURFACE if self._overlay_allowed else _GREEN_BG,
        )
        self.btn_overlay.pack(side="left", padx=(0, 5))

        self.btn_quest = self._make_btn(
            self.mid, "F5 퀘스트", lambda: app.hover.sync_quests_now(from_button=True), fg=_FG, bg=_SURFACE
        )
        if self._overlay_allowed and g_id == "hunger":
            self.btn_quest.pack(side="left", padx=(0, 5))

        self.btn_stash = self._make_btn(
            self.mid, "F4 창고", lambda: app.hover.scan_stash_now(from_button=True), fg=_FG, bg=_SURFACE
        )
        if self._overlay_allowed and g_id == "hunger":
            self.btn_stash.pack(side="left", padx=(0, 5))

        self.btn_map = self._make_btn(
            self.mid, "] 지도(자동)", lambda: app.hover.toggle_map_overlay(from_button=True), fg=_FG, bg=_SURFACE
        )
        self.btn_map.bind("<Button-3>", lambda _e: self._toggle_map_auto_mode())
        if supports_maps:
            self.btn_map.pack(side="left", padx=(0, 5))

        self.btn_growth = self._make_btn(
            self.mid, "[ 성장", lambda: app.hover.toggle_growth_overlay(from_button=True), fg=_FG, bg=_SURFACE
        )
        if supports_growth:
            self.btn_growth.pack(side="left", padx=(0, 5))

        self.btn_web = self._make_btn(
            self.mid, "대시보드", self._open_dashboard, fg=_BLUE, bg=_BLUE_BG
        )
        self.btn_web.pack(side="left", padx=(0, 5))

        self.btn_ai = self._make_btn(
            self.mid, "✦ AI", self._open_ai_copilot, fg=_GREEN, bg=_GREEN_BG
        )
        self.btn_ai.pack(side="left", padx=(0, 5))

        self.btn_adv = self._make_btn(
            self.mid, "⚙ 고급", self._toggle_advanced, fg=_MUTED, bg=_SURFACE
        )
        self.btn_adv.pack(side="left")

        # Right compact window chrome: Hotkey HUD toggle, Pin (topmost), Collapse pill, Close (×)
        self.win_ctrl = tk.Frame(self.top, bg=_BG)
        self.win_ctrl.pack(side="right", padx=(8, 0))

        self.btn_hud_hint = self._make_icon_btn(
            self.win_ctrl, "⌨", self._toggle_hotkey_hud, fg=_GREEN
        )
        self.btn_hud_hint.pack(side="left", padx=(0, 3))

        self.btn_pin = self._make_icon_btn(self.win_ctrl, "📌", self._toggle_topmost, fg=_MUTED)
        self.btn_pin.pack(side="left", padx=(0, 3))

        self.btn_collapse = self._make_icon_btn(self.win_ctrl, "◀", self._toggle_collapse, fg=_MUTED)
        self.btn_collapse.pack(side="left", padx=(0, 3))

        self.btn_tray = self._make_icon_btn(
            self.win_ctrl, "▽", self.hide_to_tray, fg=_MUTED
        )
        self.btn_tray.pack(side="left", padx=(0, 3))

        self.btn_close = self._make_icon_btn(
            self.win_ctrl, "×", self._on_close, fg=_MUTED, hover_bg=_DANGER_BG, hover_fg=_DANGER
        )
        self.btn_close.pack(side="left")

        # Row 2: Subtle 1-line status strip (also draggable, hidden when collapsed)
        self.status_sep = tk.Frame(self.body, bg=_BORDER, height=1)
        self.status_sep.pack(fill="x")
        self.status_var = tk.StringVar(value=self._default_status_hint())
        self.status_lbl = tk.Label(
            self.body,
            textvariable=self.status_var,
            bg=_BG,
            fg=_MUTED,
            anchor="w",
            font=("맑은 고딕", 8),
            padx=10,
            pady=2,
            cursor="fleur",
        )
        self.status_lbl.pack(fill="x")

        # Bind smooth dragging across all non-button header widgets
        for widget in (self.brand, self.grip, self.dot, self.title_lbl, self.profile_lbl, self.top, self.status_lbl):
            widget.bind("<ButtonPress-1>", self._on_drag_start)
            widget.bind("<B1-Motion>", self._on_drag_motion)
            widget.bind("<ButtonRelease-1>", self._on_drag_end)

        self.win.bind("<Escape>", self._on_escape)
        self.win.bind("<F6>", lambda _: self._toggle_overlay())
        self.win.bind("<Unmap>", self._on_unmap)

        # Position cleanly (restoring saved position clamped to virtual screen)
        self._apply_topmost()
        self.win.update_idletasks()
        x, y = self._load_initial_position()
        self.win.geometry(f"+{x}+{y}")

        if sys.platform == "win32":
            self.win.update_idletasks()
            self._sync_capture_affinity()

        self.refresh()

    def _default_status_hint(self) -> str:
        rk = str(self.app.s.get(RADIAL_KEY_SETTING, DEFAULT_RADIAL_KEY) or DEFAULT_RADIAL_KEY).strip().lower()
        short = RADIAL_KEY_PRESETS.get(rk, RADIAL_KEY_PRESETS[DEFAULT_RADIAL_KEY])["short"]
        wheel_part = f" · {short} 꾹 눌러 6방향 라디얼 휠" if short != "OFF" else ""
        return f"준비됨{wheel_part} · F4 창고 · F5 퀘스트 · F6 오버레이 · [ 성장 · ] 지도 핀"

    def _load_initial_position(self) -> tuple[int, int]:
        vx, vy, vw, vh = _virtual_screen_rect()
        raw = str(self.app.s.get(_POS_KEY, "") or "").strip()
        if "," in raw:
            parts = raw.split(",", 1)
            try:
                px, py = int(parts[0]), int(parts[1])
                cx = max(vx + 8, min(vx + vw - 220, px))
                cy = max(vy + 8, min(vy + vh - 60, py))
                return cx, cy
            except ValueError:
                pass
        return vx + 24, vy + 24

    def _save_position(self) -> None:
        try:
            px, py = int(self.win.winfo_x()), int(self.win.winfo_y())
            with self.app.s.db:
                self.app.s.set(_POS_KEY, f"{px},{py}")
        except Exception:
            pass

    def _on_drag_start(self, event) -> None:
        self._drag_origin = (int(event.x_root), int(event.y_root), int(self.win.winfo_x()), int(self.win.winfo_y()))

    def _on_drag_motion(self, event) -> None:
        if self._drag_origin is None:
            return
        sx, sy, wx, wy = self._drag_origin
        nx = wx + (int(event.x_root) - sx)
        ny = wy + (int(event.y_root) - sy)
        self.win.geometry(f"+{nx}+{ny}")

    def _on_drag_end(self, _event) -> None:
        if self._drag_origin is not None:
            self._drag_origin = None
            self._save_position()

    def _make_btn(self, parent, text: str, command, *, fg: str, bg: str) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=_SURFACE_HOVER,
            activeforeground=_FG,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=_BORDER,
            font=("맑은 고딕", 8, "bold"),
            padx=8,
            pady=3,
            cursor="hand2",
        )

    def _make_icon_btn(
        self,
        parent,
        text: str,
        command,
        *,
        fg: str,
        hover_bg: str = _SURFACE_HOVER,
        hover_fg: str = _FG,
    ) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=_SURFACE,
            fg=fg,
            activebackground=hover_bg,
            activeforeground=hover_fg,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=_BORDER,
            font=("맑은 고딕", 8, "bold"),
            width=3,
            pady=2,
            cursor="hand2",
        )
        btn.bind("<Enter>", lambda _e: btn.configure(bg=hover_bg, fg=hover_fg))
        btn.bind("<Leave>", lambda _e: self._style_icon_idle(btn, fg))
        return btn

    def _style_icon_idle(self, btn: tk.Button, default_fg: str) -> None:
        if btn is self.btn_pin and self._topmost:
            btn.configure(bg=_BLUE_BG, fg=_BLUE, highlightbackground=_BLUE)
        elif btn is self.btn_hud_hint and getattr(self.app.hover, "hotkey_hud", None) and self.app.hover.hotkey_hud.enabled:
            btn.configure(bg=_GREEN_BG, fg=_GREEN, highlightbackground=_GREEN)
        else:
            btn.configure(bg=_SURFACE, fg=default_fg, highlightbackground=_BORDER)

    def _toggle_hotkey_hud(self) -> None:
        self.app.hover.toggle_hotkey_hud()
        self.refresh()

    def _sync_capture_affinity(self) -> None:
        """Apply WDA_EXCLUDEFROMCAPTURE ONLY when pinned always-on-top over the game.

        Leaving WDA_EXCLUDEFROMCAPTURE (0x11) on a non-topmost background window sitting on DISPLAY1
        keeps the primary output flagged in Windows 11 DWM's protected-affinity tracking table.
        """
        if sys.platform != "win32":
            return
        try:
            user = _window_api()
            root_hwnd = user.GetAncestor(self.win.winfo_id(), 2)
            if root_hwnd:
                if self._topmost:
                    exclude_from_capture(user, root_hwnd)
                elif hasattr(user, "SetWindowDisplayAffinity"):
                    user.SetWindowDisplayAffinity(root_hwnd, 0x00)
        except Exception:
            pass

    def _apply_topmost(self) -> None:
        try:
            self.win.attributes("-topmost", bool(self._topmost))
        except tk.TclError:
            pass
        self._sync_capture_affinity()
        if hasattr(self, "btn_pin"):
            self._style_icon_idle(self.btn_pin, _MUTED)
        if hasattr(self, "btn_hud_hint"):
            self._style_icon_idle(self.btn_hud_hint, _MUTED)

    def _toggle_topmost(self) -> None:
        self._topmost = not self._topmost
        self._apply_topmost()
        try:
            with self.app.s.db:
                self.app.s.set(_TOPMOST_KEY, "1" if self._topmost else "0")
        except Exception:
            pass
        self.set_status("미니 바 항상 위 고정 ON" if self._topmost else "미니 바 항상 위 고정 OFF")

    def _toggle_collapse(self) -> None:
        self._collapsed = not self._collapsed
        if self._collapsed:
            self.mid.pack_forget()
            self.status_sep.pack_forget()
            self.status_lbl.pack_forget()
            self.btn_collapse.configure(text="▶")
        else:
            self.mid.pack(side="left", padx=(10, 0), before=self.win_ctrl)
            self.status_sep.pack(fill="x")
            self.status_lbl.pack(fill="x")
            self.btn_collapse.configure(text="◀")
        self.win.update_idletasks()
        self.win.geometry("")  # Auto-fit tightly to collapsed/expanded width

    def _toggle_overlay(self) -> None:
        self.app.hover.toggle_master_overlay(announce_toast=True)
        self.refresh()

    def _toggle_map_auto_mode(self) -> None:
        self.app.hover.toggle_map_auto_mode()
        self.refresh()

    def _open_dashboard(self) -> None:
        if self.app.companion and self.app.companion.url:
            self.app.companion.open_browser()
            self.set_status(f"웹 대시보드 열기 ({self.app.companion.url})")
        else:
            self.set_status("내장 웹 대시보드가 실행 중이 아닙니다.")

    def _open_ai_copilot(self) -> None:
        if self.app.companion and self.app.companion.url:
            self.app.companion.open_browser("ai=1")
            self.set_status("AI 전술 코파일럿 프롬프트 열기 (Ctrl+K)")
        else:
            self.set_status("내장 웹 대시보드가 실행 중이 아닙니다.")

    def _toggle_advanced(self) -> None:
        if self.app.root.winfo_viewable():
            self.app.hide_advanced_window()
        else:
            self.app.show_advanced_window()
        self.refresh()

    def _on_escape(self, _event=None) -> None:
        # Esc on MiniControlBar must only dismiss visible transient overlays, never turn F6 master overlay OFF.
        self.app.hover._on_instant_dismiss_map("Esc")
        self.app.hover._on_instant_dismiss_menu("Esc")

    def _on_unmap(self, event) -> None:
        # Never stop in-game overlays when Windows transiently minimizes desktop windows (e.g. Win+D / mode switch).
        return

    def _on_close(self) -> None:
        self._save_position()
        self.app.close()

    def set_status(self, text: str) -> None:
        if not self.win.winfo_exists():
            return
        clean = " ".join((text or "").split())
        if len(clean) > 105:
            clean = clean[:104] + "…"
        if clean:
            self.status_var.set(clean)

    def refresh(self) -> None:
        if not self.win.winfo_exists():
            return
        try:
            prof = self.app.s.profiles.active()
            self.profile_var.set(prof.display_tag)
        except Exception:
            self.profile_var.set("")

        h = self.app.hover
        overlay_on = bool(h.session or h.full_session)
        if not getattr(self, "_overlay_allowed", True):
            self.btn_overlay.configure(
                text="🛡 보조모니터 전용", bg=_GREEN_BG, fg=_GREEN, highlightbackground=_GREEN
            )
            self.dot.configure(fg=_GREEN)
            self.accent_bar.configure(bg=_GREEN)
        elif overlay_on:
            self.btn_overlay.configure(
                text="F6 오버레이 ON", bg=_GREEN_BG, fg=_GREEN, highlightbackground=_GREEN
            )
            self.dot.configure(fg=_GREEN)
            self.accent_bar.configure(bg=_GREEN)
        else:
            self.btn_overlay.configure(
                text="F6 오버레이 OFF", bg=_SURFACE, fg=_FG, highlightbackground=_BORDER
            )
            self.dot.configure(fg=_AMBER)
            self.accent_bar.configure(bg=_AMBER)

        if hasattr(self, "btn_map") and getattr(self, "_overlay_allowed", True):
            auto_on = bool(getattr(h.map_ctrl, "auto_open_enabled", True)) and not bool(getattr(h.map_ctrl, "muted", False))
            self.btn_map.configure(
                text="] 지도(자동)" if auto_on else "] 지도(수동)",
                fg=_BLUE if auto_on else _FG,
                bg=_BLUE_BG if auto_on else _SURFACE,
                highlightbackground=_BLUE if auto_on else _BORDER,
            )
        adv_open = bool(self.app.root.winfo_exists() and self.app.root.winfo_viewable())
        self.btn_adv.configure(
            text="⚙ 닫기" if adv_open else "⚙ 고급",
            fg=_FG if adv_open else _MUTED,
        )
        self._style_icon_idle(self.btn_pin, _MUTED)
        if hasattr(self, "btn_hud_hint"):
            self._style_icon_idle(self.btn_hud_hint, _MUTED)

    def winfo_exists(self) -> bool:
        try:
            return bool(self.win.winfo_exists())
        except tk.TclError:
            return False

    def winfo_viewable(self) -> bool:
        try:
            return bool(self.win.winfo_viewable())
        except tk.TclError:
            return False

    def hide_to_tray(self, *, quiet: bool = False) -> None:
        """Hide the floating Mini Control Bar into the Windows System Tray while keeping hotkeys alive."""
        tray_obj = getattr(self.app, "tray", None)
        if tray_obj is None or not tray_obj.is_running:
            if not quiet:
                self.set_status("시스템 트레이가 비활성 상태입니다 (◀ 버튼으로 접을 수 있습니다).")
            return
        self._save_position()
        self.win.withdraw()
        self.app.sync_mini_bar()

    def show(self) -> None:
        if self.win.winfo_exists():
            self.win.deiconify()
            self.win.lift()
            self.refresh()
            if getattr(self.app, "tray", None) is not None:
                try:
                    self.app.tray.update_snapshot()
                except Exception:
                    pass

    def destroy(self) -> None:
        if self.win.winfo_exists():
            self.win.destroy()
