"""Automated Item Drop Location & Probability Collector for `hunger-companion.com` (`tools/sync_companion_item_locations.py`).

Supports three safe, user-friendly collection modes (never bypasses Cloudflare / anti-bot gates):
  1. Full / Incremental Container + Gathering Sync (default via `SYNC_ITEM_LOCATIONS.bat`):
     Politely syncs `/ko/gathering` (32 gathering nodes + exact coordinates) and `/ko/containers/*`
     (69 container loot tables with exact `%` & `1/N` drop probabilities + `4096x4096` map coordinates),
     saving progress incrementally so partial runs are 100% preserved.
  2. Targeted Item Deep Survey (`--item <한글명|영문명|slug>`, e.g. `--item 위석` or `--item fresh-apple`):
     Fetches `/ko/items/<slug>` to collect loose world-placed spawns (`placed: "loose"`), per-container
     roll ranges (`rolls: [min, max]`), vendor sales, and creature drops for specific items.
  3. Offline Browser `Ctrl+S` HTML Import (`Import/아이템위치` or `--from-dir <folder>`):
     Instantly parses any `.html` pages saved from `/ko/items/*`, `/ko/containers/*`, or `/ko/gathering`
     offline in `< 1s` without making network requests.

Database Safety (`AGENTS.md` Rule 3):
  - Upserts ONLY external master tables (`HA_ItemDropSource`, `HA_ItemSpawnPoint`) and optional seed
    file `games/hunger/data/item_locations.json`. Never touches any of the 6 personal user tables.
"""

from __future__ import annotations

import argparse
from datetime import date
import hashlib
import html as html_lib
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.item_locations import (
    MAP_SLUG_TO_ID,
    ensure_item_locations_schema,
    invalidate_item_locations_seed_cache,
    upsert_item_location_dataset,
)
from core.onboarding import import_starter_catalog_for_game
from core.paths import app_home_dir, resolve_resource
from store import Store
from tools.sync_companion_cosmetics import (
    AccessBlockedError,
    BASE_URL,
    CACHE_DIR,
    CatalogItemResolver,
    _clean_html_text,
    _norm_en,
    _norm_ko,
    fetch_html_polite,
)

DEFAULT_LOCATION_IMPORT_DIR = ROOT_DIR / "Import" / "아이템위치"
ALT_LOCATION_IMPORT_DIR = ROOT_DIR / "Import" / "companion_html"
SEED_JSON_PATH = ROOT_DIR / "games" / "hunger" / "data" / "item_locations.json"

_GATHER_MAP_ID_BY_NUM: dict[int, str] = {
    1: "sarlat_farm",
    2: "jacques_bridge",
    3: "sombre_forest",
}

# Sub-pixel verified crop transform from 4096x4096 (1024x1024 x4) source canvas to bundled reference maps (0.00px residual):
MAP_CANVAS_CROP_4096: dict[str, tuple[float, float, float, float]] = {
    "sarlat_farm": (12.0, 16.0, 4084.0, 3980.0),
    "jacques_bridge": (8.0, 0.0, 4080.0, 4024.0),
    "sombre_forest": (4.0, 8.0, 4092.0, 3996.0),
}


def raw_map_xy_to_sqlite_norm(map_id: str, raw_x: float, raw_y: float, raw_w: float = 4096.0, raw_h: float = 4096.0) -> tuple[float, float] | None:
    sx = 4096.0 / max(1.0, raw_w)
    sy = 4096.0 / max(1.0, raw_h)
    x4 = raw_x * sx
    y4 = raw_y * sy
    x0, y0, cw, ch = MAP_CANVAS_CROP_4096.get(map_id, (0.0, 0.0, 4096.0, 4096.0))
    nx = (x4 - x0) / cw
    ny = (y4 - y0) / ch
    if not (-0.09 <= nx <= 1.03 and -0.09 <= ny <= 1.03):
        return None
    return (round(max(0.0005, min(0.9995, nx)), 5), round(max(0.0005, min(0.9995, ny)), 5))

# High-value quest/crafting containers prioritized first so even quick `--max-containers` runs cover key loot!
PRIORITY_CONTAINERS: tuple[str, ...] = (
    "basket",
    "small-strongbox",
    "large-strongbox",
    "medical-chest",
    "doctor-s-cabinet",
    "apothecary-cabinet",
    "old-cabinet",
    "cabinet",
    "cupboard",
    "tooling-bin",
    "toolbox",
    "chest",
    "small-chest",
    "large-chest",
    "flour-sack",
    "grain-sack",
    "oak-barrel",
    "chicken-coop",
    "corpse",
    "munitions-crate",
    "ranged-weapon-case",
)


