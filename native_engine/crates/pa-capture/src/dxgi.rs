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
    D3D11_MAP_READ, D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING,
};
use windows::Win32::Graphics::Dxgi::Common::{DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_SAMPLE_DESC};
use windows::Win32::Graphics::Dxgi::{
    CreateDXGIFactory1, IDXGIFactory1, IDXGIOutput1, IDXGIOutputDuplication,
    DXGI_ERROR_ACCESS_LOST, DXGI_ERROR_WAIT_TIMEOUT, DXGI_OUTDUPL_FRAME_INFO,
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

pub struct DxgiRoiCapturer {
    d3d_device: Option<ID3D11Device>,
    d3d_ctx: Option<ID3D11DeviceContext>,
    dupl: Option<IDXGIOutputDuplication>,
    monitor_bounds: ScreenRect,
    staging: Option<ID3D11Texture2D>,
    staging_w: u32,
    staging_h: u32,
    retry_after: Instant,
    pub total_fresh: u64,
    pub total_unchanged: u64,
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
            monitor_bounds: ScreenRect { x: 0, y: 0, w: 0, h: 0 },
            staging: None,
            staging_w: 0,
            staging_h: 0,
            retry_after: Instant::now() - Duration::from_secs(10),
            total_fresh: 0,
            total_unchanged: 0,
            total_fallbacks: 0,
            total_access_lost: 0,
            last_error: None,
        }
    }

    pub fn is_ready(&self) -> bool {
        self.dupl.is_some()
    }

    pub fn reset(&mut self) {
        self.dupl = None;
        self.staging = None;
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
        if self.staging.is_some() && self.staging_w == w && self.staging_h == h {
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
        let mut tex_opt: Option<ID3D11Texture2D> = None;
        unsafe {
            dev.CreateTexture2D(&desc, None, Some(&mut tex_opt))
                .map_err(|e| format!("CreateTexture2D(staging {w}x{h}) failed: {e}"))?;
        }
        self.staging = tex_opt;
        self.staging_w = w;
        self.staging_h = h;
        Ok(())
    }

    /// Capture tight BGR24 ROI from the GPU desktop surface via `CopySubresourceRegion` (0 GDI `BitBlt`).
    pub fn capture_bgr_into(&mut self, rect: ScreenRect, out: &mut Vec<u8>) -> DxgiCaptureStatus {
        if !rect.is_valid() {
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
            self.total_fallbacks += 1;
            return DxgiCaptureStatus::FallbackNeeded;
        }

        let w = rect.w as u32;
        let h = rect.h as u32;
        if let Err(e) = self.ensure_staging(w, h) {
            self.last_error = Some(e);
            self.total_fallbacks += 1;
            return DxgiCaptureStatus::FallbackNeeded;
        }

        unsafe {
            let dupl = self.dupl.as_ref().unwrap();
            let mut info = DXGI_OUTDUPL_FRAME_INFO::default();
            let mut res_opt = None;
            let acq = dupl.AcquireNextFrame(0, &mut info, &mut res_opt);
            if let Err(err) = acq {
                if err.code() == DXGI_ERROR_WAIT_TIMEOUT {
                    self.total_unchanged += 1;
                    return DxgiCaptureStatus::Unchanged;
                }
                if err.code() == DXGI_ERROR_ACCESS_LOST {
                    self.total_access_lost += 1;
                    self.reset();
                    self.retry_after = Instant::now() + Duration::from_millis(800);
                }
                self.last_error = Some(format!("AcquireNextFrame: {err}"));
                self.total_fallbacks += 1;
                return DxgiCaptureStatus::FallbackNeeded;
            }

            let Some(desktop_res) = res_opt else {
                let _ = dupl.ReleaseFrame();
                self.total_unchanged += 1;
                return DxgiCaptureStatus::Unchanged;
            };

            let desktop_tex_res: Result<ID3D11Texture2D, _> = desktop_res.cast();
            let Ok(desktop_tex) = desktop_tex_res else {
                let _ = dupl.ReleaseFrame();
                self.total_fallbacks += 1;
                return DxgiCaptureStatus::FallbackNeeded;
            };

            let src_box = D3D11_BOX {
                left: rel_x as u32,
                top: rel_y as u32,
                front: 0,
                right: (rel_x as u32) + w,
                bottom: (rel_y as u32) + h,
                back: 1,
            };

            let ctx = self.d3d_ctx.as_ref().unwrap();
            let staging = self.staging.as_ref().unwrap();
            // Pure GPU-side copy of ONLY the tiny ROI subrect (e.g. 883x86 compass strip)
            ctx.CopySubresourceRegion(staging, 0, 0, 0, 0, &desktop_tex, 0, Some(&src_box));
            let _ = dupl.ReleaseFrame();

            // Read back the tiny staging texture into tight BGR24
            let mut mapped = D3D11_MAPPED_SUBRESOURCE {
                pData: null_mut(),
                RowPitch: 0,
                DepthPitch: 0,
            };
            if let Err(e) = ctx.Map(staging, 0, D3D11_MAP_READ, 0, Some(&mut mapped)) {
                self.last_error = Some(format!("Staging Map failed: {e}"));
                self.total_fallbacks += 1;
                return DxgiCaptureStatus::FallbackNeeded;
            }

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
            ctx.Unmap(staging, 0);
            self.total_fresh += 1;
            DxgiCaptureStatus::Fresh
        }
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
