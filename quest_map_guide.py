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

from core.canonical_dictionary import (
    compact_lookup_key,
    load_entity_alias_index,
    resolve_canonical_entity,
    split_bilingual_smart,
)
from core.game_data_loader import has_game_json, load_game_json
from locres import norm
from quest_chain_seed import (
    infer_passed_prerequisites_db,
    load_quest_chain_meta_db,
)
from quest_names import QuestNames
from recommendation import ACTIVE_QUEST_STATUSES, evaluate_item

_MG_DATA = load_game_json("hunger", "map_guides.json")
_QT_DATA = load_game_json("hunger", "quest_tips.json") if has_game_json("hunger", "quest_tips.json") else {}
_RAW_QUEST_TIPS: dict[str, str] = {
    str(k): str(v).strip()
    for k, v in (_QT_DATA.get("tips_by_quest_id") or {}).items()
    if str(v).strip()
}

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
    cadence: str = ""
    aliases: tuple[str, ...] = ()
    pin_id: str = ""
    tip_ko: str = ""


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
    cadence: str = ""
    pin_id: str = ""
    tip_ko: str = ""


EXPEDITION_MAPS: dict[str, ExpeditionMapInfo] = {
    str(mid): ExpeditionMapInfo(
        map_id=str(m["map_id"]),
        name_ko=str(m["name_ko"]),
        name_en=str(m["name_en"]),
        aliases=tuple(str(a) for a in m.get("aliases", ())),
    )
    for mid, m in _MG_DATA["expedition_maps"].items()
}

def _infer_pin_cadence(quest_id: str, explicit: str = "") -> str:
    if explicit:
        return explicit
    if quest_id.startswith("[") and "]" in quest_id:
        return quest_id[1 : quest_id.index("]")].strip()
    return "메인"


def _build_quest_map_pins(raw_pins: list[dict[str, Any]]) -> tuple[QuestMapPin, ...]:
    seq_by_map_quest: dict[tuple[str, str], int] = {}
    out: list[QuestMapPin] = []
    for p in raw_pins:
        qid = str(p["quest_id"])
        mid = str(p["map_id"])
        idx = seq_by_map_quest.get((mid, qid), 0)
        seq_by_map_quest[(mid, qid)] = idx + 1
        pid_str = str(p.get("pin_id") or f"{mid}:{qid}#{idx}")
        out.append(
            QuestMapPin(
                quest_id=qid,
                title_ko=str(p["title_ko"]),
                title_en=str(p["title_en"]),
                giver=str(p["giver"]),
                map_id=mid,
                nx=float(p["nx"]),
                ny=float(p["ny"]),
                landmark_ko=str(p["landmark_ko"]),
                landmark_en=str(p["landmark_en"]),
                summary_ko=str(p["summary_ko"]),
                precision=str(p.get("precision", "exact_landmark")),
                item_ids=tuple(str(i) for i in p.get("item_ids", ())),
                source_note=str(p.get("source_note", DEFAULT_SOURCE_NOTE)),
                cadence=_infer_pin_cadence(qid, str(p.get("cadence", ""))),
                aliases=tuple(str(a) for a in p.get("aliases", ()) if str(a).strip()),
                pin_id=pid_str,
                tip_ko=str(p.get("tip_ko") or _RAW_QUEST_TIPS.get(qid, "")).strip(),
            )
        )
    return tuple(out)


QUEST_MAP_PINS: tuple[QuestMapPin, ...] = _build_quest_map_pins(_MG_DATA["quest_map_pins"])


def _build_quest_tip_and_summary_indices() -> tuple[dict[str, str], dict[str, str]]:
    """Build normalized alias lookup maps for quest tips and concise objective summaries."""
    tip_by_norm: dict[str, str] = {}
    sum_by_norm: dict[str, str] = {}

    def _norm_key(s: str) -> str:
        raw = str(s or "").strip()
        if "]" in raw:
            raw = raw.split("]", 1)[1].strip()
        if "·" in raw:
            raw = raw.rsplit("·", 1)[1].strip()
        raw = raw.split("(", 1)[0].strip()
        return norm(raw).replace(" ", "")

    for qid, tip in _RAW_QUEST_TIPS.items():
        tip_by_norm[qid] = tip
        nk = _norm_key(qid)
        if nk:
            tip_by_norm.setdefault(nk, tip)

    for pin in QUEST_MAP_PINS:
        if pin.summary_ko:
            sum_by_norm.setdefault(pin.quest_id, pin.summary_ko)
            for cand in (pin.quest_id, pin.title_ko, pin.title_en, *pin.aliases):
                nk = _norm_key(cand)
                if nk:
                    sum_by_norm.setdefault(nk, pin.summary_ko)
        tip_val = pin.tip_ko or _RAW_QUEST_TIPS.get(pin.quest_id, "")
        if tip_val:
            tip_by_norm.setdefault(pin.quest_id, tip_val)
            for cand in (pin.quest_id, pin.title_ko, pin.title_en, *pin.aliases):
                nk = _norm_key(cand)
                if nk:
                    tip_by_norm.setdefault(nk, tip_val)

    try:
        from quest_chain_seed import SEED_QUEST_CHAINS

        for row in SEED_QUEST_CHAINS:
            qid = row["quest_id"]
            tip_val = tip_by_norm.get(qid, "")
            sum_val = sum_by_norm.get(qid, "")
            for cand in (row.get("title_ko_patch", ""), row.get("title_ko_companion", ""), row.get("title_en", "")):
                nk = _norm_key(cand)
                if not nk:
                    continue
                if tip_val:
                    tip_by_norm.setdefault(nk, tip_val)
                if sum_val:
                    sum_by_norm.setdefault(nk, sum_val)
    except Exception:
        pass

    return tip_by_norm, sum_by_norm


