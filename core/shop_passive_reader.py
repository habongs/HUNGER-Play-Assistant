"""Zero-action passive Shop multiplier & restock countdown tracker (v3.2+).

Design principles (EAC-safe, zero-stutter, zero-UI-thread-blocking):
1. Triggered passively ONLY when the player already pauses on an item during a shop/stash hover.
2. Worker thread touches ONLY pixels (two micro-crops: top-left merchant header & 30px coin row
   below the hovered slot) and pushes parsed observations into a lock-free queue.
3. All SQLite writes (`HA_quotes` via `Economy.record_price`) happen strictly on the main/API thread
   via `drain_to_store(store)`.
4. Pure clock check `check_due_restock_alerts()` fires a one-time click-through toast 3 minutes
   (`180s`) before a high-multiplier (`>= 1.05x`) vendor restocks/rotates.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import queue
import re
import tempfile
import threading
import time
from typing import Any, Callable

import numpy as np
from PIL import Image

from core.app_log import get_logger
from core.currency import format_currency
from core.game_spec import get_active_game_spec
from economy import Economy

_LOG = get_logger("shop_passive")

SHOP_HIGH_MULTIPLIER_THRESHOLD = 1.05
SHOP_RESTOCK_ALERT_LEAD_SEC = 180  # 3 minutes before restock

# Canonical HUNGER merchants & profession vendors (Korean + English aliases)
VENDOR_ALIAS_PAIRS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("피로", ("피로", "piro")),
    ("엘로이즈", ("엘로이즈", "엘루아즈", "eloise")),
    ("루이", ("루이", "louis")),
    ("레이노", ("레이노", "레노", "reynauld")),
    ("스위트 씨", ("스위트 씨", "스위트씨", "미스터 스위트", "mr. sweet", "mr sweet", "mrsweet")),
    ("복식 제작자", ("복식 제작자", "복식제작자", "장비 장인", "outfitter")),
    ("의사", ("의사", "의무관", "physician")),
    ("요리사", ("요리사", "조리사", "cook")),
    ("장인", ("장인", "기술자", "artificer")),
    ("야금술사", ("야금술사", "금속 공예가", "metallurgist")),
    ("총기 장인", ("총기 장인", "총기장인", "gunsmith")),
    ("수집가", ("수집가", "수색꾼", "스캐빈저", "scavenger")),
    ("박물학자", ("박물학자", "자연학자", "naturalist")),
    ("보존가", ("보존가", "복원가", "conservator")),
    ("상인", ("상인", "거래상", "merchant", "trader", "vendor")),
)

_SHOP_HEADER_KEYWORDS = (
    "새 물품 입고",
    "물품 입고",
    "새물품",
    "입고...",
    "new wares",
    "wares in",
    "restock",
)
_REPUTATION_KEYWORDS = ("평판", "중립", "우호", "신뢰", "reputation", "neutral")

# Handles standard Korean/English timers AND serif-font WinRT OCR quirks like '0尺간4분 25초'
_TIMER_HMS_KO_RE = re.compile(
    r"(?:(?P<h>\d{1,2})\s*(?:시간|시\s*간|尺간|시))?\s*"
    r"(?:(?P<m>\d{1,2})\s*분)?\s*"
    r"(?:(?P<s>\d{1,2})\s*초)?"
)
_TIMER_HMS_EN_RE = re.compile(
    r"(?:(?P<h>\d{1,2})\s*h(?:ours?|r)?\b)?\s*"
    r"(?:(?P<m>\d{1,2})\s*m(?:in(?:utes?)?)?\b)?\s*"
    r"(?:(?P<s>\d{1,2})\s*s(?:ec(?:onds?)?)?\b)?",
    re.IGNORECASE,
)
_TIMER_COLON_RE = re.compile(r"\b(?:(?P<h>\d{1,2}):)?(?P<m>\d{1,2}):(?P<s>\d{2})\b")


def format_remaining_short(seconds: int | float | None) -> str:
    """Format remaining restock seconds concisely in Korean (e.g. '4분 25초', '1시간 12분')."""
    if seconds is None:
        return ""
    sec = max(0, int(round(float(seconds))))
    if sec <= 0:
        return "갱신됨"
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}시간 {m}분" if m > 0 else f"{h}시간"
    if m > 0:
        return f"{m}분 {s}초" if (m < 5 and s > 0) else f"{m}분"
    return f"{s}초"


def parse_restock_timer_seconds(text: str) -> int | None:
    """Parse HUNGER merchant restock timer text into total remaining seconds."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return None
    # Normalize common serif-font OCR confusions right next to time units
    norm_txt = (
        raw.replace("尺간", "시간")
        .replace("시 간", "시간")
        .replace("O시간", "0시간")
        .replace("o시간", "0시간")
        .replace("ㅇ시간", "0시간")
    )

    m_col = _TIMER_COLON_RE.search(norm_txt)
    if m_col:
        h = int(m_col.group("h") or 0)
        m = int(m_col.group("m") or 0)
        s = int(m_col.group("s") or 0)
        tot = h * 3600 + m * 60 + s
        if 1 <= tot <= 86400:
            return tot

    # Require at least one explicit time unit token ('시간', '분', '초') for Korean match
    if any(u in norm_txt for u in ("시간", "분", "초")):
        best_tot = 0
        for m_ko in _TIMER_HMS_KO_RE.finditer(norm_txt):
            hs, ms, ss = m_ko.group("h"), m_ko.group("m"), m_ko.group("s")
            if not (hs or ms or ss):
                continue
            tot = int(hs or 0) * 3600 + int(ms or 0) * 60 + int(ss or 0)
            if tot > best_tot:
                best_tot = tot
        if 1 <= best_tot <= 86400:
            return best_tot

    if re.search(r"\d\s*[hms]\b", norm_txt, re.IGNORECASE):
        best_en = 0
        for m_en in _TIMER_HMS_EN_RE.finditer(norm_txt):
            hs, ms, ss = m_en.group("h"), m_en.group("m"), m_en.group("s")
            if not (hs or ms or ss):
                continue
            tot = int(hs or 0) * 3600 + int(ms or 0) * 60 + int(ss or 0)
            if tot > best_en:
                best_en = tot
        if 1 <= best_en <= 86400:
            return best_en

    return None


