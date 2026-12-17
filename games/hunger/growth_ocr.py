"""HUNGER 4-tab Character Growth & Mastery Screen OCR Scanner (``[`` hotkey & offline PNGs).

Extracted from ``growth.py`` (v2.2.0 refactoring) so ``growth.py`` focuses on
domain models, build priority planning, and profile state while all pixel/OCR
screen scanning lives in the HUNGER game pack module.

Uses PlayAssistant's zero-OpenCV SIMD vision engine (``core.vision_ops``) and
``core.win32_window`` — zero ``cv2`` dependency and zero EAC/process intrusion.
"""

from __future__ import annotations

from pathlib import Path
import re
import tempfile
from typing import TYPE_CHECKING, Any

from core import vision_ops as cv2
from growth_seed import MASTERY_BRANCHES, PROFESSION_PAIRS

if cv2.HAS_NATIVE_VISION:
    import numpy as np
    HAS_CV2 = True
else:  # pragma: no cover
    np = None  # type: ignore[assignment]
    HAS_CV2 = False

if TYPE_CHECKING:
    from growth import GrowthScanResult, MasteryNodeMatch, MasteryScreenReading


# Exact official Korean patch labels for all 9 professions (3 Gathering + 6 Crafting).
_PROF_KO_BY_KEY: dict[str, str] = {
    "scavenger": "수집가",
    "naturalist": "박물학자",
    "conservator": "보존가",
    "outfitter": "복식 제작자",
    "physician": "의사",
    "cook": "요리사",
    "artificer": "장인",
    "metallurgist": "야금술사",
    "gunsmith": "총기 장인",
}

# Ordered carefully so longer compound names ('총기 장인', '장비 장인', '복식 제작자') match BEFORE short tokens ('장인').
_PROF_SCAN_ORDER: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("gunsmith", ("총기장인", "총기 장인", "총포제작자", "총포 제작자", "총포공", "gunsmith")),
    ("outfitter", ("복식제작자", "복식 제작자", "장비장인", "장비 장인", "장비제작자", "장비 제작자", "의상제작자", "재봉사", "outfitter")),
    ("scavenger", ("수집가", "수색꾼", "스캐빈저", "고물상", "약탈자", "scavenger")),
    ("naturalist", ("박물학자", "자연학자", "naturalist")),
    ("conservator", ("보존가", "복원가", "conservator")),
    ("metallurgist", ("야금술사", "금속공예가", "금속 공예가", "금속공", "대장장이", "metallurgist")),
    ("physician", ("의사", "의무관", "치료사", "약제사", "physician")),
    ("cook", ("요리사", "조리사", "cook")),
    ("artificer", ("장인", "기술자", "발명가", "artificer")),
)
_PROF_SCAN_ALIASES: dict[str, tuple[str, ...]] = dict(_PROF_SCAN_ORDER)

# Official 6 playable 'The Living' characters (Korean patch + English).
_LIVING_SCAN_ALIASES: dict[str, tuple[str, ...]] = {
    "gabriel": ("가브리엘", "gabriel"),
    "eva": ("에바", "eva"),
    "hugo": ("휴고", "hugo"),
    "marie": ("마리", "marie"),
    "otto": ("오토", "otto"),
    "serine": ("세린", "세린느", "serine"),
}

# Additional Korean-patch / legacy aliases for Mastery sub-tree skill OCR matching.
_SKILL_SCAN_ALIASES: dict[str, tuple[str, ...]] = {
    "mastery_cunning_discerning": ("안목", "안모"),
    "mastery_cunning_sling": ("슬링",),
    "mastery_cunning_alternate_escape": ("대체탈출로", "비상탈출구"),
    "mastery_cunning_softly_softly": ("살금살금", "조용한손길"),
    "mastery_cunning_scavenge": ("샅샅이뒤지기",),
    "mastery_cunning_efficient": ("효율정리", "효율적"),
    "mastery_cunning_money_grubber": ("수전노",),
    "mastery_cunning_sneaky": ("은밀함",),
    "mastery_cunning_pinpoint": ("정밀포착", "정밀식별"),
    "mastery_cunning_bloodhound": ("블러드하운드", "추적견"),
    "mastery_cunning_hidden_sherpa": ("숨은짐꾼", "숨겨진셰르파"),
    "mastery_phys_iron_spine": ("무쇠척추",),
    "mastery_phys_endurance": ("지구력",),
    "mastery_phys_rest": ("휴식",),
    "mastery_phys_catching_breath": ("숨고르기", "호흡가다듬기"),
    "mastery_phys_desperation": ("필사",),
    "mastery_phys_wading": ("물헤치기",),
    "mastery_phys_leap": ("도약",),
    "mastery_phys_sure_footing": ("안정된발디딤",),
    "mastery_phys_steel_spine": ("강철척추", "강화척추"),
    "mastery_surv_quaffing": ("들이켜기",),
    "mastery_surv_surgeon": ("외과의",),
    "mastery_surv_under_fire": ("포화속에서",),
    "mastery_surv_detect_trap": ("함정탐지", "덫탐지"),
    "mastery_surv_leg_armour": ("다리방어구",),
    "mastery_surv_careful_application": ("신중한처치",),
    "mastery_surv_flying_mess": ("흩날리는부스러기",),
    "mastery_surv_quick_draw": ("빠른꺼내들기",),
    "mastery_surv_clever_hands": ("재주좋은손",),
    "mastery_surv_cold_blood": ("냉혈",),
    "mastery_surv_break_mechanism": ("장치부수기",),
}

# Description keywords from official Game.locres for resilient right-panel skill identification
# even when short 2-char Korean titles suffer single-character OCR drop (e.g. '안목' -> '안모').
_SKILL_DESCRIPTION_TOKENS: dict[str, tuple[tuple[str, ...], ...]] = {
    "mastery_cunning_discerning": (("전리품", "식별속도"), ("보관용기", "식별속도"), ("상자속", "식별속도")),
    "mastery_cunning_sling": (("무기를하나더",),),
    "mastery_cunning_alternate_escape": (("숨겨진탈출",), ("탈출지점",)),
    "mastery_cunning_softly_softly": (("문과상자를여닫는소리",), ("여닫는소리",)),
    "mastery_cunning_scavenge": (("조잡한탄약", "중형탄약"),),
    "mastery_cunning_money_grubber": (("발견하는주화의양",),),
    "mastery_cunning_sneaky": (("웅크린상태에서", "더빠르게"),),
    "mastery_cunning_pinpoint": (("멀리떨어진전리품",),),
    "mastery_cunning_bloodhound": (("자원지점의희귀도",),),
    "mastery_cunning_hidden_sherpa": (("금고에아이템을", "더넣을수"),),
    "mastery_phys_iron_spine": (("휴대할수있는일반아이템수",), ("소지할수있는일반아이템수",)),
    "mastery_phys_endurance": (("달리기", "기력"), ("질주", "기력소모")),
    "mastery_phys_catching_breath": (("이동기력회복이", "더빨리시작"),),
    "mastery_phys_steel_spine": (("무쇠척추필요", "일반아이템"),),
    "mastery_surv_quaffing": (("음식과음료를섭취하는시간",), ("섭취하는시간",)),
    "mastery_surv_detect_trap": (("근처의모든덫",),),
    "mastery_surv_careful_application": (("방어구를수선하거나의약품을사용",),),
    "mastery_surv_clever_hands": (("의약품을사용해도소모되지",),),
    "mastery_surv_break_mechanism": (("덫을해제할수",),),
}

# Screenshot-verified Tier I-III variable-row slot mapping (tier 1-based, col 0..row_len-1).
# Row widths vary dynamically per branch: cunning=[3,3,3], physiology=[3,2,3], survival=[3,3,4].
_MASTERY_GRID_SLOTS: dict[str, dict[tuple[int, int], str]] = {
    "cunning": {
        (1, 0): "mastery_cunning_discerning",
        (1, 1): "mastery_cunning_sling",
        (1, 2): "mastery_cunning_alternate_escape",
        (2, 0): "mastery_cunning_softly_softly",
        (2, 1): "mastery_cunning_scavenge",
        (2, 2): "mastery_cunning_efficient",
        (3, 0): "mastery_cunning_money_grubber",
        (3, 1): "mastery_cunning_sneaky",
        (3, 2): "mastery_cunning_pinpoint",
    },
    "physiology": {
        (1, 0): "mastery_phys_iron_spine",
        (1, 1): "mastery_phys_endurance",
        (1, 2): "mastery_phys_rest",
        (2, 0): "mastery_phys_catching_breath",
        (2, 1): "mastery_phys_desperation",
        (3, 0): "mastery_phys_wading",
        (3, 1): "mastery_phys_leap",
        (3, 2): "mastery_phys_sure_footing",
    },
    "survival": {
        (1, 0): "mastery_surv_quaffing",
        (1, 1): "mastery_surv_surgeon",
        (1, 2): "mastery_surv_under_fire",
        (2, 0): "mastery_surv_detect_trap",
        (2, 1): "mastery_surv_leg_armour",
        (2, 2): "mastery_surv_careful_application",
        (3, 0): "mastery_surv_flying_mess",
        (3, 1): "mastery_surv_quick_draw",
        (3, 2): "mastery_surv_clever_hands",
        (3, 3): "mastery_surv_cold_blood",
    },
}

