"""Game-agnostic Raid / Expedition Profit-Loss & Survival Analytics Ledger (`v2.1.0`).

Builds on profile-isolated `HA_raids` (`economy.py`) to compute:
  - Overall raid count, extraction survival rate, paired revenue/cost/net profit
  - Per-area breakdown (runs, survival %, net profit, average profit per completed run)
  - Best performing area by net profit, formatted using the active `GameSpec.currency`
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from core.currency import format_currency
from core.game_spec import GameSpec, get_active_game_spec
from economy import Economy, raid_summary


def _clean_opt_nonneg_int(val: Any, label: str) -> int | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        raise ValueError(f"{label} 값은 0 이상의 정수여야 합니다.")
    try:
        iv = int(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 값은 0 이상의 정수여야 합니다.") from exc
    if iv < 0:
        raise ValueError(f"{label} 값은 0 이상이어야 합니다.")
    return iv


def build_raid_analytics(
    store,
    *,
    spec: GameSpec | None = None,
    limit: int = 40,
) -> dict[str, Any]:
    """Return profile-scoped raid ledger rows and area-level survival/profit analytics."""
    active = spec or get_active_game_spec()
    econ = Economy(store)
    rows = econ.raids(include_unassigned=False)
    summary = raid_summary(rows)

    total_runs = int(summary["count"])
    escaped = int(summary["escaped"])
    died = int(summary["died"])
    decided = escaped + died
    survival_pct = round((escaped / decided) * 100.0, 1) if decided > 0 else None

    rev = summary.get("revenue")
    cost = summary.get("cost")
    net = summary.get("net")
    complete_cnt = int(summary.get("complete") or 0)
    avg_net = int(round(net / complete_cnt)) if (net is not None and complete_cnt > 0) else None

    by_area_raw: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        by_area_raw[str(r["area"])].append(r)

    area_stats: list[dict[str, Any]] = []
    for area_name, arows in by_area_raw.items():
        asum = raid_summary(arows)
        a_esc = int(asum["escaped"])
        a_died = int(asum["died"])
        a_dec = a_esc + a_died
        a_surv = round((a_esc / a_dec) * 100.0, 1) if a_dec > 0 else None
        a_net = asum.get("net")
        a_comp = int(asum.get("complete") or 0)
        a_avg = int(round(a_net / a_comp)) if (a_net is not None and a_comp > 0) else None
        area_stats.append(
            {
                "area": area_name,
                "runs": int(asum["count"]),
                "escaped": a_esc,
                "died": a_died,
                "survival_pct": a_surv,
                "net": a_net,
                "net_formatted": format_currency(a_net, active.currency) if a_net is not None else "—",
                "avg_net": a_avg,
                "avg_net_formatted": format_currency(a_avg, active.currency) if a_avg is not None else "—",
            }
        )

    area_stats.sort(key=lambda x: (x["net"] if x["net"] is not None else -10**15, x["runs"]), reverse=True)
    best_area = area_stats[0]["area"] if (area_stats and (area_stats[0]["net"] or 0) > 0) else ""

    safe_limit = max(1, min(int(limit), 200))
    recent = [
        {
            "id": int(r["id"]),
            "seen": str(r["seen"] or ""),
            "area": str(r["area"]),
            "outcome": str(r["outcome"]),
            "revenue": r["revenue"],
            "revenue_formatted": format_currency(r["revenue"], active.currency) if r["revenue"] is not None else "—",
            "cost": r["cost"],
            "cost_formatted": format_currency(r["cost"], active.currency) if r["cost"] is not None else "—",
            "net": r["net"],
            "net_formatted": format_currency(r["net"], active.currency) if r["net"] is not None else "—",
        }
        for r in rows[:safe_limit]
    ]

    return {
        "profile_id": store.active_profile_id,
        "summary": {
            "total_runs": total_runs,
            "escaped": escaped,
            "died": died,
            "survival_pct": survival_pct,
            "paired_runs": complete_cnt,
            "total_revenue": rev,
            "total_revenue_formatted": format_currency(rev, active.currency) if rev is not None else "—",
            "total_cost": cost,
            "total_cost_formatted": format_currency(cost, active.currency) if cost is not None else "—",
            "total_net": net,
            "total_net_formatted": format_currency(net, active.currency) if net is not None else "—",
            "avg_net": avg_net,
            "avg_net_formatted": format_currency(avg_net, active.currency) if avg_net is not None else "—",
            "best_area": best_area,
        },
        "areas": area_stats,
        "raids": recent,
    }


def record_raid_entry(
    store,
    payload: dict[str, Any],
    *,
    spec: GameSpec | None = None,
) -> dict[str, Any]:
    """Insert or update a profile-scoped raid observation and return updated analytics."""
    if not isinstance(payload, dict):
        raise ValueError("JSON 객체 본문이 필요합니다.")
    area = str(payload.get("area") or "").strip()
    outcome = str(payload.get("outcome") or "탈출").strip()
    revenue = _clean_opt_nonneg_int(payload.get("revenue"), "수익(revenue)")
    cost = _clean_opt_nonneg_int(payload.get("cost"), "비용(cost)")
    raw_id = payload.get("raid_id")
    raid_id = int(raw_id) if raw_id is not None and raw_id != "" else None

    econ = Economy(store)
    saved_id = econ.record_raid(area, outcome, revenue, cost, raid_id=raid_id)
    store.invalidate_caches()
    return {
        "ok": True,
        "raid_id": int(saved_id),
        "analytics": build_raid_analytics(store, spec=spec),
    }


def delete_raid_entry(
    store,
    raid_id: int,
    *,
    spec: GameSpec | None = None,
) -> dict[str, Any]:
    """Delete a raid row belonging to the active profile."""
    pid = store.active_profile_id
    with store.db:
        cur = store.db.execute(
            "DELETE FROM HA_raids WHERE id=? AND profile_id=?",
            (int(raid_id), pid),
        )
    if not cur.rowcount:
        raise KeyError(f"출격 기록을 찾을 수 없습니다: {raid_id}")
    store.invalidate_caches()
    return {
        "ok": True,
        "deleted_id": int(raid_id),
        "analytics": build_raid_analytics(store, spec=spec),
    }
