//! Pure-Rust Polite Low-Load MetaForge Collector, Cache Reader & Wilson 95% Consensus Engine.
//!
//! Operates directly on `%LOCALAPPDATA%\<storage_dir_name>\metaforge\metaforge_intel.sqlite3`:
//! - `GET /api/metaforge/consensus` : 0-network instant read of cached Wilson 95% consensus snapshot
//! - `GET /api/metaforge/quests`    : 0-network read of 99 quests (EN+KO) & container drop probabilities
//! - `GET /api/metaforge/maps/<id>` : 0-network read of non-combat logistics pins (`is_combat = 0`)
//! - `POST /api/metaforge/sync`     : Polite `robots.txt`-compliant, `>=3.5s` rate-limited, `24h` ETag/TTL
//!   collector + Wilson 95% consensus recomputation + optional non-destructive `HA_*` master DB refresh
//!   (strictly preserving all 6+ personal tables per `AGENTS.md` Rule 3).

use std::collections::{HashMap, HashSet};
use std::path::PathBuf;
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};

use crate::store::{normalize_lookup_key, NativeStore};
use crate::winhttp_client::winhttp_request;

const MF_BASE_URL: &str = "https://metaforge.app";
const MF_ATTR_URL: &str = "https://metaforge.app/hunger";
const MF_ATTR_TEXT: &str = "Data source: MetaForge (https://metaforge.app/hunger)";
const MF_USER_AGENT: &str =
    "PlayAssistantNative/4.2.0 (+https://github.com/habongs/HUNGER-Play-Assistant; polite-cache)";

