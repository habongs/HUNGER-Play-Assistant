"""3-Tier Hybrid AI Natural-Language Command Assistant (v2.3.0).

Allows gamers to flexibly configure profiles, characters, non-combat Mastery builds,
2-slot professions, item targets/locks, and overlay settings via natural Korean prompts:

  - Tier 0 (`local`):  100% free, offline, 0ms rule-based Korean intent parser.
  - Tier 1 (`bridge`): 100% free, zero-token clipboard bridge — exports a compact structured
                       prompt for free web ChatGPT/Gemini/Claude and validates pasted JSON.
  - Tier 2 (`byok`):   Optional user-supplied API key (Google Gemini AI Studio free tier,
                       OpenAI-compatible endpoint) or 100% free local Ollama (`127.0.0.1:11434`).
                       Zero network calls unless explicitly triggered by the user; keys stay
                       strictly in local SQLite `settings` and are masked in all API responses.

Absolute safety guarantees (AGENTS.md):
  - AI NEVER mutates SQLite directly. Every tier outputs a strictly allow-listed JSON action plan
    that MUST pass schema validation and explicit user preview/confirmation before execution.
  - Combat helpers / combat mastery trees ('arms', 'martial') are strictly rejected per Rule #2.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import re
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from growth import BUILD_COLOR_PRESETS, GrowthGuide, _PROF_KO_BY_KEY
from growth_seed import LIVING_BY_KEY, PROFESSION_PAIRS
from radial_menu import RADIAL_KEY_PRESETS

AI_PROVIDER_KEY = "ai.provider.v1"
AI_MODEL_KEY = "ai.model.v1"
AI_BASE_URL_KEY = "ai.base_url.v1"
AI_API_KEY_SETTING = "ai.api_key.v1"

ALLOWED_AI_PROVIDERS: dict[str, dict[str, str]] = {
    "gemini": {
        "label": "Google Gemini (AI Studio 무료 티어 권장)",
        "default_model": "gemini-2.5-flash",
        "default_base_url": "https://generativelanguage.googleapis.com/v1beta",
    },
    "ollama": {
        "label": "로컬 Ollama (100% 무료 · 오프라인 · 키 불필요)",
        "default_model": "qwen2.5:7b",
        "default_base_url": "http://127.0.0.1:11434",
    },
    "openai": {
        "label": "OpenAI 호환 API (GPT-4o-mini 등)",
        "default_model": "gpt-4o-mini",
        "default_base_url": "https://api.openai.com/v1",
    },
}

ALLOWED_ACTION_TYPES = frozenset(
    {
        "create_profile",
        "switch_profile",
        "update_profile",
        "set_professions",
        "set_active_build",
        "create_custom_build",
        "set_item_target",
        "set_item_lock",
        "update_overlay_settings",
    }
)

_NON_COMBAT_BRANCHES = frozenset({"cunning", "physiology", "survival"})

_CHAR_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("gabriel", ("가브리엘", "gabriel")),
    ("hugo", ("휴고", "hugo")),
    ("eva", ("에바", "eva")),
    ("marie", ("마리", "marie")),
    ("otto", ("오토", "otto")),
    ("serine", ("세린느", "세린", "serine")),
)

_PROF_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("gunsmith", ("총기 장인", "총기장인", "gunsmith")),
    ("outfitter", ("복식 제작자", "복식제작자", "장비제작자", "재봉사", "outfitter")),
    ("scavenger", ("수집가", "스캐빈저", "scavenger")),
    ("naturalist", ("박물학자", "자연학자", "naturalist")),
    ("conservator", ("보존가", "복원가", "conservator")),
    ("metallurgist", ("야금술사", "대장장이", "metallurgist")),
    ("physician", ("의사", "의무관", "physician")),
    ("cook", ("요리사", "조리사", "cook")),
    ("artificer", ("장인", "기술자", "artificer")),
)

_BUILD_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("preset_farming_efficiency", ("파밍 효율", "파밍형", "파밍", "은신", "기교 중심", "수색")),
    ("preset_carry_storage", ("보관·운반", "보관 운반", "운반형", "운반", "가방 확장", "신체 중심", "들고")),
    ("preset_gather_craft", ("채집·제작", "채집 제작", "채집형", "제작형", "채집", "제작")),
)

_COMBAT_TERMS = (
    "전투 집중",
    "전투형",
    "근접 전투",
    "총기술",
    "전투 빌드",
    "패링",
    "딜량",
    "전투 보조",
    "pvp",
    "dps",
)

_SKILL_EXTRA_ALIASES: dict[str, tuple[str, ...]] = {
    "mastery_cunning_discerning": ("안목", "discerning"),
    "mastery_cunning_alternate_escape": ("대체 탈출로", "대체탈출로", "비밀 탈출", "alternate escape"),
    "mastery_cunning_softly_softly": ("살금살금", "소음 감소", "softly softly"),
    "mastery_cunning_efficient": ("효율 정리", "efficient"),
    "mastery_cunning_pinpoint": ("정밀 식별", "pinpoint"),
    "mastery_cunning_bloodhound": ("블러드하운드", "bloodhound"),
    "mastery_cunning_hidden_sherpa": ("숨겨진 셰르파", "셰르파", "락박스", "hidden sherpa"),
    "mastery_phys_iron_spine": ("무쇠 척추", "무쇠척추", "iron spine"),
    "mastery_phys_endurance": ("지구력", "endurance"),
    "mastery_phys_catching_breath": ("숨 고르기", "숨고르기", "catching breath"),
    "mastery_phys_steel_spine": ("강철 척추", "강철척추", "steel spine"),
    "mastery_surv_careful_application": ("신중한 처치", "신중한처치", "careful application"),
    "mastery_surv_clever_hands": ("재주 좋은 손", "재주좋은손", "clever hands"),
    "mastery_surv_detect_trap": ("함정 탐지", "함정탐지", "detect trap"),
    "mastery_surv_break_mechanism": ("장치 부수기", "장치부수기", "break mechanism"),
}


@dataclass(frozen=True)
class CommandPlan:
    ok: bool
    tier: str                         # 'local' | 'bridge' | 'byok'
    summary: str
    warnings: tuple[str, ...]
    actions: tuple[dict[str, Any], ...]
    preview_lines: tuple[str, ...]
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _mask_secret(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if len(s) <= 6:
        return "••••"
    return f"{s[:3]}••••{s[-4:]}"


def get_ai_config(store) -> dict[str, Any]:
    """Return local AI BYOK/Ollama settings with API key strictly masked."""
    provider = str(store.get(AI_PROVIDER_KEY, "gemini") or "gemini").strip().lower()
    if provider not in ALLOWED_AI_PROVIDERS:
        provider = "gemini"
    meta = ALLOWED_AI_PROVIDERS[provider]
    model = str(store.get(AI_MODEL_KEY, "") or "").strip() or meta["default_model"]
    base_url = str(store.get(AI_BASE_URL_KEY, "") or "").strip() or meta["default_base_url"]
    raw_key = str(store.get(AI_API_KEY_SETTING, "") or "").strip()
    return {
        "provider": provider,
        "model": model,
        "base_url": base_url,
        "has_api_key": bool(raw_key),
        "api_key_masked": _mask_secret(raw_key),
        "requires_api_key": provider != "ollama",
        "providers": [
            {
                "id": k,
                "label": v["label"],
                "default_model": v["default_model"],
                "default_base_url": v["default_base_url"],
                "requires_api_key": k != "ollama",
            }
            for k, v in ALLOWED_AI_PROVIDERS.items()
        ],
    }


def save_ai_config(store, body: dict[str, Any]) -> dict[str, Any]:
    """Save BYOK/Ollama settings locally in SQLite `settings` (never logged or returned raw)."""
    if not isinstance(body, dict):
        raise ValueError("JSON 객체가 필요합니다.")
    with store.db:
        if "provider" in body:
            prov = str(body["provider"] or "").strip().lower()
            if prov not in ALLOWED_AI_PROVIDERS:
                raise ValueError(f"지원하지 않는 AI 제공자입니다: {prov}")
            store.set(AI_PROVIDER_KEY, prov)
            # Reset default model/url if provider changed without explicit overrides
            if "model" not in body:
                store.set(AI_MODEL_KEY, ALLOWED_AI_PROVIDERS[prov]["default_model"])
            if "base_url" not in body:
                store.set(AI_BASE_URL_KEY, ALLOWED_AI_PROVIDERS[prov]["default_base_url"])
        if "model" in body:
            model = str(body["model"] or "").strip()[:120]
            if not model:
                raise ValueError("모델명을 입력하세요.")
            store.set(AI_MODEL_KEY, model)
        if "base_url" in body:
            url = str(body["base_url"] or "").strip()[:240]
            if url and not (url.startswith("http://") or url.startswith("https://")):
                raise ValueError("base_url은 http:// 또는 https://로 시작해야 합니다.")
            store.set(AI_BASE_URL_KEY, url)
        if "clear_api_key" in body and bool(body["clear_api_key"]):
            store.set(AI_API_KEY_SETTING, "")
        elif "api_key" in body and body["api_key"] is not None:
            key = str(body["api_key"]).strip()
            if key and not key.startswith("••"):
                store.set(AI_API_KEY_SETTING, key)
    return {"ok": True, "config": get_ai_config(store)}


def _non_combat_skill_catalog(store) -> dict[str, dict[str, Any]]:
    guide = GrowthGuide(store)
    return {
        sk["skill_id"]: sk
        for sk in guide.list_skills("mastery")
        if int(sk.get("allocatable", 0)) and sk.get("branch") in _NON_COMBAT_BRANCHES
    }


def _describe_action(store, act: dict[str, Any], skills_by_id: dict[str, dict[str, Any]]) -> str:
    t = act["type"]
    if t == "create_profile":
        ckey = act["character_key"]
        clbl = LIVING_BY_KEY.get(ckey, {}).get("name_ko", ckey)
        return f"새 프로필 생성 및 전환: '{act['profile_name']}' ({clbl} · Lv.{act['character_level']})"
    if t == "switch_profile":
        pid_lbl = f"#{act.get('profile_id')}"
        return f"활성 캐릭터 프로필 전환: {act.get('profile_name') or pid_lbl}"
    if t == "update_profile":
        parts = []
        if "character_key" in act:
            ck = act["character_key"]
            parts.append(f"캐릭터 → {LIVING_BY_KEY.get(ck, {}).get('name_ko', ck)}")
        if "character_level" in act:
            parts.append(f"레벨 → Lv.{act['character_level']}")
        if "mastery_points" in act:
            parts.append(f"잔여 숙련 포인트 → {act['mastery_points']}pt")
        return "현재 프로필 수정: " + " · ".join(parts)
    if t == "set_professions":
        p_txt = ", ".join(
            f"{_PROF_KO_BY_KEY.get(p['name'], p['name'])} Lv.{p['level']}" for p in act["professions"]
        )
        return f"직업 2슬롯 설정: {p_txt or '초기화'}"
    if t == "set_active_build":
        bid = act["build_id"]
        row = store.db.execute("SELECT name FROM HA_Build WHERE build_id=?", (bid,)).fetchone()
        bname = row["name"] if row else bid
        return f"활성 숙련 빌드 전환: '{bname}'"
    if t == "create_custom_build":
        st_txt = " → ".join(
            f"{(skills_by_id.get(s['skill_id'], {}).get('name_ko', s['skill_id']).split('(', 1)[0].strip())} {s['target_rank']}"
            for s in act["steps"]
        )
        return f"커스텀 비전투 빌드 생성·적용: '{act['name']}' ({st_txt})"
    if t == "set_item_target":
        row = store.db.execute("SELECT ko FROM items WHERE id=?", (act["item_id"],)).fetchone()
        nm = row["ko"] if row else act["item_id"]
        tgt = act["target"]
        return f"아이템 목표 수량 설정: {nm} → {'자동(해제)' if tgt is None else f'{tgt}개'}"
    if t == "set_item_lock":
        row = store.db.execute("SELECT ko FROM items WHERE id=?", (act["item_id"],)).fetchone()
        nm = row["ko"] if row else act["item_id"]
        return f"아이템 보호(잠금) {'켜기' if act['locked'] else '해제'}: {nm}"
    if t == "update_overlay_settings":
        kv = []
        if "high_price" in act:
            kv.append(f"고가 기준 {act['high_price']:,}동")
        if "future_alpha_pct" in act:
            kv.append(f"미래 테두리 불투명도 {act['future_alpha_pct']}%")
        if "hover_compact" in act:
            kv.append(f"컴팩트 호버 {'ON' if act['hover_compact'] else 'OFF'}")
        if "protect_prof_mats" in act:
            kv.append(f"직업 재료 보호 {'ON' if act['protect_prof_mats'] else 'OFF'}")
        if "radial_key" in act:
            rk = act["radial_key"]
            kv.append(f"라디얼 키 {RADIAL_KEY_PRESETS.get(rk, {}).get('short', rk)}")
        if "hotkey_hud_enabled" in act:
            kv.append(f"단축키 HUD {'ON' if act['hotkey_hud_enabled'] else 'OFF'}")
        if "hotkey_hud_alpha_pct" in act:
            kv.append(f"HUD 불투명도 {act['hotkey_hud_alpha_pct']}%")
        if "hotkey_hud_auto_collapse_sec" in act:
            sec = act["hotkey_hud_auto_collapse_sec"]
            kv.append("HUD 항상 펼침" if sec == 0 else f"HUD {sec}초 후 1줄 접기")
        if "hotkey_hud_corner" in act:
            corner_ko = {"top_left": "좌상단", "top_right": "우상단", "bottom_left": "좌하단", "bottom_right": "우하단"}
            kv.append(f"HUD 위치 {corner_ko.get(act['hotkey_hud_corner'], act['hotkey_hud_corner'])}")
        return "오버레이 설정 변경: " + " · ".join(kv)
    return str(act)


def validate_and_normalize_actions(
    store,
    raw_actions: list[Any],
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Strictly validate every proposed AI action against the allow-list, DB catalog & non-combat rules."""
    if not isinstance(raw_actions, list):
        raise ValueError("actions 필드는 리스트여야 합니다.")
    if len(raw_actions) > 12:
        raise ValueError("한 번의 명령에서는 최대 12개의 작업만 실행할 수 있습니다.")

    skills_by_id = _non_combat_skill_catalog(store)
    normalized: list[dict[str, Any]] = []
    warnings: list[str] = []
    preview_lines: list[str] = []

    for idx, raw in enumerate(raw_actions, start=1):
        if not isinstance(raw, dict):
            warnings.append(f"작업 #{idx} 형식 오류로 제외됨")
            continue
        atype = str(raw.get("type") or "").strip()
        if atype not in ALLOWED_ACTION_TYPES:
            warnings.append(f"허용되지 않은 작업 '{atype}' 차단됨 (안전 정책)")
            continue

        if atype == "create_profile":
            ckey = str(raw.get("character_key") or "other").strip().lower()
            if ckey not in LIVING_BY_KEY and ckey != "other":
                ckey = "other"
            default_name = LIVING_BY_KEY.get(ckey, {}).get("name_ko", "새 캐릭터")
            pname = " ".join(str(raw.get("profile_name") or default_name).split())[:32] or default_name
            lvl = raw.get("character_level", 1)
            lvl = max(1, min(100, int(lvl))) if isinstance(lvl, (int, float)) and not isinstance(lvl, bool) else 1
            act = {
                "type": "create_profile",
                "profile_name": pname,
                "character_key": ckey,
                "character_level": lvl,
                "activate": bool(raw.get("activate", True)),
            }
        elif atype == "switch_profile":
            profiles = store.profiles.list_profiles()
            target_p = None
            if raw.get("profile_id") is not None:
                try:
                    pid = int(raw["profile_id"])
                    target_p = next((p for p in profiles if p.profile_id == pid), None)
                except (TypeError, ValueError):
                    target_p = None
            if target_p is None and raw.get("profile_name"):
                q = str(raw["profile_name"]).strip().lower()
                target_p = next((p for p in profiles if q in p.profile_name.lower()), None)
            if target_p is None and raw.get("character_key"):
                ck = str(raw["character_key"]).strip().lower()
                target_p = next((p for p in profiles if p.character_key.lower() == ck), None)
            if target_p is None:
                warnings.append("전환 대상 프로필을 찾지 못해 건너뛰었습니다.")
                continue
            act = {
                "type": "switch_profile",
                "profile_id": target_p.profile_id,
                "profile_name": target_p.display_tag,
            }
        elif atype == "update_profile":
            act = {"type": "update_profile"}
            if "character_key" in raw and raw["character_key"]:
                ck = str(raw["character_key"]).strip().lower()
                if ck in LIVING_BY_KEY or ck == "other":
                    act["character_key"] = ck
            if "character_level" in raw and raw["character_level"] is not None:
                act["character_level"] = max(1, min(100, int(raw["character_level"])))
            if "mastery_points" in raw and raw["mastery_points"] is not None:
                act["mastery_points"] = max(0, min(91, int(raw["mastery_points"])))
            if len(act) == 1:
                continue
        elif atype == "set_professions":
            profs_in = raw.get("professions")
            if not isinstance(profs_in, list):
                continue
            clean_profs: list[dict[str, Any]] = []
            seen_p: set[str] = set()
            for p in profs_in:
                if not isinstance(p, dict):
                    continue
                nm = str(p.get("name") or "").strip().lower()
                # Also accept Korean names cleanly
                if nm not in PROFESSION_PAIRS:
                    for pk, als in _PROF_ALIASES:
                        if any(a.lower() == nm for a in als):
                            nm = pk
                            break
                if nm not in PROFESSION_PAIRS or nm in seen_p:
                    continue
                lvl = p.get("level", 1)
                lvl = max(1, min(300, int(lvl))) if isinstance(lvl, (int, float)) and not isinstance(lvl, bool) else 1
                clean_profs.append({"name": nm, "level": lvl})
                seen_p.add(nm)
                if len(clean_profs) >= 2:
                    break
            if not clean_profs:
                warnings.append("인식된 공식 직업명이 없어 직업 설정을 건너뛰었습니다.")
                continue
            act = {"type": "set_professions", "professions": clean_profs}
        elif atype == "set_active_build":
            bid = str(raw.get("build_id") or "").strip()
            row = store.db.execute("SELECT build_id FROM HA_Build WHERE build_id=?", (bid,)).fetchone()
            if row is None:
                warnings.append(f"알 수 없는 빌드 ID '{bid}' 건너뜀")
                continue
            act = {"type": "set_active_build", "build_id": bid}
        elif atype == "create_custom_build":
            name = " ".join(str(raw.get("name") or "AI 맞춤 비전투 빌드").split())[:48]
            color = str(raw.get("color_hex") or "#14B8A6").strip().upper()
            if not re.fullmatch(r"#[0-9A-F]{6}", color):
                color = "#14B8A6"
            desc = " ".join(str(raw.get("description") or "AI 명령으로 생성된 비전투 숙련 순서").split())[:200]
            steps_in = raw.get("steps")
            if not isinstance(steps_in, list) or not steps_in:
                warnings.append("커스텀 빌드에 유효한 비전투 스킬 단계가 없어 건너뛰었습니다.")
                continue
            clean_steps: list[dict[str, Any]] = []
            seen_s: set[str] = set()
            for st in steps_in:
                if not isinstance(st, dict):
                    continue
                sid = str(st.get("skill_id") or "").strip()
                sk = skills_by_id.get(sid)
                if sk is None:
                    warnings.append(f"비전투 카탈로그 외 스킬 '{sid}' 제외됨 (전투 계열 제외 정책)")
                    continue
                if sid in seen_s:
                    continue
                seen_s.add(sid)
                tr = st.get("target_rank", sk["max_rank"])
                tr = max(1, min(int(sk["max_rank"]), int(tr))) if isinstance(tr, (int, float)) and not isinstance(tr, bool) else int(sk["max_rank"])
                rsn = " ".join(str(st.get("reason") or sk.get("effect_summary") or "").split())[:140]
                clean_steps.append({"skill_id": sid, "target_rank": tr, "reason": rsn})
            if not clean_steps:
                warnings.append("허용된 비전투 숙련 스킬이 없어 커스텀 빌드 생성을 건너뛰었습니다.")
                continue
            act = {
                "type": "create_custom_build",
                "name": name,
                "color_hex": color,
                "description": desc,
                "steps": clean_steps,
            }
        elif atype == "set_item_target":
            iid = str(raw.get("item_id") or "").strip()
            row = store.db.execute("SELECT id FROM items WHERE id=? AND active=1", (iid,)).fetchone()
            if row is None:
                warnings.append(f"활성 아이템 DB에서 '{iid}'를 찾지 못해 건너뛰었습니다.")
                continue
            tgt = raw.get("target")
            if tgt is not None:
                if isinstance(tgt, bool) or not isinstance(tgt, (int, float)):
                    continue
                tgt = max(0, min(1_000_000, int(tgt)))
            act = {"type": "set_item_target", "item_id": iid, "target": tgt}
        elif atype == "set_item_lock":
            iid = str(raw.get("item_id") or "").strip()
            row = store.db.execute("SELECT id FROM items WHERE id=? AND active=1", (iid,)).fetchone()
            if row is None:
                warnings.append(f"활성 아이템 DB에서 '{iid}'를 찾지 못해 건너뛰었습니다.")
                continue
            act = {"type": "set_item_lock", "item_id": iid, "locked": bool(raw.get("locked", True))}
        elif atype == "update_overlay_settings":
            act = {"type": "update_overlay_settings"}
            if "high_price" in raw and not isinstance(raw["high_price"], bool):
                act["high_price"] = max(1, min(999_999_999, int(raw["high_price"])))
            if "future_alpha_pct" in raw and not isinstance(raw["future_alpha_pct"], bool):
                act["future_alpha_pct"] = max(10, min(100, int(raw["future_alpha_pct"])))
            if "hover_compact" in raw:
                act["hover_compact"] = bool(raw["hover_compact"])
            if "protect_prof_mats" in raw:
                act["protect_prof_mats"] = bool(raw["protect_prof_mats"])
            if "radial_key" in raw:
                rk = str(raw["radial_key"]).strip().lower()
                if rk in RADIAL_KEY_PRESETS:
                    act["radial_key"] = rk
            if "hotkey_hud_enabled" in raw:
                act["hotkey_hud_enabled"] = bool(raw["hotkey_hud_enabled"])
            if "hotkey_hud_alpha_pct" in raw and not isinstance(raw["hotkey_hud_alpha_pct"], bool):
                act["hotkey_hud_alpha_pct"] = max(20, min(95, int(raw["hotkey_hud_alpha_pct"])))
            if "hotkey_hud_auto_collapse_sec" in raw and not isinstance(raw["hotkey_hud_auto_collapse_sec"], bool):
                act["hotkey_hud_auto_collapse_sec"] = max(0, min(30, int(raw["hotkey_hud_auto_collapse_sec"])))
            if "hotkey_hud_corner" in raw:
                hc = str(raw["hotkey_hud_corner"]).strip().lower()
                if hc in ("top_left", "top_right", "bottom_left", "bottom_right"):
                    act["hotkey_hud_corner"] = hc
            if len(act) == 1:
                continue
        else:
            continue

        normalized.append(act)
        preview_lines.append(_describe_action(store, act, skills_by_id))

    return normalized, warnings, preview_lines


