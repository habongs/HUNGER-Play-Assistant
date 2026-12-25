"""Automated Cosmetic Skin & Material Importer for `hunger-companion.com` (`tools/sync_companion_cosmetics.py`).

Supports two clean, official workflows (never bypasses Cloudflare / anti-bot gates):
  1. Offline HTML folder import (`--from-dir Import/companion_html`, auto-detected when `.html`
     files are saved from the user's browser via `Ctrl+S`).
  2. Polite single-threaded HTTP sync (`1.5s` delay between requests; stops immediately and
     reports clearly if `HTTP 403` / `429` rate-limiting is active).

Resolves every crafting material to canonical `item_id`s in PlayAssistant's SQLite catalog,
updates `games/hunger/data/profession_and_cosmetics.json`, and safely upserts `HA_CosmeticSchema`
+ `HA_CosmeticRequirement` without overwriting personal progress (`crafted`, `discovered`,
`excluded`, `submitted_qty`) or any personal tables (`AGENTS.md` Rule 3).

Usage:
    .venv\\Scripts\\python.exe tools/sync_companion_cosmetics.py
    .venv\\Scripts\\python.exe tools/sync_companion_cosmetics.py --from-dir Import/companion_html
    .venv\\Scripts\\python.exe tools/sync_companion_cosmetics.py --only-characters
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time
from typing import Any
import unicodedata
import urllib.error
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.paths import app_home_dir, resolve_resource
from core.profession_cosmetics import ensure_profession_cosmetics_schema

BASE_URL = "https://hunger-companion.com"
USER_AGENT = "PlayAssistantCosmeticSync/1.0 (+local-companion)"
CACHE_DIR = Path(tempfile.gettempdir()) / "hunger_companion_cosmetics_cache"
DEFAULT_HTML_IMPORT_DIR = ROOT_DIR / "Import" / "companion_html"
ALT_HTML_IMPORT_DIR = ROOT_DIR / "Import" / "외형"

_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_NORM_ALNUM_RE = re.compile(r"[^0-9a-z]+")
_NORM_KO_RE = re.compile(r"[^0-9a-z가-힣]+")

_LEVEL_SCHEMA_SUFFIX: dict[int, str] = {
    10: "fleeing_fledgling",
    20: "capable_apprentice",
    30: "bold_journeyman",
    40: "clever_traveller",
    50: "seasoned_survivor",
    60: "cunning_expert",
    70: "supreme_master",
    80: "revered_legend",
}

_CHARACTER_KEYS: tuple[str, ...] = ("gabriel", "eva", "hugo", "marie", "otto", "serine")


class AccessBlockedError(RuntimeError):
    """Raised when the remote site returns HTTP 403/429 so we stop immediately without bypassing."""


def _clean_html_text(raw: str) -> str:
    txt = _TAG_STRIP_RE.sub("", raw or "")
    return " ".join(html_lib.unescape(txt).split()).strip()


def _norm_en(raw: str) -> str:
    s = html_lib.unescape(raw or "")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = s.replace("’", "'").replace("'", "")
    return _NORM_ALNUM_RE.sub("", s)


def _norm_ko(raw: str) -> str:
    s = html_lib.unescape(raw or "").lower()
    return _NORM_KO_RE.sub("", s)


def fetch_html_polite(
    path_or_url: str,
    *,
    use_cache: bool = True,
    delay_sec: float = 1.5,
    timeout: float = 20.0,
) -> str:
    url = path_or_url if path_or_url.startswith("http") else f"{BASE_URL}{path_or_url}"
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / (hashlib.sha1(url.encode("utf-8")).hexdigest()[:20] + ".html")
    if use_cache and cache_file.is_file() and cache_file.stat().st_size > 1024:
        return cache_file.read_text(encoding="utf-8", errors="replace")

    if delay_sec > 0:
        time.sleep(delay_sec)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        cache_file.write_text(body, encoding="utf-8")
        return body
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429, 503):
            raise AccessBlockedError(
                f"HTTP {exc.code} ({url}) — 사이트 요청 제한/보안 게이트가 활성화되어 자동 요청을 즉시 중단했습니다.\n"
                f"해결 방법:\n"
                f"  1) 몇 분 후 요청 제한이 풀린 뒤 다시 실행하거나,\n"
                f"  2) 브라우저에서 원하는 도감 페이지(예: /ko/characters/eva, /ko/items/longsword)를 열어\n"
                f"     Ctrl+S 로 '{DEFAULT_HTML_IMPORT_DIR}' 폴더에 저장한 뒤 다시 실행하면 오프라인으로 1초 만에 반영됩니다."
            ) from exc
        raise


class CatalogItemResolver:
    """Resolves `(slug, texture_png, ko_label)` from hunger-companion.com to canonical `item_id`."""

    _SLUG_OVERRIDES: dict[str, str] = {
        "marching-boots": "ID_Uncommon_LeatherBoots",
        "cotton-bed-sheets": "ID_Rare_CottonBedSheets",
        "filthy-britches": "ID_Common_FilthyBritches",
        "latch-hook": "ID_Common_LatchHook",
        "iron-jug": "ID_Common_IronJug",
    }

    def __init__(self, db: sqlite3.Connection) -> None:
        self.by_id: dict[str, dict[str, str]] = {}
        self.by_en_norm: dict[str, list[str]] = {}
        self.by_id_tail_norm: dict[str, list[str]] = {}
        self.by_ko_norm: dict[str, list[str]] = {}
        self.recipe_items: list[dict[str, str]] = []

        rows = db.execute(
            "SELECT id, en, ko, base_ko, category FROM items WHERE active=1 ORDER BY id"
        ).fetchall()
        for r in rows:
            iid = str(r["id"])
            en = str(r["en"] or "")
            ko = str(r["ko"] or "")
            bko = str(r["base_ko"] or "")
            cat = str(r["category"] or "")
            rec = {"id": iid, "en": en, "ko": ko, "base_ko": bko, "category": cat}
            self.by_id[iid] = rec
            if cat == "Recipes":
                self.recipe_items.append(rec)
            en_k = _norm_en(en)
            if en_k:
                self.by_en_norm.setdefault(en_k, []).append(iid)
            parts = iid.split("_")
            if len(parts) >= 3:
                tail_k = _norm_en("_".join(parts[2:]))
                if tail_k:
                    self.by_id_tail_norm.setdefault(tail_k, []).append(iid)
            tail_last = _norm_en(parts[-1])
            if tail_last:
                self.by_id_tail_norm.setdefault(tail_last, []).append(iid)
            for k_txt in (ko, bko):
                kk = _norm_ko(k_txt)
                if kk:
                    self.by_ko_norm.setdefault(kk, []).append(iid)

    def _pick_material_id(self, cands: list[str]) -> str | None:
        if not cands:
            return None
        non_equip = [
            cid
            for cid in cands
            if self.by_id[cid]["category"] not in ("Recipes", "Weapons", "Bags", "Quest")
        ]
        pool = non_equip or cands
        non_tut = [cid for cid in pool if "tutorial" not in cid.lower()]
        return (non_tut or pool)[0]

    def resolve_material(self, slug: str, tex_png: str, ko_label: str) -> str | None:
        slug_clean = (slug or "").strip().lower()
        if slug_clean in self._SLUG_OVERRIDES and self._SLUG_OVERRIDES[slug_clean] in self.by_id:
            return self._SLUG_OVERRIDES[slug_clean]

        tex_stem = Path(tex_png or "").stem
        if tex_stem.lower().startswith("t_ui_item_"):
            tex_stem = tex_stem[10:]
        tex_norm = _norm_en(tex_stem)
        if tex_norm:
            if tex_norm in self.by_id_tail_norm:
                hit = self._pick_material_id(self.by_id_tail_norm[tex_norm])
                if hit:
                    return hit
            for alt_t in (
                tex_norm[:-1] if tex_norm.endswith("s") else tex_norm + "s",
                tex_norm.replace("hartwood", "heartwood"),
            ):
                if alt_t and alt_t in self.by_id_tail_norm:
                    hit = self._pick_material_id(self.by_id_tail_norm[alt_t])
                    if hit:
                        return hit

        slug_norm = _norm_en(slug_clean.replace("-", " "))
        if slug_norm in self.by_en_norm:
            hit = self._pick_material_id(self.by_en_norm[slug_norm])
            if hit:
                return hit
        for alt in (
            slug_norm[:-1] if slug_norm.endswith("s") else slug_norm + "s",
            slug_norm.replace("hartwood", "heartwood"),
            slug_norm.replace("armour", "armor"),
            slug_norm.replace("armor", "armour"),
        ):
            if alt and alt in self.by_en_norm:
                hit = self._pick_material_id(self.by_en_norm[alt])
                if hit:
                    return hit

        if tex_norm and tex_norm in self.by_en_norm:
            hit = self._pick_material_id(self.by_en_norm[tex_norm])
            if hit:
                return hit

        ko_only = re.sub(r"[×x]\s*\d+\s*$", "", ko_label or "", flags=re.IGNORECASE).strip()
        kk = _norm_ko(ko_only)
        if kk and kk in self.by_ko_norm:
            hit = self._pick_material_id(self.by_ko_norm[kk])
            if hit:
                return hit

        for probe in (tex_norm, slug_norm):
            if probe and len(probe) >= 5:
                sub_hits = [
                    iid
                    for tail, iids in self.by_id_tail_norm.items()
                    if tail == probe or tail.endswith(probe) or probe.endswith(tail)
                    for iid in iids
                ]
                hit = self._pick_material_id(sub_hits)
                if hit:
                    return hit
        return None

    def resolve_blueprint_names(
        self,
        *,
        schema_slug: str,
        skin_ko_web: str,
        base_item_id: str,
        target_slug: str,
        target_ko_web: str,
    ) -> tuple[str, str]:
        slug_n = _norm_en(schema_slug.replace("-", " "))
        best_rec: dict[str, str] | None = None
        if slug_n:
            for rec in self.recipe_items:
                if _norm_en(rec["en"]) == slug_n:
                    best_rec = rec
                    break

        target_en = ""
        local_target_ko = target_ko_web
        if base_item_id and base_item_id in self.by_id:
            target_en = self.by_id[base_item_id]["en"]
            local_target_ko = self.by_id[base_item_id]["ko"] or target_ko_web
        else:
            t_norm = _norm_en(target_slug.replace("-", " "))
            if t_norm in self.by_en_norm:
                for cid in self.by_en_norm[t_norm]:
                    if self.by_id[cid]["category"] in ("Weapons", "Bags"):
                        target_en = self.by_id[cid]["en"]
                        local_target_ko = self.by_id[cid]["ko"] or target_ko_web
                        break

        if best_rec is None:
            s_ko_n = _norm_ko(skin_ko_web)
            s_en_n = _norm_en(skin_ko_web)
            t_en_n = _norm_en(target_en or target_slug)
            for rec in self.recipe_items:
                r_en_n = _norm_en(rec["en"])
                r_ko_n = _norm_ko(rec["ko"])
                if s_en_n and len(s_en_n) >= 4 and t_en_n and s_en_n in r_en_n and t_en_n in r_en_n:
                    best_rec = rec
                    break
                if s_ko_n and len(s_ko_n) >= 2 and _norm_ko(local_target_ko) in r_ko_n and s_ko_n in r_ko_n:
                    best_rec = rec
                    break

        if best_rec is not None:
            return best_rec["ko"].strip(), best_rec["en"].strip()

        disp_ko = f"{skin_ko_web} - {local_target_ko}".strip(" -")
        disp_en = schema_slug.replace("-", " ").title() if schema_slug else f"{skin_ko_web} - {target_en or target_slug}".strip(" -")
        return disp_ko, disp_en


def parse_character_page(
    char_key: str,
    ko_html: str,
    resolver: CatalogItemResolver,
    unmapped_log: list[str],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for kb in re.findall(r'<article class="chx[^"]*"[^>]*>.*?</article>', ko_html, re.DOTALL):
        m_id = re.search(r'\bid="([^"]+)"', kb)
        art_id = m_id.group(1) if m_id else ""
        m_h3 = re.search(r"<h3>(.*?)</h3>", kb, re.DOTALL)
        name_ko_web = _clean_html_text(m_h3.group(1)) if m_h3 else ""
        m_tag = re.search(r'<span class="chx-tag">(.*?)</span>', kb, re.DOTALL)
        tag_txt = _clean_html_text(m_tag.group(1)) if m_tag else ""

        mats_raw = re.findall(
            r'href="(?:https?://[^"/]+)?/(?:[a-z]{2}/)?items/([^"#?]+)".*?<img[^>]+src="[^"]*?/([^/"?]+\.png)(?:\?[^"]*)?".*?<span class="chx-mn">(.*?)</span><b>[×x](\d+)</b>',
            kb,
            re.DOTALL,
        )
        if not mats_raw:
            continue

        ingredients: list[dict[str, Any]] = []
        for slug, tex, ko_lbl, qty_s in mats_raw:
            iid = resolver.resolve_material(slug, tex, _clean_html_text(ko_lbl))
            if not iid:
                unmapped_log.append(f"[char:{char_key}:{name_ko_web}] slug={slug} tex={tex} ko={ko_lbl}")
                continue
            ingredients.append({"item_id": iid, "required_qty": int(qty_s)})

        if not ingredients:
            continue

        unlock_lv: int | None = None
        m_lv = re.search(r"Lv\.?\s*(\d+)", tag_txt, re.IGNORECASE)
        if m_lv:
            unlock_lv = int(m_lv.group(1))

        slug_tail = re.sub(r"^outfits-", "", art_id).replace("-", "_").lower()
        prestige_idx: int | None = None
        if "프레스티지 ii" in name_ko_web.lower() or "prestige ii" in name_ko_web.lower() or "prestige_ii" in slug_tail or "prestige_2" in slug_tail:
            prestige_idx = 2
        elif "프레스티지 i" in name_ko_web.lower() or "prestige i" in name_ko_web.lower() or "prestige_i" in slug_tail or "prestige_1" in slug_tail:
            prestige_idx = 1

        if unlock_lv in _LEVEL_SCHEMA_SUFFIX:
            canonical_suffix = _LEVEL_SCHEMA_SUFFIX[unlock_lv]
            status = "locked_level"
            note = f"HUNGER Companion 도감 동기화 (Lv.{unlock_lv} 성장 해금)"
        elif "valon" in slug_tail or "gendarme" in slug_tail:
            canonical_suffix = "walloon_gendarme"
            status = "locked_drop"
            note = f"HUNGER Companion 도감 동기화 ({tag_txt or '도안 드롭'})"
        elif prestige_idx is not None:
            canonical_suffix = f"prestige_{prestige_idx}_{slug_tail}"
            status = "locked_level"
            unlock_lv = 100
            note = f"HUNGER Companion 도감 동기화 (프레스티지 {'II' if prestige_idx == 2 else 'I'} 해금)"
        else:
            canonical_suffix = slug_tail or _norm_en(name_ko_web) or "drop_skin"
            status = "locked_drop"
            note = f"HUNGER Companion 도감 동기화 ({tag_txt or '도안 드롭'})"

        schema_id = f"{char_key}:outfit:{canonical_suffix}"
        name_en_guess = slug_tail.replace("_", " ").title()
        if prestige_idx == 1 and not name_en_guess.lower().startswith("prestige "):
            name_en_guess = f"Prestige I: {name_en_guess}"
        elif prestige_idx == 2 and not name_en_guess.lower().startswith("prestige "):
            name_en_guess = f"Prestige II: {name_en_guess}"
        out.append(
            {
                "schema_id": schema_id,
                "character_key": char_key,
                "slot_type": "outfit",
                "name_ko": name_ko_web,
                "name_en": name_en_guess,
                "status": status,
                "unlock_level": unlock_lv,
                "prestige_idx": prestige_idx,
                "is_extra_drop": bool(
                    unlock_lv is None and prestige_idx is None and canonical_suffix != "walloon_gendarme"
                ),
                "source_note": note,
                "ingredients": ingredients,
            }
        )
    return out


def parse_item_skins_page(
    slot_type: str,
    ko_path: str,
    ko_html: str,
    resolver: CatalogItemResolver,
    unmapped_log: list[str],
) -> list[dict[str, Any]]:
    m_h1_ko = re.search(r"<h1[^>]*>(.*?)</h1>", ko_html, re.DOTALL)
    target_ko_web = _clean_html_text(m_h1_ko.group(1)) if m_h1_ko else ""
    target_slug = Path(ko_path).stem

    out: list[dict[str, Any]] = []
    for kf in re.findall(r'<figure class="skg__c[^"]*"[^>]*>.*?</figure>', ko_html, re.DOTALL):
        m_id = re.search(r'\bid="([^"]+)"', kf)
        fig_id = m_id.group(1) if m_id else ""
        m_b = re.search(r"<figcaption><b>(.*?)</b>", kf, re.DOTALL)
        skin_ko_web = _clean_html_text(m_b.group(1)) if m_b else ""

        m_base = re.search(r"(ID_[A-Za-z0-9_]+)\.webp", kf)
        base_item_id = m_base.group(1) if m_base else ""
        if base_item_id in resolver.by_id:
            cat_db = resolver.by_id[base_item_id]["category"]
            if cat_db == "Bags":
                slot_type = "bag"
            elif cat_db == "Weapons":
                slot_type = "weapon"

        m_schema = re.search(r'class="skg__schema"\s+href="(?:https?://[^"/]+)?/(?:[a-z]{2}/)?items/([^"#?]+)"', kf)
        schema_slug = m_schema.group(1) if m_schema else ""

        mats_raw = re.findall(
            r'<a class="mat" href="(?:https?://[^"/]+)?/(?:[a-z]{2}/)?items/([^"#?]+)" title="([^"]*)"><img[^>]+src="[^"]*?/([^/"?]+\.png)(?:\?[^"]*)?"[^>]*><i>(\d+)</i></a>',
            kf,
            re.DOTALL,
        )
        if not mats_raw:
            continue

        ingredients: list[dict[str, Any]] = []
        for slug, title_ko, tex, qty_s in mats_raw:
            iid = resolver.resolve_material(slug, tex, _clean_html_text(title_ko))
            if not iid:
                unmapped_log.append(f"[{slot_type}:{target_slug}:{skin_ko_web}] slug={slug} tex={tex} ko={title_ko}")
                continue
            ingredients.append({"item_id": iid, "required_qty": int(qty_s)})

        if not ingredients:
            continue

        name_ko, name_en = resolver.resolve_blueprint_names(
            schema_slug=schema_slug,
            skin_ko_web=skin_ko_web,
            base_item_id=base_item_id,
            target_slug=target_slug,
            target_ko_web=target_ko_web,
        )
        clean_fid = re.sub(r"^skin-Skin_", "", fig_id, flags=re.IGNORECASE)
        slug_id = re.sub(r"[^0-9a-zA-Z]+", "_", schema_slug or clean_fid or f"{skin_ko_web}_{target_slug}").strip("_").lower()
        schema_id = f"all:{slot_type}:{slug_id}"

        out.append(
            {
                "schema_id": schema_id,
                "character_key": "all",
                "slot_type": slot_type,
                "name_ko": name_ko,
                "name_en": name_en,
                "status": "locked_drop",
                "unlock_level": None,
                "source_note": f"HUNGER Companion 도감 동기화 ({target_ko_web or target_slug} 외형 도안)",
                "ingredients": ingredients,
            }
        )
    return out


def parse_saved_html_auto(
    html_text: str,
    source_name: str,
    resolver: CatalogItemResolver,
    unmapped_log: list[str],
) -> list[dict[str, Any]]:
    """Auto-detect whether a saved HTML file is a character page (`chx`) or weapon/bag item page (`skg__c`)."""
    m_canon = re.search(r'<link rel="canonical" href="[^"]*?/(characters|items)/([^"#?/]+)"', html_text)
    if 'class="chx' in html_text:
        ckey = ""
        if m_canon and m_canon.group(1) == "characters":
            ckey = m_canon.group(2).strip().lower()
        else:
            low_src = source_name.lower()
            for cand in _CHARACTER_KEYS:
                if cand in low_src:
                    ckey = cand
                    break
        if ckey:
            return parse_character_page(ckey, html_text, resolver, unmapped_log)
    if 'class="skg__c' in html_text:
        slug = m_canon.group(2) if m_canon else Path(source_name).stem
        slot_guess = "bag" if ("bag" in slug or "pouch" in slug or "purse" in slug or "sack" in slug or "basket" in slug or "pack" in slug or "knapsack" in slug or "satchel" in slug) else "weapon"
        return parse_item_skins_page(slot_guess, slug, html_text, resolver, unmapped_log)
    return []


def merge_with_existing_seed(
    existing_cosmetics: list[dict[str, Any]],
    scraped_cosmetics: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    merged: list[dict[str, Any]] = [dict(c) for c in existing_cosmetics]
    by_sid: dict[str, int] = {str(c.get("schema_id")): i for i, c in enumerate(merged)}
    by_char_prestige: dict[tuple[str, int], int] = {}
    by_char_extra: dict[str, list[int]] = {}
    by_key_en: dict[tuple[str, str, str], int] = {}
    by_key_ko: dict[tuple[str, str, str], int] = {}

    for i, c in enumerate(merged):
        sid = str(c.get("schema_id") or "")
        ck = str(c.get("character_key") or "all").lower()
        st = str(c.get("slot_type") or "outfit").lower()
        nen = _norm_en(str(c.get("name_en") or ""))
        nko = _norm_ko(str(c.get("name_ko") or ""))
        if ":prestige_1_" in sid:
            by_char_prestige[(ck, 1)] = i
        elif ":prestige_2_" in sid:
            by_char_prestige[(ck, 2)] = i
        elif ck != "all" and st == "outfit":
            suf = sid.split(":")[-1]
            if suf not in _LEVEL_SCHEMA_SUFFIX.values() and suf != "walloon_gendarme":
                by_char_extra.setdefault(ck, []).append(i)
        if nen:
            by_key_en[(ck, st, nen)] = i
        if nko:
            by_key_ko[(ck, st, nko)] = i

    added = 0
    updated = 0
    seen_sids: set[str] = set(by_sid.keys())

    # Propagate shared `walloon_gendarme` ingredients across all 6 character `*:outfit:walloon_gendarme` rows!
    shared_walloon_ings: list[dict[str, Any]] | None = None
    for sc_raw in scraped_cosmetics:
        if str(sc_raw.get("schema_id", "")).endswith(":outfit:walloon_gendarme") and sc_raw.get("ingredients"):
            shared_walloon_ings = list(sc_raw["ingredients"])
            break

    for sc_raw in scraped_cosmetics:
        sc = {k: v for k, v in sc_raw.items() if k not in ("prestige_idx", "is_extra_drop")}
        ck = str(sc["character_key"]).lower()
        st = str(sc["slot_type"]).lower()
        nen = _norm_en(str(sc.get("name_en") or ""))
        nko = _norm_ko(str(sc.get("name_ko") or ""))
        p_idx = sc_raw.get("prestige_idx")
        is_extra = bool(sc_raw.get("is_extra_drop"))

        match_idx: int | None = None
        if sc["schema_id"] in by_sid:
            match_idx = by_sid[sc["schema_id"]]
        elif p_idx in (1, 2) and (ck, int(p_idx)) in by_char_prestige:
            match_idx = by_char_prestige[(ck, int(p_idx))]
        elif is_extra and len(by_char_extra.get(ck, ())) == 1:
            match_idx = by_char_extra[ck][0]
        elif nen and (ck, st, nen) in by_key_en:
            match_idx = by_key_en[(ck, st, nen)]
        elif nko and (ck, st, nko) in by_key_ko:
            match_idx = by_key_ko[(ck, st, nko)]

        if match_idx is not None:
            target = merged[match_idx]
            if sc.get("name_en") and (
                not target.get("name_en")
                or (p_idx in (1, 2) and not str(target.get("name_en", "")).lower().startswith("prestige "))
                or (" " not in str(target.get("name_en", "")) or str(target.get("name_en", "")).endswith(" Fold"))
            ):
                target["name_en"] = sc["name_en"]
            if sc.get("name_ko") and re.search(r"[A-Za-z]", re.sub(r"프레스티지\s+I{1,3}", "", str(target.get("name_ko", "")))) and not re.search(r"[A-Za-z]", re.sub(r"프레스티지\s+I{1,3}", "", str(sc["name_ko"]))):
                target["name_ko"] = sc["name_ko"]
                target["name_en"] = sc.get("name_en") or target.get("name_en", "")
                updated += 1
            if sc.get("unlock_level") is not None and target.get("unlock_level") != sc["unlock_level"]:
                target["unlock_level"] = sc["unlock_level"]
                updated += 1
            if sc.get("unlock_level") in _LEVEL_SCHEMA_SUFFIX and target.get("status") == "discovered":
                # Keep master JSON seed neutral ('locked_level'); personal 'discovered' status lives in SQLite!
                target["status"] = "locked_level"
            if sc.get("ingredients") and target.get("ingredients") != sc["ingredients"]:
                target["ingredients"] = sc["ingredients"]
                updated += 1
        else:
            sid = sc["schema_id"]
            if sid in seen_sids:
                continue
            seen_sids.add(sid)
            merged.append(sc)
            added += 1

    if shared_walloon_ings:
        for target in merged:
            if str(target.get("schema_id", "")).endswith(":outfit:walloon_gendarme"):
                if target.get("ingredients") != shared_walloon_ings:
                    target["ingredients"] = list(shared_walloon_ings)
                    updated += 1

    return merged, {"added": added, "updated": updated, "total": len(merged)}


def upsert_cosmetics_into_sqlite(
    db: sqlite3.Connection,
    cosmetics: list[dict[str, Any]],
) -> dict[str, int]:
    """Upsert `HA_CosmeticSchema` & `HA_CosmeticRequirement` while preserving personal `status` & `submitted_qty`."""
    ensure_profession_cosmetics_schema(db, seed=False)
    schemas_inserted = 0
    reqs_upserted = 0
    with db:
        for cos in cosmetics:
            sid = str(cos.get("schema_id") or "").strip()
            if not sid:
                continue
            ck = str(cos.get("character_key") or "all").strip().lower()
            st = str(cos.get("slot_type") or "outfit").strip().lower()
            nko = str(cos.get("name_ko") or "").strip()
            nen = str(cos.get("name_en") or "").strip()
            status = str(cos.get("status") or "locked_drop").strip()
            ulv = cos.get("unlock_level")
            unlock_lv = int(ulv) if isinstance(ulv, int) and ulv >= 1 else None
            note = str(cos.get("source_note") or "")

            cur = db.execute(
                """INSERT OR IGNORE INTO HA_CosmeticSchema(
                       schema_id, character_key, slot_type, name_ko, name_en,
                       status, unlock_level, source_note
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (sid, ck, st, nko, nen, status, unlock_lv, note),
            )
            if cur.rowcount:
                schemas_inserted += 1
            else:
                db.execute(
                    """UPDATE HA_CosmeticSchema
                       SET name_ko = CASE
                               WHEN ? != '' AND name_ko GLOB '*[A-Za-z]*' AND name_ko NOT LIKE '프레스티지%' THEN ?
                               ELSE name_ko
                           END,
                           name_en = CASE
                               WHEN name_en = '' OR (? LIKE 'Prestige %' AND name_en NOT LIKE 'Prestige %') OR name_en LIKE '% S %' THEN ?
                               ELSE name_en
                           END,
                           unlock_level = CASE WHEN ? IS NOT NULL THEN ? ELSE unlock_level END
                       WHERE schema_id = ?""",
                    (nko, nko, nen, nen, unlock_lv, unlock_lv, sid),
                )

            for ing in cos.get("ingredients") or ():
                iid = str(ing.get("item_id") or "").strip()
                qty = ing.get("required_qty")
                req_qty = int(qty) if isinstance(qty, int) and qty >= 1 else None
                if not iid:
                    continue
                c2 = db.execute(
                    """INSERT INTO HA_CosmeticRequirement(schema_id, item_id, required_qty, submitted_qty)
                       VALUES (?, ?, ?, 0)
                       ON CONFLICT(schema_id, item_id) DO UPDATE SET
                           required_qty = COALESCE(excluded.required_qty, HA_CosmeticRequirement.required_qty)""",
                    (sid, iid, req_qty),
                )
                if c2.rowcount:
                    reqs_upserted += 1
    return {"schemas_inserted": schemas_inserted, "reqs_upserted": reqs_upserted}


