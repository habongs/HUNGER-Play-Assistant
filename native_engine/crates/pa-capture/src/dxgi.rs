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
            release_policy: DxgiReleasePolicy::BeforeNextAcquire,
            sub_phase: DxgiSubPhaseMode::FullReadback,
        }
    }
}

impl DxgiCaptureOptions {
    pub fn from_backend_pref(pref: &str) -> Option<Self> {
        match pref.trim().to_ascii_lowercase().as_str() {
            ""
            | "auto"
            | "dxgi"
            | "dxgi_hold"
            | "dxgi_duplication_hold"
            | "dxgi_deferred_release" => Some(Self {
                release_policy: DxgiReleasePolicy::BeforeNextAcquire,
                sub_phase: DxgiSubPhaseMode::FullReadback,
            }),
            "dxgi_duplication" | "dxgi_immediate" => Some(Self {
                release_policy: DxgiReleasePolicy::Immediate,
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

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DxgiPollDetail {
    /// New desktop frame copied during this poll AND read back immediately (`slot_distance == 0`).
    FreshSamePoll,
    /// Read back an older completed staging ring slot (`prev_1` or `prev_2`, `slot_distance >= 1`).
    OlderReady,
    /// Newest copied slot returned `DXGI_ERROR_WAS_STILL_DRAWING` and no older slot was ready.
    NewestNotReady,
    /// `DXGI_ERROR_WAIT_TIMEOUT` with `0` filled ring slots waiting.
    NoNewDesktopFrame,
    /// Desktop frame carried pointer/cursor update only (`LastPresentTime == 0`) with `0` ready slots.
    PointerOnly,
    /// Ring had no ready slot without `WAS_STILL_DRAWING`.
    NoReadySlot,
    /// Duplication unavailable / `ACCESS_LOST` / invalid ROI — caller should fall back.
    Fallback,
}

#[derive(Clone, Copy, Debug)]
pub struct DxgiSlotMeta {
    pub generation: u64,
    pub frame_seq: u64,
    pub copied_at: Instant,
}

#[derive(Clone, Copy, Debug)]
pub struct DxgiFrameReadout {
    pub status: DxgiCaptureStatus,
    pub detail: DxgiPollDetail,
    pub frame_seq: u64,
    pub frame_copied_at: Option<Instant>,
    pub new_copy_submitted: bool,
    pub new_copy_requested_at: Option<Instant>,
    pub read_completed_at: Option<Instant>,
    pub poll_interval_us: u64,
    pub slot_age_us: u64,
    pub slot_distance: u8,
    pub reused_prev_slot: bool,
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
    ring_meta: [Option<DxgiSlotMeta>; RING_SLOTS],
    ring_write_idx: usize,
    last_generation: u64,
    next_frame_seq: u64,
    last_poll_at: Option<Instant>,
    staging_w: u32,
    staging_h: u32,
    /// L1-cached contiguous scanline staging buffer so uncached/write-combined GPU mapped
    /// rows are burst-copied via `memcpy` before BGRA->BGR byte packing.
    row_scratch: Vec<u8>,
    retry_after: Instant,
    pub total_fresh: u64,
    pub total_unchanged: u64,
    pub total_still_drawing_skips: u64,
    pub total_no_new_desktop_frame: u64,
    pub total_pointer_only: u64,
    pub total_newest_not_ready: u64,
    pub total_older_ready: u64,
    pub total_no_ready_slot: u64,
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
            ring_meta: [None; RING_SLOTS],
            ring_write_idx: 0,
            last_generation: 0,
            next_frame_seq: 0,
            last_poll_at: None,
            staging_w: 0,
            staging_h: 0,
            row_scratch: Vec::new(),
            retry_after: Instant::now() - Duration::from_secs(10),
            total_fresh: 0,
            total_unchanged: 0,
            total_still_drawing_skips: 0,
            total_no_new_desktop_frame: 0,
            total_pointer_only: 0,
            total_newest_not_ready: 0,
            total_older_ready: 0,
            total_no_ready_slot: 0,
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

    /// Purges any queued staging ring slots that were copied under an older diagnostic generation
    /// so stale frames from a prior test mode never bleed into a new measurement (`HUD_4.8.21` §3.A).
    pub fn invalidate_stale_generation(&mut self, generation: u64) -> usize {
        let mut purged = 0usize;
        if self.last_generation != generation {
            for i in 0..RING_SLOTS {
                if self.ring_filled[i]
                    && self.ring_meta[i].is_none_or(|m| m.generation != generation)
                {
                    self.ring_filled[i] = false;
                    self.ring_meta[i] = None;
                    purged += 1;
                }
            }
            self.last_generation = generation;
        }
        purged
    }

    /// Test/diagnostic helper to seed synthetic ring metadata and verify generation quarantine & slot age.
    pub fn debug_seed_ring_slot(&mut self, slot: usize, meta: DxgiSlotMeta) {
        if slot < RING_SLOTS {
            self.ring_filled[slot] = true;
            self.ring_meta[slot] = Some(meta);
        }
    }

    pub fn debug_ring_slot_meta(&self, slot: usize) -> Option<DxgiSlotMeta> {
        if slot < RING_SLOTS && self.ring_filled[slot] {
            self.ring_meta[slot]
        } else {
            None
        }
    }

    pub fn reset(&mut self) {
        self.release_held_frame();
        self.dupl = None;
        self.staging_ring = [None, None, None];
        self.ring_filled = [false; RING_SLOTS];
        self.ring_meta = [None; RING_SLOTS];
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
        self.ring_meta = [None; RING_SLOTS];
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
        self.capture_bgr_readout_with_options(rect, out, opts, self.last_generation)
            .status
    }

    /// Full diagnostic capture returning exact staging-slot `frame_seq`, true `frame_copied_at` origin
    /// timestamp, `slot_age_us`, and `reused_prev_slot` flag (`HUD_4.8.21` §3.B Row 5 & Item 6).
    pub fn capture_bgr_readout_with_options(
        &mut self,
        rect: ScreenRect,
        out: &mut Vec<u8>,
        opts: DxgiCaptureOptions,
        generation: u64,
    ) -> DxgiFrameReadout {
        let poll_started_at = Instant::now();
        let poll_interval_us = self
            .last_poll_at
            .map(|prev| poll_started_at.saturating_duration_since(prev).as_micros() as u64)
            .unwrap_or(0);
        self.last_poll_at = Some(poll_started_at);
        self.invalidate_stale_generation(generation);
        let mk_out = |status: DxgiCaptureStatus, detail: DxgiPollDetail| DxgiFrameReadout {
            status,
            detail,
            frame_seq: 0,
            frame_copied_at: None,
            new_copy_submitted: false,
            new_copy_requested_at: None,
            read_completed_at: None,
            poll_interval_us,
            slot_age_us: 0,
            slot_distance: 0,
            reused_prev_slot: false,
        };
        if !rect.is_valid() {
            self.release_held_frame();
            return mk_out(DxgiCaptureStatus::FallbackNeeded, DxgiPollDetail::Fallback);
        }
        if let Err(e) = self.ensure_duplication_for_rect(rect) {
            if e != "dxgi_cooldown" {
                self.last_error = Some(e);
                self.retry_after = Instant::now() + Duration::from_millis(1200);
            }
            self.total_fallbacks += 1;
            return mk_out(DxgiCaptureStatus::FallbackNeeded, DxgiPollDetail::Fallback);
        }

        // Clamp ROI strictly within the duplicated monitor bounds
        let rel_x = (rect.x - self.monitor_bounds.x).max(0);
        let rel_y = (rect.y - self.monitor_bounds.y).max(0);
        if rel_x + rect.w > self.monitor_bounds.w || rel_y + rect.h > self.monitor_bounds.h {
            self.release_held_frame();
            self.total_fallbacks += 1;
            return mk_out(DxgiCaptureStatus::FallbackNeeded, DxgiPollDetail::Fallback);
        }

        let w = rect.w as u32;
        let h = rect.h as u32;
        if opts.sub_phase != DxgiSubPhaseMode::AcquireReleaseOnly {
            if let Err(e) = self.ensure_staging(w, h) {
                self.release_held_frame();
                self.last_error = Some(e);
                self.total_fallbacks += 1;
                return mk_out(DxgiCaptureStatus::FallbackNeeded, DxgiPollDetail::Fallback);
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
                        return mk_out(DxgiCaptureStatus::FallbackNeeded, DxgiPollDetail::Fallback);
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
            let mut pointer_only_frame = false;
            let mut new_copy_seq = 0u64;
            let mut new_copy_at = Instant::now();
            match acq {
                Ok(()) => {
                    pointer_only_frame = info.LastPresentTime == 0;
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
                                self.next_frame_seq = self.next_frame_seq.wrapping_add(1).max(1);
                                new_copy_seq = self.next_frame_seq;
                                new_copy_at = Instant::now();
                                self.ring_filled[write_slot] = true;
                                self.ring_meta[write_slot] = Some(DxgiSlotMeta {
                                    generation,
                                    frame_seq: new_copy_seq,
                                    copied_at: new_copy_at,
                                });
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
                            self.next_frame_seq = self.next_frame_seq.wrapping_add(1).max(1);
                            self.total_fresh += 1;
                            let ts = Instant::now();
                            DxgiFrameReadout {
                                status: DxgiCaptureStatus::Fresh,
                                detail: DxgiPollDetail::FreshSamePoll,
                                frame_seq: self.next_frame_seq,
                                frame_copied_at: Some(ts),
                                new_copy_submitted: true,
                                new_copy_requested_at: Some(ts),
                                read_completed_at: Some(ts),
                                poll_interval_us,
                                slot_age_us: 0,
                                slot_distance: 0,
                                reused_prev_slot: false,
                            }
                        } else {
                            self.total_unchanged += 1;
                            self.total_pointer_only += 1;
                            mk_out(DxgiCaptureStatus::Unchanged, DxgiPollDetail::PointerOnly)
                        };
                    }
                    if opts.sub_phase == DxgiSubPhaseMode::CopyNoMap {
                        if submitted_new_copy {
                            let last_written = (self.ring_write_idx + RING_SLOTS - 1) % RING_SLOTS;
                            self.ring_filled[last_written] = false;
                            self.ring_meta[last_written] = None;
                            self.total_fresh += 1;
                            return DxgiFrameReadout {
                                status: DxgiCaptureStatus::Fresh,
                                detail: DxgiPollDetail::FreshSamePoll,
                                frame_seq: new_copy_seq,
                                frame_copied_at: Some(new_copy_at),
                                new_copy_submitted: true,
                                new_copy_requested_at: Some(new_copy_at),
                                read_completed_at: Some(new_copy_at),
                                poll_interval_us,
                                slot_age_us: 0,
                                slot_distance: 0,
                                reused_prev_slot: false,
                            };
                        } else {
                            self.total_unchanged += 1;
                            self.total_pointer_only += 1;
                            return mk_out(
                                DxgiCaptureStatus::Unchanged,
                                DxgiPollDetail::PointerOnly,
                            );
                        }
                    }
                }
                Err(err) => {
                    if err.code() == DXGI_ERROR_WAIT_TIMEOUT {
                        if opts.sub_phase != DxgiSubPhaseMode::FullReadback {
                            self.total_unchanged += 1;
                            self.total_no_new_desktop_frame += 1;
                            return mk_out(
                                DxgiCaptureStatus::Unchanged,
                                DxgiPollDetail::NoNewDesktopFrame,
                            );
                        }
                        // Even when no brand-new desktop frame arrived this tick, drain a previously
                        // queued ring slot (from the SAME generation!) if one is still waiting!
                        if !self.ring_filled.iter().any(|&f| f) {
                            self.total_unchanged += 1;
                            self.total_no_new_desktop_frame += 1;
                            return mk_out(
                                DxgiCaptureStatus::Unchanged,
                                DxgiPollDetail::NoNewDesktopFrame,
                            );
                        }
                    } else {
                        if err.code() == DXGI_ERROR_ACCESS_LOST {
                            self.total_access_lost += 1;
                            self.reset();
                            self.retry_after = Instant::now() + Duration::from_millis(800);
                        }
                        self.last_error = Some(format!("AcquireNextFrame: {err}"));
                        self.total_fallbacks += 1;
                        return mk_out(DxgiCaptureStatus::FallbackNeeded, DxgiPollDetail::Fallback);
                    }
                }
            }

            // Probe completed ring slots newest-first WITHOUT EVER BLOCKING the GPU pipeline!
            // Always try `last_written` FIRST (`D3D11_MAP_FLAG_DO_NOT_WAIT` returns immediately in <1us
            // if the tiny ~300KB DMA is still in flight, falling back cleanly to `prev_1`, then `prev_2`).
            // Putting `last_written` first eliminates the mandatory 1-poll (+33~66ms) lag lock that
            // previously caused an initial freeze + violent catch-up snap on camera turns!
            let ctx = self.d3d_ctx.as_ref().unwrap();
            let last_written = (self.ring_write_idx + RING_SLOTS - 1) % RING_SLOTS;
            let prev_1 = (self.ring_write_idx + RING_SLOTS - 2) % RING_SLOTS;
            let prev_2 = self.ring_write_idx;
            let probe_order = [last_written, prev_1, prev_2];

            let mut read_slot_opt: Option<(usize, u8, D3D11_MAPPED_SUBRESOURCE)> = None;
            let mut saw_still_drawing = false;
            for (dist_idx, &si) in probe_order.iter().enumerate() {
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
                        read_slot_opt = Some((si, dist_idx as u8, mapped));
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
                        return mk_out(DxgiCaptureStatus::FallbackNeeded, DxgiPollDetail::Fallback);
                    }
                }
            }

            let Some((read_idx, slot_distance, mapped)) = read_slot_opt else {
                let detail = if saw_still_drawing {
                    self.total_still_drawing_skips += 1;
                    self.total_newest_not_ready += 1;
                    DxgiPollDetail::NewestNotReady
                } else if pointer_only_frame {
                    self.total_pointer_only += 1;
                    DxgiPollDetail::PointerOnly
                } else {
                    self.total_no_ready_slot += 1;
                    DxgiPollDetail::NoReadySlot
                };
                self.total_unchanged += 1;
                return DxgiFrameReadout {
                    status: DxgiCaptureStatus::Unchanged,
                    detail,
                    frame_seq: 0,
                    frame_copied_at: None,
                    new_copy_submitted: submitted_new_copy,
                    new_copy_requested_at: submitted_new_copy.then_some(new_copy_at),
                    read_completed_at: None,
                    poll_interval_us,
                    slot_age_us: 0,
                    slot_distance: 0,
                    reused_prev_slot: false,
                };
            };

            let read_meta = self.ring_meta[read_idx];
            let w_us = w as usize;
            let h_us = h as usize;
            let needed = w_us * h_us * 3;
            if out.len() != needed {
                out.resize(needed, 0);
            }
            let pitch = mapped.RowPitch as usize;
            let base_ptr = mapped.pData as *const u8;
            let row_bytes = w_us * 4;
            if self.row_scratch.len() < row_bytes {
                self.row_scratch.resize(row_bytes, 0);
            }
            for row in 0..h_us {
                // Burst-copy mapped WC scanline into L1-cached `row_scratch` before 4->3 byte strip
                let srow_wc = core::slice::from_raw_parts(base_ptr.add(row * pitch), row_bytes);
                self.row_scratch[..row_bytes].copy_from_slice(srow_wc);
                let srow = &self.row_scratch[..row_bytes];
                let drow = &mut out[row * w_us * 3..(row + 1) * w_us * 3];
                for (dst_px, src_px) in drow.chunks_exact_mut(3).zip(srow.chunks_exact(4)) {
                    dst_px[0] = src_px[0];
                    dst_px[1] = src_px[1];
                    dst_px[2] = src_px[2];
                }
            }
            let staging = self.staging_ring[read_idx].as_ref().unwrap();
            ctx.Unmap(staging, 0);
            let now_read = Instant::now();
            // Consume this slot (and any older stale slot) so we never re-read an old frame
            self.ring_filled[read_idx] = false;
            self.ring_meta[read_idx] = None;
            if read_idx == prev_1 {
                self.ring_filled[prev_2] = false;
                self.ring_meta[prev_2] = None;
            } else if read_idx == last_written {
                self.ring_filled[prev_1] = false;
                self.ring_meta[prev_1] = None;
                self.ring_filled[prev_2] = false;
                self.ring_meta[prev_2] = None;
            }
            self.total_fresh += 1;
            let (frame_seq, frame_copied_at, slot_age_us) = match read_meta {
                Some(m) => (
                    m.frame_seq,
                    Some(m.copied_at),
                    now_read.saturating_duration_since(m.copied_at).as_micros() as u64,
                ),
                None => (0, Some(now_read), 0),
            };
            // `reused_prev_slot` is true whenever an older ring slot (`prev_1` / `prev_2`) was returned
            // rather than a frame copied during this exact poll!
            let reused_prev_slot = !submitted_new_copy || read_idx != last_written;
            let detail = if reused_prev_slot {
                self.total_older_ready += 1;
                DxgiPollDetail::OlderReady
            } else {
                DxgiPollDetail::FreshSamePoll
            };
            DxgiFrameReadout {
                status: DxgiCaptureStatus::Fresh,
                detail,
                frame_seq,
                frame_copied_at,
                new_copy_submitted: submitted_new_copy,
                new_copy_requested_at: submitted_new_copy.then_some(new_copy_at),
                read_completed_at: Some(now_read),
                poll_interval_us,
                slot_age_us,
                slot_distance,
                reused_prev_slot,
            }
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

    #[test]
    fn dxgi_ring_slot_origin_timestamp_and_generation_quarantine() {
        let mut cap = DxgiRoiCapturer::new();
        let now = Instant::now();
        let t0 = now.checked_sub(Duration::from_millis(45)).unwrap_or(now);
        let t1 = now.checked_sub(Duration::from_millis(12)).unwrap_or(now);

        cap.debug_seed_ring_slot(
            0,
            DxgiSlotMeta {
                generation: 1,
                frame_seq: 101,
                copied_at: t0,
            },
        );
        cap.debug_seed_ring_slot(
            1,
            DxgiSlotMeta {
                generation: 2,
                frame_seq: 102,
                copied_at: t1,
            },
        );

        let m0 = cap.debug_ring_slot_meta(0).expect("slot 0 seeded");
        assert_eq!(m0.generation, 1);
        assert_eq!(m0.frame_seq, 101);
        assert!(now.saturating_duration_since(m0.copied_at) >= Duration::from_millis(40));

        // Switching to generation 2 MUST purge generation-1 slot 0 while preserving generation-2 slot 1!
        let purged = cap.invalidate_stale_generation(2);
        assert_eq!(purged, 1);
        assert!(cap.debug_ring_slot_meta(0).is_none());
        assert_eq!(cap.debug_ring_slot_meta(1).map(|m| m.frame_seq), Some(102));

        // Advancing to generation 3 purges remaining generation-2 slot
        assert_eq!(cap.invalidate_stale_generation(3), 1);
        assert!(cap.debug_ring_slot_meta(1).is_none());
    }

    #[test]
    fn dxgi_auto_default_uses_before_next_acquire_and_preserves_immediate_option() {
        let def = DxgiCaptureOptions::default();
        assert_eq!(def.release_policy, DxgiReleasePolicy::BeforeNextAcquire);
        assert_eq!(def.label(), "dxgi_duplication_hold");

        let auto_opt = DxgiCaptureOptions::from_backend_pref("auto").expect("auto option");
        assert_eq!(auto_opt.release_policy, DxgiReleasePolicy::BeforeNextAcquire);
        assert_eq!(auto_opt.label(), "dxgi_duplication_hold");

        let imm_opt =
            DxgiCaptureOptions::from_backend_pref("dxgi_duplication").expect("immediate option");
        assert_eq!(imm_opt.release_policy, DxgiReleasePolicy::Immediate);
        assert_eq!(imm_opt.label(), "dxgi_duplication");
    }
}
