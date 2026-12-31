"""Compute CapFrameX frame, sensor and interval diagnostics locally. Python 3.9+."""
from pathlib import Path
from statistics import fmean
from collections import Counter
import csv, sys, json, math

SENSORS = {
    "cpu_total_pct": "/amdcpu/0/load/0",
    "cpu_max_pct": "/amdcpu/0/load/1",
    "gpu_core_pct": "/gpu-amd/0/load/0",
    "gpu_tbp_w": "/gpu-amd/0/power/1",
    "gpu_clock_mhz": "/gpu-amd/0/clock/0",
    "gpu_temp_c": "/gpu-amd/0/temperature/0",
    "cpu_clock_mhz": "/amdcpu/0/clock/3",
    "cpu_temp_c": "/amdcpu/0/temperature/2",
    "cpu_package_w": "/amdcpu/0/power/0",
}


def check(test, error):
    if not test:
        raise ValueError(error)


def pct(v, prob):
    x = sorted(v)
    j = (len(x) - 1) * prob
    return x[math.floor(j)] + (j % 1) * (x[math.ceil(j)] - x[math.floor(j)])


def rounded(x):
    return round(x, 6) if isinstance(x, float) else x


def table(path, rows):
    if not rows:
        return
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        w.writeheader()
        for row in rows:
            w.writerow({k: rounded(v) for k, v in row.items()})


