"""Read-only live gameplay performance & recognition benchmark analyzer (HUNGER-review Ch. 11-12).

Summarizes three empirical measurements without modifying any user SQLite tables or game files:
  1. Frame-time, PresentMode & 1% Low FPS comparison from CapFrameX JSON (`OFF.json` / `ON.json`)
     or Intel PresentMon / CapFrameX CSV logs (`--off <path> --on <path>`).
  2. Real-session subsystem latency percentiles (p50 / p95 / p99) parsed from `desktop.log`.
  3. Held-out screenshot recognition / hold-rate summary (`--screenshots <folder>`) on an isolated
     temporary SQLite backup clone (never mutates personal templates or stock).
"""

from __future__ import annotations

from collections import Counter
import argparse
import csv
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_INVENTORY_REGIONS = frozenset(
    {"stash", "bag", "safe_pocket", "weapon_locker", "field_container", "shop", "stored_weapons"}
)


def _percentiles(values: list[float] | np.ndarray) -> dict[str, float]:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        return {"count": 0, "mean": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0}
    return {
        "count": int(arr.size),
        "mean": round(float(arr.mean()), 2),
        "p50": round(float(np.percentile(arr, 50)), 2),
        "p95": round(float(np.percentile(arr, 95)), 2),
        "p99": round(float(np.percentile(arr, 99)), 2),
    }


def _summarize_frametimes(
    ft: np.ndarray,
    *,
    file_path: Path,
    duration_sec: float | None = None,
    present_modes: list[Any] | None = None,
    dropped: list[Any] | None = None,
) -> dict[str, Any]:
    arr = np.asarray(ft, dtype=np.float64)
    arr = arr[(arr >= 0.2) & (arr <= 5000.0)]
    if arr.size == 0:
        raise ValueError(f"{file_path.name}: 유효한 프레임타임 데이터가 없습니다.")
    dur = float(duration_sec) if duration_sec and duration_sec > 0 else float(arr.sum() / 1000.0)
    avg_fps = 1000.0 / float(arr.mean())
    p99_ms = float(np.percentile(arr, 99))
    p99_fps = 1000.0 / max(1e-6, p99_ms)
    worst_1pct = arr[arr >= p99_ms]
    one_pct_low_avg_fps = 1000.0 / max(1e-6, float(worst_1pct.mean()))

    # Time-weighted 99th percentile (CapFrameX '1% Low Integral')
    ft_sorted = np.sort(arr)
    cum_t = np.cumsum(ft_sorted)
    idx_tw = min(ft_sorted.size - 1, int(np.searchsorted(cum_t, 0.99 * cum_t[-1])))
    one_pct_low_integral_fps = 1000.0 / max(1e-6, float(ft_sorted[idx_tw]))

    # Active gameplay steady-state (excluding >100ms level-load / lobby transition freezes)
    steady = arr[arr < 100.0]
    steady_avg_fps = 1000.0 / float(steady.mean()) if steady.size else avg_fps
    steady_p99_fps = 1000.0 / max(1e-6, float(np.percentile(steady, 99))) if steady.size else p99_fps

    out: dict[str, Any] = {
        "file": str(file_path),
        "duration_sec": round(dur, 2),
        "frames": int(arr.size),
        "avg_fps": round(avg_fps, 2),
        "p99_fps": round(p99_fps, 2),
        "one_pct_low_avg_fps": round(one_pct_low_avg_fps, 2),
        "one_pct_low_integral_fps": round(one_pct_low_integral_fps, 2),
        "steady_no_load_avg_fps": round(steady_avg_fps, 2),
        "steady_no_load_p99_fps": round(steady_p99_fps, 2),
        "stutters_over_25ms": int((arr > 25.0).sum()),
        "stutters_over_50ms": int((arr > 50.0).sum()),
        "frametime_ms": _percentiles(arr),
    }
    if dropped is not None:
        out["dropped_frames"] = int(sum(bool(x) for x in dropped))
    if present_modes:
        pm_cnt = Counter(present_modes)
        total_pm = max(1, len(present_modes))
        hw_indep = int(pm_cnt.get(4, 0) + pm_cnt.get("Hardware Composed: Independent Flip", 0) + pm_cnt.get("Hardware: Independent Flip", 0))
        out["present_modes"] = {str(k): int(v) for k, v in pm_cnt.items()}
        out["hardware_independent_flip_pct"] = round(100.0 * hw_indep / total_pm, 2)
    return out