def discover_skin_target_pages(*, use_cache: bool = True, delay_sec: float = 1.0) -> list[tuple[str, str]]:
    sk_html = fetch_html_polite("/ko/skins", use_cache=use_cache, delay_sec=delay_sec)
    cards = re.findall(
        r'<article class="catalog-card[^"]*"[^>]*data-c="([^"]+)"[^>]*>.*?href="([^"#?]+)',
        sk_html,
        re.DOTALL,
    )
    pages: set[tuple[str, str]] = set()
    for cat, href in cards:
        cat_clean = cat.strip().lower()
        href_clean = href.strip()
        if cat_clean in ("character", "weapon", "bag") and href_clean.startswith("/ko/"):
            pages.add((cat_clean, href_clean))
    return sorted(pages)


def run_sync(
    *,
    db_path: Path | None = None,
    json_path: Path | None = None,
    from_dir: Path | None = None,
    only_characters: bool = False,
    delay_sec: float = 1.5,
    dry_run: bool = False,
    use_cache: bool = True,
) -> dict[str, Any]:
    eff_db = db_path or (app_home_dir("HungerLocalAssistant") / "hunger.sqlite3")
    eff_json = json_path or resolve_resource("games", "hunger", "data", "profession_and_cosmetics.json")
    if not eff_db.is_file():
        raise FileNotFoundError(f"SQLite 카탈로그 DB를 찾을 수 없습니다: {eff_db}")

    conn = sqlite3.connect(str(eff_db))
    conn.row_factory = sqlite3.Row
    try:
        resolver = CatalogItemResolver(conn)
        scraped: list[dict[str, Any]] = []
        unmapped: list[str] = []
        pages_processed = 0
        mode_used = "http"

        blocked_err: AccessBlockedError | None = None
        if from_dir is not None:
            if not from_dir.is_dir():
                raise FileNotFoundError(f"HTML 임포트 폴더를 찾을 수 없습니다: {from_dir}")
            mode_used = f"offline_dir:{from_dir}"
            for hf in sorted(from_dir.rglob("*.htm*")):
                if not hf.is_file():
                    continue
                txt = hf.read_text(encoding="utf-8", errors="replace")
                items = parse_saved_html_auto(txt, hf.name, resolver, unmapped)
                if items:
                    pages_processed += 1
                    scraped.extend(items)
        else:
            # 1. Always ingest any browser-saved HTML files under Import/companion_html and Import/외형 (recursively)
            local_html_files: list[Path] = []
            for cand_dir in (DEFAULT_HTML_IMPORT_DIR, ALT_HTML_IMPORT_DIR):
                if cand_dir.is_dir():
                    local_html_files.extend(p for p in sorted(cand_dir.rglob("*.htm*")) if p.is_file())
            for hf in local_html_files:
                txt = hf.read_text(encoding="utf-8", errors="replace")
                items = parse_saved_html_auto(txt, hf.name, resolver, unmapped)
                if items:
                    pages_processed += 1
                    scraped.extend(items)

            # 2. Fill remaining pages via cache / polite single-threaded HTTP (saving partial progress even if rate-limited)
            try:
                if only_characters:
                    pages = [("character", f"/ko/characters/{ck}") for ck in _CHARACTER_KEYS]
                else:
                    pages = discover_skin_target_pages(use_cache=use_cache, delay_sec=min(0.8, delay_sec))
                mode_used = "hybrid_local_and_http" if local_html_files else "http"
                for idx, (cat, ko_p) in enumerate(pages, 1):
                    print(f"[{idx}/{len(pages)}] 동기화 중: {ko_p} ...", file=sys.stderr, flush=True)
                    ko_h = fetch_html_polite(ko_p, use_cache=use_cache, delay_sec=delay_sec)
                    pages_processed += 1
                    if cat == "character":
                        ckey = Path(ko_p).name.strip().lower()
                        scraped.extend(parse_character_page(ckey, ko_h, resolver, unmapped))
                    else:
                        scraped.extend(parse_item_skins_page(cat, ko_p, ko_h, resolver, unmapped))
            except AccessBlockedError as exc:
                blocked_err = exc
                mode_used = "partial_before_block" if not local_html_files else "offline_local_plus_partial"
                if not scraped:
                    raise

        seed_doc = json.loads(eff_json.read_text(encoding="utf-8"))
        existing_list = list(seed_doc.get("seed_cosmetics") or [])
        merged_list, merge_stats = merge_with_existing_seed(existing_list, scraped)

        db_stats = {"schemas_inserted": 0, "reqs_upserted": 0}
        if not dry_run:
            seed_doc["seed_cosmetics"] = merged_list
            eff_json.write_text(
                json.dumps(seed_doc, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            db_stats = upsert_cosmetics_into_sqlite(conn, merged_list)

        by_slot: dict[str, int] = {}
        with_mats = 0
        total_ing_rows = 0
        for c in merged_list:
            st = str(c.get("slot_type") or "outfit")
            by_slot[st] = by_slot.get(st, 0) + 1
            ings = c.get("ingredients") or ()
            if ings:
                with_mats += 1
                total_ing_rows += len(ings)

        return {
            "mode": mode_used,
            "pages_processed": pages_processed,
            "scraped_craftable_skins": len(scraped),
            "unmapped_ingredients": unmapped,
            "merge": merge_stats,
            "by_slot": by_slot,
            "skins_with_materials": with_mats,
            "total_material_requirements": total_ing_rows,
            "sqlite": db_stats,
            "blocked_warning": str(blocked_err) if blocked_err else "",
            "dry_run": dry_run,
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sync HUNGER cosmetic skins & materials from hunger-companion.com")
    ap.add_argument("--from-dir", type=Path, default=None, help="Import browser-saved HTML files from directory")
    ap.add_argument("--only-characters", action="store_true", help="Sync only the 6 playable character pages")
    ap.add_argument("--delay", type=float, default=1.5, help="Polite delay (seconds) between HTTP requests")
    ap.add_argument("--dry-run", action="store_true", help="Parse and validate item_id mappings without writing")
    ap.add_argument("--no-cache", action="store_true", help="Bypass local HTML cache")
    ap.add_argument("--db", type=Path, default=None, help="Optional path to hunger.sqlite3")
    args = ap.parse_args(argv)

    DEFAULT_HTML_IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        report = run_sync(
            db_path=args.db,
            from_dir=args.from_dir,
            only_characters=args.only_characters,
            delay_sec=args.delay,
            dry_run=args.dry_run,
            use_cache=not args.no_cache,
        )
    except AccessBlockedError as exc:
        print(f"\n[안내] {exc}\n", file=sys.stderr)
        return 3

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not report["unmapped_ingredients"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