# ------------------------------------------------------------------
# Tier 0: 100% Free Local Korean Intent Parser (Offline, 0ms)
# ------------------------------------------------------------------
def parse_local_command(store, prompt_text: str) -> CommandPlan:
    """Parse natural Korean instructions into safe, previewable JSON actions without any API tokens."""
    text = " ".join((prompt_text or "").split())
    if not text:
        return CommandPlan(False, "local", "", (), (), (), error="명령을 입력해 주세요.")

    low = text.lower()
    raw_actions: list[dict[str, Any]] = []
    warnings: list[str] = []

    # 0. Check non-combat rule gracefully
    combat_requested = any(term in low for term in _COMBAT_TERMS)
    if combat_requested:
        warnings.append(
            "비전투·EAC 안전 원칙(AGENTS.md)에 따라 근접 전투/총기술·실시간 전투 보조는 자동 추천에서 제외합니다. "
            "대신 캐릭터 생존·운반·기동에 가장 가까운 비전투 빌드로 안전하게 구성했습니다."
        )

    # 1. Character detection + create vs switch vs update profile
    detected_char: str | None = None
    for ckey, aliases in _CHAR_ALIASES:
        if any(al in low for al in aliases):
            detected_char = ckey
            break

    lvl_m = re.search(r"(?:레벨|lv\.?)\s*(\d{1,3})(?!\d)|(?<!\d)(\d{1,3})\s*(?:레벨|렙)", text, re.IGNORECASE)
    detected_level: int | None = None
    if lvl_m:
        lv = int(lvl_m.group(1) or lvl_m.group(2))
        if 1 <= lv <= 100:
            detected_level = lv

    pts_m = re.search(r"(?:숙련\s*)?포인트\s*(\d{1,2})(?!\d)", text)
    detected_pts: int | None = int(pts_m.group(1)) if pts_m and 0 <= int(pts_m.group(1)) <= 91 else None

    wants_create = any(k in text for k in ("새로", "생성", "추가", "키우고", "키울", "부캐", "만들어")) and detected_char is not None
    wants_switch = any(k in text for k in ("바꾸", "바꿔", "전환", "변경", "선택")) and detected_char is not None and not wants_create

    profiles = store.profiles.list_profiles()
    existing_for_char = next((p for p in profiles if p.character_key.lower() == detected_char), None) if detected_char else None

    if wants_switch and existing_for_char is not None:
        raw_actions.append({"type": "switch_profile", "profile_id": existing_for_char.profile_id})
        if detected_level is not None or detected_pts is not None:
            upd: dict[str, Any] = {"type": "update_profile"}
            if detected_level is not None:
                upd["character_level"] = detected_level
            if detected_pts is not None:
                upd["mastery_points"] = detected_pts
            raw_actions.append(upd)
    elif wants_create and detected_char is not None:
        # Optional custom nickname in quotes or default Korean character name
        quote_m = re.search(r"['\"]([^'\"]{1,24})['\"]", text)
        base_ko = LIVING_BY_KEY[detected_char]["name_ko"]
        pname = quote_m.group(1).strip() if quote_m else (f"{base_ko} 부캐" if existing_for_char else base_ko)
        raw_actions.append(
            {
                "type": "create_profile",
                "profile_name": pname,
                "character_key": detected_char,
                "character_level": detected_level or 1,
                "activate": True,
            }
        )
    elif detected_char is not None and existing_for_char is not None and store.profiles.active().character_key.lower() != detected_char:
        raw_actions.append({"type": "switch_profile", "profile_id": existing_for_char.profile_id})
    elif detected_level is not None or detected_pts is not None:
        upd = {"type": "update_profile"}
        if detected_level is not None:
            upd["character_level"] = detected_level
        if detected_pts is not None:
            upd["mastery_points"] = detected_pts
        raw_actions.append(upd)

    # 2. Professions (up to 2 with optional levels, e.g. '수집가 50 야금술사 30')
    found_profs: list[tuple[int, str, int]] = []
    for pkey, aliases in _PROF_ALIASES:
        for al in aliases:
            pos = low.find(al.lower())
            if pos != -1:
                after = text[pos + len(al) : pos + len(al) + 18]
                lm = re.search(r"(?:lv\.?|레벨)?\s*(\d{1,3})(?!\d)", after, re.IGNORECASE)
                plvl = max(1, min(300, int(lm.group(1)))) if lm else 1
                found_profs.append((pos, pkey, plvl))
                break
    if found_profs:
        # Deduplicate overlapping substrings (e.g. '총기 장인' vs '장인')
        found_profs.sort(key=lambda x: x[0])
        chosen_p: list[dict[str, Any]] = []
        used_pos: list[tuple[int, int]] = []
        for pos, pk, plvl in found_profs:
            if any(a <= pos < b for a, b in used_pos):
                continue
            if any(cp["name"] == pk for cp in chosen_p):
                continue
            chosen_p.append({"name": pk, "level": plvl})
            used_pos.append((pos, pos + 6))
            if len(chosen_p) >= 2:
                break
        if chosen_p:
            raw_actions.append({"type": "set_professions", "professions": chosen_p})

    # 3. Custom skill order vs Preset build selection
    skills_by_id = _non_combat_skill_catalog(store)
    mentioned_skills: list[tuple[int, str, int]] = []
    for sid, aliases in _SKILL_EXTRA_ALIASES.items():
        if sid not in skills_by_id:
            continue
        sk = skills_by_id[sid]
        for al in aliases:
            pos = low.find(al.lower())
            if pos != -1:
                after = text[pos + len(al) : pos + len(al) + 14]
                rm = re.search(r"(\d{1,2})\s*(?:레벨|랭크|pt|포인트)?", after, re.IGNORECASE)
                tr = max(1, min(int(sk["max_rank"]), int(rm.group(1)))) if rm else int(sk["max_rank"])
                mentioned_skills.append((pos, sid, tr))
                break
    mentioned_skills.sort(key=lambda x: x[0])

    if len(mentioned_skills) >= 2 or (len(mentioned_skills) == 1 and any(k in text for k in ("빌드", "커스텀", "스킬 순서", "스킬 구성"))):
        b_title = f"{LIVING_BY_KEY[detected_char]['name_ko']} 맞춤 빌드" if detected_char in LIVING_BY_KEY else "AI 맞춤 비전투 빌드"
        raw_actions.append(
            {
                "type": "create_custom_build",
                "name": b_title,
                "color_hex": BUILD_COLOR_PRESETS.get("파밍 효율형 (청록)", "#14B8A6"),
                "description": f"로컬 AI 명령으로 구성: {text[:120]}",
                "steps": [
                    {
                        "skill_id": sid,
                        "target_rank": tr,
                        "reason": skills_by_id[sid].get("effect_summary", ""),
                    }
                    for _p, sid, tr in mentioned_skills
                ],
            }
        )
    else:
        matched_preset: str | None = None
        for bid, kws in _BUILD_KEYWORDS:
            if any(kw in low for kw in kws):
                matched_preset = bid
                break
        if matched_preset is None and (combat_requested or wants_create) and detected_char in LIVING_BY_KEY:
            matched_preset = LIVING_BY_KEY[detected_char].get("recommended_build_id", "preset_farming_efficiency")
        if matched_preset:
            raw_actions.append({"type": "set_active_build", "build_id": matched_preset})

    # 4. Overlay settings (high price, future alpha, HUD auto-collapse, radial key)
    ov_patch: dict[str, Any] = {}
    hp_m = re.search(r"고가\s*(?:기준)?\s*(\d{2,7})\s*동?", text)
    if hp_m:
        ov_patch["high_price"] = int(hp_m.group(1))
    alpha_m = re.search(r"(?:미래\s*퀘스트?|노란\s*테두리|불투명도)\D{0,10}(\d{2,3})\s*(?:%|프로)", text)
    if alpha_m:
        ov_patch["future_alpha_pct"] = max(10, min(100, int(alpha_m.group(1))))
    col_m = re.search(r"(?:자동\s*접기|한줄|1줄|단축키\s*hud|우하단)\D{0,12}(\d{1,2})\s*초", text, re.IGNORECASE)
    if col_m:
        ov_patch["hotkey_hud_auto_collapse_sec"] = max(0, min(30, int(col_m.group(1))))
    elif "항상 펼" in text and ("hud" in low or "단축키" in text):
        ov_patch["hotkey_hud_auto_collapse_sec"] = 0
    if "좌상단" in text:
        ov_patch["hotkey_hud_corner"] = "top_left"
    elif "우상단" in text:
        ov_patch["hotkey_hud_corner"] = "top_right"
    elif "좌하단" in text:
        ov_patch["hotkey_hud_corner"] = "bottom_left"
    elif "우하단" in text and ("옮겨" in text or "이동" in text or "위치" in text):
        ov_patch["hotkey_hud_corner"] = "bottom_right"
    if "마우스 뒤로" in text:
        ov_patch["radial_key"] = "mouse_back"
    elif "마우스 앞으로" in text:
        ov_patch["radial_key"] = "mouse_forward"
    elif "물결" in text and "라디얼" in text:
        ov_patch["radial_key"] = "grave"
    if ov_patch:
        raw_actions.append({"type": "update_overlay_settings", **ov_patch})

    # 5. Item target / lock (e.g. '목탄 15개 목표로', '축축한 헝겊 보호 걸어줘')
    item_target_m = re.search(r"([가-힣A-Za-z0-9\-]{2,18})\s+(\d{1,5})\s*개\s*(?:목표|모으|보관)", text)
    if item_target_m:
        cand_name = item_target_m.group(1).strip()
        qty = int(item_target_m.group(2))
        hits = store.search(cand_name, limit=5)
        exact = [h for h in hits if h["ko"].strip().lower() == cand_name.lower() or h["en"].strip().lower() == cand_name.lower()]
        pick = exact[0] if len(exact) == 1 else (hits[0] if len(hits) == 1 else None)
        if pick is not None:
            raw_actions.append({"type": "set_item_target", "item_id": pick["id"], "target": qty})
    item_lock_m = re.search(r"([가-힣A-Za-z0-9\s\-]{2,22}?)\s*(?:개인\s*)?(?:보호|잠금)\s*(걸|켜|설정|해제|풀)", text)
    if item_lock_m:
        cand_name = item_lock_m.group(1).strip()
        lock_val = item_lock_m.group(2) not in ("해제", "풀")
        hits = store.search(cand_name, limit=5)
        exact = [h for h in hits if h["ko"].strip().lower() == cand_name.lower() or h["en"].strip().lower() == cand_name.lower()]
        pick = exact[0] if len(exact) == 1 else (hits[0] if len(hits) == 1 else None)
        if pick is not None:
            raw_actions.append({"type": "set_item_lock", "item_id": pick["id"], "locked": lock_val})

    actions, val_warnings, preview_lines = validate_and_normalize_actions(store, raw_actions)
    all_warnings = tuple(warnings + val_warnings)
    if not actions:
        return CommandPlan(
            ok=False,
            tier="local",
            summary="로컬 빠른 명령에서 실행 가능한 작업을 찾지 못했습니다.",
            warnings=all_warnings,
            actions=(),
            preview_lines=(),
            error="더 복잡한 요청은 [2. 무료 웹 AI 브릿지] 또는 [3. API/Ollama 연동] 탭을 이용해 보세요.",
        )

    return CommandPlan(
        ok=True,
        tier="local",
        summary=f"로컬 무료 분석 완료 · {len(actions)}개 변경 작업 미리보기",
        warnings=all_warnings,
        actions=tuple(actions),
        preview_lines=tuple(preview_lines),
    )


