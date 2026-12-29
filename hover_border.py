"""A small click-through Tk overlay for a single recognized inventory slot."""

import ctypes
from ctypes import wintypes
import sys
import tkinter as tk


_MASK = "#ff00ff"
_CARD = "#132126"
_STAMP_BG = "#0D1317"
_STAMP_BORDER = "#2B3E45"

HOVER_SKIN_KEY = "overlay.hover_skin.v1"
DEFAULT_HOVER_SKIN = "stamp"
HOVER_SKIN_OPTIONS: dict[str, str] = {
    "parchment": "다크 양피지 (어두운 중세 저채도 · 기본)",
    "glass": "반투명 슬레이트 (은은한 다크 글래스)",
    "tactical": "딥 차콜 (고대비 다크 배경)",
    "stamp": "초슬림 인-툴팁 스탬프 (1~2줄 미니 배지 · 권장)",
    "compact": "0.8초 컴팩트 카드 (3~4줄 핵심 요약)",
    "full": "상세 분석 카드 (전체 퀘스트·재고 줄 표시)",
}


def normalize_hover_skin(raw: object, *, hover_compact: bool = True) -> str:
    val = str(raw or "").strip().lower()
    if val in HOVER_SKIN_OPTIONS:
        return val
    return DEFAULT_HOVER_SKIN if hover_compact else "full"


_SWAP_ADVICE_PREFIXES: tuple[str, ...] = (
    "교체 추천",
    "묶음 합치기 가능",
    "패스 권장",
    "버리기 1순위",
    "버리기 보류",
    "가방 가득 참(",
)


def build_stamp_summary(hint) -> tuple[str, str, str, str]:
    """Condense a multi-line hover Hint into an ultra-slim 1~2 line tooltip stamp.

    Returns ``(name_part, badge_part, inline_meta, sub_line)`` where ``sub_line`` is
    empty for ~90% of items (yielding a single ~28px pill) and populated only for
    urgent actionable states (e.g. full-bag swap advice, quest conflict, or live shop alert).
    """
    title = str(getattr(hint, "title", "") or "").strip()
    if " · " in title:
        name_part, badge_part = title.split(" · ", 1)
    else:
        name_part, badge_part = title, ""

    raw_lines = [ln.strip() for ln in str(getattr(hint, "detail", "") or "").splitlines() if ln.strip()]
    swap_line = ""
    conflict_line = ""
    shop_badge = ""
    stock_price_parts: list[str] = []
    micro_tags: list[str] = []
    extra_quest_short = ""

    for ln in raw_lines:
        if ln.startswith(_SWAP_ADVICE_PREFIXES) and not swap_line:
            swap_line = ln
            continue
        if (ln.startswith("퀘스트 연결 확인") or ("퀘스트:" in ln and ("확인 필요" in ln or "충돌" in ln))) and not conflict_line:
            conflict_line = ln
            continue
        if ln.startswith("상점 매입:") or ln.startswith("[상점"):
            shop_badge = ln.replace("상점 매입:", "").strip()
            continue
        if ln.startswith("외형(") and "[외형]" not in micro_tags:
            micro_tags.append("[외형]")
            continue
        if ln.startswith(("직업(현재)", "내 직업 제작법")) and "[내직업]" not in micro_tags:
            micro_tags.append("[내직업]")
            continue
        if ("창고 " in ln or "기준가 " in ln or "최고가 " in ln) and not ln.startswith(
            (*_SWAP_ADVICE_PREFIXES, "퀘스트:", "미래 퀘스트", "화면 가방", "현재 묶음")
        ):
            clean = ln.split("] ", 1)[1] if ln.startswith("[") and "] " in ln else ln
            # Keep compact stock/price tokens without repeating zero-noise
            segs = [s.strip() for s in clean.split(" · ") if s.strip()]
            for s in segs[:3]:
                s_compact = s.replace("기준가 ", "")
                if s_compact not in stock_price_parts:
                    stock_price_parts.append(s_compact)
            continue
        if not extra_quest_short and (
            ln.startswith("퀘스트 부족")
            or (ln.startswith("퀘스트:") and ("추가 " in ln or "부족" in ln) and "×" not in badge_part and "부족" not in badge_part)
        ):
            # Capture concise deficit count if badge didn't already encode '×N'
            extra_quest_short = ln.split(" · ")[-1].strip()

    meta_tokens: list[str] = []
    if extra_quest_short and extra_quest_short not in badge_part:
        meta_tokens.append(extra_quest_short)
    if stock_price_parts:
        meta_tokens.append(" · ".join(stock_price_parts[:3]))
    if shop_badge and not swap_line and not conflict_line and len(" · ".join(meta_tokens)) <= 26:
        meta_tokens.append(shop_badge)
        shop_badge = ""
    if micro_tags:
        meta_tokens.append(" ".join(micro_tags))

    inline_meta = " · ".join(t for t in meta_tokens if t)
    sub_line = swap_line or conflict_line or (f"상점 {shop_badge}" if shop_badge else "")
    return name_part.strip(), badge_part.strip(), inline_meta.strip(), sub_line.strip()


