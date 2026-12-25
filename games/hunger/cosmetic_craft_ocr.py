"""In-game '[' OCR scanner for HUNGER Appearance ('외형') & Château Crafting/Refining screens (v2.5.0).

Strictly read-only, on-demand ('[' hotkey or offline screenshot), zero-OpenCV (uses ``core.vision_ops``),
and never fabricates unknown ingredients for locked skins.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
import re
from typing import Any

from core import vision_ops as cv2
from core.canonical_dictionary import (
    load_entity_alias_index,
    resolve_canonical_entity,
    split_bilingual_smart,
)
from core.profession_cosmetics import (
    PROF_DISPLAY_KO,
    PROF_SHORT_KO,
    RANK_KO_TO_KEY,
    save_cosmetic_schema,
    skill_level_to_tier,
    upsert_crafting_recipe,
)
from economy import Economy
from games.hunger.growth_ocr import (
    _LIVING_SCAN_ALIASES,
    _PROF_SCAN_ORDER,
    _ocr_bgr_boxes,
    _ocr_crop_simple,
)

_SLOT_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("outfit", ("의상", "복장", "outfit", "outfits")),
    ("bag", ("가방", "배낭", "허리 가방", "무기 가방", "bag", "bags")),
    ("weapon", ("무기", "weapon", "weapons")),
    ("emblem", ("휘장", "문장", "emblem", "emblems")),
)

_RARITY_WORDS = ("일반", "고급", "희귀", "영웅", "전설", "common", "uncommon", "rare", "epic", "legendary")
_CLEAN_PREFIX_RE = re.compile(r"^[\s☆★✦✧•·\-\+\*◆◇○●\[\]\(\)<>0-9]+")
_CLEAN_SUFFIX_RE = re.compile(r"[\s\+\-☆★•·]+$")
_MUL_QTY_RE = re.compile(r"^(.*?)\s*[x×X\*乂メ✕✖]\s*(\d{1,3})\s*\+?\s*$")
_SLASH_QTY_RE = re.compile(r"^(.*?)\s+(\d{1,4})\s*/\s*(\d{1,4})\s*$")
_TRAILING_QTY_RE = re.compile(r"^(.*?)\s+(\d{1,2})\s*\+?\s*$")
_BUILD_WATERMARK_RE = re.compile(r"[sS5]\.\d+\.\d+.*|EA[- ]?\d.*|RLH.*", re.IGNORECASE)


@dataclass(frozen=True)
class CosmeticCraftScanResult:
    screen_kind: str                   # 'cosmetic' | 'chateau_crafting'
    title: str
    subtitle: str
    status_message: str
    summary_lines: tuple[str, ...]
    updates_applied: tuple[str, ...]
    saved_id: str = ""
    details: dict[str, Any] | None = None


def _compact_ko(text: str) -> str:
    return re.sub(r"[^0-9a-zA-Z가-힣]", "", (text or "").lower())


def resolve_item_name_for_scan(store, raw_name: str) -> tuple[str, str] | None:
    """Resolve an OCR-read Korean/English/Bilingual item name to ``(item_id, name_ko)`` cleanly.

    Never guesses weak matches (< 0.80 similarity) to prevent polluting cosmetic/recipe tables.
    """
    cleaned = _CLEAN_SUFFIX_RE.sub("", _CLEAN_PREFIX_RE.sub("", (raw_name or "").strip())).strip()
    if len(cleaned) < 2:
        return None

    ko_part, en_part, is_closed = split_bilingual_smart(cleaned)
    cache = store._rec_cache
    cache.ensure_loaded()

    def _pick_unique(hits: list[tuple[str, str]]) -> tuple[str, str] | None:
        if len(hits) == 1:
            return hits[0]
        if hits:
            non_rec = [h for h in hits if cache.items[h[0]].get("category") != "Recipes"]
            if len(non_rec) == 1:
                return non_rec[0]
            return hits[0]
        return None

    # 0. Canonical parenthesized `(English)` anchor: survives any Korean patch re-translation or Korean OCR typo!
    if is_closed and en_part:
        en_cmp = _compact_ko(en_part)
        if len(en_cmp) >= 2:
            en_hits = [
                (iid, item["ko"])
                for iid, item in cache.items.items()
                if not iid.startswith("Tutorial_") and _compact_ko(item.get("en", "")) == en_cmp
            ]
            picked_en = _pick_unique(en_hits)
            if picked_en is not None:
                return picked_en

    # 1. Exact compacted match on ko / base_ko / en (tries both full cleaned string and stripped ko_part)
    candidate_queries: list[str] = []
    for q_raw in (cleaned, ko_part):
        qc = _compact_ko(q_raw)
        if len(qc) >= 2 and qc not in candidate_queries:
            candidate_queries.append(qc)
    if not candidate_queries:
        return None

    for q_cmp in candidate_queries:
        exact_hits: list[tuple[str, str]] = []
        for iid, item in cache.items.items():
            if iid.startswith("Tutorial_"):
                continue
            for cand in (item.get("ko", ""), item.get("base_ko", ""), item.get("en", "")):
                if cand and _compact_ko(cand) == q_cmp:
                    exact_hits.append((iid, item["ko"]))
                    break
        picked = _pick_unique(exact_hits)
        if picked is not None:
            return picked

    # 2. Canonical Dictionary & aliases table (exact normalized)
    dict_cid, _dsrc = resolve_canonical_entity(store.db, "item", cleaned)
    if dict_cid and dict_cid in cache.items and not dict_cid.startswith("Tutorial_"):
        return dict_cid, str(cache.items[dict_cid]["ko"])

    for q_cmp in candidate_queries:
        row = store.db.execute(
            """SELECT a.id, i.ko FROM aliases a JOIN items i ON i.id = a.id
               WHERE i.active = 1 AND REPLACE(LOWER(a.name), ' ', '') = ?
               LIMIT 2""",
            (q_cmp,),
        ).fetchall()
        if len(row) == 1:
            return str(row[0]["id"]), str(row[0]["ko"])

    # 3. High-confidence fuzzy match on Korean base text (handles minor WinRT OCR typos)
    fuzzy_cmp = _compact_ko(ko_part) or candidate_queries[0]
    best_score = 0.0
    best_hit: tuple[str, str] | None = None
    second_score = 0.0
    for iid, item in cache.items.items():
        if iid.startswith("Tutorial_") or item.get("category") == "Recipes":
            continue
        ko = item.get("ko", "")
        kc = _compact_ko(ko)
        if not kc:
            continue
        score = SequenceMatcher(None, fuzzy_cmp, kc).ratio()
        if score > best_score:
            second_score = best_score
            best_score = score
            best_hit = (iid, ko)
        elif score > second_score:
            second_score = score
    if best_hit is not None and best_score >= 0.80 and (best_score - second_score >= 0.06 or best_score >= 0.92):
        return best_hit
    return None


def detect_cosmetic_or_crafting_screen(ocr_boxes: list[dict], shape: tuple[int, ...]) -> str | None:
    """Fast classifier inspecting existing full-screen OCR boxes before growth fallback."""
    if not ocr_boxes:
        return None
    h, w = int(shape[0]), int(shape[1])
    joined = " ".join(str(b.get("text") or "") for b in ocr_boxes)
    low = joined.lower()

    # 1. Château Crafting / Refining screen
    has_req_hdr = ("required materials" in low) or ("필요 재료" in joined) or ("필수 재료" in joined)
    has_prof_bench = (
        ("기술 레벨" in joined or "skill level" in low)
        and any(tok in joined for tok in ("제작 직업", "채집 직업", "아이템 제작", "아이템 정제", "제작", "정제"))
    )
    if has_req_hdr or has_prof_bench:
        return "chateau_crafting"

    # 2. Appearance ('외형') screen
    if any(tok in joined for tok in ("재료 추가", "외형 제작", "성장 외형", "발견 외형", "도안 발견", "도안 필요")):
        return "cosmetic"
    top_nav = " ".join(str(b.get("text") or "") for b in ocr_boxes if float(b.get("y", 0)) < h * 0.10)
    body_only = " ".join(str(b.get("text") or "") for b in ocr_boxes if float(b.get("y", 0)) >= h * 0.10)
    left_hdr = " ".join(
        str(b.get("text") or "")
        for b in ocr_boxes
        if float(b.get("x", 0)) < w * 0.36 and float(b.get("y", 0)) < h * 0.28
    )
    has_hide_detail = any(
        ("상세 정보" in str(b.get("text") or "") or "상세정보" in str(b.get("text") or ""))
        for b in ocr_boxes
        if float(b.get("x", 0)) > w * 0.62 and float(b.get("y", 0)) > h * 0.88
    )
    # Note: WinRT often reads dimmed/active top tab '외형' as '의형'; exclude only non-Appearance body UIs (never top-bar '소지품'!)
    if ("외형" in top_nav or "의형" in top_nav) and (
        has_hide_detail
        or any(tok in left_hdr for tok in ("의상", "복장", "가방", "배낭", "무기", "소총", "권총", "근접", "휘장"))
    ):
        if not any(tok in body_only for tok in ("공구 벨트", "보관 무기", "숙련 포인트", "용량")):
            return "cosmetic"
    return None


def parse_cosmetic_ingredient_lines(lines: list[str], store) -> list[dict[str, Any]]:
    """Parse lines from the white '재료 추가' card into resolved ``[{item_id, name_ko, required_qty}]``."""
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    # Join/scan lines between '재료 추가' and '외형 제작'
    clean_lines: list[str] = []
    for raw in lines:
        t = " ".join((raw or "").split()).strip()
        if not t:
            continue
        if "재료 추가" in t or "재료추가" in t:
            continue
        if "외형 제작" in t or "외형제작" in t:
            break
        clean_lines.append(t)

    # Sometimes WinRT splits item name and '×2' onto consecutive lines -> merge smartly!
    merged: list[str] = []
    i = 0
    while i < len(clean_lines):
        cur = clean_lines[i]
        if i + 1 < len(clean_lines) and re.match(r"^[x×X\*乂メ✕✖]?\s*\d{1,3}\s*\+?$", clean_lines[i + 1]):
            merged.append(f"{cur} {clean_lines[i + 1]}")
            i += 2
        else:
            merged.append(cur)
            i += 1

    for line in merged:
        name_part = ""
        qty: int | None = None
        m = _MUL_QTY_RE.match(line)
        if m:
            name_part = m.group(1)
            qty = int(m.group(2))
        else:
            m2 = _SLASH_QTY_RE.match(line)
            if m2:
                name_part = m2.group(1)
                qty = int(m2.group(3))
            else:
                m3 = _TRAILING_QTY_RE.match(line)
                if m3:
                    name_part = m3.group(1)
                    qty = int(m3.group(2))
                else:
                    name_part = line
        hit = resolve_item_name_for_scan(store, name_part)
        if hit is not None:
            iid, ko = hit
            if iid not in seen_ids:
                seen_ids.add(iid)
                if qty == 0:
                    # '×0' on HUNGER Appearance parchment means already consumed/deposited!
                    out.append({"item_id": iid, "name_ko": ko, "required_qty": 1, "submitted_qty": 1, "consumed_ui": True})
                else:
                    out.append({"item_id": iid, "name_ko": ko, "required_qty": qty if (qty and qty >= 1) else None})
    return out


def _analyze_cosmetic_parchment_card(bgr) -> tuple[bool, int, Any]:
    """Detect bottom-right white '재료 추가' parchment card, count dark '◇✓' consumed rows, and mask consumed rows for clean OCR."""
    import numpy as np

    h, w = bgr.shape[:2]
    card = bgr[int(h * 0.63) : int(h * 0.90), int(w * 0.69) : int(w * 0.97)]
    if card.size == 0:
        return False, 0, card
    gray = card.mean(axis=2)
    parch_ratio = float((gray >= 165).mean())
    if parch_ratio < 0.22:
        return False, 0, card

    pxs = np.where((gray >= 165).mean(axis=0) >= 0.35)[0]
    pys = np.where((gray >= 165).mean(axis=1) >= 0.35)[0]
    if len(pxs) < 60 or len(pys) < 60:
        return True, 0, card

    y0_p, y1_p = int(pys[0]), int(pys[-1]) + 1
    x0_p, x1_p = int(pxs[0]), int(pxs[-1]) + 1
    pbox = card[y0_p:y1_p, x0_p:x1_p].copy()
    ph, pw = pbox.shape[:2]

    ry0, ry1 = int(ph * 0.22), int(ph * 0.66)
    rx0, rx1 = int(pw * 0.82), int(pw * 0.95)
    istrip = pbox[ry0:ry1, rx0:rx1]
    if istrip.size == 0:
        return True, 0, pbox

    b_c = istrip[:, :, 0].astype(np.int16)
    g_c = istrip[:, :, 1].astype(np.int16)
    r_c = istrip[:, :, 2].astype(np.int16)
    # Dark neutral charcoal ink of '◇✓' (strictly excludes faint grey '+' and red ready-to-deposit '+')
    dark_neutral = (r_c < 115) & (g_c < 115) & (b_c < 115) & (np.abs(r_c - g_c) <= 20)
    row_cnt = dark_neutral.sum(axis=1)
    ys_hit = np.where(row_cnt >= 2)[0]

    clusters_y: list[int] = []
    cur_group: list[int] = []
    for yv in ys_hit:
        yi = int(yv)
        if not cur_group or yi - cur_group[-1] <= 12:
            cur_group.append(yi)
        else:
            clusters_y.append(int(round(sum(cur_group) / len(cur_group))))
            cur_group = [yi]
    if cur_group:
        clusters_y.append(int(round(sum(cur_group) / len(cur_group))))

    # Paint consumed rows with clean parchment fill so struck-through '×0' text never confuses remaining-ingredient OCR
    if clusters_y:
        bg_med = np.median(pbox[max(0, int(ph * 0.20)) : min(ph, int(ph * 0.66)), int(pw * 0.55) : int(pw * 0.78)], axis=(0, 1)).astype(np.uint8)
        half_band = max(14, int(ph * 0.068))
        for cy_rel in clusters_y:
            cy_abs = ry0 + cy_rel
            by0 = max(int(ph * 0.19), cy_abs - half_band)
            by1 = min(int(ph * 0.68), cy_abs + half_band)
            pbox[by0:by1, int(pw * 0.04) : int(pw * 0.96)] = bg_med

    return True, len(clusters_y), pbox


def parse_crafting_material_lines(lines: list[str], store) -> list[dict[str, Any]]:
    """Parse lines from Château 'Required Materials' block into ``[{item_id, name_ko, required_qty, owned_ui}]``."""
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    started = False
    clean_lines: list[str] = []
    for raw in lines:
        t = " ".join((raw or "").split()).strip()
        if not t:
            continue
        low = t.lower()
        if "required material" in low or "필요 재료" in t or "필수 재료" in t:
            started = True
            continue
        if any(stop in t for stop in ("아이템 제작", "아이템 정제", "제작하기", "정제하기", "모두 제작")):
            break
        clean_lines.append(t)
    work = clean_lines if started or clean_lines else []

    # Merge split '<item_name>' + '<owned> / <required>' across adjacent OCR lines
    merged: list[str] = []
    i = 0
    while i < len(work):
        cur = work[i]
        if i + 1 < len(work) and re.match(r"^\d{1,4}\s*/\s*\d{1,4}$", work[i + 1]):
            merged.append(f"{cur} {work[i + 1]}")
            i += 2
        elif i + 2 < len(work) and re.match(r"^\d{1,4}$", work[i + 1]) and re.match(r"^/\s*\d{1,4}$", work[i + 2]):
            merged.append(f"{cur} {work[i + 1]}{work[i + 2]}")
            i += 3
        else:
            merged.append(cur)
            i += 1

    for line in merged:
        name_part = ""
        req_qty: int | None = None
        m = _SLASH_QTY_RE.match(line)
        if m:
            name_part = m.group(1)
            req_qty = int(m.group(3))
        else:
            m2 = _MUL_QTY_RE.match(line)
            if m2:
                name_part = m2.group(1)
                req_qty = int(m2.group(2))
            else:
                name_part = line
        hit = resolve_item_name_for_scan(store, name_part)
        if hit is not None:
            iid, ko = hit
            if iid not in seen_ids:
                seen_ids.add(iid)
                out.append({"item_id": iid, "name_ko": ko, "required_qty": req_qty if (req_qty and req_qty >= 1) else None})
    return out


def _detect_character_from_text(text: str, fallback: str) -> str:
    low = (text or "").lower()
    for ckey, aliases in _LIVING_SCAN_ALIASES.items():
        if any(a.lower() in low for a in aliases):
            return ckey
    return fallback


def _detect_profession_from_text(text: str, store=None) -> str | None:
    low = (text or "").lower()
    compact = low.replace(" ", "")
    for pkey, aliases in _PROF_SCAN_ORDER:
        for a in aliases:
            al = a.lower()
            if al in low or al.replace(" ", "") in compact:
                return pkey
    if store is not None:
        prof_idx = load_entity_alias_index(store.db, "profession")
        for ck, cids in prof_idx.items():
            if len(ck) >= 2 and len(cids) == 1 and ck in _compact_ko(text):
                return next(iter(cids))
    return None


def scan_cosmetic_screen_bgr(
    bgr,
    store,
    *,
    ocr_boxes: list[dict] | None = None,
    persist: bool = True,
) -> CosmeticCraftScanResult:
    """Scan HUNGER Appearance ('외형') screen, save discovered/locked skin & materials."""
    h, w = bgr.shape[:2]
    boxes = ocr_boxes if ocr_boxes is not None else _ocr_bgr_boxes(bgr, scale=1, language="ko")
    prof = store.profiles.active()

    left_text = " ".join(
        str(b.get("text") or "")
        for b in boxes
        if float(b.get("x", 0)) < w * 0.30 and float(b.get("y", 0)) < h * 0.25
    )
    right_all_text = " ".join(
        str(b.get("text") or "")
        for b in boxes
        if float(b.get("x", 0)) > w * 0.58
    )
    char_key = _detect_character_from_text(left_text + " " + right_all_text, prof.character_key or "gabriel")
    slot_type = "outfit"
    for stype, kws in _SLOT_KEYWORDS:
        if any(k in left_text.lower() for k in kws):
            slot_type = stype
            break
    # Weapon, bag, and emblem cosmetics are shared account-wide across all characters
    if slot_type in ("bag", "weapon", "emblem"):
        char_key = "all"

    # Skin title sits at top-right (x: 64%..98%, y: 11%..22%)
    title_crop = bgr[int(h * 0.11) : int(h * 0.22), int(w * 0.64) : int(w * 0.98)]
    title_lines = _ocr_crop_simple(title_crop, scale=2, invert=False)
    title_joined = " ".join(title_lines)

    has_parchment_card, consumed_checkmarks, cleaned_card_crop = _analyze_cosmetic_parchment_card(bgr)

    # Extract clean skin name (remove status suffixes like '도안 발견', '도안 필요', '보유 중')
    combined_right = right_all_text + " " + title_joined
    if "성장 외형" in combined_right:
        status = "locked_level"
    elif "발견 외형" in combined_right or "도안 필요" in combined_right or "도안필요" in combined_right:
        status = "locked_drop"
    elif has_parchment_card or "재료 추가" in right_all_text or "외형 제작" in right_all_text or "도안 발견" in combined_right:
        status = "discovered"
    else:
        # No white crafting card and no lock banner on Appearance screen -> already owned/crafted skin!
        status = "crafted"

    skin_name = ""
    for ln in title_lines:
        cand = ln
        for strip_tok in ("도안 발견", "도안발견", "도안 필요", "도안필요", "성장 외형", "발견 외형", "보유 중", "장착 중", "미보유"):
            cand = cand.replace(strip_tok, "")
        cand = re.sub(r"[\s•·\|]+$", "", re.sub(r"^[\s•·\|]+", "", cand)).strip()
        if len(cand) >= 2 and cand not in ("외형", "의상", "가방", "무기", "휘장"):
            skin_name = cand
            break
    if not skin_name:
        # Fallback to full-screen OCR boxes in right-top region
        for b in boxes:
            bx, by = float(b.get("x", 0)), float(b.get("y", 0))
            if bx >= w * 0.63 and h * 0.11 <= by <= h * 0.22:
                cand = str(b.get("text") or "")
                for strip_tok in ("도안 발견", "도안 필요", "보유 중", "장착 중"):
                    cand = cand.replace(strip_tok, "")
                cand = cand.strip()
                if len(cand) >= 2:
                    skin_name = cand
                    break

    unlock_level: int | None = None
    ingredients: list[dict[str, Any]] = []
    source_note = ""

    if status == "locked_level":
        # Read diamond level badge next to '성장 외형' at 3x scale (tight box avoids build watermark!)
        lv_crop = bgr[int(h * 0.47) : int(h * 0.56), int(w * 0.66) : int(w * 0.78)]
        lv_lines = _ocr_crop_simple(lv_crop, scale=3, invert=False)
        lv_text = " ".join(lv_lines)
        m_pre = re.search(r"\b(\d{1,3})\s*성장\s*외형", lv_text)
        if m_pre and 2 <= int(m_pre.group(1)) <= 300:
            unlock_level = int(m_pre.group(1))
        else:
            nums = [int(n) for n in re.findall(r"\b(\d{1,3})\b", lv_text) if 2 <= int(n) <= 300]
            if nums:
                unlock_level = nums[0]
        source_note = (
            f"성장 외형 · Lv.{unlock_level} 레벨업 시 설계도 자동 해제 (해제 후 [ 키로 재료 스캔)"
            if unlock_level
            else "성장 외형 · 레벨업 시 설계도 자동 해제"
        )
    elif status == "locked_drop":
        source_note = "발견 외형 · 원정 중 발견하거나 샤토에서 구매"
    elif status == "discovered":
        # High-contrast white parchment card (with consumed '◇✓' rows masked out) at 3x scale
        card_lines = _ocr_crop_simple(cleaned_card_crop, scale=3, invert=False)
        ingredients = parse_cosmetic_ingredient_lines(card_lines, store)
        if not ingredients and consumed_checkmarks == 0:
            card_lines2 = _ocr_crop_simple(cleaned_card_crop, scale=2, invert=False)
            ingredients = parse_cosmetic_ingredient_lines(card_lines2, store)
        source_note = "도안 발견 · [ 키 인게임 외형 스캔으로 재료 자동 등록"
    else:
        source_note = "제작/보유 완료 외형"

    # Weapon skins in HUNGER display bare skin title on right ('슐라크') and weapon name on top-left ('숏소드')
    # Match existing DB entry (e.g. '슐라크 - 숏소드') and reconcile consumed ('◇✓') vs remaining ingredients!
    consumed_names: list[str] = []
    if skin_name:
        sk_ko_only, sk_en_only, sk_closed = split_bilingual_smart(skin_name)
        norm_sk = _compact_ko(sk_ko_only or skin_name)
        norm_sk_en = _compact_ko(sk_en_only) if (sk_closed and sk_en_only) else ""
        existing_rows = store.db.execute(
            "SELECT schema_id, name_ko, name_en, status FROM HA_CosmeticSchema WHERE character_key=? OR character_key='all'",
            (char_key,),
        ).fetchall()
        matched_sid = ""
        for er in existing_rows:
            er_ko = str(er["name_ko"] or "")
            er_en = str(er["name_en"] or "")
            er_base = _compact_ko(er_ko.split(" - ", 1)[0])
            er_en_base = _compact_ko(er_en.split(" - ", 1)[0])
            if (
                (norm_sk_en and (_compact_ko(er_en) == norm_sk_en or (er_en_base and er_en_base == norm_sk_en)))
                or _compact_ko(er_ko) == norm_sk
                or (er_base and er_base == norm_sk)
            ):
                matched_sid = str(er["schema_id"])
                skin_name = er_ko
                break
        if not matched_sid and sk_ko_only:
            skin_name = sk_ko_only
        if matched_sid and status == "discovered":
            prev_reqs = store.db.execute(
                "SELECT item_id, required_qty, submitted_qty FROM HA_CosmeticRequirement WHERE schema_id=?",
                (matched_sid,),
            ).fetchall()
            if prev_reqs:
                prev_by_iid = {str(r["item_id"]): (r["required_qty"], int(r["submitted_qty"] or 0)) for r in prev_reqs}
                active_by_iid = {str(i["item_id"]): i for i in ingredients if not i.get("consumed_ui")}
                explicit_consumed = {str(i["item_id"]) for i in ingredients if i.get("consumed_ui")}
                cache_items = store._rec_cache.items
                merged_ings: list[dict[str, Any]] = []
                for iid_p, (req_p, sub_p) in prev_by_iid.items():
                    ko_p = cache_items.get(iid_p, {}).get("ko", iid_p)
                    eff_req = req_p if (isinstance(req_p, int) and req_p >= 1) else 1
                    if iid_p in explicit_consumed or (consumed_checkmarks > 0 and iid_p not in active_by_iid):
                        merged_ings.append({"item_id": iid_p, "name_ko": ko_p, "required_qty": eff_req, "submitted_qty": eff_req})
                        consumed_names.append(ko_p)
                    elif iid_p in active_by_iid:
                        act = active_by_iid[iid_p]
                        q_act = act.get("required_qty")
                        merged_ings.append({
                            "item_id": iid_p,
                            "name_ko": ko_p,
                            "required_qty": q_act if (isinstance(q_act, int) and q_act >= 1) else req_p,
                            "submitted_qty": 0,
                        })
                    else:
                        merged_ings.append({"item_id": iid_p, "name_ko": ko_p, "required_qty": req_p, "submitted_qty": sub_p})
                for iid_a, act in active_by_iid.items():
                    if iid_a not in prev_by_iid:
                        merged_ings.append(act)
                ingredients = merged_ings

    updates: list[str] = []
    saved_id = ""
    if persist and skin_name:
        saved = save_cosmetic_schema(
            store,
            name_ko=skin_name,
            character_key=char_key,
            slot_type=slot_type,
            status=status,
            unlock_level=unlock_level,
            source_note=source_note,
            ingredients=ingredients if status == "discovered" and (ingredients or consumed_checkmarks > 0) else None,
        )
        saved_id = str(saved.get("schema_id") or "")
        if status == "crafted":
            updates.append(f"외형 '{skin_name}' 제작·보유 완료 처리 (재료 '스' 강조 해제)")
        elif ingredients:
            rem_ings = [i for i in ingredients if int(i.get("submitted_qty") or 0) < int(i.get("required_qty") or 1)]
            ing_s = ", ".join(f"{i['name_ko']} ×{i['required_qty'] or '?'}" for i in rem_ings) or "모든 재료 투입 완료"
            done_s = f" · 투입 완료 제외: {', '.join(consumed_names)}" if consumed_names else ""
            updates.append(f"외형 '{skin_name}' 남은 재료 {len(rem_ings)}종 동기화 ({ing_s}){done_s}")
        elif unlock_level:
            updates.append(f"성장 외형 '{skin_name}' (Lv.{unlock_level} 해제 예정) 저장")
        else:
            updates.append(f"외형 '{skin_name}' 상태({status}) 저장")

    status_ko = {
        "discovered": "도안 발견 (재료 수집 중)",
        "locked_level": f"성장 외형 (Lv.{unlock_level} 해제)" if unlock_level else "성장 외형 (레벨업 해제)",
        "locked_drop": "발견 외형 (원정/상점)",
        "crafted": "보유/제작 완료",
    }.get(status, status)

    summary = [f"외형: {skin_name or '미인식'} · {status_ko}"]
    if ingredients:
        for ing in ingredients:
            summary.append(f"  · 필요 재료: {ing['name_ko']} ×{ing['required_qty'] or '?'}")
    elif status == "locked_level":
        rem = max(0, unlock_level - int(prof.character_level or 1)) if unlock_level else None
        summary.append(
            f"  · 현재 Lv.{prof.character_level} → 해제까지 {rem}레벨 남음 (잠금 상태라 재료 비공개)"
            if rem is not None
            else "  · 레벨업 시 설계도 자동 해제 (재료는 해제 후 스캔)"
        )
    elif status == "discovered":
        summary.append("  · 재료 카드를 찾지 못했습니다. 도안 발견 외형을 선택한 상태에서 [ 키를 눌러 주세요.")

    msg = f"[외형 스캔] {skin_name or '외형'} ({status_ko})" + (
        f" · 재료 {len(ingredients)}종 자동 연동" if ingredients else ""
    )
    return CosmeticCraftScanResult(
        screen_kind="cosmetic",
        title=f"외형(스킨) 스캔 · {skin_name or '미인식'}",
        subtitle=status_ko,
        status_message=msg,
        summary_lines=tuple(summary),
        updates_applied=tuple(updates),
        saved_id=saved_id,
        details={
            "character_key": char_key,
            "slot_type": slot_type,
            "name_ko": skin_name,
            "status": status,
            "unlock_level": unlock_level,
            "ingredients": ingredients,
        },
    )


def scan_chateau_crafting_screen_bgr(
    bgr,
    store,
    *,
    ocr_boxes: list[dict] | None = None,
    persist: bool = True,
) -> CosmeticCraftScanResult:
    """Scan Château Crafting / Refining screen: saves profession skill level + recipe ingredients."""
    h, w = bgr.shape[:2]
    boxes = ocr_boxes if ocr_boxes is not None else _ocr_bgr_boxes(bgr, scale=1, language="ko")

    # 1. Top-left profession header (x: 4%..30%, y: 3%..15%)
    tl_crop = bgr[int(h * 0.03) : int(h * 0.15), int(w * 0.04) : int(w * 0.30)]
    tl_lines = _ocr_crop_simple(tl_crop, scale=2, invert=False)
    tl_text = " ".join(tl_lines) + " " + " ".join(
        str(b.get("text") or "") for b in boxes if float(b.get("x", 0)) < w * 0.30 and float(b.get("y", 0)) < h * 0.16
    )
    prof_key = _detect_profession_from_text(tl_text, store)

    # 2. Top-right skill level & rank tier (x: 62%..98%, y: 5.5%..15.5% — cleanly below EA build watermark!)
    import numpy as np

    tr_crop = bgr[int(h * 0.055) : int(h * 0.155), int(w * 0.62) : int(w * 0.98)]
    tr_lines_col = _ocr_crop_simple(tr_crop, scale=2, invert=False)
    tr_lines_max = _ocr_crop_simple(np.max(tr_crop, axis=2), scale=2, invert=True)
    tr_text = " ".join(_BUILD_WATERMARK_RE.sub("", ln) for ln in (*tr_lines_col, *tr_lines_max))
    rank_tier = "apprentice"
    for rko, rkey in (*RANK_KO_TO_KEY.items(), ("간습생", "apprentice"), ("그습생", "apprentice"), ("견습", "apprentice")):
        if rko in tr_text:
            rank_tier = rkey
            break
    # Extract current level: look for consecutive pair (lv, lv+1) across Château progress bar (2->3, 3->4)!
    def _extract_level_from_lines(lines_seq: list[str]) -> int | None:
        cleaned = " ".join(_BUILD_WATERMARK_RE.sub("", ln) for ln in lines_seq)
        nums = [int(n) for n in re.findall(r"\b(\d{1,3})\b", cleaned) if 1 <= int(n) <= 375]
        for a in nums:
            if (a + 1) in nums:
                return a
        return nums[0] if len(nums) == 1 else (min(nums) if nums else None)

    skill_level = _extract_level_from_lines(tr_lines_max)
    lv_col = _extract_level_from_lines(tr_lines_col)
    if lv_col is not None:
        # Prefer whichever pass found an explicit (lv, lv+1) pair; else smaller confirmed bar-left digit
        col_nums = [int(n) for n in re.findall(r"\b(\d{1,3})\b", " ".join(_BUILD_WATERMARK_RE.sub("", l) for l in tr_lines_col)) if 1 <= int(n) <= 375]
        max_nums = [int(n) for n in re.findall(r"\b(\d{1,3})\b", " ".join(_BUILD_WATERMARK_RE.sub("", l) for l in tr_lines_max)) if 1 <= int(n) <= 375]
        col_pair = any((a + 1) in col_nums for a in col_nums)
        max_pair = any((a + 1) in max_nums for a in max_nums)
        if col_pair and not max_pair:
            skill_level = lv_col
        elif skill_level is None:
            skill_level = lv_col

    # 3. Center recipe title (x: 41%..70%, y: 21%..40%)
    mid_crop = bgr[int(h * 0.21) : int(h * 0.40), int(w * 0.41) : int(w * 0.70)]
    mid_lines = _ocr_crop_simple(mid_crop, scale=2, invert=False)
    recipe_name = ""
    output_item_id = ""
    for ln in mid_lines:
        clean = " ".join(ln.split()).strip()
        low = clean.lower()
        if not clean or len(clean) < 2:
            continue
        if any(rw in low for rw in _RARITY_WORDS) and ("•" in clean or "·" in clean or "가방" in clean or "제작" in clean or "재료" in clean or "무기" in clean or "의약" in clean or "방어" in clean):
            continue
        hit = resolve_item_name_for_scan(store, clean)
        if hit is not None:
            output_item_id, recipe_name = hit
            break
    if not recipe_name:
        for ln in mid_lines:
            clean = " ".join(ln.split()).strip()
            if len(clean) >= 2 and not any(rw in clean.lower() for rw in _RARITY_WORDS):
                recipe_name = clean
                break

    # 4. Required Materials block (x: 35%..95%, y: 45%..86%): Y-align KO names with EN '0/3' fractions!
    mat_crop = bgr[int(h * 0.45) : int(h * 0.86), int(w * 0.35) : int(w * 0.95)]
    ko_mat_boxes = _ocr_bgr_boxes(mat_crop, scale=2, language="ko")
    en_mat_boxes = _ocr_bgr_boxes(mat_crop, scale=2, language="en")
    # Pair any EN 'owned/required' box on the same horizontal row as a KO material box
    en_fracs: list[tuple[float, str]] = []
    for eb in en_mat_boxes:
        et = " ".join(str(eb.get("text") or "").split()).strip()
        if re.match(r"^\d{1,4}\s*/\s*\d{1,4}$", et):
            ecy = float(eb.get("y", 0)) + float(eb.get("h", 0)) * 0.5
            en_fracs.append((ecy, et))
    combined_mat_lines: list[str] = []
    for kb in ko_mat_boxes:
        kt = " ".join(str(kb.get("text") or "").split()).strip()
        if not kt:
            continue
        kcy = float(kb.get("y", 0)) + float(kb.get("h", 0)) * 0.5
        if not re.search(r"\d+\s*/\s*\d+", kt):
            matched_frac = None
            best_dy = 24.0
            for ecy, et in en_fracs:
                dy = abs(ecy - kcy)
                if dy < best_dy:
                    best_dy = dy
                    matched_frac = et
            if matched_frac:
                kt = f"{kt} {matched_frac}"
        combined_mat_lines.append(kt)
    ingredients = parse_crafting_material_lines(combined_mat_lines, store)
    if not ingredients:
        fallback_lines = _ocr_crop_simple(mat_crop, scale=2, invert=False)
        ingredients = parse_crafting_material_lines(fallback_lines, store)

    updates: list[str] = []
    saved_id = ""
    if persist:
        if prof_key and skill_level is not None:
            Economy(store).save_profession(prof_key, skill_level)
            updates.append(f"{PROF_SHORT_KO.get(prof_key, prof_key)} 기술 레벨 Lv.{skill_level} 저장")
        if prof_key and recipe_name and ingredients:
            _t, rk_auto, _rko, _nlv, _nrko = skill_level_to_tier(skill_level or 1)
            saved_id = upsert_crafting_recipe(
                store,
                profession=prof_key,
                name_ko=recipe_name,
                ingredients=ingredients,
                rank_tier=rank_tier or rk_auto,
                min_skill_level=1 if (skill_level or 1) < 75 else ((skill_level or 1) // 75) * 75,
                output_item_id=output_item_id,
                learned=True,
                source="ocr_scan",
            )
            ing_s = ", ".join(f"{i['name_ko']} ×{i['required_qty'] or '?'}" for i in ingredients)
            updates.append(f"레시피 '{recipe_name}' 저장 ({ing_s})")

    plabel = PROF_DISPLAY_KO.get(prof_key, prof_key or "직업 미인식")
    lv_s = f"Lv.{skill_level}" if skill_level is not None else "레벨 미인식"
    summary = [f"샤토 제작/정제: {plabel} · {lv_s}"]
    if recipe_name:
        summary.append(f"  · 선택 품목: {recipe_name}")
    if ingredients:
        for ing in ingredients:
            summary.append(f"  · 필요 재료: {ing['name_ko']} ×{ing['required_qty'] or '?'}")
    else:
        summary.append("  · 필요 재료를 찾지 못했습니다. 레시피를 선택한 상태에서 [ 키를 눌러 주세요.")

    msg = f"[제작 스캔] {PROF_SHORT_KO.get(prof_key, plabel)} {lv_s} · {recipe_name or '레시피'}" + (
        f" (재료 {len(ingredients)}종 저장)" if ingredients else ""
    )
    return CosmeticCraftScanResult(
        screen_kind="chateau_crafting",
        title=f"샤토 제작 스캔 · {PROF_SHORT_KO.get(prof_key, plabel)}",
        subtitle=f"{lv_s} · {recipe_name or '품목 확인'}",
        status_message=msg,
        summary_lines=tuple(summary),
        updates_applied=tuple(updates),
        saved_id=saved_id,
        details={
            "profession": prof_key,
            "skill_level": skill_level,
            "rank_tier": rank_tier,
            "recipe_name": recipe_name,
            "output_item_id": output_item_id,
            "ingredients": ingredients,
        },
    )


def scan_cosmetic_or_crafting_from_file(path: str | Path, store, *, persist: bool = False) -> CosmeticCraftScanResult | None:
    """Offline screenshot helper for regression tests & diagnostics."""
    import numpy as np

    p = Path(path)
    if not p.is_file():
        return None
    bgr = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        return None
    boxes = _ocr_bgr_boxes(bgr, scale=1, language="ko")
    kind = detect_cosmetic_or_crafting_screen(boxes, bgr.shape)
    if kind == "cosmetic":
        return scan_cosmetic_screen_bgr(bgr, store, ocr_boxes=boxes, persist=persist)
    if kind == "chateau_crafting":
        return scan_chateau_crafting_screen_bgr(bgr, store, ocr_boxes=boxes, persist=persist)
    return None