_TIP_BY_NORM, _SUMMARY_BY_NORM = _build_quest_tip_and_summary_indices()


def lookup_quest_tip(quest_key: str, *, title_ko: str = "", title_en: str = "") -> str:
    """Return practical expedition tip (`tip_ko`) for a quest if one exists, else ``''``."""
    if quest_key in _TIP_BY_NORM:
        return _TIP_BY_NORM[quest_key]
    for cand in (quest_key, title_ko, title_en):
        if not cand:
            continue
        nk = _extract_bare_quest_title(cand.split("(", 1)[0])
        if nk and nk in _TIP_BY_NORM:
            return _TIP_BY_NORM[nk]
    return ""


def lookup_quest_summary(quest_key: str, *, title_ko: str = "", title_en: str = "") -> str:
    """Return concise quest location/objective summary (`summary_ko`) if known, else ``''``."""
    if quest_key in _SUMMARY_BY_NORM:
        return _SUMMARY_BY_NORM[quest_key]
    for cand in (quest_key, title_ko, title_en):
        if not cand:
            continue
        nk = _extract_bare_quest_title(cand.split("(", 1)[0])
        if nk and nk in _SUMMARY_BY_NORM:
            return _SUMMARY_BY_NORM[nk]
    return ""


def identify_map_id_from_text(text: str, store=None) -> str | None:
    """Resolve OCR text from the map title banner into a canonical map_id (bilingual & dictionary aware)."""
    raw = (text or "").strip()
    if not raw:
        return None
    if store is not None and hasattr(store, "db"):
        cid, _src = resolve_canonical_entity(store.db, "place", raw)
        if cid in EXPEDITION_MAPS:
            return cid
        place_idx = load_entity_alias_index(store.db, "place")
        ko_p0, en_p0, closed0 = split_bilingual_smart(raw)
        for cand_p in ((en_p0 if closed0 else None), ko_p0, raw):
            if not cand_p:
                continue
            hits = place_idx.get(compact_lookup_key(cand_p), set())
            direct_mids = {h for h in hits if h in EXPEDITION_MAPS}
            if len(direct_mids) == 1:
                return next(iter(direct_mids))
    ko_part, en_part, is_closed = split_bilingual_smart(raw)
    query_parts = [
        norm(p).replace(" ", "")
        for p in ((en_part if is_closed else None), ko_part, raw)
        if p and len(norm(p).replace(" ", "")) >= 2
    ]
    if not query_parts:
        return None
    for q in query_parts:
        for mid, info in EXPEDITION_MAPS.items():
            for alias in info.aliases:
                ac = norm(alias).replace(" ", "")
                if ac and ((len(q) >= 3 and q in ac) or ac in q):
                    return mid
    from difflib import SequenceMatcher

    best_id = None
    best_score = 0.0
    for q in query_parts:
        if len(q) < 3:
            continue
        for mid, info in EXPEDITION_MAPS.items():
            for alias in info.aliases:
                ac = norm(alias).replace(" ", "")
                sc = SequenceMatcher(None, q, ac).ratio()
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


def _extract_bare_quest_title(qkey: str) -> str:
    raw = str(qkey or "").strip()
    if "]" in raw:
        raw = raw.split("]", 1)[1].strip()
    if "·" in raw:
        raw = raw.rsplit("·", 1)[1].strip()
    return norm(raw).replace(" ", "")


