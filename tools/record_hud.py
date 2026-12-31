"""Optional Play Assistant 4.8.21 diagnostics sampler. Standard library only.
Read-only GET to 127.0.0.1. Does not control either app or alter any setting.
"""
import argparse
import csv
import datetime as dt
import http.client
import json
import time
from pathlib import Path

FIELDS = """
diag_generation diag_elapsed_ms ephemeral_overrides_active
master_enabled compass_visible compass_visible_ms render_marker_config
compass_display_mode compass_peek_active
requested_capture_backend capture_backend requested_compositor_backend compositor_backend
dxgi_duplication_active dxgi_holding_frame
beacon_detect_enabled polar_calibration_enabled
governor_state governor_throttle_count
compass_poll_ms compass_frames
compass_capture_attempts compass_capture_successes compass_capture_failures compass_capture_fallbacks
compass_detect_attempts compass_detect_successes compass_detect_failures
compass_stale_gen_discards compass_last_frame_seq compass_prev_slot_reuses
compass_capture_us compass_detect_us compass_render_us compass_submit_us compass_submit_inclusive_us
compass_slot_age_last_us compass_e2e_last_us
compass_capture_p99_us compass_detect_p99_us compass_render_p99_us compass_submit_p99_us
compass_slot_age_p99_us compass_e2e_p99_us
compass_ema_total_us
compass_sprite_uploads compass_sprite_moves compass_dcomp_commits compass_submit_failures
compass_dxgi_unchanged_skips dxgi_access_lost_count compass_rate_limited_skips
map_indicator_probes map_full_captures full_screen_captures ocr_invocations
compass_beacons_visible compass_beacon_heading_assists compass_beacon_pos_fixes
""".split()


def get_status(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.75)
    try:
        conn.request("GET", "/api/diagnostics/hud")
        res = conn.getresponse()
        if res.status != 200:
            raise ValueError("HTTP %s" % res.status)
        data = json.loads(res.read(131072))
        if data["engine"] != "pure_rust_phase_c_inprocess" or not isinstance(data["telemetry"], dict):
            raise ValueError("Unexpected endpoint")
        return data
    finally:
        conn.close()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--seconds", type=int, default=90)
    cli.add_argument("--port", type=int, default=39421)
    cli.add_argument("--interval", type=float, default=1.0)
    args = cli.parse_args()
    if not (1 <= args.port <= 65535 and 1 <= args.seconds <= 1800 and 0.5 <= args.interval <= 10):
        cli.error("Check port, seconds (1 to 1800) and interval (0.5 to 10).")
    out = Path.cwd() / dt.datetime.now(dt.timezone.utc).strftime("hud-%Y%m%d-%H%M%S-%f.csv")
    rows = []
    start = time.monotonic()
    try:
        while time.monotonic() - start < args.seconds:
            stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")
            t = time.monotonic()
            row = dict(utc=stamp, elapsed_ms=round((t - start) * 1000), status="ok", mode="")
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
                print("Recording", row["mode"], "for", args.seconds, "seconds.", flush=True)
            delay = min(args.interval, start + args.seconds - t) - (time.monotonic() - t)
            time.sleep(max(0, delay))
    except KeyboardInterrupt:
        pass
    finally:
        if rows:
            with out.open("x", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            print("Saved", len(rows), "samples to", out)


if __name__ == "__main__":
    main()