def analyze_capture_file(file_path: Path) -> dict[str, Any]:
    """Parse either CapFrameX native `.json` session or PresentMon/CapFrameX `.csv`."""
    if file_path.suffix.lower() == ".json":
        data = json.loads(file_path.read_text(encoding="utf-8-sig"))
        runs = data.get("Runs") or []
        if not runs:
            raise ValueError(f"{file_path.name}: Runs 배열이 비어 있습니다.")
        all_ft: list[float] = []
        all_pm: list[Any] = []
        all_drop: list[Any] = []
        total_dur = 0.0
        for r in runs:
            cd = r.get("CaptureData") or {}
            ft = cd.get("MsBetweenPresents") or []
            t_sec = cd.get("TimeInSeconds") or []
            all_ft.extend(float(x) for x in ft)
            all_pm.extend(cd.get("PresentMode") or [])
            all_drop.extend(cd.get("Dropped") or [])
            if len(t_sec) >= 2:
                total_dur += float(t_sec[-1]) - float(t_sec[0])
        res = _summarize_frametimes(
            np.asarray(all_ft, dtype=np.float64),
            file_path=file_path,
            duration_sec=total_dur,
            present_modes=all_pm,
            dropped=all_drop,
        )
        info = data.get("Info") or {}
        res["hardware"] = {
            "cpu": info.get("Processor"),
            "gpu": info.get("GPU"),
            "os": info.get("OS"),
            "captured_at": info.get("CreationDate"),
        }
        return res

    frame_times_ms: list[float] = []
    col_candidates = ("MsBetweenPresents", "msBetweenPresents", "FrameTime", "frametime", "CPUFrameTime")
    with file_path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
        lines = (line for line in f if not line.lstrip().startswith("//"))
        reader = csv.DictReader(lines)
        target_col = next((c for c in (reader.fieldnames or ()) if c and c.strip() in col_candidates), None)
        if target_col is None:
            raise ValueError(f"{file_path.name}: MsBetweenPresents / FrameTime 열을 찾을 수 없습니다.")
        for row in reader:
            raw = row.get(target_col)
            if raw:
                try:
                    frame_times_ms.append(float(raw))
                except ValueError:
                    continue
    return _summarize_frametimes(np.asarray(frame_times_ms, dtype=np.float64), file_path=file_path)


def analyze_desktop_log(log_path: Path) -> dict[str, Any]:
    """Extract p50/p95/p99 subsystem timings from `desktop.log`."""
    if not log_path.is_file():
        return {"found": False, "path": str(log_path)}
    hover_ok: list[float] = []
    hover_icon_first: list[float] = []
    hover_miss: list[float] = []
    full_slot: list[float] = []
    map_open: list[float] = []

    re_hover = re.compile(r"Hover (OK|MISS): engine=([^\s]+).*?total=([0-9.]+)ms")
    re_fslot = re.compile(r"Full-slot overlay shown:.*?([0-9.]+)ms\s*$")
    re_map = re.compile(r"Map quest overlay shown:.*?\(([0-9.]+)ms\)")

    for line in log_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m_h = re_hover.search(line)
        if m_h:
            kind, eng, ms_s = m_h.group(1), m_h.group(2), float(m_h.group(3))
            if kind == "OK":
                hover_ok.append(ms_s)
                if "icon_first" in eng:
                    hover_icon_first.append(ms_s)
            else:
                hover_miss.append(ms_s)
            continue
        m_f = re_fslot.search(line)
        if m_f:
            full_slot.append(float(m_f.group(1)))
            continue
        m_m = re_map.search(line)
        if m_m:
            map_open.append(float(m_m.group(1)))

    return {
        "found": True,
        "path": str(log_path),
        "hover_ok_ms": _percentiles(hover_ok),
        "hover_icon_first_ms": _percentiles(hover_icon_first),
        "hover_miss_ms": _percentiles(hover_miss),
        "full_slot_ms": _percentiles(full_slot),
        "map_open_ms": _percentiles(map_open),
    }


