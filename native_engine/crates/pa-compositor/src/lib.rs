//! Game-agnostic Dual-Backend Win32 Click-Through Overlay Compositor with Geometric Affinity.
//!
//! Primary Backend (`dcomp_d3d11`, default):
//! - Hardware GPU DirectComposition + D3D11 Flip-Model SwapChain (`WS_EX_NOREDIRECTIONBITMAP`,
//!   `DXGI_ALPHA_MODE_PREMULTIPLIED`, `DXGI_SWAP_EFFECT_FLIP_DISCARD`, `Present(0, 0)`).
//! - Preserves Windows 10/11 Hardware Multi-Plane Overlay (MPO) / Independent Flip over DX11/DX12 games.
//!
//! Automatic Fallback Backend (`gdi_layered`):
//! - Classic `WS_EX_LAYERED` + `UpdateLayeredWindow` DIB backend used seamlessly if D3D11/DComp
//!   is unavailable (e.g. headless CI / VM) or explicitly requested for A/B diagnostics.

pub mod canvas;
pub mod dcomp;

use std::collections::HashMap;
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::ptr::{copy_nonoverlapping, null, null_mut};

use dcomp::{DCompContext, DCompLayer, DCompSpriteLayer};
pub use dcomp::SpritePlacement;
use pa_protocol::{
    resolve_geometric_affinity, AffinityPolicy, CaptureRoiSpec, PasmHeader, ScreenRect,
    PASM_HEADER_SIZE, PASM_MAGIC, PIXEL_FMT_BGRA32_PREMUL,
};
use serde::Serialize;
use windows_sys::Win32::Foundation::{CloseHandle, HWND, POINT, SIZE};
use windows_sys::Win32::Graphics::Gdi::{
    CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, SelectObject, AC_SRC_ALPHA,
    AC_SRC_OVER, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, BLENDFUNCTION, DIB_RGB_COLORS, HBITMAP,
    HDC, HGDIOBJ,
};
use windows_sys::Win32::System::Memory::{
    MapViewOfFile, OpenFileMappingW, UnmapViewOfFile, FILE_MAP_READ, MEMORY_MAPPED_VIEW_ADDRESS,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DestroyWindow, SetWindowDisplayAffinity, SetWindowPos, ShowWindow,
    UpdateLayeredWindow, HWND_TOPMOST, SWP_NOACTIVATE, SWP_NOSIZE, SWP_NOZORDER, SWP_SHOWWINDOW,
    SW_HIDE, SW_SHOWNOACTIVATE, ULW_ALPHA, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_POPUP,
};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum CompositorBackendMode {
    Auto,
    DCompD3D11,
    DCompLayered,
    GdiLayered,
}