def _card_position(slot, bounds, size):
    """Prefer the space above the panel. Never cover the hovered item."""
    x, y, w, h = slot
    left, top, width, height = bounds
    right, bottom = left + width, top + height
    cw, ch = size
    if cw > width or ch > height:
        return None
    # The tooltip usually opens 9 px above the slot, to its right. Near
    # the right edge of the client it can open on the other side instead.
    aligned = max(left, min(x, right - cw))
    if y - 18 - ch >= top:
        return aligned, y - 18 - ch
    side_y = max(top, min(y, bottom - ch))
    if right - (x + w) >= 405 and x - 10 - cw >= left:
        return x - 10 - cw, side_y
    if right - (x + w) < 405 and x + w + 10 + cw <= right:
        return x + w + 10, side_y
    if y + h + 10 + ch <= bottom:
        return aligned, y + h + 10
    return None


def _stamp_position(slot, bounds, size):
    """Anchor the ultra-slim 1~2 line stamp snugly above the hovered slot without covering it."""
    x, y, w, h = slot
    left, top, width, height = bounds
    right, bottom = left + width, top + height
    cw, ch = size
    if cw > width or ch > height:
        return None
    aligned = max(left, min(x, right - cw))
    if y - 12 - ch >= top:
        return aligned, y - 12 - ch
    if y + h + 8 + ch <= bottom:
        return aligned, y + h + 8
    return _card_position(slot, bounds, size)


def _window_api():
    # A private library instance keeps the ctypes signatures local to this HUD.
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetAncestor.restype = wintypes.HWND
    user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wintypes.UINT]
    try:
        user.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        user.SetWindowDisplayAffinity.restype = wintypes.BOOL
        user.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user.GetWindowDisplayAffinity.restype = wintypes.BOOL
    except AttributeError:
        pass
    try:
        user.SetLayeredWindowAttributes.argtypes = [
            wintypes.HWND, wintypes.COLORREF, ctypes.c_ubyte, wintypes.DWORD,
        ]
        user.SetLayeredWindowAttributes.restype = wintypes.BOOL
    except AttributeError:
        pass
    return user


def exclude_from_capture(user, hwnd: int) -> bool:
    """Sync overlay window display affinity (`WDA_EXCLUDEFROMCAPTURE` default, or `WDA_NONE` when recording mode is enabled)."""
    if not hwnd:
        return False
    try:
        from core.overlay_engine import ensure_capture_excluded_once

        return ensure_capture_excluded_once(int(hwnd))
    except Exception:
        return False


