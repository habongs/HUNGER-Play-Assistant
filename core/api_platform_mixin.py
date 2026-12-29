"""Platform, Multi-Game Hub, Safety Gate, Triage, Vision Override, & Translation Rollback API Mixin (`v2.0.0`).

Extracted from `core/api_service.py` to keep domain services modular and maintainable
while preserving 100% of `AssistantAPIService` public methods.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from core.game_data_loader import game_data_path, has_game_json
from core.game_pack import discover_game_packs, load_launcher_config, run_preflight_check, save_launcher_config
from core.icon_override import forget_item_templates, get_item_template_stats, reassign_item_templates
from core.metaforge_analyzer import analyze_metaforge_consensus
from core.metaforge_collector import (
    METAFORGE_ATTRIBUTION_TEXT,
    METAFORGE_ATTRIBUTION_URL,
    MetaForgeStore,
    PoliteFetchConfig,
    PoliteMetaForgeCollector,
    default_metaforge_db_path,
    default_metaforge_dir,
)
from core.metaforge_db_sync import sync_metaforge_to_local_assistant_db
from core.onboarding import (
    auto_onboard_local_data,
    detect_local_data_candidates,
    import_starter_catalog_for_game,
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
from core.triage import build_post_raid_triage, deposit_bag_to_stash, settle_raid_outcome
from core.profile_backup import export_personal_backup, import_personal_backup
from core.item_locations import (
    get_item_drop_locations,
    get_map_item_spawns,
    search_items_with_locations,
    upsert_item_location_dataset,
)


class PlatformAndSafetyAPIMixin:
    """Mixin providing multi-game hub, safety disclosure, preflight, triage, samples, and rollback APIs."""

    # ------------------------------------------------------------------
    # v2.0.0: Multi-Game Launch Hub & Anti-Cheat Safety Gate
    # ------------------------------------------------------------------
    def get_hub(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            item_cnt = int(
                self.store.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0]
            )
            hub = evaluate_hub_state(
                active_spec=self.spec,
                config_path=self._launcher_config_path,
            )
            hub["active_item_count"] = item_cnt
            hub["has_starter_catalog"] = has_game_json(self.spec.game_id, "starter_items.json")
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
                item_cnt = int(
                    self.store.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0]
                )
                if item_cnt == 0 and has_game_json(self.spec.game_id, "starter_items.json"):
                    res["bootstrapped_items"] = import_starter_catalog_for_game(self.store, self.spec.game_id)
            if bool(payload.get("relaunch_now", False)) and res.get("requires_restart"):
                from launcher import relaunch_assistant

                res["relaunched"] = relaunch_assistant(game_id=gid)
            return res

    def bootstrap_starter_catalog(self) -> dict[str, Any]:
        """Import bundled non-proprietary ``games/<game_id>/data/starter_items.json`` (vault or disk)."""
        with self._lock:
            self._sync_external()
            if not has_game_json(self.spec.game_id, "starter_items.json"):
                raise ValueError(
                    f"'{self.spec.display_name}' 게임 팩에는 내장 샘플 카탈로그가 없습니다. [아이템 DB 가져오기]를 사용하세요."
                )
            imported = import_starter_catalog_for_game(self.store, self.spec.game_id)
            return {
                "ok": True,
                "game_id": self.spec.game_id,
                "imported_items": imported,
            }

    # ------------------------------------------------------------------
    # v3.3.0: Cross-PC Personal Data 1-Click JSON Backup & Restore
    # ------------------------------------------------------------------
    def export_personal_data_backup(self) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            ver = getattr(self, "app_version", None) or "3.3.0"
            return export_personal_backup(
                self.store,
                app_version=str(ver),
                game_id=self.spec.game_id,
            )

    def import_personal_data_backup(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        mode = str(payload.get("mode") or "merge").strip().lower()
        backup_obj = payload.get("backup") if isinstance(payload.get("backup"), dict) else payload
        with self._lock:
            self._sync_external()
            return import_personal_backup(self.store, backup_obj, mode=mode)

    # ------------------------------------------------------------------
    # v3.5.0: Item Drop Locations, Container Probabilities & Map Spawns
    # ------------------------------------------------------------------
    def get_item_locations(self, item_id: str, *, map_id: str = "") -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            row = self.store.db.execute("SELECT id FROM items WHERE id=? AND active=1", (item_id,)).fetchone()
            if row is None:
                raise KeyError(f"아이템을 찾을 수 없습니다: {item_id}")
            return get_item_drop_locations(self.store, item_id, map_id=map_id)

    def search_location_items(self, *, q: str = "", map_id: str = "", limit: int = 30) -> dict[str, Any]:
        with self._lock:
            self._sync_external()
            rows = search_items_with_locations(self.store, q, map_id=map_id, limit=limit)
            return {"total": len(rows), "items": rows}

    def get_map_item_spawns_api(self, map_id: str, item_id: str) -> dict[str, Any]:
        if not item_id:
            raise ValueError("item_id가 필요합니다.")
        with self._lock:
            self._sync_external()
            return get_map_item_spawns(self.store, map_id, item_id)

    def import_item_location_html(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        html_text = str(payload.get("html_text") or "")
        filename = str(payload.get("filename") or "uploaded.html")
        if not html_text.strip():
            raise ValueError("가져올 HTML 내용이 비어 있습니다.")
        from tools.sync_companion_cosmetics import CatalogItemResolver
        from tools.sync_companion_item_locations import parse_companion_location_html

        with self._lock:
            self._sync_external()
            resolver = CatalogItemResolver(self.store.db)
            kind, sources, points = parse_companion_location_html(
                html_text, resolver, filename_hint=filename
            )
            if not sources and not points:
                raise ValueError(
                    "저장된 HTML에서 HUNGER Companion 아이템/컨테이너/채집 위치 데이터를 찾지 못했습니다. "
                    "(/ko/items/*, /ko/containers/*, /ko/gathering 페이지에서 Ctrl+S로 저장해 주세요.)"
                )
            ws, wp = upsert_item_location_dataset(self.store.db, sources, points)
            self.store.invalidate_caches()
            return {
                "ok": True,
                "kind": kind,
                "imported_sources": ws,
                "imported_points": wp,
                "message": f"{filename} ({kind}) 반영 완료 — 드롭/획득처 {ws}건 · 지도 스폰 좌표 {wp}곳 업데이트됨",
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
        exp_sig = str(payload.get("expected_triage_signature") or "").strip()
        with self._lock:
            self._sync_external()
            self._assert_expected_profile(payload.get("expected_profile_id"))
            if exp_sig:
                cur_tr = build_post_raid_triage(self.store, spec=self.spec)
                if cur_tr.get("triage_signature") != exp_sig:
                    from core.api_service import ProfileConflictError

                    raise ProfileConflictError(
                        "정산 화면 이후 가방·금고 수량이 변경되었습니다. 최신 정산 내역을 확인한 뒤 다시 실행하세요."
                    )
            res = deposit_bag_to_stash(
                self.store,
                item_ids=item_ids,
                only_keep_buckets=only_keep,
                spec=self.spec,
            )
            res["triage"] = build_post_raid_triage(self.store, spec=self.spec)
            return res

    def settle_raid(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        outcome = str(payload.get("outcome") or "탈출").strip()
        area = str(payload.get("area") or "").strip()
        keep_only = bool(payload.get("deposit_keep_only", False))
        rec_stat = bool(payload.get("record_analytics", bool(area)))
        exp_sig = str(payload.get("expected_triage_signature") or "").strip()
        settlement_id = str(payload.get("settlement_id") or "").strip()
        with self._lock:
            self._sync_external()
            self._assert_expected_profile(payload.get("expected_profile_id"))
            return settle_raid_outcome(
                self.store,
                outcome=outcome,
                area=area,
                deposit_keep_only=keep_only,
                record_analytics=rec_stat,
                expected_triage_signature=exp_sig or None,
                settlement_id=settlement_id or None,
                spec=self.spec,
            )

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
        payload = body if isinstance(body, dict) else {}
        with self._lock:
            self._sync_external()
            self._assert_expected_profile(payload.get("expected_profile_id"))
            return record_raid_entry(self.store, payload, spec=self.spec)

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
            loc_hash = str(self.store.get("loc_hash", "") or "")
            loc_source = str(self.store.get("loc_source", "") or "")
            loc_mode = str(self.store.get("loc_mode", "") or "")
            loc_sel_path = str(self.store.get("loc_selected_path", "") or loc_source)
            loc_sel_name = str(self.store.get("loc_selected_name", "") or (Path(loc_source).name if loc_source else ""))
            loc_sel_entry = str(self.store.get("loc_selected_entry", "") or "")
            loc_origin = str(self.store.get("loc_origin", "") or "")
            loc_summary = str(self.store.get("loc_last_summary", "") or "")
            has_loc = bool(loc_hash or loc_source)
            detected = detect_local_data_candidates(
                spec=self.spec,
                include_ocr_check=include_ocr_check,
            )
            detected["active_item_count"] = item_cnt
            detected["has_localization"] = has_loc
            detected["loc_connected"] = has_loc
            detected["loc_source"] = loc_source
            detected["loc_mode"] = loc_mode
            detected["loc_selected_path"] = loc_sel_path
            detected["loc_selected_name"] = loc_sel_name
            detected["loc_selected_entry"] = loc_sel_entry
            detected["loc_origin"] = loc_origin
            detected["loc_last_summary"] = loc_summary
            return detected

    def run_auto_onboarding(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        fallback_starter = bool(payload.get("fallback_starter", True))
        mode = str(payload.get("mode") or "auto").strip().lower()
        prefer_path = str(payload.get("path") or "").strip() or None
        with self._lock:
            self._sync_external()
            return auto_onboard_local_data(
                self.store,
                spec=self.spec,
                fallback_starter=fallback_starter,
                mode=mode,
                prefer_path=prefer_path,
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

    # ------------------------------------------------------------------
    # v3.2.0~v3.3.0: MetaForge Polite Collector & High-Reliability Consensus API
    # ------------------------------------------------------------------
    def _metaforge_db_path(self) -> Path:
        custom = getattr(self, "_metaforge_db_override", None)
        if custom is not None:
            return Path(custom)
        return default_metaforge_db_path()

    def get_metaforge_consensus(self) -> dict[str, Any]:
        """Read-only lookup of the latest locally cached MetaForge consensus report (0 network calls)."""
        with self._lock:
            self._sync_external()
            prof = self.store.profiles.active()
            char_key = (prof.character_key or "gabriel").strip().lower() if prof else "gabriel"

        db_path = self._metaforge_db_path()
        if not db_path.is_file():
            return {
                "has_snapshot": False,
                "active_character_key": char_key,
                "attribution": {
                    "name": "MetaForge",
                    "url": METAFORGE_ATTRIBUTION_URL,
                    "text": METAFORGE_ATTRIBUTION_TEXT,
                },
                "message": "아직 MetaForge 합의 분석 스냅샷이 없습니다. [저부하 수집 & 분석] 버튼을 눌러 로컬 분석을 생성하세요.",
            }
        mf_store = MetaForgeStore(db_path)
        try:
            snap = mf_store.get_latest_consensus()
            if snap is None:
                return {
                    "has_snapshot": False,
                    "active_character_key": char_key,
                    "attribution": {
                        "name": "MetaForge",
                        "url": METAFORGE_ATTRIBUTION_URL,
                        "text": METAFORGE_ATTRIBUTION_TEXT,
                    },
                    "message": "캐시 DB는 있으나 아직 합의 분석이 실행되지 않았습니다.",
                }
            return {
                "has_snapshot": True,
                "active_character_key": char_key,
                "snapshot_id": snap["snapshot_id"],
                "generated_at": snap["generated_at"],
                "source_release_date": snap["source_release_date"],
                "report": snap["report"],
                "export_dir": str(db_path.parent),
            }
        finally:
            mf_store.close()

    def get_metaforge_map_intel(
        self,
        map_id: str,
        *,
        categories: list[str] | None = None,
    ) -> dict[str, Any]:
        """Read-only lookup of locally cached non-combat MetaForge map pins & landmarks (0 network calls)."""
        db_path = self._metaforge_db_path()
        if not db_path.is_file():
            return {
                "has_map_data": False,
                "map_id": map_id,
                "pins": [],
                "labels": [],
                "dungeons": [],
                "category_counts": {},
                "attribution": {
                    "name": "MetaForge",
                    "url": METAFORGE_ATTRIBUTION_URL,
                    "text": METAFORGE_ATTRIBUTION_TEXT,
                },
            }
        mf_store = MetaForgeStore(db_path)
        try:
            return mf_store.get_map_intel(map_id, categories=categories, include_combat=False)
        finally:
            mf_store.close()

    def get_metaforge_quests_intel(self, *, kind: str = "") -> dict[str, Any]:
        """Read-only lookup of locally cached MetaForge 99 quests (EN+KO) & container drop rates."""
        db_path = self._metaforge_db_path()
        if not db_path.is_file():
            return {
                "has_quest_data": False,
                "quests_count": 0,
                "quests": [],
                "container_drop_sources": [],
                "attribution": {
                    "name": "MetaForge",
                    "url": METAFORGE_ATTRIBUTION_URL,
                    "text": METAFORGE_ATTRIBUTION_TEXT,
                },
            }
        mf_store = MetaForgeStore(db_path)
        try:
            return mf_store.get_quests_intel(kind=kind)
        finally:
            mf_store.close()

    def sync_metaforge_consensus(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """Explicit user-triggered polite MetaForge sync (24h TTL + >=3.5s interval), consensus & optional local DB refresh."""
        payload = body if isinstance(body, dict) else {}
        analyze_only = bool(payload.get("analyze_only", False))
        force = bool(payload.get("force", False))
        fetch_details = bool(payload.get("fetch_loadout_details", True))
        sync_app_db = bool(payload.get("sync_app_db", False))
        interval = max(3.0, float(payload.get("interval_sec", 3.5)))
        api_key = str(payload.get("api_key") or "").strip()

        db_path = self._metaforge_db_path()
        export_dir = db_path.parent
        mf_store = MetaForgeStore(db_path)
        try:
            sync_stats = None
            if not analyze_only:
                cfg = PoliteFetchConfig(
                    min_interval_sec=interval,
                    cache_ttl_hours=24.0,
                    fetch_loadout_details=fetch_details,
                    api_key=api_key,
                    force_refresh=force,
                )
                collector = PoliteMetaForgeCollector(mf_store, config=cfg)
                st = collector.collect_all()
                sync_stats = {
                    "network_requests": st.network_requests,
                    "cache_hits": st.cache_hits,
                    "not_modified_hits": st.not_modified_hits,
                    "items_count": st.items_count,
                    "mastery_nodes_count": st.mastery_nodes_count,
                    "builds_count": st.builds_count,
                    "loadouts_count": st.loadouts_count,
                    "loadout_details_count": st.loadout_details_count,
                    "quests_count": st.quests_count,
                    "needed_items_count": st.needed_items_count,
                    "drop_sources_count": st.drop_sources_count,
                    "maps_count": st.maps_count,
                    "map_pins_count": st.map_pins_count,
                    "warnings": st.warnings,
                }
            res = analyze_metaforge_consensus(mf_store, export_dir=export_dir, save_snapshot=True)
            db_sync_res = None
            if sync_app_db:
                with self._lock:
                    self._sync_external()
                    db_sync_res = sync_metaforge_to_local_assistant_db(mf_store, self.store)
            out = self.get_metaforge_consensus()
            out["ok"] = True
            out["sync_stats"] = sync_stats
            out["db_sync"] = db_sync_res
            base_msg = (
                f"MetaForge 수집·합의 분석 완료 (유효 빌드 {res['report']['quality_summary']['valid_builds_used']}건 · "
                f"퀘스트 {res['report'].get('quest_intel', {}).get('total_quests', 0)}종 · "
                f"지도 {res['report'].get('map_intel', {}).get('maps_count', 0)}종 · "
                f"네트워크 {sync_stats['network_requests'] if sync_stats else 0}회 · "
                f"캐시 {sync_stats['cache_hits'] if sync_stats else 0}회)"
            )
            if db_sync_res and db_sync_res.get("ok"):
                base_msg += f" · {db_sync_res['message']}"
            out["message"] = base_msg
            return out
        finally:
            mf_store.close()

    # ------------------------------------------------------------------
    # v3.5.1: HUD Performance Isolation & DirectComposition Telemetry
    # ------------------------------------------------------------------
    def get_hud_diagnostics(self, *, reset_stats: bool = False) -> dict[str, Any]:
        from compass_overlay import (
            COMPASS_RENDER_MODE_SETTING,
            DEFAULT_COMPASS_RENDER_MODE,
            VALID_COMPASS_RENDER_MODES,
            get_live_compass_hud_diagnostics,
            normalize_compass_render_mode,
        )

        with self._lock:
            self._sync_external()
            saved_mode = normalize_compass_render_mode(
                self.store.get(COMPASS_RENDER_MODE_SETTING, DEFAULT_COMPASS_RENDER_MODE)
            )
            diag = get_live_compass_hud_diagnostics(reset_stats=reset_stats)
            diag["saved_mode"] = saved_mode
            diag["available_modes"] = list(VALID_COMPASS_RENDER_MODES)
            return diag

    def configure_hud_diagnostics(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        from compass_overlay import (
            COMPASS_RENDER_MODE_SETTING,
            VALID_COMPASS_RENDER_MODES,
            get_live_compass_hud_diagnostics,
        )

        payload = body if isinstance(body, dict) else {}
        reset_stats = bool(payload.get("reset_stats", False))
        with self._lock:
            self._sync_external()
            if "mode" in payload and payload["mode"] is not None:
                mode = str(payload["mode"]).strip().lower()
                if mode not in VALID_COMPASS_RENDER_MODES:
                    raise ValueError(f"지원하지 않는 나침반 HUD 진단 모드입니다: {mode}")
                with self.store.db:
                    self.store.set(COMPASS_RENDER_MODE_SETTING, mode)
                self.store.invalidate_caches()
            diag = get_live_compass_hud_diagnostics(reset_stats=reset_stats)
            diag["saved_mode"] = self.store.get(COMPASS_RENDER_MODE_SETTING, "dcomp")
            diag["available_modes"] = list(VALID_COMPASS_RENDER_MODES)
            return diag
