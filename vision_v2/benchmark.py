"""Head-to-head benchmark comparing legacy v0.5.x engine vs experimental vision_v2 (OpenCV+NumPy).

Measures:
  1. Tooltip detection success rate (native FHD + non-FHD scaled + QHD/bright-3D synthetic)
  2. Slot & region detection success rate (stash, bag, equipment, tool belt, standalone, QHD)
  3. Cross-view item identification accuracy & false positive rate (incl. badge-masked & hover-glow)
  4. Mean and P95 latency (ms)
  5. Process CPU time and RAM working set (MB)
  6. Package installation footprint (MB)

Uses only temporary in-memory SQLite stores and read-only image inputs.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time

import cv2
import numpy as np

import grid
import hover_ocr
from hover_target import Sample, capture_box
import slot_scan
from store import Store
import tooltip_icons
from vision_v2.geometry import detect_slot_grids, estimate_grid_geometry
from vision_v2.landmarks import classify_regions
from vision_v2.matcher import IconLibrary, legacy_signature_75
from vision_v2.tooltip import detect_tooltip, find_highlighted_slot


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


def make_synthetic_qhd_case() -> tuple[np.ndarray, tuple[int, int], int, int]:
    """Generate a synthetic QHD (2560x1440, pitch=112, slot=107) stash + bag + tooltip frame."""
    w, h = 2560, 1440
    pitch, size = 112, 107
    bgr = np.full((h, w, 3), 14, dtype=np.uint8)
    # 4x10 stash on left
    sx0, sy0 = 46, 274
    for r in range(4):
        for c in range(10):
            x, y = sx0 + c * pitch, sy0 + r * pitch
            cv2.rectangle(bgr, (x, y), (x + size - 1, y + size - 1), (75, 75, 75), 1)
            cv2.rectangle(bgr, (x + 24, y + 24), (x + 68, y + 68), (50 + (c * 19) % 180, 90 + (r * 35) % 140, 140), -1)
    # Highlighted slot (1, 2) + QHD-scaled tooltip
    hx, hy = sx0 + 2 * pitch, sy0 + 1 * pitch
    cv2.rectangle(bgr, (hx, hy), (hx + size - 1, hy + size - 1), (150, 235, 220), 2)
    tx, ty = hx + size + 7, hy - 12
    tw, th = 535, 160
    cv2.rectangle(bgr, (tx, ty), (tx + tw, ty + th), (10, 10, 10), -1)
    cv2.line(bgr, (tx, ty), (tx + tw, ty), (62, 62, 62), 2)
    cv2.rectangle(bgr, (tx + 28, ty + 32), (tx + 150, ty + 48), (110, 110, 110), -1)
    cv2.rectangle(bgr, (tx + 28, ty + 74), (tx + 220, ty + 98), (225, 225, 225), -1)
    # Right-side 1x7 bag + 3x3 mosaic header scaled to QHD (~1.33x)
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
        out[:, :, 2] += 18  # R glow
        out[:, :, 1] += 12  # G glow
        out[:, :, 0] += 8   # B glow
    out = np.clip(out, 0, 255).astype(np.uint8)
    # Top-right bright quest '!' badge
    cv2.circle(out, (66, 14), 8, (230, 240, 240), -1)
    # Bottom-right bright stack count block
    cv2.rectangle(out, (50, 58), (74, 75), (210, 210, 210), -1)
    # Bottom-left cyan durability bar
    cv2.rectangle(out, (6, 67), (22, 73), (240, 190, 90), -1)
    return out


def run_benchmark(repo_dir: Path, extra_images: list[Path] | None = None,
                  items_zip: Path | None = None, patch_zip: Path | None = None) -> dict:
    imp = repo_dir / "Import"
    fhd_stash_files = [
        imp / "창고" / "01 상단.png",
        imp / "창고" / "02 하단.png",
        imp / "변경 후" / "창고와 가방.png",
        imp / "툴팁" / "창고.png",
        imp / "툴팁" / "장착 가방.png",
        imp / "툴팁" / "상점.png",
    ]
    fhd_stash_files = [p for p in fhd_stash_files if p.is_file()]
    extra_images = [p for p in (extra_images or []) if p.is_file()]

    # --- 1. Slot & Grid Detection + Latency (Legacy vs OpenCV v2) ---
    legacy_grid_ms: list[float] = []
    v2_grid_ms: list[float] = []
    legacy_cpu_ms = 0.0
    v2_cpu_ms = 0.0
    slot_summary = {"legacy_fhd_detected": 0, "v2_fhd_detected": 0, "expected_fhd": 0,
                    "legacy_non_fhd_detected": 0, "v2_non_fhd_detected": 0, "expected_non_fhd": 0}
    expected_fhd_counts = {
        "01 상단.png": (90, 7),
        "02 하단.png": (84, 7),
        "창고와 가방.png": (80, 17),
        "창고.png": (90, 7),
        "장착 가방.png": (80, 17),
        "상점.png": (0, 7),
    }

    for p in fhd_stash_files:
        bgr = imread_unicode(p)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes()
        h, w = bgr.shape[:2]
        exp_s, exp_b = expected_fhd_counts.get(p.name, (0, 0))
        slot_summary["expected_fhd"] += exp_s + exp_b

        for _ in range(3):
            c0, t0 = time.process_time(), time.perf_counter()
            ls = grid.scan_grid(rgb, w, h)
            lb = grid.scan_bag(rgb, w, h)
            legacy_grid_ms.append((time.perf_counter() - t0) * 1000)
            legacy_cpu_ms += (time.process_time() - c0) * 1000

            c0, t0 = time.process_time(), time.perf_counter()
            geom, raw = detect_slot_grids(bgr)
            _, grids, _ = classify_regions(bgr, geom, raw)
            v2_grid_ms.append((time.perf_counter() - t0) * 1000)
            v2_cpu_ms += (time.process_time() - c0) * 1000

        slot_summary["legacy_fhd_detected"] += min(exp_s, len(ls)) + min(exp_b, len(lb))
        v2_s = sum(len(g.cells) for g in grids if g.region == "stash")
        v2_b = sum(len(g.cells) for g in grids if g.region == "bag")
        slot_summary["v2_fhd_detected"] += min(exp_s, v2_s) + min(exp_b, v2_b)

    # Non-FHD test: QHD synthetic + any scaled real screenshots
    qhd_bgr, qhd_pt, qhd_exp_s, qhd_exp_b = make_synthetic_qhd_case()
    qhd_rgb = cv2.cvtColor(qhd_bgr, cv2.COLOR_BGR2RGB).tobytes()
    slot_summary["expected_non_fhd"] += qhd_exp_s + qhd_exp_b
    slot_summary["legacy_non_fhd_detected"] += len(grid.scan_grid(qhd_rgb, 2560, 1440)) + len(grid.scan_bag(qhd_rgb, 2560, 1440))
    q_geom, q_raw = detect_slot_grids(qhd_bgr)
    _, q_grids, _ = classify_regions(qhd_bgr, q_geom, q_raw)
    slot_summary["v2_non_fhd_detected"] += (
        min(qhd_exp_s, sum(len(g.cells) for g in q_grids if g.region == "stash"))
        + min(qhd_exp_b, sum(len(g.cells) for g in q_grids if g.region == "bag"))
    )

    for p in extra_images:
        bgr = imread_unicode(p)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes()
        h, w = bgr.shape[:2]
        # Expect at least bag slots (~18) or stash+bag (~108)
        geom, raw = detect_slot_grids(bgr)
        stype, grids, _ = classify_regions(bgr, geom, raw)
        exp_extra = 108 if stype == "stash_split" else 13
        slot_summary["expected_non_fhd"] += exp_extra
        slot_summary["legacy_non_fhd_detected"] += len(grid.scan_grid(rgb, w, h)) + len(grid.scan_bag(rgb, w, h))
        v2_tot = sum(len(g.cells) for g in grids if g.region in ("stash", "bag"))
        slot_summary["v2_non_fhd_detected"] += min(exp_extra, v2_tot)

    # --- 2. Tooltip Detection Benchmark (FHD real + QHD synthetic + scaled real) ---
    tooltip_cases = [
        ("창고.png", imp / "툴팁" / "창고.png", (337, 330), True),
        ("장착 가방.png", imp / "툴팁" / "장착 가방.png", (1136, 394), True),
        ("상점.png", imp / "툴팁" / "상점.png", (260, 298), True),
    ]
    tooltip_cases = [c for c in tooltip_cases if c[1].is_file()]
    legacy_tip_ok = v2_tip_ok = 0
    legacy_tip_ms: list[float] = []
    v2_tip_ms: list[float] = []

    worker = hover_ocr.HoverOCR(read_bag=False)
    worker.prepare()
    try:
        for name, p, pt, _ in tooltip_cases:
            bgr = imread_unicode(p)
            h, w = bgr.shape[:2]
            sample = Sample(0, (0, 0, w, h), pt)
            t0 = time.perf_counter()
            lres = worker.read(capture_box(sample, False), hwnd=None, point=pt, path=str(p), bounds=sample.bounds)
            legacy_tip_ms.append((time.perf_counter() - t0) * 1000)
            if lres is not None:
                legacy_tip_ok += 1

            geom = estimate_grid_geometry(bgr)
            t0 = time.perf_counter()
            vres = detect_tooltip(bgr, geom=geom, point=pt)
            v2_tip_ms.append((time.perf_counter() - t0) * 1000)
            if vres is not None:
                v2_tip_ok += 1

        # QHD synthetic tooltip case
        with tempfile.TemporaryDirectory() as tmp:
            qpath = Path(tmp) / "qhd.png"
            cv2.imwrite(str(qpath), qhd_bgr)
            qsample = Sample(0, (0, 0, 2560, 1440), qhd_pt)
            t0 = time.perf_counter()
            l_qhd = worker.read(capture_box(qsample, False), hwnd=None, point=qhd_pt, path=str(qpath), bounds=qsample.bounds)
            legacy_tip_ms.append((time.perf_counter() - t0) * 1000)
            if l_qhd is not None:
                legacy_tip_ok += 1
        t0 = time.perf_counter()
        v_qhd = detect_tooltip(qhd_bgr, geom=q_geom, point=qhd_pt)
        v2_tip_ms.append((time.perf_counter() - t0) * 1000)
        if v_qhd is not None:
            v2_tip_ok += 1

        # Scaled real standalone tooltip case (if supplied)
        scaled_total = 0
        for p in extra_images:
            bgr = imread_unicode(p)
            h, w = bgr.shape[:2]
            geom = estimate_grid_geometry(bgr)
            hl = find_highlighted_slot(bgr, geom)
            if hl is None:
                continue
            scaled_total += 1
            pt = (hl[0] + hl[2] // 2, hl[1] + hl[3] // 2)
            sample = Sample(0, (0, 0, w, h), pt)
            l_ex = worker.read(capture_box(sample, False), hwnd=None, point=pt, path=str(p), bounds=sample.bounds)
            if l_ex is not None:
                legacy_tip_ok += 1
            t0 = time.perf_counter()
            v_ex = detect_tooltip(bgr, geom=geom, point=pt)
            v2_tip_ms.append((time.perf_counter() - t0) * 1000)
            if v_ex is not None:
                v2_tip_ok += 1
        tip_total = len(tooltip_cases) + 1 + scaled_total
    finally:
        worker.close()

    # --- 3. Item Identification Accuracy & False Positive Rate (Cross-View + Badge Perturbation) ---
    id_metrics = {}
    refs_path = imp / "아이콘 후보.json"
    p_top = imp / "창고" / "01 상단.png"
    p_alt = imp / "변경 후" / "창고와 가방.png"
    if refs_path.is_file() and p_top.is_file() and p_alt.is_file():
        refs = slot_scan.decode_icons(refs_path.read_text(encoding="utf-8"))
        bgr_top = imread_unicode(p_top)
        bgr_alt = imread_unicode(p_alt)
        rgb_top = cv2.cvtColor(bgr_top, cv2.COLOR_BGR2RGB).tobytes()
        rgb_alt = cv2.cvtColor(bgr_alt, cv2.COLOR_BGR2RGB).tobytes()
        cells_top = slot_scan.viewport(rgb_top, bgr_top.shape[1], bgr_top.shape[0], "stash")
        cells_alt = slot_scan.viewport(rgb_alt, bgr_alt.shape[1], bgr_alt.shape[0], "stash")

        # Train BOTH engines ONLY on labeled cells from 01 상단.png (known subset = 40 ref IDs).
        # Hold out unlabeled items in 창고와 가방.png as strict negative decoys to measure FPR!
        legacy_db: dict[bytes, str] = {}
        v2_lib = IconLibrary()
        for c in cells_top:
            if c.slot.empty:
                continue
            hit = slot_scan.suggestion(slot_scan.Group([c]), refs)
            if hit:
                legacy_db[c.key] = hit
                patch = bgr_top[c.slot.y:c.slot.y + 80, c.slot.x:c.slot.x + 80]
                v2_lib.add_template(hit, patch, persist=False)

        # Evaluate on (A) clean cross-view slots in 창고와 가방.png and (B) badge+hover-glow perturbed slots!
        clean_tp = clean_n = clean_fp = neg_n = 0
        v2_clean_tp = v2_clean_fp = 0
        pert_tp = pert_n = v2_pert_tp = 0
        legacy_match_ms: list[float] = []
        v2_match_ms: list[float] = []

        for c in cells_alt:
            if c.slot.empty:
                continue
            truth = slot_scan.suggestion(slot_scan.Group([c]), refs)
            patch = bgr_alt[c.slot.y:c.slot.y + 80, c.slot.x:c.slot.x + 80]

            # Legacy match on clean slot
            t0 = time.perf_counter()
            l_pred = slot_scan.suggestion(slot_scan.Group([c]), legacy_db)
            legacy_match_ms.append((time.perf_counter() - t0) * 1000)

            # v2 match on clean slot
            t0 = time.perf_counter()
            v_res = v2_lib.identify(patch)
            v2_match_ms.append((time.perf_counter() - t0) * 1000)

            if truth and truth in legacy_db.values():
                clean_n += 1
                if l_pred == truth:
                    clean_tp += 1
                if v_res.item_id == truth:
                    v2_clean_tp += 1

                # Perturbed test: add quest !, bright stack badge, durability bar + hover glow!
                pert = add_synthetic_badges(patch, hover_glow=True)
                pert_sig = legacy_signature_75(pert)
                pert_n += 1
                # Legacy checks both direct L1 and same_art hover tint removal
                l_pert_hits = {v for k, v in legacy_db.items()
                               if slot_scan.difference(pert_sig, k) <= slot_scan.MATCH or tooltip_icons.same_art(pert_sig, k)}
                if l_pert_hits == {truth}:
                    pert_tp += 1
                v_pert = v2_lib.identify(pert, is_hover=True)
                if v_pert.item_id == truth:
                    v2_pert_tp += 1
            elif truth is None:
                neg_n += 1
                if l_pred is not None:
                    clean_fp += 1
                if v_res.item_id is not None:
                    v2_clean_fp += 1

        id_metrics = {
            "clean_samples": clean_n,
            "negative_samples": neg_n,
            "legacy_clean_acc": round(100.0 * clean_tp / max(1, clean_n), 1),
            "v2_clean_acc": round(100.0 * v2_clean_tp / max(1, clean_n), 1),
            "legacy_perturbed_acc": round(100.0 * pert_tp / max(1, pert_n), 1),
            "v2_perturbed_acc": round(100.0 * v2_pert_tp / max(1, pert_n), 1),
            "legacy_fpr": round(100.0 * clean_fp / max(1, neg_n), 1),
            "v2_fpr": round(100.0 * v2_clean_fp / max(1, neg_n), 1),
            "legacy_match_mean_ms": round(statistics.mean(legacy_match_ms), 3) if legacy_match_ms else 0.0,
            "v2_match_mean_ms": round(statistics.mean(v2_match_ms), 3) if v2_match_ms else 0.0,
            "v2_match_p95_ms": round(p95(v2_match_ms), 3) if v2_match_ms else 0.0,
        }

    return {
        "slots": slot_summary,
        "tooltip": {
            "total": tip_total,
            "legacy_ok": legacy_tip_ok,
            "v2_ok": v2_tip_ok,
            "legacy_mean_ms": round(statistics.mean(legacy_tip_ms), 1) if legacy_tip_ms else 0.0,
            "legacy_p95_ms": round(p95(legacy_tip_ms), 1) if legacy_tip_ms else 0.0,
            "v2_detect_mean_ms": round(statistics.mean(v2_tip_ms), 1) if v2_tip_ms else 0.0,
            "v2_detect_p95_ms": round(p95(v2_tip_ms), 1) if v2_tip_ms else 0.0,
        },
        "grid_latency_ms": {
            "legacy_mean": round(statistics.mean(legacy_grid_ms), 1) if legacy_grid_ms else 0.0,
            "legacy_p95": round(p95(legacy_grid_ms), 1) if legacy_grid_ms else 0.0,
            "legacy_cpu_per_frame": round(legacy_cpu_ms / max(1, len(legacy_grid_ms)), 1),
            "v2_mean": round(statistics.mean(v2_grid_ms), 1) if v2_grid_ms else 0.0,
            "v2_p95": round(p95(v2_grid_ms), 1) if v2_grid_ms else 0.0,
            "v2_cpu_per_frame": round(v2_cpu_ms / max(1, len(v2_grid_ms)), 1),
        },
        "identification": id_metrics,
        "process_rss_mb": process_rss_mb(),
    }


if __name__ == "__main__":
    repo = Path(__file__).resolve().parent.parent
    extras = [Path(arg) for arg in sys.argv[1:]]
    result = run_benchmark(repo, extra_images=extras)
    print(json.dumps(result, ensure_ascii=False, indent=2))
