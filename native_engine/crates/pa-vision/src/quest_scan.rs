//! Pure-Rust Event-Driven Journal (`일지`) & Field Right-Side Tracker (`우측 추적기`)
//! Quest Auto-Sync Scanner (`F5` hotkey & `POST /api/quests/auto-sync`).
//!
//! 100% Game-Agnostic: quest titles, English anchors, NPC giver synonyms, paired patch tokens,
//! and MetaForge quest metadata are loaded declaratively from `NativeStore` (`GameDataBundle` + SQLite).

use std::collections::{HashMap, HashSet};
use std::path::PathBuf;

use pa_db::{normalize_lookup_key, split_bilingual_smart_rust, NativeStore};
use regex::Regex;
use rusqlite::{Connection, OpenFlags};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::ocr::recognize_bgr_winrt_lines;
use crate::ops::{resize_bgr_area, upscale_bgr_bilinear};

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct NativeQuestSyncResult {
    pub ok: bool,
    pub message: String,
    pub status_message: String,
    pub screen_type: String, // "journal" | "field_tracker" | "not_detected"
    pub journal_tab: String, // "active" | "completed" | "timed_active" | "timed_completed"
    pub observed_count: usize,
    pub matched_count: usize,
    pub applied_count: usize,
    pub observations: Vec<Value>,
    pub changes: Vec<Value>,
    pub warnings: Vec<String>,
    pub batch_id: String,
}

#[derive(Clone, Debug)]
struct QuestCatalogEntry {
    quest_id: String,
    title_ko: String,
    title_en: String,
    giver_canon: String,
    aliases_jamo: Vec<String>,
    aliases_en_norm: Vec<String>,
}

#[derive(Clone, Debug, Default)]
pub struct QuestScanCatalog {
    entries: Vec<QuestCatalogEntry>,
    npc_canon_map: HashMap<String, String>,
}

const CHOSEONG: &[char] = &[
    'ㄱ', 'ㄲ', 'ㄴ', 'ㄷ', 'ㄸ', 'ㄹ', 'ㅁ', 'ㅂ', 'ㅃ', 'ㅅ', 'ㅆ', 'ㅇ', 'ㅈ', 'ㅉ', 'ㅊ', 'ㅋ', 'ㅌ', 'ㅍ', 'ㅎ',
];
const JUNGSEONG: &[char] = &[
    'ㅏ', 'ㅐ', 'ㅑ', 'ㅒ', 'ㅓ', 'ㅔ', 'ㅕ', 'ㅖ', 'ㅗ', 'ㅘ', 'ㅙ', 'ㅚ', 'ㅛ', 'ㅜ', 'ㅝ', 'ㅞ', 'ㅟ', 'ㅠ', 'ㅡ', 'ㅢ', 'ㅣ',
];
const JONGSEONG: &[&str] = &[
    "", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ", "ㅂ", "ㅄ", "ㅅ",
    "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
];

fn to_jamo(s: &str) -> String {
    let mut out = String::new();
    for ch in s.chars() {
        let code = ch as u32;
        if (0xAC00..=0xD7A3).contains(&code) {
            let idx = (code - 0xAC00) as usize;
            out.push(CHOSEONG[idx / 588]);
            out.push(JUNGSEONG[(idx % 588) / 28]);
            let jong = JONGSEONG[idx % 28];
            if !jong.is_empty() {
                out.push_str(jong);
            }
        } else if (0x4E00..=0x9FFF).contains(&code) {
            continue;
        } else if ch.is_alphanumeric() {
            for lc in ch.to_lowercase() {
                out.push(lc);
            }
        }
    }
    out
}

fn jamo_seq_similarity(ja: &[char], jb: &[char]) -> f32 {
    if ja.is_empty() || jb.is_empty() {
        return 0.0;
    }
    if ja == jb {
        return 1.0;
    }
    let m = ja.len();
    let n = jb.len();
    let mut dp = vec![0usize; n + 1];
    for i in 0..m {
        let mut prev = 0usize;
        for j in 0..n {
            let tmp = dp[j + 1];
            if ja[i] == jb[j] {
                dp[j + 1] = prev + 1;
            } else {
                dp[j + 1] = dp[j + 1].max(dp[j]);
            }
            prev = tmp;
        }
    }
    (2.0 * dp[n] as f32) / ((m + n) as f32)
}

fn strip_quest_prefix(qid: &str) -> String {
    let mut s = qid.trim();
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
}

fn extract_giver_from_qid(qid: &str) -> String {
    let mut s = qid.trim();
    if let (Some(0), Some(end)) = (s.find('['), s.find(']')) {
        s = s[end + 1..].trim();
    }
    if let Some(dot) = s.find('·') {
        return s[..dot].trim().to_string();
    }
    String::new()
}

fn resolve_canonical_giver(raw: &str, npc_map: &HashMap<String, String>) -> String {
    let compact = normalize_lookup_key(raw);
    if compact.is_empty() {
        return String::new();
    }
    if let Some(c) = npc_map.get(&compact) {
        return c.clone();
    }
    let cleaned = compact
        .replace('0', "o")
        .replace('1', "i")
        .replace('|', "i")
        .replace("이", "oi");
    if let Some(c) = npc_map.get(&cleaned) {
        return c.clone();
    }
    let cleaned_u = cleaned.replace("ii", "u").replace("ll", "u");
    if let Some(c) = npc_map.get(&cleaned_u) {
        return c.clone();
    }
    let mut best = (0.0f32, String::new());
    for cand_s in [&cleaned, &cleaned_u] {
        let ca: Vec<char> = cand_s.chars().collect();
        if ca.len() < 2 {
            continue;
        }
        for (al, canon) in npc_map {
            let cb: Vec<char> = al.chars().collect();
            let mut sc = jamo_seq_similarity(&ca, &cb);
            if ca.len() >= 3 {
                let mut bi = 0usize;
                let mut ok = true;
                for &ch in &ca {
                    if let Some(pos) = cb[bi..].iter().position(|&x| x == ch) {
                        bi += pos + 1;
                    } else {
                        ok = false;
                        break;
                    }
                }
                if ok {
                    sc = sc.max(0.55 + 0.35 * (ca.len() as f32 / cb.len().max(1) as f32));
                }
            }
            if sc > best.0 {
                best = (sc, canon.clone());
            }
        }
    }
    if best.0 >= 0.64 {
        best.1
    } else {
        compact
    }
}

