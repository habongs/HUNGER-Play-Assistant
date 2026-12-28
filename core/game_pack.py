"""Multi-game plugin pack contract (`GamePack`) and 1-click Preflight environment self-check."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import importlib.util
import json
import os
from pathlib import Path
import platform
import sys
from typing import Any

from core.capture_backends import detect_capture_backends
from core.game_spec import GameSpec, get_active_game_spec, list_registered_games, load_game_spec
from core.native_ocr import detect_ocr_backends
from core.paths import is_frozen, resource_root


@dataclass(frozen=True)
class GamePackInfo:
    """Metadata describing a discovered game pack under ``games/<game_id>/``."""

    game_id: str
    display_name: str
    spec_path: str
    is_template: bool
    is_active: bool
    engine: str
    game_build: str
    currency_symbol: str
    has_data_dir: bool
    capabilities: dict[str, bool]
    genre: str = "extraction"
    anti_cheat_name: str = ""
    risk_level: str = "moderate"
    overlay_policy: str = "allowed_opt_in"
    policy_version: str = "2026.12-v1"
    safety_summary_ko: str = ""
    safety_warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class PreflightCheckItem:
    key: str
    label: str
    status: str   # 'ok' | 'warn' | 'fail'
    detail: str
    action_hint: str = ""


DEFAULT_PORT = 39421
LEGACY_DEFAULT_PORT = 4173
VALID_UI_LANGUAGES: tuple[str, ...] = ("ko", "en", "zh", "ja")


def normalize_ui_language(raw: str | None) -> str:
    low = str(raw or "").strip().lower()
    if low == "en" or low.startswith(("en-", "en_")):
        return "en"
    if low == "zh" or low.startswith(("zh-", "zh_")):
        return "zh"
    if low in ("ja", "jp") or low.startswith(("ja-", "ja_")):
        return "ja"
    return "ko"


@dataclass(frozen=True)
class LauncherConfig:
    """Persistent user preferences for zero-arg `PlayAssistant.exe` startup & Safety Hub."""

    active_game_id: str = "hunger"
    port: int = DEFAULT_PORT
    ui_language: str = "ko"
    start_minimized_to_tray: bool = False
    skip_hub_on_startup: bool = False
    acknowledged_policies: dict[str, str] = field(default_factory=dict)


def default_launcher_config_path() -> Path:
    base = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "PlayAssistant"
    return base / "launcher_config.json"


def load_launcher_config(config_path: str | Path | None = None) -> LauncherConfig:
    path = Path(config_path) if config_path is not None else default_launcher_config_path()
    if not path.is_file():
        return LauncherConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return LauncherConfig()
        gid = str(raw.get("active_game_id") or "hunger").strip().lower()
        registered = set(list_registered_games())
        if registered and gid not in registered:
            gid = "hunger" if "hunger" in registered else sorted(registered)[0]
        raw_port = int(raw.get("port") or DEFAULT_PORT)
        port = DEFAULT_PORT if raw_port == LEGACY_DEFAULT_PORT else raw_port
        if not 1 <= port <= 65535:
            port = DEFAULT_PORT
        ui_lang = normalize_ui_language(raw.get("ui_language"))
        tray = bool(raw.get("start_minimized_to_tray", False))
        skip_hub = bool(raw.get("skip_hub_on_startup", False))
        raw_ack = raw.get("acknowledged_policies")
        ack = (
            {str(k).strip().lower(): str(v).strip() for k, v in raw_ack.items() if str(k).strip() and str(v).strip()}
            if isinstance(raw_ack, dict)
            else {}
        )
        return LauncherConfig(
            active_game_id=gid,
            port=port,
            ui_language=ui_lang,
            start_minimized_to_tray=tray,
            skip_hub_on_startup=skip_hub,
            acknowledged_policies=ack,
        )
    except Exception:
        return LauncherConfig()


def save_launcher_config(
    *,
    active_game_id: str | None = None,
    port: int | None = None,
    ui_language: str | None = None,
    start_minimized_to_tray: bool | None = None,
    skip_hub_on_startup: bool | None = None,
    acknowledged_policies: dict[str, str] | None = None,
    config_path: str | Path | None = None,
) -> LauncherConfig:
    path = Path(config_path) if config_path is not None else default_launcher_config_path()
    cur = load_launcher_config(path)
    registered = set(list_registered_games())

    next_gid = cur.active_game_id
    if active_game_id is not None:
        cand = str(active_game_id).strip().lower()
        if registered and cand not in registered:
            raise ValueError(f"등록되지 않은 게임 팩입니다: {active_game_id}")
        next_gid = cand

    next_port = cur.port
    if port is not None:
        p_int = int(port)
        if not 1 <= p_int <= 65535:
            raise ValueError("포트 번호는 1~65535 사이여야 합니다.")
        next_port = p_int

    next_lang = cur.ui_language if ui_language is None else normalize_ui_language(ui_language)
    next_tray = cur.start_minimized_to_tray if start_minimized_to_tray is None else bool(start_minimized_to_tray)
    next_skip = cur.skip_hub_on_startup if skip_hub_on_startup is None else bool(skip_hub_on_startup)
    next_ack = dict(cur.acknowledged_policies)
    if acknowledged_policies is not None:
        for k, v in acknowledged_policies.items():
            ck, cv = str(k).strip().lower(), str(v).strip()
            if ck and cv:
                next_ack[ck] = cv

    updated = LauncherConfig(
        active_game_id=next_gid,
        port=next_port,
        ui_language=next_lang,
        start_minimized_to_tray=next_tray,
        skip_hub_on_startup=next_skip,
        acknowledged_policies=next_ack,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(updated), ensure_ascii=False, indent=2), encoding="utf-8")
    return updated


def discover_game_packs(
    *,
    games_root: str | Path | None = None,
    include_templates: bool = False,
) -> list[GamePackInfo]:
    """Discover all declarative game packs under ``games/*/game_spec.json`` (disk + encrypted vault)."""
    from core.asset_vault import get_vault_json, list_vault_keys
    from core.game_spec import game_spec_from_dict

    active_id = get_active_game_spec().game_id
    packs_by_id: dict[str, GamePackInfo] = {}

    def _record_spec(spec: GameSpec, spec_path_str: str, is_tpl: bool, has_data: bool) -> None:
        meta = spec.metadata or {}
        packs_by_id[spec.game_id] = GamePackInfo(
            game_id=spec.game_id,
            display_name=spec.display_name,
            spec_path=spec_path_str,
            is_template=is_tpl,
            is_active=(spec.game_id == active_id),
            engine=str(meta.get("engine", "")),
            game_build=str(meta.get("game_build", "")),
            currency_symbol=spec.currency.base_unit_symbol,
            has_data_dir=has_data,
            capabilities={
                "icon_first": spec.vision.icon_first.enabled and spec.safety.overlay_policy != "second_screen_only",
                "in_game_overlay": spec.safety.overlay_policy != "second_screen_only",
                "quests": bool(spec.quest_tags.tag_regex),
                "maps": bool(meta.get("supports_maps", spec.game_id == "hunger")),
                "growth": bool(meta.get("supports_growth", spec.game_id == "hunger")),
                "weapon_locker": bool(meta.get("supports_weapon_locker", spec.game_id == "hunger")),
            },
            genre=spec.safety.genre,
            anti_cheat_name=spec.safety.anti_cheat_name,
            risk_level=spec.safety.risk_level,
            overlay_policy=spec.safety.overlay_policy,
            policy_version=spec.safety.policy_version,
            safety_summary_ko=spec.safety.summary_ko,
            safety_warnings=spec.safety.bullet_warnings,
        )

    if games_root is None:
        vault_keys = list_vault_keys("games")
        for vkey in vault_keys:
            parts = vkey.split("/")
            if len(parts) == 3 and parts[0] == "games" and parts[2] == "game_spec.json":
                folder = parts[1]
                is_tpl = folder.startswith("_")
                if is_tpl and not include_templates:
                    continue
                try:
                    raw = get_vault_json(vkey)
                    if isinstance(raw, dict):
                        sp = game_spec_from_dict(raw)
                        has_data = any(k.startswith(f"games/{folder}/data/") for k in vault_keys)
                        _record_spec(sp, f"vault://{vkey}", is_tpl, has_data)
                except Exception:
                    continue

    root = Path(games_root) if games_root is not None else (resource_root() / "games")
    if root.is_dir():
        for spec_file in sorted(root.glob("*/game_spec.json")):
            folder = spec_file.parent.name
            is_tpl = folder.startswith("_")
            if is_tpl and not include_templates:
                continue
            try:
                spec = load_game_spec(spec_file)
            except Exception:
                continue
            if spec.game_id not in packs_by_id:
                _record_spec(spec, str(spec_file), is_tpl, (spec_file.parent / "data").is_dir())

    return [packs_by_id[k] for k in sorted(packs_by_id.keys())]


