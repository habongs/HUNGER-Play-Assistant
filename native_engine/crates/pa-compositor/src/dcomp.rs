//! Hardware-Accelerated GPU DirectComposition + D3D11 Flip-Model Overlay Backend.
//!
//! Eliminates classic Win32 `WS_EX_LAYERED` + `UpdateLayeredWindow` GDI redirection bitmaps
//! that disqualify Windows 10/11 Hardware Multi-Plane Overlay (MPO) / Independent Flip (iFlip)
//! over DX11/DX12 games:
//! - Creates `WS_EX_NOREDIRECTIONBITMAP` click-through topmost HWNDs (zero GDI surface!)
//! - Backs each layer with a premultiplied BGRA32 `DXGI_SWAP_EFFECT_FLIP_DISCARD`
//!   DirectComposition swapchain (`CreateSwapChainForComposition` + `IDCompositionVisual`)
//! - Presents with `Present(0, 0)` + `IDCompositionDevice::Commit()` for zero VSync stall
//!   and native GPU composition alongside the game's display scanout plane.

use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::ptr::{null, null_mut};

use pa_protocol::{resolve_geometric_affinity, AffinityPolicy, CaptureRoiSpec, ScreenRect};
use windows::core::Interface;
use windows::Win32::Foundation::HWND as WinHwnd;
use windows::Win32::Graphics::Direct3D::{
    D3D_DRIVER_TYPE_HARDWARE, D3D_FEATURE_LEVEL, D3D_FEATURE_LEVEL_11_0, D3D_FEATURE_LEVEL_11_1,
};
use windows::Win32::Graphics::Direct3D11::{
    D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D,
    D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_SDK_VERSION,
};
use windows::Win32::Graphics::DirectComposition::{
    DCompositionCreateDevice, IDCompositionDevice, IDCompositionTarget, IDCompositionVisual,
};
use windows::Win32::Graphics::Dxgi::Common::{
    DXGI_ALPHA_MODE_PREMULTIPLIED, DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_SAMPLE_DESC,
};
use windows::Win32::Graphics::Dxgi::{
    IDXGIDevice, IDXGIFactory2, IDXGISwapChain1, DXGI_PRESENT, DXGI_SCALING_STRETCH,
    DXGI_SWAP_CHAIN_DESC1, DXGI_SWAP_EFFECT_FLIP_DISCARD, DXGI_USAGE_RENDER_TARGET_OUTPUT,
};
use windows_sys::Win32::Foundation::HWND;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DestroyWindow, SetWindowDisplayAffinity, SetWindowPos, ShowWindow,
    HWND_TOPMOST, SWP_NOACTIVATE, SWP_NOSIZE, SWP_NOZORDER, SWP_SHOWWINDOW, SW_HIDE,
    SW_SHOWNOACTIVATE, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_NOREDIRECTIONBITMAP,
    WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_POPUP,
};

pub struct DCompContext {
    pub d3d_device: ID3D11Device,
    pub d3d_ctx: ID3D11DeviceContext,
    pub dxgi_factory: IDXGIFactory2,
    pub dcomp_device: IDCompositionDevice,
}

impl DCompContext {
    pub fn try_new() -> Result<Self, String> {
        unsafe {
            let feature_levels = [D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0];
            let mut device_opt: Option<ID3D11Device> = None;
            let mut ctx_opt: Option<ID3D11DeviceContext> = None;
            let mut fl = D3D_FEATURE_LEVEL(0);

            D3D11CreateDevice(
                None,
                D3D_DRIVER_TYPE_HARDWARE,
                None,
                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                Some(&feature_levels),
                D3D11_SDK_VERSION,
                Some(&mut device_opt),
                Some(&mut fl),
                Some(&mut ctx_opt),
            )
            .map_err(|e| format!("D3D11CreateDevice failed: {e}"))?;

            let d3d_device = device_opt.ok_or("D3D11 device null")?;
            let d3d_ctx = ctx_opt.ok_or("D3D11 context null")?;

            let dxgi_device: IDXGIDevice = d3d_device
                .cast()
                .map_err(|e| format!("IDXGIDevice cast failed: {e}"))?;
            let adapter = dxgi_device
                .GetAdapter()
                .map_err(|e| format!("GetAdapter failed: {e}"))?;
            let dxgi_factory: IDXGIFactory2 = adapter
                .GetParent()
                .map_err(|e| format!("IDXGIFactory2 GetParent failed: {e}"))?;
            let dcomp_device: IDCompositionDevice = DCompositionCreateDevice(&dxgi_device)
                .map_err(|e| format!("DCompositionCreateDevice failed: {e}"))?;

            Ok(Self {
                d3d_device,
                d3d_ctx,
                dxgi_factory,
                dcomp_device,
            })
        }
    }
}

