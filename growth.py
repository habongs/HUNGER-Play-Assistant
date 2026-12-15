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
