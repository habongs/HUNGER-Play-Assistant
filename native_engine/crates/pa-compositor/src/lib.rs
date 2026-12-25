//! Game-agnostic Win32 Per-Pixel ARGB Click-Through Overlay Compositor with Geometric Affinity.
//!
//! Used BOTH:
//! - Out-of-process in Phase B-2 (`pa-sidecar` unifying ALL `ArgbOverlaySurface` layers), and
//! - Directly in-process in Phase C (`pa-app` pure Rust multi-game engine, zero Python).

pub mod canvas;

use std::collections::HashMap;
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::ptr::{copy_nonoverlapping, null, null_mut};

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

#[derive(Clone, Debug, Serialize)]
pub struct LayerTelemetry {
    pub layer_id: String,
    pub hwnd: u64,
    pub visible: bool,
    pub rect: ScreenRect,
    pub effective_affinity: u32,
    pub uploads: u64,
    pub moves: u64,
}

struct NativeLayer {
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

impl NativeLayer {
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
        // Zero GetDC(0) desktop lock: CreateCompatibleDC(null) + CreateDIBSection(null)
        let mem_dc = CreateCompatibleDC(null_mut());
        if mem_dc.is_null() {
            return Err("CreateCompatibleDC failed".into());
        }
        let mut bmi: BITMAPINFO = core::mem::zeroed();
        bmi.bmiHeader.biSize = core::mem::size_of::<BITMAPINFOHEADER>() as u32;
        bmi.bmiHeader.biWidth = w;
        bmi.bmiHeader.biHeight = -h; // Top-down premultiplied BGRA32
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
}

impl Drop for NativeLayer {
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

pub struct UpsertOutcome {
    pub hwnd: u64,
    pub effective_affinity: u32,
    pub uploaded: bool,
}

pub struct NativeCompositor {
    layers: HashMap<String, NativeLayer>,
    active_rois: Vec<CaptureRoiSpec>,
}

impl Default for NativeCompositor {
    fn default() -> Self {
        Self::new()
    }
}

impl NativeCompositor {
    pub fn new() -> Self {
        Self {
            layers: HashMap::new(),
            active_rois: Vec::new(),
        }
    }

    pub fn set_capture_rois(&mut self, rois: Vec<CaptureRoiSpec>) {
        self.active_rois = rois;
        unsafe {
            for layer in self.layers.values_mut() {
                layer.sync_affinity(&self.active_rois);
            }
        }
    }

    /// Direct in-process presentation API used by Phase C (`PlayAssistantNative.exe`) with zero IPC!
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
                let created = NativeLayer::create(layer_id)?;
                self.layers.insert(layer_id.to_string(), created);
            }
            let layer = self.layers.get_mut(layer_id).unwrap();
            layer.rect = rect;
            layer.policy = policy;
            layer.sync_affinity(&self.active_rois);

            let need_upload = seq == 0
                || seq != layer.uploaded_seq
                || layer.dib_w != rect.w
                || layer.dib_h != rect.h
                || opacity != layer.opacity;

            if need_upload {
                layer.ensure_dib(rect.w, rect.h)?;
                copy_nonoverlapping(bgra_premul.as_ptr(), layer.bits, payload_len);

                let pt_dst = POINT { x: rect.x, y: rect.y };
                let sz = SIZE { cx: rect.w, cy: rect.h };
                let pt_src = POINT { x: 0, y: 0 };
                let blend = BLENDFUNCTION {
                    BlendOp: AC_SRC_OVER as u8,
                    BlendFlags: 0,
                    SourceConstantAlpha: opacity,
                    AlphaFormat: AC_SRC_ALPHA as u8,
                };
                // hdcDst = null_mut() avoids locking desktop DC (0 DWM GetDC(0) contention)
                let ok = UpdateLayeredWindow(
                    layer.hwnd,
                    null_mut(),
                    &pt_dst,
                    &sz,
                    layer.mem_dc,
                    &pt_src,
                    0,
                    &blend,
                    ULW_ALPHA,
                );
                if ok == 0 {
                    return Err("UpdateLayeredWindow failed".into());
                }
                layer.opacity = opacity;
                layer.uploaded_seq = seq;
                layer.uploads += 1;
            } else {
                SetWindowPos(
                    layer.hwnd,
                    HWND_TOPMOST,
                    rect.x,
                    rect.y,
                    0,
                    0,
                    SWP_NOACTIVATE | SWP_NOSIZE | SWP_NOZORDER,
                );
                layer.moves += 1;
            }

