//! Hardware GPU DXGI Desktop Duplication Tiny-ROI Subregion Capturer.
//!
//! Eliminates `GDI GetDC(0) + BitBlt` DX12->GDI synchronous pipeline flushes during 3D gameplay:
//! - Uses `IDXGIOutput1::DuplicateOutput` on the monitor hosting the requested ROI
//! - Copies ONLY the requested tiny sub-rectangle (e.g., `883x86` top compass strip = `303 KB`)
//!   via `ID3D11DeviceContext::CopySubresourceRegion` into a reusable `D3D11_USAGE_STAGING` texture
//! - Returns `DxgiCaptureStatus::Unchanged` in ~0.02 ms on `DXGI_ERROR_WAIT_TIMEOUT` (0 GPU copies)
//! - Cleanly recovers from `DXGI_ERROR_ACCESS_LOST` (alt-tab, resolution/HDR switch) and allows
//!   seamless fallback to GDI DIB capture if unavailable (RDP / UAC / headless session).

use std::ptr::null_mut;
use std::time::{Duration, Instant};

use pa_protocol::ScreenRect;
use windows::core::Interface;
use windows::Win32::Graphics::Direct3D::{
    D3D_DRIVER_TYPE_UNKNOWN, D3D_FEATURE_LEVEL, D3D_FEATURE_LEVEL_11_0, D3D_FEATURE_LEVEL_11_1,
};
use windows::Win32::Graphics::Direct3D11::{
    D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D, D3D11_BOX,
    D3D11_CPU_ACCESS_READ, D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_MAPPED_SUBRESOURCE,
    D3D11_MAP_FLAG_DO_NOT_WAIT, D3D11_MAP_READ, D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC,
    D3D11_USAGE_STAGING,
};
use windows::Win32::Graphics::Dxgi::Common::{DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_SAMPLE_DESC};
use windows::Win32::Graphics::Dxgi::{
    CreateDXGIFactory1, IDXGIFactory1, IDXGIOutput1, IDXGIOutputDuplication,
    DXGI_ERROR_ACCESS_LOST, DXGI_ERROR_WAIT_TIMEOUT, DXGI_ERROR_WAS_STILL_DRAWING,
    DXGI_OUTDUPL_FRAME_INFO,
};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DxgiCaptureStatus {
    /// New desktop frame acquired and tight BGR24 written into output buffer.
    Fresh,
    /// Desktop did not present a new frame since last poll (`DXGI_ERROR_WAIT_TIMEOUT`, 0 GPU copy).
    Unchanged,
    /// Duplication unavailable or lost (`ACCESS_LOST` / RDP / unsupported monitor) — caller should fall back.
    FallbackNeeded,
}

/// Controls when `IDXGIOutputDuplication::ReleaseFrame` is called (`v4.8.21` A/B isolation):
/// - `Immediate`: calls `ReleaseFrame()` right after `CopySubresourceRegion` (`v4.8.20` baseline).
/// - `BeforeNextAcquire`: holds the duplication frame across the poll sleep interval (after dropping
///   the `ID3D11Texture2D` resource reference) and releases it immediately before the next
///   `AcquireNextFrame` (or on `reset()` / `Drop` / idle timeout), per Microsoft DXGI recommendation
///   so the OS coalesces desktop updates instead of copying every 90Hz game present.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DxgiReleasePolicy {
    Immediate,
    BeforeNextAcquire,
}

/// Sub-phase isolation mode for pinpointing exact DXGI Desktop Duplication overhead (`v4.8.21`):
/// - `FullReadback`: normal `AcquireNextFrame` -> `CopySubresourceRegion` -> `Map(DO_NOT_WAIT)` BGR24 copy.
/// - `AcquireReleaseOnly`: `AcquireNextFrame` + `ReleaseFrame` only (`0` GPU `CopySubresourceRegion`, `0` CPU `Map`).
/// - `CopyNoMap`: `AcquireNextFrame` + `CopySubresourceRegion` only (`0` CPU `Map` / BGR24 conversion).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DxgiSubPhaseMode {
    FullReadback,
    AcquireReleaseOnly,
    CopyNoMap,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct DxgiCaptureOptions {
    pub release_policy: DxgiReleasePolicy,
    pub sub_phase: DxgiSubPhaseMode,
}

