//! Game-agnostic Zero-Alloc Win32 Screen ROI Capturer:
//! - Primary 3D/Disjoint path (`dxgi`): GPU `IDXGIOutputDuplication` + `CopySubresourceRegion`
//!   tiny-ROI staging readback (zero `GDI BitBlt` desktop locks!).
//! - Fallback / Full-Screen-Exclude path (`NativeRoiCapturer`): Persistent GDI DIB `SRCCOPY`.

pub mod dxgi;
pub use dxgi::{
    DxgiCaptureOptions, DxgiCaptureStatus, DxgiFrameReadout, DxgiPollDetail, DxgiReleasePolicy,
    DxgiRoiCapturer, DxgiSlotMeta, DxgiSubPhaseMode,
};

use std::collections::HashMap;
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::ptr::{copy_nonoverlapping, null_mut};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use pa_protocol::{
    fnv1a_hash64_sampled, PasmHeader, PASM_FLAG_FRESH, PASM_FLAG_READY, PASM_HEADER_SIZE,
    PASM_MAGIC, PASM_VERSION, PIXEL_FMT_BGR24,
};
use windows_sys::Win32::Foundation::CloseHandle;
use windows_sys::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, GetDC, ReleaseDC,
    SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, HBITMAP, HDC, HGDIOBJ,
    SRCCOPY,
};
use windows_sys::Win32::System::Memory::{
    MapViewOfFile, OpenFileMappingW, UnmapViewOfFile, FILE_MAP_ALL_ACCESS,
    MEMORY_MAPPED_VIEW_ADDRESS,
};
use windows_sys::Win32::UI::WindowsAndMessaging::GetForegroundWindow;

pub struct CaptureOutcome {
    pub seq: u64,
    pub width: u32,
    pub height: u32,
    pub stride: u32,
    pub hash64: u64,
    pub same: bool,
    pub elapsed_us: u64,
}

struct PersistentDib {
    mem_dc: HDC,
    dib: HBITMAP,
    old_obj: HGDIOBJ,
    bits: *mut u8,
    w: i32,
    h: i32,
    stride: usize,
}

impl PersistentDib {
    unsafe fn new(w: i32, h: i32) -> Result<Self, String> {
        let screen_dc = GetDC(null_mut());
        if screen_dc.is_null() {
            return Err("GetDC(0) failed".into());
        }
        let mem_dc = CreateCompatibleDC(screen_dc);
        ReleaseDC(null_mut(), screen_dc);
        if mem_dc.is_null() {
            return Err("CreateCompatibleDC failed".into());
        }

        let stride = (((w as usize) * 3 + 3) & !3).max(4);
        let mut bmi: BITMAPINFO = core::mem::zeroed();
        bmi.bmiHeader.biSize = core::mem::size_of::<BITMAPINFOHEADER>() as u32;
        bmi.bmiHeader.biWidth = w;
        bmi.bmiHeader.biHeight = -h; // Top-down BGR24
        bmi.bmiHeader.biPlanes = 1;
        bmi.bmiHeader.biBitCount = 24;
        bmi.bmiHeader.biCompression = BI_RGB;
        bmi.bmiHeader.biSizeImage = (stride * (h as usize)) as u32;

        let mut bits: *mut core::ffi::c_void = null_mut();
        let dib = CreateDIBSection(mem_dc, &bmi, DIB_RGB_COLORS, &mut bits, null_mut(), 0);
        if dib.is_null() || bits.is_null() {
            DeleteDC(mem_dc);
            return Err("CreateDIBSection failed".into());
        }
        let old_obj = SelectObject(mem_dc, dib as HGDIOBJ);
        Ok(Self {
            mem_dc,
            dib,
            old_obj,
            bits: bits as *mut u8,
            w,
            h,
            stride,
        })
    }
}

impl Drop for PersistentDib {
    fn drop(&mut self) {
        unsafe {
            if !self.mem_dc.is_null() {
                if !self.old_obj.is_null() {
                    SelectObject(self.mem_dc, self.old_obj);
                }
                if !self.dib.is_null() {
                    DeleteObject(self.dib as HGDIOBJ);
                }
                DeleteDC(self.mem_dc);
            }
        }
    }
}

pub struct NativeRoiCapturer {
    dibs: HashMap<String, PersistentDib>,
    last_hashes: HashMap<String, u64>,
    seq_counter: u64,
    pub total_calls: u64,
    pub same_skips: u64,
    pub last_capture_us: u64,
}