impl QuestScanCatalog {
    /// Build a thread-safe in-memory snapshot of the full quest catalog (`< 1ms`) so WinRT OCR
    /// can run on a background worker thread with ZERO mutex contention on `NativeStore`!
    pub fn from_store(store: &NativeStore) -> Self {
        let mut npc_canon_map: HashMap<String, String> = HashMap::new();
        if let Some(groups) = store
            .bundle
            .quest_chains
            .get("npc_synonyms")
            .and_then(Value::as_array)
        {
            for grp in groups {
                if let Some(arr) = grp.as_array() {
                    let Some(canon) = arr.first().and_then(Value::as_str).map(normalize_lookup_key) else {
                        continue;
                    };
                    for al in arr.iter().filter_map(Value::as_str) {
                        let k = normalize_lookup_key(al);
                        if !k.is_empty() {
                            npc_canon_map.insert(k, canon.clone());
                        }
                    }
                }
            }
        }

        let mut by_id: HashMap<String, QuestCatalogEntry> = HashMap::new();
        let dict_quests = store.load_dictionary_aliases("quest");

        let add_alias_tokens = |ent: &mut QuestCatalogEntry, raw: &str| {
            let trimmed = raw.trim();
            if trimmed.is_empty() {
                return;
            }
            let (ko_p, en_p, _) = split_bilingual_smart_rust(trimmed);
            for tok in [trimmed, ko_p.as_str(), en_p.as_deref().unwrap_or("")] {
                let t = tok.trim();
                if t.is_empty() {
                    continue;
                }
                let jm = to_jamo(t);
                if jm.chars().count() >= 2 && !ent.aliases_jamo.contains(&jm) {
                    ent.aliases_jamo.push(jm);
                }
                if t.chars().any(|c| c.is_ascii_alphabetic())
                    && !t.chars().any(|c| ('\u{AC00}'..='\u{D7A3}').contains(&c))
                {
                    let enk = normalize_lookup_key(t);
                    if enk.len() >= 3 && !ent.aliases_en_norm.contains(&enk) {
                        ent.aliases_en_norm.push(enk);
                    }
                }
            }
        };

        let upsert_entry = |by_id: &mut HashMap<String, QuestCatalogEntry>,
                            qid: &str,
                            t_ko: &str,
                            t_en: &str,
                            giver: &str| {
            let q_trim = qid.trim();
            if q_trim.is_empty() {
                return;
            }
            let bare_qid_title = strip_quest_prefix(q_trim);
            let clean_ko = if t_ko.trim().is_empty() {
                bare_qid_title.clone()
            } else {
                strip_quest_prefix(t_ko)
            };
            let eff_giver = if giver.trim().is_empty() {
                extract_giver_from_qid(q_trim)
            } else {
                giver.trim().to_string()
            };
            let g_canon = resolve_canonical_giver(&eff_giver, &npc_canon_map);

            let ent = by_id.entry(q_trim.to_string()).or_insert_with(|| QuestCatalogEntry {
                quest_id: q_trim.to_string(),
                title_ko: clean_ko.clone(),
                title_en: t_en.trim().to_string(),
                giver_canon: g_canon.clone(),
                aliases_jamo: Vec::new(),
                aliases_en_norm: Vec::new(),
            });
            if ent.title_en.is_empty() && !t_en.trim().is_empty() {
                ent.title_en = t_en.trim().to_string();
            }
            if ent.giver_canon.is_empty() && !g_canon.is_empty() {
                ent.giver_canon = g_canon;
            }
            add_alias_tokens(ent, &bare_qid_title);
            add_alias_tokens(ent, &clean_ko);
            add_alias_tokens(ent, t_ko);
            add_alias_tokens(ent, t_en);
        };

        // 1. Story quest chains (`title_ko_patch`, `title_ko_companion`, `title_en`, `giver`)
        if let Some(chains) = store
            .bundle
            .quest_chains
            .get("raw_chains")
            .and_then(Value::as_array)
        {
            for ch in chains {
                let qid = ch.get("quest_id").and_then(Value::as_str).unwrap_or("");
                let tko_p = ch
                    .get("title_ko_patch")
                    .or_else(|| ch.get("title_ko"))
                    .and_then(Value::as_str)
                    .unwrap_or("");
                let tko_c = ch
                    .get("title_ko_companion")
                    .and_then(Value::as_str)
                    .unwrap_or("");
                let ten = ch.get("title_en").and_then(Value::as_str).unwrap_or("");
                let gv = ch.get("giver").and_then(Value::as_str).unwrap_or("");
                upsert_entry(&mut by_id, qid, tko_p, ten, gv);
                if !tko_c.is_empty() {
                    if let Some(ent) = by_id.get_mut(qid) {
                        add_alias_tokens(ent, tko_c);
                    }
                }
            }
        }

        // 2. Declarative patch title aliases (`patch_title_aliases` in `quest_chains.json`)
        if let Some(p_als) = store
            .bundle
            .quest_chains
            .get("patch_title_aliases")
            .and_then(Value::as_object)
        {
            for (qid, arr_val) in p_als {
                upsert_entry(&mut by_id, qid, "", "", "");
                if let (Some(ent), Some(arr)) = (by_id.get_mut(qid), arr_val.as_array()) {
                    for al in arr.iter().filter_map(Value::as_str) {
                        add_alias_tokens(ent, al);
                    }
                }
            }
        }

        // 3. Expedition map pins (`quest_map_pins` — 152 pins covering story, daily, weekly, monthly, exploration)
        if let Some(pins) = store
            .bundle
            .map_guides
            .get("quest_map_pins")
            .or_else(|| store.bundle.map_guides.get("pins"))
            .and_then(Value::as_array)
        {
            for p in pins {
                let qid = p.get("quest_id").and_then(Value::as_str).unwrap_or("");
                let tko = p.get("title_ko").and_then(Value::as_str).unwrap_or("");
                let ten = p.get("title_en").and_then(Value::as_str).unwrap_or("");
                let gv = p.get("giver").and_then(Value::as_str).unwrap_or("");
                upsert_entry(&mut by_id, qid, tko, ten, gv);
                if let (Some(ent), Some(als)) = (
                    by_id.get_mut(qid),
                    p.get("aliases").and_then(Value::as_array),
                ) {
                    for al in als.iter().filter_map(Value::as_str) {
                        add_alias_tokens(ent, al);
                    }
                }
            }
        }

        // 4. Item quest tags (`items.quests`) + existing `HA_UserQuestProgress` rows
        //    Deduplicate English/alias quest_ids (e.g. `[일간] Giver · English Title`) into any
        //    already-registered canonical `quest_chains`/`map_guides` entry so `F5` never saves
        //    duplicate English keys that fail to match map pins!
        let attach_or_upsert = |by_id: &mut HashMap<String, QuestCatalogEntry>, raw_qid: &str| {
            let q_trim = raw_qid.trim();
            if q_trim.is_empty() {
                return;
            }
            if by_id.contains_key(q_trim) {
                return;
            }
            let bare = strip_quest_prefix(q_trim);
            let bare_en = normalize_lookup_key(&bare);
            let bare_jm = to_jamo(&bare);
            let g_canon = resolve_canonical_giver(&extract_giver_from_qid(q_trim), &npc_canon_map);
            let mut matched_canon: Vec<String> = Vec::new();
            for (cid, ent) in by_id.iter() {
                let en_hit = bare_en.len() >= 3
                    && (normalize_lookup_key(&ent.title_en) == bare_en
                        || ent.aliases_en_norm.contains(&bare_en));
                let ko_hit = bare_jm.chars().count() >= 2
                    && (to_jamo(&ent.title_ko) == bare_jm || ent.aliases_jamo.contains(&bare_jm));
                if en_hit || ko_hit {
                    matched_canon.push(cid.clone());
                }
            }
            if !matched_canon.is_empty() {
                // Prefer canonical entry with matching NPC giver when multiple exist
                let chosen = if !g_canon.is_empty() {
                    matched_canon
                        .iter()
                        .find(|cid| {
                            by_id
                                .get(*cid)
                                .is_some_and(|e| !e.giver_canon.is_empty() && e.giver_canon == g_canon)
                        })
                        .cloned()
                        .unwrap_or_else(|| matched_canon[0].clone())
                } else {
                    matched_canon[0].clone()
                };
                if let Some(ent) = by_id.get_mut(&chosen) {
                    add_alias_tokens(ent, &bare);
                }
            } else {
                upsert_entry(by_id, q_trim, "", "", "");
            }
        };

        for it in &store.cached_items {
            if let Ok(tags) = serde_json::from_str::<Vec<String>>(&it.quests_raw) {
                for rt in tags {
                    let qid = rt.split('×').next().unwrap_or(&rt).trim();
                    attach_or_upsert(&mut by_id, qid);
                }
            }
        }
        if let Ok(mut stmt) = store
            .conn
            .prepare("SELECT DISTINCT quest_id FROM HA_UserQuestProgress")
        {
            if let Ok(rows) = stmt.query_map([], |r| r.get::<_, String>(0)) {
                for qid in rows.flatten() {
                    attach_or_upsert(&mut by_id, &qid);
                }
            }
        }

        // 5. `HA_CanonicalDictionary` (`entity_type = 'quest'`) — attach aliases to matching quest_id first!
        for (cid, als) in dict_quests {
            if let Some(ent) = by_id.get_mut(&cid) {
                for al in &als {
                    add_alias_tokens(ent, al);
                }
                continue;
            }
            let mut matched_existing: Vec<String> = Vec::new();
            for al in &als {
                let (_, en_p, _) = split_bilingual_smart_rust(al);
                let enk = en_p
                    .as_deref()
                    .map(normalize_lookup_key)
                    .unwrap_or_else(|| {
                        if al.chars().any(|c| c.is_ascii_alphabetic())
                            && !al.chars().any(|c| ('\u{AC00}'..='\u{D7A3}').contains(&c))
                        {
                            normalize_lookup_key(al)
                        } else {
                            String::new()
                        }
                    });
                let ko_jm = to_jamo(al);
                for (qid, ent) in &by_id {
                    let en_hit = enk.len() >= 3
                        && (normalize_lookup_key(&ent.title_en) == enk
                            || ent.aliases_en_norm.contains(&enk));
                    let ko_hit = ko_jm.chars().count() >= 2
                        && (to_jamo(&ent.title_ko) == ko_jm || ent.aliases_jamo.contains(&ko_jm));
                    if (en_hit || ko_hit) && !matched_existing.contains(qid) {
                        matched_existing.push(qid.clone());
                    }
                }
            }
            if !matched_existing.is_empty() {
                for mq in matched_existing {
                    if let Some(ent) = by_id.get_mut(&mq) {
                        for al in &als {
                            add_alias_tokens(ent, al);
                        }
                    }
                }
            } else if cid.starts_with('[') {
                upsert_entry(&mut by_id, &cid, "", "", "");
                if let Some(ent) = by_id.get_mut(&cid) {
                    for al in &als {
                        add_alias_tokens(ent, al);
                    }
                }
            }
        }

        // 6. Optional MetaForge local cache (`HA_MF_Quest` 99 quests: English -> cadence + giver)
        let mut mf_by_en: HashMap<String, (String, String, String)> = HashMap::new(); // en_norm -> (name_en, cadence_ko, giver_name)
        let mf_db_opt: Option<PathBuf> = store
            .db_path
            .parent()
            .map(|p| p.join("metaforge").join("metaforge_intel.sqlite3"))
            .filter(|p| p.is_file());
        if let Some(mf_path) = mf_db_opt {
            if let Ok(mcon) = Connection::open_with_flags(mf_path, OpenFlags::SQLITE_OPEN_READ_ONLY) {
                if let Ok(mut stmt) = mcon.prepare(
                    "SELECT COALESCE(name_en,''), COALESCE(kind,''), COALESCE(giver_name, giver, '') FROM HA_MF_Quest",
                ) {
                    if let Ok(rows) = stmt.query_map([], |r| {
                        Ok((
                            r.get::<_, String>(0)?,
                            r.get::<_, String>(1)?,
                            r.get::<_, String>(2)?,
                        ))
                    }) {
                        for (nen, kind_s, gv_s) in rows.flatten() {
                            let enk = normalize_lookup_key(&nen);
                            if enk.len() >= 3 {
                                let kl = kind_s.to_lowercase();
                                let cad = if kl.contains("daily") {
                                    "일간"
                                } else if kl.contains("weekly") {
                                    "주간"
                                } else if kl.contains("monthly") {
                                    "월간"
                                } else {
                                    "탐험"
                                };
                                mf_by_en.insert(enk, (nen, cad.to_string(), gv_s));
                            }
                        }
                    }
                }
            }
        }

        // 7. Paired `Game.locres` quest title table (`settings['quest_titles']` — all 99 official quests!)
        let qt_raw = store.get_setting("quest_titles", "{}");
        if let Ok(qt_map) = serde_json::from_str::<serde_json::Map<String, Value>>(&qt_raw) {
            for (_tok, obj) in qt_map {
                let ko = obj.get("ko").and_then(Value::as_str).unwrap_or("").trim();
                let en = obj.get("en").and_then(Value::as_str).unwrap_or("").trim();
                if ko.is_empty() && en.is_empty() {
                    continue;
                }
                let enk = normalize_lookup_key(en);
                let ko_jm = to_jamo(ko);

                // Match against any existing `QuestCatalogEntry` by English title or exact Korean Jamo
                let mut matched_qids: Vec<String> = Vec::new();
                for (qid, ent) in &by_id {
                    let en_hit = !enk.is_empty()
                        && (normalize_lookup_key(&ent.title_en) == enk
                            || ent.aliases_en_norm.contains(&enk));
                    let ko_hit = !ko_jm.is_empty()
                        && (to_jamo(&ent.title_ko) == ko_jm || ent.aliases_jamo.contains(&ko_jm));
                    if en_hit || ko_hit {
                        matched_qids.push(qid.clone());
                    }
                }

                if !matched_qids.is_empty() {
                    for mq in matched_qids {
                        if let Some(ent) = by_id.get_mut(&mq) {
                            if !ko.is_empty() {
                                add_alias_tokens(ent, ko);
                            }
                            if !en.is_empty() {
                                if ent.title_en.is_empty() {
                                    ent.title_en = en.to_string();
                                }
                                add_alias_tokens(ent, en);
                            }
                            if let Some(als) = obj.get("aliases").and_then(Value::as_array) {
                                for al in als.iter().filter_map(Value::as_str) {
                                    add_alias_tokens(ent, al);
                                }
                            }
                        }
                    }
                } else if !ko.is_empty() {
                    // Non-item combat/visit daily/weekly quest not yet in catalog -> register cleanly!
                    let (cad, gv) = if let Some((_, c_ko, g_nm)) = mf_by_en.get(&enk) {
                        (c_ko.as_str(), g_nm.as_str())
                    } else {
                        ("탐험", "")
                    };
                    let synth_qid = if gv.trim().is_empty() {
                        format!("[{cad}] {ko}")
                    } else {
                        format!("[{cad}] {} · {ko}", gv.trim())
                    };
                    upsert_entry(&mut by_id, &synth_qid, ko, en, gv);
                    if let (Some(ent), Some(als)) = (
                        by_id.get_mut(&synth_qid),
                        obj.get("aliases").and_then(Value::as_array),
                    ) {
                        for al in als.iter().filter_map(Value::as_str) {
                            add_alias_tokens(ent, al);
                        }
                    }
                }
            }
        }

        Self {
            entries: by_id.into_values().collect(),
            npc_canon_map,
        }
    }
}

