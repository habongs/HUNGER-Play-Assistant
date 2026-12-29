"""Play Assistant v4.8.21+ HUD Diagnostics CSV Recorder & Optional A/B Mode Switcher.

Standard library only. 100% compatible with `record_hud.py` CSV columns while adding
v4.8.21 disjoint P99 stage latencies, DComp commit counts, E2E capture->submit age,
and DXGI session/hold flags.

Usage examples:
  1) Pure read-only 60s sampler (does not alter any setting):
     python tools/record_hud_diag.py --seconds 60

  2) Switch mode/backend before recording 35s, then auto-restore `full` when done:
     python tools/record_hud_diag.py --seconds 35 --set-mode capture_only --capture-backend dxgi_duplication --tag cap_dxgi --restore-full
     python tools/record_hud_diag.py --seconds 35 --set-mode capture_only --capture-backend dxgi_duplication_hold --tag cap_dxgi_hold --restore-full
     python tools/record_hud_diag.py --seconds 35 --set-mode capture_only --capture-backend gdi_bitblt --tag cap_gdi --restore-full
     python tools/record_hud_diag.py --seconds 35 --set-mode render_only --tag render_moving --restore-full
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import http.client
import json
import time
from pathlib import Path

FIELDS = """
master_enabled compass_visible compass_display_mode compass_peek_active
capture_backend compositor_backend dxgi_duplication_active dxgi_holding_frame
beacon_detect_enabled polar_calibration_enabled
governor_state governor_throttle_count
compass_poll_ms compass_frames compass_capture_samples compass_detect_samples
compass_capture_us compass_detect_us compass_render_us compass_submit_us compass_e2e_last_us
compass_capture_p99_us compass_detect_p99_us compass_render_p99_us compass_submit_p99_us compass_e2e_p99_us
compass_ema_total_us
compass_sprite_uploads compass_sprite_moves compass_dcomp_commits compass_submit_failures
compass_dxgi_unchanged_skips dxgi_access_lost_count compass_rate_limited_skips
map_indicator_probes map_full_captures full_screen_captures ocr_invocations
compass_beacons_visible compass_beacon_heading_assists compass_beacon_pos_fixes
""".split()


def _request_json(port: int, method: str, path: str, body: dict | None = None) -> dict:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        conn.request(method, path, body=payload, headers=headers)
        res = conn.getresponse()
        raw = res.read(262144)
        if res.status != 200:
            raise ValueError(f"HTTP {res.status}: {raw.decode('utf-8', 'replace')}")
        return json.loads(raw)
    finally:
        conn.close()


def get_status(port: int) -> dict:
    data = _request_json(port, "GET", "/api/diagnostics/hud")
    if data.get("engine") != "pure_rust_phase_c_inprocess" or not isinstance(data.get("telemetry"), dict):
        raise ValueError("Unexpected /api/diagnostics/hud response")
    return data


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--seconds", type=int, default=60)
    cli.add_argument("--port", type=int, default=39421)
    cli.add_argument("--interval", type=float, default=1.0)
    cli.add_argument("--tag", type=str, default="")
    cli.add_argument("--set-mode", type=str, default="", help="Optional HUD diag mode to apply & reset counters before recording")
    cli.add_argument("--capture-backend", type=str, default="", help="Optional capture_backend to apply before recording")
    cli.add_argument("--compositor-backend", type=str, default="", help="Optional compositor_backend to apply before recording")
    cli.add_argument("--restore-full", action="store_true", help="Restore mode=full and original backends on exit")
    args = cli.parse_args()

    if not (1 <= args.port <= 65535 and 1 <= args.seconds <= 1800 and 0.25 <= args.interval <= 10):
        cli.error("Check port, seconds (1..1800) and interval (0.25..10).")

    orig_settings: dict = {}
    if args.capture_backend or args.compositor_backend or args.restore_full:
        orig_settings = _request_json(args.port, "GET", "/api/settings/overlay")

    if args.capture_backend or args.compositor_backend:
        patch: dict = {}
        if args.capture_backend:
            patch["capture_backend"] = args.capture_backend
        if args.compositor_backend:
            patch["compositor_backend"] = args.compositor_backend
        _request_json(args.port, "POST", "/api/settings/overlay", patch)
        time.sleep(0.35)

    if args.set_mode:
        _request_json(args.port, "POST", "/api/diagnostics/hud", {"mode": args.set_mode, "reset_counters": True})
        time.sleep(0.25)

    sfx = f"-{args.tag.strip()}" if args.tag.strip() else ""
    out = Path.cwd() / dt.datetime.now(dt.timezone.utc).strftime(f"hud{sfx}-%Y%m%d-%H%M%S-%f.csv")
    rows: list[dict] = []
    start = time.monotonic()
    try:
        while time.monotonic() - start < args.seconds:
            stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")
            t = time.monotonic()
            row: dict = {"utc": stamp, "elapsed_ms": round((t - start) * 1000), "status": "ok", "mode": ""}
            try:
                data = get_status(args.port)
                row["mode"] = data["hud_diag_mode"]
                tel = data["telemetry"]
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as error:
                if not rows:
                    raise SystemExit(f"Start Play Assistant and check port {args.port}. {error}")
                row["status"], tel = "unavailable", {}
            row["request_ms"] = round((time.monotonic() - t) * 1000, 2)
            row.update({key: tel.get(key) for key in FIELDS})
            rows.append(row)
            if len(rows) == 1:
                print(
                    f"Recording mode={row['mode']} capture={row.get('capture_backend')} "
                    f"compositor={row.get('compositor_backend')} for {args.seconds}s -> {out.name}",
                    flush=True,
                )
            delay = min(args.interval, start + args.seconds - t) - (time.monotonic() - t)
            time.sleep(max(0.0, delay))
    except KeyboardInterrupt:
        pass
    finally:
        if args.restore_full:
            try:
                restore_patch = {}
                if args.capture_backend and orig_settings.get("capture_backend"):
                    restore_patch["capture_backend"] = orig_settings["capture_backend"]
                if args.compositor_backend and orig_settings.get("compositor_backend"):
                    restore_patch["compositor_backend"] = orig_settings["compositor_backend"]
                if restore_patch:
                    _request_json(args.port, "POST", "/api/settings/overlay", restore_patch)
                _request_json(args.port, "POST", "/api/diagnostics/hud", {"mode": "full"})
            except Exception:
                pass
        if rows:
            with out.open("x", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            print("Saved", len(rows), "samples to", out)


if __name__ == "__main__":
    main()