# ------------------------------------------------------------------
# Tier 1: 100% Free Zero-Token Web AI Prompt Bridge
# ------------------------------------------------------------------
def build_external_ai_prompt(store, user_request: str) -> dict[str, Any]:
    """Generate a compact copy-ready prompt for free web ChatGPT/Gemini/Claude -> strict JSON plan."""
    req = " ".join((user_request or "").split())
    if not req:
        raise ValueError("AI에게 전달할 요청 내용을 입력하세요.")

    prof = store.profiles.active()
    profiles = store.profiles.list_profiles()
    skills = _non_combat_skill_catalog(store)
    builds = GrowthGuide(store).list_builds(prof.profile_id)

    skill_lines = [
        f"- {sid}: {sk['name_ko']} [{sk['branch']} T{sk['tier']}, max={sk['max_rank']}]"
        for sid, sk in sorted(skills.items(), key=lambda kv: (kv[1]["branch"], kv[1]["tier"], kv[0]))
    ]
    prof_lines = [f"- id={p.profile_id}: {p.display_tag} (char={p.character_key})" for p in profiles]
    build_lines = [f"- {b['build_id']}: {b['name']}" for b in builds]

    prompt = (
        "당신은 'HUNGER Play Assistant' 로컬 컴패니언의 비전투 설정 도우미입니다.\n"
        "아래 사용자 요청을 분석해 **반드시 순수 JSON 객체 하나만** 출력하세요 (마크다운 설명 금지).\n"
        "안전 규칙: 근접 전투/총기술 및 실시간 전투 보조는 절대 포함하지 마세요.\n\n"
        f"[현재 활성 프로필] {prof.display_tag} (profile_id={prof.profile_id}, char={prof.character_key}, Lv.{prof.character_level}, 잔여 포인트 {prof.mastery_points})\n"
        "[등록된 프로필]\n" + "\n".join(prof_lines) + "\n\n"
        "[사용 가능한 캐릭터 키] gabriel(가브리엘), hugo(휴고), eva(에바), marie(마리), otto(오토), serine(세린)\n"
        "[사용 가능한 직업 키 (최대 2개)] scavenger(수집가), naturalist(박물학자), conservator(보존가), "
        "outfitter(복식 제작자), physician(의사), cook(요리사), artificer(장인), metallurgist(야금술사), gunsmith(총기 장인)\n"
        "[기존 빌드]\n" + "\n".join(build_lines) + "\n\n"
        "[허용된 비전투 숙련 스킬 ID 목록]\n" + "\n".join(skill_lines) + "\n\n"
        "[출력 JSON 스키마]\n"
        '{\n'
        '  "summary": "변경 요약 1줄",\n'
        '  "warnings": ["비전투 정책 안내 등 필요 시 작성"],\n'
        '  "actions": [\n'
        '    {"type": "create_profile", "profile_name": "휴고", "character_key": "hugo", "character_level": 1, "activate": true},\n'
        '    {"type": "switch_profile", "profile_id": 1},\n'
        '    {"type": "update_profile", "character_level": 20, "mastery_points": 5},\n'
        '    {"type": "set_professions", "professions": [{"name": "scavenger", "level": 50}, {"name": "metallurgist", "level": 30}]},\n'
        '    {"type": "set_active_build", "build_id": "preset_carry_storage"},\n'
        '    {"type": "create_custom_build", "name": "휴고 운반 커스텀", "color_hex": "#A855F7", "description": "설명", "steps": [{"skill_id": "mastery_phys_iron_spine", "target_rank": 5, "reason": "가방 +5칸"}]},\n'
        '    {"type": "update_overlay_settings", "high_price": 1500, "future_alpha_pct": 70, "hotkey_hud_auto_collapse_sec": 7}\n'
        '  ]\n'
        '}\n\n'
        f"[사용자 요청]\n{req}\n"
    )
    return {
        "ok": True,
        "prompt": prompt,
        "char_count": len(prompt),
        "hint": "이 프롬프트를 무료 ChatGPT·Gemini·Claude 웹에 붙여넣고, 돌아온 JSON 답변을 아래 칸에 붙여넣으세요 (토큰 비용 0원).",
    }


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    s = (raw_text or "").strip()
    if not s:
        raise ValueError("붙여넣은 JSON 응답이 비어 있습니다.")
    # Strip markdown fenced code blocks if present
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.DOTALL | re.IGNORECASE)
    if fence:
        s = fence.group(1).strip()
    else:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end != -1 and end > start:
            s = s[start : end + 1]
    try:
        parsed = json.loads(s)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 구문 해석 실패: {exc.msg} (줄 {exc.lineno})") from exc
    if not isinstance(parsed, dict):
        raise ValueError("최상위 JSON은 객체({...})여야 합니다.")
    return parsed


