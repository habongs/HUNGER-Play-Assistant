"""Polite Multi-Floor Dungeon & Key Spawn Sync Tool (MetaForge + HUNGER Companion).

Builds declarative, game-agnostic multi-floor dungeon seed data (`games/hunger/data/dungeon_maps.json`)
and enriches `games/hunger/data/item_locations.json` with verified dungeon key spawns, locked entrances,
treasure vaults, floor lifts/traversals, and floor tags (`surface`, `undercroft-upper`,
`undercroft-middle`, `undercroft-lower`, `jacques-folly-main`, `the-pit-upper`, `the-pit-lower`).

Strictly enforces AGENTS.md Rule 2 (ZERO combat/creature/miniboss markers) and Rule 3/4
(never touches personal SQLite tables; never commits third-party images/binaries).

Attribution:
  - Data source: MetaForge (https://metaforge.app/hunger)
  - Data source: HUNGER Companion (https://hunger-companion.com)
"""

from __future__ import annotations

import argparse
from datetime import date
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
DUNGEON_SEED_PATH = ROOT / "games" / "hunger" / "data" / "dungeon_maps.json"
ITEM_LOC_SEED_PATH = ROOT / "games" / "hunger" / "data" / "item_locations.json"

UA = "HUNGER-Play-Assistant/4.4.0 (+https://github.com/habongs/HUNGER-Play-Assistant; polite-cache)"
MF_TILE_VER = "20261128"
MF_TILE_BASE = f"https://static.metaforge.app/hunger/data/{MF_TILE_VER}/tiles"

MAPS_CFG: list[dict[str, Any]] = [
    {
        "map_id": "sarlat_farm",
        "mf_slug": "sarlat-farm",
        "companion_id": 1,
        "name_ko": "사를라 농장",
        "name_en": "Sarlat Farm",
        "dungeon_ko": {"undercroft": "사를라 지하 납골당"},
        "floor_ko": {
            "undercroft-upper": "지하 납골당 상층 (Undercroft upper)",
            "undercroft-middle": "지하 납골당 중층 (Undercroft middle)",
            "undercroft-lower": "지하 납골당 하층 (Undercroft lower)",
        },
        # Calibrated against Companion 3D Z elevation & MetaForge floor pins
        "z_floor_rules": [
            (-3900.0, "undercroft-upper"),   # z >= -3900 -> upper (-3049, -3462)
            (-5100.0, "undercroft-middle"),  # -5100 <= z < -3900 -> middle (-4622..-4666)
            (-99999.0, "undercroft-lower"),  # z < -5100 -> lower (-5639)
        ],
    },
    {
        "map_id": "jacques_bridge",
        "mf_slug": "jacques-bridge",
        "companion_id": 2,
        "name_ko": "자크 다리",
        "name_en": "Jacques Bridge",
        "dungeon_ko": {"jacques-folly": "자크의 별채 지하"},
        "floor_ko": {
            "jacques-folly-main": "자크의 별채 내부 (Jacques Folly)",
        },
        "z_floor_rules": [
            (-99999.0, "jacques-folly-main"),
        ],
    },
    {
        "map_id": "sombre_forest",
        "mf_slug": "sombre-forest",
        "companion_id": 3,
        "name_ko": "어두운 숲",
        "name_en": "Sombre Forest",
        "dungeon_ko": {"the-pit": "구덩이 지하"},
        "floor_ko": {
            "the-pit-upper": "구덩이 상층 (The Pit upper)",
            "the-pit-lower": "구덩이 하층 (The Pit lower)",
        },
        "z_floor_rules": [
            (-2600.0, "the-pit-upper"),
            (-99999.0, "the-pit-lower"),
        ],
    },
]

