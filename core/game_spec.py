"""Game-agnostic core specification models and registry.

All game-specific pixel ratios, window matching rules, currency formatting,
icon exclusion masks, landmark patterns, and quest-tag grammars live in
declarative GameSpec instances (e.g. ``games/hunger/game_spec.json``) rather
than being hardcoded inside vision or domain functions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class WindowMatchSpec:
    """Rules used to auto-detect a game window without touching process memory."""

    title_regex: str
    window_classes: tuple[str, ...] = ()
    min_client_width: int = 455
    min_client_height: int = 90
    switch_prompt: str = "대상 게임 창으로 전환하세요. 자동 선택이 안 되면 목록에서 직접 선택하세요."


@dataclass(frozen=True)
class CurrencyTierSpec:
    """Declarative multi-denomination tier (e.g. gold=10000, silver=100, copper=1) with coin color."""

    id: str
    divisor: int
    color_hex: str = ""
    symbols: tuple[tuple[str, str], ...] = ()

    def symbol_for_lang(self, lang: str = "ko", fallback: str = "") -> str:
        norm = str(lang or "ko").strip().lower()[:2] or "ko"
        sym_map = dict(self.symbols)
        return sym_map.get(norm) or sym_map.get("ko") or sym_map.get("en") or fallback

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "divisor": self.divisor,
            "color_hex": self.color_hex,
            "symbols": dict(self.symbols),
        }


@dataclass(frozen=True)
class CurrencySpec:
    """Currency display and unit-conversion specification."""

    base_unit_name: str = "copper"
    base_unit_symbol: str = "동"
    display_template: str = "{amount:,}{symbol}"
    sub_units: tuple[tuple[str, int], ...] = ()  # e.g. (("gold", 10000), ("silver", 100), ("copper", 1))
    tiered_display: bool = False
    tiers: tuple[CurrencyTierSpec, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "base_unit_name": self.base_unit_name,
            "base_unit_symbol": self.base_unit_symbol,
            "tiered_display": self.tiered_display,
            "tiers": [t.to_dict() for t in self.tiers],
        }


@dataclass(frozen=True)
class CaptureBoundsSpec:
    """Relative pixel reach around the mouse cursor for bounded hover capture."""

    reach_x: int = 620
    above_y: int = 410
    below_y: int = 100
    retry_reach_x: int = 850
    retry_above_y: int = 720
    retry_below_y: int = 100


@dataclass(frozen=True)
class RegionCropSpec:
    """Declarative fractional crop box for locating a UI inventory column/region."""

    name: str
    min_width: int
    max_width: int
    min_height: int
    max_height: int
    x_ratio: float
    x_offset: int
    y_ratio: float
    y_offset: int
    right_ratio: float | None = None
    right_extra_px: int = 0
    bottom_ratio: float = 1.0
    bottom_extra_px: int = 0


@dataclass(frozen=True)
class MaskRect:
    """Normalized [x0, y0, x1, y1] rectangle in 0.0..1.0 coordinates."""

    x0: float
    y0: float
    x1: float
    y1: float
    label: str = ""


@dataclass(frozen=True)
class IconMaskSpec:
    """Slot icon masking specification excluding borders and dynamic UI badges."""

    border_margin_ratio: float = 0.125
    min_border_px: int = 4
    exclude_rects: tuple[MaskRect, ...] = ()


@dataclass(frozen=True)
class HighlightColorSpec:
    """BGR range for locating the hovered/highlighted inventory slot."""

    bgr_low: tuple[int, int, int] = (65, 130, 115)
    bgr_high: tuple[int, int, int] = (255, 255, 255)
    side_hit_ratio: float = 0.58


@dataclass(frozen=True)
class LandmarkSpec:
    """Declarative synthetic mosaic template for anchoring UI inventory regions."""

    name: str = "inventory_header"
    base_size: int = 28
    grid_rows: int = 3
    grid_cols: int = 3
    tile_step: int = 9
    tile_size: int = 8
    tile_offset: int = 1
    bg_value: float = 15.0
    dark_value: float = 45.0
    bright_value: float = 225.0
    bright_tiles: tuple[tuple[int, int], ...] = ()
    min_match_score: float = 0.62
    coarse_threshold: float = 0.50
    left_side_max_x_ratio: float = 0.25


@dataclass(frozen=True)
class QtyRegionSpec:
    """Normalized region inside a canonical slot used to fingerprint quantity text."""

    canonical_h: int = 80
    wide_canonical_w: int = 164
    wide_aspect_threshold: float = 1.4
    top_px: int = 56
    bottom_px: int = 76
    right_inset_start: int = 36
    right_inset_end: int = 4
    grid_rows: int = 4
    grid_cols: int = 4
    ink_min_channel: int = 115


@dataclass(frozen=True)
class IconFirstSpec:
    """Policy controlling when OpenCV icon matching may safely skip tooltip OCR."""

    enabled: bool = True
    min_ncc: float = 0.88
    min_margin: float = 0.06
    require_square_slot: bool = True
    always_ocr_categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class VisionGridSpec:
    """Complete resolution-adaptive vision geometry and detection parameters."""

    reference_width: int = 1920
    reference_pitch: int = 84
    reference_slot_size: int = 80
    canonical_slot_size: int = 80
    template_size: int = 36
    wide_slot_multiplier: int = 2
    min_scaled_slot_h: int = 36
    max_scaled_slot_h: int = 160
    min_ncc: float = 0.84
    min_margin: float = 0.045
    max_color_diff: float = 19.0
    hybrid_top_k: int = 12
    capture: CaptureBoundsSpec = field(default_factory=CaptureBoundsSpec)
    region_crops: dict[str, RegionCropSpec] = field(default_factory=dict)
    highlight: HighlightColorSpec = field(default_factory=HighlightColorSpec)
    icon_mask: IconMaskSpec = field(default_factory=IconMaskSpec)
    landmark: LandmarkSpec = field(default_factory=LandmarkSpec)
    qty_region: QtyRegionSpec = field(default_factory=QtyRegionSpec)
    icon_first: IconFirstSpec = field(default_factory=IconFirstSpec)

    @property
    def reference_gutter(self) -> int:
        return max(1, self.reference_pitch - self.reference_slot_size)

    @property
    def reference_wide_width(self) -> int:
        return self.reference_slot_size * self.wide_slot_multiplier + self.reference_gutter


@dataclass(frozen=True)
class QuestTagRuleSpec:
    """Grammar for parsing catalog quest tags into structured quest metadata."""

    tag_regex: str
    giver_separator: str = " · "
    cadence_to_cycle: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RecommendationSpec:
    """Default valuation thresholds, status labels, and color semantics."""

    default_high_price: int = 1_000
    colors: dict[str, str] = field(default_factory=dict)
    legend: dict[str, str] = field(default_factory=dict)
    status_labels: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SafetyProfileSpec:
    """Declarative anti-cheat risk disclosure & permitted companion mode per game pack."""

    anti_cheat_name: str = "Third-Party Anti-Cheat"
    genre: str = "extraction"  # 'extraction' | 'tactical_fps' | 'rpg'
    risk_level: str = "moderate"  # 'low_moderate' | 'moderate' | 'strict_second_screen'
    overlay_policy: str = "allowed_opt_in"  # 'allowed_opt_in' | 'second_screen_only'
    policy_version: str = "2026.12-v1"
    summary_ko: str = (
        "본 도구는 게임 메모리·DLL·패킷·파일·입력 자동화(매크로)에 일절 개입하지 않는 비전투 정보 보조 도구입니다. "
        "다만 외부 화면 캡처/오버레이 사용에 대한 최종 약관(EULA) 해석 및 계정 책임은 사용자 본인에게 있습니다."
    )
    bullet_warnings: tuple[str, ...] = (
        "전투 보조(에임·패링·발소리 시각화·적 식별) 기능은 영구 제외되어 있습니다.",
        "프레임 보호와 안전을 위해 보조 모니터(듀얼 모니터 웹 대시보드) 활용을 권장합니다.",
    )


@dataclass(frozen=True)
class TraderRepRankSpec:
    """Declarative reputation rank tier (e.g. Rank 1..5 -> x1.00..x1.20 sell price)."""

    rank: int
    roman: str = "I"
    sell_multiplier: float = 1.0
    names: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TraderDefSpec:
    """Declarative merchant definition for per-trader reputation payout modeling."""

    id: str
    names: dict[str, str] = field(default_factory=dict)
    roles: dict[str, str] = field(default_factory=dict)
    specialty_categories: tuple[str, ...] = ()
    accepted_categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class TraderSystemSpec:
    """Declarative trader roster, reputation ranks, and cycle roll variance."""

    roster: tuple[TraderDefSpec, ...] = ()
    reputation_ranks: tuple[TraderRepRankSpec, ...] = ()
    vendor_cycle_roll_range: tuple[float, float] = (1.0, 1.0)


@dataclass(frozen=True)
class GameSpec:
    """Top-level declarative specification for any supported game."""

    game_id: str
    display_name: str
    app_title_prefix: str
    storage_dir_name: str
    db_filename: str
    window: WindowMatchSpec
    currency: CurrencySpec
    vision: VisionGridSpec
    quest_tags: QuestTagRuleSpec
    recommendation: RecommendationSpec
    safety: SafetyProfileSpec = field(default_factory=SafetyProfileSpec)
    traders: TraderSystemSpec = field(default_factory=TraderSystemSpec)
    metadata: dict[str, Any] = field(default_factory=dict)


def _tuple3(values: list[int] | tuple[int, int, int]) -> tuple[int, int, int]:
    if len(values) != 3:
        raise ValueError(f"Expected 3-channel color tuple, got {values!r}")
    return (int(values[0]), int(values[1]), int(values[2]))


def game_spec_from_dict(data: dict[str, Any]) -> GameSpec:
    """Build an immutable GameSpec from a JSON-compatible dictionary."""
    win_d = data.get("window", {})
    window = WindowMatchSpec(
        title_regex=str(win_d["title_regex"]),
        window_classes=tuple(str(c) for c in win_d.get("window_classes", ())),
        min_client_width=int(win_d.get("min_client_width", 455)),
        min_client_height=int(win_d.get("min_client_height", 90)),
        switch_prompt=str(win_d.get("switch_prompt", WindowMatchSpec.switch_prompt)),
    )

    cur_d = data.get("currency", {})
    sub_units = tuple((str(name), int(mult)) for name, mult in cur_d.get("sub_units", ()))
    raw_tiers = cur_d.get("tiers", ()) or ()
    tiers = tuple(
        CurrencyTierSpec(
            id=str(t.get("id", "")),
            divisor=int(t.get("divisor", 1)),
            color_hex=str(t.get("color_hex", "")),
            symbols=tuple((str(k), str(v)) for k, v in (t.get("symbols") or {}).items()),
        )
        for t in raw_tiers
        if isinstance(t, dict) and int(t.get("divisor", 0)) > 0
    )
    currency = CurrencySpec(
        base_unit_name=str(cur_d.get("base_unit_name", "copper")),
        base_unit_symbol=str(cur_d.get("base_unit_symbol", "")),
        display_template=str(cur_d.get("display_template", "{amount:,}{symbol}")),
        sub_units=sub_units,
        tiered_display=bool(cur_d.get("tiered_display", False)),
        tiers=tiers,
    )

    vis_d = data.get("vision", {})
    cap_d = vis_d.get("capture", {})
    capture = CaptureBoundsSpec(
        reach_x=int(cap_d.get("reach_x", 620)),
        above_y=int(cap_d.get("above_y", 410)),
        below_y=int(cap_d.get("below_y", 100)),
        retry_reach_x=int(cap_d.get("retry_reach_x", 850)),
        retry_above_y=int(cap_d.get("retry_above_y", 720)),
        retry_below_y=int(cap_d.get("retry_below_y", 100)),
    )

    region_crops: dict[str, RegionCropSpec] = {}
    for key, rc in vis_d.get("region_crops", {}).items():
        region_crops[str(key)] = RegionCropSpec(
            name=str(key),
            min_width=int(rc.get("min_width", 0)),
            max_width=int(rc.get("max_width", 99999)),
            min_height=int(rc.get("min_height", 0)),
            max_height=int(rc.get("max_height", 99999)),
            x_ratio=float(rc.get("x_ratio", 0.0)),
            x_offset=int(rc.get("x_offset", 0)),
            y_ratio=float(rc.get("y_ratio", 0.0)),
            y_offset=int(rc.get("y_offset", 0)),
            right_ratio=(float(rc["right_ratio"]) if rc.get("right_ratio") is not None else None),
            right_extra_px=int(rc.get("right_extra_px", 0)),
            bottom_ratio=float(rc.get("bottom_ratio", 1.0)),
            bottom_extra_px=int(rc.get("bottom_extra_px", 0)),
        )

    hl_d = vis_d.get("highlight", {})
    highlight = HighlightColorSpec(
        bgr_low=_tuple3(hl_d.get("bgr_low", (65, 130, 115))),
        bgr_high=_tuple3(hl_d.get("bgr_high", (255, 255, 255))),
        side_hit_ratio=float(hl_d.get("side_hit_ratio", 0.58)),
    )

    mask_d = vis_d.get("icon_mask", {})
    exclude_rects = tuple(
        MaskRect(
            x0=float(r["x0"]),
            y0=float(r["y0"]),
            x1=float(r["x1"]),
            y1=float(r["y1"]),
            label=str(r.get("label", "")),
        )
        for r in mask_d.get("exclude_rects", ())
    )
    icon_mask = IconMaskSpec(
        border_margin_ratio=float(mask_d.get("border_margin_ratio", 0.125)),
        min_border_px=int(mask_d.get("min_border_px", 4)),
        exclude_rects=exclude_rects,
    )

    lm_d = vis_d.get("landmark", {})
    landmark = LandmarkSpec(
        name=str(lm_d.get("name", "inventory_header")),
        base_size=int(lm_d.get("base_size", 28)),
        grid_rows=int(lm_d.get("grid_rows", 3)),
        grid_cols=int(lm_d.get("grid_cols", 3)),
        tile_step=int(lm_d.get("tile_step", 9)),
        tile_size=int(lm_d.get("tile_size", 8)),
        tile_offset=int(lm_d.get("tile_offset", 1)),
        bg_value=float(lm_d.get("bg_value", 15.0)),
        dark_value=float(lm_d.get("dark_value", 45.0)),
        bright_value=float(lm_d.get("bright_value", 225.0)),
        bright_tiles=tuple((int(t[0]), int(t[1])) for t in lm_d.get("bright_tiles", ())),
        min_match_score=float(lm_d.get("min_match_score", 0.62)),
        coarse_threshold=float(lm_d.get("coarse_threshold", 0.50)),
        left_side_max_x_ratio=float(lm_d.get("left_side_max_x_ratio", 0.25)),
    )

    qty_d = vis_d.get("qty_region", {})
    qty_region = QtyRegionSpec(
        canonical_h=int(qty_d.get("canonical_h", 80)),
        wide_canonical_w=int(qty_d.get("wide_canonical_w", 164)),
        wide_aspect_threshold=float(qty_d.get("wide_aspect_threshold", 1.4)),
        top_px=int(qty_d.get("top_px", 56)),
        bottom_px=int(qty_d.get("bottom_px", 76)),
        right_inset_start=int(qty_d.get("right_inset_start", 36)),
        right_inset_end=int(qty_d.get("right_inset_end", 4)),
        grid_rows=int(qty_d.get("grid_rows", 4)),
        grid_cols=int(qty_d.get("grid_cols", 4)),
        ink_min_channel=int(qty_d.get("ink_min_channel", 115)),
    )

    if_d = vis_d.get("icon_first", {})
    icon_first = IconFirstSpec(
        enabled=bool(if_d.get("enabled", True)),
        min_ncc=float(if_d.get("min_ncc", 0.88)),
        min_margin=float(if_d.get("min_margin", 0.06)),
        require_square_slot=bool(if_d.get("require_square_slot", True)),
        always_ocr_categories=tuple(str(c) for c in if_d.get("always_ocr_categories", ())),
    )

    vision = VisionGridSpec(
        reference_width=int(vis_d.get("reference_width", 1920)),
        reference_pitch=int(vis_d.get("reference_pitch", 84)),
        reference_slot_size=int(vis_d.get("reference_slot_size", 80)),
        canonical_slot_size=int(vis_d.get("canonical_slot_size", 80)),
        template_size=int(vis_d.get("template_size", 36)),
        wide_slot_multiplier=int(vis_d.get("wide_slot_multiplier", 2)),
        min_scaled_slot_h=int(vis_d.get("min_scaled_slot_h", 36)),
        max_scaled_slot_h=int(vis_d.get("max_scaled_slot_h", 160)),
        min_ncc=float(vis_d.get("min_ncc", 0.84)),
        min_margin=float(vis_d.get("min_margin", 0.045)),
        max_color_diff=float(vis_d.get("max_color_diff", 19.0)),
        hybrid_top_k=int(vis_d.get("hybrid_top_k", 12)),
        capture=capture,
        region_crops=region_crops,
        highlight=highlight,
        icon_mask=icon_mask,
        landmark=landmark,
        qty_region=qty_region,
        icon_first=icon_first,
    )

    qt_d = data.get("quest_tags", {})
    quest_tags = QuestTagRuleSpec(
        tag_regex=str(qt_d.get("tag_regex", r"^\[([^\]]+)\]\s*(.+?)(?:\s+×\s*(\d+))?$")),
        giver_separator=str(qt_d.get("giver_separator", " · ")),
        cadence_to_cycle={str(k): str(v) for k, v in qt_d.get("cadence_to_cycle", {}).items()},
    )

    rec_d = data.get("recommendation", {})
    recommendation = RecommendationSpec(
        default_high_price=int(rec_d.get("default_high_price", 1_000)),
        colors={str(k): str(v) for k, v in rec_d.get("colors", {}).items()},
        legend={str(k): str(v) for k, v in rec_d.get("legend", {}).items()},
        status_labels={str(k): str(v) for k, v in rec_d.get("status_labels", {}).items()},
    )

    saf_d = data.get("safety", {})
    raw_bullets = saf_d.get("bullet_warnings")
    bullets = (
        tuple(str(b) for b in raw_bullets)
        if isinstance(raw_bullets, (list, tuple)) and raw_bullets
        else SafetyProfileSpec.bullet_warnings
    )
    safety = SafetyProfileSpec(
        anti_cheat_name=str(saf_d.get("anti_cheat_name", SafetyProfileSpec.anti_cheat_name)),
        genre=str(saf_d.get("genre", SafetyProfileSpec.genre)),
        risk_level=str(saf_d.get("risk_level", SafetyProfileSpec.risk_level)),
        overlay_policy=str(saf_d.get("overlay_policy", SafetyProfileSpec.overlay_policy)),
        policy_version=str(saf_d.get("policy_version", SafetyProfileSpec.policy_version)),
        summary_ko=str(saf_d.get("summary_ko", SafetyProfileSpec.summary_ko)),
        bullet_warnings=bullets,
    )

    tr_d = data.get("traders", {}) or {}
    raw_ranks = tr_d.get("reputation_ranks") or ()
    rep_ranks = tuple(
        TraderRepRankSpec(
            rank=int(r.get("rank", 1)),
            roman=str(r.get("roman", "I")),
            sell_multiplier=float(r.get("sell_multiplier", 1.0)),
            names={str(k): str(v) for k, v in (r.get("names") or {}).items()},
        )
        for r in raw_ranks
        if isinstance(r, dict)
    )
    raw_roster = tr_d.get("roster") or ()
    roster = tuple(
        TraderDefSpec(
            id=str(t.get("id", "")),
            names={str(k): str(v) for k, v in (t.get("names") or {}).items()},
            roles={str(k): str(v) for k, v in (t.get("roles") or {}).items()},
            specialty_categories=tuple(str(c) for c in (t.get("specialty_categories") or ())),
            accepted_categories=tuple(str(c) for c in (t.get("accepted_categories") or ())),
        )
        for t in raw_roster
        if isinstance(t, dict) and str(t.get("id", "")).strip()
    )
    raw_roll = tr_d.get("vendor_cycle_roll_range")
    roll_range = (
        (float(raw_roll[0]), float(raw_roll[1]))
        if isinstance(raw_roll, (list, tuple)) and len(raw_roll) >= 2
        else (1.0, 1.0)
    )
    traders = TraderSystemSpec(
        roster=roster,
        reputation_ranks=rep_ranks,
        vendor_cycle_roll_range=roll_range,
    )

    return GameSpec(
        game_id=str(data["game_id"]),
        display_name=str(data["display_name"]),
        app_title_prefix=str(data.get("app_title_prefix", data["display_name"])),
        storage_dir_name=str(data.get("storage_dir_name", f"{data['game_id']}LocalAssistant")),
        db_filename=str(data.get("db_filename", f"{data['game_id']}.sqlite3")),
        window=window,
        currency=currency,
        vision=vision,
        quest_tags=quest_tags,
        recommendation=recommendation,
        safety=safety,
        traders=traders,
        metadata=dict(data.get("metadata", {})),
    )


def load_game_spec(path: str | Path) -> GameSpec:
    """Load and validate a GameSpec from a UTF-8 JSON file."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Game spec JSON must be an object: {path}")
    return game_spec_from_dict(raw)