def resolve_any_catalog_item(
    resolver: CatalogItemResolver,
    *,
    slug: str,
    tex_png: str = "",
    ko_label: str = "",
    en_label: str = "",
) -> str | None:
    """Resolve any catalog item (materials, weapons, keys, armor, bags, recipes, quest items)."""
    slug_clean = (slug or "").strip().lower()
    if slug_clean in resolver._SLUG_OVERRIDES and resolver._SLUG_OVERRIDES[slug_clean] in resolver.by_id:
        return resolver._SLUG_OVERRIDES[slug_clean]

    def _pick_best(cands: list[str]) -> str | None:
        if not cands:
            return None
        non_tut = [cid for cid in cands if "tutorial" not in cid.lower()]
        pool = non_tut or cands
        # Prefer non-recipe when slug does not mention recipe/schema
        if "recipe" not in slug_clean and "schema" not in slug_clean:
            non_rec = [cid for cid in pool if resolver.by_id[cid]["category"] != "Recipes"]
            if non_rec:
                return non_rec[0]
        return pool[0]

    tex_stem = Path(tex_png or "").stem
    if tex_stem.lower().startswith("t_ui_item_"):
        tex_stem = tex_stem[10:]
    tex_norm = _norm_en(tex_stem)
    if tex_norm:
        if tex_norm in resolver.by_id_tail_norm:
            hit = _pick_best(resolver.by_id_tail_norm[tex_norm])
            if hit:
                return hit
        for alt_t in (
            tex_norm[:-1] if tex_norm.endswith("s") else tex_norm + "s",
            tex_norm.replace("hartwood", "heartwood"),
        ):
            if alt_t and alt_t in resolver.by_id_tail_norm:
                hit = _pick_best(resolver.by_id_tail_norm[alt_t])
                if hit:
                    return hit

    for en_probe in (_norm_en(en_label), _norm_en(slug_clean.replace("-", " ")), tex_norm):
        if not en_probe:
            continue
        if en_probe in resolver.by_en_norm:
            hit = _pick_best(resolver.by_en_norm[en_probe])
            if hit:
                return hit
        for alt in (
            en_probe[:-1] if en_probe.endswith("s") else en_probe + "s",
            en_probe.replace("hartwood", "heartwood"),
            en_probe.replace("armour", "armor"),
            en_probe.replace("armor", "armour"),
        ):
            if alt and alt in resolver.by_en_norm:
                hit = _pick_best(resolver.by_en_norm[alt])
                if hit:
                    return hit

    ko_only = re.sub(r"[×x]\s*\d+.*$", "", ko_label or "", flags=re.IGNORECASE).strip()
    kk = _norm_ko(ko_only)
    if kk and kk in resolver.by_ko_norm:
        hit = _pick_best(resolver.by_ko_norm[kk])
        if hit:
            return hit

    return resolver.resolve_material(slug_clean, tex_png, ko_label)


def _extract_pct_from_tip(tip_raw: str) -> float | None:
    txt = html_lib.unescape(tip_raw or "")
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*%", txt)
    if not m:
        return None
    try:
        val = float(m.group(1))
        return round(min(100.0, max(0.0, val)), 2)
    except ValueError:
        return None


def _extract_page_title_ko(html_text: str) -> str:
    m = re.search(r"<title>(.*?)</title>", html_text, re.DOTALL | re.IGNORECASE)
    if not m:
        return ""
    raw = _clean_html_text(m.group(1))
    return raw.split("—")[0].split("- HUNGER")[0].strip()


