"""Game-agnostic Raid / Expedition Profit-Loss & Survival Analytics Ledger (`v2.1.0`).

Builds on profile-isolated `HA_raids` (`economy.py`) to compute:
  - Overall raid count, extraction survival rate, paired revenue/cost/net profit
  - Per-area breakdown (runs, survival %, net profit, average profit per completed run)
  - Best performing area by net profit, formatted using the active `GameSpec.currency`
"""

from __future__ import annotations

from collections import defaultdict
import json
from typing import Any

from core.currency import format_currency
from core.game_spec import GameSpec, get_active_game_spec
from economy import Economy, raid_summary


def _raid_dedup_key_setting(profile_id: int) -> str:
    return f"economy.raid_dedup.p{int(profile_id)}.v1"


def _raid_draft_key_setting(profile_id: int) -> str:
    return f"economy.raid_draft.p{int(profile_id)}.v1"


def load_raid_estimate_draft(store, profile_id: int | None = None) -> dict[str, Any] | None:
    pid = int(getattr(store, "active_profile_id", 1) or 1) if profile_id is None else int(profile_id)
    if not hasattr(store, "get"):
        return None
    raw = store.get(_raid_draft_key_setting(pid), "")
    if not raw:
        return None
    try:
        obj = json.loads(raw)
    except Exception:
        return None
    return obj if isinstance(obj, dict) and obj else None


def clear_raid_estimate_draft(store, profile_id: int | None = None, *, dedup_key: str = "") -> None:
    pid = int(getattr(store, "active_profile_id", 1) or 1) if profile_id is None else int(profile_id)
    if not hasattr(store, "set"):
        return
    cur = load_raid_estimate_draft(store, pid)
    if not cur:
        return
    if dedup_key and str(cur.get("dedup_key") or "") and str(cur.get("dedup_key")) != dedup_key:
        return
    with store.db:
        store.set(_raid_draft_key_setting(pid), "")


def _load_raid_dedup_map(store, profile_id: int) -> dict[str, int]:
    raw = store.get(_raid_dedup_key_setting(profile_id), "")
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
    except Exception:
        return {}
    if not isinstance(obj, dict):
        return {}
    out: dict[str, int] = {}
    for k, v in obj.items():
        if isinstance(k, str) and k and isinstance(v, int) and not isinstance(v, bool) and v > 0:
            out[k] = v
    return out


def _save_raid_dedup_map(store, profile_id: int, mapping: dict[str, int]) -> None:
    # Keep most recent 80 dedup entries so settings row stays tiny
    items = list(mapping.items())[-80:]
    with store.db:
        store.set(_raid_dedup_key_setting(profile_id), json.dumps(dict(items), separators=(",", ":")))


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

    draft = load_raid_estimate_draft(store, store.active_profile_id)
    draft_out = None
    if draft is not None:
        d_rev = draft.get("revenue")
        draft_out = {
            "area": str(draft.get("area") or "미확인"),
            "revenue": d_rev,
            "revenue_formatted": format_currency(int(d_rev), active.currency) if isinstance(d_rev, int) else "—",
            "dedup_key": str(draft.get("dedup_key") or ""),
        }

    return {
        "profile_id": store.active_profile_id,
        "estimate_draft": draft_out,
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
    is_estimate_draft = bool(payload.get("is_estimate_draft") or outcome == "견적")
    revenue = _clean_opt_nonneg_int(payload.get("revenue"), "수익(revenue)")
    cost = _clean_opt_nonneg_int(payload.get("cost"), "비용(cost)")
    raw_id = payload.get("raid_id")
    raid_id = int(raw_id) if raw_id is not None and raw_id != "" else None
    dedup_key = str(payload.get("dedup_key") or "").strip()[:120]
    pid = int(getattr(store, "active_profile_id", 1) or 1)
    if is_estimate_draft:
        from economy import _name as _validate_name

        clean_draft_area = _validate_name(area) if area else "미확인"
        prev_draft = load_raid_estimate_draft(store, pid)
        was_same = bool(
            prev_draft
            and dedup_key
            and str(prev_draft.get("dedup_key") or "") == dedup_key
        )
        draft_payload = {
            "area": clean_draft_area,
            "revenue": revenue,
            "cost": cost,
            "dedup_key": dedup_key,
        }
        with store.db:
            store.set(_raid_draft_key_setting(pid), json.dumps(draft_payload, ensure_ascii=False, separators=(",", ":")))
        store.invalidate_caches()
        return {
            "ok": True,
            "raid_id": None,
            "is_estimate_draft": True,
            "deduplicated": was_same,
            "analytics": build_raid_analytics(store, spec=spec),
        }

    dedup_map: dict[str, int] = {}
    if raid_id is None and dedup_key:
        dedup_map = _load_raid_dedup_map(store, pid)
        existing_id = dedup_map.get(dedup_key)
        if existing_id is not None:
            exists_row = store.db.execute(
                "SELECT id FROM HA_raids WHERE id=? AND profile_id=?",
                (int(existing_id), pid),
            ).fetchone()
            if exists_row is not None:
                raid_id = int(existing_id)

    econ = Economy(store)
    saved_id = econ.record_raid(area, outcome, revenue, cost, raid_id=raid_id)
    if dedup_key:
        dedup_map[dedup_key] = int(saved_id)
        _save_raid_dedup_map(store, pid, dedup_map)
    store.invalidate_caches()
    return {
        "ok": True,
        "raid_id": int(saved_id),
        "deduplicated": bool(dedup_key and raid_id is not None),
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
