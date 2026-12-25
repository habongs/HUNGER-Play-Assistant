"""Character-specific & build-specific non-combat growth guide + Mastery screen detector (v0.7.0).

Strictly non-combat utility/farming/carry/crafting guidance and verified menu rules:
- Editable builds per profile (name, color, step order, target rank), colors isolated to growth menus.
- Mastery Overview -> Branch Nodes -> Detail Tooltip (never guesses node ranks on 0pt overview).
- Abilities (Lv 3/6/9 auto unlocks), XP milestones, and Professions (75/150/225/300) guidance.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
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
    PROFESSION_ROLE_GUIDES,
    PROFESSION_TIERS,
    VERIFIED_DATE,
    XP_LEVELING_TIPS,
)

from core import vision_ops as cv2

if cv2.HAS_NATIVE_VISION:
    import numpy as np
    HAS_CV2 = True
else:  # pragma: no cover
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
    earned_points_by_level: int = 0
    invested_points_total: int = 0
    unaccounted_points: int = 0
    post_allocation_remaining: int = 0
    spend_plan_note: str = ""
    budget_summary_note: str = ""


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
    scanned_xp: dict | None = None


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
        self._ensure_latest_skill_catalog()

    def _ensure_latest_skill_catalog(self) -> None:
        """Idempotently refresh HA_Skill catalog rows (e.g. Tier I-VIII tiles) without touching HA_UserSkill."""
        try:
            row = self.db.execute(
                "SELECT 1 FROM HA_Skill WHERE skill_id='mastery_cunning_arms_dealer' LIMIT 1"
            ).fetchone()
            if row is None:
                from migrations import seed_growth_catalog
                with self.db:
                    seed_growth_catalog(self.db)
        except Exception:
            pass

    def synced_branches(self, profile_id: int | None = None) -> set[str]:
        """Return branch keys whose real skill ranks have been scanned or updated for this profile."""
        pid = self._pid(profile_id)
        raw = self.store.get(f"mastery.synced_branches.p{pid}", "[]")
        try:
            items = json.loads(raw or "[]")
            if isinstance(items, list):
                return {str(x).strip().lower() for x in items if str(x).strip()}
        except (ValueError, TypeError):
            pass
        return set()

    def mark_branch_synced(self, branch: str, profile_id: int | None = None) -> None:
        br = (branch or "").strip().lower()
        if not br:
            return
        pid = self._pid(profile_id)
        cur = self.synced_branches(pid)
        if br not in cur:
            cur.add(br)
            self.store.set(
                f"mastery.synced_branches.p{pid}",
                json.dumps(sorted(cur), ensure_ascii=False),
            )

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
        sk = self.db.execute("SELECT max_rank, branch FROM HA_Skill WHERE skill_id=?", (skill_id,)).fetchone()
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
        if sk["branch"]:
            self.mark_branch_synced(str(sk["branch"]), pid)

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
                    build_id=bid, build_name=binfo["name"], color_hex=binfo["color_hex"],
                    step_order=int(st["step_order"]), skill_id=sid, branch=st["branch"],
                    branch_label=BRANCH_LABELS.get(st["branch"], st["branch"]), tier=int(st["tier"]),
                    name_ko=st["name_ko"], name_en=st["name_en"], current_rank=cur, target_rank=target,
                    max_rank=int(st["max_rank"]), completed=completed, prereq_met=prereq_met,
                    unmet_reasons=tuple(unmet), reason=st["reason"],
                    verification_status=st["verification_status"], source_url=st["source_url"],
                    verified_date=st["verified_date"], game_build=st["game_build"],
                    priority_rank=prio_rank, action_label=action_label,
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

    def _xp_setting_key(self, pid: int) -> str:
        return f"profile.xp.p{int(pid)}"

    def get_xp_snapshot(self, profile_id: int | None = None) -> dict:
        """Return synced XP progress, Prestige level, next milestone, and non-combat leveling tips."""
        pid = self._pid(profile_id)
        prof = self.store.profiles.get(pid) or self.store.profiles.active()
        lvl = int(prof.character_level or 1)
        raw = self.store.get(self._xp_setting_key(pid), "") or ""
        saved: dict = {}
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    saved = parsed
            except (ValueError, TypeError):
                saved = {}

        cur_xp = saved.get("current_xp")
        nxt_xp = saved.get("next_xp")
        xp_pct = saved.get("xp_pct")
        if xp_pct is None and isinstance(cur_xp, int) and isinstance(nxt_xp, int) and nxt_xp > 0:
            xp_pct = round(min(100.0, max(0.0, (cur_xp / float(nxt_xp)) * 100.0)), 1)
        prestige = int(saved.get("prestige_level") or 0)
        milestones = [
            (3, "캐릭터 패시브 능력 자동 해금"),
            (6, "캐릭터 전술 [Q] 능력 자동 해금"),
            (9, "캐릭터 궁극 [E] 능력 자동 해금"),
            (10, "첫 숙련 포인트 획득 시작 (Lv.10~100 매 레벨 +1, 총 91pt)"),
            (45, "최단 Tier 8 Capstone 숙련 도달 가능 구간 (36pt 누적)"),
            (100, "최대 레벨 · 프레스티지 가능 (창고·직업·평판 유지, 정신의 씨앗 획득)"),
        ]
        ms_list = []
        next_ms = None
        for mlvl, desc in milestones:
            reached = lvl >= mlvl
            rem = max(0, mlvl - lvl)
            entry = {"level": mlvl, "desc": desc, "reached": reached, "remaining": rem}
            ms_list.append(entry)
            if not reached and next_ms is None:
                next_ms = entry
        return {
            "profile_id": pid,
            "level": lvl,
            "current_xp": cur_xp if isinstance(cur_xp, int) else None,
            "next_xp": nxt_xp if isinstance(nxt_xp, int) else None,
            "xp_pct": float(xp_pct) if isinstance(xp_pct, (int, float)) else None,
            "prestige_level": prestige,
            "updated_at": str(saved.get("updated_at") or ""),
            "source": str(saved.get("source") or ""),
            "next_milestone": next_ms,
            "milestones": ms_list,
            "leveling_tips": list(XP_LEVELING_TIPS),
        }

    def save_xp_snapshot(
        self,
        *,
        level: int | None = None,
        current_xp: int | None = None,
        next_xp: int | None = None,
        xp_pct: float | None = None,
        prestige_level: int | None = None,
        source: str = "scan",
        profile_id: int | None = None,
    ) -> dict:
        """Persist synced character level & XP/Prestige snapshot cleanly for active profile."""
        pid = self._pid(profile_id)
        prof = self.store.profiles.get(pid) or self.store.profiles.active()
        existing = self.get_xp_snapshot(pid)

        new_lvl = prof.character_level
        if level is not None and isinstance(level, int) and 1 <= level <= 100:
            new_lvl = level
            if prof.character_level != level:
                self.store.profiles.update(pid, character_level=level)

        c_xp = current_xp if isinstance(current_xp, int) and current_xp >= 0 else existing.get("current_xp")
        n_xp = next_xp if isinstance(next_xp, int) and next_xp > 0 else existing.get("next_xp")
        if xp_pct is not None and isinstance(xp_pct, (int, float)) and 0.0 <= float(xp_pct) <= 100.0:
            pct = round(float(xp_pct), 1)
        elif isinstance(c_xp, int) and isinstance(n_xp, int) and n_xp > 0:
            pct = round(min(100.0, max(0.0, (c_xp / float(n_xp)) * 100.0)), 1)
        else:
            pct = existing.get("xp_pct")

        prest = (
            int(prestige_level)
            if isinstance(prestige_level, int) and 0 <= prestige_level <= 99
            else int(existing.get("prestige_level") or 0)
        )
        payload = {
            "level": int(new_lvl),
            "current_xp": c_xp,
            "next_xp": n_xp,
            "xp_pct": pct,
            "prestige_level": prest,
            "source": str(source or "scan"),
            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }
        with self.db:
            self.store.set(self._xp_setting_key(pid), json.dumps(payload, ensure_ascii=False))
        return self.get_xp_snapshot(pid)

    def _equipped_professions_for_profile(self, pid: int) -> list[tuple[str, int]]:
        prof = self.store.profiles.get(pid) or self.store.profiles.active()
        rows: list[tuple[str, int]] = []
        seen: set[str] = set()
        try:
            for r in self.db.execute(
                "SELECT name, level FROM HA_professions WHERE profile_id=? ORDER BY level DESC, name",
                (pid,),
            ).fetchall():
                key = str(r["name"] or "").strip().lower()
                if key and key not in seen:
                    seen.add(key)
                    rows.append((key, int(r["level"])))
        except Exception:
            pass
        for pk, pl in (
            (prof.primary_profession, prof.primary_prof_level),
            (prof.secondary_profession, prof.secondary_prof_level),
        ):
            key = (pk or "").strip().lower()
            if key and key not in seen:
                seen.add(key)
                rows.append((key, int(pl or 0)))
        return rows[:2]

    def ability_and_profession_guide(self, profile_id: int | None = None) -> dict:
        """Return character-specific & profession-specific non-combat ability / unlock / synergy guide."""
        pid = self._pid(profile_id)
        prof = self.store.profiles.get(pid) or self.store.profiles.active()
        lvl = int(prof.character_level or 1)
        ckey = (prof.character_key or "gabriel").lower()
        char_meta = LIVING_BY_KEY.get(ckey) or LIVING_BY_KEY["gabriel"]
        equipped = self._equipped_professions_for_profile(pid)
        eq_keys = {k for k, _ in equipped}

        unlocks = [
            {"level": ulvl, "slot": slot_name, "desc": desc, "unlocked": lvl >= ulvl, "remaining_levels": max(0, ulvl - lvl)}
            for ulvl, slot_name, desc in char_meta["unlocks"]
        ]
        rec_pairs = [
            {
                "gather_key": g_key, "gather_ko": _PROF_KO_BY_KEY.get(g_key, g_key),
                "craft_key": c_key, "craft_ko": _PROF_KO_BY_KEY.get(c_key, c_key),
                "reason": why, "matches_current": (g_key in eq_keys and c_key in eq_keys),
            }
            for g_key, c_key, why in char_meta.get("recommended_prof_pairs", ())
        ]
        eq_tips = [
            {
                "key": pk, "name_ko": rmeta["name_ko"], "kind": rmeta["kind"],
                "level": plvl, "focus": rmeta["focus"], "priority_tip": rmeta["priority_tip"],
            }
            for pk, plvl in equipped
            for rmeta in (PROFESSION_ROLE_GUIDES.get(pk),)
            if rmeta
        ]
        rec_bid = char_meta.get("recommended_build_id", "preset_farming_efficiency")
        rec_bname = {
            "preset_farming_efficiency": "파밍 효율형",
            "preset_carry_storage": "보관·운반형",
            "preset_gather_craft": "채집·제작형",
        }.get(rec_bid, rec_bid)

        return {
            "profile_id": pid,
            "character_key": char_meta["character_key"],
            "character_name_ko": char_meta["name_ko"],
            "character_name_en": char_meta["name_en"],
            "character_level": lvl,
            "role_summary": char_meta["role_summary"],
            "allocatable": False,
            "unlocks": unlocks,
            "ability_priority_steps": list(char_meta.get("ability_priority_steps", ())),
            "recommended_build_id": rec_bid,
            "recommended_build_name": rec_bname,
            "recommended_prof_pairs": rec_pairs,
            "equipped_profession_tips": eq_tips,
            "prestige_cross_passive": char_meta.get("prestige_cross_passive", ""),
            "prestige_cross_tactical": char_meta.get("prestige_cross_tactical", ""),
            "source_url": char_meta.get("source_url", ""),
            "verified_date": VERIFIED_DATE,
            "game_build": GAME_BUILD,
        }

    def menu_guidance(self, menu_kind: str, profile_id: int | None = None) -> dict:
        """Provide rule-accurate non-combat guidance for 'ability', 'xp_unlock', or 'profession'."""
        pid = self._pid(profile_id)
        prof = self.store.profiles.get(pid) or self.store.profiles.active()
        lvl = prof.character_level

        if menu_kind == "ability":
            ag = self.ability_and_profession_guide(pid)
            unlock_lines = []
            for u in ag["unlocks"]:
                state = "해금 완료" if u["unlocked"] else f"Lv.{u['level']} 도달 시 자동 해금 (남은 {u['remaining_levels']}레벨)"
                unlock_lines.append(f"Lv.{u['level']} {u['slot']}: {u['desc']} — [{state}]")
            if ag["recommended_prof_pairs"]:
                p0 = ag["recommended_prof_pairs"][0]
                unlock_lines.append(f"추천 직업 1순위: {p0['gather_ko']} + {p0['craft_ko']} — {p0['reason']}")
            if ag["prestige_cross_passive"]:
                unlock_lines.append(f"Lv.100 프레스티지 교차 추천: 패시브 [{ag['prestige_cross_passive']}]")
            if ag["equipped_profession_tips"]:
                t0 = ag["equipped_profession_tips"][0]
                unlock_lines.append(f"현재 직업({t0['name_ko']}) 우선 팁: {t0['priority_tip']}")
            return {
                "menu_kind": "ability",
                "allocatable": False,
                "title": f"능력 (Abilities) · {prof.display_tag}",
                "summary": (
                    f"{ag['character_name_ko']} — 능력은 포인트 투자 항목이 아니라 Lv.3/6/9 자동 해금입니다. "
                    f"추천 빌드: {ag['recommended_build_name']} · Lv.100 프레스티지 후 교차 능력 장착 가능."
                ),
                "items": unlock_lines or ["캐릭터 종류를 설정하면 Lv.3/6/9 자동 해금 목록이 표시됩니다."],
            }

        if menu_kind == "xp_unlock":
            snap = self.get_xp_snapshot(pid)
            lines = []
            if snap["current_xp"] is not None and snap["next_xp"] is not None:
                pct_s = f" ({snap['xp_pct']:.1f}%)" if snap["xp_pct"] is not None else ""
                lines.append(f"동기화 경험치: {snap['current_xp']:,} / {snap['next_xp']:,}{pct_s} · 프레스티지 {snap['prestige_level']}")
            elif snap["xp_pct"] is not None:
                lines.append(f"동기화 경험치 진행률: {snap['xp_pct']:.1f}% · 프레스티지 {snap['prestige_level']}")
            for m in snap["milestones"]:
                if m["reached"]:
                    lines.append(f"✔ Lv.{m['level']}: {m['desc']}")
                else:
                    lines.append(f"○ Lv.{m['level']} (+{m['remaining']}Lv): {m['desc']}")
            nm = snap["next_milestone"]
            summary = (
                f"다음 해금 조건: Lv.{nm['level']} ({nm['remaining']}레벨 남음) — {nm['desc']}"
                if nm
                else "Lv.100 최대 레벨 구간 — 프레스티지 조건 달성."
            )
            return {
                "menu_kind": "xp_unlock",
                "allocatable": False,
                "title": f"경험치 · 해금 조건 · {prof.display_tag}",
                "summary": summary,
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
                pk_low = pkey.lower()
                meta = PROFESSION_PAIRS.get(pk_low, {})
                cur_tier = PROFESSION_TIERS[0][1]
                next_tier = None
                for tlvl, tname in PROFESSION_TIERS:
                    if plvl >= tlvl:
                        cur_tier = f"{tname} (Lv.{tlvl}+)"
                    elif next_tier is None:
                        next_tier = (tlvl, tname)
                partners = ", ".join(_PROF_KO_BY_KEY.get(p, p) for p in meta.get("partners", ())) or "자유 선택"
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
                ko_name = _PROF_KO_BY_KEY.get(pk_low, pkey)
                lines.append(
                    f"{slot_label}: {ko_name} Lv.{plvl} [{cur_tier}] · 연계 직업: {partners} · {next_str}{mat_hint}"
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

        # Propagate active-build priority to:
        #   1) Uncompleted direct/transitive prerequisites of pending active-build steps (e.g. '후각' for '블러드하운드')
        #   2) Branches that still need cumulative branch points (`min_branch_points`) to unlock a pending build step
        build_prereq_targets: dict[str, tuple[int, int]] = {}   # req_sid -> (req_rank, earliest_step_order)
        branch_gate_needed: dict[str, tuple[int, int]] = {}     # branch -> (missing_pts, earliest_step_order)
        for sid_b, st_b in build_steps_by_sid.items():
            sk_b = sk_by_id.get(sid_b)
            if not sk_b or sk_b["branch"] not in skills_by_branch:
                continue
            max_rb = int(sk_b["max_rank"])
            tgt_rb = min(max_rb, int(st_b["target_rank"]))
            cur_rb = int(ranks.get(sid_b, 0))
            if cur_rb >= tgt_rb or cur_rb >= max_rb:
                continue
            ord_b = int(st_b["step_order"])
            br_b = sk_b["branch"]
            min_bp_b = int(sk_b["min_branch_points"])
            cur_bp_b = branch_pts.get(br_b, 0)
            if cur_bp_b < min_bp_b:
                gap_b = min_bp_b - cur_bp_b
                prev_gate = branch_gate_needed.get(br_b)
                if prev_gate is None or ord_b < prev_gate[1]:
                    branch_gate_needed[br_b] = (gap_b, ord_b)
            queue_pre = list(prereqs_by_skill.get(sid_b, ()))
            visited_pre: set[str] = set()
            while queue_pre:
                req_sid, req_rk = queue_pre.pop(0)
                if req_sid in visited_pre:
                    continue
                visited_pre.add(req_sid)
                req_sk_row = sk_by_id.get(req_sid)
                if not req_sk_row:
                    continue
                eff_req_rk = min(int(req_sk_row["max_rank"]), max(1, int(req_rk)))
                if int(ranks.get(req_sid, 0)) < eff_req_rk:
                    prev_pr = build_prereq_targets.get(req_sid)
                    if prev_pr is None or ord_b < prev_pr[1] or eff_req_rk > prev_pr[0]:
                        build_prereq_targets[req_sid] = (
                            max(eff_req_rk, prev_pr[0] if prev_pr else 0),
                            min(ord_b, prev_pr[1] if prev_pr else ord_b),
                        )
                    queue_pre.extend(prereqs_by_skill.get(req_sid, ()))

        build_path_sids: set[str] = set()

        for sk in all_mastery:
            br = sk["branch"]
            if br not in skills_by_branch:
                continue
            sid = sk["skill_id"]
            st = build_steps_by_sid.get(sid)
            in_build = st is not None
            prereq_goal = build_prereq_targets.get(sid)
            is_build_prereq = (not in_build) and (prereq_goal is not None)
            step_order = int(st["step_order"]) if st else (prereq_goal[1] if prereq_goal else None)
            max_r = int(sk["max_rank"])
            if st is not None:
                target_r = min(max_r, max(int(st["target_rank"]), prereq_goal[0] if prereq_goal else 0))
            elif prereq_goal is not None:
                target_r = min(max_r, int(prereq_goal[0]))
            else:
                target_r = max_r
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
            is_gate_filler = (not in_build) and (not is_build_prereq) and prereq_met and (br in branch_gate_needed)
            if in_build or is_build_prereq or is_gate_filler:
                build_path_sids.add(sid)

            if completed:
                score = 0.0
                status_label = "완료"
            else:
                if in_build:
                    base = 1000.0 - (step_order or 1) * 45.0
                elif is_build_prereq:
                    base = 910.0 - (step_order or 1) * 30.0
                elif is_gate_filler:
                    gate_ord = branch_gate_needed[br][1]
                    base = 640.0 - gate_ord * 18.0 - int(sk["tier"]) * 12.0
                else:
                    base = 240.0 - int(sk["tier"]) * 22.0
                if prereq_met:
                    base += 160.0
                    if cur_r > 0 and (in_build or is_build_prereq):
                        base += 35.0  # Finish partially invested build/prereq skills; never chase off-build sunk cost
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
            if is_build_prereq and reason:
                reason = f"[필수 선행] {reason}"
            elif is_gate_filler and reason:
                gap_need = branch_gate_needed[br][0]
                reason = f"[상위 티어 해금 +{gap_need}pt 누적] {reason}"
            skills_by_branch[br].append(
                SkillPriorityItem(
                    skill_id=sid, branch=br, name_ko=sk["name_ko"].split("(", 1)[0].strip(),
                    name_en=sk["name_en"], tier=int(sk["tier"]), sub_rank=None,
                    build_step_order=step_order, in_build=in_build, current_rank=cur_r,
                    target_rank=target_r, max_rank=max_r, completed=completed,
                    prereq_met=prereq_met, unmet_reasons=tuple(unmet), priority_score=score,
                    status_label=status_label, reason=reason, verification_status=sk["verification_status"],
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
                    0 if (s.in_build or s.skill_id in build_path_sids) else 1,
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
                        skill_id=it.skill_id, branch=it.branch, name_ko=it.name_ko, name_en=it.name_en,
                        tier=it.tier, sub_rank=sub_idx, build_step_order=it.build_step_order,
                        in_build=it.in_build, current_rank=it.current_rank, target_rank=it.target_rank,
                        max_rank=it.max_rank, completed=False, prereq_met=it.prereq_met,
                        unmet_reasons=it.unmet_reasons, priority_score=it.priority_score,
                        status_label=it.status_label, reason=it.reason, verification_status=it.verification_status,
                    )
                    ranked_items.append(updated)
                    all_candidates.append(updated)
                    sub_idx += 1

            top_skill = next((s for s in ranked_items if not s.completed), None)
            rem_build_pts = sum(
                max(0, s.target_rank - s.current_rank)
                for s in ranked_items
                if s.in_build and not s.completed
            ) + (branch_gate_needed[br][0] if br in branch_gate_needed else 0)
            top_on_path = bool(top_skill and (top_skill.in_build or top_skill.skill_id in build_path_sids))
            sort_key = (
                1 if top_skill is None else 0,
                0 if (top_on_path and top_skill and top_skill.prereq_met) else 1,
                0 if (top_skill and top_skill.prereq_met) else 1,
                -(top_skill.priority_score if top_skill else 0.0),
                -rem_build_pts,
                br,
            )
            provisional_branches.append((
                sort_key,
                BranchPriorityPlan(
                    branch=br, name_ko=meta["name_ko"], name_en=meta["name_en"], rank=None,
                    excluded_combat=False, invested_points=branch_pts.get(br, 0),
                    remaining_build_points=rem_build_pts, top_skill=top_skill,
                    skills=tuple(ranked_items), badge_text="",
                ),
            ))

        provisional_branches.sort(key=lambda pair: pair[0])
        final_branches: list[BranchPriorityPlan] = []
        for idx, (_sk, bp) in enumerate(provisional_branches, start=1):
            sym = circled[idx - 1] if idx <= len(circled) else f"#{idx}"
            if bp.top_skill is None:
                badge = f"{sym} 완료"
            else:
                ts = bp.top_skill
                badge = f"{sym} {idx}순위 · {ts.name_ko} {ts.current_rank}→{ts.target_rank}"
            final_branches.append(BranchPriorityPlan(
                branch=bp.branch, name_ko=bp.name_ko, name_en=bp.name_en, rank=idx,
                excluded_combat=False, invested_points=bp.invested_points,
                remaining_build_points=bp.remaining_build_points, top_skill=bp.top_skill,
                skills=bp.skills, badge_text=badge,
            ))

        # Append combat branches explicitly marked excluded (AGENTS.md Rule #2)
        for meta in MASTERY_BRANCHES:
            br = meta["branch"]
            if br in skills_by_branch:
                continue
            final_branches.append(BranchPriorityPlan(
                branch=br, name_ko=meta["name_ko"], name_en=meta["name_en"], rank=None,
                excluded_combat=True, invested_points=branch_pts.get(br, 0),
                remaining_build_points=0, top_skill=None, skills=(), badge_text="전투 제외",
            ))

        all_candidates.sort(
            key=lambda s: (
                0 if s.prereq_met else 1,
                0 if (s.in_build or s.skill_id in build_path_sids) else 1,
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

        # Exact Mastery Point Budget & Post-Allocation Remainder Calculation (Lv.10~100 = max 91pt)
        earned_by_lvl = max(0, min(100, int(prof.character_level or 1)) - 9)
        invested_total = sum(int(rk) for rk in ranks.values() if int(rk) > 0)
        unaccounted_pts = max(0, earned_by_lvl - invested_total - rem_pts)
        budget_parts = [f"Lv.{prof.character_level} 누적 {earned_by_lvl}pt", f"확인 투자 {invested_total}pt", f"보유 잔여 {rem_pts}pt"]
        if unaccounted_pts > 0:
            budget_parts.append(f"미스캔/전투 {unaccounted_pts}pt")
        budget_summary_note = " · ".join(budget_parts)

        sim_rem = rem_pts
        alloc_steps: list[str] = []
        extra_steps_cnt = 0
        extra_steps_pts = 0
        if sim_rem > 0:
            sim_ranks = {sid: int(rk) for sid, rk in ranks.items()}
            sim_bp = dict(branch_pts)
            sim_cap_branches = set(capstone_branches)
            sim_tot_caps = int(total_capstones)
            non_combat_skills = [
                sk for sk in sk_by_id.values()
                if int(sk.get("allocatable", 0)) and sk["branch"] in skills_by_branch
            ]
            while sim_rem > 0:
                best_choice = None
                best_key = None
                for sk in non_combat_skills:
                    sid = sk["skill_id"]
                    br = sk["branch"]
                    st = build_steps_by_sid.get(sid)
                    in_b = st is not None
                    step_ord = int(st["step_order"]) if st else None
                    max_r = int(sk["max_rank"])
                    tgt_r = min(max_r, int(st["target_rank"])) if st else max_r
                    cur_r = int(sim_ranks.get(sid, 0))
                    if cur_r >= tgt_r or cur_r >= max_r:
                        continue
                    if sk["character_restriction"] and prof.character_key.lower() != sk["character_restriction"].lower():
                        continue
                    if prof.character_level < int(sk["min_level"]):
                        continue
                    if sim_bp.get(br, 0) < int(sk["min_branch_points"]):
                        continue
                    if any(int(sim_ranks.get(rsid, 0)) < rrk for rsid, rrk in prereqs_by_skill.get(sid, ())):
                        continue
                    if sk["is_capstone"] and cur_r == 0:
                        if sim_tot_caps >= 2 or br in sim_cap_branches:
                            continue
                    base = (1000.0 - (step_ord or 1) * 45.0) if in_b else (240.0 - int(sk["tier"]) * 22.0)
                    base += 160.0
                    if cur_r > 0 and in_b:
                        base += 35.0
                    if sk["verification_status"] == "verified":
                        base += 15.0
                    base += _UTILITY_TIEBREAK.get(sid, 0.0)
                    if br in prof_bonus_branches and not in_b:
                        base += 12.0
                    dyn_score = round(base, 2)
                    cand_key = (0 if in_b else 1, -dyn_score, int(sk["tier"]), sid)
                    if best_key is None or cand_key < best_key:
                        best_key = cand_key
                        best_choice = (sk, cur_r, tgt_r)
                if best_choice is None:
                    break
                sk_c, cur_c, tgt_c = best_choice
                sid_c = sk_c["skill_id"]
                br_c = sk_c["branch"]
                spend = min(sim_rem, max(1, tgt_c - cur_c))
                sim_rem -= spend
                sim_ranks[sid_c] = cur_c + spend
                sim_bp[br_c] = sim_bp.get(br_c, 0) + spend
                if sk_c["is_capstone"] and cur_c == 0 and spend > 0 and br_c not in sim_cap_branches:
                    sim_cap_branches.add(br_c)
                    sim_tot_caps += 1
                ko_short = sk_c["name_ko"].split("(", 1)[0].strip()
                if len(alloc_steps) < 3:
                    alloc_steps.append(f"{ko_short} +{spend}pt({cur_c}→{cur_c + spend})")
                else:
                    extra_steps_cnt += 1
                    extra_steps_pts += spend
        post_alloc_rem = max(0, sim_rem)
        if rem_pts > 0 and alloc_steps:
            tail_more = f" 외 {extra_steps_cnt}단계(+{extra_steps_pts}pt)" if extra_steps_cnt > 0 else ""
            spend_plan_note = f"배분 계산({rem_pts}pt): {' · '.join(alloc_steps)}{tail_more} → 투자 후 잔여 {post_alloc_rem}pt"
        elif rem_pts > 0:
            spend_plan_note = f"보유 {rem_pts}pt 중 즉시 투자 가능 스킬 없음 → 잔여 {post_alloc_rem}pt 유지"
        elif unaccounted_pts > 0 and invested_total > 0:
            spend_plan_note = f"레벨 대비 미확인 {unaccounted_pts}pt (우측 잔여 포인트 또는 타 계열 [ 스캔으로 동기화)"
        else:
            spend_plan_note = ""

        pt_label = (
            "다음 포인트 획득 시 추천 (현재 0pt)"
            if rem_pts <= 0
            else f"잔여 숙련 포인트 {rem_pts}pt · 즉시 투자 가능 (배분 후 잔여 {post_alloc_rem}pt)"
        )

        return MasteryPriorityPlan(
            profile_id=prof.profile_id, profile_tag=prof.display_tag, character_level=prof.character_level,
            build_id=build_id, build_name=build_name, color_hex=color_hex, remaining_points=rem_pts,
            professions=tuple(prof_rows), profession_synergy_note=profession_synergy_note,
            off_build_points=off_build_pts, off_build_note=off_build_note, branches=tuple(final_branches),
            next_overall=next_overall, point_status_label=pt_label, earned_points_by_level=earned_by_lvl,
            invested_points_total=invested_total, unaccounted_points=unaccounted_pts,
            post_allocation_remaining=post_alloc_rem, spend_plan_note=spend_plan_note,
            budget_summary_note=budget_summary_note,
        )


_UTILITY_TIEBREAK: dict[str, float] = {
    "mastery_cunning_discerning": 10.0, "mastery_phys_iron_spine": 9.0, "mastery_cunning_alternate_escape": 8.0,
    "mastery_phys_endurance": 6.0, "mastery_cunning_softly_softly": 5.0, "mastery_cunning_lockpick": 4.8,
    "mastery_cunning_skilled_gatherer": 4.6, "mastery_cunning_sense_of_smell": 4.5, "mastery_phys_oxygenation": 4.3,
    "mastery_phys_catching_breath": 4.0, "mastery_surv_careful_application": 3.8, "mastery_cunning_master_gatherer": 3.7,
    "mastery_phys_steel_spine": 3.5, "mastery_surv_anastasis": 3.4, "mastery_surv_clever_hands": 3.3,
    "mastery_cunning_goldfingers": 3.2, "mastery_cunning_fox_foot": 3.1, "mastery_surv_detect_trap": 3.0,
    "mastery_phys_pumping_blood": 2.9, "mastery_phys_steady_landing": 2.7, "mastery_surv_break_mechanism": 2.4,
    "mastery_cunning_hidden_sherpa": 2.2, "mastery_cunning_arms_dealer": 2.1, "mastery_surv_second_chance": 2.0,
    "mastery_phys_tank": 1.9,
}

# Exact official Korean patch labels for all 9 professions (3 Gathering + 6 Crafting).
_PROF_KO_BY_KEY: dict[str, str] = {
    "scavenger": "수집가", "naturalist": "박물학자", "conservator": "보존가",
    "outfitter": "복식 제작자", "physician": "의사", "cook": "요리사",
    "artificer": "장인", "metallurgist": "야금술사", "gunsmith": "총기 장인",
}


def mastery_plan_to_dict(plan: MasteryPriorityPlan) -> dict:
    """Serialize MasteryPriorityPlan into JSON-ready dict shared by API & Web UI."""
    def _sk(s: SkillPriorityItem) -> dict:
        return {
            "skill_id": s.skill_id, "branch": s.branch, "name_ko": s.name_ko, "name_en": s.name_en,
            "tier": s.tier, "sub_rank": s.sub_rank, "build_step_order": s.build_step_order,
            "in_build": s.in_build, "current_rank": s.current_rank, "target_rank": s.target_rank,
            "max_rank": s.max_rank, "completed": s.completed, "prereq_met": s.prereq_met,
            "unmet_reasons": list(s.unmet_reasons), "priority_score": s.priority_score,
            "status_label": s.status_label, "reason": s.reason, "verification_status": s.verification_status,
        }

    return {
        "profile_id": plan.profile_id, "profile_tag": plan.profile_tag, "character_level": plan.character_level,
        "build_id": plan.build_id, "build_name": plan.build_name, "color_hex": plan.color_hex,
        "remaining_points": plan.remaining_points, "point_status_label": plan.point_status_label,
        "earned_points_by_level": plan.earned_points_by_level, "invested_points_total": plan.invested_points_total,
        "unaccounted_points": plan.unaccounted_points, "post_allocation_remaining": plan.post_allocation_remaining,
        "spend_plan_note": plan.spend_plan_note, "budget_summary_note": plan.budget_summary_note,
        "professions": [{"key": k, "name_ko": _PROF_KO_BY_KEY.get(k, k), "level": lvl} for k, lvl in plan.professions],
        "profession_synergy_note": plan.profession_synergy_note,
        "off_build_points": plan.off_build_points, "off_build_note": plan.off_build_note,
        "next_overall": _sk(plan.next_overall) if plan.next_overall else None,
        "branches": [
            {
                "branch": b.branch, "name_ko": b.name_ko, "name_en": b.name_en, "rank": b.rank,
                "excluded_combat": b.excluded_combat, "invested_points": b.invested_points,
                "remaining_build_points": b.remaining_build_points, "badge_text": b.badge_text,
                "top_skill": _sk(b.top_skill) if b.top_skill else None, "skills": [_sk(s) for s in b.skills],
            }
            for b in plan.branches
        ],
    }


# Re-export HUNGER 4-tab character growth & Mastery OCR scanner (extracted in v2.2.0)
from games.hunger.growth_ocr import (  # noqa: E402, F401
    _LEVEL_PATTERNS, _LIVING_SCAN_ALIASES, _MASTERY_CONTEXT_TOKENS, _PRESTIGE_RE, _PROF_SCAN_ALIASES,
    _PROF_SCAN_ORDER, _RANK_RATIO_RE, _SKILL_SCAN_ALIASES, _XP_PCT_RE, _XP_RATIO_RE, _compact_norm,
    _extract_nearby_int, _ocr_bgr_boxes, _ocr_crop_simple, _read_mastery_points_from_right_panel,
    analyze_mastery_screen, analyze_mastery_screen_bgr, capture_active_window_mastery_node,
    match_mastery_node_bgr, match_mastery_node_path, scan_growth_screen_bgr,
)
