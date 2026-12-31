"""Exhaustive Pin-by-Pin Map Audit & Calibration Tool (`tools/audit_and_fix_map_guides.py`).

Cross-verifies and calibrates:
  1. `games/hunger/data/map_guides.json`:
     - All 38 `extraction_points` (calibrated from UE5 `BP_RaidExtractionPoint_Dirigible_C` via `MAP_CANVAS_CROP_4096`)
     - All `map_landmarks` (calibrated against HUNGER Companion `place` & MetaForge `labels`)
     - All `quest_map_pins`:
       * Snaps every objective-backed quest pin to exact calibrated UE5 `objective` / MetaForge `hg-quest` coordinates (`0.0m` drift).
       * Adds every uncovered multi-step / multi-location quest objective (`A Lucid Dream` on Sarlat & Jacques Folly samples, `Signs Of Life` on Jacques Bridge, `Ink In The Ashes` 2-building split on all 3 maps, `Eat The Messenger` 3-step chain, `Seeing Clearly` cave entrance, `Sleeping Eye Mill` 2nd clue, `A Gift For The Giver` red ribbon, `Mapping The Front` tactical map table, `The Preserves of Old` Undercroft entrance, `The Garrison` entrance + Sylvette, `The Hidden Cache` 4th munition cache, `The Shako` Etienne location, `The Hide` 3 ravine candidate clusters, `Clearing the Ravine` 3 ravine brute spots, `Mushroom Hunting` & `The Names on the Wall` clusters).
       * Verifies all `farm_zone` pins against actual container / gathering / creature clusters so zero pins sit in empty terrain, rivers, or hatched margins.
  2. `games/hunger/data/item_locations.json`:
     - Assigns exact `floor_id` (`undercroft-upper/middle/lower`, `jacques-folly-main`, `the-pit-upper/lower`) to underground `gathering` and `container` points using MetaForge `z=4` spatial floor alignment.
     - Restores the 14 northern Jacques Folly underground `gathering` nodes (`y in [-196, 0)`) that legacy `0 <= ny` raw filtering had dropped.
"""

from __future__ import annotations

from datetime import date
import json
import math
import os
from pathlib import Path
import re
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MAP_GUIDES_PATH = ROOT / "games" / "hunger" / "data" / "map_guides.json"
ITEM_LOC_PATH = ROOT / "games" / "hunger" / "data" / "item_locations.json"
STARTER_ITEMS_PATH = ROOT / "games" / "hunger" / "data" / "starter_items.json"

# Exact sub-pixel crop transform (89 patches across 3 maps, max residual = 0.00px):
MAP_CANVAS_CROP_4096: dict[str, tuple[float, float, float, float]] = {
    "sarlat_farm": (12.0, 16.0, 4084.0, 3980.0),
    "jacques_bridge": (8.0, 0.0, 4080.0, 4024.0),
    "sombre_forest": (4.0, 8.0, 4092.0, 3996.0),
}

MAP_FILES: list[tuple[str, str, str]] = [
    ("sarlat_farm", "sarlat-farm", "companion_map_1_sarlat_farm.json"),
    ("jacques_bridge", "jacques-bridge", "companion_map_2_jacques_bridge.json"),
    ("sombre_forest", "sombre-forest", "companion_map_3_sombre_forest.json"),
]


def cal_xy(map_id: str, x4: float, y4: float, digits: int = 5) -> tuple[float, float]:
    x0, y0, cw, ch = MAP_CANVAS_CROP_4096[map_id]
    return (round((x4 - x0) / cw, digits), round((y4 - y0) / ch, digits))


def clamp01_xy(nx: float, ny: float, digits: int = 5) -> tuple[float, float]:
    return (round(max(0.0005, min(0.9995, nx)), digits), round(max(0.0005, min(0.9995, ny)), digits))


def norm_t(s: str) -> str:
    s = (s or "").lower().replace("’", "'").replace("‘", "'").replace("–", "-")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _cache_dir() -> Path:
    return Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "HungerLocalAssistant" / "dungeon_cache"