fn crop_bgr(bgr: &[u8], fw: usize, fh: usize, x: usize, y: usize, cw: usize, ch: usize) -> Option<Vec<u8>> {
    if cw < 4 || ch < 4 || x + cw > fw || y + ch > fh || bgr.len() < fw * fh * 3 {
        return None;
    }
    let mut out = vec![0u8; cw * ch * 3];
    for r in 0..ch {
        let so = ((y + r) * fw + x) * 3;
        let doff = r * cw * 3;
        out[doff..doff + cw * 3].copy_from_slice(&bgr[so..so + cw * 3]);
    }
    Some(out)
}

/// Extract crisp bright neutral-white HUD text strokes over noisy 3D forest/rock/sky backgrounds
/// (suppressing rocks, leaves, and bark into clean white paper) and run WinRT line OCR.
fn ocr_white_hud_text_lines(crop: &[u8], cw: usize, ch: usize, scale: usize) -> Vec<String> {
    if cw < 8 || ch < 8 || crop.len() < cw * ch * 3 {
        return Vec::new();
    }
    // Cap effective upscale on QHD/4K crops so WinRT OCR stays fast (<2200px) and sharp
    let max_dim = cw.max(ch);
    let mut eff_scale = scale.max(1);
    while eff_scale > 1 && max_dim * eff_scale > 2200 {
        eff_scale -= 1;
    }
    let uw = cw * eff_scale;
    let uh = ch * eff_scale;
    let up = if eff_scale > 1 {
        upscale_bgr_bilinear(crop, cw, ch, uw, uh)
    } else {
        crop.to_vec()
    };

    // Compute per-pixel luma & chroma saturation, plus an integral table for `17x17` local background mean
    let n = uw * uh;
    let mut luma = vec![0u8; n];
    let mut sat = vec![0u8; n];
    for (i, px) in up.chunks_exact(3).take(n).enumerate() {
        let b = px[0];
        let g = px[1];
        let r = px[2];
        luma[i] = ((b as u32 * 29 + g as u32 * 150 + r as u32 * 77 + 128) >> 8) as u8;
        sat[i] = r.max(g).max(b) - r.min(g).min(b);
    }

    let sw = uw + 1;
    let mut integ = vec![0u64; sw * (uh + 1)];
    for y in 0..uh {
        let mut rsum = 0u64;
        for x in 0..uw {
            rsum += luma[y * uw + x] as u64;
            integ[(y + 1) * sw + (x + 1)] = integ[y * sw + (x + 1)] + rsum;
        }
    }

    let rad = (4 * eff_scale).max(6);
    let mut clean = vec![255u8; n * 3];
    for y in 0..uh {
        let y0 = y.saturating_sub(rad);
        let y1 = (y + rad + 1).min(uh);
        for x in 0..uw {
            let i = y * uw + x;
            let l = luma[i] as i32;
            let s = sat[i] as i32;
            if l < 128 || s > 68 {
                continue;
            }
            let x0 = x.saturating_sub(rad);
            let x1 = (x + rad + 1).min(uw);
            let area = ((y1 - y0) * (x1 - x0)).max(1) as u64;
            let sum = integ[y1 * sw + x1] + integ[y0 * sw + x0]
                - integ[y1 * sw + x0]
                - integ[y0 * sw + x1];
            let bg = (sum / area) as i32;
            let lift = l - bg;
            if lift >= 14 || l >= 205 {
                // Smooth anti-aliased dark ink proportional to stroke brightness lift
                let ink_strength = ((lift * 5).max(l - 115)).clamp(40, 245);
                let inv = (255 - ink_strength) as u8;
                clean[i * 3] = inv;
                clean[i * 3 + 1] = inv;
                clean[i * 3 + 2] = inv;
            }
        }
    }

    let pad_x = 14usize;
    let pad_y = 10usize;
    let bw = uw + pad_x * 2;
    let bh = uh + pad_y * 2;
    let mut bordered = vec![255u8; bw * bh * 3];
    for r in 0..uh {
        let so = r * uw * 3;
        let doff = ((r + pad_y) * bw + pad_x) * 3;
        bordered[doff..doff + uw * 3].copy_from_slice(&clean[so..so + uw * 3]);
    }
    recognize_bgr_winrt_lines(&bordered, bw, bh, "ko").unwrap_or_default()
}

