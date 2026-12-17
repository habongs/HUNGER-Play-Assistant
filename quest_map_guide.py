"""Verified HUNGER expedition map quest guide & landmark coordinates (`games/hunger/data/map_guides.json`).

Rights & data hygiene (AGENTS.md):
  - Original concise Korean summaries & normalized landmark coordinates externalized to
    `games/hunger/data/map_guides.json` so map/quest updates require zero Python code edits.
  - Integrates `HA_QuestChain` / `HA_QuestPrerequisite` so completed or strictly superseded
    earlier chain quests NEVER clutter active or reference pins.
  - Merges the active profile's personal `HA_MapBookmark` entries (including per-user coordinate overrides).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.game_data_loader import load_game_json
from locres import norm
from quest_chain_seed import (
    infer_passed_prerequisites_db,
    load_quest_chain_meta_db,
)
from quest_names import QuestNames
from recommendation import ACTIVE_QUEST_STATUSES, evaluate_item

_MG_DATA = load_game_json("hunger", "map_guides.json")

VERIFIED_DATE: str = str(_MG_DATA["verified_date"])
GAME_BUILD: str = str(_MG_DATA["game_build"])
DEFAULT_SOURCE_NOTE: str = str(_MG_DATA["default_source_note"])
PRECISION_LABELS: dict[str, str] = {str(k): str(v) for k, v in _MG_DATA["precision_labels"].items()}
MAP_LANDMARKS: dict[str, tuple[dict[str, Any], ...]] = {
    str(mid): tuple(dict(entry) for entry in entries)
    for mid, entries in (_MG_DATA.get("map_landmarks") or {}).items()
}


@dataclass(frozen=True)
class ExpeditionMapInfo:
    map_id: str
    name_ko: str
    name_en: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class QuestMapPin:
    quest_id: str
    title_ko: str
    title_en: str
    giver: str
    map_id: str
    nx: float
    ny: float
    landmark_ko: str
    landmark_en: str
    summary_ko: str
    precision: str = "exact_landmark"
    item_ids: tuple[str, ...] = ()
    source_note: str = DEFAULT_SOURCE_NOTE


@dataclass(frozen=True)
class ResolvedMapPin:
    quest_id: str
    title_ko: str
    title_en: str
    giver: str
    status: str
    is_active: bool
    map_id: str
    nx: float
    ny: float
    landmark_ko: str
    landmark_en: str
    precision: str
    summary_ko: str
    stock_lines: tuple[str, ...]
    source_note: str
    chain_label: str = ""


EXPEDITION_MAPS: dict[str, ExpeditionMapInfo] = {
    str(mid): ExpeditionMapInfo(
        map_id=str(m["map_id"]),
        name_ko=str(m["name_ko"]),
        name_en=str(m["name_en"]),
        aliases=tuple(str(a) for a in m.get("aliases", ())),
    )
    for mid, m in _MG_DATA["expedition_maps"].items()
}

QUEST_MAP_PINS: tuple[QuestMapPin, ...] = tuple(
    QuestMapPin(
        quest_id=str(p["quest_id"]),
        title_ko=str(p["title_ko"]),
        title_en=str(p["title_en"]),
        giver=str(p["giver"]),
        map_id=str(p["map_id"]),
        nx=float(p["nx"]),
        ny=float(p["ny"]),
        landmark_ko=str(p["landmark_ko"]),
        landmark_en=str(p["landmark_en"]),
        summary_ko=str(p["summary_ko"]),
        precision=str(p.get("precision", "exact_landmark")),
        item_ids=tuple(str(i) for i in p.get("item_ids", ())),
        source_note=str(p.get("source_note", DEFAULT_SOURCE_NOTE)),
    )
    for p in _MG_DATA["quest_map_pins"]
)


def identify_map_id_from_text(text: str) -> str | None:
    """Resolve OCR text from the map title banner into a canonical map_id."""
    cleaned = norm(text).replace(" ", "")
    if not cleaned or len(cleaned) < 4:
        return None
    for mid, info in EXPEDITION_MAPS.items():
        for alias in info.aliases:
            ac = norm(alias).replace(" ", "")
            if ac and (ac in cleaned or cleaned in ac):
                return mid
    from difflib import SequenceMatcher

    best_id = None
    best_score = 0.0
    for mid, info in EXPEDITION_MAPS.items():
        for alias in info.aliases:
            ac = norm(alias).replace(" ", "")
            sc = SequenceMatcher(None, cleaned, ac).ratio()
            if sc > best_score:
                best_score = sc
                best_id = mid
    return best_id if best_score >= 0.65 else None


def _quest_stock_lines(store, quest_id: str, journal: dict[str, Any]) -> tuple[str, ...]:
    q = journal.get(quest_id)
    if not q or not q.get("requirements"):
        return ()
    lines: list[str] = []
    for iid, req in list(q["requirements"].items())[:5]:
        try:
            dec = evaluate_item(store, iid)
            st = "미등록" if dec.stash_qty is None else f"{dec.stash_qty}"
            bg = "미등록" if dec.bag_qty is None else f"{dec.bag_qty}"
            need = req.get("qty")
            need_s = f"×{need}" if need is not None else "수량 미확인"
            short_s = ""
            if dec.additional_needed is not None:
                short_s = f" (부족 {dec.additional_needed})" if dec.additional_needed > 0 else " (충족)"
            lines.append(f"• {dec.name_ko} {need_s} — 창고 {st} · 가방 {bg}{short_s}")
        except Exception:
            lines.append(f"• {req.get('ko', iid)}")
    return tuple(lines)


def _match_active_pin(pin: QuestMapPin, active_keys: set[str], qnames: QuestNames) -> str | None:
    """Check whether `pin` corresponds to any currently active quest in `active_keys`."""
    if pin.quest_id in active_keys:
        return pin.quest_id
    base_titles = [
        p.strip()
        for p in pin.title_ko.split("(")[0].split("·")
        if p.strip()
    ]
    t_en_c = norm(pin.title_en).replace(" ", "")
    for akey in active_keys:
        ak_c = norm(akey).replace(" ", "")
        for bt in base_titles:
            bc = norm(bt).replace(" ", "")
            if bc and len(bc) >= 2 and bc in ak_c:
                return akey
        if akey in qnames.links:
            t = qnames.titles[qnames.links[akey]]
            if norm(t.get("en", "")).replace(" ", "") == t_en_c and t_en_c:
                return akey
            for bt in base_titles:
                bc = norm(bt).replace(" ", "")
                if bc and norm(t.get("ko", "")).replace(" ", "") == bc:
                    return akey
    return None


def _normalize_bookmark_xy(x_val: float, y_val: float) -> tuple[float, float] | None:
    if 0.0 <= x_val <= 1.0 and 0.0 <= y_val <= 1.0:
        return (x_val, y_val)
    if 1.0 < x_val <= 1100.0 and 1.0 < y_val <= 1100.0:
        return (min(0.99, max(0.01, x_val / 1024.0)), min(0.99, max(0.01, y_val / 1024.0)))
    return None


def resolve_map_quest_pins(
    store,
    map_id: str,
    *,
    include_reference_when_empty: bool = True,
) -> tuple[list[ResolvedMapPin], dict[str, int]]:
    """Return prioritized map pins for `map_id` plus active quest counts on other maps."""
    if hasattr(store, "sync_external_changes"):
        store.sync_external_changes()
    pid = store.active_profile_id
    qnames = QuestNames(store)
    journal = qnames.journal
    chain_meta = load_quest_chain_meta_db(store.db)
    passed_prereqs = infer_passed_prerequisites_db(store.db, pid)

    active_keys: set[str] = set()
    suppressed_keys: set[str] = set(passed_prereqs)
    for k, q in journal.items():
        st = q["state"]
        man = bool(q.get("manual_confirmed"))
        if st in ("completed", "excluded"):
            suppressed_keys.add(k)
            continue
        if k in passed_prereqs and not man:
            suppressed_keys.add(k)
            continue
        if st in ACTIVE_QUEST_STATUSES:
            active_keys.add(k)

    quest_override_xy: dict[str, tuple[float, float, str]] = {}
    extra_bookmarks: list[ResolvedMapPin] = []
    try:
        bm_rows = store.db.execute(
            """SELECT bookmark_id, map_key, pos_x, pos_y, category, label, memo, related_quest_id
               FROM HA_MapBookmark
               WHERE profile_id IN (?, 0) AND COALESCE(source, '') != 'user_bookmark'""",
            (pid,),
        ).fetchall()
    except Exception:
        bm_rows = []
    for r in bm_rows:
        bm_mid = identify_map_id_from_text(r["map_key"] or "")
        if bm_mid != map_id:
            continue
        norm_xy = _normalize_bookmark_xy(float(r["pos_x"]), float(r["pos_y"]))
        if norm_xy is None:
            continue
        nx, ny = norm_xy
        bm_qid = (r["related_quest_id"] or "").strip()
        if bm_qid:
            quest_override_xy[bm_qid] = (nx, ny, (r["label"] or "").strip())
            if bm_qid in suppressed_keys and bm_qid not in active_keys:
                continue
        if not bm_qid or bm_qid not in {p.quest_id for p in QUEST_MAP_PINS if p.map_id == map_id}:
            is_act = bool(bm_qid in active_keys or (r["category"] == "quest" and not bm_qid))
            extra_bookmarks.append(
                ResolvedMapPin(
                    quest_id=bm_qid or f"bookmark:{r['bookmark_id']}",
                    title_ko=r["label"] or "내 북마크",
                    title_en="Personal Bookmark",
                    giver="내 북마크",
                    status="user_bookmark",
                    is_active=is_act,
                    map_id=map_id,
                    nx=nx,
                    ny=ny,
                    landmark_ko=r["label"] or "개인 지점",
                    landmark_en="",
                    precision="user_bookmark",
                    summary_ko=(r["memo"] or "파밍 지도에서 직접 저장한 개인 북마크입니다."),
                    stock_lines=_quest_stock_lines(store, bm_qid, journal) if bm_qid in journal else (),
                    source_note="사용자 개인 북마크 (HA_MapBookmark)",
                )
            )

    active_pins: list[ResolvedMapPin] = []
    ref_pins: list[ResolvedMapPin] = []
    other_maps_active: dict[str, set[str]] = {}

    for pin in QUEST_MAP_PINS:
        matched_key = _match_active_pin(pin, active_keys, qnames)
        if pin.map_id != map_id:
            if matched_key is not None:
                other_maps_active.setdefault(pin.map_id, set()).add(matched_key)
            continue

        eff_qid = matched_key or pin.quest_id
        if matched_key is None and (pin.quest_id in suppressed_keys or eff_qid in suppressed_keys):
            continue

        is_act = matched_key is not None
        q_state = journal[eff_qid]["state"] if eff_qid in journal else "reference_candidate"
        stock_lines = _quest_stock_lines(store, eff_qid, journal)

        cinfo = chain_meta.get(eff_qid) or chain_meta.get(pin.quest_id)
        chain_lbl = (
            f"{cinfo['chain_group_label']} #{cinfo['chain_order']}/{cinfo['chain_total']}"
            if cinfo
            else ""
        )
        pin_nx, pin_ny = pin.nx, pin.ny
        pin_prec = pin.precision
        pin_lm_ko = pin.landmark_ko
        pin_src = pin.source_note
        override = quest_override_xy.get(eff_qid) or quest_override_xy.get(pin.quest_id)
        if override is not None:
            pin_nx, pin_ny, ov_lbl = override
            pin_prec = "user_bookmark"
            if ov_lbl:
                pin_lm_ko = f"{ov_lbl} (내 보정 좌표)"
            pin_src = "사용자 북마크 보정 좌표 · " + pin.source_note

        summary_full = f"[{chain_lbl}] {pin.summary_ko}" if chain_lbl else pin.summary_ko
        resolved = ResolvedMapPin(
            quest_id=eff_qid,
            title_ko=pin.title_ko,
            title_en=pin.title_en,
            giver=pin.giver,
            status=q_state,
            is_active=is_act,
            map_id=map_id,
            nx=pin_nx,
            ny=pin_ny,
            landmark_ko=pin_lm_ko,
            landmark_en=pin.landmark_en,
            precision=pin_prec,
            summary_ko=summary_full,
            stock_lines=stock_lines,
            source_note=pin_src,
            chain_label=chain_lbl,
        )
        if is_act:
            active_pins.append(resolved)
        else:
            ref_pins.append(resolved)

    active_pins.extend(extra_bookmarks)
    other_counts = {mid: len(qs) for mid, qs in other_maps_active.items() if qs}
    if active_pins:
        return active_pins, other_counts
    if include_reference_when_empty:
        return ref_pins, other_counts
    return [], other_counts