def parse_shop_header_lines(lines: list[str] | tuple[str, ...]) -> tuple[str | None, int | None, bool]:
    """Extract ``(vendor_name, restock_seconds, is_shop_header)`` from top-left shop header OCR lines."""
    cleaned = [" ".join(str(ln or "").split()) for ln in (lines or ()) if str(ln or "").strip()]
    if not cleaned:
        return None, None, False
    joined = " \n ".join(cleaned)
    low = joined.lower()

    restock_sec: int | None = None
    for ln in cleaned:
        t = parse_restock_timer_seconds(ln)
        if t is not None:
            restock_sec = t
            break
    if restock_sec is None:
        restock_sec = parse_restock_timer_seconds(joined)

    has_shop_kw = any(kw in low for kw in _SHOP_HEADER_KEYWORDS)
    has_rep_kw = any(kw in low for kw in _REPUTATION_KEYWORDS)

    matched_vendor: str | None = None
    # Prefer specific named NPCs/professions before generic '상인'
    for canon_name, aliases in VENDOR_ALIAS_PAIRS:
        for alias in aliases:
            if alias.lower() in low:
                matched_vendor = canon_name
                break
        if matched_vendor is not None:
            break

    is_shop = bool(
        has_shop_kw
        or (restock_sec is not None and (matched_vendor is not None or has_rep_kw))
        or (matched_vendor is not None and has_rep_kw)
    )
    if is_shop and matched_vendor is None:
        matched_vendor = "상인"
    return (matched_vendor if is_shop else None), (restock_sec if is_shop else None), is_shop


def parse_slot_coin_price(text: str, *, dominant_tone: str = "auto") -> int | None:
    """Parse HUNGER coin digits printed below a shop slot into base copper units.

    HUNGER currency hierarchy: ``1 금 = 100 은 = 10,000 동``, ``1 은 = 100 동``.
    Examples:
      - ``"2 90"`` -> ``290`` (2 silver 90 copper)
      - ``"5 55"`` -> ``555`` (5 silver 55 copper)
      - ``"1 05 50"`` -> ``10550`` (1 gold 5 silver 50 copper)
      - ``"85"`` -> ``85`` (or ``8500`` if ``dominant_tone == 'silver'``, ``850000`` if ``'gold'``)
    """
    raw = str(text or "").strip()
    if not raw:
        return None
    nums = [int(tok) for tok in re.findall(r"\d{1,4}", raw)]
    if not nums:
        return None
    if len(nums) >= 3:
        g, s, c = nums[0], nums[1], nums[2]
        if 0 <= s <= 99 and 0 <= c <= 99:
            val = g * 10000 + s * 100 + c
            return val if val > 0 else None
    if len(nums) == 2:
        a, b = nums[0], nums[1]
        if 0 <= b <= 99:
            if dominant_tone == "gold_silver":
                val = a * 10000 + b * 100
            else:
                val = a * 100 + b
            return val if val > 0 else None
    n = nums[0]
    if n <= 0:
        return None
    if dominant_tone == "gold":
        return n * 10000
    if dominant_tone == "silver":
        return n * 100
    return n