/// Upscale BGR crop, optionally apply `p10..p99.5` contrast-stretched inversion (turns dim grey/white text
/// on dark cards or 3D backgrounds into crisp dark ink on white paper!), add `10x14` constant border, and run WinRT line OCR.
fn ocr_crop_lines(crop: &[u8], cw: usize, ch: usize, scale: usize, invert_light_text: bool) -> Vec<String> {
    if cw < 4 || ch < 4 || crop.len() < cw * ch * 3 {
        return Vec::new();
    }
    let max_dim = cw.max(ch);
    let mut eff_scale = scale.max(1);
    while eff_scale > 1 && max_dim * eff_scale > 2200 {
        eff_scale -= 1;
    }
    let uw = cw * eff_scale;
    let uh = ch * eff_scale;
    let mut up = if eff_scale > 1 {
        resize_bgr_area(crop, cw, ch, uw, uh)
    } else {
        crop.to_vec()
    };

    if invert_light_text {
        let n = uw * uh;
        let mut gray = Vec::with_capacity(n);
        let mut hist = [0usize; 256];
        for px in up.chunks_exact(3).take(n) {
            let g = ((px[0] as u32 * 29 + px[1] as u32 * 150 + px[2] as u32 * 77 + 128) >> 8) as u8;
            gray.push(g);
            hist[g as usize] += 1;
        }
        let target_p10 = n / 10;
        let target_p995 = (n * 995) / 1000;
        let mut acc = 0usize;
        let mut p10 = 0u8;
        let mut p995 = 255u8;
        let mut got10 = false;
        for (val, &cnt) in hist.iter().enumerate() {
            acc += cnt;
            if !got10 && acc >= target_p10 {
                p10 = val as u8;
                got10 = true;
            }
            if acc >= target_p995 {
                p995 = val as u8;
                break;
            }
        }
        let lo = p10 as f32;
        let hi = (p995 as f32).max(lo + 40.0);
        let scale_f = 235.0 / (hi - lo);
        for (i, &g) in gray.iter().enumerate() {
            let inv = (255.0 - ((g as f32 - lo) * scale_f)).round().clamp(0.0, 255.0) as u8;
            let o = i * 3;
            up[o] = inv;
            up[o + 1] = inv;
            up[o + 2] = inv;
        }
    }

    let pad_y = 10usize;
    let pad_x = 14usize;
    let ow = uw + pad_x * 2;
    let oh = uh + pad_y * 2;
    // Sample median-like border fill from top row
    let mid_x = (uw / 2) * 3;
    let bg = [
        up.get(mid_x).copied().unwrap_or(245),
        up.get(mid_x + 1).copied().unwrap_or(245),
        up.get(mid_x + 2).copied().unwrap_or(245),
    ];
    let mut padded = vec![0u8; ow * oh * 3];
    for px in padded.chunks_exact_mut(3) {
        px[0] = bg[0];
        px[1] = bg[1];
        px[2] = bg[2];
    }
    for r in 0..uh {
        let so = r * uw * 3;
        let doff = ((r + pad_y) * ow + pad_x) * 3;
        padded[doff..doff + uw * 3].copy_from_slice(&up[so..so + uw * 3]);
    }

    recognize_bgr_winrt_lines(&padded, ow, oh, "ko").unwrap_or_default()
}

fn rejoin_wrapped_bilingual(lines: &[String]) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut idx = 0usize;
    while idx < lines.len() {
        let cur = lines[idx].trim();
        if cur.is_empty() {
            idx += 1;
            continue;
        }
        let open_p = cur.chars().filter(|&c| c == '(' || c == '[').count();
        let close_p = cur.chars().filter(|&c| c == ')' || c == ']').count();
        if open_p > close_p && idx + 1 < lines.len() {
            let nxt = lines[idx + 1].trim();
            let close_pos = nxt.find(')').or_else(|| nxt.find(']'));
            let open_pos = nxt.find('(').or_else(|| nxt.find('['));
            let closes_before_new_open = match (close_pos, open_pos) {
                (Some(cp), Some(op)) => cp < op,
                (Some(_), None) => true,
                _ => false,
            };
            let has_hangul = nxt.chars().any(|c| ('\u{AC00}'..='\u{D7A3}').contains(&c));
            if closes_before_new_open && !has_hangul {
                out.push(format!("{cur} {nxt}"));
                idx += 2;
                continue;
            }
        }
        out.push(cur.to_string());
        idx += 1;
    }
    out
}

/// Strip leading HUD countdown timers & cadence prefixes (e.g. `⌛ 4시간 44분 11초 - daily 퀘스트 · 구덩이의 투사(pit fighter)`).
fn strip_tracker_timed_prefix(raw: &str) -> String {
    let mut s = raw
        .trim()
        .trim_matches(|c: char| {
            c.is_whitespace() || matches!(c, '•' | '·' | '|' | '!' | '◈' | '◆' | '◇' | '⌛' | '❖' | '-' | ':')
        })
        .to_string();

    if let Ok(re) = Regex::new(
        r"(?i)^(?:.*?)(?:daily|weekly|monthly|일일|일간|주간|월간)\s*(?:퀘스트|의뢰|quest)?\s*[·•\-\|:\s]+(.+)$",
    ) {
        if let Some(cap) = re.captures(&s) {
            let rest = cap[1].trim();
            if rest.chars().count() >= 2 {
                s = rest.to_string();
            }
        }
    }

    if let Ok(re_tm) = Regex::new(
        r"(?i)^(?:\d{1,2}\s*(?:시간|분|초|h|m|s)\s*)+[\-·•\|:\s]+(.+)$",
    ) {
        if let Some(cap) = re_tm.captures(&s) {
            let rest = cap[1].trim();
            if rest.chars().count() >= 2 {
                s = rest.to_string();
            }
        }
    }

    if let Some(pos) = s.rfind('·') {
        let right = s[pos + '·'.len_utf8()..].trim();
        if right.chars().count() >= 2 {
            return right.to_string();
        }
    }
    s
}

fn match_observed_title(
    raw_title: &str,
    raw_giver: &str,
    catalog: &QuestScanCatalog,
) -> Option<(String, String, f32)> {
    let stripped = strip_tracker_timed_prefix(raw_title);
    if stripped.chars().count() < 2 {
        return None;
    }

    // Reject obvious objective verbs / reward / UI lines so objective sentences never fuzzy-match titles!
    for bad in [
        "찾으세요", "구하세요", "가져오기", "회수하기", "수집하기", "처치하기", "들어가기", "찾기",
        "보상", "경험치", "평판", "추적기에 고정", "고정 해제", "진행 중인 퀘스트", "완료한 퀘스트",
        "상세 정보", "남은 시간",
    ] {
        if stripped.contains(bad) {
            return None;
        }
    }

    let giver_canon = resolve_canonical_giver(raw_giver, &catalog.npc_canon_map);
    let (ko_part, en_part, is_closed) = split_bilingual_smart_rust(&stripped);
    let quest_id_rank = |qid: &str| -> u8 {
        if qid.starts_with("[메인]") {
            4
        } else if qid.starts_with("[일간]") || qid.starts_with("[주간]") || qid.starts_with("[월간]") {
            3
        } else if qid.starts_with('[') {
            2
        } else {
            1
        }
    };

    // 1. Canonical `(English)` anchor match (handles both closed `(the shako)` and right-clipped `(for the children`)
    if let Some(ref en_s) = en_part {
        let en_k = normalize_lookup_key(en_s);
        if (is_closed && en_k.len() >= 3) || (!is_closed && en_k.len() >= 6) {
            let mut hits: Vec<&QuestCatalogEntry> = catalog
                .entries
                .iter()
                .filter(|c| {
                    let c_en = normalize_lookup_key(&c.title_en);
                    if is_closed {
                        c_en == en_k || c.aliases_en_norm.contains(&en_k)
                    } else {
                        (!c_en.is_empty() && c_en.starts_with(&en_k))
                            || c.aliases_en_norm.iter().any(|a| a.starts_with(&en_k))
                    }
                })
                .collect();
            if hits.len() > 1 && !giver_canon.is_empty() {
                let g_filtered: Vec<&QuestCatalogEntry> = hits
                    .iter()
                    .copied()
                    .filter(|c| c.giver_canon == giver_canon)
                    .collect();
                if !g_filtered.is_empty() {
                    hits = g_filtered;
                }
            }
            if !hits.is_empty() {
                hits.sort_by(|a, b| quest_id_rank(&b.quest_id).cmp(&quest_id_rank(&a.quest_id)));
                // Accept if unique OR all hits refer to the same underlying quest title
                let first_ko = normalize_lookup_key(&hits[0].title_ko);
                if hits.len() == 1
                    || hits
                        .iter()
                        .all(|h| normalize_lookup_key(&h.title_ko) == first_ko)
                {
                    return Some((hits[0].quest_id.clone(), hits[0].title_ko.clone(), 1.0));
                }
            }
        }
    }

    // 2. Hangul Jamo similarity + optional partial English similarity + canonical NPC giver boost
    let obs_jamo_str = to_jamo(if ko_part.is_empty() { &stripped } else { &ko_part });
    let obs_ja: Vec<char> = obs_jamo_str.chars().collect();
    if obs_ja.len() < 2 {
        return None;
    }
    let en_obs_ja: Vec<char> = en_part
        .as_deref()
        .map(|e| normalize_lookup_key(e).chars().collect())
        .unwrap_or_default();

    let mut scored: Vec<(f32, &QuestCatalogEntry)> = Vec::with_capacity(catalog.entries.len());
    for entry in &catalog.entries {
        let ent_jamo = to_jamo(&entry.title_ko);
        let mut t_score = jamo_seq_similarity(&obs_ja, &ent_jamo.chars().collect::<Vec<_>>());
        for al_jm in &entry.aliases_jamo {
            let jb: Vec<char> = al_jm.chars().collect();
            t_score = t_score.max(jamo_seq_similarity(&obs_ja, &jb));
        }
        // Scrolling marquee left-clipping tolerance (e.g. `: 전리품`, `두장이의 부탁`) when giver matches!
        if !giver_canon.is_empty()
            && !entry.giver_canon.is_empty()
            && entry.giver_canon == giver_canon
            && obs_jamo_str.chars().count() >= 5
            && (ent_jamo.ends_with(&obs_jamo_str)
                || entry.aliases_jamo.iter().any(|a| a.ends_with(&obs_jamo_str)))
        {
            t_score = t_score.max(0.84);
        }
        if en_obs_ja.len() >= 4 && !entry.title_en.is_empty() {
            let ceb: Vec<char> = normalize_lookup_key(&entry.title_en).chars().collect();
            let esc = jamo_seq_similarity(&en_obs_ja, &ceb);
            if esc >= 0.72 {
                t_score = t_score.max(esc * 0.96).max((t_score + 0.08).min(1.0));
            }
        }
        if !giver_canon.is_empty() && !entry.giver_canon.is_empty() && entry.giver_canon == giver_canon {
            t_score = (t_score + 0.09).min(1.0);
        }
        scored.push((t_score, entry));
    }
    scored.sort_by(|a, b| {
        b.0.partial_cmp(&a.0)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| quest_id_rank(&b.1.quest_id).cmp(&quest_id_rank(&a.1.quest_id)))
    });

    let &(best_sc, best_ent) = scored.first()?;
    let best_ko_norm = normalize_lookup_key(&best_ent.title_ko);
    let second = scored
        .iter()
        .skip(1)
        .find(|(_, e)| normalize_lookup_key(&e.title_ko) != best_ko_norm)
        .map(|(s, _)| *s)
        .unwrap_or(0.0);

    if best_sc >= 0.75 && (best_sc - second >= 0.045 || best_sc >= 0.90) {
        Some((best_ent.quest_id.clone(), best_ent.title_ko.clone(), best_sc))
    } else {
        None
    }
}

