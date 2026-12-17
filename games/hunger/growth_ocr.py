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
from typing import TYPE_CHECKING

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
    "mastery_cunning_alternate_escape": ("대체탈출로", "비상탈출구"),
    "mastery_cunning_softly_softly": ("살금살금", "조용한손길"),
    "mastery_cunning_bloodhound": ("블러드하운드", "추적견"),
    "mastery_phys_catching_breath": ("숨고르기", "호흡가다듬기"),
    "mastery_phys_steel_spine": ("강철척추", "강화척추"),
    "mastery_surv_detect_trap": ("함정탐지",),
    "mastery_surv_careful_application": ("신중한처치",),
    "mastery_surv_clever_hands": ("재주좋은손",),
    "mastery_surv_break_mechanism": ("장치부수기",),
}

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


def _ocr_crop_simple(bgr_crop, *, scale: int = 2, invert: bool = False, cancel=None) -> list[str]:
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
        return recognize(path=tmp, language="ko", cancel=cancel)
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
    if "숙련" not in joined and "포인트" not in joined:
        lines = _ocr_crop_simple(panel, scale=2, invert=False, cancel=cancel)
        joined = " ".join(lines)
        found = _extract_between_header_and_buttons(joined)
        if found is not None:
            return found
    if "숙련" not in joined and "포인트" not in joined:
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
        rem_pts: int | None = None
        if bgr is not None and ocr_boxes_override is None:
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
            node_boxes[sid] = (int(hb["x"]), int(hb["y"]), int(hb["w"]), int(hb["h"]))
            branch_votes[sk["branch"]] = branch_votes.get(sk["branch"], 0) + 2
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
    if branch_votes:
        detected_branch = max(branch_votes, key=branch_votes.get)
    elif len(branch_boxes) == 1:
        only_br = next(iter(branch_boxes))
        if only_br in ("cunning", "physiology", "survival"):
            detected_branch = only_br

    if detected_branch is not None and (
        node_boxes or any(tok in body_text for tok in ("티어", "랭크", "포인트", "초기화", "숙련", "강화", "단계"))
    ):
        br_rem_pts: int | None = None
        if bgr is not None and ocr_boxes_override is None:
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
                sk_name = next((s["name_ko"].split("(", 1)[0].strip() for s in non_combat_skills if s["skill_id"] == sid), sid)
                updates.append(f"{sk_name} {rk}랭크 반영")
        plan = guide.compute_mastery_priority_plan(remaining_points_override=br_rem_pts)
        br_plan = next((b for b in plan.branches if b.branch == detected_branch), None)
        br_name = BRANCH_LABELS.get(detected_branch, detected_branch)
        summary = [
            f"숙련 세부 계열: {br_name} · {plan.build_name} ({plan.point_status_label})",
            f"관측 노드 {len(node_boxes)}개 · 랭크 반영 {len(scanned_ranks)}건",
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
            status_message=f"{br_name} 세부 스킬 투자 순서 표시 ({plan.build_name})",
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
