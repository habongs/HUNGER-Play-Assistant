"""Polite, Low-Load MetaForge HUNGER Collector & Local SQLite Cache (`v3.3.0`).

Collects public HUNGER reference datasets from https://metaforge.app and https://api.metaforge.app
using lightweight SvelteKit `__data.json` & compact JSON map endpoints with strict server-protection controls:
  - Enforces per-origin `robots.txt` (`urllib.robotparser`, RFC 9309) before any request.
  - Hard rate limiter: default `3.5s ± 0.5s` delay between network requests (~15 req/min max,
    safely under MetaForge's official 20 req/min anonymous limit) + optional `X-API-Key`.
  - Sends an honest custom `User-Agent` identifying the project (`HUNGER-Play-Assistant`).
  - Uses local SQLite HTTP response cache (`HA_MF_HttpCache`) with `ETag` / `Last-Modified`
    conditional GETs (`304 Not Modified`) and configurable TTL (default 24 hours) so repeated
    runs make 0 unnecessary server requests.
  - Handles HTTP `429 Too Many Requests` (`Retry-After`) and transient `5xx` with capped
    exponential backoff, and aborts cleanly on anti-bot/CAPTCHA challenges without bypassing.
  - Stores all data in a dedicated local SQLite DB (`%LOCALAPPDATA%\\HungerLocalAssistant\\metaforge\\metaforge_intel.sqlite3`)
    completely isolated from personal `hunger.sqlite3` tables (`AGENTS.md` Rule #3 & #4).

Collected datasets (`v3.3.0`):
  - Database items (12 categories, 774+ items)
  - Masteries (5 trees, 106 nodes EN+KO, 6 Living characters)
  - Quests (99 quests EN+KO: 48 story + 32 daily + 12 weekly + 7 monthly)
  - Quest needed items & container drop probabilities (`perOpening`)
  - Expedition maps (3 maps + 3 multi-floor dungeons, landmarks & non-combat logistics pins)
  - Community mastery builds & loadouts (with equipped item detail slots)

Attribution required by MetaForge guidelines:
  Data source: MetaForge (https://metaforge.app/hunger)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import sqlite3
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

METAFORGE_BASE_URL = "https://metaforge.app"
METAFORGE_API_BASE_URL = "https://api.metaforge.app"
METAFORGE_ATTRIBUTION_URL = "https://metaforge.app/hunger"
METAFORGE_ATTRIBUTION_TEXT = "Data source: MetaForge (https://metaforge.app/hunger)"
DEFAULT_USER_AGENT = (
    "HUNGER-Play-Assistant/3.3.0 (+https://github.com/habongs/HUNGER-Play-Assistant; polite-cache)"
)

METAFORGE_CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS HA_MF_HttpCache (
    url TEXT PRIMARY KEY,
    etag TEXT DEFAULT '',
    last_modified TEXT DEFAULT '',
    status_code INTEGER NOT NULL,
    body_text TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_SyncRun (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT DEFAULT '',
    status TEXT NOT NULL,
    network_requests INTEGER DEFAULT 0,
    cache_hits INTEGER DEFAULT 0,
    not_modified_hits INTEGER DEFAULT 0,
    items_count INTEGER DEFAULT 0,
    mastery_nodes_count INTEGER DEFAULT 0,
    builds_count INTEGER DEFAULT 0,
    loadouts_count INTEGER DEFAULT 0,
    quests_count INTEGER DEFAULT 0,
    needed_items_count INTEGER DEFAULT 0,
    drop_sources_count INTEGER DEFAULT 0,
    maps_count INTEGER DEFAULT 0,
    map_pins_count INTEGER DEFAULT 0,
    latest_release_date TEXT DEFAULT '',
    notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS HA_MF_Item (
    slug TEXT PRIMARY KEY,
    name_en TEXT NOT NULL,
    name_ko TEXT DEFAULT '',
    tab TEXT NOT NULL,
    sub TEXT DEFAULT '',
    rarity TEXT DEFAULT '',
    value INTEGER,
    max_stack INTEGER DEFAULT 1,
    icon TEXT DEFAULT '',
    raw_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_MasteryTree (
    slug TEXT PRIMARY KEY,
    gid TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    colour TEXT DEFAULT '',
    is_combat INTEGER NOT NULL DEFAULT 0,
    tiers_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_MasteryNode (
    gid TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    tree_slug TEXT NOT NULL,
    tier_index INTEGER NOT NULL,
    tier_required INTEGER NOT NULL DEFAULT 0,
    is_combat INTEGER NOT NULL DEFAULT 0,
    name_en TEXT NOT NULL,
    name_ko TEXT DEFAULT '',
    text_en TEXT DEFAULT '',
    text_ko TEXT DEFAULT '',
    max_ranks INTEGER NOT NULL DEFAULT 1,
    values_json TEXT DEFAULT '[]',
    unit TEXT DEFAULT '',
    requires_json TEXT DEFAULT 'null',
    icon TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_Living (
    slug TEXT PRIMARY KEY,
    gid TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT DEFAULT '',
    raw_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_Build (
    build_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    living TEXT DEFAULT '',
    points INTEGER NOT NULL DEFAULT 0,
    upvotes INTEGER NOT NULL DEFAULT 0,
    author_name TEXT DEFAULT '',
    author_id TEXT DEFAULT '',
    created_at TEXT DEFAULT '',
    updated_at TEXT DEFAULT '',
    build_json TEXT NOT NULL,
    splits_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_Loadout (
    loadout_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    living TEXT DEFAULT '',
    total_value INTEGER DEFAULT 0,
    item_count INTEGER DEFAULT 0,
    lead_slug TEXT DEFAULT '',
    lead_name TEXT DEFAULT '',
    upvotes INTEGER NOT NULL DEFAULT 0,
    author_name TEXT DEFAULT '',
    author_id TEXT DEFAULT '',
    created_at TEXT DEFAULT '',
    updated_at TEXT DEFAULT '',
    weapons_json TEXT DEFAULT '[]',
    talents_json TEXT DEFAULT '{}',
    splits_json TEXT DEFAULT '[]',
    detail_data_json TEXT DEFAULT '{}',
    detail_fetched_at TEXT DEFAULT '',
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_ConsensusSnapshot (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_at TEXT NOT NULL,
    source_release_date TEXT DEFAULT '',
    total_builds_raw INTEGER NOT NULL DEFAULT 0,
    valid_builds_used INTEGER NOT NULL DEFAULT 0,
    total_loadouts_raw INTEGER NOT NULL DEFAULT 0,
    valid_loadouts_used INTEGER NOT NULL DEFAULT 0,
    report_json TEXT NOT NULL,
    report_markdown TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_Quest (
    gid TEXT PRIMARY KEY,
    slug TEXT DEFAULT '',
    name_en TEXT NOT NULL,
    giver TEXT DEFAULT '',
    giver_name TEXT DEFAULT '',
    kind TEXT DEFAULT '',
    difficulty TEXT DEFAULT '',
    line TEXT DEFAULT '',
    line_pos INTEGER,
    order_num INTEGER,
    blurb_en TEXT DEFAULT '',
    blurb_ko TEXT DEFAULT '',
    hand_in_en TEXT DEFAULT '',
    hand_in_ko TEXT DEFAULT '',
    requires_json TEXT DEFAULT '[]',
    unlocks_json TEXT DEFAULT '[]',
    maps_json TEXT DEFAULT '[]',
    stages_en_json TEXT DEFAULT '[]',
    stages_ko_json TEXT DEFAULT '[]',
    rewards_json TEXT DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_QuestNeededItem (
    item_slug TEXT NOT NULL,
    quest_gid TEXT NOT NULL,
    qty INTEGER,
    repeatable INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(item_slug, quest_gid)
);

CREATE TABLE IF NOT EXISTS HA_MF_DropSource (
    item_slug TEXT PRIMARY KEY,
    source_slug TEXT DEFAULT '',
    source_name TEXT NOT NULL,
    source_kind TEXT DEFAULT 'container',
    per_opening_prob REAL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_Map (
    slug TEXT PRIMARY KEY,
    gid TEXT DEFAULT '',
    name TEXT NOT NULL,
    kind TEXT DEFAULT 'expedition',
    version TEXT DEFAULT '',
    width INTEGER DEFAULT 4096,
    height INTEGER DEFAULT 4096,
    metres_per_px REAL DEFAULT 0.0,
    points_total INTEGER DEFAULT 0,
    counts_json TEXT DEFAULT '{}',
    dungeons_json TEXT DEFAULT '[]',
    categories_json TEXT DEFAULT '[]',
    labels_json TEXT DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS HA_MF_MapPin (
    map_slug TEXT NOT NULL,
    pin_id TEXT NOT NULL,
    category_key TEXT NOT NULL,
    category_name TEXT DEFAULT '',
    sub_key TEXT NOT NULL,
    sub_name TEXT DEFAULT '',
    name TEXT NOT NULL,
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    nx REAL NOT NULL,
    ny REAL NOT NULL,
    zlayers INTEGER NOT NULL DEFAULT 1,
    is_combat INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(map_slug, pin_id)
);

CREATE INDEX IF NOT EXISTS IDX_HA_MF_Item_Tab ON HA_MF_Item(tab, rarity);
CREATE INDEX IF NOT EXISTS IDX_HA_MF_Node_TreeTier ON HA_MF_MasteryNode(tree_slug, tier_index);
CREATE INDEX IF NOT EXISTS IDX_HA_MF_Build_LivingUpvotes ON HA_MF_Build(living, upvotes DESC);
CREATE INDEX IF NOT EXISTS IDX_HA_MF_Loadout_LivingUpvotes ON HA_MF_Loadout(living, upvotes DESC);
CREATE INDEX IF NOT EXISTS IDX_HA_MF_Quest_KindGiver ON HA_MF_Quest(kind, giver);
CREATE INDEX IF NOT EXISTS IDX_HA_MF_Needed_Item ON HA_MF_QuestNeededItem(item_slug);
CREATE INDEX IF NOT EXISTS IDX_HA_MF_MapPin_MapCatSub ON HA_MF_MapPin(map_slug, category_key, sub_key);
"""