/// Detect the central bright Journal parchment sheet (`x: 28%..72%w`, `y: 10%..92%h`)
/// while excluding wide expedition maps (whose parchment extends right past `74%w`).
fn find_journal_parchment_box(bgr: &[u8], w: usize, h: usize) -> Option<(usize, usize, usize, usize)> {
    let x0 = (w * 28) / 100;
    let x1 = (w * 72) / 100;
    let y0 = (h * 10) / 100;
    let y1 = (h * 92) / 100;
    let rw = x1.saturating_sub(x0);
    let rh = y1.saturating_sub(y0);
    if rw < 60 || rh < 80 {
        return None;
    }

    // Reject expedition maps: on Journal (`일지`), the right detail column (`x: 73%..96%w`) is dark (`mean < 75`)!
    let mut r_dark_sum = 0u64;
    let mut r_dark_cnt = 0u64;
    for yy in (h * 18 / 100..h * 82 / 100).step_by(8) {
        for xx in (w * 74 / 100..w * 96 / 100).step_by(8) {
            let o = (yy * w + xx) * 3;
            r_dark_sum += (bgr[o] as u64 + bgr[o + 1] as u64 + bgr[o + 2] as u64) / 3;
            r_dark_cnt += 1;
        }
    }
    if r_dark_cnt > 0 && (r_dark_sum / r_dark_cnt) > 92 {
        return None;
    }

    let mut col_hits = vec![0usize; rw];
    let mut row_hits = vec![0usize; rh];
    for ry in 0..rh {
        let yy = y0 + ry;
        for rx in 0..rw {
            let xx = x0 + rx;
            let o = (yy * w + xx) * 3;
            let b = bgr[o] as i16;
            let g = bgr[o + 1] as i16;
            let r = bgr[o + 2] as i16;
            if r > 135 && g > 125 && b > 105 && r >= b - 10 {
                col_hits[rx] += 1;
                row_hits[ry] += 1;
            }
        }
    }
    let xs: Vec<usize> = col_hits
        .iter()
        .enumerate()
        .filter_map(|(i, &c)| ((c as f32) / (rh as f32) > 0.35).then_some(i))
        .collect();
    let ys: Vec<usize> = row_hits
        .iter()
        .enumerate()
        .filter_map(|(i, &c)| ((c as f32) / (rw as f32) > 0.35).then_some(i))
        .collect();
    if xs.len() < (w * 18) / 100 || ys.len() < (h * 30) / 100 {
        return None;
    }
    let px = x0 + xs[0];
    let py = y0 + ys[0];
    let pw = xs[xs.len() - 1] - xs[0] + 1;
    let ph = ys[ys.len() - 1] - ys[0] + 1;
    Some((px, py, pw, ph))
}

fn segment_journal_left_cards(bgr: &[u8], w: usize, h: usize, parch_x: usize) -> Vec<(usize, usize, usize, usize)> {
    let x0 = (w * 35) / 1000;
    let x1 = parch_x.saturating_sub((w * 2) / 100).min((w * 285) / 1000);
    let y0 = (h * 145) / 1000;
    let y1 = (h * 88) / 100;
    if x1 <= x0 + 40 || y1 <= y0 + 40 {
        return Vec::new();
    }
    let rw = x1 - x0;
    let rh = y1 - y0;
    let mut bright_rows = Vec::new();
    for ry in 0..rh {
        let yy = y0 + ry;
        let mut rmax = 0u8;
        for xx in x0..x1 {
            let o = (yy * w + xx) * 3;
            let g = ((bgr[o] as u32 * 29 + bgr[o + 1] as u32 * 150 + bgr[o + 2] as u32 * 77 + 128) >> 8) as u8;
            rmax = rmax.max(g);
        }
        if rmax >= 105 {
            bright_rows.push(ry);
        }
    }
    if bright_rows.is_empty() {
        return Vec::new();
    }
    let card_gap = ((h * 30) / 1000).max(26);
    let mut clusters = Vec::new();
    let mut start = bright_rows[0];
    let mut prev = start;
    for &ri in &bright_rows[1..] {
        if ri > prev + card_gap {
            clusters.push((start, prev));
            start = ri;
        }
        prev = ri;
    }
    clusters.push((start, prev));

    let pad_y = ((h * 12) / 1000).max(10);
    let mut cards = Vec::new();
    for (c0, c1) in clusters {
        if c1 < c0 + 12 {
            continue;
        }
        let cy0 = c0.saturating_sub(pad_y);
        let cy1 = (c1 + pad_y).min(rh);
        cards.push((x0, y0 + cy0, rw, cy1 - cy0));
    }
    cards
}

fn parse_left_card_lines(raw_lines: &[String], npc_map: &HashMap<String, String>) -> (String, String) {
    let lines = rejoin_wrapped_bilingual(raw_lines);
    let mut gr = String::new();
    let mut tr = String::new();
    if lines.len() >= 2 {
        gr = lines[0].trim().to_string();
        tr = lines[1..].join(" ").trim().to_string();
    } else if lines.len() == 1 {
        tr = lines[0].trim().to_string();
    }
    if !tr.is_empty() && !npc_map.contains_key(&normalize_lookup_key(&gr)) {
        if let Ok(re) = Regex::new(r"^([A-Za-z0-9\s\.\-']{3,}?)\s+([가-힣].*)$") {
            if let Some(cap) = re.captures(&tr) {
                let g_cand = cap[1].trim();
                let resolved = resolve_canonical_giver(g_cand, npc_map);
                if npc_map.values().any(|v| v == &resolved) {
                    gr = g_cand.to_string();
                    tr = cap[2].trim().to_string();
                }
            }
        }
    }
    tr = tr
        .trim_end_matches(|c: char| c.is_whitespace() || matches!(c, '0' | 'O' | 'o' | '◎' | '●' | '○'))
        .trim()
        .to_string();
    (gr, tr)
}

/// Detect the unmistakable bright-green completion checkmark circle (`✓`) on the right edge
/// of a Journal quest card (present on BOTH Tab 2 `완료한 퀘스트` and Tab 4 `완료한 시간제한 퀘스트`).
fn card_has_green_checkmark(
    bgr: &[u8],
    fw: usize,
    fh: usize,
    cx: usize,
    cy: usize,
    cw: usize,
    ch: usize,
) -> bool {
    if cw < 40 || ch < 16 || cx + cw > fw || cy + ch > fh || bgr.len() < fw * fh * 3 {
        return false;
    }
    let rx0 = cx + (cw * 72) / 100;
    let rx1 = (cx + cw).min(fw);
    let mut green_px = 0usize;
    for y in cy..(cy + ch).min(fh) {
        for x in rx0..rx1 {
            let o = (y * fw + x) * 3;
            let b = bgr[o] as i32;
            let g = bgr[o + 1] as i32;
            let r = bgr[o + 2] as i32;
            if g >= 135 && (g - r) >= 22 && (g - b) >= 16 {
                green_px += 1;
            }
        }
    }
    let min_px = ((ch * ch) / 280).clamp(14, 90);
    green_px >= min_px
}

