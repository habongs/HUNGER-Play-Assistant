"""Event-driven automatic quest sync from Journal or Field Right Tracker (v0.7.5).

Eliminates manual quest checkboxes in the Farming Planner while preserving every safety rule:
  - Strictly foreground-only (aborts with 0 captures when HUNGER is inactive/minimized)
  - Fast in-memory BitBlt capture (zero disk PNGs, zero game memory/process access)
  - Auto-detects Journal parchment vs Right Field Tracker automatically
  - Frame-change fingerprint skips OCR completely when the screen has not changed
  - Auto-applies ONLY `confirmed` non-conflicting observations (`apply_conflicts=False`)
  - NEVER overwrites `completed` or `manual_confirmed` quests/objectives
  - Discards late results on profile switch (`profile_epoch`) and records full Undo history
"""

from __future__ import annotations

from concurrent.futures import CancelledError
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import hashlib
import os
import threading
import time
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
from core.sample_collector import _configure_win32_capture_api
from quest_chain_seed import get_strict_ancestors, load_quest_prereq_graph_db
from core.win32_window import find_visible_game_window, get_active_window_bounds
from quest_ocr import (
    _find_parchment_box,
    apply_quest_sync,
    plan_quest_sync,
    read_field_tracker_bgr,
    read_journal_bgr,
)

_LOG = get_logger("quest_auto_sync")


@dataclass(frozen=True)
class AutoQuestSyncResult:
    ok: bool
    screen_type: str              # 'journal' | 'field_tracker' | 'inactive_window' | 'unchanged' | 'none'
    observed_count: int
    confirmed_count: int
    applied_count: int
    batch_id: str | None
    message: str
    elapsed_ms: float = 0.0
    skipped_reason: str = ""


_TLS_GDI_DIB = threading.local()
_LIVE_DXGI_OPT_IN = os.environ.get("PLAYASSISTANT_ENABLE_DXGI", "0").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)