_REGISTRY: dict[str, GameSpec] = {}
_ACTIVE_GAME_ID: str | None = None
_BUILTIN_GAMES_SCANNED: bool = False


def register_game_spec(spec: GameSpec, *, make_active: bool = False) -> GameSpec:
    """Register a GameSpec by ``game_id`` so core modules can resolve it dynamically."""
    global _ACTIVE_GAME_ID
    _REGISTRY[spec.game_id] = spec
    if make_active or _ACTIVE_GAME_ID is None:
        _ACTIVE_GAME_ID = spec.game_id
    return spec


def list_registered_games() -> tuple[str, ...]:
    _ensure_builtin_games()
    return tuple(sorted(_REGISTRY.keys()))


def get_game_spec(game_id: str) -> GameSpec:
    _ensure_builtin_games()
    if game_id not in _REGISTRY:
        raise KeyError(f"Unknown game spec: {game_id!r}. Registered: {sorted(_REGISTRY.keys())}")
    return _REGISTRY[game_id]


def set_active_game_spec(game_id_or_spec: str | GameSpec) -> GameSpec:
    """Switch the active GameSpec (accepts a registered game_id or a GameSpec object)."""
    global _ACTIVE_GAME_ID
    if isinstance(game_id_or_spec, GameSpec):
        register_game_spec(game_id_or_spec, make_active=True)
        return game_id_or_spec
    spec = get_game_spec(game_id_or_spec)
    _ACTIVE_GAME_ID = spec.game_id
    return spec