/// Classify the 4-icon top-left Journal tab strip `[!] [✓] [⏳] [⏳✓]` by text + 4-quarter brightness.
fn classify_journal_4_tab_header(hstrip: &[u8], sw: usize, sh: usize, hjoined: &str) -> String {
    let low = hjoined.to_lowercase();
    let has_done = low.contains("완료") || low.contains("completed") || low.contains("finished");
    let has_timed = low.contains("시간제한")
        || low.contains("시간 제한")
        || low.contains("일일")
        || low.contains("주간")
        || low.contains("timed")
        || low.contains("daily")
        || low.contains("weekly");
    if has_done && has_timed {
        return "timed_completed".into();
    }
    if has_done {
        return "completed".into();
    }
    if has_timed {
        return "timed_active".into();
    }
    // 4-quarter icon box brightness fallback on right 42% of header (`Q0:[!] Q1:[✓] Q2:[⏳] Q3:[⏳✓]`)
    let rx_s = (sw * 56) / 100;
    let rw_t = sw.saturating_sub(rx_s);
    if rw_t >= 48 && hstrip.len() >= sw * sh * 3 {
        let q_w = rw_t / 4;
        if q_w >= 10 {
            let mut q_p95 = [0i32; 4];
            let mut q_green = [0usize; 4];
            for qi in 0..4 {
                let x0 = rx_s + qi * q_w;
                let x1 = if qi == 3 { sw } else { (x0 + q_w).min(sw) };
                let mut lumas = Vec::with_capacity(sh * (x1 - x0));
                for r in 0..sh {
                    for c in x0..x1 {
                        let o = (r * sw + c) * 3;
                        let b = hstrip[o] as i32;
                        let g = hstrip[o + 1] as i32;
                        let rv = hstrip[o + 2] as i32;
                        lumas.push(((b * 29 + g * 150 + rv * 77) >> 8) as u8);
                        if g >= 145 && (g - rv) >= 16 {
                            q_green[qi] += 1;
                        }
                    }
                }
                lumas.sort_unstable();
                q_p95[qi] = lumas.get((lumas.len() * 95) / 100).copied().unwrap_or(0) as i32;
            }
            let (best_q, &best_v) = q_p95
                .iter()
                .enumerate()
                .max_by_key(|(_, &v)| v)
                .unwrap_or((0, &0));
            let mut sorted_v = q_p95;
            sorted_v.sort_unstable();
            let second_v = sorted_v[2];
            if best_v >= 145 && (best_v - second_v >= 28 || q_green[best_q] >= 12) {
                return match best_q {
                    1 => "completed".into(),
                    2 => "timed_active".into(),
                    3 => "timed_completed".into(),
                    _ => "active".into(),
                };
            }
        }
    }
    "active".into()
}

