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

use std::collections::HashMap;
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::ptr::{null, null_mut};
use std::sync::OnceLock;

use pa_protocol::{resolve_geometric_affinity, AffinityPolicy, CaptureRoiSpec, ScreenRect};
use windows::core::Interface;
use windows::Win32::Foundation::{HWND as WinHwnd, POINT as WinPoint};
use windows::Win32::Graphics::Direct3D::{
    D3D_DRIVER_TYPE_HARDWARE, D3D_FEATURE_LEVEL, D3D_FEATURE_LEVEL_11_0, D3D_FEATURE_LEVEL_11_1,
};
use windows::Win32::Graphics::Direct3D11::{
    D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D, D3D11_BOX,
    D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_SDK_VERSION,
};
use windows::Win32::Graphics::DirectComposition::{
    DCompositionCreateDevice, IDCompositionDevice, IDCompositionSurface, IDCompositionTarget,
    IDCompositionVisual,
};
use windows::Win32::Graphics::Dxgi::Common::{
    DXGI_ALPHA_MODE_PREMULTIPLIED, DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_SAMPLE_DESC,
};
use windows::Win32::Graphics::Dxgi::{
    IDXGIDevice, IDXGIFactory2, IDXGISwapChain1, DXGI_PRESENT, DXGI_SCALING_STRETCH,
    DXGI_SWAP_CHAIN_DESC1, DXGI_SWAP_EFFECT_FLIP_DISCARD, DXGI_USAGE_RENDER_TARGET_OUTPUT,
};
use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, WPARAM};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DestroyWindow, RegisterClassExW,
    SetLayeredWindowAttributes, SetWindowDisplayAffinity, SetWindowPos, ShowWindow,
    HTTRANSPARENT, HWND_TOPMOST, LWA_ALPHA, SWP_NOACTIVATE, SWP_NOSIZE, SWP_NOZORDER,
    SWP_SHOWWINDOW, SW_HIDE, SW_SHOWNOACTIVATE, WM_ERASEBKGND, WM_NCHITTEST, WNDCLASSEXW,
    WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_NOREDIRECTIONBITMAP, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
    WS_EX_TRANSPARENT, WS_POPUP,
};

unsafe extern "system" fn overlay_wndproc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        WM_ERASEBKGND => 1,
        WM_NCHITTEST => HTTRANSPARENT as LRESULT,
        _ => DefWindowProcW(hwnd, msg, wparam, lparam),
    }
}

/// Registers a clean zero-background Win32 window class (`hbrBackground = NULL`, no GDI Static brush)
/// shared across both GDI Layered and DirectComposition overlay HWNDs.
pub fn ensure_overlay_window_class() -> &'static [u16] {
    static CLASS_NAME: OnceLock<Vec<u16>> = OnceLock::new();
    CLASS_NAME
        .get_or_init(|| unsafe {
            let name: Vec<u16> = OsStr::new("PA_OverlayWindowCls")
                .encode_wide()
                .chain(core::iter::once(0))
                .collect();
            let hinst = GetModuleHandleW(null());
            let wc = WNDCLASSEXW {
                cbSize: core::mem::size_of::<WNDCLASSEXW>() as u32,
                style: 0,
                lpfnWndProc: Some(overlay_wndproc),
                cbClsExtra: 0,
                cbWndExtra: 0,
                hInstance: hinst,
                hIcon: null_mut(),
                hCursor: null_mut(),
                hbrBackground: null_mut(),
                lpszMenuName: null(),
                lpszClassName: name.as_ptr(),
                hIconSm: null_mut(),
            };
            let _ = RegisterClassExW(&wc);
            name
        })
        .as_slice()
}

/// Only 2D cursor-visible overlays need `WS_EX_LAYERED` for win32k `WM_MOUSEWHEEL` / `WM_SETCURSOR`
/// cross-process pass-through over stash/inventory grids. Pure 3D non-interactive HUD layers
/// (`compass_hud`, `hotkey_hud`) omit `WS_EX_LAYERED` so Windows 11 / AMD & NVIDIA drivers preserve
/// Hardware Multi-Plane Overlay (MPO) / Independent Flip (`iFlip`) over DX12 games!
#[inline]
pub fn layer_needs_2d_wheel_passthrough(layer_id: &str) -> bool {
    !matches!(layer_id, "compass_hud" | "hotkey_hud")
}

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
    pub commits: u64,
    scaled_scratch: Vec<u8>,
}

impl DCompLayer {
    pub unsafe fn create(ctx: &DCompContext, layer_id: &str) -> Result<Self, String> {
        Self::create_with_layered_flag(ctx, layer_id, layer_needs_2d_wheel_passthrough(layer_id))
    }

