"""Single shared item recommendation engine (v0.7.0).

Consumed identically by store.py, planner.py, loot_hint.py, valuation.py,
diag_ui.py, and farming_map.py.

Core priority order:
  0. Lock / Protect = do-not-dispose rule (still displays quest deficit simultaneously!)
  1. Green Q!  (essential)   : active character's in-progress/pinned quest with confirmed deficit > 0
  2. Red   Q?  (quest)       : active quest needing qty/stock/link/conflict verification
  3. Slate     (quest_ready) : active quest requirement met (stop extra-loot highlight; protect needed qty only)
  4. Green     (essential)   : personal target > owned (when confirmed)
  5. Blue      (valuable)    : catalog unit price >= high_price threshold
  6. Gray      (neutral)     : general item (notes unaccepted reference candidates without activating Q!)

Personal target = 0 NEVER erases an active in-progress quest's requirement.
Price is always secondary metadata whenever a quest overlaps.
Account shared stash (profile_id=0) is summed ONLY when shared_usable=1, and owned stock
is allocated ONCE across multiple consumable quests demanding the same item.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
import re

from core.decision_rules import cadence_to_cycle_with_spec, parse_quest_tag_with_spec
from core.game_spec import GameSpec, get_active_game_spec
from core.profession_cosmetics import build_cosmetic_item_index, build_profession_item_index
from economy import canonical_profession_key
from quest_chain_seed import infer_passed_prerequisites_db

_ACTIVE_SPEC = get_active_game_spec()

DEFAULT_PRICE = _ACTIVE_SPEC.recommendation.default_high_price  # Catalog unit price threshold.

ACTIVE_QUEST_STATUSES = frozenset({"in_progress", "pinned", "satisfied", "ready_to_turn_in"})
ALL_QUEST_STATUSES = frozenset({
    "in_progress",
    "pinned",
    "satisfied",
    "ready_to_turn_in",
    "completed",
    "excluded",
    "unknown",
    "reference_candidate",
})

STATUS_LABELS_KO = dict(_ACTIVE_SPEC.recommendation.status_labels) or {
    "in_progress": "진행 중",
    "pinned": "추적기 고정",
    "satisfied": "목표 충족",
    "ready_to_turn_in": "제출 대기",
    "completed": "완료",
    "excluded": "제외",
    "unknown": "미확인",
    "reference_candidate": "참고 후보",
}

LEGEND = dict(_ACTIVE_SPEC.recommendation.legend) or {
    "essential": "Q! 필수·보호",
    "quest": "Q? 확인 필요",
    "valuable": "고가",
    "neutral": "일반·확보",
}

FUTURE_COLOR = "#FBBF24"      # 주황·금색 (미래 퀘스트 예정 — 진행 중 Q!와 시각 구분)
COSMETIC_COLOR = "#C084FC"    # 라벤더 (외형/스킨 제작 재료 · 미등록 외형 도안)
PROFESSION_COLOR = "#2DD4BF"  # 틸 (내 직업 활용 재료 · 내 직업 제작법)

COLORS = dict(_ACTIVE_SPEC.recommendation.colors) or {
    "essential": "#53F291",   # 초록 (Q! 필수 획득 / 보호 / 개인 목표 부족)
    "quest": "#FF6068",       # 빨강 (Q? 수량·재고·연결·충돌 확인 필요)
    "quest_ready": "#94A3B8", # 슬레이트 (확보·제출 대기 — 추가 획득 강조 종료)
    "valuable": "#53B4FF",    # 파랑 (고가 아이템)
    "neutral": "#C0C9D1",     # 회색 (일반)
}


def parse_quest_tag(tag: str, *, spec: GameSpec | None = None) -> tuple[str, str, str, str, int | None] | None:
    """Parse catalog quest tag into (quest_id, cadence, giver, title, required_qty)."""
    active = spec or get_active_game_spec()
    return parse_quest_tag_with_spec(tag, active.quest_tags)


def cadence_to_cycle(cadence: str, *, spec: GameSpec | None = None) -> str:
    active = spec or get_active_game_spec()
    return cadence_to_cycle_with_spec(cadence, active.quest_tags)


@dataclass(frozen=True)
class ActiveObjectiveNeed:
    quest_id: str
    quest_label: str
    objective_id: str
    giver: str
    item_id: str
    condition_type: str       # 'collect' | 'submit' | 'hold' | 'interact'
    required_qty: int | None
    submitted_qty: int
    game_progress_qty: int | None
    consumable: bool
    quest_status: str
    objective_status: str
    conflict_flag: bool
    conflict_detail: str


@dataclass(frozen=True)
class FutureQuestNeed:
    """Unaccepted upcoming main quest ('reference_candidate') requirement for forward planning."""

    quest_id: str
    quest_label: str
    cadence: str
    giver: str
    required_qty: int | None


@dataclass(frozen=True)
class ItemDecision:
    profile_id: int
    profile_tag: str
    item_id: str
    name_ko: str
    name_en: str
    kind: str                  # 'essential' | 'quest' | 'quest_ready' | 'valuable' | 'neutral'
    color: str
    badge: str                 # e.g. 'Q! 필수 획득', 'Q? 확인 필요', '확보·제출 대기', '개인 보호', '고가 · 획득 추천', '일반'
    advice_label: str          # concise label for Store.advice()
    advice_detail: str
    card_title: str
    card_detail: str
    quest_names: tuple[str, ...]
    quest_reason: str
    reference_candidates: tuple[str, ...]
    required_total: int | None
    consumable_required: int
    hold_required: int
    submitted_total: int
    stash_qty: int | None
    bag_qty: int | None
    shared_qty: int | None
    shared_usable: bool
    extracted_qty: int | None
    total_known_qty: int | None
    additional_needed: int | None
    extracted_deficit: int | None
    personal_target: int | None
    protected_qty: int
    locked: bool
    recipe_known: bool
    has_active_quest: bool
    quest_uncertain: bool
    stock_uncertain: bool
    do_not_dispose: bool
    allow_sell_or_discard: bool
    unextracted_bag_note: str
    price: int | None
    stack: int
    category: str
    future_quests: tuple[FutureQuestNeed, ...] = ()
    future_required_total: int | None = None
    future_known_qty_sum: int = 0
    future_qty_uncertain: bool = False
    future_additional_needed: int | None = None
    combined_quest_required: int | None = None
    best_trader: str = ""
    best_trader_price: int | None = None
    effective_unit_price: int | None = None
    value_per_slot: int | None = None
    profession_material: bool = False
    profession_note: str = ""
    profession_next_tier: bool = False
    cosmetic_needed: bool = False
    cosmetic_note: str = ""
    cosmetic_schemas: tuple[str, ...] = ()
    cosmetic_required_qty: int | None = None


class ProfileRecommendationCache:
    """Batch-loaded per-profile cache invalidated only on writes or profile switches.

    Eliminates per-hover / per-slot quest table scans and N+1 SQL queries.
    """

    def __init__(self, store):
        self.store = store
        self._built_for: tuple[int, int] | None = None  # (profile_id, cache_version)
        self.profile_id: int = 1
        self.profile_tag: str = ""
        self.is_legacy: bool = False
        self.items: dict[str, dict] = {}
        self.quest_status: dict[str, str] = {}
        self.quest_display: dict[str, str] = {}
        self.active_objectives_by_item: dict[str, list[ActiveObjectiveNeed]] = defaultdict(list)
        self.reference_quests_by_item: dict[str, list[str]] = defaultdict(list)
        self.future_objectives_by_item: dict[str, list[FutureQuestNeed]] = defaultdict(list)
        self.completed_quests_by_item: dict[str, list[str]] = defaultdict(list)
        self.unparsed_quest_items: set[str] = set()
        self.stock: dict[str, dict[str, int]] = defaultdict(dict)  # item_id -> {'stash': n, 'bag': n}
        self.shared_stash: dict[str, tuple[int, bool]] = {}        # item_id -> (qty, usable)
        self.prefs: dict[str, dict] = {}
        self.unresolved_en: set[str] = set()
        self.best_quotes: dict[str, tuple[str, int]] = {}
        self.active_professions: set[str] = set()
        self.active_profession_levels: dict[str, int] = {}
        self.recipe_professions: dict[str, str] = {}
        self.profession_index: dict[str, dict] = {}
        self.cosmetic_index: dict[str, dict] = {}
        self.protect_prof_mats: bool = False

    def invalidate(self) -> None:
        self._built_for = None

    def ensure_loaded(self) -> None:
        pid = self.store.active_profile_id
        ver = self.store._cache_version
        chg = self.store.db.total_changes
        if self._built_for == (pid, ver, chg):
            return
        self._load(pid, ver, chg)

    def _build_quest_display_map(self) -> dict[str, str]:
        """Resolve patch-localized Korean display titles without scanning every hover."""
        display: dict[str, str] = {}
        try:
            titles = json.loads(self.store.get("quest_titles", "{}") or "{}")
            manual = json.loads(self.store.get("quest_title_links", "{}") or "{}")
        except (ValueError, TypeError):
            return display
        if not titles:
            return display
        from quest_names import _KB, _compact, _title

        names_idx: dict[str, set[str]] = defaultdict(set)
        for token, t in titles.items():
            for label in (t.get("ko", ""), t.get("en", ""), *t.get("aliases", ())):
                if label:
                    names_idx[_compact(label)].add(token)
        # Apply manual links first
        for qkey, token in manual.items():
            if token in titles:
                display[qkey] = titles[token]["ko"]
        # Apply unique KB / exact title matches
        for qkey, (_en_item, en_title) in _KB.items():
            if qkey not in display:
                opts = names_idx.get(_compact(en_title), set())
                if len(opts) == 1:
                    display[qkey] = titles[next(iter(opts))]["ko"]
        return display

    def _load(self, pid: int, ver: int, chg: int) -> None:
        db = self.store.db
        prof = self.store.profiles.active()
        self.profile_id = prof.profile_id
        self.profile_tag = prof.display_tag
        self.is_legacy = prof.is_legacy

        # 1. Batch-load active items (1 query)
        self.items = {}
        self.unparsed_quest_items = set()
        catalog_reqs: dict[str, list[tuple[str, str, str, int | None]]] = defaultdict(list)
        all_catalog_quests: dict[str, str] = {}  # quest_id -> cadence

        for row in db.execute(
            "SELECT id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active FROM items WHERE active=1"
        ).fetchall():
            iid = row["id"]
            quests_raw = json.loads(row["quests"] or "[]")
            self.items[iid] = {
                "id": iid,
                "en": row["en"],
                "ko": row["ko"],
                "base_ko": row["base_ko"],
                "category": row["category"] or "",
                "rarity": row["rarity"] or "",
                "price": row["price"],
                "stack": int(row["stack"] or 1),
                "tier": row["tier"] or "",
                "quests": quests_raw,
                "active": int(row["active"]),
            }
            seen_per_item: dict[str, tuple[str, str, int | None]] = {}
            for tag in quests_raw:
                parsed = parse_quest_tag(tag)
                if parsed is None:
                    self.unparsed_quest_items.add(iid)
                    continue
                qid, cadence, giver, _title_s, qty = parsed
                all_catalog_quests[qid] = cadence
                prev = seen_per_item.get(qid)
                if prev is None:
                    seen_per_item[qid] = (cadence, giver, qty)
                else:
                    merged_qty = (
                        max(prev[2], qty)
                        if prev[2] is not None and qty is not None
                        else None
                    )
                    seen_per_item[qid] = (cadence, giver or prev[1], merged_qty)
            for qid, (cadence, giver, qty) in seen_per_item.items():
                catalog_reqs[iid].append((qid, cadence, giver, qty))

        # 2. Batch-load profile quest progress (1 indexed query on IDX_HA_UserQuest_ProfileStatus)
        self.quest_status = {}
        self.quest_manual: set[str] = set()
        for r in db.execute(
            "SELECT quest_id, status, manual_confirmed FROM HA_UserQuestProgress WHERE profile_id=?", (pid,)
        ).fetchall():
            self.quest_status[r["quest_id"]] = r["status"]
            if r["manual_confirmed"]:
                self.quest_manual.add(r["quest_id"])
        # Strict prerequisite quests already superseded by an active/completed downstream quest
        self.passed_prereqs: set[str] = infer_passed_prerequisites_db(db, pid)

        # 3. Batch-load active objective needs from DB (1 indexed query via HA_V_ActiveObjectiveNeeds)
        self.quest_display = self._build_quest_display_map()
        self.active_objectives_by_item = defaultdict(list)
        seen_obj_keys: set[tuple[str, str]] = set()

        for r in db.execute(
            """SELECT quest_id, quest_status, objective_id, giver, item_id, condition_type,
                      required_qty, submitted_qty, game_progress_qty, consumable,
                      objective_status, conflict_flag, conflict_detail
               FROM HA_V_ActiveObjectiveNeeds
               WHERE profile_id=?""",
            (pid,),
        ).fetchall():
            iid = r["item_id"]
            if not iid:
                continue
            qid = r["quest_id"]
            if qid in self.passed_prereqs and qid not in self.quest_manual:
                seen_obj_keys.add((qid, iid))
                continue
            obj_st = r["objective_status"] or r["quest_status"]
            if obj_st in ("completed", "excluded"):
                seen_obj_keys.add((qid, iid))
                continue
            qlabel = self.quest_display.get(qid) or qid.split("] ", 1)[-1].rsplit(" · ", 1)[-1]
            self.active_objectives_by_item[iid].append(
                ActiveObjectiveNeed(
                    quest_id=qid,
                    quest_label=qlabel,
                    objective_id=r["objective_id"],
                    giver=r["giver"] or "",
                    item_id=iid,
                    condition_type=r["condition_type"] or "collect",
                    required_qty=r["required_qty"],
                    submitted_qty=int(r["submitted_qty"] or 0),
                    game_progress_qty=r["game_progress_qty"],
                    consumable=bool(r["consumable"]),
                    quest_status=r["quest_status"],
                    objective_status=obj_st,
                    conflict_flag=bool(r["conflict_flag"]),
                    conflict_detail=r["conflict_detail"] or "",
                )
            )
            seen_obj_keys.add((qid, iid))

        # Merge active catalog quests whose HA_QuestObjective rows weren't pre-synced
        # (e.g. direct raw INSERT INTO items in tests) and classify reference candidates.
        self.reference_quests_by_item = defaultdict(list)
        self.future_objectives_by_item = defaultdict(list)
        self.completed_quests_by_item = defaultdict(list)
        for iid, entries in catalog_reqs.items():
            for qid, cadence, giver, qty in entries:
                st = self.quest_status.get(
                    qid, "reference_candidate" if cadence == "메인" else "excluded"
                )
                qlabel = self.quest_display.get(qid) or qid.split("] ", 1)[-1].rsplit(" · ", 1)[-1]
                if qid in self.passed_prereqs and qid not in self.quest_manual and st != "completed":
                    self.completed_quests_by_item[iid].append(f"{qlabel} (선행 완료 추정)")
                    continue
                if st in ACTIVE_QUEST_STATUSES:
                    if (qid, iid) not in seen_obj_keys:
                        self.active_objectives_by_item[iid].append(
                            ActiveObjectiveNeed(
                                quest_id=qid,
                                quest_label=qlabel,
                                objective_id=f"cat:{qid}:{iid}",
                                giver=giver,
                                item_id=iid,
                                condition_type="collect",
                                required_qty=qty,
                                submitted_qty=0,
                                game_progress_qty=None,
                                consumable=True,
                                quest_status=st,
                                objective_status=st,
                                conflict_flag=False,
                                conflict_detail="",
                            )
                        )
                        seen_obj_keys.add((qid, iid))
                elif st == "reference_candidate":
                    if qid in self.passed_prereqs:
                        self.completed_quests_by_item[iid].append(f"{qlabel} (선행 완료 추정)")
                        continue
                    self.reference_quests_by_item[iid].append(qlabel)
                    self.future_objectives_by_item[iid].append(
                        FutureQuestNeed(
                            quest_id=qid,
                            quest_label=qlabel,
                            cadence=cadence,
                            giver=giver,
                            required_qty=qty,
                        )
                    )
                elif st == "completed":
                    self.completed_quests_by_item[iid].append(qlabel)

        # 4. Batch-load profile stock + account shared stash (1 indexed query on IDX_HA_Stash_ProfileItemLoc)
        self.stock = defaultdict(dict)
        self.shared_stash = {}
        for r in db.execute(
            """SELECT profile_id, item_id, location, owned_qty, shared_usable
               FROM HA_StashInventory
               WHERE profile_id IN (?, 0)""",
            (pid,),
        ).fetchall():
            rpid = int(r["profile_id"])
            iid = r["item_id"]
            loc = r["location"]
            qty = int(r["owned_qty"])
            if rpid == 0 and loc == "shared_stash":
                self.shared_stash[iid] = (qty, bool(r["shared_usable"]))
            elif rpid == pid and loc in ("stash", "bag"):
                self.stock[iid][loc] = qty

        # Legacy fallback ONLY for legacy profile if a caller inserted directly into legacy `stock`
        if self.is_legacy:
            for r in db.execute("SELECT id, place, qty FROM stock").fetchall():
                iid, loc, qty = r["id"], r["place"], int(r["qty"])
                if loc in ("stash", "bag") and loc not in self.stock[iid]:
                    self.stock[iid][loc] = qty

        # 5. Batch-load profile preferences (1 query)
        self.prefs = {}
        for r in db.execute(
            """SELECT item_id, custom_target_qty, locked, recipe_known, manual_rule
               FROM HA_ProfilePreference WHERE profile_id=?""",
            (pid,),
        ).fetchall():
            self.prefs[r["item_id"]] = {
                "target": r["custom_target_qty"],
                "locked": bool(r["locked"]),
                "recipe_known": bool(r["recipe_known"]),
                "manual_rule": r["manual_rule"] or "AUTO",
            }
        if self.is_legacy:
            for r in db.execute("SELECT id, target, locked, recipe_known FROM preferences").fetchall():
                if r["id"] not in self.prefs:
                    self.prefs[r["id"]] = {
                        "target": r["target"],
                        "locked": bool(r["locked"]),
                        "recipe_known": bool(r["recipe_known"]),
                        "manual_rule": "ALWAYS_KEEP" if r["locked"] else "AUTO",
                    }

        try:
            self.unresolved_en = set(json.loads(self.store.get("loc_unresolved", "[]") or "[]"))
        except (ValueError, TypeError):
            self.unresolved_en = set()

        # 6. Batch-load trader buy quotes (HA_quotes) & active character's professions/recipes (v1.0.0)
        #    Prefer fresh observations (last 7 days) over stale historical outliers before sorting by price.
        self.best_quotes = {}
        try:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_quotes'").fetchone():
                for r in db.execute(
                    """SELECT item_id, trader, price
                       FROM HA_quotes
                       ORDER BY (CASE WHEN seen >= datetime('now', '-7 days') THEN 1 ELSE 0 END) DESC,
                                price DESC, seen DESC, trader"""
                ).fetchall():
                    iid = str(r["item_id"])
                    if iid not in self.best_quotes:
                        self.best_quotes[iid] = (str(r["trader"]), int(r["price"]))
        except Exception:
            self.best_quotes = {}

        self.active_professions = set()
        self.active_profession_levels = {}
        try:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_professions'").fetchone():
                for r in db.execute(
                    "SELECT name, level FROM HA_professions WHERE profile_id=?", (pid,)
                ).fetchall():
                    key = canonical_profession_key(str(r["name"] or "")).strip().lower()
                    if key:
                        self.active_professions.add(key)
                        self.active_profession_levels[key] = max(
                            self.active_profession_levels.get(key, 1), max(1, int(r["level"] or 1))
                        )
        except Exception:
            pass
        for pk, plv in (
            (prof.primary_profession, prof.primary_prof_level),
            (prof.secondary_profession, prof.secondary_prof_level),
        ):
            if pk and pk.strip():
                key = canonical_profession_key(pk).strip().lower()
                if key:
                    self.active_professions.add(key)
                    self.active_profession_levels[key] = max(
                        self.active_profession_levels.get(key, 1), max(1, int(plv or 1))
                    )

        self.recipe_professions = {}
        try:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_recipe_jobs'").fetchone():
                for r in db.execute(
                    "SELECT item_id, profession FROM HA_recipe_jobs WHERE profile_id=?", (pid,)
                ).fetchall():
                    self.recipe_professions[str(r["item_id"])] = canonical_profession_key(
                        str(r["profession"] or "")
                    ).strip().lower()
        except Exception:
            self.recipe_professions = {}

        try:
            self.profession_index = build_profession_item_index(
                db, self.active_profession_levels, self.items, self.recipe_professions, self.prefs
            )
        except Exception:
            self.profession_index = {}
        try:
            self.cosmetic_index = build_cosmetic_item_index(
                db,
                prof.character_key,
                self.items,
                self.prefs,
                character_level=int(getattr(prof, "character_level", 1) or 1),
            )
        except Exception:
            self.cosmetic_index = {}

        try:
            self.safe_pocket = (
                dict(self.store.safe_pocket_map(pid)) if hasattr(self.store, "safe_pocket_map") else {}
            )
        except Exception:
            self.safe_pocket = {}

        raw_prot = str(self.store.get("overlay.protect_prof_mats.v1", "0") or "0").strip().lower()
        self.protect_prof_mats = raw_prot in ("1", "true", "yes", "on")

        self._built_for = (pid, ver, chg)


def _reconcile_renamed_quests(
    db,
    new_by_qid: dict[str, dict[str, tuple[str, str, int | None, str, str]]],
    new_cycle_by_qid: dict[str, str],
) -> int:
    """Safely carry quest/objective progress across unambiguous 1-to-1 Korean catalog tag renames.

    Never auto-merges ambiguous candidates; unmapped or ambiguous quests remain untouched.
    """
    existing_rows = db.execute(
        """SELECT quest_id, item_id, repeat_cycle
           FROM HA_QuestObjective
           WHERE objective_id LIKE 'cat:%' AND item_id IS NOT NULL"""
    ).fetchall()
    if not existing_rows:
        return 0

    old_items_by_qid: dict[str, set[str]] = defaultdict(set)
    old_cycle_by_qid: dict[str, str] = {}
    for r in existing_rows:
        qid = str(r["quest_id"])
        old_items_by_qid[qid].add(str(r["item_id"]))
        old_cycle_by_qid[qid] = str(r["repeat_cycle"] or "unknown")

    new_qids = set(new_by_qid.keys())
    old_qids = set(old_items_by_qid.keys())
    orphaned_old = old_qids - new_qids
    added_new = new_qids - old_qids
    if not orphaned_old or not added_new:
        return 0

    old_by_sig: dict[tuple[str, frozenset[str]], list[str]] = defaultdict(list)
    for qid in sorted(orphaned_old):
        sig = (old_cycle_by_qid.get(qid, "unknown"), frozenset(old_items_by_qid[qid]))
        old_by_sig[sig].append(qid)

    new_by_sig: dict[tuple[str, frozenset[str]], list[str]] = defaultdict(list)
    for qid in sorted(added_new):
        sig = (new_cycle_by_qid.get(qid, "unknown"), frozenset(new_by_qid[qid].keys()))
        new_by_sig[sig].append(qid)

    has_legacy_qs = bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='quest_state'").fetchone()
    )
    has_settings = bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'").fetchone()
    )
    links: dict[str, str] = {}
    links_changed = False
    if has_settings:
        raw_links = db.execute("SELECT v FROM settings WHERE k='quest_title_links'").fetchone()
        if raw_links and raw_links[0]:
            try:
                links = json.loads(raw_links[0])
            except (ValueError, TypeError):
                links = {}

    renamed = 0
    for sig, old_list in old_by_sig.items():
        new_list = new_by_sig.get(sig)
        if not new_list or len(old_list) != 1 or len(new_list) != 1:
            continue
        old_qid = old_list[0]
        new_qid = new_list[0]
        # 1. Carry HA_UserQuestProgress rows without colliding with any pre-existing row for new_qid
        for row in db.execute(
            "SELECT profile_id FROM HA_UserQuestProgress WHERE quest_id=?", (old_qid,)
        ).fetchall():
            pid = int(row["profile_id"])
            conflict = db.execute(
                "SELECT 1 FROM HA_UserQuestProgress WHERE profile_id=? AND quest_id=?",
                (pid, new_qid),
            ).fetchone()
            if conflict is None:
                db.execute(
                    """UPDATE HA_UserQuestProgress
                       SET quest_id=?, updated_at=CURRENT_TIMESTAMP
                       WHERE profile_id=? AND quest_id=?""",
                    (new_qid, pid, old_qid),
                )
        # 2. Carry HA_UserObjectiveProgress rows (preserving submitted_qty, manual_confirmed, conflicts)
        old_prefix = f"cat:{old_qid}:"
        for row in db.execute(
            "SELECT profile_id, objective_id FROM HA_UserObjectiveProgress WHERE quest_id=?",
            (old_qid,),
        ).fetchall():
            pid = int(row["profile_id"])
            old_oid = str(row["objective_id"])
            if old_oid.startswith(old_prefix):
                iid = old_oid[len(old_prefix) :]
                new_oid = f"cat:{new_qid}:{iid}"
            else:
                new_oid = old_oid
            conflict = db.execute(
                "SELECT 1 FROM HA_UserObjectiveProgress WHERE profile_id=? AND objective_id=?",
                (pid, new_oid),
            ).fetchone()
            if conflict is None:
                db.execute(
                    """UPDATE HA_UserObjectiveProgress
                       SET quest_id=?, objective_id=?, updated_at=CURRENT_TIMESTAMP
                       WHERE profile_id=? AND objective_id=?""",
                    (new_qid, new_oid, pid, old_oid),
                )
        # 3. Carry legacy quest_state mirror row if present
        if has_legacy_qs:
            has_old = db.execute("SELECT 1 FROM quest_state WHERE qkey=?", (old_qid,)).fetchone()
            has_new = db.execute("SELECT 1 FROM quest_state WHERE qkey=?", (new_qid,)).fetchone()
            if has_old and not has_new:
                db.execute("UPDATE quest_state SET qkey=? WHERE qkey=?", (new_qid, old_qid))
        # 4. Carry manual patch title link if present
        if old_qid in links and new_qid not in links:
            links[new_qid] = links.pop(old_qid)
            links_changed = True
        # 5. Remove stale catalog objective rows for the renamed old_qid (new ones will be upserted)
        db.execute(
            "DELETE FROM HA_QuestObjective WHERE quest_id=? AND objective_id LIKE 'cat:%'",
            (old_qid,),
        )
        renamed += 1

    if links_changed and has_settings:
        db.execute(
            "INSERT OR REPLACE INTO settings(k, v) VALUES('quest_title_links', ?)",
            (json.dumps(links, ensure_ascii=False),),
        )
    return renamed


def sync_catalog_objectives_db(db) -> int:
    """Upsert catalog quest tags from active items into HA_QuestObjective without touching personal progress."""
    has_items = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='items'"
    ).fetchone()
    has_obj = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_QuestObjective'"
    ).fetchone()
    if not has_items or not has_obj:
        return 0

    rows = db.execute("SELECT id, ko, en, quests FROM items WHERE active=1").fetchall()
    new_by_qid: dict[str, dict[str, tuple[str, str, int | None, str, str]]] = defaultdict(dict)
    new_cycle_by_qid: dict[str, str] = {}
    for row in rows:
        iid = row["id"]
        seen: dict[str, tuple[str, str, int | None]] = {}
        for tag in json.loads(row["quests"] or "[]"):
            parsed = parse_quest_tag(tag)
            if parsed is None:
                continue
            qid, cadence, giver, _title_s, qty = parsed
            prev = seen.get(qid)
            if prev is None:
                seen[qid] = (cadence, giver, qty)
            else:
                merged = max(prev[2], qty) if prev[2] is not None and qty is not None else None
                seen[qid] = (cadence, giver or prev[1], merged)
        for qid, (cadence, giver, qty) in seen.items():
            new_by_qid[qid][iid] = (cadence, giver, qty, row["ko"], row["en"])
            new_cycle_by_qid[qid] = cadence_to_cycle(cadence)

    _reconcile_renamed_quests(db, new_by_qid, new_cycle_by_qid)

    upserted = 0
    for qid, item_map in new_by_qid.items():
        for iid, (cadence, giver, qty, ko, en) in item_map.items():
            oid = f"cat:{qid}:{iid}"
            desc_ko = f"{ko} {qty}개" if qty is not None else f"{ko} (수량 미확인)"
            desc_en = f"{en} x{qty}" if qty is not None else f"{en} (qty unknown)"
            db.execute(
                """INSERT INTO HA_QuestObjective(
                    objective_id, quest_id, giver, item_id, condition_type, required_qty,
                    consumable, description_ko, description_en, repeat_cycle, step_order, is_unmapped
                ) VALUES(?, ?, ?, ?, 'collect', ?, 1, ?, ?, ?, 1, 0)
                ON CONFLICT(objective_id) DO UPDATE SET
                    giver=excluded.giver,
                    required_qty=excluded.required_qty,
                    description_ko=excluded.description_ko,
                    description_en=excluded.description_en,
                    repeat_cycle=excluded.repeat_cycle,
                    updated_at=CURRENT_TIMESTAMP""",
                (oid, qid, giver, iid, qty, desc_ko, desc_en, cadence_to_cycle(cadence)),
            )
            upserted += 1
    return upserted


def sync_catalog_objectives(store) -> int:
    """Upsert catalog quest tags from active items into HA_QuestObjective (without touching progress)."""
    return sync_catalog_objectives_db(store.db)


def _short_name(text: str, limit: int = 16) -> str:
    clean = " ".join((text or "").split())
    return clean if len(clean) <= limit else clean[: limit - 1] + "…"


def evaluate_item(
    store,
    item_id: str,
    high_price: int = DEFAULT_PRICE,
    *,
    bag_override: int | None = None,
    safe_pocket_override: int | None = None,
) -> ItemDecision:
    """Single source of truth for item recommendation across all windows and overlays."""
    if type(high_price) is not int or high_price < 1:
        raise ValueError("고가 기준은 1동 이상의 정수로 입력하세요.")

    cache: ProfileRecommendationCache = store._rec_cache
    cache.ensure_loaded()
    item = cache.items.get(item_id)
    if item is None:
        raise ValueError("활성 아이템을 찾을 수 없습니다.")

    # Stock counts (None = unknown; NEVER coerce None -> 0!)
    loc_map = cache.stock.get(item_id, {})
    stash_qty: int | None = loc_map.get("stash")
    bag_qty: int | None = int(bag_override) if bag_override is not None else loc_map.get("bag")
    raw_safe_qty = (
        int(safe_pocket_override)
        if safe_pocket_override is not None
        else getattr(cache, "safe_pocket", {}).get(item_id)
    )
    safe_qty = max(0, int(raw_safe_qty or 0))
    shared_entry = cache.shared_stash.get(item_id)
    shared_qty: int | None = shared_entry[0] if shared_entry is not None else None
    shared_usable: bool = shared_entry[1] if shared_entry is not None else False
    usable_shared = shared_qty if (shared_usable and shared_qty is not None) else 0

    extracted_qty: int | None = None if stash_qty is None else (stash_qty + usable_shared)
    total_known_qty: int | None = (
        None if (stash_qty is None or bag_qty is None) else (extracted_qty + bag_qty + safe_qty)
    )
    stock_uncertain = stash_qty is None or bag_qty is None

    # Profile preferences
    pref = cache.prefs.get(item_id)
    personal_target: int | None = pref["target"] if pref else None
    locked: bool = bool(pref["locked"]) if pref else False
    recipe_known: bool = bool(pref["recipe_known"]) if pref else False

    # Active quest objectives for this character ONLY
    objectives = cache.active_objectives_by_item.get(item_id, [])
    has_unparsed = item_id in cache.unparsed_quest_items
    refs_cand = tuple(dict.fromkeys(cache.reference_quests_by_item.get(item_id, [])))
    future_objs = tuple(cache.future_objectives_by_item.get(item_id, ()))
    refs_done = tuple(dict.fromkeys(cache.completed_quests_by_item.get(item_id, [])))
    is_unlinked_quest_cat = (
        item["category"] == "Quest"
        and not objectives
        and not refs_cand
        and not refs_done
    )

    has_active_quest = bool(objectives)
    quest_uncertain = has_unparsed or is_unlinked_quest_cat
    consumable_required = 0
    hold_required = 0
    submitted_total = 0
    quest_names_list: list[str] = []
    reason_parts: list[str] = []

    for obj in objectives:
        if obj.quest_label not in quest_names_list:
            quest_names_list.append(obj.quest_label)
        if obj.conflict_flag:
            quest_uncertain = True
            reason_parts.append(f"{obj.quest_label}(수량 충돌 재확인)")
            continue
        if obj.required_qty is None:
            quest_uncertain = True
            reason_parts.append(f"{obj.quest_label}(수량 미확인)")
            continue
        submitted_total += obj.submitted_qty
        unsubmitted = max(0, obj.required_qty - obj.submitted_qty)
        # Check game_progress_qty mismatch without double-subtracting stock!
        if obj.game_progress_qty is not None and obj.game_progress_qty > obj.required_qty:
            quest_uncertain = True
            reason_parts.append(f"{obj.quest_label}(진행도 불일치)")
            continue
        if obj.consumable and obj.condition_type in ("collect", "submit"):
            consumable_required += unsubmitted
        elif obj.condition_type == "hold" or not obj.consumable:
            hold_required = max(hold_required, unsubmitted)
        else:
            consumable_required += unsubmitted
        if obj.submitted_qty > 0:
            reason_parts.append(f"{obj.quest_label}({obj.required_qty} 중 {obj.submitted_qty} 제출)")
        else:
            reason_parts.append(f"{obj.quest_label} ×{obj.required_qty}")

    # Combine consumable sum + non-consumable hold safely, allocating stock ONCE.
    required_total: int | None
    if has_active_quest and not quest_uncertain:
        required_total = consumable_required + hold_required
    elif has_active_quest:
        required_total = (consumable_required + hold_required) or None
    else:
        required_total = None

    additional_needed: int | None = None
    extracted_deficit: int | None = None
    unextracted_bag_note = ""

    if has_active_quest and not quest_uncertain and required_total is not None:
        if total_known_qty is not None:
            additional_needed = max(0, required_total - total_known_qty)
        if extracted_qty is not None:
            extracted_deficit = max(0, required_total - extracted_qty)
        if bag_qty is not None and bag_qty > 0:
            if additional_needed == 0 and (extracted_deficit is None or extracted_deficit > 0):
                unextracted_bag_note = f"가방 {bag_qty}개 반출 후 충족 예정 (완료 자동 처리 안 함)"
            elif additional_needed is not None and additional_needed > 0:
                unextracted_bag_note = f"가방 {bag_qty}개는 반출 전 (확정 창고 {extracted_qty if extracted_qty is not None else '미등록'})"

    # Future (unaccepted main 'reference_candidate') quest quantities — strictly separated from active Q!.
    future_known_qty_sum = 0
    future_qty_uncertain = False
    future_parts: list[str] = []
    for fq in future_objs:
        if fq.required_qty is None:
            future_qty_uncertain = True
            future_parts.append(f"{fq.quest_label}(수량 미확인)")
        else:
            future_known_qty_sum += fq.required_qty
            future_parts.append(f"{fq.quest_label} ×{fq.required_qty}")
    if future_objs and not future_qty_uncertain:
        future_required_total: int | None = future_known_qty_sum
    elif future_objs and future_known_qty_sum > 0:
        future_required_total = future_known_qty_sum
    else:
        future_required_total = None

    if (has_active_quest or future_objs) and not quest_uncertain and not future_qty_uncertain:
        combined_quest_required: int | None = (required_total or 0) + future_known_qty_sum
    else:
        combined_quest_required = None

    future_additional_needed: int | None = None
    if future_objs and not future_qty_uncertain and not quest_uncertain and total_known_qty is not None:
        future_additional_needed = max(0, (required_total or 0) + future_known_qty_sum - total_known_qty)

    quest_names = tuple(quest_names_list)
    quest_reason = ", ".join(reason_parts)
    price = item["price"]
    quote_hit = cache.best_quotes.get(item_id)
    best_trader = quote_hit[0] if quote_hit is not None else ""
    best_trader_price: int | None = quote_hit[1] if quote_hit is not None else None
    effective_unit_price: int | None = best_trader_price if best_trader_price is not None else price
    item_stack = max(1, int(item["stack"] or 1))
    val_per_slot: int | None = (
        int(effective_unit_price) * item_stack if effective_unit_price is not None else None
    )
    prof_hit = cache.profession_index.get(item_id)
    if prof_hit is not None:
        prof_mat = bool(prof_hit["is_current"])
        prof_next_tier = bool(prof_hit["is_next_tier"])
        prof_note = str(prof_hit["note"] or "")
    else:
        prof_mat, prof_note = _match_profession_material(
            item, cache.active_professions, cache.recipe_professions
        )
        prof_next_tier = False

    cos_hit = cache.cosmetic_index.get(item_id)
    cos_needed = bool(cos_hit and cos_hit["needed"])
    cos_schemas: tuple[str, ...] = tuple(cos_hit["schemas"]) if cos_hit else ()
    cos_req_qty: int | None = cos_hit.get("required_qty") if cos_hit else None
    cos_note = str(cos_hit["note"] or "") if cos_hit else ""
    if cos_needed and cos_req_qty and not (cos_hit and cos_hit.get("is_drop_blueprint")):
        if total_known_qty is not None:
            cos_short = max(0, cos_req_qty - total_known_qty)
            cos_note += f" (부족 {cos_short}개)" if cos_short > 0 else " (확보됨)"

    # Determine protected quantity (only needed amount for satisfied quests!)
    protected_qty = 0
    if has_active_quest and required_total is not None:
        protected_qty = max(protected_qty, required_total)
    if personal_target is not None and personal_target > 0:
        protected_qty = max(protected_qty, personal_target)

    # Personal target deficit (computed ONLY after active quest evaluation; personal_target=0 NEVER erases active quest!)
    personal_deficit: int | None = None
    if personal_target is not None and personal_target > 0 and total_known_qty is not None:
        personal_deficit = max(0, personal_target - total_known_qty)

    needs_stash_for_disposal = bool(
        has_active_quest
        or quest_uncertain
        or has_unparsed
        or is_unlinked_quest_cat
        or future_objs
        or cos_needed
        or (personal_target is not None and personal_target > 0)
    )
    disposal_stock_uncertain = bool(bag_qty is None or (needs_stash_for_disposal and stash_qty is None))

    # --- Unified Priority Decision ---
    # 1. Active quest confirmed deficit > 0 -> Green Q! (even if locked or personal_target == 0 or high price!)
    if has_active_quest and not quest_uncertain and not stock_uncertain and additional_needed is not None and additional_needed > 0:
        kind = "essential"
        badge = "Q! 필수 획득 · 보호" if locked else "Q! 필수 획득"
        advice_label = "필수 획득"
        extra_bag = f" · {unextracted_bag_note}" if unextracted_bag_note else ""
        advice_detail = f"[{cache.profile_tag}] {quest_reason} · 추가 {additional_needed}개 우선 획득{extra_bag}"
    # 2. Active quest uncertain (unknown stock, missing qty, OCR/count conflict, or unparsed quest tag) -> Red Q?
    elif (has_active_quest and (quest_uncertain or stock_uncertain)) or has_unparsed or is_unlinked_quest_cat:
        kind = "quest"
        badge = "Q? 확인 필요 · 보호" if locked else "Q? 확인 필요"
        advice_label = "보관/확인"
        if has_unparsed or is_unlinked_quest_cat:
            why = "퀘스트 연결 확인 필요"
        elif quest_uncertain:
            why = f"{quest_reason} · 수량 확인 요청 (과잉 판매·폐기 금지)"
        else:
            why = f"{quest_reason} · 창고/가방 보유량 확인 요청 (과잉 판매·폐기 금지)"
        advice_detail = f"[{cache.profile_tag}] {why}"
    # 3. Active quest requirement met -> 확보·제출 대기 (stop Q! extra-loot emphasis; protect needed qty only!)
    elif has_active_quest and required_total is not None and additional_needed == 0:
        if locked:
            kind = "essential"
            badge = "개인 보호 · 확보·제출 대기"
            advice_label = "보호"
        elif personal_deficit is not None and personal_deficit > 0:
            kind = "essential"
            badge = f"목표 {personal_deficit}개 부족"
            advice_label = "필수 획득"
        else:
            kind = "quest_ready"
            badge = "확보·제출 대기"
            advice_label = "확보·제출 대기"
        if unextracted_bag_note:
            advice_detail = f"[{cache.profile_tag}] {quest_reason} · 추가 획득 0개 · {unextracted_bag_note}"
        else:
            surplus = (total_known_qty - required_total) if total_known_qty is not None else 0
            surplus_note = f" (필요분 {required_total}개만 보호 · 초과 {surplus}개)" if surplus > 0 else f" (필요분 {required_total}개 보호)"
            advice_detail = f"[{cache.profile_tag}] {quest_reason} · 확보·제출 대기{surplus_note}"
    # 4. Locked without active quest -> Protected (do-not-dispose)
    elif locked:
        kind = "essential"
        badge = "개인 보호"
        advice_label = "보호"
        advice_detail = f"[{cache.profile_tag}] 사용자 잠금 (처분 금지)"
    # 5. Personal target > 0
    elif personal_target is not None and personal_target > 0:
        if stock_uncertain:
            kind = "neutral"
            badge = "목표 재고 확인"
            advice_label = "보관/확인"
            advice_detail = f"[{cache.profile_tag}] 개인 목표 {personal_target}개 · 보유량 미확인"
        elif personal_deficit and personal_deficit > 0:
            kind = "essential"
            badge = f"목표 {personal_deficit}개 부족"
            advice_label = "필수 획득"
            advice_detail = f"[{cache.profile_tag}] 개인 목표 {personal_target}개 · {personal_deficit}개 부족"
        else:
            kind = "valuable" if (effective_unit_price is not None and effective_unit_price >= high_price) else "neutral"
            badge = "목표 충족"
            advice_label = "목표 충족"
            advice_detail = f"[{cache.profile_tag}] 개인 목표 {personal_target}개 충족 (창고 {stash_qty}, 가방 {bag_qty})"
    # 5b. Opt-in profession crafting material protection (NEVER overrides active quests or locks)
    elif cache.protect_prof_mats and prof_mat:
        kind = "essential"
        badge = "직업 재료 · 보호"
        advice_label = "보호"
        advice_detail = f"[{cache.profile_tag}] {prof_note} (직업 재료 보호 켜짐)"
    # 6. High value unit price (uses recorded best trader quote when available, else catalog price)
    elif effective_unit_price is not None and effective_unit_price >= high_price:
        kind = "valuable"
        badge = "고가 · 획득 추천"
        advice_label = _non_quest_advice(item, recipe_known, cache.unresolved_en, disposal_stock_uncertain)[0]
        if best_trader_price is not None:
            advice_detail = (
                f"[{cache.profile_tag}] 최고 매입 {best_trader} {best_trader_price:,}동 "
                f"(고가 기준 {high_price:,}동 이상)"
            )
        else:
            advice_detail = f"[{cache.profile_tag}] 기준가 {price:,}동 (고가 기준 {high_price:,}동 이상)"
    # 7. Neutral / category advice (or upcoming future main quest / skin / profession highlight)
    else:
        kind = "neutral"
        is_prof_highlight = bool(
            (prof_mat or prof_next_tier)
            and not (item["category"] == "Recipes" and recipe_known)
        )
        if future_objs:
            badge = (
                f"미래 퀘스트 ×{future_required_total}"
                if (future_required_total is not None and not future_qty_uncertain)
                else "미래 퀘스트"
            )
        elif cos_needed:
            badge = "스킨 도안" if (cos_hit and cos_hit.get("is_drop_blueprint")) else "스킨 재료"
        elif is_prof_highlight:
            if item["category"] == "Recipes":
                badge = "직업 제작법"
            elif prof_mat:
                badge = "직업 재료"
            else:
                badge = "직업(다음 등급)"
        else:
            badge = "일반"
        advice_label, base_detail = _non_quest_advice(item, recipe_known, cache.unresolved_en, disposal_stock_uncertain)
        advice_detail = f"[{cache.profile_tag}] {base_detail}"

    # Do-not-dispose & safe-sell flags
    special_cat = item["category"] in ("Keys", "Maps", "Quest") or (
        item["category"] == "Recipes" and not recipe_known
    )
    do_not_dispose = bool(
        locked
        or has_active_quest
        or quest_uncertain
        or (personal_target is not None and personal_target > 0)
        or (cache.protect_prof_mats and prof_mat)
        or special_cat
    )
    allow_sell_or_discard = bool(
        not do_not_dispose
        and not disposal_stock_uncertain
        and effective_unit_price is not None
        and item["en"] not in cache.unresolved_en
        and advice_label == "판매 비교 후보"
    )

    # Compose compact card lines for hover / overlay / diagnostics
    if best_trader_price is not None:
        cost_str = f"{best_trader} {best_trader_price:,}동"
        if price is not None and price != best_trader_price:
            cost_str += f" (기준 {price:,}동)"
    else:
        cost_str = "미확인" if price is None else f"{price:,}동"
    stash_str = "미등록" if stash_qty is None else f"{stash_qty}개"
    bag_str = "미등록" if bag_qty is None else f"{bag_qty}개"
    shared_str = ""
    if shared_qty is not None:
        shared_str = f" · 공용 {shared_qty}개" + ("(합산)" if shared_usable else "(미확인·제외)")

    price_label = "실매입" if best_trader_price is not None else "기준가"
    line1 = f"[{cache.profile_tag}] 창고 {stash_str} · 가방 {bag_str}{shared_str} · {price_label} {cost_str}"

    def _format_future_summary() -> str:
        if not future_objs:
            return ""
        head = ", ".join(future_parts[:2]) + (f" 외 {len(future_parts) - 2}건" if len(future_parts) > 2 else "")
        if future_qty_uncertain:
            qty_tag = f"최소 {future_known_qty_sum}개+ (일부 미확인)" if future_known_qty_sum > 0 else "수량 미확인"
            return f"미래 퀘스트(참고 후보): {head} · {qty_tag}"
        if future_additional_needed is not None:
            if future_additional_needed > 0:
                return f"미래 퀘스트(참고 후보): {head} · 추가 {future_additional_needed}개 보관 권장"
            surplus_f = max(0, (total_known_qty or 0) - ((required_total or 0) + future_known_qty_sum))
            extra_s = f" (초과 {surplus_f}개)" if surplus_f > 0 else ""
            return f"미래 퀘스트(참고 후보): {head} · 필요량 확보됨{extra_s}"
        return f"미래 퀘스트(참고 후보): {head} (예정 총 {future_known_qty_sum}개)"

    if has_active_quest:
        if kind == "essential" and additional_needed is not None:
            q_line = f"퀘스트: {quest_reason} · 추가 {additional_needed}개 필요"
            if unextracted_bag_note:
                q_line += f" ({unextracted_bag_note})"
        elif kind == "quest_ready":
            q_line = f"퀘스트: {quest_reason} · 확보·제출 대기"
            if unextracted_bag_note:
                q_line += f" ({unextracted_bag_note})"
        else:
            q_line = f"퀘스트: {quest_reason or '연결 확인'} · 수량/보유량 확인 필요"
        if future_objs:
            f_qty = f"+{future_known_qty_sum}개" if not future_qty_uncertain else "수량 미확인"
            q_line += f" · 미래 퀘스트({refs_cand[0]} {f_qty})"
        if personal_target is not None and personal_target > 0:
            q_line += f" · 개인 목표 {personal_target}개"
    elif has_unparsed or is_unlinked_quest_cat:
        q_line = "퀘스트 연결 확인 필요 (임의 판매·폐기 금지)"
    elif personal_target is not None:
        q_line = f"개인 목표 {personal_target}개" if personal_target > 0 else "개인 목표 해제"
        if future_objs:
            f_qty = f" ×{future_known_qty_sum}" if not future_qty_uncertain else ""
            q_line += f" · 미래 참고 후보({refs_cand[0]}{f_qty})"
    elif future_objs:
        q_line = _format_future_summary()
    elif refs_done:
        q_line = f"완료 퀘스트: {', '.join(refs_done[:2])}"
    else:
        q_line = "진행 중인 퀘스트 연결 없음"

    if locked:
        q_line += " · [보호]"

    card_lines = [line1, q_line]
    if cos_note:
        card_lines.append(cos_note)
    if prof_note:
        card_lines.append(prof_note)

    card_title = f"{_short_name(item['ko'])} · {badge}"
    card_detail = "\n".join(card_lines)

    is_prof_color = bool(
        (prof_mat or prof_next_tier)
        and not (item["category"] == "Recipes" and recipe_known)
    )
    if kind == "neutral" and future_objs:
        card_color = FUTURE_COLOR
    elif kind == "neutral" and cos_needed:
        card_color = COSMETIC_COLOR
    elif kind == "neutral" and is_prof_color:
        card_color = PROFESSION_COLOR
    else:
        card_color = COLORS[kind]

    return ItemDecision(
        profile_id=cache.profile_id,
        profile_tag=cache.profile_tag,
        item_id=item_id,
        name_ko=item["ko"],
        name_en=item["en"],
        kind=kind,
        color=card_color,
        badge=badge,
        advice_label=advice_label,
        advice_detail=advice_detail,
        card_title=card_title,
        card_detail=card_detail,
        quest_names=quest_names,
        quest_reason=quest_reason,
        reference_candidates=refs_cand,
        required_total=required_total,
        consumable_required=consumable_required,
        hold_required=hold_required,
        submitted_total=submitted_total,
        stash_qty=stash_qty,
        bag_qty=bag_qty,
        shared_qty=shared_qty,
        shared_usable=shared_usable,
        extracted_qty=extracted_qty,
        total_known_qty=total_known_qty,
        additional_needed=additional_needed,
        extracted_deficit=extracted_deficit,
        personal_target=personal_target,
        protected_qty=protected_qty,
        locked=locked,
        recipe_known=recipe_known,
        has_active_quest=has_active_quest,
        quest_uncertain=quest_uncertain,
        stock_uncertain=stock_uncertain,
        do_not_dispose=do_not_dispose,
        allow_sell_or_discard=allow_sell_or_discard,
        unextracted_bag_note=unextracted_bag_note,
        price=price,
        stack=item["stack"],
        category=item["category"],
        future_quests=future_objs,
        future_required_total=future_required_total,
        future_known_qty_sum=future_known_qty_sum,
        future_qty_uncertain=future_qty_uncertain,
        future_additional_needed=future_additional_needed,
        combined_quest_required=combined_quest_required,
        best_trader=best_trader,
        best_trader_price=best_trader_price,
        effective_unit_price=effective_unit_price,
        value_per_slot=val_per_slot,
        profession_material=prof_mat,
        profession_note=prof_note,
        profession_next_tier=prof_next_tier,
        cosmetic_needed=cos_needed,
        cosmetic_note=cos_note,
        cosmetic_schemas=cos_schemas,
        cosmetic_required_qty=cos_req_qty,
    )


_PROF_LABELS_KO = {
    "scavenger": "수집가",
    "naturalist": "박물학자",
    "conservator": "보존가",
    "outfitter": "복식 제작자",
    "physician": "의사",
    "cook": "요리사",
    "artificer": "장인",
    "metallurgist": "야금술사",
    "gunsmith": "총기 장인",
}

_PROF_MATERIAL_RULES: tuple[tuple[frozenset[str], frozenset[str], tuple[str, ...]], ...] = (
    (
        frozenset({"scavenger", "outfitter", "metallurgist"}),
        frozenset(),
        ("ore", "ingot", "bar", "bolt of", "cloth", "linen", "burlap", "cotton", "wool", "silk", "leather", "hide", "thread", "scrap metal"),
    ),
    (
        frozenset({"naturalist", "physician", "cook"}),
        frozenset({"Herbal", "Spice"}),
        ("herb", "root", "leaf", "flower", "salve", "tincture", "reagent", "saltpeter", "tallow", "mushroom", "seed", "berry"),
    ),
    (
        frozenset({"conservator", "artificer", "gunsmith"}),
        frozenset({"Mechanisms"}),
        ("spring", "gear", "cog", "mechanism", "gunpowder", "powder", "primer", "casing", "lens", "wire", "screw", "coil"),
    ),
)


def _match_profession_material(
    item: dict,
    active_professions: set[str],
    recipe_professions: dict[str, str],
) -> tuple[bool, str]:
    """Identify whether an item is a crafting/gathering material for the active profile's professions."""
    if not active_professions:
        return False, ""
    iid = item["id"]
    if iid in recipe_professions:
        p = recipe_professions[iid]
        if p in active_professions:
            return True, f"직업 제작법 ({_PROF_LABELS_KO.get(p, p)})"
    cat = item["category"]
    en_low = (item["en"] or "").lower()
    matched: list[str] = []
    for prof_set, cats, keywords in _PROF_MATERIAL_RULES:
        overlap = sorted(active_professions & prof_set)
        if not overlap:
            continue
        if (cat in cats) or any(kw in en_low for kw in keywords):
            for p in overlap:
                lbl = _PROF_LABELS_KO.get(p, p)
                if lbl not in matched:
                    matched.append(lbl)
    if matched:
        return True, f"직업 재료 ({'·'.join(matched[:2])})"
    return False, ""


