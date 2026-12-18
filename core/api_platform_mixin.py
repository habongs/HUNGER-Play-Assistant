"""Platform, Multi-Game Hub, Safety Gate, Triage, Vision Override, & Translation Rollback API Mixin (`v2.0.0`).

Extracted from `core/api_service.py` to keep domain services modular and maintainable
while preserving 100% of `AssistantAPIService` public methods.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from core.game_data_loader import game_data_path
from core.game_pack import discover_game_packs, load_launcher_config, run_preflight_check, save_launcher_config
from core.icon_override import forget_item_templates, get_item_template_stats, reassign_item_templates
from core.onboarding import (
    auto_onboard_local_data,
    detect_local_data_candidates,
    import_uploaded_file_base64,
)
from core.raid_analytics import build_raid_analytics, delete_raid_entry, record_raid_entry
from core.safety_gate import acknowledge_game_safety, evaluate_hub_state
from core.sample_collector import (
    HOTKEY_VK_MAP,
    VALID_SAMPLE_TAGS,
    delete_sample,
    detect_screenshot_dirs,
    import_folder_screenshots,
    list_samples,
    resolve_sample_image_path,
)
from core.translation_rollback import list_translation_batches, rollback_translation_batch
from core.triage import build_post_raid_triage, deposit_bag_to_stash


class PlatformAndSafetyAPIMixin:
    """Mixin providing multi-game hub, safety disclosure, preflight, triage, samples, and rollback APIs."""

    # ------------------------------------------------------------------
    # v2.0.0: Multi-Game Launch Hub & Anti-Cheat Safety Gate
    # ------------------------------------------------------------------
    def get_hub(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            starter_path = game_data_path(self.spec.game_id, "starter_items.json")
            item_cnt = int(
                self.store.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0]
            )
            hub = evaluate_hub_state(
                active_spec=self.spec,
                config_path=self._launcher_config_path,
            )
            hub["active_item_count"] = item_cnt
            hub["has_starter_catalog"] = starter_path.is_file()
            return hub

    def acknowledge_hub(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        gid = str(payload.get("game_id") or self.spec.game_id).strip().lower()
        accepted = bool(payload.get("accepted_risk", False))
        skip_hub = bool(payload.get("skip_hub_on_startup", True))
        min_tray = payload.get("start_minimized_to_tray")
        clean_tray = bool(min_tray) if min_tray is not None else None
        with self._lock:
            res = acknowledge_game_safety(
                game_id=gid,
                accepted_risk=accepted,
                skip_hub_on_startup=skip_hub,
                start_minimized_to_tray=clean_tray,
                config_path=self._launcher_config_path,
            )
            # Optionally auto-bootstrap bundled starter_items.json when acknowledging the active empty pack
            if (
                bool(payload.get("bootstrap_starter", False))
                and gid == self.spec.game_id
            ):
                starter_path = game_data_path(self.spec.game_id, "starter_items.json")
                item_cnt = int(
                    self.store.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0]
                )
                if item_cnt == 0 and starter_path.is_file():
                    res["bootstrapped_items"] = self.store.import_items(starter_path)
            if bool(payload.get("relaunch_now", False)) and res.get("requires_restart"):
                from launcher import relaunch_assistant

                res["relaunched"] = relaunch_assistant(game_id=gid)
            return res

    def bootstrap_starter_catalog(self) -> dict[str, Any]:
        """Import bundled non-proprietary ``games/<game_id>/data/starter_items.json`` when present."""
        with self._lock:
            self._sync_external()
            starter_path = game_data_path(self.spec.game_id, "starter_items.json")
            if not starter_path.is_file():
                raise ValueError(
                    f"'{self.spec.display_name}' 게임 팩에는 내장 샘플 카탈로그가 없습니다. [아이템 DB 가져오기]를 사용하세요."
                )
            imported = self.store.import_items(starter_path)
            return {
                "ok": True,
                "game_id": self.spec.game_id,
                "imported_items": imported,
            }

    # ------------------------------------------------------------------
    # Sample Collector (Mode A: F3 Hotkey / Mode B: Steam F12 Folder)
    # ------------------------------------------------------------------
    def get_samples_overview(self, *, limit: int = 80) -> dict[str, Any]:
        with self._lock:
            items = list_samples(self.samples_dir, limit=limit)
            return {
                "samples_dir": str(self.samples_dir),
                "total": len(items),
                "samples": items,
                "mode_a_hotkey": self.hotkey_collector.status(),
                "mode_b_watch": self.folder_watcher.status(),
                "detected_dirs": detect_screenshot_dirs(self.spec),
                "available_hotkeys": list(HOTKEY_VK_MAP.keys()),
                "available_tags": list(VALID_SAMPLE_TAGS),
            }

    def configure_hotkey_collector(self, *, enabled: bool, hotkey: str = "F3", tag: str = "auto") -> dict[str, Any]:
        with self._lock:
            if enabled:
                st = self.hotkey_collector.start(hotkey=hotkey, tag=tag)
            else:
                st = self.hotkey_collector.stop()
            return {"mode_a_hotkey": st}

    def configure_folder_watcher(self, *, enabled: bool, watch_dir: str = "", tag: str = "f12") -> dict[str, Any]:
        with self._lock:
            if enabled:
                st = self.folder_watcher.start(watch_dir=watch_dir, tag=tag)
            else:
                st = self.folder_watcher.stop()
            return {"mode_b_watch": st}

    def import_samples_from_folder(self, source_dir: str, *, tag: str = "f12") -> dict[str, Any]:
        if not source_dir:
            raise ValueError("가져올 스크린샷 폴더 경로를 입력하세요.")
        with self._lock:
            return import_folder_screenshots(
                source_dir,
                samples_dir=self.samples_dir,
                spec=self.spec,
                tag=tag or "f12",
                source_label="folder_import",
            )

    def get_sample_image_path(self, sample_id: str) -> Path:
        return resolve_sample_image_path(self.samples_dir, sample_id)

    def delete_sample_by_id(self, sample_id: str) -> dict[str, Any]:
        with self._lock:
            delete_sample(self.samples_dir, sample_id)
            return {"ok": True, "deleted": sample_id}

    # ------------------------------------------------------------------
    # v1.1.0: Post-Raid Triage, Preflight Self-Check & Multi-Game Packs
    # ------------------------------------------------------------------
    def get_triage(self, *, high_price: int | None = None) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return build_post_raid_triage(self.store, spec=self.spec, high_price=high_price)

    def deposit_triage(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        raw_ids = payload.get("item_ids")
        item_ids = [str(i) for i in raw_ids] if isinstance(raw_ids, list) else None
        only_keep = bool(payload.get("only_keep_buckets", False))
        with self._lock:
            self._sync_external()
            res = deposit_bag_to_stash(
                self.store,
                item_ids=item_ids,
                only_keep_buckets=only_keep,
                spec=self.spec,
            )
            res["triage"] = build_post_raid_triage(self.store, spec=self.spec)
            return res

    def get_preflight(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return run_preflight_check(self.store, spec=self.spec)

    def list_game_packs(self, *, include_templates: bool = False) -> dict[str, Any]:
        packs = discover_game_packs(include_templates=include_templates)
        cfg = load_launcher_config(self._launcher_config_path)
        return {
            "active_game_id": self.spec.game_id,
            "launcher_config": asdict(cfg),
            "packs": [asdict(p) for p in packs],
        }

    def select_game_pack(self, body: dict[str, Any]) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        gid = payload.get("game_id")
        clean_gid = str(gid).strip().lower() if gid is not None and str(gid).strip() else None
        min_tray = payload.get("start_minimized_to_tray")
        clean_tray = bool(min_tray) if min_tray is not None else None
        skip_hub = payload.get("skip_hub_on_startup")
        clean_skip = bool(skip_hub) if skip_hub is not None else None
        cfg = save_launcher_config(
            active_game_id=clean_gid,
            start_minimized_to_tray=clean_tray,
            skip_hub_on_startup=clean_skip,
            config_path=self._launcher_config_path,
        )
        return {
            "ok": True,
            "requires_restart": cfg.active_game_id != self.spec.game_id,
            "launcher_config": asdict(cfg),
            "games": self.list_game_packs(include_templates=True),
        }

    # ------------------------------------------------------------------
    # v1.2.0: 1-Click Icon Template Stats, Forget & Reassign
    # ------------------------------------------------------------------
    def get_vision_templates(self, *, item_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            clean_id = (item_id or "").strip() or None
            return get_item_template_stats(self.store, item_id=clean_id)

    def forget_vision_templates(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            iid = str(body.get("item_id") or "").strip()
            inc_conf = bool(body.get("include_confirmed", False))
            return forget_item_templates(self.store, iid, include_confirmed=inc_conf)

    def reassign_vision_templates(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            src = str(body.get("from_item_id") or "").strip()
            dst = str(body.get("to_item_id") or "").strip()
            return reassign_item_templates(self.store, src, dst)

    # ------------------------------------------------------------------
    # v1.3.0: Korean Patch Translation History & 1-Click Rollback
    # ------------------------------------------------------------------
    def get_translation_history(self, *, preview_limit: int = 6) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return list_translation_batches(self.store, preview_limit=preview_limit)

    def rollback_translations(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        mode = str(payload.get("mode") or "undo_latest").strip()
        target_sha = str(payload.get("target_sha") or "").strip() or None
        with self._lock:
            self._sync_external()
            return rollback_translation_batch(self.store, mode=mode, target_sha=target_sha)

    # ------------------------------------------------------------------
    # v2.1.0: Raid Profit/Loss & Extraction Survival Analytics
    # ------------------------------------------------------------------
    def get_raid_analytics(self, *, limit: int = 40) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return build_raid_analytics(self.store, spec=self.spec, limit=limit)

    def save_raid_record(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return record_raid_entry(self.store, body or {}, spec=self.spec)

    def delete_raid_record(self, raid_id: int) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            return delete_raid_entry(self.store, raid_id, spec=self.spec)

    # ------------------------------------------------------------------
    # v3.0.0: First-Run Data Onboarding, Steam LocRes Detection & Web Upload
    # ------------------------------------------------------------------
    def get_onboarding_status(self, *, include_ocr_check: bool = False) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            item_cnt = int(
                self.store.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0]
            )
            has_loc = bool(self.store.get("loc_hash", ""))
            detected = detect_local_data_candidates(
                spec=self.spec,
                include_ocr_check=include_ocr_check,
            )
            detected["active_item_count"] = item_cnt
            detected["has_localization"] = has_loc
            return detected

    def run_auto_onboarding(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        fallback_starter = bool(payload.get("fallback_starter", True))
        mode = str(payload.get("mode") or "korean").strip().lower()
        with self._lock:
            self._sync_external()
            return auto_onboard_local_data(
                self.store,
                spec=self.spec,
                fallback_starter=fallback_starter,
                mode=mode,
            )

    def upload_onboarding_file(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        with self._lock:
            self._sync_external()
            return import_uploaded_file_base64(
                self.store,
                filename=str(payload.get("filename") or ""),
                content_base64=str(payload.get("content_base64") or ""),
                kind=str(payload.get("kind") or "auto"),
                mode=str(payload.get("mode") or "korean"),
            )
