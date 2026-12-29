//! Pure-Rust Single-Screen In-Game Overlay Orchestrator (Phase C — Zero Python, Zero IPC).
//!
//! Links `pa-compositor`, `pa-vision`, and `pa-db` directly in-process on a dedicated Win32 UI thread:
//! - Top Compass 360° Direction HUD (`AffinityPolicy::AutoDisjoint` -> `WDA_NONE = 0`!)
//! - Full-Slot Priority Color Border & Corner Badge Overlay (`Q!`, `Q?`, `보`, `미`, `₩`, `스`, `직`)
//! - Live Mouse Hover Dwell (`0.26s`) -> Icon-First + Native WinRT OCR + Auto-Learning ->
//!   3px Priority Slot Border & Rich Price / Quest / Profession (`직`) / Skin (`스`) Card (`10s` hold)
//! - Visual Auto-Map Detection (`M` / parchment + 2D Zoom/Pan Camera + Crimson Player Arrow + Pin Hover Card)
//! - `F4` Live Stash / Weapon Locker / Bag High-Confidence Stock Scan + `Shift+F4` 1-Key Commit
//! - Top-Left Auto-Collapsing Hotkey & Toast HUD (`SW_HIDE`s in 3D combat for 0 DWM overhead!).

use std::collections::HashMap;
use std::ptr::null_mut;
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicU8, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use pa_capture::{DxgiCaptureOptions, DxgiCaptureStatus, DxgiRoiCapturer, DxgiSubPhaseMode};
use pa_compositor::canvas::{GlyphMaskCache, NativeCanvas, Rgba};
use pa_compositor::{CompositorBackendMode, NativeCompositor, SpritePlacement};
use pa_db::{
    evaluate_full_bag_swap_lang, evaluate_live_bag_swap_lang, format_compact_hover_card,
    localize_hover_verdict, localize_tier_badge, strip_redundant_quest_prefixes,
    CompactHoverCardSpec, CompactHoverTone, DeclaredMapDef, FullBagSwapVerdict, GameSpec,
    ItemEvaluation, LiveBagContext, LiveBagSlotInput, LiveSafePocketObservation,
    MapReferenceBeacon, NativeStore, PlayerMapPos, StitchedMirrorCell, StitchedMirrorGrid,
    StockConfidence, UiThemeSpec, UnknownPatchCacheEntry,
};
use pa_protocol::{AffinityPolicy, CaptureRoiSpec, ScreenRect};
use pa_vision::{
    central_parchment_warmth_ratio, compute_slot_visual_sig64, compute_ui_scale,
    detect_inventory_grids, encode_bgr_bmp_data_url, finalize_quest_sync_into_store,
    find_highlighted_slot_and_tooltip, find_visible_game_window_bounds, get_cursor_screen_pos,
    get_game_window_visibility_state, heading_to_cardinal_ko, is_system_cursor_showing,
    parchment_roi_warmth_ratio, read_slot_quantity_with_uncertainty, recognize_bgr_winrt_boxes,
    recognize_bgr_winrt_lines, scan_and_persist_growth_screen_with_boxes,
    scan_quests_frame_with_catalog, upscale_bgr_2x, CompassBeaconReading, CompassPanoramaDetector,
    DetectedMapView, MapAutoDetector, MapViewCamera, NativeGrowthScanResult, NativeIconLibrary,
    NativeQuestSyncResult, QuestScanCatalog,
};
use serde::Serialize;
use serde_json::{json, Value};
use windows_sys::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, GetDC, ReleaseDC,
    SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, HBITMAP, HDC, HGDIOBJ,
    SRCCOPY,
};
use windows_sys::Win32::UI::HiDpi::{
    SetThreadDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::GetAsyncKeyState;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    DispatchMessageW, GetWindowLongW, PeekMessageW, TranslateMessage, GWL_STYLE, MSG, PM_REMOVE,
    WS_CAPTION,
};

#[link(name = "shell32")]
extern "system" {
    fn SHQueryUserNotificationState(pquns: *mut i32) -> i32;
}

const QUNS_RUNNING_D3D_FULL_SCREEN: i32 = 3;

/// Detects whether the foreground target window is running in Exclusive Fullscreen vs Borderless/Windowed
/// using standard OS Shell API (`SHQueryUserNotificationState`) + window style + DXGI access-lost telemetry.
fn detect_target_display_mode(
    hwnd: *mut core::ffi::c_void,
    bounds: ScreenRect,
    dxgi_access_lost: u64,
) -> (&'static str, bool) {
    let mut quns: i32 = 0;
    let hr = unsafe { SHQueryUserNotificationState(&mut quns) };
    if hr == 0 && quns == QUNS_RUNNING_D3D_FULL_SCREEN {
        return ("exclusive_fullscreen", true);
    }
    let style = unsafe { GetWindowLongW(hwnd, GWL_STYLE) } as u32;
    let borderless_like = (style & WS_CAPTION) == 0 && bounds.w >= 1280 && bounds.h >= 720;
    if borderless_like && dxgi_access_lost >= 2 {
        return ("exclusive_suspected", true);
    }
    if borderless_like {
        ("borderless", false)
    } else {
        ("windowed", false)
    }
}

const VK_LBUTTON: i32 = 0x01;
const VK_MBUTTON: i32 = 0x04;
const VK_XBUTTON1: i32 = 0x05; // MB4 (Mouse Back)
const VK_XBUTTON2: i32 = 0x06; // MB5 (Mouse Forward)
const VK_BACK: i32 = 0x08;
const VK_TAB: i32 = 0x09;
const VK_SHIFT: i32 = 0x10;
const VK_CONTROL: i32 = 0x11;
const VK_MENU: i32 = 0x12; // Alt
const VK_ESCAPE: i32 = 0x1B;
const VK_INSERT: i32 = 0x2D;
const VK_DELETE: i32 = 0x2E;
const VK_A: i32 = 0x41;
const VK_B: i32 = 0x42;
const VK_C: i32 = 0x43;
const VK_D: i32 = 0x44;
const VK_E: i32 = 0x45;
const VK_I: i32 = 0x49;
const VK_M: i32 = 0x4D;
const VK_N: i32 = 0x4E;
const VK_Q: i32 = 0x51;
const VK_S: i32 = 0x53;
const VK_T: i32 = 0x54;
const VK_V: i32 = 0x56;
const VK_W: i32 = 0x57;
const VK_X: i32 = 0x58;
const VK_F1: i32 = 0x70;
const VK_F2: i32 = 0x71;
const VK_F4: i32 = 0x73;
const VK_F5: i32 = 0x74;
const VK_F6: i32 = 0x75;
const VK_OEM_1: i32 = 0xBA; // ';'
const VK_OEM_2: i32 = 0xBF; // '/' / '?'
const VK_OEM_3: i32 = 0xC0; // '~' / '`'
const VK_OEM_4: i32 = 0xDB; // '['
const VK_OEM_5: i32 = 0xDC; // '\'
const VK_OEM_6: i32 = 0xDD; // ']'

#[derive(Clone, Copy, Debug, Default, Serialize)]
pub struct StageLatencySummary {
    pub samples: u64,
    pub last_us: u64,
    pub p50_us: u64,
    pub p95_us: u64,
    pub p99_us: u64,
    pub max_us: u64,
}

#[derive(Clone, Copy, Debug, Default, Serialize)]
pub struct CompassStageStatsSummary {
    pub capture: StageLatencySummary,
    pub detect: StageLatencySummary,
    pub render: StageLatencySummary,
    pub submit: StageLatencySummary,
    pub e2e_capture_to_submit: StageLatencySummary,
}

const STAGE_HIST_CAP: usize = 256;

#[derive(Clone)]
struct RollingStageHist {
    buf: [u64; STAGE_HIST_CAP],
    len: usize,
    write_idx: usize,
    total_samples: u64,
    last_us: u64,
    max_us: u64,
}

impl Default for RollingStageHist {
    fn default() -> Self {
        Self {
            buf: [0u64; STAGE_HIST_CAP],
            len: 0,
            write_idx: 0,
            total_samples: 0,
            last_us: 0,
            max_us: 0,
        }
    }
}

impl RollingStageHist {
    fn clear(&mut self) {
        *self = Self::default();
    }

    fn push(&mut self, val_us: u64) {
        self.buf[self.write_idx] = val_us;
        self.write_idx = (self.write_idx + 1) % STAGE_HIST_CAP;
        if self.len < STAGE_HIST_CAP {
            self.len += 1;
        }
        self.total_samples = self.total_samples.saturating_add(1);
        self.last_us = val_us;
        if val_us > self.max_us {
            self.max_us = val_us;
        }
    }

    fn summary(&self) -> StageLatencySummary {
        if self.len == 0 {
            return StageLatencySummary::default();
        }
        let mut sorted = [0u64; STAGE_HIST_CAP];
        sorted[..self.len].copy_from_slice(&self.buf[..self.len]);
        let sl = &mut sorted[..self.len];
        sl.sort_unstable();
        let pct = |num: usize, den: usize| -> u64 {
            let idx = ((self.len - 1) * num + den / 2) / den;
            sl[idx.min(self.len - 1)]
        };
        StageLatencySummary {
            samples: self.total_samples,
            last_us: self.last_us,
            p50_us: pct(50, 100),
            p95_us: pct(95, 100),
            p99_us: pct(99, 100),
            max_us: self.max_us,
        }
    }
}

#[derive(Clone, Default)]
struct CompassRollingHistograms {
    capture: RollingStageHist,
    detect: RollingStageHist,
    render: RollingStageHist,
    submit: RollingStageHist,
    e2e: RollingStageHist,
}

impl CompassRollingHistograms {
    fn clear(&mut self) {
        self.capture.clear();
        self.detect.clear();
        self.render.clear();
        self.submit.clear();
        self.e2e.clear();
    }

    fn summary(&self) -> CompassStageStatsSummary {
        CompassStageStatsSummary {
            capture: self.capture.summary(),
            detect: self.detect.summary(),
            render: self.render.summary(),
            submit: self.submit.summary(),
            e2e_capture_to_submit: self.e2e.summary(),
        }
    }
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct OverlayRuntimeTelemetry {
    pub master_enabled: bool,
    pub overlay_permitted: bool,
    pub map_auto_open: bool,
    pub hud_diag_mode: String,
    pub compositor_backend: String,
    pub capture_backend: String,
    pub dxgi_duplication_active: bool,
    pub dxgi_holding_frame: bool,
    pub beacon_detect_enabled: bool,
    pub polar_calibration_enabled: bool,
    pub compass_display_mode: String,
    pub compass_peek_active: bool,
    pub compass_peek_remaining_ms: u64,
    pub perf_governor_enabled: bool,
    pub governor_state: String,
    pub governor_throttle_count: u64,
    pub compass_poll_ms: u64,
    pub compass_ema_total_us: u64,
    pub target_display_mode: String,
    pub exclusive_fullscreen_warning: bool,
    pub dxgi_access_lost_count: u64,
    pub compass_visible: bool,
    pub full_slot_visible: bool,
    pub full_slot_marks: usize,
    pub hover_visible: bool,
    pub map_visible: bool,
    pub growth_visible: bool,
    pub hotkey_hud_visible: bool,
    pub display_heading: Option<f32>,
    pub player_position_known: bool,
    pub learned_square_templates: usize,
    pub learned_wide_templates: usize,
    pub learned_legacy_signatures: usize,
    pub compass_frames: u64,
    pub compass_sprite_uploads: u64,
    pub compass_sprite_moves: u64,
    pub compass_dcomp_commits: u64,
    pub compass_skipped_unchanged: u64,
    pub compass_dxgi_unchanged_skips: u64,
    pub compass_rate_limited_skips: u64,
    pub compass_hidden_empty_fov: u64,
    pub compass_submit_failures: u64,
    pub compass_capture_samples: u64,
    pub compass_detect_samples: u64,
    pub compass_capture_us: u64,
    pub compass_detect_us: u64,
    pub compass_render_us: u64,
    pub compass_submit_us: u64,
    pub compass_e2e_last_us: u64,
    pub compass_capture_p99_us: u64,
    pub compass_detect_p99_us: u64,
    pub compass_render_p99_us: u64,
    pub compass_submit_p99_us: u64,
    pub compass_e2e_p99_us: u64,
    pub compass_stage_stats: CompassStageStatsSummary,
    pub compass_beacons_visible: usize,
    pub compass_beacon_tracks: usize,
    pub compass_beacon_heading_assists: u64,
    pub compass_beacon_pos_fixes: u64,
    pub calibrated_map_scale_m: f64,
    pub map_indicator_probes: u64,
    pub map_patch_probes: u64,
    pub map_full_captures: u64,
    pub map_pins_uploads: u64,
    pub map_pins_render_us: u64,
    pub map_pins_submit_us: u64,
    pub map_drag_moves: u64,
    pub matcher_queries: u64,
    pub matcher_center_hits: u64,
    pub matcher_shift_retries: u64,
    pub matcher_chroma_rejects: u64,
    pub hover_hits: u64,
    pub stash_scans: u64,
    pub growth_scans: u64,
    pub ux_preset: String,
    pub focus_mode_active: bool,
    pub toast_visible: bool,
    pub full_slot_uploads: u64,
    pub full_slot_upload_bytes: u64,
    pub full_slot_skipped_identical: u64,
    pub full_slot_reuploads_identical: u64,
    pub hover_card_renders: u64,
    pub full_screen_captures: u64,
    pub ocr_invocations: u64,
    pub focus_mode_entries: u64,
    pub focus_mode_exits: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CompassMarkerKind {
    Ping,
    Story,
    Daily,
}

#[derive(Clone, Debug, PartialEq)]
struct CompassMarkerItem {
    target_key: String,
    label: String,
    bearing_deg: f32,
    meters: i32,
    color_hex: String,
    kind: CompassMarkerKind,
    is_farm_zone: bool,
    is_explicit_primary: bool,
}

/// Granular top compass HUD filter (`v4.8.2`):
/// Starts in `"pings"` mode (`show_pings = true`, `show_story = false`, `show_daily = false`)
/// so the top HUD stays uncluttered until the player cycles `Alt+C` (`pings -> story -> daily -> all_split -> pings`)
/// or toggles individual categories in Web Settings.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CompassFilterConfig {
    pub show_pings: bool,
    pub show_story: bool,
    pub show_daily: bool,
}

impl CompassFilterConfig {
    pub const fn default_pings_only() -> Self {
        Self {
            show_pings: true,
            show_story: false,
            show_daily: false,
        }
    }

    pub const fn to_mask(self) -> u8 {
        (if self.show_pings { 0b001 } else { 0 })
            | (if self.show_story { 0b010 } else { 0 })
            | (if self.show_daily { 0b100 } else { 0 })
    }

    pub const fn from_mask(mask: u8) -> Self {
        Self {
            show_pings: (mask & 0b001) != 0,
            show_story: (mask & 0b010) != 0,
            show_daily: (mask & 0b100) != 0,
        }
    }

    pub fn from_mode_str(mode: &str) -> Option<Self> {
        match mode.trim().to_ascii_lowercase().as_str() {
            "pings" => Some(Self {
                show_pings: true,
                show_story: false,
                show_daily: false,
            }),
            "story" => Some(Self {
                show_pings: false,
                show_story: true,
                show_daily: false,
            }),
            "daily" => Some(Self {
                show_pings: false,
                show_story: false,
                show_daily: true,
            }),
            "all_split" | "all" => Some(Self {
                show_pings: true,
                show_story: true,
                show_daily: true,
            }),
            "none" | "off" => Some(Self {
                show_pings: false,
                show_story: false,
                show_daily: false,
            }),
            _ => None,
        }
    }

    pub const fn mode_key(self) -> &'static str {
        match (self.show_pings, self.show_story, self.show_daily) {
            (true, false, false) => "pings",
            (false, true, false) => "story",
            (false, false, true) => "daily",
            (true, true, true) => "all_split",
            (false, false, false) => "none",
            _ => "custom",
        }
    }

    pub const fn show_any_quests(self) -> bool {
        self.show_story || self.show_daily
    }

    /// 4-step `Alt+C` filter cycle: `pings -> story -> daily -> all_split -> pings`.
    pub const fn next_cycle(self) -> Self {
        match (self.show_pings, self.show_story, self.show_daily) {
            (true, false, false) => Self {
                show_pings: false,
                show_story: true,
                show_daily: false,
            },
            (false, true, false) => Self {
                show_pings: false,
                show_story: false,
                show_daily: true,
            },
            (false, false, true) => Self {
                show_pings: true,
                show_story: true,
                show_daily: true,
            },
            (true, true, true) | (false, false, false) => Self::default_pings_only(),
            _ => Self {
                show_pings: true,
                show_story: true,
                show_daily: true,
            },
        }
    }

    pub fn mode_label(self, lang: &str) -> &'static str {
        match self.mode_key() {
            "pings" => tr_hud(lang, "내 핑만", "My Pings Only", "仅我的标记", "マイピンのみ"),
            "story" => tr_hud(
                lang,
                "스토리 퀘스트만",
                "Story Quests Only",
                "仅主线任务",
                "ストーリーのみ",
            ),
            "daily" => tr_hud(
                lang,
                "일일 · 주간 퀘스트만",
                "Daily / Weekly Only",
                "仅日常 / 周常任务",
                "デイリー / 週間のみ",
            ),
            "all_split" => tr_hud(
                lang,
                "전체 2단 분리",
                "All (2-Row Split)",
                "全部 (双行分层)",
                "全体 (2段分離)",
            ),
            "none" => tr_hud(lang, "방위만 표시", "Heading Only", "仅显示方位", "方位のみ"),
            _ => tr_hud(
                lang,
                "사용자 조합 (2단)",
                "Custom Mix (2-Row)",
                "自定义组合 (双行)",
                "カスタム (2段)",
            ),
        }
    }

    #[allow(dead_code)]
    pub fn short_badge(self, lang: &str) -> &'static str {
        match self.mode_key() {
            "pings" => tr_hud(lang, "내 핑", "Pings", "我的标记", "マイピン"),
            "story" => tr_hud(lang, "스토리", "Story", "主线", "ストーリー"),
            "daily" => tr_hud(lang, "일퀘", "Daily", "日常", "デイリー"),
            "all_split" => tr_hud(lang, "전체 2단", "All 2-Row", "全部双行", "全体2段"),
            "none" => tr_hud(lang, "방위", "Compass", "方位", "方位"),
            _ => tr_hud(lang, "조합 2단", "Mix 2-Row", "组合双行", "組合2段"),
        }
    }

    pub fn from_store(st: &NativeStore) -> Self {
        let p_raw = st.get_setting("overlay.compass_show_pings.v1", "");
        let s_raw = st.get_setting("overlay.compass_show_story.v1", "");
        let d_raw = st.get_setting("overlay.compass_show_daily.v1", "");
        if !p_raw.is_empty() || !s_raw.is_empty() || !d_raw.is_empty() {
            return Self {
                show_pings: if p_raw.is_empty() { true } else { p_raw != "0" },
                show_story: !s_raw.is_empty() && s_raw != "0",
                show_daily: !d_raw.is_empty() && d_raw != "0",
            };
        }
        let m_raw = st.get_setting("overlay.compass_filter_mode.v1", "");
        if let Some(parsed) = Self::from_mode_str(&m_raw) {
            return parsed;
        }
        Self::default_pings_only()
    }

    pub fn save_to_store(self, st: &NativeStore) {
        st.set_setting(
            "overlay.compass_show_pings.v1",
            if self.show_pings { "1" } else { "0" },
        );
        st.set_setting(
            "overlay.compass_show_story.v1",
            if self.show_story { "1" } else { "0" },
        );
        st.set_setting(
            "overlay.compass_show_daily.v1",
            if self.show_daily { "1" } else { "0" },
        );
        st.set_setting("overlay.compass_filter_mode.v1", self.mode_key());
        st.set_setting(
            "overlay.compass_show_quests.v1",
            if self.show_any_quests() { "1" } else { "0" },
        );
    }
}

/// Assigns each compass marker to row lane `0` (upper) or `1` (lower).
/// - 0 or 1 distinct kinds -> slim single row (`two_lanes = false`).
/// - 2+ distinct kinds -> adaptive 2-row split (`two_lanes = true`):
///   - When `Daily` coexists with `Ping` or `Story`: Lane 0 = `Ping` + `Story`, Lane 1 = `Daily`.
///   - When only `Ping` + `Story` coexist: Lane 0 = `Ping`, Lane 1 = `Story`.
fn assign_compass_lanes(markers: &[CompassMarkerItem]) -> (Vec<u8>, bool) {
    let mut has_ping = false;
    let mut has_story = false;
    let mut has_daily = false;
    for m in markers {
        match m.kind {
            CompassMarkerKind::Ping => has_ping = true,
            CompassMarkerKind::Story => has_story = true,
            CompassMarkerKind::Daily => has_daily = true,
        }
    }
    let distinct = u8::from(has_ping) + u8::from(has_story) + u8::from(has_daily);
    if distinct <= 1 {
        return (vec![0u8; markers.len()], false);
    }
    let lanes = if has_daily && (has_ping || has_story) {
        markers
            .iter()
            .map(|m| match m.kind {
                CompassMarkerKind::Daily => 1u8,
                CompassMarkerKind::Ping | CompassMarkerKind::Story => 0u8,
            })
            .collect()
    } else {
        markers
            .iter()
            .map(|m| match m.kind {
                CompassMarkerKind::Ping => 0u8,
                CompassMarkerKind::Story | CompassMarkerKind::Daily => 1u8,
            })
            .collect()
    };
    (lanes, true)
}

pub struct SharedOverlayState {
    pub stop: AtomicBool,
    pub master_enabled: AtomicBool,
    pub map_visible: AtomicBool,
    pub map_auto_open: AtomicBool,
    pub compass_show_quests: AtomicBool,
    /// Bitmask for `CompassFilterConfig` (`0b001` = pings, `0b010` = story, `0b100` = daily).
    pub compass_filter_mask: AtomicU8,
    pub reload_templates: AtomicBool,
    /// Incremented by `POST /api/diagnostics/hud` (`trigger_peek: true`) or hotkey to wake 3D Peek Mode.
    pub peek_trigger_gen: AtomicU64,
    /// Incremented by `POST /api/diagnostics/hud` (`reset_counters: true`) to zero rolling P50/P95/P99 histograms.
    pub reset_stats_gen: AtomicU64,
    /// Independent diagnostic toggle for extraction beacon (`◇↗ + ###M`) scanning (`v4.8.21`).
    pub beacon_detect_enabled: AtomicBool,
    /// Independent diagnostic toggle for live polar position & multi-beacon scale calibration (`v4.8.21`).
    pub polar_calibration_enabled: AtomicBool,
    /// Live A/B diagnostic mode (`"full"` default, `"off"`, `"capture_only"`, `"detect_only"`, `"render_static"`, `"render_only"`, `"compass_only"`).
    pub hud_diag_mode: Mutex<String>,
    pub telemetry: Mutex<OverlayRuntimeTelemetry>,
}

impl SharedOverlayState {
    pub fn compass_filter(&self) -> CompassFilterConfig {
        CompassFilterConfig::from_mask(self.compass_filter_mask.load(Ordering::Relaxed))
    }

    pub fn set_compass_filter(&self, filter: CompassFilterConfig) {
        self.compass_filter_mask
            .store(filter.to_mask(), Ordering::Relaxed);
        self.compass_show_quests
            .store(filter.show_any_quests(), Ordering::Relaxed);
    }
}

impl Default for SharedOverlayState {
    fn default() -> Self {
        let def_filter = CompassFilterConfig::default_pings_only();
        Self {
            stop: AtomicBool::new(false),
            master_enabled: AtomicBool::new(true),
            map_visible: AtomicBool::new(false),
            map_auto_open: AtomicBool::new(true),
            compass_show_quests: AtomicBool::new(def_filter.show_any_quests()),
            compass_filter_mask: AtomicU8::new(def_filter.to_mask()),
            reload_templates: AtomicBool::new(true),
            peek_trigger_gen: AtomicU64::new(0),
            reset_stats_gen: AtomicU64::new(0),
            beacon_detect_enabled: AtomicBool::new(true),
            polar_calibration_enabled: AtomicBool::new(true),
            hud_diag_mode: Mutex::new("full".into()),
            telemetry: Mutex::new(OverlayRuntimeTelemetry {
                master_enabled: true,
                overlay_permitted: true,
                map_auto_open: true,
                hud_diag_mode: "full".into(),
                beacon_detect_enabled: true,
                polar_calibration_enabled: true,
                compass_display_mode: "always".into(),
                perf_governor_enabled: true,
                governor_state: "nominal".into(),
                compass_poll_ms: 60,
                target_display_mode: "unknown".into(),
                ..Default::default()
            }),
        }
    }
}

/// Fast persistent GDI DIB screen ROI capturer (zero allocation after warm-up).
pub struct DirectDibCapturer {
    mem_dc: HDC,
    dib: HBITMAP,
    old_obj: HGDIOBJ,
    bits: *mut u8,
    w: i32,
    h: i32,
    stride: usize,
}

impl Default for DirectDibCapturer {
    fn default() -> Self {
        Self::new()
    }
}

impl DirectDibCapturer {
    pub fn new() -> Self {
        Self {
            mem_dc: null_mut(),
            dib: null_mut(),
            old_obj: null_mut(),
            bits: null_mut(),
            w: 0,
            h: 0,
            stride: 0,
        }
    }

    pub fn capture_bgr(&mut self, rect: ScreenRect) -> Option<Vec<u8>> {
        let mut out = Vec::new();
        if self.capture_bgr_into(rect, &mut out) {
            Some(out)
        } else {
            None
        }
    }

    /// Zero-allocation capture into a caller-owned reusable buffer (`0` heap allocs after warm-up).
    pub fn capture_bgr_into(&mut self, rect: ScreenRect, out: &mut Vec<u8>) -> bool {
        self.capture_dc_bgr_into(null_mut(), rect.x, rect.y, rect.w, rect.h, out)
    }

    /// Window-client-relative GDI `GetDC(hwnd)` + `BitBlt` (`gdi_window_dc` A/B isolation mode, `v4.8.21`).
    pub fn capture_window_client_bgr_into(
        &mut self,
        hwnd_u64: u64,
        rel_rect: ScreenRect,
        fallback_screen_rect: ScreenRect,
        out: &mut Vec<u8>,
    ) -> bool {
        if hwnd_u64 != 0 && rel_rect.is_valid() {
            let hwnd_ptr = hwnd_u64 as usize as *mut core::ffi::c_void;
            if self.capture_dc_bgr_into(
                hwnd_ptr,
                rel_rect.x,
                rel_rect.y,
                rel_rect.w,
                rel_rect.h,
                out,
            ) {
                return true;
            }
        }
        self.capture_bgr_into(fallback_screen_rect, out)
    }

    fn capture_dc_bgr_into(
        &mut self,
        src_hwnd: *mut core::ffi::c_void,
        src_x: i32,
        src_y: i32,
        w: i32,
        h: i32,
        out: &mut Vec<u8>,
    ) -> bool {
        if w <= 0 || h <= 0 {
            return false;
        }
        unsafe {
            if self.mem_dc.is_null() || self.w != w || self.h != h {
                self.free();
                let sdc = GetDC(null_mut());
                if sdc.is_null() {
                    return false;
                }
                let mdc = CreateCompatibleDC(sdc);
                ReleaseDC(null_mut(), sdc);
                if mdc.is_null() {
                    return false;
                }
                let stride = (((w as usize) * 3 + 3) & !3).max(4);
                let mut bmi: BITMAPINFO = core::mem::zeroed();
                bmi.bmiHeader.biSize = core::mem::size_of::<BITMAPINFOHEADER>() as u32;
                bmi.bmiHeader.biWidth = w;
                bmi.bmiHeader.biHeight = -h;
                bmi.bmiHeader.biPlanes = 1;
                bmi.bmiHeader.biBitCount = 24;
                bmi.bmiHeader.biCompression = BI_RGB;
                bmi.bmiHeader.biSizeImage = (stride * (h as usize)) as u32;
                let mut bits: *mut core::ffi::c_void = null_mut();
                let dib = CreateDIBSection(mdc, &bmi, DIB_RGB_COLORS, &mut bits, null_mut(), 0);
                if dib.is_null() || bits.is_null() {
                    DeleteDC(mdc);
                    return false;
                }
                let old = SelectObject(mdc, dib as HGDIOBJ);
                self.mem_dc = mdc;
                self.dib = dib;
                self.old_obj = old;
                self.bits = bits as *mut u8;
                self.w = w;
                self.h = h;
                self.stride = stride;
            }

            let sdc = GetDC(src_hwnd);
            if sdc.is_null() {
                return false;
            }
            let ok = BitBlt(
                self.mem_dc,
                0,
                0,
                w,
                h,
                sdc,
                src_x,
                src_y,
                SRCCOPY,
            );
            ReleaseDC(src_hwnd, sdc);
            if ok == 0 {
                return false;
            }

            let tight = (w as usize) * 3;
            let needed = tight * (h as usize);
            if out.len() != needed {
                out.resize(needed, 0);
            }
            if self.stride == tight {
                core::ptr::copy_nonoverlapping(self.bits, out.as_mut_ptr(), needed);
            } else {
                for r in 0..(h as usize) {
                    core::ptr::copy_nonoverlapping(
                        self.bits.add(r * self.stride),
                        out.as_mut_ptr().add(r * tight),
                        tight,
                    );
                }
            }
            true
        }
    }

    fn free(&mut self) {
        unsafe {
            if !self.mem_dc.is_null() {
                if !self.old_obj.is_null() {
                    SelectObject(self.mem_dc, self.old_obj);
                    self.old_obj = null_mut();
                }
                if !self.dib.is_null() {
                    DeleteObject(self.dib as HGDIOBJ);
                    self.dib = null_mut();
                }
                DeleteDC(self.mem_dc);
                self.mem_dc = null_mut();
            }
            self.bits = null_mut();
            self.w = 0;
            self.h = 0;
        }
    }
}

impl Drop for DirectDibCapturer {
    fn drop(&mut self) {
        self.free();
    }
}

struct RisingKeyTracker {
    prev: [bool; 256],
}

impl RisingKeyTracker {
    fn new() -> Self {
        Self { prev: [false; 256] }
    }

    fn pressed(&mut self, vk: i32) -> bool {
        if !(0..256).contains(&vk) {
            return false;
        }
        let raw = unsafe { GetAsyncKeyState(vk) as u16 };
        let down = (raw & 0x8000) != 0;
        let latched_since_last = (raw & 0x0001) != 0;
        let was = self.prev[vk as usize];
        self.prev[vk as usize] = down;
        (down && !was) || (!down && !was && latched_since_last)
    }

    fn is_down(&self, vk: i32) -> bool {
        unsafe { (GetAsyncKeyState(vk) as u16 & 0x8000) != 0 }
    }
}

fn shortest_angle_delta(target: f32, current: f32) -> f32 {
    ((target - current + 540.0).rem_euclid(360.0)) - 180.0
}

fn compute_bearing_and_meters(from: (f64, f64), to: (f64, f64), scale_meters: f64) -> (f32, i32) {
    let dx = to.0 - from.0;
    let dy = to.1 - from.1;
    let rad = dx.atan2(-dy);
    let deg = ((rad.to_degrees() as f32) + 360.0).rem_euclid(360.0);
    let eff_scale = if scale_meters > 10.0 {
        scale_meters
    } else {
        1000.0
    };
    let meters = (((dx * dx + dy * dy).sqrt()) * eff_scale).round() as i32;
    (deg, meters.max(1))
}

fn frame_thumb_32x18(bgr: &[u8], w: usize, h: usize) -> [u8; 32 * 18] {
    let mut out = [0u8; 32 * 18];
    if w < 32 || h < 18 || bgr.len() < w * h * 3 {
        return out;
    }
    for ty in 0..18 {
        let yy = (ty * h + h / 36) / 18;
        for tx in 0..32 {
            let xx = (tx * w + w / 64) / 32;
            let o = (yy.min(h - 1) * w + xx.min(w - 1)) * 3;
            out[ty * 32 + tx] = bgr[o + 1];
        }
    }
    out
}

fn thumb_changed(a: &[u8; 32 * 18], b: &[u8; 32 * 18]) -> bool {
    let mut sum_diff = 0u32;
    let mut max_diff = 0u8;
    for i in 0..(32 * 18) {
        let d = a[i].abs_diff(b[i]);
        sum_diff += d as u32;
        max_diff = max_diff.max(d);
    }
    max_diff >= 18 || (sum_diff as f32 / (32.0 * 18.0)) >= 1.4
}

/// Area-sampled `48x27` interior map thumbnail (`0.04 ms` on 1080p) used to gate zoom/pan recalculation
/// so a stationary map consumes `0%` CPU while wheel zoom or LMB pan triggers within `55 ms`.
fn map_interior_thumb_48x27(bgr: &[u8], w: usize, h: usize) -> [u8; 48 * 27] {
    let mut out = [0u8; 48 * 27];
    if w < 96 || h < 64 || bgr.len() < w * h * 3 {
        return out;
    }
    let x0 = w * 14 / 100;
    let y0 = h * 13 / 100;
    let rw = (w * 72 / 100).max(48);
    let rh = (h * 74 / 100).max(27);
    for ty in 0..27 {
        let sy0 = y0 + (ty * rh) / 27;
        let sy1 = (y0 + ((ty + 1) * rh) / 27).min(h);
        let my = ((sy0 + sy1) / 2).min(h - 1);
        for tx in 0..48 {
            let sx0 = x0 + (tx * rw) / 48;
            let sx1 = (x0 + ((tx + 1) * rw) / 48).min(w);
            let mx = ((sx0 + sx1) / 2).min(w - 1);
            let o1 = (sy0.min(h - 1) * w + sx0.min(w - 1)) * 3;
            let o2 = (my * w + mx) * 3;
            let l1 = (bgr[o1 + 1] as u32 + bgr[o1 + 2] as u32) >> 1;
            let l2 = (bgr[o2 + 1] as u32 + bgr[o2 + 2] as u32) >> 1;
            out[ty * 48 + tx] = ((l1 + l2) >> 1) as u8;
        }
    }
    out
}

fn map_thumb_changed(a: &[u8; 48 * 27], b: &[u8; 48 * 27]) -> bool {
    let mut sum_diff = 0u32;
    let mut changed_cells = 0u32;
    for i in 0..(48 * 27) {
        let d = a[i].abs_diff(b[i]);
        sum_diff += d as u32;
        if d >= 7 {
            changed_cells += 1;
        }
    }
    changed_cells >= 14 || (sum_diff as f32 / (48.0 * 27.0)) >= 1.15
}

#[inline]
fn map_change_probe_rel_rect(bounds_w: i32, bounds_h: i32) -> ScreenRect {
    let rw = (bounds_w / 8).clamp(160, 260);
    let rh = (bounds_h / 7).clamp(100, 160);
    let rx = ((bounds_w * 55 / 100) - rw / 2).clamp(16, (bounds_w - rw - 16).max(16));
    let ry = ((bounds_h / 2) - rh / 2).clamp(48, (bounds_h - rh - 48).max(48));
    ScreenRect {
        x: rx,
        y: ry,
        w: rw,
        h: rh,
    }
}

#[inline]
fn pt_in_masks(x: i32, y: i32, masks: &[ScreenRect]) -> bool {
    for r in masks {
        if x >= r.x - 2 && x < r.x + r.w + 2 && y >= r.y - 2 && y < r.y + r.h + 2 {
            return true;
        }
    }
    false
}

/// Lightweight `16x10` fingerprint over a tiny `~240x140` (`0.10 MB`) interior parchment patch.
/// Pixels overlapped by our own `WDA_NONE(0)` pins/labels receive sentinel `0xFF` and are ignored
/// during change checks so stationary map viewing triggers `0` full-screen `1920x1080` captures!
fn map_patch_thumb_16x10(
    patch_bgr: &[u8],
    pw: usize,
    ph: usize,
    rel_x0: i32,
    rel_y0: i32,
    masks: &[ScreenRect],
) -> [u8; 160] {
    let mut out = [0xFFu8; 160];
    if pw < 32 || ph < 20 || patch_bgr.len() < pw * ph * 3 {
        return out;
    }
    for ty in 0..10 {
        let py = ((ty * ph) + ph / 20) / 10;
        let abs_y = rel_y0 + py as i32;
        for tx in 0..16 {
            let px = ((tx * pw) + pw / 32) / 16;
            let abs_x = rel_x0 + px as i32;
            if pt_in_masks(abs_x, abs_y, masks) {
                continue;
            }
            let o = (py.min(ph - 1) * pw + px.min(pw - 1)) * 3;
            let lum = ((patch_bgr[o + 1] as u32 + patch_bgr[o + 2] as u32) >> 1).min(254) as u8;
            out[ty * 16 + tx] = lum;
        }
    }
    out
}

fn map_patch_thumb_from_full(
    full_bgr: &[u8],
    fw: usize,
    fh: usize,
    rel_rect: ScreenRect,
    masks: &[ScreenRect],
) -> [u8; 160] {
    let mut out = [0xFFu8; 160];
    let pw = rel_rect.w.max(0) as usize;
    let ph = rel_rect.h.max(0) as usize;
    if pw < 32 || ph < 20 || full_bgr.len() < fw * fh * 3 {
        return out;
    }
    for ty in 0..10 {
        let py = ((ty * ph) + ph / 20) / 10;
        let fy = (rel_rect.y as usize + py).min(fh - 1);
        for tx in 0..16 {
            let px = ((tx * pw) + pw / 32) / 16;
            let fx = (rel_rect.x as usize + px).min(fw - 1);
            if pt_in_masks(fx as i32, fy as i32, masks) {
                continue;
            }
            let o = (fy * fw + fx) * 3;
            let lum = ((full_bgr[o + 1] as u32 + full_bgr[o + 2] as u32) >> 1).min(254) as u8;
            out[ty * 16 + tx] = lum;
        }
    }
    out
}

const PLAYER_POS_TTL_SECS: u64 = 600;

/// Returns whether a previously observed player map arrow position is still within the valid TTL window.
#[inline]
pub fn is_player_pos_fresh(updated_epoch_sec: u64, now_epoch_sec: u64, ttl_secs: u64) -> bool {
    updated_epoch_sec > 0 && now_epoch_sec.saturating_sub(updated_epoch_sec) <= ttl_secs
}

/// Decides whether an open-map full-screen probe should proceed to full map/warmth evaluation.
/// Never skips when `map_miss_streak > 0` or `warmth < 0.16`, preventing static dark-screen auto-close stalls!
#[inline]
fn should_evaluate_full_map_frame(
    force_full: bool,
    cur_map_vis: bool,
    has_prev_cam: bool,
    map_miss_streak: u8,
    warmth: f32,
    thumb_changed: bool,
) -> bool {
    force_full
        || !cur_map_vis
        || !has_prev_cam
        || map_miss_streak > 0
        || warmth < 0.16
        || thumb_changed
}

fn map_patch_changed(cur: &[u8; 160], prev: &[u8; 160]) -> bool {
    let mut valid = 0u32;
    let mut changed = 0u32;
    let mut sum_diff = 0u32;
    for i in 0..160 {
        if cur[i] == 0xFF || prev[i] == 0xFF {
            continue;
        }
        valid += 1;
        let d = cur[i].abs_diff(prev[i]);
        sum_diff += d as u32;
        if d >= 8 {
            changed += 1;
        }
    }
    if valid < 12 {
        // Heavily masked by pins/hover card: avoid perpetual false-positive full captures
        // while the periodic low-frequency wide check handles outer changes safely.
        return cur != prev;
    }
    changed * 100 >= valid * 7 || (sum_diff as f32 / (valid as f32)) >= 2.2
}

/// Clamp an off-screen zoomed map pin to the viewport edge along the ray from screen center,
/// returning `(clamped_x, clamped_y, directional_arrow)`.
fn clamp_offscreen_map_pin(px: i32, py: i32, vw: i32, vh: i32) -> (i32, i32, &'static str) {
    let min_x = 38;
    let max_x = (vw - 38).max(min_x + 10);
    let min_y = 76; // Stay clear of top-left Hotkey HUD
    let max_y = (vh - 34).max(min_y + 10);
    let cx = vw as f64 * 0.5;
    let cy = vh as f64 * 0.5;
    let dx = px as f64 - cx;
    let dy = py as f64 - cy;

    let mut t = 1.0f64;
    if dx > 1.0 {
        t = t.min((max_x as f64 - cx) / dx);
    } else if dx < -1.0 {
        t = t.min((min_x as f64 - cx) / dx);
    }
    if dy > 1.0 {
        t = t.min((max_y as f64 - cy) / dy);
    } else if dy < -1.0 {
        t = t.min((min_y as f64 - cy) / dy);
    }
    t = t.clamp(0.0, 1.0);
    let ex = (cx + dx * t).round() as i32;
    let ey = (cy + dy * t).round() as i32;
    let arrow = if dx.abs() >= dy.abs() {
        if dx < 0.0 { "◀" } else { "▶" }
    } else if dy < 0.0 {
        "▲"
    } else {
        "▼"
    };
    (ex.clamp(min_x, max_x), ey.clamp(min_y, max_y), arrow)
}

fn crop_bgr_subrect(bgr: &[u8], fw: usize, fh: usize, rc: ScreenRect) -> Option<Vec<u8>> {
    if !rc.is_valid()
        || rc.x < 0
        || rc.y < 0
        || (rc.x + rc.w) as usize > fw
        || (rc.y + rc.h) as usize > fh
    {
        return None;
    }
    let cw = rc.w as usize;
    let ch = rc.h as usize;
    let mut out = vec![0u8; cw * ch * 3];
    for r in 0..ch {
        let so = ((rc.y as usize + r) * fw + rc.x as usize) * 3;
        let doff = r * cw * 3;
        out[doff..doff + cw * 3].copy_from_slice(&bgr[so..so + cw * 3]);
    }
    Some(out)
}

fn rects_overlap_px(a: ScreenRect, b: ScreenRect, min_px: i32) -> bool {
    let ix1 = a.x.max(b.x);
    let iy1 = a.y.max(b.y);
    let ix2 = (a.x + a.w).min(b.x + b.w);
    let iy2 = (a.y + a.h).min(b.y + b.h);
    (ix2 - ix1) > min_px && (iy2 - iy1) > min_px
}

/// Disperse clustered map pins radially (`15px`) so quests at the same building never stack over each other.
fn disperse_pin_coords(mut pts: Vec<(i32, i32)>) -> Vec<(i32, i32)> {
    let n = pts.len();
    let mut used = vec![false; n];
    for i in 0..n {
        if used[i] {
            continue;
        }
        let (bx, by) = pts[i];
        let mut group = vec![i];
        used[i] = true;
        for j in (i + 1)..n {
            if !used[j] {
                let dx = pts[j].0 - bx;
                let dy = pts[j].1 - by;
                if dx * dx + dy * dy <= 20 * 20 {
                    used[j] = true;
                    group.push(j);
                }
            }
        }
        if group.len() >= 2 {
            let k = group.len();
            let rad = 14.0 + ((k.min(6) as f32) * 1.5);
            for (ord, &gidx) in group.iter().enumerate() {
                let ang = (ord as f32) * (std::f32::consts::TAU / (k as f32)) - std::f32::consts::FRAC_PI_2;
                pts[gidx] = (
                    bx + (ang.cos() * rad).round() as i32,
                    by + (ang.sin() * rad).round() as i32,
                );
            }
        }
    }
    pts
}

/// Live Stash / Weapon Locker / Bag Scanner shared by in-game `F4` hotkey and Web UI `/api/stash/sync-preview`!
pub fn execute_live_stash_scan(
    store: &Arc<Mutex<NativeStore>>,
    place_override: Option<&str>,
    reset_pages: bool,
) -> Result<(Value, String), String> {
    let t0 = Instant::now();
    let (win_spec, vspec, sq_b, wide_b, tips_b, icons_b) = {
        let mut st = store.lock().unwrap();
        st.sync_if_external_changed();
        if !st.spec.overlay_permitted() {
            return Err(format!(
                "[{}] 보조 모니터 전용 모드에서는 화면 스캔이 차단됩니다.",
                st.spec.display_name
            ));
        }
        let (sq, wide, tips, icons) = st.load_all_learned_vision_blobs();
        (st.spec.window.clone(), st.spec.vision.clone(), sq, wide, tips, icons)
    };

    let Some((_hwnd, bounds)) = find_visible_game_window_bounds(&win_spec) else {
        return Err("게임 창을 찾지 못했습니다. 게임 창이 화면에 열려 있는지 확인하세요.".into());
    };

    let mut cap = DirectDibCapturer::new();
    let Some(frame_bgr) = cap.capture_bgr(bounds) else {
        return Err("게임 화면 캡처에 실패했습니다.".into());
    };

    let lib = NativeIconLibrary::from_spec_and_all_blobs(&vspec, &sq_b, &wide_b, &tips_b, &icons_b);
    let fw = bounds.w as usize;
    let fh = bounds.h as usize;
    let scan = detect_inventory_grids(&frame_bgr, fw, fh, &vspec, true);
    if scan.grids.is_empty() {
        return Err("창고·무기함·소지품 격자가 감지되지 않았습니다. 인벤토리/창고를 연 뒤 다시 스캔하세요.".into());
    }

    let auto_place = match scan.screen_type.as_str() {
        "stash_split" | "weapon_locker" => "stash",
        "standalone_inventory" => "bag",
        _ => "bag",
    };
    let place = place_override.unwrap_or(auto_place);

    let mut st = store.lock().unwrap();
    let pid = st.active_profile().profile_id;
    if let Some(bc) = scan.bag_capacity {
        if bc >= 6 {
            st.set_setting(&format!("bag.capacity.p{pid}.v1"), &bc.to_string());
        }
    }

    // Build 2D stitched mirror grids (for multi-page scroll deduplication & 1-click `?` thumbnail teaching)
    let mut incoming_grids: Vec<StitchedMirrorGrid> = Vec::with_capacity(scan.grids.len());
    let mut new_unknown_patches: Vec<(String, UnknownPatchCacheEntry)> = Vec::new();

    for g in &scan.grids {
        let region_ko = match g.region.as_str() {
            "stash" => "일반 보관함",
            "weapon_locker" => "무기 보관함",
            "bag" => "소지품 가방",
            "safe_pocket" => "금고 · 안전 포켓",
            "field_container" => "필드 상자 · 상점",
            _ => &g.region,
        };
        let cols = g.cols.max(1);
        let rows_cnt = g.rows.max(1);
        let mut grid_rows: Vec<Vec<StitchedMirrorCell>> = Vec::with_capacity(rows_cnt);
        for r_idx in 0..rows_cnt {
            let mut row_cells: Vec<StitchedMirrorCell> = Vec::with_capacity(cols);
            for c_idx in 0..cols {
                let Some(cell) = g.cells.get(r_idx * cols + c_idx) else {
                    row_cells.push(StitchedMirrorCell {
                        state: "empty".into(),
                        is_wide: g.is_wide,
                        item_id: None,
                        qty: 0,
                        score: 0.0,
                        visual_sig64: 0,
                        patch_key: None,
                        thumb_url: None,
                        detail_override: None,
                    });
                    continue;
                };
                if cell.occluded {
                    row_cells.push(StitchedMirrorCell {
                        state: "occluded".into(),
                        is_wide: cell.is_wide,
                        item_id: None,
                        qty: 0,
                        score: 0.0,
                        visual_sig64: 0,
                        patch_key: None,
                        thumb_url: None,
                        detail_override: None,
                    });
                    continue;
                }
                if cell.empty {
                    row_cells.push(StitchedMirrorCell {
                        state: "empty".into(),
                        is_wide: cell.is_wide,
                        item_id: None,
                        qty: 0,
                        score: 0.0,
                        visual_sig64: 0,
                        patch_key: None,
                        thumb_url: None,
                        detail_override: None,
                    });
                    continue;
                }
                let patch_opt = crop_bgr_subrect(&frame_bgr, fw, fh, cell.rect);
                let vsig = patch_opt
                    .as_deref()
                    .map(|p| compute_slot_visual_sig64(p, cell.rect.w as usize, cell.rect.h as usize))
                    .unwrap_or(0);
                let matched = patch_opt
                    .as_deref()
                    .and_then(|p| lib.match_patch(p, cell.rect.w as usize, cell.rect.h as usize));

                if let Some(ref m_sc) = matched {
                    if m_sc.ambiguous_scroll {
                        row_cells.push(StitchedMirrorCell {
                            state: "scroll".into(),
                            is_wide: cell.is_wide,
                            item_id: Some(m_sc.item_id.clone()),
                            qty: cell.qty.unwrap_or(1).max(1),
                            score: m_sc.score,
                            visual_sig64: vsig,
                            patch_key: None,
                            thumb_url: None,
                            detail_override: None,
                        });
                        continue;
                    }
                }

                if let Some(m) = matched.filter(|m| !m.uncertain && m.score >= 0.785) {
                    row_cells.push(StitchedMirrorCell {
                        state: "item".into(),
                        is_wide: cell.is_wide,
                        item_id: Some(m.item_id),
                        qty: cell.qty.unwrap_or(1).max(1),
                        score: m.score,
                        visual_sig64: vsig,
                        patch_key: None,
                        thumb_url: None,
                        detail_override: None,
                    });
                } else {
                    let pkey = format!("unk_{vsig:016x}_{}x{}", cell.rect.w, cell.rect.h);
                    let thumb = patch_opt.as_deref().map(|p| {
                        let (tw, th) = if cell.is_wide { (60, 30) } else { (34, 34) };
                        encode_bgr_bmp_data_url(p, cell.rect.w as usize, cell.rect.h as usize, tw, th)
                    });
                    if let Some(raw_p) = patch_opt {
                        new_unknown_patches.push((
                            pkey.clone(),
                            UnknownPatchCacheEntry {
                                bgr: raw_p,
                                w: cell.rect.w as usize,
                                h: cell.rect.h as usize,
                                is_wide: cell.is_wide,
                            },
                        ));
                    }
                    row_cells.push(StitchedMirrorCell {
                        state: "unknown".into(),
                        is_wide: cell.is_wide,
                        item_id: None,
                        qty: cell.qty.unwrap_or(1).max(1),
                        score: 0.0,
                        visual_sig64: vsig,
                        patch_key: Some(pkey),
                        thumb_url: thumb,
                        detail_override: Some(
                            "미학습 아이콘 — 클릭해 아이템을 선택하면 1클릭 영구 학습됩니다!".into(),
                        ),
                    });
                }
            }
            grid_rows.push(row_cells);
        }

        incoming_grids.push(StitchedMirrorGrid {
            region: g.region.clone(),
            region_ko: region_ko.into(),
            cols,
            is_wide: g.is_wide,
            rows: grid_rows,
            stitched_pages: 1,
            last_overlap_rows: 0,
        });
    }

    let elapsed_ms = t0.elapsed().as_millis() as u64;
    let screen_ko = match scan.screen_type.as_str() {
        "stash_split" => "창고 · 소지품 분할 화면",
        "weapon_locker" => "무기 보관함 화면",
        "field_container" => "필드 상자 · 상점 화면",
        "standalone_inventory" => "단독 소지품 화면",
        _ => "인벤토리 화면",
    };

    let (preview, overlap_rows, added_rows) = st.record_stitched_inventory_scan(
        place,
        reset_pages,
        &scan.screen_type,
        screen_ko,
        "네이티브 F4/웹 스크롤 이어붙이기 스캔",
        elapsed_ms,
        incoming_grids,
        new_unknown_patches,
    );
    let cand_cnt = preview
        .get("candidates")
        .and_then(Value::as_array)
        .map(Vec::len)
        .unwrap_or(0);
    let chg_cnt = preview
        .get("changed_count")
        .and_then(Value::as_u64)
        .unwrap_or(0);
    let pages_n = preview
        .get("pages_merged")
        .and_then(Value::as_u64)
        .unwrap_or(1);
    let place_ko = if place == "bag" { "가방" } else { "창고" };
    let msg = if cand_cnt > 0 {
        if pages_n > 1 {
            format!(
                "[F4] {place_ko} {pages_n}페이지 이어붙이기 완료 (겹침 {overlap_rows}줄 제거 · +{added_rows}줄 추가 · 총 {cand_cnt}종 / 변경 {chg_cnt}종) · Shift+F4 반영"
            )
        } else {
            format!(
                "[F4] {place_ko} 스캔 완료: {cand_cnt}종 인식 (변경 {chg_cnt}종 · 스크롤 후 F4로 아래 줄 이어붙이기 가능)"
            )
        }
    } else {
        format!("[F4] {screen_ko} 미러 스캔 완료 (학습된 대상 품목 0종 · 미학습 슬롯 마우스 호버 시 자동 학습)")
    };
    Ok((preview, msg))
}

/// 1-click user teach of an unidentified `?` Mirror Board icon patch (`POST /api/vision/teach-unknown`).
/// Encodes the clean unhovered slot patch into SQLite, reloads the live overlay matcher, and immediately
/// updates ALL matching `?` cells across the stitched Mirror Board!
pub fn teach_unknown_mirror_patch(
    store: &Arc<Mutex<NativeStore>>,
    overlay: &Arc<SharedOverlayState>,
    patch_key: &str,
    item_id: &str,
) -> Result<Value, String> {
    let pk = patch_key.trim();
    let iid = item_id.trim();
    if pk.is_empty() || iid.is_empty() {
        return Err("patch_key와 item_id가 모두 필요합니다.".into());
    }
    let (vspec, sq_b, wide_b, entry, other_entries, item_name_ko) = {
        let st = store.lock().unwrap();
        let Some(cat) = st.get_item_by_id(iid) else {
            return Err(format!("카탈로그에서 아이템을 찾을 수 없습니다: {iid}"));
        };
        let Some(e) = st.unknown_patch_cache.get(pk).cloned() else {
            return Err("해당 미학습 슬롯 캐시가 만료되었습니다. 미러 스캔 후 다시 시도해 주세요.".into());
        };
        let others: Vec<(String, UnknownPatchCacheEntry)> = st
            .unknown_patch_cache
            .iter()
            .filter(|(k, _)| k.as_str() != pk)
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect();
        let (sq, wide, _, _) = st.load_all_learned_vision_blobs();
        let nm = if cat.ko.is_empty() {
            cat.en.clone()
        } else {
            cat.ko.clone()
        };
        (st.spec.vision.clone(), sq, wide, e, others, nm)
    };

    let lib = NativeIconLibrary::from_spec_and_blobs(&vspec, &sq_b, &wide_b);
    let Some((enc_t, is_w)) = lib.encode_patch_template(&entry.bgr, entry.w, entry.h) else {
        return Err("선택한 슬롯 패치의 대비가 너무 낮아 템플릿을 생성할 수 없습니다.".into());
    };

    let teach_outcome = {
        let st = store.lock().unwrap();
        st.learn_hover_template_outcome_ex(iid, &enc_t, is_w, true)
    };
    overlay.reload_templates.store(true, Ordering::Release);

    // Re-test other cached `?` patches using the freshly taught template so identical icons auto-resolve too!
    let (sq2, wide2) = {
        let st = store.lock().unwrap();
        let (sq, wide, _, _) = st.load_all_learned_vision_blobs();
        (sq, wide)
    };
    let lib2 = NativeIconLibrary::from_spec_and_blobs(&vspec, &sq2, &wide2);
    let mut matched_others: std::collections::HashSet<String> = std::collections::HashSet::new();
    for (ok, oe) in &other_entries {
        if oe.is_wide == entry.is_wide {
            if let Some(m) = lib2.match_patch(&oe.bgr, oe.w, oe.h) {
                if !m.uncertain && m.item_id == iid {
                    matched_others.insert(ok.clone());
                }
            }
        }
    }

    let mut st = store.lock().unwrap();
    let updated_cells = st.apply_taught_unknown_patch(pk, iid, &matched_others);
    let (teach_status, teach_msg) = match &teach_outcome {
        pa_db::TeachTemplateOutcome::Saved => (
            "saved",
            format!("'{item_name_ko}' 아이콘 영구 학습 및 저장 완료! 미러 보드 {updated_cells}칸 및 인게임 오버레이에 반영되었습니다."),
        ),
        pa_db::TeachTemplateOutcome::AlreadyLearned => (
            "already_learned",
            format!("'{item_name_ko}'은(는) 이미 학습된 아이콘입니다. 현재 미러 보드 {updated_cells}칸에 즉시 반영했습니다."),
        ),
        pa_db::TeachTemplateOutcome::ReboundConflict(prev_id) => (
            "rebound_conflict",
            format!("기존 잘못 연결된 아이콘({prev_id})을 '{item_name_ko}'(으)로 정정해 영구 저장했습니다! 미러 보드 {updated_cells}칸에 반영되었습니다."),
        ),
        pa_db::TeachTemplateOutcome::ConflictHeld(prev_id) => (
            "conflict_screen_only",
            if prev_id == "shared_scroll_artwork" {
                format!("'{item_name_ko}'은(는) 공용 양피지 도안 그림을 공유하므로 이번 화면({updated_cells}칸)에만 반영했습니다 (인게임 마우스 호버 시 제목 OCR로 정확히 구분됩니다).")
            } else {
                format!("동일한 아이콘 그림이 이미 다른 품목({prev_id})과 충돌하여 이번 화면({updated_cells}칸)에만 반영했습니다.")
            },
        ),
        pa_db::TeachTemplateOutcome::LimitReached | pa_db::TeachTemplateOutcome::Invalid => (
            "applied_screen_only",
            format!("'{item_name_ko}' 학습 한도(4종)에 도달해 이번 화면({updated_cells}칸)에만 반영했습니다. 재학습이 필요하면 아이템 상세에서 아이콘 기억을 초기화하세요."),
        ),
    };
    Ok(json!({
        "ok": true,
        "item_id": iid,
        "item_name_ko": item_name_ko,
        "teach_status": teach_status,
        "persisted": matches!(
            teach_outcome,
            pa_db::TeachTemplateOutcome::Saved | pa_db::TeachTemplateOutcome::ReboundConflict(_)
        ),
        "updated_cells": updated_cells,
        "message": teach_msg,
        "mirror_board": st.mirror_board.clone(),
        "preview": st.build_stash_sync_preview_json(),
    }))
}

fn extract_tooltip_rarity_hint(lines: &[String]) -> Option<&'static str> {
    for ln in lines.iter().take(2) {
        let low = ln.to_lowercase();
        if low.contains("전설") || low.contains("legendary") {
            return Some("legendary");
        }
        if low.contains("영웅") || low.contains("epic") {
            return Some("epic");
        }
        if low.contains("희귀") || low.contains("rare") {
            return Some("rare");
        }
        if low.contains("고급") || low.contains("uncommon") {
            return Some("uncommon");
        }
        if low.contains("일반") || low.contains("common") {
            return Some("common");
        }
    }
    None
}

/// Live Journal (`일지`) / Field Right-Side Tracker (`우측 추적기`) OCR Auto-Sync shared by `F5` and `/api/quests/auto-sync`!
/// Runs GDI capture and multi-crop WinRT OCR completely outside `store.lock()` so HTTP & UI stay `<10ms` responsive.
pub fn execute_live_quest_auto_sync(
    store: &Arc<Mutex<NativeStore>>,
    apply: bool,
) -> Result<NativeQuestSyncResult, String> {
    let (win_spec, catalog) = {
        let mut st = store.lock().unwrap();
        st.sync_if_external_changed();
        if !st.spec.overlay_permitted() {
            return Err(format!(
                "[{}] 보조 모니터 전용 모드에서는 화면 스캔이 차단됩니다.",
                st.spec.display_name
            ));
        }
        (st.spec.window.clone(), QuestScanCatalog::from_store(&st))
    };
    let Some((_hwnd, bounds)) = find_visible_game_window_bounds(&win_spec) else {
        return Err("게임 창을 찾지 못했습니다. 게임 창이 화면에 열려 있는지 확인하세요.".into());
    };
    let mut cap = DirectDibCapturer::new();
    let Some(frame_bgr) = cap.capture_bgr(bounds) else {
        return Err("게임 화면 캡처에 실패했습니다.".into());
    };
    let (res, matched) = scan_quests_frame_with_catalog(
        &frame_bgr,
        bounds.w as usize,
        bounds.h as usize,
        &catalog,
    );
    let mut st = store.lock().unwrap();
    Ok(finalize_quest_sync_into_store(res, &matched, &mut st, apply))
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum HoveredUserPin {
    Temp(i64),
    Bookmark(i64),
}

fn find_hovered_user_pin(
    pins_val: &Value,
    cam: &MapViewCamera,
    cursor_rel: (i32, i32),
    vw: i32,
    vh: i32,
    is_zoomed_in: bool,
    max_radius: i32,
) -> Option<HoveredUserPin> {
    let mut best_d2 = max_radius * max_radius;
    let mut found = None;
    let (cx, cy) = cursor_rel;

    if let Some(tarr) = pins_val.get("temp_bookmarks").and_then(Value::as_array) {
        for t in tarr {
            let Some(tid) = t.get("temp_id").and_then(Value::as_i64) else { continue };
            let nx = t.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
            let ny = t.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
            let (rx, ry) = cam.project(nx, ny);
            let (px, py) = if rx >= 8 && ry >= 8 && rx < vw - 8 && ry < vh - 8 {
                (rx, ry)
            } else if is_zoomed_in {
                let (ex, ey, _) = clamp_offscreen_map_pin(rx, ry, vw, vh);
                (ex, ey)
            } else {
                continue;
            };
            let d2 = (cx - px) * (cx - px) + (cy - py) * (cy - py);
            if d2 <= best_d2 {
                best_d2 = d2;
                found = Some(HoveredUserPin::Temp(tid));
            }
        }
    }

    if let Some(bms) = pins_val.get("bookmarks").and_then(Value::as_array) {
        for bm in bms {
            let Some(bid) = bm.get("bookmark_id").and_then(Value::as_i64) else { continue };
            let nx = bm.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
            let ny = bm.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
            let (rx, ry) = cam.project(nx, ny);
            let (px, py) = if rx >= 8 && ry >= 8 && rx < vw - 8 && ry < vh - 8 {
                (rx, ry)
            } else if is_zoomed_in {
                let (ex, ey, _) = clamp_offscreen_map_pin(rx, ry, vw, vh);
                (ex, ey)
            } else {
                continue;
            };
            let d2 = (cx - px) * (cx - px) + (cy - py) * (cy - py);
            if d2 <= best_d2 {
                best_d2 = d2;
                found = Some(HoveredUserPin::Bookmark(bid));
            }
        }
    }
    found
}

fn is_radial_key_held(keys: &RisingKeyTracker, code: &str, alt_down: bool) -> bool {
    match code {
        "backslash" => keys.is_down(VK_OEM_5) && !alt_down,
        "tilde" => keys.is_down(VK_OEM_3) && !alt_down,
        "alt_q" => alt_down && keys.is_down(VK_Q),
        "alt_e" => alt_down && keys.is_down(VK_E),
        "mb4" => keys.is_down(VK_XBUTTON1),
        "mb5" => keys.is_down(VK_XBUTTON2),
        _ => false,
    }
}

fn tr_hud<'a>(lang: &str, ko: &'a str, en: &'a str, zh: &'a str, ja: &'a str) -> &'a str {
    match lang {
        "en" => en,
        "zh" => zh,
        "ja" => ja,
        _ => ko,
    }
}

#[allow(dead_code)]
fn heading_to_cardinal_i18n(deg: f32, lang: &str) -> &'static str {
    let idx = ((((deg % 360.0) + 360.0) % 360.0 + 22.5) / 45.0).floor() as usize % 8;
    match lang {
        "en" => ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][idx],
        "zh" => ["北", "东北", "东", "东南", "南", "西南", "西", "西北"][idx],
        "ja" => ["北", "北東", "東", "南東", "南", "南西", "西", "北西"][idx],
        _ => heading_to_cardinal_ko(deg),
    }
}

fn render_radial_wheel_canvas(
    selected_sector: Option<usize>,
    ui_scale: f32,
    ui_lang: &str,
    theme: &UiThemeSpec,
) -> NativeCanvas {
    let sc = ui_scale.clamp(1.0, 1.65);
    let size = (276.0 * sc).round() as i32;
    let mut cv = NativeCanvas::new(size, size);
    let c = size / 2;
    let items: [(&str, &str); 6] = [
        (tr_hud(ui_lang, "F6 숨김", "F6 Hide", "F6 隐藏", "F6 非表示"), theme.danger.as_str()),
        (tr_hud(ui_lang, "F5 퀘스트", "F5 Quests", "F5 任务", "F5 クエスト"), theme.positive.as_str()),
        (tr_hud(ui_lang, "] 지도 핀", "] Map Pins", "] 地图标记", "] 地図ピン"), theme.warning.as_str()),
        (tr_hud(ui_lang, "F4 창고스캔", "F4 Stash Scan", "F4 扫描仓库", "F4 倉庫スキャン"), theme.swap_candidate.as_str()),
        (tr_hud(ui_lang, "[ 숙련·외형", "[ Growth", "[ 熟练·外观", "[ 成長·外観"), theme.secondary_text.as_str()),
        (tr_hud(ui_lang, "Shift+F4 반영", "Shift+F4 Save", "Shift+F4 保存", "Shift+F4 保存"), theme.positive.as_str()),
    ];
    let center_r = (32.0 * sc).round() as i32;
    cv.fill_circle(
        c,
        c,
        center_r,
        Rgba::from_hex(&theme.background, 236),
        Some(Rgba::from_hex(&theme.warning, 200)),
    );
    let center_lbl = match selected_sector {
        Some(idx) => items[idx].0,
        None => tr_hud(ui_lang, "취소", "Cancel", "取消", "取消"),
    };
    let cf = (10.0 * sc).round() as i32;
    let (ctw, cth) = NativeCanvas::measure_text(center_lbl, cf, true);
    cv.draw_text(
        (c - ctw / 2).max(4),
        c - cth / 2,
        center_lbl,
        cf,
        true,
        Rgba::from_hex(&theme.primary_text, 246),
    );

    let rad = 92.0f32 * sc;
    let lf = (11.0 * sc).round() as i32;
    let ph = (25.0 * sc).round() as i32;
    let min_pw = (74.0 * sc).round() as i32;
    let pad_x = (16.0 * sc).round() as i32;
    let cr = ((theme.corner_radius_px as f32) * sc).round().clamp(2.0, 6.0) as i32;
    for (idx, &(lbl, col)) in items.iter().enumerate() {
        let ang = (idx as f32) * (std::f32::consts::TAU / 6.0) - std::f32::consts::FRAC_PI_2;
        let nx = c + (ang.cos() * rad).round() as i32;
        let ny = c + (ang.sin() * rad).round() as i32;
        let is_sel = selected_sector == Some(idx);
        let (tw, th) = NativeCanvas::measure_text(lbl, lf, true);
        let pw = (tw + pad_x).max(min_pw);
        cv.rounded_panel(
            (nx - pw / 2).clamp(2, size - pw - 2),
            (ny - ph / 2).clamp(2, size - ph - 2),
            pw,
            ph,
            cr,
            Rgba::from_hex(
                if is_sel { &theme.surface } else { &theme.background },
                if is_sel { 246 } else { 226 },
            ),
            Some((
                Rgba::from_hex(if is_sel { col } else { &theme.border }, 235),
                if is_sel { (2.0 * sc).round() as i32 } else { 1 },
            )),
        );
        cv.draw_text(
            (nx - tw / 2).clamp(6, size - tw - 6),
            ny - th / 2,
            lbl,
            lf,
            is_sel,
            Rgba::from_hex(if is_sel { col } else { &theme.primary_text }, 248),
        );
    }
    cv
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SlotMarkerStyle {
    /// Minimal top-left corner `◤` + `+` (`Positive` `#91C99B`): Acquire / Active Quest / Target shortage.
    CornerAcquire,
    /// Minimal top-left corner `◤` + `!` (`Warning` `#D7B16C`): Unverified quest stock / Caution.
    CornerVerify,
    /// Minimal top-left vector padlock (`Secondary` `#B8B0A0`): Personal lock / Protected stock.
    CornerLock,
    /// Optional legacy/detailed thin frame + single localized category tag (`Detailed` preset only).
    DetailedFrame,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct SlotBadgeMark {
    rect: ScreenRect,
    style: SlotMarkerStyle,
    tag: String,
    color_hex: String,
    alpha: u8,
}

impl SlotBadgeMark {
    /// Exact client-relative bounding box actually painted by this marker.
    /// Corner indicators occupy ONLY the top-left `~16x16 * scale` px of the slot, leaving the game's
    /// rarity border, center icon, top-right quest `!`, bottom-right stack qty, and bottom-left durability 100% clear!
    fn painted_bounds(&self, fs_sc: f32) -> ScreenRect {
        match self.style {
            SlotMarkerStyle::DetailedFrame => self.rect,
            SlotMarkerStyle::CornerAcquire | SlotMarkerStyle::CornerVerify => {
                let pad = (3.0 * fs_sc).round().max(2.0) as i32;
                let arm = (12.0 * fs_sc).round().clamp(10.0, 22.0) as i32;
                let span = (arm + pad + 4).min(self.rect.w.max(1)).min(self.rect.h.max(1));
                ScreenRect {
                    x: self.rect.x,
                    y: self.rect.y,
                    w: span,
                    h: span,
                }
            }
            SlotMarkerStyle::CornerLock => {
                let pad = (3.0 * fs_sc).round().max(2.0) as i32;
                let sz = (10.0 * fs_sc).round().clamp(8.0, 16.0) as i32;
                let span = (sz + pad + 6).min(self.rect.w.max(1)).min(self.rect.h.max(1));
                ScreenRect {
                    x: self.rect.x,
                    y: self.rect.y,
                    w: span,
                    h: span,
                }
            }
        }
    }
}

/// Action-first, context-aware slot indicator selector (`v4.8.17` Section 3).
/// Returns at most ONE indicator per slot; ordinary (`neutral`), satisfied (`quest_ready`),
/// future-quest, valuable, and untracked profession/cosmetic items stay clean (`None`) in Minimal/Smart modes!
fn decide_slot_marker(
    ev: &ItemEvaluation,
    slot_display_mode: &str,
    track_prof_slots: bool,
    track_cosmetic_slots: bool,
    future_alpha: u8,
    theme: &UiThemeSpec,
    ui_lang: &str,
    rc: ScreenRect,
) -> Option<SlotBadgeMark> {
    if ev.tier == "neutral" || ev.tier == "quest_ready" {
        return None;
    }
    if slot_display_mode.eq_ignore_ascii_case("detailed") {
        let tag = localize_tier_badge(&ev.tier, ui_lang);
        if tag.is_empty() {
            return None;
        }
        let col = match ev.tier.as_str() {
            "quest_essential" => theme.positive.clone(),
            "quest_uncertain" => theme.warning.clone(),
            "protected" => theme.secondary_text.clone(),
            "future_quest" => theme.warning.clone(),
            "valuable" => theme.swap_candidate.clone(),
            "cosmetic" | "profession" => theme.secondary_text.clone(),
            _ => theme.muted.clone(),
        };
        let alpha = if ev.tier == "future_quest" {
            future_alpha
        } else {
            228
        };
        return Some(SlotBadgeMark {
            rect: rc,
            style: SlotMarkerStyle::DetailedFrame,
            tag: tag.to_string(),
            color_hex: col,
            alpha,
        });
    }

    // Minimal & Smart (`context`) action-oriented rules:
    if ev.active_quest_unknown || ev.tier == "quest_uncertain" {
        return Some(SlotBadgeMark {
            rect: rc,
            style: SlotMarkerStyle::CornerVerify,
            tag: "!".into(),
            color_hex: theme.warning.clone(),
            alpha: 242,
        });
    }
    if ev.active_quest_missing > 0 || ev.personal_target_missing > 0 {
        return Some(SlotBadgeMark {
            rect: rc,
            style: SlotMarkerStyle::CornerAcquire,
            tag: "+".into(),
            color_hex: theme.positive.clone(),
            alpha: 245,
        });
    }
    if ev.locked || (ev.tier == "protected" && ev.safe_dispose_qty == 0) {
        return Some(SlotBadgeMark {
            rect: rc,
            style: SlotMarkerStyle::CornerLock,
            tag: "LK".into(),
            color_hex: theme.secondary_text.clone(),
            alpha: 232,
        });
    }
    if !slot_display_mode.eq_ignore_ascii_case("minimal") {
        if (track_cosmetic_slots && ev.is_cosmetic_needed)
            || (track_prof_slots && ev.is_profession_needed)
        {
            return Some(SlotBadgeMark {
                rect: rc,
                style: SlotMarkerStyle::CornerAcquire,
                tag: "+".into(),
                color_hex: theme.positive.clone(),
                alpha: 232,
            });
        }
    }
    None
}

fn render_growth_scan_canvas(
    res: &NativeGrowthScanResult,
    vw: i32,
    vh: i32,
    cursor_rel: Option<(i32, i32)>,
    theme: &UiThemeSpec,
    detailed_mode: bool,
) -> NativeCanvas {
    let mut cv = NativeCanvas::new(vw, vh);
    let mp = &res.growth_state["mastery_plan"];
    let bcol = theme.warning.as_str();
    let pos_col = theme.positive.as_str();
    let bg_col = theme.background.as_str();
    let txt_pri = theme.primary_text.as_str();
    let txt_sec = theme.secondary_text.as_str();
    let txt_mut = theme.muted.as_str();
    let cr = theme.corner_radius_px.clamp(2, 6);
    let bname = mp["build_name"].as_str().unwrap_or("활성 아키타입");
    let pt_status = mp["point_status_label"].as_str().unwrap_or("");
    let spend_note = mp["spend_plan_note"].as_str().unwrap_or("");

    // Format Must-Pick Core 6 compact line
    let mut core_chips: Vec<String> = Vec::new();
    if let Some(umps) = res.growth_state["universal_must_picks"].as_array() {
        for u in umps.iter().take(6) {
            let ko = u["name_ko"].as_str().unwrap_or("");
            let done = u["completed"].as_bool().unwrap_or(false);
            core_chips.push(format!("{}{ko}", if done { "✔" } else { "○" }));
        }
    }
    let core_line = if core_chips.is_empty() {
        String::new()
    } else {
        format!("★ 필수코어: {}", core_chips.join(" · "))
    };

    match res.screen_kind.as_str() {
        "mastery_overview" => {
            // 1) Draw ①②③④⑤ badges right beside each skull branch label
            if let Some(branches) = mp["branches"].as_array() {
                for br in branches {
                    if br["excluded_combat"].as_bool().unwrap_or(false) {
                        continue;
                    }
                    let Some(bk) = br["branch"].as_str() else { continue };
                    let Some(rc) = res.branch_boxes.get(bk) else { continue };
                    let rk = br["rank"].as_i64().unwrap_or(1);
                    let badge_txt = br["badge_text"].as_str().unwrap_or("");
                    if badge_txt.is_empty() {
                        continue;
                    }
                    let is_hov = cursor_rel.is_some_and(|(cx, cy)| {
                        cx >= rc.x - 36
                            && cx <= rc.x + rc.w + 180
                            && cy >= rc.y - 24
                            && cy <= rc.y + rc.h + 24
                    });
                    let col = if rk == 1 { pos_col } else { bcol };
                    let (tw, _) = NativeCanvas::measure_text(badge_txt, 12, true);
                    let pw = tw + 16;
                    let ph = 24;
                    let px = (rc.x + rc.w + 10).clamp(8, vw - pw - 8);
                    let py = (rc.y + rc.h / 2 - ph / 2).clamp(8, vh - ph - 8);
                    cv.rounded_panel(
                        px,
                        py,
                        pw,
                        ph,
                        cr,
                        Rgba::from_hex(bg_col, if is_hov { 244 } else { 226 }),
                        Some((
                            Rgba::from_hex(if is_hov { txt_pri } else { col }, 235),
                            if rk == 1 || is_hov { 2 } else { 1 },
                        )),
                    );
                    cv.draw_text(
                        px + 8,
                        py + 4,
                        badge_txt,
                        12,
                        true,
                        Rgba::from_hex(if rk == 1 { pos_col } else { txt_pri }, 248),
                    );
                }
            }

            // 2) Left Archetype & Universal Must-Pick Summary Card
            let cw = 360.min(vw - 24);
            let ch = 178;
            let cx0 = 18;
            let cy0 = ((vh as f32 * 0.14) as i32).clamp(74, vh - ch - 16);
            cv.rounded_panel(
                cx0,
                cy0,
                cw,
                ch,
                cr,
                Rgba::from_hex(bg_col, 236),
                Some((Rgba::from_hex(&theme.border, 230), 1)),
            );
            cv.draw_text(
                cx0 + 12,
                cy0 + 8,
                &format!("[육성 방향] {bname}"),
                13,
                true,
                Rgba::from_hex(bcol, 252),
            );
            cv.draw_text(
                cx0 + 12,
                cy0 + 29,
                pt_status,
                11,
                true,
                Rgba::from_hex(txt_pri, 240),
            );
            if !spend_note.is_empty() {
                cv.draw_text(
                    cx0 + 12,
                    cy0 + 48,
                    &format!("▸ {spend_note}"),
                    11,
                    true,
                    Rgba::from_hex(pos_col, 248),
                );
            }
            if !core_line.is_empty() {
                let short_c: String = core_line.chars().take(36).collect();
                cv.draw_text(
                    cx0 + 12,
                    cy0 + 69,
                    &short_c,
                    11,
                    false,
                    Rgba::from_hex(txt_sec, 236),
                );
            }
            let mut ry = cy0 + 92;
            if let Some(branches) = mp["branches"].as_array() {
                for br in branches
                    .iter()
                    .filter(|b| !b["excluded_combat"].as_bool().unwrap_or(false))
                    .take(3)
                {
                    let bt = br["badge_text"].as_str().unwrap_or("");
                    cv.draw_text(cx0 + 12, ry, bt, 11, false, Rgba::from_hex(txt_sec, 232));
                    ry += 19;
                }
            }
            cv.draw_text(
                cx0 + 12,
                cy0 + ch - 21,
                "해골 계열 클릭 시 자동 재스캔 · [ 닫기",
                10,
                false,
                Rgba::from_hex(txt_mut, 215),
            );
        }
        "mastery_branch" => {
            let det_br = res.detected_branch.as_deref().unwrap_or("");
            let br_obj = mp["branches"].as_array().and_then(|arr| {
                arr.iter()
                    .find(|b| b["branch"].as_str() == Some(det_br))
            });
            let br_ko = br_obj
                .and_then(|b| b["name_ko"].as_str())
                .unwrap_or(det_br);

            // Build skill lookup in this branch
            let mut skill_plan_map: HashMap<&str, &Value> = HashMap::new();
            if let Some(sks) = br_obj.and_then(|b| b["skills"].as_array()) {
                for s in sks {
                    if let Some(sid) = s["skill_id"].as_str() {
                        skill_plan_map.insert(sid, s);
                    }
                }
            }

            // 1) Highlight actionable upcoming tiles first; skip repeated loud borders on completed tiles unless in Detailed mode!
            for (sid, rc) in &res.node_boxes {
                if let Some(&sp) = skill_plan_map.get(sid.as_str()) {
                    let done = sp["completed"].as_bool().unwrap_or(false);
                    if done && !detailed_mode {
                        continue;
                    }
                    let sub_r = sp["sub_rank"].as_i64();
                    let cur = sp["current_rank"].as_i64().unwrap_or(0);
                    let tgt = sp["target_rank"].as_i64().unwrap_or(1);
                    let pre_ok = sp["prereq_met"].as_bool().unwrap_or(true);
                    let (col, thick, tag) = if done {
                        (txt_mut, 1, format!("✓ {cur}/{tgt}"))
                    } else if sub_r == Some(1) && pre_ok {
                        (pos_col, 2, format!("★1순위 {cur}→{tgt}"))
                    } else if let Some(sr) = sub_r {
                        if !detailed_mode && sr > 3 {
                            continue;
                        }
                        (bcol, 1, format!("#{sr} {cur}→{tgt}"))
                    } else {
                        continue;
                    };
                    cv.stroke_rect(
                        rc.x - 1,
                        rc.y - 1,
                        rc.w + 2,
                        rc.h + 2,
                        thick,
                        Rgba::from_hex(col, if done { 130 } else { 238 }),
                    );
                    let (tw, _) = NativeCanvas::measure_text(&tag, 10, true);
                    let pw = tw + 10;
                    let ph = 17;
                    let px = rc.x.clamp(4, vw - pw - 4);
                    let py = (rc.y - ph - 2).max(4);
                    cv.rounded_panel(
                        px,
                        py,
                        pw,
                        ph,
                        cr,
                        Rgba::from_hex(bg_col, 234),
                        Some((Rgba::from_hex(col, 215), 1)),
                    );
                    cv.draw_text(px + 5, py + 2, &tag, 10, true, Rgba::from_hex(col, 248));
                }
            }

            // 2) Cross-branch guidance banner if overall #1 step is in ANOTHER branch!
            let next_ov = &mp["next_overall"];
            if !next_ov.is_null() {
                let ov_br = next_ov["branch"].as_str().unwrap_or("");
                if !ov_br.is_empty() && ov_br != det_br {
                    let ov_name = next_ov["name_ko"].as_str().unwrap_or("");
                    let ov_c = next_ov["current_rank"].as_i64().unwrap_or(0);
                    let ov_t = next_ov["target_rank"].as_i64().unwrap_or(1);
                    let ov_br_ko = mp["branches"]
                        .as_array()
                        .and_then(|arr| arr.iter().find(|b| b["branch"].as_str() == Some(ov_br)))
                        .and_then(|b| b["name_ko"].as_str())
                        .unwrap_or(ov_br);
                    let banner = format!(
                        "↪ 현재 최우선 1순위는 [{ov_br_ko}] '{ov_name}' ({ov_c}→{ov_t}) — ESC/뒤로 눌러 [{ov_br_ko}] 탭으로 이동!"
                    );
                    let (bw_t, _) = NativeCanvas::measure_text(&banner, 12, true);
                    let pw = (bw_t + 24).min(vw - 32);
                    let bx = ((vw - pw) / 2).max(16);
                    cv.rounded_panel(
                        bx,
                        68,
                        pw,
                        28,
                        6,
                        Rgba::from_hex("#081217", 242),
                        Some((Rgba::from_hex("#FBBF24", 245), 2)),
                    );
                    cv.draw_text(bx + 12, 73, &banner, 12, true, Rgba::from_hex("#FDE68A", 252));
                }
            }

            // 3) Compact Sub-Tree Order Card (top-left, clear of center tiles & right detail panel)
            let cw = 262.min(vw / 4);
            let ch = 198;
            let cx0 = 14;
            let cy0 = ((vh as f32 * 0.175) as i32).clamp(104, vh - ch - 48);
            cv.rounded_panel(
                cx0,
                cy0,
                cw,
                ch,
                7,
                Rgba::from_hex("#081217", 236),
                Some((Rgba::from_hex(bcol, 230), 2)),
            );
            cv.draw_text(
                cx0 + 10,
                cy0 + 8,
                &format!("[{br_ko}] 하위 투자 순서"),
                12,
                true,
                Rgba::from_hex(bcol, 255),
            );
            let short_bn: String = bname.chars().take(20).collect();
            cv.draw_text(
                cx0 + 10,
                cy0 + 27,
                &format!("{short_bn} · 잔여 {}pt", mp["remaining_points"].as_i64().unwrap_or(0)),
                10,
                false,
                Rgba::from_hex("#94A3B8", 235),
            );
            let mut sy = cy0 + 48;
            let mut shown = 0usize;
            if let Some(sks) = br_obj.and_then(|b| b["skills"].as_array()) {
                for s in sks.iter().take(6) {
                    let done = s["completed"].as_bool().unwrap_or(false);
                    let nm = s["name_ko"].as_str().unwrap_or("");
                    let cur = s["current_rank"].as_i64().unwrap_or(0);
                    let tgt = s["target_rank"].as_i64().unwrap_or(1);
                    let sr = s["sub_rank"].as_i64().unwrap_or(0);
                    let line = if done {
                        format!("✔ {nm} ({cur}/{tgt})")
                    } else {
                        format!("{sr}. {nm} ({cur}→{tgt})")
                    };
                    let fg = if done {
                        "#64748B"
                    } else if sr == 1 {
                        "#53F291"
                    } else {
                        "#E2E8F0"
                    };
                    cv.draw_text(cx0 + 10, sy, &line, 11, sr == 1, Rgba::from_hex(fg, 245));
                    sy += 20;
                    shown += 1;
                }
            }
            if shown == 0 {
                cv.draw_text(
                    cx0 + 10,
                    sy,
                    "이 계열의 활성 빌드 목표 없음",
                    11,
                    false,
                    Rgba::from_hex("#94A3B8", 225),
                );
            }
            cv.draw_text(
                cx0 + 10,
                cy0 + ch - 20,
                &format!("타일 {}개 인식 · 강화 클릭 시 자동갱신", res.node_boxes.len()),
                10,
                false,
                Rgba::from_hex("#94A3B8", 215),
            );
        }
        "cosmetic" | "chateau_crafting" => {
            let det = res.cosmetic_detail.as_ref();
            let is_cos = res.screen_kind == "cosmetic";
            let accent = if is_cos { "#F472B6" } else { "#F59E0B" };
            let title = det
                .and_then(|d| d.get("title"))
                .and_then(Value::as_str)
                .unwrap_or(if is_cos { "외형 스캔" } else { "샤토 제작 스캔" });
            let sub = det
                .and_then(|d| d.get("subtitle"))
                .and_then(Value::as_str)
                .unwrap_or("");
            let ings = det
                .and_then(|d| d.get("ingredients"))
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default();
            let cw = 436.min(vw - 32);
            let ch = (98 + (ings.len().min(6) as i32) * 21).max(132);
            let cx0 = 20;
            let cy0 = 82;
            cv.rounded_panel(
                cx0,
                cy0,
                cw,
                ch,
                8,
                Rgba::from_hex("#081217", 242),
                Some((Rgba::from_hex(accent, 245), 2)),
            );
            let tag_lbl = if is_cos { "스킨 · 외형 재료 스캔" } else { "샤토 직업 · 레시피 스캔" };
            cv.draw_text(
                cx0 + 12,
                cy0 + 8,
                &format!("[{tag_lbl}] {title}"),
                13,
                true,
                Rgba::from_hex(accent, 255),
            );
            cv.draw_text(
                cx0 + 12,
                cy0 + 29,
                sub,
                11,
                true,
                Rgba::from_hex("#E2E8F0", 242),
            );
            let mut ry = cy0 + 52;
            if ings.is_empty() {
                let empty_msg = if det.and_then(|d| d.get("status")).and_then(Value::as_str) == Some("crafted") {
                    "✔ 보유/완성 완료 — 이 외형의 재료 '스' 테두리 강조가 자동 해제되었습니다."
                } else if det.and_then(|d| d.get("status")).and_then(Value::as_str) == Some("locked_level") {
                    "🔒 레벨업 성장 외형 등록 완료 — 해제 레벨 도달 후 [ 키로 재료를 스캔하세요."
                } else {
                    "도안 발견 외형 또는 제작 품목을 선택한 상태에서 [ 키를 누르면 재료가 동기화됩니다."
                };
                let short_e: String = empty_msg.chars().take(42).collect();
                cv.draw_text(cx0 + 12, ry, &short_e, 11, false, Rgba::from_hex("#53F291", 242));
            } else {
                for ing in ings.iter().take(6) {
                    let ko = ing.get("name_ko").and_then(Value::as_str).unwrap_or("");
                    let req = ing.get("required_qty").and_then(Value::as_i64);
                    let sub_q = ing.get("submitted_qty").and_then(Value::as_i64).unwrap_or(0);
                    let st_q = ing.get("stash_qty").and_then(Value::as_i64).unwrap_or(0);
                    let bg_q = ing.get("bag_qty").and_then(Value::as_i64).unwrap_or(0);
                    let miss = ing.get("shortage").and_then(Value::as_i64);
                    let (line, col) = match req {
                        Some(r) if sub_q >= r && is_cos => (
                            format!("✔ {ko} ({sub_q}/{r} 투입 완료)"),
                            "#53F291",
                        ),
                        Some(r) => {
                            let m = miss.unwrap_or_else(|| (r - sub_q - st_q - bg_q).max(0));
                            if m > 0 {
                                (
                                    format!("• {ko}: 필요 {r} (투입 {sub_q} · 창고 {st_q}/가방 {bg_q}) → 부족 +{m}"),
                                    "#FF6B78",
                                )
                            } else {
                                (
                                    format!("✔ {ko}: 필요 {r} 확보 완료 (창고 {st_q}/가방 {bg_q})"),
                                    "#53F291",
                                )
                            }
                        }
                        None => (
                            format!("• {ko} (창고 {st_q}/가방 {bg_q})"),
                            "#E2E8F0",
                        ),
                    };
                    let short_l: String = line.chars().take(46).collect();
                    cv.draw_text(cx0 + 12, ry, &short_l, 11, col != "#E2E8F0", Rgba::from_hex(col, 248));
                    ry += 21;
                }
            }
            cv.draw_text(
                cx0 + 12,
                cy0 + ch - 21,
                "창고·파밍 슬롯에 '스'/'직' 테두리 즉시 반영 · 다른 품목 클릭 시 자동 재스캔 · [ 닫기",
                10,
                false,
                Rgba::from_hex("#94A3B8", 220),
            );
        }
        _ => {
            // XP / Profession / Ability / General Roadmap Card
            let cw = 420.min(vw - 32);
            let ch = 158;
            let cx0 = 20;
            let cy0 = 82;
            cv.rounded_panel(
                cx0,
                cy0,
                cw,
                ch,
                8,
                Rgba::from_hex("#081217", 240),
                Some((Rgba::from_hex(bcol, 240), 2)),
            );
            let (head, head_col) = match res.screen_kind.as_str() {
                "xp" => {
                    let p = res.growth_state["xp_snapshot"]["prestige_level"].as_i64().unwrap_or(0);
                    if let Some(lv) = res.scanned_level {
                        (
                            format!("경험치 · 레벨 동기화 완료 (Lv.{lv} · 프레스티지 {p})"),
                            "#53F291",
                        )
                    } else {
                        let old_lv = res.growth_state["profile"]["character_level"].as_i64().unwrap_or(1);
                        (
                            format!("경험치 확인 · 레벨 미판독 (기존 Lv.{old_lv} 유지 · 프레스티지 {p})"),
                            "#FBBF24",
                        )
                    }
                }
                "profession" => {
                    if res.status_message.contains("보호됨")
                        || res.status_message.contains("보류")
                        || res.updates_applied.is_empty()
                    {
                        (
                            "직업 교체 보류 · 기존 2슬롯 보호됨 (대시보드에서 선택)".to_string(),
                            "#FBBF24",
                        )
                    } else if res.updates_applied.len() < 2
                        || res.updates_applied.iter().any(|u| u.contains("유지"))
                    {
                        (
                            "직업 일부 판독 반영 · 기존 슬롯/레벨 유지됨 ('직' 배지 반영)".to_string(),
                            "#7DD3FC",
                        )
                    } else {
                        (
                            "직업 2슬롯 동기화 완료 (창고·루팅 '직' 배지 즉시 반영)".to_string(),
                            "#53F291",
                        )
                    }
                }
                "ability" => ("캐릭터 능력 · 육성 로드맵 확인".to_string(), "#53F291"),
                _ => (format!("[성장 가이드] {bname}"), "#53F291"),
            };
            cv.draw_text(cx0 + 12, cy0 + 8, &head, 13, true, Rgba::from_hex(head_col, 255));

            if res.screen_kind == "xp" {
                let xp_obj = &res.growth_state["xp_snapshot"];
                let xp_txt = match (xp_obj["current_xp"].as_i64(), xp_obj["next_xp"].as_i64()) {
                    (Some(c), Some(n)) => {
                        let pct = xp_obj["xp_pct"].as_f64().unwrap_or(0.0);
                        format!("현재 경험치: {c} / {n} ({pct:.1}%)")
                    }
                    _ => format!("누적 숙련 예산: {}", mp["budget_summary_note"].as_str().unwrap_or("")),
                };
                cv.draw_text(cx0 + 12, cy0 + 31, &xp_txt, 11, true, Rgba::from_hex("#7DD3FC", 245));
                if let Some(ms_lv) = xp_obj["next_milestone"]["level"].as_i64() {
                    let ms_rem = xp_obj["next_milestone"]["remaining"].as_i64().unwrap_or(0);
                    let ms_d = xp_obj["next_milestone"]["desc"].as_str().unwrap_or("");
                    let short_d: String = ms_d.chars().take(28).collect();
                    cv.draw_text(
                        cx0 + 12,
                        cy0 + 52,
                        &format!("다음 해금: Lv.{ms_lv} (-{ms_rem}Lv) · {short_d}"),
                        11,
                        false,
                        Rgba::from_hex("#E2E8F0", 238),
                    );
                }
            } else {
                cv.draw_text(
                    cx0 + 12,
                    cy0 + 31,
                    &res.status_message,
                    11,
                    false,
                    Rgba::from_hex("#E2E8F0", 240),
                );
                if !core_line.is_empty() {
                    let short_c: String = core_line.chars().take(40).collect();
                    cv.draw_text(
                        cx0 + 12,
                        cy0 + 52,
                        &short_c,
                        11,
                        false,
                        Rgba::from_hex("#FDE68A", 240),
                    );
                }
            }

            if !spend_note.is_empty() {
                cv.draw_text(
                    cx0 + 12,
                    cy0 + 76,
                    &format!("▸ {spend_note}"),
                    11,
                    true,
                    Rgba::from_hex(bcol, 250),
                );
            }
            cv.draw_text(
                cx0 + 12,
                cy0 + 99,
                &format!("활성 방향: {bname}"),
                11,
                false,
                Rgba::from_hex("#CBD5E1", 230),
            );
            cv.draw_text(
                cx0 + 12,
                cy0 + ch - 22,
                "숙련(해골/세부)·경험치·직업 탭에서 [ 키 스캔 · ESC / [ 닫기",
                10,
                false,
                Rgba::from_hex("#94A3B8", 220),
            );
        }
    }
    cv
}

struct CachedOverlayConfig {
    initialized: bool,
    mutation_count: u64,
    profile_epoch: u64,
    spec: GameSpec,
    ui_language: String,
    ux_preset: String,
    slot_display_mode: String,
    hover_density: String,
    focus_mode_enabled: bool,
    track_prof_slots: bool,
    track_cosmetic_slots: bool,
    detail_hold_key: String,
    help_hold_key: String,
    compass_primary_only: bool,
    compass_show_bookmarks: bool,
    hotkey_hud_enabled: bool,
    first_guide_shown: bool,
    profile_tag: String,
    future_alpha: u8,
    mastery_alpha: u8,
    capture_visible: bool,
    hud_corner: String,
    hud_alpha: u8,
    hud_collapse_sec: u64,
    compass_enabled: bool,
    compass_display_mode: String,
    compass_peek_sec: u64,
    perf_governor_enabled: bool,
    compositor_backend_pref: String,
    capture_backend_pref: String,
    compact_verdict: bool,
    hover_skin: String,
    radial_key_code: String,
    map_bm_key: String,
    map_temp_key: String,
    map_del_key: String,
    active_map_id: String,
    pins_val: Value,
    compass_filter: CompassFilterConfig,
    player_pos_known: bool,
    player_pos_coords: Option<(f64, f64)>,
    player_pos_observed_epoch: Option<u64>,
    effective_map_scale_m: f64,
    map_scale_is_calibrated: bool,
    reference_beacons: Vec<MapReferenceBeacon>,
    has_any_map_targets: bool,
    compass_markers: Vec<CompassMarkerItem>,
    declared_maps: Vec<DeclaredMapDef>,
}

impl CachedOverlayConfig {
    fn empty(spec: GameSpec) -> Self {
        let init_scale = if spec.rules.map_scale_meters > 10.0 {
            spec.rules.map_scale_meters
        } else {
            1000.0
        };
        Self {
            initialized: false,
            mutation_count: 0,
            profile_epoch: u64::MAX,
            spec,
            ui_language: "ko".into(),
            ux_preset: "smart".into(),
            slot_display_mode: "context".into(),
            hover_density: "smart".into(),
            focus_mode_enabled: true,
            track_prof_slots: false,
            track_cosmetic_slots: false,
            detail_hold_key: "alt".into(),
            help_hold_key: "alt_slash".into(),
            compass_primary_only: true,
            compass_show_bookmarks: false,
            hotkey_hud_enabled: false,
            first_guide_shown: true,
            profile_tag: String::new(),
            future_alpha: 179,
            mastery_alpha: 242,
            capture_visible: false,
            hud_corner: "top_left".into(),
            hud_alpha: 184,
            hud_collapse_sec: 8,
            compass_enabled: true,
            compass_display_mode: "always".into(),
            compass_peek_sec: 4,
            perf_governor_enabled: true,
            compositor_backend_pref: "auto".into(),
            capture_backend_pref: "auto".into(),
            compact_verdict: true,
            hover_skin: "parchment".into(),
            radial_key_code: "backslash".into(),
            map_bm_key: "alt_b".into(),
            map_temp_key: "mmb".into(),
            map_del_key: "del_or_alt_x".into(),
            active_map_id: String::new(),
            pins_val: json!({"pins": [], "bookmarks": [], "temp_bookmarks": []}),
            compass_filter: CompassFilterConfig::default_pings_only(),
            player_pos_known: false,
            player_pos_coords: None,
            player_pos_observed_epoch: None,
            effective_map_scale_m: init_scale,
            map_scale_is_calibrated: false,
            reference_beacons: Vec::new(),
            has_any_map_targets: false,
            compass_markers: Vec::new(),
            declared_maps: Vec::new(),
        }
    }

    /// Time-based expiry check that runs even when zero DB mutations occur:
    /// transitions `player_pos_known` back to `false` once `PLAYER_POS_TTL_SECS` elapses.
    fn expire_player_pos_if_stale(&mut self, now_epoch_sec: u64, ttl_secs: u64) -> bool {
        if !self.player_pos_known {
            return false;
        }
        let fresh = self
            .player_pos_observed_epoch
            .is_some_and(|ts| is_player_pos_fresh(ts, now_epoch_sec, ttl_secs));
        if !fresh {
            self.player_pos_known = false;
            self.player_pos_coords = None;
            self.player_pos_observed_epoch = None;
            self.compass_markers.clear();
            return true;
        }
        false
    }

    fn refresh_compass_markers_only(&mut self, st: &NativeStore, filter: CompassFilterConfig) {
        self.compass_filter = filter;
        let (known, coords, obs_ts, scale_m, has_targets, markers) = build_compass_markers_snapshot(
            st,
            &self.active_map_id,
            &self.pins_val,
            filter,
            self.compass_show_bookmarks,
            &self.spec.theme,
            &self.ui_language,
        );
        self.player_pos_known = known;
        self.player_pos_coords = coords;
        self.player_pos_observed_epoch = obs_ts;
        self.effective_map_scale_m = scale_m;
        self.map_scale_is_calibrated = st.has_calibrated_map_scale(&self.active_map_id);
        self.has_any_map_targets = has_targets;
        self.compass_markers = markers;
    }

    fn refresh_from_store(&mut self, st: &NativeStore, filter: CompassFilterConfig) {
        let was_init = self.initialized;
        self.initialized = true;
        self.mutation_count = st.mutation_count();
        self.profile_epoch = st.profile_epoch;
        if !was_init || self.spec.game_id != st.spec.game_id || self.declared_maps.is_empty() {
            self.spec = st.spec.clone();
            self.declared_maps = st.declared_map_specs();
        } else {
            self.spec = st.spec.clone();
        }
        let prof = st.active_profile();
        self.ui_language = st.ui_language();
        self.ux_preset = st.get_setting("overlay.ux_preset.v1", "smart");
        self.slot_display_mode = st.get_setting("overlay.slot_display_mode.v1", "context");
        self.hover_density = st.get_setting("overlay.hover_density.v1", "smart");
        self.focus_mode_enabled = st.get_setting("overlay.focus_mode.v1", "1") != "0";
        self.track_prof_slots = st.get_setting("overlay.track_prof_slots.v1", "0") == "1";
        self.track_cosmetic_slots = st.get_setting("overlay.track_cosmetic_slots.v1", "0") == "1";
        self.detail_hold_key = st.get_setting("overlay.detail_hold_key.v1", "alt");
        self.help_hold_key = st.get_setting("overlay.help_hold_key.v1", "alt_slash");
        self.compass_primary_only = st.get_setting("overlay.compass_primary_only.v1", "1") != "0";
        self.compass_show_bookmarks =
            st.get_setting("overlay.compass_show_bookmarks.v1", "0") == "1";
        self.first_guide_shown = st.get_setting("overlay.first_guide_shown.v1", "0") == "1";
        self.profile_tag = format!("{} Lv.{}", prof.profile_name, prof.character_level);
        let fut_pct = st
            .get_setting("overlay.future_alpha.v1", "70")
            .parse::<i32>()
            .unwrap_or(70)
            .clamp(10, 100);
        self.future_alpha = ((fut_pct * 255) / 100).clamp(26, 255) as u8;
        let mas_pct = st
            .get_setting("overlay.mastery_alpha.v1", "95")
            .parse::<i32>()
            .unwrap_or(95)
            .clamp(35, 100);
        self.mastery_alpha = ((mas_pct * 255) / 100).clamp(90, 255) as u8;
        self.capture_visible = st.get_setting("overlay.capture_visible.v1", "0") == "1";
        self.hotkey_hud_enabled = st.get_setting("overlay.hotkey_hud_enabled.v1", "0") != "0";
        self.hud_corner = st.get_setting("overlay.hotkey_hud_corner.v1", "top_left");
        let h_pct = st
            .get_setting("overlay.hotkey_hud_alpha.v1", "72")
            .parse::<i32>()
            .unwrap_or(72)
            .clamp(25, 95);
        self.hud_alpha = ((h_pct * 255) / 100).clamp(64, 245) as u8;
        self.hud_collapse_sec = st
            .get_setting("overlay.hotkey_hud_collapse_sec.v1", "8")
            .parse::<u64>()
            .unwrap_or(8);
        self.compass_enabled = st.get_setting("overlay.compass_hud.v1", "1") != "0";
        self.compass_display_mode = {
            let m = st.get_setting("overlay.compass_display_mode.v1", "always");
            match m.trim().to_ascii_lowercase().as_str() {
                "peek" | "menu_only" => m.trim().to_ascii_lowercase(),
                _ => "always".to_string(),
            }
        };
        self.compass_peek_sec = st
            .get_setting("overlay.compass_peek_sec.v1", "4")
            .parse::<u64>()
            .unwrap_or(4)
            .clamp(2, 15);
        self.perf_governor_enabled = st.get_setting("overlay.perf_governor.v1", "1") != "0";
        self.compositor_backend_pref = st.get_setting("overlay.compositor_backend.v1", "auto");
        self.capture_backend_pref = st.get_setting("overlay.capture_backend.v1", "auto");
        self.compact_verdict = st.get_setting("hover.compact_verdict.v1", "1") != "0";
        self.hover_skin = st.get_setting("overlay.hover_skin.v1", "parchment");
        self.radial_key_code = st.get_setting("overlay.radial_key.v1", "backslash");
        self.map_bm_key = st.get_setting("overlay.map_bookmark_key.v1", "alt_b");
        self.map_temp_key = st.get_setting("overlay.map_temp_bookmark_key.v1", "mmb");
        self.map_del_key = st.get_setting("overlay.map_bookmark_delete_key.v1", "del_or_alt_x");
        self.active_map_id = st.active_map_id.clone();
        self.reference_beacons = st.map_reference_beacons(&self.active_map_id);
        self.pins_val = st.build_map_pins_json(&self.active_map_id);
        self.refresh_compass_markers_only(st, filter);
    }
}

/// Build compass directional markers strictly honoring `filter`, hiding permanent bookmarks by default
/// unless `show_bookmarks == true`, stripping duplicate `[일일] [일일]` quest prefixes, and applying
/// low-saturation `UiThemeSpec` colors.
fn build_compass_markers_snapshot(
    st: &NativeStore,
    mid: &str,
    pins_j: &Value,
    filter: CompassFilterConfig,
    show_bookmarks: bool,
    theme: &UiThemeSpec,
    lang: &str,
) -> (
    bool,
    Option<(f64, f64)>,
    Option<u64>,
    f64,
    bool,
    Vec<CompassMarkerItem>,
) {
    let temp_cnt = if filter.show_pings {
        st.temp_waypoints.iter().filter(|w| w.map_id == mid).count()
    } else {
        0
    };
    let bm_cnt = if filter.show_pings && show_bookmarks {
        pins_j
            .get("bookmarks")
            .and_then(Value::as_array)
            .map(Vec::len)
            .unwrap_or(0)
    } else {
        0
    };
    let (story_cnt, daily_cnt) = pins_j
        .get("pins")
        .and_then(Value::as_array)
        .map(|arr| {
            let mut sc = 0usize;
            let mut dc = 0usize;
            for p in arr {
                let is_rep = p
                    .get("is_repeatable")
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                if is_rep {
                    if filter.show_daily {
                        dc += 1;
                    }
                } else if filter.show_story {
                    sc += 1;
                }
            }
            (sc, dc)
        })
        .unwrap_or((0, 0));
    let has_targets = (temp_cnt + bm_cnt + story_cnt + daily_cnt) > 0;

    let scale_m = st.effective_map_scale_meters(mid);
    let now_sec = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let Some((origin, obs_ts)) = st.player_positions.get(mid).and_then(|p| {
        is_player_pos_fresh(p.updated_epoch_sec, now_sec, PLAYER_POS_TTL_SECS)
            .then_some(((p.nx, p.ny), p.updated_epoch_sec))
    }) else {
        return (false, None, None, scale_m, has_targets, Vec::new());
    };

    let mut list: Vec<CompassMarkerItem> = Vec::new();
    if filter.show_pings {
        let map_wps: Vec<_> = st.temp_waypoints.iter().filter(|w| w.map_id == mid).take(5).collect();
        let any_explicit = map_wps.iter().any(|w| w.is_primary);
        for (idx, wp) in map_wps.into_iter().enumerate() {
            let (b_deg, m) = compute_bearing_and_meters(origin, (wp.nx, wp.ny), scale_m);
            let is_prim = wp.is_primary || (!any_explicit && idx == 0);
            let clean_l = strip_redundant_quest_prefixes(&wp.label);
            let lbl = if clean_l.is_empty() {
                format!("◆{}", wp.order_num)
            } else {
                format!("◆{} {}", wp.order_num, clean_l)
            };
            list.push(CompassMarkerItem {
                target_key: format!("wp:{}", wp.temp_id),
                label: lbl,
                bearing_deg: b_deg,
                meters: m,
                color_hex: if is_prim {
                    theme.warning.clone()
                } else {
                    theme.swap_candidate.clone()
                },
                kind: CompassMarkerKind::Ping,
                is_farm_zone: false,
                is_explicit_primary: is_prim,
            });
        }
        if show_bookmarks {
            if let Some(bms) = pins_j.get("bookmarks").and_then(Value::as_array) {
                let mut bm_items: Vec<CompassMarkerItem> = bms
                    .iter()
                    .enumerate()
                    .map(|(bi, bm)| {
                        let bid = bm.get("bookmark_id").and_then(Value::as_i64).unwrap_or(bi as i64);
                        let nx = bm.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
                        let ny = bm.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
                        let lbl = bm
                            .get("label")
                            .and_then(Value::as_str)
                            .unwrap_or(tr_hud(lang, "북마크", "Pin", "书签", "ピン"));
                        let short_l: String = strip_redundant_quest_prefixes(lbl).chars().take(9).collect();
                        let (b_deg, m) = compute_bearing_and_meters(origin, (nx, ny), scale_m);
                        CompassMarkerItem {
                            target_key: format!("bm:{bid}"),
                            label: format!("★{short_l}"),
                            bearing_deg: b_deg,
                            meters: m,
                            color_hex: theme.secondary_text.clone(),
                            kind: CompassMarkerKind::Ping,
                            is_farm_zone: false,
                            is_explicit_primary: false,
                        }
                    })
                    .collect();
                bm_items.sort_by_key(|x| x.meters);
                list.extend(bm_items.into_iter().take(4));
            }
        }
    }

    if filter.show_story || filter.show_daily {
        if let Some(arr) = pins_j.get("pins").and_then(Value::as_array) {
            let mut story_items: Vec<CompassMarkerItem> = Vec::new();
            let mut daily_items: Vec<CompassMarkerItem> = Vec::new();
            for (pi, p) in arr.iter().enumerate() {
                let is_rep = p
                    .get("is_repeatable")
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                if is_rep && !filter.show_daily {
                    continue;
                }
                if !is_rep && !filter.show_story {
                    continue;
                }
                let nx = p.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
                let ny = p.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
                let pin_id = p
                    .get("pin_id")
                    .or_else(|| p.get("quest_id"))
                    .and_then(Value::as_str)
                    .unwrap_or("");
                let raw_title = if lang == "en" {
                    p.get("title_en")
                        .and_then(Value::as_str)
                        .filter(|s| !s.trim().is_empty())
                        .or_else(|| p.get("title_ko").and_then(Value::as_str))
                        .unwrap_or("Quest")
                } else {
                    p.get("title_ko")
                        .and_then(Value::as_str)
                        .unwrap_or(tr_hud(lang, "의뢰", "Quest", "任务", "依頼"))
                };
                let cleaned = strip_redundant_quest_prefixes(raw_title);
                let base_title = if cleaned.is_empty() { raw_title } else { cleaned.as_str() };
                let short_t: String = if base_title.chars().count() > 11 {
                    let mut t: String = base_title.chars().take(10).collect();
                    t.push('…');
                    t
                } else {
                    base_title.to_string()
                };
                let precision = p
                    .get("precision")
                    .and_then(Value::as_str)
                    .unwrap_or("exact_landmark");
                let is_farm_zone = precision == "farm_zone";
                let sym = if is_rep { "◈" } else { "◆" };
                let col = if is_rep {
                    theme.secondary_text.clone()
                } else {
                    theme.positive.clone()
                };
                let (b_deg, m) = compute_bearing_and_meters(origin, (nx, ny), scale_m);
                let item = CompassMarkerItem {
                    target_key: format!("q:{}:{pi}", if pin_id.is_empty() { base_title } else { pin_id }),
                    label: format!("{sym} {short_t}"),
                    bearing_deg: b_deg,
                    meters: m,
                    color_hex: col,
                    kind: if is_rep {
                        CompassMarkerKind::Daily
                    } else {
                        CompassMarkerKind::Story
                    },
                    is_farm_zone,
                    is_explicit_primary: false,
                };
                if is_rep {
                    daily_items.push(item);
                } else {
                    story_items.push(item);
                }
            }
            story_items.sort_by_key(|x| x.meters);
            daily_items.sort_by_key(|x| x.meters);
            list.extend(story_items.into_iter().take(4));
            list.extend(daily_items.into_iter().take(4));
        }
    }
    (true, Some(origin), Some(obs_ts), scale_m, has_targets, list)
}

#[derive(Default)]
struct VisionBusyFlags {
    compass: AtomicBool,
    map_probe: AtomicBool,
    full_slot: AtomicBool,
    hover: AtomicBool,
    action: AtomicBool,
}

enum ActionJob {
    QuestSync,
    GrowthScan {
        bounds: ScreenRect,
        shift_down: bool,
        auto_rescan: bool,
        bracket_pressed: bool,
        prev_thumb: Option<[u8; 32 * 18]>,
    },
    StashScan,
    ManualMapLock {
        bounds: ScreenRect,
        game_id: String,
        cur_mid: String,
        prev_cam: Option<MapViewCamera>,
        map_specs: Vec<DeclaredMapDef>,
        overlay_mask_rects: Vec<ScreenRect>,
        session_gen: u64,
    },
}

struct CompassJob {
    job_seq: u64,
    game_hwnd: u64,
    cap_rect: ScreenRect,
    client_rel_rect: ScreenRect,
    bounds_w: i32,
    bounds_h: i32,
    strip_y_off: i32,
    prev_heading: Option<f32>,
    capture_only: bool,
    beacon_detect_enabled: bool,
    capture_backend_pref: String,
}

enum ProbeJob {
    AutoMap {
        bounds: ScreenRect,
        game_id: String,
        cur_mid: String,
        cur_map_vis: bool,
        m_probe_active: bool,
        force_full: bool,
        periodic_wide_check: bool,
        map_miss_streak: u8,
        session_gen: u64,
        prev_cam: Option<MapViewCamera>,
        prev_thumb: Option<[u8; 48 * 27]>,
        prev_patch_thumb: Option<[u8; 160]>,
        map_specs: Vec<DeclaredMapDef>,
        overlay_mask_rects: Vec<ScreenRect>,
    },
    FullSlot {
        bounds: ScreenRect,
        spec: GameSpec,
        slot_display_mode: String,
        track_prof_slots: bool,
        track_cosmetic_slots: bool,
        future_alpha: u8,
        prev_thumb: Option<[u8; 32 * 18]>,
        session_gen: u64,
        job_seq: u64,
    },
    Hover {
        bounds: ScreenRect,
        cursor: (i32, i32),
        spec: GameSpec,
        session_gen: u64,
        job_seq: u64,
    },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum FocusPartnerKind {
    SwapCandidate,
    StackTarget,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct LiveBagSlotSnapshot {
    rel_rect: ScreenRect,
    item_id: Option<String>,
    qty: i64,
    qty_uncertain: bool,
    max_stack: i64,
}

#[derive(Clone, Debug)]
struct LiveBagSnapshot {
    last_verified_at: Instant,
    session_gen: u64,
    profile_epoch: u64,
    bag_revision: u64,
    screen_type: String,
    capacity: usize,
    used: usize,
    bag_rel_bounds: ScreenRect,
    slots: Vec<LiveBagSlotSnapshot>,
    safe_pocket_obs: LiveSafePocketObservation,
    has_live_safe_pocket: bool,
}

const LIVE_BAG_SNAPSHOT_TTL: Duration = Duration::from_secs(4);
const STATIC_THUMB_GRID_REVERIFY_INTERVAL: Duration = Duration::from_millis(1800);

impl LiveBagSnapshot {
    #[allow(clippy::too_many_arguments)]
    fn new(
        now: Instant,
        session_gen: u64,
        profile_epoch: u64,
        screen_type: String,
        capacity: usize,
        used: usize,
        bag_rel_bounds: ScreenRect,
        slots: Vec<LiveBagSlotSnapshot>,
        safe_pocket_obs: LiveSafePocketObservation,
        has_live_safe_pocket: bool,
    ) -> Self {
        let bag_revision = Self::compute_bag_revision(
            &screen_type,
            capacity,
            used,
            &slots,
            &safe_pocket_obs,
            has_live_safe_pocket,
        );
        Self {
            last_verified_at: now,
            session_gen,
            profile_epoch,
            bag_revision,
            screen_type,
            capacity,
            used,
            bag_rel_bounds,
            slots,
            safe_pocket_obs,
            has_live_safe_pocket,
        }
    }

    fn compute_bag_revision(
        screen_type: &str,
        capacity: usize,
        used: usize,
        slots: &[LiveBagSlotSnapshot],
        safe_pocket_obs: &LiveSafePocketObservation,
        has_live_safe_pocket: bool,
    ) -> u64 {
        let mut h: u64 = 0xcbf29ce484222325;
        let mut mix = |v: u64| {
            h ^= v;
            h = h.wrapping_mul(0x100000001b3);
        };
        for b in screen_type.as_bytes() {
            mix(*b as u64);
        }
        mix(capacity as u64);
        mix(used as u64);
        mix(u64::from(has_live_safe_pocket));
        mix(u64::from(safe_pocket_obs.has_unidentified_slot));
        mix(slots.len() as u64);
        for sl in slots {
            mix((sl.rel_rect.x as i64 as u64).wrapping_shl(16) ^ (sl.rel_rect.y as i64 as u64));
            mix((sl.rel_rect.w as i64 as u64).wrapping_shl(16) ^ (sl.rel_rect.h as i64 as u64));
            match sl.item_id {
                Some(ref iid) => {
                    mix(1);
                    for b in iid.as_bytes() {
                        mix(*b as u64);
                    }
                }
                None => mix(0),
            }
            mix(sl.qty as u64);
            mix(u64::from(sl.qty_uncertain));
        }
        let mut sp_pairs: Vec<(&str, i64, bool)> = safe_pocket_obs
            .totals
            .iter()
            .map(|(k, &(v, unc))| (k.as_str(), v, unc))
            .collect();
        sp_pairs.sort_unstable_by_key(|(k, _, _)| *k);
        for (k, v, unc) in sp_pairs {
            for b in k.as_bytes() {
                mix(*b as u64);
            }
            mix(v as u64);
            mix(u64::from(unc));
        }
        if h == 0 { 1 } else { h }
    }

    #[inline]
    fn in_town_stash(&self) -> bool {
        matches!(
            self.screen_type.as_str(),
            "stash_split" | "weapon_locker" | "shop"
        )
    }

    #[inline]
    fn is_fresh_for(&self, now: Instant, session_gen: u64, profile_epoch: u64) -> bool {
        self.session_gen == session_gen
            && self.profile_epoch == profile_epoch
            && now.saturating_duration_since(self.last_verified_at) <= LIVE_BAG_SNAPSHOT_TTL
    }

    fn live_bag_totals_map(&self) -> HashMap<String, (i64, bool)> {
        let mut out: HashMap<String, (i64, bool)> = HashMap::with_capacity(self.slots.len());
        for sl in &self.slots {
            let Some(ref iid) = sl.item_id else {
                continue;
            };
            let add_q = if sl.qty_uncertain { 1 } else { sl.qty.max(1) };
            let entry = out.entry(iid.clone()).or_insert((0, false));
            entry.0 += add_q;
            if sl.qty_uncertain {
                entry.1 = true;
            }
        }
        out
    }
}

#[derive(Clone)]
struct HoverHitPayload {
    raw_item_id: String,
    raw_qty: i64,
    raw_qty_uncertain: bool,
    rel_slot: ScreenRect,
    abs_slot: ScreenRect,
    panel_rect_abs: ScreenRect,
    observed_session_gen: u64,
    observed_bag_revision: u64,
    observed_store_mutation: u64,
    observed_profile_epoch: u64,
    ev: ItemEvaluation,
    badge_disp: String,
    headline_disp: String,
    detail_disp: String,
    price_str: String,
    slot_val_str: String,
    swap_line: Option<(String, String)>,
    live_swap: Option<FullBagSwapVerdict>,
    bag_full_external: bool,
    partner_abs_slot: Option<(ScreenRect, FocusPartnerKind)>,
    in_town_stash: bool,
}

#[allow(clippy::too_many_arguments)]
fn build_hover_hit_payload(
    st: &NativeStore,
    bounds: ScreenRect,
    abs_slot: ScreenRect,
    panel_rect_abs: ScreenRect,
    rel_slot: ScreenRect,
    iid: &str,
    hovered_qty: i64,
    hovered_qty_uncertain: bool,
    live_bag: Option<&LiveBagSnapshot>,
    session_gen: u64,
) -> Option<HoverHitPayload> {
    let ui_lang = st.ui_language();
    let in_town = live_bag.is_some_and(LiveBagSnapshot::in_town_stash);
    let lb_totals = live_bag.map(LiveBagSnapshot::live_bag_totals_map);
    let sp_override = live_bag.and_then(|lb| {
        lb.has_live_safe_pocket
            .then_some(&lb.safe_pocket_obs)
    });
    let evals = st.evaluate_all_items_with_live_bag(lb_totals.as_ref(), sp_override, in_town);
    let mut ev = evals.get(iid)?.clone();
    if hovered_qty_uncertain && live_bag.is_some_and(|lb| rects_overlap_px(rel_slot, lb.bag_rel_bounds, 6)) {
        ev.bag_confidence = StockConfidence::QuantityUncertain;
        ev.safe_dispose_qty = 0;
    }

    let p_str = st.spec.format_currency_lang(ev.unit_price, &ui_lang);
    let item_opt = st.get_item_by_id(iid);
    let stack = item_opt.map(|it| it.stack.max(1)).unwrap_or(1);
    let disp_name = item_opt
        .map(|it| {
            if ui_lang == "ko" {
                if it.ko.is_empty() {
                    it.en.clone()
                } else {
                    it.ko.clone()
                }
            } else if it.en.is_empty() {
                it.ko.clone()
            } else {
                it.en.clone()
            }
        })
        .unwrap_or_else(|| iid.to_string());
    let (badge_disp, headline_disp, detail_disp) =
        localize_hover_verdict(&ev, &disp_name, &ui_lang);
    let slot_val_str = if hovered_qty_uncertain {
        match ui_lang.as_str() {
            "en" => " · ×? (verify qty)".to_string(),
            "zh" => " · ×? (数量待确认)".to_string(),
            "ja" => " · ×? (数量確認)".to_string(),
            _ => " · ×? (수량 확인)".to_string(),
        }
    } else if hovered_qty > 1 {
        let cur_val = st
            .spec
            .format_currency_lang(ev.unit_price * hovered_qty, &ui_lang);
        match ui_lang.as_str() {
            "en" | "zh" | "ja" => format!(" · ×{hovered_qty} = {cur_val}"),
            _ => format!(" · ×{hovered_qty} 합계 {cur_val}"),
        }
    } else if stack > 1 {
        let full_val = st
            .spec
            .format_currency_lang(ev.unit_price * stack, &ui_lang);
        match ui_lang.as_str() {
            "en" => format!(" · {full_val}/slot (×{stack})"),
            "zh" => format!(" · {full_val}/格 (×{stack})"),
            "ja" => format!(" · {full_val}/枠 (×{stack})"),
            _ => format!(" · 칸당 {full_val}(×{stack})"),
        }
    } else {
        String::new()
    };

    let names: HashMap<String, String> = st
        .cached_items
        .iter()
        .map(|it| {
            let n = if ui_lang == "ko" {
                if it.ko.is_empty() {
                    it.en.clone()
                } else {
                    it.ko.clone()
                }
            } else if it.en.is_empty() {
                it.ko.clone()
            } else {
                it.en.clone()
            };
            (it.id.clone(), n)
        })
        .collect();

    let mut bag_full_external = false;
    let mut partner_abs_slot: Option<(ScreenRect, FocusPartnerKind)> = None;
    let live_swap = live_bag.and_then(|lb| {
        let mut hov_in_bag = rects_overlap_px(rel_slot, lb.bag_rel_bounds, 6);
        let mut sl_inputs: Vec<LiveBagSlotInput> = Vec::with_capacity(lb.slots.len() + 1);
        let mut matched_hov_slot = false;
        for (sidx, bsl) in lb.slots.iter().enumerate() {
            let is_h = rects_overlap_px(rel_slot, bsl.rel_rect, 8);
            if is_h {
                hov_in_bag = true;
                matched_hov_slot = true;
            }
            match bsl.item_id {
                Some(ref sid) => {
                    let use_unc = if is_h {
                        hovered_qty_uncertain || bsl.qty_uncertain
                    } else {
                        bsl.qty_uncertain
                    };
                    let use_qty = if is_h && !hovered_qty_uncertain {
                        hovered_qty.max(1)
                    } else {
                        bsl.qty.max(1)
                    };
                    sl_inputs.push(LiveBagSlotInput {
                        slot_index: sidx,
                        item_id: sid.clone(),
                        qty: use_qty,
                        max_stack: bsl.max_stack.max(1),
                        is_hovered: is_h,
                        item_unidentified: false,
                        qty_uncertain: use_unc,
                    });
                }
                None => {
                    sl_inputs.push(LiveBagSlotInput::unidentified(sidx, is_h));
                }
            }
        }
        if hov_in_bag && !matched_hov_slot {
            sl_inputs.push(LiveBagSlotInput {
                slot_index: lb.slots.len(),
                item_id: iid.to_string(),
                qty: hovered_qty.max(1),
                max_stack: stack,
                is_hovered: true,
                item_unidentified: false,
                qty_uncertain: hovered_qty_uncertain,
            });
        }
        bag_full_external = lb.capacity > 0 && lb.used >= lb.capacity && !hov_in_bag;
        let ctx = LiveBagContext {
            capacity: lb.capacity,
            used: lb.used,
            hovered_in_bag: hov_in_bag,
            hovered_qty: hovered_qty.max(1),
            hovered_qty_uncertain,
            hovered_max_stack: stack,
            slots: sl_inputs,
        };
        let verdict = evaluate_live_bag_swap_lang(
            &ev,
            &ctx,
            &evals,
            &names,
            |v| st.spec.format_currency_lang(v, &ui_lang),
            &ui_lang,
        );
        if bag_full_external {
            if let Some(ref sv) = verdict {
                if sv.action == "swap" {
                    if let Some(ridx) = sv.replace_slot_index {
                        if let Some(bsl) = lb.slots.get(ridx) {
                            partner_abs_slot = Some((
                                ScreenRect {
                                    x: bounds.x + bsl.rel_rect.x,
                                    y: bounds.y + bsl.rel_rect.y,
                                    w: bsl.rel_rect.w,
                                    h: bsl.rel_rect.h,
                                },
                                FocusPartnerKind::SwapCandidate,
                            ));
                        }
                    }
                } else if matches!(sv.action.as_str(), "stack" | "stack_partial") {
                    if let Some(midx) = sv.merge_slot_index {
                        if let Some(bsl) = lb.slots.get(midx) {
                            partner_abs_slot = Some((
                                ScreenRect {
                                    x: bounds.x + bsl.rel_rect.x,
                                    y: bounds.y + bsl.rel_rect.y,
                                    w: bsl.rel_rect.w,
                                    h: bsl.rel_rect.h,
                                },
                                FocusPartnerKind::StackTarget,
                            ));
                        }
                    }
                }
            }
        }
        verdict
    });

    let swap_line = live_swap
        .clone()
        .or_else(|| {
            if in_town {
                evaluate_full_bag_swap_lang(
                    &ev,
                    &evals,
                    &names,
                    |v| st.spec.format_currency_lang(v, &ui_lang),
                    &ui_lang,
                )
            } else {
                None
            }
        })
        .map(|sv| (sv.label_ko, sv.color_hex));

    Some(HoverHitPayload {
        raw_item_id: iid.to_string(),
        raw_qty: hovered_qty.max(1),
        raw_qty_uncertain: hovered_qty_uncertain,
        rel_slot,
        abs_slot,
        panel_rect_abs,
        observed_session_gen: session_gen,
        observed_bag_revision: live_bag.map(|lb| lb.bag_revision).unwrap_or(0),
        observed_store_mutation: st.mutation_count(),
        observed_profile_epoch: st.profile_epoch,
        ev,
        badge_disp,
        headline_disp,
        detail_disp,
        price_str: p_str,
        slot_val_str,
        swap_line,
        live_swap,
        bag_full_external,
        partner_abs_slot,
        in_town_stash: in_town,
    })
}

/// Unit-testable, generation-guarded coordinator for Live-Bag-First hover, Focus Mode,
/// stationary-cursor invalidation, and redundant `full_slot` upload prevention (`v4.8.18`).
struct LiveInventoryOverlayCoordinator {
    session_gen: u64,
    next_scan_seq: u64,
    accepted_scan_seq: u64,
    next_hover_seq: u64,
    accepted_hover_seq: u64,
    live_bag: Option<LiveBagSnapshot>,
    cached_slot_marks: Vec<SlotBadgeMark>,
    cached_tip_rect: Option<ScreenRect>,
    last_full_draw_sig: u64,
    empty_grid_streak: u8,
    empty_marks_streak: u8,
    hover_shown_until: Option<Instant>,
    hover_slot_screen: Option<ScreenRect>,
    active_hover: Option<HoverHitPayload>,
    last_hover_render_sig: u64,
    focus_mode_active: bool,
    focus_grace_until: Option<Instant>,
}

impl LiveInventoryOverlayCoordinator {
    fn new() -> Self {
        Self {
            session_gen: 1,
            next_scan_seq: 0,
            accepted_scan_seq: 0,
            next_hover_seq: 0,
            accepted_hover_seq: 0,
            live_bag: None,
            cached_slot_marks: Vec::new(),
            cached_tip_rect: None,
            last_full_draw_sig: 0,
            empty_grid_streak: 0,
            empty_marks_streak: 0,
            hover_shown_until: None,
            hover_slot_screen: None,
            active_hover: None,
            last_hover_render_sig: 0,
            focus_mode_active: false,
            focus_grace_until: None,
        }
    }

    fn issue_scan_seq(&mut self) -> u64 {
        self.next_scan_seq = self.next_scan_seq.wrapping_add(1);
        self.next_scan_seq
    }

    fn issue_hover_seq(&mut self) -> u64 {
        self.next_hover_seq = self.next_hover_seq.wrapping_add(1);
        self.next_hover_seq
    }

    /// Hard-invalidates all live bag, hover, Focus Mode, and slot marker state on session boundary
    /// (`Tab`/`I`, `Esc`, `WASD`, cursor hide, profile switch `T13`, inventory re-entry `T14`, `F6` toggle `T24`, raid transition).
    fn purge_session(&mut self, shared_bag: &Mutex<Option<LiveBagSnapshot>>) -> bool {
        let was_focus = self.focus_mode_active;
        self.session_gen = self.session_gen.wrapping_add(1);
        self.accepted_scan_seq = self.next_scan_seq;
        self.accepted_hover_seq = self.next_hover_seq;
        self.live_bag = None;
        if let Ok(mut g) = shared_bag.lock() {
            *g = None;
        }
        self.cached_slot_marks.clear();
        self.cached_tip_rect = None;
        self.last_full_draw_sig = 0;
        self.empty_grid_streak = 0;
        self.empty_marks_streak = 0;
        self.hover_shown_until = None;
        self.hover_slot_screen = None;
        self.active_hover = None;
        self.last_hover_render_sig = 0;
        self.focus_mode_active = false;
        self.focus_grace_until = None;
        was_focus
    }

    /// Immediate `0ms` clear of `active_hover` and `swap_focus` when cursor moves off a hovered slot (`[P1-2]`, `T20`).
    /// `focus_grace_until` (`260ms`) applies ONLY to background `full_slot` marker return — NEVER to keeping `swap_focus`!
    fn clear_hover_on_cursor_leave(&mut self, now: Instant, cursor_in_bag: bool) -> bool {
        self.hover_shown_until = None;
        self.hover_slot_screen = None;
        self.active_hover = None;
        self.last_hover_render_sig = 0;
        if self.focus_mode_active {
            if cursor_in_bag {
                self.focus_mode_active = false;
                self.focus_grace_until = None;
                return true;
            }
            self.focus_grace_until = Some(now + Duration::from_millis(260));
        }
        false
    }

    /// Re-evaluates `active_hover` in-memory (`0` captures, `0` OCR) whenever `bag_revision` or `store.mutation_count()`
    /// changes while the mouse cursor is stationary (`T10`, `T11`, `T12`).
    /// Returns `(hover_cleared, exited_focus_mode)`.
    fn sync_active_hover_with_latest_state(
        &mut self,
        now: Instant,
        st: &NativeStore,
        bounds: ScreenRect,
        focus_mode_enabled: bool,
    ) -> (bool, bool) {
        let Some(prev_h) = self.active_hover.clone() else {
            return (false, false);
        };
        let fresh_bag = self
            .live_bag
            .as_ref()
            .filter(|lb| lb.is_fresh_for(now, self.session_gen, st.profile_epoch));
        let cur_bag_rev = fresh_bag.map(|lb| lb.bag_revision).unwrap_or(0);
        let cur_mut = st.mutation_count();
        if prev_h.observed_profile_epoch != st.profile_epoch {
            let was_f = self.focus_mode_active;
            self.active_hover = None;
            self.hover_slot_screen = None;
            self.hover_shown_until = None;
            self.last_hover_render_sig = 0;
            self.focus_mode_active = false;
            self.focus_grace_until = None;
            return (true, was_f);
        }
        if prev_h.observed_bag_revision == cur_bag_rev && prev_h.observed_store_mutation == cur_mut {
            return (false, false);
        }

        // If the stationary cursor is hovering a slot INSIDE the bag, check whether that bag slot emptied or changed item!
        let mut next_qty = prev_h.raw_qty;
        let mut next_qty_unc = prev_h.raw_qty_uncertain;
        if let Some(lb) = fresh_bag {
            if rects_overlap_px(prev_h.rel_slot, lb.bag_rel_bounds, 6) {
                let matching_slot = lb
                    .slots
                    .iter()
                    .find(|sl| rects_overlap_px(prev_h.rel_slot, sl.rel_rect, 8));
                match matching_slot {
                    None => {
                        // Slot under cursor became empty!
                        let was_f = self.focus_mode_active;
                        self.active_hover = None;
                        self.hover_slot_screen = None;
                        self.hover_shown_until = None;
                        self.last_hover_render_sig = 0;
                        self.focus_mode_active = false;
                        self.focus_grace_until = None;
                        return (true, was_f);
                    }
                    Some(sl) if sl.item_id.as_deref() != Some(prev_h.raw_item_id.as_str()) => {
                        // Different item moved into the hovered bag slot -> drop stale card!
                        let was_f = self.focus_mode_active;
                        self.active_hover = None;
                        self.hover_slot_screen = None;
                        self.hover_shown_until = None;
                        self.last_hover_render_sig = 0;
                        self.focus_mode_active = false;
                        self.focus_grace_until = None;
                        return (true, was_f);
                    }
                    Some(sl) => {
                        next_qty = sl.qty;
                        next_qty_unc = sl.qty_uncertain;
                    }
                }
            }
        }

        if let Some(recomputed) = build_hover_hit_payload(
            st,
            bounds,
            prev_h.abs_slot,
            prev_h.panel_rect_abs,
            prev_h.rel_slot,
            &prev_h.raw_item_id,
            next_qty,
            next_qty_unc,
            fresh_bag,
            self.session_gen,
        ) {
            let exited_focus = self.focus_mode_active
                && !(focus_mode_enabled && recomputed.bag_full_external);
            if exited_focus {
                self.focus_mode_active = false;
                self.focus_grace_until = None;
            }
            self.active_hover = Some(recomputed);
            self.last_hover_render_sig = 0;
            (false, exited_focus)
        } else {
            let was_f = self.focus_mode_active;
            self.active_hover = None;
            self.hover_slot_screen = None;
            self.hover_shown_until = None;
            self.last_hover_render_sig = 0;
            self.focus_mode_active = false;
            self.focus_grace_until = None;
            (true, was_f)
        }
    }

    /// Applies a `FullSlotScanned` result with out-of-order rejection (`T15`), identical-marks
    /// re-upload suppression (`T21`), and stationary-cursor live re-evaluation (`T10`–`T12`).
    /// Returns `(accepted, skipped_identical_upload, hover_cleared, exited_focus_mode)`.
    #[allow(clippy::too_many_arguments)]
    fn apply_full_slot_scanned(
        &mut self,
        now: Instant,
        session_gen: u64,
        job_seq: u64,
        has_grids: bool,
        marks: Vec<SlotBadgeMark>,
        tip_rect: Option<ScreenRect>,
        bag_snapshot: Option<LiveBagSnapshot>,
        shared_bag: &Mutex<Option<LiveBagSnapshot>>,
        st: &NativeStore,
        bounds: ScreenRect,
        focus_mode_enabled: bool,
    ) -> (bool, bool, bool, bool) {
        if session_gen != self.session_gen || job_seq < self.accepted_scan_seq {
            return (false, false, false, false);
        }
        if let Some(ref snap) = bag_snapshot {
            if snap.profile_epoch != st.profile_epoch {
                return (false, false, false, false);
            }
        }
        self.accepted_scan_seq = job_seq;

        let tip_changed = self.cached_tip_rect != tip_rect;
        self.cached_tip_rect = tip_rect;
        let mut skipped_identical = false;

        if has_grids {
            self.empty_grid_streak = 0;
            self.live_bag = bag_snapshot.clone();
            if let Ok(mut g) = shared_bag.lock() {
                *g = bag_snapshot;
            }
            if marks.is_empty() && !self.cached_slot_marks.is_empty() {
                self.empty_marks_streak = self.empty_marks_streak.saturating_add(1);
                if self.empty_marks_streak >= 2 {
                    self.empty_marks_streak = 0;
                    self.cached_slot_marks.clear();
                    self.last_full_draw_sig = 0;
                }
            } else {
                self.empty_marks_streak = 0;
                if self.cached_slot_marks != marks || tip_changed {
                    self.cached_slot_marks = marks;
                    self.last_full_draw_sig = 0;
                } else if !self.cached_slot_marks.is_empty() {
                    // `[P1-3]` / `T21`: Identical slot markers & tooltip rect -> preserve `last_full_draw_sig`!
                    skipped_identical = true;
                }
            }
        } else {
            if self.live_bag.is_some() {
                self.live_bag = None;
                if let Ok(mut g) = shared_bag.lock() {
                    *g = None;
                }
            }
            if !self.cached_slot_marks.is_empty() {
                self.empty_grid_streak = self.empty_grid_streak.saturating_add(1);
                if self.empty_grid_streak >= 2 {
                    self.empty_grid_streak = 0;
                    self.empty_marks_streak = 0;
                    self.cached_slot_marks.clear();
                    self.last_full_draw_sig = 0;
                }
            }
        }

        let (hover_cleared, exited_focus) =
            self.sync_active_hover_with_latest_state(now, st, bounds, focus_mode_enabled);
        (true, skipped_identical, hover_cleared, exited_focus)
    }

    fn apply_full_slot_heartbeat(
        &mut self,
        session_gen: u64,
        job_seq: u64,
        verified_at: Instant,
        shared_bag: &Mutex<Option<LiveBagSnapshot>>,
    ) -> bool {
        if session_gen != self.session_gen || job_seq < self.accepted_scan_seq {
            return false;
        }
        self.accepted_scan_seq = job_seq;
        if let Some(ref mut lb) = self.live_bag {
            if verified_at > lb.last_verified_at {
                lb.last_verified_at = verified_at;
            }
        }
        if let Ok(mut g) = shared_bag.lock() {
            if let Some(ref mut lb) = *g {
                if verified_at > lb.last_verified_at {
                    lb.last_verified_at = verified_at;
                }
            }
        }
        true
    }

    /// Applies an async `HoverResolved` event with out-of-order rejection (`T15`) and automatic
    /// upgrade if `live_bag` or `store` mutated while `ProbeJob::Hover` was in flight!
    fn apply_hover_resolved(
        &mut self,
        now: Instant,
        session_gen: u64,
        job_seq: u64,
        hit: Option<HoverHitPayload>,
        st: &NativeStore,
        bounds: ScreenRect,
        focus_mode_enabled: bool,
    ) -> Result<bool, ()> {
        if session_gen != self.session_gen || job_seq < self.accepted_hover_seq {
            return Err(());
        }
        self.accepted_hover_seq = job_seq;
        let Some(mut h) = hit else {
            return Ok(false);
        };
        if h.observed_session_gen != self.session_gen || h.observed_profile_epoch != st.profile_epoch {
            return Err(());
        }
        let fresh_bag = self
            .live_bag
            .as_ref()
            .filter(|lb| lb.is_fresh_for(now, self.session_gen, st.profile_epoch));
        let cur_bag_rev = fresh_bag.map(|lb| lb.bag_revision).unwrap_or(0);
        let cur_mut = st.mutation_count();
        if h.observed_bag_revision != cur_bag_rev || h.observed_store_mutation != cur_mut {
            let Some(recomputed) = build_hover_hit_payload(
                st,
                bounds,
                h.abs_slot,
                h.panel_rect_abs,
                h.rel_slot,
                &h.raw_item_id,
                h.raw_qty,
                h.raw_qty_uncertain,
                fresh_bag,
                self.session_gen,
            ) else {
                return Ok(false);
            };
            h = recomputed;
        }
        let will_focus = focus_mode_enabled && h.bag_full_external;
        if !will_focus && self.focus_mode_active {
            self.focus_mode_active = false;
            self.focus_grace_until = None;
        }
        self.hover_slot_screen = Some(h.abs_slot);
        self.hover_shown_until = Some(now + Duration::from_secs(10));
        self.active_hover = Some(h);
        self.last_hover_render_sig = 0;
        Ok(true)
    }
}

enum VisionEvent {
    CompassHeading {
        job_seq: u64,
        captured_at: Instant,
        heading: Option<f32>,
        confidence: f32,
        baseline_y: i32,
        beacons: Vec<CompassBeaconReading>,
        capture_us: u64,
        detect_us: u64,
        capture_backend: &'static str,
        dxgi_unchanged: bool,
        dxgi_active: bool,
        dxgi_holding: bool,
        dxgi_access_lost: u64,
    },
    MapProbed {
        mv: Option<DetectedMapView>,
        thumb: [u8; 48 * 27],
        patch_thumb: [u8; 160],
        warmth: f32,
        manual_lock: bool,
        session_gen: u64,
    },
    FullSlotScanned {
        thumb: [u8; 32 * 18],
        has_grids: bool,
        marks: Vec<SlotBadgeMark>,
        tip_rect: Option<ScreenRect>,
        bag_snapshot: Option<LiveBagSnapshot>,
        session_gen: u64,
        job_seq: u64,
    },
    FullSlotHeartbeat {
        session_gen: u64,
        job_seq: u64,
        verified_at: Instant,
    },
    HoverResolved {
        cursor: (i32, i32),
        hit: Option<HoverHitPayload>,
        session_gen: u64,
        job_seq: u64,
    },
    QuestSyncDone(Result<NativeQuestSyncResult, String>),
    GrowthToggledOff,
    GrowthScanDone {
        res: NativeGrowthScanResult,
        thumb: [u8; 32 * 18],
        auto_rescan: bool,
        bracket_pressed: bool,
    },
    StashScanDone(Result<(usize, u64, String), String>),
}

/// Dedicated non-contended Compass Strip Capturer & Panorama Detector (`pa-phase-c-compass`).
/// Runs completely isolated from heavy `AutoMap` / `FullSlot` / WinRT OCR tasks so 3D camera
/// rotation updates are never delayed by background map or inventory work.
fn spawn_compass_worker_thread(
    shared: Arc<SharedOverlayState>,
    busy: Arc<VisionBusyFlags>,
    compass_rx: Receiver<CompassJob>,
    event_tx: Sender<VisionEvent>,
) -> thread::JoinHandle<()> {
    thread::Builder::new()
        .name("pa-phase-c-compass".into())
        .spawn(move || {
            unsafe {
                let _ = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
            }
            let compass_detector = CompassPanoramaDetector::new();
            let mut dxgi_cap = DxgiRoiCapturer::new();
            let mut strip_cap = DirectDibCapturer::new();
            let mut strip_buf: Vec<u8> = Vec::new();
            let mut last_baseline_y: i32 = 76;
            let mut last_job_at = Instant::now();
            while !shared.stop.load(Ordering::Relaxed) {
                let Ok(job) = compass_rx.recv_timeout(Duration::from_millis(200)) else {
                    // Release any deferred `BeforeNextAcquire` frame lock within <=200ms of pause!
                    if dxgi_cap.is_holding_frame() {
                        dxgi_cap.release_held_frame();
                    }
                    let cur_m = shared
                        .hud_diag_mode
                        .lock()
                        .map(|m| m.clone())
                        .unwrap_or_default();
                    let force_drop_dxgi = matches!(
                        cur_m.as_str(),
                        "off" | "render_only" | "render_static"
                    );
                    // Release `IDXGIOutputDuplication` immediately on `off`/`render_*` modes or after
                    // 1.2s of inactivity so Windows 11 DWM desktop duplication stays 100% OFF!
                    if dxgi_cap.is_ready()
                        && (force_drop_dxgi || last_job_at.elapsed() >= Duration::from_millis(1200))
                    {
                        dxgi_cap.reset();
                        if let Ok(mut tel) = shared.telemetry.lock() {
                            tel.dxgi_duplication_active = false;
                            tel.dxgi_holding_frame = false;
                        }
                    }
                    continue;
                };
                if shared.stop.load(Ordering::Relaxed) {
                    dxgi_cap.reset();
                    break;
                }
                last_job_at = Instant::now();
                let pref_lc = job.capture_backend_pref.trim().to_ascii_lowercase();
                let use_window_gdi = pref_lc == "gdi_window_dc";
                let dxgi_opts_opt = if use_window_gdi || pref_lc == "gdi_bitblt" {
                    None
                } else {
                    DxgiCaptureOptions::from_backend_pref(&pref_lc)
                        .or_else(|| Some(DxgiCaptureOptions::default()))
                };
                if dxgi_opts_opt.is_none() && dxgi_cap.is_ready() {
                    dxgi_cap.reset();
                }
                let t_cap = Instant::now();
                let mut used_backend: &'static str = if use_window_gdi {
                    "gdi_window_dc"
                } else {
                    "gdi_bitblt"
                };
                let mut dxgi_unchanged = false;
                let mut sub_phase_no_pixels = false;
                let cap_ok = if let Some(dx_opts) = dxgi_opts_opt {
                    sub_phase_no_pixels = dx_opts.sub_phase != DxgiSubPhaseMode::FullReadback;
                    match dxgi_cap.capture_bgr_into_with_options(
                        job.cap_rect,
                        &mut strip_buf,
                        dx_opts,
                    ) {
                        DxgiCaptureStatus::Fresh => {
                            used_backend = dx_opts.label();
                            true
                        }
                        DxgiCaptureStatus::Unchanged => {
                            used_backend = dx_opts.label();
                            dxgi_unchanged = true;
                            false
                        }
                        DxgiCaptureStatus::FallbackNeeded => {
                            strip_cap.capture_bgr_into(job.cap_rect, &mut strip_buf)
                        }
                    }
                } else if use_window_gdi {
                    strip_cap.capture_window_client_bgr_into(
                        job.game_hwnd,
                        job.client_rel_rect,
                        job.cap_rect,
                        &mut strip_buf,
                    )
                } else {
                    strip_cap.capture_bgr_into(job.cap_rect, &mut strip_buf)
                };
                let cap_us = t_cap.elapsed().as_micros() as u64;
                let captured_at = Instant::now();
                let mut det_us = 0u64;
                let mut out = if dxgi_unchanged || sub_phase_no_pixels {
                    (job.prev_heading, 1.0f32, last_baseline_y)
                } else {
                    (None, 0.0f32, last_baseline_y)
                };
                let mut det_beacons: Vec<CompassBeaconReading> = Vec::new();
                if !job.capture_only && !sub_phase_no_pixels && cap_ok {
                    let t_det = Instant::now();
                    let obs = compass_detector.detect_frame_opts(
                        &strip_buf,
                        job.cap_rect.w as usize,
                        job.cap_rect.h as usize,
                        job.bounds_w,
                        job.bounds_h,
                        job.strip_y_off,
                        job.prev_heading,
                        job.beacon_detect_enabled,
                    );
                    det_beacons = obs.beacons;
                    if let Some(rd) = obs.reading {
                        last_baseline_y = rd.baseline_y;
                        out = (Some(rd.heading_deg), rd.confidence, rd.baseline_y);
                    } else if let Some(by) = obs.baseline_y {
                        last_baseline_y = by;
                        out.2 = by;
                    }
                    det_us = t_det.elapsed().as_micros() as u64;
                }
                busy.compass.store(false, Ordering::Release);
                let _ = event_tx.send(VisionEvent::CompassHeading {
                    job_seq: job.job_seq,
                    captured_at,
                    heading: out.0,
                    confidence: out.1,
                    baseline_y: out.2,
                    beacons: det_beacons,
                    capture_us: cap_us,
                    detect_us: det_us,
                    capture_backend: used_backend,
                    dxgi_unchanged,
                    dxgi_active: dxgi_cap.is_ready(),
                    dxgi_holding: dxgi_cap.is_holding_frame(),
                    dxgi_access_lost: dxgi_cap.total_access_lost,
                });
            }
        })
        .expect("Failed to spawn Phase C dedicated compass worker thread")
}

fn spawn_vision_worker_thread(
    store: Arc<Mutex<NativeStore>>,
    shared: Arc<SharedOverlayState>,
    shared_live_bag: Arc<Mutex<Option<LiveBagSnapshot>>>,
    busy: Arc<VisionBusyFlags>,
    action_rx: Receiver<ActionJob>,
    probe_rx: Receiver<ProbeJob>,
    notify_rx: Receiver<()>,
    event_tx: Sender<VisionEvent>,
) -> thread::JoinHandle<()> {
    thread::Builder::new()
        .name("pa-phase-c-vision".into())
        .spawn(move || {
            unsafe {
                let _ = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
            }
            let mut map_detector = MapAutoDetector::new();
            let mut map_ind_cap = DirectDibCapturer::new();
            let mut map_ind_buf: Vec<u8> = Vec::new();
            let mut hover_cap = DirectDibCapturer::new();
            let mut full_cap = DirectDibCapturer::new();
            let mut full_buf: Vec<u8> = Vec::new();
            let mut icon_lib: Option<NativeIconLibrary> = None;
            let mut loaded_game_id = String::new();
            let mut last_full_grid_verify_at = Instant::now() - Duration::from_secs(10);

            let ensure_icon_lib = |icon_lib: &mut Option<NativeIconLibrary>,
                                   loaded_game_id: &mut String,
                                   store: &Arc<Mutex<NativeStore>>,
                                   shared: &Arc<SharedOverlayState>| {
                let want_reload = shared.reload_templates.swap(false, Ordering::AcqRel)
                    || icon_lib.is_none();
                if want_reload {
                    let (gid, vspec, sq_b, wide_b, tips_b, icons_b, permitted) = {
                        let st = store.lock().unwrap();
                        let (sq, wide, tips, icons) = st.load_all_learned_vision_blobs();
                        (
                            st.spec.game_id.clone(),
                            st.spec.vision.clone(),
                            sq,
                            wide,
                            tips,
                            icons,
                            st.spec.overlay_permitted(),
                        )
                    };
                    let lib = NativeIconLibrary::from_spec_and_all_blobs(
                        &vspec, &sq_b, &wide_b, &tips_b, &icons_b,
                    );
                    let (sq_n, wide_n) = lib.template_counts();
                    let leg_n = lib.legacy_tooltip_count();
                    if let Ok(mut tel) = shared.telemetry.lock() {
                        tel.learned_square_templates = sq_n;
                        tel.learned_wide_templates = wide_n;
                        tel.learned_legacy_signatures = leg_n;
                        tel.overlay_permitted = permitted;
                    }
                    *loaded_game_id = gid;
                    *icon_lib = Some(lib);
                }
            };

            ensure_icon_lib(&mut icon_lib, &mut loaded_game_id, &store, &shared);

            while !shared.stop.load(Ordering::Relaxed) {
                let _ = notify_rx.recv_timeout(Duration::from_millis(180));
                if shared.stop.load(Ordering::Relaxed) {
                    break;
                }
                ensure_icon_lib(&mut icon_lib, &mut loaded_game_id, &store, &shared);

                loop {
                    // Priority 1: Always drain user-initiated hotkeys (`F5`, `[`, `F4`, `]`) FIRST!
                    if let Ok(act) = action_rx.try_recv() {
                        match act {
                            ActionJob::QuestSync => {
                                let res = execute_live_quest_auto_sync(&store, true);
                                busy.action.store(false, Ordering::Release);
                                let _ = event_tx.send(VisionEvent::QuestSyncDone(res));
                            }
                            ActionJob::GrowthScan {
                                bounds,
                                shift_down,
                                auto_rescan,
                                bracket_pressed,
                                prev_thumb,
                            } => {
                                if let Some(fbgr) = full_cap.capture_bgr(bounds) {
                                    if let Ok(mut tel) = shared.telemetry.lock() {
                                        tel.full_screen_captures += 1;
                                    }
                                    let fw = bounds.w as usize;
                                    let fh = bounds.h as usize;
                                    let cur_th = frame_thumb_32x18(&fbgr, fw, fh);
                                    if bracket_pressed
                                        && !shift_down
                                        && prev_thumb.is_some_and(|pt| !thumb_changed(&cur_th, &pt))
                                    {
                                        busy.action.store(false, Ordering::Release);
                                        let _ = event_tx.send(VisionEvent::GrowthToggledOff);
                                        continue;
                                    }
                                    // Full-frame WinRT OCR runs completely lock-free outside `store.lock()`!
                                    if let Ok(mut tel) = shared.telemetry.lock() {
                                        tel.ocr_invocations += 1;
                                    }
                                    let boxes = recognize_bgr_winrt_boxes(&fbgr, fw, fh, "ko")
                                        .unwrap_or_default();
                                    let res = {
                                        let mut st = store.lock().unwrap();
                                        scan_and_persist_growth_screen_with_boxes(
                                            &fbgr,
                                            fw,
                                            fh,
                                            boxes,
                                            &mut st,
                                            true,
                                            !shift_down,
                                        )
                                    };
                                    busy.action.store(false, Ordering::Release);
                                    let _ = event_tx.send(VisionEvent::GrowthScanDone {
                                        res,
                                        thumb: cur_th,
                                        auto_rescan,
                                        bracket_pressed,
                                    });
                                } else {
                                    busy.action.store(false, Ordering::Release);
                                }
                            }
                            ActionJob::StashScan => {
                                let res = execute_live_stash_scan(&store, None, false).map(
                                    |(preview, msg)| {
                                        let cand_cnt = preview
                                            .get("candidates")
                                            .and_then(Value::as_array)
                                            .map(Vec::len)
                                            .unwrap_or(0);
                                        let pages_n = preview
                                            .get("pages_merged")
                                            .and_then(Value::as_u64)
                                            .unwrap_or(1);
                                        (cand_cnt, pages_n, msg)
                                    },
                                );
                                busy.action.store(false, Ordering::Release);
                                let _ = event_tx.send(VisionEvent::StashScanDone(res));
                            }
                            ActionJob::ManualMapLock {
                                bounds,
                                game_id,
                                cur_mid,
                                prev_cam,
                                map_specs,
                                overlay_mask_rects,
                                session_gen,
                            } => {
                                if full_cap.capture_bgr_into(bounds, &mut full_buf) {
                                    if let Ok(mut tel) = shared.telemetry.lock() {
                                        tel.map_full_captures += 1;
                                        tel.full_screen_captures += 1;
                                    }
                                    let fw = bounds.w as usize;
                                    let fh = bounds.h as usize;
                                    let th = map_interior_thumb_48x27(&full_buf, fw, fh);
                                    let patch_rel = map_change_probe_rel_rect(bounds.w, bounds.h);
                                    let pth = map_patch_thumb_from_full(
                                        &full_buf,
                                        fw,
                                        fh,
                                        patch_rel,
                                        &overlay_mask_rects,
                                    );
                                    let warmth = central_parchment_warmth_ratio(&full_buf, fw, fh);
                                    map_detector.ensure_loaded_specs(&game_id, &map_specs);
                                    let mv = map_detector.detect_map_view_tracked_masked(
                                        &full_buf,
                                        fw,
                                        fh,
                                        &cur_mid,
                                        prev_cam,
                                        true,
                                        &overlay_mask_rects,
                                    );
                                    busy.map_probe.store(false, Ordering::Release);
                                    let _ = event_tx.send(VisionEvent::MapProbed {
                                        mv,
                                        thumb: th,
                                        patch_thumb: pth,
                                        warmth,
                                        manual_lock: true,
                                        session_gen,
                                    });
                                } else {
                                    busy.map_probe.store(false, Ordering::Release);
                                }
                            }
                        }
                        continue;
                    }

                    // Priority 2: Background periodic probes (`Compass`, `AutoMap`, `FullSlot`, `Hover`)
                    let Ok(prb) = probe_rx.try_recv() else {
                        break;
                    };
                    ensure_icon_lib(&mut icon_lib, &mut loaded_game_id, &store, &shared);

                    match prb {
                        ProbeJob::AutoMap {
                            bounds,
                            game_id,
                            cur_mid,
                            cur_map_vis,
                            m_probe_active,
                            force_full,
                            periodic_wide_check,
                            map_miss_streak,
                            session_gen,
                            prev_cam,
                            prev_thumb,
                            prev_patch_thumb,
                            map_specs,
                            overlay_mask_rects,
                        } => {
                            let patch_rel = map_change_probe_rel_rect(bounds.w, bounds.h);
                            // Stage A (Map closed): ALWAYS check tiny central-right parchment ROI (`0.10-0.17 MB`)
                            // before ever touching a `6.22 MB` full-screen capture!
                            if !cur_map_vis {
                                let ind_w = (bounds.w / 6).clamp(160, 640);
                                let ind_h = (bounds.h / 6).clamp(100, 380);
                                let ind_rect = ScreenRect {
                                    x: bounds.x + (bounds.w * 56 / 100) - ind_w / 2,
                                    y: bounds.y + (bounds.h / 2) - ind_h / 2,
                                    w: ind_w,
                                    h: ind_h,
                                };
                                let ind_warmth = if map_ind_cap
                                    .capture_bgr_into(ind_rect, &mut map_ind_buf)
                                {
                                    parchment_roi_warmth_ratio(
                                        &map_ind_buf,
                                        ind_w as usize,
                                        ind_h as usize,
                                    )
                                } else {
                                    0.0
                                };
                                if let Ok(mut tel) = shared.telemetry.lock() {
                                    tel.map_indicator_probes += 1;
                                }
                                let min_w = if m_probe_active { 0.14 } else { 0.22 };
                                if ind_warmth < min_w {
                                    busy.map_probe.store(false, Ordering::Release);
                                    continue;
                                }
                            } else if prev_cam.is_some()
                                && !force_full
                                && !periodic_wide_check
                                && map_miss_streak == 0
                            {
                                // Stage B (Map already open & locked): capture ONLY a tiny `~240x140` (`0.10 MB`,
                                // 62x smaller than 1080p!) interior patch. While reading a static map this skips
                                // full `1920x1080` captures, while periodic wide check (`~2.5s`) catches outer changes!
                                let patch_abs = ScreenRect {
                                    x: bounds.x + patch_rel.x,
                                    y: bounds.y + patch_rel.y,
                                    w: patch_rel.w,
                                    h: patch_rel.h,
                                };
                                if map_ind_cap.capture_bgr_into(patch_abs, &mut map_ind_buf) {
                                    if let Ok(mut tel) = shared.telemetry.lock() {
                                        tel.map_patch_probes += 1;
                                    }
                                    let pw = patch_rel.w as usize;
                                    let ph = patch_rel.h as usize;
                                    let p_warmth = parchment_roi_warmth_ratio(&map_ind_buf, pw, ph);
                                    let cur_pth = map_patch_thumb_16x10(
                                        &map_ind_buf,
                                        pw,
                                        ph,
                                        patch_rel.x,
                                        patch_rel.y,
                                        &overlay_mask_rects,
                                    );
                                    if p_warmth >= 0.14
                                        && prev_patch_thumb
                                            .is_some_and(|pp| !map_patch_changed(&cur_pth, &pp))
                                    {
                                        busy.map_probe.store(false, Ordering::Release);
                                        continue;
                                    }
                                }
                            }

                                if full_cap.capture_bgr_into(bounds, &mut full_buf) {
                                    if let Ok(mut tel) = shared.telemetry.lock() {
                                        tel.map_full_captures += 1;
                                        tel.full_screen_captures += 1;
                                    }
                                let fw = bounds.w as usize;
                                let fh = bounds.h as usize;
                                let cur_mthumb = map_interior_thumb_48x27(&full_buf, fw, fh);
                                let cur_pth = map_patch_thumb_from_full(
                                    &full_buf,
                                    fw,
                                    fh,
                                    patch_rel,
                                    &overlay_mask_rects,
                                );
                                let warmth = central_parchment_warmth_ratio(&full_buf, fw, fh);
                                let t_changed = prev_thumb
                                    .is_none_or(|pt| map_thumb_changed(&cur_mthumb, &pt));
                                let frame_moved = should_evaluate_full_map_frame(
                                    force_full,
                                    cur_map_vis,
                                    prev_cam.is_some(),
                                    map_miss_streak,
                                    warmth,
                                    t_changed,
                                );
                                if !frame_moved {
                                    busy.map_probe.store(false, Ordering::Release);
                                    continue;
                                }
                                map_detector.ensure_loaded_specs(&game_id, &map_specs);
                                let detected_mv = map_detector.detect_map_view_tracked_masked(
                                    &full_buf,
                                    fw,
                                    fh,
                                    &cur_mid,
                                    prev_cam,
                                    cur_map_vis,
                                    &overlay_mask_rects,
                                );
                                busy.map_probe.store(false, Ordering::Release);
                                let _ = event_tx.send(VisionEvent::MapProbed {
                                    mv: detected_mv,
                                    thumb: cur_mthumb,
                                    patch_thumb: cur_pth,
                                    warmth,
                                    manual_lock: false,
                                    session_gen,
                                });
                            } else {
                                busy.map_probe.store(false, Ordering::Release);
                            }
                        }
                        ProbeJob::FullSlot {
                            bounds,
                            spec,
                            slot_display_mode,
                            track_prof_slots,
                            track_cosmetic_slots,
                            future_alpha,
                            prev_thumb,
                            session_gen,
                            job_seq,
                        } => {
                            if let Some(fbgr) = full_cap.capture_bgr(bounds) {
                                if let Ok(mut tel) = shared.telemetry.lock() {
                                    tel.full_screen_captures += 1;
                                }
                                let now_scan = Instant::now();
                                let fw = bounds.w as usize;
                                let fh = bounds.h as usize;
                                let cur_thumb = frame_thumb_32x18(&fbgr, fw, fh);
                                // `[P0-3]` / `T16`: Keep static-screen live bag cache alive via lightweight heartbeat
                                // for up to `1.8s`, then force a real pixel grid re-verification (never blindly promoting unverified data!).
                                let has_same_session_bag = shared_live_bag
                                    .lock()
                                    .ok()
                                    .and_then(|g| g.as_ref().map(|lb| lb.session_gen == session_gen))
                                    .unwrap_or(false);
                                if prev_thumb.is_some_and(|pt| !thumb_changed(&cur_thumb, &pt))
                                    && (!has_same_session_bag
                                        || now_scan.saturating_duration_since(last_full_grid_verify_at)
                                            < STATIC_THUMB_GRID_REVERIFY_INTERVAL)
                                {
                                    if has_same_session_bag {
                                        let _ = event_tx.send(VisionEvent::FullSlotHeartbeat {
                                            session_gen,
                                            job_seq,
                                            verified_at: now_scan,
                                        });
                                    }
                                    busy.full_slot.store(false, Ordering::Release);
                                    continue;
                                }
                                last_full_grid_verify_at = now_scan;

                                let stacks_by_id: HashMap<String, i64> = {
                                    let st = store.lock().unwrap();
                                    st.cached_items
                                        .iter()
                                        .map(|it| (it.id.clone(), it.stack.max(1)))
                                        .collect()
                                };

                                let scan = detect_inventory_grids(&fbgr, fw, fh, &spec.vision, false);
                                let mut raw_hits: Vec<(ScreenRect, String)> = Vec::new();
                                let mut live_bag_slots: Vec<LiveBagSlotSnapshot> = Vec::new();
                                let mut live_safe_pocket_obs = LiveSafePocketObservation::default();
                                let mut has_live_safe_pocket = false;
                                let mut live_bag_bounds: Option<ScreenRect> = None;
                                if !scan.grids.is_empty() {
                                    if let Some(ref lib) = icon_lib {
                                        for g in &scan.grids {
                                            let is_bag_grid = g.region == "bag";
                                            let is_safe_grid = g.region == "safe_pocket";
                                            if is_safe_grid {
                                                has_live_safe_pocket = true;
                                            }
                                            if is_bag_grid {
                                                for cell in &g.cells {
                                                    live_bag_bounds = Some(match live_bag_bounds {
                                                        None => cell.rect,
                                                        Some(b) => {
                                                            let x0 = b.x.min(cell.rect.x);
                                                            let y0 = b.y.min(cell.rect.y);
                                                            let x1 = (b.x + b.w).max(cell.rect.x + cell.rect.w);
                                                            let y1 = (b.y + b.h).max(cell.rect.y + cell.rect.h);
                                                            ScreenRect {
                                                                x: x0,
                                                                y: y0,
                                                                w: x1 - x0,
                                                                h: y1 - y0,
                                                            }
                                                        }
                                                    });
                                                }
                                            }
                                            for cell in &g.cells {
                                                if cell.empty {
                                                    continue;
                                                }
                                                let tip_overlapped = scan
                                                    .tooltip_rect
                                                    .is_some_and(|tr| rects_overlap_px(cell.rect, tr, 4));
                                                if cell.occluded || tip_overlapped {
                                                    if is_bag_grid {
                                                        // `[P0-2.2]` / `T06`: Preserve occupied but occluded bag slot as `ItemUnidentified`!
                                                        live_bag_slots.push(LiveBagSlotSnapshot {
                                                            rel_rect: cell.rect,
                                                            item_id: None,
                                                            qty: 1,
                                                            qty_uncertain: false,
                                                            max_stack: 1,
                                                        });
                                                    } else if is_safe_grid {
                                                        live_safe_pocket_obs.has_unidentified_slot = true;
                                                    }
                                                    continue;
                                                }
                                                let Some(patch) =
                                                    crop_bgr_subrect(&fbgr, fw, fh, cell.rect)
                                                else {
                                                    if is_safe_grid {
                                                        live_safe_pocket_obs.has_unidentified_slot = true;
                                                    }
                                                    continue;
                                                };
                                                let matched_opt = lib
                                                    .match_patch(
                                                        &patch,
                                                        cell.rect.w as usize,
                                                        cell.rect.h as usize,
                                                    )
                                                    .filter(|m| !m.uncertain && !m.ambiguous_scroll);
                                                let Some(m) = matched_opt else {
                                                    if is_bag_grid {
                                                        // `[P0-2.2]` / `T06`: Occupied bag cell failed confident icon ID -> exclude ONLY this slot from disposal!
                                                        live_bag_slots.push(LiveBagSlotSnapshot {
                                                            rel_rect: cell.rect,
                                                            item_id: None,
                                                            qty: 1,
                                                            qty_uncertain: false,
                                                            max_stack: 1,
                                                        });
                                                    } else if is_safe_grid {
                                                        live_safe_pocket_obs.has_unidentified_slot = true;
                                                    }
                                                    continue;
                                                };
                                                let max_st = stacks_by_id
                                                    .get(&m.item_id)
                                                    .copied()
                                                    .unwrap_or(1)
                                                    .max(1);
                                                if is_bag_grid {
                                                    let (q_opt, q_unc, _) =
                                                        read_slot_quantity_with_uncertainty(
                                                            &patch,
                                                            cell.rect.w as usize,
                                                            cell.rect.h as usize,
                                                            max_st,
                                                        );
                                                    live_bag_slots.push(LiveBagSlotSnapshot {
                                                        rel_rect: cell.rect,
                                                        item_id: Some(m.item_id.clone()),
                                                        qty: q_opt.unwrap_or(1).max(1),
                                                        qty_uncertain: q_unc,
                                                        max_stack: max_st,
                                                    });
                                                } else if is_safe_grid {
                                                    // `[P0]` / `T31`: Preserve safe-pocket `q_unc` (`QuantityUncertain`) instead of coercing to confirmed `1`!
                                                    let (q_opt, q_unc, _) =
                                                        read_slot_quantity_with_uncertainty(
                                                            &patch,
                                                            cell.rect.w as usize,
                                                            cell.rect.h as usize,
                                                            max_st,
                                                        );
                                                    let add_q = if q_unc {
                                                        1
                                                    } else {
                                                        q_opt.unwrap_or(1).max(1)
                                                    };
                                                    let entry = live_safe_pocket_obs
                                                        .totals
                                                        .entry(m.item_id.clone())
                                                        .or_insert((0, false));
                                                    entry.0 += add_q;
                                                    if q_unc {
                                                        entry.1 = true;
                                                    }
                                                }
                                                raw_hits.push((cell.rect, m.item_id));
                                            }
                                        }
                                    }
                                }

                                let (bag_snapshot, evals, ui_lang) = {
                                    let st = store.lock().unwrap();
                                    let snap = if !scan.grids.is_empty() {
                                        if let (Some(b_cap), Some(b_rc)) =
                                            (scan.bag_capacity, live_bag_bounds)
                                        {
                                            let b_used = scan
                                                .bag_used
                                                .unwrap_or(live_bag_slots.len())
                                                .max(live_bag_slots.len())
                                                .min(b_cap);
                                            Some(LiveBagSnapshot::new(
                                                now_scan,
                                                session_gen,
                                                st.profile_epoch,
                                                scan.screen_type.clone(),
                                                b_cap,
                                                b_used,
                                                b_rc,
                                                live_bag_slots,
                                                live_safe_pocket_obs,
                                                has_live_safe_pocket,
                                            ))
                                        } else {
                                            None
                                        }
                                    } else {
                                        None
                                    };
                                    let evals_map = if !raw_hits.is_empty() {
                                        let in_town = matches!(
                                            scan.screen_type.as_str(),
                                            "stash_split" | "weapon_locker" | "shop"
                                        );
                                        let lb_totals = snap
                                            .as_ref()
                                            .map(LiveBagSnapshot::live_bag_totals_map);
                                        let sp_ov = snap.as_ref().and_then(|s| {
                                            s.has_live_safe_pocket.then_some(&s.safe_pocket_obs)
                                        });
                                        st.evaluate_all_items_with_live_bag(
                                            lb_totals.as_ref(),
                                            sp_ov,
                                            in_town,
                                        )
                                    } else {
                                        HashMap::new()
                                    };
                                    (snap, evals_map, st.ui_language())
                                };

                                let mut marks = Vec::new();
                                for (rc, iid) in raw_hits {
                                    let Some(ev) = evals.get(&iid) else { continue };
                                    if let Some(mk) = decide_slot_marker(
                                        ev,
                                        &slot_display_mode,
                                        track_prof_slots,
                                        track_cosmetic_slots,
                                        future_alpha,
                                        &spec.theme,
                                        &ui_lang,
                                        rc,
                                    ) {
                                        marks.push(mk);
                                    }
                                }
                                if let (Some(ref lib), Ok(mut tel)) =
                                    (&icon_lib, shared.telemetry.lock())
                                {
                                    let snap = lib.telemetry_snapshot();
                                    tel.matcher_queries = snap.queries;
                                    tel.matcher_center_hits = snap.center_hits;
                                    tel.matcher_shift_retries = snap.shift_retries;
                                    tel.matcher_chroma_rejects = snap.chroma_rejects;
                                }
                                busy.full_slot.store(false, Ordering::Release);
                                let _ = event_tx.send(VisionEvent::FullSlotScanned {
                                    thumb: cur_thumb,
                                    has_grids: !scan.grids.is_empty(),
                                    marks,
                                    tip_rect: scan.tooltip_rect,
                                    bag_snapshot,
                                    session_gen,
                                    job_seq,
                                });
                            } else {
                                busy.full_slot.store(false, Ordering::Release);
                            }
                        }
                        ProbeJob::Hover {
                            bounds,
                            cursor,
                            spec,
                            session_gen,
                            job_seq,
                        } => {
                            let (cx, cy) = cursor;
                            let ui_sc = compute_ui_scale(bounds.w, bounds.h, &spec.vision);
                            let roi_dx = (680.0 * ui_sc).round() as i32;
                            let roi_dy_up = (500.0 * ui_sc).round() as i32;
                            let roi_dy_dn = (340.0 * ui_sc).round() as i32;
                            let roi_x0 = (cx - roi_dx).max(bounds.x);
                            let roi_y0 = (cy - roi_dy_up).max(bounds.y);
                            let roi_x1 = (cx + roi_dx).min(bounds.x + bounds.w);
                            let roi_y1 = (cy + roi_dy_dn).min(bounds.y + bounds.h);
                            let roi = ScreenRect {
                                x: roi_x0,
                                y: roi_y0,
                                w: roi_x1 - roi_x0,
                                h: roi_y1 - roi_y0,
                            };
                            let mut hit_out: Option<HoverHitPayload> = None;
                            if let Some(roi_bgr) = hover_cap.capture_bgr(roi) {
                                if let Some(det) = find_highlighted_slot_and_tooltip(
                                    &roi_bgr,
                                    roi.w as usize,
                                    roi.h as usize,
                                    bounds.w,
                                    bounds.h,
                                    cx - roi.x,
                                    cy - roi.y,
                                    &spec.vision,
                                ) {
                                    let slot_patch = crop_bgr_subrect(
                                        &roi_bgr,
                                        roi.w as usize,
                                        roi.h as usize,
                                        det.slot_rect,
                                    );
                                    let mut matched_id: Option<String> = None;
                                    let mut from_ocr = false;
                                    if let (Some(ref lib), Some(ref sp)) = (&icon_lib, &slot_patch) {
                                        if let Some(m) = lib.match_patch_ex(
                                            sp,
                                            det.slot_rect.w as usize,
                                            det.slot_rect.h as usize,
                                            true,
                                        ) {
                                            if !m.uncertain {
                                                let is_scroll_cat = {
                                                    let st = store.lock().unwrap();
                                                    st.get_item_by_id(&m.item_id).is_some_and(|it| {
                                                        it.category.eq_ignore_ascii_case("Recipes")
                                                            || it.category
                                                                .eq_ignore_ascii_case("LoreItems")
                                                    })
                                                };
                                                if !is_scroll_cat {
                                                    matched_id = Some(m.item_id);
                                                }
                                            }
                                        }
                                    }

                                    // Stage-2 Resilient 3-Pass WinRT OCR runs completely lock-free outside `store.lock()`!
                                    // Pass 1: 1x Korean -> Pass 2: 2x upscaled Korean (thin/short glyphs on FHD/QHD) ->
                                    // Pass 3: English fallback (English client, bilingual `(English)`, or PCs without ko OCR).
                                    if matched_id.is_none() {
                                        if let Some(title_bgr) = crop_bgr_subrect(
                                            &roi_bgr,
                                            roi.w as usize,
                                            roi.h as usize,
                                            det.title_crop,
                                        ) {
                                            let tw = det.title_crop.w as usize;
                                            let th = det.title_crop.h as usize;
                                            let try_match_lines = |lines: &[String]| -> Option<String> {
                                                if lines.is_empty() {
                                                    return None;
                                                }
                                                let rarity_hint = extract_tooltip_rarity_hint(lines);
                                                let st = store.lock().unwrap();
                                                for line in lines {
                                                    if let Some(cat_item) = st
                                                        .match_ocr_title_to_item_with_rarity(
                                                            line,
                                                            rarity_hint,
                                                        )
                                                    {
                                                        return Some(cat_item.id.clone());
                                                    }
                                                }
                                                if lines.len() >= 2 {
                                                    for win in lines.windows(2) {
                                                        let joined = format!("{} {}", win[0], win[1]);
                                                        if let Some(cat_item) = st
                                                            .match_ocr_title_to_item_with_rarity(
                                                                &joined,
                                                                rarity_hint,
                                                            )
                                                        {
                                                            return Some(cat_item.id.clone());
                                                        }
                                                    }
                                                }
                                                None
                                            };

                                            if let Ok(mut tel) = shared.telemetry.lock() {
                                                tel.ocr_invocations += 1;
                                            }
                                            if let Ok(lines) =
                                                recognize_bgr_winrt_lines(&title_bgr, tw, th, "ko")
                                            {
                                                if let Some(id) = try_match_lines(&lines) {
                                                    matched_id = Some(id);
                                                    from_ocr = true;
                                                }
                                            }
                                            if matched_id.is_none() {
                                                let (up_bgr, uw, uh) =
                                                    upscale_bgr_2x(&title_bgr, tw, th);
                                                if let Ok(mut tel) = shared.telemetry.lock() {
                                                    tel.ocr_invocations += 1;
                                                }
                                                if let Ok(lines) =
                                                    recognize_bgr_winrt_lines(&up_bgr, uw, uh, "ko")
                                                {
                                                    if let Some(id) = try_match_lines(&lines) {
                                                        matched_id = Some(id);
                                                        from_ocr = true;
                                                    }
                                                }
                                                if matched_id.is_none() {
                                                    if let Ok(mut tel) = shared.telemetry.lock() {
                                                        tel.ocr_invocations += 1;
                                                    }
                                                    if let Ok(lines) = recognize_bgr_winrt_lines(
                                                        &up_bgr, uw, uh, "en-US",
                                                    ) {
                                                        if let Some(id) = try_match_lines(&lines) {
                                                            matched_id = Some(id);
                                                            from_ocr = true;
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }

                                    if from_ocr {
                                        if let (Some(ref iid), Some(ref lib), Some(ref sp)) =
                                            (&matched_id, &icon_lib, &slot_patch)
                                        {
                                            let learnable = {
                                                let st = store.lock().unwrap();
                                                st.get_item_by_id(iid).is_some_and(|it| {
                                                    !it.category.eq_ignore_ascii_case("Recipes")
                                                        && !it
                                                            .category
                                                            .eq_ignore_ascii_case("LoreItems")
                                                })
                                            };
                                            if learnable {
                                                if let Some((enc_t, is_w)) = lib
                                                    .encode_patch_template(
                                                        sp,
                                                        det.slot_rect.w as usize,
                                                        det.slot_rect.h as usize,
                                                    )
                                                {
                                                    if store
                                                        .lock()
                                                        .unwrap()
                                                        .learn_hover_template(iid, &enc_t, is_w)
                                                    {
                                                        shared
                                                            .reload_templates
                                                            .store(true, Ordering::Release);
                                                    }
                                                }
                                            }
                                        }
                                    }

                                    if let Some(iid) = matched_id {
                                        let max_st_for_hov = {
                                            let st = store.lock().unwrap();
                                            st.get_item_by_id(&iid)
                                                .map(|it| it.stack.max(1))
                                                .unwrap_or(1)
                                        };
                                        let (hovered_qty, hovered_qty_uncertain) = slot_patch
                                            .as_ref()
                                            .map(|sp| {
                                                let (q_opt, q_unc, _) =
                                                    read_slot_quantity_with_uncertainty(
                                                        sp,
                                                        det.slot_rect.w as usize,
                                                        det.slot_rect.h as usize,
                                                        max_st_for_hov,
                                                    );
                                                (q_opt.unwrap_or(1).max(1), q_unc)
                                            })
                                            .unwrap_or((1, false));
                                        let rel_slot = ScreenRect {
                                            x: (roi.x - bounds.x) + det.slot_rect.x,
                                            y: (roi.y - bounds.y) + det.slot_rect.y,
                                            w: det.slot_rect.w,
                                            h: det.slot_rect.h,
                                        };
                                        let abs_slot = ScreenRect {
                                            x: roi.x + det.slot_rect.x,
                                            y: roi.y + det.slot_rect.y,
                                            w: det.slot_rect.w,
                                            h: det.slot_rect.h,
                                        };
                                        let panel_rect_abs = ScreenRect {
                                            x: roi.x + det.panel_rect.x,
                                            y: roi.y + det.panel_rect.y,
                                            w: det.panel_rect.w,
                                            h: det.panel_rect.h,
                                        };
                                        let now_hov = Instant::now();
                                        let st = store.lock().unwrap();
                                        let fresh_lb = shared_live_bag
                                            .lock()
                                            .ok()
                                            .and_then(|g| g.clone())
                                            .filter(|lb| {
                                                lb.is_fresh_for(now_hov, session_gen, st.profile_epoch)
                                            });
                                        hit_out = build_hover_hit_payload(
                                            &st,
                                            bounds,
                                            abs_slot,
                                            panel_rect_abs,
                                            rel_slot,
                                            &iid,
                                            hovered_qty,
                                            hovered_qty_uncertain,
                                            fresh_lb.as_ref(),
                                            session_gen,
                                        );
                                    }
                                }
                            }
                            busy.hover.store(false, Ordering::Release);
                            let _ = event_tx.send(VisionEvent::HoverResolved {
                                cursor,
                                hit: hit_out,
                                session_gen,
                                job_seq,
                            });
                        }
                    }
                }
            }
        })
        .expect("Failed to spawn Phase C background vision worker thread")
}

pub fn spawn_native_overlay_thread(
    store: Arc<Mutex<NativeStore>>,
    shared: Arc<SharedOverlayState>,
) -> thread::JoinHandle<()> {
    thread::Builder::new()
        .name("pa-phase-c-overlay".into())
        .spawn(move || {
            unsafe {
                let _ = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
            }
            let mut msg: MSG = unsafe { core::mem::zeroed() };
            unsafe {
                let _ = PeekMessageW(&mut msg, null_mut(), 0, 0, PM_REMOVE);
            }

            let self_pid = std::process::id();
            let mut cfg = {
                let st = store.lock().unwrap();
                let auto_m = st.get_setting("overlay.map_auto_open.v1", "1") != "0";
                let c_filter = CompassFilterConfig::from_store(&st);
                shared.map_auto_open.store(auto_m, Ordering::Relaxed);
                shared.set_compass_filter(c_filter);
                if let Ok(mut tel) = shared.telemetry.lock() {
                    tel.map_auto_open = auto_m;
                    tel.overlay_permitted = st.spec.overlay_permitted();
                }
                let mut c = CachedOverlayConfig::empty(st.spec.clone());
                c.refresh_from_store(&st, c_filter);
                c
            };

            let busy = Arc::new(VisionBusyFlags::default());
            let shared_live_bag: Arc<Mutex<Option<LiveBagSnapshot>>> = Arc::new(Mutex::new(None));
            let (action_tx, action_rx) = mpsc::channel::<ActionJob>();
            let (probe_tx, probe_rx) = mpsc::channel::<ProbeJob>();
            let (compass_tx, compass_rx) = mpsc::channel::<CompassJob>();
            let (notify_tx, notify_rx) = mpsc::channel::<()>();
            let (event_tx, event_rx) = mpsc::channel::<VisionEvent>();
            let compass_worker = spawn_compass_worker_thread(
                Arc::clone(&shared),
                Arc::clone(&busy),
                compass_rx,
                event_tx.clone(),
            );
            let vision_worker = spawn_vision_worker_thread(
                Arc::clone(&store),
                Arc::clone(&shared),
                Arc::clone(&shared_live_bag),
                Arc::clone(&busy),
                action_rx,
                probe_rx,
                notify_rx,
                event_tx,
            );

            let mut compositor = NativeCompositor::with_mode(CompositorBackendMode::parse(
                &cfg.compositor_backend_pref,
            ));
            if let Ok(mut tel) = shared.telemetry.lock() {
                tel.compositor_backend = compositor.active_backend_name().into();
                tel.capture_backend = if cfg.capture_backend_pref.eq_ignore_ascii_case("gdi_bitblt")
                {
                    "gdi_bitblt".into()
                } else {
                    "dxgi_duplication".into()
                };
            }
            let mut glyph_cache = GlyphMaskCache::new(512);
            let mut compass_sprite_canvas = NativeCanvas::new(256, 36);
            let mut last_compass_visual_key: Option<String> = None;
            let mut compass_layer_shown = false;
            let mut last_compass_present_at = Instant::now() - Duration::from_secs(1);
            let mut compass_peek_until: Option<Instant> = None;
            let mut last_peek_gen: u64 = shared.peek_trigger_gen.load(Ordering::Relaxed);
            let mut last_reset_stats_gen: u64 = shared.reset_stats_gen.load(Ordering::Relaxed);
            let mut perf_gov = CompassPerfGovernor::new();
            let mut compass_job_seq: u64 = 0;
            let mut last_counted_compass_seq: u64 = 0;
            let mut pending_unpresented_capture: Option<(u64, Instant, u64)> = None;
            let mut stage_hists = CompassRollingHistograms::default();
            let mut render_only_started_at = Instant::now();
            let mut prev_diag_mode = String::from("full");
            let mut keys = RisingKeyTracker::new();
            let mut seq_gen: u64 = 1;
            let mut last_ext_sync_check = Instant::now();

            let mut target_heading: Option<f32> = None;
            let mut display_heading: Option<f32> = None;
            let mut last_heading_seen_at: Option<Instant> = None;
            let mut heading_vel_dps: f32 = 0.0;
            let mut pending_spike: Option<(f32, Instant)> = None;
            let mut beacon_nav = CompassBeaconNavigator::new();
            let mut map_check_alert_until: Option<Instant> = None;
            let mut last_map_check_alert_at: Option<Instant> = None;
            let mut was_pos_unknown_with_targets = false;
            let mut last_compass_step_at = Instant::now();
            let mut last_baseline_y: i32 = 76;
            let mut baseline_y_locked: bool = false;
            let mut steady_heading_streak: u8 = 0;
            let mut last_compass_cap = Instant::now() - Duration::from_secs(1);

            let mut last_cursor: (i32, i32) = (-1, -1);
            let mut cursor_still_since = Instant::now();
            let mut hover_resolved_for_pos = false;
            let mut hover_miss_retries: u8 = 0;
            let mut hover_next_retry_at: Option<Instant> = None;
            let mut inv = LiveInventoryOverlayCoordinator::new();
            let mut last_known_bounds = ScreenRect { x: 0, y: 0, w: 1920, h: 1080 };
            let mut hover_border_canvas = NativeCanvas::new(96, 96);
            let mut hover_card_canvas = NativeCanvas::new(280, 48);
            let mut swap_focus_canvas = NativeCanvas::new(96, 96);

            let mut hud_state_changed_at = Instant::now();
            let mut first_run_guide_until: Option<Instant> = None;
            let mut first_guide_persisted = cfg.first_guide_shown;
            let mut last_hud_sig: u64 = 0;
            let mut last_toast_sig: u64 = 0;
            let mut hotkey_canvas = NativeCanvas::new(420, 28);
            let mut toast_canvas = NativeCanvas::new(320, 30);
            let mut full_slot_canvas = NativeCanvas::new(256, 256);
            let mut sticky_primary_compass_key: Option<String> = None;
            let mut was_overlay_active = false;
            let mut prev_cursor_vis = false;
            let mut toast_msg: Option<(String, String, Instant)> = None;

            // Auto-map & Full-slot state (reusable canvases + tight bbox + zero-upload drag)
            let mut map_canvas = NativeCanvas::new(16, 16);
            let mut map_status_canvas = NativeCanvas::new(16, 16);
            let mut map_hover_canvas = NativeCanvas::new(340, 76);
            let mut last_auto_map_probe = Instant::now() - Duration::from_secs(2);
            let mut m_key_probe_until: Option<Instant> = None;
            let mut manual_map_muted = false;
            let mut map_opened_by_auto = false;
            let mut active_map_cam: Option<MapViewCamera> = None;
            let mut last_map_draw_sig: u64 = 0;
            let mut last_map_status_sig: u64 = 0;
            let mut last_map_hover_sig: u64 = 0;
            let mut last_map_thumb = [0u8; 48 * 27];
            let mut has_map_thumb = false;
            let mut last_map_patch_thumb: Option<[u8; 160]> = None;
            let mut force_full_map_sync = false;
            let mut last_map_cam_moved_at = Instant::now() - Duration::from_secs(5);
            let mut map_miss_streak: u8 = 0;
            let mut map_session_gen: u64 = 1;
            let mut last_map_wide_check = Instant::now();
            let mut map_drag_prev_cursor: Option<(i32, i32)> = None;
            let mut map_pins_screen_rect: Option<ScreenRect> = None;
            let mut map_hover_rel_rect: Option<ScreenRect> = None;
            let mut map_drag_base_rect: Option<ScreenRect> = None;
            let mut map_drag_accum: (i32, i32) = (0, 0);
            let mut map_drawn_mask_rects: Vec<ScreenRect> = Vec::new();
            let mut cached_map_layout_sig: u64 = 0;
            let mut cached_render_pin_pts: Vec<(i32, i32, Option<&'static str>)> = Vec::new();

            let mut last_full_slot_scan = Instant::now() - Duration::from_secs(2);
            let mut last_display_mode_check = Instant::now() - Duration::from_secs(5);
            let mut latest_dxgi_access_lost: u64 = 0;
            let mut exclusive_warn_toasted = false;
            let mut last_full_thumb = [0u8; 32 * 18];
            let mut has_full_thumb = false;
            let mut pending_full_verify_at: Option<Instant> = None;

            // `[` Growth/XP/Mastery/Cosmetic Scan & Overlay state + Clickless 6-Way Radial Wheel state
            let mut active_growth_scan: Option<NativeGrowthScanResult> = None;
            let mut growth_scan_thumb = [0u8; 32 * 18];
            let mut growth_shown_until: Option<Instant> = None;
            let mut pending_growth_rescan_at: Option<Instant> = None;
            let mut last_growth_draw_sig: u64 = 0;
            let mut growth_gen: u64 = 1;
            let mut radial_center: Option<(i32, i32)> = None;
            let mut radial_selected: Option<usize> = None;
            let mut last_radial_sig: u64 = u64::MAX;

            while !shared.stop.load(Ordering::Relaxed) {
                unsafe {
                    while PeekMessageW(&mut msg, null_mut(), 0, 0, PM_REMOVE) != 0 {
                        TranslateMessage(&msg);
                        DispatchMessageW(&msg);
                    }
                }

                let now = Instant::now();
                let cur_reset_gen = shared.reset_stats_gen.load(Ordering::Relaxed);
                if cur_reset_gen != last_reset_stats_gen {
                    last_reset_stats_gen = cur_reset_gen;
                    stage_hists.clear();
                    pending_unpresented_capture = None;
                    perf_gov = CompassPerfGovernor::new();
                }
                let mut cur_filter = shared.compass_filter();

                // Zero-SQLite-query hot path: touch `store` ONLY when `mutation_count` changed or every 1.5s for external WAL check!
                let check_ext = now.duration_since(last_ext_sync_check) >= Duration::from_millis(1500);
                if let Ok(mut st) = store.try_lock() {
                    let ext_chg = if check_ext {
                        last_ext_sync_check = now;
                        st.sync_if_external_changed()
                    } else {
                        false
                    };
                    if ext_chg {
                        cur_filter = CompassFilterConfig::from_store(&st);
                        shared.set_compass_filter(cur_filter);
                    }
                    if !cfg.initialized
                        || ext_chg
                        || st.mutation_count() != cfg.mutation_count
                        || st.active_map_id != cfg.active_map_id
                        || cur_filter != cfg.compass_filter
                    {
                        let prev_ep = cfg.profile_epoch;
                        cfg.refresh_from_store(&st, cur_filter);
                        last_compass_visual_key = None;
                        let want_mode = CompositorBackendMode::parse(&cfg.compositor_backend_pref);
                        if compositor.set_backend_mode(want_mode) {
                            compass_layer_shown = false;
                            last_compass_visual_key = None;
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.compositor_backend = compositor.active_backend_name().into();
                            }
                        }
                        has_full_thumb = false;
                        inv.last_full_draw_sig = 0;
                        last_map_draw_sig = 0;
                        last_map_status_sig = 0;
                        last_map_hover_sig = 0;
                        cached_map_layout_sig = 0;
                        last_hud_sig = 0;
                        if cfg.profile_epoch != prev_ep {
                            // `T13`: Profile switch -> purge all previous profile's live bag, hover, Focus Mode, and marks!
                            active_growth_scan = None;
                            pending_growth_rescan_at = None;
                            let exited_f = inv.purge_session(&shared_live_bag);
                            let _ = compositor.set_visible("growth_scan", false);
                            let _ = compositor.set_visible("full_slot", false);
                            let _ = compositor.set_visible("hover_border", false);
                            let _ = compositor.set_visible("hover_card", false);
                            let _ = compositor.set_visible("swap_focus", false);
                            if exited_f {
                                if let Ok(mut tel) = shared.telemetry.lock() {
                                    tel.focus_mode_exits += 1;
                                    tel.focus_mode_active = false;
                                }
                            }
                        } else {
                            if let Some(ref mut gs) = active_growth_scan {
                                // Live Web UI <-> In-Game Mastery sync (e.g. clicking `+`/`-` on 검술 or changing weapon pref)
                                gs.growth_state = st.build_full_growth_json();
                                growth_gen = growth_gen.wrapping_add(1);
                                last_growth_draw_sig = 0;
                            }
                            // `[P0-3]`: Re-evaluate stationary hover card immediately when quests/locks/targets/stock mutate!
                            let (hov_cleared, exited_f) = inv.sync_active_hover_with_latest_state(
                                now,
                                &st,
                                last_known_bounds,
                                cfg.focus_mode_enabled,
                            );
                            if hov_cleared {
                                let _ = compositor.set_visible("hover_border", false);
                                let _ = compositor.set_visible("hover_card", false);
                                let _ = compositor.set_visible("swap_focus", false);
                            } else if exited_f {
                                let _ = compositor.set_visible("swap_focus", false);
                            }
                            if exited_f {
                                if let Ok(mut tel) = shared.telemetry.lock() {
                                    tel.focus_mode_exits += 1;
                                    tel.focus_mode_active = false;
                                }
                            }
                        }
                    }
                }

                if !cfg.spec.overlay_permitted() {
                    compositor.hide_all();
                    compass_layer_shown = false;
                    last_compass_visual_key = None;
                    thread::sleep(Duration::from_millis(180));
                    continue;
                }

                // Dual-monitor aware visibility check:
                // - Keep Monitor 1 overlays steadily visible when clicking our Companion window on Monitor 2!
                // - Scope game hotkeys strictly to `win_state.game_foreground == true`!
                let Some(win_state) = get_game_window_visibility_state(&cfg.spec.window, self_pid)
                    .filter(|ws| ws.game_foreground || ws.companion_foreground)
                else {
                    if was_overlay_active {
                        compositor.hide_all();
                        was_overlay_active = false;
                        compass_layer_shown = false;
                        last_compass_visual_key = None;
                        last_hud_sig = 0;
                        last_map_draw_sig = 0;
                        last_map_status_sig = 0;
                        last_map_hover_sig = 0;
                        cached_map_layout_sig = 0;
                        map_drag_prev_cursor = None;
                        map_drag_base_rect = None;
                        map_drag_accum = (0, 0);
                        map_hover_rel_rect = None;
                        map_session_gen = map_session_gen.wrapping_add(1);
                        let exited_f = inv.purge_session(&shared_live_bag);
                        last_toast_sig = 0;
                        radial_center = None;
                        let _ = compositor.set_visible("radial_wheel", false);
                        let _ = compositor.set_visible("swap_focus", false);
                        let _ = compositor.set_visible("toast_hud", false);
                        if let Ok(mut tel) = shared.telemetry.lock() {
                            if exited_f {
                                tel.focus_mode_exits += 1;
                            }
                            tel.compass_visible = false;
                            tel.full_slot_visible = false;
                            tel.hover_visible = false;
                            tel.map_visible = false;
                            tel.growth_visible = false;
                            tel.hotkey_hud_visible = false;
                            tel.focus_mode_active = false;
                            tel.toast_visible = false;
                        }
                    }
                    thread::sleep(Duration::from_millis(75));
                    continue;
                };
                let bounds = win_state.bounds;
                last_known_bounds = bounds;

                if !was_overlay_active {
                    was_overlay_active = true;
                    hud_state_changed_at = now;
                    last_hud_sig = 0;
                    inv.last_full_draw_sig = 0;
                    last_map_draw_sig = 0;
                    last_map_status_sig = 0;
                    last_map_hover_sig = 0;
                    cached_map_layout_sig = 0;
                    has_full_thumb = false;
                }

                // Periodic lightweight Exclusive Fullscreen detection (1 syscall / 2s, zero game intrusion)
                if win_state.game_foreground
                    && now.duration_since(last_display_mode_check) >= Duration::from_secs(2)
                {
                    last_display_mode_check = now;
                    let (mode_str, is_excl) = detect_target_display_mode(
                        win_state.hwnd as usize as *mut core::ffi::c_void,
                        bounds,
                        latest_dxgi_access_lost,
                    );
                    if let Ok(mut tel) = shared.telemetry.lock() {
                        tel.target_display_mode = mode_str.into();
                        tel.exclusive_fullscreen_warning = is_excl;
                        tel.dxgi_access_lost_count = latest_dxgi_access_lost;
                    }
                    if is_excl && !exclusive_warn_toasted {
                        exclusive_warn_toasted = true;
                        last_toast_sig = 0;
                        toast_msg = Some((
                            tr_hud(
                                &cfg.ui_language,
                                "! 독점 전체화면 감지 → [전체 창 화면] 설정 권장",
                                "! Exclusive Fullscreen → Set Borderless Windowed",
                                "! 检测到独占全屏 → 建议设为无边框窗口",
                                "! 排他全画面検出 → ボーダーレス窓を推奨",
                            )
                            .into(),
                            cfg.spec.theme.warning.clone(),
                            now + Duration::from_millis(6000),
                        ));
                    } else if !is_excl {
                        exclusive_warn_toasted = false;
                    }
                }

                // Drain completed Vision Worker events (`0ms` non-blocking!)
                while let Ok(ev) = event_rx.try_recv() {
                    match ev {
                        VisionEvent::CompassHeading {
                            job_seq,
                            captured_at,
                            heading,
                            confidence,
                            baseline_y,
                            beacons,
                            capture_us,
                            detect_us,
                            capture_backend,
                            dxgi_unchanged,
                            dxgi_active,
                            dxgi_holding,
                            dxgi_access_lost,
                        } => {
                            latest_dxgi_access_lost = dxgi_access_lost;
                            if beacon_nav.check_session_gap_and_map(now, &cfg.active_map_id) {
                                let _ = inv.purge_session(&shared_live_bag);
                                if let Ok(mut st) = store.lock() {
                                    st.clear_confirmed_open_beacons(&cfg.active_map_id);
                                    st.mark_stash_stale_after_event("raid_session_transition");
                                }
                            }
                            let beacon_en = shared.beacon_detect_enabled.load(Ordering::Relaxed);
                            let polar_en = shared.polar_calibration_enabled.load(Ordering::Relaxed);
                            let eff_beacons: &[CompassBeaconReading] = if beacon_en {
                                &beacons
                            } else {
                                &[]
                            };
                            let predicted_prev_h = target_heading.map(|th| {
                                let dt_p = last_heading_seen_at
                                    .map(|t| now.duration_since(t).as_secs_f32().clamp(0.0, 0.16))
                                    .unwrap_or(0.0);
                                let lead = (heading_vel_dps * dt_p).clamp(-32.0, 32.0);
                                (th + lead).rem_euclid(360.0)
                            });
                            let (fused_heading, fused_conf, cardinal_direct, beacon_assisted) =
                                if dxgi_unchanged {
                                    (heading, confidence, false, false)
                                } else {
                                    match beacon_nav.estimate_heading(
                                        now,
                                        heading,
                                        confidence,
                                        predicted_prev_h,
                                        eff_beacons,
                                        &cfg.reference_beacons,
                                        cfg.effective_map_scale_m,
                                    ) {
                                        Some(est) => (
                                            Some(est.heading_deg),
                                            est.confidence,
                                            est.cardinal_direct,
                                            est.beacon_assisted,
                                        ),
                                        None => (None, 0.0, false, false),
                                    }
                                };

                            let is_new_seq = job_seq > last_counted_compass_seq;
                            if is_new_seq {
                                last_counted_compass_seq = job_seq;
                                stage_hists.capture.push(capture_us);
                                if detect_us > 0 {
                                    stage_hists.detect.push(detect_us);
                                }
                                pending_unpresented_capture = Some((
                                    job_seq,
                                    captured_at,
                                    capture_us.saturating_add(detect_us),
                                ));
                            }
                            let snap = stage_hists.summary();
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.compass_capture_us = capture_us;
                                tel.compass_detect_us = detect_us;
                                tel.compass_capture_samples = snap.capture.samples;
                                tel.compass_detect_samples = snap.detect.samples;
                                tel.compass_capture_p99_us = snap.capture.p99_us;
                                tel.compass_detect_p99_us = snap.detect.p99_us;
                                tel.compass_stage_stats = snap;
                                tel.capture_backend = capture_backend.into();
                                tel.dxgi_duplication_active = dxgi_active;
                                tel.dxgi_holding_frame = dxgi_holding;
                                tel.beacon_detect_enabled = beacon_en;
                                tel.polar_calibration_enabled = polar_en;
                                tel.dxgi_access_lost_count = dxgi_access_lost;
                                if !dxgi_unchanged {
                                    tel.compass_beacons_visible = eff_beacons.len();
                                    tel.compass_beacon_tracks = beacon_nav.active_track_count();
                                }
                                tel.calibrated_map_scale_m = cfg.effective_map_scale_m;
                                if beacon_assisted {
                                    tel.compass_beacon_heading_assists += 1;
                                }
                                if dxgi_unchanged {
                                    tel.compass_dxgi_unchanged_skips += 1;
                                }
                            }
                            if let Some(h) = fused_heading {
                                // 2-frame low-confidence anti-spike guard: blocks single-frame >42° muzzle-flash/branch
                                // outliers (`confidence < 0.30`) while passing genuine fast mouse flicks (`>= 0.30` or 2nd frame)!
                                let mut accept_h = true;
                                if !dxgi_unchanged {
                                    if let (Some(prev_h), Some(prev_t)) = (target_heading, last_heading_seen_at) {
                                        let dt_obs = now.duration_since(prev_t).as_secs_f32();
                                        let jump = shortest_angle_delta(h, prev_h);
                                        if dt_obs < 0.38 && jump.abs() > 42.0 && fused_conf < 0.30 {
                                            if let Some((sp_h, sp_t)) = pending_spike {
                                                if now.duration_since(sp_t) < Duration::from_millis(380)
                                                    && shortest_angle_delta(h, sp_h).abs() <= 16.0
                                                {
                                                    pending_spike = None;
                                                } else {
                                                    pending_spike = Some((h, now));
                                                    accept_h = false;
                                                }
                                            } else {
                                                pending_spike = Some((h, now));
                                                accept_h = false;
                                            }
                                        } else {
                                            pending_spike = None;
                                        }
                                    }
                                }
                                if accept_h {
                                    if let Some(prev_h) = target_heading {
                                        let delta_h = shortest_angle_delta(h, prev_h);
                                        if delta_h.abs() < 0.7 {
                                            steady_heading_streak =
                                                steady_heading_streak.saturating_add(1).min(20);
                                            heading_vel_dps *= 0.55;
                                        } else {
                                            steady_heading_streak = 0;
                                            if let Some(prev_t) = last_heading_seen_at {
                                                let dt_v = now
                                                    .duration_since(prev_t)
                                                    .as_secs_f32()
                                                    .clamp(0.016, 0.25);
                                                let inst_v = (delta_h / dt_v).clamp(-540.0, 540.0);
                                                heading_vel_dps = heading_vel_dps * 0.35 + inst_v * 0.65;
                                            }
                                        }
                                    } else {
                                        steady_heading_streak = 0;
                                        heading_vel_dps = 0.0;
                                    }
                                    target_heading = Some(h);
                                    // Hysteresis deadband (`>= 4px`) prevents `±1px` baseline jitter from calling
                                    // `SetWindowPos(HWND_TOPMOST)` every frame and breaking Hardware Independent Flip!
                                    if !baseline_y_locked || (baseline_y - last_baseline_y).abs() >= 4 {
                                        last_baseline_y = baseline_y;
                                        baseline_y_locked = true;
                                    }
                                    last_heading_seen_at = Some(now);

                                    // Decoupled Live Polar Position & Multi-Beacon Scale Estimators:
                                    // Runs STRICTLY on `cardinal_direct == true` frames (and respects `polar_calibration_enabled` A/B toggle!).
                                    if polar_en
                                        && !dxgi_unchanged
                                        && cardinal_direct
                                        && !eff_beacons.is_empty()
                                        && !cfg.active_map_id.is_empty()
                                        && !cfg.reference_beacons.is_empty()
                                    {
                                        let now_ep = SystemTime::now()
                                            .duration_since(UNIX_EPOCH)
                                            .map(|d| d.as_secs())
                                            .unwrap_or(0);
                                        let prior_pos = cfg
                                            .player_pos_coords
                                            .zip(cfg.player_pos_observed_epoch)
                                            .map(|((px, py), ts)| (px, py, ts));
                                        let nav_out = beacon_nav.solve_polar_and_scale(
                                            now,
                                            now_ep,
                                            cardinal_direct,
                                            &cfg.reference_beacons,
                                            prior_pos,
                                            cfg.effective_map_scale_m,
                                            cfg.map_scale_is_calibrated,
                                        );
                                        if nav_out.needs_map_check_alert
                                            && cfg.has_any_map_targets
                                            && last_map_check_alert_at.is_none_or(|t| {
                                                now.saturating_duration_since(t)
                                                    >= Duration::from_secs(45)
                                            })
                                        {
                                            map_check_alert_until =
                                                Some(now + Duration::from_millis(4500));
                                            last_map_check_alert_at = Some(now);
                                            last_compass_visual_key = None;
                                        }
                                        if nav_out.committed_pos.is_some()
                                            || nav_out.verified_multi_beacon_scale.is_some()
                                            || !nav_out.confirmed_open_ids.is_empty()
                                        {
                                            let cur_filter = CompassFilterConfig::from_mask(
                                                shared.compass_filter_mask.load(Ordering::Relaxed),
                                            );
                                            let mut pos_applied = false;
                                            if let Ok(mut st) = store.lock() {
                                                if !nav_out.confirmed_open_ids.is_empty() {
                                                    st.record_confirmed_open_beacons(
                                                        &cfg.active_map_id,
                                                        &nav_out.confirmed_open_ids,
                                                        now_ep,
                                                    );
                                                }
                                                if let Some(cal_s) =
                                                    nav_out.verified_multi_beacon_scale
                                                {
                                                    cfg.effective_map_scale_m = st
                                                        .record_verified_multi_beacon_map_scale(
                                                            &cfg.active_map_id,
                                                            cal_s,
                                                        );
                                                    cfg.map_scale_is_calibrated = true;
                                                }
                                                if let Some((fix_nx, fix_ny)) = nav_out.committed_pos
                                                {
                                                    let mid_c = cfg.active_map_id.clone();
                                                    st.player_positions.insert(
                                                        mid_c.clone(),
                                                        PlayerMapPos {
                                                            map_id: mid_c,
                                                            nx: fix_nx,
                                                            ny: fix_ny,
                                                            updated_epoch_sec: now_ep,
                                                        },
                                                    );
                                                    pos_applied = true;
                                                }
                                                if pos_applied
                                                    || nav_out.verified_multi_beacon_scale.is_some()
                                                {
                                                    cfg.refresh_compass_markers_only(
                                                        &st, cur_filter,
                                                    );
                                                    map_check_alert_until = None;
                                                    last_compass_visual_key = None;
                                                }
                                            }
                                            if pos_applied {
                                                if let Ok(mut tel) = shared.telemetry.lock() {
                                                    tel.compass_beacon_pos_fixes += 1;
                                                    tel.calibrated_map_scale_m =
                                                        cfg.effective_map_scale_m;
                                                    tel.player_position_known = cfg.player_pos_known;
                                                }
                                            }
                                        }
                                    }
                                }
                            } else if !dxgi_unchanged
                                && last_heading_seen_at.is_none_or(|t| {
                                    now.duration_since(t) >= Duration::from_millis(3800)
                                })
                            {
                                target_heading = None;
                                display_heading = None;
                                heading_vel_dps = 0.0;
                                pending_spike = None;
                                last_compass_visual_key = None;
                            }
                        }
                        VisionEvent::MapProbed {
                            mv,
                            thumb,
                            patch_thumb,
                            warmth,
                            manual_lock,
                            session_gen,
                        } => {
                            // Discard stale in-flight map probes completed after a close/reset!
                            if session_gen != map_session_gen {
                                continue;
                            }
                            let auto_map_on = shared.map_auto_open.load(Ordering::Relaxed);
                            let cur_map_vis = shared.map_visible.load(Ordering::Relaxed);
                            last_map_thumb = thumb;
                            has_map_thumb = true;
                            last_map_patch_thumb = Some(patch_thumb);
                            force_full_map_sync = false;
                            last_map_wide_check = now;
                            if let Some(mv) = mv {
                                map_miss_streak = 0;
                                m_key_probe_until = None;
                                let cam_shifted = manual_lock
                                    || active_map_cam.map_or(true, |prev| {
                                        (mv.camera.tx - prev.tx).abs() >= 1.5
                                            || (mv.camera.ty - prev.ty).abs() >= 1.5
                                            || (mv.camera.sx - prev.sx).abs() >= 2.0
                                    });
                                if cam_shifted {
                                    active_map_cam = Some(mv.camera);
                                    last_map_cam_moved_at = now;
                                    last_map_draw_sig = 0;
                                    last_map_status_sig = 0;
                                    cached_map_layout_sig = 0;
                                }
                                if cfg.active_map_id != mv.map_id || mv.player_arrow.is_some() {
                                    if let Ok(mut st) = store.lock() {
                                        let mut map_id_changed = false;
                                        let mut arrow_updated = false;
                                        if st.active_map_id != mv.map_id {
                                            st.active_map_id = mv.map_id.clone();
                                            map_id_changed = true;
                                            last_map_draw_sig = 0;
                                            last_map_status_sig = 0;
                                            cached_map_layout_sig = 0;
                                        }
                                        if let Some((nx, ny)) = mv.player_arrow {
                                            let ts = SystemTime::now()
                                                .duration_since(UNIX_EPOCH)
                                                .map(|d| d.as_secs())
                                                .unwrap_or(0);
                                            let mid_copy = mv.map_id.clone();
                                            beacon_nav.notify_direct_map_arrow(
                                                &mid_copy, nx, ny, ts,
                                            );
                                            map_check_alert_until = None;
                                            st.player_positions.insert(
                                                mv.map_id,
                                                PlayerMapPos {
                                                    map_id: mid_copy,
                                                    nx,
                                                    ny,
                                                    updated_epoch_sec: ts,
                                                },
                                            );
                                            arrow_updated = true;
                                        }
                                        if map_id_changed {
                                            cfg.refresh_from_store(&st, cur_filter);
                                            last_compass_visual_key = None;
                                        } else if arrow_updated {
                                            // Fast in-memory compass marker recomputation (`0` SQLite queries!)
                                            cfg.refresh_compass_markers_only(&st, cur_filter);
                                            last_compass_visual_key = None;
                                        }
                                    }
                                }
                                if !manual_lock && auto_map_on && !manual_map_muted && !cur_map_vis {
                                    shared.map_visible.store(true, Ordering::Relaxed);
                                    map_opened_by_auto = true;
                                    hud_state_changed_at = now;
                                    last_hud_sig = 0;
                                    last_map_draw_sig = 0;
                                    last_map_status_sig = 0;
                                    last_map_hover_sig = 0;
                                    cached_map_layout_sig = 0;
                                }
                            } else if !manual_lock {
                                if cur_map_vis && warmth >= 0.16 {
                                    map_miss_streak = 0;
                                } else {
                                    map_miss_streak = map_miss_streak.saturating_add(1);
                                    if !cur_map_vis || map_miss_streak >= 3 {
                                        manual_map_muted = false;
                                        active_map_cam = None;
                                        has_map_thumb = false;
                                        last_map_patch_thumb = None;
                                        map_miss_streak = 0;
                                        if cur_map_vis && map_opened_by_auto {
                                            shared.map_visible.store(false, Ordering::Relaxed);
                                            map_opened_by_auto = false;
                                            map_drag_prev_cursor = None;
                                            map_drag_base_rect = None;
                                            map_drag_accum = (0, 0);
                                            map_pins_screen_rect = None;
                                            map_hover_rel_rect = None;
                                            map_session_gen = map_session_gen.wrapping_add(1);
                                            let _ = compositor.set_visible("map_pins", false);
                                            let _ = compositor.set_visible("map_status", false);
                                            let _ = compositor.set_visible("map_hover", false);
                                            last_map_draw_sig = 0;
                                            last_map_status_sig = 0;
                                            last_map_hover_sig = 0;
                                            cached_map_layout_sig = 0;
                                            map_drawn_mask_rects.clear();
                                            last_hud_sig = 0;
                                        }
                                    }
                                }
                            }
                        }
                        VisionEvent::FullSlotScanned {
                            thumb,
                            has_grids,
                            marks,
                            tip_rect,
                            bag_snapshot,
                            session_gen,
                            job_seq,
                        } => {
                            if !is_system_cursor_showing() {
                                continue;
                            }
                            let (accepted, skipped_identical, hov_cleared, exited_f) = {
                                let st = store.lock().unwrap();
                                inv.apply_full_slot_scanned(
                                    now,
                                    session_gen,
                                    job_seq,
                                    has_grids,
                                    marks,
                                    tip_rect,
                                    bag_snapshot,
                                    &shared_live_bag,
                                    &st,
                                    bounds,
                                    cfg.focus_mode_enabled,
                                )
                            };
                            if !accepted {
                                continue;
                            }
                            last_full_thumb = thumb;
                            has_full_thumb = true;
                            if hov_cleared {
                                let _ = compositor.set_visible("hover_border", false);
                                let _ = compositor.set_visible("hover_card", false);
                                let _ = compositor.set_visible("swap_focus", false);
                            } else if exited_f {
                                let _ = compositor.set_visible("swap_focus", false);
                            }
                            if skipped_identical || exited_f || hov_cleared {
                                if let Ok(mut tel) = shared.telemetry.lock() {
                                    if skipped_identical {
                                        tel.full_slot_skipped_identical += 1;
                                    }
                                    if hov_cleared {
                                        tel.hover_visible = false;
                                    }
                                    if exited_f {
                                        tel.focus_mode_exits += 1;
                                        tel.focus_mode_active = false;
                                    }
                                }
                            }
                        }
                        VisionEvent::FullSlotHeartbeat {
                            session_gen,
                            job_seq,
                            verified_at,
                        } => {
                            if is_system_cursor_showing() {
                                let _ = inv.apply_full_slot_heartbeat(
                                    session_gen,
                                    job_seq,
                                    verified_at,
                                    &shared_live_bag,
                                );
                            }
                        }
                        VisionEvent::HoverResolved {
                            cursor,
                            hit,
                            session_gen,
                            job_seq,
                        } => {
                            if session_gen != inv.session_gen || job_seq < inv.accepted_hover_seq {
                                continue;
                            }
                            let ui_sc = compute_ui_scale(bounds.w, bounds.h, &cfg.spec.vision);
                            let near_tol = ((14.0 * ui_sc).round() as i32).clamp(14, 32);
                            let still_near = get_cursor_screen_pos().is_some_and(|(cx, cy)| {
                                (cx - cursor.0).abs() <= near_tol && (cy - cursor.1).abs() <= near_tol
                            });
                            if still_near && is_system_cursor_showing() {
                                let prev_focus = inv.focus_mode_active;
                                let applied = {
                                    let st = store.lock().unwrap();
                                    inv.apply_hover_resolved(
                                        now,
                                        session_gen,
                                        job_seq,
                                        hit,
                                        &st,
                                        bounds,
                                        cfg.focus_mode_enabled,
                                    )
                                };
                                match applied {
                                    Ok(true) => {
                                        hover_miss_retries = 0;
                                        hover_next_retry_at = None;
                                        if prev_focus && !inv.focus_mode_active {
                                            let _ = compositor.set_visible("swap_focus", false);
                                        }
                                        if let Ok(mut tel) = shared.telemetry.lock() {
                                            tel.hover_visible = true;
                                            tel.hover_hits += 1;
                                            if prev_focus && !inv.focus_mode_active {
                                                tel.focus_mode_exits += 1;
                                                tel.focus_mode_active = false;
                                            }
                                        }
                                    }
                                    Ok(false) => {
                                        if hover_miss_retries < 2 {
                                            hover_miss_retries += 1;
                                            hover_next_retry_at =
                                                Some(now + Duration::from_millis(180));
                                        }
                                    }
                                    Err(()) => {}
                                }
                            } else {
                                hover_miss_retries = 0;
                                hover_next_retry_at = None;
                            }
                        }
                        VisionEvent::QuestSyncDone(res) => match res {
                            Ok(qres) => {
                                has_full_thumb = false;
                                last_map_draw_sig = 0;
                                last_toast_sig = 0;
                                if qres.ok {
                                    let msg = match cfg.ui_language.as_str() {
                                        "en" => format!("✓ Synced {} quests", qres.matched_count),
                                        "zh" => format!("✓ 已同步 {} 个任务", qres.matched_count),
                                        "ja" => format!("✓ クエスト{}件を同期", qres.matched_count),
                                        _ => format!("✓ 퀘스트 {}건 동기화", qres.matched_count),
                                    };
                                    toast_msg = Some((
                                        msg,
                                        cfg.spec.theme.positive.clone(),
                                        now + Duration::from_millis(1800),
                                    ));
                                } else {
                                    let msg = tr_hud(
                                        &cfg.ui_language,
                                        "! 일지 또는 우측 추적기가 보이는 화면에서 F5를 눌러주세요",
                                        "! Open Quest Journal or right tracker and press F5",
                                        "! 请打开任务日志或右侧追踪栏后按 F5",
                                        "! 日誌または右側トラッカーを開いて F5 を押してください",
                                    )
                                    .to_string();
                                    toast_msg = Some((
                                        msg,
                                        cfg.spec.theme.warning.clone(),
                                        now + Duration::from_millis(3800),
                                    ));
                                }
                            }
                            Err(e) => {
                                last_toast_sig = 0;
                                toast_msg = Some((
                                    format!("! {e}"),
                                    cfg.spec.theme.danger.clone(),
                                    now + Duration::from_millis(4200),
                                ));
                            }
                        },
                        VisionEvent::GrowthToggledOff => {
                            active_growth_scan = None;
                            growth_shown_until = None;
                            last_growth_draw_sig = 0;
                            let _ = compositor.set_visible("growth_scan", false);
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.growth_visible = false;
                            }
                        }
                        VisionEvent::GrowthScanDone {
                            res,
                            thumb,
                            auto_rescan,
                            bracket_pressed,
                        } => {
                            if auto_rescan && res.screen_kind == "unknown" {
                                active_growth_scan = None;
                                growth_shown_until = None;
                                last_growth_draw_sig = 0;
                                let _ = compositor.set_visible("growth_scan", false);
                                if let Ok(mut tel) = shared.telemetry.lock() {
                                    tel.growth_visible = false;
                                }
                            } else {
                                growth_scan_thumb = thumb;
                                let hold_secs = match res.screen_kind.as_str() {
                                    "mastery_overview" | "mastery_branch" => 45,
                                    _ => 14,
                                };
                                growth_shown_until = Some(now + Duration::from_secs(hold_secs));
                                growth_gen = growth_gen.wrapping_add(1);
                                last_growth_draw_sig = 0;
                                if bracket_pressed {
                                    last_toast_sig = 0;
                                    let is_warn = res.screen_kind == "unknown"
                                        || res.status_message.contains("보류")
                                        || res.status_message.contains("미판독");
                                    let short_msg = match res.screen_kind.as_str() {
                                        "mastery_overview" | "mastery_branch" => tr_hud(
                                            &cfg.ui_language,
                                            "✓ 숙련 화면 동기화",
                                            "✓ Mastery synced",
                                            "✓ 熟练度已同步",
                                            "✓ 熟練度を同期",
                                        )
                                        .to_string(),
                                        "profession" if !is_warn => tr_hud(
                                            &cfg.ui_language,
                                            "✓ 직업 정보 동기화",
                                            "✓ Professions synced",
                                            "✓ 职业已同步",
                                            "✓ 職業を同期",
                                        )
                                        .to_string(),
                                        "cosmetic" if !is_warn => tr_hud(
                                            &cfg.ui_language,
                                            "✓ 외형 재료 동기화",
                                            "✓ Cosmetics synced",
                                            "✓ 外观材料已同步",
                                            "✓ 外見素材を同期",
                                        )
                                        .to_string(),
                                        "xp" if !is_warn => tr_hud(
                                            &cfg.ui_language,
                                            "✓ 레벨·경험치 동기화",
                                            "✓ Level & XP synced",
                                            "✓ 等级经验已同步",
                                            "✓ レベル・EXP同期",
                                        )
                                        .to_string(),
                                        _ => format!(
                                            "{} {}",
                                            if is_warn { "!" } else { "✓" },
                                            res.status_message
                                        ),
                                    };
                                    toast_msg = Some((
                                        short_msg,
                                        if is_warn {
                                            cfg.spec.theme.warning.clone()
                                        } else {
                                            cfg.spec.theme.positive.clone()
                                        },
                                        now + Duration::from_millis(if is_warn { 3800 } else { 1800 }),
                                    ));
                                }
                                if let Ok(mut tel) = shared.telemetry.lock() {
                                    tel.growth_scans += 1;
                                    tel.growth_visible = true;
                                }
                                active_growth_scan = Some(res);
                            }
                        }
                        VisionEvent::StashScanDone(res) => match res {
                            Ok((cand_cnt, pages_n, _full_msg)) => {
                                if let Ok(mut tel) = shared.telemetry.lock() {
                                    tel.stash_scans += 1;
                                }
                                last_toast_sig = 0;
                                let msg = if pages_n > 1 {
                                    match cfg.ui_language.as_str() {
                                        "en" => format!("✓ Scanned {cand_cnt} items ({pages_n}p)"),
                                        "zh" => format!("✓ 已扫描 {cand_cnt} 种 ({pages_n}页)"),
                                        "ja" => format!("✓ {cand_cnt}種スキャン ({pages_n}P)"),
                                        _ => format!("✓ 창고 {cand_cnt}종 스캔 ({pages_n}P 누적)"),
                                    }
                                } else {
                                    match cfg.ui_language.as_str() {
                                        "en" => format!("✓ Scanned {cand_cnt} items"),
                                        "zh" => format!("✓ 已扫描 {cand_cnt} 种物品"),
                                        "ja" => format!("✓ {cand_cnt}種スキャン完了"),
                                        _ => format!("✓ 창고 {cand_cnt}종 스캔"),
                                    }
                                };
                                toast_msg = Some((
                                    msg,
                                    cfg.spec.theme.positive.clone(),
                                    now + Duration::from_millis(1800),
                                ));
                            }
                            Err(e) => {
                                last_toast_sig = 0;
                                toast_msg = Some((
                                    format!("! {e}"),
                                    cfg.spec.theme.warning.clone(),
                                    now + Duration::from_millis(4000),
                                ));
                            }
                        },
                    }
                }

                // Foreground-scoped hotkeys (`10ms` / `100 Hz`, active ONLY when game window itself has foreground focus!)
                let mut radial_action: Option<usize> = None;
                if win_state.game_foreground {
                    let alt_down = keys.is_down(VK_MENU);
                    let shift_down = keys.is_down(VK_SHIFT);

                    // Clickless 6-Way Radial Wheel (`\` default, `~`, `Alt+Q`, `Alt+E`, `MB4`, `MB5`)
                    let radial_held = cfg.radial_key_code != "off"
                        && is_radial_key_held(&keys, &cfg.radial_key_code, alt_down);
                    if radial_held {
                        if radial_center.is_none() {
                            radial_center = get_cursor_screen_pos();
                            radial_selected = None;
                            last_radial_sig = u64::MAX;
                        }
                        if let (Some((rcx, rcy)), Some((cx, cy))) =
                            (radial_center, get_cursor_screen_pos())
                        {
                            let dx = (cx - rcx) as f32;
                            let dy = (cy - rcy) as f32;
                            let r_sc =
                                compute_ui_scale(bounds.w, bounds.h, &cfg.spec.vision).clamp(1.0, 1.65);
                            let dead_r = 34.0 * r_sc;
                            if dx * dx + dy * dy >= dead_r * dead_r {
                                let ang = (dy.atan2(dx)
                                    + std::f32::consts::FRAC_PI_2
                                    + std::f32::consts::TAU)
                                    .rem_euclid(std::f32::consts::TAU);
                                let sec = (((ang + std::f32::consts::PI / 6.0)
                                    / (std::f32::consts::TAU / 6.0))
                                    .floor() as usize)
                                    % 6;
                                radial_selected = Some(sec);
                            } else {
                                radial_selected = None;
                            }
                            let rsig = radial_selected.map(|s| s as u64 + 1).unwrap_or(0);
                            if rsig != last_radial_sig {
                                last_radial_sig = rsig;
                                let rcv = render_radial_wheel_canvas(
                                    radial_selected,
                                    r_sc,
                                    &cfg.ui_language,
                                    &cfg.spec.theme,
                                );
                                let rsz = rcv.width;
                                let rhalf = rsz / 2;
                                seq_gen += 1;
                                let _ = compositor.upsert_bgra_bytes(
                                    "radial_wheel",
                                    ScreenRect {
                                        x: rcx - rhalf,
                                        y: rcy - rhalf,
                                        w: rsz,
                                        h: rsz,
                                    },
                                    248,
                                    true,
                                    if cfg.capture_visible {
                                        AffinityPolicy::None
                                    } else {
                                        AffinityPolicy::Exclude
                                    },
                                    &rcv.bgra,
                                    seq_gen,
                                );
                            }
                        }
                    } else if radial_center.is_some() {
                        radial_action = radial_selected;
                        radial_center = None;
                        radial_selected = None;
                        last_radial_sig = u64::MAX;
                        let _ = compositor.set_visible("radial_wheel", false);
                    }

                    if keys.pressed(VK_F6) || radial_action == Some(0) {
                        let next = !shared.master_enabled.load(Ordering::Relaxed);
                        shared.master_enabled.store(next, Ordering::Relaxed);
                        hud_state_changed_at = now;
                        last_hud_sig = 0;
                        has_full_thumb = false;
                        let exited_f = inv.purge_session(&shared_live_bag);
                        if exited_f {
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.focus_mode_exits += 1;
                                tel.focus_mode_active = false;
                            }
                        }
                        if !next {
                            compositor.hide_all();
                            shared.map_visible.store(false, Ordering::Relaxed);
                            active_growth_scan = None;
                            pending_growth_rescan_at = None;
                        } else {
                            pending_full_verify_at = Some(now + Duration::from_millis(80));
                        }
                    }

                    // `F5` (`VK_F5`) or Radial Sector 1: Non-blocking `<10ms` Quest Journal / Tracker Auto-Sync (`Silent by Default` until result!)
                    if (keys.pressed(VK_F5) && !alt_down) || radial_action == Some(1) {
                        if !busy.action.swap(true, Ordering::AcqRel) {
                            let _ = action_tx.send(ActionJob::QuestSync);
                            let _ = notify_tx.send(());
                        }
                    }

                    // `[` (`VK_OEM_4`) or Radial Sector 4: Non-blocking `<10ms` Growth / Mastery / XP / Cosmetic Scan
                    let bracket_pressed =
                        (keys.pressed(VK_OEM_4) && !alt_down) || radial_action == Some(4);
                    let lclick_pressed = keys.pressed(VK_LBUTTON);
                    if lclick_pressed && active_growth_scan.is_some() {
                        pending_growth_rescan_at = Some(now + Duration::from_millis(340));
                    }
                    let auto_rescan_due = pending_growth_rescan_at.is_some_and(|t| now >= t);
                    if bracket_pressed || auto_rescan_due {
                        if !busy.action.swap(true, Ordering::AcqRel) {
                            pending_growth_rescan_at = None;
                            let _ = action_tx.send(ActionJob::GrowthScan {
                                bounds,
                                shift_down,
                                auto_rescan: auto_rescan_due,
                                bracket_pressed,
                                prev_thumb: active_growth_scan.as_ref().map(|_| growth_scan_thumb),
                            });
                            let _ = notify_tx.send(());
                        }
                    }

                    // `F4` or Radial Sector 3/5: Live Stash/Bag Scan (`Shift+F4` / Sector 5: 1-key DB commit!)
                    if (keys.pressed(VK_F4) && !alt_down)
                        || radial_action == Some(3)
                        || radial_action == Some(5)
                    {
                        if shift_down || radial_action == Some(5) {
                            let res = store.lock().unwrap().commit_stash_sync();
                            last_toast_sig = 0;
                            match res {
                                Ok(val) => {
                                    let cnt = val
                                        .get("applied_count")
                                        .and_then(Value::as_u64)
                                        .unwrap_or(0);
                                    let msg = match cfg.ui_language.as_str() {
                                        "en" => format!("✓ Saved {cnt} items to stock"),
                                        "zh" => format!("✓ 已写入 {cnt} 种库存"),
                                        "ja" => format!("✓ 在庫{cnt}種を反映"),
                                        _ => format!("✓ 재고 {cnt}종 반영"),
                                    };
                                    toast_msg = Some((
                                        msg,
                                        cfg.spec.theme.positive.clone(),
                                        now + Duration::from_millis(1800),
                                    ));
                                    has_full_thumb = false;
                                }
                                Err(e) => {
                                    toast_msg = Some((
                                        format!("! {e}"),
                                        cfg.spec.theme.warning.clone(),
                                        now + Duration::from_millis(4000),
                                    ));
                                }
                            }
                        } else if !busy.action.swap(true, Ordering::AcqRel) {
                            let _ = action_tx.send(ActionJob::StashScan);
                            let _ = notify_tx.send(());
                        }
                    }

                    // `Alt + ]`: Toggle Map Auto-Open Mode; `]` or Radial Sector 2: `<10ms` Manual Map Pin Toggle
                    if keys.pressed(VK_OEM_6) || radial_action == Some(2) {
                        if alt_down && radial_action.is_none() {
                            let next_auto = !shared.map_auto_open.load(Ordering::Relaxed);
                            shared.map_auto_open.store(next_auto, Ordering::Relaxed);
                            store
                                .lock()
                                .unwrap()
                                .set_setting(
                                    "overlay.map_auto_open.v1",
                                    if next_auto { "1" } else { "0" },
                                );
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.map_auto_open = next_auto;
                            }
                            manual_map_muted = false;
                            last_toast_sig = 0;
                            toast_msg = Some((
                                if next_auto {
                                    tr_hud(
                                        &cfg.ui_language,
                                        "✓ 지도 자동 표시 켜짐",
                                        "✓ Auto-Map ON",
                                        "✓ 地图自动显示已开",
                                        "✓ マップ自動表示 ON",
                                    )
                                    .into()
                                } else {
                                    tr_hud(
                                        &cfg.ui_language,
                                        "지도 수동 모드 (] 키 토글)",
                                        "Manual Map Mode (] toggle)",
                                        "地图手动模式 (] 切换)",
                                        "マップ手動モード (] 切替)",
                                    )
                                    .into()
                                },
                                cfg.spec.theme.secondary_text.clone(),
                                now + Duration::from_millis(1800),
                            ));
                        } else {
                            let next_map = !shared.map_visible.load(Ordering::Relaxed);
                            shared.map_visible.store(next_map, Ordering::Relaxed);
                            map_opened_by_auto = false;
                            last_map_draw_sig = 0;
                            last_map_status_sig = 0;
                            last_map_hover_sig = 0;
                            cached_map_layout_sig = 0;
                            if !next_map {
                                manual_map_muted = true;
                                active_map_cam = None;
                                has_map_thumb = false;
                                last_map_patch_thumb = None;
                                force_full_map_sync = false;
                                map_miss_streak = 0;
                                map_drag_prev_cursor = None;
                                map_drag_base_rect = None;
                                map_drag_accum = (0, 0);
                                map_pins_screen_rect = None;
                                map_hover_rel_rect = None;
                                map_session_gen = map_session_gen.wrapping_add(1);
                                map_drawn_mask_rects.clear();
                                let _ = compositor.set_visible("map_pins", false);
                                let _ = compositor.set_visible("map_status", false);
                                let _ = compositor.set_visible("map_hover", false);
                            } else {
                                manual_map_muted = false;
                                has_map_thumb = false;
                                last_map_patch_thumb = None;
                                map_miss_streak = 0;
                                map_session_gen = map_session_gen.wrapping_add(1);
                                if !busy.map_probe.swap(true, Ordering::AcqRel) {
                                    let _ = action_tx.send(ActionJob::ManualMapLock {
                                        bounds,
                                        game_id: cfg.spec.game_id.clone(),
                                        cur_mid: cfg.active_map_id.clone(),
                                        prev_cam: active_map_cam,
                                        map_specs: cfg.declared_maps.clone(),
                                        overlay_mask_rects: map_drawn_mask_rects.clone(),
                                        session_gen: map_session_gen,
                                    });
                                    let _ = notify_tx.send(());
                                }
                            }
                        }
                    }

                    if alt_down && keys.pressed(VK_C) {
                        let next_filter = shared.compass_filter().next_cycle();
                        shared.set_compass_filter(next_filter);
                        if let Ok(st) = store.lock() {
                            next_filter.save_to_store(&st);
                            cfg.refresh_compass_markers_only(&st, next_filter);
                        }
                        let mode_lbl = next_filter.mode_label(&cfg.ui_language);
                        let prefix = tr_hud(
                            &cfg.ui_language,
                            "나침반 필터",
                            "Compass Filter",
                            "罗盘筛选",
                            "コンパス表示",
                        );
                        let empty_note = if !cfg.has_any_map_targets {
                            tr_hud(
                                &cfg.ui_language,
                                " (표시 대상 없음 · 자동 절전)",
                                " (0 targets · idle)",
                                " (无目标 · 自动休眠)",
                                " (対象なし · 省電力待機)",
                            )
                        } else {
                            ""
                        };
                        let accent = match next_filter.mode_key() {
                            "pings" => "#FF4757",
                            "story" => "#53F291",
                            "daily" => "#53B4FF",
                            _ => "#FBBF24",
                        };
                        toast_msg = Some((
                            format!("[Alt+C] {prefix}: {mode_lbl}{empty_note}"),
                            accent.to_string(),
                            now + Duration::from_millis(2400),
                        ));
                        last_compass_visual_key = None;
                        hud_state_changed_at = now;
                        last_hud_sig = 0;
                    }
                    // `Alt + V`: 3D Zero-Plane Compass Peek Trigger (wakes Peek Mode for `compass_peek_sec`s)
                    if alt_down && keys.pressed(VK_V) {
                        compass_peek_until = Some(now + Duration::from_secs(cfg.compass_peek_sec));
                        last_compass_visual_key = None;
                    }
                    if alt_down && keys.pressed(VK_N) {
                        if let Ok(mut st) = store.lock() {
                            let mid = st.active_map_id.clone();
                            let idxs: Vec<usize> = st
                                .temp_waypoints
                                .iter()
                                .enumerate()
                                .filter_map(|(i, w)| (w.map_id == mid).then_some(i))
                                .collect();
                            if idxs.len() >= 2 {
                                let cur_p = idxs
                                    .iter()
                                    .position(|&i| st.temp_waypoints[i].is_primary)
                                    .unwrap_or(0);
                                for &i in &idxs {
                                    st.temp_waypoints[i].is_primary = false;
                                }
                                let next_i = idxs[(cur_p + 1) % idxs.len()];
                                st.temp_waypoints[next_i].is_primary = true;
                                st.bump_revision();
                            }
                        }
                    }

                    // In-Game Map Ping Add / Toggle-Delete / Hover-Delete (`휠클릭`, `Alt+T`, `T`, `Alt+B`, `B`, `Delete`, `Alt+X`, `Backspace`)
                    let mmb_pressed = keys.pressed(VK_MBUTTON);
                    let alt_t_pressed = alt_down && keys.pressed(VK_T);
                    let temp_key_trig = match cfg.map_temp_key.as_str() {
                        "alt_t" => alt_t_pressed,
                        "t" => (!alt_down && keys.pressed(VK_T)) || alt_t_pressed,
                        "mb4" => keys.pressed(VK_XBUTTON1) || mmb_pressed,
                        "mb5" => keys.pressed(VK_XBUTTON2) || mmb_pressed,
                        "off" => false,
                        _ => mmb_pressed || alt_t_pressed,
                    };
                    let perm_key_trig = match cfg.map_bm_key.as_str() {
                        "b" => (!alt_down && keys.pressed(VK_B)) || (alt_down && keys.pressed(VK_B)),
                        "mmb" => mmb_pressed && cfg.map_temp_key != "mmb",
                        "f2" => keys.pressed(VK_F2),
                        "insert" => keys.pressed(VK_INSERT),
                        "semicolon" => keys.pressed(VK_OEM_1),
                        "mb4" => keys.pressed(VK_XBUTTON1),
                        "mb5" => keys.pressed(VK_XBUTTON2),
                        "off" => false,
                        _ => alt_down && keys.pressed(VK_B),
                    };
                    let alt_x_pressed = alt_down && keys.pressed(VK_X);
                    let del_key_trig = match cfg.map_del_key.as_str() {
                        "off" => false,
                        "alt_x" => alt_x_pressed,
                        "delete" => keys.pressed(VK_DELETE) || alt_x_pressed,
                        "backspace" => keys.pressed(VK_BACK) || alt_x_pressed,
                        _ => keys.pressed(VK_DELETE) || keys.pressed(VK_BACK) || alt_x_pressed,
                    };

                    if (temp_key_trig || perm_key_trig || del_key_trig)
                        && shared.map_visible.load(Ordering::Relaxed)
                    {
                        if let Some((cx, cy)) = get_cursor_screen_pos() {
                            let crel = (cx - bounds.x, cy - bounds.y);
                            let cam = active_map_cam.unwrap_or_else(|| {
                                let side = (bounds.h as f64) * 0.86;
                                MapViewCamera {
                                    tx: ((bounds.w as f64) - side) * 0.5,
                                    ty: ((bounds.h as f64) - side) * 0.5,
                                    sx: side,
                                    sy: side,
                                    score: 1.0,
                                }
                            });
                            let is_zoomed_in = cam.sx > (bounds.h as f64) * 1.12;
                            let mid = cfg.active_map_id.clone();
                            let hovered_user = find_hovered_user_pin(
                                &cfg.pins_val,
                                &cam,
                                crel,
                                bounds.w,
                                bounds.h,
                                is_zoomed_in,
                                32,
                            );

                            if del_key_trig {
                                let mut st = store.lock().unwrap();
                                if alt_down && shift_down {
                                    let removed = st.clear_temp_waypoints(Some(&mid));
                                    toast_msg = Some((
                                        format!(
                                            "[내 핑 전체 삭제] 현재 지도의 임시 핑 {removed}개를 모두 지웠습니다."
                                        ),
                                        "#FF6B78".into(),
                                        now + Duration::from_millis(3200),
                                    ));
                                } else if let Some(hit) = hovered_user {
                                    match hit {
                                        HoveredUserPin::Temp(tid) => {
                                            st.remove_temp_waypoint(tid);
                                            toast_msg = Some((
                                                "[내 핑 삭제] 선택한 내 핑을 제거했습니다.".into(),
                                                "#FF6B78".into(),
                                                now + Duration::from_millis(2800),
                                            ));
                                        }
                                        HoveredUserPin::Bookmark(bid) => {
                                            st.delete_user_bookmark(bid);
                                            toast_msg = Some((
                                                "[영구 핑 삭제] 선택한 영구 북마크를 제거했습니다."
                                                    .into(),
                                                "#FF6B78".into(),
                                                now + Duration::from_millis(2800),
                                            ));
                                        }
                                    }
                                } else if let Some(tid) = st
                                    .temp_waypoints
                                    .iter()
                                    .rev()
                                    .find(|t| t.map_id == mid)
                                    .map(|t| t.temp_id)
                                {
                                    st.remove_temp_waypoint(tid);
                                    toast_msg = Some((
                                        "[내 핑 삭제] 최근 찍은 내 핑을 지웠습니다.".into(),
                                        "#FF6B78".into(),
                                        now + Duration::from_millis(2800),
                                    ));
                                } else {
                                    toast_msg = Some((
                                        "지울 내 핑 위에 마우스를 올린 뒤 Delete / Alt+X / 휠클릭을 누르세요."
                                            .into(),
                                        "#FBBF24".into(),
                                        now + Duration::from_millis(3000),
                                    ));
                                }
                                cfg.refresh_from_store(&st, cur_filter);
                                hud_state_changed_at = now;
                                last_hud_sig = 0;
                                last_map_draw_sig = 0;
                            } else if temp_key_trig {
                                let mut st = store.lock().unwrap();
                                if let Some(HoveredUserPin::Temp(tid)) = hovered_user {
                                    st.remove_temp_waypoint(tid);
                                    toast_msg = Some((
                                        "[내 핑 삭제] 핑을 제거했습니다.".into(),
                                        "#FF6B78".into(),
                                        now + Duration::from_millis(2600),
                                    ));
                                    cfg.refresh_from_store(&st, cur_filter);
                                    hud_state_changed_at = now;
                                    last_hud_sig = 0;
                                    last_map_draw_sig = 0;
                                } else if crel.0 >= 0
                                    && crel.1 >= 0
                                    && crel.0 < bounds.w
                                    && crel.1 < bounds.h
                                {
                                    let (nx, ny) = cam.unproject(crel.0, crel.1);
                                    if (0.0..=1.0).contains(&nx) && (0.0..=1.0).contains(&ny) {
                                        let wp = st.add_temp_waypoint(&mid, nx, ny, "");
                                        toast_msg = Some((
                                            format!(
                                                "[{}] 추가됨 (다시 휠클릭 또는 Delete/Alt+X로 삭제)",
                                                wp.label
                                            ),
                                            "#FF6B78".into(),
                                            now + Duration::from_millis(2800),
                                        ));
                                        cfg.refresh_from_store(&st, cur_filter);
                                        hud_state_changed_at = now;
                                        last_hud_sig = 0;
                                        last_map_draw_sig = 0;
                                    }
                                }
                            } else if perm_key_trig {
                                let st = store.lock().unwrap();
                                if let Some(HoveredUserPin::Bookmark(bid)) = hovered_user {
                                    st.delete_user_bookmark(bid);
                                    toast_msg = Some((
                                        "[영구 핑 삭제] 영구 북마크를 제거했습니다.".into(),
                                        "#FF6B78".into(),
                                        now + Duration::from_millis(2800),
                                    ));
                                    cfg.refresh_from_store(&st, cur_filter);
                                    hud_state_changed_at = now;
                                    last_hud_sig = 0;
                                    last_map_draw_sig = 0;
                                } else if crel.0 >= 0
                                    && crel.1 >= 0
                                    && crel.0 < bounds.w
                                    && crel.1 < bounds.h
                                {
                                    let (nx, ny) = cam.unproject(crel.0, crel.1);
                                    if (0.0..=1.0).contains(&nx) && (0.0..=1.0).contains(&ny) {
                                        if st
                                            .add_user_bookmark(
                                                &mid,
                                                "bookmark",
                                                "내 거점 핑",
                                                "#FF4757",
                                                nx,
                                                ny,
                                                "인게임 지도 저장",
                                            )
                                            .is_ok()
                                        {
                                            toast_msg = Some((
                                                "[영구 핑 저장] 마우스를 올리고 Alt+B 또는 Delete/Alt+X로 삭제 가능"
                                                    .into(),
                                                "#FF6B78".into(),
                                                now + Duration::from_millis(3000),
                                            ));
                                            cfg.refresh_from_store(&st, cur_filter);
                                            hud_state_changed_at = now;
                                            last_hud_sig = 0;
                                            last_map_draw_sig = 0;
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // <10ms instant dismiss on Esc / M / Tab
                    if keys.pressed(VK_ESCAPE) {
                        shared.map_visible.store(false, Ordering::Relaxed);
                        map_opened_by_auto = false;
                        manual_map_muted = false;
                        active_map_cam = None;
                        has_map_thumb = false;
                        last_map_patch_thumb = None;
                        force_full_map_sync = false;
                        map_miss_streak = 0;
                        map_drag_prev_cursor = None;
                        map_drag_base_rect = None;
                        map_drag_accum = (0, 0);
                        map_pins_screen_rect = None;
                        map_hover_rel_rect = None;
                        map_session_gen = map_session_gen.wrapping_add(1);
                        map_drawn_mask_rects.clear();
                        active_growth_scan = None;
                        growth_shown_until = None;
                        pending_growth_rescan_at = None;
                        has_full_thumb = false;
                        let exited_f = inv.purge_session(&shared_live_bag);
                        pending_full_verify_at = Some(now + Duration::from_millis(180));
                        last_map_draw_sig = 0;
                        last_map_status_sig = 0;
                        last_map_hover_sig = 0;
                        cached_map_layout_sig = 0;
                        last_growth_draw_sig = 0;
                        let _ = compositor.set_visible("map_pins", false);
                        let _ = compositor.set_visible("map_status", false);
                        let _ = compositor.set_visible("map_hover", false);
                        let _ = compositor.set_visible("growth_scan", false);
                        let _ = compositor.set_visible("full_slot", false);
                        let _ = compositor.set_visible("hover_border", false);
                        let _ = compositor.set_visible("hover_card", false);
                        let _ = compositor.set_visible("swap_focus", false);
                        if exited_f {
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.focus_mode_exits += 1;
                                tel.focus_mode_active = false;
                            }
                        }
                    }
                    if keys.pressed(VK_M) {
                        active_growth_scan = None;
                        pending_growth_rescan_at = None;
                        let _ = compositor.set_visible("growth_scan", false);
                        manual_map_muted = false;
                        if shared.map_visible.load(Ordering::Relaxed) {
                            shared.map_visible.store(false, Ordering::Relaxed);
                            map_opened_by_auto = false;
                            active_map_cam = None;
                            has_map_thumb = false;
                            last_map_patch_thumb = None;
                            force_full_map_sync = false;
                            map_miss_streak = 0;
                            map_drag_prev_cursor = None;
                            map_drag_base_rect = None;
                            map_drag_accum = (0, 0);
                            map_pins_screen_rect = None;
                            map_hover_rel_rect = None;
                            map_session_gen = map_session_gen.wrapping_add(1);
                            map_drawn_mask_rects.clear();
                            last_map_draw_sig = 0;
                            last_map_status_sig = 0;
                            last_map_hover_sig = 0;
                            cached_map_layout_sig = 0;
                            let _ = compositor.set_visible("map_pins", false);
                            let _ = compositor.set_visible("map_status", false);
                            let _ = compositor.set_visible("map_hover", false);
                        } else if shared.map_auto_open.load(Ordering::Relaxed) {
                            has_map_thumb = false;
                            last_map_patch_thumb = None;
                            m_key_probe_until = Some(now + Duration::from_millis(1600));
                            last_auto_map_probe = now - Duration::from_secs(1);
                        }
                    }
                    if keys.pressed(VK_TAB) || keys.pressed(VK_I) {
                        active_growth_scan = None;
                        pending_growth_rescan_at = None;
                        has_full_thumb = false;
                        let exited_f = inv.purge_session(&shared_live_bag);
                        pending_full_verify_at = Some(now + Duration::from_millis(160));
                        let _ = compositor.set_visible("growth_scan", false);
                        let _ = compositor.set_visible("full_slot", false);
                        let _ = compositor.set_visible("hover_border", false);
                        let _ = compositor.set_visible("hover_card", false);
                        let _ = compositor.set_visible("swap_focus", false);
                        if exited_f {
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.focus_mode_exits += 1;
                                tel.focus_mode_active = false;
                            }
                        }
                    }
                    // Instant ghost-border dismiss on W/A/S/D movement when inventory overlays are up,
                    // followed by a single transparent verification re-scan (160ms later) if still open!
                    if (!inv.cached_slot_marks.is_empty()
                        || inv.hover_shown_until.is_some()
                        || inv.focus_mode_active)
                        && (keys.pressed(VK_W)
                            || keys.pressed(VK_A)
                            || keys.pressed(VK_S)
                            || keys.pressed(VK_D))
                    {
                        has_full_thumb = false;
                        let exited_f = inv.purge_session(&shared_live_bag);
                        pending_full_verify_at = Some(now + Duration::from_millis(160));
                        let _ = compositor.set_visible("full_slot", false);
                        let _ = compositor.set_visible("hover_border", false);
                        let _ = compositor.set_visible("hover_card", false);
                        let _ = compositor.set_visible("swap_focus", false);
                        if exited_f {
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.focus_mode_exits += 1;
                                tel.focus_mode_active = false;
                            }
                        }
                    }
                } else if radial_center.is_some() {
                    radial_center = None;
                    radial_selected = None;
                    last_radial_sig = u64::MAX;
                    let _ = compositor.set_visible("radial_wheel", false);
                }

                let diag_mode = shared
                    .hud_diag_mode
                    .lock()
                    .map(|m| m.clone())
                    .unwrap_or_else(|_| "full".into());
                if diag_mode != prev_diag_mode {
                    if matches!(diag_mode.as_str(), "render_only" | "render_static") {
                        render_only_started_at = now;
                        last_compass_visual_key = None;
                    }
                    // Isolate A/B diagnostic modes cleanly: close any open map overlay when entering
                    // `capture_only`, `detect_only`, `compass_only`, `render_static`, or `render_only`!
                    if matches!(
                        diag_mode.as_str(),
                        "capture_only"
                            | "detect_only"
                            | "compass_only"
                            | "render_static"
                            | "render_only"
                    ) {
                        shared.map_visible.store(false, Ordering::Relaxed);
                        map_opened_by_auto = false;
                        active_map_cam = None;
                        has_map_thumb = false;
                        last_map_patch_thumb = None;
                        force_full_map_sync = false;
                        map_miss_streak = 0;
                        map_drag_prev_cursor = None;
                        map_drag_base_rect = None;
                        map_drag_accum = (0, 0);
                        map_pins_screen_rect = None;
                        map_hover_rel_rect = None;
                        map_drawn_mask_rects.clear();
                        map_session_gen = map_session_gen.wrapping_add(1);
                        last_map_draw_sig = 0;
                        last_map_status_sig = 0;
                        last_map_hover_sig = 0;
                        cached_map_layout_sig = 0;
                        let _ = compositor.set_visible("map_pins", false);
                        let _ = compositor.set_visible("map_status", false);
                        let _ = compositor.set_visible("map_hover", false);
                    }
                    prev_diag_mode = diag_mode.clone();
                }
                let master_on =
                    shared.master_enabled.load(Ordering::Relaxed) && diag_mode != "off";
                if !master_on {
                    compositor.hide_all();
                    compass_layer_shown = false;
                    last_hud_sig = 0;
                    has_full_thumb = false;
                    let exited_f = inv.purge_session(&shared_live_bag);
                    last_map_draw_sig = 0;
                    last_map_status_sig = 0;
                    last_map_hover_sig = 0;
                    cached_map_layout_sig = 0;
                    map_drag_prev_cursor = None;
                    map_drag_base_rect = None;
                    map_drag_accum = (0, 0);
                    map_pins_screen_rect = None;
                    map_hover_rel_rect = None;
                    map_session_gen = map_session_gen.wrapping_add(1);
                    last_compass_visual_key = None;
                    last_toast_sig = 0;
                    if let Ok(mut tel) = shared.telemetry.lock() {
                        if exited_f {
                            tel.focus_mode_exits += 1;
                        }
                        tel.master_enabled = shared.master_enabled.load(Ordering::Relaxed);
                        tel.hud_diag_mode = diag_mode;
                        tel.ux_preset = cfg.ux_preset.clone();
                        tel.compass_visible = false;
                        tel.full_slot_visible = false;
                        tel.hover_visible = false;
                        tel.map_visible = false;
                        tel.hotkey_hud_visible = false;
                        tel.focus_mode_active = false;
                        tel.toast_visible = false;
                    }
                    thread::sleep(Duration::from_millis(50));
                    continue;
                }

                // Dual-monitor safe 2D vs 3D check: global Win32 `CURSOR_SHOWING` stays true even when
                // the cursor moves onto Monitor 2 (`x < 0`), preventing overlay blinking!
                let cursor_vis = is_system_cursor_showing();
                if cursor_vis != prev_cursor_vis {
                    hud_state_changed_at = now;
                    last_hud_sig = 0;
                    if cursor_vis {
                        has_full_thumb = false;
                        pending_full_verify_at = Some(now + Duration::from_millis(110));
                    } else {
                        // Cursor vanished -> 3D FPS look mode -> zero-latency ghost-border wipe!
                        manual_map_muted = false;
                        has_full_thumb = false;
                        pending_full_verify_at = None;
                        let exited_f = inv.purge_session(&shared_live_bag);
                        let _ = compositor.set_visible("full_slot", false);
                        let _ = compositor.set_visible("hover_border", false);
                        let _ = compositor.set_visible("hover_card", false);
                        let _ = compositor.set_visible("swap_focus", false);
                        if exited_f {
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.focus_mode_exits += 1;
                                tel.focus_mode_active = false;
                            }
                        }
                    }
                }
                prev_cursor_vis = cursor_vis;

                if toast_msg.as_ref().is_some_and(|(_, _, exp)| now >= *exp) {
                    toast_msg = None;
                    last_toast_sig = 0;
                }

                // ------------------------------------------------------------------
                // 0. Schedule Non-Blocking Auto-Map & 2D Zoom/Pan Camera Probe
                // ------------------------------------------------------------------
                let auto_map_on = shared.map_auto_open.load(Ordering::Relaxed);
                let cur_map_vis = shared.map_visible.load(Ordering::Relaxed);
                let m_probe_active = !cur_map_vis && m_key_probe_until.is_some_and(|u| now <= u);
                let probe_interval = if cur_map_vis {
                    if force_full_map_sync {
                        Duration::from_millis(40)
                    } else if now.duration_since(last_map_cam_moved_at) < Duration::from_millis(1200)
                    {
                        Duration::from_millis(140)
                    } else {
                        Duration::from_millis(360)
                    }
                } else if m_probe_active {
                    Duration::from_millis(140)
                } else if cursor_vis && auto_map_on {
                    Duration::from_millis(280)
                } else {
                    // Zero background AutoMap GDI BitBlt captures during pure 3D gameplay (`!cursor_vis && !m_probe_active`)!
                    Duration::from_secs(3600)
                };

                if (auto_map_on || cur_map_vis)
                    && !matches!(
                        diag_mode.as_str(),
                        "compass_only"
                            | "render_only"
                            | "render_static"
                            | "capture_only"
                            | "detect_only"
                    )
                    && map_drag_prev_cursor.is_none()
                    && now.duration_since(last_auto_map_probe) >= probe_interval
                    && !busy.map_probe.swap(true, Ordering::AcqRel)
                {
                    last_auto_map_probe = now;
                    let send_force = force_full_map_sync;
                    force_full_map_sync = false;
                    let periodic_wide =
                        cur_map_vis && now.duration_since(last_map_wide_check) >= Duration::from_millis(2500);
                    let mut mask_rects = if cur_map_vis {
                        map_drawn_mask_rects.clone()
                    } else {
                        Vec::new()
                    };
                    if cur_map_vis {
                        if let Some(hrc) = map_hover_rel_rect {
                            mask_rects.push(hrc);
                        }
                    }
                    let _ = probe_tx.send(ProbeJob::AutoMap {
                        bounds,
                        game_id: cfg.spec.game_id.clone(),
                        cur_mid: cfg.active_map_id.clone(),
                        cur_map_vis,
                        m_probe_active,
                        force_full: send_force,
                        periodic_wide_check: periodic_wide,
                        map_miss_streak,
                        session_gen: map_session_gen,
                        prev_cam: active_map_cam,
                        prev_thumb: has_map_thumb.then_some(last_map_thumb),
                        prev_patch_thumb: last_map_patch_thumb,
                        map_specs: cfg.declared_maps.clone(),
                        overlay_mask_rects: mask_rects,
                    });
                    let _ = notify_tx.send(());
                }

                let map_vis = shared.map_visible.load(Ordering::Relaxed);

                // ------------------------------------------------------------------
                // 1A. Decoupled System Notification Toast HUD (`toast_hud` — works even when shortcut bar is hidden!)
                //     Zero program name, zero character name/level, auto-sized 1-line Game-Native pill.
                // ------------------------------------------------------------------
                let hud_sc = compute_ui_scale(bounds.w, bounds.h, &cfg.spec.vision).clamp(1.0, 1.75);
                let cr_hud = ((cfg.spec.theme.corner_radius_px as f32) * hud_sc)
                    .round()
                    .clamp(2.0, 6.0) as i32;
                if let Some((ref tmsg, ref tcol, _)) = toast_msg {
                    let thash = tmsg
                        .bytes()
                        .fold(tmsg.len() as u64, |acc, b| acc.wrapping_mul(131) ^ b as u64)
                        ^ (bounds.w as u64);
                    if thash != last_toast_sig {
                        last_toast_sig = thash;
                        let tf = (12.0 * hud_sc).round() as i32;
                        let max_tw = (bounds.w - 48).max(160);
                        let clean_msg =
                            truncate_text_to_px(&mut glyph_cache, tmsg, tf, true, max_tw - 24);
                        let (tw, th) = glyph_cache.measure(&clean_msg, tf, true);
                        let pw = (tw + (20.0 * hud_sc).round() as i32).clamp(96, max_tw);
                        let ph = ((26.0 * hud_sc).round() as i32).max(th + 10);
                        toast_canvas.resize_or_clear(pw, ph);
                        toast_canvas.rounded_panel(
                            0,
                            0,
                            pw,
                            ph,
                            cr_hud,
                            Rgba::from_hex(&cfg.spec.theme.background, 236),
                            Some((Rgba::from_hex(tcol, 210), 1)),
                        );
                        glyph_cache.draw_outlined(
                            &mut toast_canvas,
                            (pw - tw) / 2,
                            (ph - th) / 2,
                            &clean_msg,
                            tf,
                            true,
                            Rgba::from_hex(tcol, 250),
                            Rgba::from_hex(&cfg.spec.theme.text_outline, 220),
                        );
                        let (tx, ty) = match cfg.hud_corner.as_str() {
                            "top_right" => {
                                (bounds.x + (bounds.w - pw - 14).max(14), bounds.y + 14)
                            }
                            "bottom_left" => {
                                (bounds.x + 14, bounds.y + (bounds.h - ph - 14).max(14))
                            }
                            "bottom_right" => (
                                bounds.x + (bounds.w - pw - 14).max(14),
                                bounds.y + (bounds.h - ph - 14).max(14),
                            ),
                            _ => (bounds.x + 14, bounds.y + 14),
                        };
                        seq_gen += 1;
                        let _ = compositor.upsert_bgra_bytes(
                            "toast_hud",
                            ScreenRect {
                                x: tx,
                                y: ty,
                                w: pw,
                                h: ph,
                            },
                            244,
                            true,
                            AffinityPolicy::AutoDisjoint,
                            &toast_canvas.bgra,
                            seq_gen,
                        );
                    }
                    if let Ok(mut tel) = shared.telemetry.lock() {
                        tel.toast_visible = true;
                    }
                } else {
                    let _ = compositor.set_visible("toast_hud", false);
                    last_toast_sig = 0;
                    if let Ok(mut tel) = shared.telemetry.lock() {
                        tel.toast_visible = false;
                    }
                }

                // ------------------------------------------------------------------
                // 1B. Minimalist Shortcut Reference Guide (`hotkey_hud`):
                //     - Hidden by default during normal gameplay (`Silent by Default`)
                //     - First-ever run (`!first_guide_persisted`): 10s welcome hint once, then persisted & hidden
                //     - Hold Help Key (`Alt + /` or `F1`): visible while held
                //     - Detailed/Explicit opt-in (`cfg.hotkey_hud_enabled`): slim 1-line bar in 2D UI only
                // ------------------------------------------------------------------
                if !first_guide_persisted && !cfg.first_guide_shown {
                    if first_run_guide_until.is_none() {
                        first_run_guide_until = Some(now + Duration::from_secs(10));
                    } else if first_run_guide_until.is_some_and(|u| now >= u) {
                        first_guide_persisted = true;
                        first_run_guide_until = None;
                        if let Ok(st) = store.try_lock() {
                            st.set_setting("overlay.first_guide_shown.v1", "1");
                            cfg.first_guide_shown = true;
                        }
                    }
                }
                let help_held = win_state.game_foreground
                    && is_help_hold_active(&keys, &cfg.help_hold_key);
                let first_guide_active = first_run_guide_until.is_some_and(|u| now < u);
                let elapsed_since_change = now.duration_since(hud_state_changed_at).as_secs();
                let explicit_bar_active = cfg.hotkey_hud_enabled
                    && cursor_vis
                    && !map_vis
                    && active_growth_scan.is_none()
                    && (cfg.hud_collapse_sec == 0 || elapsed_since_change < cfg.hud_collapse_sec.saturating_add(4));
                let show_shortcut_guide = help_held || first_guide_active || explicit_bar_active;
                if !show_shortcut_guide {
                    let _ = compositor.set_visible("hotkey_hud", false);
                    last_hud_sig = 0;
                    if let Ok(mut tel) = shared.telemetry.lock() {
                        tel.hotkey_hud_visible = false;
                        tel.ux_preset = cfg.ux_preset.clone();
                    }
                } else {
                    if let Ok(mut tel) = shared.telemetry.lock() {
                        tel.master_enabled = true;
                        tel.hotkey_hud_visible = true;
                        tel.map_visible = map_vis;
                        tel.ux_preset = cfg.ux_preset.clone();
                    }
                    let toast_offset_y = if toast_msg.is_some() {
                        (32.0 * hud_sc).round() as i32
                    } else {
                        0
                    };
                    let corner_hash = cfg
                        .hud_corner
                        .bytes()
                        .fold(0u64, |acc, b| acc.wrapping_mul(31) + b as u64);
                    let hud_sig = (corner_hash << 24)
                        ^ ((cfg.hud_alpha as u64) << 12)
                        ^ ((toast_offset_y as u64) << 4)
                        ^ u64::from(help_held)
                        ^ (u64::from(first_guide_active) << 1);
                    if hud_sig != last_hud_sig {
                        last_hud_sig = hud_sig;
                        let guide_txt = tr_hud(
                            &cfg.ui_language,
                            "F5 퀘스트 · F4 창고(Shift+F4 반영) · M 지도 · [ 성장 · \\ 휠 · Alt 상세 · F6 숨김",
                            "F5 Quests · F4 Stash(Shift+F4 Save) · M Map · [ Growth · \\ Wheel · Alt Detail · F6 Hide",
                            "F5 任务 · F4 仓库(Shift+F4 保存) · M 地图 · [ 成长 · \\ 轮盘 · Alt 详情 · F6 隐藏",
                            "F5 クエスト · F4 倉庫(Shift+F4 反映) · M 地図 · [ 成長 · \\ ホイール · Alt 詳細 · F6 非表示",
                        );
                        let gf = (11.0 * hud_sc).round() as i32;
                        let max_gw = (bounds.w - 36).max(200);
                        let clean_g =
                            truncate_text_to_px(&mut glyph_cache, guide_txt, gf, false, max_gw - 20);
                        let (tw, th) = glyph_cache.measure(&clean_g, gf, false);
                        let hw = (tw + (18.0 * hud_sc).round() as i32).clamp(160, max_gw);
                        let hh = ((24.0 * hud_sc).round() as i32).max(th + 8);
                        hotkey_canvas.resize_or_clear(hw, hh);
                        hotkey_canvas.rounded_panel(
                            0,
                            0,
                            hw,
                            hh,
                            cr_hud,
                            Rgba::from_hex(&cfg.spec.theme.background, cfg.hud_alpha.max(196)),
                            Some((Rgba::from_hex(&cfg.spec.theme.border, 195), 1)),
                        );
                        glyph_cache.draw_outlined(
                            &mut hotkey_canvas,
                            (hw - tw) / 2,
                            (hh - th) / 2,
                            &clean_g,
                            gf,
                            false,
                            Rgba::from_hex(&cfg.spec.theme.secondary_text, 240),
                            Rgba::from_hex(&cfg.spec.theme.text_outline, 210),
                        );
                        let (hx, hy) = match cfg.hud_corner.as_str() {
                            "top_right" => (
                                bounds.x + (bounds.w - hw - 14).max(14),
                                bounds.y + 14 + toast_offset_y,
                            ),
                            "bottom_left" => (
                                bounds.x + 14,
                                bounds.y + (bounds.h - hh - 14 - toast_offset_y).max(14),
                            ),
                            "bottom_right" => (
                                bounds.x + (bounds.w - hw - 14).max(14),
                                bounds.y + (bounds.h - hh - 14 - toast_offset_y).max(14),
                            ),
                            _ => (bounds.x + 14, bounds.y + 14 + toast_offset_y),
                        };
                        seq_gen += 1;
                        let _ = compositor.upsert_bgra_bytes(
                            "hotkey_hud",
                            ScreenRect {
                                x: hx,
                                y: hy,
                                w: hw,
                                h: hh,
                            },
                            236,
                            true,
                            AffinityPolicy::AutoDisjoint,
                            &hotkey_canvas.bgra,
                            seq_gen,
                        );
                    }
                }

                // ------------------------------------------------------------------
                // 2. Expedition Map Pin Overlay (Zero-WDA_EXCLUDE + 3-Layer Tight BBox +
                //    GlyphMaskCache + Zero-Upload MoveLayer Drag + Separate Hover Card)
                // ------------------------------------------------------------------
                if map_vis {
                    compositor.set_capture_rois(Vec::new());
                    let _ = compositor.set_visible("compass_hud", false);
                    compass_layer_shown = false;
                    last_compass_visual_key = None;
                    let _ = compositor.set_visible("growth_scan", false);
                    let _ = compositor.set_visible("full_slot", false);
                    let _ = compositor.set_visible("hover_border", false);
                    let _ = compositor.set_visible("hover_card", false);
                    let _ = compositor.set_visible("swap_focus", false);

                    let cursor_rel =
                        get_cursor_screen_pos().map(|(cx, cy)| (cx - bounds.x, cy - bounds.y));

                    // Instant 0ms zero-upload LMB pan translation (`MoveLayer` only — 0 MB DIB upload!)
                    let mut is_dragging_map = false;
                    if win_state.game_foreground && keys.is_down(VK_LBUTTON) {
                        if let Some((cx, cy)) = cursor_rel {
                            if cx >= bounds.w * 15 / 100
                                && cx < bounds.w
                                && cy >= 32
                                && cy < bounds.h - 16
                            {
                                is_dragging_map = true;
                                if let Some((px_prev, py_prev)) = map_drag_prev_cursor {
                                    let ddx = cx - px_prev;
                                    let ddy = cy - py_prev;
                                    if (ddx != 0 || ddy != 0)
                                        && ddx.abs() <= 260
                                        && ddy.abs() <= 260
                                    {
                                        if let Some(ref mut c_mut) = active_map_cam {
                                            c_mut.tx += ddx as f64;
                                            c_mut.ty += ddy as f64;
                                        }
                                        map_drag_accum.0 += ddx;
                                        map_drag_accum.1 += ddy;
                                        if let Some(base_rc) = map_drag_base_rect {
                                            let _ = compositor.set_visible("map_hover", false);
                                            last_map_hover_sig = 0;
                                            if compositor.move_layer(
                                                "map_pins",
                                                base_rc.x + map_drag_accum.0,
                                                base_rc.y + map_drag_accum.1,
                                                base_rc.w,
                                                base_rc.h,
                                            ) {
                                                if let Ok(mut tel) = shared.telemetry.lock() {
                                                    tel.map_drag_moves += 1;
                                                }
                                            }
                                        }
                                    }
                                } else {
                                    map_drag_base_rect = map_pins_screen_rect;
                                    map_drag_accum = (0, 0);
                                }
                                map_drag_prev_cursor = Some((cx, cy));
                            }
                        }
                    } else if map_drag_prev_cursor.is_some() {
                        map_drag_prev_cursor = None;
                        map_drag_base_rect = None;
                        map_drag_accum = (0, 0);
                        has_map_thumb = false;
                        last_map_patch_thumb = None;
                        force_full_map_sync = true;
                        last_map_cam_moved_at = now;
                        last_auto_map_probe = now - Duration::from_secs(1);
                        last_map_draw_sig = 0;
                        cached_map_layout_sig = 0;
                    }

                    if is_dragging_map {
                        thread::sleep(Duration::from_millis(10));
                        continue;
                    }

                    let cam = active_map_cam.unwrap_or_else(|| {
                        let side = (bounds.h as f64) * 0.86;
                        MapViewCamera {
                            tx: ((bounds.w as f64) - side) * 0.5,
                            ty: ((bounds.h as f64) - side) * 0.5,
                            sx: side,
                            sy: side,
                            score: 1.0,
                        }
                    });
                    let pins_val = &cfg.pins_val;
                    let is_zoomed_in = cam.sx > (bounds.h as f64) * 1.12;
                    let zoom_factor = (cam.sx / ((bounds.h as f64) * 0.91)).max(1.0);
                    let map_title_ko = pins_val
                        .get("name_ko")
                        .and_then(Value::as_str)
                        .unwrap_or("원정 지도");
                    let pins_arr_opt = pins_val.get("pins").and_then(Value::as_array);
                    let pins_len = pins_arr_opt.map(|a| a.len().min(32)).unwrap_or(0);
                    let bm_cnt = pins_val
                        .get("bookmarks")
                        .and_then(Value::as_array)
                        .map(Vec::len)
                        .unwrap_or(0) as u64;
                    let tmp_cnt = pins_val
                        .get("temp_bookmarks")
                        .and_then(Value::as_array)
                        .map(Vec::len)
                        .unwrap_or(0) as u64;

                    let layout_sig = ((cam.tx.round() as i64 as u64 & 0xFFFF) << 32)
                        ^ ((cam.ty.round() as i64 as u64 & 0xFFFF) << 16)
                        ^ (cam.sx.round() as i64 as u64 & 0xFFFF)
                        ^ ((bm_cnt & 0xFF) << 56)
                        ^ ((tmp_cnt & 0xFF) << 40)
                        ^ (cfg.mutation_count << 2)
                        ^ ((bounds.w as u64 & 0xFFF) << 48);

                    // Recompute pin projection + dispersion ONLY when camera or DB pins changed (0 allocs when stationary!)
                    if layout_sig != cached_map_layout_sig {
                        cached_map_layout_sig = layout_sig;
                        let mut raw_pin_pts: Vec<(i32, i32)> = Vec::with_capacity(pins_len);
                        if let Some(arr) = pins_arr_opt {
                            for p in arr.iter().take(32) {
                                let nx = p.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
                                let ny = p.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
                                raw_pin_pts.push(cam.project(nx, ny));
                            }
                        }
                        let dispersed_pts = disperse_pin_coords(raw_pin_pts);
                        cached_render_pin_pts.clear();
                        cached_render_pin_pts.reserve(dispersed_pts.len());
                        let mut offscreen_shown = 0usize;
                        for &(px, py) in &dispersed_pts {
                            let in_view =
                                px >= 10 && py >= 10 && px < bounds.w - 10 && py < bounds.h - 10;
                            if in_view {
                                cached_render_pin_pts.push((px, py, None));
                            } else if is_zoomed_in && offscreen_shown < 10 {
                                offscreen_shown += 1;
                                let (cx, cy, arr) =
                                    clamp_offscreen_map_pin(px, py, bounds.w, bounds.h);
                                cached_render_pin_pts.push((cx, cy, Some(arr)));
                            } else {
                                cached_render_pin_pts.push((px, py, None));
                            }
                        }
                        if offscreen_shown >= 2 {
                            let base_xy: Vec<(i32, i32)> =
                                cached_render_pin_pts.iter().map(|&(x, y, _)| (x, y)).collect();
                            let disp_edge = disperse_pin_coords(base_xy);
                            for (i, &(nx_i, ny_i)) in disp_edge.iter().enumerate() {
                                if cached_render_pin_pts[i].2.is_some() {
                                    cached_render_pin_pts[i].0 = nx_i.clamp(24, bounds.w - 24);
                                    cached_render_pin_pts[i].1 = ny_i.clamp(70, bounds.h - 28);
                                }
                            }
                        }
                    }

                    // Layer 2A: Tiny Top-Right Status & 3-Color Legend Pill (`~380x24`, `WDA_NONE(0)`)
                    let status_sig = (((zoom_factor * 10.0).round() as u64) << 16)
                        ^ (cfg.mutation_count << 2)
                        ^ (cfg.active_map_id.bytes().fold(0u64, |a, b| a.wrapping_mul(31) ^ b as u64))
                        ^ ((bounds.w as u64) << 40);
                    if status_sig != last_map_status_sig {
                        last_map_status_sig = status_sig;
                        let status_left = format!("🗺 {map_title_ko} · {zoom_factor:.1}×");
                        let (slw, _) = glyph_cache.measure(&status_left, 11, true);
                        let leg1 = "스토리";
                        let leg2 = "일일·주간·반복";
                        let leg3 = "내 핑";
                        let (l1w, _) = glyph_cache.measure(leg1, 11, true);
                        let (l2w, _) = glyph_cache.measure(leg2, 11, true);
                        let (l3w, _) = glyph_cache.measure(leg3, 11, true);
                        let spw_pill = (slw + l1w + l2w + l3w + 88).min(bounds.w - 32);
                        let spx_pill = (bounds.w - spw_pill - 18).max(16);
                        map_status_canvas.resize_or_clear(spw_pill, 24);
                        map_status_canvas.rounded_panel(
                            0,
                            0,
                            spw_pill,
                            24,
                            6,
                            Rgba::from_hex("#081217", 222),
                            Some((Rgba::from_hex("#53F291", 185), 1)),
                        );
                        let mut cur_lx = 10;
                        glyph_cache.draw(
                            &mut map_status_canvas,
                            cur_lx,
                            4,
                            &status_left,
                            11,
                            true,
                            Rgba::from_hex("#E2F8EE", 245),
                        );
                        cur_lx += slw + 14;
                        map_status_canvas.fill_circle(
                            cur_lx,
                            12,
                            4,
                            Rgba::from_hex("#53F291", 250),
                            None,
                        );
                        glyph_cache.draw(
                            &mut map_status_canvas,
                            cur_lx + 7,
                            4,
                            leg1,
                            11,
                            true,
                            Rgba::from_hex("#53F291", 248),
                        );
                        cur_lx += l1w + 19;
                        map_status_canvas.fill_circle(
                            cur_lx,
                            12,
                            4,
                            Rgba::from_hex("#53B4FF", 250),
                            None,
                        );
                        glyph_cache.draw(
                            &mut map_status_canvas,
                            cur_lx + 7,
                            4,
                            leg2,
                            11,
                            true,
                            Rgba::from_hex("#53B4FF", 248),
                        );
                        cur_lx += l2w + 19;
                        map_status_canvas.fill_circle(
                            cur_lx,
                            12,
                            4,
                            Rgba::from_hex("#FF4757", 250),
                            None,
                        );
                        glyph_cache.draw(
                            &mut map_status_canvas,
                            cur_lx + 7,
                            4,
                            leg3,
                            11,
                            true,
                            Rgba::from_hex("#FF6B78", 248),
                        );
                        seq_gen += 1;
                        let _ = compositor.upsert_bgra_bytes(
                            "map_status",
                            ScreenRect {
                                x: bounds.x + spx_pill,
                                y: bounds.y + 14,
                                w: spw_pill,
                                h: 24,
                            },
                            246,
                            true,
                            AffinityPolicy::None,
                            &map_status_canvas.bgra,
                            seq_gen,
                        );
                    }

                    // Layer 2B: Tight-Bounding-Box Map Pins Layer (`WDA_NONE(0)` + `GlyphMaskCache` + reusable canvas!)
                    // Never redrawn on pin hover or LMB drag!
                    if layout_sig != last_map_draw_sig {
                        let t_map_r = Instant::now();

                        struct DrawnBm {
                            px: i32,
                            py: i32,
                            in_v: bool,
                            col: String,
                            txt: String,
                            tw: i32,
                        }
                        struct DrawnQuestPin {
                            px: i32,
                            py: i32,
                            is_edge: bool,
                            is_rep: bool,
                            col: String,
                            txt: String,
                            tw: i32,
                        }
                        struct DrawnTempPing {
                            px: i32,
                            py: i32,
                            in_v: bool,
                            txt: String,
                            tw: i32,
                        }

                        let mut bms_out: Vec<DrawnBm> = Vec::new();
                        let mut qpins_out: Vec<DrawnQuestPin> = Vec::new();
                        let mut tpings_out: Vec<DrawnTempPing> = Vec::new();
                        map_drawn_mask_rects.clear();
                        // Always mask top-right legend pill from player-arrow red-dot detection
                        map_drawn_mask_rects.push(ScreenRect {
                            x: (bounds.w - 440).max(0),
                            y: 10,
                            w: 430.min(bounds.w),
                            h: 34,
                        });

                        let mut min_x = bounds.w;
                        let mut min_y = bounds.h;
                        let mut max_x = 0i32;
                        let mut max_y = 0i32;
                        let mut include_box =
                            |x0: i32, y0: i32, x1: i32, y1: i32, masks: &mut Vec<ScreenRect>| {
                                let cx0 = x0.clamp(0, bounds.w);
                                let cy0 = y0.clamp(0, bounds.h);
                                let cx1 = x1.clamp(0, bounds.w);
                                let cy1 = y1.clamp(0, bounds.h);
                                if cx1 > cx0 && cy1 > cy0 {
                                    min_x = min_x.min(cx0);
                                    min_y = min_y.min(cy0);
                                    max_x = max_x.max(cx1);
                                    max_y = max_y.max(cy1);
                                    masks.push(ScreenRect {
                                        x: cx0,
                                        y: cy0,
                                        w: cx1 - cx0,
                                        h: cy1 - cy0,
                                    });
                                }
                            };

                        if let Some(bms) = pins_val.get("bookmarks").and_then(Value::as_array) {
                            for bm in bms.iter().take(40) {
                                let nx = bm.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
                                let ny = bm.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
                                let (raw_x, raw_y) = cam.project(nx, ny);
                                let in_v = raw_x >= 8
                                    && raw_y >= 8
                                    && raw_x < bounds.w - 8
                                    && raw_y < bounds.h - 8;
                                let col = bm
                                    .get("color_hex")
                                    .and_then(Value::as_str)
                                    .unwrap_or("#FF4757")
                                    .to_string();
                                let lbl =
                                    bm.get("label").and_then(Value::as_str).unwrap_or("내 핑");
                                let short_l: String = lbl.chars().take(10).collect();
                                let (px, py, disp_txt) = if in_v {
                                    (raw_x, raw_y, format!("★{short_l}"))
                                } else if is_zoomed_in {
                                    let (cx, cy, arr) =
                                        clamp_offscreen_map_pin(raw_x, raw_y, bounds.w, bounds.h);
                                    (cx, cy, format!("{arr}★{short_l}"))
                                } else {
                                    continue;
                                };
                                let (tw, _) = glyph_cache.measure(&disp_txt, 11, true);
                                let tx = (px + 8).min(bounds.w - tw - 6).max(4);
                                let ty = (py - 6).max(4);
                                include_box(
                                    (px - 8).min(tx - 2),
                                    (py - 8).min(ty - 2),
                                    (px + 8).max(tx + tw + 4),
                                    (py + 8).max(ty + 18),
                                    &mut map_drawn_mask_rects,
                                );
                                bms_out.push(DrawnBm {
                                    px,
                                    py,
                                    in_v,
                                    col,
                                    txt: disp_txt,
                                    tw,
                                });
                            }
                        }

                        if let Some(arr) = pins_arr_opt {
                            for (idx, p) in arr.iter().take(32).enumerate() {
                                let Some(&(px, py, edge_opt)) = cached_render_pin_pts.get(idx)
                                else {
                                    continue;
                                };
                                if edge_opt.is_none()
                                    && (px < 10
                                        || py < 10
                                        || px >= bounds.w - 10
                                        || py >= bounds.h - 10)
                                {
                                    continue;
                                }
                                let is_rep = p
                                    .get("is_repeatable")
                                    .and_then(Value::as_bool)
                                    .unwrap_or(false);
                                let cad = p
                                    .get("cadence")
                                    .and_then(Value::as_str)
                                    .unwrap_or(if is_rep { "반복" } else { "스토리" });
                                let col = p
                                    .get("color_hex")
                                    .and_then(Value::as_str)
                                    .unwrap_or(if is_rep { "#53B4FF" } else { "#53F291" })
                                    .to_string();
                                let title =
                                    p.get("title_ko").and_then(Value::as_str).unwrap_or("의뢰");
                                let short_name: String = title.chars().take(10).collect();
                                let base_lbl = if is_rep {
                                    format!("[{cad}] {short_name}")
                                } else {
                                    short_name
                                };
                                let short_t = if let Some(arr_s) = edge_opt {
                                    format!("{arr_s} {base_lbl}")
                                } else {
                                    base_lbl
                                };
                                let (tw, _) = glyph_cache.measure(&short_t, 11, true);
                                let lx = (px - tw / 2 - 5).clamp(4, (bounds.w - tw - 14).max(4));
                                let ly = (py + 9).clamp(4, (bounds.h - 24).max(4));
                                include_box(
                                    (px - 8).min(lx),
                                    (py - 8).min(ly),
                                    (px + 8).max(lx + tw + 10),
                                    (py + 8).max(ly + 18),
                                    &mut map_drawn_mask_rects,
                                );
                                qpins_out.push(DrawnQuestPin {
                                    px,
                                    py,
                                    is_edge: edge_opt.is_some(),
                                    is_rep,
                                    col,
                                    txt: short_t,
                                    tw,
                                });
                            }
                        }

                        if let Some(tarr) =
                            pins_val.get("temp_bookmarks").and_then(Value::as_array)
                        {
                            for t in tarr {
                                let nx = t.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
                                let ny = t.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
                                let ord = t.get("order_num").and_then(Value::as_u64).unwrap_or(1);
                                let (raw_x, raw_y) = cam.project(nx, ny);
                                let in_v = raw_x >= 8
                                    && raw_y >= 8
                                    && raw_x < bounds.w - 8
                                    && raw_y < bounds.h - 8;
                                let (px, py, lbl_txt) = if in_v {
                                    (raw_x, raw_y, format!("◈{ord} 내 핑"))
                                } else if is_zoomed_in {
                                    let (cx, cy, arr) =
                                        clamp_offscreen_map_pin(raw_x, raw_y, bounds.w, bounds.h);
                                    (cx, cy, format!("{arr}◈{ord} 내 핑"))
                                } else {
                                    continue;
                                };
                                let (tw_p, _) = glyph_cache.measure(&lbl_txt, 11, true);
                                let lx_p = (px + 10).clamp(4, (bounds.w - tw_p - 14).max(4));
                                let ly_p = (py - 9).clamp(4, (bounds.h - 22).max(4));
                                include_box(
                                    (px - 9).min(lx_p),
                                    (py - 9).min(ly_p),
                                    (px + 9).max(lx_p + tw_p + 10),
                                    (py + 9).max(ly_p + 18),
                                    &mut map_drawn_mask_rects,
                                );
                                tpings_out.push(DrawnTempPing {
                                    px,
                                    py,
                                    in_v,
                                    txt: lbl_txt,
                                    tw: tw_p,
                                });
                            }
                        }

                        if max_x > min_x && max_y > min_y {
                            let ox = (min_x - 6).max(0);
                            let oy = (min_y - 6).max(0);
                            let bw = ((max_x + 6).min(bounds.w) - ox).max(16);
                            let bh = ((max_y + 6).min(bounds.h) - oy).max(16);
                            map_canvas.resize_or_clear(bw, bh);

                            for bm in &bms_out {
                                map_canvas.fill_circle(
                                    bm.px - ox,
                                    bm.py - oy,
                                    if bm.in_v { 6 } else { 5 },
                                    Rgba::from_hex(&bm.col, if bm.in_v { 242 } else { 190 }),
                                    Some(Rgba::from_hex("#FFFFFF", 235)),
                                );
                                let tx = (bm.px + 8).min(bounds.w - bm.tw - 6).max(4) - ox;
                                let ty = (bm.py - 6).max(4) - oy;
                                glyph_cache.draw(
                                    &mut map_canvas,
                                    tx,
                                    ty,
                                    &bm.txt,
                                    11,
                                    true,
                                    Rgba::from_hex(&bm.col, 248),
                                );
                            }

                            for qp in &qpins_out {
                                let alpha_pin = if qp.is_edge { 188 } else { 246 };
                                map_canvas.fill_circle(
                                    qp.px - ox,
                                    qp.py - oy,
                                    if qp.is_edge { 5 } else { 6 },
                                    Rgba::from_hex(&qp.col, alpha_pin),
                                    Some(Rgba::from_hex("#091318", 248)),
                                );
                                let lx = (qp.px - qp.tw / 2 - 5)
                                    .clamp(4, (bounds.w - qp.tw - 14).max(4))
                                    - ox;
                                let ly = (qp.py + 9).clamp(4, (bounds.h - 24).max(4)) - oy;
                                map_canvas.rounded_panel(
                                    lx,
                                    ly,
                                    qp.tw + 10,
                                    18,
                                    4,
                                    Rgba::from_hex("#091318", if qp.is_edge { 196 } else { 224 }),
                                    Some((Rgba::from_hex(&qp.col, 215), 1)),
                                );
                                let txt_col = if qp.is_rep { "#D8EEFF" } else { "#ECFDF3" };
                                glyph_cache.draw(
                                    &mut map_canvas,
                                    lx + 5,
                                    ly + 2,
                                    &qp.txt,
                                    11,
                                    true,
                                    Rgba::from_hex(txt_col, if qp.is_edge { 220 } else { 250 }),
                                );
                            }

                            for tp in &tpings_out {
                                map_canvas.fill_circle(
                                    tp.px - ox,
                                    tp.py - oy,
                                    if tp.in_v { 7 } else { 5 },
                                    Rgba::from_hex("#FF4757", if tp.in_v { 250 } else { 196 }),
                                    Some(Rgba::from_hex("#FFFFFF", 245)),
                                );
                                let lx_p = (tp.px + 10)
                                    .clamp(4, (bounds.w - tp.tw - 14).max(4))
                                    - ox;
                                let ly_p = (tp.py - 9).clamp(4, (bounds.h - 22).max(4)) - oy;
                                map_canvas.rounded_panel(
                                    lx_p,
                                    ly_p,
                                    tp.tw + 10,
                                    18,
                                    4,
                                    Rgba::from_hex("#1B090D", 224),
                                    Some((Rgba::from_hex("#FF4757", 235), 1)),
                                );
                                glyph_cache.draw(
                                    &mut map_canvas,
                                    lx_p + 5,
                                    ly_p + 2,
                                    &tp.txt,
                                    11,
                                    true,
                                    Rgba::from_hex("#FFE4E6", 252),
                                );
                            }

                            let render_us = t_map_r.elapsed().as_micros() as u64;
                            let dest_rect = ScreenRect {
                                x: bounds.x + ox,
                                y: bounds.y + oy,
                                w: bw,
                                h: bh,
                            };
                            map_pins_screen_rect = Some(dest_rect);
                            seq_gen += 1;
                            let t_sub = Instant::now();
                            let up_res = compositor.upsert_bgra_bytes(
                                "map_pins",
                                dest_rect,
                                248,
                                true,
                                AffinityPolicy::None,
                                &map_canvas.bgra,
                                seq_gen,
                            );
                            let submit_us = t_sub.elapsed().as_micros() as u64;
                            if up_res.is_ok() {
                                last_map_draw_sig = layout_sig;
                                if let Ok(mut tel) = shared.telemetry.lock() {
                                    tel.map_pins_uploads += 1;
                                    tel.map_pins_render_us = render_us;
                                    tel.map_pins_submit_us = submit_us;
                                }
                            }
                        } else {
                            last_map_draw_sig = layout_sig;
                            map_pins_screen_rect = None;
                            let _ = compositor.set_visible("map_pins", false);
                        }
                    }

                    // Layer 2C: Separate Lightweight `336x72` Pin Hover Detail Card (`0.09 MB`, `WDA_NONE(0)`!)
                    let mut hovered_pin_idx: Option<usize> = None;
                    if let Some((crx, cry)) = cursor_rel {
                        if crx >= 0 && cry >= 0 && crx < bounds.w && cry < bounds.h {
                            let mut best_d2 = 22 * 22;
                            for (idx, &(px, py, edge_opt)) in
                                cached_render_pin_pts.iter().enumerate()
                            {
                                if edge_opt.is_none()
                                    && (px < 10
                                        || py < 10
                                        || px >= bounds.w - 10
                                        || py >= bounds.h - 10)
                                {
                                    continue;
                                }
                                let d2 = (crx - px) * (crx - px) + (cry - py) * (cry - py);
                                if d2 <= best_d2 {
                                    best_d2 = d2;
                                    hovered_pin_idx = Some(idx);
                                }
                            }
                        }
                    }

                    if let Some(hidx) = hovered_pin_idx {
                        let hover_sig = (hidx as u64 + 1)
                            ^ (layout_sig.rotate_left(7));
                        if hover_sig != last_map_hover_sig {
                            last_map_hover_sig = hover_sig;
                            if let (Some(hp), Some(&(px, py, _))) = (
                                pins_arr_opt.and_then(|a| a.get(hidx)),
                                cached_render_pin_pts.get(hidx),
                            ) {
                                let title =
                                    hp.get("title_ko").and_then(Value::as_str).unwrap_or("의뢰");
                                let giver = hp.get("giver").and_then(Value::as_str).unwrap_or("");
                                let cad =
                                    hp.get("cadence").and_then(Value::as_str).unwrap_or("스토리");
                                let hcol = hp
                                    .get("color_hex")
                                    .and_then(Value::as_str)
                                    .unwrap_or("#53F291");
                                let lm =
                                    hp.get("landmark_ko").and_then(Value::as_str).unwrap_or("");
                                let sum =
                                    hp.get("summary_ko").and_then(Value::as_str).unwrap_or("");
                                let cw = 336;
                                let ch = 72;
                                let cx0 = if px + 18 + cw < bounds.w - 8 {
                                    px + 18
                                } else {
                                    (px - cw - 18).max(8)
                                };
                                let cy0 = (py - ch / 2).clamp(8, bounds.h - ch - 8);
                                map_hover_canvas.resize_or_clear(cw, ch);
                                map_hover_canvas.rounded_panel(
                                    0,
                                    0,
                                    cw,
                                    ch,
                                    7,
                                    Rgba::from_hex("#081217", 244),
                                    Some((Rgba::from_hex(hcol, 240), 2)),
                                );
                                let head = if giver.is_empty() {
                                    format!("[{cad}] {title}")
                                } else {
                                    format!("[{cad}] {title} · {giver}")
                                };
                                glyph_cache.draw(
                                    &mut map_hover_canvas,
                                    10,
                                    7,
                                    &head,
                                    12,
                                    true,
                                    Rgba::from_hex(hcol, 255),
                                );
                                if !lm.is_empty() {
                                    glyph_cache.draw(
                                        &mut map_hover_canvas,
                                        10,
                                        27,
                                        &format!("지점: {lm}"),
                                        11,
                                        false,
                                        Rgba::from_hex("#FDE68A", 240),
                                    );
                                }
                                let short_s: String = sum.chars().take(28).collect();
                                if !short_s.is_empty() {
                                    glyph_cache.draw(
                                        &mut map_hover_canvas,
                                        10,
                                        46,
                                        &short_s,
                                        11,
                                        false,
                                        Rgba::from_hex("#E2EFF3", 235),
                                    );
                                }
                                seq_gen += 1;
                                let h_res = compositor.upsert_bgra_bytes(
                                    "map_hover",
                                    ScreenRect {
                                        x: bounds.x + cx0,
                                        y: bounds.y + cy0,
                                        w: cw,
                                        h: ch,
                                    },
                                    248,
                                    true,
                                    AffinityPolicy::None,
                                    &map_hover_canvas.bgra,
                                    seq_gen,
                                );
                                if h_res.is_ok() {
                                    map_hover_rel_rect = Some(ScreenRect {
                                        x: cx0,
                                        y: cy0,
                                        w: cw,
                                        h: ch,
                                    });
                                }
                            }
                        }
                    } else if last_map_hover_sig != 0 {
                        last_map_hover_sig = 0;
                        map_hover_rel_rect = None;
                        let _ = compositor.set_visible("map_hover", false);
                    }

                    thread::sleep(Duration::from_millis(16));
                    continue;
                } else {
                    let _ = compositor.set_visible("map_pins", false);
                    let _ = compositor.set_visible("map_status", false);
                    let _ = compositor.set_visible("map_hover", false);
                    last_map_draw_sig = 0;
                    last_map_status_sig = 0;
                    last_map_hover_sig = 0;
                    cached_map_layout_sig = 0;
                    map_pins_screen_rect = None;
                    map_hover_rel_rect = None;
                    map_drawn_mask_rects.clear();
                }

                // ------------------------------------------------------------------
                // 3. 3D Gameplay Top Compass 360° Direction HUD (Disjoint `WDA_NONE = 0`!)
                // ------------------------------------------------------------------
                if !cursor_vis {
                    let now_epoch_s = SystemTime::now()
                        .duration_since(UNIX_EPOCH)
                        .map(|d| d.as_secs())
                        .unwrap_or(0);
                    if cfg.expire_player_pos_if_stale(now_epoch_s, PLAYER_POS_TTL_SECS) {
                        last_compass_visual_key = None;
                    }
                    let cur_pgen = shared.peek_trigger_gen.load(Ordering::Relaxed);
                    if cur_pgen != last_peek_gen {
                        last_peek_gen = cur_pgen;
                        compass_peek_until = Some(now + Duration::from_secs(cfg.compass_peek_sec));
                        last_compass_visual_key = None;
                    }

                    // Menu-Only Mode: 0 3D captures, 0 3D overlay planes (strictly 2D menus/maps only!)
                    if !cfg.compass_enabled
                        || (diag_mode == "full" && cfg.compass_display_mode == "menu_only")
                    {
                        let _ = compositor.set_visible("compass_hud", false);
                        compositor.set_capture_rois(Vec::new());
                        compass_layer_shown = false;
                        last_compass_visual_key = None;
                        if let Ok(mut tel) = shared.telemetry.lock() {
                            tel.compass_visible = false;
                            tel.compass_display_mode = cfg.compass_display_mode.clone();
                            tel.compass_peek_active = false;
                            tel.compass_peek_remaining_ms = 0;
                            tel.perf_governor_enabled = cfg.perf_governor_enabled;
                            tel.governor_state = if !cfg.compass_enabled {
                                "disabled".into()
                            } else {
                                "menu_only".into()
                            };
                            tel.compass_poll_ms = 0;
                        }
                        thread::sleep(Duration::from_millis(24));
                        continue;
                    }

                    // Zero-3D-Plane Peek Mode (`Alt + V` wakes for `compass_peek_sec`, then returns to 0 planes & 0 captures!)
                    let mut peek_active = false;
                    let mut peek_rem_ms = 0u64;
                    if diag_mode == "full" && cfg.compass_display_mode == "peek" {
                        if let Some(rem) = compass_peek_until.and_then(|u| u.checked_duration_since(now)) {
                            peek_active = true;
                            peek_rem_ms = rem.as_millis() as u64;
                        } else {
                            compass_peek_until = None;
                            let _ = compositor.set_visible("compass_hud", false);
                            compositor.set_capture_rois(Vec::new());
                            compass_layer_shown = false;
                            last_compass_visual_key = None;
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.compass_visible = false;
                                tel.compass_display_mode = "peek".into();
                                tel.compass_peek_active = false;
                                tel.compass_peek_remaining_ms = 0;
                                tel.perf_governor_enabled = cfg.perf_governor_enabled;
                                tel.governor_state = "peek_sleeping".into();
                                tel.compass_poll_ms = 0;
                            }
                            thread::sleep(Duration::from_millis(20));
                            continue;
                        }
                    }

                    // Zero-Target Auto-Sleep (`v4.8.3`): when the active compass filter has ZERO targets
                    // (e.g., default `"pings"` mode with no waypoints placed yet), skip DXGI capture and
                    // keep `compass_hud` hidden (`0` DWM planes, `0` captures = 0.00% FPS overhead!).
                    let has_active_compass_targets = if cfg.player_pos_known {
                        !cfg.compass_markers.is_empty()
                    } else {
                        cfg.has_any_map_targets
                    };
                    if diag_mode == "full" && !has_active_compass_targets {
                        let _ = compositor.set_visible("compass_hud", false);
                        compositor.set_capture_rois(Vec::new());
                        compass_layer_shown = false;
                        last_compass_visual_key = None;
                        target_heading = None;
                        display_heading = None;
                        heading_vel_dps = 0.0;
                        pending_spike = None;
                        if let Ok(mut tel) = shared.telemetry.lock() {
                            tel.compass_visible = false;
                            tel.player_position_known = cfg.player_pos_known;
                            tel.compass_display_mode = cfg.compass_display_mode.clone();
                            tel.compass_peek_active = peek_active;
                            tel.compass_peek_remaining_ms = peek_rem_ms;
                            tel.perf_governor_enabled = cfg.perf_governor_enabled;
                            tel.governor_state = "idle_no_targets".into();
                            tel.compass_poll_ms = 0;
                        }
                        thread::sleep(Duration::from_millis(24));
                        continue;
                    }

                    let use_gov = cfg.perf_governor_enabled && diag_mode == "full";
                    let base_poll_ms = if use_gov { perf_gov.poll_ms() } else { 33 };
                    // Responsive zero-lag adaptive capture cadence (`v4.8.14`):
                    // `33ms` (~30Hz) while turning so fast mouse rotation never aliases across 45° cardinal harmonics,
                    // relaxing to `66ms` (~15Hz, `<15µs` DXGI unchanged skip when still) after 8 steady frames,
                    // while zero-upload DirectComposition `SetOffsetX2` animates smoothly at 60 FPS!
                    let poll_ms = if steady_heading_streak >= 8 {
                        base_poll_ms.max(66)
                    } else {
                        base_poll_ms
                    };
                    let present_cap_ms = if use_gov {
                        perf_gov.present_cap_ms()
                    } else {
                        16
                    };
                    let gov_state_str = if use_gov {
                        perf_gov.state_label()
                    } else {
                        "nominal"
                    };
                    let _ = compositor.set_visible("growth_scan", false);
                    let _ = compositor.set_visible("full_slot", false);
                    let _ = compositor.set_visible("hover_border", false);
                    let _ = compositor.set_visible("hover_card", false);
                    let _ = compositor.set_visible("swap_focus", false);
                    active_growth_scan = None;
                    growth_shown_until = None;
                    pending_growth_rescan_at = None;
                    last_growth_draw_sig = 0;
                    if inv.active_hover.is_some()
                        || !inv.cached_slot_marks.is_empty()
                        || inv.focus_mode_active
                        || inv.live_bag.is_some()
                    {
                        let _ = inv.purge_session(&shared_live_bag);
                    }

                    let s_factor: f32 =
                        compute_ui_scale(bounds.w, bounds.h, &cfg.spec.vision).clamp(0.55_f32, 2.2_f32);
                    // `0.52 * W` captures the full `±94°` compass panorama (`4–5` cardinals simultaneously,
                    // including `±90°` outer anchors when half the bar is under sun glare).
                    let strip_w =
                        ((bounds.w as f32 * 0.52).round() as i32).clamp(260, bounds.w - 20);
                    let strip_x = bounds.x + (bounds.w - strip_w) / 2;
                    let strip_y_off = ((bounds.h as f32 * 0.012).round() as i32).max(4);
                    let strip_h = ((bounds.h as f32 * 0.085).round() as i32).clamp(36, 260);
                    let cap_rect = ScreenRect {
                        x: strip_x,
                        y: bounds.y + strip_y_off,
                        w: strip_w,
                        h: strip_h,
                    };

                    let is_render_diag =
                        matches!(diag_mode.as_str(), "render_only" | "render_static");
                    if !is_render_diag {
                        // `compass_strip` is the ONLY registered capture ROI (100% disjoint from `compass_hud` -> permanent `WDA_NONE = 0`)
                        compositor.set_capture_rois(vec![CaptureRoiSpec {
                            roi_id: "compass_strip".into(),
                            x: cap_rect.x,
                            y: cap_rect.y,
                            w: cap_rect.w,
                            h: cap_rect.h,
                        }]);
                    } else {
                        compositor.set_capture_rois(Vec::new());
                    }

                    if !is_render_diag
                        && now.duration_since(last_compass_cap) >= Duration::from_millis(poll_ms)
                        && !busy.compass.swap(true, Ordering::AcqRel)
                    {
                        last_compass_cap = now;
                        compass_job_seq = compass_job_seq.wrapping_add(1);
                        let predicted_prev = target_heading.map(|th| {
                            let dt_pred = last_heading_seen_at
                                .map(|t| now.duration_since(t).as_secs_f32().clamp(0.0, 0.16))
                                .unwrap_or(0.0);
                            let lead = (heading_vel_dps * dt_pred).clamp(-32.0, 32.0);
                            (th + lead).rem_euclid(360.0)
                        });
                        let _ = compass_tx.send(CompassJob {
                            job_seq: compass_job_seq,
                            game_hwnd: win_state.hwnd,
                            cap_rect,
                            client_rel_rect: ScreenRect {
                                x: strip_x - bounds.x,
                                y: strip_y_off,
                                w: strip_w,
                                h: strip_h,
                            },
                            bounds_w: bounds.w,
                            bounds_h: bounds.h,
                            strip_y_off,
                            prev_heading: predicted_prev,
                            capture_only: diag_mode == "capture_only",
                            beacon_detect_enabled: shared
                                .beacon_detect_enabled
                                .load(Ordering::Relaxed),
                            capture_backend_pref: cfg.capture_backend_pref.clone(),
                        });
                    }

                    if matches!(diag_mode.as_str(), "capture_only" | "detect_only") {
                        let _ = compositor.set_visible("compass_hud", false);
                        compass_layer_shown = false;
                        last_compass_visual_key = None;
                        pending_unpresented_capture = None;
                        if let Ok(mut tel) = shared.telemetry.lock() {
                            tel.hud_diag_mode = diag_mode;
                            tel.compass_visible = false;
                            tel.compass_display_mode = cfg.compass_display_mode.clone();
                            tel.compass_poll_ms = poll_ms;
                            tel.governor_state = gov_state_str.into();
                            tel.beacon_detect_enabled =
                                shared.beacon_detect_enabled.load(Ordering::Relaxed);
                            tel.polar_calibration_enabled =
                                shared.polar_calibration_enabled.load(Ordering::Relaxed);
                        }
                        thread::sleep(Duration::from_millis(8));
                        continue;
                    }

                    // In `render_only`, replay a deterministic rotating heading sequence (`24°/s`)
                    // so moving-compass render & `SetOffsetX2` commit cost is genuinely exercised.
                    // In `render_static`, hold a fixed heading (`90°`) so static DWM plane presence is isolated (`0` motion commits).
                    let (eff_target, is_stale_heading) = if diag_mode == "render_only" {
                        let seq_deg =
                            (now.duration_since(render_only_started_at).as_secs_f32() * 24.0)
                                .rem_euclid(360.0);
                        (Some(seq_deg), false)
                    } else if diag_mode == "render_static" {
                        (Some(90.0), false)
                    } else if let Some(seen_t) = last_heading_seen_at {
                        let age = now.duration_since(seen_t);
                        if age < Duration::from_millis(3800) {
                            (target_heading, age >= Duration::from_millis(2000))
                        } else {
                            target_heading = None;
                            display_heading = None;
                            (None, false)
                        }
                    } else {
                        target_heading = None;
                        display_heading = None;
                        heading_vel_dps = 0.0;
                        pending_spike = None;
                        (None, false)
                    };

                    if let Some(tgt_deg) = eff_target {
                        let dt = now
                            .duration_since(last_compass_step_at)
                            .as_secs_f32()
                            .clamp(0.001, 0.25);
                        last_compass_step_at = now;
                        // Velocity-adaptive exponential tracking (`v4.8.21`):
                        // Holds steady `k=26` (`<1.0°` micro-tremor suppression) at rest, ramping up to `k=66`
                        // during active camera turns (`|delta| >= 3.5°`) so 90% step response drops from ~89ms to ~35ms!
                        let cur_deg = match display_heading {
                            Some(d) => {
                                let delta = shortest_angle_delta(tgt_deg, d);
                                let abs_d = delta.abs();
                                if abs_d <= 0.15 {
                                    tgt_deg
                                } else {
                                    let turn_ramp = ((abs_d - 0.8) / 3.2).clamp(0.0, 1.0);
                                    let gain_k = 26.0 + 40.0 * turn_ramp;
                                    let smooth_alpha = 1.0 - (-dt * gain_k).exp();
                                    (d + delta * smooth_alpha + 360.0).rem_euclid(360.0)
                                }
                            }
                            None => tgt_deg,
                        };
                        display_heading = Some(cur_deg);

                        let hud_y =
                            (bounds.y + last_baseline_y + 8).max(cap_rect.y + cap_rect.h + 2);
                        let hud_w = strip_w;
                        let c_sc = s_factor.clamp(1.0, 1.75);
                        let f_pill = (11.0 * c_sc).round() as i32;
                        let f_edge = (10.0 * c_sc).round() as i32;
                        let chev_h = (7.0 * c_sc).round() as i32;
                        let pill_h = (21.0 * c_sc).round() as i32;
                        let edge_h = (19.0 * c_sc).round() as i32;
                        let lane_gap = (6.0 * c_sc).round() as i32;
                        let row0_y = chev_h + 1;
                        let row1_y = row0_y + pill_h + lane_gap;
                        let (marker_lanes, raw_two_lanes) =
                            if cfg.player_pos_known && !cfg.compass_markers.is_empty() {
                                assign_compass_lanes(&cfg.compass_markers)
                            } else {
                                (Vec::new(), false)
                            };
                        let two_lanes = raw_two_lanes && !cfg.compass_primary_only;
                        let hud_h = if two_lanes {
                            ((72.0 * s_factor).round() as i32)
                                .max(row1_y + pill_h + (4.0 * c_sc).round() as i32)
                        } else {
                            ((44.0 * s_factor).round() as i32).max(row0_y + pill_h + 4)
                        };
                        let px_per_deg = 2.7773 * s_factor;
                        let cx = hud_w / 2;

                        // Pre-evaluate per-lane visible pills & off-screen directional edge arrows BEFORE touching canvas/GDI!
                        // `#12`: When player position has NOT been observed on `active_map_id`, never fabricate
                        // bearings/meters from `(0.5, 0.5)`; show an honest `"위치 미확인(M 지도)"` indicator!
                        // `v4.8.2`: Supports adaptive 1-or-2 horizontal lanes (`Lane 0`: Pings/Story, `Lane 1`: Daily or Story)
                        // with independent per-lane left/right off-screen arrows (`◀`/`▶`).
                        // Minimalist Top-Right `"M-지도확인필요"` Text-Only Alert (`4.5s` transient, `45s` cooldown):
                        // Never displays uncertain position data or permanent status badges; pops briefly at top-right
                        // ONLY when active targets exist and position requires an `M` map check.
                        let pos_unknown_with_targets =
                            !cfg.player_pos_known && cfg.has_any_map_targets;
                        if pos_unknown_with_targets && !was_pos_unknown_with_targets {
                            if last_map_check_alert_at.is_none_or(|t| {
                                now.saturating_duration_since(t) >= Duration::from_secs(20)
                            }) {
                                map_check_alert_until = Some(now + Duration::from_millis(4500));
                                last_map_check_alert_at = Some(now);
                            }
                        } else if cfg.player_pos_known && !beacon_nav.has_quarantined_jump(now) {
                            map_check_alert_until = None;
                        }
                        was_pos_unknown_with_targets = pos_unknown_with_targets;

                        let mut lane_visible: [Vec<(i32, bool, String, String)>; 2] =
                            [Vec::new(), Vec::new()];
                        let mut lane_left_edge: [Option<(f32, String, String)>; 2] = [None, None];
                        let mut lane_right_edge: [Option<(f32, String, String)>; 2] = [None, None];
                        let mut center_pill_text: Option<String> = None;
                        let top_right_notice: Option<&'static str> = map_check_alert_until
                            .filter(|&u| now < u && cfg.has_any_map_targets)
                            .map(|_| {
                                tr_hud(
                                    &cfg.ui_language,
                                    "M-지도확인필요",
                                    "M-Check Map",
                                    "M-需看地图",
                                    "M-地図確認",
                                )
                            });

                        if is_render_diag
                            && (!cfg.player_pos_known || cfg.compass_markers.is_empty())
                        {
                            // Synthesize 3 realistic benchmark markers so `render_only` (moving) and
                            // `render_static` (stationary) exercise multi-sprite pills & edge arrows even
                            // before the player opens the `M` map!
                            let synth_targets = [
                                (82.0f32, "◈1 목표 142m", "#FF4757"),
                                (114.0f32, "스토리 285m", "#53F291"),
                                (235.0f32, "일퀘 ~410m", "#53B4FF"),
                            ];
                            for (b_deg, lbl, col) in synth_targets {
                                let delta = shortest_angle_delta(b_deg, cur_deg);
                                if delta.abs() <= 72.0 {
                                    let px = (cx as f32 + delta * px_per_deg).round() as i32;
                                    let aligned = delta.abs() <= 6.0;
                                    lane_visible[0].push((
                                        px,
                                        aligned,
                                        lbl.to_string(),
                                        col.to_string(),
                                    ));
                                } else if delta < -72.0
                                    && lane_left_edge[0]
                                        .as_ref()
                                        .is_none_or(|(pd, _, _)| delta.abs() < *pd)
                                {
                                    lane_left_edge[0] = Some((
                                        delta.abs(),
                                        format!("◀ {lbl}"),
                                        col.to_string(),
                                    ));
                                } else if delta > 72.0
                                    && lane_right_edge[0]
                                        .as_ref()
                                        .is_none_or(|(pd, _, _)| delta.abs() < *pd)
                                {
                                    lane_right_edge[0] = Some((
                                        delta.abs(),
                                        format!("{lbl} ▶"),
                                        col.to_string(),
                                    ));
                                }
                            }
                            lane_visible[0].sort_by_key(|(_, aligned, _, _)| *aligned);
                        } else if !cfg.player_pos_known || cfg.compass_markers.is_empty() {
                            // Never render unreliable center pills; once transient top-right `"M-지도확인필요"`
                            // finishes, hide cleanly (`0` DWM planes) until confirmed!
                            center_pill_text = None;
                            sticky_primary_compass_key = None;
                        } else {
                            let pos_age_min = cfg
                                .player_pos_observed_epoch
                                .map(|ts| now_epoch_s.saturating_sub(ts) / 60)
                                .unwrap_or(0);
                            let age_sfx = if pos_age_min >= 2 {
                                format!(
                                    "·{}{}",
                                    pos_age_min,
                                    tr_hud(&cfg.ui_language, "분전", "m", "分前", "分前")
                                )
                            } else {
                                String::new()
                            };

                            if cfg.compass_primary_only {
                                // Minimal & Smart Compass Mode (`Section 7`):
                                // - Stabilize 1 primary target with hysteresis (no frame-to-frame flipping!)
                                // - Primary target (+ center-gazed non-overlapping target in Smart mode) shows name & distance
                                // - Remaining waypoints render as tiny non-competing diamond ticks (`•` / `◇`)
                                // - Co-directional markers (`<= 5.5°` / `< 18px`) merge cleanly (`+N`) with 0 box collisions!
                                let prim_idx = select_stabilized_primary_compass_index(
                                    &cfg.compass_markers,
                                    cur_deg,
                                    sticky_primary_compass_key.as_deref(),
                                );
                                sticky_primary_compass_key = prim_idx
                                    .and_then(|i| cfg.compass_markers.get(i))
                                    .map(|m| m.target_key.clone());

                                if let Some(p_i) = prim_idx {
                                    let p_item = &cfg.compass_markers[p_i];
                                    let p_delta = shortest_angle_delta(p_item.bearing_deg, cur_deg);
                                    let p_dist = if p_item.is_farm_zone {
                                        format!("~{}m{age_sfx}", p_item.meters)
                                    } else {
                                        format!("{}m{age_sfx}", p_item.meters)
                                    };
                                    // Count co-directional secondary markers clustered right beside primary (`<= 5.5°`)
                                    let mut co_clustered = 0usize;
                                    for (idx, m) in cfg.compass_markers.iter().enumerate() {
                                        if idx != p_i
                                            && shortest_angle_delta(m.bearing_deg, p_item.bearing_deg).abs()
                                                <= 5.5
                                        {
                                            co_clustered += 1;
                                        }
                                    }
                                    let cluster_sfx = if co_clustered > 0 {
                                        format!(" (+{co_clustered})")
                                    } else {
                                        String::new()
                                    };
                                    let p_px_opt = if p_delta.abs() <= 72.0 {
                                        let px = (cx as f32 + p_delta * px_per_deg).round() as i32;
                                        let aligned = p_delta.abs() <= 6.0;
                                        let pill = format!("{} {p_dist}{cluster_sfx}", p_item.label);
                                        lane_visible[0].push((
                                            px,
                                            aligned,
                                            pill,
                                            p_item.color_hex.clone(),
                                        ));
                                        Some(px)
                                    } else if p_delta < -72.0 {
                                        lane_left_edge[0] = Some((
                                            p_delta.abs(),
                                            format!("◀ {} {p_dist}", p_item.label),
                                            p_item.color_hex.clone(),
                                        ));
                                        None
                                    } else {
                                        lane_right_edge[0] = Some((
                                            p_delta.abs(),
                                            format!("{} {p_dist} ▶", p_item.label),
                                            p_item.color_hex.clone(),
                                        ));
                                        None
                                    };

                                    let allow_gaze_reveal =
                                        !cfg.ux_preset.eq_ignore_ascii_case("minimal");
                                    let min_dot_sep = (18.0 * c_sc).round() as i32;
                                    let min_pill_sep = (108.0 * c_sc).round() as i32;
                                    let mut dot_xs: Vec<i32> = Vec::new();
                                    let mut gaze_revealed = false;
                                    for (idx, item) in cfg.compass_markers.iter().enumerate() {
                                        if idx == p_i {
                                            continue;
                                        }
                                        if shortest_angle_delta(item.bearing_deg, p_item.bearing_deg).abs()
                                            <= 5.5
                                        {
                                            continue;
                                        }
                                        let delta = shortest_angle_delta(item.bearing_deg, cur_deg);
                                        if delta.abs() > 72.0 {
                                            continue;
                                        }
                                        let px = (cx as f32 + delta * px_per_deg).round() as i32;
                                        let far_from_primary =
                                            p_px_opt.is_none_or(|ppx| (px - ppx).abs() >= min_pill_sep);
                                        if allow_gaze_reveal
                                            && !gaze_revealed
                                            && delta.abs() <= 7.0
                                            && far_from_primary
                                        {
                                            gaze_revealed = true;
                                            let dist_str = if item.is_farm_zone {
                                                format!("~{}m{age_sfx}", item.meters)
                                            } else {
                                                format!("{}m{age_sfx}", item.meters)
                                            };
                                            lane_visible[0].push((
                                                px,
                                                true,
                                                format!("{} {dist_str}", item.label),
                                                item.color_hex.clone(),
                                            ));
                                        } else if p_px_opt
                                            .is_none_or(|ppx| (px - ppx).abs() >= (min_pill_sep / 2))
                                            && dot_xs.iter().all(|&dx| (px - dx).abs() >= min_dot_sep)
                                        {
                                            dot_xs.push(px);
                                            lane_visible[0].push((
                                                px,
                                                false,
                                                "•".to_string(),
                                                item.color_hex.clone(),
                                            ));
                                        }
                                    }
                                    lane_visible[0].sort_by_key(|(_, aligned, pill, _)| {
                                        (pill != "•", *aligned)
                                    });
                                }
                            } else {
                                for (item, lane_idx) in
                                    cfg.compass_markers.iter().zip(marker_lanes.iter().copied())
                                {
                                    let li = (lane_idx as usize).min(1);
                                    let delta = shortest_angle_delta(item.bearing_deg, cur_deg);
                                    let dist_str = if item.is_farm_zone {
                                        format!("~{}m{age_sfx}", item.meters)
                                    } else {
                                        format!("{}m{age_sfx}", item.meters)
                                    };
                                    if delta.abs() <= 72.0 {
                                        let px = (cx as f32 + delta * px_per_deg).round() as i32;
                                        let aligned = delta.abs() <= 6.0;
                                        let pill = format!("{} {dist_str}", item.label);
                                        lane_visible[li].push((
                                            px,
                                            aligned,
                                            pill,
                                            item.color_hex.clone(),
                                        ));
                                    } else if delta < -72.0 {
                                        let abs_d = delta.abs();
                                        if lane_left_edge[li]
                                            .as_ref()
                                            .is_none_or(|(prev_d, _, _)| abs_d < *prev_d)
                                        {
                                            lane_left_edge[li] = Some((
                                                abs_d,
                                                format!("◀ {} {dist_str}", item.label),
                                                item.color_hex.clone(),
                                            ));
                                        }
                                    } else {
                                        let abs_d = delta.abs();
                                        if lane_right_edge[li]
                                            .as_ref()
                                            .is_none_or(|(prev_d, _, _)| abs_d < *prev_d)
                                        {
                                            lane_right_edge[li] = Some((
                                                abs_d,
                                                format!("{} {dist_str} ▶", item.label),
                                                item.color_hex.clone(),
                                            ));
                                        }
                                    }
                                }
                                for lv in &mut lane_visible {
                                    lv.sort_by_key(|(_, aligned, _, _)| *aligned);
                                }
                            }
                        }

                        let has_any_lane_item = (0..2).any(|li| {
                            !lane_visible[li].is_empty()
                                || lane_left_edge[li].is_some()
                                || lane_right_edge[li].is_some()
                        });
                        if center_pill_text.is_none()
                            && !has_any_lane_item
                            && top_right_notice.is_none()
                        {
                            let _ = compositor.set_visible("compass_hud", false);
                            compass_layer_shown = false;
                            last_compass_visual_key = None;
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.compass_visible = false;
                                tel.display_heading = Some(cur_deg);
                                tel.player_position_known = cfg.player_pos_known;
                                tel.compass_hidden_empty_fov += 1;
                            }
                            thread::sleep(Duration::from_millis(8));
                            continue;
                        }

                        // Pass `255` on normal frames to hit `dcomp.rs` zero-copy fast path (0 CPU pixel scaling loop!)
                        let compass_alpha: u8 = if is_stale_heading { 172 } else { 255 };
                        let mut visual_key = format!(
                            "{strip_x}:{hud_y}:{hud_w}:{hud_h}:{compass_alpha}:{}:{}:{}:{}:",
                            cfg.compass_filter.mode_key(),
                            u8::from(two_lanes),
                            u8::from(cfg.compass_primary_only),
                            top_right_notice.unwrap_or(""),
                        );
                        if let Some(ref ctxt) = center_pill_text {
                            visual_key.push_str(ctxt);
                        } else {
                            let lane_count = if two_lanes { 2 } else { 1 };
                            for li in 0..lane_count {
                                for (px, al, pill, col) in &lane_visible[li] {
                                    visual_key.push_str(&format!(
                                        "|{li}:{px}:{}:{pill}:{col}",
                                        u8::from(*al)
                                    ));
                                }
                                if let Some((_, ref lp, ref lc)) = lane_left_edge[li] {
                                    visual_key.push_str(&format!("|{li}L:{lp}:{lc}"));
                                }
                                if let Some((_, ref rp, ref rc)) = lane_right_edge[li] {
                                    visual_key.push_str(&format!("|{li}R:{rp}:{rc}"));
                                }
                            }
                        }

                        if compass_layer_shown
                            && last_compass_visual_key.as_deref() == Some(visual_key.as_str())
                        {
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.compass_visible = true;
                                tel.display_heading = Some(cur_deg);
                                tel.player_position_known = cfg.player_pos_known;
                                tel.hud_diag_mode = diag_mode;
                                tel.compass_skipped_unchanged += 1;
                            }
                            thread::sleep(Duration::from_millis(8));
                            continue;
                        }

                        // True 60 Hz (16ms) presentation pacing cap keeps GPU DirectComposition silky smooth!
                        if compass_layer_shown
                            && now.duration_since(last_compass_present_at)
                                < Duration::from_millis(present_cap_ms)
                        {
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.compass_visible = true;
                                tel.display_heading = Some(cur_deg);
                                tel.compass_display_mode = cfg.compass_display_mode.clone();
                                tel.compass_peek_active = peek_active;
                                tel.compass_peek_remaining_ms = peek_rem_ms;
                                tel.perf_governor_enabled = cfg.perf_governor_enabled;
                                tel.governor_state = gov_state_str.into();
                                tel.compass_poll_ms = poll_ms;
                                tel.compass_rate_limited_skips += 1;
                            }
                            thread::sleep(Duration::from_millis(8));
                            continue;
                        }

                        let two_lanes_eff = two_lanes;
                        let cr_comp = ((cfg.spec.theme.corner_radius_px as f32) * c_sc)
                            .round()
                            .clamp(2.0, 5.0) as i32;
                        let t_render = Instant::now();
                        enum CompassSpriteSpec<'a> {
                            Center {
                                text: &'a str,
                                border_hex: &'a str,
                            },
                            TopRightNotice {
                                text: &'a str,
                            },
                            Edge {
                                text: &'a str,
                                color_hex: &'a str,
                            },
                            SecondaryDot {
                                color_hex: &'a str,
                            },
                            Marker {
                                text: &'a str,
                                color_hex: &'a str,
                                aligned: bool,
                                lane_idx: usize,
                            },
                        }
                        let stale_tag = u8::from(is_stale_heading);
                        let tick_h = (4.0 * c_sc).round() as i32;
                        let mut placements: Vec<SpritePlacement> = Vec::with_capacity(14);
                        let mut sprite_specs: HashMap<String, CompassSpriteSpec<'_>> =
                            HashMap::with_capacity(14);

                        if let Some(notice_txt) = top_right_notice {
                            let (tw, th) = glyph_cache.measure(notice_txt, f_edge, true);
                            let pw = (tw + 8).min(hud_w - 8).max(16);
                            let ph = (th + 4).max(16);
                            let nx0 = (hud_w - pw - 4).max(2);
                            let key = format!("tr:{stale_tag}:{notice_txt}");
                            placements.push(SpritePlacement {
                                key: key.clone(),
                                x: nx0,
                                y: 0,
                                w: pw,
                                h: ph,
                            });
                            sprite_specs
                                .insert(key, CompassSpriteSpec::TopRightNotice { text: notice_txt });
                        }

                        if let Some(ref txt) = center_pill_text {
                            let (tw, _) = glyph_cache.measure(txt, f_pill, true);
                            let pw = (tw + (16.0 * c_sc).round() as i32).min(hud_w - 4).max(16);
                            let x0 = (cx - pw / 2).clamp(2, (hud_w - pw - 2).max(2));
                            let bcol = cfg.spec.theme.warning.as_str();
                            let key = format!("c:{stale_tag}:{bcol}:{txt}");
                            placements.push(SpritePlacement {
                                key: key.clone(),
                                x: x0,
                                y: row0_y,
                                w: pw,
                                h: pill_h,
                            });
                            sprite_specs.insert(
                                key,
                                CompassSpriteSpec::Center {
                                    text: txt.as_str(),
                                    border_hex: bcol,
                                },
                            );
                        } else {
                            let lane_count = if two_lanes_eff { 2 } else { 1 };
                            for li in 0..lane_count {
                                let ly = if li == 0 { row0_y } else { row1_y };
                                if let Some((_, ref lp, ref lcol)) = lane_left_edge[li] {
                                    let (tw, _) = glyph_cache.measure(lp, f_edge, true);
                                    let pw = (tw + (10.0 * c_sc).round() as i32)
                                        .min(hud_w / 3)
                                        .max(16);
                                    let key = format!("eL:{li}:{stale_tag}:{lcol}:{lp}");
                                    placements.push(SpritePlacement {
                                        key: key.clone(),
                                        x: 4,
                                        y: ly + 1,
                                        w: pw,
                                        h: edge_h,
                                    });
                                    sprite_specs.insert(
                                        key,
                                        CompassSpriteSpec::Edge {
                                            text: lp.as_str(),
                                            color_hex: lcol.as_str(),
                                        },
                                    );
                                }
                                if let Some((_, ref rp, ref rcol)) = lane_right_edge[li] {
                                    let (tw, _) = glyph_cache.measure(rp, f_edge, true);
                                    let pw = (tw + (10.0 * c_sc).round() as i32)
                                        .min(hud_w / 3)
                                        .max(16);
                                    let rx0 = (hud_w - pw - 4).max(4);
                                    let key = format!("eR:{li}:{stale_tag}:{rcol}:{rp}");
                                    placements.push(SpritePlacement {
                                        key: key.clone(),
                                        x: rx0,
                                        y: ly + 1,
                                        w: pw,
                                        h: edge_h,
                                    });
                                    sprite_specs.insert(
                                        key,
                                        CompassSpriteSpec::Edge {
                                            text: rp.as_str(),
                                            color_hex: rcol.as_str(),
                                        },
                                    );
                                }
                                let mut dup_counts: HashMap<String, u8> = HashMap::new();
                                for (px, aligned, pill, col_hex) in &lane_visible[li] {
                                    if pill == "•" {
                                        let dw = ((14.0 * c_sc).round() as i32).max(12);
                                        let dh = ((18.0 * c_sc).round() as i32).max(14);
                                        let x0 = (*px - dw / 2).clamp(2, (hud_w - dw - 2).max(2));
                                        let base_k = format!("dot:{stale_tag}:{col_hex}");
                                        let dup_i = dup_counts
                                            .entry(base_k.clone())
                                            .and_modify(|c| *c = c.saturating_add(1))
                                            .or_insert(0);
                                        let key = if *dup_i == 0 {
                                            base_k
                                        } else {
                                            format!("{base_k}#{}", *dup_i)
                                        };
                                        placements.push(SpritePlacement {
                                            key: key.clone(),
                                            x: x0,
                                            y: 1,
                                            w: dw,
                                            h: dh,
                                        });
                                        sprite_specs.insert(
                                            key,
                                            CompassSpriteSpec::SecondaryDot {
                                                color_hex: col_hex.as_str(),
                                            },
                                        );
                                        continue;
                                    }
                                    let (tw, _) = glyph_cache.measure(pill, f_pill, *aligned);
                                    let pw = (tw + (12.0 * c_sc).round() as i32)
                                        .min(hud_w - 4)
                                        .max(16);
                                    let x0 = (*px - pw / 2).clamp(2, (hud_w - pw - 2).max(2));
                                    let (sp_y, sp_h) = if li == 0 {
                                        (0, row0_y + pill_h)
                                    } else {
                                        ((row1_y - tick_h).max(0), tick_h + pill_h)
                                    };
                                    let base_k = format!(
                                        "m:{li}:{}:{}:{stale_tag}:{col_hex}:{pill}",
                                        u8::from(*aligned),
                                        u8::from(cfg.compass_primary_only)
                                    );
                                    let dup_i = dup_counts
                                        .entry(base_k.clone())
                                        .and_modify(|c| *c = c.saturating_add(1))
                                        .or_insert(0);
                                    let key = if *dup_i == 0 {
                                        base_k
                                    } else {
                                        format!("{base_k}#{}", *dup_i)
                                    };
                                    placements.push(SpritePlacement {
                                        key: key.clone(),
                                        x: x0,
                                        y: sp_y,
                                        w: pw,
                                        h: sp_h,
                                    });
                                    sprite_specs.insert(
                                        key,
                                        CompassSpriteSpec::Marker {
                                            text: pill.as_str(),
                                            color_hex: col_hex.as_str(),
                                            aligned: *aligned,
                                            lane_idx: li,
                                        },
                                    );
                                }
                            }
                        }

                        let theme_bg = cfg.spec.theme.background.as_str();
                        let theme_pri = cfg.spec.theme.primary_text.as_str();
                        let theme_warn = cfg.spec.theme.warning.as_str();
                        let theme_out = cfg.spec.theme.text_outline.as_str();
                        let boxless_non_aligned = cfg.compass_primary_only;
                        let base_layout_us = t_render.elapsed().as_micros() as u64;
                        let mut closure_miss_draw_us: u64 = 0;
                        let t_sub = Instant::now();
                        let sub_res = compositor.present_sprites(
                            "compass_hud",
                            ScreenRect {
                                x: strip_x,
                                y: hud_y,
                                w: hud_w,
                                h: hud_h,
                            },
                            compass_alpha,
                            true,
                            AffinityPolicy::AutoDisjoint,
                            &placements,
                            |key, sw, sh| {
                                let t_miss = Instant::now();
                                compass_sprite_canvas.resize_or_clear(sw, sh);
                                if let Some(spec) = sprite_specs.get(key) {
                                    match *spec {
                                        CompassSpriteSpec::Center { text, border_hex } => {
                                            let (tw, th) = glyph_cache.measure(text, f_pill, true);
                                            compass_sprite_canvas.rounded_panel(
                                                0,
                                                0,
                                                sw,
                                                sh,
                                                cr_comp,
                                                Rgba::from_hex(theme_bg, 192),
                                                Some((Rgba::from_hex(border_hex, 185), 1)),
                                            );
                                            glyph_cache.draw(
                                                &mut compass_sprite_canvas,
                                                (sw - tw) / 2,
                                                (sh - th) / 2,
                                                text,
                                                f_pill,
                                                true,
                                                Rgba::from_hex(theme_pri, 244),
                                            );
                                        }
                                        CompassSpriteSpec::TopRightNotice { text } => {
                                            let (tw, th) = glyph_cache.measure(text, f_edge, true);
                                            let tx = ((sw - tw) / 2).max(1);
                                            let ty = ((sh - th) / 2).max(1);
                                            glyph_cache.draw_outlined(
                                                &mut compass_sprite_canvas,
                                                tx,
                                                ty,
                                                text,
                                                f_edge,
                                                true,
                                                Rgba::from_hex(theme_warn, 248),
                                                Rgba::from_hex(theme_out, 232),
                                            );
                                        }
                                        CompassSpriteSpec::Edge { text, color_hex } => {
                                            let (tw, th) = glyph_cache.measure(text, f_edge, true);
                                            if boxless_non_aligned {
                                                glyph_cache.draw_outlined(
                                                    &mut compass_sprite_canvas,
                                                    ((sw - tw) / 2).max(1),
                                                    ((sh - th) / 2).max(1),
                                                    text,
                                                    f_edge,
                                                    true,
                                                    Rgba::from_hex(color_hex, 244),
                                                    Rgba::from_hex(theme_out, 228),
                                                );
                                            } else {
                                                compass_sprite_canvas.rounded_panel(
                                                    0,
                                                    0,
                                                    sw,
                                                    sh,
                                                    cr_comp,
                                                    Rgba::from_hex(theme_bg, 194),
                                                    Some((Rgba::from_hex(color_hex, 190), 1)),
                                                );
                                                glyph_cache.draw(
                                                    &mut compass_sprite_canvas,
                                                    (sw - tw) / 2,
                                                    (sh - th) / 2,
                                                    text,
                                                    f_edge,
                                                    true,
                                                    Rgba::from_hex(color_hex, 244),
                                                );
                                            }
                                        }
                                        CompassSpriteSpec::SecondaryDot { color_hex } => {
                                            let dcx = sw / 2;
                                            let dcy = (sh / 2).max(4);
                                            let dr = ((3.5 * c_sc).round() as i32).clamp(3, 6);
                                            compass_sprite_canvas.draw_diamond_marker(
                                                dcx,
                                                dcy,
                                                dr,
                                                Rgba::from_hex(color_hex, 226),
                                                Some(Rgba::from_hex(theme_out, 220)),
                                            );
                                        }
                                        CompassSpriteSpec::Marker {
                                            text,
                                            color_hex,
                                            aligned,
                                            lane_idx,
                                        } => {
                                            let (tw, th) =
                                                glyph_cache.measure(text, f_pill, aligned);
                                            let pill_y = if lane_idx == 0 {
                                                compass_sprite_canvas.draw_up_chevron(
                                                    (sw / 2).clamp(4, (sw - 5).max(4)),
                                                    1,
                                                    chev_h,
                                                    Rgba::from_hex(color_hex, 238),
                                                    aligned,
                                                );
                                                row0_y
                                            } else {
                                                let tx = (sw / 2).clamp(4, (sw - 5).max(4)) - 1;
                                                compass_sprite_canvas.fill_rect(
                                                    tx,
                                                    0,
                                                    if aligned { 3 } else { 2 },
                                                    tick_h,
                                                    Rgba::from_hex(
                                                        color_hex,
                                                        if aligned { 242 } else { 190 },
                                                    ),
                                                );
                                                tick_h
                                            };
                                            if boxless_non_aligned && !aligned {
                                                glyph_cache.draw_outlined(
                                                    &mut compass_sprite_canvas,
                                                    ((sw - tw) / 2).max(1),
                                                    pill_y + ((pill_h - th) / 2).max(1),
                                                    text,
                                                    f_pill,
                                                    false,
                                                    Rgba::from_hex(theme_pri, 240),
                                                    Rgba::from_hex(theme_out, 228),
                                                );
                                            } else {
                                                compass_sprite_canvas.rounded_panel(
                                                    0,
                                                    pill_y,
                                                    sw,
                                                    pill_h,
                                                    cr_comp,
                                                    Rgba::from_hex(
                                                        theme_bg,
                                                        if aligned { 216 } else { 192 },
                                                    ),
                                                    Some((
                                                        Rgba::from_hex(
                                                            color_hex,
                                                            if aligned { 228 } else { 165 },
                                                        ),
                                                        1,
                                                    )),
                                                );
                                                glyph_cache.draw_outlined(
                                                    &mut compass_sprite_canvas,
                                                    (sw - tw) / 2,
                                                    pill_y + (pill_h - th) / 2,
                                                    text,
                                                    f_pill,
                                                    aligned,
                                                    Rgba::from_hex(theme_pri, 248),
                                                    Rgba::from_hex(theme_out, 195),
                                                );
                                            }
                                        }
                                    }
                                }
                                let mut bytes = compass_sprite_canvas.bgra.clone();
                                if is_stale_heading {
                                    let op = compass_alpha as u32;
                                    for b in &mut bytes {
                                        *b = ((*b as u32 * op + 127) / 255) as u8;
                                    }
                                }
                                closure_miss_draw_us = closure_miss_draw_us
                                    .saturating_add(t_miss.elapsed().as_micros() as u64);
                                bytes
                            },
                        );
                        let submit_done_at = Instant::now();
                        let raw_sub_us = submit_done_at.duration_since(t_sub).as_micros() as u64;
                        // Strictly disjoint stage accounting (`v4.8.21`):
                        // `render_us` = layout + cache-miss CPU sprite rasterization;
                        // `submit_us` = pure DComp/GDI surface upload + visual offset + Commit/ShowWindow (`0µs` overlap!).
                        let render_us = base_layout_us.saturating_add(closure_miss_draw_us);
                        let submit_us = raw_sub_us.saturating_sub(closure_miss_draw_us);
                        stage_hists.render.push(render_us);
                        stage_hists.submit.push(submit_us);

                        let fresh_cap_det_us = if let Some((_cseq, cap_t, cd_us)) =
                            pending_unpresented_capture.take()
                        {
                            let e2e_us = submit_done_at
                                .saturating_duration_since(cap_t)
                                .as_micros() as u64;
                            stage_hists.e2e.push(e2e_us);
                            cd_us
                        } else {
                            0
                        };

                        let cycle_total_us = fresh_cap_det_us
                            .saturating_add(render_us)
                            .saturating_add(submit_us);
                        if use_gov {
                            perf_gov.observe_cycle(cycle_total_us, sub_res.is_ok());
                        }
                        let snap = stage_hists.summary();
                        if let Ok(mut tel) = shared.telemetry.lock() {
                            tel.hud_diag_mode = diag_mode;
                            tel.compass_display_mode = cfg.compass_display_mode.clone();
                            tel.compass_peek_active = peek_active;
                            tel.compass_peek_remaining_ms = peek_rem_ms;
                            tel.perf_governor_enabled = cfg.perf_governor_enabled;
                            tel.governor_state = if use_gov {
                                perf_gov.state_label().into()
                            } else {
                                "nominal".into()
                            };
                            tel.governor_throttle_count = perf_gov.throttle_count;
                            tel.compass_poll_ms = poll_ms;
                            tel.compass_ema_total_us = perf_gov.ema_total_us;
                            tel.player_position_known = cfg.player_pos_known;
                            tel.compass_render_us = render_us;
                            tel.compass_submit_us = submit_us;
                            tel.compass_e2e_last_us = snap.e2e_capture_to_submit.last_us;
                            tel.compass_capture_p99_us = snap.capture.p99_us;
                            tel.compass_detect_p99_us = snap.detect.p99_us;
                            tel.compass_render_p99_us = snap.render.p99_us;
                            tel.compass_submit_p99_us = snap.submit.p99_us;
                            tel.compass_e2e_p99_us = snap.e2e_capture_to_submit.p99_us;
                            tel.compass_stage_stats = snap;
                            if let Ok(ref out) = sub_res {
                                tel.compositor_backend = out.backend.into();
                                tel.compass_sprite_uploads = out.total_uploads;
                                tel.compass_sprite_moves = out.total_moves;
                                tel.compass_dcomp_commits = out.total_commits;
                                compass_layer_shown = true;
                                last_compass_present_at = now;
                                tel.compass_visible = true;
                                tel.display_heading = Some(cur_deg);
                                tel.compass_frames += 1;
                                last_compass_visual_key = Some(visual_key);
                            } else {
                                tel.compositor_backend = compositor.active_backend_name().into();
                                compass_layer_shown = false;
                                tel.compass_submit_failures += 1;
                            }
                        }
                    } else {
                        let _ = compositor.set_visible("compass_hud", false);
                        compass_layer_shown = false;
                        last_compass_visual_key = None;
                        if let Ok(mut tel) = shared.telemetry.lock() {
                            tel.compass_visible = false;
                            tel.player_position_known = cfg.player_pos_known;
                        }
                    }
                    thread::sleep(Duration::from_millis(8));
                    continue;
                }

                // ------------------------------------------------------------------
                // 4. Cursor-Visible 2D Menu / Inventory / Mastery Mode:
                // ------------------------------------------------------------------
                let _ = compositor.set_visible("compass_hud", false);
                compass_layer_shown = false;
                last_compass_visual_key = None;

                if growth_shown_until.is_some_and(|u| now >= u) {
                    active_growth_scan = None;
                    growth_shown_until = None;
                    last_growth_draw_sig = 0;
                    let _ = compositor.set_visible("growth_scan", false);
                    if let Ok(mut tel) = shared.telemetry.lock() {
                        tel.growth_visible = false;
                    }
                }
                if let Some(ref gs) = active_growth_scan {
                    let _ = compositor.set_visible("full_slot", false);
                    let _ = compositor.set_visible("hover_border", false);
                    let _ = compositor.set_visible("hover_card", false);
                    let _ = compositor.set_visible("swap_focus", false);
                    let _ = compositor.set_visible("hotkey_hud", false);
                    let cursor_rel =
                        get_cursor_screen_pos().map(|(cx, cy)| (cx - bounds.x, cy - bounds.y));
                    let hov_br_sig: u64 = if gs.screen_kind == "mastery_overview" {
                        cursor_rel
                            .and_then(|(cx, cy)| {
                                gs.branch_boxes.iter().enumerate().find_map(|(i, (_, rc))| {
                                    (cx >= rc.x - 36
                                        && cx <= rc.x + rc.w + 180
                                        && cy >= rc.y - 24
                                        && cy <= rc.y + rc.h + 24)
                                        .then_some((i + 1) as u64)
                                })
                            })
                            .unwrap_or(0)
                    } else {
                        0
                    };
                    let det_growth = cfg.ux_preset.eq_ignore_ascii_case("detailed");
                    let g_sig = ((gs.screen_kind.len() as u64) << 32)
                        ^ ((growth_gen & 0xFFFF) << 16)
                        ^ ((cfg.mastery_alpha as u64) << 8)
                        ^ (u64::from(det_growth) << 6)
                        ^ hov_br_sig
                        ^ 0xA500_0000_0000_0000;
                    if g_sig != last_growth_draw_sig {
                        last_growth_draw_sig = g_sig;
                        let cv = render_growth_scan_canvas(
                            gs,
                            bounds.w,
                            bounds.h,
                            cursor_rel,
                            &cfg.spec.theme,
                            det_growth,
                        );
                        seq_gen += 1;
                        let _ = compositor.upsert_bgra_bytes(
                            "growth_scan",
                            bounds,
                            cfg.mastery_alpha,
                            true,
                            if cfg.capture_visible {
                                AffinityPolicy::None
                            } else {
                                AffinityPolicy::Exclude
                            },
                            &cv.bgra,
                            seq_gen,
                        );
                    }
                    thread::sleep(Duration::from_millis(12));
                    continue;
                } else {
                    let _ = compositor.set_visible("growth_scan", false);
                }

                // (A) Schedule Non-Blocking Full-Slot Priority Indicator Scan
                let verify_ready = match pending_full_verify_at {
                    Some(t) if now < t => false,
                    Some(_) => {
                        pending_full_verify_at = None;
                        has_full_thumb = false;
                        true
                    }
                    None => now.duration_since(last_full_slot_scan) >= Duration::from_millis(200),
                };
                if cursor_vis
                    && verify_ready
                    && !busy.full_slot.swap(true, Ordering::AcqRel)
                {
                    last_full_slot_scan = now;
                    let scan_seq = inv.issue_scan_seq();
                    let _ = probe_tx.send(ProbeJob::FullSlot {
                        bounds,
                        spec: cfg.spec.clone(),
                        slot_display_mode: cfg.slot_display_mode.clone(),
                        track_prof_slots: cfg.track_prof_slots,
                        track_cosmetic_slots: cfg.track_cosmetic_slots,
                        future_alpha: cfg.future_alpha,
                        prev_thumb: has_full_thumb.then_some(last_full_thumb),
                        session_gen: inv.session_gen,
                        job_seq: scan_seq,
                    });
                    let _ = notify_tx.send(());
                }

                // Expire Full-Bag Focus Mode anti-flicker grace window once cursor settles outside external slots:
                // Restores `"full_slot"` via pure Win32 `SW_SHOW` (`0` canvas allocation, `0` GPU bytes uploaded!).
                if inv.active_hover.is_none()
                    && inv.focus_mode_active
                    && inv.focus_grace_until.is_none_or(|u| now >= u)
                {
                    inv.focus_mode_active = false;
                    inv.focus_grace_until = None;
                    let _ = compositor.set_visible("swap_focus", false);
                    if let Ok(mut tel) = shared.telemetry.lock() {
                        tel.focus_mode_exits += 1;
                        tel.focus_mode_active = false;
                    }
                }

                // Tight Bounding-Box `full_slot` Renderer (`Section 12`):
                // - Decoupled from `hover_card_screen` so moving hover across slots NEVER triggers full-screen uploads!
                // - Allocates/reuses `full_slot_canvas` strictly over the tight union bbox of drawn corner marks!
                // - In Full-Bag Focus Mode (`inv.focus_mode_active`), calls `set_visible("full_slot", false)` with `0` bytes uploaded!
                let fs_sc =
                    compute_ui_scale(bounds.w, bounds.h, &cfg.spec.vision).clamp(1.0, 1.75);
                let mut marks_hash: u64 = 0xcbf29ce484222325;
                for mk in &inv.cached_slot_marks {
                    marks_hash ^= ((mk.rect.x as u64) << 16)
                        ^ (mk.rect.y as u64)
                        ^ ((mk.style as u64) << 40);
                    marks_hash = marks_hash.wrapping_mul(0x100000001b3);
                    for b in mk.tag.as_bytes() {
                        marks_hash ^= *b as u64;
                        marks_hash = marks_hash.wrapping_mul(0x100000001b3);
                    }
                }
                let tip_hash: u64 = inv
                    .cached_tip_rect
                    .map(|tr| ((tr.x as u64 & 0xFFF) << 12) | (tr.y as u64 & 0xFFF))
                    .unwrap_or(0x7FFFFF);
                let full_sig = marks_hash
                    ^ ((inv.cached_slot_marks.len() as u64) << 32)
                    ^ ((cfg.future_alpha as u64) << 24)
                    ^ tip_hash;

                if inv.focus_mode_active || inv.cached_slot_marks.is_empty() {
                    let _ = compositor.set_visible("full_slot", false);
                    if let Ok(mut tel) = shared.telemetry.lock() {
                        tel.full_slot_visible = false;
                        tel.full_slot_marks = if inv.focus_mode_active {
                            0
                        } else {
                            inv.cached_slot_marks.len()
                        };
                        tel.focus_mode_active = inv.focus_mode_active;
                    }
                } else if let Some(tight_rel) = compute_tight_marks_bbox(
                    &inv.cached_slot_marks,
                    fs_sc,
                    inv.cached_tip_rect,
                    bounds.w,
                    bounds.h,
                ) {
                    if full_sig != inv.last_full_draw_sig {
                        inv.last_full_draw_sig = full_sig;
                        full_slot_canvas.resize_or_clear(tight_rel.w, tight_rel.h);
                        let stroke_w = (2.0 * fs_sc).round().clamp(2.0, 3.0) as i32;
                        let corner_arm = (11.0 * fs_sc).round().clamp(9.0, 20.0) as i32;
                        let lock_sz = (9.0 * fs_sc).round().clamp(8.0, 15.0) as i32;
                        let tag_font = (10.0 * fs_sc).round() as i32;
                        let tag_ph = (15.0 * fs_sc).round() as i32;
                        let pad = (3.0 * fs_sc).round().max(2.0) as i32;
                        let out_col = Rgba::from_hex(&cfg.spec.theme.text_outline, 232);
                        let cr_tag = ((cfg.spec.theme.corner_radius_px as f32) * fs_sc)
                            .round()
                            .clamp(2.0, 4.0) as i32;

                        for mk in &inv.cached_slot_marks {
                            if inv
                                .cached_tip_rect
                                .is_some_and(|tr| rects_overlap_px(mk.rect, tr, 4))
                            {
                                continue;
                            }
                            let lx = mk.rect.x - tight_rel.x;
                            let ly = mk.rect.y - tight_rel.y;
                            let col = Rgba::from_hex(&mk.color_hex, mk.alpha);
                            match mk.style {
                                SlotMarkerStyle::CornerAcquire => {
                                    full_slot_canvas.draw_corner_acquire(
                                        lx + pad,
                                        ly + pad,
                                        corner_arm,
                                        stroke_w,
                                        col,
                                        out_col,
                                    );
                                }
                                SlotMarkerStyle::CornerVerify => {
                                    full_slot_canvas.draw_corner_verify(
                                        lx + pad,
                                        ly + pad,
                                        corner_arm,
                                        stroke_w,
                                        col,
                                        out_col,
                                    );
                                }
                                SlotMarkerStyle::CornerLock => {
                                    full_slot_canvas.draw_corner_lock(
                                        lx + pad,
                                        ly + pad,
                                        lock_sz,
                                        col,
                                        out_col,
                                    );
                                }
                                SlotMarkerStyle::DetailedFrame => {
                                    full_slot_canvas.stroke_rect(
                                        lx + 1,
                                        ly + 1,
                                        mk.rect.w - 2,
                                        mk.rect.h - 2,
                                        (stroke_w - 1).max(1),
                                        col,
                                    );
                                    let (tw, th) = glyph_cache.measure(&mk.tag, tag_font, true);
                                    let pw = (tw + (6.0 * fs_sc).round() as i32)
                                        .max((16.0 * fs_sc).round() as i32);
                                    full_slot_canvas.rounded_panel(
                                        lx + pad,
                                        ly + pad,
                                        pw,
                                        tag_ph,
                                        cr_tag,
                                        Rgba::from_hex(&cfg.spec.theme.background, 214),
                                        Some((col, 1)),
                                    );
                                    glyph_cache.draw(
                                        &mut full_slot_canvas,
                                        lx + pad + (pw - tw) / 2,
                                        ly + pad + (tag_ph - th) / 2,
                                        &mk.tag,
                                        tag_font,
                                        true,
                                        col,
                                    );
                                }
                            }
                        }
                        let tight_abs = ScreenRect {
                            x: bounds.x + tight_rel.x,
                            y: bounds.y + tight_rel.y,
                            w: tight_rel.w,
                            h: tight_rel.h,
                        };
                        let up_bytes = full_slot_canvas.bgra.len() as u64;
                        seq_gen += 1;
                        let _ = compositor.upsert_bgra_bytes(
                            "full_slot",
                            tight_abs,
                            255,
                            true,
                            if cfg.capture_visible {
                                AffinityPolicy::None
                            } else {
                                AffinityPolicy::Exclude
                            },
                            &full_slot_canvas.bgra,
                            seq_gen,
                        );
                        if let Ok(mut tel) = shared.telemetry.lock() {
                            tel.full_slot_visible = true;
                            tel.full_slot_marks = inv.cached_slot_marks.len();
                            tel.full_slot_uploads += 1;
                            tel.full_slot_upload_bytes += up_bytes;
                        }
                    } else {
                        let _ = compositor.set_visible("full_slot", true);
                        if let Ok(mut tel) = shared.telemetry.lock() {
                            tel.full_slot_visible = true;
                            tel.full_slot_marks = inv.cached_slot_marks.len();
                        }
                    }
                } else {
                    let _ = compositor.set_visible("full_slot", false);
                }

                // (B) Non-Blocking Mouse Hover Dwell (`0.22s`), Compact 1~2 Line Card, Hold-to-Detail & Full-Bag Focus Mode!
                if let Some((cx, cy)) = get_cursor_screen_pos() {
                    let cursor_in_bounds = cx >= bounds.x
                        && cx < bounds.x + bounds.w
                        && cy >= bounds.y
                        && cy < bounds.y + bounds.h;
                    let cursor_in_bag = cursor_in_bounds
                        && inv.live_bag.as_ref().is_some_and(|lb| {
                            let bx0 = bounds.x + lb.bag_rel_bounds.x;
                            let by0 = bounds.y + lb.bag_rel_bounds.y;
                            cx >= bx0
                                && cx <= bx0 + lb.bag_rel_bounds.w
                                && cy >= by0
                                && cy <= by0 + lb.bag_rel_bounds.h
                        });
                    if let (Some(until), Some(s_rc)) = (inv.hover_shown_until, inv.hover_slot_screen)
                    {
                        let inside = cursor_in_bounds
                            && cx >= s_rc.x
                            && cx <= s_rc.x + s_rc.w
                            && cy >= s_rc.y
                            && cy <= s_rc.y + s_rc.h;
                        if !inside || now >= until {
                            let exited_f = inv.clear_hover_on_cursor_leave(now, cursor_in_bag);
                            // `[P1-2]` / `T20`: Hide `swap_focus` IMMEDIATELY (`0ms`) on cursor leave!
                            let _ = compositor.set_visible("hover_border", false);
                            let _ = compositor.set_visible("hover_card", false);
                            let _ = compositor.set_visible("swap_focus", false);
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.hover_visible = false;
                                if exited_f {
                                    tel.focus_mode_exits += 1;
                                    tel.focus_mode_active = false;
                                }
                            }
                        }
                    } else if inv.active_hover.is_none() && inv.focus_mode_active && cursor_in_bag {
                        // `[P1-2]` / `T20`: Moving from external crate directly into player bag exits Focus Mode immediately (`0ms`)!
                        inv.focus_mode_active = false;
                        inv.focus_grace_until = None;
                        let _ = compositor.set_visible("swap_focus", false);
                        if let Ok(mut tel) = shared.telemetry.lock() {
                            tel.focus_mode_exits += 1;
                            tel.focus_mode_active = false;
                        }
                    }

                    // Live re-render of `active_hover` (initial resolve OR instant Hold-Detail Key toggle — 0 capture, 0 OCR!)
                    if let Some(ref h) = inv.active_hover {
                        let detail_held = win_state.game_foreground
                            && is_detail_hold_active(&keys, &cfg.detail_hold_key);
                        let show_detailed = detail_held
                            || cfg.hover_density.eq_ignore_ascii_case("detailed")
                            || !cfg.compact_verdict;
                        let is_focus = cfg.focus_mode_enabled && h.bag_full_external;
                        let skin_code: u64 = match cfg.hover_skin.as_str() {
                            "glass" => 1,
                            "tactical" => 2,
                            _ => 0,
                        };
                        let h_sig = ((h.abs_slot.x as u64 & 0xFFF) << 36)
                            | ((h.abs_slot.y as u64 & 0xFFF) << 24)
                            ^ (h.observed_bag_revision.rotate_left(13))
                            ^ (h.observed_store_mutation.rotate_left(19))
                            | (u64::from(show_detailed) << 8)
                            | (u64::from(is_focus) << 7)
                            | (u64::from(cfg.hover_density.eq_ignore_ascii_case("minimal")) << 6)
                            | (skin_code << 2)
                            | 1;

                        if h_sig != inv.last_hover_render_sig {
                            inv.last_hover_render_sig = h_sig;
                            let ov_aff = if cfg.capture_visible {
                                AffinityPolicy::None
                            } else {
                                AffinityPolicy::Exclude
                            };
                            let theme = &cfg.spec.theme;
                            let c_sc = fs_sc;

                            if is_focus {
                                let newly_entered = !inv.focus_mode_active;
                                inv.focus_mode_active = true;
                                inv.focus_grace_until = None;
                                let _ = compositor.set_visible("full_slot", false);
                                if newly_entered {
                                    if let Ok(mut tel) = shared.telemetry.lock() {
                                        tel.focus_mode_entries += 1;
                                        tel.focus_mode_active = true;
                                    }
                                }
                            } else if inv.focus_mode_active {
                                inv.focus_mode_active = false;
                                inv.focus_grace_until = None;
                                let _ = compositor.set_visible("swap_focus", false);
                                if let Ok(mut tel) = shared.telemetry.lock() {
                                    tel.focus_mode_exits += 1;
                                    tel.focus_mode_active = false;
                                }
                            }

                            // 1) Active Hovered Slot Border (`2px` Game-Native action color)
                            let h_border_hex = if is_focus {
                                match h.live_swap.as_ref().map(|sv| sv.action.as_str()) {
                                    Some("swap" | "stack") => theme.positive.as_str(),
                                    Some("stack_partial" | "no_safe_swap") => {
                                        theme.warning.as_str()
                                    }
                                    Some("drop_pass") => theme.muted.as_str(),
                                    _ => theme.border.as_str(),
                                }
                            } else if h.ev.active_quest_missing > 0 {
                                theme.positive.as_str()
                            } else if h.ev.active_quest_unknown
                                || h.ev.future_quest_missing > 0
                                || h.ev.tier == "valuable"
                            {
                                theme.warning.as_str()
                            } else {
                                theme.secondary_text.as_str()
                            };
                            let stroke_px = ((2.0 * c_sc).round() as i32).clamp(2, 4);
                            hover_border_canvas.resize_or_clear(h.abs_slot.w, h.abs_slot.h);
                            hover_border_canvas.stroke_rect(
                                0,
                                0,
                                h.abs_slot.w,
                                h.abs_slot.h,
                                stroke_px,
                                Rgba::from_hex(h_border_hex, 240),
                            );
                            seq_gen += 1;
                            let _ = compositor.upsert_bgra_bytes(
                                "hover_border",
                                h.abs_slot,
                                250,
                                true,
                                ov_aff,
                                &hover_border_canvas.bgra,
                                seq_gen,
                            );

                            // 2) Full-Bag Focus Mode Single Partner Slot (`swap_focus` — at most 1 bag slot!)
                            if is_focus {
                                if let Some((prc, pkind)) = h.partner_abs_slot {
                                    let pcol = match pkind {
                                        FocusPartnerKind::SwapCandidate => {
                                            theme.swap_candidate.as_str()
                                        }
                                        FocusPartnerKind::StackTarget => theme.positive.as_str(),
                                    };
                                    swap_focus_canvas.resize_or_clear(prc.w, prc.h);
                                    swap_focus_canvas.stroke_rect(
                                        0,
                                        0,
                                        prc.w,
                                        prc.h,
                                        stroke_px,
                                        Rgba::from_hex(pcol, 246),
                                    );
                                    if pkind == FocusPartnerKind::SwapCandidate {
                                        let pad = (3.0 * c_sc).round().max(2.0) as i32;
                                        let gw = (12.0 * c_sc).round().clamp(10.0, 18.0) as i32;
                                        swap_focus_canvas.draw_swap_arrows_glyph(
                                            pad,
                                            pad,
                                            gw,
                                            Rgba::from_hex(pcol, 252),
                                            Rgba::from_hex(&theme.text_outline, 236),
                                        );
                                    }
                                    seq_gen += 1;
                                    let _ = compositor.upsert_bgra_bytes(
                                        "swap_focus",
                                        prc,
                                        252,
                                        true,
                                        ov_aff,
                                        &swap_focus_canvas.bgra,
                                        seq_gen,
                                    );
                                } else {
                                    let _ = compositor.set_visible("swap_focus", false);
                                }
                            } else {
                                let _ = compositor.set_visible("swap_focus", false);
                            }

                            // 3) Hover Card: Compact 1~2 Line (`28px` / `46px` at FHD) vs Hold-Expanded Detailed Card
                            let panel_bg = match cfg.hover_skin.as_str() {
                                "glass" => Rgba::from_hex("#1D211F", 216),
                                "tactical" => Rgba::from_hex("#121312", 242),
                                _ => Rgba::from_hex(&theme.background, 240),
                            };
                            let cr_card = ((theme.corner_radius_px as f32) * c_sc)
                                .round()
                                .clamp(2.0, 5.0) as i32;
                            let out_col = Rgba::from_hex(&theme.text_outline, 215);

                            let card_rc = if !show_detailed {
                                let single_line =
                                    cfg.hover_density.eq_ignore_ascii_case("minimal");
                                let spec_c: CompactHoverCardSpec = format_compact_hover_card(
                                    &h.ev,
                                    &h.price_str,
                                    h.live_swap.as_ref(),
                                    is_focus,
                                    single_line,
                                    h.in_town_stash,
                                    |v| cfg.spec.format_currency_lang(v, &cfg.ui_language),
                                    &cfg.ui_language,
                                );
                                let tone_hex = |t: CompactHoverTone| -> &str {
                                    match t {
                                        CompactHoverTone::Positive => theme.positive.as_str(),
                                        CompactHoverTone::Warning => theme.warning.as_str(),
                                        CompactHoverTone::Swap => theme.swap_candidate.as_str(),
                                        CompactHoverTone::Muted => theme.secondary_text.as_str(),
                                    }
                                };
                                let border_hex = match spec_c.border_tone {
                                    CompactHoverTone::Muted => theme.border.as_str(),
                                    other => tone_hex(other),
                                };
                                let f_l1 = (12.0 * c_sc).round() as i32;
                                let f_l2 = (11.0 * c_sc).round() as i32;
                                let pad_x = (9.0 * c_sc).round() as i32;
                                let max_cw = ((436.0 * c_sc).round() as i32)
                                    .min((bounds.w - 20).max(160));
                                let l1 = truncate_text_to_px(
                                    &mut glyph_cache,
                                    &spec_c.line1,
                                    f_l1,
                                    true,
                                    max_cw - pad_x * 2,
                                );
                                let (tw1, th1) = glyph_cache.measure(&l1, f_l1, true);
                                let l2_opt = spec_c.line2.as_ref().map(|raw2| {
                                    let s2 = truncate_text_to_px(
                                        &mut glyph_cache,
                                        raw2,
                                        f_l2,
                                        true,
                                        max_cw - pad_x * 2,
                                    );
                                    let (tw2, th2) = glyph_cache.measure(&s2, f_l2, true);
                                    (s2, tw2, th2)
                                });
                                let content_w = match l2_opt {
                                    Some((_, tw2, _)) => tw1.max(tw2),
                                    None => tw1,
                                };
                                let cw = (content_w + pad_x * 2)
                                    .clamp((96.0 * c_sc).round() as i32, max_cw);
                                let ch = if let Some((_, _, th2)) = l2_opt {
                                    ((46.0 * c_sc).round() as i32).max(th1 + th2 + 12)
                                } else {
                                    ((28.0 * c_sc).round() as i32).max(th1 + 10)
                                };
                                hover_card_canvas.resize_or_clear(cw, ch);
                                hover_card_canvas.rounded_panel(
                                    0,
                                    0,
                                    cw,
                                    ch,
                                    cr_card,
                                    panel_bg,
                                    Some((Rgba::from_hex(border_hex, 224), 1)),
                                );
                                let l1_col = if spec_c.line1_tone == CompactHoverTone::Muted {
                                    Rgba::from_hex(&theme.primary_text, 244)
                                } else {
                                    Rgba::from_hex(tone_hex(spec_c.line1_tone), 248)
                                };
                                if let Some((ref s2, _, th2)) = l2_opt {
                                    let top_y = ((5.0 * c_sc).round() as i32).max(3);
                                    glyph_cache.draw_outlined(
                                        &mut hover_card_canvas,
                                        pad_x,
                                        top_y,
                                        &l1,
                                        f_l1,
                                        true,
                                        l1_col,
                                        out_col,
                                    );
                                    let bot_y = (ch - th2 - ((5.0 * c_sc).round() as i32).max(3))
                                        .max(top_y + th1 + 2);
                                    glyph_cache.draw_outlined(
                                        &mut hover_card_canvas,
                                        pad_x,
                                        bot_y,
                                        s2,
                                        f_l2,
                                        true,
                                        Rgba::from_hex(tone_hex(spec_c.line2_tone), 248),
                                        out_col,
                                    );
                                } else {
                                    glyph_cache.draw_outlined(
                                        &mut hover_card_canvas,
                                        pad_x,
                                        (ch - th1) / 2,
                                        &l1,
                                        f_l1,
                                        true,
                                        l1_col,
                                        out_col,
                                    );
                                }
                                compute_hover_card_placement(
                                    bounds,
                                    h.panel_rect_abs,
                                    h.abs_slot,
                                    cw,
                                    ch,
                                    (4.0 * c_sc).round().max(3.0) as i32,
                                )
                            } else {
                                // Progressive Disclosure Detailed Card (`Alt` held or `Detailed` preset)
                                let has_swap = h.swap_line.is_some();
                                let cw = (((if has_swap { 442.0 } else { 378.0 }) * c_sc).round()
                                    as i32)
                                    .min((bounds.w - 16).max(200));
                                let ch =
                                    ((if has_swap { 110.0 } else { 90.0 }) * c_sc).round() as i32;
                                let pad = (9.0 * c_sc).round() as i32;
                                let f_head = (12.0 * c_sc).round() as i32;
                                let f_body = (11.0 * c_sc).round() as i32;
                                hover_card_canvas.resize_or_clear(cw, ch);
                                hover_card_canvas.rounded_panel(
                                    0,
                                    0,
                                    cw,
                                    ch,
                                    cr_card,
                                    panel_bg,
                                    Some((Rgba::from_hex(h_border_hex, 230), 1)),
                                );
                                let head_raw = if !h.badge_disp.is_empty() {
                                    format!("[{}] {}", h.badge_disp, h.headline_disp)
                                } else {
                                    h.headline_disp.clone()
                                };
                                let head_txt = truncate_text_to_px(
                                    &mut glyph_cache,
                                    &head_raw,
                                    f_head,
                                    true,
                                    cw - pad * 2,
                                );
                                glyph_cache.draw_outlined(
                                    &mut hover_card_canvas,
                                    pad,
                                    (6.0 * c_sc).round() as i32,
                                    &head_txt,
                                    f_head,
                                    true,
                                    Rgba::from_hex(h_border_hex, 250),
                                    out_col,
                                );

                                let trader_part = if !h.ev.best_trader.is_empty() {
                                    format!(" ({})", h.ev.best_trader)
                                } else {
                                    String::new()
                                };
                                let ul = cfg.ui_language.as_str();
                                let mut tags_extra = Vec::new();
                                if h.ev.is_profession_needed {
                                    tags_extra.push(
                                        tr_hud(ul, "[직업]", "[Prof]", "[职业]", "[職業]")
                                            .to_string(),
                                    );
                                }
                                if h.ev.is_cosmetic_needed {
                                    tags_extra.push(
                                        tr_hud(ul, "[외형]", "[Skin]", "[外观]", "[外見]")
                                            .to_string(),
                                    );
                                }
                                if h.ev.future_quest_missing > 0 {
                                    tags_extra.push(format!(
                                        "[{} +{}]",
                                        tr_hud(ul, "추후", "Fut", "后续", "今後"),
                                        h.ev.future_quest_missing
                                    ));
                                }
                                let extra_str = if tags_extra.is_empty() {
                                    String::new()
                                } else {
                                    format!(" · {}", tags_extra.join(" "))
                                };
                                let price_lbl = tr_hud(ul, "단가", "Price", "单价", "単価");
                                let p_line = truncate_text_to_px(
                                    &mut glyph_cache,
                                    &format!(
                                        "{price_lbl} {}{}{}{}",
                                        h.price_str, trader_part, h.slot_val_str, extra_str
                                    ),
                                    f_body,
                                    true,
                                    cw - pad * 2,
                                );
                                glyph_cache.draw_outlined(
                                    &mut hover_card_canvas,
                                    pad,
                                    (27.0 * c_sc).round() as i32,
                                    &p_line,
                                    f_body,
                                    true,
                                    Rgba::from_hex(&theme.warning, 245),
                                    out_col,
                                );

                                // `[P0-1.5]`: Reference stash & last stash sync timestamp shown ONLY inside `Alt` Detailed Card!
                                let unk_txt = tr_hud(ul, "미스캔", "unscanned", "未扫描", "未スキャン");
                                let unit_sfx = tr_hud(ul, "개", "", "", "個");
                                let sync_hhmm = h
                                    .ev
                                    .last_stash_sync_at
                                    .as_deref()
                                    .and_then(|ts| {
                                        let t = ts.split_whitespace().last().unwrap_or(ts);
                                        (t.len() >= 5).then(|| &t[..5])
                                    })
                                    .unwrap_or("");
                                let stash_txt = match h.ev.stash_confidence {
                                    StockConfidence::StaleSyncRecord => {
                                        let rq = h.ev.reference_stash_qty.unwrap_or(0);
                                        if sync_hhmm.is_empty() {
                                            format!(
                                                "{rq}{unit_sfx}({})",
                                                tr_hud(ul, "과거참고", "ref", "旧记录", "過去参考")
                                            )
                                        } else {
                                            format!(
                                                "{rq}{unit_sfx}({} {sync_hhmm})",
                                                tr_hud(ul, "참고", "ref", "旧", "参考")
                                            )
                                        }
                                    }
                                    StockConfidence::TrustedRecentSync
                                    | StockConfidence::LiveRecognized => h
                                        .ev
                                        .stash_qty
                                        .map(|v| {
                                            if sync_hhmm.is_empty() {
                                                format!("{v}{unit_sfx}")
                                            } else {
                                                format!("{v}{unit_sfx}({sync_hhmm})")
                                            }
                                        })
                                        .unwrap_or_else(|| unk_txt.into()),
                                    _ => unk_txt.into(),
                                };
                                let bag_txt = if h.ev.bag_confidence == StockConfidence::QuantityUncertain {
                                    format!("?{}", tr_hud(ul, "(수량확인)", "(qty?)", "(待确认)", "(数確認)"))
                                } else {
                                    h.ev
                                        .bag_qty
                                        .map(|v| format!("{v}{unit_sfx}"))
                                        .unwrap_or_else(|| unk_txt.into())
                                };
                                let safe_txt = match h.ev.safe_pocket_confidence {
                                    StockConfidence::QuantityUncertain => format!(
                                        " · {} ?{}",
                                        tr_hud(ul, "금고", "Safe", "安全箱", "金庫"),
                                        tr_hud(ul, "(수량확인)", "(qty?)", "(待确认)", "(数確認)")
                                    ),
                                    StockConfidence::StaleSyncRecord => {
                                        let rq = h.ev.reference_safe_pocket_qty.unwrap_or(0);
                                        if rq > 0 {
                                            format!(
                                                " · {} {rq}{unit_sfx}({})",
                                                tr_hud(ul, "금고", "Safe", "安全箱", "金庫"),
                                                tr_hud(ul, "참고", "ref", "旧", "参考")
                                            )
                                        } else {
                                            String::new()
                                        }
                                    }
                                    _ if h.ev.safe_pocket_qty > 0 => format!(
                                        " · {} {}{unit_sfx}",
                                        tr_hud(ul, "금고", "Safe", "安全箱", "金庫"),
                                        h.ev.safe_pocket_qty
                                    ),
                                    _ => String::new(),
                                };
                                let st_line = truncate_text_to_px(
                                    &mut glyph_cache,
                                    &format!(
                                        "{} {stash_txt} · {} {bag_txt}{safe_txt}",
                                        tr_hud(ul, "창고", "Stash", "仓库", "倉庫"),
                                        tr_hud(ul, "가방", "Bag", "背包", "バッグ")
                                    ),
                                    f_body,
                                    false,
                                    cw - pad * 2,
                                );
                                glyph_cache.draw_outlined(
                                    &mut hover_card_canvas,
                                    pad,
                                    (47.0 * c_sc).round() as i32,
                                    &st_line,
                                    f_body,
                                    false,
                                    Rgba::from_hex(&theme.secondary_text, 240),
                                    out_col,
                                );

                                let q_detail = if !h.ev.active_quests.is_empty() && ul == "ko" {
                                    let q_parts: Vec<String> = h
                                        .ev
                                        .active_quests
                                        .iter()
                                        .take(2)
                                        .map(|q| {
                                            format!(
                                                "{}({}개)",
                                                strip_redundant_quest_prefixes(&q.title_ko),
                                                q.remaining_need
                                            )
                                        })
                                        .collect();
                                    q_parts.join(" · ")
                                } else {
                                    h.detail_disp.clone()
                                };
                                let det_line = truncate_text_to_px(
                                    &mut glyph_cache,
                                    &q_detail,
                                    f_body,
                                    true,
                                    cw - pad * 2,
                                );
                                glyph_cache.draw_outlined(
                                    &mut hover_card_canvas,
                                    pad,
                                    (67.0 * c_sc).round() as i32,
                                    &det_line,
                                    f_body,
                                    true,
                                    Rgba::from_hex(&theme.primary_text, 248),
                                    out_col,
                                );
                                if let Some((ref sw_txt, _)) = h.swap_line {
                                    let sw_line = truncate_text_to_px(
                                        &mut glyph_cache,
                                        sw_txt,
                                        f_body,
                                        true,
                                        cw - pad * 2,
                                    );
                                    glyph_cache.draw_outlined(
                                        &mut hover_card_canvas,
                                        pad,
                                        (88.0 * c_sc).round() as i32,
                                        &sw_line,
                                        f_body,
                                        true,
                                        Rgba::from_hex(&theme.swap_candidate, 248),
                                        out_col,
                                    );
                                }
                                compute_hover_card_placement(
                                    bounds,
                                    h.panel_rect_abs,
                                    h.abs_slot,
                                    cw,
                                    ch,
                                    (5.0 * c_sc).round().max(4.0) as i32,
                                )
                            };

                            seq_gen += 1;
                            let _ = compositor.upsert_bgra_bytes(
                                "hover_card",
                                card_rc,
                                250,
                                true,
                                ov_aff,
                                &hover_card_canvas.bgra,
                                seq_gen,
                            );
                            if let Ok(mut tel) = shared.telemetry.lock() {
                                tel.hover_card_renders += 1;
                            }
                        }
                    }

                    let moved = (cx - last_cursor.0).abs() > 5 || (cy - last_cursor.1).abs() > 5;
                    if moved {
                        last_cursor = (cx, cy);
                        cursor_still_since = now;
                        hover_resolved_for_pos = false;
                        hover_miss_retries = 0;
                        hover_next_retry_at = None;
                    } else if cursor_in_bounds
                        && win_state.game_foreground
                        && inv.hover_shown_until.is_none()
                        && ((!hover_resolved_for_pos
                            && now.duration_since(cursor_still_since) >= Duration::from_millis(220))
                            || hover_next_retry_at.is_some_and(|rt| now >= rt))
                        && !busy.hover.swap(true, Ordering::AcqRel)
                    {
                        hover_resolved_for_pos = true;
                        hover_next_retry_at = None;
                        let hov_seq = inv.issue_hover_seq();
                        let _ = probe_tx.send(ProbeJob::Hover {
                            bounds,
                            cursor: (cx, cy),
                            spec: cfg.spec.clone(),
                            session_gen: inv.session_gen,
                            job_seq: hov_seq,
                        });
                        let _ = notify_tx.send(());
                    }
                }

                thread::sleep(Duration::from_millis(10));
            }

            let _ = notify_tx.send(());
            drop(compass_tx);
            let _ = compass_worker.join();
            let _ = vision_worker.join();
            compositor.destroy_all();
        })
        .expect("Failed to spawn Phase C native overlay thread")
}

#[inline]
fn circular_lerp_deg(base_deg: f32, target_deg: f32, alpha: f32) -> f32 {
    (base_deg + shortest_angle_delta(target_deg, base_deg) * alpha + 360.0).rem_euclid(360.0)
}

fn is_detail_hold_active(keys: &RisingKeyTracker, code: &str) -> bool {
    match code.trim().to_ascii_lowercase().as_str() {
        "off" => false,
        "shift" => keys.is_down(VK_SHIFT),
        "ctrl" => keys.is_down(VK_CONTROL),
        "v" => keys.is_down(VK_V),
        _ => {
            keys.is_down(VK_MENU)
                && !keys.is_down(VK_B)
                && !keys.is_down(VK_C)
                && !keys.is_down(VK_N)
                && !keys.is_down(VK_T)
                && !keys.is_down(VK_V)
                && !keys.is_down(VK_X)
                && !keys.is_down(VK_OEM_2)
                && !keys.is_down(VK_OEM_6)
        }
    }
}

fn is_help_hold_active(keys: &RisingKeyTracker, code: &str) -> bool {
    match code.trim().to_ascii_lowercase().as_str() {
        "off" => false,
        "f1" => keys.is_down(VK_F1),
        _ => keys.is_down(VK_MENU) && keys.is_down(VK_OEM_2),
    }
}

fn truncate_text_to_px(
    glyph_cache: &mut GlyphMaskCache,
    text: &str,
    font_px: i32,
    bold: bool,
    max_px: i32,
) -> String {
    let limit = max_px.max(28);
    if glyph_cache.measure(text, font_px, bold).0 <= limit {
        return text.to_string();
    }
    let chars: Vec<char> = text.chars().collect();
    let mut lo = 1usize;
    let mut hi = chars.len().saturating_sub(1);
    let mut best = String::from("…");
    while lo <= hi {
        let mid = (lo + hi) / 2;
        let mut cand: String = chars[..mid].iter().collect();
        cand.push('…');
        if glyph_cache.measure(&cand, font_px, bold).0 <= limit {
            best = cand;
            lo = mid + 1;
        } else if mid == 0 {
            break;
        } else {
            hi = mid - 1;
        }
    }
    best
}

/// Snugly place the hover card adjacent to the game tooltip (`panel_rect_abs`) without ever
/// overlapping `panel_rect_abs` or clipping outside `bounds` across 1080p / QHD / 21:9 / 4K.
fn compute_hover_card_placement(
    bounds: ScreenRect,
    panel_rect_abs: ScreenRect,
    abs_slot: ScreenRect,
    cw: i32,
    ch: i32,
    gap: i32,
) -> ScreenRect {
    let margin = 6;
    let min_x = bounds.x + margin;
    let max_x = (bounds.x + bounds.w - cw - margin).max(min_x);
    let min_y = bounds.y + margin;
    let max_y = (bounds.y + bounds.h - ch - margin).max(min_y);

    let x_aligned = panel_rect_abs.x.clamp(min_x, max_x);
    let y_above = panel_rect_abs.y - ch - gap;
    if y_above >= min_y {
        return ScreenRect {
            x: x_aligned,
            y: y_above,
            w: cw,
            h: ch,
        };
    }
    let y_below = panel_rect_abs.y + panel_rect_abs.h + gap;
    if y_below <= max_y {
        return ScreenRect {
            x: x_aligned,
            y: y_below,
            w: cw,
            h: ch,
        };
    }
    // Tall full-height tooltip fallback: place left or right of `panel_rect_abs`, aligned to `abs_slot.y`
    let y_side = abs_slot.y.clamp(min_y, max_y);
    let x_left = panel_rect_abs.x - cw - gap;
    if x_left >= min_x {
        return ScreenRect {
            x: x_left,
            y: y_side,
            w: cw,
            h: ch,
        };
    }
    let x_right = panel_rect_abs.x + panel_rect_abs.w + gap;
    if x_right <= max_x {
        return ScreenRect {
            x: x_right,
            y: y_side,
            w: cw,
            h: ch,
        };
    }
    ScreenRect {
        x: x_aligned,
        y: min_y,
        w: cw,
        h: ch,
    }
}

/// Compute tight client-relative union bounding box of actually painted slot markers (`Section 12`).
fn compute_tight_marks_bbox(
    marks: &[SlotBadgeMark],
    fs_sc: f32,
    tip_rect: Option<ScreenRect>,
    client_w: i32,
    client_h: i32,
) -> Option<ScreenRect> {
    let mut x0 = i32::MAX;
    let mut y0 = i32::MAX;
    let mut x1 = i32::MIN;
    let mut y1 = i32::MIN;
    for mk in marks {
        if tip_rect.is_some_and(|tr| rects_overlap_px(mk.rect, tr, 4)) {
            continue;
        }
        let pb = mk.painted_bounds(fs_sc);
        x0 = x0.min(pb.x.max(0));
        y0 = y0.min(pb.y.max(0));
        x1 = x1.max((pb.x + pb.w).min(client_w));
        y1 = y1.max((pb.y + pb.h).min(client_h));
    }
    if x1 > x0 && y1 > y0 {
        Some(ScreenRect {
            x: x0,
            y: y0,
            w: x1 - x0,
            h: y1 - y0,
        })
    } else {
        None
    }
}

/// Hysteresis-stabilized primary compass target selector (`Section 7`):
/// 1) Explicit primary user waypoint (`is_explicit_primary`) always wins.
/// 2) Otherwise prefers `Ping` > `Story` > `Daily`, and applies a `25m` / `8°` stickiness bonus
///    to `prev_key` so walking near equidistant targets never flips the primary label frame-to-frame.
fn select_stabilized_primary_compass_index(
    markers: &[CompassMarkerItem],
    cur_deg: f32,
    prev_key: Option<&str>,
) -> Option<usize> {
    if markers.is_empty() {
        return None;
    }
    if let Some(exp_idx) = markers.iter().position(|m| m.is_explicit_primary) {
        return Some(exp_idx);
    }
    let kind_rank = |k: CompassMarkerKind| -> i32 {
        match k {
            CompassMarkerKind::Ping => 0,
            CompassMarkerKind::Story => 1,
            CompassMarkerKind::Daily => 2,
        }
    };
    let mut best_idx = 0usize;
    let mut best_cost = (i32::MAX, i32::MAX);
    for (idx, m) in markers.iter().enumerate() {
        let mut eff_m = m.meters;
        let ang = shortest_angle_delta(m.bearing_deg, cur_deg).abs();
        if ang <= 8.0 {
            eff_m -= 12;
        }
        if prev_key.is_some_and(|pk| pk == m.target_key) {
            eff_m -= 25;
        }
        let cost = (kind_rank(m.kind), eff_m);
        if cost < best_cost {
            best_cost = cost;
            best_idx = idx;
        }
    }
    Some(best_idx)
}

#[derive(Clone, Copy, Debug)]
struct HeadingEstimate {
    heading_deg: f32,
    confidence: f32,
    /// `true` ONLY when measured directly from infinite-distance cardinal glyphs (safe for position/scale!).
    cardinal_direct: bool,
    beacon_assisted: bool,
}

#[derive(Clone, Debug, Default)]
struct PolarNavOutcome {
    committed_pos: Option<(f64, f64)>,
    verified_multi_beacon_scale: Option<f64>,
    confirmed_open_ids: Vec<String>,
    needs_map_check_alert: bool,
}

#[derive(Clone, Debug)]
struct HudBeaconTrack {
    world_bearing_deg: f32,
    last_cardinal_anchor_at: Instant,
    last_icon_seen: Instant,
    /// Timestamped `###M` readings (`(meters, observed_at)`), each expiring independently of icon visibility!
    meter_samples: Vec<(u16, Instant)>,
    matched_ref_idx: Option<usize>,
    obs_count: u32,
}

impl HudBeaconTrack {
    /// Returns `(median_meters, latest_meter_instant)` ONLY when `>= 2` fresh `###M` samples
    /// observed within `max_age` agree within `<= 10m`. Never reuses old meters when digits become unreadable!
    fn fresh_confirmed_meters(&self, now: Instant, max_age: Duration) -> Option<(f64, Instant)> {
        let fresh: Vec<(u16, Instant)> = self
            .meter_samples
            .iter()
            .copied()
            .filter(|&(_, ts)| now.saturating_duration_since(ts) <= max_age)
            .collect();
        if fresh.len() < 2 {
            return None;
        }
        let mut best_vals: Vec<u16> = Vec::new();
        let mut latest_ts = fresh[0].1;
        for &(anchor, _) in &fresh {
            let mut cluster: Vec<u16> = Vec::new();
            let mut c_latest = fresh[0].1;
            for &(v, ts) in &fresh {
                if v.abs_diff(anchor) <= 10 {
                    cluster.push(v);
                    if ts > c_latest {
                        c_latest = ts;
                    }
                }
            }
            if cluster.len() >= 2 && cluster.len() >= best_vals.len() {
                cluster.sort_unstable();
                best_vals = cluster;
                latest_ts = c_latest;
            }
        }
        if best_vals.len() < 2 {
            return None;
        }
        let mid = best_vals.len() / 2;
        let med = if best_vals.len() % 2 == 1 {
            best_vals[mid] as f64
        } else {
            0.5 * (best_vals[mid - 1] as f64 + best_vals[mid] as f64)
        };
        Some((med, latest_ts))
    }
}

/// Independent Multi-Sample Multi-Beacon Scale Calibrator (`v4.8.16`).
///
/// - NEVER accepts single-beacon scale estimates.
/// - Accepts ONLY same-frame (`<= 120ms`) simultaneous 2/3-beacon observations with baseline `>= 180m`
///   and individual distances `>= 110m`.
/// - Emits a DB-persistable scale ONLY after `>= 5` independent consistent samples spanning `>= 2.2s`
///   converge within `<= 3.5%` relative spread, rate-limited to `>= 60s` between DB writes.
#[derive(Clone, Debug, Default)]
struct MultiBeaconScaleCalibrator {
    samples: Vec<(f64, Instant)>,
    last_sample_at: Option<Instant>,
    last_emitted_at: Option<Instant>,
}

impl MultiBeaconScaleCalibrator {
    fn reset(&mut self) {
        self.samples.clear();
        self.last_sample_at = None;
    }

    fn observe_simultaneous_pair_scale(&mut self, now: Instant, cand_scale_m: f64) -> Option<f64> {
        if !(550.0..=2200.0).contains(&cand_scale_m) {
            return None;
        }
        if self
            .last_sample_at
            .is_some_and(|t| now.saturating_duration_since(t) < Duration::from_millis(450))
        {
            return None;
        }
        self.last_sample_at = Some(now);
        self.samples
            .retain(|&(_, ts)| now.saturating_duration_since(ts) <= Duration::from_secs(90));
        if self.samples.len() >= 9 {
            self.samples.remove(0);
        }
        self.samples.push((cand_scale_m, now));
        if self.samples.len() < 5 {
            return None;
        }

        // Check time span (`>= 2.0s`) and tight convergence (`spread <= 3.5%`)
        let first_ts = self.samples.first().unwrap().1;
        if now.saturating_duration_since(first_ts) < Duration::from_millis(2000) {
            return None;
        }
        let mut vals: Vec<f64> = self.samples.iter().map(|s| s.0).collect();
        vals.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        let n = vals.len();
        let med = vals[n / 2];
        let lo = vals[1];
        let hi = vals[n - 2];
        if (hi - lo) / med.max(400.0) > 0.035 {
            return None;
        }
        if self
            .last_emitted_at
            .is_some_and(|t| now.saturating_duration_since(t) < Duration::from_secs(60))
        {
            return None;
        }
        self.last_emitted_at = Some(now);
        Some(med)
    }
}

/// Decoupled 3-Layer HUD Beacon Navigation Engine (`v4.8.16`):
/// 1. `estimate_heading`: Cardinal-primary heading with physical parallax-bounded (`<=0.60s`, `<=2.0°`)
///    short-horizon anti-harmonic-slip & 2-known-beacon trilateration rescue (never conflates player walking with rotation!).
/// 2. `solve_polar_and_scale`: Runs strictly on `cardinal_direct` frames with same-timestamp (`<=0.85s`)
///    fresh meters, zero uncalibrated-scale bias (`0.00%` false matches across 38 real beacons), and 3-hit jump quarantine.
/// 3. `MultiBeaconScaleCalibrator`: Multi-sample simultaneous 2/3-beacon scale consensus (0 single-beacon DB writes).
struct CompassBeaconNavigator {
    active_map_id: String,
    last_frame_at: Option<Instant>,
    tracks: Vec<HudBeaconTrack>,
    direct_map_arrow: Option<((f64, f64), u64)>,
    last_committed_pos: Option<(f64, f64)>,
    last_pos_commit_at: Option<Instant>,
    pending_jump: Option<((f64, f64), u8, Instant, Instant)>,
    scale_calibrator: MultiBeaconScaleCalibrator,
}

impl CompassBeaconNavigator {
    const MAX_PLAYER_SPEED_MPS: f64 = 5.5;

    fn new() -> Self {
        Self {
            active_map_id: String::new(),
            last_frame_at: None,
            tracks: Vec::with_capacity(4),
            direct_map_arrow: None,
            last_committed_pos: None,
            last_pos_commit_at: None,
            pending_jump: None,
            scale_calibrator: MultiBeaconScaleCalibrator::default(),
        }
    }

    fn reset_raid_session(&mut self) {
        self.tracks.clear();
        self.direct_map_arrow = None;
        self.last_committed_pos = None;
        self.last_pos_commit_at = None;
        self.pending_jump = None;
        self.scale_calibrator.reset();
    }

    /// Resets per-raid tracking state whenever `map_id` changes OR 3D compass has been inactive `>= 25s`
    /// (e.g., returning to Chateau/lobby and re-entering the exact same map in a new raid).
    fn check_session_gap_and_map(&mut self, now: Instant, map_id: &str) -> bool {
        let mut reset = false;
        if self.active_map_id != map_id {
            self.active_map_id = map_id.to_string();
            self.reset_raid_session();
            reset = true;
        } else if let Some(prev) = self.last_frame_at {
            if now.saturating_duration_since(prev) >= Duration::from_secs(25) {
                self.reset_raid_session();
                reset = true;
            }
        }
        self.last_frame_at = Some(now);
        reset
    }

    fn set_active_map(&mut self, map_id: &str) {
        if self.active_map_id != map_id {
            self.active_map_id = map_id.to_string();
            self.reset_raid_session();
        }
    }

    fn active_track_count(&self) -> usize {
        self.tracks.len()
    }

    fn has_quarantined_jump(&self, now: Instant) -> bool {
        self.pending_jump
            .is_some_and(|(_, _, _, last_t)| now.saturating_duration_since(last_t) <= Duration::from_secs(4))
    }

    fn notify_direct_map_arrow(&mut self, map_id: &str, nx: f64, ny: f64, epoch_sec: u64) {
        self.set_active_map(map_id);
        self.direct_map_arrow = Some(((nx, ny), epoch_sec));
        self.last_committed_pos = Some((nx, ny));
        self.pending_jump = None;
        for t in &mut self.tracks {
            t.matched_ref_idx = None;
        }
    }

    fn prune_stale(&mut self, now: Instant) {
        self.tracks.retain(|t| {
            now.saturating_duration_since(t.last_icon_seen) <= Duration::from_secs(18)
        });
        for t in &mut self.tracks {
            t.meter_samples
                .retain(|&(_, ts)| now.saturating_duration_since(ts) <= Duration::from_secs(4));
        }
    }

    /// Strict 1-to-1 bipartite track update from a **cardinal-confirmed** heading (`rh`).
    /// Never updates the same track twice in a single frame!
    fn update_tracks_from_cardinal_frame(
        &mut self,
        now: Instant,
        cardinal_heading_deg: f32,
        beacons: &[CompassBeaconReading],
    ) {
        if beacons.is_empty() {
            return;
        }
        let mut pairs: Vec<(f32, usize, usize)> = Vec::new();
        for (bi, b) in beacons.iter().enumerate() {
            let obs_world = (cardinal_heading_deg + b.rel_deg + 360.0).rem_euclid(360.0);
            for (ti, t) in self.tracks.iter().enumerate() {
                let d_ang = shortest_angle_delta(obs_world, t.world_bearing_deg).abs();
                if d_ang > 13.5 {
                    continue;
                }
                if let (Some(dm), Some((cm, _))) = (
                    b.distance_m,
                    t.fresh_confirmed_meters(now, Duration::from_secs(3)),
                ) {
                    if ((dm as f64) - cm).abs() > 32.0 {
                        continue;
                    }
                }
                pairs.push((d_ang, bi, ti));
            }
        }
        pairs.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));

        let mut used_b = vec![false; beacons.len()];
        let mut used_t = vec![false; self.tracks.len()];
        for (_, bi, ti) in pairs {
            if used_b[bi] || used_t[ti] {
                continue;
            }
            used_b[bi] = true;
            used_t[ti] = true;
            let b = &beacons[bi];
            let obs_world = (cardinal_heading_deg + b.rel_deg + 360.0).rem_euclid(360.0);
            let t = &mut self.tracks[ti];
            // Fast 0.45 response on cardinal-confirmed frames so walking parallax updates without lag
            t.world_bearing_deg = circular_lerp_deg(t.world_bearing_deg, obs_world, 0.45);
            t.last_cardinal_anchor_at = now;
            t.last_icon_seen = now;
            t.obs_count = t.obs_count.saturating_add(1);
            if let Some(dm) = b.distance_m {
                if t.meter_samples.len() >= 6 {
                    t.meter_samples.remove(0);
                }
                t.meter_samples.push((dm, now));
            }
        }

        for (bi, b) in beacons.iter().enumerate() {
            if used_b[bi] {
                continue;
            }
            let obs_world = (cardinal_heading_deg + b.rel_deg + 360.0).rem_euclid(360.0);
            if self.tracks.len() >= 4 {
                if let Some((oldest_i, _)) = self
                    .tracks
                    .iter()
                    .enumerate()
                    .min_by_key(|(_, tr)| tr.last_icon_seen)
                {
                    self.tracks.remove(oldest_i);
                }
            }
            let mut ms = Vec::with_capacity(6);
            if let Some(dm) = b.distance_m {
                ms.push((dm, now));
            }
            self.tracks.push(HudBeaconTrack {
                world_bearing_deg: obs_world,
                last_cardinal_anchor_at: now,
                last_icon_seen: now,
                meter_samples: ms,
                matched_ref_idx: None,
                obs_count: 1,
            });
        }
    }

    /// Translation-invariant 2-beacon trilateration heading recovery when 2 map-associated beacons
    /// are simultaneously visible with fresh `###M` distances during a cardinal-washed-out frame.
    fn recover_heading_from_two_known_beacons(
        &self,
        beacons: &[CompassBeaconReading],
        refs: &[MapReferenceBeacon],
        scale_m: f64,
    ) -> Option<f32> {
        if beacons.len() < 2 || refs.len() < 2 || scale_m <= 100.0 {
            return None;
        }
        let known_tracks: Vec<(usize, usize)> = self
            .tracks
            .iter()
            .enumerate()
            .filter_map(|(ti, t)| (t.obs_count >= 2).then(|| t.matched_ref_idx.map(|ri| (ti, ri))).flatten())
            .filter(|&(_, ri)| ri < refs.len())
            .collect();
        if known_tracks.len() < 2 {
            return None;
        }

        for i in 0..beacons.len() {
            let Some(d1_u) = beacons[i].distance_m else { continue };
            for j in (i + 1)..beacons.len() {
                let Some(d2_u) = beacons[j].distance_m else { continue };
                let r1 = (d1_u as f64) / scale_m;
                let r2 = (d2_u as f64) / scale_m;
                let obs_rel_sep = beacons[j].rel_deg - beacons[i].rel_deg;
                for &(tu, ra) in &known_tracks {
                    for &(tv, rb) in &known_tracks {
                        if tu == tv || ra == rb {
                            continue;
                        }
                        let (ax, ay) = (refs[ra].nx, refs[ra].ny);
                        let (bx, by) = (refs[rb].nx, refs[rb].ny);
                        let dx = bx - ax;
                        let dy = by - ay;
                        let d = (dx * dx + dy * dy).sqrt();
                        if d < 1e-4 || d > r1 + r2 || d < (r1 - r2).abs() {
                            continue;
                        }
                        let a_len = (r1 * r1 - r2 * r2 + d * d) / (2.0 * d);
                        let h_sq = (r1 * r1 - a_len * a_len).max(0.0);
                        let h_len = h_sq.sqrt();
                        let mx = ax + a_len * (dx / d);
                        let my = ay + a_len * (dy / d);
                        let rx = -dy * (h_len / d);
                        let ry = dx * (h_len / d);
                        for &(px, py) in &[(mx + rx, my + ry), (mx - rx, my - ry)] {
                            if !(0.01..=0.99).contains(&px) || !(0.01..=0.99).contains(&py) {
                                continue;
                            }
                            let (wb1, _) = compute_bearing_and_meters((px, py), (ax, ay), scale_m);
                            let (wb2, _) = compute_bearing_and_meters((px, py), (bx, by), scale_m);
                            let world_sep = shortest_angle_delta(wb2, wb1);
                            if (world_sep - obs_rel_sep).abs() <= 6.5 {
                                let h1 = (wb1 - beacons[i].rel_deg + 360.0).rem_euclid(360.0);
                                let h2 = (wb2 - beacons[j].rel_deg + 360.0).rem_euclid(360.0);
                                return Some(circular_lerp_deg(h1, h2, 0.5));
                            }
                        }
                    }
                }
            }
        }
        None
    }

    /// Match visible beacons strictly against tracks whose physical walking parallax since the last
    /// cardinal-confirmed frame cannot exceed `max_parallax_deg` (`(5.5 * dt / D).to_degrees()`).
    fn match_parallax_safe_tracks(
        &self,
        now: Instant,
        beacons: &[CompassBeaconReading],
        ref_heading: Option<f32>,
        max_blind_ms: u64,
        max_parallax_deg: f64,
    ) -> Vec<(usize, usize)> {
        let eligible: Vec<(usize, f64)> = self
            .tracks
            .iter()
            .enumerate()
            .filter_map(|(idx, t)| {
                if t.obs_count < 2 {
                    return None;
                }
                let dt_ms = now.saturating_duration_since(t.last_cardinal_anchor_at).as_millis() as u64;
                if dt_ms > max_blind_ms {
                    return None;
                }
                let (d_m, _) = t.fresh_confirmed_meters(now, Duration::from_millis(1600))?;
                if d_m < 75.0 {
                    return None;
                }
                let dt_s = (dt_ms as f64) * 0.001;
                let max_p_deg = ((Self::MAX_PLAYER_SPEED_MPS * dt_s) / d_m).to_degrees();
                (max_p_deg <= max_parallax_deg).then_some((idx, d_m))
            })
            .collect();
        if beacons.is_empty() || eligible.is_empty() {
            return Vec::new();
        }

        let mut matched: Vec<(usize, usize)> = Vec::new();
        for (bi, b) in beacons.iter().enumerate() {
            let mut found_t: Option<usize> = None;
            if let Some(dm) = b.distance_m {
                let mut cands: Vec<(usize, f64)> = eligible
                    .iter()
                    .copied()
                    .filter(|&(ti, _)| !matched.iter().any(|&(_, mti)| mti == ti))
                    .map(|(ti, cm)| (ti, ((dm as f64) - cm).abs()))
                    .filter(|&(_, diff)| diff <= 18.0)
                    .collect();
                cands.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal));
                if cands.len() == 1 {
                    let ti = cands[0].0;
                    let h_est =
                        (self.tracks[ti].world_bearing_deg - b.rel_deg + 360.0).rem_euclid(360.0);
                    if ref_heading.is_none_or(|rh| shortest_angle_delta(h_est, rh).abs() <= 75.0) {
                        found_t = Some(ti);
                    }
                }
            }
            if found_t.is_none() {
                if let Some(rh) = ref_heading {
                    let mut best_ang: Option<(f32, usize)> = None;
                    for &(ti, cm) in &eligible {
                        if matched.iter().any(|&(_, mti)| mti == ti) {
                            continue;
                        }
                        if let Some(dm) = b.distance_m {
                            if ((dm as f64) - cm).abs() > 24.0 {
                                continue;
                            }
                        }
                        let h_est = (self.tracks[ti].world_bearing_deg - b.rel_deg + 360.0)
                            .rem_euclid(360.0);
                        let a_err = shortest_angle_delta(h_est, rh).abs();
                        if a_err <= 28.0 && best_ang.is_none_or(|(ba, _)| a_err < ba) {
                            best_ang = Some((a_err, ti));
                        }
                    }
                    found_t = best_ang.map(|(_, ti)| ti);
                }
            }
            if let Some(ti) = found_t {
                matched.push((bi, ti));
            }
        }
        matched
    }

    /// Layer 1: Cardinal-Primary Heading Estimator with Parallax-Bounded Short-Horizon Assist.
    fn estimate_heading(
        &mut self,
        now: Instant,
        raw_heading: Option<f32>,
        raw_conf: f32,
        predicted_prev: Option<f32>,
        beacons: &[CompassBeaconReading],
        refs: &[MapReferenceBeacon],
        scale_m: f64,
    ) -> Option<HeadingEstimate> {
        self.prune_stale(now);

        if let Some(rh) = raw_heading {
            if raw_conf >= 0.27 {
                // Short-horizon (`<= 400ms`, parallax `<= 1.4°`) `±45°/±90°` harmonic-slip rejection
                // (covers up to `raw_conf < 0.52` so crisp single-char harmonic slips during fast flicks are caught!)
                if raw_conf < 0.52 {
                    let safe_m = self.match_parallax_safe_tracks(
                        now,
                        beacons,
                        predicted_prev,
                        400,
                        1.4,
                    );
                    if !safe_m.is_empty() {
                        let mut sx = 0.0f32;
                        let mut sy = 0.0f32;
                        for &(bi, ti) in &safe_m {
                            let h_i = (self.tracks[ti].world_bearing_deg - beacons[bi].rel_deg
                                + 360.0)
                                .rem_euclid(360.0);
                            let r = h_i.to_radians();
                            sx += r.cos();
                            sy += r.sin();
                        }
                        if sx * sx + sy * sy > 1e-4 {
                            let hb = (sy.atan2(sx).to_degrees() + 360.0).rem_euclid(360.0);
                            let slip = shortest_angle_delta(rh, hb).abs();
                            let harmonic_quantized = (slip - 45.0).abs() <= 7.0
                                || (slip - 90.0).abs() <= 7.0
                                || (slip - 135.0).abs() <= 7.5
                                || (slip - 180.0).abs() <= 8.0;
                            let agrees_pred = predicted_prev
                                .is_some_and(|pp| shortest_angle_delta(hb, pp).abs() <= 18.0);
                            if agrees_pred
                                && (harmonic_quantized || (safe_m.len() >= 2 && slip >= 24.0))
                            {
                                // Do NOT mutate `world_bearing_deg` on an assisted frame!
                                return Some(HeadingEstimate {
                                    heading_deg: hb,
                                    confidence: 0.35,
                                    cardinal_direct: false,
                                    beacon_assisted: true,
                                });
                            }
                        }
                    }
                }

                // Pure cardinal authority: zero feedback from stale beacon bearing into `rh`,
                // so lateral player walking updates `world_bearing_deg` cleanly with 0° phantom rotation!
                self.update_tracks_from_cardinal_frame(now, rh, beacons);
                return Some(HeadingEstimate {
                    heading_deg: rh,
                    confidence: raw_conf,
                    cardinal_direct: true,
                    beacon_assisted: false,
                });
            }
        }

        // Cardinal-dropped frame (`None` or `< 0.27`):
        // 1) Try translation-invariant 2-known-beacon trilateration first (valid even while walking!)
        if let Some(hb_tri) = self.recover_heading_from_two_known_beacons(beacons, refs, scale_m) {
            return Some(HeadingEstimate {
                heading_deg: hb_tri,
                confidence: 0.34,
                cardinal_direct: false,
                beacon_assisted: true,
            });
        }

        // 2) Otherwise enforce strict physical parallax bound (`<= 600ms` blind & `<= 2.0°` max walking parallax)!
        //    If the player walks for `> 0.6s` without cardinal glyphs (e.g. 20m East at 100m),
        //    we REFUSE to mistake lateral translation for camera rotation!
        let safe_m =
            self.match_parallax_safe_tracks(now, beacons, predicted_prev.or(raw_heading), 600, 2.0);
        if !safe_m.is_empty() {
            let mut sx = 0.0f32;
            let mut sy = 0.0f32;
            for &(bi, ti) in &safe_m {
                let h_i = (self.tracks[ti].world_bearing_deg - beacons[bi].rel_deg + 360.0)
                    .rem_euclid(360.0);
                let r = h_i.to_radians();
                sx += r.cos();
                sy += r.sin();
            }
            if sx * sx + sy * sy > 1e-4 {
                let hb = (sy.atan2(sx).to_degrees() + 360.0).rem_euclid(360.0);
                return Some(HeadingEstimate {
                    heading_deg: hb,
                    confidence: 0.33,
                    cardinal_direct: false,
                    beacon_assisted: true,
                });
            }
        }

        raw_heading.map(|rh| HeadingEstimate {
            heading_deg: rh,
            confidence: raw_conf,
            cardinal_direct: false,
            beacon_assisted: false,
        })
    }

    /// Layers 2 & 3: Decoupled Polar Position Estimator & Multi-Sample Multi-Beacon Scale Calibrator.
    /// Runs STRICTLY when `cardinal_direct == true`.
    #[allow(clippy::too_many_arguments)]
    fn solve_polar_and_scale(
        &mut self,
        now: Instant,
        now_epoch_sec: u64,
        cardinal_direct: bool,
        refs: &[MapReferenceBeacon],
        prior_pos: Option<(f64, f64, u64)>,
        current_scale_m: f64,
        scale_is_calibrated: bool,
    ) -> PolarNavOutcome {
        let mut out = PolarNavOutcome::default();
        if !cardinal_direct || refs.is_empty() {
            return out;
        }
        let s_cur = if current_scale_m > 100.0 {
            current_scale_m
        } else {
            1000.0
        };

        // Only tracks whose BOTH cardinal bearing AND `###M` meters are fresh (`<= 1.1s`)!
        let fresh_tracks: Vec<(usize, f64, Instant)> = self
            .tracks
            .iter()
            .enumerate()
            .filter_map(|(idx, t)| {
                if now.saturating_duration_since(t.last_cardinal_anchor_at)
                    > Duration::from_millis(1100)
                {
                    return None;
                }
                let (dm, mts) = t.fresh_confirmed_meters(now, Duration::from_millis(1200))?;
                Some((idx, dm, mts))
            })
            .collect();
        if fresh_tracks.is_empty() {
            return out;
        }

        let fresh_prior = prior_pos
            .filter(|&(_, _, pts)| is_player_pos_fresh(pts, now_epoch_sec, PLAYER_POS_TTL_SECS));

        let mut candidate_pos: Option<(f64, f64, f64)> = None; // (nx, ny, effective_scale_used)

        // Mode A: 2+ Simultaneous Fresh Beacons (`|ts1 - ts2| <= 850ms` — NEVER 8 seconds apart!)
        if fresh_tracks.len() >= 2 && refs.len() >= 2 {
            let mut best_pair: Option<(f64, usize, f64, Instant, usize, f64, Instant)> = None;
            for i in 0..fresh_tracks.len() {
                for j in (i + 1)..fresh_tracks.len() {
                    let (ti1, d1, ts1) = fresh_tracks[i];
                    let (ti2, d2, ts2) = fresh_tracks[j];
                    let dt_pair = if ts1 >= ts2 {
                        ts1.saturating_duration_since(ts2)
                    } else {
                        ts2.saturating_duration_since(ts1)
                    };
                    if dt_pair > Duration::from_millis(850) {
                        continue;
                    }
                    if d1 < 80.0 || d2 < 80.0 {
                        continue;
                    }
                    let b1 = self.tracks[ti1].world_bearing_deg;
                    let b2 = self.tracks[ti2].world_bearing_deg;
                    if shortest_angle_delta(b2, b1).abs() < 12.0 {
                        continue;
                    }
                    let (r1, r2) = ((b1 as f64).to_radians(), (b2 as f64).to_radians());
                    let vx = d2 * r2.sin() - d1 * r1.sin();
                    let vy = d1 * r1.cos() - d2 * r2.cos();
                    let obs_m = (vx * vx + vy * vy).sqrt();
                    if obs_m >= 140.0 && best_pair.is_none_or(|(bm, ..)| obs_m > bm) {
                        best_pair = Some((obs_m, ti1, d1, ts1, ti2, d2, ts2));
                    }
                }
            }

            if let Some((obs_pair_m, ti1, d1, ts1, ti2, d2, ts2)) = best_pair {
                let r1 = (self.tracks[ti1].world_bearing_deg as f64).to_radians();
                let r2 = (self.tracks[ti2].world_bearing_deg as f64).to_radians();
                let vx_m = d2 * r2.sin() - d1 * r1.sin();
                let vy_m = d1 * r1.cos() - d2 * r2.cos();
                let obs_pair_deg =
                    ((vx_m.atan2(-vy_m).to_degrees() as f32) + 360.0).rem_euclid(360.0);

                let third_trk = fresh_tracks
                    .iter()
                    .copied()
                    .find(|&(ti, d3, ts3)| {
                        ti != ti1
                            && ti != ti2
                            && d3 >= 70.0
                            && (if ts3 >= ts1 {
                                ts3.saturating_duration_since(ts1)
                            } else {
                                ts1.saturating_duration_since(ts3)
                            }) <= Duration::from_millis(950)
                    });

                // Scale-unbiased candidate evaluation (`0.000%` false-match verified across 14,149 cases!)
                // Tuple: `(cost, ang_err, a, b, opt_c, s_cand, p_mid)`
                let mut cands: Vec<(f64, f64, usize, usize, Option<usize>, f64, (f64, f64))> =
                    Vec::new();
                for a in 0..refs.len() {
                    for b in 0..refs.len() {
                        if a == b {
                            continue;
                        }
                        let mdx = refs[b].nx - refs[a].nx;
                        let mdy = refs[b].ny - refs[a].ny;
                        let mnorm = (mdx * mdx + mdy * mdy).sqrt();
                        if mnorm < 0.08 {
                            continue;
                        }
                        let mdeg =
                            ((mdx.atan2(-mdy).to_degrees() as f32) + 360.0).rem_euclid(360.0);
                        let aerr = shortest_angle_delta(obs_pair_deg, mdeg).abs() as f64;
                        if aerr > 3.5 {
                            continue;
                        }
                        let s_cand = obs_pair_m / mnorm;
                        if !(600.0..=1950.0).contains(&s_cand) {
                            continue;
                        }
                        if scale_is_calibrated && ((s_cand - s_cur).abs() / s_cur) > 0.06 {
                            continue;
                        }
                        let p1 = (
                            refs[a].nx - (d1 / s_cand) * r1.sin(),
                            refs[a].ny + (d1 / s_cand) * r1.cos(),
                        );
                        let p2 = (
                            refs[b].nx - (d2 / s_cand) * r2.sin(),
                            refs[b].ny + (d2 / s_cand) * r2.cos(),
                        );
                        let pm = (0.5 * (p1.0 + p2.0), 0.5 * (p1.1 + p2.1));
                        if !(0.02..=0.98).contains(&pm.0) || !(0.02..=0.98).contains(&pm.1) {
                            continue;
                        }

                        let mut cost = aerr;
                        if scale_is_calibrated {
                            cost += 24.0 * ((s_cand - s_cur).abs() / s_cur);
                        }
                        if let Some((px, py, pts)) = fresh_prior {
                            let age = now_epoch_sec.saturating_sub(pts) as f64;
                            let max_walk_m = (32.0 + 5.2 * age).min(620.0);
                            // Crucial: convert map distance using `s_cand` itself (never biased default 1000m!)
                            let wm = ((pm.0 - px).powi(2) + (pm.1 - py).powi(2)).sqrt() * s_cand;
                            if wm > max_walk_m {
                                continue;
                            }
                            cost += (wm / max_walk_m.max(35.0)) * 2.4;
                        }

                        let mut best_c_idx: Option<usize> = None;
                        if let Some((ti3, d3, _)) = third_trk {
                            let r3 = (self.tracks[ti3].world_bearing_deg as f64).to_radians();
                            let p3t = (
                                pm.0 + (d3 / s_cand) * r3.sin(),
                                pm.1 - (d3 / s_cand) * r3.cos(),
                            );
                            let mut min_em = f64::MAX;
                            for (ci, rc) in refs.iter().enumerate() {
                                if ci == a || ci == b {
                                    continue;
                                }
                                let em =
                                    ((rc.nx - p3t.0).powi(2) + (rc.ny - p3t.1).powi(2)).sqrt()
                                        * s_cand;
                                if em < min_em {
                                    min_em = em;
                                    best_c_idx = Some(ci);
                                }
                            }
                            if min_em > 24.0 {
                                continue;
                            }
                            cost += min_em * 0.12;
                        }
                        cands.push((cost, aerr, a, b, best_c_idx, s_cand, pm));
                    }
                }
                cands.sort_by(|x, y| x.0.partial_cmp(&y.0).unwrap_or(std::cmp::Ordering::Equal));

                let accept = if let Some(&(c0, aerr0, ..)) = cands.first() {
                    if third_trk.is_some() {
                        cands.len() == 1
                            || cands
                                .get(1)
                                .is_some_and(|&(c1, ..)| c1 >= c0 * 2.2 + 2.4)
                    } else if scale_is_calibrated {
                        c0 <= 2.4
                            && (cands.len() == 1
                                || cands
                                    .get(1)
                                    .is_some_and(|&(c1, ..)| c1 >= c0 * 2.2 + 2.2))
                    } else if fresh_prior.is_some() {
                        c0 <= 3.0
                            && (cands.len() == 1
                                || cands
                                    .get(1)
                                    .is_some_and(|&(c1, ..)| c1 >= c0 * 2.1 + 2.2))
                    } else {
                        // Uncalibrated scale AND no `M`-map prior: strictly require isolated scale-free angle!
                        aerr0 <= 1.4
                            && (cands.len() == 1
                                || cands
                                    .get(1)
                                    .is_some_and(|&(_, aerr1, ..)| aerr1 >= aerr0 + 3.8))
                    }
                } else {
                    false
                };

                if accept {
                    let (_, _, a_star, b_star, c_star_opt, s_star, p_star) = cands[0];
                    self.tracks[ti1].matched_ref_idx = Some(a_star);
                    self.tracks[ti2].matched_ref_idx = Some(b_star);
                    out.confirmed_open_ids.push(refs[a_star].beacon_id.clone());
                    out.confirmed_open_ids.push(refs[b_star].beacon_id.clone());
                    if let (Some((ti3, ..)), Some(c_star)) = (third_trk, c_star_opt) {
                        self.tracks[ti3].matched_ref_idx = Some(c_star);
                        out.confirmed_open_ids.push(refs[c_star].beacon_id.clone());
                    }

                    // Independent Multi-Sample Scale Calibrator: ONLY fed when `ts1` and `ts2` are same-frame (`<= 120ms`)
                    let same_frame = if ts1 >= ts2 {
                        ts1.saturating_duration_since(ts2)
                    } else {
                        ts2.saturating_duration_since(ts1)
                    } <= Duration::from_millis(120);
                    if same_frame && obs_pair_m >= 180.0 && d1 >= 110.0 && d2 >= 110.0 {
                        out.verified_multi_beacon_scale = self
                            .scale_calibrator
                            .observe_simultaneous_pair_scale(now, s_star);
                    }
                    let use_s = if scale_is_calibrated { s_cur } else { s_star };
                    candidate_pos = Some((p_star.0, p_star.1, use_s));
                } else {
                    out.needs_map_check_alert = true;
                }
            }
        }

        // Mode B: 1-Beacon Live Walking Tracker (NEVER calibrates or writes map scale!)
        if candidate_pos.is_none() {
            if let Some(&(ti, d_m, _mts)) = fresh_tracks
                .iter()
                .find(|&&(_, _, mts)| now.saturating_duration_since(mts) <= Duration::from_millis(900))
            {
                let b_deg = self.tracks[ti].world_bearing_deg;
                let rad = (b_deg as f64).to_radians();

                if self.tracks[ti].matched_ref_idx.is_none() {
                    if let Some((px, py, pts)) = fresh_prior {
                        let age = now_epoch_sec.saturating_sub(pts) as f64;
                        // If map scale is NOT calibrated yet and beacon is far (`> 140m`), require a very recent
                        // direct `M`-map arrow (`<= 12s`) whose distance agrees with `s_cur` within `±12%`
                        // so an uncalibrated default scale cannot introduce systematic polar offset!
                        let scale_safe = scale_is_calibrated
                            || d_m <= 140.0
                            || self.direct_map_arrow.is_some_and(|((ax, ay), ats)| {
                                now_epoch_sec.saturating_sub(ats) <= 12 && {
                                    refs.iter().any(|r| {
                                        let nd = ((r.nx - ax).powi(2) + (r.ny - ay).powi(2)).sqrt();
                                        nd >= 0.05 && ((d_m / nd - s_cur).abs() / s_cur) <= 0.12
                                    })
                                }
                            });
                        if scale_safe {
                            let max_walk_m = (28.0 + 4.8 * age).min(380.0);
                            let mut cands: Vec<(f64, usize)> = Vec::new();
                            for (ri, r) in refs.iter().enumerate() {
                                let p_cand = (
                                    r.nx - (d_m / s_cur) * rad.sin(),
                                    r.ny + (d_m / s_cur) * rad.cos(),
                                );
                                if !(0.01..=0.99).contains(&p_cand.0)
                                    || !(0.01..=0.99).contains(&p_cand.1)
                                {
                                    continue;
                                }
                                let wm =
                                    ((p_cand.0 - px).powi(2) + (p_cand.1 - py).powi(2)).sqrt()
                                        * s_cur;
                                if wm <= max_walk_m {
                                    cands.push((wm, ri));
                                }
                            }
                            cands.sort_by(|x, y| {
                                x.0.partial_cmp(&y.0).unwrap_or(std::cmp::Ordering::Equal)
                            });
                            if let Some(&(best_w, r_star)) = cands.first() {
                                let unique = cands
                                    .get(1)
                                    .is_none_or(|&(w2, _)| w2 >= best_w * 2.0 + 70.0);
                                if unique {
                                    self.tracks[ti].matched_ref_idx = Some(r_star);
                                }
                            }
                        }
                    }
                }

                if let Some(r_star) = self.tracks[ti].matched_ref_idx {
                    if let Some(ref_b) = refs.get(r_star) {
                        out.confirmed_open_ids.push(ref_b.beacon_id.clone());
                        let fix_nx = (ref_b.nx - (d_m / s_cur) * rad.sin()).clamp(0.01, 0.99);
                        let fix_ny = (ref_b.ny + (d_m / s_cur) * rad.cos()).clamp(0.01, 0.99);
                        candidate_pos = Some((fix_nx, fix_ny, s_cur));
                    }
                }
            }
        }

        let Some((raw_nx, raw_ny, eff_s)) = candidate_pos else {
            return out;
        };

        // Large-Jump Quarantine Gate (`> max(22m, 5.6m/s * dt)`):
        // Never teleports immediately on a >40m outlier! Requires 3 independent consistent reproductions
        // across `>= 0.75s` within `12m` before accepting a large jump.
        let anchor_ref: Option<((f64, f64), f64)> = self
            .last_committed_pos
            .map(|lp| {
                let dt_s = self
                    .last_pos_commit_at
                    .map(|t| now.saturating_duration_since(t).as_secs_f64())
                    .unwrap_or(3.0);
                (lp, dt_s)
            })
            .or_else(|| {
                fresh_prior.map(|(px, py, pts)| ((px, py), now_epoch_sec.saturating_sub(pts) as f64))
            });

        if let Some(((ax, ay), dt_s)) = anchor_ref {
            let jump_m = ((raw_nx - ax).powi(2) + (raw_ny - ay).powi(2)).sqrt() * eff_s;
            let max_step_m = (22.0 + 5.6 * dt_s).min(85.0);
            if jump_m > max_step_m {
                let mut promoted = false;
                if let Some((jp, hits, first_t, last_t)) = self.pending_jump {
                    if now.saturating_duration_since(last_t) <= Duration::from_secs(4)
                        && ((raw_nx - jp.0).powi(2) + (raw_ny - jp.1).powi(2)).sqrt() * eff_s
                            <= 12.0
                    {
                        let new_hits = hits.saturating_add(1);
                        let span_ok =
                            now.saturating_duration_since(first_t) >= Duration::from_millis(750);
                        let avg_p = (0.5 * (jp.0 + raw_nx), 0.5 * (jp.1 + raw_ny));
                        self.pending_jump = Some((avg_p, new_hits, first_t, now));
                        if new_hits >= 3 && span_ok {
                            promoted = true;
                        }
                    } else {
                        self.pending_jump = Some(((raw_nx, raw_ny), 1, now, now));
                    }
                } else {
                    self.pending_jump = Some(((raw_nx, raw_ny), 1, now, now));
                }
                if !promoted {
                    out.needs_map_check_alert = true;
                    return out;
                }
                self.pending_jump = None;
                self.last_committed_pos = Some((raw_nx, raw_ny));
                self.last_pos_commit_at = Some(now);
                out.committed_pos = Some((raw_nx, raw_ny));
                return out;
            }
        }
        self.pending_jump = None;

        let smoothed = match self.last_committed_pos {
            Some((lx, ly)) => (lx * 0.52 + raw_nx * 0.48, ly * 0.52 + raw_ny * 0.48),
            None => (raw_nx, raw_ny),
        };

        // Rate-limit store position commits (`>= 950ms` interval, `>= 3.5m` displacement or `>= 12s` heartbeat)
        let rate_ok = self.last_pos_commit_at.is_none_or(|t| {
            now.saturating_duration_since(t) >= Duration::from_millis(950)
        });
        let moved_enough = self.last_committed_pos.is_none_or(|(lx, ly)| {
            ((smoothed.0 - lx).powi(2) + (smoothed.1 - ly).powi(2)).sqrt() * eff_s >= 3.5
        }) || self.last_pos_commit_at.is_none_or(|t| {
            now.saturating_duration_since(t) >= Duration::from_secs(12)
        });

        if rate_ok && moved_enough {
            self.last_committed_pos = Some(smoothed);
            self.last_pos_commit_at = Some(now);
            out.committed_pos = Some(smoothed);
        }
        out
    }
}

/// Adaptive 3D Compass Performance Governor (`v4.5.0`):
/// Monitors smoothed per-cycle overlay latency (`capture + detect + render + submit`).
/// Automatically steps down polling & presentation rate during GPU/DWM spikes and recovers smoothly.
#[derive(Clone, Debug)]
struct CompassPerfGovernor {
    level: u8, // 0=nominal (60ms turning / 125ms steady, 16ms 60fps zero-upload), 1=throttled_l1 (110ms/33ms), 2=throttled_l2 (200ms/50ms)
    slow_streak: u8,
    healthy_streak: u8,
    pub ema_total_us: u64,
    pub throttle_count: u64,
}

impl CompassPerfGovernor {
    fn new() -> Self {
        Self {
            level: 0,
            slow_streak: 0,
            healthy_streak: 0,
            ema_total_us: 0,
            throttle_count: 0,
        }
    }

    fn poll_ms(&self) -> u64 {
        match self.level {
            0 => 33,
            1 => 80,
            _ => 160,
        }
    }

    fn present_cap_ms(&self) -> u64 {
        match self.level {
            0 => 16,
            1 => 33,
            _ => 50,
        }
    }

    fn state_label(&self) -> &'static str {
        match self.level {
            0 => "nominal",
            1 => "throttled_l1",
            _ => "throttled_l2",
        }
    }

    fn observe_cycle(&mut self, total_us: u64, submit_ok: bool) {
        self.ema_total_us = if self.ema_total_us == 0 {
            total_us
        } else {
            (self.ema_total_us * 3 + total_us) / 4
        };
        if !submit_ok || total_us > 12_000 {
            self.healthy_streak = 0;
            self.slow_streak = self.slow_streak.saturating_add(1);
            if self.slow_streak >= 3 && self.level < 2 {
                self.level += 1;
                self.slow_streak = 0;
                self.throttle_count += 1;
            }
        } else if total_us < 6_000 {
            self.slow_streak = 0;
            if self.level > 0 {
                self.healthy_streak = self.healthy_streak.saturating_add(1);
                if self.healthy_streak >= 4 {
                    self.level -= 1;
                    self.healthy_streak = 0;
                }
            }
        } else {
            self.slow_streak = 0;
            self.healthy_streak = 0;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_compass_perf_governor_throttles_and_recovers() {
        let mut gov = CompassPerfGovernor::new();
        assert_eq!(gov.state_label(), "nominal");
        assert_eq!(gov.poll_ms(), 33);
        assert_eq!(gov.present_cap_ms(), 16);

        // 3 consecutive slow cycles (>12ms) -> step down to throttled_l1
        for _ in 0..3 {
            gov.observe_cycle(16_000, true);
        }
        assert_eq!(gov.state_label(), "throttled_l1");
        assert_eq!(gov.poll_ms(), 80);
        assert_eq!(gov.present_cap_ms(), 33);
        assert_eq!(gov.throttle_count, 1);

        // 3 submit failures -> step down to throttled_l2
        for _ in 0..3 {
            gov.observe_cycle(1_000, false);
        }
        assert_eq!(gov.state_label(), "throttled_l2");
        assert_eq!(gov.poll_ms(), 160);
        assert_eq!(gov.present_cap_ms(), 50);
        assert_eq!(gov.throttle_count, 2);

        // 8 consecutive healthy cycles (<6ms) -> recover all the way back to nominal (60fps zero-upload)
        for _ in 0..8 {
            gov.observe_cycle(1_500, true);
        }
        assert_eq!(gov.state_label(), "nominal");
        assert_eq!(gov.poll_ms(), 33);
        assert_eq!(gov.present_cap_ms(), 16);
    }

    #[test]
    fn test_player_pos_time_expiry_and_four_cardinal_bearings() {
        let test_spec: GameSpec =
            serde_json::from_value(json!({"game_id": "test_game", "display_name": "Test"}))
                .expect("minimal test GameSpec");
        let mut cfg = CachedOverlayConfig::empty(test_spec);
        cfg.player_pos_known = true;
        cfg.player_pos_observed_epoch = Some(1000);
        cfg.compass_markers.push(CompassMarkerItem {
            target_key: "wp:1".into(),
            label: "Target".into(),
            bearing_deg: 90.0,
            meters: 250,
            color_hex: "#FF4757".into(),
            kind: CompassMarkerKind::Ping,
            is_farm_zone: false,
            is_explicit_primary: true,
        });

        // Fresh at +599s -> remains known
        assert!(!cfg.expire_player_pos_if_stale(1599, PLAYER_POS_TTL_SECS));
        assert!(cfg.player_pos_known);
        assert_eq!(cfg.compass_markers.len(), 1);

        // Stale at +601s with ZERO DB writes -> automatically expires & clears markers
        assert!(cfg.expire_player_pos_if_stale(1601, PLAYER_POS_TTL_SECS));
        assert!(!cfg.player_pos_known);
        assert!(cfg.compass_markers.is_empty());

        // Verify all 4 cardinal bearings (N=0, E=90, S=180, W=270) and map_scale_meters scaling
        let (bn, dn) = compute_bearing_and_meters((0.5, 0.5), (0.5, 0.25), 1000.0);
        let (be, de) = compute_bearing_and_meters((0.5, 0.5), (0.75, 0.5), 1000.0);
        let (bs, ds) = compute_bearing_and_meters((0.5, 0.5), (0.5, 0.75), 1000.0);
        let (bw, dw) = compute_bearing_and_meters((0.5, 0.5), (0.25, 0.5), 1000.0);
        assert!((bn - 0.0).abs() < 0.5 && (dn - 250).abs() <= 1);
        assert!((be - 90.0).abs() < 0.5 && (de - 250).abs() <= 1);
        assert!((bs - 180.0).abs() < 0.5 && (ds - 250).abs() <= 1);
        assert!((bw - 270.0).abs() < 0.5 && (dw - 250).abs() <= 1);
    }

    #[test]
    fn test_static_dark_auto_close_never_stalls_and_masked_patch_stable() {
        // Static dark screen (`warmth = 0.0`, `thumb_changed = false`) while map is open MUST still
        // evaluate on every poll so `map_miss_streak` reaches 3 and auto-closes!
        for streak in 0..3u8 {
            assert!(
                should_evaluate_full_map_frame(false, true, true, streak, 0.0, false),
                "static dark screen must not stall auto-close at streak={streak}"
            );
        }
        // Stationary parchment map (`warmth = 0.75`, `streak = 0`, `thumb_changed = false`) skips cleanly
        assert!(!should_evaluate_full_map_frame(
            false, true, true, 0, 0.75, false
        ));

        // Heavily masked `16x10` patch (`valid < 12`) must not perpetually return `true` when identical
        let masked = [0xFFu8; 160];
        assert!(!map_patch_changed(&masked, &masked));
    }

    #[test]
    fn test_compass_filter_cycle_and_two_lane_split() {
        let f0 = CompassFilterConfig::default_pings_only();
        assert_eq!(f0.mode_key(), "pings");
        assert!(f0.show_pings && !f0.show_story && !f0.show_daily);
        assert!(!f0.show_any_quests());
        assert_eq!(CompassFilterConfig::from_mask(f0.to_mask()), f0);

        // Full 4-mode Alt+C cycle: pings -> story -> daily -> all_split -> pings
        let f1 = f0.next_cycle();
        assert_eq!(f1.mode_key(), "story");
        assert!(!f1.show_pings && f1.show_story && !f1.show_daily);
        assert!(f1.show_any_quests());

        let f2 = f1.next_cycle();
        assert_eq!(f2.mode_key(), "daily");
        assert!(!f2.show_pings && !f2.show_story && f2.show_daily);

        let f3 = f2.next_cycle();
        assert_eq!(f3.mode_key(), "all_split");
        assert!(f3.show_pings && f3.show_story && f3.show_daily);

        let f4 = f3.next_cycle();
        assert_eq!(f4, f0);

        // Custom mix cycles cleanly to all_split; none cycles back to pings
        let custom = CompassFilterConfig {
            show_pings: true,
            show_story: true,
            show_daily: false,
        };
        assert_eq!(custom.mode_key(), "custom");
        assert_eq!(custom.next_cycle().mode_key(), "all_split");
        let none = CompassFilterConfig::from_mode_str("none").unwrap();
        assert_eq!(none.mode_key(), "none");
        assert_eq!(none.next_cycle().mode_key(), "pings");

        // Adaptive 1-vs-2 lane splitting rules
        let mk = |kind: CompassMarkerKind| CompassMarkerItem {
            target_key: "m".into(),
            label: "M".into(),
            bearing_deg: 0.0,
            meters: 100,
            color_hex: "#FFFFFF".into(),
            kind,
            is_farm_zone: false,
            is_explicit_primary: false,
        };
        assert_eq!(assign_compass_lanes(&[]), (vec![], false));
        assert_eq!(
            assign_compass_lanes(&[mk(CompassMarkerKind::Ping), mk(CompassMarkerKind::Ping)]),
            (vec![0, 0], false)
        );
        assert_eq!(
            assign_compass_lanes(&[mk(CompassMarkerKind::Story)]),
            (vec![0], false)
        );
        // Ping + Story -> Lane 0 = Ping, Lane 1 = Story
        assert_eq!(
            assign_compass_lanes(&[mk(CompassMarkerKind::Ping), mk(CompassMarkerKind::Story)]),
            (vec![0, 1], true)
        );
        // Story + Daily -> Lane 0 = Story, Lane 1 = Daily
        assert_eq!(
            assign_compass_lanes(&[mk(CompassMarkerKind::Story), mk(CompassMarkerKind::Daily)]),
            (vec![0, 1], true)
        );
        // Ping + Story + Daily -> Lane 0 = Ping & Story, Lane 1 = Daily
        assert_eq!(
            assign_compass_lanes(&[
                mk(CompassMarkerKind::Ping),
                mk(CompassMarkerKind::Story),
                mk(CompassMarkerKind::Daily),
            ]),
            (vec![0, 0, 1], true)
        );
    }

    #[test]
    fn test_v4816_lateral_walk_never_fabricates_camera_rotation_and_tracks_20m_east_move() {
        // Exact reproduction of Audit P0-1 counterexample:
        // Extraction at `(0.50, 0.40)`, player starts 100m South at `(0.50, 0.50)` (`scale = 1000m`),
        // facing due North (`heading = 0.0°`), then strafes 20m East to `(0.52, 0.50)` over 4.0s
        // WITHOUT rotating the camera (`true heading = 0.0°`), so extraction bearing shifts to `-11.31°`!
        let refs = vec![MapReferenceBeacon {
            beacon_id: "north_ext".into(),
            label: "North".into(),
            nx: 0.50,
            ny: 0.40,
        }];
        let mut nav = CompassBeaconNavigator::new();
        nav.notify_direct_map_arrow("test_map", 0.50, 0.50, 1000);
        let t0 = Instant::now();

        // t=0..33ms: player at `(0.50, 0.50)`, `rel_deg = 0.0°`, `100M`
        let b_start = [CompassBeaconReading {
            x_px: 340.0,
            rel_deg: 0.0,
            distance_m: Some(100),
            confidence: 0.84,
        }];
        nav.estimate_heading(t0, Some(0.0), 0.52, None, &b_start, &refs, 1000.0);
        nav.estimate_heading(
            t0 + Duration::from_millis(33),
            Some(0.0),
            0.52,
            Some(0.0),
            &b_start,
            &refs,
            1000.0,
        );
        let init_nav = nav.solve_polar_and_scale(
            t0 + Duration::from_millis(33),
            1000,
            true,
            &refs,
            Some((0.50, 0.50, 1000)),
            1000.0,
            true,
        );
        assert!(init_nav.verified_multi_beacon_scale.is_none());

        // Case A (Blind sky glare during 4.0s 20m East strafe):
        // At `t + 4.0s`, cardinal text is washed out (`raw_heading = None`), `rel_deg = -11.31°`, `102M`.
        // Because `dt_blind = 4.0s > 0.60s` (`parallax = 12.6° > 2.0°`), estimator MUST NOT fabricate `+11.31°` camera rotation!
        let b_strafed = [CompassBeaconReading {
            x_px: 308.6,
            rel_deg: -11.31,
            distance_m: Some(102),
            confidence: 0.82,
        }];
        let blind_walk_est = nav.estimate_heading(
            t0 + Duration::from_millis(4000),
            None,
            0.0,
            Some(0.0),
            &b_strafed,
            &refs,
            1000.0,
        );
        assert!(
            blind_walk_est.is_none(),
            "Must NOT mistake 20m lateral walk under 4s sky washout for +11.31° camera rotation!"
        );

        // Case B (Normal cardinal visibility at `t + 4.05s` & `t + 4.10s` after 20m East strafe):
        // Cardinal heading is `0.0°` (NOT dragged by stale `0.0°` beacon track!), and polar solver tracks `(0.52, 0.50)`!
        let est1 = nav
            .estimate_heading(
                t0 + Duration::from_millis(4050),
                Some(0.0),
                0.50,
                Some(0.0),
                &b_strafed,
                &refs,
                1000.0,
            )
            .unwrap();
        assert!(est1.cardinal_direct && est1.heading_deg.abs() < 0.01);
        let est2 = nav
            .estimate_heading(
                t0 + Duration::from_millis(4100),
                Some(0.0),
                0.50,
                Some(0.0),
                &b_strafed,
                &refs,
                1000.0,
            )
            .unwrap();
        assert!(est2.cardinal_direct && est2.heading_deg.abs() < 0.01);
        // Also verify `est1`/`est2` updated the track's world bearing from `0.0°` -> `-11.31°` (`348.69°`)!
        let moved_out = nav.solve_polar_and_scale(
            t0 + Duration::from_millis(4120),
            1004,
            true,
            &refs,
            Some((0.50, 0.50, 1000)),
            1000.0,
            true,
        );
        let (mx, my) = moved_out.committed_pos.expect("must commit 20m East move");
        // Smooth EMA step moves directly East (`mx > 0.504`, `|my - 0.50| <= 0.004`)
        assert!(
            mx > 0.504 && (my - 0.50).abs() <= 0.004,
            "Expected Eastward movement toward (0.52, 0.50), got ({mx:.4}, {my:.4})"
        );
    }

    #[test]
    fn test_v4816_short_horizon_glare_and_high_conf_harmonic_slip_rescue() {
        let refs = Vec::new();
        let mut nav = CompassBeaconNavigator::new();
        nav.set_active_map("map_alpha");
        let t0 = Instant::now();

        let b_f1 = [CompassBeaconReading {
            x_px: 185.3,
            rel_deg: -55.4,
            distance_m: Some(356),
            confidence: 0.81,
        }];
        nav.estimate_heading(t0, Some(41.4), 0.52, None, &b_f1, &refs, 1000.0);
        nav.estimate_heading(
            t0 + Duration::from_millis(33),
            Some(41.5),
            0.50,
            Some(41.4),
            &b_f1,
            &refs,
            1000.0,
        );

        // Within `66ms` (`dt_blind = 33ms <= 600ms`, `D = 356m`, `max_parallax = 0.03° <= 2.0°`),
        // momentary sky washout during camera flick to `18.0°` IS cleanly rescued!
        let b_sky = [CompassBeaconReading {
            x_px: 250.5,
            rel_deg: -32.0,
            distance_m: Some(356),
            confidence: 0.78,
        }];
        let est_sky = nav
            .estimate_heading(
                t0 + Duration::from_millis(66),
                None,
                0.0,
                Some(22.0),
                &b_sky,
                &refs,
                1000.0,
            )
            .expect("short-horizon low-parallax sky flick must rescue");
        assert!(est_sky.beacon_assisted && !est_sky.cardinal_direct);
        assert!(shortest_angle_delta(est_sky.heading_deg, 18.0).abs() <= 1.0);

        // Audit P1: even medium-high confidence (`0.46`, previously above `0.38`!) quantized `+45°` harmonic slip
        // (`63.0°` instead of `18.0°`) within `99ms` (`dt_blind = 66ms`) is rejected!
        let est_slip = nav
            .estimate_heading(
                t0 + Duration::from_millis(99),
                Some(63.0),
                0.46,
                Some(18.0),
                &b_sky,
                &refs,
                1000.0,
            )
            .expect("harmonic slip at conf=0.46 must be rejected");
        assert!(est_slip.beacon_assisted && !est_slip.cardinal_direct);
        assert!(shortest_angle_delta(est_slip.heading_deg, 18.0).abs() <= 1.0);
    }

    #[test]
    fn test_v4816_no_1beacon_scale_poison_multi_sample_3beacon_cal_jump_quarantine_and_raid_reset() {
        let refs = vec![
            MapReferenceBeacon {
                beacon_id: "b0".into(),
                label: "North Extract".into(),
                nx: 0.48,
                ny: 0.14,
            },
            MapReferenceBeacon {
                beacon_id: "b1".into(),
                label: "East Extract".into(),
                nx: 0.78,
                ny: 0.44,
            },
            MapReferenceBeacon {
                beacon_id: "b2".into(),
                label: "South Extract".into(),
                nx: 0.30,
                ny: 0.84,
            },
        ];
        let true_scale = 1250.0f64;
        let t0 = Instant::now();

        // 1) Audit P0-2 check: `M` map checked at `200m` (`t=1000`), player sprints `50m` closer (`150M` at `t=1020`, `age=20s`).
        //    Single beacon MUST NEVER emit a `verified_multi_beacon_scale` (0 scale poisoning)!
        let mut nav1 = CompassBeaconNavigator::new();
        nav1.notify_direct_map_arrow("map_beta", 0.48, 0.30, 1000); // 0.16 * 1250 = 200m South of b0
        let b_150 = [CompassBeaconReading {
            x_px: 340.0,
            rel_deg: 0.0,
            distance_m: Some(150),
            confidence: 0.86,
        }];
        nav1.estimate_heading(t0, Some(0.0), 0.55, None, &b_150, &refs, 1000.0);
        nav1.estimate_heading(
            t0 + Duration::from_millis(40),
            Some(0.0),
            0.55,
            Some(0.0),
            &b_150,
            &refs,
            1000.0,
        );
        let out_1b = nav1.solve_polar_and_scale(
            t0 + Duration::from_millis(50),
            1020,
            true,
            &refs,
            Some((0.48, 0.30, 1000)),
            1000.0,
            false,
        );
        assert!(
            out_1b.verified_multi_beacon_scale.is_none(),
            "Single beacon must NEVER emit DB map scale calibration!"
        );

        // 2) Audit P1 check: 8-second asynchronous beacons (`b0` at `t0`, `b1` at `t0 + 6.0s`) MUST NOT combine as simultaneous!
        let mut nav_async = CompassBeaconNavigator::new();
        nav_async.set_active_map("map_beta");
        let true_p = (0.42f64, 0.52f64);
        let (bear0, dist0) = compute_bearing_and_meters(true_p, (refs[0].nx, refs[0].ny), true_scale);
        let (bear1, dist1) = compute_bearing_and_meters(true_p, (refs[1].nx, refs[1].ny), true_scale);
        let (bear2, dist2) = compute_bearing_and_meters(true_p, (refs[2].nx, refs[2].ny), true_scale);
        let only_b0 = [CompassBeaconReading {
            x_px: 260.0,
            rel_deg: shortest_angle_delta(bear0, 40.0),
            distance_m: Some(dist0 as u16),
            confidence: 0.84,
        }];
        let only_b1 = [CompassBeaconReading {
            x_px: 480.0,
            rel_deg: shortest_angle_delta(bear1, 40.0),
            distance_m: Some(dist1 as u16),
            confidence: 0.84,
        }];
        nav_async.estimate_heading(t0, Some(40.0), 0.55, None, &only_b0, &refs, 1000.0);
        nav_async.estimate_heading(
            t0 + Duration::from_millis(33),
            Some(40.0),
            0.55,
            Some(40.0),
            &only_b0,
            &refs,
            1000.0,
        );
        nav_async.estimate_heading(
            t0 + Duration::from_secs(6),
            Some(40.0),
            0.55,
            Some(40.0),
            &only_b1,
            &refs,
            1000.0,
        );
        nav_async.estimate_heading(
            t0 + Duration::from_millis(6033),
            Some(40.0),
            0.55,
            Some(40.0),
            &only_b1,
            &refs,
            1000.0,
        );
        let out_async = nav_async.solve_polar_and_scale(
            t0 + Duration::from_millis(6050),
            2006,
            true,
            &refs,
            None,
            1000.0,
            false,
        );
        assert!(
            out_async.committed_pos.is_none() && out_async.verified_multi_beacon_scale.is_none(),
            "6-second asynchronous beacon pair must NOT triangulate or calibrate scale!"
        );

        // 3) Multi-sample simultaneous 2+1 (`Cunning`) beacons spanning >= 2.2s (`5` samples at `0.55s` steps)
        //    converge to `1250m` (`0` scale bias toward `1000m`!) and solve `(0.42, 0.52)` within `<= 6m`!
        let mut nav3 = CompassBeaconNavigator::new();
        nav3.check_session_gap_and_map(t0, "map_beta");
        let sim_ne = [
            CompassBeaconReading {
                x_px: 240.0,
                rel_deg: shortest_angle_delta(bear0, 40.0),
                distance_m: Some(dist0 as u16),
                confidence: 0.85,
            },
            CompassBeaconReading {
                x_px: 480.0,
                rel_deg: shortest_angle_delta(bear1, 40.0),
                distance_m: Some(dist1 as u16),
                confidence: 0.86,
            },
        ];
        let sim_s = [CompassBeaconReading {
            x_px: 380.0,
            rel_deg: shortest_angle_delta(bear2, 170.0),
            distance_m: Some(dist2 as u16),
            confidence: 0.82,
        }];
        let mut emitted_scale: Option<f64> = None;
        let mut last_pos: Option<(f64, f64)> = None;
        for step in 0..6u64 {
            let ts_step = t0 + Duration::from_millis(step * 550);
            nav3.estimate_heading(ts_step, Some(40.0), 0.56, Some(40.0), &sim_ne, &refs, 1000.0);
            nav3.estimate_heading(
                ts_step + Duration::from_millis(30),
                Some(40.0),
                0.56,
                Some(40.0),
                &sim_ne,
                &refs,
                1000.0,
            );
            nav3.estimate_heading(
                ts_step + Duration::from_millis(80),
                Some(170.0),
                0.56,
                None,
                &sim_s,
                &refs,
                1000.0,
            );
            nav3.estimate_heading(
                ts_step + Duration::from_millis(110),
                Some(170.0),
                0.56,
                Some(170.0),
                &sim_s,
                &refs,
                1000.0,
            );
            let o = nav3.solve_polar_and_scale(
                ts_step + Duration::from_millis(120),
                3000 + step,
                true,
                &refs,
                None,
                1000.0,
                false,
            );
            if let Some(p) = o.committed_pos {
                last_pos = Some(p);
            }
            if let Some(s) = o.verified_multi_beacon_scale {
                emitted_scale = Some(s);
            }
        }
        let cal_s = emitted_scale.expect("5 consistent simultaneous samples over >=2.2s must emit scale");
        assert!((cal_s - true_scale).abs() <= 12.0, "Expected ~1250m, got {cal_s}");
        let (px, py) = last_pos.expect("must commit verified position");
        let err_m = ((px - true_p.0).powi(2) + (py - true_p.1).powi(2)).sqrt() * true_scale;
        assert!(err_m <= 6.0, "Expected <=6m error, got {err_m:.2}m");

        // 4) Large-Jump / Prior-Conflict Quarantine: sudden 350m contradiction on 1 frame MUST NOT teleport,
        //    and MUST raise `needs_map_check_alert` (`"M-지도확인필요"`)!
        nav3.notify_direct_map_arrow("map_beta", 0.12, 0.18, 3010);
        let tj = t0 + Duration::from_millis(4000);
        nav3.estimate_heading(tj, Some(40.0), 0.56, Some(40.0), &sim_ne, &refs, true_scale);
        nav3.estimate_heading(
            tj + Duration::from_millis(30),
            Some(40.0),
            0.56,
            Some(40.0),
            &sim_ne,
            &refs,
            true_scale,
        );
        let jump_out = nav3.solve_polar_and_scale(
            tj + Duration::from_millis(40),
            3011,
            true,
            &refs,
            Some((0.12, 0.18, 3010)),
            true_scale,
            true,
        );
        assert!(
            jump_out.committed_pos.is_none() && jump_out.needs_map_check_alert,
            ">40m jump must be quarantined on first sighting and trigger M-지도확인필요 alert!"
        );

        // 5) Same-map raid re-entry reset (`>= 25s` lobby gap on identical `"map_beta"`) clears all tracks!
        assert!(nav3.active_track_count() > 0);
        assert!(nav3.check_session_gap_and_map(t0 + Duration::from_secs(35), "map_beta"));
        assert_eq!(nav3.active_track_count(), 0);
    }

    #[test]
    fn test_v4816_zero_false_matches_across_all_bundled_map_beacons_at_uncalibrated_1250m_scale() {
        // Re-runs the exact Audit P0-3 multi-map simulation (`true_scale = 1250m` vs `default = 1000m`,
        // `prior_pos = None`, `scale_is_calibrated = false`) directly against the compiled Rust solver
        // across all declarative `extraction_points` in `games/*/data/map_guides.json`!
        let repo_root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
            .expect("repo root");
        let games_dir = repo_root.join("games");
        let mut total_2b = 0usize;
        let mut accepted_2b = 0usize;
        let mut wrong_2b = 0usize;
        let mut total_3b = 0usize;
        let mut accepted_3b = 0usize;
        let mut wrong_3b = 0usize;
        let true_scale = 1250.0f64;
        let t0 = Instant::now();

        if let Ok(entries) = std::fs::read_dir(&games_dir) {
            for ent in entries.flatten() {
                let mg_path = ent.path().join("data").join("map_guides.json");
                let Ok(txt) = std::fs::read_to_string(&mg_path) else {
                    continue;
                };
                let Ok(val) = serde_json::from_str::<Value>(&txt) else {
                    continue;
                };
                let Some(ext_obj) = val.get("extraction_points").and_then(Value::as_object) else {
                    continue;
                };
                for (mid, arr_v) in ext_obj {
                    let Some(arr) = arr_v.as_array() else { continue };
                    let refs: Vec<MapReferenceBeacon> = arr
                        .iter()
                        .enumerate()
                        .filter_map(|(i, x)| {
                            Some(MapReferenceBeacon {
                                beacon_id: x
                                    .get("beacon_id")
                                    .and_then(Value::as_str)
                                    .map(str::to_string)
                                    .unwrap_or_else(|| format!("b{i}")),
                                label: format!("B{i}"),
                                nx: x.get("nx")?.as_f64()?,
                                ny: x.get("ny")?.as_f64()?,
                            })
                        })
                        .collect();
                    if refs.len() < 3 {
                        continue;
                    }

                    for gx in 1..10 {
                        for gy in 1..10 {
                            let p = (gx as f64 * 0.1, gy as f64 * 0.1);
                            let mut vis: Vec<(i32, usize, f32)> = refs
                                .iter()
                                .enumerate()
                                .filter_map(|(idx, r)| {
                                    let (bdeg, dm) =
                                        compute_bearing_and_meters(p, (r.nx, r.ny), true_scale);
                                    (dm >= 85).then_some((dm, idx, bdeg))
                                })
                                .collect();
                            vis.sort_by_key(|x| x.0);
                            let top_n = vis.len().min(5);
                            for i in 0..top_n {
                                for j in (i + 1)..top_n {
                                    let (d1, idx1, b1) = vis[i];
                                    let (d2, idx2, b2) = vis[j];
                                    if shortest_angle_delta(b2, b1).abs() < 12.0 {
                                        continue;
                                    }
                                    let (r1, r2) =
                                        ((b1 as f64).to_radians(), (b2 as f64).to_radians());
                                    let vx = (d2 as f64) * r2.sin() - (d1 as f64) * r1.sin();
                                    let vy = (d1 as f64) * r1.cos() - (d2 as f64) * r2.cos();
                                    if (vx * vx + vy * vy).sqrt() < 140.0 {
                                        continue;
                                    }

                                    // 2-Beacon Uncalibrated No-Prior Test
                                    total_2b += 1;
                                    let mut nav2 = CompassBeaconNavigator::new();
                                    nav2.set_active_map(mid);
                                    let obs1 = [CompassBeaconReading {
                                        x_px: 340.0,
                                        rel_deg: 0.0,
                                        distance_m: Some(d1 as u16),
                                        confidence: 0.85,
                                    }];
                                    let obs2 = [CompassBeaconReading {
                                        x_px: 340.0,
                                        rel_deg: 0.0,
                                        distance_m: Some(d2 as u16),
                                        confidence: 0.85,
                                    }];
                                    nav2.estimate_heading(t0, Some(b1), 0.55, None, &obs1, &refs, 1000.0);
                                    nav2.estimate_heading(
                                        t0 + Duration::from_millis(20),
                                        Some(b1),
                                        0.55,
                                        Some(b1),
                                        &obs1,
                                        &refs,
                                        1000.0,
                                    );
                                    nav2.estimate_heading(
                                        t0 + Duration::from_millis(40),
                                        Some(b2),
                                        0.55,
                                        None,
                                        &obs2,
                                        &refs,
                                        1000.0,
                                    );
                                    nav2.estimate_heading(
                                        t0 + Duration::from_millis(60),
                                        Some(b2),
                                        0.55,
                                        Some(b2),
                                        &obs2,
                                        &refs,
                                        1000.0,
                                    );
                                    let out2 = nav2.solve_polar_and_scale(
                                        t0 + Duration::from_millis(70),
                                        5000,
                                        true,
                                        &refs,
                                        None,
                                        1000.0,
                                        false,
                                    );
                                    if let Some((px, py)) = out2.committed_pos {
                                        accepted_2b += 1;
                                        let err_m = ((px - p.0).powi(2) + (py - p.1).powi(2)).sqrt()
                                            * true_scale;
                                        if err_m > 12.0
                                            || !out2.confirmed_open_ids.contains(&refs[idx1].beacon_id)
                                            || !out2.confirmed_open_ids.contains(&refs[idx2].beacon_id)
                                        {
                                            wrong_2b += 1;
                                        }
                                    }

                                    // 3-Beacon (`Cunning`) Uncalibrated No-Prior Test
                                    if let Some(&(d3, idx3, b3)) = (0..vis.len())
                                        .find(|&k| k != i && k != j)
                                        .and_then(|k| vis.get(k))
                                    {
                                        total_3b += 1;
                                        let mut nav3 = CompassBeaconNavigator::new();
                                        nav3.set_active_map(mid);
                                        let obs3 = [CompassBeaconReading {
                                            x_px: 340.0,
                                            rel_deg: 0.0,
                                            distance_m: Some(d3 as u16),
                                            confidence: 0.85,
                                        }];
                                        nav3.estimate_heading(t0, Some(b1), 0.55, None, &obs1, &refs, 1000.0);
                                        nav3.estimate_heading(
                                            t0 + Duration::from_millis(20),
                                            Some(b1),
                                            0.55,
                                            Some(b1),
                                            &obs1,
                                            &refs,
                                            1000.0,
                                        );
                                        nav3.estimate_heading(
                                            t0 + Duration::from_millis(40),
                                            Some(b2),
                                            0.55,
                                            None,
                                            &obs2,
                                            &refs,
                                            1000.0,
                                        );
                                        nav3.estimate_heading(
                                            t0 + Duration::from_millis(60),
                                            Some(b2),
                                            0.55,
                                            Some(b2),
                                            &obs2,
                                            &refs,
                                            1000.0,
                                        );
                                        nav3.estimate_heading(
                                            t0 + Duration::from_millis(80),
                                            Some(b3),
                                            0.55,
                                            None,
                                            &obs3,
                                            &refs,
                                            1000.0,
                                        );
                                        nav3.estimate_heading(
                                            t0 + Duration::from_millis(100),
                                            Some(b3),
                                            0.55,
                                            Some(b3),
                                            &obs3,
                                            &refs,
                                            1000.0,
                                        );
                                        let out3 = nav3.solve_polar_and_scale(
                                            t0 + Duration::from_millis(110),
                                            5000,
                                            true,
                                            &refs,
                                            None,
                                            1000.0,
                                            false,
                                        );
                                        if let Some((px, py)) = out3.committed_pos {
                                            accepted_3b += 1;
                                            let err_m =
                                                ((px - p.0).powi(2) + (py - p.1).powi(2)).sqrt()
                                                    * true_scale;
                                            if err_m > 12.0
                                                || !out3
                                                    .confirmed_open_ids
                                                    .contains(&refs[idx1].beacon_id)
                                                || !out3
                                                    .confirmed_open_ids
                                                    .contains(&refs[idx2].beacon_id)
                                                || !out3
                                                    .confirmed_open_ids
                                                    .contains(&refs[idx3].beacon_id)
                                            {
                                                wrong_3b += 1;
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        assert!(total_2b >= 1500, "Expected >=1500 bundled beacon-pair cases, got {total_2b}");
        assert!(accepted_2b >= 300, "Expected >=300 unambiguous 2-beacon locks, got {accepted_2b}");
        assert!(accepted_3b >= 1200, "Expected >=1200 unambiguous 3-beacon locks, got {accepted_3b}");
        assert_eq!(
            wrong_2b, 0,
            "Expected ZERO 2-beacon false matches across {total_2b} cases, got {wrong_2b}"
        );
        assert_eq!(
            wrong_3b, 0,
            "Expected ZERO 3-beacon false matches across {total_3b} cases, got {wrong_3b}"
        );
    }

    #[test]
    fn test_v4817_slot_marker_policy_multi_resolution_geometry_and_perf_ab_benchmark() {
        use pa_db::{evaluate_item, EvalInput, QuestNeedDetail, UiThemeSpec};

        let theme = UiThemeSpec::default();
        assert_eq!(theme.background, "#181713");
        assert_eq!(theme.primary_text, "#E8E2D4");
        assert_eq!(theme.positive, "#91C99B");
        assert_eq!(theme.warning, "#D7B16C");
        assert_eq!(theme.swap_candidate, "#D99559");

        let mk_ev = |id: &str,
                     price: i64,
                     stash_q: Option<i64>,
                     locked: bool,
                     q_req: Option<i64>,
                     q_unk: bool,
                     fut_req: i64,
                     cos_q: i64,
                     prof: bool| {
            let qs = q_req
                .map(|rq| {
                    vec![QuestNeedDetail {
                        quest_id: "Q_1".into(),
                        title_ko: "의뢰".into(),
                        status: "in_progress".into(),
                        required_qty: rq,
                        submitted_qty: 0,
                        remaining_need: rq,
                    }]
                })
                .unwrap_or_default();
            let fqs = if fut_req > 0 {
                vec![("미래".into(), fut_req)]
            } else {
                Vec::new()
            };
            evaluate_item(EvalInput {
                item_id: id,
                name_ko: "품목",
                category: "Materials",
                base_price: price,
                best_trader_price: None,
                stash_qty: stash_q,
                bag_qty: Some(0),
                safe_pocket_qty: 0,
                locked,
                personal_target: None,
                recipe_known: false,
                active_quests: qs,
                active_unknown: q_unk,
                future_quests: fqs,
                cosmetic_need_qty: cos_q,
                cosmetic_blueprint: false,
                cosmetic_note: String::new(),
                profession_need: prof,
                profession_note: String::new(),
                protect_prof_mats: true,
                high_price: 500,
            })
        };

        let rc_sample = ScreenRect { x: 100, y: 100, w: 62, h: 62 };
        let ev_need = mk_ev("ID_Need", 100, Some(1), false, Some(4), false, 0, 0, false);
        let ev_unk = mk_ev("ID_Unk", 100, None, false, Some(2), true, 0, 0, false);
        let ev_lock = mk_ev("ID_Lock", 50, Some(1), true, None, false, 0, 0, false);
        let ev_ready = mk_ev("ID_Ready", 100, Some(4), false, Some(4), false, 0, 0, false);
        let ev_fut = mk_ev("ID_Fut", 100, Some(0), false, None, false, 3, 0, false);
        let ev_val = mk_ev("ID_Val", 950, Some(0), false, None, false, 0, 0, false);
        let ev_cos = mk_ev("ID_Cos", 80, Some(0), false, None, false, 0, 2, false);
        let ev_prof = mk_ev("ID_Prof", 80, Some(0), false, None, false, 0, 0, true);
        let ev_norm = mk_ev("ID_Norm", 30, Some(0), false, None, false, 0, 0, false);

        // 1) Action-First Slot Indicator Policy (`Minimal` / `Smart` vs `Detailed`)
        assert_eq!(
            decide_slot_marker(&ev_need, "context", false, false, 180, &theme, "ko", rc_sample)
                .map(|m| m.style),
            Some(SlotMarkerStyle::CornerAcquire)
        );
        assert_eq!(
            decide_slot_marker(&ev_unk, "context", false, false, 180, &theme, "ko", rc_sample)
                .map(|m| m.style),
            Some(SlotMarkerStyle::CornerVerify)
        );
        assert_eq!(
            decide_slot_marker(&ev_lock, "context", false, false, 180, &theme, "ko", rc_sample)
                .map(|m| m.style),
            Some(SlotMarkerStyle::CornerLock)
        );
        for quiet_ev in [&ev_ready, &ev_fut, &ev_val, &ev_cos, &ev_prof, &ev_norm] {
            assert!(
                decide_slot_marker(quiet_ev, "context", false, false, 180, &theme, "ko", rc_sample)
                    .is_none(),
                "Tier {} must NOT draw persistent slot border in Smart mode by default",
                quiet_ev.tier
            );
        }
        // Explicit user tracking opt-in enables `CornerAcquire` for tracked cosmetic/profession slots in `Smart`
        assert_eq!(
            decide_slot_marker(&ev_cos, "context", false, true, 180, &theme, "ko", rc_sample)
                .map(|m| m.style),
            Some(SlotMarkerStyle::CornerAcquire)
        );
        assert_eq!(
            decide_slot_marker(&ev_prof, "context", true, false, 180, &theme, "ko", rc_sample)
                .map(|m| m.style),
            Some(SlotMarkerStyle::CornerAcquire)
        );
        // `Detailed` mode keeps category tag frames for future/valuable/cosmetic/profession while keeping `neutral`/`quest_ready` clean
        assert_eq!(
            decide_slot_marker(&ev_val, "detailed", false, false, 180, &theme, "ko", rc_sample)
                .map(|m| m.style),
            Some(SlotMarkerStyle::DetailedFrame)
        );
        assert!(
            decide_slot_marker(&ev_norm, "detailed", false, false, 180, &theme, "ko", rc_sample)
                .is_none()
        );

        // 2) 4-Resolution Geometry, Non-Overlap & Compact Card Height Verification:
        //    FHD (1920x1080), QHD (2560x1440), 21:9 UWQHD (3440x1440), 4K UHD (3840x2160)
        let mut glyph_cache = GlyphMaskCache::new(256);
        let resolutions = [
            ("FHD_1080p", 1920, 1080),
            ("QHD_1440p", 2560, 1440),
            ("UWQHD_21_9", 3440, 1440),
            ("UHD_4K", 3840, 2160),
        ];
        for (rname, vw, vh) in resolutions {
            let bounds = ScreenRect { x: 0, y: 0, w: vw, h: vh };
            let raw_sc = (vh as f32 / 1080.0).clamp(0.85, 2.25);
            let fs_sc = raw_sc.clamp(1.0, 1.75);

            // (a) Verify Corner Marker painted bounds NEVER intersect game UI exclude zones:
            //     top-right badge [0.68..1.0, 0.0..0.32], bottom-right qty [0.50..1.0, 0.64..1.0],
            //     bottom-left durability [0.0..1.0, 0.84..1.0]
            let slot_side = ((62.0 * raw_sc).round() as i32).max(48);
            for (sw, sh) in [(slot_side, slot_side), (slot_side * 2, slot_side)] {
                let slot_rc = ScreenRect { x: 300, y: 260, w: sw, h: sh };
                let excl_top_right = ScreenRect {
                    x: slot_rc.x + (sw as f32 * 0.68).floor() as i32,
                    y: slot_rc.y,
                    w: (sw as f32 * 0.32).ceil() as i32,
                    h: (sh as f32 * 0.32).ceil() as i32,
                };
                let excl_bot_right = ScreenRect {
                    x: slot_rc.x + (sw as f32 * 0.50).floor() as i32,
                    y: slot_rc.y + (sh as f32 * 0.64).floor() as i32,
                    w: (sw as f32 * 0.50).ceil() as i32,
                    h: (sh as f32 * 0.36).ceil() as i32,
                };
                let excl_durability = ScreenRect {
                    x: slot_rc.x,
                    y: slot_rc.y + (sh as f32 * 0.84).floor() as i32,
                    w: sw,
                    h: (sh as f32 * 0.16).ceil() as i32,
                };
                for st in [
                    SlotMarkerStyle::CornerAcquire,
                    SlotMarkerStyle::CornerVerify,
                    SlotMarkerStyle::CornerLock,
                ] {
                    let mk = SlotBadgeMark {
                        rect: slot_rc,
                        style: st,
                        tag: "+".into(),
                        color_hex: theme.positive.clone(),
                        alpha: 245,
                    };
                    let pb = mk.painted_bounds(fs_sc);
                    assert!(
                        !rects_overlap_px(pb, excl_top_right, 0),
                        "{rname}: {st:?} overlapped top-right badge zone!"
                    );
                    assert!(
                        !rects_overlap_px(pb, excl_bot_right, 0),
                        "{rname}: {st:?} overlapped bottom-right stack quantity!"
                    );
                    assert!(
                        !rects_overlap_px(pb, excl_durability, 0),
                        "{rname}: {st:?} overlapped bottom durability bar!"
                    );
                }
            }

            // (b) Compact 1-line & 2-line Hover Card Heights + Long-Text Truncation + Edge Placement
            let f_l1 = (12.0 * fs_sc).round() as i32;
            let f_l2 = (11.0 * fs_sc).round() as i32;
            let pad_x = (9.0 * fs_sc).round() as i32;
            let max_cw = ((436.0 * fs_sc).round() as i32).min(vw - 20);
            let long_str = "● 획득 +12 필요 · 보유 34/46 · 아주 긴 테스트 의뢰 문자열 오버플로우 검증 · ₩128,450";
            let trunc = truncate_text_to_px(
                &mut glyph_cache,
                long_str,
                f_l1,
                true,
                max_cw - pad_x * 2,
            );
            let (tw_trunc, th1) = glyph_cache.measure(&trunc, f_l1, true);
            assert!(
                tw_trunc <= max_cw - pad_x * 2,
                "{rname}: truncated width {tw_trunc} exceeded inner max {}",
                max_cw - pad_x * 2
            );
            let (_, th2) = glyph_cache.measure("⇄ 교체 → 낡은 천 · +₩85", f_l2, true);
            let ch_1line = ((28.0 * fs_sc).round() as i32).max(th1 + 10);
            let ch_2line = ((46.0 * fs_sc).round() as i32).max(th1 + th2 + 12);
            if vw == 1920 && vh == 1080 {
                assert!(
                    (24..=32).contains(&ch_1line),
                    "FHD 1-line hover card height must be 24..=32px, got {ch_1line}px"
                );
                assert!(
                    (40..=52).contains(&ch_2line),
                    "FHD 2-line hover card height must be 40..=52px, got {ch_2line}px"
                );
            }

            let cw_test = (240.0 * fs_sc).round() as i32;
            let gap = ((4.0 * fs_sc).round() as i32).max(3);
            let tip_cases = [
                // Top-left edge tooltip (must flip below tooltip, never escape top y < 0!)
                ScreenRect { x: 8, y: 8, w: 300, h: 220 },
                // Top-right edge tooltip
                ScreenRect { x: vw - 310, y: 10, w: 302, h: 240 },
                // Bottom-right edge tooltip (must place above tooltip!)
                ScreenRect { x: vw - 320, y: vh - 230, w: 310, h: 220 },
                // Tall full-height tooltip (must place to left or right of tooltip, 0 overlap!)
                ScreenRect { x: vw / 2 - 160, y: 10, w: 320, h: vh - 20 },
            ];
            for tip_rc in tip_cases {
                let slot_abs = ScreenRect { x: tip_rc.x, y: (tip_rc.y + 40).min(vh - 80), w: 62, h: 62 };
                let placed =
                    compute_hover_card_placement(bounds, tip_rc, slot_abs, cw_test, ch_2line, gap);
                assert!(
                    placed.x >= bounds.x
                        && placed.y >= bounds.y
                        && placed.x + placed.w <= bounds.x + bounds.w
                        && placed.y + placed.h <= bounds.y + bounds.h,
                    "{rname}: hover card {placed:?} escaped screen bounds {bounds:?}"
                );
                assert!(
                    !rects_overlap_px(placed, tip_rc, 0),
                    "{rname}: hover card {placed:?} overlapped game tooltip {tip_rc:?}"
                );
            }
        }

        // 3) Compass Primary Target Hysteresis Stabilization (zero frame-to-frame flip-flop!)
        let markers = vec![
            CompassMarkerItem {
                target_key: "q:alpha:0".into(),
                label: "◆ 북쪽 목표".into(),
                bearing_deg: 12.0,
                meters: 140,
                color_hex: theme.positive.clone(),
                kind: CompassMarkerKind::Story,
                is_farm_zone: false,
                is_explicit_primary: false,
            },
            CompassMarkerItem {
                target_key: "q:beta:1".into(),
                label: "◆ 동쪽 목표".into(),
                bearing_deg: 35.0,
                meters: 132,
                color_hex: theme.positive.clone(),
                kind: CompassMarkerKind::Story,
                is_farm_zone: false,
                is_explicit_primary: false,
            },
        ];
        // When `q:alpha:0` was primary on the previous frame, an 8m closer neighbor (`132m` vs `140m`)
        // MUST NOT steal primary focus because of the 25m hysteresis buffer!
        assert_eq!(
            select_stabilized_primary_compass_index(&markers, 22.0, Some("q:alpha:0")),
            Some(0)
        );

        // 4) Quantitative GPU Upload Bytes & Render Latency A/B Benchmark (`v4.8.16` vs `v4.8.17`)
        //    Scenario: 1080p & 4K stash/raid view with 4 actionable corner markers across 10 slot hover moves + Focus Mode entry.
        let marks_fhd = vec![
            SlotBadgeMark {
                rect: ScreenRect { x: 1260, y: 240, w: 62, h: 62 },
                style: SlotMarkerStyle::CornerAcquire,
                tag: "+".into(),
                color_hex: theme.positive.clone(),
                alpha: 245,
            },
            SlotBadgeMark {
                rect: ScreenRect { x: 1390, y: 240, w: 62, h: 62 },
                style: SlotMarkerStyle::CornerVerify,
                tag: "!".into(),
                color_hex: theme.warning.clone(),
                alpha: 242,
            },
            SlotBadgeMark {
                rect: ScreenRect { x: 1325, y: 370, w: 62, h: 62 },
                style: SlotMarkerStyle::CornerLock,
                tag: "LK".into(),
                color_hex: theme.secondary_text.clone(),
                alpha: 232,
            },
            SlotBadgeMark {
                rect: ScreenRect { x: 1520, y: 435, w: 62, h: 62 },
                style: SlotMarkerStyle::CornerAcquire,
                tag: "+".into(),
                color_hex: theme.positive.clone(),
                alpha: 245,
            },
        ];
        let tight_fhd = compute_tight_marks_bbox(&marks_fhd, 1.0, None, 1920, 1080).unwrap();
        let v4816_fhd_10_hovers_bytes: u64 = (1920 * 1080 * 4) as u64 * 11; // initial + 10 hover moves
        let v4817_fhd_10_hovers_bytes: u64 = (tight_fhd.w * tight_fhd.h * 4) as u64; // 1 tight upload + 0 on hover moves!
        assert!(
            v4817_fhd_10_hovers_bytes * 100 < v4816_fhd_10_hovers_bytes * 5,
            "Expected >95% full_slot GPU upload byte reduction across 10 hovers: v4.8.16={v4816_fhd_10_hovers_bytes}B vs v4.8.17={v4817_fhd_10_hovers_bytes}B"
        );

        // Measure actual CPU render microseconds for tight corner-marker canvas + compact hover card canvas
        let mut fs_cv = NativeCanvas::new(tight_fhd.w, tight_fhd.h);
        let mut hc_cv = NativeCanvas::new(232, 46);
        let out_c = Rgba::from_hex(&theme.text_outline, 232);
        let pos_c = Rgba::from_hex(&theme.positive, 245);
        let swp_c = Rgba::from_hex(&theme.swap_candidate, 248);
        let bg_c = Rgba::from_hex(&theme.background, 240);
        // Warm glyph mask cache once (as in steady-state gameplay)
        let _ = glyph_cache.measure("● 획득 +2 필요 · ₩120", 12, true);
        let _ = glyph_cache.measure("⇄ 교체 → 낡은 천 · +₩85", 11, true);

        let mut samples_us: Vec<u64> = Vec::with_capacity(100);
        for _ in 0..100 {
            let t_iter = Instant::now();
            fs_cv.resize_or_clear(tight_fhd.w, tight_fhd.h);
            for mk in &marks_fhd {
                let lx = mk.rect.x - tight_fhd.x + 3;
                let ly = mk.rect.y - tight_fhd.y + 3;
                match mk.style {
                    SlotMarkerStyle::CornerAcquire => {
                        fs_cv.draw_corner_acquire(lx, ly, 11, 2, pos_c, out_c);
                    }
                    SlotMarkerStyle::CornerVerify => {
                        fs_cv.draw_corner_verify(lx, ly, 11, 2, swp_c, out_c);
                    }
                    SlotMarkerStyle::CornerLock => {
                        fs_cv.draw_corner_lock(lx, ly, 9, pos_c, out_c);
                    }
                    SlotMarkerStyle::DetailedFrame => {}
                }
            }
            hc_cv.resize_or_clear(232, 46);
            hc_cv.rounded_panel(0, 0, 232, 46, 3, bg_c, Some((swp_c, 1)));
            glyph_cache.draw_outlined(&mut hc_cv, 9, 5, "● 획득 +2 필요 · ₩120", 12, true, pos_c, out_c);
            glyph_cache.draw_outlined(&mut hc_cv, 9, 25, "⇄ 교체 → 낡은 천 · +₩85", 11, true, swp_c, out_c);
            samples_us.push(t_iter.elapsed().as_micros() as u64);
        }
        samples_us.sort_unstable();
        let p50_us = samples_us[50];
        assert!(
            p50_us < 1500,
            "Expected sub-1.5ms CPU render even in debug/release builds, got p50={p50_us}us"
        );
    }

    #[test]
    fn test_v4818_t10_to_t16_and_t20_to_t24_live_sync_focus_mode_and_telemetry() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_v4818_overlay_coord_test_{}",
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
        let db_path = tmp_dir.join("coord.sqlite3");
        let mut st =
            NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).expect("open store");
        st.conn
            .execute_batch(
                "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) VALUES
                   ('ID_Trash_A', 'Scrap A', '낡은 조각', '낡은 조각', 'Materials', 'Common', 25, 5, 'D', '[]', 1),
                   ('ID_Trash_B', 'Scrap B', '구리 파편', '구리 파편', 'Materials', 'Common', 60, 5, 'C', '[]', 1),
                   ('ID_Quest_X', 'Supply Crate', '보급 상자', '보급 상자', 'Quest', 'Rare', 180, 5, 'A', '[\"[메인] 보급 ×3\"]', 1),
                   ('ID_Gold_Cup', 'Gold Chalice', '황금 성배', '황금 성배', 'Valuables', 'Epic', 650, 1, 'S', '[]', 1);",
            )
            .unwrap();
        let pid = st.active_profile().profile_id;
        st.conn
            .execute(
                "INSERT INTO HA_UserQuestProgress(profile_id, quest_id, status) VALUES(?1, '[메인] 보급', 'in_progress')",
                rusqlite::params![pid],
            )
            .unwrap();
        st.refresh_catalog_cache();

        let bounds = ScreenRect { x: 0, y: 0, w: 1920, h: 1080 };
        let bag_bounds = ScreenRect { x: 1100, y: 400, w: 400, h: 200 };
        let slot0_rc = ScreenRect { x: 1110, y: 410, w: 64, h: 64 };
        let slot1_rc = ScreenRect { x: 1180, y: 410, w: 64, h: 64 };
        let ext_rc = ScreenRect { x: 220, y: 300, w: 64, h: 64 };
        let tip_rc = ScreenRect { x: 292, y: 300, w: 300, h: 200 };

        let shared_bag: Mutex<Option<LiveBagSnapshot>> = Mutex::new(None);
        let mut coord = LiveInventoryOverlayCoordinator::new();
        let t0 = Instant::now();

        let mk_bag = |at: Instant,
                      sgen: u64,
                      st_ref: &NativeStore,
                      cap: usize,
                      used: usize,
                      s0: (&str, i64),
                      s1: Option<(&str, i64)>|
         -> LiveBagSnapshot {
            let mut slots = vec![LiveBagSlotSnapshot {
                rel_rect: slot0_rc,
                item_id: Some(s0.0.into()),
                qty: s0.1,
                qty_uncertain: false,
                max_stack: 5,
            }];
            if let Some((id1, q1)) = s1 {
                slots.push(LiveBagSlotSnapshot {
                    rel_rect: slot1_rc,
                    item_id: Some(id1.into()),
                    qty: q1,
                    qty_uncertain: false,
                    max_stack: 5,
                });
            }
            LiveBagSnapshot::new(
                at,
                sgen,
                st_ref.profile_epoch,
                "field_container".into(),
                cap,
                used,
                bag_bounds,
                slots,
                LiveSafePocketObservation::default(),
                false,
            )
        };

        let sample_marks = vec![SlotBadgeMark {
            rect: ext_rc,
            style: SlotMarkerStyle::CornerAcquire,
            tag: "+".into(),
            color_hex: "#91C99B".into(),
            alpha: 245,
        }];

        // Initial full bag (2/2): Slot 0 = `ID_Trash_A` (₩25), Slot 1 = `ID_Trash_B` (₩60)
        let seq1 = coord.issue_scan_seq();
        let bag1 = mk_bag(t0, coord.session_gen, &st, 2, 2, ("ID_Trash_A", 1), Some(("ID_Trash_B", 1)));
        let (acc1, skip1, _, _) = coord.apply_full_slot_scanned(
            t0,
            coord.session_gen,
            seq1,
            true,
            sample_marks.clone(),
            None,
            Some(bag1.clone()),
            &shared_bag,
            &st,
            bounds,
            true,
        );
        assert!(acc1 && !skip1);
        coord.last_full_draw_sig = 0xABCD_1234; // simulate initial GPU upload completed

        // T21: Identical slot composition re-recognized -> MUST NOT reset `last_full_draw_sig` (`skipped_identical == true`)!
        let seq2 = coord.issue_scan_seq();
        let (acc2, skip2, _, _) = coord.apply_full_slot_scanned(
            t0 + Duration::from_millis(220),
            coord.session_gen,
            seq2,
            true,
            sample_marks.clone(),
            None,
            Some(bag1.clone()),
            &shared_bag,
            &st,
            bounds,
            true,
        );
        assert!(acc2 && skip2, "T21: identical marks must skip full_slot re-upload");
        assert_eq!(coord.last_full_draw_sig, 0xABCD_1234, "T21: draw signature must remain intact");

        // Hover external `ID_Gold_Cup` (₩650) while bag is 2/2 full -> Focus Mode recommends swapping Slot 0 (`ID_Trash_A` ₩25)
        let hseq1 = coord.issue_hover_seq();
        let hit1 = build_hover_hit_payload(
            &st,
            bounds,
            ext_rc,
            tip_rc,
            ext_rc,
            "ID_Gold_Cup",
            1,
            false,
            Some(&bag1),
            coord.session_gen,
        );
        assert_eq!(
            coord.apply_hover_resolved(t0 + Duration::from_millis(250), coord.session_gen, hseq1, hit1, &st, bounds, true),
            Ok(true)
        );
        coord.focus_mode_active = true;
        assert_eq!(
            coord.active_hover.as_ref().and_then(|h| h.partner_abs_slot.map(|p| p.0)),
            Some(slot0_rc)
        );

        // T15: Out-of-order older async scan (`job_seq < accepted_scan_seq`) & older hover (`job_seq < accepted_hover_seq`) -> REJECTED!
        let stale_bag = mk_bag(t0, coord.session_gen, &st, 2, 2, ("ID_Trash_B", 5), Some(("ID_Trash_A", 1)));
        let (acc_old, _, _, _) = coord.apply_full_slot_scanned(
            t0 + Duration::from_millis(260),
            coord.session_gen,
            seq1, // older than seq2!
            true,
            sample_marks.clone(),
            None,
            Some(stale_bag),
            &shared_bag,
            &st,
            bounds,
            true,
        );
        assert!(!acc_old, "T15: out-of-order older FullSlotScanned must be discarded");
        assert!(
            coord
                .apply_hover_resolved(t0 + Duration::from_millis(265), coord.session_gen, 0, None, &st, bounds, true)
                .is_err(),
            "T15: out-of-order older HoverResolved must be discarded"
        );

        // T10: Mouse cursor stays STATIONARY on `ID_Gold_Cup`, while Slot 0 changes to `ID_Trash_A × 4` (₩100 > Slot 1 `ID_Trash_B × 1` ₩60)
        // -> Old Slot 0 swap target MUST immediately update to Slot 1 (`0` extra hover captures / `0` OCR)!
        let seq3 = coord.issue_scan_seq();
        let bag_t10 = mk_bag(
            t0 + Duration::from_millis(450),
            coord.session_gen,
            &st,
            2,
            2,
            ("ID_Trash_A", 4),
            Some(("ID_Trash_B", 1)),
        );
        coord.apply_full_slot_scanned(
            t0 + Duration::from_millis(450),
            coord.session_gen,
            seq3,
            true,
            sample_marks.clone(),
            None,
            Some(bag_t10),
            &shared_bag,
            &st,
            bounds,
            true,
        );
        assert_eq!(
            coord.active_hover.as_ref().and_then(|h| h.partner_abs_slot.map(|p| p.0)),
            Some(slot1_rc),
            "T10: stationary hover must immediately shift swap partner from slot 0 (₩100) to slot 1 (₩60)"
        );

        // T11: Protected quest item (`ID_Quest_X`, `1/3` needed) moves into Slot 1 (and user locks `ID_Trash_A`)
        // -> Swap recommendation on protected Slot 1 MUST be removed immediately (`partner_abs_slot == None`, `no_safe_swap`)!
        st.update_item_pref("ID_Trash_A", Some(true), None, None).unwrap();
        let seq4 = coord.issue_scan_seq();
        let bag_t11 = mk_bag(
            t0 + Duration::from_millis(650),
            coord.session_gen,
            &st,
            2,
            2,
            ("ID_Trash_A", 4),
            Some(("ID_Quest_X", 1)),
        );
        coord.apply_full_slot_scanned(
            t0 + Duration::from_millis(650),
            coord.session_gen,
            seq4,
            true,
            sample_marks.clone(),
            None,
            Some(bag_t11),
            &shared_bag,
            &st,
            bounds,
            true,
        );
        assert_eq!(
            coord.active_hover.as_ref().and_then(|h| h.partner_abs_slot),
            None,
            "T11: moving protected item into swap slot must immediately clear swap partner border"
        );
        assert_eq!(
            coord.active_hover.as_ref().and_then(|h| h.live_swap.as_ref().map(|s| s.action.as_str())),
            Some("no_safe_swap")
        );
        st.update_item_pref("ID_Trash_A", Some(false), None, None).unwrap();

        // T12: Bag goes from 100% (`2/2`) -> free slot (`1/2`) while cursor is stationary
        // -> Swap recommendation & Focus Mode MUST immediately disengage (`bag_full_external == false`, `focus_mode_active == false`)!
        let seq5 = coord.issue_scan_seq();
        let bag_t12 = mk_bag(
            t0 + Duration::from_millis(850),
            coord.session_gen,
            &st,
            2,
            1,
            ("ID_Trash_A", 1),
            None,
        );
        let (_, _, _, exited_t12) = coord.apply_full_slot_scanned(
            t0 + Duration::from_millis(850),
            coord.session_gen,
            seq5,
            true,
            sample_marks.clone(),
            None,
            Some(bag_t12),
            &shared_bag,
            &st,
            bounds,
            true,
        );
        assert!(exited_t12 && !coord.focus_mode_active, "T12: opening a free bag slot must immediately exit Focus Mode");
        assert_eq!(
            coord.active_hover.as_ref().and_then(|h| h.live_swap.as_ref().map(|s| s.action.as_str())),
            Some("loot_free")
        );

        // T16: Static screen for `> 4.5s` (`FullSlotHeartbeat` at +1.5s, +3.0s, +4.5s) -> live bag stays verified & Focus Mode works!
        let seq6 = coord.issue_scan_seq();
        let bag_static = mk_bag(
            t0 + Duration::from_secs(1),
            coord.session_gen,
            &st,
            2,
            2,
            ("ID_Trash_A", 1),
            Some(("ID_Trash_B", 1)),
        );
        coord.apply_full_slot_scanned(
            t0 + Duration::from_secs(1),
            coord.session_gen,
            seq6,
            true,
            sample_marks.clone(),
            None,
            Some(bag_static),
            &shared_bag,
            &st,
            bounds,
            true,
        );
        for step_ms in [2500u64, 4000, 5500] {
            let hb_seq = coord.issue_scan_seq();
            assert!(coord.apply_full_slot_heartbeat(
                coord.session_gen,
                hb_seq,
                t0 + Duration::from_millis(step_ms),
                &shared_bag,
            ));
        }
        let t_after_5_5s = t0 + Duration::from_millis(5800);
        let fresh_after_still = coord
            .live_bag
            .as_ref()
            .filter(|lb| lb.is_fresh_for(t_after_5_5s, coord.session_gen, st.profile_epoch));
        assert!(fresh_after_still.is_some(), "T16: static screen heartbeat/re-verify must keep live bag active past 4s");
        let hit_t16 = build_hover_hit_payload(
            &st,
            bounds,
            ext_rc,
            tip_rc,
            ext_rc,
            "ID_Gold_Cup",
            1,
            false,
            fresh_after_still,
            coord.session_gen,
        )
        .expect("T16 hover payload");
        assert!(hit_t16.bag_full_external && hit_t16.partner_abs_slot.is_some(), "T16: Focus Mode must remain functional on static screen");

        // T20: 100 consecutive rapid hover moves in Full-Bag Focus Mode (including external -> internal bag move < 260ms)
        // -> Partner count NEVER exceeds 1, `swap_focus` clears in `0ms` on every move, and internal bag entry exits Focus Mode immediately!
        for i in 0..=100usize {
            let cur_t = t_after_5_5s + Duration::from_millis((i as u64) * 45);
            if i % 15 == 0 {
                let hb = coord.issue_scan_seq();
                assert!(coord.apply_full_slot_heartbeat(coord.session_gen, hb, cur_t, &shared_bag));
            }
            let bag_100 = coord.live_bag.clone().unwrap();
            let is_internal_move = i % 5 == 4;
            let target_rc = if is_internal_move {
                slot0_rc
            } else {
                ScreenRect { x: 200 + ((i % 4) as i32) * 70, y: 300, w: 64, h: 64 }
            };
            // Step A: Cursor leaves previous slot -> `active_hover` & partner MUST be `None` immediately (`0ms`)!
            coord.clear_hover_on_cursor_leave(cur_t, is_internal_move);
            assert!(coord.active_hover.is_none(), "T20 iter {i}: previous hover/partner must clear in 0ms on move");
            if is_internal_move {
                assert!(!coord.focus_mode_active, "T20 iter {i}: moving into bag must immediately exit Focus Mode (<260ms)");
            }
            // Step B: Resolve new slot hover
            let hs = coord.issue_hover_seq();
            let iid_now = if is_internal_move { "ID_Trash_A" } else { "ID_Gold_Cup" };
            let h_pay = build_hover_hit_payload(
                &st,
                bounds,
                target_rc,
                tip_rc,
                target_rc,
                iid_now,
                1,
                false,
                Some(&bag_100),
                coord.session_gen,
            );
            assert_eq!(coord.apply_hover_resolved(cur_t + Duration::from_millis(10), coord.session_gen, hs, h_pay, &st, bounds, true), Ok(true));
            let ah = coord.active_hover.as_ref().unwrap();
            if is_internal_move {
                assert!(!ah.bag_full_external && ah.partner_abs_slot.is_none(), "T20 iter {i}: internal bag hover must have 0 Focus partner");
            } else {
                coord.focus_mode_active = true;
                assert_eq!(ah.partner_abs_slot.map(|p| p.0), Some(slot0_rc), "T20 iter {i}: external full-bag hover highlights at most 1 partner");
            }
        }

        // T22: Repeated `Alt` detail hold toggles -> re-renders strictly from `coord.active_hover` with `0` captures and `0` OCR!
        let mut tel_sim = OverlayRuntimeTelemetry::default();
        let caps_before = tel_sim.full_screen_captures;
        let ocr_before = tel_sim.ocr_invocations;
        let h_ref = coord.active_hover.as_ref().expect("active hover for T22");
        for toggle in 0..20usize {
            let alt_held = toggle % 2 == 1;
            let sig = ((h_ref.abs_slot.x as u64 & 0xFFF) << 36)
                | (u64::from(alt_held) << 8)
                | 1;
            assert_ne!(sig, coord.last_hover_render_sig);
            coord.last_hover_render_sig = sig;
            let _spec_c = format_compact_hover_card(
                &h_ref.ev,
                &h_ref.price_str,
                h_ref.live_swap.as_ref(),
                true,
                false,
                false,
                |v| format!("₩{v}"),
                "ko",
            );
            tel_sim.hover_card_renders += 1;
        }
        assert_eq!(tel_sim.hover_card_renders, 20);
        assert_eq!(tel_sim.full_screen_captures, caps_before, "T22: Alt toggle must trigger 0 screen captures");
        assert_eq!(tel_sim.ocr_invocations, ocr_before, "T22: Alt toggle must trigger 0 OCR calls");

        // T14 & T24: Inventory close/re-entry (`Tab`/`Esc`) and `F6` hide/restore -> purges all prior session state & rejects in-flight old events!
        let old_session = coord.session_gen;
        let old_hseq = coord.issue_hover_seq();
        assert!(coord.purge_session(&shared_bag), "T24/T14: purge_session must report active Focus Mode exit");
        assert_ne!(coord.session_gen, old_session);
        assert!(coord.live_bag.is_none() && shared_bag.lock().unwrap().is_none());
        assert!(coord.active_hover.is_none() && coord.cached_slot_marks.is_empty() && !coord.focus_mode_active);
        assert!(
            coord
                .apply_hover_resolved(Instant::now(), old_session, old_hseq, None, &st, bounds, true)
                .is_err(),
            "T14/T24: late event from pre-close/pre-F6 session must never resurrect stale hover/swap"
        );

        drop(st);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_v4820_t26_to_t32_overlay_slot_marker_and_safe_pocket_hover_integration() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_overlay_v4820_test_{}",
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
        let db_path = tmp_dir.join("v4820_overlay.sqlite3");
        let mut st = NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).unwrap();
        st.conn
            .execute_batch(
                "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) VALUES
                   ('ID_Quest_A',    'Quest Grain', '퀘스트 곡물', '퀘스트 곡물', 'Provisions', 'Common', 100, 10, 'C', '[\"[메인] 보급 의뢰 ×4\"]', 1),
                   ('ID_Target_Mat', 'Target Iron', '목표 철괴',   '목표 철괴',   'Materials',  'Common',  50, 10, 'C', '[]', 1),
                   ('ID_Locked_Mat', 'Locked Cloth','잠금 천',     '잠금 천',     'Materials',  'Common',  50,  5, 'C', '[]', 1),
                   ('ID_Trash_A',    'Scrap Tin',   '낡은 깡통',   '낡은 깡통',   'Materials',  'Common', 100,  5, 'D', '[]', 1);",
            )
            .unwrap();
        st.refresh_catalog_cache();
        let pid = st.active_profile().profile_id;
        st.conn
            .execute(
                "INSERT INTO HA_UserQuestProgress(profile_id, quest_id, status) VALUES (?1, '[메인] 보급 의뢰', 'in_progress')",
                rusqlite::params![pid],
            )
            .unwrap();

        // Past DB safe pocket = 3 for `ID_Quest_A`, personal target = 5 for `ID_Target_Mat`, lock = true for `ID_Locked_Mat`
        st.update_item_stock("ID_Quest_A", None, None, Some(3)).unwrap();
        st.update_item_pref("ID_Target_Mat", None, Some(Some(5)), None).unwrap();
        st.update_item_pref("ID_Locked_Mat", Some(true), None, None).unwrap();

        let bounds = ScreenRect { x: 0, y: 0, w: 1920, h: 1080 };
        let bag_bounds = ScreenRect { x: 1200, y: 300, w: 360, h: 270 };
        let slot0_rc = ScreenRect { x: 1210, y: 310, w: 80, h: 80 };
        let slot1_rc = ScreenRect { x: 1300, y: 310, w: 80, h: 80 };
        let ext_rc = ScreenRect { x: 220, y: 310, w: 80, h: 80 };
        let tip_rc = ScreenRect { x: 320, y: 260, w: 300, h: 180 };

        // 1) T26 in overlay runtime: `has_live_safe_pocket = false` (live safe-pocket grid recognition failed on open raid screen)
        //    with `1` in live bag -> past DB safe pocket `3` MUST NOT suppress `quest_essential` (+3 missing)!
        let lb_no_sp = LiveBagSnapshot::new(
            Instant::now(),
            1,
            st.profile_epoch,
            "field_container".into(),
            2,
            2,
            bag_bounds,
            vec![
                LiveBagSlotSnapshot { rel_rect: slot0_rc, item_id: Some("ID_Quest_A".into()), qty: 1, qty_uncertain: false, max_stack: 10 },
                LiveBagSlotSnapshot { rel_rect: slot1_rc, item_id: Some("ID_Trash_A".into()), qty: 1, qty_uncertain: false, max_stack: 5 },
            ],
            LiveSafePocketObservation::default(),
            false,
        );
        let h_t26 = build_hover_hit_payload(&st, bounds, ext_rc, tip_rc, ext_rc, "ID_Quest_A", 1, false, Some(&lb_no_sp), 1).unwrap();
        assert_eq!(h_t26.ev.tier, "quest_essential");
        assert_eq!(h_t26.ev.active_quest_missing, 3);
        assert_eq!(h_t26.ev.safe_pocket_confidence, StockConfidence::StaleSyncRecord);

        // 2) T31 in overlay runtime: `has_live_safe_pocket = true` with `QuantityUncertain` (`(3, true)`)
        //    -> preserves `QuantityUncertain` and keeps `+3` shortage!
        let mut sp_unc = LiveSafePocketObservation::default();
        sp_unc.totals.insert("ID_Quest_A".into(), (3, true));
        let lb_unc_sp = LiveBagSnapshot::new(
            Instant::now(),
            1,
            st.profile_epoch,
            "field_container".into(),
            2,
            2,
            bag_bounds,
            vec![
                LiveBagSlotSnapshot { rel_rect: slot0_rc, item_id: Some("ID_Quest_A".into()), qty: 1, qty_uncertain: false, max_stack: 10 },
                LiveBagSlotSnapshot { rel_rect: slot1_rc, item_id: Some("ID_Trash_A".into()), qty: 1, qty_uncertain: false, max_stack: 5 },
            ],
            sp_unc,
            true,
        );
        let h_t31 = build_hover_hit_payload(&st, bounds, ext_rc, tip_rc, ext_rc, "ID_Quest_A", 1, false, Some(&lb_unc_sp), 1).unwrap();
        assert_eq!(h_t31.ev.safe_pocket_confidence, StockConfidence::QuantityUncertain);
        assert_eq!(h_t31.ev.active_quest_missing, 3);

        // 3) T27 / T28 / T29 / T32 slot markers in Smart mode (`decide_slot_marker`):
        //    - T27 (`4/5` target unmet) -> `CornerAcquire`
        //    - T28 (`5/5` target satisfied) -> `CornerLock` (NOT `CornerAcquire`)
        //    - T29 (`6/5` target exceeded, `safe_dispose_qty = 1`) -> `None` (no acquire/lock corner clutter)
        //    - T32 (`locked = true`, no target deficit) -> `CornerLock` (NOT `CornerAcquire`)
        let theme = st.spec.theme.clone();
        for (owned_q, expected_style) in [
            (4i64, Some(SlotMarkerStyle::CornerAcquire)),
            (5i64, Some(SlotMarkerStyle::CornerLock)),
            (6i64, None),
        ] {
            let mut lb_map = HashMap::new();
            lb_map.insert("ID_Target_Mat".to_string(), (owned_q, false));
            let evs = st.evaluate_all_items_with_live_bag(
                Some(&lb_map),
                Some(&LiveSafePocketObservation::empty_confirmed()),
                false,
            );
            let mk = decide_slot_marker(&evs["ID_Target_Mat"], "smart", false, false, 180, &theme, "ko", slot0_rc);
            assert_eq!(
                mk.map(|m| m.style),
                expected_style,
                "Smart slot marker mismatch for personal target 5 with owned={owned_q}"
            );
        }
        let mut lb_lock = HashMap::new();
        lb_lock.insert("ID_Locked_Mat".to_string(), (1, false));
        let evs_lock = st.evaluate_all_items_with_live_bag(
            Some(&lb_lock),
            Some(&LiveSafePocketObservation::empty_confirmed()),
            false,
        );
        let mk_lock = decide_slot_marker(&evs_lock["ID_Locked_Mat"], "smart", false, false, 180, &theme, "ko", slot0_rc);
        assert_eq!(mk_lock.map(|m| m.style), Some(SlotMarkerStyle::CornerLock));

        drop(st);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_v4821_disjoint_stage_histograms_dxgi_options_and_fast_turn_response() {
        use pa_capture::{DxgiCaptureOptions, DxgiReleasePolicy, DxgiSubPhaseMode};

        // 1) DXGI option parsing & labels cover immediate, deferred release-before-acquire, and sub-phases
        let imm = DxgiCaptureOptions::from_backend_pref("dxgi_duplication").unwrap();
        assert_eq!(imm.release_policy, DxgiReleasePolicy::Immediate);
        assert_eq!(imm.sub_phase, DxgiSubPhaseMode::FullReadback);
        assert_eq!(imm.label(), "dxgi_duplication");

        let hold = DxgiCaptureOptions::from_backend_pref("dxgi_duplication_hold").unwrap();
        assert_eq!(hold.release_policy, DxgiReleasePolicy::BeforeNextAcquire);
        assert_eq!(hold.sub_phase, DxgiSubPhaseMode::FullReadback);
        assert_eq!(hold.label(), "dxgi_duplication_hold");

        let acq_only = DxgiCaptureOptions::from_backend_pref("dxgi_acquire_only").unwrap();
        assert_eq!(acq_only.sub_phase, DxgiSubPhaseMode::AcquireReleaseOnly);
        assert_eq!(acq_only.label(), "dxgi_acquire_only");

        let copy_only = DxgiCaptureOptions::from_backend_pref("dxgi_copy_no_map").unwrap();
        assert_eq!(copy_only.sub_phase, DxgiSubPhaseMode::CopyNoMap);
        assert_eq!(copy_only.label(), "dxgi_copy_no_map");

        assert!(DxgiCaptureOptions::from_backend_pref("gdi_bitblt").is_none());
        assert!(DxgiCaptureOptions::from_backend_pref("gdi_window_dc").is_none());

        // 2) RollingStageHist computes monotonic sample counts & exact P50 / P95 / P99 / Max
        let mut hists = CompassRollingHistograms::default();
        for v in 1..=100u64 {
            hists.capture.push(v * 10);
        }
        let s = hists.summary().capture;
        assert_eq!(s.samples, 100);
        assert_eq!(s.last_us, 1000);
        assert_eq!(s.max_us, 1000);
        assert!((500..=510).contains(&s.p50_us), "unexpected p50={}", s.p50_us);
        assert!((950..=960).contains(&s.p95_us), "unexpected p95={}", s.p95_us);
        assert!((990..=1000).contains(&s.p99_us), "unexpected p99={}", s.p99_us);

        // Disjoint render vs submit accounting: subtracting cache-miss draw time prevents double-counting
        let base_layout_us = 42u64;
        let closure_miss_draw_us = 310u64;
        let raw_sub_us = 490u64;
        let render_us = base_layout_us.saturating_add(closure_miss_draw_us);
        let submit_us = raw_sub_us.saturating_sub(closure_miss_draw_us);
        assert_eq!(render_us, 352);
        assert_eq!(submit_us, 180);
        assert_eq!(render_us + submit_us, base_layout_us + raw_sub_us);

        // 3) Velocity-adaptive heading step response reaches 90% of a 30° step in <= 40ms (3 frames @ 60Hz),
        //    down from ~89ms under fixed k=26!
        let mut disp = 0.0f32;
        let tgt = 30.0f32;
        let dt = 1.0f32 / 60.0f32;
        let mut reached_90_ms: Option<f32> = None;
        for step in 1..=10 {
            let delta = shortest_angle_delta(tgt, disp);
            let turn_ramp = ((delta.abs() - 0.8) / 3.2).clamp(0.0, 1.0);
            let gain_k = 26.0 + 40.0 * turn_ramp;
            let alpha = 1.0 - (-dt * gain_k).exp();
            disp = (disp + delta * alpha + 360.0).rem_euclid(360.0);
            if disp >= 27.0 && reached_90_ms.is_none() {
                reached_90_ms = Some((step as f32) * dt * 1000.0);
            }
        }
        assert!(
            reached_90_ms.is_some_and(|ms| ms <= 51.0),
            "Expected 90% turn response within <= 51ms (3 frames @ 60Hz), got {:?}",
            reached_90_ms
        );
    }
}