def _non_quest_advice(item: dict, recipe_known: bool, unresolved_en: set[str], stock_uncertain: bool) -> tuple[str, str]:
    cat = item["category"]
    if cat in ("Keys", "Maps", "Quest"):
        return "보관 권장", "LOOT-01/03/11: 열쇠·지도·퀘스트품"
    if cat == "Recipes" and not recipe_known:
        return "보관 권장", "LOOT-10: 등록 여부 확인"
    if cat in ("Food", "Drink", "Medicine", "Medical", "ArmorPatches", "Ammunition"):
        return "보급품", "LOOT-02: 출격 보급 필요량 확인"
    if any(x in item["en"].lower() for x in (" bar", "bolt of ", "cloth", "scrap metal")):
        return "직업 확인", "PROF-01/03: 채집·제작 재료 가능성 확인"
    if item["en"] in unresolved_en:
        return "확인 필요", "현재 번역 매핑 미확정"
    if item["price"] is None or stock_uncertain:
        return "확인 필요", "가격 또는 보유량 미확인"
    return "판매 비교 후보", "LOOT-06: 기준 단가×수량; 크기·실매입가 미반영, 자동 폐기 없음"


@dataclass(frozen=True)
class DisposalPlan:
    """Single source-of-truth extraction & disposal breakdown shared across Triage, F4, Hover, and Web."""

    item_id: str
    bucket: str                    # 'turn_in_ready' | 'keep_store' | 'safe_sell' | 'verify_needed'
    stash_qty: int | None
    bag_qty: int | None
    safe_pocket_qty: int
    reserved_qty: int
    protected_in_bag: int
    sellable_in_bag: int
    shortage_stash_only: int | None
    shortage_if_extracted: int | None
    shortage_if_died: int | None
    unit_price: int | None
    sellable_value: int
    best_trader: str
    reason: str