/// Lock-free pure vision & WinRT OCR pass! Runs completely outside `store.lock()`!
pub fn scan_quests_frame_with_catalog(
    bgr: &[u8],
    w: usize,
    h: usize,
    catalog: &QuestScanCatalog,
) -> (NativeQuestSyncResult, Vec<(String, String, String)>) {
    if w < 320 || h < 200 || bgr.len() < w * h * 3 {
        let msg = "유효한 게임 화면 프레임이 아닙니다.".to_string();
        return (
            NativeQuestSyncResult {
                ok: false,
                message: msg.clone(),
                status_message: msg,
                screen_type: "not_detected".into(),
                journal_tab: "active".into(),
                observed_count: 0,
                matched_count: 0,
                applied_count: 0,
                observations: Vec::new(),
                changes: Vec::new(),
                warnings: Vec::new(),
                batch_id: String::new(),
            },
            Vec::new(),
        );
    }

    let mut raw_obs: Vec<(String, String, String)> = Vec::new(); // (title, giver, tab)
    let mut screen_type = "not_detected".to_string();
    let mut journal_tab = "active".to_string();

    if let Some((px, py, pw, ph)) = find_journal_parchment_box(bgr, w, h) {
        screen_type = "journal".into();

        // 1A. Detect 4-tab Journal header: `[!]` active / `[✓]` completed / `[⏳]` timed_active / `[⏳✓]` timed_completed
        let hx0 = (w * 2) / 100;
        let hx1 = px.saturating_sub((w * 12) / 1000).max(hx0 + 60);
        let hy0 = py.saturating_sub((h * 60) / 1000);
        let hy1 = (py + (h * 25) / 1000).min(h);
        if hy1 > hy0 + 12 && hx1 > hx0 + 48 {
            if let Some(hstrip) = crop_bgr(bgr, w, h, hx0, hy0, hx1 - hx0, hy1 - hy0) {
                let sw = hx1 - hx0;
                let sh = hy1 - hy0;
                let mut hjoined = ocr_crop_lines(&hstrip, sw, sh, 2, true)
                    .join(" ")
                    .to_lowercase();
                if hjoined.is_empty() {
                    hjoined = ocr_crop_lines(&hstrip, sw, sh, 2, false)
                        .join(" ")
                        .to_lowercase();
                }
                journal_tab = classify_journal_4_tab_header(&hstrip, sw, sh, &hjoined);
            }
        }

        // 1B. Read right-panel selected giver (`의뢰인`)
        let mut right_giver = String::new();
        let gx0 = (px + pw + w / 100).min(w.saturating_sub(2));
        let gx1 = (w * 98) / 100;
        let gy0 = (h * 10) / 100;
        let gy1 = (h * 44) / 100;
        if gx1 > gx0 + 40 && gy1 > gy0 + 40 {
            if let Some(gcrop) = crop_bgr(bgr, w, h, gx0, gy0, gx1 - gx0, gy1 - gy0) {
                let mut glines = ocr_crop_lines(&gcrop, gx1 - gx0, gy1 - gy0, 2, true);
                if glines.is_empty() {
                    glines = ocr_crop_lines(&gcrop, gx1 - gx0, gy1 - gy0, 2, false);
                }
                let timer_re = Regex::new(r"(?i)\b\d{1,2}\s*[hms]\b").ok();
                for ln in &glines {
                    if ln.contains("보상") || ln.contains("경험치") || ln.contains("평판") {
                        break;
                    }
                    let cand = if let Some(idx) = ln.find("의뢰인") {
                        ln[idx + "의뢰인".len()..].trim_matches(|c: char| c.is_whitespace() || matches!(c, ':' | '·' | '•'))
                    } else {
                        ln.trim_matches(|c: char| c.is_whitespace() || matches!(c, ':' | '·' | '•'))
                    };
                    if cand.is_empty() || timer_re.as_ref().is_some_and(|re| re.is_match(cand)) {
                        continue;
                    }
                    let g_res = resolve_canonical_giver(cand, &catalog.npc_canon_map);
                    if catalog.npc_canon_map.values().any(|v| v == &g_res) {
                        right_giver = cand.to_string();
                        break;
                    }
                }
            }
        }

        // 1C. Read center parchment first dark-ink title band in top `28%` of parchment
        if let Some(page) = crop_bgr(bgr, w, h, px, py, pw, ph) {
            let mut bands = Vec::new();
            let mut in_b = false;
            let mut b0 = 0usize;
            let min_ink = (pw / 100).max(6);
            for r in 0..(ph * 30 / 100).min(ph) {
                let mut ink_cnt = 0usize;
                for c in (pw * 8 / 100)..(pw * 92 / 100) {
                    let o = (r * pw + c) * 3;
                    let g = ((page[o] as u32 * 29 + page[o + 1] as u32 * 150 + page[o + 2] as u32 * 77 + 128) >> 8) as u8;
                    if g < 115 {
                        ink_cnt += 1;
                    }
                }
                if ink_cnt >= min_ink {
                    if !in_b {
                        b0 = r;
                        in_b = true;
                    }
                } else if in_b {
                    if r >= b0 + 8 {
                        bands.push((b0, r));
                    }
                    in_b = false;
                }
            }
            if let Some(&(r0, r1)) = bands.iter().find(|&&(a, b)| b - a >= (ph * 2 / 100).max(14)) {
                let pad = ((r1 - r0) * 2 / 5).max(6);
                let cy0 = r0.saturating_sub(pad);
                let cy1 = (r1 + pad).min(ph);
                let cx0 = (pw * 6) / 100;
                let cx1 = (pw * 94) / 100;
                if let Some(tc) = crop_bgr(&page, pw, ph, cx0, cy0, cx1 - cx0, cy1 - cy0) {
                    let tjoined = rejoin_wrapped_bilingual(&ocr_crop_lines(&tc, cx1 - cx0, cy1 - cy0, 3, false)).join(" ");
                    if tjoined.trim().chars().count() >= 2 {
                        raw_obs.push((tjoined.trim().to_string(), right_giver.clone(), journal_tab.clone()));
                    }
                }
            }
        }

        // 1D. Segment left stacked quest cards (`77%` left text zone + green checkmark circle detection on right `28%`!)
        let cards = segment_journal_left_cards(bgr, w, h, px);
        let mut green_card_hits = 0usize;
        for &(cx, cy, cw, ch) in &cards {
            let card_done = card_has_green_checkmark(bgr, w, h, cx, cy, cw, ch);
            if card_done {
                green_card_hits += 1;
            }
            let text_w = if cw < 120 { cw } else { ((cw * 77) / 100).max(80) };
            if let Some(ccrop) = crop_bgr(bgr, w, h, cx, cy, text_w, ch) {
                let inv_lines = ocr_crop_lines(&ccrop, text_w, ch, 3, true);
                let (mut g_raw, mut t_raw) = parse_left_card_lines(&inv_lines, &catalog.npc_canon_map);
                if t_raw.chars().count() < 2 || t_raw.contains('\\') || t_raw.contains('/') {
                    let raw_lines = ocr_crop_lines(&ccrop, text_w, ch, 3, false);
                    let (g_alt, t_alt) = parse_left_card_lines(&raw_lines, &catalog.npc_canon_map);
                    if g_raw.is_empty() && !g_alt.is_empty() {
                        g_raw = g_alt;
                    }
                    let ko_inv = t_raw.chars().filter(|&c| ('\u{AC00}'..='\u{D7A3}').contains(&c)).count();
                    let ko_alt = t_alt.chars().filter(|&c| ('\u{AC00}'..='\u{D7A3}').contains(&c)).count();
                    if ko_alt > ko_inv {
                        t_raw = t_alt;
                    }
                }
                if t_raw.chars().count() >= 2 {
                    let eff_tab = if card_done {
                        if journal_tab.starts_with("timed") {
                            "timed_completed".to_string()
                        } else {
                            "completed".to_string()
                        }
                    } else {
                        journal_tab.clone()
                    };
                    raw_obs.push((t_raw, g_raw, eff_tab));
                }
            }
        }
        // Green checkmark circles on left cards are an ironclad visual guarantee of a Completed tab!
        if !cards.is_empty() && green_card_hits * 2 >= cards.len() {
            if journal_tab == "timed_active" {
                journal_tab = "timed_completed".into();
            } else if journal_tab == "active" {
                journal_tab = "completed".into();
            }
            // Upgrade the center parchment observation (`raw_obs[0]`) to completed too
            for obs in &mut raw_obs {
                if obs.2 == "active" || obs.2 == "timed_active" {
                    obs.2 = journal_tab.clone();
                }
            }
        }
    } else {
        // 2. Narrow Field Right-Side Tracker (`y: 6.5%..72%h`, height-anchored width so 21:9/32:9
        //    ultrawide monitors never stretch `rw` / `ul_w` into center 3D terrain!)
        let rx1 = (w * 995) / 1000;
        let max_tracker_w = ((w * 32) / 100).max(160);
        let height_anchored_rw = ((h * 53) / 100).clamp(200, max_tracker_w);
        let rx0 = rx1.saturating_sub(height_anchored_rw);
        let ry0 = (h * 65) / 1000;
        let ry1 = (h * 72) / 100;
        let rw = rx1.saturating_sub(rx0);
        let rh = ry1.saturating_sub(ry0);
        if let Some(roi) = crop_bgr(bgr, w, h, rx0, ry0, rw, rh) {
            let mut gray = vec![0u8; rw * rh];
            for i in 0..(rw * rh) {
                let o = i * 3;
                gray[i] = ((roi[o] as u32 * 29 + roi[o + 1] as u32 * 150 + roi[o + 2] as u32 * 77 + 128) >> 8) as u8;
            }
            let ul_w = ((h * 22) / 100).clamp(90, rw);
            let ul_x0 = rw - ul_w;
            let min_gap = ((h * 36) / 1000).max(30);
            let mut underline_ys: Vec<usize> = Vec::new();
            for y in 3..rh.saturating_sub(3) {
                let mut sum_c = 0u32;
                let mut sum_a = 0u32;
                let mut sum_b = 0u32;
                for x in ul_x0..rw {
                    sum_c += gray[y * rw + x] as u32;
                    sum_a += gray[(y - 2) * rw + x] as u32;
                    sum_b += gray[(y + 2) * rw + x] as u32;
                }
                let rm = (sum_c as f32) / (ul_w as f32);
                let above = (sum_a as f32) / (ul_w as f32);
                let below = (sum_b as f32) / (ul_w as f32);
                let jump = rm - above.max(below);
                if jump >= 18.5 && rm >= 56.0 {
                    let thr = (rm - 26.0).max(52.0) as u8;
                    let bright = (ul_x0..rw).filter(|&x| gray[y * rw + x] >= thr).count();
                    if (bright as f32) / (ul_w as f32) >= 0.66
                        && underline_ys.last().is_none_or(|&prev| y >= prev + min_gap)
                    {
                        underline_ys.push(y);
                    }
                }
            }

            if !underline_ys.is_empty() {
                screen_type = "field_tracker".into();
                let title_h = ((h * 32) / 1000).max(26);
                for &uy in &underline_ys {
                    let ty0 = uy.saturating_sub(title_h);
                    let ty1 = uy.saturating_sub(1).max(ty0 + 10);
                    if let Some(tcrop) = crop_bgr(&roi, rw, rh, 0, ty0, rw, ty1 - ty0) {
                        // White HUD text over 3D forest/sky reads cleanest with `p10..p99.5` inverted 3x OCR + normal fallback!
                        let t_inv = rejoin_wrapped_bilingual(&ocr_crop_lines(&tcrop, rw, ty1 - ty0, 3, true)).join(" ");
                        if t_inv.trim().chars().count() >= 2 {
                            raw_obs.push((t_inv.trim().to_string(), String::new(), "active".into()));
                        }
                        let t_raw = rejoin_wrapped_bilingual(&ocr_crop_lines(&tcrop, rw, ty1 - ty0, 3, false)).join(" ");
                        if t_raw.trim().chars().count() >= 2 && t_raw.trim() != t_inv.trim() {
                            raw_obs.push((t_raw.trim().to_string(), String::new(), "active".into()));
                        }
                    }
                }
            }

            // Always run full-line passes on right tracker ROI so `12.23` timed daily quests
            // (`⌛ 4시간 44분 - daily 퀘스트 · ...`) and low-res/dark-rock trackers are picked up line-by-line!
            let scale_f = if h < 720 { 3 } else { 2 };
            for ln in rejoin_wrapped_bilingual(&ocr_white_hud_text_lines(&roi, rw, rh, scale_f)) {
                let t = ln.trim();
                if t.chars().count() >= 2 {
                    raw_obs.push((t.to_string(), String::new(), "active".into()));
                }
            }
            for ln in rejoin_wrapped_bilingual(&ocr_crop_lines(&roi, rw, rh, scale_f, true)) {
                let t = ln.trim();
                if t.chars().count() >= 2 {
                    raw_obs.push((t.to_string(), String::new(), "active".into()));
                }
            }
            if screen_type == "not_detected" && !raw_obs.is_empty() {
                screen_type = "field_tracker".into();
            }
        }
    }

    let mut matched_qids: Vec<(String, String, String)> = Vec::new();
    let mut seen_qids = HashSet::new();
    let mut observations_json = Vec::new();
    for (title_raw, giver_raw, tab) in &raw_obs {
        if let Some((qid, title_ko, sc)) = match_observed_title(title_raw, giver_raw, catalog) {
            if seen_qids.insert(qid.clone()) {
                let next_st = if tab == "completed" || tab == "timed_completed" {
                    "completed".to_string()
                } else {
                    "in_progress".to_string()
                };
                let ev = format!(
                    "{screen_type} OCR '{title_raw}' → {title_ko} ({:.0}%)",
                    sc * 100.0
                );
                observations_json.push(json!({
                    "title_raw": title_raw,
                    "matched_quest_id": qid,
                    "title_ko": title_ko,
                    "score": (sc * 1000.0).round() / 1000.0,
                    "proposed_status": next_st,
                }));
                matched_qids.push((qid, next_st, ev));
            }
        }
    }

    let mut warnings = Vec::new();
    if matched_qids.is_empty() {
        screen_type = "not_detected".into();
        warnings.push("일지(J) 또는 우측 퀘스트 추적기가 보이는 화면에서 F5를 눌러 주세요.".into());
    }

    let screen_ko = match (screen_type.as_str(), journal_tab.as_str()) {
        ("journal", "timed_completed") => "일지(완료한 시간제한 퀘스트)",
        ("journal", "timed_active") => "일지(진행 중 시간제한 퀘스트)",
        ("journal", "completed") => "일지(완료 탭)",
        ("journal", _) => "일지(진행 탭)",
        ("field_tracker", _) => "우측 추적기",
        _ => "퀘스트 미감지",
    };
    let ok = !matched_qids.is_empty();
    let msg = if !ok {
        "일지(J) 또는 우측 퀘스트 추적기 화면에서 F5를 눌러 주세요 (인식된 퀘스트 0건).".to_string()
    } else {
        format!(
            "[F5 {screen_ko}] 퀘스트 {}건 인식 완료",
            matched_qids.len()
        )
    };

    (
        NativeQuestSyncResult {
            ok,
            message: msg.clone(),
            status_message: msg,
            screen_type,
            journal_tab,
            observed_count: raw_obs.len(),
            matched_count: matched_qids.len(),
            applied_count: 0,
            observations: observations_json,
            changes: Vec::new(),
            warnings,
            batch_id: String::new(),
        },
        matched_qids,
    )
}

pub fn finalize_quest_sync_into_store(
    mut res: NativeQuestSyncResult,
    matched_qids: &[(String, String, String)],
    store: &mut NativeStore,
    apply: bool,
) -> NativeQuestSyncResult {
    let sync_scope = match (res.screen_type.as_str(), res.journal_tab.as_str()) {
        ("journal", "timed_completed") => "journal_timed_completed",
        ("journal", "timed_active") => "journal_timed_active",
        ("journal", "completed") => "journal_completed",
        ("journal", _) => "journal_active",
        ("field_tracker", _) => "field_tracker",
        _ => "generic",
    };
    if apply && !matched_qids.is_empty() {
        if let Ok(db_res) =
            store.apply_scanned_quests_batch_with_scope(matched_qids, "native_f5_ocr", sync_scope)
        {
            let applied_cnt = db_res["applied_count"].as_u64().unwrap_or(0) as usize;
            let reconciled_cnt = db_res["reconciled_completed_count"].as_u64().unwrap_or(0) as usize;
            res.applied_count = applied_cnt;
            res.batch_id = db_res["batch_id"].as_str().unwrap_or("").to_string();
            res.changes = db_res["applied"].as_array().cloned().unwrap_or_default();
            let screen_ko = match (res.screen_type.as_str(), res.journal_tab.as_str()) {
                ("journal", "timed_completed") => "일지(완료한 시간제한 퀘스트)",
                ("journal", "timed_active") => "일지(진행 중 시간제한 퀘스트)",
                ("journal", "completed") => "일지(완료 탭)",
                ("journal", _) => "일지(진행 탭)",
                ("field_tracker", _) => "우측 추적기",
                _ => "퀘스트 스캔",
            };
            let msg = if reconciled_cnt > 0 {
                format!(
                    "[F5 {screen_ko}] {}건 인식 · 변경 {}건 (완료 일퀘 {}건 자동 정리)",
                    matched_qids.len(),
                    applied_cnt,
                    reconciled_cnt
                )
            } else {
                format!(
                    "[F5 {screen_ko}] 퀘스트 {}건 인식 · 신규 변경 {}건 동기화 완료",
                    matched_qids.len(),
                    applied_cnt
                )
            };
            res.message = msg.clone();
            res.status_message = msg;
        }
    }
    res
}

