"""Compact 1-row dark gamer Mini Control Bar for unified single-launch mode (v0.9.0).

Replaces the cluttered 1160x780 legacy Tkinter desktop window as the default desktop shell
while keeping the legacy window 1-click accessible via the '⚙ 고급' button.

UX principles applied:
  - Progressive Disclosure: only 5 high-frequency gamer actions on screen; dev/admin tools hidden
  - Fitts's Law: generous pill targets for F6 (Overlay), F9 (Quest Sync), ] (Map Pins), Dashboard
  - Zero self-capture: applies Win32 WDA_EXCLUDEFROMCAPTURE (0x11) so BitBlt never captures the bar
"""

from __future__ import annotations

import sys
import tkinter as tk

from hover_border import _window_api, exclude_from_capture


_BG = "#0B1215"
_SURFACE = "#131F24"
_SURFACE_HOVER = "#1C2E36"
_BORDER = "#243740"
_FG = "#ECF5F3"
_MUTED = "#87A0A8"
_GREEN = "#53F291"
_GREEN_BG = "#113624"
_BLUE = "#53B4FF"
_BLUE_BG = "#102C40"
_AMBER = "#FBBF24"


class MiniControlBar:
    """Sleek dark single-row companion controller owning unified app lifecycle."""

    def __init__(self, app):
        self.app = app
        self.win = tk.Toplevel(app.root, bg=_BG)
        self.win.title("HUNGER Assistant · v1.0.0")
        self.win.resizable(False, False)
        self.win.configure(bg=_BG)
        self.win.geometry("870x74+24+24")
        self.win.protocol("WM_DELETE_WINDOW", self._on_close)

        top = tk.Frame(self.win, bg=_BG, padx=10, pady=7)
        top.pack(fill="x")

        # Left: live indicator + brand + active profile pill
        brand = tk.Frame(top, bg=_BG)
        brand.pack(side="left")
        self.dot = tk.Label(brand, text="●", bg=_BG, fg=_GREEN, font=("맑은 고딕", 11, "bold"))
        self.dot.pack(side="left", padx=(0, 5))
        tk.Label(
            brand, text="HUNGER", bg=_BG, fg=_FG, font=("맑은 고딕", 10, "bold")
        ).pack(side="left")
        self.profile_var = tk.StringVar(value="")
        self.profile_lbl = tk.Label(
            brand,
            textvariable=self.profile_var,
            bg=_SURFACE,
            fg=_MUTED,
            font=("맑은 고딕", 9),
            padx=7,
            pady=2,
        )
        self.profile_lbl.pack(side="left", padx=(8, 0))

        # Center: high-frequency in-game overlay actions
        mid = tk.Frame(top, bg=_BG)
        mid.pack(side="left", padx=(14, 0))

        self.btn_overlay = self._make_btn(
            mid, "F6 오버레이 OFF", self._toggle_overlay, fg=_FG, bg=_SURFACE
        )
        self.btn_overlay.pack(side="left", padx=(0, 6))

        self.btn_quest = self._make_btn(
            mid, "F9 퀘스트", lambda: app.hover.sync_quests_now(from_button=True), fg=_FG, bg=_SURFACE
        )
        self.btn_quest.pack(side="left", padx=(0, 6))

        self.btn_map = self._make_btn(
            mid, "] 지도 핀", lambda: app.hover.toggle_map_overlay(from_button=True), fg=_FG, bg=_SURFACE
        )
        self.btn_map.pack(side="left", padx=(0, 6))

        self.btn_growth = self._make_btn(
            mid, "[ 성장 가이드", lambda: app.hover.toggle_growth_overlay(from_button=True), fg=_FG, bg=_SURFACE
        )
        self.btn_growth.pack(side="left")

        # Right: dashboard + advanced legacy window
        right = tk.Frame(top, bg=_BG)
        right.pack(side="right")

        self.btn_web = self._make_btn(
            right, "대시보드 열기", self._open_dashboard, fg=_BLUE, bg=_BLUE_BG
        )
        self.btn_web.pack(side="left", padx=(0, 6))

        self.btn_adv = self._make_btn(
            right, "⚙ 고급", self._toggle_advanced, fg=_MUTED, bg=_SURFACE
        )
        self.btn_adv.pack(side="left")

        # Bottom subtle 1-line status strip
        self.status_var = tk.StringVar(
            value="준비됨 · F6 오버레이 · F9 퀘스트 · ] 지도 핀 · [ 능력·직업 스캔 & 숙련 순위"
        )
        bar_line = tk.Frame(self.win, bg=_BORDER, height=1)
        bar_line.pack(fill="x")
        tk.Label(
            self.win,
            textvariable=self.status_var,
            bg=_BG,
            fg=_MUTED,
            anchor="w",
            font=("맑은 고딕", 8),
            padx=12,
            pady=3,
        ).pack(fill="x")

        self.win.bind("<Escape>", lambda _: app.hover.stop("Esc로 인식을 중지했습니다."))
        self.win.bind("<Unmap>", self._on_unmap)

        if sys.platform == "win32":
            self.win.update_idletasks()
            try:
                user = _window_api()
                root_hwnd = user.GetAncestor(self.win.winfo_id(), 2)
                if root_hwnd:
                    exclude_from_capture(user, root_hwnd)
            except Exception:
                pass

        self.refresh()

    def _make_btn(self, parent, text: str, command, *, fg: str, bg: str) -> tk.Button:
        btn = tk.Button(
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
            font=("맑은 고딕", 9, "bold"),
            padx=10,
            pady=3,
            cursor="hand2",
        )
        return btn

    def _toggle_overlay(self) -> None:
        h = self.app.hover
        if h.session or h.full_session:
            h.stop("오버레이 일시 중지 · F6 또는 버튼으로 재시작")
        else:
            h.mode.set(True)
            h.start()
            if h.full_slot_toggle["state"] != "disabled":
                h.full_slot_var.set(True)
                h.start_full_slot()
        self.refresh()

    def _open_dashboard(self) -> None:
        if self.app.companion and self.app.companion.url:
            self.app.companion.open_browser()
            self.set_status(f"웹 대시보드 열기 ({self.app.companion.url})")
        else:
            self.set_status("내장 웹 대시보드가 실행 중이 아닙니다.")

    def _toggle_advanced(self) -> None:
        if self.app.root.winfo_viewable():
            self.app.hide_advanced_window()
        else:
            self.app.show_advanced_window()
        self.refresh()

    def _on_unmap(self, event) -> None:
        if event.widget is self.win and not self.app.is_host_active():
            self.app.hover.stop("미니 바가 최소화되어 인식을 중지했습니다.")

    def _on_close(self) -> None:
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
        if overlay_on:
            self.btn_overlay.configure(
                text="F6 오버레이 ON", bg=_GREEN_BG, fg=_GREEN, highlightbackground=_GREEN
            )
            self.dot.configure(fg=_GREEN)
        else:
            self.btn_overlay.configure(
                text="F6 오버레이 OFF", bg=_SURFACE, fg=_FG, highlightbackground=_BORDER
            )
            self.dot.configure(fg=_AMBER)

        adv_open = bool(self.app.root.winfo_exists() and self.app.root.winfo_viewable())
        self.btn_adv.configure(
            text="⚙ 고급 닫기" if adv_open else "⚙ 고급",
            fg=_FG if adv_open else _MUTED,
        )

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

    def show(self) -> None:
        if self.win.winfo_exists():
            self.win.deiconify()
            self.win.lift()
            self.refresh()

    def destroy(self) -> None:
        if self.win.winfo_exists():
            self.win.destroy()
