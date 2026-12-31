//! Game-agnostic Multi-Backend Win32 Click-Through Overlay Compositor with Geometric Affinity.
//!
//! Primary Default Backend (`auto` -> `gdi_layered` / `gdi_sprite_pool`):
//! - Zero-D3D11 / Zero-DirectComposition Win32 Per-Sprite `WS_EX_LAYERED | WS_EX_TRANSPARENT`
//!   Pool (`GdiSpritePoolLayer`) + Tight `GdiLayer` using clean zero-background `PA_OverlayWindowCls`.
//! - Creates ZERO hardware `ID3D11Device` and ZERO `IDCompositionDevice` instances on the compositor
//!   thread, eliminating non-HAGS WDDM 98%-GPU DX12 vs DirectComposition desktop composition stalls.
//! - Uploads each unique HUD sprite ONCE into a persistent small `CreateDIBSection` (`UpdateLayeredWindow`)
//!   and animates 60 FPS motion purely via batched `BeginDeferWindowPos` / `EndDeferWindowPos`
//!   with `0` bitmap re-uploads during camera rotation and `WDA_NONE(0)` disjoint affinity.
//!
//! Selectable A/B Diagnostic Backends (`gdi_single`, `dcomp_layered`, `dcomp_d3d11`):
//! - `gdi_single`: Single tight-bounding-box `WS_EX_LAYERED` HWND with cached CPU sprites & 0-upload translation.
//! - `dcomp_layered`: Hardware DirectComposition + D3D11 + `WS_EX_LAYERED` (`SetLayeredWindowAttributes`).
//! - `dcomp_d3d11`: Hardware DirectComposition + D3D11 (`WS_EX_NOREDIRECTIONBITMAP` without `WS_EX_LAYERED`).

pub mod canvas;
pub mod dcomp;

use std::collections::HashMap;
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::ptr::{copy_nonoverlapping, null, null_mut};
use std::time::Instant;

pub use dcomp::SpritePlacement;
use dcomp::{ensure_overlay_window_class, DCompContext, DCompLayer, DCompSpriteLayer};
use pa_protocol::{
    resolve_geometric_affinity, AffinityPolicy, CaptureRoiSpec, PasmHeader, ScreenRect,
    PASM_HEADER_SIZE, PASM_MAGIC, PIXEL_FMT_BGRA32_PREMUL,
};
use serde::Serialize;
use windows_sys::Win32::Foundation::{CloseHandle, HWND, POINT, RECT, SIZE};
use windows_sys::Win32::Graphics::Gdi::{
    CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, SelectObject, AC_SRC_ALPHA,
    AC_SRC_OVER, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, BLENDFUNCTION, DIB_RGB_COLORS, HBITMAP,
    HDC, HGDIOBJ,
};
use windows_sys::Win32::System::Memory::{
    MapViewOfFile, OpenFileMappingW, UnmapViewOfFile, FILE_MAP_READ, MEMORY_MAPPED_VIEW_ADDRESS,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    BeginDeferWindowPos, CreateWindowExW, DeferWindowPos, DestroyWindow, EndDeferWindowPos,
    GetWindowRect, IsWindowVisible, SetWindowDisplayAffinity, SetWindowPos, ShowWindow,
    UpdateLayeredWindow, HWND_TOPMOST, SWP_NOACTIVATE, SWP_NOSIZE, SWP_NOZORDER, SWP_SHOWWINDOW,
    SW_HIDE, SW_SHOWNOACTIVATE, ULW_ALPHA, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_POPUP,
};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum CompositorBackendMode {
    Auto,
    GdiLayered,
    GdiSingle,
    DCompLayered,
    DCompD3D11,
}