def parse_ai_json_response(store, raw_text: str, *, tier: str = "bridge") -> CommandPlan:
    """Validate pasted or BYOK LLM JSON response strictly against the action allow-list."""
    try:
        parsed = _extract_json_object(raw_text)
    except ValueError as exc:
        return CommandPlan(False, tier, "", (), (), (), error=str(exc))

    raw_actions = parsed.get("actions")
    if raw_actions is None:
        return CommandPlan(False, tier, "", (), (), (), error="JSON에 'actions' 배열이 없습니다.")

    try:
        actions, val_warnings, preview_lines = validate_and_normalize_actions(store, raw_actions)
    except ValueError as exc:
        return CommandPlan(False, tier, "", (), (), (), error=str(exc))

    user_warnings = [str(w) for w in (parsed.get("warnings") or []) if str(w).strip()]
    all_warnings = tuple(user_warnings + val_warnings)
    summary = str(parsed.get("summary") or f"AI 계획 검증 완료 ({len(actions)}개 작업)").strip()

    if not actions:
        return CommandPlan(
            False,
            tier,
            summary,
            all_warnings,
            (),
            (),
            error="실행 가능한 안전 작업이 없습니다. 경고 내역을 확인하세요.",
        )

    return CommandPlan(
        ok=True,
        tier=tier,
        summary=summary,
        warnings=all_warnings,
        actions=tuple(actions),
        preview_lines=tuple(preview_lines),
    )