def evaluate_disposal_plan(
    store,
    item_id: str,
    *,
    bag_override: int | None = None,
    safe_pocket_override: int | None = None,
    high_price: int = DEFAULT_PRICE,
    partial_observation: bool = False,
) -> tuple[ItemDecision, DisposalPlan]:
    """Compute unified item disposal permission & extraction-risk quantities in one place."""
    dec = evaluate_item(
        store,
        item_id,
        high_price,
        bag_override=bag_override,
        safe_pocket_override=safe_pocket_override,
    )
    stash_q = dec.stash_qty
    bag_q = int(bag_override) if bag_override is not None else dec.bag_qty
    raw_sp = (
        int(safe_pocket_override)
        if safe_pocket_override is not None
        else (store.count(item_id, "safe_pocket") if hasattr(store, "count") else None)
    )
    safe_q = max(0, int(raw_sp or 0))
    usable_shared = dec.shared_qty if (dec.shared_usable and dec.shared_qty is not None) else 0
    banked = None if stash_q is None else (stash_q + usable_shared)
    death_safe = None if banked is None else (banked + safe_q)
    total_if_extracted = None if (death_safe is None or bag_q is None) else (death_safe + bag_q)

    active_req = (dec.required_total or 0) if (dec.has_active_quest and not dec.quest_uncertain) else 0
    future_req = (dec.future_known_qty_sum or 0) if dec.future_quests else 0
    cos_req = (dec.cosmetic_required_qty or 0) if dec.cosmetic_needed else 0
    personal_req = dec.personal_target if (dec.personal_target is not None and dec.personal_target > 0) else 0
    reserved = max(personal_req, active_req + future_req, cos_req)

    short_stash = None if banked is None else max(0, reserved - banked)
    short_extract = None if total_if_extracted is None else max(0, reserved - total_if_extracted)
    short_died = None if death_safe is None else max(0, reserved - death_safe)

    eff_price = dec.effective_unit_price if dec.effective_unit_price is not None else dec.price
    best_trader = str(dec.best_trader or "")
    protect_prof = str(store.get("overlay.protect_prof_mats.v1", "0")).strip().lower() in ("1", "true", "yes", "on")
    bag_units = max(0, int(bag_q or 0))

    cache: ProfileRecommendationCache = store._rec_cache
    cache.ensure_loaded()
    raw_item = cache.items.get(item_id)
    intrinsic_label = (
        _non_quest_advice(raw_item, dec.recipe_known, cache.unresolved_en, stock_uncertain=False)[0]
        if raw_item is not None
        else dec.advice_label
    )
    unresolved_translation = bool(raw_item is not None and raw_item["en"] in cache.unresolved_en)

    # 1. Uncertain / incomplete quest or price/bag evidence -> NEVER sell, route to verify_needed
    if (
        partial_observation
        or dec.quest_uncertain
        or dec.kind == "quest"
        or bag_q is None
        or eff_price is None
        or unresolved_translation
    ):
        why = dec.advice_detail
        if partial_observation:
            why = "가방/금고 일부 가림 · 수량 재확인 전 판매 보류"
        elif dec.quest_uncertain or dec.kind == "quest":
            why = dec.advice_detail or "퀘스트 수량·충돌 확인 필요 (판매 보류)"
        elif unresolved_translation:
            why = "번역 매핑 미확정 품목 — 확인 전 판매 보류"
        elif eff_price is None or bag_q is None:
            why = "가격 또는 가방 보유량 미확인 — 확인 전 판매 보류"
        return dec, DisposalPlan(
            item_id=item_id,
            bucket="verify_needed",
            stash_qty=stash_q,
            bag_qty=bag_q,
            safe_pocket_qty=safe_q,
            reserved_qty=reserved,
            protected_in_bag=bag_units,
            sellable_in_bag=0,
            shortage_stash_only=short_stash,
            shortage_if_extracted=short_extract,
            shortage_if_died=short_died,
            unit_price=eff_price,
            sellable_value=0,
            best_trader=best_trader,
            reason=why,
        )

    # 2. Active quest requirement satisfied upon extraction -> turn_in_ready
    if (
        dec.has_active_quest
        and dec.required_total is not None
        and total_if_extracted is not None
        and total_if_extracted >= dec.required_total
    ):
        surplus_q = max(0, total_if_extracted - max(reserved, dec.required_total))
        extra_note = f" · 제출 후 잉여 {surplus_q}개" if surplus_q > 0 else ""
        q_label = ", ".join(dec.quest_names) or dec.quest_reason
        return dec, DisposalPlan(
            item_id=item_id,
            bucket="turn_in_ready",
            stash_qty=stash_q,
            bag_qty=bag_q,
            safe_pocket_qty=safe_q,
            reserved_qty=max(reserved, dec.required_total),
            protected_in_bag=bag_units,
            sellable_in_bag=0,
            shortage_stash_only=short_stash,
            shortage_if_extracted=short_extract,
            shortage_if_died=short_died,
            unit_price=eff_price,
            sellable_value=0,
            best_trader=best_trader,
            reason=f"탈출 성공 시 제출 가능 ({q_label}{extra_note})",
        )

    # 3. Protected / reserved / non-disposable items -> keep_store
    is_disposable_candidate = bool(
        not dec.do_not_dispose
        and dec.allow_sell_or_discard
        and intrinsic_label == "판매 비교 후보"
    )
    if (
        not is_disposable_candidate
        or dec.locked
        or personal_req > 0
        or dec.has_active_quest
        or bool(dec.future_quests)
        or dec.cosmetic_needed
        or (protect_prof and dec.profession_material)
    ):
        need_from_bag = min(bag_units, max(0, reserved - (death_safe or 0))) if reserved > 0 else bag_units
        surplus_after = max(0, bag_units - need_from_bag) if (reserved > 0 and not dec.locked) else 0
        if dec.has_active_quest and short_extract is not None and short_extract > 0:
            why = f"{short_extract}개 더 확보하면 이번 의뢰 충족 ({', '.join(dec.quest_names) or dec.quest_reason})"
        elif dec.locked:
            why = "사용자 잠금 보호 품목 (처분 제외)"
        elif personal_req > 0:
            if surplus_after > 0:
                why = f"개인 목표 {personal_req}개 보존 우선 (가방 {need_from_bag}개 보관 후 잉여 {surplus_after}개 직접 처분 가능)"
            else:
                why = f"개인 목표 {personal_req}개 보존 대상 (가방 {bag_units}개 전량 보관)"
        elif dec.future_quests:
            fq_names = ", ".join(fq.quest_label for fq in dec.future_quests[:2])
            why = f"미래 메인 퀘스트 대비 보관 ({fq_names})"
        elif dec.cosmetic_needed:
            why = dec.cosmetic_note or "미제작 외형(스킨) 필요 재료 보관"
        elif protect_prof and dec.profession_material:
            why = dec.profession_note or "선택 직업 제작 재료 보관"
        elif dec.category == "Recipes" and not dec.recipe_known:
            why = "미등록 제작법 — 샤토 등록 우선 확인"
        else:
            why = f"{dec.advice_label} · 자동 판매 제외 ({dec.category or '보관 권장'})"
        return dec, DisposalPlan(
            item_id=item_id,
            bucket="keep_store",
            stash_qty=stash_q,
            bag_qty=bag_q,
            safe_pocket_qty=safe_q,
            reserved_qty=reserved,
            protected_in_bag=bag_units,
            sellable_in_bag=0,
            shortage_stash_only=short_stash,
            shortage_if_extracted=short_extract,
            shortage_if_died=short_died,
            unit_price=eff_price,
            sellable_value=0,
            best_trader=best_trader,
            reason=why,
        )

    # 4. Confirmed surplus safe to sell (guaranteed dec.allow_sell_or_discard == True)
    sell_val = int(eff_price) * bag_units
    trader_hint = f" · 최고 매입: {best_trader} ({eff_price:,}동/개)" if best_trader else f" · 기준가 {eff_price:,}동/개"
    return dec, DisposalPlan(
        item_id=item_id,
        bucket="safe_sell",
        stash_qty=stash_q,
        bag_qty=bag_q,
        safe_pocket_qty=safe_q,
        reserved_qty=0,
        protected_in_bag=0,
        sellable_in_bag=bag_units,
        shortage_stash_only=0,
        shortage_if_extracted=0,
        shortage_if_died=0,
        unit_price=int(eff_price),
        sellable_value=sell_val,
        best_trader=best_trader,
        reason=f"퀘스트·목표 예약 없음 · {bag_units}개 판매 가능{trader_hint}",
    )


def evaluate_all_needed(store, high_price: int = DEFAULT_PRICE) -> list[ItemDecision]:
    """Return all active-profile items with active quest need, uncertainty, or personal target."""
    cache: ProfileRecommendationCache = store._rec_cache
    cache.ensure_loaded()
    needed_ids = (
        set(cache.active_objectives_by_item.keys())
        | {iid for iid, pref in cache.prefs.items() if pref["target"] is not None and pref["target"] > 0}
        | cache.unparsed_quest_items
    )
    decisions = [
        evaluate_item(store, iid, high_price)
        for iid in needed_ids
        if iid in cache.items
    ]
    # Priority order: Q! essential deficit desc -> Q? uncertain -> quest_ready -> personal target -> name
    rank = {"essential": 0, "quest": 1, "quest_ready": 2, "valuable": 3, "neutral": 4}
    decisions.sort(
        key=lambda d: (
            rank.get(d.kind, 9),
            -(d.additional_needed or 0),
            d.name_ko,
        )
    )
    return decisions
