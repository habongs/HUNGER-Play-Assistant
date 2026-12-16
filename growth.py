"""Character-specific & build-specific non-combat growth guide + Mastery screen detector (v0.7.0).

Strictly non-combat utility/farming/carry/crafting guidance and verified menu rules:
- Multiple editable builds per profile (name, color, step order, target rank), one active.
- Build colors are used ONLY inside growth/mastery UI/overlays (never confused with quest borders).
- Mastery menu distinguishes Overview (계열 개요) -> Branch Nodes -> Detail Tooltip.
  On Mastery Overview (e.g. 0 remaining points), NEVER guesses node coordinates or invested ranks;
  displays '다음 포인트 획득 시 추천' and the management window's next-recommendation list.
- Abilities (능력) are automatic Lv 3/6/9 unlocks (not allocatable points).
- XP (경험치) shows next milestone unlock conditions.
- Professions (직업) shows target profession synergy, next rank unlock (75/150/225/300), and materials.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import tempfile
import uuid

from growth_seed import (
    BRANCH_LABELS,
    GAME_BUILD,
    LIVING_BY_KEY,
    MASTERY_BRANCHES,
    PROFESSION_PAIRS,
    PROFESSION_TIERS,
    VERIFIED_DATE,
)

try:
    import cv2
    import numpy as np
    HAS_CV2 = True
except ImportError:
    cv2 = None
    np = None
    HAS_CV2 = False


# Growth build colors (deliberately distinct from quest Green #53F291 / Red #FF6068 / Blue #53B4FF)
BUILD_COLOR_PRESETS = {
    "파밍 효율형 (청록)": "#14B8A6",
    "보관·운반형 (보라)": "#A855F7",
    "채집·제작형 (주황)": "#F97316",
    "탐색 보조형 (황금)": "#EAB308",
    "생존 유틸형 (분홍)": "#EC4899",
}


@dataclass(frozen=True)
class BuildStepEval:
    build_id: str
    build_name: str
    color_hex: str
    step_order: int
    skill_id: str
    branch: str
    branch_label: str
    tier: int
    name_ko: str
    name_en: str
    current_rank: int
    target_rank: int
    max_rank: int
    completed: bool
    prereq_met: bool
    unmet_reasons: tuple[str, ...]
    reason: str
    verification_status: str
    source_url: str
    verified_date: str
    game_build: str
    priority_rank: int | None          # 1 = next recommended step, 2 = following, etc.
    action_label: str                  # '다음 투자 1순위' | '다음 포인트 획득 시 1순위' | '선행 미충족' | '달성 완료'


@dataclass(frozen=True)
class MasteryHoverCard:
    skill_id: str
    color_hex: str
    title: str
    priority_label: str
    reason: str
    rank_text: str
    prereq_text: str
    compare_badges: tuple[tuple[str, str, str], ...]   # (build_name, color_hex, label)
    menu_only: str = "growth"


@dataclass(frozen=True)
class MasteryScreenReading:
    screen_kind: str                   # 'mastery_overview' | 'mastery_branch' | 'ability' | 'xp' | 'profession' | 'unknown'
    detected_branches: tuple[str, ...]
    remaining_points: int | None
    status_message: str
    can_match_nodes: bool
    recommendations: tuple[BuildStepEval, ...]


@dataclass(frozen=True)
class MasteryNodeMatch:
    """Verified-node check result gating the opt-in growth guide click-through overlay."""

    screen_kind: str                   # 'mastery_overview' | 'mastery_node' | 'inactive_window' | 'unknown'
    can_show_overlay: bool
    skill_id: str | None
    detected_rank: int | None
    remaining_points: int | None
    card: MasteryHoverCard | None
    reason: str


@dataclass(frozen=True)
class SkillPriorityItem:
    skill_id: str
    branch: str
    name_ko: str
    name_en: str
    tier: int
    sub_rank: int | None               # 1, 2, 3... within this branch; None when completed
    build_step_order: int | None       # 1-based step in active build, or None if extra utility skill
    in_build: bool
    current_rank: int
    target_rank: int
    max_rank: int
    completed: bool
    prereq_met: bool
    unmet_reasons: tuple[str, ...]
    priority_score: float
    status_label: str                  # '즉시 투자' | '다음 포인트' | '선행 필요' | '완료'
    reason: str
    verification_status: str


@dataclass(frozen=True)
class BranchPriorityPlan:
    branch: str                        # 'cunning' | 'physiology' | 'survival' | 'arms' | 'martial'
    name_ko: str
    name_en: str
    rank: int | None                   # 1, 2, 3 for non-combat branches; None for combat-excluded
    excluded_combat: bool
    invested_points: int
    remaining_build_points: int
    top_skill: SkillPriorityItem | None
    skills: tuple[SkillPriorityItem, ...]
    badge_text: str


@dataclass(frozen=True)
class MasteryPriorityPlan:
    profile_id: int
    profile_tag: str
    character_level: int
    build_id: str
    build_name: str
    color_hex: str
    remaining_points: int
    professions: tuple[tuple[str, int], ...]
    profession_synergy_note: str
    off_build_points: int
    off_build_note: str
    branches: tuple[BranchPriorityPlan, ...]
    next_overall: SkillPriorityItem | None
    point_status_label: str


@dataclass(frozen=True)
class GrowthScanResult:
    screen_kind: str                   # 'mastery_overview' | 'mastery_branch' | 'ability' | 'profession' | 'xp' | 'unknown'
    detected_branch: str | None
    branch_boxes: dict[str, tuple[int, int, int, int]]
    node_boxes: dict[str, tuple[int, int, int, int]]
    remaining_points: int | None
    scanned_character_key: str | None
    scanned_level: int | None
    scanned_professions: tuple[tuple[str, int], ...]
    scanned_skill_ranks: dict[str, int]
    updates_applied: tuple[str, ...]
    plan: MasteryPriorityPlan
    summary_lines: tuple[str, ...]
    status_message: str


def _validate_hex_color(color: str) -> str:
    c = (color or "").strip()
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", c):
        raise ValueError("빌드 색상은 #RRGGBB 형식으로 입력하세요.")
    return c.upper()


class GrowthGuide:
    """Profile-scoped build editor, prerequisite evaluator, and menu guidance provider."""

    def __init__(self, store):
        self.store = store
        self.db = store.db

    def _pid(self, profile_id: int | None = None) -> int:
        return self.store.active_profile_id if profile_id is None else int(profile_id)

    def list_skills(self, menu_kind: str | None = None) -> list[dict]:
        if menu_kind:
            rows = self.db.execute(
                "SELECT * FROM HA_Skill WHERE menu_kind=? ORDER BY branch, tier, skill_id",
                (menu_kind,),
            ).fetchall()
        else:
            rows = self.db.execute(
                "SELECT * FROM HA_Skill ORDER BY menu_kind, branch, tier, skill_id"
            ).fetchall()
        return [dict(r) for r in rows]

    def ensure_build_accessible(self, build_id: str, profile_id: int | None = None) -> dict:
        """Verify that `build_id` is either a shared preset or owned by `profile_id`."""
        pid = self._pid(profile_id)
        row = self.db.execute("SELECT * FROM HA_Build WHERE build_id=?", (build_id,)).fetchone()
        if row is None:
            raise ValueError("선택한 빌드가 존재하지 않습니다.")
        owner_pid = int(row["profile_id"])
        is_preset = int(row["is_preset"])
        if not ((owner_pid == 0 and is_preset == 1) or owner_pid == pid):
            raise ValueError("다른 캐릭터 소유의 개인 빌드는 직접 선택하거나 수정할 수 없습니다.")
        return dict(row)

    def list_builds(self, profile_id: int | None = None) -> list[dict]:
        pid = self._pid(profile_id)
        rows = self.db.execute(
            """SELECT b.*, ub.is_active, ub.compare_visible
               FROM HA_UserBuild ub
               JOIN HA_Build b ON b.build_id = ub.build_id
               WHERE ub.profile_id=?
                 AND (b.profile_id=? OR (b.profile_id=0 AND b.is_preset=1))
               ORDER BY ub.is_active DESC, b.is_preset DESC, b.name ASC""",
            (pid, pid),
        ).fetchall()
        return [dict(r) for r in rows]

    def active_build(self, profile_id: int | None = None) -> dict | None:
        builds = self.list_builds(profile_id)
        for b in builds:
            if b["is_active"]:
                return b
        return builds[0] if builds else None

    def build_steps(self, build_id: str) -> list[dict]:
        rows = self.db.execute(
            """SELECT bs.build_id, bs.step_order, bs.skill_id, bs.target_rank, bs.reason,
                      sk.branch, sk.tier, sk.max_rank, sk.name_ko, sk.name_en,
                      sk.min_branch_points, sk.min_level, sk.is_capstone, sk.character_restriction,
                      sk.allocatable, sk.verification_status, sk.source_url, sk.verified_date, sk.game_build
               FROM HA_BuildStep bs
               JOIN HA_Skill sk ON sk.skill_id = bs.skill_id
               WHERE bs.build_id=?
               ORDER BY bs.step_order ASC""",
            (build_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def user_skill_ranks(self, profile_id: int | None = None) -> dict[str, int]:
        pid = self._pid(profile_id)
        return {
            r["skill_id"]: int(r["current_rank"])
            for r in self.db.execute(
                "SELECT skill_id, current_rank FROM HA_UserSkill WHERE profile_id=?", (pid,)
            ).fetchall()
        }

    def set_user_skill_rank(self, skill_id: str, rank: int, profile_id: int | None = None) -> None:
        pid = self._pid(profile_id)
        sk = self.db.execute("SELECT max_rank FROM HA_Skill WHERE skill_id=?", (skill_id,)).fetchone()
        if sk is None:
            raise ValueError("알 수 없는 스킬 ID입니다.")
        max_r = int(sk["max_rank"])
        if type(rank) is not int or not 0 <= rank <= max_r:
            raise ValueError(f"랭크는 0~{max_r} 사이의 정수로 입력하세요.")
        with self.db:
            self.db.execute(
                """INSERT INTO HA_UserSkill(profile_id, skill_id, current_rank, updated_at)
                   VALUES(?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(profile_id, skill_id) DO UPDATE SET
                       current_rank=excluded.current_rank, updated_at=CURRENT_TIMESTAMP""",
                (pid, skill_id, rank),
            )

    def set_active_build(self, build_id: str, profile_id: int | None = None) -> None:
        pid = self._pid(profile_id)
        self.ensure_build_accessible(build_id, pid)
        with self.db:
            self.db.execute("UPDATE HA_UserBuild SET is_active=0 WHERE profile_id=?", (pid,))
            self.db.execute(
                """INSERT INTO HA_UserBuild(profile_id, build_id, is_active, compare_visible, updated_at)
                   VALUES(?, ?, 1, 0, CURRENT_TIMESTAMP)
                   ON CONFLICT(profile_id, build_id) DO UPDATE SET
                       is_active=1, updated_at=CURRENT_TIMESTAMP""",
                (pid, build_id),
            )
            self.db.execute(
                "UPDATE HA_UserProfile SET active_build_id=?, updated_at=CURRENT_TIMESTAMP WHERE profile_id=?",
                (build_id, pid),
            )

    def set_compare_visible(self, build_id: str, visible: bool, profile_id: int | None = None) -> None:
        pid = self._pid(profile_id)
        self.ensure_build_accessible(build_id, pid)
        with self.db:
            self.db.execute(
                """UPDATE HA_UserBuild SET compare_visible=?, updated_at=CURRENT_TIMESTAMP
                   WHERE profile_id=? AND build_id=?""",
                (1 if visible else 0, pid, build_id),
            )

    def clone_build(
        self,
        source_build_id: str,
        target_profile_id: int,
        *,
        name: str | None = None,
        color_hex: str | None = None,
        description: str | None = None,
        steps: list[tuple[str, int, str]] | None = None,
        activate: bool = True,
    ) -> str:
        """Clone a build into a brand-new build_id & independent HA_BuildStep rows owned by target_profile_id."""
        row = self.db.execute("SELECT * FROM HA_Build WHERE build_id=?", (source_build_id,)).fetchone()
        if row is None:
            raise ValueError("복사할 빌드를 찾을 수 없습니다.")
        orig_steps = (
            steps
            if steps is not None
            else [(s["skill_id"], s["target_rank"], s["reason"]) for s in self.build_steps(source_build_id)]
        )
        target_name = name if name is not None else row["name"]
        target_color = color_hex if color_hex is not None else row["color_hex"]
        target_desc = description if description is not None else row["description"]
        return self.create_build(
            target_name,
            target_color,
            orig_steps,
            role_kind=row["role_kind"],
            description=target_desc,
            activate=activate,
            profile_id=int(target_profile_id),
        )

    def create_build(
        self,
        name: str,
        color_hex: str,
        steps: list[tuple[str, int, str]],
        *,
        role_kind: str = "custom",
        description: str = "",
        activate: bool = True,
        profile_id: int | None = None,
    ) -> str:
        """Create a new editable build for this profile."""
        pid = self._pid(profile_id)
        cleaned = " ".join((name or "").split())
        if not 1 <= len(cleaned) <= 48:
            raise ValueError("빌드 이름은 1~48자로 입력하세요.")
        color = _validate_hex_color(color_hex)
        build_id = f"custom_p{pid}_{uuid.uuid4().hex[:8]}"
        prof = self.store.profiles.get(pid)
        ctype = prof.character_key if prof else ""
        with self.db:
            self.db.execute(
                """INSERT INTO HA_Build(
                    build_id, profile_id, name, role_kind, color_hex, character_type,
                    description, is_preset, source_url, verified_date, game_build, verification_status
                ) VALUES(?, ?, ?, ?, ?, ?, ?, 0, 'user_custom', ?, ?, 'custom')""",
                (build_id, pid, cleaned, role_kind, color, ctype, description, VERIFIED_DATE, GAME_BUILD),
            )
            self._write_steps(build_id, steps)
            if activate:
                self.db.execute("UPDATE HA_UserBuild SET is_active=0 WHERE profile_id=?", (pid,))
            self.db.execute(
                """INSERT INTO HA_UserBuild(profile_id, build_id, is_active, compare_visible)
                   VALUES(?, ?, ?, 0)""",
                (pid, build_id, 1 if activate else 0),
            )
            if activate:
                self.db.execute(
                    "UPDATE HA_UserProfile SET active_build_id=? WHERE profile_id=?",
                    (build_id, pid),
                )
        return build_id

    def update_build(
        self,
        build_id: str,
        *,
        name: str | None = None,
        color_hex: str | None = None,
        description: str | None = None,
        steps: list[tuple[str, int, str]] | None = None,
        profile_id: int | None = None,
    ) -> str:
        """Edit build name, color, order, and target ranks.

        If editing a shared preset (`profile_id=0`), clones into a profile-owned editable copy
        so other characters' presets remain intact.
        """
        pid = self._pid(profile_id)
        row = self.ensure_build_accessible(build_id, pid)
        target_name = " ".join((name if name is not None else row["name"]).split())
        if not 1 <= len(target_name) <= 48:
            raise ValueError("빌드 이름은 1~48자로 입력하세요.")
        target_color = _validate_hex_color(color_hex if color_hex is not None else row["color_hex"])
        target_desc = description if description is not None else row["description"]

        if int(row["profile_id"]) == 0 and int(row["is_preset"]) == 1:
            # Clone preset into a profile-scoped custom build cleanly and activate it
            return self.clone_build(
                build_id,
                pid,
                name=target_name,
                color_hex=target_color,
                description=target_desc,
                steps=steps,
                activate=True,
            )

        with self.db:
            self.db.execute(
                """UPDATE HA_Build
                   SET name=?, color_hex=?, description=?, verification_status='custom',
                       updated_at=CURRENT_TIMESTAMP
                   WHERE build_id=? AND profile_id=?""",
                (target_name, target_color, target_desc, build_id, pid),
            )
            if steps is not None:
                self._write_steps(build_id, steps)
        return build_id

    def _write_steps(self, build_id: str, steps: list[tuple[str, int, str]]) -> None:
        self.db.execute("DELETE FROM HA_BuildStep WHERE build_id=?", (build_id,))
        for order, (skill_id, target_rank, reason) in enumerate(steps, start=1):
            sk = self.db.execute("SELECT max_rank, allocatable FROM HA_Skill WHERE skill_id=?", (skill_id,)).fetchone()
            if sk is None:
                raise ValueError(f"알 수 없는 스킬 ID: {skill_id}")
            if not sk["allocatable"]:
                raise ValueError("포인트 배분 대상이 아닌 규칙 항목은 투자 순서에 넣을 수 없습니다.")
            tr = max(1, min(int(target_rank), int(sk["max_rank"])))
            self.db.execute(
                """INSERT INTO HA_BuildStep(build_id, step_order, skill_id, target_rank, reason)
                   VALUES(?, ?, ?, ?, ?)""",
                (build_id, order, skill_id, tr, (reason or "").strip()),
            )

    def evaluate_build(
        self,
        build_id: str | None = None,
        *,
        profile_id: int | None = None,
        remaining_points_override: int | None = None,
    ) -> list[BuildStepEval]:
        """Evaluate every step in a build against current ranks, prerequisites, capstones, and points."""
        pid = self._pid(profile_id)
        prof = self.store.profiles.get(pid) or self.store.profiles.active()
        binfo = (
            self.ensure_build_accessible(build_id, pid)
            if build_id
            else self.active_build(pid)
        )
        if not binfo:
            return []
        bid = binfo["build_id"]
        steps = self.build_steps(bid)
        ranks = self.user_skill_ranks(pid)
        points = prof.mastery_points if remaining_points_override is None else int(remaining_points_override)

        # Compute branch points & capstones currently invested
        all_skills = {
            r["skill_id"]: dict(r)
            for r in self.db.execute("SELECT skill_id, branch, is_capstone, name_ko FROM HA_Skill").fetchall()
        }
        branch_pts: dict[str, int] = {}
        capstones_by_branch: dict[str, set[str]] = {}
        total_capstones: set[str] = set()
        for sid, rk in ranks.items():
            if rk <= 0 or sid not in all_skills:
                continue
            sk = all_skills[sid]
            br = sk["branch"]
            branch_pts[br] = branch_pts.get(br, 0) + rk
            if sk["is_capstone"]:
                capstones_by_branch.setdefault(br, set()).add(sid)
                total_capstones.add(sid)

        # Load explicit skill prerequisites
        prereq_map: dict[str, list[tuple[str, int]]] = {}
        for r in self.db.execute("SELECT skill_id, prereq_skill_id, min_rank FROM HA_SkillPrerequisite").fetchall():
            prereq_map.setdefault(r["skill_id"], []).append((r["prereq_skill_id"], int(r["min_rank"])))

        raw_evals: list[dict] = []
        investable_rank = 0
        for st in steps:
            sid = st["skill_id"]
            cur = ranks.get(sid, 0)
            target = min(int(st["target_rank"]), int(st["max_rank"]))
            completed = cur >= target
            unmet: list[str] = []

            if st["character_restriction"] and st["character_restriction"].lower() != prof.character_key.lower():
                unmet.append(f"캐릭터 제한({st['character_restriction']})")
            if prof.character_level < int(st["min_level"]):
                unmet.append(f"캐릭터 레벨 Lv.{st['min_level']} 필요 (현재 Lv.{prof.character_level})")
            cur_br_pts = branch_pts.get(st["branch"], 0)
            if cur_br_pts < int(st["min_branch_points"]):
                br_ko = BRANCH_LABELS.get(st["branch"], st["branch"])
                unmet.append(f"{br_ko} {st['min_branch_points']}pt 누적 필요 (현재 {cur_br_pts}/{st['min_branch_points']})")
            for pre_id, min_r in prereq_map.get(sid, []):
                pre_cur = ranks.get(pre_id, 0)
                if pre_cur < min_r:
                    pre_name = all_skills.get(pre_id, {}).get("name_ko", pre_id)
                    unmet.append(f"선행 숙련 필요: {pre_name} {pre_cur}/{min_r}")
            if st["is_capstone"] and not completed:
                br_caps = capstones_by_branch.get(st["branch"], set()) - {sid}
                if br_caps:
                    unmet.append("동일 계열 Tier 8 Capstone 이미 보유 (계열당 최대 1개)")
                if len(total_capstones - {sid}) >= 2:
                    unmet.append("전체 Tier 8 Capstone 2개 상한 도달")

            prereq_met = len(unmet) == 0
            prio_rank: int | None = None
            if completed:
                action_label = "달성 완료"
            elif prereq_met:
                investable_rank += 1
                prio_rank = investable_rank
                action_label = (
                    f"다음 투자 {prio_rank}순위"
                    if points > 0
                    else f"다음 포인트 획득 시 {prio_rank}순위"
                )
            else:
                action_label = "선행 미충족"

            raw_evals.append(
                BuildStepEval(
                    build_id=bid,
                    build_name=binfo["name"],
                    color_hex=binfo["color_hex"],
                    step_order=int(st["step_order"]),
                    skill_id=sid,
                    branch=st["branch"],
                    branch_label=BRANCH_LABELS.get(st["branch"], st["branch"]),
                    tier=int(st["tier"]),
                    name_ko=st["name_ko"],
                    name_en=st["name_en"],
                    current_rank=cur,
                    target_rank=target,
                    max_rank=int(st["max_rank"]),
                    completed=completed,
                    prereq_met=prereq_met,
                    unmet_reasons=tuple(unmet),
                    reason=st["reason"],
                    verification_status=st["verification_status"],
                    source_url=st["source_url"],
                    verified_date=st["verified_date"],
                    game_build=st["game_build"],
                    priority_rank=prio_rank,
                    action_label=action_label,
                )
            )
        return raw_evals

    def hover_card_for_skill(
        self,
        skill_id: str,
        *,
        profile_id: int | None = None,
        compare_mode: bool = False,
        remaining_points_override: int | None = None,
    ) -> MasteryHoverCard | None:
        """Build the Mastery-menu-only hover card (build color border + next priority / reason / rank / prereq)."""
        pid = self._pid(profile_id)
        active = self.active_build(pid)
        if not active:
            return None
        evals = self.evaluate_build(
            active["build_id"], profile_id=pid, remaining_points_override=remaining_points_override
        )
        step = next((e for e in evals if e.skill_id == skill_id), None)

        # Optional compare-mode badges from other builds (ONLY shown when compare_mode=True)
        compare_badges: list[tuple[str, str, str]] = []
        if compare_mode:
            for b in self.list_builds(pid):
                if b["build_id"] == active["build_id"] or not b["compare_visible"]:
                    continue
                other_evals = self.evaluate_build(
                    b["build_id"], profile_id=pid, remaining_points_override=remaining_points_override
                )
                other_step = next((e for e in other_evals if e.skill_id == skill_id), None)
                if other_step and not other_step.completed:
                    compare_badges.append((b["name"], b["color_hex"], other_step.action_label))

        if step is None:
            if not compare_badges:
                return None
            sk = self.db.execute("SELECT * FROM HA_Skill WHERE skill_id=?", (skill_id,)).fetchone()
            if not sk:
                return None
            cur = self.user_skill_ranks(pid).get(skill_id, 0)
            return MasteryHoverCard(
                skill_id=skill_id,
                color_hex=compare_badges[0][1],
                title=f"{sk['name_ko']} · 비교 빌드 포함",
                priority_label=compare_badges[0][2],
                reason=sk["effect_summary"],
                rank_text=f"현재 {cur} / 최대 {sk['max_rank']}",
                prereq_text="활성 빌드 미포함 (비교 빌드 참고)",
                compare_badges=tuple(compare_badges),
            )

        prereq_text = "충족" if step.prereq_met else " · ".join(step.unmet_reasons)
        return MasteryHoverCard(
            skill_id=skill_id,
            color_hex=step.color_hex,
            title=f"[{step.build_name}] {step.name_ko}",
            priority_label=step.action_label,
            reason=step.reason,
            rank_text=f"현재 {step.current_rank} → 목표 {step.target_rank} (최대 {step.max_rank})",
            prereq_text=prereq_text,
            compare_badges=tuple(compare_badges),
        )

    def menu_guidance(self, menu_kind: str, profile_id: int | None = None) -> dict:
        """Provide rule-accurate non-combat guidance for 'ability', 'xp_unlock', or 'profession'."""
        pid = self._pid(profile_id)
        prof = self.store.profiles.get(pid) or self.store.profiles.active()
        lvl = prof.character_level

        if menu_kind == "ability":
            char_meta = LIVING_BY_KEY.get(prof.character_key.lower())
            unlock_lines = []
            if char_meta:
                for ulvl, slot_name, desc in char_meta["unlocks"]:
                    state = "해금 완료" if lvl >= ulvl else f"Lv.{ulvl} 도달 시 자동 해금 (남은 {ulvl - lvl}레벨)"
                    unlock_lines.append(f"Lv.{ulvl} {slot_name}: {desc} — [{state}]")
            return {
                "menu_kind": "ability",
                "allocatable": False,
                "title": f"능력 (Abilities) · {prof.display_tag}",
                "summary": "능력은 포인트 투자 항목이 아니라 캐릭터 레벨(Lv.3/6/9)에 따라 자동 해금됩니다. Lv.100 프레스티지 후 타 캐릭터 능력 교차 장착 가능.",
                "items": unlock_lines or ["캐릭터 종류를 설정하면 Lv.3/6/9 자동 해금 목록이 표시됩니다."],
            }

        if menu_kind == "xp_unlock":
            milestones = [
                (3, "캐릭터 패시브 능력 자동 해금"),
                (6, "캐릭터 전술 [Q] 능력 자동 해금"),
                (9, "캐릭터 궁극 [E] 능력 자동 해금"),
                (10, "첫 숙련 포인트 획득 시작 (Lv.10~100 매 레벨 +1, 총 91pt)"),
                (45, "최단 Tier 8 Capstone 숙련 도달 가능 구간 (36pt 누적)"),
                (100, "최대 레벨 도달 · 프레스티지 가능 (창고·직업·평판 유지, 레벨·숙련 초기화)"),
            ]
            lines = []
            next_ms = None
            for mlvl, desc in milestones:
                if lvl >= mlvl:
                    lines.append(f"✔ Lv.{mlvl}: {desc}")
                else:
                    if next_ms is None:
                        next_ms = f"다음 해금 조건: Lv.{mlvl} ({mlvl - lvl}레벨 남음) — {desc}"
                    lines.append(f"○ Lv.{mlvl} (+{mlvl - lvl}Lv): {desc}")
            return {
                "menu_kind": "xp_unlock",
                "allocatable": False,
                "title": f"경험치 · 해금 조건 · {prof.display_tag}",
                "summary": next_ms or "Lv.100 최대 레벨 구간 — 프레스티지 조건 달성.",
                "items": lines,
            }

        if menu_kind == "profession":
            lines = []
            for slot_label, pkey, plvl in (
                ("주 직업", prof.primary_profession, prof.primary_prof_level),
                ("보조 직업", prof.secondary_profession, prof.secondary_prof_level),
            ):
                if not pkey:
                    lines.append(f"{slot_label}: 미선택 — Making Dough(반죽 만들기) 완료 후 샤토에서 50은으로 해금 가능 (채집 1 + 제작 1 조합 권장)")
                    continue
                meta = PROFESSION_PAIRS.get(pkey.lower(), {})
                cur_tier = PROFESSION_TIERS[0][1]
                next_tier = None
                for tlvl, tname in PROFESSION_TIERS:
                    if plvl >= tlvl:
                        cur_tier = f"{tname} (Lv.{tlvl}+)"
                    elif next_tier is None:
                        next_tier = (tlvl, tname)
                partners = ", ".join(meta.get("partners", ())) or "자유 선택"
                next_str = (
                    f"다음 해금: {next_tier[1]} (Lv.{next_tier[0]}, {next_tier[0] - plvl} 남음)"
                    if next_tier
                    else "최고 등급(Mastercrafter) 달성"
                )
                mats = meta.get("materials_by_tier", {})
                mat_hint = ""
                if mats:
                    cur_key = max((k for k in mats if plvl >= k), default=1)
                    mat_hint = f" · 현재 구간 핵심 재료: {mats[cur_key]}"
                lines.append(
                    f"{slot_label}: {pkey} Lv.{plvl} [{cur_tier}] · 연계 직업: {partners} · {next_str}{mat_hint}"
                )
            return {
                "menu_kind": "profession",
                "allocatable": False,
                "title": f"직업 성장 가이드 · {prof.display_tag}",
                "summary": "캐릭터당 최대 2개 직업(채집 1 + 제작 1 추천) · 숙련 구간 1 / 75 / 150 / 225 / 300.",
                "items": lines,
            }

        return {"menu_kind": menu_kind, "allocatable": False, "title": menu_kind, "summary": "", "items": []}

    def compute_mastery_priority_plan(
        self,
        profile_id: int | None = None,
        *,
        remaining_points_override: int | None = None,
    ) -> MasteryPriorityPlan:
        """Compute dynamic category ranks (①②③) and per-category sub-skill upgrade order.

        Gracefully adapts to already-invested or off-build ('mis-allocated') skill points:
          - Skips completed/maxed skills
          - Counts ALL invested points in each branch (including off-build points) toward tier gates
          - Ranks every non-combat branch (기교/신체/생존) and every sub-skill inside each branch
          - Strictly excludes combat branches (근접 전투 / 총기술) per AGENTS.md Rule #2
        """
        pid = self._pid(profile_id)
        prof = self.store.profiles.get(pid) or self.store.profiles.active()
        active = self.active_build(pid)
        build_id = active["build_id"] if active else ""
        build_name = active["name"] if active else "기본 비전투 추천"
        color_hex = active["color_hex"] if active else "#14B8A6"
        rem_pts = prof.mastery_points if remaining_points_override is None else int(remaining_points_override)
        rem_pts = max(0, rem_pts)

        # Load current invested ranks + branch totals + capstones
        ranks = self.user_skill_ranks(pid)
        all_mastery = [sk for sk in self.list_skills("mastery") if int(sk["allocatable"])]
        sk_by_id = {sk["skill_id"]: sk for sk in all_mastery}

        branch_pts: dict[str, int] = {}
        total_capstones = 0
        capstone_branches: set[str] = set()
        for sid, rk in ranks.items():
            if rk <= 0:
                continue
            sk = sk_by_id.get(sid)
            if sk:
                br = sk["branch"]
                branch_pts[br] = branch_pts.get(br, 0) + rk
                if sk["is_capstone"]:
                    total_capstones += 1
                    capstone_branches.add(br)

        # Active build step metadata
        build_steps_by_sid: dict[str, dict] = {}
        if build_id:
            for st in self.build_steps(build_id):
                build_steps_by_sid[st["skill_id"]] = st

        # Explicit skill-to-skill prerequisites
        prereqs_by_skill: dict[str, list[tuple[str, int]]] = {}
        for pr in self.db.execute(
            "SELECT skill_id, prereq_skill_id, min_rank FROM HA_SkillPrerequisite"
        ).fetchall():
            prereqs_by_skill.setdefault(pr["skill_id"], []).append((pr["prereq_skill_id"], int(pr["min_rank"])))

        # Detect already-invested off-build or over-target points (non-judgmental adaptation)
        off_build_pts = 0
        for sid, rk in ranks.items():
            if rk <= 0:
                continue
            st = build_steps_by_sid.get(sid)
            if st is None:
                off_build_pts += rk
            elif rk > int(st["target_rank"]):
                off_build_pts += rk - int(st["target_rank"])

        # Profession context (from HA_professions + profile fallback)
        prof_rows: list[tuple[str, int]] = []
        seen_profs: set[str] = set()
        try:
            for r in self.db.execute(
                "SELECT name, level FROM HA_professions WHERE profile_id=? ORDER BY level DESC, name",
                (pid,),
            ).fetchall():
                key = str(r["name"]).strip().lower()
                if key and key not in seen_profs:
                    seen_profs.add(key)
                    prof_rows.append((key, int(r["level"])))
        except Exception:
            pass
        for pk, pl in (
            (prof.primary_profession, prof.primary_prof_level),
            (prof.secondary_profession, prof.secondary_prof_level),
        ):
            key = (pk or "").strip().lower()
            if key and key not in seen_profs:
                seen_profs.add(key)
                prof_rows.append((key, int(pl or 0)))

        prof_bonus_branches: set[str] = set()
        synergy_parts: list[str] = []
        for pk, pl in prof_rows[:2]:
            meta = PROFESSION_PAIRS.get(pk)
            if meta:
                synergy_parts.append(f"{_PROF_KO_BY_KEY.get(pk, pk)} Lv.{pl}")
                if meta["kind"] == "채집":
                    prof_bonus_branches.add("physiology")
                    prof_bonus_branches.add("cunning")
                else:
                    prof_bonus_branches.add("cunning")
        profession_synergy_note = (
            f"직업 반영: {' + '.join(synergy_parts)}"
            if synergy_parts
            else "직업 미스캔 · 직업 탭에서 [ 키로 스캔하면 시너지가 반영됩니다."
        )

        # Score every non-combat allocatable Mastery skill
        non_combat_branches = ("cunning", "physiology", "survival")
        skills_by_branch: dict[str, list[SkillPriorityItem]] = {b: [] for b in non_combat_branches}

        for sk in all_mastery:
            br = sk["branch"]
            if br not in skills_by_branch:
                continue
            sid = sk["skill_id"]
            st = build_steps_by_sid.get(sid)
            in_build = st is not None
            step_order = int(st["step_order"]) if st else None
            max_r = int(sk["max_rank"])
            target_r = min(max_r, int(st["target_rank"])) if st else max_r
            cur_r = int(ranks.get(sid, 0))
            completed = cur_r >= target_r or cur_r >= max_r

            unmet: list[str] = []
            if sk["character_restriction"] and prof.character_key.lower() != sk["character_restriction"].lower():
                unmet.append(f"캐릭터 제한({sk['character_restriction']})")
            if prof.character_level < int(sk["min_level"]):
                unmet.append(f"Lv.{sk['min_level']} 필요 (현재 Lv.{prof.character_level})")
            min_bp = int(sk["min_branch_points"])
            cur_bp = branch_pts.get(br, 0)
            if cur_bp < min_bp:
                unmet.append(f"{BRANCH_LABELS.get(br, br)} {min_bp}pt 필요 (현재 {cur_bp}pt)")
            for req_sid, req_rk in prereqs_by_skill.get(sid, ()):
                have_rk = int(ranks.get(req_sid, 0))
                if have_rk < req_rk:
                    req_sk = sk_by_id.get(req_sid)
                    req_name = req_sk["name_ko"].split("(", 1)[0].strip() if req_sk else req_sid
                    unmet.append(f"{req_name} {req_rk}랭크 필요 (현재 {have_rk})")
            if sk["is_capstone"] and cur_r == 0:
                if total_capstones >= 2:
                    unmet.append("Capstone 최대 2개 도달")
                elif br in capstone_branches:
                    unmet.append(f"{BRANCH_LABELS.get(br, br)} Capstone 이미 보유")

            prereq_met = len(unmet) == 0
            if completed:
                score = 0.0
                status_label = "완료"
            else:
                base = (1000.0 - (step_order or 1) * 45.0) if in_build else (240.0 - int(sk["tier"]) * 22.0)
                if prereq_met:
                    base += 160.0
                    if cur_r > 0 and in_build:
                        base += 35.0  # Finish partially invested in-build skills; never chase off-build sunk cost
                if sk["verification_status"] == "verified":
                    base += 15.0
                base += _UTILITY_TIEBREAK.get(sid, 0.0)
                if br in prof_bonus_branches and not in_build:
                    base += 12.0
                score = round(base, 2)
                if not prereq_met:
                    status_label = "선행 필요"
                elif rem_pts > 0:
                    status_label = "즉시 투자"
                else:
                    status_label = "다음 포인트"

            reason = (st["reason"] if st and st.get("reason") else sk["effect_summary"]) or ""
            skills_by_branch[br].append(
                SkillPriorityItem(
                    skill_id=sid,
                    branch=br,
                    name_ko=sk["name_ko"].split("(", 1)[0].strip(),
                    name_en=sk["name_en"],
                    tier=int(sk["tier"]),
                    sub_rank=None,
                    build_step_order=step_order,
                    in_build=in_build,
                    current_rank=cur_r,
                    target_rank=target_r,
                    max_rank=max_r,
                    completed=completed,
                    prereq_met=prereq_met,
                    unmet_reasons=tuple(unmet),
                    priority_score=score,
                    status_label=status_label,
                    reason=reason,
                    verification_status=sk["verification_status"],
                )
            )

        # Sort skills inside each non-combat branch and assign 1..N sub_rank to uncompleted skills
        circled = ("①", "②", "③", "④", "⑤")
        provisional_branches: list[tuple[tuple, BranchPriorityPlan]] = []
        all_candidates: list[SkillPriorityItem] = []

        for meta in MASTERY_BRANCHES:
            br = meta["branch"]
            if br not in skills_by_branch:
                continue
            items = skills_by_branch[br]
            items.sort(
                key=lambda s: (
                    1 if s.completed else 0,
                    0 if s.prereq_met else 1,
                    0 if s.in_build else 1,
                    -s.priority_score,
                    s.tier,
                    s.skill_id,
                )
            )
            ranked_items: list[SkillPriorityItem] = []
            sub_idx = 1
            for it in items:
                if it.completed:
                    ranked_items.append(it)
                else:
                    updated = SkillPriorityItem(
                        skill_id=it.skill_id,
                        branch=it.branch,
                        name_ko=it.name_ko,
                        name_en=it.name_en,
                        tier=it.tier,
                        sub_rank=sub_idx,
                        build_step_order=it.build_step_order,
                        in_build=it.in_build,
                        current_rank=it.current_rank,
                        target_rank=it.target_rank,
                        max_rank=it.max_rank,
                        completed=False,
                        prereq_met=it.prereq_met,
                        unmet_reasons=it.unmet_reasons,
                        priority_score=it.priority_score,
                        status_label=it.status_label,
                        reason=it.reason,
                        verification_status=it.verification_status,
                    )
                    ranked_items.append(updated)
                    all_candidates.append(updated)
                    sub_idx += 1

            top_skill = next((s for s in ranked_items if not s.completed), None)
            rem_build_pts = sum(
                max(0, s.target_rank - s.current_rank)
                for s in ranked_items
                if s.in_build and not s.completed
            )
            sort_key = (
                1 if top_skill is None else 0,
                0 if (top_skill and top_skill.in_build and top_skill.prereq_met) else 1,
                0 if (top_skill and top_skill.prereq_met) else 1,
                -(top_skill.priority_score if top_skill else 0.0),
                -rem_build_pts,
                br,
            )
            provisional_branches.append(
                (
                    sort_key,
                    BranchPriorityPlan(
                        branch=br,
                        name_ko=meta["name_ko"],
                        name_en=meta["name_en"],
                        rank=None,
                        excluded_combat=False,
                        invested_points=branch_pts.get(br, 0),
                        remaining_build_points=rem_build_pts,
                        top_skill=top_skill,
                        skills=tuple(ranked_items),
                        badge_text="",
                    ),
                )
            )

        provisional_branches.sort(key=lambda pair: pair[0])
        final_branches: list[BranchPriorityPlan] = []
        for idx, (_sk, bp) in enumerate(provisional_branches, start=1):
            sym = circled[idx - 1] if idx <= len(circled) else f"#{idx}"
            if bp.top_skill is None:
                badge = f"{sym} 완료"
            else:
                ts = bp.top_skill
                badge = f"{sym} {idx}순위 · {ts.name_ko} {ts.current_rank}→{ts.target_rank}"
            final_branches.append(
                BranchPriorityPlan(
                    branch=bp.branch,
                    name_ko=bp.name_ko,
                    name_en=bp.name_en,
                    rank=idx,
                    excluded_combat=False,
                    invested_points=bp.invested_points,
                    remaining_build_points=bp.remaining_build_points,
                    top_skill=bp.top_skill,
                    skills=bp.skills,
                    badge_text=badge,
                )
            )

        # Append combat branches explicitly marked excluded (AGENTS.md Rule #2)
        for meta in MASTERY_BRANCHES:
            br = meta["branch"]
            if br in skills_by_branch:
                continue
            final_branches.append(
                BranchPriorityPlan(
                    branch=br,
                    name_ko=meta["name_ko"],
                    name_en=meta["name_en"],
                    rank=None,
                    excluded_combat=True,
                    invested_points=branch_pts.get(br, 0),
                    remaining_build_points=0,
                    top_skill=None,
                    skills=(),
                    badge_text="전투 제외",
                )
            )

        all_candidates.sort(
            key=lambda s: (
                0 if s.prereq_met else 1,
                0 if s.in_build else 1,
                -s.priority_score,
                s.tier,
                s.skill_id,
            )
        )
        next_overall = all_candidates[0] if all_candidates else None
        off_build_note = (
            f"기존/빌드 외 투자 {off_build_pts}pt 반영 · 남은 스킬 기준 최적 순서 자동 배분"
            if off_build_pts > 0
            else ""
        )
        pt_label = (
            "다음 포인트 획득 시 추천 (현재 0pt)"
            if rem_pts <= 0
            else f"잔여 숙련 포인트 {rem_pts}pt · 즉시 투자 가능"
        )

        return MasteryPriorityPlan(
            profile_id=prof.profile_id,
            profile_tag=prof.display_tag,
            character_level=prof.character_level,
            build_id=build_id,
            build_name=build_name,
            color_hex=color_hex,
            remaining_points=rem_pts,
            professions=tuple(prof_rows),
            profession_synergy_note=profession_synergy_note,
            off_build_points=off_build_pts,
            off_build_note=off_build_note,
            branches=tuple(final_branches),
            next_overall=next_overall,
            point_status_label=pt_label,
        )


_UTILITY_TIEBREAK: dict[str, float] = {
    "mastery_cunning_discerning": 10.0,
    "mastery_phys_iron_spine": 9.0,
    "mastery_cunning_alternate_escape": 8.0,
    "mastery_phys_endurance": 6.0,
    "mastery_cunning_softly_softly": 5.0,
    "mastery_phys_catching_breath": 4.0,
    "mastery_phys_steel_spine": 3.5,
    "mastery_surv_detect_trap": 3.0,
    "mastery_cunning_hidden_sherpa": 2.0,
}

_PROF_KO_BY_KEY: dict[str, str] = {
    "scavenger": "스캐빈저",
    "naturalist": "자연학자",
    "conservator": "보존가",
    "outfitter": "장비 제작자",
    "physician": "의사",
    "cook": "요리사",
    "artificer": "기술자",
    "metallurgist": "금속공",
    "gunsmith": "총기 장인",
}

_PROF_SCAN_ALIASES: dict[str, tuple[str, ...]] = {
    "scavenger": ("스캐빈저", "고물상", "약탈자", "scavenger"),
    "naturalist": ("자연학자", "박물학자", "채집가", "naturalist"),
    "conservator": ("보존가", "복원가", "conservator"),
    "outfitter": ("장비제작자", "장비 제작자", "재봉사", "의상제작자", "outfitter"),
    "physician": ("의사", "의무관", "치료사", "약제사", "physician"),
    "cook": ("요리사", "조리사", "cook"),
    "artificer": ("기술자", "장인", "발명가", "artificer"),
    "metallurgist": ("금속공", "야금술사", "대장장이", "metallurgist"),
    "gunsmith": ("총기장인", "총기 장인", "총포공", "gunsmith"),
}

_LIVING_SCAN_ALIASES: dict[str, tuple[str, ...]] = {
    "gabriel": ("가브리엘", "gabriel"),
    "camille": ("카미유", "까미유", "camille"),
    "alexandre": ("알렉산드르", "알렉산더", "alexandre"),
    "henri": ("앙리", "헨리", "henri"),
    "claire": ("클레르", "클레어", "claire"),
    "marco": ("마르코", "마코", "marco"),
}

_LEVEL_PATTERNS = (
    re.compile(r"(?:lv\.?|level|레벨)\s*(\d{1,3})\b", re.IGNORECASE),
    re.compile(r"\b(\d{1,3})\s*/\s*300\b"),
)


def mastery_plan_to_dict(plan: MasteryPriorityPlan) -> dict:
    """Serialize MasteryPriorityPlan into JSON-ready dict shared by API & Web UI."""
    def _sk(s: SkillPriorityItem) -> dict:
        return {
            "skill_id": s.skill_id,
            "branch": s.branch,
            "name_ko": s.name_ko,
            "name_en": s.name_en,
            "tier": s.tier,
            "sub_rank": s.sub_rank,
            "build_step_order": s.build_step_order,
            "in_build": s.in_build,
            "current_rank": s.current_rank,
            "target_rank": s.target_rank,
            "max_rank": s.max_rank,
            "completed": s.completed,
            "prereq_met": s.prereq_met,
            "unmet_reasons": list(s.unmet_reasons),
            "priority_score": s.priority_score,
            "status_label": s.status_label,
            "reason": s.reason,
            "verification_status": s.verification_status,
        }

    return {
        "profile_id": plan.profile_id,
        "profile_tag": plan.profile_tag,
        "character_level": plan.character_level,
        "build_id": plan.build_id,
        "build_name": plan.build_name,
        "color_hex": plan.color_hex,
        "remaining_points": plan.remaining_points,
        "point_status_label": plan.point_status_label,
        "professions": [
            {"key": k, "name_ko": _PROF_KO_BY_KEY.get(k, k), "level": lvl}
            for k, lvl in plan.professions
        ],
        "profession_synergy_note": plan.profession_synergy_note,
        "off_build_points": plan.off_build_points,
        "off_build_note": plan.off_build_note,
        "next_overall": _sk(plan.next_overall) if plan.next_overall else None,
        "branches": [
            {
                "branch": b.branch,
                "name_ko": b.name_ko,
                "name_en": b.name_en,
                "rank": b.rank,
                "excluded_combat": b.excluded_combat,
                "invested_points": b.invested_points,
                "remaining_build_points": b.remaining_build_points,
                "badge_text": b.badge_text,
                "top_skill": _sk(b.top_skill) if b.top_skill else None,
                "skills": [_sk(s) for s in b.skills],
            }
            for b in plan.branches
        ],
    }


def _ocr_crop_simple(bgr_crop, *, scale: int = 2, invert: bool = False, cancel=None) -> list[str]:
    from win_ocr import recognize

    if bgr_crop is None or bgr_crop.size == 0:
        return []
    img = bgr_crop
    if scale > 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if invert:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        img = 255 - gray
    border_val = tuple(int(v) for v in np.median(img[0], axis=0)) if img.ndim == 3 else int(np.median(img[0]))
    img = cv2.copyMakeBorder(img, 10, 10, 14, 14, cv2.BORDER_CONSTANT, value=border_val)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tmp = Path(tf.name)
    try:
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return []
        tmp.write_bytes(buf.tobytes())
        return recognize(path=tmp, language="ko", cancel=cancel)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _read_mastery_points_from_right_panel(bgr, cancel=None) -> int | None:
    """Read the large remaining Mastery Points digit on the right panel of Mastery Overview.

    Scans relative right-side panel (x=72%..98%, y=48%..92%) without fixed pixel coordinates.
    Never fabricates a number if the panel header isn't present.
    """
    h, w = bgr.shape[:2]
    rx0, rx1 = int(w * 0.72), int(w * 0.98)
    ry0, ry1 = int(h * 0.45), int(h * 0.92)
    panel = bgr[ry0:ry1, rx0:rx1]
    lines = _ocr_crop_simple(panel, scale=1, invert=False, cancel=cancel)
    if "숙련" not in " ".join(lines) and "포인트" not in " ".join(lines):
        lines = _ocr_crop_simple(panel, scale=2, invert=False, cancel=cancel)
    joined = " ".join(lines)
    if "숙련" not in joined and "포인트" not in joined:
        return None
    after = joined.split("포인트", 1)[-1]
    nums = re.findall(r"\d+", after)
    if nums:
        val = int(nums[0])
        if 0 <= val <= 91:
            return val

    # Isolate the large white digit right below the '숙련 포인트' label
    ph, pw = panel.shape[:2]
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
    # Locate bright header text ('숙련 포인트') row, then search directly below it for the large digit
    row_max = gray.max(axis=1)
    bright_y = np.where(row_max >= 140)[0]
    if len(bright_y) == 0:
        return None
    header_y = int(bright_y[0])
    # Digit sits between header_y + ~4% and header_y + ~28% of screen height
    d_y0 = min(ph - 1, header_y + max(18, int(h * 0.025)))
    d_y1 = min(ph, header_y + max(90, int(h * 0.22)))
    digit_roi = panel[d_y0:d_y1, int(pw * 0.15):int(pw * 0.85)]
    if digit_roi.size == 0:
        return None
    d_gray = cv2.cvtColor(digit_roi, cv2.COLOR_BGR2GRAY)
    _, bw = cv2.threshold(d_gray, 130, 255, cv2.THRESH_BINARY)
    ys, xs = np.where(bw > 0)
    if len(xs) >= 15 and len(ys) >= 15:
        x0, x1 = max(0, int(xs.min()) - 6), min(bw.shape[1], int(xs.max()) + 6)
        y0, y1 = max(0, int(ys.min()) - 6), min(bw.shape[0], int(ys.max()) + 6)
        tight_rgb = digit_roi[y0:y1, x0:x1]
        d_lines = _ocr_crop_simple(tight_rgb, scale=3, invert=False, cancel=cancel)
        d_nums = re.findall(r"\d+", "".join(d_lines))
        if d_nums:
            val = int(d_nums[0])
            if 0 <= val <= 91:
                return val
        tight_bw = bw[y0:y1, x0:x1]
        contours, hier = cv2.findContours(tight_bw, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if hier is not None and len(contours) >= 2:
            best_ext = None
            best_area = 0.0
            for idx, cnt in enumerate(contours):
                if hier[0][idx][3] == -1:
                    bx, by, bw_c, bh_c = cv2.boundingRect(cnt)
                    area = cv2.contourArea(cnt)
                    if bh_c >= max(16, int(h * 0.025)) and area > best_area:
                        best_area = area
                        best_ext = (idx, bx, by, bw_c, bh_c)
            if best_ext is not None:
                ext_idx, bx, by, bw_c, bh_c = best_ext
                child = hier[0][ext_idx][2]
                holes = []
                while child != -1:
                    if cv2.contourArea(contours[child]) >= best_area * 0.10:
                        holes.append(cv2.boundingRect(contours[child]))
                    child = hier[0][child][0]
                aspect = bw_c / max(1.0, bh_c)
                if len(holes) == 1 and 0.42 <= aspect <= 0.98:
                    hx, hy, hw_c, hh_c = holes[0]
                    hole_cy = (hy + hh_c / 2.0 - by) / max(1.0, bh_c)
                    if 0.35 <= hole_cy <= 0.65 and hh_c >= bh_c * 0.42:
                        return 0
    return None


def analyze_mastery_screen_bgr(bgr, store, *, cancel=None) -> MasteryScreenReading:
    """Inspect an in-memory Mastery / Character menu BGR frame without guessing hidden nodes."""
    if not HAS_CV2:
        raise RuntimeError("숙련 화면 판별에는 OpenCV(cv2)가 필요합니다.")
    if bgr is None or getattr(bgr, "size", 0) == 0:
        raise ValueError("이미지를 열지 못했습니다.")

    h, w = bgr.shape[:2]
    guide = GrowthGuide(store)

    # Check center region at native 1x scale first (best for large overview labels on dark canvas),
    # falling back to 2x if needed.
    center = bgr[int(h * 0.14):int(h * 0.90), int(w * 0.22):int(w * 0.74)]
    center_lines = _ocr_crop_simple(center, scale=1, invert=False, cancel=cancel)
    joined_center = " ".join(center_lines)
    branch_names_ko = [b["name_ko"] for b in MASTERY_BRANCHES]
    found_branches = tuple(name for name in branch_names_ko if name in joined_center)
    if len(found_branches) < 3:
        center_lines = _ocr_crop_simple(center, scale=2, invert=False, cancel=cancel)
        joined_center = " ".join(center_lines)
        found_branches = tuple(name for name in branch_names_ko if name in joined_center)

    if len(found_branches) >= 3:
        pts = _read_mastery_points_from_right_panel(bgr, cancel=cancel)
        recs = tuple(guide.evaluate_build(remaining_points_override=pts))
        if pts == 0:
            msg = (
                "숙련 개요 화면 감지 · 잔여 숙련 포인트 0 — '다음 포인트 획득 시 추천'으로 표시합니다. "
                "개별 노드가 보이지 않으므로 좌표나 투자 완료 여부를 추정하지 않습니다."
            )
        elif pts is not None:
            msg = (
                f"숙련 개요 화면 감지 · 잔여 숙련 포인트 {pts} — 계열을 선택해 세부 노드로 이동하세요. "
                "개요 화면에서는 개별 노드 좌표를 추정하지 않습니다."
            )
        else:
            msg = (
                "숙련 개요 화면 감지 · 잔여 포인트 숫자 미확인 — 관리창의 다음 추천 목록을 참고하세요. "
                "세부 노드 좌표나 투자 완료 여부를 추정하지 않습니다."
            )
        return MasteryScreenReading(
            screen_kind="mastery_overview",
            detected_branches=found_branches,
            remaining_points=pts,
            status_message=msg,
            can_match_nodes=False,
            recommendations=recs,
        )

    # Otherwise check top nav bar to identify menu tab conservatively
    top_bar = bgr[0:int(h * 0.09), int(w * 0.20):int(w * 0.80)]
    top_text = " ".join(_ocr_crop_simple(top_bar, scale=2, invert=False, cancel=cancel))
    recs = tuple(guide.evaluate_build())
    if "직업" in joined_center or ("수습" in joined_center or "숙련공" in joined_center):
        return MasteryScreenReading(
            "profession", (), None,
            "직업 화면 참고 · 관리창의 직업 성장 가이드(목표 직업·다음 해금·재료)를 확인하세요.",
            False, recs,
        )
    if "경험치" in joined_center:
        return MasteryScreenReading(
            "xp", (), None,
            "경험치 화면 참고 · 포인트 배분 없이 다음 레벨 해금 조건을 확인하세요.",
            False, recs,
        )
    return MasteryScreenReading(
        "unknown",
        found_branches,
        None,
        f"세부 노드 매칭 불확실 (상단 메뉴: {top_text[:40] or '미확인'}) — 관리창의 다음 추천 목록만 제공합니다.",
        False,
        recs,
    )


def analyze_mastery_screen(path: str | Path, store, *, cancel=None) -> MasteryScreenReading:
    """Inspect a Mastery / Character menu screenshot safely without guessing hidden nodes."""
    if not HAS_CV2:
        raise RuntimeError("숙련 화면 판별에는 OpenCV(cv2)가 필요합니다.")
    p = Path(path)
    bgr = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("이미지를 열지 못했습니다.")
    return analyze_mastery_screen_bgr(bgr, store, cancel=cancel)


_MASTERY_CONTEXT_TOKENS = (
    "숙련", "mastery", "rank", "랭크", "단계", "티어", "tier",
    "기교", "신체", "생존", "cunning", "physical", "survival",
)
_RANK_RATIO_RE = re.compile(r"(?<!\d)(\d{1,2})\s*/\s*(\d{1,2})(?!\d)")


def match_mastery_node_bgr(
    bgr,
    store,
    *,
    compare_mode: bool = False,
    cancel=None,
    ocr_lines_override: list[str] | None = None,
) -> MasteryNodeMatch:
    """Verify whether a Mastery menu node tooltip is unambiguously visible.

    Strict safety rule:
    - If Mastery Overview (3+ branch labels) is detected, NEVER opens overlay and NEVER guesses
      node coordinates or invested ranks.
    - Opens overlay (`can_show_overlay=True`) ONLY when Mastery context is present AND exactly
      ONE non-combat allocatable Mastery skill matches uniquely.
    """
    guide = GrowthGuide(store)
    if ocr_lines_override is None:
        overview = analyze_mastery_screen_bgr(bgr, store, cancel=cancel)
        if overview.screen_kind == "mastery_overview":
            return MasteryNodeMatch(
                screen_kind="mastery_overview",
                can_show_overlay=False,
                skill_id=None,
                detected_rank=None,
                remaining_points=overview.remaining_points,
                card=None,
                reason=overview.status_message,
            )
        if overview.screen_kind in ("profession", "xp"):
            return MasteryNodeMatch(
                screen_kind=overview.screen_kind,
                can_show_overlay=False,
                skill_id=None,
                detected_rank=None,
                remaining_points=None,
                card=None,
                reason=overview.status_message,
            )
        h, w = bgr.shape[:2]
        scale = 2 if w < 1200 else 1
        lines = _ocr_crop_simple(bgr, scale=scale, invert=False, cancel=cancel)
        if not lines and scale == 1:
            lines = _ocr_crop_simple(bgr, scale=2, invert=False, cancel=cancel)
    else:
        lines = list(ocr_lines_override)

    joined = " ".join(lines)
    joined_low = joined.lower()
    joined_compact = re.sub(r"\s+", "", joined_low)

    # Guard against Mastery overview text passed via override
    branch_hits = sum(1 for b in MASTERY_BRANCHES if b["name_ko"] in joined)
    if branch_hits >= 3:
        return MasteryNodeMatch(
            screen_kind="mastery_overview",
            can_show_overlay=False,
            skill_id=None,
            detected_rank=None,
            remaining_points=None,
            card=None,
            reason="숙련 개요 화면에서는 개별 노드가 보이지 않아 오버레이를 열지 않습니다.",
        )

    has_context = any(tok in joined_low for tok in _MASTERY_CONTEXT_TOKENS) or bool(
        _RANK_RATIO_RE.search(joined)
    )
    if not has_context:
        return MasteryNodeMatch(
            screen_kind="unknown",
            can_show_overlay=False,
            skill_id=None,
            detected_rank=None,
            remaining_points=None,
            card=None,
            reason="숙련 메뉴/노드 툴팁 맥락이 확인되지 않아 오버레이를 열지 않았습니다. 관리창의 추천 목록을 참고하세요.",
        )

    skills = [sk for sk in guide.list_skills("mastery") if sk["allocatable"]]
    matched: list[dict] = []
    for sk in skills:
        en_key = re.sub(r"\s+", "", (sk["name_en"] or "").lower())
        ko_base = (sk["name_ko"] or "").split("(", 1)[0].strip()
        ko_key = re.sub(r"\s+", "", ko_base.lower())
        hit = (len(en_key) >= 4 and en_key in joined_compact) or (
            len(ko_key) >= 2 and ko_key in joined_compact
        )
        if hit:
            matched.append(sk)

    if len(matched) != 1:
        detail = (
            "복수 노드 후보가 동시에 감지되어" if len(matched) > 1 else "일치하는 비전투 숙련 노드가 확인되지 않아"
        )
        return MasteryNodeMatch(
            screen_kind="unknown",
            can_show_overlay=False,
            skill_id=None,
            detected_rank=None,
            remaining_points=None,
            card=None,
            reason=f"{detail} 오버레이를 열지 않았습니다. 관리창의 다음 추천 목록만 제공합니다.",
        )

    sk = matched[0]
    sid = sk["skill_id"]
    max_r = int(sk["max_rank"])
    parsed_rank: int | None = None
    for m in _RANK_RATIO_RE.finditer(joined):
        cur_v, max_v = int(m.group(1)), int(m.group(2))
        if max_v == max_r and 0 <= cur_v <= max_r:
            parsed_rank = cur_v
            break

    card = guide.hover_card_for_skill(sid, compare_mode=compare_mode)
    return MasteryNodeMatch(
        screen_kind="mastery_node",
        can_show_overlay=card is not None,
        skill_id=sid,
        detected_rank=parsed_rank,
        remaining_points=None,
        card=card,
        reason=f"숙련 노드 확인됨: {sk['name_ko']}" + (f" (관측 랭크 {parsed_rank}/{max_r})" if parsed_rank is not None else ""),
    )


def match_mastery_node_path(
    path: str | Path, store, *, compare_mode: bool = False, cancel=None
) -> MasteryNodeMatch:
    if not HAS_CV2:
        raise RuntimeError("숙련 화면 판별에는 OpenCV(cv2)가 필요합니다.")
    p = Path(path)
    bgr = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("이미지를 열지 못했습니다.")
    return match_mastery_node_bgr(bgr, store, compare_mode=compare_mode, cancel=cancel)


def capture_active_window_mastery_node(
    store,
    *,
    target=None,
    compare_mode: bool = False,
    window_provider=None,
    capture_fn=None,
    cancel=None,
) -> tuple[MasteryNodeMatch, tuple[int, int, int, int] | None, int | None]:
    """One-shot active-window check for a verified Mastery node tooltip (zero polling)."""
    from quest_ocr import capture_region_bgr, get_active_window_bounds

    provider = window_provider or (lambda: get_active_window_bounds(target))
    win_info = provider()
    if win_info is None:
        return (
            MasteryNodeMatch(
                screen_kind="inactive_window",
                can_show_overlay=False,
                skill_id=None,
                detected_rank=None,
                remaining_points=None,
                card=None,
                reason="대상 게임 창이 비활성 상태여서 숙련 오버레이를 열지 않았습니다.",
            ),
            None,
            None,
        )
    hwnd, bounds = win_info
    cap = capture_fn or capture_region_bgr
    bgr = cap(bounds, expected_hwnd=hwnd, cancel=cancel)
    if bgr is None:
        return (
            MasteryNodeMatch(
                screen_kind="inactive_window",
                can_show_overlay=False,
                skill_id=None,
                detected_rank=None,
                remaining_points=None,
                card=None,
                reason="대상 게임 창이 비활성화되어 캡처를 중단했습니다.",
            ),
            None,
            None,
        )
    match = match_mastery_node_bgr(bgr, store, compare_mode=compare_mode, cancel=cancel)
    return match, bounds, hwnd


def _ocr_bgr_boxes(bgr, *, scale: int = 1, language: str = "ko", cancel=None) -> list[dict]:
    """Run WinRT OCR with pixel bounding boxes on an in-memory BGR image."""
    from win_ocr import recognize_boxes

    if bgr is None or getattr(bgr, "size", 0) == 0:
        return []
    img = bgr
    if scale > 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tmp = Path(tf.name)
    try:
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return []
        tmp.write_bytes(buf.tobytes())
        raw = recognize_boxes(path=tmp, language=language, cancel=cancel)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    if scale == 1:
        return raw
    inv = 1.0 / float(scale)
    return [
        {
            "text": b["text"],
            "x": int(round(b["x"] * inv)),
            "y": int(round(b["y"] * inv)),
            "w": max(1, int(round(b["w"] * inv))),
            "h": max(1, int(round(b["h"] * inv))),
        }
        for b in raw
    ]


def _compact_norm(text: str) -> str:
    return re.sub(r"[^0-9a-zA-Z가-힣]", "", (text or "").lower())


def _extract_nearby_int(
    anchor_box: dict,
    all_boxes: list[dict],
    *,
    lo: int,
    hi: int,
    max_dx: int,
    max_dy: int,
) -> int | None:
    """Find a numeric level/value either inside anchor_box or in a nearby box."""
    txt = anchor_box.get("text", "")
    for pat in _LEVEL_PATTERNS:
        m = pat.search(txt)
        if m:
            v = int(m.group(1))
            if lo <= v <= hi:
                return v
    nums_here = re.findall(r"\b(\d{1,3})\b", txt)
    for ns in nums_here:
        v = int(ns)
        if lo <= v <= hi:
            return v
    acx = anchor_box["x"] + anchor_box["w"] * 0.5
    acy = anchor_box["y"] + anchor_box["h"] * 0.5
    best: tuple[float, int] | None = None
    for b in all_boxes:
        if b is anchor_box:
            continue
        bcx = b["x"] + b["w"] * 0.5
        bcy = b["y"] + b["h"] * 0.5
        dx = abs(bcx - acx)
        dy = abs(bcy - acy)
        if dx > max_dx or dy > max_dy:
            continue
        val = None
        for pat in _LEVEL_PATTERNS:
            m = pat.search(b["text"])
            if m:
                cand = int(m.group(1))
                if lo <= cand <= hi:
                    val = cand
                    break
        if val is None:
            m2 = re.fullmatch(r"\s*(\d{1,3})\s*(?:/\s*\d{1,3})?\s*", b["text"])
            if m2:
                cand = int(m2.group(1))
                if lo <= cand <= hi:
                    val = cand
        if val is not None:
            dist = dx + dy * 1.8
            if best is None or dist < best[0]:
                best = (dist, val)
    return best[1] if best is not None else None


def scan_growth_screen_bgr(
    bgr,
    store,
    *,
    persist_scan: bool = True,
    cancel=None,
    ocr_boxes_override: list[dict] | None = None,
) -> GrowthScanResult:
    """One-shot '[' character growth screen scanner & dynamic Mastery priority planner.

    Detects:
      1. Mastery Overview (Skull / 해골) -> exact pixel boxes for 기교/신체/생존/근접 전투/총기술 + remaining pts
      2. Mastery Branch Sub-Tree         -> open branch + visible node boxes & observed X/Y ranks
      3. Professions (직업)              -> scans equipped gathering/crafting professions & levels (1..300)
      4. Abilities (능력)                -> scans character class & level (1..100)
      5. XP (경험치)                     -> scans level & shows milestone guidance
    """
    from economy import Economy

    if bgr is None and ocr_boxes_override is None:
        raise ValueError("분석할 화면 프레임이 없습니다.")
    h, w = (bgr.shape[:2] if bgr is not None else (1080, 1920))
    boxes = list(ocr_boxes_override) if ocr_boxes_override is not None else _ocr_bgr_boxes(bgr, scale=1, cancel=cancel)

    body_boxes = [b for b in boxes if b["y"] >= int(h * 0.09)]
    body_text = " ".join(b["text"] for b in body_boxes)
    body_compact = _compact_norm(body_text)

    # 1. Check Mastery Skull Overview: locate all 5 branch labels in body region
    branch_boxes: dict[str, tuple[int, int, int, int]] = {}
    for meta in MASTERY_BRANCHES:
        br = meta["branch"]
        ko_key = _compact_norm(meta["name_ko"])
        en_key = _compact_norm(meta["name_en"])
        for b in body_boxes:
            c = _compact_norm(b["text"])
            if not c or len(c) > 16:
                continue
            if c == ko_key or c == en_key or (len(ko_key) >= 2 and ko_key in c and len(c) <= len(ko_key) + 3):
                branch_boxes[br] = (int(b["x"]), int(b["y"]), int(b["w"]), int(b["h"]))
                break

    guide = GrowthGuide(store)
    updates: list[str] = []

    if len(branch_boxes) >= 3:
        rem_pts: int | None = None
        if bgr is not None and ocr_boxes_override is None:
            rem_pts = _read_mastery_points_from_right_panel(bgr, cancel=cancel)
        if rem_pts is None:
            # Check boxes near '숙련 포인트'
            for b in body_boxes:
                if "포인트" in b["text"]:
                    rem_pts = _extract_nearby_int(
                        b, body_boxes, lo=0, hi=91,
                        max_dx=int(w * 0.14), max_dy=int(h * 0.14),
                    )
                    break
        if persist_scan and rem_pts is not None:
            prof = store.profiles.active()
            if prof.mastery_points != rem_pts:
                store.profiles.update(prof.profile_id, mastery_points=rem_pts)
                updates.append(f"잔여 숙련 포인트 {rem_pts}pt 반영")
        plan = guide.compute_mastery_priority_plan(remaining_points_override=rem_pts)
        summary = [
            f"숙련 개요(해골) 감지 · {plan.point_status_label}",
            f"활성 빌드: {plan.build_name} · {plan.profession_synergy_note}",
        ]
        if plan.off_build_note:
            summary.append(plan.off_build_note)
        return GrowthScanResult(
            screen_kind="mastery_overview",
            detected_branch=None,
            branch_boxes=branch_boxes,
            node_boxes={},
            remaining_points=rem_pts,
            scanned_character_key=None,
            scanned_level=None,
            scanned_professions=(),
            scanned_skill_ranks={},
            updates_applied=tuple(updates),
            plan=plan,
            summary_lines=tuple(summary),
            status_message=f"숙련 개요(해골) 우선순위 표시 · {plan.build_name} ({plan.point_status_label})",
        )

    # 2. Check Profession screen (직업): look for profession names + levels (0..300)
    scanned_profs: list[tuple[str, int]] = []
    seen_pkeys: set[str] = set()
    for pkey, aliases in _PROF_SCAN_ALIASES.items():
        for b in body_boxes:
            c = _compact_norm(b["text"])
            if any(_compact_norm(al) in c for al in aliases):
                lvl = _extract_nearby_int(
                    b, body_boxes, lo=1, hi=300,
                    max_dx=int(w * 0.22), max_dy=int(h * 0.10),
                )
                if pkey not in seen_pkeys:
                    seen_pkeys.add(pkey)
                    scanned_profs.append((pkey, lvl if lvl is not None else 1))
                break

    prof_context = (
        len(scanned_profs) >= 1
        and (
            len(scanned_profs) >= 2
            or any(tok in body_text for tok in ("채집", "제작", "수습", "숙련공", "전문가", "장인", "대가", "직업", "/300"))
        )
    )
    if prof_context:
        econ = Economy(store)
        chosen = scanned_profs[:2]
        if persist_scan:
            for pkey, plvl in chosen:
                econ.save_profession(pkey, int(plvl))
                updates.append(f"{_PROF_KO_BY_KEY.get(pkey, pkey)} Lv.{plvl} 저장")
            store.invalidate_caches()
        plan = guide.compute_mastery_priority_plan()
        prof_desc = ", ".join(f"{_PROF_KO_BY_KEY.get(k, k)} Lv.{v}" for k, v in chosen)
        g_info = guide.menu_guidance("profession")
        summary = [
            f"직업 스캔 완료: {prof_desc}",
            *g_info.get("items", [])[:3],
        ]
        return GrowthScanResult(
            screen_kind="profession",
            detected_branch=None,
            branch_boxes={},
            node_boxes={},
            remaining_points=None,
            scanned_character_key=None,
            scanned_level=None,
            scanned_professions=tuple(chosen),
            scanned_skill_ranks={},
            updates_applied=tuple(updates),
            plan=plan,
            summary_lines=tuple(summary),
            status_message=f"직업 스캔 저장 완료 ({prof_desc}) · 숙련 탭에서 [ 키로 우선순위를 확인하세요.",
        )

    # 3. Check Mastery Branch Sub-Tree (specific non-combat branch + visible skill nodes / X/Y ranks)
    non_combat_skills = [
        sk for sk in guide.list_skills("mastery")
        if int(sk["allocatable"]) and sk["branch"] in ("cunning", "physiology", "survival")
    ]
    node_boxes: dict[str, tuple[int, int, int, int]] = {}
    scanned_ranks: dict[str, int] = {}
    branch_votes: dict[str, int] = {}
    for sk in non_combat_skills:
        sid = sk["skill_id"]
        en_key = _compact_norm(sk["name_en"])
        ko_key = _compact_norm((sk["name_ko"] or "").split("(", 1)[0])
        hits = []
        for b in body_boxes:
            c = _compact_norm(b["text"])
            if (len(en_key) >= 4 and en_key in c) or (len(ko_key) >= 2 and ko_key in c):
                hits.append(b)
        if len(hits) == 1:
            hb = hits[0]
            node_boxes[sid] = (int(hb["x"]), int(hb["y"]), int(hb["w"]), int(hb["h"]))
            branch_votes[sk["branch"]] = branch_votes.get(sk["branch"], 0) + 2
            # Check X/Y rank in the box or right below/beside it
            max_r = int(sk["max_rank"])
            for cand_b in [hb, *body_boxes]:
                if cand_b is not hb:
                    if abs(cand_b["x"] - hb["x"]) > int(w * 0.14) or abs(cand_b["y"] - hb["y"]) > int(h * 0.08):
                        continue
                m = _RANK_RATIO_RE.search(cand_b["text"])
                if m:
                    cv_r, mv_r = int(m.group(1)), int(m.group(2))
                    if mv_r == max_r and 0 <= cv_r <= max_r:
                        scanned_ranks[sid] = cv_r
                        break

    # Also detect open branch header if a single non-combat branch label appears prominently
    detected_branch: str | None = None
    if branch_votes:
        detected_branch = max(branch_votes, key=branch_votes.get)
    elif len(branch_boxes) == 1:
        only_br = next(iter(branch_boxes))
        if only_br in ("cunning", "physiology", "survival"):
            detected_branch = only_br

    if detected_branch is not None and (node_boxes or any(tok in body_text for tok in ("티어", "랭크", "포인트", "초기화", "숙련"))):
        if persist_scan and scanned_ranks:
            for sid, rk in scanned_ranks.items():
                guide.set_user_skill_rank(sid, rk)
                sk_name = next((s["name_ko"].split("(", 1)[0].strip() for s in non_combat_skills if s["skill_id"] == sid), sid)
                updates.append(f"{sk_name} {rk}랭크 반영")
        plan = guide.compute_mastery_priority_plan()
        br_plan = next((b for b in plan.branches if b.branch == detected_branch), None)
        br_name = BRANCH_LABELS.get(detected_branch, detected_branch)
        summary = [
            f"숙련 세부 계열: {br_name} · {plan.build_name}",
            f"관측 노드 {len(node_boxes)}개 · 랭크 반영 {len(scanned_ranks)}건",
        ]
        if br_plan and br_plan.top_skill:
            ts = br_plan.top_skill
            summary.append(f"하위 1순위: {ts.name_ko} ({ts.current_rank}→{ts.target_rank}) · {ts.status_label}")
        return GrowthScanResult(
            screen_kind="mastery_branch",
            detected_branch=detected_branch,
            branch_boxes=branch_boxes,
            node_boxes=node_boxes,
            remaining_points=None,
            scanned_character_key=None,
            scanned_level=None,
            scanned_professions=(),
            scanned_skill_ranks=scanned_ranks,
            updates_applied=tuple(updates),
            plan=plan,
            summary_lines=tuple(summary),
            status_message=f"{br_name} 세부 스킬 투자 순서 표시 ({plan.build_name})",
        )

    # 4. Check Abilities (능력) screen: scan Living character name + character level (1..100)
    scanned_char: str | None = None
    for ckey, aliases in _LIVING_SCAN_ALIASES.items():
        if any(_compact_norm(al) in body_compact for al in aliases):
            scanned_char = ckey
            break
    scanned_lvl: int | None = None
    for b in boxes:
        for pat in _LEVEL_PATTERNS[:1]:
            m = pat.search(b["text"])
            if m:
                v = int(m.group(1))
                if 1 <= v <= 100:
                    scanned_lvl = v
                    break
        if scanned_lvl is not None:
            break

    ability_context = any(
        tok in body_text for tok in ("패시브", "전술", "궁극", "자동 해금", "능력", "프레스티지")
    ) or (scanned_char is not None and scanned_lvl is not None)
    if ability_context:
        if persist_scan:
            prof = store.profiles.active()
            kwargs = {}
            if scanned_lvl is not None and prof.character_level != scanned_lvl:
                kwargs["character_level"] = scanned_lvl
                updates.append(f"캐릭터 레벨 Lv.{scanned_lvl} 반영")
            if scanned_char and prof.character_key in ("", "other"):
                kwargs["character_key"] = scanned_char
                updates.append(f"캐릭터 {LIVING_BY_KEY[scanned_char]['label_ko']} 반영")
            if kwargs:
                store.profiles.update(prof.profile_id, **kwargs)
        plan = guide.compute_mastery_priority_plan()
        ab_info = guide.menu_guidance("ability")
        summary = [
            f"능력 스캔 완료 · {plan.profile_tag}",
            *ab_info.get("items", [])[:3],
        ]
        return GrowthScanResult(
            screen_kind="ability",
            detected_branch=None,
            branch_boxes={},
            node_boxes={},
            remaining_points=None,
            scanned_character_key=scanned_char,
            scanned_level=scanned_lvl,
            scanned_professions=(),
            scanned_skill_ranks={},
            updates_applied=tuple(updates),
            plan=plan,
            summary_lines=tuple(summary),
            status_message=f"능력 스캔 완료 ({plan.profile_tag}) · 숙련 탭에서 [ 키로 우선순위를 확인하세요.",
        )

    # 5. Check XP (경험치) screen
    if "경험치" in body_text or "프레스티지" in body_text:
        if persist_scan and scanned_lvl is not None:
            prof = store.profiles.active()
            if prof.character_level != scanned_lvl:
                store.profiles.update(prof.profile_id, character_level=scanned_lvl)
                updates.append(f"캐릭터 레벨 Lv.{scanned_lvl} 반영")
        plan = guide.compute_mastery_priority_plan()
        xp_info = guide.menu_guidance("xp_unlock")
        return GrowthScanResult(
            screen_kind="xp",
            detected_branch=None,
            branch_boxes={},
            node_boxes={},
            remaining_points=None,
            scanned_character_key=scanned_char,
            scanned_level=scanned_lvl,
            scanned_professions=(),
            scanned_skill_ranks={},
            updates_applied=tuple(updates),
            plan=plan,
            summary_lines=(xp_info.get("summary", ""), *xp_info.get("items", [])[:4]),
            status_message=f"경험치 해금 가이드 표시 ({plan.profile_tag})",
        )

    # 6. Fallback: show active build roadmap summary without guessing coordinates
    plan = guide.compute_mastery_priority_plan()
    return GrowthScanResult(
        screen_kind="unknown",
        detected_branch=None,
        branch_boxes={},
        node_boxes={},
        remaining_points=None,
        scanned_character_key=None,
        scanned_level=None,
        scanned_professions=(),
        scanned_skill_ranks={},
        updates_applied=(),
        plan=plan,
        summary_lines=(
            f"{plan.profile_tag} · {plan.build_name} ({plan.point_status_label})",
            "능력 / 직업 / 숙련(해골) / 세부 스킬 화면에서 [ 키를 누르면 자동 스캔과 순위가 표시됩니다.",
        ),
        status_message=f"성장 가이드 요약 표시 · 능력·직업·숙련 화면에서 [ 키를 누르면 자동 스캔합니다.",
    )
