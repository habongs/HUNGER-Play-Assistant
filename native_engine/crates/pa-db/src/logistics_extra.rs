//! Full Feature-Parity Logistics, Stash Cleanup, Triage/Settlement, Raid Analytics,
//! Item Locations, Quest Undo Log, Vision Template Override, Translation Rollback & Backup (`pa-db`).

use std::collections::{HashMap, HashSet};
use std::process::Command;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use rusqlite::backup::Backup;
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};

use crate::store::{normalize_lookup_key, ApiMutationError, NativeStore, ENGINE_VERSION};

impl NativeStore {
    pub fn ensure_extra_logistics_schema(&self) {
        if self
            .extra_logistics_seeded
            .load(std::sync::atomic::Ordering::Acquire)
        {
            return;
        }
        let _ = self.conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS HA_QuestChangeLog (
                 change_id   INTEGER PRIMARY KEY AUTOINCREMENT,
                 batch_id    TEXT NOT NULL,
                 profile_id  INTEGER NOT NULL,
                 entity_type TEXT NOT NULL DEFAULT 'quest',
                 entity_id   TEXT NOT NULL,
                 before_json TEXT NOT NULL,
                 after_json  TEXT NOT NULL,
                 evidence    TEXT NOT NULL DEFAULT '',
                 source      TEXT NOT NULL DEFAULT 'native',
                 reverted    INTEGER NOT NULL DEFAULT 0,
                 created_at  TEXT NOT NULL DEFAULT (datetime('now'))
             );
             CREATE TABLE IF NOT EXISTS HA_raids (
                 id            INTEGER PRIMARY KEY AUTOINCREMENT,
                 profile_id    INTEGER NOT NULL DEFAULT 1,
                 seen          TEXT NOT NULL DEFAULT (datetime('now')),
                 area          TEXT NOT NULL DEFAULT '',
                 outcome       TEXT NOT NULL DEFAULT '탈출',
                 revenue       INTEGER NOT NULL DEFAULT 0,
                 cost          INTEGER NOT NULL DEFAULT 0,
                 settlement_id TEXT NOT NULL DEFAULT ''
             );
             CREATE TABLE IF NOT EXISTS HA_quotes (
                 item_id TEXT NOT NULL,
                 trader  TEXT NOT NULL,
                 price   INTEGER NOT NULL,
                 seen    TEXT NOT NULL DEFAULT (datetime('now')),
                 PRIMARY KEY (item_id, trader)
             );
             CREATE TABLE IF NOT EXISTS HA_ItemDropSource (
                 source_id       INTEGER PRIMARY KEY AUTOINCREMENT,
                 item_id         TEXT NOT NULL,
                 source_kind     TEXT NOT NULL DEFAULT 'container',
                 source_slug     TEXT NOT NULL DEFAULT '',
                 source_name_ko  TEXT NOT NULL DEFAULT '',
                 source_name_en  TEXT NOT NULL DEFAULT '',
                 map_id          TEXT NOT NULL DEFAULT '',
                 drop_chance_pct REAL,
                 odds_label      TEXT NOT NULL DEFAULT '',
                 rolls_label     TEXT NOT NULL DEFAULT '',
                 spot_count      INTEGER NOT NULL DEFAULT 0,
                 req_profession  TEXT NOT NULL DEFAULT '',
                 req_level       INTEGER NOT NULL DEFAULT 0,
                 note_ko         TEXT NOT NULL DEFAULT '',
                 updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                 UNIQUE(item_id, source_kind, source_slug, map_id)
             );
             CREATE UNIQUE INDEX IF NOT EXISTS IDX_HA_ItemDropSource_UniqueKey
                 ON HA_ItemDropSource(item_id, source_kind, source_slug, map_id);
             CREATE TABLE IF NOT EXISTS HA_ItemSpawnPoint (
                 point_id         TEXT PRIMARY KEY,
                 source_kind      TEXT NOT NULL DEFAULT 'container',
                 source_slug      TEXT NOT NULL DEFAULT '',
                 source_name_ko   TEXT NOT NULL DEFAULT '',
                 item_id          TEXT NOT NULL DEFAULT '',
                 map_id           TEXT NOT NULL DEFAULT '',
                 floor_id         TEXT NOT NULL DEFAULT 'surface',
                 nx               REAL NOT NULL,
                 ny               REAL NOT NULL,
                 spawn_chance_pct REAL,
                 per_open_pct     REAL,
                 note_ko          TEXT NOT NULL DEFAULT ''
             );
             CREATE TABLE IF NOT EXISTS translation_history (
                 ts   TEXT NOT NULL DEFAULT (datetime('now')),
                 id   TEXT NOT NULL,
                 old  TEXT NOT NULL,
                 new  TEXT NOT NULL,
                 hash TEXT NOT NULL DEFAULT ''
             );",
        );

