"""Item Drop Locations, Container Odds, & Gathering Spawn Coordinates Engine (`core/item_locations.py`).

Database Hygiene & EAC Safety (`AGENTS.md` Rules 2 & 3):
  - Strictly external master tables (`HA_ItemDropSource`, `HA_ItemSpawnPoint`) and summary view
    (`HA_V_ItemBestDropSource`). Never modifies or resets any of the 6 personal user tables.
  - Normalized relational storage: container coordinates `(source_kind='container', source_slug)`
    are stored once per physical container on the map and joined dynamically with per-item container
    drop probabilities (`drop_chance_pct`, `odds_label`, `rolls_label`), keeping the seed compact
    and queries under `< 1 ms`.
"""

from __future__ import annotations

from functools import lru_cache
import json
import math
from pathlib import Path
import sqlite3
from typing import Any

from core.game_data_loader import game_data_path, has_game_json, load_game_json

ITEM_LOCATIONS_SEED_SETTING = "item_locations.seed_tag.v1"

MAP_SLUG_TO_ID: dict[str, str] = {
    "sarlat-farm": "sarlat_farm",
    "sarlat_farm": "sarlat_farm",
    "jacques-bridge": "jacques_bridge",
    "jacques_bridge": "jacques_bridge",
    "sombre-forest": "sombre_forest",
    "sombre_forest": "sombre_forest",
}

MAP_ID_LABELS_KO: dict[str, str] = {
    "jacques_bridge": "자크 다리",
    "sarlat_farm": "사를라 농장",
    "sombre_forest": "어두운 숲",
    "all": "전 지역",
    "": "기타/거점",
}

SOURCE_KIND_LABELS_KO: dict[str, str] = {
    "gathering": "채집 노드",
    "loose": "필드 고정 스폰",
    "key_spawn": "던전 열쇠 스폰",
    "container": "컨테이너(상자·가구)",
    "creature": "생명체 드롭",
    "vendor": "상인 판매",
    "quest": "퀘스트 보상",
}

PROF_EN_TO_KO: dict[str, str] = {
    "scavenger": "수색꾼",
    "naturalist": "박물학자",
    "metallurgist": "야금술사",
    "outfitter": "장비 장인",
    "physician": "의사",
    "cook": "요리사",
    "conservator": "보존가",
    "gunsmith": "총기 장인",
    "artificer": "장인",
}

ITEM_LOCATIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS HA_ItemDropSource (
    source_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id         TEXT NOT NULL,
    source_kind     TEXT NOT NULL
                    CHECK(source_kind IN ('container', 'gathering', 'loose', 'key_spawn', 'creature', 'vendor', 'quest')),
    source_slug     TEXT NOT NULL,
    source_name_ko  TEXT NOT NULL,
    source_name_en  TEXT NOT NULL DEFAULT '',
    map_id          TEXT NOT NULL DEFAULT '',
    drop_chance_pct REAL CHECK(drop_chance_pct IS NULL OR (drop_chance_pct >= 0.0 AND drop_chance_pct <= 100.0)),
    odds_label      TEXT NOT NULL DEFAULT '',
    rolls_label     TEXT NOT NULL DEFAULT '',
    spot_count      INTEGER NOT NULL DEFAULT 0 CHECK(spot_count >= 0),
    req_profession  TEXT NOT NULL DEFAULT '',
    req_level       INTEGER NOT NULL DEFAULT 0 CHECK(req_level >= 0),
    note_ko         TEXT NOT NULL DEFAULT '',
    updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(item_id, source_kind, source_slug, map_id)
);

