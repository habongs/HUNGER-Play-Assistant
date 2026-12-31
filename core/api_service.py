"""Thread-safe, game-agnostic local API service layer for Web UI & companion clients.

Strict local-only guarantees:
  - Read/write ONLY the user's local SQLite store (no external HTTP calls)
  - Never accesses game processes, memory, packets, or game installation files
  - All currency labels, colors, and thresholds come from the active GameSpec
"""

from __future__ import annotations

from dataclasses import asdict
import importlib.util
import json
import os
from pathlib import Path
import threading
from typing import Any, Callable

from auto_stock_sync import (
    StashPageAccumulator,
    build_stock_sync_preview,
    capture_and_analyze_live_inventory,
    commit_stock_sync,
    undo_last_stock_sync,
)
from core.ai_commander import (
    apply_command_plan,
    build_external_ai_prompt,
    call_byok_llm,
    get_ai_config,
    list_ai_action_history,
    parse_ai_json_response,
    parse_local_command,
    save_ai_config,
    undo_last_ai_command,
)
from core.api_platform_mixin import PlatformAndSafetyAPIMixin
from core.app_log import get_logger
from core.currency import format_currency, value_per_slot
from core.item_locations import get_item_drop_locations
from core.mastery_roadmap import build_full_mastery_roadmap, mastery_roadmap_to_dict
from core.profession_cosmetics import (
    delete_cosmetic_schema,
    get_profession_materials_roadmap,
    list_cosmetic_schemas,
    save_cosmetic_schema,
    set_cosmetic_status,
    upsert_crafting_recipe,
)

_LOG = get_logger("api_service")
from core.game_spec import GameSpec, get_active_game_spec
from core.inventory_mirror import (
    SHARED_INVENTORY_MIRROR,
    is_mirror_board_enabled,
    set_mirror_board_enabled,
)
from core.safety_gate import is_overlay_permitted
from core.sample_collector import (
    FolderWatchSampleCollector,
    WindowsHotkeySampleCollector,
    default_samples_dir,
)
from economy import Economy
from growth import GrowthGuide, _PROF_KO_BY_KEY, mastery_plan_to_dict
from growth_seed import PROFESSION_PAIRS, PROFESSION_TIERS
from hotkey_hud import (
    DEFAULT_HOTKEY_HUD_ALPHA_PCT,
    DEFAULT_HOTKEY_HUD_AUTO_COLLAPSE_SEC,
    DEFAULT_HOTKEY_HUD_CORNER,
    HOTKEY_HUD_ALPHA_KEY,
    HOTKEY_HUD_AUTO_COLLAPSE_KEY,
    HOTKEY_HUD_CORNER_KEY,
    HOTKEY_HUD_CORNERS,
    HOTKEY_HUD_ENABLED_KEY,
    clamp_hud_alpha_pct,
    clamp_hud_auto_collapse_sec,
    normalize_hud_corner,
)
from core.map_bookmarks import (
    BOOKMARK_CATEGORIES,
    COMPASS_HUD_ENABLED_SETTING,
    COMPASS_SHOW_QUESTS_SETTING,
    DEFAULT_COMPASS_HUD_ENABLED,
    DEFAULT_COMPASS_SHOW_QUESTS,
    DEFAULT_MAP_AUTO_OPEN,
    DEFAULT_MAP_BOOKMARK_DELETE_KEY,
    DEFAULT_MAP_BOOKMARK_KEY,
    DEFAULT_MAP_TEMP_BOOKMARK_KEY,
    MAP_AUTO_OPEN_SETTING,
    MAP_BOOKMARK_DELETE_KEY_PRESETS,
    MAP_BOOKMARK_DELETE_KEY_SETTING,
    MAP_BOOKMARK_KEY_PRESETS,
    MAP_BOOKMARK_KEY_SETTING,
    MAP_TEMP_BOOKMARK_KEY_PRESETS,
    MAP_TEMP_BOOKMARK_KEY_SETTING,
    SHARED_SESSION_NAV,
    SessionMapNavigationState,
    delete_permanent_bookmark,
    list_permanent_bookmarks,
    normalize_map_bookmark_delete_key,
    normalize_map_bookmark_key,
    normalize_map_temp_bookmark_key,
    save_permanent_bookmark,
)
from core.overlay_engine import (
    ENGINE_NAME as OVERLAY_ENGINE_NAME,
    OVERLAY_CAPTURE_VISIBLE_SETTING,
    set_overlay_capture_visible,
)
from core.shop_passive_reader import SHARED_SHOP_TRACKER
from core.vision_ops import BACKEND_NAME as VISION_BACKEND_NAME, HAS_NATIVE_VISION
from growth_scan_overlay import (
    DEFAULT_MASTERY_OVERLAY_ALPHA_PCT,
    MASTERY_OVERLAY_ALPHA_KEY,
    clamp_mastery_alpha_pct,
)
from hover_border import (
    DEFAULT_HOVER_SKIN,
    HOVER_SKIN_KEY,
    HOVER_SKIN_OPTIONS,
    normalize_hover_skin,
)
from quest_auto_sync import AutoQuestSyncController
from quest_chain_seed import infer_passed_prerequisites_db, load_quest_chain_meta_db
from quest_map_guide import (
    EXPEDITION_MAPS,
    QUEST_MAP_PINS,
    lookup_quest_summary,
    lookup_quest_tip,
    resolve_map_quest_pins,
)
from radial_menu import DEFAULT_RADIAL_KEY, RADIAL_KEY_PRESETS, RADIAL_KEY_SETTING, normalize_radial_key
from raid_briefing import build_raid_briefing
from recommendation import DEFAULT_PRICE, evaluate_disposal_plan, evaluate_item
from stash_planner import get_stash_config, plan_stash_cleanup, save_stash_config

try:
    APP_VERSION = (Path(__file__).resolve().parent.parent / "VERSION").read_text(encoding="utf-8").strip() or "4.8.32"
except OSError:
    APP_VERSION = "4.8.32"

FEEDBACK_EMAIL = "gasigogi14@gmail.com"
FEEDBACK_DISCORD = "thirty30."


class ProfileConflictError(RuntimeError):
    """Raised when an item stock/pref write targets a profile other than the currently active profile."""
_MAP_IMAGE_FILES = {
    "jacques_bridge": "Jacques Bridge.png",
    "sarlat_farm": "Sarlat Farm.png",
    "sombre_forest": "Sombre Forest.png",
}
EQUIPMENT_CATEGORIES = frozenset({"Weapons", "Armor", "Bags", "Recipes"})
_UNSET = object()


def _profile_to_dict(p) -> dict[str, Any]:
    return {
        "profile_id": p.profile_id,
        "profile_name": p.profile_name,
        "character_key": p.character_key,
        "character_label": p.character_label,
        "display_tag": p.display_tag,
        "character_level": p.character_level,
        "mastery_points": p.mastery_points,
        "active_build_id": p.active_build_id,
        "primary_profession": p.primary_profession,
        "primary_prof_level": p.primary_prof_level,
        "secondary_profession": p.secondary_profession,
        "secondary_prof_level": p.secondary_prof_level,
        "is_legacy": p.is_legacy,
        "is_active": p.is_active,
    }


def _clean_optional_int(val: Any, field_name: str) -> int | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool) or not isinstance(val, int) or not 0 <= val <= 1_000_000:
        raise ValueError(f"{field_name} 값은 0~1,000,000 사이의 정수 또는 null이어야 합니다.")
    return val