/// Convenience wrapper when calling synchronously (e.g. from HTTP `/api/quests/auto-sync` or tests).
pub fn scan_and_sync_quests_screen(
    bgr: &[u8],
    w: usize,
    h: usize,
    store: &mut NativeStore,
    apply: bool,
) -> NativeQuestSyncResult {
    let cat = QuestScanCatalog::from_store(store);
    let (res, matched) = scan_quests_frame_with_catalog(bgr, w, h, &cat);
    finalize_quest_sync_into_store(res, &matched, store, apply)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strip_timed_daily_tracker_prefix_extracts_bilingual_quest_title() {
        let raw = "⌛ 4시간 44분 11초 - daily 퀘스트·구덩이의 투사(pit champ)";
        assert_eq!(strip_tracker_timed_prefix(raw), "구덩이의 투사(pit champ)");
        let raw2 = "6시간 19분 10초 - daily 퀘스트·아이들을 위하여(for the children)";
        assert_eq!(
            strip_tracker_timed_prefix(raw2),
            "아이들을 위하여(for the children)"
        );
    }

    #[test]
    fn quest_scan_catalog_deduplicates_english_item_tags_to_canonical_korean_quest_id() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_quest_dedup_test_{}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&tmp_dir);
        let spec_dir = tmp_dir.join("games").join("generic_test");
        std::fs::create_dir_all(&spec_dir).expect("create generic_test spec dir");
        std::fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test"}"#,
        )
        .expect("write generic_test spec");
        let db_path = tmp_dir.join("test.sqlite3");

        let mut store = pa_db::NativeStore::open_for_game(
            &tmp_dir,
            "generic_test",
            Some(&db_path),
        )
        .expect("open temp store");
        store.bundle.map_guides = json!({
            "quest_map_pins": [
                {
                    "quest_id": "[일간] 상인A · 구두 수선",
                    "title_ko": "구두 수선",
                    "title_en": "Cobbler Task",
                    "giver": "상인A",
                    "map_id": "zone_alpha",
                    "nx": 0.5,
                    "ny": 0.5
                }
            ]
        });
        // Simulate legacy dual-tagged item containing BOTH Korean & English quest IDs
        store.cached_items.push(pa_db::CatalogItem {
            id: "ID_Test_Leather".into(),
            en: "Test Leather".into(),
            ko: "테스트 가죽".into(),
            base_ko: "테스트 가죽".into(),
            zh: String::new(),
            ja: String::new(),
            category: "Materials".into(),
            rarity: "Common".into(),
            tier: String::new(),
            price: 100,
            stack: 5,
            quests_raw: r#"["[일간] 상인A · 구두 수선 ×1", "[일간] 상인A · Cobbler Task × 1"]"#.into(),
            parsed_quests: Vec::new(),
            search_norm: String::new(),
        });

        let cat = QuestScanCatalog::from_store(&store);
        let cobbler_entries: Vec<&str> = cat
            .entries
            .iter()
            .filter(|e| e.title_en.eq_ignore_ascii_case("Cobbler Task") || e.quest_id.contains("Cobbler Task"))
            .map(|e| e.quest_id.as_str())
            .collect();
        assert_eq!(
            cobbler_entries,
            vec!["[일간] 상인A · 구두 수선"],
            "Duplicate English item tag must fold into canonical Korean quest_id"
        );

        let matched = match_observed_title("구두 수선 (Cobbler Task)", "상인A", &cat)
            .expect("bilingual title must resolve");
        assert_eq!(matched.0, "[일간] 상인A · 구두 수선");

        // Test 4-tab header classification (text + 4-quarter brightness + green checkmark circle)
        assert_eq!(classify_journal_4_tab_header(&[], 200, 30, "완료한 시간제한 퀘스트"), "timed_completed");
        assert_eq!(classify_journal_4_tab_header(&[], 200, 30, "시간제한 퀘스트"), "timed_active");
        assert_eq!(classify_journal_4_tab_header(&[], 200, 30, "완료한 퀘스트"), "completed");
        let mut hstrip = vec![24u8; 240 * 32 * 3];
        // Light up Q3 (4th icon: `[⏳✓]`) brightly with green tint
        for y in 6..26 {
            for x in 216..236 {
                let o = (y * 240 + x) * 3;
                hstrip[o] = 195;
                hstrip[o + 1] = 240;
                hstrip[o + 2] = 195;
            }
        }
        assert_eq!(classify_journal_4_tab_header(&hstrip, 240, 32, ""), "timed_completed");

        // Test green checkmark circle on right edge of card
        let mut card = vec![18u8; 300 * 60 * 3];
        for y in 20..40 {
            for x in 255..275 {
                let o = (y * 300 + x) * 3;
                card[o] = 120;
                card[o + 1] = 225;
                card[o + 2] = 115;
            }
        }
        assert!(card_has_green_checkmark(&card, 300, 60, 0, 0, 300, 60));

        // Test field_tracker reconciliation: vanished daily quest auto-completes + English duplicate cleans up!
        store
            .apply_scanned_quests_batch_with_scope(
                &[
                    ("[일간] 상인A · Cobbler Task".into(), "in_progress".into(), "legacy".into()),
                    ("[메인] 스토리 테스트".into(), "in_progress".into(), "story".into()),
                ],
                "test_seed",
                "generic",
            )
            .expect("seed");
        let rec_res = store
            .apply_scanned_quests_batch_with_scope(
                &[("[메인] 스토리 테스트".into(), "in_progress".into(), "hud".into())],
                "native_f5_ocr",
                "field_tracker",
            )
            .expect("reconcile");
        assert_eq!(rec_res["reconciled_completed_count"].as_u64(), Some(1));
        let pins_after = store.build_map_pins_json("zone_alpha");
        assert_eq!(pins_after["pins"].as_array().map(Vec::len), Some(0));

        drop(store);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_env_diag_real_quest_and_mastery_frames_if_set() {
        let Ok(db_p) = std::env::var("PA_DIAG_DB_CLONE") else { return };
        let Ok(root_p) = std::env::var("PA_DIAG_ROOT") else { return };
        let mut store = pa_db::NativeStore::open_for_game(
            std::path::Path::new(&root_p),
            &std::env::var("PA_DIAG_GAME").unwrap_or_else(|_| "hunger".into()),
            Some(std::path::Path::new(&db_p)),
        )
        .expect("open cloned store");
        let cat = QuestScanCatalog::from_store(&store);
        println!("CATALOG_QUEST_COUNT={}", cat.entries.len());

        if let Ok(qlist) = std::env::var("PA_DIAG_QUEST_IMGS") {
            for p in qlist.split(';').filter(|s| !s.trim().is_empty()) {
                let path = std::path::Path::new(p.trim());
                if !path.is_file() {
                    continue;
                }
                if let Ok((bgr, w, h)) = crate::ocr::decode_image_file_bgr(path) {
                    let (res, matched) = scan_quests_frame_with_catalog(&bgr, w, h, &cat);
                    let ids: Vec<&str> = matched.iter().map(|(q, _, _)| q.as_str()).collect();
                    println!(
                        "QUEST_SCAN file={:?} screen={} tab={} obs={} matched={} ids={:?}",
                        path.file_name().unwrap_or_default(),
                        res.screen_type,
                        res.journal_tab,
                        res.observed_count,
                        res.matched_count,
                        ids
                    );
                }
            }
        }

        if let Ok(mlist) = std::env::var("PA_DIAG_MASTERY_IMGS") {
            for p in mlist.split(';').filter(|s| !s.trim().is_empty()) {
                let path = std::path::Path::new(p.trim());
                if !path.is_file() {
                    continue;
                }
                if let Ok((bgr, w, h)) = crate::ocr::decode_image_file_bgr(path) {
                    let gres = crate::growth_scan::scan_and_persist_growth_screen(
                        &bgr, w, h, &mut store, false, true,
                    );
                    println!(
                        "MASTERY_SCAN file={:?} kind={} branch={:?} pts={:?} ranks={:?}",
                        path.file_name().unwrap_or_default(),
                        gres.screen_kind,
                        gres.detected_branch,
                        gres.remaining_points,
                        gres.scanned_skill_ranks
                    );
                }
            }
        }
    }
}
