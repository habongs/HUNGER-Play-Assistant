"""Offline 4-Language (`KO` / `EN` / `ZH-CN` / `JA`) Canonical Dictionary & Seed Enricher.

Strictly offline (`0` network requests). Uses `tools/_hunger_4lang_glossary.py`,
`tools/_hunger_4lang_tips.py`, and local cached `metaforge_intel.sqlite3` (`HA_MF_HttpCache`,
when present) to enrich `games/hunger/data/*.json` and build `games/hunger/data/i18n_dictionary.json`.

Enforces:
  - 100% additive JSON enrichment (never removes or alters existing IDs, coordinates, prices, or Korean fields).
  - ZERO Hangul (`[가-힣]`) characters in any `en`, `zh`, or `ja` string.
  - Zero touches on personal SQLite databases.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.canonical_dictionary import ue_str_crc32
from core.metaforge_collector import default_metaforge_db_path, extract_sveltekit_nodes
from tools._hunger_4lang_glossary import (
    BRANCH_4LANG,
    CADENCE_4LANG,
    CHAIN_GROUP_4LANG,
    CHARACTER_4LANG,
    CONTAINERS_EN_ZH_JA,
    COSMETIC_MOTIFS_ZH_JA,
    DUNGEON_4LANG,
    EXTRACTS_ZH_JA,
    FLOOR_4LANG,
    GIVER_4LANG,
    ITEMS_ZH_JA,
    MAP_4LANG,
    PLACES_EN_ZH_JA,
    PRECISION_4LANG,
    PROFESSION_4LANG,
    QUEST_TITLES_ZH_JA,
    RANK_TIER_4LANG,
    SKILL_NAMES_ZH_JA,
)
from tools._hunger_4lang_tips import (
    ARCHETYPES_I18N,
    EXTRA_SKILL_SUMMARIES_I18N,
    META_BANNER_I18N,
    MUST_PICKS_REASON_I18N,
    QUEST_TIPS_I18N,
    SEED_BUILDS_I18N,
    WEAPON_PREFS_I18N,
)

HANGUL_RE = re.compile(r"[\uAC00-\uD7A3\u3131-\u318E]")


def _norm_alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _build_ci_map(d: dict[str, tuple[str, str]]) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for k, v in d.items():
        out[k.strip().lower()] = v
        out[_norm_alnum(k)] = v
    return out


ITEMS_CI = _build_ci_map(ITEMS_ZH_JA)
COSMETICS_CI = _build_ci_map(COSMETIC_MOTIFS_ZH_JA)
QUESTS_CI = _build_ci_map(QUEST_TITLES_ZH_JA)
SKILLS_CI = _build_ci_map(SKILL_NAMES_ZH_JA)
EXTRACTS_CI = _build_ci_map(EXTRACTS_ZH_JA)

PROF_RECIPE_PREFIX: dict[str, tuple[str, str]] = {
    "scavenger recipe": ("拾荒者配方", "収集家のレシピ"),
    "naturalist recipe": ("博物学家配方", "博物学者のレシピ"),
    "conservator recipe": ("文物修复师配方", "保存家のレシピ"),
    "outfitter recipe": ("军需裁缝配方", "装具職人のレシピ"),
    "physician recipe": ("医师配方", "医師のレシピ"),
    "cook recipe": ("厨师食谱", "料理人のレシピ"),
    "artificer recipe": ("巧匠配方", "工匠のレシピ"),
    "metallurgist recipe": ("冶金师配方", "冶金術師のレシピ"),
    "gunsmith recipe": ("枪匠配方", "銃鍛冶のレシピ"),
}


def resolve_item_zh_ja(en_name: str) -> tuple[str, str]:
    en_clean = (en_name or "").strip()
    if not en_clean:
        return ("", "")
    hit = ITEMS_CI.get(en_clean.lower()) or ITEMS_CI.get(_norm_alnum(en_clean))
    if hit:
        return hit
    hit_c = COSMETICS_CI.get(en_clean.lower()) or COSMETICS_CI.get(_norm_alnum(en_clean))
    if hit_c:
        return hit_c

    if " - " in en_clean:
        left, right = [x.strip() for x in en_clean.split(" - ", 1)]
        pref = PROF_RECIPE_PREFIX.get(left.lower())
        if pref:
            r_zh, r_ja = resolve_item_zh_ja(right)
            return (f"{pref[0]} - {r_zh}", f"{pref[1]} - {r_ja}")
        l_hit = (
            COSMETICS_CI.get(left.lower())
            or COSMETICS_CI.get(_norm_alnum(left))
            or ITEMS_CI.get(left.lower())
            or ITEMS_CI.get(_norm_alnum(left))
        )
        r_hit = (
            ITEMS_CI.get(right.lower())
            or ITEMS_CI.get(_norm_alnum(right))
            or COSMETICS_CI.get(right.lower())
            or COSMETICS_CI.get(_norm_alnum(right))
        )
        if l_hit and r_hit:
            return (f"{l_hit[0]} - {r_hit[0]}", f"{l_hit[1]} - {r_hit[1]}")

    raise KeyError(f"Missing zh/ja translation for item/cosmetic: {en_clean!r}")


def resolve_place_en_zh_ja(raw: str) -> tuple[str, str, str] | None:
    s = (raw or "").strip()
    if not s:
        return None
    if s in PLACES_EN_ZH_JA:
        return PLACES_EN_ZH_JA[s]
    for k, v in PLACES_EN_ZH_JA.items():
        if k.lower() == s.lower():
            return v
    return None


LANDMARK_TOKEN_ZH_JA: list[tuple[str, str, str]] = [
    ("Chapel of Weeping Virgins", "泣泪圣女礼拜堂", "涙する聖女の礼拝堂"),
    ("Chevalier's Remise Stables", "骑士马车房马厩", "シュヴァリエ馬車庫の厩舎"),
    ("Chevalier's Remise", "骑士马车房", "シュヴァリエ馬車庫"),
    ("Mr. Sweet's Woodland Retreat", "斯威特林间别墅", "スウィート氏の森の別荘"),
    ("Outskirts Quarantine Camp", "外围隔离营地", "外郭隔離野営地"),
    ("Northern Walled Orchard", "北部围墙果园", "北部の囲い果樹園"),
    ("Constantius Watchtower", "君士坦提乌斯瞭望塔", "コンスタンティウス監視塔"),
    ("Diocletian Watchtower", "戴克里先瞭望塔", "ディオクレティアヌス監視塔"),
    ("Galerius Watchtower", "伽列里乌斯瞭望塔", "ガレリウス監視塔"),
    ("Maximian Watchtower", "马克西米安瞭望塔", "マクシミアヌス監視塔"),
    ("Basin Bridge Redoubt", "盆地桥堡垒", "盆地橋堡塁"),
    ("Fusiliers Garrison", "步枪兵驻军营地", "フュジリエ駐屯地"),
    ("Voltigeurs Garrison", "散兵驻军营地", "ヴォルティジュール駐屯地"),
    ("Garnier's Windmill", "加尼耶风车", "ガルニエ風車"),
    ("Garnier's Farm", "加尼耶农场", "ガルニエ農場"),
    ("Sleeping Eye Mill", "眠眼磨坊", "眠れる目の製粉所"),
    ("Black Wood Mill", "黑木锯木厂", "ブラックウッド製材所"),
    ("Fort Sang Rouge", "红血堡垒", "サン・ルージュ砦"),
    ("Gentle Hand Inn", "温柔之手旅馆", "ジェントル・ハンド宿屋"),
    ("Cutter's Hamlet", "伐木工村落", "木こりの集落"),
    ("Jacques Bridge Tower", "雅克桥塔楼", "ジャック橋の塔"),
    ("Smith of the Underbridge", "桥下铁匠铺", "橋下の鍛冶場"),
    ("Underbridge Forge", "桥下铁匠铺", "橋下の鍛冶場"),
    ("Jacques Bridge", "雅克桥", "ジャック橋"),
    ("Jacques Folly", "雅克愚行地牢", "ジャックの愚行"),
    ("Sarlat Bridge", "萨尔拉桥", "サルラ橋"),
    ("Sarlat Farm", "萨尔拉农场", "サルラ農場"),
    ("Sarlat Village", "萨尔拉村", "サルラ村"),
    ("Sombre Forest", "幽暗森林", "ソンブルの森"),
    ("Bellefontaine Village", "贝尔方丹村", "ベルフォンテーヌ村"),
    ("Bellefontaine", "贝尔方丹村", "ベルフォンテーヌ"),
    ("Camp Lazaret", "拉扎雷医疗营地", "キャンプ・ラザレ"),
    ("Dupont Farrier", "杜邦蹄铁匠铺", "デュポン装蹄所"),
    ("Well of Stars", "星之井酒馆", "星の井戸"),
    ("Gunline Fort", "炮线堡垒", "ガンライン砦"),
    ("Carriage House", "马车库", "馬車保管庫"),
    ("Deadcliff Camp", "死崖营地", "デッドクリフ野営地"),
    ("Overrun Rearguard", "沦陷后卫阵地", "陥落した後衛陣地"),
    ("Piro's Convoy", "皮罗的车队", "ピロの輸送隊"),
    ("Vairon Quarry", "韦龙采石场", "ヴェロン採石場"),
    ("Pale Quarry", "苍白采石场", "蒼白の採石場"),
    ("Tithe Barn", "什一税谷仓", "十分の一税納屋"),
    ("Westway Stables", "西路马厩", "西街道の厩舎"),
    ("River Watchtower", "河岸瞭望塔", "川見張り塔"),
    ("Forlorn Hope", "敢死队阵地", "決死隊陣地"),
    ("Aumont Lake", "奥蒙湖", "オーモン湖"),
    ("Cold Hand River", "冷手河", "冷たい手の川"),
    ("Undercroft", "地下墓穴", "地下納骨堂"),
    ("The Pit", "深坑", "奈落の穴"),
    ("Abandoned Boat", "废弃小船", "打ち捨てられた舟"),
    ("Crashed Airship", "坠毁飞艇", "墜落した飛行船"),
    ("Eastern Gravesite", "东部墓地", "東部墓地"),
    ("Northern Gravesite", "北部墓地", "北部墓地"),
    ("Rifle Cache", "步枪藏匿箱", "小銃隠し箱"),
    ("Munition Cache", "军火藏匿箱", "弾薬隠し箱"),
    ("Prelate Castiel", "高级教士卡斯蒂尔", "高位聖職者カスティエル"),
    ("Captain Etienne's Hide", "艾蒂安上尉藏身处", "エティエンヌ大尉の隠れ家"),
    ("Silver Key", "白银钥匙", "銀の鍵"),
    ("Gold Key", "黄金钥匙", "金の鍵"),
    ("Bronze Key", "青铜钥匙", "青銅の鍵"),
    ("Red Ribbon", "红丝带", "赤いリボン"),
    ("1st Blood Sample", "第1号血液样本", "第1血液標本"),
    ("2nd Blood Sample", "第2号血液样本", "第2血液標本"),
    ("3rd Blood Sample", "第3号血液样本", "第3血液標本"),
    ("4th Blood Sample", "第4号血液样本", "第4血液標本"),
    ("5th Blood Sample", "第5号血液样本", "第5血液標本"),
    ("6th Blood Sample", "第6号血液样本", "第6血液標本"),
    ("Dungeon", "地牢", "ダンジョン"),
    ("Courtyard", "庭院", "中庭"),
    ("Cellar", "地窖", "地下室"),
    ("Medical Clinic", "医疗诊所", "診療所"),
    ("Medical Tents", "医疗帐篷", "医療天幕"),
    ("Ash Piles", "灰烬堆", "灰の山"),
    ("Kindling Piles", "引火柴堆", "焚き付けの山"),
    ("Burnt Ruins", "烧毁废墟", "焼け跡"),
    ("Family Register", "户籍名册", "家族名簿"),
    ("Upstairs", "二楼", "上階"),
    ("Workshop", "工坊", "作業場"),
    ("Walls", "外墙", "壁面"),
    ("Wall", "墙壁", "壁"),
    ("Fungus", "菌群", "菌類"),
    ("Spring", "泉眼", "湧水"),
    ("Ravine", "峡谷", "渓谷"),
    ("Forest Ridge", "林脊", "森の尾根"),
    ("Riverbank", "河岸", "川岸"),
    ("West Shore", "西岸", "西岸"),
    ("East Annex", "东侧别馆", "東別棟"),
    ("East Entrance", "东门入口", "東門入口"),
    ("Gate", "城门", "城門"),
    ("Houses", "民宅", "民家"),
]


def translate_landmark_zh_ja(landmark_en: str) -> tuple[str, str]:
    en = (landmark_en or "").strip()
    if not en:
        return ("", "")
    direct = resolve_place_en_zh_ja(en)
    if direct:
        return (direct[1], direct[2])
    zh = en
    ja = en
    for src, t_zh, t_ja in LANDMARK_TOKEN_ZH_JA:
        if src in zh:
            zh = zh.replace(src, t_zh)
        if src in ja:
            ja = ja.replace(src, t_ja)
    zh = (
        zh.replace(" Southeast of ", "东南侧 ")
        .replace(" Northeast of ", "东北侧 ")
        .replace(" South of ", "南侧 ")
        .replace(" North of ", "北侧 ")
        .replace(" West of ", "西侧 ")
        .replace(" East of ", "东侧 ")
        .replace(" Near ", " 附近 ")
        .replace(" & ", " · ")
    )
    ja = (
        ja.replace(" Southeast of ", "南東 ")
        .replace(" Northeast of ", "北東 ")
        .replace(" South of ", "南 ")
        .replace(" North of ", "北 ")
        .replace(" West of ", "西 ")
        .replace(" East of ", "東 ")
        .replace(" Near ", " 付近 ")
        .replace(" & ", "・")
    )
    return (zh.strip(), ja.strip())


def translate_tactical_pin(pin: dict[str, Any], item_map: dict[str, dict[str, Any]]) -> dict[str, str]:
    kind = str(pin.get("kind") or "").strip()
    raw_en = str(pin.get("name_en") or "").strip()
    raw_ko = str(pin.get("name_ko") or "").strip()
    item_id = str(pin.get("item_id") or "").strip()
    req_ko = str(pin.get("required_key_ko") or "").strip()

    # Required key resolution via canonical item_id or key lookup
    req_en = ""
    req_zh = ""
    req_ja = ""
    if item_id and item_id in item_map and req_ko:
        kit = item_map[item_id]
        req_en = kit["en"]
        req_zh = kit["zh"]
        req_ja = kit["ja"]
    elif req_ko:
        for kit in item_map.values():
            if kit.get("ko") == req_ko:
                req_en, req_zh, req_ja = kit["en"], kit["zh"], kit["ja"]
                break

    # Extract parenthetical qualifier from raw_ko when present, e.g. `보스 스폰 (가르니에 농장)`
    paren_ko = ""
    m_p = re.search(r"\(([^)]+)\)\s*$", raw_ko)
    if m_p:
        paren_ko = m_p.group(1).strip()

    place_hit = resolve_place_en_zh_ja(paren_ko) if paren_ko else None

    if kind == "extraction":
        zh, ja = EXTRACTS_CI.get(raw_en.lower()) or EXTRACTS_CI.get(_norm_alnum(raw_en)) or (raw_en, raw_en)
        disp_en, disp_zh, disp_ja = raw_en, zh, ja
        note_en = f"{disp_en} · 2 random extracts open per raid: Wave 1 at 5–7m · Wave 2 at 20–35m (+1 conditional secret extract)"
        note_zh = f"{disp_zh} · 每局随机开放2处：第1波 5～7分钟 · 第2波 20～35分钟（+1处条件秘密撤离点）"
        note_ja = f"{disp_ja} · レイドごとにランダム2か所開放：第1波 5〜7分・第2波 20〜35分（＋条件付き秘密脱出1か所）"
        return {
            "display_en": disp_en,
            "name_zh": disp_zh,
            "name_ja": disp_ja,
            "required_key_en": req_en,
            "required_key_zh": req_zh,
            "required_key_ja": req_ja,
            "note_en": note_en,
            "note_zh": note_zh,
            "note_ja": note_ja,
        }

    if kind == "boss_spawn":
        if raw_en == "Dungeon Miniboss":
            if place_hit:
                disp_en = f"Dungeon Miniboss ({place_hit[0]})"
                disp_zh = f"地牢头目刷新 ({place_hit[1]})"
                disp_ja = f"地下ボス出現 ({place_hit[2]})"
            else:
                disp_en, disp_zh, disp_ja = "Dungeon Miniboss", "地牢头目刷新", "地下ボス出現"
        else:
            if place_hit:
                disp_en = f"Miniboss Spawn ({place_hit[0]})"
                disp_zh = f"头目刷新点 ({place_hit[1]})"
                disp_ja = f"ボス出現地点 ({place_hit[2]})"
            else:
                disp_en, disp_zh, disp_ja = "Miniboss Spawn", "头目刷新点", "ボス出現地点"
    elif kind == "trap":
        base_map = {
            "Explosive": ("Explosive Trap", "爆炸陷阱", "爆発罠"),
            "ExplosiveBleed": ("Explosive & Bleed Trap", "爆炸流血复合陷阱", "爆発・出血複合罠"),
            "Poison": ("Poison Gas Trap", "毒气陷阱", "毒ガス罠"),
            "Bleed": ("Bleed Trap", "流血陷阱", "出血罠"),
            "Noise": ("Noise Trap", "声响警报陷阱", "騒音罠"),
        }
        b_en, b_zh, b_ja = base_map.get(raw_en, (f"{raw_en} Trap", f"{raw_en}陷阱", f"{raw_en}罠"))
        if place_hit:
            disp_en = f"{b_en} ({place_hit[0]})"
            disp_zh = f"{b_zh} ({place_hit[1]})"
            disp_ja = f"{b_ja} ({place_hit[2]})"
        else:
            disp_en, disp_zh, disp_ja = b_en, b_zh, b_ja
    elif kind == "entrance":
        if req_en:
            disp_en = f"Dungeon Entrance ({req_en})"
            disp_zh = f"地牢入口（需{req_zh}）"
            disp_ja = f"ダンジョン入口（{req_ja}が必要）"
        else:
            disp_en, disp_zh, disp_ja = "Dungeon Entrance", "地牢入口", "ダンジョン入口"
    elif kind == "key_spawn":
        k_zh, k_ja = resolve_item_zh_ja(raw_en) if (raw_en.lower() in ITEMS_CI or _norm_alnum(raw_en) in ITEMS_CI) else (req_zh or raw_en, req_ja or raw_en)
        disp_en = f"{raw_en} Spawn"
        disp_zh = f"{k_zh}刷新点"
        disp_ja = f"{k_ja}スポーン"
    elif kind == "locked_door":
        if req_en:
            disp_en = f"Locked Door ({req_en})"
            disp_zh = f"上锁门（{req_zh}）"
            disp_ja = f"施錠扉（{req_ja}）"
        else:
            disp_en, disp_zh, disp_ja = "Locked Door", "上锁门", "施錠扉"
    elif kind in ("locked_chest", "dungeon_loot", "vault"):
        slug_guess = re.sub(r"[^a-z0-9]+", "-", raw_en.lower()).strip("-")
        cont = CONTAINERS_EN_ZH_JA.get(slug_guess)
        if not cont:
            if slug_guess == "ledger":
                cont = ("Locked Ledger Box", "上锁账簿盒", "施錠された帳簿箱")
            elif slug_guess == "missives-cabinet":
                cont = ("Missives Cabinet", "公文保管柜", "書簡キャビネット")
            elif slug_guess in ("jewellery-box", "jewelry-box"):
                cont = ("Jewellery Box", "珠宝盒", "宝石箱")
            else:
                cont = (raw_en, raw_en, raw_en)
        if req_en and kind == "locked_chest":
            disp_en = f"{cont[0]} ({req_en})"
            disp_zh = f"{cont[1]}（{req_zh}）"
            disp_ja = f"{cont[2]}（{req_ja}）"
        elif kind == "vault":
            disp_en = f"{cont[0]} (Legendary Vault)"
            disp_zh = f"{cont[1]}（传奇宝库）"
            disp_ja = f"{cont[2]}（伝説金庫）"
        else:
            disp_en, disp_zh, disp_ja = cont[0], cont[1], cont[2]
    elif kind == "breakable":
        bmap = {
            "Breakable bridge": ("Breakable Bridge", "可破坏木桥", "破壊可能な橋"),
            "Breakable wall": ("Breakable Wall", "可破坏墙壁", "破壊可能な壁"),
            "Wall": ("Breakable Wall", "可破坏墙壁", "破壊可能な壁"),
            "Breakable window": ("Breakable Window", "可破坏窗户", "破壊可能な窓"),
            "Well cover": ("Breakable Well Cover", "可破坏井盖", "破壊可能な井戸蓋"),
        }
        disp_en, disp_zh, disp_ja = bmap.get(raw_en, ("Breakable Shortcut", "可破坏捷径", "破壊可能ショートカット"))
    elif kind == "traversal":
        tmap = {
            "Ladder": ("Ladder (Floor Transition)", "梯子（跨层移动）", "梯子（階層移動）"),
            "Lift": ("Lift (Floor Transition)", "升降机（跨层移动）", "昇降機（階層移動）"),
            "Stairs": ("Stairs (Floor Transition)", "楼梯（跨层移动）", "階段（階層移動）"),
        }
        disp_en, disp_zh, disp_ja = tmap.get(raw_en, ("Floor Transition", "跨层通道", "階層移動"))
    elif kind == "player_spawn":
        disp_en = "Player Spawn"
        disp_zh = "玩家出生点"
        disp_ja = "プレイヤースポーン地点"
    elif kind == "station":
        smap = {
            "Campfire": ("Campfire Rest Station", "篝火休整点", "焚き火休憩地点"),
            "Shrine": ("Shrine", "祭坛", "祠"),
        }
        disp_en, disp_zh, disp_ja = smap.get(raw_en, (raw_en or "Station", "功能设施点", "施設地点"))
    elif kind == "dungeon_quest":
        dqmap = {
            "Blood Sample": ("Blood Sample (A Lucid Dream)", "血液样本（清醒梦）", "血液標本（明晰夢）"),
            "Extractor's Cache": ("Extractor's Cache (Quest)", "撤离员藏匿箱（任务）", "回収者の隠し箱（依頼）"),
            "Interact": ("Quest Objective Point", "任务互动点", "依頼目標地点"),
            "Louis Father": ("Louis' Father Cell (The Last Prisoner)", "路易父亲牢房（最后的囚徒）", "ルイの父の独房（最後の囚人）"),
            "Preserved Hand": ("Preserved Hand (The Preserves of Old)", "防腐断手（旧日标本）", "保存処置された手（古き保存物）"),
        }
        disp_en, disp_zh, disp_ja = dqmap.get(raw_en, (raw_en or "Dungeon Quest", "地牢任务点", "ダンジョン依頼地点"))
    elif kind == "loose_loot":
        generic_loose = {
            "Ammunition": ("Loose Ammunition Spawn", "弹药地面刷新点", "弾薬床スポーン"),
            "Armour": ("Armour & Schematic Loose Spawn", "防具与图纸地面刷新点", "防具・図面床スポーン"),
            "Coins": ("Coin Loose Spawn", "钱币地面刷新点", "硬貨床スポーン"),
            "Currency": ("Currency Loose Spawn", "货币地面刷新点", "貨幣床スポーン"),
            "Materials": ("Crafting Material Loose Spawn", "制造材料地面刷新点", "製作素材床スポーン"),
            "Medicine": ("Medicine & Ampoule Loose Spawn", "医疗品与安瓿地面刷新点", "医薬品・アンプル床スポーン"),
            "Medium items": ("Medium Loot Loose Spawn", "中型战利品地面刷新点", "中型戦利品床スポーン"),
            "Small items": ("Small Loot Loose Spawn", "小型战利品地面刷新点", "小型戦利品床スポーン"),
            "Placed loot": ("Shelf / Placed Loot", "搁架摆放战利品", "棚置き戦利品"),
            "Table loot": ("Tabletop Loot", "桌面战利品", "卓上戦利品"),
            "Tavern loot": ("Tavern Loose Loot", "酒馆散落战利品", "酒場配置戦利品"),
            "Valuables": ("Valuables Loose Spawn", "贵重品地面刷新点", "貴重品床スポーン"),
            "Loose loot": ("World Loose Loot", "地面散落战利品", "床配置戦利品"),
        }
        if raw_en in generic_loose:
            b_en, b_zh, b_ja = generic_loose[raw_en]
            if place_hit:
                disp_en = f"{b_en} ({place_hit[0]})"
                disp_zh = f"{b_zh} ({place_hit[1]})"
                disp_ja = f"{b_ja} ({place_hit[2]})"
            else:
                disp_en, disp_zh, disp_ja = b_en, b_zh, b_ja
        else:
            try:
                i_zh, i_ja = resolve_item_zh_ja(raw_en)
                is_recipe = "recipe" in raw_en.lower() or " - " in raw_en
                if is_recipe:
                    disp_en = f"{raw_en} (Recipe / Schematic)"
                    disp_zh = f"{i_zh}（配方·图纸刷新）"
                    disp_ja = f"{i_ja}（レシピ・図面スポーン）"
                else:
                    disp_en = f"{raw_en} (Fixed Spawn)"
                    disp_zh = f"{i_zh}（固定刷新）"
                    disp_ja = f"{i_ja}（固定スポーン）"
            except KeyError:
                disp_en, disp_zh, disp_ja = raw_en, raw_en, raw_en
    else:
        disp_en = raw_en or kind
        disp_zh = raw_en or kind
        disp_ja = raw_en or kind

    key_suffix_en = f" · Requires: {req_en}" if req_en else ""
    key_suffix_zh = f" · 所需钥匙：{req_zh}" if req_zh else ""
    key_suffix_ja = f" · 必要鍵：{req_ja}" if req_ja else ""
    src_label = str(pin.get("source") or "MetaForge / HUNGER Companion")
    note_en = f"{disp_en}{key_suffix_en} ({src_label})"
    note_zh = f"{disp_zh}{key_suffix_zh}（{src_label}）"
    note_ja = f"{disp_ja}{key_suffix_ja}（{src_label}）"
    return {
        "display_en": disp_en,
        "name_zh": disp_zh,
        "name_ja": disp_ja,
        "required_key_en": req_en,
        "required_key_zh": req_zh,
        "required_key_ja": req_ja,
        "note_en": note_en,
        "note_zh": note_zh,
        "note_ja": note_ja,
    }


def translate_drop_source(source_kind: str, source_slug: str, source_name_en: str) -> tuple[str, str, str]:
    en = (source_name_en or "").strip()
    if source_slug in CONTAINERS_EN_ZH_JA:
        return CONTAINERS_EN_ZH_JA[source_slug]

    # Gathering node: `<Item> Node`
    if source_kind == "gathering" or en.endswith(" Node"):
        base = en[:-5].strip() if en.endswith(" Node") else en
        i_zh, i_ja = resolve_item_zh_ja(base)
        return (f"{base} Node", f"{i_zh}采集点", f"{i_ja}採集ノード")

    # Creature / miniboss spawn: `<Map> Miniboss Spawn (<Item>)`
    m_boss = re.match(r"^(.+?)\s+Miniboss Spawn\s+\((.+)\)$", en)
    if m_boss:
        m_en, it_en = m_boss.group(1).strip(), m_boss.group(2).strip()
        p_hit = resolve_place_en_zh_ja(m_en)
        m_zh = p_hit[1] if p_hit else m_en
        m_ja = p_hit[2] if p_hit else m_en
        i_zh, i_ja = resolve_item_zh_ja(it_en)
        return (en, f"{m_zh}头目掉落（{i_zh}）", f"{m_ja}ボスドロップ（{i_ja}）")

    # World loose spawn: `<Map> World Loose Spawn (<Item>)`
    m_loose = re.match(r"^(.+?)\s+World Loose Spawn\s+\((.+)\)$", en)
    if m_loose:
        m_en, it_en = m_loose.group(1).strip(), m_loose.group(2).strip()
        p_hit = resolve_place_en_zh_ja(m_en)
        m_zh = p_hit[1] if p_hit else m_en
        m_ja = p_hit[2] if p_hit else m_en
        i_zh, i_ja = resolve_item_zh_ja(it_en)
        return (en, f"{m_zh}地面刷新（{i_zh}）", f"{m_ja}ワールド配置（{i_ja}）")

    # Key spawn: `<Map> Key Spawn (<Item>)` or `<Item> Spawn`
    m_key = re.match(r"^(.+?)\s+Key Spawn\s+\((.+)\)$", en)
    if m_key:
        m_en, it_en = m_key.group(1).strip(), m_key.group(2).strip()
        p_hit = resolve_place_en_zh_ja(m_en)
        m_zh = p_hit[1] if p_hit else m_en
        m_ja = p_hit[2] if p_hit else m_en
        i_zh, i_ja = resolve_item_zh_ja(it_en)
        return (en, f"{m_zh}钥匙刷新（{i_zh}）", f"{m_ja}鍵スポーン（{i_ja}）")
    if en.endswith(" Spawn"):
        base = en[:-6].strip()
        if base.lower() in ITEMS_CI or _norm_alnum(base) in ITEMS_CI:
            i_zh, i_ja = resolve_item_zh_ja(base)
            return (en, f"{i_zh}刷新点", f"{i_ja}スポーン")

    # Direct item / container fallback
    if en.lower() in ITEMS_CI or _norm_alnum(en) in ITEMS_CI:
        i_zh, i_ja = resolve_item_zh_ja(en)
        return (en, i_zh, i_ja)

    # Clean apostrophe fix like `Foo S Bar`
    clean_en = re.sub(r"\bS\b", "'s", en)
    return (clean_en, clean_en, clean_en)


def load_cached_metaforge_4lang() -> dict[str, Any]:
    """Load cached `en`, `zh-cn`, `ja` quests, masteries, and professions from `metaforge_intel.sqlite3`."""
    out: dict[str, Any] = {"quests": {}, "nodes": {}, "trees": {}, "professions": {}}
    db_path = default_metaforge_db_path()
    if not db_path.is_file():
        return out
    conn = sqlite3.connect(str(db_path))
    try:
        def get_node(suffix: str) -> dict[str, Any] | None:
            row = conn.execute(
                "SELECT body_text FROM HA_MF_HttpCache WHERE url LIKE ? AND status_code=200",
                (f"%/{suffix}",),
            ).fetchone()
            if not row:
                return None
            nodes = [n for n in extract_sveltekit_nodes(row[0]) if n]
            return nodes[-1] if nodes else None

        for lang_key, prefix in (("en", "hunger"), ("zh", "zh-cn"), ("ja", "ja")):
            q_node = get_node(f"{prefix}/quests/__data.json")
            if q_node and "quests" in q_node:
                qs = q_node["quests"].get("quests", {})
                q_iter = qs.values() if isinstance(qs, dict) else qs
                for q in q_iter:
                    nk = _norm_alnum(q.get("name", ""))
                    if not nk:
                        continue
                    objs = [str(o.get("text") or "").strip() for o in (q.get("objectives") or []) if o.get("text")]
                    blurb = str(q.get("blurb") or "").strip()
                    summary = ("\n".join(objs) + (f"\n{blurb}" if blurb else "")).strip() if objs else blurb
                    out["quests"].setdefault(nk, {})[lang_key] = summary

            m_node = get_node(f"{prefix}/masteries/__data.json")
            if m_node and "data" in m_node:
                ns = m_node["data"].get("nodes", {})
                n_iter = ns.values() if isinstance(ns, dict) else ns
                for n in n_iter:
                    gid = str(n.get("gid") or "").strip()
                    nk = _norm_alnum(n.get("name", ""))
                    txt = str(n.get("text") or "").strip()
                    if gid and txt:
                        out["nodes"].setdefault(gid, {})[lang_key] = txt
                    if nk and txt:
                        out["nodes"].setdefault(f"name:{nk}", {})[lang_key] = txt

            p_node = get_node(f"{prefix}/professions/__data.json")
            if p_node and "data" in p_node:
                for pr in p_node["data"].get("professions", []):
                    slug = str(pr.get("slug") or "").strip().lower()
                    desc = str(pr.get("description") or "").strip()
                    if slug and desc:
                        out["professions"].setdefault(slug, {})[lang_key] = desc
    finally:
        conn.close()
    return out


def assert_no_hangul(label: str, text: str) -> None:
    if HANGUL_RE.search(text or ""):
        raise AssertionError(f"Hangul leak detected in {label}: {text!r}")


def build_all() -> dict[str, int]:
    data_dir = REPO_ROOT / "games" / "hunger" / "data"
    mf_cache = load_cached_metaforge_4lang()

    dict_entries: list[dict[str, Any]] = []
    seen_dict: set[tuple[str, str]] = set()

    def add_dict(entity_type: str, canonical_id: str, en: str, ko: str, zh: str, ja: str) -> None:
        key = (entity_type, canonical_id)
        if not canonical_id or not en or key in seen_dict:
            return
        assert_no_hangul(f"dict:{entity_type}:{canonical_id}:en", en)
        assert_no_hangul(f"dict:{entity_type}:{canonical_id}:zh", zh)
        assert_no_hangul(f"dict:{entity_type}:{canonical_id}:ja", ja)
        seen_dict.add(key)
        dict_entries.append(
            {
                "entity_type": entity_type,
                "canonical_id": canonical_id,
                "en": en,
                "ko": ko,
                "zh": zh,
                "ja": ja,
                "ue_source_hash": ue_str_crc32(en),
            }
        )

    # 1. starter_items.json (908 items)
    starter_path = data_dir / "starter_items.json"
    starter = json.loads(starter_path.read_text(encoding="utf-8"))
    item_map: dict[str, dict[str, Any]] = {}
    for it in starter["items"]:
        en = str(it["en"]).strip()
        zh, ja = resolve_item_zh_ja(en)
        assert_no_hangul(f"item:{it['id']}:zh", zh)
        assert_no_hangul(f"item:{it['id']}:ja", ja)
        it["zh"] = zh
        it["ja"] = ja
        item_map[it["id"]] = it
        add_dict("item", it["id"], en, str(it.get("ko") or ""), zh, ja)
    starter_path.write_text(json.dumps(starter, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 2. quest_chains.json (48 story chains)
    qchains_path = data_dir / "quest_chains.json"
    qchains = json.loads(qchains_path.read_text(encoding="utf-8"))
    qchains["chain_group_labels_i18n"] = CHAIN_GROUP_4LANG
    qchains["giver_i18n"] = GIVER_4LANG
    qchains["cadence_i18n"] = CADENCE_4LANG
    for c in qchains["raw_chains"]:
        ten = str(c["title_en"]).strip()
        t_zh, t_ja = QUESTS_CI[_norm_alnum(ten)]
        g_ko = str(c.get("giver") or "").strip()
        g_info = GIVER_4LANG.get(g_ko, {"en": g_ko, "zh": g_ko, "ja": g_ko})
        c["title_zh"] = t_zh
        c["title_ja"] = t_ja
        c["giver_en"] = g_info["en"]
        c["giver_zh"] = g_info["zh"]
        c["giver_ja"] = g_info["ja"]
        q_sums = mf_cache["quests"].get(_norm_alnum(ten), {})
        if q_sums.get("en"):
            c["summary_en"] = q_sums["en"]
        elif not c.get("summary_en"):
            c["summary_en"] = f"{ten} ({g_info['en']})"
        if q_sums.get("zh"):
            c["summary_zh"] = q_sums["zh"]
        elif not c.get("summary_zh"):
            c["summary_zh"] = f"{t_zh}（{g_info['zh']}）"
        if q_sums.get("ja"):
            c["summary_ja"] = q_sums["ja"]
        elif not c.get("summary_ja"):
            c["summary_ja"] = f"{t_ja}（{g_info['ja']}）"
        assert_no_hangul(f"chain:{c['quest_id']}:en", c["summary_en"])
        assert_no_hangul(f"chain:{c['quest_id']}:zh", c["summary_zh"])
        assert_no_hangul(f"chain:{c['quest_id']}:ja", c["summary_ja"])
        add_dict(
            "quest",
            c["quest_id"],
            ten,
            str(c.get("title_ko_patch") or c.get("title_ko_companion") or ""),
            t_zh,
            t_ja,
        )
    qchains_path.write_text(json.dumps(qchains, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 3. map_guides.json (3 maps, 203 quest pins, 38 extraction points)
    mguides_path = data_dir / "map_guides.json"
    mguides = json.loads(mguides_path.read_text(encoding="utf-8"))
    mguides["precision_labels_i18n"] = PRECISION_4LANG
    for mid, minfo in mguides["expedition_maps"].items():
        m4 = MAP_4LANG[mid]
        minfo["name_zh"] = m4["zh"]
        minfo["name_ja"] = m4["ja"]
        add_dict("place", mid, minfo["name_en"], minfo["name_ko"], m4["zh"], m4["ja"])
    for mid, ex_list in mguides.get("extraction_points", {}).items():
        for ex in ex_list:
            en_ex = str(ex.get("name_en") or "").strip()
            if en_ex:
                ezh, eja = EXTRACTS_CI.get(en_ex.lower()) or EXTRACTS_CI.get(_norm_alnum(en_ex)) or (en_ex, en_ex)
                ex["name_zh"] = ezh
                ex["name_ja"] = eja
    for pin in mguides["quest_map_pins"]:
        ten = str(pin["title_en"]).strip()
        t_zh, t_ja = QUESTS_CI[_norm_alnum(ten)]
        g_ko = str(pin.get("giver") or "").strip()
        g_info = GIVER_4LANG.get(g_ko, {"en": g_ko, "zh": g_ko, "ja": g_ko})
        lm_en = str(pin.get("landmark_en") or "").strip()
        lm_zh, lm_ja = translate_landmark_zh_ja(lm_en)
        pin["title_zh"] = t_zh
        pin["title_ja"] = t_ja
        pin["giver_en"] = g_info["en"]
        pin["giver_zh"] = g_info["zh"]
        pin["giver_ja"] = g_info["ja"]
        pin["landmark_zh"] = lm_zh
        pin["landmark_ja"] = lm_ja
        q_sums = mf_cache["quests"].get(_norm_alnum(ten), {})
        if q_sums.get("en"):
            pin["summary_en"] = q_sums["en"]
        elif not pin.get("summary_en"):
            pin["summary_en"] = f"{ten} — {lm_en}"
        if q_sums.get("zh"):
            pin["summary_zh"] = q_sums["zh"]
        elif not pin.get("summary_zh"):
            pin["summary_zh"] = f"{t_zh} — {lm_zh}"
        if q_sums.get("ja"):
            pin["summary_ja"] = q_sums["ja"]
        elif not pin.get("summary_ja"):
            pin["summary_ja"] = f"{t_ja} — {lm_ja}"
        assert_no_hangul(f"qpin:{pin['quest_id']}:lm_zh", lm_zh)
        assert_no_hangul(f"qpin:{pin['quest_id']}:lm_ja", lm_ja)
        assert_no_hangul(f"qpin:{pin['quest_id']}:sum_en", pin["summary_en"])
        add_dict("quest", pin["quest_id"], ten, str(pin.get("title_ko") or "").split("(")[0].strip(), t_zh, t_ja)
        if lm_en:
            place_cid = f"{pin['map_id']}:{re.sub(r'[^a-z0-9]+', '_', lm_en.lower()).strip('_')}"
            add_dict("place", place_cid, lm_en, str(pin.get("landmark_ko") or ""), lm_zh, lm_ja)
    mguides_path.write_text(json.dumps(mguides, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 4. quest_tips.json (65 tactical tips -> 4 languages + title_en index)
    qtips_path = data_dir / "quest_tips.json"
    qtips = json.loads(qtips_path.read_text(encoding="utf-8"))
    tips_ko_map: dict[str, str] = qtips["tips_by_quest_id"]
    tips_i18n: dict[str, dict[str, str]] = {}
    for qid, ko_tip in tips_ko_map.items():
        if qid not in QUEST_TIPS_I18N:
            raise KeyError(f"Missing 4-lang quest tip for {qid!r}")
        tr = QUEST_TIPS_I18N[qid]
        assert_no_hangul(f"tip:{qid}:en", tr["en"])
        assert_no_hangul(f"tip:{qid}:zh", tr["zh"])
        assert_no_hangul(f"tip:{qid}:ja", tr["ja"])
        tips_i18n[qid] = {"ko": ko_tip, "en": tr["en"], "zh": tr["zh"], "ja": tr["ja"]}

    # Also build canonical `tips_by_title_en` so pins & chains with variant Korean titles resolve tips reliably
    qid_to_title_en: dict[str, str] = {}
    for c in qchains["raw_chains"]:
        qid_to_title_en[c["quest_id"]] = c["title_en"]
    for p in mguides["quest_map_pins"]:
        qid_to_title_en.setdefault(p["quest_id"], p["title_en"])
    # Explicit aliases for quest_tips keys whose Korean title slightly differs from map_guides
    manual_tip_title_en = {
        "[메인] 엘루아즈 · 그림자를 밀어내며": "Pushing Back The Shadows",
        "[메인] 루이 · 가르동의 승부수": "Gardon's Gambit",
        "[메인] 루이 · 아이 장난": "Child's Play",
        "[메인] 루이 · 잠든 눈 제분소": "Sleeping Eye Mill",
        "[메인] 루이 · 음울한 진실": "A Sombre Revelation",
        "[메인] 피로 · 선명한 시야": "Seeing Clearly",
        "[메인] 피로 · 표본 채취": "Testing The Waters",
        "[메인] 피로 · 옛 시대의 보존물": "The Preserves of Old",
        "[메인] 레이노 · 일기 챙기기": "Sweet Secrets",
        "[메인] 레이노 · 샤코 모자": "The Shako",
        "[메인] 스위트 씨 · 길쭉한 녀석": "A Long Boy",
        "[메인] 스위트 씨 · 기묘한 목걸이": "An Unusual Necklace",
        "[메인] 스위트 씨 · 시체 수색": "Golden Smoke",
        "[일간] 엘루아즈 · 아직 호밀이 자라는 곳": "Where The Rye Still Grows",
        "[주간] 피로 · 블로트 유인하기": "Bait the Bloat",
        "[월간] 엘루아즈 · 탈출 요원의 은닉처": "The Extractor's Cache",
    }
    qid_to_title_en.update(manual_tip_title_en)
    tips_by_title_en: dict[str, dict[str, str]] = {}
    for qid, obj in tips_i18n.items():
        ten = qid_to_title_en.get(qid)
        if ten:
            tips_by_title_en[ten] = obj
    qtips["tips_i18n"] = tips_i18n
    qtips["tips_by_title_en"] = tips_by_title_en
    qtips_path.write_text(json.dumps(qtips, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 5. dungeon_maps.json (3 maps, 9 floors, 1,193 tactical pins)
    dmaps_path = data_dir / "dungeon_maps.json"
    dmaps = json.loads(dmaps_path.read_text(encoding="utf-8"))
    tactical_pin_count = 0
    for mid, mobj in dmaps["maps"].items():
        m4 = MAP_4LANG[mid]
        mobj["name_zh"] = m4["zh"]
        mobj["name_ja"] = m4["ja"]
        for dg in mobj.get("dungeons", []):
            d4 = DUNGEON_4LANG[dg["dungeon_key"]]
            dg["name_en"] = d4["en"]
            dg["name_zh"] = d4["zh"]
            dg["name_ja"] = d4["ja"]
        for fl in mobj.get("floors", []):
            f4 = FLOOR_4LANG[fl["floor_id"]]
            fl["name_en"] = f4["en"]
            fl["name_zh"] = f4["zh"]
            fl["name_ja"] = f4["ja"]
            dkey = str(fl.get("dungeon_key") or "").strip()
            if dkey and dkey in DUNGEON_4LANG:
                fl["dungeon_name_en"] = DUNGEON_4LANG[dkey]["en"]
                fl["dungeon_name_zh"] = DUNGEON_4LANG[dkey]["zh"]
                fl["dungeon_name_ja"] = DUNGEON_4LANG[dkey]["ja"]
            else:
                fl["dungeon_name_en"] = ""
                fl["dungeon_name_zh"] = ""
                fl["dungeon_name_ja"] = ""
        for tp in mobj.get("tactical_pins", []):
            tr_tp = translate_tactical_pin(tp, item_map)
            for k_tp, v_tp in tr_tp.items():
                assert_no_hangul(f"dpin:{mid}:{tp.get('pin_id')}:{k_tp}", v_tp)
                tp[k_tp] = v_tp
            tactical_pin_count += 1
    dmaps_path.write_text(json.dumps(dmaps, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 6. growth_seed.json (5 branches, 6 characters, 91 seed_skills, 106 all_tree_skills, builds, archetypes)
    gseed_path = data_dir / "growth_seed.json"
    gseed = json.loads(gseed_path.read_text(encoding="utf-8"))
    gseed["branch_labels_i18n"] = {
        bk: {"ko": f"{bv['ko']} ({bv['en']})", "en": bv["en"], "zh": bv["zh"], "ja": bv["ja"]}
        for bk, bv in BRANCH_4LANG.items()
    }
    for mb in gseed.get("mastery_branches", []):
        bk = mb["branch"]
        b4 = BRANCH_4LANG[bk]
        mb["name_zh"] = b4["zh"]
        mb["name_ja"] = b4["ja"]
        mb["focus_en"] = b4["focus_en"]
        mb["focus_zh"] = b4["focus_zh"]
        mb["focus_ja"] = b4["focus_ja"]
        add_dict("branch", bk, b4["en"], b4["ko"], b4["zh"], b4["ja"])

    char_roles_i18n = {
        "gabriel": {
            "role_en": "Balanced Vanguard & Team Sustainer",
            "role_zh": "均衡先锋 · 团队续航支援",
            "role_ja": "バランス前衛・部隊維持サポーター",
        },
        "eva": {
            "role_en": "Agile Scout & Silent Looter",
            "role_zh": "敏捷斥候 · 静音搜刮者",
            "role_ja": "俊敏スカウト・静音探索者",
        },
        "hugo": {
            "role_en": "Heavy Bruiser & Frontline Breaker",
            "role_zh": "重装猛士 · 前线破阵者",
            "role_ja": "重装ブルーザー・前線突破役",
        },
        "marie": {
            "role_en": "Field Combat Medic & Bleed Specialist",
            "role_zh": "战地医官 · 流血处决专家",
            "role_ja": "戦地衛生兵・出血処置スペシャリスト",
        },
        "otto": {
            "role_en": "Fortified Marksman & Trap Engineer",
            "role_zh": "坚甲射手 · 陷阱工兵",
            "role_ja": "重装射手・罠工兵",
        },
        "serine": {
            "role_en": "Occult Tracker & Venom Tactician",
            "role_zh": "秘术追踪者 · 毒雾战术家",
            "role_ja": "秘術追跡者・毒霧戦術家",
        },
    }
    for lc in gseed.get("living_characters", []):
        ck = lc["character_key"]
        c4 = CHARACTER_4LANG[ck]
        cr = char_roles_i18n[ck]
        lc["name_zh"] = c4["zh"]
        lc["name_ja"] = c4["ja"]
        lc["role_summary_en"] = cr["role_en"]
        lc["role_summary_zh"] = cr["role_zh"]
        lc["role_summary_ja"] = cr["role_ja"]

    for sk in gseed.get("seed_skills", []):
        sen = str(sk["name_en"]).strip()
        szh, sja = SKILLS_CI[_norm_alnum(sen)]
        sk["name_zh"] = szh
        sk["name_ja"] = sja
        mf_s = mf_cache["nodes"].get(f"name:{_norm_alnum(sen)}", {})
        ex_s = EXTRA_SKILL_SUMMARIES_I18N.get(sk["skill_id"], {})
        sk["effect_summary_en"] = mf_s.get("en") or ex_s.get("en") or sen
        sk["effect_summary_zh"] = mf_s.get("zh") or ex_s.get("zh") or szh
        sk["effect_summary_ja"] = mf_s.get("ja") or ex_s.get("ja") or sja
        assert_no_hangul(f"skill:{sk['skill_id']}:en", sk["effect_summary_en"])
        assert_no_hangul(f"skill:{sk['skill_id']}:zh", sk["effect_summary_zh"])
        assert_no_hangul(f"skill:{sk['skill_id']}:ja", sk["effect_summary_ja"])
        add_dict("skill", sk["skill_id"], sen, str(sk.get("name_ko") or "").split("(")[0].strip(), szh, sja)

    for ats in gseed.get("all_tree_skills", []):
        sen = str(ats["name_en"]).strip()
        szh, sja = SKILLS_CI[_norm_alnum(sen)]
        bk = ats["branch"]
        b4 = BRANCH_4LANG[bk]
        ats["name_zh"] = szh
        ats["name_ja"] = sja
        ats["branch_en"] = b4["en"]
        ats["branch_zh"] = b4["zh"]
        ats["branch_ja"] = b4["ja"]
        gid = str(ats.get("mf_gid") or "").strip()
        mf_s = mf_cache["nodes"].get(gid) or mf_cache["nodes"].get(f"name:{_norm_alnum(sen)}") or {}
        if mf_s.get("en"):
            ats["summary_en"] = mf_s["en"]
        ats["summary_zh"] = mf_s.get("zh") or ats.get("summary_en") or szh
        ats["summary_ja"] = mf_s.get("ja") or ats.get("summary_en") or sja
        assert_no_hangul(f"tree_skill:{ats['skill_id']}:zh", ats["summary_zh"])
        assert_no_hangul(f"tree_skill:{ats['skill_id']}:ja", ats["summary_ja"])
        add_dict("skill", ats["skill_id"], sen, str(ats.get("name_ko") or "").split("(")[0].strip(), szh, sja)

    for sb in gseed.get("seed_builds", []):
        bi = SEED_BUILDS_I18N.get(sb["build_id"])
        if bi:
            sb["name_en"] = bi["name_en"]
            sb["name_zh"] = bi["name_zh"]
            sb["name_ja"] = bi["name_ja"]
            sb["description_en"] = bi["desc_en"]
            sb["description_zh"] = bi["desc_zh"]
            sb["description_ja"] = bi["desc_ja"]

    for ump in gseed.get("universal_must_picks", []):
        sid = ump["skill_id"]
        sen = ump["name_en"]
        szh, sja = SKILLS_CI[_norm_alnum(sen)]
        b4 = BRANCH_4LANG[ump["branch"]]
        ump["name_zh"] = szh
        ump["name_ja"] = sja
        ump["branch_en"] = b4["en"]
        ump["branch_zh"] = b4["zh"]
        ump["branch_ja"] = b4["ja"]
        ri = MUST_PICKS_REASON_I18N.get(sid, {})
        ump["reason_en"] = ri.get("en", sen)
        ump["reason_zh"] = ri.get("zh", szh)
        ump["reason_ja"] = ri.get("ja", sja)

    for wp in gseed.get("weapon_preferences", []):
        wi = WEAPON_PREFS_I18N.get(wp["key"], {})
        for fk, fv in wi.items():
            wp[fk] = fv

    if "meta_guidance_banner" in gseed:
        gseed["meta_guidance_banner"]["headline_en"] = META_BANNER_I18N["en"]["headline"]
        gseed["meta_guidance_banner"]["summary_en"] = META_BANNER_I18N["en"]["summary"]
        gseed["meta_guidance_banner"]["headline_zh"] = META_BANNER_I18N["zh"]["headline"]
        gseed["meta_guidance_banner"]["summary_zh"] = META_BANNER_I18N["zh"]["summary"]
        gseed["meta_guidance_banner"]["headline_ja"] = META_BANNER_I18N["ja"]["headline"]
        gseed["meta_guidance_banner"]["summary_ja"] = META_BANNER_I18N["ja"]["summary"]

    for ma in gseed.get("metaforge_archetypes", []):
        ai = ARCHETYPES_I18N.get(ma["build_id"])
        if ai:
            ma["name_en"] = ai["name_en"]
            ma["name_zh"] = ai["name_zh"]
            ma["name_ja"] = ai["name_ja"]
            ma["summary_en"] = ai["summary_en"]
            ma["summary_zh"] = ai["summary_zh"]
            ma["summary_ja"] = ai["summary_ja"]

    gseed["xp_leveling_tips_i18n"] = {
        "en": [
            "Solo expeditions yield strong XP efficiency for early Lv.3 (Passive) → Lv.6 (Tactical Q) → Lv.9 (Ultimate E) unlocks.",
            "Non-combat XP accumulates steadily via discovering landmarks, opening containers, reading lore notes, and clearing Daily/Weekly quests.",
            "+1 Mastery point per level starting at Lv.10 (91pt max at Lv.100); 5 cumulative points in a branch unlocks the next Tier.",
            "Lv.100 Prestige keeps Stash, Professions, Trader Reputation & Château intact — only Level & Mastery reset while unlocking cross-character abilities.",
        ],
        "zh": [
            "单人出击探索经验效率高，适合前期快速解锁 Lv.3（被动）→ Lv.6（战术Q）→ Lv.9（终极E）。",
            "发现新地标、搜刮箱子、阅读文献信件与完成每日/每周任务均可稳定累积非战斗经验。",
            "Lv.10起每级获得+1专精点（Lv.100共91点）；单系每累计5点即可解锁下一阶（Tier）。",
            "Lv.100转生时完全保留仓库、职业、商人声望与庄园进度，仅重置等级与专精，并解锁跨角色技能。",
        ],
        "ja": [
            "ソロ遠征・探索は経験値効率が高く、序盤のLv.3（パッシブ）→ Lv.6（戦術Q）→ Lv.9（究極E）早期解放に有利です。",
            "新地域発見・コンテナ探索・手記閲覧・デイリー/ウィークリー依頼完了で非戦闘経験値を着実に蓄積できます。",
            "Lv.10以降毎レベルでマスタリー+1pt（Lv.100で計91pt）・各ツリー5pt累積ごとに次のTierが解放されます。",
            "Lv.100プレステージ時も倉庫・職業・商人評判・シャトーは維持され、レベルとマスタリーのみ初期化＋交差能力が解放されます。",
        ],
    }
    gseed_path.write_text(json.dumps(gseed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 7. profession_and_cosmetics.json (5 tiers, 9 professions, 22 recipes, 195 cosmetics)
    pcos_path = data_dir / "profession_and_cosmetics.json"
    pcos = json.loads(pcos_path.read_text(encoding="utf-8"))
    for rt in pcos.get("rank_tiers", []):
        r4 = RANK_TIER_4LANG[rt["key"]]
        rt["name_zh"] = r4["zh"]
        rt["name_ja"] = r4["ja"]
    for pkey, pobj in pcos.get("professions", {}).items():
        p4 = PROFESSION_4LANG[pkey]
        pobj["name_zh"] = p4["zh"]
        pobj["name_ja"] = p4["ja"]
        pobj["short_en"] = p4["en"]
        pobj["short_zh"] = p4["zh"]
        pobj["short_ja"] = p4["ja"]
        mf_p = mf_cache["professions"].get(pkey, {})
        pobj["summary_en"] = mf_p.get("en") or p4["summary_en"]
        pobj["summary_zh"] = mf_p.get("zh") or p4["summary_zh"]
        pobj["summary_ja"] = mf_p.get("ja") or p4["summary_ja"]
        add_dict("profession", pkey, p4["en"], p4["ko"], p4["zh"], p4["ja"])
    for rec in pcos.get("seed_recipes", []):
        ren = str(rec["name_en"]).strip()
        rzh, rja = resolve_item_zh_ja(ren)
        rec["name_zh"] = rzh
        rec["name_ja"] = rja
    for cos in pcos.get("seed_cosmetics", []):
        cen = str(cos["name_en"]).strip()
        czh, cja = resolve_item_zh_ja(cen)
        cos["name_zh"] = czh
        cos["name_ja"] = cja
        ck = str(cos.get("character_key") or "all")
        c4 = CHARACTER_4LANG.get(ck, {"en": "Shared", "zh": "全角色通用", "ja": "全キャラ共通"})
        ulv = int(cos.get("unlock_level") or 0)
        if ulv > 0:
            cos["source_note_en"] = f"{c4['en']} Lv.{ulv} progression outfit cosmetic"
            cos["source_note_zh"] = f"{c4['zh']} Lv.{ulv} 等级解锁外观图纸"
            cos["source_note_ja"] = f"{c4['ja']} Lv.{ulv} 到達解放スキン図案"
        else:
            cos["source_note_en"] = f"{c4['en']} world / boss drop cosmetic schematic"
            cos["source_note_zh"] = f"{c4['zh']} 世界/头目掉落外观图纸"
            cos["source_note_ja"] = f"{c4['ja']} ワールド/ボスドロップ外見図案"
        add_dict("cosmetic", cos["schema_id"], cen, str(cos.get("name_ko") or ""), czh, cja)
    pcos_path.write_text(json.dumps(pcos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 8. item_locations.json (206 unique drop sources -> normalized `source_i18n` table)
    iloc_path = data_dir / "item_locations.json"
    iloc = json.loads(iloc_path.read_text(encoding="utf-8"))
    source_i18n: dict[str, dict[str, str]] = {}
    for src in iloc.get("sources", []):
        skind = str(src.get("source_kind") or "").strip()
        sslug = str(src.get("source_slug") or "").strip()
        sen = str(src.get("source_name_en") or "").strip()
        sko = str(src.get("source_name_ko") or "").strip()
        key = f"{skind}|{sslug}|{sen}"
        if key in source_i18n:
            continue
        c_en, c_zh, c_ja = translate_drop_source(skind, sslug, sen)
        assert_no_hangul(f"dropsrc:{key}:en", c_en)
        assert_no_hangul(f"dropsrc:{key}:zh", c_zh)
        assert_no_hangul(f"dropsrc:{key}:ja", c_ja)
        source_i18n[key] = {"ko": sko, "en": c_en, "zh": c_zh, "ja": c_ja}
        if sslug and sslug not in source_i18n:
            source_i18n[sslug] = {"ko": sko, "en": c_en, "zh": c_zh, "ja": c_ja}
        if sko and sko not in source_i18n:
            source_i18n[sko] = {"ko": sko, "en": c_en, "zh": c_zh, "ja": c_ja}
        if sslug and sen:
            add_dict("container", sslug, c_en, sko, c_zh, c_ja)
    iloc["source_i18n"] = source_i18n
    iloc_path.write_text(json.dumps(iloc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 9. Unified 8-Domain `i18n_dictionary.json`
    dict_payload = {
        "schema_version": "4.8.29",
        "languages": ["ko", "en", "zh", "ja"],
        "givers": GIVER_4LANG,
        "chain_groups": CHAIN_GROUP_4LANG,
        "cadences": CADENCE_4LANG,
        "maps": MAP_4LANG,
        "dungeons": DUNGEON_4LANG,
        "floors": FLOOR_4LANG,
        "branches": BRANCH_4LANG,
        "professions": PROFESSION_4LANG,
        "rank_tiers": RANK_TIER_4LANG,
        "characters": CHARACTER_4LANG,
        "entries": dict_entries,
    }
    (data_dir / "i18n_dictionary.json").write_text(
        json.dumps(dict_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return {
        "items": len(starter["items"]),
        "raw_chains": len(qchains["raw_chains"]),
        "quest_pins": len(mguides["quest_map_pins"]),
        "quest_tips": len(tips_i18n),
        "tactical_pins": tactical_pin_count,
        "seed_skills": len(gseed["seed_skills"]),
        "all_tree_skills": len(gseed["all_tree_skills"]),
        "cosmetics": len(pcos["seed_cosmetics"]),
        "drop_sources_i18n": len(source_i18n),
        "canonical_dictionary_entries": len(dict_entries),
    }


if __name__ == "__main__":
    stats = build_all()
    print("4-Language Dictionary & Seed Enrichment COMPLETE:", json.dumps(stats, ensure_ascii=False))