    pub unsafe fn create_with_layered_flag(
        ctx: &DCompContext,
        layer_id: &str,
        include_ws_ex_layered: bool,
    ) -> Result<Self, String> {
        let cls = ensure_overlay_window_class();
        let title: Vec<u16> = OsStr::new(&format!("PA_DCompOverlay_{layer_id}"))
            .encode_wide()
            .chain(core::iter::once(0))
            .collect();
        // Pure `WS_EX_NOREDIRECTIONBITMAP` for 3D non-interactive HUDs (`compass_hud`, `hotkey_hud`)
        // to preserve Hardware MPO / Independent Flip over DX12; include `WS_EX_LAYERED` on 2D
        // cursor-visible overlays (or when `dcomp_layered` A/B mode explicitly tests win32k click-through).
        let mut ex_style = WS_EX_NOACTIVATE
            | WS_EX_NOREDIRECTIONBITMAP
            | WS_EX_TOOLWINDOW
            | WS_EX_TRANSPARENT
            | WS_EX_TOPMOST;
        if include_ws_ex_layered {
            ex_style |= WS_EX_LAYERED;
        }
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
        if include_ws_ex_layered {
            // Initialize alpha=255 layered state when combining WS_EX_LAYERED with WS_EX_NOREDIRECTIONBITMAP
            let _ = SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA);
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
            commits: 0,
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
            self.commits += 1;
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

/// Sprite placement descriptor for zero-upload DirectComposition visual-tree presentation.
/// Each unique `(key, w, h)` sprite is rendered and uploaded ONCE into a static `IDCompositionSurface`;
/// subsequent 60 FPS motion calls ONLY `IDCompositionVisual::SetOffsetX2` / `SetOffsetY2` + `Commit()`
/// with `0` `D3D11 UpdateSubresource` calls and `0` `IDXGISwapChain::Present()` calls!
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SpritePlacement {
    pub key: String,
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

struct CachedDCompSprite {
    surface: IDCompositionSurface,
    visual: IDCompositionVisual,
    w: i32,
    h: i32,
    attached: bool,
    last_x: i32,
    last_y: i32,
    last_used_tick: u64,
}

const MAX_CACHED_SPRITES: usize = 64;

/// Zero-Upload DirectComposition Hardware Sprite Tree Layer (`v4.8.4`).
///
/// Uses pure `WS_EX_NOREDIRECTIONBITMAP` (zero `WS_EX_LAYERED`, zero `IDXGISwapChain`) +
/// cached static `IDCompositionSurface` child visuals so moving HUD markers at 60 FPS over
/// DX12 games submits ZERO D3D11 GPU command buffers during camera rotation!
pub struct DCompSpriteLayer {
    pub hwnd: HWND,
    target: IDCompositionTarget,
    root_visual: IDCompositionVisual,
    sprites: HashMap<String, CachedDCompSprite>,
    tick: u64,
    pub rect: ScreenRect,
    pub visible: bool,
    pub policy: AffinityPolicy,
    pub applied_affinity: u32,
    pub uploads: u64,
    pub moves: u64,
    pub commits: u64,
    pub force_ws_ex_layered: bool,
}

impl DCompSpriteLayer {
    pub unsafe fn create(ctx: &DCompContext, layer_id: &str) -> Result<Self, String> {
        Self::create_with_layered_flag(ctx, layer_id, layer_needs_2d_wheel_passthrough(layer_id))
    }

    pub unsafe fn create_with_layered_flag(
        ctx: &DCompContext,
        layer_id: &str,
        include_ws_ex_layered: bool,
    ) -> Result<Self, String> {
        let cls = ensure_overlay_window_class();
        let title: Vec<u16> = OsStr::new(&format!("PA_DCompSprite_{layer_id}"))
            .encode_wide()
            .chain(core::iter::once(0))
            .collect();
        // Pure DirectComposition MPO window (NO `WS_EX_LAYERED` in `dcomp_d3d11`; enabled with
        // `SetLayeredWindowAttributes(LWA_ALPHA)` in `dcomp_layered` A/B mode)
        let mut ex_style = WS_EX_NOACTIVATE
            | WS_EX_NOREDIRECTIONBITMAP
            | WS_EX_TOOLWINDOW
            | WS_EX_TRANSPARENT
            | WS_EX_TOPMOST;
        if include_ws_ex_layered {
            ex_style |= WS_EX_LAYERED;
        }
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
            return Err("CreateWindowExW(DCompSpriteLayer) failed".into());
        }
        if include_ws_ex_layered {
            // Required on Windows 10/11 when WS_EX_LAYERED is combined with WS_EX_NOREDIRECTIONBITMAP
            // over IDCompositionSurface child visuals so DWM composites the visual tree cleanly!
            let _ = SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA);
        }

        let win_hwnd = WinHwnd(hwnd as *mut core::ffi::c_void);
        let target = ctx
            .dcomp_device
            .CreateTargetForHwnd(win_hwnd, true)
            .map_err(|e| {
                DestroyWindow(hwnd);
                format!("CreateTargetForHwnd(sprite) failed: {e}")
            })?;
        let root_visual = ctx.dcomp_device.CreateVisual().map_err(|e| {
            DestroyWindow(hwnd);
            format!("CreateVisual(sprite root) failed: {e}")
        })?;
        target.SetRoot(&root_visual).map_err(|e| {
            DestroyWindow(hwnd);
            format!("SetRoot(sprite root) failed: {e}")
        })?;

        Ok(Self {
            hwnd,
            target,
            root_visual,
            sprites: HashMap::new(),
            tick: 0,
            rect: ScreenRect { x: 0, y: 0, w: 0, h: 0 },
            visible: false,
            policy: AffinityPolicy::AutoDisjoint,
            applied_affinity: u32::MAX,
            uploads: 0,
            moves: 0,
            commits: 0,
            force_ws_ex_layered: include_ws_ex_layered,
        })
    }

    pub unsafe fn sync_affinity(&mut self, active_rois: &[CaptureRoiSpec]) {
        let desired = resolve_geometric_affinity(self.policy, self.rect, active_rois);
        if desired != self.applied_affinity {
            let _ = SetWindowDisplayAffinity(self.hwnd, desired);
            self.applied_affinity = desired;
        }
    }

    unsafe fn upload_sprite_surface(
        ctx: &DCompContext,
        w: i32,
        h: i32,
        bgra_premul: &[u8],
    ) -> Result<(IDCompositionSurface, IDCompositionVisual), String> {
        let uw = w.max(1) as u32;
        let uh = h.max(1) as u32;
        let expected_len = (uw as usize) * (uh as usize) * 4;
        if bgra_premul.len() < expected_len {
            return Err("Sprite BGRA buffer smaller than sprite dimensions".into());
        }
        let surface = ctx
            .dcomp_device
            .CreateSurface(
                uw,
                uh,
                DXGI_FORMAT_B8G8R8A8_UNORM,
                DXGI_ALPHA_MODE_PREMULTIPLIED,
            )
            .map_err(|e| format!("CreateSurface({uw}x{uh}) failed: {e}"))?;

        let mut offset = WinPoint { x: 0, y: 0 };
        let tex: ID3D11Texture2D = surface
            .BeginDraw(None, &mut offset)
            .map_err(|e| format!("IDCompositionSurface::BeginDraw({uw}x{uh}) failed: {e}"))?;
        let dst_box = D3D11_BOX {
            left: offset.x.max(0) as u32,
            top: offset.y.max(0) as u32,
            front: 0,
            right: (offset.x.max(0) as u32) + uw,
            bottom: (offset.y.max(0) as u32) + uh,
            back: 1,
        };
        ctx.d3d_ctx.UpdateSubresource(
            &tex,
            0,
            Some(&dst_box),
            bgra_premul.as_ptr() as *const core::ffi::c_void,
            uw * 4,
            0,
        );
        // Release the D3D11 surface texture reference strictly before `EndDraw`
        drop(tex);
        surface
            .EndDraw()
            .map_err(|e| format!("IDCompositionSurface::EndDraw failed: {e}"))?;

        let visual = ctx
            .dcomp_device
            .CreateVisual()
            .map_err(|e| format!("CreateVisual(sprite child) failed: {e}"))?;
        visual
            .SetContent(&surface)
            .map_err(|e| format!("child visual.SetContent failed: {e}"))?;
        Ok((surface, visual))
    }

    pub unsafe fn present_sprites<F>(
        &mut self,
        ctx: &DCompContext,
        rect: ScreenRect,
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
        let prev_rect = self.rect;
        self.rect = rect;
        self.policy = policy;
        self.sync_affinity(active_rois);

        if prev_rect != rect {
            SetWindowPos(
                self.hwnd,
                HWND_TOPMOST,
                rect.x,
                rect.y,
                rect.w,
                rect.h,
                SWP_NOACTIVATE | SWP_NOZORDER,
            );
        }

        let mut new_uploads = 0u64;
        let mut tree_dirty = false;
        let mut any_moved = false;

        // 1. Ensure every requested placement exists in VRAM cache & mark `last_used_tick = cur_tick`
        for p in placements {
            if p.w <= 0 || p.h <= 0 {
                continue;
            }
            let needs_create = match self.sprites.get(&p.key) {
                Some(sp) => sp.w != p.w || sp.h != p.h,
                None => true,
            };
            if needs_create {
                if let Some(old) = self.sprites.remove(&p.key) {
                    if old.attached {
                        let _ = self.root_visual.RemoveVisual(&old.visual);
                    }
                    let _ = old.visual.SetContent(None);
                }
                let bgra = render_sprite(&p.key, p.w, p.h);
                let (surface, visual) = Self::upload_sprite_surface(ctx, p.w, p.h, &bgra)?;
                self.sprites.insert(
                    p.key.clone(),
                    CachedDCompSprite {
                        surface,
                        visual,
                        w: p.w,
                        h: p.h,
                        attached: false,
                        last_x: i32::MIN,
                        last_y: i32::MIN,
                        last_used_tick: cur_tick,
                    },
                );
                self.uploads += 1;
                new_uploads += 1;
                tree_dirty = true;
            } else if let Some(sp) = self.sprites.get_mut(&p.key) {
                sp.last_used_tick = cur_tick;
            }
        }

        // 2. Detach any previously visible child visuals that are NOT in this frame's placements
        //    (keeps their `IDCompositionSurface` warm in VRAM cache for instant 0-upload re-attach!)
        for sp in self.sprites.values_mut() {
            if sp.attached && sp.last_used_tick != cur_tick {
                let _ = self.root_visual.RemoveVisual(&sp.visual);
                sp.attached = false;
                tree_dirty = true;
            }
        }

        // 3. Attach active visuals in draw order & apply pure GPU `SetOffsetX2` / `SetOffsetY2`
        for p in placements {
            if p.w <= 0 || p.h <= 0 {
                continue;
            }
            if let Some(sp) = self.sprites.get_mut(&p.key) {
                if !sp.attached {
                    self.root_visual
                        .AddVisual(&sp.visual, true, None)
                        .map_err(|e| format!("AddVisual failed: {e}"))?;
                    sp.attached = true;
                    tree_dirty = true;
                }
                if sp.last_x != p.x {
                    sp.visual
                        .SetOffsetX2(p.x as f32)
                        .map_err(|e| format!("SetOffsetX2 failed: {e}"))?;
                    sp.last_x = p.x;
                    any_moved = true;
                    tree_dirty = true;
                }
                if sp.last_y != p.y {
                    sp.visual
                        .SetOffsetY2(p.y as f32)
                        .map_err(|e| format!("SetOffsetY2 failed: {e}"))?;
                    sp.last_y = p.y;
                    any_moved = true;
                    tree_dirty = true;
                }
            }
        }

        // 4. Evict oldest detached sprites if cache exceeds `MAX_CACHED_SPRITES`
        if self.sprites.len() > MAX_CACHED_SPRITES {
            let mut stale_keys: Vec<(u64, String)> = self
                .sprites
                .iter()
                .filter(|(_, sp)| !sp.attached)
                .map(|(k, sp)| (sp.last_used_tick, k.clone()))
                .collect();
            stale_keys.sort_by_key(|(t, _)| *t);
            let remove_n = self.sprites.len().saturating_sub(MAX_CACHED_SPRITES);
            for (_, k) in stale_keys.into_iter().take(remove_n) {
                if let Some(sp) = self.sprites.remove(&k) {
                    let _ = sp.visual.SetContent(None);
                }
            }
        }

        // 5. Single atomic DWM composition commit (0 D3D11 SwapChain Presents!)
        if tree_dirty {
            ctx.dcomp_device
                .Commit()
                .map_err(|e| format!("DComposition::Commit(sprite) failed: {e}"))?;
            self.commits += 1;
            if any_moved && new_uploads == 0 {
                self.moves += 1;
            }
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
        Ok((new_uploads, tree_dirty))
    }

    pub unsafe fn move_to(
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

impl Drop for DCompSpriteLayer {
    fn drop(&mut self) {
        unsafe {
            for (_, sp) in self.sprites.drain() {
                if sp.attached {
                    let _ = self.root_visual.RemoveVisual(&sp.visual);
                }
                let _ = sp.visual.SetContent(None);
                let _ = sp.surface;
            }
            if !self.hwnd.is_null() {
                ShowWindow(self.hwnd, SW_HIDE);
                DestroyWindow(self.hwnd);
                self.hwnd = null_mut();
            }
        }
    }
}