def _match_active_pin(pin: QuestMapPin, active_keys: set[str], qnames: QuestNames) -> str | None:
    """Check whether `pin` corresponds to any currently active quest in `active_keys` (Main, Daily, Weekly, Monthly, or Explore)."""
    if pin.quest_id in active_keys:
        return pin.quest_id
    base_titles = [
        p.strip()
        for p in pin.title_ko.split("(")[0].split("·")
        if p.strip()
    ]
    for al in pin.aliases:
        al_s = al.split("(")[0].strip()
        if al_s and al_s not in base_titles:
            base_titles.append(al_s)
    base_norms = [norm(bt).replace(" ", "") for bt in base_titles if norm(bt).replace(" ", "")]
    t_en_c = norm(pin.title_en).replace(" ", "")
    for akey in active_keys:
        ak_bare = _extract_bare_quest_title(akey)
        ak_full = norm(akey).replace(" ", "")
        for bc in base_norms:
            if bc == ak_bare:
                return akey
            if len(bc) >= 4 and (bc in ak_bare or (len(ak_bare) >= 4 and ak_bare in bc)):
                return akey
            if len(bc) >= 4 and bc in ak_full and "·" not in akey:
                return akey
        if akey in qnames.links:
            t = qnames.titles[qnames.links[akey]]
            if norm(t.get("en", "")).replace(" ", "") == t_en_c and t_en_c:
                return akey
            t_ko_c = norm(t.get("ko", "")).replace(" ", "")
            if t_ko_c and t_ko_c in base_norms:
                return akey
            for tal in t.get("aliases", ()):
                tal_c = norm(tal).replace(" ", "")
                if tal_c and tal_c in base_norms:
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

    pin_override_xy: dict[str, tuple[float, float, str]] = {}
    quest_override_xy: dict[str, tuple[float, float, str]] = {}
    known_map_qids = {p.quest_id for p in QUEST_MAP_PINS if p.map_id == map_id}
    known_map_pin_ids = {p.pin_id for p in QUEST_MAP_PINS if p.map_id == map_id}
    pins_by_qid_on_map: dict[str, list[QuestMapPin]] = {}
    for _mp in QUEST_MAP_PINS:
        if _mp.map_id == map_id:
            pins_by_qid_on_map.setdefault(_mp.quest_id, []).append(_mp)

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
        bm_lbl = (r["label"] or "").strip()
        if bm_qid in known_map_pin_ids:
            pin_override_xy[bm_qid] = (nx, ny, bm_lbl)
            base_qid = bm_qid.split(":", 1)[1].rsplit("#", 1)[0] if (":" in bm_qid and "#" in bm_qid) else bm_qid
            if base_qid in suppressed_keys and base_qid not in active_keys:
                continue
            continue
        if bm_qid:
            # Legacy quest-level override: if quest has multiple pins on this map, match by label or first pin only
            cand_pins = pins_by_qid_on_map.get(bm_qid, [])
            if len(cand_pins) > 1:
                matched_sub = next(
                    (cp for cp in cand_pins if bm_lbl and (cp.title_ko == bm_lbl or cp.landmark_ko == bm_lbl)),
                    cand_pins[0],
                )
                pin_override_xy[matched_sub.pin_id] = (nx, ny, bm_lbl)
            else:
                quest_override_xy[bm_qid] = (nx, ny, bm_lbl)
            if bm_qid in suppressed_keys and bm_qid not in active_keys:
                continue
        if not bm_qid or bm_qid not in known_map_qids:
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
                    pin_id=f"bookmark:{r['bookmark_id']}",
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
        # Repeatable Daily/Weekly/Monthly pins only appear when actually active (never cluttering reference view)
        if matched_key is None and pin.cadence in ("일간", "주간", "월간"):
            continue

        is_act = matched_key is not None
        q_state = journal[eff_qid]["state"] if eff_qid in journal else "reference_candidate"
        eff_cad = (
            journal[eff_qid].get("cadence")
            if (eff_qid in journal and journal[eff_qid].get("cadence") not in (None, "", "미분류"))
            else pin.cadence
        ) or pin.cadence
        stock_lines = _quest_stock_lines(store, eff_qid, journal)

        cinfo = chain_meta.get(eff_qid) or chain_meta.get(pin.quest_id)
        chain_lbl = (
            f"{cinfo['chain_group_label']} #{cinfo['chain_order']}/{cinfo['chain_total']}"
            if cinfo
            else (f"{eff_cad} 의뢰" if eff_cad in ("일간", "주간", "월간") else "")
        )
        pin_nx, pin_ny = pin.nx, pin.ny
        pin_prec = pin.precision
        pin_lm_ko = pin.landmark_ko
        pin_src = pin.source_note
        override = (
            pin_override_xy.get(pin.pin_id)
            or quest_override_xy.get(eff_qid)
            or quest_override_xy.get(pin.quest_id)
        )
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
            cadence=str(eff_cad or ""),
            pin_id=pin.pin_id,
            tip_ko=pin.tip_ko or lookup_quest_tip(eff_qid, title_ko=pin.title_ko, title_en=pin.title_en),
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
