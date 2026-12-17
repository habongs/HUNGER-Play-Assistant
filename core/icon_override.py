"""1-click icon template inspection, unlearning (forget), and misrecognition reassignment.

Lets the user fix any rare icon misrecognition in 1 click from the Web Companion
without editing SQLite manually or wiping their entire learned template library.
"""

from __future__ import annotations

import json
from typing import Any

from slot_scan import ICONS as LEGACY_ICONS_KEY, decode_icons
from tooltip_icons import TOOLTIPS as LEGACY_TOOLTIPS_KEY

TEMPLATES_V2_KEY = "vision_v2.templates.v1"
WIDE_TEMPLATES_V2_KEY = "vision_v2.wide_templates.v1"


def _encode_icons(mapping: dict[bytes, str]) -> str:
    return json.dumps({k.hex(): v for k, v in mapping.items()}, separators=(",", ":"))


def _load_json_list(raw: str) -> list[dict[str, Any]]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return [x for x in parsed if isinstance(x, dict)] if isinstance(parsed, list) else []
    except Exception:
        return []


def get_item_template_stats(store, item_id: str | None = None) -> dict[str, Any]:
    """Return learned template counts globally and (optionally) for a specific ``item_id``."""
    sq_list = _load_json_list(store.get(TEMPLATES_V2_KEY, "[]"))
    wide_list = _load_json_list(store.get(WIDE_TEMPLATES_V2_KEY, "[]"))
    tip_map = decode_icons(store.get(LEGACY_TOOLTIPS_KEY, "{}"))
    conf_map = decode_icons(store.get(LEGACY_ICONS_KEY, "{}"))

    out: dict[str, Any] = {
        "total_square_templates": len(sq_list),
        "total_wide_templates": len(wide_list),
        "total_tooltip_75": sum(1 for v in tip_map.values() if v),
        "total_confirmed_75": sum(1 for v in conf_map.values() if v),
        "unique_items_learned": len(
            {str(e.get("id")) for e in sq_list if e.get("id")}
            | {str(e.get("id")) for e in wide_list if e.get("id")}
            | {str(v) for v in tip_map.values() if v}
            | {str(v) for v in conf_map.values() if v}
        ),
    }
    if item_id is not None:
        iid = str(item_id)
        out["item"] = {
            "item_id": iid,
            "square_templates": sum(1 for e in sq_list if e.get("id") == iid),
            "wide_templates": sum(1 for e in wide_list if e.get("id") == iid),
            "tooltip_75": sum(1 for v in tip_map.values() if v == iid),
            "confirmed_75": sum(1 for v in conf_map.values() if v == iid),
        }
    return out


def forget_item_templates(store, item_id: str, *, include_confirmed: bool = False) -> dict[str, Any]:
    """Remove learned templates for ``item_id`` so hovering it once cleanly re-learns it."""
    iid = (item_id or "").strip()
    if not iid:
        raise ValueError("item_id가 필요합니다.")

    sq_list = _load_json_list(store.get(TEMPLATES_V2_KEY, "[]"))
    wide_list = _load_json_list(store.get(WIDE_TEMPLATES_V2_KEY, "[]"))
    tip_map = decode_icons(store.get(LEGACY_TOOLTIPS_KEY, "{}"))
    conf_map = decode_icons(store.get(LEGACY_ICONS_KEY, "{}"))

    new_sq = [e for e in sq_list if e.get("id") != iid]
    new_wide = [e for e in wide_list if e.get("id") != iid]
    new_tip = {k: v for k, v in tip_map.items() if v != iid}
    removed_sq = len(sq_list) - len(new_sq)
    removed_wide = len(wide_list) - len(new_wide)
    removed_tip = len(tip_map) - len(new_tip)
    removed_conf = 0

    with store.db:
        if removed_sq:
            store.set(TEMPLATES_V2_KEY, json.dumps(new_sq, separators=(",", ":")))
        if removed_wide:
            store.set(WIDE_TEMPLATES_V2_KEY, json.dumps(new_wide, separators=(",", ":")))
        if removed_tip:
            store.set(LEGACY_TOOLTIPS_KEY, _encode_icons(new_tip))
        if include_confirmed:
            new_conf = {k: v for k, v in conf_map.items() if v != iid}
            removed_conf = len(conf_map) - len(new_conf)
            if removed_conf:
                store.set(LEGACY_ICONS_KEY, _encode_icons(new_conf))
        total_removed = removed_sq + removed_wide + removed_tip + removed_conf
        if total_removed:
            store.db.execute(
                "INSERT INTO history(kind, detail) VALUES(?, ?)",
                ("icon_forget", json.dumps({"item_id": iid, "removed": total_removed}, ensure_ascii=False)),
            )

    store.invalidate_caches()
    return {
        "ok": True,
        "item_id": iid,
        "removed_square": removed_sq,
        "removed_wide": removed_wide,
        "removed_tooltip_75": removed_tip,
        "removed_confirmed_75": removed_conf,
        "total_removed": total_removed,
    }


def reassign_item_templates(store, from_item_id: str, to_item_id: str) -> dict[str, Any]:
    """1-click misrecognition correction: move learned templates from ``from_item_id`` to ``to_item_id``."""
    src = (from_item_id or "").strip()
    dst = (to_item_id or "").strip()
    if not src or not dst or src == dst:
        raise ValueError("서로 다른 원본 item_id와 대상 item_id가 필요합니다.")

    target_row = store.db.execute("SELECT id, ko FROM items WHERE id=? AND active=1", (dst,)).fetchone()
    if target_row is None:
        raise KeyError(f"대상 아이템을 찾을 수 없습니다: {dst}")

    sq_list = _load_json_list(store.get(TEMPLATES_V2_KEY, "[]"))
    wide_list = _load_json_list(store.get(WIDE_TEMPLATES_V2_KEY, "[]"))
    tip_map = decode_icons(store.get(LEGACY_TOOLTIPS_KEY, "{}"))

    moved_sq = 0
    for e in sq_list:
        if e.get("id") == src:
            e["id"] = dst
            moved_sq += 1

    moved_wide = 0
    for e in wide_list:
        if e.get("id") == src:
            e["id"] = dst
            moved_wide += 1

    moved_tip = 0
    for k in list(tip_map.keys()):
        if tip_map[k] == src:
            tip_map[k] = dst
            moved_tip += 1

    total_moved = moved_sq + moved_wide + moved_tip
    with store.db:
        if moved_sq:
            store.set(TEMPLATES_V2_KEY, json.dumps(sq_list, separators=(",", ":")))
        if moved_wide:
            store.set(WIDE_TEMPLATES_V2_KEY, json.dumps(wide_list, separators=(",", ":")))
        if moved_tip:
            store.set(LEGACY_TOOLTIPS_KEY, _encode_icons(tip_map))
        if total_moved:
            store.db.execute(
                "INSERT INTO history(kind, detail) VALUES(?, ?)",
                ("icon_reassign", json.dumps({"from": src, "to": dst, "moved": total_moved}, ensure_ascii=False)),
            )

    store.invalidate_caches()
    return {
        "ok": True,
        "from_item_id": src,
        "to_item_id": dst,
        "to_name_ko": str(target_row["ko"]),
        "moved_square": moved_sq,
        "moved_wide": moved_wide,
        "moved_tooltip_75": moved_tip,
        "total_moved": total_moved,
    }