COMBAT_TREE_SLUGS: frozenset[str] = frozenset({"arms", "martial"})
COMBAT_MAP_CATEGORIES: frozenset[str] = frozenset({"hg-creatures", "hg-miniboss"})
MAP_SLUG_TO_LOCAL_ID: dict[str, str] = {
    "sarlat-farm": "sarlat_farm",
    "jacques-bridge": "jacques_bridge",
    "sombre-forest": "sombre_forest",
}
LOCAL_ID_TO_MAP_SLUG: dict[str, str] = {v: k for k, v in MAP_SLUG_TO_LOCAL_ID.items()}


def default_metaforge_dir() -> Path:
    base = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "HungerLocalAssistant" / "metaforge"
    base.mkdir(parents=True, exist_ok=True)
    return base


def default_metaforge_db_path() -> Path:
    return default_metaforge_dir() / "metaforge_intel.sqlite3"


def decode_sveltekit_devalue(data_list: list[Any], idx: Any = 0, memo: dict[int, Any] | None = None) -> Any:
    """Decode SvelteKit `__data.json` compact devalue reference array into standard Python objects."""
    if memo is None:
        memo = {}
    if isinstance(idx, int):
        if idx < 0:
            # devalue special sentinel indices: -1 undefined, -2 NaN, -3 Infinity, -4 -Infinity, -5 -0
            return None
        if idx in memo:
            return memo[idx]
        if idx >= len(data_list):
            return None
        raw = data_list[idx]
        if isinstance(raw, dict):
            out: dict[str, Any] = {}
            memo[idx] = out
            for k, v in raw.items():
                out[k] = decode_sveltekit_devalue(data_list, v, memo)
            return out
        if isinstance(raw, list):
            if raw and isinstance(raw[0], str) and raw[0] in ("Date", "RegExp", "BigInt", "URL"):
                return raw[1] if len(raw) > 1 else None
            if raw and isinstance(raw[0], str) and raw[0] == "Set":
                return [decode_sveltekit_devalue(data_list, item, memo) for item in raw[1:]]
            if raw and isinstance(raw[0], str) and raw[0] == "Map":
                pairs = raw[1:]
                res_map: dict[Any, Any] = {}
                for i in range(0, len(pairs) - 1, 2):
                    mk = decode_sveltekit_devalue(data_list, pairs[i], memo)
                    mv = decode_sveltekit_devalue(data_list, pairs[i + 1], memo)
                    res_map[mk] = mv
                return res_map
            arr: list[Any] = []
            memo[idx] = arr
            for item in raw:
                arr.append(decode_sveltekit_devalue(data_list, item, memo))
            return arr
        return raw
    return idx


def extract_sveltekit_nodes(payload_text: str) -> list[dict[str, Any]]:
    """Parse a SvelteKit `__data.json` payload into decoded data dicts for each data node."""
    parsed = json.loads(payload_text)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("nodes"), list):
        raise ValueError("SvelteKit __data.json 형식이 아닙니다.")
    decoded_nodes: list[dict[str, Any]] = []
    for node in parsed["nodes"]:
        if isinstance(node, dict) and node.get("type") == "data" and isinstance(node.get("data"), list) and node["data"]:
            val = decode_sveltekit_devalue(node["data"], 0)
            decoded_nodes.append(val if isinstance(val, dict) else {"value": val})
        else:
            decoded_nodes.append({})
    return decoded_nodes


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_cache_fresh(fetched_at_iso: str, ttl_hours: float) -> bool:
    if ttl_hours <= 0:
        return False
    try:
        ts = datetime.fromisoformat(fetched_at_iso.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - ts) < timedelta(hours=ttl_hours)
    except Exception:
        return False


def _looks_like_antibot_gate(status_code: int, body_text: str, headers: dict[str, str]) -> bool:
    """Detect Cloudflare Turnstile / CAPTCHA challenges so we abort cleanly without bypassing."""
    low = (body_text or "")[:6000].lower()
    if status_code in (403, 503) and any(
        marker in low
        for marker in (
            "cf-turnstile",
            "just a moment",
            "verify you are human",
            "attention required! | cloudflare",
            "g-recaptcha",
            "hcaptcha",
        )
    ):
        return True
    if headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    return False


@dataclass
class PoliteFetchConfig:
    min_interval_sec: float = 3.5
    jitter_sec: float = 0.5
    cache_ttl_hours: float = 24.0
    timeout_sec: float = 20.0
    max_retries: int = 3
    max_build_pages: int = 12
    max_loadout_pages: int = 5
    fetch_loadout_details: bool = True
    max_loadout_details: int = 25
    include_korean_masteries: bool = True
    include_quests: bool = True
    include_korean_quests: bool = True
    include_maps: bool = True
    include_map_pins: bool = True
    user_agent: str = DEFAULT_USER_AGENT
    api_key: str = ""
    force_refresh: bool = False
    respect_robots_txt: bool = True


