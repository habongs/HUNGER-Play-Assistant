"""Multi-game Anti-Cheat Safety Disclosure Gate & Lazy Game-Pack Hub logic (`v2.0.0`).

Implements a lightweight, zero-bloat Launch Hub model:
  1. Only ONE selected `GameSpec` + SQLite DB is active in memory at runtime (0% overhead
     from inactive game packs).
  2. Before using a game pack for the first time (or when its `policy_version` updates),
     the user sees an objective, game-specific Anti-Cheat risk & scope disclosure and
     must explicitly acknowledge it.
  3. Users can opt into `skip_hub_on_startup=True` ("다음부터 이 게임으로 바로 시작") so
     daily play has zero extra clicks, while keeping a 1-click Hub switcher in the UI/Tray.
  4. Enforces `overlay_policy == "second_screen_only"` for kernel-AC shooters (e.g. CoD /
     RICOCHET), automatically blocking in-game screen capture & topmost overlays.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from core.game_pack import discover_game_packs, load_launcher_config, save_launcher_config
from core.game_spec import GameSpec, get_active_game_spec, get_game_spec


def is_overlay_permitted(spec: GameSpec | None = None) -> bool:
    """Return True if the active game pack allows opt-in in-game overlay/screen capture."""
    active = spec or get_active_game_spec()
    return active.safety.overlay_policy != "second_screen_only"


def evaluate_hub_state(
    *,
    active_spec: GameSpec | None = None,
    config_path: str | Path | None = None,
    games_root: str | Path | None = None,
) -> dict[str, Any]:
    """Compute full Multi-Game Hub payload including per-game safety acknowledgment status."""
    spec = active_spec or get_active_game_spec()
    cfg = load_launcher_config(config_path)
    packs = discover_game_packs(games_root=games_root, include_templates=False)

    cards: list[dict[str, Any]] = []
    active_acknowledged = False

    for p in packs:
        ack_ver = cfg.acknowledged_policies.get(p.game_id, "")
        is_ack = (ack_ver == p.policy_version)
        if p.game_id == spec.game_id:
            active_acknowledged = is_ack
        d = asdict(p)
        d["safety_warnings"] = list(p.safety_warnings)
        d["acknowledged"] = is_ack
        d["acknowledged_version"] = ack_ver
        d["is_next_default"] = (p.game_id == cfg.active_game_id)
        cards.append(d)

    # Show the Safety & Game Hub automatically if:
    #   - The currently active game's safety disclosure version has NOT been acknowledged yet, OR
    #   - The user left `skip_hub_on_startup=False` (wants the Game Selector Hub on launch)
    must_show_hub = (not active_acknowledged) or (not cfg.skip_hub_on_startup)

    return {
        "active_game_id": spec.game_id,
        "active_display_name": spec.display_name,
        "overlay_permitted": is_overlay_permitted(spec),
        "active_acknowledged": active_acknowledged,
        "must_show_hub": must_show_hub,
        "launcher_config": asdict(cfg),
        "core_guarantees_ko": [
            "게임 메모리 읽기/쓰기 · DLL 인젝션 · 패킷 감청 · 게임 파일 변조 0%",
            "자동 마우스/키보드 입력(매크로) · 저수준 입력 훅(WH_KEYBOARD_LL/WH_MOUSE_LL) 0%",
            "전투 보조(에임·패링 타이밍·적 위치/발소리 시각화·피해량 계산기) 영구 제외",
            "선택한 단 1개 게임의 JSON 스펙과 로컬 DB만 메모리에 로드 (비활성 게임 오버헤드 0%)",
        ],
        "games": cards,
    }


def acknowledge_game_safety(
    *,
    game_id: str,
    accepted_risk: bool,
    skip_hub_on_startup: bool = True,
    start_minimized_to_tray: bool | None = None,
    config_path: str | Path | None = None,
) -> dict[str, Any]:
    """Record explicit user acknowledgment of a game pack's anti-cheat risk disclosure."""
    if not accepted_risk:
        raise ValueError("안티치트 및 서드파티 도구 사용 유의사항에 동의해야 계속할 수 있습니다.")
    clean_gid = (game_id or "").strip().lower()
    target_spec = get_game_spec(clean_gid)

    cfg = save_launcher_config(
        active_game_id=target_spec.game_id,
        skip_hub_on_startup=bool(skip_hub_on_startup),
        start_minimized_to_tray=start_minimized_to_tray,
        acknowledged_policies={target_spec.game_id: target_spec.safety.policy_version},
        config_path=config_path,
    )
    active_spec = get_active_game_spec()
    return {
        "ok": True,
        "selected_game_id": target_spec.game_id,
        "acknowledged_version": target_spec.safety.policy_version,
        "requires_restart": target_spec.game_id != active_spec.game_id,
        "overlay_permitted": is_overlay_permitted(target_spec),
        "launcher_config": asdict(cfg),
        "hub": evaluate_hub_state(active_spec=active_spec, config_path=config_path),
    }
