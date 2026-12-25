"""On-demand '[' hotkey character growth scanner & Mastery Skull / Sub-Skill priority overlay (v1.0.0).

Workflow (strictly non-combat, EAC-safe, click-through, 0% CPU when hidden):
  1. Player presses '[' on Attributes ('능력') or Professions ('직업'):
     - One-shot in-memory capture + WinRT OCR reads level/character/professions and saves to active profile.
     - Displays a sleek dark-glass summary card with scan confirmation + next Mastery priority.
  2. Player presses '[' on Mastery Overview (Skull / '해골') screen:
     - Locates exact pixel boxes of 기교 / 신체 / 생존 / 근접 전투 / 총기술 via WinRT OCR.
     - Draws numbered priority rank badges (①, ②, ③) right next to each non-combat category around the skull
       and '전투 제외' next to combat branches (AGENTS.md Rule #2).
     - Displays a crisp dark-glass Roadmap Card on the open left canvas showing EVERY category's numbered
       sub-skill upgrade order (adapting gracefully to already-invested / off-build points).
     - Moving the mouse over any category on the skull highlights that category's sub-skill order live
       using lightweight GetCursorPos() polling only (zero re-capture / zero OCR).
  3. Player presses '[' inside a Mastery branch sub-tree ('기교'/'신체'/'생존'):
     - Draws numbered priority badges next to uniquely OCR-located nodes and shows the branch's
       complete numbered sub-skill upgrade order in the corner card.
  4. Pressing '[', Esc, F6, losing game focus, or switching profiles immediately hides the overlay.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import queue
import sys
import threading
import time
import tkinter as tk
from typing import Callable

from core.app_log import get_logger
from core.mastery_roadmap import FullMasteryRoadmap, build_full_mastery_roadmap
from growth import BranchPriorityPlan, GrowthScanResult, SkillPriorityItem, scan_growth_screen_bgr
from hover_border import _MASK, _window_api, exclude_from_capture
from quest_auto_sync import capture_window_region_bgr_fast
from core.win32_window import find_visible_game_window, get_active_window_bounds
from vision_v2 import HAS_OPENCV

_LOG = get_logger("growth_scan_overlay")

_CARD_BG = "#0C151B"
_CARD_SURFACE = "#13222B"
_CARD_BORDER = "#29414E"
_TEXT_FG = "#EFF7F8"
_MUTED_FG = "#90A8B3"
_DIM_FG = "#687E88"
_OK_GREEN = "#53F291"
_WARN_AMBER = "#FBBF24"
_CIRCLED = ("①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨")

MASTERY_OVERLAY_ALPHA_KEY = "overlay.mastery_alpha.v1"
DEFAULT_MASTERY_OVERLAY_ALPHA_PCT = 74
_MASK_COLORREF = 0x00FF00FF  # #FF00FF in Win32 COLORREF (0x00BBGGRR)
_LWA_COLORKEY_AND_ALPHA = 0x01 | 0x02


def clamp_mastery_alpha_pct(raw: object) -> int:
    try:
        v = int(float(str(raw).strip()))
    except (ValueError, TypeError):
        return DEFAULT_MASTERY_OVERLAY_ALPHA_PCT
    return max(35, min(95, v))


def _circle_num(n: int | None) -> str:
    if n is None or n < 1:
        return "✔"
    return _CIRCLED[n - 1] if n <= len(_CIRCLED) else f"#{n}"


def _get_cursor_pos() -> tuple[int, int] | None:
    if sys.platform != "win32":
        return None
    pt = wintypes.POINT()
    if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return None


def _get_foreground_hwnd() -> int:
    if sys.platform != "win32":
        return 0
    return int(ctypes.windll.user32.GetForegroundWindow() or 0)


def _is_lbutton_down() -> bool:
    if sys.platform != "win32":
        return False
    return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)


def classify_mastery_click_action(
    screen_kind: str,
    local_xy: tuple[int, int],
    win_wh: tuple[int, int],
    branch_hit_rects: list[tuple[str, int, int, int, int]] | tuple[tuple[str, int, int, int, int], ...] = (),
) -> tuple[str, int] | None:
    """Classify a left-click inside the active HUNGER window while Growth overlay is open.

    Returns ``(action_name, delay_ms)`` if the click should trigger an automatic debounced rescan,
    or ``None`` if the click is outside interactive menu regions.
    """
    lx, ly = int(local_xy[0]), int(local_xy[1])
    bw, bh = int(win_wh[0]), int(win_wh[1])
    if bw < 320 or bh < 240 or not (0 <= lx < bw and 0 <= ly < bh):
        return None

    # Top navigation bar (소지품 / 능력 / 숙련 / 경험치 / 직업 / 일지 / 도감 / 외형)
    if ly <= int(bh * 0.095) and int(bw * 0.20) <= lx <= int(bw * 0.80):
        return ("top_tab", 380)

    if screen_kind == "mastery_overview":
        # Clicking any branch label/badge or the interactive skull/ribcage/spine/weapon anatomy
        pad = max(24, int(bw * 0.018))
        for _br, x0, y0, x1, y1 in branch_hit_rects:
            if (x0 - pad) <= lx <= (x1 + pad) and (y0 - pad) <= ly <= (y1 + pad):
                return ("enter_branch", 380)
        if int(bw * 0.14) <= lx <= int(bw * 0.72) and int(bh * 0.15) <= ly <= int(bh * 0.88):
            return ("enter_branch", 380)
        return None

    if screen_kind in ("mastery_branch", "mastery_combat_excluded"):
        # Bottom-left '뒤로' (Back) button -> return to Skull Overview
        if lx <= int(bw * 0.17) and ly >= int(bh * 0.87):
            return ("back_to_overview", 380)
        # Clicking any Mastery skill tile OR right-panel '강화'/'초기화' buttons
        if int(bw * 0.14) <= lx <= int(bw * 0.96) and int(bh * 0.14) <= ly <= int(bh * 0.88):
            return ("branch_interact", 340)
        return None

    return None


def _short(text: str, limit: int = 44) -> str:
    s = " ".join((text or "").split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


class GrowthScanOverlayWindow:
    """Click-through Win32/Tk overlay showing Mastery Skull category ranks & sub-skill upgrade order."""

    def __init__(self, root: tk.Misc):
        self.root = root
        self.win = tk.Toplevel(root, bg=_MASK, takefocus=False)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.geometry("1x1")
        self.canvas = tk.Canvas(self.win, bg=_MASK, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)
        self._visible = False
        self._result: GrowthScanResult | None = None
        self._roadmap: FullMasteryRoadmap | None = None
        self._bounds: tuple[int, int, int, int] = (0, 0, 1920, 1080)
        self._hover_branch: str | None = None
        self._branch_hit_rects: list[tuple[str, int, int, int, int]] = []
        self._alpha_pct: int = DEFAULT_MASTERY_OVERLAY_ALPHA_PCT
        if sys.platform == "win32":
            self.api = _window_api()
            self.win.attributes("-transparentcolor", _MASK)
            self.win.update_idletasks()
        else:
            self.api = None

    @property
    def alpha_pct(self) -> int:
        return self._alpha_pct

    def set_alpha_pct(self, alpha_pct: object) -> int:
        self._alpha_pct = clamp_mastery_alpha_pct(alpha_pct)
        if self._visible and sys.platform == "win32" and self.api is not None:
            try:
                hwnd = self.api.GetAncestor(self.win.winfo_id(), 2)
                if hwnd and hasattr(self.api, "SetLayeredWindowAttributes"):
                    alpha_u8 = max(89, min(245, int(round(self._alpha_pct * 2.55))))
                    self.api.SetLayeredWindowAttributes(hwnd, _MASK_COLORREF, alpha_u8, _LWA_COLORKEY_AND_ALPHA)
            except Exception:
                pass
        return self._alpha_pct

    @property
    def visible(self) -> bool:
        return self._visible

    def show(
        self,
        result: GrowthScanResult,
        bounds: tuple[int, int, int, int],
        *,
        roadmap: FullMasteryRoadmap | None = None,
    ) -> None:
        self._result = result
        self._roadmap = roadmap
        self._bounds = bounds
        self._hover_branch = None
        if sys.platform != "win32":
            self._visible = True
            return
        bx, by, bw, bh = bounds
        if bw < 240 or bh < 180:
            self.hide()
            return
        self._render()
        user = self.api
        hwnd = user.GetAncestor(self.win.winfo_id(), 2)
        if not hwnd:
            self.hide()
            return
        required = 0x08000000 | 0x80000 | 0x80 | 0x20
        user.SetWindowLongW(hwnd, -20, user.GetWindowLongW(hwnd, -20) | required)
        if user.GetWindowLongW(hwnd, -20) & required != required:
            self.hide()
            raise RuntimeError("클릭 통과 스타일을 적용할 수 없어 성장 가이드 오버레이를 숨겼습니다.")
        exclude_from_capture(user, hwnd)
        if hasattr(user, "SetLayeredWindowAttributes"):
            alpha_u8 = max(89, min(245, int(round(self._alpha_pct * 2.55))))
            user.SetLayeredWindowAttributes(hwnd, _MASK_COLORREF, alpha_u8, _LWA_COLORKEY_AND_ALPHA)
        user.SetWindowPos(hwnd, -1, bx, by, bw, bh, 0x10 | 0x40)
        self._visible = True

    def update_hover_cursor(self, cursor_xy: tuple[int, int] | None) -> None:
        if not self._visible or self._result is None or cursor_xy is None:
            return
        if self._result.screen_kind != "mastery_overview":
            return
        cx, cy = cursor_xy
        bx, by, _bw, _bh = self._bounds
        lx, ly = cx - bx, cy - by
        hit: str | None = None
        for br, rx0, ry0, rx1, ry1 in self._branch_hit_rects:
            if rx0 <= lx <= rx1 and ry0 <= ly <= ry1:
                hit = br
                break
        if hit != self._hover_branch:
            self._hover_branch = hit
            self._render()

    def _render(self) -> None:
        res = self._result
        if res is None:
            return
        bx, by, bw, bh = self._bounds
        c = self.canvas
        c.delete("all")
        c.configure(width=bw, height=bh)
        self._branch_hit_rects = []

        accent = res.plan.color_hex or "#14B8A6"
        if res.screen_kind == "mastery_overview":
            self._draw_overview_top_directive_banner(res, bw, bh, accent)
            self._draw_skull_badges(res, bw, bh, accent)
            self._draw_overview_roadmap_card(res, bw, bh, accent)
        elif res.screen_kind == "mastery_branch":
            self._draw_branch_switch_banner(res, bw, bh, accent)
            self._draw_branch_node_badges(res, bw, bh, accent)
            self._draw_branch_card(res, bw, bh, accent)
        else:
            self._draw_scan_summary_card(res, bw, bh, accent)

    def _format_category_rank_strip(self, res: GrowthScanResult) -> str:
        ranked = [b for b in res.plan.branches if not b.excluded_combat and b.rank is not None]
        ranked.sort(key=lambda b: int(b.rank or 99))
        parts: list[str] = []
        for bp in ranked[:3]:
            sym = _circle_num(bp.rank)
            if bp.top_skill is not None:
                parts.append(f"{sym}{bp.name_ko}({bp.top_skill.name_ko})")
            else:
                parts.append(f"{sym}{bp.name_ko}(완료)")
        return " → ".join(parts)

    def _draw_overview_top_directive_banner(self, res: GrowthScanResult, bw: int, bh: int, accent: str) -> None:
        """Prominent top-center directive banner on Skull Overview showing exact #1 category & skill to pick."""
        plan = res.plan
        top_bp = next((b for b in plan.branches if not b.excluded_combat and b.rank == 1), None)
        if top_bp is None:
            return
        strip_s = self._format_category_rank_strip(res)
        if top_bp.top_skill is not None:
            ts = top_bp.top_skill
            act_s = f"보유 {plan.remaining_points}pt 지금 투자!" if plan.remaining_points > 0 else "다음 포인트 1순위"
            msg = f"▶ 지금 찍을 1순위: [{top_bp.name_ko}] {ts.name_ko} {ts.current_rank}→{ts.target_rank} ({act_s})"
            if strip_s:
                msg = f"{msg}  |  {strip_s}"
            banner_col = _OK_GREEN if plan.remaining_points > 0 else accent
        else:
            msg = f"✔ [{plan.build_name}] 비전투 숙련 목표 달성 완료" + (f"  |  {strip_s}" if strip_s else "")
            banner_col = accent

        c = self.canvas
        fill_col = "#0D241C" if plan.remaining_points > 0 else "#0D2027"
        txt = _short(msg, 94)
        tid = c.create_text(
            bw // 2, 86, text=txt, anchor="center",
            fill=_TEXT_FG,
            font=("맑은 고딕", -13, "bold"),
        )
        tb = c.bbox(tid) or (bw // 2 - 260, 72, bw // 2 + 260, 100)
        pad_x = 18
        rx0 = max(16, tb[0] - pad_x)
        rx1 = min(bw - 16, tb[2] + pad_x)
        ry0, ry1 = 70, 102
        rect = c.create_rectangle(rx0, ry0, rx1, ry1, fill=fill_col, outline=banner_col, width=2)
        stripe = c.create_rectangle(rx0, ry0, rx0 + 5, ry1, fill=banner_col, outline="")
        c.tag_raise(stripe, rect)
        c.tag_raise(tid, rect)

    def _draw_skull_badges(self, res: GrowthScanResult, bw: int, bh: int, accent: str) -> None:
        c = self.canvas
        plan_by_br = {b.branch: b for b in res.plan.branches}
        for br, (x, y, w, h) in res.branch_boxes.items():
            bp = plan_by_br.get(br)
            if bp is None:
                continue
            cy = y + h // 2
            if bp.excluded_combat:
                # Place compact dim '전투 제외' pill without overlapping the skeleton/weapon
                pill_w, pill_h = 74, 24
                px = (x - pill_w - 10) if br == "arms" and x > pill_w + 20 else (x + w + 10)
                px = max(8, min(bw - pill_w - 8, px))
                py = max(8, min(bh - pill_h - 8, cy - pill_h // 2))
                c.create_rectangle(px, py, px + pill_w, py + pill_h, fill="#0F171D", outline="#32434E", width=1)
                c.create_text(
                    px + pill_w // 2, py + pill_h // 2,
                    text="전투 제외", fill=_DIM_FG, font=("맑은 고딕", -11, "bold"),
                )
                continue

            is_top = bp.rank == 1
            is_hovered = self._hover_branch == br
            border_col = accent if (is_top or is_hovered) else "#4B6978"
            border_w = 2 if (is_top or is_hovered) else 1
            fill_col = "#12262D" if (is_top or is_hovered) else _CARD_BG
            num_bg = accent if is_top else ("#254452" if bp.rank == 2 else "#1C2E38")
            num_fg = "#071316" if is_top else _TEXT_FG

            # Measure badge text: e.g. '1순위 · 안목 0→5'
            if bp.top_skill is not None:
                ts = bp.top_skill
                detail = f"{bp.rank}순위 · {ts.name_ko} {ts.current_rank}→{ts.target_rank}"
            else:
                detail = f"{bp.rank}순위 · 목표 달성"

            px = min(bw - 240, x + w + 12)
            pill_h = 30
            py = max(12, min(bh - pill_h - 12, cy - pill_h // 2))
            tid = c.create_text(
                px + 36, py + pill_h // 2, text=detail, anchor="w",
                fill=_TEXT_FG if (is_top or is_hovered) else "#D4E4EA",
                font=("맑은 고딕", -13 if is_top else -12, "bold"),
            )
            tb = c.bbox(tid) or (px + 36, py, px + 180, py + pill_h)
            pill_w = max(128, (tb[2] - px) + 14)
            if px + pill_w > bw - 10:
                px = max(10, bw - pill_w - 10)
                c.coords(tid, px + 36, py + pill_h // 2)

            rect = c.create_rectangle(px, py, px + pill_w, py + pill_h, fill=fill_col, outline=border_col, width=border_w)
            circle = c.create_oval(px + 5, py + 4, px + 27, py + 26, fill=num_bg, outline=border_col, width=1)
            ntxt = c.create_text(px + 16, py + 15, text=str(bp.rank or ""), fill=num_fg, font=("맑은 고딕", -13, "bold"))
            c.tag_raise(circle, rect)
            c.tag_raise(ntxt, circle)
            c.tag_raise(tid, rect)

            # Register generous hit area covering both the game label and our badge for hover focus
            self._branch_hit_rects.append((br, max(0, x - 16), max(0, y - 12), min(bw, px + pill_w + 8), min(bh, py + pill_h + 12)))

    def _draw_overview_roadmap_card(self, res: GrowthScanResult, bw: int, bh: int, accent: str) -> None:
        c = self.canvas
        plan = res.plan
        card_x = max(20, int(bw * 0.022))
        card_y = max(92, int(bh * 0.115))
        card_w = max(350, min(440, int(bw * 0.255)))
        max_y = bh - 76

        # Build rows first to size card height cleanly
        y = card_y + 14
        items_to_draw: list[tuple] = []

        # Header block
        items_to_draw.append(("header", f"{plan.build_name} · 숙련 우선순위", accent))
        y += 26
        items_to_draw.append(("sub", f"{plan.profile_tag} · {plan.point_status_label}", _OK_GREEN if plan.remaining_points > 0 else _WARN_AMBER))
        y += 19
        if getattr(plan, "budget_summary_note", ""):
            items_to_draw.append(("muted", _short(plan.budget_summary_note, 52), "#7DD3FC"))
            y += 18
        if getattr(plan, "spend_plan_note", ""):
            items_to_draw.append(("sub", _short(plan.spend_plan_note, 52), _OK_GREEN if plan.remaining_points > 0 else _WARN_AMBER))
            y += 19
        items_to_draw.append(("muted", _short(plan.profession_synergy_note, 48), _MUTED_FG))
        y += 18
        if plan.off_build_note:
            items_to_draw.append(("muted", _short(plan.off_build_note, 48), _WARN_AMBER))
            y += 18
        if self._roadmap is not None:
            rm = self._roadmap
            if rm.active_stage is not None:
                st = rm.active_stage
                nxt_br = ""
                bg = rm.branch_guides.get(st.branch)
                if bg and bg.next_branch_ko:
                    nxt_br = f" → 다음 [{bg.next_branch_ko}]"
                items_to_draw.append(
                    (
                        "sub",
                        _short(f"▶ Stage {st.stage_num} [{st.branch_ko}] {st.skill_name_ko} {st.current_rank}→{st.target_rank} (Lv.{st.target_level}){nxt_br}", 52),
                        _OK_GREEN,
                    )
                )
                y += 19
            if rm.surplus_recommendations:
                top_sub = " · ".join(
                    f"{r.branch_ko}:{r.name_ko}" for r in rm.surplus_recommendations[:2]
                )
                items_to_draw.append(
                    ("muted", _short(f"Lv.100(91pt) 잔여 {rm.surplus_points_at_100}pt 서브: {top_sub}", 50), "#7DD3FC")
                )
                y += 18
        y += 6

        non_combat = [b for b in plan.branches if not b.excluded_combat]
        for bp in non_combat:
            if y > max_y - 60:
                break
            is_hi = self._hover_branch == bp.branch or (self._hover_branch is None and bp.rank == 1)
            items_to_draw.append(("branch", bp, is_hi))
            y += 26
            limit = 5 if is_hi else 3
            shown = 0
            for sk in bp.skills:
                if shown >= limit or y > max_y - 34:
                    break
                items_to_draw.append(("skill", sk, is_hi))
                y += 20
                if is_hi and shown == 0 and not sk.completed:
                    note = sk.unmet_reasons[0] if sk.unmet_reasons else _short(sk.reason, 46)
                    items_to_draw.append(("reason", f"   ↳ {note}", _MUTED_FG))
                    y += 16
                shown += 1
            y += 6

        card_h = min(max_y - card_y, (y - card_y) + 28)
        # Card background + left accent bar
        c.create_rectangle(card_x, card_y, card_x + card_w, card_y + card_h, fill=_CARD_BG, outline=accent, width=1, tags="branch_card")
        c.create_rectangle(card_x, card_y, card_x + card_w if False else card_x + 4, card_y + card_h, fill=accent, outline="", tags="branch_card")

        cy = card_y + 14
        for entry in items_to_draw:
            kind = entry[0]
            if cy > card_y + card_h - 26:
                break
            if kind == "header":
                c.create_text(card_x + 14, cy, text=entry[1], anchor="nw", fill=entry[2], font=("맑은 고딕", -14, "bold"))
                cy += 24
            elif kind == "sub":
                c.create_text(card_x + 14, cy, text=entry[1], anchor="nw", fill=entry[2], font=("맑은 고딕", -11, "bold"))
                cy += 19
            elif kind == "muted":
                c.create_text(card_x + 14, cy, text=entry[1], anchor="nw", fill=entry[2], font=("맑은 고딕", -11))
                cy += 18
            elif kind == "branch":
                bp: BranchPriorityPlan = entry[1]
                is_hi = entry[2]
                row_bg = "#152B34" if is_hi else _CARD_SURFACE
                row_ol = accent if is_hi else _CARD_BORDER
                c.create_rectangle(card_x + 10, cy, card_x + card_w - 10, cy + 23, fill=row_bg, outline=row_ol, width=1)
                hdr = f"{_circle_num(bp.rank)} {bp.name_ko} ({bp.name_en})"
                pts_s = f"투자 {bp.invested_points}pt"
                c.create_text(card_x + 18, cy + 11, text=hdr, anchor="w", fill=accent if is_hi else _TEXT_FG, font=("맑은 고딕", -12, "bold"))
                c.create_text(card_x + card_w - 18, cy + 11, text=pts_s, anchor="e", fill=_MUTED_FG, font=("맑은 고딕", -10))
                cy += 27
            elif kind == "skill":
                sk: SkillPriorityItem = entry[1]
                is_hi = entry[2]
                prefix = f"{sk.sub_rank}." if sk.sub_rank is not None else "✔"
                rank_s = f"{sk.current_rank}→{sk.target_rank}" if not sk.completed else f"{sk.current_rank}/{sk.max_rank}"
                fg = _DIM_FG if sk.completed else (_TEXT_FG if (is_hi and sk.prereq_met) else "#C6D8DF")
                st_col = _OK_GREEN if sk.status_label == "즉시 투자" else (_WARN_AMBER if sk.status_label == "다음 포인트" else _DIM_FG)
                c.create_text(card_x + 18, cy, text=f"{prefix} {sk.name_ko} ({rank_s})", anchor="nw", fill=fg, font=("맑은 고딕", -11, "bold" if (not sk.completed and sk.sub_rank == 1) else "normal"))
                c.create_text(card_x + card_w - 16, cy, text=sk.status_label, anchor="ne", fill=st_col, font=("맑은 고딕", -10, "bold"))
                cy += 20
            elif kind == "reason":
                c.create_text(card_x + 18, cy, text=entry[1], anchor="nw", fill=entry[2], font=("맑은 고딕", -10))
                cy += 16

        # Footer
        c.create_line(card_x + 10, card_y + card_h - 24, card_x + card_w - 10, card_y + card_h - 24, fill=_CARD_BORDER)
        c.create_text(
            card_x + 14, card_y + card_h - 12,
            text="[ 또는 Esc 닫기 · 근접 전투/총기술(전투) 제외 · 능력/직업 스캔 지원",
            anchor="w", fill=_DIM_FG, font=("맑은 고딕", -10),
        )

    def _draw_branch_switch_banner(self, res: GrowthScanResult, bw: int, bh: int, accent: str) -> None:
        """Top-center directive banner: concrete next skill to click + category rank strip OR switch alert."""
        rm = self._roadmap
        br = res.detected_branch or ""
        bp = next((b for b in res.plan.branches if b.branch == br), None)
        top_bp = next((b for b in res.plan.branches if not b.excluded_combat and b.rank == 1), None)
        strip_s = self._format_category_rank_strip(res)

        is_switch = False
        msg = ""
        if rm is not None and br in rm.branch_guides:
            bg = rm.branch_guides[br]
            is_switch = bool(bg.switch_banner)
            msg = bg.switch_banner if is_switch else bg.progress_banner
        # When active_stage is an unnamed tier_filler or plan top_skill gives a concrete clickable skill, name it clearly!
        if bp is not None and bp.top_skill is not None and not is_switch:
            ts = bp.top_skill
            pts_s = f"보유 {res.plan.remaining_points}pt" if res.plan.remaining_points > 0 else "다음 포인트"
            msg = f"▶ 지금 찍을 숙련: [{bp.name_ko}] {ts.name_ko} {ts.current_rank}→{ts.target_rank} ({pts_s})"
            if strip_s:
                msg = f"{msg}  |  {strip_s}"
        elif is_switch and top_bp is not None and top_bp.top_skill is not None and top_bp.branch != br:
            ts1 = top_bp.top_skill
            msg = f"⏭ 우선 1순위 카테고리는 [{top_bp.name_ko}] → '{ts1.name_ko} {ts1.current_rank}→{ts1.target_rank}' 먼저 투자!"
            if strip_s:
                msg = f"{msg}  |  {strip_s}"
        if not msg:
            return
        c = self.canvas
        is_sync_warn = msg.startswith("⚠")
        banner_col = "#38BDF8" if is_sync_warn else (_WARN_AMBER if is_switch else (_OK_GREEN if res.plan.remaining_points > 0 else accent))
        fill_col = "#0C1E28" if is_sync_warn else ("#24190C" if is_switch else "#0D2027")
        txt = _short(msg, 94)
        tid = c.create_text(
            bw // 2, 86, text=txt, anchor="center",
            fill="#E0F2FE" if is_sync_warn else ("#FEF3C7" if is_switch else _TEXT_FG),
            font=("맑은 고딕", -13, "bold"),
        )
        tb = c.bbox(tid) or (bw // 2 - 220, 72, bw // 2 + 220, 100)
        pad_x = 18
        rx0 = max(16, tb[0] - pad_x)
        rx1 = min(bw - 16, tb[2] + pad_x)
        ry0, ry1 = 70, 102
        rect = c.create_rectangle(rx0, ry0, rx1, ry1, fill=fill_col, outline=banner_col, width=2)
        stripe = c.create_rectangle(rx0, ry0, rx0 + 5, ry1, fill=banner_col, outline="")
        c.tag_raise(stripe, rect)
        c.tag_raise(tid, rect)

    def _draw_branch_node_badges(self, res: GrowthScanResult, bw: int, bh: int, accent: str) -> None:
        """Highlight branch skill frames + numbered order badges + directional arrows toward next skill."""
        c = self.canvas
        sk_map: dict[str, SkillPriorityItem] = {}
        for bp in res.plan.branches:
            for sk in bp.skills:
                sk_map[sk.skill_id] = sk

        rm = self._roadmap
        bg = rm.branch_guides.get(res.detected_branch or "") if rm is not None else None
        active_sid = bg.active_skill_id if bg is not None else None

        # 1. Draw glowing frame box + numbered priority badge on every uniquely located skill
        ordered_located: list[tuple[int, str, tuple[int, int, int, int]]] = []
        for sid, (x, y, w, h) in res.node_boxes.items():
            sk = sk_map.get(sid)
            if sk is None:
                continue
            is_target = (sid == active_sid) or (active_sid is None and not sk.completed and sk.sub_rank == 1)
            frame_col = _OK_GREEN if is_target else (accent if not sk.completed else "#475569")
            frame_w = 3 if is_target else 2

            # Frame highlight around the located skill label / icon block
            fx0 = max(4, x - 10)
            fy0 = max(4, y - 8)
            fx1 = min(bw - 4, x + w + 10)
            fy1 = min(bh - 4, y + h + 8)
            c.create_rectangle(fx0, fy0, fx1, fy1, outline=frame_col, width=frame_w)
            if is_target:
                # Corner ticks + compact '▶ 지금 투자' pointer arrow pointing straight at the target frame!
                c.create_rectangle(fx0 - 2, fy0 - 2, fx1 + 2, fy1 + 2, outline="#10B981", width=1)
                arr_x0 = max(8, fx0 - 44)
                if fx0 - arr_x0 >= 22:
                    mid_y = (fy0 + fy1) // 2
                    c.create_line(
                        arr_x0, mid_y, fx0 - 4, mid_y,
                        fill=_OK_GREEN, width=3, arrow=tk.LAST, arrowshape=(11, 14, 5),
                    )

            # Circled order badge + compact target rank pill
            label = "✔" if sk.completed else str(sk.sub_rank or "")
            bg_col = _OK_GREEN if is_target else (accent if not sk.completed else "#1F3038")
            fg_col = "#071316" if not sk.completed else _MUTED_FG
            px = max(6, min(bw - 34, fx0 - 14))
            py = max(6, min(bh - 30, fy0 - 12))
            c.create_oval(px, py, px + 24, py + 24, fill=bg_col, outline="#0C151B", width=2)
            c.create_text(px + 12, py + 12, text=label, fill=fg_col, font=("맑은 고딕", -12, "bold"))

            if sk.completed:
                done_pill = f"✔ {sk.current_rank}/{sk.max_rank}"
                rx = min(bw - 60, fx1 + 4)
                ry = max(6, fy0)
                c.create_rectangle(rx, ry, rx + 50, ry + 18, fill="#0D221B", outline="#34D399", width=1)
                c.create_text(rx + 25, ry + 9, text=done_pill, fill="#34D399", font=("맑은 고딕", -10, "bold"))
            else:
                rank_pill = f"{sk.current_rank}→{sk.target_rank}"
                rx = min(bw - 56, fx1 + 4)
                ry = max(6, fy0)
                c.create_rectangle(rx, ry, rx + 46, ry + 18, fill="#0D1920", outline=frame_col, width=1)
                c.create_text(rx + 23, ry + 9, text=rank_pill, fill=frame_col, font=("맑은 고딕", -10, "bold"))
                ordered_located.append((int(sk.sub_rank or 99), sid, (fx0, fy0, fx1, fy1)))

        # 2. Draw directional arrows between consecutive located steps (① -> ② -> ③)
        ordered_located.sort(key=lambda it: it[0])
        for idx in range(len(ordered_located) - 1):
            r1, _s1, (ax0, ay0, ax1, ay1) = ordered_located[idx]
            r2, _s2, (bx0, by0, bx1, by1) = ordered_located[idx + 1]
            cx1, cy1 = (ax0 + ax1) // 2, (ay0 + ay1) // 2
            cx2, cy2 = (bx0 + bx1) // 2, (by0 + by1) // 2
            # Start & end on frame edges so arrow never obscures node text
            sx = ax1 if cx2 > ax1 else (ax0 if cx2 < ax0 else cx1)
            sy = ay1 if cy2 > ay1 else (ay0 if cy2 < ay0 else cy1)
            ex = bx0 if cx1 < bx0 else (bx1 if cx1 > bx1 else cx2)
            ey = by0 if cy1 < by0 else (by1 if cy1 > by1 else cy2)
            arr_col = _OK_GREEN if idx == 0 else accent
            c.create_line(
                sx, sy, ex, ey,
                fill=arr_col, width=3, dash=(6, 3) if idx > 0 else (),
                arrow=tk.LAST, arrowshape=(12, 16, 5),
            )
            mx, my = (sx + ex) // 2, (sy + ey) // 2
            tag_txt = f"{_circle_num(r1)}→{_circle_num(r2)}"
            c.create_rectangle(mx - 22, my - 9, mx + 22, my + 9, fill=_CARD_BG, outline=arr_col, width=1)
            c.create_text(mx, my, text=tag_txt, fill=arr_col, font=("맑은 고딕", -10, "bold"))

    def _draw_branch_card(self, res: GrowthScanResult, bw: int, bh: int, accent: str) -> None:
        c = self.canvas
        plan = res.plan
        br = res.detected_branch
        bp = next((b for b in plan.branches if b.branch == br), None)
        rm = self._roadmap
        bg = rm.branch_guides.get(br or "") if rm is not None else None

        # Anchor card in the FAR-LEFT safe margin (x = 14 .. min_tile_x - 20) and above '[뒤로]' (y <= 0.85*H)
        # so the ENTIRE right-side panel (skill description, '숙련 포인트' counter, '[초기화]', and '[강화]' button)
        # is 100.0% UNCOVERED and unobstructed!
        card_x = max(12, int(bw * 0.010))
        if res.node_boxes:
            min_node_x = min(int(nb[0]) for nb in res.node_boxes.values())
            avail_w = min_node_x - card_x - 22
        else:
            avail_w = int(bw * 0.19)
        card_w = max(238, min(340, avail_w if avail_w >= 238 else int(bw * 0.18)))
        wrap_chars = max(26, int(card_w // 8.2))

        skills = bp.skills if bp else ()
        # Compute per-branch immediate spend & remaining points after upgrading in THIS branch
        br_rem = int(plan.remaining_points)
        br_spend = 0
        for sk_b in skills:
            if br_rem <= 0:
                break
            if sk_b.prereq_met and not sk_b.completed:
                take = min(br_rem, max(0, int(sk_b.target_rank) - int(sk_b.current_rank)))
                br_spend += take
                br_rem -= take
        br_budget_line = (
            f"보유 {plan.remaining_points}pt → 이 계열 +{br_spend}pt 강화 시 잔여 {br_rem}pt"
            if plan.remaining_points > 0
            else (getattr(plan, "budget_summary_note", "") or plan.point_status_label)
        )

        extra_h = 20 + (20 if (bg and bg.next_branch_ko) else 0) + (18 if (rm and rm.surplus_recommendations) else 0)
        max_card_h = max(220, int(bh * 0.855) - max(108, int(bh * 0.125)))
        card_h = min(max_card_h, 128 + extra_h + len(skills) * 34)
        card_y = max(108, int(bh * 0.125))

        c.create_rectangle(card_x, card_y, card_x + card_w, card_y + card_h, fill=_CARD_BG, outline=accent, width=1, tags="branch_card")
        c.create_rectangle(card_x, card_y, card_x + card_w if False else card_x + 4, card_y + card_h, fill=accent, outline="", tags="branch_card")

        title = f"{_circle_num(bp.rank) if bp else ''} {bp.name_ko if bp else br} 투자 순서"
        c.create_text(card_x + 12, card_y + 10, text=_short(title, wrap_chars), anchor="nw", fill=accent, font=("맑은 고딕", -13, "bold"))
        c.create_text(
            card_x + 12, card_y + 31,
            text=_short(br_budget_line, wrap_chars + 4),
            anchor="nw", fill=_OK_GREEN if plan.remaining_points > 0 else "#7DD3FC", font=("맑은 고딕", -11, "bold"),
        )
        cy = card_y + 51
        if getattr(plan, "budget_summary_note", "") and plan.remaining_points > 0:
            c.create_text(
                card_x + 12, cy,
                text=_short(plan.budget_summary_note, wrap_chars + 6),
                anchor="nw", fill="#7DD3FC", font=("맑은 고딕", -10),
            )
            cy += 17
        if res.updates_applied:
            c.create_text(
                card_x + 12, cy,
                text=_short(" · ".join(res.updates_applied), wrap_chars + 6),
                anchor="nw", fill=_OK_GREEN, font=("맑은 고딕", -10),
            )
            cy += 17
        if bg and bg.next_branch_ko:
            nxt_line = f"완료 후 → [{bg.next_branch_ko}] 계열 전환"
            c.create_text(card_x + 12, cy, text=_short(nxt_line, wrap_chars + 4), anchor="nw", fill=_WARN_AMBER, font=("맑은 고딕", -10, "bold"))
            cy += 18
        if rm and rm.surplus_recommendations:
            sub_line = f"Lv.100 잔여 {rm.surplus_points_at_100}pt: " + " · ".join(
                f"{r.name_ko}" for r in rm.surplus_recommendations[:2]
            )
            c.create_text(card_x + 12, cy, text=_short(sub_line, wrap_chars + 6), anchor="nw", fill="#93C5FD", font=("맑은 고딕", -10))
            cy += 17

        inc_skills = [s for s in skills if not s.completed]
        next_name_by_id = {
            inc_skills[i].skill_id: inc_skills[i + 1].name_ko for i in range(len(inc_skills) - 1)
        }
        for sk in skills:
            if cy > card_y + card_h - 40:
                break
            prefix = f"{_circle_num(sk.sub_rank)}" if not sk.completed else "✔"
            fg = _DIM_FG if sk.completed else _TEXT_FG
            nxt_arrow = f" → {next_name_by_id[sk.skill_id]}" if sk.skill_id in next_name_by_id else ""
            c.create_text(
                card_x + 12, cy,
                text=_short(f"{prefix} {sk.name_ko} ({sk.current_rank}→{sk.target_rank}){nxt_arrow}", wrap_chars),
                anchor="nw", fill=fg, font=("맑은 고딕", -11, "bold" if (not sk.completed and sk.sub_rank == 1) else "normal"),
            )
            st_col = _OK_GREEN if sk.status_label == "즉시 투자" else (_WARN_AMBER if sk.status_label == "다음 포인트" else _DIM_FG)
            c.create_text(card_x + card_w - 10, cy, text=sk.status_label, anchor="ne", fill=st_col, font=("맑은 고딕", -10, "bold"))
            sub_txt = _short(sk.unmet_reasons[0] if sk.unmet_reasons else sk.reason, wrap_chars + 6)
            c.create_text(card_x + 20, cy + 16, text=sub_txt, anchor="nw", fill=_MUTED_FG, font=("맑은 고딕", -10))
            cy += 33

        c.create_line(card_x + 10, card_y + card_h - 22, card_x + card_w - 10, card_y + card_h - 22, fill=_CARD_BORDER)
        c.create_text(card_x + 12, card_y + card_h - 11, text=f"[ / Esc 닫기 · 투명도 {self._alpha_pct}% (우측 강화 비가림)", anchor="w", fill=_DIM_FG, font=("맑은 고딕", -10))

    def _draw_scan_summary_card(self, res: GrowthScanResult, bw: int, bh: int, accent: str) -> None:
        c = self.canvas
        plan = res.plan
        card_x = max(20, int(bw * 0.022))
        card_y = max(92, int(bh * 0.115))
        card_w = max(380, min(480, int(bw * 0.28)))

        kind_titles = {
            "ability": "능력 스캔 · 캐릭터·직업별 성장 추천",
            "profession": "직업 2슬롯 스캔 · 채집/제작 시너지",
            "xp": "경험치 동기화 · 다음 해금 구간",
            "cosmetic": "외형(스킨) 스캔 · 제작 재료 자동 등록",
            "chateau_crafting": "샤토 제작·정제 스캔 · 직업 레벨 & 레시피 저장",
            "unknown": "캐릭터 성장 가이드 요약",
        }
        title = kind_titles.get(res.screen_kind, "캐릭터 성장 가이드")
        lines = list(res.summary_lines[:6])
        non_combat = [b for b in plan.branches if not b.excluded_combat]
        card_h = min(bh - card_y - 60, 140 + len(lines) * 20 + len(non_combat) * 22 + (22 if res.updates_applied else 0))

        c.create_rectangle(card_x, card_y, card_x + card_w, card_y + card_h, fill=_CARD_BG, outline=accent, width=1, tags="branch_card")
        c.create_rectangle(card_x, card_y, card_x + card_w if False else card_x + 4, card_y + card_h, fill=accent, outline="", tags="branch_card")
        c.create_text(card_x + 14, card_y + 12, text=title, anchor="nw", fill=accent, font=("맑은 고딕", -14, "bold"))
        cy = card_y + 38

        if res.updates_applied:
            c.create_text(
                card_x + 14, cy,
                text="✔ " + _short(" · ".join(res.updates_applied), 52),
                anchor="nw", fill=_OK_GREEN, font=("맑은 고딕", -11, "bold"),
            )
            cy += 22

        for ln in lines:
            c.create_text(card_x + 14, cy, text=_short(ln, 54), anchor="nw", fill=_TEXT_FG, font=("맑은 고딕", -11))
            cy += 20

        cy += 6
        c.create_line(card_x + 12, cy, card_x + card_w - 12, cy, fill=_CARD_BORDER)
        cy += 10
        c.create_text(card_x + 14, cy, text=f"숙련 탭 우선순위 ({plan.build_name})", anchor="nw", fill=accent, font=("맑은 고딕", -11, "bold"))
        cy += 20
        for bp in non_combat:
            c.create_text(card_x + 16, cy, text=f"{bp.name_ko}: {bp.badge_text}", anchor="nw", fill="#D6E6EC", font=("맑은 고딕", -11))
            cy += 20

        c.create_line(card_x + 10, card_y + card_h - 24, card_x + card_w - 10, card_y + card_h - 24, fill=_CARD_BORDER)
        c.create_text(card_x + 14, card_y + card_h - 12, text="[ 또는 Esc 닫기 · 숙련(해골) 화면에서 [ 누르면 순위 배지 표시", anchor="w", fill=_DIM_FG, font=("맑은 고딕", -10))

    def hide(self) -> None:
        self._visible = False
        self._result = None
        self._roadmap = None
        self._hover_branch = None
        self._branch_hit_rects = []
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


class GrowthScanOverlayController:
    """One-shot '[' growth scan + live Mastery click/Esc auto-rescan controller (0% CPU when hidden)."""

    def __init__(
        self,
        root: tk.Misc,
        store,
        *,
        on_status: Callable[[str], None] | None = None,
        on_profile_updated: Callable[[], None] | None = None,
    ):
        self.root = root
        self.store = store
        self.on_status = on_status or (lambda _s: None)
        self.on_profile_updated = on_profile_updated or (lambda: None)
        self.overlay = GrowthScanOverlayWindow(root)
        self._hwnd: int | None = None
        self._bounds: tuple[int, int, int, int] | None = None
        self._poll_job: str | None = None
        self._rescan_job: str | None = None
        self._result_poll_job: str | None = None
        self._result_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._busy = False
        self._busy_started_mono: float = 0.0
        self._generation = 0
        self._lbtn_was_down = False
        self._last_screen_kind: str = ""
        self._last_detected_branch: str | None = None
        self._last_remaining_points: int | None = None
        self._allow_rank_downgrade_until: float = 0.0
        self._from_button: bool = False
        self.reload_settings()
        if sys.platform == "win32":
            try:
                from win_ocr import prewarm_ocr_async

                prewarm_ocr_async()
            except Exception:
                pass

    def reload_settings(self) -> None:
        getter = getattr(self.store, "get", None)
        raw_alpha = getter(MASTERY_OVERLAY_ALPHA_KEY, str(DEFAULT_MASTERY_OVERLAY_ALPHA_PCT)) if callable(getter) else DEFAULT_MASTERY_OVERLAY_ALPHA_PCT
        self.overlay.set_alpha_pct(raw_alpha)

    @property
    def visible(self) -> bool:
        return self.overlay.visible

    def is_in_mastery_subbranch(self) -> bool:
        """True while displaying a Mastery sub-tree ('기교'/'신체'/'생존'/전투 제외) where Esc returns to Skull Overview."""
        return bool(
            self.overlay.visible
            and self._last_screen_kind in ("mastery_branch", "mastery_combat_excluded")
        )

    def handle_escape_key(self) -> bool:
        """Handle Esc inside a Mastery sub-tree: immediately hide stale sub-tree & auto-rescan Skull Overview."""
        if not self.is_in_mastery_subbranch() or self._hwnd is None or self._bounds is None:
            self.hide("메뉴 종료(Esc) 감지 — 성장 오버레이를 즉시 숨겼습니다.")
            return False
        hwnd = self._hwnd
        bounds = self._bounds
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        self.overlay.hide()
        self._last_screen_kind = ""
        self._schedule_auto_rescan(
            delay_ms=380,
            reason="esc_back_to_overview",
            hwnd=hwnd,
            bounds=bounds,
        )
        return True

    def _cancel_pending_rescan(self) -> None:
        if self._rescan_job is not None:
            try:
                self.root.after_cancel(self._rescan_job)
            except tk.TclError:
                pass
            self._rescan_job = None

    def _schedule_auto_rescan(
        self,
        *,
        delay_ms: int,
        reason: str,
        hwnd: int | None = None,
        bounds: tuple[int, int, int, int] | None = None,
    ) -> None:
        """Debounce-schedule an automatic background rescan after a Mastery UI click or Esc back transition."""
        self._cancel_pending_rescan()
        tgt_hwnd = self._hwnd if hwnd is None else hwnd
        tgt_bounds = self._bounds if bounds is None else bounds
        if tgt_hwnd is None or tgt_bounds is None:
            return

        def _fire() -> None:
            self._rescan_job = None
            if sys.platform == "win32":
                fg = _get_foreground_hwnd()
                if fg and fg != tgt_hwnd:
                    self.hide()
                    return
            self._start_scan(tgt_hwnd, tgt_bounds, from_button=False, auto_trigger=True, reason=reason)

        try:
            self._rescan_job = self.root.after(max(120, int(delay_ms)), _fire)
        except tk.TclError:
            self._rescan_job = None

    def toggle(self, target=None, *, from_button: bool = False) -> bool:
        """Toggle '[' character growth scan & Mastery priority overlay. Returns True when opening/scanning."""
        if self.overlay.visible:
            self.hide("성장 가이드 오버레이를 숨겼습니다.")
            return False
        if self._busy:
            if (time.monotonic() - self._busy_started_mono) < 10.0:
                return True
            _LOG.warning("Growth '[' scan busy lock exceeded 10s; resetting stale busy state.")
            self._busy = False
        if not HAS_OPENCV:
            self.on_status("비전 엔진(numpy/Pillow)이 없어 캐릭터 성장 스캔 오버레이를 실행할 수 없습니다.")
            return False

        win_info = get_active_window_bounds(target)
        if win_info is None and from_button:
            win_info = find_visible_game_window(target)
        if win_info is None:
            self.on_status("HUNGER 게임 창이 활성 상태일 때 [ 키를 눌러 성장 스캔·숙련 순위를 표시하세요.")
            return False

        hwnd, bounds = win_info
        self._start_scan(hwnd, bounds, from_button=from_button, auto_trigger=False, reason="manual_hotkey")
        return True

    def _start_scan(
        self,
        hwnd: int,
        bounds: tuple[int, int, int, int],
        *,
        from_button: bool = False,
        auto_trigger: bool = False,
        reason: str = "",
    ) -> None:
        self._cancel_pending_rescan()
        self._from_button = from_button
        self._busy = True
        self._busy_started_mono = time.monotonic()
        self._generation += 1
        gen = self._generation
        prev_kind = self._last_screen_kind
        prev_branch = self._last_detected_branch
        if not auto_trigger:
            self.on_status("화면 스캔 중… (능력 / 숙련 / 경험치 / 직업 / 외형 / 샤토 제작)")

        def _worker():
            try:
                t0 = time.perf_counter()
                bgr = capture_window_region_bgr_fast(bounds, expected_hwnd=hwnd, require_foreground=not from_button)
                if bgr is None:
                    self._result_queue.put(("err", gen, "게임 화면 캡처를 중단했습니다 (창 비활성).", auto_trigger))
                    return
                # Run ALL WinRT OCR off the Tk main thread via warm in-memory OCR daemon!
                from games.hunger.cosmetic_craft_ocr import detect_cosmetic_or_crafting_screen
                from games.hunger.growth_ocr import (
                    _detect_mastery_branch_header,
                    _ocr_bgr_boxes,
                    _read_mastery_points_from_right_panel,
                    boxes_already_resolve_mastery_branch,
                    scan_xp_timeline_bgr,
                )

                fh, fw = bgr.shape[:2]
                hdr_hint = None
                pts_hint = None
                xp_hint = None
                boxes: list[dict] = []
                used_fast_branch_crop = False

                # Ultra-fast ~55ms sub-tree click rescan: when clicking a tile or '[강화]' inside an already-open
                # Mastery sub-branch, tile ranks are 100% pure-NumPy (<5ms) so we only need right-panel OCR!
                if (
                    reason == "branch_interact"
                    and prev_kind == "mastery_branch"
                    and prev_branch in ("cunning", "physiology", "survival")
                    and fw >= 800
                    and fh >= 500
                ):
                    rx0, ry0 = int(fw * 0.61), int(fh * 0.13)
                    ry1 = int(fh * 0.78)
                    rcrop = bgr[ry0:ry1, rx0:fw]
                    rboxes = _ocr_bgr_boxes(rcrop, scale=1, language="ko")
                    rjoined = " ".join(b["text"] for b in rboxes)
                    if any(kw in rjoined for kw in ("숙련", "포인트", "강화", "초기화", "단계", "랭크", "%")):
                        boxes = [
                            {
                                "text": b["text"],
                                "x": int(b["x"]) + rx0,
                                "y": int(b["y"]) + ry0,
                                "w": int(b["w"]),
                                "h": int(b["h"]),
                            }
                            for b in rboxes
                        ]
                        hdr_hint = (prev_branch, (int(fw * 0.038), int(fh * 0.105), int(fw * 0.065), int(fh * 0.036)))
                        pts_hint = _read_mastery_points_from_right_panel(bgr, pre_boxes=boxes)
                        used_fast_branch_crop = True

                if not used_fast_branch_crop:
                    boxes = _ocr_bgr_boxes(bgr, scale=1, language="ko")
                    cc_kind = detect_cosmetic_or_crafting_screen(boxes, bgr.shape)
                    if cc_kind not in ("cosmetic", "chateau_crafting"):
                        body_joined = " ".join(b["text"] for b in boxes)
                        branch_hits = sum(1 for kw in ("기교", "신체", "생존", "근접 전투", "총기술") if kw in body_joined)
                        if branch_hits >= 3 or any(kw in body_joined for kw in ("숙련", "포인트", "강화", "초기화", "단계")):
                            pts_hint = _read_mastery_points_from_right_panel(bgr, pre_boxes=boxes)
                            if branch_hits < 3 and not boxes_already_resolve_mastery_branch(boxes, bgr.shape):
                                hdr_hint = _detect_mastery_branch_header(bgr)
                        else:
                            xp_hint = scan_xp_timeline_bgr(bgr, boxes)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self._result_queue.put(
                    ("ok", gen, hwnd, bounds, bgr, boxes, pts_hint, hdr_hint, xp_hint, auto_trigger, reason, elapsed_ms)
                )
            except Exception as exc:
                _LOG.warning("Growth '[' scan failed (reason=%s): %s", reason, exc)
                self._result_queue.put(("err", gen, f"성장 스캔 실패 · {exc}", auto_trigger))

        threading.Thread(target=_worker, name="GrowthScanWorker", daemon=True).start()
        self._schedule_result_poll()

    def _schedule_result_poll(self) -> None:
        if self._result_poll_job is not None:
            return
        try:
            self._result_poll_job = self.root.after(20, self._poll_scan_queue)
        except tk.TclError:
            self._result_poll_job = None

    def _poll_scan_queue(self) -> None:
        self._result_poll_job = None
        while True:
            try:
                item = self._result_queue.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "ok":
                _, gen, hwnd, bounds, bgr, boxes, pts_hint, hdr_hint, xp_hint, auto_trigger, reason, elapsed_ms = item
                self._finish_ok(
                    gen,
                    hwnd,
                    bounds,
                    bgr,
                    boxes,
                    pts_hint,
                    hdr_hint=hdr_hint,
                    xp_hint=xp_hint,
                    auto_trigger=auto_trigger,
                    reason=reason,
                    elapsed_ms=elapsed_ms,
                )
            else:
                _, gen, msg, auto_trigger = item
                self._finish_error(gen, msg, auto_trigger=auto_trigger)
        if self._busy:
            self._schedule_result_poll()

    def _finish_error(self, gen: int, msg: str, *, auto_trigger: bool = False) -> None:
        if gen == self._generation:
            self._busy = False
            if auto_trigger:
                self.hide()
            else:
                self.on_status(msg)

    def _finish_ok(
        self,
        gen: int,
        hwnd: int,
        bounds: tuple[int, int, int, int],
        bgr,
        boxes: list[dict],
        pts_hint: int | None,
        *,
        hdr_hint: tuple[str | None, tuple[int, int, int, int] | None] | None = None,
        xp_hint: tuple[bool, int | None, int | None, int | None] | None = None,
        auto_trigger: bool = False,
        reason: str = "",
        elapsed_ms: float = 0.0,
    ) -> None:
        if gen != self._generation:
            return
        self._busy = False
        try:
            # v2.5.0: Check Appearance ('외형') and Château Crafting/Refining screens first!
            from games.hunger.cosmetic_craft_ocr import (
                detect_cosmetic_or_crafting_screen,
                scan_chateau_crafting_screen_bgr,
                scan_cosmetic_screen_bgr,
            )

            cc_kind = detect_cosmetic_or_crafting_screen(boxes, bgr.shape)
            if cc_kind in ("cosmetic", "chateau_crafting"):
                cc_res = (
                    scan_cosmetic_screen_bgr(bgr, self.store, ocr_boxes=boxes, persist=True)
                    if cc_kind == "cosmetic"
                    else scan_chateau_crafting_screen_bgr(bgr, self.store, ocr_boxes=boxes, persist=True)
                )
                from growth import GrowthGuide

                plan_cc = GrowthGuide(self.store).compute_mastery_priority_plan()
                res = GrowthScanResult(
                    screen_kind=cc_res.screen_kind,
                    detected_branch=None,
                    branch_boxes={},
                    node_boxes={},
                    remaining_points=plan_cc.remaining_points,
                    scanned_character_key=None,
                    scanned_level=None,
                    scanned_professions=(),
                    scanned_skill_ranks={},
                    updates_applied=cc_res.updates_applied,
                    plan=plan_cc,
                    summary_lines=cc_res.summary_lines,
                    status_message=cc_res.status_message,
                    scanned_xp=None,
                )
                if res.updates_applied:
                    self.on_profile_updated()
                self._hwnd = hwnd
                self._bounds = bounds
                self._last_screen_kind = res.screen_kind
                self._last_detected_branch = None
                self._lbtn_was_down = _is_lbutton_down()
                roadmap = build_full_mastery_roadmap(self.store)
                self.overlay.show(res, bounds, roadmap=roadmap)
                self.on_status(res.status_message)
                _LOG.info("Growth '[' scan done: kind=%s updates=%d reason=%s", res.screen_kind, len(res.updates_applied), reason)
                self._schedule_poll()
                return

            use_monotonic = bool(auto_trigger and time.monotonic() >= self._allow_rank_downgrade_until)
            fallback_pts = self._last_remaining_points if auto_trigger else None
            res = scan_growth_screen_bgr(
                bgr,
                self.store,
                persist_scan=True,
                ocr_boxes_override=boxes,
                header_hint=hdr_hint,
                points_hint=pts_hint,
                xp_hint=xp_hint,
                monotonic_ranks=use_monotonic,
                fallback_points=fallback_pts,
            )
            if res.remaining_points is not None:
                self._last_remaining_points = int(res.remaining_points)
            _LOG.info(
                "Growth '[' scan done: kind=%s branch=%s pts=%s nodes=%d ranks=%s auto=%s reason=%s elapsed=%.1fms",
                res.screen_kind,
                res.detected_branch,
                res.remaining_points,
                len(res.node_boxes),
                {k: v for k, v in res.scanned_skill_ranks.items() if v > 0},
                auto_trigger,
                reason,
                elapsed_ms,
            )
            # If an automatic click/Esc rescan landed outside any growth screen (e.g. player exited menu), hide cleanly!
            if auto_trigger and res.screen_kind == "unknown":
                self.hide()
                return
            if res.updates_applied:
                self.on_profile_updated()
            self._hwnd = hwnd
            self._bounds = bounds
            self._last_screen_kind = res.screen_kind
            self._last_detected_branch = res.detected_branch
            self._lbtn_was_down = _is_lbutton_down()
            roadmap = build_full_mastery_roadmap(self.store, remaining_points_override=res.remaining_points)
            self.overlay.show(res, bounds, roadmap=roadmap)
            self.on_status(res.status_message)
            self._schedule_poll()
        except Exception as exc:
            _LOG.warning("Growth '[' overlay render failed: %s", exc)
            self.hide(f"성장 오버레이 표시 실패 · {exc}")

    def _schedule_poll(self) -> None:
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        if not self.overlay.visible:
            return
        self._poll_job = self.root.after(60, self._poll)

    def _poll(self) -> None:
        self._poll_job = None
        if not self.overlay.visible:
            return
        # Auto-hide immediately when game loses foreground (0% background CPU!)
        if sys.platform == "win32" and self._hwnd is not None:
            fg = _get_foreground_hwnd()
            if fg and fg != self._hwnd:
                self.hide()
                return
        cur = _get_cursor_pos()
        self.overlay.update_hover_cursor(cur)

        # Click-triggered live auto-rescan inside Mastery menu (GetAsyncKeyState rising edge; zero low-level hooks!)
        if sys.platform == "win32" and cur is not None and self._bounds is not None:
            lbtn = _is_lbutton_down()
            if lbtn and not self._lbtn_was_down and not self._busy:
                bx, by, bw, bh = self._bounds
                local_xy = (cur[0] - bx, cur[1] - by)
                hit = classify_mastery_click_action(
                    self._last_screen_kind,
                    local_xy,
                    (bw, bh),
                    self.overlay._branch_hit_rects,
                )
                if hit is not None:
                    act, delay_ms = hit
                    # Allow rank downgrade after clicking right-panel '[초기화]' or center Reset modal confirm button
                    lx, ly = local_xy
                    if bw > 0 and bh > 0 and (
                        (int(bw * 0.62) <= lx <= int(bw * 0.96) and int(bh * 0.54) <= ly <= int(bh * 0.84))
                        or (int(bw * 0.34) <= lx <= int(bw * 0.66) and int(bh * 0.44) <= ly <= int(bh * 0.72))
                    ):
                        self._allow_rank_downgrade_until = time.monotonic() + 8.0
                    self._schedule_auto_rescan(delay_ms=delay_ms, reason=act)
            self._lbtn_was_down = lbtn

        self._schedule_poll()

    def hide(self, reason: str | None = None) -> None:
        self._generation += 1
        self._busy = False
        self._last_screen_kind = ""
        self._last_detected_branch = None
        self._lbtn_was_down = False
        self._cancel_pending_rescan()
        if self._result_poll_job is not None:
            try:
                self.root.after_cancel(self._result_poll_job)
            except tk.TclError:
                pass
            self._result_poll_job = None
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        self.overlay.hide()
        if reason:
            self.on_status(reason)

    def destroy(self) -> None:
        self.hide()
        self.overlay.destroy()
