"""Zero-dependency local-only HTTP REST API & static companion server (127.0.0.1).

Serves:
  - /api/*       JSON REST endpoints backed by core.api_service.AssistantAPIService
  - /            Optional static web UI bundle from web_ui/dist/ (Step 3)

Security guarantees:
  - Binds strictly to 127.0.0.1 (loopback only)
  - Accepts CORS only from localhost / 127.0.0.1 origins
  - Caps JSON request body size at 1 MiB
  - Zero outbound network requests and zero game memory/process interaction
"""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import sqlite3
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from core.api_service import AssistantAPIService, ProfileConflictError
from core.app_log import close_file_handlers, get_logger, setup_logging
from core.asset_vault import get_vault_bytes, has_vault_asset
from core.game_spec import GameSpec, get_active_game_spec
from core.paths import resolve_resource
from store import Store

_LOG = get_logger("local_api")

MAX_BODY_BYTES = 1 * 1024 * 1024
MAX_UPLOAD_BODY_BYTES = 48 * 1024 * 1024
_LOCAL_ORIGIN_RE = re.compile(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$", re.IGNORECASE)
_ITEM_STOCK_RE = re.compile(r"^/api/items/([^/]+)/stock$")
_ITEM_PREF_RE = re.compile(r"^/api/items/([^/]+)/pref$")
_ITEM_LOCATIONS_RE = re.compile(r"^/api/items/([^/]+)/locations$")
_ITEM_DETAIL_RE = re.compile(r"^/api/items/([^/]+)$")
_SAMPLE_IMAGE_RE = re.compile(r"^/api/samples/([^/]+)/image$")
_SAMPLE_ITEM_RE = re.compile(r"^/api/samples/([^/]+)$")
_RAID_ITEM_RE = re.compile(r"^/api/economy/raids/(\d+)$")
_MAP_PINS_RE = re.compile(r"^/api/maps/([a-z_]+)/pins$")
_MAP_ITEM_SPAWNS_RE = re.compile(r"^/api/maps/([a-z_]+)/item-spawns$")
_MAP_BOOKMARKS_RE = re.compile(r"^/api/maps/([a-z_]+)/bookmarks$")
_MAP_BOOKMARK_ITEM_RE = re.compile(r"^/api/maps/bookmarks/(\d+)$")
_MAP_TEMP_BOOKMARKS_CLEAR_RE = re.compile(r"^/api/maps/([a-z_]+)/temp-bookmarks$")
_MAP_TEMP_BOOKMARK_ITEM_RE = re.compile(r"^/api/maps/temp-bookmarks/(\d+)$")
_MAP_IMAGE_RE = re.compile(r"^/api/maps/([a-z_]+)/image$")
_METAFORGE_MAP_RE = re.compile(r"^/api/metaforge/maps/([a-z_-]+)$")
_COSMETIC_ITEM_RE = re.compile(r"^/api/cosmetics/([^/]+)$")


def _parse_bool(val: str | None) -> bool:
    return (val or "").strip().lower() in ("1", "true", "yes", "on")


def _default_db_path(spec: GameSpec) -> Path:
    root = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / spec.storage_dir_name
    root.mkdir(parents=True, exist_ok=True)
    return root / spec.db_filename


def create_local_api_server(
    store_or_service: Store | AssistantAPIService,
    *,
    host: str = "127.0.0.1",
    port: int = 39421,
    spec: GameSpec | None = None,
    static_dir: str | Path | None = None,
    samples_dir: str | Path | None = None,
    integrated: bool = False,
) -> ThreadingHTTPServer:
    """Create a loopback-only ThreadingHTTPServer serving the local Assistant API."""
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError(f"보안 정책상 로컬 API는 127.0.0.1 / localhost에만 바인딩할 수 있습니다: {host!r}")

    service = (
        store_or_service
        if isinstance(store_or_service, AssistantAPIService)
        else AssistantAPIService(store_or_service, spec=spec, samples_dir=samples_dir)
    )
    if static_dir is not None:
        dist_dir = Path(static_dir)
    else:
        base_web = resolve_resource("web_ui")
        dist_dir = (base_web / "dist") if (base_web / "dist" / "index.html").is_file() else base_web

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Suppress noisy stdout access logs during automated tests / background runs.
            return

        def _cors_headers(self) -> dict[str, str]:
            origin = self.headers.get("Origin", "")
            headers = {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            }
            if origin and _LOCAL_ORIGIN_RE.match(origin):
                headers["Access-Control-Allow-Origin"] = origin
                headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
                headers["Access-Control-Allow-Headers"] = "Content-Type"
                headers["Vary"] = "Origin"
            return headers

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            for k, v in self._cors_headers().items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _send_static(self, rel_path: str) -> None:
            fixed_mime_map = {
                ".js": "text/javascript; charset=utf-8",
                ".mjs": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".html": "text/html; charset=utf-8",
                ".json": "application/json; charset=utf-8",
                ".svg": "image/svg+xml",
            }
            clean = (rel_path or "").replace("\\", "/").lstrip("/") or "index.html"
            if ".." in clean.split("/"):
                clean = "index.html"

            # 1. Serve directly from encrypted in-memory vault (`assets.pak`) when active (zero plaintext web_ui on disk)
            if static_dir is None and has_vault_asset("web_ui/index.html"):
                vkey = f"web_ui/{clean}"
                data = get_vault_bytes(vkey)
                served_name = clean
                if data is None:
                    data = get_vault_bytes("web_ui/index.html")
                    served_name = "index.html"
                if data is not None:
                    ext = Path(served_name).suffix.lower()
                    ctype = fixed_mime_map.get(ext) or mimetypes.guess_type(served_name)[0] or "application/octet-stream"
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(data)
                    return

            # 2. Disk static directory fallback (dev mode / custom static_dir)
            if not dist_dir.is_dir():
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "message": "Local Assistant API is running. Build web_ui/ to serve the dashboard.",
                        "health": service.health(),
                    },
                )
                return
            candidate = (dist_dir / clean).resolve()
            root_resolved = dist_dir.resolve()
            if not str(candidate).startswith(str(root_resolved)) or not candidate.is_file():
                candidate = root_resolved / "index.html"
            if not candidate.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Static file not found"})
                return
            data = candidate.read_bytes()
            ext = candidate.suffix.lower()
            ctype = fixed_mime_map.get(ext) or mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self, *, max_bytes: int = MAX_BODY_BYTES) -> dict[str, Any]:
            length_s = self.headers.get("Content-Length", "0")
            try:
                length = int(length_s)
            except ValueError as exc:
                raise ValueError("잘못된 Content-Length 헤더입니다.") from exc
            if length < 0 or length > max_bytes:
                limit_mb = max(1, int(max_bytes // (1024 * 1024)))
                raise ValueError(f"요청 본문이 허용 크기({limit_mb}MB)를 초과했습니다.")
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                raise ValueError("올바른 UTF-8 JSON 본문이 아닙니다.") from exc
            if not isinstance(data, dict):
                raise ValueError("JSON 본문은 객체여야 합니다.")
            return data

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            for k, v in self._cors_headers().items():
                self.send_header(k, v)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            def q1(name: str, default: str = "") -> str:
                vals = qs.get(name)
                return vals[0] if vals else default

            try:
                if path == "/api/health":
                    payload = service.health()
                    payload["integrated"] = bool(integrated)
                    self._send_json(HTTPStatus.OK, payload)
                elif path == "/api/summary":
                    hp = int(q1("high_price")) if q1("high_price") else None
                    self._send_json(HTTPStatus.OK, service.summary(high_price=hp))
                elif path == "/api/profiles":
                    self._send_json(HTTPStatus.OK, service.list_profiles())
                elif path == "/api/categories":
                    self._send_json(HTTPStatus.OK, service.list_categories())
                elif path == "/api/items":
                    hp = int(q1("high_price")) if q1("high_price") else None
                    limit = int(q1("limit", "500") or "500")
                    offset = int(q1("offset", "0") or "0")
                    self._send_json(
                        HTTPStatus.OK,
                        service.list_items(
                            q=q1("q"),
                            category=q1("category"),
                            tier=q1("tier"),
                            macro=q1("macro"),
                            only_needed=_parse_bool(q1("only_needed")),
                            high_price=hp,
                            limit=limit,
                            offset=offset,
                        ),
                    )
                elif path == "/api/quests":
                    self._send_json(
                        HTTPStatus.OK,
                        service.list_quests(status=q1("status"), cadence=q1("cadence")),
                    )
                elif path == "/api/equipment":
                    limit = int(q1("limit", "250"))
                    self._send_json(
                        HTTPStatus.OK,
                        service.list_equipment(
                            q=q1("q"),
                            category=q1("category"),
                            rarity=q1("rarity"),
                            only_owned_or_known=_parse_bool(q1("only_owned_or_known")),
                            limit=limit,
                        ),
                    )
                elif path == "/api/growth":
                    self._send_json(HTTPStatus.OK, service.get_growth())
                elif path == "/api/growth/mastery-plan":
                    self._send_json(HTTPStatus.OK, service.get_mastery_plan())
                elif path == "/api/growth/roadmap":
                    self._send_json(HTTPStatus.OK, service.get_mastery_roadmap())
                elif path == "/api/stash/sync-preview":
                    self._send_json(HTTPStatus.OK, service.get_stock_sync_preview())
                elif path == "/api/mirror/board":
                    hp = int(q1("high_price")) if q1("high_price") else None
                    self._send_json(HTTPStatus.OK, service.get_mirror_board(high_price=hp))
                elif path == "/api/ai/config":
                    self._send_json(HTTPStatus.OK, service.get_ai_config())
                elif path == "/api/ai/history":
                    limit = int(q1("limit", "12"))
                    self._send_json(HTTPStatus.OK, service.get_ai_history(limit=limit))
                elif path == "/api/professions":
                    self._send_json(HTTPStatus.OK, service.list_professions())
                elif path == "/api/professions/materials":
                    self._send_json(HTTPStatus.OK, service.get_profession_materials())
                elif path == "/api/cosmetics":
                    self._send_json(HTTPStatus.OK, service.list_cosmetics(character_key=q1("character_key") or None))
                elif path == "/api/stash/cleanup":
                    cap = int(q1("capacity")) if q1("capacity") else None
                    obs = int(q1("observed_used")) if q1("observed_used") else None
                    tgt = int(q1("target_free")) if q1("target_free") else None
                    pf_s = q1("protect_future")
                    ph_s = q1("protect_high_value")
                    uf_s = q1("use_real_footprint")
                    fs_s = q1("full_stacks_only")
                    hp = int(q1("high_price")) if q1("high_price") else None
                    self._send_json(
                        HTTPStatus.OK,
                        service.get_stash_cleanup(
                            capacity=cap,
                            observed_used=obs,
                            target_free=tgt,
                            protect_future_quests=_parse_bool(pf_s) if pf_s != "" else None,
                            protect_high_value=_parse_bool(ph_s) if ph_s != "" else None,
                            use_real_footprint=_parse_bool(uf_s) if uf_s != "" else None,
                            full_stacks_only=_parse_bool(fs_s) if fs_s != "" else None,
                            high_price=hp,
                        ),
                    )
                elif path == "/api/economy/raids":
                    limit = int(q1("limit", "40"))
                    self._send_json(HTTPStatus.OK, service.get_raid_analytics(limit=limit))
                elif path == "/api/economy/shop-status":
                    self._send_json(HTTPStatus.OK, service.get_shop_passive_status())
                elif path == "/api/samples":
                    limit = int(q1("limit", "80"))
                    self._send_json(HTTPStatus.OK, service.get_samples_overview(limit=limit))
                elif path == "/api/briefing":
                    self._send_json(HTTPStatus.OK, service.get_raid_briefing())
                elif path == "/api/triage":
                    hp = int(q1("high_price")) if q1("high_price") else None
                    self._send_json(HTTPStatus.OK, service.get_triage(high_price=hp))
                elif path == "/api/preflight":
                    self._send_json(HTTPStatus.OK, service.get_preflight())
                elif path == "/api/hub":
                    self._send_json(HTTPStatus.OK, service.get_hub())
                elif path == "/api/onboarding/status":
                    self._send_json(
                        HTTPStatus.OK,
                        service.get_onboarding_status(include_ocr_check=_parse_bool(q1("ocr"))),
                    )
                elif path == "/api/metaforge/consensus":
                    self._send_json(HTTPStatus.OK, service.get_metaforge_consensus())
                elif path == "/api/metaforge/quests":
                    self._send_json(HTTPStatus.OK, service.get_metaforge_quests_intel(kind=q1("kind")))
                elif m := _METAFORGE_MAP_RE.match(path):
                    cats_raw = q1("categories")
                    cats = [c.strip() for c in cats_raw.split(",") if c.strip()] if cats_raw else None
                    self._send_json(HTTPStatus.OK, service.get_metaforge_map_intel(m.group(1), categories=cats))
                elif path == "/api/games":
                    self._send_json(HTTPStatus.OK, service.list_game_packs(include_templates=_parse_bool(q1("include_templates"))))
                elif path == "/api/vision/templates":
                    self._send_json(HTTPStatus.OK, service.get_vision_templates(item_id=q1("item_id") or None))
                elif path == "/api/translations/history":
                    preview = int(q1("preview_limit", "6"))
                    self._send_json(HTTPStatus.OK, service.get_translation_history(preview_limit=preview))
                elif path == "/api/settings/overlay":
                    self._send_json(HTTPStatus.OK, service.get_overlay_settings())
                elif path == "/api/diagnostics/hud":
                    self._send_json(
                        HTTPStatus.OK,
                        service.get_hud_diagnostics(reset_stats=_parse_bool(q1("reset"))),
                    )
                elif path == "/api/backup/export":
                    self._send_json(HTTPStatus.OK, service.export_personal_data_backup())
                elif path == "/api/items/locations/search":
                    lim = int(q1("limit", "30") or "30")
                    self._send_json(
                        HTTPStatus.OK,
                        service.search_location_items(q=q1("q"), map_id=q1("map_id"), limit=lim),
                    )
                elif m := _MAP_PINS_RE.match(path):
                    self._send_json(HTTPStatus.OK, service.get_map_pins(m.group(1)))
                elif m := _MAP_ITEM_SPAWNS_RE.match(path):
                    self._send_json(HTTPStatus.OK, service.get_map_item_spawns_api(m.group(1), q1("item_id")))
                elif m := _ITEM_LOCATIONS_RE.match(path):
                    item_id = unquote(m.group(1))
                    self._send_json(HTTPStatus.OK, service.get_item_locations(item_id, map_id=q1("map_id")))
                elif m := _MAP_BOOKMARKS_RE.match(path):
                    self._send_json(HTTPStatus.OK, service.list_map_bookmarks(m.group(1)))
                elif m := _MAP_IMAGE_RE.match(path):
                    img_path = service.get_map_image_path(m.group(1))
                    data = img_path.read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "private, max-age=300")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(data)
                elif m := _SAMPLE_IMAGE_RE.match(path):
                    img_path = service.get_sample_image_path(unquote(m.group(1)))
                    data = img_path.read_bytes()
                    ctype, _ = mimetypes.guess_type(str(img_path))
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", ctype or "image/png")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(data)
                elif m := _ITEM_DETAIL_RE.match(path):
                    item_id = unquote(m.group(1))
                    self._send_json(HTTPStatus.OK, service.get_item(item_id))
                elif path.startswith("/api/"):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown API endpoint: {path}"})
                else:
                    self._send_static(path)
            except ProfileConflictError as exc:
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": str(exc), "code": "profile_conflict", "active_profile_id": service.store.active_profile_id},
                )
            except KeyError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except sqlite3.ProgrammingError as exc:
                if getattr(service, "_closing", False) or "closed database" in str(exc).lower():
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"status": "shutting_down"})
                else:
                    _LOG.exception("Unhandled SQLite error on %s %s", self.command, path)
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Internal error: {exc}"})
            except Exception as exc:
                _LOG.exception("Unhandled API error on %s %s", self.command, path)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Internal error: {exc}"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            try:
                max_limit = (
                    MAX_UPLOAD_BODY_BYTES
                    if path in ("/api/onboarding/upload", "/api/backup/import", "/api/items/locations/import")
                    else MAX_BODY_BYTES
                )
                body = self._read_json_body(max_bytes=max_limit)
                if path == "/api/profiles":
                    self._send_json(HTTPStatus.CREATED, service.create_profile(body))
                elif path == "/api/profiles/switch":
                    self._send_json(HTTPStatus.OK, service.switch_profile(body.get("profile_id")))
                elif path == "/api/growth/build":
                    self._send_json(HTTPStatus.OK, service.set_active_build(str(body.get("build_id", ""))))
                elif path == "/api/growth/xp":
                    self._send_json(HTTPStatus.OK, service.save_xp_entry(body))
                elif path == "/api/economy/quotes":
                    self._send_json(HTTPStatus.OK, service.record_trader_quote(body))
                elif path == "/api/economy/raids":
                    self._send_json(HTTPStatus.CREATED, service.save_raid_record(body))
                elif path == "/api/professions":
                    self._send_json(HTTPStatus.OK, service.save_profession_entry(body))
                elif path == "/api/professions/recipes":
                    self._send_json(HTTPStatus.OK, service.save_crafting_recipe(body))
                elif path == "/api/cosmetics":
                    self._send_json(HTTPStatus.OK, service.save_cosmetic(body))
                elif path == "/api/stash/config":
                    self._send_json(HTTPStatus.OK, service.update_stash_config(body))
                elif path == "/api/quests/auto-sync":
                    self._send_json(HTTPStatus.OK, service.auto_sync_quests_live())
                elif path == "/api/quests/reset":
                    self._send_json(HTTPStatus.OK, service.reset_repeatable_quests(body))
                elif path == "/api/quests/undo":
                    self._send_json(HTTPStatus.OK, service.undo_quest_changes(body))
                elif path == "/api/stash/sync-preview":
                    self._send_json(
                        HTTPStatus.OK,
                        service.preview_stock_sync_live(
                            place=str(body.get("place", "stash")),
                            reset=bool(body.get("reset", False)),
                        ),
                    )
                elif path == "/api/stash/sync-commit":
                    self._send_json(HTTPStatus.OK, service.commit_stock_sync_preview())
                elif path == "/api/stash/sync-undo":
                    self._send_json(HTTPStatus.OK, service.undo_stock_sync())
                elif path == "/api/mirror/config":
                    self._send_json(HTTPStatus.OK, service.configure_mirror_board(body))
                elif path == "/api/maps/pin-override":
                    self._send_json(HTTPStatus.OK, service.save_map_pin_override(body))
                elif path == "/api/maps/pin-reset":
                    self._send_json(HTTPStatus.OK, service.reset_map_pin_override(body))
                elif path == "/api/maps/bookmarks":
                    self._send_json(HTTPStatus.OK, service.save_map_bookmark(body))
                elif path == "/api/maps/temp-bookmarks":
                    self._send_json(HTTPStatus.OK, service.save_map_temp_bookmark(body))
                elif path == "/api/settings/overlay":
                    self._send_json(HTTPStatus.OK, service.update_overlay_settings(body))
                elif path == "/api/diagnostics/hud":
                    self._send_json(HTTPStatus.OK, service.configure_hud_diagnostics(body))
                elif path == "/api/ai/config":
                    self._send_json(HTTPStatus.OK, service.update_ai_config(body))
                elif path == "/api/ai/plan":
                    self._send_json(HTTPStatus.OK, service.plan_ai_command(body))
                elif path == "/api/ai/bridge-prompt":
                    self._send_json(HTTPStatus.OK, service.build_ai_bridge_prompt(body))
                elif path == "/api/ai/parse-json":
                    self._send_json(HTTPStatus.OK, service.parse_ai_bridge_json(body))
                elif path == "/api/ai/apply":
                    self._send_json(HTTPStatus.OK, service.apply_ai_command(body))
                elif path == "/api/ai/undo":
                    self._send_json(HTTPStatus.OK, service.undo_ai_command(body))
                elif path == "/api/system/shutdown":
                    self._send_json(HTTPStatus.OK, service.request_shutdown(body))
                elif path == "/api/system/desktop-shortcut":
                    self._send_json(HTTPStatus.OK, service.create_desktop_shortcut_action(body))
                elif path == "/api/triage/deposit":
                    self._send_json(HTTPStatus.OK, service.deposit_triage(body))
                elif path == "/api/triage/settle":
                    self._send_json(HTTPStatus.OK, service.settle_raid(body))
                elif path == "/api/vision/forget":
                    self._send_json(HTTPStatus.OK, service.forget_vision_templates(body))
                elif path == "/api/vision/reassign":
                    self._send_json(HTTPStatus.OK, service.reassign_vision_templates(body))
                elif path == "/api/games/select":
                    self._send_json(HTTPStatus.OK, service.select_game_pack(body))
                elif path == "/api/hub/acknowledge":
                    self._send_json(HTTPStatus.OK, service.acknowledge_hub(body))
                elif path == "/api/hub/bootstrap-starter":
                    self._send_json(HTTPStatus.OK, service.bootstrap_starter_catalog())
                elif path == "/api/onboarding/auto-import":
                    self._send_json(HTTPStatus.OK, service.run_auto_onboarding(body))
                elif path == "/api/onboarding/upload":
                    self._send_json(HTTPStatus.OK, service.upload_onboarding_file(body))
                elif path == "/api/metaforge/sync":
                    self._send_json(HTTPStatus.OK, service.sync_metaforge_consensus(body))
                elif path == "/api/translations/rollback":
                    self._send_json(HTTPStatus.OK, service.rollback_translations(body))
                elif path == "/api/backup/import":
                    self._send_json(HTTPStatus.OK, service.import_personal_data_backup(body))
                elif path == "/api/items/locations/import":
                    self._send_json(HTTPStatus.OK, service.import_item_location_html(body))
                elif path == "/api/samples/hotkey":
                    self._send_json(
                        HTTPStatus.OK,
                        service.configure_hotkey_collector(
                            enabled=bool(body.get("enabled", False)),
                            hotkey=str(body.get("hotkey", "F3")),
                            tag=str(body.get("tag", "auto")),
                        ),
                    )
                elif path == "/api/samples/watch":
                    self._send_json(
                        HTTPStatus.OK,
                        service.configure_folder_watcher(
                            enabled=bool(body.get("enabled", False)),
                            watch_dir=str(body.get("watch_dir", "")),
                            tag=str(body.get("tag", "f12")),
                        ),
                    )
                elif path == "/api/samples/import-folder":
                    self._send_json(
                        HTTPStatus.OK,
                        service.import_samples_from_folder(
                            str(body.get("source_dir", "")),
                            tag=str(body.get("tag", "f12")),
                        ),
                    )
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown API endpoint: {path}"})
            except ProfileConflictError as exc:
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": str(exc), "code": "profile_conflict", "active_profile_id": service.store.active_profile_id},
                )
            except KeyError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except sqlite3.ProgrammingError as exc:
                if getattr(service, "_closing", False) or "closed database" in str(exc).lower():
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"status": "shutting_down"})
                else:
                    _LOG.exception("Unhandled SQLite error on %s %s", self.command, path)
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Internal error: {exc}"})
            except Exception as exc:
                _LOG.exception("Unhandled API error on %s %s", self.command, path)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Internal error: {exc}"})

        def do_PATCH(self) -> None:
            path = urlparse(self.path).path
            try:
                body = self._read_json_body()
                if m := _ITEM_STOCK_RE.match(path):
                    item_id = unquote(m.group(1))
                    kwargs: dict[str, Any] = {}
                    for k in ("stash", "bag", "safe_pocket", "target", "locked", "recipe_known"):
                        if k in body:
                            kwargs[k] = body[k]
                    if not kwargs:
                        raise ValueError("변경할 재고 또는 목표·보호 필드가 필요합니다.")
                    if "expected_profile_id" in body:
                        kwargs["expected_profile_id"] = body["expected_profile_id"]
                    self._send_json(HTTPStatus.OK, service.update_item_stock(item_id, **kwargs))
                elif m := _ITEM_PREF_RE.match(path):
                    item_id = unquote(m.group(1))
                    kwargs = {}
                    for k in ("target", "locked", "recipe_known"):
                        if k in body:
                            kwargs[k] = body[k]
                    if not kwargs:
                        raise ValueError("target, locked, recipe_known 중 하나 이상 필요합니다.")
                    if "expected_profile_id" in body:
                        kwargs["expected_profile_id"] = body["expected_profile_id"]
                    self._send_json(HTTPStatus.OK, service.update_item_pref(item_id, **kwargs))
                elif path == "/api/quests/status":
                    self._send_json(
                        HTTPStatus.OK,
                        service.update_quest_status(str(body.get("quest_key", "")), str(body.get("state", ""))),
                    )
                elif path == "/api/growth/skill":
                    self._send_json(
                        HTTPStatus.OK,
                        service.set_skill_rank(str(body.get("skill_id", "")), body.get("rank")),
                    )
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown API endpoint: {path}"})
            except ProfileConflictError as exc:
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": str(exc), "code": "profile_conflict", "active_profile_id": service.store.active_profile_id},
                )
            except KeyError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except sqlite3.ProgrammingError as exc:
                if getattr(service, "_closing", False) or "closed database" in str(exc).lower():
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"status": "shutting_down"})
                else:
                    _LOG.exception("Unhandled SQLite error on %s %s", self.command, path)
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Internal error: {exc}"})
            except Exception as exc:
                _LOG.exception("Unhandled API error on %s %s", self.command, path)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Internal error: {exc}"})

        def do_DELETE(self) -> None:
            path = urlparse(self.path).path
            try:
                if m := _SAMPLE_ITEM_RE.match(path):
                    self._send_json(HTTPStatus.OK, service.delete_sample_by_id(unquote(m.group(1))))
                elif m := _RAID_ITEM_RE.match(path):
                    self._send_json(HTTPStatus.OK, service.delete_raid_record(int(m.group(1))))
                elif m := _MAP_BOOKMARK_ITEM_RE.match(path):
                    self._send_json(HTTPStatus.OK, service.delete_map_bookmark(int(m.group(1))))
                elif m := _MAP_TEMP_BOOKMARK_ITEM_RE.match(path):
                    self._send_json(HTTPStatus.OK, service.delete_map_temp_bookmark(int(m.group(1))))
                elif m := _MAP_TEMP_BOOKMARKS_CLEAR_RE.match(path):
                    self._send_json(HTTPStatus.OK, service.clear_map_temp_bookmarks(m.group(1)))
                elif m := _COSMETIC_ITEM_RE.match(path):
                    self._send_json(HTTPStatus.OK, service.delete_cosmetic(unquote(m.group(1))))
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown API endpoint: {path}"})
            except ProfileConflictError as exc:
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": str(exc), "code": "profile_conflict", "active_profile_id": service.store.active_profile_id},
                )
            except KeyError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except sqlite3.ProgrammingError as exc:
                if getattr(service, "_closing", False) or "closed database" in str(exc).lower():
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"status": "shutting_down"})
                else:
                    _LOG.exception("Unhandled SQLite error on %s %s", self.command, path)
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Internal error: {exc}"})
            except Exception as exc:
                _LOG.exception("Unhandled API error on %s %s", self.command, path)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Internal error: {exc}"})

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.assistant_service = service  # type: ignore[attr-defined]
    return server


def main() -> None:
    setup_logging("web_api")
    parser = argparse.ArgumentParser(description="Run local 127.0.0.1 Assistant REST API server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (127.0.0.1 or localhost only)")
    parser.add_argument("--port", type=int, default=39421, help="TCP port (default: 39421)")
    parser.add_argument("--db", default="", help="Optional path to SQLite DB file")
    args = parser.parse_args()

    spec = get_active_game_spec()
    db_path = Path(args.db) if args.db else _default_db_path(spec)
    store = Store(db_path, check_same_thread=False)
    server = create_local_api_server(store, host=args.host, port=args.port, spec=spec)
    _LOG.info("Local API listening on http://%s:%d (DB: %s)", args.host, args.port, db_path)
    print(f"[{spec.display_name}] Local API listening on http://{args.host}:{args.port} (DB: {db_path})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.assistant_service.close()  # type: ignore[attr-defined]
        server.server_close()
        store.db.close()
        close_file_handlers()


if __name__ == "__main__":
    main()