            if visible && !layer.visible {
                ShowWindow(layer.hwnd, SW_SHOWNOACTIVATE);
                SetWindowPos(
                    layer.hwnd,
                    HWND_TOPMOST,
                    rect.x,
                    rect.y,
                    rect.w,
                    rect.h,
                    SWP_NOACTIVATE | SWP_SHOWWINDOW,
                );
                layer.visible = true;
            } else if !visible && layer.visible {
                ShowWindow(layer.hwnd, SW_HIDE);
                layer.visible = false;
            }

            Ok(UpsertOutcome {
                hwnd: layer.hwnd as usize as u64,
                effective_affinity: layer.applied_affinity,
                uploaded: need_upload,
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
                if seq != 0
                    && seq == existing.uploaded_seq
                    && existing.dib_w == rect.w
                    && existing.dib_h == rect.h
                    && opacity == existing.opacity
                {
                    existing.rect = rect;
                    existing.policy = policy;
                    existing.sync_affinity(&self.active_rois);
                    SetWindowPos(
                        existing.hwnd,
                        HWND_TOPMOST,
                        rect.x,
                        rect.y,
                        0,
                        0,
                        SWP_NOACTIVATE | SWP_NOSIZE | SWP_NOZORDER,
                    );
                    existing.moves += 1;
                    if visible && !existing.visible {
                        ShowWindow(existing.hwnd, SW_SHOWNOACTIVATE);
                        existing.visible = true;
                    } else if !visible && existing.visible {
                        ShowWindow(existing.hwnd, SW_HIDE);
                        existing.visible = false;
                    }
                    return Ok(UpsertOutcome {
                        hwnd: existing.hwnd as usize as u64,
                        effective_affinity: existing.applied_affinity,
                        uploaded: false,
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
            layer.rect.x = x;
            layer.rect.y = y;
            if w > 0 {
                layer.rect.w = w;
            }
            if h > 0 {
                layer.rect.h = h;
            }
            unsafe {
                layer.sync_affinity(&self.active_rois);
                let ok = SetWindowPos(
                    layer.hwnd,
                    HWND_TOPMOST,
                    x,
                    y,
                    0,
                    0,
                    SWP_NOACTIVATE | SWP_NOSIZE | SWP_NOZORDER,
                );
                if ok != 0 {
                    layer.moves += 1;
                    return true;
                }
            }
        }
        false
    }

    pub fn set_visible(&mut self, layer_id: &str, visible: bool) -> bool {
        if let Some(layer) = self.layers.get_mut(layer_id) {
            if layer.visible != visible {
                unsafe {
                    ShowWindow(layer.hwnd, if visible { SW_SHOWNOACTIVATE } else { SW_HIDE });
                }
                layer.visible = visible;
            }
            true
        } else {
            false
        }
    }

    pub fn hide_all(&mut self) -> usize {
        let mut hidden = 0usize;
        for layer in self.layers.values_mut() {
            if layer.visible {
                unsafe {
                    ShowWindow(layer.hwnd, SW_HIDE);
                }
                layer.visible = false;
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
                hwnd: v.hwnd as usize as u64,
                visible: v.visible,
                rect: v.rect,
                effective_affinity: v.applied_affinity,
                uploads: v.uploads,
                moves: v.moves,
            })
            .collect()
    }
}
