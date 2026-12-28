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

use dcomp::{DCompContext, DCompLayer};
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
    GdiLayered,
}

impl CompositorBackendMode {
    pub fn parse(s: &str) -> Self {
        match s.trim().to_ascii_lowercase().as_str() {
            "dcomp" | "dcomp_d3d11" | "d3d11" | "gpu" => Self::DCompD3D11,
            "gdi" | "gdi_layered" | "layered" => Self::GdiLayered,
            _ => Self::Auto,
        }
    }

    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Auto => "auto",
            Self::DCompD3D11 => "dcomp_d3d11",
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
    Gdi(GdiLayer),
}

impl LayerImpl {
    fn hwnd_u64(&self) -> u64 {
        match self {
            Self::DComp(l) => l.hwnd as usize as u64,
            Self::Gdi(l) => l.hwnd as usize as u64,
        }
    }
    fn visible(&self) -> bool {
        match self {
            Self::DComp(l) => l.visible,
            Self::Gdi(l) => l.visible,
        }
    }
    fn rect(&self) -> ScreenRect {
        match self {
            Self::DComp(l) => l.rect,
            Self::Gdi(l) => l.rect,
        }
    }
    fn applied_affinity(&self) -> u32 {
        match self {
            Self::DComp(l) => l.applied_affinity,
            Self::Gdi(l) => l.applied_affinity,
        }
    }
    fn uploads(&self) -> u64 {
        match self {
            Self::DComp(l) => l.uploads,
            Self::Gdi(l) => l.uploads,
        }
    }
    fn moves(&self) -> u64 {
        match self {
            Self::DComp(l) => l.moves,
            Self::Gdi(l) => l.moves,
        }
    }
    fn backend_name(&self) -> &'static str {
        match self {
            Self::DComp(_) => "dcomp_d3d11",
            Self::Gdi(_) => "gdi_layered",
        }
    }
    fn is_same_seq_and_size(&self, rect: ScreenRect, opacity: u8, seq: u64) -> bool {
        if seq == 0 {
            return false;
        }
        match self {
            Self::DComp(l) => l.uploaded_seq == seq && l.rect.w == rect.w && l.rect.h == rect.h && l.opacity == opacity,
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

pub struct NativeCompositor {
    layers: HashMap<String, LayerImpl>,
    active_rois: Vec<CaptureRoiSpec>,
    preferred_mode: CompositorBackendMode,
    dcomp: Option<DCompContext>,
    dcomp_init_error: Option<String>,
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
        }
    }

    pub fn active_backend_name(&self) -> &'static str {
        if self.preferred_mode != CompositorBackendMode::GdiLayered && self.dcomp.is_some() {
            "dcomp_d3d11"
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