@dataclass
class CollectionStats:
    network_requests: int = 0
    cache_hits: int = 0
    not_modified_hits: int = 0
    items_count: int = 0
    mastery_nodes_count: int = 0
    builds_count: int = 0
    loadouts_count: int = 0
    loadout_details_count: int = 0
    quests_count: int = 0
    needed_items_count: int = 0
    drop_sources_count: int = 0
    maps_count: int = 0
    map_pins_count: int = 0
    latest_release_date: str = ""
    warnings: list[str] = field(default_factory=list)


class MetaForgeStore:
    """Dedicated local SQLite store for MetaForge cache & consensus snapshots (isolated from hunger.sqlite3)."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_metaforge_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.db_path), timeout=10.0)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=3000")
        self.db.executescript(METAFORGE_CACHE_SCHEMA)
        self._ensure_sync_run_columns()
        self.db.commit()

    def _ensure_sync_run_columns(self) -> None:
        existing = {
            str(r["name"])
            for r in self.db.execute("PRAGMA table_info(HA_MF_SyncRun)").fetchall()
        }
        additions = (
            ("quests_count", "INTEGER DEFAULT 0"),
            ("needed_items_count", "INTEGER DEFAULT 0"),
            ("drop_sources_count", "INTEGER DEFAULT 0"),
            ("maps_count", "INTEGER DEFAULT 0"),
            ("map_pins_count", "INTEGER DEFAULT 0"),
        )
        for col, ddl in additions:
            if col not in existing:
                self.db.execute(f"ALTER TABLE HA_MF_SyncRun ADD COLUMN {col} {ddl}")

    def get_map_intel(
        self,
        map_key: str,
        *,
        categories: list[str] | None = None,
        include_combat: bool = False,
        pin_limit: int = 1200,
    ) -> dict[str, Any]:
        """Return cached non-combat map metadata, landmarks, dungeons, and pins (0 network calls)."""
        slug = LOCAL_ID_TO_MAP_SLUG.get(map_key, map_key).strip().lower()
        mrow = self.db.execute("SELECT * FROM HA_MF_Map WHERE slug=?", (slug,)).fetchone()
        if mrow is None:
            return {
                "has_map_data": False,
                "map_slug": slug,
                "map_id": MAP_SLUG_TO_LOCAL_ID.get(slug, slug),
                "attribution": {"name": "MetaForge", "url": METAFORGE_ATTRIBUTION_URL, "text": METAFORGE_ATTRIBUTION_TEXT},
                "pins": [],
                "labels": [],
                "dungeons": [],
                "category_counts": {},
            }
        width = max(1, int(mrow["width"] or 4096))
        height = max(1, int(mrow["height"] or 4096))
        labels_raw = json.loads(mrow["labels_json"] or "[]")
        labels = [
            {
                "text": str(lb.get("text") or ""),
                "nx": round(max(0.0, min(1.0, float(lb.get("lng", 0.0)) / width)), 5),
                "ny": round(max(0.0, min(1.0, float(lb.get("lat", 0.0)) / height)), 5),
            }
            for lb in labels_raw
            if isinstance(lb, dict) and lb.get("text")
        ]
        dungeons = json.loads(mrow["dungeons_json"] or "[]")
        cat_counts = {
            str(r["category_key"]): int(r["cnt"])
            for r in self.db.execute(
                """
                SELECT category_key, COUNT(*) AS cnt
                FROM HA_MF_MapPin
                WHERE map_slug=? AND (? = 1 OR is_combat = 0)
                GROUP BY category_key
                """,
                (slug, 1 if include_combat else 0),
            ).fetchall()
        }
        sql = """
            SELECT pin_id, category_key, category_name, sub_key, sub_name, name, nx, ny, zlayers
            FROM HA_MF_MapPin
            WHERE map_slug=?
        """
        params: list[Any] = [slug]
        if not include_combat:
            sql += " AND is_combat = 0"
        if categories:
            clean_cats = [c.strip() for c in categories if c and c.strip()]
            if clean_cats:
                placeholders = ",".join("?" for _ in clean_cats)
                sql += f" AND category_key IN ({placeholders})"
                params.extend(clean_cats)
        sql += " ORDER BY category_key, sub_key, name LIMIT ?"
        params.append(max(1, min(int(pin_limit), 5000)))
        pins = [
            {
                "pin_id": str(r["pin_id"]),
                "category_key": str(r["category_key"]),
                "category_name": str(r["category_name"] or ""),
                "sub_key": str(r["sub_key"]),
                "sub_name": str(r["sub_name"] or ""),
                "name": str(r["name"]),
                "nx": round(float(r["nx"]), 5),
                "ny": round(float(r["ny"]), 5),
                "zlayers": int(r["zlayers"]),
            }
            for r in self.db.execute(sql, params).fetchall()
        ]
        return {
            "has_map_data": True,
            "map_slug": slug,
            "map_id": MAP_SLUG_TO_LOCAL_ID.get(slug, slug),
            "name": str(mrow["name"]),
            "version": str(mrow["version"] or ""),
            "width": width,
            "height": height,
            "metres_per_px": float(mrow["metres_per_px"] or 0.0),
            "points_total": int(mrow["points_total"] or 0),
            "dungeons": dungeons,
            "labels": labels,
            "category_counts": cat_counts,
            "pins": pins,
            "attribution": {"name": "MetaForge", "url": METAFORGE_ATTRIBUTION_URL, "text": METAFORGE_ATTRIBUTION_TEXT},
        }

    def get_quests_intel(self, *, kind: str = "", limit: int = 200) -> dict[str, Any]:
        """Return cached MetaForge quests (EN+KO), needed items, and container drop probabilities."""
        sql = "SELECT * FROM HA_MF_Quest"
        params: list[Any] = []
        if kind and kind.strip().lower() in ("story", "daily", "weekly", "monthly"):
            sql += " WHERE kind=?"
            params.append(kind.strip().lower())
        sql += " ORDER BY CASE kind WHEN 'story' THEN 0 WHEN 'daily' THEN 1 WHEN 'weekly' THEN 2 ELSE 3 END, giver, COALESCE(line_pos, order_num, 999), name_en LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        quests = []
        for r in self.db.execute(sql, params).fetchall():
            quests.append(
                {
                    "gid": str(r["gid"]),
                    "slug": str(r["slug"] or ""),
                    "name_en": str(r["name_en"]),
                    "giver": str(r["giver"] or ""),
                    "giver_name": str(r["giver_name"] or r["giver"] or ""),
                    "kind": str(r["kind"] or ""),
                    "difficulty": str(r["difficulty"] or ""),
                    "line": str(r["line"] or ""),
                    "line_pos": r["line_pos"],
                    "blurb_en": str(r["blurb_en"] or ""),
                    "blurb_ko": str(r["blurb_ko"] or ""),
                    "hand_in_ko": str(r["hand_in_ko"] or r["hand_in_en"] or ""),
                    "requires": json.loads(r["requires_json"] or "[]"),
                    "unlocks": json.loads(r["unlocks_json"] or "[]"),
                    "maps": json.loads(r["maps_json"] or "[]"),
                    "stages_ko": json.loads(r["stages_ko_json"] or "[]"),
                }
            )
        drops = [
            {
                "item_slug": str(r["item_slug"]),
                "source_slug": str(r["source_slug"] or ""),
                "source_name": str(r["source_name"]),
                "source_kind": str(r["source_kind"] or "container"),
                "per_opening_prob": float(r["per_opening_prob"]) if r["per_opening_prob"] is not None else None,
            }
            for r in self.db.execute(
                "SELECT * FROM HA_MF_DropSource WHERE source_kind='container' ORDER BY per_opening_prob DESC"
            ).fetchall()
        ]
        return {
            "has_quest_data": bool(quests),
            "quests_count": len(quests),
            "quests": quests,
            "container_drop_sources": drops,
            "attribution": {"name": "MetaForge", "url": METAFORGE_ATTRIBUTION_URL, "text": METAFORGE_ATTRIBUTION_TEXT},
        }

    def close(self) -> None:
        try:
            self.db.close()
        except Exception:
            pass

    def get_http_cache(self, url: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM HA_MF_HttpCache WHERE url=?", (url,)).fetchone()

    def put_http_cache(
        self,
        url: str,
        *,
        status_code: int,
        body_text: str,
        etag: str = "",
        last_modified: str = "",
    ) -> None:
        now = _utc_now_iso()
        with self.db:
            self.db.execute(
                """
                INSERT OR REPLACE INTO HA_MF_HttpCache(url, etag, last_modified, status_code, body_text, fetched_at)
                VALUES(?, ?, ?, ?, ?, ?)
                """,
                (url, etag or "", last_modified or "", int(status_code), body_text, now),
            )

    def touch_http_cache(self, url: str) -> None:
        with self.db:
            self.db.execute("UPDATE HA_MF_HttpCache SET fetched_at=? WHERE url=?", (_utc_now_iso(), url))

    def get_latest_consensus(self) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT * FROM HA_MF_ConsensusSnapshot ORDER BY snapshot_id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return {
            "snapshot_id": int(row["snapshot_id"]),
            "generated_at": row["generated_at"],
            "source_release_date": row["source_release_date"],
            "total_builds_raw": int(row["total_builds_raw"]),
            "valid_builds_used": int(row["valid_builds_used"]),
            "total_loadouts_raw": int(row["total_loadouts_raw"]),
            "valid_loadouts_used": int(row["valid_loadouts_used"]),
            "report": json.loads(row["report_json"]),
            "report_markdown": row["report_markdown"],
        }


class PoliteMetaForgeCollector:
    """Rate-limited, cache-first MetaForge HUNGER collector."""

    def __init__(
        self,
        store: MetaForgeStore,
        *,
        config: PoliteFetchConfig | None = None,
        transport: Callable[[str, dict[str, str], float], tuple[int, dict[str, str], str]] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        progress_cb: Callable[[str], None] | None = None,
    ) -> None:
        self.store = store
        self.cfg = config or PoliteFetchConfig()
        self._transport = transport or self._urllib_transport
        self._sleep = sleep_fn or time.sleep
        self._progress = progress_cb
        self._last_request_monotonic: float = 0.0
        self._robots_by_origin: dict[str, urllib.robotparser.RobotFileParser] = {}

    def _emit(self, msg: str) -> None:
        if self._progress is not None:
            try:
                self._progress(msg)
            except Exception:
                pass

    @staticmethod
    def _urllib_transport(url: str, headers: dict[str, str], timeout: float) -> tuple[int, dict[str, str], str]:
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                body = resp.read().decode("utf-8", "replace")
                return int(resp.status), hdrs, body
        except urllib.error.HTTPError as exc:
            hdrs = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
            body = ""
            try:
                body = exc.read().decode("utf-8", "replace")
            except Exception:
                pass
            return int(exc.code), hdrs, body

    def _wait_polite_interval(self) -> None:
        if self._last_request_monotonic <= 0.0:
            return
        min_gap = max(0.0, float(self.cfg.min_interval_sec))
        jitter = random.uniform(0.0, max(0.0, float(self.cfg.jitter_sec)))
        target_gap = min_gap + jitter
        elapsed = time.monotonic() - self._last_request_monotonic
        if elapsed < target_gap:
            self._sleep(target_gap - elapsed)

    @staticmethod
    def _origin_of(url: str) -> str:
        parsed = urllib.parse.urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}".lower()

    def _ensure_robots_loaded(self, url: str, stats: CollectionStats) -> urllib.robotparser.RobotFileParser | None:
        if not self.cfg.respect_robots_txt:
            return None
        origin = self._origin_of(url)
        if origin in self._robots_by_origin:
            return self._robots_by_origin[origin]
        robots_url = f"{origin}/robots.txt"
        body = self._fetch_text(robots_url, stats, accept="text/plain,*/*", check_robots=False, allow_404=True)
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(robots_url)
        if body is None:
            # RFC 9309: HTTP 404 for robots.txt means no crawl restrictions on this origin.
            rp.parse(["User-agent: *", "Allow: /"])
        else:
            rp.parse(body.splitlines())
        self._robots_by_origin[origin] = rp
        return rp

    def _check_robots_allowed(self, url: str, rp: urllib.robotparser.RobotFileParser | None) -> bool:
        if not self.cfg.respect_robots_txt or rp is None:
            return True
        return bool(rp.can_fetch(self.cfg.user_agent, url))

    def _fetch_text(
        self,
        url: str,
        stats: CollectionStats,
        *,
        accept: str = "application/json",
        check_robots: bool = True,
        allow_404: bool = False,
    ) -> str | None:
        if check_robots:
            rp = self._ensure_robots_loaded(url, stats)
            if not self._check_robots_allowed(url, rp):
                raise PermissionError(f"robots.txt 정책에 의해 차단된 경로입니다: {url}")

        cached = self.store.get_http_cache(url)
        if cached is not None and not self.cfg.force_refresh:
            if _is_cache_fresh(cached["fetched_at"], self.cfg.cache_ttl_hours):
                stats.cache_hits += 1
                if int(cached["status_code"]) == 404 and allow_404:
                    return None
                if int(cached["status_code"]) == 200:
                    return str(cached["body_text"])

        headers = {
            "User-Agent": self.cfg.user_agent,
            "Accept": accept,
        }
        api_key = (self.cfg.api_key or os.getenv("METAFORGE_API_KEY", "")).strip()
        if api_key:
            headers["X-API-Key"] = api_key
        if cached is not None and int(cached["status_code"]) == 200:
            if cached["etag"]:
                headers["If-None-Match"] = str(cached["etag"])
            if cached["last_modified"]:
                headers["If-Modified-Since"] = str(cached["last_modified"])

        for attempt in range(max(1, int(self.cfg.max_retries)) + 1):
            self._wait_polite_interval()
            self._last_request_monotonic = time.monotonic()
            stats.network_requests += 1
            status, resp_headers, body = self._transport(url, headers, float(self.cfg.timeout_sec))

            if _looks_like_antibot_gate(status, body, resp_headers):
                raise RuntimeError(
                    f"MetaForge가 봇 차단/인증(CAPTCHA/Turnstile)을 반환했습니다(HTTP {status}). "
                    "우회를 시도하지 않고 수집을 중단합니다."
                )

            if status == 304 and cached is not None:
                stats.not_modified_hits += 1
                self.store.touch_http_cache(url)
                return str(cached["body_text"])

            if status == 200:
                self.store.put_http_cache(
                    url,
                    status_code=status,
                    body_text=body,
                    etag=resp_headers.get("etag", ""),
                    last_modified=resp_headers.get("last-modified", ""),
                )
                return body

            if status == 404 and allow_404:
                self.store.put_http_cache(
                    url,
                    status_code=404,
                    body_text="",
                    etag="",
                    last_modified="",
                )
                return None

            if status == 429 or (500 <= status <= 599):
                if attempt >= self.cfg.max_retries:
                    raise RuntimeError(f"MetaForge HTTP {status} 재시도 한도 초과: {url}")
                retry_hdr = resp_headers.get("retry-after", "").strip()
                try:
                    wait_s = max(float(retry_hdr), self.cfg.min_interval_sec) if retry_hdr else (
                        self.cfg.min_interval_sec * (2 ** (attempt + 1))
                    )
                except ValueError:
                    wait_s = self.cfg.min_interval_sec * (2 ** (attempt + 1))
                wait_s = min(wait_s, 65.0)
                stats.warnings.append(f"HTTP {status} ({url}) -> {wait_s:.1f}초 백오프 대기")
                self._emit(f"서버 보호 대기 중 (HTTP {status}, {wait_s:.1f}초)...")
                self._sleep(wait_s)
                continue

            raise RuntimeError(f"MetaForge 요청 실패 (HTTP {status}): {url}")

        raise RuntimeError(f"MetaForge 요청 실패: {url}")

    def collect_all(self) -> CollectionStats:
        """Politely collect HUNGER database, masteries, quests, maps, mastery builds, and loadouts."""
        stats = CollectionStats()
        started_at = _utc_now_iso()
        cur = self.store.db.execute(
            "INSERT INTO HA_MF_SyncRun(started_at, status) VALUES(?, 'running')",
            (started_at,),
        )
        run_id = int(cur.lastrowid)
        self.store.db.commit()

        try:
            self._emit("1/6 숙련 트리 · 스킬 106종 · 캐릭터 정보 수집 중...")
            self._collect_masteries(stats)

            self._emit("2/6 전체 아이템 데이터베이스(12개 분류) 수집 중...")
            self._collect_database_items(stats)

            if self.cfg.include_quests:
                self._emit("3/6 퀘스트(EN+KO) · 필수 아이템 & 컨테이너 드롭률 수집 중...")
                self._collect_quests_and_needed_items(stats)

            if self.cfg.include_maps:
                self._emit("4/6 탐험 지도(3종 + 던전 3종) & 비전투 마커 수집 중...")
                self._collect_maps(stats)

            self._emit("5/6 커뮤니티 숙련 빌드 전 페이지 수집 중...")
            self._collect_mastery_builds(stats)

            self._emit("6/6 커뮤니티 로드아웃 및 상세 장비 슬롯 수집 중...")
            self._collect_loadouts(stats)

            with self.store.db:
                self.store.db.execute(
                    """
                    UPDATE HA_MF_SyncRun
                    SET finished_at=?, status='ok', network_requests=?, cache_hits=?,
                        not_modified_hits=?, items_count=?, mastery_nodes_count=?,
                        builds_count=?, loadouts_count=?, quests_count=?,
                        needed_items_count=?, drop_sources_count=?,
                        maps_count=?, map_pins_count=?, latest_release_date=?, notes=?
                    WHERE run_id=?
                    """,
                    (
                        _utc_now_iso(),
                        stats.network_requests,
                        stats.cache_hits,
                        stats.not_modified_hits,
                        stats.items_count,
                        stats.mastery_nodes_count,
                        stats.builds_count,
                        stats.loadouts_count,
                        stats.quests_count,
                        stats.needed_items_count,
                        stats.drop_sources_count,
                        stats.maps_count,
                        stats.map_pins_count,
                        stats.latest_release_date,
                        "; ".join(stats.warnings),
                        run_id,
                    ),
                )
            self._emit(
                f"수집 완료 (네트워크 {stats.network_requests}회 · 캐시 {stats.cache_hits}회 · "
                f"아이템 {stats.items_count}종 · 퀘스트 {stats.quests_count}종 · "
                f"지도 {stats.maps_count}종/{stats.map_pins_count}핀 · "
                f"빌드 {stats.builds_count}건 · 로드아웃 {stats.loadouts_count}건)"
            )
            return stats
        except Exception as exc:
            with self.store.db:
                self.store.db.execute(
                    "UPDATE HA_MF_SyncRun SET finished_at=?, status='error', notes=? WHERE run_id=?",
                    (_utc_now_iso(), str(exc), run_id),
                )
            raise

    def _collect_masteries(self, stats: CollectionStats) -> None:
        raw_en = self._fetch_text(f"{METAFORGE_BASE_URL}/hunger/masteries/__data.json", stats)
        nodes_en = extract_sveltekit_nodes(raw_en)
        if nodes_en and isinstance(nodes_en[0], dict):
            rel = str(nodes_en[0].get("latestReleaseDate") or "").strip()
            if rel:
                stats.latest_release_date = rel
        page_en = nodes_en[2] if len(nodes_en) > 2 else {}
        data_en = page_en.get("data") if isinstance(page_en.get("data"), dict) else {}

        # Optional Korean description map from `/hunger/ko/masteries/__data.json` (1 single request!)
        ko_node_by_gid: dict[str, dict[str, Any]] = {}
        if self.cfg.include_korean_masteries:
            try:
                raw_ko = self._fetch_text(f"{METAFORGE_BASE_URL}/hunger/ko/masteries/__data.json", stats)
                nodes_ko = extract_sveltekit_nodes(raw_ko)
                page_ko = nodes_ko[2] if len(nodes_ko) > 2 else {}
                data_ko = page_ko.get("data") if isinstance(page_ko.get("data"), dict) else {}
                for kn in data_ko.get("nodes") or []:
                    if isinstance(kn, dict) and kn.get("gid"):
                        ko_node_by_gid[str(kn["gid"])] = kn
            except Exception as exc:
                stats.warnings.append(f"한국어 숙련 설명 로드 생략: {exc}")

        trees = data_en.get("trees") or []
        node_tree_tier: dict[str, tuple[str, int, int]] = {}
        now = _utc_now_iso()

        with self.store.db:
            for t in trees:
                if not isinstance(t, dict) or not t.get("slug"):
                    continue
                tslug = str(t["slug"]).strip().lower()
                is_combat = 1 if tslug in COMBAT_TREE_SLUGS else 0
                tiers = t.get("tiers") or []
                for tier in tiers:
                    if not isinstance(tier, dict):
                        continue
                    t_idx = int(tier.get("index", 0))
                    t_req = int(tier.get("required", 0))
                    for ngid in tier.get("nodes") or []:
                        node_tree_tier[str(ngid)] = (tslug, t_idx, t_req)
                self.store.db.execute(
                    """
                    INSERT OR REPLACE INTO HA_MF_MasteryTree
                    (slug, gid, name, description, colour, is_combat, tiers_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tslug,
                        str(t.get("gid") or tslug),
                        str(t.get("name") or tslug),
                        str(t.get("description") or ""),
                        str(t.get("colour") or ""),
                        is_combat,
                        json.dumps(tiers, ensure_ascii=False),
                        now,
                    ),
                )

            m_nodes = data_en.get("nodes") or []
            for n in m_nodes:
                if not isinstance(n, dict) or not n.get("gid"):
                    continue
                gid = str(n["gid"])
                tslug, t_idx, t_req = node_tree_tier.get(gid, ("unknown", 0, 0))
                is_combat = 1 if tslug in COMBAT_TREE_SLUGS else 0
                ko_n = ko_node_by_gid.get(gid, {})
                self.store.db.execute(
                    """
                    INSERT OR REPLACE INTO HA_MF_MasteryNode
                    (gid, slug, tree_slug, tier_index, tier_required, is_combat,
                     name_en, name_ko, text_en, text_ko, max_ranks, values_json,
                     unit, requires_json, icon, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        gid,
                        str(n.get("slug") or ""),
                        tslug,
                        t_idx,
                        t_req,
                        is_combat,
                        str(n.get("name") or gid),
                        str(ko_n.get("name") or ""),
                        str(n.get("text") or ""),
                        str(ko_n.get("text") or ""),
                        max(1, int(n.get("ranks") or 1)),
                        json.dumps(n.get("values") or [], ensure_ascii=False),
                        str(n.get("unit") or ""),
                        json.dumps(n.get("requires"), ensure_ascii=False),
                        str(n.get("icon") or ""),
                        now,
                    ),
                )
                stats.mastery_nodes_count += 1

            living_raw = data_en.get("living") or []
            living_iter = living_raw.values() if isinstance(living_raw, dict) else living_raw
            for lv in living_iter:
                if not isinstance(lv, dict) or not lv.get("slug"):
                    continue
                self.store.db.execute(
                    """
                    INSERT OR REPLACE INTO HA_MF_Living(slug, gid, name, role, raw_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(lv["slug"]).strip().lower(),
                        str(lv.get("gid") or ""),
                        str(lv.get("name") or lv["slug"]),
                        str(lv.get("role") or ""),
                        json.dumps(lv, ensure_ascii=False),
                        now,
                    ),
                )

    def _collect_database_items(self, stats: CollectionStats) -> None:
        raw_db = self._fetch_text(f"{METAFORGE_BASE_URL}/hunger/database/all/__data.json", stats)
        nodes_db = extract_sveltekit_nodes(raw_db)
        page_db = nodes_db[2] if len(nodes_db) > 2 else {}
        lst = page_db.get("list") if isinstance(page_db.get("list"), dict) else {}
        rows = lst.get("rows") or []
        now = _utc_now_iso()

        with self.store.db:
            for item in rows:
                if not isinstance(item, dict) or not item.get("slug"):
                    continue
                val = item.get("value")
                clean_val = int(val) if isinstance(val, (int, float)) else None
                stack = int(item.get("stack") or 1)
                self.store.db.execute(
                    """
                    INSERT OR REPLACE INTO HA_MF_Item
                    (slug, name_en, name_ko, tab, sub, rarity, value, max_stack, icon, raw_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(item["slug"]),
                        str(item.get("name") or item["slug"]),
                        "",
                        str(item.get("tab") or ""),
                        str(item.get("sub") or ""),
                        str(item.get("rarity") or ""),
                        clean_val,
                        max(1, stack),
                        str(item.get("icon") or ""),
                        json.dumps(item, ensure_ascii=False),
                        now,
                    ),
                )
                stats.items_count += 1

    def _collect_quests_and_needed_items(self, stats: CollectionStats) -> None:
        raw_q = self._fetch_text(f"{METAFORGE_BASE_URL}/hunger/quests/__data.json", stats, allow_404=True)
        if not raw_q:
            return
        nodes_q = extract_sveltekit_nodes(raw_q)
        p2 = nodes_q[2] if len(nodes_q) > 2 else {}
        q_bundle = p2.get("quests") if isinstance(p2.get("quests"), dict) else {}
        q_list_en = q_bundle.get("quests") or []
        givers_by_slug = {
            str(g.get("slug") or "").strip().lower(): str(g.get("name") or g.get("slug") or "")
            for g in (q_bundle.get("givers") or [])
            if isinstance(g, dict) and g.get("slug")
        }

        # Optional Korean quest descriptions/stages (1 lightweight request)
        ko_by_gid: dict[str, dict[str, Any]] = {}
        if self.cfg.include_korean_quests:
            try:
                raw_ko = self._fetch_text(f"{METAFORGE_BASE_URL}/hunger/ko/quests/__data.json", stats, allow_404=True)
                if raw_ko:
                    nodes_ko = extract_sveltekit_nodes(raw_ko)
                    p2_ko = nodes_ko[2] if len(nodes_ko) > 2 else {}
                    q_bundle_ko = p2_ko.get("quests") if isinstance(p2_ko.get("quests"), dict) else {}
                    for qk in q_bundle_ko.get("quests") or []:
                        if isinstance(qk, dict) and qk.get("gid"):
                            ko_by_gid[str(qk["gid"])] = qk
            except Exception as exc:
                stats.warnings.append(f"한국어 퀘스트 설명 로드 생략: {exc}")

        # Needed items & container drop probabilities (1 lightweight request)
        ni_keep: list[dict[str, Any]] = []
        ni_sources: dict[str, Any] = {}
        ni_items: dict[str, Any] = {}
        ni_slug_by_gid: dict[str, str] = {}
        try:
            raw_ni = self._fetch_text(f"{METAFORGE_BASE_URL}/hunger/needed-items/__data.json", stats, allow_404=True)
            if raw_ni:
                nodes_ni = extract_sveltekit_nodes(raw_ni)
                p2_ni = nodes_ni[2] if len(nodes_ni) > 2 else {}
                keep_obj = p2_ni.get("keep") if isinstance(p2_ni.get("keep"), dict) else {}
                ni_keep = keep_obj.get("keep") or []
                ni_sources = keep_obj.get("sources") if isinstance(keep_obj.get("sources"), dict) else {}
                ni_items = keep_obj.get("items") if isinstance(keep_obj.get("items"), dict) else {}
                for qn in keep_obj.get("quests") or []:
                    if isinstance(qn, dict) and qn.get("gid") and qn.get("slug"):
                        ni_slug_by_gid[str(qn["gid"])] = str(qn["slug"])
        except Exception as exc:
            stats.warnings.append(f"퀘스트 필수품/드롭률 로드 생략: {exc}")

        now = _utc_now_iso()
        with self.store.db:
            for q in q_list_en:
                if not isinstance(q, dict) or not q.get("gid"):
                    continue
                gid = str(q["gid"])
                qk = ko_by_gid.get(gid, {})
                giver_slug = str(q.get("giver") or "").strip().lower()
                giver_name = givers_by_slug.get(giver_slug, giver_slug)
                q_slug = str(q.get("slug") or ni_slug_by_gid.get(gid) or "")
                self.store.db.execute(
                    """
                    INSERT OR REPLACE INTO HA_MF_Quest
                    (gid, slug, name_en, giver, giver_name, kind, difficulty, line, line_pos, order_num,
                     blurb_en, blurb_ko, hand_in_en, hand_in_ko, requires_json, unlocks_json, maps_json,
                     stages_en_json, stages_ko_json, rewards_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        gid,
                        q_slug,
                        str(q.get("name") or gid),
                        giver_slug,
                        giver_name,
                        str(q.get("kind") or ""),
                        str(q.get("difficulty") or ""),
                        str(q.get("line") or ""),
                        int(q["linePos"]) if q.get("linePos") is not None else None,
                        int(q["order"]) if q.get("order") is not None else None,
                        str(q.get("blurb") or ""),
                        str(qk.get("blurb") or ""),
                        str(q.get("handIn") or ""),
                        str(qk.get("handIn") or ""),
                        json.dumps(q.get("requires") or [], ensure_ascii=False),
                        json.dumps(q.get("unlocks") or [], ensure_ascii=False),
                        json.dumps(q.get("maps") or [], ensure_ascii=False),
                        json.dumps(q.get("stages") or [], ensure_ascii=False),
                        json.dumps(qk.get("stages") or [], ensure_ascii=False),
                        json.dumps(q.get("rewards") or [], ensure_ascii=False),
                        now,
                    ),
                )
                stats.quests_count += 1

            # Ensure any item referenced in needed-items exists in HA_MF_Item
            for slug, it in ni_items.items():
                if not isinstance(it, dict) or not slug:
                    continue
                val = it.get("value")
                clean_val = int(val) if isinstance(val, (int, float)) else None
                stack = max(1, int(it.get("stack") or 1))
                self.store.db.execute(
                    """
                    INSERT OR IGNORE INTO HA_MF_Item
                    (slug, name_en, name_ko, tab, sub, rarity, value, max_stack, icon, raw_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(slug),
                        str(it.get("name") or slug),
                        "",
                        str(it.get("tab") or ""),
                        str(it.get("sub") or ""),
                        str(it.get("rarity") or ""),
                        clean_val,
                        stack,
                        str(it.get("icon") or ""),
                        json.dumps(it, ensure_ascii=False),
                        now,
                    ),
                )

            if ni_keep:
                self.store.db.execute("DELETE FROM HA_MF_QuestNeededItem")
                for entry in ni_keep:
                    if not isinstance(entry, dict) or not entry.get("item"):
                        continue
                    islug = str(entry["item"])
                    for qref in entry.get("quests") or []:
                        if not isinstance(qref, dict) or not qref.get("quest"):
                            continue
                        qty = qref.get("qty")
                        self.store.db.execute(
                            """
                            INSERT OR REPLACE INTO HA_MF_QuestNeededItem
                            (item_slug, quest_gid, qty, repeatable, updated_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                islug,
                                str(qref["quest"]),
                                int(qty) if isinstance(qty, (int, float)) else None,
                                1 if qref.get("repeatable") else 0,
                                now,
                            ),
                        )
                        stats.needed_items_count += 1

            for islug, src in ni_sources.items():
                if not isinstance(src, dict) or not islug or not src.get("name"):
                    continue
                prob = src.get("perOpening")
                clean_prob = float(prob) if isinstance(prob, (int, float)) and 0.0 <= float(prob) <= 1.0 else None
                self.store.db.execute(
                    """
                    INSERT OR REPLACE INTO HA_MF_DropSource
                    (item_slug, source_slug, source_name, source_kind, per_opening_prob, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(islug),
                        str(src.get("slug") or ""),
                        str(src["name"]),
                        str(src.get("kind") or "container"),
                        clean_prob,
                        now,
                    ),
                )
                stats.drop_sources_count += 1

    def _collect_maps(self, stats: CollectionStats) -> None:
        raw_root = self._fetch_text(f"{METAFORGE_BASE_URL}/hunger/map/__data.json", stats, allow_404=True)
        if not raw_root:
            return
        nodes_root = extract_sveltekit_nodes(raw_root)
        p2 = nodes_root[2] if len(nodes_root) > 2 else {}
        maps_list = p2.get("maps") or []
        now = _utc_now_iso()

        for m in maps_list:
            if not isinstance(m, dict) or not m.get("slug"):
                continue
            mslug = str(m["slug"]).strip().lower()
            m_version = ""
            width = 4096
            height = 4096
            m_per_px = 0.0
            categories: list[dict[str, Any]] = []
            labels: list[dict[str, Any]] = []
            dungeons = m.get("dungeons") or []
            pin_rows: list[tuple[Any, ...]] = []

            if self.cfg.include_map_pins:
                try:
                    raw_map = self._fetch_text(
                        f"{METAFORGE_API_BASE_URL}/hunger/map/{urllib.parse.quote(mslug)}",
                        stats,
                        allow_404=True,
                    )
                    if raw_map:
                        mobj = json.loads(raw_map)
                        if isinstance(mobj, dict):
                            m_version = str(mobj.get("version") or "")
                            minfo = mobj.get("map") if isinstance(mobj.get("map"), dict) else {}
                            width = max(1, int(minfo.get("width") or 4096))
                            height = max(1, int(minfo.get("height") or 4096))
                            m_per_px = float(minfo.get("metresPerPx") or 0.0)
                            categories = mobj.get("categories") or []
                            labels = mobj.get("labels") or []
                            if mobj.get("dungeons"):
                                dungeons = mobj["dungeons"]

                            # Build lookup: sub_key -> (category_key, category_name, sub_name)
                            sub_meta: dict[str, tuple[str, str, str]] = {}
                            for cat in categories:
                                if not isinstance(cat, dict):
                                    continue
                                ckey = str(cat.get("key") or "")
                                cname = str(cat.get("name") or ckey)
                                for sub in cat.get("subs") or []:
                                    if isinstance(sub, dict) and sub.get("key"):
                                        sub_meta[str(sub["key"])] = (ckey, cname, str(sub.get("name") or sub["key"]))

                            subs_arr = mobj.get("subs") or []
                            names_arr = mobj.get("names") or []
                            for p in mobj.get("pins") or []:
                                if not isinstance(p, list) or len(p) < 5:
                                    continue
                                pid = str(p[0])
                                lat = float(p[1])
                                lng = float(p[2])
                                s_idx = int(p[3])
                                n_idx = int(p[4])
                                floor_idx = int(p[5]) if len(p) > 5 and p[5] is not None else 0
                                zlayers = 1 << floor_idx
                                sub_key = str(subs_arr[s_idx]) if 0 <= s_idx < len(subs_arr) else "unknown"
                                pin_name = str(names_arr[n_idx]) if 0 <= n_idx < len(names_arr) else sub_key
                                ckey, cname, sname = sub_meta.get(sub_key, ("other", "Other", sub_key))
                                is_combat = 1 if ckey in COMBAT_MAP_CATEGORIES else 0
                                nx = max(0.0, min(1.0, lng / width))
                                ny = max(0.0, min(1.0, lat / height))
                                pin_rows.append(
                                    (mslug, pid, ckey, cname, sub_key, sname, pin_name, lat, lng, nx, ny, zlayers, is_combat)
                                )
                except Exception as exc:
                    stats.warnings.append(f"지도 상세 마커({mslug}) 생략: {exc}")

            with self.store.db:
                self.store.db.execute(
                    """
                    INSERT OR REPLACE INTO HA_MF_Map
                    (slug, gid, name, kind, version, width, height, metres_per_px,
                     points_total, counts_json, dungeons_json, categories_json, labels_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mslug,
                        str(m.get("gid") or ""),
                        str(m.get("name") or mslug),
                        str(m.get("kind") or "expedition"),
                        m_version,
                        width,
                        height,
                        m_per_px,
                        int(m.get("points") or len(pin_rows)),
                        json.dumps(m.get("counts") or {}, ensure_ascii=False),
                        json.dumps(dungeons, ensure_ascii=False),
                        json.dumps(categories, ensure_ascii=False),
                        json.dumps(labels, ensure_ascii=False),
                        now,
                    ),
                )
                if pin_rows:
                    self.store.db.execute("DELETE FROM HA_MF_MapPin WHERE map_slug=?", (mslug,))
                    self.store.db.executemany(
                        """
                        INSERT OR REPLACE INTO HA_MF_MapPin
                        (map_slug, pin_id, category_key, category_name, sub_key, sub_name,
                         name, lat, lng, nx, ny, zlayers, is_combat)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        pin_rows,
                    )
                    stats.map_pins_count += len(pin_rows)
            stats.maps_count += 1
            self._emit(f"지도 수집 중 ({m.get('name', mslug)} · {len(pin_rows)}개 마커)...")

    def _collect_mastery_builds(self, stats: CollectionStats) -> None:
        page = 1
        total_pages = 1
        seen_ids: set[str] = set()
        now = _utc_now_iso()

        while page <= total_pages and page <= max(1, int(self.cfg.max_build_pages)):
            url = (
                f"{METAFORGE_BASE_URL}/hunger/mastery-builds/__data.json"
                if page == 1
                else f"{METAFORGE_BASE_URL}/hunger/mastery-builds/__data.json?page={page}"
            )
            raw = self._fetch_text(url, stats)
            nodes = extract_sveltekit_nodes(raw)
            p2 = nodes[2] if len(nodes) > 2 else {}
            if page == 1:
                total_pages = max(1, int(p2.get("totalPages") or 1))
            builds = p2.get("builds") or []
            splits = p2.get("splits") if isinstance(p2.get("splits"), dict) else {}
            if not builds:
                break

            with self.store.db:
                for b in builds:
                    if not isinstance(b, dict) or not b.get("id"):
                        continue
                    bid = str(b["id"])
                    if bid in seen_ids:
                        continue
                    seen_ids.add(bid)
                    author = b.get("author") if isinstance(b.get("author"), dict) else {}
                    self.store.db.execute(
                        """
                        INSERT OR REPLACE INTO HA_MF_Build
                        (build_id, slug, title, description, living, points, upvotes,
                         author_name, author_id, created_at, updated_at, build_json, splits_json, fetched_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            bid,
                            str(b.get("slug") or ""),
                            str(b.get("title") or ""),
                            str(b.get("description") or ""),
                            str(b.get("living") or "").strip().lower(),
                            int(b.get("points") or 0),
                            int(b.get("upvotes") or 0),
                            str(author.get("fullName") or author.get("username") or ""),
                            str(b.get("userId") or ""),
                            str(b.get("createdAt") or ""),
                            str(b.get("updatedAt") or ""),
                            json.dumps(b.get("build") or {}, ensure_ascii=False),
                            json.dumps(splits.get(bid) or [], ensure_ascii=False),
                            now,
                        ),
                    )
                    stats.builds_count += 1
            self._emit(f"숙련 빌드 수집 중 ({page}/{min(total_pages, self.cfg.max_build_pages)}페이지 · 누적 {stats.builds_count}건)...")
            page += 1

    def _collect_loadouts(self, stats: CollectionStats) -> None:
        page = 1
        total_pages = 1
        seen_ids: set[str] = set()
        details_to_fetch: list[tuple[str, str, str]] = []
        now = _utc_now_iso()

        while page <= total_pages and page <= max(1, int(self.cfg.max_loadout_pages)):
            url = (
                f"{METAFORGE_BASE_URL}/hunger/loadouts/__data.json"
                if page == 1
                else f"{METAFORGE_BASE_URL}/hunger/loadouts/__data.json?page={page}"
            )
            raw = self._fetch_text(url, stats)
            nodes = extract_sveltekit_nodes(raw)
            p2 = nodes[2] if len(nodes) > 2 else {}
            if page == 1:
                total_pages = max(1, int(p2.get("totalPages") or 1))
            loadouts = p2.get("loadouts") or []
            splits = p2.get("splits") if isinstance(p2.get("splits"), dict) else {}
            if not loadouts:
                break

            with self.store.db:
                for lo in loadouts:
                    if not isinstance(lo, dict) or not lo.get("id"):
                        continue
                    lid = str(lo["id"])
                    if lid in seen_ids:
                        continue
                    seen_ids.add(lid)
                    slug = str(lo.get("slug") or "")
                    item_cnt = int(lo.get("itemCount") or 0)
                    upd_at = str(lo.get("updatedAt") or "")
                    author = lo.get("author") if isinstance(lo.get("author"), dict) else {}

                    existing = self.store.db.execute(
                        "SELECT updated_at, detail_data_json, detail_fetched_at FROM HA_MF_Loadout WHERE loadout_id=?",
                        (lid,),
                    ).fetchone()
                    prev_detail = str(existing["detail_data_json"]) if existing else "{}"
                    prev_detail_ts = str(existing["detail_fetched_at"]) if existing else ""
                    prev_upd = str(existing["updated_at"]) if existing else ""

                    self.store.db.execute(
                        """
                        INSERT OR REPLACE INTO HA_MF_Loadout
                        (loadout_id, slug, title, description, living, total_value, item_count,
                         lead_slug, lead_name, upvotes, author_name, author_id,
                         created_at, updated_at, weapons_json, talents_json, splits_json,
                         detail_data_json, detail_fetched_at, fetched_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            lid,
                            slug,
                            str(lo.get("title") or ""),
                            str(lo.get("description") or ""),
                            str(lo.get("living") or "").strip().lower(),
                            int(lo.get("value") or 0),
                            item_cnt,
                            str(lo.get("leadSlug") or ""),
                            str(lo.get("leadName") or ""),
                            int(lo.get("upvotes") or 0),
                            str(author.get("fullName") or author.get("username") or ""),
                            str(lo.get("userId") or ""),
                            str(lo.get("createdAt") or ""),
                            upd_at,
                            json.dumps(lo.get("weapons") or [], ensure_ascii=False),
                            json.dumps(lo.get("talents") or {}, ensure_ascii=False),
                            json.dumps(splits.get(lid) or [], ensure_ascii=False),
                            prev_detail,
                            prev_detail_ts,
                            now,
                        ),
                    )
                    stats.loadouts_count += 1

                    need_detail = (
                        self.cfg.fetch_loadout_details
                        and slug
                        and item_cnt > 0
                        and (self.cfg.force_refresh or not prev_detail_ts or prev_upd != upd_at)
                    )
                    if need_detail:
                        details_to_fetch.append((lid, slug, upd_at))
            page += 1

        # Fetch detail slots ONLY for loadouts that actually have equipped items (itemCount > 0)
        for lid, slug, _upd in details_to_fetch[: max(0, int(self.cfg.max_loadout_details))]:
            detail_url = f"{METAFORGE_BASE_URL}/hunger/loadouts/{urllib.parse.quote(slug)}/__data.json"
            try:
                raw_det = self._fetch_text(detail_url, stats)
                nodes_det = extract_sveltekit_nodes(raw_det)
                p2 = nodes_det[2] if len(nodes_det) > 2 else {}
                lo_det = p2.get("loadout") if isinstance(p2.get("loadout"), dict) else {}
                data_obj = lo_det.get("data") if isinstance(lo_det.get("data"), dict) else {}
                if data_obj:
                    with self.store.db:
                        self.store.db.execute(
                            "UPDATE HA_MF_Loadout SET detail_data_json=?, detail_fetched_at=? WHERE loadout_id=?",
                            (json.dumps(data_obj, ensure_ascii=False), _utc_now_iso(), lid),
                        )
                    stats.loadout_details_count += 1
            except Exception as exc:
                stats.warnings.append(f"로드아웃 상세({slug}) 생략: {exc}")
