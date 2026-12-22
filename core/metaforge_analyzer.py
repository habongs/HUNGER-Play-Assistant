"""High-Reliability MetaForge HUNGER Consensus & Build Pattern Analyzer (`v3.2.0`).

Transforms raw locally cached MetaForge data (`HA_MF_*`) into statistically validated,
noise-filtered consensus intelligence:
  1. Rule Validation & Quality Filtering:
     - Rejects incomplete stubs (< 25 pts) and impossible over-cap allocations (> 91 pts).
     - Verifies per-node max ranks, parent `requires` prerequisites, cumulative 5-pt/tier
       tree unlock gates, and Tier-8 capstone constraints.
     - Deduplicates near-identical builds (Jaccard >= 0.90) and caps single-author spam
       (<= 2 builds per author per character group).
  2. Statistical Reliability Weighting:
     - Combines rule validity, log-dampened community upvotes, point completeness, and
       patch-date recency decay.
     - Ranks skills using **Wilson Score 95% Confidence Lower Bound** over Kish's
       effective sample size `n_eff = (sum w)^2 / sum(w^2)` so small-sample 100% flukes
       never outrank high-confidence staples.
  3. Multi-Angle Commonality Extraction (Strictly Non-Combat per `AGENTS.md` Rule #2):
     - Universal non-combat core (`Cunning`, `Physiology`, `Survival`) with target rank
       consensus (Full-Rank vs 1pt Value-Dip detection).
     - Per-character (`Living`: Gabriel, Eva, Hugo, Marie, Otto, Serine) consensus +
       character-distinctive high-Lift skills.
     - Non-combat playstyle archetype clustering (`기교·파밍`, `신체·기동·휴대`, `생존·회복`, `균형 유틸`).
     - Non-combat co-occurrence synergy pairs (`Support`, `P(B|A)`, `Lift`).
     - Loadout non-combat utility supply consensus (Bags, Armour/Plates, Medicine, Food/Drink,
       Tools, Keys, Lockbox) — explicitly excluding weapon damage/DPS calculations.

Attribution required by MetaForge guidelines:
  Data source: MetaForge (https://metaforge.app/hunger)
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from typing import Any

from core.metaforge_collector import (
    COMBAT_TREE_SLUGS,
    METAFORGE_ATTRIBUTION_TEXT,
    METAFORGE_ATTRIBUTION_URL,
    MetaForgeStore,
    default_metaforge_dir,
)

NONCOMBAT_TREE_SLUGS: tuple[str, ...] = ("cunning", "physiology", "survival")
TREE_KO_LABELS: dict[str, str] = {
    "cunning": "기교 (Cunning)",
    "physiology": "신체 (Physiology)",
    "survival": "생존 (Survival)",
    "arms": "근접 전투 (Arms · 비전투 정책 제외)",
    "martial": "총기술 (Martial · 비전투 정책 제외)",
}
LIVING_KO_LABELS: dict[str, str] = {
    "gabriel": "가브리엘 (Gabriel)",
    "eva": "에바 (Eva)",
    "hugo": "휴고 (Hugo)",
    "marie": "마리 (Marie)",
    "otto": "오토 (Otto)",
    "serine": "세린 (Serine)",
}
ARCHETYPE_META: dict[str, tuple[str, str]] = {
    "cunning_looting": ("기교 · 파밍·감정·탈출 특화", "Cunning 비중 최우선 — 상자 감정·추가 루팅·비밀 탈출·소음 감소 중심"),
    "physiology_mobility": ("신체 · 휴대 칸·스태미나·기동 특화", "Physiology 비중 최우선 — 가방 칸 확장(무쇠/강철 척추)·지구력·회복 중심"),
    "survival_medic": ("생존 · 회복·함정·유틸 특화", "Survival 비중 최우선 — 응급 회복 속도·함정 탐지·추적/은폐 유틸리티 중심"),
    "balanced_qol": ("균형 비전투 유틸리티 (QoL 하이브리드)", "기교·신체·생존 핵심 가성비 노드를 고르게 배분한 범용 세팅"),
}
NONCOMBAT_LOADOUT_TABS: frozenset[str] = frozenset(
    {"bags", "armour", "medicine", "food-and-drink", "tools", "keys", "maps-and-notes", "valuables"}
)
TAB_KO_LABELS: dict[str, str] = {
    "bags": "가방 · 파우치 (Bags)",
    "armour": "방어구 · 방어판 (Armour)",
    "medicine": "의약품 · 회복 (Medicine)",
    "food-and-drink": "식량 · 음료 (Food & Drink)",
    "tools": "수리 도구 · 장비 (Tools)",
    "keys": "열쇠 (Keys)",
    "maps-and-notes": "지도 · 제작법 · 서신 (Maps & Notes)",
    "materials": "제작 · 채집 재료 (Materials)",
    "quest-items": "퀘스트 아이템 (Quest Items)",
    "valuables": "귀중품 · 전리품 (Valuables)",
    "weapons": "무기 (분류 집계 전용 · 전투 계산 제외)",
    "ammunition": "탄약 (분류 집계 전용 · 전투 계산 제외)",
}

# Local Korean patch skill names cross-mapped to MetaForge GIDs where known
KNOWN_KO_NODE_NAMES: dict[str, str] = {
    "DA_Cunn_Mast02_Discerning": "안목",
    "DA_Cunn_Mast05_Sling": "슬링",
    "DA_Cunn_Mast27_AlternateEscape": "대체 탈출로",
    "DA_Cunn_Mast26_SoftlySoftly": "살금살금",
    "DA_Cunn_Mast04_Scavenge": "수색",
    "DA_Cunn_Mast16_Efficient": "효율성",
    "DA_Cunn_Mast07_AdeptScavenger": "숙련된 수집가",
    "DA_Phys_Mast20_Sneaky": "은밀함",
    "DA_Cunn_Mast25_Pinpoint": "정밀 탐색",
    "DA_Cunn_Mast09_MoneyGrubber": "구두쇠",
    "DA_Cunn_T8_01_HiddenSherpa": "숨겨진 셰르파",
    "DA_Phys_Mast01_IronSpine": "무쇠 척추",
    "DA_Phys_Mast02_Endurance": "지구력",
    "DA_Phys_Mast03_Rest": "휴식",
    "DA_Phys_Mast04_CatchingBreath": "숨 고르기",
    "DA_Phys_Mast14_SteelSpine": "강철 척추",
    "DA_Phys_Mast26_Leap": "도약",
    "DA_Surv_Mast01_LegArmor": "다리 방어구",
    "DA_Surv_Mast02_Quaffing": "들이켜기",
    "DA_Surv_Mast13_Surgeon": "외과의",
    "DA_Surv_Mast07_UnderFire": "포화 속에서",
    "DA_Surv_Mast14_DetectTrap": "함정 탐지",
    "DA_Surv_Mast36_QuickDraw": "빠른 꺼내 들기",
}


def wilson_lower_bound(p_hat: float, n_eff: float, z: float = 1.96) -> float:
    """Wilson score interval lower bound for proportion `p_hat` at effective sample size `n_eff`."""
    if n_eff <= 0.0 or p_hat <= 0.0:
        return 0.0
    p = max(0.0, min(1.0, float(p_hat)))
    n = float(n_eff)
    z2 = z * z
    denom = 1.0 + z2 / n
    center = p + z2 / (2.0 * n)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)
    return max(0.0, (center - margin) / denom)


def effective_sample_size(weights: list[float]) -> float:
    """Kish effective sample size `n_eff = (sum w)^2 / sum(w^2)`."""
    if not weights:
        return 0.0
    s1 = sum(weights)
    s2 = sum(w * w for w in weights)
    if s2 <= 0.0:
        return 0.0
    return (s1 * s1) / s2


def _parse_iso_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    txt = str(raw).strip()
    try:
        if len(txt) == 10 and txt[4] == "-" and txt[7] == "-":
            return datetime.fromisoformat(txt + "T00:00:00+00:00")
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


@dataclass
class ValidatedBuild:
    source_kind: str  # 'mastery_build' | 'loadout'
    record_id: str
    slug: str
    title: str
    living: str
    author_id: str
    author_name: str
    upvotes: int
    updated_at: str
    alloc: dict[str, int]
    total_points: int
    tree_points: dict[str, int]
    noncombat_points: int
    combat_points: int
    archetype: str
    violations: list[str]
    weight: float


def _load_mastery_catalog(store: MetaForgeStore) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    trees: dict[str, dict[str, Any]] = {}
    tree_cum_req: dict[str, dict[int, int]] = {}
    for row in store.db.execute("SELECT * FROM HA_MF_MasteryTree"):
        tiers = json.loads(row["tiers_json"] or "[]")
        cum_map: dict[int, int] = {}
        running = 0
        for t in sorted(tiers, key=lambda x: int(x.get("index", 0))):
            idx = int(t.get("index", 0))
            running += int(t.get("required", 0))
            cum_map[idx] = running
        slug = str(row["slug"])
        trees[slug] = {
            "slug": slug,
            "gid": row["gid"],
            "name": row["name"],
            "is_combat": bool(row["is_combat"]),
            "tiers": tiers,
            "cum_required": cum_map,
        }
        tree_cum_req[slug] = cum_map

    nodes: dict[str, dict[str, Any]] = {}
    for row in store.db.execute("SELECT * FROM HA_MF_MasteryNode"):
        gid = str(row["gid"])
        tslug = str(row["tree_slug"])
        tidx = int(row["tier_index"])
        req_raw = json.loads(row["requires_json"] or "null")
        name_ko = KNOWN_KO_NODE_NAMES.get(gid) or (row["name_ko"] if row["name_ko"] and row["name_ko"] != row["name_en"] else "")
        nodes[gid] = {
            "gid": gid,
            "slug": row["slug"],
            "tree_slug": tslug,
            "tier_index": tidx,
            "cum_required": tree_cum_req.get(tslug, {}).get(tidx, tidx * 5),
            "is_combat": bool(row["is_combat"]),
            "name_en": row["name_en"],
            "name_ko": name_ko,
            "display_name": f"{name_ko} ({row['name_en']})" if name_ko else row["name_en"],
            "text_en": row["text_en"],
            "text_ko": row["text_ko"],
            "max_ranks": max(1, int(row["max_ranks"] or 1)),
            "values": json.loads(row["values_json"] or "[]"),
            "unit": row["unit"] or "",
            "requires": req_raw,
        }
    return trees, nodes


def _classify_noncombat_archetype(tree_points: dict[str, int]) -> str:
    c = tree_points.get("cunning", 0)
    p = tree_points.get("physiology", 0)
    s = tree_points.get("survival", 0)
    nc_total = c + p + s
    if nc_total <= 0:
        return "balanced_qol"
    ranked = sorted([("cunning_looting", c), ("physiology_mobility", p), ("survival_medic", s)], key=lambda x: x[1], reverse=True)
    top_arch, top_pts = ranked[0]
    second_pts = ranked[1][1]
    if top_pts >= 10 and (top_pts / nc_total >= 0.48) and (top_pts - second_pts >= 5):
        return top_arch
    return "balanced_qol"


def _jaccard_alloc(a: dict[str, int], b: dict[str, int]) -> float:
    sa = {(k, v) for k, v in a.items() if v > 0}
    sb = {(k, v) for k, v in b.items() if v > 0}
    if not sa and not sb:
        return 1.0
    union = len(sa | sb)
    return (len(sa & sb) / union) if union else 0.0


def validate_and_score_build(
    *,
    source_kind: str,
    record_id: str,
    slug: str,
    title: str,
    living: str,
    author_id: str,
    author_name: str,
    upvotes: int,
    updated_at: str,
    raw_alloc: dict[str, Any],
    nodes: dict[str, dict[str, Any]],
    reference_dt: datetime,
    min_points: int = 25,
    max_points: int = 91,
) -> tuple[ValidatedBuild | None, str]:
    """Validate game-rule legality and compute reliability weight for one community build."""
    alloc: dict[str, int] = {}
    violations: list[str] = []

    if not isinstance(raw_alloc, dict) or not raw_alloc:
        return None, "empty_allocation"

    for gid, raw_r in raw_alloc.items():
        if gid not in nodes:
            continue
        try:
            r = int(raw_r)
        except (TypeError, ValueError):
            continue
        if r <= 0:
            continue
        max_r = nodes[gid]["max_ranks"]
        if r > max_r:
            violations.append(f"rank_overflow:{gid}({r}>{max_r})")
            r = max_r
        alloc[gid] = r

    total_pts = sum(alloc.values())
    if total_pts < min_points:
        return None, "incomplete_stub"
    if total_pts > max_points:
        return None, "over_point_cap"

    # Compute points per tree and per tier
    tree_pts: dict[str, int] = defaultdict(int)
    tree_tier_pts: dict[tuple[str, int], int] = defaultdict(int)
    t8_capstones: list[str] = []
    for gid, r in alloc.items():
        n = nodes[gid]
        ts = n["tree_slug"]
        ti = n["tier_index"]
        tree_pts[ts] += r
        tree_tier_pts[(ts, ti)] += r
        if ti >= 7:
            t8_capstones.append(gid)

    if len(t8_capstones) > 2:
        return None, "illegal_capstone_stack"

    # Verify prerequisite parent ranks & cumulative tier unlock thresholds
    prereq_errs = 0
    tier_errs = 0
    for gid, r in alloc.items():
        n = nodes[gid]
        req = n.get("requires")
        if isinstance(req, dict) and req.get("node"):
            parent_gid = str(req["node"])
            req_pts = int(req.get("points") or req.get("ranks") or 1)
            if alloc.get(parent_gid, 0) < req_pts:
                prereq_errs += 1
        elif isinstance(req, list):
            for item in req:
                if isinstance(item, dict) and item.get("node"):
                    parent_gid = str(item["node"])
                    req_pts = int(item.get("points") or item.get("ranks") or 1)
                    if alloc.get(parent_gid, 0) < req_pts:
                        prereq_errs += 1

        ts = n["tree_slug"]
        ti = n["tier_index"]
        cum_req = int(n["cum_required"])
        if ti > 0 and cum_req > 0:
            prior_pts = sum(tree_tier_pts.get((ts, prev_t), 0) for prev_t in range(ti))
            if prior_pts < cum_req:
                tier_errs += 1

    if prereq_errs > 0:
        violations.append(f"prereq_mismatch:{prereq_errs}")
    if tier_errs > 0:
        violations.append(f"tier_gate_mismatch:{tier_errs}")
    if prereq_errs + tier_errs >= 3:
        return None, "broken_tree_rules"

    nc_pts = sum(tree_pts.get(ts, 0) for ts in NONCOMBAT_TREE_SLUGS)
    c_pts = sum(tree_pts.get(ts, 0) for ts in COMBAT_TREE_SLUGS)

    # Reliability weight calculation
    w_valid = 1.0 if not violations else 0.65
    w_upvotes = 1.0 + 0.45 * math.log1p(max(0, int(upvotes)))
    w_complete = 0.75 + 0.25 * min(1.0, total_pts / 91.0)
    upd_dt = _parse_iso_dt(updated_at)
    if upd_dt is not None:
        days_old = max(0.0, (reference_dt - upd_dt).total_seconds() / 86400.0)
        w_recency = 0.70 + 0.30 * math.exp(-days_old / 21.0)
    else:
        w_recency = 0.80
    weight = round(w_valid * w_upvotes * w_complete * w_recency, 4)

    vb = ValidatedBuild(
        source_kind=source_kind,
        record_id=record_id,
        slug=slug,
        title=title,
        living=(living or "").strip().lower(),
        author_id=author_id,
        author_name=author_name,
        upvotes=max(0, int(upvotes)),
        updated_at=updated_at,
        alloc=alloc,
        total_points=total_pts,
        tree_points={k: int(v) for k, v in tree_pts.items()},
        noncombat_points=nc_pts,
        combat_points=c_pts,
        archetype=_classify_noncombat_archetype(tree_pts),
        violations=violations,
        weight=weight,
    )
    return vb, "ok"


def _aggregate_noncombat_nodes(
    builds: list[ValidatedBuild],
    nodes: dict[str, dict[str, Any]],
    *,
    global_adoption_map: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    if not builds:
        return []
    weights = [b.weight for b in builds]
    total_w = sum(weights)
    n_eff = effective_sample_size(weights)
    if total_w <= 0.0:
        return []

    node_rows: list[dict[str, Any]] = []
    for gid, meta in nodes.items():
        if meta["is_combat"]:
            continue
        adopt_w = 0.0
        adopt_raw = 0
        rank_w: dict[int, float] = defaultdict(float)
        weighted_rank_sum = 0.0
        full_rank_w = 0.0
        dip_one_w = 0.0
        max_r = meta["max_ranks"]

        for b in builds:
            r = b.alloc.get(gid, 0)
            if r > 0:
                adopt_w += b.weight
                adopt_raw += 1
                rank_w[r] += b.weight
                weighted_rank_sum += r * b.weight
                if r >= max_r:
                    full_rank_w += b.weight
                if r == 1 and max_r > 1:
                    dip_one_w += b.weight

        if adopt_raw == 0:
            continue

        adopt_rate = adopt_w / total_w
        wilson95 = wilson_lower_bound(adopt_rate, n_eff, z=1.96)
        avg_rank = weighted_rank_sum / adopt_w

        # Weighted median & mode rank
        mode_rank = max(rank_w.items(), key=lambda kv: (kv[1], kv[0]))[0]
        cum_w = 0.0
        median_rank = mode_rank
        for rk in sorted(rank_w.keys()):
            cum_w += rank_w[rk]
            if cum_w >= adopt_w * 0.5:
                median_rank = rk
                break

        full_pct = (full_rank_w / adopt_w) * 100.0
        dip_pct = (dip_one_w / adopt_w) * 100.0
        if max_r == 1:
            invest_style = "단일 1pt 유틸"
        elif full_pct >= 60.0:
            invest_style = f"만렙 권장 ({max_r}/{max_r})"
        elif dip_pct >= 55.0:
            invest_style = f"1pt 가성비 경유 (1/{max_r})"
        else:
            invest_style = f"중간 투자 (중앙값 {median_rank}/{max_r})"

        if wilson95 >= 0.50 and n_eff >= 10.0:
            grade, grade_ko = "CORE", "필수 코어 (신뢰도 최상)"
        elif wilson95 >= 0.30 and n_eff >= 8.0:
            grade, grade_ko = "HIGH", "유력 공통 (신뢰도 높음)"
        elif adopt_rate >= 0.22 and n_eff >= 5.0:
            grade, grade_ko = "COMMON", "자주 채택 (상황별)"
        else:
            grade, grade_ko = "NICHE", "소수 선택 / 참고"

        lift = None
        if global_adoption_map is not None:
            g_rate = global_adoption_map.get(gid, 0.0)
            if g_rate >= 0.05:
                lift = round(adopt_rate / g_rate, 2)

        node_rows.append(
            {
                "gid": gid,
                "slug": meta["slug"],
                "tree_slug": meta["tree_slug"],
                "tree_ko": TREE_KO_LABELS.get(meta["tree_slug"], meta["tree_slug"]),
                "tier": meta["tier_index"] + 1,
                "name_en": meta["name_en"],
                "name_ko": meta["name_ko"],
                "display_name": meta["display_name"],
                "text_ko": meta["text_ko"] or meta["text_en"],
                "max_ranks": max_r,
                "adopted_builds": adopt_raw,
                "total_builds": len(builds),
                "adoption_pct": round(adopt_rate * 100.0, 1),
                "wilson_low_95_pct": round(wilson95 * 100.0, 1),
                "avg_rank": round(avg_rank, 2),
                "median_rank": int(median_rank),
                "mode_rank": int(mode_rank),
                "full_rank_pct": round(full_pct, 1),
                "one_pt_dip_pct": round(dip_pct, 1),
                "invest_style": invest_style,
                "confidence_grade": grade,
                "confidence_label_ko": grade_ko,
                "lift_vs_global": lift,
            }
        )

    node_rows.sort(
        key=lambda x: (
            -x["wilson_low_95_pct"],
            -x["adoption_pct"],
            x["tier"],
            x["name_en"],
        )
    )
    return node_rows


def _compute_synergy_pairs(
    builds: list[ValidatedBuild],
    nodes: dict[str, dict[str, Any]],
    *,
    min_support_pct: float = 18.0,
    top_n: int = 15,
) -> list[dict[str, Any]]:
    if len(builds) < 5:
        return []
    total_w = sum(b.weight for b in builds)
    if total_w <= 0.0:
        return []

    nc_gids = [gid for gid, m in nodes.items() if not m["is_combat"]]
    single_w: dict[str, float] = defaultdict(float)
    pair_w: dict[tuple[str, str], float] = defaultdict(float)
    pair_cnt: dict[tuple[str, str], int] = defaultdict(int)

    for b in builds:
        present = sorted(gid for gid in b.alloc if gid in nodes and not nodes[gid]["is_combat"] and b.alloc[gid] > 0)
        for gid in present:
            single_w[gid] += b.weight
        for i in range(len(present)):
            gi = present[i]
            for j in range(i + 1, len(present)):
                gj = present[j]
                pair_w[(gi, gj)] += b.weight
                pair_cnt[(gi, gj)] += 1

    # Filter out trivial pairs where both are near-100% universal or rare noise; highlight meaningful synergy lift
    pairs: list[dict[str, Any]] = []
    for (ga, gb), pw in pair_w.items():
        support = pw / total_w
        if support * 100.0 < min_support_pct or pair_cnt[(ga, gb)] < 4:
            continue
        pa = single_w[ga] / total_w
        pb = single_w[gb] / total_w
        if pa <= 0 or pb <= 0:
            continue
        lift = support / (pa * pb)
        conf_a_to_b = support / pa
        conf_b_to_a = support / pb
        # Keep pairs with real positive association (lift >= 1.12) or very high joint support (>= 50%)
        if lift < 1.12 and support < 0.50:
            continue
        pairs.append(
            {
                "skill_a_gid": ga,
                "skill_a_name": nodes[ga]["display_name"],
                "skill_a_tree": nodes[ga]["tree_slug"],
                "skill_b_gid": gb,
                "skill_b_name": nodes[gb]["display_name"],
                "skill_b_tree": nodes[gb]["tree_slug"],
                "co_builds": pair_cnt[(ga, gb)],
                "support_pct": round(support * 100.0, 1),
                "confidence_a_to_b_pct": round(conf_a_to_b * 100.0, 1),
                "confidence_b_to_a_pct": round(conf_b_to_a * 100.0, 1),
                "lift": round(lift, 2),
                "cross_tree": nodes[ga]["tree_slug"] != nodes[gb]["tree_slug"],
            }
        )

    pairs.sort(key=lambda x: (-x["lift"], -x["support_pct"]))
    return pairs[:top_n]


def _extract_item_slugs_from_loadout_data(detail: dict[str, Any]) -> dict[str, list[str]]:
    """Defensively extract item slugs from MetaForge loadout `data` (`equip`, `items`, `lockbox`)."""
    out: dict[str, list[str]] = {"equip": [], "bag_items": [], "lockbox": []}

    def _collect_slugs(obj: Any, bucket: list[str]) -> None:
        if isinstance(obj, str) and obj.strip():
            bucket.append(obj.strip())
        elif isinstance(obj, dict):
            if isinstance(obj.get("slug"), str) and obj["slug"].strip():
                bucket.append(obj["slug"].strip())
            elif isinstance(obj.get("item"), str) and obj["item"].strip():
                bucket.append(obj["item"].strip())
            elif isinstance(obj.get("id"), str) and "-" in obj["id"]:
                bucket.append(obj["id"].strip())
            else:
                for v in obj.values():
                    _collect_slugs(v, bucket)
        elif isinstance(obj, list):
            for el in obj:
                _collect_slugs(el, bucket)

    if isinstance(detail, dict):
        if "equip" in detail:
            _collect_slugs(detail["equip"], out["equip"])
        if "items" in detail:
            _collect_slugs(detail["items"], out["bag_items"])
        if "lockbox" in detail:
            _collect_slugs(detail["lockbox"], out["lockbox"])
    return out


def _analyze_loadout_utilities(store: MetaForgeStore) -> dict[str, Any]:
    """Analyze non-combat supply/equipment commonality across valid loadouts (excludes weapons/ammo DPS)."""
    item_meta: dict[str, dict[str, Any]] = {}
    for row in store.db.execute("SELECT * FROM HA_MF_Item"):
        item_meta[str(row["slug"])] = {
            "slug": row["slug"],
            "name_en": row["name_en"],
            "tab": row["tab"],
            "sub": row["sub"],
            "rarity": row["rarity"],
            "value": row["value"],
            "max_stack": row["max_stack"],
        }

    loadout_rows = list(store.db.execute("SELECT * FROM HA_MF_Loadout"))
    total_raw = len(loadout_rows)
    with_items = 0
    by_tab_counter: dict[str, Counter[str]] = defaultdict(Counter)
    lockbox_counter: Counter[str] = Counter()
    living_counter: Counter[str] = Counter()
    values: list[int] = []

    for row in loadout_rows:
        detail = json.loads(row["detail_data_json"] or "{}")
        item_cnt = int(row["item_count"] or 0)
        extracted = _extract_item_slugs_from_loadout_data(detail)
        all_non_empty = extracted["equip"] or extracted["bag_items"] or extracted["lockbox"]
        if item_cnt <= 0 and not all_non_empty:
            continue
        with_items += 1
        if row["living"]:
            living_counter[str(row["living"]).lower()] += 1
        if int(row["total_value"] or 0) > 0:
            values.append(int(row["total_value"]))

        # Count unique presence per loadout so 5 stacks of one med doesn't count as 5 loadouts
        seen_in_loadout: set[str] = set()
        for sl in extracted["equip"] + extracted["bag_items"]:
            meta = item_meta.get(sl)
            if not meta or meta["tab"] not in NONCOMBAT_LOADOUT_TABS:
                continue
            if sl not in seen_in_loadout:
                seen_in_loadout.add(sl)
                by_tab_counter[meta["tab"]][sl] += 1

        seen_lock: set[str] = set()
        for sl in extracted["lockbox"]:
            meta = item_meta.get(sl)
            if not meta or meta["tab"] not in NONCOMBAT_LOADOUT_TABS:
                continue
            if sl not in seen_lock:
                seen_lock.add(sl)
                lockbox_counter[sl] += 1

    categories_out: dict[str, list[dict[str, Any]]] = {}
    for tab in ("bags", "armour", "medicine", "food-and-drink", "tools", "keys"):
        cnt = by_tab_counter.get(tab)
        if not cnt or with_items == 0:
            continue
        entries = []
        for sl, n_used in cnt.most_common(8):
            m = item_meta[sl]
            rate = n_used / with_items
            entries.append(
                {
                    "slug": sl,
                    "name_en": m["name_en"],
                    "sub": m["sub"],
                    "rarity": m["rarity"],
                    "value": m["value"],
                    "used_in_loadouts": n_used,
                    "total_valid_loadouts": with_items,
                    "adoption_pct": round(rate * 100.0, 1),
                    "wilson_low_95_pct": round(wilson_lower_bound(rate, with_items) * 100.0, 1),
                }
            )
        categories_out[tab] = entries

    lockbox_out = []
    if with_items > 0:
        for sl, n_used in lockbox_counter.most_common(8):
            m = item_meta[sl]
            rate = n_used / with_items
            lockbox_out.append(
                {
                    "slug": sl,
                    "name_en": m["name_en"],
                    "tab": m["tab"],
                    "rarity": m["rarity"],
                    "used_in_loadouts": n_used,
                    "adoption_pct": round(rate * 100.0, 1),
                }
            )

    return {
        "policy_note": "AGENTS.md 2항에 따라 무기/탄약 피해량 계산 및 전투 추천은 제외하고, 비전투 출격 보급품(가방·방어구·의약품·식량·수리도구·열쇠·락박스) 공통점만 집계합니다.",
        "total_loadouts_raw": total_raw,
        "loadouts_with_equipment": with_items,
        "median_loadout_value": int(sorted(values)[len(values) // 2]) if values else 0,
        "living_distribution": dict(living_counter.most_common()),
        "by_category": categories_out,
        "lockbox_staples": lockbox_out,
    }


def _analyze_database_summary(store: MetaForgeStore) -> dict[str, Any]:
    rows = list(store.db.execute("SELECT tab, rarity, value, max_stack FROM HA_MF_Item"))
    by_tab: dict[str, list[int]] = defaultdict(list)
    tab_counts: Counter[str] = Counter()
    rarity_counts: Counter[str] = Counter()
    for r in rows:
        t = str(r["tab"] or "other")
        tab_counts[t] += 1
        if r["rarity"]:
            rarity_counts[str(r["rarity"])] += 1
        if r["value"] is not None and int(r["value"]) > 0:
            by_tab[t].append(int(r["value"]))

    tab_summary = []
    for tab, cnt in tab_counts.most_common():
        vals = sorted(by_tab.get(tab, []))
        tab_summary.append(
            {
                "tab": tab,
                "label_ko": TAB_KO_LABELS.get(tab, tab),
                "count": cnt,
                "median_value": vals[len(vals) // 2] if vals else None,
                "max_value": vals[-1] if vals else None,
            }
        )
    return {
        "total_items": len(rows),
        "by_tab": tab_summary,
        "by_rarity": dict(rarity_counts.most_common()),
    }


GIVER_KO_LABELS: dict[str, str] = {
    "eloise": "엘루아즈 (Eloise)",
    "louis": "루이 (Louis)",
    "piro": "피로 (Piro)",
    "reynauld": "레이노 (Reynauld)",
    "mrsweet": "스위트 씨 (Mr Sweet)",
}
MAP_KO_LABELS: dict[str, str] = {
    "sarlat-farm": "사를라 농장 (Sarlat Farm)",
    "jacques-bridge": "자크 다리 (Jacques Bridge)",
    "sombre-forest": "어두운 숲 (Sombre Forest)",
}


def _analyze_quest_intel(store: MetaForgeStore) -> dict[str, Any]:
    """Summarize MetaForge 99 quests & 88 needed items with non-combat container drop priorities."""
    q_rows = list(store.db.execute("SELECT gid, giver, kind, name_en FROM HA_MF_Quest"))
    by_kind: Counter[str] = Counter()
    by_giver: Counter[str] = Counter()
    for r in q_rows:
        by_kind[str(r["kind"] or "other")] += 1
        by_giver[str(r["giver"] or "unknown")] += 1

    item_names = {
        str(r["slug"]): str(r["name_en"])
        for r in store.db.execute("SELECT slug, name_en FROM HA_MF_Item")
    }
    needed_rows = list(
        store.db.execute(
            "SELECT item_slug, quest_gid, qty, repeatable FROM HA_MF_QuestNeededItem"
        )
    )
    needed_items_set = {str(r["item_slug"]) for r in needed_rows}
    story_qty_by_item: dict[str, int] = defaultdict(int)
    for r in needed_rows:
        if not r["repeatable"] and r["qty"]:
            story_qty_by_item[str(r["item_slug"])] += int(r["qty"])

    # Aggregate top non-combat loot containers by how many distinct quest items they drop
    container_items: dict[str, list[dict[str, Any]]] = defaultdict(list)
    container_source_count = 0
    for r in store.db.execute(
        "SELECT item_slug, source_slug, source_name, source_kind, per_opening_prob FROM HA_MF_DropSource"
    ):
        if str(r["source_kind"] or "") != "container":
            continue
        container_source_count += 1
        cname = str(r["source_name"])
        islug = str(r["item_slug"])
        prob = float(r["per_opening_prob"]) if r["per_opening_prob"] is not None else 0.0
        container_items[cname].append(
            {
                "item_slug": islug,
                "item_name": item_names.get(islug, islug),
                "per_opening_pct": round(prob * 100.0, 2),
                "story_qty_total": story_qty_by_item.get(islug, 0),
            }
        )

    top_containers = []
    for cname, items in sorted(
        container_items.items(),
        key=lambda kv: (-len(kv[1]), -max((x["per_opening_pct"] for x in kv[1]), default=0.0), kv[0]),
    )[:12]:
        items_sorted = sorted(items, key=lambda x: (-x["per_opening_pct"], x["item_name"]))
        top_containers.append(
            {
                "container_name": cname,
                "quest_item_count": len(items_sorted),
                "sample_items": items_sorted[:5],
            }
        )

    return {
        "total_quests": len(q_rows),
        "by_kind": dict(by_kind),
        "by_giver": {GIVER_KO_LABELS.get(k, k): v for k, v in by_giver.most_common()},
        "needed_items_unique": len(needed_items_set),
        "container_drop_sources": container_source_count,
        "top_quest_containers": top_containers,
    }


def _analyze_map_intel(store: MetaForgeStore) -> dict[str, Any]:
    """Summarize MetaForge expedition maps & dungeons strictly for non-combat logistics (AGENTS.md Rule #2)."""
    maps_out: list[dict[str, Any]] = []
    total_noncombat_pins = 0
    total_dungeons = 0
    for mrow in store.db.execute("SELECT * FROM HA_MF_Map ORDER BY gid, slug"):
        slug = str(mrow["slug"])
        dungeons = json.loads(mrow["dungeons_json"] or "[]")
        labels = json.loads(mrow["labels_json"] or "[]")
        total_dungeons += len(dungeons)

        cat_counts: dict[str, int] = {}
        for r in store.db.execute(
            """
            SELECT category_key, COUNT(*) AS cnt
            FROM HA_MF_MapPin
            WHERE map_slug=? AND is_combat=0
            GROUP BY category_key
            """,
            (slug,),
        ):
            cat_counts[str(r["category_key"])] = int(r["cnt"])
        nc_total = sum(cat_counts.values())
        total_noncombat_pins += nc_total

        nav_counts: dict[str, int] = {}
        for r in store.db.execute(
            """
            SELECT sub_key, COUNT(*) AS cnt
            FROM HA_MF_MapPin
            WHERE map_slug=? AND category_key='hg-navigation' AND is_combat=0
            GROUP BY sub_key
            """,
            (slug,),
        ):
            nav_counts[str(r["sub_key"])] = int(r["cnt"])

        top_gathering = [
            {"sub_key": str(r["sub_key"]), "name": str(r["sub_name"] or r["sub_key"]), "count": int(r["cnt"])}
            for r in store.db.execute(
                """
                SELECT sub_key, sub_name, COUNT(*) AS cnt
                FROM HA_MF_MapPin
                WHERE map_slug=? AND category_key='hg-gathering' AND is_combat=0
                GROUP BY sub_key, sub_name
                ORDER BY cnt DESC LIMIT 8
                """,
                (slug,),
            )
        ]
        top_containers = [
            {"sub_key": str(r["sub_key"]), "name": str(r["sub_name"] or r["sub_key"]), "count": int(r["cnt"])}
            for r in store.db.execute(
                """
                SELECT sub_key, sub_name, COUNT(*) AS cnt
                FROM HA_MF_MapPin
                WHERE map_slug=? AND category_key='hg-loot' AND is_combat=0
                GROUP BY sub_key, sub_name
                ORDER BY cnt DESC LIMIT 8
                """,
                (slug,),
            )
        ]
        quest_spots = [
            {"sub_key": str(r["sub_key"]), "quest_name": str(r["sub_name"] or r["sub_key"]), "pins": int(r["cnt"])}
            for r in store.db.execute(
                """
                SELECT sub_key, sub_name, COUNT(*) AS cnt
                FROM HA_MF_MapPin
                WHERE map_slug=? AND category_key='hg-quest' AND is_combat=0
                GROUP BY sub_key, sub_name
                ORDER BY sub_name
                """,
                (slug,),
            )
        ]

        maps_out.append(
            {
                "slug": slug,
                "name": str(mrow["name"]),
                "label_ko": MAP_KO_LABELS.get(slug, str(mrow["name"])),
                "version": str(mrow["version"] or ""),
                "landmarks_count": len(labels),
                "dungeons": [
                    {"key": d.get("key"), "name": d.get("name"), "floors": len(d.get("floors") or [])}
                    for d in dungeons
                    if isinstance(d, dict)
                ],
                "noncombat_pins_total": nc_total,
                "extraction_points": nav_counts.get("hg-extraction-dirigibles", 0),
                "locked_doors": nav_counts.get("hg-lock-locked-doors", 0),
                "quest_pin_count": cat_counts.get("hg-quest", 0),
                "quest_spot_titles_count": len(quest_spots),
                "gathering_nodes": cat_counts.get("hg-gathering", 0),
                "loot_containers": cat_counts.get("hg-loot", 0),
                "top_gathering": top_gathering,
                "top_containers": top_containers,
                "quest_spots": quest_spots,
            }
        )

    return {
        "policy_note": "AGENTS.md 2항에 따라 몬스터/보스(hg-creatures, hg-miniboss) 전투 마커는 제외하고 탈출구·잠금문·퀘스트 지점·채집·컨테이너 비전투 물류 정보만 집계합니다.",
        "maps_count": len(maps_out),
        "dungeons_count": total_dungeons,
        "noncombat_pins_total": total_noncombat_pins,
        "maps": maps_out,
    }


def render_consensus_markdown(report: dict[str, Any]) -> str:
    """Render a clean, readable Korean Markdown analytical report with MetaForge attribution."""
    qs = report["quality_summary"]
    lines: list[str] = [
        "# HUNGER MetaForge 커뮤니티 빌드·데이터베이스 고신뢰 합의 분석 리포트",
        "",
        f"> **{report['attribution']['text']}**  ",
        f"> 생성 시각: `{report['generated_at']}` · 최신 게임 패치 기준일: `{report.get('source_release_date') or '미상'}`  ",
        "> 정책 준수: `AGENTS.md` 2항에 따라 전투 계열(`Arms`/`Martial`) 및 무기 피해량 계산은 추천에서 제외하고, **비전투 숙련(`기교`·`신체`·`생존`) 및 출격 유틸리티 보급품의 검증된 공통점**만 산출했습니다.",
        "",
        "## 1. 데이터 품질 검증 및 필터링 결과",
        "",
        f"- **원본 수집 빌드 (숙련 빌드 + 로드아웃 숙련 포함):** {qs['raw_build_candidates']}건",
        f"- **품질 검증 통과 & 중복 제거 완료 유효 표본:** **{qs['valid_builds_used']}건** (유효 표본 크기 `n_eff = {qs['effective_sample_size']}`)",
        f"- **제외 내역:** 미완성 초안(<25pt) {qs['rejected_reasons'].get('incomplete_stub', 0)}건 · "
        f"포인트 초과(>91pt) {qs['rejected_reasons'].get('over_point_cap', 0)}건 · "
        f"규칙 위반 {qs['rejected_reasons'].get('broken_tree_rules', 0) + qs['rejected_reasons'].get('illegal_capstone_stack', 0)}건 · "
        f"유사 중복/작성자 도배 제거 {qs['dropped_duplicates']}건",
        f"- **평균 포인트 배분 (91pt 기준):** 비전투 3계열 평균 **{qs['avg_noncombat_points']}pt** "
        f"(기교 `{qs['avg_tree_points'].get('cunning', 0)}pt` · 신체 `{qs['avg_tree_points'].get('physiology', 0)}pt` · "
        f"생존 `{qs['avg_tree_points'].get('survival', 0)}pt`) / 전투 2계열 평균 `{qs['avg_combat_points']}pt` *(추천 제외)*",
        "",
        "## 2. 전 빌드 공통 비전투 핵심 숙련 (Wilson 95% 신뢰 하한 순)",
        "",
        "| 등급 | 스킬 (계열 · 티어) | 가중 채택률 | Wilson 95% 하한 | 권장 투자 방식 | 만렙 비율 | 1pt 경유 비율 |",
        "|---|---|---:|---:|---|---:|---:|",
    ]
    for n in report["universal_noncombat_core"][:20]:
        lines.append(
            f"| **{n['confidence_grade']}** | {n['display_name']} (`{n['tree_slug']}` T{n['tier']}) | "
            f"{n['adoption_pct']}% ({n['adopted_builds']}/{n['total_builds']}) | **{n['wilson_low_95_pct']}%** | "
            f"{n['invest_style']} | {n['full_rank_pct']}% | {n['one_pt_dip_pct']}% |"
        )

    lines.extend(["", "## 3. 캐릭터(Living)별 비전투 빌드 공통점 & 특화 스킬", ""])
    for lv_slug, info in report["by_living"].items():
        top_str = ", ".join(
            f"**{s['display_name']}**({s['adoption_pct']}% · {s['invest_style']})"
            for s in info["top_noncombat_skills"][:5]
        )
        dist_str = ", ".join(
            f"{s['display_name']}(Lift {s['lift_vs_global']}×)"
            for s in info["distinctive_skills"][:3]
        ) or "전역 평균과 유사"
        lines.append(
            f"### {info['label_ko']} — 유효 {info['valid_builds']}건 (`n_eff={info['effective_sample_size']}`)"
        )
        lines.append(
            f"- 비전투 평균 **{info['avg_noncombat_points']}pt** "
            f"(기교 {info['avg_tree_points'].get('cunning', 0)} · 신체 {info['avg_tree_points'].get('physiology', 0)} · 생존 {info['avg_tree_points'].get('survival', 0)})"
        )
        lines.append(f"- 공통 핵심 TOP 5: {top_str or '표본 부족'}")
        lines.append(f"- 이 캐릭터 특화 채택(Lift ≥ 1.25×): {dist_str}")
        lines.append("")

    lines.extend(["## 4. 비전투 아키타입별 공통 뼈대", ""])
    for arch_key, info in report["by_archetype"].items():
        if info["valid_builds"] == 0:
            continue
        top_str = ", ".join(
            f"{s['display_name']}({s['adoption_pct']}%)" for s in info["top_noncombat_skills"][:6]
        )
        lines.append(f"- **{info['label_ko']}** ({info['valid_builds']}건): {top_str}")

    if report["synergy_pairs"]:
        lines.extend(
            [
                "",
                "## 5. 비전투 스킬 동시 채택 시너지 쌍 (Lift 순)",
                "",
                "| 스킬 A | 스킬 B | 동시 채택률 | P(B\\|A) | P(A\\|B) | Lift |",
                "|---|---|---:|---:|---:|---:|",
            ]
        )
        for p in report["synergy_pairs"][:10]:
            lines.append(
                f"| {p['skill_a_name']} | {p['skill_b_name']} | {p['support_pct']}% ({p['co_builds']}건) | "
                f"{p['confidence_a_to_b_pct']}% | {p['confidence_b_to_a_pct']}% | **{p['lift']}×** |"
            )

    lu = report["loadout_utility_consensus"]
    lines.extend(
        [
            "",
            f"## 6. 로드아웃 비전투 출격 보급품 공통점 (장비 포함 로드아웃 {lu['loadouts_with_equipment']}건 기준)",
            "",
            f"_{lu['policy_note']}_",
            "",
        ]
    )
    for tab, items in lu["by_category"].items():
        top_items = ", ".join(f"**{it['name_en']}**({it['adoption_pct']}%)" for it in items[:5])
        lines.append(f"- **{TAB_KO_LABELS.get(tab, tab)}**: {top_items}")
    if lu["lockbox_staples"]:
        lb = ", ".join(f"**{it['name_en']}**({it['adoption_pct']}%)" for it in lu["lockbox_staples"][:5])
        lines.append(f"- **락박스 보호 품목**: {lb}")

    db_sum = report["database_summary"]
    lines.extend(
        [
            "",
            f"## 7. MetaForge 아이템 데이터베이스 요약 (총 {db_sum['total_items']}종)",
            "",
            "| 분류 | 품목 수 | 중앙 기준가 | 최고 기준가 |",
            "|---|---:|---:|---:|",
        ]
    )
    for row in db_sum["by_tab"]:
        med = f"{row['median_value']:,}" if row["median_value"] is not None else "-"
        mx = f"{row['max_value']:,}" if row["max_value"] is not None else "-"
        lines.append(f"| {row['label_ko']} | {row['count']} | {med} | {mx} |")

    qi = report.get("quest_intel") or {}
    if qi.get("total_quests"):
        bk = qi.get("by_kind") or {}
        lines.extend(
            [
                "",
                f"## 8. 퀘스트({qi['total_quests']}종 EN+KO) · 필수 아이템 컨테이너 파밍 요약",
                "",
                f"- **유형별 퀘스트:** 스토리 `{bk.get('story', 0)}종` · 일간 `{bk.get('daily', 0)}종` · 주간 `{bk.get('weekly', 0)}종` · 월간 `{bk.get('monthly', 0)}종`",
                f"- **퀘스트 필수품:** `{qi.get('needed_items_unique', 0)}종` · **비전투 컨테이너 드롭률 소스:** `{qi.get('container_drop_sources', 0)}종`",
                "",
                "| 핵심 파밍 컨테이너 | 드롭 퀘스트품 수 | 대표 퀘스트 아이템 (개봉당 확률) |",
                "|---|---:|---|",
            ]
        )
        for c in (qi.get("top_quest_containers") or [])[:10]:
            s_items = ", ".join(
                f"{it['item_name']}({it['per_opening_pct']}%)" for it in c["sample_items"][:4]
            )
            lines.append(f"| **{c['container_name']}** | {c['quest_item_count']}종 | {s_items} |")

    mi = report.get("map_intel") or {}
    if mi.get("maps_count"):
        lines.extend(
            [
                "",
                f"## 9. 탐험 지도 {mi['maps_count']}종 · 던전 {mi['dungeons_count']}종 비전투 물류 요약 (총 {mi['noncombat_pins_total']:,}핀)",
                "",
                f"_{mi.get('policy_note', '')}_",
                "",
                "| 지도 | 랜드마크 | 탈출구 | 잠금문 | 퀘스트 지점 | 채집 노드 | 루팅 상자 | 던전 |",
                "|---|---:|---:|---:|---:|---:|---:|---|",
            ]
        )
        for mp in mi.get("maps") or []:
            dg_str = ", ".join(f"{d['name']}({d['floors']}층)" for d in mp.get("dungeons") or []) or "-"
            lines.append(
                f"| **{mp['label_ko']}** | {mp['landmarks_count']} | {mp['extraction_points']} | "
                f"{mp['locked_doors']} | {mp['quest_pin_count']} ({mp['quest_spot_titles_count']}종) | "
                f"{mp['gathering_nodes']} | {mp['loot_containers']} | {dg_str} |"
            )

    lines.append("")
    return "\n".join(lines)


def analyze_metaforge_consensus(
    store: MetaForgeStore,
    *,
    export_dir: str | Path | None = None,
    save_snapshot: bool = True,
) -> dict[str, Any]:
    """Run full quality validation, deduplication, and statistical consensus analysis on cached data."""
    trees, nodes = _load_mastery_catalog(store)
    sync_row = store.db.execute(
        "SELECT latest_release_date FROM HA_MF_SyncRun WHERE status='ok' ORDER BY run_id DESC LIMIT 1"
    ).fetchone()
    release_date = str(sync_row["latest_release_date"]) if sync_row and sync_row["latest_release_date"] else ""
    reference_dt = _parse_iso_dt(release_date) or datetime.now(timezone.utc)

    # Gather candidate builds from both `HA_MF_Build` and `HA_MF_Loadout` (those carrying talents)
    candidates: list[dict[str, Any]] = []
    for row in store.db.execute("SELECT * FROM HA_MF_Build"):
        candidates.append(
            {
                "source_kind": "mastery_build",
                "record_id": str(row["build_id"]),
                "slug": str(row["slug"]),
                "title": str(row["title"]),
                "living": str(row["living"] or ""),
                "author_id": str(row["author_id"] or ""),
                "author_name": str(row["author_name"] or ""),
                "upvotes": int(row["upvotes"] or 0),
                "updated_at": str(row["updated_at"] or row["created_at"] or ""),
                "alloc": json.loads(row["build_json"] or "{}"),
            }
        )
    for row in store.db.execute("SELECT * FROM HA_MF_Loadout"):
        talents = json.loads(row["talents_json"] or "{}")
        if isinstance(talents, dict) and talents:
            candidates.append(
                {
                    "source_kind": "loadout",
                    "record_id": str(row["loadout_id"]),
                    "slug": str(row["slug"]),
                    "title": str(row["title"]),
                    "living": str(row["living"] or ""),
                    "author_id": str(row["author_id"] or ""),
                    "author_name": str(row["author_name"] or ""),
                    "upvotes": int(row["upvotes"] or 0),
                    "updated_at": str(row["updated_at"] or row["created_at"] or ""),
                    "alloc": talents,
                }
            )

    # Sort best-quality candidates first (upvotes DESC, updated_at DESC) before deduplication
    candidates.sort(key=lambda c: (-c["upvotes"], c["updated_at"]), reverse=False)
    candidates.sort(key=lambda c: (c["upvotes"], c["updated_at"]), reverse=True)

    rejected_reasons: Counter[str] = Counter()
    pre_dedup_valid: list[ValidatedBuild] = []
    for c in candidates:
        vb, reason = validate_and_score_build(
            source_kind=c["source_kind"],
            record_id=c["record_id"],
            slug=c["slug"],
            title=c["title"],
            living=c["living"],
            author_id=c["author_id"],
            author_name=c["author_name"],
            upvotes=c["upvotes"],
            updated_at=c["updated_at"],
            raw_alloc=c["alloc"],
            nodes=nodes,
            reference_dt=reference_dt,
        )
        if vb is None:
            rejected_reasons[reason] += 1
        else:
            pre_dedup_valid.append(vb)

    # Deduplicate near-identical builds (Jaccard >= 0.90) & cap per-author spam per Living (<= 2)
    valid_builds: list[ValidatedBuild] = []
    dropped_duplicates = 0
    author_living_counts: Counter[tuple[str, str]] = Counter()
    for vb in pre_dedup_valid:
        if vb.author_id:
            key_al = (vb.author_id, vb.living or "any")
            if author_living_counts[key_al] >= 2:
                dropped_duplicates += 1
                continue
        is_dup = any(_jaccard_alloc(vb.alloc, kept.alloc) >= 0.90 for kept in valid_builds)
        if is_dup:
            dropped_duplicates += 1
            continue
        if vb.author_id:
            author_living_counts[(vb.author_id, vb.living or "any")] += 1
        valid_builds.append(vb)

    weights = [b.weight for b in valid_builds]
    total_w = sum(weights) or 1.0
    n_eff = round(effective_sample_size(weights), 2)

    avg_tree_pts: dict[str, float] = {}
    for ts in ("cunning", "physiology", "survival", "arms", "martial"):
        avg_tree_pts[ts] = round(sum(b.tree_points.get(ts, 0) * b.weight for b in valid_builds) / total_w, 1) if valid_builds else 0.0

    avg_nc = round(sum(b.noncombat_points * b.weight for b in valid_builds) / total_w, 1) if valid_builds else 0.0
    avg_c = round(sum(b.combat_points * b.weight for b in valid_builds) / total_w, 1) if valid_builds else 0.0

    # 1. Universal non-combat core
    universal_core = _aggregate_noncombat_nodes(valid_builds, nodes)
    global_adoption_map = {n["gid"]: n["adoption_pct"] / 100.0 for n in universal_core}

    # 2. Per-Living breakdown + distinctive high-Lift skills
    by_living: dict[str, Any] = {}
    for lv_slug, lv_ko in LIVING_KO_LABELS.items():
        grp = [b for b in valid_builds if b.living == lv_slug]
        gw = sum(b.weight for b in grp) or 1.0
        g_nodes = _aggregate_noncombat_nodes(grp, nodes, global_adoption_map=global_adoption_map)
        distinctive = [
            n
            for n in g_nodes
            if (n["lift_vs_global"] or 0.0) >= 1.25 and n["adoption_pct"] >= 25.0 and n["adopted_builds"] >= 2
        ]
        distinctive.sort(key=lambda x: (-(x["lift_vs_global"] or 0.0), -x["adoption_pct"]))
        by_living[lv_slug] = {
            "living": lv_slug,
            "label_ko": lv_ko,
            "valid_builds": len(grp),
            "effective_sample_size": round(effective_sample_size([b.weight for b in grp]), 2),
            "avg_noncombat_points": round(sum(b.noncombat_points * b.weight for b in grp) / gw, 1) if grp else 0.0,
            "avg_combat_points": round(sum(b.combat_points * b.weight for b in grp) / gw, 1) if grp else 0.0,
            "avg_tree_points": {
                ts: round(sum(b.tree_points.get(ts, 0) * b.weight for b in grp) / gw, 1) if grp else 0.0
                for ts in ("cunning", "physiology", "survival", "arms", "martial")
            },
            "top_noncombat_skills": g_nodes[:12],
            "distinctive_skills": distinctive[:5],
        }

    # 3. Per-archetype breakdown
    by_archetype: dict[str, Any] = {}
    for arch_key, (arch_ko, arch_desc) in ARCHETYPE_META.items():
        grp = [b for b in valid_builds if b.archetype == arch_key]
        g_nodes = _aggregate_noncombat_nodes(grp, nodes, global_adoption_map=global_adoption_map)
        by_archetype[arch_key] = {
            "archetype": arch_key,
            "label_ko": arch_ko,
            "description_ko": arch_desc,
            "valid_builds": len(grp),
            "effective_sample_size": round(effective_sample_size([b.weight for b in grp]), 2),
            "top_noncombat_skills": g_nodes[:12],
        }

    # 4. Non-combat synergy pairs
    synergy_pairs = _compute_synergy_pairs(valid_builds, nodes)

    # 5. Loadout utility supplies, DB summary, quest intel & non-combat map logistics
    loadout_utils = _analyze_loadout_utilities(store)
    db_summary = _analyze_database_summary(store)
    quest_intel = _analyze_quest_intel(store)
    map_intel = _analyze_map_intel(store)

    generated_at = datetime.now(timezone.utc).isoformat()
    report: dict[str, Any] = {
        "schema_version": 2,
        "generated_at": generated_at,
        "source_release_date": release_date,
        "attribution": {
            "name": "MetaForge",
            "url": METAFORGE_ATTRIBUTION_URL,
            "text": METAFORGE_ATTRIBUTION_TEXT,
        },
        "policy": {
            "non_combat_only": True,
            "excluded_trees": sorted(COMBAT_TREE_SLUGS),
            "reason": "AGENTS.md 2항(전투 보조 및 무기 피해량 계산 제외) 준수",
        },
        "quality_summary": {
            "raw_build_candidates": len(candidates),
            "valid_builds_used": len(valid_builds),
            "effective_sample_size": n_eff,
            "dropped_duplicates": dropped_duplicates,
            "rejected_reasons": dict(rejected_reasons),
            "avg_noncombat_points": avg_nc,
            "avg_combat_points": avg_c,
            "avg_tree_points": avg_tree_pts,
            "mastery_nodes_total": len(nodes),
            "noncombat_nodes_total": sum(1 for m in nodes.values() if not m["is_combat"]),
        },
        "universal_noncombat_core": universal_core,
        "by_living": by_living,
        "by_archetype": by_archetype,
        "synergy_pairs": synergy_pairs,
        "loadout_utility_consensus": loadout_utils,
        "database_summary": db_summary,
        "quest_intel": quest_intel,
        "map_intel": map_intel,
    }

    md_text = render_consensus_markdown(report)

    if save_snapshot:
        with store.db:
            store.db.execute(
                """
                INSERT INTO HA_MF_ConsensusSnapshot
                (generated_at, source_release_date, total_builds_raw, valid_builds_used,
                 total_loadouts_raw, valid_loadouts_used, report_json, report_markdown)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    generated_at,
                    release_date,
                    len(candidates),
                    len(valid_builds),
                    loadout_utils["total_loadouts_raw"],
                    loadout_utils["loadouts_with_equipment"],
                    json.dumps(report, ensure_ascii=False),
                    md_text,
                ),
            )

    if export_dir is not None:
        out_dir = Path(export_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "consensus_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (out_dir / "consensus_report.md").write_text(md_text, encoding="utf-8")

    return {"report": report, "markdown": md_text}