impl CompositorBackendMode {
    pub fn parse(s: &str) -> Self {
        match s.trim().to_ascii_lowercase().as_str() {
            "dcomp" | "dcomp_d3d11" | "d3d11" | "gpu" => Self::DCompD3D11,
            "dcomp_layered" => Self::DCompLayered,
            "gdi" | "gdi_layered" | "layered" => Self::GdiLayered,
            _ => Self::Auto,
        }
    }

    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Auto => "auto",
            Self::DCompD3D11 => "dcomp_d3d11",
            Self::DCompLayered => "dcomp_layered",
            Self::GdiLayered => "gdi_layered",
        }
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
        let cls: Vec<u16> = OsStr::new("STATIC")
            .encode_wide()
            .chain(core::iter::once(0))
            .collect();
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
            rect: ScreenRect { x: 0, y: 0, w: 0, h: 0 },
            opacity: 255,
            visible: false,
            policy: AffinityPolicy::AutoDisjoint,
            applied_affinity: u32::MAX,
            uploaded_seq: 0,
            uploads: 0,
            moves: 0,
        })
    }

    unsafe fn ensure_dib(&mut self, w: i32, h: i32) -> Result<(), String> {
        if !self.mem_dc.is_null() && self.dib_w == w && self.dib_h == h {
            return Ok(());
        }
        self.free_dib();
        let mem_dc = CreateCompatibleDC(null_mut());
        if mem_dc.is_null() {
            return Err("CreateCompatibleDC failed".into());
        }
        let mut bmi: BITMAPINFO = core::mem::zeroed();
        bmi.bmiHeader.biSize = core::mem::size_of::<BITMAPINFOHEADER>() as u32;
        bmi.bmiHeader.biWidth = w;
        bmi.bmiHeader.biHeight = -h;
        bmi.bmiHeader.biPlanes = 1;
        bmi.bmiHeader.biBitCount = 32;
        bmi.bmiHeader.biCompression = BI_RGB;
        bmi.bmiHeader.biSizeImage = (w * h * 4) as u32;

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
        self.dib_w = w;
        self.dib_h = h;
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
        let payload_len = (rect.w as usize) * (rect.h as usize) * 4;
        self.rect = rect;
        self.policy = policy;
        self.sync_affinity(active_rois);

        let need_upload = seq == 0
            || seq != self.uploaded_seq
            || self.dib_w != rect.w
            || self.dib_h != rect.h
            || opacity != self.opacity;

        if need_upload {
            self.ensure_dib(rect.w, rect.h)?;
            copy_nonoverlapping(bgra_premul.as_ptr(), self.bits, payload_len);

            let pt_dst = POINT { x: rect.x, y: rect.y };
            let sz = SIZE { cx: rect.w, cy: rect.h };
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
        } else {
            SetWindowPos(
                self.hwnd,
                HWND_TOPMOST,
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

    unsafe fn move_to(&mut self, x: i32, y: i32, w: i32, h: i32, active_rois: &[CaptureRoiSpec]) -> bool {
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
            HWND_TOPMOST,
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
            ShowWindow(self.hwnd, if visible { SW_SHOWNOACTIVATE } else { SW_HIDE });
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

enum LayerImpl {
    DComp(DCompLayer),
    DCompSprite(DCompSpriteLayer),
    Gdi(GdiLayer),
}

impl LayerImpl {
    fn hwnd_u64(&self) -> u64 {
        match self {
            Self::DComp(l) => l.hwnd as usize as u64,
            Self::DCompSprite(l) => l.hwnd as usize as u64,
            Self::Gdi(l) => l.hwnd as usize as u64,
        }
    }
    fn visible(&self) -> bool {
        match self {
            Self::DComp(l) => l.visible,
            Self::DCompSprite(l) => l.visible,
            Self::Gdi(l) => l.visible,
        }
    }
    fn rect(&self) -> ScreenRect {
        match self {
            Self::DComp(l) => l.rect,
            Self::DCompSprite(l) => l.rect,
            Self::Gdi(l) => l.rect,
        }
    }
    fn applied_affinity(&self) -> u32 {
        match self {
            Self::DComp(l) => l.applied_affinity,
            Self::DCompSprite(l) => l.applied_affinity,
            Self::Gdi(l) => l.applied_affinity,
        }
    }
    fn uploads(&self) -> u64 {
        match self {
            Self::DComp(l) => l.uploads,
            Self::DCompSprite(l) => l.uploads,
            Self::Gdi(l) => l.uploads,
        }
    }
    fn moves(&self) -> u64 {
        match self {
            Self::DComp(l) => l.moves,
            Self::DCompSprite(l) => l.moves,
            Self::Gdi(l) => l.moves,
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
        }
    }
    fn is_same_seq_and_size(&self, rect: ScreenRect, opacity: u8, seq: u64) -> bool {
        if seq == 0 {
            return false;
        }
        match self {
            Self::DComp(l) => l.uploaded_seq == seq && l.rect.w == rect.w && l.rect.h == rect.h && l.opacity == opacity,
            Self::DCompSprite(_) => false,
            Self::Gdi(l) => l.uploaded_seq == seq && l.dib_w == rect.w && l.dib_h == rect.h && l.opacity == opacity,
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
    pub backend: &'static str,
}

pub struct NativeCompositor {
    layers: HashMap<String, LayerImpl>,
    active_rois: Vec<CaptureRoiSpec>,
    preferred_mode: CompositorBackendMode,
    dcomp: Option<DCompContext>,
    dcomp_init_error: Option<String>,
    gdi_sprite_scratch: Vec<u8>,
    gdi_sprite_seq: u64,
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
        let (dcomp, err) = if mode == CompositorBackendMode::GdiLayered {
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
            gdi_sprite_scratch: Vec::new(),
            gdi_sprite_seq: 1,
        }
    }

    pub fn active_backend_name(&self) -> &'static str {
        if self.preferred_mode != CompositorBackendMode::GdiLayered && self.dcomp.is_some() {
            if self.preferred_mode == CompositorBackendMode::DCompLayered {
                "dcomp_layered"
            } else {
                "dcomp_d3d11"
            }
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
        self.preferred_mode = mode;
        if mode == CompositorBackendMode::GdiLayered {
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
                }
            }
        }
    }

    fn want_dcomp(&self) -> bool {
        self.preferred_mode != CompositorBackendMode::GdiLayered && self.dcomp.is_some()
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
        unsafe {
            if matches!(self.layers.get(layer_id), Some(LayerImpl::DCompSprite(_))) {
                self.layers.remove(layer_id);
            }
            if !self.layers.contains_key(layer_id) {
                let created = if self.want_dcomp() {
                    let ctx = self.dcomp.as_ref().unwrap();
                    match DCompLayer::create(ctx, layer_id) {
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
                                    backend: "dcomp_d3d11",
                                });
                            }
                            Err(e) => Some(e),
                        }
                    } else {
                        Some("DCompContext unavailable".into())
                    }
                }
                LayerImpl::DCompSprite(_) => Some("Layer type mismatch".into()),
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
                        backend: "gdi_layered",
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
                    backend: "gdi_layered",
                };
                self.layers.insert(layer_id.to_string(), LayerImpl::Gdi(gl));
                return Ok(outcome);
            }
            unreachable!()
        }
    }

    /// Zero-Upload DirectComposition Hardware Sprite Presenter (`v4.8.4`):
    /// Renders & uploads each unique sprite ONCE to a static `IDCompositionSurface` and animates
    /// 60 FPS motion purely via `IDCompositionVisual::SetOffsetX2` / `SetOffsetY2` + `Commit()`
    /// (ZERO `D3D11 UpdateSubresource` and ZERO `IDXGISwapChain::Present()` during camera motion!).
    /// Seamlessly falls back to composited GDI `UpdateLayeredWindow` in `gdi_layered` mode.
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

            // Seamless `gdi_layered` fallback: composite premultiplied sprites into reusable buffer
            let lw = rect.w as usize;
            let lh = rect.h as usize;
            let needed = lw * lh * 4;
            if self.gdi_sprite_scratch.len() != needed {
                self.gdi_sprite_scratch.resize(needed, 0);
            } else {
                self.gdi_sprite_scratch.fill(0);
            }
            for p in placements {
                if p.w <= 0 || p.h <= 0 {
                    continue;
                }
                let src = render_sprite(&p.key, p.w, p.h);
                if src.len() < (p.w as usize) * (p.h as usize) * 4 {
                    continue;
                }
                for sy in 0..p.h {
                    let dy = p.y + sy;
                    if dy < 0 || dy >= rect.h {
                        continue;
                    }
                    let dy_u = dy as usize;
                    let sy_u = sy as usize;
                    for sx in 0..p.w {
                        let dx = p.x + sx;
                        if dx < 0 || dx >= rect.w {
                            continue;
                        }
                        let so = (sy_u * (p.w as usize) + (sx as usize)) * 4;
                        let sa = src[so + 3] as u32;
                        if sa == 0 {
                            continue;
                        }
                        let doff = (dy_u * lw + (dx as usize)) * 4;
                        if sa == 255 {
                            self.gdi_sprite_scratch[doff..doff + 4]
                                .copy_from_slice(&src[so..so + 4]);
                        } else {
                            let inv = 255 - sa;
                            for ch in 0..4 {
                                let dst_v = self.gdi_sprite_scratch[doff + ch] as u32;
                                let out_v = src[so + ch] as u32 + ((dst_v * inv + 127) / 255);
                                self.gdi_sprite_scratch[doff + ch] = out_v.min(255) as u8;
                            }
                        }
                    }
                }
            }

            if !matches!(self.layers.get(layer_id), Some(LayerImpl::Gdi(_))) {
                self.layers.remove(layer_id);
                self.layers
                    .insert(layer_id.to_string(), LayerImpl::Gdi(GdiLayer::create(layer_id)?));
            }
            self.gdi_sprite_seq = self.gdi_sprite_seq.wrapping_add(1).max(1);
            let seq = self.gdi_sprite_seq;
            let LayerImpl::Gdi(gl) = self.layers.get_mut(layer_id).unwrap() else {
                unreachable!()
            };
            let uploaded = gl.upsert(
                rect,
                opacity,
                visible,
                policy,
                &self.gdi_sprite_scratch,
                seq,
                &self.active_rois,
            )?;
            Ok(SpritePresentOutcome {
                hwnd: gl.hwnd as usize as u64,
                effective_affinity: gl.applied_affinity,
                new_uploads: u64::from(uploaded),
                new_commit: uploaded,
                total_uploads: gl.uploads,
                total_moves: gl.moves,
                total_commits: gl.uploads,
                backend: "gdi_layered",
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
    use windows_sys::Win32::UI::WindowsAndMessaging::{GetWindowLongW, GWL_EXSTYLE};

    #[test]
    fn test_dcomp_sprite_layer_zero_upload_motion_and_no_ws_ex_layered() {
        let mut comp = NativeCompositor::with_mode(CompositorBackendMode::Auto);
        let strip_roi = CaptureRoiSpec {
            roi_id: "compass_strip".into(),
            x: 500,
            y: 12,
            w: 880,
            h: 86,
        };
        comp.set_capture_rois(vec![strip_roi]);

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
                    false,
                    AffinityPolicy::AutoDisjoint,
                    &placements,
                    |_key, w, h| {
                        render_calls += 1;
                        vec![200u8; (w as usize) * (h as usize) * 4]
                    },
                )
                .expect("present_sprites should succeed");
            last_out = Some(out);
        }

        let out = last_out.unwrap();
        assert_eq!(out.effective_affinity, 0, "disjoint compass_hud must stay WDA_NONE(0)");
        if out.backend == "dcomp_sprite" {
            assert_eq!(
                render_calls, 3,
                "60 moving frames of 3 sprites must render ONLY 3 times (0 re-renders on motion)"
            );
            assert_eq!(
                out.total_uploads, 3,
                "60 moving frames of 3 sprites must upload ONLY 3 surfaces total (0 GPU uploads during motion)"
            );
            assert!(
                out.total_moves >= 59,
                "59 motion frames must update via zero-upload SetOffsetX2/Commit (got {})",
                out.total_moves
            );
            let ex_style = unsafe {
                GetWindowLongW(out.hwnd as usize as HWND, GWL_EXSTYLE) as u32
            };
            assert_eq!(
                ex_style & WS_EX_LAYERED,
                0,
                "3D compass_hud must NOT set WS_EX_LAYERED so Windows 11 MPO / iFlip stays intact"
            );
        }

        // Verify 2D cursor-visible layer (`full_slot`) still keeps `WS_EX_LAYERED` for wheel pass-through
        let dummy = vec![0u8; 32 * 32 * 4];
        let fs_out = comp
            .upsert_bgra_bytes(
                "full_slot",
                ScreenRect {
                    x: 0,
                    y: 0,
                    w: 32,
                    h: 32,
                },
                255,
                false,
                AffinityPolicy::Exclude,
                &dummy,
                1,
            )
            .expect("full_slot upsert");
        let fs_ex = unsafe { GetWindowLongW(fs_out.hwnd as usize as HWND, GWL_EXSTYLE) as u32 };
        assert_ne!(
            fs_ex & WS_EX_LAYERED,
            0,
            "2D full_slot overlay must retain WS_EX_LAYERED for mouse wheel pass-through"
        );

        // Verify GDI fallback mode works seamlessly with `present_sprites` too
        let mut gdi_comp = NativeCompositor::with_mode(CompositorBackendMode::GdiLayered);
        let gdi_out = gdi_comp
            .present_sprites(
                "compass_hud",
                hud_rect,
                255,
                false,
                AffinityPolicy::AutoDisjoint,
                &[SpritePlacement {
                    key: "gdi_test".into(),
                    x: 10,
                    y: 4,
                    w: 64,
                    h: 20,
                }],
                |_, w, h| vec![180u8; (w as usize) * (h as usize) * 4],
            )
            .expect("gdi_layered present_sprites fallback");
        assert_eq!(gdi_out.backend, "gdi_layered");
        assert_eq!(gdi_out.total_uploads, 1);
    }
}
