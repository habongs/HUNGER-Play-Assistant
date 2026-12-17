"""Full Lv.10 -> Lv.100 (91pt) Staged Mastery Roadmap, Category Transitions & Surplus Sub-Recommendations.

Strictly non-combat utility guidance (AGENTS.md Rule #2):
  - Excludes 'arms' (근접 전투) and 'martial' (총기술) from all recommendations.
  - Converts the active build + current profile ranks + 2 equipped professions into an ordered
    cross-category milestone sequence from Lv.10 to Lv.100 (max 91 Mastery points):
      * Explicit branch-level point gates (e.g. Tier 2 = 5pt, Tier 3 = 10pt, Tier 5 = 20pt, Tier 8 = 35pt)
      * Explicit category switch directives when completing a stage in one branch moves the next stage
        to another branch (e.g., 기교 -> 신체)
      * Per-branch ordered sub-skill steps with `next_skill_id` pointers for branch overlay frames & arrows
      * Ranked Lv.100 surplus-point sub-recommendations using remaining non-combat utility skills
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from growth_seed import BRANCH_LABELS, PROFESSION_PAIRS

MAX_CHARACTER_LEVEL = 100
FIRST_MASTERY_LEVEL = 10
MAX_MASTERY_POINTS = 91
NON_COMBAT_BRANCHES: tuple[str, ...] = ("cunning", "physiology", "survival")
BRANCH_SHORT_KO: dict[str, str] = {
    "cunning": "기교",
    "physiology": "신체",
    "survival": "생존",
}

# Surplus non-combat utility catalog preference weights & concise rationale
_SURPLUS_PRIORITY: dict[str, tuple[float, str, str]] = {
    "mastery_cunning_discerning": (95.0, "수색 속도", "상자 식별 속도 최대 +100% — 모든 파밍 루프 핵심 유틸리티"),
    "mastery_phys_iron_spine": (92.0, "가방 확장", "일반 인벤토리 +5칸 확장 — 원정당 반출 가치 직접 증가"),
    "mastery_cunning_alternate_escape": (88.0, "안전 탈출", "비밀 탈출구 해금 — 퀘스트 품목 안전 반출"),
    "mastery_cunning_sling": (72.0, "장비 휴대", "추가 무기 휴대 슬롯 해금 — 반출 가치·유연성 보조"),
    "mastery_cunning_money_grubber": (70.0, "주화 수익", "발견 주화 수량 증가 — 원정 수익률 직접 개선"),
    "mastery_cunning_sneaky": (66.0, "은신 이동", "웅크림 이동 속도 증가 — 저소음 파밍 동선 단축"),
    "mastery_cunning_scavenge": (56.0, "보급 회수", "조잡·중형 탄약 발견 수량 증가 — 보급비 절감"),
    "mastery_phys_endurance": (85.0, "이동 효율", "질주 스태미나 소모 -30% — 장거리 파밍·탈출 동선 단축"),
    "mastery_cunning_softly_softly": (82.0, "은신 파밍", "문·컨테이너 상호작용 소음 감소 — 솔로 안전성 강화"),
    "mastery_phys_catching_breath": (78.0, "스태미나 회복", "스태미나 회복 지연 단축 — 연속 파밍 템포 유지"),
    "mastery_phys_steel_spine": (76.0, "가방 추가 확장", "추가 인벤토리 +5칸 (총 +10칸 · 신체 20pt 누적 후)"),
    "mastery_phys_sure_footing": (65.0, "지형 안정성", "신체 Tier 3 낙하·지형 이동 안정성 향상"),
    "mastery_phys_wading": (62.0, "수중 기동", "신체 Tier 3 강·습지 이동 페널티 완화"),
    "mastery_phys_rest": (59.0, "비전투 회복", "신체 Tier 1 비전투 회복 속도 보조"),
    "mastery_phys_leap": (57.0, "장애물 기동", "신체 Tier 3 도약·지형 돌파 보조"),
    "mastery_phys_desperation": (52.0, "위기 탈출", "신체 Tier 2 체력 저하 시 탈출 생존 보조"),
    "mastery_surv_detect_trap": (74.0, "함정 회피", "주변 함정 탐지 — 고밀도 실내 파밍 리스크 감소"),
    "mastery_surv_leg_armour": (71.0, "방어구 확장", "생존 Tier 2 다리 방어구 슬롯 해금 — 원정 생존성 향상"),
    "mastery_surv_quaffing": (63.0, "보급 속도", "생존 Tier 1 음식·음료 섭취 시간 단축 (함정 탐지 5pt 선행 겸용)"),
    "mastery_surv_surgeon": (61.0, "의료 효율", "생존 Tier 1 부상 처치·회복 효율 보조 (생존 5pt 선행 겸용)"),
    "mastery_cunning_efficient": (68.0, "인벤 편의", "희귀도 자동 정리 편의 후보"),
    "mastery_cunning_pinpoint": (64.0, "전리품 식별", "원거리 전리품 시각 강조 후보 (기교 10pt)"),
    "mastery_surv_careful_application": (60.0, "유지력 보조", "생존 Tier 2 처치·수선 효율 보조"),
    "mastery_surv_clever_hands": (58.0, "소모품 절약", "생존 Tier 3 의약품 비소모 확률 보조"),
    "mastery_surv_quick_draw": (55.0, "도구 전환", "생존 Tier 3 도구·소모품 꺼내 들기 속도 개선"),
    "mastery_surv_break_mechanism": (54.0, "장치 해제", "생존 상위 티어 함정·장치 해제 유틸리티"),
    "mastery_surv_under_fire": (49.0, "생존 보조", "생존 Tier 1 위급 상황 처치 유지 (WIP)"),
    "mastery_surv_flying_mess": (46.0, "생존 유틸", "생존 Tier 3 유틸리티 노드"),
    "mastery_surv_cold_blood": (45.0, "생존 유지", "생존 Tier 3 생존 유지력 보조 (WIP)"),
    "mastery_cunning_bloodhound": (50.0, "상위 탐색", "기교 Tier 7 탐색 특화 (기교 30pt 누적 후)"),
    "mastery_cunning_hidden_sherpa": (48.0, "락박스 보호", "기교 Tier 8 Capstone: 락박스 보호 슬롯 +2칸 (기교 35pt)"),
}


def _short_ko(name_ko: str) -> str:
    return (name_ko or "").split("(", 1)[0].strip() or name_ko


@dataclass(frozen=True)
class RoadmapStage:
    stage_num: int
    phase: str                        # 'core' | 'tier_filler' | 'surplus'
    branch: str                       # 'cunning' | 'physiology' | 'survival'
    branch_ko: str
    skill_id: str
    skill_name_ko: str
    tier: int
    current_rank: int
    target_rank: int
    max_rank: int
    points_needed: int
    points_planned: int
    branch_cum_points: int
    total_cum_points: int
    target_level: int
    completed: bool
    is_active: bool
    prereq_met: bool
    unmet_reason: str
    branch_switch_from: str | None
    branch_switch_label: str
    next_skill_id_in_branch: str | None
    reason: str


@dataclass(frozen=True)
class SurplusRecommendation:
    rank: int
    skill_id: str
    branch: str
    branch_ko: str
    tier: int
    name_ko: str
    current_rank: int
    suggested_target_rank: int
    max_rank: int
    extra_points: int
    synergy_tag: str
    reason: str


@dataclass(frozen=True)
class BranchSubTreeGuide:
    branch: str
    branch_ko: str
    is_active_branch: bool
    switch_banner: str
    progress_banner: str
    next_branch_after_this: str | None
    next_branch_ko: str
    active_skill_id: str | None
    next_skill_id: str | None
    steps: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class FullMasteryRoadmap:
    profile_id: int
    profile_tag: str
    character_level: int
    build_id: str
    build_name: str
    color_hex: str
    max_mastery_points: int
    earned_points_by_level: int
    remaining_points: int
    invested_points: int
    core_remaining_points: int
    surplus_points_at_100: int
    stages: tuple[RoadmapStage, ...]
    active_stage: RoadmapStage | None
    branch_guides: dict[str, BranchSubTreeGuide]
    surplus_recommendations: tuple[SurplusRecommendation, ...]
    level_100_summary: str


def build_full_mastery_roadmap(
    store,
    *,
    profile_id: int | None = None,
    build_id: str | None = None,
    remaining_points_override: int | None = None,
) -> FullMasteryRoadmap:
    """Compute a complete Lv.10 -> Lv.100 (91pt) staged roadmap with category switches & surplus picks."""
    from economy import Economy
    from growth import GrowthGuide

    guide = GrowthGuide(store)
    pid = store.active_profile_id if profile_id is None else int(profile_id)
    prof = store.profiles.get(pid) or store.profiles.active()
    binfo = guide.ensure_build_accessible(build_id, pid) if build_id else guide.active_build(pid)
    if binfo is None:
        binfo = {"build_id": "", "name": "기본 빌드", "color_hex": "#14B8A6"}

    rem_pts = prof.mastery_points if remaining_points_override is None else int(remaining_points_override)
    ranks = guide.user_skill_ranks(pid)
    all_skills = {
        sk["skill_id"]: sk
        for sk in guide.list_skills("mastery")
        if int(sk.get("allocatable", 0)) and sk.get("branch") in NON_COMBAT_BRANCHES
    }
    prereq_map: dict[str, list[tuple[str, int]]] = {}
    for row in store.db.execute("SELECT skill_id, prereq_skill_id, min_rank FROM HA_SkillPrerequisite").fetchall():
        prereq_map.setdefault(row["skill_id"], []).append((row["prereq_skill_id"], int(row["min_rank"])))

    # Active professions for surplus synergy scoring
    prof_rows = store.db.execute(
        "SELECT name, level FROM HA_professions WHERE profile_id=? ORDER BY name",
        (pid,),
    ).fetchall()
    active_prof_keys = {str(r["name"]).strip().lower() for r in prof_rows}
    branch_synergy_bonus: dict[str, float] = {"cunning": 0.0, "physiology": 0.0, "survival": 0.0}
    for pk in active_prof_keys:
        if pk in ("scavenger", "outfitter", "metallurgist"):
            branch_synergy_bonus["physiology"] += 6.0
        elif pk in ("conservator", "artificer", "gunsmith"):
            branch_synergy_bonus["cunning"] += 6.0
        elif pk in ("naturalist", "physician", "cook"):
            branch_synergy_bonus["survival"] += 5.0
            branch_synergy_bonus["physiology"] += 3.0

    # Actual invested points per branch
    actual_branch_pts: dict[str, int] = {b: 0 for b in NON_COMBAT_BRANCHES}
    invested_total = 0
    for sid, rk in ranks.items():
        if rk <= 0 or sid not in all_skills:
            continue
        br = all_skills[sid]["branch"]
        actual_branch_pts[br] = actual_branch_pts.get(br, 0) + int(rk)
        invested_total += int(rk)

    evals = guide.evaluate_build(binfo["build_id"], profile_id=pid, remaining_points_override=rem_pts) if binfo["build_id"] else []

    # Simulate cumulative progression across core build steps, inserting explicit tier-gate filler milestones
    sim_branch_pts = dict(actual_branch_pts)
    sim_total_pts = invested_total
    raw_stages: list[dict[str, Any]] = []
    planned_targets: dict[str, int] = {}
    core_remaining = 0

    for ev in evals:
        if ev.branch not in NON_COMBAT_BRANCHES:
            continue
        sk = all_skills.get(ev.skill_id)
        if not sk:
            continue
        br = ev.branch
        min_bp = int(sk.get("min_branch_points", 0) or 0)
        planned_targets[ev.skill_id] = max(planned_targets.get(ev.skill_id, 0), int(ev.target_rank))

        # If reaching this step's tier requires extra branch points beyond preceding core steps, insert a clear milestone!
        if not ev.completed and sim_branch_pts.get(br, 0) < min_bp:
            gap = min_bp - sim_branch_pts.get(br, 0)
            sim_branch_pts[br] = sim_branch_pts.get(br, 0) + gap
            sim_total_pts += gap
            core_remaining += gap
            raw_stages.append(
                {
                    "phase": "tier_filler",
                    "branch": br,
                    "skill_id": "",
                    "skill_name_ko": f"{BRANCH_SHORT_KO[br]} Tier {ev.tier} 해금 누적 (+{gap}pt)",
                    "tier": int(ev.tier),
                    "current_rank": actual_branch_pts.get(br, 0),
                    "target_rank": min_bp,
                    "max_rank": min_bp,
                    "points_needed": gap,
                    "points_planned": gap,
                    "branch_cum_points": sim_branch_pts[br],
                    "total_cum_points": sim_total_pts,
                    "completed": actual_branch_pts.get(br, 0) >= min_bp,
                    "prereq_met": True,
                    "unmet_reason": "",
                    "reason": f"{_short_ko(ev.name_ko)} 해금에 {BRANCH_SHORT_KO[br]} 누적 {min_bp}pt 필요 — 하위 티어 유틸리티 노드에 자유 배분",
                }
            )

        delta = max(0, int(ev.target_rank) - int(ev.current_rank))
        sim_branch_pts[br] = sim_branch_pts.get(br, 0) + delta
        sim_total_pts += delta
        core_remaining += delta
        raw_stages.append(
            {
                "phase": "core",
                "branch": br,
                "skill_id": ev.skill_id,
                "skill_name_ko": _short_ko(ev.name_ko),
                "tier": int(ev.tier),
                "current_rank": int(ev.current_rank),
                "target_rank": int(ev.target_rank),
                "max_rank": int(ev.max_rank),
                "points_needed": delta,
                "points_planned": int(ev.target_rank),
                "branch_cum_points": sim_branch_pts[br],
                "total_cum_points": sim_total_pts,
                "completed": bool(ev.completed),
                "prereq_met": bool(ev.prereq_met),
                "unmet_reason": ev.unmet_reasons[0] if ev.unmet_reasons else "",
                "reason": ev.reason or sk.get("effect_summary", ""),
            }
        )

    # Calculate Lv.100 surplus budget & ranked non-combat sub-recommendations
    surplus_budget = max(0, MAX_MASTERY_POINTS - sim_total_pts)
    surplus_candidates: list[tuple[float, dict[str, Any], int, str, str]] = []
    for sid, sk in all_skills.items():
        cur_r = int(ranks.get(sid, 0))
        already_planned = max(cur_r, planned_targets.get(sid, 0))
        max_r = int(sk["max_rank"])
        if already_planned >= max_r:
            continue
        base_score, tag, why = _SURPLUS_PRIORITY.get(
            sid, (40.0, "보조 유틸리티", sk.get("effect_summary", ""))
        )
        br = sk["branch"]
        score = base_score + branch_synergy_bonus.get(br, 0.0) - (int(sk["tier"]) * 1.5)
        if branch_synergy_bonus.get(br, 0.0) >= 5.0:
            tag = f"{tag} · 직업 시너지"
        surplus_candidates.append((score, sk, already_planned, tag, why))

    surplus_candidates.sort(key=lambda it: (-it[0], int(it[1]["tier"]), it[1]["skill_id"]))
    surplus_recs: list[SurplusRecommendation] = []
    rem_surplus = surplus_budget
    for idx, (_score, sk, base_rank, tag, why) in enumerate(surplus_candidates, start=1):
        sid = sk["skill_id"]
        br = sk["branch"]
        max_r = int(sk["max_rank"])
        extra = max(0, max_r - base_rank)
        if extra <= 0:
            continue
        take = min(extra, rem_surplus) if rem_surplus > 0 else 0
        suggested_target = base_rank + (take if take > 0 else extra)
        surplus_recs.append(
            SurplusRecommendation(
                rank=idx,
                skill_id=sid,
                branch=br,
                branch_ko=BRANCH_SHORT_KO.get(br, br),
                tier=int(sk["tier"]),
                name_ko=_short_ko(sk["name_ko"]),
                current_rank=int(ranks.get(sid, 0)),
                suggested_target_rank=suggested_target,
                max_rank=max_r,
                extra_points=take if take > 0 else extra,
                synergy_tag=tag,
                reason=why,
            )
        )
        if take > 0:
            sim_branch_pts[br] = sim_branch_pts.get(br, 0) + take
            sim_total_pts += take
            rem_surplus -= take
            raw_stages.append(
                {
                    "phase": "surplus",
                    "branch": br,
                    "skill_id": sid,
                    "skill_name_ko": _short_ko(sk["name_ko"]),
                    "tier": int(sk["tier"]),
                    "current_rank": int(ranks.get(sid, 0)),
                    "target_rank": suggested_target,
                    "max_rank": max_r,
                    "points_needed": max(0, suggested_target - int(ranks.get(sid, 0))),
                    "points_planned": suggested_target,
                    "branch_cum_points": sim_branch_pts[br],
                    "total_cum_points": sim_total_pts,
                    "completed": int(ranks.get(sid, 0)) >= suggested_target,
                    "prereq_met": actual_branch_pts.get(br, 0) >= int(sk.get("min_branch_points", 0) or 0),
                    "unmet_reason": (
                        f"{BRANCH_SHORT_KO[br]} {sk['min_branch_points']}pt 누적 필요"
                        if actual_branch_pts.get(br, 0) < int(sk.get("min_branch_points", 0) or 0)
                        else ""
                    ),
                    "reason": f"[서브 추천] {why}",
                }
            )

    # Determine the single active stage (first incomplete stage whose prereqs are met, else first incomplete)
    active_idx: int | None = None
    for i, st in enumerate(raw_stages):
        if not st["completed"] and st["prereq_met"]:
            active_idx = i
            break
    if active_idx is None:
        for i, st in enumerate(raw_stages):
            if not st["completed"]:
                active_idx = i
                break

    # Compute next_skill_id_in_branch and branch switches
    stages: list[RoadmapStage] = []
    for i, st in enumerate(raw_stages):
        prev_br = raw_stages[i - 1]["branch"] if i > 0 else None
        sw_from = prev_br if (prev_br is not None and prev_br != st["branch"]) else None
        sw_label = (
            f"{BRANCH_SHORT_KO.get(sw_from, sw_from)} → {BRANCH_SHORT_KO.get(st['branch'], st['branch'])} 이동"
            if sw_from
            else ""
        )
        next_in_br: str | None = None
        for j in range(i + 1, len(raw_stages)):
            if raw_stages[j]["branch"] == st["branch"] and raw_stages[j]["skill_id"]:
                next_in_br = raw_stages[j]["skill_id"]
                break
        target_lvl = min(MAX_CHARACTER_LEVEL, max(FIRST_MASTERY_LEVEL, FIRST_MASTERY_LEVEL - 1 + int(st["total_cum_points"])))
        stages.append(
            RoadmapStage(
                stage_num=i + 1,
                phase=st["phase"],
                branch=st["branch"],
                branch_ko=BRANCH_SHORT_KO.get(st["branch"], st["branch"]),
                skill_id=st["skill_id"],
                skill_name_ko=st["skill_name_ko"],
                tier=st["tier"],
                current_rank=st["current_rank"],
                target_rank=st["target_rank"],
                max_rank=st["max_rank"],
                points_needed=st["points_needed"],
                points_planned=st["points_planned"],
                branch_cum_points=st["branch_cum_points"],
                total_cum_points=st["total_cum_points"],
                target_level=target_lvl,
                completed=st["completed"],
                is_active=(i == active_idx),
                prereq_met=st["prereq_met"],
                unmet_reason=st["unmet_reason"],
                branch_switch_from=sw_from,
                branch_switch_label=sw_label,
                next_skill_id_in_branch=next_in_br,
                reason=st["reason"],
            )
        )

    active_stage = stages[active_idx] if active_idx is not None else None

    # Build per-branch sub-tree guides (for '[' branch overlay frames, arrows & switch banners)
    earned_by_lvl = max(0, min(MAX_MASTERY_POINTS, int(prof.character_level or 1) - (FIRST_MASTERY_LEVEL - 1)))
    unaccounted_pts = max(0, earned_by_lvl - rem_pts - invested_total)
    synced_brs = guide.synced_branches(pid)

    branch_guides: dict[str, BranchSubTreeGuide] = {}
    for br in NON_COMBAT_BRANCHES:
        br_ko = BRANCH_SHORT_KO[br]
        br_stages = [s for s in stages if s.branch == br]
        is_act_br = bool(active_stage is not None and active_stage.branch == br)

        # Find the next stage AFTER this branch's current contiguous run
        next_other_stage: RoadmapStage | None = None
        if active_stage is not None:
            if is_act_br:
                for s in stages:
                    if s.stage_num > active_stage.stage_num and not s.completed and s.branch != br:
                        next_other_stage = s
                        break
            else:
                next_other_stage = active_stage

        if active_stage is None:
            switch_banner = "✔ 만렙(Lv.100 · 91pt) 로드맵을 모두 달성했습니다!"
            progress_banner = f"{br_ko} 계열 목표 달성 완료"
        elif is_act_br:
            pts_hint = f"잔여 {rem_pts}pt" if rem_pts > 0 else "다음 포인트 획득 시"
            nxt_txt = ""
            if active_stage.next_skill_id_in_branch:
                nxt_st = next((s for s in br_stages if s.skill_id == active_stage.next_skill_id_in_branch), None)
                if nxt_st:
                    nxt_txt = f" → 다음: {nxt_st.skill_name_ko} ({nxt_st.current_rank}→{nxt_st.target_rank})"
            elif next_other_stage is not None:
                nxt_txt = f" → 완료 후 [{next_other_stage.branch_ko}] 이동"
            switch_banner = ""
            progress_banner = (
                f"▶ Stage {active_stage.stage_num} [{br_ko}] {active_stage.skill_name_ko} "
                f"{active_stage.current_rank}→{active_stage.target_rank} ({pts_hint}){nxt_txt}"
            )
        else:
            br_done_core = all(s.completed for s in br_stages if s.phase == "core")
            other_br_synced = (active_stage.branch in synced_brs) or (actual_branch_pts.get(active_stage.branch, 0) > 0)
            if not br_done_core and not other_br_synced and invested_total == 0 and unaccounted_pts >= 3:
                # Never falsely nag the player to level a skill in an UNSCANNED branch when points were already spent!
                switch_banner = (
                    f"⚠ [{active_stage.branch_ko}] 미스캔 (미반영 {unaccounted_pts}pt 추정) — "
                    f"[{active_stage.branch_ko}] 탭에서 [ 한 번 눌러 실제 랭크 동기화 · 현재 [{br_ko}] 추천 표시"
                )
                progress_banner = f"[{br_ko}] 현재 탭 우선순위 표시 중 ([{active_stage.branch_ko}] 미동기화)"
            else:
                prefix = f"✔ {br_ko} 핵심 단계 완료!" if (br_done_core and any(s.phase == "core" for s in br_stages)) else f"⏭ 현재 우선 카테고리는 [{active_stage.branch_ko}]"
                switch_banner = (
                    f"{prefix} → [뒤로] → [{active_stage.branch_ko}] 계열로 이동해 "
                    f"'{active_stage.skill_name_ko} {active_stage.current_rank}→{active_stage.target_rank}' 투자!"
                )
                progress_banner = f"[{br_ko}] 참고 보기 · 다음 전체 순서: Stage {active_stage.stage_num} [{active_stage.branch_ko}]"

        # Active & next skill IDs inside THIS branch for frame + directional arrow rendering
        br_incomplete_skills = [s for s in br_stages if not s.completed and s.skill_id]
        br_active_sid = (
            active_stage.skill_id
            if (is_act_br and active_stage and active_stage.skill_id)
            else (br_incomplete_skills[0].skill_id if br_incomplete_skills else None)
        )
        br_next_sid: str | None = None
        if br_active_sid:
            found_cur = False
            for s in br_incomplete_skills:
                if found_cur and s.skill_id != br_active_sid:
                    br_next_sid = s.skill_id
                    break
                if s.skill_id == br_active_sid:
                    found_cur = True

        step_dicts: list[dict[str, Any]] = []
        sub_ord = 0
        for s in br_stages:
            if not s.completed:
                sub_ord += 1
            step_dicts.append(
                {
                    "sub_order": None if s.completed else sub_ord,
                    "stage_num": s.stage_num,
                    "phase": s.phase,
                    "skill_id": s.skill_id,
                    "name_ko": s.skill_name_ko,
                    "tier": s.tier,
                    "current_rank": s.current_rank,
                    "target_rank": s.target_rank,
                    "max_rank": s.max_rank,
                    "points_needed": s.points_needed,
                    "branch_cum_points": s.branch_cum_points,
                    "target_level": s.target_level,
                    "completed": s.completed,
                    "is_active": s.is_active,
                    "is_surplus": s.phase == "surplus",
                    "next_skill_id": s.next_skill_id_in_branch,
                    "reason": s.reason,
                }
            )

        branch_guides[br] = BranchSubTreeGuide(
            branch=br,
            branch_ko=br_ko,
            is_active_branch=is_act_br,
            switch_banner=switch_banner,
            progress_banner=progress_banner,
            next_branch_after_this=next_other_stage.branch if next_other_stage else None,
            next_branch_ko=next_other_stage.branch_ko if next_other_stage else "",
            active_skill_id=br_active_sid,
            next_skill_id=br_next_sid,
            steps=tuple(step_dicts),
        )

    core_total_pts = invested_total + core_remaining
    lv100_summary = (
        f"Lv.10→100 총 {MAX_MASTERY_POINTS}pt 예산 · 현재 투자 {invested_total}pt · "
        f"핵심 빌드 잔여 {core_remaining}pt · 만렙 잔여 서브 {surplus_budget}pt"
        + (f" (잔여 {rem_surplus}pt 자유 배분)" if rem_surplus > 0 else " (서브 추천 100% 배정)")
    )

    return FullMasteryRoadmap(
        profile_id=pid,
        profile_tag=prof.display_tag,
        character_level=int(prof.character_level or 1),
        build_id=str(binfo["build_id"]),
        build_name=str(binfo["name"]),
        color_hex=str(binfo["color_hex"]),
        max_mastery_points=MAX_MASTERY_POINTS,
        earned_points_by_level=earned_by_lvl,
        remaining_points=rem_pts,
        invested_points=invested_total,
        core_remaining_points=core_remaining,
        surplus_points_at_100=surplus_budget,
        stages=tuple(stages),
        active_stage=active_stage,
        branch_guides=branch_guides,
        surplus_recommendations=tuple(surplus_recs),
        level_100_summary=lv100_summary,
    )


def mastery_roadmap_to_dict(rm: FullMasteryRoadmap) -> dict[str, Any]:
    return {
        "profile_id": rm.profile_id,
        "profile_tag": rm.profile_tag,
        "character_level": rm.character_level,
        "build_id": rm.build_id,
        "build_name": rm.build_name,
        "color_hex": rm.color_hex,
        "max_mastery_points": rm.max_mastery_points,
        "earned_points_by_level": rm.earned_points_by_level,
        "remaining_points": rm.remaining_points,
        "invested_points": rm.invested_points,
        "core_remaining_points": rm.core_remaining_points,
        "surplus_points_at_100": rm.surplus_points_at_100,
        "level_100_summary": rm.level_100_summary,
        "active_stage": asdict(rm.active_stage) if rm.active_stage else None,
        "stages": [asdict(s) for s in rm.stages],
        "branch_guides": {k: asdict(v) for k, v in rm.branch_guides.items()},
        "surplus_recommendations": [asdict(r) for r in rm.surplus_recommendations],
    }