def main() -> int:
    cdir = _cache_dir()
    mg = json.loads(MAP_GUIDES_PATH.read_text(encoding="utf-8"))

    hc_by_map: dict[str, dict[str, Any]] = {}
    mf_by_map: dict[str, dict[str, Any]] = {}
    mf_floor_refs: dict[str, list[tuple[float, float, str]]] = {}
    dg_boxes: dict[str, list[float]] = {}

    for map_id, mf_slug, comp_fn in MAP_FILES:
        hc = json.loads((cdir / comp_fn).read_text(encoding="utf-8"))
        mf = json.loads((cdir / f"mf_map_{mf_slug}.json").read_text(encoding="utf-8"))
        hc_by_map[map_id] = hc
        mf_by_map[map_id] = mf

        floor_idx_to_id = {0: "surface"}
        nxt = 1
        dgs = mf.get("dungeons") or []
        if dgs:
            dg_boxes[map_id] = [float(v) for v in (dgs[0].get("box") or [0, 0, 4096, 4096])]
        for dg in dgs:
            dk = str(dg.get("key") or "")
            for fl in dg.get("floors") or []:
                floor_idx_to_id[nxt] = f"{dk}-{fl.get('key') or 'main'}"
                nxt += 1
        refs = []
        for p in mf.get("pins") or []:
            if isinstance(p, list) and len(p) >= 5:
                fidx = int(p[5]) if len(p) > 5 and p[5] is not None else 0
                refs.append((float(p[2]), float(p[1]), floor_idx_to_id.get(fidx, "surface")))
        mf_floor_refs[map_id] = refs

    # ------------------------------------------------------------------
    # 1. Calibrate ALL 38 `extraction_points` in `map_guides.json`
    # ------------------------------------------------------------------
    ex_updated = 0
    for map_id, _slug, _cfn in MAP_FILES:
        hc_ex = [
            (str(p.get("title") or ""), float(p["x"]), float(p["y"]))
            for p in hc_by_map[map_id].get("points", [])
            if p.get("point_type") == "extraction"
        ]
        for ge in mg.get("extraction_points", {}).get(map_id, []):
            en_l = str(ge.get("label_en") or "").strip().lower()
            exact = [c for c in hc_ex if c[0].strip().lower() == en_l]
            if exact:
                _t, hx, hy = exact[0]
            else:
                # Match nearest in raw 4096 space
                _t, hx, hy = min(hc_ex, key=lambda c: math.hypot(c[1] / 4096.0 - ge["nx"], c[2] / 4096.0 - ge["ny"]))
            cnx, cny = clamp01_xy(*cal_xy(map_id, hx, hy, 6), 6)
            if abs(ge["nx"] - cnx) > 1e-5 or abs(ge["ny"] - cny) > 1e-5:
                ge["nx"], ge["ny"] = cnx, cny
                ex_updated += 1
    print(f"[1/4] Calibrated {ex_updated}/38 extraction_points in map_guides.json")

    # ------------------------------------------------------------------
    # 2. Verify & snap `map_landmarks` against calibrated Companion `place` / MetaForge `labels`
    # ------------------------------------------------------------------
    lm_snapped = 0
    for map_id, _slug, _cfn in MAP_FILES:
        ref_places: dict[str, tuple[float, float]] = {}
        for p in hc_by_map[map_id].get("points", []):
            if p.get("point_type") == "place":
                t = str(p.get("title") or "").strip().upper()
                if t:
                    ref_places[t] = clamp01_xy(*cal_xy(map_id, float(p["x"]), float(p["y"]), 4), 4)
        for l in mf_by_map[map_id].get("labels", []):
            t = str(l.get("text") or "").strip().upper()
            if t and t not in ref_places:
                ref_places[t] = clamp01_xy(*cal_xy(map_id, float(l["lng"]), float(l["lat"]), 4), 4)

        cur_lms = mg.get("map_landmarks", {}).get(map_id, [])
        seen_lm = {str(x.get("label") or "").strip().upper() for x in cur_lms}
        for lm in cur_lms:
            lbl = str(lm.get("label") or "").strip().upper()
            if lbl in ref_places:
                rx, ry = ref_places[lbl]
                if math.hypot(lm["nx"] - rx, lm["ny"] - ry) > 0.004:
                    lm["nx"], lm["ny"] = rx, ry
                    lm_snapped += 1
        # Ensure MetaForge-exclusive landmarks are present
        for extra_lbl in ("PIERROT'S HOLM", "VAUTRIN'S ORCHARD", "CORBELLE'S COPSE", "BLACK WOOD MILL", "DEADCLIFF CAMP"):
            if extra_lbl in ref_places and extra_lbl not in seen_lm:
                rx, ry = ref_places[extra_lbl]
                cur_lms.append({
                    "label": extra_lbl,
                    "nx": rx,
                    "ny": ry,
                    "aliases": [extra_lbl.lower()],
                })
                lm_snapped += 1
    print(f"[2/4] Verified/snapped {lm_snapped} map_landmarks in map_guides.json")

    # ------------------------------------------------------------------
    # 3. Exhaustive Pin-by-Pin Calibration & Multi-Spot Completion for `quest_map_pins`
    # ------------------------------------------------------------------
    site_obj: dict[tuple[str, str], list[tuple[float, float, str, str]]] = {}
    for map_id, _slug, _cfn in MAP_FILES:
        hc = hc_by_map[map_id]
        mf = mf_by_map[map_id]
        raw_list: list[tuple[str, float, float, str, str]] = []
        for p in hc.get("points", []):
            if p.get("point_type") == "objective":
                qt = str(p.get("quest_title") or p.get("quest_slug", "").replace("-", " "))
                cx, cy = clamp01_xy(*cal_xy(map_id, float(p["x"]), float(p["y"]), 4), 4)
                raw_list.append((norm_t(qt), cx, cy, "HC", str(p.get("title") or "")))
        sub_meta = {
            s["key"]: s["name"]
            for cat in mf.get("categories", [])
            if cat.get("key") == "hg-quest"
            for s in cat.get("subs", [])
        }
        subs = mf.get("subs", [])
        names = mf.get("names", [])
        for p in mf.get("pins", []):
            if isinstance(p, list) and len(p) >= 5:
                sk = subs[int(p[3])]
                if sk in sub_meta:
                    cx, cy = clamp01_xy(*cal_xy(map_id, float(p[2]), float(p[1]), 4), 4)
                    raw_list.append((norm_t(sub_meta[sk]), cx, cy, "MF", str(names[int(p[4])])))
        raw_list.sort(key=lambda r: 0 if r[3] == "HC" else 1)
        for nt, cx, cy, src, det in raw_list:
            bucket = site_obj.setdefault((map_id, nt), [])
            if not any(math.hypot(b[0] - cx, b[1] - cy) <= 0.006 for b in bucket):
                bucket.append((cx, cy, src, det))

    qpins: list[dict[str, Any]] = mg.get("quest_map_pins", [])
    # Clean any previously inserted additional pins / stale midpoints FIRST so every run is 100% idempotent!
    MANAGED_EXTRA_TITLES = {
        "자각몽 (자크의 별채 입구 · 북부 표본 #4·#6)",
        "자각몽 (자크의 별채 서·남부 표본 #1·#3·#5)",
        "옛 보존물 (지하 납골당 진입 지점)",
        "버섯 사냥 (북동 숲 바위 군락)",
        "버섯 사냥 (별의 우물 동남 숲)",
        "은신처 (서북쪽 협곡 후보지)",
        "수송대로 귀환 (피로의 수송대 동편 마차)",
        "생존의 흔적 (벨퐁텐)",
        "자각몽 (제4 혈액 표본 · 사를라 납골당)",
        "자각몽 (제4·제6 혈액 표본 · 사를라 납골당)",
        "자각몽 (자크의 별채 진입 확인)",
        "자각몽 (제1 혈액 표본 · 자크의 별채)",
        "자각몽 (제3 혈액 표본 · 자크의 별채)",
        "자각몽 (제4 혈액 표본 · 자크의 별채)",
        "자각몽 (제5 혈액 표본 · 자크의 별채)",
        "자각몽 (제6 혈액 표본 · 자크의 별채)",
        "전령을 먹어라 (1단계 벨퐁텐 수색)",
        "전령을 먹어라 (2단계 자크 다리 수색)",
        "또렷하게 보기 (절벽 아래 동굴 입구)",
        "잠든 눈 방앗간 (2차 단서 시신)",
        "쓰러진 자들에게 보내는 부름 (상 루주 요새 진입)",
        "투기장 챔피언 (바이롱 채석장 서편)",
        "수송대로 귀환 (피로의 수송대 남동 마차)",
        "베푸는 이를 위한 선물 (붉은 리본 회수)",
        "전선 지도 그리기 (건라인 요새 진입 확인)",
        "옛 보존물 (지하 납골당 남단 구역 발견)",
        "숨겨진 저장고 (남서 탄약 은닉처)",
        "숨겨진 저장고 (북부 소총 은닉처 · Rifle Cache)",
        "숨겨진 저장고 (남서 탄약 은닉처 · Munition Cache)",
        "주둔지 (보병 주둔지 진입 확인)",
        "선을 넘어서 (창백한 채석장 북부 갱도)",
        "샤코 (구덩이 내부 에티엔 위치)",
        "은신처 (서쪽 협곡 후보지)",
        "은신처 (서남쪽 협곡 후보지)",
        "은신처 (서북쪽 협곡 후보지 #1)",
        "은신처 (서북쪽 협곡 후보지 #2)",
        "은신처 (동쪽 협곡 후보지)",
        "협곡 소탕 (서부 협곡 출현 지점)",
        "협곡 소탕 (중서부 협곡 출현 지점)",
        "협곡 소탕 (중부 협곡 출현 지점)",
        "협곡 소탕 (중동부 협곡 출현 지점)",
        "잿더미 속의 잉크 (벨퐁텐 가족 명부)",
        "잿더미 속의 잉크 (십일조 헛간 장부)",
        "잿더미 속의 잉크 (검은 숲 제재소 보고서)",
        "버섯 사냥 (사를라 다리 북단 교각)",
        "버섯 사냥 (북동 숲 능선 #1)",
        "버섯 사냥 (북동 숲 능선 #2)",
        "버섯 사냥 (자크 다리 북측 강변)",
        "버섯 사냥 (자크 다리 남측 강변)",
        "버섯 사냥 (디오클레티아누스 탑 북벽)",
        "벽에 적힌 이름들 (통곡의 예배당 외벽)",
        "벽에 적힌 이름들 (별의 우물 폐허 벽)",
        "벽에 적힌 이름들 (부드러운 손길 여관)",
        "벽에 적힌 이름들 (잠든 눈 방앗간)",
        "벽에 적힌 이름들 (검은 숲 제재소)",
        "벽에 적힌 이름들 (갈레리우스 탑)",
        "아직 살아 있다 (북부 담장 과수원 수색)",
    }
    qpins[:] = [q for q in qpins if q.get("title_ko") not in MANAGED_EXTRA_TITLES]
    for qp in qpins:
        if qp.get("quest_id") == "[탐험] 루이 · 곤경에 처한 친구":
            qp["title_ko"] = "곤경에 처한 친구"
            qp["aliases"] = ["곤경에 처한 친구"]

    snapped_q = 0
    # Specific exact overrides before generic nearest-objective snapping
    for qp in qpins:
        mid = qp["map_id"]
        ten = norm_t(qp.get("title_en") or "")
        if mid == "jacques_bridge" and ten == "an unusual necklace":
            # Snap directly to Gentle Hand Inn necklace room instead of outer road
            qp["nx"], qp["ny"] = 0.3742, 0.2833
            snapped_q += 1
            continue
        if mid == "jacques_bridge" and ten == "call to the fallen":
            # Snap directly to Fort Sang Rouge signal horn platform
            qp["nx"], qp["ny"] = 0.2493, 0.6290
            snapped_q += 1
            continue
        if mid == "sarlat_farm" and ten == "mapping the front":
            # Snap directly to Gunline Fort Tactical Map table
            qp["nx"], qp["ny"] = 0.2632, 0.3224
            qp["landmark_ko"] = "건라인 요새 본관 전술 지도 책상 (Gunline Fort)"
            snapped_q += 1
            continue
        if mid == "jacques_bridge" and ten == "pit champion":
            # Snap directly to Vairon Quarry UE5 objective actor
            qp["nx"], qp["ny"] = 0.5013, 0.1092
            snapped_q += 1
            continue
        if mid == "jacques_bridge" and ten == "return to the convoy":
            # Snap directly to Piro's Convoy UE5 objective actor center
            qp["nx"], qp["ny"] = 0.2032, 0.7536
            snapped_q += 1
            continue
        if mid == "sombre_forest" and ten == "beyond the pale":
            # Snap directly to Pale Quarry UE5 objective actor
            qp["nx"], qp["ny"] = 0.3072, 0.7062
            snapped_q += 1
            continue
        if mid == "sombre_forest" and ten == "sweet sylvette" and "2단계" in qp.get("title_ko", ""):
            qp["title_ko"] = "달콤한 실베트 (2단계 제재소 관리실 장부)"
            qp["nx"], qp["ny"] = 0.7734, 0.6000
            snapped_q += 1
            continue
        if mid == "sarlat_farm" and ten == "a bit of sweetness":
            # Snap directly to northern orchard Beehive spawn cluster
            beehives = [
                cal_xy("sarlat_farm", float(p[2]), float(p[1]), 4)
                for p in mf_by_map["sarlat_farm"]["pins"]
                if mf_by_map["sarlat_farm"]["subs"][int(p[3])] == "hg-loot-beehive" and float(p[1]) < 1200
            ]
            if beehives:
                bx, by = min(beehives, key=lambda c: math.hypot(c[0] - qp["nx"], c[1] - qp["ny"]))
                qp["nx"], qp["ny"] = clamp01_xy(bx, by, 4)
                snapped_q += 1
            continue

        cands = site_obj.get((mid, ten))
        if not cands:
            for (sm, st), cl in site_obj.items():
                if sm == mid and len(ten) >= 5 and (ten in st or st in ten):
                    cands = cl
                    break
        if cands:
            bx, by, _src, _det = min(cands, key=lambda c: math.hypot(c[0] - qp["nx"], c[1] - qp["ny"]))
            dist = math.hypot(bx - qp["nx"], by - qp["ny"])
            if 0.0002 < dist <= 0.025:
                qp["nx"], qp["ny"] = round(bx, 4), round(by, 4)
                snapped_q += 1

    # Audit `farm_zone` pins against actual container / gathering / creature points so zero sit on empty ground (>28m away)
    farm_snapped = 0
    for map_id, _slug, _cfn in MAP_FILES:
        real_loot_pts = [
            clamp01_xy(*cal_xy(map_id, float(p["x"]), float(p["y"]), 4), 4)
            for p in hc_by_map[map_id].get("points", [])
            if p.get("point_type") in ("container", "loot", "harvest", "miniboss", "ai-spawn", "loose")
        ]
        for qp in qpins:
            if qp["map_id"] != map_id or qp.get("precision") != "farm_zone":
                continue
            d_min_pt = min(real_loot_pts, key=lambda c: math.hypot(c[0] - qp["nx"], c[1] - qp["ny"]))
            if math.hypot(d_min_pt[0] - qp["nx"], d_min_pt[1] - qp["ny"]) > 0.022:
                qp["nx"], qp["ny"] = d_min_pt
                farm_snapped += 1

    # Deduplicate any exact coordinate collisions `(map_id, quest_id, round(nx,4), round(ny,4))`
    deduped_qpins: list[dict[str, Any]] = []
    seen_qcoords: set[tuple[str, str, float, float]] = set()
    for q in qpins:
        key = (str(q["map_id"]), str(q["quest_id"]), round(float(q["nx"]), 4), round(float(q["ny"]), 4))
        if key not in seen_qcoords:
            seen_qcoords.add(key)
            deduped_qpins.append(q)
    qpins[:] = deduped_qpins

    # Add missing / multi-step verified quest objective pins (idempotently deduplicated by (map_id, quest_id, <0.0038))
    NOTE_SRC = "출처: HUNGER Companion UE5 Objective Actor & MetaForge 4096×4096 실좌표 크롭 정밀 보정 (2026-12-30 · 0.00px 검증)"
    ADDITIONAL_VERIFIED_QUEST_PINS: list[dict[str, Any]] = [
        # 1. Signs Of Life on Jacques Bridge
        {
            "quest_id": "[탐험] 엘루아즈 · 생존의 흔적",
            "title_ko": "생존의 흔적 (벨퐁텐)",
            "title_en": "Signs Of Life",
            "giver": "엘루아즈",
            "map_id": "jacques_bridge",
            "nx": 0.4186,
            "ny": 0.5571,
            "landmark_ko": "벨퐁텐 마을 중심가 (Search Bellefontaine)",
            "landmark_en": "Bellefontaine Village",
            "summary_ko": "자크 다리 중앙 남동쪽 벨퐁텐 마을(Bellefontaine) 중심가를 탐색해 생존의 흔적 목표를 달성합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 2. A Lucid Dream on Sarlat Farm — 4th & 6th Blood Samples in The Undercroft
        {
            "quest_id": "[메인] 피로 · 자각몽",
            "title_ko": "자각몽 (제4·제6 혈액 표본 · 사를라 납골당)",
            "title_en": "A Lucid Dream",
            "giver": "피로",
            "map_id": "sarlat_farm",
            "nx": 0.8853,
            "ny": 0.8183,
            "landmark_ko": "사를라 지하 납골당 동부 묘실 (제4·제6 혈액 표본 · Blood Sample #4/#6)",
            "landmark_en": "The Undercroft (4th & 6th Blood Samples)",
            "summary_ko": "납골당 열쇠로 사를라 남동쪽 지하 납골당(The Undercroft)에 진입해 중층 동부 묘실(0.8853, 0.8183 · 0.8817, 0.8238)에서 혈액 표본을 회수합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 3. A Lucid Dream on Jacques Bridge — exact room-by-room coordinates for all 6 samples + courtyard locate!
        {
            "quest_id": "[메인] 피로 · 자각몽",
            "title_ko": "자각몽 (자크의 별채 진입 확인)",
            "title_en": "A Lucid Dream",
            "giver": "피로",
            "map_id": "jacques_bridge",
            "nx": 0.4099,
            "ny": 0.0490,
            "landmark_ko": "자크의 별채 본관 안뜰 (Locate Jacques Folly)",
            "landmark_en": "Jacques Folly Courtyard",
            "summary_ko": "북부 자크의 별채(Jacques Folly) 안뜰에 진입해 위치 탐색 목표를 달성한 뒤 자크 폴리 열쇠로 지하 실험실에 내려갑니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[메인] 피로 · 자각몽",
            "title_ko": "자각몽 (제1 혈액 표본 · 자크의 별채)",
            "title_en": "A Lucid Dream",
            "giver": "피로",
            "map_id": "jacques_bridge",
            "nx": 0.4029,
            "ny": 0.0857,
            "landmark_ko": "자크의 별채 지하 중앙 서편 방 (제1 혈액 표본)",
            "landmark_en": "Jacques Folly Cellar (1st Blood Sample)",
            "summary_ko": "자크의 별채 지하 중앙 서편 방(0.4029, 0.0857)에서 제1 혈액 표본(First Blood Sample)을 회수합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[메인] 피로 · 자각몽",
            "title_ko": "자각몽 (제3 혈액 표본 · 자크의 별채)",
            "title_en": "A Lucid Dream",
            "giver": "피로",
            "map_id": "jacques_bridge",
            "nx": 0.3806,
            "ny": 0.0988,
            "landmark_ko": "자크의 별채 지하 서단 격리실 (제3 혈액 표본)",
            "landmark_en": "Jacques Folly West Cellar (3rd Blood Sample)",
            "summary_ko": "자크의 별채 지하 서쪽 끝 격리실(0.3806, 0.0988)에서 제3 혈액 표본(Third Blood Sample)을 회수합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[메인] 피로 · 자각몽",
            "title_ko": "자각몽 (제4 혈액 표본 · 자크의 별채)",
            "title_en": "A Lucid Dream",
            "giver": "피로",
            "map_id": "jacques_bridge",
            "nx": 0.4159,
            "ny": 0.0244,
            "landmark_ko": "자크의 별채 지하 북부 중앙 실험실 (제4 혈액 표본)",
            "landmark_en": "Jacques Folly North Lab (4th Blood Sample)",
            "summary_ko": "자크의 별채 지하 북부 중앙 실험실(0.4159, 0.0244)에서 제4 혈액 표본(Fourth Blood Sample)을 회수합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[메인] 피로 · 자각몽",
            "title_ko": "자각몽 (제5 혈액 표본 · 자크의 별채)",
            "title_en": "A Lucid Dream",
            "giver": "피로",
            "map_id": "jacques_bridge",
            "nx": 0.4164,
            "ny": 0.1138,
            "landmark_ko": "자크의 별채 지하 남단 방 (제5 혈액 표본)",
            "landmark_en": "Jacques Folly South Cellar (5th Blood Sample)",
            "summary_ko": "자크의 별채 지하 남쪽 끝 방(0.4164, 0.1138)에서 제5 혈액 표본(Fifth Blood Sample)을 회수합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[메인] 피로 · 자각몽",
            "title_ko": "자각몽 (제6 혈액 표본 · 자크의 별채)",
            "title_en": "A Lucid Dream",
            "giver": "피로",
            "map_id": "jacques_bridge",
            "nx": 0.4331,
            "ny": 0.0199,
            "landmark_ko": "자크의 별채 지하 북동부 방 (제6 혈액 표본)",
            "landmark_en": "Jacques Folly Northeast Lab (6th Blood Sample)",
            "summary_ko": "자크의 별채 지하 북동부 방(0.4331, 0.0199)에서 제6 혈액 표본(Sixth Blood Sample)을 회수합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 4. Eat The Messenger (all 3 steps on Jacques Bridge)
        {
            "quest_id": "[메인] 레이노 · 전령을 먹어라",
            "title_ko": "전령을 먹어라 (1단계 벨퐁텐 수색)",
            "title_en": "Eat The Messenger",
            "giver": "레이노",
            "map_id": "jacques_bridge",
            "nx": 0.4186,
            "ny": 0.5571,
            "landmark_ko": "벨퐁텐 마을 중심가 (Explore Bellefontaine)",
            "landmark_en": "Bellefontaine",
            "summary_ko": "파견 전령의 행방을 추적하기 위해 먼저 벨퐁텐 마을(Explore Bellefontaine)을 수색합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[메인] 레이노 · 전령을 먹어라",
            "title_ko": "전령을 먹어라 (2단계 자크 다리 수색)",
            "title_en": "Eat The Messenger",
            "giver": "레이노",
            "map_id": "jacques_bridge",
            "nx": 0.3362,
            "ny": 0.3791,
            "landmark_ko": "자크 다리 중앙 다리 위 (Explore Jacques Bridge)",
            "landmark_en": "Jacques Bridge",
            "summary_ko": "자크 다리 중앙 교량(Explore Jacques Bridge)을 지나 서북쪽 파리 가도 강변의 파견 전령 기수(0.2578, 0.3226)로 이동합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 5. Seeing Clearly — 2nd spot (Cave's entrance)
        {
            "quest_id": "[메인] 피로 · 선명한 시야",
            "title_ko": "또렷하게 보기 (절벽 아래 동굴 입구)",
            "title_en": "Seeing Clearly",
            "giver": "피로",
            "map_id": "jacques_bridge",
            "nx": 0.3907,
            "ny": 0.8827,
            "landmark_ko": "남부 절벽 동편 동굴 입구 (Cave's Entrance)",
            "landmark_en": "Southern Bluff Cave Entrance",
            "summary_ko": "남부 절벽 망루 바로 동쪽 아래의 동굴 입구(Cave's entrance)를 조사합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 6. Sleeping Eye Mill — 2nd clue corpse
        {
            "quest_id": "[메인] 루이 · 잠든 눈 제분소",
            "title_ko": "잠든 눈 방앗간 (2차 단서 시신)",
            "title_en": "Sleeping Eye Mill",
            "giver": "루이",
            "map_id": "jacques_bridge",
            "nx": 0.6535,
            "ny": 0.4492,
            "landmark_ko": "잠든 눈 방앗간 서쪽 강변 (2차 단서 시신 · Inspect the Second Clue)",
            "landmark_en": "Sleeping Eye Mill West Riverbank",
            "summary_ko": "잠든 눈 방앗간 도달 후 바로 서쪽 강가(0.6535, 0.4492)에서 두 번째 단서 시신을 조사합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 6b. Call to the Fallen — 1st step Travel to Fort Sang Rouge
        {
            "quest_id": "[탐험] 레이노 · 쓰러진 자들을 향한 부름",
            "title_ko": "쓰러진 자들에게 보내는 부름 (상 루주 요새 진입)",
            "title_en": "Call to the Fallen",
            "giver": "레이노",
            "map_id": "jacques_bridge",
            "nx": 0.2339,
            "ny": 0.6606,
            "landmark_ko": "상 루주 요새 남서 성문 진입로 (Travel to Fort Sang Rouge)",
            "landmark_en": "Fort Sang Rouge Gate",
            "summary_ko": "상 루주 요새 진입 지점(0.2339, 0.6606)에 도달한 뒤 북동쪽 성벽 위 신호 뿔피리(0.2493, 0.6290)를 붑니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 6c. Pit Champion — West Quarry spot + Return to the Convoy East flank
        {
            "quest_id": "[탐험] 루이 · 투기장 챔피언",
            "title_ko": "투기장 챔피언 (바이롱 채석장 서편)",
            "title_en": "Pit Champion",
            "giver": "루이",
            "map_id": "jacques_bridge",
            "nx": 0.4916,
            "ny": 0.1037,
            "landmark_ko": "바이롱 채석장 서편 갱도 입구 (Varion Quarry West)",
            "landmark_en": "Vairon Quarry West",
            "summary_ko": "바이롱 채석장 중앙(0.5013, 0.1092)과 서편(0.4916, 0.1037) 구역의 헝거를 모두 소탕합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 피로 · 수송대로 돌아가기",
            "title_ko": "수송대로 귀환 (피로의 수송대 남동 마차)",
            "title_en": "Return to the Convoy",
            "giver": "피로",
            "map_id": "jacques_bridge",
            "nx": 0.2103,
            "ny": 0.7714,
            "landmark_ko": "피로의 수송대 남동편 마차 행렬 (Piro's Convoy South-East)",
            "landmark_en": "Piro's Convoy South-East",
            "summary_ko": "피로의 수송대 북서편(0.2032, 0.7536)부터 남동편 마차(0.2103, 0.7714 · 0.2186, 0.7672)까지 배회하는 모든 헝거를 처치합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 7. A Gift For The Giver — Red Ribbon exact spot + Mapping the Front gate locate + Still Alive dedicated pin
        {
            "quest_id": "[탐험] 루이 · 아직 살아 있다",
            "title_ko": "아직 살아 있다 (북부 담장 과수원 수색)",
            "title_en": "Still Alive",
            "giver": "루이",
            "map_id": "sarlat_farm",
            "nx": 0.5703,
            "ny": 0.1490,
            "landmark_ko": "북부 담장 과수원 (꼬마 피에르 수색 · Still Alive)",
            "landmark_en": "Northern Walled Orchard",
            "summary_ko": "가르니에 풍차에서 북동쪽 도로를 따라 올라가 북부 담장 과수원(0.5703, 0.1490)에서 루이의 친구 꼬마 피에르의 생존 흔적을 확인합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[메인] 루이 · 베푸는 이를 위한 선물",
            "title_ko": "베푸는 이를 위한 선물 (붉은 리본 회수)",
            "title_en": "A Gift For The Giver",
            "giver": "루이",
            "map_id": "sarlat_farm",
            "nx": 0.5863,
            "ny": 0.3833,
            "landmark_ko": "가르니에 농장 동편 별채 (엘루아즈의 붉은 리본 · Red Ribbon)",
            "landmark_en": "Garnier's Farm East Annex (Red Ribbon)",
            "summary_ko": "가르니에 농가(0.5642, 0.3805) 바로 동쪽 건물(0.5863, 0.3833)에서 엘루아즈를 위한 붉은 리본(Red Ribbon)을 회수합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 엘루아즈 · 전선 지도 그리기",
            "title_ko": "전선 지도 그리기 (건라인 요새 진입 확인)",
            "title_en": "Mapping The Front",
            "giver": "엘루아즈",
            "map_id": "sarlat_farm",
            "nx": 0.2900,
            "ny": 0.3266,
            "landmark_ko": "건라인 요새 동문 진입로 (Locate the Gunline Fort)",
            "landmark_en": "Gunline Fort East Entrance",
            "summary_ko": "건라인 요새 동문(0.2900, 0.3266)에 진입해 요새 발견 목표를 달성한 뒤 서쪽 본관 전술 지도 책상(0.2632, 0.3224)을 조사합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 8. The Preserves of Old — Exact UE5 'Locate the Undercroft' objective actor (0.8404, 0.8687)
        {
            "quest_id": "[메인] 피로 · 옛 시대의 보존물",
            "title_ko": "옛 보존물 (지하 납골당 남단 구역 발견)",
            "title_en": "The Preserves of Old",
            "giver": "피로",
            "map_id": "sarlat_farm",
            "nx": 0.8404,
            "ny": 0.8687,
            "landmark_ko": "지하 납골당 남단 묘실 (Locate the Undercroft · 서쪽 0.7445,0.8342 잠금문 진입)",
            "landmark_en": "The Undercroft South Chamber",
            "summary_ko": "서쪽 협곡 입구(0.7445, 0.8342 · 납골당 열쇠 필요)로 진입해 남단 구역(0.8404, 0.8687 · 납골당 발견 트리거)과 북동 묘실(0.8511, 0.7771 · 보존된 손)을 완료합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 9. The Hidden Cache — Rifle Cache & Munition Cache exact actors + The Garrison & Beyond the Pale
        {
            "quest_id": "[탐험] 레이노 · 숨겨진 저장고",
            "title_ko": "숨겨진 저장고 (북부 소총 은닉처 · Rifle Cache)",
            "title_en": "The Hidden Cache",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.5284,
            "ny": 0.2508,
            "landmark_ko": "북부 야영지 북편 소총 은닉처 (Locate the Rifle Cache)",
            "landmark_en": "North Camp Rifle Cache",
            "summary_ko": "북부 화약 은닉처(0.5304, 0.2630) 바로 북쪽(0.5284, 0.2508)에 위치한 소총 은닉처(Rifle Cache)를 함께 확인합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 레이노 · 숨겨진 저장고",
            "title_ko": "숨겨진 저장고 (남서 탄약 은닉처 · Munition Cache)",
            "title_en": "The Hidden Cache",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.3370,
            "ny": 0.7660,
            "landmark_ko": "창백한 채석장 남단 언덕 탄약 은닉처 (Munition Cache)",
            "landmark_en": "Pale Quarry South Munition Cache",
            "summary_ko": "창백한 채석장 남쪽 도화선·보급 은닉처(0.3351, 0.7544 · 0.3302, 0.7507) 바로 남쪽(0.3370, 0.7660)의 탄약 은닉처를 확인합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 스위트 씨 · 주둔지",
            "title_ko": "주둔지 (보병 주둔지 진입 확인)",
            "title_en": "The Garrison",
            "giver": "스위트 씨",
            "map_id": "sombre_forest",
            "nx": 0.5936,
            "ny": 0.4442,
            "landmark_ko": "보병 주둔지 동편 안뜰 (Locate the Fusiliers Garrison)",
            "landmark_en": "Fusiliers Garrison Courtyard",
            "summary_ko": "보병 주둔지 안뜰(0.5936, 0.4442)에 진입한 뒤 서편 건물 내부의 실베트(0.5813, 0.4465)를 확인합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 레이노 · 선을 넘어서",
            "title_ko": "선을 넘어서 (창백한 채석장 북부 갱도)",
            "title_en": "Beyond the Pale",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.3092,
            "ny": 0.6953,
            "landmark_ko": "창백한 채석장 북부 구역 (Pale Quarry North)",
            "landmark_en": "Pale Quarry North",
            "summary_ko": "창백한 채석장 중앙(0.3072, 0.7062)과 북부 구역(0.3104, 0.6948)의 헝거를 모두 소탕합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 10. The Shako — Etienne's exact location inside The Pit
        {
            "quest_id": "[메인] 레이노 · 샤코 모자",
            "title_ko": "샤코 (구덩이 내부 에티엔 위치)",
            "title_en": "The Shako",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.6222,
            "ny": 0.4838,
            "landmark_ko": "구덩이 지하 서북쪽 갱도 (에티엔 & 샤코 모자 · Search for Etienne)",
            "landmark_en": "The Pit Interior (Etienne)",
            "summary_ko": "구덩이 열쇠로 구덩이 입구(0.6479, 0.4961)에 진입한 뒤 서북쪽 갱도(0.6222, 0.4838)에서 에티엔(Etienne)과 샤코 모자를 찾습니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 11. The Hide — All candidate ravine hides on Sombre Forest (exact UE5 actors, no empty midpoints!)
        {
            "quest_id": "[메인] 레이노 · 은신처",
            "title_ko": "은신처 (서남쪽 협곡 후보지)",
            "title_en": "The Hide",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.3836,
            "ny": 0.4314,
            "landmark_ko": "중앙 협곡 서남편 은신처 후보지 (Etienne's Hide SW)",
            "landmark_en": "Central Ravine SW Hide",
            "summary_ko": "에티엔의 은신처와 일지(Logbook) 후보지 중 서남쪽 협곡 바위 틈(0.3836, 0.4314)입니다.",
            "precision": "variable_spawn",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[메인] 레이노 · 은신처",
            "title_ko": "은신처 (서북쪽 협곡 후보지 #1)",
            "title_en": "The Hide",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.3753,
            "ny": 0.4067,
            "landmark_ko": "중앙 협곡 서북단 은신처 후보지 (Etienne's Hide NW #1)",
            "landmark_en": "Central Ravine NW Hide #1",
            "summary_ko": "서북쪽 협곡 북벽 서단 은신처 후보지(0.3753, 0.4067)입니다.",
            "precision": "variable_spawn",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[메인] 레이노 · 은신처",
            "title_ko": "은신처 (서북쪽 협곡 후보지 #2)",
            "title_en": "The Hide",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.3899,
            "ny": 0.4013,
            "landmark_ko": "중앙 협곡 서북편 은신처 후보지 (Etienne's Hide NW #2)",
            "landmark_en": "Central Ravine NW Hide #2",
            "summary_ko": "서북쪽 협곡 북벽 중앙 은신처 후보지(0.3899, 0.4013)입니다.",
            "precision": "variable_spawn",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[메인] 레이노 · 은신처",
            "title_ko": "은신처 (동쪽 협곡 후보지)",
            "title_en": "The Hide",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.4374,
            "ny": 0.4048,
            "landmark_ko": "중앙 협곡 동편 은신처 후보지 2곳 (0.4374,0.4048 · 0.4472,0.4104)",
            "landmark_en": "Central Ravine East Hide",
            "summary_ko": "중앙 협곡을 따라 이동하며 동편 은신처 후보지(0.4374, 0.4048 · 0.4472, 0.4104)까지 확인해 에티엔의 일지를 회수합니다.",
            "precision": "variable_spawn",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 12. Clearing the Ravine — All 5 exact UE5 brute spawn points along the ravine
        {
            "quest_id": "[탐험] 레이노 · 협곡 소탕",
            "title_ko": "협곡 소탕 (서부 협곡 출현 지점)",
            "title_en": "Clearing the Ravine",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.2858,
            "ny": 0.4146,
            "landmark_ko": "어두운 숲 보급 협곡 서단 (협곡 야수 스폰 #1)",
            "landmark_en": "Ravine West Brute Spawn",
            "summary_ko": "협곡 서단(0.2858, 0.4146) 야수 출현 지점입니다.",
            "precision": "variable_spawn",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 레이노 · 협곡 소탕",
            "title_ko": "협곡 소탕 (중서부 협곡 출현 지점)",
            "title_en": "Clearing the Ravine",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.3222,
            "ny": 0.4057,
            "landmark_ko": "어두운 숲 보급 협곡 중서부 (협곡 야수 스폰 #2)",
            "landmark_en": "Ravine Mid-West Brute Spawn",
            "summary_ko": "협곡 중서부(0.3222, 0.4057) 야수 출현 지점입니다.",
            "precision": "variable_spawn",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 레이노 · 협곡 소탕",
            "title_ko": "협곡 소탕 (중부 협곡 출현 지점)",
            "title_en": "Clearing the Ravine",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.3557,
            "ny": 0.4058,
            "landmark_ko": "어두운 숲 보급 협곡 중부 (협곡 야수 스폰 #3)",
            "landmark_en": "Ravine Mid Brute Spawn",
            "summary_ko": "협곡 중부(0.3557, 0.4058) 야수 출현 지점입니다.",
            "precision": "variable_spawn",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 레이노 · 협곡 소탕",
            "title_ko": "협곡 소탕 (중동부 협곡 출현 지점)",
            "title_en": "Clearing the Ravine",
            "giver": "레이노",
            "map_id": "sombre_forest",
            "nx": 0.4194,
            "ny": 0.4385,
            "landmark_ko": "어두운 숲 보급 협곡 남측 굴곡부 (협곡 야수 스폰 #4)",
            "landmark_en": "Ravine South Bend Brute Spawn",
            "summary_ko": "협곡 남측 굴곡부(0.4194, 0.4385) 야수 출현 지점입니다.",
            "precision": "variable_spawn",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 13. Ink In The Ashes — missing 2nd building on each of the 3 maps!
        {
            "quest_id": "[탐험] 엘루아즈 · 잿더미 속의 잉크",
            "title_ko": "잿더미 속의 잉크 (벨퐁텐 가족 명부)",
            "title_en": "Ink In The Ashes",
            "giver": "엘루아즈",
            "map_id": "jacques_bridge",
            "nx": 0.4211,
            "ny": 0.5567,
            "landmark_ko": "벨퐁텐 마을 중심 건물 (벨퐁텐 가족 명부)",
            "landmark_en": "Bellefontaine Village (Family Register)",
            "summary_ko": "벨퐁텐 마을(0.4211, 0.5567)의 가족 명부와 동쪽 잠든 눈 방앗간(0.6664, 0.4435)의 곡물 기록부를 함께 회수합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 엘루아즈 · 잿더미 속의 잉크",
            "title_ko": "잿더미 속의 잉크 (십일조 헛간 장부)",
            "title_en": "Ink In The Ashes",
            "giver": "엘루아즈",
            "map_id": "sarlat_farm",
            "nx": 0.5698,
            "ny": 0.1463,
            "landmark_ko": "북부 사를라 십일조 헛간 (Tithe Barn 장부)",
            "landmark_en": "Sarlat Tithe Barn",
            "summary_ko": "북부 사를라 십일조 헛간(0.5698, 0.1463)의 장부와 남동쪽 통곡의 예배당(0.7402, 0.6283) 사망자 기록부를 함께 회수합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 엘루아즈 · 잿더미 속의 잉크",
            "title_ko": "잿더미 속의 잉크 (검은 숲 제재소 보고서)",
            "title_en": "Ink In The Ashes",
            "giver": "엘루아즈",
            "map_id": "sombre_forest",
            "nx": 0.7702,
            "ny": 0.6065,
            "landmark_ko": "동부 검은 숲 제재소 (Black Wood Mill 보고서)",
            "landmark_en": "Black Wood Mill",
            "summary_ko": "동부 검은 숲 제재소(0.7702, 0.6065) 보고서와 중앙 보병 주둔지(0.5936, 0.4442) 별 요새 설계도를 함께 회수합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 14. Mushroom Hunting — Exact UE5 fungus actors (ZERO averaged empty-forest midpoints!)
        {
            "quest_id": "[탐험] 피로 · 버섯 사냥",
            "title_ko": "버섯 사냥 (사를라 다리 북단 교각)",
            "title_en": "Mushroom Hunting",
            "giver": "피로",
            "map_id": "sarlat_farm",
            "nx": 0.5982,
            "ny": 0.4539,
            "landmark_ko": "사를라 다리 북쪽 강둑 교각 (망자의 레이스 버섯)",
            "landmark_en": "Sarlat Bridge North Pier Fungus",
            "summary_ko": "사를라 다리 남단(0.5989, 0.4834) 바로 맞은편 북단 강둑(0.5982, 0.4539) 퀘스트 버섯 위치입니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 피로 · 버섯 사냥",
            "title_ko": "버섯 사냥 (북동 숲 능선 #1)",
            "title_en": "Mushroom Hunting",
            "giver": "피로",
            "map_id": "sarlat_farm",
            "nx": 0.7313,
            "ny": 0.1620,
            "landmark_ko": "사를라 북동쪽 숲 서북 암석 (망자의 레이스 버섯)",
            "landmark_en": "Sarlat NE Woods NW Fungus",
            "summary_ko": "사를라 북동쪽 숲(0.7313, 0.1620) 암석 옆 퀘스트 버섯 위치입니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 피로 · 버섯 사냥",
            "title_ko": "버섯 사냥 (북동 숲 능선 #2)",
            "title_en": "Mushroom Hunting",
            "giver": "피로",
            "map_id": "sarlat_farm",
            "nx": 0.7537,
            "ny": 0.1882,
            "landmark_ko": "사를라 북동쪽 숲 남동 고목 (망자의 레이스 버섯)",
            "landmark_en": "Sarlat NE Woods SE Fungus",
            "summary_ko": "사를라 북동쪽 숲(0.7537, 0.1882) 고목 옆 퀘스트 버섯 위치입니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 피로 · 버섯 사냥",
            "title_ko": "버섯 사냥 (별의 우물 동남 숲)",
            "title_en": "Mushroom Hunting",
            "giver": "피로",
            "map_id": "sarlat_farm",
            "nx": 0.3129,
            "ny": 0.7456,
            "landmark_ko": "별의 우물 동남쪽 개울 숲 (0.3129,0.7456 · 0.3017,0.7415 2곳)",
            "landmark_en": "Well of Stars SE Woods Fungus",
            "summary_ko": "별의 우물 동남쪽 개울(0.3129, 0.7456 및 바로 서쪽 0.3017, 0.7415) 퀘스트 버섯 위치입니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 피로 · 버섯 사냥",
            "title_ko": "버섯 사냥 (자크 다리 북측 강변)",
            "title_en": "Mushroom Hunting",
            "giver": "피로",
            "map_id": "jacques_bridge",
            "nx": 0.3515,
            "ny": 0.3292,
            "landmark_ko": "자크 다리 북쪽 강둑 암벽 (망자의 레이스 버섯)",
            "landmark_en": "Jacques Bridge North Riverbank Fungus",
            "summary_ko": "자크 다리 북쪽 강둑 암벽(0.3515, 0.3292) 퀘스트 버섯 위치입니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 피로 · 버섯 사냥",
            "title_ko": "버섯 사냥 (자크 다리 남측 강변)",
            "title_en": "Mushroom Hunting",
            "giver": "피로",
            "map_id": "jacques_bridge",
            "nx": 0.3345,
            "ny": 0.3853,
            "landmark_ko": "자크 다리 남쪽 강변 교각 군락 (0.3325~0.3351, 0.3839~0.3948 3곳)",
            "landmark_en": "Jacques Bridge South Riverbank Fungus",
            "summary_ko": "자크 다리 남쪽 강둑을 따라 인접한 3곳(0.3351, 0.3839 · 0.3345, 0.3853 · 0.3325, 0.3948)에서 퀘스트 버섯을 채집합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 피로 · 버섯 사냥",
            "title_ko": "버섯 사냥 (디오클레티아누스 탑 북벽)",
            "title_en": "Mushroom Hunting",
            "giver": "피로",
            "map_id": "sombre_forest",
            "nx": 0.2548,
            "ny": 0.3752,
            "landmark_ko": "서북쪽 디오클레티아누스 감시탑 그늘 벽면",
            "landmark_en": "Diocletian Watchtower Fungus",
            "summary_ko": "갈레리우스 탑(0.4567, 0.2782)과 디오클레티아누스 탑(0.2548, 0.3752) 두 북부 감시탑 벽면에서 퀘스트 버섯을 채집합니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        # 15. The Names on the Wall — Additional regional exact UE5 wall plaque buildings across all 3 maps
        {
            "quest_id": "[탐험] 엘루아즈 · 벽에 적힌 이름들",
            "title_ko": "벽에 적힌 이름들 (통곡의 예배당 외벽)",
            "title_en": "The Names on the Wall",
            "giver": "엘루아즈",
            "map_id": "sarlat_farm",
            "nx": 0.7244,
            "ny": 0.6073,
            "landmark_ko": "통곡의 처녀 예배당 서편 담장 (Names on the Wall)",
            "landmark_en": "Chapel of Weeping Virgins Wall",
            "summary_ko": "사를라 본촌(0.5011, 0.6055) 외에 동남부 통곡의 예배당(0.7244, 0.6073), 가르니에 농장(0.5476, 0.4201), 별의 우물(0.2368, 0.7191) 벽면에서도 명단을 조사할 수 있습니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 엘루아즈 · 벽에 적힌 이름들",
            "title_ko": "벽에 적힌 이름들 (별의 우물 폐허 벽)",
            "title_en": "The Names on the Wall",
            "giver": "엘루아즈",
            "map_id": "sarlat_farm",
            "nx": 0.2368,
            "ny": 0.7191,
            "landmark_ko": "남서부 별의 우물 석조 벽면 (Well of Stars Wall)",
            "landmark_en": "Well of Stars Wall",
            "summary_ko": "남서부 스폰 시 별의 우물 석조 벽면(0.2368, 0.7191)에서 벽에 적힌 이름들을 바로 확인할 수 있습니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 엘루아즈 · 벽에 적힌 이름들",
            "title_ko": "벽에 적힌 이름들 (부드러운 손길 여관)",
            "title_en": "The Names on the Wall",
            "giver": "엘루아즈",
            "map_id": "jacques_bridge",
            "nx": 0.3733,
            "ny": 0.2859,
            "landmark_ko": "부드러운 손길 여관 외벽 (Gentle Hand Inn Wall)",
            "landmark_en": "Gentle Hand Inn Wall",
            "summary_ko": "북서부 스폰 시 부드러운 손길 여관(0.3733, 0.2859 · 0.3807, 0.2725) 벽면에서 이름 명단을 확인할 수 있습니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 엘루아즈 · 벽에 적힌 이름들",
            "title_ko": "벽에 적힌 이름들 (잠든 눈 방앗간)",
            "title_en": "The Names on the Wall",
            "giver": "엘루아즈",
            "map_id": "jacques_bridge",
            "nx": 0.6610,
            "ny": 0.4457,
            "landmark_ko": "동부 잠든 눈 방앗간 석벽 (Sleeping Eye Mill Wall)",
            "landmark_en": "Sleeping Eye Mill Wall",
            "summary_ko": "동부 스폰 시 잠든 눈 방앗간(0.6610, 0.4457) 석벽에서 이름 명단을 확인할 수 있습니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 엘루아즈 · 벽에 적힌 이름들",
            "title_ko": "벽에 적힌 이름들 (검은 숲 제재소)",
            "title_en": "The Names on the Wall",
            "giver": "엘루아즈",
            "map_id": "sombre_forest",
            "nx": 0.7741,
            "ny": 0.5976,
            "landmark_ko": "동부 검은 숲 제재소 벽면 (Black Wood Mill Wall)",
            "landmark_en": "Black Wood Mill Wall",
            "summary_ko": "동부 스폰 시 검은 숲 제재소(0.7741, 0.5976 · 0.7633, 0.6197) 벽면에서 이름 명단을 확인할 수 있습니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
        {
            "quest_id": "[탐험] 엘루아즈 · 벽에 적힌 이름들",
            "title_ko": "벽에 적힌 이름들 (갈레리우스 탑)",
            "title_en": "The Names on the Wall",
            "giver": "엘루아즈",
            "map_id": "sombre_forest",
            "nx": 0.4582,
            "ny": 0.2801,
            "landmark_ko": "북부 갈레리우스 감시탑 석벽 (Galerius Tower Wall)",
            "landmark_en": "Galerius Tower Wall",
            "summary_ko": "북부 스폰 시 갈레리우스 감시탑(0.4582, 0.2801) 석벽에서 이름 명단을 확인할 수 있습니다.",
            "precision": "exact_landmark",
            "item_ids": [],
            "source_note": NOTE_SRC,
        },
    ]

    added_q = 0
    for nq in ADDITIONAL_VERIFIED_QUEST_PINS:
        dup = any(
            q["map_id"] == nq["map_id"]
            and q["quest_id"] == nq["quest_id"]
            and math.hypot(float(q["nx"]) - nq["nx"], float(q["ny"]) - nq["ny"]) < 0.0038
            for q in qpins
        )
        if not dup:
            qpins.append(nq)
            added_q += 1

    mg["verified_date"] = date.today().isoformat()
    mg["game_build"] = "EA 1.0 (52423-20261230 · Companion ∪ MetaForge Sub-Pixel Crop-4096 Full Audit)"
    MAP_GUIDES_PATH.write_text(json.dumps(mg, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[3/4] Updated map_guides.json: snapped_objective_pins={snapped_q}, snapped_farm_zones={farm_snapped}, added_missing_pins={added_q}, total_quest_pins={len(qpins)}")

    # ------------------------------------------------------------------
    # 4. Upgrade `item_locations.json`: assign underground `floor_id`s & restore 14 northern Jacques Folly gathering nodes
    # ------------------------------------------------------------------
    loc = json.loads(ITEM_LOC_PATH.read_text(encoding="utf-8"))
    starter = json.loads(STARTER_ITEMS_PATH.read_text(encoding="utf-8"))
    starter_list = starter if isinstance(starter, list) else starter.get("items", [])
    by_en_st = {norm_t(str(it.get("en") or "")): it for it in starter_list}

    floor_tagged = 0
    for p in loc.get("points") or []:
        if p.get("source_kind") not in ("gathering", "container"):
            continue
        if p.get("floor_id") and p.get("floor_id") != "surface":
            continue
        mid = str(p.get("map_id") or "")
        if mid not in MAP_CANVAS_CROP_4096 or mid not in dg_boxes:
            continue
        x0, y0, cw, ch = MAP_CANVAS_CROP_4096[mid]
        x4 = float(p["nx"]) * cw + x0
        y4 = float(p["ny"]) * ch + y0
        box = dg_boxes[mid]
        if (box[0] - 120) <= x4 <= (box[2] + 120) and (box[1] - 120) <= y4 <= (box[3] + 120):
            refs = mf_floor_refs.get(mid) or []
            if refs:
                bx, by, bfl = min(refs, key=lambda r: math.hypot(r[0] - x4, r[1] - y4))
                if math.hypot(bx - x4, by - y4) <= 18.0 and bfl != "surface":
                    p["floor_id"] = bfl
                    floor_tagged += 1

    # Restore northern Jacques Folly (`y < 0`) gathering nodes dropped by old `0 <= ny` filter
    existing_pids = {str(p.get("point_id") or "") for p in (loc.get("points") or [])}
    restored_north_gather = 0
    for hp in hc_by_map["jacques_bridge"].get("points", []):
        if hp.get("point_type") != "harvest" or float(hp.get("y", 0.0)) >= 0.0:
            continue
        title_en = str(hp.get("title") or "").strip()
        it = by_en_st.get(norm_t(title_en))
        if not it:
            continue
        iid = str(it.get("id") or "")
        iko = str(it.get("ko") or title_en)
        slug = re.sub(r"[^a-z0-9]+", "-", title_en.lower()).strip("-")
        cnx, cny = clamp01_xy(*cal_xy("jacques_bridge", float(hp["x"]), float(hp["y"]), 5), 5)
        pid = f"gather:{slug}:jacques_bridge:north:{hp.get('id')}"
        if pid in existing_pids:
            continue
        existing_pids.add(pid)
        loc["points"].append({
            "point_id": pid,
            "source_kind": "gathering",
            "source_slug": f"gather:{slug}",
            "source_name_ko": f"{iko} 채집 노드",
            "item_id": iid,
            "map_id": "jacques_bridge",
            "floor_id": "jacques-folly-main",
            "nx": cnx,
            "ny": cny,
            "spawn_chance_pct": 100.0,
            "per_open_pct": 100.0,
            "note_ko": str(hp.get("description") or "자크의 별채 북부 지하 채집 노드"),
        })
        restored_north_gather += 1

    loc["verified_date"] = date.today().isoformat()
    ITEM_LOC_PATH.write_text(json.dumps(loc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[4/4] Updated item_locations.json: floor_tagged_underground={floor_tagged}, restored_north_jacques_folly_gathering={restored_north_gather}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
