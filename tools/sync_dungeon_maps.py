"""Polite Multi-Floor Expedition & Dungeon Tactical Pin Sync Tool (MetaForge ∪ HUNGER Companion).

Builds declarative, game-agnostic multi-floor map tactical seed data (`games/hunger/data/dungeon_maps.json`)
and enriches `games/hunger/data/item_locations.json` with verified dungeon key spawns, boss spawns,
and world loose item/recipe/reliquary spawns across all floors (`surface`, `undercroft-upper`,
`undercroft-middle`, `undercroft-lower`, `jacques-folly-main`, `the-pit-upper`, `the-pit-lower`).

Integrates the full non-combat tactical union of HUNGER Companion and MetaForge:
  - Extraction dirigibles (`extraction`, 38) & player raid spawns (`player_spawn`, 50)
  - Surface + dungeon locked doors (`locked_door`, 78) & key-locked vaults/chests (`locked_chest` + `vault`)
  - Dungeon entrances (`entrance`), internal rare key spawns (`key_spawn`), floor lifts/ladders (`traversal`)
  - World fixed/loose loot & recipe/weapon/reliquary spawns (`loose_loot`, Companion ∪ MetaForge)
  - Environmental hazard traps (`trap`: explosive, bleed, explosive-bleed, poison — 183)
  - Surface + dungeon breakable shortcuts (`breakable`: bridge, wall, well cover, windows) & MetaForge campfires (`station`)
  - Verified boss run spawn locations (`boss_spawn`, 61 — static map navigation only; trash mob `ai-spawn` & clutter `sound-trap` excluded)

Strictly enforces AGENTS.md Rule 2 (ZERO live combat assistance / memory / packet / input automation)
and Rule 3/4 (never touches personal SQLite tables; never commits third-party images/binaries).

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
import re
import sqlite3
import time
from typing import Any
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
DUNGEON_SEED_PATH = ROOT / "games" / "hunger" / "data" / "dungeon_maps.json"
ITEM_LOC_SEED_PATH = ROOT / "games" / "hunger" / "data" / "item_locations.json"
STARTER_ITEMS_PATH = ROOT / "games" / "hunger" / "data" / "starter_items.json"
MAP_GUIDES_PATH = ROOT / "games" / "hunger" / "data" / "map_guides.json"

UA = "HUNGER-Play-Assistant/4.8.26 (+https://github.com/habongs/HUNGER-Play-Assistant; polite-cache)"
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
        "z_floor_rules": [
            (-3900.0, "undercroft-upper"),
            (-5100.0, "undercroft-middle"),
            (-99999.0, "undercroft-lower"),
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
            (-4500.0, "the-pit-upper"),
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
    "id_key_gold": ("ID_Key_Gold", "금 열쇠"),
    "silver key": ("ID_Key_Silver", "은 열쇠"),
    "needs silver key": ("ID_Key_Silver", "은 열쇠"),
    "id_key_silver": ("ID_Key_Silver", "은 열쇠"),
    "bronze key": ("ID_Key_Bronze", "청동 열쇠"),
    "needs bronze key": ("ID_Key_Bronze", "청동 열쇠"),
    "id_key_bronze": ("ID_Key_Bronze", "청동 열쇠"),
    "cellar key of chevalier's remise": ("ID_Key_U_CellarChevalierRemise", "슈발리에 마차고 지하실 열쇠"),
    "needs cellar key of chevalier's remise": ("ID_Key_U_CellarChevalierRemise", "슈발리에 마차고 지하실 열쇠"),
    "id_key_u_cellarchevalierremise": ("ID_Key_U_CellarChevalierRemise", "슈발리에 마차고 지하실 열쇠"),
}

COMBAT_CATS = {"hg-creatures", "hg-miniboss", "ai-spawn", "miniboss"}

LANDMARK_KO_SHORT: dict[str, str] = {
    "SARLAT": "사를라 마을",
    "SARLAT BRIDGE": "사를라 다리",
    "SARLAT TITHE BARN": "십일조 헛간",
    "GARNIER'S FARM": "가르니에 농장",
    "GARNIER'S WINDMILL": "가르니에 풍차",
    "GUNLINE FORT": "포대 요새",
    "RIVER WATCH": "강 감시탑",
    "CHAPEL OF WEEPING VIRGINS": "통곡의 예배당",
    "CHAPEL OF THE BURIED VIRGINS": "매장된 예배당",
    "THE UNDERCROFT": "지하 납골당",
    "FARRIER'S CROSSING": "대장장이 건널목",
    "DUPONT FARRIER": "뒤퐁 대장간",
    "MR SWEET'S WOODLAND RESIDENCE": "스위트 저택",
    "GERARD'S HIDE": "제라르 은신처",
    "CHEVALIER'S REMISE": "슈발리에 마차고",
    "WELL OF STARS": "별의 우물",
    "THE WELL OF STARS": "별의 우물",
    "PIERROT'S HOLM": "피에로 강섬",
    "BARREL CART": "통 수레",
    "GLADE CAMP MASSACRE": "숲속 야영지",
    "JACQUES BRIDGE": "자크 다리",
    "JACQUES FOLLY": "자크의 별채",
    "FORLORN HOPE": "결사대 진지",
    "VAIRON QUARRY": "베롱 채석장",
    "OVERRUN REARGUARD": "함락된 후위대",
    "BELLEFONTAINE TITHE BARN": "벨퐁텐 헛간",
    "BELLEFONTAINE VILLAGE": "벨퐁텐 마을",
    "CAMP LAZARET": "라자레 야영지",
    "GASPARD'S BRIDGE": "가스파르 다리",
    "EASTERN GRAVESITE": "동부 묘지",
    "SUBJECT CELL THREE": "3번 실험실",
    "FORT SANG ROUGE": "붉은 피 요새",
    "SMITH OF THE UNDERBRIDGE": "다리 밑 대장간",
    "GAVROCHE FAMILY CAMP": "가브로슈 야영지",
    "SLEEPING EYE MILL": "잠든 눈 방앗간",
    "GENTLE HAND INN": "상냥한 손 여관",
    "PIRO'S CONVOY": "피로 호송대",
    "SOUTHERN BLUFF WATCHTOWER": "남부 절벽 망루",
    "VAUTRIN'S ORCHARD": "보트랭 과수원",
    "BASIN BRIDGE REDOUBT": "분지 다리 보루",
    "DEEP WOOD BRIDGE": "깊은 숲 다리",
    "HOLLOW VALLEY CAMP": "텅 빈 계곡",
    "PALE QUARRY": "창백한 채석장",
    "THE PIT": "구덩이",
    "CUTTER'S HAMLET": "벌목꾼 촌락",
    "STUMP CAMP": "그루터기 야영지",
    "OUTSKIRTS QUARANTINE CAMP": "외곽 격리소",
    "FUSILIERS GARRISON": "소총병 주둔지",
    "VOLTIGEUR BILLET": "척후병 숙영지",
    "OVERRUN BILLET": "함락된 숙영지",
    "HOLLOW ROOT CAMP": "속 빈 뿌리 야영지",
    "WESTWAY STABLES": "서쪽 마구간",
    "MAXIMIAN TOWER": "막시미안 탑",
    "DIOCLETIAN TOWER": "디오클레티아누스 탑",
    "ABANDONED BOAT": "버려진 배",
    "CORBELLE'S COPSE": "코르벨 잡목림",
    "DOWNED DIRIGIBLE": "추락한 비행선",
}

DIRIGIBLE_KO: dict[str, str] = {
    # Sarlat Farm (11)
    "South River Dirigible": "남부 강변 비행선",
    "Causeway Dirigible": "둑길 비행선",
    "Well Of Stars Dirigible": "별의 우물 비행선",
    "Well of Stars Dirigible": "별의 우물 비행선",
    "Southern Hill Dirigible": "남부 언덕 비행선",
    "Gunline Fort Dirigible": "포대 요새 비행선",
    "North Road Dirigible": "북부 가도 비행선",
    "Forest Clearing Dirigible": "숲속 공터 비행선",
    "Farrier Dirigible": "대장간 비행선",
    "Sarlat Bridge Dirigible": "사를라 다리 비행선",
    "Broken Bridge Dirigible": "무너진 다리 비행선",
    "East Field Dirigible": "동부 들판 비행선",
    # Jacques Bridge (14)
    "Clifftop Road Dirigible": "절벽길 비행선",
    "West Road Dirigible": "서부 가도 비행선",
    "West River Dirigible": "서부 강변 비행선",
    "Lower Fort Dirigible": "하부 요새 비행선",
    "Southern Bluff Dirigible": "남부 절벽 비행선",
    "Western Bluff Dirigible": "서부 절벽 비행선",
    "Jacques Bridge Dirigible": "자크 다리 비행선",
    "Rearguard Dirigible": "후위대 비행선",
    "Quarry Dirigible": "채석장 비행선",
    "Carriage House Dirigible": "마차 창고 비행선",
    "Peat Bog Dirigible": "이탄 늪지 비행선",
    "River Crossing Dirigible": "강 건널목 비행선",
    "East Islet Dirigible": "동부 작은섬 비행선",
    "Camp Lazaret Dirigible": "라자레 야영지 비행선",
    # Sombre Forest (13)
    "Cutting Camp Dirigible": "벌목 야영지 비행선",
    "Annecy Road Dirigible": "아네시 가도 비행선",
    "Clearing Dirigible": "숲 공터 비행선",
    "Fusiliers Garrison Dirigible": "소총병 주둔지 비행선",
    "Basin Cliff Dirigible": "분지 절벽 비행선",
    "Quarantine Camp Dirigible": "격리 야영지 비행선",
    "North Camp Dirigible": "북부 야영지 비행선",
    "Pit Dirigible": "구덩이 비행선",
    "Lumbermill Basin Dirigible": "제재소 분지 비행선",
    "Blackwood Mill Dirigible": "검은숲 제재소 비행선",
    "Eastern Shore Dirigible": "동부 강안 비행선",
}

BOSS_DROP_ITEMS: list[tuple[str, str, str, float, str]] = [
    ("ID_Trophy_Brute", "야수의 발", "Brute Foot", 37.7, "야수(49%) × 트로피 1/1.3"),
    ("ID_Trophy_Biter", "침흘리개의 턱", "Drooler Jaw", 37.7, "침흘리개(49%) × 트로피 1/1.3"),
    ("ID_Trophy_Brute_Elite", "역청피부의 발", "Pitchskin Foot", 1.0, "정예 역청피부(1%) × 트로피 확정급"),
    ("ID_Trophy_Biter_Elite", "창백한 귀부인의 눈", "Pale Lady Eye", 1.0, "정예 창백한 귀부인(1%) × 트로피 확정급"),
    ("ID_Rec_C_Club_Rare01", "야수의 대퇴골 - 곤봉", "Brute Femur - Club", 0.54, "야수(49%) × 도안 1/90"),
]

SUB_KO_TRANSLATIONS: dict[str, str] = {
    "Bishop's Crypt": "주교의 묘실 (전설 금고)",
    "Bloodbox": "혈액 상자 (전설 금고)",
    "Ambrose’s Tithe": "앙브로즈의 십일조 (전설 금고)",
    "Ambrose's Tithe": "앙브로즈의 십일조 (전설 금고)",
    "Lift": "승강기 (층 이동)",
    "Ladder": "사다리 (층 이동)",
    "Bridge": "파괴 가능 다리",
    "Breakable bridge": "파괴 가능 다리",
    "Wall": "파괴 가능 벽",
    "Breakable wall": "파괴 가능 벽",
    "Well cover": "파괴 가능 우물 덮개",
    "Chapel window": "파괴 가능 예배당 창문",
    "Window": "파괴 가능 창문",
    "Wooden window": "파괴 가능 목조 창문",
    "Breakable window": "파괴 가능 창문",
    "Smoldering campfire": "타오르는 모닥불",
    "Imperial Arsenal": "제국 무기고",
    "Imperial Armoury": "제국 갑옷고",
    "Large Strongbox": "대형 금고",
    "Strongbox": "은 금고",
    "Small Strongbox": "소형 청동 금고",
    "Reinforced Melee Weapon Chest": "강화 근접 무기 상자",
    "Reinforced Ranged Weapon Chest": "강화 원거리 무기 상자",
    "Reinforced Armour Chest": "강화 방어구 상자",
    "Ledger Desk": "장부 책상",
    "Ledger": "잠긴 장부함",
    "Missives Cabinet": "서신 보관함",
    "Bullion Box": "금괴 상자",
    "Large Amphora": "대형 암포라 항아리",
    "Chest": "보물 상자",
    "Preserved Hand": "보존된 손 (옛 시대의 보존물)",
    "Blood Sample": "혈액 표본 (자각몽)",
    "Etienne": "에티엔 (샤코 모자)",
    "Extractor's Cache": "추출자의 은닉처 (퀘스트)",
    "The Extractor's Cache": "추출자의 은닉처 (퀘스트)",
    "Loose loot": "바닥 배치 전리품",
}

GENERIC_LOOSE_KO: dict[str, str] = {
    "medium items": "중형 전리품 바닥 스폰",
    "small items": "소형 전리품 바닥 스폰",
    "medicine": "의약품·앰풀 바닥 스폰",
    "ammunition": "탄약 바닥 스폰",
    "currency": "동화·화폐 바닥 스폰",
    "coins": "주화 바닥 스폰",
    "valuables": "귀중품 바닥 스폰",
    "materials": "제작 재료 바닥 스폰",
    "table loot": "탁자 위 전리품",
    "tavern loot": "주점 바닥 전리품",
    "placed loot": "선반·배치 전리품",
    "armour": "방어구·도안 바닥 스폰",
    "effigy of the nobleman": "귀족의 조각상 (납골당 퍼즐)",
    "effigy of the merchant": "상인의 조각상 (납골당 퍼즐)",
    "effigy of the peasant": "농민의 조각상 (납골당 퍼즐)",
}

TRAP_KO: dict[str, tuple[str, str]] = {
    "explosive": ("폭발 함정", "밟거나 접근 시 폭발 피해 · 해체 또는 우회 권장"),
    "explosivebleed": ("폭발·출혈 복합 함정", "폭발과 동시에 출혈 상태이상 유발 · 붕대 주의"),
    "explosive bleed": ("폭발·출혈 복합 함정", "폭발과 동시에 출혈 상태이상 유발 · 붕대 주의"),
    "bleed": ("출혈 덫 함정", "물리 출혈 피해 유발 · 지면 덫 주의"),
    "poison": ("독가스 함정", "중독 피해 유발 · 해독제/우회 주의"),
}


def _norm_lookup_text(s: str) -> str:
    cleaned = (s or "").strip().lower().replace("’", "'").replace("–", "-").replace("•", "-")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


def _slugify_en(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower().replace("’", "'")).strip("-")


def _load_starter_item_index() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_en: dict[str, dict[str, Any]] = {}
    by_slug: dict[str, dict[str, Any]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    if not STARTER_ITEMS_PATH.is_file():
        return by_en, by_slug, by_id
    raw = json.loads(STARTER_ITEMS_PATH.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else (raw.get("items") or [])
    for it in items:
        iid = str(it.get("id") or it.get("item_id") or "").strip()
        en = str(it.get("en") or it.get("name_en") or "").strip()
        if not iid or not en or iid.startswith("Tutorial_"):
            continue
        by_id[iid] = it
        by_en[_norm_lookup_text(en)] = it
        by_slug[_slugify_en(en)] = it
    return by_en, by_slug, by_id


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


def _probe_existing_tiles(map_id: str, mf_slug: str, floor_key: str, box: list[float], offline_only: bool) -> dict[str, Any]:
    """Identify which zoom=4 (16x16, plus negative ty for north extensions) high-res overlay tiles exist for this floor."""
    x0, y0, x1, y1 = box
    crop_4096 = list(MAP_CANVAS_CROP_4096.get(map_id, (0.0, 0.0, 4096.0, 4096.0)))
    z = 4
    grid = 1 << z  # 16 (each tile = 256x256 in 4096x4096 space)
    need_neg_ty = y0 < -10.0

    tile_cache_file = _cache_dir() / f"tiles_{mf_slug}_{floor_key}.json"
    if tile_cache_file.is_file() and (offline_only or (time.time() - tile_cache_file.stat().st_mtime) < 7 * 86400):
        cached = json.loads(tile_cache_file.read_text(encoding="utf-8"))
        cached_tiles = cached.get("tiles") or []
        has_neg_ty = any(isinstance(t, list) and len(t) >= 2 and int(t[1]) < 0 for t in cached_tiles)
        if int(cached.get("zoom") or 0) >= 4 and cached_tiles and (not need_neg_ty or has_neg_ty):
            cached["canvas_crop_4096"] = crop_4096
            return cached

    tx_min = max(0, int(math.floor((x0 / 4096.0) * grid)) - 1)
    tx_max = min(grid - 1, int(math.floor((x1 / 4096.0) * grid)) + 1)
    ty_min = int(math.floor((y0 / 4096.0) * grid)) - 1 if need_neg_ty else max(0, int(math.floor((y0 / 4096.0) * grid)) - 1)
    ty_max = min(grid - 1, int(math.floor((y1 / 4096.0) * grid)) + 1)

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
                time.sleep(0.10)
    if not tiles:
        # Deterministic geometric fallback inside box (including verified ty=-2,-1 on jacques-folly-main)
        fb_tx0 = max(0, int(math.floor((x0 / 4096.0) * grid)))
        fb_tx1 = min(grid - 1, int(math.floor((x1 / 4096.0) * grid)))
        fb_ty0 = int(math.floor((y0 / 4096.0) * grid)) if need_neg_ty else max(0, int(math.floor((y0 / 4096.0) * grid)))
        fb_ty1 = min(grid - 1, int(math.floor((y1 / 4096.0) * grid)))
        for ty in range(fb_ty0, fb_ty1 + 1):
            for tx in range(fb_tx0, fb_tx1 + 1):
                tiles.append([tx, ty])

    out = {
        "zoom": z,
        "grid": grid,
        "canvas_crop_4096": crop_4096,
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
    if not low:
        return ("", "")
    if low in KEY_NAME_TO_META:
        return KEY_NAME_TO_META[low]
    for k, v in KEY_NAME_TO_META.items():
        if k.replace("’", "'") in low:
            return v
    return ("", label)


# Sub-pixel verified crop transform from 4096x4096 (1024x1024 x4) source canvas to bundled reference maps (89 patches, 0.00px residual):
#   sarlat_farm    (1021x995):  x_4096 in [12..4096] (w=4084), y_4096 in [16..3996] (h=3980)
#   jacques_bridge (1020x1006): x_4096 in [8..4088]  (w=4080), y_4096 in [0..4024]  (h=4024)
#   sombre_forest  (1023x999):  x_4096 in [4..4096]  (w=4092), y_4096 in [8..4004]  (h=3996)
MAP_CANVAS_CROP_4096: dict[str, tuple[float, float, float, float]] = {
    "sarlat_farm": (12.0, 16.0, 4084.0, 3980.0),
    "jacques_bridge": (8.0, 0.0, 4080.0, 4024.0),
    "sombre_forest": (4.0, 8.0, 4092.0, 3996.0),
}
SLUG_TO_MAP_ID: dict[str, str] = {
    "sarlat-farm": "sarlat_farm",
    "jacques-bridge": "jacques_bridge",
    "sombre-forest": "sombre_forest",
}


def _norm_xy(map_id: str, x: float, y: float) -> tuple[float, float]:
    """Convert 4096x4096 canvas coordinates to calibrated reference map normalized coordinates (preserving negative dungeon y)."""
    x0, y0, cw, ch = MAP_CANVAS_CROP_4096.get(map_id, (0.0, 0.0, 4096.0, 4096.0))
    nx = round(max(-0.085, min(1.015, (x - x0) / cw)), 5)
    ny = round(max(-0.085, min(1.015, (y - y0) / ch)), 5)
    return nx, ny


def _clamp_sqlite_xy(nx: float, ny: float) -> tuple[float, float]:
    """Clamp normalized coordinates into [0.0005, 0.9995] for SQLite `HA_ItemSpawnPoint` `CHECK(0.0..1.0)` compatibility."""
    return (round(max(0.0005, min(0.9995, nx)), 5), round(max(0.0005, min(0.9995, ny)), 5))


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
            mid_for_slug = SLUG_TO_MAP_ID.get(mf_slug, "")
            cal_nx, cal_ny = _norm_xy(mid_for_slug, lng * (4096.0 / w), lat * (4096.0 / h))
            rows.append((mf_slug, pid, ck, cn, sk, sn, nm, lat, lng, max(0.0, min(1.0, cal_nx)), max(0.0, min(1.0, cal_ny)), zmask, is_combat))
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
    new_boss_sources: list[dict[str, Any]] = []
    new_boss_points: list[dict[str, Any]] = []
    new_loose_sources: list[dict[str, Any]] = []
    new_loose_points: list[dict[str, Any]] = []

    by_en_item, by_slug_item, _by_id_item = _load_starter_item_index()

    map_landmarks_all: dict[str, list[dict[str, Any]]] = {}
    map_extractions_all: dict[str, list[dict[str, Any]]] = {}
    if MAP_GUIDES_PATH.is_file():
        mg_doc = json.loads(MAP_GUIDES_PATH.read_text(encoding="utf-8"))
        map_landmarks_all = mg_doc.get("map_landmarks") or {}
        map_extractions_all = mg_doc.get("extraction_points") or {}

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
            bx0, by0 = _norm_xy(map_id, box[0], box[1])
            bx1, by1 = _norm_xy(map_id, box[2], box[3])
            box_norm = [round(bx0, 4), round(by0, 4), round(bx1, 4), round(by1, 4)]
            dg_floor_ids = []
            for fl in dg.get("floors") or []:
                fkey = str(fl.get("key") or "main")
                fid = f"{dg_key}-{fkey}"
                fname_en = str(fl.get("name") or fid)
                fname_ko = mcfg["floor_ko"].get(fid, fname_en)
                tile_info = _probe_existing_tiles(map_id, mf_slug, fid, box, offline_only=offline_only)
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

        primary_dg = dungeons_meta[0] if dungeons_meta else None
        primary_box = primary_dg["box_px"] if primary_dg else [0, 0, 4096, 4096]
        default_dg_floor = primary_dg["floor_ids"][0] if primary_dg and primary_dg["floor_ids"] else "surface"

        sub_meta: dict[str, tuple[str, str, str]] = {}
        for cat in mf_data.get("categories") or []:
            ck = str(cat.get("key") or "")
            cn = str(cat.get("name") or ck)
            for sub in cat.get("subs") or []:
                sk = str(sub.get("key") or "")
                sub_meta[sk] = (ck, cn, str(sub.get("name") or sk))

        subs = mf_data.get("subs") or []
        names = mf_data.get("names") or []

        # Build MetaForge spatial floor references so every Companion pin inherits exact `z=4` floor alignment
        mf_all_refs: list[tuple[float, float, str]] = []
        mf_miniboss_refs: list[tuple[float, float, str]] = []
        for p in mf_data.get("pins") or []:
            if not isinstance(p, list) or len(p) < 5:
                continue
            lat_r = float(p[1])
            lng_r = float(p[2])
            sk_r = str(subs[int(p[3])]) if int(p[3]) < len(subs) else ""
            fidx_r = int(p[5]) if len(p) > 5 and p[5] is not None else 0
            fid_r = floor_idx_to_id.get(fidx_r, "surface")
            mf_all_refs.append((lng_r, lat_r, fid_r))
            if "miniboss" in sk_r.lower():
                mf_miniboss_refs.append((lng_r, lat_r, fid_r))

        landmarks_here = list(map_landmarks_all.get(map_id) or [])
        # Include MetaForge-only map labels (`Pierrot's Holm`, `Vautrin's Orchard`, `Corbelle's Copse`) in landmark resolver
        existing_lm_names = {str(lm.get("label") or "").strip().lower() for lm in landmarks_here}
        for mfl in mf_data.get("labels") or []:
            txt = str(mfl.get("text") or "").strip()
            if txt and txt.lower() not in existing_lm_names:
                lx, ly = _norm_xy(map_id, float(mfl.get("lng") or 2048.0), float(mfl.get("lat") or 2048.0))
                landmarks_here.append({"label": txt.upper(), "nx": lx, "ny": ly})
                existing_lm_names.add(txt.lower())

        def _nearest_landmark_ko(nx_v: float, ny_v: float) -> str:
            if not landmarks_here:
                return ""
            best_lm = min(
                landmarks_here,
                key=lambda lm: math.hypot(float(lm.get("nx", 0.5)) - nx_v, float(lm.get("ny", 0.5)) - ny_v),
            )
            raw_lbl = str(best_lm.get("label") or "").strip().upper()
            return LANDMARK_KO_SHORT.get(raw_lbl, raw_lbl.title())

        def _resolve_hc_floor(cx: float, cy: float, cz: float | None, dlevel_raw: str) -> str:
            dlevel = (dlevel_raw or "").strip().lower()
            # Open-air surface levels (`camp` on The Pit z > 1750, `ground`/`upper_floors` chateau surface):
            # only enter a dungeon floor if MetaForge explicitly placed an underground (`bfl != "surface"`) pin at that exact spot!
            if dlevel in ("camp", "ground", "upper_floors"):
                if dlevel == "camp" and cz is not None and cz > 1750.0:
                    return "surface"
                if mf_all_refs:
                    dg_only = [r for r in mf_all_refs if r[2] != "surface"]
                    if dg_only:
                        bx_d, by_d, bfl_d = min(dg_only, key=lambda r: math.hypot(r[0] - cx, r[1] - cy))
                        if math.hypot(bx_d - cx, by_d - cy) <= 16.0:
                            return bfl_d
                return "surface"
            if dlevel and primary_dg:
                dg_key = primary_dg["dungeon_key"]
                if dlevel in ("entrance", "upper", "galleries"):
                    cand = f"{dg_key}-upper"
                elif dlevel == "middle":
                    cand = f"{dg_key}-middle"
                elif dlevel in ("lower", "bottom"):
                    cand = f"{dg_key}-lower"
                elif dlevel == "cellars":
                    cand = f"{dg_key}-main"
                else:
                    cand = ""
                if cand and any(f["floor_id"] == cand for f in floors):
                    # Refine against nearest MetaForge dungeon pin if within 22px (e.g. upper vs middle transition)
                    if mf_all_refs:
                        dg_only = [r for r in mf_all_refs if r[2] != "surface"]
                        if dg_only:
                            bx, by, bfl = min(dg_only, key=lambda r: math.hypot(r[0] - cx, r[1] - cy))
                            if math.hypot(bx - cx, by - cy) <= 22.0:
                                return bfl
                    return cand
            if not _in_box(cx, cy, primary_box, pad=220.0):
                return "surface"
            if mf_all_refs:
                bx, by, bfl = min(mf_all_refs, key=lambda r: math.hypot(r[0] - cx, r[1] - cy))
                if math.hypot(bx - cx, by - cy) <= 18.0:
                    return bfl
            if cz is not None and cz < -2700.0 and primary_dg:
                return _classify_z_floor(cz, mcfg["z_floor_rules"], default_dg_floor)
            return "surface"

        tactical_pins: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str, int, int]] = set()
        corridor_by_floor: dict[str, list[list[float]]] = {}

        def add_tpin(pin: dict[str, Any], grid_div: int = 240) -> bool:
            sig = (pin["kind"], pin["floor_id"], int(round(pin["nx"] * grid_div)), int(round(pin["ny"] * grid_div)))
            if sig in seen_keys:
                return False
            seen_keys.add(sig)
            tactical_pins.append(pin)
            return True

        def has_nearby_tpin(kind_set: set[str], floor_id: str, nx_v: float, ny_v: float, tol_norm: float = 0.0056) -> bool:
            for tp in tactical_pins:
                if tp["kind"] in kind_set and (tp["floor_id"] == floor_id or floor_id == "*"):
                    if math.hypot(tp["nx"] - nx_v, tp["ny"] - ny_v) <= tol_norm:
                        return True
            return False

        # ------------------------------------------------------------------
        # PASS 1: HUNGER Companion rich tactical records (exact key names, named loose items, extractions, spawns, traps, breakables, bosses)
        # ------------------------------------------------------------------
        key_spawn_counts: dict[str, int] = {}
        loose_item_counts: dict[str, tuple[str, str, int]] = {}
        seen_boss_xyz: set[tuple[int, int, int]] = set()
        map_boss_count = 0

        guide_extractions = map_extractions_all.get(map_id) or []

        for pt in comp_data.get("points") or []:
            ptype = str(pt.get("point_type") or "")
            cx = float(pt.get("x") or 0.0)
            cy = float(pt.get("y") or 0.0)
            cz = float(pt["z"]) if pt.get("z") is not None else None

            if ptype == "miniboss":
                cz_val = cz if cz is not None else 0.0
                xyz_sig = (int(round(cx)), int(round(cy)), int(round(cz_val)))
                if xyz_sig in seen_boss_xyz:
                    continue
                seen_boss_xyz.add(xyz_sig)

                fl_id = "surface"
                if mf_miniboss_refs:
                    bx_m, by_m, bfl_m = min(mf_miniboss_refs, key=lambda r: math.hypot(r[0] - cx, r[1] - cy))
                    if math.hypot(bx_m - cx, by_m - cy) <= 28.0:
                        fl_id = bfl_m
                if fl_id == "surface":
                    dlevel = str(pt.get("dungeon_level") or "").strip().lower()
                    ctype = str(pt.get("container_type") or "")
                    # Note: on Sombre Forest The Pit, `dlevel == "camp"` (`z > +1750`) is the open-air surface crater camp!
                    is_open_surface_level = dlevel in ("ground", "upper_floors") or (dlevel == "camp" and cz_val > 1750.0)
                    is_dg_boss = (not is_open_surface_level) and (
                        bool(dlevel) or "_Miniboss" in ctype or str(pt.get("title") or "") == "Dungeon (miniboss)"
                    )
                    if is_dg_boss and primary_dg:
                        dg_key = primary_dg["dungeon_key"]
                        if dlevel in ("entrance", "upper", "camp", "galleries"):
                            cand = f"{dg_key}-upper"
                        elif dlevel == "middle":
                            cand = f"{dg_key}-middle"
                        elif dlevel in ("lower", "bottom"):
                            cand = f"{dg_key}-lower"
                        elif dlevel == "cellars":
                            cand = f"{dg_key}-main"
                        else:
                            cand = _classify_z_floor(cz_val, mcfg["z_floor_rules"], default_dg_floor)
                        fl_id = cand if any(f["floor_id"] == cand for f in floors) else _classify_z_floor(
                            cz_val, mcfg["z_floor_rules"], default_dg_floor
                        )

                nx, ny = _norm_xy(map_id, cx, cy)
                sq_nx, sq_ny = _clamp_sqlite_xy(nx, ny)
                lm_ko = _nearest_landmark_ko(nx, ny)
                fl_ko = mcfg["floor_ko"].get(fl_id, "지상")
                is_ug = fl_id != "surface"
                short_fl = fl_ko.split("(")[0].strip()
                pin_name_ko = (
                    f"지하 보스 ({short_fl})"
                    if is_ug
                    else (f"보스 스폰 ({lm_ko})" if lm_ko else "보스 스폰")
                )
                note_ko = (
                    f"{'지하 던전 ' + short_fl if is_ug else ('지상 · ' + lm_ko if lm_ko else '지상')} 보스런 지점 · "
                    "야수(Brute) 49% / 침흘리개(Drooler) 49% / 정예(역청피부·창백한 귀부인) 2% · "
                    "주요 드롭: 야수의 발·침흘리개의 턱·정예 트로피·은/던전 열쇠 (HUNGER Companion)"
                )
                tactical_pins.append(
                    {
                        "pin_id": f"hc:boss:{pt.get('id')}",
                        "kind": "boss_spawn",
                        "floor_id": fl_id,
                        "name_ko": pin_name_ko,
                        "name_en": "Dungeon Miniboss" if is_ug else "Miniboss",
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "z": round(cz_val, 1),
                        "note_ko": note_ko,
                        "source": "HUNGER Companion",
                    }
                )
                new_boss_points.append(
                    {
                        "point_id": f"bossspawn:{map_id}:{pt.get('id')}",
                        "source_kind": "container",
                        "source_slug": "boss_spawn:miniboss",
                        "source_name_ko": pin_name_ko,
                        "item_id": "",
                        "map_id": map_id,
                        "floor_id": fl_id,
                        "nx": sq_nx,
                        "ny": sq_ny,
                        "spawn_chance_pct": 100.0,
                        "per_open_pct": None,
                        "note_ko": note_ko,
                    }
                )
                map_boss_count += 1
                continue

            if ptype in COMBAT_CATS:
                continue

            nx, ny = _norm_xy(map_id, cx, cy)
            sq_nx, sq_ny = _clamp_sqlite_xy(nx, ny)
            title = str(pt.get("title") or pt.get("name") or "").strip()
            fl_id = _resolve_hc_floor(cx, cy, cz, str(pt.get("dungeon_level") or ""))
            fl_ko_short = mcfg["floor_ko"].get(fl_id, "지상").split("(")[0].strip()
            lm_ko = _nearest_landmark_ko(nx, ny)

            if ptype == "extraction":
                en_lbl = title or "Dirigible Extraction"
                if en_lbl == "Dirigible Extraction" and guide_extractions:
                    nearest_ex = min(
                        guide_extractions,
                        key=lambda ge: math.hypot(float(ge.get("nx", 0.5)) - nx, float(ge.get("ny", 0.5)) - ny),
                    )
                    if math.hypot(float(nearest_ex.get("nx", 0.5)) - nx, float(nearest_ex.get("ny", 0.5)) - ny) <= 0.015:
                        en_lbl = str(nearest_ex.get("label_en") or en_lbl)
                ko_lbl = DIRIGIBLE_KO.get(en_lbl) or (f"{lm_ko} 비행선 탈출구" if lm_ko else "비행선 탈출구")
                add_tpin(
                    {
                        "pin_id": f"hc:extract:{pt.get('id')}",
                        "kind": "extraction",
                        "floor_id": "surface",
                        "name_ko": ko_lbl,
                        "name_en": en_lbl,
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "z": round(cz, 1) if cz is not None else None,
                        "note_ko": f"{ko_lbl} ({en_lbl}) · 레이드당 무작위 2곳 개방: 1차 5~7분 · 2차 20~35분 (+조건부 비밀 탈출 1곳)",
                        "source": "HUNGER Companion",
                    }
                )
            elif ptype == "spawn":
                sp_ko = f"시작 스폰 ({lm_ko})" if lm_ko else "레이드 시작 스폰"
                add_tpin(
                    {
                        "pin_id": f"hc:spawn:{pt.get('id')}",
                        "kind": "player_spawn",
                        "floor_id": "surface",
                        "name_ko": sp_ko,
                        "name_en": "Player Spawn",
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "z": round(cz, 1) if cz is not None else None,
                        "note_ko": f"레이드 진입 후보 시작 지점 · {lm_ko or mcfg['name_ko']}",
                        "source": "HUNGER Companion",
                    }
                )
            elif ptype == "key":
                ki, kko = _key_meta(title)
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
                        "note_ko": f"희귀 열쇠 고정 스폰 ({fl_ko_short} · HUNGER Companion)",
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
                            "source_name_ko": f"{kko} 고정 스폰 ({fl_ko_short})",
                            "item_id": ki,
                            "map_id": map_id,
                            "floor_id": fl_id,
                            "nx": sq_nx,
                            "ny": sq_ny,
                            "spawn_chance_pct": 100.0,
                            "per_open_pct": None,
                            "note_ko": f"{fl_ko_short} · 희귀 열쇠 월드 스폰",
                        }
                    )
            elif ptype == "lock":
                req_key_raw = str(pt.get("req_key_name") or pt.get("loot_table") or title)
                ki, kko = _key_meta(req_key_raw)
                low_t = title.lower()
                is_dg_vault = any(w in low_t for w in ("bishop", "bloodbox", "ambrose"))
                is_dg_entrance = low_t == "locked door" and ki in (
                    "ID_Key_U_Undercroft",
                    "ID_Key_U_JacquesFolly",
                    "ID_Key_U_ThePit",
                )
                if is_dg_entrance:
                    for tf in ("surface", default_dg_floor):
                        add_tpin(
                            {
                                "pin_id": f"hc:ent:{pt.get('id')}:{tf}",
                                "kind": "entrance",
                                "floor_id": tf,
                                "name_ko": f"던전 입구 ({kko} 필요)",
                                "name_en": f"Dungeon Entrance ({req_key_raw})",
                                "item_id": ki,
                                "required_key_ko": kko,
                                "nx": nx,
                                "ny": ny,
                                "z": round(cz, 1) if cz is not None else None,
                                "note_ko": f"잠금 던전 입구 · 필요 열쇠: {kko}",
                                "source": "HUNGER Companion",
                            }
                        )
                elif is_dg_vault:
                    add_tpin(
                        {
                            "pin_id": f"hc:vault:{pt.get('id')}",
                            "kind": "vault",
                            "floor_id": fl_id if fl_id != "surface" else default_dg_floor,
                            "name_ko": SUB_KO_TRANSLATIONS.get(title, title),
                            "name_en": title,
                            "item_id": ki,
                            "required_key_ko": kko,
                            "nx": nx,
                            "ny": ny,
                            "z": round(cz, 1) if cz is not None else None,
                            "note_ko": f"던전 전설 금고 · 필요 열쇠: {kko}",
                            "source": "HUNGER Companion",
                        }
                    )
                elif low_t == "locked door":
                    loc_ctx = fl_ko_short if fl_id != "surface" else (lm_ko or "지상")
                    add_tpin(
                        {
                            "pin_id": f"hc:ldoor:{pt.get('id')}",
                            "kind": "locked_door",
                            "floor_id": fl_id,
                            "name_ko": f"잠금문 ({kko})" if kko else "잠금문",
                            "name_en": f"Locked door ({req_key_raw})",
                            "item_id": ki,
                            "required_key_ko": kko,
                            "nx": nx,
                            "ny": ny,
                            "z": round(cz, 1) if cz is not None else None,
                            "note_ko": f"{loc_ctx} 잠금문 · 필요 열쇠: {kko or '열쇠 필요'}",
                            "source": "HUNGER Companion",
                        },
                        grid_div=360,
                    )
                else:
                    chest_ko = SUB_KO_TRANSLATIONS.get(title, title or "잠긴 상자")
                    loc_ctx = fl_ko_short if fl_id != "surface" else (lm_ko or "지상")
                    add_tpin(
                        {
                            "pin_id": f"hc:lchest:{pt.get('id')}",
                            "kind": "locked_chest",
                            "floor_id": fl_id,
                            "name_ko": f"{chest_ko} ({kko})" if kko else chest_ko,
                            "name_en": title,
                            "item_id": ki,
                            "required_key_ko": kko,
                            "nx": nx,
                            "ny": ny,
                            "z": round(cz, 1) if cz is not None else None,
                            "note_ko": f"{loc_ctx} 열쇠 보관함 · 필요 열쇠: {kko or '열쇠 필요'}",
                            "source": "HUNGER Companion",
                        },
                        grid_div=360,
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
            elif ptype == "loose":
                slug_l = str(pt.get("item_slug") or "").strip().lower()
                lt_raw = str(pt.get("loot_table") or "")
                matched_it = (
                    by_en_item.get(_norm_lookup_text(title))
                    or (by_slug_item.get(slug_l) if slug_l else None)
                    or by_slug_item.get(_slugify_en(title))
                )
                loc_ctx = fl_ko_short if fl_id != "surface" else (lm_ko or "지상")
                if matched_it:
                    iid = str(matched_it.get("id") or matched_it.get("item_id") or "")
                    iko = str(matched_it.get("ko") or title).strip()
                    ien = str(matched_it.get("en") or title).strip()
                    cat_s = str(matched_it.get("category") or "")
                    tag_ko = "도안·조리법" if cat_s.lower() == "recipes" else ("열쇠" if cat_s.lower() == "keys" else "고정 스폰")
                    pin_ko = f"{iko} ({tag_ko})"
                    note_s = f"{loc_ctx} 월드 바닥 {tag_ko} · {iko} ({ien})"
                    add_tpin(
                        {
                            "pin_id": f"hc:loose:{pt.get('id')}",
                            "kind": "loose_loot",
                            "floor_id": fl_id,
                            "name_ko": pin_ko,
                            "name_en": ien,
                            "item_id": iid,
                            "required_key_ko": "",
                            "nx": nx,
                            "ny": ny,
                            "z": round(cz, 1) if cz is not None else None,
                            "note_ko": note_s,
                            "source": "HUNGER Companion",
                        },
                        grid_div=380,
                    )
                    if iid:
                        prev_c = loose_item_counts.get(iid, (iko, ien, 0))[2]
                        loose_item_counts[iid] = (iko, ien, prev_c + 1)
                        new_loose_points.append(
                            {
                                "point_id": f"loose:{map_id}:{pt.get('id')}",
                                "source_kind": "loose",
                                "source_slug": f"loose_world:{iid.lower()}",
                                "source_name_ko": f"{iko} 바닥 스폰 ({loc_ctx})",
                                "item_id": iid,
                                "map_id": map_id,
                                "floor_id": fl_id,
                                "nx": sq_nx,
                                "ny": sq_ny,
                                "spawn_chance_pct": 100.0,
                                "per_open_pct": None,
                                "note_ko": note_s,
                            }
                        )
                else:
                    low_title = title.lower()
                    if "recipe" in lt_raw.lower():
                        gen_ko = "방어구·장비 도안 바닥 스폰"
                    else:
                        gen_ko = GENERIC_LOOSE_KO.get(low_title) or (f"{title} 바닥 스폰" if title else "바닥 전리품")
                    add_tpin(
                        {
                            "pin_id": f"hc:loose:{pt.get('id')}",
                            "kind": "loose_loot",
                            "floor_id": fl_id,
                            "name_ko": gen_ko,
                            "name_en": title or "Loose loot",
                            "item_id": "",
                            "required_key_ko": "",
                            "nx": nx,
                            "ny": ny,
                            "z": round(cz, 1) if cz is not None else None,
                            "note_ko": f"{loc_ctx} · {gen_ko}",
                            "source": "HUNGER Companion",
                        },
                        grid_div=380,
                    )
            elif ptype == "trap":
                raw_tk = str(pt.get("container_type") or title or "Explosive").strip().lower()
                t_ko, t_desc = TRAP_KO.get(raw_tk, ("위험 함정", "지면 함정 주의"))
                loc_ctx = fl_ko_short if fl_id != "surface" else (lm_ko or "지상")
                add_tpin(
                    {
                        "pin_id": f"hc:trap:{pt.get('id')}",
                        "kind": "trap",
                        "floor_id": fl_id,
                        "name_ko": f"{t_ko} ({loc_ctx})",
                        "name_en": str(pt.get("container_type") or title or "Trap"),
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "z": round(cz, 1) if cz is not None else None,
                        "note_ko": f"{loc_ctx} · {t_ko} — {t_desc}",
                        "source": "HUNGER Companion",
                    },
                    grid_div=360,
                )
            elif ptype == "breakable":
                fam = str(pt.get("fam") or "").strip().lower()
                act = str(pt.get("actor_type") or "")
                if fam == "bridge" or "Bridge" in act:
                    b_ko, b_note = "파괴 가능 다리", "파괴 가능 지름길 다리"
                elif fam == "wall" or "Wall" in act:
                    b_ko, b_note = "파괴 가능 벽", "부수고 통과 가능한 비밀 벽·지름길"
                elif fam == "cover" or "WellCover" in act:
                    b_ko, b_note = "파괴 가능 우물 덮개", "부수고 진입 가능한 우물 덮개"
                elif "ChapelWindow" in act:
                    b_ko, b_note = "파괴 가능 예배당 창문", "부수고 진입 가능한 예배당 창문"
                else:
                    b_ko, b_note = "파괴 가능 창문", "부수고 출입 가능한 창문"
                loc_ctx = fl_ko_short if fl_id != "surface" else (lm_ko or "지상")
                add_tpin(
                    {
                        "pin_id": f"hc:brk:{pt.get('id')}",
                        "kind": "breakable",
                        "floor_id": fl_id,
                        "name_ko": b_ko,
                        "name_en": title or "Breakable",
                        "item_id": "",
                        "required_key_ko": "",
                        "nx": nx,
                        "ny": ny,
                        "z": round(cz, 1) if cz is not None else None,
                        "note_ko": f"{loc_ctx} · {b_note}",
                        "source": "HUNGER Companion",
                    },
                    grid_div=360,
                )

        # ------------------------------------------------------------------
        # PASS 2: MetaForge Union — adds all MetaForge-exclusive pins (campfires, ladders, Extractor's Cache,
        # extra loose spawns, dungeon loot, corridor footprints, and any pin > ~22px from Companion!)
        # ------------------------------------------------------------------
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
            ck, _cn, sn = sub_meta.get(sk, ("other", "Other", sk))
            if ck in COMBAT_CATS:
                continue

            nx, ny = _norm_xy(map_id, lng, lat)
            fl_ko_short = mcfg["floor_ko"].get(fid, "지상").split("(")[0].strip()
            lm_ko = _nearest_landmark_ko(nx, ny)
            loc_ctx = fl_ko_short if fid != "surface" else (lm_ko or "지상")

            if fidx > 0:
                cpts = corridor_by_floor.setdefault(fid, [])
                if len(cpts) < 280:
                    cpts.append([round(nx, 4), round(ny, 4)])

            nm_low = nm.lower()
            is_dg_entrance_key = any(w in nm_low for w in ("undercroft key", "jacques folly key", "the pit key"))
            is_vault = sk in ("hg-loot-bishop-s-crypt", "hg-loot-bloodbox", "hg-loot-ambrose-s-tithe") or any(
                w in nm_low for w in ("bishop's crypt", "bloodbox", "ambrose")
            )
            is_extract = sk == "hg-extraction-dirigibles"
            is_pspawn = sk == "hg-player-spawn-player-spawns"
            is_traversal = "traversal" in sk
            is_lock = sk == "hg-lock-locked-doors"
            is_quest = ck == "hg-quest" and (fidx > 0 or "extractor" in nm_low or "extractor" in sk.lower())
            is_breakable = ck == "hg-breakable"
            is_station = ck == "hg-station"
            is_loose = ck == "hg-loose"
            is_trap = ck == "hg-trap"
            is_unlocked_dg_loot = fidx > 0 and sk in (
                "hg-loot-imperial-arsenal",
                "hg-loot-imperial-armoury",
                "hg-loot-large-strongbox",
                "hg-loot-strongbox",
                "hg-loot-reinforced-melee-weapon-chest",
                "hg-loot-reinforced-ranged-weapon-chest",
                "hg-loot-reinforced-armour-chest",
                "hg-loot-bullion-box",
                "hg-loot-large-chest",
                "hg-loot-large-medical-chest",
                "hg-loot-jewellery-box",
            )

            if is_dg_entrance_key:
                ki, kko = _key_meta(nm)
                target_floors = []
                for tf in ("surface", fid, default_dg_floor):
                    if tf not in target_floors:
                        target_floors.append(tf)
                for target_f in target_floors:
                    if not has_nearby_tpin({"entrance"}, target_f, nx, ny):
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
                vf = fid if fidx > 0 else default_dg_floor
                if not has_nearby_tpin({"vault"}, vf, nx, ny):
                    ki, kko = _key_meta(nm)
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}",
                            "kind": "vault",
                            "floor_id": vf,
                            "name_ko": SUB_KO_TRANSLATIONS.get(nm, nm),
                            "name_en": nm,
                            "item_id": ki,
                            "required_key_ko": kko,
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"던전 핵심 보물 금고 · 필요 열쇠: {kko} (MetaForge)",
                            "source": "MetaForge",
                        }
                    )
            elif is_extract:
                if not has_nearby_tpin({"extraction"}, "surface", nx, ny):
                    ko_lbl = DIRIGIBLE_KO.get(nm) or (f"{lm_ko} 비행선 탈출구" if lm_ko else "비행선 탈출구")
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}",
                            "kind": "extraction",
                            "floor_id": "surface",
                            "name_ko": ko_lbl,
                            "name_en": nm,
                            "item_id": "",
                            "required_key_ko": "",
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"{ko_lbl} · 레이드 탈출 비행선 (MetaForge)",
                            "source": "MetaForge",
                        }
                    )
            elif is_pspawn:
                if not has_nearby_tpin({"player_spawn"}, "surface", nx, ny):
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}",
                            "kind": "player_spawn",
                            "floor_id": "surface",
                            "name_ko": f"시작 스폰 ({lm_ko})" if lm_ko else "레이드 시작 스폰",
                            "name_en": nm,
                            "item_id": "",
                            "required_key_ko": "",
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"레이드 진입 후보 시작 지점 · {lm_ko or mcfg['name_ko']} (MetaForge)",
                            "source": "MetaForge",
                        }
                    )
            elif is_traversal:
                if not has_nearby_tpin({"traversal"}, fid, nx, ny):
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}",
                            "kind": "traversal",
                            "floor_id": fid,
                            "name_ko": SUB_KO_TRANSLATIONS.get(nm, SUB_KO_TRANSLATIONS.get(sn, nm)),
                            "name_en": nm,
                            "item_id": "",
                            "required_key_ko": "",
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"{loc_ctx} 층간 이동 지점 (승강기/사다리 · MetaForge)",
                            "source": "MetaForge",
                        }
                    )
            elif is_lock:
                if not has_nearby_tpin({"locked_door", "entrance"}, fid, nx, ny):
                    ki, kko = _key_meta(nm)
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}",
                            "kind": "locked_door",
                            "floor_id": fid,
                            "name_ko": f"잠금문 ({kko})" if kko and kko != nm else "잠금문",
                            "name_en": nm,
                            "item_id": ki,
                            "required_key_ko": kko if kko != nm else "",
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"{loc_ctx} 잠금문 · 필요 열쇠: {kko} (MetaForge)",
                            "source": "MetaForge",
                        },
                        grid_div=360,
                    )
            elif is_quest:
                if not has_nearby_tpin({"dungeon_quest"}, fid, nx, ny):
                    qko = SUB_KO_TRANSLATIONS.get(nm, SUB_KO_TRANSLATIONS.get(sn, nm))
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}",
                            "kind": "dungeon_quest",
                            "floor_id": fid,
                            "name_ko": qko,
                            "name_en": nm,
                            "item_id": "",
                            "required_key_ko": "",
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"{loc_ctx} 퀘스트·특수 상호작용 지점 ({sn} · MetaForge)",
                            "source": "MetaForge",
                        }
                    )
            elif is_unlocked_dg_loot:
                if not has_nearby_tpin({"dungeon_loot", "locked_chest"}, fid, nx, ny):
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
                            "note_ko": f"{loc_ctx} 던전 내부 고가치 상자 (MetaForge)",
                            "source": "MetaForge",
                        }
                    )
            elif is_station:
                if not has_nearby_tpin({"station"}, fid, nx, ny):
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}",
                            "kind": "station",
                            "floor_id": fid,
                            "name_ko": SUB_KO_TRANSLATIONS.get(nm, "타오르는 모닥불"),
                            "name_en": nm,
                            "item_id": "",
                            "required_key_ko": "",
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"{loc_ctx} 모닥불·휴식 지점 (HUNGER Companion 미표기 · MetaForge)",
                            "source": "MetaForge",
                        }
                    )
            elif is_loose:
                if not has_nearby_tpin({"loose_loot"}, fid, nx, ny):
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}",
                            "kind": "loose_loot",
                            "floor_id": fid,
                            "name_ko": f"바닥 배치 전리품 ({loc_ctx})",
                            "name_en": nm,
                            "item_id": "",
                            "required_key_ko": "",
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"{loc_ctx} 바닥 배치 전리품 (HUNGER Companion 미표기 · MetaForge)",
                            "source": "MetaForge",
                        },
                        grid_div=380,
                    )
            elif is_trap:
                if not has_nearby_tpin({"trap"}, fid, nx, ny):
                    t_ko, t_desc = TRAP_KO.get(sn.strip().lower(), ("위험 함정", "지면 함정 주의"))
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}",
                            "kind": "trap",
                            "floor_id": fid,
                            "name_ko": f"{t_ko} ({loc_ctx})",
                            "name_en": sn,
                            "item_id": "",
                            "required_key_ko": "",
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"{loc_ctx} · {t_ko} — {t_desc} (MetaForge)",
                            "source": "MetaForge",
                        },
                        grid_div=360,
                    )
            elif is_breakable:
                if not has_nearby_tpin({"breakable"}, fid, nx, ny):
                    b_ko = SUB_KO_TRANSLATIONS.get(sn, SUB_KO_TRANSLATIONS.get(nm, "파괴 가능 지형"))
                    add_tpin(
                        {
                            "pin_id": f"mf:{pid}",
                            "kind": "breakable",
                            "floor_id": fid,
                            "name_ko": b_ko,
                            "name_en": nm,
                            "item_id": "",
                            "required_key_ko": "",
                            "nx": nx,
                            "ny": ny,
                            "note_ko": f"{loc_ctx} · {b_ko} (MetaForge)",
                            "source": "MetaForge",
                        },
                        grid_div=360,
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

        # Register aggregated named world loose item/recipe/reliquary drop sources for `item_locations.json`
        for li_id, (li_ko, li_en, li_cnt) in sorted(loose_item_counts.items()):
            new_loose_sources.append(
                {
                    "item_id": li_id,
                    "source_kind": "loose",
                    "source_slug": f"loose_world:{li_id.lower()}",
                    "source_name_ko": f"{mcfg['name_ko']} 월드 바닥 스폰 ({li_ko})",
                    "source_name_en": f"{mcfg['name_en']} World Loose Spawn ({li_en})",
                    "map_id": map_id,
                    "drop_chance_pct": None,
                    "odds_label": "월드 바닥 스폰",
                    "rolls_label": "",
                    "spot_count": li_cnt,
                    "req_profession": "",
                    "req_level": 0,
                    "note_ko": f"{mcfg['name_ko']} 월드 바닥 고정/도안 스폰 ({li_cnt}곳 · HUNGER Companion)",
                }
            )

        # Register aggregated boss_spawn drop sources for `item_locations.json` (HUNGER Companion Bestiary)
        if map_boss_count > 0:
            for bi_id, bi_ko, bi_en, bi_pct, bi_odds in BOSS_DROP_ITEMS:
                new_boss_sources.append(
                    {
                        "item_id": bi_id,
                        "source_kind": "creature",
                        "source_slug": "boss_spawn:miniboss",
                        "source_name_ko": f"{mcfg['name_ko']} 보스 스폰 ({bi_ko})",
                        "source_name_en": f"{mcfg['name_en']} Miniboss Spawn ({bi_en})",
                        "map_id": map_id,
                        "drop_chance_pct": bi_pct,
                        "odds_label": bi_odds,
                        "rolls_label": "지점당 레이드 1회 출현",
                        "spot_count": map_boss_count,
                        "req_profession": "",
                        "req_level": 0,
                        "note_ko": f"{mcfg['name_ko']} 보스런 출현 지점 {map_boss_count}곳 (HUNGER Companion)",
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
            fl["boss_spawn_count"] = sum(
                1 for tp in tactical_pins if tp["floor_id"] == fid and tp["kind"] == "boss_spawn"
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
        by_kind_summary = {}
        for tp in tactical_pins:
            by_kind_summary[tp["kind"]] = by_kind_summary.get(tp["kind"], 0) + 1
        print(f"  -> {map_id}: floors={len(floors)}, tactical_pins={len(tactical_pins)}, kinds={by_kind_summary}")

    seed_doc = {
        "schema_version": 2,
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

    # Enrich `games/hunger/data/item_locations.json` with dungeon key_spawn, boss_spawn & named loose world spawns,
    # and idempotently calibrate legacy raw `/4096.0` gathering & container points to `crop_4096_v1`!
    if ITEM_LOC_SEED_PATH.is_file():
        loc = json.loads(ITEM_LOC_SEED_PATH.read_text(encoding="utf-8"))
        need_crop_cal = loc.get("coord_calibration") != "crop_4096_v1"
        base_points: list[dict[str, Any]] = []
        calibrated_base_cnt = 0
        for p in loc.get("points") or []:
            if (
                p.get("source_kind") in ("key_spawn", "boss_spawn", "loose")
                or str(p.get("source_slug") or "").startswith("boss_spawn:")
                or str(p.get("source_slug") or "").startswith("loose_world:")
            ):
                continue
            if need_crop_cal:
                pmid = str(p.get("map_id") or "")
                if pmid in MAP_CANVAS_CROP_4096:
                    x4 = float(p.get("nx") or 0.5) * 4096.0
                    y4 = float(p.get("ny") or 0.5) * 4096.0
                    cnx, cny = _norm_xy(pmid, x4, y4)
                    p["nx"], p["ny"] = _clamp_sqlite_xy(cnx, cny)
                    calibrated_base_cnt += 1
            base_points.append(p)

        loc["sources"] = [
            s
            for s in (loc.get("sources") or [])
            if s.get("source_kind") not in ("key_spawn", "boss_spawn", "loose")
            and not str(s.get("source_slug") or "").startswith("boss_spawn:")
            and not str(s.get("source_slug") or "").startswith("loose_world:")
        ]
        loc["points"] = base_points
        loc["sources"].extend(new_key_sources)
        loc["sources"].extend(new_boss_sources)
        loc["sources"].extend(new_loose_sources)
        loc["points"].extend(new_key_points)
        loc["points"].extend(new_boss_points)
        loc["points"].extend(new_loose_points)
        loc["coord_calibration"] = "crop_4096_v1"
        loc["verified_date"] = date.today().isoformat()
        ITEM_LOC_SEED_PATH.write_text(json.dumps(loc, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"[OK] Enriched {ITEM_LOC_SEED_PATH}: calibrated_base_pts={calibrated_base_cnt}, "
            f"+{len(new_key_sources)} key sources ({len(new_key_points)} pts), "
            f"+{len(new_boss_sources)} boss sources ({len(new_boss_points)} pts), "
            f"+{len(new_loose_sources)} loose world item sources ({len(new_loose_points)} pts)"
        )

    return seed_doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync multi-floor expedition & dungeon tactical map pins.")
    parser.add_argument("--offline-only", action="store_true", help="Use local cached data only (0 network requests).")
    args = parser.parse_args(argv)
    sync_all_dungeons(offline_only=args.offline_only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
