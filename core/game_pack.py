"""Multi-game plugin pack contract (`GamePack`) and 1-click Preflight environment self-check."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import importlib.util
import os
from pathlib import Path
import platform
import sys
from typing import Any

from core.capture_backends import detect_capture_backends
from core.game_spec import GameSpec, get_active_game_spec, load_game_spec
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


@dataclass(frozen=True)
class PreflightCheckItem:
    key: str
    label: str
    status: str   # 'ok' | 'warn' | 'fail'
    detail: str
    action_hint: str = ""


def discover_game_packs(
    *,
    games_root: str | Path | None = None,
    include_templates: bool = False,
) -> list[GamePackInfo]:
    """Discover all declarative game packs under ``games/*/game_spec.json``."""
    root = Path(games_root) if games_root is not None else (resource_root() / "games")
    if not root.is_dir():
        return []
    active_id = get_active_game_spec().game_id
    packs: list[GamePackInfo] = []
    for spec_file in sorted(root.glob("*/game_spec.json")):
        folder = spec_file.parent.name
        is_tpl = folder.startswith("_")
        if is_tpl and not include_templates:
            continue
        try:
            spec = load_game_spec(spec_file)
        except Exception:
            continue
        meta = spec.metadata or {}
        packs.append(
            GamePackInfo(
                game_id=spec.game_id,
                display_name=spec.display_name,
                spec_path=str(spec_file),
                is_template=is_tpl,
                is_active=(spec.game_id == active_id),
                engine=str(meta.get("engine", "")),
                game_build=str(meta.get("game_build", "")),
                currency_symbol=spec.currency.base_unit_symbol,
                has_data_dir=(spec_file.parent / "data").is_dir(),
                capabilities={
                    "icon_first": spec.vision.icon_first.enabled,
                    "quests": bool(spec.quest_tags.tag_regex),
                    "maps": bool(meta.get("supports_maps", spec.game_id == "hunger")),
                    "growth": bool(meta.get("supports_growth", spec.game_id == "hunger")),
                    "weapon_locker": bool(meta.get("supports_weapon_locker", spec.game_id == "hunger")),
                },
            )
        )
    return packs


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

    # 2. OpenCV / NumPy availability
    has_cv2 = importlib.util.find_spec("cv2") is not None
    has_np = importlib.util.find_spec("numpy") is not None
    if has_cv2 and has_np:
        checks.append(
            PreflightCheckItem(
                key="opencv",
                label="OpenCV 비전 엔진 (vision_v2)",
                status="ok",
                detail="OpenCV + NumPy 사용 가능 (전체 슬롯 오버레이 · Icon-First 0.4ms 매칭 활성)",
            )
        )
    else:
        checks.append(
            PreflightCheckItem(
                key="opencv",
                label="OpenCV 비전 엔진 (vision_v2)",
                status="warn",
                detail="현재 환경에 opencv-python-headless 미설치 (경량 stdlib / 웹 관리 모드로 정상 동작)",
                action_hint="실시간 전체 슬롯 오버레이를 쓰려면 .venv에 opencv-python-headless와 numpy를 설치하세요.",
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