def compute(path):
    d = json.loads(path.read_text(encoding="utf-8-sig"))
    check(len(d["Runs"]) == 1, "Expected one run per file")
    run = d["Runs"][0]
    cap = run["CaptureData"]
    t = cap["TimeInSeconds"]
    f = cap["MsBetweenPresents"]
    cpu = cap["CpuActive"]
    g = cap["GpuActive"]
    api = cap["MsInPresentAPI"]
    dc = cap["MsBetweenDisplayChange"]
    until = cap["MsUntilDisplayed"]
    z = run.get("SensorData2") or {}
    st = z.get("MeasureTime", {}).get("Values", [])
    name = path.stem
    check(
        all(len(arr) == len(t) for arr in [f, cpu, g, api, dc, until, cap["PresentMode"], cap["Dropped"]]),
        "Array length mismatch",
    )
    check(all(math.isfinite(x) and x > 0 for x in f), "Invalid interval")
    check(all(x < y for x, y in zip(t, t[1:])), "Non-monotonic time")
    err = max(abs(f[i] - cpu[i] - api[i - 1]) for i in range(1, len(f)))
    details = dict(
        file=name,
        frame_count=len(t),
        first_t=t[0],
        last_t=t[-1],
        summed_ms=sum(f),
        process=d["Info"]["ProcessName"],
        mode=d["Info"]["PresentationMode"],
        present_mode_counts=str(dict(Counter(cap["PresentMode"]))),
        dropped_flags=sum(cap["Dropped"]),
        n_sensors=len(st),
        max_residual_error_us=err * 1000,
    )

    def group(label, start, end):
        ids = [i for i, x in enumerate(t) if start <= x < end]
        if not ids:
            return None
        x = [f[i] for i in ids]
        tot = sum(x)
        y = sorted(x, reverse=True)
        long = [i for i in ids if f[i] >= 50]
        slow = [i for i in ids if f[i] > 1000 / 60]
        gap = [(t[b] - t[a]) * 1000 for a, b in zip(long, long[1:])]
        ds = [dc[i] for i in ids]
        positives = [e for e in ds if e > 0]
        in_sensor = [i for i, s in enumerate(st) if start <= s < end]

        def avg(a):
            return fmean(a[i] for i in ids)

        def low(k):
            return 1000 / fmean(y[: math.ceil(len(y) * k)])

        row = dict(
            file=name,
            window=label,
            start_s=start,
            end_s=end if math.isfinite(end) else t[-1],
            frames=len(x),
            sum_interval_ms=tot,
            avg_fps=1000 * len(x) / tot,
            low1_fps=low(0.01),
            low01_fps=low(0.001),
            mean_ms=fmean(x),
            p50_ms=pct(x, 0.5),
            p95_ms=pct(x, 0.95),
            p99_ms=pct(x, 0.99),
            p999_ms=pct(x, 0.999),
            max_ms=max(x),
            over16_67=len(slow),
            ge33_33=sum(s >= 1000 / 30 for s in x),
            ge50=len(long),
            ge100=sum(s >= 100 for s in x),
            ge200=sum(s >= 200 for s in x),
            share_time_ge50_pct=100 * sum(f[i] for i in long) / tot,
            share_count_ge50_pct=100 * len(long) / len(x),
            median_gap_ge50_ms=pct(gap, 0.5) if gap else None,
            q1_gap_ge50_ms=pct(gap, 0.25) if gap else None,
            q3_gap_ge50_ms=pct(gap, 0.75) if gap else None,
            previous_api_ms=fmean(api[i - 1] for i in ids if i) if ids[-1] else None,
            cpu_active_ms=avg(cpu),
            gpu_active_ms=avg(g),
            gpu_active_p99_ms=pct([g[i] for i in ids], 0.99),
            gpu_active_sum_ratio_pct=100 * sum(g[i] for i in ids) / tot,
            present_api_ms=avg(api),
            display_zero=sum(dc[i] == 0 and until[i] == 0 for i in ids),
            display_zero_pct=100 * sum(dc[i] == 0 and until[i] == 0 for i in ids) / len(ids),
            display_p99_ms=pct(ds, 0.99),
            display_nonzero_p99_ms=pct(positives, 0.99) if positives else None,
            display_ge50=sum(s >= 50 for s in ds),
            dropped=sum(cap["Dropped"][i] for i in ids),
            approx_11_2ms_multiples=sum(abs(round(f[i] / 11.2) * 11.2 - f[i]) <= 2 for i in slow),
            sensor_count=len(in_sensor),
        )
        for k, sk in SENSORS.items():
            a = z.get(sk, {}).get("Values", [])
            row[k] = fmean(a[i] for i in in_sensor) if in_sensor and len(a) == len(st) else None
        return row

    slabs = [
        ("whole", 0, math.inf),
        ("0to20", 0, 20),
        ("common", 10, 40),
        ("trim7", 7, 40),
        ("common_early", 10, 25),
        ("common_late", 25, 40),
        ("trim10", 10, math.inf),
        ("pair", 10, 60),
        ("10to20", 10, 20),
        ("20to40", 20, 40),
        ("40to60", 40, 60),
        ("60toEnd", 60, math.inf),
    ]
    summary = [group(k, lo, hi) for k, lo, hi in slabs if t[-1] >= hi or (not math.isfinite(hi) and t[-1] > lo)]
    series = [group("second", i, i + 1) for i in range(math.floor(t[-1]))]
    series = [row for row in series if row]
    events = [
        dict(
            file=name,
            index=i,
            t_s=t[i],
            present_ms=f[i],
            cpu_active_ms=cpu[i],
            previous_api_ms=api[i - 1] if i else None,
            gpu_active_ms=g[i],
            api_ms=api[i],
            display_change_ms=dc[i],
            time_to_display_ms=until[i],
            in_common=10 <= t[i] < 40,
        )
        for i in range(len(f))
        if f[i] >= 50
    ]
    compact = [[round(t[i], 6), round(f[i], 4), round(g[i], 4), round(cpu[i], 4), round(dc[i], 4)] for i in range(len(f))]
    return details, summary, series, events, compact


def build(paths, out):
    out.mkdir(exist_ok=True, parents=True)
    runs = [compute(p) for p in paths]
    for idx, name in enumerate(("runs", "metrics", "per-second", "delays-50ms")):
        rows = [r[0] for r in runs] if idx == 0 else [row for r in runs for row in r[idx]]
        table(out / (name + ".csv"), rows)
    for r in runs:
        for row in r[1]:
            if row["window"] == "common":
                print(
                    row["file"],
                    "10-40s FPS / low1 / low0.1 / p99 / >=50ms",
                    *(round(row[k], 3) for k in ("avg_fps", "low1_fps", "low01_fps", "p99_ms", "ge50")),
                )
    return runs


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit("python analyze.py OUTPUT_FOLDER INPUT1.json [INPUT2.json ...]")
    build([Path(p) for p in sys.argv[2:]], Path(sys.argv[1]))