def get_active_game_spec() -> GameSpec:
    """Return the active GameSpec, lazily loading built-in game profiles if needed."""
    _ensure_builtin_games()
    assert _ACTIVE_GAME_ID is not None
    return _REGISTRY[_ACTIVE_GAME_ID]


def _ensure_builtin_games() -> None:
    global _BUILTIN_GAMES_SCANNED
    if _BUILTIN_GAMES_SCANNED:
        return
    _BUILTIN_GAMES_SCANNED = True
    # Lazy discovery of built-in game profiles under games/*/game_spec.json (vault + frozen EXE aware)
    from core.asset_vault import get_vault_json, list_vault_keys
    from core.paths import resource_root

    for vkey in list_vault_keys("games"):
        parts = vkey.split("/")
        if len(parts) == 3 and parts[0] == "games" and parts[2] == "game_spec.json":
            folder = parts[1]
            if folder.startswith("_"):
                continue
            raw = get_vault_json(vkey)
            if isinstance(raw, dict):
                spec = game_spec_from_dict(raw)
                if spec.game_id not in _REGISTRY:
                    register_game_spec(
                        spec,
                        make_active=(_ACTIVE_GAME_ID is None and spec.game_id == "hunger"),
                    )

    root = resource_root() / "games"
    if not root.is_dir():
        return
    for spec_file in sorted(root.glob("*/game_spec.json")):
        if spec_file.parent.name.startswith("_"):
            continue
        spec = load_game_spec(spec_file)
        if spec.game_id not in _REGISTRY:
            register_game_spec(
                spec,
                make_active=(_ACTIVE_GAME_ID is None and spec.game_id == "hunger"),
            )