# Real HUNGER italic Mastery badge numerator 12x8 glyph templates (extracted from live captures).
_MASTERY_DIGIT_PATTERNS: dict[int, tuple[str, ...]] = {
    0: (
        "..######",
        "..######",
        ".###..##",
        ".##...##",
        ".##...##",
        ".##...##",
        "###...##",
        "###...##",
        "###..##.",
        "###.###.",
        "######..",
        ".###....",
    ),
    1: (
        "########",
        "########",
        "..######",
        "..######",
        "..######",
        "..####..",
        "######..",
        "#####...",
        "###.....",
        "######..",
        "######..",
        "######..",
    ),
    2: (
        "..#####.",
        ".#######",
        ".##...##",
        "......##",
        ".....###",
        "....###.",
        "...###..",
        "..###...",
        ".###....",
        "###.....",
        "########",
        "########",
    ),
    3: (
        "...####.",
        "...#####",
        "......##",
        "......##",
        "...####.",
        "..####..",
        "...####.",
        "....###.",
        "....###.",
        "....###.",
        "######..",
        ".###....",
    ),
    4: (
        "......#.",
        "......#.",
        ".....##.",
        "...####.",
        "..#####.",
        ".##..##.",
        "##..###.",
        "########",
        "########",
        "....##..",
        "....##..",
        "...###..",
    ),
    5: (
        "....####",
        "...#####",
        "..##....",
        "..###...",
        "..###...",
        "...##...",
        "...###..",
        "...###..",
        "...##...",
        "...##...",
        ".###....",
        "###.....",
    ),
}
_MASTERY_DIGIT_MATS: dict[int, Any] = {}
if HAS_CV2:
    for _dk, _rows in _MASTERY_DIGIT_PATTERNS.items():
        _m = np.array([[1.0 if ch == "#" else -1.0 for ch in r] for r in _rows], dtype=np.float32)
        _MASTERY_DIGIT_MATS[_dk] = _m / max(1e-6, float(np.linalg.norm(_m)))

_ROMAN_TO_TIER: dict[str, int] = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8,
}
_TIER_SPEND_RE = re.compile(r"소비\s*(\d)\s*포인트")

# Verified per-rank numeric scaling rates for 2nd-stage description verification
# when a single maxed value is shown without an arrow (e.g. Discerning '100%' -> 100/20 = 5).
_SKILL_PER_RANK_SCALING: dict[str, tuple[float, str]] = {
    "mastery_cunning_discerning": (20.0, "%"),       # +20%/rank -> 100% at rank 5
    "mastery_phys_iron_spine": (1.0, ""),            # +1 slot/rank -> 5 at rank 5
    "mastery_phys_steel_spine": (1.0, ""),           # +1 slot/rank -> 5 at rank 5
    "mastery_phys_endurance": (6.0, "%"),            # -6%/rank -> 30% at rank 5
    "mastery_phys_catching_breath": (20.0, "%"),     # -20%/rank -> 100% at rank 5
    "mastery_surv_quaffing": (5.0, "%"),             # -5%/rank -> 25% at rank 5
    "mastery_surv_detect_trap": (2.0, "m"),          # +2m/rank -> 10m at rank 5
}
_DESC_ARROW_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(%|m|칸)?\s*(?:→|->|=>|─>|—>|~|\s-\s)\s*(\d+(?:\.\d+)?)\s*(%|m|칸)?",
    re.IGNORECASE,
)


def _infer_rank_from_description(
    skill_id: str,
    right_desc_text: str,
    max_rank: int,
) -> tuple[int | None, str]:
    """2nd-stage Mastery rank verifier using the right-panel skill description value.

    Priority:
      2A. Universal linear arrow formula (`cur → nxt`, e.g. `15% → 20%`):
          step = nxt - cur, rank = round(cur / step). Works for ANY linear skill without hardcoding!
      2B. Verified per-rank scaling formula for single-value descriptions (e.g. `안목 100%` -> 100/20 = 5).
          Because HUNGER prints `1 * per_rank` at BOTH rank 0 (next-rank preview) and rank 1,
          2B only confirms unambiguous `est >= 2` (especially `est == max_rank`).
    """
    txt = (right_desc_text or "").strip()
    if not txt or max_rank <= 0:
        return None, ""

    # 2A. Universal arrow ratio formula (e.g. '15% → 20%' => step=5 => rank=3)
    for m in _DESC_ARROW_RE.finditer(txt):
        cur_v = float(m.group(1))
        nxt_v = float(m.group(3))
        step = nxt_v - cur_v
        if step > 0.0 and cur_v > 0.0:
            est = int(round(cur_v / step))
            tol = max(0.25, step * 0.12)
            if 1 <= est < max_rank and abs(cur_v - est * step) <= tol:
                return est, f"arrow:{cur_v:g}->{nxt_v:g}"

    # 2B. Single-value per-rank scaling formula (strips '포인트'/'강화' UI lines first)
    spec = _SKILL_PER_RANK_SCALING.get(skill_id)
    if spec is None or max_rank < 2:
        return None, ""
    per_rank, unit = spec
    clean = re.sub(r"\d+\s*/\s*\d+", " ", txt)
    if unit == "%":
        vals = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", clean)]
    elif unit == "m":
        vals = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*m\b", clean, re.IGNORECASE)]
    else:
        vals = [float(x) for x in re.findall(r"(?<!\d)(\d+(?:\.\d+)?)(?!\d)", clean)]
    for val in vals:
        if val <= 0.0:
            continue
        est = int(round(val / per_rank))
        tol = max(0.25, per_rank * 0.12)
        if 2 <= est <= max_rank and abs(val - est * per_rank) <= tol:
            return est, f"rate:{val:g}/{per_rank:g}"
    return None, ""

_LEVEL_PATTERNS = (
    re.compile(r"(?:lv\.?|level|레벨)\s*(\d{1,3})\b", re.IGNORECASE),
    re.compile(r"\b(\d{1,3})\s*/\s*300\b"),
)
_XP_RATIO_RE = re.compile(r"(?<!\d)(\d{1,3}(?:,\d{3})+|\d{2,7})\s*/\s*(\d{1,3}(?:,\d{3})+|\d{3,7})(?!\d)")
_XP_PCT_RE = re.compile(r"(?<!\d)(\d{1,3}(?:\.\d)?)\s*%")
_PRESTIGE_RE = re.compile(r"(?:프레스티지|prestige)\s*(?:레벨|lv\.?|rank|랭크)?\s*(\d{1,2})\b", re.IGNORECASE)

_MASTERY_CONTEXT_TOKENS = (
    "숙련", "mastery", "rank", "랭크", "단계", "티어", "tier",
    "기교", "신체", "생존", "cunning", "physical", "survival",
)
_RANK_RATIO_RE = re.compile(r"(?<!\d)(\d{1,2})\s*/\s*(\d{1,2})(?!\d)")


