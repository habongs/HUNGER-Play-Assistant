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

        // Seed `HA_ItemDropSource` / `HA_ItemSpawnPoint` from `bundle.item_locations` if empty,
        // and non-destructively upsert new dungeon `key_spawn` entries when not yet present.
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
        if cur_ds == 0 || cur_ks == 0 {
            let only_keys = cur_ds > 0;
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
                    if only_keys && sk != "key_spawn" {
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
                            s.get("source_slug").and_then(Value::as_str).unwrap_or(""),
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
                    if only_keys && sk != "key_spawn" {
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
                            p.get("source_slug").and_then(Value::as_str).unwrap_or(""),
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
        }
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
        self.bump_revision();
        Ok(json!({"ok": true, "batch_id": batch_id, "quest_key": qk, "status": new_state}))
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
                reconciled_completed_count += 1;
                applied.push(json!({
                    "quest_id": db_qid,
                    "before_status": prev_st,
                    "after_status": "completed",
                    "evidence": ev_reason,
                }));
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

            // Compute strictly protected quantity
            let is_key_or_rec = matches!(it.category.as_str(), "Keys" | "Recipes" | "Maps");
            if ev.locked
                || ev.active_quest_unknown
                || is_key_or_rec
                || ev.is_cosmetic_needed
                || (protect_prof && ev.is_profession_needed)
                || (protect_high && ev.tier == "valuable")
            {
                protected_list.push(json!({
                    "item_id": it.id,
                    "name_ko": if it.ko.is_empty() { &it.en } else { &it.ko },
                    "stash_qty": stash_q,
                    "reason": ev.headline,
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
                format!("필요분 {keep_after}개 보존 후 초과 {freed_slots}칸 정리")
            } else {
                "진행·미래 의뢰 및 보호 연결 없음 (칸당 가치 순 안전 처분)".into()
            };
            candidates_raw.push((
                slot_val,
                json!({
                    "item_id": it.id,
                    "name_ko": if it.ko.is_empty() { &it.en } else { &it.ko },
                    "dispose_qty": dispose_qty,
                    "remove_qty": dispose_qty,
                    "keep_qty": keep_after,
                    "keep_after_qty": keep_after,
                    "slots_freed": freed_slots,
                    "freed_slots": freed_slots,
                    "unit_price": ev.unit_price,
                    "est_value": est_val,
                    "est_value_formatted": self.spec.format_currency(est_val),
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
            "note": format!("등록 창고 약 {reg_used_slots}/{cap}칸 사용 · 여유 {cur_free}칸 (목표 {tgt}칸)"),
        })
    }

    // -------------------------------------------------------------------------
    // 3. Post-Raid Triage, Deposit, Settlement & Raid P&L Analytics
    // -------------------------------------------------------------------------
    pub fn build_triage_json(&self) -> Value {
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
            let nm = if it.ko.is_empty() { &it.en } else { &it.ko };
            json!({
                "item_id": it.id,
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
                "est_value_formatted": self.spec.format_currency(est),
                "best_trader": if ev.best_trader.is_empty() { Value::Null } else { Value::String(ev.best_trader.clone()) },
                "headline": ev.headline,
                "reason": reason_override.unwrap_or_else(|| ev.action_label.clone()),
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
            let nm = if it.ko.is_empty() { &it.en } else { &it.ko };
            if ev.safe_pocket_qty > 0 {
                safe_pocket_total_units += ev.safe_pocket_qty;
                let sp_val = ev.safe_pocket_qty.saturating_mul(ev.unit_price);
                safe_pocket_preserved_value += sp_val;
                safe_pocket_preserved_items.push(json!({
                    "item_id": it.id,
                    "name_ko": nm,
                    "qty": ev.safe_pocket_qty,
                    "est_value": sp_val,
                    "est_value_formatted": self.spec.format_currency(sp_val),
                }));
            }
            let bag = ev.bag_qty.unwrap_or(0);
            let stash_plus_sp = ev.stash_qty.unwrap_or(0) + ev.safe_pocket_qty;
            if ev.active_quest_required > 0 {
                for aq in &ev.active_quests {
                    let qkey = format!("{}:{}", aq.quest_id, it.id);
                    if stash_plus_sp >= aq.remaining_need {
                        if seen_die_q.insert(qkey.clone()) {
                            quests_still_completed_if_died.push(json!({
                                "quest_id": aq.quest_id,
                                "title_ko": aq.title_ko,
                                "item_id": it.id,
                                "item_name_ko": nm,
                                "secured_qty": stash_plus_sp,
                                "required_qty": aq.remaining_need,
                            }));
                        }
                    } else if stash_plus_sp + bag >= aq.remaining_need && bag > 0 {
                        if seen_sat_q.insert(qkey) {
                            newly_satisfied_quests.push(json!({
                                "quest_id": aq.quest_id,
                                "title_ko": aq.title_ko,
                                "item_id": it.id,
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
                    format!("진행 의뢰 필요분 (가방 {}개 사망 시 손실 위험)", bag)
                } else if ev.future_quest_required > 0 {
                    format!("미래 의뢰 필요분 (가방 {}개)", bag)
                } else {
                    format!("개인 보호 잠금 품목 (가방 {}개)", bag)
                };
                at_risk_quest_items.push(json!({
                    "item_id": it.id,
                    "name_ko": nm,
                    "bag_qty": bag,
                    "unit_price": ev.unit_price,
                    "est_value": bag_val,
                    "est_value_formatted": self.spec.format_currency(bag_val),
                    "is_active_quest": ev.active_quest_required > 0,
                    "reason_ko": risk_reason,
                }));
            }
            if self.spec.rules.has_safe_pocket
                && self.spec.rules.death_safe_pocket_behavior != "keep_all"
            {
                let mut score: i64 = ev.unit_price.max(0);
                let mut protects_q = false;
                let mut sp_reason = format!("단가 {} 보호", self.spec.format_currency(ev.unit_price));
                if ev.active_quest_required > 0 && stash_plus_sp < ev.active_quest_required {
                    score += 1_000_000;
                    protects_q = true;
                    sp_reason = if stash_plus_sp + bag >= ev.active_quest_required {
                        "금고 이동 시 사망해도 현재 의뢰 충족 유지".into()
                    } else {
                        format!(
                            "진행 의뢰 부족분 보호 (사망 시 {}개 손실 차단)",
                            bag.min(ev.active_quest_required - stash_plus_sp)
                        )
                    };
                } else if ev.locked || ev.personal_target.unwrap_or(0) > 0 {
                    score += 100_000;
                    sp_reason = "개인 목표/잠금 품목 사망 손실 방지".into();
                } else if ev.future_quest_required > 0 {
                    score += 50_000;
                    sp_reason = "미래 스토리 의뢰 재료 사전 보호".into();
                } else if ev.is_cosmetic_needed {
                    score += 35_000;
                    sp_reason = "외형(스킨) 해금 재료 사망 손실 방지".into();
                }
                if score > 0 {
                    move_to_sp_cands.push((
                        score,
                        json!({
                            "item_id": it.id,
                            "name_ko": nm,
                            "bag_qty": bag,
                            "unit_price": ev.unit_price,
                            "stack_value": bag_val,
                            "stack_value_formatted": self.spec.format_currency(bag_val),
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
                verify_needed.push(mk_entry(
                    it,
                    ev,
                    bag,
                    bag,
                    0,
                    Some("창고 재고/의뢰 수량 미확인 · 매각 금지".into()),
                ));
                continue;
            }

            let protect_prof_triage = self.get_setting("overlay.protect_prof_mats.v1", "1") != "0";
            // Strictly obey `ev.safe_dispose_qty` (which already honors locked, quests, cosmetics, and `protect_prof_mats`)!
            let sell_q = if protect_prof_triage && ev.is_profession_needed {
                0
            } else {
                ev.safe_dispose_qty.clamp(0, bag)
            };
            let keep_q = bag - sell_q;

            if keep_q > 0 {
                if ev.active_quest_required > 0 {
                    turn_in.push(mk_entry(
                        it,
                        ev,
                        keep_q,
                        keep_q,
                        0,
                        Some(format!("진행 중 의뢰 필요분 ({keep_q}개 확보/제출)")),
                    ));
                } else {
                    let keep_reason = if ev.locked {
                        "개인 잠금 보호 · 창고 보관".to_string()
                    } else if ev.personal_target.unwrap_or(0) > 0 {
                        format!(
                            "개인 목표 {}개 보호 · 창고 보관",
                            ev.personal_target.unwrap_or(0)
                        )
                    } else if ev.future_quest_required > 0 {
                        format!("미래 스토리 의뢰 대비 ({keep_q}개 보관)")
                    } else if ev.is_cosmetic_needed {
                        ev.cosmetic_note.clone()
                    } else if ev.is_profession_needed {
                        ev.profession_note.clone()
                    } else {
                        "보호 수량 유지 · 창고 보관".to_string()
                    };
                    keep_stash.push(mk_entry(it, ev, keep_q, keep_q, 0, Some(keep_reason)));
                }
            }

            if sell_q > 0 {
                if ev.unit_price <= 0 {
                    verify_needed.push(mk_entry(
                        it,
                        ev,
                        sell_q,
                        0,
                        0,
                        Some("기준가/시세 미확인(0) · 매각 전 확인 필요".into()),
                    ));
                } else {
                    est_sell_total += sell_q.saturating_mul(ev.unit_price);
                    safe_sell.push(mk_entry(it, ev, sell_q, keep_q, sell_q, None));
                }
            }
        }

        let triage_signature = format!(
            "p{pid}:k{total_bag_items}:u{bag_total_units}:sp{safe_pocket_total_units}:s{est_sell_total}:{sig_hash:016x}"
        );
        let sell_fmt = self.spec.format_currency(est_sell_total);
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
                "total_bag_value_formatted": self.spec.format_currency(total_bag_value),
                "newly_satisfied_quests": newly_satisfied_quests,
                "cleared_briefing_goals": newly_satisfied_quests.len(),
            },
            "on_death": {
                "bag_loss_value": bag_loss_on_death,
                "bag_loss_value_formatted": self.spec.format_currency(bag_loss_on_death),
                "bag_loss_units": bag_loss_units_on_death,
                "at_risk_quest_items": at_risk_quest_items,
                "safe_pocket_preserved_units": safe_pocket_total_units,
                "safe_pocket_preserved_value": safe_pocket_preserved_value,
                "safe_pocket_preserved_value_formatted": self.spec.format_currency(safe_pocket_preserved_value),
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
                if ev.active_quest_unknown || ev.is_profession_needed || ev.unit_price <= 0 {
                    bag_q
                } else {
                    let sell_q = ev.safe_dispose_qty.clamp(0, bag_q);
                    bag_q - sell_q
                }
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

        if survived {
            for (iid, ev) in &evals {
                let bag_q = ev.bag_qty.unwrap_or(0);
                if bag_q <= 0 {
                    continue;
                }
                let deposit_q = if keep_only {
                    if ev.active_quest_unknown || ev.is_profession_needed || ev.unit_price <= 0 {
                        bag_q
                    } else {
                        let sell_q = ev.safe_dispose_qty.clamp(0, bag_q);
                        bag_q - sell_q
                    }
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

    pub fn record_trader_quote(&self, body: &Value) -> Result<Value, String> {
        self.ensure_extra_logistics_schema();
        let iid = body.get("item_id").and_then(Value::as_str).unwrap_or("").trim();
        let trader = body.get("trader").and_then(Value::as_str).unwrap_or("").trim();
        let price = body.get("price").and_then(Value::as_i64).unwrap_or(0);
        if iid.is_empty() || trader.is_empty() || price <= 0 {
            return Err("item_id, trader, price(>0)가 필요합니다.".into());
        }
        let _ = self.conn.execute(
            "INSERT OR REPLACE INTO HA_quotes(item_id, trader, price, seen) VALUES(?1, ?2, ?3, datetime('now'))",
            params![iid, trader, price],
        );
        Ok(json!({"ok": true, "item_id": iid, "trader": trader, "price": price}))
    }

    // -------------------------------------------------------------------------
    // 4. Item Drop Locations & Map Item Spawns
    // -------------------------------------------------------------------------
    pub fn get_item_locations_json(&self, item_id: &str, map_filter: &str) -> Value {
        self.ensure_extra_logistics_schema();
        let mf = map_filter.trim().to_lowercase();
        let mut sources = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT source_kind, source_name_ko, source_name_en, map_id, drop_chance_pct, odds_label, rolls_label, spot_count, req_profession, req_level, note_ko
             FROM HA_ItemDropSource WHERE item_id=?1 ORDER BY COALESCE(drop_chance_pct, 0) DESC, spot_count DESC LIMIT 50",
        ) {
            if let Ok(rows) = stmt.query_map(params![item_id], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, Option<f64>>(4)?,
                    r.get::<_, String>(5)?,
                    r.get::<_, String>(6)?,
                    r.get::<_, i64>(7)?,
                    r.get::<_, String>(8)?,
                    r.get::<_, i64>(9)?,
                    r.get::<_, String>(10)?,
                ))
            }) {
                for (sk, sko, sen, mid, pct, odds, rolls, spots, rprof, rlv, note) in rows.flatten() {
                    if !mf.is_empty() && !mid.is_empty() && mid.to_lowercase() != mf {
                        continue;
                    }
                    sources.push(json!({
                        "source_kind": sk,
                        "source_name_ko": if sko.is_empty() { &sen } else { &sko },
                        "source_name_en": sen,
                        "map_id": mid,
                        "drop_chance_pct": pct,
                        "odds_label": odds,
                        "rolls_label": rolls,
                        "spot_count": spots,
                        "req_profession": rprof,
                        "req_level": rlv,
                        "note_ko": note,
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

        let mut ranked: Vec<(i32, i64, Value)> = Vec::new();
        for it in &self.cached_items {
            let Some(&cnt) = items_spots.get(&it.id) else { continue };
            let ko_norm = normalize_lookup_key(&it.ko);
            let en_norm = normalize_lookup_key(&it.en);
            let id_norm = normalize_lookup_key(&it.id);
            let mut rank = if items_has_direct.contains(&it.id) { 2 } else { 3 };
            if !qn.is_empty() {
                if ko_norm == qn || en_norm == qn {
                    rank = 0;
                } else if ko_norm.starts_with(&qn) || en_norm.starts_with(&qn) {
                    rank = 1;
                } else if !ko_norm.contains(&qn) && !en_norm.contains(&qn) && !id_norm.contains(&qn)
                {
                    continue;
                }
            }
            let disp_ko = if it.ko.is_empty() {
                it.en.clone()
            } else {
                it.ko.clone()
            };
            let max_pct = items_max_pct
                .get(&it.id)
                .copied()
                .map(|v| (v * 10.0).round() / 10.0);
            ranked.push((
                rank,
                cnt,
                json!({
                    "item_id": it.id,
                    "ko": disp_ko,
                    "name_ko": disp_ko,
                    "en": it.en,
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
        let mid = map_id.trim().to_lowercase();
        let kind_ko = |k: &str| -> &'static str {
            match k {
                "gathering" => "채집 노드",
                "key_spawn" => "열쇠 고정 스폰",
                "loose" => "바닥 배치 루트",
                "container" => "컨테이너 드롭",
                _ => "획득 지점",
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
            "SELECT point_id, source_kind, source_name_ko, COALESCE(floor_id, 'surface'),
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
                    r.get::<_, f64>(4)?,
                    r.get::<_, f64>(5)?,
                    r.get::<_, Option<f64>>(6)?,
                    r.get::<_, Option<f64>>(7)?,
                    r.get::<_, String>(8)?,
                ))
            }) {
                for (pid, sk, sn, fl, nx, ny, spc, pop, note) in rows.flatten() {
                    if !seen_pids.insert(pid.clone()) {
                        continue;
                    }
                    let odds = if sk == "key_spawn" {
                        "고정 스폰".to_string()
                    } else if sk == "gathering" {
                        "채집 확정".to_string()
                    } else {
                        String::new()
                    };
                    recs.push(SpawnRec {
                        point_id: pid,
                        source_kind: sk,
                        source_name_ko: sn,
                        floor_id: if fl.is_empty() { "surface".into() } else { fl },
                        nx,
                        ny,
                        drop_chance_pct: pop,
                        odds_label: odds,
                        rolls_label: String::new(),
                        spawn_chance_pct: spc,
                        note_ko: note,
                    });
                }
            }
        }

        // 2. Container spawn points joined via `HA_ItemDropSource.source_slug`
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT sp.point_id, ds.source_kind,
                    CASE WHEN ds.source_name_ko != '' THEN ds.source_name_ko ELSE sp.source_name_ko END,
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
                    r.get::<_, f64>(4)?,
                    r.get::<_, f64>(5)?,
                    r.get::<_, Option<f64>>(6)?,
                    r.get::<_, String>(7)?,
                    r.get::<_, String>(8)?,
                    r.get::<_, Option<f64>>(9)?,
                    r.get::<_, String>(10)?,
                ))
            }) {
                for (pid, sk, sn, fl, nx, ny, dpct, odds, rolls, spc, note) in rows.flatten() {
                    if !seen_pids.insert(pid.clone()) {
                        continue;
                    }
                    recs.push(SpawnRec {
                        point_id: pid,
                        source_kind: sk,
                        source_name_ko: sn,
                        floor_id: if fl.is_empty() { "surface".into() } else { fl },
                        nx,
                        ny,
                        drop_chance_pct: dpct,
                        odds_label: odds,
                        rolls_label: rolls,
                        spawn_chance_pct: spc,
                        note_ko: note,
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
            let lm = nearest_landmark(cx, cy);
            hotspots.push(json!({
                "rank": rank,
                "nx": (cx * 10000.0).round() / 10000.0,
                "ny": (cy * 10000.0).round() / 10000.0,
                "floor_id": fl_id,
                "count": members.len(),
                "landmark": lm,
                "max_drop_chance_pct": max_p.map(|v| (v * 10.0).round() / 10.0),
                "sources_summary": src_names.join(" · "),
                "label_ko": format!("H{rank} ({}곳)", members.len()),
            }));
        }

        let points: Vec<Value> = shown
            .iter()
            .map(|r| {
                json!({
                    "point_id": r.point_id,
                    "source_kind": r.source_kind,
                    "source_kind_ko": kind_ko(&r.source_kind),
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

        let item_ko = self
            .get_item_by_id(item_id)
            .map(|it| if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() })
            .unwrap_or_else(|| item_id.to_string());
        let map_name_ko = self
            .declared_maps()
            .into_iter()
            .find(|(id, _, _)| id == &mid)
            .map(|(_, ko, _)| ko)
            .unwrap_or_else(|| mid.clone());

        json!({
            "map_id": mid,
            "map_name_ko": map_name_ko,
            "item_id": item_id,
            "item_ko": item_ko,
            "item_name_ko": item_ko,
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
                .run_to_completion(128, Duration::from_millis(5), None)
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

    /// Multi-Floor Floor-Aware TSP Route Optimizer (`v4.5.0`, 100% Game-Agnostic):
    /// Orders an arbitrary set of quest/item/key/bookmark nodes into the shortest open-TSP tour
    /// respecting dungeon entrance portals and vertical floor transitions, optionally connecting
    /// the nearest non-combat extraction point and applying directly to HUD temporary waypoints.
    pub fn optimize_map_route_json(&mut self, map_id: &str, body: &Value) -> Result<Value, String> {
        let mid = map_id.trim().to_lowercase();
        let raw_nodes = body
            .get("nodes")
            .and_then(Value::as_array)
            .ok_or_else(|| "최적화할 노드 목록(nodes)이 비어 있습니다.".to_string())?;
        if raw_nodes.is_empty() {
            return Err("최소 1개 이상의 지점을 선택해 주세요.".into());
        }

        let scale_m = self.effective_map_scale_meters(&mid).max(100.0);

        // Read declarative floor order & dungeon entrance portals from `bundle.dungeon_maps`
        let mut floor_rank: HashMap<String, i32> = HashMap::new();
        floor_rank.insert("surface".into(), 0);
        let mut entrances: Vec<(f64, f64)> = Vec::new();
        if let Some(mcfg) = self
            .bundle
            .dungeon_maps
            .get("maps")
            .and_then(|m| m.get(&mid))
        {
            if let Some(fls) = mcfg.get("floors").and_then(Value::as_array) {
                for fl in fls {
                    if let Some(fid) = fl.get("floor_id").and_then(Value::as_str) {
                        let idx = fl.get("floor_index").and_then(Value::as_i64).unwrap_or(0) as i32;
                        floor_rank.insert(fid.to_string(), idx);
                    }
                }
            }
            if let Some(pins) = mcfg.get("tactical_pins").and_then(Value::as_array) {
                for tp in pins {
                    if tp.get("kind").and_then(Value::as_str) == Some("entrance") {
                        let enx = tp.get("nx").and_then(Value::as_f64).unwrap_or(-1.0);
                        let eny = tp.get("ny").and_then(Value::as_f64).unwrap_or(-1.0);
                        if (0.0..=1.0).contains(&enx) && (0.0..=1.0).contains(&eny) {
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

        let mut nodes: Vec<RNode> = Vec::new();
        for (i, n) in raw_nodes.iter().take(24).enumerate() {
            let nx = n.get("nx").and_then(Value::as_f64).unwrap_or(-1.0);
            let ny = n.get("ny").and_then(Value::as_f64).unwrap_or(-1.0);
            if !(0.0..=1.0).contains(&nx) || !(0.0..=1.0).contains(&ny) {
                continue;
            }
            let fid = n
                .get("floor_id")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .unwrap_or("surface")
                .to_string();
            let fidx = floor_rank.get(&fid).copied().unwrap_or(if fid == "surface" { 0 } else { 1 });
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
        if nodes.is_empty() {
            return Err("유효한 좌표(0~1)를 가진 노드가 없습니다.".into());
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

        let start_opt: Option<(f64, f64, i32)> = body
            .get("start")
            .and_then(|s| {
                let sx = s.get("nx").and_then(Value::as_f64)?;
                let sy = s.get("ny").and_then(Value::as_f64)?;
                let sf = s.get("floor_id").and_then(Value::as_str).unwrap_or("surface");
                let sf_idx = floor_rank.get(sf).copied().unwrap_or(0);
                Some((sx.clamp(0.0, 1.0), sy.clamp(0.0, 1.0), sf_idx))
            })
            .or_else(|| {
                self.player_positions
                    .get(&mid)
                    .map(|pp| (pp.nx, pp.ny, 0))
            });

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

        // Optional nearest non-combat extraction point connected to the final stop
        let include_extract = body
            .get("include_extract")
            .and_then(Value::as_bool)
            .unwrap_or(true);
        let mut recommended_extract = Value::Null;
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
                let mut best_ex: Option<(f64, Value)> = None;
                for b in &ref_beacons {
                    let is_open = confirmed_open_ids.contains(&b.beacon_id);
                    if has_confirmed_open && !is_open {
                        continue;
                    }
                    let d = leg_cost((ln.nx, ln.ny, ln.floor_idx), (b.nx, b.ny, 0));
                    if best_ex.as_ref().map_or(true, |(bd, _)| d < *bd) {
                        let lbl = if b.label.trim().is_empty() {
                            "탈출구"
                        } else {
                            b.label.as_str()
                        };
                        best_ex = Some((
                            d,
                            json!({
                                "beacon_id": b.beacon_id,
                                "label": lbl,
                                "nx": (b.nx * 10000.0).round() / 10000.0,
                                "ny": (b.ny * 10000.0).round() / 10000.0,
                                "floor_id": "surface",
                                "leg_meters": d.round() as i64,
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
                if let Some((_, ev)) = best_ex {
                    recommended_extract = ev;
                }
            }
        }

        let mut ordered_out = Vec::with_capacity(best_order.len());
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

        let apply_to_hud = body
            .get("apply_to_hud")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let mut applied_count = 0usize;
        if apply_to_hud {
            self.clear_temp_waypoints(Some(&mid));
            for item in &ordered_out {
                let nx = item["nx"].as_f64().unwrap_or(0.5);
                let ny = item["ny"].as_f64().unwrap_or(0.5);
                let lbl = item["label"].as_str().unwrap_or("");
                let _ = self.add_temp_waypoint(&mid, nx, ny, lbl);
                applied_count += 1;
            }
            if let Some(ex) = recommended_extract.as_object() {
                if let (Some(ex_x), Some(ex_y)) = (ex.get("nx").and_then(Value::as_f64), ex.get("ny").and_then(Value::as_f64)) {
                    let ex_lbl = format!("🏁 {}", ex.get("label").and_then(Value::as_str).unwrap_or("탈출구"));
                    let _ = self.add_temp_waypoint(&mid, ex_x, ex_y, &ex_lbl);
                    applied_count += 1;
                }
            }
        }

        let mut res = json!({
            "ok": true,
            "map_id": mid,
            "used_player_start": start_opt.is_some(),
            "ordered_nodes": ordered_out,
            "recommended_extract": recommended_extract,
            "total_meters": total_meters,
            "original_meters": original_rounded,
            "saved_meters": saved_meters,
            "floor_transitions": floor_transitions,
            "applied_to_hud": apply_to_hud,
            "applied_count": applied_count,
            "message": format!(
                "최단 동선 정렬 완료: {}곳 · 약 {}m (기존 대비 {}m 단축 · 층 이동 {}회)",
                best_order.len(),
                total_meters,
                saved_meters,
                floor_transitions
            ),
        });
        if apply_to_hud {
            res["map"] = self.build_map_pins_json(&mid);
        }
        Ok(res)
    }
}
