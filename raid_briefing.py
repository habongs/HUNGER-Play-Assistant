"""Pre-Raid Tactical Briefing engine for HUNGER expedition maps (v0.9.0).

Aggregates the active character's live quest state (excluding completed and
chain-superseded prerequisites), map landmarks, required dungeon/room keys
(cross-checked against personal stash/bag), and collectible item shortages into
a 1-glance pre-raid card per expedition map.

Strictly local, read-only, non-combat, zero external calls.
"""

from __future__ import annotations

from typing import Any

from quest_map_guide import EXPEDITION_MAPS, resolve_map_quest_pins
from recommendation import evaluate_item


# Verified key hints per (quest_id, map_id) — matched against active items by English keyword.
QUEST_KEY_HINTS: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {
    ("[메인] 피로 · 옛 시대의 보존물", "sarlat_farm"): (
        ("Undercroft Key", "지하 납골당(Undercroft) 동굴 입구 열쇠"),
    ),
    ("[메인] 루이 · 마지막 포로", "jacques_bridge"): (
        ("Jacques Folly", "자크 폴리(Jacques Folly) 지하 던전 열쇠"),
    ),
    ("[메인] 피로 · 실험 기록", "jacques_bridge"): (
        ("Jacques Folly", "자크 폴리(Jacques Folly) 던전 진입 열쇠"),
    ),
    ("[메인] 피로 · 자각몽", "jacques_bridge"): (
        ("Jacques Folly", "자크 폴리(Jacques Folly) 던전 진입 열쇠"),
    ),
    ("[메인] 엘루아즈 · 시나이산에서 내려와", "sarlat_farm"): (
        ("Silver Key", "가르니에 풍차 꼭대기 서적 방 잠금"),
        ("Bronze Key", "가르니에 농장 서적 방 잠금"),
    ),
}

MAP_ORDER: tuple[str, ...] = ("jacques_bridge", "sarlat_farm", "sombre_forest")


def _lookup_key_status(store, en_keyword: str, purpose: str) -> dict[str, Any]:
    """Check whether the active character owns a matching key in stash/bag."""
    kw = en_keyword.lower()
    row = store.db.execute(
        """SELECT id, ko, en FROM items
           WHERE active=1 AND (LOWER(en) LIKE ? OR LOWER(category)='keys' AND LOWER(en) LIKE ?)
           ORDER BY CASE WHEN LOWER(category)='keys' THEN 0 ELSE 1 END, LENGTH(en)
           LIMIT 1""",
        (f"%{kw}%", f"%{kw}%"),
    ).fetchone()
    if row is None:
        return {
            "item_id": None,
            "name_ko": en_keyword,
            "name_en": en_keyword,
            "purpose": purpose,
            "stash_qty": None,
            "bag_qty": None,
            "ready": False,
        }
    dec = evaluate_item(store, row["id"])
    owned = (dec.stash_qty or 0) + (dec.bag_qty or 0)
    return {
        "item_id": row["id"],
        "name_ko": dec.name_ko,
        "name_en": dec.name_en,
        "purpose": purpose,
        "stash_qty": dec.stash_qty,
        "bag_qty": dec.bag_qty,
        "ready": owned > 0,
    }


def build_raid_briefing(store) -> dict[str, Any]:
    """Build per-map pre-raid tactical briefing and recommend the highest-value next expedition."""
    if hasattr(store, "sync_external_changes"):
        store.sync_external_changes()

    journal = store.planner.journal()
    maps_out: list[dict[str, Any]] = []

    for mid in MAP_ORDER:
        info = EXPEDITION_MAPS[mid]
        pins, _others = resolve_map_quest_pins(store, mid, include_reference_when_empty=False)
        active_pins = [p for p in pins if p.is_active and p.status != "user_bookmark"]

        seen_qids: list[str] = []
        quest_cards: list[dict[str, Any]] = []
        needed_items_map: dict[str, dict[str, Any]] = {}
        keys_seen: set[str] = set()
        key_checks: list[dict[str, Any]] = []

        for p in active_pins:
            quest_cards.append(
                {
                    "quest_id": p.quest_id,
                    "title_ko": p.title_ko,
                    "title_en": p.title_en,
                    "giver": p.giver,
                    "chain_label": p.chain_label,
                    "landmark_ko": p.landmark_ko,
                    "precision": p.precision,
                    "nx": p.nx,
                    "ny": p.ny,
                    "summary_ko": p.summary_ko,
                    "stock_lines": list(p.stock_lines),
                }
            )
            if p.quest_id in seen_qids:
                continue
            seen_qids.append(p.quest_id)

            # Check required keys for this quest on this map
            for kw, purpose in QUEST_KEY_HINTS.get((p.quest_id, mid), ()):
                if kw not in keys_seen:
                    keys_seen.add(kw)
                    key_checks.append(_lookup_key_status(store, kw, purpose))

            # Collect needed items for this quest
            q = journal.get(p.quest_id)
            if q and q.get("requirements"):
                for iid, req in q["requirements"].items():
                    if iid in needed_items_map:
                        continue
                    try:
                        dec = evaluate_item(store, iid)
                    except Exception:
                        continue
                    needed_items_map[iid] = {
                        "item_id": iid,
                        "name_ko": dec.name_ko,
                        "required_qty": req.get("qty"),
                        "stash_qty": dec.stash_qty,
                        "bag_qty": dec.bag_qty,
                        "additional_needed": dec.additional_needed,
                        "badge": dec.badge,
                        "kind": dec.kind,
                    }

        unique_active_quests = len(seen_qids)
        shortage_items = [
            it for it in needed_items_map.values()
            if it["additional_needed"] is None or it["additional_needed"] > 0
        ]
        maps_out.append(
            {
                "map_id": mid,
                "name_ko": info.name_ko,
                "name_en": info.name_en,
                "active_quest_count": unique_active_quests,
                "pin_count": len(active_pins),
                "quests": quest_cards,
                "keys": key_checks,
                "items_to_loot": list(needed_items_map.values()),
                "shortage_count": len(shortage_items),
            }
        )

    # Pick recommended next expedition map: most active quests -> most shortage items -> map order
    best = max(
        maps_out,
        key=lambda m: (m["active_quest_count"], m["shortage_count"], -MAP_ORDER.index(m["map_id"])),
    )
    if best["active_quest_count"] > 0:
        missing_keys = [k["name_ko"] for k in best["keys"] if not k["ready"]]
        key_note = (
            f" (필요 열쇠 미확인: {', '.join(missing_keys)})"
            if missing_keys
            else (" (필요 열쇠 보유 확인)" if best["keys"] else "")
        )
        rec_reason = (
            f"{best['name_ko']}에 진행 중인 퀘스트 {best['active_quest_count']}건이 모여 있어 "
            f"한 번의 원정으로 가장 많은 목표를 동시 처리할 수 있습니다.{key_note}"
        )
    else:
        rec_reason = (
            "현재 활성화된 원정 퀘스트가 없습니다. 인게임 일지/추적기에서 F9를 눌러 "
            "진행 중인 퀘스트를 먼저 동기화해 주세요."
        )

    return {
        "recommended_map_id": best["map_id"],
        "recommended_map_name": best["name_ko"],
        "recommended_reason": rec_reason,
        "total_active_map_quests": sum(m["active_quest_count"] for m in maps_out),
        "maps": maps_out,
    }
