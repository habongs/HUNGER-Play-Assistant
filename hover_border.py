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
    return user


class Border:
    """Call on the Tk thread with absolute physical screen coordinates."""

    def __init__(self, root):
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

    def _draw_card(self, hint, slot, bounds):
        canvas = self.canvas
        width = min(bounds[2] - 30, 390)
        if width < 110:
            return None
        y = 9
        for text, font, fg in (
            (hint.title, ("맑은 고딕", -16, "bold"), "#f4faf7"),
            (hint.detail, ("맑은 고딕", -14), "#d3dfdf"),
        ):
            line = canvas.create_text(15, y, anchor="nw", text=text, fill=fg, font=font,
                                      width=width, tags="card")
            y = canvas.bbox(line)[3] + 3
        _, _, end_x, end_y = canvas.bbox("card")
        cw, ch = end_x + 12, end_y + 10
        pos = _card_position(slot, bounds, (cw, ch))
        if pos is None:
            canvas.delete("card")
            return None
        panel = canvas.create_rectangle(0, 0, cw - 1, ch - 1, fill=_CARD, outline="#42565c",
                                        tags="card")
        canvas.tag_lower(panel)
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
        # HWND_TOPMOST, SWP_NOACTIVATE | SWP_SHOWWINDOW. Tk geometry strings
        # would treat a negative coordinate as a distance from the far edge.
        if not user.SetWindowPos(hwnd, -1, ox, oy, ow, oh, 0x10 | 0x40):
            raise ctypes.WinError(ctypes.get_last_error())

    def hide(self):
        self.win.withdraw()

    def destroy(self):
        self.win.destroy()