KEY_NAME_TO_META: dict[str, tuple[str, str]] = {
    "undercroft key": ("ID_Key_U_Undercroft", "납골당 열쇠"),
    "needs undercroft key": ("ID_Key_U_Undercroft", "납골당 열쇠"),
    "bishop's crypt key": ("ID_Key_U_BishopsCrypt", "주교의 묘실 열쇠"),
    "bishop's crypt": ("ID_Key_U_BishopsCrypt", "주교의 묘실 열쇠"),
    "jacques folly key": ("ID_Key_U_JacquesFolly", "자크 폴리 열쇠"),
    "needs jacques folly key": ("ID_Key_U_JacquesFolly", "자크 폴리 열쇠"),
    "bloodbox key": ("ID_Key_U_Bloodbox", "혈액 상자 열쇠"),
    "bloodbox": ("ID_Key_U_Bloodbox", "혈액 상자 열쇠"),
    "bloodrooms key": ("ID_Key_U_JacquesKey", "피의 방 열쇠"),
    "the pit key": ("ID_Key_U_ThePit", "구덩이 열쇠"),
    "needs the pit key": ("ID_Key_U_ThePit", "구덩이 열쇠"),
    "ambrose's tithe key": ("ID_Key_U_AmbrosesTithe", "앙브로즈의 십일조 열쇠"),
    "ambrose’s tithe key": ("ID_Key_U_AmbrosesTithe", "앙브로즈의 십일조 열쇠"),
    "ambrose's tithe": ("ID_Key_U_AmbrosesTithe", "앙브로즈의 십일조 열쇠"),
    "ambrose’s tithe": ("ID_Key_U_AmbrosesTithe", "앙브로즈의 십일조 열쇠"),
    "gold key": ("ID_Key_Gold", "금 열쇠"),
    "needs gold key": ("ID_Key_Gold", "금 열쇠"),
    "silver key": ("ID_Key_Silver", "은 열쇠"),
    "needs silver key": ("ID_Key_Silver", "은 열쇠"),
    "bronze key": ("ID_Key_Bronze", "청동 열쇠"),
    "needs bronze key": ("ID_Key_Bronze", "청동 열쇠"),
    "cellar key of chevalier's remise": ("ID_Key_U_CellarChevalierRemise", "슈발리에 마차 창고 지하실 열쇠"),
    "needs cellar key of chevalier's remise": ("ID_Key_U_CellarChevalierRemise", "슈발리에 마차 창고 지하실 열쇠"),
}

COMBAT_CATS = {"hg-creatures", "hg-miniboss", "ai-spawn", "miniboss"}

SUB_KO_TRANSLATIONS: dict[str, str] = {
    "Bishop's Crypt": "주교의 묘실 (전설 금고)",
    "Bloodbox": "혈액 상자 (전설 금고)",
    "Ambrose’s Tithe": "앙브로즈의 십일조 (전설 금고)",
    "Ambrose's Tithe": "앙브로즈의 십일조 (전설 금고)",
    "Lift": "승강기 (층 이동)",
    "Ladder": "사다리 (층 이동)",
    "Bridge": "파괴 가능 다리",
    "Wall": "파괴 가능 벽",
    "Smoldering campfire": "타오르는 모닥불",
    "Imperial Arsenal": "제국 무기고 (금 열쇠)",
    "Imperial Armoury": "제국 갑옷고 (금 열쇠)",
    "Large Strongbox": "대형 금고",
    "Strongbox": "금고 (은 열쇠)",
    "Small Strongbox": "소형 금고 (청동 열쇠)",
    "Reinforced Melee Weapon Chest": "강화 근접 무기 상자",
    "Reinforced Ranged Weapon Chest": "강화 원거리 무기 상자",
    "Reinforced Armour Chest": "강화 방어구 상자",
    "Bullion Box": "금괴 상자",
    "Preserved Hand": "보존된 손 (옛 시대의 보존물)",
    "Blood Sample": "혈액 표본 (자각몽)",
    "Etienne": "에티엔 (샤코 모자)",
    "Loose loot": "바닥 배치 전리품",
}


