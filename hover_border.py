"""A small click-through Tk overlay for a single recognized inventory slot."""

import ctypes
from ctypes import wintypes
import sys
import tkinter as tk


_MASK = "#ff00ff"
_CARD = "#132126"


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
    """Hide our own overlay window from BitBlt/screen capture (WDA_EXCLUDEFROMCAPTURE = 0x11).

    Prevents self-capture feedback loops, tooltip OCR pollution, and DWM flicker while
    remaining 100% visible to the user on screen (Windows 10 2004+ / Windows 11).
    """
    if not hwnd:
        return False
    try:
        return bool(user.SetWindowDisplayAffinity(hwnd, 0x11))
    except Exception:
        return False


class Border:
    """Call on the Tk thread with absolute physical screen coordinates."""

    def __init__(self, root, *, compact: bool = True):
        self.compact = bool(compact)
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

    def _line_style(self, text: str, hint_color: str) -> tuple[tuple, str]:
        """Choose semantic font & color per hover-card line for instant peripheral readability."""
        t = text.strip()
        if t.startswith("교체 추천"):
            return ("맑은 고딕", -14, "bold"), "#34D399"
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
        # 1. Always preserve swap advice, active quest, future quest, or personal target first
        priority_prefixes = ("교체 추천", "퀘스트:", "퀘스트 연결 확인", "미래 퀘스트", "개인 목표")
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

    def show(self, slot, hint, bounds):
        self.hide()
        if sys.platform != "win32":
            raise RuntimeError("아이템 테두리 표시는 Windows에서만 사용할 수 있습니다.")
        x, y, w, h = slot
        left, top, width, height = bounds
        if (w < 10 or h < 10 or x < left or y < top
                or x + w > left + width or y + h > top + height):
            return
        canvas = self.canvas
        canvas.delete("all")
        card = self._draw_card(hint, slot, bounds)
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
        self.win.withdraw()

    def destroy(self):
        self.win.destroy()