impl CompositorBackendMode {
    pub fn parse(s: &str) -> Self {
        match s.trim().to_ascii_lowercase().as_str() {
            "dcomp" | "dcomp_d3d11" | "d3d11" | "gpu" => Self::DCompD3D11,
            "dcomp_layered" => Self::DCompLayered,
            "gdi_single" => Self::GdiSingle,
            "gdi" | "gdi_layered" | "gdi_sprite_pool" | "layered" => Self::GdiLayered,
            _ => Self::Auto,
        }
    }

    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Auto => "auto",
            Self::GdiLayered => "gdi_layered",
            Self::GdiSingle => "gdi_single",
            Self::DCompLayered => "dcomp_layered",
            Self::DCompD3D11 => "dcomp_d3d11",
        }
    }

    #[inline]
    fn uses_dcomp(self) -> bool {
        matches!(self, Self::DCompD3D11 | Self::DCompLayered)
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct LayerTelemetry {
    pub layer_id: String,
    pub hwnd: u64,
    pub visible: bool,
    pub rect: ScreenRect,
    pub effective_affinity: u32,
    pub uploads: u64,
    pub moves: u64,
    pub backend: String,
}

struct GdiLayer {
    hwnd: HWND,
    mem_dc: HDC,
    dib: HBITMAP,
    old_obj: HGDIOBJ,
    bits: *mut u8,
    dib_w: i32,
    dib_h: i32,
    rect: ScreenRect,
    opacity: u8,
    visible: bool,
    policy: AffinityPolicy,
    applied_affinity: u32,
    uploaded_seq: u64,
    uploads: u64,
    moves: u64,
}

impl GdiLayer {
    unsafe fn create(layer_id: &str) -> Result<Self, String> {
        let cls = ensure_overlay_window_class();
        let title: Vec<u16> = OsStr::new(&format!("PA_NativeOverlay_{layer_id}"))
            .encode_wide()
            .chain(core::iter::once(0))
            .collect();
        let ex_style =
            WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_TOPMOST;
        let hwnd = CreateWindowExW(
            ex_style,
            cls.as_ptr(),
            title.as_ptr(),
            WS_POPUP,
            0,
            0,
            1,
            1,
            null_mut(),
            null_mut(),
            null_mut(),
            null(),
        );
        if hwnd.is_null() {
            return Err("CreateWindowExW failed".into());
        }
        Ok(Self {
            hwnd,
            mem_dc: null_mut(),
            dib: null_mut(),
            old_obj: null_mut(),
            bits: null_mut(),
            dib_w: 0,
            dib_h: 0,
            rect: ScreenRect {
                x: 0,
                y: 0,
                w: 0,
                h: 0,
            },
            opacity: 255,
            visible: false,
            policy: AffinityPolicy::AutoDisjoint,
            applied_affinity: u32::MAX,
            uploaded_seq: 0,
            uploads: 0,
            moves: 0,
        })
    }

    unsafe fn ensure_dib_at_least(&mut self, min_w: i32, min_h: i32) -> Result<(), String> {
        if !self.mem_dc.is_null() && self.dib_w >= min_w && self.dib_h >= min_h {
            return Ok(());
        }
        let alloc_w = ((min_w.max(32) + 15) & !15).max(32);
        let alloc_h = ((min_h.max(16) + 15) & !15).max(16);
        self.free_dib();
        let mem_dc = CreateCompatibleDC(null_mut());
        if mem_dc.is_null() {
            return Err("CreateCompatibleDC failed".into());
        }
        let mut bmi: BITMAPINFO = core::mem::zeroed();
        bmi.bmiHeader.biSize = core::mem::size_of::<BITMAPINFOHEADER>() as u32;
        bmi.bmiHeader.biWidth = alloc_w;
        bmi.bmiHeader.biHeight = -alloc_h;
        bmi.bmiHeader.biPlanes = 1;
        bmi.bmiHeader.biBitCount = 32;
        bmi.bmiHeader.biCompression = BI_RGB;
        bmi.bmiHeader.biSizeImage = (alloc_w * alloc_h * 4) as u32;

        let mut bits: *mut core::ffi::c_void = null_mut();
        let dib = CreateDIBSection(null_mut(), &bmi, DIB_RGB_COLORS, &mut bits, null_mut(), 0);
        if dib.is_null() || bits.is_null() {
            DeleteDC(mem_dc);
            return Err("CreateDIBSection failed".into());
        }
        let old_obj = SelectObject(mem_dc, dib as HGDIOBJ);
        self.mem_dc = mem_dc;
        self.dib = dib;
        self.old_obj = old_obj;
        self.bits = bits as *mut u8;
        self.dib_w = alloc_w;
        self.dib_h = alloc_h;
        Ok(())
    }

    unsafe fn sync_affinity(&mut self, active_rois: &[CaptureRoiSpec]) {
        let desired = resolve_geometric_affinity(self.policy, self.rect, active_rois);
        if desired != self.applied_affinity {
            let _ = SetWindowDisplayAffinity(self.hwnd, desired);
            self.applied_affinity = desired;
        }
    }

    unsafe fn free_dib(&mut self) {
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
        self.dib_w = 0;
        self.dib_h = 0;
    }

    unsafe fn upsert(
        &mut self,
        rect: ScreenRect,
        opacity: u8,
        visible: bool,
        policy: AffinityPolicy,
        bgra_premul: &[u8],
        seq: u64,
        active_rois: &[CaptureRoiSpec],
    ) -> Result<bool, String> {
        let prev_rect = self.rect;
        self.rect = rect;
        self.policy = policy;
        self.sync_affinity(active_rois);

        let need_upload = seq == 0
            || seq != self.uploaded_seq
            || prev_rect.w != rect.w
            || prev_rect.h != rect.h
            || opacity != self.opacity;

        if need_upload {
            self.ensure_dib_at_least(rect.w, rect.h)?;
            let src_row_bytes = (rect.w as usize) * 4;
            let dst_stride = (self.dib_w as usize) * 4;
            if dst_stride == src_row_bytes {
                copy_nonoverlapping(
                    bgra_premul.as_ptr(),
                    self.bits,
                    src_row_bytes * (rect.h as usize),
                );
            } else {
                for row in 0..(rect.h as usize) {
                    copy_nonoverlapping(
                        bgra_premul.as_ptr().add(row * src_row_bytes),
                        self.bits.add(row * dst_stride),
                        src_row_bytes,
                    );
                }
            }

            let pt_dst = POINT {
                x: rect.x,
                y: rect.y,
            };
            let sz = SIZE {
                cx: rect.w,
                cy: rect.h,
            };
            let pt_src = POINT { x: 0, y: 0 };
            let blend = BLENDFUNCTION {
                BlendOp: AC_SRC_OVER as u8,
                BlendFlags: 0,
                SourceConstantAlpha: opacity,
                AlphaFormat: AC_SRC_ALPHA as u8,
            };
            let ok = UpdateLayeredWindow(
                self.hwnd,
                null_mut(),
                &pt_dst,
                &sz,
                self.mem_dc,
                &pt_src,
                0,
                &blend,
                ULW_ALPHA,
            );
            if ok == 0 {
                return Err("UpdateLayeredWindow failed".into());
            }
            self.opacity = opacity;
            self.uploaded_seq = seq;
            self.uploads += 1;
        } else if prev_rect.x != rect.x || prev_rect.y != rect.y {
            SetWindowPos(
                self.hwnd,
                null_mut(),
                rect.x,
                rect.y,
                0,
                0,
                SWP_NOACTIVATE | SWP_NOSIZE | SWP_NOZORDER,
            );
            self.moves += 1;
        }

        if visible && !self.visible {
            ShowWindow(self.hwnd, SW_SHOWNOACTIVATE);
            SetWindowPos(
                self.hwnd,
                HWND_TOPMOST,
                rect.x,
                rect.y,
                rect.w,
                rect.h,
                SWP_NOACTIVATE | SWP_SHOWWINDOW,
            );
            self.visible = true;
        } else if !visible && self.visible {
            ShowWindow(self.hwnd, SW_HIDE);
            self.visible = false;
        }

        Ok(need_upload)
    }

    unsafe fn move_to(
        &mut self,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        active_rois: &[CaptureRoiSpec],
    ) -> bool {
        self.rect.x = x;
        self.rect.y = y;
        if w > 0 {
            self.rect.w = w;
        }
        if h > 0 {
            self.rect.h = h;
        }
        self.sync_affinity(active_rois);
        let ok = SetWindowPos(
            self.hwnd,
            null_mut(),
            x,
            y,
            0,
            0,
            SWP_NOACTIVATE | SWP_NOSIZE | SWP_NOZORDER,
        );
        if ok != 0 {
            self.moves += 1;
            return true;
        }
        false
    }

    unsafe fn set_visible(&mut self, visible: bool) {
        if self.visible != visible {
            ShowWindow(
                self.hwnd,
                if visible {
                    SW_SHOWNOACTIVATE
                } else {
                    SW_HIDE
                },
            );
            self.visible = visible;
        }
    }
}

impl Drop for GdiLayer {
    fn drop(&mut self) {
        unsafe {
            self.free_dib();
            if !self.hwnd.is_null() {
                ShowWindow(self.hwnd, SW_HIDE);
                DestroyWindow(self.hwnd);
                self.hwnd = null_mut();
            }
        }
    }
}

struct CachedCpuSprite {
    w: i32,
    h: i32,
    bgra: Vec<u8>,
    last_used_tick: u64,
}

const MAX_CACHED_CPU_SPRITES: usize = 64;
const MAX_GDI_SPRITE_SLOTS: usize = 12;

struct GdiSpriteSlot {
    layer: GdiLayer,
    cached_key: String,
    cached_w: i32,
    cached_h: i32,
    cached_opacity: u8,
    last_used_tick: u64,
}

/// Zero-D3D11 / Zero-DirectComposition Win32 Per-Sprite Layered Pool (`v4.8.23`).
///
/// Allocates lazily up to `MAX_GDI_SPRITE_SLOTS` tiny `WS_EX_LAYERED | WS_EX_TRANSPARENT`
/// HWNDs (one per active compass pill/arrow/dot, e.g. `~110x26 px` = `11 KB`), uploading each
/// unique sprite bitmap ONCE via `UpdateLayeredWindow` and moving markers at 60 FPS purely via
/// a single batched `BeginDeferWindowPos` / `EndDeferWindowPos` (`0` bitmap uploads during motion,
/// `0` `ID3D11Device` / `IDCompositionDevice` WDDM GPU context contention).
struct GdiSpritePoolLayer {
    layer_id: String,
    slots: Vec<GdiSpriteSlot>,
    cpu_cache: HashMap<String, CachedCpuSprite>,
    overflow_scratch: Vec<u8>,
    seq_gen: u64,
    tick: u64,
    rect: ScreenRect,
    visible: bool,
    policy: AffinityPolicy,
    applied_affinity: u32,
    uploads: u64,
    uploaded_pixels: u64,
    moves: u64,
    mixed_upload_move_frames: u64,
    commits: u64,
    window_show_ops: u64,
    window_hide_ops: u64,
    window_move_ops: u64,
    defer_batch_us: u64,
    defer_batch_fallbacks: u64,
    defer_batch_failures: u64,
}

struct PendingSlotPlacement {
    slot_idx: usize,
    hwnd: HWND,
    ins_after: HWND,
    target_rect: ScreenRect,
    x: i32,
    y: i32,
    w: i32,
    h: i32,
    flags: u32,
    make_visible: bool,
    was_move: bool,
}

/// Executes a `BeginDeferWindowPos / DeferWindowPos / EndDeferWindowPos` batch strictly per Win32
/// contract: if `BeginDeferWindowPos`, ANY `DeferWindowPos`, or `EndDeferWindowPos` returns NULL/0,
/// Windows discards the entire deferred batch — so we recover by applying ALL `ops` individually via
/// `SetWindowPos`, re-verifying actual Win32 `GetWindowRect` & `IsWindowVisible` state, and ONLY
/// committing `slot.layer.rect` / `slot.layer.visible` for verified placements!
unsafe fn commit_deferred_slot_placements(
    slots: &mut [GdiSpriteSlot],
    ops: &[PendingSlotPlacement],
    policy: AffinityPolicy,
    active_rois: &[CaptureRoiSpec],
    fallbacks_counter: &mut u64,
    failures_counter: &mut u64,
) -> Result<u64, String> {
    if ops.is_empty() {
        return Ok(0);
    }
    let t0 = Instant::now();
    let mut batch_ok = false;
    let mut hdwp = BeginDeferWindowPos(ops.len() as i32);
    if !hdwp.is_null() {
        let mut all_queued = true;
        for op in ops {
            hdwp = DeferWindowPos(
                hdwp,
                op.hwnd,
                op.ins_after,
                op.x,
                op.y,
                op.w,
                op.h,
                op.flags,
            );
            if hdwp.is_null() {
                // Per MSDN: when `DeferWindowPos` fails and returns NULL, the system has already
                // freed `hdwp` and abandoned ALL prior queued changes; do NOT call `EndDeferWindowPos`.
                all_queued = false;
                break;
            }
        }
        if all_queued && !hdwp.is_null() {
            batch_ok = EndDeferWindowPos(hdwp) != 0;
        }
    }

    if batch_ok {
        for op in ops {
            let s = &mut slots[op.slot_idx];
            s.layer.rect = op.target_rect;
            if op.make_visible {
                s.layer.visible = true;
            }
            if op.was_move {
                s.layer.moves += 1;
            }
            s.layer.policy = policy;
            s.layer.sync_affinity(active_rois);
        }
        return Ok(t0.elapsed().as_micros() as u64);
    }

    // Batch failed: recover the ENTIRE list via verified `SetWindowPos` and sync true OS window state!
    *fallbacks_counter = fallbacks_counter.saturating_add(1);
    let mut any_failed = false;
    for op in ops {
        let swp_ok = SetWindowPos(
            op.hwnd,
            op.ins_after,
            op.x,
            op.y,
            op.w,
            op.h,
            op.flags,
        ) != 0;
        let s = &mut slots[op.slot_idx];
        let mut actual_rc: RECT = core::mem::zeroed();
        let got_rc = GetWindowRect(op.hwnd, &mut actual_rc) != 0;
        let actual_vis = IsWindowVisible(op.hwnd) != 0;
        if swp_ok && (!op.make_visible || actual_vis) {
            s.layer.rect = if got_rc {
                ScreenRect {
                    x: actual_rc.left,
                    y: actual_rc.top,
                    w: (actual_rc.right - actual_rc.left).max(1),
                    h: (actual_rc.bottom - actual_rc.top).max(1),
                }
            } else {
                op.target_rect
            };
            s.layer.visible = actual_vis;
            if op.was_move {
                s.layer.moves += 1;
            }
            s.layer.policy = policy;
            s.layer.sync_affinity(active_rois);
        } else {
            any_failed = true;
            if got_rc {
                s.layer.rect = ScreenRect {
                    x: actual_rc.left,
                    y: actual_rc.top,
                    w: (actual_rc.right - actual_rc.left).max(1),
                    h: (actual_rc.bottom - actual_rc.top).max(1),
                };
            }
            s.layer.visible = actual_vis;
        }
    }
    if any_failed {
        *failures_counter = failures_counter.saturating_add(1);
        return Err("GDI sprite batch placement failed after SetWindowPos recovery".into());
    }
    Ok(t0.elapsed().as_micros() as u64)
}

enum PoolItemPayload {
    CachedKey(String),
    Composite(Vec<u8>),
}

struct PoolItemSpec {
    key: String,
    sx: i32,
    sy: i32,
    w: i32,
    h: i32,
    payload: PoolItemPayload,
}

impl GdiSpritePoolLayer {
    fn new(layer_id: &str) -> Self {
        Self {
            layer_id: layer_id.to_string(),
            slots: Vec::new(),
            cpu_cache: HashMap::new(),
            overflow_scratch: Vec::new(),
            seq_gen: 1,
            tick: 0,
            rect: ScreenRect {
                x: 0,
                y: 0,
                w: 0,
                h: 0,
            },
            visible: false,
            policy: AffinityPolicy::AutoDisjoint,
            applied_affinity: 0,
            uploads: 0,
            uploaded_pixels: 0,
            moves: 0,
            mixed_upload_move_frames: 0,
            commits: 0,
            window_show_ops: 0,
            window_hide_ops: 0,
            window_move_ops: 0,
            defer_batch_us: 0,
            defer_batch_fallbacks: 0,
            defer_batch_failures: 0,
        }
    }

    fn primary_hwnd(&self) -> u64 {
        self.slots
            .first()
            .map(|s| s.layer.hwnd as usize as u64)
            .unwrap_or(0)
    }

    unsafe fn sync_affinity(&mut self, active_rois: &[CaptureRoiSpec]) {
        self.applied_affinity = resolve_geometric_affinity(self.policy, self.rect, active_rois);
        for s in &mut self.slots {
            s.layer.policy = self.policy;
            s.layer.sync_affinity(active_rois);
        }
    }

    unsafe fn set_visible(&mut self, visible: bool) {
        if !visible {
            for s in &mut self.slots {
                s.layer.set_visible(false);
            }
            self.visible = false;
        } else if !self.visible {
            // Slots with valid bitmaps remain controlled by `present_sprites`
            self.visible = true;
        }
    }

    unsafe fn move_to(
        &mut self,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        active_rois: &[CaptureRoiSpec],
    ) -> bool {
        let dx = x - self.rect.x;
        let dy = y - self.rect.y;
        if dx == 0 && dy == 0 {
            if w > 0 {
                self.rect.w = w;
            }
            if h > 0 {
                self.rect.h = h;
            }
            self.sync_affinity(active_rois);
            return true;
        }
        let mut ops: Vec<PendingSlotPlacement> = Vec::with_capacity(self.slots.len());
        for (si, s) in self.slots.iter().enumerate() {
            if s.layer.visible {
                let target_rect = ScreenRect {
                    x: s.layer.rect.x + dx,
                    y: s.layer.rect.y + dy,
                    w: s.layer.rect.w,
                    h: s.layer.rect.h,
                };
                ops.push(PendingSlotPlacement {
                    slot_idx: si,
                    hwnd: s.layer.hwnd,
                    ins_after: null_mut(),
                    target_rect,
                    x: target_rect.x,
                    y: target_rect.y,
                    w: 0,
                    h: 0,
                    flags: SWP_NOACTIVATE | SWP_NOSIZE | SWP_NOZORDER,
                    make_visible: false,
                    was_move: true,
                });
            }
        }
        if !ops.is_empty() {
            match commit_deferred_slot_placements(
                &mut self.slots,
                &ops,
                self.policy,
                active_rois,
                &mut self.defer_batch_fallbacks,
                &mut self.defer_batch_failures,
            ) {
                Ok(us) => {
                    self.defer_batch_us = us;
                    self.window_move_ops += ops.len() as u64;
                }
                Err(_) => return false,
            }
        }
        self.rect.x = x;
        self.rect.y = y;
        if w > 0 {
            self.rect.w = w;
        }
        if h > 0 {
            self.rect.h = h;
        }
        self.applied_affinity = resolve_geometric_affinity(self.policy, self.rect, active_rois);
        self.moves += 1;
        true
    }

    unsafe fn present_sprites<F>(
        &mut self,
        rect: ScreenRect,
        opacity: u8,
        visible: bool,
        policy: AffinityPolicy,
        placements: &[SpritePlacement],
        active_rois: &[CaptureRoiSpec],
        mut render_sprite: F,
    ) -> Result<(u64, bool), String>
    where
        F: FnMut(&str, i32, i32) -> Vec<u8>,
    {
        self.tick = self.tick.wrapping_add(1);
        let cur_tick = self.tick;
        self.rect = rect;
        self.policy = policy;
        self.applied_affinity = resolve_geometric_affinity(policy, rect, active_rois);

        // 1. Warm CPU sprite cache (0 rasterization on hit!)
        let mut valid_ps: Vec<&SpritePlacement> = Vec::with_capacity(placements.len());
        for p in placements {
            if p.w <= 0 || p.h <= 0 {
                continue;
            }
            let need_render = match self.cpu_cache.get(&p.key) {
                Some(c) => c.w != p.w || c.h != p.h,
                None => true,
            };
            if need_render {
                let mut bgra = render_sprite(&p.key, p.w, p.h);
                let expected = (p.w as usize) * (p.h as usize) * 4;
                if bgra.len() < expected {
                    bgra.resize(expected, 0);
                }
                self.cpu_cache.insert(
                    p.key.clone(),
                    CachedCpuSprite {
                        w: p.w,
                        h: p.h,
                        bgra,
                        last_used_tick: cur_tick,
                    },
                );
            } else if let Some(c) = self.cpu_cache.get_mut(&p.key) {
                c.last_used_tick = cur_tick;
            }
            valid_ps.push(p);
        }

        if self.cpu_cache.len() > MAX_CACHED_CPU_SPRITES {
            let mut stale: Vec<(u64, String)> = self
                .cpu_cache
                .iter()
                .filter(|(_, c)| c.last_used_tick != cur_tick)
                .map(|(k, c)| (c.last_used_tick, k.clone()))
                .collect();
            stale.sort_by_key(|(t, _)| *t);
            let drop_n = self.cpu_cache.len().saturating_sub(MAX_CACHED_CPU_SPRITES);
            for (_, k) in stale.into_iter().take(drop_n) {
                self.cpu_cache.remove(&k);
            }
        }

        if !visible || valid_ps.is_empty() {
            let mut dirty = false;
            for s in &mut self.slots {
                if s.layer.visible {
                    s.layer.set_visible(false);
                    self.window_hide_ops += 1;
                    dirty = true;
                }
            }
            self.visible = false;
            if dirty {
                self.commits += 1;
            }
            return Ok((0, dirty));
        }

        // 2. Build up to `MAX_GDI_SPRITE_SLOTS` slot items (compositing any overflow into the last slot)
        let mut items: Vec<PoolItemSpec> =
            Vec::with_capacity(valid_ps.len().min(MAX_GDI_SPRITE_SLOTS));
        if valid_ps.len() <= MAX_GDI_SPRITE_SLOTS {
            for p in &valid_ps {
                items.push(PoolItemSpec {
                    key: p.key.clone(),
                    sx: rect.x + p.x,
                    sy: rect.y + p.y,
                    w: p.w,
                    h: p.h,
                    payload: PoolItemPayload::CachedKey(p.key.clone()),
                });
            }
        } else {
            let direct_n = MAX_GDI_SPRITE_SLOTS - 1;
            for p in &valid_ps[..direct_n] {
                items.push(PoolItemSpec {
                    key: p.key.clone(),
                    sx: rect.x + p.x,
                    sy: rect.y + p.y,
                    w: p.w,
                    h: p.h,
                    payload: PoolItemPayload::CachedKey(p.key.clone()),
                });
            }
            let tail = &valid_ps[direct_n..];
            let mut min_x = i32::MAX;
            let mut min_y = i32::MAX;
            let mut max_x = i32::MIN;
            let mut max_y = i32::MIN;
            for p in tail {
                min_x = min_x.min(p.x);
                min_y = min_y.min(p.y);
                max_x = max_x.max(p.x + p.w);
                max_y = max_y.max(p.y + p.h);
            }
            let cw = (max_x - min_x).max(1);
            let ch = (max_y - min_y).max(1);
            let mut comp_key = format!("__ovf:{cw}x{ch}");
            for p in tail {
                comp_key.push('|');
                comp_key.push_str(&p.key);
                comp_key.push('@');
                comp_key.push_str(&(p.x - min_x).to_string());
                comp_key.push(',');
                comp_key.push_str(&(p.y - min_y).to_string());
            }
            let needed = (cw as usize) * (ch as usize) * 4;
            if self.overflow_scratch.len() != needed {
                self.overflow_scratch.resize(needed, 0);
            } else {
                self.overflow_scratch.fill(0);
            }
            for p in tail {
                if let Some(sp) = self.cpu_cache.get(&p.key) {
                    blit_premul_over(
                        &mut self.overflow_scratch,
                        cw,
                        ch,
                        &sp.bgra,
                        p.w,
                        p.h,
                        p.x - min_x,
                        p.y - min_y,
                    );
                }
            }
            items.push(PoolItemSpec {
                key: comp_key,
                sx: rect.x + min_x,
                sy: rect.y + min_y,
                w: cw,
                h: ch,
                payload: PoolItemPayload::Composite(self.overflow_scratch.clone()),
            });
        }

        // 3. Two-pass persistent slot assignment (Pass 1: exact bitmap cache hit -> 0 upload!)
        let mut slot_taken = vec![false; self.slots.len()];
        let mut assigned_slot: Vec<Option<usize>> = vec![None; items.len()];

        for (i, item) in items.iter().enumerate() {
            // Prefer already-visible matching slot first, then warm hidden matching slot
            let mut best_hit: Option<usize> = None;
            for (si, s) in self.slots.iter().enumerate() {
                if slot_taken[si] {
                    continue;
                }
                if s.cached_key == item.key
                    && s.cached_w == item.w
                    && s.cached_h == item.h
                    && s.cached_opacity == opacity
                {
                    best_hit = Some(si);
                    if s.layer.visible {
                        break;
                    }
                }
            }
            if let Some(si) = best_hit {
                slot_taken[si] = true;
                assigned_slot[i] = Some(si);
            }
        }

        // Pass 2: assign cache misses to idle hidden slots, lazily created slots, or oldest unused slot
        for slot_opt in &mut assigned_slot {
            if slot_opt.is_some() {
                continue;
            }
            // Prefer a hidden untaken slot without a recent hit, or lazily create a new slot
            let hidden_free = self
                .slots
                .iter()
                .enumerate()
                .filter(|(si, s)| !slot_taken[*si] && !s.layer.visible)
                .min_by_key(|(_, s)| s.last_used_tick)
                .map(|(si, _)| si);
            let chosen = if self.slots.len() < MAX_GDI_SPRITE_SLOTS && hidden_free.is_none() {
                let idx = self.slots.len();
                let gl = GdiLayer::create(&format!("{}_sp{idx}", self.layer_id))?;
                self.slots.push(GdiSpriteSlot {
                    layer: gl,
                    cached_key: String::new(),
                    cached_w: 0,
                    cached_h: 0,
                    cached_opacity: 0,
                    last_used_tick: 0,
                });
                slot_taken.push(true);
                idx
            } else if let Some(h_si) = hidden_free {
                // If we still have room to lazily allocate and `h_si` holds a warm cached sprite from
                // the last ~120 frames, allocate a fresh slot so rotating back into FOV is 0-upload!
                if self.slots.len() < MAX_GDI_SPRITE_SLOTS
                    && !self.slots[h_si].cached_key.is_empty()
                    && cur_tick.saturating_sub(self.slots[h_si].last_used_tick) <= 180
                {
                    let idx = self.slots.len();
                    let gl = GdiLayer::create(&format!("{}_sp{idx}", self.layer_id))?;
                    self.slots.push(GdiSpriteSlot {
                        layer: gl,
                        cached_key: String::new(),
                        cached_w: 0,
                        cached_h: 0,
                        cached_opacity: 0,
                        last_used_tick: 0,
                    });
                    slot_taken.push(true);
                    idx
                } else {
                    slot_taken[h_si] = true;
                    h_si
                }
            } else {
                let evict_si = self
                    .slots
                    .iter()
                    .enumerate()
                    .filter(|(si, _)| !slot_taken[*si])
                    .min_by_key(|(_, s)| s.last_used_tick)
                    .map(|(si, _)| si)
                    .ok_or("No GDI sprite slot available")?;
                slot_taken[evict_si] = true;
                evict_si
            };
            *slot_opt = Some(chosen);
        }

        // 4. Hide any previously visible slots not used on this frame
        let mut dirty = false;
        for (si, s) in self.slots.iter_mut().enumerate() {
            if !slot_taken.get(si).copied().unwrap_or(false) && s.layer.visible {
                s.layer.set_visible(false);
                self.window_hide_ops += 1;
                dirty = true;
            }
        }

        // 5. Upload cache-miss bitmaps & collect pure coordinate translations for atomic DeferWindowPos
        let mut new_uploads = 0u64;
        let mut any_moved = false;
        let mut frame_shows = 0u64;
        let mut frame_moves = 0u64;
        let mut pending_moves: Vec<PendingSlotPlacement> = Vec::with_capacity(items.len());

        for (i, item) in items.iter().enumerate() {
            let si = assigned_slot[i].unwrap();
            let dst_rect = ScreenRect {
                x: item.sx,
                y: item.sy,
                w: item.w,
                h: item.h,
            };
            let s = &mut self.slots[si];
            s.last_used_tick = cur_tick;
            s.layer.policy = policy;

            let is_hit = s.cached_key == item.key
                && s.cached_w == item.w
                && s.cached_h == item.h
                && s.cached_opacity == opacity
                && s.layer.uploaded_seq != 0;

            if !is_hit {
                let was_vis_before = s.layer.visible;
                self.seq_gen = self.seq_gen.wrapping_add(1).max(1);
                let seq = self.seq_gen;
                let bgra_slice: &[u8] = match &item.payload {
                    PoolItemPayload::CachedKey(k) => self
                        .cpu_cache
                        .get(k)
                        .map(|c| c.bgra.as_slice())
                        .ok_or("Cached sprite missing")?,
                    PoolItemPayload::Composite(buf) => buf.as_slice(),
                };
                s.layer.upsert(
                    dst_rect,
                    opacity,
                    true,
                    policy,
                    bgra_slice,
                    seq,
                    active_rois,
                )?;
                s.cached_key = item.key.clone();
                s.cached_w = item.w;
                s.cached_h = item.h;
                s.cached_opacity = opacity;
                self.uploads += 1;
                self.uploaded_pixels += (item.w.max(0) as u64) * (item.h.max(0) as u64);
                if !was_vis_before {
                    self.window_show_ops += 1;
                }
                new_uploads += 1;
                dirty = true;
            } else {
                let prev_rc = s.layer.rect;
                if !s.layer.visible {
                    // Stage atomic move + show via `SWP_SHOWWINDOW` inside `DeferWindowPos`
                    // without mutating `s.layer.rect` or `s.layer.visible` until batch succeeds!
                    pending_moves.push(PendingSlotPlacement {
                        slot_idx: si,
                        hwnd: s.layer.hwnd,
                        ins_after: HWND_TOPMOST,
                        target_rect: dst_rect,
                        x: dst_rect.x,
                        y: dst_rect.y,
                        w: dst_rect.w,
                        h: dst_rect.h,
                        flags: SWP_NOACTIVATE | SWP_SHOWWINDOW,
                        make_visible: true,
                        was_move: false,
                    });
                    frame_shows += 1;
                } else if prev_rc.x != dst_rect.x || prev_rc.y != dst_rect.y {
                    pending_moves.push(PendingSlotPlacement {
                        slot_idx: si,
                        hwnd: s.layer.hwnd,
                        ins_after: null_mut(),
                        target_rect: dst_rect,
                        x: dst_rect.x,
                        y: dst_rect.y,
                        w: 0,
                        h: 0,
                        flags: SWP_NOACTIVATE | SWP_NOSIZE | SWP_NOZORDER,
                        make_visible: false,
                        was_move: true,
                    });
                    frame_moves += 1;
                } else {
                    s.layer.sync_affinity(active_rois);
                }
            }
        }

        if !pending_moves.is_empty() {
            let batch_us = commit_deferred_slot_placements(
                &mut self.slots,
                &pending_moves,
                policy,
                active_rois,
                &mut self.defer_batch_fallbacks,
                &mut self.defer_batch_failures,
            )?;
            self.defer_batch_us = batch_us;
            self.window_show_ops += frame_shows;
            self.window_move_ops += frame_moves;
            any_moved = true;
            dirty = true;
        } else {
            self.defer_batch_us = 0;
        }

        self.visible = true;
        if dirty {
            self.commits += 1;
            if any_moved && new_uploads == 0 {
                self.moves += 1;
            } else if any_moved && new_uploads > 0 {
                self.mixed_upload_move_frames += 1;
            }
        }
        if let Some(first_s) = self.slots.iter().find(|s| s.layer.visible) {
            self.applied_affinity = first_s.layer.applied_affinity;
        }
        Ok((new_uploads, dirty))
    }
}

fn blit_premul_over(
    dst: &mut [u8],
    dst_w: i32,
    dst_h: i32,
    src: &[u8],
    src_w: i32,
    src_h: i32,
    ox: i32,
    oy: i32,
) {
    let lw = dst_w as usize;
    let sw = src_w as usize;
    if src.len() < sw * (src_h as usize) * 4 {
        return;
    }
    for sy in 0..src_h {
        let dy = oy + sy;
        if dy < 0 || dy >= dst_h {
            continue;
        }
        let dy_u = dy as usize;
        let sy_u = sy as usize;
        for sx in 0..src_w {
            let dx = ox + sx;
            if dx < 0 || dx >= dst_w {
                continue;
            }
            let so = (sy_u * sw + (sx as usize)) * 4;
            let sa = src[so + 3] as u32;
            if sa == 0 {
                continue;
            }
            let doff = (dy_u * lw + (dx as usize)) * 4;
            if sa == 255 {
                dst[doff..doff + 4].copy_from_slice(&src[so..so + 4]);
            } else {
                let inv = 255 - sa;
                for ch in 0..4 {
                    let dst_v = dst[doff + ch] as u32;
                    let out_v = src[so + ch] as u32 + ((dst_v * inv + 127) / 255);
                    dst[doff + ch] = out_v.min(255) as u8;
                }
            }
        }
    }
}

enum LayerImpl {
    DComp(DCompLayer),
    DCompSprite(DCompSpriteLayer),
    Gdi(GdiLayer),
    GdiSpritePool(GdiSpritePoolLayer),
}

impl LayerImpl {
    fn hwnd_u64(&self) -> u64 {
        match self {
            Self::DComp(l) => l.hwnd as usize as u64,
            Self::DCompSprite(l) => l.hwnd as usize as u64,
            Self::Gdi(l) => l.hwnd as usize as u64,
            Self::GdiSpritePool(l) => l.primary_hwnd(),
        }
    }
    fn visible(&self) -> bool {
        match self {
            Self::DComp(l) => l.visible,
            Self::DCompSprite(l) => l.visible,
            Self::Gdi(l) => l.visible,
            Self::GdiSpritePool(l) => l.visible,
        }
    }
    fn rect(&self) -> ScreenRect {
        match self {
            Self::DComp(l) => l.rect,
            Self::DCompSprite(l) => l.rect,
            Self::Gdi(l) => l.rect,
            Self::GdiSpritePool(l) => l.rect,
        }
    }
    fn applied_affinity(&self) -> u32 {
        match self {
            Self::DComp(l) => l.applied_affinity,
            Self::DCompSprite(l) => l.applied_affinity,
            Self::Gdi(l) => l.applied_affinity,
            Self::GdiSpritePool(l) => l.applied_affinity,
        }
    }
    fn uploads(&self) -> u64 {
        match self {
            Self::DComp(l) => l.uploads,
            Self::DCompSprite(l) => l.uploads,
            Self::Gdi(l) => l.uploads,
            Self::GdiSpritePool(l) => l.uploads,
        }
    }
    fn moves(&self) -> u64 {
        match self {
            Self::DComp(l) => l.moves,
            Self::DCompSprite(l) => l.moves,
            Self::Gdi(l) => l.moves,
            Self::GdiSpritePool(l) => l.moves,
        }
    }
    fn commits(&self) -> u64 {
        match self {
            Self::DComp(l) => l.commits,
            Self::DCompSprite(l) => l.commits,
            Self::Gdi(l) => l.uploads + l.moves,
            Self::GdiSpritePool(l) => l.commits,
        }
    }
    fn backend_name(&self) -> &'static str {
        match self {
            Self::DComp(_) => "dcomp_d3d11",
            Self::DCompSprite(l) => {
                if l.force_ws_ex_layered {
                    "dcomp_layered"
                } else {
                    "dcomp_sprite"
                }
            }
            Self::Gdi(_) => "gdi_layered",
            Self::GdiSpritePool(_) => "gdi_sprite_pool",
        }
    }
    fn is_same_seq_and_size(&self, rect: ScreenRect, opacity: u8, seq: u64) -> bool {
        if seq == 0 {
            return false;
        }
        match self {
            Self::DComp(l) => {
                l.uploaded_seq == seq
                    && l.rect.w == rect.w
                    && l.rect.h == rect.h
                    && l.opacity == opacity
            }
            Self::DCompSprite(_) | Self::GdiSpritePool(_) => false,
            Self::Gdi(l) => {
                l.uploaded_seq == seq
                    && l.rect.w == rect.w
                    && l.rect.h == rect.h
                    && l.opacity == opacity
            }
        }
    }
}