def detect_coin_strip_presence_and_tone(strip_bgr: np.ndarray) -> tuple[bool, str]:
    """Fast <0.2ms visual gate checking whether a 30px strip below a slot contains HUNGER coin digits."""
    if strip_bgr is None or strip_bgr.ndim != 3 or strip_bgr.shape[0] < 10 or strip_bgr.shape[1] < 24:
        return False, "none"
    b = strip_bgr[:, :, 0].astype(np.int16)
    g = strip_bgr[:, :, 1].astype(np.int16)
    r = strip_bgr[:, :, 2].astype(np.int16)
    mx = np.maximum(np.maximum(r, g), b)

    # Background must be dark shop backdrop (reject bright parchment or overlapping tooltip)
    if float(np.median(mx)) > 52.0:
        return False, "none"

    ink_mask = mx >= 92
    ink_count = int(np.count_nonzero(ink_mask))
    total_px = int(mx.size)
    if ink_count < 10 or ink_count > int(total_px * 0.30):
        return False, "none"

    # Classify dominant ink hue (copper-orange vs gold vs silver-white)
    rb_diff = r[ink_mask] - b[ink_mask]
    gb_diff = g[ink_mask] - b[ink_mask]
    warm_mask = rb_diff >= 30
    warm_count = int(np.count_nonzero(warm_mask))
    neutral_count = int(np.count_nonzero(np.abs(rb_diff) < 24))

    if warm_count >= 5 and neutral_count >= 5:
        return True, "mixed"
    if warm_count >= 5:
        mean_rb = float(np.mean(rb_diff[warm_mask]))
        mean_gb = float(np.mean(gb_diff[warm_mask]))
        # Gold (#E5C158) has high G-B relative to R-B; Copper (#C97A4B) has much lower G-B
        if mean_gb >= 0.62 * mean_rb and mean_gb >= 32.0:
            return True, "gold"
        return True, "copper"
    if neutral_count >= 8:
        return True, "silver"
    return False, "none"


def normalize_observed_unit_price(
    observed_copper: int | None,
    base_price: int | None,
    stack_qty: int | None = None,
    *,
    min_ratio: float = 0.25,
    max_ratio: float = 2.50,
) -> tuple[int, float] | None:
    """Resolve single-unit buyback price & multiplier while rejecting stack-total or buy-markup outliers."""
    if not observed_copper or observed_copper <= 0 or not base_price or base_price <= 0:
        return None
    obs = int(observed_copper)
    base = int(base_price)
    candidates: list[int] = [obs]
    if isinstance(stack_qty, int) and stack_qty > 1:
        div_unit = int(round(obs / float(stack_qty)))
        if div_unit > 0 and div_unit not in candidates:
            candidates.append(div_unit)

    valid: list[tuple[float, int, float]] = []
    for unit in candidates:
        ratio = unit / float(base)
        if min_ratio <= ratio <= max_ratio:
            # Prefer the interpretation closest to 1.0x when both fall inside [min_ratio, max_ratio]
            valid.append((abs(ratio - 1.0), unit, round(ratio, 2)))
    if not valid:
        return None
    valid.sort(key=lambda t: t[0])
    _, best_unit, best_mult = valid[0]
    return best_unit, best_mult


