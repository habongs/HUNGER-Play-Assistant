//! Pure-Rust Multi-Game SQLite Store & Tactical Service Layer (`rusqlite` bundled).
//!
//! 100% schema-compatible with `hunger.sqlite3` / `<game_id>.sqlite3` (`AGENTS.md` Rule 3:
//! `HA_*` tables preserved, personal tables never overwritten, English canonical `item_id` PK).

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering as AtomicOrdering};

use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::game_pack::{
    discover_game_packs, load_launcher_config, save_launcher_config, GameDataBundle, GameSpec,
};
use crate::recommend::{
    evaluate_item_with_trust, localize_hover_verdict, EvalInput, EvaluationMode, ItemEvaluation,
    LiveSafePocketObservation, QuestNeedDetail, StockConfidence, StockTrustContext,
};

pub const ENGINE_VERSION: &str = "4.8.20-native";
pub const FEEDBACK_EMAIL: &str = "gasigogi14@gmail.com";
pub const FEEDBACK_DISCORD: &str = "thirty30.";

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ProfessionObs {
    pub name: String,
    pub level: Option<i64>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ProfessionSaveOutcome {
    Updated(Vec<(String, i64)>),
    HeldThirdProfession {
        observed: String,
        existing: (String, String),
    },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum TeachTemplateOutcome {
    Saved,
    AlreadyLearned,
    ReboundConflict(String),
    ConflictHeld(String),
    LimitReached,
    Invalid,
}

/// Fast pure-Rust raster header + dimension validator (`PNG` / `JPEG` / `WebP`, `>= 64x64`).
/// Rejects truncated or corrupt cached map files (`b"BROKEN"`, HTML error pages, 0-byte files)
/// so `/api/maps/<id>/image` and `resolve_map_image_path` safely fall back to embedded map JPEGs.
pub fn is_valid_raster_image_bytes(bytes: &[u8]) -> bool {
    if bytes.len() < 64 {
        return false;
    }
    // 1) PNG: 8-byte signature + IHDR chunk width/height >= 64 + trailing IEND
    if bytes.starts_with(&[0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A]) {
        if bytes.len() < 57 || &bytes[12..16] != b"IHDR" {
            return false;
        }
        let w = u32::from_be_bytes([bytes[16], bytes[17], bytes[18], bytes[19]]);
        let h = u32::from_be_bytes([bytes[20], bytes[21], bytes[22], bytes[23]]);
        let tail_start = bytes.len().saturating_sub(24);
        let has_iend = bytes[tail_start..].windows(4).any(|win| win == b"IEND");
        return w >= 64 && h >= 64 && w <= 32768 && h <= 32768 && has_iend;
    }
    // 2) JPEG: SOI `FF D8 FF`, scan markers for SOF0/SOF1/SOF2 (`FF C0..C2`) w/h >= 64, and EOI `FF D9` near tail
    if bytes.starts_with(&[0xFF, 0xD8, 0xFF]) {
        let tail_start = bytes.len().saturating_sub(16);
        let has_eoi = bytes[tail_start..].windows(2).any(|w| w == [0xFF, 0xD9]);
        if !has_eoi {
            return false;
        }
        let mut i = 2usize;
        while i + 9 < bytes.len() {
            if bytes[i] != 0xFF {
                i += 1;
                continue;
            }
            while i < bytes.len() && bytes[i] == 0xFF {
                i += 1;
            }
            if i >= bytes.len() {
                break;
            }
            let marker = bytes[i];
            i += 1;
            if marker == 0xD9 || marker == 0xDA {
                break;
            }
            if marker == 0x00 || (0xD0..=0xD8).contains(&marker) {
                continue;
            }
            if i + 2 > bytes.len() {
                break;
            }
            let seg_len = u16::from_be_bytes([bytes[i], bytes[i + 1]]) as usize;
            if seg_len < 2 || i + seg_len > bytes.len() {
                return false;
            }
            if matches!(marker, 0xC0 | 0xC1 | 0xC2) && seg_len >= 7 {
                let h = u16::from_be_bytes([bytes[i + 3], bytes[i + 4]]) as u32;
                let w = u16::from_be_bytes([bytes[i + 5], bytes[i + 6]]) as u32;
                return w >= 64 && h >= 64;
            }
            i += seg_len;
        }
        return false;
    }
    // 3) WebP: `RIFF....WEBP`
    if bytes.starts_with(b"RIFF") && bytes.len() >= 30 && &bytes[8..12] == b"WEBP" {
        return true;
    }
    false
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ApiMutationError {
    BadRequest(String),
    NotFound(String),
    Conflict(String),
    Internal(String),
}

impl ApiMutationError {
    pub fn http_status(&self) -> u16 {
        match self {
            Self::BadRequest(_) => 400,
            Self::NotFound(_) => 404,
            Self::Conflict(_) => 409,
            Self::Internal(_) => 500,
        }
    }

    pub fn message(&self) -> &str {
        match self {
            Self::BadRequest(m) | Self::NotFound(m) | Self::Conflict(m) | Self::Internal(m) => m,
        }
    }
}

impl std::fmt::Display for ApiMutationError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.message())
    }
}

pub fn parse_expected_profile_id(body: &Value) -> Result<Option<i64>, ApiMutationError> {
    match body.get("expected_profile_id") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Number(n)) => n
            .as_i64()
            .filter(|&v| v > 0)
            .map(Some)
            .ok_or_else(|| ApiMutationError::BadRequest("유효하지 않은 expected_profile_id입니다.".into())),
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() {
                Ok(None)
            } else {
                t.parse::<i64>()
                    .ok()
                    .filter(|&v| v > 0)
                    .map(Some)
                    .ok_or_else(|| ApiMutationError::BadRequest("유효하지 않은 expected_profile_id입니다.".into()))
            }
        }
        _ => Err(ApiMutationError::BadRequest("유효하지 않은 expected_profile_id 타입입니다.".into())),
    }
}

pub fn parse_nullable_qty_field(
    body: &Value,
    key: &str,
    label_ko: &str,
) -> Result<Option<Option<i64>>, ApiMutationError> {
    match body.get(key) {
        None => Ok(None),
        Some(Value::Null) => Ok(Some(None)),
        Some(Value::Number(n)) => {
            let q = n.as_i64().ok_or_else(|| {
                ApiMutationError::BadRequest(format!("{label_ko} 수량은 정수여야 합니다."))
            })?;
            if q < 0 {
                return Err(ApiMutationError::BadRequest(format!(
                    "{label_ko} 수량은 0 이상이어야 합니다."
                )));
            }
            Ok(Some(Some(q)))
        }
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() {
                return Ok(Some(None));
            }
            let q = t.parse::<i64>().map_err(|_| {
                ApiMutationError::BadRequest(format!("{label_ko} 수량은 정수여야 합니다."))
            })?;
            if q < 0 {
                return Err(ApiMutationError::BadRequest(format!(
                    "{label_ko} 수량은 0 이상이어야 합니다."
                )));
            }
            Ok(Some(Some(q)))
        }
        _ => Err(ApiMutationError::BadRequest(format!(
            "{label_ko} 수량 형식이 올바르지 않습니다."
        ))),
    }
}

pub(crate) struct EvalSharedContext {
    pub stock_map: HashMap<(String, String), i64>,
    pub stash_updated_map: HashMap<String, String>,
    pub stash_source_map: HashMap<String, String>,
    pub item_sync_seq_map: HashMap<String, u64>,
    pub global_stale_floor: u64,
    pub item_stale_floor_map: HashMap<String, u64>,
    pub latest_raid_seen: Option<String>,
    pub item_consumed_after_map: HashMap<String, String>,
    pub safe_map: HashMap<String, i64>,
    pub safe_updated_map: HashMap<String, String>,
    pub safe_source_map: HashMap<String, String>,
    pub safe_sync_seq_map: HashMap<String, u64>,
    pub pref_map: HashMap<String, (Option<i64>, bool, bool)>,
    pub quest_status: HashMap<String, String>,
    pub passed_preds: HashSet<String>,
    pub obj_submitted: HashMap<(String, String), i64>,
    pub obj_required_map: HashMap<(String, String), i64>,
    pub trader_map: HashMap<String, (String, i64)>,
    pub equipped_profs: HashMap<String, i64>,
    pub prof_recipe_prefixes: Vec<(String, String, String, Vec<String>)>,
    pub prof_material_notes: HashMap<String, String>,
    pub cosmetic_need: HashMap<String, (i64, String)>,
    pub protect_prof_mats: bool,
    pub high_price: i64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct MapLandmarkDef {
    pub label: String,
    pub aliases: Vec<String>,
    pub nx: f64,
    pub ny: f64,
}

#[derive(Clone, Debug)]
pub struct DeclaredMapDef {
    pub map_id: String,
    pub name_ko: String,
    pub name_en: String,
    pub aliases: Vec<String>,
    pub image_path: Option<PathBuf>,
    pub landmarks: Vec<MapLandmarkDef>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct UserProfile {
    pub profile_id: i64,
    pub profile_name: String,
    pub character_key: String,
    pub character_level: i64,
    pub mastery_points: i64,
    pub active_build_id: String,
    pub primary_profession: String,
    pub primary_prof_level: i64,
    pub secondary_profession: String,
    pub secondary_prof_level: i64,
    pub is_active: bool,
    pub display_tag: String,
}

fn format_profile_display_tag(name: &str, character_key: &str, level: i64, bundle: &GameDataBundle) -> String {
    let char_label = bundle
        .growth_seed
        .get("living_characters")
        .and_then(Value::as_array)
        .and_then(|arr| {
            arr.iter().find_map(|c| {
                (c.get("character_key").and_then(Value::as_str) == Some(character_key))
                    .then(|| c.get("name_ko").and_then(Value::as_str))
                    .flatten()
            })
        })
        .unwrap_or(character_key)
        .trim();
    if char_label.is_empty() {
        format!("{name} · Lv.{level}")
    } else {
        format!("{name} · {char_label} Lv.{level}")
    }
}

fn eval_tier_to_ui_kind(tier: &str) -> &'static str {
    match tier {
        "quest_essential" | "protected" => "essential",
        "quest_uncertain" => "quest",
        "quest_ready" => "quest_ready",
        "valuable" => "valuable",
        _ => "neutral",
    }
}

pub fn build_item_decision_json(ev: &ItemEvaluation) -> Value {
    let kind = eval_tier_to_ui_kind(&ev.tier);
    let badge = match ev.badge_short.as_str() {
        "Q!" => format!("Q! 필수 (+{})", ev.active_quest_missing),
        "Q?" => "Q? 확인 필요".to_string(),
        "제출" => "확보·제출 대기".to_string(),
        "보" => "보호·목표".to_string(),
        "₩" => "고가 전리품".to_string(),
        "미" => format!("미래 퀘스트 (+{})", ev.future_quest_missing),
        "스" => "외형 재료".to_string(),
        "직" => "직업 재료·도안".to_string(),
        _ => "일반".to_string(),
    };
    let stash = ev.stash_qty.unwrap_or(0).max(0);
    let bag = ev.bag_qty.unwrap_or(0).max(0);
    let safe_p = ev.safe_pocket_qty.max(0);
    let total_if_extracted = stash + bag + safe_p;
    let shortage_if_died = (ev.protected_qty - (stash + safe_p)).max(0);
    json!({
        "kind": kind,
        "tier": ev.tier,
        "badge": badge,
        "badge_short": ev.badge_short,
        "color": ev.color_hex,
        "card_title": ev.headline,
        "card_detail": ev.action_label,
        "has_active_quest": ev.active_quest_required > 0 || ev.active_quest_unknown,
        "active_quests": ev.active_quests,
        "future_quests": ev.future_quests,
        "future_required_total": ev.future_quest_required,
        "reserved_qty": ev.protected_qty,
        "total_if_extracted": total_if_extracted,
        "at_risk_if_died": bag,
        "shortage_if_died": shortage_if_died,
        "reference_stash_qty": ev.reference_stash_qty,
        "stash_confidence": ev.stash_confidence,
        "bag_confidence": ev.bag_confidence,
        "last_stash_sync_at": ev.last_stash_sync_at,
    })
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CatalogItem {
    pub id: String,
    pub en: String,
    pub ko: String,
    pub base_ko: String,
    pub category: String,
    pub rarity: String,
    pub price: i64,
    pub stack: i64,
    pub tier: String,
    pub quests_raw: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct TempWaypoint {
    pub temp_id: i64,
    pub map_id: String,
    pub nx: f64,
    pub ny: f64,
    pub label: String,
    pub symbol: String,
    pub color_hex: String,
    pub order_num: usize,
    pub is_primary: bool,
}

#[derive(Clone, Debug)]
pub struct PlayerMapPos {
    pub map_id: String,
    pub nx: f64,
    pub ny: f64,
    pub updated_epoch_sec: u64,
}

#[derive(Clone, Debug, PartialEq)]
pub struct MapReferenceBeacon {
    pub beacon_id: String,
    pub label: String,
    pub nx: f64,
    pub ny: f64,
}

#[derive(Clone, Debug)]
pub struct StitchedMirrorCell {
    pub state: String, // "empty" | "occluded" | "item" | "scroll" | "unknown"
    pub is_wide: bool,
    pub item_id: Option<String>,
    pub qty: i64,
    pub score: f32,
    pub visual_sig64: u64,
    pub patch_key: Option<String>,
    pub thumb_url: Option<String>,
    pub detail_override: Option<String>,
}

#[derive(Clone, Debug)]
pub struct StitchedMirrorGrid {
    pub region: String,
    pub region_ko: String,
    pub cols: usize,
    pub is_wide: bool,
    pub rows: Vec<Vec<StitchedMirrorCell>>,
    pub stitched_pages: usize,
    pub last_overlap_rows: usize,
}

#[derive(Clone, Debug)]
pub struct UnknownPatchCacheEntry {
    pub bgr: Vec<u8>,
    pub w: usize,
    pub h: usize,
    pub is_wide: bool,
}

pub struct NativeStore {
    pub conn: Connection,
    pub db_path: PathBuf,
    pub workspace_root: PathBuf,
    pub spec: GameSpec,
    pub bundle: GameDataBundle,
    pub profile_epoch: u64,
    pub mutation_seq: AtomicU64,
    last_data_version: i64,
    pub cached_items: Vec<CatalogItem>,
    pub(crate) item_by_id: HashMap<String, usize>,
    pub(crate) alias_to_id: HashMap<String, String>,
    pub(crate) en_to_id: HashMap<String, Option<String>>,
    pub temp_waypoints: Vec<TempWaypoint>,
    next_temp_id: i64,
    pub active_map_id: String,
    pub player_positions: HashMap<String, PlayerMapPos>,
    pub confirmed_open_beacons: HashMap<String, (Vec<String>, u64)>,
    pub stash_sync_place: String,
    pub stash_sync_pages: usize,
    pub stash_sync_profile_id: i64,
    pub stash_sync_observed: HashMap<String, (i64, usize, f32, Option<i64>)>,
    pub stitched_mirror_grids: Vec<StitchedMirrorGrid>,
    pub mirror_meta_screen_type: String,
    pub mirror_meta_screen_ko: String,
    pub mirror_meta_source_ko: String,
    pub mirror_meta_elapsed_ms: u64,
    pub mirror_enabled: bool,
    pub unknown_patch_cache: HashMap<String, UnknownPatchCacheEntry>,
    pub mirror_board: Value,
}

pub fn normalize_lookup_key(s: &str) -> String {
    s.chars()
        .filter(|c| !c.is_whitespace() && *c != '\u{200b}' && *c != '·' && *c != '•')
        .flat_map(|c| c.to_lowercase())
        .collect()
}

fn has_ascii_alpha_pair(s: &str) -> bool {
    let mut run = 0usize;
    for ch in s.chars() {
        if ch.is_ascii_alphabetic() {
            run += 1;
            if run >= 2 {
                return true;
            }
        } else {
            run = 0;
        }
    }
    false
}

/// Game-agnostic bilingual title splitter:
/// - Balanced `LocalName (Canonical English)` / `[Canonical English]` -> `(local, Some(english), true)`
/// - Unclosed line-wrapped `LocalName (Canonical...` -> `(local, Some(fragment), false)`
/// - Plain single-language label -> `(trimmed, None, false)`
pub fn split_bilingual_smart_rust(raw: &str) -> (String, Option<String>, bool) {
    let s = raw.trim();
    if s.is_empty() {
        return (String::new(), None, false);
    }
    let close_pairs = [('(', ')'), ('[', ']'), ('{', '}'), ('（', '）'), ('【', '】')];
    if let Some(last_ch) = s.chars().last() {
        for &(open_c, close_c) in &close_pairs {
            if last_ch == close_c {
                let mut depth = 0i32;
                for (byte_idx, ch) in s.char_indices().rev() {
                    if ch == close_c {
                        depth += 1;
                    } else if ch == open_c {
                        depth -= 1;
                        if depth == 0 {
                            let left = s[..byte_idx].trim();
                            let right = s[byte_idx + ch.len_utf8()..s.len() - last_ch.len_utf8()].trim();
                            if !left.is_empty() && !right.is_empty() && has_ascii_alpha_pair(right) {
                                return (left.to_string(), Some(right.to_string()), true);
                            }
                            break;
                        }
                    }
                }
            }
        }
    }
    for &(open_c, close_c) in &close_pairs[..4] {
        if let Some(pos) = s.rfind(open_c) {
            if pos > 0 {
                let after = &s[pos + open_c.len_utf8()..];
                if !after.contains(close_c) {
                    let left = s[..pos].trim();
                    let right = after.trim();
                    let has_non_ascii_left = left.chars().any(|c| !c.is_ascii());
                    if !left.is_empty()
                        && has_non_ascii_left
                        && (right.is_empty() || has_ascii_alpha_pair(right))
                    {
                        let frag = if right.is_empty() {
                            None
                        } else {
                            Some(right.to_string())
                        };
                        return (left.to_string(), frag, false);
                    }
                }
            }
        }
    }
    (s.to_string(), None, false)
}

fn parse_quest_tag_entry(raw_tag: &str) -> (String, Option<i64>) {
    let trimmed = raw_tag.trim();
    if let Some(pos) = trimmed.rfind('×') {
        let q = trimmed[..pos].trim().to_string();
        if let Ok(num) = trimmed[pos + '×'.len_utf8()..].trim().parse::<i64>() {
            return (q, Some(num.max(1)));
        }
        return (q, None);
    }
    (trimmed.to_string(), None)
}

impl NativeStore {
    pub fn open_for_game(workspace_root: &Path, game_id: &str, custom_db_path: Option<&Path>) -> Result<Self, String> {
        let req_gid = game_id.trim();
        if req_gid.is_empty() {
            return Err("game_id must not be empty".into());
        }
        let packs = discover_game_packs(workspace_root, false);
        if packs.is_empty() {
            return Err(format!(
                "No game_spec.json found under {}/games",
                workspace_root.display()
            ));
        }
        let available: Vec<String> = packs.iter().map(|(s, _)| s.game_id.clone()).collect();
        let (spec, pack_dir) = packs
            .into_iter()
            .find(|(s, _)| s.game_id.eq_ignore_ascii_case(req_gid))
            .ok_or_else(|| {
                format!(
                    "Unknown game_id '{}'. Registered packs: [{}]",
                    req_gid,
                    available.join(", ")
                )
            })?;

        let db_path = custom_db_path
            .map(Path::to_path_buf)
            .unwrap_or_else(|| spec.resolve_db_path());
        let existed_non_empty = db_path
            .metadata()
            .map(|m| m.is_file() && m.len() > 0)
            .unwrap_or(false);
        if let Some(parent) = db_path.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        let conn = Connection::open(&db_path)
            .map_err(|e| format!("SQLite open failed ({}): {e}", db_path.display()))?;
        if existed_non_empty {
            Self::verify_db_game_ownership(&conn, workspace_root, &spec.game_id, &db_path)?;
        }
        let _ = conn.execute_batch(
            "PRAGMA journal_mode=WAL;
             PRAGMA synchronous=NORMAL;
             PRAGMA busy_timeout=3000;",
        );
        Self::ensure_minimal_schema(&conn, &spec.rules.default_character_key)
            .map_err(|e| format!("Schema bootstrap failed: {e}"))?;
        let had_prior_user_state = existed_non_empty && Self::detect_prior_user_state(&conn);
        let _ = conn.execute(
            "INSERT OR IGNORE INTO settings(k, v) VALUES('db.owner_game_id', ?1)",
            params![spec.game_id],
        );
        let _ = conn.execute(
            "INSERT OR IGNORE INTO HA_AppSetting(setting_key, setting_value, description)
             VALUES('db.owner_game_id', ?1, 'Owning GamePack ID for cross-game DB isolation')",
            params![spec.game_id],
        );

        let bundle = GameDataBundle::load_with_embedded_fallback(&pack_dir, &spec.game_id);
        let default_map_id = bundle
            .map_guides
            .get("expedition_maps")
            .and_then(Value::as_object)
            .and_then(|m| m.keys().next().cloned())
            .unwrap_or_else(|| "default_map".into());
        // Purge any legacy v4.8.15 single-beacon `.v1` scale keys so unverified 1-beacon scales never persist
        let _ = conn.execute(
            "DELETE FROM settings WHERE k LIKE 'map.calibrated_scale.%.v1'",
            [],
        );

        let mut store = Self {
            conn,
            db_path,
            workspace_root: workspace_root.to_path_buf(),
            spec,
            bundle,
            profile_epoch: 0,
            mutation_seq: AtomicU64::new(1),
            last_data_version: -1,
            cached_items: Vec::new(),
            item_by_id: HashMap::new(),
            alias_to_id: HashMap::new(),
            en_to_id: HashMap::new(),
            temp_waypoints: Vec::new(),
            next_temp_id: 1,
            active_map_id: default_map_id,
            player_positions: HashMap::new(),
            confirmed_open_beacons: HashMap::new(),
            stash_sync_place: "stash".into(),
            stash_sync_pages: 0,
            stash_sync_profile_id: 0,
            stash_sync_observed: HashMap::new(),
            stitched_mirror_grids: Vec::new(),
            mirror_meta_screen_type: String::new(),
            mirror_meta_screen_ko: String::new(),
            mirror_meta_source_ko: String::new(),
            mirror_meta_elapsed_ms: 0,
            mirror_enabled: true,
            unknown_patch_cache: HashMap::new(),
            mirror_board: json!({"enabled": true, "has_snapshot": false, "grids": []}),
        };
        store.seed_starter_items_if_empty();
        store.ensure_and_seed_professions_cosmetics();
        store.ensure_ai_schema();
        store.ensure_extra_logistics_schema();
        store.ensure_ux_preset_migration(had_prior_user_state);
        store.refresh_catalog_cache();
        Ok(store)
    }

    /// Detect whether an opened SQLite file already holds user preferences or personal records
    /// from an earlier release so `v4.8.17` NEVER overwrites existing user settings.
    fn detect_prior_user_state(conn: &Connection) -> bool {
        let user_settings: i64 = conn
            .query_row(
                "SELECT COUNT(*) FROM settings WHERE k NOT IN ('db.owner_game_id') AND k NOT LIKE 'map.calibrated_scale.%'",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);
        if user_settings > 0 {
            return true;
        }
        let ha_settings: i64 = conn
            .query_row(
                "SELECT COUNT(*) FROM HA_AppSetting WHERE setting_key NOT IN ('db.owner_game_id') AND setting_key NOT LIKE 'map.calibrated_scale.%'",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);
        if ha_settings > 0 {
            return true;
        }
        let stock_rows: i64 = conn
            .query_row(
                "SELECT COUNT(*) FROM stock WHERE stash IS NOT NULL OR bag IS NOT NULL OR locked != 0 OR target IS NOT NULL",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);
        if stock_rows > 0 {
            return true;
        }
        let ha_stash_rows: i64 = conn
            .query_row("SELECT COUNT(*) FROM HA_StashInventory WHERE owned_qty > 0", [], |r| {
                r.get(0)
            })
            .unwrap_or(0);
        if ha_stash_rows > 0 {
            return true;
        }
        let ha_quest_rows: i64 = conn
            .query_row("SELECT COUNT(*) FROM HA_UserQuestProgress", [], |r| r.get(0))
            .unwrap_or(0);
        if ha_quest_rows > 0 {
            return true;
        }
        let quest_rows: i64 = conn
            .query_row("SELECT COUNT(*) FROM quest_state", [], |r| r.get(0))
            .unwrap_or(0);
        quest_rows > 0
    }

    fn verify_db_game_ownership(
        conn: &Connection,
        workspace_root: &Path,
        target_game_id: &str,
        db_path: &Path,
    ) -> Result<(), String> {
        let has_ha_setting: bool = conn
            .query_row(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_AppSetting'",
                [],
                |_| Ok(true),
            )
            .optional()
            .ok()
            .flatten()
            .unwrap_or(false);
        if has_ha_setting {
            if let Some(own) = conn
                .query_row(
                    "SELECT setting_value FROM HA_AppSetting WHERE setting_key='db.owner_game_id'",
                    [],
                    |r| r.get::<_, String>(0),
                )
                .optional()
                .ok()
                .flatten()
            {
                let trimmed = own.trim();
                if !trimmed.is_empty() {
                    if !trimmed.eq_ignore_ascii_case(target_game_id) {
                        return Err(format!(
                            "DB game mismatch: '{}' belongs to game '{}', cannot open under '{}'",
                            db_path.display(),
                            trimmed,
                            target_game_id
                        ));
                    }
                    return Ok(());
                }
            }
        }
        let has_settings: bool = conn
            .query_row(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'",
                [],
                |_| Ok(true),
            )
            .optional()
            .map_err(|e| format!("Invalid SQLite file ({}): {e}", db_path.display()))?
            .unwrap_or(false);
        if has_settings {
            let owner: Option<String> = conn
                .query_row(
                    "SELECT v FROM settings WHERE k='db.owner_game_id'",
                    [],
                    |r| r.get(0),
                )
                .optional()
                .ok()
                .flatten();
            if let Some(ref own) = owner {
                let trimmed = own.trim();
                if !trimmed.is_empty() {
                    if !trimmed.eq_ignore_ascii_case(target_game_id) {
                        return Err(format!(
                            "DB game mismatch: '{}' belongs to game '{}', cannot open under '{}'",
                            db_path.display(),
                            trimmed,
                            target_game_id
                        ));
                    }
                    return Ok(());
                }
            }
        }

        let has_items: bool = conn
            .query_row(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='items'",
                [],
                |_| Ok(true),
            )
            .optional()
            .ok()
            .flatten()
            .unwrap_or(false);
        if has_items {
            let mut existing_ids: HashSet<String> = HashSet::new();
            if let Ok(mut stmt) = conn.prepare("SELECT id FROM items LIMIT 3000") {
                if let Ok(rows) = stmt.query_map([], |r| r.get::<_, String>(0)) {
                    existing_ids.extend(rows.flatten());
                }
            }
            if !existing_ids.is_empty() {
                let packs = discover_game_packs(workspace_root, false);
                let mut my_hits = 0usize;
                let mut best_other: Option<(String, usize)> = None;
                for (sp, pdir) in packs {
                    let b = GameDataBundle::load_with_embedded_fallback(&pdir, &sp.game_id);
                    let arr_opt = b
                        .starter_items
                        .get("items")
                        .and_then(Value::as_array)
                        .or_else(|| b.starter_items.as_array());
                    let mut hits = 0usize;
                    if let Some(arr) = arr_opt {
                        for row in arr {
                            if let Some(id) = row.get("id").and_then(Value::as_str) {
                                if existing_ids.contains(id) {
                                    hits += 1;
                                }
                            }
                        }
                    }
                    if sp.game_id.eq_ignore_ascii_case(target_game_id) {
                        my_hits = hits;
                    } else if hits > 0
                        && best_other.as_ref().map(|(_, bh)| hits > *bh).unwrap_or(true)
                    {
                        best_other = Some((sp.game_id, hits));
                    }
                }
                if let Some((other_gid, other_hits)) = best_other {
                    return Err(format!(
                        "DB game mismatch: '{}' contains '{}' catalog data ({} items, target '{}' hits={}) without db.owner_game_id; refusing write-open under '{}'",
                        db_path.display(),
                        other_gid,
                        other_hits,
                        target_game_id,
                        my_hits,
                        target_game_id
                    ));
                }
            }
        }
        Ok(())
    }

    fn ensure_minimal_schema(conn: &Connection, default_char_key: &str) -> rusqlite::Result<()> {
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS HA_SchemaMigration(
                 version INTEGER PRIMARY KEY,
                 name TEXT NOT NULL,
                 applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                 backup_path TEXT,
                 checksum TEXT
             );
             CREATE TABLE IF NOT EXISTS HA_AppSetting (
                 setting_key TEXT PRIMARY KEY,
                 setting_value TEXT NOT NULL,
                 description TEXT,
                 updated_at TEXT NOT NULL DEFAULT (datetime('now'))
             );
             CREATE TABLE IF NOT EXISTS HA_EquipmentChecklist (
                 check_id INTEGER PRIMARY KEY AUTOINCREMENT,
                 profile_id INTEGER NOT NULL,
                 item_id TEXT NOT NULL,
                 owned_count INTEGER NOT NULL DEFAULT 0,
                 is_recipe_unlocked INTEGER NOT NULL DEFAULT 0,
                 is_wishlist INTEGER NOT NULL DEFAULT 0,
                 priority_rank INTEGER NOT NULL DEFAULT 3,
                 personal_note TEXT,
                 updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                 UNIQUE(profile_id, item_id)
             );
             CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT NOT NULL);
             CREATE TABLE IF NOT EXISTS items (
                 id TEXT PRIMARY KEY,
                 en TEXT NOT NULL DEFAULT '',
                 ko TEXT NOT NULL DEFAULT '',
                 base_ko TEXT NOT NULL DEFAULT '',
                 category TEXT NOT NULL DEFAULT '',
                 rarity TEXT NOT NULL DEFAULT '',
                 price INTEGER NOT NULL DEFAULT 0,
                 stack INTEGER NOT NULL DEFAULT 1,
                 tier TEXT NOT NULL DEFAULT '',
                 quests TEXT NOT NULL DEFAULT '[]',
                 active INTEGER NOT NULL DEFAULT 1
             );
             CREATE TABLE IF NOT EXISTS aliases (
                 id TEXT NOT NULL,
                 name TEXT NOT NULL,
                 normalized TEXT NOT NULL
             );
             CREATE TABLE IF NOT EXISTS HA_UserProfile (
                 profile_id INTEGER PRIMARY KEY AUTOINCREMENT,
                 profile_name TEXT NOT NULL UNIQUE,
                 character_key TEXT NOT NULL DEFAULT '',
                 character_level INTEGER NOT NULL DEFAULT 1 CHECK(character_level BETWEEN 1 AND 100),
                 mastery_points INTEGER NOT NULL DEFAULT 0 CHECK(mastery_points >= 0),
                 active_build_id TEXT NOT NULL DEFAULT '',
                 primary_profession TEXT NOT NULL DEFAULT '',
                 primary_prof_level INTEGER NOT NULL DEFAULT 1 CHECK(primary_prof_level >= 0),
                 secondary_profession TEXT NOT NULL DEFAULT '',
                 secondary_prof_level INTEGER NOT NULL DEFAULT 1 CHECK(secondary_prof_level >= 0),
                 preferred_lang TEXT NOT NULL DEFAULT 'ko',
                 is_legacy INTEGER NOT NULL DEFAULT 0 CHECK(is_legacy IN (0, 1)),
                 is_active INTEGER NOT NULL DEFAULT 0 CHECK(is_active IN (0, 1)),
                 updated_at TEXT NOT NULL DEFAULT (datetime('now'))
             );",
        )?;
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS HA_StashInventory (
                 profile_id INTEGER NOT NULL,
                 item_id TEXT NOT NULL,
                 location TEXT NOT NULL,
                 owned_qty INTEGER NOT NULL DEFAULT 0 CHECK(owned_qty >= 0),
                 shared_usable INTEGER NOT NULL DEFAULT 0 CHECK(shared_usable IN (0, 1)),
                 source TEXT NOT NULL DEFAULT 'manual',
                 updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                 PRIMARY KEY (profile_id, item_id, location)
             );
             CREATE TABLE IF NOT EXISTS HA_ProfilePreference (
                 profile_id INTEGER NOT NULL,
                 item_id TEXT NOT NULL,
                 custom_target_qty INTEGER CHECK(custom_target_qty IS NULL OR custom_target_qty >= 0),
                 locked INTEGER NOT NULL DEFAULT 0 CHECK(locked IN (0, 1)),
                 recipe_known INTEGER NOT NULL DEFAULT 0 CHECK(recipe_known IN (0, 1)),
                 manual_rule TEXT NOT NULL DEFAULT 'AUTO',
                 memo TEXT NOT NULL DEFAULT '',
                 updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                 PRIMARY KEY (profile_id, item_id)
             );",
        )?;
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS HA_UserQuestProgress (
                 profile_id INTEGER NOT NULL,
                 quest_id TEXT NOT NULL,
                 status TEXT NOT NULL DEFAULT 'reference_candidate',
                 manual_confirmed INTEGER NOT NULL DEFAULT 0,
                 repeat_count INTEGER NOT NULL DEFAULT 0,
                 last_source TEXT NOT NULL DEFAULT 'manual',
                 conflict_note TEXT NOT NULL DEFAULT '',
                 completed_at TEXT,
                 updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                 PRIMARY KEY (profile_id, quest_id)
             );
             CREATE TABLE IF NOT EXISTS HA_QuestObjective (
                 objective_id TEXT PRIMARY KEY,
                 quest_id TEXT NOT NULL,
                 giver TEXT NOT NULL DEFAULT '',
                 item_id TEXT,
                 condition_type TEXT NOT NULL DEFAULT 'turn_in',
                 required_qty INTEGER,
                 consumable INTEGER NOT NULL DEFAULT 1,
                 description_ko TEXT NOT NULL DEFAULT '',
                 description_en TEXT NOT NULL DEFAULT '',
                 repeat_cycle TEXT NOT NULL DEFAULT 'main',
                 step_order INTEGER NOT NULL DEFAULT 1,
                 is_unmapped INTEGER NOT NULL DEFAULT 0,
                 updated_at TEXT NOT NULL DEFAULT (datetime('now'))
             );
             CREATE TABLE IF NOT EXISTS HA_UserObjectiveProgress (
                 profile_id INTEGER NOT NULL,
                 objective_id TEXT NOT NULL,
                 quest_id TEXT NOT NULL,
                 required_qty INTEGER,
                 submitted_qty INTEGER NOT NULL DEFAULT 0,
                 game_progress_qty INTEGER,
                 status TEXT NOT NULL DEFAULT 'in_progress',
                 manual_confirmed INTEGER NOT NULL DEFAULT 0,
                 conflict_flag INTEGER NOT NULL DEFAULT 0,
                 conflict_detail TEXT NOT NULL DEFAULT '',
                 last_source TEXT NOT NULL DEFAULT 'manual',
                 updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                 PRIMARY KEY (profile_id, objective_id)
             );
             CREATE TABLE IF NOT EXISTS HA_QuestChain (
                 quest_id TEXT PRIMARY KEY,
                 chain_key TEXT NOT NULL DEFAULT '',
                 giver TEXT NOT NULL DEFAULT '',
                 chain_group TEXT NOT NULL DEFAULT '',
                 chain_order INTEGER NOT NULL DEFAULT 1,
                 title_en TEXT NOT NULL DEFAULT '',
                 title_ko_patch TEXT NOT NULL DEFAULT '',
                 title_ko_companion TEXT NOT NULL DEFAULT '',
                 map_id TEXT NOT NULL DEFAULT '',
                 source_url TEXT NOT NULL DEFAULT '',
                 verified_date TEXT NOT NULL DEFAULT '',
                 game_build TEXT NOT NULL DEFAULT '',
                 verification_status TEXT NOT NULL DEFAULT '',
                 updated_at TEXT NOT NULL DEFAULT (datetime('now'))
             );
             CREATE TABLE IF NOT EXISTS HA_QuestPrerequisite (
                 quest_id TEXT NOT NULL,
                 prereq_quest_id TEXT NOT NULL,
                 relation_type TEXT NOT NULL DEFAULT 'story_seq',
                 verified_date TEXT NOT NULL DEFAULT '',
                 PRIMARY KEY (quest_id, prereq_quest_id)
             );
             CREATE TABLE IF NOT EXISTS HA_MapBookmark (
                 bookmark_id INTEGER PRIMARY KEY AUTOINCREMENT,
                 profile_id INTEGER NOT NULL DEFAULT 0,
                 map_key TEXT NOT NULL,
                 floor_level INTEGER NOT NULL DEFAULT 0,
                 category TEXT NOT NULL DEFAULT 'landmark',
                 label TEXT NOT NULL DEFAULT '',
                 color_hex TEXT NOT NULL DEFAULT '#38BDF8',
                 pos_x REAL NOT NULL,
                 pos_y REAL NOT NULL,
                 related_item_id TEXT,
                 related_quest_id TEXT,
                 route_order INTEGER,
                 memo TEXT NOT NULL DEFAULT '',
                 source TEXT NOT NULL DEFAULT 'user_bookmark',
                 created_at TEXT NOT NULL DEFAULT (datetime('now'))
             );
             CREATE TABLE IF NOT EXISTS HA_UserSkill (
                 profile_id INTEGER NOT NULL,
                 skill_id TEXT NOT NULL,
                 current_rank INTEGER NOT NULL DEFAULT 0,
                 updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                 PRIMARY KEY (profile_id, skill_id)
             );
             CREATE TABLE IF NOT EXISTS HA_quotes (
                 item_id TEXT NOT NULL,
                 trader TEXT NOT NULL,
                 price INTEGER NOT NULL,
                 seen TEXT NOT NULL DEFAULT (datetime('now')),
                 PRIMARY KEY (item_id, trader)
             );
             CREATE TABLE IF NOT EXISTS HA_raids (
                 id INTEGER PRIMARY KEY AUTOINCREMENT,
                 profile_id INTEGER NOT NULL DEFAULT 1,
                 seen TEXT NOT NULL DEFAULT (datetime('now')),
                 area TEXT NOT NULL DEFAULT '',
                 outcome TEXT NOT NULL DEFAULT '탈출',
                 revenue INTEGER NOT NULL DEFAULT 0,
                 cost INTEGER NOT NULL DEFAULT 0,
                 settlement_id TEXT NOT NULL DEFAULT ''
             );
             CREATE TABLE IF NOT EXISTS HA_professions (
                 profile_id INTEGER NOT NULL DEFAULT 1,
                 name TEXT NOT NULL,
                 level INTEGER NOT NULL DEFAULT 1,
                 PRIMARY KEY (profile_id, name)
             );
             CREATE TABLE IF NOT EXISTS HA_CosmeticSchema (
                 schema_id TEXT PRIMARY KEY,
                 character_key TEXT NOT NULL DEFAULT '',
                 slot_type TEXT NOT NULL DEFAULT '',
                 name_ko TEXT NOT NULL DEFAULT '',
                 name_en TEXT NOT NULL DEFAULT '',
                 status TEXT NOT NULL DEFAULT 'locked',
                 unlock_level INTEGER,
                 source_note TEXT NOT NULL DEFAULT '',
                 updated_at TEXT NOT NULL DEFAULT (datetime('now'))
             );
             CREATE TABLE IF NOT EXISTS HA_CosmeticRequirement (
                 schema_id TEXT NOT NULL,
                 item_id TEXT NOT NULL,
                 required_qty INTEGER NOT NULL DEFAULT 1,
                 submitted_qty INTEGER NOT NULL DEFAULT 0,
                 PRIMARY KEY (schema_id, item_id)
             );
             CREATE TABLE IF NOT EXISTS HA_ItemDropSource (
                 source_id INTEGER PRIMARY KEY AUTOINCREMENT,
                 item_id TEXT NOT NULL,
                 source_kind TEXT NOT NULL DEFAULT 'container',
                 source_slug TEXT NOT NULL DEFAULT '',
                 source_name_ko TEXT NOT NULL DEFAULT '',
                 source_name_en TEXT NOT NULL DEFAULT '',
                 map_id TEXT NOT NULL DEFAULT '',
                 drop_chance_pct REAL,
                 odds_label TEXT NOT NULL DEFAULT '',
                 rolls_label TEXT NOT NULL DEFAULT '',
                 spot_count INTEGER NOT NULL DEFAULT 0,
                 req_profession TEXT NOT NULL DEFAULT '',
                 req_level INTEGER NOT NULL DEFAULT 0,
                 note_ko TEXT NOT NULL DEFAULT '',
                 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                 UNIQUE(item_id, source_kind, source_slug, map_id)
             );
             CREATE TABLE IF NOT EXISTS HA_ItemSpawnPoint (
                 point_id TEXT PRIMARY KEY,
                 source_kind TEXT NOT NULL DEFAULT '',
                 source_slug TEXT NOT NULL DEFAULT '',
                 source_name_ko TEXT NOT NULL DEFAULT '',
                 item_id TEXT NOT NULL,
                 map_id TEXT NOT NULL,
                 nx REAL NOT NULL,
                 ny REAL NOT NULL,
                 spawn_chance_pct REAL,
                 per_open_pct REAL,
                 note_ko TEXT NOT NULL DEFAULT ''
             );
             CREATE TABLE IF NOT EXISTS HA_CanonicalDictionary (
                 dict_id INTEGER PRIMARY KEY AUTOINCREMENT,
                 entity_type TEXT NOT NULL,
                 canonical_id TEXT NOT NULL,
                 name_en TEXT NOT NULL,
                 ue_source_hash INTEGER NOT NULL,
                 locres_ns TEXT NOT NULL DEFAULT '',
                 locres_key TEXT NOT NULL DEFAULT '',
                 name_ko_current TEXT NOT NULL DEFAULT '',
                 bilingual_display TEXT NOT NULL DEFAULT '',
                 aliases_json TEXT NOT NULL DEFAULT '[]',
                 patch_hash TEXT NOT NULL DEFAULT '',
                 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                 UNIQUE(entity_type, canonical_id)
             );
             CREATE TABLE IF NOT EXISTS HA_CraftingRecipe (
                 recipe_key TEXT PRIMARY KEY,
                 profession TEXT NOT NULL DEFAULT '',
                 rank_tier TEXT NOT NULL DEFAULT 'apprentice',
                 min_skill_level INTEGER NOT NULL DEFAULT 1,
                 output_item_id TEXT NOT NULL DEFAULT '',
                 name_ko TEXT NOT NULL DEFAULT '',
                 name_en TEXT NOT NULL DEFAULT '',
                 learned INTEGER NOT NULL DEFAULT 0,
                 source TEXT NOT NULL DEFAULT 'seed',
                 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
             );
             CREATE TABLE IF NOT EXISTS HA_CraftingRequirement (
                 recipe_key TEXT NOT NULL,
                 item_id TEXT NOT NULL,
                 required_qty INTEGER,
                 PRIMARY KEY (recipe_key, item_id)
             );
             CREATE TABLE IF NOT EXISTS HA_InventoryChange (
                 batch TEXT NOT NULL,
                 profile_id INTEGER NOT NULL DEFAULT 1,
                 place TEXT NOT NULL,
                 item_id TEXT NOT NULL,
                 before_qty INTEGER,
                 before_seen TEXT,
                 after_qty INTEGER NOT NULL,
                 seen TEXT NOT NULL,
                 source TEXT NOT NULL DEFAULT 'screen',
                 automatic INTEGER NOT NULL DEFAULT 0,
                 undone INTEGER NOT NULL DEFAULT 0,
                 PRIMARY KEY (batch, item_id)
             );
             CREATE INDEX IF NOT EXISTS IDX_HA_Stash_ProfileItemLoc ON HA_StashInventory(profile_id, item_id, location);
             CREATE INDEX IF NOT EXISTS IDX_HA_QuestObj_ItemQuest ON HA_QuestObjective(item_id, quest_id);
             CREATE INDEX IF NOT EXISTS IDX_HA_QuestObj_QuestItem ON HA_QuestObjective(quest_id, item_id);
             CREATE INDEX IF NOT EXISTS IDX_HA_UserQuest_ProfileStatus ON HA_UserQuestProgress(profile_id, status);
             CREATE INDEX IF NOT EXISTS IDX_HA_UserObj_ProfileStatus ON HA_UserObjectiveProgress(profile_id, status);
             CREATE INDEX IF NOT EXISTS IDX_HA_MapBookmark_ProfileMap ON HA_MapBookmark(profile_id, map_key, category);
             CREATE INDEX IF NOT EXISTS IDX_HA_QuestChain_GiverOrder ON HA_QuestChain(giver, chain_group, chain_order);
             CREATE INDEX IF NOT EXISTS IDX_HA_QuestPrereq_Prereq ON HA_QuestPrerequisite(prereq_quest_id, quest_id);
             CREATE INDEX IF NOT EXISTS IDX_HA_InvChange_ProfileUndone ON HA_InventoryChange(profile_id, undone, seen DESC);
             CREATE INDEX IF NOT EXISTS IDX_HA_Raids_Profile ON HA_raids(profile_id, id DESC);
             CREATE INDEX IF NOT EXISTS IDX_HA_ItemDropSource_Item ON HA_ItemDropSource(item_id, drop_chance_pct DESC);
             CREATE UNIQUE INDEX IF NOT EXISTS IDX_HA_ItemDropSource_UniqueKey ON HA_ItemDropSource(item_id, source_kind, source_slug, map_id);
             CREATE INDEX IF NOT EXISTS IDX_HA_ItemSpawnPoint_ItemMap ON HA_ItemSpawnPoint(item_id, map_id);
             CREATE VIEW IF NOT EXISTS HA_V_ProfileStockSummary AS
             SELECT
                 p.profile_id,
                 s.item_id,
                 MAX(CASE WHEN s.profile_id = p.profile_id AND s.location = 'stash' THEN s.owned_qty END) AS stash_qty,
                 MAX(CASE WHEN s.profile_id = p.profile_id AND s.location = 'bag' THEN s.owned_qty END) AS bag_qty,
                 MAX(CASE WHEN s.profile_id = 0 AND s.location = 'shared_stash' AND s.shared_usable = 1 THEN s.owned_qty END) AS shared_usable_qty
             FROM HA_UserProfile p
             JOIN HA_StashInventory s
               ON (s.profile_id = p.profile_id AND s.location IN ('stash', 'bag'))
               OR (s.profile_id = 0 AND s.location = 'shared_stash' AND s.shared_usable = 1)
             GROUP BY p.profile_id, s.item_id;
             CREATE VIEW IF NOT EXISTS HA_V_QuestChainProgress AS
             SELECT
                 p.profile_id,
                 qc.quest_id,
                 qc.chain_key,
                 qc.giver,
                 qc.chain_group,
                 qc.chain_order,
                 qc.title_en,
                 qc.title_ko_patch,
                 qc.title_ko_companion,
                 qc.map_id,
                 COALESCE(uqp.status, 'reference_candidate') AS status,
                 COALESCE(uqp.manual_confirmed, 0) AS manual_confirmed,
                 COALESCE(uqp.last_source, 'catalog') AS last_source
             FROM HA_UserProfile p
             CROSS JOIN HA_QuestChain qc
             LEFT JOIN HA_UserQuestProgress uqp
                    ON uqp.profile_id = p.profile_id
                   AND uqp.quest_id = qc.quest_id;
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
                 ORDER BY COALESCE(d2.drop_chance_pct, 0) DESC, d2.source_id ASC
                 LIMIT 1
             );",
        )?;

        let has_settlement_col: bool = conn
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
            let _ = conn.execute(
                "ALTER TABLE HA_raids ADD COLUMN settlement_id TEXT NOT NULL DEFAULT ''",
                [],
            );
        }
        let _ = conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS IDX_HA_Raids_SettlementId
             ON HA_raids(settlement_id) WHERE settlement_id != ''",
            [],
        );
        let _ = conn.execute(
            "INSERT OR IGNORE INTO HA_SchemaMigration(version, name, checksum)
             VALUES(8, 'native_v4_3_0_unified_integrity', 'pa_v4_3_0')",
            [],
        );

        let p_cnt: i64 = conn.query_row("SELECT COUNT(*) FROM HA_UserProfile", [], |r| r.get(0))?;
        if p_cnt == 0 {
            conn.execute(
                "INSERT INTO HA_UserProfile (profile_name, character_key, character_level, is_active)
                 VALUES ('기본 프로필', ?1, 1, 1)",
                params![default_char_key],
            )?;
            conn.execute(
                "INSERT OR REPLACE INTO settings (k, v) VALUES ('profile.active_id', '1')",
                [],
            )?;
        }
        Ok(())
    }

    pub fn seed_starter_items_if_empty(&mut self) {
        let Some(arr) = self
            .bundle
            .starter_items
            .get("items")
            .and_then(|v| v.as_array())
            .or_else(|| self.bundle.starter_items.as_array())
        else {
            return;
        };
        let count: i64 = self
            .conn
            .query_row("SELECT COUNT(*) FROM items WHERE active=1", [], |r| r.get(0))
            .unwrap_or(0);
        let already_repaired = self.get_setting("starter_catalog.repaired_v43.v1", "0") == "1";
        let full_seeded = self.get_setting("starter_catalog.full_seed_v471.v1", "0") == "1";
        if count > 0 && already_repaired && full_seeded {
            return;
        }
        let mut existing_aliases: HashSet<(String, String)> = HashSet::new();
        if let Ok(mut astmt) = self.conn.prepare("SELECT id, normalized FROM aliases") {
            if let Ok(rows) = astmt.query_map([], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
            }) {
                for pair in rows.flatten() {
                    existing_aliases.insert(pair);
                }
            }
        }
        if let Ok(tx) = self.conn.transaction() {
            for row in arr {
                let Some(id) = row.get("id").and_then(|v| v.as_str()) else {
                    continue;
                };
                let en = row.get("en").and_then(|v| v.as_str()).unwrap_or(id);
                let ko = row.get("ko").and_then(|v| v.as_str()).unwrap_or(en);
                let base_ko = row.get("base_ko").and_then(|v| v.as_str()).unwrap_or(ko);
                let cat = row.get("category").and_then(|v| v.as_str()).unwrap_or("Misc");
                let rar = row.get("rarity").and_then(|v| v.as_str()).unwrap_or("Common");
                let price = row
                    .get("base_price")
                    .or_else(|| row.get("price"))
                    .and_then(|v| v.as_i64())
                    .unwrap_or(0)
                    .max(0);
                let stack = row
                    .get("max_stack")
                    .or_else(|| row.get("stack"))
                    .and_then(|v| v.as_i64())
                    .unwrap_or(1)
                    .max(1);
                let tier = row.get("tier").and_then(|v| v.as_str()).unwrap_or("");
                let quests = row
                    .get("quests")
                    .map(|q| q.to_string())
                    .unwrap_or_else(|| "[]".into());
                if count == 0 || !full_seeded {
                    // Non-destructive insert: populates brand-new DBs AND upgrades earlier
                    // compact starter DBs to the full bundled catalog without touching any
                    // existing item rows, manual price=0 edits, or personal tables!
                    let _ = tx.execute(
                        "INSERT OR IGNORE INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
                         VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, 1)",
                        params![id, en, ko, base_ko, cat, rar, price, stack, tier, quests],
                    );
                }
                if count > 0 && !already_repaired && (price > 0 || stack > 1 || !tier.is_empty()) {
                    // One-time repair strictly for legacy v4.0-4.2.1 uninitialized starter rows
                    // (`price=0 AND stack=1 AND tier=''`) so intentional manual price=0 edits stay untouched.
                    let _ = tx.execute(
                        "UPDATE items
                            SET price = CASE WHEN COALESCE(price, 0) = 0 AND ?2 > 0 THEN ?2 ELSE COALESCE(price, 0) END,
                                stack = CASE WHEN COALESCE(stack, 1) <= 1 AND ?3 > 1 THEN ?3 ELSE COALESCE(stack, 1) END,
                                tier  = CASE WHEN COALESCE(tier, '') = '' AND ?4 != '' THEN ?4 ELSE COALESCE(tier, '') END
                          WHERE id = ?1
                            AND COALESCE(price, 0) = 0
                            AND COALESCE(stack, 1) <= 1
                            AND COALESCE(tier, '') = ''",
                        params![id, price, stack, tier],
                    );
                }
                if count == 0 || !full_seeded {
                    if let Some(als) = row.get("aliases").and_then(|v| v.as_array()) {
                        for al_v in als {
                            if let Some(al) = al_v.as_str().map(str::trim).filter(|s| !s.is_empty()) {
                                let norm = normalize_lookup_key(al);
                                if !norm.is_empty()
                                    && existing_aliases.insert((id.to_string(), norm.clone()))
                                {
                                    let _ = tx.execute(
                                        "INSERT INTO aliases(id, name, normalized) VALUES(?1, ?2, ?3)",
                                        params![id, al, norm],
                                    );
                                }
                            }
                        }
                    }
                }
            }
            let _ = tx.execute(
                "INSERT OR REPLACE INTO settings(k, v) VALUES('starter_catalog.repaired_v43.v1', '1')",
                [],
            );
            let _ = tx.execute(
                "INSERT OR REPLACE INTO settings(k, v) VALUES('starter_catalog.full_seed_v471.v1', '1')",
                [],
            );
            let _ = tx.commit();
        }
    }

    pub fn get_setting(&self, key: &str, default_val: &str) -> String {
        self.conn
            .query_row("SELECT v FROM settings WHERE k=?1", params![key], |r| {
                r.get::<_, String>(0)
            })
            .optional()
            .ok()
            .flatten()
            .unwrap_or_else(|| default_val.to_string())
    }

    pub fn has_setting(&self, key: &str) -> bool {
        self.conn
            .query_row("SELECT 1 FROM settings WHERE k=?1", params![key], |_| {
                Ok(true)
            })
            .optional()
            .ok()
            .flatten()
            .unwrap_or(false)
    }

    fn set_setting_if_missing(&self, key: &str, val: &str) {
        let _ = self.conn.execute(
            "INSERT OR IGNORE INTO settings(k, v) VALUES(?1, ?2)",
            params![key, val],
        );
    }

    /// Non-destructive `v4.8.17` UX Preset bootstrap:
    /// - Fresh install (`!had_prior_user_state`): applies recommended `"smart"` preset defaults.
    /// - Existing user upgrade (`had_prior_user_state`): preserves 100% of existing settings untouched
    ///   (defaulting unset keys to `"detailed"` parity) and enables `overlay.smart_migration_prompt.v1 = "1"`
    ///   so the user can opt into `"smart"` with 1 click or keep their current configuration.
    pub fn ensure_ux_preset_migration(&self, had_prior_user_state: bool) {
        if self.has_setting("overlay.ux_preset.v1") {
            return;
        }
        if !had_prior_user_state {
            self.set_setting_if_missing("overlay.ux_preset.v1", "smart");
            self.set_setting_if_missing("overlay.slot_display_mode.v1", "context");
            self.set_setting_if_missing("overlay.hover_density.v1", "smart");
            self.set_setting_if_missing("hover.compact_verdict.v1", "1");
            self.set_setting_if_missing("overlay.hover_skin.v1", "parchment");
            self.set_setting_if_missing("overlay.focus_mode.v1", "1");
            self.set_setting_if_missing("overlay.hotkey_hud_enabled.v1", "0");
            self.set_setting_if_missing("overlay.first_guide_shown.v1", "0");
            self.set_setting_if_missing("overlay.compass_primary_only.v1", "1");
            self.set_setting_if_missing("overlay.compass_show_bookmarks.v1", "0");
            self.set_setting_if_missing("overlay.track_prof_slots.v1", "0");
            self.set_setting_if_missing("overlay.track_cosmetic_slots.v1", "0");
            self.set_setting_if_missing("overlay.detail_hold_key.v1", "alt");
            self.set_setting_if_missing("overlay.help_hold_key.v1", "alt_slash");
            self.set_setting_if_missing("overlay.smart_migration_prompt.v1", "0");
            self.set_setting_if_missing("onboarding.dismissed.v1", "0");
        } else {
            self.set_setting_if_missing("overlay.ux_preset.v1", "detailed");
            self.set_setting_if_missing("overlay.slot_display_mode.v1", "detailed");
            self.set_setting_if_missing("overlay.hover_density.v1", "detailed");
            self.set_setting_if_missing("hover.compact_verdict.v1", "0");
            self.set_setting_if_missing("overlay.focus_mode.v1", "1");
            self.set_setting_if_missing("overlay.hotkey_hud_enabled.v1", "1");
            self.set_setting_if_missing("overlay.first_guide_shown.v1", "1");
            self.set_setting_if_missing("overlay.compass_primary_only.v1", "0");
            self.set_setting_if_missing("overlay.compass_show_bookmarks.v1", "1");
            self.set_setting_if_missing("overlay.track_prof_slots.v1", "1");
            self.set_setting_if_missing("overlay.track_cosmetic_slots.v1", "1");
            self.set_setting_if_missing("overlay.detail_hold_key.v1", "alt");
            self.set_setting_if_missing("overlay.help_hold_key.v1", "alt_slash");
            self.set_setting_if_missing("overlay.smart_migration_prompt.v1", "1");
            self.set_setting_if_missing("onboarding.dismissed.v1", "1");
        }
        self.bump_revision();
    }

    /// Apply one of the 3 canonical UX presets (`"minimal"`, `"smart"`, `"detailed"`).
    /// Individual settings can still be overridden independently after applying a preset.
    pub fn apply_ux_preset(&self, raw_preset: &str) -> &'static str {
        let preset = match raw_preset.trim().to_ascii_lowercase().as_str() {
            "minimal" => "minimal",
            "detailed" | "pro" | "full" => "detailed",
            _ => "smart",
        };
        match preset {
            "minimal" => {
                self.set_setting("overlay.ux_preset.v1", "minimal");
                self.set_setting("overlay.slot_display_mode.v1", "minimal");
                self.set_setting("overlay.hover_density.v1", "minimal");
                self.set_setting("hover.compact_verdict.v1", "1");
                self.set_setting("overlay.hover_skin.v1", "parchment");
                self.set_setting("overlay.focus_mode.v1", "1");
                self.set_setting("overlay.hotkey_hud_enabled.v1", "0");
                self.set_setting("overlay.compass_primary_only.v1", "1");
                self.set_setting("overlay.compass_show_bookmarks.v1", "0");
                self.set_setting("overlay.track_prof_slots.v1", "0");
                self.set_setting("overlay.track_cosmetic_slots.v1", "0");
            }
            "detailed" => {
                self.set_setting("overlay.ux_preset.v1", "detailed");
                self.set_setting("overlay.slot_display_mode.v1", "detailed");
                self.set_setting("overlay.hover_density.v1", "detailed");
                self.set_setting("hover.compact_verdict.v1", "0");
                self.set_setting("overlay.focus_mode.v1", "0");
                self.set_setting("overlay.hotkey_hud_enabled.v1", "1");
                self.set_setting("overlay.compass_primary_only.v1", "0");
                self.set_setting("overlay.compass_show_bookmarks.v1", "1");
                self.set_setting("overlay.track_prof_slots.v1", "1");
                self.set_setting("overlay.track_cosmetic_slots.v1", "1");
            }
            _ => {
                self.set_setting("overlay.ux_preset.v1", "smart");
                self.set_setting("overlay.slot_display_mode.v1", "context");
                self.set_setting("overlay.hover_density.v1", "smart");
                self.set_setting("hover.compact_verdict.v1", "1");
                self.set_setting("overlay.hover_skin.v1", "parchment");
                self.set_setting("overlay.focus_mode.v1", "1");
                self.set_setting("overlay.hotkey_hud_enabled.v1", "0");
                self.set_setting("overlay.compass_primary_only.v1", "1");
                self.set_setting("overlay.compass_show_bookmarks.v1", "0");
                self.set_setting("overlay.track_prof_slots.v1", "0");
                self.set_setting("overlay.track_cosmetic_slots.v1", "0");
            }
        }
        self.set_setting("overlay.smart_migration_prompt.v1", "0");
        preset
    }

    #[inline]
    pub fn bump_revision(&self) {
        self.mutation_seq.fetch_add(1, AtomicOrdering::AcqRel);
    }

    #[inline]
    pub fn mutation_count(&self) -> u64 {
        self.mutation_seq.load(AtomicOrdering::Acquire)
    }

    pub fn set_setting(&self, key: &str, val: &str) {
        let _ = self.conn.execute(
            "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
            params![key, val],
        );
        self.bump_revision();
    }

    pub fn sync_if_external_changed(&mut self) -> bool {
        let dv: i64 = self
            .conn
            .query_row("PRAGMA data_version", [], |r| r.get(0))
            .unwrap_or(0);
        if dv != self.last_data_version {
            self.last_data_version = dv;
            self.refresh_catalog_cache();
            return true;
        }
        false
    }

    pub fn refresh_catalog_cache(&mut self) {
        self.cached_items.clear();
        self.item_by_id.clear();
        self.alias_to_id.clear();
        self.en_to_id.clear();

        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT id, COALESCE(en, ''), COALESCE(ko, ''), COALESCE(base_ko, ''),
                    COALESCE(category, ''), COALESCE(rarity, ''),
                    COALESCE(price, 0), COALESCE(stack, 1),
                    COALESCE(tier, ''), COALESCE(quests, '[]')
             FROM items WHERE active=1 ORDER BY ko, en, id",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok(CatalogItem {
                    id: r.get(0)?,
                    en: r.get(1)?,
                    ko: r.get(2)?,
                    base_ko: r.get(3)?,
                    category: r.get(4)?,
                    rarity: r.get(5)?,
                    price: r.get(6)?,
                    stack: r.get(7)?,
                    tier: r.get(8)?,
                    quests_raw: r.get(9)?,
                })
            }) {
                for item in rows.flatten() {
                    let idx = self.cached_items.len();
                    self.item_by_id.insert(item.id.clone(), idx);
                    let bilingual = if !item.ko.is_empty() && !item.en.is_empty() {
                        format!("{} ({})", item.ko, item.en)
                    } else {
                        String::new()
                    };
                    for name in [&item.ko, &item.en, &item.base_ko, &bilingual] {
                        let nk = normalize_lookup_key(name);
                        if !nk.is_empty() {
                            match self.alias_to_id.get(&nk) {
                                Some(prev) if prev.starts_with("Tutorial_") && !item.id.starts_with("Tutorial_") => {
                                    self.alias_to_id.insert(nk, item.id.clone());
                                }
                                None => {
                                    self.alias_to_id.insert(nk, item.id.clone());
                                }
                                _ => {}
                            }
                        }
                    }
                    let enk = normalize_lookup_key(&item.en);
                    if !enk.is_empty() && !item.id.starts_with("Tutorial_") {
                        self.en_to_id
                            .entry(enk)
                            .and_modify(|slot| {
                                if slot.as_deref() != Some(item.id.as_str()) {
                                    *slot = None; // ambiguous English name across multiple active items -> hold
                                }
                            })
                            .or_insert_with(|| Some(item.id.clone()));
                    }
                    self.cached_items.push(item);
                }
            }
        }

        if let Ok(mut stmt) = self.conn.prepare("SELECT id, name, normalized FROM aliases") {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                ))
            }) {
                for (id, name, norm) in rows.flatten() {
                    if self.item_by_id.contains_key(&id) {
                        for candidate in [normalize_lookup_key(&name), normalize_lookup_key(&norm)] {
                            if !candidate.is_empty() {
                                self.alias_to_id.entry(candidate).or_insert_with(|| id.clone());
                            }
                        }
                    }
                }
            }
        }

        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT canonical_id, name_en, name_ko_current, bilingual_display, aliases_json
             FROM HA_CanonicalDictionary WHERE entity_type='item'",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, String>(4)?,
                ))
            }) {
                for (cid, d_en, d_ko, d_bi, d_als) in rows.flatten() {
                    if !self.item_by_id.contains_key(&cid) {
                        continue;
                    }
                    for tok in [&d_en, &d_ko, &d_bi] {
                        let nk = normalize_lookup_key(tok);
                        if !nk.is_empty() {
                            self.alias_to_id.entry(nk).or_insert_with(|| cid.clone());
                        }
                    }
                    if let Ok(als) = serde_json::from_str::<Vec<String>>(&d_als) {
                        for al in als {
                            let nk = normalize_lookup_key(&al);
                            if !nk.is_empty() {
                                self.alias_to_id.entry(nk).or_insert_with(|| cid.clone());
                            }
                        }
                    }
                }
            }
        }

        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT item_id, COALESCE(en, ''), COALESCE(ko, ''), COALESCE(category, ''), COALESCE(rarity, ''),
                    COALESCE(price, 0), COALESCE(stack, 1), COALESCE(tier, ''),
                    COALESCE(quests_json, '[]'), COALESCE(aliases_json, '[]')
             FROM HA_CustomItem",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((
                    CatalogItem {
                        id: r.get(0)?,
                        en: r.get(1)?,
                        ko: r.get(2)?,
                        base_ko: r.get::<_, String>(2)?,
                        category: r.get(3)?,
                        rarity: r.get(4)?,
                        price: r.get(5)?,
                        stack: r.get(6)?,
                        tier: r.get(7)?,
                        quests_raw: r.get(8)?,
                    },
                    r.get::<_, String>(9)?,
                ))
            }) {
                let mut added_custom = false;
                for (citem, als_raw) in rows.flatten() {
                    if !self.item_by_id.contains_key(&citem.id) {
                        let idx = self.cached_items.len();
                        self.item_by_id.insert(citem.id.clone(), idx);
                        for nm in [&citem.ko, &citem.en] {
                            let nk = normalize_lookup_key(nm);
                            if !nk.is_empty() {
                                self.alias_to_id.entry(nk).or_insert_with(|| citem.id.clone());
                            }
                        }
                        self.cached_items.push(citem.clone());
                        added_custom = true;
                    }
                    if let Ok(als) = serde_json::from_str::<Vec<String>>(&als_raw) {
                        for al in als {
                            let nk = normalize_lookup_key(&al);
                            if !nk.is_empty() {
                                self.alias_to_id.entry(nk).or_insert_with(|| citem.id.clone());
                            }
                        }
                    }
                }
                if added_custom {
                    self.cached_items
                        .sort_by(|a, b| (&a.ko, &a.en, &a.id).cmp(&(&b.ko, &b.en, &b.id)));
                    self.item_by_id.clear();
                    for (idx, it) in self.cached_items.iter().enumerate() {
                        self.item_by_id.insert(it.id.clone(), idx);
                    }
                }
            }
        }

        self.last_data_version = self
            .conn
            .query_row("PRAGMA data_version", [], |r| r.get(0))
            .unwrap_or(0);
    }

    pub fn match_ocr_title_to_item(&self, ocr_line: &str) -> Option<&CatalogItem> {
        self.match_ocr_title_to_item_with_rarity(ocr_line, None)
    }

    /// Match an OCR tooltip title line to a catalog item, using an optional rarity hint
    /// (`common` / `uncommon` / `rare` / `epic` / `legendary`) to cleanly disambiguate
    /// duplicate-name items that differ only by rarity!
    pub fn match_ocr_title_to_item_with_rarity(
        &self,
        ocr_line: &str,
        rarity_hint: Option<&str>,
    ) -> Option<&CatalogItem> {
        let trimmed = ocr_line
            .trim()
            .trim_start_matches(|c: char| c == '|' || c == '!' || c == '¡' || c.is_whitespace())
            .trim_end_matches(|c: char| c == '|' || c == '!' || c.is_whitespace());
        let main_title = trimmed.split('×').next().unwrap_or(trimmed).trim();
        if main_title.is_empty() {
            return None;
        }

        let rarity_matches = |it: &CatalogItem, r_norm: &str| -> bool {
            let ir = it.rarity.trim().to_ascii_lowercase();
            if ir == r_norm {
                return true;
            }
            let id_low = it.id.to_ascii_lowercase();
            match r_norm {
                "common" => id_low.contains("_common"),
                "uncommon" => id_low.contains("_uncommon"),
                "rare" => id_low.contains("_rare"),
                "epic" => id_low.contains("_epic"),
                "legendary" => id_low.contains("_legendary"),
                _ => false,
            }
        };

        // 0. If a rarity hint is available, check exact KO / EN candidates with matching rarity FIRST
        //    so duplicate-name items (e.g. Rare vs Epic same title) always resolve unambiguously!
        let (local_part, en_part, is_closed) = split_bilingual_smart_rust(main_title);
        let local_clean = local_part
            .trim_matches(|c: char| c == '[' || c == ']' || c == '|' || c == '!')
            .trim();
        let nk_full = normalize_lookup_key(main_title);
        let nk_local = normalize_lookup_key(local_clean);
        let nk_en = en_part
            .as_deref()
            .filter(|_| is_closed)
            .map(normalize_lookup_key)
            .unwrap_or_default();

        if let Some(r_norm) = rarity_hint.map(|s| s.trim().to_ascii_lowercase()).filter(|s| !s.is_empty()) {
            let mut r_hits: Vec<usize> = Vec::new();
            for (idx, it) in self.cached_items.iter().enumerate() {
                if it.id.starts_with("Tutorial_") {
                    continue;
                }
                let en_ok = !nk_en.is_empty() && normalize_lookup_key(&it.en) == nk_en;
                let ko_ok = (!nk_local.is_empty() && normalize_lookup_key(&it.ko) == nk_local)
                    || (!nk_full.is_empty() && normalize_lookup_key(&it.ko) == nk_full)
                    || (!nk_full.is_empty() && normalize_lookup_key(&it.en) == nk_full);
                if (en_ok || ko_ok) && rarity_matches(it, &r_norm) {
                    r_hits.push(idx);
                }
            }
            if r_hits.len() == 1 {
                return self.cached_items.get(r_hits[0]);
            }
        }

        // 1. Exact lookup on full normalized string (including `한글 (English)`)
        if !nk_full.is_empty() {
            if let Some(id) = self.alias_to_id.get(&nk_full) {
                if let Some(&idx) = self.item_by_id.get(id) {
                    return self.cached_items.get(idx);
                }
            }
        }

        // 2. Bilingual decomposition: closed `(English)` canonical anchor first, then stripped local prefix
        if !nk_en.is_empty() {
            if let Some(Some(id)) = self.en_to_id.get(&nk_en) {
                if let Some(&idx) = self.item_by_id.get(id) {
                    return self.cached_items.get(idx);
                }
            }
        }

        if !nk_local.is_empty() && nk_local != nk_full {
            if let Some(id) = self.alias_to_id.get(&nk_local) {
                if let Some(&idx) = self.item_by_id.get(id) {
                    return self.cached_items.get(idx);
                }
            }
        }

        // 3. Unambiguous prefix fallback on stripped local name for OCR trailing badge noise
        let probe_key = if !nk_local.is_empty() { &nk_local } else { &nk_full };
        if probe_key.is_empty() {
            return None;
        }
        let mut matched_idx: Option<usize> = None;
        for (idx, it) in self.cached_items.iter().enumerate() {
            if it.id.starts_with("Tutorial_") {
                continue;
            }
            let ik = normalize_lookup_key(&it.ko);
            if ik.chars().count() >= 2 && probe_key.starts_with(&ik) {
                if matched_idx.is_some() {
                    return None; // ambiguous -> hold!
                }
                matched_idx = Some(idx);
            }
        }
        matched_idx.and_then(|i| self.cached_items.get(i))
    }

    pub fn get_item_by_id(&self, item_id: &str) -> Option<&CatalogItem> {
        self.item_by_id
            .get(item_id)
            .and_then(|&idx| self.cached_items.get(idx))
    }

    pub fn total_active_items(&self) -> usize {
        self.cached_items.len()
    }

    pub fn active_profile(&self) -> UserProfile {
        let raw_pid = self.get_setting("profile.active_id", "");
        if let Ok(pid) = raw_pid.parse::<i64>() {
            if let Some(p) = self.load_profile_by_id(pid) {
                return p;
            }
        }
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT profile_id FROM HA_UserProfile ORDER BY is_active DESC, profile_id ASC LIMIT 1",
        ) {
            if let Ok(pid) = stmt.query_row([], |r| r.get::<_, i64>(0)) {
                if let Some(p) = self.load_profile_by_id(pid) {
                    return p;
                }
            }
        }
        let mut fallback = UserProfile {
            profile_id: 1,
            profile_name: "기본 프로필".into(),
            character_key: self.spec.rules.default_character_key.clone(),
            character_level: 1,
            mastery_points: 0,
            active_build_id: String::new(),
            primary_profession: String::new(),
            primary_prof_level: 1,
            secondary_profession: String::new(),
            secondary_prof_level: 1,
            is_active: true,
            display_tag: String::new(),
        };
        fallback.display_tag = format_profile_display_tag(
            &fallback.profile_name,
            &fallback.character_key,
            fallback.character_level,
            &self.bundle,
        );
        fallback
    }

    fn load_profile_by_id(&self, pid: i64) -> Option<UserProfile> {
        let mut prof = self
            .conn
            .query_row(
                "SELECT profile_id, profile_name, character_key, character_level, mastery_points,
                        active_build_id, primary_profession, primary_prof_level,
                        secondary_profession, secondary_prof_level, is_active
                 FROM HA_UserProfile WHERE profile_id=?1",
                params![pid],
                |r| {
                    Ok(UserProfile {
                        profile_id: r.get(0)?,
                        profile_name: r.get(1)?,
                        character_key: r.get(2)?,
                        character_level: r.get(3)?,
                        mastery_points: r.get(4)?,
                        active_build_id: r.get::<_, Option<String>>(5)?.unwrap_or_default(),
                        primary_profession: r.get(6)?,
                        primary_prof_level: r.get(7)?,
                        secondary_profession: r.get(8)?,
                        secondary_prof_level: r.get(9)?,
                        is_active: r.get::<_, i64>(10)? != 0,
                        display_tag: String::new(),
                    })
                },
            )
            .optional()
            .ok()
            .flatten()?;
        prof.display_tag = format_profile_display_tag(
            &prof.profile_name,
            &prof.character_key,
            prof.character_level,
            &self.bundle,
        );
        Some(prof)
    }

    pub fn list_profiles(&self) -> Vec<UserProfile> {
        let active_id = self.active_profile().profile_id;
        let mut out = Vec::new();
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT profile_id FROM HA_UserProfile ORDER BY profile_id ASC")
        {
            if let Ok(rows) = stmt.query_map([], |r| r.get::<_, i64>(0)) {
                for pid in rows.flatten() {
                    if let Some(mut p) = self.load_profile_by_id(pid) {
                        p.is_active = p.profile_id == active_id;
                        out.push(p);
                    }
                }
            }
        }
        out
    }

    pub fn switch_profile(&mut self, profile_id: i64) -> Result<UserProfile, String> {
        let Some(_) = self.load_profile_by_id(profile_id) else {
            return Err(format!("프로필을 찾을 수 없습니다: {profile_id}"));
        };
        let _ = self
            .conn
            .execute("UPDATE HA_UserProfile SET is_active=0", []);
        let _ = self.conn.execute(
            "UPDATE HA_UserProfile SET is_active=1, updated_at=datetime('now') WHERE profile_id=?1",
            params![profile_id],
        );
        self.set_setting("profile.active_id", &profile_id.to_string());
        self.profile_epoch += 1;
        Ok(self.active_profile())
    }

    pub fn create_profile(
        &mut self,
        name: &str,
        character_key: &str,
        level: i64,
    ) -> Result<UserProfile, String> {
        let clean_name = name.trim();
        if clean_name.is_empty() {
            return Err("프로필 별명을 입력하세요.".into());
        }
        let dup_exists: bool = self
            .conn
            .query_row(
                "SELECT 1 FROM HA_UserProfile WHERE LOWER(TRIM(profile_name)) = LOWER(?1) LIMIT 1",
                params![clean_name],
                |_| Ok(true),
            )
            .optional()
            .ok()
            .flatten()
            .unwrap_or(false);
        if dup_exists {
            return Err(format!("이미 동일한 이름의 프로필이 존재합니다: {clean_name}"));
        }
        let char_k = if !self.spec.rules.has_characters {
            self.spec.rules.default_character_key.as_str()
        } else if character_key.trim().is_empty() {
            self.spec.rules.default_character_key.as_str()
        } else {
            character_key.trim()
        };
        let lvl = level.clamp(1, 100);
        let tx = self
            .conn
            .transaction()
            .map_err(|e| format!("프로필 생성 트랜잭션 실패: {e}"))?;
        tx.execute("UPDATE HA_UserProfile SET is_active=0", [])
            .map_err(|e| format!("프로필 상태 갱신 실패: {e}"))?;
        tx.execute(
            "INSERT INTO HA_UserProfile(profile_name, character_key, character_level, active_build_id, is_active)
             VALUES(?1, ?2, ?3, '', 1)",
            params![clean_name, char_k, lvl],
        )
        .map_err(|e| format!("프로필 생성 실패: {e}"))?;
        let pid = tx.last_insert_rowid();
        tx.execute(
            "INSERT OR REPLACE INTO settings(k, v) VALUES('profile.active_id', ?1)",
            params![pid.to_string()],
        )
        .map_err(|e| format!("활성 프로필 저장 실패: {e}"))?;
        tx.commit()
            .map_err(|e| format!("프로필 생성 커밋 실패: {e}"))?;
        self.profile_epoch += 1;
        self.bump_revision();
        Ok(self.active_profile())
    }

    pub fn delete_profile(&mut self, profile_id: i64) -> Result<UserProfile, String> {
        let all = self.list_profiles();
        if all.len() <= 1 {
            return Err("최소 1개의 캐릭터 프로필은 유지해야 하므로 삭제할 수 없습니다.".into());
        }
        if !all.iter().any(|p| p.profile_id == profile_id) {
            return Err(format!("삭제할 프로필을 찾을 수 없습니다: {profile_id}"));
        }
        let was_active = self.active_profile().profile_id == profile_id;
        let next_active_id = all
            .iter()
            .find(|p| p.profile_id != profile_id)
            .map(|p| p.profile_id)
            .unwrap_or(1);

        let tx = self
            .conn
            .transaction()
            .map_err(|e| format!("프로필 삭제 트랜잭션 실패: {e}"))?;
        for sql in [
            "DELETE FROM HA_StashInventory WHERE profile_id=?1",
            "DELETE FROM HA_ProfilePreference WHERE profile_id=?1",
            "DELETE FROM HA_UserQuestProgress WHERE profile_id=?1",
            "DELETE FROM HA_UserObjectiveProgress WHERE profile_id=?1",
            "DELETE FROM HA_UserSkill WHERE profile_id=?1",
            "DELETE FROM HA_UserBuild WHERE profile_id=?1",
            "DELETE FROM HA_MapBookmark WHERE profile_id=?1",
            "DELETE FROM HA_professions WHERE profile_id=?1",
            "DELETE FROM HA_raids WHERE profile_id=?1",
            "DELETE FROM HA_InventoryChange WHERE profile_id=?1",
            "DELETE FROM HA_QuestChangeLog WHERE profile_id=?1",
            "DELETE FROM HA_AiActionLog WHERE profile_id=?1",
            "DELETE FROM HA_UserProfile WHERE profile_id=?1",
        ] {
            let _ = tx.execute(sql, params![profile_id]);
        }
        let pat1 = format!("%.p{profile_id}");
        let pat2 = format!("%.p{profile_id}.%");
        let _ = tx.execute(
            "DELETE FROM settings WHERE k LIKE ?1 OR k LIKE ?2",
            params![pat1, pat2],
        );
        if was_active {
            let _ = tx.execute("UPDATE HA_UserProfile SET is_active=0", []);
            let _ = tx.execute(
                "UPDATE HA_UserProfile SET is_active=1, updated_at=datetime('now') WHERE profile_id=?1",
                params![next_active_id],
            );
            let _ = tx.execute(
                "INSERT OR REPLACE INTO settings(k, v) VALUES('profile.active_id', ?1)",
                params![next_active_id.to_string()],
            );
        }
        tx.commit().map_err(|e| format!("프로필 삭제 커밋 실패: {e}"))?;

        if self.stash_sync_profile_id == profile_id {
            self.stash_sync_profile_id = 0;
            self.stash_sync_pages = 0;
            self.stash_sync_observed.clear();
            self.stitched_mirror_grids.clear();
            self.unknown_patch_cache.clear();
            self.mirror_board = json!({"enabled": self.mirror_enabled, "has_snapshot": false, "grids": []});
        }
        self.profile_epoch += 1;
        self.bump_revision();
        Ok(self.active_profile())
    }

    /// Compute passed predecessor quests using `HA_QuestPrerequisite` DAG so completed/active
    /// successor quests automatically suppress obsolete earlier main quests!
    fn compute_passed_predecessors(&self, quest_status: &HashMap<String, String>) -> HashSet<String> {
        let mut rev_edges: HashMap<String, Vec<String>> = HashMap::new();
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT quest_id, prereq_quest_id FROM HA_QuestPrerequisite")
        {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
            }) {
                for (q, pre) in rows.flatten() {
                    rev_edges.entry(q).or_default().push(pre);
                }
            }
        }
        let mut passed = HashSet::new();
        let mut stack: Vec<String> = quest_status
            .iter()
            .filter_map(|(qid, st)| {
                if matches!(
                    st.as_str(),
                    "in_progress" | "pinned" | "completed" | "ready_to_turn_in" | "satisfied"
                ) {
                    Some(qid.clone())
                } else {
                    None
                }
            })
            .collect();
        while let Some(cur) = stack.pop() {
            if let Some(pres) = rev_edges.get(&cur) {
                for p in pres {
                    if passed.insert(p.clone()) {
                        stack.push(p.clone());
                    }
                }
            }
        }
        passed
    }

    pub fn high_price_threshold(&self) -> i64 {
        let def = self.spec.recommendation.default_high_price;
        self.get_setting("hover.price.v1", &def.to_string())
            .parse::<i64>()
            .ok()
            .filter(|&v| v >= 1)
            .unwrap_or(def)
    }

    /// Load per-profile evaluation context once per request/batch (O(1) queries).
    pub(crate) fn load_eval_context(&self) -> EvalSharedContext {
        self.ensure_and_seed_professions_cosmetics();
        let prof = self.active_profile();
        let pid = prof.profile_id;
        let high_price = self.high_price_threshold();
        let protect_prof_mats = self.get_setting("overlay.protect_prof_mats.v1", "1") != "0";

        // 1. Stock map (`stash`, `bag`) + timestamps/sources + safe_pocket JSON + event-driven stash trust
        let mut stock_map: HashMap<(String, String), i64> = HashMap::new();
        let mut stash_updated_map: HashMap<String, String> = HashMap::new();
        let mut stash_source_map: HashMap<String, String> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT item_id, location, owned_qty, COALESCE(updated_at, ''), COALESCE(source, '')
             FROM HA_StashInventory WHERE profile_id=?1",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, i64>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, String>(4)?,
                ))
            }) {
                for (iid, loc, qty, upd, src) in rows.flatten() {
                    if loc == "stash" {
                        if !upd.is_empty() {
                            stash_updated_map.insert(iid.clone(), upd);
                        }
                        if !src.is_empty() {
                            stash_source_map.insert(iid.clone(), src);
                        }
                    }
                    stock_map.insert((iid, loc), qty);
                }
            }
        }
        let safe_json = self.get_setting(&format!("stash.safe_pocket.p{pid}.v1"), "{}");
        let mut safe_map: HashMap<String, i64> =
            serde_json::from_str(&safe_json).unwrap_or_default();
        let mut safe_updated_map: HashMap<String, String> = serde_json::from_str(
            &self.get_setting(&format!("safe_pocket.updated_at.p{pid}.v1"), "{}"),
        )
        .unwrap_or_default();
        let mut safe_source_map: HashMap<String, String> = serde_json::from_str(
            &self.get_setting(&format!("safe_pocket.source.p{pid}.v1"), "{}"),
        )
        .unwrap_or_default();
        let safe_sync_seq_map: HashMap<String, u64> = serde_json::from_str(
            &self.get_setting(&format!("safe_pocket.item_sync_seq.p{pid}.v1"), "{}"),
        )
        .unwrap_or_default();
        for ((iid, loc), &qty) in &stock_map {
            if loc == "safe_pocket" && !safe_map.contains_key(iid) {
                safe_map.insert(iid.clone(), qty);
                safe_source_map
                    .entry(iid.clone())
                    .or_insert_with(|| "legacy_table".into());
                safe_updated_map.entry(iid.clone()).or_default();
            }
        }
        let item_sync_seq_map: HashMap<String, u64> = serde_json::from_str(&self.get_setting(
            &format!("stash.item_sync_seq.p{pid}.v1"),
            "{}",
        ))
        .unwrap_or_default();
        let global_stale_floor: u64 = self
            .get_setting(&format!("stash.stale_floor.p{pid}.v1"), "0")
            .trim()
            .parse::<u64>()
            .unwrap_or(0);
        let item_stale_floor_map: HashMap<String, u64> = serde_json::from_str(&self.get_setting(
            &format!("stash.item_stale_floor.p{pid}.v1"),
            "{}",
        ))
        .unwrap_or_default();
        let latest_raid_seen: Option<String> = self
            .conn
            .query_row(
                "SELECT MAX(seen) FROM HA_raids WHERE profile_id=?1",
                params![pid],
                |r| r.get::<_, Option<String>>(0),
            )
            .ok()
            .flatten()
            .filter(|s| !s.trim().is_empty());

        let mut item_consumed_after_map: HashMap<String, String> = HashMap::new();
        let mut bump_consumed_ts = |iid: String, ts: String| {
            if iid.is_empty() || ts.is_empty() {
                return;
            }
            let entry = item_consumed_after_map.entry(iid).or_default();
            if ts > *entry {
                *entry = ts;
            }
        };
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT o.item_id, COALESCE(u.updated_at, '')
             FROM HA_UserObjectiveProgress u
             JOIN HA_QuestObjective o ON o.objective_id = u.objective_id
             WHERE u.profile_id=?1 AND COALESCE(u.submitted_qty, 0) > 0 AND o.item_id IS NOT NULL AND o.item_id != ''",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
            }) {
                for (iid, ts) in rows.flatten() {
                    bump_consumed_ts(iid, ts);
                }
            }
        }
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT r.item_id, COALESCE(s.updated_at, '')
             FROM HA_CosmeticRequirement r
             JOIN HA_CosmeticSchema s ON s.schema_id = r.schema_id
             WHERE s.status IN ('crafted', 'owned') AND r.item_id IS NOT NULL AND r.item_id != ''",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
            }) {
                for (iid, ts) in rows.flatten() {
                    bump_consumed_ts(iid, ts);
                }
            }
        }

        // 2. Preferences (`custom_target_qty`, `locked`, `recipe_known`)
        let mut pref_map: HashMap<String, (Option<i64>, bool, bool)> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT item_id, custom_target_qty, locked, recipe_known
             FROM HA_ProfilePreference WHERE profile_id=?1",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, Option<i64>>(1)?,
                    r.get::<_, i64>(2)? != 0,
                    r.get::<_, i64>(3)? != 0,
                ))
            }) {
                for (iid, tgt, lck, rec) in rows.flatten() {
                    pref_map.insert(iid, (tgt, lck, rec));
                }
            }
        }

        // 3. Quest progress & passed predecessors
        let mut quest_status: HashMap<String, String> = HashMap::new();
        let mut completed_quest_ts: HashMap<String, String> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT quest_id, status, COALESCE(updated_at, '') FROM HA_UserQuestProgress WHERE profile_id=?1",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                ))
            }) {
                for (qid, st, upd) in rows.flatten() {
                    if st == "completed" && !upd.is_empty() {
                        completed_quest_ts.insert(qid.clone(), upd);
                    }
                    quest_status.insert(qid, st);
                }
            }
        }
        if !completed_quest_ts.is_empty() {
            for item in &self.cached_items {
                if let Ok(tags) = serde_json::from_str::<Vec<String>>(&item.quests_raw) {
                    for raw_t in tags {
                        let (q_key, _) = parse_quest_tag_entry(&raw_t);
                        if let Some(ts) = completed_quest_ts.get(&q_key) {
                            bump_consumed_ts(item.id.clone(), ts.clone());
                        }
                    }
                }
            }
        }
        let passed_preds = self.compute_passed_predecessors(&quest_status);

        // Objective submitted/required overrides
        let mut obj_submitted: HashMap<(String, String), i64> = HashMap::new();
        let mut obj_required_map: HashMap<(String, String), i64> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT o.quest_id, o.item_id, COALESCE(u.submitted_qty, 0), COALESCE(u.required_qty, o.required_qty, 0)
             FROM HA_QuestObjective o
             LEFT JOIN HA_UserObjectiveProgress u
               ON u.profile_id=?1 AND u.objective_id=o.objective_id
             WHERE o.item_id IS NOT NULL AND o.item_id != ''",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, i64>(2)?,
                    r.get::<_, i64>(3)?,
                ))
            }) {
                for (qid, iid, sub, req) in rows.flatten() {
                    *obj_submitted.entry((qid.clone(), iid.clone())).or_insert(0) += sub.max(0);
                    if req > 0 {
                        *obj_required_map.entry((qid, iid)).or_insert(0) += req;
                    }
                }
            }
        }

        // 4. Best trader quotes
        let mut trader_map: HashMap<String, (String, i64)> = HashMap::new();
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT item_id, trader, price FROM HA_quotes ORDER BY price DESC")
        {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, i64>(2)?,
                ))
            }) {
                for (iid, tr, pr) in rows.flatten() {
                    trader_map.entry(iid).or_insert((tr, pr));
                }
            }
        }

        // 5. Declarative Profession ('직') & Cosmetic Skin ('스') evaluation from `bundle.profession_and_cosmetics` + SQLite
        let prof_obj = self
            .bundle
            .profession_and_cosmetics
            .get("professions")
            .and_then(Value::as_object);
        let rank_tiers = self
            .bundle
            .profession_and_cosmetics
            .get("rank_tiers")
            .and_then(Value::as_array);

        let resolve_prof_key = |raw_name: &str| -> Option<String> {
            let trimmed = raw_name.trim();
            if trimmed.is_empty() {
                return None;
            }
            let low = trimmed.to_lowercase();
            if let Some(pobj) = prof_obj {
                if pobj.contains_key(&low) {
                    return Some(low);
                }
                for (pk, pv) in pobj {
                    let n_en = pv.get("name_en").and_then(Value::as_str).unwrap_or("");
                    let n_ko = pv.get("name_ko").and_then(Value::as_str).unwrap_or("");
                    let s_ko = pv.get("short_ko").and_then(Value::as_str).unwrap_or("");
                    if n_en.eq_ignore_ascii_case(trimmed)
                        || (!s_ko.is_empty() && trimmed.contains(s_ko))
                        || (!n_ko.is_empty() && (n_ko.contains(trimmed) || trimmed.contains(n_ko)))
                    {
                        return Some(pk.clone());
                    }
                }
            }
            Some(low)
        };

        let mut equipped_profs: HashMap<String, i64> = HashMap::new();
        for (raw_p, raw_lv) in [
            (&prof.primary_profession, prof.primary_prof_level),
            (&prof.secondary_profession, prof.secondary_prof_level),
        ] {
            if let Some(pk) = resolve_prof_key(raw_p) {
                let entry = equipped_profs.entry(pk).or_insert(1);
                *entry = (*entry).max(raw_lv.max(1));
            }
        }
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT name, level FROM HA_professions WHERE profile_id=?1")
        {
            if let Ok(rows) = stmt.query_map(params![pid], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
            }) {
                for (nm, lv) in rows.flatten() {
                    if let Some(pk) = resolve_prof_key(&nm) {
                        let entry = equipped_profs.entry(pk).or_insert(1);
                        *entry = (*entry).max(lv.max(1));
                    }
                }
            }
        }

        let tier_info_for_level = |lv: i64| -> (i64, i64) {
            if let Some(rts) = rank_tiers {
                let mut cur_t = 1i64;
                let mut next_max_lv = 149i64;
                for rt in rts {
                    let t = rt.get("tier").and_then(Value::as_i64).unwrap_or(1);
                    let lo = rt.get("min_level").and_then(Value::as_i64).unwrap_or(1);
                    let hi = rt.get("max_level").and_then(Value::as_i64).unwrap_or(375);
                    if lv >= lo {
                        cur_t = t;
                        next_max_lv = hi;
                    }
                }
                for rt in rts {
                    let t = rt.get("tier").and_then(Value::as_i64).unwrap_or(1);
                    if t == cur_t + 1 {
                        next_max_lv = rt.get("max_level").and_then(Value::as_i64).unwrap_or(375);
                    }
                }
                return (cur_t, next_max_lv);
            }
            let t = ((lv.max(1) - 1) / 75 + 1).clamp(1, 5);
            (t, (t + 1) * 75)
        };

        // Build recipe prefix classifier from `professions` metadata (longest prefix first)
        let mut prof_recipe_prefixes: Vec<(String, String, String, Vec<String>)> = Vec::new();
        if let Some(pobj) = prof_obj {
            for (pk, pv) in pobj {
                let n_en = pv
                    .get("name_en")
                    .and_then(Value::as_str)
                    .unwrap_or(pk)
                    .to_lowercase();
                let s_ko = pv
                    .get("short_ko")
                    .and_then(Value::as_str)
                    .unwrap_or(pk)
                    .to_string();
                let n_ko = pv.get("name_ko").and_then(Value::as_str).unwrap_or("");
                let mut ko_prefs = Vec::new();
                if !s_ko.is_empty() {
                    ko_prefs.push(s_ko.clone());
                    ko_prefs.push(s_ko.replace(' ', ""));
                }
                if !n_ko.is_empty() {
                    let before_paren = n_ko.split('(').next().unwrap_or(n_ko).trim();
                    if !before_paren.is_empty() {
                        ko_prefs.push(before_paren.to_string());
                        ko_prefs.push(before_paren.replace(' ', ""));
                    }
                }
                prof_recipe_prefixes.push((pk.clone(), format!("{n_en} recipe"), s_ko, ko_prefs));
            }
        }
        prof_recipe_prefixes.sort_by(|a, b| b.1.len().cmp(&a.1.len()));

        let mut prof_material_notes: HashMap<String, String> = HashMap::new();
        for (eq_pk, &eq_lv) in &equipped_profs {
            let (cur_t, next_max_lv) = tier_info_for_level(eq_lv);
            let short_ko = prof_obj
                .and_then(|m| m.get(eq_pk))
                .and_then(|v| v.get("short_ko").or_else(|| v.get("name_ko")))
                .and_then(Value::as_str)
                .unwrap_or(eq_pk);
            if let Some(tiers_map) = prof_obj
                .and_then(|m| m.get(eq_pk))
                .and_then(|v| v.get("tiers"))
                .and_then(Value::as_object)
            {
                if let Some(mats) = tiers_map
                    .get(&cur_t.to_string())
                    .and_then(|v| v.get("materials"))
                    .and_then(Value::as_array)
                {
                    for m in mats.iter().filter_map(Value::as_str) {
                        prof_material_notes
                            .insert(m.to_string(), format!("{short_ko} 현재 티어 재료"));
                    }
                }
                if let Some(mats) = tiers_map
                    .get(&(cur_t + 1).to_string())
                    .and_then(|v| v.get("materials"))
                    .and_then(Value::as_array)
                {
                    for m in mats.iter().filter_map(Value::as_str) {
                        prof_material_notes
                            .entry(m.to_string())
                            .or_insert_with(|| format!("{short_ko} 다음 티어 재료"));
                    }
                }
            }
            if let Some(seed_recs) = self
                .bundle
                .profession_and_cosmetics
                .get("seed_recipes")
                .and_then(Value::as_array)
            {
                for rec in seed_recs {
                    if rec.get("profession").and_then(Value::as_str) != Some(eq_pk.as_str()) {
                        continue;
                    }
                    let min_lv = rec.get("min_skill_level").and_then(Value::as_i64).unwrap_or(1);
                    if min_lv > next_max_lv {
                        continue;
                    }
                    if let Some(ings) = rec.get("ingredients").and_then(Value::as_array) {
                        for ing in ings {
                            if let Some(iid) = ing.get("item_id").and_then(Value::as_str) {
                                prof_material_notes
                                    .entry(iid.to_string())
                                    .or_insert_with(|| format!("{short_ko} 제작 재료"));
                            }
                        }
                    }
                }
            }
        }
        if !equipped_profs.is_empty() {
            if let Ok(mut stmt) = self.conn.prepare(
                "SELECT LOWER(c.profession), r.item_id
                 FROM HA_CraftingRequirement r
                 JOIN HA_CraftingRecipe c ON c.recipe_key = r.recipe_key",
            ) {
                if let Ok(rows) = stmt.query_map([], |r| {
                    Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
                }) {
                    for (p_low, iid) in rows.flatten() {
                        if equipped_profs.contains_key(&p_low) {
                            let short_ko = prof_obj
                                .and_then(|m| m.get(&p_low))
                                .and_then(|v| v.get("short_ko"))
                                .and_then(Value::as_str)
                                .unwrap_or(&p_low);
                            prof_material_notes
                                .entry(iid)
                                .or_insert_with(|| format!("{short_ko} 샤토 제작 재료"));
                        }
                    }
                }
            }
        }

        // Cosmetic requirements: SQLite `HA_CosmeticSchema` (`discovered` + `locked_level`) + seed fallback
        let mut db_schema_status: HashMap<String, String> = HashMap::new();
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT schema_id, status FROM HA_CosmeticSchema")
        {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
            }) {
                for (sid, st) in rows.flatten() {
                    db_schema_status.insert(sid, st);
                }
            }
        }
        let mut cosmetic_need: HashMap<String, (i64, String)> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT r.item_id, MAX(0, COALESCE(r.required_qty, 1) - COALESCE(r.submitted_qty, 0)), s.name_ko
             FROM HA_CosmeticRequirement r
             JOIN HA_CosmeticSchema s ON s.schema_id = r.schema_id
             WHERE s.status IN ('discovered', 'locked_level', 'unlocked', 'in_progress')
               AND (s.character_key IN ('all', '') OR LOWER(s.character_key) = LOWER(?1))",
        ) {
            if let Ok(rows) = stmt.query_map(params![prof.character_key], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, i64>(1)?,
                    r.get::<_, String>(2)?,
                ))
            }) {
                for (iid, rem, sname) in rows.flatten() {
                    if rem > 0 {
                        let entry = cosmetic_need
                            .entry(iid)
                            .or_insert_with(|| (0, format!("외형 '{sname}' 재료")));
                        entry.0 += rem;
                    }
                }
            }
        }
        if let Some(seed_cos) = self
            .bundle
            .profession_and_cosmetics
            .get("seed_cosmetics")
            .and_then(Value::as_array)
        {
            for sc in seed_cos {
                let Some(sid) = sc.get("schema_id").and_then(Value::as_str) else {
                    continue;
                };
                if db_schema_status.contains_key(sid) {
                    continue; // Already governed by SQLite row
                }
                let st = sc.get("status").and_then(Value::as_str).unwrap_or("discovered");
                if !matches!(st, "discovered" | "locked_level") {
                    continue;
                }
                let ck = sc.get("character_key").and_then(Value::as_str).unwrap_or("all");
                if !ck.is_empty() && ck != "all" && !ck.eq_ignore_ascii_case(&prof.character_key) {
                    continue;
                }
                let sname = sc.get("name_ko").and_then(Value::as_str).unwrap_or(sid);
                if let Some(ings) = sc.get("ingredients").and_then(Value::as_array) {
                    for ing in ings {
                        if let Some(iid) = ing.get("item_id").and_then(Value::as_str) {
                            let rq = ing.get("required_qty").and_then(Value::as_i64).unwrap_or(1).max(1);
                            let entry = cosmetic_need
                                .entry(iid.to_string())
                                .or_insert_with(|| (0, format!("외형 '{sname}' 재료")));
                            entry.0 += rq;
                        }
                    }
                }
            }
        }

        EvalSharedContext {
            stock_map,
            stash_updated_map,
            stash_source_map,
            item_sync_seq_map,
            global_stale_floor,
            item_stale_floor_map,
            latest_raid_seen,
            item_consumed_after_map,
            safe_map,
            safe_updated_map,
            safe_source_map,
            safe_sync_seq_map,
            pref_map,
            quest_status,
            passed_preds,
            obj_submitted,
            obj_required_map,
            trader_map,
            equipped_profs,
            prof_recipe_prefixes,
            prof_material_notes,
            cosmetic_need,
            protect_prof_mats,
            high_price,
        }
    }

    fn is_trusted_explicit_sync_source(src: &str) -> bool {
        matches!(
            src.trim().to_ascii_lowercase().as_str(),
            "manual_native"
                | "native_f4_scan"
                | "triage_deposit"
                | "raid_settle"
                | "safe_pocket_return"
                | "backup_restore"
        )
    }

    fn compute_item_stash_confidence(
        item_id: &str,
        stash_qty: Option<i64>,
        ctx: &EvalSharedContext,
    ) -> (StockConfidence, Option<String>) {
        if stash_qty.is_none() {
            return (StockConfidence::Unscanned, None);
        }
        let last_sync_at = ctx
            .stash_updated_map
            .get(item_id)
            .cloned()
            .filter(|s| !s.trim().is_empty());
        let src = ctx.stash_source_map.get(item_id).map(String::as_str).unwrap_or("");
        let item_seq = ctx.item_sync_seq_map.get(item_id).copied().unwrap_or(0);
        // `[P1]` / `T30`: Legacy or unverified DB rows lacking sync timestamp, explicit trusted source,
        // or sync sequence (`item_seq == 0`) MUST NOT be automatically classified as `TrustedRecentSync`!
        if last_sync_at.is_none()
            || !Self::is_trusted_explicit_sync_source(src)
            || item_seq == 0
        {
            return (StockConfidence::StaleSyncRecord, last_sync_at);
        }
        let item_floor = ctx
            .item_stale_floor_map
            .get(item_id)
            .copied()
            .unwrap_or(0)
            .max(ctx.global_stale_floor);
        if item_seq < item_floor {
            return (StockConfidence::StaleSyncRecord, last_sync_at);
        }
        if let Some(ref upd) = last_sync_at {
            if let Some(ref raid_ts) = ctx.latest_raid_seen {
                if upd < raid_ts {
                    return (StockConfidence::StaleSyncRecord, last_sync_at);
                }
            }
            if let Some(consumed_ts) = ctx.item_consumed_after_map.get(item_id) {
                if upd < consumed_ts {
                    return (StockConfidence::StaleSyncRecord, last_sync_at);
                }
            }
        }
        (StockConfidence::TrustedRecentSync, last_sync_at)
    }

    fn compute_item_safe_pocket_confidence(
        item_id: &str,
        safe_qty: Option<i64>,
        ctx: &EvalSharedContext,
    ) -> (StockConfidence, Option<String>) {
        if safe_qty.is_none() {
            return (StockConfidence::Unscanned, None);
        }
        let last_sync_at = ctx
            .safe_updated_map
            .get(item_id)
            .cloned()
            .filter(|s| !s.trim().is_empty());
        let src = ctx.safe_source_map.get(item_id).map(String::as_str).unwrap_or("");
        let item_seq = ctx.safe_sync_seq_map.get(item_id).copied().unwrap_or(0);
        // `[P0]` / `T26`: Apply the exact same trust verification rules to DB safe-pocket records as stash!
        if last_sync_at.is_none()
            || !Self::is_trusted_explicit_sync_source(src)
            || item_seq == 0
        {
            return (StockConfidence::StaleSyncRecord, last_sync_at);
        }
        let item_floor = ctx
            .item_stale_floor_map
            .get(item_id)
            .copied()
            .unwrap_or(0)
            .max(ctx.global_stale_floor);
        if item_seq < item_floor {
            return (StockConfidence::StaleSyncRecord, last_sync_at);
        }
        if let Some(ref upd) = last_sync_at {
            if let Some(ref raid_ts) = ctx.latest_raid_seen {
                if upd < raid_ts {
                    return (StockConfidence::StaleSyncRecord, last_sync_at);
                }
            }
            if let Some(consumed_ts) = ctx.item_consumed_after_map.get(item_id) {
                if upd < consumed_ts {
                    return (StockConfidence::StaleSyncRecord, last_sync_at);
                }
            }
        }
        (StockConfidence::TrustedRecentSync, last_sync_at)
    }

    pub(crate) fn evaluate_single_item_with_ctx(
        &self,
        item: &CatalogItem,
        ctx: &EvalSharedContext,
    ) -> ItemEvaluation {
        self.evaluate_single_item_with_ctx_ex(item, ctx, None, None, EvaluationMode::TownComprehensive)
    }

    pub(crate) fn evaluate_single_item_with_ctx_ex(
        &self,
        item: &CatalogItem,
        ctx: &EvalSharedContext,
        live_bag: Option<&HashMap<String, (i64, bool)>>,
        live_safe_pocket: Option<&LiveSafePocketObservation>,
        mode: EvaluationMode,
    ) -> ItemEvaluation {
        let stash_qty = ctx.stock_map.get(&(item.id.clone(), "stash".into())).copied();
        let (stash_confidence, last_stash_sync_at) =
            Self::compute_item_stash_confidence(&item.id, stash_qty, ctx);
        // `[P0-1.1]` When `live_bag` is present, it REPLACES DB `bag` (`0` double-counting!).
        let (bag_qty, bag_confidence) = if let Some(lb_map) = live_bag {
            match lb_map.get(&item.id).copied() {
                Some((q, true)) => (Some(q.max(0)), StockConfidence::QuantityUncertain),
                Some((q, false)) => (Some(q.max(0)), StockConfidence::LiveRecognized),
                None => (Some(0), StockConfidence::LiveRecognized),
            }
        } else {
            let db_bag = ctx.stock_map.get(&(item.id.clone(), "bag".into())).copied();
            let conf = if db_bag.is_some() {
                StockConfidence::TrustedRecentSync
            } else {
                StockConfidence::Unscanned
            };
            (db_bag, conf)
        };
        // `[P0]` Safe pocket confidence: distinguishes live confirmed `0`, live `QuantityUncertain`,
        // live `ItemUnidentified`, `Unscanned` (`None`), `StaleSyncRecord`, and `TrustedRecentSync`!
        let (safe_p, safe_pocket_confidence) = if let Some(sp_obs) = live_safe_pocket {
            match sp_obs.totals.get(&item.id).copied() {
                Some((q, true)) => (q.max(1), StockConfidence::QuantityUncertain),
                Some((q, false)) => (q.max(0), StockConfidence::LiveRecognized),
                None if sp_obs.has_unidentified_slot => (0, StockConfidence::ItemUnidentified),
                None => (0, StockConfidence::LiveRecognized),
            }
        } else {
            let db_sp = ctx.safe_map.get(&item.id).copied();
            let (mut sp_conf, _) = Self::compute_item_safe_pocket_confidence(&item.id, db_sp, ctx);
            // `[P0]` / `T26`: Unlike town stash (which stays locked in town during a raid), safe pocket is carried
            // on the player's body and can be emptied mid-raid. When `mode == RaidLiveBagFirst` and `live_safe_pocket`
            // is `None` (live safe-pocket recognition failed or is unavailable), a DB safe-pocket record MUST NEVER
            // remain `TrustedRecentSync` to suppress acquire recommendations or unlock disposal!
            if mode == EvaluationMode::RaidLiveBagFirst
                && sp_conf == StockConfidence::TrustedRecentSync
            {
                sp_conf = StockConfidence::StaleSyncRecord;
            }
            (db_sp.unwrap_or(0).max(0), sp_conf)
        };
        let (personal_target, locked, recipe_known) =
            ctx.pref_map.get(&item.id).copied().unwrap_or((None, false, false));

        let mut active_quests = Vec::new();
        let mut future_quests = Vec::new();
        let mut has_unknown_active_req = false;
        if let Ok(tags) = serde_json::from_str::<Vec<String>>(&item.quests_raw) {
            for raw_t in tags {
                let (q_key, explicit_req) = parse_quest_tag_entry(&raw_t);
                if q_key.is_empty() {
                    continue;
                }
                let st = ctx
                    .quest_status
                    .get(&q_key)
                    .map(String::as_str)
                    .unwrap_or("reference_candidate");
                if matches!(st, "completed" | "excluded") {
                    continue;
                }
                let sub = ctx
                    .obj_submitted
                    .get(&(q_key.clone(), item.id.clone()))
                    .copied()
                    .unwrap_or(0);
                let resolved_req = explicit_req.or_else(|| {
                    ctx.obj_required_map
                        .get(&(q_key.clone(), item.id.clone()))
                        .copied()
                        .filter(|&v| v > 0)
                });
                if matches!(st, "in_progress" | "pinned" | "ready_to_turn_in" | "satisfied") {
                    if let Some(req_qty) = resolved_req {
                        let rem = (req_qty - sub).max(0);
                        active_quests.push(QuestNeedDetail {
                            quest_id: q_key.clone(),
                            title_ko: q_key,
                            status: st.to_string(),
                            required_qty: req_qty,
                            submitted_qty: sub,
                            remaining_need: rem,
                        });
                    } else {
                        // `[P0-2.4]` Active quest exists, but exact required count is unknown:
                        // keep quest importance & disposal protection WITHOUT printing a fake `+1` deficit!
                        has_unknown_active_req = true;
                        active_quests.push(QuestNeedDetail {
                            quest_id: q_key.clone(),
                            title_ko: q_key,
                            status: st.to_string(),
                            required_qty: 0,
                            submitted_qty: sub,
                            remaining_need: 0,
                        });
                    }
                } else if q_key.starts_with("[메인]") && !ctx.passed_preds.contains(&q_key) {
                    let req_qty = resolved_req.unwrap_or(1);
                    let rem = (req_qty - sub).max(0);
                    if rem > 0 {
                        future_quests.push((q_key, rem));
                    }
                }
            }
        }

        let mut item_prof_need = ctx.prof_material_notes.contains_key(&item.id);
        let mut item_prof_note = ctx
            .prof_material_notes
            .get(&item.id)
            .cloned()
            .unwrap_or_default();
        let mut is_cosmetic_blueprint = false;
        if item.category.eq_ignore_ascii_case("Recipes")
            || item.ko.contains("제작법")
            || item.ko.contains("도안")
        {
            let en_low = item.en.trim().to_lowercase();
            let ko_clean = item.ko.trim();
            let mut matched_recipe_prof: Option<(&str, &str)> = None;
            for (pk, en_pref, s_ko, ko_prefs) in &ctx.prof_recipe_prefixes {
                if en_low.starts_with(en_pref.as_str())
                    || ((ko_clean.contains("제작법") || ko_clean.contains("도안"))
                        && ko_prefs.iter().any(|kp| ko_clean.starts_with(kp.as_str())))
                {
                    matched_recipe_prof = Some((pk.as_str(), s_ko.as_str()));
                    break;
                }
            }
            if let Some((owner_pk, s_ko)) = matched_recipe_prof {
                if ctx.equipped_profs.contains_key(owner_pk) && !recipe_known {
                    item_prof_need = true;
                    item_prof_note = format!("{s_ko} 미습득 제작법");
                }
            } else if item.category.eq_ignore_ascii_case("Recipes") && !recipe_known {
                is_cosmetic_blueprint = true;
            }
        }

        let (cos_qty, mut cos_note) = ctx
            .cosmetic_need
            .get(&item.id)
            .cloned()
            .unwrap_or_else(|| (0, String::new()));
        if cos_note.is_empty() && is_cosmetic_blueprint {
            cos_note = "미습득 외형(스킨) 도안".to_string();
        }

        evaluate_item_with_trust(
            EvalInput {
                item_id: &item.id,
                name_ko: if item.ko.is_empty() { &item.en } else { &item.ko },
                category: &item.category,
                base_price: item.price,
                best_trader_price: ctx.trader_map.get(&item.id).cloned(),
                stash_qty,
                bag_qty,
                safe_pocket_qty: safe_p,
                locked,
                personal_target,
                recipe_known,
                active_quests,
                active_unknown: has_unknown_active_req,
                future_quests,
                cosmetic_need_qty: cos_qty,
                cosmetic_blueprint: is_cosmetic_blueprint,
                cosmetic_note: cos_note,
                profession_need: item_prof_need,
                profession_note: item_prof_note,
                protect_prof_mats: ctx.protect_prof_mats,
                high_price: ctx.high_price,
            },
            StockTrustContext {
                mode,
                stash_confidence,
                bag_confidence,
                safe_pocket_confidence,
                last_stash_sync_at,
            },
        )
    }

    fn next_stash_event_clock(&self, pid: i64) -> u64 {
        let key = format!("stash.event_clock.p{pid}.v1");
        let cur: u64 = self
            .get_setting(&key, "0")
            .trim()
            .parse::<u64>()
            .unwrap_or(0);
        let next = cur.saturating_add(1);
        let _ = self.conn.execute(
            "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
            params![key, next.to_string()],
        );
        next
    }

    pub(crate) fn record_stash_items_synced(&self, pid: i64, item_ids: &[String]) {
        if item_ids.is_empty() {
            return;
        }
        let seq = self.next_stash_event_clock(pid);
        let key = format!("stash.item_sync_seq.p{pid}.v1");
        let mut map: HashMap<String, u64> =
            serde_json::from_str(&self.get_setting(&key, "{}")).unwrap_or_default();
        for iid in item_ids {
            if !iid.is_empty() {
                map.insert(iid.clone(), seq);
            }
        }
        if let Ok(ser) = serde_json::to_string(&map) {
            let _ = self.conn.execute(
                "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                params![key, ser],
            );
        }
    }

    pub(crate) fn remove_stash_item_sync_seq(&self, pid: i64, item_id: &str) {
        let key = format!("stash.item_sync_seq.p{pid}.v1");
        let mut map: HashMap<String, u64> =
            serde_json::from_str(&self.get_setting(&key, "{}")).unwrap_or_default();
        if map.remove(item_id).is_some() {
            if let Ok(ser) = serde_json::to_string(&map) {
                let _ = self.conn.execute(
                    "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                    params![key, ser],
                );
            }
        }
    }

    fn now_utc_sqlite(&self) -> String {
        self.conn
            .query_row("SELECT datetime('now')", [], |r| r.get::<_, String>(0))
            .unwrap_or_else(|_| "1970-01-01 00:00:00".into())
    }

    pub(crate) fn record_safe_pocket_items_synced(
        &self,
        pid: i64,
        item_ids: &[String],
        source: &str,
    ) {
        if item_ids.is_empty() {
            return;
        }
        let seq = self.next_stash_event_clock(pid);
        let now_ts = self.now_utc_sqlite();
        let seq_key = format!("safe_pocket.item_sync_seq.p{pid}.v1");
        let upd_key = format!("safe_pocket.updated_at.p{pid}.v1");
        let src_key = format!("safe_pocket.source.p{pid}.v1");
        let mut seq_map: HashMap<String, u64> =
            serde_json::from_str(&self.get_setting(&seq_key, "{}")).unwrap_or_default();
        let mut upd_map: HashMap<String, String> =
            serde_json::from_str(&self.get_setting(&upd_key, "{}")).unwrap_or_default();
        let mut src_map: HashMap<String, String> =
            serde_json::from_str(&self.get_setting(&src_key, "{}")).unwrap_or_default();
        for iid in item_ids {
            if !iid.is_empty() {
                seq_map.insert(iid.clone(), seq);
                upd_map.insert(iid.clone(), now_ts.clone());
                src_map.insert(iid.clone(), source.to_string());
            }
        }
        for (k, v_res) in [
            (seq_key, serde_json::to_string(&seq_map)),
            (upd_key, serde_json::to_string(&upd_map)),
            (src_key, serde_json::to_string(&src_map)),
        ] {
            if let Ok(ser) = v_res {
                let _ = self.conn.execute(
                    "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                    params![k, ser],
                );
            }
        }
    }

    pub(crate) fn remove_safe_pocket_item_sync_meta(&self, pid: i64, item_id: &str) {
        let seq_key = format!("safe_pocket.item_sync_seq.p{pid}.v1");
        let upd_key = format!("safe_pocket.updated_at.p{pid}.v1");
        let src_key = format!("safe_pocket.source.p{pid}.v1");
        let mut seq_map: HashMap<String, u64> =
            serde_json::from_str(&self.get_setting(&seq_key, "{}")).unwrap_or_default();
        let mut upd_map: HashMap<String, String> =
            serde_json::from_str(&self.get_setting(&upd_key, "{}")).unwrap_or_default();
        let mut src_map: HashMap<String, String> =
            serde_json::from_str(&self.get_setting(&src_key, "{}")).unwrap_or_default();
        let changed = seq_map.remove(item_id).is_some()
            | upd_map.remove(item_id).is_some()
            | src_map.remove(item_id).is_some();
        if changed {
            for (k, v_res) in [
                (seq_key, serde_json::to_string(&seq_map)),
                (upd_key, serde_json::to_string(&upd_map)),
                (src_key, serde_json::to_string(&src_map)),
            ] {
                if let Ok(ser) = v_res {
                    let _ = self.conn.execute(
                        "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                        params![k, ser],
                    );
                }
            }
        }
    }

    /// Event-driven profile-wide stash confidence transition (`[P0-1.2]`):
    /// Marks pre-event stash records as `StaleSyncRecord` after raid transitions, shop transactions,
    /// or unverified session gaps without deleting or zeroing the user's `HA_StashInventory` rows!
    pub fn mark_stash_stale_after_event(&self, reason: &str) -> u64 {
        let pid = self.active_profile().profile_id;
        let seq = self.next_stash_event_clock(pid);
        let _ = self.conn.execute(
            "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
            params![format!("stash.stale_floor.p{pid}.v1"), seq.to_string()],
        );
        let _ = self.conn.execute(
            "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
            params![format!("stash.invalidation_reason.p{pid}.v1"), reason.trim()],
        );
        self.bump_revision();
        seq
    }

    /// Event-driven item-specific stash confidence transition (`[P0-1.2]`):
    /// Marks specific consumed items' prior stash sync records as `StaleSyncRecord` after quest
    /// completions, objective submissions, or cosmetic/recipe crafting.
    pub fn mark_items_stash_stale(&self, item_ids: &[String], reason: &str) -> u64 {
        if item_ids.is_empty() {
            return 0;
        }
        let pid = self.active_profile().profile_id;
        let seq = self.next_stash_event_clock(pid);
        let key = format!("stash.item_stale_floor.p{pid}.v1");
        let mut map: HashMap<String, u64> =
            serde_json::from_str(&self.get_setting(&key, "{}")).unwrap_or_default();
        for iid in item_ids {
            if !iid.trim().is_empty() {
                map.insert(iid.trim().to_string(), seq);
            }
        }
        if let Ok(ser) = serde_json::to_string(&map) {
            let _ = self.conn.execute(
                "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                params![key, ser],
            );
        }
        let _ = self.conn.execute(
            "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
            params![format!("stash.invalidation_reason.p{pid}.v1"), reason.trim()],
        );
        self.bump_revision();
        seq
    }

    pub fn mark_quest_items_stash_stale(&self, quest_id: &str, reason: &str) {
        let qk = quest_id.trim();
        if qk.is_empty() {
            return;
        }
        let mut affected: Vec<String> = Vec::new();
        for it in &self.cached_items {
            if let Ok(tags) = serde_json::from_str::<Vec<String>>(&it.quests_raw) {
                for rt in tags {
                    let (tq, _) = parse_quest_tag_entry(&rt);
                    if tq == qk {
                        affected.push(it.id.clone());
                        break;
                    }
                }
            }
        }
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT DISTINCT item_id FROM HA_QuestObjective WHERE quest_id=?1 AND item_id IS NOT NULL AND item_id != ''",
        ) {
            if let Ok(rows) = stmt.query_map(params![qk], |r| r.get::<_, String>(0)) {
                for iid in rows.flatten() {
                    if !affected.contains(&iid) {
                        affected.push(iid);
                    }
                }
            }
        }
        if !affected.is_empty() {
            self.mark_items_stash_stale(&affected, reason);
        }
    }

    pub fn mark_cosmetic_items_stash_stale(&self, schema_id: &str, reason: &str) {
        let sid = schema_id.trim();
        if sid.is_empty() {
            return;
        }
        let mut affected: Vec<String> = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT DISTINCT item_id FROM HA_CosmeticRequirement WHERE schema_id=?1 AND item_id IS NOT NULL AND item_id != ''",
        ) {
            if let Ok(rows) = stmt.query_map(params![sid], |r| r.get::<_, String>(0)) {
                for iid in rows.flatten() {
                    affected.push(iid);
                }
            }
        }
        if let Some(seed_cos) = self
            .bundle
            .profession_and_cosmetics
            .get("seed_cosmetics")
            .and_then(Value::as_array)
        {
            for sc in seed_cos {
                if sc.get("schema_id").and_then(Value::as_str) == Some(sid) {
                    if let Some(ings) = sc.get("ingredients").and_then(Value::as_array) {
                        for ing in ings {
                            if let Some(iid) = ing.get("item_id").and_then(Value::as_str) {
                                let s = iid.to_string();
                                if !affected.contains(&s) {
                                    affected.push(s);
                                }
                            }
                        }
                    }
                }
            }
        }
        if !affected.is_empty() {
            self.mark_items_stash_stale(&affected, reason);
        }
    }

    /// Live-Bag-First bulk evaluation (`[P0-1]`):
    /// - When `live_bag` is `Some`, replaces stale DB `bag` rows completely (`0` double-counting, `T04`).
    /// - When `live_safe_pocket` is `Some`, replaces DB `safe_pocket` (`0` bag/safe-pocket overlap).
    /// - When `in_town_stash == false` (`RaidLiveBagFirst`), only `TrustedRecentSync` stash counts toward
    ///   satisfying shortages or unlocking surplus (`T01`, `T02`, `T03`, `T07`).
    pub fn evaluate_all_items_with_live_bag(
        &self,
        live_bag: Option<&HashMap<String, (i64, bool)>>,
        live_safe_pocket: Option<&LiveSafePocketObservation>,
        in_town_stash: bool,
    ) -> HashMap<String, ItemEvaluation> {
        let ctx = self.load_eval_context();
        let mode = if in_town_stash {
            EvaluationMode::TownComprehensive
        } else {
            EvaluationMode::RaidLiveBagFirst
        };
        let mut out = HashMap::with_capacity(self.cached_items.len());
        for item in &self.cached_items {
            let ev = self.evaluate_single_item_with_ctx_ex(
                item,
                &ctx,
                live_bag,
                live_safe_pocket,
                mode,
            );
            out.insert(item.id.clone(), ev);
        }
        out
    }

    /// Fast bulk evaluation map (`item_id -> ItemEvaluation`) for town / dashboard views.
    pub fn evaluate_all_items(&self) -> HashMap<String, ItemEvaluation> {
        self.evaluate_all_items_with_live_bag(None, None, true)
    }

    pub fn current_db_revision(&self) -> String {
        let pid = self.active_profile().profile_id;
        format!(
            "p{}:dv{}:ep{}:m{}",
            pid,
            self.last_data_version,
            self.profile_epoch,
            self.mutation_count()
        )
    }

    pub fn validate_mutation_context(&self, body: &Value) -> Result<i64, ApiMutationError> {
        if let Some(exp_gid) = body
            .get("expected_game_id")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            if !exp_gid.eq_ignore_ascii_case(&self.spec.game_id) {
                return Err(ApiMutationError::Conflict(format!(
                    "활성 게임이 변경되었습니다 (요청: '{exp_gid}', 현재: '{}').",
                    self.spec.game_id
                )));
            }
        }
        let active_pid = self.active_profile().profile_id;
        if let Some(exp_pid) = parse_expected_profile_id(body)? {
            if exp_pid != active_pid {
                return Err(ApiMutationError::Conflict(format!(
                    "활성 프로필이 전환되었습니다 (요청 프로필 #{exp_pid}, 현재 활성 #{active_pid})."
                )));
            }
        }
        if let Some(exp_rev) = body
            .get("expected_revision")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            let cur_rev = self.current_db_revision();
            if exp_rev != cur_rev {
                return Err(ApiMutationError::Conflict(format!(
                    "기준 상태 버전이 변경되었습니다 (요청: '{exp_rev}', 현재: '{cur_rev}'). 최신 상태를 새로고침하세요."
                )));
            }
        }
        Ok(active_pid)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn update_item_stock_and_pref_checked(
        &mut self,
        expected_profile_id: Option<i64>,
        expected_game_id: Option<&str>,
        item_id: &str,
        stash: Option<Option<i64>>,
        bag: Option<Option<i64>>,
        safe_pocket: Option<Option<i64>>,
        locked: Option<bool>,
        personal_target: Option<Option<i64>>,
        recipe_known: Option<bool>,
    ) -> Result<(), ApiMutationError> {
        if let Some(exp_gid) = expected_game_id.map(str::trim).filter(|s| !s.is_empty()) {
            if !exp_gid.eq_ignore_ascii_case(&self.spec.game_id) {
                return Err(ApiMutationError::Conflict(format!(
                    "활성 게임 불일치 (요청: '{exp_gid}', 현재: '{}')",
                    self.spec.game_id
                )));
            }
        }
        let pid = self.active_profile().profile_id;
        if let Some(exp_pid) = expected_profile_id {
            if exp_pid != pid {
                return Err(ApiMutationError::Conflict(format!(
                    "활성 프로필이 전환되어 이전 프로필(#{exp_pid}) 변경이 차단되었습니다 (현재 #{pid})."
                )));
            }
        }

        let iid = item_id.trim();
        if iid.is_empty() {
            return Err(ApiMutationError::BadRequest("item_id가 비어 있습니다.".into()));
        }
        self.sync_if_external_changed();
        if !self.item_by_id.contains_key(iid) {
            return Err(ApiMutationError::NotFound(format!(
                "등록되지 않은 아이템 ID입니다: {iid}"
            )));
        }

        // Pre-validate EVERY numeric input BEFORE starting any DB write!
        for (label, opt_v) in [
            ("창고", stash),
            ("가방", bag),
            ("안전 포켓", safe_pocket),
            ("개인 목표", personal_target),
        ] {
            if let Some(Some(q)) = opt_v {
                if q < 0 {
                    return Err(ApiMutationError::BadRequest(format!(
                        "{label} 수량은 0 이상이어야 합니다 ({q})."
                    )));
                }
            }
        }

        let tx = self
            .conn
            .transaction()
            .map_err(|e| ApiMutationError::Internal(format!("트랜잭션 시작 실패: {e}")))?;

        for (loc, opt_v) in [("stash", stash), ("bag", bag)] {
            if let Some(val) = opt_v {
                match val {
                    Some(q) => {
                        tx.execute(
                            "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                             VALUES(?1, ?2, ?3, ?4, 'manual_native', datetime('now'))",
                            params![pid, iid, loc, q],
                        )
                        .map_err(|e| ApiMutationError::Internal(format!("{loc} 재고 저장 실패: {e}")))?;
                    }
                    None => {
                        tx.execute(
                            "DELETE FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location=?3",
                            params![pid, iid, loc],
                        )
                        .map_err(|e| ApiMutationError::Internal(format!("{loc} 재고 초기화 실패: {e}")))?;
                    }
                }
            }
        }

        if let Some(sp_opt) = safe_pocket {
            let key = format!("stash.safe_pocket.p{pid}.v1");
            let cur_json: String = tx
                .query_row("SELECT v FROM settings WHERE k=?1", params![key], |r| r.get(0))
                .optional()
                .map_err(|e| ApiMutationError::Internal(format!("안전 포켓 조회 실패: {e}")))?
                .unwrap_or_else(|| "{}".into());
            let mut map: HashMap<String, i64> = serde_json::from_str(&cur_json).unwrap_or_default();
            match sp_opt {
                Some(sp) => {
                    map.insert(iid.to_string(), sp.max(0));
                }
                None => {
                    map.remove(iid);
                }
            }
            let serialized = serde_json::to_string(&map)
                .map_err(|e| ApiMutationError::Internal(format!("안전 포켓 직렬화 실패: {e}")))?;
            tx.execute(
                "INSERT OR REPLACE INTO settings(k, v) VALUES(?1, ?2)",
                params![key, serialized],
            )
            .map_err(|e| ApiMutationError::Internal(format!("안전 포켓 저장 실패: {e}")))?;
        }

        if locked.is_some() || personal_target.is_some() || recipe_known.is_some() {
            let cur: (Option<i64>, i64, i64) = tx
                .query_row(
                    "SELECT custom_target_qty, locked, recipe_known
                     FROM HA_ProfilePreference WHERE profile_id=?1 AND item_id=?2",
                    params![pid, iid],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
                )
                .optional()
                .map_err(|e| ApiMutationError::Internal(format!("개인 설정 조회 실패: {e}")))?
                .unwrap_or((None, 0, 0));
            let next_tgt = personal_target.unwrap_or(cur.0);
            let next_lck = locked.map(i64::from).unwrap_or(cur.1);
            let next_rec = recipe_known.map(i64::from).unwrap_or(cur.2);
            tx.execute(
                "INSERT OR REPLACE INTO HA_ProfilePreference(profile_id, item_id, custom_target_qty, locked, recipe_known, updated_at)
                 VALUES(?1, ?2, ?3, ?4, ?5, datetime('now'))",
                params![pid, iid, next_tgt, next_lck, next_rec],
            )
            .map_err(|e| ApiMutationError::Internal(format!("개인 설정 저장 실패: {e}")))?;
        }

        tx.commit()
            .map_err(|e| ApiMutationError::Internal(format!("트랜잭션 커밋 실패: {e}")))?;
        if let Some(st_opt) = stash {
            match st_opt {
                Some(_) => self.record_stash_items_synced(pid, &[iid.to_string()]),
                None => self.remove_stash_item_sync_seq(pid, iid),
            }
        }
        if let Some(sp_opt) = safe_pocket {
            match sp_opt {
                Some(_) => self.record_safe_pocket_items_synced(pid, &[iid.to_string()], "manual_native"),
                None => self.remove_safe_pocket_item_sync_meta(pid, iid),
            }
        }
        self.bump_revision();
        Ok(())
    }

    pub fn update_item_stock(
        &mut self,
        item_id: &str,
        stash: Option<Option<i64>>,
        bag: Option<Option<i64>>,
        safe_pocket: Option<i64>,
    ) -> Result<(), String> {
        self.update_item_stock_and_pref_checked(
            None,
            None,
            item_id,
            stash,
            bag,
            safe_pocket.map(Some),
            None,
            None,
            None,
        )
        .map_err(|e| e.to_string())
    }

    pub fn update_item_pref(
        &mut self,
        item_id: &str,
        locked: Option<bool>,
        personal_target: Option<Option<i64>>,
        recipe_known: Option<bool>,
    ) -> Result<(), String> {
        self.update_item_stock_and_pref_checked(
            None,
            None,
            item_id,
            None,
            None,
            None,
            locked,
            personal_target,
            recipe_known,
        )
        .map_err(|e| e.to_string())
    }

    pub fn ui_language(&self) -> String {
        let raw = self.get_setting("ui.language.v1", "");
        if !raw.trim().is_empty() {
            return crate::game_pack::normalize_ui_language(&raw).to_string();
        }
        crate::game_pack::normalize_ui_language(&load_launcher_config().ui_language).to_string()
    }

    pub fn set_ui_language(&self, raw: &str) -> String {
        let norm = crate::game_pack::normalize_ui_language(raw).to_string();
        self.set_setting("ui.language.v1", &norm);
        let mut cfg = load_launcher_config();
        cfg.ui_language = norm.clone();
        save_launcher_config(&cfg);
        norm
    }

    pub fn build_health_json(&self) -> Value {
        let prof = self.active_profile();
        let profile_tag = format!(
            "{} · {} Lv.{}",
            prof.profile_name, prof.character_key, prof.character_level
        );
        let rev = self.current_db_revision();
        let ui_lang = self.ui_language();
        let port = load_launcher_config().port;
        json!({
            "status": "ok",
            "product": "play_assistant",
            "version": ENGINE_VERSION,
            "db_revision": rev,
            "ui_language": ui_lang,
            "port": port,
            "feedback": {
                "email": FEEDBACK_EMAIL,
                "discord": FEEDBACK_DISCORD,
            },
            "active_profile_id": prof.profile_id,
            "profile_epoch": self.profile_epoch,
            "integrated": true,
            "native_phase_c": true,
            "game": self.spec.to_health_game_json(),
            "runtime": {
                "pid": std::process::id(),
                "engine": "pure_rust_native_phase_c",
                "vision_backend": "rust_simd_winrt",
                "overlay_engine": "rust_native_compositor",
                "port": port,
                "ui_language": ui_lang,
                "active_profile_id": prof.profile_id,
                "active_profile_tag": profile_tag,
                "profile_epoch": self.profile_epoch,
                "total_active_items": self.cached_items.len(),
                "db_revision": rev,
                "mirror_seq": 0,
            }
        })
    }

    pub fn declared_maps(&self) -> Vec<(String, String, String)> {
        let mut out = Vec::new();
        if let Some(obj) = self
            .bundle
            .map_guides
            .get("expedition_maps")
            .and_then(Value::as_object)
        {
            for (k, v) in obj {
                let ko = v
                    .get("name_ko")
                    .and_then(Value::as_str)
                    .unwrap_or(k)
                    .to_string();
                let en = v
                    .get("name_en")
                    .and_then(Value::as_str)
                    .unwrap_or(k)
                    .to_string();
                out.push((k.clone(), ko, en));
            }
        }
        out.sort_by(|a, b| a.0.cmp(&b.0));
        out
    }

    pub fn declared_map_specs(&self) -> Vec<DeclaredMapDef> {
        let mut out = Vec::new();
        let lm_root = self
            .bundle
            .map_guides
            .get("map_landmarks")
            .and_then(Value::as_object);
        if let Some(obj) = self
            .bundle
            .map_guides
            .get("expedition_maps")
            .and_then(Value::as_object)
        {
            for (k, v) in obj {
                let ko = v
                    .get("name_ko")
                    .and_then(Value::as_str)
                    .unwrap_or(k)
                    .to_string();
                let en = v
                    .get("name_en")
                    .and_then(Value::as_str)
                    .unwrap_or(k)
                    .to_string();
                let mut aliases: Vec<String> = v
                    .get("aliases")
                    .and_then(Value::as_array)
                    .map(|arr| {
                        arr.iter()
                            .filter_map(|a| a.as_str().map(|s| s.trim().to_string()))
                            .filter(|s| !s.is_empty())
                            .collect()
                    })
                    .unwrap_or_default();
                for extra in [&ko, &en, k] {
                    if !extra.is_empty() && !aliases.iter().any(|a| a.eq_ignore_ascii_case(extra)) {
                        aliases.push(extra.clone());
                    }
                }
                let mut landmarks = Vec::new();
                if let Some(lm_arr) = lm_root.and_then(|m| m.get(k)).and_then(Value::as_array) {
                    for lm in lm_arr {
                        let Some(lbl) = lm.get("label").and_then(Value::as_str) else {
                            continue;
                        };
                        let Some(nx) = lm.get("nx").and_then(Value::as_f64) else {
                            continue;
                        };
                        let Some(ny) = lm.get("ny").and_then(Value::as_f64) else {
                            continue;
                        };
                        let mut lm_aliases: Vec<String> = lm
                            .get("aliases")
                            .and_then(Value::as_array)
                            .map(|arr| {
                                arr.iter()
                                    .filter_map(|a| a.as_str().map(|s| s.trim().to_string()))
                                    .filter(|s| !s.is_empty())
                                    .collect()
                            })
                            .unwrap_or_default();
                        if !lm_aliases.iter().any(|a| a.eq_ignore_ascii_case(lbl)) {
                            lm_aliases.insert(0, lbl.trim().to_string());
                        }
                        landmarks.push(MapLandmarkDef {
                            label: lbl.trim().to_string(),
                            aliases: lm_aliases,
                            nx,
                            ny,
                        });
                    }
                }
                let image_path = self.resolve_map_image_path(k);
                out.push(DeclaredMapDef {
                    map_id: k.clone(),
                    name_ko: ko,
                    name_en: en,
                    aliases,
                    image_path,
                    landmarks,
                });
            }
        }
        out.sort_by(|a, b| a.map_id.cmp(&b.map_id));
        out
    }

    /// Returns declarative reference extraction/world beacons on `map_id` (`0.0..=1.0` normalized coords),
    /// merging `bundle.map_guides["extraction_points"]` (or `"reference_beacons"`) with any external
    /// non-combat extraction pins cached in `HA_MF_MapPin`.
    pub fn map_reference_beacons(&self, map_id: &str) -> Vec<MapReferenceBeacon> {
        let mid = map_id.trim();
        if mid.is_empty() {
            return Vec::new();
        }
        let mut out: Vec<MapReferenceBeacon> = Vec::new();
        for section_key in ["extraction_points", "reference_beacons"] {
            if let Some(arr) = self
                .bundle
                .map_guides
                .get(section_key)
                .and_then(|m| m.get(mid))
                .and_then(Value::as_array)
            {
                for (idx, item) in arr.iter().enumerate() {
                    let Some(nx) = item.get("nx").and_then(Value::as_f64) else {
                        continue;
                    };
                    let Some(ny) = item.get("ny").and_then(Value::as_f64) else {
                        continue;
                    };
                    if !(0.0..=1.0).contains(&nx) || !(0.0..=1.0).contains(&ny) {
                        continue;
                    }
                    if out
                        .iter()
                        .any(|b| ((b.nx - nx).powi(2) + (b.ny - ny).powi(2)).sqrt() < 0.005)
                    {
                        continue;
                    }
                    let bid = item
                        .get("beacon_id")
                        .or_else(|| item.get("id"))
                        .and_then(Value::as_str)
                        .map(str::to_string)
                        .unwrap_or_else(|| format!("{mid}_b{idx}"));
                    let lbl = item
                        .get("label_ko")
                        .or_else(|| item.get("label"))
                        .or_else(|| item.get("label_en"))
                        .and_then(Value::as_str)
                        .unwrap_or("Extraction")
                        .trim()
                        .to_string();
                    out.push(MapReferenceBeacon {
                        beacon_id: bid,
                        label: lbl,
                        nx,
                        ny,
                    });
                }
            }
        }

        // Also merge any external MetaForge extraction pins (`sub_key` containing `"extraction"` or `category_key == "extract"`)
        let mf_all = self.get_metaforge_map_intel_json(mid, &[]);
        if let Some(pins) = mf_all.get("pins").and_then(Value::as_array) {
            for p in pins {
                let ckey = p.get("category_key").and_then(Value::as_str).unwrap_or("");
                let skey = p.get("sub_key").and_then(Value::as_str).unwrap_or("");
                let is_ext = ckey.eq_ignore_ascii_case("extract")
                    || skey.to_ascii_lowercase().contains("extraction");
                if !is_ext {
                    continue;
                }
                let Some(nx) = p.get("nx").and_then(Value::as_f64) else {
                    continue;
                };
                let Some(ny) = p.get("ny").and_then(Value::as_f64) else {
                    continue;
                };
                if !(0.0..=1.0).contains(&nx) || !(0.0..=1.0).contains(&ny) {
                    continue;
                }
                if out
                    .iter()
                    .any(|b| ((b.nx - nx).powi(2) + (b.ny - ny).powi(2)).sqrt() < 0.005)
                {
                    continue;
                }
                let bid = p
                    .get("pin_id")
                    .and_then(Value::as_str)
                    .unwrap_or("ext")
                    .to_string();
                let lbl = p
                    .get("name")
                    .or_else(|| p.get("sub_name"))
                    .and_then(Value::as_str)
                    .unwrap_or("Extraction")
                    .to_string();
                out.push(MapReferenceBeacon {
                    beacon_id: bid,
                    label: lbl,
                    nx,
                    ny,
                });
            }
        }
        out
    }

    /// Returns `Some(scale_m)` only when `map_id` has a verified multi-beacon `.v2` calibrated scale.
    pub fn calibrated_map_scale_entry(&self, map_id: &str) -> Option<f64> {
        let mid = map_id.trim();
        if mid.is_empty() {
            return None;
        }
        let key = format!("map.calibrated_scale_v2.{mid}");
        self.get_setting(&key, "")
            .trim()
            .parse::<f64>()
            .ok()
            .filter(|v| (450.0..=2500.0).contains(v))
    }

    pub fn has_calibrated_map_scale(&self, map_id: &str) -> bool {
        self.calibrated_map_scale_entry(map_id).is_some()
    }

    /// Returns the effective full-map meter scale for `map_id` (verified multi-beacon `.v2` scale
    /// if persisted within `[450.0, 2500.0]`, falling back to `spec.rules.map_scale_meters`).
    pub fn effective_map_scale_meters(&self, map_id: &str) -> f64 {
        let base = if self.spec.rules.map_scale_meters > 10.0 {
            self.spec.rules.map_scale_meters
        } else {
            1000.0
        };
        self.calibrated_map_scale_entry(map_id).unwrap_or(base)
    }

    /// Persists a multi-sample verified multi-beacon map meter scale (`map.calibrated_scale_v2.<map_id>`).
    /// NEVER called from single-beacon observations. Writes to SQLite only when shifted by `>= 5.0m`.
    pub fn record_verified_multi_beacon_map_scale(
        &self,
        map_id: &str,
        verified_scale_m: f64,
    ) -> f64 {
        let mid = map_id.trim();
        let cur = self.effective_map_scale_meters(mid);
        if mid.is_empty() || !(450.0..=2500.0).contains(&verified_scale_m) {
            return cur;
        }
        let key = format!("map.calibrated_scale_v2.{mid}");
        let prior = self.calibrated_map_scale_entry(mid);
        let blended = match prior {
            Some(p) => p * 0.65 + verified_scale_m * 0.35,
            None => verified_scale_m,
        };
        if prior.is_none() || (blended - cur).abs() >= 5.0 {
            self.set_setting(&key, &format!("{blended:.1}"));
            blended
        } else {
            cur
        }
    }

    /// Resets calibrated map scale(s) back to declarative `spec.rules.map_scale_meters`.
    /// Pass `None` or `Some("all")` to reset all maps, or `Some(map_id)` to reset one map.
    pub fn reset_calibrated_map_scale(&self, map_id: Option<&str>) -> usize {
        let count = match map_id.map(str::trim).filter(|s| !s.is_empty() && !s.eq_ignore_ascii_case("all")) {
            Some(mid) => {
                let k2 = format!("map.calibrated_scale_v2.{mid}");
                let k1 = format!("map.calibrated_scale.{mid}.v1");
                self.conn
                    .execute("DELETE FROM settings WHERE k=?1 OR k=?2", params![k2, k1])
                    .unwrap_or(0)
            }
            None => self
                .conn
                .execute(
                    "DELETE FROM settings WHERE k LIKE 'map.calibrated_scale%'",
                    [],
                )
                .unwrap_or(0),
        };
        if count > 0 {
            self.bump_revision();
        }
        count
    }

    /// Records extraction beacon IDs visually confirmed open during the active raid on `map_id`.
    pub fn record_confirmed_open_beacons(
        &mut self,
        map_id: &str,
        beacon_ids: &[String],
        now_epoch_sec: u64,
    ) {
        let mid = map_id.trim();
        if mid.is_empty() || beacon_ids.is_empty() {
            return;
        }
        let entry = self
            .confirmed_open_beacons
            .entry(mid.to_string())
            .or_insert_with(|| (Vec::new(), now_epoch_sec));
        // If previous raid observation is > 30 minutes old, start fresh for the new raid
        if now_epoch_sec.saturating_sub(entry.1) > 1800 {
            entry.0.clear();
        }
        for bid in beacon_ids {
            if !bid.is_empty() && !entry.0.contains(bid) {
                entry.0.push(bid.clone());
            }
        }
        entry.1 = now_epoch_sec;
    }

    pub fn clear_confirmed_open_beacons(&mut self, map_id: &str) {
        let mid = map_id.trim();
        if mid.is_empty() {
            self.confirmed_open_beacons.clear();
        } else {
            self.confirmed_open_beacons.remove(mid);
        }
    }

    pub fn active_confirmed_open_beacon_ids(
        &self,
        map_id: &str,
        now_epoch_sec: u64,
    ) -> Vec<String> {
        let mid = map_id.trim();
        self.confirmed_open_beacons
            .get(mid)
            .filter(|(ids, ts)| !ids.is_empty() && now_epoch_sec.saturating_sub(*ts) <= 1800)
            .map(|(ids, _)| ids.clone())
            .unwrap_or_default()
    }

    pub fn build_briefing_json(&self) -> Value {
        let prof = self.active_profile();
        let pid = prof.profile_id;
        let evals = self.evaluate_all_items();

        let mut active_quests: Vec<String> = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT quest_id FROM HA_UserQuestProgress WHERE profile_id=?1 AND status IN ('in_progress', 'pinned') ORDER BY updated_at DESC",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid], |r| r.get::<_, String>(0)) {
                active_quests.extend(rows.flatten());
            }
        }
        let active_daily_count = active_quests
            .iter()
            .filter(|q| q.starts_with("[일간]"))
            .count();

        let tips_obj = self
            .bundle
            .quest_tips
            .get("tips_by_quest_id")
            .and_then(Value::as_object);

        let mut missing_items: Vec<Value> = evals
            .values()
            .filter(|e| e.active_quest_missing > 0)
            .filter_map(|e| {
                let it = self.get_item_by_id(&e.item_id)?;
                let kind = eval_tier_to_ui_kind(&e.tier);
                Some(json!({
                    "item_id": it.id,
                    "name_ko": if it.ko.is_empty() { &it.en } else { &it.ko },
                    "missing_qty": e.active_quest_missing,
                    "additional_needed": e.active_quest_missing,
                    "required_qty": e.active_quest_required,
                    "stash_qty": e.stash_qty,
                    "bag_qty": e.bag_qty,
                    "kind": kind,
                    "badge": format!("부족 +{}", e.active_quest_missing),
                    "color_hex": e.color_hex,
                }))
            })
            .collect();
        missing_items.sort_by(|a, b| {
            b.get("missing_qty")
                .and_then(Value::as_i64)
                .cmp(&a.get("missing_qty").and_then(Value::as_i64))
        });

        let maps_meta = self.declared_maps();
        let pins_arr = self
            .bundle
            .map_guides
            .get("quest_map_pins")
            .or_else(|| self.bundle.map_guides.get("pins"))
            .and_then(Value::as_array);
        let active_set: HashSet<&str> = active_quests.iter().map(String::as_str).collect();

        let mut map_cards = Vec::new();
        let mut unique_map_quests: HashSet<String> = HashSet::new();
        let mut best_map = (
            maps_meta
                .first()
                .map(|m| m.0.clone())
                .unwrap_or_else(|| self.active_map_id.clone()),
            maps_meta
                .first()
                .map(|m| m.1.clone())
                .unwrap_or_else(|| self.spec.display_name.clone()),
            0usize,
        );
        for (mid, mko, men) in &maps_meta {
            let mut m_quest_ids = Vec::new();
            let mut m_quest_objs = Vec::new();
            if let Some(pins) = pins_arr {
                for (p_idx, p) in pins.iter().enumerate() {
                    if p.get("map_id").and_then(Value::as_str) != Some(mid.as_str()) {
                        continue;
                    }
                    let Some(qid) = p.get("quest_id").and_then(Value::as_str) else {
                        continue;
                    };
                    if active_set.contains(qid) && !m_quest_ids.contains(&qid.to_string()) {
                        m_quest_ids.push(qid.to_string());
                        unique_map_quests.insert(qid.to_string());
                        let cadence = if let (Some(s), Some(e)) = (qid.find('['), qid.find(']')) {
                            if e > s + 1 {
                                &qid[s + 1..e]
                            } else {
                                "메인"
                            }
                        } else {
                            "메인"
                        };
                        let tip = p
                            .get("tip_ko")
                            .and_then(Value::as_str)
                            .filter(|s| !s.is_empty())
                            .or_else(|| tips_obj.and_then(|m| m.get(qid)).and_then(Value::as_str))
                            .unwrap_or("");
                        let pin_id = p
                            .get("pin_id")
                            .and_then(Value::as_str)
                            .map(String::from)
                            .unwrap_or_else(|| format!("{mid}:{qid}#{p_idx}"));
                        m_quest_objs.push(json!({
                            "quest_id": qid,
                            "pin_id": pin_id,
                            "title_ko": p.get("title_ko").and_then(Value::as_str).unwrap_or(qid),
                            "giver": p.get("giver").and_then(Value::as_str).unwrap_or(""),
                            "cadence": cadence,
                            "landmark_ko": p.get("landmark_ko").and_then(Value::as_str).unwrap_or(""),
                            "summary_ko": p.get("summary_ko").and_then(Value::as_str).unwrap_or(""),
                            "tip_ko": tip,
                            "stock_lines": [],
                        }));
                    }
                }
            }
            if m_quest_objs.len() > best_map.2 {
                best_map = (mid.clone(), mko.clone(), m_quest_objs.len());
            }
            map_cards.push(json!({
                "map_id": mid,
                "name_ko": mko,
                "name_en": men,
                "active_quest_count": m_quest_objs.len(),
                "active_quests": m_quest_ids,
                "quests": m_quest_objs,
                "keys": [],
                "required_keys": [],
                "items_to_loot": missing_items,
                "shortage_count": missing_items.len(),
            }));
        }

        let rec_reason = if best_map.2 > 0 {
            format!("진행 중 의뢰 {}건이 집중된 추천 원정 지역", best_map.2)
        } else {
            "진행 중 의뢰 선택 대기 (퀘스트 & 지도 탭에서 의뢰 상태를 선택하세요)".to_string()
        };

        json!({
            "profile": prof,
            "active_quest_total": active_quests.len(),
            "active_daily_count": active_daily_count,
            "total_active_map_quests": unique_map_quests.len(),
            "recommended_map_id": if best_map.2 > 0 { Value::String(best_map.0.clone()) } else { Value::Null },
            "recommended_map_name": best_map.1,
            "recommended_reason": rec_reason,
            "recommended_map": {
                "map_id": best_map.0,
                "name_ko": best_map.1,
                "active_quest_count": best_map.2,
                "reason": rec_reason,
            },
            "maps": map_cards,
            "shortage_items": missing_items,
            "onboarding_dismissed": self.get_setting("onboarding.dismissed.v1", "0") == "1",
        })
    }

    fn serialize_item_row_json(&self, it: &CatalogItem, ev: &ItemEvaluation) -> Value {
        let decision = build_item_decision_json(ev);
        let vps = ev.unit_price.saturating_mul(it.stack.max(1));
        let price_fmt = self.spec.format_currency(ev.unit_price);
        let vps_fmt = self.spec.format_currency(vps);
        json!({
            "id": it.id,
            "item_id": it.id,
            "ko": if it.ko.is_empty() { &it.en } else { &it.ko },
            "en": it.en,
            "category": it.category,
            "rarity": it.rarity,
            "price": ev.unit_price,
            "price_formatted": price_fmt,
            "best_trader": if ev.best_trader.is_empty() { Value::Null } else { Value::String(ev.best_trader.clone()) },
            "best_trader_price_formatted": price_fmt,
            "value_per_slot": vps,
            "value_per_slot_formatted": vps_fmt,
            "stack": it.stack,
            "stash": ev.stash_qty,
            "stash_qty": ev.stash_qty,
            "bag": ev.bag_qty,
            "bag_qty": ev.bag_qty,
            "safe_pocket": ev.safe_pocket_qty,
            "safe_pocket_qty": ev.safe_pocket_qty,
            "locked": ev.locked,
            "personal_target": ev.personal_target,
            "tier": ev.tier,
            "badge_short": ev.badge_short,
            "color_hex": ev.color_hex,
            "headline": ev.headline,
            "action_label": ev.action_label,
            "active_quest_missing": ev.active_quest_missing,
            "future_quest_missing": ev.future_quest_missing,
            "profession_material": ev.is_profession_needed,
            "profession_note": ev.profession_note,
            "cosmetic_needed": ev.is_cosmetic_needed,
            "cosmetic_note": ev.cosmetic_note,
            "decision": decision,
        })
    }

    pub fn build_items_json(&self, q: &str, category: &str, macro_filter: &str, limit: usize) -> Value {
        self.build_items_paged_json(q, category, macro_filter, limit, 0)
    }

    pub fn build_items_paged_json(
        &self,
        q: &str,
        category: &str,
        macro_filter: &str,
        limit: usize,
        offset: usize,
    ) -> Value {
        let eff_limit = limit.clamp(1, 500);
        let has_cat = !category.is_empty() && !category.eq_ignore_ascii_case("ALL");
        let q_norm = normalize_lookup_key(q);
        let has_q = !q_norm.is_empty();
        let mac = macro_filter.trim().to_ascii_uppercase();
        let has_macro = matches!(mac.as_str(), "NEEDED" | "FUTURE" | "VALUABLE" | "LOCKED");

        let mut text_matched: Vec<&CatalogItem> = Vec::with_capacity(self.cached_items.len());
        for it in &self.cached_items {
            if has_cat && !it.category.eq_ignore_ascii_case(category) {
                continue;
            }
            if has_q {
                let matched_q = normalize_lookup_key(&it.ko).contains(&q_norm)
                    || normalize_lookup_key(&it.en).contains(&q_norm)
                    || normalize_lookup_key(&it.base_ko).contains(&q_norm)
                    || it.id.to_ascii_lowercase().contains(&q_norm);
                if !matched_q {
                    continue;
                }
            }
            text_matched.push(it);
        }

        let ctx = self.load_eval_context();
        if !has_macro {
            let total = text_matched.len();
            let mut page_items = Vec::with_capacity(eff_limit.min(total.saturating_sub(offset)));
            for it in text_matched.into_iter().skip(offset).take(eff_limit) {
                let ev = self.evaluate_single_item_with_ctx(it, &ctx);
                page_items.push(self.serialize_item_row_json(it, &ev));
            }
            return json!({
                "total": total,
                "offset": offset,
                "limit": eff_limit,
                "items": page_items,
            });
        }

        let mut macro_matched: Vec<(&CatalogItem, ItemEvaluation)> = Vec::new();
        for it in text_matched {
            let ev = self.evaluate_single_item_with_ctx(it, &ctx);
            let keep = match mac.as_str() {
                "NEEDED" => ev.active_quest_missing > 0 || ev.active_quest_unknown,
                "FUTURE" => ev.future_quest_missing > 0,
                "VALUABLE" => ev.tier == "valuable",
                "LOCKED" => ev.locked,
                _ => true,
            };
            if keep {
                macro_matched.push((it, ev));
            }
        }
        let total = macro_matched.len();
        let mut page_items = Vec::with_capacity(eff_limit.min(total.saturating_sub(offset)));
        for (it, ev) in macro_matched.into_iter().skip(offset).take(eff_limit) {
            page_items.push(self.serialize_item_row_json(it, &ev));
        }
        json!({
            "total": total,
            "offset": offset,
            "limit": eff_limit,
            "items": page_items,
        })
    }

    pub fn build_map_pins_json(&self, map_id: &str) -> Value {
        let mid = map_id.trim().to_lowercase();
        let pid = self.active_profile().profile_id;

        let mut active_set = HashSet::new();
        let mut completed_set = HashSet::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT quest_id, status FROM HA_UserQuestProgress WHERE profile_id=?1",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
            }) {
                for (qid, st) in rows.flatten() {
                    if matches!(st.as_str(), "in_progress" | "pinned") {
                        active_set.insert(qid);
                    } else if matches!(st.as_str(), "completed" | "excluded") {
                        completed_set.insert(qid);
                    }
                }
            }
        }

        // Load user 1-click pin coordinate overrides (`HA_MapBookmark` where `related_quest_id != ''`)
        let mut pin_overrides: HashMap<String, (f64, f64, String)> = HashMap::new();
        let pat_ov = format!("%{}%", mid.replace('_', " "));
        if let Ok(mut ostmt) = self.conn.prepare(
            "SELECT related_quest_id, pos_x, pos_y, COALESCE(label, '')
             FROM HA_MapBookmark
             WHERE (profile_id=0 OR profile_id=?1)
               AND COALESCE(related_quest_id, '') != ''
               AND (LOWER(map_key) LIKE ?2 OR LOWER(map_key) = ?3)",
        ) {
            if let Ok(orows) = ostmt.query_map(params![pid, pat_ov, mid], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, f64>(1)?,
                    r.get::<_, f64>(2)?,
                    r.get::<_, String>(3)?,
                ))
            }) {
                for (rq, ox, oy, olbl) in orows.flatten() {
                    let mut nx = ox;
                    let mut ny = oy;
                    if nx > 1.0 && nx <= 100.0 {
                        nx /= 100.0;
                    }
                    if ny > 1.0 && ny <= 100.0 {
                        ny /= 100.0;
                    }
                    if (0.0..=1.0).contains(&nx) && (0.0..=1.0).contains(&ny) {
                        pin_overrides.insert(rq, (nx, ny, olbl));
                    }
                }
            }
        }

        // Build Story Quest Chain set (`raw_chains` 48 story quests) to separate Story (Green) vs Repeatable/Daily/Weekly (Blue)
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

        // Build normalized bare-title lookup sets from active & completed quest IDs so existing
        // bilingual/English-titled daily rows (e.g. `[일간] Giver · English Title` or prefix-less
        // duplicates) seamlessly match their canonical `quest_map_pins` entries (`v4.8.4`).
        let extract_bare_norm = |raw_qid: &str| -> String {
            let mut s = raw_qid.trim();
            if let (Some(0), Some(end)) = (s.find('['), s.find(']')) {
                s = s[end + 1..].trim();
            }
            if let Some(dot) = s.find('·') {
                let after = s[dot + '·'.len_utf8()..].trim();
                if !after.is_empty() {
                    s = after;
                }
            }
            normalize_lookup_key(s)
        };
        let active_bare_norms: HashSet<String> = active_set
            .iter()
            .map(|q| extract_bare_norm(q))
            .filter(|k| k.chars().count() >= 2)
            .collect();
        let completed_bare_norms: HashSet<String> = completed_set
            .iter()
            .map(|q| extract_bare_norm(q))
            .filter(|k| k.chars().count() >= 2)
            .collect();

        let pin_matches_set = |p: &Value, qid: &str, exact: &HashSet<String>, bare_norms: &HashSet<String>| -> bool {
            if exact.contains(qid) {
                return true;
            }
            let q_bare = extract_bare_norm(qid);
            if q_bare.chars().count() >= 2 && bare_norms.contains(&q_bare) {
                return true;
            }
            if let Some(t_en) = p.get("title_en").and_then(Value::as_str) {
                let k = normalize_lookup_key(t_en);
                if k.len() >= 3 && bare_norms.contains(&k) {
                    return true;
                }
            }
            if let Some(t_ko) = p.get("title_ko").and_then(Value::as_str) {
                let k = normalize_lookup_key(t_ko);
                if k.chars().count() >= 2 && bare_norms.contains(&k) {
                    return true;
                }
            }
            if let Some(als) = p.get("aliases").and_then(Value::as_array) {
                for al in als.iter().filter_map(Value::as_str) {
                    let k = normalize_lookup_key(al);
                    if k.chars().count() >= 2 && bare_norms.contains(&k) {
                        return true;
                    }
                }
            }
            false
        };

        let mut pins_out = Vec::new();
        let raw_pins = self
            .bundle
            .map_guides
            .get("quest_map_pins")
            .or_else(|| self.bundle.map_guides.get("pins"))
            .and_then(Value::as_array);
        if let Some(arr) = raw_pins {
            for (idx, p) in arr.iter().enumerate() {
                if p.get("map_id").and_then(Value::as_str) != Some(mid.as_str()) {
                    continue;
                }
                let qid = p.get("quest_id").and_then(Value::as_str).unwrap_or("");
                let is_act = pin_matches_set(p, qid, &active_set, &active_bare_norms);
                if !is_act && pin_matches_set(p, qid, &completed_set, &completed_bare_norms) {
                    continue;
                }
                let raw_cad = p.get("cadence").and_then(Value::as_str).unwrap_or("");
                let prefix_cad = if qid.starts_with("[일간]") {
                    "일간"
                } else if qid.starts_with("[주간]") {
                    "주간"
                } else if qid.starts_with("[월간]") {
                    "월간"
                } else if qid.starts_with("[메인]") {
                    "메인"
                } else {
                    raw_cad
                };
                let is_story = (story_chain_qids.contains(qid) || qid.starts_with("[메인]"))
                    && !matches!(prefix_cad, "일간" | "주간" | "월간");
                if !active_set.is_empty() && !is_act {
                    continue;
                }
                // When 0 quests are marked active (reference preview), do not clutter the map with unaccepted repeatables
                if active_set.is_empty() && !is_story {
                    continue;
                }

                let cadence_ko = if is_story {
                    "스토리"
                } else if prefix_cad == "일간" {
                    "일일"
                } else if prefix_cad == "주간" {
                    "주간"
                } else if prefix_cad == "월간" {
                    "월간"
                } else {
                    "반복"
                };
                let pin_kind = if is_story { "story" } else { "repeatable" };
                let color_hex = if is_story { "#53F291" } else { "#53B4FF" };

                let pin_id = p
                    .get("pin_id")
                    .and_then(Value::as_str)
                    .map(String::from)
                    .unwrap_or_else(|| format!("{mid}:{qid}#{idx}"));
                let mut nx = p.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
                let mut ny = p.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
                let mut precision = p
                    .get("precision")
                    .and_then(Value::as_str)
                    .unwrap_or("exact_landmark")
                    .to_string();
                let mut lm_ko = p
                    .get("landmark_ko")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                if let Some((ox, oy, olbl)) = pin_overrides
                    .get(&pin_id)
                    .or_else(|| pin_overrides.get(qid))
                {
                    nx = *ox;
                    ny = *oy;
                    precision = "user_bookmark".into();
                    if !olbl.trim().is_empty() && !lm_ko.contains("보정") {
                        lm_ko = format!("{} (내 보정 좌표)", olbl.trim());
                    }
                }
                pins_out.push(json!({
                    "pin_id": pin_id,
                    "quest_id": qid,
                    "title_ko": p.get("title_ko").and_then(Value::as_str).unwrap_or(qid),
                    "title_en": p.get("title_en").and_then(Value::as_str).unwrap_or(""),
                    "giver": p.get("giver").and_then(Value::as_str).unwrap_or(""),
                    "status": if is_act { "in_progress" } else { "reference_candidate" },
                    "is_active": is_act,
                    "cadence": cadence_ko,
                    "pin_kind": pin_kind,
                    "is_repeatable": !is_story,
                    "color_hex": color_hex,
                    "nx": nx,
                    "ny": ny,
                    "precision": precision,
                    "landmark_ko": lm_ko,
                    "summary_ko": p.get("summary_ko").and_then(Value::as_str).unwrap_or(""),
                }));
            }
        }

        let mut bookmarks = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT bookmark_id, category, label, color_hex, pos_x, pos_y, memo
             FROM HA_MapBookmark
             WHERE (profile_id=0 OR profile_id=?1) AND source='user_bookmark' AND LOWER(map_key) LIKE ?2",
        ) {
            let pat = format!("%{}%", mid.replace('_', " "));
            if let Ok(rows) = stmt.query_map(params![pid, pat], |r| {
                let cat: String = r.get(1)?;
                let raw_col: String = r.get(3)?;
                // User's personal pings/bookmarks use Red (`#FF4757`) so they never collide with Blue repeatable quests!
                let col = if matches!(cat.as_str(), "bookmark" | "landmark" | "ping" | "")
                    && (raw_col.is_empty() || raw_col.eq_ignore_ascii_case("#38BDF8"))
                {
                    "#FF4757".to_string()
                } else if raw_col.is_empty() {
                    "#FF4757".to_string()
                } else {
                    raw_col
                };
                let sym = match cat.as_str() {
                    "extract" => "▲",
                    "container" | "loot" => "◆",
                    "key" => "✦",
                    "item" => "▲",
                    "quest" => "●",
                    _ => "★",
                };
                Ok(json!({
                    "bookmark_id": r.get::<_, i64>(0)?,
                    "map_id": mid,
                    "category": cat,
                    "label": r.get::<_, String>(2)?,
                    "color": col,
                    "color_hex": col,
                    "symbol": sym,
                    "nx": r.get::<_, f64>(4)?,
                    "ny": r.get::<_, f64>(5)?,
                    "memo": r.get::<_, String>(6)?,
                }))
            }) {
                bookmarks.extend(rows.flatten());
            }
        }

        let temp_bms: Vec<&TempWaypoint> = self
            .temp_waypoints
            .iter()
            .filter(|t| t.map_id == mid)
            .collect();
        let ppos = self.player_positions.get(&mid).map(|p| {
            json!({
                "map_id": p.map_id,
                "nx": p.nx,
                "ny": p.ny,
                "updated_ts": p.updated_epoch_sec,
            })
        });

        let maps_meta = self.declared_maps();
        let (name_ko, name_en) = maps_meta
            .into_iter()
            .find(|(id, _, _)| id == &mid)
            .map(|(_, ko, en)| (ko, en))
            .unwrap_or_else(|| (mid.clone(), mid.clone()));

        let dg_entry = self
            .bundle
            .dungeon_maps
            .get("maps")
            .and_then(|m| m.get(&mid));
        let dungeons_val = dg_entry
            .and_then(|d| d.get("dungeons"))
            .cloned()
            .unwrap_or_else(|| json!([]));
        let mut floors_val = dg_entry
            .and_then(|d| d.get("floors"))
            .cloned()
            .unwrap_or_else(|| json!([]));
        if let Some(farr) = floors_val.as_array_mut() {
            for fl in farr.iter_mut() {
                let fid = fl
                    .get("floor_id")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                let has_local = !fid.is_empty()
                    && fid != "surface"
                    && self.resolve_map_floor_image_path(&mid, &fid).is_some();
                if let Some(obj) = fl.as_object_mut() {
                    obj.insert("has_local_image".into(), json!(has_local));
                    if has_local {
                        obj.insert(
                            "local_image_url".into(),
                            json!(format!("/api/maps/{mid}/floors/{fid}/image")),
                        );
                    }
                    // Inject same-origin CSP-safe local caching proxy URL & offline cache progress
                    if let Some(ov) = obj.get_mut("tile_overlay").and_then(Value::as_object_mut) {
                        let z = ov.get("zoom").and_then(Value::as_i64).unwrap_or(4);
                        let tile_arr = ov
                            .get("tiles")
                            .and_then(Value::as_array)
                            .cloned()
                            .unwrap_or_default();
                        let total_tiles = tile_arr.len();
                        let mut cached_tiles = 0usize;
                        let cache_dir = self.dungeon_tile_cache_dir(&mid, &fid);
                        for t in &tile_arr {
                            if let Some(pair) = t.as_array() {
                                if pair.len() >= 2 {
                                    let tx = pair[0].as_i64().unwrap_or(-1);
                                    let ty = pair[1].as_i64().unwrap_or(-1);
                                    if cache_dir.join(format!("{z}_{tx}_{ty}.webp")).is_file() {
                                        cached_tiles += 1;
                                    }
                                }
                            }
                        }
                        ov.insert(
                            "proxy_url_template".into(),
                            json!(format!(
                                "/api/maps/{mid}/floors/{fid}/tile/{{z}}/{{x}}_{{y}}.webp"
                            )),
                        );
                        ov.insert("cached_tiles".into(), json!(cached_tiles));
                        ov.insert("total_tiles".into(), json!(total_tiles));
                    }
                }
            }
        }
        let dungeon_tactical_pins = dg_entry
            .and_then(|d| d.get("tactical_pins"))
            .cloned()
            .unwrap_or_else(|| json!([]));

        json!({
            "map_id": mid,
            "name_ko": name_ko,
            "name_en": name_en,
            "has_image": self.resolve_map_image_path(&mid).is_some()
                || self.get_embedded_map_image_bytes(&mid).is_some(),
            "image_url": format!("/api/maps/{mid}/image?v={}", ENGINE_VERSION),
            "dungeons": dungeons_val,
            "floors": floors_val,
            "dungeon_tactical_pins": dungeon_tactical_pins,
            "other_maps_active": {},
            "bookmark_categories": [
                {"key": "bookmark", "label": "내 핑 · 거점", "color": "#FF4757", "color_hex": "#FF4757", "symbol": "★"},
                {"key": "extract", "label": "탈출구", "color": "#53F291", "color_hex": "#53F291", "symbol": "▲"},
                {"key": "container", "label": "파밍 · 상자", "color": "#FBBF24", "color_hex": "#FBBF24", "symbol": "◆"},
                {"key": "key", "label": "열쇠 · 잠금", "color": "#C084FC", "color_hex": "#C084FC", "symbol": "✦"},
            ],
            "bookmarks": bookmarks,
            "temp_bookmarks": temp_bms,
            "player_position": ppos,
            "pins": pins_out,
        })
    }

    pub fn dungeon_tile_cache_dir(&self, map_id: &str, floor_id: &str) -> PathBuf {
        let mid: String = map_id
            .trim()
            .to_lowercase()
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
            .collect();
        let fid: String = floor_id
            .trim()
            .to_lowercase()
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
            .collect();
        let gid: String = self
            .spec
            .game_id
            .trim()
            .to_lowercase()
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
            .collect();
        let base = self
            .db_path
            .parent()
            .map(|p| p.to_path_buf())
            .unwrap_or_else(|| self.workspace_root.clone());
        base.join("cache")
            .join("dungeon_tiles")
            .join(if gid.is_empty() { "default".into() } else { gid })
            .join(mid)
            .join(fid)
    }

    /// Strict allowlist resolver for declarative multi-floor tile overlays (zero SSRF, game-agnostic).
    /// Returns `(local_cache_path, upstream_url)` ONLY if `(map_id, floor_id, z, x, y)` is declared
    /// in `dungeon_maps.json`.
    pub fn resolve_dungeon_tile_spec(
        &self,
        map_id: &str,
        floor_id: &str,
        z: i64,
        x: i64,
        y: i64,
    ) -> Option<(PathBuf, String)> {
        let mid = map_id.trim().to_lowercase();
        let fid = floor_id.trim().to_lowercase();
        let floors = self
            .bundle
            .dungeon_maps
            .get("maps")
            .and_then(|m| m.get(&mid))
            .and_then(|m| m.get("floors"))
            .and_then(Value::as_array)?;
        let fl = floors.iter().find(|f| {
            f.get("floor_id")
                .and_then(Value::as_str)
                .map(|s| s.eq_ignore_ascii_case(&fid))
                .unwrap_or(false)
        })?;
        let ov = fl.get("tile_overlay")?;
        let expected_z = ov.get("zoom").and_then(Value::as_i64)?;
        if expected_z != z {
            return None;
        }
        let tiles = ov.get("tiles").and_then(Value::as_array)?;
        let allowed = tiles.iter().any(|t| {
            t.as_array()
                .map(|pair| {
                    pair.len() >= 2
                        && pair[0].as_i64() == Some(x)
                        && pair[1].as_i64() == Some(y)
                })
                .unwrap_or(false)
        });
        if !allowed {
            return None;
        }
        let tpl = ov.get("url_template").and_then(Value::as_str)?;
        if !tpl.starts_with("https://") {
            return None;
        }
        let upstream = tpl
            .replace("{z}", &z.to_string())
            .replace("{x}", &x.to_string())
            .replace("{y}", &y.to_string());
        let cache_file = self
            .dungeon_tile_cache_dir(&mid, &fid)
            .join(format!("{z}_{x}_{y}.webp"));
        Some((cache_file, upstream))
    }

    pub fn resolve_map_floor_image_path(&self, map_id: &str, floor_id: &str) -> Option<PathBuf> {
        let mid = map_id.trim().to_lowercase();
        let fid = floor_id
            .trim()
            .to_lowercase()
            .replace(['/', '\\', '.'], "");
        if mid.is_empty() || fid.is_empty() || fid == "surface" {
            return None;
        }
        let mut bases = vec![self.workspace_root.join("Import").join("지도")];
        if let Some(db_dir) = self.db_path.parent() {
            bases.push(db_dir.join("maps"));
        }
        if let Ok(exe_p) = std::env::current_exe() {
            let mut cur = exe_p.parent();
            for _ in 0..4 {
                if let Some(dir) = cur {
                    bases.push(dir.join("Import").join("지도"));
                    cur = dir.parent();
                } else {
                    break;
                }
            }
        }
        for dir in bases {
            for ext in ["png", "webp", "jpg"] {
                for cand in [
                    format!("{mid}_{fid}.{ext}"),
                    format!("{mid}-{fid}.{ext}"),
                    format!("{fid}.{ext}"),
                ] {
                    let p = dir.join(cand);
                    if p.is_file() {
                        return Some(p);
                    }
                }
            }
        }
        None
    }

    pub fn resolve_map_image_path(&self, map_id: &str) -> Option<PathBuf> {
        let mid = map_id.trim().to_lowercase();
        let name_en = self
            .declared_maps()
            .into_iter()
            .find(|(id, _, _)| id == &mid)
            .map(|(_, _, en)| en)?;
        let fnames = [
            format!("{name_en}.png"),
            format!("{mid}.png"),
            format!("{name_en}.jpg"),
            format!("{mid}.jpg"),
            format!("{name_en}.webp"),
            format!("{mid}.webp"),
        ];
        let mut candidates: Vec<PathBuf> = Vec::new();
        for fnm in &fnames {
            candidates.push(self.workspace_root.join("Import").join("지도").join(fnm));
        }
        if let Some(db_dir) = self.db_path.parent() {
            for fnm in &fnames {
                candidates.push(db_dir.join("maps").join(fnm));
            }
        }
        if let Some(la) = std::env::var_os("LOCALAPPDATA") {
            let dir_name = if self.spec.storage_dir_name.trim().is_empty() {
                format!("PlayAssistant_{}", self.spec.game_id)
            } else {
                self.spec.storage_dir_name.clone()
            };
            let la_maps = PathBuf::from(la).join(dir_name).join("maps");
            for fnm in &fnames {
                candidates.push(la_maps.join(fnm));
            }
        }
        if let Ok(exe_p) = std::env::current_exe() {
            let mut cur = exe_p.parent();
            for _ in 0..4 {
                if let Some(dir) = cur {
                    for fnm in &fnames {
                        candidates.push(dir.join("Import").join("지도").join(fnm));
                    }
                    cur = dir.parent();
                } else {
                    break;
                }
            }
        }
        if let Some(found) = candidates.into_iter().find(|p| {
            p.is_file()
                && fs::read(p)
                    .map(|b| is_valid_raster_image_bytes(&b))
                    .unwrap_or(false)
        }) {
            return Some(found);
        }

        // Clean-PC / Corrupt-Cache Standalone Fallback: materialize embedded full-res map asset from EXE RAM
        // into `<db_dir>/maps/<mid>.<ext>` (NEVER overwriting user-supplied files outside `<db_dir>/maps/`!)
        for ext in ["jpg", "png", "webp"] {
            let emb_key = format!("map_assets/{}/{mid}.{ext}", self.spec.game_id);
            if let Some(bytes) = crate::game_pack::get_embedded_asset(&emb_key) {
                let target_dir = self
                    .db_path
                    .parent()
                    .map(|p| p.join("maps"))
                    .unwrap_or_else(|| std::env::temp_dir().join("PlayAssistant_maps"));
                let _ = fs::create_dir_all(&target_dir);
                let out_path = target_dir.join(format!("{mid}.{ext}"));
                if out_path.is_file()
                    && fs::read(&out_path)
                        .map(|b| b.len() == bytes.len() && is_valid_raster_image_bytes(&b))
                        .unwrap_or(false)
                {
                    return Some(out_path);
                }
                let tmp_path = target_dir.join(format!(
                    "{mid}.{ext}.tmp.{}",
                    std::process::id()
                ));
                if fs::write(&tmp_path, bytes).is_ok() {
                    if fs::rename(&tmp_path, &out_path).is_ok() || out_path.is_file() {
                        let _ = fs::remove_file(&tmp_path);
                        return Some(out_path);
                    }
                    let _ = fs::remove_file(&tmp_path);
                }
            }
        }
        None
    }

    pub fn get_embedded_map_image_bytes(&self, map_id: &str) -> Option<(&'static [u8], &'static [u8])> {
        let mid = map_id.trim().to_lowercase();
        for (ext, mime) in [
            ("jpg", &b"image/jpeg"[..]),
            ("png", &b"image/png"[..]),
            ("webp", &b"image/webp"[..]),
        ] {
            let emb_key = format!("map_assets/{}/{mid}.{ext}", self.spec.game_id);
            if let Some(bytes) = crate::game_pack::get_embedded_asset(&emb_key) {
                return Some((bytes, mime));
            }
        }
        None
    }

    pub fn save_map_pin_override(
        &self,
        map_id: &str,
        pin_id: &str,
        quest_id: &str,
        nx: f64,
        ny: f64,
        label: &str,
    ) -> Result<(), String> {
        let mid = map_id.trim().to_lowercase();
        let map_key = self
            .declared_maps()
            .into_iter()
            .find(|(id, _, _)| id == &mid)
            .map(|(_, _, en)| en)
            .unwrap_or_else(|| mid.replace('_', " "));
        let target_rq = if !pin_id.trim().is_empty() {
            pin_id.trim()
        } else {
            quest_id.trim()
        };
        if target_rq.is_empty() {
            return Err("pin_id 또는 quest_id가 필요합니다.".into());
        }
        let pid = self.active_profile().profile_id;
        let cnx = nx.clamp(0.0, 1.0);
        let cny = ny.clamp(0.0, 1.0);
        let _ = self.conn.execute(
            "DELETE FROM HA_MapBookmark WHERE profile_id=?1 AND LOWER(map_key)=LOWER(?2) AND related_quest_id=?3",
            params![pid, map_key, target_rq],
        );
        self.conn
            .execute(
                "INSERT INTO HA_MapBookmark(profile_id, map_key, category, label, color_hex, pos_x, pos_y, related_quest_id, memo, source)
                 VALUES(?1, ?2, 'quest', ?3, '#53F291', ?4, ?5, ?6, '웹 1클릭 핀 보정', 'user_calibrated')",
                params![pid, map_key, label.trim(), cnx, cny, target_rq],
            )
            .map_err(|e| format!("핀 보정 저장 실패: {e}"))?;
        self.bump_revision();
        Ok(())
    }

    pub fn reset_map_pin_override(&self, map_id: &str, pin_id: &str, quest_id: &str) -> usize {
        let mid = map_id.trim().to_lowercase();
        let map_key = self
            .declared_maps()
            .into_iter()
            .find(|(id, _, _)| id == &mid)
            .map(|(_, _, en)| en)
            .unwrap_or_else(|| mid.replace('_', " "));
        let pid = self.active_profile().profile_id;
        let deleted = if !pin_id.trim().is_empty() {
            self.conn
                .execute(
                    "DELETE FROM HA_MapBookmark WHERE profile_id=?1 AND LOWER(map_key)=LOWER(?2) AND related_quest_id=?3",
                    params![pid, map_key, pin_id.trim()],
                )
                .unwrap_or(0)
        } else if !quest_id.trim().is_empty() {
            let pref = format!("{mid}:{}#%", quest_id.trim());
            self.conn
                .execute(
                    "DELETE FROM HA_MapBookmark WHERE profile_id=?1 AND LOWER(map_key)=LOWER(?2) AND (related_quest_id=?3 OR related_quest_id LIKE ?4)",
                    params![pid, map_key, quest_id.trim(), pref],
                )
                .unwrap_or(0)
        } else {
            0
        };
        if deleted > 0 {
            self.bump_revision();
        }
        deleted
    }

    pub fn add_temp_waypoint(&mut self, map_id: &str, nx: f64, ny: f64, label: &str) -> TempWaypoint {
        let mid = map_id.trim().to_lowercase();
        let order_num = self.temp_waypoints.iter().filter(|t| t.map_id == mid).count() + 1;
        let is_primary = order_num == 1;
        let id = self.next_temp_id;
        self.next_temp_id += 1;
        let wp = TempWaypoint {
            temp_id: id,
            map_id: mid.clone(),
            nx: nx.clamp(0.0, 1.0),
            ny: ny.clamp(0.0, 1.0),
            label: if label.trim().is_empty() {
                format!("내 핑 {order_num}")
            } else {
                label.trim().to_string()
            },
            symbol: "◈".into(),
            color_hex: "#FF4757".into(),
            order_num,
            is_primary,
        };
        self.active_map_id = mid;
        self.temp_waypoints.push(wp.clone());
        self.bump_revision();
        wp
    }

    pub fn remove_temp_waypoint(&mut self, temp_id: i64) -> bool {
        let Some(pos) = self.temp_waypoints.iter().position(|t| t.temp_id == temp_id) else {
            return false;
        };
        let removed_map = self.temp_waypoints.remove(pos).map_id;
        let mut ord = 1usize;
        for wp in &mut self.temp_waypoints {
            if wp.map_id == removed_map {
                let was_auto = wp.label == format!("내 핑 {}", wp.order_num)
                    || wp.label == format!("임시 #{}", wp.order_num);
                wp.order_num = ord;
                wp.is_primary = ord == 1;
                if was_auto {
                    wp.label = format!("내 핑 {ord}");
                }
                ord += 1;
            }
        }
        self.bump_revision();
        true
    }

    pub fn clear_temp_waypoints(&mut self, map_id: Option<&str>) -> usize {
        let before = self.temp_waypoints.len();
        if let Some(m) = map_id.map(str::trim).filter(|s| !s.is_empty()) {
            let mid = m.to_lowercase();
            self.temp_waypoints.retain(|t| t.map_id != mid);
        } else {
            self.temp_waypoints.clear();
        }
        let removed = before.saturating_sub(self.temp_waypoints.len());
        if removed > 0 {
            self.bump_revision();
        }
        removed
    }

    pub fn add_user_bookmark(
        &self,
        map_id: &str,
        category: &str,
        label: &str,
        color_hex: &str,
        nx: f64,
        ny: f64,
        memo: &str,
    ) -> Result<i64, String> {
        let mid = map_id.trim().to_lowercase();
        let map_key = self
            .declared_maps()
            .into_iter()
            .find(|(id, _, _)| id == &mid)
            .map(|(_, _, en)| en)
            .unwrap_or_else(|| mid.replace('_', " "));
        let pid = self.active_profile().profile_id;
        let cat = if category.trim().is_empty() {
            "bookmark"
        } else {
            category.trim()
        };
        let col = if color_hex.trim().is_empty() {
            "#FF4757"
        } else {
            color_hex.trim()
        };
        let lbl = if label.trim().is_empty() {
            "내 거점 핑"
        } else {
            label.trim()
        };
        self.conn
            .execute(
                "INSERT INTO HA_MapBookmark(profile_id, map_key, category, label, color_hex, pos_x, pos_y, memo, source)
                 VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, 'user_bookmark')",
                params![
                    pid,
                    map_key,
                    cat,
                    lbl,
                    col,
                    nx.clamp(0.0, 1.0),
                    ny.clamp(0.0, 1.0),
                    memo.trim()
                ],
            )
            .map_err(|e| format!("영구 북마크 저장 실패: {e}"))?;
        let id = self.conn.last_insert_rowid();
        self.bump_revision();
        Ok(id)
    }

    pub fn delete_user_bookmark(&self, bookmark_id: i64) -> usize {
        let n = self
            .conn
            .execute(
                "DELETE FROM HA_MapBookmark WHERE bookmark_id=?1 AND source='user_bookmark'",
                params![bookmark_id],
            )
            .unwrap_or(0);
        if n > 0 {
            self.bump_revision();
        }
        n
    }

    pub fn get_weapon_preference(&self, profile_id: i64) -> String {
        let key = format!("profile.weapon_pref.p{profile_id}");
        let raw = self.get_setting(&key, "auto");
        match raw.trim() {
            "2h_melee" | "1h_melee" | "2h_ranged" | "1h_ranged" | "noncombat" => raw.trim().to_string(),
            _ => "auto".into(),
        }
    }

    pub fn set_weapon_preference(&self, profile_id: i64, weapon_pref: &str) {
        let clean = match weapon_pref.trim() {
            "2h_melee" | "1h_melee" | "2h_ranged" | "1h_ranged" | "noncombat" => weapon_pref.trim(),
            _ => "auto",
        };
        let key = format!("profile.weapon_pref.p{profile_id}");
        self.set_setting(&key, clean);
    }

    pub(crate) fn adapt_steps_for_weapon_preference(
        &self,
        raw_steps: &[Value],
        weapon_pref: &str,
        skill_meta: &HashMap<String, Value>,
    ) -> Vec<Value> {
        if weapon_pref == "auto" || weapon_pref.is_empty() {
            return raw_steps.to_vec();
        }
        let Some(adapters) = self.bundle.growth_seed.get("weapon_step_adapters") else {
            return raw_steps.to_vec();
        };
        let combat_branches: HashSet<&str> = adapters
            .get("combat_branches")
            .and_then(Value::as_array)
            .map(|a| a.iter().filter_map(Value::as_str).collect())
            .unwrap_or_default();

        if weapon_pref == "noncombat" {
            let keep_set: HashSet<&str> = adapters
                .get("noncombat_core_keep")
                .and_then(Value::as_array)
                .map(|a| a.iter().filter_map(Value::as_str).collect())
                .unwrap_or_default();
            let mut out = Vec::new();
            let mut ord = 1i64;
            for s in raw_steps {
                let Some(arr) = s.as_array() else { continue };
                if arr.len() < 4 {
                    continue;
                }
                let sid = arr[1].as_str().unwrap_or("");
                let br = skill_meta
                    .get(sid)
                    .and_then(|v| v.get("branch"))
                    .and_then(Value::as_str)
                    .unwrap_or("");
                if combat_branches.contains(br) && !keep_set.contains(sid) {
                    continue;
                }
                out.push(json!([ord, sid, arr[2], arr[3]]));
                ord += 1;
            }
            return out;
        }

        let swap_map = adapters
            .get("swap_maps")
            .and_then(|m| m.get(weapon_pref))
            .and_then(Value::as_object);
        let supplement = adapters
            .get("supplement_blocks")
            .and_then(|m| m.get(weapon_pref))
            .and_then(Value::as_array);

        let mut seen_sids: HashSet<String> = HashSet::new();
        let mut adapted: Vec<Value> = Vec::new();
        let mut swapped_count = 0usize;
        let mut combat_pts = 0i64;
        let mut ord = 1i64;

        for s in raw_steps {
            let Some(arr) = s.as_array() else { continue };
            if arr.len() < 4 {
                continue;
            }
            let orig_sid = arr[1].as_str().unwrap_or("");
            let (next_sid, next_tgt, next_rsn) = if let Some(rep) =
                swap_map.and_then(|m| m.get(orig_sid)).and_then(Value::as_array)
            {
                if rep.len() >= 3 {
                    swapped_count += 1;
                    (
                        rep[0].as_str().unwrap_or(orig_sid),
                        rep[1].as_i64().unwrap_or_else(|| arr[2].as_i64().unwrap_or(1)),
                        rep[2].as_str().unwrap_or_else(|| arr[3].as_str().unwrap_or("")),
                    )
                } else {
                    (orig_sid, arr[2].as_i64().unwrap_or(1), arr[3].as_str().unwrap_or(""))
                }
            } else {
                (orig_sid, arr[2].as_i64().unwrap_or(1), arr[3].as_str().unwrap_or(""))
            };

            let br = skill_meta
                .get(next_sid)
                .and_then(|v| v.get("branch"))
                .and_then(Value::as_str)
                .unwrap_or("");
            if combat_branches.contains(br) {
                combat_pts += next_tgt.max(0);
            }
            seen_sids.insert(next_sid.to_string());
            adapted.push(json!([ord, next_sid, next_tgt, next_rsn]));
            ord += 1;
        }

        // On hybrid/carry/economy builds (`combat_pts < 12`), append the user's chosen weapon block cleanly
        if combat_pts < 12 && swapped_count <= 1 {
            if let Some(supp_arr) = supplement {
                for sup in supp_arr {
                    let Some(sa) = sup.as_array() else { continue };
                    if sa.len() < 3 {
                        continue;
                    }
                    let ssid = sa[0].as_str().unwrap_or("");
                    if ssid.is_empty() || seen_sids.contains(ssid) {
                        continue;
                    }
                    seen_sids.insert(ssid.to_string());
                    adapted.push(json!([
                        ord,
                        ssid,
                        sa[1].as_i64().unwrap_or(1),
                        sa[2].as_str().unwrap_or("")
                    ]));
                    ord += 1;
                }
            }
        }
        adapted
    }

    pub fn build_games_hub_json(&self, include_templates: bool) -> Value {
        let cfg = load_launcher_config();
        let packs = discover_game_packs(&self.workspace_root, include_templates);
        let mut active_ack = true;
        let list: Vec<Value> = packs
            .into_iter()
            .map(|(sp, _)| {
                let ack_ver = cfg.acknowledged_policies.get(&sp.game_id).cloned().unwrap_or_default();
                let consented = sp.safety.policy_version.is_empty()
                    || ack_ver == sp.safety.policy_version
                    || cfg.skip_hub_on_startup;
                let is_act = sp.game_id == self.spec.game_id;
                if is_act {
                    active_ack = consented;
                }
                json!({
                    "game_id": sp.game_id,
                    "display_name": sp.display_name,
                    "app_title_prefix": sp.app_title_prefix,
                    "currency_symbol": sp.currency.base_unit_symbol,
                    "overlay_permitted": sp.overlay_permitted(),
                    "overlay_policy": sp.safety.overlay_policy,
                    "risk_level": sp.safety.risk_level,
                    "genre": sp.safety.genre,
                    "anti_cheat_name": sp.safety.anti_cheat_name,
                    "safety_summary_ko": sp.safety.summary_ko,
                    "safety_warnings": sp.safety.bullet_warnings,
                    "is_active": is_act,
                    "consented": consented,
                    "acknowledged": consented,
                    "safety": sp.safety,
                    "capabilities": sp.capabilities,
                })
            })
            .collect();
        json!({
            "active_game_id": self.spec.game_id,
            "active_acknowledged": active_ack,
            "must_show_hub": !active_ack && !cfg.skip_hub_on_startup,
            "active_item_count": self.cached_items.len(),
            "has_starter_catalog": true,
            "launcher_config": cfg,
            "games": list,
            "packs": list,
        })
    }

    pub fn acknowledge_safety_hub(&self, game_id: &str, skip_hub: Option<bool>) -> Value {
        let mut cfg = load_launcher_config();
        let packs = discover_game_packs(&self.workspace_root, false);
        if let Some((sp, _)) = packs.into_iter().find(|(s, _)| s.game_id == game_id) {
            let ver = if sp.safety.policy_version.is_empty() {
                "v1".to_string()
            } else {
                sp.safety.policy_version.clone()
            };
            cfg.acknowledged_policies.insert(sp.game_id, ver);
        }
        if let Some(sk) = skip_hub {
            cfg.skip_hub_on_startup = sk;
        }
        save_launcher_config(&cfg);
        self.build_games_hub_json(false)
    }

    fn merge_starter_vision_blobs(&self) -> (String, String, String, String) {
        let user_sq_raw = self.get_setting("vision_v2.templates.v1", "[]");
        let user_wd_raw = self.get_setting("vision_v2.wide_templates.v1", "[]");
        let user_tt_raw = self.get_setting("slot.tooltips.v1", "{}");
        let user_ic_raw = self.get_setting("slot.icons.v1", "{}");

        let starter = &self.bundle.starter_icon_templates;
        if starter.is_null() {
            return (user_sq_raw, user_wd_raw, user_tt_raw, user_ic_raw);
        }

        let ignored_ids: HashSet<String> = serde_json::from_str::<Vec<String>>(
            &self.get_setting("vision_v2.ignored_starter_ids.v1", "[]"),
        )
        .unwrap_or_default()
        .into_iter()
        .collect();

        // Merge square templates (user-learned first, starter baseline for any unlearned item)
        let sq_merged = if let Some(st_sq) = starter.get("square_templates").and_then(Value::as_array) {
            let mut arr: Vec<Value> = serde_json::from_str(&user_sq_raw).unwrap_or_default();
            let mut user_item_cnt: HashMap<String, usize> = HashMap::new();
            let mut seen_t: HashSet<String> = HashSet::new();
            for row in &arr {
                if let Some(id) = row.get("id").and_then(Value::as_str) {
                    *user_item_cnt.entry(id.to_string()).or_insert(0) += 1;
                }
                if let Some(t) = row.get("t").and_then(Value::as_str) {
                    seen_t.insert(t.to_string());
                }
            }
            for row in st_sq {
                let Some(id) = row.get("id").and_then(Value::as_str) else { continue };
                let Some(t) = row.get("t").and_then(Value::as_str) else { continue };
                if ignored_ids.contains(id) || user_item_cnt.contains_key(id) || !seen_t.insert(t.to_string()) {
                    continue;
                }
                arr.push(row.clone());
            }
            serde_json::to_string(&arr).unwrap_or(user_sq_raw)
        } else {
            user_sq_raw
        };

        // Merge wide templates (user-learned first, starter baseline for unlearned weapons/armor)
        let wd_merged = if let Some(st_wd) = starter.get("wide_templates").and_then(Value::as_array) {
            let mut arr: Vec<Value> = serde_json::from_str(&user_wd_raw).unwrap_or_default();
            let mut user_item_cnt: HashMap<String, usize> = HashMap::new();
            let mut seen_t: HashSet<String> = HashSet::new();
            for row in &arr {
                if let Some(id) = row.get("id").and_then(Value::as_str) {
                    *user_item_cnt.entry(id.to_string()).or_insert(0) += 1;
                }
                if let Some(t) = row.get("t").and_then(Value::as_str) {
                    seen_t.insert(t.to_string());
                }
            }
            for row in st_wd {
                let Some(id) = row.get("id").and_then(Value::as_str) else { continue };
                let Some(t) = row.get("t").and_then(Value::as_str) else { continue };
                if ignored_ids.contains(id) || user_item_cnt.contains_key(id) || !seen_t.insert(t.to_string()) {
                    continue;
                }
                arr.push(row.clone());
            }
            serde_json::to_string(&arr).unwrap_or(user_wd_raw)
        } else {
            user_wd_raw
        };

        // Merge 75-byte tooltip icon digests (user overrides starter on same hex digest)
        let tt_merged = if let Some(st_tt) = starter.get("tooltip_75b").and_then(Value::as_object) {
            let mut map: serde_json::Map<String, Value> =
                serde_json::from_str(&user_tt_raw).unwrap_or_default();
            for (hkey, iid_val) in st_tt {
                if let Some(iid) = iid_val.as_str() {
                    if !ignored_ids.contains(iid) && !map.contains_key(hkey) {
                        map.insert(hkey.clone(), Value::String(iid.to_string()));
                    }
                }
            }
            serde_json::to_string(&Value::Object(map)).unwrap_or(user_tt_raw)
        } else {
            user_tt_raw
        };

        (sq_merged, wd_merged, tt_merged, user_ic_raw)
    }

    /// Read raw JSON setting blobs (`vision_v2.templates.v1`, `vision_v2.wide_templates.v1`, `slot.tooltips.v1`, `slot.icons.v1`)
    /// merged with bundled anonymized starter descriptors so clean-PC users recognize items on Day 1!
    pub fn load_learned_vision_blobs(&self) -> (String, String, String) {
        let (sq, wd, tt, _) = self.merge_starter_vision_blobs();
        (sq, wd, tt)
    }

    pub fn load_all_learned_vision_blobs(&self) -> (String, String, String, String) {
        self.merge_starter_vision_blobs()
    }

    /// Persist a newly OCR-confirmed hover icon template into SQLite (`vision_v2.templates.v1` / `wide_templates.v1`).
    pub fn learn_hover_template(&self, item_id: &str, encoded_t: &str, is_wide: bool) -> bool {
        matches!(
            self.learn_hover_template_outcome(item_id, encoded_t, is_wide),
            TeachTemplateOutcome::Saved
        )
    }

    pub fn learn_hover_template_outcome(
        &self,
        item_id: &str,
        encoded_t: &str,
        is_wide: bool,
    ) -> TeachTemplateOutcome {
        self.learn_hover_template_outcome_ex(item_id, encoded_t, is_wide, false)
    }

    pub fn learn_hover_template_outcome_ex(
        &self,
        item_id: &str,
        encoded_t: &str,
        is_wide: bool,
        manual_override: bool,
    ) -> TeachTemplateOutcome {
        let iid = item_id.trim();
        let enc = encoded_t.trim();
        if iid.is_empty() || enc.is_empty() {
            return TeachTemplateOutcome::Invalid;
        }
        let is_shared_scroll = iid.starts_with("ID_Rec_") || iid.starts_with("ID_Lore_");
        let key = if is_wide {
            "vision_v2.wide_templates.v1"
        } else {
            "vision_v2.templates.v1"
        };
        let mut arr: Vec<Value> =
            serde_json::from_str(&self.get_setting(key, "[]")).unwrap_or_default();
        let mut same_id_cnt = 0usize;
        let mut conflict_idx: Option<(usize, String)> = None;
        for (idx, row) in arr.iter().enumerate() {
            let row_id = row.get("id").and_then(Value::as_str).unwrap_or("");
            if row_id == iid {
                same_id_cnt += 1;
            }
            if row.get("t").and_then(Value::as_str) == Some(enc) {
                if row_id == iid {
                    return TeachTemplateOutcome::AlreadyLearned;
                }
                conflict_idx = Some((idx, row_id.to_string()));
                break;
            }
        }
        if let Some((c_idx, prev_id)) = conflict_idx {
            let prev_is_scroll = prev_id.starts_with("ID_Rec_") || prev_id.starts_with("ID_Lore_");
            if manual_override && !is_shared_scroll && !prev_is_scroll {
                arr[c_idx] = json!({"id": iid, "t": enc});
                if let Ok(serialized) = serde_json::to_string(&arr) {
                    self.set_setting(key, &serialized);
                    return TeachTemplateOutcome::ReboundConflict(prev_id);
                }
            }
            return TeachTemplateOutcome::ConflictHeld(prev_id);
        }
        if is_shared_scroll {
            // Shared recipe/lore scroll artwork collides across hundreds of blueprints; rely on hover OCR
            return TeachTemplateOutcome::ConflictHeld("shared_scroll_artwork".into());
        }
        if same_id_cnt >= 4 {
            return TeachTemplateOutcome::LimitReached;
        }
        arr.push(json!({"id": iid, "t": enc}));
        if let Ok(serialized) = serde_json::to_string(&arr) {
            self.set_setting(key, &serialized);
            return TeachTemplateOutcome::Saved;
        }
        TeachTemplateOutcome::Invalid
    }

    /// Record a live stash/bag grid scan (`F4` or Web UI `[창고 스캔]`) into staging preview + 2D mirror board.
    pub fn record_scanned_inventory(
        &mut self,
        place: &str,
        reset_pages: bool,
        observed_items: Vec<(String, i64, usize, f32)>,
        mirror_board: Value,
    ) -> Value {
        let pid = self.active_profile().profile_id;
        let norm_place = if place == "bag" { "bag" } else { "stash" };
        if reset_pages
            || self.stash_sync_profile_id != pid
            || self.stash_sync_place != norm_place
        {
            self.stash_sync_profile_id = pid;
            self.stash_sync_place = norm_place.to_string();
            self.stash_sync_pages = 0;
            self.stash_sync_observed.clear();
        }
        if !observed_items.is_empty() {
            let mut live_db_qty: HashMap<String, i64> = HashMap::new();
            if let Ok(mut stmt) = self.conn.prepare(
                "SELECT item_id, owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND location=?2",
            ) {
                if let Ok(rows) = stmt.query_map(params![pid, norm_place], |r| {
                    Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
                }) {
                    for (iid, q) in rows.flatten() {
                        live_db_qty.insert(iid, q);
                    }
                }
            }
            self.stash_sync_pages = if reset_pages {
                1
            } else {
                self.stash_sync_pages.saturating_add(1)
            };
            for (iid, qty, stacks, score) in observed_items {
                let base_q = live_db_qty.get(&iid).copied();
                let entry = self
                    .stash_sync_observed
                    .entry(iid)
                    .or_insert((0, 0, score, base_q));
                entry.0 += qty.max(1);
                entry.1 += stacks.max(1);
                entry.2 = entry.2.min(score);
            }
        }
        self.mirror_board = mirror_board;
        self.bump_revision();
        self.build_stash_sync_preview_json()
    }

    fn mirror_cell_similarity(a: &StitchedMirrorCell, b: &StitchedMirrorCell) -> f32 {
        if a.state == "occluded" || b.state == "occluded" {
            return 0.5;
        }
        if a.state == "empty" && b.state == "empty" {
            return 1.0;
        }
        if a.state == "empty" || b.state == "empty" {
            return -2.2;
        }
        if let (Some(ia), Some(ib)) = (&a.item_id, &b.item_id) {
            if ia == ib {
                return if a.qty == b.qty { 2.0 } else { 1.25 };
            }
            return -2.0;
        }
        // Visual dHash fallback for unidentified `?` cells across scrolled pages!
        if a.visual_sig64 != 0 && b.visual_sig64 != 0 {
            let hd = (a.visual_sig64 ^ b.visual_sig64).count_ones();
            if hd <= 8 {
                return 1.8;
            }
            if hd <= 14 {
                return 1.1;
            }
            if hd >= 24 {
                return -1.8;
            }
        }
        -0.5
    }

    fn merge_overlapping_cell(prev: &StitchedMirrorCell, next: &StitchedMirrorCell) -> StitchedMirrorCell {
        // Prefer identified & non-occluded cell with higher score
        let rank = |c: &StitchedMirrorCell| -> (u8, i32) {
            let tier = match c.state.as_str() {
                "item" => 4,
                "scroll" => 3,
                "unknown" => 2,
                "empty" => 1,
                _ => 0, // occluded
            };
            (tier, (c.score * 1000.0) as i32)
        };
        if rank(next) >= rank(prev) {
            next.clone()
        } else {
            prev.clone()
        }
    }

    fn stitch_scrollable_rows(
        prev: &mut StitchedMirrorGrid,
        new_rows: Vec<Vec<StitchedMirrorCell>>,
    ) -> (usize, usize) {
        if prev.rows.is_empty() || new_rows.is_empty() {
            let added = new_rows.len();
            prev.rows = new_rows;
            prev.stitched_pages = 1;
            prev.last_overlap_rows = 0;
            return (0, added);
        }
        let pr = prev.rows.len();
        let nr = new_rows.len();
        let max_ov = pr.min(nr);
        let cols = prev.cols.max(1);

        let score_pair = |a_slice: &[Vec<StitchedMirrorCell>], b_slice: &[Vec<StitchedMirrorCell>]| -> (f32, usize) {
            let mut total = 0.0f32;
            let mut occ_pairs = 0usize;
            for (ra, rb) in a_slice.iter().zip(b_slice.iter()) {
                for (ca, cb) in ra.iter().zip(rb.iter()) {
                    total += Self::mirror_cell_similarity(ca, cb);
                    if ca.state != "empty" || cb.state != "empty" {
                        occ_pairs += 1;
                    }
                }
            }
            let avg = total / ((a_slice.len() * cols).max(1) as f32);
            (avg, occ_pairs)
        };

        // 1. Check exact bottom overlap (user scrolled DOWN, or re-scanned same viewport when ov == nr!)
        let mut best_down: Option<(usize, f32)> = None;
        for ov in (1..=max_ov).rev() {
            let (avg, occ_p) = score_pair(&prev.rows[pr - ov..pr], &new_rows[0..ov]);
            let min_avg = if ov == 1 { 1.15 } else { 0.72 };
            if avg >= min_avg && (occ_p >= 2 || ov >= 2) {
                let weighted = avg + (ov as f32) * 0.04;
                if best_down.is_none_or(|(_, bw)| weighted > bw) {
                    best_down = Some((ov, weighted));
                }
            }
        }

        if let Some((ov, _)) = best_down {
            // Merge overlapping tail rows in place, then append strictly new bottom rows!
            for i in 0..ov {
                let pi = pr - ov + i;
                for c in 0..cols.min(prev.rows[pi].len()).min(new_rows[i].len()) {
                    prev.rows[pi][c] = Self::merge_overlapping_cell(&prev.rows[pi][c], &new_rows[i][c]);
                }
            }
            let added = nr.saturating_sub(ov);
            for row in new_rows.into_iter().skip(ov) {
                prev.rows.push(row);
            }
            if added > 0 {
                prev.stitched_pages = prev.stitched_pages.saturating_add(1);
            }
            prev.last_overlap_rows = ov;
            return (ov, added);
        }

        // 2. Check top overlap (user scrolled UP!)
        let mut best_up: Option<(usize, f32)> = None;
        for ov in (1..=max_ov).rev() {
            let (avg, occ_p) = score_pair(&new_rows[nr - ov..nr], &prev.rows[0..ov]);
            let min_avg = if ov == 1 { 1.15 } else { 0.72 };
            if avg >= min_avg && (occ_p >= 2 || ov >= 2) {
                let weighted = avg + (ov as f32) * 0.04;
                if best_up.is_none_or(|(_, bw)| weighted > bw) {
                    best_up = Some((ov, weighted));
                }
            }
        }

        if let Some((ov, _)) = best_up {
            let added = nr.saturating_sub(ov);
            let mut prefix: Vec<Vec<StitchedMirrorCell>> = new_rows[0..added].to_vec();
            for i in 0..ov {
                for c in 0..cols.min(prev.rows[i].len()).min(new_rows[added + i].len()) {
                    prev.rows[i][c] =
                        Self::merge_overlapping_cell(&prev.rows[i][c], &new_rows[added + i][c]);
                }
            }
            prefix.append(&mut prev.rows);
            prev.rows = prefix;
            if added > 0 {
                prev.stitched_pages = prev.stitched_pages.saturating_add(1);
            }
            prev.last_overlap_rows = ov;
            return (ov, added);
        }

        // 3. Zero-overlap scroll jump -> append cleanly below (capped at 40 rows to stay sane)
        let added = new_rows.len();
        if prev.rows.len() + added <= 40 {
            prev.rows.extend(new_rows);
            prev.stitched_pages = prev.stitched_pages.saturating_add(1);
        } else {
            prev.rows = new_rows;
            prev.stitched_pages = 1;
        }
        prev.last_overlap_rows = 0;
        (0, added)
    }

    /// Record a full 2D scanned inventory snapshot with automatic Row-Overlap Scroll-Stitching
    /// across multiple stash/weapon-locker pages (ZERO double-counting on overlapping rows!)
    /// and unknown `?` patch caching for 1-click teaching!
    pub fn record_stitched_inventory_scan(
        &mut self,
        place: &str,
        reset_pages: bool,
        screen_type: &str,
        screen_ko: &str,
        source_ko: &str,
        elapsed_ms: u64,
        incoming_grids: Vec<StitchedMirrorGrid>,
        new_unknown_patches: Vec<(String, UnknownPatchCacheEntry)>,
    ) -> (Value, usize, usize) {
        let pid = self.active_profile().profile_id;
        let norm_place = if place == "bag" { "bag" } else { "stash" };
        let must_reset = reset_pages
            || self.stash_sync_profile_id != pid
            || self.stash_sync_place != norm_place
            || self.stitched_mirror_grids.is_empty();

        if must_reset {
            self.stash_sync_profile_id = pid;
            self.stash_sync_place = norm_place.to_string();
            self.stash_sync_pages = 1;
            self.stitched_mirror_grids.clear();
            self.unknown_patch_cache.clear();
        }

        // Store raw patches for `?` slots (capped at 200 in RAM)
        for (pk, entry) in new_unknown_patches {
            if self.unknown_patch_cache.len() >= 200 && !self.unknown_patch_cache.contains_key(&pk) {
                if let Some(first_k) = self.unknown_patch_cache.keys().next().cloned() {
                    self.unknown_patch_cache.remove(&first_k);
                }
            }
            self.unknown_patch_cache.insert(pk, entry);
        }

        let mut last_overlap = 0usize;
        let mut last_added_rows = 0usize;

        if must_reset {
            for mut g in incoming_grids {
                g.stitched_pages = 1;
                g.last_overlap_rows = 0;
                last_added_rows += g.rows.len();
                self.stitched_mirror_grids.push(g);
            }
        } else {
            for inc in incoming_grids {
                let is_scrollable = inc.region == "stash" || inc.region == "weapon_locker";
                if let Some(existing) = self
                    .stitched_mirror_grids
                    .iter_mut()
                    .find(|g| g.region == inc.region && g.cols == inc.cols)
                {
                    if is_scrollable {
                        let (ov, added) = Self::stitch_scrollable_rows(existing, inc.rows);
                        last_overlap = last_overlap.max(ov);
                        last_added_rows += added;
                    } else {
                        existing.rows = inc.rows;
                    }
                } else {
                    last_added_rows += inc.rows.len();
                    self.stitched_mirror_grids.push(inc);
                }
            }
            self.stash_sync_pages = self
                .stitched_mirror_grids
                .iter()
                .map(|g| g.stitched_pages)
                .max()
                .unwrap_or(1);
        }

        self.mirror_meta_screen_type = screen_type.to_string();
        self.mirror_meta_screen_ko = screen_ko.to_string();
        self.mirror_meta_source_ko = source_ko.to_string();
        self.mirror_meta_elapsed_ms = elapsed_ms;

        self.rebuild_mirror_and_observed_from_stitched();
        self.bump_revision();
        (self.build_stash_sync_preview_json(), last_overlap, last_added_rows)
    }

    pub fn clear_stitched_mirror(&mut self) -> Value {
        self.stitched_mirror_grids.clear();
        self.stash_sync_observed.clear();
        self.stash_sync_pages = 0;
        self.unknown_patch_cache.clear();
        self.mirror_board = json!({
            "enabled": self.mirror_enabled,
            "has_snapshot": false,
            "stitched_pages": 0,
            "grids": [],
        });
        self.bump_revision();
        self.mirror_board.clone()
    }

    /// Re-label EVERY stitched `?` cell matching `patch_key` (or matching `extra_matching_keys`)
    /// immediately after a 1-click user teach, updating Mirror Board & deduplicated sync totals live!
    pub fn apply_taught_unknown_patch(
        &mut self,
        patch_key: &str,
        item_id: &str,
        extra_matching_keys: &HashSet<String>,
    ) -> usize {
        let mut updated = 0usize;
        for g in &mut self.stitched_mirror_grids {
            for row in &mut g.rows {
                for cell in row.iter_mut() {
                    if cell.state == "unknown" {
                        let matches_key = cell.patch_key.as_deref().is_some_and(|pk| {
                            pk == patch_key || extra_matching_keys.contains(pk)
                        });
                        if matches_key {
                            cell.state = "item".into();
                            cell.item_id = Some(item_id.to_string());
                            cell.score = 0.99;
                            cell.patch_key = None;
                            cell.thumb_url = None;
                            updated += 1;
                        }
                    }
                }
            }
        }
        self.unknown_patch_cache.remove(patch_key);
        for k in extra_matching_keys {
            self.unknown_patch_cache.remove(k);
        }
        self.rebuild_mirror_and_observed_from_stitched();
        self.bump_revision();
        updated
    }

    /// Recompute BOTH `self.stash_sync_observed` (100% overlap-deduplicated!) AND `self.mirror_board` JSON
    /// directly from `self.stitched_mirror_grids`.
    pub fn rebuild_mirror_and_observed_from_stitched(&mut self) {
        if self.stitched_mirror_grids.is_empty() {
            self.mirror_board = json!({
                "enabled": self.mirror_enabled,
                "has_snapshot": false,
                "stitched_pages": 0,
                "grids": [],
            });
            return;
        }
        let pid = self.active_profile().profile_id;
        let norm_place = if self.stash_sync_place == "bag" { "bag" } else { "stash" };
        let target_regions: &[&str] = if norm_place == "stash" {
            &["stash", "weapon_locker"]
        } else {
            &["bag"]
        };

        let mut live_db_qty: HashMap<String, i64> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT item_id, owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND location=?2",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid, norm_place], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
            }) {
                for (iid, q) in rows.flatten() {
                    live_db_qty.insert(iid, q);
                }
            }
        }

        let evals = self.evaluate_all_items();
        let mut next_observed: HashMap<String, (i64, usize, f32, Option<i64>)> = HashMap::new();
        let mut grids_json = Vec::with_capacity(self.stitched_mirror_grids.len());
        let mut cnt_urgent = 0usize;
        let mut cnt_locked = 0usize;
        let mut cnt_future = 0usize;
        let mut cnt_valuable = 0usize;
        let mut cnt_cosmetic = 0usize;
        let mut cnt_profession = 0usize;
        let mut cnt_unknown = 0usize;

        for g in &self.stitched_mirror_grids {
            let mut occupied_cnt = 0usize;
            let mut identified_cnt = 0usize;
            let mut cells_json = Vec::with_capacity(g.rows.len() * g.cols);
            for row in &g.rows {
                for cell in row {
                    match cell.state.as_str() {
                        "occluded" => {
                            cells_json.push(json!({
                                "state": "occluded",
                                "is_wide": cell.is_wide,
                                "short_ko": "가림",
                                "detail_line": "툴팁에 가려진 슬롯 (기존 재고 보존)",
                            }));
                        }
                        "empty" => {
                            cells_json.push(json!({
                                "state": "empty",
                                "is_wide": cell.is_wide,
                            }));
                        }
                        "scroll" => {
                            occupied_cnt += 1;
                            identified_cnt += 1;
                            cells_json.push(json!({
                                "state": "item",
                                "is_wide": cell.is_wide,
                                "item_id": cell.item_id.clone().unwrap_or_default(),
                                "name_ko": "제작법 · 도안 두루마리",
                                "short_ko": "📜도안",
                                "qty": cell.qty.max(1),
                                "tag": "도안",
                                "color": "#C084FC",
                                "detail_line": "공용 양피지 도안 아이콘 (인게임 마우스 호버 시 정확한 도안명을 OCR로 판별합니다)",
                            }));
                        }
                        "item" => {
                            occupied_cnt += 1;
                            identified_cnt += 1;
                            let iid = cell.item_id.clone().unwrap_or_default();
                            let qty = cell.qty.max(1);
                            if target_regions.contains(&g.region.as_str()) && cell.score >= 0.785 && !iid.is_empty() {
                                let base_q = live_db_qty.get(&iid).copied();
                                let entry = next_observed
                                    .entry(iid.clone())
                                    .or_insert((0, 0, cell.score, base_q));
                                entry.0 += qty;
                                entry.1 += 1;
                                entry.2 = entry.2.min(cell.score);
                            }
                            let (name_ko, name_en) = self
                                .get_item_by_id(&iid)
                                .map(|it| {
                                    let ko = if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() };
                                    let en = if it.en.is_empty() { ko.clone() } else { it.en.clone() };
                                    (ko, en)
                                })
                                .unwrap_or_else(|| (iid.clone(), iid.clone()));
                            let short_ko: String = name_ko.chars().take(6).collect();
                            let short_en: String = name_en.chars().take(9).collect();
                            let ui_lang = self.ui_language();
                            if let Some(ev) = evals.get(&iid) {
                                if ev.locked {
                                    cnt_locked += 1;
                                }
                                match ev.tier.as_str() {
                                    "quest_essential" | "quest_uncertain" => cnt_urgent += 1,
                                    "future_quest" => cnt_future += 1,
                                    "valuable" => cnt_valuable += 1,
                                    "cosmetic" => cnt_cosmetic += 1,
                                    "profession" => cnt_profession += 1,
                                    _ => {}
                                }
                                let disp_name = if ui_lang == "ko" { name_ko.as_str() } else { name_en.as_str() };
                                let (tag_disp, head_disp, _) = localize_hover_verdict(ev, disp_name, &ui_lang);
                                let mirror_col = if ev.tier == "neutral" || ev.tier == "quest_ready" {
                                    String::new()
                                } else {
                                    ev.color_hex.clone()
                                };
                                cells_json.push(json!({
                                    "state": "item",
                                    "is_wide": cell.is_wide,
                                    "item_id": iid,
                                    "name_ko": name_ko,
                                    "name_en": name_en,
                                    "short_ko": short_ko,
                                    "short_en": short_en,
                                    "qty": qty,
                                    "tier": ev.tier,
                                    "tag": tag_disp,
                                    "color": mirror_col,
                                    "locked": ev.locked,
                                    "detail_line": format!("{} · {}", head_disp, self.spec.format_currency_lang(ev.unit_price, &ui_lang)),
                                }));
                            } else {
                                cells_json.push(json!({
                                    "state": "item",
                                    "is_wide": cell.is_wide,
                                    "item_id": iid,
                                    "name_ko": name_ko,
                                    "name_en": name_en,
                                    "short_ko": short_ko,
                                    "short_en": short_en,
                                    "qty": qty,
                                }));
                            }
                        }
                        _ => {
                            occupied_cnt += 1;
                            cnt_unknown += 1;
                            cells_json.push(json!({
                                "state": "unknown",
                                "is_wide": cell.is_wide,
                                "short_ko": "?",
                                "qty": cell.qty.max(1),
                                "patch_key": cell.patch_key.clone().unwrap_or_default(),
                                "thumb_url": cell.thumb_url.clone().unwrap_or_default(),
                                "detail_line": cell.detail_override.clone().unwrap_or_else(|| {
                                    "미학습 아이콘 — 클릭해 아이템을 선택하면 1클릭 영구 학습됩니다!".into()
                                }),
                            }));
                        }
                    }
                }
            }
            grids_json.push(json!({
                "region": g.region,
                "region_ko": g.region_ko,
                "rows": g.rows.len(),
                "cols": g.cols,
                "is_wide": g.is_wide,
                "stitched_pages": g.stitched_pages,
                "last_overlap_rows": g.last_overlap_rows,
                "occupied_count": occupied_cnt,
                "identified_count": identified_cnt,
                "cells": cells_json,
            }));
        }

        self.stash_sync_observed = next_observed;
        let max_pages = self
            .stitched_mirror_grids
            .iter()
            .map(|g| g.stitched_pages)
            .max()
            .unwrap_or(1);
        let max_rows = self
            .stitched_mirror_grids
            .iter()
            .filter(|g| g.region == "stash" || g.region == "weapon_locker")
            .map(|g| g.rows.len())
            .sum::<usize>();
        self.mirror_board = json!({
            "enabled": self.mirror_enabled,
            "has_snapshot": true,
            "screen_type": self.mirror_meta_screen_type,
            "screen_label_ko": self.mirror_meta_screen_ko,
            "source_label_ko": self.mirror_meta_source_ko,
            "elapsed_ms": self.mirror_meta_elapsed_ms,
            "stitched_pages": max_pages,
            "stitched_stash_rows": max_rows,
            "summary_counts": {
                "urgent_quest": cnt_urgent,
                "locked": cnt_locked,
                "future": cnt_future,
                "valuable": cnt_valuable,
                "cosmetic": cnt_cosmetic,
                "profession": cnt_profession,
                "unknown": cnt_unknown,
            },
            "grids": grids_json,
        });
    }

    pub fn build_stash_sync_preview_json(&self) -> Value {
        let prof = self.active_profile();
        let pid = prof.profile_id;
        let place = if self.stash_sync_place == "bag" {
            "bag"
        } else {
            "stash"
        };
        let place_ko = if place == "bag" { "가방" } else { "창고" };

        let mut prior_map: HashMap<String, i64> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT item_id, owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND location=?2",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid, place], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
            }) {
                for (iid, q) in rows.flatten() {
                    prior_map.insert(iid, q);
                }
            }
        }

        let mut candidates = Vec::new();
        let mut changed_cnt = 0usize;
        let mut conflict_cnt = 0usize;
        if self.stash_sync_profile_id == pid {
            for (iid, &(obs_qty, stack_cnt, min_sc, baseline_qty)) in &self.stash_sync_observed {
                let name_ko = self
                    .get_item_by_id(iid)
                    .map(|it| if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() })
                    .unwrap_or_else(|| iid.clone());
                let live_now = prior_map.get(iid).copied();
                let manual_modified = live_now != baseline_qty;
                if manual_modified {
                    conflict_cnt += 1;
                }
                let changed = !manual_modified && live_now != Some(obs_qty);
                if changed {
                    changed_cnt += 1;
                }
                candidates.push(json!({
                    "item_id": iid,
                    "name_ko": name_ko,
                    "place": place,
                    "before_qty": baseline_qty,
                    "live_qty": live_now,
                    "observed_qty": obs_qty,
                    "stack_count": stack_cnt,
                    "min_score": (min_sc * 1000.0).round() / 1000.0,
                    "changed": changed,
                    "manual_conflict": manual_modified,
                }));
            }
        }
        candidates.sort_by(|a, b| {
            let ca = a.get("changed").and_then(Value::as_bool).unwrap_or(false);
            let cb = b.get("changed").and_then(Value::as_bool).unwrap_or(false);
            cb.cmp(&ca).then_with(|| {
                a.get("name_ko")
                    .and_then(Value::as_str)
                    .cmp(&b.get("name_ko").and_then(Value::as_str))
            })
        });

        let can_commit = !candidates.is_empty() && changed_cnt > 0;
        let note = if candidates.is_empty() {
            "게임에서 창고·무기함·소지품을 연 뒤 F4(또는 [창고 스캔])를 누르세요.".to_string()
        } else if conflict_cnt > 0 {
            format!(
                "{place_ko} {}p 스캔됨 · 변경 {changed_cnt}종 · 스캔 후 수동 수정 보호 {conflict_cnt}종",
                self.stash_sync_pages.max(1)
            )
        } else {
            format!(
                "{place_ko} {}p 스캔됨 · 고신뢰 {}종 인식 (변경 {changed_cnt}종 · 미확인 항목 기존 재고 보존)",
                self.stash_sync_pages.max(1),
                candidates.len()
            )
        };

        json!({
            "profile_id": pid,
            "profile_tag": prof.display_tag,
            "place": place,
            "pages_merged": self.stash_sync_pages,
            "candidates": candidates,
            "changed_count": changed_cnt,
            "conflict_count": conflict_cnt,
            "can_commit": can_commit,
            "note": note,
        })
    }

    pub fn commit_stash_sync_checked(&mut self, body: &Value) -> Result<Value, ApiMutationError> {
        let pid = self.validate_mutation_context(body)?;
        if self.stash_sync_profile_id != pid || self.stash_sync_observed.is_empty() {
            return Err(ApiMutationError::BadRequest(
                "반영할 스캔 결과가 없습니다. 먼저 F4 또는 [창고 스캔]을 실행하세요.".into(),
            ));
        }
        let place = if self.stash_sync_place == "bag" {
            "bag".to_string()
        } else {
            "stash".to_string()
        };

        let mut prior_map: HashMap<String, (Option<i64>, Option<String>)> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT item_id, owned_qty, updated_at FROM HA_StashInventory WHERE profile_id=?1 AND location=?2",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid, place], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, i64>(1)?,
                    r.get::<_, String>(2)?,
                ))
            }) {
                for (iid, q, seen) in rows.flatten() {
                    prior_map.insert(iid, (Some(q), Some(seen)));
                }
            }
        }

        let batch_id = format!(
            "native_{pid}_{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_millis())
                .unwrap_or(0)
        );
        let mut applied_ids: Vec<(String, i64)> = Vec::new();
        let mut verified_sync_ids: Vec<String> = Vec::new();
        let mut held_conflicts: Vec<Value> = Vec::new();

        let tx = self
            .conn
            .transaction()
            .map_err(|e| ApiMutationError::Internal(format!("트랜잭션 시작 실패: {e}")))?;
        for (iid, &(obs_qty, _, _, baseline_qty)) in &self.stash_sync_observed {
            let (live_q, before_seen) = prior_map.get(iid).cloned().unwrap_or((None, None));
            if live_q != baseline_qty {
                held_conflicts.push(json!({
                    "item_id": iid,
                    "baseline_qty": baseline_qty,
                    "current_qty": live_q,
                    "observed_qty": obs_qty,
                    "reason": "스캔 이후 수동 수정된 최신 재고 보호",
                }));
                continue;
            }
            verified_sync_ids.push(iid.clone());
            if live_q == Some(obs_qty) {
                // Refresh `updated_at` and `source` on verified unchanged stash items so explicit re-scan promotes `StaleSyncRecord -> TrustedRecentSync`!
                let _ = tx.execute(
                    "UPDATE HA_StashInventory SET source='native_f4_scan', updated_at=datetime('now') WHERE profile_id=?1 AND item_id=?2 AND location=?3",
                    params![pid, iid, place],
                );
                continue;
            }
            tx.execute(
                "INSERT OR REPLACE INTO HA_InventoryChange(batch, profile_id, place, item_id, before_qty, before_seen, after_qty, seen, source, automatic, undone)
                 VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, datetime('now'), 'screen', 0, 0)",
                params![batch_id, pid, place, iid, live_q, before_seen, obs_qty],
            )
            .map_err(|e| ApiMutationError::Internal(format!("재고 변경 이력 기록 실패: {e}")))?;
            tx.execute(
                "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                 VALUES(?1, ?2, ?3, ?4, 'native_f4_scan', datetime('now'))",
                params![pid, iid, place, obs_qty],
            )
            .map_err(|e| ApiMutationError::Internal(format!("재고 동기화 반영 실패: {e}")))?;
            applied_ids.push((iid.clone(), obs_qty));
        }
        tx.commit()
            .map_err(|e| ApiMutationError::Internal(format!("재고 동기화 커밋 실패: {e}")))?;

        if place == "stash" && !verified_sync_ids.is_empty() {
            self.record_stash_items_synced(pid, &verified_sync_ids);
        }
        for (iid, obs_q) in &applied_ids {
            if let Some(entry) = self.stash_sync_observed.get_mut(iid) {
                entry.3 = Some(*obs_q);
            }
        }
        if !applied_ids.is_empty() || !verified_sync_ids.is_empty() {
            self.bump_revision();
        }

        let applied_cnt = applied_ids.len();
        let held_cnt = held_conflicts.len();
        Ok(json!({
            "ok": true,
            "batch": batch_id,
            "place": place,
            "applied_count": applied_cnt,
            "held_count": held_cnt,
            "held_conflicts": held_conflicts,
            "db_revision": self.current_db_revision(),
            "message": if held_cnt > 0 {
                format!("창고 스캔 {applied_cnt}종 반영 완료 · 수동 수정 보호 {held_cnt}종 보류")
            } else {
                format!("창고 스캔 {applied_cnt}종 반영 완료")
            },
            "preview": self.build_stash_sync_preview_json(),
        }))
    }

    pub fn commit_stash_sync(&mut self) -> Result<Value, String> {
        self.commit_stash_sync_checked(&json!({}))
            .map_err(|e| e.to_string())
    }

    pub fn undo_stash_sync_checked(&mut self, body: &Value) -> Result<Value, ApiMutationError> {
        let pid = self.validate_mutation_context(body)?;
        let expected_batch = body
            .get("expected_batch")
            .or_else(|| body.get("batch"))
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty());

        let latest_batch: Option<String> = self
            .conn
            .query_row(
                "SELECT batch FROM HA_InventoryChange
                 WHERE profile_id=?1 AND undone=0 AND source='screen'
                 ORDER BY seen DESC, rowid DESC LIMIT 1",
                params![pid],
                |r| r.get(0),
            )
            .optional()
            .map_err(|e| ApiMutationError::Internal(format!("스캔 이력 조회 실패: {e}")))?;
        let Some(batch_id) = latest_batch else {
            return Err(ApiMutationError::BadRequest(
                "되돌릴 최근 창고·가방 스캔 이력이 없습니다. (원정 정산 취소는 [직전 정산 되돌리기]를 사용하세요.)".into(),
            ));
        };
        if let Some(exp_b) = expected_batch {
            if exp_b != batch_id {
                return Err(ApiMutationError::Conflict(format!(
                    "취소 대상 스캔 배치가 일치하지 않습니다 (요청: '{exp_b}', 최신: '{batch_id}')."
                )));
            }
        }

        let mut rows_to_revert: Vec<(String, String, Option<i64>, i64)> = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT place, item_id, before_qty, after_qty FROM HA_InventoryChange
             WHERE batch=?1 AND profile_id=?2 AND undone=0 AND source='screen'",
        ) {
            if let Ok(rows) = stmt.query_map(params![batch_id, pid], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, Option<i64>>(2)?,
                    r.get::<_, i64>(3)?,
                ))
            }) {
                rows_to_revert.extend(rows.flatten());
            }
        }
        let tx = self
            .conn
            .transaction()
            .map_err(|e| ApiMutationError::Internal(format!("되돌리기 트랜잭션 실패: {e}")))?;
        let mut reverted = 0usize;
        let mut held_conflicts: Vec<Value> = Vec::new();
        let mut reverted_items: Vec<(String, Option<i64>)> = Vec::new();

        for (pl, iid, bq, aq) in rows_to_revert {
            let cur_live: Option<i64> = tx
                .query_row(
                    "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location=?3",
                    params![pid, iid, pl],
                    |r| r.get(0),
                )
                .optional()
                .map_err(|e| ApiMutationError::Internal(format!("되돌리기 현재 수량 확인 실패: {e}")))?;
            if cur_live != Some(aq) {
                held_conflicts.push(json!({
                    "item_id": iid,
                    "place": pl,
                    "batch_after_qty": aq,
                    "current_qty": cur_live,
                    "reason": "동기화 이후 수동 수정된 최신 수량 보호",
                }));
                continue;
            }
            match bq {
                Some(q) => {
                    tx.execute(
                        "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                         VALUES(?1, ?2, ?3, ?4, 'undo', datetime('now'))",
                        params![pid, iid, pl, q],
                    )
                    .map_err(|e| ApiMutationError::Internal(format!("되돌리기 재고 복원 실패: {e}")))?;
                }
                None => {
                    tx.execute(
                        "DELETE FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location=?3",
                        params![pid, iid, pl],
                    )
                    .map_err(|e| ApiMutationError::Internal(format!("되돌리기 재고 초기화 실패: {e}")))?;
                }
            }
            reverted += 1;
            reverted_items.push((iid, bq));
        }
        tx.execute(
            "UPDATE HA_InventoryChange SET undone=1 WHERE batch=?1 AND profile_id=?2",
            params![batch_id, pid],
        )
        .map_err(|e| ApiMutationError::Internal(format!("되돌리기 이력 상태 갱신 실패: {e}")))?;
        tx.commit()
            .map_err(|e| ApiMutationError::Internal(format!("되돌리기 반영 실패: {e}")))?;

        if self.stash_sync_profile_id == pid {
            for (iid, bq) in &reverted_items {
                if let Some(entry) = self.stash_sync_observed.get_mut(iid) {
                    entry.3 = *bq;
                }
            }
        }
        self.bump_revision();

        let held_cnt = held_conflicts.len();
        Ok(json!({
            "ok": true,
            "undone_batch": batch_id,
            "reverted_count": reverted,
            "held_count": held_cnt,
            "held_conflicts": held_conflicts,
            "db_revision": self.current_db_revision(),
            "message": if held_cnt > 0 {
                format!("창고 스캔 {reverted}종 되돌리기 완료 · 수동 수정 보호 {held_cnt}종 유지")
            } else {
                format!("창고 스캔 {reverted}종 되돌리기 완료")
            },
            "preview": self.build_stash_sync_preview_json(),
        }))
    }

    pub fn undo_stash_sync(&mut self) -> Result<Value, String> {
        self.undo_stash_sync_checked(&json!({}))
            .map_err(|e| e.to_string())
    }

    /// Return `canonical_id -> Vec<alias>` from `HA_CanonicalDictionary` for a given `entity_type`.
    pub fn load_dictionary_aliases(&self, entity_type: &str) -> HashMap<String, Vec<String>> {
        let mut out: HashMap<String, Vec<String>> = HashMap::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT canonical_id, name_en, name_ko_current, bilingual_display, aliases_json
             FROM HA_CanonicalDictionary WHERE entity_type=?1",
        ) {
            if let Ok(rows) = stmt.query_map(params![entity_type], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, String>(4)?,
                ))
            }) {
                for (cid, en, ko, bi, als_j) in rows.flatten() {
                    let entry = out.entry(cid).or_default();
                    for tok in [ko, en, bi] {
                        let t = tok.trim().to_string();
                        if !t.is_empty() && !entry.contains(&t) {
                            entry.push(t);
                        }
                    }
                    if let Ok(arr) = serde_json::from_str::<Vec<String>>(&als_j) {
                        for al in arr {
                            let t = al.trim().to_string();
                            if !t.is_empty() && !entry.contains(&t) {
                                entry.push(t);
                            }
                        }
                    }
                }
            }
        }
        out
    }

    pub fn user_skill_ranks_map(&self, profile_id: i64) -> HashMap<String, i64> {
        let mut map = HashMap::new();
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT skill_id, current_rank FROM HA_UserSkill WHERE profile_id=?1")
        {
            if let Ok(rows) = stmt.query_map(params![profile_id], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
            }) {
                for (sid, rk) in rows.flatten() {
                    map.insert(sid, rk.max(0));
                }
            }
        }
        map
    }

    pub fn set_mastery_points(&self, pts: i64) {
        let pid = self.active_profile().profile_id;
        let clamped = pts.clamp(0, 91);
        let _ = self.conn.execute(
            "UPDATE HA_UserProfile SET mastery_points=?1, updated_at=datetime('now') WHERE profile_id=?2",
            params![clamped, pid],
        );
        self.bump_revision();
    }

    pub fn ensure_custom_build_tables(&self) {
        let _ = self.conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS HA_Build(
                build_id TEXT PRIMARY KEY,
                profile_id INTEGER NOT NULL DEFAULT 0,
                name TEXT NOT NULL,
                role_kind TEXT NOT NULL DEFAULT 'farming',
                color_hex TEXT NOT NULL DEFAULT '#14B8A6',
                character_type TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                is_preset INTEGER NOT NULL DEFAULT 0 CHECK(is_preset IN (0,1)),
                source_url TEXT NOT NULL DEFAULT '',
                verified_date TEXT NOT NULL DEFAULT '',
                game_build TEXT NOT NULL DEFAULT '',
                verification_status TEXT NOT NULL DEFAULT 'custom' CHECK(verification_status IN ('verified','candidate','custom')),
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS HA_BuildStep(
                build_id TEXT NOT NULL,
                step_order INTEGER NOT NULL CHECK(step_order >= 1),
                skill_id TEXT NOT NULL,
                target_rank INTEGER NOT NULL DEFAULT 1 CHECK(target_rank >= 1),
                reason TEXT NOT NULL DEFAULT '',
                PRIMARY KEY(build_id, step_order)
            );",
        );
    }

    fn load_custom_builds_for_profile(
        &self,
        profile_id: i64,
        skill_meta: &HashMap<String, Value>,
    ) -> Vec<Value> {
        self.ensure_custom_build_tables();
        let mut out = Vec::new();
        let mut stmt = match self.conn.prepare(
            "SELECT build_id, name, role_kind, color_hex, description
             FROM HA_Build
             WHERE is_preset=0 AND (profile_id=?1 OR profile_id=0)
             ORDER BY updated_at DESC, build_id ASC",
        ) {
            Ok(s) => s,
            Err(_) => return out,
        };
        let rows: Vec<(String, String, String, String, String)> = stmt
            .query_map(params![profile_id], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?))
            })
            .map(|it| it.flatten().collect())
            .unwrap_or_default();

        for (bid, name, role_kind, color_hex, desc) in rows {
            let mut st_rows: Vec<(i64, String, i64, String)> = Vec::new();
            if let Ok(mut s2) = self.conn.prepare(
                "SELECT step_order, skill_id, target_rank, reason
                 FROM HA_BuildStep WHERE build_id=?1 ORDER BY step_order ASC",
            ) {
                if let Ok(mapped) = s2.query_map(params![&bid], |r| {
                    Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))
                }) {
                    st_rows = mapped.flatten().collect();
                }
            }
            let mut max_rank_by_skill: HashMap<String, i64> = HashMap::new();
            let mut steps_json = Vec::with_capacity(st_rows.len());
            for (ord, sid, tgt, rsn) in &st_rows {
                let entry = max_rank_by_skill.entry(sid.clone()).or_insert(0);
                if *tgt > *entry {
                    *entry = *tgt;
                }
                steps_json.push(json!([ord, sid, tgt, rsn]));
            }
            let mut tree_pts: HashMap<String, i64> = HashMap::new();
            let mut total_pts = 0i64;
            for (sid, pts) in &max_rank_by_skill {
                total_pts += *pts;
                let br = skill_meta
                    .get(sid)
                    .and_then(|v| v.get("branch"))
                    .and_then(Value::as_str)
                    .unwrap_or("cunning");
                *tree_pts.entry(br.to_string()).or_insert(0) += *pts;
            }
            out.push(json!({
                "build_id": bid,
                "name": name,
                "archetype_kind": role_kind,
                "role_kind": role_kind,
                "color_hex": color_hex,
                "description": desc,
                "is_custom": true,
                "total_points": total_pts,
                "tree_points": tree_pts,
                "recommended_characters": [],
                "steps": steps_json,
            }));
        }
        out
    }

    /// Create or update a user-customized ordered mastery build (`HA_Build` + `HA_BuildStep`)
    /// so custom planner builds immediately drive the in-game `[` mastery overlay!
    pub fn save_custom_mastery_build(&mut self, body: &Value) -> Result<Value, String> {
        self.ensure_custom_build_tables();
        let prof = self.active_profile();
        let pid = prof.profile_id;

        let name = body
            .get("name")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .ok_or("커스텀 빌드 이름을 입력해 주세요.")?
            .to_string();
        let role_kind = body
            .get("role_kind")
            .or_else(|| body.get("archetype_kind"))
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .unwrap_or("hybrid")
            .to_string();
        let color_hex = body
            .get("color_hex")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| s.starts_with('#') && s.len() == 7)
            .unwrap_or("#38BDF8")
            .to_string();
        let desc = body
            .get("description")
            .and_then(Value::as_str)
            .unwrap_or("직접 설계한 커스텀 숙련 빌드")
            .trim()
            .to_string();
        let activate = body
            .get("activate")
            .and_then(Value::as_bool)
            .unwrap_or(true);

        // Build skill lookup from growth_seed
        let mut valid_skills: HashMap<String, i64> = HashMap::new();
        for key in ["seed_skills", "all_tree_skills"] {
            if let Some(arr) = self.bundle.growth_seed.get(key).and_then(Value::as_array) {
                for sk in arr {
                    if let Some(sid) = sk.get("skill_id").and_then(Value::as_str) {
                        let mr = sk.get("max_rank").and_then(Value::as_i64).unwrap_or(5).max(1);
                        valid_skills.insert(sid.to_string(), mr);
                    }
                }
            }
        }

        let raw_steps = body
            .get("steps")
            .and_then(Value::as_array)
            .ok_or("빌드 단계(steps) 목록이 비어 있습니다.")?;
        if raw_steps.is_empty() {
            return Err("최소 1개 이상의 스킬을 찍은 뒤 저장해 주세요.".into());
        }

        let mut clean_steps: Vec<(i64, String, i64, String)> = Vec::new();
        let mut alloc_by_skill: HashMap<String, i64> = HashMap::new();
        for item in raw_steps {
            let (sid, tgt_raw, rsn) = if let Some(obj) = item.as_object() {
                (
                    obj.get("skill_id").and_then(Value::as_str).unwrap_or("").trim(),
                    obj.get("target_rank").and_then(Value::as_i64).unwrap_or(1),
                    obj.get("reason").and_then(Value::as_str).unwrap_or("").trim(),
                )
            } else if let Some(arr) = item.as_array() {
                if arr.len() >= 3 {
                    (
                        arr[1].as_str().unwrap_or("").trim(),
                        arr[2].as_i64().unwrap_or(1),
                        arr.get(3).and_then(Value::as_str).unwrap_or("").trim(),
                    )
                } else {
                    continue;
                }
            } else {
                continue;
            };
            let Some(&max_r) = valid_skills.get(sid) else {
                continue;
            };
            let tgt = tgt_raw.clamp(1, max_r);
            let prev_r = alloc_by_skill.get(sid).copied().unwrap_or(0);
            if tgt <= prev_r {
                continue;
            }
            alloc_by_skill.insert(sid.to_string(), tgt);
            let ord = (clean_steps.len() as i64) + 1;
            let rsn_final = if rsn.is_empty() {
                format!("커스텀 #{ord}단계 ({tgt}/{max_r})")
            } else {
                rsn.to_string()
            };
            clean_steps.push((ord, sid.to_string(), tgt, rsn_final));
        }
        if clean_steps.is_empty() {
            return Err("유효한 숙련 스킬 단계가 없습니다.".into());
        }
        let total_pts: i64 = alloc_by_skill.values().sum();
        if total_pts > 91 {
            return Err(format!(
                "총 투자 포인트({total_pts}pt)가 Lv.10~100 최대 한도(91pt)를 초과했습니다."
            ));
        }

        let bid_req = body
            .get("build_id")
            .and_then(Value::as_str)
            .map(str::trim)
            .unwrap_or("");
        let build_id = if bid_req.starts_with("custom_") && bid_req.len() <= 64 {
            bid_req.to_string()
        } else {
            let now_ms = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_millis())
                .unwrap_or(0);
            format!("custom_p{pid}_{now_ms}")
        };

        let tx = self
            .conn
            .transaction()
            .map_err(|e| format!("커스텀 빌드 트랜잭션 시작 실패: {e}"))?;
        tx.execute(
            "INSERT INTO HA_Build(build_id, profile_id, name, role_kind, color_hex, character_type, description, is_preset, verification_status, updated_at)
             VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, 0, 'custom', datetime('now'))
             ON CONFLICT(build_id) DO UPDATE SET
               name=excluded.name,
               role_kind=excluded.role_kind,
               color_hex=excluded.color_hex,
               description=excluded.description,
               updated_at=datetime('now')",
            params![&build_id, pid, &name, &role_kind, &color_hex, &prof.character_key, &desc],
        )
        .map_err(|e| format!("커스텀 빌드 저장 실패: {e}"))?;
        tx.execute("DELETE FROM HA_BuildStep WHERE build_id=?1", params![&build_id])
            .map_err(|e| format!("기존 빌드 단계 정리 실패: {e}"))?;
        for (ord, sid, tgt, rsn) in &clean_steps {
            tx.execute(
                "INSERT INTO HA_BuildStep(build_id, step_order, skill_id, target_rank, reason)
                 VALUES(?1, ?2, ?3, ?4, ?5)",
                params![&build_id, ord, sid, tgt, rsn],
            )
            .map_err(|e| format!("빌드 단계 저장 실패: {e}"))?;
        }
        if activate {
            tx.execute(
                "UPDATE HA_UserProfile SET active_build_id=?1, updated_at=datetime('now') WHERE profile_id=?2",
                params![&build_id, pid],
            )
            .map_err(|e| format!("활성 빌드 전환 실패: {e}"))?;
        }
        tx.commit().map_err(|e| format!("커스텀 빌드 커밋 실패: {e}"))?;
        self.bump_revision();

        let growth = self.build_full_growth_json();
        Ok(json!({
            "ok": true,
            "build_id": build_id,
            "name": name,
            "total_points": total_pts,
            "step_count": clean_steps.len(),
            "message": format!("커스텀 숙련 빌드 '{name}' ({total_pts}/91pt · {}단계) 저장{} 완료!", clean_steps.len(), if activate { " 및 인게임 [ 오버레이 적용" } else { "" }),
            "growth": growth,
        }))
    }

    pub fn delete_custom_mastery_build(&mut self, build_id: &str) -> Result<Value, String> {
        self.ensure_custom_build_tables();
        let bid = build_id.trim();
        if !bid.starts_with("custom_") {
            return Err("기본 내장 프리셋 빌드는 삭제할 수 없습니다.".into());
        }
        let prof = self.active_profile();
        let pid = prof.profile_id;
        let tx = self
            .conn
            .transaction()
            .map_err(|e| format!("빌드 삭제 트랜잭션 실패: {e}"))?;
        let deleted = tx
            .execute(
                "DELETE FROM HA_Build WHERE build_id=?1 AND is_preset=0 AND (profile_id=?2 OR profile_id=0)",
                params![bid, pid],
            )
            .map_err(|e| format!("빌드 삭제 실패: {e}"))?;
        if deleted == 0 {
            return Err("삭제할 커스텀 빌드를 찾지 못했습니다.".into());
        }
        let _ = tx.execute("DELETE FROM HA_BuildStep WHERE build_id=?1", params![bid]);
        if prof.active_build_id == bid {
            let fallback = self
                .bundle
                .growth_seed
                .get("metaforge_archetypes")
                .and_then(Value::as_array)
                .and_then(|a| a.first())
                .and_then(|b| b.get("build_id"))
                .and_then(Value::as_str)
                .unwrap_or("mf_archetype_survival_medic");
            let _ = tx.execute(
                "UPDATE HA_UserProfile SET active_build_id=?1, updated_at=datetime('now') WHERE profile_id=?2",
                params![fallback, pid],
            );
        }
        tx.commit().map_err(|e| format!("빌드 삭제 커밋 실패: {e}"))?;
        self.bump_revision();
        Ok(json!({
            "ok": true,
            "deleted_build_id": bid,
            "message": "커스텀 숙련 빌드를 삭제했습니다.",
            "growth": self.build_full_growth_json(),
        }))
    }

    pub fn get_branch_allocated_points(&self, pid: i64) -> HashMap<String, i64> {
        let key = format!("mastery.branch_allocated.p{pid}.v1");
        let val: Value = serde_json::from_str(&self.get_setting(&key, "{}")).unwrap_or_else(|_| json!({}));
        let mut out = HashMap::new();
        if let Some(obj) = val.as_object() {
            for (k, v) in obj {
                if let Some(n) = v.as_i64() {
                    if (0..=91).contains(&n) {
                        out.insert(k.clone(), n);
                    }
                }
            }
        }
        out
    }

    pub fn set_branch_allocated_point(&self, branch: &str, pts: i64) {
        let bk = branch.trim().to_lowercase();
        if bk.is_empty() {
            return;
        }
        let pid = self.active_profile().profile_id;
        let mut map = self.get_branch_allocated_points(pid);
        map.insert(bk, pts.clamp(0, 91));
        let key = format!("mastery.branch_allocated.p{pid}.v1");
        if let Ok(s) = serde_json::to_string(&map) {
            self.set_setting(&key, &s);
            self.bump_revision();
        }
    }

    pub fn set_branch_allocated_map(&self, updates: &serde_json::Map<String, Value>) {
        let pid = self.active_profile().profile_id;
        let mut map = self.get_branch_allocated_points(pid);
        for (k, v) in updates {
            let bk = k.trim().to_lowercase();
            if let Some(n) = v.as_i64() {
                map.insert(bk, n.clamp(0, 91));
            }
        }
        let key = format!("mastery.branch_allocated.p{pid}.v1");
        if let Ok(s) = serde_json::to_string(&map) {
            self.set_setting(&key, &s);
            self.bump_revision();
        }
    }

    pub fn get_prestige_state(&self, pid: i64) -> (i64, Vec<String>) {
        let key = format!("growth.prestige.p{pid}.v1");
        let val: Value = serde_json::from_str(&self.get_setting(&key, "{}")).unwrap_or_else(|_| json!({}));
        let xp_key = format!("profile.xp.p{pid}");
        let xp_saved: Value = serde_json::from_str(&self.get_setting(&xp_key, "{}")).unwrap_or_else(|_| json!({}));
        let xp_prest = xp_saved
            .get("prestige_level")
            .and_then(Value::as_i64)
            .unwrap_or(0);
        let count = val
            .get("count")
            .and_then(Value::as_i64)
            .unwrap_or(xp_prest)
            .clamp(0, 99);
        let mut kept: Vec<String> = val
            .get("kept_skills")
            .and_then(Value::as_array)
            .map(|a| {
                a.iter()
                    .filter_map(Value::as_str)
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .map(String::from)
                    .collect()
            })
            .unwrap_or_default();
        kept.sort();
        kept.dedup();
        (count, kept)
    }

    pub fn save_prestige_state(&self, count: Option<i64>, kept_skills: Option<Vec<String>>) -> Value {
        let pid = self.active_profile().profile_id;
        let (cur_cnt, cur_kept) = self.get_prestige_state(pid);
        let next_kept: Vec<String> = match kept_skills {
            Some(mut list) => {
                list.retain(|s| !s.trim().is_empty());
                list.sort();
                list.dedup();
                list
            }
            None => cur_kept,
        };
        let next_cnt = count
            .unwrap_or(cur_cnt)
            .max(next_kept.len() as i64)
            .clamp(0, 99);
        let key = format!("growth.prestige.p{pid}.v1");
        let payload = json!({
            "count": next_cnt,
            "kept_skills": next_kept,
        });
        self.set_setting(&key, &payload.to_string());
        // Keep `profile.xp.p{pid}.prestige_level` in sync
        let _ = self.save_xp_snapshot(None, None, None, None, Some(next_cnt), "prestige_update");
        self.bump_revision();
        payload
    }

    pub fn set_active_build_for_profile(&self, build_id: &str) {
        let pid = self.active_profile().profile_id;
        let clean = build_id.trim();
        let stored = if clean.eq_ignore_ascii_case("none") {
            ""
        } else {
            clean
        };
        let _ = self.conn.execute(
            "UPDATE HA_UserProfile SET active_build_id=?1, updated_at=datetime('now') WHERE profile_id=?2",
            params![stored, pid],
        );
        self.bump_revision();
    }

    pub fn set_skill_rank_single(&self, skill_id: &str, rank: i64) {
        let sid = skill_id.trim();
        if sid.is_empty() {
            return;
        }
        let pid = self.active_profile().profile_id;
        if rank <= 0 {
            let _ = self.conn.execute(
                "DELETE FROM HA_UserSkill WHERE profile_id=?1 AND skill_id=?2",
                params![pid, sid],
            );
        } else {
            let _ = self.conn.execute(
                "INSERT OR REPLACE INTO HA_UserSkill(profile_id, skill_id, current_rank, updated_at)
                 VALUES(?1, ?2, ?3, datetime('now'))",
                params![pid, sid, rank],
            );
        }
        self.bump_revision();
    }

    pub fn set_character_level_and_key(&self, level: Option<i64>, char_key: Option<&str>) {
        let prof = self.active_profile();
        let pid = prof.profile_id;
        let mut changed = false;
        if let Some(lv) = level.filter(|&v| (1..=100).contains(&v)) {
            let _ = self.conn.execute(
                "UPDATE HA_UserProfile SET character_level=?1, updated_at=datetime('now') WHERE profile_id=?2",
                params![lv, pid],
            );
            changed = true;
        }
        if let Some(ck) = char_key.map(str::trim).filter(|s| !s.is_empty()) {
            if prof.character_key.is_empty() || prof.character_key == "other" {
                let _ = self.conn.execute(
                    "UPDATE HA_UserProfile SET character_key=?1, updated_at=datetime('now') WHERE profile_id=?2",
                    params![ck, pid],
                );
                changed = true;
            }
        }
        if changed {
            self.bump_revision();
        }
    }

    pub fn set_skill_ranks_batch(&self, scanned: &[(String, i64)], monotonic: bool) -> usize {
        self.set_skill_ranks_batch_with_exact_zeros(scanned, &HashSet::new(), monotonic)
    }

    pub fn set_skill_ranks_batch_with_exact_zeros(
        &self,
        scanned: &[(String, i64)],
        exact_zeros: &HashSet<String>,
        monotonic: bool,
    ) -> usize {
        if scanned.is_empty() {
            return 0;
        }
        let pid = self.active_profile().profile_id;
        let prev = self.user_skill_ranks_map(pid);
        let mut updated = 0usize;
        for (sid, rk) in scanned {
            let mut next_rk = (*rk).max(0);
            if monotonic && !(next_rk == 0 && exact_zeros.contains(sid)) {
                if let Some(&old_rk) = prev.get(sid) {
                    if old_rk > next_rk {
                        next_rk = old_rk;
                    }
                }
            }
            if prev.get(sid).copied() != Some(next_rk) {
                let _ = self.conn.execute(
                    "INSERT OR REPLACE INTO HA_UserSkill(profile_id, skill_id, current_rank, updated_at)
                     VALUES(?1, ?2, ?3, datetime('now'))",
                    params![pid, sid, next_rk],
                );
                updated += 1;
            }
        }
        if updated > 0 {
            self.bump_revision();
        }
        updated
    }

    pub fn reset_user_skill_ranks(&self, branch: Option<&str>) -> usize {
        let pid = self.active_profile().profile_id;
        let br_clean = branch.map(|s| s.trim().to_lowercase()).unwrap_or_default();
        let deleted = if br_clean.is_empty() {
            self.conn
                .execute("DELETE FROM HA_UserSkill WHERE profile_id=?1", params![pid])
                .unwrap_or(0)
        } else {
            let mut sids: Vec<String> = Vec::new();
            for key in ["seed_skills", "all_tree_skills"] {
                if let Some(arr) = self.bundle.growth_seed.get(key).and_then(Value::as_array) {
                    for sk in arr {
                        if sk.get("branch").and_then(Value::as_str) == Some(br_clean.as_str()) {
                            if let Some(sid) = sk.get("skill_id").and_then(Value::as_str) {
                                if !sids.iter().any(|x| x == sid) {
                                    sids.push(sid.to_string());
                                }
                            }
                        }
                    }
                }
            }
            let mut cnt = 0usize;
            for sid in sids {
                cnt += self
                    .conn
                    .execute(
                        "DELETE FROM HA_UserSkill WHERE profile_id=?1 AND skill_id=?2",
                        params![pid, sid],
                    )
                    .unwrap_or(0);
            }
            cnt
        };
        if deleted > 0 {
            self.bump_revision();
        }
        deleted
    }

    pub fn set_equipped_professions_list(&self, profs: &[(String, i64)]) {
        let obs: Vec<ProfessionObs> = profs
            .iter()
            .map(|(n, lv)| ProfessionObs {
                name: n.clone(),
                level: Some(*lv),
            })
            .collect();
        let _ = self.apply_profession_observations(&obs, false);
    }

    /// Atomically update equipped 2-slot professions across `HA_UserProfile` and `HA_professions`.
    /// - Preserves the un-observed slot when only 1 profession is observed (`allow_replace_when_full == false`).
    /// - Preserves existing level when `obs.level.is_none()`.
    /// - Rejects duplicate profession names (or deduplicates during scan).
    /// - Holds safely without overwriting when a 3rd new profession is partially observed while 2 slots are full.
    pub fn apply_profession_observations(
        &self,
        obs: &[ProfessionObs],
        allow_replace_when_full: bool,
    ) -> Result<ProfessionSaveOutcome, String> {
        let mut deduped: Vec<(String, Option<i64>)> = Vec::new();
        for item in obs {
            let nm = item.name.trim().to_lowercase();
            if nm.is_empty() {
                continue;
            }
            let lv_opt = item.level.map(|v| v.clamp(1, 300));
            if let Some(existing) = deduped.iter_mut().find(|(en, _)| en == &nm) {
                if allow_replace_when_full {
                    return Err("동일한 직업을 2개 슬롯에 중복 지정할 수 없습니다.".into());
                }
                if let Some(nlv) = lv_opt {
                    existing.1 = Some(existing.1.map_or(nlv, |olv| olv.max(nlv)));
                }
                continue;
            }
            deduped.push((nm, lv_opt));
        }

        let prof = self.active_profile();
        let pid = prof.profile_id;
        let cur_p1 = prof.primary_profession.trim().to_lowercase();
        let cur_l1 = prof.primary_prof_level.clamp(1, 300);
        let cur_p2 = prof.secondary_profession.trim().to_lowercase();
        let cur_l2 = prof.secondary_prof_level.clamp(1, 300);

        let resolve_lv = |nm: &str, opt: Option<i64>| -> i64 {
            if let Some(v) = opt {
                v.clamp(1, 300)
            } else if !cur_p1.is_empty() && cur_p1 == nm {
                cur_l1
            } else if !cur_p2.is_empty() && cur_p2 == nm {
                cur_l2
            } else {
                1
            }
        };

        let (next_p1, next_l1, next_p2, next_l2) = if deduped.is_empty() {
            if !allow_replace_when_full {
                return Ok(ProfessionSaveOutcome::Updated(Vec::new()));
            }
            (String::new(), 1, String::new(), 1)
        } else if deduped.len() == 1 {
            let (ref n, opt_lv) = deduped[0];
            let lv = resolve_lv(n, opt_lv);
            if allow_replace_when_full {
                (n.clone(), lv, String::new(), 1)
            } else if !cur_p1.is_empty() && cur_p1 == *n {
                let (sp2, sl2) = if cur_p2 == *n {
                    (String::new(), 1)
                } else {
                    (cur_p2.clone(), cur_l2)
                };
                (cur_p1.clone(), lv, sp2, sl2)
            } else if !cur_p2.is_empty() && cur_p2 == *n {
                (cur_p1.clone(), cur_l1, cur_p2.clone(), lv)
            } else if cur_p1.is_empty() {
                (n.clone(), lv, cur_p2.clone(), cur_l2)
            } else if cur_p2.is_empty() {
                (cur_p1.clone(), cur_l1, n.clone(), lv)
            } else {
                return Ok(ProfessionSaveOutcome::HeldThirdProfession {
                    observed: n.clone(),
                    existing: (cur_p1, cur_p2),
                });
            }
        } else {
            let (ref n1, o1) = deduped[0];
            let (ref n2, o2) = deduped[1];
            (n1.clone(), resolve_lv(n1, o1), n2.clone(), resolve_lv(n2, o2))
        };

        self.conn
            .execute_batch("BEGIN IMMEDIATE")
            .map_err(|e| format!("직업 트랜잭션 시작 실패: {e}"))?;
        let tx_res: Result<(), rusqlite::Error> = (|| {
            self.conn.execute(
                "UPDATE HA_UserProfile
                 SET primary_profession=?1, primary_prof_level=?2,
                     secondary_profession=?3, secondary_prof_level=?4,
                     updated_at=datetime('now')
                 WHERE profile_id=?5",
                params![next_p1, next_l1, next_p2, next_l2, pid],
            )?;
            self.conn
                .execute("DELETE FROM HA_professions WHERE profile_id=?1", params![pid])?;
            for (pn, pl) in [(next_p1.as_str(), next_l1), (next_p2.as_str(), next_l2)] {
                if !pn.trim().is_empty() {
                    self.conn.execute(
                        "INSERT OR REPLACE INTO HA_professions(profile_id, name, level) VALUES(?1, ?2, ?3)",
                        params![pid, pn.trim().to_lowercase(), pl],
                    )?;
                }
            }
            Ok(())
        })();

        match tx_res {
            Ok(()) => {
                let _ = self.conn.execute_batch("COMMIT");
                self.bump_revision();
                let mut out = Vec::new();
                if !next_p1.is_empty() {
                    out.push((next_p1, next_l1));
                }
                if !next_p2.is_empty() {
                    out.push((next_p2, next_l2));
                }
                Ok(ProfessionSaveOutcome::Updated(out))
            }
            Err(e) => {
                let _ = self.conn.execute_batch("ROLLBACK");
                Err(format!("직업 저장 실패: {e}"))
            }
        }
    }

    pub fn get_xp_snapshot(&self) -> Value {
        let prof = self.active_profile();
        let pid = prof.profile_id;
        let lvl = prof.character_level.clamp(1, 100);
        let key = format!("profile.xp.p{pid}");
        let saved: Value = serde_json::from_str(&self.get_setting(&key, "{}")).unwrap_or_else(|_| json!({}));
        let cur_xp = saved.get("current_xp").and_then(Value::as_i64);
        let next_xp = saved.get("next_xp").and_then(Value::as_i64);
        let mut xp_pct = saved.get("xp_pct").and_then(Value::as_f64);
        if xp_pct.is_none() {
            if let (Some(c), Some(n)) = (cur_xp, next_xp) {
                if n > 0 {
                    xp_pct = Some((((c as f64) / (n as f64)) * 1000.0).round().clamp(0.0, 1000.0) / 10.0);
                }
            }
        }
        let prestige = saved.get("prestige_level").and_then(Value::as_i64).unwrap_or(0);
        let milestones_def = [
            (3i64, "캐릭터 패시브 능력 자동 해금"),
            (6, "캐릭터 전술 [Q] 능력 자동 해금"),
            (9, "캐릭터 궁극 [E] 능력 자동 해금"),
            (10, "첫 숙련 포인트 획득 시작 (Lv.10~100 매 레벨 +1, 총 91pt)"),
            (45, "최단 Tier 8 캡스톤 숙련 도달 가능 구간 (36pt 누적)"),
            (100, "최대 레벨 · 프레스티지 가능 (창고·직업·평판 유지, 정신의 씨앗 획득)"),
        ];
        let mut ms_list = Vec::new();
        let mut next_ms = Value::Null;
        for (mlv, desc) in milestones_def {
            let reached = lvl >= mlv;
            let rem = (mlv - lvl).max(0);
            let item = json!({
                "level": mlv,
                "desc": desc,
                "reached": reached,
                "remaining": rem,
            });
            if !reached && next_ms.is_null() {
                next_ms = item.clone();
            }
            ms_list.push(item);
        }
        let tips = self
            .bundle
            .growth_seed
            .get("xp_leveling_tips")
            .cloned()
            .unwrap_or_else(|| json!([]));
        json!({
            "profile_id": pid,
            "level": lvl,
            "current_xp": cur_xp,
            "next_xp": next_xp,
            "xp_pct": xp_pct,
            "prestige_level": prestige,
            "updated_at": saved.get("updated_at").and_then(Value::as_str).unwrap_or(""),
            "source": saved.get("source").and_then(Value::as_str).unwrap_or(""),
            "next_milestone": next_ms,
            "milestones": ms_list,
            "leveling_tips": tips,
        })
    }

    pub fn save_xp_snapshot(
        &self,
        level: Option<i64>,
        current_xp: Option<i64>,
        next_xp: Option<i64>,
        xp_pct: Option<f64>,
        prestige_level: Option<i64>,
        source: &str,
    ) -> Value {
        let existing = self.get_xp_snapshot();
        let pid = self.active_profile().profile_id;
        let mut eff_lvl = self.active_profile().character_level.clamp(1, 100);
        if let Some(lv) = level.filter(|&v| (1..=100).contains(&v)) {
            eff_lvl = lv;
            let _ = self.conn.execute(
                "UPDATE HA_UserProfile SET character_level=?1, updated_at=datetime('now') WHERE profile_id=?2",
                params![lv, pid],
            );
        }
        let c_xp = current_xp
            .filter(|&v| v >= 0)
            .or_else(|| existing.get("current_xp").and_then(Value::as_i64));
        let n_xp = next_xp
            .filter(|&v| v > 0)
            .or_else(|| existing.get("next_xp").and_then(Value::as_i64));
        let pct = if let Some(p) = xp_pct.filter(|&v| (0.0..=100.0).contains(&v)) {
            Some((p * 10.0).round() / 10.0)
        } else if let (Some(c), Some(n)) = (c_xp, n_xp) {
            if n > 0 {
                Some((((c as f64) / (n as f64)) * 1000.0).round().clamp(0.0, 1000.0) / 10.0)
            } else {
                existing.get("xp_pct").and_then(Value::as_f64)
            }
        } else {
            existing.get("xp_pct").and_then(Value::as_f64)
        };
        let prest = prestige_level
            .filter(|&v| (0..=99).contains(&v))
            .or_else(|| existing.get("prestige_level").and_then(Value::as_i64))
            .unwrap_or(0);
        let payload = json!({
            "level": eff_lvl,
            "current_xp": c_xp,
            "next_xp": n_xp,
            "xp_pct": pct,
            "prestige_level": prest,
            "source": source,
            "updated_at": "native_scan",
        });
        let key = format!("profile.xp.p{pid}");
        self.set_setting(&key, &payload.to_string());
        self.get_xp_snapshot()
    }

    /// Build complete declarative Growth & Archetype state (`/api/growth` & `[` overlay planner).
    pub fn build_full_growth_json(&self) -> Value {
        let prof = self.active_profile();
        let pid = prof.profile_id;
        let rank_map = self.user_skill_ranks_map(pid);
        let branch_allocated = self.get_branch_allocated_points(pid);
        let (prestige_count, prestige_kept_skills) = self.get_prestige_state(pid);
        let prestige_kept_set: HashSet<String> = prestige_kept_skills.iter().cloned().collect();

        // 1. Merge `all_tree_skills` (106 5-tree MetaForge+12.23 skills) + `seed_skills` fallback
        let mut skill_meta: HashMap<String, Value> = HashMap::new();
        if let Some(sks) = self.bundle.growth_seed.get("seed_skills").and_then(Value::as_array) {
            for sk in sks {
                if let Some(sid) = sk.get("skill_id").and_then(Value::as_str) {
                    skill_meta.insert(sid.to_string(), sk.clone());
                }
            }
        }
        if let Some(all_sks) = self.bundle.growth_seed.get("all_tree_skills").and_then(Value::as_array) {
            for sk in all_sks {
                if let Some(sid) = sk.get("skill_id").and_then(Value::as_str) {
                    skill_meta.insert(sid.to_string(), sk.clone());
                }
            }
        }

        // Branch metadata from `mastery_branches`
        let mut branch_order: Vec<(String, String, String, bool)> = Vec::new();
        let mut branch_ko_by_key: HashMap<String, String> = HashMap::new();
        if let Some(brs) = self.bundle.growth_seed.get("mastery_branches").and_then(Value::as_array) {
            for b in brs {
                let bk = b.get("branch").and_then(Value::as_str).unwrap_or("").to_string();
                let bko = b.get("name_ko").and_then(Value::as_str).unwrap_or(&bk).to_string();
                let ben = b.get("name_en").and_then(Value::as_str).unwrap_or(&bk).to_string();
                let is_combat_def = b.get("excluded_combat").and_then(Value::as_bool).unwrap_or(false);
                if !bk.is_empty() {
                    branch_ko_by_key.insert(bk.clone(), bko.clone());
                    branch_order.push((bk, bko, ben, is_combat_def));
                }
            }
        }

        // 2. Universal Must-Pick Core (6 skills across all builds)
        let mut must_picks_out = Vec::new();
        if let Some(umps) = self.bundle.growth_seed.get("universal_must_picks").and_then(Value::as_array) {
            for u in umps {
                let sid = u.get("skill_id").and_then(Value::as_str).unwrap_or("");
                let tgt = u.get("target_rank").and_then(Value::as_i64).unwrap_or(1);
                let cur = rank_map.get(sid).copied().unwrap_or(0);
                let mut item = u.clone();
                if let Some(obj) = item.as_object_mut() {
                    obj.insert("current_rank".into(), json!(cur));
                    obj.insert("completed".into(), json!(cur >= tgt));
                }
                must_picks_out.push(item);
            }
        }

        // 3. Collect selectable builds: User Custom Builds FIRST, then MetaForge Archetypes, then legacy presets
        let mut all_builds_raw: Vec<(Value, bool, bool)> = Vec::new();
        for cb in self.load_custom_builds_for_profile(pid, &skill_meta) {
            all_builds_raw.push((cb, false, true));
        }
        if let Some(archs) = self.bundle.growth_seed.get("metaforge_archetypes").and_then(Value::as_array) {
            for a in archs {
                all_builds_raw.push((a.clone(), true, false));
            }
        }
        if let Some(presets) = self.bundle.growth_seed.get("seed_builds").and_then(Value::as_array) {
            for p in presets {
                all_builds_raw.push((p.clone(), false, false));
            }
        }

        // Blank-by-default Mastery Planner: NEVER force unsolicited preset skills onto a new/unconfigured profile!
        // Only activate a build when the user explicitly created a custom build or selected an opt-in preset.
        let raw_bid = prof.active_build_id.trim();
        let is_unset_default = raw_bid.is_empty()
            || raw_bid.eq_ignore_ascii_case("none")
            || raw_bid == "farming_efficiency"
            || raw_bid == "preset_farming_efficiency";
        let has_saved_bid = !is_unset_default
            && all_builds_raw
                .iter()
                .any(|(b, _, _)| b.get("build_id").and_then(Value::as_str) == Some(raw_bid));
        let act_bid = if has_saved_bid {
            raw_bid.to_string()
        } else {
            String::new()
        };
        let has_active_plan = !act_bid.is_empty();

        let mut builds_out = Vec::new();
        let mut active_build_val: Option<Value> = None;
        for (b, is_arch, is_custom) in &all_builds_raw {
            let bid = b.get("build_id").and_then(Value::as_str).unwrap_or("");
            let is_act = bid == act_bid;
            if is_act {
                active_build_val = Some(b.clone());
            }
            let kind = b
                .get("archetype_kind")
                .or_else(|| b.get("role_kind"))
                .and_then(Value::as_str)
                .unwrap_or("farming");
            builds_out.push(json!({
                "build_id": bid,
                "name": b.get("name").and_then(Value::as_str).unwrap_or(bid),
                "archetype_kind": kind,
                "is_archetype": *is_arch,
                "is_custom": *is_custom,
                "color_hex": b.get("color_hex").and_then(Value::as_str).unwrap_or("#14B8A6"),
                "description": b.get("description").and_then(Value::as_str).unwrap_or(""),
                "source_note": b.get("source_note").and_then(Value::as_str).unwrap_or(""),
                "total_points": b.get("total_points").and_then(Value::as_i64),
                "tree_points": b.get("tree_points").cloned().unwrap_or_else(|| json!({})),
                "recommended_characters": b.get("recommended_characters").cloned().unwrap_or_else(|| json!([])),
                "steps": b.get("steps").cloned().unwrap_or_else(|| json!([])),
                "is_active": is_act,
            }));
        }

        // Compute currently invested points per branch
        let mut branch_invested: HashMap<String, i64> = HashMap::new();
        for (sid, &rk) in &rank_map {
            if rk <= 0 {
                continue;
            }
            if let Some(sk) = skill_meta.get(sid) {
                if let Some(br) = sk.get("branch").and_then(Value::as_str) {
                    *branch_invested.entry(br.to_string()).or_insert(0) += rk;
                }
            }
        }

        let active_color = active_build_val
            .as_ref()
            .and_then(|b| b.get("color_hex"))
            .and_then(Value::as_str)
            .unwrap_or("#38BDF8")
            .to_string();
        let active_bname = active_build_val
            .as_ref()
            .and_then(|b| b.get("name"))
            .and_then(Value::as_str)
            .unwrap_or("미설정 (숙련 플래너에서 내 트리 만들기)")
            .to_string();
        let active_kind = active_build_val
            .as_ref()
            .and_then(|b| b.get("archetype_kind").or_else(|| b.get("role_kind")))
            .and_then(Value::as_str)
            .unwrap_or("none")
            .to_string();

        // 4. Evaluate steps + Lv.10 -> Lv.100 Roadmap Stages + Dynamic Branch Priority Plan
        let rem_pts = prof.mastery_points.max(0);
        let mut steps_out = Vec::new();
        let mut roadmap_stages = Vec::new();
        let mut active_stage_val = Value::Null;
        let mut branches_with_steps: HashSet<String> = HashSet::new();
        // Keep highest target_rank per skill_id for branch sub-skill view, and earliest pending step order
        let mut step_info_by_sid: HashMap<String, (i64, i64, String)> = HashMap::new();
        let mut sim_branch_cum: HashMap<String, i64> = HashMap::new();
        let mut sim_skill_alloc: HashMap<String, i64> = HashMap::new();
        let mut sim_total_pts = 0i64;
        let mut prev_stage_branch = String::new();
        let mut investable_rank = 0i64;

        let active_weapon_pref = self.get_weapon_preference(pid);
        let weapon_prefs_catalog = self
            .bundle
            .growth_seed
            .get("weapon_preferences")
            .cloned()
            .unwrap_or_else(|| json!([]));
        let meta_banner = self
            .bundle
            .growth_seed
            .get("meta_guidance_banner")
            .cloned()
            .unwrap_or_else(|| json!({}));

        let adapted_steps_vec: Vec<Value> = active_build_val
            .as_ref()
            .and_then(|b| b.get("steps"))
            .and_then(Value::as_array)
            .map(|raw| self.adapt_steps_for_weapon_preference(raw, &active_weapon_pref, &skill_meta))
            .unwrap_or_default();

        if !adapted_steps_vec.is_empty() {
            for s in &adapted_steps_vec {
                let Some(arr) = s.as_array() else { continue };
                if arr.len() < 4 {
                    continue;
                }
                let ord = arr[0].as_i64().unwrap_or(1);
                let sid = arr[1].as_str().unwrap_or("");
                let tgt = arr[2].as_i64().unwrap_or(1);
                let reason = arr[3].as_str().unwrap_or("");
                let sk = skill_meta.get(sid);
                let name_ko = sk
                    .and_then(|v| v.get("name_ko"))
                    .and_then(Value::as_str)
                    .unwrap_or(sid)
                    .split('(')
                    .next()
                    .unwrap_or(sid)
                    .trim()
                    .to_string();
                let name_en = sk
                    .and_then(|v| v.get("name_en"))
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                let br = sk
                    .and_then(|v| v.get("branch"))
                    .and_then(Value::as_str)
                    .unwrap_or("cunning")
                    .to_string();
                let br_ko = branch_ko_by_key.get(&br).cloned().unwrap_or_else(|| br.clone());
                let tier = sk.and_then(|v| v.get("tier")).and_then(Value::as_i64).unwrap_or(1);
                let max_r = sk
                    .and_then(|v| v.get("max_rank"))
                    .and_then(Value::as_i64)
                    .unwrap_or(tgt)
                    .max(tgt);
                let is_prest_kept = prestige_kept_set.contains(sid);
                let cur = rank_map
                    .get(sid)
                    .copied()
                    .unwrap_or(0)
                    .max(if is_prest_kept { 1 } else { 0 });
                let done = cur >= tgt;
                branches_with_steps.insert(br.clone());

                // Check real live prerequisites (cumulative branch gate `(tier-1)*5` + node prereq; Prestige kept skills bypass tier lock!)
                let need_br_pts = (tier - 1).max(0) * 5;
                let have_br_pts = branch_invested
                    .get(&br)
                    .copied()
                    .unwrap_or(0)
                    .max(branch_allocated.get(&br).copied().unwrap_or(0));
                let mut prereq_met = is_prest_kept || have_br_pts >= need_br_pts;
                let mut unmet_reasons: Vec<String> = Vec::new();
                if have_br_pts < need_br_pts {
                    unmet_reasons.push(format!("{br_ko} {need_br_pts}pt 필요(현재 {have_br_pts}pt)"));
                }
                if let Some(pr_sid) = sk.and_then(|v| v.get("prereq_skill_id")).and_then(Value::as_str) {
                    if !pr_sid.is_empty() {
                        let pr_need = sk
                            .and_then(|v| v.get("prereq_rank"))
                            .and_then(Value::as_i64)
                            .unwrap_or(1);
                        let pr_have = rank_map.get(pr_sid).copied().unwrap_or(0);
                        if pr_have < pr_need {
                            prereq_met = false;
                            let pr_ko = skill_meta
                                .get(pr_sid)
                                .and_then(|v| v.get("name_ko"))
                                .and_then(Value::as_str)
                                .unwrap_or(pr_sid);
                            unmet_reasons.push(format!("선행 {pr_ko} {pr_have}/{pr_need}"));
                        }
                    }
                }

                let prio = if !done && prereq_met {
                    investable_rank += 1;
                    investable_rank
                } else {
                    0
                };
                let action_label = if done {
                    "달성 완료".to_string()
                } else if prio == 1 {
                    if rem_pts > 0 {
                        "다음 투자 1순위".to_string()
                    } else {
                        "다음 포인트 1순위".to_string()
                    }
                } else if prereq_met {
                    format!("대기 ({prio}순위)")
                } else {
                    unmet_reasons.first().cloned().unwrap_or_else(|| "선행 미충족".into())
                };

                steps_out.push(json!({
                    "step_order": ord,
                    "skill_id": sid,
                    "name_ko": name_ko,
                    "name_en": name_en,
                    "branch": br,
                    "branch_label": br_ko,
                    "tier": tier,
                    "current_rank": cur,
                    "target_rank": tgt,
                    "max_rank": max_r,
                    "completed": done,
                    "prereq_met": prereq_met,
                    "unmet_reasons": unmet_reasons,
                    "priority_rank": prio,
                    "action_label": action_label,
                    "reason": reason,
                }));

                // Record earliest pending step order (or final target rank) per skill for branch card
                step_info_by_sid
                    .entry(sid.to_string())
                    .and_modify(|e| {
                        if tgt > e.1 {
                            e.1 = tgt;
                        }
                        if !done && ord < e.0 {
                            e.0 = ord;
                            e.2 = reason.to_string();
                        }
                    })
                    .or_insert((ord, tgt, reason.to_string()));

                // Simulated cumulative roadmap progression (Lv.10 = 1st point)
                let prev_sim = sim_skill_alloc.get(sid).copied().unwrap_or(0);
                let delta_sim = (tgt - prev_sim).max(1);
                sim_skill_alloc.insert(sid.to_string(), tgt);
                let br_cum = {
                    let e = sim_branch_cum.entry(br.clone()).or_insert(0);
                    *e += delta_sim;
                    *e
                };
                sim_total_pts += delta_sim;
                let target_lvl = (9 + sim_total_pts).clamp(10, 100);
                let switch_lbl = if !prev_stage_branch.is_empty() && prev_stage_branch != br {
                    format!("{br_ko} 탭 이동")
                } else {
                    String::new()
                };
                prev_stage_branch = br.clone();
                let pts_needed = (tgt - cur).max(0);
                let is_act_stage = active_stage_val.is_null() && !done;
                let st_obj = json!({
                    "stage_num": ord,
                    "branch": br,
                    "branch_ko": br_ko,
                    "skill_id": sid,
                    "skill_name_ko": name_ko,
                    "current_rank": cur,
                    "target_rank": tgt,
                    "points_needed": pts_needed,
                    "branch_cum_points": br_cum,
                    "target_level": target_lvl,
                    "completed": done,
                    "is_active": is_act_stage,
                    "phase": "core",
                    "branch_switch_label": switch_lbl,
                    "reason": reason,
                });
                if is_act_stage {
                    active_stage_val = st_obj.clone();
                }
                roadmap_stages.push(st_obj);
            }
        }

        // 5. Build per-branch ranked sub-skills & ①②③④⑤ branch priority cards
        let circled = ["①", "②", "③", "④", "⑤"];
        let mut active_branches_tmp: Vec<(i64, Value)> = Vec::new();
        let mut excluded_branches_tmp: Vec<Value> = Vec::new();
        let mut next_overall_val = Value::Null;
        let mut best_overall_ord = i64::MAX;

        for (br_key, br_ko, br_en, def_excl) in &branch_order {
            let has_build_steps = branches_with_steps.contains(br_key);
            let is_excl = has_active_plan && *def_excl && !has_build_steps && active_kind != "combat";
            let inv_pts = branch_invested.get(br_key).copied().unwrap_or(0);
            let alloc_pts = branch_allocated.get(br_key).copied();
            if is_excl {
                excluded_branches_tmp.push(json!({
                    "branch": br_key,
                    "name_ko": br_ko,
                    "name_en": br_en,
                    "rank": Value::Null,
                    "excluded_combat": true,
                    "invested_points": inv_pts,
                    "remaining_build_points": 0,
                    "badge_text": "비전투 프리셋 제외",
                    "top_skill": Value::Null,
                    "skills": [],
                }));
                continue;
            }

            // Collect skills in this branch that are in the active build OR already invested
            let mut br_skills_raw: Vec<(i64, i64, String, Value)> = Vec::new();
            for (sid, sk) in &skill_meta {
                if sk.get("branch").and_then(Value::as_str) != Some(br_key.as_str()) {
                    continue;
                }
                let cur = rank_map.get(sid).copied().unwrap_or(0);
                let in_b = step_info_by_sid.get(sid);
                if in_b.is_none() && cur <= 0 {
                    continue;
                }
                let max_r = sk.get("max_rank").and_then(Value::as_i64).unwrap_or(5);
                let (ord, tgt, rsn) = match in_b {
                    Some((o, t, r)) => (*o, (*t).min(max_r), r.clone()),
                    None => (
                        999,
                        cur.min(max_r),
                        "현재 투자된 빌드 외 스킬 (기존 포인트 티어 누적 인정)".into(),
                    ),
                };
                let tier = sk.get("tier").and_then(Value::as_i64).unwrap_or(1);
                let done = cur >= tgt;
                let need_bp = (tier - 1).max(0) * 5;
                let mut pre_ok = inv_pts >= need_bp;
                if let Some(psid) = sk.get("prereq_skill_id").and_then(Value::as_str) {
                    if !psid.is_empty() {
                        let pr_need = sk.get("prereq_rank").and_then(Value::as_i64).unwrap_or(1);
                        if rank_map.get(psid).copied().unwrap_or(0) < pr_need {
                            pre_ok = false;
                        }
                    }
                }
                let name_ko = sk
                    .get("name_ko")
                    .and_then(Value::as_str)
                    .unwrap_or(sid)
                    .split('(')
                    .next()
                    .unwrap_or(sid)
                    .trim()
                    .to_string();
                let name_en = sk
                    .get("name_en")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                let status_lbl = if done {
                    "완료"
                } else if !pre_ok {
                    "선행 필요"
                } else if rem_pts > 0 {
                    "즉시 투자"
                } else {
                    "다음 포인트"
                };
                let sort_group = if done {
                    2
                } else if pre_ok {
                    0
                } else {
                    1
                };
                br_skills_raw.push((
                    sort_group,
                    ord,
                    sid.clone(),
                    json!({
                        "skill_id": sid,
                        "branch": br_key,
                        "name_ko": name_ko,
                        "name_en": name_en,
                        "tier": tier,
                        "sub_rank": Value::Null,
                        "build_step_order": if ord < 999 { Value::from(ord) } else { Value::Null },
                        "in_build": ord < 999,
                        "current_rank": cur,
                        "target_rank": tgt,
                        "max_rank": max_r,
                        "completed": done,
                        "prereq_met": pre_ok,
                        "status_label": status_lbl,
                        "reason": rsn,
                    }),
                ));
            }
            br_skills_raw.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| a.1.cmp(&b.1)).then_with(|| a.2.cmp(&b.2)));

            let mut sub_idx = 1i64;
            let mut skills_json = Vec::new();
            let mut top_skill_val = Value::Null;
            let mut top_ord = 9999i64;
            let mut rem_build_pts = 0i64;
            for (_, ord, _, mut sv) in br_skills_raw {
                let done = sv.get("completed").and_then(Value::as_bool).unwrap_or(false);
                if !done {
                    if let Some(obj) = sv.as_object_mut() {
                        obj.insert("sub_rank".into(), json!(sub_idx));
                    }
                    let cur = sv.get("current_rank").and_then(Value::as_i64).unwrap_or(0);
                    let tgt = sv.get("target_rank").and_then(Value::as_i64).unwrap_or(1);
                    rem_build_pts += (tgt - cur).max(0);
                    if top_skill_val.is_null() {
                        top_skill_val = sv.clone();
                        top_ord = if sv.get("prereq_met").and_then(Value::as_bool).unwrap_or(false) {
                            ord
                        } else {
                            ord + 500
                        };
                    }
                    sub_idx += 1;
                }
                skills_json.push(sv);
            }
            if !top_skill_val.is_null() && top_ord < best_overall_ord {
                best_overall_ord = top_ord;
                next_overall_val = top_skill_val.clone();
            }

            active_branches_tmp.push((
                top_ord,
                json!({
                    "branch": br_key,
                    "name_ko": br_ko,
                    "name_en": br_en,
                    "rank": 1,
                    "excluded_combat": false,
                    "invested_points": inv_pts,
                    "allocated_points": alloc_pts,
                    "remaining_build_points": rem_build_pts,
                    "badge_text": "",
                    "top_skill": top_skill_val,
                    "skills": skills_json,
                }),
            ));
        }

        active_branches_tmp.sort_by_key(|(ord, _)| *ord);
        let mut final_branches = Vec::new();
        for (idx, (_, mut bv)) in active_branches_tmp.into_iter().enumerate() {
            let rk = idx + 1;
            let sym = circled.get(idx).copied().unwrap_or("#");
            let badge = if !has_active_plan {
                let ap = bv.get("allocated_points").and_then(Value::as_i64);
                let ip = bv.get("invested_points").and_then(Value::as_i64).unwrap_or(0);
                match ap {
                    Some(a) if a > ip => format!("할당 {a}pt · 스캔 {ip}pt (세부 탭 [ 스캔)"),
                    Some(a) => format!("할당 {a}pt (숙련 플래너에서 목표 설정)"),
                    None if ip > 0 => format!("투자 {ip}pt (숙련 플래너에서 목표 설정)"),
                    None => "미설정 · 숙련 플래너에서 직접 구성".to_string(),
                }
            } else if let Some(ts) = bv.get("top_skill").filter(|v| !v.is_null()) {
                let tname = ts.get("name_ko").and_then(Value::as_str).unwrap_or("");
                let cur = ts.get("current_rank").and_then(Value::as_i64).unwrap_or(0);
                let tgt = ts.get("target_rank").and_then(Value::as_i64).unwrap_or(1);
                format!("{sym} {rk}순위 · {tname} {cur}→{tgt}")
            } else {
                format!("{sym} 목표 달성 완료")
            };
            if let Some(obj) = bv.as_object_mut() {
                obj.insert("rank".into(), if has_active_plan { json!(rk) } else { Value::Null });
                obj.insert("badge_text".into(), json!(badge));
            }
            final_branches.push(bv);
        }
        final_branches.extend(excluded_branches_tmp);

        let earned_by_lvl = (prof.character_level.clamp(1, 100) - 9).max(0);
        let invested_total: i64 = rank_map.values().copied().filter(|&v| v > 0).sum();
        let allocated_total: i64 = branch_allocated.values().copied().filter(|&v| v > 0).sum();
        let eff_invested = invested_total.max(allocated_total);
        let unaccounted = (earned_by_lvl - eff_invested - rem_pts).max(0);
        let mut budget_parts = vec![
            format!("Lv.{} 누적 {earned_by_lvl}pt", prof.character_level),
            format!("확인 투자 {invested_total}pt"),
        ];
        if allocated_total > 0 {
            budget_parts.push(format!("카테고리 할당 {allocated_total}pt"));
        }
        if prestige_count > 0 || !prestige_kept_skills.is_empty() {
            budget_parts.push(format!(
                "프레스티지 P{prestige_count} (7티어 영구 계승 {}개 · 0pt)",
                prestige_kept_skills.len()
            ));
        }
        budget_parts.push(format!("보유 잔여 {rem_pts}pt"));
        if unaccounted > 0 {
            budget_parts.push(format!("미스캔 {unaccounted}pt"));
        }
        let budget_note = budget_parts.join(" · ");
        let pt_status = if !has_active_plan {
            "내 숙련 계획 미설정 (숙련 플래너에서 직접 구성)".to_string()
        } else if rem_pts > 0 {
            format!("잔여 숙련 포인트 {rem_pts}pt · 즉시 투자 가능")
        } else {
            "다음 포인트 획득 시 추천 (현재 0pt)".to_string()
        };
        let spend_note = if !has_active_plan {
            "기본 추천 트리를 자동으로 채우지 않습니다. [5. 숙련 플래너]에서 내 트리를 직접 만들거나, 인게임 해골 화면에서 각 계열에 마우스를 올린 채 [ 키로 할당 포인트를 스캔하세요.".to_string()
        } else if !next_overall_val.is_null() {
            let n_ko = next_overall_val.get("name_ko").and_then(Value::as_str).unwrap_or("");
            let n_br = next_overall_val
                .get("branch")
                .and_then(Value::as_str)
                .and_then(|b| branch_ko_by_key.get(b))
                .cloned()
                .unwrap_or_default();
            let c_r = next_overall_val.get("current_rank").and_then(Value::as_i64).unwrap_or(0);
            let t_r = next_overall_val.get("target_rank").and_then(Value::as_i64).unwrap_or(1);
            if rem_pts > 0 {
                format!("지금 바로 투자 1순위: [{n_br}] {n_ko} ({c_r}→{t_r})")
            } else {
                format!("다음 레벨업 시 1순위: [{n_br}] {n_ko} ({c_r}→{t_r})")
            }
        } else {
            "활성 아키타입의 모든 목표 스킬을 달성했습니다!".to_string()
        };

        let surplus_100 = (91 - sim_total_pts).max(0);
        let roadmap_val = json!({
            "invested_points": invested_total,
            "remaining_points": rem_pts,
            "surplus_points_at_100": surplus_100,
            "level_100_summary": format!("{active_bname} · 핵심 {sim_total_pts}pt 완성 후 만렙 여유 {surplus_100}pt 자유 배분"),
            "active_stage": if active_stage_val.is_null() { Value::Null } else { active_stage_val },
            "stages": roadmap_stages,
            "surplus_recommendations": [],
        });

        // 6. Ability Guide & Equipped Professions
        let mut ability_guide = json!({});
        if let Some(chars) = self.bundle.growth_seed.get("living_characters").and_then(Value::as_array) {
            if let Some(cm) = chars
                .iter()
                .find(|c| c.get("character_key").and_then(Value::as_str) == Some(prof.character_key.as_str()))
                .or_else(|| chars.first())
            {
                let mut unlocks_out = Vec::new();
                if let Some(uls) = cm.get("unlocks").and_then(Value::as_array) {
                    for u in uls {
                        if let Some(ua) = u.as_array() {
                            if ua.len() >= 3 {
                                let ulv = ua[0].as_i64().unwrap_or(3);
                                unlocks_out.push(json!({
                                    "level": ulv,
                                    "slot": ua[1].as_str().unwrap_or(""),
                                    "desc": ua[2].as_str().unwrap_or(""),
                                    "unlocked": prof.character_level >= ulv,
                                    "remaining_levels": (ulv - prof.character_level).max(0),
                                }));
                            }
                        }
                    }
                }
                ability_guide = json!({
                    "character_key": cm.get("character_key").and_then(Value::as_str).unwrap_or(&prof.character_key),
                    "character_name_ko": cm.get("name_ko").and_then(Value::as_str).unwrap_or(&prof.character_key),
                    "character_name_en": cm.get("name_en").and_then(Value::as_str).unwrap_or(""),
                    "character_level": prof.character_level,
                    "role_summary": cm.get("role_summary").and_then(Value::as_str).unwrap_or(""),
                    "unlocks": unlocks_out,
                    "prestige_cross_passive": cm.get("prestige_cross_passive").and_then(Value::as_str).unwrap_or(""),
                    "prestige_cross_tactical": cm.get("prestige_cross_tactical").and_then(Value::as_str).unwrap_or(""),
                });
            }
        }

        let mut profs_out = Vec::new();
        for (pname, plvl) in [
            (&prof.primary_profession, prof.primary_prof_level),
            (&prof.secondary_profession, prof.secondary_prof_level),
        ] {
            if !pname.trim().is_empty() {
                let p_low = pname.trim().to_lowercase();
                let p_meta = self
                    .bundle
                    .profession_and_cosmetics
                    .get("professions")
                    .and_then(|m| m.get(&p_low));
                let name_ko = p_meta
                    .and_then(|v| v.get("short_ko").or_else(|| v.get("name_ko")))
                    .and_then(Value::as_str)
                    .unwrap_or(pname);
                profs_out.push(json!({
                    "name": p_low,
                    "name_ko": name_ko,
                    "level": plvl,
                    "tier_label": format!("숙련 Lv.{plvl}"),
                    "material_hint": "",
                }));
            }
        }

        // Enrich full 5-branch skill tree catalog for Interactive Square-Tile Custom Mastery Planner
        let mut tier7_skills_out: Vec<Value> = Vec::new();
        let planner_skills: Vec<Value> = skill_meta
            .iter()
            .map(|(sid, v)| {
                let mut obj = v.clone();
                let is_kept = prestige_kept_set.contains(sid);
                let tier_n = v.get("tier").and_then(Value::as_i64).unwrap_or(1);
                if tier_n == 7 {
                    let br_k = v.get("branch").and_then(Value::as_str).unwrap_or("");
                    tier7_skills_out.push(json!({
                        "skill_id": sid,
                        "name_ko": v.get("name_ko").and_then(Value::as_str).unwrap_or(sid),
                        "name_en": v.get("name_en").and_then(Value::as_str).unwrap_or(""),
                        "branch": br_k,
                        "branch_ko": branch_ko_by_key.get(br_k).cloned().unwrap_or_else(|| br_k.to_string()),
                        "kept": is_kept,
                    }));
                }
                if let Some(m) = obj.as_object_mut() {
                    m.insert(
                        "current_rank".into(),
                        json!(rank_map.get(sid).copied().unwrap_or(0)),
                    );
                    m.insert("prestige_kept".into(), json!(is_kept));
                }
                obj
            })
            .collect();
        tier7_skills_out.sort_by(|a, b| {
            a["branch"]
                .as_str()
                .cmp(&b["branch"].as_str())
                .then_with(|| a["name_ko"].as_str().cmp(&b["name_ko"].as_str()))
        });
        let planner_branches: Vec<Value> = branch_order
            .iter()
            .map(|(bk, bko, ben, _)| {
                json!({
                    "branch": bk,
                    "name_ko": bko,
                    "name_en": ben,
                    "invested_points": branch_invested.get(bk).copied().unwrap_or(0),
                    "allocated_points": branch_allocated.get(bk).copied(),
                })
            })
            .collect();
        let tier_row_slots = self
            .bundle
            .growth_seed
            .get("tier_row_slots")
            .cloned()
            .unwrap_or_else(|| json!({}));

        json!({
            "profile": prof,
            "has_active_plan": has_active_plan,
            "branch_allocated_points": branch_allocated,
            "prestige": {
                "count": prestige_count,
                "kept_skills": prestige_kept_skills,
                "tier7_skills": tier7_skills_out,
            },
            "universal_must_picks": must_picks_out,
            "weapon_preferences": weapon_prefs_catalog,
            "active_weapon_pref": active_weapon_pref,
            "meta_guidance_banner": meta_banner,
            "builds": builds_out,
            "skills": planner_skills,
            "planner_catalog": {
                "branches": planner_branches,
                "tier_row_slots": tier_row_slots,
                "max_budget_points": 91,
                "user_skill_ranks": rank_map,
                "branch_allocated_points": branch_allocated,
                "prestige_count": prestige_count,
                "prestige_kept_skills": prestige_kept_skills,
            },
            "steps": steps_out,
            "professions": profs_out,
            "profession_materials": self.build_profession_materials_json(),
            "cosmetics": self.list_cosmetics_vec(None),
            "xp_snapshot": self.get_xp_snapshot(),
            "ability_guide": ability_guide,
            "mastery_roadmap": roadmap_val,
            "mastery_plan": {
                "has_active_plan": has_active_plan,
                "build_id": act_bid,
                "build_name": active_bname,
                "archetype_kind": active_kind,
                "weapon_pref": active_weapon_pref,
                "color_hex": active_color,
                "remaining_points": rem_pts,
                "point_status_label": pt_status,
                "budget_summary_note": budget_note,
                "spend_plan_note": spend_note,
                "profession_synergy_note": "인게임 [ 키로 숙련·할당 포인트·경험치·능력·직업·외형·샤토 제작 실시간 스캔 지원",
                "off_build_note": "",
                "next_overall": next_overall_val,
                "branches": final_branches,
            },
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_split_bilingual_smart_rust_balanced_and_wrapped() {
        assert_eq!(
            split_bilingual_smart_rust("치유 약병 (Healing Vial)"),
            ("치유 약병".to_string(), Some("Healing Vial".to_string()), true)
        );
        assert_eq!(
            split_bilingual_smart_rust("치유 약병 [Healing Vial]"),
            ("치유 약병".to_string(), Some("Healing Vial".to_string()), true)
        );
        assert_eq!(
            split_bilingual_smart_rust("장인의 도안 - 강철 집게 (Artisan Blueprint"),
            (
                "장인의 도안 - 강철 집게".to_string(),
                Some("Artisan Blueprint".to_string()),
                false
            )
        );
        assert_eq!(
            split_bilingual_smart_rust("치유 약병"),
            ("치유 약병".to_string(), None, false)
        );
    }

    #[test]
    fn test_build_map_pins_matches_english_and_alias_active_daily_quests() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_daily_pin_alias_test_{}",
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

        let mut store = NativeStore::open_for_game(
            &tmp_dir,
            "generic_test",
            Some(&db_path),
        )
        .expect("open temp store");
        store.bundle.map_guides = json!({
            "expedition_maps": {
                "zone_alpha": { "map_id": "zone_alpha", "name_ko": "알파 구역", "name_en": "Alpha Zone" }
            },
            "quest_map_pins": [
                {
                    "quest_id": "[일간] 상인A · 구두 수선",
                    "title_ko": "구두 수선",
                    "title_en": "Cobbler Task",
                    "giver": "상인A",
                    "map_id": "zone_alpha",
                    "nx": 0.54,
                    "ny": 0.84,
                    "precision": "farm_zone",
                    "cadence": "일간",
                    "landmark_ko": "작업장"
                },
                {
                    "quest_id": "[일간] 상인B · 맑은 물",
                    "title_ko": "맑은 물",
                    "title_en": "Pure Water",
                    "giver": "상인B",
                    "map_id": "zone_alpha",
                    "nx": 0.49,
                    "ny": 0.55,
                    "precision": "farm_zone",
                    "cadence": "일간",
                    "landmark_ko": "증류소"
                }
            ]
        });

        let pid = store.active_profile().profile_id;
        // Insert an active daily quest using its English-titled alias (matching bilingual F5 DBs!)
        store
            .conn
            .execute(
                "INSERT OR REPLACE INTO HA_UserQuestProgress (profile_id, quest_id, status, manual_confirmed, repeat_count, last_source, updated_at)
                 VALUES (?1, '[일간] 상인A · Cobbler Task', 'in_progress', 0, 0, 'test', datetime('now'))",
                params![pid],
            )
            .expect("insert active English-titled daily quest");

        let pins_json = store.build_map_pins_json("zone_alpha");
        let pins = pins_json["pins"].as_array().expect("pins array");
        assert_eq!(
            pins.len(),
            1,
            "English-titled active daily quest must match canonical Korean map pin (and exclude inactive Pure Water)"
        );
        assert_eq!(pins[0]["quest_id"].as_str(), Some("[일간] 상인A · 구두 수선"));
        assert_eq!(pins[0]["is_repeatable"].as_bool(), Some(true));
        assert_eq!(pins[0]["precision"].as_str(), Some("farm_zone"));

        drop(store);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_blank_default_mastery_prestige_allocated_and_starter_icons() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_v485_growth_icons_test_{}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&tmp_dir);
        let spec_dir = tmp_dir.join("games").join("generic_test");
        std::fs::create_dir_all(&spec_dir).expect("create spec dir");
        std::fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test"}"#,
        )
        .expect("write spec");
        let db_path = tmp_dir.join("test.sqlite3");

        let mut store =
            NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).expect("open store");
        store.bundle.growth_seed = json!({
            "mastery_branches": [
                {"branch": "cunning", "name_ko": "기교", "name_en": "Cunning", "excluded_combat": false}
            ],
            "all_tree_skills": [
                {"skill_id": "sk_t1", "branch": "cunning", "tier": 1, "max_rank": 5, "name_ko": "기본", "name_en": "Basic"},
                {"skill_id": "sk_t7", "branch": "cunning", "tier": 7, "max_rank": 1, "name_ko": "최상위", "name_en": "Capstone"}
            ],
            "metaforge_archetypes": [
                {"build_id": "mf_arch_1", "name": "추천 프리셋", "steps": [[1, "sk_t1", 5, "test"], [2, "sk_t7", 1, "cap"]]}
            ]
        });
        store.bundle.starter_icon_templates = json!({
            "square_templates": [{"id": "ID_Test_A", "t": "AAAA11112222333344445555"}],
            "wide_templates": [],
            "tooltip_75b": {"0123456789abcdef": "ID_Test_A"}
        });

        // 1. Fresh profile starts clean blank — NO unsolicited preset skills!
        let g0 = store.build_full_growth_json();
        assert_eq!(g0["has_active_plan"].as_bool(), Some(false));
        assert_eq!(g0["steps"].as_array().map(Vec::len), Some(0));

        // 2. Branch allocated points (`N 할당된 포인트`) persist and show in badge
        store.set_branch_allocated_point("cunning", 15);
        let g1 = store.build_full_growth_json();
        assert_eq!(g1["branch_allocated_points"]["cunning"].as_i64(), Some(15));
        assert!(g1["mastery_plan"]["branches"][0]["badge_text"]
            .as_str()
            .unwrap_or("")
            .contains("15pt"));

        // 3. Prestige Tier VII permanent keep (`0pt`, bypasses 30pt tier lock, marks skill completed)
        store.save_prestige_state(Some(1), Some(vec!["sk_t7".into()]));
        store.set_active_build_for_profile("mf_arch_1");
        let g2 = store.build_full_growth_json();
        assert_eq!(g2["has_active_plan"].as_bool(), Some(true));
        assert_eq!(g2["prestige"]["count"].as_i64(), Some(1));
        let t7_step = g2["steps"]
            .as_array()
            .unwrap()
            .iter()
            .find(|s| s["skill_id"].as_str() == Some("sk_t7"))
            .expect("t7 step");
        assert_eq!(t7_step["prereq_met"].as_bool(), Some(true));
        assert_eq!(t7_step["completed"].as_bool(), Some(true));

        // 4. Starter icons merge automatically on clean DB and respect `forget_vision_templates`
        let (sq, _, tt, _) = store.load_all_learned_vision_blobs();
        assert!(sq.contains("ID_Test_A"));
        assert!(tt.contains("ID_Test_A"));
        store.forget_vision_templates("ID_Test_A").expect("forget");
        let (sq2, _, tt2, _) = store.load_all_learned_vision_blobs();
        assert!(!sq2.contains("ID_Test_A"));
        assert!(!tt2.contains("ID_Test_A"));

        // 5. Exact-zero confirmation heals phantom scanned ranks even under monotonic=true,
        //    and `reset_user_skill_ranks` wipes scanned ranks cleanly (branch-scoped or all)
        store.set_skill_ranks_batch(&[("sk_t1".into(), 4), ("sk_t7".into(), 1)], true);
        let pid = store.active_profile().profile_id;
        assert_eq!(store.user_skill_ranks_map(pid).get("sk_t1").copied(), Some(4));
        // Non-exact 0 stays protected by monotonic=true
        store.set_skill_ranks_batch_with_exact_zeros(&[("sk_t1".into(), 0)], &HashSet::new(), true);
        assert_eq!(store.user_skill_ranks_map(pid).get("sk_t1").copied(), Some(4));
        // Confirmed exact 0/M heals phantom 4 -> 0 automatically
        let mut ez = HashSet::new();
        ez.insert("sk_t1".to_string());
        store.set_skill_ranks_batch_with_exact_zeros(&[("sk_t1".into(), 0)], &ez, true);
        assert_eq!(store.user_skill_ranks_map(pid).get("sk_t1").copied(), Some(0));
        // Full reset clears remaining scanned rows
        let cleared = store.reset_user_skill_ranks(None);
        assert!(cleared >= 1);
        assert!(store.user_skill_ranks_map(pid).is_empty());

        drop(store);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_v489_partial_profession_preserve_corrupt_map_and_single_skill_step() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_v489_audit_fixes_test_{}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&tmp_dir);
        let spec_dir = tmp_dir.join("games").join("generic_test");
        std::fs::create_dir_all(&spec_dir).expect("create spec dir");
        std::fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test"}"#,
        )
        .expect("write spec");
        let db_path = tmp_dir.join("test_v489.sqlite3");

        let store =
            NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).expect("open store");

        // 1. Corrupt raster image bytes (`b"BROKEN"`) must fail header/EOF validation
        assert!(!is_valid_raster_image_bytes(b"BROKEN"));
        assert!(!is_valid_raster_image_bytes(&[0xFF, 0xD8, 0xFF, 0x00]));

        let read_profs = |st: &NativeStore| -> Vec<(String, i64)> {
            let p = st.active_profile();
            let mut out = Vec::new();
            if !p.primary_profession.is_empty() {
                out.push((p.primary_profession.clone(), p.primary_prof_level));
            }
            if !p.secondary_profession.is_empty() {
                out.push((p.secondary_profession.clone(), p.secondary_prof_level));
            }
            let mut tbl: Vec<(String, i64)> = Vec::new();
            let mut stmt = st
                .conn
                .prepare("SELECT name, level FROM HA_professions WHERE profile_id=?1 ORDER BY name ASC")
                .unwrap();
            let rows = stmt
                .query_map(params![p.profile_id], |r| Ok((r.get(0)?, r.get(1)?)))
                .unwrap();
            for row in rows {
                tbl.push(row.unwrap());
            }
            let mut sorted_out = out.clone();
            sorted_out.sort_by(|a, b| a.0.cmp(&b.0));
            assert_eq!(tbl, sorted_out, "HA_professions must match HA_UserProfile atomically");
            out
        };

        // 2. Equip two professions `("craft_a", 40)` + `("craft_b", 72)`
        let init_out = store
            .apply_profession_observations(
                &[
                    ProfessionObs {
                        name: "craft_a".into(),
                        level: Some(40),
                    },
                    ProfessionObs {
                        name: "craft_b".into(),
                        level: Some(72),
                    },
                ],
                true,
            )
            .expect("initial 2-slot save");
        assert!(matches!(init_out, ProfessionSaveOutcome::Updated(_)));
        assert_eq!(
            read_profs(&store),
            vec![("craft_a".into(), 40), ("craft_b".into(), 72)]
        );

        // 2a. Partial scan of secondary slot WITH UNREAD LEVEL (`None`) preserves slot 1 AND keeps level 72!
        let part_none = store
            .apply_profession_observations(
                &[ProfessionObs {
                    name: "craft_b".into(),
                    level: None,
                }],
                false,
            )
            .expect("partial scan unread level");
        assert!(matches!(part_none, ProfessionSaveOutcome::Updated(_)));
        assert_eq!(
            read_profs(&store),
            vec![("craft_a".into(), 40), ("craft_b".into(), 72)]
        );

        // 2b. Partial scan of secondary slot WITH new level 1 updates ONLY slot 2 (never duplicates slot 2 into slot 1!)
        let part_lvl = store
            .apply_profession_observations(
                &[ProfessionObs {
                    name: "craft_b".into(),
                    level: Some(1),
                }],
                false,
            )
            .expect("partial scan level 1");
        assert!(matches!(part_lvl, ProfessionSaveOutcome::Updated(_)));
        let prof_after = store.active_profile();
        assert_eq!(prof_after.primary_profession, "craft_a");
        assert_eq!(prof_after.primary_prof_level, 40);
        assert_eq!(prof_after.secondary_profession, "craft_b");
        assert_eq!(prof_after.secondary_prof_level, 1);
        assert_eq!(
            read_profs(&store),
            vec![("craft_a".into(), 40), ("craft_b".into(), 1)]
        );

        // 2c. Partial scan observing a 3rd unknown profession while 2 slots are full holds safely
        let held = store
            .apply_profession_observations(
                &[ProfessionObs {
                    name: "craft_c".into(),
                    level: Some(15),
                }],
                false,
            )
            .expect("3rd profession hold");
        assert!(matches!(held, ProfessionSaveOutcome::HeldThirdProfession { .. }));
        assert_eq!(
            read_profs(&store),
            vec![("craft_a".into(), 40), ("craft_b".into(), 1)]
        );

        // 2d. Explicit replace with duplicate profession names returns an error cleanly
        let dup_err = store.apply_profession_observations(
            &[
                ProfessionObs {
                    name: "craft_a".into(),
                    level: Some(10),
                },
                ProfessionObs {
                    name: "craft_a".into(),
                    level: Some(10),
                },
            ],
            true,
        );
        assert!(dup_err.is_err());

        // 3. Per-skill `+1` / `-1` (`set_skill_rank_single`) increments and deletes 0-rank rows cleanly
        let pid = store.active_profile().profile_id;
        store.set_skill_rank_single("sk_step", 1);
        assert_eq!(store.user_skill_ranks_map(pid).get("sk_step").copied(), Some(1));
        store.set_skill_rank_single("sk_step", 2);
        assert_eq!(store.user_skill_ranks_map(pid).get("sk_step").copied(), Some(2));
        store.set_skill_rank_single("sk_step", 0);
        assert!(!store.user_skill_ranks_map(pid).contains_key("sk_step"));

        // 4. `learn_hover_template_outcome_ex` distinguishes `Saved`, `AlreadyLearned`, `ConflictHeld`, and `ReboundConflict`
        store
            .conn
            .execute(
                "INSERT INTO items(id, en, ko, base_ko, active) VALUES('ID_Sample', 'Sample', '표본', '표본', 1), ('ID_Other', 'Other', '다른품목', '다른품목', 1)",
                [],
            )
            .unwrap();
        let o1 = store.learn_hover_template_outcome("ID_Sample", "AAAA11112222333344445555", false);
        let o2 = store.learn_hover_template_outcome("ID_Sample", "AAAA11112222333344445555", false);
        // Passive hover with same template bytes for a DIFFERENT item_id must report ConflictHeld (never AlreadyLearned!)
        let o3 = store.learn_hover_template_outcome("ID_Other", "AAAA11112222333344445555", false);
        // Manual `?` teach (`manual_override = true`) rebinds the conflicting template to the user-confirmed item_id!
        let o4 = store.learn_hover_template_outcome_ex("ID_Other", "AAAA11112222333344445555", false, true);
        let o5 = store.learn_hover_template_outcome("ID_Other", "AAAA11112222333344445555", false);
        assert_eq!(o1, TeachTemplateOutcome::Saved);
        assert_eq!(o2, TeachTemplateOutcome::AlreadyLearned);
        assert_eq!(o3, TeachTemplateOutcome::ConflictHeld("ID_Sample".into()));
        assert_eq!(o4, TeachTemplateOutcome::ReboundConflict("ID_Sample".into()));
        assert_eq!(o5, TeachTemplateOutcome::AlreadyLearned);

        drop(store);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_v4817_fresh_vs_existing_user_preset_migration_and_mirror_neutral_suppression() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_store_v4817_test_{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir_all(&tmp_dir).unwrap();

        let spec_dir = tmp_dir.join("games").join("generic_test");
        std::fs::create_dir_all(&spec_dir).unwrap();
        std::fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test"}"#,
        )
        .unwrap();

        // 1) Fresh installation DB -> defaults to `Smart` preset with `smart_migration_prompt == "0"`
        let fresh_db = tmp_dir.join("fresh_v4817.sqlite3");
        let mut st_fresh =
            NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&fresh_db)).expect("open fresh");
        assert_eq!(st_fresh.get_setting("overlay.ux_preset.v1", ""), "smart");
        assert_eq!(st_fresh.get_setting("overlay.slot_display_mode.v1", ""), "context");
        assert_eq!(st_fresh.get_setting("overlay.hover_density.v1", ""), "smart");
        assert_eq!(st_fresh.get_setting("overlay.focus_mode.v1", ""), "1");
        assert_eq!(st_fresh.get_setting("overlay.hotkey_hud_enabled.v1", ""), "0");
        assert_eq!(st_fresh.get_setting("overlay.compass_show_bookmarks.v1", ""), "0");
        assert_eq!(st_fresh.get_setting("overlay.smart_migration_prompt.v1", ""), "0");

        // Preset switching (`Minimal` -> `Detailed` -> `Smart`) + custom override persistence
        st_fresh.apply_ux_preset("minimal");
        assert_eq!(st_fresh.get_setting("overlay.ux_preset.v1", ""), "minimal");
        assert_eq!(st_fresh.get_setting("overlay.hover_density.v1", ""), "minimal");
        st_fresh.set_setting("overlay.track_prof_slots.v1", "1");
        assert_eq!(st_fresh.get_setting("overlay.track_prof_slots.v1", ""), "1");

        // Mirror Board neutral/quest_ready color & badge suppression check
        st_fresh
            .conn
            .execute(
                "INSERT INTO items(id, en, ko, base_ko, price, quests, active) VALUES
                 ('ID_Common', 'Common Bolt', '일반 볼트', '일반 볼트', 30, '[]', 1),
                 ('ID_Need', 'Quest Grain', '필수 곡물', '필수 곡물', 120, '[\"[메인] 보급 의뢰 ×3\"]', 1)",
                [],
            )
            .unwrap();
        let pid = st_fresh.active_profile().profile_id;
        st_fresh
            .conn
            .execute(
                "INSERT INTO HA_UserQuestProgress(profile_id, quest_id, status) VALUES(?1, '[메인] 보급 의뢰', 'in_progress')",
                params![pid],
            )
            .unwrap();
        st_fresh.refresh_catalog_cache();
        st_fresh
            .update_item_stock("ID_Need", Some(Some(1)), None, None)
            .unwrap();

        let grid = StitchedMirrorGrid {
            region: "stash".into(),
            region_ko: "일반 보관함".into(),
            cols: 2,
            is_wide: false,
            rows: vec![vec![
                StitchedMirrorCell {
                    state: "item".into(),
                    is_wide: false,
                    item_id: Some("ID_Common".into()),
                    qty: 2,
                    score: 0.92,
                    visual_sig64: 0x11,
                    patch_key: None,
                    thumb_url: None,
                    detail_override: None,
                },
                StitchedMirrorCell {
                    state: "item".into(),
                    is_wide: false,
                    item_id: Some("ID_Need".into()),
                    qty: 1,
                    score: 0.95,
                    visual_sig64: 0x22,
                    patch_key: None,
                    thumb_url: None,
                    detail_override: None,
                },
            ]],
            stitched_pages: 1,
            last_overlap_rows: 0,
        };
        let (preview, _, _) = st_fresh.record_stitched_inventory_scan(
            "stash",
            true,
            "stash_split",
            "창고 화면",
            "unit_test",
            4,
            vec![grid],
            Vec::new(),
        );
        assert_eq!(preview["candidates"].as_array().map(Vec::len), Some(2));
        let cells = st_fresh.mirror_board["grids"][0]["cells"]
            .as_array()
            .expect("mirror cells");
        assert_eq!(cells[0]["tier"].as_str(), Some("neutral"));
        assert_eq!(
            cells[0]["color"].as_str(),
            Some(""),
            "Ordinary neutral Mirror Board cells must NOT emit loud border colors"
        );
        assert_eq!(cells[0]["tag"].as_str(), Some(""));
        assert_eq!(cells[1]["tier"].as_str(), Some("quest_essential"));
        assert_ne!(cells[1]["color"].as_str(), Some(""));
        drop(st_fresh);

        // 2) Existing pre-v4.8.17 user DB -> preserves 100% of custom settings untouched & flags 1-click opt-in prompt!
        let legacy_db = tmp_dir.join("legacy_user.sqlite3");
        {
            let conn = Connection::open(&legacy_db).unwrap();
            conn.execute_batch(
                "CREATE TABLE settings (k TEXT PRIMARY KEY, v TEXT);
                 INSERT INTO settings(k, v) VALUES
                   ('db.owner_game_id', 'generic_test'),
                   ('overlay.hotkey_hud_enabled.v1', '1'),
                   ('overlay.hover_skin.v1', 'tactical'),
                   ('hover.compact_verdict.v1', '0');",
            )
            .unwrap();
        }
        let st_leg =
            NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&legacy_db)).expect("open legacy");
        assert_eq!(
            st_leg.get_setting("overlay.hotkey_hud_enabled.v1", ""),
            "1",
            "Existing user's hotkey_hud_enabled setting must NEVER be overwritten!"
        );
        assert_eq!(
            st_leg.get_setting("overlay.hover_skin.v1", ""),
            "tactical",
            "Existing user's hover_skin setting must NEVER be overwritten!"
        );
        assert_eq!(
            st_leg.get_setting("hover.compact_verdict.v1", ""),
            "0",
            "Existing user's compact_verdict setting must NEVER be overwritten!"
        );
        assert_eq!(st_leg.get_setting("overlay.ux_preset.v1", ""), "detailed");
        assert_eq!(st_leg.get_setting("overlay.smart_migration_prompt.v1", ""), "1");
        drop(st_leg);

        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_v4818_store_live_bag_first_t01_t02_t03_t04_t09_t13_t23_and_unknown_quest_qty() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_v4818_live_bag_store_test_{}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&tmp_dir);
        let spec_dir = tmp_dir.join("games").join("generic_test");
        std::fs::create_dir_all(&spec_dir).expect("create spec dir");
        std::fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test"}"#,
        )
        .expect("write spec");
        let db_path = tmp_dir.join("v4818_store.sqlite3");
        let mut st =
            NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).expect("open store");

        st.conn
            .execute_batch(
                "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) VALUES
                   ('ID_Q_Known', 'Grain Sack', '곡물 자루', '곡물 자루', 'Provisions', 'Common', 120, 10, 'C', '[\"[메인] 보급 의뢰 ×4\"]', 1),
                   ('ID_Q_Unk',   'Sealed Note', '봉인 서신', '봉인 서신', 'Quest', 'Rare', 50, 1, 'C', '[\"[메인] 비밀 서신\"]', 1),
                   ('ID_Mat_A',   'Iron Ingot', '철 주괴', '철 주괴', 'Materials', 'Common', 200, 10, 'B', '[]', 1),
                   ('ID_Mat_B',   'Copper Ore', '구리 광석', '구리 광석', 'Materials', 'Common', 90, 10, 'C', '[]', 1);",
            )
            .unwrap();
        st.refresh_catalog_cache();
        let pid = st.active_profile().profile_id;
        st.conn
            .execute(
                "INSERT INTO HA_UserQuestProgress(profile_id, quest_id, status) VALUES
                   (?1, '[메인] 보급 의뢰', 'in_progress'),
                   (?1, '[메인] 비밀 서신', 'in_progress')",
                params![pid],
            )
            .unwrap();

        // T01 & [P0-2.4]: Unscanned stash + live bag has 1/4 of `ID_Q_Known` -> `quest_essential` (+3),
        // while `ID_Q_Unk` (no `×N` tag and no `HA_QuestObjective.required_qty`) -> `quest_uncertain` (no fake +1)!
        let mut live_bag_1: HashMap<String, (i64, bool)> = HashMap::new();
        live_bag_1.insert("ID_Q_Known".into(), (1, false));
        let evals_t01 = st.evaluate_all_items_with_live_bag(Some(&live_bag_1), None, false);
        let ev_k1 = &evals_t01["ID_Q_Known"];
        assert_eq!(ev_k1.stash_confidence, StockConfidence::Unscanned);
        assert_eq!(ev_k1.bag_confidence, StockConfidence::LiveRecognized);
        assert_eq!(ev_k1.tier, "quest_essential");
        assert_eq!(ev_k1.active_quest_missing, 3);

        let ev_unk = &evals_t01["ID_Q_Unk"];
        assert!(ev_unk.active_quest_unknown, "[P0-2.4]: missing required_qty must set active_quest_unknown");
        assert_eq!(ev_unk.tier, "quest_uncertain");
        assert_eq!(ev_unk.active_quest_missing, 0, "[P0-2.4]: must not fabricate +1 shortage");

        // T04: Stale DB bag (`bag = 9` in SQLite) vs Live on-screen bag (`1`) + Live safe pocket (`1`)
        // -> Live bag REPLACES DB bag (`0` double-counting: total carried = 1 + 1 = 2, missing = 2, NOT 0!)
        st.update_item_stock("ID_Q_Known", None, Some(Some(9)), Some(3))
            .unwrap();
        let live_sp = LiveSafePocketObservation::from_counts(
            [("ID_Q_Known".to_string(), 1)].into_iter().collect(),
        );
        let evals_t04 = st.evaluate_all_items_with_live_bag(Some(&live_bag_1), Some(&live_sp), false);
        let ev_t04 = &evals_t04["ID_Q_Known"];
        assert_eq!(ev_t04.bag_qty, Some(1), "T04: live bag must replace stale DB bag=9");
        assert_eq!(ev_t04.safe_pocket_qty, 1, "T04: live safe pocket must replace DB safe_pocket=3");
        assert_eq!(ev_t04.active_quest_missing, 2, "T04: 4 - (1 + 1) = 2 missing (zero double-counting!)");

        // T03: Sync fresh trusted stash (`3`) + live bag (`1`) + live safe_pocket (`0`) = `4/4` -> `quest_ready`!
        st.update_item_stock("ID_Q_Known", Some(Some(3)), None, Some(0))
            .unwrap();
        let empty_sp = LiveSafePocketObservation::empty_confirmed();
        let evals_t03 = st.evaluate_all_items_with_live_bag(Some(&live_bag_1), Some(&empty_sp), false);
        let ev_t03 = &evals_t03["ID_Q_Known"];
        assert_eq!(ev_t03.stash_confidence, StockConfidence::TrustedRecentSync);
        assert_eq!(ev_t03.tier, "quest_ready");
        assert_eq!(ev_t03.active_quest_missing, 0);

        // T02: Event-driven stash invalidation (`raid_transition` / consumption event) marks prior stash `StaleSyncRecord`;
        // even if prior stash had `6` (>= 4), in raid with live bag `1`, acquire recommendation (`+3`) is preserved!
        st.update_item_stock("ID_Q_Known", Some(Some(6)), None, Some(0))
            .unwrap();
        st.mark_stash_stale_after_event("raid_transition");
        let evals_t02 = st.evaluate_all_items_with_live_bag(Some(&live_bag_1), Some(&empty_sp), false);
        let ev_t02 = &evals_t02["ID_Q_Known"];
        assert_eq!(ev_t02.stash_confidence, StockConfidence::StaleSyncRecord);
        assert_eq!(ev_t02.reference_stash_qty, Some(6));
        assert_eq!(ev_t02.tier, "quest_essential", "T02: stale stash=6 must not suppress raid shortage when live bag=1");
        assert_eq!(ev_t02.active_quest_missing, 3);

        // T09: Partial stash scan (`ID_Mat_B` only) MUST NOT reset unseen `ID_Mat_A` (`stash = 8`) to `0`!
        st.update_item_stock("ID_Mat_A", Some(Some(8)), None, None)
            .unwrap();
        st.record_scanned_inventory(
            "stash",
            true,
            vec![("ID_Mat_B".to_string(), 5, 1, 0.96)],
            json!({"grids": []}),
        );
        let sync_res = st.commit_stash_sync().expect("commit partial stash scan");
        assert_eq!(sync_res["applied_count"].as_u64(), Some(1));
        let evals_town = st.evaluate_all_items();
        assert_eq!(
            evals_town["ID_Mat_A"].stash_qty,
            Some(8),
            "T09: partial stash scan must never reset unseen ID_Mat_A to 0"
        );
        assert_eq!(evals_town["ID_Mat_B"].stash_qty, Some(5));

        // T13: Profile switch isolates stash/quests & bumps `profile_epoch`
        let ep_before = st.profile_epoch;
        let p2 = st.create_profile("보조 프로필", "default", 1).expect("create profile 2");
        st.switch_profile(p2.profile_id).expect("switch to profile 2");
        assert!(st.profile_epoch > ep_before, "T13: switch_profile must bump profile_epoch");
        let evals_p2 = st.evaluate_all_items_with_live_bag(Some(&HashMap::new()), Some(&empty_sp), false);
        assert_eq!(evals_p2["ID_Mat_A"].stash_qty, None, "T13: profile 2 must not inherit profile 1 stash");

        // T23: Smart / Minimal / Detailed preset transitions preserve custom non-preset settings
        st.set_setting("overlay.protect_prof_mats.v1", "1");
        assert_eq!(st.apply_ux_preset("minimal"), "minimal");
        assert_eq!(st.get_setting("overlay.ux_preset.v1", ""), "minimal");
        assert_eq!(st.apply_ux_preset("detailed"), "detailed");
        assert_eq!(st.get_setting("overlay.ux_preset.v1", ""), "detailed");
        assert_eq!(st.apply_ux_preset("smart"), "smart");
        assert_eq!(st.get_setting("overlay.ux_preset.v1", ""), "smart");
        assert_eq!(st.get_setting("overlay.protect_prof_mats.v1", ""), "1");

        drop(st);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_t26_past_safe_pocket_3_actual_0_recognition_failure() {
        // T26: Past DB safe pocket recorded 3, actual safe pocket in current raid is 0, and current live safe-pocket
        // recognition failed (`live_safe_pocket = None`):
        // 1) Past safe pocket 3 MUST NOT remove current acquire recommendation (`1/4` in live bag -> `+3` missing!),
        // 2) Past safe pocket 3 MUST NOT unprotect essential quest items currently held in live bag!
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_store_t26_test_{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let _ = std::fs::remove_dir_all(&tmp_dir);
        let spec_dir = tmp_dir.join("games").join("generic_test");
        std::fs::create_dir_all(&spec_dir).unwrap();
        std::fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test"}"#,
        )
        .unwrap();
        let db_path = tmp_dir.join("t26.sqlite3");
        let mut st = NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).unwrap();
        st.conn
            .execute_batch(
                "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) VALUES
                   ('ID_Q_Grain', 'Grain Sack', '곡물 자루', '곡물 자루', 'Provisions', 'Common', 100, 10, 'C', '[\"[메인] 보급 의뢰 ×4\"]', 1),
                   ('ID_Silver',  'Silver Cup', '은잔', '은잔', 'Valuables', 'Rare', 380, 1, 'A', '[]', 1);",
            )
            .unwrap();
        st.refresh_catalog_cache();
        let pid = st.active_profile().profile_id;
        st.conn
            .execute(
                "INSERT INTO HA_UserQuestProgress(profile_id, quest_id, status) VALUES (?1, '[메인] 보급 의뢰', 'in_progress')",
                params![pid],
            )
            .unwrap();

        // Past session saved `safe_pocket = 3` in DB.
        // 1) In Town (`evaluate_all_items`), freshly synced DB safe pocket is `TrustedRecentSync`;
        //    even BEFORE any explicit `mark_stash_stale_after_event`, entering Raid (`RaidLiveBagFirst`)
        //    with failed live safe-pocket recognition (`live_safe_pocket = None`) MUST treat DB safe pocket
        //    as `StaleSyncRecord` (never counting unverified `3` as confirmed in-raid stock)!
        st.update_item_stock("ID_Q_Grain", None, None, Some(3)).unwrap();
        assert_eq!(
            st.evaluate_all_items()["ID_Q_Grain"].safe_pocket_confidence,
            StockConfidence::TrustedRecentSync
        );

        let mut live_bag: HashMap<String, (i64, bool)> = HashMap::new();
        live_bag.insert("ID_Q_Grain".into(), (1, false));
        let evals_pre_event = st.evaluate_all_items_with_live_bag(Some(&live_bag), None, false);
        assert_eq!(
            evals_pre_event["ID_Q_Grain"].safe_pocket_confidence,
            StockConfidence::StaleSyncRecord,
            "T26: RaidLiveBagFirst without live safe-pocket recognition must never treat DB safe pocket as TrustedRecentSync"
        );
        assert_eq!(evals_pre_event["ID_Q_Grain"].tier, "quest_essential");
        assert_eq!(evals_pre_event["ID_Q_Grain"].active_quest_missing, 3);

        // 2) After raid transition (`mark_stash_stale_after_event`), even Town evaluation treats it as `StaleSyncRecord`!
        st.mark_stash_stale_after_event("raid_transition");
        assert_eq!(
            st.evaluate_all_items()["ID_Q_Grain"].safe_pocket_confidence,
            StockConfidence::StaleSyncRecord
        );
        // `live_safe_pocket = None` simulates live safe-pocket recognition failure!
        let evals = st.evaluate_all_items_with_live_bag(Some(&live_bag), None, false);
        let ev_q = &evals["ID_Q_Grain"];
        assert_eq!(
            ev_q.tier, "quest_essential",
            "T26: stale safe pocket=3 must NOT suppress active quest shortage when live safe pocket failed recognition, got tier={}",
            ev_q.tier
        );
        assert_eq!(ev_q.active_quest_missing, 3, "T26: 4 required - 1 live bag = 3 missing");
        assert_eq!(ev_q.safe_pocket_qty, 0, "T26: unverified past safe pocket must not count as confirmed raid stock");
        assert_eq!(ev_q.safe_pocket_confidence, StockConfidence::StaleSyncRecord);
        assert_eq!(ev_q.reference_safe_pocket_qty, Some(3), "T26: reference safe pocket preserved without deletion");

        // Distinguish live recognition failure (`ItemUnidentified` / `None`) vs confirmed actual `0` (`empty_confirmed`),
        // and verify `NativeStore` end-to-end `QuantityUncertain` preservation (`T31`)!
        let sp_unidentified = LiveSafePocketObservation {
            totals: HashMap::new(),
            has_unidentified_slot: true,
        };
        let evals_unid = st.evaluate_all_items_with_live_bag(Some(&live_bag), Some(&sp_unidentified), false);
        assert_eq!(evals_unid["ID_Q_Grain"].safe_pocket_confidence, StockConfidence::ItemUnidentified);
        assert_eq!(evals_unid["ID_Q_Grain"].reference_safe_pocket_qty, None);

        let sp_zero = LiveSafePocketObservation::empty_confirmed();
        let evals_zero = st.evaluate_all_items_with_live_bag(Some(&live_bag), Some(&sp_zero), false);
        assert_eq!(evals_zero["ID_Q_Grain"].safe_pocket_confidence, StockConfidence::LiveRecognized);
        assert_eq!(evals_zero["ID_Q_Grain"].reference_safe_pocket_qty, Some(0));

        let mut sp_qty_unc = LiveSafePocketObservation::default();
        sp_qty_unc.totals.insert("ID_Q_Grain".into(), (1, true));
        let evals_qty_unc = st.evaluate_all_items_with_live_bag(Some(&live_bag), Some(&sp_qty_unc), false);
        assert_eq!(evals_qty_unc["ID_Q_Grain"].safe_pocket_confidence, StockConfidence::QuantityUncertain);
        assert_eq!(evals_qty_unc["ID_Q_Grain"].active_quest_missing, 3);

        // Also verify past safe pocket=3 NEVER unprotects required items in live bag (`4/4` in live bag: Slot 0 = 2, Slot 1 = 2)
        let mut live_bag_full: HashMap<String, (i64, bool)> = HashMap::new();
        live_bag_full.insert("ID_Q_Grain".into(), (4, false));
        let evals_full = st.evaluate_all_items_with_live_bag(Some(&live_bag_full), None, false);
        let names: HashMap<String, String> = [
            ("ID_Q_Grain".into(), "곡물 자루".into()),
            ("ID_Silver".into(), "은잔".into()),
        ]
        .into_iter()
        .collect();
        let bag_ctx = crate::recommend::LiveBagContext {
            capacity: 2,
            used: 2,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 1,
            slots: vec![
                crate::recommend::LiveBagSlotInput::identified(0, "ID_Q_Grain", 2, 10, false),
                crate::recommend::LiveBagSlotInput::identified(1, "ID_Q_Grain", 2, 10, false),
            ],
        };
        let sv = crate::recommend::evaluate_live_bag_swap_lang(
            &evals_full["ID_Silver"],
            &bag_ctx,
            &evals_full,
            &names,
            |v| format!("₩{v}"),
            "ko",
        )
        .unwrap();
        assert_eq!(
            sv.action, "no_safe_swap",
            "T26: stale safe pocket=3 must NEVER unlock disposal of live bag's 4/4 required quest stacks"
        );

        drop(st);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_t30_legacy_stash_db_without_sync_metadata() {
        // T30: Legacy pre-v4.8.18 stash DB row lacking sync sequence/source/timestamp trust metadata:
        // 1) Must NOT be automatically classified as `TrustedRecentSync` (`StaleSyncRecord` instead),
        // 2) Legacy DB data must NOT be deleted (preserved as reference `reference_stash_qty = Some(6)`),
        // 3) Once an explicit trusted sync occurs, restores cleanly to `TrustedRecentSync`!
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_store_t30_test_{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let _ = std::fs::remove_dir_all(&tmp_dir);
        let spec_dir = tmp_dir.join("games").join("generic_test");
        std::fs::create_dir_all(&spec_dir).unwrap();
        std::fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test"}"#,
        )
        .unwrap();
        let db_path = tmp_dir.join("t30_legacy.sqlite3");
        let mut st = NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).unwrap();
        st.conn
            .execute_batch(
                "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) VALUES
                   ('ID_Q_Legacy', 'Grain Sack', '곡물 자루', '곡물 자루', 'Provisions', 'Common', 100, 10, 'C', '[\"[메인] 보급 의뢰 ×4\"]', 1);",
            )
            .unwrap();
        st.refresh_catalog_cache();
        let pid = st.active_profile().profile_id;
        st.conn
            .execute(
                "INSERT INTO HA_UserQuestProgress(profile_id, quest_id, status) VALUES (?1, '[메인] 보급 의뢰', 'in_progress')",
                params![pid],
            )
            .unwrap();

        // Simulate pre-v4.8.18 legacy `HA_StashInventory` row (`source='manual'`, no `stash.item_sync_seq` metadata)
        st.conn
            .execute(
                "INSERT INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                 VALUES (?1, 'ID_Q_Legacy', 'stash', 6, 'manual', '2026-12-01 10:00:00')",
                params![pid],
            )
            .unwrap();

        let mut live_bag: HashMap<String, (i64, bool)> = HashMap::new();
        live_bag.insert("ID_Q_Legacy".into(), (1, false));
        let evals_legacy = st.evaluate_all_items_with_live_bag(Some(&live_bag), None, false);
        let ev_leg = &evals_legacy["ID_Q_Legacy"];
        assert_eq!(
            ev_leg.stash_confidence,
            StockConfidence::StaleSyncRecord,
            "T30: legacy stash row without sync metadata must NOT be classified as TrustedRecentSync"
        );
        assert_eq!(ev_leg.reference_stash_qty, Some(6), "T30: legacy DB quantity=6 must be preserved as reference");
        assert_eq!(ev_leg.tier, "quest_essential", "T30: unverified legacy stash=6 must not suppress raid shortage");
        assert_eq!(ev_leg.active_quest_missing, 3);

        let persisted_qty: i64 = st
            .conn
            .query_row(
                "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id='ID_Q_Legacy' AND location='stash'",
                params![pid],
                |r| r.get(0),
            )
            .unwrap();
        assert_eq!(persisted_qty, 6, "T30: legacy DB row must never be deleted or zeroed");

        // Now perform an explicit trusted stash sync (`F4` / `commit_stash_sync`) -> restored to `TrustedRecentSync`!
        st.record_scanned_inventory(
            "stash",
            true,
            vec![("ID_Q_Legacy".to_string(), 6, 1, 0.96)],
            json!({"grids": []}),
        );
        st.commit_stash_sync().expect("explicit stash sync");
        let evals_synced = st.evaluate_all_items_with_live_bag(Some(&live_bag), None, false);
        let ev_syn = &evals_synced["ID_Q_Legacy"];
        assert_eq!(ev_syn.stash_confidence, StockConfidence::TrustedRecentSync);
        assert_eq!(ev_syn.tier, "quest_ready");
        assert_eq!(ev_syn.active_quest_missing, 0);

        drop(st);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }
}