impl Default for DxgiCaptureOptions {
    fn default() -> Self {
        Self {
            release_policy: DxgiReleasePolicy::Immediate,
            sub_phase: DxgiSubPhaseMode::FullReadback,
        }
    }
}

impl DxgiCaptureOptions {
    pub fn from_backend_pref(pref: &str) -> Option<Self> {
        match pref.trim().to_ascii_lowercase().as_str() {
            "" | "auto" | "dxgi" | "dxgi_duplication" | "dxgi_immediate" => Some(Self {
                release_policy: DxgiReleasePolicy::Immediate,
                sub_phase: DxgiSubPhaseMode::FullReadback,
            }),
            "dxgi_hold" | "dxgi_duplication_hold" | "dxgi_deferred_release" => Some(Self {
                release_policy: DxgiReleasePolicy::BeforeNextAcquire,
                sub_phase: DxgiSubPhaseMode::FullReadback,
            }),
            "dxgi_acquire_only" => Some(Self {
                release_policy: DxgiReleasePolicy::Immediate,
                sub_phase: DxgiSubPhaseMode::AcquireReleaseOnly,
            }),
            "dxgi_acquire_only_hold" => Some(Self {
                release_policy: DxgiReleasePolicy::BeforeNextAcquire,
                sub_phase: DxgiSubPhaseMode::AcquireReleaseOnly,
            }),
            "dxgi_copy_no_map" => Some(Self {
                release_policy: DxgiReleasePolicy::Immediate,
                sub_phase: DxgiSubPhaseMode::CopyNoMap,
            }),
            _ => None,
        }
    }

    pub fn label(self) -> &'static str {
        match (self.release_policy, self.sub_phase) {
            (DxgiReleasePolicy::Immediate, DxgiSubPhaseMode::FullReadback) => "dxgi_duplication",
            (DxgiReleasePolicy::BeforeNextAcquire, DxgiSubPhaseMode::FullReadback) => {
                "dxgi_duplication_hold"
            }
            (DxgiReleasePolicy::Immediate, DxgiSubPhaseMode::AcquireReleaseOnly) => {
                "dxgi_acquire_only"
            }
            (DxgiReleasePolicy::BeforeNextAcquire, DxgiSubPhaseMode::AcquireReleaseOnly) => {
                "dxgi_acquire_only_hold"
            }
            (_, DxgiSubPhaseMode::CopyNoMap) => "dxgi_copy_no_map",
        }
    }
}

const RING_SLOTS: usize = 3;

pub struct DxgiRoiCapturer {
    d3d_device: Option<ID3D11Device>,
    d3d_ctx: Option<ID3D11DeviceContext>,
    dupl: Option<IDXGIOutputDuplication>,
    holding_frame: bool,
    monitor_bounds: ScreenRect,
    /// 3-slot asynchronous staging ring buffer (`DO_NOT_WAIT`): eliminates 12ms+ synchronous
    /// GPU->CPU pipeline stalls while capturing live DX12 games.
    staging_ring: [Option<ID3D11Texture2D>; RING_SLOTS],
    ring_filled: [bool; RING_SLOTS],
    ring_write_idx: usize,
    staging_w: u32,
    staging_h: u32,
    retry_after: Instant,
    pub total_fresh: u64,
    pub total_unchanged: u64,
    pub total_still_drawing_skips: u64,
    pub total_fallbacks: u64,
    pub total_access_lost: u64,
    pub last_error: Option<String>,
}

impl Default for DxgiRoiCapturer {
    fn default() -> Self {
        Self::new()
    }
}

impl DxgiRoiCapturer {
    pub fn new() -> Self {
        Self {
            d3d_device: None,
            d3d_ctx: None,
            dupl: None,
            holding_frame: false,
            monitor_bounds: ScreenRect { x: 0, y: 0, w: 0, h: 0 },
            staging_ring: [None, None, None],
            ring_filled: [false; RING_SLOTS],
            ring_write_idx: 0,
            staging_w: 0,
            staging_h: 0,
            retry_after: Instant::now() - Duration::from_secs(10),
            total_fresh: 0,
            total_unchanged: 0,
            total_still_drawing_skips: 0,
            total_fallbacks: 0,
            total_access_lost: 0,
            last_error: None,
        }
    }

    pub fn is_ready(&self) -> bool {
        self.dupl.is_some()
    }