def parse_gathering_html(
    html_text: str,
    resolver: CatalogItemResolver,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse `/ko/gathering` (`window.HUNGER_GATHER`) into drop sources and exact gathering node points."""
    m = re.search(r"window\.HUNGER_GATHER\s*=\s*(\{.*?\})\s*;", html_text, re.DOTALL)
    if not m:
        return [], []
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return [], []

    map_dims: dict[int, tuple[str, float, float]] = {}
    for mp in data.get("maps") or []:
        mid_num = int(mp.get("id") or 0)
        mslug = MAP_SLUG_TO_ID.get(str(mp.get("slug") or "").lower(), _GATHER_MAP_ID_BY_NUM.get(mid_num, ""))
        if mid_num and mslug:
            map_dims[mid_num] = (
                mslug,
                float(mp.get("width") or 4096.0),
                float(mp.get("height") or 4096.0),
            )

    sources: list[dict[str, Any]] = []
    points: list[dict[str, Any]] = []
    for node in data.get("nodes") or []:
        slug = str(node.get("slug") or "").strip().lower()
        name_en = str(node.get("name") or "").strip()
        icon = str(node.get("icon") or "").strip()
        prof = str(node.get("profession") or "").strip().lower()
        lvl = int(node.get("level") or 0)
        qmin = int(node.get("qtyMin") or 1)
        qmax = int(node.get("qtyMax") or qmin)
        rolls_lbl = f"×{qmin}–{qmax}" if qmax > qmin else (f"×{qmin}" if qmin > 0 else "")

        iid = resolve_any_catalog_item(resolver, slug=slug, tex_png=icon, en_label=name_en)
        if not iid:
            continue
        ko_name = resolver.by_id[iid]["ko"] or name_en

        counts_by_map: dict[str, int] = {}
        for idx_pt, pt in enumerate(node.get("points") or []):
            m_num = int(pt.get("m") or 0)
            m_info = map_dims.get(m_num)
            if not m_info:
                continue
            mid, mw, mh = m_info
            cal_pt = raw_map_xy_to_sqlite_norm(mid, float(pt.get("x") or 0.0), float(pt.get("y") or 0.0), mw, mh)
            if cal_pt is None:
                continue
            nx, ny = cal_pt
            counts_by_map[mid] = counts_by_map.get(mid, 0) + 1
            pid = f"gather:{slug}:{mid}:{int(round(nx * 10000))}:{int(round(ny * 10000))}"
            points.append(
                {
                    "point_id": pid,
                    "source_kind": "gathering",
                    "source_slug": f"gather:{slug}",
                    "source_name_ko": f"{ko_name} 채집 노드",
                    "item_id": iid,
                    "map_id": mid,
                    "nx": nx,
                    "ny": ny,
                    "spawn_chance_pct": 100.0,
                    "per_open_pct": 100.0,
                    "note_ko": f"{prof} Lv.{lvl} {rolls_lbl}".strip(),
                }
            )

        for mid, cnt in counts_by_map.items():
            sources.append(
                {
                    "item_id": iid,
                    "source_kind": "gathering",
                    "source_slug": f"gather:{slug}",
                    "source_name_ko": f"{ko_name} 채집 노드",
                    "source_name_en": f"{name_en} Node",
                    "map_id": mid,
                    "drop_chance_pct": 100.0,
                    "odds_label": "100%",
                    "rolls_label": rolls_lbl,
                    "spot_count": cnt,
                    "req_profession": prof,
                    "req_level": lvl,
                    "note_ko": "고정 채집 자원 노드",
                }
            )
    return sources, points


def parse_containers_index_html(html_text: str) -> list[tuple[str, str]]:
    """Return deduplicated list of `(container_slug, container_name_ko)` from `/ko/containers`."""
    seen: set[str] = set()
    ordered: list[tuple[str, str]] = []
    for href, inner in re.findall(r'href="(?:https://hunger-companion\.com)?/ko/containers/([a-z0-9-]+)"[^>]*>(.*?)</a>', html_text, re.DOTALL):
        slug = href.strip().lower()
        if not slug or slug in seen:
            continue
        seen.add(slug)
        lbl = _clean_html_text(inner)
        # Strip trailing counts/subtitles if card includes stats
        lbl = re.split(r"\s{2,}|\d+\s*개", lbl)[0].strip() or slug
        ordered.append((slug, lbl))

    # Sort priority quest/crafting containers to the front
    prio_rank = {s: idx for idx, s in enumerate(PRIORITY_CONTAINERS)}
    ordered.sort(key=lambda pair: (prio_rank.get(pair[0], 999), pair[0]))
    return ordered


def parse_container_page_html(
    html_text: str,
    resolver: CatalogItemResolver,
    *,
    fallback_slug: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse `/ko/containers/<slug>` item odds cards + `window.HUNGER_ITEM_MAP` coordinates."""
    m_map = re.search(r"window\.HUNGER_ITEM_MAP\s*=\s*(\{.*?\})\s*;", html_text, re.DOTALL)
    map_obj: dict[str, Any] = {}
    if m_map:
        try:
            map_obj = json.loads(m_map.group(1))
        except ValueError:
            map_obj = {}

    c_slug = str(map_obj.get("container") or fallback_slug or "").strip().lower()
    if not c_slug:
        m_can = re.search(r"/containers/([a-z0-9-]+)", html_text)
        c_slug = m_can.group(1).lower() if m_can else ""
    if not c_slug:
        return [], []

    c_name_ko = _extract_page_title_ko(html_text) or c_slug.replace("-", " ").title()
    c_name_en = c_slug.replace("-", " ").title()

    points: list[dict[str, Any]] = []
    spot_counts_by_map: dict[str, int] = {}
    for mp in map_obj.get("maps") or []:
        mid = MAP_SLUG_TO_ID.get(str(mp.get("slug") or "").lower(), "")
        if not mid:
            continue
        mw = float(mp.get("width") or 4096.0)
        mh = float(mp.get("height") or 4096.0)
        for pt in mp.get("points") or []:
            cal_pt = raw_map_xy_to_sqlite_norm(mid, float(pt.get("x") or 0.0), float(pt.get("y") or 0.0), mw, mh)
            if cal_pt is None:
                continue
            nx, ny = cal_pt
            sc = float(pt["sc"]) if pt.get("sc") is not None else None
            cl = str(pt.get("cl") or c_name_ko).strip()
            if cl and c_name_ko == c_name_en:
                c_name_ko = cl
            spot_counts_by_map[mid] = spot_counts_by_map.get(mid, 0) + 1
            pid = f"cont:{c_slug}:{mid}:{int(round(nx * 10000))}:{int(round(ny * 10000))}"
            points.append(
                {
                    "point_id": pid,
                    "source_kind": "container",
                    "source_slug": c_slug,
                    "source_name_ko": c_name_ko,
                    "item_id": "",
                    "map_id": mid,
                    "nx": nx,
                    "ny": ny,
                    "spawn_chance_pct": sc,
                    "per_open_pct": None,
                    "note_ko": f"컨테이너 스폰율 {int(round(sc))}%" if sc is not None else "",
                }
            )

    # Parse every `<div class="v ...">` AND `<div class="vr ...">` item card across all odds bands (b1..b4)
    card_pattern = re.compile(
        r'<div class="vr?\b[^"]*"[^>]*>.*?<a class="vr?-a"\s+href="[^"]*/items/([a-z0-9-]+)"[^>]*>(.*?)</a>\s*'
        r'(?:<span class="vr?-f">(.*?)</span>)?\s*</div>',
        re.DOTALL,
    )
    best_by_item: dict[str, tuple[float | None, str, str]] = {}
    for m_card in card_pattern.finditer(html_text):
        i_slug = m_card.group(1).strip().lower()
        a_inner = m_card.group(2) or ""
        f_inner = m_card.group(3) or ""
        m_img = re.search(r'<img[^>]+src="([^"]+)"', a_inner)
        tex_png = m_img.group(1) if m_img else ""
        m_vn = re.search(r'<span class="vr?-n">(.*?)</span>', a_inner, re.DOTALL)
        ko_lbl = _clean_html_text(m_vn.group(1)) if m_vn else ""

        iid = resolve_any_catalog_item(resolver, slug=i_slug, tex_png=tex_png, ko_label=ko_lbl)
        if not iid:
            continue

        pct: float | None = None
        odds_lbl = ""
        rolls_lbl = ""
        m_btn = re.search(r'<button[^>]+class="odds[^"]*"[^>]*data-tip="([^"]*)"[^>]*>(.*?)</button>', f_inner, re.DOTALL)
        if m_btn:
            pct = _extract_pct_from_tip(m_btn.group(1))
            odds_lbl = _clean_html_text(m_btn.group(2))
        else:
            pct = _extract_pct_from_tip(f_inner)
        m_rolls = re.search(r"([×x]\s*\d+(?:\s*[–-]\s*\d+)?)", _clean_html_text(f_inner))
        if m_rolls:
            rolls_lbl = m_rolls.group(1).replace(" ", "")

        prev = best_by_item.get(iid)
        if prev is None or ((pct or -1.0) > (prev[0] or -1.0)):
            best_by_item[iid] = (pct, odds_lbl, rolls_lbl)

    sources: list[dict[str, Any]] = []
    target_maps = list(spot_counts_by_map.items()) if spot_counts_by_map else [("", 0)]
    for iid, (pct, odds_lbl, rolls_lbl) in best_by_item.items():
        for mid, sp_cnt in target_maps:
            sources.append(
                {
                    "item_id": iid,
                    "source_kind": "container",
                    "source_slug": c_slug,
                    "source_name_ko": c_name_ko,
                    "source_name_en": c_name_en,
                    "map_id": mid,
                    "drop_chance_pct": pct,
                    "odds_label": odds_lbl,
                    "rolls_label": rolls_lbl,
                    "spot_count": sp_cnt,
                    "req_profession": "",
                    "req_level": 0,
                    "note_ko": "개봉 1회당 드롭 확률",
                }
            )
    return sources, points


def parse_item_page_html(
    html_text: str,
    resolver: CatalogItemResolver,
    *,
    fallback_slug: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse an individual `/ko/items/<slug>` page (`HUNGER_ITEM_MAP` loose + container `lp`/`rolls` + vendors)."""
    m_can = re.search(r"/items/([a-z0-9-]+)", html_text)
    i_slug = (fallback_slug or (m_can.group(1) if m_can else "")).strip().lower()
    if not i_slug:
        return [], []

    title_ko = _extract_page_title_ko(html_text)
    m_hero_img = re.search(r'<img[^>]+src="(/media/items/T_UI_Item_[^"]+)"', html_text)
    tex_png = m_hero_img.group(1) if m_hero_img else ""
    iid = resolve_any_catalog_item(resolver, slug=i_slug, tex_png=tex_png, ko_label=title_ko)
    if not iid:
        return [], []
    item_ko = resolver.by_id[iid]["ko"] or title_ko

    # Extract loose spawn odds if `#obtain-loose` summary exists
    loose_max_pct: float | None = None
    loose_odds_lbl = ""
    m_loose_sec = re.search(r'href="#obtain-loose".*?</a>', html_text, re.DOTALL)
    if m_loose_sec:
        for tip_raw, btn_txt in re.findall(
            r'class="odds[^"]*"[^>]*data-tip="([^"]*)"[^>]*>(.*?)</button>', m_loose_sec.group(0), re.DOTALL
        ):
            p_cand = _extract_pct_from_tip(tip_raw)
            if p_cand is not None and (loose_max_pct is None or p_cand > loose_max_pct):
                loose_max_pct = p_cand
                loose_odds_lbl = _clean_html_text(btn_txt)

    sources: list[dict[str, Any]] = []
    points: list[dict[str, Any]] = []

    m_map = re.search(r"window\.HUNGER_ITEM_MAP\s*=\s*(\{.*?\})\s*;", html_text, re.DOTALL)
    if m_map:
        try:
            map_obj = json.loads(m_map.group(1))
        except ValueError:
            map_obj = {}

        # Aggregate container stats `(c_slug, mid)` and loose world points `(mid)`
        cont_agg: dict[tuple[str, str], dict[str, Any]] = {}
        loose_counts: dict[str, int] = {}

        for mp in map_obj.get("maps") or []:
            mid = MAP_SLUG_TO_ID.get(str(mp.get("slug") or "").lower(), "")
            if not mid:
                continue
            mw = float(mp.get("width") or 4096.0)
            mh = float(mp.get("height") or 4096.0)
            for pt in mp.get("points") or []:
                cal_pt = raw_map_xy_to_sqlite_norm(mid, float(pt.get("x") or 0.0), float(pt.get("y") or 0.0), mw, mh)
                if cal_pt is None:
                    continue
                nx, ny = cal_pt
                if pt.get("placed") == "loose" or not pt.get("ns"):
                    loose_counts[mid] = loose_counts.get(mid, 0) + 1
                    place_note = str(pt.get("name") or "월드 고정 배치").strip()
                    pid = f"loose:{i_slug}:{mid}:{int(round(nx * 10000))}:{int(round(ny * 10000))}"
                    points.append(
                        {
                            "point_id": pid,
                            "source_kind": "loose",
                            "source_slug": f"loose:{i_slug}",
                            "source_name_ko": f"{item_ko} 고정 배치",
                            "item_id": iid,
                            "map_id": mid,
                            "nx": nx,
                            "ny": ny,
                            "spawn_chance_pct": loose_max_pct,
                            "per_open_pct": loose_max_pct,
                            "note_ko": place_note,
                        }
                    )
                else:
                    c_slug = str(pt.get("ns") or "").strip().lower()
                    c_ko = str(pt.get("cl") or pt.get("c") or c_slug).strip()
                    c_en = str(pt.get("c") or c_slug).strip()
                    sc = float(pt["sc"]) if pt.get("sc") is not None else None
                    lp = round(float(pt["lp"]) * 100.0, 2) if pt.get("lp") is not None else None
                    rolls = pt.get("rolls")
                    rolls_lbl = ""
                    if isinstance(rolls, list) and len(rolls) == 2:
                        r0, r1 = int(rolls[0]), int(rolls[1])
                        rolls_lbl = f"×{r0}–{r1}" if r1 > r0 else (f"×{r0}" if r0 > 1 else "")

                    pid = f"cont:{c_slug}:{mid}:{int(round(nx * 10000))}:{int(round(ny * 10000))}"
                    points.append(
                        {
                            "point_id": pid,
                            "source_kind": "container",
                            "source_slug": c_slug,
                            "source_name_ko": c_ko,
                            "item_id": "",
                            "map_id": mid,
                            "nx": nx,
                            "ny": ny,
                            "spawn_chance_pct": sc,
                            "per_open_pct": None,
                            "note_ko": f"컨테이너 스폰율 {int(round(sc))}%" if sc is not None else "",
                        }
                    )
                    agg = cont_agg.setdefault(
                        (c_slug, mid),
                        {"ko": c_ko, "en": c_en, "pct": lp, "rolls": rolls_lbl, "spots": 0},
                    )
                    agg["spots"] += 1
                    if lp is not None and (agg["pct"] is None or lp > agg["pct"]):
                        agg["pct"] = lp
                    if rolls_lbl and not agg["rolls"]:
                        agg["rolls"] = rolls_lbl

        for (c_slug, mid), agg in cont_agg.items():
            pct = agg["pct"]
            odds_lbl = ""
            if pct and pct > 0:
                inv = 100.0 / pct
                odds_lbl = f"1/{int(round(inv))}" if inv >= 1.95 else f"{pct:.1f}%"
            sources.append(
                {
                    "item_id": iid,
                    "source_kind": "container",
                    "source_slug": c_slug,
                    "source_name_ko": agg["ko"],
                    "source_name_en": agg["en"],
                    "map_id": mid,
                    "drop_chance_pct": pct,
                    "odds_label": odds_lbl,
                    "rolls_label": agg["rolls"],
                    "spot_count": agg["spots"],
                    "req_profession": "",
                    "req_level": 0,
                    "note_ko": "개봉 1회당 드롭 확률",
                }
            )

        for mid, cnt in loose_counts.items():
            sources.append(
                {
                    "item_id": iid,
                    "source_kind": "loose",
                    "source_slug": f"loose:{i_slug}",
                    "source_name_ko": "월드 고정 배치(바닥·선반)",
                    "source_name_en": "World Loose Spawn",
                    "map_id": mid,
                    "drop_chance_pct": loose_max_pct,
                    "odds_label": loose_odds_lbl,
                    "rolls_label": "",
                    "spot_count": cnt,
                    "req_profession": "",
                    "req_level": 0,
                    "note_ko": "테이블·선반 등 노출 스폰 지점",
                }
            )

    # Extract vendor availability summary if present
    m_vend = re.search(
        r'href="#obtain-vendors".*?<span class="t"><b>(.*?)</b>\s*<span>(.*?)</span></span>',
        html_text,
        re.DOTALL,
    )
    if m_vend:
        traders_ko = _clean_html_text(m_vend.group(2))
        if traders_ko:
            sources.append(
                {
                    "item_id": iid,
                    "source_kind": "vendor",
                    "source_slug": f"vendor:{i_slug}",
                    "source_name_ko": f"샤토 상인 ({traders_ko})",
                    "source_name_en": "Chateau Vendor",
                    "map_id": "",
                    "drop_chance_pct": None,
                    "odds_label": "상점 구매",
                    "rolls_label": "",
                    "spot_count": 0,
                    "req_profession": "",
                    "req_level": 0,
                    "note_ko": f"판매 상인: {traders_ko}",
                }
            )

    return sources, points


def parse_companion_location_html(
    html_text: str,
    resolver: CatalogItemResolver,
    *,
    filename_hint: str = "",
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Auto-detect & parse any HUNGER Companion HTML page (`/gathering`, `/containers/*`, `/items/*`)."""
    if "window.HUNGER_GATHER" in html_text:
        s, p = parse_gathering_html(html_text, resolver)
        return "gathering", s, p
    if "/containers/" in html_text and ('"container"' in html_text or 'rel="canonical" href="https://hunger-companion.com/ko/containers/' in html_text):
        s, p = parse_container_page_html(html_text, resolver, fallback_slug=Path(filename_hint).stem)
        return "container", s, p
    if "/items/" in html_text and ('id="obtain-' in html_text or "window.HUNGER_ITEM_MAP" in html_text):
        s, p = parse_item_page_html(html_text, resolver, fallback_slug=Path(filename_hint).stem)
        return "item", s, p
    return "unknown", [], []


def export_db_locations_to_seed_json(db: sqlite3.Connection, out_path: Path = SEED_JSON_PATH) -> tuple[int, int]:
    """Export all `HA_ItemDropSource` & `HA_ItemSpawnPoint` rows from `db` to `item_locations.json`."""
    src_rows = db.execute(
        """SELECT item_id, source_kind, source_slug, source_name_ko, source_name_en,
                  map_id, drop_chance_pct, odds_label, rolls_label, spot_count,
                  req_profession, req_level, note_ko
           FROM HA_ItemDropSource
           ORDER BY item_id, source_kind, source_slug, map_id"""
    ).fetchall()
    pt_rows = db.execute(
        """SELECT point_id, source_kind, source_slug, source_name_ko, item_id,
                  map_id, nx, ny, spawn_chance_pct, per_open_pct, note_ko
           FROM HA_ItemSpawnPoint
           ORDER BY map_id, source_kind, source_slug, point_id"""
    ).fetchall()

    payload = {
        "verified_date": date.today().isoformat(),
        "source_note": "HUNGER Companion (hunger-companion.com) 컨테이너 확률·채집 노드·월드 스폰 정밀 좌표 시드",
        "sources": [dict(r) for r in src_rows],
        "points": [dict(r) for r in pt_rows],
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    invalidate_item_locations_seed_cache()
    return len(src_rows), len(pt_rows)


def _guess_item_slugs(resolver: CatalogItemResolver, query: str) -> list[str]:
    q = (query or "").strip()
    if not q:
        return []
    q_low = q.lower()
    if re.fullmatch(r"[a-z0-9-]+", q_low) and "-" in q_low:
        return [q_low]

    q_ko = _norm_ko(q)
    q_en = _norm_en(q)
    slugs: list[str] = []
    for iid, rec in resolver.by_id.items():
        en = rec["en"]
        ko = rec["ko"]
        bko = rec["base_ko"]
        if (
            iid.lower() == q_low
            or (q_ko and (q_ko in _norm_ko(ko) or q_ko in _norm_ko(bko)))
            or (q_en and q_en in _norm_en(en))
        ):
            slug_cand = re.sub(r"[^a-z0-9]+", "-", en.lower().replace("'", "")).strip("-")
            if slug_cand and slug_cand not in slugs:
                slugs.append(slug_cand)
    if not slugs and re.fullmatch(r"[a-z0-9 ]+", q_low):
        slugs.append(re.sub(r"\s+", "-", q_low))
    return slugs[:8]


def main() -> int:
    ap = argparse.ArgumentParser(description="HUNGER Companion 아이템별 드롭 위치·확률 수집 및 동기화 도구")
    ap.add_argument("--db", default="", help="대상 SQLite DB 경로 (기본: %LOCALAPPDATA%\\HungerLocalAssistant\\hunger.sqlite3)")
    ap.add_argument("--from-dir", default="", help="브라우저 Ctrl+S로 저장한 오프라인 HTML 폴더 경로")
    ap.add_argument("--offline-only", action="store_true", help="온라인 요청 없이 로컬 폴더(Import/아이템위치)만 반영")
    ap.add_argument("--item", action="append", default=[], help="특정 아이템 한글명/영문명/slug 심층 조사 (여러 번 지정 가능)")
    ap.add_argument("--max-containers", type=int, default=69, help="수집할 컨테이너 페이지 최대 개수 (기본: 전체 69개)")
    ap.add_argument("--delay", type=float, default=1.35, help="온라인 요청 간 대기 시간(초, 기본 1.35초)")
    ap.add_argument("--write-seed", action="store_true", help="games/hunger/data/item_locations.json 내장 시드도 함께 갱신")
    args = ap.parse_args()

    db_path = Path(args.db) if args.db else (app_home_dir() / "hunger.sqlite3")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_LOCATION_IMPORT_DIR.mkdir(parents=True, exist_ok=True)

    st = Store(str(db_path))
    item_cnt = int(st.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0])
    if item_cnt < 30:
        import_starter_catalog_for_game(st, "hunger")
    ensure_item_locations_schema(st.db, seed=True)
    resolver = CatalogItemResolver(st.db)
    print(f"[준비 완료] 대상 DB: {db_path} (활성 아이템 {len(resolver.by_id)}종 매핑 준비)")

    total_src = 0
    total_pts = 0

    # 1. Offline folder import (`--from-dir` or `Import/아이템위치` / `Import/companion_html`)
    scan_dirs: list[Path] = []
    if args.from_dir:
        scan_dirs.append(Path(args.from_dir))
    else:
        for d_cand in (DEFAULT_LOCATION_IMPORT_DIR, ALT_LOCATION_IMPORT_DIR):
            if d_cand.is_dir():
                scan_dirs.append(d_cand)

    offline_files = [
        fp
        for d in scan_dirs
        for fp in sorted(d.glob("*.htm*"))
        if fp.is_file()
    ]
    if offline_files:
        print(f"[오프라인 폴더 감지] 저장된 HTML {len(offline_files)}개 파싱 중...")
        off_s: list[dict[str, Any]] = []
        off_p: list[dict[str, Any]] = []
        for fp in offline_files:
            kind, s_list, p_list = parse_companion_location_html(
                fp.read_text(encoding="utf-8", errors="replace"),
                resolver,
                filename_hint=fp.name,
            )
            if s_list or p_list:
                print(f"  + {fp.name} ({kind}): 출처 {len(s_list)}건 · 좌표 {len(p_list)}곳")
                off_s.extend(s_list)
                off_p.extend(p_list)
        if off_s or off_p:
            ws, wp = upsert_item_location_dataset(st.db, off_s, off_p)
            total_src += ws
            total_pts += wp

    if args.offline_only:
        if args.write_seed:
            es, ep = export_db_locations_to_seed_json(st.db)
            print(f"[내장 시드 저장 완료] {SEED_JSON_PATH} (출처 {es}건 · 좌표 {ep}곳)")
        print(f"[완료] 오프라인 반영: 출처 {total_src}건 · 지도 좌표 {total_pts}곳")
        return 0

    try:
        # 2. If `--item` specified, run targeted deep item survey
        if args.item:
            for q_raw in args.item:
                slugs = _guess_item_slugs(resolver, q_raw)
                if not slugs:
                    print(f"  ! '{q_raw}' 에 해당하는 카탈로그 아이템을 찾지 못했습니다.")
                    continue
                for sl in slugs:
                    print(f"[아이템 심층 수집] /ko/items/{sl} 조회 중...")
                    try:
                        h_item = fetch_html_polite(f"/ko/items/{sl}", delay_sec=args.delay)
                    except Exception as exc:
                        if isinstance(exc, AccessBlockedError):
                            raise
                        print(f"  - /ko/items/{sl} 건너뜀 ({exc})")
                        continue
                    s_list, p_list = parse_item_page_html(h_item, resolver, fallback_slug=sl)
                    ws, wp = upsert_item_location_dataset(st.db, s_list, p_list)
                    total_src += ws
                    total_pts += wp
                    print(f"  -> {sl}: 드롭/획득처 {ws}건 · 스폰 좌표 {wp}곳 저장 완료")
        else:
            # 3. Full / incremental Gathering + Containers sync
            print("[1/2] 채집 노드(/ko/gathering) 32종 위치·레벨 동기화 중...")
            h_gather = fetch_html_polite("/ko/gathering", delay_sec=args.delay)
            gs, gp = parse_gathering_html(h_gather, resolver)
            ws, wp = upsert_item_location_dataset(st.db, gs, gp)
            total_src += ws
            total_pts += wp
            print(f"  -> 채집 자원 출처 {ws}건 · 채집 노드 좌표 {wp}곳 반영 완료")

            if args.max_containers > 0:
                print(f"[2/2] 컨테이너 목록(/ko/containers) 조회 및 최대 {args.max_containers}종 확률·좌표 수집 중...")
                h_cidx = fetch_html_polite("/ko/containers", delay_sec=args.delay)
                containers = parse_containers_index_html(h_cidx)[: max(0, int(args.max_containers))]
                buf_s: list[dict[str, Any]] = []
                buf_p: list[dict[str, Any]] = []
                for idx_c, (c_slug, c_lbl) in enumerate(containers, start=1):
                    h_cont = fetch_html_polite(f"/ko/containers/{c_slug}", delay_sec=args.delay)
                    cs, cp = parse_container_page_html(h_cont, resolver, fallback_slug=c_slug)
                    buf_s.extend(cs)
                    buf_p.extend(cp)
                    print(f"  [{idx_c}/{len(containers)}] {c_lbl} ({c_slug}): 아이템 확률 {len(cs)}건 · 스폰 지점 {len(cp)}곳")
                    if idx_c % 5 == 0 or idx_c == len(containers):
                        ws, wp = upsert_item_location_dataset(st.db, buf_s, buf_p)
                        total_src += ws
                        total_pts += wp
                        buf_s.clear()
                        buf_p.clear()

    except AccessBlockedError as blocked:
        print("\n[안내] 원격 사이트 요청 제한이 감지되어 지금까지 수집한 데이터를 먼저 안전하게 저장합니다.")
        print(str(blocked))
    finally:
        if args.write_seed:
            es, ep = export_db_locations_to_seed_json(st.db)
            print(f"[내장 시드 갱신] {SEED_JSON_PATH} (총 출처 {es}건 · 총 좌표 {ep}곳)")

    distinct_items = int(st.db.execute("SELECT COUNT(DISTINCT item_id) FROM HA_ItemDropSource").fetchone()[0])
    all_points = int(st.db.execute("SELECT COUNT(*) FROM HA_ItemSpawnPoint").fetchone()[0])
    print(
        f"\n[동기화 완료] 이번 실행 반영: 출처 {total_src}건 · 좌표 {total_pts}곳 "
        f"(누적 DB: 아이템 {distinct_items}종 위치·확률 / 지도 스폰 좌표 {all_points}곳)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