pub struct UpsertOutcome {
    pub hwnd: u64,
    pub effective_affinity: u32,
    pub uploaded: bool,
    pub backend: &'static str,
}

pub struct SpritePresentOutcome {
    pub hwnd: u64,
    pub effective_affinity: u32,
    pub new_uploads: u64,
    pub new_commit: bool,
    pub total_uploads: u64,
    pub total_moves: u64,
    pub total_commits: u64,
    pub total_gdi_batches: u64,
    pub total_dcomp_real_commits: u64,
    pub total_mixed_upload_move_frames: u64,
    pub total_uploaded_pixels: u64,
    pub total_window_show_ops: u64,
    pub total_window_hide_ops: u64,
    pub total_window_move_ops: u64,
    pub defer_batch_us: u64,
    pub defer_batch_fallbacks: u64,
    pub defer_batch_failures: u64,
    pub dcomp_device_alive: bool,
    pub backend: &'static str,
}

pub struct NativeCompositor {
    layers: HashMap<String, LayerImpl>,
    active_rois: Vec<CaptureRoiSpec>,
    preferred_mode: CompositorBackendMode,
    dcomp: Option<DCompContext>,
    dcomp_init_error: Option<String>,
    gdi_single_cache: HashMap<String, CachedCpuSprite>,
    gdi_single_tick: u64,
    gdi_sprite_scratch: Vec<u8>,
    gdi_sprite_seq: u64,
    gdi_single_rel_sig: u64,
}

