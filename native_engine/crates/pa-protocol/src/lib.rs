//! Game-agnostic IPC (`pa_overlay_ipc.v1`) and `PASM` 64-byte Shared Memory contract.
//!
//! Shared directly between:
//! - Phase B (`pa-sidecar` daemon speaking JSON-Lines + Shared Memory with Python host)
//! - Phase C (`pa-app` full native multi-game Tauri/Rust engine linking `pa-capture` & `pa-compositor` in-process)

use serde::{Deserialize, Serialize};

pub const PROTOCOL_VERSION: &str = "pa_overlay_ipc.v1";
pub const PASM_MAGIC: [u8; 4] = *b"PASM";
pub const PASM_VERSION: u32 = 1;
pub const PASM_HEADER_SIZE: usize = 64;

pub const PIXEL_FMT_BGRA32_PREMUL: u32 = 1;
pub const PIXEL_FMT_BGR24: u32 = 2;
pub const PIXEL_FMT_BGRX32: u32 = 3;

pub const PASM_FLAG_READY: u32 = 1 << 0;
pub const PASM_FLAG_FRESH: u32 = 1 << 1;

pub const WDA_NONE_VAL: u32 = 0x00;
pub const WDA_EXCLUDEFROMCAPTURE_VAL: u32 = 0x11;

/// Exact 64-byte naturally aligned shared-memory header (`<4s7I4Q` in Python `struct`).
#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct PasmHeader {
    pub magic: [u8; 4],
    pub version: u32,
    pub pixel_format: u32,
    pub width: u32,
    pub height: u32,
    pub stride: u32,
    pub payload_len: u32,
    pub flags: u32,
    pub seq: u64,
    pub hash64: u64,
    pub timestamp_us: u64,
    pub reserved: u64,
}

const _: () = assert!(core::mem::size_of::<PasmHeader>() == PASM_HEADER_SIZE);

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ScreenRect {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

impl ScreenRect {
    #[inline]
    pub fn is_valid(&self) -> bool {
        self.w > 0 && self.h > 0
    }

    #[inline]
    pub fn intersects(&self, other: &ScreenRect) -> bool {
        if !self.is_valid() || !other.is_valid() {
            return false;
        }
        let ax2 = self.x.saturating_add(self.w);
        let ay2 = self.y.saturating_add(self.h);
        let bx2 = other.x.saturating_add(other.w);
        let by2 = other.y.saturating_add(other.h);
        self.x < bx2 && ax2 > other.x && self.y < by2 && ay2 > other.y
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AffinityPolicy {
    AutoDisjoint,
    Exclude,
    None,
}

impl Default for AffinityPolicy {
    fn default() -> Self {
        Self::AutoDisjoint
    }
}

/// Resolve effective Win32 `SetWindowDisplayAffinity` flag (`0x00` vs `0x11`) from geometry.
#[inline]
pub fn resolve_geometric_affinity(
    policy: AffinityPolicy,
    layer_rect: ScreenRect,
    active_rois: &[CaptureRoiSpec],
) -> u32 {
    match policy {
        AffinityPolicy::None => WDA_NONE_VAL,
        AffinityPolicy::Exclude => WDA_EXCLUDEFROMCAPTURE_VAL,
        AffinityPolicy::AutoDisjoint => {
            if active_rois.iter().any(|r| layer_rect.intersects(&r.rect())) {
                WDA_EXCLUDEFROMCAPTURE_VAL
            } else {
                WDA_NONE_VAL
            }
        }
    }
}

/// Fast sampled 64-bit FNV-1a hash for ROI & sprite change detection.
pub fn fnv1a_hash64_sampled(bytes: &[u8], step: usize) -> u64 {
    let stride = step.max(1);
    let mut h: u64 = 0xcbf29ce484222325;
    let mut i = 0usize;
    while i < bytes.len() {
        h ^= bytes[i] as u64;
        h = h.wrapping_mul(0x100000001b3);
        i += stride;
    }
    h
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CaptureRoiSpec {
    pub roi_id: String,
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

impl CaptureRoiSpec {
    #[inline]
    pub fn rect(&self) -> ScreenRect {
        ScreenRect {
            x: self.x,
            y: self.y,
            w: self.w,
            h: self.h,
        }
    }
}

#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "cmd", rename_all = "snake_case")]
pub enum IpcCommand {
    Ping,
    SetCaptureRois {
        rois: Vec<CaptureRoiSpec>,
    },
    CaptureRoi {
        roi_id: String,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        #[serde(default)]
        expected_hwnd: u64,
        shm_name: String,
    },
    UpsertLayer {
        layer_id: String,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        #[serde(default = "default_opacity")]
        opacity: u8,
        #[serde(default = "default_true")]
        visible: bool,
        #[serde(default)]
        affinity_policy: AffinityPolicy,
        shm_name: String,
        #[serde(default)]
        seq: u64,
    },
    MoveLayer {
        layer_id: String,
        x: i32,
        y: i32,
        #[serde(default)]
        w: i32,
        #[serde(default)]
        h: i32,
    },
    SetLayerVisible {
        layer_id: String,
        visible: bool,
    },
    HideAll,
    DestroyLayer {
        layer_id: String,
    },
    GetStats,
    Shutdown,
}

fn default_opacity() -> u8 {
    255
}

fn default_true() -> bool {
    true
}

#[derive(Clone, Debug, Deserialize)]
pub struct IpcEnvelope {
    #[serde(default)]
    pub id: Option<u64>,
    #[serde(flatten)]
    pub command: IpcCommand,
}