def evaluate_heldout_screenshots(folder: Path, db_path: Path | None = None) -> dict[str, Any]:
    """Run VisionV2Engine read-only over a folder of Steam screenshots using a temporary DB clone."""
    from auto_stock_sync import extract_inventory_capacities
    from core import vision_ops as cv2
    from store import Store
    from vision_v2.engine import VisionV2Engine

    imgs = sorted(
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp")
    )
    if not imgs:
        return {"images": 0, "error": f"{folder}: 이미지 파일(.png/.jpg)이 없습니다."}

    td = tempfile.mkdtemp()
    tmp_db = Path(td) / "eval_clone.sqlite3"
    if db_path and db_path.is_file() and db_path.stat().st_size > 0:
        src_conn = sqlite3.connect(str(db_path))
        dst_conn = sqlite3.connect(str(tmp_db))
        src_conn.backup(dst_conn)
        dst_conn.close()
        src_conn.close()
        st = Store(tmp_db)
    else:
        st = Store(":memory:")
    try:
        eng = VisionV2Engine(st, high_price=1000, allow_ocr_fallback=False)
        visible_occupied = 0
        confirmed = 0
        uncertain_held = 0
        occluded_held = 0
        screen_counts: dict[str, int] = {}
        latencies: list[float] = []
        capacities_read: dict[str, dict[str, int | None]] = {}
        for img_p in imgs:
            buf = np.fromfile(str(img_p), dtype=np.uint8)
            bgr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            if bgr is None:
                continue
            res = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=False, read_qty=True)
            latencies.append(float(res.elapsed_ms))
            screen_counts[res.screen_type] = screen_counts.get(res.screen_type, 0) + 1
            capacities_read[img_p.name] = extract_inventory_capacities(bgr, res, run_header_ocr=True)
            id_map = {(isl.region, isl.cell.row, isl.cell.col): isl for isl in res.identified}
            for g in res.grids:
                if g.region not in _INVENTORY_REGIONS:
                    continue
                for c in g.cells:
                    if c.blocked or c.occluded:
                        occluded_held += 1
                        continue
                    if c.empty:
                        continue
                    visible_occupied += 1
                    isl = id_map.get((g.region, c.row, c.col))
                    m = isl.match if isl else None
                    if m and m.item_id and not m.uncertain and m.score >= 0.86:
                        confirmed += 1
                    else:
                        uncertain_held += 1
        return {
            "images": len(latencies),
            "templates_in_db": len(eng.library.active),
            "screen_types": screen_counts,
            "visible_occupied_slots": visible_occupied,
            "confirmed_high_conf": confirmed,
            "held_uncertain_or_unlearned": uncertain_held,
            "held_occluded": occluded_held,
            "confirmed_rate_pct": round(100.0 * confirmed / max(1, visible_occupied), 2),
            "hold_rate_pct": round(100.0 * uncertain_held / max(1, visible_occupied), 2),
            "capacities_by_image": capacities_read,
            "analyze_ms": _percentiles(latencies),
        }
    finally:
        st.db.close()
        try:
            if tmp_db.exists():
                os.unlink(tmp_db)
            os.rmdir(td)
        except OSError:
            pass


def main() -> int:
    default_dir = Path(os.environ.get("LOCALAPPDATA", "")) / "HungerLocalAssistant"
    default_db = default_dir / "hunger.sqlite3"
    if not default_db.is_file():
        default_db = default_dir / "assistant.sqlite3"

    ap = argparse.ArgumentParser(description="PlayAssistant 실게임 프레임타임(JSON/CSV)·인식 보류율 정량 분석기")
    ap.add_argument("--off", "--csv-off", dest="off_path", type=Path, help="오버레이 OFF 상태의 CapFrameX JSON 또는 PresentMon CSV")
    ap.add_argument("--on", "--csv-on", dest="on_path", type=Path, help="오버레이 ON 상태의 CapFrameX JSON 또는 PresentMon CSV")
    ap.add_argument("--screenshots", type=Path, help="비학습 신규 스팀 스크린샷(F12) 폴더 경로")
    ap.add_argument("--log", type=Path, default=default_dir / "logs" / "desktop.log", help="desktop.log 경로")
    ap.add_argument("--db", type=Path, default=default_db, help="읽기 전용 복제에 사용할 로컬 SQLite DB 경로 (원본 무변경)")
    args = ap.parse_args()

    report: dict[str, Any] = {"desktop_log": analyze_desktop_log(args.log)}
    if args.off_path and args.off_path.is_file():
        report["capture_off"] = analyze_capture_file(args.off_path)
    if args.on_path and args.on_path.is_file():
        report["capture_on"] = analyze_capture_file(args.on_path)
    if "capture_off" in report and "capture_on" in report:
        off, on = report["capture_off"], report["capture_on"]
        report["fps_delta"] = {
            "avg_fps_diff": round(on["avg_fps"] - off["avg_fps"], 2),
            "avg_fps_pct": round(100.0 * (on["avg_fps"] - off["avg_fps"]) / max(1e-6, off["avg_fps"]), 2),
            "p99_fps_diff": round(on["p99_fps"] - off["p99_fps"], 2),
            "p99_fps_pct": round(100.0 * (on["p99_fps"] - off["p99_fps"]) / max(1e-6, off["p99_fps"]), 2),
            "steady_no_load_avg_fps_diff": round(on["steady_no_load_avg_fps"] - off["steady_no_load_avg_fps"], 2),
            "steady_no_load_avg_fps_pct": round(
                100.0 * (on["steady_no_load_avg_fps"] - off["steady_no_load_avg_fps"]) / max(1e-6, off["steady_no_load_avg_fps"]),
                2,
            ),
            "one_pct_low_avg_diff": round(on["one_pct_low_avg_fps"] - off["one_pct_low_avg_fps"], 2),
        }
    if args.screenshots and args.screenshots.is_dir():
        report["heldout_screenshots"] = evaluate_heldout_screenshots(args.screenshots, args.db)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