    pub fn is_holding_frame(&self) -> bool {
        self.holding_frame && self.dupl.is_some()
    }

    /// Explicitly releases a held `IDXGIOutputDuplication` frame if `BeforeNextAcquire` policy left one acquired.
    pub fn release_held_frame(&mut self) {
        if self.holding_frame {
            if let Some(ref dupl) = self.dupl {
                unsafe {
                    let _ = dupl.ReleaseFrame();
                }
            }
            self.holding_frame = false;
        }
    }

    pub fn reset(&mut self) {
        self.release_held_frame();
        self.dupl = None;
        self.staging_ring = [None, None, None];
        self.ring_filled = [false; RING_SLOTS];
        self.ring_write_idx = 0;
        self.staging_w = 0;
        self.staging_h = 0;
        self.d3d_ctx = None;
        self.d3d_device = None;
        self.monitor_bounds = ScreenRect { x: 0, y: 0, w: 0, h: 0 };
    }

    fn rect_inside_monitor(&self, rect: ScreenRect) -> bool {
        let m = self.monitor_bounds;
        m.is_valid()
            && rect.x >= m.x
            && rect.y >= m.y
            && rect.x + rect.w <= m.x + m.w
            && rect.y + rect.h <= m.y + m.h
    }

    fn ensure_duplication_for_rect(&mut self, rect: ScreenRect) -> Result<(), String> {
        if self.dupl.is_some() && self.rect_inside_monitor(rect) {
            return Ok(());
        }
        if Instant::now() < self.retry_after {
            return Err("dxgi_cooldown".into());
        }
        self.reset();

        unsafe {
            let factory: IDXGIFactory1 = CreateDXGIFactory1()
                .map_err(|e| format!("CreateDXGIFactory1 failed: {e}"))?;

            let mut adapter_idx = 0u32;
            while let Ok(adapter) = factory.EnumAdapters1(adapter_idx) {
                let mut out_idx = 0u32;
                while let Ok(output) = adapter.EnumOutputs(out_idx) {
                    if let Ok(desc) = output.GetDesc() {
                        let rc = desc.DesktopCoordinates;
                        let mrect = ScreenRect {
                            x: rc.left,
                            y: rc.top,
                            w: rc.right - rc.left,
                            h: rc.bottom - rc.top,
                        };
                        let cx = rect.x + rect.w / 2;
                        let cy = rect.y + rect.h / 2;
                        let contains_center = cx >= mrect.x
                            && cx < mrect.x + mrect.w
                            && cy >= mrect.y
                            && cy < mrect.y + mrect.h;
                        if contains_center && mrect.is_valid() {
                            let feature_levels =
                                [D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0];
                            let mut dev_opt: Option<ID3D11Device> = None;
                            let mut ctx_opt: Option<ID3D11DeviceContext> = None;
                            let mut fl = D3D_FEATURE_LEVEL(0);

                            D3D11CreateDevice(
                                &adapter,
                                D3D_DRIVER_TYPE_UNKNOWN,
                                None,
                                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                                Some(&feature_levels),
                                D3D11_SDK_VERSION,
                                Some(&mut dev_opt),
                                Some(&mut fl),
                                Some(&mut ctx_opt),
                            )
                            .map_err(|e| format!("DXGI D3D11CreateDevice failed: {e}"))?;

                            let device = dev_opt.ok_or("D3D11 device null")?;
                            let ctx = ctx_opt.ok_or("D3D11 ctx null")?;
                            let output1: IDXGIOutput1 = output
                                .cast()
                                .map_err(|e| format!("IDXGIOutput1 cast failed: {e}"))?;
                            let dupl = output1
                                .DuplicateOutput(&device)
                                .map_err(|e| format!("DuplicateOutput failed: {e}"))?;

                            self.d3d_device = Some(device);
                            self.d3d_ctx = Some(ctx);
                            self.dupl = Some(dupl);
                            self.monitor_bounds = mrect;
                            self.last_error = None;
                            return Ok(());
                        }
                    }
                    out_idx += 1;
                }
                adapter_idx += 1;
            }
        }
        Err("No matching DXGI output found for ROI".into())
    }

