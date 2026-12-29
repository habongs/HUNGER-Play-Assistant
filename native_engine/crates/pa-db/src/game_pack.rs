//! Declarative Multi-Game `GamePack` & `GameSpec` loader + Anti-Cheat Safety Gate.
//!
//! Reads `games/<game_id>/game_spec.json` and `games/<game_id>/data/*.json` directly with
//! zero hardcoded game constants, supporting `HUNGER`, `Escape from Tarkov`, `Tactical FPS`,
//! and any future game pack folder dropped into `games/`.

use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

static EMBEDDED_ASSETS: OnceLock<HashMap<String, Vec<u8>>> = OnceLock::new();

pub fn register_embedded_assets(assets: HashMap<String, Vec<u8>>) {
    let _ = EMBEDDED_ASSETS.set(assets);
}

pub fn get_embedded_asset(rel_key: &str) -> Option<&'static [u8]> {
    let norm = rel_key.trim_start_matches('/').replace('\\', "/");
    EMBEDDED_ASSETS
        .get()
        .and_then(|m| m.get(&norm))
        .map(Vec::as_slice)
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct WindowMatchSpec {
    #[serde(default)]
    pub title_regex: String,
    #[serde(default)]
    pub window_classes: Vec<String>,
    #[serde(default = "default_min_w")]
    pub min_client_width: i32,
    #[serde(default = "default_min_h")]
    pub min_client_height: i32,
    #[serde(default)]
    pub switch_prompt: String,
}

fn default_min_w() -> i32 {
    455
}
fn default_min_h() -> i32 {
    90
}