impl Default for NativeCompositor {
    fn default() -> Self {
        Self::new()
    }
}

impl NativeCompositor {
    pub fn new() -> Self {
        Self::with_mode(CompositorBackendMode::Auto)
    }

    pub fn with_mode(mode: CompositorBackendMode) -> Self {
        // Only initialize hardware D3D11 + DirectComposition COM context when explicitly requested!
        // Default `Auto` / `GdiLayered` / `GdiSingle` keep `self.dcomp = None` (`0` D3D11 devices).
        let (dcomp, err) = if !mode.uses_dcomp() {
            (None, None)
        } else {
            match DCompContext::try_new() {
                Ok(c) => (Some(c), None),
                Err(e) => (None, Some(e)),
            }
        };
        Self {
            layers: HashMap::new(),
            active_rois: Vec::new(),
            preferred_mode: mode,
            dcomp,
            dcomp_init_error: err,
            gdi_single_cache: HashMap::new(),
            gdi_single_tick: 0,
            gdi_sprite_scratch: Vec::new(),
            gdi_sprite_seq: 1,
            gdi_single_rel_sig: 0,
        }
    }

    pub fn active_backend_name(&self) -> &'static str {
        if self.want_dcomp() {
            if self.preferred_mode == CompositorBackendMode::DCompLayered {
                "dcomp_layered"
            } else {
                "dcomp_d3d11"
            }
        } else if self.preferred_mode == CompositorBackendMode::GdiSingle {
            "gdi_single"
        } else {
            "gdi_layered"
        }
    }

    pub fn dcomp_init_error(&self) -> Option<&str> {
        self.dcomp_init_error.as_deref()
    }

    /// Switch backend dynamically (destroys existing HWNDs so they recreate cleanly on the new backend).
    pub fn set_backend_mode(&mut self, mode: CompositorBackendMode) -> bool {
        if mode == self.preferred_mode {
            return false;
        }
        self.layers.clear();
        self.gdi_single_rel_sig = 0;
        self.preferred_mode = mode;
        if !mode.uses_dcomp() {
            self.dcomp = None;
            self.dcomp_init_error = None;
        } else if self.dcomp.is_none() {
            match DCompContext::try_new() {
                Ok(c) => {
                    self.dcomp = Some(c);
                    self.dcomp_init_error = None;
                }
                Err(e) => {
                    self.dcomp = None;
                    self.dcomp_init_error = Some(e);
                }
            }
        }
        true
    }

    pub fn set_capture_rois(&mut self, rois: Vec<CaptureRoiSpec>) {
        if self.active_rois.len() == rois.len()
            && self.active_rois.iter().zip(rois.iter()).all(|(a, b)| {
                a.roi_id == b.roi_id && a.x == b.x && a.y == b.y && a.w == b.w && a.h == b.h
            })
        {
            return;
        }
        self.active_rois = rois;
        unsafe {
            for layer in self.layers.values_mut() {
                match layer {
                    LayerImpl::DComp(l) => l.sync_affinity(&self.active_rois),
                    LayerImpl::DCompSprite(l) => l.sync_affinity(&self.active_rois),
                    LayerImpl::Gdi(l) => l.sync_affinity(&self.active_rois),
                    LayerImpl::GdiSpritePool(l) => l.sync_affinity(&self.active_rois),
                }
            }
        }
    }

    fn want_dcomp(&self) -> bool {
        self.preferred_mode.uses_dcomp() && self.dcomp.is_some()
    }

    /// Direct in-process presentation API used by Phase C (`PlayAssistant.exe`) with zero IPC!
    pub fn upsert_bgra_bytes(
        &mut self,
        layer_id: &str,
        rect: ScreenRect,
        opacity: u8,
        visible: bool,
        policy: AffinityPolicy,
        bgra_premul: &[u8],
        seq: u64,
    ) -> Result<UpsertOutcome, String> {
        if !rect.is_valid() {
            return Err("Invalid layer dimensions".into());
        }
        let payload_len = (rect.w as usize) * (rect.h as usize) * 4;
        if bgra_premul.len() < payload_len {
            return Err("BGRA buffer shorter than rect dimensions".into());
        }
        let gdi_name = if self.preferred_mode == CompositorBackendMode::GdiSingle {
            "gdi_single"
        } else {
            "gdi_layered"
        };
        unsafe {
            if matches!(
                self.layers.get(layer_id),
                Some(LayerImpl::DCompSprite(_) | LayerImpl::GdiSpritePool(_))
            ) {
                self.layers.remove(layer_id);
            }
            if !self.layers.contains_key(layer_id) {
                let created = if self.want_dcomp() {
                    let want_layered = self.preferred_mode == CompositorBackendMode::DCompLayered
                        || dcomp::layer_needs_2d_wheel_passthrough(layer_id);
                    let ctx = self.dcomp.as_ref().unwrap();
                    match DCompLayer::create_with_layered_flag(ctx, layer_id, want_layered) {
                        Ok(dl) => LayerImpl::DComp(dl),
                        Err(e) => {
                            self.dcomp_init_error = Some(e);
                            LayerImpl::Gdi(GdiLayer::create(layer_id)?)
                        }
                    }
                } else {
                    LayerImpl::Gdi(GdiLayer::create(layer_id)?)
                };
                self.layers.insert(layer_id.to_string(), created);
            }

            let dcomp_tag = if self.preferred_mode == CompositorBackendMode::DCompLayered {
                "dcomp_layered"
            } else {
                "dcomp_d3d11"
            };
            let dcomp_failed = match self.layers.get_mut(layer_id).unwrap() {
                LayerImpl::DComp(dl) => {
                    if let Some(ref ctx) = self.dcomp {
                        match dl.upsert(
                            ctx,
                            rect,
                            opacity,
                            visible,
                            policy,
                            bgra_premul,
                            seq,
                            &self.active_rois,
                        ) {
                            Ok(uploaded) => {
                                return Ok(UpsertOutcome {
                                    hwnd: dl.hwnd as usize as u64,
                                    effective_affinity: dl.applied_affinity,
                                    uploaded,
                                    backend: dcomp_tag,
                                });
                            }
                            Err(e) => Some(e),
                        }
                    } else {
                        Some("DCompContext unavailable".into())
                    }
                }
                LayerImpl::DCompSprite(_) | LayerImpl::GdiSpritePool(_) => {
                    Some("Layer type mismatch".into())
                }
                LayerImpl::Gdi(gl) => {
                    let uploaded = gl.upsert(
                        rect,
                        opacity,
                        visible,
                        policy,
                        bgra_premul,
                        seq,
                        &self.active_rois,
                    )?;
                    return Ok(UpsertOutcome {
                        hwnd: gl.hwnd as usize as u64,
                        effective_affinity: gl.applied_affinity,
                        uploaded,
                        backend: gdi_name,
                    });
                }
            };

            // Automatic seamless recovery: if DirectComposition device was lost/reset, drop to GDI!
            if let Some(err_msg) = dcomp_failed {
                self.dcomp_init_error = Some(err_msg);
                self.layers.remove(layer_id);
                let mut gl = GdiLayer::create(layer_id)?;
                let uploaded = gl.upsert(
                    rect,
                    opacity,
                    visible,
                    policy,
                    bgra_premul,
                    seq,
                    &self.active_rois,
                )?;
                let outcome = UpsertOutcome {
                    hwnd: gl.hwnd as usize as u64,
                    effective_affinity: gl.applied_affinity,
                    uploaded,
                    backend: gdi_name,
                };
                self.layers.insert(layer_id.to_string(), LayerImpl::Gdi(gl));
                return Ok(outcome);
            }
            unreachable!()
        }
    }

    /// Multi-Backend Zero-Upload Sprite Presenter (`v4.8.23`):
    /// - `Auto` / `GdiLayered` (`gdi_sprite_pool`, default): Zero-D3D11 / Zero-DComp Win32
    ///   `WS_EX_LAYERED | WS_EX_TRANSPARENT` per-sprite pool (`UpdateLayeredWindow` once per unique
    ///   sprite, `BeginDeferWindowPos` 0-upload motion during 60 FPS rotation!).
    /// - `GdiSingle` (`gdi_single`): Single tight-bounding-box `WS_EX_LAYERED` HWND with CPU sprite
    ///   cache and 0-upload `SetWindowPos` translation when relative marker layout is unchanged.
    /// - `DCompLayered` / `DCompD3D11`: DirectComposition `IDCompositionSurface` child visuals.
    pub fn present_sprites<F>(
        &mut self,
        layer_id: &str,
        rect: ScreenRect,
        opacity: u8,
        visible: bool,
        policy: AffinityPolicy,
        placements: &[SpritePlacement],
        mut render_sprite: F,
    ) -> Result<SpritePresentOutcome, String>
    where
        F: FnMut(&str, i32, i32) -> Vec<u8>,
    {
        if !rect.is_valid() {
            return Err("Invalid sprite layer dimensions".into());
        }
        unsafe {
            if self.want_dcomp() {
                let want_layered = self.preferred_mode == CompositorBackendMode::DCompLayered
                    || dcomp::layer_needs_2d_wheel_passthrough(layer_id);
                let needs_recreate = match self.layers.get(layer_id) {
                    Some(LayerImpl::DCompSprite(sl)) => sl.force_ws_ex_layered != want_layered,
                    _ => true,
                };
                if needs_recreate {
                    self.layers.remove(layer_id);
                    let ctx = self.dcomp.as_ref().unwrap();
                    match DCompSpriteLayer::create_with_layered_flag(ctx, layer_id, want_layered) {
                        Ok(sl) => {
                            self.layers
                                .insert(layer_id.to_string(), LayerImpl::DCompSprite(sl));
                        }
                        Err(e) => {
                            self.dcomp_init_error = Some(e);
                        }
                    }
                }

                if let (Some(LayerImpl::DCompSprite(sl)), Some(ref ctx)) =
                    (self.layers.get_mut(layer_id), &self.dcomp)
                {
                    match sl.present_sprites(
                        ctx,
                        rect,
                        visible,
                        policy,
                        placements,
                        &self.active_rois,
                        &mut render_sprite,
                    ) {
                        Ok((new_uploads, dirty)) => {
                            return Ok(SpritePresentOutcome {
                                hwnd: sl.hwnd as usize as u64,
                                effective_affinity: sl.applied_affinity,
                                new_uploads,
                                new_commit: dirty,
                                total_uploads: sl.uploads,
                                total_moves: sl.moves,
                                total_commits: sl.commits,
                                total_gdi_batches: 0,
                                total_dcomp_real_commits: sl.commits,
                                total_mixed_upload_move_frames: 0,
                                total_uploaded_pixels: 0,
                                total_window_show_ops: 0,
                                total_window_hide_ops: 0,
                                total_window_move_ops: sl.moves,
                                defer_batch_us: 0,
                                defer_batch_fallbacks: 0,
                                defer_batch_failures: 0,
                                dcomp_device_alive: true,
                                backend: if sl.force_ws_ex_layered {
                                    "dcomp_layered"
                                } else {
                                    "dcomp_sprite"
                                },
                            });
                        }
                        Err(e) => {
                            self.dcomp_init_error = Some(e);
                            self.layers.remove(layer_id);
                        }
                    }
                }
            }

            // Default `Auto` / `GdiLayered` path: Zero-D3D11 / Zero-DComp Per-Sprite Layered Pool
            if self.preferred_mode != CompositorBackendMode::GdiSingle {
                if !matches!(self.layers.get(layer_id), Some(LayerImpl::GdiSpritePool(_))) {
                    self.layers.remove(layer_id);
                    self.layers.insert(
                        layer_id.to_string(),
                        LayerImpl::GdiSpritePool(GdiSpritePoolLayer::new(layer_id)),
                    );
                }
                let dcomp_alive = self.dcomp.is_some();
                let LayerImpl::GdiSpritePool(pool) = self.layers.get_mut(layer_id).unwrap() else {
                    unreachable!()
                };
                let (new_uploads, dirty) = pool.present_sprites(
                    rect,
                    opacity,
                    visible,
                    policy,
                    placements,
                    &self.active_rois,
                    &mut render_sprite,
                )?;
                return Ok(SpritePresentOutcome {
                    hwnd: pool.primary_hwnd(),
                    effective_affinity: pool.applied_affinity,
                    new_uploads,
                    new_commit: dirty,
                    total_uploads: pool.uploads,
                    total_moves: pool.moves,
                    total_commits: pool.commits,
                    total_gdi_batches: pool.commits,
                    total_dcomp_real_commits: 0,
                    total_mixed_upload_move_frames: pool.mixed_upload_move_frames,
                    total_uploaded_pixels: pool.uploaded_pixels,
                    total_window_show_ops: pool.window_show_ops,
                    total_window_hide_ops: pool.window_hide_ops,
                    total_window_move_ops: pool.window_move_ops,
                    defer_batch_us: pool.defer_batch_us,
                    defer_batch_fallbacks: pool.defer_batch_fallbacks,
                    defer_batch_failures: pool.defer_batch_failures,
                    dcomp_device_alive: dcomp_alive,
                    backend: "gdi_sprite_pool",
                });
            }

            // `GdiSingle` A/B path: 1 tight-bounding-box `WS_EX_LAYERED` HWND with cached CPU sprites
            // and 0-upload `SetWindowPos` translation when relative layout is unchanged.
            self.gdi_single_tick = self.gdi_single_tick.wrapping_add(1);
            let cur_tick = self.gdi_single_tick;
            let mut min_x = i32::MAX;
            let mut min_y = i32::MAX;
            let mut max_x = i32::MIN;
            let mut max_y = i32::MIN;
            let mut valid_cnt = 0usize;
            for p in placements {
                if p.w <= 0 || p.h <= 0 {
                    continue;
                }
                let need_render = match self.gdi_single_cache.get(&p.key) {
                    Some(c) => c.w != p.w || c.h != p.h,
                    None => true,
                };
                if need_render {
                    let mut bgra = render_sprite(&p.key, p.w, p.h);
                    let exp = (p.w as usize) * (p.h as usize) * 4;
                    if bgra.len() < exp {
                        bgra.resize(exp, 0);
                    }
                    self.gdi_single_cache.insert(
                        p.key.clone(),
                        CachedCpuSprite {
                            w: p.w,
                            h: p.h,
                            bgra,
                            last_used_tick: cur_tick,
                        },
                    );
                } else if let Some(c) = self.gdi_single_cache.get_mut(&p.key) {
                    c.last_used_tick = cur_tick;
                }
                min_x = min_x.min(p.x.max(0));
                min_y = min_y.min(p.y.max(0));
                max_x = max_x.max((p.x + p.w).min(rect.w));
                max_y = max_y.max((p.y + p.h).min(rect.h));
                valid_cnt += 1;
            }
            if self.gdi_single_cache.len() > MAX_CACHED_CPU_SPRITES {
                let mut stale: Vec<(u64, String)> = self
                    .gdi_single_cache
                    .iter()
                    .filter(|(_, c)| c.last_used_tick != cur_tick)
                    .map(|(k, c)| (c.last_used_tick, k.clone()))
                    .collect();
                stale.sort_by_key(|(t, _)| *t);
                let drop_n = self.gdi_single_cache.len().saturating_sub(MAX_CACHED_CPU_SPRITES);
                for (_, k) in stale.into_iter().take(drop_n) {
                    self.gdi_single_cache.remove(&k);
                }
            }

            if !matches!(self.layers.get(layer_id), Some(LayerImpl::Gdi(_))) {
                self.layers.remove(layer_id);
                self.gdi_single_rel_sig = 0;
                self.layers
                    .insert(layer_id.to_string(), LayerImpl::Gdi(GdiLayer::create(layer_id)?));
            }
            if !visible || valid_cnt == 0 || max_x <= min_x || max_y <= min_y {
                let dcomp_alive = self.dcomp.is_some();
                let LayerImpl::Gdi(gl) = self.layers.get_mut(layer_id).unwrap() else {
                    unreachable!()
                };
                let was_vis = gl.visible;
                gl.set_visible(false);
                return Ok(SpritePresentOutcome {
                    hwnd: gl.hwnd as usize as u64,
                    effective_affinity: gl.applied_affinity,
                    new_uploads: 0,
                    new_commit: was_vis,
                    total_uploads: gl.uploads,
                    total_moves: gl.moves,
                    total_commits: gl.uploads + gl.moves,
                    total_gdi_batches: gl.uploads + gl.moves,
                    total_dcomp_real_commits: 0,
                    total_mixed_upload_move_frames: 0,
                    total_uploaded_pixels: 0,
                    total_window_show_ops: 0,
                    total_window_hide_ops: u64::from(was_vis),
                    total_window_move_ops: gl.moves,
                    defer_batch_us: 0,
                    defer_batch_fallbacks: 0,
                    defer_batch_failures: 0,
                    dcomp_device_alive: dcomp_alive,
                    backend: "gdi_single",
                });
            }

            let tw = (max_x - min_x).max(1);
            let th = (max_y - min_y).max(1);
            let tight_rect = ScreenRect {
                x: rect.x + min_x,
                y: rect.y + min_y,
                w: tw,
                h: th,
            };
            let mut rel_sig: u64 = 0xcbf29ce484222325
                ^ ((tw as u64) << 32)
                ^ ((th as u64) << 16)
                ^ (opacity as u64);
            for p in placements {
                if p.w <= 0 || p.h <= 0 {
                    continue;
                }
                for b in p.key.as_bytes() {
                    rel_sig = (rel_sig ^ (*b as u64)).wrapping_mul(0x100000001b3);
                }
                rel_sig = (rel_sig ^ ((p.x - min_x) as i64 as u64)).wrapping_mul(0x100000001b3);
                rel_sig = (rel_sig ^ ((p.y - min_y) as i64 as u64)).wrapping_mul(0x100000001b3);
            }

            if rel_sig != self.gdi_single_rel_sig {
                let needed = (tw as usize) * (th as usize) * 4;
                if self.gdi_sprite_scratch.len() != needed {
                    self.gdi_sprite_scratch.resize(needed, 0);
                } else {
                    self.gdi_sprite_scratch.fill(0);
                }
                for p in placements {
                    if p.w <= 0 || p.h <= 0 {
                        continue;
                    }
                    if let Some(sp) = self.gdi_single_cache.get(&p.key) {
                        blit_premul_over(
                            &mut self.gdi_sprite_scratch,
                            tw,
                            th,
                            &sp.bgra,
                            p.w,
                            p.h,
                            p.x - min_x,
                            p.y - min_y,
                        );
                    }
                }
                self.gdi_single_rel_sig = rel_sig;
                self.gdi_sprite_seq = self.gdi_sprite_seq.wrapping_add(1).max(1);
            }

            let seq = self.gdi_sprite_seq;
            let dcomp_alive = self.dcomp.is_some();
            let LayerImpl::Gdi(gl) = self.layers.get_mut(layer_id).unwrap() else {
                unreachable!()
            };
            let prev_moves = gl.moves;
            let uploaded = gl.upsert(
                tight_rect,
                opacity,
                visible,
                policy,
                &self.gdi_sprite_scratch,
                seq,
                &self.active_rois,
            )?;
            let moved_only = !uploaded && gl.moves > prev_moves;
            Ok(SpritePresentOutcome {
                hwnd: gl.hwnd as usize as u64,
                effective_affinity: gl.applied_affinity,
                new_uploads: u64::from(uploaded),
                new_commit: uploaded || moved_only,
                total_uploads: gl.uploads,
                total_moves: gl.moves,
                total_commits: gl.uploads + gl.moves,
                total_gdi_batches: gl.uploads + gl.moves,
                total_dcomp_real_commits: 0,
                total_mixed_upload_move_frames: 0,
                total_uploaded_pixels: if uploaded {
                    (tw.max(0) as u64) * (th.max(0) as u64)
                } else {
                    0
                },
                total_window_show_ops: 0,
                total_window_hide_ops: 0,
                total_window_move_ops: gl.moves,
                defer_batch_us: 0,
                defer_batch_fallbacks: 0,
                defer_batch_failures: 0,
                dcomp_device_alive: dcomp_alive,
                backend: "gdi_single",
            })
        }
    }

    pub fn upsert_from_shm(
        &mut self,
        layer_id: &str,
        rect: ScreenRect,
        opacity: u8,
        visible: bool,
        policy: AffinityPolicy,
        shm_name: &str,
        seq: u64,
    ) -> Result<UpsertOutcome, String> {
        if !rect.is_valid() {
            return Err("Invalid layer dimensions".into());
        }
        unsafe {
            if let Some(existing) = self.layers.get_mut(layer_id) {
                if existing.is_same_seq_and_size(rect, opacity, seq) {
                    match existing {
                        LayerImpl::DComp(dl) => {
                            dl.policy = policy;
                            dl.move_to(rect.x, rect.y, rect.w, rect.h, &self.active_rois);
                            dl.set_visible(visible);
                        }
                        LayerImpl::DCompSprite(sl) => {
                            sl.policy = policy;
                            sl.move_to(rect.x, rect.y, rect.w, rect.h, &self.active_rois);
                            sl.set_visible(visible);
                        }
                        LayerImpl::Gdi(gl) => {
                            gl.policy = policy;
                            gl.move_to(rect.x, rect.y, rect.w, rect.h, &self.active_rois);
                            gl.set_visible(visible);
                        }
                        LayerImpl::GdiSpritePool(pl) => {
                            pl.policy = policy;
                            pl.move_to(rect.x, rect.y, rect.w, rect.h, &self.active_rois);
                            pl.set_visible(visible);
                        }
                    }
                    return Ok(UpsertOutcome {
                        hwnd: existing.hwnd_u64(),
                        effective_affinity: existing.applied_affinity(),
                        uploaded: false,
                        backend: existing.backend_name(),
                    });
                }
            }

            let payload_len = (rect.w as usize) * (rect.h as usize) * 4;
            let wide_name: Vec<u16> = OsStr::new(shm_name)
                .encode_wide()
                .chain(core::iter::once(0))
                .collect();
            let h_map = OpenFileMappingW(FILE_MAP_READ, 0, wide_name.as_ptr());
            if h_map.is_null() {
                return Err(format!("OpenFileMappingW failed for {shm_name}"));
            }
            let view: MEMORY_MAPPED_VIEW_ADDRESS =
                MapViewOfFile(h_map, FILE_MAP_READ, 0, 0, PASM_HEADER_SIZE + payload_len);
            if view.Value.is_null() {
                CloseHandle(h_map);
                return Err("MapViewOfFile failed".into());
            }
            let hdr = *(view.Value as *const PasmHeader);
            if hdr.magic != PASM_MAGIC || hdr.pixel_format != PIXEL_FMT_BGRA32_PREMUL {
                UnmapViewOfFile(view);
                CloseHandle(h_map);
                return Err("Invalid PASM BGRA32 header".into());
            }
            let pix_slice = core::slice::from_raw_parts(
                (view.Value as *const u8).add(PASM_HEADER_SIZE),
                payload_len,
            );
            let eff_seq = if seq != 0 { seq } else { hdr.seq };
            let res = self.upsert_bgra_bytes(
                layer_id,
                rect,
                opacity,
                visible,
                policy,
                pix_slice,
                eff_seq,
            );
            UnmapViewOfFile(view);
            CloseHandle(h_map);
            res
        }
    }

    pub fn move_layer(&mut self, layer_id: &str, x: i32, y: i32, w: i32, h: i32) -> bool {
        if let Some(layer) = self.layers.get_mut(layer_id) {
            unsafe {
                return match layer {
                    LayerImpl::DComp(dl) => dl.move_to(x, y, w, h, &self.active_rois),
                    LayerImpl::DCompSprite(sl) => sl.move_to(x, y, w, h, &self.active_rois),
                    LayerImpl::Gdi(gl) => gl.move_to(x, y, w, h, &self.active_rois),
                    LayerImpl::GdiSpritePool(pl) => pl.move_to(x, y, w, h, &self.active_rois),
                };
            }
        }
        false
    }

    pub fn set_visible(&mut self, layer_id: &str, visible: bool) -> bool {
        if let Some(layer) = self.layers.get_mut(layer_id) {
            unsafe {
                match layer {
                    LayerImpl::DComp(dl) => dl.set_visible(visible),
                    LayerImpl::DCompSprite(sl) => sl.set_visible(visible),
                    LayerImpl::Gdi(gl) => gl.set_visible(visible),
                    LayerImpl::GdiSpritePool(pl) => pl.set_visible(visible),
                }
            }
            true
        } else {
            false
        }
    }

    pub fn hide_all(&mut self) -> usize {
        let mut hidden = 0usize;
        for layer in self.layers.values_mut() {
            if layer.visible() {
                unsafe {
                    match layer {
                        LayerImpl::DComp(dl) => dl.set_visible(false),
                        LayerImpl::DCompSprite(sl) => sl.set_visible(false),
                        LayerImpl::Gdi(gl) => gl.set_visible(false),
                        LayerImpl::GdiSpritePool(pl) => pl.set_visible(false),
                    }
                }
                hidden += 1;
            }
        }
        hidden
    }

    pub fn destroy_layer(&mut self, layer_id: &str) -> bool {
        self.layers.remove(layer_id).is_some()
    }

    pub fn destroy_all(&mut self) {
        self.layers.clear();
    }

    /// Returns raw cumulative `(uploads, moves, commits)` for `layer_id` (`(0, 0, 0)` if absent)
    /// so diagnostic generation resets can anchor exact post-reset deltas (`HUD_4.8.21` §3.B).
    pub fn layer_raw_counters(&self, layer_id: &str) -> (u64, u64, u64) {
        match self.layers.get(layer_id) {
            Some(l) => (l.uploads(), l.moves(), l.commits()),
            None => (0, 0, 0),
        }
    }

    pub fn dcomp_device_alive(&self) -> bool {
        self.dcomp.is_some()
    }

    /// Queries the OS (`IsWindowVisible`) for the true count of visible HWNDs owned by `layer_id`.
    pub fn actual_visible_hwnd_count(&self, layer_id: &str) -> usize {
        let Some(layer) = self.layers.get(layer_id) else {
            return 0;
        };
        unsafe {
            match layer {
                LayerImpl::DComp(dl) => usize::from(IsWindowVisible(dl.hwnd) != 0),
                LayerImpl::DCompSprite(sl) => usize::from(IsWindowVisible(sl.hwnd) != 0),
                LayerImpl::Gdi(gl) => usize::from(IsWindowVisible(gl.hwnd) != 0),
                LayerImpl::GdiSpritePool(pl) => pl
                    .slots
                    .iter()
                    .filter(|s| IsWindowVisible(s.layer.hwnd) != 0)
                    .count(),
            }
        }
    }

    /// Verifies via Win32 `IsWindowVisible` that EVERY HWND of the given `layer_ids` is truly hidden.
    pub fn are_layers_actually_hidden(&self, layer_ids: &[&str]) -> bool {
        layer_ids
            .iter()
            .all(|id| self.actual_visible_hwnd_count(id) == 0)
    }

    pub fn telemetry(&self) -> Vec<LayerTelemetry> {
        self.layers
            .iter()
            .map(|(k, v)| LayerTelemetry {
                layer_id: k.clone(),
                hwnd: v.hwnd_u64(),
                visible: v.visible(),
                rect: v.rect(),
                effective_affinity: v.applied_affinity(),
                uploads: v.uploads(),
                moves: v.moves(),
                backend: v.backend_name().into(),
            })
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use windows_sys::Win32::UI::WindowsAndMessaging::{GetWindowLongW, WindowFromPoint, GWL_EXSTYLE};

    #[test]
    fn test_auto_gdi_sprite_pool_zero_upload_motion_and_dcomp_modes() {
        // 1. Default `Auto` mode MUST use Zero-D3D11 / Zero-DComp `gdi_sprite_pool`
        let mut comp = NativeCompositor::with_mode(CompositorBackendMode::Auto);
        assert!(
            comp.dcomp.is_none(),
            "Auto compositor mode must NOT initialize a hardware D3D11/DComp context"
        );
        let strip_roi = CaptureRoiSpec {
            roi_id: "compass_strip".into(),
            x: 500,
            y: 12,
            w: 880,
            h: 86,
        };
        comp.set_capture_rois(vec![strip_roi.clone()]);

        let hud_rect = ScreenRect {
            x: 500,
            y: 112,
            w: 880,
            h: 44,
        };

        let mut render_calls = 0usize;
        let mut last_out: Option<SpritePresentOutcome> = None;
        for frame in 0..60i32 {
            let placements = vec![
                SpritePlacement {
                    key: "m:0:0:0:pin_a".into(),
                    x: 40 + frame * 3,
                    y: 0,
                    w: 120,
                    h: 28,
                },
                SpritePlacement {
                    key: "m:0:0:0:pin_b".into(),
                    x: 240 + frame * 3,
                    y: 0,
                    w: 132,
                    h: 28,
                },
                SpritePlacement {
                    key: "e:0:left".into(),
                    x: 4,
                    y: 8,
                    w: 96,
                    h: 20,
                },
            ];
            let out = comp
                .present_sprites(
                    "compass_hud",
                    hud_rect,
                    255,
                    true,
                    AffinityPolicy::AutoDisjoint,
                    &placements,
                    |_key, w, h| {
                        render_calls += 1;
                        vec![200u8; (w as usize) * (h as usize) * 4]
                    },
                )
                .expect("present_sprites should succeed on Auto gdi_sprite_pool");
            last_out = Some(out);
        }

        let out = last_out.unwrap();
        assert_eq!(out.backend, "gdi_sprite_pool");
        assert_eq!(out.effective_affinity, 0, "disjoint compass_hud must stay WDA_NONE(0)");
        assert_eq!(
            render_calls, 3,
            "60 moving frames of 3 sprites must rasterize ONLY 3 times on gdi_sprite_pool"
        );
        assert_eq!(
            out.total_uploads, 3,
            "60 moving frames of 3 sprites must call UpdateLayeredWindow ONLY 3 times total (0 uploads during motion)"
        );
        assert_eq!(
            out.total_moves, 59,
            "59 motion frames must update via zero-upload DeferWindowPos"
        );
        let ex_style = unsafe { GetWindowLongW(out.hwnd as usize as HWND, GWL_EXSTYLE) as u32 };
        assert_ne!(
            ex_style & WS_EX_LAYERED,
            0,
            "gdi_sprite_pool HWND must set WS_EX_LAYERED for kernel click-through"
        );
        assert_ne!(
            ex_style & WS_EX_TRANSPARENT,
            0,
            "gdi_sprite_pool HWND must set WS_EX_TRANSPARENT for kernel click-through"
        );
        let hit_hwnd = unsafe { WindowFromPoint(POINT { x: 500 + 40 + 59 * 3 + 10, y: 120 }) };
        assert_ne!(
            hit_hwnd,
            out.hwnd as usize as HWND,
            "gdi_sprite_pool HWND must NEVER intercept WindowFromPoint"
        );

        // Hide & warm re-show from hidden cache MUST perform 0 additional uploads!
        assert!(comp.set_visible("compass_hud", false));
        let re_out = comp
            .present_sprites(
                "compass_hud",
                hud_rect,
                255,
                true,
                AffinityPolicy::AutoDisjoint,
                &[SpritePlacement {
                    key: "m:0:0:0:pin_a".into(),
                    x: 100,
                    y: 0,
                    w: 120,
                    h: 28,
                }],
                |_k, w, h| {
                    render_calls += 1;
                    vec![200u8; (w as usize) * (h as usize) * 4]
                },
            )
            .expect("warm re-show");
        assert_eq!(render_calls, 3, "warm re-show must not re-render cached sprite");
        assert_eq!(re_out.total_uploads, 3, "warm re-show must not re-upload cached DIB");
        let _ = comp.hide_all();

        // 2. Verify `GdiSingle` tight-bbox 0-upload co-moving translation
        assert!(comp.set_backend_mode(CompositorBackendMode::GdiSingle));
        let mut single_renders = 0usize;
        let mut single_last = None;
        for frame in 0..10i32 {
            single_last = Some(
                comp.present_sprites(
                    "compass_hud",
                    hud_rect,
                    255,
                    true,
                    AffinityPolicy::AutoDisjoint,
                    &[SpritePlacement {
                        key: "s_pin".into(),
                        x: 30 + frame * 4,
                        y: 2,
                        w: 80,
                        h: 24,
                    }],
                    |_, w, h| {
                        single_renders += 1;
                        vec![180u8; (w as usize) * (h as usize) * 4]
                    },
                )
                .expect("gdi_single present"),
            );
        }
        let s_out = single_last.unwrap();
        assert_eq!(s_out.backend, "gdi_single");
        assert_eq!(single_renders, 1);
        assert_eq!(s_out.total_uploads, 1, "co-moving marker on gdi_single uploads only once");
        assert_eq!(s_out.total_moves, 9);
        let _ = comp.hide_all();

        // 3. Verify explicit `DCompD3D11` & `DCompLayered` A/B modes still work cleanly
        let mut dcomp = NativeCompositor::with_mode(CompositorBackendMode::DCompD3D11);
        let mut dc_renders = 0usize;
        let mut dc_last = None;
        for frame in 0..10i32 {
            dc_last = Some(
                dcomp
                    .present_sprites(
                        "compass_hud",
                        hud_rect,
                        255,
                        false,
                        AffinityPolicy::AutoDisjoint,
                        &[SpritePlacement {
                            key: "dc_pin".into(),
                            x: 20 + frame * 2,
                            y: 0,
                            w: 96,
                            h: 24,
                        }],
                        |_, w, h| {
                            dc_renders += 1;
                            vec![200u8; (w as usize) * (h as usize) * 4]
                        },
                    )
                    .expect("dcomp_sprite present"),
            );
        }
        let dc_out = dc_last.unwrap();
        if dc_out.backend == "dcomp_sprite" {
            assert_eq!(dc_renders, 1);
            assert_eq!(dc_out.total_uploads, 1);
            assert!(dc_out.total_moves >= 9);
            let dc_ex = unsafe { GetWindowLongW(dc_out.hwnd as usize as HWND, GWL_EXSTYLE) as u32 };
            assert_eq!(dc_ex & WS_EX_LAYERED, 0);
        }

        if dcomp.set_backend_mode(CompositorBackendMode::DCompLayered) && dcomp.dcomp.is_some() {
            let dcl_out = dcomp
                .present_sprites(
                    "compass_hud",
                    hud_rect,
                    255,
                    false,
                    AffinityPolicy::AutoDisjoint,
                    &[SpritePlacement {
                        key: "dcl_pin".into(),
                        x: 20,
                        y: 0,
                        w: 96,
                        h: 24,
                    }],
                    |_, w, h| vec![200u8; (w as usize) * (h as usize) * 4],
                )
                .expect("dcomp_layered present");
            if dcl_out.backend == "dcomp_layered" {
                let dcl_ex =
                    unsafe { GetWindowLongW(dcl_out.hwnd as usize as HWND, GWL_EXSTYLE) as u32 };
                assert_ne!(
                    dcl_ex & WS_EX_LAYERED,
                    0,
                    "dcomp_layered mode must set WS_EX_LAYERED with SetLayeredWindowAttributes"
                );
            }
        }
    }
}