class _PersistentThreadDIB:
    """Thread-local reusable CreateDIBSection + MemoryDC (eliminates 8.3MB GDI alloc/free per capture)."""

    def __init__(self) -> None:
        self.mem_dc: int = 0
        self.hbmp: int = 0
        self.old_obj: int = 0
        self.bits = ctypes.c_void_p()
        self.size: tuple[int, int] = (0, 0)

    def ensure(self, gdi32: Any, hdc_screen: int, w: int, h: int) -> bool:
        if self.size == (w, h) and self.mem_dc and self.hbmp and self.bits.value:
            return True
        self.close(gdi32)

        class _BMIH(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC,
            ctypes.POINTER(_BMIH),
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.HANDLE,
            wintypes.DWORD,
        ]
        gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        mem_dc = gdi32.CreateCompatibleDC(hdc_screen)
        if not mem_dc:
            return False
        bmi = _BMIH(ctypes.sizeof(_BMIH), w, -h, 1, 32, 0, w * h * 4, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(hdc_screen, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        if not hbmp or not bits.value:
            gdi32.DeleteDC(mem_dc)
            return False
        old_obj = gdi32.SelectObject(mem_dc, hbmp)
        self.mem_dc = int(mem_dc)
        self.hbmp = int(hbmp)
        self.old_obj = int(old_obj or 0)
        self.bits = bits
        self.size = (w, h)
        return True

    def close(self, gdi32: Any) -> None:
        if self.mem_dc and self.old_obj:
            try:
                gdi32.SelectObject(self.mem_dc, self.old_obj)
            except Exception:
                pass
        if self.hbmp:
            try:
                gdi32.DeleteObject(self.hbmp)
            except Exception:
                pass
        if self.mem_dc:
            try:
                gdi32.DeleteDC(self.mem_dc)
            except Exception:
                pass
        self.mem_dc = 0
        self.hbmp = 0
        self.old_obj = 0
        self.bits = ctypes.c_void_p()
        self.size = (0, 0)


def capture_window_region_bgr_fast(
    region: tuple[int, int, int, int],
    *,
    expected_hwnd: int | None = None,
    cancel: threading.Event | None = None,
    require_foreground: bool = True,
):
    """Fast persistent-DIB Win32 BitBlt(SRCCOPY) capture into an in-memory BGR ndarray (zero disk writes).

    Uses pure SRCCOPY (never CAPTUREBLT and never opens IDXGIOutputDuplication unless explicitly opted-in via
    PLAYASSISTANT_ENABLE_DXGI=1), avoiding Windows 11 DWM dual-pass protected-surface recomposition stalls.
    """
    if not HAS_CV2 or os.name != "nt":
        return None
    if cancel is not None and cancel.is_set():
        raise CancelledError("취소됨")
    x, y, w, h = (int(v) for v in region)
    if w <= 0 or h <= 0:
        return None
    if require_foreground and not expected_hwnd:
        return None

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _configure_win32_capture_api(user32, gdi32)
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    try:
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass

    if expected_hwnd:
        if require_foreground:
            fg = user32.GetForegroundWindow()
            if int(fg or 0) != int(expected_hwnd) or user32.IsIconic(fg):
                return None
        else:
            if not user32.IsWindowVisible(expected_hwnd) or user32.IsIconic(expected_hwnd):
                return None

    if _LIVE_DXGI_OPT_IN:
        try:
            from core.dxgi_capture import SHARED_DXGI_CAPTURER

            dxgi_bgr = SHARED_DXGI_CAPTURER.capture(
                (x, y, w, h),
                expected_hwnd=(expected_hwnd if require_foreground else None),
            )
            if dxgi_bgr is not None:
                if expected_hwnd and not require_foreground:
                    if not user32.IsWindowVisible(expected_hwnd) or user32.IsIconic(expected_hwnd):
                        return None
                return dxgi_bgr
        except Exception:
            pass

    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return None
    SRCCOPY = 0x00CC0020
    dib = getattr(_TLS_GDI_DIB, "holder", None)
    if dib is None:
        dib = _PersistentThreadDIB()
        _TLS_GDI_DIB.holder = dib
    try:
        if not dib.ensure(gdi32, hdc_screen, w, h):
            return None
        # Pure SRCCOPY (without CAPTUREBLT) excludes layered overlay windows and avoids DWM stalls.
        if not gdi32.BitBlt(dib.mem_dc, 0, 0, w, h, hdc_screen, x, y, SRCCOPY):
            return None
        # Post-capture guard
        if expected_hwnd:
            if require_foreground and int(user32.GetForegroundWindow() or 0) != int(expected_hwnd):
                return None
            if not require_foreground and (not user32.IsWindowVisible(expected_hwnd) or user32.IsIconic(expected_hwnd)):
                return None

        buf_type = ctypes.c_uint8 * (w * h * 4)
        bgra = np.frombuffer(buf_type.from_address(dib.bits.value), dtype=np.uint8).reshape((h, w, 4))
        return bgra[:, :, :3].copy()
    finally:
        user32.ReleaseDC(0, hdc_screen)


def frame_fingerprint(bgr) -> str:
    """Compact quantized 32x18 thumbnail SHA-1 for skipping identical frames (zero OCR cost)."""
    if not HAS_CV2 or bgr is None or bgr.size == 0:
        return ""
    src = frame_thumbnail_u8(bgr, size=(64, 36)) if (bgr.shape[0] > 64 or bgr.shape[1] > 96) else bgr
    small = cv2.resize(src, (32, 18), interpolation=cv2.INTER_AREA)
    quant = (small >> 4).tobytes()
    return hashlib.sha1(quant).hexdigest()


def frame_thumbnail_u8(bgr, size: tuple[int, int] = (48, 27)):
    """Compact perceptual thumbnail unaffected by UE5 film grain while sensitive to single-digit stack updates."""
    if not HAS_CV2 or bgr is None or getattr(bgr, "size", 0) == 0:
        return None
    base = cv2.resize(bgr, size, interpolation=cv2.INTER_AREA)
    if getattr(bgr, "ndim", 0) != 3 or bgr.shape[2] < 3:
        return base
    tw, th = int(size[0]), int(size[1])
    h, w = int(bgr.shape[0]), int(bgr.shape[1])
    if h < th * 4 or w < tw * 4:
        return base
    bh, bw = h // th, w // tw
    g = bgr[: th * bh, : tw * bw, 1]
    if int(g.max()) < 166:
        return base
    base_g = base[:, :, 1].astype(np.int16)
    thresh_u8 = np.clip(np.maximum(165, base_g + 80), 0, 255).astype(np.uint8)[:, None, :, None]
    g4 = g.reshape(th, bh, tw, bw)
    excess = cv2.subtract(g4, np.broadcast_to(thresh_u8, g4.shape))
    if not np.any(excess):
        return base
    wx = np.where((np.arange(bw) & 2) == 0, 1, -1).astype(np.int16)[None, None, None, :]
    wy = np.where((np.arange(bh) & 2) == 0, 2, -1).astype(np.int16)[None, :, None, None]
    sig = (excess.astype(np.int16) * (wx + wy)).sum(axis=(1, 3), dtype=np.int32) // 6
    out = base.copy()
    out[:, :, 2] = np.clip(out[:, :, 2].astype(np.int32) + sig, 0, 255).astype(np.uint8)
    return out


def is_thumbnail_visually_same(
    thumb_a,
    thumb_b,
    *,
    max_mean_diff: float = 2.2,
    max_p98_diff: float = 14.0,
    max_peak_diff: float = 24.0,
) -> bool:
    """True when two frame thumbnails differ only by UE5 film grain / subtle dust (zero slot/camera change)."""
    if not HAS_CV2 or thumb_a is None or thumb_b is None:
        return False
    if getattr(thumb_a, "shape", None) != getattr(thumb_b, "shape", None):
        return False
    diff = np.abs(thumb_a.astype(np.int16) - thumb_b.astype(np.int16))
    if float(diff.max()) > max_peak_diff:
        return False
    if float(diff.mean()) > max_mean_diff:
        return False
    return float(np.percentile(diff, 98)) <= max_p98_diff


def read_quests_from_bgr(bgr, *, cancel: threading.Event | None = None) -> tuple[str, list[Any]]:
    """Pure in-memory Journal / Right Field Tracker OCR (zero SQLite access; worker-thread safe)."""
    if not HAS_CV2 or bgr is None or bgr.size == 0:
        return "none", []
    if cancel is not None and cancel.is_set():
        raise CancelledError("취소됨")
    parchment = _find_parchment_box(bgr)
    if parchment is not None:
        return read_journal_bgr(bgr, cancel=cancel)
    h, w = bgr.shape[:2]
    rx0 = int(w * 0.72)
    ry0 = int(h * 0.08)
    ry1 = int(h * 0.65)
    strip = bgr[ry0:ry1, rx0:w]
    return read_field_tracker_bgr(strip, is_already_cropped=True, cancel=cancel)


def commit_quest_observations(
    store,
    stype: str,
    obs: list[Any],
    *,
    expected_profile_id: int,
    expected_profile_epoch: int,
    elapsed_ms: float = 0.0,
) -> AutoQuestSyncResult:
    """Commit parsed Journal/Tracker observations to SQLite on the owning thread (safe & undoable)."""
    if store.active_profile_id != expected_profile_id or getattr(store, "profile_epoch", 0) != expected_profile_epoch:
        return AutoQuestSyncResult(
            ok=False, screen_type=stype, observed_count=len(obs), confirmed_count=0,
            applied_count=0, batch_id=None,
            message="프로필 전환으로 이전 퀘스트 OCR 결과를 폐기했습니다.",
            elapsed_ms=elapsed_ms,
            skipped_reason="profile_switched",
        )
    if not obs:
        return AutoQuestSyncResult(
            ok=False, screen_type=stype, observed_count=0, confirmed_count=0,
            applied_count=0, batch_id=None,
            message="현재 화면에서 일지 또는 우측 퀘스트 추적기를 찾지 못했습니다.",
            elapsed_ms=elapsed_ms,
            skipped_reason="no_quests_detected",
        )

    proposal = plan_quest_sync(store, obs, screen_type=stype)
    confirmed_cnt = sum(1 for m in proposal.observations if m.confidence == "confirmed")
    for m in proposal.observations:
        _LOG.info(
            "Quest obs: screen=%s title=%r giver=%r -> conf=%s qid=%s (%s)",
            stype, m.observed.title_raw, m.observed.giver_raw,
            m.confidence, m.matched_quest_id or "-", m.evidence,
        )
    safe_updates = [
        ch for ch in proposal.changes
        if ch.action in ("update", "clear_conflict")
    ]
    conflict_changes = [
        ch for ch in proposal.changes
        if ch.action == "flag_conflict"
    ]
    new_conflicts: list = []
    if conflict_changes:
        pid_c = store.active_profile_id
        existing_conflicts = {
            str(r["objective_id"]): (bool(r["conflict_flag"]), str(r["conflict_detail"] or ""))
            for r in store.db.execute(
                "SELECT objective_id, conflict_flag, conflict_detail FROM HA_UserObjectiveProgress WHERE profile_id=?",
                (pid_c,),
            ).fetchall()
        }
        for ch in conflict_changes:
            prev_cf = existing_conflicts.get(str(ch.objective_id))
            if not prev_cf or not prev_cf[0] or prev_cf[1] != str(ch.conflict_detail or ""):
                new_conflicts.append(ch)

    # Check if confirmed downstream quests have uncompleted strict prerequisites to advance
    confirmed_qids = {
        m.matched_quest_id
        for m in proposal.observations
        if m.confidence == "confirmed" and m.matched_quest_id
    }
    has_pending_prereqs = False
    if confirmed_qids:
        graph = load_quest_prereq_graph_db(store.db)
        ancestors = get_strict_ancestors(graph, confirmed_qids) - confirmed_qids
        if ancestors:
            pid = store.active_profile_id
            existing_map = {
                str(r["quest_id"]): (str(r["status"]), bool(r["manual_confirmed"]))
                for r in store.db.execute(
                    "SELECT quest_id, status, manual_confirmed FROM HA_UserQuestProgress WHERE profile_id=?",
                    (pid,),
                ).fetchall()
            }
            has_pending_prereqs = any(
                existing_map.get(aq, ("reference_candidate", False))[0] != "completed"
                and not existing_map.get(aq, ("reference_candidate", False))[1]
                for aq in ancestors
            )

    if not safe_updates and not new_conflicts and not has_pending_prereqs:
        screen_ko = "일지" if stype == "journal" else "우측 추적기"
        if conflict_changes:
            return AutoQuestSyncResult(
                ok=True,
                screen_type=stype,
                observed_count=len(obs),
                confirmed_count=confirmed_cnt,
                applied_count=0,
                batch_id=None,
                message=f"{screen_ko} 관측 {len(obs)}건 · 수량 불일치 {len(conflict_changes)}건 재확인 대기 중",
                elapsed_ms=elapsed_ms,
                skipped_reason="conflict_pending",
            )
        msg = (
            f"{screen_ko} 관측 {len(obs)}건 · 확정 {confirmed_cnt}건 (이미 최신 상태 또는 변경 없음)."
            if confirmed_cnt > 0
            else f"{screen_ko} 관측 {len(obs)}건 중 확정 가능한 퀘스트가 없습니다."
        )
        return AutoQuestSyncResult(
            ok=confirmed_cnt > 0,
            screen_type=stype,
            observed_count=len(obs),
            confirmed_count=confirmed_cnt,
            applied_count=0,
            batch_id=None,
            message=msg,
            elapsed_ms=elapsed_ms,
            skipped_reason="already_up_to_date" if confirmed_cnt > 0 else "unconfirmed",
        )

    batch_id, applied = apply_quest_sync(
        store, proposal, apply_conflicts=True, auto_complete_prereqs=True
    )
    screen_ko = "일지" if stype == "journal" else "우측 추적기"
    conflict_note = f" · 수량 충돌 검토 {len(conflict_changes)}건" if conflict_changes else ""
    _LOG.info(
        "Quest auto-sync applied: screen=%s observed=%d confirmed=%d applied=%d conflicts=%d batch=%s (%.1fms)",
        stype, len(obs), confirmed_cnt, applied, len(conflict_changes), batch_id, elapsed_ms,
    )
    return AutoQuestSyncResult(
        ok=True,
        screen_type=stype,
        observed_count=len(obs),
        confirmed_count=confirmed_cnt,
        applied_count=applied,
        batch_id=batch_id,
        message=f"[{screen_ko} 자동 동기화] 관측 {len(obs)}건 · 확정 {confirmed_cnt}건 · {applied}건 반영{conflict_note}",
        elapsed_ms=elapsed_ms,
    )


def sync_quests_from_bgr(
    store,
    bgr,
    *,
    expected_profile_id: int | None = None,
    expected_profile_epoch: int | None = None,
    cancel: threading.Event | None = None,
) -> AutoQuestSyncResult:
    """Detect Journal vs Right Field Tracker from one BGR frame and safely apply confirmed quests.

    - Strictly read-only on `completed` and `manual_confirmed` entries.
    - Never applies uncertain/conflicting OCR guesses (`apply_conflicts=False`).
    - Discards stale observations if `profile_id` or `profile_epoch` changed during OCR.
    """
    t0 = time.perf_counter()
    if not HAS_CV2 or bgr is None or bgr.size == 0:
        return AutoQuestSyncResult(
            ok=False, screen_type="none", observed_count=0, confirmed_count=0,
            applied_count=0, batch_id=None, message="분석할 화면 이미지가 없습니다.",
            skipped_reason="empty_frame",
        )
    if cancel is not None and cancel.is_set():
        raise CancelledError("취소됨")

    pid = store.active_profile_id if expected_profile_id is None else expected_profile_id
    epoch = getattr(store, "profile_epoch", 0) if expected_profile_epoch is None else expected_profile_epoch

    stype, obs = read_quests_from_bgr(bgr, cancel=cancel)
    if cancel is not None and cancel.is_set():
        raise CancelledError("취소됨")
    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    return commit_quest_observations(
        store,
        stype,
        obs,
        expected_profile_id=pid,
        expected_profile_epoch=epoch,
        elapsed_ms=elapsed,
    )


class AutoQuestSyncController:
    """Gentle, event-driven foreground quest sync controller (zero per-frame OCR)."""

    def __init__(
        self,
        store,
        *,
        cooldown_sec: float = 12.0,
        window_provider: Callable[[], tuple[int, tuple[int, int, int, int]] | None] | None = None,
        capture_fn: Callable[..., Any] | None = None,
    ):
        self.store = store
        self.cooldown_sec = max(3.0, float(cooldown_sec))
        self.window_provider = window_provider
        self.capture_fn = capture_fn or capture_window_region_bgr_fast
        self.enabled: bool = False
        self._last_run_ts: float = 0.0
        self._last_fp: str = ""
        self._last_profile_epoch: int = -1
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self.running_job: bool = False
        self.last_result: AutoQuestSyncResult | None = None

    def reset_for_profile_switch(self) -> None:
        self._cancel.set()
        self._last_fp = ""
        self._last_run_ts = 0.0
        self._last_profile_epoch = getattr(self.store, "profile_epoch", 0)

    def capture_and_read_once(
        self,
        *,
        expected_profile_id: int,
        expected_profile_epoch: int,
        target=None,
        force: bool = True,
        now: float | None = None,
        allow_visible_non_foreground: bool = False,
    ) -> dict[str, Any]:
        """Worker-thread-safe half: capture foreground (or visible dual-monitor) frame + OCR only."""
        cur_t = time.monotonic() if now is None else now
        if not force and (cur_t - self._last_run_ts) < self.cooldown_sec:
            return {
                "early": AutoQuestSyncResult(
                    ok=False, screen_type="unchanged", observed_count=0, confirmed_count=0,
                    applied_count=0, batch_id=None, message="자동 동기화 대기 중",
                    skipped_reason="cooldown",
                )
            }

        require_fg = True
        if self.window_provider is not None:
            win_info = self.window_provider()
        else:
            win_info = get_active_window_bounds(target)
            if win_info is None and allow_visible_non_foreground:
                vis = find_visible_game_window(target)
                if vis is not None and not vis[2]:
                    win_info = (vis[0], vis[1])
                    require_fg = False

        if win_info is None:
            if force:
                _LOG.info("Quest sync skipped: inactive_window (force=%s)", force)
            return {
                "early": AutoQuestSyncResult(
                    ok=False, screen_type="inactive_window", observed_count=0, confirmed_count=0,
                    applied_count=0, batch_id=None,
                    message="HUNGER 창이 비활성화되어 퀘스트 읽기를 건너뛰었습니다.",
                    skipped_reason="inactive_window",
                )
            }

        hwnd, bounds = win_info
        self._cancel.clear()
        t0 = time.perf_counter()
        if self.capture_fn is capture_window_region_bgr_fast:
            bgr = self.capture_fn(bounds, expected_hwnd=hwnd, cancel=self._cancel, require_foreground=require_fg)
        else:
            bgr = self.capture_fn(bounds, expected_hwnd=hwnd, cancel=self._cancel)
        if bgr is None:
            _LOG.info("Quest sync aborted: focus_lost during BitBlt (hwnd=%s)", hwnd)
            return {
                "bounds": bounds,
                "early": AutoQuestSyncResult(
                    ok=False, screen_type="inactive_window", observed_count=0, confirmed_count=0,
                    applied_count=0, batch_id=None,
                    message="캡처 중 대상 창 포커스가 바뀌어 중단했습니다.",
                    skipped_reason="focus_lost",
                ),
            }

        fp = frame_fingerprint(bgr)
        if not force and fp and fp == self._last_fp and expected_profile_epoch == self._last_profile_epoch:
            self._last_run_ts = cur_t
            return {
                "bounds": bounds,
                "early": AutoQuestSyncResult(
                    ok=False, screen_type="unchanged", observed_count=0, confirmed_count=0,
                    applied_count=0, batch_id=None, message="화면 변화 없음 · OCR 생략",
                    skipped_reason="unchanged_frame",
                ),
            }

        stype, obs = read_quests_from_bgr(bgr, cancel=self._cancel)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        _LOG.info(
            "Quest OCR finished: force=%s screen=%s observed=%d elapsed=%.1fms",
            force, stype, len(obs), elapsed_ms,
        )
        return {
            "early": None,
            "bounds": bounds,
            "stype": stype,
            "obs": obs,
            "fp": fp,
            "cur_t": cur_t,
            "pid": expected_profile_id,
            "epoch": expected_profile_epoch,
            "elapsed_ms": elapsed_ms,
        }

    def commit_read_packet(self, packet: dict[str, Any]) -> AutoQuestSyncResult:
        """Main-thread half: commit parsed OCR observations into SQLite safely."""
        if packet.get("early") is not None:
            return packet["early"]
        res = commit_quest_observations(
            self.store,
            packet["stype"],
            packet["obs"],
            expected_profile_id=packet["pid"],
            expected_profile_epoch=packet["epoch"],
            elapsed_ms=packet["elapsed_ms"],
        )
        self._last_run_ts = packet["cur_t"]
        self._last_fp = packet["fp"]
        self._last_profile_epoch = packet["epoch"]
        self.last_result = res
        return res

    def sync_once(
        self,
        *,
        target=None,
        force: bool = True,
        now: float | None = None,
        allow_visible_non_foreground: bool = False,
    ) -> AutoQuestSyncResult:
        """Run one synchronous foreground (or visible dual-monitor) quest sync."""
        packet = self.capture_and_read_once(
            expected_profile_id=self.store.active_profile_id,
            expected_profile_epoch=getattr(self.store, "profile_epoch", 0),
            target=target,
            force=force,
            now=now,
            allow_visible_non_foreground=allow_visible_non_foreground,
        )
        return self.commit_read_packet(packet)