impl Default for WindowMatchSpec {
    fn default() -> Self {
        Self {
            title_regex: String::new(),
            window_classes: Vec::new(),
            min_client_width: 455,
            min_client_height: 90,
            switch_prompt: String::new(),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CurrencySpec {
    #[serde(default = "default_currency_name")]
    pub base_unit_name: String,
    #[serde(default = "default_currency_sym")]
    pub base_unit_symbol: String,
}

fn default_currency_name() -> String {
    "unit".into()
}
fn default_currency_sym() -> String {
    "동".into()
}

impl Default for CurrencySpec {
    fn default() -> Self {
        Self {
            base_unit_name: default_currency_name(),
            base_unit_symbol: default_currency_sym(),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ExcludeRectSpec {
    #[serde(default)]
    pub label: String,
    pub x0: f32,
    pub y0: f32,
    pub x1: f32,
    pub y1: f32,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct IconMaskSpec {
    #[serde(default = "default_border_margin")]
    pub border_margin_ratio: f32,
    #[serde(default = "default_min_border_px")]
    pub min_border_px: usize,
    #[serde(default)]
    pub exclude_rects: Vec<ExcludeRectSpec>,
}

fn default_border_margin() -> f32 {
    0.125
}
fn default_min_border_px() -> usize {
    4
}

impl Default for IconMaskSpec {
    fn default() -> Self {
        Self {
            border_margin_ratio: 0.125,
            min_border_px: 4,
            exclude_rects: Vec::new(),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct HighlightSpec {
    #[serde(default = "default_bgr_low")]
    pub bgr_low: [u8; 3],
    #[serde(default = "default_bgr_high")]
    pub bgr_high: [u8; 3],
    #[serde(default = "default_side_hit")]
    pub side_hit_ratio: f32,
}

fn default_bgr_low() -> [u8; 3] {
    [65, 130, 115]
}
fn default_bgr_high() -> [u8; 3] {
    [255, 255, 255]
}
fn default_side_hit() -> f32 {
    0.58
}

impl Default for HighlightSpec {
    fn default() -> Self {
        Self {
            bgr_low: default_bgr_low(),
            bgr_high: default_bgr_high(),
            side_hit_ratio: 0.58,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct LandmarkSpec {
    #[serde(default = "default_lm_size")]
    pub base_size: usize,
    #[serde(default = "default_lm_grid")]
    pub grid_rows: usize,
    #[serde(default = "default_lm_grid")]
    pub grid_cols: usize,
    #[serde(default = "default_lm_step")]
    pub tile_step: usize,
    #[serde(default = "default_lm_tile")]
    pub tile_size: usize,
    #[serde(default = "default_lm_off")]
    pub tile_offset: usize,
    #[serde(default = "default_lm_bg")]
    pub bg_value: f32,
    #[serde(default = "default_lm_dark")]
    pub dark_value: f32,
    #[serde(default = "default_lm_bright")]
    pub bright_value: f32,
    #[serde(default = "default_lm_tiles")]
    pub bright_tiles: Vec<[usize; 2]>,
    #[serde(default = "default_lm_min_score")]
    pub min_match_score: f32,
    #[serde(default = "default_lm_left_ratio")]
    pub left_side_max_x_ratio: f32,
}

fn default_lm_size() -> usize { 28 }
fn default_lm_grid() -> usize { 3 }
fn default_lm_step() -> usize { 9 }
fn default_lm_tile() -> usize { 8 }
fn default_lm_off() -> usize { 1 }
fn default_lm_bg() -> f32 { 15.0 }
fn default_lm_dark() -> f32 { 45.0 }
fn default_lm_bright() -> f32 { 225.0 }
fn default_lm_tiles() -> Vec<[usize; 2]> {
    vec![[0, 0], [0, 1], [0, 2], [1, 1], [2, 0]]
}
fn default_lm_min_score() -> f32 { 0.62 }
fn default_lm_left_ratio() -> f32 { 0.25 }

impl Default for LandmarkSpec {
    fn default() -> Self {
        Self {
            base_size: 28,
            grid_rows: 3,
            grid_cols: 3,
            tile_step: 9,
            tile_size: 8,
            tile_offset: 1,
            bg_value: 15.0,
            dark_value: 45.0,
            bright_value: 225.0,
            bright_tiles: default_lm_tiles(),
            min_match_score: 0.62,
            left_side_max_x_ratio: 0.25,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct VisionSpec {
    #[serde(default = "default_ref_w")]
    pub reference_width: u32,
    #[serde(default = "default_ref_pitch")]
    pub reference_pitch: u32,
    #[serde(default = "default_ref_slot")]
    pub reference_slot_size: u32,
    #[serde(default = "default_wide_mult")]
    pub wide_slot_multiplier: u32,
    #[serde(default = "default_tmpl_sz")]
    pub template_size: usize,
    #[serde(default = "default_min_ncc")]
    pub min_ncc: f32,
    #[serde(default = "default_min_margin")]
    pub min_margin: f32,
    #[serde(default)]
    pub highlight: HighlightSpec,
    #[serde(default)]
    pub icon_mask: IconMaskSpec,
    #[serde(default)]
    pub landmark: LandmarkSpec,
}

fn default_ref_w() -> u32 {
    1920
}
fn default_ref_pitch() -> u32 {
    84
}
fn default_ref_slot() -> u32 {
    80
}
fn default_wide_mult() -> u32 {
    2
}
fn default_tmpl_sz() -> usize {
    36
}
fn default_min_ncc() -> f32 {
    0.84
}
fn default_min_margin() -> f32 {
    0.045
}

impl Default for VisionSpec {
    fn default() -> Self {
        Self {
            reference_width: 1920,
            reference_pitch: 84,
            reference_slot_size: 80,
            wide_slot_multiplier: 2,
            template_size: 36,
            min_ncc: 0.84,
            min_margin: 0.045,
            highlight: HighlightSpec::default(),
            icon_mask: IconMaskSpec::default(),
            landmark: LandmarkSpec::default(),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RecommendationSpec {
    #[serde(default = "default_high_price")]
    pub default_high_price: i64,
    #[serde(default)]
    pub colors: HashMap<String, String>,
    #[serde(default)]
    pub legend: HashMap<String, String>,
}

fn default_high_price() -> i64 {
    1000
}

impl Default for RecommendationSpec {
    fn default() -> Self {
        let mut colors = HashMap::new();
        colors.insert("essential".into(), "#53F291".into());
        colors.insert("quest".into(), "#FF6068".into());
        colors.insert("quest_ready".into(), "#94A3B8".into());
        colors.insert("valuable".into(), "#53B4FF".into());
        colors.insert("neutral".into(), "#C0C9D1".into());
        Self {
            default_high_price: 1000,
            colors,
            legend: HashMap::new(),
        }
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct SafetySpec {
    #[serde(default)]
    pub anti_cheat_name: String,
    #[serde(default)]
    pub genre: String,
    #[serde(default)]
    pub risk_level: String,
    #[serde(default = "default_overlay_policy")]
    pub overlay_policy: String,
    #[serde(default)]
    pub policy_version: String,
    #[serde(default)]
    pub summary_ko: String,
    #[serde(default)]
    pub bullet_warnings: Vec<String>,
}

fn default_overlay_policy() -> String {
    "allowed_opt_in".into()
}

fn default_true_bool() -> bool {
    true
}

fn default_death_safe_pocket() -> String {
    "keep_in_pocket".into()
}

fn default_map_scale_m() -> f64 {
    1000.0
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PackRulesSpec {
    #[serde(default)]
    pub has_characters: bool,
    #[serde(default)]
    pub default_character_key: String,
    #[serde(default = "default_true_bool")]
    pub has_safe_pocket: bool,
    #[serde(default = "default_death_safe_pocket")]
    pub death_safe_pocket_behavior: String,
    #[serde(default = "default_map_scale_m")]
    pub map_scale_meters: f64,
}

impl Default for PackRulesSpec {
    fn default() -> Self {
        Self {
            has_characters: false,
            default_character_key: String::new(),
            has_safe_pocket: true,
            death_safe_pocket_behavior: default_death_safe_pocket(),
            map_scale_meters: default_map_scale_m(),
        }
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct LocalizationSpec {
    #[serde(default)]
    pub steam_app_dir: String,
    #[serde(default)]
    pub steam_app_id: String,
    #[serde(default)]
    pub locres_rel_paths: Vec<String>,
    #[serde(default)]
    pub patch_zip_hints: Vec<String>,
    #[serde(default)]
    pub items_db_filenames: Vec<String>,
}

fn default_theme_bg() -> String {
    "#181713".into()
}
fn default_theme_surface() -> String {
    "#211F1A".into()
}
fn default_theme_border() -> String {
    "#4A4337".into()
}
fn default_theme_primary_text() -> String {
    "#E8E2D4".into()
}
fn default_theme_secondary_text() -> String {
    "#B8B0A0".into()
}
fn default_theme_positive() -> String {
    "#91C99B".into()
}
fn default_theme_warning() -> String {
    "#D7B16C".into()
}
fn default_theme_swap() -> String {
    "#D99559".into()
}
fn default_theme_danger() -> String {
    "#D97B70".into()
}
fn default_theme_muted() -> String {
    "#98958C".into()
}
fn default_theme_outline() -> String {
    "#0E0D0A".into()
}
fn default_theme_radius() -> i32 {
    3
}

/// Centralized Game-Native Design Tokens (`v4.8.17`).
/// Keeps all colors, low-curvature corner radii, and readable outlines declarative per `GameSpec`.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct UiThemeSpec {
    #[serde(default = "default_theme_bg")]
    pub background: String,
    #[serde(default = "default_theme_surface")]
    pub surface: String,
    #[serde(default = "default_theme_border")]
    pub border: String,
    #[serde(default = "default_theme_primary_text")]
    pub primary_text: String,
    #[serde(default = "default_theme_secondary_text")]
    pub secondary_text: String,
    #[serde(default = "default_theme_positive")]
    pub positive: String,
    #[serde(default = "default_theme_warning")]
    pub warning: String,
    #[serde(default = "default_theme_swap")]
    pub swap_candidate: String,
    #[serde(default = "default_theme_danger")]
    pub danger: String,
    #[serde(default = "default_theme_muted")]
    pub muted: String,
    #[serde(default = "default_theme_outline")]
    pub text_outline: String,
    #[serde(default = "default_theme_radius")]
    pub corner_radius_px: i32,
}

impl Default for UiThemeSpec {
    fn default() -> Self {
        Self {
            background: default_theme_bg(),
            surface: default_theme_surface(),
            border: default_theme_border(),
            primary_text: default_theme_primary_text(),
            secondary_text: default_theme_secondary_text(),
            positive: default_theme_positive(),
            warning: default_theme_warning(),
            swap_candidate: default_theme_swap(),
            danger: default_theme_danger(),
            muted: default_theme_muted(),
            text_outline: default_theme_outline(),
            corner_radius_px: default_theme_radius(),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct GameSpec {
    pub game_id: String,
    pub display_name: String,
    #[serde(default)]
    pub app_title_prefix: String,
    #[serde(default)]
    pub storage_dir_name: String,
    #[serde(default)]
    pub db_filename: String,
    #[serde(default)]
    pub window: WindowMatchSpec,
    #[serde(default)]
    pub currency: CurrencySpec,
    #[serde(default)]
    pub vision: VisionSpec,
    #[serde(default)]
    pub recommendation: RecommendationSpec,
    #[serde(default)]
    pub safety: SafetySpec,
    #[serde(default)]
    pub rules: PackRulesSpec,
    #[serde(default)]
    pub localization: LocalizationSpec,
    #[serde(default)]
    pub capabilities: HashMap<String, bool>,
    #[serde(default)]
    pub theme: UiThemeSpec,
}

impl GameSpec {
    pub fn overlay_permitted(&self) -> bool {
        self.safety.overlay_policy != "second_screen_only"
            && self.capabilities.get("in_game_overlay").copied().unwrap_or(true)
    }

    pub fn supports(&self, capability: &str) -> bool {
        self.capabilities.get(capability).copied().unwrap_or(true)
    }

    pub fn resolve_db_path(&self) -> PathBuf {
        let local_app = std::env::var_os("LOCALAPPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from("."));
        let dir_name = if self.storage_dir_name.trim().is_empty() {
            format!("PlayAssistant_{}", self.game_id)
        } else {
            self.storage_dir_name.clone()
        };
        let db_file = if self.db_filename.trim().is_empty() {
            format!("{}.sqlite3", self.game_id)
        } else {
            self.db_filename.clone()
        };
        let dir = local_app.join(dir_name);
        let _ = fs::create_dir_all(&dir);
        dir.join(db_file)
    }

    pub fn format_currency(&self, amount: i64) -> String {
        self.format_currency_lang(amount, "ko")
    }

    pub fn format_currency_lang(&self, amount: i64, lang: &str) -> String {
        let sign = if amount < 0 { "-" } else { "" };
        let s = amount.unsigned_abs().to_string();
        let mut out = String::with_capacity(s.len() + s.len() / 3);
        for (i, ch) in s.chars().rev().enumerate() {
            if i > 0 && i % 3 == 0 {
                out.push(',');
            }
            out.push(ch);
        }
        let formatted: String = out.chars().rev().collect();
        let sym: &str = if self.currency.base_unit_name.eq_ignore_ascii_case("copper")
            || self.currency.base_unit_symbol == "동"
        {
            match normalize_ui_language(lang) {
                "en" => "c",
                "zh" => "铜",
                "ja" => "銅",
                _ => self.currency.base_unit_symbol.as_str(),
            }
        } else {
            self.currency.base_unit_symbol.as_str()
        };
        format!("{sign}{formatted}{sym}")
    }

    pub fn to_health_game_json(&self) -> Value {
        json!({
            "game_id": self.game_id,
            "display_name": self.display_name,
            "app_title_prefix": if self.app_title_prefix.is_empty() { &self.display_name } else { &self.app_title_prefix },
            "currency_symbol": self.currency.base_unit_symbol,
            "default_high_price": self.recommendation.default_high_price,
            "colors": self.recommendation.colors,
            "legend": self.recommendation.legend,
            "icon_first_enabled": true,
            "always_ocr_categories": ["Recipes", "LoreItems"],
            "overlay_permitted": self.overlay_permitted(),
            "anti_cheat_name": self.safety.anti_cheat_name,
            "overlay_policy": self.safety.overlay_policy,
            "genre": self.safety.genre,
            "rules": self.rules,
            "capabilities": self.capabilities,
            "theme": self.theme,
        })
    }
}

#[derive(Clone, Debug, Default)]
pub struct GameDataBundle {
    pub pack_dir: PathBuf,
    pub map_guides: Value,
    pub dungeon_maps: Value,
    pub quest_chains: Value,
    pub quest_tips: Value,
    pub growth_seed: Value,
    pub profession_and_cosmetics: Value,
    pub item_locations: Value,
    pub starter_items: Value,
    pub starter_icon_templates: Value,
}

impl GameDataBundle {
    pub fn load_from_pack_dir(pack_dir: &Path) -> Self {
        let gid = pack_dir
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("");
        Self::load_with_embedded_fallback(pack_dir, gid)
    }

    pub fn load_with_embedded_fallback(pack_dir: &Path, game_id: &str) -> Self {
        let data_dir = pack_dir.join("data");
        let read_json = |fname: &str| -> Value {
            let p = data_dir.join(fname);
            if let Ok(s) = fs::read_to_string(&p) {
                if let Ok(val) = serde_json::from_str::<Value>(&s) {
                    return val;
                }
            }
            if !game_id.is_empty() {
                let key = format!("games/{game_id}/data/{fname}");
                if let Some(raw) = get_embedded_asset(&key) {
                    if let Ok(val) = serde_json::from_slice::<Value>(raw) {
                        return val;
                    }
                }
            }
            Value::Null
        };
        Self {
            pack_dir: pack_dir.to_path_buf(),
            map_guides: read_json("map_guides.json"),
            dungeon_maps: read_json("dungeon_maps.json"),
            quest_chains: read_json("quest_chains.json"),
            quest_tips: read_json("quest_tips.json"),
            growth_seed: read_json("growth_seed.json"),
            profession_and_cosmetics: read_json("profession_and_cosmetics.json"),
            item_locations: read_json("item_locations.json"),
            starter_items: read_json("starter_items.json"),
            starter_icon_templates: read_json("starter_icon_templates.json"),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct LauncherConfig {
    #[serde(default = "default_game_id")]
    pub active_game_id: String,
    #[serde(default = "default_port")]
    pub port: u16,
    #[serde(default = "default_ui_language")]
    pub ui_language: String,
    #[serde(default)]
    pub skip_hub_on_startup: bool,
    #[serde(default)]
    pub start_minimized_to_tray: bool,
    #[serde(default)]
    pub acknowledged_policies: HashMap<String, String>,
}

pub const DEFAULT_PORT: u16 = 39421;
pub const LEGACY_DEFAULT_PORT: u16 = 4173;

pub fn normalize_ui_language(raw: &str) -> &'static str {
    let low = raw.trim().to_ascii_lowercase();
    if low == "en" || low.starts_with("en-") || low.starts_with("en_") {
        "en"
    } else if low == "zh" || low.starts_with("zh-") || low.starts_with("zh_") {
        "zh"
    } else if low == "ja" || low == "jp" || low.starts_with("ja-") || low.starts_with("ja_") {
        "ja"
    } else {
        "ko"
    }
}

fn default_game_id() -> String {
    "hunger".into()
}
fn default_port() -> u16 {
    DEFAULT_PORT
}
fn default_ui_language() -> String {
    "ko".into()
}

impl Default for LauncherConfig {
    fn default() -> Self {
        Self {
            active_game_id: default_game_id(),
            port: default_port(),
            ui_language: default_ui_language(),
            skip_hub_on_startup: true,
            start_minimized_to_tray: false,
            acknowledged_policies: HashMap::new(),
        }
    }
}

pub fn launcher_config_path() -> PathBuf {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    let dir = base.join("PlayAssistant");
    let _ = fs::create_dir_all(&dir);
    dir.join("launcher_config.json")
}

pub fn load_launcher_config() -> LauncherConfig {
    let p = launcher_config_path();
    let mut cfg = fs::read_to_string(&p)
        .ok()
        .and_then(|s| serde_json::from_str::<LauncherConfig>(&s).ok())
        .unwrap_or_default();
    let mut migrated = false;
    if cfg.port == LEGACY_DEFAULT_PORT || cfg.port == 0 {
        cfg.port = DEFAULT_PORT;
        migrated = true;
    }
    let norm_lang = normalize_ui_language(&cfg.ui_language);
    if cfg.ui_language != norm_lang {
        cfg.ui_language = norm_lang.to_string();
        migrated = true;
    }
    if migrated && p.is_file() {
        save_launcher_config(&cfg);
    }
    cfg
}

pub fn save_launcher_config(cfg: &LauncherConfig) {
    let p = launcher_config_path();
    if let Ok(txt) = serde_json::to_string_pretty(cfg) {
        let _ = fs::write(p, txt);
    }
}

/// Locate the `games/` directory relative to the executable or workspace root.
pub fn locate_workspace_root() -> PathBuf {
    if let Ok(env_root) = std::env::var("PLAYASSISTANT_ROOT") {
        let p = PathBuf::from(env_root);
        if p.join("games").is_dir() {
            return p;
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        let mut cur = exe.parent().map(Path::to_path_buf);
        for _ in 0..6 {
            if let Some(ref d) = cur {
                if d.join("games").is_dir() && d.join("web_ui").is_dir() {
                    return d.clone();
                }
                cur = d.parent().map(Path::to_path_buf);
            }
        }
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

pub fn discover_game_packs(root: &Path, include_templates: bool) -> Vec<(GameSpec, PathBuf)> {
    let games_dir = root.join("games");
    let mut by_id: HashMap<String, (GameSpec, PathBuf)> = HashMap::new();

    // 1. Embedded in-binary game packs (enables 100% standalone single-file PlayAssistant.exe!)
    if let Some(emb) = EMBEDDED_ASSETS.get() {
        for (k, bytes) in emb {
            if let Some(rest) = k.strip_prefix("games/") {
                if let Some(folder_name) = rest.strip_suffix("/game_spec.json") {
                    if !folder_name.contains('/')
                        && (!folder_name.starts_with('_') || include_templates)
                    {
                        if let Ok(spec) = serde_json::from_slice::<GameSpec>(bytes) {
                            by_id.insert(spec.game_id.clone(), (spec, games_dir.join(folder_name)));
                        }
                    }
                }
            }
        }
    }

    // 2. External disk `games/<id>/game_spec.json` overrides / user-added plugin packs
    if let Ok(entries) = fs::read_dir(&games_dir) {
        for entry in entries.flatten() {
            let path = entry.path();
            if !path.is_dir() {
                continue;
            }
            let folder_name = path
                .file_name()
                .and_then(|n| n.to_str())
                .unwrap_or_default();
            if folder_name.starts_with('_') && !include_templates {
                continue;
            }
            let spec_file = path.join("game_spec.json");
            if !spec_file.is_file() {
                continue;
            }
            if let Ok(raw) = fs::read_to_string(&spec_file) {
                if let Ok(spec) = serde_json::from_str::<GameSpec>(&raw) {
                    by_id.insert(spec.game_id.clone(), (spec, path));
                }
            }
        }
    }

    let mut out: Vec<(GameSpec, PathBuf)> = by_id.into_values().collect();
    out.sort_by(|a, b| a.0.game_id.cmp(&b.0.game_id));
    out
}