def _cache_dir() -> Path:
    d = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "HungerLocalAssistant" / "dungeon_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _polite_fetch_json(url: str, cache_name: str, offline_only: bool, delay_sec: float = 1.5) -> dict[str, Any]:
    cp = _cache_dir() / cache_name
    if cp.is_file() and (offline_only or (time.time() - cp.stat().st_mtime) < 12 * 3600):
        return json.loads(cp.read_text(encoding="utf-8"))
    if offline_only:
        raise FileNotFoundError(f"Offline cache missing: {cp}")
    time.sleep(delay_sec)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,*/*"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8", "ignore")
    if "cf-turnstile" in raw.lower() or "just a moment" in raw.lower():
        raise RuntimeError(f"Anti-bot challenge encountered at {url} — aborting without bypass.")
    data = json.loads(raw)
    cp.write_text(raw, encoding="utf-8")
    return data


def _probe_existing_tiles(mf_slug: str, floor_key: str, box: list[float], offline_only: bool) -> dict[str, Any]:
    """Identify which zoom=3 (8x8) and zoom=4 (16x16) overlay tiles exist for this floor."""
    x0, y0, x1, y1 = box
    # Normalize to 0..1 clamped (jacques-folly y0=-310 extends slightly north of 0)
    nx0 = max(0.0, min(1.0, x0 / 4096.0))
    ny0 = max(0.0, min(1.0, y0 / 4096.0))
    nx1 = max(0.0, min(1.0, x1 / 4096.0))
    ny1 = max(0.0, min(1.0, y1 / 4096.0))

    tile_cache_file = _cache_dir() / f"tiles_{mf_slug}_{floor_key}.json"
    if tile_cache_file.is_file() and (offline_only or (time.time() - tile_cache_file.stat().st_mtime) < 7 * 86400):
        return json.loads(tile_cache_file.read_text(encoding="utf-8"))

    # Use zoom=4 (16x16 grid = 4096x4096 native resolution, 4x sharper when zoomed into dungeon!)
    z = 4
    grid = 1 << z
    tx_min = max(0, int(math.floor(nx0 * grid)) - 1)
    tx_max = min(grid - 1, int(math.floor(nx1 * grid)) + 1)
    ty_min = max(0, int(math.floor(ny0 * grid)) - 1)
    ty_max = min(grid - 1, int(math.floor(ny1 * grid)) + 1)

    tiles: list[list[int]] = []
    if not offline_only:
        for ty in range(ty_min, ty_max + 1):
            for tx in range(tx_min, tx_max + 1):
                u = f"{MF_TILE_BASE}/{mf_slug}/{floor_key}/{z}/{tx}_{ty}.webp"
                req = urllib.request.Request(u, method="HEAD", headers={"User-Agent": UA})
                try:
                    with urllib.request.urlopen(req, timeout=8) as r:
                        if r.status == 200:
                            tiles.append([tx, ty])
                except Exception:
                    pass
                time.sleep(0.12)
    if not tiles:
        # Deterministic geometric fallback inside box
        for ty in range(max(0, int(math.floor(ny0 * grid))), min(grid - 1, int(math.floor(ny1 * grid))) + 1):
            for tx in range(max(0, int(math.floor(nx0 * grid))), min(grid - 1, int(math.floor(nx1 * grid))) + 1):
                tiles.append([tx, ty])

    out = {
        "zoom": z,
        "grid": grid,
        "url_template": f"{MF_TILE_BASE}/{mf_slug}/{floor_key}/{{z}}/{{x}}_{{y}}.webp",
        "tiles": tiles,
    }
    tile_cache_file.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def _in_box(x: float, y: float, box: list[float], pad: float = 120.0) -> bool:
    return (box[0] - pad) <= x <= (box[2] + pad) and (box[1] - pad) <= y <= (box[3] + pad)


def _classify_z_floor(z_val: float | None, rules: list[tuple[float, str]], default_floor: str) -> str:
    if z_val is None:
        return default_floor
    for min_z, fid in rules:
        if z_val >= min_z:
            return fid
    return default_floor


def _key_meta(label: str) -> tuple[str, str]:
    low = (label or "").strip().lower().replace("’", "'")
    for k, v in KEY_NAME_TO_META.items():
        if k.replace("’", "'") == low or k.replace("’", "'") in low:
            return v
    return ("", label)


def _norm_coord(v: float, total: float = 4096.0) -> float:
    return round(max(0.002, min(0.998, v / total)), 5)


def _load_metaforge_map(mf_slug: str, offline_only: bool) -> dict[str, Any]:
    mf_db = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "HungerLocalAssistant" / "metaforge" / "metaforge_intel.sqlite3"
    if offline_only and mf_db.is_file():
        conn = sqlite3.connect(str(mf_db))
        try:
            row = conn.execute(
                "SELECT body_text FROM HA_MF_HttpCache WHERE url=?",
                (f"https://api.metaforge.app/hunger/map/{mf_slug}",),
            ).fetchone()
            if row and row[0]:
                return json.loads(row[0])
        finally:
            conn.close()
    return _polite_fetch_json(
        f"https://api.metaforge.app/hunger/map/{mf_slug}",
        f"mf_map_{mf_slug}.json",
        offline_only=offline_only,
        delay_sec=3.2,
    )


def _update_local_metaforge_zlayers(mf_slug: str, mf_data: dict[str, Any]) -> None:
    """Fix legacy zlayers bitmask in local metaforge_intel.sqlite3 so floor filtering works accurately."""
    mf_db = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "HungerLocalAssistant" / "metaforge" / "metaforge_intel.sqlite3"
    if not mf_db.is_file():
        return
    conn = sqlite3.connect(str(mf_db))
    try:
        sub_meta: dict[str, tuple[str, str, str]] = {}
        for cat in mf_data.get("categories") or []:
            ck = str(cat.get("key") or "")
            cn = str(cat.get("name") or ck)
            for sub in cat.get("subs") or []:
                sk = str(sub.get("key") or "")
                sub_meta[sk] = (ck, cn, str(sub.get("name") or sk))
        subs = mf_data.get("subs") or []
        names = mf_data.get("names") or []
        minfo = mf_data.get("map") or {}
        w = max(1.0, float(minfo.get("width") or 4096.0))
        h = max(1.0, float(minfo.get("height") or 4096.0))
        rows = []
        for p in mf_data.get("pins") or []:
            if not isinstance(p, list) or len(p) < 5:
                continue
            pid = str(p[0])
            lat = float(p[1])
            lng = float(p[2])
            sk = str(subs[int(p[3])]) if int(p[3]) < len(subs) else "unknown"
            nm = str(names[int(p[4])]) if int(p[4]) < len(names) else sk
            floor_idx = int(p[5]) if len(p) > 5 and p[5] is not None else 0
            zmask = 1 << floor_idx
            ck, cn, sn = sub_meta.get(sk, ("other", "Other", sk))
            is_combat = 1 if ck in COMBAT_CATS else 0
            rows.append((mf_slug, pid, ck, cn, sk, sn, nm, lat, lng, max(0.0, min(1.0, lng / w)), max(0.0, min(1.0, lat / h)), zmask, is_combat))
        with conn:
            conn.execute("DELETE FROM HA_MF_MapPin WHERE map_slug=?", (mf_slug,))
            conn.executemany(
                """INSERT OR REPLACE INTO HA_MF_MapPin
                   (map_slug, pin_id, category_key, category_name, sub_key, sub_name,
                    name, lat, lng, nx, ny, zlayers, is_combat)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                rows,
            )
    finally:
        conn.close()


def sync_all_dungeons(offline_only: bool = False) -> dict[str, Any]:
    maps_out: dict[str, Any] = {}
    new_key_sources: list[dict[str, Any]] = []
    new_key_points: list[dict[str, Any]] = []
    floor_lookup_boxes: dict[str, list[dict[str, Any]]] = {}

    for mcfg in MAPS_CFG:
        map_id = mcfg["map_id"]
        mf_slug = mcfg["mf_slug"]
        comp_id = mcfg["companion_id"]
        print(f"[SYNC] Processing {map_id} ({mf_slug})...")

        mf_data = _load_metaforge_map(mf_slug, offline_only=offline_only)
        _update_local_metaforge_zlayers(mf_slug, mf_data)
        comp_data = _polite_fetch_json(
            f"https://hunger-companion.com/api/maps/{comp_id}/points",
            f"companion_map_{comp_id}_{map_id}.json",
            offline_only=offline_only,
            delay_sec=1.5,
        )

        # Build floor catalog (index 0 = surface, 1..N = dungeon floors in exact MetaForge order)
        floors: list[dict[str, Any]] = [
            {
                "floor_id": "surface",
                "floor_idx": 0,
                "zmask": 1,
                "dungeon_key": "",
                "dungeon_name_ko": "",
                "name_ko": "지상 (Surface)",
                "name_en": "Surface",
                "is_dungeon": False,
                "box_norm": [0.0, 0.0, 1.0, 1.0],
                "tile_overlay": None,
                "corridor_points": [],
            }
        ]
        dungeons_meta: list[dict[str, Any]] = []
        floor_idx_to_id: dict[int, str] = {0: "surface"}
        next_idx = 1

        for dg in mf_data.get("dungeons") or []:
            dg_key = str(dg.get("key") or "")
            dg_en = str(dg.get("name") or dg_key)
            dg_ko = mcfg["dungeon_ko"].get(dg_key, dg_en)
            box = [float(v) for v in (dg.get("box") or [0, 0, 4096, 4096])]
            box_norm = [
                round(max(0.0, min(1.0, box[0] / 4096.0)), 4),
                round(max(0.0, min(1.0, box[1] / 4096.0)), 4),
                round(max(0.0, min(1.0, box[2] / 4096.0)), 4),
                round(max(0.0, min(1.0, box[3] / 4096.0)), 4),
            ]
            dg_floor_ids = []
            for fl in dg.get("floors") or []:
                fkey = str(fl.get("key") or "main")
                fid = f"{dg_key}-{fkey}"
                fname_en = str(fl.get("name") or fid)
                fname_ko = mcfg["floor_ko"].get(fid, fname_en)
                tile_info = _probe_existing_tiles(mf_slug, fid, box, offline_only=offline_only)
                floors.append(
                    {
                        "floor_id": fid,
                        "floor_idx": next_idx,
                        "zmask": 1 << next_idx,
                        "dungeon_key": dg_key,
                        "dungeon_name_ko": dg_ko,
                        "name_ko": fname_ko,
                        "name_en": fname_en,
                        "is_dungeon": True,
                        "box_px": box,
                        "box_norm": box_norm,
                        "tile_overlay": tile_info,
                        "corridor_points": [],
                    }
                )
                floor_idx_to_id[next_idx] = fid
                dg_floor_ids.append(fid)
                next_idx += 1

            dungeons_meta.append(
                {
                    "dungeon_key": dg_key,
                    "name_ko": dg_ko,
                    "name_en": dg_en,
                    "box_px": box,
                    "box_norm": box_norm,
                    "floor_ids": dg_floor_ids,
                }
            )
            floor_lookup_boxes.setdefault(map_id, []).append(
                {"box_norm": box_norm, "default_floor": dg_floor_ids[0] if dg_floor_ids else "surface"}
            )

        primary_dg = dungeons_meta[0] if dungeons_meta else None
        primary_box = primary_dg["box_px"] if primary_dg else [0, 0, 4096, 4096]
        default_dg_floor = primary_dg["floor_ids"][0] if primary_dg and primary_dg["floor_ids"] else "surface"

        # Collect non-combat tactical pins from MetaForge (entrances, vaults, traversals, quests, breakables, dungeon loot)
        sub_meta: dict[str, tuple[str, str, str]] = {}
        for cat in mf_data.get("categories") or []:
            ck = str(cat.get("key") or "")
            cn = str(cat.get("name") or ck)
            for sub in cat.get("subs") or []:
                sk = str(sub.get("key") or "")
                sub_meta[sk] = (ck, cn, str(sub.get("name") or sk))

        subs = mf_data.get("subs") or []
        names = mf_data.get("names") or []
        tactical_pins: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str, int, int]] = set()
        corridor_by_floor: dict[str, list[list[float]]] = {}

        def add_tpin(pin: dict[str, Any]) -> None:
            sig = (pin["kind"], pin["floor_id"], int(round(pin["nx"] * 250)), int(round(pin["ny"] * 250)))
            if sig in seen_keys:
                return
            seen_keys.add(sig)
            tactical_pins.append(pin)

        for p in mf_data.get("pins") or []:
            if not isinstance(p, list) or len(p) < 5:
                continue
            pid = str(p[0])
            lat = float(p[1])
            lng = float(p[2])
            sk = str(subs[int(p[3])]) if int(p[3]) < len(subs) else ""
            nm = str(names[int(p[4])]) if int(p[4]) < len(names) else sk
            fidx = int(p[5]) if len(p) > 5 and p[5] is not None else 0
            fid = floor_idx_to_id.get(fidx, "surface")
            ck, _cn, _sn = sub_meta.get(sk, ("other", "Other", sk))
            if ck in COMBAT_CATS:
                continue

            nx = _norm_coord(lng)
            ny = _norm_coord(lat)

            # Record corridor footprint points for offline SVG dungeon layout fallback
            if fidx > 0:
                cpts = corridor_by_floor.setdefault(fid, [])
                if len(cpts) < 280:
                    cpts.append([round(nx, 4), round(ny, 4)])

            # Classify high-value dungeon/navigation tactical pins
            nm_low = nm.lower()
            is_dg_entrance_key = any(w in nm_low for w in ("undercroft key", "jacques folly key", "the pit key"))
            is_vault = sk in ("hg-loot-bishop-s-crypt", "hg-loot-bloodbox", "hg-loot-ambrose-s-tithe") or any(
                w in nm_low for w in ("bishop's crypt", "bloodbox", "ambrose")
            )
            is_traversal = "traversal" in sk
            is_lock = "lock" in sk
            is_quest = ck == "hg-quest" and fidx > 0
            is_breakable = ck == "hg-breakable" and fidx > 0
            is_station = ck == "hg-station" and fidx > 0
            is_high_loot = fidx > 0 and sk in (
                "hg-loot-imperial-arsenal",
                "hg-loot-imperial-armoury",
                "hg-loot-large-strongbox",
                "hg-loot-strongbox",
                "hg-loot-reinforced-melee-weapon-chest",
                "hg-loot-reinforced-ranged-weapon-chest",
                "hg-loot-reinforced-armour-chest",
                "hg-loot-bullion-box",
            )

            if is_dg_entrance_key:
                ki, kko = _key_meta(nm)
                # Place explicit dungeon entrance on BOTH surface and upper dungeon floor so it's always visible!
                target_floors = []
                for tf in ("surface", fid, default_dg_floor):
                    if tf not in target_floors:
                        target_floors.append(tf)
                for target_f in target_floors:
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}:{target_f}",
                            "kind": "entrance",
                            "floor_id": target_f,
                            "name_ko": f"던전 입구 ({kko} 필요)",
                            "name_en": nm,
                            "item_id": ki,
                            "required_key_ko": kko,
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"MetaForge 기준 잠금 던전 입구 · 필요 열쇠: {kko}",
                            "source": "MetaForge",
                        }
                    )
            elif is_vault:
                ki, kko = _key_meta(nm)
                add_tpin(
                    {
                        "pin_id": f"mf:{pid}",
                        "kind": "vault",
                        "floor_id": fid if fidx > 0 else default_dg_floor,
                        "name_ko": SUB_KO_TRANSLATIONS.get(nm, nm),
                        "name_en": nm,
                        "item_id": ki,
                        "required_key_ko": kko,
                        "nx": nx,
                        "ny": ny,
                        "note_ko": f"던전 핵심 보물 금고 · 필요 열쇠: {kko}",
                        "source": "MetaForge",
                    }
                )
            elif is_traversal:
                add_tpin(
                    {
                        "pin_id": f"mf:{pid}",
                        "kind": "traversal",
                        "floor_id": fid,
                        "name_ko": SUB_KO_TRANSLATIONS.get(nm, nm),
                        "name_en": nm,
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "note_ko": "층간 이동 지점 (승강기/사다리)",
                        "source": "MetaForge",
                    }
                )
            elif is_lock and (fidx > 0 or _in_box(lng, lat, primary_box, pad=220.0)):
                ki, kko = _key_meta(nm)
                add_tpin(
                    {
                        "pin_id": f"mf:{pid}",
                        "kind": "locked_door",
                        "floor_id": fid,
                        "name_ko": f"잠금문 ({kko})",
                        "name_en": nm,
                        "item_id": ki,
                        "required_key_ko": kko,
                        "nx": nx,
                        "ny": ny,
                        "note_ko": f"필요 열쇠: {kko}",
                        "source": "MetaForge",
                    }
                )
            elif is_quest:
                add_tpin(
                    {
                        "pin_id": f"mf:{pid}",
                        "kind": "dungeon_quest",
                        "floor_id": fid,
                        "name_ko": SUB_KO_TRANSLATIONS.get(nm, nm),
                        "name_en": nm,
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "note_ko": "던전 내부 퀘스트 지점",
                        "source": "MetaForge",
                    }
                )
            elif is_high_loot:
                add_tpin(
                    {
                        "pin_id": f"mf:{pid}",
                        "kind": "dungeon_loot",
                        "floor_id": fid,
                        "name_ko": SUB_KO_TRANSLATIONS.get(nm, nm),
                        "name_en": nm,
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "note_ko": "던전 내부 고가치 상자/금고",
                        "source": "MetaForge",
                    }
                )
            elif is_breakable:
                add_tpin(
                    {
                        "pin_id": f"mf:{pid}",
                        "kind": "breakable",
                        "floor_id": fid,
                        "name_ko": SUB_KO_TRANSLATIONS.get(nm, nm),
                        "name_en": nm,
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "note_ko": "파괴 가능 지름길 (벽/다리)",
                        "source": "MetaForge",
                    }
                )
            elif is_station:
                add_tpin(
                    {
                        "pin_id": f"mf:{pid}",
                        "kind": "station",
                        "floor_id": fid,
                        "name_ko": SUB_KO_TRANSLATIONS.get(nm, nm),
                        "name_en": nm,
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "note_ko": "던전 내부 모닥불",
                        "source": "MetaForge",
                    }
                )

        # Merge HUNGER Companion exact internal KEY SPAWNS, LOCKS & LIFTS (with 3D Z elevation!)
        key_spawn_counts: dict[str, int] = {}
        for pt in comp_data.get("points") or []:
            ptype = str(pt.get("point_type") or "")
            if ptype in COMBAT_CATS:
                continue
            cx = float(pt.get("x") or 0.0)
            cy = float(pt.get("y") or 0.0)
            cz = float(pt["z"]) if pt.get("z") is not None else None
            title = str(pt.get("title") or pt.get("name") or "")
            nx = _norm_coord(cx)
            ny = _norm_coord(cy)
            inside_dg = _in_box(cx, cy, primary_box, pad=260.0)
            fl_id = _classify_z_floor(cz, mcfg["z_floor_rules"], default_dg_floor) if inside_dg else "surface"

            if ptype == "key":
                ki, kko = _key_meta(title)
                fl_ko = mcfg["floor_ko"].get(fl_id, "지상")
                add_tpin(
                    {
                        "pin_id": f"hc:key:{pt.get('id')}",
                        "kind": "key_spawn",
                        "floor_id": fl_id,
                        "name_ko": f"{kko} 스폰",
                        "name_en": title,
                        "item_id": ki,
                        "required_key_ko": kko,
                        "nx": nx,
                        "ny": ny,
                        "z": round(cz, 1) if cz is not None else None,
                        "note_ko": f"던전 내부 희귀 열쇠 고정 스폰 ({fl_ko} · HUNGER Companion)",
                        "source": "HUNGER Companion",
                    }
                )
                if ki:
                    key_spawn_counts[ki] = key_spawn_counts.get(ki, 0) + 1
                    new_key_points.append(
                        {
                            "point_id": f"keyspawn:{map_id}:{pt.get('id')}",
                            "source_kind": "key_spawn",
                            "source_slug": f"keyspawn:{ki.lower()}",
                            "source_name_ko": f"{kko} 고정 스폰 ({fl_ko})",
                            "item_id": ki,
                            "map_id": map_id,
                            "floor_id": fl_id,
                            "nx": nx,
                            "ny": ny,
                            "spawn_chance_pct": 100.0,
                            "per_open_pct": None,
                            "note_ko": f"{fl_ko} · 희귀 열쇠 월드 스폰",
                        }
                    )
            elif ptype == "lock":
                low_t = title.lower()
                is_dg_vault = any(w in low_t for w in ("bishop", "bloodbox", "ambrose"))
                if is_dg_vault:
                    ki, kko = _key_meta(title)
                    add_tpin(
                        {
                            "pin_id": f"hc:vault:{pt.get('id')}",
                            "kind": "vault",
                            "floor_id": fl_id,
                            "name_ko": SUB_KO_TRANSLATIONS.get(title, title),
                            "name_en": title,
                            "item_id": ki,
                            "required_key_ko": kko,
                            "nx": nx,
                            "ny": ny,
                            "z": round(cz, 1) if cz is not None else None,
                            "note_ko": f"던전 보물 금고 · 필요 열쇠: {kko} (HUNGER Companion)",
                            "source": "HUNGER Companion",
                        }
                    )
            elif ptype == "lift":
                add_tpin(
                    {
                        "pin_id": f"hc:lift:{pt.get('id')}",
                        "kind": "traversal",
                        "floor_id": fl_id,
                        "name_ko": "승강기 (층 이동)",
                        "name_en": "Lift",
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "z": round(cz, 1) if cz is not None else None,
                        "note_ko": "층간 이동 승강기 (HUNGER Companion)",
                        "source": "HUNGER Companion",
                    }
                )

        # Register aggregated key_spawn drop sources for `item_locations.json`
        for ki, cnt in key_spawn_counts.items():
            kko = next((v[1] for v in KEY_NAME_TO_META.values() if v[0] == ki), ki)
            new_key_sources.append(
                {
                    "item_id": ki,
                    "source_kind": "key_spawn",
                    "source_slug": f"keyspawn:{ki.lower()}",
                    "source_name_ko": f"{kko} 던전 내부 스폰",
                    "source_name_en": f"{ki} Dungeon Key Spawn",
                    "map_id": map_id,
                    "drop_chance_pct": None,
                    "odds_label": "고정 스폰",
                    "rolls_label": "",
                    "spot_count": cnt,
                    "req_profession": "",
                    "req_level": 0,
                    "note_ko": f"{mcfg['name_ko']} 던전 내부 희귀 열쇠 스폰 ({cnt}곳 · HUNGER Companion)",
                }
            )

        # Attach per-floor corridor points & floor pin counts
        for fl in floors:
            fid = fl["floor_id"]
            fl["corridor_points"] = corridor_by_floor.get(fid, [])
            fl["pin_count"] = sum(1 for tp in tactical_pins if tp["floor_id"] == fid)
            fl["key_spawn_count"] = sum(
                1 for tp in tactical_pins if tp["floor_id"] == fid and tp["kind"] == "key_spawn"
            )
            fl["entrance_count"] = sum(
                1 for tp in tactical_pins if tp["floor_id"] == fid and tp["kind"] == "entrance"
            )

        maps_out[map_id] = {
            "map_id": map_id,
            "mf_slug": mf_slug,
            "name_ko": mcfg["name_ko"],
            "name_en": mcfg["name_en"],
            "dungeons": dungeons_meta,
            "floors": floors,
            "tactical_pins": tactical_pins,
        }
        print(
            f"  -> {map_id}: floors={len(floors)}, tactical_pins={len(tactical_pins)}, "
            f"key_spawns={sum(1 for t in tactical_pins if t['kind']=='key_spawn')}, "
            f"entrances={sum(1 for t in tactical_pins if t['kind']=='entrance')}, "
            f"vaults={sum(1 for t in tactical_pins if t['kind']=='vault')}"
        )

    seed_doc = {
        "schema_version": 1,
        "verified_date": date.today().isoformat(),
        "attribution": [
            "Data source: MetaForge (https://metaforge.app/hunger)",
            "Data source: HUNGER Companion (https://hunger-companion.com)",
        ],
        "non_combat_policy": True,
        "maps": maps_out,
    }
    DUNGEON_SEED_PATH.write_text(json.dumps(seed_doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] Wrote {DUNGEON_SEED_PATH} ({DUNGEON_SEED_PATH.stat().st_size:,} bytes)")

    # Enrich `games/hunger/data/item_locations.json` with dungeon key spawn sources & points
    if ITEM_LOC_SEED_PATH.is_file():
        loc = json.loads(ITEM_LOC_SEED_PATH.read_text(encoding="utf-8"))
        # Remove prior key_spawn entries before re-inserting cleanly
        loc["sources"] = [s for s in (loc.get("sources") or []) if s.get("source_kind") != "key_spawn"]
        loc["points"] = [p for p in (loc.get("points") or []) if p.get("source_kind") != "key_spawn"]
        loc["sources"].extend(new_key_sources)
        loc["points"].extend(new_key_points)
        loc["verified_date"] = date.today().isoformat()
        ITEM_LOC_SEED_PATH.write_text(json.dumps(loc, ensure_ascii=False), encoding="utf-8")
        print(
            f"[OK] Enriched {ITEM_LOC_SEED_PATH}: +{len(new_key_sources)} key sources, "
            f"+{len(new_key_points)} dungeon key spawn points"
        )

    return seed_doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync multi-floor dungeon maps and key spawns.")
    parser.add_argument("--offline-only", action="store_true", help="Use local cached data only (0 network requests).")
    args = parser.parse_args(argv)
    sync_all_dungeons(offline_only=args.offline_only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