def run_preflight_check(store, spec: GameSpec | None = None) -> dict[str, Any]:
    """Run a fast (< 50 ms) local environment self-check for EXE / Web UI onboarding."""
    active = spec or get_active_game_spec()
    checks: list[PreflightCheckItem] = []

    # 1. Runtime & packaging mode
    py_ver = platform.python_version()
    mode_label = "패키징 EXE 모드" if is_frozen() else f"Python {py_ver} 소스 모드"
    checks.append(
        PreflightCheckItem(
            key="runtime",
            label="실행 런타임",
            status="ok",
            detail=f"{mode_label} · OS {platform.system()} {platform.release()}",
        )
    )

    # 2. Custom Zero-OpenCV Lightweight SIMD Vision Engine (core/vision_ops.py)
    from core.vision_ops import BACKEND_NAME, HAS_NATIVE_VISION

    if HAS_NATIVE_VISION:
        checks.append(
            PreflightCheckItem(
                key="opencv",
                label="자체 경량 SIMD 비전 엔진 (Zero-OpenCV)",
                status="ok",
                detail=f"자체 엔진({BACKEND_NAME}: NumPy+Pillow SIMD) 활성 · OpenCV 90MB 의존성 불필요 · 전체 슬롯 오버레이 지원",
            )
        )
    else:
        checks.append(
            PreflightCheckItem(
                key="opencv",
                label="자체 경량 SIMD 비전 엔진 (Zero-OpenCV)",
                status="warn",
                detail="현재 환경에 numpy 또는 Pillow가 설치되어 있지 않습니다 (경량 stdlib / 웹 관리 모드로 정상 동작)",
                action_hint="실시간 전체 슬롯 오버레이를 쓰려면 numpy와 pillow를 설치하세요.",
            )
        )

    # 3. SQLite DB & Catalog status
    try:
        total_items = int(store.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0])
        has_loc = bool(store.get("loc_hash", ""))
        if total_items > 0:
            checks.append(
                PreflightCheckItem(
                    key="catalog",
                    label="아이템 DB & 번역 매핑",
                    status="ok" if has_loc else "warn",
                    detail=f"활성 아이템 {total_items}종" + (" · 한글패치 매핑됨" if has_loc else " · 한글패치 미연결(기본명 표시)"),
                    action_hint="" if has_loc else "고급 관리창 [데이터 관리 → 한글패치 가져오기]로 인게임 번역명을 연결하세요.",
                )
            )
        else:
            checks.append(
                PreflightCheckItem(
                    key="catalog",
                    label="아이템 DB & 번역 매핑",
                    status="warn",
                    detail="아직 아이템 DB가 비어 있습니다.",
                    action_hint="고급 관리창 [데이터 관리 → 아이템 DB 가져오기]로 초기 아이템 목록을 불러오세요.",
                )
            )
    except Exception as exc:
        checks.append(
            PreflightCheckItem(
                key="catalog",
                label="아이템 DB & 번역 매핑",
                status="fail",
                detail=f"DB 조회 오류: {exc}",
            )
        )

    # 4. Learned icon templates count
    try:
        import json as _json

        sq_raw = store.get("vision_v2.templates.v1", "")
        wide_raw = store.get("vision_v2.wide_templates.v1", "")
        sq_cnt = len(_json.loads(sq_raw)) if sq_raw else 0
        wide_cnt = len(_json.loads(wide_raw)) if wide_raw else 0
        checks.append(
            PreflightCheckItem(
                key="templates",
                label="학습된 로컬 아이콘 템플릿",
                status="ok" if (sq_cnt + wide_cnt) > 0 else "warn",
                detail=f"일반 슬롯 {sq_cnt}종 · 무기 보관함 {wide_cnt}종 (Icon-First 자동 학습 활성)",
                action_hint="" if (sq_cnt + wide_cnt) > 0 else "인게임 창고/가방에서 아이템 위에 마우스를 올리면 자동으로 1회 학습됩니다.",
            )
        )
    except Exception:
        pass

    # 5. OCR & Capture backend acceleration status
    ocr_info = detect_ocr_backends()
    cap_info = detect_capture_backends()
    checks.append(
        PreflightCheckItem(
            key="ocr_capture",
            label="OCR · 캡처 백엔드 가속",
            status="ok",
            detail=f"OCR: {ocr_info['primary']} · 캡처: {cap_info['primary']}",
            action_hint=ocr_info["install_hint"],
        )
    )

    # 6. Multi-game pack status
    packs = discover_game_packs(include_templates=False)
    checks.append(
        PreflightCheckItem(
            key="game_packs",
            label="게임 팩 프레임워크",
            status="ok",
            detail=f"활성 게임: {active.display_name} ({active.game_id}) · 등록된 게임 팩 {len(packs)}개",
        )
    )

    overall = "fail" if any(c.status == "fail" for c in checks) else ("warn" if any(c.status == "warn" for c in checks) else "ok")
    return {
        "overall": overall,
        "game_id": active.game_id,
        "is_frozen_exe": is_frozen(),
        "checks": [asdict(c) for c in checks],
    }