def _ocr_crop_simple(bgr_crop, *, scale: int = 2, invert: bool = False, language: str = "ko", cancel=None) -> list[str]:
    from win_ocr import recognize

    if bgr_crop is None or bgr_crop.size == 0:
        return []
    img = bgr_crop
    if scale > 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if invert:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        img = 255 - gray
    border_val = tuple(int(v) for v in np.median(img[0], axis=0)) if img.ndim == 3 else int(np.median(img[0]))
    img = cv2.copyMakeBorder(img, 10, 10, 14, 14, cv2.BORDER_CONSTANT, value=border_val)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tmp = Path(tf.name)
    try:
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return []
        tmp.write_bytes(buf.tobytes())
        return recognize(path=tmp, language=language, cancel=cancel)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _read_mastery_points_from_right_panel(bgr, cancel=None) -> int | None:
    """Read the remaining Mastery Points digit on the right panel of Mastery Overview or Sub-Tree."""
    h, w = bgr.shape[:2]
    rx0, rx1 = int(w * 0.70), int(w * 0.98)
    ry0, ry1 = int(h * 0.36), int(h * 0.92)
    panel = bgr[ry0:ry1, rx0:rx1]

    def _extract_between_header_and_buttons(text: str) -> int | None:
        if "포인트" not in text:
            return None
        after = text.split("포인트", 1)[-1]
        for stop_tok in ("초기화", "강화", "리셋", "Reset", "Upgrade"):
            if stop_tok in after:
                after = after.split(stop_tok, 1)[0]
        nums = re.findall(r"\d+", after)
        if nums:
            val = int(nums[0])
            if 0 <= val <= 91:
                return val
        return None

    lines = _ocr_crop_simple(panel, scale=1, invert=False, cancel=cancel)
    joined = " ".join(lines)
    found = _extract_between_header_and_buttons(joined)
    if found is not None:
        return found
    lines_inv = _ocr_crop_simple(panel, scale=2, invert=True, cancel=cancel)
    joined_inv = " ".join(lines_inv)
    found = _extract_between_header_and_buttons(joined_inv)
    if found is not None:
        return found
    if "숙련" not in joined and "포인트" not in joined:
        lines = _ocr_crop_simple(panel, scale=2, invert=False, cancel=cancel)
        joined = " ".join(lines)
        found = _extract_between_header_and_buttons(joined)
        if found is not None:
            return found
    if "숙련" not in joined and "포인트" not in joined and "숙련" not in joined_inv and "포인트" not in joined_inv:
        return None

    ph, pw = panel.shape[:2]
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
    row_max = gray.max(axis=1)
    bright_y = np.where(row_max >= 140)[0]
    if len(bright_y) == 0:
        return None
    header_y = int(bright_y[0])
    d_y0 = min(ph - 1, header_y + max(18, int(h * 0.025)))
    d_y1 = min(ph, header_y + max(90, int(h * 0.22)))
    digit_roi = panel[d_y0:d_y1, int(pw * 0.15):int(pw * 0.85)]
    if digit_roi.size == 0:
        return None
    d_gray = cv2.cvtColor(digit_roi, cv2.COLOR_BGR2GRAY)
    _, bw = cv2.threshold(d_gray, 130, 255, cv2.THRESH_BINARY)
    ys, xs = np.where(bw > 0)
    if len(xs) >= 15 and len(ys) >= 15:
        x0, x1 = max(0, int(xs.min()) - 6), min(bw.shape[1], int(xs.max()) + 6)
        y0, y1 = max(0, int(ys.min()) - 6), min(bw.shape[0], int(ys.max()) + 6)
        tight_rgb = digit_roi[y0:y1, x0:x1]
        d_lines = _ocr_crop_simple(tight_rgb, scale=3, invert=False, cancel=cancel)
        d_nums = re.findall(r"\d+", "".join(d_lines))
        if d_nums:
            val = int(d_nums[0])
            if 0 <= val <= 91:
                return val
        tight_bw = bw[y0:y1, x0:x1]
        contours, hier = cv2.findContours(tight_bw, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if hier is not None and len(contours) >= 2:
            best_ext = None
            best_area = 0.0
            for idx, cnt in enumerate(contours):
                if hier[0][idx][3] == -1:
                    bx, by, bw_c, bh_c = cv2.boundingRect(cnt)
                    area = cv2.contourArea(cnt)
                    if bh_c >= max(16, int(h * 0.025)) and area > best_area:
                        best_area = area
                        best_ext = (idx, bx, by, bw_c, bh_c)
            if best_ext is not None:
                ext_idx, bx, by, bw_c, bh_c = best_ext
                child = hier[0][ext_idx][2]
                holes = []
                while child != -1:
                    if cv2.contourArea(contours[child]) >= best_area * 0.10:
                        holes.append(cv2.boundingRect(contours[child]))
                    child = hier[0][child][0]
                aspect = bw_c / max(1.0, bh_c)
                if len(holes) == 1 and 0.42 <= aspect <= 0.98:
                    hx, hy, hw_c, hh_c = holes[0]
                    hole_cy = (hy + hh_c / 2.0 - by) / max(1.0, bh_c)
                    if 0.35 <= hole_cy <= 0.65 and hh_c >= bh_c * 0.42:
                        return 0
    return None


def analyze_mastery_screen_bgr(bgr, store, *, cancel=None) -> MasteryScreenReading:
    """Inspect an in-memory Mastery / Character menu BGR frame without guessing hidden nodes."""
    from growth import GrowthGuide, MasteryScreenReading

    if not HAS_CV2:
        raise RuntimeError("숙련 화면 판별에는 비전 엔진(numpy/Pillow)이 필요합니다.")
    if bgr is None or getattr(bgr, "size", 0) == 0:
        raise ValueError("이미지를 열지 못했습니다.")

    h, w = bgr.shape[:2]
    guide = GrowthGuide(store)

    center = bgr[int(h * 0.14):int(h * 0.90), int(w * 0.22):int(w * 0.74)]
    center_lines = _ocr_crop_simple(center, scale=1, invert=False, cancel=cancel)
    joined_center = " ".join(center_lines)
    branch_names_ko = [b["name_ko"] for b in MASTERY_BRANCHES]
    found_branches = tuple(name for name in branch_names_ko if name in joined_center)
    if len(found_branches) < 3:
        center_lines = _ocr_crop_simple(center, scale=2, invert=False, cancel=cancel)
        joined_center = " ".join(center_lines)
        found_branches = tuple(name for name in branch_names_ko if name in joined_center)

    if len(found_branches) >= 3:
        pts = _read_mastery_points_from_right_panel(bgr, cancel=cancel)
        recs = tuple(guide.evaluate_build(remaining_points_override=pts))
        if pts == 0:
            msg = (
                "숙련 개요 화면 감지 · 잔여 숙련 포인트 0 — '다음 포인트 획득 시 추천'으로 표시합니다. "
                "개별 노드가 보이지 않으므로 좌표나 투자 완료 여부를 추정하지 않습니다."
            )
        elif pts is not None:
            msg = (
                f"숙련 개요 화면 감지 · 잔여 숙련 포인트 {pts} — 계열을 선택해 세부 노드로 이동하세요. "
                "개요 화면에서는 개별 노드 좌표를 추정하지 않습니다."
            )
        else:
            msg = (
                "숙련 개요 화면 감지 · 잔여 포인트 숫자 미확인 — 관리창의 다음 추천 목록을 참고하세요. "
                "세부 노드 좌표나 투자 완료 여부를 추정하지 않습니다."
            )
        return MasteryScreenReading(
            screen_kind="mastery_overview",
            detected_branches=found_branches,
            remaining_points=pts,
            status_message=msg,
            can_match_nodes=False,
            recommendations=recs,
        )

    top_bar = bgr[0:int(h * 0.09), int(w * 0.20):int(w * 0.80)]
    top_text = " ".join(_ocr_crop_simple(top_bar, scale=2, invert=False, cancel=cancel))
    recs = tuple(guide.evaluate_build())
    if "직업" in joined_center or ("수습" in joined_center or "숙련공" in joined_center):
        return MasteryScreenReading(
            "profession", (), None,
            "직업 화면 참고 · 관리창의 직업 성장 가이드(목표 직업·다음 해금·재료)를 확인하세요.",
            False, recs,
        )
    if "경험치" in joined_center:
        return MasteryScreenReading(
            "xp", (), None,
            "경험치 화면 참고 · 포인트 배분 없이 다음 레벨 해금 조건을 확인하세요.",
            False, recs,
        )
    return MasteryScreenReading(
        "unknown",
        found_branches,
        None,
        f"세부 노드 매칭 불확실 (상단 메뉴: {top_text[:40] or '미확인'}) — 관리창의 다음 추천 목록만 제공합니다.",
        False,
        recs,
    )


def analyze_mastery_screen(path: str | Path, store, *, cancel=None) -> MasteryScreenReading:
    """Inspect a Mastery / Character menu screenshot safely without guessing hidden nodes."""
    if not HAS_CV2:
        raise RuntimeError("숙련 화면 판별에는 비전 엔진(numpy/Pillow)이 필요합니다.")
    p = Path(path)
    bgr = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("이미지를 열지 못했습니다.")
    return analyze_mastery_screen_bgr(bgr, store, cancel=cancel)


def match_mastery_node_bgr(
    bgr,
    store,
    *,
    compare_mode: bool = False,
    cancel=None,
    ocr_lines_override: list[str] | None = None,
) -> MasteryNodeMatch:
    """Verify whether a Mastery menu node tooltip is unambiguously visible."""
    from growth import GrowthGuide, MasteryNodeMatch

    guide = GrowthGuide(store)
    if ocr_lines_override is None:
        overview = analyze_mastery_screen_bgr(bgr, store, cancel=cancel)
        if overview.screen_kind == "mastery_overview":
            return MasteryNodeMatch(
                screen_kind="mastery_overview",
                can_show_overlay=False,
                skill_id=None,
                detected_rank=None,
                remaining_points=overview.remaining_points,
                card=None,
                reason=overview.status_message,
            )
        if overview.screen_kind in ("profession", "xp"):
            return MasteryNodeMatch(
                screen_kind=overview.screen_kind,
                can_show_overlay=False,
                skill_id=None,
                detected_rank=None,
                remaining_points=None,
                card=None,
                reason=overview.status_message,
            )
        h, w = bgr.shape[:2]
        scale = 2 if w < 1200 else 1
        lines = _ocr_crop_simple(bgr, scale=scale, invert=False, cancel=cancel)
        if not lines and scale == 1:
            lines = _ocr_crop_simple(bgr, scale=2, invert=False, cancel=cancel)
    else:
        lines = list(ocr_lines_override)

    joined = " ".join(lines)
    joined_low = joined.lower()
    joined_compact = re.sub(r"\s+", "", joined_low)

    branch_hits = sum(1 for b in MASTERY_BRANCHES if b["name_ko"] in joined)
    if branch_hits >= 3:
        return MasteryNodeMatch(
            screen_kind="mastery_overview",
            can_show_overlay=False,
            skill_id=None,
            detected_rank=None,
            remaining_points=None,
            card=None,
            reason="숙련 개요 화면에서는 개별 노드가 보이지 않아 오버레이를 열지 않습니다.",
        )

    has_context = any(tok in joined_low for tok in _MASTERY_CONTEXT_TOKENS) or bool(
        _RANK_RATIO_RE.search(joined)
    )
    if not has_context:
        return MasteryNodeMatch(
            screen_kind="unknown",
            can_show_overlay=False,
            skill_id=None,
            detected_rank=None,
            remaining_points=None,
            card=None,
            reason="숙련 메뉴/노드 툴팁 맥락이 확인되지 않아 오버레이를 열지 않았습니다. 관리창의 추천 목록을 참고하세요.",
        )

    skills = [sk for sk in guide.list_skills("mastery") if sk["allocatable"]]
    matched: list[dict] = []
    for sk in skills:
        en_key = re.sub(r"\s+", "", (sk["name_en"] or "").lower())
        ko_base = (sk["name_ko"] or "").split("(", 1)[0].strip()
        ko_key = re.sub(r"\s+", "", ko_base.lower())
        hit = (len(en_key) >= 4 and en_key in joined_compact) or (
            len(ko_key) >= 2 and ko_key in joined_compact
        )
        if hit:
            matched.append(sk)

    if len(matched) != 1:
        detail = (
            "복수 노드 후보가 동시에 감지되어" if len(matched) > 1 else "일치하는 비전투 숙련 노드가 확인되지 않아"
        )
        return MasteryNodeMatch(
            screen_kind="unknown",
            can_show_overlay=False,
            skill_id=None,
            detected_rank=None,
            remaining_points=None,
            card=None,
            reason=f"{detail} 오버레이를 열지 않았습니다. 관리창의 다음 추천 목록만 제공합니다.",
        )

    sk = matched[0]
    sid = sk["skill_id"]
    max_r = int(sk["max_rank"])
    parsed_rank: int | None = None
    for m in _RANK_RATIO_RE.finditer(joined):
        cur_v, max_v = int(m.group(1)), int(m.group(2))
        if max_v == max_r and 0 <= cur_v <= max_r:
            parsed_rank = cur_v
            break

    card = guide.hover_card_for_skill(sid, compare_mode=compare_mode)
    return MasteryNodeMatch(
        screen_kind="mastery_node",
        can_show_overlay=card is not None,
        skill_id=sid,
        detected_rank=parsed_rank,
        remaining_points=None,
        card=card,
        reason=f"숙련 노드 확인됨: {sk['name_ko']}" + (f" (관측 랭크 {parsed_rank}/{max_r})" if parsed_rank is not None else ""),
    )


def match_mastery_node_path(
    path: str | Path, store, *, compare_mode: bool = False, cancel=None
) -> MasteryNodeMatch:
    if not HAS_CV2:
        raise RuntimeError("숙련 화면 판별에는 비전 엔진(numpy/Pillow)이 필요합니다.")
    p = Path(path)
    bgr = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("이미지를 열지 못했습니다.")
    return match_mastery_node_bgr(bgr, store, compare_mode=compare_mode, cancel=cancel)


def capture_active_window_mastery_node(
    store,
    *,
    target=None,
    compare_mode: bool = False,
    window_provider=None,
    capture_fn=None,
    cancel=None,
) -> tuple[MasteryNodeMatch, tuple[int, int, int, int] | None, int | None]:
    """One-shot active-window check for a verified Mastery node tooltip (zero polling)."""
    from core.win32_window import capture_region_bgr, get_active_window_bounds
    from growth import MasteryNodeMatch

    provider = window_provider or (lambda: get_active_window_bounds(target))
    win_info = provider()
    if win_info is None:
        return (
            MasteryNodeMatch(
                screen_kind="inactive_window",
                can_show_overlay=False,
                skill_id=None,
                detected_rank=None,
                remaining_points=None,
                card=None,
                reason="대상 게임 창이 비활성 상태여서 숙련 오버레이를 열지 않았습니다.",
            ),
            None,
            None,
        )
    hwnd, bounds = win_info
    cap = capture_fn or capture_region_bgr
    bgr = cap(bounds, expected_hwnd=hwnd, cancel=cancel)
    if bgr is None:
        return (
            MasteryNodeMatch(
                screen_kind="inactive_window",
                can_show_overlay=False,
                skill_id=None,
                detected_rank=None,
                remaining_points=None,
                card=None,
                reason="대상 게임 창이 비활성화되어 캡처를 중단했습니다.",
            ),
            None,
            None,
        )
    match = match_mastery_node_bgr(bgr, store, compare_mode=compare_mode, cancel=cancel)
    return match, bounds, hwnd


def _detect_mastery_branch_header(bgr, *, cancel=None) -> tuple[str | None, tuple[int, int, int, int] | None]:
    """Read the dim gold top-left branch title ('기교'/'신체'/'생존') via 3x max-channel inverted OCR."""
    if not HAS_CV2 or bgr is None or getattr(bgr, "size", 0) == 0:
        return None, None
    h, w = bgr.shape[:2]
    x0, x1 = int(w * 0.015), int(w * 0.24)
    y0, y1 = int(h * 0.085), int(h * 0.165)
    roi = bgr[y0:y1, x0:x1]
    if roi.size == 0:
        return None, None
    # Skip uniform synthetic frames (no header pixels)
    mx = np.max(roi, axis=2) if roi.ndim == 3 else roi
    if float(np.percentile(mx, 99) - np.percentile(mx, 20)) < 25.0:
        return None, None
    lines = _ocr_crop_simple(mx, scale=3, invert=True, cancel=cancel)
    joined = _compact_norm(" ".join(lines))
    if not joined:
        return None, None
    for meta in MASTERY_BRANCHES:
        br = meta["branch"]
        ko_k = _compact_norm(meta["name_ko"])
        en_k = _compact_norm(meta["name_en"])
        if (ko_k and ko_k in joined) or (en_k and len(en_k) >= 4 and en_k in joined):
            return br, (int(w * 0.038), int(h * 0.105), int(w * 0.065), int(h * 0.036))
    # Resilient Korean OCR partial match for combat-excluded headers ('근접 전투' -> '그...전투', '총기술' -> '총기'/'초기')
    if "전투" in joined or "근접" in joined:
        return "arms", (int(w * 0.038), int(h * 0.105), int(w * 0.095), int(h * 0.036))
    if "총기" in joined or "기술" in joined:
        return "martial", (int(w * 0.038), int(h * 0.105), int(w * 0.085), int(h * 0.036))
    return None, None


def _match_right_panel_skill_id(body_boxes: list[dict], w: int, h: int, non_combat_skills: list[dict]) -> str | None:
    """Identify the currently hovered/selected Mastery skill from the right detail panel."""
    right_boxes = [
        b for b in body_boxes
        if b["x"] >= int(w * 0.60) and int(h * 0.14) <= b["y"] <= int(h * 0.48)
    ]
    if not right_boxes:
        return None
    right_compact = _compact_norm(" ".join(b["text"] for b in right_boxes))
    if not right_compact:
        return None

    # 1. Exact description keyword match (immune to short 2-char title OCR drops like '안목' -> '안모')
    desc_hits: list[str] = []
    for sid, token_groups in _SKILL_DESCRIPTION_TOKENS.items():
        if any(all(tok in right_compact for tok in grp) for grp in token_groups):
            desc_hits.append(sid)
    if len(desc_hits) == 1:
        return desc_hits[0]

    # 2. Title/alias match strictly inside the right detail panel
    title_hits: list[str] = []
    for sk in non_combat_skills:
        sid = sk["skill_id"]
        en_key = _compact_norm(sk["name_en"])
        ko_key = _compact_norm((sk["name_ko"] or "").split("(", 1)[0])
        extra = tuple(_compact_norm(a) for a in _SKILL_SCAN_ALIASES.get(sid, ()))
        if (
            (len(en_key) >= 4 and en_key in right_compact)
            or (len(ko_key) >= 2 and ko_key in right_compact)
            or any(len(ak) >= 2 and ak in right_compact for ak in extra)
        ):
            title_hits.append(sid)
    if len(title_hits) == 1:
        return title_hits[0]
    return None


def _match_mastery_digit_glyph(
    crop_u8,
    nw: int,
    nh: int,
    max_rank: int,
    *,
    is_invested: bool,
) -> tuple[int | None, float]:
    """Classify a single Mastery numerator digit (0..5) from its binary glyph crop.

    Combines exact 12x8 italic font NCC correlation with unambiguous geometric features
    (hollow center for '0', narrow aspect for '1', crossbar for '4', empty upper-right for '5').
    """
    if not HAS_CV2 or crop_u8 is None or crop_u8.size == 0 or nh < 4 or nw < 2:
        return None, 0.0
    dmask = crop_u8 > 0
    cy0 = max(0, nh // 2 - 1)
    cy1 = min(nh, max(cy0 + 1, nh // 2 + 1))
    cx0 = max(0, nw // 2 - 1)
    cx1 = min(nw, max(cx0 + 1, nw // 2 + 1))
    ctr_ink = float(np.mean(dmask[cy0:cy1, cx0:cx1]))
    asp = float(nw) / max(1.0, float(nh))

    # Hollow oval '0' on uninvested tiles
    if not is_invested and ctr_ink <= 0.22:
        return 0, 0.99

    # Narrow vertical stroke '1'
    if asp <= 0.48:
        return (1 if is_invested or max_rank <= 1 else 0), 0.95

    norm = cv2.resize(crop_u8, (8, 12), interpolation=cv2.INTER_AREA)
    b = (norm > 90).astype(np.float32)
    vec = np.where(b > 0.5, 1.0, -1.0).astype(np.float32)
    vnorm = float(np.linalg.norm(vec))
    if vnorm < 1e-6:
        return None, 0.0
    vec /= vnorm

    if not is_invested:
        allowed = [0]
    elif max_rank <= 1:
        allowed = [1]
    else:
        allowed = [d for d in range(1, min(5, max_rank) + 1) if d in _MASTERY_DIGIT_MATS]

    scores: dict[int, float] = {}
    for d in allowed:
        sc = float(np.sum(vec * _MASTERY_DIGIT_MATS[d]))
        # Structural tie-breakers calibrated on HUNGER's italic badge font
        if d == 4:
            # '4' has a full-width horizontal crossbar around rows 7..8 & empty top-left
            crossbar = float(np.mean(b[7:9, :]))
            tl_empty = 1.0 - float(np.mean(b[0:4, 0:2]))
            if crossbar >= 0.72 and tl_empty >= 0.75:
                sc += 0.14
        elif d == 5:
            # '5' has an empty upper-right pocket [2:6, 5:8] & top bar [0:2, 4:8]
            ur_empty = 1.0 - float(np.mean(b[2:6, 5:8]))
            top_bar = float(np.mean(b[0:2, 4:8]))
            if ur_empty >= 0.85 and top_bar >= 0.65:
                sc += 0.14
        elif d == 3:
            # '3' has an empty upper-left [2:4, 0:3] and filled right arc [1:4, 6:8]
            ul_empty = 1.0 - float(np.mean(b[2:4, 0:3]))
            r_arc = float(np.mean(b[1:4, 6:8]))
            if ul_empty >= 0.85 and r_arc >= 0.65:
                sc += 0.12
        scores[d] = sc

    if not scores:
        return None, 0.0
    best_d = max(scores, key=scores.get)
    best_sc = scores[best_d]
    if best_sc < 0.28:
        return None, best_sc
    return best_d, best_sc


def _classify_mastery_tile_bgr(
    tile_bgr,
    max_rank: int,
    *,
    cancel=None,
    allow_badge_ocr: bool = True,
) -> tuple[int | None, str, float, float]:
    """Zero-OCR visual classifier for a single Mastery sub-tree icon tile across ALL branch themes.

    Works on Gold (Cunning), Rose/Pink (Physiology), Purple (Survival), and synthetic tiles:
      - Universal outer-ring & interior saturation separates invested (>0) vs uninvested (0).
      - Strictly isolated numerator glyph window (0.28..0.68 x, 0.10..0.62 y) reads exact 0/1/2/3/4/5
        directly via 12x8 italic font matching BEFORE any maxed-frame shortcut, so partial 4/5 tiles
        with colorful borders (e.g. Physiology Endurance 4/5) are NEVER falsely maxed to 5/5!
      - Gold-only border fallback preserves maxed detection when no badge digits are drawn.
    """
    if not HAS_CV2 or tile_bgr is None or tile_bgr.size == 0:
        return None, "empty", 0.0, 0.0
    th, tw = tile_bgr.shape[:2]
    if th < 32 or tw < 32:
        return None, "small", 0.0, 0.0

    hsv = cv2.cvtColor(tile_bgr, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

    # Outer ornate frame ring (~6% of tile width)
    bw = max(4, min(8, int(round(tw * 0.06))))
    ring = np.zeros((th, tw), dtype=bool)
    ring[:bw, :] = True
    ring[-bw:, :] = True
    ring[:, :bw] = True
    ring[:, -bw:] = True

    border_contrast = float(np.percentile(V[ring], 90) - np.percentile(V, 15))
    if border_contrast < 16.0:
        return None, "no_tile", 0.0, 0.0

    gold_mask = (H >= 10) & (H <= 38) & (S >= 45) & (V >= 115)
    gold_ratio = float(np.mean(gold_mask[ring]))
    r_sat = float(np.mean(S[ring]))
    art_s = float(np.mean(S[bw:-bw, bw:-bw])) if (th > bw * 2 and tw > bw * 2) else 0.0
    # Universal branch-color-agnostic invested gate (verified across all 41 real tiles in 5 trees:
    # all invested tiles have r_sat >= 62.7 or art_s >= 64.8; all uninvested have r_sat <= 49.7 & art_s <= 57.8)
    is_invested = (r_sat >= 56.0) or (art_s >= 64.0) or (gold_ratio >= 0.20)

    sel_bw = max(2, bw // 2)
    sel_ring = np.zeros((th, tw), dtype=bool)
    sel_ring[:sel_bw, :] = True
    sel_ring[-sel_bw:, :] = True
    sel_ring[:, :sel_bw] = True
    sel_ring[:, -sel_bw:] = True
    sel_ratio = float(np.mean(V[sel_ring] >= 215))

    # Top-right crimson padlock icon (only on uninvested/locked higher tiers so rose/pink frames never false-trigger)
    if not is_invested:
        tr = tile_bgr[int(th * 0.08):int(th * 0.30), int(tw * 0.70):int(tw * 0.92)]
        if tr.size > 0:
            r_ch = tr[:, :, 2].astype(np.int16)
            g_ch = tr[:, :, 1].astype(np.int16)
            red_lock = (r_ch >= 120) & (g_ch <= 125) & ((r_ch - g_ch) >= 45)
            if float(np.mean(red_lock)) >= 0.035:
                return 0, "locked", gold_ratio, sel_ratio

    # Bottom-right white 'N/M' digit badge: isolate numerator strictly inside (0.28..0.68 x, 0.10..0.62 y)
    # to eliminate both left artwork bleed (x < 0.28) and right ornate border lines (x > 0.75).
    badge_hsv = hsv[int(th * 0.72):int(th * 0.97), int(tw * 0.54):int(tw * 0.97)]
    if badge_hsv.size > 0:
        bh, bw_b = badge_hsv.shape[:2]
        white = ((badge_hsv[:, :, 2] >= 155) & (badge_hsv[:, :, 1] <= 85)).astype(np.uint8) * 255
        n_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(white)
        comps: list[tuple[int, int, int, int, int]] = []
        for i in range(1, n_labels):
            cx, cy, cw, ch, area = (
                int(stats[i, 0]), int(stats[i, 1]), int(stats[i, 2]), int(stats[i, 3]), int(stats[i, 4]),
            )
            mid_x = cx + cw * 0.5
            mid_y = cy + ch * 0.5
            if (
                area >= 4
                and ch >= max(5, int(bh * 0.24))
                and cw <= int(bw_b * 0.38)
                and bw_b * 0.28 <= mid_x <= bw_b * 0.68
                and bh * 0.10 <= mid_y <= bh * 0.62
            ):
                comps.append((cx, cy, cw, ch, area))
        comps.sort(key=lambda t: t[0])
        if comps:
            nx, ny, nw, nh, _na = comps[0]
            crop = white[ny:ny + nh, nx:nx + nw]
            digit, _score = _match_mastery_digit_glyph(crop, nw, nh, max_rank, is_invested=is_invested)
            if digit is not None:
                if digit == 0:
                    return 0, "zero", gold_ratio, sel_ratio
                if digit >= max_rank:
                    return int(max_rank), "maxed", gold_ratio, sel_ratio
                return int(digit), f"partial_{digit}", gold_ratio, sel_ratio

    # Fallback when no badge digits were extracted (e.g. synthetic frame-only test or obscured badge)
    if gold_ratio >= 0.20:
        return int(max_rank), "maxed", gold_ratio, sel_ratio
    if not is_invested:
        return None, "no_digits", gold_ratio, sel_ratio
    if max_rank <= 1:
        return 1, "maxed", gold_ratio, sel_ratio

    # Last-resort tight inverted OCR on badge crop for invested partial tile with occluded glyph
    if allow_badge_ocr:
        badge_bgr = tile_bgr[int(th * 0.70):int(th * 0.98), int(tw * 0.52):int(tw * 0.98)]
        if badge_bgr.size > 0:
            b_lines = _ocr_crop_simple(badge_bgr, scale=4, invert=True, cancel=cancel)
            m = _RANK_RATIO_RE.search(" ".join(b_lines))
            if m:
                cv_r, mv_r = int(m.group(1)), int(m.group(2))
                if mv_r == max_rank and 1 <= cv_r <= max_rank:
                    return cv_r, ("maxed" if cv_r == max_rank else "partial_ocr"), gold_ratio, sel_ratio
    return None, "partial_unknown", gold_ratio, sel_ratio


def _detect_mastery_tile_rows_dynamic(bgr) -> list[list[tuple[int, int, int, int]]]:
    """Dynamically detect Mastery sub-tree square icon tiles & cluster them into horizontal rows.

    Zero hardcoded X/Y column ratios — handles variable row widths (2, 3, or 4 centered tiles),
    16:9 / 21:9 aspect ratios, and FHD / QHD scaling cleanly via local-background subtraction.
    """
    if not HAS_CV2 or bgr is None or getattr(bgr, "size", 0) == 0:
        return []
    h, w = bgr.shape[:2]
    if h < 400 or w < 640:
        return []
    gx0, gx1 = int(w * 0.14), int(w * 0.64)
    gy0, gy1 = int(h * 0.14), int(h * 0.92)
    roi = bgr[gy0:gy1, gx0:gx1]
    if roi.size == 0:
        return []

    mx = np.max(roi, axis=2) if roi.ndim == 3 else roi
    bg = cv2.boxFilter(mx, -1, (31, 31))
    fg = ((mx.astype(np.int16) - bg.astype(np.int16)) >= 17) & (mx >= 55)
    mask = fg.astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), dtype=np.uint8))

    n_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask)
    min_s = max(36, int(round(h * 0.072)))
    max_s = int(round(h * 0.125))
    boxes: list[tuple[int, int, int, int]] = []
    for i in range(1, n_labels):
        x, y, cw, ch, area = (
            int(stats[i, 0]), int(stats[i, 1]), int(stats[i, 2]), int(stats[i, 3]), int(stats[i, 4]),
        )
        if min_s <= cw <= max_s and min_s <= ch <= max_s:
            asp = float(cw) / max(1.0, float(ch))
            if 0.84 <= asp <= 1.18 and area >= int(cw * ch * 0.10):
                boxes.append((gx0 + x, gy0 + y, cw, ch))
    if not boxes:
        return []

    med_h = float(np.median([b[3] for b in boxes]))
    boxes.sort(key=lambda b: b[1] + b[3] * 0.5)
    clusters: list[list[Any]] = []
    for b in boxes:
        cy = b[1] + b[3] * 0.5
        if not clusters or abs(cy - clusters[-1][0]) > med_h * 0.45:
            clusters.append([cy, [b]])
        else:
            clusters[-1][1].append(b)
            clusters[-1][0] = float(np.mean([it[1] + it[3] * 0.5 for it in clusters[-1][1]]))

    rows: list[list[tuple[int, int, int, int]]] = []
    for _cy, rboxes in clusters:
        rboxes.sort(key=lambda b: b[0])
        rows.append(rboxes)
    return rows


def _detect_visible_tier_numbers(
    rows: list[list[tuple[int, int, int, int]]],
    body_boxes: list[dict],
    w: int,
    h: int,
) -> list[int]:
    """Align left-column Roman numerals (I..VIII) to each dynamically detected tile row."""
    if not rows:
        return []
    row_cys = [float(np.mean([b[1] + b[3] * 0.5 for b in r])) for r in rows]
    med_h = float(np.median([b[3] for r in rows for b in r]))
    matched: dict[int, int] = {}
    left_boxes = [b for b in body_boxes if b["x"] <= int(w * 0.16)]
    for b in left_boxes:
        tokens = re.findall(r"[IVX]+", (b["text"] or "").upper())
        tier_val = next((_ROMAN_TO_TIER[t] for t in tokens if t in _ROMAN_TO_TIER), None)
        if tier_val is None:
            continue
        bcy = b["y"] + b["h"] * 0.5
        best_idx = min(range(len(row_cys)), key=lambda idx: abs(row_cys[idx] - bcy))
        if abs(row_cys[best_idx] - bcy) <= max(med_h * 0.65, h * 0.06):
            matched[best_idx] = tier_val

    if matched:
        # Infer consecutive tier numbers from the highest-confidence matched row anchor
        anchor_idx = min(matched.keys())
        base_tier = matched[anchor_idx] - anchor_idx
        if 1 <= base_tier <= 8:
            return [base_tier + i for i in range(len(rows))]
    return [i + 1 for i in range(len(rows))]


def _scan_mastery_tile_grid_dynamic(
    bgr,
    branch: str,
    non_combat_skills: list[dict],
    body_boxes: list[dict],
    body_text: str,
    *,
    cancel=None,
    allow_badge_ocr: bool = True,
) -> tuple[dict[str, tuple[int, int, int, int]], dict[str, int], str | None]:
    """Dynamically locate & classify Mastery sub-tree tiles across variable-width rows (2/3/4 tiles).

    Returns ``(node_boxes, scanned_ranks, hovered_skill_id)``.
    """
    if not HAS_CV2 or bgr is None or getattr(bgr, "size", 0) == 0:
        return {}, {}, None
    h, w = bgr.shape[:2]
    if h < 400 or w < 640:
        return {}, {}, None

    rows = _detect_mastery_tile_rows_dynamic(bgr)
    if sum(len(r) for r in rows) < 3:
        return {}, {}, None

    tier_nums = _detect_visible_tier_numbers(rows, body_boxes, w, h)
    # Scroll safety: if top row is already Tier IV+, do not mis-map onto Tier I-III!
    if tier_nums and tier_nums[0] >= 4:
        return {}, {}, None

    sk_by_id = {sk["skill_id"]: sk for sk in non_combat_skills}
    slot_map = _MASTERY_GRID_SLOTS.get(branch, {})

    node_boxes: dict[str, tuple[int, int, int, int]] = {}
    scanned_ranks: dict[str, int] = {}
    tier_partials: dict[int, list[str]] = {}
    valid_tile_count = 0
    best_sel_tile: tuple[float, tuple[int, int, int, int], int | None, str, float] | None = None

    for row_idx, rboxes in enumerate(rows):
        tier = tier_nums[row_idx] if row_idx < len(tier_nums) else (row_idx + 1)
        for col_idx, (tx, ty, cw, ch) in enumerate(rboxes):
            tile = bgr[ty:ty + ch, tx:tx + cw]
            sid = slot_map.get((tier, col_idx))
            max_r = int(sk_by_id[sid]["max_rank"]) if sid and sid in sk_by_id else 5
            rk, status, gold_r, sel_r = _classify_mastery_tile_bgr(
                tile, max_r, cancel=cancel, allow_badge_ocr=allow_badge_ocr,
            )
            if status == "no_tile":
                continue
            valid_tile_count += 1
            box = (tx, ty, cw, ch)
            if best_sel_tile is None or sel_r > best_sel_tile[0]:
                best_sel_tile = (sel_r, box, rk, status, gold_r)
            if sid and sid in sk_by_id:
                node_boxes[sid] = box
                if rk is not None:
                    scanned_ranks[sid] = rk
                elif status == "partial_unknown":
                    tier_partials.setdefault(tier, []).append(sid)

    if valid_tile_count < 3:
        return {}, {}, None

    # Cross-verify any single partial_unknown tile via tier unlock message ('소비 K 포인트를 이 단계에 더 투자해야')
    m_spend = _TIER_SPEND_RE.search(body_text or "")
    if m_spend and tier_partials:
        rem_to_unlock = int(m_spend.group(1))
        tier_spent_exact = max(0, 5 - rem_to_unlock)
        for tier, unknown_sids in tier_partials.items():
            if len(unknown_sids) == 1:
                sid_u = unknown_sids[0]
                known_sum = sum(
                    scanned_ranks.get(slot_map[(tier, c)], 0)
                    for c in range(6)
                    if (tier, c) in slot_map and slot_map[(tier, c)] != sid_u
                )
                inferred = tier_spent_exact - known_sum
                max_r = int(sk_by_id[sid_u]["max_rank"])
                if 1 <= inferred < max_r:
                    scanned_ranks[sid_u] = inferred

    # Also match right-panel hovered skill (handles deeper scrolled tiers or custom branches)
    hovered_sid = _match_right_panel_skill_id(body_boxes, w, h, non_combat_skills)
    if hovered_sid and hovered_sid in sk_by_id and sk_by_id[hovered_sid]["branch"] == branch:
        if hovered_sid not in node_boxes and best_sel_tile is not None and best_sel_tile[0] >= 0.12:
            _sel_r, h_box, _h_rk, _h_st, _h_gold = best_sel_tile
            node_boxes[hovered_sid] = h_box
            h_max = int(sk_by_id[hovered_sid]["max_rank"])
            tile = bgr[h_box[1]:h_box[1] + h_box[3], h_box[0]:h_box[0] + h_box[2]]
            rk_h, _st_h, _g_h, _s_h = _classify_mastery_tile_bgr(
                tile, h_max, cancel=cancel, allow_badge_ocr=allow_badge_ocr,
            )
            if rk_h is not None and hovered_sid not in scanned_ranks:
                scanned_ranks[hovered_sid] = rk_h

    return node_boxes, scanned_ranks, hovered_sid


# Backward-compatible alias for earlier callers/tests
_scan_mastery_3x3_tile_grid = _scan_mastery_tile_grid_dynamic


def _ocr_bgr_boxes(bgr, *, scale: int = 1, language: str = "ko", cancel=None) -> list[dict]:
    """Run WinRT OCR with pixel bounding boxes on an in-memory BGR image."""
    from win_ocr import recognize_boxes

    if bgr is None or getattr(bgr, "size", 0) == 0:
        return []
    img = bgr
    if scale > 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tmp = Path(tf.name)
    try:
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return []
        tmp.write_bytes(buf.tobytes())
        raw = recognize_boxes(path=tmp, language=language, cancel=cancel)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    if scale == 1:
        return raw
    inv = 1.0 / float(scale)
    return [
        {
            "text": b["text"],
            "x": int(round(b["x"] * inv)),
            "y": int(round(b["y"] * inv)),
            "w": max(1, int(round(b["w"] * inv))),
            "h": max(1, int(round(b["h"] * inv))),
        }
        for b in raw
    ]


def _compact_norm(text: str) -> str:
    return re.sub(r"[^0-9a-zA-Z가-힣]", "", (text or "").lower())


def _extract_nearby_int(
    anchor_box: dict,
    all_boxes: list[dict],
    *,
    lo: int,
    hi: int,
    max_dx: int,
    max_dy: int,
) -> int | None:
    """Find a numeric level/value either inside anchor_box or in a nearby box."""
    txt = anchor_box.get("text", "")
    for pat in _LEVEL_PATTERNS:
        m = pat.search(txt)
        if m:
            v = int(m.group(1))
            if lo <= v <= hi:
                return v
    nums_here = re.findall(r"\b(\d{1,3})\b", txt)
    for ns in nums_here:
        v = int(ns)
        if lo <= v <= hi:
            return v
    acx = anchor_box["x"] + anchor_box["w"] * 0.5
    acy = anchor_box["y"] + anchor_box["h"] * 0.5
    best: tuple[float, int] | None = None
    for b in all_boxes:
        if b is anchor_box:
            continue
        bcx = b["x"] + b["w"] * 0.5
        bcy = b["y"] + b["h"] * 0.5
        dx = abs(bcx - acx)
        dy = abs(bcy - acy)
        if dx > max_dx or dy > max_dy:
            continue
        val = None
        for pat in _LEVEL_PATTERNS:
            m = pat.search(b["text"])
            if m:
                cand = int(m.group(1))
                if lo <= cand <= hi:
                    val = cand
                    break
        if val is None:
            m2 = re.fullmatch(r"\s*(\d{1,3})\s*(?:/\s*\d{1,3})?\s*", b["text"])
            if m2:
                cand = int(m2.group(1))
                if lo <= cand <= hi:
                    val = cand
        if val is not None:
            dist = dx + dy * 1.8
            if best is None or dist < best[0]:
                best = (dist, val)
    return best[1] if best is not None else None


def scan_growth_screen_bgr(
    bgr,
    store,
    *,
    persist_scan: bool = True,
    cancel=None,
    ocr_boxes_override: list[dict] | None = None,
    header_hint: tuple[str | None, tuple[int, int, int, int] | None] | None = None,
    points_hint: int | None = None,
) -> GrowthScanResult:
    """One-shot ``[`` character growth screen scanner & dynamic Mastery priority planner."""
    from economy import Economy
    from growth import BRANCH_LABELS, GrowthGuide, GrowthScanResult, LIVING_BY_KEY

    if bgr is None and ocr_boxes_override is None:
        raise ValueError("분석할 화면 프레임이 없습니다.")
    h, w = (bgr.shape[:2] if bgr is not None else (1080, 1920))
    boxes = list(ocr_boxes_override) if ocr_boxes_override is not None else _ocr_bgr_boxes(bgr, scale=1, cancel=cancel)

    body_boxes = [b for b in boxes if b["y"] >= int(h * 0.09)]
    body_text = " ".join(b["text"] for b in body_boxes)
    body_compact = _compact_norm(body_text)

    branch_boxes: dict[str, tuple[int, int, int, int]] = {}
    for meta in MASTERY_BRANCHES:
        br = meta["branch"]
        ko_key = _compact_norm(meta["name_ko"])
        en_key = _compact_norm(meta["name_en"])
        for b in body_boxes:
            c = _compact_norm(b["text"])
            if not c or len(c) > 16:
                continue
            if c == ko_key or c == en_key or (len(ko_key) >= 2 and ko_key in c and len(c) <= len(ko_key) + 3):
                branch_boxes[br] = (int(b["x"]), int(b["y"]), int(b["w"]), int(b["h"]))
                break

    guide = GrowthGuide(store)
    updates: list[str] = []

    if len(branch_boxes) >= 3:
        rem_pts: int | None = points_hint
        if rem_pts is None and bgr is not None and ocr_boxes_override is None:
            rem_pts = _read_mastery_points_from_right_panel(bgr, cancel=cancel)
        if rem_pts is None:
            for b in body_boxes:
                if "포인트" in b["text"]:
                    rem_pts = _extract_nearby_int(
                        b, body_boxes, lo=0, hi=91,
                        max_dx=int(w * 0.14), max_dy=int(h * 0.14),
                    )
                    break
        if persist_scan and rem_pts is not None:
            prof = store.profiles.active()
            if prof.mastery_points != rem_pts:
                store.profiles.update(prof.profile_id, mastery_points=rem_pts)
                updates.append(f"잔여 숙련 포인트 {rem_pts}pt 반영")
        plan = guide.compute_mastery_priority_plan(remaining_points_override=rem_pts)
        summary = [
            f"숙련 개요(해골) 감지 · {plan.point_status_label}",
            f"활성 빌드: {plan.build_name} · {plan.profession_synergy_note}",
        ]
        if plan.off_build_note:
            summary.append(plan.off_build_note)
        return GrowthScanResult(
            screen_kind="mastery_overview",
            detected_branch=None,
            branch_boxes=branch_boxes,
            node_boxes={},
            remaining_points=rem_pts,
            scanned_character_key=None,
            scanned_level=None,
            scanned_professions=(),
            scanned_skill_ranks={},
            updates_applied=tuple(updates),
            plan=plan,
            summary_lines=tuple(summary),
            status_message=f"숙련 개요(해골) 우선순위 표시 · {plan.build_name} ({plan.point_status_label})",
        )

    prof_candidates: list[tuple[str, int | None, int]] = []
    seen_pkeys: set[str] = set()
    used_box_ids: set[int] = set()
    for pkey, aliases in _PROF_SCAN_ORDER:
        for bi, b in enumerate(body_boxes):
            if bi in used_box_ids:
                continue
            raw_t = b["text"]
            c = _compact_norm(raw_t)
            if not c or len(c) > 22:
                continue
            if pkey == "artificer" and ("총기" in c or "등급" in c or "225" in raw_t):
                continue
            if any(_compact_norm(al) in c for al in aliases):
                lvl = _extract_nearby_int(
                    b, body_boxes, lo=1, hi=300,
                    max_dx=int(w * 0.26), max_dy=int(h * 0.12),
                )
                if pkey not in seen_pkeys:
                    seen_pkeys.add(pkey)
                    used_box_ids.add(bi)
                    prof_candidates.append((pkey, lvl, int(b["y"])))
                break

    if len(prof_candidates) > 2:
        with_lvl = [it for it in prof_candidates if it[1] is not None]
        pool = with_lvl if with_lvl else prof_candidates
        pool.sort(key=lambda it: (0 if it[1] is not None else 1, -(it[1] or 0), it[2]))
        gather_pick = next((it for it in pool if PROFESSION_PAIRS.get(it[0], {}).get("kind") == "채집"), None)
        craft_pick = next((it for it in pool if PROFESSION_PAIRS.get(it[0], {}).get("kind") == "제작"), None)
        picked: list[tuple[str, int | None, int]] = []
        if gather_pick:
            picked.append(gather_pick)
        if craft_pick:
            picked.append(craft_pick)
        for it in pool:
            if len(picked) >= 2:
                break
            if all(p[0] != it[0] for p in picked):
                picked.append(it)
        prof_candidates = picked

    scanned_profs: list[tuple[str, int]] = [
        (pk, lvl if lvl is not None else 1) for pk, lvl, _y in prof_candidates[:2]
    ]

    prof_context = (
        len(scanned_profs) >= 1
        and (
            len(scanned_profs) >= 2
            or any(tok in body_text for tok in ("채집", "제작", "수습", "숙련공", "전문가", "대가", "직업", "/300", "전문 기술"))
        )
    )
    if prof_context:
        econ = Economy(store)
        chosen = scanned_profs[:2]
        if persist_scan:
            if len(chosen) >= 2:
                synced = econ.set_equipped_professions(chosen, replace_slots=True)
                for pkey, plvl in synced:
                    updates.append(f"{_PROF_KO_BY_KEY.get(pkey, pkey)} Lv.{plvl} 저장")
                chosen = list(synced)
            else:
                for pkey, plvl in chosen:
                    econ.save_profession(pkey, int(plvl))
                    updates.append(f"{_PROF_KO_BY_KEY.get(pkey, pkey)} Lv.{plvl} 저장")
            store.invalidate_caches()
        plan = guide.compute_mastery_priority_plan()
        prof_desc = " + ".join(f"{_PROF_KO_BY_KEY.get(k, k)} Lv.{v}" for k, v in chosen)
        g_info = guide.menu_guidance("profession")
        summary = [
            f"직업 스캔 완료 ({len(chosen)}/2 슬롯): {prof_desc}",
            *g_info.get("items", [])[:3],
        ]
        return GrowthScanResult(
            screen_kind="profession",
            detected_branch=None,
            branch_boxes={},
            node_boxes={},
            remaining_points=None,
            scanned_character_key=None,
            scanned_level=None,
            scanned_professions=tuple(chosen),
            scanned_skill_ranks={},
            updates_applied=tuple(updates),
            plan=plan,
            summary_lines=tuple(summary),
            status_message=f"직업 2슬롯 동기화 완료 ({prof_desc}) · 숙련 탭에서 [ 키로 우선순위를 확인하세요.",
        )

    non_combat_skills = [
        sk for sk in guide.list_skills("mastery")
        if int(sk["allocatable"]) and sk["branch"] in ("cunning", "physiology", "survival")
    ]
    node_boxes: dict[str, tuple[int, int, int, int]] = {}
    scanned_ranks: dict[str, int] = {}
    branch_votes: dict[str, int] = {}
    for sk in non_combat_skills:
        sid = sk["skill_id"]
        en_key = _compact_norm(sk["name_en"])
        ko_key = _compact_norm((sk["name_ko"] or "").split("(", 1)[0])
        extra_keys = tuple(_compact_norm(a) for a in _SKILL_SCAN_ALIASES.get(sid, ()))
        hits = []
        for b in body_boxes:
            c = _compact_norm(b["text"])
            if (
                (len(en_key) >= 4 and en_key in c)
                or (len(ko_key) >= 2 and ko_key in c)
                or any(len(ak) >= 2 and ak in c for ak in extra_keys)
            ):
                hits.append(b)
        if len(hits) == 1:
            hb = hits[0]
            branch_votes[sk["branch"]] = branch_votes.get(sk["branch"], 0) + 2
            # Only treat left/center hits as tile node boxes (right-panel title text is not a skill tile!)
            if hb["x"] < int(w * 0.60):
                node_boxes[sid] = (int(hb["x"]), int(hb["y"]), int(hb["w"]), int(hb["h"]))
            max_r = int(sk["max_rank"])
            for cand_b in [hb, *body_boxes]:
                if cand_b is not hb:
                    if abs(cand_b["x"] - hb["x"]) > int(w * 0.14) or abs(cand_b["y"] - hb["y"]) > int(h * 0.08):
                        continue
                m = _RANK_RATIO_RE.search(cand_b["text"])
                if m:
                    cv_r, mv_r = int(m.group(1)), int(m.group(2))
                    if mv_r == max_r and 0 <= cv_r <= max_r:
                        scanned_ranks[sid] = cv_r
                        break

    detected_branch: str | None = None
    combat_branch: str | None = None
    if branch_votes:
        detected_branch = max(branch_votes, key=branch_votes.get)
    elif len(branch_boxes) == 1:
        only_br = next(iter(branch_boxes))
        if only_br in ("cunning", "physiology", "survival"):
            detected_branch = only_br
        elif only_br in ("arms", "martial"):
            combat_branch = only_br

    # Fallback 1: Read dim top-left branch title ('기교'/'신체'/'생존'/'근접 전투'/'총기술') via 3x inverted OCR!
    # Uses precomputed header_hint when called from GrowthScanOverlayController worker (off Tk thread).
    if detected_branch is None and combat_branch is None:
        hdr_br, hdr_box = (
            header_hint
            if header_hint is not None
            else (
                _detect_mastery_branch_header(bgr, cancel=cancel)
                if (bgr is not None and ocr_boxes_override is None)
                else (None, None)
            )
        )
        if hdr_br in ("cunning", "physiology", "survival"):
            detected_branch = hdr_br
            if hdr_box is not None:
                branch_boxes[hdr_br] = hdr_box
        elif hdr_br in ("arms", "martial"):
            combat_branch = hdr_br
            if hdr_box is not None:
                branch_boxes[hdr_br] = hdr_box

    # Fallback 2: Right-panel hovered skill description match (e.g. '보관 용기 안 전리품의 식별 속도' -> cunning!)
    hovered_sid_rp = _match_right_panel_skill_id(body_boxes, w, h, non_combat_skills)
    if detected_branch is None and hovered_sid_rp:
        sk_rp = next((s for s in non_combat_skills if s["skill_id"] == hovered_sid_rp), None)
        if sk_rp and sk_rp["branch"] in ("cunning", "physiology", "survival"):
            detected_branch = sk_rp["branch"]

    # Fallback 3: Detect combat Mastery sub-tree via right-panel combat keywords + dynamic tile grid (pure NumPy!)
    if detected_branch is None and combat_branch is None and bgr is not None:
        right_c = _compact_norm(" ".join(
            b["text"] for b in body_boxes if b["x"] >= int(w * 0.60)
        ))
        if any(tok in right_c for tok in ("재장전", "장전봉", "화기", "총기", "사격", "반동")):
            if len(_detect_mastery_tile_rows_dynamic(bgr)) >= 2:
                combat_branch = "martial"
        elif any(tok in right_c for tok in ("근접", "강공격", "막기", "쳐내기", "베기")):
            if len(_detect_mastery_tile_rows_dynamic(bgr)) >= 2:
                combat_branch = "arms"

    if combat_branch is not None and detected_branch is None:
        plan = guide.compute_mastery_priority_plan()
        br_name = BRANCH_LABELS.get(combat_branch, combat_branch)
        return GrowthScanResult(
            screen_kind="mastery_combat_excluded",
            detected_branch=combat_branch,
            branch_boxes=branch_boxes,
            node_boxes={},
            remaining_points=None,
            scanned_character_key=None,
            scanned_level=None,
            scanned_professions=(),
            scanned_skill_ranks={},
            updates_applied=(),
            plan=plan,
            summary_lines=(
                f"{br_name} — 전투 계열 제외 (AGENTS.md 비전투 원칙)",
                "전투 계열(근접 전투 · 총기술)은 추천·동기화 대상에서 제외됩니다.",
                "기교 · 신체 · 생존 탭 또는 숙련 개요(해골)에서 [ 키를 눌러주세요.",
            ),
            status_message=f"{br_name}은 전투 계열로 비전투 가이드 추천에서 제외됩니다.",
        )

    if detected_branch is not None and (
        node_boxes
        or hovered_sid_rp is not None
        or any(tok in body_text for tok in ("티어", "랭크", "포인트", "초기화", "숙련", "강화", "단계"))
    ):
        # 1st-stage visual scan: ALWAYS run dynamic tile detector whenever bgr is present (pure NumPy <8ms, zero OCR)!
        if bgr is not None:
            g_boxes, g_ranks, _g_hov = _scan_mastery_tile_grid_dynamic(
                bgr,
                detected_branch,
                non_combat_skills,
                body_boxes,
                body_text,
                cancel=cancel,
                allow_badge_ocr=(ocr_boxes_override is None),
            )
            for sid_g, box_g in g_boxes.items():
                node_boxes[sid_g] = box_g
            for sid_g, rk_g in g_ranks.items():
                scanned_ranks[sid_g] = rk_g

        # 2nd-stage description value verifier (arrow ratio `15%->20%` or per-rank scaling `100%/20%=5`)
        desc_verified_note = ""
        if hovered_sid_rp:
            sk_h = next((s for s in non_combat_skills if s["skill_id"] == hovered_sid_rp), None)
            if sk_h and sk_h["branch"] == detected_branch:
                right_desc = " ".join(
                    b["text"] for b in body_boxes
                    if b["x"] >= int(w * 0.60) and int(h * 0.14) <= b["y"] <= int(h * 0.48)
                )
                desc_rk, desc_src = _infer_rank_from_description(
                    hovered_sid_rp, right_desc, int(sk_h["max_rank"]),
                )
                if desc_rk is not None:
                    cur_primary = scanned_ranks.get(hovered_sid_rp)
                    if cur_primary is None or (cur_primary != desc_rk and (desc_src.startswith("arrow:") or desc_rk == int(sk_h["max_rank"]))):
                        scanned_ranks[hovered_sid_rp] = desc_rk
                        desc_verified_note = f"설명값 2차 검증({desc_src}→{desc_rk}랭크)"

        br_rem_pts: int | None = points_hint
        if br_rem_pts is None and bgr is not None and ocr_boxes_override is None:
            br_rem_pts = _read_mastery_points_from_right_panel(bgr, cancel=cancel)
        if br_rem_pts is None:
            for b in body_boxes:
                if "포인트" in b["text"]:
                    br_rem_pts = _extract_nearby_int(
                        b, body_boxes, lo=0, hi=91,
                        max_dx=int(w * 0.14), max_dy=int(h * 0.10),
                    )
                    break
        if persist_scan:
            if br_rem_pts is not None:
                prof = store.profiles.active()
                if prof.mastery_points != br_rem_pts:
                    store.profiles.update(prof.profile_id, mastery_points=br_rem_pts)
                    updates.append(f"잔여 숙련 포인트 {br_rem_pts}pt 반영")
            for sid, rk in scanned_ranks.items():
                guide.set_user_skill_rank(sid, rk)
                if rk > 0:
                    sk_name = next((s["name_ko"].split("(", 1)[0].strip() for s in non_combat_skills if s["skill_id"] == sid), sid)
                    updates.append(f"{sk_name} {rk}랭크")
            if desc_verified_note:
                updates.append(desc_verified_note)
            if scanned_ranks:
                guide.mark_branch_synced(detected_branch)
        plan = guide.compute_mastery_priority_plan(remaining_points_override=br_rem_pts)
        br_plan = next((b for b in plan.branches if b.branch == detected_branch), None)
        br_name = BRANCH_LABELS.get(detected_branch, detected_branch)
        invested_cnt = sum(1 for rk in scanned_ranks.values() if rk > 0)
        summary = [
            f"숙련 세부 계열: {br_name} · {plan.build_name} ({plan.point_status_label})",
            f"관측 타일 {len(node_boxes)}개 · 랭크 동기화 {len(scanned_ranks)}건 (투자 {invested_cnt}종)",
        ]
        if br_plan and br_plan.top_skill:
            ts = br_plan.top_skill
            summary.append(f"하위 1순위: {ts.name_ko} ({ts.current_rank}→{ts.target_rank}) · {ts.status_label}")
        return GrowthScanResult(
            screen_kind="mastery_branch",
            detected_branch=detected_branch,
            branch_boxes=branch_boxes,
            node_boxes=node_boxes,
            remaining_points=br_rem_pts,
            scanned_character_key=None,
            scanned_level=None,
            scanned_professions=(),
            scanned_skill_ranks=scanned_ranks,
            updates_applied=tuple(updates),
            plan=plan,
            summary_lines=tuple(summary),
            status_message=f"{br_name} 세부 스킬 동기화 및 투자 순서 표시 ({plan.build_name})",
        )

    scanned_char: str | None = None
    for ckey, aliases in _LIVING_SCAN_ALIASES.items():
        if any(_compact_norm(al) in body_compact for al in aliases):
            scanned_char = ckey
            break
    scanned_lvl: int | None = None
    for b in boxes:
        for pat in _LEVEL_PATTERNS[:1]:
            m = pat.search(b["text"])
            if m:
                v = int(m.group(1))
                if 1 <= v <= 100:
                    scanned_lvl = v
                    break
        if scanned_lvl is not None:
            break

    has_ability_slots = any(tok in body_text for tok in ("패시브", "전술", "궁극", "자동 해금"))
    xp_ratio_match = _XP_RATIO_RE.search(body_text)
    xp_pct_match = _XP_PCT_RE.search(body_text)
    prestige_match = _PRESTIGE_RE.search(body_text)
    xp_context = (
        not has_ability_slots
        and (
            any(tok in body_text for tok in ("경험치", "프레스티지", "정신의 씨앗", "다음 레벨", "XP", "xp", "Prestige"))
            or (xp_ratio_match is not None and int(xp_ratio_match.group(2).replace(",", "")) >= 200)
        )
    )
    if xp_context:
        cur_xp: int | None = None
        nxt_xp: int | None = None
        if xp_ratio_match is not None:
            c_v = int(xp_ratio_match.group(1).replace(",", ""))
            n_v = int(xp_ratio_match.group(2).replace(",", ""))
            if n_v >= 100 and 0 <= c_v <= n_v * 2:
                cur_xp, nxt_xp = c_v, n_v
        xp_pct: float | None = None
        if xp_pct_match is not None:
            p_v = float(xp_pct_match.group(1))
            if 0.0 <= p_v <= 100.0:
                xp_pct = p_v
        prestige_lvl: int | None = int(prestige_match.group(1)) if prestige_match is not None else None
        if scanned_lvl is None:
            for b in body_boxes:
                if any(k in b["text"] for k in ("레벨", "Lv", "LEVEL", "경험치")):
                    cand_l = _extract_nearby_int(b, body_boxes, lo=1, hi=100, max_dx=int(w * 0.16), max_dy=int(h * 0.08))
                    if cand_l is not None:
                        scanned_lvl = cand_l
                        break

        xp_snap = None
        if persist_scan:
            xp_snap = guide.save_xp_snapshot(
                level=scanned_lvl,
                current_xp=cur_xp,
                next_xp=nxt_xp,
                xp_pct=xp_pct,
                prestige_level=prestige_lvl,
                source="hotkey_scan",
            )
            if scanned_lvl is not None:
                updates.append(f"레벨 Lv.{scanned_lvl} 동기화")
            if cur_xp is not None and nxt_xp is not None:
                updates.append(f"경험치 {cur_xp:,}/{nxt_xp:,} 반영")
            elif xp_pct is not None:
                updates.append(f"경험치 {xp_pct:.1f}% 반영")
            if prestige_lvl is not None:
                updates.append(f"프레스티지 {prestige_lvl} 반영")
            store.invalidate_caches()
        else:
            xp_snap = guide.get_xp_snapshot()
        plan = guide.compute_mastery_priority_plan()
        xp_info = guide.menu_guidance("xp_unlock")
        return GrowthScanResult(
            screen_kind="xp",
            detected_branch=None,
            branch_boxes={},
            node_boxes={},
            remaining_points=None,
            scanned_character_key=scanned_char,
            scanned_level=scanned_lvl,
            scanned_professions=(),
            scanned_skill_ranks={},
            updates_applied=tuple(updates),
            plan=plan,
            summary_lines=(xp_info.get("summary", ""), *xp_info.get("items", [])[:4]),
            status_message=f"경험치 동기화 완료 ({plan.profile_tag}) · {xp_info.get('summary', '')}",
            scanned_xp=xp_snap,
        )

    ability_context = has_ability_slots or ("능력" in body_text) or (
        scanned_char is not None and scanned_lvl is not None
    )
    if ability_context:
        if persist_scan:
            prof = store.profiles.active()
            kwargs = {}
            if scanned_lvl is not None and prof.character_level != scanned_lvl:
                kwargs["character_level"] = scanned_lvl
                updates.append(f"캐릭터 레벨 Lv.{scanned_lvl} 반영")
            if scanned_char and prof.character_key in ("", "other") and scanned_char in LIVING_BY_KEY:
                kwargs["character_key"] = scanned_char
                updates.append(f"캐릭터 {LIVING_BY_KEY[scanned_char]['name_ko']} 반영")
            if kwargs:
                store.profiles.update(prof.profile_id, **kwargs)
        plan = guide.compute_mastery_priority_plan()
        ab_info = guide.menu_guidance("ability")
        summary = [
            f"능력 스캔 완료 · {plan.profile_tag}",
            *ab_info.get("items", [])[:5],
        ]
        return GrowthScanResult(
            screen_kind="ability",
            detected_branch=None,
            branch_boxes={},
            node_boxes={},
            remaining_points=None,
            scanned_character_key=scanned_char,
            scanned_level=scanned_lvl,
            scanned_professions=(),
            scanned_skill_ranks={},
            updates_applied=tuple(updates),
            plan=plan,
            summary_lines=tuple(summary),
            status_message=f"능력 스캔 완료 ({plan.profile_tag}) · 캐릭터/직업별 추천 우선순위를 표시합니다.",
        )

    plan = guide.compute_mastery_priority_plan()
    return GrowthScanResult(
        screen_kind="unknown",
        detected_branch=None,
        branch_boxes={},
        node_boxes={},
        remaining_points=None,
        scanned_character_key=None,
        scanned_level=None,
        scanned_professions=(),
        scanned_skill_ranks={},
        updates_applied=(),
        plan=plan,
        summary_lines=(
            f"{plan.profile_tag} · {plan.build_name} ({plan.point_status_label})",
            "능력 / 숙련(해골·세부) / 경험치 / 직업 화면에서 [ 키를 누르면 자동 스캔과 순위가 표시됩니다.",
        ),
        status_message="성장 가이드 요약 표시 · 능력·숙련·경험치·직업 화면에서 [ 키를 누르면 자동 스캔합니다.",
    )