    fn ensure_staging(&mut self, w: u32, h: u32) -> Result<(), String> {
        if self.staging_ring[0].is_some() && self.staging_w == w && self.staging_h == h {
            return Ok(());
        }
        let dev = self.d3d_device.as_ref().ok_or("D3D11 device missing")?;
        let desc = D3D11_TEXTURE2D_DESC {
            Width: w,
            Height: h,
            MipLevels: 1,
            ArraySize: 1,
            Format: DXGI_FORMAT_B8G8R8A8_UNORM,
            SampleDesc: DXGI_SAMPLE_DESC {
                Count: 1,
                Quality: 0,
            },
            Usage: D3D11_USAGE_STAGING,
            BindFlags: 0,
            CPUAccessFlags: D3D11_CPU_ACCESS_READ.0 as u32,
            MiscFlags: 0,
        };
        let mut ring: [Option<ID3D11Texture2D>; RING_SLOTS] = [None, None, None];
        for slot in &mut ring {
            let mut tex_opt: Option<ID3D11Texture2D> = None;
            unsafe {
                dev.CreateTexture2D(&desc, None, Some(&mut tex_opt))
                    .map_err(|e| format!("CreateTexture2D(staging {w}x{h}) failed: {e}"))?;
            }
            *slot = tex_opt;
        }
        self.staging_ring = ring;
        self.ring_filled = [false; RING_SLOTS];
        self.ring_write_idx = 0;
        self.staging_w = w;
        self.staging_h = h;
        Ok(())
    }

    /// Capture tight BGR24 ROI from the GPU desktop surface via `CopySubresourceRegion` (0 GDI `BitBlt`).
    pub fn capture_bgr_into(&mut self, rect: ScreenRect, out: &mut Vec<u8>) -> DxgiCaptureStatus {
        self.capture_bgr_into_with_options(rect, out, DxgiCaptureOptions::default())
    }