class Border:
    """Call on the Tk thread with absolute physical screen coordinates."""

    def __init__(self, root, *, compact: bool = True, skin: str | None = None, use_argb: bool = False):
        from core.overlay_engine import ArgbOverlaySurface, HAS_PIL

        self.compact = bool(compact)
        self._explicit_skin: str | None = (
            normalize_hover_skin(skin, hover_compact=self.compact) if skin is not None else None
        )
        self._use_argb = bool(use_argb and sys.platform == "win32" and HAS_PIL)
        self._surface = (
            ArgbOverlaySurface("hover_card_argb", exclude_capture=True, lazy_hwnd=True)
            if self._use_argb
            else None
        )
        if not self._use_argb:
            self.win = tk.Toplevel(root, bg=_MASK, takefocus=False)
            self.win.withdraw()
            self.win.overrideredirect(True)
            self.win.geometry("1x1")
            self.canvas = tk.Canvas(self.win, bg=_MASK, highlightthickness=0, borderwidth=0)
            self.canvas.pack(fill="both", expand=True)
            if sys.platform == "win32":
                self.api = _window_api()
                self.win.attributes("-transparentcolor", _MASK)
                # Tk creates the outer HWND while laying out the withdrawn window.
                self.win.update_idletasks()
        else:
            self.win = None
            self.canvas = None
            self.api = None

    @property
    def skin(self) -> str:
        if self._explicit_skin is not None:
            return self._explicit_skin
        return "compact" if self.compact else "full"

    @skin.setter
    def skin(self, value: str | None) -> None:
        if value is None:
            self._explicit_skin = None
        else:
            norm = normalize_hover_skin(value, hover_compact=self.compact)
            self._explicit_skin = norm
            self.compact = norm != "full"

    def _line_style(self, text: str, hint_color: str) -> tuple[tuple, str]:
        """Choose semantic font & color per hover-card line for instant peripheral readability."""
        t = text.strip()
        if t.startswith("교체 추천"):
            return ("맑은 고딕", -14, "bold"), "#34D399"
        if t.startswith("묶음 합치기 가능"):
            return ("맑은 고딕", -14, "bold"), "#38BDF8"
        if t.startswith("버리기 1순위"):
            return ("맑은 고딕", -14, "bold"), "#FB923C"
        if t.startswith("버리기 보류"):
            return ("맑은 고딕", -13, "bold"), "#93C5FD"
        if t.startswith("패스 권장") or t.startswith("가방 가득 참("):
            return ("맑은 고딕", -13, "bold"), "#94A3B8"
        if t.startswith("화면 가방") or t.startswith("현재 묶음"):
            return ("맑은 고딕", -13, "bold"), "#7DD3FC"
        if t.startswith("미래 퀘스트"):
            return ("맑은 고딕", -14, "bold"), "#FBBF24"
        if t.startswith("퀘스트:"):
            if "추가 " in t or "부족" in t:
                return ("맑은 고딕", -14, "bold"), "#53F291"
            if "확인 필요" in t or "충돌" in t:
                return ("맑은 고딕", -14, "bold"), "#FF6B72"
            return ("맑은 고딕", -14, "bold"), "#CBD5E1"
        if t.startswith("퀘스트 연결 확인"):
            return ("맑은 고딕", -14, "bold"), "#FF6B72"
        if t.startswith("진행 중인 퀘스트") or t.startswith("완료 퀘스트"):
            return ("맑은 고딕", -13), "#8FA6AE"
        if t.startswith("외형("):
            return ("맑은 고딕", -13, "bold"), "#C084FC"
        if t.startswith("직업(현재)") or t.startswith("내 직업 제작법"):
            return ("맑은 고딕", -13, "bold"), "#2DD4BF"
        if t.startswith("직업(다음"):
            return ("맑은 고딕", -13), "#67E8F9"
        if t.startswith("개인 목표"):
            return ("맑은 고딕", -14, "bold"), hint_color
        return ("맑은 고딕", -13), "#E2ECEF"

    def _select_lines(self, detail: str) -> list[str]:
        """In 0.8s Verdict Compact mode, keep only the highest-signal 3~4 lines (strip verbose prose)."""
        raw_lines = [ln.strip() for ln in (detail or "").splitlines() if ln.strip()]
        has_extra_signal = any(ln.startswith(("외형(", "직업(", "내 직업 제작법")) for ln in raw_lines)
        max_lines = 4 if has_extra_signal else 3
        if not self.compact or len(raw_lines) <= max_lines:
            return raw_lines
        picked: list[str] = []
        # 1. Always preserve swap/drop/pass advice, active quest, future quest, or personal target first
        priority_prefixes = (*_SWAP_ADVICE_PREFIXES, "퀘스트:", "퀘스트 연결 확인", "미래 퀘스트", "개인 목표")
        for ln in raw_lines:
            if ln.startswith(priority_prefixes) and ln not in picked:
                picked.append(ln)
                if len(picked) >= 2:
                    break
        # 2. Keep concise stock & price line (strip redundant '[프로필] ' prefix for glanceability)
        for ln in raw_lines:
            if ("창고 " in ln or "기준가 " in ln) and not ln.startswith(priority_prefixes) and not ln.startswith("화면 가방"):
                clean = ln.split("] ", 1)[1] if ln.startswith("[") and "] " in ln else ln
                if clean not in picked:
                    picked.append(clean)
                    break
        # 3. Preserve Cosmetic Skin & Active Profession material lines right after stock/price!
        for ln in raw_lines:
            if ln.startswith(("외형(", "내 직업 제작법", "직업(")) and ln not in picked and len(picked) < max_lines:
                picked.append(ln)
        # 4. Keep on-screen bag/bundle counter if room remains
        for ln in raw_lines:
            if (ln.startswith("화면 가방") or ln.startswith("현재 묶음")) and ln not in picked and len(picked) < max_lines:
                picked.append(ln)
                break
        return picked[:max_lines] or raw_lines[:max_lines]

    def _draw_card(self, hint, slot, bounds):
        canvas = self.canvas
        width = min(bounds[2] - 30, 410)
        if width < 110:
            return None
        y = 9
        # Header: crisp white item name + colored priority badge on right/inline
        if " · " in hint.title:
            name_part, badge_part = hint.title.split(" · ", 1)
            t_name = canvas.create_text(
                15, y, anchor="nw", text=name_part, fill="#F8FAFC",
                font=("맑은 고딕", -16, "bold"), width=width, tags="card",
            )
            nx1, ny1, nx2, ny2 = canvas.bbox(t_name)
            badge_text = f" · {badge_part}"
            if (nx2 - nx1) + len(badge_text) * 11 <= width:
                t_badge = canvas.create_text(
                    nx2 + 2, ny1 + 1, anchor="nw", text=badge_text, fill=hint.color,
                    font=("맑은 고딕", -15, "bold"), tags="card",
                )
                y = max(ny2, canvas.bbox(t_badge)[3]) + 5
            else:
                y = ny2 + 2
                t_badge = canvas.create_text(
                    15, y, anchor="nw", text=badge_part, fill=hint.color,
                    font=("맑은 고딕", -14, "bold"), width=width, tags="card",
                )
                y = canvas.bbox(t_badge)[3] + 5
        else:
            t_name = canvas.create_text(
                15, y, anchor="nw", text=hint.title, fill="#F8FAFC",
                font=("맑은 고딕", -16, "bold"), width=width, tags="card",
            )
            y = canvas.bbox(t_name)[3] + 5

        divider_y = y
        y += 5
        for raw_line in self._select_lines(hint.detail or ""):
            font, fg = self._line_style(raw_line, hint.color)
            line = canvas.create_text(
                15, y, anchor="nw", text=raw_line, fill=fg, font=font,
                width=width, tags="card",
            )
            y = canvas.bbox(line)[3] + 4

        _, _, end_x, end_y = canvas.bbox("card")
        cw, ch = end_x + 14, end_y + 10
        pos = _card_position(slot, bounds, (cw, ch))
        if pos is None:
            canvas.delete("card")
            return None
        panel = canvas.create_rectangle(
            0, 0, cw - 1, ch - 1, fill=_CARD, outline="#3B535B", tags="card",
        )
        canvas.tag_lower(panel)
        canvas.create_line(14, divider_y, cw - 12, divider_y, fill="#263B42", tags="card")
        canvas.create_rectangle(0, 0, 4, ch, fill=hint.color, outline="", tags="card")
        canvas.move("card", *pos)
        return (*pos, cw, ch)

    def _draw_stamp(self, hint, slot, bounds):
        """Render an ultra-slim 1~2 line dark tooltip-matched mini badge (~28-46px tall)."""
        canvas = self.canvas
        max_width = min(bounds[2] - 24, 520)
        if max_width < 110:
            return None
        name_part, badge_part, inline_meta, sub_line = build_stamp_summary(hint)
        x_cur = 11
        y_top = 5
        t_name = canvas.create_text(
            x_cur, y_top, anchor="nw", text=name_part or hint.title, fill="#F8FAFC",
            font=("맑은 고딕", -13, "bold"), tags="card",
        )
        _, ny1, nx2, ny2 = canvas.bbox(t_name)
        x_cur = nx2
        row_bottom = ny2

        if badge_part:
            badge_txt = f" · {badge_part}"
            if x_cur + len(badge_txt) * 9 <= max_width:
                t_badge = canvas.create_text(
                    x_cur + 1, ny1, anchor="nw", text=badge_txt, fill=hint.color,
                    font=("맑은 고딕", -13, "bold"), tags="card",
                )
                _, _, bx2, by2 = canvas.bbox(t_badge)
                x_cur = bx2
                row_bottom = max(row_bottom, by2)
            elif not sub_line:
                sub_line = badge_part

        if inline_meta:
            meta_txt = f"  {inline_meta}"
            if x_cur + len(meta_txt) * 7 <= max_width:
                t_meta = canvas.create_text(
                    x_cur + 2, ny1 + 1, anchor="nw", text=meta_txt, fill="#CBD5E1",
                    font=("맑은 고딕", -12), tags="card",
                )
                _, _, mx2, my2 = canvas.bbox(t_meta)
                x_cur = mx2
                row_bottom = max(row_bottom, my2)
            elif not sub_line:
                sub_line = inline_meta

        if sub_line:
            _, sub_fg = self._line_style(sub_line, hint.color)
            if sub_line.startswith("상점 "):
                sub_fg = "#FBBF24"
            t_sub = canvas.create_text(
                11, row_bottom + 2, anchor="nw", text=sub_line, fill=sub_fg,
                font=("맑은 고딕", -12, "bold"), width=max_width - 18, tags="card",
            )
            row_bottom = canvas.bbox(t_sub)[3]

        bbox = canvas.bbox("card")
        if not bbox:
            return None
        _, _, end_x, end_y = bbox
        cw = min(max_width, max(96, end_x + 11))
        ch = max(26, end_y + 6)
        pos = _stamp_position(slot, bounds, (cw, ch))
        if pos is None:
            canvas.delete("card")
            return None
        panel = canvas.create_rectangle(
            0, 0, cw - 1, ch - 1, fill=_STAMP_BG, outline=_STAMP_BORDER, tags="card",
        )
        canvas.tag_lower(panel)
        canvas.create_rectangle(0, 0, 4, ch, fill=hint.color, outline="", tags="card")
        canvas.move("card", *pos)
        return (*pos, cw, ch)

    def _show_argb(self, slot, hint, bounds) -> None:
        """Render hovered slot border + stamp/card via 32-bit Per-Pixel ARGB (zero LWA_COLORKEY)."""
        from core.overlay_engine import ArgbPainter

        x, y, w, h = slot
        left, top, width, height = bounds
        probe = ArgbPainter(16, 16)
        card_img = None
        card_rect = None

        if self.skin == "stamp":
            max_w = min(width - 24, 520)
            if max_w >= 110:
                name_part, badge_part, inline_meta, sub_line = build_stamp_summary(hint)
                nm_txt = name_part or hint.title
                nw, nh = probe.measure_text(nm_txt, size=13, bold=True)
                x_cur = 11 + nw
                row_h = max(16, nh)
                draw_badge = ""
                if badge_part:
                    b_cand = f" · {badge_part}"
                    bw_t, _ = probe.measure_text(b_cand, size=13, bold=True)
                    if x_cur + bw_t + 11 <= max_w:
                        draw_badge = b_cand
                        b_x = x_cur + 1
                        x_cur = b_x + bw_t
                    elif not sub_line:
                        sub_line = badge_part
                draw_meta = ""
                if inline_meta:
                    m_cand = f"  {inline_meta}"
                    mw_t, _ = probe.measure_text(m_cand, size=12, bold=False)
                    if x_cur + mw_t + 11 <= max_w:
                        draw_meta = m_cand
                        m_x = x_cur + 2
                        x_cur = m_x + mw_t
                    elif not sub_line:
                        sub_line = inline_meta
                sub_w, sub_h = (0, 0)
                if sub_line:
                    sub_w, sub_h = probe.measure_text(sub_line[:74], size=12, bold=True)
                cw = min(max_w, max(96, max(x_cur, 11 + sub_w) + 12))
                ch = max(26, 6 + row_h + (sub_h + 5 if sub_line else 4))
                pos = _stamp_position(slot, bounds, (cw, ch))
                if pos is not None:
                    cp = ArgbPainter(cw, ch)
                    cp.rounded_panel(
                        0, 0, cw - 1, ch - 1,
                        radius=6, fill=_STAMP_BG, fill_alpha=240, outline=_STAMP_BORDER, outline_alpha=235, width=1,
                    )
                    cp.rounded_panel(0, 2, 4, ch - 3, radius=2, fill=hint.color, fill_alpha=255, outline=None, width=0)
                    cp.text(11, 5, nm_txt, color="#F8FAFC", alpha=255, size=13, bold=True, anchor="lt", return_bbox=False)
                    if draw_badge:
                        cp.text(b_x, 5, draw_badge, color=hint.color, alpha=255, size=13, bold=True, anchor="lt", return_bbox=False)
                    if draw_meta:
                        cp.text(m_x, 6, draw_meta, color="#CBD5E1", alpha=245, size=12, bold=False, anchor="lt", return_bbox=False)
                    if sub_line:
                        _, sub_fg = self._line_style(sub_line, hint.color)
                        if sub_line.startswith("상점 "):
                            sub_fg = "#FBBF24"
                        cp.text(11, 6 + row_h + 2, sub_line[:74], color=sub_fg, alpha=255, size=12, bold=True, anchor="lt", return_bbox=False)
                    card_img = cp.image
                    card_rect = (pos[0], pos[1], cw, ch)
        else:
            max_w = min(width - 30, 410)
            if max_w >= 110:
                lines_to_draw = self._select_lines(hint.detail or "")
                measured: list[tuple[str, int, bool, str, int]] = []
                y_c = 10
                if " · " in hint.title:
                    np_t, bp_t = hint.title.split(" · ", 1)
                else:
                    np_t, bp_t = hint.title, ""
                tw_n, th_n = probe.measure_text(np_t, size=15, bold=True)
                tw_b, th_b = probe.measure_text(f" · {bp_t}", size=14, bold=True) if bp_t else (0, 0)
                inline_hdr = bool(bp_t and (15 + tw_n + tw_b + 14 <= max_w))
                max_line_w = 15 + tw_n + (tw_b if inline_hdr else 0)
                y_c += max(18, th_n) + 4
                if bp_t and not inline_hdr:
                    bw2, bh2 = probe.measure_text(bp_t, size=13, bold=True)
                    max_line_w = max(max_line_w, 15 + bw2)
                    y_c += max(16, bh2) + 4
                div_y = y_c
                y_c += 6
                for rl in lines_to_draw:
                    f_spec, fg = self._line_style(rl, hint.color)
                    sz = abs(int(f_spec[1]))
                    bld = len(f_spec) >= 3 and f_spec[2] == "bold"
                    txt_clip = rl[:66]
                    lw, lh = probe.measure_text(txt_clip, size=sz, bold=bld)
                    max_line_w = max(max_line_w, 15 + lw)
                    measured.append((txt_clip, sz, bld, fg, y_c))
                    y_c += max(sz + 3, lh + 4)
                cw = min(max_w, max(150, max_line_w + 16))
                ch = max(44, y_c + 8)
                pos = _card_position(slot, bounds, (cw, ch))
                if pos is not None:
                    cp = ArgbPainter(cw, ch)
                    cp.rounded_panel(
                        0, 0, cw - 1, ch - 1,
                        radius=7, fill=_CARD, fill_alpha=242, outline="#3B535B", outline_alpha=235, width=1,
                    )
                    cp.rounded_panel(0, 2, 4, ch - 3, radius=2, fill=hint.color, fill_alpha=255, outline=None, width=0)
                    cp.text(15, 10, np_t, color="#F8FAFC", alpha=255, size=15, bold=True, anchor="lt", return_bbox=False)
                    if bp_t:
                        if inline_hdr:
                            cp.text(15 + tw_n + 2, 11, f" · {bp_t}", color=hint.color, alpha=255, size=14, bold=True, anchor="lt", return_bbox=False)
                        else:
                            cp.text(15, 10 + max(18, th_n) + 2, bp_t, color=hint.color, alpha=255, size=13, bold=True, anchor="lt", return_bbox=False)
                    cp.line(14, div_y, cw - 12, div_y, color="#263B42", alpha=220, width=1)
                    for txt_l, sz_l, bld_l, fg_l, ly_l in measured:
                        cp.text(15, ly_l, txt_l, color=fg_l, alpha=255, size=sz_l, bold=bld_l, anchor="lt", return_bbox=False)
                    card_img = cp.image
                    card_rect = (pos[0], pos[1], cw, ch)

        cx, cy, cw_u, ch_u = card_rect or slot
        ox, oy = min(cx, x), min(cy, y)
        ow, oh = max(x + w, cx + cw_u) - ox, max(y + h, cy + ch_u) - oy
        union_p = ArgbPainter(ow, oh)
        if card_img is not None and card_rect is not None:
            union_p.image.alpha_composite(card_img, (card_rect[0] - ox, card_rect[1] - oy))
        sx_r, sy_r = x - ox, y - oy
        # Keep ink strictly at offsets 1..3 so edge (0), inner reference (4), and interior remain alpha=0
        union_p.rect(sx_r + 1, sy_r + 1, sx_r + w - 2, sy_r + h - 2, fill=None, outline=hint.color, outline_alpha=248, width=2)
        union_p.rect(sx_r + 3, sy_r + 3, sx_r + w - 4, sy_r + h - 4, fill=None, outline="#0C1416", outline_alpha=235, width=1)
        self._surface.present(union_p.image, x=ox, y=oy, global_alpha=255)

    def show(self, slot, hint, bounds):
        self.hide()
        if sys.platform != "win32":
            raise RuntimeError("아이템 테두리 표시는 Windows에서만 사용할 수 있습니다.")
        x, y, w, h = slot
        left, top, width, height = bounds
        if (w < 10 or h < 10 or x < left or y < top
                or x + w > left + width or y + h > top + height):
            return
        if self._use_argb and self._surface is not None:
            self._show_argb(slot, hint, bounds)
            return
        canvas = self.canvas
        canvas.delete("all")
        card = (
            self._draw_stamp(hint, slot, bounds)
            if self.skin == "stamp"
            else self._draw_card(hint, slot, bounds)
        )
        # Tk centers a 3 px stroke on the path. Keep ink at offsets 1..3
        # so a composited capture still sees the game's edge (0), inner
        # contrast reference (4) and bottom-right quantity pixels.
        canvas.create_rectangle(x + 2, y + 2, x + w - 3, y + h - 3,
                                outline=hint.color, width=3, tags="slot")
        canvas.create_rectangle(x + 3, y + 3, x + w - 4, y + h - 4, outline="#0c1416")
        # Allocate only the union of the card and slot, even across monitors.
        cx, cy, cw, ch = card or slot
        ox, oy = min(cx, x), min(cy, y)
        ow, oh = max(x + w, cx + cw) - ox, max(y + h, cy + ch) - oy
        canvas.move("all", -ox, -oy)

        user = self.api
        hwnd = user.GetAncestor(self.win.winfo_id(), 2)  # GA_ROOT, our own wrapper only
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        # WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
        required = 0x08000000 | 0x80000 | 0x80 | 0x20
        user.SetWindowLongW(hwnd, -20, user.GetWindowLongW(hwnd, -20) | required)
        if user.GetWindowLongW(hwnd, -20) & required != required:
            raise RuntimeError("클릭 통과를 설정할 수 없어 테두리를 숨겼습니다.")
        exclude_from_capture(user, hwnd)
        # HWND_TOPMOST, SWP_NOACTIVATE | SWP_SHOWWINDOW. Tk geometry strings
        # would treat a negative coordinate as a distance from the far edge.
        if not user.SetWindowPos(hwnd, -1, ox, oy, ow, oh, 0x10 | 0x40):
            raise ctypes.WinError(ctypes.get_last_error())

    def hide(self):
        if self._surface is not None:
            self._surface.hide()
        if self.win is not None:
            self.win.withdraw()

    def destroy(self):
        if self._surface is not None:
            self._surface.destroy()
            self._surface = None
        if self.win is not None:
            self.win.destroy()
