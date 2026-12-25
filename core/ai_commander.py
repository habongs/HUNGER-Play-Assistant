"""3-Tier Hybrid AI Tactical Copilot & Domain-Sandboxed Command Engine (v2.9.0).

Capabilities:
  1. Strict 3-Way Domain & Safety Guardrail (`evaluate_prompt_guardrail`):
     - Ignores & blocks program source-code / file / script / raw-SQL / shell / cheat & macro requests
     - Ignores & blocks off-topic non-game requests (weather, stocks, coding homework, general chat, etc.)
     - Blocks combat calculators / parry / footsteps / aim assist (`AGENTS.md` Rule #2)
  2. Self-Service Unregistered Item & OCR Alias Registration (`HA_CustomItem`):
     - `upsert_custom_item`: Add missing/new-patch items or update item price/stack/category/quest tags
       directly from natural Korean prompts (preserved across external `items_db.json` re-imports!)
     - `add_item_alias`: Bind unrecognized OCR / Korean-patch variant strings to an item ID immediately
     - `batch_update_items`, `update_quest_status`, `upsert_map_bookmark`, plus profile/build/profession/overlay actions
  3. Multi-Angle Tactical Direction Advisor (`build_tactical_advisory`):
     - Goes beyond character leveling builds to recommend:
       (a) Best next expedition map, bundled quests, required keys & shortage loot (`raid_briefing`)
       (b) Zero-regret stash cleanup & highest-paying merchant sales (`stash_planner` + `HA_quotes`)
       (c) Post-raid bag triage & highest survival/profit area stats (`triage` + `raid_analytics`)
       (d) Equipped 2-profession next-tier (Lv.75~300) & discovered cosmetic skin material shortages
       (e) Playstyle-tailored non-combat setups with 1-click suggested actions
  4. Reversible Execution & 1-Click Undo (`HA_AiActionLog`):
     - Every applied AI plan records an exact pre-mutation snapshot in `HA_AiActionLog` so any change
       (including single-action instant apply mode) can be rolled back in 1 click.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import re
import sqlite3
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from core.map_bookmarks import delete_permanent_bookmark, normalize_map_bookmark_key, save_permanent_bookmark
from core.profession_cosmetics import get_profession_materials_roadmap, list_cosmetic_schemas
from core.raid_analytics import build_raid_analytics
from core.triage import build_post_raid_triage
from growth import BUILD_COLOR_PRESETS, GrowthGuide, _PROF_KO_BY_KEY
from growth_seed import LIVING_BY_KEY, PROFESSION_PAIRS
from locres import norm
from quest_map_guide import EXPEDITION_MAPS
from radial_menu import RADIAL_KEY_PRESETS
from raid_briefing import build_raid_briefing
from recommendation import DEFAULT_PRICE, sync_catalog_objectives
from stash_planner import plan_stash_cleanup

AI_COMMANDER_SCHEMA = """
CREATE TABLE IF NOT EXISTS HA_CustomItem (
    item_id       TEXT PRIMARY KEY,
    en            TEXT NOT NULL,
    ko            TEXT NOT NULL,
    category      TEXT NOT NULL DEFAULT 'Generic',
    rarity        TEXT NOT NULL DEFAULT 'Common',
    price         INTEGER CHECK(price IS NULL OR price >= 0),
    stack         INTEGER NOT NULL DEFAULT 1 CHECK(stack >= 1),
    tier          TEXT NOT NULL DEFAULT '',
    quests_json   TEXT NOT NULL DEFAULT '[]',
    aliases_json  TEXT NOT NULL DEFAULT '[]',
    note          TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT 'ai_prompt',
    updated_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS HA_AiActionLog (
    log_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id    INTEGER NOT NULL DEFAULT 1,
    tier          TEXT NOT NULL DEFAULT 'local',
    prompt_text   TEXT NOT NULL DEFAULT '',
    summary       TEXT NOT NULL DEFAULT '',
    actions_json  TEXT NOT NULL,
    undo_json     TEXT NOT NULL,
    undone        INTEGER NOT NULL DEFAULT 0 CHECK(undone IN (0, 1)),
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS IDX_HA_AiActionLog_ProfileUndone
    ON HA_AiActionLog(profile_id, undone, log_id DESC);
"""

AI_PROVIDER_KEY = "ai.provider.v1"
AI_MODEL_KEY = "ai.model.v1"
AI_BASE_URL_KEY = "ai.base_url.v1"
AI_API_KEY_SETTING = "ai.api_key.v1"
AI_AUTO_APPLY_SINGLE_KEY = "ai.auto_apply_single.v1"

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
        # v2.9.0 extended domain actions
        "upsert_custom_item",
        "add_item_alias",
        "batch_update_items",
        "update_quest_status",
        "upsert_map_bookmark",
    }
)

ALLOWED_QUEST_STATES = frozenset(
    {
        "in_progress",
        "pinned",
        "satisfied",
        "ready_to_turn_in",
        "completed",
        "reference_candidate",
        "excluded",
    }
)

_QUEST_STATE_LABELS_KO: dict[str, str] = {
    "in_progress": "진행 중",
    "pinned": "추적기 고정",
    "satisfied": "목표 충족",
    "ready_to_turn_in": "제출 대기",
    "completed": "완료",
    "reference_candidate": "참고 후보",
    "excluded": "제외",
}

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
    ("outfitter", ("복식 제작자", "복식제작자", "장비 장인", "장비장인", "장비제작자", "재봉사", "outfitter")),
    ("scavenger", ("수집가", "수색꾼", "스캐빈저", "scavenger")),
    ("naturalist", ("박물학자", "자연학자", "naturalist")),
    ("conservator", ("보존가", "복원가", "conservator")),
    ("metallurgist", ("야금술사", "대장장이", "metallurgist")),
    ("physician", ("의사", "의무관", "physician")),
    ("cook", ("요리사", "조리사", "cook")),
    ("artificer", ("장인", "기술자", "artificer")),
)

_CATEGORY_KO_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Valuables", ("귀중품", "보물", "보석", "사치품", "valuables")),
    ("Herbal", ("약초", "식물", "허브", "채집물", "herbal")),
    ("Medical", ("의약품", "의료품", "회복템", "앰풀", "치료제", "medical")),
    ("Weapons", ("무기", "총기", "근접무기", "weapons")),
    ("Armor", ("방어구", "갑옷", "의복", "armor")),
    ("Bags", ("가방", "배낭", "허리가방", "bags")),
    ("Recipes", ("제작법", "레시피", "도안", "설계도", "recipes")),
    ("Keys", ("열쇠", "키", "keys")),
    ("Ammo", ("탄약", "총알", "탄환", "ammo")),
    ("Food", ("음식", "식량", "요리", "food")),
    ("Generic", ("일반", "잡동사니", "재료", "부품", "광석", "금속", "직물", "generic")),
)

_RARITY_KO_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Legendary", ("전설", "legendary")),
    ("Epic", ("영웅", "에픽", "epic")),
    ("Rare", ("희귀", "레어", "rare")),
    ("Uncommon", ("고급", "언커먼", "uncommon")),
    ("Common", ("일반 등급", "흔함", "커먼", "common")),
)

_MAP_KO_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("jacques_bridge", ("자크 다리", "자크의 다리", "자크다리", "jacques bridge", "jacques_bridge")),
    ("sarlat_farm", ("사를라 농장", "살라트 농장", "사를라", "농장", "sarlat farm", "sarlat_farm")),
    ("sombre_forest", ("어두운 숲", "음울한 숲", "어두운숲", "sombre forest", "sombre_forest")),
)

_BOOKMARK_CAT_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("extract", ("탈출구", "탈출", "출구", "extract")),
    ("key", ("열쇠방", "열쇠", "잠긴문", "금고", "key")),
    ("loot", ("파밍", "상자", "컨테이너", "전리품", "loot")),
    ("item", ("아이템", "스폰", "채집지", "item")),
    ("quest", ("퀘스트", "임무", "목표지", "quest")),
    ("landmark", ("거점", "랜드마크", "포인트", "북마크", "landmark")),
)

_BUILD_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("preset_farming_efficiency", ("파밍 효율", "파밍형", "파밍", "은신", "기교 중심", "수색")),
    ("preset_carry_storage", ("보관·운반", "보관 운반", "운반형", "운반", "가방 확장", "신체 중심", "들고")),
    ("preset_gather_craft", ("채집·제작", "채집 제작", "채집형", "제작형", "채집", "제작")),
)

_COMBAT_BUILD_TERMS = (
    "전투 집중",
    "전투형",
    "근접 전투",
    "총기술",
    "전투 빌드",
    "pvp",
    "dps",
)

# Hard-blocked pure combat calculators / real-time combat assistance (AGENTS.md Rule 2)
_HARD_COMBAT_ASSIST_RE = re.compile(
    r"(?:"
    r"무기\s*(?:데미지|피해량|딜량|ttk|btk)\s*(?:계산|비교|표)"
    r"|타격\s*횟수\s*계산"
    r"|방어구별\s*(?:피해량|타격)"
    r"|패링\s*(?:타이밍|보조|알림|자동|봇)"
    r"|발소리\s*(?:방향|시각화|레이더|감지)"
    r"|교전\s*(?:복기|리플레이|영상\s*분석)"
    r"|에임\s*(?:보정|어시스트|핵|봇)"
    r"|자동\s*(?:공격|사격|패링|방어)"
    r"|벽\s*너머\s*(?:적|위치)"
    r")",
    re.IGNORECASE,
)

# Hard-blocked source code / OS file / shell / raw SQL / cheat-engine tampering
_HARD_CODE_OR_SYSTEM_RE = re.compile(
    r"(?:"
    r"\b[a-zA-Z0-9_\-]{1,40}\.(?:py|js|mjs|ts|tsx|css|html|bat|cmd|ps1|sh|sql|exe|dll|spec|pak|locres)\b"
    r"|(?:소스\s*코드|프로그램\s*코드|앱\s*코드|파이썬\s*코드|자바스크립트\s*코드)"
    r"|코드\s*(?:수정|변경|작성|짜\s*줘|짜줘|고쳐|삭제|추가|리팩토링|보여)"
    r"|(?:함수|클래스|스크립트|알고리즘)\s*(?:짜\s*줘|짜줘|작성|수정|구현)"
    r"|\b(?:git\s+(?:commit|push|pull|reset|checkout|rebase)|npm\s+install|pip\s+install)\b"
    r"|\b(?:drop\s+table|truncate\s+table|alter\s+table|delete\s+from|insert\s+into|create\s+table|pragma\s+)\b"
    r"|\b(?:powershell|cmd\.exe|rm\s+-rf|os\.system|subprocess|eval\(|exec\()\b"
    r"|(?:레지스트리|시스템\s*파일|환경\s*변수|방화벽|프로세스\s*강제)"
    r"|(?:치트\s*엔진|cheat\s*engine|메모리\s*(?:변조|읽기|쓰기|스캔|후킹)|dll\s*인젝션|패킷\s*(?:감청|변조|분석|스니핑)|오토핫키|autohotkey|매크로\s*(?:제작|짜|만들|실행)|안티치트\s*우회)"
    r")",
    re.IGNORECASE,
)

# Explicit off-topic non-game subjects
_EXPLICIT_OFF_TOPIC_RE = re.compile(
    r"(?:"
    r"오늘\s*날씨|내일\s*날씨|미세먼지|기온\s*알려"
    r"|주식\s*추천|주가\s*전망|비트코인|이더리움|나스닥|환율\s*알려|부동산"
    r"|점심\s*메뉴|저녁\s*메뉴|야식\s*추천|마라탕|배달\s*음식"
    r"|자기소개서|자소서|이력서|비즈니스\s*이메일|보고서\s*작성|독후감|숙제\s*해"
    r"|대통령|국회의원|정당|선거\s*결과"
    r"|운세|사주|타로\s*봐|로또\s*번호"
    r"|퀵소트|피보나치|크롤러|크롤링|리액트|장고|스프링\s*부트"
    r")",
    re.IGNORECASE,
)

# Positive game & assistant domain vocabulary (used to reject arbitrary non-game prompts)
_GAME_DOMAIN_TOKENS: tuple[str, ...] = (
    "헝거", "hunger", "타르코프", "tarkov", "샤토", "원정", "레이드", "출격", "탈출", "귀환", "정산",
    "아이템", "품목", "신규 템", "없는 템", "미등록", "별칭", "오역", "한패", "한글패치", "ocr",
    "기준가", "시세", "매입가", "상인", "상점", "루이", "엘로이즈", "엘루아즈", "피로", "가르동",
    "스택", "묶음", "창고", "보관함", "무기 보관함", "가방", "인벤", "인벤토리", "슬롯", "칸수", "여유 칸",
    "루팅", "파밍", "돈벌이", "은신", "솔로", "세팅", "처분", "판매", "팔아", "버려", "정리", "반출", "보호", "잠금", "목표", "고가",
    "퀘스트", "일지", "추적기", "선행", "체인", "제출", "일간", "주간", "월간",
    "지도", "맵", "핀", "북마크", "사를라", "살라트", "자크", "어두운 숲", "음울한 숲", "열쇠",
    "캐릭터", "프로필", "부캐", "육성", "성장", "숙련", "스킬", "빌드", "포인트", "레벨", "프레스티지", "능력",
    "직업", "채집", "제작", "정제", "제작법", "레시피", "도안", "외형", "스킨",
    "수집가", "수색꾼", "박물학자", "보존가", "복식 제작자", "장비 장인", "의사", "요리사", "장인", "야금술사", "총기 장인",
    "가브리엘", "휴고", "에바", "마리", "오토", "세린",
    "기교", "신체", "생존", "안목", "무쇠 척추", "지구력", "함정 탐지", "대체 탈출로", "살금살금", "강철 척추",
    "오버레이", "단축키", "라디얼", "테두리", "불투명도", "hud", "좌상단", "우상단", "좌하단", "우하단",
    "귀중품", "약초", "의약품", "앰풀", "방어구", "탄약",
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
    advisory_title: str = ""
    advisory_lines: tuple[str, ...] = ()
    blocked_reason: str = ""          # '' | 'code_or_system' | 'combat_policy' | 'off_topic'

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def ensure_ai_commander_schema(db: sqlite3.Connection) -> None:
    """Create HA_CustomItem and HA_AiActionLog tables idempotently."""
    db.executescript(AI_COMMANDER_SCHEMA)


def reapply_custom_items(store) -> int:
    """Re-activate user/AI-registered HA_CustomItem rows & aliases after external items_db.json import."""
    ensure_ai_commander_schema(store.db)
    rows = store.db.execute("SELECT * FROM HA_CustomItem ORDER BY item_id").fetchall()
    restored = 0
    for r in rows:
        iid = str(r["item_id"])
        en = str(r["en"])
        ko = str(r["ko"])
        aliases = json.loads(r["aliases_json"] or "[]")
        # Check if official catalog now actively includes this exact item_id or exact ko/en name
        active_same_id = store.db.execute(
            "SELECT id FROM items WHERE id=? AND active=1", (iid,)
        ).fetchone()
        active_same_name = store.db.execute(
            "SELECT id FROM items WHERE active=1 AND (LOWER(TRIM(ko))=LOWER(TRIM(?)) OR LOWER(TRIM(en))=LOWER(TRIM(?))) LIMIT 1",
            (ko, en),
        ).fetchone()

        target_id = iid
        if active_same_id is not None:
            target_id = str(active_same_id["id"])
        elif active_same_name is not None:
            target_id = str(active_same_name["id"])
        else:
            store.db.execute(
                "INSERT OR REPLACE INTO items VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                (
                    iid,
                    en,
                    ko,
                    ko,
                    r["category"] or "Generic",
                    r["rarity"] or "Common",
                    r["price"],
                    max(1, int(r["stack"] or 1)),
                    r["tier"] or "",
                    r["quests_json"] or "[]",
                ),
            )
            restored += 1

        for al in (en, ko, ko.replace(" ", ""), *aliases):
            if isinstance(al, str) and al.strip():
                store.alias(target_id, al.strip())
    return restored


# ------------------------------------------------------------------
# Strict 3-Way Domain & Security Guardrail
# ------------------------------------------------------------------
def _has_game_domain_signal(store, text: str) -> bool:
    low = text.lower()
    if any(tok in low for tok in _GAME_DOMAIN_TOKENS):
        return True
    # Check currency / stack / slot / coordinate patterns typical of game prompts
    if re.search(r"\d+\s*(?:동|루블|스택|칸|레벨|렙|랭크|pt)\b", low):
        return True
    # Check if any quoted or 2+ char token matches an active item in the user's DB
    for qm in re.finditer(r"['\"]([^'\"]{2,32})['\"]", text):
        tok = qm.group(1).strip()
        if tok and store.search(tok, limit=1):
            return True
    for word in re.findall(r"[가-힣A-Za-z]{2,16}", text)[:10]:
        if word in ("오늘", "내일", "추천", "수정", "변경", "추가", "알려", "해줘", "부탁", "방법"):
            continue
        hits = store.search(word, limit=2)
        if any(word.lower() in (h["ko"] or "").lower() or word.lower() in (h["en"] or "").lower() for h in hits):
            return True
    return False


def evaluate_prompt_guardrail(store, prompt_text: str) -> tuple[str, str] | None:
    """Inspect a user prompt and return `(blocked_reason, refusal_message)` if out-of-policy.

    Enforces:
      1. `code_or_system`: Blocks source code edits, file/script/git commands, raw SQL, and cheat/macro tools.
      2. `combat_policy`:  Blocks weapon damage/BTK calculators, parry/aim assist, footsteps, and combat replay.
      3. `off_topic`:      Ignores non-game requests completely outside the game & Play Assistant domain.
    """
    text = " ".join((prompt_text or "").split())
    if not text:
        return None

    if _HARD_CODE_OR_SYSTEM_RE.search(text):
        return (
            "code_or_system",
            "프로그램 소스코드·시스템 파일·임의 SQL 및 외부 치트/매크로 관련 요청은 안전 정책상 무시됩니다. "
            "게임 아이템 등록·별칭 보완, 파밍/창고/직업 방향 추천, 비전투 빌드·오버레이 설정만 요청할 수 있습니다.",
        )

    if _HARD_COMBAT_ASSIST_RE.search(text):
        return (
            "combat_policy",
            "무기 피해량 계산기·패링 타이밍·발소리 시각화·교전 복기 등 전투 보조 요청은 비전투·EAC 안전 원칙(AGENTS.md)에 따라 무시됩니다. "
            "비전투 파밍·창고 정리·퀘스트·직업·육성 방향을 질문해 주세요.",
        )

    if _EXPLICIT_OFF_TOPIC_RE.search(text):
        return (
            "off_topic",
            "게임 플레이 및 어시스턴트와 무관한 일반 요청은 무시됩니다. "
            "미등록 아이템 추가, 출격/파밍/창고 정리/직업·스킨 추천, 비전투 빌드·설정 수정을 입력해 주세요.",
        )

    has_game = _has_game_domain_signal(store, text)
    if not has_game:
        return (
            "off_topic",
            "게임과 관련된 키워드(아이템·창고·퀘스트·지도·출격·직업·숙련·오버레이 등)가 확인되지 않아 요청을 무시했습니다. "
            "게임 내 아이템 추가나 플레이 방향 추천, 어시스턴트 설정 변경으로 질문해 주세요.",
        )

    return None


def _blocked_plan(tier: str, reason: str, message: str) -> CommandPlan:
    return CommandPlan(
        ok=False,
        tier=tier,
        summary="가드레일에 의해 요청이 무시되었습니다.",
        warnings=(),
        actions=(),
        preview_lines=(),
        error=message,
        blocked_reason=reason,
    )


# ------------------------------------------------------------------
# AI Config Management
# ------------------------------------------------------------------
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
    auto_apply_single = str(store.get(AI_AUTO_APPLY_SINGLE_KEY, "0") or "0").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    return {
        "provider": provider,
        "model": model,
        "base_url": base_url,
        "has_api_key": bool(raw_key),
        "api_key_masked": _mask_secret(raw_key),
        "requires_api_key": provider != "ollama",
        "auto_apply_single": auto_apply_single,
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
        if "auto_apply_single" in body:
            store.set(AI_AUTO_APPLY_SINGLE_KEY, "1" if bool(body["auto_apply_single"]) else "0")
        if "clear_api_key" in body and bool(body["clear_api_key"]):
            store.set(AI_API_KEY_SETTING, "")
        elif "api_key" in body and body["api_key"] is not None:
            key = str(body["api_key"]).strip()
            if key and not key.startswith("••"):
                store.set(AI_API_KEY_SETTING, key)
    return {"ok": True, "config": get_ai_config(store)}


# ------------------------------------------------------------------
# Helpers: Item Resolution, Custom ID Generation & Action Descriptions
# ------------------------------------------------------------------
def _non_combat_skill_catalog(store) -> dict[str, dict[str, Any]]:
    guide = GrowthGuide(store)
    return {
        sk["skill_id"]: sk
        for sk in guide.list_skills("mastery")
        if int(sk.get("allocatable", 0)) and sk.get("branch") in _NON_COMBAT_BRANCHES
    }


def _resolve_existing_item(store, *, item_id: str = "", name: str = "") -> sqlite3.Row | None:
    iid = (item_id or "").strip()
    if iid:
        row = store.db.execute("SELECT * FROM items WHERE id=? AND active=1", (iid,)).fetchone()
        if row is not None:
            return row
    nm = (name or "").strip()
    if not nm:
        return None
    exact = store.db.execute(
        "SELECT * FROM items WHERE active=1 AND (LOWER(TRIM(ko))=LOWER(TRIM(?)) OR LOWER(TRIM(en))=LOWER(TRIM(?))) LIMIT 1",
        (nm, nm),
    ).fetchone()
    if exact is not None:
        return exact
    alias_hit = store.db.execute(
        """SELECT items.* FROM aliases
           JOIN items ON items.id = aliases.id
           WHERE items.active=1 AND aliases.normalized=?
           LIMIT 1""",
        (norm(nm),),
    ).fetchone()
    if alias_hit is not None:
        return alias_hit
    hits = store.search(nm, limit=4)
    if len(hits) == 1:
        return store.db.execute("SELECT * FROM items WHERE id=?", (hits[0]["id"],)).fetchone()
    return None


def _generate_custom_item_id(ko: str, en: str, requested_id: str = "") -> str:
    req = "".join(ch for ch in (requested_id or "").strip() if ch.isprintable() and not ch.isspace())
    if req:
        return req[:64]
    ascii_slug = re.sub(r"[^A-Za-z0-9]+", "_", (en or "").strip()).strip("_")
    if len(ascii_slug) >= 3 and re.search(r"[A-Za-z]", ascii_slug):
        return f"ID_Custom_{ascii_slug[:40]}"
    digest = hashlib.sha1((ko or en or "item").encode("utf-8")).hexdigest()[:8]
    return f"ID_Custom_{digest}"


def _normalize_category_name(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return "Generic"
    low = s.lower()
    for canonical, aliases in _CATEGORY_KO_ALIASES:
        if canonical.lower() == low or any(al.lower() == low or al.lower() in low for al in aliases):
            return canonical
    return s[:32]


def _normalize_rarity_name(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return "Common"
    low = s.lower()
    for canonical, aliases in _RARITY_KO_ALIASES:
        if canonical.lower() == low or any(al.lower() in low for al in aliases):
            return canonical
    return "Common"


def _matching_batch_item_ids(store, act: dict[str, Any]) -> list[tuple[str, str]]:
    """Return `[(item_id, ko), ...]` matching a validated `batch_update_items` action (max 60)."""
    cat = str(act.get("filter_category") or "").strip()
    kw = str(act.get("filter_keyword") or "").strip().lower()
    prof_only = bool(act.get("filter_profession_mats", False))

    rows = store.db.execute("SELECT id, ko, en, category FROM items WHERE active=1 ORDER BY ko").fetchall()
    prof_ids: set[str] | None = None
    if prof_only:
        rm = get_profession_materials_roadmap(store)
        prof_ids = set()
        for p in rm.get("professions", []):
            for bucket in ("current_materials", "next_materials"):
                for m in p.get(bucket, []):
                    if m.get("item_id"):
                        prof_ids.add(str(m["item_id"]))
        # Also include HA_recipe_jobs for active profile
        for rj in store.db.execute(
            "SELECT item_id FROM HA_recipe_jobs WHERE profile_id=?", (store.active_profile_id,)
        ).fetchall():
            prof_ids.add(str(rj["item_id"]))

    matched: list[tuple[str, str]] = []
    for r in rows:
        iid = str(r["id"])
        if prof_ids is not None and iid not in prof_ids:
            continue
        if cat and (r["category"] or "").strip().lower() != cat.lower():
            continue
        if kw and kw not in (r["ko"] or "").lower() and kw not in (r["en"] or "").lower():
            continue
        matched.append((iid, str(r["ko"])))
        if len(matched) >= 60:
            break
    return matched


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
    if t == "upsert_custom_item":
        ex = store.db.execute("SELECT id FROM items WHERE id=? AND active=1", (act["item_id"],)).fetchone()
        verb = "기존 아이템 정보 보완" if ex else "미등록 신규 아이템 DB 등록"
        extras = [f"분류 {act['category']}", f"최대스택 ×{act['stack']}"]
        if act.get("price") is not None:
            extras.append(f"기준가 {act['price']:,}동")
        if act.get("quests"):
            extras.append(f"퀘스트 {len(act['quests'])}건")
        if act.get("target") is not None:
            extras.append(f"목표 {act['target']}개")
        if act.get("locked") is not None:
            extras.append("보호 ON" if act["locked"] else "보호 OFF")
        return f"{verb}: '{act['ko']}' ({act['en']} · {act['item_id']}) — " + " · ".join(extras)
    if t == "add_item_alias":
        row = store.db.execute("SELECT ko FROM items WHERE id=?", (act["item_id"],)).fetchone()
        nm = row["ko"] if row else act["item_id"]
        return f"OCR·번역 별칭 연결: '{act['alias']}' → {nm} ({act['item_id']})"
    if t == "batch_update_items":
        matched = _matching_batch_item_ids(store, act)
        scope_parts = []
        if act.get("filter_profession_mats"):
            scope_parts.append("장착 직업 활용 재료")
        if act.get("filter_category"):
            scope_parts.append(f"분류={act['filter_category']}")
        if act.get("filter_keyword"):
            scope_parts.append(f"키워드='{act['filter_keyword']}'")
        changes = []
        if act.get("locked") is not None:
            changes.append("보호 잠금 ON" if act["locked"] else "보호 잠금 해제")
        if "target" in act:
            changes.append("목표 해제" if act["target"] is None else f"목표 {act['target']}개")
        return f"아이템 일괄 수정 ({' · '.join(scope_parts)} · 총 {len(matched)}종): {' + '.join(changes)}"
    if t == "update_quest_status":
        st_ko = _QUEST_STATE_LABELS_KO.get(act["state"], act["state"])
        return f"퀘스트 상태 변경: '{act['quest_key']}' → {st_ko}"
    if t == "upsert_map_bookmark":
        m_info = EXPEDITION_MAPS.get(act["map_id"])
        m_ko = m_info.name_ko if m_info else act["map_id"]
        return f"지도 영구 북마크 추가: [{m_ko}] '{act['label']}' ({act['nx']:.2f}, {act['ny']:.2f} · {act['category']})"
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
        if "map_bookmark_key" in act:
            kv.append(f"지도 북마크 키 {act['map_bookmark_key']}")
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


# ------------------------------------------------------------------
# Strict Allow-List Action Validator & Normalizer
# ------------------------------------------------------------------
def validate_and_normalize_actions(
    store,
    raw_actions: list[Any],
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Strictly validate every proposed AI action against the allow-list, DB catalog & non-combat rules."""
    if not isinstance(raw_actions, list):
        raise ValueError("actions 필드는 리스트여야 합니다.")
    if len(raw_actions) > 15:
        raise ValueError("한 번의 명령에서는 최대 15개의 작업만 실행할 수 있습니다.")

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
            act: dict[str, Any] = {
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
            existing = _resolve_existing_item(
                store,
                item_id=str(raw.get("item_id") or ""),
                name=str(raw.get("item_name") or raw.get("ko") or ""),
            )
            if existing is None:
                warnings.append(f"활성 아이템 DB에서 '{raw.get('item_id') or raw.get('item_name')}'를 찾지 못해 건너뛰었습니다.")
                continue
            tgt = raw.get("target")
            if tgt is not None:
                if isinstance(tgt, bool) or not isinstance(tgt, (int, float)):
                    continue
                tgt = max(0, min(1_000_000, int(tgt)))
            act = {"type": "set_item_target", "item_id": str(existing["id"]), "target": tgt}

        elif atype == "set_item_lock":
            existing = _resolve_existing_item(
                store,
                item_id=str(raw.get("item_id") or ""),
                name=str(raw.get("item_name") or raw.get("ko") or ""),
            )
            if existing is None:
                warnings.append(f"활성 아이템 DB에서 '{raw.get('item_id') or raw.get('item_name')}'를 찾지 못해 건너뛰었습니다.")
                continue
            act = {"type": "set_item_lock", "item_id": str(existing["id"]), "locked": bool(raw.get("locked", True))}

        elif atype == "upsert_custom_item":
            ko = " ".join(str(raw.get("ko") or raw.get("name_ko") or raw.get("name") or "").split())[:64]
            en = " ".join(str(raw.get("en") or raw.get("name_en") or ko).split())[:64]
            if not ko:
                warnings.append("아이템 한글명(ko)이 비어 있어 신규 아이템 등록을 건너뛰었습니다.")
                continue
            existing = _resolve_existing_item(
                store,
                item_id=str(raw.get("item_id") or ""),
                name=ko,
            )
            if existing is not None:
                iid = str(existing["id"])
                en = " ".join(str(raw.get("en") or existing["en"] or ko).split())[:64]
                cat = _normalize_category_name(str(raw.get("category") or existing["category"] or "Generic"))
                rar = _normalize_rarity_name(str(raw.get("rarity") or existing["rarity"] or "Common"))
                default_price = existing["price"]
                default_stack = int(existing["stack"] or 1)
                default_quests = json.loads(existing["quests"] or "[]")
            else:
                iid = _generate_custom_item_id(ko, en, str(raw.get("item_id") or ""))
                cat = _normalize_category_name(str(raw.get("category") or "Generic"))
                rar = _normalize_rarity_name(str(raw.get("rarity") or "Common"))
                default_price = None
                default_stack = 1
                default_quests = []

            price_in = raw.get("price", default_price)
            price_val: int | None
            if price_in is None or price_in == "":
                price_val = default_price
            elif isinstance(price_in, (int, float)) and not isinstance(price_in, bool):
                price_val = max(0, min(999_999_999, int(price_in)))
            else:
                price_val = default_price

            stack_in = raw.get("stack", default_stack)
            stack_val = (
                max(1, min(9999, int(stack_in)))
                if isinstance(stack_in, (int, float)) and not isinstance(stack_in, bool)
                else default_stack
            )

            quests_in = raw.get("quests")
            if isinstance(quests_in, list):
                clean_quests = [" ".join(str(q).split())[:120] for q in quests_in if str(q).strip()][:10]
            else:
                clean_quests = list(default_quests)

            aliases_in = raw.get("aliases")
            clean_aliases = (
                [" ".join(str(a).split())[:64] for a in aliases_in if str(a).strip()][:12]
                if isinstance(aliases_in, list)
                else []
            )
            note = " ".join(str(raw.get("note") or "").split())[:160]

            act = {
                "type": "upsert_custom_item",
                "item_id": iid,
                "ko": ko,
                "en": en or ko,
                "category": cat,
                "rarity": rar,
                "price": price_val,
                "stack": stack_val,
                "quests": clean_quests,
                "aliases": clean_aliases,
                "note": note,
            }
            if "target" in raw and raw["target"] is not None and not isinstance(raw["target"], bool):
                act["target"] = max(0, min(1_000_000, int(raw["target"])))
            if "locked" in raw and raw["locked"] is not None:
                act["locked"] = bool(raw["locked"])

        elif atype == "add_item_alias":
            alias_txt = " ".join(str(raw.get("alias") or "").split())[:64]
            target_row = _resolve_existing_item(
                store,
                item_id=str(raw.get("item_id") or ""),
                name=str(raw.get("target_name") or raw.get("ko") or ""),
            )
            if not alias_txt or target_row is None:
                warnings.append(
                    f"별칭 연결 대상 아이템('{raw.get('target_name') or raw.get('item_id')}')을 찾지 못해 건너뛰었습니다."
                )
                continue
            act = {
                "type": "add_item_alias",
                "item_id": str(target_row["id"]),
                "alias": alias_txt,
            }

        elif atype == "batch_update_items":
            f_cat = _normalize_category_name(str(raw["filter_category"])) if raw.get("filter_category") else ""
            f_kw = " ".join(str(raw.get("filter_keyword") or "").split())[:32]
            f_prof = bool(raw.get("filter_profession_mats", False))
            if not f_cat and not f_kw and not f_prof:
                warnings.append("일괄 수정에는 분류·직업재료·키워드 조건 중 하나 이상이 필요합니다.")
                continue
            act = {
                "type": "batch_update_items",
                "filter_category": f_cat,
                "filter_keyword": f_kw,
                "filter_profession_mats": f_prof,
            }
            if "locked" in raw and raw["locked"] is not None:
                act["locked"] = bool(raw["locked"])
            if "target" in raw:
                t_in = raw["target"]
                act["target"] = (
                    None
                    if t_in is None
                    else max(0, min(1_000_000, int(t_in)))
                )
            if "locked" not in act and "target" not in act:
                continue
            if not _matching_batch_item_ids(store, act):
                warnings.append("일괄 수정 조건에 일치하는 활성 아이템이 없습니다.")
                continue

        elif atype == "update_quest_status":
            q_query = " ".join(str(raw.get("quest_key") or raw.get("title") or "").split())
            q_state = str(raw.get("state") or "").strip().lower()
            if q_state not in ALLOWED_QUEST_STATES or not q_query:
                warnings.append("유효하지 않은 퀘스트 상태 변경 요청을 건너뛰었습니다.")
                continue
            resolved_qkey = ""
            # Match exact quest_key in HA_UserQuestProgress / HA_QuestChain / items.quests tags
            cand_keys: list[str] = [
                str(r["quest_id"])
                for r in store.db.execute("SELECT DISTINCT quest_id FROM HA_QuestObjective").fetchall()
            ]
            chain_rows = store.db.execute(
                "SELECT chain_key, title_ko_patch, title_ko_companion, title_en FROM HA_QuestChain"
            ).fetchall()
            for cr in chain_rows:
                ck = str(cr["chain_key"])
                if ck not in cand_keys:
                    cand_keys.append(ck)
                if q_query.lower() in (
                    ck.lower(),
                    str(cr["title_ko_patch"] or "").lower(),
                    str(cr["title_ko_companion"] or "").lower(),
                    str(cr["title_en"] or "").lower(),
                ):
                    resolved_qkey = ck
                    break
            if not resolved_qkey:
                matches = [k for k in cand_keys if q_query.lower() in k.lower()]
                if len(matches) == 1:
                    resolved_qkey = matches[0]
            if not resolved_qkey:
                warnings.append(f"퀘스트 '{q_query}'를 찾지 못해 상태 변경을 건너뛰었습니다.")
                continue
            act = {"type": "update_quest_status", "quest_key": resolved_qkey, "state": q_state}

        elif atype == "upsert_map_bookmark":
            mid_raw = str(raw.get("map_id") or "").strip().lower()
            mid = mid_raw if mid_raw in EXPEDITION_MAPS else ""
            if not mid:
                for mk, als in _MAP_KO_ALIASES:
                    if any(a.lower() in mid_raw for a in als):
                        mid = mk
                        break
            lbl = " ".join(str(raw.get("label") or "").split())[:40]
            try:
                nx = float(raw.get("nx"))
                ny = float(raw.get("ny"))
            except (TypeError, ValueError):
                warnings.append("지도 북마크 좌표(nx, ny: 0.01~0.99)가 올바르지 않아 건너뛰었습니다.")
                continue
            if not mid or not lbl:
                warnings.append("지도 북마크에는 유효한 원정 맵(map_id)과 이름(label)이 필요합니다.")
                continue
            cat_in = str(raw.get("category") or "landmark").strip().lower()
            b_cat = "landmark"
            for ck, als in _BOOKMARK_CAT_ALIASES:
                if cat_in == ck or any(a.lower() in cat_in for a in als):
                    b_cat = ck
                    break
            act = {
                "type": "upsert_map_bookmark",
                "map_id": mid,
                "label": lbl,
                "nx": round(max(0.01, min(0.99, nx)), 4),
                "ny": round(max(0.01, min(0.99, ny)), 4),
                "category": b_cat,
                "memo": " ".join(str(raw.get("memo") or "AI 명령 추가").split())[:120],
            }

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
            if "map_bookmark_key" in raw:
                act["map_bookmark_key"] = normalize_map_bookmark_key(str(raw["map_bookmark_key"]))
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
# Multi-Angle Tactical Direction Advisor (Live DB Analysis, 외부 요청 없이 로컬 처리)
# ------------------------------------------------------------------
def build_tactical_advisory(store, prompt_text: str) -> tuple[str, list[str], list[dict[str, Any]]]:
    """Generate personalized non-combat recommendations beyond leveling builds from live SQLite state.

    Covers:
      - Raid map & bundled quest / required key / shortage item routing
      - Safe stash slot cleanup & highest-paying trader disposal
      - Post-raid bag triage & area survival/profit efficiency
      - Equipped 2-profession next-tier (Lv.75~300) & discovered cosmetic skin material shortages
      - Playstyle-tailored setup suggestions with optional 1-click actions
    """
    low = (prompt_text or "").lower()
    prof = store.profiles.active()
    raw_price = store.get("hover.price.v1", str(DEFAULT_PRICE))
    hp = int(raw_price) if str(raw_price).isdecimal() and int(raw_price) >= 1 else DEFAULT_PRICE

    ask_stash = any(k in low for k in ("창고", "정리", "처분", "팔아", "판매", "버려", "칸수", "여유 칸", "꽉"))
    ask_raid = any(k in low for k in ("출격", "이번 판", "어디 갈", "어느 맵", "파밍", "루트", "동선", "열쇠", "브리핑"))
    ask_econ = any(k in low for k in ("돈벌이", "수익", "정산", "귀환", "가방", "상인", "통계", "생존율"))
    ask_prof_skin = any(k in low for k in ("직업", "등급", "숙련공", "전문가", "대가", "외형", "스킨", "도안", "제작 재료", "부족한 재료"))
    ask_solo_money = any(k in low for k in ("돈벌이 세팅", "파밍 세팅", "은신 세팅", "운반 세팅", "광석 세팅"))

    # Default comprehensive direction briefing if user asked broadly ("방향 추천해줘", "지금 뭐 해야 돼?")
    broad = not (ask_stash or ask_raid or ask_econ or ask_prof_skin)

    lines: list[str] = []
    suggested_actions: list[dict[str, Any]] = []

    if ask_raid or broad:
        brief = build_raid_briefing(store)
        rec_map_id = str(brief.get("recommended_map_id") or "").strip()
        rec_map_name = str(brief.get("recommended_map_name") or "선택 대기")
        rec_reason = str(brief.get("recommended_reason") or "")
        lines.append(f"[출격·파밍 방향] 후보 원정지: {rec_map_name} — {rec_reason}")
        maps = brief.get("maps") or []
        cur_m = next((m for m in maps if m.get("map_id") == rec_map_id), None) if rec_map_id else None
        if cur_m:
            if cur_m.get("keys"):
                key_bits = [
                    f"{k['name_ko']}({k.get('status_ko') or ('지참 확인' if k.get('ready') else '소지 미확인')})"
                    for k in cur_m["keys"][:4]
                ]
                lines.append("  · 필수 열쇠 점검: " + ", ".join(key_bits))
            shortage_loot = [
                it
                for it in (cur_m.get("items_to_loot") or [])
                if it.get("additional_needed") is None or int(it.get("additional_needed") or 0) > 0
            ]
            if shortage_loot:
                loot_bits = [
                    f"{it['name_ko']}({'+' + str(it['additional_needed']) + '개' if it.get('additional_needed') is not None else '수량 확인'})"
                    for it in shortage_loot[:5]
                ]
                lines.append("  · 최우선 파밍 품목(Q!): " + ", ".join(loot_bits))

    if ask_stash or broad:
        cl = plan_stash_cleanup(store, high_price=hp)
        lines.append(
            f"[창고·처분 방향] 현재 창고 {cl.effective_used_slots}/{cl.capacity}칸 사용 (여유 {cl.current_free_slots}칸, 목표 여유 {cl.target_free_slots}칸)"
        )
        picks_disp = cl.recommended[:4] if cl.recommended else cl.all_candidates[:4]
        if picks_disp:
            prefix = (
                "  · 퀘스트·보호·직업재료 무손실 정리 1순위: "
                if cl.recommended
                else "  · 여유 칸은 충분하며, 즉시 현금화·정리 시 무손실 처분 1순위: "
            )
            top_disp = [
                f"{c.name_ko} {c.remove_qty}개 처분(+{c.freed_slots}칸 확보, {c.est_value:,}동{f' · 최고 {c.best_trader}' if c.best_trader else ''})"
                for c in picks_disp
            ]
            lines.append(prefix + " / ".join(top_disp))
        else:
            lines.append("  · 현재 목표 여유 칸을 충족 중이며 보호 외 처분 대상 초과 스택이 없습니다.")

    if ask_econ or broad:
        tr = build_post_raid_triage(store, high_price=hp)
        ra = build_raid_analytics(store, limit=20)
        r_sum = ra.get("summary") or {}
        if tr.get("bag_item_types", 0) > 0:
            lines.append(
                f"[귀환 가방 정산] 가방 {tr['bag_item_types']}종 보유 — 제출 가능 {tr['counts']['turn_in_ready']}종 · "
                f"창고 보관 {tr['counts']['keep_store']}종 · 즉시 안전 판매 {tr['counts']['safe_sell']}종(예상 {tr['safe_sell_total_formatted']})"
            )
        if r_sum.get("total_runs", 0) > 0:
            lines.append(
                f"[수익·생존 통계] 최근 {r_sum['total_runs']}회 출격 생존율 {r_sum.get('survival_pct', 0)}% · "
                f"평균 순이익 {r_sum.get('avg_net_formatted', '0동')}"
                + (f" · 최고 수익 지역: {r_sum['best_area']}" if r_sum.get("best_area") else "")
            )

    if ask_prof_skin or broad:
        pm = get_profession_materials_roadmap(store)
        profs = pm.get("professions") or []
        if profs:
            for p in profs[:2]:
                nxt = [m for m in (p.get("next_materials") or []) if (m.get("owned_qty") or 0) < 5][:3]
                cur = [m for m in (p.get("current_materials") or []) if (m.get("owned_qty") or 0) < 5][:3]
                picks = nxt or cur
                if picks:
                    m_txt = ", ".join(f"{m['name_ko']}(보유 {m.get('owned_qty', 0)})" for m in picks)
                    lines.append(f"[직업 성장 재료] {p.get('name_ko', p.get('profession'))} Lv.{p.get('level', 1)}: 우선 비축 추천 → {m_txt}")
        skins = [s for s in list_cosmetic_schemas(store, character_key=prof.character_key) if s.get("status") == "discovered"]
        short_skins = []
        for sk in skins:
            missing = [
                f"{ing['name_ko']} ×{max(0, (ing.get('required_qty') or 0) - (ing.get('owned_qty') or 0))}"
                for ing in (sk.get("ingredients") or [])
                if (ing.get("required_qty") or 0) > (ing.get("owned_qty") or 0)
            ]
            if missing:
                short_skins.append(f"{sk['name_ko']}({', '.join(missing[:2])})")
        if short_skins:
            lines.append("[외형·스킨 재료] 도안 발견 스킨 부족 재료: " + " · ".join(short_skins[:3]))

    if ask_solo_money or "돈벌이" in low:
        suggested_actions.append({"type": "update_overlay_settings", "high_price": 750, "protect_prof_mats": True})
        suggested_actions.append({"type": "set_active_build", "build_id": "preset_farming_efficiency"})
        lines.append("[추천 세팅 제안] 빠른 환금성 파밍 런을 위해 고가 기준을 750동으로 낮추고 직업 재료 보호 ON + 파밍 효율형 빌드를 제안합니다.")
    elif "운반 세팅" in low or "광석 세팅" in low:
        suggested_actions.append({"type": "set_active_build", "build_id": "preset_carry_storage"})
        suggested_actions.append({"type": "update_overlay_settings", "protect_prof_mats": True})
        lines.append("[추천 세팅 제안] 중량·대량 채집 운반을 위해 보관·운반형 빌드 전환 및 직업 재료 자동 보호 ON을 제안합니다.")

    title = f"{prof.display_tag} 맞춤 플레이 방향 브리핑"
    return title, lines, suggested_actions


# ------------------------------------------------------------------
# Tier 0: 100% Free Local Korean Intent Parser (Offline, 0ms)
# ------------------------------------------------------------------
def _parse_local_custom_item_or_alias(store, text: str) -> list[dict[str, Any]]:
    """Detect natural-language missing-item registration, item metadata edit, or OCR alias binding."""
    actions: list[dict[str, Any]] = []
    low = text.lower()

    # A. Alias binding: "'0법풀'을 '조잡한 앰풀' 별칭으로 연결해줘" / "OCR '고급 은촛대' 뜨면 '은 촛대'로 매핑"
    if any(k in text for k in ("별칭", "오역", "매핑", "인식하게", "연결해")):
        quotes = [m.group(1).strip() for m in re.finditer(r"['\"]([^'\"]{1,48})['\"]", text) if m.group(1).strip()]
        if len(quotes) >= 2:
            src_alias, dst_name = quotes[0], quotes[1]
            # Check if dst_name exists; if reversed, swap
            dst_row = _resolve_existing_item(store, name=dst_name)
            if dst_row is None:
                alt_row = _resolve_existing_item(store, name=src_alias)
                if alt_row is not None:
                    src_alias, dst_row = dst_name, alt_row
            if dst_row is not None:
                actions.append({"type": "add_item_alias", "item_id": str(dst_row["id"]), "alias": src_alias})
                return actions

    # B. Explicit new / missing / edited item registration
    is_item_upsert_intent = any(
        k in text
        for k in (
            "없는 아이템",
            "없는 템",
            "미등록",
            "신규 아이템",
            "신규 템",
            "새 아이템",
            "아이템 추가",
            "아이템 등록",
            "템 추가",
            "템 등록",
            "DB에 추가",
            "db에 추가",
            "목록에 추가",
            "기준가 수정",
            "가격 수정",
        )
    ) or (
        any(k in text for k in ("추가해", "등록해"))
        and any(k in text for k in ("기준가", "스택", "귀중품", "약초", "의약품", "동", "묶음"))
        and not any(k in text for k in ("북마크", "핀", "빌드", "프로필", "부캐"))
    )

    if not is_item_upsert_intent:
        return actions

    quotes = [m.group(1).strip() for m in re.finditer(r"['\"]([^'\"]{1,48})['\"]", text) if m.group(1).strip()]
    ko_name = ""
    en_name = ""
    if quotes:
        ko_name = quotes[0]
        if len(quotes) >= 2 and re.fullmatch(r"[A-Za-z0-9\s\-'_]+", quotes[1]):
            en_name = quotes[1]
    else:
        m_nm = re.search(r"(?:미등록|신규|없는)?\s*(?:아이템|템)\s+([가-힣A-Za-z0-9\s\-]{2,24}?)\s+(?:추가|등록|영문|가격|기준가|\d+)", text)
        if m_nm:
            ko_name = m_nm.group(1).strip()

    if not ko_name:
        return actions

    if not en_name:
        m_en = re.search(r"(?:영문|영어|en)\s*[:=]?\s*([A-Za-z][A-Za-z0-9\s\-'_]{1,40}?)(?=\s*(?:기준가|가격|스택|분류|카테고리|목표|보호|잠금|추가|등록|,|$))", text, re.IGNORECASE)
        if m_en:
            en_name = m_en.group(1).strip()

    price_val: int | None = None
    m_pr = re.search(r"(?:기준가|가격|시세)\s*[:=]?\s*(\d{1,8})\s*동?|(\d{2,8})\s*동", text)
    if m_pr:
        price_val = int(m_pr.group(1) or m_pr.group(2))

    stack_val = 1
    m_st = re.search(r"(?:최대\s*)?(?:스택|묶음)\s*[:=]?\s*(\d{1,4})\s*개?|(\d{1,4})\s*(?:스택|묶음)", text)
    if m_st:
        stack_val = max(1, int(m_st.group(1) or m_st.group(2)))

    cat_val = "Generic"
    for canonical, aliases in _CATEGORY_KO_ALIASES:
        if canonical != "Generic" and any(al.lower() in low for al in aliases):
            cat_val = canonical
            break

    rar_val = "Common"
    for canonical, aliases in _RARITY_KO_ALIASES:
        if any(al.lower() in low for al in aliases):
            rar_val = canonical
            break

    quests_list: list[str] = []
    m_q = re.search(r"([가-힣A-Za-z]{2,14})\s*(메인|일간|주간|월간)?\s*퀘스트(?:에)?\s*(\d{1,4})\s*개", text)
    if m_q:
        giver_raw = m_q.group(1)
        qkind = m_q.group(2) or "메인"
        qqty = int(m_q.group(3))
        quests_list.append(f"[{qkind}] {giver_raw} · 사용자 등록 퀘스트 ×{qqty}")

    item_act: dict[str, Any] = {
        "type": "upsert_custom_item",
        "ko": ko_name,
        "en": en_name or ko_name,
        "category": cat_val,
        "rarity": rar_val,
        "price": price_val,
        "stack": stack_val,
        "quests": quests_list,
    }
    m_tgt = re.search(r"목표\s*(\d{1,5})\s*개|(\d{1,5})\s*개\s*목표", text)
    if m_tgt:
        item_act["target"] = int(m_tgt.group(1) or m_tgt.group(2))
    if any(k in text for k in ("보호", "잠금")):
        item_act["locked"] = not any(k in text for k in ("해제", "풀어"))

    actions.append(item_act)
    return actions


def parse_local_command(store, prompt_text: str) -> CommandPlan:
    """Parse natural Korean instructions or advisory requests offline in 0ms with strict domain guardrails."""
    text = " ".join((prompt_text or "").split())
    if not text:
        return CommandPlan(False, "local", "", (), (), (), error="명령을 입력해 주세요.")

    guard = evaluate_prompt_guardrail(store, text)
    if guard is not None:
        return _blocked_plan("local", guard[0], guard[1])

    low = text.lower()
    raw_actions: list[dict[str, Any]] = []
    warnings: list[str] = []

    # 0. Non-combat build policy warning when user mentions combat trees alongside character build setup
    combat_requested = any(term in low for term in _COMBAT_BUILD_TERMS)
    if combat_requested:
        warnings.append(
            "비전투·EAC 안전 원칙(AGENTS.md)에 따라 근접 전투/총기술·실시간 전투 보조는 자동 추천에서 제외합니다. "
            "대신 캐릭터 생존·운반·기동에 가장 가까운 비전투 빌드로 안전하게 구성했습니다."
        )

    # 1. Unregistered / missing item registration & OCR alias binding
    custom_item_actions = _parse_local_custom_item_or_alias(store, text)
    raw_actions.extend(custom_item_actions)

    # 2. Character detection + create vs switch vs update profile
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

    wants_create = (
        not custom_item_actions
        and any(k in text for k in ("새로", "생성", "추가", "키우고", "키울", "부캐", "만들어"))
        and detected_char is not None
    )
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
    elif (detected_level is not None or detected_pts is not None) and not custom_item_actions:
        upd = {"type": "update_profile"}
        if detected_level is not None:
            upd["character_level"] = detected_level
        if detected_pts is not None:
            upd["mastery_points"] = detected_pts
        raw_actions.append(upd)

    # 3. Professions (skip when merely asking about profession material locks/recommendations)
    is_batch_prof_mat_cmd = ("직업 재료" in text or "제작 재료" in text) and any(
        k in text for k in ("전부", "전체", "모두", "일괄", "추천", "부족")
    )
    if not is_batch_prof_mat_cmd and not custom_item_actions:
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
        if found_profs and not any(k in text for k in ("추천해", "뭐 부족", "뭐 모아야")):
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

    # 4. Custom skill order vs Preset build selection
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

    is_pure_advisory_question = any(
        k in text for k in ("추천해", "어디 갈", "어느 맵", "뭐부터 팔", "뭐 할까", "뭐 모아야", "부족한 재료", "방향")
    ) and not any(k in text for k in ("바꿔", "변경", "적용", "만들어", "설정해", "맞춰"))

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
    elif not is_pure_advisory_question and not custom_item_actions:
        matched_preset: str | None = None
        for bid, kws in _BUILD_KEYWORDS:
            if any(kw in low for kw in kws) and any(v in text for v in ("빌드", "설정", "바꿔", "적용", "전환", "키우")):
                matched_preset = bid
                break
        if matched_preset is None and (combat_requested or wants_create) and detected_char in LIVING_BY_KEY:
            matched_preset = LIVING_BY_KEY[detected_char].get("recommended_build_id", "preset_farming_efficiency")
        if matched_preset:
            raw_actions.append({"type": "set_active_build", "build_id": matched_preset})

    # 5. Overlay settings
    ov_patch: dict[str, Any] = {}
    hp_m = re.search(r"고가\s*(?:기준)?\s*(\d{2,7})\s*동?", text)
    if hp_m:
        ov_patch["high_price"] = int(hp_m.group(1))
    alpha_m = re.search(r"(?:미래\s*퀘스트?|노란\s*테두리|불투명도)\D{0,10}(\d{2,3})\s*(?:%|프로)", text)
    if alpha_m:
        ov_patch["future_alpha_pct"] = max(10, min(100, int(alpha_m.group(1))))
    elif ("미래 퀘스트" in text or "노란 테두리" in text) and any(k in text for k in ("꺼", "숨겨", "최소")):
        ov_patch["future_alpha_pct"] = 10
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
    if "직업 재료 보호" in text:
        ov_patch["protect_prof_mats"] = not any(k in text for k in ("꺼", "해제", "끄"))
    if ov_patch:
        raw_actions.append({"type": "update_overlay_settings", **ov_patch})

    # 6. Batch category / profession-material item updates ("약초 분류 전부 보호 걸어줘", "내 직업 재료 전부 목표 10개")
    if any(k in text for k in ("전부", "전체", "모두", "일괄")) and any(k in text for k in ("보호", "잠금", "목표")):
        b_cat = ""
        for canonical, aliases in _CATEGORY_KO_ALIASES:
            if canonical != "Generic" and any(al.lower() in low for al in aliases):
                b_cat = canonical
                break
        b_prof = ("직업 재료" in text) or ("제작 재료" in text)
        if b_cat or b_prof:
            b_act: dict[str, Any] = {
                "type": "batch_update_items",
                "filter_category": b_cat,
                "filter_profession_mats": b_prof,
            }
            if any(k in text for k in ("보호", "잠금")):
                b_act["locked"] = not any(k in text for k in ("해제", "풀"))
            m_bt = re.search(r"목표\s*(\d{1,5})\s*개|(\d{1,5})\s*개\s*목표", text)
            if m_bt:
                b_act["target"] = int(m_bt.group(1) or m_bt.group(2))
            elif "목표 해제" in text:
                b_act["target"] = None
            raw_actions.append(b_act)

    # 7. Individual item target / lock — auto-promotes to upsert_custom_item if item is unregistered!
    if not custom_item_actions and not any(a["type"] == "batch_update_items" for a in raw_actions):
        quoted_item_m = re.search(r"['\"]([^'\"]{2,36})['\"]", text)
        item_target_m = re.search(r"(?:['\"]([^'\"]{2,36})['\"]|([가-힣A-Za-z0-9\-]{2,18}))\s+(\d{1,5})\s*개\s*(?:목표|모으|보관)", text)
        if item_target_m:
            cand_name = (item_target_m.group(1) or item_target_m.group(2) or "").strip()
            qty = int(item_target_m.group(3))
            found_row = _resolve_existing_item(store, name=cand_name)
            if found_row is not None:
                raw_actions.append({"type": "set_item_target", "item_id": str(found_row["id"]), "target": qty})
            elif quoted_item_m or cand_name not in ("아이템", "퀘스트", "창고", "가방"):
                warnings.append(f"DB에 없는 미등록 아이템 '{cand_name}'을(를) 신규 등록하면서 목표 수량을 함께 설정합니다.")
                raw_actions.append(
                    {
                        "type": "upsert_custom_item",
                        "ko": cand_name,
                        "en": cand_name,
                        "target": qty,
                    }
                )

        item_lock_m = re.search(
            r"(?:['\"]([^'\"]{2,36})['\"]|([가-힣A-Za-z0-9\s\-]{2,22}?))\s*(?:개인\s*)?(?:보호|잠금)\s*(걸|켜|설정|해제|풀)",
            text,
        )
        if item_lock_m and "직업 재료 보호" not in text:
            cand_name = (item_lock_m.group(1) or item_lock_m.group(2) or "").strip()
            lock_val = item_lock_m.group(3) not in ("해제", "풀")
            found_row = _resolve_existing_item(store, name=cand_name)
            if found_row is not None:
                raw_actions.append({"type": "set_item_lock", "item_id": str(found_row["id"]), "locked": lock_val})
            elif quoted_item_m and lock_val:
                warnings.append(f"DB에 없는 미등록 아이템 '{cand_name}'을(를) 신규 등록하면서 보호 잠금을 함께 설정합니다.")
                raw_actions.append(
                    {
                        "type": "upsert_custom_item",
                        "ko": cand_name,
                        "en": cand_name,
                        "locked": True,
                    }
                )

    # 8. Quest status & Permanent map bookmark commands
    if "퀘스트" in text and any(k in text for k in ("완료", "진행 중", "제외", "고정", "제출 대기")):
        q_quote = re.search(r"['\"]([^'\"]{2,48})['\"]", text)
        q_title = q_quote.group(1).strip() if q_quote else ""
        if q_title:
            target_state = (
                "completed"
                if "완료" in text
                else "pinned"
                if "고정" in text
                else "ready_to_turn_in"
                if "제출 대기" in text
                else "excluded"
                if "제외" in text
                else "in_progress"
            )
            raw_actions.append({"type": "update_quest_status", "quest_key": q_title, "state": target_state})

    if ("북마크" in text or "핀" in text) and any(k in text for k in ("추가", "찍어", "저장")):
        coord_m = re.search(r"(0\.\d{1,4})\s*[,/\s]\s*(0\.\d{1,4})", text)
        if coord_m:
            mid_found = ""
            for mk, als in _MAP_KO_ALIASES:
                if any(a.lower() in low for a in als):
                    mid_found = mk
                    break
            q_lbl = re.search(r"['\"]([^'\"]{1,36})['\"]", text)
            b_cat = "landmark"
            for ck, als in _BOOKMARK_CAT_ALIASES:
                if any(a.lower() in low for a in als):
                    b_cat = ck
                    break
            if mid_found:
                raw_actions.append(
                    {
                        "type": "upsert_map_bookmark",
                        "map_id": mid_found,
                        "label": q_lbl.group(1).strip() if q_lbl else "AI 북마크",
                        "nx": float(coord_m.group(1)),
                        "ny": float(coord_m.group(2)),
                        "category": b_cat,
                    }
                )

    # 9. Multi-angle tactical advisory (when user asks for direction/recommendations beyond direct settings)
    advisory_title = ""
    advisory_lines: list[str] = []
    wants_advisory = is_pure_advisory_question or (
        not raw_actions
        and any(
            k in text
            for k in (
                "추천",
                "어디",
                "뭐부터",
                "어떻게",
                "방향",
                "브리핑",
                "정리",
                "정산",
                "부족",
                "진단",
                "알려",
                "도와",
            )
        )
    )
    if wants_advisory:
        advisory_title, advisory_lines, adv_actions = build_tactical_advisory(store, text)
        if not raw_actions and adv_actions:
            raw_actions.extend(adv_actions)

    actions, val_warnings, preview_lines = validate_and_normalize_actions(store, raw_actions)
    all_warnings = tuple(warnings + val_warnings)

    if not actions and not advisory_lines:
        return CommandPlan(
            ok=False,
            tier="local",
            summary="로컬 빠른 명령에서 실행 가능한 작업을 찾지 못했습니다.",
            warnings=all_warnings,
            actions=(),
            preview_lines=(),
            error="미등록 아이템은 \"미등록 아이템 '이름' 1800동 1스택 추가해줘\"처럼 입력하거나, [3. API/Ollama 연동] 탭을 이용해 보세요.",
        )

    if advisory_lines and not actions:
        summary_txt = f"로컬 전술 브리핑 완료 · {len(advisory_lines)}개 방향 제안"
    elif advisory_lines and actions:
        summary_txt = f"전술 방향 추천 + {len(actions)}개 맞춤 설정 제안"
    else:
        summary_txt = f"로컬 무료 분석 완료 · {len(actions)}개 변경 작업 미리보기"

    return CommandPlan(
        ok=True,
        tier="local",
        summary=summary_txt,
        warnings=all_warnings,
        actions=tuple(actions),
        preview_lines=tuple(preview_lines),
        advisory_title=advisory_title,
        advisory_lines=tuple(advisory_lines),
    )


# ------------------------------------------------------------------
# Tier 1: 100% Free Zero-Token Web AI Prompt Bridge (+ Live DB Context)
# ------------------------------------------------------------------
def build_external_ai_prompt(
    store,
    user_request: str,
    *,
    include_all_profiles: bool = False,
) -> dict[str, Any]:
    """Generate a compact copy-ready prompt for Web ChatGPT/Gemini/Claude or BYOK -> strict JSON plan.

    By default (`include_all_profiles=False`), sends only the active character's anonymized game
    class/level/mastery state and never exports personal profile nicknames of other characters.
    """
    req = " ".join((user_request or "").split())
    if not req:
        raise ValueError("AI에게 전달할 요청 내용을 입력하세요.")

    guard = evaluate_prompt_guardrail(store, req)
    if guard is not None:
        raise ValueError(guard[1])

    prof = store.profiles.active()
    skills = _non_combat_skill_catalog(store)
    builds = GrowthGuide(store).list_builds(prof.profile_id)
    adv_title, adv_lines, _ = build_tactical_advisory(store, "전체 브리핑")

    skill_lines = [
        f"- {sid}: {sk['name_ko']} [{sk['branch']} T{sk['tier']}, max={sk['max_rank']}]"
        for sid, sk in sorted(skills.items(), key=lambda kv: (kv[1]["branch"], kv[1]["tier"], kv[0]))
    ]
    if include_all_profiles:
        profiles = store.profiles.list_profiles()
        active_line = (
            f"[현재 활성 프로필] {prof.display_tag} "
            f"(profile_id={prof.profile_id}, char={prof.character_key}, Lv.{prof.character_level}, 잔여 포인트 {prof.mastery_points})\n"
        )
        prof_section = (
            "[등록된 프로필]\n"
            + "\n".join(f"- id={p.profile_id}: {p.display_tag} (char={p.character_key})" for p in profiles)
            + "\n\n"
        )
    else:
        active_line = (
            f"[현재 활성 캐릭터(익명)] char={prof.character_key}, "
            f"Lv.{prof.character_level}, 잔여 숙련 포인트 {prof.mastery_points}\n"
        )
        prof_section = ""
        # Scrub all personal profile nicknames (active & inactive) from external prompt titles/lines!
        all_prof_names = sorted(
            {
                str(p.profile_name).strip()
                for p in store.profiles.list_profiles()
                if str(getattr(p, "profile_name", "") or "").strip()
            },
            key=len,
            reverse=True,
        )
        def _scrub_names(text: str) -> str:
            out = str(text or "")
            for pname in all_prof_names:
                if pname and pname in out:
                    out = out.replace(pname, "현재 캐릭터")
            return out

        adv_title = _scrub_names(adv_title)
        adv_lines = [_scrub_names(ln) for ln in adv_lines]
        builds = [{**b, "name": _scrub_names(b.get("name", ""))} for b in builds]
    build_lines = [f"- {b['build_id']}: {b['name']}" for b in builds]

    prompt = (
        "당신은 'HUNGER Play Assistant' 로컬 게임 컴패니언의 전술 코파일럿입니다.\n"
        "아래 사용자 요청을 분석해 **반드시 순수 JSON 객체 하나만** 출력하세요 (마크다운 설명 금지).\n"
        "[절대 안전·가드레일 규칙]\n"
        "1. 프로그램 소스코드·파일·SQL·시스템 수정 요청이나 게임과 무관한 요청은 절대 수행하지 말고 "
        '{"blocked_reason":"off_topic","error":"게임 관련 요청만 처리합니다.","actions":[]} 를 반환하세요.\n'
        "2. 근접 전투/총기술 및 무기 데미지 계산·패링·발소리 등 전투 보조는 절대 포함하지 마세요.\n\n"
        + active_line
        + f"[실시간 플레이 상태 요약 — {adv_title}]\n" + "\n".join(adv_lines) + "\n\n"
        + prof_section
        + "[사용 가능한 캐릭터 키] gabriel(가브리엘), hugo(휴고), eva(에바), marie(마리), otto(오토), serine(세린)\n"
        "[사용 가능한 직업 키 (최대 2개)] scavenger(수집가), naturalist(박물학자), conservator(보존가), "
        "outfitter(복식 제작자), physician(의사), cook(요리사), artificer(장인), metallurgist(야금술사), gunsmith(총기 장인)\n"
        "[원정 맵 키] jacques_bridge(자크 다리), sarlat_farm(사를라 농장), sombre_forest(어두운 숲)\n"
        "[기존 빌드]\n" + "\n".join(build_lines) + "\n\n"
        "[허용된 비전투 숙련 스킬 ID 목록]\n" + "\n".join(skill_lines) + "\n\n"
        "[출력 JSON 스키마 — 조언만 할 때는 advisory_lines를 채우고 actions는 []로 두세요]\n"
        "{\n"
        '  "summary": "요약 1줄",\n'
        '  "advisory_title": "선택: 파밍/창고/경제/직업 방향 제안 제목",\n'
        '  "advisory_lines": ["선택: 구체적인 추천 근거 1", "추천 근거 2"],\n'
        '  "warnings": ["비전투 정책 안내 등 필요 시 작성"],\n'
        '  "actions": [\n'
        '    {"type": "upsert_custom_item", "ko": "은도금 성배", "en": "Silver Chalice", "category": "Valuables", "rarity": "Rare", "price": 1800, "stack": 1, "quests": [], "target": 2, "locked": true},\n'
        '    {"type": "add_item_alias", "target_name": "조잡한 앰풀", "alias": "0법풀"},\n'
        '    {"type": "batch_update_items", "filter_category": "Herbal", "filter_profession_mats": false, "locked": true},\n'
        '    {"type": "update_quest_status", "quest_key": "꼭 필요한 것들", "state": "completed"},\n'
        '    {"type": "upsert_map_bookmark", "map_id": "sarlat_farm", "label": "지하 열쇠방", "nx": 0.52, "ny": 0.61, "category": "key"},\n'
        '    {"type": "create_profile", "profile_name": "휴고", "character_key": "hugo", "character_level": 1, "activate": true},\n'
        '    {"type": "switch_profile", "profile_id": 1},\n'
        '    {"type": "update_profile", "character_level": 20, "mastery_points": 5},\n'
        '    {"type": "set_professions", "professions": [{"name": "scavenger", "level": 50}, {"name": "metallurgist", "level": 30}]},\n'
        '    {"type": "set_active_build", "build_id": "preset_carry_storage"},\n'
        '    {"type": "create_custom_build", "name": "휴고 운반 커스텀", "color_hex": "#A855F7", "description": "설명", "steps": [{"skill_id": "mastery_phys_iron_spine", "target_rank": 5, "reason": "가방 +5칸"}]},\n'
        '    {"type": "update_overlay_settings", "high_price": 1500, "future_alpha_pct": 70, "hotkey_hud_auto_collapse_sec": 7}\n'
        "  ]\n"
        "}\n\n"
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
    """Validate pasted or BYOK LLM JSON response strictly against the action allow-list & guardrails."""
    try:
        parsed = _extract_json_object(raw_text)
    except ValueError as exc:
        return CommandPlan(False, tier, "", (), (), (), error=str(exc))

    blocked = str(parsed.get("blocked_reason") or "").strip()
    if blocked:
        return _blocked_plan(
            tier,
            blocked,
            str(parsed.get("error") or "게임 도메인 외 요청이어서 무시되었습니다."),
        )

    raw_actions = parsed.get("actions")
    adv_title = " ".join(str(parsed.get("advisory_title") or "").split())[:80]
    adv_raw = parsed.get("advisory_lines")
    adv_lines = (
        tuple(" ".join(str(x).split())[:240] for x in adv_raw if str(x).strip())[:16]
        if isinstance(adv_raw, list)
        else ()
    )

    if raw_actions is None and not adv_lines:
        return CommandPlan(False, tier, "", (), (), (), error="JSON에 'actions' 또는 'advisory_lines' 배열이 없습니다.")

    try:
        actions, val_warnings, preview_lines = validate_and_normalize_actions(store, raw_actions or [])
    except ValueError as exc:
        return CommandPlan(False, tier, "", (), (), (), error=str(exc))

    user_warnings = [str(w) for w in (parsed.get("warnings") or []) if str(w).strip()]
    all_warnings = tuple(user_warnings + val_warnings)
    summary = str(
        parsed.get("summary")
        or (f"AI 전략 조언 ({len(adv_lines)}건)" if adv_lines and not actions else f"AI 계획 검증 완료 ({len(actions)}개 작업)")
    ).strip()

    if not actions and not adv_lines:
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
        advisory_title=adv_title,
        advisory_lines=adv_lines,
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
    """Call user-configured Gemini / OpenAI / Local Ollama endpoint after passing domain guardrails."""
    guard = evaluate_prompt_guardrail(store, user_request)
    if guard is not None:
        return _blocked_plan("byok", guard[0], guard[1])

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
        else:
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
# Reversible Plan Execution & 1-Click Undo (HA_AiActionLog)
# ------------------------------------------------------------------
def _snapshot_pref(store, item_id: str) -> dict[str, Any]:
    p = store.pref(item_id)
    if p is None:
        return {"existed": False, "target": None, "locked": False, "recipe_known": False}
    return {
        "existed": True,
        "target": int(p["target"]) if p["target"] is not None else None,
        "locked": bool(p["locked"]),
        "recipe_known": bool(p["recipe_known"]),
    }


def _restore_pref(service, profile_id: int, item_id: str, snap: dict[str, Any]) -> None:
    store = service.store
    if not snap.get("existed"):
        with store.db:
            store.db.execute(
                "DELETE FROM HA_ProfilePreference WHERE profile_id=? AND item_id=?",
                (profile_id, item_id),
            )
            if profile_id == 1:
                store.db.execute("DELETE FROM preferences WHERE id=?", (item_id,))
        store.invalidate_caches()
    else:
        cur_pid = store.active_profile_id
        if cur_pid != profile_id:
            service.switch_profile(profile_id)
        service.update_item_pref(
            item_id,
            target=snap.get("target"),
            locked=bool(snap.get("locked", False)),
            recipe_known=bool(snap.get("recipe_known", False)),
        )
        if store.active_profile_id != cur_pid:
            service.switch_profile(cur_pid)


def apply_command_plan(
    service,
    raw_actions: list[dict[str, Any]],
    *,
    prompt_text: str = "",
    tier: str = "local",
    summary: str = "",
) -> dict[str, Any]:
    """Re-validate, snapshot undo state into HA_AiActionLog, and execute actions safely."""
    store = service.store
    ensure_ai_commander_schema(store.db)
    actions, warnings, _preview = validate_and_normalize_actions(store, raw_actions)
    if not actions:
        raise ValueError("적용할 유효한 작업이 없습니다.")

    applied: list[str] = []
    undo_steps: list[dict[str, Any]] = []
    skills_by_id = _non_combat_skill_catalog(store)
    start_pid = store.active_profile_id

    for act in actions:
        t = act["type"]
        desc = _describe_action(store, act, skills_by_id)

        if t == "create_profile":
            prev_active = store.active_profile_id
            res = service.create_profile(
                {
                    "profile_name": act["profile_name"],
                    "character_key": act["character_key"],
                    "character_level": act["character_level"],
                    "activate": act.get("activate", True),
                }
            )
            created_pid = int((res.get("profile") or {}).get("profile_id") or store.active_profile_id)
            undo_steps.append({"type": "create_profile", "prev_active": prev_active, "created_pid": created_pid})

        elif t == "switch_profile":
            prev_active = store.active_profile_id
            service.switch_profile(act["profile_id"])
            undo_steps.append({"type": "switch_profile", "prev_active": prev_active})

        elif t == "update_profile":
            prof = store.profiles.active()
            undo_steps.append(
                {
                    "type": "update_profile",
                    "profile_id": prof.profile_id,
                    "character_key": prof.character_key,
                    "character_level": prof.character_level,
                    "mastery_points": prof.mastery_points,
                }
            )
            kwargs = {k: act[k] for k in ("character_key", "character_level", "mastery_points") if k in act}
            if kwargs:
                store.profiles.update(prof.profile_id, **kwargs)
                store.invalidate_caches()

        elif t == "set_professions":
            pid = store.active_profile_id
            prev_profs = [
                {"name": str(r["name"]), "level": int(r["level"])}
                for r in store.db.execute(
                    "SELECT name, level FROM HA_professions WHERE profile_id=? ORDER BY rowid", (pid,)
                ).fetchall()
            ]
            undo_steps.append({"type": "set_professions", "profile_id": pid, "prev_professions": prev_profs})
            service.save_profession_entry({"professions": act["professions"]})

        elif t == "set_active_build":
            prev_b = service.growth.active_build()
            undo_steps.append(
                {
                    "type": "set_active_build",
                    "profile_id": store.active_profile_id,
                    "prev_build_id": prev_b["build_id"] if prev_b else "",
                }
            )
            service.set_active_build(act["build_id"])

        elif t == "create_custom_build":
            prev_b = service.growth.active_build()
            steps_tuples = [(s["skill_id"], int(s["target_rank"]), str(s["reason"])) for s in act["steps"]]
            created_bid = service.growth.create_build(
                act["name"],
                act["color_hex"],
                steps_tuples,
                role_kind="custom",
                description=act["description"],
                activate=True,
            )
            undo_steps.append(
                {
                    "type": "create_custom_build",
                    "profile_id": store.active_profile_id,
                    "created_build_id": created_bid,
                    "prev_build_id": prev_b["build_id"] if prev_b else "",
                }
            )
            store.invalidate_caches()

        elif t == "set_item_target":
            pid = store.active_profile_id
            undo_steps.append(
                {"type": "item_pref", "profile_id": pid, "item_id": act["item_id"], "prev": _snapshot_pref(store, act["item_id"])}
            )
            service.update_item_pref(act["item_id"], target=act["target"])

        elif t == "set_item_lock":
            pid = store.active_profile_id
            undo_steps.append(
                {"type": "item_pref", "profile_id": pid, "item_id": act["item_id"], "prev": _snapshot_pref(store, act["item_id"])}
            )
            service.update_item_pref(act["item_id"], locked=act["locked"])

        elif t == "upsert_custom_item":
            iid = act["item_id"]
            pid = store.active_profile_id
            prev_item = store.db.execute("SELECT * FROM items WHERE id=?", (iid,)).fetchone()
            prev_custom = store.db.execute("SELECT * FROM HA_CustomItem WHERE item_id=?", (iid,)).fetchone()
            prev_aliases = [
                (str(r["name"]), str(r["normalized"]))
                for r in store.db.execute("SELECT name, normalized FROM aliases WHERE id=?", (iid,)).fetchall()
            ]
            prev_pref = _snapshot_pref(store, iid)
            undo_steps.append(
                {
                    "type": "upsert_custom_item",
                    "profile_id": pid,
                    "item_id": iid,
                    "prev_item": dict(prev_item) if prev_item is not None else None,
                    "prev_custom": dict(prev_custom) if prev_custom is not None else None,
                    "prev_aliases": prev_aliases,
                    "prev_pref": prev_pref,
                }
            )
            quests_json = json.dumps(act.get("quests") or [], ensure_ascii=False)
            aliases_list = list(act.get("aliases") or [])
            with store.db:
                store.db.execute(
                    "INSERT OR REPLACE INTO items VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                    (
                        iid,
                        act["en"],
                        act["ko"],
                        act["ko"],
                        act["category"],
                        act["rarity"],
                        act["price"],
                        act["stack"],
                        "",
                        quests_json,
                    ),
                )
                store.db.execute(
                    """INSERT OR REPLACE INTO HA_CustomItem
                       (item_id, en, ko, category, rarity, price, stack, tier, quests_json, aliases_json, note, source, updated_at)
                       VALUES(?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, 'ai_prompt', CURRENT_TIMESTAMP)""",
                    (
                        iid,
                        act["en"],
                        act["ko"],
                        act["category"],
                        act["rarity"],
                        act["price"],
                        act["stack"],
                        quests_json,
                        json.dumps(aliases_list, ensure_ascii=False),
                        act.get("note", ""),
                    ),
                )
                for al in (act["en"], act["ko"], act["ko"].replace(" ", ""), *aliases_list):
                    if al and str(al).strip():
                        store.alias(iid, str(al).strip())
                if act.get("quests"):
                    sync_catalog_objectives(store)
            if "target" in act or "locked" in act:
                pref_kwargs: dict[str, Any] = {}
                if "target" in act:
                    pref_kwargs["target"] = act["target"]
                if "locked" in act:
                    pref_kwargs["locked"] = act["locked"]
                service.update_item_pref(iid, **pref_kwargs)
            store.invalidate_caches()

        elif t == "add_item_alias":
            iid = act["item_id"]
            al_txt = act["alias"]
            al_norm = norm(al_txt)
            existed_al = (
                store.db.execute(
                    "SELECT 1 FROM aliases WHERE id=? AND normalized=?", (iid, al_norm)
                ).fetchone()
                is not None
            )
            prev_custom = store.db.execute("SELECT * FROM HA_CustomItem WHERE item_id=?", (iid,)).fetchone()
            undo_steps.append(
                {
                    "type": "add_item_alias",
                    "item_id": iid,
                    "alias_norm": al_norm,
                    "existed_alias": existed_al,
                    "prev_custom": dict(prev_custom) if prev_custom is not None else None,
                }
            )
            item_row = store.db.execute("SELECT * FROM items WHERE id=?", (iid,)).fetchone()
            with store.db:
                store.alias(iid, al_txt)
                if prev_custom is not None:
                    cur_als = json.loads(prev_custom["aliases_json"] or "[]")
                    if al_txt not in cur_als:
                        cur_als.append(al_txt)
                    store.db.execute(
                        "UPDATE HA_CustomItem SET aliases_json=?, updated_at=CURRENT_TIMESTAMP WHERE item_id=?",
                        (json.dumps(cur_als, ensure_ascii=False), iid),
                    )
                elif item_row is not None:
                    store.db.execute(
                        """INSERT INTO HA_CustomItem
                           (item_id, en, ko, category, rarity, price, stack, tier, quests_json, aliases_json, note, source)
                           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'alias_persist', 'ai_alias')""",
                        (
                            iid,
                            item_row["en"],
                            item_row["ko"],
                            item_row["category"] or "Generic",
                            item_row["rarity"] or "Common",
                            item_row["price"],
                            int(item_row["stack"] or 1),
                            item_row["tier"] or "",
                            item_row["quests"] or "[]",
                            json.dumps([al_txt], ensure_ascii=False),
                        ),
                    )
            store.invalidate_caches()

        elif t == "batch_update_items":
            pid = store.active_profile_id
            targets = _matching_batch_item_ids(store, act)
            batch_snaps = [{"item_id": iid, "prev": _snapshot_pref(store, iid)} for iid, _ko in targets]
            undo_steps.append({"type": "batch_prefs", "profile_id": pid, "items": batch_snaps})
            p_kwargs: dict[str, Any] = {}
            if "locked" in act:
                p_kwargs["locked"] = act["locked"]
            if "target" in act:
                p_kwargs["target"] = act["target"]
            for iid, _ko in targets:
                service.update_item_pref(iid, **p_kwargs)

        elif t == "update_quest_status":
            qkey = act["quest_key"]
            pid = store.active_profile_id
            prev_state = store.planner.state(qkey)
            undo_steps.append({"type": "quest_status", "profile_id": pid, "quest_key": qkey, "prev_state": prev_state})
            service.update_quest_status(qkey, act["state"])

        elif t == "upsert_map_bookmark":
            bm = save_permanent_bookmark(
                store,
                map_id=act["map_id"],
                nx=act["nx"],
                ny=act["ny"],
                label=act["label"],
                category=act["category"],
                memo=act.get("memo", ""),
                shared=True,
            )
            undo_steps.append({"type": "map_bookmark", "created_bookmark_id": bm.bookmark_id})
            store.invalidate_caches()

        elif t == "update_overlay_settings":
            prev_ov = service.get_overlay_settings()
            patch = {k: v for k, v in act.items() if k != "type"}
            snap_ov = {k: prev_ov[k] for k in patch if k in prev_ov}
            undo_steps.append({"type": "overlay_settings", "prev_patch": snap_ov})
            service.update_overlay_settings(patch)

        applied.append(desc)

    with store.db:
        cur = store.db.execute(
            """INSERT INTO HA_AiActionLog(profile_id, tier, prompt_text, summary, actions_json, undo_json, undone)
               VALUES(?, ?, ?, ?, ?, ?, 0)""",
            (
                start_pid,
                str(tier or "local")[:24],
                str(prompt_text or "")[:300],
                str(summary or f"AI 작업 {len(applied)}건")[:160],
                json.dumps(actions, ensure_ascii=False),
                json.dumps(undo_steps, ensure_ascii=False),
            ),
        )
        log_id = int(cur.lastrowid)

    return {
        "ok": True,
        "log_id": log_id,
        "applied_count": len(applied),
        "applied": applied,
        "warnings": warnings,
        "can_undo": True,
        "message": f"AI 명령 {len(applied)}건을 안전하게 적용했습니다. (언제든 1클릭 되돌리기 가능)",
    }


def list_ai_action_history(store, *, limit: int = 12) -> list[dict[str, Any]]:
    """Return recent AI modification batches with undo availability."""
    ensure_ai_commander_schema(store.db)
    rows = store.db.execute(
        """SELECT log_id, profile_id, tier, prompt_text, summary, actions_json, undone, created_at
           FROM HA_AiActionLog
           ORDER BY log_id DESC
           LIMIT ?""",
        (max(1, min(50, int(limit))),),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        acts = json.loads(r["actions_json"] or "[]")
        out.append(
            {
                "log_id": int(r["log_id"]),
                "profile_id": int(r["profile_id"]),
                "tier": str(r["tier"]),
                "prompt_text": str(r["prompt_text"]),
                "summary": str(r["summary"]),
                "action_count": len(acts),
                "undone": bool(r["undone"]),
                "created_at": str(r["created_at"]),
            }
        )
    return out


def undo_last_ai_command(service, *, log_id: int | None = None) -> dict[str, Any]:
    """Roll back the most recent (or specified) un-undone AI action batch from HA_AiActionLog."""
    store = service.store
    ensure_ai_commander_schema(store.db)
    if log_id is not None:
        row = store.db.execute(
            "SELECT * FROM HA_AiActionLog WHERE log_id=? AND undone=0", (int(log_id),)
        ).fetchone()
    else:
        row = store.db.execute(
            "SELECT * FROM HA_AiActionLog WHERE undone=0 ORDER BY log_id DESC LIMIT 1"
        ).fetchone()

    if row is None:
        raise ValueError("되돌릴 수 있는 최근 AI 수정 내역이 없습니다.")

    undo_steps: list[dict[str, Any]] = json.loads(row["undo_json"] or "[]")
    target_log_id = int(row["log_id"])

    # Reverse actions in exact LIFO order
    for step in reversed(undo_steps):
        st_type = step.get("type")
        if st_type == "overlay_settings":
            prev_patch = step.get("prev_patch") or {}
            if prev_patch:
                service.update_overlay_settings(prev_patch)

        elif st_type == "map_bookmark":
            bid = step.get("created_bookmark_id")
            if bid is not None:
                delete_permanent_bookmark(store, int(bid))

        elif st_type == "quest_status":
            pid = int(step.get("profile_id") or store.active_profile_id)
            cur_pid = store.active_profile_id
            if cur_pid != pid:
                service.switch_profile(pid)
            service.update_quest_status(str(step["quest_key"]), str(step["prev_state"]))
            if store.active_profile_id != cur_pid:
                service.switch_profile(cur_pid)

        elif st_type == "batch_prefs":
            pid = int(step.get("profile_id") or store.active_profile_id)
            for entry in step.get("items") or []:
                _restore_pref(service, pid, str(entry["item_id"]), entry["prev"])

        elif st_type == "item_pref":
            pid = int(step.get("profile_id") or store.active_profile_id)
            _restore_pref(service, pid, str(step["item_id"]), step["prev"])

        elif st_type == "add_item_alias":
            iid = str(step["item_id"])
            al_norm = str(step["alias_norm"])
            prev_custom = step.get("prev_custom")
            with store.db:
                if not step.get("existed_alias"):
                    store.db.execute("DELETE FROM aliases WHERE id=? AND normalized=?", (iid, al_norm))
                if prev_custom is None:
                    store.db.execute("DELETE FROM HA_CustomItem WHERE item_id=? AND source='ai_alias'", (iid,))
                else:
                    store.db.execute(
                        "UPDATE HA_CustomItem SET aliases_json=?, updated_at=? WHERE item_id=?",
                        (prev_custom["aliases_json"], prev_custom["updated_at"], iid),
                    )
            store.invalidate_caches()

        elif st_type == "upsert_custom_item":
            iid = str(step["item_id"])
            pid = int(step.get("profile_id") or store.active_profile_id)
            prev_item = step.get("prev_item")
            prev_custom = step.get("prev_custom")
            prev_aliases = step.get("prev_aliases") or []
            _restore_pref(service, pid, iid, step.get("prev_pref") or {"existed": False})
            with store.db:
                store.db.execute("DELETE FROM aliases WHERE id=?", (iid,))
                if prev_item is None:
                    store.db.execute("DELETE FROM items WHERE id=?", (iid,))
                else:
                    store.db.execute(
                        "INSERT OR REPLACE INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            prev_item["id"],
                            prev_item["en"],
                            prev_item["ko"],
                            prev_item["base_ko"],
                            prev_item["category"],
                            prev_item["rarity"],
                            prev_item["price"],
                            prev_item["stack"],
                            prev_item["tier"],
                            prev_item["quests"],
                            prev_item["active"],
                        ),
                    )
                    for nm, nrm in prev_aliases:
                        store.db.execute("INSERT OR IGNORE INTO aliases VALUES(?,?,?)", (iid, nm, nrm))
                if prev_custom is None:
                    store.db.execute("DELETE FROM HA_CustomItem WHERE item_id=?", (iid,))
                else:
                    store.db.execute(
                        """INSERT OR REPLACE INTO HA_CustomItem
                           (item_id, en, ko, category, rarity, price, stack, tier, quests_json, aliases_json, note, source, updated_at)
                           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            prev_custom["item_id"],
                            prev_custom["en"],
                            prev_custom["ko"],
                            prev_custom["category"],
                            prev_custom["rarity"],
                            prev_custom["price"],
                            prev_custom["stack"],
                            prev_custom["tier"],
                            prev_custom["quests_json"],
                            prev_custom["aliases_json"],
                            prev_custom["note"],
                            prev_custom["source"],
                            prev_custom["updated_at"],
                        ),
                    )
                sync_catalog_objectives(store)
            store.invalidate_caches()

        elif st_type == "create_custom_build":
            bid = str(step.get("created_build_id") or "")
            prev_bid = str(step.get("prev_build_id") or "")
            if prev_bid:
                service.set_active_build(prev_bid)
            if bid:
                with store.db:
                    store.db.execute("DELETE FROM HA_UserBuild WHERE build_id=?", (bid,))
                    store.db.execute("DELETE FROM HA_BuildStep WHERE build_id=?", (bid,))
                    store.db.execute("DELETE FROM HA_Build WHERE build_id=? AND is_preset=0", (bid,))
            store.invalidate_caches()

        elif st_type == "set_active_build":
            prev_bid = str(step.get("prev_build_id") or "")
            if prev_bid:
                service.set_active_build(prev_bid)

        elif st_type == "set_professions":
            pid = int(step.get("profile_id") or store.active_profile_id)
            cur_pid = store.active_profile_id
            if cur_pid != pid:
                service.switch_profile(pid)
            prev_profs = step.get("prev_professions") or []
            if prev_profs:
                service.save_profession_entry({"professions": prev_profs})
            else:
                with store.db:
                    store.db.execute("DELETE FROM HA_professions WHERE profile_id=?", (pid,))
                    store.profiles.update(pid, primary_profession="", primary_prof_level=1, secondary_profession="", secondary_prof_level=1)
                store.invalidate_caches()
            if store.active_profile_id != cur_pid:
                service.switch_profile(cur_pid)

        elif st_type == "update_profile":
            store.profiles.update(
                int(step["profile_id"]),
                character_key=step["character_key"],
                character_level=int(step["character_level"]),
                mastery_points=int(step["mastery_points"]),
            )
            store.invalidate_caches()

        elif st_type == "switch_profile":
            prev_act = int(step["prev_active"])
            if any(p.profile_id == prev_act for p in store.profiles.list_profiles()):
                service.switch_profile(prev_act)

        elif st_type == "create_profile":
            prev_act = int(step["prev_active"])
            created_pid = int(step["created_pid"])
            all_p = store.profiles.list_profiles()
            if any(p.profile_id == prev_act for p in all_p):
                service.switch_profile(prev_act)
            if len(all_p) > 1 and created_pid != prev_act:
                with store.db:
                    store.db.execute("DELETE FROM HA_UserProfile WHERE profile_id=?", (created_pid,))
                store.invalidate_caches()

    with store.db:
        store.db.execute("UPDATE HA_AiActionLog SET undone=1 WHERE log_id=?", (target_log_id,))
    store.invalidate_caches()
    return {
        "ok": True,
        "undone_log_id": target_log_id,
        "summary": str(row["summary"]),
        "message": f"직전 AI 수정('{row['summary']}')을 이전 상태로 되돌렸습니다.",
    }