def _default_ocr_bgr(bgr_crop: np.ndarray, *, digits_only: bool = False) -> list[str]:
    """Warm/lightweight OCR helper for micro-crops (runs only on background worker thread)."""
    if bgr_crop is None or bgr_crop.size == 0:
        return []
    import sys
    import win_ocr

    if digits_only:
        mx = bgr_crop.max(axis=2) if bgr_crop.ndim == 3 else bgr_crop
        bw = np.where(mx > 85, 0, 255).astype(np.uint8)
        pad = np.pad(bw, 20, constant_values=255)
        im = Image.fromarray(pad).resize(
            (pad.shape[1] * 3, pad.shape[0] * 3), Image.Resampling.BILINEAR
        )
        if sys.platform == "win32":
            try:
                return list(win_ocr.recognize_bgr_warm(np.asarray(im, dtype=np.uint8), language="en", want_boxes=False) or [])
            except Exception:
                pass
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "digits.png"
            im.save(p)
            return list(win_ocr.recognize(path=p, language="en", tooltip=False) or [])

    if sys.platform == "win32":
        try:
            return list(win_ocr.recognize_bgr_warm(bgr_crop, language="auto", want_boxes=False) or [])
        except Exception:
            pass
    rgb = bgr_crop[:, :, ::-1]
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "hdr.png"
        Image.fromarray(rgb).save(p)
        return list(win_ocr.recognize(path=p, language="auto", tooltip=False) or [])


@dataclass
class ShopVendorSnapshot:
    vendor_name: str
    latest_multiplier: float | None = None
    best_multiplier: float | None = None
    sample_count: int = 0
    restock_deadline_mono: float | None = None
    last_seen_mono: float = 0.0
    last_seen_iso: str = ""
    alerted_for_deadline: bool = False

    def remaining_seconds(self, now: float | None = None) -> int | None:
        if self.restock_deadline_mono is None:
            return None
        cur = time.monotonic() if now is None else float(now)
        rem = int(round(self.restock_deadline_mono - cur))
        return max(0, rem)