# ------------------------------------------------------------------
# Tier 2: Optional BYOK (Gemini / OpenAI) & Local Ollama (0 extra deps)
# ------------------------------------------------------------------
def _default_http_post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout_sec: float,
) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(url, data=data, method="POST", headers={"Content-Type": "application/json", **headers})
    try:
        with urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:260]
        except Exception:
            pass
        raise RuntimeError(f"AI 서버 HTTP {exc.code} 오류: {err_body or exc.reason}") from exc
    except URLError as exc:
        raise RuntimeError(f"AI 서버에 연결할 수 없습니다: {exc.reason}") from exc


def call_byok_llm(
    store,
    user_request: str,
    *,
    timeout_sec: float = 25.0,
    http_post_fn: Callable[[str, dict[str, Any], dict[str, str], float], dict[str, Any]] | None = None,
) -> CommandPlan:
    """Call user-configured Gemini / OpenAI / Local Ollama endpoint and return a strictly validated CommandPlan."""
    cfg = get_ai_config(store)
    provider = cfg["provider"]
    model = cfg["model"]
    base_url = cfg["base_url"].rstrip("/")
    api_key = str(store.get(AI_API_KEY_SETTING, "") or "").strip()

    if provider != "ollama" and not api_key:
        return CommandPlan(
            False,
            "byok",
            "",
            (),
            (),
            (),
            error=f"{ALLOWED_AI_PROVIDERS[provider]['label']} API 키가 설정되지 않았습니다. 키를 저장하거나 무료 [로컬 명령 / 웹 AI 브릿지 / 로컬 Ollama]를 사용하세요.",
        )

    prompt_pack = build_external_ai_prompt(store, user_request)
    prompt = prompt_pack["prompt"]
    post_fn = http_post_fn or _default_http_post_json

    try:
        if provider == "gemini":
            url = f"{base_url}/models/{model}:generateContent"
            payload = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.2,
                    "responseMimeType": "application/json",
                },
            }
            resp = post_fn(url, payload, {"x-goog-api-key": api_key}, timeout_sec)
            cands = resp.get("candidates") or []
            parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
            raw_text = "".join(str(p.get("text") or "") for p in parts)
        elif provider == "ollama":
            url = f"{base_url}/api/chat"
            payload = {
                "model": model,
                "stream": False,
                "format": "json",
                "messages": [{"role": "user", "content": prompt}],
            }
            resp = post_fn(url, payload, {}, timeout_sec)
            raw_text = str((resp.get("message") or {}).get("content") or "")
        else:  # openai-compatible
            url = f"{base_url}/chat/completions"
            payload = {
                "model": model,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
            }
            resp = post_fn(url, payload, {"Authorization": f"Bearer {api_key}"}, timeout_sec)
            choices = resp.get("choices") or []
            raw_text = str(((choices[0].get("message") or {}).get("content") or "")) if choices else ""
    except Exception as exc:
        return CommandPlan(False, "byok", "", (), (), (), error=str(exc))

    return parse_ai_json_response(store, raw_text, tier="byok")


