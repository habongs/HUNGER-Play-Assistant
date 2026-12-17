"""On-demand `]` key in-game map quest pin overlay with cursor-hover detail cards.

Strict EAC-safe & zero-FPS-impact design:
  - Strictly on-demand: ZERO background capture/OCR when hidden (0% CPU/FPS impact)
  - Triggered only when the user presses `]` (or the UI button) while the in-game map is open
  - Detects the square parchment map border `(mx, my, mw, mh)` at any resolution/scale
    and reads ONLY the top-left title cartouche via one fast OCR call
  - Renders click-through pins (`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WDA_EXCLUDEFROMCAPTURE`)
    and polls ONLY `GetCursorPos()` (0.05 ms) while open to show a detailed quest card when
    hovering a pin
  - Hides immediately on `]`, `Esc`, `F6`, focus loss, or character profile switch
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import math
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk
from typing import Any, Callable

from core import vision_ops as cv2

if cv2.HAS_NATIVE_VISION:
    import numpy as np
    HAS_CV2 = True
else:  # pragma: no cover
    cv2 = None  # type: ignore[assignment]
    np = None  # type: ignore[assignment]
    HAS_CV2 = False

from core.app_log import get_logger
from hover_border import _MASK, _window_api, exclude_from_capture
from quest_auto_sync import capture_window_region_bgr_fast
from quest_map_guide import (
    EXPEDITION_MAPS,
    PRECISION_LABELS,
    ResolvedMapPin,
    identify_map_id_from_text,
    resolve_map_quest_pins,
)
from core.win32_window import find_visible_game_window, get_active_window_bounds

_LOG = get_logger("map_overlay")


@dataclass(frozen=True)
class DetectedInGameMap:
    map_id: str
    map_rect: tuple[int, int, int, int]   # (mx, my, mw, mh) in client-frame coordinates
    title_raw: str
    elapsed_ms: float


def detect_ingame_map_rect(bgr) -> tuple[int, int, int, int] | None:
    """Detect the square parchment expedition map border `(mx, my, mw, mh)` in a BGR frame.

    Rejects portrait Journal parchment (`w/h < 0.78`) and dark inventory/combat screens.
    Works across FHD, QHD, ultrawide, windowed, and standalone square map PNGs.
    """
    if not HAS_CV2 or bgr is None or getattr(bgr, "size", 0) == 0:
        return None
    h, w = bgr.shape[:2]
    if h < 200 or w < 200:
        return None

    # Downscale to ~480px height for < 1.5 ms detection regardless of 1080p/1440p/4K
    scale = min(1.0, 480.0 / float(h))
    if scale < 0.99:
        small = cv2.resize(bgr, (int(round(w * scale)), int(round(h * scale))), interpolation=cv2.INTER_AREA)
    else:
        small = bgr
        scale = 1.0
    sh, sw = small.shape[:2]

    b = small[:, :, 0].astype(np.int16)
    g = small[:, :, 1].astype(np.int16)
    r = small[:, :, 2].astype(np.int16)
    # Warm parchment / parchment-gray paper tone (low saturation, high luminance)
    parch = (
        (r >= 118)
        & (g >= 112)
        & (b >= 96)
        & (np.abs(r - b) <= 52)
        & (r >= b - 14)
    ).astype(np.uint8) * 255

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    closed = cv2.morphologyEx(parch, cv2.MORPH_CLOSE, kernel)
    num_labels, labels, stats, _centroids = cv2.connectedComponentsWithStats(closed, connectivity=8)
    if num_labels <= 1:
        return None

    best_lbl = None
    best_rect = None
    best_area = 0
    min_h = int(sh * 0.42)
    for lbl in range(1, num_labels):
        rx = int(stats[lbl, cv2.CC_STAT_LEFT])
        ry = int(stats[lbl, cv2.CC_STAT_TOP])
        rw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        rh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        if rh < min_h or rw < min_h:
            continue
        aspect = rw / max(1.0, float(rh))
        # Expedition map is square (~1.0); portrait Journal parchment is ~0.45..0.78
        if not (0.86 <= aspect <= 1.18):
            continue
        fill_ratio = area / max(1.0, float(rw * rh))
        if fill_ratio < 0.58:
            continue
        if area > best_area:
            best_area = area
            best_lbl = lbl
            best_rect = (rx, ry, rw, rh)

    if best_rect is None or best_lbl is None:
        return None

    # Trim sparse edge protrusions (stray bright HUD icons / paper tears touching the border)
    # using row/column parchment occupancy >= 42% so pins stay tightly locked on the map frame.
    rx, ry, rw, rh = best_rect
    comp_mask = (labels[ry:ry + rh, rx:rx + rw] == best_lbl)
    row_cov = comp_mask.mean(axis=1)
    col_cov = comp_mask.mean(axis=0)
    good_rows = np.where(row_cov >= 0.42)[0]
    good_cols = np.where(col_cov >= 0.42)[0]
    if good_rows.size >= int(rh * 0.70) and good_cols.size >= int(rw * 0.70):
        tx0, tx1 = int(good_cols[0]), int(good_cols[-1]) + 1
        ty0, ty1 = int(good_rows[0]), int(good_rows[-1]) + 1
        tw_trim, th_trim = tx1 - tx0, ty1 - ty0
        if 0.88 <= (tw_trim / max(1.0, float(th_trim))) <= 1.15:
            rx, ry, rw, rh = rx + tx0, ry + ty0, tw_trim, th_trim

    mx = max(0, int(round(rx / scale)))
    my = max(0, int(round(ry / scale)))
    mw = min(w - mx, int(round(rw / scale)))
    mh = min(h - my, int(round(rh / scale)))
    return (mx, my, mw, mh)


def _ocr_map_banner(banner_bgr) -> str:
    """Run one fast Windows OCR read on the top-left map title cartouche (English + Korean)."""
    from win_ocr import recognize

    if banner_bgr is None or banner_bgr.size == 0:
        return ""
    img = cv2.resize(banner_bgr, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    border_val = tuple(int(v) for v in np.median(img[0], axis=0))
    img = cv2.copyMakeBorder(img, 12, 12, 16, 16, cv2.BORDER_CONSTANT, value=border_val)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tmp_path = Path(tf.name)
    try:
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return ""
        tmp_path.write_bytes(buf.tobytes())
        lines = recognize(path=tmp_path, language="en")
        text = " ".join(lines).strip()
        if identify_map_id_from_text(text):
            return text
        ko_lines = recognize(path=tmp_path, language="ko")
        ko_text = " ".join(ko_lines).strip()
        return ko_text or text
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def detect_ingame_map(
    bgr,
    *,
    ocr_fn: Callable[[Any], str] | None = None,
) -> DetectedInGameMap | None:
    """Detect the in-game expedition map rectangle and identify which map is currently displayed."""
    t0 = time.perf_counter()
    rect = detect_ingame_map_rect(bgr)
    if rect is None:
        return None
    mx, my, mw, mh = rect
    # Top-left title banner region ('JACQUES BRIDGE', 'SARLAT FARM', 'SOMBRE FOREST')
    bx0 = mx + int(round(mw * 0.015))
    by0 = my + int(round(mh * 0.015))
    bx1 = min(mx + mw, mx + int(round(mw * 0.40)))
    by1 = min(my + mh, my + int(round(mh * 0.115)))
    banner = bgr[by0:by1, bx0:bx1]

    reader = ocr_fn or _ocr_map_banner
    title_raw = (reader(banner) or "").strip()
    map_id = identify_map_id_from_text(title_raw)
    if map_id is None:
        return None
    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    return DetectedInGameMap(map_id=map_id, map_rect=rect, title_raw=title_raw, elapsed_ms=elapsed)


def declutter_pin_positions(
    raw_coords: list[tuple[int, int]],
    map_rect: tuple[int, int, int, int],
    *,
    min_dist: int = 28,
    spread_radius: int = 18,
) -> list[tuple[int, int]]:
    """Radially spread overlapping pins sitting on the same building so numbers never hide each other."""
    mx, my, mw, mh = map_rect
    n = len(raw_coords)
    if n <= 1:
        return list(raw_coords)
    visited = [False] * n
    out = list(raw_coords)
    md2 = min_dist * min_dist
    for i in range(n):
        if visited[i]:
            continue
        cluster = [i]
        visited[i] = True
        for j in range(i + 1, n):
            if visited[j]:
                continue
            dx = raw_coords[j][0] - raw_coords[i][0]
            dy = raw_coords[j][1] - raw_coords[i][1]
            if dx * dx + dy * dy < md2:
                cluster.append(j)
                visited[j] = True
        if len(cluster) > 1:
            cx = sum(raw_coords[k][0] for k in cluster) / len(cluster)
            cy = sum(raw_coords[k][1] for k in cluster) / len(cluster)
            rad = spread_radius + (3 if len(cluster) >= 4 else 0)
            for pos, k in enumerate(cluster):
                ang = -math.pi / 2.0 + (2.0 * math.pi * pos / len(cluster))
                nx = int(round(max(mx + 18, min(mx + mw - 18, cx + math.cos(ang) * rad))))
                ny = int(round(max(my + 36, min(my + mh - 18, cy + math.sin(ang) * rad))))
                out[k] = (nx, ny)
    return out


class MapQuestOverlayWindow:
    """Click-through transparent map pin overlay with interactive cursor-hover quest detail card."""

    def __init__(self, root: tk.Misc):
        self.root = root
        self.win = tk.Toplevel(root, bg=_MASK, takefocus=False)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.geometry("1x1")
        self.canvas = tk.Canvas(self.win, bg=_MASK, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)
        self._visible = False
        self._map_id: str = ""
        self._screen_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._pins: list[ResolvedMapPin] = []
        self._pin_coords: list[tuple[int, int]] = []  # Screen coordinates (px, py)
        self._other_counts: dict[str, int] = {}
        self._hovered_idx: int | None = None
        if sys.platform == "win32":
            self.api = _window_api()
            self.api.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            self.api.GetCursorPos.restype = wintypes.BOOL
            self.win.attributes("-transparentcolor", _MASK)
            self.win.update_idletasks()
        else:
            self.api = None

    @property
    def visible(self) -> bool:
        return self._visible

    def show_map_pins(
        self,
        map_id: str,
        map_screen_rect: tuple[int, int, int, int],
        pins: list[ResolvedMapPin],
        other_counts: dict[str, int],
    ) -> None:
        if sys.platform != "win32":
            raise RuntimeError("맵 퀘스트 오버레이는 Windows에서만 사용할 수 있습니다.")
        mx, my, mw, mh = map_screen_rect
        if mw < 120 or mh < 120:
            self.hide()
            return
        self._map_id = map_id
        self._screen_rect = map_screen_rect
        self._pins = list(pins)
        self._other_counts = dict(other_counts)
        self._hovered_idx = None
        self._raw_pin_coords = [
            (mx + int(round(p.nx * mw)), my + int(round(p.ny * mh)))
            for p in self._pins
        ]
        self._pin_coords = declutter_pin_positions(self._raw_pin_coords, map_screen_rect)
        self._redraw()

    def update_hover_point(self, cursor_xy: tuple[int, int]) -> int | None:
        """Update hovered pin index from cursor position; redraws ONLY when hovered pin changes."""
        if not self._visible:
            return None
        cx, cy = cursor_xy
        best_idx: int | None = None
        best_d2 = 26 * 26
        for idx, (px, py) in enumerate(self._pin_coords):
            d2 = (cx - px) ** 2 + (cy - py) ** 2
            if d2 <= best_d2:
                best_d2 = d2
                best_idx = idx
        if best_idx != self._hovered_idx:
            self._hovered_idx = best_idx
            self._redraw()
        return best_idx

    def _redraw(self) -> None:
        mx, my, mw, mh = self._screen_rect
        canvas = self.canvas
        canvas.delete("all")
        canvas.configure(width=mw, height=mh)

        # 1. Subtle map border frame + top-right header status pill
        canvas.create_rectangle(1, 1, mw - 2, mh - 2, outline="#53F291", width=2, tags="frame")
        info = EXPEDITION_MAPS.get(self._map_id)
        map_title = info.name_ko if info else self._map_id
        active_cnt = sum(1 for p in self._pins if p.is_active)
        if active_cnt > 0:
            hdr_text = f"[{map_title}] 진행 퀘스트 {active_cnt}곳 · 핀에 마우스 올리면 상세 설명 · ] / Esc 닫기"
            hdr_color = "#53F291"
        else:
            hdr_text = f"[{map_title}] 진행 중 없음 · 주요 참고 지점 {len(self._pins)}곳 (F9로 일지 동기화) · ] 닫기"
            hdr_color = "#FBBF24"
        if self._other_counts:
            others = ", ".join(
                f"{EXPEDITION_MAPS[k].name_ko} {v}" for k, v in self._other_counts.items() if k in EXPEDITION_MAPS
            )
            if others:
                hdr_text += f"  |  다른 맵: {others}"

        tid = canvas.create_text(
            mw - 18, 22, text=hdr_text, anchor="e", fill="#F4F9FB",
            font=("맑은 고딕", -12, "bold"), tags="hdr",
        )
        hb = canvas.bbox(tid) or (mw - 380, 10, mw - 12, 34)
        canvas.create_rectangle(
            hb[0] - 12, hb[1] - 5, hb[2] + 10, hb[3] + 5,
            fill="#111E24", outline=hdr_color, width=1, tags="hdr_bg",
        )
        canvas.tag_raise(tid)

        # 2. Draw all pins (with crisp connector tick back to true landmark when radially de-cluttered)
        for idx, (pin, (spx, spy), (rpx, rpy)) in enumerate(
            zip(self._pins, self._pin_coords, getattr(self, "_raw_pin_coords", self._pin_coords))
        ):
            rx = spx - mx
            ry = spy - my
            tx = rpx - mx
            ty = rpy - my
            is_hov = (idx == self._hovered_idx)
            color = "#FBBF24" if pin.precision == "user_bookmark" else ("#53F291" if pin.is_active else "#53B4FF")
            if (rx - tx) ** 2 + (ry - ty) ** 2 > 9:
                canvas.create_line(tx, ty, rx, ry, fill=color, width=1, dash=(2, 2), tags="pin")
                canvas.create_oval(tx - 3, ty - 3, tx + 3, ty + 3, fill=color, outline="#111E24", width=1, tags="pin")
            rad = 13 if is_hov else (11 if pin.is_active else 9)
            if is_hov:
                canvas.create_oval(
                    rx - rad - 4, ry - rad - 4, rx + rad + 4, ry + rad + 4,
                    outline="#FFFFFF", width=2, tags="pin",
                )
            canvas.create_oval(
                rx - rad, ry - rad, rx + rad, ry + rad,
                fill="#111E24", outline=color, width=2, tags="pin",
            )
            canvas.create_text(
                rx, ry, text=str(idx + 1), fill=color,
                font=("맑은 고딕", -11, "bold"), tags="pin",
            )
            # Short pin label beside the marker
            short_lbl = pin.title_ko[:16]
            lbl_x = rx + rad + 5
            anchor = "w"
            if lbl_x + 120 > mw:
                lbl_x = rx - rad - 5
                anchor = "e"
            lt = canvas.create_text(
                lbl_x, ry, text=short_lbl, anchor=anchor, fill="#F4F9FB",
                font=("맑은 고딕", -11, "bold" if pin.is_active else "normal"), tags="pin_lbl",
            )
            lb = canvas.bbox(lt)
            if lb:
                canvas.create_rectangle(
                    lb[0] - 4, lb[1] - 2, lb[2] + 4, lb[3] + 2,
                    fill="#0E191E", outline=color, width=1, tags="pin_bg",
                )
                canvas.tag_raise(lt)

        # 3. Draw rich hover detail card for the hovered pin (on top of all pins!)
        if self._hovered_idx is not None and 0 <= self._hovered_idx < len(self._pins):
            self._draw_detail_card(canvas, self._hovered_idx, mw, mh, mx, my)

        user = self.api
        hwnd = user.GetAncestor(self.win.winfo_id(), 2)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        required = 0x08000000 | 0x80000 | 0x80 | 0x20
        user.SetWindowLongW(hwnd, -20, user.GetWindowLongW(hwnd, -20) | required)
        if user.GetWindowLongW(hwnd, -20) & required != required:
            self.hide()
            raise RuntimeError("클릭 통과 스타일을 적용할 수 없어 맵 퀘스트 오버레이를 숨겼습니다.")
        exclude_from_capture(user, hwnd)
        if not user.SetWindowPos(hwnd, -1, mx, my, mw, mh, 0x10 | 0x40):
            raise ctypes.WinError(ctypes.get_last_error())
        self._visible = True

    def _draw_detail_card(self, canvas: tk.Canvas, idx: int, mw: int, mh: int, mx: int, my: int) -> None:
        pin = self._pins[idx]
        spx, spy = self._pin_coords[idx]
        rx, ry = spx - mx, spy - my
        accent = "#53F291" if pin.is_active else "#FBBF24"
        prec_ko = PRECISION_LABELS.get(pin.precision, "참고")
        status_ko = "진행 중" if pin.is_active else "참고 퀘스트"

        card_w = min(410, max(300, mw - 40))
        pad = 12
        wrap = card_w - pad * 2 - 4

        lines_spec: list[tuple[str, tuple, str]] = [
            (f"{idx + 1}. {pin.title_ko}  ({pin.title_en})", ("맑은 고딕", -13, "bold"), "#FFFFFF"),
            (f"의뢰인: {pin.giver or '-'}  ·  {status_ko}  ·  {prec_ko}", ("맑은 고딕", -11, "bold"), accent),
            (f"지점: {pin.landmark_ko}" + (f" ({pin.landmark_en})" if pin.landmark_en else ""), ("맑은 고딕", -11, "bold"), "#7DD3FC"),
            (pin.summary_ko, ("맑은 고딕", -11), "#E6F0F3"),
        ]
        if pin.stock_lines:
            lines_spec.append(("필요 아이템 · 현재 캐릭터 보유량:", ("맑은 고딕", -11, "bold"), "#FBBF24"))
            for sl in pin.stock_lines:
                lines_spec.append((sl, ("맑은 고딕", -11), "#D8E7EC"))
        lines_spec.append((pin.source_note, ("맑은 고딕", -10), "#8FA5AD"))

        # Measure height off-canvas at (0, 0) first
        items = []
        cy = pad
        for txt, font, fg in lines_spec:
            it = canvas.create_text(
                pad + 4, cy, text=txt, anchor="nw", width=wrap, fill=fg, font=font, tags="card_txt",
            )
            bb = canvas.bbox(it) or (pad, cy, pad + wrap, cy + 16)
            cy = bb[3] + 5
            items.append(it)
        card_h = cy + pad - 2

        # Place card beside the pin without going outside the map bounds
        cx = rx + 22 if (rx + 22 + card_w <= mw - 8) else max(8, rx - 22 - card_w)
        cy_top = max(46, min(ry - card_h // 3, mh - card_h - 8))

        bg = canvas.create_rectangle(
            cx, cy_top, cx + card_w, cy_top + card_h,
            fill="#101D23", outline=accent, width=1, tags="card_bg",
        )
        bar = canvas.create_rectangle(
            cx, cy_top, cx + 5, cy_top + card_h,
            fill=accent, outline="", tags="card_bg",
        )
        for it in items:
            canvas.move(it, cx, cy_top)
            canvas.tag_raise(it)
        canvas.tag_raise(bg)
        canvas.tag_raise(bar)
        for it in items:
            canvas.tag_raise(it)

    def hide(self) -> None:
        self._visible = False
        self._hovered_idx = None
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


class MapQuestOverlayController:
    """On-demand `]` key controller coordinating worker detection and 80ms cursor-only hover."""

    def __init__(
        self,
        app,
        status: Callable[[str], None],
        toast: Callable[..., None],
    ):
        self.app = app
        self.status = status
        self.toast = toast
        self.overlay: MapQuestOverlayWindow | None = None
        self._busy = False
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._poll_job: str | None = None
        self._hover_job: str | None = None
        self._target_hwnd: int = 0
        self._bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._epoch: int = -1

    @property
    def visible(self) -> bool:
        return bool(self.overlay and self.overlay.visible)

    def toggle(self, *, target=None, allow_visible: bool = False) -> None:
        if self.visible:
            self.hide("맵 퀘스트 오버레이를 숨겼습니다 (] 키로 다시 표시).")
            return
        if self._busy or not HAS_CV2 or sys.platform != "win32":
            return
        self._busy = True
        epoch = getattr(self.app.s, "profile_epoch", 0)
        self._epoch = epoch
        win_info = get_active_window_bounds(target)
        require_fg = True
        if win_info is None and allow_visible:
            vis = find_visible_game_window(target)
            if vis is not None and not vis[2]:
                win_info = (vis[0], vis[1])
                require_fg = False
        if win_info is None:
            self._busy = False
            msg = "HUNGER 창에서 인게임 지도를 연 뒤 ] 키를 누르세요."
            self.status(msg)
            self.toast(f"[]] {msg}", color="#FBBF24")
            return
        hwnd, bounds = win_info
        self._target_hwnd = hwnd
        self._bounds = bounds
        self.status("인게임 지도 테두리와 맵 종류를 판별하는 중...")
        self.toast("[]] 인게임 지도 퀘스트 위치 탐색 중...", bounds=bounds, color="#53B4FF", duration_ms=1800)

        def worker():
            try:
                bgr = capture_window_region_bgr_fast(bounds, expected_hwnd=hwnd, require_foreground=require_fg)
                if bgr is None:
                    self._queue.put(("msg", "캡처 중 게임 창 상태가 바뀌어 중단했습니다.", epoch))
                    return
                detected = detect_ingame_map(bgr)
                if detected is None:
                    self._queue.put(
                        ("msg", "현재 화면에서 원정 지도를 찾지 못했습니다. 지도를 켠 상태에서 ] 키를 누르세요.", epoch)
                    )
                    return
                self._queue.put(("ok", detected, epoch))
            except Exception as exc:
                _LOG.exception("Map overlay detection worker failed")
                self._queue.put(("err", exc, epoch))

        threading.Thread(target=worker, daemon=True, name="MapOverlayDetectWorker").start()
        self._poll_job = self.app.root.after(80, self._poll_detect)

    def _poll_detect(self) -> None:
        self._poll_job = None
        try:
            kind, payload, epoch = self._queue.get_nowait()
        except queue.Empty:
            if self._busy:
                self._poll_job = self.app.root.after(80, self._poll_detect)
            return
        self._busy = False
        if epoch != getattr(self.app.s, "profile_epoch", 0):
            return
        if kind == "err":
            self.status(f"맵 퀘스트 오버레이 오류 · {payload}")
            self.toast(f"[]] 맵 판별 오류: {payload}", bounds=self._bounds, color="#FF6068")
            return
        if kind == "msg":
            self.status(str(payload))
            self.toast(f"[]] {payload}", bounds=self._bounds, color="#FBBF24")
            return

        detected: DetectedInGameMap = payload
        pins, other_counts = resolve_map_quest_pins(self.app.s, detected.map_id)
        ox, oy, _bw, _bh = self._bounds
        mx, my, mw, mh = detected.map_rect
        map_screen_rect = (ox + mx, oy + my, mw, mh)

        if self.overlay is None:
            self.overlay = MapQuestOverlayWindow(self.app.root)
        self.overlay.show_map_pins(detected.map_id, map_screen_rect, pins, other_counts)
        info = EXPEDITION_MAPS.get(detected.map_id)
        mname = info.name_ko if info else detected.map_id
        act_cnt = sum(1 for p in pins if p.is_active)
        _LOG.info(
            "Map quest overlay shown: map=%s rect=%s active_pins=%d total_pins=%d (%.1fms)",
            detected.map_id, detected.map_rect, act_cnt, len(pins), detected.elapsed_ms,
        )
        self.status(
            f"맵 퀘스트 표시 중 [{mname}] · 진행 {act_cnt}곳 (전체 {len(pins)}곳) · "
            f"핀에 마우스 올리면 상세 공략 · ] 또는 Esc로 숨김"
        )
        self._schedule_hover_poll()

    def _schedule_hover_poll(self) -> None:
        if self._hover_job is not None:
            try:
                self.app.root.after_cancel(self._hover_job)
            except tk.TclError:
                pass
            self._hover_job = None
        if not self.visible:
            return
        self._hover_job = self.app.root.after(80, self._tick_hover)

    def _tick_hover(self) -> None:
        self._hover_job = None
        if not self.visible or self.overlay is None or self.overlay.api is None:
            return
        # Hide immediately if user switched away from HUNGER or changed character profile
        if self._epoch != getattr(self.app.s, "profile_epoch", 0):
            self.hide()
            return
        user = self.overlay.api
        try:
            user.GetForegroundWindow.restype = wintypes.HWND
            fg = int(user.GetForegroundWindow() or 0)
            if self._target_hwnd and fg != self._target_hwnd:
                self.hide()
                return
            pt = wintypes.POINT()
            if user.GetCursorPos(ctypes.byref(pt)):
                self.overlay.update_hover_point((int(pt.x), int(pt.y)))
        except Exception:
            pass
        self._schedule_hover_poll()

    def hide(self, reason: str | None = None) -> None:
        self._busy = False
        if self._poll_job is not None:
            try:
                self.app.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        if self._hover_job is not None:
            try:
                self.app.root.after_cancel(self._hover_job)
            except tk.TclError:
                pass
            self._hover_job = None
        if self.overlay:
            self.overlay.hide()
        if reason:
            self.status(reason)

    def destroy(self) -> None:
        self.hide()
        if self.overlay:
            self.overlay.destroy()
            self.overlay = None