class ShopPassiveTracker:
    """Thread-safe passive tracker for live HUNGER vendor multipliers & restock timers."""

    def __init__(self, *, ocr_fn: Callable[..., list[str]] | None = None):
        self._lock = threading.RLock()
        self._ocr_fn = ocr_fn or _default_ocr_bgr
        self._vendors: dict[str, ShopVendorSnapshot] = {}
        self._active_vendor: str | None = None
        self._last_header_probe_mono: float = -999.0
        self._last_not_shop_mono: float = -999.0
        self._last_slot_probe_mono: float = -999.0
        self._probe_busy: bool = False
        self._pending_commits: queue.SimpleQueue = queue.SimpleQueue()

    def reset(self) -> None:
        with self._lock:
            self._vendors.clear()
            self._active_vendor = None
            self._last_header_probe_mono = -999.0
            self._last_not_shop_mono = -999.0
            self._last_slot_probe_mono = -999.0
            self._probe_busy = False
            while not self._pending_commits.empty():
                try:
                    self._pending_commits.get_nowait()
                except queue.Empty:
                    break

    def _upsert_vendor_locked(
        self,
        vendor_name: str,
        *,
        multiplier: float | None = None,
        restock_sec: int | None = None,
        now: float | None = None,
    ) -> ShopVendorSnapshot:
        cur = time.monotonic() if now is None else float(now)
        vname = str(vendor_name or "상인").strip() or "상인"
        snap = self._vendors.get(vname)
        if snap is None:
            snap = ShopVendorSnapshot(vendor_name=vname)
            self._vendors[vname] = snap
        snap.last_seen_mono = cur
        snap.last_seen_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if multiplier is not None and multiplier > 0:
            snap.latest_multiplier = round(float(multiplier), 2)
            snap.best_multiplier = (
                snap.latest_multiplier
                if snap.best_multiplier is None
                else max(snap.best_multiplier, snap.latest_multiplier)
            )
            snap.sample_count += 1
        if restock_sec is not None and restock_sec > 0:
            new_deadline = cur + float(restock_sec)
            # If the deadline jumped forward by >90s, a new restock cycle started -> re-arm 3-min alert!
            if snap.restock_deadline_mono is not None and (new_deadline - snap.restock_deadline_mono) > 90.0:
                snap.alerted_for_deadline = False
            snap.restock_deadline_mono = new_deadline
        self._active_vendor = vname
        return snap

    def record_observation(
        self,
        store,
        *,
        vendor_name: str,
        restock_sec: int | None = None,
        item_id: str | None = None,
        unit_price: int | None = None,
        base_price: int | None = None,
        now: float | None = None,
    ) -> ShopVendorSnapshot:
        """Directly record a shop observation on the caller's thread (safe for main/API/tests)."""
        mult: float | None = None
        if unit_price is not None and unit_price > 0 and base_price is not None and base_price > 0:
            mult = round(float(unit_price) / float(base_price), 2)
        with self._lock:
            snap = self._upsert_vendor_locked(
                vendor_name, multiplier=mult, restock_sec=restock_sec, now=now
            )
        if store is not None and item_id and unit_price is not None and unit_price > 0:
            try:
                Economy(store).record_price(item_id, snap.vendor_name, int(unit_price))
                if hasattr(store, "invalidate_caches"):
                    store.invalidate_caches()
            except Exception as exc:
                _LOG.debug("Passive shop quote record skipped: %s", exc)
        return snap

    def drain_to_store(self, store, *, now: float | None = None) -> int:
        """Commit queued background pixel observations into SQLite on the main/Tk thread."""
        applied = 0
        while True:
            try:
                pkt = self._pending_commits.get_nowait()
            except queue.Empty:
                break
            self.record_observation(
                store,
                vendor_name=pkt["vendor_name"],
                restock_sec=pkt.get("restock_sec"),
                item_id=pkt.get("item_id"),
                unit_price=pkt.get("unit_price"),
                base_price=pkt.get("base_price"),
                now=pkt.get("mono", now),
            )
            applied += 1
        return applied

    def schedule_hover_probe(
        self,
        *,
        hwnd: int | None,
        bounds: tuple[int, int, int, int] | None,
        slot: tuple[int, int, int, int] | None,
        item_id: str,
        base_price: int | None,
        stack_qty: int | None = None,
        screen_type: str = "unknown",
        capture_fn: Callable[..., np.ndarray | None] | None = None,
    ) -> bool:
        """Launch a non-blocking background micro-probe if the hover may be inside a shop."""
        if not hwnd or int(hwnd) <= 0 or not bounds or not slot:
            return False
        if screen_type in ("bag", "standalone_bag", "field_container", "weapon_locker"):
            return False
        now = time.monotonic()
        with self._lock:
            if self._probe_busy:
                return False
            if (now - self._last_slot_probe_mono) < 1.25:
                return False
            if screen_type != "shop" and (now - self._last_not_shop_mono) < 5.0:
                return False
            self._probe_busy = True
            self._last_slot_probe_mono = now
            need_header = (self._active_vendor is None) or ((now - self._last_header_probe_mono) >= 10.0)
            cached_vendor = self._active_vendor

        left, top, width, height = (int(v) for v in bounds)
        sx, sy, sw, sh = (int(v) for v in slot)
        is_player_sell_side = (sx + sw // 2) >= (left + int(width * 0.46))

        def worker():
            try:
                cap = capture_fn
                if cap is None:
                    from quest_auto_sync import capture_window_region_bgr_fast

                    cap = capture_window_region_bgr_fast

                strip_h = max(16, min(48, int(round(sh * 0.36))))
                strip_rect = (
                    max(left, sx - 6),
                    sy + sh,
                    min(left + width, sx + sw + 6) - max(left, sx - 6),
                    min(top + height, sy + sh + strip_h) - (sy + sh),
                )
                strip_bgr = cap(strip_rect, expected_hwnd=int(hwnd), require_foreground=True) if strip_rect[2] > 20 and strip_rect[3] >= 12 else None
                has_coins, tone = detect_coin_strip_presence_and_tone(strip_bgr)

                if not has_coins and screen_type != "shop":
                    with self._lock:
                        self._last_not_shop_mono = time.monotonic()
                    return

                vendor_name = cached_vendor
                restock_sec = None
                if need_header or vendor_name is None:
                    hdr_rect = (
                        left + int(width * 0.01),
                        top + int(height * 0.04),
                        max(120, int(width * 0.28)),
                        max(80, int(height * 0.21)),
                    )
                    hdr_bgr = cap(hdr_rect, expected_hwnd=int(hwnd), require_foreground=True)
                    if hdr_bgr is not None and hdr_bgr.size > 0:
                        hdr_lines = self._ocr_fn(hdr_bgr, digits_only=False)
                        v_parsed, r_sec, is_shop = parse_shop_header_lines(hdr_lines)
                        with self._lock:
                            self._last_header_probe_mono = time.monotonic()
                        if is_shop:
                            vendor_name = v_parsed or "상인"
                            restock_sec = r_sec
                        elif not has_coins:
                            with self._lock:
                                self._last_not_shop_mono = time.monotonic()
                            return

                if not vendor_name:
                    vendor_name = "상인"

                unit_price = None
                if has_coins and is_player_sell_side and base_price and base_price > 0 and strip_bgr is not None:
                    digit_lines = self._ocr_fn(strip_bgr, digits_only=True)
                    obs_copper = parse_slot_coin_price(" ".join(digit_lines), dominant_tone=tone)
                    norm_res = normalize_observed_unit_price(obs_copper, base_price, stack_qty)
                    if norm_res is not None:
                        unit_price, _ = norm_res

                if restock_sec is not None or unit_price is not None:
                    self._pending_commits.put(
                        {
                            "vendor_name": vendor_name,
                            "restock_sec": restock_sec,
                            "item_id": item_id if unit_price is not None else None,
                            "unit_price": unit_price,
                            "base_price": base_price,
                            "mono": time.monotonic(),
                        }
                    )
            except Exception as exc:
                _LOG.debug("Passive shop probe skipped: %s", exc)
            finally:
                with self._lock:
                    self._probe_busy = False

        threading.Thread(target=worker, daemon=True, name="ShopPassiveProbe").start()
        return True

    def format_item_shop_line(
        self,
        store,
        item_id: str,
        base_price: int | None,
        *,
        now: float | None = None,
    ) -> str:
        """Build a concise 1-line best-vendor & restock badge for hover stamp/card display."""
        if store is None or not item_id:
            return ""
        try:
            quotes = Economy(store).prices(item_id)
        except Exception:
            return ""
        if not quotes:
            return ""
        top = quotes[0]
        trader = str(top["trader"])
        q_price = int(top["price"])
        if q_price <= 0:
            return ""
        spec = get_active_game_spec()
        price_str = format_currency(q_price, spec.currency)
        details: list[str] = []
        if base_price and base_price > 0:
            mult = q_price / float(base_price)
            details.append(f"{mult:.2f}×")
        with self._lock:
            snap = self._vendors.get(trader)
            rem = snap.remaining_seconds(now) if snap is not None else None
        if rem is not None and rem > 0:
            details.append(f"갱신 {format_remaining_short(rem)}")
        suffix = f" ({' · '.join(details)})" if details else ""
        return f"상점 매입: 최고가 {trader} {price_str}{suffix}"

    def check_due_restock_alerts(
        self,
        *,
        now: float | None = None,
        min_multiplier: float = SHOP_HIGH_MULTIPLIER_THRESHOLD,
        lead_sec: int = SHOP_RESTOCK_ALERT_LEAD_SEC,
    ) -> list[str]:
        """Pure clock check (0 captures): emit one-time alerts when high-rate vendors hit <=3 min left."""
        cur = time.monotonic() if now is None else float(now)
        alerts: list[str] = []
        with self._lock:
            for snap in self._vendors.values():
                eff_mult = snap.best_multiplier if snap.best_multiplier is not None else snap.latest_multiplier
                if eff_mult is None or eff_mult < min_multiplier:
                    continue
                rem = snap.remaining_seconds(cur)
                if rem is None or rem <= 0 or rem > lead_sec:
                    continue
                if snap.alerted_for_deadline:
                    continue
                snap.alerted_for_deadline = True
                alerts.append(
                    f"[상점 갱신 임박] {snap.vendor_name} 고배율({eff_mult:.2f}×) 품목 초기화 {format_remaining_short(rem)} 전!"
                )
        return alerts

    def to_api_dict(self, *, now: float | None = None) -> dict[str, Any]:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            vendors_out = []
            for snap in sorted(
                self._vendors.values(),
                key=lambda s: (-(s.best_multiplier or 0.0), s.vendor_name),
            ):
                rem = snap.remaining_seconds(cur)
                vendors_out.append(
                    {
                        "vendor_name": snap.vendor_name,
                        "latest_multiplier": snap.latest_multiplier,
                        "best_multiplier": snap.best_multiplier,
                        "sample_count": snap.sample_count,
                        "restock_remaining_sec": rem,
                        "restock_remaining_text": format_remaining_short(rem) if rem is not None else "",
                        "high_rate": bool(
                            (snap.best_multiplier or snap.latest_multiplier or 0.0)
                            >= SHOP_HIGH_MULTIPLIER_THRESHOLD
                        ),
                        "alerted_for_cycle": snap.alerted_for_deadline,
                        "updated_at": snap.last_seen_iso,
                    }
                )
            return {
                "active_vendor": self._active_vendor,
                "high_multiplier_threshold": SHOP_HIGH_MULTIPLIER_THRESHOLD,
                "alert_lead_sec": SHOP_RESTOCK_ALERT_LEAD_SEC,
                "vendors": vendors_out,
            }


SHARED_SHOP_TRACKER = ShopPassiveTracker()
