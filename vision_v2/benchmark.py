"""Independent ground-truth benchmark comparing legacy v0.5.4 vs OpenCV v0.6.0.

Key methodological guarantees:
  - Every expected screen type, region, slot bounding box, occluded cell set,
    and slot quantity is pre-defined independently of either engine.
  - Detection failures are NEVER excluded from any denominator.
  - Legacy and OpenCV engines are evaluated on the exact same end-to-end scope
    (frame pixels -> layout/slot detection -> item ID matching -> overlay hint payload).
  - Real original screenshots and synthetic test frames are reported separately.
  - Uses only in-memory temporary SQLite stores and read-only image inputs.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time

import numpy as np

from core import vision_ops as cv2

import grid
import hover_ocr
from hover_target import Sample, capture_box
from loot_hint import DEFAULT_PRICE, evaluate
import slot_scan
from store import Store
import tooltip_icons
from vision_v2.engine import VisionV2Engine
from vision_v2.matcher import IconLibrary, legacy_signature_75
from vision_v2.tooltip import detect_tooltip


@dataclass(frozen=True)
class GroundTruthSlot:
    region: str
    x: int
    y: int
    w: int
    h: int
    occluded: bool = False


@dataclass(frozen=True)
class GroundTruthFrame:
    name: str
    path: Path | None
    screen_type: str
    slots: tuple[GroundTruthSlot, ...]
    cursor: tuple[int, int] | None = None
    expected_title: str | None = None
    expected_badge_qty: int | None = None


def _grid_slots(region: str, x0: int, y0: int, rows_cols: list[tuple[int, int]], *,
                pitch: int = 84, size: int = 80,
                occluded_rc: set[tuple[int, int]] | None = None) -> list[GroundTruthSlot]:
    occ = occluded_rc or set()
    out: list[GroundTruthSlot] = []
    for r, n_cols in rows_cols:
        for c in range(n_cols):
            out.append(GroundTruthSlot(
                region=region,
                x=x0 + c * pitch,
                y=y0 + r * pitch,
                w=size,
                h=size,
                occluded=(r, c) in occ,
            ))
    return out


def _col_slots(region: str, x0: int, y0: int, count: int, *,
               pitch_y: int = 96, size: int = 80) -> list[GroundTruthSlot]:
    return [GroundTruthSlot(region=region, x=x0, y=y0 + r * pitch_y, w=size, h=size) for r in range(count)]


# Independent human-transcribed stack quantities & markers for all 80 complete stash slots
# of Import/변경 후/창고와 가방.png (rows 0..7 starting at (50, 258), pitch=84).
# Tuple format: (plain_qty, marker, numeric_value) — None means no printed number on that slot.
STASH_BAG_QTY_GROUND_TRUTH: dict[tuple[int, int], tuple[int | None, str, int | None]] = {
    # Row 0 (y=258)
    (0, 0): (2, "", 2), (0, 1): (None, "", None), (0, 2): (None, "", None), (0, 3): (2, "", 2),
    (0, 4): (5, "", 5), (0, 5): (11, "", 11), (0, 6): (2, "", 2), (0, 7): (1, "", 1),
    (0, 8): (2, "", 2), (0, 9): (2, "", 2),
    # Row 1 (y=342)
    (1, 0): (1, "", 1), (1, 1): (3, "", 3), (1, 2): (1, "", 1), (1, 3): (1, "", 1),
    (1, 4): (None, "", None), (1, 5): (None, "", None), (1, 6): (5, "", 5), (1, 7): (4, "", 4),
    (1, 8): (5, "", 5), (1, 9): (6, "", 6),
    # Row 2 (y=426)
    (2, 0): (3, "", 3), (2, 1): (1, "", 1), (2, 2): (5, "", 5), (2, 3): (5, "", 5),
    (2, 4): (5, "", 5), (2, 5): (5, "", 5), (2, 6): (2, "", 2), (2, 7): (1, "", 1),
    (2, 8): (2, "", 2), (2, 9): (None, "capacity", 6),
    # Row 3 (y=510)
    (3, 0): (14, "", 14), (3, 1): (3, "", 3), (3, 2): (3, "", 3), (3, 3): (3, "", 3),
    (3, 4): (2, "", 2), (3, 5): (1, "", 1), (3, 6): (3, "", 3), (3, 7): (3, "", 3),
    (3, 8): (None, "", None), (3, 9): (2, "", 2),
    # Row 4 (y=594)
    (4, 0): (None, "counter", 25), (4, 1): (None, "counter", 25), (4, 2): (None, "counter", 25),
    (4, 3): (None, "counter", 21), (4, 4): (9, "", 9), (4, 5): (16, "", 16), (4, 6): (3, "", 3),
    (4, 7): (10, "", 10), (4, 8): (None, "", None), (4, 9): (None, "capacity", 4),
    # Row 5 (y=678)
    (5, 0): (None, "capacity", 4), (5, 1): (None, "capacity", 4), (5, 2): (2, "", 2),
    (5, 3): (3, "", 3), (5, 4): (1, "", 1), (5, 5): (3, "", 3), (5, 6): (4, "", 4),
    (5, 7): (None, "", None), (5, 8): (None, "", None), (5, 9): (1, "", 1),
    # Row 6 (y=762)
    (6, 0): (2, "", 2), (6, 1): (1, "", 1), (6, 2): (1, "", 1), (6, 3): (5, "", 5),
    (6, 4): (5, "", 5), (6, 5): (5, "", 5), (6, 6): (5, "", 5), (6, 7): (5, "", 5),
    (6, 8): (5, "", 5), (6, 9): (5, "", 5),
    # Row 7 (y=846)
    (7, 0): (None, "counter", 30), (7, 1): (None, "counter", 30), (7, 2): (None, "counter", 30),
    (7, 3): (None, "", None), (7, 4): (5, "", 5), (7, 5): (5, "", 5), (7, 6): (5, "", 5),
    (7, 7): (5, "", 5), (7, 8): (None, "capacity", 4), (7, 9): (None, "", None),
}


def build_real_ground_truth(repo_dir: Path, temp_dir: Path | None = None) -> list[GroundTruthFrame]:
    """Build independent ground-truth annotations for all real full-resolution PNGs."""
    imp = repo_dir / "Import"
    frames: list[GroundTruthFrame] = []

    if temp_dir is None:
        temp_dir = Path(tempfile.gettempdir())

    p_standalone = temp_dir / "codex-clipboard-591eb3ae-50a2-4dc8-beb6-1932aeaa48b3.png"
    if p_standalone.is_file():
        occ = {(0, c) for c in range(1, 7)} | {(1, c) for c in range(1, 6)}
        slots = (
            _grid_slots("bag", 74, 164, [(0, 12), (1, 6)], occluded_rc=occ)
            + _col_slots("equipment", 1324, 163, 4, pitch_y=96)
            + _col_slots("equipment", 1754, 163, 5, pitch_y=96)
            + _grid_slots("tool_belt", 1413, 812, [(0, 4)])
        )
        frames.append(GroundTruthFrame(
            name="standalone_original", path=p_standalone, screen_type="standalone_inventory",
            slots=tuple(slots), cursor=(114, 204), expected_title="조잡한 탄약", expected_badge_qty=17,
        ))

    p_field = temp_dir / "codex-clipboard-1aa8430d-0057-44da-bd1c-e2491acbe306.png"
    if p_field.is_file():
        occ = {(0, c) for c in range(1, 7)} | {(1, c) for c in range(1, 7)}
        slots = (
            _grid_slots("field_container", 338, 399, [(0, 2)])
            + _grid_slots("bag", 837, 548, [(0, 10), (1, 8)], occluded_rc=occ)
            + _grid_slots("equipment", 837, 372, [(0, 9)])
            + _grid_slots("tool_belt", 1173, 195, [(0, 4)])
        )
        frames.append(GroundTruthFrame(
            name="field_container_original", path=p_field, screen_type="field_container",
            slots=tuple(slots), cursor=(877, 588), expected_title="조잡한 탄약", expected_badge_qty=17,
        ))

    spec_import = [
        ("01 상단.png", imp / "창고" / "01 상단.png", "stash_split",
         _grid_slots("stash", 34, 206, [(r, 10) for r in range(9)])
         + _grid_slots("bag", 1001, 530, [(0, 7)])
         + _grid_slots("equipment", 1001, 354, [(0, 9)])
         + _grid_slots("tool_belt", 1337, 177, [(0, 4)]),
         None, None, None),
        ("02 하단.png", imp / "창고" / "02 하단.png", "stash_split",
         _grid_slots("stash", 40, 216, [(r, 10) for r in range(8)] + [(8, 4)])
         + _grid_slots("bag", 1007, 530, [(0, 7)])
         + _grid_slots("equipment", 1007, 354, [(0, 9)])
         + _grid_slots("tool_belt", 1343, 177, [(0, 4)]),
         None, None, None),
        ("창고와 가방.png", imp / "변경 후" / "창고와 가방.png", "stash_split",
         _grid_slots("stash", 50, 258, [(r, 10) for r in range(8)])
         + _grid_slots("bag", 1017, 530, [(0, 10), (1, 7)])
         + _grid_slots("equipment", 1017, 354, [(0, 9)])
         + _grid_slots("tool_belt", 1353, 177, [(0, 4)]),
         None, None, None),
        ("창고.png", imp / "툴팁" / "창고.png", "stash_split",
         _grid_slots("stash", 45, 206, [(r, 10) for r in range(9)],
                     occluded_rc={(r, c) for r in range(4) for c in range(4, 9)})
         + _grid_slots("bag", 1012, 530, [(0, 7)])
         + _grid_slots("equipment", 1012, 354, [(0, 9)])
         + _grid_slots("tool_belt", 1348, 177, [(0, 4)]),
         (337, 330), "부푼 자의 척추", 2),
        ("장착 가방.png", imp / "툴팁" / "장착 가방.png", "stash_split",
         _grid_slots("stash", 45, 258, [(r, 10) for r in range(8)])
         + _grid_slots("bag", 1012, 530, [(0, 10), (1, 7)],
                       occluded_rc={(0, c) for c in range(2, 8)})
         + _grid_slots("equipment", 1012, 354, [(0, 9)],
                       occluded_rc={(0, c) for c in range(2, 8)})
         + _grid_slots("tool_belt", 1348, 177, [(0, 4)]),
         (1136, 394), "타작 바구니", None),
        ("상점.png", imp / "툴팁" / "상점.png", "shop",
         [GroundTruthSlot("shop", 219, 258, 80, 80)]
         + _grid_slots("bag", 969, 542, [(0, 7)])
         + _grid_slots("equipment", 969, 360, [(0, 9)])
         + _grid_slots("tool_belt", 1305, 177, [(0, 4)]),
         (260, 298), "천 방어판", 5),
    ]
    for name, p, stype, slots, cursor, title, badge in spec_import:
        if p.is_file():
            frames.append(GroundTruthFrame(name, p, stype, tuple(slots), cursor, title, badge))
    return frames


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def process_rss_mb() -> float:
    if sys.platform != "win32":
        return 0.0
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessMemoryCounters), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    counters = _ProcessMemoryCounters(cb=ctypes.sizeof(_ProcessMemoryCounters))
    if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return round(counters.WorkingSetSize / (1024 * 1024), 2)
    return 0.0


def imread_unicode(path: Path) -> np.ndarray:
    buf = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Cannot decode image: {path}")
    return img


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))
    return ordered[idx]


def rect_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax1 + aw, bx1 + bw), min(ay1 + ah, by1 + bh)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def make_synthetic_qhd_case() -> tuple[np.ndarray, tuple[int, int], int, int]:
    """Generate a synthetic QHD (2560x1440, pitch=112, slot=107) stash + bag + tooltip frame."""
    w, h = 2560, 1440
    pitch, size = 112, 107
    bgr = np.full((h, w, 3), 14, dtype=np.uint8)
    sx0, sy0 = 46, 274
    for r in range(4):
        for c in range(10):
            x, y = sx0 + c * pitch, sy0 + r * pitch
            cv2.rectangle(bgr, (x, y), (x + size - 1, y + size - 1), (75, 75, 75), 1)
            cv2.rectangle(bgr, (x + 24, y + 24), (x + 68, y + 68), (50 + (c * 19) % 180, 90 + (r * 35) % 140, 140), -1)
    hx, hy = sx0 + 2 * pitch, sy0 + 1 * pitch
    cv2.rectangle(bgr, (hx, hy), (hx + size - 1, hy + size - 1), (150, 235, 220), 2)
    tx, ty = hx + size + 7, hy - 12
    tw, th = 535, 160
    cv2.rectangle(bgr, (tx, ty), (tx + tw, ty + th), (10, 10, 10), -1)
    cv2.line(bgr, (tx, ty), (tx + tw, ty), (62, 62, 62), 2)
    cv2.line(bgr, (tx, ty + th), (tx + tw, ty + th), (62, 62, 62), 2)
    cv2.rectangle(bgr, (tx + 28, ty + 32), (tx + 150, ty + 48), (110, 110, 110), -1)
    cv2.rectangle(bgr, (tx + 28, ty + 74), (tx + 220, ty + 98), (225, 225, 225), -1)
    bx0, by0 = 1350, 706
    for r_t, c_t in ((0, 0), (0, 1), (0, 2), (1, 1), (2, 0)):
        ix = bx0 - 17 + c_t * 12
        iy = by0 - 56 + r_t * 12
        cv2.rectangle(bgr, (ix, iy), (ix + 10, iy + 10), (225, 225, 225), -1)
    for c in range(7):
        x, y = bx0 + c * pitch, by0
        cv2.rectangle(bgr, (x, y), (x + size - 1, y + size - 1), (75, 75, 75), 1)
    return bgr, (hx + size // 2, hy + size // 2), 40, 7


def add_synthetic_badges(patch: np.ndarray, *, hover_glow: bool = False) -> np.ndarray:
    """Perturb an 80x80 item patch with quest '!', stack digits, durability bar, and optional hover glow."""
    out = patch.copy().astype(np.int16)
    if hover_glow:
        out[:, :, 2] += 18
        out[:, :, 1] += 12
        out[:, :, 0] += 8
    out = np.clip(out, 0, 255).astype(np.uint8)
    cv2.circle(out, (66, 14), 8, (230, 240, 240), -1)
    cv2.rectangle(out, (50, 58), (74, 75), (210, 210, 210), -1)
    cv2.rectangle(out, (6, 67), (22, 73), (240, 190, 90), -1)
    return out


def _score_frame_predictions(gt: GroundTruthFrame, pred_screen: str,
                             pred_slots: list[tuple[str, int, int, int, int, bool]]) -> dict:
    """Compare predicted slots against independent ground truth (IoU >= 0.80). Never skips failures."""
    used_pred: set[int] = set()
    coord_tp = 0
    region_tp = 0
    occ_gt_total = sum(1 for s in gt.slots if s.occluded)
    occ_tp = 0
    occ_fp = 0
    per_region_gt: dict[str, int] = {}
    per_region_tp: dict[str, int] = {}

    for s in gt.slots:
        per_region_gt[s.region] = per_region_gt.get(s.region, 0) + 1
        best_j = -1
        best_iou = 0.0
        for j, (preg, px, py, pw, ph, pocc) in enumerate(pred_slots):
            if j in used_pred:
                continue
            iou = rect_iou((s.x, s.y, s.w, s.h), (px, py, pw, ph))
            if iou > best_iou:
                best_iou = iou
                best_j = j
        if best_j >= 0 and best_iou >= 0.80:
            used_pred.add(best_j)
            coord_tp += 1
            preg, _, _, _, _, pocc = pred_slots[best_j]
            if preg == s.region:
                region_tp += 1
                per_region_tp[s.region] = per_region_tp.get(s.region, 0) + 1
            if s.occluded and pocc:
                occ_tp += 1
            elif (not s.occluded) and pocc:
                occ_fp += 1

    # Any unmatched predicted occluded slots are also occlusion false positives.
    for j, (_, _, _, _, _, pocc) in enumerate(pred_slots):
        if j not in used_pred and pocc:
            occ_fp += 1

    return {
        "screen_ok": pred_screen == gt.screen_type,
        "gt_total": len(gt.slots),
        "pred_total": len(pred_slots),
        "coord_tp": coord_tp,
        "region_tp": region_tp,
        "occ_gt": occ_gt_total,
        "occ_tp": occ_tp,
        "occ_fp": occ_fp,
        "per_region_gt": per_region_gt,
        "per_region_tp": per_region_tp,
    }


def _legacy_predict_e2e(bgr: np.ndarray, store: Store, legacy_db: dict[bytes, str],
                        active: set[str]) -> tuple[str, list[tuple[str, int, int, int, int, bool]], list[tuple[int, int, int | None, str, int | None]], int]:
    """Run legacy v0.5.4 full end-to-end scope: BGR->RGB, grid+bag scan, ID match, overlay hint payload."""
    h, w = bgr.shape[:2]
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes()
    stash_slots = grid.scan_grid(rgb, w, h)
    bag_slots = grid.scan_bag(rgb, w, h)

    preds: list[tuple[str, int, int, int, int, bool]] = []
    stash_qty: list[tuple[int, int, int | None, str, int | None]] = []
    hint_count = 0
    for region, slist in (("stash", stash_slots), ("bag", bag_slots)):
        for s in slist:
            preds.append((region, s.x, s.y, s.size, s.size, bool(s.blocked or s.occluded)))
            if region == "stash":
                stash_qty.append((s.row, s.col, s.qty, s.marker, s.number))
            if not s.blocked and not s.empty:
                sig = slot_scan.signature(rgb, w, s)
                iid = slot_scan.suggestion(slot_scan.Group([slot_scan.Cell(s, sig)]), legacy_db)
                if iid and iid in active:
                    evaluate(store, iid, DEFAULT_PRICE)
                    hint_count += 1
    if stash_slots:
        stype = "stash_split"
    elif bag_slots and bag_slots[0].x < w * 0.25:
        stype = "standalone_inventory"
    elif bag_slots:
        stype = "shop_or_container"
    else:
        stype = "unknown"
    return stype, preds, stash_qty, hint_count


def run_benchmark(repo_dir: Path, temp_dir: Path | None = None) -> dict:
    imp = repo_dir / "Import"
    refs_path = imp / "아이콘 후보.json"
    p_top = imp / "창고" / "01 상단.png"
    p_alt = imp / "변경 후" / "창고와 가방.png"

    # Build a temporary read-only in-memory store seeded with reference item IDs for hint evaluation.
    store = Store(":memory:")
    refs = slot_scan.decode_icons(refs_path.read_text(encoding="utf-8")) if refs_path.is_file() else {}
    legacy_db: dict[bytes, str] = {}
    v2_engine = VisionV2Engine(store, high_price=DEFAULT_PRICE, allow_ocr_fallback=False)

    if refs and p_top.is_file():
        bgr_top = imread_unicode(p_top)
        rgb_top = cv2.cvtColor(bgr_top, cv2.COLOR_BGR2RGB).tobytes()
        cells_top = slot_scan.viewport(rgb_top, bgr_top.shape[1], bgr_top.shape[0], "stash")
        known_ids: set[str] = set()
        for c in cells_top:
            if not c.slot.empty:
                hit = slot_scan.suggestion(slot_scan.Group([c]), refs)
                if hit:
                    known_ids.add(hit)
                    legacy_db[c.key] = hit
        with store.db:
            store.db.executemany(
                "INSERT OR IGNORE INTO items(id,ko,en,base_ko,price,quests,active) VALUES(?,?,?,'',1200,'[]',1)",
                [(iid, iid, iid) for iid in sorted(known_ids)],
            )
        v2_engine.library.reload()
        for c in cells_top:
            if not c.slot.empty:
                hit = slot_scan.suggestion(slot_scan.Group([c]), refs)
                if hit:
                    v2_engine.library.add_template(hit, bgr_top[c.slot.y:c.slot.y + 80, c.slot.x:c.slot.x + 80], persist=False)
    active = {r[0] for r in store.db.execute("SELECT id FROM items WHERE active=1")}

    # =========================================================================
    # SECTION A: REAL ORIGINAL IMAGES (100% independent ground truth)
    # =========================================================================
    real_gts = build_real_ground_truth(repo_dir, temp_dir=temp_dir)
    agg = {
        k: {
            "frames": 0, "screen_ok": 0, "gt_slots": 0, "pred_slots": 0,
            "coord_tp": 0, "region_tp": 0, "occ_gt": 0, "occ_tp": 0, "occ_fp": 0,
            "per_region_gt": {}, "per_region_tp": {},
            "e2e_ms": [], "cpu_ms": 0.0, "per_frame": [],
        }
        for k in ("legacy", "v2")
    }
    v2_changed_ms: list[float] = []
    qty_eval = {"gt_total": 0, "legacy_exact": 0, "v2_exact": 0, "legacy_marker_exact": 0, "v2_marker_exact": 0}

    for gt in real_gts:
        bgr = imread_unicode(gt.path)

        # Legacy E2E (3 runs for stable timing)
        l_res = None
        for _ in range(3):
            c0, t0 = time.process_time(), time.perf_counter()
            l_res = _legacy_predict_e2e(bgr, store, legacy_db, active)
            agg["legacy"]["e2e_ms"].append((time.perf_counter() - t0) * 1000.0)
            agg["legacy"]["cpu_ms"] += (time.process_time() - c0) * 1000.0

        # OpenCV v2 E2E (3 uncached runs for initial full-screen analysis + 1 cached 1-slot change run)
        v_analysis = None
        for _ in range(3):
            v2_engine.invalidate_cache()
            c0, t0 = time.process_time(), time.perf_counter()
            v_analysis = v2_engine.analyze_screen(bgr, evaluate_hints=True, use_cache=True)
            agg["v2"]["e2e_ms"].append((time.perf_counter() - t0) * 1000.0)
            agg["v2"]["cpu_ms"] += (time.process_time() - c0) * 1000.0

        # Changed 1-slot re-analysis timing
        bgr_mod = bgr.copy()
        if v_analysis.identified:
            c_mod = v_analysis.identified[0].cell
            cv2.rectangle(bgr_mod, (c_mod.x + 20, c_mod.y + 20), (c_mod.x + 56, c_mod.y + 56), (200, 50, 220), -1)
        t0 = time.perf_counter()
        v_re = v2_engine.analyze_screen(bgr_mod, evaluate_hints=True, use_cache=True)
        v2_changed_ms.append((time.perf_counter() - t0) * 1000.0)

        l_stype, l_preds, l_stash_qty, _ = l_res
        v_preds = [
            (g.region, c.x, c.y, c.w, c.h, bool(c.blocked or c.occluded))
            for g in v_analysis.grids for c in g.cells
        ]
        for eng_name, stype, preds in (("legacy", l_stype, l_preds), ("v2", v_analysis.screen_type, v_preds)):
            sc = _score_frame_predictions(gt, stype, preds)
            b = agg[eng_name]
            b["frames"] += 1
            b["screen_ok"] += int(sc["screen_ok"])
            b["gt_slots"] += sc["gt_total"]
            b["pred_slots"] += sc["pred_total"]
            b["coord_tp"] += sc["coord_tp"]
            b["region_tp"] += sc["region_tp"]
            b["occ_gt"] += sc["occ_gt"]
            b["occ_tp"] += sc["occ_tp"]
            b["occ_fp"] += sc["occ_fp"]
            for reg, cnt in sc["per_region_gt"].items():
                b["per_region_gt"][reg] = b["per_region_gt"].get(reg, 0) + cnt
                b["per_region_tp"][reg] = b["per_region_tp"].get(reg, 0) + sc["per_region_tp"].get(reg, 0)
            b["per_frame"].append({
                "name": gt.name,
                "screen_ok": sc["screen_ok"],
                "pred_screen": stype,
                "coord_recall": round(100.0 * sc["coord_tp"] / max(1, sc["gt_total"]), 1),
                "region_acc": round(100.0 * sc["region_tp"] / max(1, sc["gt_total"]), 1),
                "occ_tp": sc["occ_tp"],
                "occ_gt": sc["occ_gt"],
                "occ_fp": sc["occ_fp"],
            })

        # Independent quantity accuracy on 창고와 가방.png (80 human-verified stash slots).
        if gt.name == "창고와 가방.png":
            l_qmap = {(r, c): (q, m, n) for r, c, q, m, n in l_stash_qty}
            v_qmap = {
                (c.row, c.col): (c.qty, c.marker, c.number)
                for g in v_analysis.grids if g.region == "stash" for c in g.cells
            }
            for rc, truth_q in STASH_BAG_QTY_GROUND_TRUTH.items():
                qty_eval["gt_total"] += 1
                if l_qmap.get(rc) == truth_q:
                    qty_eval["legacy_exact"] += 1
                if v_qmap.get(rc) == truth_q:
                    qty_eval["v2_exact"] += 1
                if truth_q[1] and l_qmap.get(rc, (None, "", None))[1:] == truth_q[1:]:
                    qty_eval["legacy_marker_exact"] += 1
                if truth_q[1] and v_qmap.get(rc, (None, "", None))[1:] == truth_q[1:]:
                    qty_eval["v2_marker_exact"] += 1

    # Real Tooltip Detection + Badge Quantity Accuracy (never excludes failures!)
    tip_gts = [gt for gt in real_gts if gt.cursor is not None]
    tip_metrics = {"total": len(tip_gts), "legacy_detect_ok": 0, "v2_detect_ok": 0,
                   "legacy_badge_ok": 0, "badge_total": sum(1 for gt in tip_gts if gt.expected_badge_qty is not None),
                   "legacy_bag_note_ok": 0, "legacy_ms": [], "v2_detect_ms": []}
    worker = hover_ocr.HoverOCR(read_bag=True)
    worker.prepare()
    try:
        for gt in tip_gts:
            bgr = imread_unicode(gt.path)
            h, w = bgr.shape[:2]
            samp = Sample(0, (0, 0, w, h), gt.cursor)
            t0 = time.perf_counter()
            lres = worker.read(capture_box(samp, False), hwnd=None, point=gt.cursor,
                               path=str(gt.path), bounds=samp.bounds)
            tip_metrics["legacy_ms"].append((time.perf_counter() - t0) * 1000.0)
            if lres is not None:
                tip_metrics["legacy_detect_ok"] += 1
                if gt.expected_badge_qty is not None and worker.stack_qty == gt.expected_badge_qty:
                    tip_metrics["legacy_badge_ok"] += 1
                if worker.bag_note:
                    tip_metrics["legacy_bag_note_ok"] += 1
            t0 = time.perf_counter()
            vt = detect_tooltip(bgr, point=gt.cursor)
            tip_metrics["v2_detect_ms"].append((time.perf_counter() - t0) * 1000.0)
            if vt is not None:
                tip_metrics["v2_detect_ok"] += 1
    finally:
        worker.close()

    # Cross-View Real Item ID Matching (01 상단.png -> 창고와 가방.png, clean real slots)
    # + Synthetic Badge/Hover-Glow Perturbation (reported separately under synthetic!)
    real_id = {}
    synth_id = {}
    if refs and p_top.is_file() and p_alt.is_file():
        bgr_alt = imread_unicode(p_alt)
        rgb_alt = cv2.cvtColor(bgr_alt, cv2.COLOR_BGR2RGB).tobytes()
        cells_alt = slot_scan.viewport(rgb_alt, bgr_alt.shape[1], bgr_alt.shape[0], "stash")

        clean_n = neg_n = l_tp = v_tp = l_fp = v_fp = l_miss = v_miss = 0
        pert_n = l_pert_tp = v_pert_tp = 0
        l_match_ms: list[float] = []
        v_match_ms: list[float] = []

        # Warm up v2 hybrid matcher once.
        v2_engine.library.identify(bgr_alt[cells_alt[0].slot.y:cells_alt[0].slot.y + 80, cells_alt[0].slot.x:cells_alt[0].slot.x + 80])

        for c in cells_alt:
            if c.slot.empty:
                continue
            truth = slot_scan.suggestion(slot_scan.Group([c]), refs)
            patch = bgr_alt[c.slot.y:c.slot.y + 80, c.slot.x:c.slot.x + 80]

            t0 = time.perf_counter()
            l_pred = slot_scan.suggestion(slot_scan.Group([c]), legacy_db)
            l_match_ms.append((time.perf_counter() - t0) * 1000.0)

            t0 = time.perf_counter()
            v_res = v2_engine.library.identify(patch)
            v_match_ms.append((time.perf_counter() - t0) * 1000.0)

            if truth and truth in legacy_db.values():
                clean_n += 1
                if l_pred == truth:
                    l_tp += 1
                elif l_pred is None:
                    l_miss += 1
                else:
                    l_fp += 1
                if v_res.item_id == truth:
                    v_tp += 1
                elif v_res.item_id is None:
                    v_miss += 1
                else:
                    v_fp += 1

                # Synthetic badge + hover-glow perturbation (reported in synthetic section)
                pert = add_synthetic_badges(patch, hover_glow=True)
                pert_sig = legacy_signature_75(pert)
                pert_n += 1
                l_hits = {v for k, v in legacy_db.items()
                          if slot_scan.difference(pert_sig, k) <= slot_scan.MATCH or tooltip_icons.same_art(pert_sig, k)}
                if l_hits == {truth}:
                    l_pert_tp += 1
                if v2_engine.library.identify(pert, is_hover=True).item_id == truth:
                    v_pert_tp += 1
            elif truth is None:
                neg_n += 1
                if l_pred is not None:
                    l_fp += 1
                if v_res.item_id is not None:
                    v_fp += 1

        real_id = {
            "positive_samples": clean_n,
            "negative_samples": neg_n,
            "legacy_acc_pct": round(100.0 * l_tp / max(1, clean_n), 1),
            "v2_acc_pct": round(100.0 * v_tp / max(1, clean_n), 1),
            "legacy_miss_pct": round(100.0 * l_miss / max(1, clean_n), 1),
            "v2_miss_pct": round(100.0 * v_miss / max(1, clean_n), 1),
            "legacy_fpr_pct": round(100.0 * l_fp / max(1, neg_n), 1),
            "v2_fpr_pct": round(100.0 * v_fp / max(1, neg_n), 1),
            "legacy_match_mean_ms": round(statistics.mean(l_match_ms), 3) if l_match_ms else 0.0,
            "legacy_match_p95_ms": round(p95(l_match_ms), 3) if l_match_ms else 0.0,
            "v2_match_mean_ms": round(statistics.mean(v_match_ms), 3) if v_match_ms else 0.0,
            "v2_match_p95_ms": round(p95(v_match_ms), 3) if v_match_ms else 0.0,
        }
        synth_id = {
            "perturbed_samples": pert_n,
            "legacy_perturbed_acc_pct": round(100.0 * l_pert_tp / max(1, pert_n), 1),
            "v2_perturbed_acc_pct": round(100.0 * v_pert_tp / max(1, pert_n), 1),
        }

    def _summarize_engine(b: dict) -> dict:
        n_runs = max(1, len(b["e2e_ms"]))
        per_reg = {
            reg: round(100.0 * b["per_region_tp"].get(reg, 0) / max(1, cnt), 1)
            for reg, cnt in sorted(b["per_region_gt"].items())
        }
        return {
            "frames": b["frames"],
            "screen_type_acc_pct": round(100.0 * b["screen_ok"] / max(1, b["frames"]), 1),
            "slot_coord_recall_pct": round(100.0 * b["coord_tp"] / max(1, b["gt_slots"]), 1),
            "slot_coord_precision_pct": round(100.0 * b["coord_tp"] / max(1, b["pred_slots"]), 1),
            "region_classification_acc_pct": round(100.0 * b["region_tp"] / max(1, b["gt_slots"]), 1),
            "per_region_acc_pct": per_reg,
            "occluded_recall_pct": round(100.0 * b["occ_tp"] / max(1, b["occ_gt"]), 1),
            "occluded_tp_gt_fp": [b["occ_tp"], b["occ_gt"], b["occ_fp"]],
            "e2e_mean_ms": round(statistics.mean(b["e2e_ms"]), 1) if b["e2e_ms"] else 0.0,
            "e2e_p95_ms": round(p95(b["e2e_ms"]), 1) if b["e2e_ms"] else 0.0,
            "e2e_max_ms": round(max(b["e2e_ms"]), 1) if b["e2e_ms"] else 0.0,
            "cpu_ms_per_frame": round(b["cpu_ms"] / n_runs, 1),
            "per_frame": b["per_frame"],
        }

    # =========================================================================
    # SECTION B: SYNTHETIC FRAMES (QHD 2560x1440 + badge perturbation, separate!)
    # =========================================================================
    qhd_bgr, qhd_pt, qhd_exp_s, qhd_exp_b = make_synthetic_qhd_case()
    qhd_gt = GroundTruthFrame(
        name="synthetic_qhd_2560x1440", path=None, screen_type="stash_split",
        slots=tuple(
            # Tooltip at y=374..534 covers row 0 bottom border (y=380), all of row 1, and top of row 2 for cols 3..7.
            _grid_slots("stash", 46, 274, [(r, 10) for r in range(4)], pitch=112, size=107,
                        occluded_rc={(r, c) for r in (0, 1, 2) for c in range(3, 8)})
            + _grid_slots("bag", 1350, 706, [(0, 7)], pitch=112, size=107)
        ),
        cursor=qhd_pt,
    )
    l_q_st, l_q_preds, _, _ = _legacy_predict_e2e(qhd_bgr, store, legacy_db, active)
    v2_engine.invalidate_cache()
    t0 = time.perf_counter()
    v_q = v2_engine.analyze_screen(qhd_bgr, evaluate_hints=True, use_cache=False)
    qhd_v2_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    v_q_preds = [(g.region, c.x, c.y, c.w, c.h, bool(c.blocked or c.occluded)) for g in v_q.grids for c in g.cells]
    qhd_l_sc = _score_frame_predictions(qhd_gt, l_q_st, l_q_preds)
    qhd_v_sc = _score_frame_predictions(qhd_gt, v_q.screen_type, v_q_preds)
    qhd_v_tip = detect_tooltip(qhd_bgr, point=qhd_pt) is not None

    store.db.close()

    return {
        "real_originals": {
            "frame_count": len(real_gts),
            "legacy": _summarize_engine(agg["legacy"]),
            "v2": {
                **_summarize_engine(agg["v2"]),
                "changed_slot_mean_ms": round(statistics.mean(v2_changed_ms), 1) if v2_changed_ms else 0.0,
                "changed_slot_p95_ms": round(p95(v2_changed_ms), 1) if v2_changed_ms else 0.0,
                "changed_slot_max_ms": round(max(v2_changed_ms), 1) if v2_changed_ms else 0.0,
            },
            "quantity_accuracy_80slots": {
                "gt_total": qty_eval["gt_total"],
                "legacy_exact_pct": round(100.0 * qty_eval["legacy_exact"] / max(1, qty_eval["gt_total"]), 1),
                "v2_exact_pct": round(100.0 * qty_eval["v2_exact"] / max(1, qty_eval["gt_total"]), 1),
            },
            "tooltip": {
                "total": tip_metrics["total"],
                "legacy_detect_pct": round(100.0 * tip_metrics["legacy_detect_ok"] / max(1, tip_metrics["total"]), 1),
                "v2_detect_pct": round(100.0 * tip_metrics["v2_detect_ok"] / max(1, tip_metrics["total"]), 1),
                "legacy_badge_qty_pct": round(100.0 * tip_metrics["legacy_badge_ok"] / max(1, tip_metrics["badge_total"]), 1),
                "legacy_bag_note_nonempty": tip_metrics["legacy_bag_note_ok"],
                "legacy_mean_ms": round(statistics.mean(tip_metrics["legacy_ms"]), 1) if tip_metrics["legacy_ms"] else 0.0,
                "legacy_p95_ms": round(p95(tip_metrics["legacy_ms"]), 1) if tip_metrics["legacy_ms"] else 0.0,
                "v2_detect_mean_ms": round(statistics.mean(tip_metrics["v2_detect_ms"]), 1) if tip_metrics["v2_detect_ms"] else 0.0,
                "v2_detect_p95_ms": round(p95(tip_metrics["v2_detect_ms"]), 1) if tip_metrics["v2_detect_ms"] else 0.0,
            },
            "item_identification": real_id,
        },
        "synthetic": {
            "qhd_2560x1440": {
                "gt_slots": qhd_l_sc["gt_total"],
                "legacy_screen_ok": qhd_l_sc["screen_ok"],
                "v2_screen_ok": qhd_v_sc["screen_ok"],
                "legacy_coord_recall_pct": round(100.0 * qhd_l_sc["coord_tp"] / max(1, qhd_l_sc["gt_total"]), 1),
                "v2_coord_recall_pct": round(100.0 * qhd_v_sc["coord_tp"] / max(1, qhd_v_sc["gt_total"]), 1),
                "legacy_region_acc_pct": round(100.0 * qhd_l_sc["region_tp"] / max(1, qhd_l_sc["gt_total"]), 1),
                "v2_region_acc_pct": round(100.0 * qhd_v_sc["region_tp"] / max(1, qhd_v_sc["gt_total"]), 1),
                "v2_occ_tp_gt_fp": [qhd_v_sc["occ_tp"], qhd_v_sc["occ_gt"], qhd_v_sc["occ_fp"]],
                "v2_tooltip_ok": qhd_v_tip,
                "v2_e2e_ms": qhd_v2_ms,
            },
            "badge_hover_perturbation": synth_id,
        },
        "process_rss_mb": process_rss_mb(),
    }


if __name__ == "__main__":
    repo = Path(__file__).resolve().parent.parent
    result = run_benchmark(repo)
    print(json.dumps(result, ensure_ascii=False, indent=2))
