"""Score three same-build HUD OFF / ON CapFrameX pairs across full 60s and segmented rotation windows.
Scores `common` ([10,40)s) for 40s+ captures, and additionally scores `whole` ([0,end)),
`0to20` (stationary), `20to40` (slow rotation), and `40to60` (fast rotation) whenever 60s captures
are provided so fast-turn spikes/drops in 40~60s are never hidden.
Run from the command line with Python 3.9+ and analyze.py in the same directory.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median

from analyze import compute, table

ORDERED_WINDOWS = (
    ("common", "10~40s (legacy common)"),
    ("whole", "0~end (full capture)"),
    ("0to20", "0~20s (stationary)"),
    ("20to40", "20~40s (slow rotation)"),
    ("40to60", "40~60s (fast rotation)"),
)


def load_windows(path, seen):
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    info = raw["Info"]
    if info["ProcessName"].lower() != "hunger-win64-shipping.exe":
        raise ValueError(f"{path.name}: wrong process")
    if len(raw["Runs"]) != 1:
        raise ValueError(f"{path.name}: expected one run")
    cap = raw["Runs"][0]["CaptureData"]
    times, intervals = cap["TimeInSeconds"], cap["MsBetweenPresents"]
    if not times or not all(math.isfinite(t) for t in times) or not 0 <= times[0] < 1 or times[-1] < 40:
        raise ValueError(f"{path.name}: record from the start through 40 s or longer")
    digest = hashlib.sha256(json.dumps([times, intervals], separators=(",", ":")).encode()).digest()
    if digest in seen:
        raise ValueError(f"{path.name}: repeated recording")
    seen.add(digest)
    rows = compute(path)[1]
    by_win = {r["window"]: r for r in rows if r}
    if "common" not in by_win:
        raise ValueError(f"{path.name}: missing [10,40) window")
    for wkey, item in by_win.items():
        if wkey in {w for w, _ in ORDERED_WINDOWS}:
            for k in ("avg_fps", "low1_fps", "p99_ms", "ge50"):
                if not math.isfinite(item[k]):
                    raise ValueError(f"{path.name} [{wkey}]: invalid {k}")
    return by_win


def difference(off, on):
    return {
        "avg_fps_retained_pct": 100 * on["avg_fps"] / off["avg_fps"],
        "low1_retained_pct": 100 * on["low1_fps"] / off["low1_fps"],
        "p99_extra_ms": on["p99_ms"] - off["p99_ms"],
        "ge50_extra": on["ge50"] - off["ge50"],
    }


def evaluate(rows, ge50_limit=1):
    if len(rows) != 3:
        raise ValueError("Three independent OFF/ON pairs required")
    mid = {k: median(row[k] for row in rows) for k in rows[0]}
    checks = {
        "avg": mid["avg_fps_retained_pct"] >= 95,
        "low1": mid["low1_retained_pct"] >= 90,
        "p99": mid["p99_extra_ms"] <= 2,
        "ge50": mid["ge50_extra"] <= ge50_limit,
    }
    return mid, checks


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("paths", nargs=6, type=Path, help="OFF1 ON1 OFF2 ON2 OFF3 ON3")
    p.add_argument("--csv", type=Path, help="Optional new summary file")
    p.add_argument(
        "--require-60s",
        action="store_true",
        help="Fail if any input recording is shorter than 60s (missing 40to60 fast-rotation window)",
    )
    args = p.parse_args()
    if args.csv and args.csv.exists():
        p.error("Output file already exists. Use a new filename.")
    try:
        seen = set()
        runs = [load_windows(path, seen) for path in args.paths]
        has_40to60 = all("40to60" in r for r in runs)
        if args.require_60s and not has_40to60:
            raise ValueError("All 6 recordings must cover >= 60 s so [40,60) fast rotation is scored")

        csv_rows = []
        window_verdicts = {}
        for wkey, wdesc in ORDERED_WINDOWS:
            if not all(wkey in r for r in runs):
                continue
            pairs = [difference(runs[k][wkey], runs[k + 1][wkey]) for k in (0, 2, 4)]
            ge50_lim = 2 if wkey == "whole" and has_40to60 else 1
            mid, checks = evaluate(pairs, ge50_limit=ge50_lim)
            window_verdicts[wkey] = checks
            print(f"[{wkey}] {wdesc}")
            for i, v in enumerate(pairs):
                row = dict(window=wkey, pair=str(i + 1), **v)
                csv_rows.append(row)
                print("  " + "  ".join(f"{k}={val:.3f}" if isinstance(val, float) else f"{k}={val}" for k, val in row.items()))
            mrow = dict(window=wkey, pair="median", **mid)
            csv_rows.append(mrow)
            print("  " + "  ".join(f"{k}={val:.3f}" if isinstance(val, float) else f"{k}={val}" for k, val in mrow.items()))
            print(f"  Metrics[{wkey}]: {checks}")

        if args.csv:
            table(args.csv, csv_rows)
    except (OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
        p.error(str(exc))

    # Gate pass requires BOTH legacy `common` (10~40s) AND, whenever present, `0to20`, `20to40`, `40to60`, and `whole`!
    all_ok = all(all(ch.values()) for ch in window_verdicts.values())
    print("WindowVerdicts:", {w: all(ch.values()) for w, ch in window_verdicts.items()})
    print("Numbers only. Check HUD visibility, backend, comparable scene and independent display data.")
    if not all_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