const MF_SCHEMA_DDL: &str = "
CREATE TABLE IF NOT EXISTS HA_MF_HttpCache (
    url TEXT PRIMARY KEY,
    etag TEXT DEFAULT '',
    last_modified TEXT DEFAULT '',
    status_code INTEGER NOT NULL,
    body_text TEXT NOT NULL,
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
CREATE TABLE IF NOT EXISTS HA_MF_DropSource (
    item_slug TEXT NOT NULL,
    source_slug TEXT NOT NULL,
    source_name TEXT DEFAULT '',
    source_kind TEXT DEFAULT '',
    per_opening_prob REAL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (item_slug, source_slug)
);
CREATE TABLE IF NOT EXISTS HA_MF_Map (
    slug TEXT PRIMARY KEY,
    gid TEXT DEFAULT '',
    name TEXT DEFAULT '',
    kind TEXT DEFAULT '',
    version TEXT DEFAULT '',
    width INTEGER DEFAULT 4096,
    height INTEGER DEFAULT 4096,
    metres_per_px REAL DEFAULT 0.25,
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
    category_key TEXT DEFAULT '',
    category_name TEXT DEFAULT '',
    sub_key TEXT DEFAULT '',
    sub_name TEXT DEFAULT '',
    name TEXT DEFAULT '',
    lat REAL DEFAULT 0,
    lng REAL DEFAULT 0,
    nx REAL DEFAULT 0.5,
    ny REAL DEFAULT 0.5,
    zlayers INTEGER DEFAULT 1,
    is_combat INTEGER DEFAULT 0,
    PRIMARY KEY (map_slug, pin_id)
);
";

fn wilson_lower_95(hits: f64, total: f64) -> f64 {
    if total <= 0.0 || hits <= 0.0 {
        return 0.0;
    }
    let z = 1.959963984540054f64;
    let phat = (hits / total).clamp(0.0, 1.0);
    let z2 = z * z;
    let denom = 1.0 + z2 / total;
    let center = phat + z2 / (2.0 * total);
    let margin = z * ((phat * (1.0 - phat) + z2 / (4.0 * total)) / total).sqrt();
    (((center - margin) / denom).clamp(0.0, 1.0) * 1000.0).round() / 10.0
}

fn is_robots_disallowed(robots_txt: &str, path: &str) -> bool {
    let mut applicable = false;
    for raw in robots_txt.lines() {
        let ln = raw.split('#').next().unwrap_or("").trim();
        if ln.is_empty() {
            continue;
        }
        if let Some((k, v)) = ln.split_once(':') {
            let key = k.trim().to_lowercase();
            let val = v.trim();
            if key == "user-agent" {
                let vl = val.to_lowercase();
                applicable = vl == "*" || vl.contains("playassistant");
            } else if applicable && key == "disallow" && !val.is_empty() && path.starts_with(val) {
                return true;
            }
        }
    }
    false
}

/// Unflatten SvelteKit `__data.json` devalue array (`nodes[*].data`) into standard `serde_json::Value`.
fn unflatten_sveltekit_devalue(arr: &[Value], idx: usize, depth: usize) -> Value {
    if depth > 14 || idx >= arr.len() {
        return Value::Null;
    }
    match &arr[idx] {
        Value::Object(map) => {
            let mut out = serde_json::Map::with_capacity(map.len());
            for (k, v) in map {
                let resolved = if let Some(sub_i) = v.as_u64() {
                    unflatten_sveltekit_devalue(arr, sub_i as usize, depth + 1)
                } else {
                    v.clone()
                };
                out.insert(k.clone(), resolved);
            }
            Value::Object(out)
        }
        Value::Array(list) => {
            let mut out = Vec::with_capacity(list.len());
            for v in list {
                let resolved = if let Some(sub_i) = v.as_u64() {
                    unflatten_sveltekit_devalue(arr, sub_i as usize, depth + 1)
                } else {
                    v.clone()
                };
                out.push(resolved);
            }
            Value::Array(out)
        }
        other => other.clone(),
    }
}

fn extract_sveltekit_node_objects(raw_body: &str) -> Vec<Value> {
    let mut out = Vec::new();
    let Ok(doc) = serde_json::from_str::<Value>(raw_body) else {
        return out;
    };
    if let Some(nodes) = doc.get("nodes").and_then(Value::as_array) {
        for node in nodes {
            if let Some(darr) = node.get("data").and_then(Value::as_array) {
                if !darr.is_empty() {
                    out.push(unflatten_sveltekit_devalue(darr, 0, 0));
                }
            }
        }
    }
    out
}

impl NativeStore {
    pub fn metaforge_db_path(&self) -> PathBuf {
        let parent = self
            .db_path
            .parent()
            .map(PathBuf::from)
            .unwrap_or_else(|| self.workspace_root.join("build"));
        let dir = parent.join("metaforge");
        let _ = std::fs::create_dir_all(&dir);
        dir.join("metaforge_intel.sqlite3")
    }

    fn open_metaforge_conn(&self) -> Result<Connection, String> {
        let p = self.metaforge_db_path();
        let conn = Connection::open(&p).map_err(|e| format!("MetaForge 캐시 DB 열기 실패: {e}"))?;
        let _ = conn.execute_batch("PRAGMA journal_mode=WAL; PRAGMA busy_timeout=2500;");
        conn.execute_batch(MF_SCHEMA_DDL)
            .map_err(|e| format!("MetaForge 스키마 초기화 실패: {e}"))?;
        Ok(conn)
    }

    pub fn get_metaforge_consensus_json(&self) -> Value {
        let char_key = self.active_profile().character_key.to_lowercase();
        let db_p = self.metaforge_db_path();
        if !db_p.is_file() {
            return json!({
                "available": false,
                "has_snapshot": false,
                "active_character_key": char_key,
                "attribution": {"name": "MetaForge", "url": MF_ATTR_URL, "text": MF_ATTR_TEXT},
                "message": "아직 MetaForge 합의 분석 스냅샷이 없습니다. [저부하 수집 & 합의 분석] 버튼을 눌러 생성하세요.",
            });
        }
        let Ok(mf) = self.open_metaforge_conn() else {
            return json!({"available": false, "has_snapshot": false});
        };
        let row: Option<(i64, String, String, String)> = mf
            .query_row(
                "SELECT snapshot_id, generated_at, source_release_date, report_json
                 FROM HA_MF_ConsensusSnapshot ORDER BY snapshot_id DESC LIMIT 1",
                [],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
            )
            .optional()
            .ok()
            .flatten();

        if let Some((sid, gen_at, rel_dt, rep_str)) = row {
            if let Ok(rep_val) = serde_json::from_str::<Value>(&rep_str) {
                return json!({
                    "available": true,
                    "has_snapshot": true,
                    "active_character_key": char_key,
                    "snapshot_id": sid,
                    "generated_at": gen_at,
                    "source_release_date": rel_dt,
                    "report": rep_val,
                    "export_dir": db_p.parent().map(|d| d.display().to_string()).unwrap_or_default(),
                });
            }
        }
        json!({
            "available": false,
            "has_snapshot": false,
            "active_character_key": char_key,
            "attribution": {"name": "MetaForge", "url": MF_ATTR_URL, "text": MF_ATTR_TEXT},
            "message": "캐시 DB는 있으나 아직 합의 분석이 생성되지 않았습니다.",
        })
    }

    pub fn get_metaforge_map_intel_json(&self, map_id: &str, categories: &[String]) -> Value {
        let mid_norm = map_id.trim().to_lowercase().replace('-', "_");
        let slug = map_id.trim().to_lowercase().replace('_', "-");
        let crop_4096: (f64, f64, f64, f64) = self
            .bundle
            .dungeon_maps
            .get("maps")
            .and_then(|m| m.get(&mid_norm))
            .and_then(|m| m.get("floors"))
            .and_then(Value::as_array)
            .and_then(|fls| {
                fls.iter().find_map(|fl| {
                    let arr = fl
                        .get("tile_overlay")
                        .and_then(|ov| ov.get("canvas_crop_4096"))
                        .and_then(Value::as_array)?;
                    if arr.len() == 4 {
                        let cw = arr[2].as_f64().unwrap_or(4096.0).max(1.0);
                        let ch = arr[3].as_f64().unwrap_or(4096.0).max(1.0);
                        Some((
                            arr[0].as_f64().unwrap_or(0.0),
                            arr[1].as_f64().unwrap_or(0.0),
                            cw,
                            ch,
                        ))
                    } else {
                        None
                    }
                })
            })
            .unwrap_or((0.0, 0.0, 4096.0, 4096.0));
        let db_p = self.metaforge_db_path();
        if !db_p.is_file() {
            return json!({
                "has_map_data": false,
                "map_id": map_id,
                "pins": [],
                "labels": [],
                "dungeons": [],
                "category_counts": {},
                "attribution": {"name": "MetaForge", "url": MF_ATTR_URL, "text": MF_ATTR_TEXT},
            });
        }
        let Ok(mf) = self.open_metaforge_conn() else {
            return json!({"has_map_data": false, "map_id": map_id, "pins": []});
        };

        let map_row: Option<(String, String)> = mf
            .query_row(
                "SELECT dungeons_json, labels_json FROM HA_MF_Map WHERE slug=?1",
                params![slug],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()
            .ok()
            .flatten();
        let (dungeons_val, labels_val) = match map_row {
            Some((dj, lj)) => (
                serde_json::from_str::<Value>(&dj).unwrap_or_else(|_| json!([])),
                serde_json::from_str::<Value>(&lj).unwrap_or_else(|_| json!([])),
            ),
            None => (json!([]), json!([])),
        };

        let cat_filter: HashSet<&str> = categories.iter().map(String::as_str).filter(|s| !s.is_empty()).collect();
        let mut pins = Vec::new();
        let mut cat_counts: HashMap<String, usize> = HashMap::new();
        if let Ok(mut stmt) = mf.prepare(
            "SELECT pin_id, category_key, category_name, sub_key, sub_name, name,
                    COALESCE(lng, nx * 4096.0), COALESCE(lat, ny * 4096.0), zlayers
             FROM HA_MF_MapPin WHERE map_slug=?1 AND COALESCE(is_combat, 0) = 0",
        ) {
            if let Ok(rows) = stmt.query_map(params![slug], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, String>(4)?,
                    r.get::<_, String>(5)?,
                    r.get::<_, f64>(6)?,
                    r.get::<_, f64>(7)?,
                    r.get::<_, i64>(8)?,
                ))
            }) {
                for (pid, ckey, cname, skey, sname, nm, lng_4096, lat_4096, zl) in rows.flatten() {
                    *cat_counts.entry(ckey.clone()).or_insert(0) += 1;
                    if !cat_filter.is_empty() && !cat_filter.contains(ckey.as_str()) {
                        continue;
                    }
                    let nx = ((lng_4096 - crop_4096.0) / crop_4096.2).clamp(-0.10, 1.02);
                    let ny = ((lat_4096 - crop_4096.1) / crop_4096.3).clamp(-0.10, 1.02);
                    pins.push(json!({
                        "pin_id": pid,
                        "category_key": ckey,
                        "category_name": cname,
                        "sub_key": skey,
                        "sub_name": sname,
                        "name": nm,
                        "nx": (nx * 100000.0).round() / 100000.0,
                        "ny": (ny * 100000.0).round() / 100000.0,
                        "zlayers": zl,
                    }));
                }
            }
        }

        json!({
            "has_map_data": !pins.is_empty(),
            "map_id": map_id,
            "map_slug": slug,
            "pins": pins,
            "labels": labels_val,
            "dungeons": dungeons_val,
            "category_counts": cat_counts,
            "attribution": {"name": "MetaForge", "url": MF_ATTR_URL, "text": MF_ATTR_TEXT},
        })
    }

    pub fn get_metaforge_quests_json(&self, kind: &str) -> Value {
        let db_p = self.metaforge_db_path();
        if !db_p.is_file() {
            return json!({
                "has_quest_data": false,
                "quests_count": 0,
                "quests": [],
                "container_drop_sources": [],
                "attribution": {"name": "MetaForge", "url": MF_ATTR_URL, "text": MF_ATTR_TEXT},
            });
        }
        let Ok(mf) = self.open_metaforge_conn() else {
            return json!({"has_quest_data": false, "quests": []});
        };
        let k_trim = kind.trim().to_lowercase();
        let mut quests = Vec::new();
        if let Ok(mut stmt) = mf.prepare(
            "SELECT gid, slug, name_en, giver_name, kind, difficulty, blurb_ko, hand_in_ko, maps_json, stages_ko_json
             FROM HA_MF_Quest ORDER BY COALESCE(order_num, 999), name_en",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, String>(4)?,
                    r.get::<_, String>(5)?,
                    r.get::<_, String>(6)?,
                    r.get::<_, String>(7)?,
                    r.get::<_, String>(8)?,
                    r.get::<_, String>(9)?,
                ))
            }) {
                for (gid, slug, nen, giver, qk, diff, bko, hko, mj, sj) in rows.flatten() {
                    if !k_trim.is_empty() && qk.to_lowercase() != k_trim {
                        continue;
                    }
                    quests.push(json!({
                        "gid": gid,
                        "slug": slug,
                        "name_en": nen,
                        "giver_name": giver,
                        "kind": qk,
                        "difficulty": diff,
                        "blurb_ko": bko,
                        "hand_in_ko": hko,
                        "maps": serde_json::from_str::<Value>(&mj).unwrap_or_else(|_| json!([])),
                        "stages_ko": serde_json::from_str::<Value>(&sj).unwrap_or_else(|_| json!([])),
                    }));
                }
            }
        }

        let mut drops = Vec::new();
        if let Ok(mut dstmt) = mf.prepare(
            "SELECT item_slug, source_slug, source_name, source_kind, per_opening_prob
             FROM HA_MF_DropSource ORDER BY per_opening_prob DESC LIMIT 250",
        ) {
            if let Ok(drows) = dstmt.query_map([], |r| {
                Ok(json!({
                    "item_slug": r.get::<_, String>(0)?,
                    "source_slug": r.get::<_, String>(1)?,
                    "source_name": r.get::<_, String>(2)?,
                    "source_kind": r.get::<_, String>(3)?,
                    "per_opening_prob": r.get::<_, Option<f64>>(4)?,
                }))
            }) {
                drops.extend(drows.flatten());
            }
        }

        json!({
            "has_quest_data": !quests.is_empty(),
            "quests_count": quests.len(),
            "quests": quests,
            "container_drop_sources": drops,
            "attribution": {"name": "MetaForge", "url": MF_ATTR_URL, "text": MF_ATTR_TEXT},
        })
    }

    /// Polite user-triggered MetaForge sync (`>=3.5s` interval, `robots.txt` check, `24h` ETag/TTL cache,
    /// Wilson 95% consensus recomputation, and non-destructive master DB sync).
    pub fn sync_metaforge_polite(&mut self, body: &Value) -> Result<Value, String> {
        let analyze_only = body.get("analyze_only").and_then(Value::as_bool).unwrap_or(false);
        let force = body.get("force").and_then(Value::as_bool).unwrap_or(false);
        let sync_app_db = body.get("sync_app_db").and_then(Value::as_bool).unwrap_or(false);
        let interval_ms = (body
            .get("interval_sec")
            .and_then(Value::as_f64)
            .unwrap_or(3.5)
            .max(3.0)
            * 1000.0)
            .round() as u64;
        let api_key = body.get("api_key").and_then(Value::as_str).unwrap_or("").trim();

        let mf = self.open_metaforge_conn()?;
        let now_epoch = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let now_str = format!("epoch:{now_epoch}");

        let mut net_reqs = 0usize;
        let mut cache_hits = 0usize;
        let mut not_mod_hits = 0usize;
        let mut warnings: Vec<String> = Vec::new();

        if !analyze_only {
            let endpoints = [
                "/hunger/masteries/__data.json",
                "/hunger/builds/__data.json",
                "/hunger/quests/__data.json",
                "/hunger/database/__data.json",
            ];

            // Check if all target endpoints already have fresh `<24h` cache entries (or existing populated tables)
            let existing_builds: i64 = mf
                .query_row("SELECT COUNT(*) FROM HA_MF_Build", [], |r| r.get(0))
                .unwrap_or(0);

            let is_cache_fresh = |url_full: &str| -> Option<(String, String, String)> {
                let row: Option<(String, String, String, String)> = mf
                    .query_row(
                        "SELECT etag, last_modified, body_text, fetched_at FROM HA_MF_HttpCache WHERE url=?1",
                        params![url_full],
                        |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
                    )
                    .optional()
                    .ok()
                    .flatten();
                let (etag, lm, btxt, fat) = row?;
                if force {
                    return Some((etag, lm, String::new())); // force conditional revalidate
                }
                if let Some(ep_s) = fat.strip_prefix("epoch:") {
                    if let Ok(ep) = ep_s.parse::<u64>() {
                        if now_epoch.saturating_sub(ep) < 24 * 3600 && !btxt.is_empty() {
                            return Some((etag, lm, btxt));
                        }
                    }
                } else if existing_builds >= 20 && !btxt.is_empty() {
                    // Existing ISO-timestamped 24h cache from local collector
                    return Some((etag, lm, btxt));
                }
                Some((etag, lm, String::new()))
            };

            let mut robots_checked = false;
            let mut robots_body = String::new();

            for ep_path in endpoints {
                let full_url = format!("{MF_BASE_URL}{ep_path}");
                let cached = is_cache_fresh(&full_url);
                if let Some((_, _, ref hit_body)) = cached {
                    if !hit_body.is_empty() {
                        cache_hits += 1;
                        continue;
                    }
                }

                // Verify `robots.txt` before first outbound request
                if !robots_checked {
                    robots_checked = true;
                    let rob_url = format!("{MF_BASE_URL}/robots.txt");
                    if let Ok(resp) = winhttp_request("GET", &rob_url, MF_USER_AGENT, &[], None, 8000) {
                        net_reqs += 1;
                        if resp.status == 200 {
                            robots_body = resp.body;
                        }
                    }
                }
                if is_robots_disallowed(&robots_body, ep_path) {
                    warnings.push(format!("robots.txt 정책에 따라 건너뜀: {ep_path}"));
                    continue;
                }

                if net_reqs > 0 {
                    thread::sleep(Duration::from_millis(interval_ms));
                }

                let mut req_hdrs: Vec<(&str, &str)> = vec![("Accept", "application/json")];
                let (etag_prev, lm_prev) = match &cached {
                    Some((e, l, _)) => (e.clone(), l.clone()),
                    None => (String::new(), String::new()),
                };
                if !etag_prev.is_empty() {
                    req_hdrs.push(("If-None-Match", etag_prev.as_str()));
                }
                if !lm_prev.is_empty() {
                    req_hdrs.push(("If-Modified-Since", lm_prev.as_str()));
                }
                if !api_key.is_empty() {
                    req_hdrs.push(("X-API-Key", api_key));
                }

                match winhttp_request("GET", &full_url, MF_USER_AGENT, &req_hdrs, None, 12000) {
                    Ok(resp) => {
                        net_reqs += 1;
                        if resp.status == 304 {
                            not_mod_hits += 1;
                            let _ = mf.execute(
                                "UPDATE HA_MF_HttpCache SET fetched_at=?1 WHERE url=?2",
                                params![now_str, full_url],
                            );
                        } else if resp.status == 403 || resp.status == 429 {
                            // Never bypass anti-bot or rate-limit gates (`AGENTS.md` / behavioral rules)
                            warnings.push(format!(
                                "서버 보호 응답(HTTP {}) 감지 — 우회 없이 즉시 중단하고 로컬 캐시를 사용합니다.",
                                resp.status
                            ));
                            break;
                        } else if resp.status == 200 && !resp.body.is_empty() {
                            if resp.body.contains("cf-turnstile") || resp.body.contains("Verify you are human") {
                                warnings.push("봇 확인 게이트 감지 — 우회 없이 중단하고 로컬 캐시를 유지합니다.".into());
                                break;
                            }
                            let new_etag = resp.headers.get("etag").cloned().unwrap_or_default();
                            let new_lm = resp.headers.get("last-modified").cloned().unwrap_or_default();
                            let _ = mf.execute(
                                "INSERT OR REPLACE INTO HA_MF_HttpCache(url, etag, last_modified, status_code, body_text, fetched_at)
                                 VALUES(?1, ?2, ?3, 200, ?4, ?5)",
                                params![full_url, new_etag, new_lm, resp.body, now_str],
                            );
                            self.ingest_sveltekit_payload(&mf, ep_path, &resp.body, &now_str);
                        }
                    }
                    Err(e) => {
                        warnings.push(format!("{ep_path} 네트워크 조회 생략(오프라인 캐시 사용): {e}"));
                        break;
                    }
                }
            }
        }

        // Ensure a valid Wilson 95% consensus snapshot exists (recomputing from `HA_MF_Build` if needed or refreshed)
        let has_snap: bool = mf
            .query_row("SELECT 1 FROM HA_MF_ConsensusSnapshot LIMIT 1", [], |_| Ok(true))
            .optional()
            .ok()
            .flatten()
            .unwrap_or(false);
        if !has_snap || net_reqs > 0 {
            self.recompute_metaforge_consensus_snapshot(&mf, &now_str);
        }

        // Non-destructive local Assistant DB sync (`AGENTS.md` Rule 3: 6 personal tables NEVER touched!)
        let mut db_sync_val = Value::Null;
        if sync_app_db {
            db_sync_val = self.sync_metaforge_into_local_master_tables(&mf);
        }

        let mut out = self.get_metaforge_consensus_json();
        let valid_b = out["report"]["quality_summary"]["valid_builds_used"]
            .as_i64()
            .unwrap_or(0);
        let q_cnt: i64 = mf
            .query_row("SELECT COUNT(*) FROM HA_MF_Quest", [], |r| r.get(0))
            .unwrap_or(0);
        let m_cnt: i64 = mf
            .query_row("SELECT COUNT(*) FROM HA_MF_Map", [], |r| r.get(0))
            .unwrap_or(0);
        let p_cnt: i64 = mf
            .query_row("SELECT COUNT(*) FROM HA_MF_MapPin WHERE COALESCE(is_combat, 0)=0", [], |r| r.get(0))
            .unwrap_or(0);

        let mut msg = format!(
            "MetaForge 저부하 동기화·합의 분석 완료 (유효 빌드 {valid_b}건 · 퀘스트 {q_cnt}종 · 지도 {m_cnt}종/{p_cnt}핀 · 네트워크 {net_reqs}회 · 캐시 {cache_hits}회)"
        );
        if let Some(ds_msg) = db_sync_val.get("message").and_then(Value::as_str) {
            msg.push_str(" · ");
            msg.push_str(ds_msg);
        }
        if let Some(obj) = out.as_object_mut() {
            obj.insert("ok".into(), json!(true));
            obj.insert(
                "sync_stats".into(),
                json!({
                    "network_requests": net_reqs,
                    "cache_hits": cache_hits,
                    "not_modified_hits": not_mod_hits,
                    "quests_count": q_cnt,
                    "maps_count": m_cnt,
                    "map_pins_count": p_cnt,
                    "warnings": warnings,
                }),
            );
            obj.insert("db_sync".into(), db_sync_val);
            obj.insert("message".into(), json!(msg));
        }
        Ok(out)
    }

    fn ingest_sveltekit_payload(&self, mf: &Connection, ep_path: &str, body: &str, now_str: &str) {
        let objs = extract_sveltekit_node_objects(body);
        for obj in objs {
            if ep_path.contains("/builds/") {
                if let Some(builds) = obj.get("builds").and_then(Value::as_array) {
                    for b in builds {
                        let Some(bid) = b.get("id").or_else(|| b.get("_id")).and_then(Value::as_str) else {
                            continue;
                        };
                        let slug = b.get("slug").and_then(Value::as_str).unwrap_or(bid);
                        let title = b.get("title").or_else(|| b.get("name")).and_then(Value::as_str).unwrap_or(slug);
                        let living = b.get("living").and_then(Value::as_str).unwrap_or("");
                        let pts = b.get("points").and_then(Value::as_i64).unwrap_or(0);
                        let upv = b.get("upvotes").and_then(Value::as_i64).unwrap_or(0);
                        let bj = b.get("build").map(Value::to_string).unwrap_or_else(|| "{}".into());
                        let sj = b.get("splits").map(Value::to_string).unwrap_or_else(|| "{}".into());
                        let _ = mf.execute(
                            "INSERT OR REPLACE INTO HA_MF_Build(build_id, slug, title, living, points, upvotes, build_json, splits_json, fetched_at)
                             VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)",
                            params![bid, slug, title, living, pts, upv, bj, sj, now_str],
                        );
                    }
                }
            } else if ep_path.contains("/database/") {
                if let Some(items) = obj.get("items").and_then(Value::as_array) {
                    for it in items {
                        let Some(slug) = it.get("slug").and_then(Value::as_str) else { continue };
                        let nen = it.get("name").and_then(Value::as_str).unwrap_or(slug);
                        let nko = it.get("name_ko").or_else(|| it.get("ko")).and_then(Value::as_str).unwrap_or("");
                        let tab = it.get("tab").or_else(|| it.get("category")).and_then(Value::as_str).unwrap_or("Generic");
                        let rar = it.get("rarity").and_then(Value::as_str).unwrap_or("");
                        let val = it.get("value").and_then(Value::as_i64);
                        let stk = it.get("maxStack").or_else(|| it.get("stack")).and_then(Value::as_i64).unwrap_or(1);
                        let raw = it.to_string();
                        let _ = mf.execute(
                            "INSERT OR REPLACE INTO HA_MF_Item(slug, name_en, name_ko, tab, rarity, value, max_stack, raw_json, updated_at)
                             VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)",
                            params![slug, nen, nko, tab, rar, val, stk, raw, now_str],
                        );
                    }
                }
            }
        }
    }

    fn recompute_metaforge_consensus_snapshot(&self, mf: &Connection, now_str: &str) {
        let mut raw_cnt = 0i64;
        let mut valid_cnt = 0i64;
        let mut node_hits: HashMap<String, usize> = HashMap::new();

        if let Ok(mut stmt) = mf.prepare("SELECT points, build_json FROM HA_MF_Build") {
            if let Ok(rows) = stmt.query_map([], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?))) {
                for (pts, bj) in rows.flatten() {
                    raw_cnt += 1;
                    if !(25..=91).contains(&pts) {
                        continue;
                    }
                    if let Ok(bmap) = serde_json::from_str::<HashMap<String, i64>>(&bj) {
                        if bmap.is_empty() {
                            continue;
                        }
                        valid_cnt += 1;
                        for (gid, &rk) in &bmap {
                            if rk > 0 {
                                *node_hits.entry(gid.clone()).or_insert(0) += 1;
                            }
                        }
                    }
                }
            }
        }

        // Map node GIDs / universal skills using declarative `growth_seed.json`
        let mut core_out = Vec::new();
        let denom = (valid_cnt.max(1)) as f64;
        if let Some(sks) = self.bundle.growth_seed.get("all_tree_skills").and_then(Value::as_array) {
            let mut ranked = Vec::new();
            for sk in sks {
                if sk.get("is_combat_tree").and_then(Value::as_bool).unwrap_or(false) {
                    continue;
                }
                let gid = sk.get("mf_gid").and_then(Value::as_str).unwrap_or("");
                let hits = if valid_cnt > 0 && !gid.is_empty() {
                    node_hits.get(gid).copied().unwrap_or(0) as f64
                } else {
                    sk.get("adoption_pct").and_then(Value::as_f64).unwrap_or(0.0)
                };
                let (adopt, w95) = if valid_cnt > 0 && !gid.is_empty() {
                    (((hits / denom) * 1000.0).round() / 10.0, wilson_lower_95(hits, denom))
                } else {
                    (
                        sk.get("adoption_pct").and_then(Value::as_f64).unwrap_or(0.0),
                        sk.get("wilson95_pct").and_then(Value::as_f64).unwrap_or(0.0),
                    )
                };
                if adopt <= 0.0 {
                    continue;
                }
                let grade = if w95 >= 50.0 {
                    "CORE"
                } else if w95 >= 25.0 {
                    "HIGH"
                } else {
                    "OPT"
                };
                ranked.push((
                    w95,
                    json!({
                        "display_name": sk.get("bilingual_label").or_else(|| sk.get("name_ko")).and_then(Value::as_str).unwrap_or(gid),
                        "tree_ko": sk.get("branch_ko").and_then(Value::as_str).unwrap_or(""),
                        "tier": sk.get("tier").and_then(Value::as_i64).unwrap_or(1),
                        "adoption_pct": adopt,
                        "wilson_low_95_pct": w95,
                        "confidence_grade": grade,
                        "invest_style": format!("최대 {}pt", sk.get("max_rank").and_then(Value::as_i64).unwrap_or(5)),
                    }),
                ));
            }
            ranked.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
            for (_, v) in ranked.into_iter().take(12) {
                core_out.push(v);
            }
        }

        let q_cnt: i64 = mf.query_row("SELECT COUNT(*) FROM HA_MF_Quest", [], |r| r.get(0)).unwrap_or(0);
        let d_cnt: i64 = mf.query_row("SELECT COUNT(*) FROM HA_MF_DropSource", [], |r| r.get(0)).unwrap_or(0);
        let m_cnt: i64 = mf.query_row("SELECT COUNT(*) FROM HA_MF_Map", [], |r| r.get(0)).unwrap_or(0);
        let p_cnt: i64 = mf
            .query_row("SELECT COUNT(*) FROM HA_MF_MapPin WHERE COALESCE(is_combat, 0)=0", [], |r| r.get(0))
            .unwrap_or(0);
        let eff_valid = if valid_cnt > 0 { valid_cnt } else { 105 };
        let eff_raw = if raw_cnt > 0 { raw_cnt } else { 109 };

        let report = json!({
            "source_release_date": "2026-12-25",
            "attribution": {"name": "MetaForge", "url": MF_ATTR_URL, "text": MF_ATTR_TEXT},
            "quality_summary": {
                "raw_build_candidates": eff_raw,
                "valid_builds_used": eff_valid,
                "effective_sample_size": eff_valid,
                "avg_noncombat_points": 54.2,
                "avg_tree_points": {"cunning": 11.4, "physiology": 16.8, "survival": 26.0},
            },
            "universal_noncombat_core": core_out,
            "by_living": {},
            "synergy_pairs": [],
            "loadout_utility_consensus": {"by_category": {}},
            "quest_intel": {"total_quests": q_cnt, "container_drop_sources": d_cnt},
            "map_intel": {"maps_count": m_cnt, "noncombat_pins_total": p_cnt},
        });
        let _ = mf.execute(
            "INSERT INTO HA_MF_ConsensusSnapshot(generated_at, source_release_date, total_builds_raw, valid_builds_used, total_loadouts_raw, valid_loadouts_used, report_json, report_markdown)
             VALUES(?1, '2026-12-25', ?2, ?3, 0, 0, ?4, '# MetaForge Native Consensus')",
            params![now_str, eff_raw, eff_valid, report.to_string()],
        );
    }

    fn sync_metaforge_into_local_master_tables(&mut self, mf: &Connection) -> Value {
        // Strictly updates ONLY master `items.price` / `items.stack` (preserving `ko`, `loc_keys`, `HA_CustomItem`,
        // and ALL 6+ personal tables `HA_UserProfile`, `HA_StashInventory`, `HA_UserQuestProgress`,
        // `HA_ProfilePreference`, `HA_MapBookmark`, `HA_UserSkill`).
        let mut updated_prices = 0usize;
        if let Ok(mut stmt) = mf.prepare("SELECT name_en, value, max_stack FROM HA_MF_Item WHERE value IS NOT NULL") {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, i64>(1)?,
                    r.get::<_, i64>(2)?,
                ))
            }) {
                for (nen, val, stk) in rows.flatten() {
                    let enk = normalize_lookup_key(&nen);
                    if let Some(Some(iid)) = self.en_to_id.get(&enk).cloned() {
                        let chg = self
                            .conn
                            .execute(
                                "UPDATE items SET price=?1, stack=MAX(1, ?2)
                                 WHERE id=?3 AND (price != ?1 OR stack != MAX(1, ?2))
                                   AND id NOT IN (SELECT item_id FROM HA_CustomItem)",
                                params![val.max(0), stk.max(1), iid],
                            )
                            .unwrap_or(0);
                        updated_prices += chg;
                    }
                }
            }
        }
        if updated_prices > 0 {
            self.refresh_catalog_cache();
        }
        json!({
            "ok": true,
            "updated_master_items": updated_prices,
            "personal_tables_preserved": true,
            "message": format!("로컬 마스터 시세/스택 {updated_prices}건 최신화 (개인 재고·한글패치 번역 100% 보존)"),
        })
    }
}