CREATE TABLE IF NOT EXISTS HA_ItemSpawnPoint (
    point_id         TEXT PRIMARY KEY,
    source_kind      TEXT NOT NULL
                     CHECK(source_kind IN ('container', 'gathering', 'loose', 'key_spawn')),
    source_slug      TEXT NOT NULL,
    source_name_ko   TEXT NOT NULL,
    item_id          TEXT NOT NULL DEFAULT '',
    map_id           TEXT NOT NULL,
    floor_id         TEXT NOT NULL DEFAULT 'surface',
    nx               REAL NOT NULL CHECK(nx >= 0.0 AND nx <= 1.0),
    ny               REAL NOT NULL CHECK(ny >= 0.0 AND ny <= 1.0),
    spawn_chance_pct REAL CHECK(spawn_chance_pct IS NULL OR (spawn_chance_pct >= 0.0 AND spawn_chance_pct <= 100.0)),
    per_open_pct     REAL CHECK(per_open_pct IS NULL OR (per_open_pct >= 0.0 AND per_open_pct <= 100.0)),
    note_ko          TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS IDX_HA_ItemDropSource_Item
    ON HA_ItemDropSource(item_id, drop_chance_pct DESC);
CREATE INDEX IF NOT EXISTS IDX_HA_ItemDropSource_SlugMap
    ON HA_ItemDropSource(source_kind, source_slug, map_id);
CREATE INDEX IF NOT EXISTS IDX_HA_ItemSpawnPoint_MapSlug
    ON HA_ItemSpawnPoint(map_id, source_kind, source_slug);
CREATE INDEX IF NOT EXISTS IDX_HA_ItemSpawnPoint_ItemMap
    ON HA_ItemSpawnPoint(item_id, map_id);

CREATE VIEW IF NOT EXISTS HA_V_ItemBestDropSource AS
SELECT
    ds.item_id,
    ds.source_kind,
    ds.source_slug,
    ds.source_name_ko,
    ds.map_id,
    ds.drop_chance_pct,
    ds.odds_label,
    ds.rolls_label,
    ds.spot_count,
    ds.req_profession,
    ds.req_level
FROM HA_ItemDropSource ds
WHERE ds.source_id = (
    SELECT d2.source_id
    FROM HA_ItemDropSource d2
    WHERE d2.item_id = ds.item_id
    ORDER BY
        CASE d2.source_kind
            WHEN 'gathering' THEN 0
            WHEN 'key_spawn' THEN 1
            WHEN 'loose' THEN 1
            WHEN 'container' THEN 2
            WHEN 'creature' THEN 3
            WHEN 'vendor' THEN 4
            ELSE 5
        END ASC,
        COALESCE(d2.drop_chance_pct, 0.0) DESC,
        d2.spot_count DESC,
        d2.source_id ASC
    LIMIT 1
);
"""


@lru_cache(maxsize=2)
def _load_cached_seed_tuples(game_id: str = "hunger") -> tuple[str, tuple[tuple[Any, ...], ...], tuple[tuple[Any, ...], ...]]:
    """Parse bundled `item_locations.json` once per process into ready-to-bind SQLite parameter tuples."""
    if not has_game_json(game_id, "item_locations.json"):
        return "", (), ()
    try:
        data = load_game_json(game_id, "item_locations.json")
    except Exception:
        return "", (), ()
    raw_sources = data.get("sources") or []
    raw_points = data.get("points") or []
    tag = f"{data.get('verified_date', '')}:{len(raw_sources)}:{len(raw_points)}"
    src_tuples = tuple(
        (
            str(s["item_id"]),
            str(s["source_kind"]),
            str(s["source_slug"]),
            str(s["source_name_ko"]),
            str(s.get("source_name_en") or ""),
            str(s.get("map_id") or ""),
            (float(s["drop_chance_pct"]) if s.get("drop_chance_pct") is not None else None),
            str(s.get("odds_label") or ""),
            str(s.get("rolls_label") or ""),
            int(s.get("spot_count") or 0),
            str(s.get("req_profession") or ""),
            int(s.get("req_level") or 0),
            str(s.get("note_ko") or ""),
        )
        for s in raw_sources
        if s.get("item_id") and s.get("source_kind") and s.get("source_slug")
    )
    pt_tuples = tuple(
        (
            str(p["point_id"]),
            str(p["source_kind"]),
            str(p["source_slug"]),
            str(p["source_name_ko"]),
            str(p.get("item_id") or ""),
            str(p["map_id"]),
            str(p.get("floor_id") or "surface"),
            round(min(1.0, max(0.0, float(p["nx"]))), 5),
            round(min(1.0, max(0.0, float(p["ny"]))), 5),
            (float(p["spawn_chance_pct"]) if p.get("spawn_chance_pct") is not None else None),
            (float(p["per_open_pct"]) if p.get("per_open_pct") is not None else None),
            str(p.get("note_ko") or ""),
        )
        for p in raw_points
        if p.get("point_id") and p.get("map_id") and p.get("source_slug")
    )
    return tag, src_tuples, pt_tuples


def invalidate_item_locations_seed_cache() -> None:
    _load_cached_seed_tuples.cache_clear()


def ensure_item_locations_schema(
    db: sqlite3.Connection,
    *,
    seed: bool = True,
    game_id: str = "hunger",
) -> None:
    """Create `HA_ItemDropSource` / `HA_ItemSpawnPoint` tables & idempotently apply bundled seed."""
    has_tbl = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='HA_ItemDropSource'"
    ).fetchone()
    if has_tbl is None:
        db.executescript(ITEM_LOCATIONS_SCHEMA)
    else:
        ds_sql = str(has_tbl[0] or "")
        sp_row = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='HA_ItemSpawnPoint'"
        ).fetchone()
        sp_sql = str(sp_row[0] or "") if sp_row else ""
        if "'key_spawn'" not in ds_sql or "'key_spawn'" not in sp_sql or "floor_id" not in sp_sql:
            # External master tables only (zero personal tables touched): refresh DDL for key_spawn + floor_id
            db.executescript(
                "DROP VIEW IF EXISTS HA_V_ItemBestDropSource;"
                "DROP TABLE IF EXISTS HA_ItemDropSource;"
                "DROP TABLE IF EXISTS HA_ItemSpawnPoint;"
                + ITEM_LOCATIONS_SCHEMA
            )

    if not seed:
        return

    tag, src_tuples, pt_tuples = _load_cached_seed_tuples(game_id)
    if not tag or (not src_tuples and not pt_tuples):
        return

    has_settings = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'"
    ).fetchone()
    if has_settings is not None:
        cur_row = db.execute(
            "SELECT v FROM settings WHERE k=?", (ITEM_LOCATIONS_SEED_SETTING,)
        ).fetchone()
        if cur_row is not None and str(cur_row[0] or "") == tag:
            return

    with db:
        if src_tuples:
            db.executemany(
                """INSERT INTO HA_ItemDropSource(
                       item_id, source_kind, source_slug, source_name_ko, source_name_en,
                       map_id, drop_chance_pct, odds_label, rolls_label, spot_count,
                       req_profession, req_level, note_ko
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(item_id, source_kind, source_slug, map_id) DO UPDATE SET
                       source_name_ko=excluded.source_name_ko,
                       source_name_en=CASE WHEN excluded.source_name_en!='' THEN excluded.source_name_en ELSE HA_ItemDropSource.source_name_en END,
                       drop_chance_pct=COALESCE(excluded.drop_chance_pct, HA_ItemDropSource.drop_chance_pct),
                       odds_label=CASE WHEN excluded.odds_label!='' THEN excluded.odds_label ELSE HA_ItemDropSource.odds_label END,
                       rolls_label=CASE WHEN excluded.rolls_label!='' THEN excluded.rolls_label ELSE HA_ItemDropSource.rolls_label END,
                       spot_count=MAX(excluded.spot_count, HA_ItemDropSource.spot_count),
                       req_profession=CASE WHEN excluded.req_profession!='' THEN excluded.req_profession ELSE HA_ItemDropSource.req_profession END,
                       req_level=MAX(excluded.req_level, HA_ItemDropSource.req_level),
                       note_ko=CASE WHEN excluded.note_ko!='' THEN excluded.note_ko ELSE HA_ItemDropSource.note_ko END,
                       updated_at=CURRENT_TIMESTAMP""",
                src_tuples,
            )
        if pt_tuples:
            db.executemany(
                """INSERT INTO HA_ItemSpawnPoint(
                       point_id, source_kind, source_slug, source_name_ko, item_id,
                       map_id, floor_id, nx, ny, spawn_chance_pct, per_open_pct, note_ko
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(point_id) DO UPDATE SET
                       source_name_ko=excluded.source_name_ko,
                       floor_id=excluded.floor_id,
                       nx=excluded.nx,
                       ny=excluded.ny,
                       spawn_chance_pct=COALESCE(excluded.spawn_chance_pct, HA_ItemSpawnPoint.spawn_chance_pct),
                       per_open_pct=COALESCE(excluded.per_open_pct, HA_ItemSpawnPoint.per_open_pct),
                       note_ko=CASE WHEN excluded.note_ko!='' THEN excluded.note_ko ELSE HA_ItemSpawnPoint.note_ko END""",
                pt_tuples,
            )
        if has_settings is not None:
            db.execute(
                "INSERT INTO settings(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                (ITEM_LOCATIONS_SEED_SETTING, tag),
            )


def upsert_item_location_dataset(
    db: sqlite3.Connection,
    sources: list[dict[str, Any]],
    points: list[dict[str, Any]],
) -> tuple[int, int]:
    """Upsert external item drop source & spawn point records without touching personal tables."""
    ensure_item_locations_schema(db, seed=False)
    src_tuples = [
        (
            str(s["item_id"]),
            str(s["source_kind"]),
            str(s["source_slug"]),
            str(s["source_name_ko"]),
            str(s.get("source_name_en") or ""),
            str(s.get("map_id") or ""),
            (float(s["drop_chance_pct"]) if s.get("drop_chance_pct") is not None else None),
            str(s.get("odds_label") or ""),
            str(s.get("rolls_label") or ""),
            int(s.get("spot_count") or 0),
            str(s.get("req_profession") or ""),
            int(s.get("req_level") or 0),
            str(s.get("note_ko") or ""),
        )
        for s in sources
        if s.get("item_id") and s.get("source_kind") and s.get("source_slug")
    ]
    pt_tuples = [
        (
            str(p["point_id"]),
            str(p["source_kind"]),
            str(p["source_slug"]),
            str(p["source_name_ko"]),
            str(p.get("item_id") or ""),
            str(p["map_id"]),
            str(p.get("floor_id") or "surface"),
            round(min(1.0, max(0.0, float(p["nx"]))), 5),
            round(min(1.0, max(0.0, float(p["ny"]))), 5),
            (float(p["spawn_chance_pct"]) if p.get("spawn_chance_pct") is not None else None),
            (float(p["per_open_pct"]) if p.get("per_open_pct") is not None else None),
            str(p.get("note_ko") or ""),
        )
        for p in points
        if p.get("point_id") and p.get("map_id") and p.get("source_slug")
    ]
    with db:
        if src_tuples:
            db.executemany(
                """INSERT INTO HA_ItemDropSource(
                       item_id, source_kind, source_slug, source_name_ko, source_name_en,
                       map_id, drop_chance_pct, odds_label, rolls_label, spot_count,
                       req_profession, req_level, note_ko
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(item_id, source_kind, source_slug, map_id) DO UPDATE SET
                       source_name_ko=excluded.source_name_ko,
                       source_name_en=CASE WHEN excluded.source_name_en!='' THEN excluded.source_name_en ELSE HA_ItemDropSource.source_name_en END,
                       drop_chance_pct=COALESCE(excluded.drop_chance_pct, HA_ItemDropSource.drop_chance_pct),
                       odds_label=CASE WHEN excluded.odds_label!='' THEN excluded.odds_label ELSE HA_ItemDropSource.odds_label END,
                       rolls_label=CASE WHEN excluded.rolls_label!='' THEN excluded.rolls_label ELSE HA_ItemDropSource.rolls_label END,
                       spot_count=MAX(excluded.spot_count, HA_ItemDropSource.spot_count),
                       req_profession=CASE WHEN excluded.req_profession!='' THEN excluded.req_profession ELSE HA_ItemDropSource.req_profession END,
                       req_level=MAX(excluded.req_level, HA_ItemDropSource.req_level),
                       note_ko=CASE WHEN excluded.note_ko!='' THEN excluded.note_ko ELSE HA_ItemDropSource.note_ko END,
                       updated_at=CURRENT_TIMESTAMP""",
                src_tuples,
            )
        if pt_tuples:
            db.executemany(
                """INSERT INTO HA_ItemSpawnPoint(
                       point_id, source_kind, source_slug, source_name_ko, item_id,
                       map_id, floor_id, nx, ny, spawn_chance_pct, per_open_pct, note_ko
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(point_id) DO UPDATE SET
                       source_name_ko=excluded.source_name_ko,
                       floor_id=excluded.floor_id,
                       nx=excluded.nx,
                       ny=excluded.ny,
                       spawn_chance_pct=COALESCE(excluded.spawn_chance_pct, HA_ItemSpawnPoint.spawn_chance_pct),
                       per_open_pct=COALESCE(excluded.per_open_pct, HA_ItemSpawnPoint.per_open_pct),
                       note_ko=CASE WHEN excluded.note_ko!='' THEN excluded.note_ko ELSE HA_ItemSpawnPoint.note_ko END""",
                pt_tuples,
            )
    return len(src_tuples), len(pt_tuples)


def get_item_drop_locations(
    store: Any,
    item_id: str,
    *,
    map_id: str = "",
) -> dict[str, Any]:
    """Return aggregated, probability-ranked acquisition sources & map counts for `item_id`."""
    ensure_item_locations_schema(store.db, seed=True)
    clean_mid = (map_id or "").strip().lower()
    rows = store.db.execute(
        """SELECT source_kind, source_slug, source_name_ko, source_name_en, map_id,
                  drop_chance_pct, odds_label, rolls_label, spot_count,
                  req_profession, req_level, note_ko
           FROM HA_ItemDropSource
           WHERE item_id=?
           ORDER BY
               CASE source_kind
                   WHEN 'gathering' THEN 0
                   WHEN 'loose' THEN 1
                   WHEN 'container' THEN 2
                   WHEN 'creature' THEN 3
                   WHEN 'vendor' THEN 4
                   ELSE 5
               END ASC,
               COALESCE(drop_chance_pct, 0.0) DESC,
               spot_count DESC,
               source_name_ko ASC""",
        (item_id,),
    ).fetchall()

    # Group multi-map rows for the same `(source_kind, source_slug)` so the drawer is crisp & readable
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    map_totals: dict[str, int] = {"jacques_bridge": 0, "sarlat_farm": 0, "sombre_forest": 0}

    for r in rows:
        sk = str(r["source_kind"])
        slug = str(r["source_slug"])
        rmid = str(r["map_id"] or "")
        spots = int(r["spot_count"] or 0)
        if clean_mid and rmid and rmid != clean_mid:
            pass
        if rmid in map_totals and spots > 0:
            map_totals[rmid] += spots

        key = (sk, slug)
        prof_raw = str(r["req_profession"] or "").strip().lower()
        prof_ko = PROF_EN_TO_KO.get(prof_raw, str(r["req_profession"] or ""))
        pct = float(r["drop_chance_pct"]) if r["drop_chance_pct"] is not None else None
        entry = grouped.get(key)
        if entry is None:
            entry = {
                "source_kind": sk,
                "source_kind_ko": SOURCE_KIND_LABELS_KO.get(sk, sk),
                "source_slug": slug,
                "source_name_ko": str(r["source_name_ko"]),
                "source_name_en": str(r["source_name_en"] or ""),
                "drop_chance_pct": round(pct, 2) if pct is not None else None,
                "odds_label": str(r["odds_label"] or ""),
                "rolls_label": str(r["rolls_label"] or ""),
                "req_profession": prof_raw,
                "req_profession_ko": prof_ko,
                "req_level": int(r["req_level"] or 0),
                "note_ko": str(r["note_ko"] or ""),
                "total_spots": 0,
                "maps": {},
            }
            grouped[key] = entry
        else:
            if pct is not None and (entry["drop_chance_pct"] is None or pct > entry["drop_chance_pct"]):
                entry["drop_chance_pct"] = round(pct, 2)
                if r["odds_label"]:
                    entry["odds_label"] = str(r["odds_label"])
            if not entry["rolls_label"] and r["rolls_label"]:
                entry["rolls_label"] = str(r["rolls_label"])
            if not entry["note_ko"] and r["note_ko"]:
                entry["note_ko"] = str(r["note_ko"])

        if rmid in map_totals and spots > 0:
            entry["maps"][rmid] = entry["maps"].get(rmid, 0) + spots
            entry["total_spots"] += spots
        elif spots > 0 and not rmid:
            entry["total_spots"] = max(entry["total_spots"], spots)

    sources_list = list(grouped.values())
    sources_list.sort(
        key=lambda e: (
            {"gathering": 0, "key_spawn": 1, "loose": 1, "container": 2, "creature": 3, "vendor": 4, "quest": 5}.get(e["source_kind"], 9),
            -(e["drop_chance_pct"] if e["drop_chance_pct"] is not None else -1.0),
            -e["total_spots"],
        )
    )

    if clean_mid:
        sources_list = [
            e for e in sources_list
            if not e["maps"] or clean_mid in e["maps"]
        ]

    best_map_id = ""
    best_map_spots = 0
    for mid_k, cnt in map_totals.items():
        if cnt > best_map_spots:
            best_map_spots = cnt
            best_map_id = mid_k

    summary_parts: list[str] = []
    for e in sources_list[:3]:
        if e["drop_chance_pct"] is not None:
            summary_parts.append(f"{e['source_name_ko']} {e['drop_chance_pct']:.1f}%")
        elif e["req_profession_ko"]:
            summary_parts.append(f"{e['source_name_ko']} ({e['req_profession_ko']} Lv.{e['req_level']})")
        else:
            summary_parts.append(e["source_name_ko"])

    return {
        "item_id": item_id,
        "has_locations": bool(sources_list),
        "total_sources": len(sources_list),
        "total_map_spots": sum(map_totals.values()),
        "map_spot_counts": [
            {"map_id": mid_k, "map_name_ko": MAP_ID_LABELS_KO[mid_k], "spot_count": map_totals[mid_k]}
            for mid_k in ("jacques_bridge", "sarlat_farm", "sombre_forest")
        ],
        "best_map_id": best_map_id,
        "best_map_name_ko": MAP_ID_LABELS_KO.get(best_map_id, ""),
        "summary_ko": " · ".join(summary_parts),
        "sources": sources_list,
    }


def _nearest_landmark_label(map_id: str, nx: float, ny: float) -> str:
    try:
        from quest_map_guide import MAP_LANDMARKS

        best_lbl = ""
        best_d = 999.0
        for lm in MAP_LANDMARKS.get(map_id, ()):
            d = math.hypot(nx - float(lm["nx"]), ny - float(lm["ny"]))
            if d < best_d:
                best_d = d
                best_lbl = str(lm["label"])
        return best_lbl if best_d <= 0.24 else ""
    except Exception:
        return ""


def get_map_item_spawns(
    store: Any,
    map_id: str,
    item_id: str,
    *,
    max_points: int = 280,
) -> dict[str, Any]:
    """Return plottable `(nx, ny)` spawn markers & dense farming hotspots for `(map_id, item_id)`."""
    ensure_item_locations_schema(store.db, seed=True)
    mid = MAP_SLUG_TO_ID.get((map_id or "").strip().lower(), (map_id or "").strip().lower())
    iid = (item_id or "").strip()
    if not mid or not iid:
        return {"map_id": mid, "item_id": iid, "total_points": 0, "points": [], "hotspots": []}

    item_row = store.db.execute("SELECT id, ko, en FROM items WHERE id=?", (iid,)).fetchone()
    item_ko = str(item_row["ko"]) if item_row else iid
    item_en = str(item_row["en"]) if item_row else ""

    # 1. Direct item points (gathering nodes + loose world spawns + dungeon key spawns)
    direct_rows = store.db.execute(
        """SELECT sp.point_id, sp.source_kind, sp.source_slug, sp.source_name_ko,
                  sp.floor_id, sp.nx, sp.ny, sp.spawn_chance_pct, sp.per_open_pct, sp.note_ko,
                  ds.drop_chance_pct, ds.odds_label, ds.rolls_label, ds.req_profession, ds.req_level
           FROM HA_ItemSpawnPoint sp
           LEFT JOIN HA_ItemDropSource ds
                  ON ds.item_id = sp.item_id
                 AND ds.source_kind = sp.source_kind
                 AND ds.source_slug = sp.source_slug
                 AND ds.map_id IN (sp.map_id, '')
           WHERE sp.map_id=? AND sp.item_id=?""",
        (mid, iid),
    ).fetchall()

    # 2. Container points joined via HA_ItemDropSource (ordered by highest drop probability first!)
    cont_rows = store.db.execute(
        """SELECT sp.point_id, sp.source_kind, sp.source_slug, sp.source_name_ko,
                  sp.floor_id, sp.nx, sp.ny, sp.spawn_chance_pct, sp.per_open_pct, sp.note_ko,
                  ds.drop_chance_pct, ds.odds_label, ds.rolls_label, ds.req_profession, ds.req_level
           FROM HA_ItemDropSource ds
           JOIN HA_ItemSpawnPoint sp
             ON sp.source_kind = 'container'
            AND sp.source_slug = ds.source_slug
            AND sp.map_id = ?
            AND sp.item_id = ''
           WHERE ds.item_id = ?
             AND ds.source_kind = 'container'
             AND ds.map_id IN (?, '')
           ORDER BY COALESCE(ds.drop_chance_pct, 0.0) DESC, COALESCE(sp.spawn_chance_pct, 100.0) DESC""",
        (mid, iid, mid),
    ).fetchall()

    seen_pids: set[str] = set()
    all_pts: list[dict[str, Any]] = []
    for r in (*direct_rows, *cont_rows):
        pid_s = str(r["point_id"])
        if pid_s in seen_pids:
            continue
        seen_pids.add(pid_s)
        pct = (
            float(r["drop_chance_pct"])
            if r["drop_chance_pct"] is not None
            else (float(r["per_open_pct"]) if r["per_open_pct"] is not None else None)
        )
        sc = float(r["spawn_chance_pct"]) if r["spawn_chance_pct"] is not None else None
        prof_raw = str(r["req_profession"] or "").strip().lower()
        all_pts.append(
            {
                "point_id": pid_s,
                "source_kind": str(r["source_kind"]),
                "source_kind_ko": SOURCE_KIND_LABELS_KO.get(str(r["source_kind"]), str(r["source_kind"])),
                "source_slug": str(r["source_slug"]),
                "source_name_ko": str(r["source_name_ko"]),
                "floor_id": str(r["floor_id"] or "surface"),
                "nx": round(float(r["nx"]), 4),
                "ny": round(float(r["ny"]), 4),
                "drop_chance_pct": round(pct, 2) if pct is not None else None,
                "odds_label": str(r["odds_label"] or ""),
                "rolls_label": str(r["rolls_label"] or ""),
                "spawn_chance_pct": round(sc, 1) if sc is not None else None,
                "req_profession_ko": PROF_EN_TO_KO.get(prof_raw, prof_raw),
                "req_level": int(r["req_level"] or 0),
                "note_ko": str(r["note_ko"] or ""),
            }
        )

    all_pts.sort(
        key=lambda p: (
            0 if p["source_kind"] in ("gathering", "loose", "key_spawn") else 1,
            -(p["drop_chance_pct"] if p["drop_chance_pct"] is not None else 50.0),
            -(p["spawn_chance_pct"] if p["spawn_chance_pct"] is not None else 100.0),
        )
    )
    total_pts = len(all_pts)

    # Greedy radius-0.068 hotspot clustering so user sees top 4 high-density farming zones
    remaining = list(all_pts)
    hotspots: list[dict[str, Any]] = []
    radius = 0.068
    while remaining and len(hotspots) < 4:
        best_seed = None
        best_members: list[dict[str, Any]] = []
        best_weight = -1.0
        # Sample up to 80 highest-priority points as cluster centers for <0.5ms speed
        for cand in remaining[:80]:
            cx, cy = cand["nx"], cand["ny"]
            members = [p for p in remaining if math.hypot(p["nx"] - cx, p["ny"] - cy) <= radius]
            weight = sum(
                (p["drop_chance_pct"] if p["drop_chance_pct"] is not None else 35.0)
                * ((p["spawn_chance_pct"] or 100.0) / 100.0)
                for p in members
            )
            if len(members) >= 2 and weight > best_weight:
                best_weight = weight
                best_seed = cand
                best_members = members
        if best_seed is None or len(best_members) < 2:
            break
        mx = round(sum(m["nx"] for m in best_members) / len(best_members), 4)
        my = round(sum(m["ny"] for m in best_members) / len(best_members), 4)
        src_counts: dict[str, int] = {}
        max_pct: float | None = None
        for m in best_members:
            src_counts[m["source_name_ko"]] = src_counts.get(m["source_name_ko"], 0) + 1
            if m["drop_chance_pct"] is not None:
                max_pct = m["drop_chance_pct"] if max_pct is None else max(max_pct, m["drop_chance_pct"])
        top_srcs = ", ".join(
            f"{nm}×{cnt}" for nm, cnt in sorted(src_counts.items(), key=lambda kv: -kv[1])[:2]
        )
        lm = _nearest_landmark_label(mid, mx, my)
        hotspots.append(
            {
                "rank": len(hotspots) + 1,
                "nx": mx,
                "ny": my,
                "count": len(best_members),
                "landmark": lm,
                "sources_summary": top_srcs,
                "max_drop_chance_pct": max_pct,
                "label_ko": f"{item_ko} 핫스팟 #{len(hotspots) + 1}" + (f" ({lm})" if lm else ""),
            }
        )
        member_ids = {m["point_id"] for m in best_members}
        remaining = [p for p in remaining if p["point_id"] not in member_ids]

    return {
        "map_id": mid,
        "map_name_ko": MAP_ID_LABELS_KO.get(mid, mid),
        "item_id": iid,
        "item_name_ko": item_ko,
        "item_name_en": item_en,
        "total_points": total_pts,
        "truncated": total_pts > max_points,
        "points": all_pts[: max(1, int(max_points))],
        "hotspots": hotspots,
    }


def search_items_with_locations(
    store: Any,
    query: str = "",
    *,
    map_id: str = "",
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Search catalog items that have known drop/gathering locations (for the Map tab filter)."""
    ensure_item_locations_schema(store.db, seed=True)
    q_clean = (query or "").strip().lower()
    mid = MAP_SLUG_TO_ID.get((map_id or "").strip().lower(), (map_id or "").strip().lower())
    safe_lim = max(1, min(100, int(limit)))

    params: list[Any] = []
    where_parts = ["i.active = 1"]
    if mid in ("jacques_bridge", "sarlat_farm", "sombre_forest"):
        where_parts.append("ds.map_id IN (?, '')")
        params.append(mid)
    if q_clean:
        like_q = f"%{q_clean}%"
        where_parts.append(
            "(LOWER(i.ko) LIKE ? OR LOWER(i.en) LIKE ? OR LOWER(i.id) LIKE ? OR EXISTS ("
            "SELECT 1 FROM aliases a WHERE a.id=i.id AND LOWER(a.name) LIKE ?))"
        )
        params.extend([like_q, like_q, like_q, like_q])

    sql = f"""
        SELECT
            i.id AS item_id,
            i.ko AS name_ko,
            i.en AS name_en,
            i.category AS category,
            i.rarity AS rarity,
            MAX(ds.drop_chance_pct) AS max_pct,
            SUM(CASE WHEN ds.spot_count > 0 THEN ds.spot_count ELSE 0 END) AS total_spots,
            COUNT(DISTINCT ds.source_slug) AS source_count
        FROM HA_ItemDropSource ds
        JOIN items i ON i.id = ds.item_id
        WHERE {' AND '.join(where_parts)}
        GROUP BY i.id
        ORDER BY
            CASE WHEN MAX(CASE WHEN ds.source_kind IN ('gathering', 'loose') THEN 1 ELSE 0 END) = 1 THEN 0 ELSE 1 END,
            COALESCE(MAX(ds.drop_chance_pct), 0.0) DESC,
            total_spots DESC,
            i.ko ASC
        LIMIT ?
    """
    params.append(safe_lim)
    rows = store.db.execute(sql, params).fetchall()
    return [
        {
            "item_id": str(r["item_id"]),
            "name_ko": str(r["name_ko"]),
            "name_en": str(r["name_en"]),
            "category": str(r["category"] or ""),
            "rarity": str(r["rarity"] or ""),
            "max_drop_chance_pct": round(float(r["max_pct"]), 2) if r["max_pct"] is not None else None,
            "total_spots": int(r["total_spots"] or 0),
            "source_count": int(r["source_count"] or 0),
        }
        for r in rows
    ]