    /// Capture tight BGR24 ROI with explicit `ReleaseFrame` timing & sub-phase isolation (`v4.8.21`).
    pub fn capture_bgr_into_with_options(
        &mut self,
        rect: ScreenRect,
        out: &mut Vec<u8>,
        opts: DxgiCaptureOptions,
    ) -> DxgiCaptureStatus {
        if !rect.is_valid() {
            self.release_held_frame();
            return DxgiCaptureStatus::FallbackNeeded;
        }
        if let Err(e) = self.ensure_duplication_for_rect(rect) {
            if e != "dxgi_cooldown" {
                self.last_error = Some(e);
                self.retry_after = Instant::now() + Duration::from_millis(1200);
            }
            self.total_fallbacks += 1;
            return DxgiCaptureStatus::FallbackNeeded;
        }

        // Clamp ROI strictly within the duplicated monitor bounds
        let rel_x = (rect.x - self.monitor_bounds.x).max(0);
        let rel_y = (rect.y - self.monitor_bounds.y).max(0);
        if rel_x + rect.w > self.monitor_bounds.w || rel_y + rect.h > self.monitor_bounds.h {
            self.release_held_frame();
            self.total_fallbacks += 1;
            return DxgiCaptureStatus::FallbackNeeded;
        }

        let w = rect.w as u32;
        let h = rect.h as u32;
        if opts.sub_phase != DxgiSubPhaseMode::AcquireReleaseOnly {
            if let Err(e) = self.ensure_staging(w, h) {
                self.release_held_frame();
                self.last_error = Some(e);
                self.total_fallbacks += 1;
                return DxgiCaptureStatus::FallbackNeeded;
            }
        }

        // Microsoft DXGI recommendation: if holding previous frame (`BeforeNextAcquire`), release it
        // right before calling `AcquireNextFrame` so OS desktop surface updates coalesce across the poll gap!
        if self.holding_frame {
            if let Some(ref dupl) = self.dupl {
                let rel_hr = unsafe { dupl.ReleaseFrame() };
                self.holding_frame = false;
                if let Err(err) = rel_hr {
                    if err.code() == DXGI_ERROR_ACCESS_LOST {
                        self.total_access_lost += 1;
                        self.reset();
                        self.retry_after = Instant::now() + Duration::from_millis(800);
                        self.last_error = Some(format!("ReleaseFrame ACCESS_LOST: {err}"));
                        self.total_fallbacks += 1;
                        return DxgiCaptureStatus::FallbackNeeded;
                    }
                }
            } else {
                self.holding_frame = false;
            }
        }

        unsafe {
            let dupl = self.dupl.as_ref().unwrap();
            let mut info = DXGI_OUTDUPL_FRAME_INFO::default();
            let mut res_opt = None;
            let acq = dupl.AcquireNextFrame(0, &mut info, &mut res_opt);
            let mut submitted_new_copy = false;
            match acq {
                Ok(()) => {
                    // Skip cursor-only updates (`LastPresentTime == 0`) with 0 GPU copies
                    if info.LastPresentTime != 0
                        && opts.sub_phase != DxgiSubPhaseMode::AcquireReleaseOnly
                    {
                        if let Some(desktop_res) = res_opt.take() {
                            if let Ok(desktop_tex) = desktop_res.cast::<ID3D11Texture2D>() {
                                let src_box = D3D11_BOX {
                                    left: rel_x as u32,
                                    top: rel_y as u32,
                                    front: 0,
                                    right: (rel_x as u32) + w,
                                    bottom: (rel_y as u32) + h,
                                    back: 1,
                                };
                                let ctx = self.d3d_ctx.as_ref().unwrap();
                                let write_slot = self.ring_write_idx;
                                let staging = self.staging_ring[write_slot].as_ref().unwrap();
                                ctx.CopySubresourceRegion(
                                    staging,
                                    0,
                                    0,
                                    0,
                                    0,
                                    &desktop_tex,
                                    0,
                                    Some(&src_box),
                                );
                                self.ring_filled[write_slot] = true;
                                self.ring_write_idx = (write_slot + 1) % RING_SLOTS;
                                submitted_new_copy = true;
                            }
                        }
                    } else {
                        // Drop `IDXGIResource` reference promptly even when skipping GPU copy
                        drop(res_opt.take());
                    }

                    match opts.release_policy {
                        DxgiReleasePolicy::Immediate => {
                            let _ = dupl.ReleaseFrame();
                            self.holding_frame = false;
                        }
                        DxgiReleasePolicy::BeforeNextAcquire => {
                            self.holding_frame = true;
                        }
                    }

                    if opts.sub_phase == DxgiSubPhaseMode::AcquireReleaseOnly {
                        return if info.LastPresentTime != 0 {
                            self.total_fresh += 1;
                            DxgiCaptureStatus::Fresh
                        } else {
                            self.total_unchanged += 1;
                            DxgiCaptureStatus::Unchanged
                        };
                    }
                    if opts.sub_phase == DxgiSubPhaseMode::CopyNoMap {
                        if submitted_new_copy {
                            let last_written = (self.ring_write_idx + RING_SLOTS - 1) % RING_SLOTS;
                            self.ring_filled[last_written] = false;
                            self.total_fresh += 1;
                            return DxgiCaptureStatus::Fresh;
                        } else {
                            self.total_unchanged += 1;
                            return DxgiCaptureStatus::Unchanged;
                        }
                    }
                }
                Err(err) => {
                    if err.code() == DXGI_ERROR_WAIT_TIMEOUT {
                        if opts.sub_phase != DxgiSubPhaseMode::FullReadback {
                            self.total_unchanged += 1;
                            return DxgiCaptureStatus::Unchanged;
                        }
                        // Even when no brand-new desktop frame arrived this tick, drain a previously
                        // queued ring slot if one is still waiting to be read back!
                        if !self.ring_filled.iter().any(|&f| f) {
                            self.total_unchanged += 1;
                            return DxgiCaptureStatus::Unchanged;
                        }
                    } else {
                        if err.code() == DXGI_ERROR_ACCESS_LOST {
                            self.total_access_lost += 1;
                            self.reset();
                            self.retry_after = Instant::now() + Duration::from_millis(800);
                        }
                        self.last_error = Some(format!("AcquireNextFrame: {err}"));
                        self.total_fallbacks += 1;
                        return DxgiCaptureStatus::FallbackNeeded;
                    }
                }
            }

            // Probe completed ring slots newest-first WITHOUT EVER BLOCKING the GPU pipeline!
            // `last_written` was just queued on this call (`(ring_write_idx + 2) % 3`);
            // `prev_1` (`(ring_write_idx + 1) % 3`) was queued 1 poll ago and is already finished on GPU.
            let ctx = self.d3d_ctx.as_ref().unwrap();
            let last_written = (self.ring_write_idx + RING_SLOTS - 1) % RING_SLOTS;
            let prev_1 = (self.ring_write_idx + RING_SLOTS - 2) % RING_SLOTS;
            let prev_2 = self.ring_write_idx;
            let probe_order = if submitted_new_copy {
                [prev_1, prev_2, last_written]
            } else {
                [last_written, prev_1, prev_2]
            };

            let mut read_slot_opt: Option<(usize, D3D11_MAPPED_SUBRESOURCE)> = None;
            let mut saw_still_drawing = false;
            for &si in &probe_order {
                if !self.ring_filled[si] {
                    continue;
                }
                let staging = self.staging_ring[si].as_ref().unwrap();
                let mut mapped = D3D11_MAPPED_SUBRESOURCE {
                    pData: null_mut(),
                    RowPitch: 0,
                    DepthPitch: 0,
                };
                match ctx.Map(
                    staging,
                    0,
                    D3D11_MAP_READ,
                    D3D11_MAP_FLAG_DO_NOT_WAIT.0 as u32,
                    Some(&mut mapped),
                ) {
                    Ok(()) => {
                        read_slot_opt = Some((si, mapped));
                        break;
                    }
                    Err(e) if e.code() == DXGI_ERROR_WAS_STILL_DRAWING => {
                        saw_still_drawing = true;
                        continue;
                    }
                    Err(e) => {
                        self.release_held_frame();
                        self.last_error = Some(format!("Staging Map failed: {e}"));
                        self.total_fallbacks += 1;
                        return DxgiCaptureStatus::FallbackNeeded;
                    }
                }
            }

            let Some((read_idx, mapped)) = read_slot_opt else {
                if saw_still_drawing {
                    self.total_still_drawing_skips += 1;
                }
                self.total_unchanged += 1;
                return DxgiCaptureStatus::Unchanged;
            };

            let w_us = w as usize;
            let h_us = h as usize;
            let needed = w_us * h_us * 3;
            if out.len() != needed {
                out.resize(needed, 0);
            }
            let pitch = mapped.RowPitch as usize;
            let base_ptr = mapped.pData as *const u8;
            for row in 0..h_us {
                let srow = core::slice::from_raw_parts(base_ptr.add(row * pitch), w_us * 4);
                let drow = &mut out[row * w_us * 3..(row + 1) * w_us * 3];
                for x in 0..w_us {
                    let si = x * 4;
                    let di = x * 3;
                    drow[di] = srow[si];
                    drow[di + 1] = srow[si + 1];
                    drow[di + 2] = srow[si + 2];
                }
            }
            let staging = self.staging_ring[read_idx].as_ref().unwrap();
            ctx.Unmap(staging, 0);
            // Consume this slot (and any older stale slot) so we never re-read an old frame
            self.ring_filled[read_idx] = false;
            if read_idx == prev_1 {
                self.ring_filled[prev_2] = false;
            } else if read_idx == last_written {
                self.ring_filled[prev_1] = false;
                self.ring_filled[prev_2] = false;
            }
            self.total_fresh += 1;
            DxgiCaptureStatus::Fresh
        }
    }
}

impl Drop for DxgiRoiCapturer {
    fn drop(&mut self) {
        self.reset();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dxgi_tiny_roi_capturer_handles_live_or_fallback_cleanly() {
        let mut cap = DxgiRoiCapturer::new();
        let mut buf = Vec::new();
        let roi = ScreenRect {
            x: 100,
            y: 20,
            w: 320,
            h: 64,
        };
        let s1 = cap.capture_bgr_into(roi, &mut buf);
        let s2 = cap.capture_bgr_into(roi, &mut buf);
        println!(
            "[DXGI v4.4.0] status1={s1:?} status2={s2:?} ready={} fresh={} unchanged={} err={:?}",
            cap.is_ready(),
            cap.total_fresh,
            cap.total_unchanged,
            cap.last_error
        );
        if s1 == DxgiCaptureStatus::Fresh || s2 == DxgiCaptureStatus::Fresh {
            assert_eq!(buf.len(), 320 * 64 * 3);
        }
        // Invalid dimensions must never panic
        assert_eq!(
            cap.capture_bgr_into(
                ScreenRect {
                    x: 0,
                    y: 0,
                    w: 0,
                    h: 0
                },
                &mut buf
            ),
            DxgiCaptureStatus::FallbackNeeded
        );
    }
}