        // Backfill `settlement_id` column + partial unique index on older DBs
        let has_settlement_col: bool = self
            .conn
            .prepare("PRAGMA table_info(HA_raids)")
            .and_then(|mut st| {
                let names: Vec<String> = st
                    .query_map([], |r| r.get::<_, String>(1))?
                    .flatten()
                    .collect();
                Ok(names.iter().any(|n| n.eq_ignore_ascii_case("settlement_id")))
            })
            .unwrap_or(false);
        if !has_settlement_col {
            let _ = self.conn.execute(
                "ALTER TABLE HA_raids ADD COLUMN settlement_id TEXT NOT NULL DEFAULT ''",
                [],
            );
        }
        let _ = self.conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS IDX_HA_Raids_SettlementId
             ON HA_raids(settlement_id) WHERE settlement_id != ''",
            [],
        );

        // Backfill `floor_id` column on older `HA_ItemSpawnPoint` tables
        let has_floor_col: bool = self
            .conn
            .prepare("PRAGMA table_info(HA_ItemSpawnPoint)")
            .and_then(|mut st| {
                let names: Vec<String> = st
                    .query_map([], |r| r.get::<_, String>(1))?
                    .flatten()
                    .collect();
                Ok(names.iter().any(|n| n.eq_ignore_ascii_case("floor_id")))
            })
            .unwrap_or(false);
        if !has_floor_col {
            let _ = self.conn.execute(
                "ALTER TABLE HA_ItemSpawnPoint ADD COLUMN floor_id TEXT NOT NULL DEFAULT 'surface'",
                [],
            );
        }

        let _ = self.conn.execute_batch(
            "CREATE INDEX IF NOT EXISTS IDX_HA_ItemSpawnPoint_SlugLowerMap
                 ON HA_ItemSpawnPoint(source_slug, LOWER(map_id));
             CREATE INDEX IF NOT EXISTS IDX_HA_ItemSpawnPoint_LowerMapKind
                 ON HA_ItemSpawnPoint(LOWER(map_id), source_kind);
             CREATE INDEX IF NOT EXISTS IDX_HA_QuestChangeLog_ProfRev
                 ON HA_QuestChangeLog(profile_id, reverted, change_id DESC);",
        );

        // Seed `HA_ItemDropSource` / `HA_ItemSpawnPoint` from `bundle.item_locations` if empty,
        // and non-destructively upsert new dungeon `key_spawn` & `boss_spawn:*` entries when not yet present.
        let cur_ds: i64 = self
            .conn
            .query_row("SELECT COUNT(*) FROM HA_ItemDropSource", [], |r| r.get(0))
            .unwrap_or(0);
        let cur_ks: i64 = self
            .conn
            .query_row(
                "SELECT COUNT(*) FROM HA_ItemSpawnPoint WHERE source_kind='key_spawn'",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);
        let cur_bs: i64 = self
            .conn
            .query_row(
                "SELECT COUNT(*) FROM HA_ItemSpawnPoint WHERE source_slug LIKE 'boss_spawn:%'",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);
        let cur_loose: i64 = self
            .conn
            .query_row(
                "SELECT COUNT(*) FROM HA_ItemSpawnPoint WHERE source_kind='loose'",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);
        let desired_cal = self
            .bundle
            .item_locations
            .get("coord_calibration")
            .and_then(Value::as_str)
            .unwrap_or("");
        let needs_cal_refresh =
            !desired_cal.is_empty() && self.get_setting("map.item_spawn_cal_tag", "") != desired_cal;
        if needs_cal_refresh || cur_ds == 0 || cur_ks == 0 || cur_bs == 0 || cur_loose == 0 {
            let only_new_spawns = !needs_cal_refresh && cur_ds > 0;
            let _ = self.conn.execute_batch("SAVEPOINT pa_seed_item_loc;");
            if needs_cal_refresh {
                // Master drop/spawn tables ONLY — all 6+ user personal tables remain 100% untouched!
                let _ = self.conn.execute("DELETE FROM HA_ItemSpawnPoint", []);
                let _ = self.conn.execute("DELETE FROM HA_ItemDropSource", []);
            }
            if let Some(srcs) = self
                .bundle
                .item_locations
                .get("drop_sources")
                .or_else(|| self.bundle.item_locations.get("sources"))
                .and_then(Value::as_array)
            {
                for s in srcs {
                    let sk = s
                        .get("source_kind")
                        .and_then(Value::as_str)
                        .unwrap_or("container");
                    let slug = s
                        .get("source_slug")
                        .and_then(Value::as_str)
                        .unwrap_or("");
                    if only_new_spawns
                        && sk != "key_spawn"
                        && sk != "loose"
                        && !slug.starts_with("boss_spawn:")
                        && !slug.starts_with("loose_world:")
                    {
                        continue;
                    }
                    let Some(iid) = s
                        .get("item_id")
                        .and_then(Value::as_str)
                        .filter(|x| !x.is_empty())
                    else {
                        continue;
                    };
                    let _ = self.conn.execute(
                        "INSERT OR IGNORE INTO HA_ItemDropSource(item_id, source_kind, source_slug, source_name_ko, source_name_en, map_id, drop_chance_pct, odds_label, rolls_label, spot_count, req_profession, req_level, note_ko)
                         VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13)",
                        params![
                            iid,
                            sk,
                            slug,
                            s.get("source_name_ko").and_then(Value::as_str).unwrap_or(""),
                            s.get("source_name_en").and_then(Value::as_str).unwrap_or(""),
                            s.get("map_id").and_then(Value::as_str).unwrap_or(""),
                            s.get("drop_chance_pct").and_then(Value::as_f64),
                            s.get("odds_label").and_then(Value::as_str).unwrap_or(""),
                            s.get("rolls_label").and_then(Value::as_str).unwrap_or(""),
                            s.get("spot_count").and_then(Value::as_i64).unwrap_or(0),
                            s.get("req_profession").and_then(Value::as_str).unwrap_or(""),
                            s.get("req_level").and_then(Value::as_i64).unwrap_or(0),
                            s.get("note_ko").and_then(Value::as_str).unwrap_or(""),
                        ],
                    );
                }
            }
            if let Some(pts) = self
                .bundle
                .item_locations
                .get("spawn_points")
                .or_else(|| self.bundle.item_locations.get("points"))
                .and_then(Value::as_array)
            {
                for (i, p) in pts.iter().enumerate() {
                    let sk = p
                        .get("source_kind")
                        .and_then(Value::as_str)
                        .unwrap_or("container");
                    let slug = p
                        .get("source_slug")
                        .and_then(Value::as_str)
                        .unwrap_or("");
                    if only_new_spawns
                        && sk != "key_spawn"
                        && sk != "loose"
                        && !slug.starts_with("boss_spawn:")
                        && !slug.starts_with("loose_world:")
                    {
                        continue;
                    }
                    let pid = p
                        .get("point_id")
                        .and_then(Value::as_str)
                        .map(String::from)
                        .unwrap_or_else(|| format!("seed_sp_{i}"));
                    let fl = p
                        .get("floor_id")
                        .and_then(Value::as_str)
                        .filter(|x| !x.is_empty())
                        .unwrap_or("surface");
                    let _ = self.conn.execute(
                        "INSERT OR IGNORE INTO HA_ItemSpawnPoint(point_id, source_kind, source_slug, source_name_ko, item_id, map_id, floor_id, nx, ny, spawn_chance_pct, per_open_pct, note_ko)
                         VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12)",
                        params![
                            pid,
                            sk,
                            slug,
                            p.get("source_name_ko").and_then(Value::as_str).unwrap_or(""),
                            p.get("item_id").and_then(Value::as_str).unwrap_or(""),
                            p.get("map_id").and_then(Value::as_str).unwrap_or(""),
                            fl,
                            p.get("nx").and_then(Value::as_f64).unwrap_or(0.5),
                            p.get("ny").and_then(Value::as_f64).unwrap_or(0.5),
                            p.get("spawn_chance_pct").and_then(Value::as_f64),
                            p.get("per_open_pct").and_then(Value::as_f64),
                            p.get("note_ko").and_then(Value::as_str).unwrap_or(""),
                        ],
                    );
                }
            }
            let _ = self.conn.execute_batch("RELEASE SAVEPOINT pa_seed_item_loc;");
            if !desired_cal.is_empty() {
                self.set_setting("map.item_spawn_cal_tag", desired_cal);
            }
        }
        self.extra_logistics_seeded
            .store(true, std::sync::atomic::Ordering::Release);
    }

    // -------------------------------------------------------------------------
    // 1. Undoable Quest Status / Reset / Auto-Sync Batch Log
    // -------------------------------------------------------------------------
    pub fn update_quest_status_logged(&self, quest_key: &str, new_state: &str, source: &str) -> Result<Value, String> {
        self.ensure_extra_logistics_schema();
        let qk = quest_key.trim();
        if qk.is_empty() {
            return Err("quest_key가 필요합니다.".into());
        }
        let pid = self.active_profile().profile_id;
        let prev_st: Option<String> = self
            .conn
            .query_row(
                "SELECT status FROM HA_UserQuestProgress WHERE profile_id=?1 AND quest_id=?2",
                params![pid, qk],
                |r| r.get(0),
            )
            .optional()
            .ok()
            .flatten();
        let batch_id = format!(
            "q_{pid}_{}",
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|d| d.as_millis())
                .unwrap_or(0)
        );
        let _ = self.conn.execute(
            "INSERT INTO HA_QuestChangeLog(batch_id, profile_id, entity_type, entity_id, before_json, after_json, source)
             VALUES(?1, ?2, 'quest', ?3, ?4, ?5, ?6)",
            params![
                batch_id,
                pid,
                qk,
                json!({"status": prev_st}).to_string(),
                json!({"status": new_state}).to_string(),
                source
            ],
        );
        let _ = self.conn.execute(
            "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source, updated_at)
             VALUES(?1, ?2, ?3, 1, ?4, datetime('now'))",
            params![pid, qk, new_state, source],
        );
        if new_state == "completed" && prev_st.as_deref() != Some("completed") {
            self.mark_quest_items_stash_stale(qk, "quest_completed");
        }
        let mut reconciled_ancestors = 0usize;
        if matches!(
            new_state,
            "in_progress" | "pinned" | "completed" | "ready_to_turn_in" | "satisfied"
        ) {
            let mut status_map: HashMap<String, String> = HashMap::new();
            let mut manual_map: HashMap<String, bool> = HashMap::new();
            if let Ok(mut stmt) = self.conn.prepare(
                "SELECT quest_id, status, COALESCE(manual_confirmed, 0) FROM HA_UserQuestProgress WHERE profile_id=?1",
            ) {
                if let Ok(rows) = stmt.query_map(params![pid], |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, i64>(2)? != 0,
                    ))
                }) {
                    for (aq, ast, mc) in rows.flatten() {
                        status_map.insert(aq.clone(), ast);
                        manual_map.insert(aq, mc);
                    }
                }
            }
            let passed = self.compute_passed_predecessors(&status_map);
            for anc_qid in passed {
                if anc_qid == qk {
                    continue;
                }
                if let Some(prev_anc) = status_map.get(&anc_qid) {
                    if matches!(
                        prev_anc.as_str(),
                        "in_progress" | "pinned" | "satisfied" | "ready_to_turn_in"
                    ) && !manual_map.get(&anc_qid).copied().unwrap_or(false)
                    {
                        let _ = self.conn.execute(
                            "INSERT INTO HA_QuestChangeLog(batch_id, profile_id, entity_type, entity_id, before_json, after_json, evidence, source)
                             VALUES(?1, ?2, 'quest', ?3, ?4, '{\"status\":\"completed\"}', '후속 스토리 진행에 따른 선행 체인 자동 완료', ?5)",
                            params![batch_id, pid, anc_qid, json!({"status": prev_anc}).to_string(), source],
                        );
                        let _ = self.conn.execute(
                            "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source, updated_at)
                             VALUES(?1, ?2, 'completed', 0, ?3, datetime('now'))",
                            params![pid, anc_qid, source],
                        );
                        self.mark_quest_items_stash_stale(&anc_qid, "quest_completed");
                        reconciled_ancestors += 1;
                    }
                }
            }
        }
        self.bump_revision();
        Ok(json!({
            "ok": true,
            "batch_id": batch_id,
            "quest_key": qk,
            "status": new_state,
            "reconciled_ancestors": reconciled_ancestors,
        }))
    }

    /// Commit multiple OCR-observed quest statuses under a single undoable `HA_QuestChangeLog` batch.
    pub fn apply_scanned_quests_batch(
        &self,
        observed_updates: &[(String, String, String)], // (quest_id, proposed_status, evidence)
        source: &str,
    ) -> Result<Value, String> {
        self.apply_scanned_quests_batch_with_scope(observed_updates, source, "generic")
    }

    /// Scope-aware quest sync commit:
    /// - `"journal_timed_completed"` / `"journal_completed"`: marks observed quests (and any legacy
    ///   English-duplicate rows with the same canonical title) as `completed`.
    /// - `"journal_timed_active"`: activates observed timed quests AND reconciles any previously
    ///   `in_progress`/`pinned` repeatable (`daily`/`weekly`/timed) quests NOT on this active tab to `completed`.
    /// - `"field_tracker"`: activates observed quests AND when `1 <= observed <= 5` (clear non-overflowed
    ///   HUD tracker), reconciles previously auto-synced (`manual_confirmed=0`) repeatable quests that
    ///   vanished from the live right-side tracker to `completed` (1-click undoable via `HA_QuestChangeLog`).
    pub fn apply_scanned_quests_batch_with_scope(
        &self,
        observed_updates: &[(String, String, String)],
        source: &str,
        sync_scope: &str,
    ) -> Result<Value, String> {
        self.ensure_extra_logistics_schema();
        let pid = self.active_profile().profile_id;
        let batch_id = format!(
            "qsync_{pid}_{}",
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|d| d.as_millis())
                .unwrap_or(0)
        );
        let mut cur_map: HashMap<String, (String, bool)> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT quest_id, status, COALESCE(manual_confirmed, 0) FROM HA_UserQuestProgress WHERE profile_id=?1",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, i64>(2)? != 0,
                ))
            }) {
                for (qid, st, mc) in rows.flatten() {
                    cur_map.insert(qid, (st, mc));
                }
            }
        }

        let mut story_chain_qids: HashSet<&str> = HashSet::new();
        if let Some(chains) = self
            .bundle
            .quest_chains
            .get("raw_chains")
            .and_then(Value::as_array)
        {
            for ch in chains {
                if let Some(cq) = ch.get("quest_id").and_then(Value::as_str) {
                    story_chain_qids.insert(cq);
                }
            }
        }

        // Build alias -> canonical quest_id map + repeatable quest set from `map_guides.json`
        let strip_title = |raw: &str| -> String {
            let mut s = raw.trim();
            if let (Some(0), Some(end)) = (s.find('['), s.find(']')) {
                s = s[end + 1..].trim();
            }
            if let Some(dot) = s.find('·') {
                let after = s[dot + '·'.len_utf8()..].trim();
                if !after.is_empty() {
                    return after.to_string();
                }
            }
            s.to_string()
        };
        let mut alias_to_canon: HashMap<String, String> = HashMap::new();
        let mut repeatable_qids: HashSet<String> = HashSet::new();
        if let Some(pins) = self
            .bundle
            .map_guides
            .get("quest_map_pins")
            .and_then(Value::as_array)
        {
            for p in pins {
                let qid = p.get("quest_id").and_then(Value::as_str).unwrap_or("").trim();
                if qid.is_empty() {
                    continue;
                }
                let cad = p.get("cadence").and_then(Value::as_str).unwrap_or("");
                let is_rep = qid.starts_with("[일간]")
                    || qid.starts_with("[주간]")
                    || qid.starts_with("[월간]")
                    || matches!(cad, "일간" | "주간" | "월간" | "일일" | "daily" | "weekly" | "monthly");
                if is_rep {
                    repeatable_qids.insert(qid.to_string());
                }
                for tok in [
                    Some(qid),
                    Some(strip_title(qid).as_str()),
                    p.get("title_ko").and_then(Value::as_str),
                    p.get("title_en").and_then(Value::as_str),
                ]
                .into_iter()
                .flatten()
                {
                    let nk = crate::store::normalize_lookup_key(tok);
                    if nk.len() >= 2 {
                        alias_to_canon.entry(nk).or_insert_with(|| qid.to_string());
                    }
                }
            }
        }
        let is_repeatable_qid = |qid: &str| -> bool {
            if qid.starts_with("[일간]")
                || qid.starts_with("[주간]")
                || qid.starts_with("[월간]")
                || repeatable_qids.contains(qid)
            {
                return true;
            }
            let nk = crate::store::normalize_lookup_key(&strip_title(qid));
            alias_to_canon
                .get(&nk)
                .is_some_and(|c| repeatable_qids.contains(c))
        };
        let canonicalize_qid = |qid: &str| -> String {
            let nk = crate::store::normalize_lookup_key(&strip_title(qid));
            alias_to_canon
                .get(&nk)
                .cloned()
                .unwrap_or_else(|| qid.to_string())
        };

        let mut applied = Vec::new();
        let mut skipped = Vec::new();
        let mut reconciled_completed_count = 0usize;
        let mut observed_canon_active: HashSet<String> = HashSet::new();
        let mut completed_canon_set: HashSet<String> = HashSet::new();

        for (qid, next_st, ev) in observed_updates {
            let c_qid = canonicalize_qid(qid);
            if next_st == "completed" {
                completed_canon_set.insert(c_qid.clone());
            } else {
                observed_canon_active.insert(c_qid.clone());
            }

            let is_story_once = (story_chain_qids.contains(qid.as_str()) || qid.starts_with("[메인]"))
                && !is_repeatable_qid(qid);
            if let Some((prev_st, manual)) = cur_map.get(qid) {
                if prev_st == next_st {
                    continue;
                }
                // Protect 1-time story quests manually marked completed/excluded; allow repeatable/daily/weekly quests to re-activate on new cycles!
                if is_story_once
                    && *manual
                    && matches!(prev_st.as_str(), "completed" | "excluded")
                    && next_st != "completed"
                {
                    skipped.push(json!({"quest_id": qid, "reason": "1회성 스토리 수동 완료/제외 보호"}));
                    continue;
                }
            }
            let prev_opt = cur_map.get(qid).map(|(s, _)| s.clone());
            let _ = self.conn.execute(
                "INSERT INTO HA_QuestChangeLog(batch_id, profile_id, entity_type, entity_id, before_json, after_json, evidence, source)
                 VALUES(?1, ?2, 'quest', ?3, ?4, ?5, ?6, ?7)",
                params![
                    batch_id,
                    pid,
                    qid,
                    json!({"status": prev_opt}).to_string(),
                    json!({"status": next_st}).to_string(),
                    ev,
                    source,
                ],
            );
            let _ = self.conn.execute(
                "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source, updated_at)
                 VALUES(?1, ?2, ?3, 0, ?4, datetime('now'))",
                params![pid, qid, next_st, source],
            );
            cur_map.insert(qid.clone(), (next_st.clone(), false));
            applied.push(json!({
                "quest_id": qid,
                "before_status": prev_opt,
                "after_status": next_st,
                "evidence": ev,
            }));
        }

        // Propagate `completed` to any legacy/English-duplicate DB rows referring to the same canonical quest!
        if !completed_canon_set.is_empty() {
            let dup_qids: Vec<(String, String)> = cur_map
                .iter()
                .filter_map(|(db_qid, (st, _))| {
                    if st != "completed" && completed_canon_set.contains(&canonicalize_qid(db_qid)) {
                        Some((db_qid.clone(), st.clone()))
                    } else {
                        None
                    }
                })
                .collect();
            for (db_qid, prev_st) in dup_qids {
                let ev = "동일 퀘스트 영문/별칭 중복 항목 완료 동기화";
                let _ = self.conn.execute(
                    "INSERT INTO HA_QuestChangeLog(batch_id, profile_id, entity_type, entity_id, before_json, after_json, evidence, source)
                     VALUES(?1, ?2, 'quest', ?3, ?4, ?5, ?6, ?7)",
                    params![
                        batch_id,
                        pid,
                        db_qid,
                        json!({"status": prev_st}).to_string(),
                        json!({"status": "completed"}).to_string(),
                        ev,
                        source,
                    ],
                );
                let _ = self.conn.execute(
                    "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source, updated_at)
                     VALUES(?1, ?2, 'completed', 0, ?3, datetime('now'))",
                    params![pid, db_qid, source],
                );
                cur_map.insert(db_qid.clone(), ("completed".into(), false));
                reconciled_completed_count += 1;
                applied.push(json!({
                    "quest_id": db_qid,
                    "before_status": prev_st,
                    "after_status": "completed",
                    "evidence": ev,
                }));
            }
        }

        // Reconcile vanished repeatable (daily/weekly/timed) quests on:
        //  (A) Journal Tab 3 (`journal_timed_active`) — authoritative list of active timed quests!
        //  (B) Field Right-Side Tracker (`field_tracker`) when `1 <= observed <= 5` (clear non-overflowed HUD)
        let should_reconcile_vanished_timed = sync_scope == "journal_timed_active"
            || (sync_scope == "field_tracker"
                && !observed_updates.is_empty()
                && observed_updates.len() <= 5);
        if should_reconcile_vanished_timed {
            let vanished_timed: Vec<(String, String)> = cur_map
                .iter()
                .filter_map(|(db_qid, (st, manual))| {
                    if !matches!(st.as_str(), "in_progress" | "pinned" | "satisfied" | "ready_to_turn_in") {
                        return None;
                    }
                    if !is_repeatable_qid(db_qid) {
                        return None;
                    }
                    // On right-side field tracker, respect manually-pinned repeatable entries
                    if sync_scope == "field_tracker" && *manual {
                        return None;
                    }
                    let c_db = canonicalize_qid(db_qid);
                    if observed_canon_active.contains(&c_db) {
                        return None;
                    }
                    Some((db_qid.clone(), st.clone()))
                })
                .collect();

            let ev_reason = if sync_scope == "journal_timed_active" {
                "일지 진행 중 시간제한 탭에 없는 일퀘/주퀘 자동 완료 처리"
            } else {
                "우측 추적기에서 사라진 시간제한(일일/주간) 퀘스트 자동 완료 처리"
            };
            for (db_qid, prev_st) in vanished_timed {
                let _ = self.conn.execute(
                    "INSERT INTO HA_QuestChangeLog(batch_id, profile_id, entity_type, entity_id, before_json, after_json, evidence, source)
                     VALUES(?1, ?2, 'quest', ?3, ?4, ?5, ?6, ?7)",
                    params![
                        batch_id,
                        pid,
                        db_qid,
                        json!({"status": prev_st}).to_string(),
                        json!({"status": "completed"}).to_string(),
                        ev_reason,
                        source,
                    ],
                );
                let _ = self.conn.execute(
                    "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source, updated_at)
                     VALUES(?1, ?2, 'completed', 0, ?3, datetime('now'))",
                    params![pid, db_qid, source],
                );
                cur_map.insert(db_qid.clone(), ("completed".into(), false));
                reconciled_completed_count += 1;
                applied.push(json!({
                    "quest_id": db_qid,
                    "before_status": prev_st,
                    "after_status": "completed",
                    "evidence": ev_reason,
                }));
            }
        }

        // Auto-reconcile ancestor story chain quests (`HA_QuestPrerequisite` / `raw_chains` DAG)
        // when any descendant story quest is observed active or completed during F5 scan!
        {
            let status_only: HashMap<String, String> = cur_map
                .iter()
                .map(|(k, (st, _))| (canonicalize_qid(k), st.clone()))
                .collect();
            let passed_ancestors = self.compute_passed_predecessors(&status_only);
            if !passed_ancestors.is_empty() {
                let stale_ancestors: Vec<(String, String)> = cur_map
                    .iter()
                    .filter_map(|(db_qid, (st, _))| {
                        let c_qid = canonicalize_qid(db_qid);
                        if matches!(
                            st.as_str(),
                            "in_progress" | "pinned" | "satisfied" | "ready_to_turn_in"
                        ) && passed_ancestors.contains(&c_qid)
                            && !observed_canon_active.contains(&c_qid)
                        {
                            Some((db_qid.clone(), st.clone()))
                        } else {
                            None
                        }
                    })
                    .collect();
                let anc_ev = "후속 스토리 의뢰 진행 확인으로 선행 스토리 체인 자동 완료 처리";
                for (db_qid, prev_st) in stale_ancestors {
                    let _ = self.conn.execute(
                        "INSERT INTO HA_QuestChangeLog(batch_id, profile_id, entity_type, entity_id, before_json, after_json, evidence, source)
                         VALUES(?1, ?2, 'quest', ?3, ?4, '{\"status\":\"completed\"}', ?5, ?6)",
                        params![
                            batch_id,
                            pid,
                            db_qid,
                            json!({"status": prev_st}).to_string(),
                            anc_ev,
                            source,
                        ],
                    );
                    let _ = self.conn.execute(
                        "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source, updated_at)
                         VALUES(?1, ?2, 'completed', 0, ?3, datetime('now'))",
                        params![pid, db_qid, source],
                    );
                    cur_map.insert(db_qid.clone(), ("completed".into(), false));
                    reconciled_completed_count += 1;
                    applied.push(json!({
                        "quest_id": db_qid,
                        "before_status": prev_st,
                        "after_status": "completed",
                        "evidence": anc_ev,
                    }));
                }
            }
        }

        if !applied.is_empty() {
            for entry in &applied {
                if entry.get("after_status").and_then(Value::as_str) == Some("completed")
                    && entry.get("before_status").and_then(Value::as_str) != Some("completed")
                {
                    if let Some(qid) = entry.get("quest_id").and_then(Value::as_str) {
                        self.mark_quest_items_stash_stale(qid, "quest_completed");
                    }
                }
            }
            self.bump_revision();
        }
        Ok(json!({
            "ok": true,
            "batch_id": batch_id,
            "applied_count": applied.len(),
            "reconciled_completed_count": reconciled_completed_count,
            "applied": applied,
            "skipped": skipped,
        }))
    }

    pub fn reset_quests_logged(&self, body: &Value) -> Value {
        self.ensure_extra_logistics_schema();
        let pid = self.active_profile().profile_id;
        let batch_id = format!(
            "qreset_{pid}_{}",
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|d| d.as_millis())
                .unwrap_or(0)
        );

        if let Some(arr) = body.get("quest_keys").and_then(Value::as_array) {
            let mut reset_keys: Vec<String> = Vec::new();
            let mut deleted_count = 0usize;
            for item in arr {
                let Some(qk) = item.as_str().map(str::trim).filter(|s| !s.is_empty()) else {
                    continue;
                };
                if reset_keys.iter().any(|x| x == qk) {
                    continue;
                }
                reset_keys.push(qk.to_string());
                let prev: Option<String> = self
                    .conn
                    .query_row(
                        "SELECT status FROM HA_UserQuestProgress WHERE profile_id=?1 AND quest_id=?2",
                        params![pid, qk],
                        |r| r.get(0),
                    )
                    .optional()
                    .ok()
                    .flatten();
                if prev.is_some() {
                    let _ = self.conn.execute(
                        "INSERT INTO HA_QuestChangeLog(batch_id, profile_id, entity_type, entity_id, before_json, after_json, source)
                         VALUES(?1, ?2, 'quest', ?3, ?4, '{\"status\":null}', 'reset')",
                        params![batch_id, pid, qk, json!({"status": prev}).to_string()],
                    );
                    let _ = self.conn.execute(
                        "DELETE FROM HA_UserQuestProgress WHERE profile_id=?1 AND quest_id=?2",
                        params![pid, qk],
                    );
                    deleted_count += 1;
                }
            }
            if deleted_count > 0 {
                self.bump_revision();
            }
            return json!({
                "ok": true,
                "batch_id": batch_id,
                "reset_keys": reset_keys,
                "reset_count": deleted_count,
                "message": format!("선택 의뢰 {}건 상태 초기화 완료 (되돌리기 가능)", deleted_count),
            });
        }

        if let Some(qk) = body.get("quest_key").and_then(Value::as_str).filter(|s| !s.is_empty()) {
            let prev: Option<String> = self
                .conn
                .query_row(
                    "SELECT status FROM HA_UserQuestProgress WHERE profile_id=?1 AND quest_id=?2",
                    params![pid, qk],
                    |r| r.get(0),
                )
                .optional()
                .ok()
                .flatten();
            if prev.is_some() {
                let _ = self.conn.execute(
                    "INSERT INTO HA_QuestChangeLog(batch_id, profile_id, entity_type, entity_id, before_json, after_json, source)
                     VALUES(?1, ?2, 'quest', ?3, ?4, '{\"status\":null}', 'reset')",
                    params![batch_id, pid, qk, json!({"status": prev}).to_string()],
                );
                let _ = self.conn.execute(
                    "DELETE FROM HA_UserQuestProgress WHERE profile_id=?1 AND quest_id=?2",
                    params![pid, qk],
                );
                self.bump_revision();
            }
            return json!({"ok": true, "batch_id": batch_id, "reset": qk, "reset_count": usize::from(prev.is_some())});
        }

        let cad = body.get("cadence").and_then(Value::as_str).unwrap_or("daily");
        // Build set of daily/weekly quest IDs from both prefix AND `map_guides.json` cadence!
        let mut target_repeatables: HashSet<String> = HashSet::new();
        if let Some(pins) = self
            .bundle
            .map_guides
            .get("quest_map_pins")
            .and_then(Value::as_array)
        {
            for p in pins {
                let qid = p.get("quest_id").and_then(Value::as_str).unwrap_or("");
                let pcad = p.get("cadence").and_then(Value::as_str).unwrap_or("");
                if cad == "daily" && (qid.starts_with("[일간]") || pcad == "일간") {
                    target_repeatables.insert(qid.to_string());
                } else if cad != "daily"
                    && (qid.starts_with("[주간]")
                        || qid.starts_with("[월간]")
                        || pcad == "주간"
                        || pcad == "월간")
                {
                    target_repeatables.insert(qid.to_string());
                }
            }
        }

        let mut existing_rows: Vec<(String, String)> = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT quest_id, status FROM HA_UserQuestProgress WHERE profile_id=?1",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
            }) {
                for (qid, st) in rows.flatten() {
                    let match_prefix = if cad == "daily" {
                        qid.starts_with("[일간]") || target_repeatables.contains(&qid)
                    } else {
                        qid.starts_with("[주간]")
                            || qid.starts_with("[월간]")
                            || target_repeatables.contains(&qid)
                    };
                    if match_prefix {
                        existing_rows.push((qid, st));
                    }
                }
            }
        }

        for (qid, prev_st) in &existing_rows {
            let _ = self.conn.execute(
                "INSERT INTO HA_QuestChangeLog(batch_id, profile_id, entity_type, entity_id, before_json, after_json, source)
                 VALUES(?1, ?2, 'quest', ?3, ?4, '{\"status\":null}', 'reset_cadence')",
                params![batch_id, pid, qid, json!({"status": prev_st}).to_string()],
            );
            let _ = self.conn.execute(
                "DELETE FROM HA_UserQuestProgress WHERE profile_id=?1 AND quest_id=?2",
                params![pid, qid],
            );
        }
        if !existing_rows.is_empty() {
            self.bump_revision();
        }
        json!({
            "ok": true,
            "batch_id": batch_id,
            "reset_cadence": cad,
            "reset_count": existing_rows.len(),
            "message": format!("반복 퀘스트 {}건 초기화 완료 (되돌리기 가능)", existing_rows.len()),
        })
    }

    pub fn undo_quest_changes(&self) -> Result<Value, String> {
        self.ensure_extra_logistics_schema();
        let pid = self.active_profile().profile_id;
        let latest_batch: Option<String> = self
            .conn
            .query_row(
                "SELECT batch_id FROM HA_QuestChangeLog WHERE profile_id=?1 AND reverted=0 ORDER BY change_id DESC LIMIT 1",
                params![pid],
                |r| r.get(0),
            )
            .optional()
            .ok()
            .flatten();
        let Some(bid) = latest_batch else {
            return Err("되돌릴 최근 퀘스트 변경/동기화 이력이 없습니다.".into());
        };
        let mut rows: Vec<(String, String)> = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT entity_id, before_json FROM HA_QuestChangeLog WHERE batch_id=?1 AND profile_id=?2 AND reverted=0 ORDER BY change_id DESC",
        ) {
            if let Ok(iter) = stmt.query_map(params![bid, pid], |r| Ok((r.get(0)?, r.get(1)?))) {
                rows.extend(iter.flatten());
            }
        }
        for (qid, bj) in &rows {
            let prev_st = serde_json::from_str::<Value>(bj)
                .ok()
                .and_then(|v| v.get("status").and_then(Value::as_str).map(String::from));
            if let Some(st) = prev_st {
                let _ = self.conn.execute(
                    "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source, updated_at)
                     VALUES(?1, ?2, ?3, 1, 'undo', datetime('now'))",
                    params![pid, qid, st],
                );
            } else {
                let _ = self.conn.execute(
                    "DELETE FROM HA_UserQuestProgress WHERE profile_id=?1 AND quest_id=?2",
                    params![pid, qid],
                );
            }
        }
        let _ = self.conn.execute(
            "UPDATE HA_QuestChangeLog SET reverted=1 WHERE batch_id=?1 AND profile_id=?2",
            params![bid, pid],
        );
        self.bump_revision();
        Ok(json!({
            "ok": true,
            "batch_id": bid,
            "reverted_count": rows.len(),
            "message": format!("직전 퀘스트 변경 {}건을 되돌렸습니다.", rows.len()),
        }))
    }

    // -------------------------------------------------------------------------
    // 2. Real Stash Cleanup Calculator (`/api/stash/cleanup`)
    // -------------------------------------------------------------------------
    #[allow(clippy::too_many_arguments)]
    pub fn build_stash_cleanup_json(
        &self,
        cap_override: Option<i64>,
        obs_override: Option<i64>,
        tgt_override: Option<i64>,
        protect_future_opt: Option<bool>,
        protect_high_opt: Option<bool>,
        use_footprint_opt: Option<bool>,
        full_stacks_opt: Option<bool>,
    ) -> Value {
        let pid = self.active_profile().profile_id;
        let cap = cap_override
            .unwrap_or_else(|| {
                self.get_setting(&format!("stash.capacity.p{pid}.v2"), "114")
                    .parse::<i64>()
                    .unwrap_or(114)
            })
            .max(1);
        let bag_cap = self
            .get_setting(&format!("bag.capacity.p{pid}.v1"), "18")
            .parse::<i64>()
            .unwrap_or(18)
            .max(4);
        let tgt = tgt_override
            .unwrap_or_else(|| {
                self.get_setting(&format!("stash.target_free.p{pid}.v2"), "15")
                    .parse::<i64>()
                    .unwrap_or(15)
            })
            .max(0);
        let protect_future = protect_future_opt.unwrap_or(true);
        let protect_high = protect_high_opt.unwrap_or(true);
        let use_footprint = use_footprint_opt.unwrap_or(true);
        let full_stacks_only = full_stacks_opt.unwrap_or(false);
        let protect_prof = self.get_setting("overlay.protect_prof_mats.v1", "1") != "0";

        let ui_lang = self.ui_language();
        let evals = self.evaluate_all_items();
        let mut reg_used_slots = 0i64;
        let mut candidates_raw: Vec<(i64, Value)> = Vec::new();
        let mut protected_list: Vec<Value> = Vec::new();

        for it in &self.cached_items {
            let Some(ev) = evals.get(&it.id) else { continue };
            let stash_q = ev.stash_qty.unwrap_or(0);
            if stash_q <= 0 {
                continue;
            }
            let disp_name = it.name_for_lang(&ui_lang);
            let loc_ev = self.localize_evaluation_quests(ev, &ui_lang);
            let (_, head_loc, _) =
                crate::recommend::localize_hover_verdict(&loc_ev, disp_name, &ui_lang);
            let stack_max = it.stack.max(1);
            let cell_fp = if use_footprint
                && matches!(it.category.as_str(), "Weapons" | "Armor" | "Bags")
            {
                2i64
            } else {
                1i64
            };
            let stacks_now = (stash_q + stack_max - 1) / stack_max;
            reg_used_slots += stacks_now * cell_fp;

            // Compute strictly protected quantity (including declarative 5-group disposal exclusions & unverified 0-price guard)
            let is_key_or_rec = matches!(it.category.as_str(), "Keys" | "Recipes" | "Maps");
            let zero_price_unverified = ev.unit_price <= 0;
            if ev.locked
                || ev.disposal_excluded
                || zero_price_unverified
                || ev.active_quest_unknown
                || is_key_or_rec
                || ev.is_cosmetic_needed
                || (protect_prof && ev.is_profession_needed)
                || (protect_high && ev.tier == "valuable")
            {
                let prot_reason = if ev.locked || ev.active_quest_unknown || ev.is_cosmetic_needed || (protect_prof && ev.is_profession_needed) {
                    if ui_lang == "ko" { ev.headline.clone() } else { head_loc }
                } else if ev.disposal_excluded && !ev.disposal_exclude_reason.is_empty() {
                    ev.disposal_exclude_reason.clone()
                } else if zero_price_unverified {
                    match ui_lang.as_str() {
                        "en" => "Unverified base price (excluded from disposal)".to_string(),
                        "zh" => "基准价格未确认（暂缓清理）".to_string(),
                        "ja" => "基準価格未確認（処分保留）".to_string(),
                        _ => "기준가 미확인 (처분 보류)".to_string(),
                    }
                } else if ui_lang == "ko" {
                    ev.headline.clone()
                } else {
                    head_loc
                };
                protected_list.push(json!({
                    "item_id": it.id,
                    "name": disp_name,
                    "name_ko": disp_name,
                    "stash_qty": stash_q,
                    "reason": prot_reason,
                }));
                continue;
            }

            let mut keep_min = ev.active_quest_required.max(ev.personal_target.unwrap_or(0));
            if protect_future {
                keep_min = keep_min.max(ev.active_quest_required + ev.future_quest_required);
            }
            let keep_stacks = if keep_min <= 0 {
                0
            } else {
                (keep_min + stack_max - 1) / stack_max
            };
            let keep_ceil_qty = keep_stacks * stack_max;
            if stash_q <= keep_ceil_qty {
                continue;
            }
            let mut dispose_qty = stash_q - keep_ceil_qty;
            if full_stacks_only {
                let full_cnt = dispose_qty / stack_max;
                if full_cnt <= 0 {
                    continue;
                }
                dispose_qty = full_cnt * stack_max;
            }
            let keep_after = stash_q - dispose_qty;
            let stacks_after = if keep_after <= 0 {
                0
            } else {
                (keep_after + stack_max - 1) / stack_max
            };
            let freed_slots = ((stacks_now - stacks_after) * cell_fp).max(0);
            if freed_slots <= 0 {
                continue;
            }

            let est_val = dispose_qty.saturating_mul(ev.unit_price);
            let slot_val = (ev.unit_price.saturating_mul(stack_max)) / cell_fp.max(1);
            let reason = if keep_after > 0 {
                match ui_lang.as_str() {
                    "en" => format!("Keep {keep_after} required, clear {freed_slots} surplus slot(s)"),
                    "zh" => format!("保留所需 {keep_after}个，清理超出 {freed_slots}格"),
                    "ja" => format!("必要分 {keep_after}個を保持し、超過 {freed_slots}枠を整理"),
                    _ => format!("필요분 {keep_after}개 보존 후 초과 {freed_slots}칸 정리"),
                }
            } else {
                match ui_lang.as_str() {
                    "en" => "No active/future quest or lock (lowest value-per-slot first)".into(),
                    "zh" => "无当前·后续任务及锁定关联（按单格价值从低到高安全清理）".into(),
                    "ja" => "進行・今後依頼および保護対象外（1枠価値の低い順に安全処分）".into(),
                    _ => "진행·미래 의뢰 및 보호 연결 없음 (칸당 가치 순 안전 처분)".into(),
                }
            };
            candidates_raw.push((
                slot_val,
                json!({
                    "item_id": it.id,
                    "name": disp_name,
                    "name_ko": disp_name,
                    "dispose_qty": dispose_qty,
                    "remove_qty": dispose_qty,
                    "keep_qty": keep_after,
                    "keep_after_qty": keep_after,
                    "slots_freed": freed_slots,
                    "freed_slots": freed_slots,
                    "unit_price": ev.unit_price,
                    "est_value": est_val,
                    "est_value_formatted": self.spec.format_currency_lang(est_val, &ui_lang),
                    "reason": reason,
                }),
            ));
        }

        // Lowest value-per-slot first so player loses minimum value per freed slot!
        candidates_raw.sort_by_key(|(sv, _)| *sv);
        let all_candidates: Vec<Value> = candidates_raw.into_iter().map(|(_, v)| v).collect();

        let eff_used = obs_override.filter(|&v| v >= 0).unwrap_or(reg_used_slots);
        let cur_free = (cap - eff_used).max(0);
        let to_free = (tgt - cur_free).max(0);

        let mut acc_freed = 0i64;
        let mut recommended = Vec::new();
        if to_free > 0 {
            for cand in &all_candidates {
                recommended.push(cand.clone());
                acc_freed += cand.get("slots_freed").and_then(Value::as_i64).unwrap_or(1);
                if acc_freed >= to_free {
                    break;
                }
            }
        }

        let cleanup_note = match ui_lang.as_str() {
            "en" => format!("Stash ~{reg_used_slots}/{cap} slots used · {cur_free} free (target {tgt})"),
            "zh" => format!("已登记仓库约占用 {reg_used_slots}/{cap}格 · 空闲 {cur_free}格（目标 {tgt}格）"),
            "ja" => format!("登録倉庫 約 {reg_used_slots}/{cap}枠使用 · 空き {cur_free}枠（目標 {tgt}枠）"),
            _ => format!("등록 창고 약 {reg_used_slots}/{cap}칸 사용 · 여유 {cur_free}칸 (목표 {tgt}칸)"),
        };

        json!({
            "capacity": cap,
            "bag_capacity": bag_cap,
            "registered_used_slots": reg_used_slots,
            "effective_used_slots": eff_used,
            "target_free_slots": tgt,
            "current_free_slots": cur_free,
            "slots_to_free": to_free,
            "protect_future_quests": protect_future,
            "protect_high_value": protect_high,
            "use_real_footprint": use_footprint,
            "full_stacks_only": full_stacks_only,
            "recommended": recommended,
            "all_candidates": all_candidates,
            "protected_items": protected_list,
            "note": cleanup_note,
        })
    }

    // -------------------------------------------------------------------------
    // 3. Post-Raid Triage, Deposit, Settlement & Raid P&L Analytics
    // -------------------------------------------------------------------------
    pub fn build_triage_json(&self) -> Value {
        let ui_lang = self.ui_language();
        let pid = self.active_profile().profile_id;
        let evals = self.evaluate_all_items();
        let mut turn_in = Vec::new();
        let mut keep_stash = Vec::new();
        let mut safe_sell = Vec::new();
        let mut verify_needed = Vec::new();
        let mut est_sell_total = 0i64;
        let mut total_bag_items = 0usize;
        let mut bag_total_units = 0i64;
        let mut safe_pocket_total_units = 0i64;
        let mut sig_hash: u64 = 0xcbf29ce484222325 ^ (pid as u64);

        let mk_entry = |it: &crate::store::CatalogItem,
                        ev: &crate::recommend::ItemEvaluation,
                        qty: i64,
                        keep_q: i64,
                        sell_q: i64,
                        reason_override: Option<String>|
         -> Value {
            let est = qty.saturating_mul(ev.unit_price);
            let nm = it.name_for_lang(&ui_lang);
            let loc_ev = self.localize_evaluation_quests(ev, &ui_lang);
            let (_, head_loc, det_loc) =
                crate::recommend::localize_hover_verdict(&loc_ev, nm, &ui_lang);
            json!({
                "item_id": it.id,
                "name": nm,
                "ko": nm,
                "name_ko": nm,
                "bag_qty": qty,
                "qty": qty,
                "keep_qty": keep_q,
                "sellable_qty": sell_q,
                "safe_dispose_qty": sell_q,
                "stash_qty": ev.stash_qty.unwrap_or(0),
                "safe_pocket_qty": ev.safe_pocket_qty,
                "protected_qty": ev.protected_qty,
                "unit_price": ev.unit_price,
                "est_value": est,
                "est_value_formatted": self.spec.format_currency_lang(est, &ui_lang),
                "best_trader": if ev.best_trader.is_empty() { Value::Null } else { Value::String(ev.best_trader.clone()) },
                "headline": if ui_lang == "ko" { ev.headline.clone() } else { head_loc },
                "reason": reason_override.unwrap_or_else(|| if ui_lang == "ko" { ev.action_label.clone() } else { det_loc }),
                "color_hex": ev.color_hex,
            })
        };

        let mut total_bag_value: i64 = 0;
        let mut safe_pocket_preserved_value: i64 = 0;
        let mut safe_pocket_preserved_items: Vec<Value> = Vec::new();
        let mut at_risk_quest_items: Vec<Value> = Vec::new();
        let mut move_to_sp_cands: Vec<(i64, Value)> = Vec::new();
        let mut newly_satisfied_quests: Vec<Value> = Vec::new();
        let mut quests_still_completed_if_died: Vec<Value> = Vec::new();
        let mut seen_sat_q: HashSet<String> = HashSet::new();
        let mut seen_die_q: HashSet<String> = HashSet::new();

        for it in &self.cached_items {
            let Some(ev) = evals.get(&it.id) else { continue };
            let nm = it.name_for_lang(&ui_lang);
            if ev.safe_pocket_qty > 0 {
                safe_pocket_total_units += ev.safe_pocket_qty;
                let sp_val = ev.safe_pocket_qty.saturating_mul(ev.unit_price);
                safe_pocket_preserved_value += sp_val;
                safe_pocket_preserved_items.push(json!({
                    "item_id": it.id,
                    "name": nm,
                    "name_ko": nm,
                    "qty": ev.safe_pocket_qty,
                    "est_value": sp_val,
                    "est_value_formatted": self.spec.format_currency_lang(sp_val, &ui_lang),
                }));
            }
            let bag = ev.bag_qty.unwrap_or(0);
            let stash_plus_sp = ev.stash_qty.unwrap_or(0) + ev.safe_pocket_qty;
            if ev.active_quest_required > 0 {
                for aq in &ev.active_quests {
                    let qkey = format!("{}:{}", aq.quest_id, it.id);
                    let q_title_loc = if ui_lang == "ko" {
                        aq.title_ko.clone()
                    } else {
                        self.quest_title_for_id_and_lang(&aq.quest_id, &ui_lang)
                    };
                    if stash_plus_sp >= aq.remaining_need {
                        if seen_die_q.insert(qkey.clone()) {
                            quests_still_completed_if_died.push(json!({
                                "quest_id": aq.quest_id,
                                "title": q_title_loc,
                                "title_ko": q_title_loc,
                                "item_id": it.id,
                                "item_name": nm,
                                "item_name_ko": nm,
                                "secured_qty": stash_plus_sp,
                                "required_qty": aq.remaining_need,
                            }));
                        }
                    } else if stash_plus_sp + bag >= aq.remaining_need && bag > 0 {
                        if seen_sat_q.insert(qkey) {
                            newly_satisfied_quests.push(json!({
                                "quest_id": aq.quest_id,
                                "title": q_title_loc,
                                "title_ko": q_title_loc,
                                "item_id": it.id,
                                "item_name": nm,
                                "item_name_ko": nm,
                                "bag_contrib": bag,
                                "required_qty": aq.remaining_need,
                            }));
                        }
                    }
                }
            }
            if bag <= 0 {
                continue;
            }
            total_bag_items += 1;
            bag_total_units += bag;
            let bag_val = bag.saturating_mul(ev.unit_price);
            total_bag_value += bag_val;

            let is_quest_risk = ev.active_quest_required > 0 || ev.future_quest_required > 0;
            if is_quest_risk || ev.locked {
                let risk_reason = if ev.active_quest_required > 0 {
                    match ui_lang.as_str() {
                        "en" => format!("Active quest need ({bag} in bag at risk on death)"),
                        "zh" => format!("当前任务所需（背包 {bag}个阵亡将损失）"),
                        "ja" => format!("進行中依頼の必要分（バッグ {bag}個死亡時喪失リスク）"),
                        _ => format!("진행 의뢰 필요분 (가방 {}개 사망 시 손실 위험)", bag),
                    }
                } else if ev.future_quest_required > 0 {
                    match ui_lang.as_str() {
                        "en" => format!("Future quest need ({bag} in bag)"),
                        "zh" => format!("后续任务所需（背包 {bag}个）"),
                        "ja" => format!("今後依頼の必要分（バッグ {bag}個）"),
                        _ => format!("미래 의뢰 필요분 (가방 {}개)", bag),
                    }
                } else {
                    match ui_lang.as_str() {
                        "en" => format!("Locked protected item ({bag} in bag)"),
                        "zh" => format!("个人锁定保护物品（背包 {bag}个）"),
                        "ja" => format!("個人ロック保護品目（バッグ {bag}個）"),
                        _ => format!("개인 보호 잠금 품목 (가방 {}개)", bag),
                    }
                };
                at_risk_quest_items.push(json!({
                    "item_id": it.id,
                    "name": nm,
                    "name_ko": nm,
                    "bag_qty": bag,
                    "unit_price": ev.unit_price,
                    "est_value": bag_val,
                    "est_value_formatted": self.spec.format_currency_lang(bag_val, &ui_lang),
                    "is_active_quest": ev.active_quest_required > 0,
                    "reason_ko": risk_reason,
                }));
            }
            if self.spec.rules.has_safe_pocket
                && self.spec.rules.death_safe_pocket_behavior != "keep_all"
            {
                let mut score: i64 = ev.unit_price.max(0);
                let mut protects_q = false;
                let up_fmt = self.spec.format_currency_lang(ev.unit_price, &ui_lang);
                let mut sp_reason = match ui_lang.as_str() {
                    "en" => format!("Protect {up_fmt} unit value"),
                    "zh" => format!("保护单价 {up_fmt}"),
                    "ja" => format!("単価 {up_fmt} 保護"),
                    _ => format!("단가 {up_fmt} 보호"),
                };
                if ev.active_quest_required > 0 && stash_plus_sp < ev.active_quest_required {
                    score += 1_000_000;
                    protects_q = true;
                    let save_n = bag.min(ev.active_quest_required - stash_plus_sp);
                    sp_reason = if stash_plus_sp + bag >= ev.active_quest_required {
                        match ui_lang.as_str() {
                            "en" => "Move to Safe Pocket to keep active quest satisfied even on death".into(),
                            "zh" => "移入保险箱后即使阵亡也能保持当前任务已集齐".into(),
                            "ja" => "金庫へ移せば死亡時も現在の依頼達成を維持".into(),
                            _ => "금고 이동 시 사망해도 현재 의뢰 충족 유지".into(),
                        }
                    } else {
                        match ui_lang.as_str() {
                            "en" => format!("Protect active quest shortage (prevents losing {save_n} on death)"),
                            "zh" => format!("保护当前任务缺口（防止阵亡损失 {save_n}个）"),
                            "ja" => format!("進行依頼の不足分保護（死亡時 {save_n}個喪失を防止）"),
                            _ => format!("진행 의뢰 부족분 보호 (사망 시 {save_n}개 손실 차단)"),
                        }
                    };
                } else if ev.locked || ev.personal_target.unwrap_or(0) > 0 {
                    score += 100_000;
                    sp_reason = match ui_lang.as_str() {
                        "en" => "Prevent losing personal target / locked item on death".into(),
                        "zh" => "防止个人目标/锁定物品阵亡损失".into(),
                        "ja" => "個人目標・ロック品目の死亡喪失防止".into(),
                        _ => "개인 목표/잠금 품목 사망 손실 방지".into(),
                    };
                } else if ev.future_quest_required > 0 {
                    score += 50_000;
                    sp_reason = match ui_lang.as_str() {
                        "en" => "Pre-protect future story quest material".into(),
                        "zh" => "提前保护后续主线任务材料".into(),
                        "ja" => "今後ストーリー依頼素材を事前保護".into(),
                        _ => "미래 스토리 의뢰 재료 사전 보호".into(),
                    };
                } else if ev.is_cosmetic_needed {
                    score += 35_000;
                    sp_reason = match ui_lang.as_str() {
                        "en" => "Prevent losing cosmetic / skin crafting material".into(),
                        "zh" => "防止外观（皮肤）制作材料阵亡损失".into(),
                        "ja" => "外見（スキン）解放素材の死亡喪失防止".into(),
                        _ => "외형(스킨) 해금 재료 사망 손실 방지".into(),
                    };
                }
                if score > 0 {
                    move_to_sp_cands.push((
                        score,
                        json!({
                            "item_id": it.id,
                            "name": nm,
                            "name_ko": nm,
                            "bag_qty": bag,
                            "unit_price": ev.unit_price,
                            "stack_value": bag_val,
                            "stack_value_formatted": self.spec.format_currency_lang(bag_val, &ui_lang),
                            "protects_quest": protects_q,
                            "reason_ko": sp_reason,
                        }),
                    ));
                }
            }
            for b in it.id.as_bytes() {
                sig_hash ^= *b as u64;
                sig_hash = sig_hash.wrapping_mul(0x100000001b3);
            }
            for n in [
                bag as u64,
                ev.stash_qty.unwrap_or(-1) as u64,
                ev.safe_pocket_qty as u64,
                ev.protected_qty as u64,
                ev.unit_price as u64,
            ] {
                sig_hash ^= n;
                sig_hash = sig_hash.wrapping_mul(0x100000001b3);
            }

            if ev.active_quest_unknown {
                let unk_rsn = match ui_lang.as_str() {
                    "en" => "Stash stock / quest qty unverified · Do not sell".into(),
                    "zh" => "仓库库存/任务需求数量未确认 · 禁止出售".into(),
                    "ja" => "倉庫在庫・依頼数量未確認 · 売却禁止".into(),
                    _ => "창고 재고/의뢰 수량 미확인 · 매각 금지".into(),
                };
                verify_needed.push(mk_entry(it, ev, bag, bag, 0, Some(unk_rsn)));
                continue;
            }

            let protect_prof_triage = self.get_setting("overlay.protect_prof_mats.v1", "1") != "0";
            // If an item has an unverified 0 base price and no explicit retention/exclusion reason,
            // route it to `verify_needed` (0 sellable, 0 revenue) so it is never auto-sold or priced at 0!
            if ev.unit_price <= 0
                && !ev.disposal_excluded
                && !ev.locked
                && ev.active_quest_required == 0
                && ev.future_quest_required == 0
                && ev.personal_target.unwrap_or(0) <= 0
                && !ev.is_cosmetic_needed
                && !(protect_prof_triage && ev.is_profession_needed)
            {
                let zero_rsn = match ui_lang.as_str() {
                    "en" => "Base price unverified (0) · Check before selling".into(),
                    "zh" => "基准价格未确认(0) · 出售前请核对".into(),
                    "ja" => "基準価格未確認(0) · 売却前に要確認".into(),
                    _ => "기준가/시세 미확인(0) · 매각 전 확인 필요".into(),
                };
                verify_needed.push(mk_entry(it, ev, bag, bag, 0, Some(zero_rsn)));
                continue;
            }

            // Unified 5-group + lock + quest + cosmetic + profession automatic disposal calculation:
            let sell_q = ev.auto_sellable_bag_qty(bag, protect_prof_triage);
            let keep_q = bag - sell_q;

            if keep_q > 0 {
                if ev.active_quest_required > 0 {
                    let ti_rsn = match ui_lang.as_str() {
                        "en" => format!("Active quest need (turn in / secure {keep_q})"),
                        "zh" => format!("当前任务所需（上交/保留 {keep_q}个）"),
                        "ja" => format!("進行中依頼の必要分（{keep_q}個確保・納品）"),
                        _ => format!("진행 중 의뢰 필요분 ({keep_q}개 확보/제출)"),
                    };
                    turn_in.push(mk_entry(it, ev, keep_q, keep_q, 0, Some(ti_rsn)));
                } else {
                    let keep_reason = if ev.locked {
                        match ui_lang.as_str() {
                            "en" => "Locked · Store in Stash".to_string(),
                            "zh" => "个人锁定保护 · 存入仓库".to_string(),
                            "ja" => "個人ロック保護 · 倉庫保管".to_string(),
                            _ => "개인 잠금 보호 · 창고 보관".to_string(),
                        }
                    } else if ev.personal_target.unwrap_or(0) > 0 {
                        let pt_n = ev.personal_target.unwrap_or(0);
                        match ui_lang.as_str() {
                            "en" => format!("Personal target ({pt_n}) · Store in Stash"),
                            "zh" => format!("个人目标 {pt_n}个保护 · 存入仓库"),
                            "ja" => format!("個人目標 {pt_n}個保護 · 倉庫保管"),
                            _ => format!("개인 목표 {pt_n}개 보호 · 창고 보관"),
                        }
                    } else if ev.future_quest_required > 0 {
                        match ui_lang.as_str() {
                            "en" => format!("Future story quest ({keep_q} to store)"),
                            "zh" => format!("后续主线任务备用（保留 {keep_q}个）"),
                            "ja" => format!("今後ストーリー依頼用（{keep_q}個保管）"),
                            _ => format!("미래 스토리 의뢰 대비 ({keep_q}개 보관)"),
                        }
                    } else if ev.is_cosmetic_needed {
                        if ui_lang == "ko" {
                            ev.cosmetic_note.clone()
                        } else {
                            match ui_lang.as_str() {
                                "zh" => "外观（皮肤）制作材料 · 存入仓库".into(),
                                "ja" => "外見（スキン）製作素材 · 倉庫保管".into(),
                                _ => "Cosmetic / skin crafting material · Store in Stash".into(),
                            }
                        }
                    } else if ev.is_profession_needed {
                        if ui_lang == "ko" {
                            ev.profession_note.clone()
                        } else {
                            match ui_lang.as_str() {
                                "zh" => "装备职业制作材料 · 存入仓库".into(),
                                "ja" => "装備中職業の製作素材 · 倉庫保管".into(),
                                _ => "Equipped profession material · Store in Stash".into(),
                            }
                        }
                    } else if ev.disposal_excluded {
                        if !ev.disposal_exclude_reason.trim().is_empty()
                            && (ui_lang == "ko"
                                || !ev
                                    .disposal_exclude_reason
                                    .chars()
                                    .any(|c| ('\u{AC00}'..='\u{D7A3}').contains(&c)))
                        {
                            ev.disposal_exclude_reason.clone()
                        } else {
                            match ui_lang.as_str() {
                                "en" => "Auto-protected · Excluded from sale".to_string(),
                                "zh" => "自动保护 · 不计入出售".to_string(),
                                "ja" => "自動保護 · 売却対象外".to_string(),
                                _ => "자동 보호 · 판매 제외".to_string(),
                            }
                        }
                    } else {
                        match ui_lang.as_str() {
                            "en" => "Protected stock · Store in Stash".to_string(),
                            "zh" => "保留保护数量 · 存入仓库".to_string(),
                            "ja" => "保護数量維持 · 倉庫保管".to_string(),
                            _ => "보호 수량 유지 · 창고 보관".to_string(),
                        }
                    };
                    keep_stash.push(mk_entry(it, ev, keep_q, keep_q, 0, Some(keep_reason)));
                }
            }

            if sell_q > 0 {
                est_sell_total += sell_q.saturating_mul(ev.unit_price.max(0));
                safe_sell.push(mk_entry(it, ev, sell_q, keep_q, sell_q, None));
            }
        }

        let triage_signature = format!(
            "p{pid}:k{total_bag_items}:u{bag_total_units}:sp{safe_pocket_total_units}:s{est_sell_total}:{sig_hash:016x}"
        );
        let sell_fmt = self.spec.format_currency_lang(est_sell_total, &ui_lang);
        let counts = json!({
            "turn_in_ready": turn_in.len(),
            "keep_store": keep_stash.len(),
            "safe_sell": safe_sell.len(),
            "verify_needed": verify_needed.len(),
        });
        let buckets = json!({
            "turn_in_ready": turn_in,
            "keep_store": keep_stash,
            "safe_sell": safe_sell,
            "verify_needed": verify_needed,
        });

        let undo_log_raw = self.get_setting(&format!("stash.raid_undo_log.p{pid}.v1"), "[]");
        let undo_entries: Vec<Value> = serde_json::from_str(&undo_log_raw).unwrap_or_default();
        let last_undoable = undo_entries.last().map(|e| {
            json!({
                "kind": e["kind"],
                "batch_id": e["batch_id"],
                "raid_id": e["raid_id"],
                "settlement_id": e["settlement_id"],
                "outcome": e["outcome"],
            })
        });

        move_to_sp_cands.sort_by(|a, b| b.0.cmp(&a.0));
        let move_to_sp_recs: Vec<Value> = move_to_sp_cands
            .into_iter()
            .take(5)
            .map(|(_, v)| v)
            .collect();
        let bag_loss_on_death = if self.spec.rules.death_safe_pocket_behavior == "keep_all" {
            0
        } else {
            total_bag_value
        };
        let bag_loss_units_on_death = if self.spec.rules.death_safe_pocket_behavior == "keep_all" {
            0
        } else {
            bag_total_units
        };
        let scenario_forecast = json!({
            "death_bag_policy": self.spec.rules.death_safe_pocket_behavior,
            "has_safe_pocket": self.spec.rules.has_safe_pocket,
            "on_extract": {
                "total_bag_value": total_bag_value,
                "total_bag_value_formatted": self.spec.format_currency_lang(total_bag_value, &ui_lang),
                "newly_satisfied_quests": newly_satisfied_quests,
                "cleared_briefing_goals": newly_satisfied_quests.len(),
            },
            "on_death": {
                "bag_loss_value": bag_loss_on_death,
                "bag_loss_value_formatted": self.spec.format_currency_lang(bag_loss_on_death, &ui_lang),
                "bag_loss_units": bag_loss_units_on_death,
                "at_risk_quest_items": at_risk_quest_items,
                "safe_pocket_preserved_units": safe_pocket_total_units,
                "safe_pocket_preserved_value": safe_pocket_preserved_value,
                "safe_pocket_preserved_value_formatted": self.spec.format_currency_lang(safe_pocket_preserved_value, &ui_lang),
                "safe_pocket_preserved_items": safe_pocket_preserved_items,
                "quests_still_completed_if_died": quests_still_completed_if_died,
            },
            "move_to_safe_pocket_recommendations": move_to_sp_recs,
        });

        json!({
            "profile_id": pid,
            "triage_signature": triage_signature,
            "has_bag_items": total_bag_items > 0,
            "total_bag_kinds": total_bag_items,
            "bag_item_types": total_bag_items,
            "bag_total_units": bag_total_units,
            "safe_pocket_total_units": safe_pocket_total_units,
            "can_undo_raid": !undo_entries.is_empty(),
            "undoable_raid_count": undo_entries.len(),
            "last_undoable_settlement": last_undoable,
            "scenario_forecast": scenario_forecast,
            "counts": counts,
            "buckets": buckets,
            "turn_in": turn_in,
            "keep_stash": keep_stash,
            "safe_sell": safe_sell,
            "verify_needed": verify_needed,
            "est_sell_total": est_sell_total,
            "est_sell_formatted": sell_fmt,
            "safe_sell_total_value": est_sell_total,
            "safe_sell_total_formatted": sell_fmt,
        })
    }

    pub fn deposit_triage_to_stash_checked(
        &mut self,
        body: &Value,
    ) -> Result<Value, ApiMutationError> {
        let pid = self.validate_mutation_context(body)?;
        if let Some(exp_sig) = body
            .get("expected_triage_signature")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            let cur_tr = self.build_triage_json();
            if cur_tr["triage_signature"].as_str() != Some(exp_sig) {
                return Err(ApiMutationError::Conflict(
                    "가방 전리품 상태가 변경되었습니다. 최신 정산 목록을 확인하세요.".into(),
                ));
            }
        }
        let only_keep = body
            .get("only_keep_buckets")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let filter_ids: Option<HashSet<String>> = body
            .get("item_ids")
            .and_then(Value::as_array)
            .map(|arr| {
                arr.iter()
                    .filter_map(|v| v.as_str().map(String::from))
                    .collect()
            });
        let evals = self.evaluate_all_items();
        let batch_id = format!(
            "triage_{pid}_{}",
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|d| d.as_millis())
                .unwrap_or(0)
        );
        let tx = self
            .conn
            .transaction()
            .map_err(|e| ApiMutationError::Internal(format!("반출 트랜잭션 시작 실패: {e}")))?;
        let sp_key = format!("stash.safe_pocket.p{pid}.v1");
        let before_sp_json: String = tx
            .query_row("SELECT v FROM settings WHERE k=?1", params![sp_key], |r| r.get(0))
            .optional()
            .map_err(|e| ApiMutationError::Internal(e.to_string()))?
            .unwrap_or_else(|| "{}".into());

        let mut moved = 0usize;
        let mut trusted_deposited_ids: Vec<String> = Vec::new();
        let mut stash_changes: Vec<Value> = Vec::new();
        let protect_prof_triage = tx
            .query_row(
                "SELECT v FROM settings WHERE k='overlay.protect_prof_mats.v1'",
                [],
                |r| r.get::<_, String>(0),
            )
            .optional()
            .map_err(|e| ApiMutationError::Internal(e.to_string()))?
            .as_deref()
            != Some("0");
        let mut bag_changes: Vec<Value> = Vec::new();
        for (iid, ev) in &evals {
            let bag_q = ev.bag_qty.unwrap_or(0);
            if bag_q <= 0 {
                continue;
            }
            if let Some(ref fset) = filter_ids {
                if !fset.contains(iid) {
                    continue;
                }
            }
            let deposit_q = if only_keep && filter_ids.is_none() {
                let sell_q = ev.auto_sellable_bag_qty(bag_q, protect_prof_triage);
                bag_q - sell_q
            } else {
                bag_q
            };
            if deposit_q <= 0 {
                continue;
            }
            let prev_st = ev.stash_qty.unwrap_or(0);
            let next_st = prev_st + deposit_q;
            if matches!(
                ev.stash_confidence,
                crate::recommend::StockConfidence::TrustedRecentSync
                    | crate::recommend::StockConfidence::LiveRecognized
                    | crate::recommend::StockConfidence::Unscanned
            ) {
                trusted_deposited_ids.push(iid.clone());
            }
            let rem_bag = (bag_q - deposit_q).max(0);
            tx.execute(
                "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                 VALUES(?1, ?2, 'stash', ?3, 'triage_deposit', datetime('now'))",
                params![pid, iid, next_st],
            )
            .map_err(|e| ApiMutationError::Internal(format!("창고 반출 실패: {e}")))?;
            tx.execute(
                "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                 VALUES(?1, ?2, 'bag', ?3, 'triage_deposit', datetime('now'))",
                params![pid, iid, rem_bag],
            )
            .map_err(|e| ApiMutationError::Internal(format!("가방 차감 실패: {e}")))?;
            stash_changes.push(json!({"item_id": iid, "before": ev.stash_qty, "after": next_st}));
            bag_changes.push(json!({"item_id": iid, "before": ev.bag_qty, "after": rem_bag}));
            moved += 1;
        }
        if moved > 0 {
            let undo_key = format!("stash.raid_undo_log.p{pid}.v1");
            let cur_log: String = tx
                .query_row("SELECT v FROM settings WHERE k=?1", params![undo_key], |r| r.get(0))
                .optional()
                .map_err(|e| ApiMutationError::Internal(e.to_string()))?
                .unwrap_or_else(|| "[]".into());
            let mut log_arr: Vec<Value> = serde_json::from_str(&cur_log).unwrap_or_default();
            log_arr.push(json!({
                "kind": "triage_deposit",
                "batch_id": batch_id,
                "raid_id": Value::Null,
                "settlement_id": "",
                "outcome": "반출",
                "stash_changes": stash_changes,
                "bag_changes": bag_changes,
                "before_safe_pocket": before_sp_json,
                "after_safe_pocket": before_sp_json,
            }));
            if log_arr.len() > 20 {
                let trim_n = log_arr.len() - 20;
                log_arr.drain(0..trim_n);
            }
            let ser_log = serde_json::to_string(&log_arr)
                .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
            tx.execute(
                "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                params![undo_key, ser_log],
            )
            .map_err(|e| ApiMutationError::Internal(format!("반출 되돌리기 로그 저장 실패: {e}")))?;
        }
        tx.commit()
            .map_err(|e| ApiMutationError::Internal(format!("반출 커밋 실패: {e}")))?;
        if !trusted_deposited_ids.is_empty() {
            self.record_stash_items_synced(pid, &trusted_deposited_ids);
        }
        if moved > 0 {
            self.bump_revision();
        }
        Ok(json!({
            "ok": true,
            "batch": batch_id,
            "deposited_count": moved,
            "db_revision": self.current_db_revision(),
            "triage": self.build_triage_json(),
            "message": format!("가방 전리품 {moved}종을 창고 재고로 일괄 반출했습니다 (원정 정산 되돌리기 지원)."),
        }))
    }

    pub fn deposit_triage_to_stash(&mut self, body: &Value) -> Result<Value, String> {
        self.deposit_triage_to_stash_checked(body)
            .map_err(|e| e.to_string())
    }

    pub fn settle_raid_outcome_checked(
        &mut self,
        body: &Value,
    ) -> Result<Value, ApiMutationError> {
        self.ensure_extra_logistics_schema();
        let pid = self.validate_mutation_context(body)?;
        let raw_outcome = body
            .get("outcome")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim();
        let (survived, canonical_outcome) = match raw_outcome.to_lowercase().as_str() {
            "탈출" | "생환" | "성공" | "extracted" | "escaped" | "survived" => {
                (true, "탈출")
            }
            "사망" | "실패" | "전사" | "died" | "death" | "kia" | "failed" => {
                (false, "사망")
            }
            _ => {
                return Err(ApiMutationError::BadRequest(format!(
                    "유효하지 않은 원정 결과입니다: '{raw_outcome}' ('탈출' 또는 '사망'만 허용)"
                )));
            }
        };

        let settlement_id = body
            .get("settlement_id")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .to_string();
        if !settlement_id.is_empty() {
            let existing: Option<(i64, i64, String)> = self
                .conn
                .query_row(
                    "SELECT id, profile_id, outcome FROM HA_raids WHERE settlement_id=?1 LIMIT 1",
                    params![settlement_id],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
                )
                .optional()
                .map_err(|e| ApiMutationError::Internal(format!("정산 중복 확인 실패: {e}")))?;
            if let Some((rid, owner_pid, prev_out)) = existing {
                if owner_pid != pid {
                    return Err(ApiMutationError::Conflict(
                        "다른 프로필에서 이미 사용된 settlement_id입니다.".into(),
                    ));
                }
                let raids_val = self.build_raid_analytics_json(40);
                return Ok(json!({
                    "ok": true,
                    "idempotent_replay": true,
                    "raid_id": rid,
                    "raid": {
                        "raid_id": rid,
                        "outcome": prev_out,
                        "settlement_id": settlement_id,
                    },
                    "settlement_id": settlement_id,
                    "outcome": prev_out,
                    "db_revision": self.current_db_revision(),
                    "triage": self.build_triage_json(),
                    "raids": raids_val,
                    "analytics": raids_val,
                    "message": format!("이미 반영된 원정 정산 요청입니다 ({prev_out})"),
                }));
            }
        }

        let tr = self.build_triage_json();
        if let Some(exp_sig) = body
            .get("expected_triage_signature")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            if tr["triage_signature"].as_str() != Some(exp_sig) {
                return Err(ApiMutationError::Conflict(
                    "가방 전리품 상태가 변경되었습니다. 최신 정산 목록을 확인하세요.".into(),
                ));
            }
        }

        let area = body.get("area").and_then(Value::as_str).unwrap_or("").trim();
        let keep_only = body
            .get("deposit_keep_only")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let clear_surplus_as_sold = body
            .get("clear_surplus_as_sold")
            .or_else(|| body.get("sell_surplus"))
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let sell_rev = tr["est_sell_total"].as_i64().unwrap_or(0);
        let cost = body.get("cost").and_then(Value::as_i64).unwrap_or(0);
        if cost < 0 {
            return Err(ApiMutationError::BadRequest(
                "원정 비용(cost)은 0 이상이어야 합니다.".into(),
            ));
        }

        let evals = self.evaluate_all_items();
        let batch_id = format!(
            "settle_{pid}_{}",
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|d| d.as_millis())
                .unwrap_or(0)
        );

        let tx = self
            .conn
            .transaction()
            .map_err(|e| ApiMutationError::Internal(format!("원정 정산 트랜잭션 실패: {e}")))?;

        let sp_key = format!("stash.safe_pocket.p{pid}.v1");
        let before_sp_json: String = tx
            .query_row("SELECT v FROM settings WHERE k=?1", params![sp_key], |r| r.get(0))
            .optional()
            .map_err(|e| ApiMutationError::Internal(e.to_string()))?
            .unwrap_or_else(|| "{}".into());
        let mut after_sp_json = before_sp_json.clone();

        let mut saved_to_stash_units = 0i64;
        let mut sold_surplus_units = 0i64;
        let mut remaining_in_bag_units = 0i64;
        let mut stash_changes: Vec<Value> = Vec::new();
        let mut bag_changes: Vec<Value> = Vec::new();

        let protect_prof_triage = tx
            .query_row(
                "SELECT v FROM settings WHERE k='overlay.protect_prof_mats.v1'",
                [],
                |r| r.get::<_, String>(0),
            )
            .optional()
            .map_err(|e| ApiMutationError::Internal(e.to_string()))?
            .as_deref()
            != Some("0");
        if survived {
            for (iid, ev) in &evals {
                let bag_q = ev.bag_qty.unwrap_or(0);
                if bag_q <= 0 {
                    continue;
                }
                let sell_q_cand = ev.auto_sellable_bag_qty(bag_q, protect_prof_triage);
                let deposit_q = if keep_only || clear_surplus_as_sold {
                    // Even when `clear_surplus_as_sold == true` with `keep_only == false`,
                    // protected items (`sell_q_cand == 0`) are NEVER auto-sold; they go to Stash!
                    bag_q - sell_q_cand
                } else {
                    bag_q
                };
                if deposit_q > 0 {
                    saved_to_stash_units += deposit_q;
                    let prev_st = ev.stash_qty.unwrap_or(0);
                    let next_st = prev_st + deposit_q;
                    tx.execute(
                        "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                         VALUES(?1, ?2, 'stash', ?3, 'raid_settle', datetime('now'))",
                        params![pid, iid, next_st],
                    )
                    .map_err(|e| ApiMutationError::Internal(format!("정산 창고 반영 실패: {e}")))?;
                    stash_changes.push(json!({"item_id": iid, "before": ev.stash_qty, "after": next_st}));
                }
                let surplus_q = (bag_q - deposit_q).max(0);
                let next_bag = if keep_only && !clear_surplus_as_sold {
                    remaining_in_bag_units += surplus_q;
                    surplus_q
                } else {
                    sold_surplus_units += surplus_q;
                    0
                };
                if next_bag != bag_q {
                    tx.execute(
                        "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                         VALUES(?1, ?2, 'bag', ?3, 'raid_settle', datetime('now'))",
                        params![pid, iid, next_bag],
                    )
                    .map_err(|e| ApiMutationError::Internal(format!("정산 가방 갱신 실패: {e}")))?;
                    bag_changes.push(json!({"item_id": iid, "before": ev.bag_qty, "after": next_bag}));
                }
            }
        } else {
            // Snapshot every bag row that currently has owned_qty > 0 for exact atomic undo
            let mut bag_rows: Vec<(String, i64)> = Vec::new();
            {
                let mut bstmt = tx
                    .prepare("SELECT item_id, owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND location='bag' AND owned_qty > 0")
                    .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
                let rows = bstmt
                    .query_map(params![pid], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?)))
                    .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
                for r in rows.flatten() {
                    bag_rows.push(r);
                }
            }
            for (iid, prev_bq) in bag_rows {
                bag_changes.push(json!({"item_id": iid, "before": prev_bq, "after": 0}));
            }
            tx.execute(
                "UPDATE HA_StashInventory SET owned_qty=0, updated_at=datetime('now')
                 WHERE profile_id=?1 AND location='bag'",
                params![pid],
            )
            .map_err(|e| ApiMutationError::Internal(format!("사망 가방 소실 반영 실패: {e}")))?;

            if self.spec.rules.death_safe_pocket_behavior == "move_to_stash" {
                let sp_map: HashMap<String, i64> =
                    serde_json::from_str(&before_sp_json).unwrap_or_default();
                for (iid, sq) in sp_map {
                    if sq > 0 {
                        let prev_st_opt = evals.get(&iid).and_then(|e| e.stash_qty);
                        let next_st = prev_st_opt.unwrap_or(0) + sq;
                        tx.execute(
                            "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                             VALUES(?1, ?2, 'stash', ?3, 'safe_pocket_return', datetime('now'))",
                            params![pid, iid, next_st],
                        )
                        .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
                        stash_changes.push(json!({"item_id": iid, "before": prev_st_opt, "after": next_st}));
                    }
                }
                after_sp_json = "{}".into();
                tx.execute(
                    "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, '{}')",
                    params![sp_key],
                )
                .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
            } else if self.spec.rules.death_safe_pocket_behavior == "none"
                && !self.spec.rules.has_safe_pocket
            {
                after_sp_json = "{}".into();
                tx.execute("DELETE FROM settings WHERE k=?1", params![sp_key])
                    .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
            }
        }

        let should_record = body
            .get("record_analytics")
            .and_then(Value::as_bool)
            .unwrap_or(!area.is_empty())
            || !settlement_id.is_empty();
        let mut inserted_raid_id: Option<i64> = None;
        if should_record {
            let default_rev = if survived {
                if keep_only && !clear_surplus_as_sold {
                    0
                } else {
                    sell_rev
                }
            } else {
                0
            };
            let rev = body
                .get("revenue")
                .and_then(Value::as_i64)
                .unwrap_or(default_rev);
            tx.execute(
                "INSERT INTO HA_raids(profile_id, seen, area, outcome, revenue, cost, settlement_id)
                 VALUES(?1, datetime('now'), ?2, ?3, ?4, ?5, ?6)",
                params![pid, area, canonical_outcome, rev, cost, settlement_id],
            )
            .map_err(|e| ApiMutationError::Internal(format!("원정 통계 기록 실패: {e}")))?;
            inserted_raid_id = Some(tx.last_insert_rowid());
        }

        // Persist complete atomic undo snapshot for this profile (stash + bag + safe_pocket + raid_id)
        let undo_key = format!("stash.raid_undo_log.p{pid}.v1");
        let cur_log: String = tx
            .query_row("SELECT v FROM settings WHERE k=?1", params![undo_key], |r| r.get(0))
            .optional()
            .map_err(|e| ApiMutationError::Internal(e.to_string()))?
            .unwrap_or_else(|| "[]".into());
        let mut log_arr: Vec<Value> = serde_json::from_str(&cur_log).unwrap_or_default();
        log_arr.push(json!({
            "kind": "raid_settle",
            "batch_id": batch_id,
            "raid_id": inserted_raid_id,
            "settlement_id": settlement_id,
            "outcome": canonical_outcome,
            "stash_changes": stash_changes,
            "bag_changes": bag_changes,
            "before_safe_pocket": before_sp_json,
            "after_safe_pocket": after_sp_json,
        }));
        if log_arr.len() > 20 {
            let trim_n = log_arr.len() - 20;
            log_arr.drain(0..trim_n);
        }
        let ser_log = serde_json::to_string(&log_arr)
            .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
        tx.execute(
            "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
            params![undo_key, ser_log],
        )
        .map_err(|e| ApiMutationError::Internal(format!("정산 되돌리기 로그 저장 실패: {e}")))?;

        tx.commit()
            .map_err(|e| ApiMutationError::Internal(format!("원정 정산 커밋 실패: {e}")))?;
        self.bump_revision();

        let raids_val = self.build_raid_analytics_json(40);
        let msg = if survived && keep_only && !clear_surplus_as_sold && remaining_in_bag_units > 0 {
            format!(
                "원정 정산 완료 (탈출 · 보관품 {saved_to_stash_units}개 창고 반출 · 판매 잉여 {remaining_in_bag_units}개 가방 유지)"
            )
        } else if survived && sold_surplus_units > 0 {
            format!(
                "원정 정산 완료 (탈출 · 보관품 {saved_to_stash_units}개 창고 반출 · 잉여 {sold_surplus_units}개 매각 정산)"
            )
        } else {
            format!("원정 정산 완료 ({canonical_outcome})")
        };
        Ok(json!({
            "ok": true,
            "idempotent_replay": false,
            "raid_id": inserted_raid_id,
            "raid": {
                "raid_id": inserted_raid_id,
                "outcome": canonical_outcome,
                "settlement_id": settlement_id,
            },
            "settlement_id": settlement_id,
            "outcome": canonical_outcome,
            "saved_to_stash_units": saved_to_stash_units,
            "sold_surplus_units": sold_surplus_units,
            "remaining_in_bag_units": remaining_in_bag_units,
            "db_revision": self.current_db_revision(),
            "triage": self.build_triage_json(),
            "raids": raids_val,
            "analytics": raids_val,
            "message": msg,
        }))
    }

    /// Atomic full undo for the active profile's most recent raid settlement or triage deposit:
    /// restores stash, bag, safe_pocket, AND removes the exact `HA_raids` record in one transaction.
    pub fn undo_last_raid_settlement_checked(
        &mut self,
        body: &Value,
    ) -> Result<Value, ApiMutationError> {
        self.ensure_extra_logistics_schema();
        let pid = self.validate_mutation_context(body)?;
        let expected_raid_id = body.get("expected_raid_id").or_else(|| body.get("raid_id")).and_then(Value::as_i64);
        let expected_settlement_id = body
            .get("expected_settlement_id")
            .or_else(|| body.get("settlement_id"))
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty());

        let undo_key = format!("stash.raid_undo_log.p{pid}.v1");
        let cur_log = self.get_setting(&undo_key, "[]");
        let mut log_arr: Vec<Value> = serde_json::from_str(&cur_log).unwrap_or_default();
        let Some(entry) = log_arr.pop() else {
            return Err(ApiMutationError::BadRequest(
                "되돌릴 최근 원정 정산 또는 반출 이력이 없습니다.".into(),
            ));
        };

        let entry_raid_id = entry.get("raid_id").and_then(Value::as_i64);
        let entry_settlement_id = entry.get("settlement_id").and_then(Value::as_str).unwrap_or("");
        if let Some(exp_rid) = expected_raid_id {
            if entry_raid_id != Some(exp_rid) {
                return Err(ApiMutationError::Conflict(format!(
                    "취소할 원정 ID가 일치하지 않습니다 (요청: #{exp_rid}, 최신: {:?}).",
                    entry_raid_id
                )));
            }
        }
        if let Some(exp_sid) = expected_settlement_id {
            if entry_settlement_id != exp_sid {
                return Err(ApiMutationError::Conflict(format!(
                    "취소할 정산 ID가 일치하지 않습니다 (요청: '{exp_sid}', 최신: '{entry_settlement_id}')."
                )));
            }
        }

        let sp_key = format!("stash.safe_pocket.p{pid}.v1");
        let before_sp = entry
            .get("before_safe_pocket")
            .and_then(Value::as_str)
            .unwrap_or("{}");
        let after_sp = entry
            .get("after_safe_pocket")
            .and_then(Value::as_str)
            .unwrap_or("{}");

        let tx = self
            .conn
            .transaction()
            .map_err(|e| ApiMutationError::Internal(format!("원정 되돌리기 트랜잭션 실패: {e}")))?;

        let mut reverted_stash = 0usize;
        let mut reverted_bag = 0usize;
        let mut held_conflicts: Vec<Value> = Vec::new();

        for (loc, arr_key, counter) in [
            ("stash", "stash_changes", &mut reverted_stash),
            ("bag", "bag_changes", &mut reverted_bag),
        ] {
            if let Some(arr) = entry.get(arr_key).and_then(Value::as_array) {
                for ch in arr {
                    let Some(iid) = ch.get("item_id").and_then(Value::as_str) else {
                        continue;
                    };
                    let before_q = ch.get("before").and_then(Value::as_i64);
                    let after_q = ch.get("after").and_then(Value::as_i64);
                    let cur_live: Option<i64> = tx
                        .query_row(
                            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location=?3",
                            params![pid, iid, loc],
                            |r| r.get(0),
                        )
                        .optional()
                        .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
                    if cur_live != after_q {
                        held_conflicts.push(json!({
                            "item_id": iid,
                            "location": loc,
                            "expected_after": after_q,
                            "current_qty": cur_live,
                            "reason": "정산 이후 수동 수정된 수량 보호",
                        }));
                        continue;
                    }
                    match before_q {
                        Some(q) => {
                            tx.execute(
                                "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                                 VALUES(?1, ?2, ?3, ?4, 'raid_undo', datetime('now'))",
                                params![pid, iid, loc, q],
                            )
                            .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
                        }
                        None => {
                            tx.execute(
                                "DELETE FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location=?3",
                                params![pid, iid, loc],
                            )
                            .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
                        }
                    }
                    *counter += 1;
                }
            }
        }

        let mut reverted_sp = false;
        if before_sp != after_sp {
            let cur_sp: String = tx
                .query_row("SELECT v FROM settings WHERE k=?1", params![sp_key], |r| r.get(0))
                .optional()
                .map_err(|e| ApiMutationError::Internal(e.to_string()))?
                .unwrap_or_else(|| "{}".into());
            if cur_sp == after_sp {
                tx.execute(
                    "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                    params![sp_key, before_sp],
                )
                .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
                reverted_sp = true;
            } else {
                held_conflicts.push(json!({
                    "location": "safe_pocket",
                    "reason": "정산 이후 수동 수정된 안전 포켓 보호",
                }));
            }
        }

        let mut deleted_raids = 0usize;
        if let Some(rid) = entry_raid_id {
            deleted_raids = tx
                .execute(
                    "DELETE FROM HA_raids WHERE id=?1 AND profile_id=?2",
                    params![rid, pid],
                )
                .map_err(|e| ApiMutationError::Internal(format!("원정 통계 삭제 실패: {e}")))?;
        } else if !entry_settlement_id.is_empty() {
            deleted_raids = tx
                .execute(
                    "DELETE FROM HA_raids WHERE settlement_id=?1 AND profile_id=?2",
                    params![entry_settlement_id, pid],
                )
                .map_err(|e| ApiMutationError::Internal(format!("원정 통계 삭제 실패: {e}")))?;
        }

        let ser_log = serde_json::to_string(&log_arr)
            .map_err(|e| ApiMutationError::Internal(e.to_string()))?;
        tx.execute(
            "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
            params![undo_key, ser_log],
        )
        .map_err(|e| ApiMutationError::Internal(e.to_string()))?;

        tx.commit()
            .map_err(|e| ApiMutationError::Internal(format!("원정 되돌리기 커밋 실패: {e}")))?;
        self.bump_revision();

        let raids_val = self.build_raid_analytics_json(40);
        let outcome_lbl = entry.get("outcome").and_then(Value::as_str).unwrap_or("정산");
        Ok(json!({
            "ok": true,
            "undone_kind": entry["kind"],
            "undone_batch": entry["batch_id"],
            "undone_raid_id": entry_raid_id,
            "undone_settlement_id": entry_settlement_id,
            "reverted_stash": reverted_stash,
            "reverted_bag": reverted_bag,
            "reverted_safe_pocket": reverted_sp,
            "deleted_raids": deleted_raids,
            "held_count": held_conflicts.len(),
            "held_conflicts": held_conflicts,
            "db_revision": self.current_db_revision(),
            "triage": self.build_triage_json(),
            "raids": raids_val,
            "analytics": raids_val,
            "message": format!(
                "직전 원정 정산({outcome_lbl})을 원복했습니다 (창고 {reverted_stash}종 · 가방 {reverted_bag}종 · 통계 {deleted_raids}건 취소)."
            ),
        }))
    }

    pub fn settle_raid_outcome(&mut self, body: &Value) -> Result<Value, String> {
        self.settle_raid_outcome_checked(body)
            .map_err(|e| e.to_string())
    }

    pub fn build_raid_analytics_json(&self, limit: usize) -> Value {
        self.ensure_extra_logistics_schema();
        let pid = self.active_profile().profile_id;
        let mut raids = Vec::new();
        let mut total_cnt = 0i64;
        let mut extract_cnt = 0i64;
        let mut net_sum = 0i64;
        let mut by_area: HashMap<String, (i64, i64, i64, i64)> = HashMap::new();

        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT id, seen, area, outcome, revenue, cost FROM HA_raids WHERE profile_id=?1 ORDER BY id DESC LIMIT ?2",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid, limit.clamp(1, 200) as i64], |r| {
                let id: i64 = r.get(0)?;
                let seen: String = r.get(1)?;
                let area: String = r.get(2)?;
                let outc: String = r.get(3)?;
                let rev: i64 = r.get(4)?;
                let cost: i64 = r.get(5)?;
                Ok((id, seen, area, outc, rev, cost))
            }) {
                for (id, seen, area, outc, rev, cost) in rows.flatten() {
                    let is_draft = outc == "견적";
                    let died = outc.contains("사망") || outc.eq_ignore_ascii_case("kia");
                    let net = rev - cost;
                    if !is_draft {
                        total_cnt += 1;
                        if !died {
                            extract_cnt += 1;
                        }
                        net_sum += net;
                        let area_key = if area.trim().is_empty() {
                            "일반 원정".to_string()
                        } else {
                            area.trim().to_string()
                        };
                        let entry = by_area.entry(area_key).or_insert((0, 0, 0, 0));
                        entry.0 += 1;
                        if !died {
                            entry.1 += 1;
                        } else {
                            entry.2 += 1;
                        }
                        entry.3 += net;
                    }
                    raids.push(json!({
                        "id": id,
                        "raid_id": id,
                        "seen": seen,
                        "area": area,
                        "outcome": outc,
                        "revenue": rev,
                        "cost": cost,
                        "net_profit": net,
                        "net_formatted": self.spec.format_currency(net),
                    }));
                }
            }
        }
        let rate = if total_cnt > 0 {
            Some(((extract_cnt as f64 / total_cnt as f64) * 1000.0).round() / 10.0)
        } else {
            None
        };
        let avg_net = if total_cnt > 0 { net_sum / total_cnt } else { 0 };
        let mut areas_vec: Vec<(i64, String, Value)> = by_area
            .into_iter()
            .map(|(a_name, (runs, esc_n, died_n, net_n))| {
                let s_pct = if runs > 0 {
                    Some(((esc_n as f64 / runs as f64) * 1000.0).round() / 10.0)
                } else {
                    None
                };
                let avg_a = if runs > 0 { net_n / runs } else { 0 };
                (
                    net_n,
                    a_name.clone(),
                    json!({
                        "area": a_name,
                        "runs": runs,
                        "escaped": esc_n,
                        "died": died_n,
                        "survival_pct": s_pct,
                        "net_profit": net_n,
                        "net_formatted": self.spec.format_currency(net_n),
                        "avg_net_formatted": self.spec.format_currency(avg_a),
                    }),
                )
            })
            .collect();
        areas_vec.sort_by(|a, b| b.0.cmp(&a.0));
        let best_area = areas_vec.first().map(|(_, nm, _)| Value::String(nm.clone())).unwrap_or(Value::Null);
        let areas: Vec<Value> = areas_vec.into_iter().map(|(_, _, v)| v).collect();

        json!({
            "raids": raids,
            "areas": areas,
            "summary": {
                "total_raids": total_cnt,
                "total_runs": total_cnt,
                "extracted_count": extract_cnt,
                "survival_rate_pct": rate.unwrap_or(0.0),
                "survival_pct": rate,
                "best_area": best_area,
                "total_net_profit": net_sum,
                "total_net_formatted": self.spec.format_currency(net_sum),
                "avg_net_profit": avg_net,
                "avg_net_formatted": self.spec.format_currency(avg_net),
            }
        })
    }

    pub fn record_raid_entry(&self, body: &Value) -> Value {
        self.ensure_extra_logistics_schema();
        let pid = self.active_profile().profile_id;
        let area = body.get("area").and_then(Value::as_str).unwrap_or("원정").trim();
        let is_draft = body.get("is_estimate_draft").and_then(Value::as_bool).unwrap_or(false);
        let outcome = if is_draft {
            "견적"
        } else {
            match body
                .get("outcome")
                .and_then(Value::as_str)
                .unwrap_or("탈출")
                .trim()
            {
                "사망" | "실패" | "died" | "kia" => "사망",
                _ => "탈출",
            }
        };
        let rev = body.get("revenue").and_then(Value::as_i64).unwrap_or(0);
        let cost = body.get("cost").and_then(Value::as_i64).unwrap_or(0);
        let dedup_key = body.get("dedup_key").and_then(Value::as_str).unwrap_or("").trim();
        let mut deduplicated = false;
        if !dedup_key.is_empty() {
            let sid = format!("draft_{dedup_key}");
            let exists: bool = self
                .conn
                .query_row(
                    "SELECT 1 FROM HA_raids WHERE settlement_id=?1 LIMIT 1",
                    params![sid],
                    |_| Ok(true),
                )
                .optional()
                .ok()
                .flatten()
                .unwrap_or(false);
            if exists {
                deduplicated = true;
            } else {
                let _ = self.conn.execute(
                    "INSERT INTO HA_raids(profile_id, seen, area, outcome, revenue, cost, settlement_id)
                     VALUES(?1, datetime('now'), ?2, ?3, ?4, ?5, ?6)",
                    params![pid, area, outcome, rev, cost, sid],
                );
            }
        } else {
            let _ = self.conn.execute(
                "INSERT INTO HA_raids(profile_id, seen, area, outcome, revenue, cost)
                 VALUES(?1, datetime('now'), ?2, ?3, ?4, ?5)",
                params![pid, area, outcome, rev, cost],
            );
        }
        let analytics = self.build_raid_analytics_json(40);
        json!({
            "ok": true,
            "deduplicated": deduplicated,
            "raids": analytics["raids"],
            "areas": analytics["areas"],
            "summary": analytics["summary"],
            "analytics": analytics,
        })
    }

    pub fn delete_raid_entry(&self, raid_id: i64) -> Value {
        self.ensure_extra_logistics_schema();
        let pid = self.active_profile().profile_id;
        let _ = self.conn.execute("DELETE FROM HA_raids WHERE id=?1 AND profile_id=?2", params![raid_id, pid]);
        self.build_raid_analytics_json(40)
    }

    pub fn record_trader_quote(&self, body: &Value) -> Result<Value, ApiMutationError> {
        let iid = body
            .get("item_id")
            .and_then(Value::as_str)
            .map(str::trim)
            .unwrap_or("");
        let trader = body
            .get("trader")
            .and_then(Value::as_str)
            .map(str::trim)
            .unwrap_or("");
        if iid.is_empty() || trader.is_empty() || trader.chars().count() > 80 {
            return Err(ApiMutationError::BadRequest(
                "유효한 품목(item_id)과 상인명(trader)을 입력해 주세요.".into(),
            ));
        }
        let Some(price_num) = body.get("price").and_then(Value::as_i64) else {
            return Err(ApiMutationError::BadRequest(
                "매입가는 양의 정수로 입력해 주세요.".into(),
            ));
        };
        if !(1..=1_000_000_000).contains(&price_num) {
            return Err(ApiMutationError::BadRequest(
                "매입가는 1 이상의 유효한 정수여야 합니다.".into(),
            ));
        }
        if self.get_item_by_id(iid).is_none() {
            return Err(ApiMutationError::BadRequest(
                "카탈로그에 등록되지 않은 품목입니다.".into(),
            ));
        }

        self.ensure_extra_logistics_schema();

        if self
            .conn
            .execute_batch("SAVEPOINT pa_quote_write")
            .is_err()
        {
            return Err(ApiMutationError::Internal(
                "매입가를 저장하지 못했습니다.".into(),
            ));
        }

        let write_res = (|| -> Result<(), ()> {
            let affected = self
                .conn
                .execute(
                    "INSERT INTO HA_quotes(item_id, trader, price, seen)
                     VALUES(?1, ?2, ?3, datetime('now'))
                     ON CONFLICT(item_id, trader) DO UPDATE SET
                         price = excluded.price,
                         seen = excluded.seen",
                    params![iid, trader, price_num],
                )
                .map_err(|_| ())?;
            if affected != 1 {
                return Err(());
            }
            let read_back: Option<i64> = self
                .conn
                .query_row(
                    "SELECT price FROM HA_quotes WHERE item_id=?1 AND trader=?2",
                    params![iid, trader],
                    |r| r.get(0),
                )
                .map_err(|_| ())?;
            if read_back != Some(price_num) {
                return Err(());
            }
            Ok(())
        })();

        match write_res {
            Ok(()) => {
                if self
                    .conn
                    .execute_batch("RELEASE SAVEPOINT pa_quote_write")
                    .is_err()
                {
                    let _ = self.conn.execute_batch(
                        "ROLLBACK TO SAVEPOINT pa_quote_write; RELEASE SAVEPOINT pa_quote_write;",
                    );
                    return Err(ApiMutationError::Internal(
                        "매입가를 저장하지 못했습니다.".into(),
                    ));
                }
                self.bump_revision();
                Ok(json!({
                    "ok": true,
                    "item_id": iid,
                    "trader": trader,
                    "price": price_num,
                    "db_revision": self.current_db_revision(),
                }))
            }
            Err(()) => {
                let _ = self.conn.execute_batch(
                    "ROLLBACK TO SAVEPOINT pa_quote_write; RELEASE SAVEPOINT pa_quote_write;",
                );
                Err(ApiMutationError::Internal(
                    "매입가를 저장하지 못했습니다.".into(),
                ))
            }
        }
    }

    // -------------------------------------------------------------------------
    // 4. Item Drop Locations & Map Item Spawns
    // -------------------------------------------------------------------------
    pub fn get_item_locations_json(&self, item_id: &str, map_filter: &str) -> Value {
        self.ensure_extra_logistics_schema();
        let ui_lang = self.ui_language();
        let mf = map_filter.trim().to_lowercase();
        let mut sources = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT source_kind, COALESCE(source_slug, ''), source_name_ko, source_name_en, map_id, drop_chance_pct, odds_label, rolls_label, spot_count, req_profession, req_level, note_ko
             FROM HA_ItemDropSource WHERE item_id=?1 ORDER BY COALESCE(drop_chance_pct, 0) DESC, spot_count DESC LIMIT 50",
        ) {
            if let Ok(rows) = stmt.query_map(params![item_id], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, String>(4)?,
                    r.get::<_, Option<f64>>(5)?,
                    r.get::<_, String>(6)?,
                    r.get::<_, String>(7)?,
                    r.get::<_, i64>(8)?,
                    r.get::<_, String>(9)?,
                    r.get::<_, i64>(10)?,
                    r.get::<_, String>(11)?,
                ))
            }) {
                for (sk, slug, sko, sen, mid, pct, odds, rolls, spots, rprof, rlv, note) in rows.flatten() {
                    if !mf.is_empty() && !mid.is_empty() && mid.to_lowercase() != mf {
                        continue;
                    }
                    let s_disp = self.drop_source_name_for_lang(&sk, &slug, &sko, &sen, &ui_lang);
                    let m_disp = if mid.is_empty() {
                        String::new()
                    } else {
                        self.map_name_for_lang(&mid, &ui_lang)
                    };
                    sources.push(json!({
                        "source_kind": sk,
                        "source_slug": slug,
                        "source_name": s_disp,
                        "source_name_ko": if ui_lang == "ko" { if sko.is_empty() { &sen } else { &sko } } else { s_disp.as_str() },
                        "source_name_en": sen,
                        "map_id": mid,
                        "map_name": m_disp,
                        "drop_chance_pct": pct,
                        "odds_label": odds,
                        "rolls_label": rolls,
                        "spot_count": spots,
                        "req_profession": rprof,
                        "req_level": rlv,
                        "note_ko": if ui_lang == "ko" || !crate::store::str_contains_hangul(&note) { note } else { String::new() },
                    }));
                }
            }
        }
        json!({
            "item_id": item_id,
            "has_locations": !sources.is_empty(),
            "sources": sources,
        })
    }

    pub fn search_location_items_json(&self, q: &str, map_id: &str, limit: usize) -> Value {
        self.ensure_extra_logistics_schema();
        let qn = normalize_lookup_key(q);
        let mf = map_id.trim().to_lowercase();
        let mut items_spots: HashMap<String, i64> = HashMap::new();
        let mut items_max_pct: HashMap<String, f64> = HashMap::new();
        let mut items_has_direct: HashSet<String> = HashSet::new();

        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT item_id, COUNT(*), MAX(COALESCE(per_open_pct, 0.0))
             FROM HA_ItemSpawnPoint
             WHERE (?1 = '' OR LOWER(map_id) = ?1) AND item_id != ''
             GROUP BY item_id",
        ) {
            if let Ok(rows) = stmt.query_map(params![mf], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, i64>(1)?,
                    r.get::<_, f64>(2)?,
                ))
            }) {
                for (iid, cnt, mp) in rows.flatten() {
                    *items_spots.entry(iid.clone()).or_insert(0) += cnt;
                    items_has_direct.insert(iid.clone());
                    if mp > 0.0 {
                        let e = items_max_pct.entry(iid).or_insert(0.0);
                        if mp > *e {
                            *e = mp;
                        }
                    }
                }
            }
        }
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT item_id, SUM(MAX(1, spot_count)), MAX(COALESCE(drop_chance_pct, 0.0))
             FROM HA_ItemDropSource
             WHERE (?1 = '' OR LOWER(map_id) = ?1 OR map_id = '')
             GROUP BY item_id",
        ) {
            if let Ok(rows) = stmt.query_map(params![mf], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, i64>(1)?,
                    r.get::<_, f64>(2)?,
                ))
            }) {
                for (iid, cnt, mp) in rows.flatten() {
                    let e_cnt = items_spots.entry(iid.clone()).or_insert(0);
                    if cnt > *e_cnt {
                        *e_cnt = cnt;
                    }
                    if mp > 0.0 {
                        let e = items_max_pct.entry(iid).or_insert(0.0);
                        if mp > *e {
                            *e = mp;
                        }
                    }
                }
            }
        }

        let ui_lang = self.ui_language();
        let mut ranked: Vec<(i32, i64, Value)> = Vec::new();
        for it in &self.cached_items {
            let Some(&cnt) = items_spots.get(&it.id) else { continue };
            let ko_norm = normalize_lookup_key(&it.ko);
            let en_norm = normalize_lookup_key(&it.en);
            let zh_norm = normalize_lookup_key(&it.zh);
            let ja_norm = normalize_lookup_key(&it.ja);
            let id_norm = normalize_lookup_key(&it.id);
            let mut rank = if items_has_direct.contains(&it.id) { 2 } else { 3 };
            if !qn.is_empty() {
                if ko_norm == qn || en_norm == qn || zh_norm == qn || ja_norm == qn {
                    rank = 0;
                } else if ko_norm.starts_with(&qn)
                    || en_norm.starts_with(&qn)
                    || (!zh_norm.is_empty() && zh_norm.starts_with(&qn))
                    || (!ja_norm.is_empty() && ja_norm.starts_with(&qn))
                {
                    rank = 1;
                } else if !ko_norm.contains(&qn)
                    && !en_norm.contains(&qn)
                    && !zh_norm.contains(&qn)
                    && !ja_norm.contains(&qn)
                    && !id_norm.contains(&qn)
                {
                    continue;
                }
            }
            let disp_ko = if it.ko.is_empty() {
                it.en.clone()
            } else {
                it.ko.clone()
            };
            let disp_name = it.name_for_lang(&ui_lang).to_string();
            let max_pct = items_max_pct
                .get(&it.id)
                .copied()
                .map(|v| (v * 10.0).round() / 10.0);
            ranked.push((
                rank,
                cnt,
                json!({
                    "item_id": it.id,
                    "name": disp_name,
                    "ko": disp_ko,
                    "name_ko": disp_name,
                    "en": it.en,
                    "zh": it.zh,
                    "ja": it.ja,
                    "category": it.category,
                    "spot_count": cnt,
                    "total_spots": cnt,
                    "max_drop_chance_pct": max_pct,
                    "has_direct_spawn": items_has_direct.contains(&it.id),
                }),
            ));
        }
        ranked.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| b.1.cmp(&a.1)));
        let cap = limit.clamp(1, 80);
        let out: Vec<Value> = ranked.into_iter().take(cap).map(|x| x.2).collect();
        json!({"total": out.len(), "items": out})
    }

    pub fn get_map_item_spawns_json(&self, map_id: &str, item_id: &str) -> Value {
        self.ensure_extra_logistics_schema();
        let ui_lang = self.ui_language();
        let mid = map_id.trim().to_lowercase();
        let kind_ko = |k: &str| -> &'static str {
            match (k, ui_lang.as_str()) {
                ("gathering", "en") => "Gathering Node",
                ("gathering", "zh") => "采集节点",
                ("gathering", "ja") => "採集ノード",
                ("gathering", _) => "채집 노드",
                ("key_spawn", "en") => "Fixed Key Spawn",
                ("key_spawn", "zh") => "钥匙固定刷新",
                ("key_spawn", "ja") => "鍵固定スポーン",
                ("key_spawn", _) => "열쇠 고정 스폰",
                ("creature" | "boss_spawn", "en") => "Boss Drop",
                ("creature" | "boss_spawn", "zh") => "头目刷新掉落",
                ("creature" | "boss_spawn", "ja") => "ボス出現ドロップ",
                ("creature" | "boss_spawn", _) => "보스 스폰 드롭",
                ("loose", "en") => "World Loose Loot",
                ("loose", "zh") => "地面散落战利品",
                ("loose", "ja") => "床配置戦利品",
                ("loose", _) => "바닥 배치 루트",
                ("container", "en") => "Container Drop",
                ("container", "zh") => "容器掉落",
                ("container", "ja") => "コンテナドロップ",
                ("container", _) => "컨테이너 드롭",
                (_, "en") => "Loot Spot",
                (_, "zh") => "获取地点",
                (_, "ja") => "獲得地点",
                (_, _) => "획득 지점",
            }
        };

        #[derive(Clone)]
        struct SpawnRec {
            point_id: String,
            source_kind: String,
            source_name_ko: String,
            floor_id: String,
            nx: f64,
            ny: f64,
            drop_chance_pct: Option<f64>,
            odds_label: String,
            rolls_label: String,
            spawn_chance_pct: Option<f64>,
            note_ko: String,
        }

        let mut recs: Vec<SpawnRec> = Vec::new();
        let mut seen_pids: HashSet<String> = HashSet::new();

        // 1. Direct spawn points (gathering nodes, dungeon key spawns, loose world loot)
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT point_id, source_kind, COALESCE(source_slug, ''), source_name_ko, COALESCE(floor_id, 'surface'),
                    nx, ny, spawn_chance_pct, per_open_pct, note_ko
             FROM HA_ItemSpawnPoint
             WHERE LOWER(map_id)=?1 AND item_id=?2
             LIMIT 320",
        ) {
            if let Ok(rows) = stmt.query_map(params![mid, item_id], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, String>(4)?,
                    r.get::<_, f64>(5)?,
                    r.get::<_, f64>(6)?,
                    r.get::<_, Option<f64>>(7)?,
                    r.get::<_, Option<f64>>(8)?,
                    r.get::<_, String>(9)?,
                ))
            }) {
                for (pid, sk, slug, sn, fl, nx, ny, spc, pop, note) in rows.flatten() {
                    if !seen_pids.insert(pid.clone()) {
                        continue;
                    }
                    let sn_loc = self.drop_source_name_for_lang(&sk, &slug, &sn, "", &ui_lang);
                    let odds = if sk == "key_spawn" {
                        match ui_lang.as_str() {
                            "en" => "Fixed Spawn".to_string(),
                            "zh" => "固定刷新".to_string(),
                            "ja" => "固定スポーン".to_string(),
                            _ => "고정 스폰".to_string(),
                        }
                    } else if sk == "gathering" {
                        match ui_lang.as_str() {
                            "en" => "Guaranteed Gather".to_string(),
                            "zh" => "必得采集".to_string(),
                            "ja" => "採集確定".to_string(),
                            _ => "채집 확정".to_string(),
                        }
                    } else {
                        String::new()
                    };
                    let clean_note = if ui_lang == "ko" || !crate::store::str_contains_hangul(&note) {
                        note
                    } else {
                        String::new()
                    };
                    recs.push(SpawnRec {
                        point_id: pid,
                        source_kind: sk,
                        source_name_ko: sn_loc,
                        floor_id: if fl.is_empty() { "surface".into() } else { fl },
                        nx,
                        ny,
                        drop_chance_pct: pop,
                        odds_label: odds,
                        rolls_label: String::new(),
                        spawn_chance_pct: spc,
                        note_ko: clean_note,
                    });
                }
            }
        }

        // 2. Container spawn points joined via `HA_ItemDropSource.source_slug`
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT sp.point_id, ds.source_kind, COALESCE(ds.source_slug, ''),
                    CASE WHEN ds.source_name_ko != '' THEN ds.source_name_ko ELSE sp.source_name_ko END,
                    COALESCE(ds.source_name_en, ''),
                    COALESCE(sp.floor_id, 'surface'),
                    sp.nx, sp.ny, ds.drop_chance_pct, ds.odds_label, ds.rolls_label,
                    sp.spawn_chance_pct, sp.note_ko
             FROM HA_ItemDropSource ds
             JOIN HA_ItemSpawnPoint sp
               ON sp.source_slug = ds.source_slug
              AND LOWER(sp.map_id) = ?1
              AND sp.item_id = ''
             WHERE ds.item_id = ?2
               AND (LOWER(ds.map_id) = ?1 OR ds.map_id = '')
             ORDER BY COALESCE(ds.drop_chance_pct, 0) DESC
             LIMIT 350",
        ) {
            if let Ok(rows) = stmt.query_map(params![mid, item_id], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, String>(4)?,
                    r.get::<_, String>(5)?,
                    r.get::<_, f64>(6)?,
                    r.get::<_, f64>(7)?,
                    r.get::<_, Option<f64>>(8)?,
                    r.get::<_, String>(9)?,
                    r.get::<_, String>(10)?,
                    r.get::<_, Option<f64>>(11)?,
                    r.get::<_, String>(12)?,
                ))
            }) {
                for (pid, sk, slug, sn, sen, fl, nx, ny, dpct, odds, rolls, spc, note) in rows.flatten() {
                    if !seen_pids.insert(pid.clone()) {
                        continue;
                    }
                    let sn_loc = self.drop_source_name_for_lang(&sk, &slug, &sn, &sen, &ui_lang);
                    let clean_note = if ui_lang == "ko" || !crate::store::str_contains_hangul(&note) {
                        note
                    } else {
                        String::new()
                    };
                    recs.push(SpawnRec {
                        point_id: pid,
                        source_kind: sk,
                        source_name_ko: sn_loc,
                        floor_id: if fl.is_empty() { "surface".into() } else { fl },
                        nx,
                        ny,
                        drop_chance_pct: dpct,
                        odds_label: odds,
                        rolls_label: rolls,
                        spawn_chance_pct: spc,
                        note_ko: clean_note,
                    });
                }
            }
        }

        // Prioritize direct spawns (`key_spawn`/`gathering`/`loose`) then highest drop probability
        recs.sort_by(|a, b| {
            let pa = match a.source_kind.as_str() {
                "key_spawn" => 0,
                "gathering" => 1,
                "loose" => 2,
                _ => 3,
            };
            let pb = match b.source_kind.as_str() {
                "key_spawn" => 0,
                "gathering" => 1,
                "loose" => 2,
                _ => 3,
            };
            pa.cmp(&pb).then_with(|| {
                b.drop_chance_pct
                    .unwrap_or(0.0)
                    .partial_cmp(&a.drop_chance_pct.unwrap_or(0.0))
                    .unwrap_or(std::cmp::Ordering::Equal)
            })
        });

        let total_points = recs.len();
        let truncated = total_points > 260;
        let shown = &recs[..total_points.min(260)];

        // Compute up to 4 spatial hotspots (radius ~0.075)
        let landmarks = self
            .bundle
            .map_guides
            .get("map_landmarks")
            .and_then(|m| m.get(&mid))
            .and_then(Value::as_array);
        let nearest_landmark = |nx: f64, ny: f64| -> String {
            let mut best = (0.14_f64, String::new());
            if let Some(arr) = landmarks {
                for lm in arr {
                    let lx = lm.get("nx").and_then(Value::as_f64).unwrap_or(-1.0);
                    let ly = lm.get("ny").and_then(Value::as_f64).unwrap_or(-1.0);
                    let d = ((nx - lx).powi(2) + (ny - ly).powi(2)).sqrt();
                    if d < best.0 {
                        best = (
                            d,
                            lm.get("label").and_then(Value::as_str).unwrap_or("").into(),
                        );
                    }
                }
            }
            best.1
        };

        let mut used = vec![false; shown.len()];
        let mut hotspots = Vec::new();
        for rank in 1..=4usize {
            let mut best_center: Option<(usize, f64, Vec<usize>)> = None;
            for i in 0..shown.len() {
                if used[i] {
                    continue;
                }
                let mut members = Vec::new();
                let mut weight = 0.0;
                for j in 0..shown.len() {
                    if used[j] || shown[j].floor_id != shown[i].floor_id {
                        continue;
                    }
                    let d = ((shown[i].nx - shown[j].nx).powi(2)
                        + (shown[i].ny - shown[j].ny).powi(2))
                    .sqrt();
                    if d <= 0.075 {
                        members.push(j);
                        let w = match shown[j].source_kind.as_str() {
                            "key_spawn" => 120.0,
                            "gathering" => 80.0,
                            "loose" => 50.0,
                            _ => shown[j].drop_chance_pct.unwrap_or(5.0).max(2.0),
                        };
                        weight += w;
                    }
                }
                if best_center.as_ref().is_none_or(|b| weight > b.1) {
                    best_center = Some((i, weight, members));
                }
            }
            let Some((_, _, members)) = best_center else { break };
            if members.is_empty() {
                break;
            }
            let mut sx = 0.0;
            let mut sy = 0.0;
            let mut max_p: Option<f64> = None;
            let mut src_names: Vec<String> = Vec::new();
            let fl_id = shown[members[0]].floor_id.clone();
            for &idx in &members {
                used[idx] = true;
                sx += shown[idx].nx;
                sy += shown[idx].ny;
                if let Some(p) = shown[idx].drop_chance_pct {
                    max_p = Some(max_p.map_or(p, |c| c.max(p)));
                }
                if !src_names.contains(&shown[idx].source_name_ko) && src_names.len() < 3 {
                    src_names.push(shown[idx].source_name_ko.clone());
                }
            }
            let cx = sx / (members.len() as f64);
            let cy = sy / (members.len() as f64);
            let raw_lm = nearest_landmark(cx, cy);
            let lm = if ui_lang == "ko" || !crate::store::str_contains_hangul(&raw_lm) {
                raw_lm
            } else {
                String::new()
            };
            let h_lbl = match ui_lang.as_str() {
                "en" => format!("H{rank} ({} spots)", members.len()),
                "zh" => format!("H{rank} ({}处)", members.len()),
                "ja" => format!("H{rank} ({}か所)", members.len()),
                _ => format!("H{rank} ({}곳)", members.len()),
            };
            hotspots.push(json!({
                "rank": rank,
                "nx": (cx * 10000.0).round() / 10000.0,
                "ny": (cy * 10000.0).round() / 10000.0,
                "floor_id": fl_id,
                "count": members.len(),
                "landmark": lm,
                "max_drop_chance_pct": max_p.map(|v| (v * 10.0).round() / 10.0),
                "sources_summary": src_names.join(" · "),
                "label": h_lbl,
                "label_ko": h_lbl,
            }));
        }

        let points: Vec<Value> = shown
            .iter()
            .map(|r| {
                json!({
                    "point_id": r.point_id,
                    "source_kind": r.source_kind,
                    "source_kind_ko": kind_ko(&r.source_kind),
                    "source_name": r.source_name_ko,
                    "source_name_ko": r.source_name_ko,
                    "floor_id": r.floor_id,
                    "nx": r.nx,
                    "ny": r.ny,
                    "drop_chance_pct": r.drop_chance_pct,
                    "per_open_pct": r.drop_chance_pct,
                    "odds_label": r.odds_label,
                    "rolls_label": r.rolls_label,
                    "spawn_chance_pct": r.spawn_chance_pct,
                    "note_ko": r.note_ko,
                })
            })
            .collect();

        let item_disp = self
            .get_item_by_id(item_id)
            .map(|it| it.name_for_lang(&ui_lang).to_string())
            .unwrap_or_else(|| item_id.to_string());
        let map_disp = self.map_name_for_lang(&mid, &ui_lang);

        json!({
            "map_id": mid,
            "map_name": map_disp,
            "map_name_ko": map_disp,
            "item_id": item_id,
            "item_name": item_disp,
            "item_ko": item_disp,
            "item_name_ko": item_disp,
            "total": total_points,
            "total_points": total_points,
            "truncated": truncated,
            "points": points,
            "hotspots": hotspots,
            "sources": self.get_item_locations_json(item_id, &mid)["sources"],
        })
    }

    // -------------------------------------------------------------------------
    // 5. Vision Icon Template Stats, 1-Click Forget & Reassign
    // -------------------------------------------------------------------------
    pub fn get_vision_templates_json(&self, item_id: Option<&str>) -> Value {
        let sq: Vec<Value> = serde_json::from_str(&self.get_setting("vision_v2.templates.v1", "[]")).unwrap_or_default();
        let wide: Vec<Value> = serde_json::from_str(&self.get_setting("vision_v2.wide_templates.v1", "[]")).unwrap_or_default();
        if let Some(iid) = item_id.filter(|s| !s.trim().is_empty()) {
            let sq_c = sq.iter().filter(|x| x.get("id").and_then(Value::as_str) == Some(iid)).count();
            let wd_c = wide.iter().filter(|x| x.get("id").and_then(Value::as_str) == Some(iid)).count();
            return json!({
                "item_id": iid,
                "square_templates": sq_c,
                "wide_templates": wd_c,
                "total_templates": sq_c + wd_c,
                "global_square_total": sq.len(),
                "global_wide_total": wide.len(),
            });
        }
        json!({
            "global_square_total": sq.len(),
            "global_wide_total": wide.len(),
            "total_templates": sq.len() + wide.len(),
        })
    }

    pub fn forget_vision_templates(&self, item_id: &str) -> Result<Value, String> {
        let iid = item_id.trim();
        if iid.is_empty() {
            return Err("item_id가 필요합니다.".into());
        }
        let mut removed = 0usize;
        for key in ["vision_v2.templates.v1", "vision_v2.wide_templates.v1"] {
            let mut arr: Vec<Value> = serde_json::from_str(&self.get_setting(key, "[]")).unwrap_or_default();
            let before = arr.len();
            arr.retain(|x| x.get("id").and_then(Value::as_str) != Some(iid));
            removed += before.saturating_sub(arr.len());
            if let Ok(s) = serde_json::to_string(&arr) {
                self.set_setting(key, &s);
            }
        }
        // Also suppress bundled starter template for this item_id until user re-learns it
        let mut ignored: Vec<String> = serde_json::from_str(
            &self.get_setting("vision_v2.ignored_starter_ids.v1", "[]"),
        )
        .unwrap_or_default();
        if !ignored.iter().any(|x| x == iid) {
            ignored.push(iid.to_string());
            if let Ok(s) = serde_json::to_string(&ignored) {
                self.set_setting("vision_v2.ignored_starter_ids.v1", &s);
            }
        }
        Ok(json!({
            "ok": true,
            "item_id": iid,
            "removed_templates": removed,
            "message": format!("{iid} 학습 템플릿 {removed}건을 초기화했습니다. 인게임 호버 시 새로 학습됩니다."),
        }))
    }

    pub fn reassign_vision_templates(&self, from_id: &str, to_id: &str) -> Result<Value, String> {
        if from_id.trim().is_empty() || to_id.trim().is_empty() {
            return Err("from_item_id와 to_item_id가 필요합니다.".into());
        }
        if self.get_item_by_id(to_id.trim()).is_none() {
            return Err(format!("대상 아이템을 찾을 수 없습니다: {to_id}"));
        }
        let mut moved = 0usize;
        for key in ["vision_v2.templates.v1", "vision_v2.wide_templates.v1"] {
            let mut arr: Vec<Value> = serde_json::from_str(&self.get_setting(key, "[]")).unwrap_or_default();
            for row in &mut arr {
                if row.get("id").and_then(Value::as_str) == Some(from_id.trim()) {
                    if let Some(obj) = row.as_object_mut() {
                        obj.insert("id".into(), json!(to_id.trim()));
                        moved += 1;
                    }
                }
            }
            if let Ok(s) = serde_json::to_string(&arr) {
                self.set_setting(key, &s);
            }
        }
        Ok(json!({
            "ok": true,
            "from_item_id": from_id,
            "to_item_id": to_id,
            "reassigned_templates": moved,
            "message": format!("학습 템플릿 {moved}건을 {to_id}(으)로 이전했습니다."),
        }))
    }

    // -------------------------------------------------------------------------
    // 6. Translation History & Rollback + Personal Data Backup/Restore + Shortcut
    // -------------------------------------------------------------------------
    pub fn get_translation_history_json(&self) -> Value {
        self.ensure_extra_logistics_schema();
        let cur_hash = self.get_setting("loc_hash", "");
        let mut batches: Vec<Value> = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT hash, MIN(ts), COUNT(*) FROM translation_history WHERE hash != '' GROUP BY hash ORDER BY MAX(rowid) DESC LIMIT 10",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?, r.get::<_, i64>(2)?))
            }) {
                for (idx, row) in rows.flatten().enumerate() {
                    let (sha, ts, cnt) = row;
                    let short_sha: String = sha.chars().take(8).collect();
                    let mut samples = Vec::new();
                    if let Ok(mut sstmt) = self.conn.prepare(
                        "SELECT old, new FROM translation_history WHERE hash=?1 LIMIT 5",
                    ) {
                        if let Ok(srows) = sstmt.query_map(params![sha], |sr| {
                            Ok(json!({"old": sr.get::<_, String>(0)?, "new": sr.get::<_, String>(1)?}))
                        }) {
                            samples.extend(srows.flatten());
                        }
                    }
                    batches.push(json!({
                        "sha": sha,
                        "short_sha": short_sha,
                        "imported_at": ts,
                        "changed_count": cnt,
                        "is_latest": idx == 0,
                        "is_current": !cur_hash.is_empty() && cur_hash == sha,
                        "sample_changes": samples,
                    }));
                }
            }
        }
        let total_active_items = self.total_active_items();
        let customized_count: i64 = self
            .conn
            .query_row(
                "SELECT COUNT(*) FROM items WHERE active=1 AND base_ko != '' AND ko != base_ko",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);
        let can_reset_to_base = customized_count > 0 || !cur_hash.is_empty();
        json!({
            "current_hash": cur_hash,
            "loc_mode": self.get_setting("loc_mode", ""),
            "loc_source": self.get_setting("loc_source", ""),
            "total_active_items": total_active_items,
            "customized_count": customized_count,
            "can_reset_to_base": can_reset_to_base,
            "batches": batches,
        })
    }

    pub fn rollback_translations(&mut self, body: &Value) -> Result<Value, String> {
        self.ensure_extra_logistics_schema();
        let mode = body.get("mode").and_then(Value::as_str).unwrap_or("undo_latest");
        let mut restored = 0usize;
        if mode == "reset_base" {
            restored = self
                .conn
                .execute("UPDATE items SET ko = base_ko WHERE base_ko != '' AND ko != base_ko", [])
                .unwrap_or(0);
            self.set_setting("loc_hash", "");
            self.set_setting("loc_source", "");
            self.set_setting("loc_mode", "");
            self.set_setting("loc_selected_path", "");
            self.set_setting("loc_selected_name", "");
            self.set_setting("loc_selected_entry", "");
            self.set_setting("loc_origin", "");
            self.set_setting("loc_last_summary", "");
        } else {
            let target_sha: Option<String> = body
                .get("target_sha")
                .and_then(Value::as_str)
                .filter(|s| !s.is_empty())
                .map(String::from)
                .or_else(|| {
                    self.conn
                        .query_row(
                            "SELECT hash FROM translation_history WHERE hash != '' ORDER BY rowid DESC LIMIT 1",
                            [],
                            |r| r.get(0),
                        )
                        .optional()
                        .ok()
                        .flatten()
                });
            if let Some(sha) = target_sha {
                let mut pairs: Vec<(String, String)> = Vec::new();
                if let Ok(mut stmt) = self.conn.prepare("SELECT id, old FROM translation_history WHERE hash=?1") {
                    if let Ok(rows) = stmt.query_map(params![sha], |r| Ok((r.get(0)?, r.get(1)?))) {
                        pairs.extend(rows.flatten());
                    }
                }
                for (iid, old_ko) in pairs {
                    if !old_ko.is_empty() {
                        restored += self
                            .conn
                            .execute("UPDATE items SET ko=?1 WHERE id=?2", params![old_ko, iid])
                            .unwrap_or(0);
                    }
                }
            }
        }
        self.refresh_catalog_cache();
        Ok(json!({
            "ok": true,
            "restored_count": restored,
            "history": self.get_translation_history_json(),
            "message": format!("번역 명칭 {restored}종 복원 완료 (개인 재고·퀘스트·별칭 100% 보존)"),
        }))
    }

    pub fn export_personal_backup_json(&self) -> Value {
        let profiles = self.list_profiles();
        let mut inv = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT profile_id, item_id, location, owned_qty, shared_usable, source
             FROM HA_StashInventory WHERE owned_qty >= 0",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(json!({
                    "profile_id": r.get::<_, i64>(0)?,
                    "item_id": r.get::<_, String>(1)?,
                    "location": r.get::<_, String>(2)?,
                    "owned_qty": r.get::<_, i64>(3)?,
                    "shared_usable": r.get::<_, i64>(4)?,
                    "source": r.get::<_, String>(5)?,
                }))
            }) {
                inv.extend(rows.flatten());
            }
        }
        let mut safe_pocket_by_profile = serde_json::Map::new();
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT k, v FROM settings WHERE k LIKE 'stash.safe_pocket.p%.v1'")
        {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
            }) {
                for (k, v) in rows.flatten() {
                    if let Some(pid_part) = k
                        .strip_prefix("stash.safe_pocket.p")
                        .and_then(|s| s.strip_suffix(".v1"))
                    {
                        if let Ok(parsed) = serde_json::from_str::<Value>(&v) {
                            safe_pocket_by_profile.insert(pid_part.to_string(), parsed);
                        }
                    }
                }
            }
        }
        let mut prefs = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT profile_id, item_id, custom_target_qty, locked, recipe_known, manual_rule, memo
             FROM HA_ProfilePreference",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(json!({
                    "profile_id": r.get::<_, i64>(0)?,
                    "item_id": r.get::<_, String>(1)?,
                    "custom_target_qty": r.get::<_, Option<i64>>(2)?,
                    "locked": r.get::<_, i64>(3)?,
                    "recipe_known": r.get::<_, i64>(4)?,
                    "manual_rule": r.get::<_, String>(5)?,
                    "memo": r.get::<_, String>(6)?,
                }))
            }) {
                prefs.extend(rows.flatten());
            }
        }
        let mut quests = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT profile_id, quest_id, status, manual_confirmed FROM HA_UserQuestProgress",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(json!({
                    "profile_id": r.get::<_, i64>(0)?,
                    "quest_id": r.get::<_, String>(1)?,
                    "status": r.get::<_, String>(2)?,
                    "manual_confirmed": r.get::<_, i64>(3)?,
                }))
            }) {
                quests.extend(rows.flatten());
            }
        }
        let mut skills = Vec::new();
        if let Ok(mut stmt) =
            self.conn
                .prepare("SELECT profile_id, skill_id, current_rank FROM HA_UserSkill")
        {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(json!({
                    "profile_id": r.get::<_, i64>(0)?,
                    "skill_id": r.get::<_, String>(1)?,
                    "current_rank": r.get::<_, i64>(2)?,
                }))
            }) {
                skills.extend(rows.flatten());
            }
        }
        let mut profs = Vec::new();
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT profile_id, name, level FROM HA_professions")
        {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(json!({
                    "profile_id": r.get::<_, i64>(0)?,
                    "name": r.get::<_, String>(1)?,
                    "level": r.get::<_, i64>(2)?,
                }))
            }) {
                profs.extend(rows.flatten());
            }
        }
        let mut bookmarks = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT profile_id, map_key, category, label, color_hex, pos_x, pos_y, related_quest_id, memo, source FROM HA_MapBookmark",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(json!({
                    "profile_id": r.get::<_, i64>(0)?,
                    "map_key": r.get::<_, String>(1)?,
                    "category": r.get::<_, String>(2)?,
                    "label": r.get::<_, String>(3)?,
                    "color_hex": r.get::<_, String>(4)?,
                    "pos_x": r.get::<_, f64>(5)?,
                    "pos_y": r.get::<_, f64>(6)?,
                    "related_quest_id": r.get::<_, Option<String>>(7)?.unwrap_or_default(),
                    "memo": r.get::<_, String>(8)?,
                    "source": r.get::<_, String>(9)?,
                }))
            }) {
                bookmarks.extend(rows.flatten());
            }
        }
        let mut objective_progress = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT profile_id, objective_id, quest_id, required_qty, submitted_qty, game_progress_qty,
                    status, manual_confirmed, conflict_flag, conflict_detail, last_source
             FROM HA_UserObjectiveProgress",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(json!({
                    "profile_id": r.get::<_, i64>(0)?,
                    "objective_id": r.get::<_, String>(1)?,
                    "quest_id": r.get::<_, String>(2)?,
                    "required_qty": r.get::<_, Option<i64>>(3)?,
                    "submitted_qty": r.get::<_, i64>(4)?,
                    "game_progress_qty": r.get::<_, Option<i64>>(5)?,
                    "status": r.get::<_, String>(6)?,
                    "manual_confirmed": r.get::<_, i64>(7)?,
                    "conflict_flag": r.get::<_, i64>(8)?,
                    "conflict_detail": r.get::<_, String>(9)?,
                    "last_source": r.get::<_, String>(10)?,
                }))
            }) {
                objective_progress.extend(rows.flatten());
            }
        }
        let mut equipment_checklist = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT profile_id, item_id, owned_count, is_recipe_unlocked, is_wishlist, priority_rank, COALESCE(personal_note, '')
             FROM HA_EquipmentChecklist",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(json!({
                    "profile_id": r.get::<_, i64>(0)?,
                    "item_id": r.get::<_, String>(1)?,
                    "owned_count": r.get::<_, i64>(2)?,
                    "is_recipe_unlocked": r.get::<_, i64>(3)?,
                    "is_wishlist": r.get::<_, i64>(4)?,
                    "priority_rank": r.get::<_, i64>(5)?,
                    "personal_note": r.get::<_, String>(6)?,
                }))
            }) {
                equipment_checklist.extend(rows.flatten());
            }
        }
        let mut custom_items = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT item_id, en, ko, category, rarity, price, stack, tier, quests_json, aliases_json
             FROM HA_CustomItem",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(json!({
                    "item_id": r.get::<_, String>(0)?,
                    "en": r.get::<_, String>(1)?,
                    "ko": r.get::<_, String>(2)?,
                    "category": r.get::<_, String>(3)?,
                    "rarity": r.get::<_, String>(4)?,
                    "price": r.get::<_, i64>(5)?,
                    "stack": r.get::<_, i64>(6)?,
                    "tier": r.get::<_, String>(7)?,
                    "quests_json": r.get::<_, String>(8)?,
                    "aliases_json": r.get::<_, String>(9)?,
                }))
            }) {
                custom_items.extend(rows.flatten());
            }
        }
        let mut raids = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT profile_id, seen, area, outcome, revenue, cost, COALESCE(settlement_id, '')
             FROM HA_raids ORDER BY id ASC",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(json!({
                    "profile_id": r.get::<_, i64>(0)?,
                    "seen": r.get::<_, String>(1)?,
                    "area": r.get::<_, String>(2)?,
                    "outcome": r.get::<_, String>(3)?,
                    "revenue": r.get::<_, i64>(4)?,
                    "cost": r.get::<_, i64>(5)?,
                    "settlement_id": r.get::<_, String>(6)?,
                }))
            }) {
                raids.extend(rows.flatten());
            }
        }
        let mut trader_rep_by_profile = serde_json::Map::new();
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT k, v FROM settings WHERE k LIKE 'profile.trader_reputation.p%.v1'")
        {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
            }) {
                for (k, v) in rows.flatten() {
                    if let Some(rest) = k.strip_prefix("profile.trader_reputation.p") {
                        if let Some(pid_s) = rest.strip_suffix(".v1") {
                            if let Ok(parsed) = serde_json::from_str::<Value>(&v) {
                                trader_rep_by_profile.insert(pid_s.to_string(), parsed);
                            }
                        }
                    }
                }
            }
        }
        let cosmetics_vec = self.list_cosmetics_vec(Some("all"));
        json!({
            "format": "play_assistant.personal_backup.v1",
            "schema": "play_assistant.personal_backup.v1",
            "format_version": 1,
            "app_version": ENGINE_VERSION,
            "game_id": self.spec.game_id,
            "active_profile_id": self.active_profile().profile_id,
            "profiles": profiles,
            "stash_inventory": inv,
            "safe_pocket": Value::Object(safe_pocket_by_profile),
            "trader_reputations": Value::Object(trader_rep_by_profile),
            "profile_preferences": prefs,
            "quest_progress": quests,
            "objective_progress": objective_progress,
            "user_skills": skills,
            "professions": profs,
            "equipment_checklist": equipment_checklist,
            "map_bookmarks": bookmarks,
            "raids": raids,
            "cosmetics": cosmetics_vec,
            "custom_items": custom_items,
            "backup_counts": {
                "profiles": profiles.len(),
                "stash_inventory": inv.len(),
                "profile_preferences": prefs.len(),
                "quest_progress": quests.len(),
                "objective_progress": objective_progress.len(),
                "user_skills": skills.len(),
                "professions": profs.len(),
                "equipment_checklist": equipment_checklist.len(),
                "map_bookmarks": bookmarks.len(),
                "raids": raids.len(),
                "cosmetics": cosmetics_vec.len(),
                "custom_items": custom_items.len(),
            },
            "vision_templates": {
                "square": self.get_setting("vision_v2.templates.v1", "[]"),
                "wide": self.get_setting("vision_v2.wide_templates.v1", "[]"),
                "legacy_tooltips": self.get_setting("slot.tooltips.v1", "{}"),
                "legacy_icons": self.get_setting("slot.icons.v1", "{}"),
            }
        })
    }

    fn create_consistent_online_backup(&self) -> Result<std::path::PathBuf, String> {
        let ts = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_millis())
            .unwrap_or(0);
        let bak_path = self
            .db_path
            .with_extension(format!("sqlite3.bak_before_import_{ts}"));
        if bak_path.exists() {
            let _ = std::fs::remove_file(&bak_path);
        }
        {
            let mut dst = Connection::open(&bak_path)
                .map_err(|e| format!("사전 백업 파일 생성 실패 ({}): {e}", bak_path.display()))?;
            let backup = Backup::new(&self.conn, &mut dst)
                .map_err(|e| format!("SQLite 온라인 백업 초기화 실패: {e}"))?;
            backup
                .run_to_completion(256, Duration::ZERO, None)
                .map_err(|e| format!("SQLite 온라인 백업 실행 실패: {e}"))?;
        }
        let verify_conn = Connection::open(&bak_path)
            .map_err(|e| format!("사전 백업 무결성 열기 실패: {e}"))?;
        let tbl_cnt: i64 = verify_conn
            .query_row(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'",
                [],
                |r| r.get(0),
            )
            .map_err(|e| format!("사전 백업 테이블 검증 실패: {e}"))?;
        if tbl_cnt <= 0 {
            return Err("사전 백업 검증 실패: 테이블이 0개인 불완전 백업이 감지되어 복원을 중단했습니다.".into());
        }
        Ok(bak_path)
    }

    pub fn import_personal_backup_json(&mut self, body: &Value) -> Result<Value, String> {
        let mode = body
            .get("mode")
            .and_then(Value::as_str)
            .unwrap_or("merge")
            .trim()
            .to_lowercase();
        if !matches!(mode.as_str(), "merge" | "replace") {
            return Err(format!("지원하지 않는 백업 복원 모드입니다: '{mode}'"));
        }
        let backup = body.get("backup").filter(|v| v.is_object()).unwrap_or(body);
        let fmt_ok = backup.get("format").and_then(Value::as_str)
            == Some("play_assistant.personal_backup.v1")
            || backup.get("schema").and_then(Value::as_str)
                == Some("play_assistant.personal_backup.v1");
        if !fmt_ok {
            return Err("유효한 Play Assistant 개인 백업 JSON 포맷이 아닙니다.".into());
        }
        let backup_gid = backup
            .get("game_id")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim();
        if backup_gid.is_empty() || !backup_gid.eq_ignore_ascii_case(&self.spec.game_id) {
            return Err(format!(
                "백업 게임 불일치: '{}' 게임의 백업은 현재 활성 게임('{}')에 복원할 수 없습니다.",
                backup_gid, self.spec.game_id
            ));
        }

        let tables_obj = backup.get("tables").and_then(Value::as_object);
        let get_arr = |top_key: &str, legacy_table_key: &str| -> Option<&Vec<Value>> {
            backup
                .get(top_key)
                .and_then(Value::as_array)
                .or_else(|| tables_obj.and_then(|t| t.get(legacy_table_key)).and_then(Value::as_array))
        };

        // Pre-validate payload completeness BEFORE creating backup or mutating ANY table!
        if mode == "replace" {
            let profs_opt = get_arr("profiles", "HA_UserProfile");
            let inv_opt = get_arr("stash_inventory", "HA_StashInventory");
            let prefs_opt = get_arr("profile_preferences", "HA_ProfilePreference");
            let quests_opt = get_arr("quest_progress", "HA_UserQuestProgress");
            if profs_opt.is_none() || inv_opt.is_none() || prefs_opt.is_none() || quests_opt.is_none() {
                return Err(
                    "불완전한 백업 문서입니다: replace 복원에는 profiles, stash_inventory, profile_preferences, quest_progress 섹션이 모두 포함되어야 합니다."
                        .into(),
                );
            }
            if profs_opt.map(|a| a.is_empty()).unwrap_or(true) {
                return Err(
                    "불완전한 백업 문서입니다: replace 복원의 profiles 목록이 비어 있어 기존 데이터를 덮어쓸 수 없습니다."
                        .into(),
                );
            }
        } else {
            let has_any_section = [
                ("profiles", "HA_UserProfile"),
                ("stash_inventory", "HA_StashInventory"),
                ("profile_preferences", "HA_ProfilePreference"),
                ("quest_progress", "HA_UserQuestProgress"),
                ("objective_progress", "HA_UserObjectiveProgress"),
                ("user_skills", "HA_UserSkill"),
                ("professions", "HA_professions"),
                ("equipment_checklist", "HA_EquipmentChecklist"),
                ("map_bookmarks", "HA_MapBookmark"),
                ("raids", "HA_raids"),
                ("cosmetics", "HA_CosmeticSchema"),
                ("custom_items", "HA_CustomItem"),
            ]
            .iter()
            .any(|(tk, lk)| get_arr(tk, lk).is_some())
                || backup.get("safe_pocket").and_then(Value::as_object).is_some()
                || backup.get("trader_reputations").and_then(Value::as_object).is_some()
                || backup.get("vision_templates").and_then(Value::as_object).is_some();
            if !has_any_section {
                return Err("복원할 데이터 섹션이 없는 빈 백업 문서입니다.".into());
            }
        }

        let bak_path = self.create_consistent_online_backup()?;

        let tx = self
            .conn
            .transaction()
            .map_err(|e| format!("백업 복원 트랜잭션 시작 실패: {e}"))?;

        if mode == "replace" {
            for sql in [
                "DELETE FROM HA_StashInventory",
                "DELETE FROM HA_ProfilePreference",
                "DELETE FROM HA_UserQuestProgress",
                "DELETE FROM HA_UserObjectiveProgress",
                "DELETE FROM HA_UserSkill",
                "DELETE FROM HA_EquipmentChecklist",
                "DELETE FROM HA_MapBookmark",
                "DELETE FROM HA_professions",
                "DELETE FROM HA_raids",
                "DELETE FROM settings WHERE k LIKE 'stash.safe_pocket.p%.v1'",
                "DELETE FROM settings WHERE k LIKE 'profile.trader_reputation.p%.v1'",
                "DELETE FROM settings WHERE k LIKE 'stash.raid_undo_log.p%.v1'",
            ] {
                tx.execute(sql, [])
                    .map_err(|e| format!("기존 데이터 초기화 실패: {e}"))?;
            }
        }

        if let Some(profs_arr) = get_arr("profiles", "HA_UserProfile") {
            if !profs_arr.is_empty() {
                if mode == "replace" {
                    tx.execute("DELETE FROM HA_UserProfile", [])
                        .map_err(|e| format!("프로필 교체 초기화 실패: {e}"))?;
                }
                for p in profs_arr {
                    let Some(pid) = p.get("profile_id").and_then(Value::as_i64) else {
                        continue;
                    };
                    let pname = p
                        .get("profile_name")
                        .and_then(Value::as_str)
                        .unwrap_or("기본 프로필");
                    let ck = p
                        .get("character_key")
                        .and_then(Value::as_str)
                        .unwrap_or(&self.spec.rules.default_character_key);
                    let clv = p
                        .get("character_level")
                        .and_then(Value::as_i64)
                        .unwrap_or(1)
                        .clamp(1, 100);
                    let mp = p
                        .get("mastery_points")
                        .and_then(Value::as_i64)
                        .unwrap_or(0)
                        .max(0);
                    let bid = p
                        .get("active_build_id")
                        .and_then(Value::as_str)
                        .unwrap_or("farming_efficiency");
                    let p1 = p.get("primary_profession").and_then(Value::as_str).unwrap_or("");
                    let l1 = p.get("primary_prof_level").and_then(Value::as_i64).unwrap_or(1).max(0);
                    let p2 = p.get("secondary_profession").and_then(Value::as_str).unwrap_or("");
                    let l2 = p.get("secondary_prof_level").and_then(Value::as_i64).unwrap_or(1).max(0);
                    let is_act = p
                        .get("is_active")
                        .and_then(|v| v.as_bool().or_else(|| v.as_i64().map(|n| n != 0)))
                        .unwrap_or(false);
                    tx.execute(
                        "INSERT OR REPLACE INTO HA_UserProfile(
                             profile_id, profile_name, character_key, character_level, mastery_points,
                             active_build_id, primary_profession, primary_prof_level,
                             secondary_profession, secondary_prof_level, is_active, updated_at
                         ) VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, datetime('now'))",
                        params![pid, pname, ck, clv, mp, bid, p1, l1, p2, l2, i64::from(is_act)],
                    )
                    .map_err(|e| format!("프로필 복원 실패: {e}"))?;
                }
                if let Some(act_id) = backup.get("active_profile_id").and_then(Value::as_i64) {
                    tx.execute(
                        "INSERT OR REPLACE INTO settings(k, v) VALUES('profile.active_id', ?1)",
                        params![act_id.to_string()],
                    )
                    .map_err(|e| e.to_string())?;
                }
            }
        }

        let mut imported_inv = 0usize;
        if let Some(inv) = get_arr("stash_inventory", "HA_StashInventory") {
            for r in inv {
                let pid = r.get("profile_id").and_then(Value::as_i64).unwrap_or(1);
                let iid = r.get("item_id").and_then(Value::as_str).unwrap_or("");
                let loc = r.get("location").and_then(Value::as_str).unwrap_or("stash");
                let qty = r.get("owned_qty").and_then(Value::as_i64).unwrap_or(0).max(0);
                let su = r.get("shared_usable").and_then(Value::as_i64).unwrap_or(0);
                if !iid.is_empty() {
                    tx.execute(
                        "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, shared_usable, source, updated_at)
                         VALUES(?1, ?2, ?3, ?4, ?5, 'backup_import', datetime('now'))",
                        params![pid, iid, loc, qty, i64::from(su != 0)],
                    )
                    .map_err(|e| format!("창고/가방 재고 복원 실패: {e}"))?;
                    imported_inv += 1;
                }
            }
        }

        let mut imported_pocket = 0usize;
        if let Some(sp_obj) = backup.get("safe_pocket").and_then(Value::as_object) {
            for (pid_str, val) in sp_obj {
                let Some(in_map) = val.as_object() else { continue };
                let key = format!("stash.safe_pocket.p{pid_str}.v1");
                let mut target_map: HashMap<String, i64> = if mode == "merge" {
                    tx.query_row("SELECT v FROM settings WHERE k=?1", params![key], |r| {
                        r.get::<_, String>(0)
                    })
                    .optional()
                    .ok()
                    .flatten()
                    .and_then(|s| serde_json::from_str(&s).ok())
                    .unwrap_or_default()
                } else {
                    HashMap::new()
                };
                for (iid, qv) in in_map {
                    if let Some(q) = qv.as_i64().filter(|&n| n > 0) {
                        target_map.insert(iid.clone(), q);
                        imported_pocket += 1;
                    } else if mode == "replace" {
                        target_map.remove(iid);
                    }
                }
                let ser = serde_json::to_string(&target_map).unwrap_or_else(|_| "{}".into());
                tx.execute(
                    "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                    params![key, ser],
                )
                .map_err(|e| format!("안전 포켓 복원 실패: {e}"))?;
            }
        }
        if let Some(legacy_settings) = tables_obj
            .and_then(|t| t.get("settings"))
            .and_then(Value::as_array)
        {
            for srow in legacy_settings {
                let k = srow.get("k").and_then(Value::as_str).unwrap_or("");
                let v = srow.get("v").and_then(Value::as_str).unwrap_or("");
                if k.starts_with("stash.safe_pocket.p") {
                    tx.execute(
                        "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                        params![k, v],
                    )
                    .map_err(|e| e.to_string())?;
                    imported_pocket += 1;
                }
            }
        }
        if let Some(tr_obj) = backup.get("trader_reputations").and_then(Value::as_object) {
            for (pid_str, val) in tr_obj {
                if !val.is_object() {
                    continue;
                }
                let key = format!("profile.trader_reputation.p{pid_str}.v1");
                if let Ok(ser) = serde_json::to_string(val) {
                    tx.execute(
                        "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                        params![key, ser],
                    )
                    .map_err(|e| format!("상인 평판 복원 실패: {e}"))?;
                }
            }
        }

        if let Some(prefs) = get_arr("profile_preferences", "HA_ProfilePreference") {
            for r in prefs {
                let pid = r.get("profile_id").and_then(Value::as_i64).unwrap_or(1);
                let iid = r.get("item_id").and_then(Value::as_str).unwrap_or("");
                let tgt = r
                    .get("custom_target_qty")
                    .and_then(Value::as_i64)
                    .filter(|&v| v >= 0);
                let lck = r
                    .get("locked")
                    .and_then(|v| v.as_i64().or_else(|| v.as_bool().map(i64::from)))
                    .unwrap_or(0);
                let rec = r
                    .get("recipe_known")
                    .and_then(|v| v.as_i64().or_else(|| v.as_bool().map(i64::from)))
                    .unwrap_or(0);
                let rule = r.get("manual_rule").and_then(Value::as_str).unwrap_or("AUTO");
                let memo = r.get("memo").and_then(Value::as_str).unwrap_or("");
                if !iid.is_empty() {
                    tx.execute(
                        "INSERT OR REPLACE INTO HA_ProfilePreference(profile_id, item_id, custom_target_qty, locked, recipe_known, manual_rule, memo, updated_at)
                         VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, datetime('now'))",
                        params![pid, iid, tgt, i64::from(lck != 0), i64::from(rec != 0), rule, memo],
                    )
                    .map_err(|e| format!("개인 보호/목표 복원 실패: {e}"))?;
                }
            }
        }

        let mut imported_q = 0usize;
        if let Some(qs) = get_arr("quest_progress", "HA_UserQuestProgress") {
            for r in qs {
                let pid = r.get("profile_id").and_then(Value::as_i64).unwrap_or(1);
                let qid = r.get("quest_id").and_then(Value::as_str).unwrap_or("");
                let st = r.get("status").and_then(Value::as_str).unwrap_or("in_progress");
                let mc = r.get("manual_confirmed").and_then(Value::as_i64).unwrap_or(1);
                if !qid.is_empty() {
                    tx.execute(
                        "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source, updated_at)
                         VALUES(?1, ?2, ?3, ?4, 'backup_import', datetime('now'))",
                        params![pid, qid, st, i64::from(mc != 0)],
                    )
                    .map_err(|e| format!("의뢰 진행도 복원 실패: {e}"))?;
                    imported_q += 1;
                }
            }
        }

        if let Some(sks) = get_arr("user_skills", "HA_UserSkill") {
            for r in sks {
                let pid = r.get("profile_id").and_then(Value::as_i64).unwrap_or(1);
                let sid = r.get("skill_id").and_then(Value::as_str).unwrap_or("");
                let rk = r.get("current_rank").and_then(Value::as_i64).unwrap_or(0).max(0);
                if !sid.is_empty() {
                    if mode == "replace" {
                        tx.execute(
                            "INSERT OR REPLACE INTO HA_UserSkill(profile_id, skill_id, current_rank, updated_at)
                             VALUES(?1, ?2, ?3, datetime('now'))",
                            params![pid, sid, rk],
                        )
                        .map_err(|e| format!("숙련 스킬 복원 실패: {e}"))?;
                    } else {
                        tx.execute(
                            "INSERT OR REPLACE INTO HA_UserSkill(profile_id, skill_id, current_rank, updated_at)
                             VALUES(?1, ?2, MAX(?3, COALESCE((SELECT current_rank FROM HA_UserSkill WHERE profile_id=?1 AND skill_id=?2), 0)), datetime('now'))",
                            params![pid, sid, rk],
                        )
                        .map_err(|e| format!("숙련 스킬 병합 실패: {e}"))?;
                    }
                }
            }
        }

        if let Some(profs) = get_arr("professions", "HA_professions") {
            for r in profs {
                let pid = r.get("profile_id").and_then(Value::as_i64).unwrap_or(1);
                let nm = r.get("name").and_then(Value::as_str).unwrap_or("");
                let lv = r.get("level").and_then(Value::as_i64).unwrap_or(1).max(0);
                if !nm.is_empty() {
                    tx.execute(
                        "INSERT OR REPLACE INTO HA_professions(profile_id, name, level) VALUES(?1, ?2, ?3)",
                        params![pid, nm, lv],
                    )
                    .map_err(|e| format!("직업 복원 실패: {e}"))?;
                }
            }
        }

        if let Some(bms) = get_arr("map_bookmarks", "HA_MapBookmark") {
            for r in bms {
                let pid = r.get("profile_id").and_then(Value::as_i64).unwrap_or(0);
                let mk = r.get("map_key").and_then(Value::as_str).unwrap_or("");
                let cat = r.get("category").and_then(Value::as_str).unwrap_or("bookmark");
                let lbl = r.get("label").and_then(Value::as_str).unwrap_or("");
                let col = r.get("color_hex").and_then(Value::as_str).unwrap_or("#FF4757");
                let px = r.get("pos_x").and_then(Value::as_f64).unwrap_or(0.5);
                let py = r.get("pos_y").and_then(Value::as_f64).unwrap_or(0.5);
                let rq = r.get("related_quest_id").and_then(Value::as_str).unwrap_or("");
                let memo = r.get("memo").and_then(Value::as_str).unwrap_or("");
                let src = r.get("source").and_then(Value::as_str).unwrap_or("user_bookmark");
                if !mk.is_empty() {
                    tx.execute(
                        "INSERT INTO HA_MapBookmark(profile_id, map_key, category, label, color_hex, pos_x, pos_y, related_quest_id, memo, source)
                         VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10)",
                        params![pid, mk, cat, lbl, col, px, py, rq, memo, src],
                    )
                    .map_err(|e| format!("지도 북마크 복원 실패: {e}"))?;
                }
            }
        }

        if let Some(raids_arr) = get_arr("raids", "HA_raids") {
            for r in raids_arr {
                let pid = r.get("profile_id").and_then(Value::as_i64).unwrap_or(1);
                let seen = r.get("seen").and_then(Value::as_str).unwrap_or("");
                let area = r.get("area").and_then(Value::as_str).unwrap_or("");
                let outc = r.get("outcome").and_then(Value::as_str).unwrap_or("탈출");
                let rev = r.get("revenue").and_then(Value::as_i64).unwrap_or(0);
                let cost = r.get("cost").and_then(Value::as_i64).unwrap_or(0);
                let sid = r.get("settlement_id").and_then(Value::as_str).unwrap_or("");
                tx.execute(
                    "INSERT OR IGNORE INTO HA_raids(profile_id, seen, area, outcome, revenue, cost, settlement_id)
                     VALUES(?1, CASE WHEN ?2='' THEN datetime('now') ELSE ?2 END, ?3, ?4, ?5, ?6, ?7)",
                    params![pid, seen, area, outc, rev, cost, sid],
                )
                .map_err(|e| format!("원정 기록 복원 실패: {e}"))?;
            }
        }

        let mut imported_obj = 0usize;
        if let Some(objs) = get_arr("objective_progress", "HA_UserObjectiveProgress") {
            for r in objs {
                let pid = r.get("profile_id").and_then(Value::as_i64).unwrap_or(1);
                let oid = r.get("objective_id").and_then(Value::as_str).unwrap_or("");
                let qid = r.get("quest_id").and_then(Value::as_str).unwrap_or("");
                let req_q = r.get("required_qty").and_then(Value::as_i64);
                let sub_q = r.get("submitted_qty").and_then(Value::as_i64).unwrap_or(0).max(0);
                let gp_q = r.get("game_progress_qty").and_then(Value::as_i64);
                let st = r.get("status").and_then(Value::as_str).unwrap_or("in_progress");
                let mc = r.get("manual_confirmed").and_then(Value::as_i64).unwrap_or(0);
                let cf = r.get("conflict_flag").and_then(Value::as_i64).unwrap_or(0);
                let cd = r.get("conflict_detail").and_then(Value::as_str).unwrap_or("");
                let ls = r.get("last_source").and_then(Value::as_str).unwrap_or("backup_import");
                if !oid.is_empty() && !qid.is_empty() {
                    tx.execute(
                        "INSERT OR REPLACE INTO HA_UserObjectiveProgress(
                             profile_id, objective_id, quest_id, required_qty, submitted_qty,
                             game_progress_qty, status, manual_confirmed, conflict_flag,
                             conflict_detail, last_source, updated_at
                         ) VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, datetime('now'))",
                        params![pid, oid, qid, req_q, sub_q, gp_q, st, i64::from(mc != 0), i64::from(cf != 0), cd, ls],
                    )
                    .map_err(|e| format!("세부 목표 진행도 복원 실패: {e}"))?;
                    imported_obj += 1;
                }
            }
        }

        if let Some(ec_arr) = get_arr("equipment_checklist", "HA_EquipmentChecklist") {
            for r in ec_arr {
                let pid = r.get("profile_id").and_then(Value::as_i64).unwrap_or(1);
                let iid = r.get("item_id").and_then(Value::as_str).unwrap_or("");
                let oc = r.get("owned_count").and_then(Value::as_i64).unwrap_or(0).max(0);
                let ru = r.get("is_recipe_unlocked").and_then(Value::as_i64).unwrap_or(0);
                let wl = r.get("is_wishlist").and_then(Value::as_i64).unwrap_or(0);
                let pr = r.get("priority_rank").and_then(Value::as_i64).unwrap_or(3);
                let pn = r.get("personal_note").and_then(Value::as_str).unwrap_or("");
                if !iid.is_empty() {
                    tx.execute(
                        "INSERT OR REPLACE INTO HA_EquipmentChecklist(
                             profile_id, item_id, owned_count, is_recipe_unlocked,
                             is_wishlist, priority_rank, personal_note, updated_at
                         ) VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, datetime('now'))",
                        params![pid, iid, oc, i64::from(ru != 0), i64::from(wl != 0), pr, pn],
                    )
                    .map_err(|e| format!("장비 체크리스트 복원 실패: {e}"))?;
                }
            }
        }

        if let Some(ci_arr) = get_arr("custom_items", "HA_CustomItem") {
            for r in ci_arr {
                let iid = r.get("item_id").and_then(Value::as_str).unwrap_or("");
                if iid.is_empty() {
                    continue;
                }
                let en = r.get("en").and_then(Value::as_str).unwrap_or(iid);
                let ko = r.get("ko").and_then(Value::as_str).unwrap_or(en);
                let cat = r.get("category").and_then(Value::as_str).unwrap_or("Misc");
                let rar = r.get("rarity").and_then(Value::as_str).unwrap_or("Common");
                let pr = r.get("price").and_then(Value::as_i64).unwrap_or(0).max(0);
                let stk = r.get("stack").and_then(Value::as_i64).unwrap_or(1).max(1);
                let tier = r.get("tier").and_then(Value::as_str).unwrap_or("");
                let qj = r.get("quests_json").and_then(Value::as_str).unwrap_or("[]");
                let aj = r.get("aliases_json").and_then(Value::as_str).unwrap_or("[]");
                tx.execute(
                    "INSERT OR REPLACE INTO HA_CustomItem(item_id, en, ko, category, rarity, price, stack, tier, quests_json, aliases_json, updated_at)
                     VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, datetime('now'))",
                    params![iid, en, ko, cat, rar, pr, stk, tier, qj, aj],
                )
                .map_err(|e| format!("커스텀 아이템 복원 실패: {e}"))?;
            }
        }

        if let Some(cos_arr) = get_arr("cosmetics", "HA_CosmeticSchema") {
            if mode == "replace" {
                let _ = tx.execute("DELETE FROM HA_CosmeticRequirement", []);
                let _ = tx.execute("DELETE FROM HA_CosmeticSchema", []);
            }
            for c in cos_arr {
                let sid = c.get("schema_id").and_then(Value::as_str).unwrap_or("");
                if sid.is_empty() {
                    continue;
                }
                let ck = c.get("character_key").and_then(Value::as_str).unwrap_or("all");
                let stype = c.get("slot_type").and_then(Value::as_str).unwrap_or("body");
                let nko = c.get("name_ko").and_then(Value::as_str).unwrap_or(sid);
                let nen = c.get("name_en").and_then(Value::as_str).unwrap_or(nko);
                let stat = c.get("status").and_then(Value::as_str).unwrap_or("discovered");
                let ulv = c.get("unlock_level").and_then(Value::as_i64);
                let snote = c.get("source_note").and_then(Value::as_str).unwrap_or("");
                tx.execute(
                    "INSERT OR REPLACE INTO HA_CosmeticSchema(schema_id, character_key, slot_type, name_ko, name_en, status, unlock_level, source_note, updated_at)
                     VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, datetime('now'))",
                    params![sid, ck, stype, nko, nen, stat, ulv, snote],
                )
                .map_err(|e| format!("외형 스킨 복원 실패: {e}"))?;
                if let Some(reqs) = c
                    .get("requirements")
                    .or_else(|| c.get("ingredients"))
                    .and_then(Value::as_array)
                {
                    for rq in reqs {
                        let iid = rq.get("item_id").and_then(Value::as_str).unwrap_or("");
                        if iid.is_empty() {
                            continue;
                        }
                        let need = rq.get("required_qty").and_then(Value::as_i64).unwrap_or(1).max(1);
                        let sub = rq.get("submitted_qty").and_then(Value::as_i64).unwrap_or(0).max(0);
                        tx.execute(
                            "INSERT OR REPLACE INTO HA_CosmeticRequirement(schema_id, item_id, required_qty, submitted_qty)
                             VALUES(?1, ?2, ?3, ?4)",
                            params![sid, iid, need, sub],
                        )
                        .map_err(|e| format!("외형 재료 복원 실패: {e}"))?;
                    }
                }
            }
        }

        if let Some(vt) = backup.get("vision_templates").and_then(Value::as_object) {
            if mode == "replace" {
                for (jk, sk) in [
                    ("square", "vision_v2.templates.v1"),
                    ("wide", "vision_v2.wide_templates.v1"),
                    ("legacy_tooltips", "slot.tooltips.v1"),
                    ("legacy_icons", "slot.icons.v1"),
                ] {
                    if let Some(s) = vt.get(jk).and_then(Value::as_str) {
                        tx.execute(
                            "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                            params![sk, s],
                        )
                        .map_err(|e| e.to_string())?;
                    }
                }
            }
        }

        // Pre-commit integrity check: at least 1 profile must exist after replace
        let final_prof_cnt: i64 = tx
            .query_row("SELECT COUNT(*) FROM HA_UserProfile", [], |r| r.get(0))
            .map_err(|e| format!("복원 프로필 무결성 검사 실패: {e}"))?;
        if final_prof_cnt <= 0 {
            return Err("복원 무결성 검사 실패: 복원 후 프로필이 0건이어서 중단했습니다.".into());
        }

        tx.commit()
            .map_err(|e| format!("백업 복원 커밋 실패: {e}"))?;
        self.refresh_catalog_cache();
        self.profile_epoch += 1;
        self.bump_revision();

        Ok(json!({
            "ok": true,
            "mode": mode,
            "backup_saved_at": bak_path.display().to_string(),
            "imported_inventory": imported_inv,
            "imported_safe_pocket": imported_pocket,
            "imported_quests": imported_q,
            "imported_objectives": imported_obj,
            "message": format!(
                "개인 데이터 백업 {mode} 복원 완료 (재고 {imported_inv}건 · 안전포켓 {imported_pocket}건 · 퀘스트 {imported_q}건 · 세부 목표 {imported_obj}건)"
            ),
        }))
    }

    pub fn create_desktop_shortcut(&self) -> Result<Value, String> {
        let exe_path = std::env::current_exe().map_err(|e| format!("실행 파일 경로 확인 실패: {e}"))?;
        let work_dir = exe_path
            .parent()
            .map(|p| p.display().to_string())
            .unwrap_or_default();
        let exe_str = exe_path.display().to_string().replace('\'', "''");
        let wd_str = work_dir.replace('\'', "''");
        let ps = format!(
            "$ws = New-Object -ComObject WScript.Shell; $dt = [Environment]::GetFolderPath('Desktop'); $lnk = Join-Path $dt 'Play Assistant.lnk'; $s = $ws.CreateShortcut($lnk); $s.TargetPath = '{exe_str}'; $s.WorkingDirectory = '{wd_str}'; $s.IconLocation = '{exe_str},0'; $s.Save(); Write-Output $lnk"
        );
        let out = Command::new("powershell")
            .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &ps])
            .output()
            .map_err(|e| format!("바로가기 생성 실행 실패: {e}"))?;
        if !out.status.success() {
            return Err("바탕화면 바로가기 생성에 실패했습니다.".into());
        }
        let lnk_path = String::from_utf8_lossy(&out.stdout).trim().to_string();
        Ok(json!({
            "ok": true,
            "shortcut_path": lnk_path,
            "message": "바탕화면에 'Play Assistant' 1클릭 실행 아이콘을 생성했습니다.",
        }))
    }

    /// Resolves and validates declarative `floor_id -> floor_idx` mapping for a map (`v4.8.29`).
    /// - Primary field: `floor_idx`; legacy fallback: `floor_index`.
    /// - Rejects conflicting `floor_idx` vs `floor_index`, duplicate conflicting `floor_id`s,
    ///   non-zero `"surface"` floor index, or missing/zero index on non-surface floors.
    /// - Single-floor maps declared in `map_guides.json` without `dungeon_maps.json` entries
    ///   resolve cleanly to `{"surface": 0}`.
    pub fn resolve_map_floors(&self, map_id: &str) -> Result<HashMap<String, i32>, String> {
        let mid = map_id.trim().to_lowercase();
        if mid.is_empty() {
            return Err("지도 식별자(map_id)가 비어 있습니다.".into());
        }
        let declared = self.declared_maps();
        let dg_maps_obj = self
            .bundle
            .dungeon_maps
            .get("maps")
            .and_then(Value::as_object);
        let in_declared = declared.iter().any(|(id, _, _)| id.eq_ignore_ascii_case(&mid));
        let mcfg_opt = dg_maps_obj.and_then(|m| m.get(&mid));
        let has_catalog_maps = !declared.is_empty() || dg_maps_obj.is_some_and(|m| !m.is_empty());
        if has_catalog_maps && !in_declared && mcfg_opt.is_none() {
            return Err(format!("등록되지 않은 지도(map_id: '{mid}')입니다."));
        }

        let mut floor_rank: HashMap<String, i32> = HashMap::new();
        if let Some(mcfg) = mcfg_opt {
            if let Some(fls) = mcfg.get("floors").and_then(Value::as_array) {
                for (f_pos, fl) in fls.iter().enumerate() {
                    let fid = fl
                        .get("floor_id")
                        .and_then(Value::as_str)
                        .map(str::trim)
                        .unwrap_or("");
                    if fid.is_empty() {
                        return Err(format!(
                            "지도 '{mid}' 층 정의 #{f_pos}에 floor_id가 누락되었습니다."
                        ));
                    }
                    let idx_new = fl.get("floor_idx").and_then(Value::as_i64);
                    let idx_old = fl.get("floor_index").and_then(Value::as_i64);
                    if let (Some(a), Some(b)) = (idx_new, idx_old) {
                        if a != b {
                            return Err(format!(
                                "지도 '{mid}' 층 '{fid}'의 floor_idx({a})와 floor_index({b})가 일치하지 않습니다."
                            ));
                        }
                    }
                    let is_surface = fid == "surface";
                    let idx: i32 = match idx_new.or(idx_old) {
                        Some(raw_i) => {
                            let i = i32::try_from(raw_i).map_err(|_| {
                                format!("지도 '{mid}' 층 '{fid}'의 층 순번이 유효 범위를 벗어났습니다.")
                            })?;
                            if is_surface && i != 0 {
                                return Err(format!(
                                    "지도 '{mid}'의 지상층(surface) 순번은 0이어야 합니다(현재 {i})."
                                ));
                            }
                            if !is_surface && i == 0 {
                                return Err(format!(
                                    "지도 '{mid}'의 지하층('{fid}') 순번이 0으로 잘못 설정되었습니다."
                                ));
                            }
                            i
                        }
                        None => {
                            if is_surface {
                                0
                            } else {
                                return Err(format!(
                                    "지도 '{mid}'의 지하층('{fid}')에 floor_idx 순번이 누락되었습니다."
                                ));
                            }
                        }
                    };
                    if let Some(&prev) = floor_rank.get(fid) {
                        if prev != idx {
                            return Err(format!(
                                "지도 '{mid}'에 중복 정의된 층 '{fid}'의 순번({prev} vs {idx})이 충돌합니다."
                            ));
                        }
                    }
                    floor_rank.insert(fid.to_string(), idx);
                }
            }
        }
        if let Some(&s_idx) = floor_rank.get("surface") {
            if s_idx != 0 {
                return Err(format!(
                    "지도 '{mid}'의 지상층(surface) 순번은 0이어야 합니다(현재 {s_idx})."
                ));
            }
        } else {
            floor_rank.insert("surface".into(), 0);
        }
        Ok(floor_rank)
    }

    /// Pure read-only floor catalog endpoint helper (`GET /api/maps/{id}/floors`, `v4.8.30`).
    /// Strictly uses `&self` without mutating `active_map_id`, primary pins, or `db_revision`.
    pub fn get_map_floors_readonly_json(&self, map_id: &str) -> Result<Value, ApiMutationError> {
        let mid = map_id.trim().to_lowercase();
        if mid.is_empty() {
            return Err(ApiMutationError::BadRequest(
                "지도 식별자(map_id)가 비어 있습니다.".into(),
            ));
        }
        let declared = self.declared_maps();
        let dg_maps_obj = self
            .bundle
            .dungeon_maps
            .get("maps")
            .and_then(Value::as_object);
        let has_catalog_maps = !declared.is_empty() || dg_maps_obj.is_some_and(|m| !m.is_empty());
        if !has_catalog_maps {
            return Err(ApiMutationError::NotFound(
                "현재 게임 팩에 선언된 지도 정보가 없습니다.".into(),
            ));
        }
        let floor_rank = self
            .resolve_map_floors(&mid)
            .map_err(ApiMutationError::NotFound)?;
        let mut pairs: Vec<(String, i32)> = floor_rank.into_iter().collect();
        pairs.sort_by(|a, b| a.1.cmp(&b.1).then_with(|| a.0.cmp(&b.0)));
        let floor_ids: Vec<String> = pairs.iter().map(|(fid, _)| fid.clone()).collect();
        let ui_lang = self.ui_language();
        let dg_floors = self
            .bundle
            .dungeon_maps
            .get("maps")
            .and_then(|m| m.get(&mid))
            .and_then(|m| m.get("floors"))
            .and_then(Value::as_array);
        let floors_out: Vec<Value> = pairs
            .into_iter()
            .map(|(fid, fidx)| {
                let disp = dg_floors
                    .and_then(|arr| {
                        arr.iter().find(|f| {
                            f.get("floor_id").and_then(Value::as_str) == Some(fid.as_str())
                        })
                    })
                    .map(|fl| Self::pick_json_lang_str(fl, "name", &ui_lang).to_string())
                    .filter(|s| !s.is_empty())
                    .unwrap_or_else(|| {
                        if fid == "surface" {
                            match ui_lang.as_str() {
                                "en" => "Surface".into(),
                                "zh" => "地面".into(),
                                "ja" => "地上".into(),
                                _ => "지상 (Surface)".into(),
                            }
                        } else {
                            fid.clone()
                        }
                    });
                json!({
                    "floor_id": fid,
                    "floor_idx": fidx,
                    "display_name": disp,
                })
            })
            .collect();
        let mut declared_ids: Vec<String> = self
            .declared_maps()
            .into_iter()
            .map(|(id, _, _)| id)
            .collect();
        if let Some(dgm) = self.bundle.dungeon_maps.get("maps").and_then(Value::as_object) {
            for k in dgm.keys() {
                if !declared_ids.iter().any(|x| x.eq_ignore_ascii_case(k)) {
                    declared_ids.push(k.clone());
                }
            }
        }
        Ok(json!({
            "ok": true,
            "map_id": mid,
            "data_version": ENGINE_VERSION,
            "declared_maps": declared_ids,
            "floor_ids": floor_ids,
            "floors": floors_out,
        }))
    }

    /// Multi-Floor Floor-Aware TSP Route Optimizer (`v4.8.29`, 100% Game-Agnostic):
    /// Orders 1..=24 quest/item/key/bookmark nodes into a recommended open-TSP tour
    /// respecting dungeon entrance portals and vertical floor transitions, validating
    /// every coordinate (`-0.10..=1.02`) and `floor_id` atomically before mutating HUD state.
    pub fn optimize_map_route_json(&mut self, map_id: &str, body: &Value) -> Result<Value, String> {
        const MAX_ROUTE_NODES: usize = 24;
        const COORD_MIN: f64 = -0.10;
        const COORD_MAX: f64 = 1.02;

        if !self.spec.supports("maps") {
            return Err("현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.".into());
        }
        let mid = map_id.trim().to_lowercase();
        let floor_rank = self.resolve_map_floors(&mid)?;

        let raw_nodes = body
            .get("nodes")
            .and_then(Value::as_array)
            .ok_or_else(|| "최적화할 노드 목록(nodes 배열)이 필요합니다.".to_string())?;
        if raw_nodes.is_empty() {
            return Err("최소 1개 이상의 지점을 선택해 주세요 (nodes: 0곳).".into());
        }
        if raw_nodes.len() > MAX_ROUTE_NODES {
            return Err(format!(
                "선택 지점이 {}곳입니다. 경로 최적화·공유는 최대 {MAX_ROUTE_NODES}곳까지 지원합니다.",
                raw_nodes.len()
            ));
        }

        let parse_coord = |obj: &Value, key: &str, loc: &str| -> Result<f64, String> {
            let v = obj
                .get(key)
                .and_then(Value::as_f64)
                .filter(|x| x.is_finite())
                .ok_or_else(|| format!("{loc}.{key} 좌표가 유한한 숫자가 아닙니다."))?;
            if !(COORD_MIN..=COORD_MAX).contains(&v) {
                return Err(format!(
                    "{loc}.{key} 좌표({v:.5})가 허용 범위({COORD_MIN:.2}~{COORD_MAX:.2})를 벗어났습니다."
                ));
            }
            Ok(v)
        };

        let parse_floor = |obj: &Value, loc: &str| -> Result<(String, i32), String> {
            match obj.get("floor_id") {
                None | Some(Value::Null) => Ok(("surface".into(), 0)),
                Some(Value::String(s)) => {
                    let trimmed = s.trim();
                    if trimmed.is_empty() {
                        Ok(("surface".into(), 0))
                    } else if let Some(&idx) = floor_rank.get(trimmed) {
                        Ok((trimmed.to_string(), idx))
                    } else {
                        Err(format!(
                            "{loc}.floor_id('{trimmed}')는 지도 '{mid}'에 등록되지 않은 층입니다."
                        ))
                    }
                }
                Some(_) => Err(format!("{loc}.floor_id는 문자열이어야 합니다.")),
            }
        };

        let scale_m = self.effective_map_scale_meters(&mid).max(100.0);

        let mut entrances: Vec<(f64, f64)> = Vec::new();
        if let Some(mcfg) = self
            .bundle
            .dungeon_maps
            .get("maps")
            .and_then(|m| m.get(&mid))
        {
            if let Some(pins) = mcfg.get("tactical_pins").and_then(Value::as_array) {
                for tp in pins {
                    if tp.get("kind").and_then(Value::as_str) == Some("entrance") {
                        let Some(enx) = tp.get("nx").and_then(Value::as_f64).filter(|x| x.is_finite()) else {
                            continue;
                        };
                        let Some(eny) = tp.get("ny").and_then(Value::as_f64).filter(|y| y.is_finite()) else {
                            continue;
                        };
                        if (COORD_MIN..=COORD_MAX).contains(&enx)
                            && (COORD_MIN..=COORD_MAX).contains(&eny)
                            && !entrances
                                .iter()
                                .any(|&(px, py)| (px - enx).abs() < 1e-6 && (py - eny).abs() < 1e-6)
                        {
                            entrances.push((enx, eny));
                        }
                    }
                }
            }
        }

        #[derive(Clone)]
        struct RNode {
            label: String,
            nx: f64,
            ny: f64,
            floor_id: String,
            floor_idx: i32,
            kind: String,
            color_hex: String,
            key: String,
        }

        let mut nodes: Vec<RNode> = Vec::with_capacity(raw_nodes.len());
        for (i, n) in raw_nodes.iter().enumerate() {
            let loc = format!("nodes[{i}]");
            if !n.is_object() {
                return Err(format!("{loc} 항목이 객체가 아닙니다."));
            }
            let nx = parse_coord(n, "nx", &loc)?;
            let ny = parse_coord(n, "ny", &loc)?;
            let (fid, fidx) = parse_floor(n, &loc)?;
            let lbl = n
                .get("label")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(String::from)
                .unwrap_or_else(|| format!("지점 #{}", i + 1));
            nodes.push(RNode {
                label: lbl,
                nx,
                ny,
                floor_id: fid,
                floor_idx: fidx,
                kind: n.get("kind").and_then(Value::as_str).unwrap_or("node").to_string(),
                color_hex: n
                    .get("color_hex")
                    .and_then(Value::as_str)
                    .unwrap_or("#FF4757")
                    .to_string(),
                key: n.get("key").and_then(Value::as_str).unwrap_or("").to_string(),
            });
        }

        let leg_cost = |a: (f64, f64, i32), b: (f64, f64, i32)| -> f64 {
            let direct = (a.0 - b.0).hypot(a.1 - b.1) * scale_m;
            if a.2 == b.2 {
                return direct;
            }
            let df = (a.2 - b.2).abs() as f64;
            // Crossing surface <-> dungeon routes via nearest entrance + vertical traversal penalty
            if (a.2 == 0) != (b.2 == 0) && !entrances.is_empty() {
                let best_via = entrances
                    .iter()
                    .map(|&(ex, ey)| {
                        ((a.0 - ex).hypot(a.1 - ey) + (ex - b.0).hypot(ey - b.1)) * scale_m
                    })
                    .fold(f64::INFINITY, f64::min);
                return best_via + df * 85.0;
            }
            direct + df * 85.0
        };

        let (start_opt, start_floor_id, start_source): (
            Option<(f64, f64, i32)>,
            Option<String>,
            &'static str,
        ) = match body.get("start") {
            None | Some(Value::Null) => {
                if let Some(pp) = self.player_positions.get(&mid) {
                    if pp.nx.is_finite()
                        && pp.ny.is_finite()
                        && (COORD_MIN..=COORD_MAX).contains(&pp.nx)
                        && (COORD_MIN..=COORD_MAX).contains(&pp.ny)
                    {
                        (
                            Some((pp.nx, pp.ny, 0)),
                            Some("surface".into()),
                            "player_assumed_surface",
                        )
                    } else {
                        (None, None, "unconfirmed")
                    }
                } else {
                    (None, None, "unconfirmed")
                }
            }
            Some(s) if s.is_object() => {
                let sx = parse_coord(s, "nx", "start")?;
                let sy = parse_coord(s, "ny", "start")?;
                let (sf_id, sf_idx) = parse_floor(s, "start")?;
                (Some((sx, sy, sf_idx)), Some(sf_id), "explicit_request")
            }
            Some(_) => return Err("start 필드는 객체여야 합니다.".into()),
        };

        let tour_cost = |order: &[usize]| -> f64 {
            let mut sum = 0.0;
            if let (Some(st_p), Some(&first)) = (start_opt, order.first()) {
                let n0 = &nodes[first];
                sum += leg_cost(st_p, (n0.nx, n0.ny, n0.floor_idx));
            }
            for w in order.windows(2) {
                let a = &nodes[w[0]];
                let b = &nodes[w[1]];
                sum += leg_cost((a.nx, a.ny, a.floor_idx), (b.nx, b.ny, b.floor_idx));
            }
            sum
        };

        let orig_order: Vec<usize> = (0..nodes.len()).collect();
        let original_meters = tour_cost(&orig_order);

        let build_nn = |seed_idx: usize| -> Vec<usize> {
            let mut used = vec![false; nodes.len()];
            let mut ord = Vec::with_capacity(nodes.len());
            used[seed_idx] = true;
            ord.push(seed_idx);
            while ord.len() < nodes.len() {
                let prev = &nodes[*ord.last().unwrap()];
                let mut best_j = 0usize;
                let mut best_d = f64::INFINITY;
                for j in 0..nodes.len() {
                    if used[j] {
                        continue;
                    }
                    let cand = &nodes[j];
                    let d = leg_cost((prev.nx, prev.ny, prev.floor_idx), (cand.nx, cand.ny, cand.floor_idx));
                    if d < best_d {
                        best_d = d;
                        best_j = j;
                    }
                }
                used[best_j] = true;
                ord.push(best_j);
            }
            // 2-opt refinement (preserves open-path start when `start_opt.is_some()`)
            let n = ord.len();
            if n >= 4 {
                let mut improved = true;
                let mut guard = 0usize;
                while improved && guard < 40 {
                    improved = false;
                    guard += 1;
                    let mut best_c = tour_cost(&ord);
                    for i in 0..(n - 2) {
                        for k in (i + 1)..n {
                            ord[i..=k].reverse();
                            let c = tour_cost(&ord);
                            if c + 0.5 < best_c {
                                best_c = c;
                                improved = true;
                            } else {
                                ord[i..=k].reverse();
                            }
                        }
                    }
                }
            }
            ord
        };

        let mut best_order = orig_order.clone();
        let mut best_cost = original_meters;
        if let Some(st_p) = start_opt {
            // Pick closest start node first, plus try top 3 nearest seeds
            let mut seeds: Vec<(f64, usize)> = nodes
                .iter()
                .enumerate()
                .map(|(i, n)| (leg_cost(st_p, (n.nx, n.ny, n.floor_idx)), i))
                .collect();
            seeds.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));
            for &(_, sidx) in seeds.iter().take(4) {
                let cand = build_nn(sidx);
                let c = tour_cost(&cand);
                if c < best_cost {
                    best_cost = c;
                    best_order = cand;
                }
            }
        } else {
            for sidx in 0..nodes.len() {
                let cand = build_nn(sidx);
                let c = tour_cost(&cand);
                if c < best_cost {
                    best_cost = c;
                    best_order = cand;
                }
            }
        }

        let include_extract = body
            .get("include_extract")
            .and_then(Value::as_bool)
            .unwrap_or(true);
        let mut recommended_extract = Value::Null;
        let mut extract_leg_raw_m: Option<(f64, f64, f64, String)> = None;
        if include_extract {
            if let Some(&last_idx) = best_order.last() {
                let ln = &nodes[last_idx];
                let ref_beacons = self.map_reference_beacons(&mid);
                let now_ep = std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|d| d.as_secs())
                    .unwrap_or(0);
                let confirmed_open_ids = self.active_confirmed_open_beacon_ids(&mid, now_ep);
                let has_confirmed_open = !confirmed_open_ids.is_empty();
                let mut best_ex: Option<(f64, f64, f64, String, Value)> = None;
                for b in &ref_beacons {
                    let is_open = confirmed_open_ids.contains(&b.beacon_id);
                    if has_confirmed_open && !is_open {
                        continue;
                    }
                    let d = leg_cost((ln.nx, ln.ny, ln.floor_idx), (b.nx, b.ny, 0));
                    if best_ex.as_ref().map_or(true, |(bd, _, _, _, _)| d < *bd) {
                        let lbl = if b.label.trim().is_empty() {
                            "탈출구"
                        } else {
                            b.label.as_str()
                        };
                        best_ex = Some((
                            d,
                            b.nx,
                            b.ny,
                            lbl.to_string(),
                            json!({
                                "beacon_id": b.beacon_id,
                                "label": lbl,
                                "nx": (b.nx * 10000.0).round() / 10000.0,
                                "ny": (b.ny * 10000.0).round() / 10000.0,
                                "floor_id": "surface",
                                "floor_index": 0,
                                "leg_meters": d.round() as i64,
                                "included_in_total_meters": false,
                                "open_confirmed": is_open,
                                "status_ko": if is_open {
                                    "현재 개방 확인됨"
                                } else {
                                    "후보 지점(개방 미확인)"
                                },
                            }),
                        ));
                    }
                }
                if let Some((ex_d, ex_x, ex_y, ex_lbl, ev)) = best_ex {
                    extract_leg_raw_m = Some((ex_d, ex_x, ex_y, ex_lbl));
                    recommended_extract = ev;
                }
            }
        }

        let mut ordered_out = Vec::with_capacity(best_order.len());
        let mut ordered_waypoints_to_apply: Vec<(f64, f64, String, String)> =
            Vec::with_capacity(best_order.len() + 1);
        let mut floor_transitions = 0usize;
        let mut prev_pos = start_opt;
        for (step, &idx) in best_order.iter().enumerate() {
            let n = &nodes[idx];
            let cur_pos = (n.nx, n.ny, n.floor_idx);
            let leg_m = prev_pos.map(|p| leg_cost(p, cur_pos)).unwrap_or(0.0);
            if let Some(p) = prev_pos {
                if p.2 != n.floor_idx {
                    floor_transitions += 1;
                }
            }
            prev_pos = Some(cur_pos);
            ordered_waypoints_to_apply.push((n.nx, n.ny, n.floor_id.clone(), n.label.clone()));
            ordered_out.push(json!({
                "order": step + 1,
                "label": n.label,
                "nx": (n.nx * 10000.0).round() / 10000.0,
                "ny": (n.ny * 10000.0).round() / 10000.0,
                "floor_id": n.floor_id,
                "floor_index": n.floor_idx,
                "kind": n.kind,
                "color_hex": n.color_hex,
                "key": n.key,
                "leg_meters": leg_m.round() as i64,
            }));
        }

        let saved_meters = (original_meters - best_cost).max(0.0).round() as i64;
        let total_meters = best_cost.round() as i64;
        let original_rounded = original_meters.round() as i64;
        let total_with_extract_meters = extract_leg_raw_m
            .as_ref()
            .map(|(ex_d, _, _, _)| (best_cost + *ex_d).round() as i64);
        if let Some((_, ex_x, ex_y, ref ex_lbl)) = extract_leg_raw_m {
            ordered_waypoints_to_apply.push((
                ex_x,
                ex_y,
                "surface".into(),
                format!("🏁 {ex_lbl}"),
            ));
        }

        let apply_to_hud = body
            .get("apply_to_hud")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let mut applied_count = 0usize;
        if apply_to_hud {
            self.clear_temp_waypoints(Some(&mid));
            for (wx, wy, wfid, wlbl) in &ordered_waypoints_to_apply {
                let _ = self.add_temp_waypoint_on_floor(&mid, *wx, *wy, wfid, wlbl);
                applied_count += 1;
            }
        }

        let ex_msg_sfx = extract_leg_raw_m
            .as_ref()
            .map(|(ex_d, _, _, ex_lbl)| format!(" · 탈출구 '{ex_lbl}' +{}m 별도", ex_d.round() as i64))
            .unwrap_or_default();
        let mut res = json!({
            "ok": true,
            "map_id": mid,
            "estimation_label": "추천 동선 · 예상 거리",
            "used_player_start": start_opt.is_some(),
            "start_floor_id": start_floor_id,
            "start_source": start_source,
            "ordered_nodes": ordered_out,
            "recommended_extract": recommended_extract,
            "extract_included_in_total": false,
            "total_meters": total_meters,
            "total_with_extract_meters": total_with_extract_meters,
            "original_meters": original_rounded,
            "saved_meters": saved_meters,
            "floor_transitions": floor_transitions,
            "applied_to_hud": apply_to_hud,
            "applied_count": applied_count,
            "message": format!(
                "추천 동선 · 예상 거리: {}곳 약 {}m (정렬 전 대비 {}m 단축 · 층 이동 {}회{})",
                best_order.len(),
                total_meters,
                saved_meters,
                floor_transitions,
                ex_msg_sfx
            ),
        });
        if apply_to_hud {
            res["map"] = self.build_map_pins_json(&mid);
        }
        Ok(res)
    }

    // -------------------------------------------------------------------------
    // 10. In-Game `M` Map Gathering & Resource Node Overlay Engine (`v4.8.22`)
    // -------------------------------------------------------------------------
    fn parse_ingame_nodes_setting(&self) -> (bool, Vec<String>, Vec<String>) {
        const VALID_PRESETS: [&str; 10] = [
            "shortage",
            "bosses",
            "extracts_spawns",
            "keys_vaults",
            "loose_recipes",
            "traps",
            "herbs",
            "ores",
            "craft_gather",
            "breakables",
        ];
        let raw = self.get_setting("map.ingame_nodes.v1", "");
        if raw.trim().is_empty() {
            return (true, Vec::new(), Vec::new());
        }
        let Ok(val) = serde_json::from_str::<Value>(&raw) else {
            return (true, Vec::new(), Vec::new());
        };
        let enabled = val.get("enabled").and_then(Value::as_bool).unwrap_or(true);
        let mut presets: Vec<String> = Vec::new();
        if let Some(arr) = val.get("presets").and_then(Value::as_array) {
            for p in arr.iter().filter_map(Value::as_str) {
                let k = p.trim().to_ascii_lowercase();
                if VALID_PRESETS.contains(&k.as_str()) && !presets.contains(&k) {
                    presets.push(k);
                }
            }
        }
        let mut item_ids: Vec<String> = Vec::new();
        if let Some(arr) = val.get("item_ids").and_then(Value::as_array) {
            for s in arr.iter().filter_map(Value::as_str) {
                let clean = s.trim().to_string();
                if !clean.is_empty() && !item_ids.contains(&clean) && item_ids.len() < 16 {
                    item_ids.push(clean);
                }
            }
        }
        (enabled, presets, item_ids)
    }

    fn save_ingame_nodes_setting(
        &self,
        enabled: bool,
        presets: &[String],
        item_ids: &[String],
    ) -> Result<(), String> {
        let payload = json!({
            "enabled": enabled,
            "presets": presets,
            "item_ids": item_ids,
        });
        self.set_setting_checked("map.ingame_nodes.v1", &payload.to_string())
    }

    pub fn get_ingame_map_nodes_config_json(&self) -> Value {
        let ui_lang = self.ui_language();
        let (enabled, presets, item_ids) = self.parse_ingame_nodes_setting();
        let summary = Self::describe_ingame_nodes_mode_lang(enabled, &presets, &item_ids, &ui_lang);
        json!({
            "enabled": enabled,
            "presets": presets,
            "item_ids": item_ids,
            "summary": summary,
            "summary_ko": summary,
        })
    }

    fn describe_ingame_nodes_mode_lang(
        enabled: bool,
        presets: &[String],
        item_ids: &[String],
        lang: &str,
    ) -> String {
        let l = crate::game_pack::normalize_ui_language(lang);
        let off_lbl = match l {
            "en" => "Hidden",
            "zh" => "已隐藏",
            "ja" => "非表示",
            _ => "숨김",
        };
        if !enabled || (presets.is_empty() && item_ids.is_empty()) {
            return off_lbl.into();
        }
        let mut parts: Vec<String> = Vec::new();
        for p in presets {
            let lbl = match (p.as_str(), l) {
                ("shortage", "en") => "Missing Mats",
                ("shortage", "zh") => "紧缺材料",
                ("shortage", "ja") => "不足素材",
                ("shortage", _) => "부족 재료",
                ("bosses", "en") => "Boss Spawns",
                ("bosses", "zh") => "头目刷新",
                ("bosses", "ja") => "ボス出現",
                ("bosses", _) => "보스 스폰",
                ("extracts_spawns", "en") => "Extracts & Spawns",
                ("extracts_spawns", "zh") => "撤离点·出生点",
                ("extracts_spawns", "ja") => "脱出・スポーン",
                ("extracts_spawns", _) => "탈출구·스폰",
                ("keys_vaults", "en") => "Keys & Vaults",
                ("keys_vaults", "zh") => "钥匙·宝库",
                ("keys_vaults", "ja") => "鍵・施錠・金庫",
                ("keys_vaults", _) => "열쇠·잠금·금고",
                ("loose_recipes", "en") => "Loose Loot & Recipes",
                ("loose_recipes", "zh") => "地面图纸·战利品",
                ("loose_recipes", "ja") => "床図面・戦利品",
                ("loose_recipes", _) => "바닥 도안·전리품",
                ("traps", "en") => "Hazard Traps",
                ("traps", "zh") => "危险陷阱",
                ("traps", "ja") => "危険罠",
                ("traps", _) => "위험 함정",
                ("herbs", "en") => "Herbs & Spices",
                ("herbs", "zh") => "草药·香料",
                ("herbs", "ja") => "薬草・香辛料",
                ("herbs", _) => "약초·향신료",
                ("ores", "en") => "Ores & Mining",
                ("ores", "zh") => "矿石·采矿",
                ("ores", "ja") => "鉱石・採掘",
                ("ores", _) => "광석·채광",
                ("craft_gather", "en") => "Fiber, Powder & Mech",
                ("craft_gather", "zh") => "纤维·火药·机械",
                ("craft_gather", "ja") => "繊維・火薬・機械",
                ("craft_gather", _) => "섬유·화약·기계",
                ("breakables", "en") => "Shortcuts & Campfires",
                ("breakables", "zh") => "捷径·篝火",
                ("breakables", "ja") => "近道・焚き火",
                ("breakables", _) => "파괴 지름길·모닥불",
                _ => continue,
            };
            parts.push(lbl.to_string());
        }
        if !item_ids.is_empty() {
            parts.push(match l {
                "en" => format!("Custom ({})", item_ids.len()),
                "zh" => format!("自选 {}种", item_ids.len()),
                "ja" => format!("選択 {}種", item_ids.len()),
                _ => format!("선택 {}종", item_ids.len()),
            });
        }
        if parts.is_empty() {
            off_lbl.into()
        } else {
            parts.join(" + ")
        }
    }

    pub fn update_ingame_map_nodes_config(
        &self,
        body: &Value,
        map_id_opt: Option<&str>,
    ) -> Result<Value, (u16, String)> {
        const VALID_PRESETS: [&str; 10] = [
            "shortage",
            "bosses",
            "extracts_spawns",
            "keys_vaults",
            "loose_recipes",
            "traps",
            "herbs",
            "ores",
            "craft_gather",
            "breakables",
        ];
        if !body.is_object() {
            return Err((400, "요청 본문은 JSON 객체여야 합니다.".into()));
        }
        let has_set_preset = body.get("set_preset").is_some_and(|v| !v.is_null());
        let has_toggle_preset = body.get("toggle_preset").is_some_and(|v| !v.is_null());
        if has_set_preset && has_toggle_preset {
            return Err((
                400,
                "set_preset과 toggle_preset을 동시에 지정할 수 없습니다.".into(),
            ));
        }

        let raw_before = self.get_setting("map.ingame_nodes.v1", "");
        let (orig_enabled, orig_presets, orig_item_ids) = self.parse_ingame_nodes_setting();
        let mut enabled = orig_enabled;
        let mut presets = orig_presets.clone();
        let mut item_ids = orig_item_ids.clone();
        let mut re_enabled_others = false;
        let mut re_enabled_other_count = 0usize;

        if body.get("clear_all").and_then(Value::as_bool) == Some(true) {
            if has_set_preset {
                return Err((
                    400,
                    "clear_all과 set_preset을 동시에 지정할 수 없습니다.".into(),
                ));
            }
            presets.clear();
            item_ids.clear();
        }
        if let Some(en_val) = body.get("enabled") {
            if !en_val.is_null() {
                let Some(en) = en_val.as_bool() else {
                    return Err((400, "enabled 필드는 불리언이어야 합니다.".into()));
                };
                enabled = en;
            }
        }
        if let Some(arr) = body.get("presets").and_then(Value::as_array) {
            presets.clear();
            for p in arr.iter().filter_map(Value::as_str) {
                let k = p.trim().to_ascii_lowercase();
                if VALID_PRESETS.contains(&k.as_str()) && !presets.contains(&k) {
                    presets.push(k);
                }
            }
            if !presets.is_empty() && body.get("enabled").is_none() {
                enabled = true;
            }
        }
        if has_set_preset {
            let Some(sp) = body.get("set_preset").and_then(Value::as_object) else {
                return Err((400, "set_preset은 {\"key\", \"active\"} 객체여야 합니다.".into()));
            };
            let k = sp
                .get("key")
                .and_then(Value::as_str)
                .map(|s| s.trim().to_ascii_lowercase())
                .unwrap_or_default();
            if !VALID_PRESETS.contains(&k.as_str()) {
                return Err((
                    400,
                    format!("지원하지 않는 인게임 지도 프리셋('{k}')입니다."),
                ));
            }
            let Some(want_active) = sp.get("active").and_then(Value::as_bool) else {
                return Err((400, "set_preset.active 불리언 값이 필요합니다.".into()));
            };
            if want_active && body.get("enabled").and_then(Value::as_bool) == Some(false) {
                return Err((
                    400,
                    "프리셋 활성화(active=true)와 전체 숨김(enabled=false)을 동시에 요청할 수 없습니다.".into(),
                ));
            }
            if want_active {
                let other_cnt =
                    presets.iter().filter(|x| *x != &k).count() + item_ids.len();
                if !orig_enabled && other_cnt > 0 {
                    re_enabled_others = true;
                    re_enabled_other_count = other_cnt;
                }
                if !presets.contains(&k) {
                    presets.push(k);
                }
                enabled = true;
            } else {
                presets.retain(|x| x != &k);
            }
        }
        if has_toggle_preset {
            let Some(tp) = body.get("toggle_preset").and_then(Value::as_str) else {
                return Err((400, "toggle_preset은 문자열이어야 합니다.".into()));
            };
            let k = tp.trim().to_ascii_lowercase();
            if !VALID_PRESETS.contains(&k.as_str()) {
                return Err((
                    400,
                    format!("지원하지 않는 인게임 지도 프리셋('{k}')입니다."),
                ));
            }
            if let Some(pos) = presets.iter().position(|x| x == &k) {
                presets.remove(pos);
            } else {
                let other_cnt = presets.len() + item_ids.len();
                if !orig_enabled && other_cnt > 0 {
                    re_enabled_others = true;
                    re_enabled_other_count = other_cnt;
                }
                presets.push(k);
                enabled = true;
            }
        }
        if let Some(arr) = body.get("item_ids").and_then(Value::as_array) {
            item_ids.clear();
            for s in arr.iter().filter_map(Value::as_str) {
                let clean = s.trim().to_string();
                if !clean.is_empty() && !item_ids.contains(&clean) && item_ids.len() < 16 {
                    item_ids.push(clean);
                }
            }
            if !item_ids.is_empty() && body.get("enabled").is_none() && !has_set_preset {
                enabled = true;
            }
        }
        if let Some(ti) = body.get("toggle_item_id").and_then(Value::as_str) {
            let clean = ti.trim().to_string();
            if !clean.is_empty() {
                if let Some(pos) = item_ids.iter().position(|x| x == &clean) {
                    item_ids.remove(pos);
                } else if item_ids.len() < 16 {
                    item_ids.push(clean);
                    enabled = true;
                }
            }
        }
        if let Some(ri) = body.get("remove_item_id").and_then(Value::as_str) {
            let clean = ri.trim();
            item_ids.retain(|x| x != clean);
        }

        let state_changed = raw_before.trim().is_empty()
            || enabled != orig_enabled
            || presets != orig_presets
            || item_ids != orig_item_ids;
        if state_changed {
            self.save_ingame_nodes_setting(enabled, &presets, &item_ids)
                .map_err(|e| (500, e))?;
        }

        let mid = map_id_opt
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .unwrap_or(&self.active_map_id)
            .to_lowercase();
        let map_json = self.build_map_pins_json(&mid);
        let cnt = map_json
            .get("ingame_nodes")
            .and_then(Value::as_array)
            .map(Vec::len)
            .unwrap_or(0);
        Ok(json!({
            "ok": true,
            "changed": state_changed,
            "re_enabled_others": re_enabled_others,
            "re_enabled_other_count": re_enabled_other_count,
            "db_revision": self.current_db_revision(),
            "config": self.get_ingame_map_nodes_config_json(),
            "node_count": cnt,
            "map": map_json,
        }))
    }

    /// Cycles the active in-game `M` map node overlay mode via `Alt+G` (`Single-Screen First`).
    pub fn cycle_ingame_map_nodes(&self, map_id: &str) -> Result<(String, usize, Value), String> {
        let (enabled, presets, item_ids) = self.parse_ingame_nodes_setting();
        let has_custom = !item_ids.is_empty();
        let cur_single = if !enabled || (presets.is_empty() && !has_custom) {
            "off"
        } else if presets.is_empty() && has_custom {
            "custom"
        } else if presets.len() == 1 && (!has_custom || presets[0] != "custom") {
            presets[0].as_str()
        } else {
            "multi"
        };

        let (next_en, next_presets): (bool, Vec<String>) = match cur_single {
            "off" => {
                if has_custom {
                    (true, Vec::new())
                } else {
                    (true, vec!["shortage".into()])
                }
            }
            "custom" => (true, vec!["shortage".into()]),
            "shortage" => (true, vec!["bosses".into()]),
            "bosses" => (true, vec!["extracts_spawns".into()]),
            "extracts_spawns" => (true, vec!["keys_vaults".into()]),
            "keys_vaults" => (true, vec!["loose_recipes".into()]),
            "loose_recipes" => (true, vec!["traps".into()]),
            "traps" => (true, vec!["herbs".into()]),
            "herbs" => (true, vec!["ores".into()]),
            "ores" => (true, vec!["craft_gather".into()]),
            "craft_gather" => (true, vec!["breakables".into()]),
            _ => (false, Vec::new()),
        };

        // In single-preset cycle stages (`shortage..keys_vaults`), keep saved `item_ids` intact in DB
        // while `build_ingame_map_nodes_for_map` displays both or, when `next_en == false`, hides all cleanly!
        self.save_ingame_nodes_setting(next_en, &next_presets, &item_ids)?;
        let mid = map_id.trim().to_lowercase();
        let map_json = self.build_map_pins_json(&mid);
        let cnt = map_json
            .get("ingame_nodes")
            .and_then(Value::as_array)
            .map(Vec::len)
            .unwrap_or(0);
        let summary =
            Self::describe_ingame_nodes_mode_lang(next_en, &next_presets, &item_ids, &self.ui_language());
        Ok((summary, cnt, map_json))
    }

    fn classify_gathering_node_group(category: &str, slug: &str, en_name: &str) -> &'static str {
        let cat_l = category.trim().to_ascii_lowercase();
        let sl = slug.trim().to_ascii_lowercase();
        let en = en_name.trim().to_ascii_lowercase();
        if matches!(cat_l.as_str(), "herbal" | "spice" | "provisions" | "flora")
            || [
                "herb", "spice", "fungi", "mushroom", "flower", "lavender", "rosemary",
                "yarrow", "poppy", "garlic", "clove", "cinnamon", "saffron", "pepper", "berry",
            ]
            .iter()
            .any(|kw| sl.contains(kw) || en.contains(kw))
        {
            return "herbs";
        }
        if ["ore", "slag", "quicksilver", "mineral", "crystal", "ingot", "coal", "sulfur"]
            .iter()
            .any(|kw| sl.contains(kw) || en.contains(kw))
        {
            return "ores";
        }
        "craft_gather"
    }

    fn clean_gathering_short_label(source_name_ko: &str, fallback_ko: &str) -> String {
        let raw = if !source_name_ko.trim().is_empty() {
            source_name_ko.trim()
        } else {
            fallback_ko.trim()
        };
        let stripped = raw
            .trim_end_matches(" 채집 노드")
            .trim_end_matches("채집 노드")
            .trim_end_matches(" 스폰")
            .trim_end_matches(" Gathering Node")
            .trim_end_matches(" Node")
            .trim_end_matches(" Spawn")
            .trim_end_matches("采集点")
            .trim_end_matches("刷新点")
            .trim_end_matches("採集ノード")
            .trim_end_matches("スポーン")
            .trim();
        let base = if stripped.is_empty() { raw } else { stripped };
        // Strip parenthesized English suffix in bilingual labels (`마늘 한 통 (Garlic Bulb)` -> `마늘 한 통`) for compact map pins
        if let Some(p_idx) = base.find(" (") {
            let head = base[..p_idx].trim();
            if !head.is_empty() {
                return head.to_string();
            }
        }
        base.to_string()
    }

    pub(crate) fn build_ingame_map_nodes_for_map(
        &self,
        map_id: &str,
        dungeon_tactical_pins: &Value,
    ) -> (Value, Vec<Value>) {
        const ITEM_PALETTE: [&str; 8] = [
            "#FBBF24", "#2DD4BF", "#38BDF8", "#F472B6", "#C084FC", "#A3E635", "#FB923C", "#FB7185",
        ];
        let ui_lang = self.ui_language();
        let (enabled, presets, item_ids) = self.parse_ingame_nodes_setting();
        let summary = Self::describe_ingame_nodes_mode_lang(enabled, &presets, &item_ids, &ui_lang);
        let cfg_val = json!({
            "enabled": enabled,
            "presets": presets,
            "item_ids": item_ids,
            "summary": summary,
            "summary_ko": summary,
        });
        if !enabled || (presets.is_empty() && item_ids.is_empty()) {
            return (cfg_val, Vec::new());
        }

        self.ensure_extra_logistics_schema();
        let mid = map_id.trim().to_lowercase();
        if mid.is_empty() {
            return (cfg_val, Vec::new());
        }

        let item_meta: HashMap<&str, (&str, &str, &str)> = self
            .cached_items
            .iter()
            .map(|it| {
                let disp = it.name_for_lang(&ui_lang);
                (it.id.as_str(), (disp, it.en.as_str(), it.category.as_str()))
            })
            .collect();

        #[derive(Clone)]
        struct RawMapNode {
            node_id: String,
            floor_id: String,
            kind: String,
            kind_ko: String,
            label: String,
            detail_ko: String,
            color_hex: String,
            nx: f64,
            ny: f64,
            priority: i32,
            prob_pct: f64,
        }

        let mut nodes: Vec<RawMapNode> = Vec::new();
        let mut seen_ids: HashSet<String> = HashSet::new();
        let mut push_dedup = |n: RawMapNode| {
            if !(-0.10..=1.02).contains(&n.nx) || !(-0.10..=1.02).contains(&n.ny) {
                return;
            }
            if !seen_ids.insert(n.node_id.clone()) {
                return;
            }
            let near_dup = nodes.iter().any(|e| {
                e.floor_id == n.floor_id
                    && e.label == n.label
                    && (e.nx - n.nx).abs() < 0.0028
                    && (e.ny - n.ny).abs() < 0.0028
            });
            if !near_dup {
                nodes.push(n);
            }
        };

        let want_bosses = presets.iter().any(|p| p == "bosses");
        let want_extracts_spawns = presets.iter().any(|p| p == "extracts_spawns");
        let want_herbs = presets.iter().any(|p| p == "herbs");
        let want_ores = presets.iter().any(|p| p == "ores");
        let want_craft = presets.iter().any(|p| p == "craft_gather");
        let want_keys = presets.iter().any(|p| p == "keys_vaults");
        let want_loose = presets.iter().any(|p| p == "loose_recipes");
        let want_traps = presets.iter().any(|p| p == "traps");
        let want_breakables = presets.iter().any(|p| p == "breakables");
        let want_shortage = presets.iter().any(|p| p == "shortage");

        // 0) Boss Run Spawns (`bosses` — surface & underground boss spawns)
        if want_bosses {
            let mut found_boss = 0usize;
            if let Some(arr) = dungeon_tactical_pins.as_array() {
                for dp in arr {
                    if dp.get("kind").and_then(Value::as_str) != Some("boss_spawn") {
                        continue;
                    }
                    let fl = dp.get("floor_id").and_then(Value::as_str).unwrap_or("surface");
                    let nx = dp.get("nx").and_then(Value::as_f64).unwrap_or(-1.0);
                    let ny = dp.get("ny").and_then(Value::as_f64).unwrap_or(-1.0);
                    let pid = dp.get("pin_id").and_then(Value::as_str).unwrap_or("boss");
                    let nm = Self::pick_json_lang_str(dp, "name", &ui_lang);
                    let note = Self::pick_json_lang_str(dp, "note", &ui_lang);
                    let is_ug = fl != "surface";
                    let (b_tag, ug_tag, k_lbl) = match ui_lang.as_str() {
                        "en" => ("Boss", "UG", if is_ug { "UG Boss Spawn" } else { "Boss Spawn" }),
                        "zh" => ("头目", "地下", if is_ug { "地下头目刷新" } else { "头目刷新" }),
                        "ja" => ("ボス", "地下", if is_ug { "地下ボス出現" } else { "ボス出現" }),
                        _ => ("보스", "지하", if is_ug { "지하 보스 스폰" } else { "보스 스폰" }),
                    };
                    let compact_lbl = if let Some(start) = nm.find('(') {
                        let inner = nm[start + 1..].trim_end_matches(')').trim();
                        if inner.is_empty() {
                            if is_ug { format!("{ug_tag} {b_tag}") } else { b_tag.into() }
                        } else if is_ug {
                            format!("{ug_tag}·{inner}")
                        } else {
                            format!("{b_tag}·{inner}")
                        }
                    } else if nm.is_empty() {
                        k_lbl.into()
                    } else {
                        nm.to_string()
                    };
                    push_dedup(RawMapNode {
                        node_id: format!("boss:{pid}"),
                        floor_id: fl.to_string(),
                        kind: "boss_spawn".into(),
                        kind_ko: k_lbl.into(),
                        label: compact_lbl,
                        detail_ko: if is_ug && !note.is_empty() {
                            format!("[{ug_tag}] {note}")
                        } else {
                            note.to_string()
                        },
                        color_hex: if is_ug { "#E879F9".into() } else { "#FF5A6E".into() },
                        nx,
                        ny,
                        priority: if is_ug { 1 } else { 0 },
                        prob_pct: 100.0,
                    });
                    found_boss += 1;
                }
            }
            if found_boss == 0 {
                if let Ok(mut stmt) = self.conn.prepare(
                    "SELECT point_id, source_name_ko, COALESCE(floor_id, 'surface'), nx, ny, note_ko
                     FROM HA_ItemSpawnPoint
                     WHERE LOWER(map_id)=?1 AND source_slug LIKE 'boss_spawn:%'
                     LIMIT 100",
                ) {
                    if let Ok(rows) = stmt.query_map(params![mid], |r| {
                        Ok((
                            r.get::<_, String>(0)?,
                            r.get::<_, String>(1)?,
                            r.get::<_, String>(2)?,
                            r.get::<_, f64>(3)?,
                            r.get::<_, f64>(4)?,
                            r.get::<_, String>(5)?,
                        ))
                    }) {
                        for (pid, sn_ko, fl, nx, ny, note) in rows.flatten() {
                            let is_ug = fl != "surface";
                            push_dedup(RawMapNode {
                                node_id: format!("bossdb:{pid}"),
                                floor_id: fl,
                                kind: "boss_spawn".into(),
                                kind_ko: if is_ug { "지하 보스 스폰".into() } else { "보스 스폰".into() },
                                label: Self::clean_gathering_short_label(&sn_ko, "보스"),
                                detail_ko: note,
                                color_hex: if is_ug { "#E879F9".into() } else { "#FF5A6E".into() },
                                nx,
                                ny,
                                priority: if is_ug { 1 } else { 0 },
                                prob_pct: 100.0,
                            });
                        }
                    }
                }
            }
        }

        // 1) Extraction Dirigibles & Raid Player Spawns (`extracts_spawns`)
        if want_extracts_spawns {
            if let Some(arr) = dungeon_tactical_pins.as_array() {
                for dp in arr {
                    let dk = dp.get("kind").and_then(Value::as_str).unwrap_or("");
                    if !matches!(dk, "extraction" | "player_spawn") {
                        continue;
                    }
                    let nx = dp.get("nx").and_then(Value::as_f64).unwrap_or(-1.0);
                    let ny = dp.get("ny").and_then(Value::as_f64).unwrap_or(-1.0);
                    let pid = dp.get("pin_id").and_then(Value::as_str).unwrap_or("nav");
                    let nm = Self::pick_json_lang_str(dp, "name", &ui_lang);
                    let note = Self::pick_json_lang_str(dp, "note", &ui_lang);
                    let is_ex = dk == "extraction";
                    let (sp_short, ex_kind, sp_kind) = match ui_lang.as_str() {
                        "en" => ("Spawn", "Extraction", "Player Spawn"),
                        "zh" => ("出生点", "撤离点", "玩家出生点"),
                        "ja" => ("スポーン", "脱出地点", "開始スポーン"),
                        _ => ("스폰", "탈출구", "시작 스폰"),
                    };
                    let compact_lbl = if is_ex {
                        nm.trim_end_matches(" 비행선")
                            .trim_end_matches(" 탈출구")
                            .trim_end_matches(" Dirigible")
                            .trim()
                            .to_string()
                    } else if let Some(st) = nm.find('(') {
                        let inner = nm[st + 1..].trim_end_matches(')').trim();
                        if inner.is_empty() { sp_short.into() } else { format!("{sp_short}·{inner}") }
                    } else {
                        sp_short.into()
                    };
                    let fl = dp.get("floor_id").and_then(Value::as_str).unwrap_or("surface");
                    push_dedup(RawMapNode {
                        node_id: format!("nav:{pid}"),
                        floor_id: fl.to_string(),
                        kind: dk.to_string(),
                        kind_ko: if is_ex { ex_kind.into() } else { sp_kind.into() },
                        label: if compact_lbl.is_empty() { nm.to_string() } else { compact_lbl },
                        detail_ko: note.to_string(),
                        color_hex: if is_ex { "#53F291".into() } else { "#60A5FA".into() },
                        nx,
                        ny,
                        priority: if is_ex { 0 } else { 2 },
                        prob_pct: 100.0,
                    });
                }
            }
        }

        // 1-B) Keys, Dungeon Entrances, Locked Doors, and Key Vaults (`keys_vaults`)
        if want_keys {
            if let Some(arr) = dungeon_tactical_pins.as_array() {
                for dp in arr {
                    let fl = dp.get("floor_id").and_then(Value::as_str).unwrap_or("surface");
                    let dk = dp.get("kind").and_then(Value::as_str).unwrap_or("");
                    if !matches!(dk, "entrance" | "key_spawn" | "vault" | "locked_door" | "locked_chest") {
                        continue;
                    }
                    // Avoid duplicate entrance entry on non-surface floor in 2D single-map projection
                    if dk == "entrance" && fl != "surface" {
                        continue;
                    }
                    let nx = dp.get("nx").and_then(Value::as_f64).unwrap_or(-1.0);
                    let ny = dp.get("ny").and_then(Value::as_f64).unwrap_or(-1.0);
                    let pid = dp.get("pin_id").and_then(Value::as_str).unwrap_or("dg");
                    let nm = Self::pick_json_lang_str(dp, "name", &ui_lang);
                    let req_k = Self::pick_json_lang_str(dp, "required_key", &ui_lang);
                    let iid = dp.get("item_id").and_then(Value::as_str).unwrap_or("");
                    let note = Self::pick_json_lang_str(dp, "note", &ui_lang);
                    let is_high_key = iid.contains("Gold") || iid.contains("_U_");
                    let is_mid_key = iid.contains("Silver");
                    let ug_tag = match ui_lang.as_str() {
                        "en" => "UG",
                        "zh" => "地下",
                        "ja" => "地下",
                        _ => "지하",
                    };
                    let (k_ko, col, prio) = match dk {
                        "entrance" => (
                            match ui_lang.as_str() {
                                "en" => "Dungeon Entrance",
                                "zh" => "地牢入口",
                                "ja" => "ダンジョン入口",
                                _ => "던전 입구",
                            },
                            "#10B981",
                            0,
                        ),
                        "vault" => (
                            match ui_lang.as_str() {
                                "en" => "Legendary Vault",
                                "zh" => "传奇宝库",
                                "ja" => "伝説金庫",
                                _ => "전설 금고",
                            },
                            "#F43F5E",
                            0,
                        ),
                        "key_spawn" => (
                            match ui_lang.as_str() {
                                "en" => "Key Spawn",
                                "zh" => "钥匙刷新",
                                "ja" => "鍵スポーン",
                                _ => "열쇠 스폰",
                            },
                            "#FBBF24",
                            0,
                        ),
                        "locked_door" => (
                            match (fl != "surface", ui_lang.as_str()) {
                                (true, "en") => "UG Locked Door",
                                (false, "en") => "Locked Door",
                                (true, "zh") => "地下上锁门",
                                (false, "zh") => "上锁门",
                                (true, "ja") => "地下施錠扉",
                                (false, "ja") => "施錠扉",
                                (true, _) => "지하 잠금문",
                                (false, _) => "잠금문",
                            },
                            if is_high_key { "#FBBF24" } else { "#C084FC" },
                            if is_high_key { 1 } else if is_mid_key { 2 } else { 3 },
                        ),
                        _ => (
                            match (fl != "surface", ui_lang.as_str()) {
                                (true, "en") => "UG Key Chest",
                                (false, "en") => "Key Vault · Armory",
                                (true, "zh") => "地下钥匙箱",
                                (false, "zh") => "钥匙宝库·军械柜",
                                (true, "ja") => "地下鍵保管箱",
                                (false, "ja") => "鍵金庫・武器庫",
                                (true, _) => "지하 열쇠 보관함",
                                (false, _) => "열쇠 금고·무기고",
                            },
                            if is_high_key { "#FBBF24" } else if is_mid_key { "#38BDF8" } else { "#F59E0B" },
                            if is_high_key { 1 } else if is_mid_key { 2 } else { 3 },
                        ),
                    };
                    let lock_pref = match ui_lang.as_str() {
                        "en" => "Lock",
                        "zh" => "锁",
                        "ja" => "錠",
                        _ => "잠금",
                    };
                    let lbl = if matches!(dk, "locked_door" | "locked_chest") && !req_k.is_empty() {
                        let short_k = req_k
                            .trim_end_matches(" 열쇠")
                            .trim_end_matches(" Key")
                            .trim();
                        if dk == "locked_door" {
                            format!("{lock_pref}·{short_k}")
                        } else {
                            let base_nm = nm.split('(').next().unwrap_or(nm).trim();
                            format!("{base_nm}·{short_k}")
                        }
                    } else {
                        Self::clean_gathering_short_label(nm, nm)
                    };
                    push_dedup(RawMapNode {
                        node_id: format!("dg:{pid}"),
                        floor_id: fl.to_string(),
                        kind: dk.to_string(),
                        kind_ko: k_ko.into(),
                        label: lbl,
                        detail_ko: if fl != "surface" && !note.is_empty() {
                            format!("[{ug_tag}] {note}")
                        } else if fl != "surface" {
                            ug_tag.into()
                        } else {
                            note.to_string()
                        },
                        color_hex: col.into(),
                        nx,
                        ny,
                        priority: prio,
                        prob_pct: 100.0,
                    });
                }
            }

            if let Ok(mut stmt) = self.conn.prepare(
                "SELECT point_id, source_kind, source_slug, source_name_ko, item_id, COALESCE(floor_id, 'surface'), nx, ny
                 FROM HA_ItemSpawnPoint
                 WHERE LOWER(map_id)=?1
                   AND (source_kind='key_spawn'
                        OR LOWER(source_slug) LIKE '%strongbox%'
                        OR LOWER(source_slug) LIKE '%bullion%'
                        OR LOWER(source_slug) LIKE '%jewellery%')
                 LIMIT 140",
            ) {
                if let Ok(rows) = stmt.query_map(params![mid], |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, String>(3)?,
                        r.get::<_, String>(4)?,
                        r.get::<_, String>(5)?,
                        r.get::<_, f64>(6)?,
                        r.get::<_, f64>(7)?,
                    ))
                }) {
                    for (pid, sk, slug, sn_ko, iid, fl, nx, ny) in rows.flatten() {
                        let sn_loc = self.drop_source_name_for_lang(&sk, &slug, &sn_ko, "", &ui_lang);
                        let fallback_nm = item_meta
                            .get(iid.as_str())
                            .map(|m| m.0)
                            .unwrap_or(sn_loc.as_str());
                        let is_key = sk == "key_spawn";
                        let k_lbl = match (is_key, ui_lang.as_str()) {
                            (true, "en") => "Key Spawn",
                            (true, "zh") => "钥匙刷新",
                            (true, "ja") => "鍵スポーン",
                            (true, _) => "열쇠 스폰",
                            (false, "en") => "Safe · Strongbox",
                            (false, "zh") => "保险柜·珠宝盒",
                            (false, "ja") => "金庫・宝石箱",
                            (false, _) => "금고 · 보석함",
                        };
                        let ug_sfx = match ui_lang.as_str() {
                            "en" => "UG",
                            "zh" => "地下",
                            "ja" => "地下",
                            _ => "지하",
                        };
                        push_dedup(RawMapNode {
                            node_id: format!("kv:{pid}"),
                            floor_id: fl.clone(),
                            kind: if is_key { "key_spawn".into() } else { "container".into() },
                            kind_ko: k_lbl.into(),
                            label: Self::clean_gathering_short_label(
                                if is_key { fallback_nm } else { &sn_loc },
                                fallback_nm,
                            ),
                            detail_ko: if fl != "surface" {
                                format!("{sn_loc} ({ug_sfx})")
                            } else {
                                sn_loc
                            },
                            color_hex: if is_key { "#FBBF24".into() } else { "#C084FC".into() },
                            nx,
                            ny,
                            priority: if is_key { 1 } else { 3 },
                            prob_pct: if is_key { 100.0 } else { 50.0 },
                        });
                    }
                }
            }
        }

        // 1-C) World Fixed Loose Loot, Recipes, Traps, Breakable Shortcuts & Campfires (`loose_recipes`, `traps`, `breakables`)
        if want_loose || want_traps || want_breakables {
            if let Some(arr) = dungeon_tactical_pins.as_array() {
                for dp in arr {
                    let dk = dp.get("kind").and_then(Value::as_str).unwrap_or("");
                    let fl = dp.get("floor_id").and_then(Value::as_str).unwrap_or("surface");
                    let nx = dp.get("nx").and_then(Value::as_f64).unwrap_or(-1.0);
                    let ny = dp.get("ny").and_then(Value::as_f64).unwrap_or(-1.0);
                    let pid = dp.get("pin_id").and_then(Value::as_str).unwrap_or("tac");
                    let nm = Self::pick_json_lang_str(dp, "name", &ui_lang);
                    let iid = dp.get("item_id").and_then(Value::as_str).unwrap_or("");
                    let note = Self::pick_json_lang_str(dp, "note", &ui_lang);
                    let is_ug = fl != "surface";
                    let ug_tag = match ui_lang.as_str() {
                        "en" => "UG",
                        "zh" => "地下",
                        "ja" => "地下",
                        _ => "지하",
                    };

                    if want_loose && matches!(dk, "loose_loot" | "dungeon_quest") {
                        let is_named = !iid.is_empty() || dk == "dungeon_quest";
                        let base_lbl = nm.split(" (").next().unwrap_or(nm).trim_end_matches(" 바닥 스폰").trim();
                        let k_lbl = if dk == "dungeon_quest" {
                            match ui_lang.as_str() {
                                "en" => "Quest · Cache",
                                "zh" => "特殊·藏匿点",
                                "ja" => "特殊・隠し箱",
                                _ => "특수·은닉처",
                            }
                        } else if is_named {
                            match ui_lang.as_str() {
                                "en" => "Fixed Recipe · Gear",
                                "zh" => "固定图纸·装备",
                                "ja" => "固定図面・装備",
                                _ => "고정 도안·장비",
                            }
                        } else {
                            match ui_lang.as_str() {
                                "en" => "Loose Loot",
                                "zh" => "地面战利品",
                                "ja" => "床戦利品",
                                _ => "바닥 전리품",
                            }
                        };
                        push_dedup(RawMapNode {
                            node_id: format!("ls:{pid}"),
                            floor_id: fl.to_string(),
                            kind: dk.to_string(),
                            kind_ko: k_lbl.into(),
                            label: Self::clean_gathering_short_label(base_lbl, nm),
                            detail_ko: if is_ug && !note.is_empty() {
                                format!("[{ug_tag}] {note}")
                            } else {
                                note.to_string()
                            },
                            color_hex: if is_named { "#FDE047".into() } else { "#38BDF8".into() },
                            nx,
                            ny,
                            priority: if is_named { 0 } else { 2 },
                            prob_pct: 100.0,
                        });
                    } else if want_traps && dk == "trap" {
                        let base_lbl = nm.split(" (").next().unwrap_or(nm).trim();
                        let k_lbl = match (is_ug, ui_lang.as_str()) {
                            (true, "en") => "UG Hazard Trap",
                            (false, "en") => "Hazard Trap",
                            (true, "zh") => "地下危险陷阱",
                            (false, "zh") => "危险陷阱",
                            (true, "ja") => "地下危険罠",
                            (false, "ja") => "危険罠",
                            (true, _) => "지하 위험 함정",
                            (false, _) => "위험 함정",
                        };
                        push_dedup(RawMapNode {
                            node_id: format!("tr:{pid}"),
                            floor_id: fl.to_string(),
                            kind: "trap".into(),
                            kind_ko: k_lbl.into(),
                            label: base_lbl.to_string(),
                            detail_ko: if is_ug && !note.is_empty() {
                                format!("[{ug_tag}] {note}")
                            } else {
                                note.to_string()
                            },
                            color_hex: "#FB7185".into(),
                            nx,
                            ny,
                            priority: 1,
                            prob_pct: 100.0,
                        });
                    } else if want_breakables && matches!(dk, "breakable" | "station" | "traversal") {
                        let is_major = dk != "breakable" || (!nm.contains("창문") && !nm.contains("Window"));
                        let (k_ko, col, prio) = match dk {
                            "station" => (
                                match ui_lang.as_str() {
                                    "en" => "Campfire",
                                    "zh" => "篝火",
                                    "ja" => "焚き火",
                                    _ => "모닥불",
                                },
                                "#FB923C",
                                0,
                            ),
                            "traversal" => (
                                match ui_lang.as_str() {
                                    "en" => "Floor Access",
                                    "zh" => "跨层通道",
                                    "ja" => "階層移動",
                                    _ => "층 이동",
                                },
                                "#38BDF8",
                                0,
                            ),
                            _ => (
                                match (is_major, ui_lang.as_str()) {
                                    (true, "en") => "Breakable Shortcut",
                                    (false, "en") => "Breakable Window",
                                    (true, "zh") => "可破坏捷径",
                                    (false, "zh") => "可破坏窗户",
                                    (true, "ja") => "破壊近道",
                                    (false, "ja") => "破壊窓",
                                    (true, _) => "파괴 지름길",
                                    (false, _) => "파괴 창문",
                                },
                                if is_major { "#A3E635" } else { "#84CC16" },
                                if is_major { 1 } else { 2 },
                            ),
                        };
                        let base_lbl = nm
                            .trim_start_matches("파괴 가능 ")
                            .trim_start_matches("Breakable ")
                            .trim();
                        push_dedup(RawMapNode {
                            node_id: format!("bk:{pid}"),
                            floor_id: fl.to_string(),
                            kind: dk.to_string(),
                            kind_ko: k_ko.into(),
                            label: base_lbl.to_string(),
                            detail_ko: if is_ug && !note.is_empty() {
                                format!("[{ug_tag}] {note}")
                            } else {
                                note.to_string()
                            },
                            color_hex: col.into(),
                            nx,
                            ny,
                            priority: prio,
                            prob_pct: 100.0,
                        });
                    }
                }
            }
        }

        // 2) Gathering Node Presets (`herbs` / `ores` / `craft_gather`)
        if want_herbs || want_ores || want_craft {
            let mut found_gathering = 0usize;
            if let Ok(mut stmt) = self.conn.prepare(
                "SELECT point_id, source_slug, source_name_ko, item_id, COALESCE(floor_id, 'surface'), nx, ny
                 FROM HA_ItemSpawnPoint
                 WHERE LOWER(map_id)=?1 AND source_kind='gathering'
                 LIMIT 600",
            ) {
                if let Ok(rows) = stmt.query_map(params![mid], |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, String>(3)?,
                        r.get::<_, String>(4)?,
                        r.get::<_, f64>(5)?,
                        r.get::<_, f64>(6)?,
                    ))
                }) {
                    for (pid, slug, sn_ko, iid, fl, nx, ny) in rows.flatten() {
                        found_gathering += 1;
                        let sn_loc = self.drop_source_name_for_lang("gathering", &slug, &sn_ko, "", &ui_lang);
                        let (it_disp, it_en, it_cat) = item_meta
                            .get(iid.as_str())
                            .copied()
                            .unwrap_or((sn_loc.as_str(), "", ""));
                        let grp = Self::classify_gathering_node_group(it_cat, &slug, it_en);
                        let (matched, col, grp_ko) = match (grp, ui_lang.as_str()) {
                            ("herbs", "en") => (want_herbs, "#4ADE80", "Herbs & Spices"),
                            ("herbs", "zh") => (want_herbs, "#4ADE80", "草药·香料采集"),
                            ("herbs", "ja") => (want_herbs, "#4ADE80", "薬草・香辛料採集"),
                            ("herbs", _) => (want_herbs, "#4ADE80", "약초·향신료 채집"),
                            ("ores", "en") => (want_ores, "#FBBF24", "Ores & Mining"),
                            ("ores", "zh") => (want_ores, "#FBBF24", "矿石·采矿节点"),
                            ("ores", "ja") => (want_ores, "#FBBF24", "鉱石・採掘ノード"),
                            ("ores", _) => (want_ores, "#FBBF24", "광석·채광 노드"),
                            (_, "en") => (want_craft, "#2DD4BF", "Fiber, Powder & Mech"),
                            (_, "zh") => (want_craft, "#2DD4BF", "纤维·火药·机械采集"),
                            (_, "ja") => (want_craft, "#2DD4BF", "繊維・火薬・機械採集"),
                            (_, _) => (want_craft, "#2DD4BF", "섬유·화약·기계 채집"),
                        };
                        if !matched {
                            continue;
                        }
                        let det_g = match (fl != "surface", ui_lang.as_str()) {
                            (true, "en") => "Guaranteed Gather (UG)",
                            (false, "en") => "Guaranteed Gather",
                            (true, "zh") => "必得采集（地下）",
                            (false, "zh") => "必得采集",
                            (true, "ja") => "採集確定（地下）",
                            (false, "ja") => "採集確定",
                            (true, _) => "채집 확정 (지하)",
                            (false, _) => "채집 확정",
                        };
                        let primary_lbl = if ui_lang != "ko"
                            && sn_loc.chars().any(|c| ('\u{AC00}'..='\u{D7A3}').contains(&c))
                            && !it_disp.is_empty()
                        {
                            it_disp
                        } else {
                            sn_loc.as_str()
                        };
                        push_dedup(RawMapNode {
                            node_id: format!("g:{pid}"),
                            floor_id: fl,
                            kind: "gathering".into(),
                            kind_ko: grp_ko.into(),
                            label: Self::clean_gathering_short_label(primary_lbl, it_disp),
                            detail_ko: det_g.into(),
                            color_hex: col.into(),
                            nx,
                            ny,
                            priority: 2,
                            prob_pct: 100.0,
                        });
                    }
                }
            }
            // Fallback to external MetaForge `hg-gathering` pins if no direct `HA_ItemSpawnPoint` gathering rows exist
            if found_gathering == 0 {
                let mf = self.get_metaforge_map_intel_json(&mid, &["hg-gathering".to_string()]);
                if let Some(arr) = mf.get("pins").and_then(Value::as_array) {
                    for p in arr.iter().take(200) {
                        let nm = p.get("name").and_then(Value::as_str).unwrap_or("채집 노드");
                        let sub = p.get("sub_name").and_then(Value::as_str).unwrap_or("");
                        let grp = Self::classify_gathering_node_group("", sub, nm);
                        let (matched, col, grp_ko) = match grp {
                            "herbs" => (want_herbs, "#4ADE80", "약초·향신료 채집"),
                            "ores" => (want_ores, "#FBBF24", "광석·채광 노드"),
                            _ => (want_craft, "#2DD4BF", "섬유·화약·기계 채집"),
                        };
                        if !matched {
                            continue;
                        }
                        let pid = p.get("pin_id").and_then(Value::as_str).unwrap_or("mfg");
                        let nx = p.get("nx").and_then(Value::as_f64).unwrap_or(-1.0);
                        let ny = p.get("ny").and_then(Value::as_f64).unwrap_or(-1.0);
                        push_dedup(RawMapNode {
                            node_id: format!("mfg:{pid}"),
                            floor_id: "surface".into(),
                            kind: "gathering".into(),
                            kind_ko: grp_ko.into(),
                            label: Self::clean_gathering_short_label(nm, nm),
                            detail_ko: sub.to_string(),
                            color_hex: col.into(),
                            nx,
                            ny,
                            priority: 2,
                            prob_pct: 100.0,
                        });
                    }
                }
            }
        }

        // 3) User-Selected Custom Item Layers (`item_ids`) + Auto-Shortage (`shortage`)
        let mut target_items: Vec<(String, String, bool)> = Vec::new();
        for (idx, iid) in item_ids.iter().enumerate() {
            let col = ITEM_PALETTE[idx % ITEM_PALETTE.len()].to_string();
            target_items.push((iid.clone(), col, false));
        }
        if want_shortage {
            let evals = self.evaluate_all_items();
            let mut shortage_cands: Vec<(i32, &str)> = Vec::new();
            for (iid, ev) in &evals {
                let prio = if ev.active_quest_missing > 0 {
                    0
                } else if ev.personal_target_missing > 0 {
                    1
                } else if ev.is_cosmetic_needed {
                    2
                } else if ev.is_profession_needed {
                    3
                } else {
                    continue;
                };
                if !target_items.iter().any(|(x, _, _)| x == iid) {
                    shortage_cands.push((prio, iid.as_str()));
                }
            }
            shortage_cands.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| a.1.cmp(b.1)));
            for (prio, iid) in shortage_cands.into_iter().take(12) {
                let col = match prio {
                    0 => "#53F291",
                    1 => "#38BDF8",
                    2 => "#C084FC",
                    _ => "#2DD4BF",
                };
                target_items.push((iid.to_string(), col.to_string(), true));
            }
        }

        for (iid, col, is_auto_shortage) in target_items {
            let item_ko = item_meta
                .get(iid.as_str())
                .map(|m| Self::clean_gathering_short_label(m.0, m.0))
                .unwrap_or_else(|| iid.clone());

            // (a) Direct spawn points (`gathering` / `key_spawn` / `loose`)
            let mut direct_cnt = 0usize;
            if let Ok(mut stmt) = self.conn.prepare(
                "SELECT point_id, source_kind, COALESCE(source_slug, ''), source_name_ko, COALESCE(floor_id, 'surface'), nx, ny
                 FROM HA_ItemSpawnPoint
                 WHERE LOWER(map_id)=?1 AND item_id=?2
                 LIMIT 140",
            ) {
                if let Ok(rows) = stmt.query_map(params![mid, iid], |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, String>(3)?,
                        r.get::<_, String>(4)?,
                        r.get::<_, f64>(5)?,
                        r.get::<_, f64>(6)?,
                    ))
                }) {
                    for (pid, sk, slug, sn_ko, fl, nx, ny) in rows.flatten() {
                        direct_cnt += 1;
                        let sn_loc = self.drop_source_name_for_lang(&sk, &slug, &sn_ko, "", &ui_lang);
                        let k_ko = match (sk.as_str(), ui_lang.as_str()) {
                            ("key_spawn", "en") => "Fixed Key Spawn",
                            ("key_spawn", "zh") => "钥匙固定刷新",
                            ("key_spawn", "ja") => "鍵固定スポーン",
                            ("key_spawn", _) => "열쇠 고정 스폰",
                            ("gathering", "en") => "Gathering Node",
                            ("gathering", "zh") => "采集节点",
                            ("gathering", "ja") => "採集ノード",
                            ("gathering", _) => "채집 노드",
                            ("loose", "en") => "Fixed Spawn",
                            ("loose", "zh") => "固定刷新",
                            ("loose", "ja") => "固定配置",
                            ("loose", _) => "고정 배치",
                            (_, "en") => "Loot Node",
                            (_, "zh") => "搜刮节点",
                            (_, "ja") => "探索ノード",
                            (_, _) => "파밍 노드",
                        };
                        let ug_sfx = match ui_lang.as_str() {
                            "en" => "UG",
                            "zh" => "地下",
                            "ja" => "地下",
                            _ => "지하",
                        };
                        let det_d = if fl != "surface" {
                            format!("{sn_loc} ({ug_sfx})")
                        } else if sk == "gathering" {
                            match ui_lang.as_str() {
                                "en" => "Guaranteed Gather".into(),
                                "zh" => "必得采集".into(),
                                "ja" => "採集確定".into(),
                                _ => "채집 확정".into(),
                            }
                        } else {
                            sn_loc
                        };
                        push_dedup(RawMapNode {
                            node_id: format!("it:{iid}:{pid}"),
                            floor_id: fl,
                            kind: sk.clone(),
                            kind_ko: k_ko.into(),
                            label: item_ko.clone(),
                            detail_ko: det_d,
                            color_hex: col.clone(),
                            nx,
                            ny,
                            priority: if sk == "key_spawn" { 0 } else { 1 },
                            prob_pct: 100.0,
                        });
                    }
                }
            }

            // (b) Container spawns joined via `HA_ItemDropSource` (skip low-prob noise during auto-shortage if direct nodes exist)
            if is_auto_shortage && direct_cnt > 0 {
                continue;
            }
            let min_pct = if is_auto_shortage { 11.0 } else { 4.0 };
            let cap_pts: i64 = if is_auto_shortage { 18 } else { 55 };
            if let Ok(mut stmt) = self.conn.prepare(
                "SELECT sp.point_id, COALESCE(ds.source_slug, ''),
                        CASE WHEN ds.source_name_ko != '' THEN ds.source_name_ko ELSE sp.source_name_ko END,
                        COALESCE(ds.source_name_en, ''),
                        COALESCE(sp.floor_id, 'surface'),
                        sp.nx, sp.ny, COALESCE(ds.drop_chance_pct, 0.0)
                 FROM HA_ItemDropSource ds
                 JOIN HA_ItemSpawnPoint sp
                   ON sp.source_slug = ds.source_slug
                  AND LOWER(sp.map_id) = ?1
                  AND sp.item_id = ''
                 WHERE ds.item_id = ?2
                   AND (LOWER(ds.map_id) = ?1 OR ds.map_id = '')
                   AND COALESCE(ds.drop_chance_pct, 100.0) >= ?3
                 ORDER BY COALESCE(ds.drop_chance_pct, 0.0) DESC
                 LIMIT ?4",
            ) {
                if let Ok(rows) = stmt.query_map(params![mid, iid, min_pct, cap_pts], |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, String>(3)?,
                        r.get::<_, String>(4)?,
                        r.get::<_, f64>(5)?,
                        r.get::<_, f64>(6)?,
                        r.get::<_, f64>(7)?,
                    ))
                }) {
                    for (pid, slug, sn_ko, sen, fl, nx, ny, dpct) in rows.flatten() {
                        let sn_loc = self.drop_source_name_for_lang("container", &slug, &sn_ko, &sen, &ui_lang);
                        let ug_sfx = match ui_lang.as_str() {
                            "en" => "UG",
                            "zh" => "地下",
                            "ja" => "地下",
                            _ => "지하",
                        };
                        let det = if dpct > 0.0 {
                            if fl != "surface" {
                                format!("{sn_loc} · {dpct:.1}% ({ug_sfx})")
                            } else {
                                format!("{sn_loc} · {dpct:.1}%")
                            }
                        } else {
                            sn_loc
                        };
                        let c_kind = match ui_lang.as_str() {
                            "en" => "Container Drop",
                            "zh" => "容器掉落",
                            "ja" => "コンテナドロップ",
                            _ => "컨테이너 드롭",
                        };
                        push_dedup(RawMapNode {
                            node_id: format!("itc:{iid}:{pid}"),
                            floor_id: fl,
                            kind: "container".into(),
                            kind_ko: c_kind.into(),
                            label: item_ko.clone(),
                            detail_ko: det,
                            color_hex: col.clone(),
                            nx,
                            ny,
                            priority: 4,
                            prob_pct: dpct,
                        });
                    }
                }
            }
        }

        nodes.sort_by(|a, b| {
            a.priority.cmp(&b.priority).then_with(|| {
                b.prob_pct
                    .partial_cmp(&a.prob_pct)
                    .unwrap_or(std::cmp::Ordering::Equal)
            })
        });
        nodes.truncate(260);

        let out_json: Vec<Value> = nodes
            .into_iter()
            .map(|n| {
                json!({
                    "node_id": n.node_id,
                    "floor_id": n.floor_id,
                    "kind": n.kind,
                    "kind_ko": n.kind_ko,
                    "label": n.label,
                    "detail_ko": n.detail_ko,
                    "color_hex": n.color_hex,
                    "nx": n.nx,
                    "ny": n.ny,
                })
            })
            .collect();
        (cfg_val, out_json)
    }
}