impl Default for NativeRoiCapturer {
    fn default() -> Self {
        Self::new()
    }
}

impl NativeRoiCapturer {
    pub fn new() -> Self {
        Self {
            dibs: HashMap::new(),
            last_hashes: HashMap::new(),
            seq_counter: 0,
            total_calls: 0,
            same_skips: 0,
            last_capture_us: 0,
        }
    }

    pub fn capture_into_shm(
        &mut self,
        roi_id: &str,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        expected_hwnd: u64,
        shm_name: &str,
    ) -> Result<CaptureOutcome, String> {
        if w <= 0 || h <= 0 {
            return Err("Invalid ROI dimensions".into());
        }
        let t0 = Instant::now();
        unsafe {
            if expected_hwnd != 0 {
                let fg = GetForegroundWindow() as usize as u64;
                if fg != expected_hwnd {
                    return Err("foreground_mismatch".into());
                }
            }

            let need_recreate = match self.dibs.get(roi_id) {
                Some(d) => d.w != w || d.h != h,
                None => true,
            };
            if need_recreate {
                let created = PersistentDib::new(w, h)?;
                self.dibs.insert(roi_id.to_string(), created);
            }
            let dib = self.dibs.get_mut(roi_id).unwrap();

            let screen_dc = GetDC(null_mut());
            if screen_dc.is_null() {
                return Err("GetDC(0) failed".into());
            }
            let ok = BitBlt(dib.mem_dc, 0, 0, w, h, screen_dc, x, y, SRCCOPY);
            ReleaseDC(null_mut(), screen_dc);
            if ok == 0 {
                return Err("BitBlt failed".into());
            }

            let tight_stride = (w as usize) * 3;
            let payload_len = tight_stride * (h as usize);
            let raw_slice = core::slice::from_raw_parts(dib.bits, dib.stride * (h as usize));
            let hash64 = fnv1a_hash64_sampled(raw_slice, 19);
            let prev_hash = self.last_hashes.insert(roi_id.to_string(), hash64);
            let same = prev_hash == Some(hash64);

            self.total_calls += 1;
            if same {
                self.same_skips += 1;
            }
            self.seq_counter += 1;
            let seq = self.seq_counter;

            let wide_name: Vec<u16> = OsStr::new(shm_name)
                .encode_wide()
                .chain(core::iter::once(0))
                .collect();
            let h_map = OpenFileMappingW(FILE_MAP_ALL_ACCESS, 0, wide_name.as_ptr());
            if h_map.is_null() {
                return Err(format!("OpenFileMappingW failed for {shm_name}"));
            }
            let view: MEMORY_MAPPED_VIEW_ADDRESS =
                MapViewOfFile(h_map, FILE_MAP_ALL_ACCESS, 0, 0, PASM_HEADER_SIZE + payload_len);
            if view.Value.is_null() {
                CloseHandle(h_map);
                return Err("MapViewOfFile failed".into());
            }

            let dst_base = view.Value as *mut u8;
            let dst_pixels = dst_base.add(PASM_HEADER_SIZE);
            if dib.stride == tight_stride {
                copy_nonoverlapping(dib.bits, dst_pixels, payload_len);
            } else {
                for row in 0..(h as usize) {
                    copy_nonoverlapping(
                        dib.bits.add(row * dib.stride),
                        dst_pixels.add(row * tight_stride),
                        tight_stride,
                    );
                }
            }

            let now_us = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|d| d.as_micros() as u64)
                .unwrap_or(0);
            let hdr = PasmHeader {
                magic: PASM_MAGIC,
                version: PASM_VERSION,
                pixel_format: PIXEL_FMT_BGR24,
                width: w as u32,
                height: h as u32,
                stride: tight_stride as u32,
                payload_len: payload_len as u32,
                flags: PASM_FLAG_READY | if same { 0 } else { PASM_FLAG_FRESH },
                seq,
                hash64,
                timestamp_us: now_us,
                reserved: 0,
            };
            copy_nonoverlapping(
                (&hdr as *const PasmHeader) as *const u8,
                dst_base,
                PASM_HEADER_SIZE,
            );

            UnmapViewOfFile(view);
            CloseHandle(h_map);

            let elapsed_us = t0.elapsed().as_micros() as u64;
            self.last_capture_us = elapsed_us;
            Ok(CaptureOutcome {
                seq,
                width: w as u32,
                height: h as u32,
                stride: tight_stride as u32,
                hash64,
                same,
                elapsed_us,
            })
        }
    }
}