# ------------------------------------------------------------------
# Confirmed Plan Execution (Strictly Re-Validated!)
# ------------------------------------------------------------------
def apply_command_plan(service, raw_actions: list[dict[str, Any]]) -> dict[str, Any]:
    """Re-validate and execute user-confirmed actions through existing safe AssistantAPIService methods."""
    actions, warnings, _preview = validate_and_normalize_actions(service.store, raw_actions)
    if not actions:
        raise ValueError("적용할 유효한 작업이 없습니다.")

    applied: list[str] = []
    skills_by_id = _non_combat_skill_catalog(service.store)

    for act in actions:
        t = act["type"]
        if t == "create_profile":
            service.create_profile(
                {
                    "profile_name": act["profile_name"],
                    "character_key": act["character_key"],
                    "character_level": act["character_level"],
                    "activate": act.get("activate", True),
                }
            )
        elif t == "switch_profile":
            service.switch_profile(act["profile_id"])
        elif t == "update_profile":
            prof = service.store.profiles.active()
            kwargs = {k: act[k] for k in ("character_key", "character_level", "mastery_points") if k in act}
            if kwargs:
                service.store.profiles.update(prof.profile_id, **kwargs)
                service.store.invalidate_caches()
        elif t == "set_professions":
            service.save_profession_entry({"professions": act["professions"]})
        elif t == "set_active_build":
            service.set_active_build(act["build_id"])
        elif t == "create_custom_build":
            steps_tuples = [(s["skill_id"], int(s["target_rank"]), str(s["reason"])) for s in act["steps"]]
            service.growth.create_build(
                act["name"],
                act["color_hex"],
                steps_tuples,
                role_kind="custom",
                description=act["description"],
                activate=True,
            )
            service.store.invalidate_caches()
        elif t == "set_item_target":
            service.update_item_pref(act["item_id"], target=act["target"])
        elif t == "set_item_lock":
            service.update_item_pref(act["item_id"], locked=act["locked"])
        elif t == "update_overlay_settings":
            patch = {k: v for k, v in act.items() if k != "type"}
            service.update_overlay_settings(patch)

        applied.append(_describe_action(service.store, act, skills_by_id))

    return {
        "ok": True,
        "applied_count": len(applied),
        "applied": applied,
        "warnings": warnings,
        "message": f"AI 명령 {len(applied)}건을 안전하게 적용했습니다.",
    }
