"""Compact translucent bottom-right Hotkey Cheat-Sheet HUD (v1.0.3).

Game-UX & EAC-safe guarantees:
  - 100% click-through (WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW)
    with smooth whole-window alpha translucency (LWA_ALPHA 0x02, default 58%, configurable 20%~95%).
  - Completely invisible to screen capture / BitBlt / OCR via WDA_EXCLUDEFROMCAPTURE (0x11).
  - Anchored unobtrusively at the bottom-right corner of the active HUNGER window (above the game's
    bottom 52px footer bar) and automatically hidden the instant HUNGER loses foreground or the user
    toggles the Hotkey HUD OFF (0% rendering when hidden).
  - Dynamically reflects the live Radial Wheel trigger key (including Mouse Back / Mouse Forward)
    and live item-overlay ON/OFF state.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import sys
import time
import tkinter as tk
from typing import Callable

from core.hud_context import HUD_CONTEXT_HEADERS
from core.overlay_engine import enforce_clickthrough_hwnd
from hover_border import _window_api, exclude_from_capture
from core.win32_window import get_active_window_bounds, is_os_cursor_visible

HOTKEY_HUD_ENABLED_KEY = "overlay.hotkey_hud.v1"
HOTKEY_HUD_ALPHA_KEY = "overlay.hotkey_hud_alpha.v1"
HOTKEY_HUD_AUTO_COLLAPSE_KEY = "overlay.hotkey_hud_auto_collapse_sec.v1"
HOTKEY_HUD_CORNER_KEY = "overlay.hotkey_hud_corner.v1"
DEFAULT_HOTKEY_HUD_ENABLED = True
DEFAULT_HOTKEY_HUD_ALPHA_PCT = 58
DEFAULT_HOTKEY_HUD_AUTO_COLLAPSE_SEC = 7
DEFAULT_HOTKEY_HUD_CORNER = "top_left"
HOTKEY_HUD_CORNERS: dict[str, str] = {
    "top_left": "좌상단 (권장 · 무기/캐릭터 창 비침범)",
    "top_right": "우상단",
    "bottom_left": "좌하단",
    "bottom_right": "우하단",
}

_BG = "#0A1216"
_BORDER = "#243A46"
_BADGE_BG = "#14232B"
_BADGE_BORDER = "#2F4C5B"
_FG = "#ECF5F7"
_MUTED = "#92ABB6"
_DIM = "#6A838E"
_GREEN = "#53F291"
_AMBER = "#FBBF24"
_CYAN = "#38BDF8"
_TEAL = "#14B8A6"
_VIOLET = "#C084FC"


@dataclass(frozen=True)
class HotkeyHudEntry:
    key: str
    label: str
    accent: str
    active: bool = False


def build_hotkey_hud_entries(
    *,
    radial_short: str,
    overlay_on: bool,
    context: str = "default",
    bookmark_short: str = "Alt+B",
    temp_bookmark_short: str = "",
    delete_bookmark_short: str = "",
    map_auto_open: bool | None = None,
) -> tuple[HotkeyHudEntry, ...]:
    """Return context-aware zero-conflict hotkey rows for the corner cheat-sheet."""
    r_clean = (radial_short or "").strip()
    has_radial = bool(r_clean and r_clean.upper() != "OFF")
    bm_clean = (bookmark_short or "").strip()
    has_bm = bool(bm_clean and bm_clean.upper() != "OFF")
    tbm_clean = (temp_bookmark_short or "").strip()
    has_tbm = bool(tbm_clean and tbm_clean.upper() != "OFF")
    del_clean = (delete_bookmark_short or "").strip()
    has_del = bool(del_clean and del_clean.upper() != "OFF")

    if context == "map":
        rows = [
            HotkeyHudEntry("]", "지도 핀 닫기", _CYAN, active=True),
        ]
        if has_tbm:
            rows.append(HotkeyHudEntry(tbm_clean, "임시 경유지(①②③)", "#FB7185", active=True))
            rows.append(HotkeyHudEntry("Alt+N", "우선 경유지 전환", "#FB7185", active=True))
        if has_bm:
            rows.append(HotkeyHudEntry(bm_clean, "커서 영구 북마크", _GREEN, active=True))
        if has_del:
            rows.append(HotkeyHudEntry(del_clean, "호버 북마크 삭제", _AMBER, active=True))
        if map_auto_open is not None:
            rows.append(
                HotkeyHudEntry(
                    "Alt+]",
                    "지도 자동 켜짐 ON" if map_auto_open else "지도 수동 모드",
                    _GREEN if map_auto_open else _MUTED,
                    active=True,
                )
            )
        rows.extend([
            HotkeyHudEntry("Esc", "오버레이 숨김", _AMBER, active=True),
            HotkeyHudEntry("F5", "퀘스트 동기화", _DIM),
        ])
        if has_radial:
            rows.append(HotkeyHudEntry(r_clean, "라디얼 휠 (꾹)", _VIOLET))
        return tuple(rows)

    if context == "growth":
        rows = [
            HotkeyHudEntry("[", "성장 스캔 닫기", _TEAL, active=True),
            HotkeyHudEntry("Esc", "오버레이 숨김", _AMBER, active=True),
            HotkeyHudEntry("F6", "아이템 오버레이", _DIM),
        ]
        if has_radial:
            rows.append(HotkeyHudEntry(r_clean, "라디얼 휠 (꾹)", _VIOLET))
        return tuple(rows)

    inv_active = context == "inventory"
    radial_is_f4 = has_radial and r_clean.upper() == "F4"
    rows = [
        HotkeyHudEntry(
            "F6",
            "아이템 표시 ON" if overlay_on else "아이템 표시 대기",
            _GREEN if overlay_on else _AMBER,
            active=inv_active,
        ),
        HotkeyHudEntry("F5", "퀘스트 동기화", _GREEN if not inv_active else _MUTED),
    ]
    if not radial_is_f4:
        rows.append(HotkeyHudEntry("F4", "창고·가방 스캔", "#F97316", active=inv_active))
    rows.extend([
        HotkeyHudEntry("[", "성장 · 경험치 · 직업", _TEAL if not inv_active else _MUTED),
        HotkeyHudEntry("]", "지도 퀘스트 핀", _CYAN if not inv_active else _MUTED),
        HotkeyHudEntry("Alt+C", "방향 HUD 내 핑만", _CYAN if not inv_active else _MUTED),
    ])
    if has_radial:
        rows.append(
            HotkeyHudEntry(
                r_clean,
                "라디얼 (창고 스캔)" if inv_active else "라디얼 휠 (꾹)",
                _VIOLET,
                active=inv_active,
            )
        )
    return tuple(rows)


def build_collapsed_whisper_text(
    *,
    radial_short: str,
    overlay_on: bool,
    context: str = "default",
    bookmark_short: str = "Alt+B",
    temp_bookmark_short: str = "",
    delete_bookmark_short: str = "",
) -> str:
    """Return a concise 1-line translucent whisper hint when the bottom-right HUD auto-collapses."""
    r_clean = (radial_short or "").strip()
    has_radial = bool(r_clean and r_clean.upper() != "OFF")
    bm_clean = (bookmark_short or "").strip()
    has_bm = bool(bm_clean and bm_clean.upper() != "OFF")
    tbm_clean = (temp_bookmark_short or "").strip()
    has_tbm = bool(tbm_clean and tbm_clean.upper() != "OFF")
    del_clean = (delete_bookmark_short or "").strip()
    has_del = bool(del_clean and del_clean.upper() != "OFF")
    if context == "map":
        parts = ["] 닫기"]
        if has_tbm:
            parts.append(f"{tbm_clean} 임시")
        if has_bm:
            parts.append(f"{bm_clean} 영구 북마크")
        if has_del:
            parts.append(f"{del_clean} 삭제")
        parts.append("Esc 숨김")
        return " · ".join(parts)
    if context == "growth":
        return "[ 성장 가이드 닫기 · Esc 숨김"
    radial_is_f4 = has_radial and r_clean.upper() == "F4"
    if not overlay_on:
        if radial_is_f4:
            return "F6 키를 눌러 오버레이 펼치기 (아이템 표시 대기 · 키 안내 유지) · F4 라디얼"
        if has_radial:
            return f"F6 키를 눌러 오버레이 펼치기 · {r_clean} 라디얼 · F4 창고"
        return "F6 키를 눌러 오버레이 펼치기 · F4 창고 스캔"
    if radial_is_f4:
        return "F4 꾹 눌러 라디얼 · F6 아이템 표시 숨김 · F5 퀘스트"
    if has_radial:
        return f"{r_clean} 꾹 눌러 라디얼 · F6 아이템 표시 숨김 · F4 창고"
    return "F6 아이템 표시 숨김 · F4 창고 스캔 · F5 퀘스트"


def clamp_hud_auto_collapse_sec(raw) -> int:
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_HOTKEY_HUD_AUTO_COLLAPSE_SEC
    return max(0, min(30, val))


def normalize_hud_corner(raw: str | None) -> str:
    key = (raw or "").strip().lower()
    return key if key in HOTKEY_HUD_CORNERS else DEFAULT_HOTKEY_HUD_CORNER


def compute_corner_geometry(
    game_bounds: tuple[int, int, int, int],
    card_w: int,
    card_h: int,
    *,
    corner: str | None = None,
    margin_x: int = 18,
    margin_y: int = 14,
    margin_right: int | None = None,
    margin_bottom: int | None = None,
) -> tuple[int, int]:
    """Compute anchor coordinates inside the game window for any corner (default: top_left).

    Backward compatible: callers that pass legacy `margin_right`/`margin_bottom` or omit `corner`
    when testing bottom-right geometry continue to get exact deterministic coordinates.
    """
    gx, gy, gw, gh = game_bounds
    if corner is None:
        # Preserve exact legacy bottom-right math when explicit bottom_right margins are passed,
        # otherwise use the active default corner (top_left).
        eff_corner = "bottom_right" if (margin_right is not None or margin_bottom is not None) else DEFAULT_HOTKEY_HUD_CORNER
    else:
        eff_corner = normalize_hud_corner(corner)

    mr = 18 if margin_right is None else int(margin_right)
    mb = 62 if margin_bottom is None else int(margin_bottom)

    if eff_corner == "top_left":
        x = gx + max(8, int(margin_x))
        y = gy + max(8, int(margin_y))
    elif eff_corner == "top_right":
        x = max(gx + 8, gx + gw - card_w - mr)
        y = gy + max(8, int(margin_y))
    elif eff_corner == "bottom_left":
        x = gx + max(8, int(margin_x))
        y = max(gy + 8, gy + gh - card_h - mb)
    else:  # bottom_right
        x = max(gx + 8, gx + gw - card_w - mr)
        y = max(gy + 8, gy + gh - card_h - mb)
    return int(x), int(y)


def clamp_hud_alpha_pct(raw) -> int:
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_HOTKEY_HUD_ALPHA_PCT
    return max(20, min(95, val))


class HotkeyHudWindow:
    """Click-through, capture-excluded, smoothly translucent bottom-right hotkey legend."""

    def __init__(self, root: tk.Misc):
        self.root = root
        self.win = tk.Toplevel(root, bg=_BG, takefocus=False)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.geometry("1x1")
        self.canvas = tk.Canvas(self.win, bg=_BG, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)
        self._visible = False
        self._alpha_pct = DEFAULT_HOTKEY_HUD_ALPHA_PCT
        self._last_alpha_byte: int = -1
        self._last_sig: tuple | None = None
        self._last_geom: tuple[int, int, int, int] | None = None
        self._styles_verified = False
        if sys.platform == "win32":
            self.api = _window_api()
            self.win.update_idletasks()
        else:
            self.api = None

    @property
    def visible(self) -> bool:
        return self._visible

    @property
    def alpha_pct(self) -> int:
        return self._alpha_pct

    def show(
        self,
        game_bounds: tuple[int, int, int, int],
        entries: tuple[HotkeyHudEntry, ...],
        *,
        overlay_on: bool = False,
        alpha_pct: int = DEFAULT_HOTKEY_HUD_ALPHA_PCT,
        context: str = "default",
        collapsed: bool = False,
        whisper_text: str = "",
        corner: str = DEFAULT_HOTKEY_HUD_CORNER,
    ) -> None:
        pct = clamp_hud_alpha_pct(alpha_pct)
        self._alpha_pct = pct
        eff_corner = normalize_hud_corner(corner)
        if collapsed and whisper_text:
            card_w = max(216, min(370, 32 + len(whisper_text) * 8))
            card_h = 24
        else:
            card_w = 216
            row_h = 20
            header_h = 24
            pad_y = 8
            card_h = header_h + len(entries) * row_h + pad_y
        px, py = compute_corner_geometry(game_bounds, card_w, card_h, corner=eff_corner)

        sig = (entries, bool(overlay_on), context, bool(collapsed), whisper_text if collapsed else "", eff_corner)
        need_draw = (not self._visible) or (sig != self._last_sig)
        geom = (px, py, card_w, card_h)
        eff_pct = max(18, int(round(pct * 0.80))) if (collapsed and whisper_text) else pct
        alpha_byte = max(36, min(245, int(round(eff_pct * 2.55))))

        # Zero-syscall fast path when already visible with identical content, geometry, and alpha
        if (
            self._visible
            and not need_draw
            and geom == self._last_geom
            and alpha_byte == self._last_alpha_byte
        ):
            return

        if need_draw:
            if collapsed and whisper_text:
                self._render_collapsed(card_w, card_h, whisper_text, overlay_on=overlay_on)
            else:
                self._render(card_w, card_h, entries, overlay_on=overlay_on, context=context)
            self._last_sig = sig

        if sys.platform != "win32":
            self._visible = True
            self._last_geom = geom
            self._last_alpha_byte = alpha_byte
            return

        user = self.api
        hwnd = user.GetAncestor(self.win.winfo_id(), 2)
        if not hwnd:
            self.hide()
            return
        if not self._styles_verified:
            if not enforce_clickthrough_hwnd(hwnd):
                self.hide()
                raise RuntimeError("클릭 통과 스타일을 적용할 수 없어 단축키 안내 HUD를 숨겼습니다.")
            self._styles_verified = True
        if alpha_byte != self._last_alpha_byte:
            ctypes.windll.user32.SetLayeredWindowAttributes(hwnd, 0, alpha_byte, 0x02)  # LWA_ALPHA
            self._last_alpha_byte = alpha_byte
        if (not self._visible) or (geom != self._last_geom):
            flags = 0x10 | (0x40 if not self._visible else 0)
            user.SetWindowPos(hwnd, -1, px, py, card_w, card_h, flags)
            self._last_geom = geom
        self._visible = True

    def _render_collapsed(self, w: int, h: int, text: str, *, overlay_on: bool) -> None:
        c = self.canvas
        c.delete("all")
        c.configure(width=w, height=h)
        accent = _GREEN if overlay_on else _AMBER
        c.create_rectangle(0, 0, w - 1, h - 1, fill=_BG, outline=_BORDER, width=1)
        c.create_rectangle(1, 1, 4, h - 2, fill=accent, outline="")
        c.create_text(
            12, h // 2, text=text, anchor="w",
            fill=_FG if overlay_on else _MUTED,
            font=("맑은 고딕", -10, "bold"),
        )

    def _render(
        self,
        w: int,
        h: int,
        entries: tuple[HotkeyHudEntry, ...],
        *,
        overlay_on: bool,
        context: str = "default",
    ) -> None:
        c = self.canvas
        c.delete("all")
        c.configure(width=w, height=h)

        # Dark glass frame + subtle top accent hairline
        c.create_rectangle(0, 0, w - 1, h - 1, fill=_BG, outline=_BORDER, width=1)
        c.create_rectangle(1, 1, w - 2, 3, fill=_GREEN if overlay_on else _AMBER, outline="")

        # Context-aware compact header
        hdr = HUD_CONTEXT_HEADERS.get(context, HUD_CONTEXT_HEADERS["default"])
        c.create_text(10, 14, text=hdr, anchor="w", fill=_CYAN if context != "default" else _MUTED, font=("맑은 고딕", -10, "bold"))
        st_txt = "● ON" if overlay_on else "● 대기"
        c.create_text(
            w - 10, 14, text=st_txt, anchor="e",
            fill=_GREEN if overlay_on else _AMBER, font=("맑은 고딕", -10, "bold"),
        )
        c.create_line(8, 24, w - 8, 24, fill="#192A33")

        # Aligned keycap badge + concise action label (highlighted when contextually active)
        y = 28
        for ent in entries:
            key_w = max(34, min(74, 14 + len(ent.key) * 8))
            c.create_rectangle(
                9, y + 1, 9 + key_w, y + 17,
                fill="#1A313D" if ent.active else _BADGE_BG,
                outline=ent.accent if ent.active else _BADGE_BORDER,
                width=1,
            )
            c.create_text(
                9 + key_w // 2, y + 9, text=ent.key,
                fill=ent.accent, font=("맑은 고딕", -10, "bold"),
            )
            c.create_text(
                15 + key_w, y + 9, text=ent.label, anchor="w",
                fill="#FFFFFF" if ent.active else _FG,
                font=("맑은 고딕", -10, "bold" if ent.active else "normal"),
            )
            y += 20

    def hide(self) -> None:
        self._visible = False
        self._last_geom = None
        try:
            self.win.withdraw()
        except tk.TclError:
            pass

    def destroy(self) -> None:
        self.hide()
        try:
            self.win.destroy()
        except tk.TclError:
            pass


class HotkeyHudController:
    """Lightweight foreground-only lifecycle manager for the bottom-right Hotkey Cheat-Sheet HUD."""

    def __init__(
        self,
        root: tk.Misc,
        *,
        enabled: bool = DEFAULT_HOTKEY_HUD_ENABLED,
        alpha_pct: int = DEFAULT_HOTKEY_HUD_ALPHA_PCT,
        auto_collapse_sec: int = DEFAULT_HOTKEY_HUD_AUTO_COLLAPSE_SEC,
        corner: str = DEFAULT_HOTKEY_HUD_CORNER,
        radial_short_provider: Callable[[], str],
        overlay_on_provider: Callable[[], bool],
        target_provider: Callable[[], object] | None = None,
        window_provider: Callable[[object], tuple[int, tuple[int, int, int, int]] | None] | None = None,
        context_provider: Callable[[], str] | None = None,
        bookmark_short_provider: Callable[[], str] | None = None,
        temp_bookmark_short_provider: Callable[[], str] | None = None,
        delete_bookmark_short_provider: Callable[[], str] | None = None,
        map_auto_open_provider: Callable[[], bool | None] | None = None,
        now_provider: Callable[[], float] | None = None,
    ):
        self.root = root
        self._enabled = bool(enabled)
        self._alpha_pct = clamp_hud_alpha_pct(alpha_pct)
        self._auto_collapse_sec = clamp_hud_auto_collapse_sec(auto_collapse_sec)
        self._corner = normalize_hud_corner(corner)
        self._radial_short_provider = radial_short_provider
        self._overlay_on_provider = overlay_on_provider
        self._target_provider = target_provider or (lambda: None)
        self._window_provider = window_provider or get_active_window_bounds
        self._context_provider = context_provider or (lambda: "default")
        self._bookmark_short_provider = bookmark_short_provider or (lambda: "Alt+B")
        self._temp_bookmark_short_provider = temp_bookmark_short_provider or (lambda: "")
        self._delete_bookmark_short_provider = delete_bookmark_short_provider or (lambda: "")
        self._map_auto_open_provider = map_auto_open_provider or (lambda: None)
        self._now_provider = now_provider or time.monotonic
        self.window = HotkeyHudWindow(root)
        self._poll_job: str | None = None
        self._destroyed = False
        self._expanded_since: float = 0.0
        self._last_state_sig: tuple | None = None
        self._collapsed: bool = False
        self._master_hidden: bool = False
        if self._enabled:
            self._schedule(450)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def alpha_pct(self) -> int:
        return self._alpha_pct

    @property
    def auto_collapse_sec(self) -> int:
        return self._auto_collapse_sec

    @property
    def corner(self) -> str:
        return self._corner

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    @property
    def visible(self) -> bool:
        return self.window.visible

    def expand_temporarily(self) -> None:
        """Reset auto-collapse timer so the full hotkey card is shown cleanly again."""
        self._expanded_since = float(self._now_provider())
        self._collapsed = False

    def configure(
        self,
        *,
        enabled: bool | None = None,
        alpha_pct: int | None = None,
        auto_collapse_sec: int | None = None,
        corner: str | None = None,
    ) -> None:
        if self._destroyed:
            return
        if enabled is not None:
            self._enabled = bool(enabled)
        if alpha_pct is not None:
            self._alpha_pct = clamp_hud_alpha_pct(alpha_pct)
        if auto_collapse_sec is not None:
            self._auto_collapse_sec = clamp_hud_auto_collapse_sec(auto_collapse_sec)
        if corner is not None:
            self._corner = normalize_hud_corner(corner)
        if not self._enabled:
            self._cancel_poll()
            self._last_state_sig = None
            self._collapsed = False
            self.window.hide()
            return
        self.expand_temporarily()
        self.refresh_now()
        self._schedule(450)

    def set_master_hidden(self, hidden: bool) -> None:
        """Enforce complete `F6` master hide (`AGENTS.md` Rule 2) without overwriting user HUD preference."""
        new_val = bool(hidden)
        if self._master_hidden == new_val:
            if new_val:
                self.window.hide()
            return
        self._master_hidden = new_val
        if new_val:
            self._last_state_sig = None
            self._collapsed = False
            self.window.hide()
        elif self._enabled and not self._destroyed:
            self.expand_temporarily()
            self.refresh_now()
            self._schedule(450)

    def refresh_now(self) -> bool:
        if self._destroyed or not self._enabled or self._master_hidden:
            self._last_state_sig = None
            self._collapsed = False
            self.window.hide()
            return False
        win_info = self._window_provider(self._target_provider())
        if win_info is None:
            self._last_state_sig = None
            self._collapsed = False
            self.window.hide()
            return False
        _hwnd, bounds = win_info
        if bounds[2] < 360 or bounds[3] < 240:
            self._last_state_sig = None
            self._collapsed = False
            self.window.hide()
            return False
        overlay_on = bool(self._overlay_on_provider())
        ctx = self._context_provider() or "default"
        r_short = self._radial_short_provider()
        bm_short = self._bookmark_short_provider()
        tbm_short = self._temp_bookmark_short_provider()
        del_short = self._delete_bookmark_short_provider()
        map_auto = self._map_auto_open_provider()
        state_sig = (overlay_on, ctx, r_short, bm_short, tbm_short, del_short, map_auto)
        now = float(self._now_provider())
        if self._last_state_sig != state_sig:
            self._last_state_sig = state_sig
            self._expanded_since = now
            self._collapsed = False
        elif self._auto_collapse_sec > 0 and (now - self._expanded_since) >= float(self._auto_collapse_sec):
            self._collapsed = True
        else:
            self._collapsed = False

        # In live 1st-person 3D freelook (OS cursor hidden, default field context), completely hide the
        # Tkinter LWA_ALPHA + WDA_EXCLUDEFROMCAPTURE window 8s after collapsing so Windows 11 DWM can
        # promote the borderless game back into Hardware Composed: Independent Flip (240Hz VRR / 0ms DWM).
        # The moment any menu opens (cursor visible) or context/state changes, it reappears immediately.
        if (
            self._collapsed
            and self._window_provider is get_active_window_bounds
            and ctx == "default"
            and self._auto_collapse_sec > 0
            and (now - self._expanded_since) >= float(self._auto_collapse_sec + 8)
            and not is_os_cursor_visible(bounds)
        ):
            self.window.hide()
            return False

        entries = build_hotkey_hud_entries(
            radial_short=r_short,
            overlay_on=overlay_on,
            context=ctx,
            bookmark_short=bm_short,
            temp_bookmark_short=tbm_short,
            delete_bookmark_short=del_short,
            map_auto_open=map_auto,
        )
        whisper = build_collapsed_whisper_text(
            radial_short=r_short,
            overlay_on=overlay_on,
            context=ctx,
            bookmark_short=bm_short,
            temp_bookmark_short=tbm_short,
            delete_bookmark_short=del_short,
        )
        self.window.show(
            bounds,
            entries,
            overlay_on=overlay_on,
            alpha_pct=self._alpha_pct,
            context=ctx,
            collapsed=self._collapsed,
            whisper_text=whisper,
            corner=self._corner,
        )
        return True

    def _schedule(self, delay_ms: int) -> None:
        self._cancel_poll()
        if self._destroyed or not self._enabled:
            return
        self._poll_job = self.root.after(delay_ms, self._tick)

    def _cancel_poll(self) -> None:
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None

    def _tick(self) -> None:
        self._poll_job = None
        if self._destroyed or not self._enabled:
            return
        shown = False
        try:
            shown = self.refresh_now()
        except Exception:
            self.window.hide()
        next_ms = 900 if (not shown or self._collapsed) else 450
        self._schedule(next_ms)

    def hide(self) -> None:
        self.window.hide()

    def destroy(self) -> None:
        self._destroyed = True
        self._enabled = False
        self._cancel_poll()
        self.window.destroy()