class AssistantAPIService(PlatformAndSafetyAPIMixin):
    """Serialized JSON facade over Store, Planner, ProfileManager, and recommendation."""

    def __init__(
        self,
        store,
        *,
        spec: GameSpec | None = None,
        samples_dir: str | Path | None = None,
        launcher_config_path: str | Path | None = None,
        session_nav: SessionMapNavigationState | None = None,
    ):
        self.store = store
        self.spec = spec or get_active_game_spec()
        self.session_nav = session_nav if session_nav is not None else SHARED_SESSION_NAV
        self.growth = GrowthGuide(store)
        self.economy = Economy(store)
        self.samples_dir = Path(samples_dir) if samples_dir is not None else default_samples_dir(self.spec)
        self._launcher_config_path = Path(launcher_config_path) if launcher_config_path is not None else None
        self.hotkey_collector = WindowsHotkeySampleCollector(self.samples_dir, spec=self.spec)
        self.folder_watcher = FolderWatchSampleCollector(self.samples_dir, spec=self.spec)
        self._quest_sync = AutoQuestSyncController(store)
        self._stock_sync_acc = StashPageAccumulator("stash")
        self._stock_sync_profile_id = store.active_profile_id
        self._last_stock_preview = None
        self._inventory_capture_provider = None
        self._shutdown_callback: Callable[[str], None] | None = None
        self._lock = threading.RLock()
        self._closing = False
        self._ensure_ux_preset_migration()

    def _ensure_ux_preset_migration(self) -> None:
        if self.store.get("overlay.ux_migrated_v4817", "") == "1":
            return
        cur_tables = {
            row[0]
            for row in self.store.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        had_prior = False
        if "settings" in cur_tables:
            cnt = self.store.db.execute(
                """SELECT COUNT(*) FROM settings
                   WHERE k LIKE 'overlay.%' OR k LIKE 'hover.%' OR k LIKE 'slot.%'
                      OR k LIKE 'vision_v2.%' OR k LIKE 'compass.%' OR k LIKE 'bag.%'
                      OR k LIKE 'stash.%' OR k LIKE 'ai.%' OR k LIKE 'ui.%' OR k LIKE 'locres.%'"""
            ).fetchone()[0]
            if int(cnt or 0) > 0:
                had_prior = True
        if not had_prior and "HA_UserQuestProgress" in cur_tables:
            cnt_qp = self.store.db.execute("SELECT COUNT(*) FROM HA_UserQuestProgress").fetchone()[0]
            if int(cnt_qp or 0) > 0:
                had_prior = True
        if not had_prior and "HA_UserProfile" in cur_tables:
            cnt_pf = self.store.db.execute(
                "SELECT COUNT(*) FROM HA_UserProfile WHERE profile_id > 1 OR character_level > 1 OR primary_profession != ''"
            ).fetchone()[0]
            if int(cnt_pf or 0) > 0:
                had_prior = True
        if not had_prior and "HA_StashInventory" in cur_tables:
            cnt_st = self.store.db.execute("SELECT COUNT(*) FROM HA_StashInventory WHERE owned_qty > 0").fetchone()[0]
            if int(cnt_st or 0) > 0:
                had_prior = True
        with self.store.db:
            if had_prior:
                if not self.store.get("overlay.ux_preset.v1", ""):
                    self.store.set("overlay.ux_preset.v1", "detailed")
                if not self.store.get("overlay.smart_migration_prompt.v1", ""):
                    self.store.set("overlay.smart_migration_prompt.v1", "1")
            else:
                self.store.set("overlay.ux_preset.v1", "smart")
                self.store.set("overlay.slot_display_mode.v1", "context")
                self.store.set("overlay.hover_density.v1", "smart")
                self.store.set("overlay.focus_mode.v1", "1")
                self.store.set(HOTKEY_HUD_ENABLED_KEY, "0")
                self.store.set("overlay.compass_primary_only.v1", "1")
                self.store.set("overlay.compass_show_bookmarks.v1", "0")
                self.store.set("overlay.smart_migration_prompt.v1", "0")
            self.store.set("overlay.ux_migrated_v4817", "1")

    def set_shutdown_callback(self, cb: Callable[[str], None] | None) -> None:
        self._shutdown_callback = cb

    def close(self) -> None:
        self._closing = True
        self.hotkey_collector.stop()
        self.folder_watcher.stop()

    def _sync_external(self) -> None:
        """Refresh in-memory recommendation/profile caches when START.bat writes to the shared SQLite DB."""
        if hasattr(self.store, "sync_external_changes") and self.store.sync_external_changes():
            if self._stock_sync_profile_id != self.store.active_profile_id:
                self._stock_sync_acc.reset()
                self._stock_sync_profile_id = self.store.active_profile_id
                self._last_stock_preview = None

    def _serialize_item_row(self, row, *, high_price: int) -> dict[str, Any]:
        item_id = str(row["id"])
        dec, plan = evaluate_disposal_plan(self.store, item_id, high_price=high_price)
        pref = self.store.pref(item_id)
        price = row["price"]
        eff_price = dec.effective_unit_price if dec.effective_unit_price is not None else price
        stack = int(row["stack"] or 1)
        vps = value_per_slot(eff_price, max_stack=stack, slot_size=1)
        target_val = int(pref["target"]) if (pref is not None and pref["target"] is not None) else None
        stash_safe = int(plan.stash_qty or 0)
        bag_risk = int(plan.bag_qty or 0)
        sellable_stash = (
            max(0, stash_safe + int(plan.safe_pocket_qty or 0) - int(plan.reserved_qty or 0))
            if dec.allow_sell_or_discard and plan.stash_qty is not None
            else 0
        )
        return {
            "id": item_id,
            "profile_id": self.store.active_profile_id,
            "en": row["en"],
            "ko": row["ko"],
            "category": row["category"] or "",
            "rarity": row["rarity"] or "",
            "price": price,
            "price_formatted": format_currency(price, self.spec.currency),
            "best_trader": dec.best_trader,
            "best_trader_price": dec.best_trader_price,
            "best_trader_price_formatted": format_currency(dec.best_trader_price, self.spec.currency) if dec.best_trader_price is not None else "",
            "effective_unit_price": eff_price,
            "effective_price_formatted": format_currency(eff_price, self.spec.currency),
            "stack": stack,
            "value_per_slot": vps,
            "value_per_slot_formatted": format_currency(vps, self.spec.currency),
            "profession_material": dec.profession_material,
            "profession_note": dec.profession_note,
            "profession_next_tier": dec.profession_next_tier,
            "cosmetic_needed": dec.cosmetic_needed,
            "cosmetic_note": dec.cosmetic_note,
            "cosmetic_schemas": list(dec.cosmetic_schemas),
            "tier": row["tier"] or "",
            "quests": json.loads(row["quests"] or "[]"),
            "stash_qty": dec.stash_qty,
            "bag_qty": dec.bag_qty,
            "safe_pocket_qty": plan.safe_pocket_qty,
            "shared_qty": dec.shared_qty,
            "shared_usable": dec.shared_usable,
            "target": target_val,
            "personal_target": target_val,
            "locked": bool(pref["locked"]) if pref is not None else False,
            "recipe_known": bool(pref["recipe_known"]) if pref is not None else False,
            "decision": {
                "kind": dec.kind,
                "color": dec.color,
                "badge": dec.badge,
                "advice_label": dec.advice_label,
                "advice_detail": dec.advice_detail,
                "card_title": dec.card_title,
                "card_detail": dec.card_detail,
                "quest_names": list(dec.quest_names),
                "quest_reason": dec.quest_reason,
                "reference_candidates": list(dec.reference_candidates),
                "future_quests": [
                    {
                        "quest_id": fq.quest_id,
                        "quest_label": fq.quest_label,
                        "giver": fq.giver,
                        "required_qty": fq.required_qty,
                    }
                    for fq in dec.future_quests
                ],
                "future_required_total": dec.future_required_total,
                "future_known_qty_sum": dec.future_known_qty_sum,
                "future_qty_uncertain": dec.future_qty_uncertain,
                "future_additional_needed": dec.future_additional_needed,
                "combined_quest_required": dec.combined_quest_required,
                "required_total": dec.required_total,
                "submitted_total": dec.submitted_total,
                "extracted_qty": dec.extracted_qty,
                "additional_needed": dec.additional_needed,
                "protected_qty": dec.protected_qty,
                "deficit": dec.extracted_deficit,
                "projected_deficit": dec.additional_needed,
                "has_active_quest": dec.has_active_quest,
                "quest_uncertain": dec.quest_uncertain,
                "allow_sell_or_discard": dec.allow_sell_or_discard,
                "safe_pocket_qty": plan.safe_pocket_qty,
                "reserved_qty": plan.reserved_qty,
                "protected_in_bag": plan.protected_in_bag,
                "sellable_in_bag": plan.sellable_in_bag,
                "sellable_in_stash": sellable_stash,
                "at_risk_if_died": bag_risk,
                "total_if_extracted": (
                    None
                    if (plan.stash_qty is None or plan.bag_qty is None)
                    else (stash_safe + int(plan.safe_pocket_qty or 0) + bag_risk)
                ),
                "shortage_if_extracted": plan.shortage_if_extracted,
                "shortage_if_died": plan.shortage_if_died,
                "disposal_verdict": plan.bucket,
                "disposal_reason": plan.reason,
            },
        }

    def health(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            active_prof = self.store.profiles.active()
            total_items = int(self.store.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0])
            rev = self.store.db_revision_token()
            from core.game_pack import load_launcher_config, normalize_ui_language

            lcfg = load_launcher_config()
            raw_lang = str(self.store.get("ui.language.v1", "") or "").strip()
            ui_lang = normalize_ui_language(raw_lang or lcfg.ui_language)
            return {
                "status": "ok",
                "product": "play_assistant",
                "version": APP_VERSION,
                "db_revision": rev,
                "ui_language": ui_lang,
                "port": lcfg.port,
                "feedback": {
                    "email": FEEDBACK_EMAIL,
                    "discord": FEEDBACK_DISCORD,
                },
                "active_profile_id": active_prof.profile_id,
                "profile_epoch": int(getattr(self.store, "profile_epoch", 0)),
                "game": {
                    "game_id": self.spec.game_id,
                    "display_name": self.spec.display_name,
                    "app_title_prefix": self.spec.app_title_prefix,
                    "currency_symbol": self.spec.currency.base_unit_symbol,
                    "currency": self.spec.currency.to_dict(),
                    "default_high_price": self.spec.recommendation.default_high_price,
                    "colors": dict(self.spec.recommendation.colors),
                    "legend": dict(self.spec.recommendation.legend),
                    "icon_first_enabled": self.spec.vision.icon_first.enabled,
                    "always_ocr_categories": list(self.spec.vision.icon_first.always_ocr_categories),
                    "overlay_permitted": is_overlay_permitted(self.spec),
                    "anti_cheat_name": self.spec.safety.anti_cheat_name,
                    "overlay_policy": self.spec.safety.overlay_policy,
                    "genre": self.spec.safety.genre,
                    "capabilities": {
                        "in_game_overlay": is_overlay_permitted(self.spec),
                        "quests": bool(self.spec.quest_tags.tag_regex),
                        "maps": bool((self.spec.metadata or {}).get("supports_maps", self.spec.game_id == "hunger")),
                        "growth": bool((self.spec.metadata or {}).get("supports_growth", self.spec.game_id == "hunger")),
                        "weapon_locker": bool((self.spec.metadata or {}).get("supports_weapon_locker", self.spec.game_id == "hunger")),
                    },
                },
                "runtime": {
                    "pid": os.getpid(),
                    "opencv_available": HAS_NATIVE_VISION,
                    "vision_backend": VISION_BACKEND_NAME,
                    "overlay_engine": OVERLAY_ENGINE_NAME,
                    "active_profile_id": active_prof.profile_id,
                    "active_profile_tag": active_prof.display_tag,
                    "profile_epoch": int(getattr(self.store, "profile_epoch", 0)),
                    "total_active_items": total_items,
                    "db_revision": rev,
                    "mirror_seq": SHARED_INVENTORY_MIRROR.seq,
                },
                "mirror_seq": SHARED_INVENTORY_MIRROR.seq,
            }

    def summary(self, *, high_price: int | None = None) -> dict[str, Any]:
        hp = int(high_price) if high_price is not None else self.spec.recommendation.default_high_price
        with self._lock:
            self._sync_external()
            prof = self.store.profiles.active()
            rows = self.store.db.execute("SELECT id, category, price, stack FROM items WHERE active=1").fetchall()
            counts = {"essential": 0, "quest": 0, "quest_ready": 0, "valuable": 0, "neutral": 0}
            must_loot_items = []
            future_quest_items_count = 0
            for r in rows:
                dec = evaluate_item(self.store, str(r["id"]), hp)
                counts[dec.kind] = counts.get(dec.kind, 0) + 1
                if dec.future_quests:
                    future_quest_items_count += 1
                if dec.kind == "essential" and dec.has_active_quest:
                    must_loot_items.append(
                        {
                            "id": dec.item_id,
                            "ko": dec.name_ko,
                            "en": dec.name_en,
                            "badge": dec.badge,
                            "color": dec.color,
                            "stash_qty": dec.stash_qty,
                            "bag_qty": dec.bag_qty,
                            "required_total": dec.required_total,
                            "quest_names": list(dec.quest_names),
                        }
                    )
            journal = self.store.planner.journal()
            active_quests = sum(1 for q in journal.values() if q["state"] in ("in_progress", "pinned"))
            completed_quests = sum(1 for q in journal.values() if q["state"] == "completed")
            stash_plan = plan_stash_cleanup(self.store, high_price=hp)
            v2_raw = self.store.get("vision_v2.templates.v1", "")
            learned_v2 = 0
            if v2_raw:
                try:
                    learned_v2 = len(json.loads(v2_raw))
                except Exception:
                    learned_v2 = 0
            return {
                "profile": _profile_to_dict(prof),
                "total_items": len(rows),
                "decision_counts": counts,
                "future_quest_items_count": future_quest_items_count,
                "stash_overview": {
                    "capacity": stash_plan.capacity,
                    "bag_capacity": stash_plan.bag_capacity,
                    "bag_observed_used": stash_plan.bag_observed_used,
                    "bag_free_slots": stash_plan.bag_free_slots,
                    "registered_used_slots": stash_plan.registered_used_slots,
                    "current_free_slots": stash_plan.current_free_slots,
                    "target_free_slots": stash_plan.target_free_slots,
                    "slots_to_free": stash_plan.slots_to_free,
                    "recommended_free_slots": stash_plan.recommended_free_slots,
                    "protected_slot_count": stash_plan.protected_slot_count,
                },
                "quests": {
                    "total": len(journal),
                    "active": active_quests,
                    "completed": completed_quests,
                },
                "learned_icons_v2": learned_v2,
                "must_loot_top": must_loot_items[:20],
            }

    def list_profiles(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            profs = self.store.profiles.list_profiles()
            active = self.store.profiles.active()
            return {
                "active_profile_id": active.profile_id,
                "profiles": [_profile_to_dict(p) for p in profs],
            }

    def create_profile(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("JSON 객체 본문이 필요합니다.")
        with self._lock:
            prof = self.store.profiles.create(
                str(payload.get("profile_name", "")),
                character_key=str(payload.get("character_key", "gabriel")),
                character_level=int(payload.get("character_level", 1)),
                mastery_points=int(payload.get("mastery_points", 0)),
                active_build_id=payload.get("active_build_id", "preset_farming_efficiency"),
                primary_profession=str(payload.get("primary_profession", "")),
                primary_prof_level=int(payload.get("primary_prof_level", 0)),
                secondary_profession=str(payload.get("secondary_profession", "")),
                secondary_prof_level=int(payload.get("secondary_prof_level", 0)),
                activate=bool(payload.get("activate", True)),
            )
            return {"profile": _profile_to_dict(prof)}

    def switch_profile(self, profile_id: int) -> dict[str, Any]:
        if isinstance(profile_id, bool) or not isinstance(profile_id, int):
            raise ValueError("profile_id는 정수여야 합니다.")
        with self._lock:
            prof = self.store.profiles.switch(profile_id)
            self._quest_sync.reset_for_profile_switch()
            self._stock_sync_acc.reset()
            self._stock_sync_profile_id = prof.profile_id
            self._last_stock_preview = None
            return {
                "active_profile_id": prof.profile_id,
                "profile_epoch": int(getattr(self.store, "profile_epoch", 0)),
                "profile": _profile_to_dict(prof),
            }

    def list_categories(self) -> dict[str, Any]:
        with self._lock:
            rows = self.store.db.execute(
                "SELECT COALESCE(category, '') AS cat, COUNT(*) AS cnt FROM items WHERE active=1 GROUP BY cat ORDER BY cnt DESC, cat ASC"
            ).fetchall()
            return {"categories": [{"name": str(r["cat"]), "count": int(r["cnt"])} for r in rows if r["cat"]]}

    def list_items(
        self,
        *,
        q: str = "",
        category: str = "",
        tier: str = "",
        macro: str = "",
        only_needed: bool = False,
        high_price: int | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> dict[str, Any]:
        hp = int(high_price) if high_price is not None else self.spec.recommendation.default_high_price
        safe_limit = max(1, min(2000, int(limit)))
        safe_offset = max(0, int(offset))
        cat_f = (category or "").strip()
        tier_f = (tier or "").strip().upper()
        macro_f = (macro or "").strip().upper()
        needs_eval_filter = bool(only_needed or macro_f in ("NEEDED", "FUTURE", "VALUABLE"))
        with self._lock:
            self._sync_external()
            from store import norm as _norm_q

            qn = _norm_q(q)
            where_parts = ["i.active=1"]
            params: list[Any] = []
            if qn:
                where_parts.append(
                    "(EXISTS (SELECT 1 FROM aliases a WHERE a.id=i.id AND instr(a.normalized, ?)>0) OR instr(lower(i.id), ?)>0)"
                )
                params.extend([qn, qn])
            if cat_f:
                where_parts.append("COALESCE(i.category, '')=?")
                params.append(cat_f)
            if tier_f:
                where_parts.append("UPPER(COALESCE(i.tier, ''))=?")
                params.append(tier_f)
            if macro_f == "EQUIP":
                eq_cats = sorted(EQUIPMENT_CATEGORIES)
                placeholders = ",".join("?" for _ in eq_cats)
                where_parts.append(f"COALESCE(i.category, '') IN ({placeholders})")
                params.extend(eq_cats)
            where_sql = " AND ".join(where_parts)
            order_sql = (
                "ORDER BY CASE WHEN EXISTS (SELECT 1 FROM aliases a2 WHERE a2.id=i.id AND a2.normalized=?) THEN 0 ELSE 1 END, i.ko"
                if qn
                else "ORDER BY i.ko"
            )

            if not needs_eval_filter:
                total_cnt = int(
                    self.store.db.execute(f"SELECT COUNT(*) FROM items i WHERE {where_sql}", params).fetchone()[0]
                )
                page_params = ([qn] if qn else []) + [safe_limit, safe_offset]
                sql_page = f"SELECT i.* FROM items i WHERE {where_sql} {order_sql} LIMIT ? OFFSET ?"
                rows_page = self.store.db.execute(
                    sql_page,
                    params + page_params if not qn else (params + [qn, safe_limit, safe_offset]),
                ).fetchall()
                page_items = [self._serialize_item_row(row, high_price=hp) for row in rows_page]
                return {
                    "total": total_cnt,
                    "shown": len(page_items),
                    "offset": safe_offset,
                    "limit": safe_limit,
                    "items": page_items,
                }

            rows = self.store.db.execute(
                f"SELECT i.* FROM items i WHERE {where_sql} {order_sql}",
                params + ([qn] if qn else []),
            ).fetchall()
            matched = []
            for row in rows:
                entry = self._serialize_item_row(row, high_price=hp)
                dec = entry["decision"]
                if only_needed or macro_f == "NEEDED":
                    if dec["kind"] not in ("essential", "quest"):
                        continue
                elif macro_f == "FUTURE":
                    if not (dec["future_quests"] and not dec["has_active_quest"]):
                        continue
                elif macro_f == "VALUABLE":
                    if dec["kind"] != "valuable":
                        continue
                matched.append(entry)
            page_items = matched[safe_offset : safe_offset + safe_limit]
            return {
                "total": len(matched),
                "shown": len(page_items),
                "offset": safe_offset,
                "limit": safe_limit,
                "items": page_items,
            }

    def get_item(self, item_id: str, *, high_price: int | None = None) -> dict[str, Any]:
        hp = int(high_price) if high_price is not None else self.spec.recommendation.default_high_price
        with self._lock:
            self._sync_external()
            row = self.store.db.execute("SELECT * FROM items WHERE id=? AND active=1", (item_id,)).fetchone()
            if row is None:
                raise KeyError(f"아이템을 찾을 수 없습니다: {item_id}")
            item_dict = self._serialize_item_row(row, high_price=hp)
            quotes = [
                {
                    "trader": r["trader"],
                    "price": int(r["price"]),
                    "price_formatted": format_currency(int(r["price"]), self.spec.currency),
                    "seen": r["seen"],
                }
                for r in self.economy.prices(item_id)
            ]
            item_dict["quotes"] = quotes
            item_dict["drop_locations"] = get_item_drop_locations(self.store, item_id)
            return {"item": item_dict}

    def _assert_expected_profile(self, expected_profile_id: Any) -> None:
        if expected_profile_id is None or expected_profile_id == "":
            return
        if isinstance(expected_profile_id, bool):
            raise ValueError("expected_profile_id는 정수여야 합니다.")
        try:
            exp_id = int(expected_profile_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("expected_profile_id는 정수여야 합니다.") from exc
        cur_id = int(self.store.active_profile_id)
        if exp_id != cur_id:
            raise ProfileConflictError(
                f"활성 캐릭터 프로필이 변경되었습니다 (편집 시작 #{exp_id} ≠ 현재 #{cur_id}). 다른 캐릭터 데이터 덮어쓰기를 방지하기 위해 저장을 차단했습니다."
            )

    def update_item_stock(
        self,
        item_id: str,
        *,
        stash: Any = _UNSET,
        bag: Any = _UNSET,
        safe_pocket: Any = _UNSET,
        target: Any = _UNSET,
        locked: Any = _UNSET,
        recipe_known: Any = _UNSET,
        expected_profile_id: Any = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            self._assert_expected_profile(expected_profile_id)
            row = self.store.db.execute("SELECT id FROM items WHERE id=? AND active=1", (item_id,)).fetchone()
            if row is None:
                raise KeyError(f"아이템을 찾을 수 없습니다: {item_id}")
            clean_stash = _clean_optional_int(stash, "stash") if stash is not _UNSET else _UNSET
            clean_bag = _clean_optional_int(bag, "bag") if bag is not _UNSET else _UNSET
            clean_safe = _clean_optional_int(safe_pocket, "safe_pocket") if safe_pocket is not _UNSET else _UNSET
            has_pref_change = any(v is not _UNSET for v in (target, locked, recipe_known))
            new_target: int | None = None
            new_locked = False
            new_known = False
            if has_pref_change:
                existing = self.store.pref(item_id)
                cur_target = (
                    int(existing["target"]) if (existing is not None and existing["target"] is not None) else None
                )
                cur_locked = bool(existing["locked"]) if existing is not None else False
                cur_known = bool(existing["recipe_known"]) if existing is not None else False
                new_target = cur_target if target is _UNSET else _clean_optional_int(target, "target")
                new_locked = cur_locked if locked is _UNSET else bool(locked)
                new_known = cur_known if recipe_known is _UNSET else bool(recipe_known)

            with self.store.db:
                if clean_stash is not _UNSET:
                    self.store.put(item_id, "stash", clean_stash, _commit=False)
                if clean_bag is not _UNSET:
                    self.store.put(item_id, "bag", clean_bag, _commit=False)
                if clean_safe is not _UNSET:
                    self.store.put(item_id, "safe_pocket", clean_safe, _commit=False)
                if has_pref_change:
                    self.store.save_pref(item_id, new_target, new_locked, new_known, _commit=False)
            self.store.invalidate_caches()
            return self.get_item(item_id)

    def update_item_pref(
        self,
        item_id: str,
        *,
        target: Any = _UNSET,
        locked: Any = _UNSET,
        recipe_known: Any = _UNSET,
        expected_profile_id: Any = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            self._assert_expected_profile(expected_profile_id)
            row = self.store.db.execute("SELECT id FROM items WHERE id=? AND active=1", (item_id,)).fetchone()
            if row is None:
                raise KeyError(f"아이템을 찾을 수 없습니다: {item_id}")
            existing = self.store.pref(item_id)
            cur_target = int(existing["target"]) if (existing is not None and existing["target"] is not None) else None
            cur_locked = bool(existing["locked"]) if existing is not None else False
            cur_known = bool(existing["recipe_known"]) if existing is not None else False

            new_target = cur_target if target is _UNSET else _clean_optional_int(target, "target")
            new_locked = cur_locked if locked is _UNSET else bool(locked)
            new_known = cur_known if recipe_known is _UNSET else bool(recipe_known)
            self.store.save_pref(item_id, new_target, new_locked, new_known)
            return self.get_item(item_id)

    def list_quests(self, *, status: str = "", cadence: str = "") -> dict[str, Any]:
        st_f = (status or "").strip()
        cad_f = (cadence or "").strip()
        with self._lock:
            self._sync_external()
            journal = self.store.planner.journal()
            chain_meta = load_quest_chain_meta_db(self.store.db)
            passed_prereqs = infer_passed_prerequisites_db(self.store.db, self.store.active_profile_id)
            quests = []
            for q in journal.values():
                eff_state = q["state"]
                inferred_passed = bool(
                    not q.get("manual_confirmed") and eff_state != "completed" and q["key"] in passed_prereqs
                )
                if inferred_passed:
                    eff_state = "completed"
                if st_f and eff_state != st_f:
                    continue
                if cad_f and q["cadence"] != cad_f:
                    continue
                reqs = []
                for req_item_id, req_info in q.get("requirements", {}).items():
                    cat_row = self.store.db.execute(
                        "SELECT COALESCE(ko, ''), COALESCE(en, '') FROM items WHERE id=?",
                        (req_item_id,),
                    ).fetchone()
                    r_ko = (cat_row[0] if cat_row else "") or req_item_id
                    r_en = (cat_row[1] if cat_row else "") or r_ko
                    if isinstance(req_info, dict):
                        entry = {"item_id": req_item_id, **req_info}
                    else:
                        entry = {"item_id": req_item_id, "required_qty": req_info}
                    entry.setdefault("ko", r_ko)
                    entry.setdefault("en", r_en)
                    entry.setdefault("name_ko", entry.get("ko") or r_ko)
                    entry.setdefault("name_en", entry.get("en") or r_en)
                    entry.setdefault("name", entry.get("ko") or r_ko)
                    reqs.append(entry)
                cinfo = chain_meta.get(q["key"])
                t_patch = cinfo["title_ko_patch"] if cinfo else ""
                t_comp = cinfo["title_ko_companion"] if cinfo else ""
                t_en = cinfo["title_en"] if cinfo else ""
                quests.append(
                    {
                        "key": q["key"],
                        "cadence": q["cadence"],
                        "giver": q.get("giver", "") or (cinfo["giver"] if cinfo else ""),
                        "state": eff_state,
                        "inferred_completed": inferred_passed or (q.get("last_source") == "chain_inferred"),
                        "chain_group": cinfo["chain_group"] if cinfo else "",
                        "chain_group_label": cinfo["chain_group_label"] if cinfo else "",
                        "chain_order": cinfo["chain_order"] if cinfo else None,
                        "chain_total": cinfo["chain_total"] if cinfo else None,
                        "title_ko_patch": t_patch,
                        "title_ko_companion": t_comp,
                        "map_id": cinfo["map_id"] if cinfo else "",
                        "manual_confirmed": bool(q.get("manual_confirmed", False)),
                        "repeat_count": int(q.get("repeat_count", 0)),
                        "conflict_note": q.get("conflict_note", ""),
                        "summary_ko": lookup_quest_summary(q["key"], title_ko=t_patch or t_comp, title_en=t_en),
                        "tip_ko": lookup_quest_tip(q["key"], title_ko=t_patch or t_comp, title_en=t_en),
                        "requirements": reqs,
                    }
                )
            quests.sort(
                key=lambda x: (
                    x["state"] not in ("in_progress", "pinned"),
                    x["state"] == "completed",
                    x["chain_group"] or "zzz",
                    x["chain_order"] or 999,
                    x["cadence"],
                    x["key"],
                )
            )
            return {"total": len(quests), "quests": quests}

    def update_quest_status(self, quest_key: str, state: str) -> dict[str, Any]:
        if not quest_key or not state:
            raise ValueError("quest_key와 state가 모두 필요합니다.")
        with self._lock:
            self._sync_external()
            batch_id = self.store.planner.set_state(quest_key, state, manual_confirmed=True, source="local_api")
            return {"ok": True, "quest_key": quest_key, "state": state, "batch_id": batch_id}

    def reset_repeatable_quests(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        raw_cads = payload.get("cadences")
        if isinstance(raw_cads, list):
            cadences = tuple(str(c).strip() for c in raw_cads if str(c).strip())
        elif isinstance(payload.get("cadence"), str) and str(payload["cadence"]).strip():
            c_str = str(payload["cadence"]).strip().lower()
            if c_str in ("daily", "일간"):
                cadences = ("일간",)
            elif c_str in ("weekly", "주간"):
                cadences = ("주간",)
            elif c_str in ("monthly", "월간"):
                cadences = ("월간",)
            elif c_str in ("all", "repeatable", "전체"):
                cadences = ("일간", "주간", "월간")
            else:
                cadences = (str(payload["cadence"]).strip(),)
        else:
            cadences = ("일간",)

        raw_keys = payload.get("quest_keys")
        quest_keys = [str(k).strip() for k in raw_keys if str(k).strip()] if isinstance(raw_keys, list) else None
        include_completed = bool(payload.get("include_completed", False))
        with self._lock:
            self._sync_external()
            self._assert_expected_profile(payload.get("expected_profile_id"))
            res = self.store.planner.reset_repeatable_quests(
                cadences=cadences,
                include_completed=include_completed,
                quest_keys=quest_keys,
                source="local_api_reset",
            )
            lbl = "/".join(cadences) if not quest_keys else "선택"
            cnt = int(res.get("reset_count", 0))
            res["message"] = (
                f"{lbl} 퀘스트 {cnt}건을 리셋했습니다 (다음 F5 스캔 시 새 퀘스트 자동 반영 · 1클릭 되돌리기 가능)."
                if cnt > 0
                else f"현재 초기화할 진행 중 {lbl} 퀘스트가 없습니다."
            )
            return res

    def undo_quest_changes(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        batch_id = str(payload.get("batch_id") or "").strip() or None
        with self._lock:
            self._sync_external()
            self._assert_expected_profile(payload.get("expected_profile_id"))
            restored = self.store.planner.undo_change_batch(batch_id)
            return {
                "ok": True,
                "restored_count": restored,
                "message": (
                    f"직전 퀘스트 변경({restored}개 항목)을 원래 상태로 되돌렸습니다."
                    if restored > 0
                    else "되돌릴 퀘스트 변경 이력이 없습니다."
                ),
            }

    def list_equipment(
        self,
        *,
        q: str = "",
        category: str = "",
        rarity: str = "",
        only_owned_or_known: bool = False,
        limit: int = 250,
    ) -> dict[str, Any]:
        cat_f = (category or "").strip()
        rar_f = (rarity or "").strip().lower()
        safe_limit = max(1, min(1000, int(limit)))
        with self._lock:
            self._sync_external()
            rows = self.store.search(q, limit=1000)
            result = []
            for row in rows:
                cat = row["category"] or ""
                if cat not in EQUIPMENT_CATEGORIES:
                    continue
                if cat_f and cat != cat_f:
                    continue
                if rar_f and (row["rarity"] or "").lower() != rar_f:
                    continue
                entry = self._serialize_item_row(row, high_price=self.spec.recommendation.default_high_price)
                owned = (entry["stash_qty"] or 0) + (entry["bag_qty"] or 0)
                if only_owned_or_known and owned <= 0 and not entry["recipe_known"] and not entry["locked"]:
                    continue
                result.append(entry)
                if len(result) >= safe_limit:
                    break
            return {"total": len(result), "items": result}

    def get_growth(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            prof = self.store.profiles.active()
            builds = self.growth.list_builds(prof.profile_id)
            active = self.growth.active_build(prof.profile_id)
            evals = self.growth.evaluate_build(active["build_id"], profile_id=prof.profile_id) if active else []
            return {
                "profile": _profile_to_dict(prof),
                "active_build_id": active["build_id"] if active else None,
                "builds": [
                    {
                        "build_id": b["build_id"],
                        "name": b["name"],
                        "color_hex": b["color_hex"],
                        "description": b.get("description") or "",
                        "is_preset": bool(b.get("is_preset")),
                        "is_active": bool(b.get("is_active")),
                    }
                    for b in builds
                ],
                "mastery_plan": mastery_plan_to_dict(self.growth.compute_mastery_priority_plan()),
                "mastery_roadmap": mastery_roadmap_to_dict(build_full_mastery_roadmap(self.store, profile_id=prof.profile_id)),
                "xp_snapshot": self.growth.get_xp_snapshot(prof.profile_id),
                "ability_guide": self.growth.ability_and_profession_guide(prof.profile_id),
                "professions": self._list_professions_unlocked(),
                "profession_materials": get_profession_materials_roadmap(self.store),
                "cosmetics": list_cosmetic_schemas(self.store),
                "profession_catalog": [
                    {
                        "key": k,
                        "name_ko": _PROF_KO_BY_KEY.get(k, k),
                        "kind": meta["kind"],
                        "partners": list(meta["partners"]),
                    }
                    for k, meta in PROFESSION_PAIRS.items()
                ],
                "steps": [
                    {
                        "step_order": e.step_order,
                        "skill_id": e.skill_id,
                        "branch": e.branch,
                        "branch_label": e.branch_label,
                        "tier": e.tier,
                        "name_ko": e.name_ko,
                        "name_en": e.name_en,
                        "current_rank": e.current_rank,
                        "target_rank": e.target_rank,
                        "max_rank": e.max_rank,
                        "completed": e.completed,
                        "prereq_met": e.prereq_met,
                        "unmet_reasons": list(e.unmet_reasons),
                        "reason": e.reason,
                        "priority_rank": e.priority_rank,
                        "action_label": e.action_label,
                        "color_hex": e.color_hex,
                    }
                    for e in evals
                ],
            }

    def _list_professions_unlocked(self) -> list[dict[str, Any]]:
        rows = self.economy.professions()
        out = []
        for r in rows:
            name = str(r["name"])
            lvl = int(r["level"])
            meta = PROFESSION_PAIRS.get(name.lower(), {})
            cur_tier = PROFESSION_TIERS[0][1]
            next_tier = None
            for tlvl, tname in PROFESSION_TIERS:
                if lvl >= tlvl:
                    cur_tier = tname
                elif next_tier is None:
                    next_tier = {"level": tlvl, "name": tname, "remaining": tlvl - lvl}
            mats = meta.get("materials_by_tier", {})
            mat_hint = mats.get(max((k for k in mats if lvl >= k), default=1), "") if mats else ""
            out.append({
                "name": name,
                "name_ko": _PROF_KO_BY_KEY.get(name.lower(), name),
                "level": lvl,
                "kind": meta.get("kind", "기타"),
                "partners": list(meta.get("partners", ())),
                "tier_label": cur_tier,
                "next_tier": next_tier,
                "material_hint": mat_hint,
            })
        return out

    def get_mastery_plan(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return mastery_plan_to_dict(self.growth.compute_mastery_priority_plan())

    def get_mastery_roadmap(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return mastery_roadmap_to_dict(build_full_mastery_roadmap(self.store))

    def record_trader_quote(self, body: dict[str, Any]) -> dict[str, Any]:
        item_id = str(body.get("item_id") or "").strip()
        trader = str(body.get("trader") or "").strip()
        price = body.get("price")
        if not item_id or not trader:
            raise ValueError("item_id와 trader(상인명)가 필요합니다.")
        if isinstance(price, bool) or not isinstance(price, int) or price < 0:
            raise ValueError("price는 0 이상의 정수(동 단위)여야 합니다.")
        with self._lock:
            self._sync_external()
            self.economy.record_price(item_id, trader, price)
            self.store.invalidate_caches()
            return {"ok": True, **self.get_item(item_id)}

    def list_professions(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return {
                "profile": _profile_to_dict(self.store.profiles.active()),
                "professions": self._list_professions_unlocked(),
                "materials_roadmap": get_profession_materials_roadmap(self.store),
                "catalog": [
                    {"key": k, "kind": m["kind"], "partners": list(m["partners"])}
                    for k, m in PROFESSION_PAIRS.items()
                ],
            }

    def get_profession_materials(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return get_profession_materials_roadmap(self.store)

    def save_crafting_recipe(self, body: dict[str, Any]) -> dict[str, Any]:
        profession = str(body.get("profession") or "").strip()
        name_ko = str(body.get("name_ko") or "").strip()
        ingredients = body.get("ingredients") if isinstance(body.get("ingredients"), list) else []
        if not profession or not name_ko:
            raise ValueError("profession과 name_ko가 필요합니다.")
        with self._lock:
            self._sync_external()
            rkey = upsert_crafting_recipe(
                self.store,
                profession=profession,
                name_ko=name_ko,
                ingredients=ingredients,
                rank_tier=str(body.get("rank_tier") or "apprentice"),
                min_skill_level=int(body.get("min_skill_level") or 1),
                output_item_id=str(body.get("output_item_id") or ""),
                name_en=str(body.get("name_en") or ""),
                learned=bool(body.get("learned", True)),
                source=str(body.get("source") or "web_manual"),
                recipe_key=str(body.get("recipe_key") or "") or None,
            )
            return {"ok": True, "recipe_key": rkey, "materials": get_profession_materials_roadmap(self.store)}

    def list_cosmetics(self, *, character_key: str | None = None) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            prof = self.store.profiles.active()
            return {
                "profile": _profile_to_dict(prof),
                "cosmetics": list_cosmetic_schemas(self.store, character_key=character_key),
            }

    def save_cosmetic(self, body: dict[str, Any]) -> dict[str, Any]:
        schema_id = str(body.get("schema_id") or "").strip()
        name_ko = str(body.get("name_ko") or "").strip()
        status = str(body.get("status") or "discovered").strip()
        with self._lock:
            self._sync_external()
            if schema_id and not name_ko and "status" in body and "ingredients" not in body:
                saved = set_cosmetic_status(self.store, schema_id, status)
            else:
                ings = body.get("ingredients") if isinstance(body.get("ingredients"), list) else None
                saved = save_cosmetic_schema(
                    self.store,
                    schema_id=schema_id or None,
                    name_ko=name_ko,
                    name_en=str(body.get("name_en") or ""),
                    character_key=str(body.get("character_key") or "").strip() or None,
                    slot_type=str(body.get("slot_type") or "outfit"),
                    status=status,
                    unlock_level=body.get("unlock_level"),
                    source_note=str(body.get("source_note") or ""),
                    ingredients=ings,
                )
            return {"ok": True, "cosmetic": saved, "cosmetics": list_cosmetic_schemas(self.store)}

    def delete_cosmetic(self, schema_id: str) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            ok = delete_cosmetic_schema(self.store, schema_id)
            return {"ok": ok, "cosmetics": list_cosmetic_schemas(self.store)}

    def save_profession_entry(self, body: dict[str, Any]) -> dict[str, Any]:
        from economy import _CRAFT_PROFS, _GATHER_PROFS, canonical_profession_key

        known_profs = _GATHER_PROFS | _CRAFT_PROFS
        enforce_catalog = getattr(getattr(self, "game_spec", None), "game_id", "hunger") == "hunger"

        def _resolve_prof(raw_name: str) -> str:
            canon = canonical_profession_key(raw_name).strip().lower()
            if enforce_catalog and canon not in known_profs:
                raise ValueError(f"알 수 없는 직업 이름입니다: '{raw_name}'")
            return canon

        clear_all = bool(body.get("clear_all", False))
        replace_slots = bool(body.get("replace_slots", False))
        if isinstance(body.get("professions"), list):
            raw_list = body["professions"]
            if len(raw_list) > 2:
                raise ValueError("직업은 캐릭터당 최대 2개(채집 1 + 제작 1)까지 저장할 수 있습니다.")
            if not raw_list and not clear_all:
                raise ValueError("빈 직업 배열 요청은 거부되었습니다. 전체 장착 해제는 clear_all=True를 함께 전달하세요.")
            if raw_list and clear_all:
                raise ValueError("clear_all=True 요청에는 직업 항목을 함께 지정할 수 없습니다.")
            pairs: list[tuple[str, int]] = []
            seen_names: set[str] = set()
            with self._lock:
                self._sync_external()
                cur_map = {str(r["name"]).lower(): int(r["level"]) for r in self.economy.professions()}
                for entry in raw_list:
                    if not isinstance(entry, dict):
                        raise ValueError("각 직업 항목은 {name, level} 객체여야 합니다.")
                    raw_nm = str(entry.get("name") or "").strip()
                    if not raw_nm:
                        raise ValueError("직업 이름(name)이 비어 있습니다.")
                    nm = _resolve_prof(raw_nm)
                    if nm in seen_names:
                        raise ValueError("동일한 직업을 2개 슬롯에 중복 지정할 수 없습니다.")
                    seen_names.add(nm)
                    if "level" in entry and entry["level"] is not None:
                        lvl = entry["level"]
                        if isinstance(lvl, bool) or not isinstance(lvl, int) or not 1 <= lvl <= 300:
                            raise ValueError("직업 레벨은 1~300 사이의 정수여야 합니다.")
                    else:
                        lvl = cur_map.get(nm, 1)
                    pairs.append((nm, lvl))
                self.economy.set_equipped_professions(pairs, replace_slots=replace_slots or clear_all)
                self.store.invalidate_caches()
                return {"ok": True, "growth": self.get_growth()}

        has_legacy_keys = any(
            k in body for k in ("primary_profession", "secondary_profession", "primary_prof_level", "secondary_prof_level")
        )
        if has_legacy_keys or clear_all:
            def _chk_opt_lvl(key: str) -> int | None:
                if key not in body or body[key] is None:
                    return None
                v = body[key]
                if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 300:
                    raise ValueError("직업 레벨은 1~300 사이의 정수여야 합니다.")
                return v

            if "primary_profession" in body and body["primary_profession"] is not None and not isinstance(body["primary_profession"], str):
                raise ValueError("primary_profession 값은 문자열이어야 합니다.")
            if "secondary_profession" in body and body["secondary_profession"] is not None and not isinstance(body["secondary_profession"], str):
                raise ValueError("secondary_profession 값은 문자열이어야 합니다.")

            l1 = _chk_opt_lvl("primary_prof_level")
            l2 = _chk_opt_lvl("secondary_prof_level")
            if clear_all:
                p1_ne = bool(str(body.get("primary_profession") or "").strip())
                p2_ne = bool(str(body.get("secondary_profession") or "").strip())
                if p1_ne or p2_ne or l1 is not None or l2 is not None:
                    raise ValueError("clear_all=True 요청에는 직업 이름이나 레벨을 함께 지정할 수 없습니다.")

            with self._lock:
                self._sync_external()
                prof = self.store.profiles.active()
                cur_p1 = str(prof.primary_profession or "").strip().lower()
                cur_l1 = max(1, min(300, int(prof.primary_prof_level or 1)))
                cur_p2 = str(prof.secondary_profession or "").strip().lower()
                cur_l2 = max(1, min(300, int(prof.secondary_prof_level or 1)))

                if clear_all:
                    p1, eff_l1 = "", 1
                    p2, eff_l2 = "", 1
                else:
                    if "primary_profession" in body:
                        p1_raw = str(body.get("primary_profession") or "").strip()
                        if not p1_raw:
                            if l1 is not None:
                                raise ValueError("주 직업이 비어 있는 상태에서 primary_prof_level만 지정할 수 없습니다.")
                            p1, eff_l1 = "", 1
                        else:
                            p1 = _resolve_prof(p1_raw)
                            eff_l1 = l1 if l1 is not None else (cur_l1 if p1 == cur_p1 else 1)
                    else:
                        if not cur_p1 and l1 is not None:
                            raise ValueError("장착된 주 직업이 없어 primary_prof_level만 갱신할 수 없습니다.")
                        p1 = cur_p1
                        eff_l1 = l1 if l1 is not None else cur_l1

                    if "secondary_profession" in body:
                        p2_raw = str(body.get("secondary_profession") or "").strip()
                        if not p2_raw:
                            if l2 is not None:
                                raise ValueError("보조 직업이 비어 있는 상태에서 secondary_prof_level만 지정할 수 없습니다.")
                            p2, eff_l2 = "", 1
                        else:
                            p2 = _resolve_prof(p2_raw)
                            eff_l2 = l2 if l2 is not None else (cur_l2 if p2 == cur_p2 else 1)
                    else:
                        if not cur_p2 and l2 is not None:
                            raise ValueError("장착된 보조 직업이 없어 secondary_prof_level만 갱신할 수 없습니다.")
                        p2 = cur_p2
                        eff_l2 = l2 if l2 is not None else cur_l2

                if p1 and p1 == p2:
                    raise ValueError("동일한 직업을 2개 슬롯에 중복 지정할 수 없습니다.")
                pairs = []
                if p1:
                    pairs.append((p1, eff_l1))
                if p2:
                    pairs.append((p2, eff_l2))
                if not pairs and not clear_all:
                    raise ValueError("전체 직업 장착 해제는 clear_all=True를 함께 전달하세요.")
                self.economy.set_equipped_professions(pairs, replace_slots=True)
                self.store.invalidate_caches()
                return {"ok": True, "growth": self.get_growth()}

        raw_name = str(body.get("name") or "").strip()
        level = body.get("level")
        if not raw_name:
            raise ValueError("직업명(name)을 입력하세요.")
        name = _resolve_prof(raw_name)
        if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= 300:
            raise ValueError("직업 레벨은 1~300 사이의 정수여야 합니다.")
        with self._lock:
            self._sync_external()
            self.economy.save_profession(name, level)
            self.store.invalidate_caches()
            return {"ok": True, "growth": self.get_growth()}

    def save_xp_entry(self, body: dict[str, Any]) -> dict[str, Any]:
        level = body.get("level")
        cur_xp = body.get("current_xp")
        nxt_xp = body.get("next_xp")
        xp_pct = body.get("xp_pct")
        prestige = body.get("prestige_level")
        if all(v is None for v in (level, cur_xp, nxt_xp, xp_pct, prestige)):
            raise ValueError("변경할 경험치 또는 레벨 필드를 1개 이상 지정하세요.")
        if level is not None and (isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= 100):
            raise ValueError("레벨은 1~100 사이의 정수여야 합니다.")
        if cur_xp is not None and (isinstance(cur_xp, bool) or not isinstance(cur_xp, int) or cur_xp < 0):
            raise ValueError("current_xp는 0 이상의 정수여야 합니다.")
        if nxt_xp is not None and (isinstance(nxt_xp, bool) or not isinstance(nxt_xp, int) or nxt_xp <= 0):
            raise ValueError("next_xp는 1 이상의 정수여야 합니다.")
        if prestige is not None and (isinstance(prestige, bool) or not isinstance(prestige, int) or not 0 <= prestige <= 99):
            raise ValueError("prestige_level은 0~99 사이의 정수여야 합니다.")
        if xp_pct is not None and (
            isinstance(xp_pct, bool) or not isinstance(xp_pct, (int, float)) or not (0.0 <= float(xp_pct) <= 100.0)
        ):
            raise ValueError("xp_pct는 0~100 범위의 숫자여야 합니다.")
        with self._lock:
            self._sync_external()
            self.growth.save_xp_snapshot(
                level=level,
                current_xp=cur_xp,
                next_xp=nxt_xp,
                xp_pct=float(xp_pct) if isinstance(xp_pct, (int, float)) and not isinstance(xp_pct, bool) else None,
                prestige_level=prestige,
                source="web_manual",
            )
            self.store.invalidate_caches()
            return {"ok": True, "growth": self.get_growth()}

    def set_active_build(self, build_id: str) -> dict[str, Any]:
        if not build_id:
            raise ValueError("build_id가 필요합니다.")
        with self._lock:
            self.growth.set_active_build(build_id)
            return self.get_growth()

    def set_skill_rank(self, skill_id: str, rank: int) -> dict[str, Any]:
        if not skill_id or isinstance(rank, bool) or not isinstance(rank, int):
            raise ValueError("skill_id와 정수 rank가 필요합니다.")
        with self._lock:
            self.growth.set_user_skill_rank(skill_id, rank)
            return self.get_growth()

    # ------------------------------------------------------------------
    # Stash Capacity & Cleanup Planner (v0.7.4 — read-only advice)
    # ------------------------------------------------------------------
    def get_stash_cleanup(
        self,
        *,
        capacity: int | None = None,
        observed_used: int | None = None,
        target_free: int | None = None,
        protect_future_quests: bool | None = None,
        protect_high_value: bool | None = None,
        use_real_footprint: bool | None = None,
        full_stacks_only: bool | None = None,
        high_price: int | None = None,
    ) -> dict[str, Any]:
        hp = int(high_price) if high_price is not None else self.spec.recommendation.default_high_price
        with self._lock:
            self._sync_external()
            plan = plan_stash_cleanup(
                self.store,
                capacity=capacity,
                observed_used=observed_used,
                target_free=target_free,
                protect_future_quests=protect_future_quests,
                protect_high_value=protect_high_value,
                use_real_footprint=use_real_footprint,
                full_stacks_only=full_stacks_only,
                high_price=hp,
            )

            def _cand(c) -> dict[str, Any]:
                return {
                    **asdict(c),
                    "dispose_qty": c.remove_qty,
                    "keep_qty": c.keep_after_qty,
                    "slots_freed": c.freed_slots,
                    "est_value_formatted": format_currency(c.est_value, self.spec.currency),
                    "value_per_slot_formatted": format_currency(c.value_per_slot, self.spec.currency),
                }

            return {
                "profile_id": plan.profile_id,
                "profile_tag": plan.profile_tag,
                "config": get_stash_config(self.store),
                "capacity": plan.capacity,
                "bag_capacity": plan.bag_capacity,
                "bag_observed_used": plan.bag_observed_used,
                "bag_free_slots": plan.bag_free_slots,
                "registered_used_slots": plan.registered_used_slots,
                "observed_used_slots": plan.observed_used_slots,
                "effective_used_slots": plan.effective_used_slots,
                "unregistered_slot_gap": plan.unregistered_slot_gap,
                "current_free_slots": plan.current_free_slots,
                "target_free_slots": plan.target_free_slots,
                "slots_to_free": plan.slots_to_free,
                "recommended_free_slots": plan.recommended_free_slots,
                "shortfall_slots": plan.shortfall_slots,
                "total_est_value": plan.total_est_value,
                "total_est_value_formatted": format_currency(plan.total_est_value, self.spec.currency),
                "protect_future_quests": plan.protect_future_quests,
                "protect_high_value": plan.protect_high_value,
                "use_real_footprint": plan.use_real_footprint,
                "full_stacks_only": plan.full_stacks_only,
                "high_price": plan.high_price,
                "active_quest_slots": plan.active_quest_slots,
                "future_quest_slots": plan.future_quest_slots,
                "protected_slot_count": plan.protected_slot_count,
                "recommended": [_cand(c) for c in plan.recommended],
                "all_candidates": [_cand(c) for c in plan.all_candidates],
                "protected_items": [asdict(p) for p in plan.protected_items[:40]],
                "note": plan.note,
            }

    def update_stash_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("JSON 객체 본문이 필요합니다.")
        with self._lock:
            cap = _clean_optional_int(payload.get("capacity"), "capacity") if "capacity" in payload else None
            bcap = _clean_optional_int(payload.get("bag_capacity"), "bag_capacity") if "bag_capacity" in payload else None
            tgt = _clean_optional_int(payload.get("target_free"), "target_free") if "target_free" in payload else None
            pf = bool(payload["protect_future_quests"]) if "protect_future_quests" in payload else None
            ph = bool(payload["protect_high_value"]) if "protect_high_value" in payload else None
            uf = bool(payload["use_real_footprint"]) if "use_real_footprint" in payload else None
            fs = bool(payload["full_stacks_only"]) if "full_stacks_only" in payload else None
            cfg = save_stash_config(
                self.store,
                capacity=cap,
                bag_capacity=bcap,
                target_free=tgt,
                protect_future_quests=pf,
                protect_high_value=ph,
                use_real_footprint=uf,
                full_stacks_only=fs,
            )
            return {"config": cfg}

    # ------------------------------------------------------------------
    # Auto Quest Sync (v0.7.5) & High-Confidence Stock Sync (v0.8.0)
    # ------------------------------------------------------------------
    def auto_sync_quests_live(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            res = self._quest_sync.sync_once(force=True, allow_visible_non_foreground=True)
            _LOG.info(
                "API auto_sync_quests_live: ok=%s screen=%s observed=%d applied=%d skip=%s",
                res.ok, res.screen_type, res.observed_count, res.applied_count, res.skipped_reason,
            )
            return {
                "ok": res.ok,
                "screen_type": res.screen_type,
                "observed_count": res.observed_count,
                "confirmed_count": res.confirmed_count,
                "applied_count": res.applied_count,
                "batch_id": res.batch_id,
                "message": res.message,
                "elapsed_ms": res.elapsed_ms,
                "skipped_reason": res.skipped_reason,
            }

    def _serialize_stock_preview(self, prev) -> dict[str, Any]:
        safe_cands = getattr(prev, "safe_pocket_candidates", ()) or ()
        all_cands = (*prev.candidates, *safe_cands)
        all_held = (*prev.held_items, *(getattr(prev, "safe_pocket_held_items", ()) or ()))
        return {
            "profile_id": prev.profile_id,
            "profile_tag": prev.profile_tag,
            "place": prev.place,
            "pages_merged": prev.pages_merged,
            "total_visible_slots": prev.total_visible_slots,
            "occupied_slots": prev.occupied_slots,
            "occluded_slots": prev.occluded_slots,
            "unidentified_slots": prev.unidentified_slots,
            "safe_pocket_visible_slots": getattr(prev, "safe_pocket_visible_slots", 0),
            "safe_pocket_occupied_slots": getattr(prev, "safe_pocket_occupied_slots", 0),
            "safe_pocket_occluded_slots": getattr(prev, "safe_pocket_occluded_slots", 0),
            "safe_pocket_unidentified_slots": getattr(prev, "safe_pocket_unidentified_slots", 0),
            "held_items": [{"item_id": iid, "reason": rsn} for iid, rsn in all_held],
            "candidates": [asdict(c) for c in all_cands],
            "safe_pocket_candidates": [asdict(c) for c in safe_cands],
            "can_commit": bool((prev.draft is not None and prev.candidates) or safe_cands),
            "note": prev.note,
        }

    def get_stock_sync_preview(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            if (
                self._last_stock_preview is None
                or self._stock_sync_profile_id != self.store.active_profile_id
            ):
                return {"ok": True, "preview": None}
            return {"ok": True, "preview": self._serialize_stock_preview(self._last_stock_preview)}

    def inject_stock_sync_analysis(self, analysis, *, place: str | None = None) -> dict[str, Any]:
        """Accept a live desktop F4-scanned ScreenAnalysis into the companion preview accumulator."""
        with self._lock:
            self._sync_external()
            SHARED_INVENTORY_MIRROR.record_analysis(
                analysis,
                profile_id=self.store.active_profile_id,
                source="f4_scan",
            )
            stype = str(getattr(analysis, "screen_type", "") or "")
            eff_place = place or ("bag" if stype == "standalone_inventory" else "stash")
            if (
                self._stock_sync_acc.place != eff_place
                or self._stock_sync_profile_id != self.store.active_profile_id
            ):
                self._stock_sync_acc = StashPageAccumulator(eff_place)
                self._stock_sync_profile_id = self.store.active_profile_id
                self._last_stock_preview = None
            ok, merge_msg = self._stock_sync_acc.add_analysis(analysis)
            if not ok:
                return {"ok": False, "message": merge_msg, "preview": None}
            prev = build_stock_sync_preview(
                self.store,
                self._stock_sync_acc.rows,
                place=self._stock_sync_acc.place,
                pages_merged=self._stock_sync_acc.pages,
                source="screen",
                safe_pocket_rows=self._stock_sync_acc.safe_pocket_rows,
            )
            self._last_stock_preview = prev
            return {"ok": True, "message": merge_msg, "preview": self._serialize_stock_preview(prev)}

    def preview_stock_sync_live(self, *, place: str = "stash", reset: bool = False) -> dict[str, Any]:
        if place not in ("stash", "bag"):
            raise ValueError("place는 'stash' 또는 'bag'여야 합니다.")
        with self._lock:
            self._sync_external()
            if (
                reset
                or self._stock_sync_acc.place != place
                or self._stock_sync_profile_id != self.store.active_profile_id
            ):
                self._stock_sync_acc = StashPageAccumulator(place)
                self._stock_sync_profile_id = self.store.active_profile_id
                self._last_stock_preview = None

            if self._inventory_capture_provider is not None:
                analysis, cap_msg = self._inventory_capture_provider()
            else:
                analysis, cap_msg = capture_and_analyze_live_inventory(
                    self.store,
                    high_price=self.spec.recommendation.default_high_price,
                    allow_visible_non_foreground=True,
                )
            if analysis is None:
                _LOG.info("API preview_stock_sync_live skipped: %s", cap_msg)
                return {"ok": False, "message": cap_msg, "preview": None}

            SHARED_INVENTORY_MIRROR.record_analysis(
                analysis,
                profile_id=self.store.active_profile_id,
                source="web_scan",
            )

            ok, merge_msg = self._stock_sync_acc.add_analysis(analysis)
            if not ok:
                return {"ok": False, "message": merge_msg, "preview": None}

            prev = build_stock_sync_preview(
                self.store,
                self._stock_sync_acc.rows,
                place=self._stock_sync_acc.place,
                pages_merged=self._stock_sync_acc.pages,
                source="screen",
                safe_pocket_rows=self._stock_sync_acc.safe_pocket_rows,
            )
            self._last_stock_preview = prev
            return {
                "ok": True,
                "message": f"{merge_msg} {prev.note}".strip(),
                "preview": self._serialize_stock_preview(prev),
            }

    def commit_stock_sync_preview(self) -> dict[str, Any]:
        with self._lock:
            safe_cands = getattr(self._last_stock_preview, "safe_pocket_candidates", ()) if self._last_stock_preview else ()
            if self._last_stock_preview is None or (not self._last_stock_preview.candidates and not safe_cands):
                raise ValueError("반영할 고신뢰 동기화 미리보기가 없습니다. 먼저 화면을 스캔하세요.")
            changed = commit_stock_sync(self.store, self._last_stock_preview)
            place = self._last_stock_preview.place
            self._last_stock_preview = None
            self._stock_sync_acc.reset()
            return {
                "ok": True,
                "place": place,
                "changed": changed,
                "message": f"고신뢰 재고 동기화 반영 완료 ({changed}종 갱신 · 되돌리기 가능).",
                "stash_cleanup": self.get_stash_cleanup(),
            }

    def undo_stock_sync(self) -> dict[str, Any]:
        with self._lock:
            place, restored = undo_last_stock_sync(self.store)
            place_ko = "창고" if place == "stash" else ("금고" if place == "safe_pocket" else "가방")
            return {
                "ok": True,
                "place": place,
                "restored": restored,
                "message": f"최근 {place_ko} 재고 동기화를 되돌렸습니다 ({restored}종 복구).",
                "stash_cleanup": self.get_stash_cleanup(),
            }

    # ==================== v3.3.0 Secondary-Monitor 2D Inventory Grid Mirror Board ====================

    def get_mirror_board(self, *, high_price: int | None = None) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            raw_hp = self.store.get("hover.high_price", str(self.spec.recommendation.default_high_price))
            hp = (
                int(high_price)
                if high_price is not None
                else (int(raw_hp) if str(raw_hp).isdecimal() and int(raw_hp) >= 1 else self.spec.recommendation.default_high_price)
            )
            return SHARED_INVENTORY_MIRROR.build_board_payload(self.store, high_price=hp)

    def configure_mirror_board(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        with self._lock:
            self._sync_external()
            if "enabled" in payload:
                set_mirror_board_enabled(self.store, bool(payload.get("enabled")))
            if bool(payload.get("clear", False)):
                SHARED_INVENTORY_MIRROR.clear()
            scan_msg = ""
            if bool(payload.get("scan_now", False)) and is_mirror_board_enabled(self.store):
                if self._inventory_capture_provider is not None:
                    analysis, cap_msg = self._inventory_capture_provider()
                else:
                    analysis, cap_msg = capture_and_analyze_live_inventory(
                        self.store,
                        high_price=self.spec.recommendation.default_high_price,
                        allow_visible_non_foreground=True,
                    )
                if analysis is None:
                    scan_msg = str(cap_msg or "인벤토리 화면을 감지하지 못했습니다.")
                else:
                    SHARED_INVENTORY_MIRROR.record_analysis(
                        analysis,
                        profile_id=self.store.active_profile_id,
                        source="web_scan",
                    )
                    scan_msg = "현재 게임 인벤토리 격자를 보조 모니터 미러 보드로 불러왔습니다."
            board = self.get_mirror_board()
            if scan_msg:
                board["message"] = scan_msg
            return board

    # ==================== v0.9.0 Raid Briefing, Map Pin Calibration & Overlay Settings ====================

    def get_raid_briefing(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            brief = build_raid_briefing(self.store)
            brief["profile"] = _profile_to_dict(self.store.profiles.active())
            return brief

    def get_map_image_path(self, map_id: str) -> Path:
        fname = _MAP_IMAGE_FILES.get((map_id or "").strip().lower())
        if not fname:
            raise KeyError(f"지원하지 않는 지도 ID입니다: {map_id}")
        base = Path(__file__).resolve().parent.parent / "Import" / "지도"
        target = (base / fname).resolve()
        if not target.is_file() or not str(target).startswith(str(base.resolve())):
            raise KeyError(f"로컬 지도 이미지가 없습니다: {fname}")
        return target

    def get_map_pins(self, map_id: str) -> dict[str, Any]:
        mid = (map_id or "").strip().lower()
        if mid not in EXPEDITION_MAPS:
            raise KeyError(f"알 수 없는 원정 지도입니다: {map_id}")
        with self._lock:
            self._sync_external()
            pins, other_counts = resolve_map_quest_pins(self.store, mid, include_reference_when_empty=True)
            bookmarks = list_permanent_bookmarks(self.store, mid, session_nav=self.session_nav)
            temp_bookmarks = self.session_nav.list_temp_bookmarks(mid)
            ppos = self.session_nav.get_player_position(mid)
            info = EXPEDITION_MAPS[mid]
            try:
                has_img = self.get_map_image_path(mid).is_file()
            except KeyError:
                has_img = False
            def _pin_dict(p: Any) -> dict[str, Any]:
                is_user_ping = p.status == "user_bookmark"
                raw_cad = str(getattr(p, "cadence", "") or "")
                is_story = (not is_user_ping) and (
                    bool(p.chain_label and "#" in p.chain_label)
                    or p.quest_id.startswith("[메인]")
                ) and raw_cad not in ("일간", "일일", "주간", "월간", "반복")
                is_rep = (not is_user_ping) and (not is_story)
                cad_display = (
                    "내 핑"
                    if is_user_ping
                    else ("스토리" if is_story else ("일일" if raw_cad == "일간" else (raw_cad if raw_cad not in ("", "탐험") else "반복")))
                )
                pin_kind = "ping" if is_user_ping else ("repeatable" if is_rep else "story")
                color_hex = "#FF4757" if is_user_ping else ("#53B4FF" if is_rep else "#53F291")
                return {
                    "pin_id": p.pin_id,
                    "quest_id": p.quest_id,
                    "title_ko": p.title_ko,
                    "title_en": p.title_en,
                    "giver": p.giver,
                    "status": p.status,
                    "is_active": p.is_active,
                    "cadence": cad_display,
                    "pin_kind": pin_kind,
                    "is_repeatable": is_rep,
                    "color_hex": color_hex,
                    "nx": p.nx,
                    "ny": p.ny,
                    "landmark_ko": p.landmark_ko,
                    "landmark_en": p.landmark_en,
                    "precision": p.precision,
                    "chain_label": p.chain_label,
                    "summary_ko": p.summary_ko,
                    "tip_ko": p.tip_ko,
                    "stock_lines": list(p.stock_lines),
                    "source_note": p.source_note,
                }

            return {
                "map_id": mid,
                "name_ko": info.name_ko,
                "name_en": info.name_en,
                "has_image": has_img,
                "image_url": f"/api/maps/{mid}/image" if has_img else None,
                "other_maps_active": other_counts,
                "bookmark_categories": list(BOOKMARK_CATEGORIES.values()),
                "bookmarks": [b.to_dict() for b in bookmarks],
                "temp_bookmarks": [t.to_dict() for t in temp_bookmarks],
                "player_position": ppos.to_dict() if ppos is not None else None,
                "pins": [_pin_dict(p) for p in pins],
            }

    def save_map_pin_override(self, body: dict[str, Any]) -> dict[str, Any]:
        mid = str(body.get("map_id") or "").strip().lower()
        if mid not in EXPEDITION_MAPS:
            raise ValueError(f"올바른 원정 지도 ID가 아닙니다: {mid}")
        qid = str(body.get("quest_id") or "").strip()
        if not qid:
            raise ValueError("quest_id가 필요합니다.")
        try:
            nx = float(body.get("nx"))
            ny = float(body.get("ny"))
        except (TypeError, ValueError) as exc:
            raise ValueError("nx, ny는 0~1 사이 숫자여야 합니다.") from exc
        if not (0.01 <= nx <= 0.99 and 0.01 <= ny <= 0.99):
            raise ValueError("좌표는 지도 영역(0.01 ~ 0.99) 안쪽이어야 합니다.")
        label = str(body.get("label") or "").strip()[:80]
        raw_pin_id = str(body.get("pin_id") or "").strip()
        map_key = EXPEDITION_MAPS[mid].name_en

        # Resolve per-pin override key so multi-point quests (e.g. 4 watchtowers) calibrate individually!
        map_pins = [p for p in QUEST_MAP_PINS if p.map_id == mid and p.quest_id == qid]
        target_key = qid
        if raw_pin_id and any(p.pin_id == raw_pin_id for p in QUEST_MAP_PINS if p.map_id == mid):
            target_key = raw_pin_id
        elif len(map_pins) > 1:
            matched_pin = next(
                (p for p in map_pins if label and (p.title_ko == label or p.landmark_ko == label)),
                map_pins[0],
            )
            target_key = matched_pin.pin_id
        elif len(map_pins) == 1:
            target_key = map_pins[0].pin_id

        with self._lock:
            self._sync_external()
            pid = self.store.active_profile_id
            with self.store.db:
                existing = self.store.db.execute(
                    """SELECT bookmark_id FROM HA_MapBookmark
                       WHERE profile_id=? AND LOWER(map_key)=LOWER(?) AND related_quest_id=?
                       LIMIT 1""",
                    (pid, map_key, target_key),
                ).fetchone()
                if existing is None and target_key != qid and len(map_pins) <= 1:
                    existing = self.store.db.execute(
                        """SELECT bookmark_id FROM HA_MapBookmark
                           WHERE profile_id=? AND LOWER(map_key)=LOWER(?) AND related_quest_id=?
                           LIMIT 1""",
                        (pid, map_key, qid),
                    ).fetchone()
                if existing is not None:
                    self.store.db.execute(
                        """UPDATE HA_MapBookmark
                           SET pos_x=?, pos_y=?, related_quest_id=?,
                               label=CASE WHEN ?!='' THEN ? ELSE label END, source='user_calibrated'
                           WHERE bookmark_id=?""",
                        (nx, ny, target_key, label, label, int(existing["bookmark_id"])),
                    )
                else:
                    self.store.db.execute(
                        """INSERT INTO HA_MapBookmark(
                            profile_id, map_key, floor_level, category, label, color_hex,
                            pos_x, pos_y, related_quest_id, memo, source
                        ) VALUES(?, ?, 0, 'quest', ?, '#53F291', ?, ?, ?, '웹 지도에서 직접 보정한 퀘스트 위치', 'user_calibrated')""",
                        (pid, map_key, label or qid.split(" · ")[-1], nx, ny, target_key),
                    )
            self.store.invalidate_caches()
            _LOG.info("Map pin calibrated: map=%s key=%s -> (%.3f, %.3f)", mid, target_key, nx, ny)
            return {
                "ok": True,
                "pin_id": target_key,
                "message": f"핀 위치가 보정되었습니다 ({nx:.3f}, {ny:.3f}) · 다음 ] 지도 표시부터 즉시 적용됩니다.",
                "map": self.get_map_pins(mid),
            }

    def reset_map_pin_override(self, body: dict[str, Any]) -> dict[str, Any]:
        mid = str(body.get("map_id") or "").strip().lower()
        if mid not in EXPEDITION_MAPS:
            raise ValueError(f"올바른 원정 지도 ID가 아닙니다: {mid}")
        qid = str(body.get("quest_id") or "").strip()
        raw_pin_id = str(body.get("pin_id") or "").strip()
        if not qid and not raw_pin_id:
            raise ValueError("quest_id 또는 pin_id가 필요합니다.")
        map_key = EXPEDITION_MAPS[mid].name_en
        with self._lock:
            self._sync_external()
            pid = self.store.active_profile_id
            with self.store.db:
                if raw_pin_id:
                    cur = self.store.db.execute(
                        """DELETE FROM HA_MapBookmark
                           WHERE profile_id=? AND LOWER(map_key)=LOWER(?) AND related_quest_id=?""",
                        (pid, map_key, raw_pin_id),
                    )
                    deleted_cnt = int(cur.rowcount or 0)
                    # Also clean up legacy v3.3 quest-level override rows (related_quest_id == qid without '#idx')
                    if deleted_cnt == 0 and qid:
                        matched_pin = next((p for p in QUEST_MAP_PINS if p.pin_id == raw_pin_id), None)
                        if matched_pin is not None:
                            cur_leg = self.store.db.execute(
                                """DELETE FROM HA_MapBookmark
                                   WHERE profile_id=? AND LOWER(map_key)=LOWER(?)
                                     AND related_quest_id=? AND source='user_calibrated'
                                     AND (label=? OR label=? OR label='')""",
                                (pid, map_key, qid, matched_pin.title_ko, matched_pin.landmark_ko),
                            )
                            deleted_cnt += int(cur_leg.rowcount or 0)
                        if deleted_cnt == 0:
                            cur_leg2 = self.store.db.execute(
                                """DELETE FROM HA_MapBookmark
                                   WHERE profile_id=? AND LOWER(map_key)=LOWER(?)
                                     AND related_quest_id=? AND source='user_calibrated'""",
                                (pid, map_key, qid),
                            )
                            deleted_cnt += int(cur_leg2.rowcount or 0)
                else:
                    prefix = f"{mid}:{qid}#%"
                    cur = self.store.db.execute(
                        """DELETE FROM HA_MapBookmark
                           WHERE profile_id=? AND LOWER(map_key)=LOWER(?)
                             AND (related_quest_id=? OR related_quest_id LIKE ?)""",
                        (pid, map_key, qid, prefix),
                    )
                    deleted_cnt = int(cur.rowcount or 0)
            self.store.invalidate_caches()
            return {
                "ok": True,
                "deleted": deleted_cnt,
                "message": "기본 검증 좌표로 되돌렸습니다.",
                "map": self.get_map_pins(mid),
            }

    def list_map_bookmarks(self, map_id: str) -> dict[str, Any]:
        mid = (map_id or "").strip().lower()
        if mid not in EXPEDITION_MAPS:
            raise KeyError(f"알 수 없는 원정 지도입니다: {map_id}")
        with self._lock:
            self._sync_external()
            bms = list_permanent_bookmarks(self.store, mid, session_nav=self.session_nav)
            return {
                "map_id": mid,
                "categories": list(BOOKMARK_CATEGORIES.values()),
                "bookmarks": [b.to_dict() for b in bms],
            }

    def save_map_bookmark(self, body: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise ValueError("JSON 객체 본문이 필요합니다.")
        mid = str(body.get("map_id") or "").strip().lower()
        if mid not in EXPEDITION_MAPS:
            raise ValueError(f"올바른 원정 지도 ID가 아닙니다: {mid}")
        raw_bid = body.get("bookmark_id")
        bid = int(raw_bid) if (raw_bid is not None and str(raw_bid).strip() != "") else None
        with self._lock:
            self._sync_external()
            bm = save_permanent_bookmark(
                self.store,
                map_id=mid,
                nx=body.get("nx"),
                ny=body.get("ny"),
                label=str(body.get("label") or ""),
                category=str(body.get("category") or "landmark"),
                color_hex=str(body.get("color_hex") or ""),
                memo=str(body.get("memo") or ""),
                shared=bool(body.get("shared", True)),
                bookmark_id=bid,
                session_nav=self.session_nav,
            )
            action = "수정" if bid is not None else "추가"
            _LOG.info("Permanent map bookmark %s: id=%d map=%s label=%s (%.3f, %.3f)", action, bm.bookmark_id, mid, bm.label, bm.nx, bm.ny)
            return {
                "ok": True,
                "bookmark": bm.to_dict(),
                "message": f"영구 북마크 '{bm.label}'을(를) {action}했습니다 ({bm.bearing_ko} {bm.bearing_deg}°) · 인게임 ] 지도에도 즉시 표시됩니다.",
                "map": self.get_map_pins(mid),
            }

    def delete_map_bookmark(self, bookmark_id: int, *, map_id: str = "") -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            row = self.store.db.execute(
                "SELECT map_key FROM HA_MapBookmark WHERE bookmark_id=? AND source='user_bookmark'",
                (int(bookmark_id),),
            ).fetchone()
            ok = delete_permanent_bookmark(self.store, int(bookmark_id))
            if not ok:
                raise KeyError(f"삭제할 영구 북마크를 찾지 못했습니다: {bookmark_id}")
            resolved_mid = (map_id or "").strip().lower()
            if not resolved_mid and row is not None:
                mk = str(row["map_key"] or "").strip().lower()
                for mid_k, info in EXPEDITION_MAPS.items():
                    if info.name_en.lower() == mk or mid_k == mk:
                        resolved_mid = mid_k
                        break
            payload: dict[str, Any] = {
                "ok": True,
                "deleted_id": int(bookmark_id),
                "message": "영구 북마크를 삭제했습니다.",
            }
            if resolved_mid in EXPEDITION_MAPS:
                payload["map"] = self.get_map_pins(resolved_mid)
            return payload

    def save_map_temp_bookmark(self, body: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise ValueError("JSON 객체 본문이 필요합니다.")
        mid = str(body.get("map_id") or "").strip().lower()
        if mid not in EXPEDITION_MAPS:
            raise ValueError(f"올바른 원정 지도 ID가 아닙니다: {mid}")
        with self._lock:
            tbm = self.session_nav.add_temp_bookmark(
                map_id=mid,
                nx=body.get("nx"),
                ny=body.get("ny"),
                label=str(body.get("label") or ""),
                memo=str(body.get("memo") or ""),
                activate_map=bool(body.get("activate_map", False)),
            )
            return {
                "ok": True,
                "temp_bookmark": tbm.to_dict(),
                "message": f"이번 세션 임시 북마크 '{tbm.label}'을(를) 추가했습니다 ({tbm.bearing_ko} {tbm.bearing_deg}°) · 인게임 지도 & 방향 HUD에 즉시 반영됩니다.",
                "map": self.get_map_pins(mid),
            }

    def delete_map_temp_bookmark(self, temp_id: int) -> dict[str, Any]:
        with self._lock:
            removed = self.session_nav.delete_temp_bookmark(int(temp_id))
            if removed is None:
                raise KeyError(f"삭제할 임시 북마크를 찾지 못했습니다: {temp_id}")
            payload: dict[str, Any] = {
                "ok": True,
                "deleted_id": int(temp_id),
                "message": f"임시 북마크 '{removed.label}'을(를) 삭제했습니다.",
            }
            if removed.map_id in EXPEDITION_MAPS:
                payload["map"] = self.get_map_pins(removed.map_id)
            return payload

    def clear_map_temp_bookmarks(self, map_id: str) -> dict[str, Any]:
        mid = (map_id or "").strip().lower()
        if mid not in EXPEDITION_MAPS:
            raise ValueError(f"올바른 원정 지도 ID가 아닙니다: {mid}")
        with self._lock:
            cleared = self.session_nav.clear_temp_bookmarks(mid)
            return {
                "ok": True,
                "cleared": cleared,
                "message": f"임시 북마크 {cleared}개를 모두 지웠습니다.",
                "map": self.get_map_pins(mid),
            }

    def get_overlay_settings(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            raw_price = self.store.get("hover.price.v1", str(DEFAULT_PRICE))
            high_price = int(raw_price) if str(raw_price).isdecimal() and int(raw_price) >= 1 else DEFAULT_PRICE
            raw_pct = self.store.get("overlay.future_alpha.v1", "70")
            future_alpha_pct = int(raw_pct) if str(raw_pct).isdecimal() else 70
            future_alpha_pct = max(10, min(100, future_alpha_pct))
            raw_compact = self.store.get("overlay.hover_compact.v1", "1")
            hover_compact = str(raw_compact).strip().lower() not in ("0", "false", "no", "off")
            raw_skin = self.store.get(HOVER_SKIN_KEY, "")
            hover_skin = normalize_hover_skin(
                raw_skin if raw_skin else (DEFAULT_HOVER_SKIN if hover_compact else "full"),
                hover_compact=hover_compact,
            )
            mastery_alpha_pct = clamp_mastery_alpha_pct(
                self.store.get(MASTERY_OVERLAY_ALPHA_KEY, str(DEFAULT_MASTERY_OVERLAY_ALPHA_PCT))
            )
            capture_visible = str(
                self.store.get(OVERLAY_CAPTURE_VISIBLE_SETTING, "0")
            ).strip().lower() in ("1", "true", "yes", "on")
            raw_prot_prof = self.store.get("overlay.protect_prof_mats.v1", "0")
            protect_prof_mats = str(raw_prot_prof).strip().lower() in ("1", "true", "yes", "on")
            onboarding_dismissed = str(self.store.get("onboarding.dismissed.v1", "0")).strip().lower() in ("1", "true", "yes", "on")
            radial_key = normalize_radial_key(self.store.get(RADIAL_KEY_SETTING, DEFAULT_RADIAL_KEY))
            map_bookmark_key = normalize_map_bookmark_key(
                self.store.get(MAP_BOOKMARK_KEY_SETTING, DEFAULT_MAP_BOOKMARK_KEY)
            )
            map_temp_bookmark_key = normalize_map_temp_bookmark_key(
                self.store.get(MAP_TEMP_BOOKMARK_KEY_SETTING, DEFAULT_MAP_TEMP_BOOKMARK_KEY)
            )
            map_bookmark_delete_key = normalize_map_bookmark_delete_key(
                self.store.get(MAP_BOOKMARK_DELETE_KEY_SETTING, DEFAULT_MAP_BOOKMARK_DELETE_KEY)
            )
            map_auto_open = str(
                self.store.get(MAP_AUTO_OPEN_SETTING, "1" if DEFAULT_MAP_AUTO_OPEN else "0")
            ).strip().lower() not in ("0", "false", "no", "off")
            compass_hud_enabled = str(
                self.store.get(COMPASS_HUD_ENABLED_SETTING, "1" if DEFAULT_COMPASS_HUD_ENABLED else "0")
            ).strip().lower() not in ("0", "false", "no", "off")
            raw_c_pings = self.store.get("overlay.compass_show_pings.v1", "")
            raw_c_story = self.store.get("overlay.compass_show_story.v1", "")
            raw_c_daily = self.store.get("overlay.compass_show_daily.v1", "")
            if raw_c_pings != "" or raw_c_story != "" or raw_c_daily != "":
                compass_show_pings = str(raw_c_pings if raw_c_pings != "" else "1").strip().lower() not in ("0", "false", "no", "off")
                compass_show_story = str(raw_c_story if raw_c_story != "" else "0").strip().lower() not in ("0", "false", "no", "off")
                compass_show_daily = str(raw_c_daily if raw_c_daily != "" else "0").strip().lower() not in ("0", "false", "no", "off")
            else:
                raw_c_mode = str(self.store.get("overlay.compass_filter_mode.v1", "")).strip().lower()
                if raw_c_mode == "story":
                    compass_show_pings, compass_show_story, compass_show_daily = False, True, False
                elif raw_c_mode == "daily":
                    compass_show_pings, compass_show_story, compass_show_daily = False, False, True
                elif raw_c_mode in ("all_split", "all"):
                    compass_show_pings, compass_show_story, compass_show_daily = True, True, True
                elif raw_c_mode in ("none", "off"):
                    compass_show_pings, compass_show_story, compass_show_daily = False, False, False
                else:
                    compass_show_pings, compass_show_story, compass_show_daily = True, False, False
            if (compass_show_pings, compass_show_story, compass_show_daily) == (True, False, False):
                compass_filter_mode = "pings"
            elif (compass_show_pings, compass_show_story, compass_show_daily) == (False, True, False):
                compass_filter_mode = "story"
            elif (compass_show_pings, compass_show_story, compass_show_daily) == (False, False, True):
                compass_filter_mode = "daily"
            elif (compass_show_pings, compass_show_story, compass_show_daily) == (True, True, True):
                compass_filter_mode = "all_split"
            elif (compass_show_pings, compass_show_story, compass_show_daily) == (False, False, False):
                compass_filter_mode = "none"
            else:
                compass_filter_mode = "custom"
            compass_show_quests = bool(compass_show_story or compass_show_daily)
            from compass_overlay import (
                COMPASS_RENDER_MODE_SETTING,
                DEFAULT_COMPASS_RENDER_MODE,
                VALID_COMPASS_RENDER_MODES,
                normalize_compass_render_mode,
            )

            compass_mode = normalize_compass_render_mode(
                self.store.get(COMPASS_RENDER_MODE_SETTING, DEFAULT_COMPASS_RENDER_MODE)
            )
            raw_hk_hud = self.store.get(HOTKEY_HUD_ENABLED_KEY, "")
            if raw_hk_hud == "":
                raw_hk_hud = self.store.get("overlay.hotkey_hud_enabled.v1", "0")
            hotkey_hud_enabled = str(raw_hk_hud).strip().lower() not in (
                "0", "false", "no", "off"
            )
            hotkey_hud_alpha_pct = clamp_hud_alpha_pct(
                self.store.get(HOTKEY_HUD_ALPHA_KEY, str(DEFAULT_HOTKEY_HUD_ALPHA_PCT))
            )
            hotkey_hud_auto_collapse_sec = clamp_hud_auto_collapse_sec(
                self.store.get(HOTKEY_HUD_AUTO_COLLAPSE_KEY, str(DEFAULT_HOTKEY_HUD_AUTO_COLLAPSE_SEC))
            )
            hotkey_hud_corner = normalize_hud_corner(
                self.store.get(HOTKEY_HUD_CORNER_KEY, DEFAULT_HOTKEY_HUD_CORNER)
            )
            engine = self.store.get("vision.engine.v1", "opencv_v2")
            from core.game_pack import load_launcher_config, normalize_ui_language

            raw_ui_lang = str(self.store.get("ui.language.v1", "") or "").strip()
            ui_language = normalize_ui_language(raw_ui_lang or load_launcher_config().ui_language)
            ux_preset = str(self.store.get("overlay.ux_preset.v1", "smart")).strip().lower()
            if ux_preset not in ("minimal", "smart", "detailed"):
                ux_preset = "smart"
            slot_display_mode = str(self.store.get("overlay.slot_display_mode.v1", "context")).strip().lower()
            hover_density = str(self.store.get("overlay.hover_density.v1", "smart")).strip().lower()
            focus_mode_enabled = str(self.store.get("overlay.focus_mode.v1", "1")).strip().lower() not in ("0", "false", "no", "off")
            track_prof_slots = str(self.store.get("overlay.track_prof_slots.v1", "0")).strip().lower() in ("1", "true", "yes", "on")
            track_cosmetic_slots = str(self.store.get("overlay.track_cosmetic_slots.v1", "0")).strip().lower() in ("1", "true", "yes", "on")
            compass_primary_only = str(self.store.get("overlay.compass_primary_only.v1", "1")).strip().lower() not in ("0", "false", "no", "off")
            compass_show_bookmarks = str(self.store.get("overlay.compass_show_bookmarks.v1", "0")).strip().lower() in ("1", "true", "yes", "on")
            detail_hold_key = str(self.store.get("overlay.detail_hold_key.v1", "alt")).strip().lower()
            help_hold_key = str(self.store.get("overlay.help_hold_key.v1", "alt_slash")).strip().lower()
            smart_migration_prompt = str(self.store.get("overlay.smart_migration_prompt.v1", "0")).strip().lower() in ("1", "true", "yes", "on")
            return {
                "ux_preset": ux_preset,
                "ux_preset_options": [
                    {"key": "minimal", "label": "미니멀 (Minimal · 필수 정보만 1줄)"},
                    {"key": "smart", "label": "스마트 (Smart · 상황별 자동 · 권장)"},
                    {"key": "detailed", "label": "상세 (Detailed · 전체 분류·4~5줄 카드)"},
                ],
                "smart_migration_prompt": smart_migration_prompt,
                "slot_display_mode": slot_display_mode,
                "hover_density": hover_density,
                "focus_mode_enabled": focus_mode_enabled,
                "track_prof_slots": track_prof_slots,
                "track_cosmetic_slots": track_cosmetic_slots,
                "detail_hold_key": detail_hold_key,
                "help_hold_key": help_hold_key,
                "compass_primary_only": compass_primary_only,
                "compass_show_bookmarks": compass_show_bookmarks,
                "ui_language": ui_language,
                "ui_language_options": [
                    {"key": "ko", "label": "한국어 (Korean)"},
                    {"key": "en", "label": "English"},
                    {"key": "zh", "label": "简体中文 (Chinese)"},
                    {"key": "ja", "label": "日本語 (Japanese)"},
                ],
                "high_price": high_price,
                "future_alpha_pct": future_alpha_pct,
                "hover_compact": hover_compact,
                "hover_skin": hover_skin,
                "hover_skin_options": [
                    {"key": k, "label": v} for k, v in HOVER_SKIN_OPTIONS.items()
                ],
                "mastery_alpha_pct": mastery_alpha_pct,
                "capture_visible": capture_visible,
                "protect_prof_mats": protect_prof_mats,
                "onboarding_dismissed": onboarding_dismissed,
                "loc_connected": bool(self.store.get("loc_source", "") or self.store.get("loc_hash", "")),
                "loc_source": str(self.store.get("loc_source", "") or ""),
                "loc_mode": str(self.store.get("loc_mode", "") or ""),
                "loc_selected_path": str(self.store.get("loc_selected_path", "") or self.store.get("loc_source", "") or ""),
                "loc_selected_name": str(self.store.get("loc_selected_name", "") or ""),
                "loc_selected_entry": str(self.store.get("loc_selected_entry", "") or ""),
                "loc_origin": str(self.store.get("loc_origin", "") or ""),
                "loc_last_summary": str(self.store.get("loc_last_summary", "") or ""),
                "radial_key": radial_key,
                "radial_key_options": [
                    {"key": k, "label": v["label"], "short": v["short"], "kind": v.get("kind", "keyboard")}
                    for k, v in RADIAL_KEY_PRESETS.items()
                ],
                "map_bookmark_key": map_bookmark_key,
                "map_bookmark_key_options": [
                    {"key": k, "label": v["label"], "short": v["short"]}
                    for k, v in MAP_BOOKMARK_KEY_PRESETS.items()
                ],
                "map_temp_bookmark_key": map_temp_bookmark_key,
                "map_temp_bookmark_key_options": [
                    {"key": k, "label": v["label"], "short": v["short"]}
                    for k, v in MAP_TEMP_BOOKMARK_KEY_PRESETS.items()
                ],
                "map_bookmark_delete_key": map_bookmark_delete_key,
                "map_bookmark_delete_key_options": [
                    {"key": k, "label": v["label"], "short": v["short"]}
                    for k, v in MAP_BOOKMARK_DELETE_KEY_PRESETS.items()
                ],
                "map_auto_open": map_auto_open,
                "compass_hud_enabled": compass_hud_enabled,
                "compass_filter_mode": compass_filter_mode,
                "compass_filter_mode_options": [
                    {"key": "pings", "label": "내 핑만 (기본 · 임시 핑 · 영구 북마크만 깔끔하게 표시)"},
                    {"key": "story", "label": "스토리 퀘스트만 (초록 Q!)"},
                    {"key": "daily", "label": "일일 · 주간 · 반복 퀘스트만 (파랑)"},
                    {"key": "all_split", "label": "전체 2단 분리 (1단 핑/스토리 · 2단 일퀘/주간)"},
                    {"key": "custom", "label": "사용자 직접 조합 (아래 체크박스 선택)"},
                ],
                "compass_show_pings": compass_show_pings,
                "compass_show_story": compass_show_story,
                "compass_show_daily": compass_show_daily,
                "compass_show_quests": compass_show_quests,
                "compass_mode": compass_mode,
                "compass_mode_options": list(VALID_COMPASS_RENDER_MODES),
                "hotkey_hud_enabled": hotkey_hud_enabled,
                "hotkey_hud_alpha_pct": hotkey_hud_alpha_pct,
                "hotkey_hud_auto_collapse_sec": hotkey_hud_auto_collapse_sec,
                "hotkey_hud_corner": hotkey_hud_corner,
                "hotkey_hud_corner_options": [
                    {"key": k, "label": v} for k, v in HOTKEY_HUD_CORNERS.items()
                ],
                "vision_engine": engine,
            }

    def update_overlay_settings(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            with self.store.db:
                raw_preset = body.get("apply_preset") or body.get("ux_preset")
                if raw_preset is not None:
                    norm_p = str(raw_preset).strip().lower()
                    if norm_p not in ("minimal", "smart", "detailed"):
                        norm_p = "smart"
                    self.store.set("overlay.ux_preset.v1", norm_p)
                    if "apply_preset" in body:
                        if norm_p == "minimal":
                            self.store.set("overlay.slot_display_mode.v1", "minimal")
                            self.store.set("overlay.hover_density.v1", "minimal")
                            self.store.set("overlay.hover_compact.v1", "1")
                            self.store.set("overlay.focus_mode.v1", "1")
                            self.store.set(HOTKEY_HUD_ENABLED_KEY, "0")
                            self.store.set("overlay.compass_primary_only.v1", "1")
                            self.store.set("overlay.compass_show_bookmarks.v1", "0")
                        elif norm_p == "detailed":
                            self.store.set("overlay.slot_display_mode.v1", "detailed")
                            self.store.set("overlay.hover_density.v1", "detailed")
                            self.store.set("overlay.hover_compact.v1", "0")
                            self.store.set("overlay.focus_mode.v1", "0")
                            self.store.set(HOTKEY_HUD_ENABLED_KEY, "1")
                            self.store.set("overlay.compass_primary_only.v1", "0")
                            self.store.set("overlay.compass_show_bookmarks.v1", "1")
                        else:
                            self.store.set("overlay.slot_display_mode.v1", "context")
                            self.store.set("overlay.hover_density.v1", "smart")
                            self.store.set("overlay.hover_compact.v1", "1")
                            self.store.set("overlay.focus_mode.v1", "1")
                            self.store.set(HOTKEY_HUD_ENABLED_KEY, "0")
                            self.store.set("overlay.compass_primary_only.v1", "1")
                            self.store.set("overlay.compass_show_bookmarks.v1", "0")
                        self.store.set("overlay.smart_migration_prompt.v1", "0")
                if "smart_migration_prompt" in body:
                    self.store.set("overlay.smart_migration_prompt.v1", "1" if bool(body["smart_migration_prompt"]) else "0")
                if body.get("dismiss_smart_prompt"):
                    self.store.set("overlay.smart_migration_prompt.v1", "0")
                if "slot_display_mode" in body:
                    sdm = str(body["slot_display_mode"]).strip().lower()
                    self.store.set("overlay.slot_display_mode.v1", sdm if sdm in ("minimal", "context", "detailed") else "context")
                if "hover_density" in body:
                    hd = str(body["hover_density"]).strip().lower()
                    hd = hd if hd in ("minimal", "smart", "detailed") else "smart"
                    self.store.set("overlay.hover_density.v1", hd)
                    self.store.set("overlay.hover_compact.v1", "0" if hd == "detailed" else "1")
                if "focus_mode_enabled" in body:
                    self.store.set("overlay.focus_mode.v1", "1" if bool(body["focus_mode_enabled"]) else "0")
                if "track_prof_slots" in body:
                    self.store.set("overlay.track_prof_slots.v1", "1" if bool(body["track_prof_slots"]) else "0")
                if "track_cosmetic_slots" in body:
                    self.store.set("overlay.track_cosmetic_slots.v1", "1" if bool(body["track_cosmetic_slots"]) else "0")
                if "detail_hold_key" in body:
                    dhk = str(body["detail_hold_key"]).strip().lower()
                    self.store.set("overlay.detail_hold_key.v1", dhk if dhk in ("alt", "shift", "ctrl", "v", "off") else "alt")
                if "help_hold_key" in body:
                    hhk = str(body["help_hold_key"]).strip().lower()
                    self.store.set("overlay.help_hold_key.v1", hhk if hhk in ("alt_slash", "f1", "off") else "alt_slash")
                if "compass_primary_only" in body:
                    self.store.set("overlay.compass_primary_only.v1", "1" if bool(body["compass_primary_only"]) else "0")
                if "compass_show_bookmarks" in body:
                    self.store.set("overlay.compass_show_bookmarks.v1", "1" if bool(body["compass_show_bookmarks"]) else "0")
                if "ui_language" in body:
                    from core.game_pack import normalize_ui_language, save_launcher_config

                    norm_lang = normalize_ui_language(body["ui_language"])
                    self.store.set("ui.language.v1", norm_lang)
                    try:
                        save_launcher_config(ui_language=norm_lang, config_path=self._launcher_config_path)
                    except Exception:
                        pass
                if "high_price" in body:
                    val = body["high_price"]
                    if isinstance(val, bool) or not isinstance(val, int) or not 1 <= val <= 999_999_999:
                        raise ValueError("high_price는 1~999,999,999 사이의 정수여야 합니다.")
                    self.store.set("hover.price.v1", str(val))
                if "future_alpha_pct" in body:
                    pct = body["future_alpha_pct"]
                    if isinstance(pct, bool) or not isinstance(pct, int) or not 10 <= pct <= 100:
                        raise ValueError("future_alpha_pct는 10~100 사이의 정수(%)여야 합니다.")
                    self.store.set("overlay.future_alpha.v1", str(pct))
                if "hover_skin" in body:
                    hs = str(body["hover_skin"]).strip().lower()
                    if hs not in HOVER_SKIN_OPTIONS:
                        raise ValueError(f"지원하지 않는 호버 스킨 모드입니다: {hs}")
                    self.store.set(HOVER_SKIN_KEY, hs)
                    if "hover_compact" not in body and hs in ("stamp", "compact", "full"):
                        self.store.set("overlay.hover_compact.v1", "0" if hs == "full" else "1")
                if "hover_compact" in body:
                    hc_bool = bool(body["hover_compact"])
                    self.store.set("overlay.hover_compact.v1", "1" if hc_bool else "0")
                    if "hover_skin" not in body:
                        prev_hs = str(self.store.get(HOVER_SKIN_KEY, "")).strip().lower()
                        if not hc_bool:
                            self.store.set(HOVER_SKIN_KEY, "full")
                        elif prev_hs == "full":
                            self.store.set(HOVER_SKIN_KEY, DEFAULT_HOVER_SKIN)
                if "mastery_alpha_pct" in body:
                    mpct = body["mastery_alpha_pct"]
                    if isinstance(mpct, bool) or not isinstance(mpct, int) or not 35 <= mpct <= 95:
                        raise ValueError("mastery_alpha_pct는 35~95 사이의 정수(%)여야 합니다.")
                    self.store.set(MASTERY_OVERLAY_ALPHA_KEY, str(mpct))
                if "capture_visible" in body:
                    cvis = bool(body["capture_visible"])
                    self.store.set(OVERLAY_CAPTURE_VISIBLE_SETTING, "1" if cvis else "0")
                    set_overlay_capture_visible(cvis)
                if "protect_prof_mats" in body:
                    self.store.set("overlay.protect_prof_mats.v1", "1" if bool(body["protect_prof_mats"]) else "0")
                if "onboarding_dismissed" in body:
                    self.store.set("onboarding.dismissed.v1", "1" if bool(body["onboarding_dismissed"]) else "0")
                if "radial_key" in body:
                    rk = str(body["radial_key"]).strip().lower()
                    if rk not in RADIAL_KEY_PRESETS:
                        raise ValueError(f"지원하지 않는 라디얼 휠 키입니다: {rk}")
                    self.store.set(RADIAL_KEY_SETTING, rk)
                if "map_bookmark_key" in body:
                    bmk = str(body["map_bookmark_key"]).strip().lower()
                    if bmk not in MAP_BOOKMARK_KEY_PRESETS:
                        raise ValueError(f"지원하지 않는 지도 북마크 단축키입니다: {bmk}")
                    self.store.set(MAP_BOOKMARK_KEY_SETTING, bmk)
                if "map_temp_bookmark_key" in body:
                    tbmk = str(body["map_temp_bookmark_key"]).strip().lower()
                    if tbmk not in MAP_TEMP_BOOKMARK_KEY_PRESETS:
                        raise ValueError(f"지원하지 않는 임시 북마크 단축키입니다: {tbmk}")
                    self.store.set(MAP_TEMP_BOOKMARK_KEY_SETTING, tbmk)
                if "map_bookmark_delete_key" in body:
                    dbmk = str(body["map_bookmark_delete_key"]).strip().lower()
                    if dbmk not in MAP_BOOKMARK_DELETE_KEY_PRESETS:
                        raise ValueError(f"지원하지 않는 북마크 삭제 단축키입니다: {dbmk}")
                    self.store.set(MAP_BOOKMARK_DELETE_KEY_SETTING, dbmk)
                if "map_auto_open" in body:
                    self.store.set(MAP_AUTO_OPEN_SETTING, "1" if bool(body["map_auto_open"]) else "0")
                if "compass_hud_enabled" in body:
                    self.store.set(COMPASS_HUD_ENABLED_SETTING, "1" if bool(body["compass_hud_enabled"]) else "0")
                has_granular_c = any(
                    k in body
                    for k in ("compass_filter_mode", "compass_show_pings", "compass_show_story", "compass_show_daily")
                )
                if has_granular_c or "compass_show_quests" in body:
                    cur_p = str(self.store.get("overlay.compass_show_pings.v1", "1")).strip().lower() not in ("0", "false", "no", "off")
                    cur_s = str(self.store.get("overlay.compass_show_story.v1", "0")).strip().lower() not in ("0", "false", "no", "off")
                    cur_d = str(self.store.get("overlay.compass_show_daily.v1", "0")).strip().lower() not in ("0", "false", "no", "off")
                    if "compass_filter_mode" in body:
                        fm = str(body["compass_filter_mode"] or "").strip().lower()
                        if fm == "pings":
                            cur_p, cur_s, cur_d = True, False, False
                        elif fm == "story":
                            cur_p, cur_s, cur_d = False, True, False
                        elif fm == "daily":
                            cur_p, cur_s, cur_d = False, False, True
                        elif fm in ("all_split", "all"):
                            cur_p, cur_s, cur_d = True, True, True
                        elif fm in ("none", "off"):
                            cur_p, cur_s, cur_d = False, False, False
                    if "compass_show_pings" in body:
                        cur_p = bool(body["compass_show_pings"])
                    if "compass_show_story" in body:
                        cur_s = bool(body["compass_show_story"])
                    if "compass_show_daily" in body:
                        cur_d = bool(body["compass_show_daily"])
                    if not has_granular_c and "compass_show_quests" in body:
                        sq = bool(body["compass_show_quests"])
                        cur_s, cur_d = sq, sq
                    if (cur_p, cur_s, cur_d) == (True, False, False):
                        norm_fm = "pings"
                    elif (cur_p, cur_s, cur_d) == (False, True, False):
                        norm_fm = "story"
                    elif (cur_p, cur_s, cur_d) == (False, False, True):
                        norm_fm = "daily"
                    elif (cur_p, cur_s, cur_d) == (True, True, True):
                        norm_fm = "all_split"
                    elif (cur_p, cur_s, cur_d) == (False, False, False):
                        norm_fm = "none"
                    else:
                        norm_fm = "custom"
                    self.store.set("overlay.compass_show_pings.v1", "1" if cur_p else "0")
                    self.store.set("overlay.compass_show_story.v1", "1" if cur_s else "0")
                    self.store.set("overlay.compass_show_daily.v1", "1" if cur_d else "0")
                    self.store.set("overlay.compass_filter_mode.v1", norm_fm)
                    self.store.set(COMPASS_SHOW_QUESTS_SETTING, "1" if (cur_s or cur_d) else "0")
                if "compass_mode" in body:
                    from compass_overlay import (
                        COMPASS_RENDER_MODE_SETTING,
                        VALID_COMPASS_RENDER_MODES,
                    )

                    cm = str(body["compass_mode"] or "").strip().lower()
                    if cm not in VALID_COMPASS_RENDER_MODES:
                        raise ValueError(f"지원하지 않는 나침반 HUD 렌더링 모드입니다: {cm}")
                    self.store.set(COMPASS_RENDER_MODE_SETTING, cm)
                if "hotkey_hud_enabled" in body:
                    self.store.set(HOTKEY_HUD_ENABLED_KEY, "1" if bool(body["hotkey_hud_enabled"]) else "0")
                if "hotkey_hud_alpha_pct" in body:
                    hpct = body["hotkey_hud_alpha_pct"]
                    if isinstance(hpct, bool) or not isinstance(hpct, int) or not 20 <= hpct <= 95:
                        raise ValueError("hotkey_hud_alpha_pct는 20~95 사이의 정수(%)여야 합니다.")
                    self.store.set(HOTKEY_HUD_ALPHA_KEY, str(hpct))
                if "hotkey_hud_auto_collapse_sec" in body:
                    csec = body["hotkey_hud_auto_collapse_sec"]
                    if isinstance(csec, bool) or not isinstance(csec, int) or not 0 <= csec <= 30:
                        raise ValueError("hotkey_hud_auto_collapse_sec는 0~30 사이의 정수(초)여야 합니다.")
                    self.store.set(HOTKEY_HUD_AUTO_COLLAPSE_KEY, str(csec))
                if "hotkey_hud_corner" in body:
                    hc = str(body["hotkey_hud_corner"]).strip().lower()
                    if hc not in HOTKEY_HUD_CORNERS:
                        raise ValueError(f"지원하지 않는 단축키 HUD 위치입니다: {hc}")
                    self.store.set(HOTKEY_HUD_CORNER_KEY, hc)
                if "vision_engine" in body:
                    eng = str(body["vision_engine"]).strip()
                    if eng not in ("legacy", "opencv_v2"):
                        raise ValueError("vision_engine은 'legacy' 또는 'opencv_v2'여야 합니다.")
                    self.store.set("vision.engine.v1", eng)
            self.store.invalidate_caches()
            return {"ok": True, "settings": self.get_overlay_settings()}

    def get_shop_passive_status(self) -> dict[str, Any]:
        """Return live passively observed merchant multipliers & restock countdowns."""
        with self._lock:
            self._sync_external()
            SHARED_SHOP_TRACKER.drain_to_store(self.store)
            return SHARED_SHOP_TRACKER.to_api_dict()

    # ==================== v2.3.0 3-Tier Hybrid AI Command Assistant ====================

    def get_ai_config(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return get_ai_config(self.store)

    def update_ai_config(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return save_ai_config(self.store, body)

    def plan_ai_command(self, body: dict[str, Any]) -> dict[str, Any]:
        prompt = str(body.get("prompt") or "").strip()
        mode = str(body.get("mode") or "local").strip().lower()
        if not prompt:
            raise ValueError("명령 프롬프트를 입력하세요.")
        if mode not in ("local", "byok"):
            raise ValueError("mode는 'local' 또는 'byok'여야 합니다.")
        with self._lock:
            self._sync_external()
            if mode == "local":
                return parse_local_command(self.store, prompt).to_dict()
            return call_byok_llm(self.store, prompt).to_dict()

    def build_ai_bridge_prompt(self, body: dict[str, Any]) -> dict[str, Any]:
        prompt = str(body.get("prompt") or "").strip()
        inc_all = bool(body.get("include_all_profiles", False))
        with self._lock:
            self._sync_external()
            return build_external_ai_prompt(self.store, prompt, include_all_profiles=inc_all)

    def parse_ai_bridge_json(self, body: dict[str, Any]) -> dict[str, Any]:
        raw_text = str(body.get("raw_text") or "")
        with self._lock:
            self._sync_external()
            return parse_ai_json_response(self.store, raw_text, tier="bridge").to_dict()

    def apply_ai_command(self, body: dict[str, Any]) -> dict[str, Any]:
        actions = body.get("actions")
        if not isinstance(actions, list) or not actions:
            raise ValueError("적용할 actions 배열이 필요합니다.")
        prompt_text = str(body.get("prompt") or "")
        tier = str(body.get("tier") or "local")
        summary = str(body.get("summary") or "")
        with self._lock:
            self._sync_external()
            return apply_command_plan(
                self,
                actions,
                prompt_text=prompt_text,
                tier=tier,
                summary=summary,
            )

    def get_ai_history(self, *, limit: int = 12) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            history = list_ai_action_history(self.store, limit=limit)
            return {
                "ok": True,
                "can_undo": any(not h["undone"] for h in history),
                "history": history,
            }

    def undo_ai_command(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        raw_id = (body or {}).get("log_id")
        lid = int(raw_id) if raw_id is not None and raw_id != "" else None
        with self._lock:
            self._sync_external()
            return undo_last_ai_command(self, log_id=lid)

    # ==================== v2.3.1 Desktop Launcher & Graceful Update Shutdown ====================

    def request_shutdown(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        reason = str((body or {}).get("reason") or "api_shutdown").strip()[:60]
        if self._shutdown_callback is None:
            return {"ok": False, "accepted": False, "message": "단독 웹 서버 모드에서는 자동 종료 콜백이 등록되지 않았습니다."}
        _LOG.info("Graceful shutdown requested via loopback API (reason=%s)", reason)
        try:
            self._shutdown_callback(reason)
        except Exception as exc:
            return {"ok": False, "accepted": False, "message": str(exc)}
        return {"ok": True, "accepted": True, "version": APP_VERSION, "reason": reason}

    def create_desktop_shortcut_action(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        from core.desktop_launcher import create_desktop_shortcut

        name = str((body or {}).get("shortcut_name") or "Play Assistant").strip()[:40]
        return create_desktop_shortcut(shortcut_name=name)
