//! Declarative Profession Materials Progression & Cosmetic Skin Tracker (`pa-db`).
//!
//! Seeds and queries `HA_CosmeticSchema`, `HA_CosmeticRequirement`, `HA_CraftingRecipe`,
//! and `HA_CraftingRequirement` without overwriting user progress or scanned materials.

use std::collections::HashMap;

use rusqlite::params;
use serde_json::{json, Value};

use crate::store::{normalize_lookup_key, split_bilingual_smart_rust, NativeStore};

const RANK_TIERS: &[(i64, &str, &str, i64, i64)] = &[
    (1, "apprentice", "견습생", 1, 74),
    (2, "journeyman", "숙련공", 75, 149),
    (3, "expert", "전문가", 150, 224),
    (4, "artisan", "장인", 225, 299),
    (5, "mastercrafter", "대가", 300, 375),
];

pub fn skill_level_to_tier_meta(level: i64) -> (i64, &'static str, &'static str, Option<i64>, &'static str) {
    let lv = level.max(1);
    for (idx, &(tnum, rkey, rko, lo, hi)) in RANK_TIERS.iter().enumerate() {
        if (lo..=hi).contains(&lv) || idx + 1 == RANK_TIERS.len() {
            if let Some(&(_, _, next_ko, next_lo, _)) = RANK_TIERS.get(idx + 1) {
                return (tnum, rkey, rko, Some(next_lo), next_ko);
            }
            return (tnum, rkey, rko, None, "");
        }
    }
    (1, "apprentice", "견습생", Some(75), "숙련공")
}

fn slugify_id(prefix: &str, text: &str) -> String {
    let mut s = String::new();
    let mut prev_u = false;
    for ch in text.trim().chars() {
        if ch.is_alphanumeric() {
            for lc in ch.to_lowercase() {
                s.push(lc);
            }
            prev_u = false;
        } else if !prev_u && !s.is_empty() {
            s.push('_');
            prev_u = true;
        }
    }
    let clean = s.trim_matches('_');
    let slug: String = clean.chars().take(48).collect();
    if slug.is_empty() {
        format!("{prefix}_custom")
    } else {
        format!("{prefix}_{slug}")
    }
}

impl NativeStore {
    pub fn ensure_and_seed_professions_cosmetics(&self) {
        if self
            .prof_cosmetics_seeded
            .load(std::sync::atomic::Ordering::Acquire)
        {
            return;
        }
        let _ = self.conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS HA_CosmeticSchema (
                 schema_id     TEXT PRIMARY KEY,
                 character_key TEXT NOT NULL DEFAULT 'all',
                 slot_type     TEXT NOT NULL DEFAULT 'outfit',
                 name_ko       TEXT NOT NULL,
                 name_en       TEXT NOT NULL DEFAULT '',
                 status        TEXT NOT NULL DEFAULT 'discovered',
                 unlock_level  INTEGER,
                 source_note   TEXT NOT NULL DEFAULT '',
                 updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
             );
             CREATE TABLE IF NOT EXISTS HA_CosmeticRequirement (
                 schema_id     TEXT NOT NULL,
                 item_id       TEXT NOT NULL,
                 required_qty  INTEGER,
                 submitted_qty INTEGER NOT NULL DEFAULT 0,
                 PRIMARY KEY (schema_id, item_id)
             );
             CREATE TABLE IF NOT EXISTS HA_CraftingRecipe (
                 recipe_key      TEXT PRIMARY KEY,
                 profession      TEXT NOT NULL,
                 rank_tier       TEXT NOT NULL DEFAULT 'apprentice',
                 min_skill_level INTEGER NOT NULL DEFAULT 1,
                 output_item_id  TEXT NOT NULL DEFAULT '',
                 name_ko         TEXT NOT NULL,
                 name_en         TEXT NOT NULL DEFAULT '',
                 learned         INTEGER NOT NULL DEFAULT 0,
                 source          TEXT NOT NULL DEFAULT 'seed',
                 updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
             );
             CREATE TABLE IF NOT EXISTS HA_CraftingRequirement (
                 recipe_key    TEXT NOT NULL,
                 item_id       TEXT NOT NULL,
                 required_qty  INTEGER,
                 PRIMARY KEY (recipe_key, item_id)
             );",
        );

        let seed_recipes = self
            .bundle
            .profession_and_cosmetics
            .get("seed_recipes")
            .and_then(Value::as_array);
        let seed_cosmetics = self
            .bundle
            .profession_and_cosmetics
            .get("seed_cosmetics")
            .and_then(Value::as_array);

        let cur_rc: i64 = self
            .conn
            .query_row("SELECT COUNT(*) FROM HA_CraftingRecipe", [], |r| r.get(0))
            .unwrap_or(0);
        let cur_cc: i64 = self
            .conn
            .query_row("SELECT COUNT(*) FROM HA_CosmeticSchema", [], |r| r.get(0))
            .unwrap_or(0);

        let target_rc = seed_recipes.map_or(0, |a| a.len() as i64);
        let target_cc = seed_cosmetics.map_or(0, |a| a.len() as i64);
        if cur_rc >= target_rc && cur_cc >= target_cc {
            self.prof_cosmetics_seeded
                .store(true, std::sync::atomic::Ordering::Release);
            return;
        }