pub struct DCompLayer {
    pub hwnd: HWND,
    target: IDCompositionTarget,
    visual: IDCompositionVisual,
    swapchain: Option<IDXGISwapChain1>,
    sc_w: i32,
    sc_h: i32,
    pub rect: ScreenRect,
    pub opacity: u8,
    pub visible: bool,
    pub policy: AffinityPolicy,
    pub applied_affinity: u32,
    pub uploaded_seq: u64,
    pub uploads: u64,
    pub moves: u64,
    scaled_scratch: Vec<u8>,
}

impl DCompLayer {
    pub unsafe fn create(ctx: &DCompContext, layer_id: &str) -> Result<Self, String> {
        let cls: Vec<u16> = OsStr::new("STATIC")
            .encode_wide()
            .chain(core::iter::once(0))
            .collect();
        let title: Vec<u16> = OsStr::new(&format!("PA_DCompOverlay_{layer_id}"))
            .encode_wide()
            .chain(core::iter::once(0))
            .collect();
        // Combine `WS_EX_NOREDIRECTIONBITMAP` (zero GDI redirection bitmap -> Hardware MPO / iFlip)
        // WITH `WS_EX_LAYERED | WS_EX_TRANSPARENT` (REQUIRED by win32k for true cross-process
        // `WindowFromPoint` / `WM_MOUSEWHEEL` / `WM_SETCURSOR` input pass-through!).
        let ex_style = WS_EX_NOACTIVATE
            | WS_EX_NOREDIRECTIONBITMAP
            | WS_EX_LAYERED
            | WS_EX_TOOLWINDOW
            | WS_EX_TRANSPARENT
            | WS_EX_TOPMOST;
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
            return Err("CreateWindowExW(WS_EX_NOREDIRECTIONBITMAP) failed".into());
        }

        let win_hwnd = WinHwnd(hwnd as *mut core::ffi::c_void);
        let target = ctx
            .dcomp_device
            .CreateTargetForHwnd(win_hwnd, true)
            .map_err(|e| {
                DestroyWindow(hwnd);
                format!("CreateTargetForHwnd failed: {e}")
            })?;
        let visual = ctx.dcomp_device.CreateVisual().map_err(|e| {
            DestroyWindow(hwnd);
            format!("CreateVisual failed: {e}")
        })?;
        target.SetRoot(&visual).map_err(|e| {
            DestroyWindow(hwnd);
            format!("SetRoot failed: {e}")
        })?;

        Ok(Self {
            hwnd,
            target,
            visual,
            swapchain: None,
            sc_w: 0,
            sc_h: 0,
            rect: ScreenRect { x: 0, y: 0, w: 0, h: 0 },
            opacity: 255,
            visible: false,
            policy: AffinityPolicy::AutoDisjoint,
            applied_affinity: u32::MAX,
            uploaded_seq: 0,
            uploads: 0,
            moves: 0,
            scaled_scratch: Vec::new(),
        })
    }

    pub unsafe fn sync_affinity(&mut self, active_rois: &[CaptureRoiSpec]) {
        let desired = resolve_geometric_affinity(self.policy, self.rect, active_rois);
        if desired != self.applied_affinity {
            let _ = SetWindowDisplayAffinity(self.hwnd, desired);
            self.applied_affinity = desired;
        }
    }

    unsafe fn ensure_swapchain(&mut self, ctx: &DCompContext, w: i32, h: i32) -> Result<(), String> {
        if self.swapchain.is_some() && self.sc_w == w && self.sc_h == h {
            return Ok(());
        }
        // Detach prior swapchain cleanly before creating resized swapchain
        if self.swapchain.is_some() {
            let _ = self.visual.SetContent(None);
            self.swapchain = None;
        }
        let desc = DXGI_SWAP_CHAIN_DESC1 {
            Width: w.max(1) as u32,
            Height: h.max(1) as u32,
            Format: DXGI_FORMAT_B8G8R8A8_UNORM,
            Stereo: false.into(),
            SampleDesc: DXGI_SAMPLE_DESC {
                Count: 1,
                Quality: 0,
            },
            BufferUsage: DXGI_USAGE_RENDER_TARGET_OUTPUT,
            // Triple-buffered Flip-Discard prevents `UpdateSubresource`/`Present(0, 0)` from blocking on DWM scanout!
            BufferCount: 3,
            Scaling: DXGI_SCALING_STRETCH,
            SwapEffect: DXGI_SWAP_EFFECT_FLIP_DISCARD,
            AlphaMode: DXGI_ALPHA_MODE_PREMULTIPLIED,
            Flags: 0,
        };
        let sc = ctx
            .dxgi_factory
            .CreateSwapChainForComposition(&ctx.d3d_device, &desc, None)
            .map_err(|e| format!("CreateSwapChainForComposition({w}x{h}) failed: {e}"))?;
        self.visual
            .SetContent(&sc)
            .map_err(|e| format!("visual.SetContent failed: {e}"))?;
        self.swapchain = Some(sc);
        self.sc_w = w;
        self.sc_h = h;
        Ok(())
    }

    pub unsafe fn upsert(
        &mut self,
        ctx: &DCompContext,
        rect: ScreenRect,
        opacity: u8,
        visible: bool,
        policy: AffinityPolicy,
        bgra_premul: &[u8],
        seq: u64,
        active_rois: &[CaptureRoiSpec],
    ) -> Result<bool, String> {
        let payload_len = (rect.w as usize) * (rect.h as usize) * 4;
        let prev_rect = self.rect;
        self.rect = rect;
        self.policy = policy;
        self.sync_affinity(active_rois);

        let need_upload = seq == 0
            || seq != self.uploaded_seq
            || self.sc_w != rect.w
            || self.sc_h != rect.h
            || opacity != self.opacity;

        let rect_changed = prev_rect != rect;
        if rect_changed {
            SetWindowPos(
                self.hwnd,
                HWND_TOPMOST,
                rect.x,
                rect.y,
                rect.w,
                rect.h,
                SWP_NOACTIVATE | SWP_NOZORDER,
            );
            if !need_upload {
                self.moves += 1;
            }
        }

        if need_upload {
            self.ensure_swapchain(ctx, rect.w, rect.h)?;
            let sc = self.swapchain.as_ref().ok_or("SwapChain missing")?;
            let backbuf: ID3D11Texture2D = sc
                .GetBuffer(0)
                .map_err(|e| format!("SwapChain::GetBuffer(0) failed: {e}"))?;

            let src_ptr = if opacity == 255 {
                bgra_premul.as_ptr()
            } else {
                if self.scaled_scratch.len() != payload_len {
                    self.scaled_scratch.resize(payload_len, 0);
                }
                let op = opacity as u32;
                let src = &bgra_premul[..payload_len];
                let dst = &mut self.scaled_scratch[..payload_len];
                for i in 0..payload_len {
                    dst[i] = ((src[i] as u32 * op + 127) / 255) as u8;
                }
                dst.as_ptr()
            };

            let row_pitch = (rect.w as u32) * 4;
            ctx.d3d_ctx.UpdateSubresource(
                &backbuf,
                0,
                None,
                src_ptr as *const core::ffi::c_void,
                row_pitch,
                0,
            );
            sc.Present(0, DXGI_PRESENT(0))
                .ok()
                .map_err(|e| format!("SwapChain::Present(0) failed: {e}"))?;
            ctx.dcomp_device
                .Commit()
                .map_err(|e| format!("DComposition::Commit failed: {e}"))?;

            self.opacity = opacity;
            self.uploaded_seq = seq;
            self.uploads += 1;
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

        let _ = &self.target;
        Ok(need_upload)
    }

    pub unsafe fn move_to(&mut self, x: i32, y: i32, w: i32, h: i32, active_rois: &[CaptureRoiSpec]) -> bool {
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

    pub unsafe fn set_visible(&mut self, visible: bool) {
        if self.visible != visible {
            ShowWindow(self.hwnd, if visible { SW_SHOWNOACTIVATE } else { SW_HIDE });
            self.visible = visible;
        }
    }
}

impl Drop for DCompLayer {
    fn drop(&mut self) {
        unsafe {
            let _ = self.visual.SetContent(None);
            self.swapchain = None;
            if !self.hwnd.is_null() {
                ShowWindow(self.hwnd, SW_HIDE);
                DestroyWindow(self.hwnd);
                self.hwnd = null_mut();
            }
        }
    }
}