        if let Some(recs) = seed_recipes {
            for rec in recs {
                let Some(rkey) = rec.get("recipe_key").and_then(Value::as_str).filter(|s| !s.is_empty()) else {
                    continue;
                };
                let prof = rec.get("profession").and_then(Value::as_str).unwrap_or("").to_lowercase();
                let rtier = rec.get("rank_tier").and_then(Value::as_str).unwrap_or("apprentice");
                let min_lv = rec.get("min_skill_level").and_then(Value::as_i64).unwrap_or(1).max(1);
                let out_id = rec.get("output_item_id").and_then(Value::as_str).unwrap_or("");
                let nko = rec.get("name_ko").and_then(Value::as_str).unwrap_or(rkey);
                let nen = rec.get("name_en").and_then(Value::as_str).unwrap_or("");
                let lrn = i64::from(rec.get("learned").and_then(Value::as_bool).unwrap_or(false));
                let _ = self.conn.execute(
                    "INSERT OR IGNORE INTO HA_CraftingRecipe(recipe_key, profession, rank_tier, min_skill_level, output_item_id, name_ko, name_en, learned, source)
                     VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, 'seed')",
                    params![rkey, prof, rtier, min_lv, out_id, nko, nen, lrn],
                );
                if let Some(ings) = rec.get("ingredients").and_then(Value::as_array) {
                    for ing in ings {
                        let Some(iid) = ing.get("item_id").and_then(Value::as_str).filter(|s| !s.is_empty()) else {
                            continue;
                        };
                        let rq = ing.get("required_qty").and_then(Value::as_i64).filter(|&q| q >= 1);
                        let _ = self.conn.execute(
                            "INSERT OR IGNORE INTO HA_CraftingRequirement(recipe_key, item_id, required_qty)
                             VALUES(?1, ?2, ?3)",
                            params![rkey, iid, rq],
                        );
                    }
                }
            }
        }

        if let Some(coss) = seed_cosmetics {
            for cos in coss {
                let Some(sid) = cos.get("schema_id").and_then(Value::as_str).filter(|s| !s.is_empty()) else {
                    continue;
                };
                let ck = cos.get("character_key").and_then(Value::as_str).unwrap_or("all").to_lowercase();
                let stype = cos.get("slot_type").and_then(Value::as_str).unwrap_or("outfit");
                let nko = cos.get("name_ko").and_then(Value::as_str).unwrap_or(sid);
                let nen = cos.get("name_en").and_then(Value::as_str).unwrap_or("");
                let status = cos.get("status").and_then(Value::as_str).unwrap_or("discovered");
                let ulv = cos.get("unlock_level").and_then(Value::as_i64).filter(|&v| v >= 1);
                let snote = cos.get("source_note").and_then(Value::as_str).unwrap_or("");
                let _ = self.conn.execute(
                    "INSERT OR IGNORE INTO HA_CosmeticSchema(schema_id, character_key, slot_type, name_ko, name_en, status, unlock_level, source_note)
                     VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
                    params![sid, ck, stype, nko, nen, status, ulv, snote],
                );
                if let Some(ings) = cos.get("ingredients").and_then(Value::as_array) {
                    for ing in ings {
                        let Some(iid) = ing.get("item_id").and_then(Value::as_str).filter(|s| !s.is_empty()) else {
                            continue;
                        };
                        let rq = ing.get("required_qty").and_then(Value::as_i64).filter(|&q| q >= 1);
                        let _ = self.conn.execute(
                            "INSERT OR IGNORE INTO HA_CosmeticRequirement(schema_id, item_id, required_qty, submitted_qty)
                             VALUES(?1, ?2, ?3, 0)",
                            params![sid, iid, rq],
                        );
                    }
                }
            }
        }
        self.prof_cosmetics_seeded
            .store(true, std::sync::atomic::Ordering::Release);
    }

    pub fn profile_owned_totals_map(&self, profile_id: i64) -> HashMap<String, (i64, i64, i64)> {
        let mut map: HashMap<String, (i64, i64, i64)> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT item_id, location, owned_qty FROM HA_StashInventory WHERE profile_id=?1",
        ) {
            if let Ok(rows) = stmt.query_map(params![profile_id], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, i64>(2)?,
                ))
            }) {
                for (iid, loc, qty) in rows.flatten() {
                    let entry = map.entry(iid).or_insert((0, 0, 0));
                    let q = qty.max(0);
                    match loc.as_str() {
                        "stash" => entry.0 += q,
                        "bag" => entry.1 += q,
                        "safe_pocket" => entry.2 += q,
                        _ => {}
                    }
                }
            }
        }
        // Also merge safe_pocket quantities persisted in `settings['stash.safe_pocket.p{pid}.v1']`
        let sp_json = self.get_setting(&format!("stash.safe_pocket.p{profile_id}.v1"), "{}");
        if let Ok(sp_map) = serde_json::from_str::<HashMap<String, i64>>(&sp_json) {
            for (iid, qty) in sp_map {
                let q = qty.max(0);
                if q > 0 {
                    let entry = map.entry(iid).or_insert((0, 0, 0));
                    entry.2 = entry.2.max(q);
                }
            }
        }
        map
    }

    pub fn list_cosmetics_vec(&self, char_override: Option<&str>) -> Vec<Value> {
        self.ensure_and_seed_professions_cosmetics();
        let prof = self.active_profile();
        let ckey = char_override
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .unwrap_or(&prof.character_key)
            .to_lowercase();
        let cur_lv = prof.character_level.max(1);
        let owned_map = self.profile_owned_totals_map(prof.profile_id);

        // Preload all requirements grouped by schema_id
        let mut req_by_sid: HashMap<String, Vec<(String, Option<i64>, i64)>> = HashMap::new();
        if let Ok(mut rstmt) = self.conn.prepare(
            "SELECT schema_id, item_id, required_qty, COALESCE(submitted_qty, 0) FROM HA_CosmeticRequirement",
        ) {
            if let Ok(rrows) = rstmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, Option<i64>>(2)?,
                    r.get::<_, i64>(3)?,
                ))
            }) {
                for (sid, iid, rq, sq) in rrows.flatten() {
                    req_by_sid.entry(sid).or_default().push((iid, rq, sq.max(0)));
                }
            }
        }

        let ui_lang = self.ui_language();
        let mut cos_i18n_by_id: HashMap<&str, (&str, &str, &str)> = HashMap::new();
        if let Some(seed_arr) = self
            .bundle
            .profession_and_cosmetics
            .get("seed_cosmetics")
            .and_then(Value::as_array)
        {
            for sc in seed_arr {
                if let Some(sc_id) = sc.get("schema_id").and_then(Value::as_str) {
                    let szh = sc.get("name_zh").and_then(Value::as_str).unwrap_or("");
                    let sja = sc.get("name_ja").and_then(Value::as_str).unwrap_or("");
                    let sn_loc = match ui_lang.as_str() {
                        "en" => sc.get("source_note_en").and_then(Value::as_str).unwrap_or(""),
                        "zh" => sc.get("source_note_zh").and_then(Value::as_str).unwrap_or(""),
                        "ja" => sc.get("source_note_ja").and_then(Value::as_str).unwrap_or(""),
                        _ => "",
                    };
                    cos_i18n_by_id.insert(sc_id, (szh, sja, sn_loc));
                }
            }
        }

        let mut out = Vec::new();
        let sql = "SELECT schema_id, character_key, slot_type, name_ko, name_en, status, unlock_level, source_note, updated_at
                   FROM HA_CosmeticSchema
                   WHERE (?1 = 'all' OR character_key = ?1 OR character_key = 'all')
                   ORDER BY CASE status
                       WHEN 'discovered' THEN 0
                       WHEN 'locked_level' THEN 1
                       WHEN 'locked_drop' THEN 2
                       WHEN 'crafted' THEN 3
                       ELSE 4 END,
                       COALESCE(unlock_level, 999), name_ko";
        if let Ok(mut stmt) = self.conn.prepare(sql) {
            if let Ok(rows) = stmt.query_map(params![ckey], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, String>(4)?,
                    r.get::<_, String>(5)?,
                    r.get::<_, Option<i64>>(6)?,
                    r.get::<_, String>(7)?,
                    r.get::<_, String>(8)?,
                ))
            }) {
                for (sid, ck, stype, nko, nen, status, ulv, snote, upd) in rows.flatten() {
                    let reqs = req_by_sid.remove(&sid).unwrap_or_default();
                    let mut ings_json = Vec::new();
                    let mut all_satisfied = !reqs.is_empty();
                    for (iid, rq_opt, sub_q) in reqs {
                        let (st_q, bg_q, sp_q) = owned_map.get(&iid).copied().unwrap_or((0, 0, 0));
                        let owned_tot = st_q + bg_q + sp_q;
                        let (item_ko, item_en, item_zh, item_ja, item_disp) = self
                            .get_item_by_id(&iid)
                            .map(|it| {
                                let ko = if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() };
                                (
                                    ko,
                                    it.en.clone(),
                                    it.zh.clone(),
                                    it.ja.clone(),
                                    it.name_for_lang(&ui_lang).to_string(),
                                )
                            })
                            .unwrap_or_else(|| {
                                (iid.clone(), iid.clone(), iid.clone(), iid.clone(), iid.clone())
                            });
                        let rem_req = rq_opt.map(|rq| (rq - sub_q).max(0));
                        let shortage = rem_req.map(|rem| (rem - owned_tot).max(0));
                        if shortage.unwrap_or(1) > 0 {
                            all_satisfied = false;
                        }
                        ings_json.push(json!({
                            "item_id": iid,
                            "name": item_disp,
                            "name_ko": item_ko,
                            "name_en": item_en,
                            "name_zh": item_zh,
                            "name_ja": item_ja,
                            "required_qty": rq_opt,
                            "submitted_qty": sub_q,
                            "remaining_req": rem_req,
                            "stash_qty": st_q,
                            "bag_qty": bg_q,
                            "owned_total": owned_tot + sub_q,
                            "shortage": shortage,
                        }));
                    }
                    let lv_rem = ulv.map(|u| (u - cur_lv).max(0));
                    let can_craft = status == "discovered" && all_satisfied;
                    let (nzh_s, nja_s, sn_loc_s) = cos_i18n_by_id
                        .get(sid.as_str())
                        .copied()
                        .unwrap_or(("", "", ""));
                    let nzh = if nzh_s.is_empty() { nen.as_str() } else { nzh_s };
                    let nja = if nja_s.is_empty() { nen.as_str() } else { nja_s };
                    let disp_name = match ui_lang.as_str() {
                        "ko" => if nko.is_empty() { nen.as_str() } else { nko.as_str() },
                        "zh" => if !nzh.is_empty() { nzh } else { nen.as_str() },
                        "ja" => if !nja.is_empty() { nja } else { nen.as_str() },
                        _ => if nen.is_empty() { nko.as_str() } else { nen.as_str() },
                    };
                    let eff_snote = if ui_lang == "ko" {
                        snote.as_str()
                    } else if !sn_loc_s.is_empty() {
                        sn_loc_s
                    } else {
                        ""
                    };
                    out.push(json!({
                        "schema_id": sid,
                        "character_key": ck,
                        "slot_type": stype,
                        "name": disp_name,
                        "name_ko": nko,
                        "name_en": nen,
                        "name_zh": nzh,
                        "name_ja": nja,
                        "status": status,
                        "unlock_level": ulv,
                        "levels_remaining": lv_rem,
                        "can_craft_now": can_craft,
                        "source_note": eff_snote,
                        "source_note_ko": snote,
                        "updated_at": upd,
                        "ingredients": ings_json,
                    }));
                }
            }
        }
        out
    }

    pub fn save_cosmetic_from_body(&self, body: &Value) -> Result<Value, String> {
        self.ensure_and_seed_professions_cosmetics();
        let prof = self.active_profile();
        let sid_in = body.get("schema_id").and_then(Value::as_str).unwrap_or("").trim();
        let status_in = body.get("status").and_then(Value::as_str).unwrap_or("discovered").trim();

        // Quick status toggle path (`data-cos-toggle`)
        if !sid_in.is_empty() && body.get("name_ko").is_none() && body.get("ingredients").is_none() {
            let updated = self
                .conn
                .execute(
                    "UPDATE HA_CosmeticSchema SET status=?1, updated_at=datetime('now') WHERE schema_id=?2",
                    params![status_in, sid_in],
                )
                .unwrap_or(0);
            if updated == 0 {
                return Err(format!("외형 스키마를 찾을 수 없습니다: {sid_in}"));
            }
            if matches!(status_in, "crafted" | "owned") {
                self.mark_cosmetic_items_stash_stale(sid_in, "cosmetic_crafted");
            }
            self.bump_revision();
            let list = self.list_cosmetics_vec(None);
            return Ok(json!({"ok": true, "schema_id": sid_in, "status": status_in, "cosmetics": list, "schemas": list}));
        }

        let name_ko = body
            .get("name_ko")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim();
        if name_ko.is_empty() && sid_in.is_empty() {
            return Err("외형 이름(name_ko) 또는 schema_id가 필요합니다.".into());
        }
        let ckey = body
            .get("character_key")
            .and_then(Value::as_str)
            .unwrap_or(&prof.character_key)
            .trim()
            .to_lowercase();
        let stype = body.get("slot_type").and_then(Value::as_str).unwrap_or("outfit");
        let ulv = body.get("unlock_level").and_then(Value::as_i64).filter(|&v| v >= 1);
        let snote = body.get("source_note").and_then(Value::as_str).unwrap_or("");
        let sid = if !sid_in.is_empty() {
            sid_in.to_string()
        } else {
            slugify_id(&format!("cos_{ckey}"), name_ko)
        };
        let name_en = body.get("name_en").and_then(Value::as_str).unwrap_or("");
        let _ = self.conn.execute(
            "INSERT INTO HA_CosmeticSchema(schema_id, character_key, slot_type, name_ko, name_en, status, unlock_level, source_note, updated_at)
             VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, datetime('now'))
             ON CONFLICT(schema_id) DO UPDATE SET
               status=excluded.status,
               unlock_level=COALESCE(excluded.unlock_level, HA_CosmeticSchema.unlock_level),
               source_note=CASE WHEN excluded.source_note != '' THEN excluded.source_note ELSE HA_CosmeticSchema.source_note END,
               updated_at=datetime('now')",
            params![sid, ckey, stype, if name_ko.is_empty() { &sid } else { name_ko }, name_en, status_in, ulv, snote],
        );
        if let Some(ings) = body.get("ingredients").and_then(Value::as_array) {
            let _ = self.conn.execute("DELETE FROM HA_CosmeticRequirement WHERE schema_id=?1", params![sid]);
            for ing in ings {
                if let Some(iid) = ing.get("item_id").and_then(Value::as_str).filter(|s| !s.is_empty()) {
                    let rq = ing.get("required_qty").and_then(Value::as_i64).filter(|&q| q >= 1);
                    let sq = ing.get("submitted_qty").and_then(Value::as_i64).unwrap_or(0).max(0);
                    let _ = self.conn.execute(
                        "INSERT OR REPLACE INTO HA_CosmeticRequirement(schema_id, item_id, required_qty, submitted_qty)
                         VALUES(?1, ?2, ?3, ?4)",
                        params![sid, iid, rq, sq],
                    );
                }
            }
        }
        if matches!(status_in, "crafted" | "owned") {
            self.mark_cosmetic_items_stash_stale(&sid, "cosmetic_crafted");
        }
        let list = self.list_cosmetics_vec(None);
        self.bump_revision();
        Ok(json!({"ok": true, "schema_id": sid, "cosmetics": list, "schemas": list}))
    }

    pub fn delete_cosmetic(&self, schema_id: &str) -> Result<Value, String> {
        let _ = self.conn.execute("DELETE FROM HA_CosmeticRequirement WHERE schema_id=?1", params![schema_id]);
        let _ = self.conn.execute("DELETE FROM HA_CosmeticSchema WHERE schema_id=?1", params![schema_id]);
        let list = self.list_cosmetics_vec(None);
        self.bump_revision();
        Ok(json!({"ok": true, "deleted": schema_id, "cosmetics": list, "schemas": list}))
    }

    /// Reconcile & persist an in-game `[` Appearance (`외형`) scan!
    /// Matches existing DB schema (including weapon skin base titles like `슐라크` -> `슐라크 - 숏소드`),
    /// preserves & marks consumed (`◇✓` / `×0`) ingredients as `submitted_qty = required_qty`,
    /// and marks completed/owned skins as `status = 'crafted'` so `'스'` borders turn off automatically!
    pub fn persist_scanned_cosmetic(
        &self,
        raw_skin_name: &str,
        char_key: &str,
        slot_type: &str,
        status: &str,
        unlock_level: Option<i64>,
        source_note: &str,
        scanned_ings: &[(String, Option<i64>, i64, bool)], // (item_id, req_qty, sub_qty, consumed_ui)
        consumed_checkmarks: usize,
    ) -> (String, String, Vec<Value>) {
        self.ensure_and_seed_professions_cosmetics();
        let (sk_ko, sk_en_opt, sk_closed) = split_bilingual_smart_rust(raw_skin_name);
        let norm_sk = normalize_lookup_key(if sk_ko.is_empty() { raw_skin_name } else { &sk_ko });
        let norm_en = if sk_closed {
            sk_en_opt.as_deref().map(normalize_lookup_key).unwrap_or_default()
        } else {
            String::new()
        };

        let mut matched_sid = String::new();
        let mut display_name = if !sk_ko.is_empty() { sk_ko } else { raw_skin_name.trim().to_string() };

        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT schema_id, name_ko, name_en FROM HA_CosmeticSchema WHERE character_key=?1 OR character_key='all'",
        ) {
            if let Ok(rows) = stmt.query_map(params![char_key], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                ))
            }) {
                for (sid, er_ko, er_en) in rows.flatten() {
                    let er_ko_base = normalize_lookup_key(er_ko.split(" - ").next().unwrap_or(&er_ko));
                    let er_en_base = normalize_lookup_key(er_en.split(" - ").next().unwrap_or(&er_en));
                    let ko_match = !norm_sk.is_empty()
                        && (normalize_lookup_key(&er_ko) == norm_sk || (!er_ko_base.is_empty() && er_ko_base == norm_sk));
                    let en_match = !norm_en.is_empty()
                        && (normalize_lookup_key(&er_en) == norm_en || (!er_en_base.is_empty() && er_en_base == norm_en));
                    if ko_match || en_match {
                        matched_sid = sid;
                        display_name = er_ko;
                        break;
                    }
                }
            }
        }

        let final_sid = if !matched_sid.is_empty() {
            matched_sid.clone()
        } else {
            slugify_id(&format!("cos_{char_key}"), &display_name)
        };

        // Reconcile previous ingredients with consumed checkmarks (`◇✓`) & active remaining rows
        let mut merged_reqs: Vec<(String, Option<i64>, i64)> = Vec::new();
        let mut prev_reqs: Vec<(String, Option<i64>, i64)> = Vec::new();
        if !matched_sid.is_empty() {
            if let Ok(mut pstmt) = self.conn.prepare(
                "SELECT item_id, required_qty, COALESCE(submitted_qty, 0) FROM HA_CosmeticRequirement WHERE schema_id=?1",
            ) {
                if let Ok(prows) = pstmt.query_map(params![matched_sid], |r| {
                    Ok((r.get::<_, String>(0)?, r.get::<_, Option<i64>>(1)?, r.get::<_, i64>(2)?))
                }) {
                    prev_reqs.extend(prows.flatten());
                }
            }
        }

        if status == "discovered" {
            let active_map: HashMap<&str, (Option<i64>, i64)> = scanned_ings
                .iter()
                .filter(|x| !x.3)
                .map(|x| (x.0.as_str(), (x.1, x.2)))
                .collect();
            let explicit_consumed: HashMap<&str, Option<i64>> = scanned_ings
                .iter()
                .filter(|x| x.3)
                .map(|x| (x.0.as_str(), x.1))
                .collect();

            if !prev_reqs.is_empty() {
                for (iid_p, req_p, sub_p) in &prev_reqs {
                    let eff_req = req_p.unwrap_or(1).max(1);
                    if explicit_consumed.contains_key(iid_p.as_str())
                        || (consumed_checkmarks > 0 && !active_map.contains_key(iid_p.as_str()))
                    {
                        merged_reqs.push((iid_p.clone(), Some(eff_req), eff_req));
                    } else if let Some(&(q_act, _)) = active_map.get(iid_p.as_str()) {
                        merged_reqs.push((iid_p.clone(), q_act.or(*req_p), 0));
                    } else {
                        merged_reqs.push((iid_p.clone(), *req_p, *sub_p));
                    }
                }
                for (iid_a, rq_a, sq_a, consumed_a) in scanned_ings {
                    if !prev_reqs.iter().any(|p| &p.0 == iid_a) {
                        if *consumed_a {
                            let er = rq_a.unwrap_or(1).max(1);
                            merged_reqs.push((iid_a.clone(), Some(er), er));
                        } else {
                            merged_reqs.push((iid_a.clone(), *rq_a, *sq_a));
                        }
                    }
                }
            } else {
                for (iid_a, rq_a, sq_a, consumed_a) in scanned_ings {
                    if *consumed_a {
                        let er = rq_a.unwrap_or(1).max(1);
                        merged_reqs.push((iid_a.clone(), Some(er), er));
                    } else {
                        merged_reqs.push((iid_a.clone(), *rq_a, *sq_a));
                    }
                }
            }
        }

        if !display_name.is_empty() {
            let _ = self.conn.execute(
                "INSERT INTO HA_CosmeticSchema(schema_id, character_key, slot_type, name_ko, name_en, status, unlock_level, source_note, updated_at)
                 VALUES(?1, ?2, ?3, ?4, '', ?5, ?6, ?7, datetime('now'))
                 ON CONFLICT(schema_id) DO UPDATE SET
                   status=excluded.status,
                   unlock_level=COALESCE(excluded.unlock_level, HA_CosmeticSchema.unlock_level),
                   source_note=excluded.source_note,
                   updated_at=datetime('now')",
                params![final_sid, char_key, slot_type, display_name, status, unlock_level, source_note],
            );
            if status == "discovered" && !merged_reqs.is_empty() {
                let _ = self.conn.execute("DELETE FROM HA_CosmeticRequirement WHERE schema_id=?1", params![final_sid]);
                for (iid, rq, sq) in &merged_reqs {
                    let _ = self.conn.execute(
                        "INSERT OR REPLACE INTO HA_CosmeticRequirement(schema_id, item_id, required_qty, submitted_qty)
                         VALUES(?1, ?2, ?3, ?4)",
                        params![final_sid, iid, rq, sq],
                    );
                }
            }
            if matches!(status, "crafted" | "owned") || consumed_checkmarks > 0 {
                self.mark_cosmetic_items_stash_stale(&final_sid, "cosmetic_scanned_consumed");
            }
        }

        // Build enriched ingredient status lines for the in-game overlay card
        let owned_map = self.profile_owned_totals_map(self.active_profile().profile_id);
        let reqs_for_view = if !merged_reqs.is_empty() { merged_reqs } else { prev_reqs };
        let mut ing_details = Vec::new();
        for (iid, rq_opt, sub_q) in reqs_for_view {
            let (st_q, bg_q, sp_q) = owned_map.get(&iid).copied().unwrap_or((0, 0, 0));
            let owned_now = st_q + bg_q + sp_q;
            let ko = self
                .get_item_by_id(&iid)
                .map(|it| if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() })
                .unwrap_or_else(|| iid.clone());
            let rem = rq_opt.map(|r| (r - sub_q).max(0));
            let miss = rem.map(|r| (r - owned_now).max(0));
            ing_details.push(json!({
                "item_id": iid,
                "name_ko": ko,
                "required_qty": rq_opt,
                "submitted_qty": sub_q,
                "stash_qty": st_q,
                "bag_qty": bg_q,
                "owned_now": owned_now,
                "shortage": miss,
            }));
        }
        self.bump_revision();
        (final_sid, display_name, ing_details)
    }

    pub fn upsert_scanned_crafting_recipe(
        &self,
        prof_key: &str,
        skill_level: Option<i64>,
        rank_tier: &str,
        recipe_name: &str,
        output_item_id: &str,
        ingredients: &[(String, Option<i64>)],
    ) -> (String, Vec<Value>) {
        self.ensure_and_seed_professions_cosmetics();
        let p_low = prof_key.trim().to_lowercase();
        if !p_low.is_empty() {
            if let Some(lv) = skill_level.filter(|&v| (1..=375).contains(&v)) {
                let prof = self.active_profile();
                let mut pairs = Vec::new();
                if prof.primary_profession.eq_ignore_ascii_case(&p_low) {
                    pairs.push((p_low.clone(), lv));
                    if !prof.secondary_profession.is_empty() {
                        pairs.push((prof.secondary_profession.clone(), prof.secondary_prof_level));
                    }
                } else if prof.secondary_profession.eq_ignore_ascii_case(&p_low) {
                    if !prof.primary_profession.is_empty() {
                        pairs.push((prof.primary_profession.clone(), prof.primary_prof_level));
                    }
                    pairs.push((p_low.clone(), lv));
                } else if prof.primary_profession.is_empty() {
                    pairs.push((p_low.clone(), lv));
                } else if prof.secondary_profession.is_empty() {
                    pairs.push((prof.primary_profession.clone(), prof.primary_prof_level));
                    pairs.push((p_low.clone(), lv));
                } else {
                    pairs.push((p_low.clone(), lv));
                    pairs.push((prof.secondary_profession.clone(), prof.secondary_prof_level));
                }
                self.set_equipped_professions_list(&pairs);
            }
        }

        let mut rkey = String::new();
        if !p_low.is_empty() && !recipe_name.trim().is_empty() && !ingredients.is_empty() {
            rkey = slugify_id(&format!("rec_{p_low}"), recipe_name);
            let lv_val = skill_level.unwrap_or(1).max(1);
            let (_, auto_rk, _, _, _) = skill_level_to_tier_meta(lv_val);
            let rtier = if rank_tier.is_empty() { auto_rk } else { rank_tier };
            let min_lv = if lv_val < 75 { 1 } else { (lv_val / 75) * 75 };
            let _ = self.conn.execute(
                "INSERT OR REPLACE INTO HA_CraftingRecipe(recipe_key, profession, rank_tier, min_skill_level, output_item_id, name_ko, name_en, learned, source, updated_at)
                 VALUES(?1, ?2, ?3, ?4, ?5, ?6, '', 1, 'ocr_scan', datetime('now'))",
                params![rkey, p_low, rtier, min_lv, output_item_id, recipe_name.trim()],
            );
            let _ = self.conn.execute("DELETE FROM HA_CraftingRequirement WHERE recipe_key=?1", params![rkey]);
            for (iid, rq) in ingredients {
                let _ = self.conn.execute(
                    "INSERT OR REPLACE INTO HA_CraftingRequirement(recipe_key, item_id, required_qty)
                     VALUES(?1, ?2, ?3)",
                    params![rkey, iid, rq],
                );
            }
        }

        let owned_map = self.profile_owned_totals_map(self.active_profile().profile_id);
        let mut ing_details = Vec::new();
        for (iid, rq_opt) in ingredients {
            let (st_q, bg_q, sp_q) = owned_map.get(iid).copied().unwrap_or((0, 0, 0));
            let tot = st_q + bg_q + sp_q;
            let ko = self
                .get_item_by_id(iid)
                .map(|it| if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() })
                .unwrap_or_else(|| iid.clone());
            let miss = rq_opt.map(|r| (r - tot).max(0));
            ing_details.push(json!({
                "item_id": iid,
                "name_ko": ko,
                "required_qty": rq_opt,
                "stash_qty": st_q,
                "bag_qty": bg_q,
                "owned_now": tot,
                "shortage": miss,
            }));
        }
        self.bump_revision();
        (rkey, ing_details)
    }

    pub fn build_profession_materials_json(&self) -> Value {
        self.ensure_and_seed_professions_cosmetics();
        let prof = self.active_profile();
        let ui_lang = self.ui_language();
        let owned_map = self.profile_owned_totals_map(prof.profile_id);
        let profs_meta = self.bundle.profession_and_cosmetics.get("professions");
        let rank_tiers_arr = self
            .bundle
            .profession_and_cosmetics
            .get("rank_tiers")
            .and_then(Value::as_array);
        let seed_recs_arr = self
            .bundle
            .profession_and_cosmetics
            .get("seed_recipes")
            .and_then(Value::as_array);
        let localize_rank = |rk_key: &str, rk_ko: &str| -> String {
            if ui_lang == "ko" {
                return rk_ko.to_string();
            }
            if let Some(arr) = rank_tiers_arr {
                if let Some(rt) = arr
                    .iter()
                    .find(|x| x.get("key").and_then(Value::as_str) == Some(rk_key))
                {
                    let v = Self::pick_json_lang_str(rt, "name", &ui_lang);
                    if !v.is_empty() {
                        return v.to_string();
                    }
                }
            }
            rk_key.to_string()
        };

        let mut cards = Vec::new();
        for (raw_name, plvl) in [
            (&prof.primary_profession, prof.primary_prof_level),
            (&prof.secondary_profession, prof.secondary_prof_level),
        ] {
            let pkey = raw_name.trim().to_lowercase();
            if pkey.is_empty() {
                continue;
            }
            let (cur_t, cur_rk, cur_rko, next_lv, next_rko) = skill_level_to_tier_meta(plvl);
            let next_rk = RANK_TIERS
                .iter()
                .find(|x| x.0 == cur_t + 1)
                .map_or("", |x| x.1);
            let pmeta = profs_meta.and_then(|m| m.get(&pkey));
            let name_ko = pmeta
                .and_then(|v| v.get("name_ko").or_else(|| v.get("short_ko")))
                .and_then(Value::as_str)
                .unwrap_or(&pkey);
            let name_disp = pmeta
                .map(|v| {
                    let s = Self::pick_json_lang_str(v, "name", &ui_lang);
                    if s.is_empty() { pkey.as_str() } else { s }
                })
                .unwrap_or(&pkey);
            let summary = pmeta
                .map(|v| Self::pick_json_lang_str(v, "summary", &ui_lang))
                .unwrap_or("");
            let cur_tier_obj = pmeta
                .and_then(|v| v.get("tiers"))
                .and_then(|t| t.get(cur_t.to_string()));
            let next_tier_obj = pmeta
                .and_then(|v| v.get("tiers"))
                .and_then(|t| t.get((cur_t + 1).to_string()));
            let cur_tier_note = if ui_lang == "ko" {
                cur_tier_obj
                    .and_then(|t| t.get("note"))
                    .and_then(Value::as_str)
                    .unwrap_or("")
            } else {
                ""
            };

            let map_mat_ids = |t_obj: Option<&Value>| -> Vec<Value> {
                let mut list = Vec::new();
                if let Some(arr) = t_obj.and_then(|t| t.get("materials")).and_then(Value::as_array) {
                    for v in arr {
                        let Some(iid) = v.as_str() else { continue };
                        let Some(it) = self.get_item_by_id(iid) else { continue };
                        let (st_q, bg_q, sp_q) = owned_map.get(iid).copied().unwrap_or((0, 0, 0));
                        list.push(json!({
                            "item_id": iid,
                            "name": it.name_for_lang(&ui_lang),
                            "name_ko": if it.ko.is_empty() { &it.en } else { &it.ko },
                            "name_en": it.en,
                            "name_zh": it.zh,
                            "name_ja": it.ja,
                            "owned_total": st_q + bg_q + sp_q,
                        }));
                    }
                }
                list
            };

            let mut cur_recipes = Vec::new();
            let mut next_recipes = Vec::new();
            if let Ok(mut stmt) = self.conn.prepare(
                "SELECT recipe_key, rank_tier, min_skill_level, name_ko, COALESCE(name_en, ''), COALESCE(output_item_id, '') FROM HA_CraftingRecipe WHERE profession=?1 ORDER BY min_skill_level ASC, name_ko ASC",
            ) {
                if let Ok(rows) = stmt.query_map(params![pkey], |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, i64>(2)?,
                        r.get::<_, String>(3)?,
                        r.get::<_, String>(4)?,
                        r.get::<_, String>(5)?,
                    ))
                }) {
                    for (rkey, rtier, min_lv, rname, rname_en, out_iid) in rows.flatten() {
                        let rt_num = RANK_TIERS
                            .iter()
                            .find(|x| x.1 == rtier)
                            .map_or(1, |x| x.0);
                        let mut ings = Vec::new();
                        if let Ok(mut qstmt) = self.conn.prepare(
                            "SELECT item_id, required_qty FROM HA_CraftingRequirement WHERE recipe_key=?1",
                        ) {
                            if let Ok(qrows) = qstmt.query_map(params![rkey], |qr| {
                                Ok((qr.get::<_, String>(0)?, qr.get::<_, Option<i64>>(1)?))
                            }) {
                                for (iid, rq) in qrows.flatten() {
                                    let (st_q, bg_q, sp_q) = owned_map.get(&iid).copied().unwrap_or((0, 0, 0));
                                    let (ko, disp) = self
                                        .get_item_by_id(&iid)
                                        .map(|it| {
                                            (
                                                if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() },
                                                it.name_for_lang(&ui_lang).to_string(),
                                            )
                                        })
                                        .unwrap_or_else(|| (iid.clone(), iid.clone()));
                                    ings.push(json!({
                                        "item_id": iid,
                                        "name": disp,
                                        "name_ko": ko,
                                        "required_qty": rq,
                                        "owned_total": st_q + bg_q + sp_q,
                                    }));
                                }
                            }
                        }
                        let rec_disp = if ui_lang == "ko" {
                            rname.clone()
                        } else if !out_iid.is_empty() {
                            self.get_item_by_id(&out_iid)
                                .map(|it| it.name_for_lang(&ui_lang).to_string())
                                .unwrap_or_else(|| if rname_en.is_empty() { rname.clone() } else { rname_en.clone() })
                        } else if let Some(sr) = seed_recs_arr.and_then(|arr| {
                            arr.iter()
                                .find(|x| x.get("recipe_key").and_then(Value::as_str) == Some(rkey.as_str()))
                        }) {
                            let s = Self::pick_json_lang_str(sr, "name", &ui_lang);
                            if s.is_empty() { rname_en.clone() } else { s.to_string() }
                        } else if !rname_en.is_empty() {
                            rname_en.clone()
                        } else {
                            rname.clone()
                        };
                        let rec_obj = json!({
                            "recipe_key": rkey,
                            "name": rec_disp,
                            "name_ko": rname,
                            "name_en": rname_en,
                            "min_skill_level": min_lv,
                            "ingredients": ings,
                        });
                        if rt_num <= cur_t || min_lv <= plvl + 10 {
                            cur_recipes.push(rec_obj);
                        } else if rt_num == cur_t + 1 {
                            next_recipes.push(rec_obj);
                        }
                    }
                }
            }

            let cur_rank_disp = localize_rank(cur_rk, cur_rko);
            let next_rank_disp = if next_rko.is_empty() {
                Value::Null
            } else {
                Value::String(localize_rank(next_rk, next_rko))
            };
            cards.push(json!({
                "profession": pkey,
                "name": name_disp,
                "name_ko": name_ko,
                "level": plvl,
                "rank": cur_rank_disp,
                "rank_ko": cur_rko,
                "next_rank": next_rank_disp,
                "next_rank_ko": if next_rko.is_empty() { Value::Null } else { Value::String(next_rko.into()) },
                "next_min_level": next_lv,
                "levels_to_next_tier": next_lv.map(|nl| (nl - plvl).max(0)),
                "summary": summary,
                "current_tier_note": cur_tier_note,
                "current_materials": map_mat_ids(cur_tier_obj),
                "next_materials": map_mat_ids(next_tier_obj),
                "current_recipes": cur_recipes,
                "next_recipes": next_recipes,
            }));
        }

        json!({
            "profile": prof,
            "professions": cards,
        })
    }
}
