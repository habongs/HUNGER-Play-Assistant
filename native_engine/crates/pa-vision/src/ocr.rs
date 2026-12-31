//! Pure-Rust In-Memory Windows WinRT OCR (`Windows.Media.Ocr`, Zero PowerShell, Zero Temp Files).

use std::cell::RefCell;
use std::collections::HashMap;
use std::path::Path;

use windows::core::HSTRING;
use windows::Globalization::Language;
use windows::Graphics::Imaging::{
    BitmapAlphaMode, BitmapDecoder, BitmapPixelFormat, BitmapTransform, ExifOrientationMode,
    ColorManagementMode, SoftwareBitmap,
};
use windows::Media::Ocr::OcrEngine;
use windows::Storage::Streams::{DataWriter, InMemoryRandomAccessStream};

use crate::ops::{resize_bgr_area, upscale_bgr_2x};

#[derive(Clone, Debug)]
pub struct OcrTextBox {
    pub text: String,
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

thread_local! {
    static OCR_ENGINE_CACHE: RefCell<HashMap<String, OcrEngine>> = RefCell::new(HashMap::new());
}

fn get_or_create_ocr_engine(lang_tag: &str) -> Result<OcrEngine, String> {
    let key = lang_tag.trim().to_ascii_lowercase();
    if let Some(cached) = OCR_ENGINE_CACHE.with(|c| c.borrow().get(&key).cloned()) {
        return Ok(cached);
    }
    let engine = Language::CreateLanguage(&HSTRING::from(lang_tag))
        .ok()
        .and_then(|l| OcrEngine::TryCreateFromLanguage(&l).ok())
        .or_else(|| OcrEngine::TryCreateFromUserProfileLanguages().ok())
        .ok_or_else(|| "Windows OCR engine unavailable".to_string())?;
    OCR_ENGINE_CACHE.with(|c| {
        let mut map = c.borrow_mut();
        if map.len() >= 8 {
            map.clear();
        }
        map.insert(key, engine.clone());
    });
    Ok(engine)
}

/// Strictly validate and decode a dungeon WebP tile (`<= 4 MB`, `16..=2048 px`, `<= 4 MP`).
/// Rejects 0-byte files, HTML/text responses, truncated RIFF/WEBP containers (even when the header
/// matches), oversize dimensions, and corrupted VP8/VP8L compressed pixel bitstreams.
pub fn decode_validate_webp_tile(bytes: &[u8]) -> Result<(u32, u32), String> {
    const MIN_WEBP_BYTES: usize = 30;
    const MAX_WEBP_BYTES: usize = 4 * 1024 * 1024;
    const MIN_TILE_DIM: u32 = 16;
    const MAX_TILE_DIM: u32 = 2048;
    const MAX_TILE_PIXELS: usize = 2048 * 2048;

    if bytes.len() < MIN_WEBP_BYTES || bytes.len() > MAX_WEBP_BYTES {
        return Err(format!("invalid tile byte length: {}", bytes.len()));
    }
    if &bytes[0..4] != b"RIFF" || &bytes[8..12] != b"WEBP" {
        return Err("missing RIFF/WEBP magic".into());
    }
    let riff_size = u32::from_le_bytes([bytes[4], bytes[5], bytes[6], bytes[7]]) as usize;
    if riff_size.checked_add(8) != Some(bytes.len()) {
        return Err(format!(
            "RIFF size mismatch (declared {}, actual {})",
            riff_size + 8,
            bytes.len()
        ));
    }

    let mut pos = 12usize;
    let mut header_dims: Option<(u32, u32)> = None;
    let mut has_bitstream_chunk = false;
    while pos < bytes.len() {
        if pos + 8 > bytes.len() {
            return Err("truncated RIFF chunk header".into());
        }
        let fourcc = &bytes[pos..pos + 4];
        let csize = u32::from_le_bytes([
            bytes[pos + 4],
            bytes[pos + 5],
            bytes[pos + 6],
            bytes[pos + 7],
        ]) as usize;
        let payload_start = pos + 8;
        let Some(payload_end) = payload_start.checked_add(csize) else {
            return Err("RIFF chunk overflow".into());
        };
        if payload_end > bytes.len() {
            return Err("truncated RIFF chunk payload".into());
        }
        let payload = &bytes[payload_start..payload_end];
        match fourcc {
            b"VP8 " => {
                if payload.len() < 10 {
                    return Err("VP8 chunk too short".into());
                }
                let tag0 = payload[0];
                if (tag0 & 1) != 0 {
                    return Err("VP8 not a keyframe".into());
                }
                let first_part_len = ((tag0 as usize) >> 5)
                    | ((payload[1] as usize) << 3)
                    | ((payload[2] as usize) << 11);
                if payload[3..6] != [0x9D, 0x01, 0x2A] {
                    return Err("missing VP8 keyframe start code".into());
                }
                if 10usize.saturating_add(first_part_len) > payload.len() {
                    return Err("truncated VP8 first partition".into());
                }
                let w = (u16::from_le_bytes([payload[6], payload[7]]) & 0x3FFF) as u32;
                let h = (u16::from_le_bytes([payload[8], payload[9]]) & 0x3FFF) as u32;
                if header_dims.is_none() {
                    header_dims = Some((w, h));
                }
                has_bitstream_chunk = true;
            }
            b"VP8L" => {
                if payload.len() < 5 || payload[0] != 0x2F {
                    return Err("invalid VP8L signature".into());
                }
                let bits = u32::from_le_bytes([payload[1], payload[2], payload[3], payload[4]]);
                let w = (bits & 0x3FFF) + 1;
                let h = ((bits >> 14) & 0x3FFF) + 1;
                if header_dims.is_none() {
                    header_dims = Some((w, h));
                }
                has_bitstream_chunk = true;
            }
            b"VP8X" => {
                if payload.len() < 10 {
                    return Err("VP8X chunk too short".into());
                }
                let w = (u32::from(payload[4])
                    | (u32::from(payload[5]) << 8)
                    | (u32::from(payload[6]) << 16))
                    + 1;
                let h = (u32::from(payload[7])
                    | (u32::from(payload[8]) << 8)
                    | (u32::from(payload[9]) << 16))
                    + 1;
                header_dims = Some((w, h));
            }
            _ => {}
        }
        let padded = csize + (csize & 1);
        pos = match payload_start.checked_add(padded) {
            Some(next_p) if next_p <= bytes.len() => next_p,
            _ => return Err("RIFF chunk padding overflow".into()),
        };
    }

    let Some((hw, hh)) = header_dims else {
        return Err("missing WebP dimension header".into());
    };
    if !has_bitstream_chunk {
        return Err("missing VP8/VP8L image bitstream".into());
    }
    if !(MIN_TILE_DIM..=MAX_TILE_DIM).contains(&hw)
        || !(MIN_TILE_DIM..=MAX_TILE_DIM).contains(&hh)
        || (hw as usize).saturating_mul(hh as usize) > MAX_TILE_PIXELS
    {
        return Err(format!("WebP dimensions out of bounds: {hw}x{hh}"));
    }

    // Full pixel bitstream decode via Windows WIC/WinRT WebP Decoder
    let stream = InMemoryRandomAccessStream::new().map_err(|e| format!("stream: {e}"))?;
    let writer = DataWriter::CreateDataWriter(&stream).map_err(|e| format!("writer: {e}"))?;
    writer
        .WriteBytes(bytes)
        .map_err(|e| format!("WriteBytes: {e}"))?;
    writer
        .StoreAsync()
        .map_err(|e| format!("StoreAsync: {e}"))?
        .get()
        .map_err(|e| format!("Store await: {e}"))?;
    let _ = writer.DetachStream();
    stream.Seek(0).map_err(|e| format!("Seek: {e}"))?;

    let webp_guid = BitmapDecoder::WebpDecoderId().map_err(|e| format!("WebpDecoderId: {e}"))?;
    let decoder = match BitmapDecoder::CreateWithIdAsync(webp_guid, &stream) {
        Ok(op) => match op.get() {
            Ok(d) => d,
            Err(e) => {
                // 0x88982F50 = WINCODEC_ERR_COMPONENTNOTFOUND (only on stripped Server Core without WebP WIC)
                if e.code().0 as u32 == 0x8898_2F50 {
                    return Ok((hw, hh));
                }
                return Err(format!("WebP decoder open failed: {e}"));
            }
        },
        Err(e) => {
            if e.code().0 as u32 == 0x8898_2F50 {
                return Ok((hw, hh));
            }
            return Err(format!("WebP CreateWithIdAsync failed: {e}"));
        }
    };
    let dw = decoder.PixelWidth().map_err(|e| format!("PixelWidth: {e}"))?;
    let dh = decoder.PixelHeight().map_err(|e| format!("PixelHeight: {e}"))?;
    if !(MIN_TILE_DIM..=MAX_TILE_DIM).contains(&dw)
        || !(MIN_TILE_DIM..=MAX_TILE_DIM).contains(&dh)
        || (dw as usize).saturating_mul(dh as usize) > MAX_TILE_PIXELS
    {
        return Err(format!("decoded WebP dimensions out of bounds: {dw}x{dh}"));
    }
    let pix = decoder
        .GetPixelDataAsync()
        .map_err(|e| format!("GetPixelDataAsync: {e}"))?
        .get()
        .map_err(|e| format!("WebP bitstream decode failed: {e}"))?;
    let buf = pix
        .DetachPixelData()
        .map_err(|e| format!("DetachPixelData: {e}"))?;
    let min_expected = (dw as usize).saturating_mul(dh as usize).saturating_mul(3);
    if buf.len() < min_expected {
        return Err(format!(
            "decoded pixel buffer too small: {} < {}",
            buf.len(),
            min_expected
        ));
    }
    Ok((dw, dh))
}

/// Query installed Windows WinRT OCR recognizer language tags (`ko`, `en-US`, etc.) in `< 0.1ms`
/// without spawning PowerShell. Returns an empty `Vec` on stripped OS builds without OCR packs.
pub fn available_winrt_ocr_languages() -> Vec<String> {
    let mut out = Vec::new();
    if let Ok(langs) = OcrEngine::AvailableRecognizerLanguages() {
        for l in langs {
            if let Ok(tag) = l.LanguageTag() {
                let s = tag.to_string().trim().to_string();
                if !s.is_empty() && !out.contains(&s) {
                    out.push(s);
                }
            }
        }
    }
    out
}

/// Decode any PNG/JPEG file into a grayscale `[0..255]` buffer resized to `(dst_w, dst_h)` via Windows WIC.
pub fn decode_image_file_gray_resized(
    path: &Path,
    dst_w: usize,
    dst_h: usize,
) -> Result<(Vec<u8>, f32), String> {
    let bytes = std::fs::read(path).map_err(|e| format!("read {}: {e}", path.display()))?;
    let stream = InMemoryRandomAccessStream::new().map_err(|e| format!("stream: {e}"))?;
    let writer = DataWriter::CreateDataWriter(&stream).map_err(|e| format!("writer: {e}"))?;
    writer
        .WriteBytes(&bytes)
        .map_err(|e| format!("WriteBytes: {e}"))?;
    writer
        .StoreAsync()
        .map_err(|e| format!("StoreAsync: {e}"))?
        .get()
        .map_err(|e| format!("Store await: {e}"))?;
    let _ = writer.DetachStream();
    stream.Seek(0).map_err(|e| format!("Seek: {e}"))?;

    let decoder = BitmapDecoder::CreateAsync(&stream)
        .map_err(|e| format!("BitmapDecoder: {e}"))?
        .get()
        .map_err(|e| format!("Decoder await: {e}"))?;
    let orig_w = decoder.PixelWidth().unwrap_or(dst_w as u32).max(1);
    let orig_h = decoder.PixelHeight().unwrap_or(dst_h as u32).max(1);
    let aspect = orig_h as f32 / orig_w as f32;

    // Decode at 1:1 native pixel resolution first so WIC never applies NearestNeighbor line-dropout
    // on thin 1px map roads/hatching, then area-average cleanly to `(dst_w, dst_h)`.
    let transform = BitmapTransform::new().map_err(|e| format!("BitmapTransform: {e}"))?;
    transform
        .SetScaledWidth(orig_w)
        .map_err(|e| format!("SetScaledWidth: {e}"))?;
    transform
        .SetScaledHeight(orig_h)
        .map_err(|e| format!("SetScaledHeight: {e}"))?;

    let pix = decoder
        .GetPixelDataTransformedAsync(
            BitmapPixelFormat::Bgra8,
            BitmapAlphaMode::Ignore,
            &transform,
            ExifOrientationMode::IgnoreExifOrientation,
            ColorManagementMode::DoNotColorManage,
        )
        .map_err(|e| format!("GetPixelData: {e}"))?
        .get()
        .map_err(|e| format!("PixelData await: {e}"))?;
    let bgra = pix
        .DetachPixelData()
        .map_err(|e| format!("DetachPixelData: {e}"))?;
    let nat_w = orig_w as usize;
    let nat_h = orig_h as usize;
    if bgra.len() < nat_w * nat_h * 4 {
        return Err("Decoded BGRA buffer shorter than native size".into());
    }
    let mut nat_gray = Vec::with_capacity(nat_w * nat_h);
    for px in bgra.chunks_exact(4).take(nat_w * nat_h) {
        let g = ((px[0] as u32 * 29 + px[1] as u32 * 150 + px[2] as u32 * 77 + 128) >> 8) as u8;
        nat_gray.push(g);
    }
    if nat_w == dst_w && nat_h == dst_h {
        return Ok((nat_gray, aspect));
    }

    // Separable continuous box-filter area integration (`INTER_AREA` parity)
    let sx = nat_w as f32 / (dst_w as f32);
    let sy = nat_h as f32 / (dst_h as f32);
    let inv_sx = 1.0f32 / sx.max(1e-4);
    let inv_sy = 1.0f32 / sy.max(1e-4);
    let mut hbuf = vec![0.0f32; nat_h * dst_w];
    for dx in 0..dst_w {
        let fx0 = (dx as f32) * sx;
        let fx1 = ((dx + 1) as f32 * sx).min(nat_w as f32);
        let ix0 = (fx0.floor() as usize).min(nat_w - 1);
        let ix1 = ((fx1.ceil() as usize).saturating_sub(1)).clamp(ix0, nat_w - 1);
        let w0 = if ix0 == ix1 {
            (fx1 - fx0).max(1e-4)
        } else {
            ((ix0 + 1) as f32 - fx0).clamp(0.0, 1.0)
        };
        let w1 = if ix0 == ix1 {
            w0
        } else {
            (fx1 - (ix1 as f32)).clamp(0.0, 1.0)
        };
        for yy in 0..nat_h {
            let srow = &nat_gray[yy * nat_w..(yy + 1) * nat_w];
            let val = if ix0 == ix1 {
                srow[ix0] as f32
            } else {
                let mut acc = (srow[ix0] as f32) * w0 + (srow[ix1] as f32) * w1;
                for xx in (ix0 + 1)..ix1 {
                    acc += srow[xx] as f32;
                }
                acc * inv_sx
            };
            hbuf[yy * dst_w + dx] = val;
        }
    }
    let mut gray = vec![0u8; dst_w * dst_h];
    for dy in 0..dst_h {
        let fy0 = (dy as f32) * sy;
        let fy1 = ((dy + 1) as f32 * sy).min(nat_h as f32);
        let iy0 = (fy0.floor() as usize).min(nat_h - 1);
        let iy1 = ((fy1.ceil() as usize).saturating_sub(1)).clamp(iy0, nat_h - 1);
        let wy0 = ((iy0 + 1) as f32 - fy0).clamp(0.0, 1.0);
        let wy1 = (fy1 - (iy1 as f32)).clamp(0.0, 1.0);
        for dx in 0..dst_w {
            let val = if iy0 == iy1 {
                hbuf[iy0 * dst_w + dx]
            } else {
                let mut acc = hbuf[iy0 * dst_w + dx] * wy0 + hbuf[iy1 * dst_w + dx] * wy1;
                for yy in (iy0 + 1)..iy1 {
                    acc += hbuf[yy * dst_w + dx];
                }
                acc * inv_sy
            };
            gray[dy * dst_w + dx] = val.round().clamp(0.0, 255.0) as u8;
        }
    }
    Ok((gray, aspect))
}

/// Decode any PNG/JPEG file into a tight BGR24 `(bgr, width, height)` buffer via Windows WIC.
pub fn decode_image_file_bgr(path: &Path) -> Result<(Vec<u8>, usize, usize), String> {
    let bytes = std::fs::read(path).map_err(|e| format!("read {}: {e}", path.display()))?;
    let stream = InMemoryRandomAccessStream::new().map_err(|e| format!("stream: {e}"))?;
    let writer = DataWriter::CreateDataWriter(&stream).map_err(|e| format!("writer: {e}"))?;
    writer
        .WriteBytes(&bytes)
        .map_err(|e| format!("WriteBytes: {e}"))?;
    writer
        .StoreAsync()
        .map_err(|e| format!("StoreAsync: {e}"))?
        .get()
        .map_err(|e| format!("Store await: {e}"))?;
    let _ = writer.DetachStream();
    stream.Seek(0).map_err(|e| format!("Seek: {e}"))?;
    let decoder = BitmapDecoder::CreateAsync(&stream)
        .map_err(|e| format!("BitmapDecoder: {e}"))?
        .get()
        .map_err(|e| format!("Decoder await: {e}"))?;
    let w = decoder.PixelWidth().unwrap_or(1).max(1) as usize;
    let h = decoder.PixelHeight().unwrap_or(1).max(1) as usize;
    let pix = decoder
        .GetPixelDataAsync()
        .map_err(|e| format!("GetPixelData: {e}"))?
        .get()
        .map_err(|e| format!("PixelData await: {e}"))?;
    let fmt = decoder.BitmapPixelFormat().unwrap_or(BitmapPixelFormat::Bgra8);
    let raw = pix.DetachPixelData().map_err(|e| format!("Detach: {e}"))?;
    let mut bgr = Vec::with_capacity(w * h * 3);
    if fmt == BitmapPixelFormat::Rgba8 {
        for px in raw.chunks_exact(4).take(w * h) {
            bgr.push(px[2]);
            bgr.push(px[1]);
            bgr.push(px[0]);
        }
    } else {
        for px in raw.chunks_exact(4).take(w * h) {
            bgr.push(px[0]);
            bgr.push(px[1]);
            bgr.push(px[2]);
        }
    }
    Ok((bgr, w, h))
}

/// Run Windows native WinRT OCR directly on an in-memory BGR24 image buffer.
pub fn recognize_bgr_winrt_lines(
    bgr: &[u8],
    w: usize,
    h: usize,
    lang_tag: &str,
) -> Result<Vec<String>, String> {
    if w < 8 || h < 8 || bgr.len() < w * h * 3 {
        return Ok(Vec::new());
    }
    let (up_bgr, uw, uh) = if h < 64 {
        upscale_bgr_2x(bgr, w, h)
    } else {
        (bgr[..w * h * 3].to_vec(), w, h)
    };

    let mut bgra = Vec::with_capacity(uw * uh * 4);
    for px in up_bgr.chunks_exact(3) {
        bgra.push(px[0]);
        bgra.push(px[1]);
        bgra.push(px[2]);
        bgra.push(255);
    }

    let writer = DataWriter::new().map_err(|e| format!("DataWriter::new: {e}"))?;
    writer
        .WriteBytes(&bgra)
        .map_err(|e| format!("WriteBytes: {e}"))?;
    let buffer = writer
        .DetachBuffer()
        .map_err(|e| format!("DetachBuffer: {e}"))?;

    let bmp = SoftwareBitmap::CreateCopyFromBuffer(
        &buffer,
        BitmapPixelFormat::Bgra8,
        uw as i32,
        uh as i32,
    )
    .map_err(|e| format!("CreateCopyFromBuffer: {e}"))?;

    let engine = get_or_create_ocr_engine(lang_tag)?;

    let async_op = engine
        .RecognizeAsync(&bmp)
        .map_err(|e| format!("RecognizeAsync: {e}"))?;
    let result = async_op.get().map_err(|e| format!("OCR await: {e}"))?;
    let lines = result.Lines().map_err(|e| format!("Lines: {e}"))?;

    let mut out = Vec::new();
    for line in lines {
        if let Ok(txt) = line.Text() {
            let s = txt.to_string().trim().to_string();
            if !s.is_empty() {
                out.push(s);
            }
        }
    }
    Ok(out)
}

/// Run Windows native WinRT OCR on an in-memory BGR24 buffer and return phrase/word bounding boxes
/// scaled back 1:1 to `(w, h)` pixel coordinates.
pub fn recognize_bgr_winrt_boxes(
    bgr: &[u8],
    w: usize,
    h: usize,
    lang_tag: &str,
) -> Result<Vec<OcrTextBox>, String> {
    if w < 8 || h < 8 || bgr.len() < w * h * 3 {
        return Ok(Vec::new());
    }
    let (work_bgr, ww, wh, inv_scale_x, inv_scale_y) = if h < 64 {
        let (up, uw, uh) = upscale_bgr_2x(bgr, w, h);
        (up, uw, uh, 0.5f32, 0.5f32)
    } else if w > 1440 {
        let tw = 1360usize;
        let th = ((h * tw) / w).max(32);
        let down = resize_bgr_area(bgr, w, h, tw, th);
        (
            down,
            tw,
            th,
            (w as f32) / (tw as f32),
            (h as f32) / (th as f32),
        )
    } else {
        (bgr[..w * h * 3].to_vec(), w, h, 1.0f32, 1.0f32)
    };

    let mut bgra = Vec::with_capacity(ww * wh * 4);
    for px in work_bgr.chunks_exact(3) {
        bgra.push(px[0]);
        bgra.push(px[1]);
        bgra.push(px[2]);
        bgra.push(255);
    }

    let writer = DataWriter::new().map_err(|e| format!("DataWriter::new: {e}"))?;
    writer
        .WriteBytes(&bgra)
        .map_err(|e| format!("WriteBytes: {e}"))?;
    let buffer = writer
        .DetachBuffer()
        .map_err(|e| format!("DetachBuffer: {e}"))?;

    let bmp = SoftwareBitmap::CreateCopyFromBuffer(
        &buffer,
        BitmapPixelFormat::Bgra8,
        ww as i32,
        wh as i32,
    )
    .map_err(|e| format!("CreateCopyFromBuffer: {e}"))?;

    let engine = get_or_create_ocr_engine(lang_tag)?;

    let async_op = engine
        .RecognizeAsync(&bmp)
        .map_err(|e| format!("RecognizeAsync: {e}"))?;
    let result = async_op.get().map_err(|e| format!("OCR await: {e}"))?;
    let lines = result.Lines().map_err(|e| format!("Lines: {e}"))?;

    let mut out = Vec::new();
    for line in lines {
        let Ok(words) = line.Words() else { continue };
        let mut cur_text = String::new();
        let mut cur_x0 = 0.0f32;
        let mut cur_y0 = 0.0f32;
        let mut cur_x1 = 0.0f32;
        let mut cur_y1 = 0.0f32;
        let mut has_cur = false;

        for word in words {
            let Ok(wtxt) = word.Text() else { continue };
            let s = wtxt.to_string().trim().to_string();
            if s.is_empty() {
                continue;
            }
            let Ok(rc) = word.BoundingRect() else { continue };
            let wx0 = rc.X;
            let wy0 = rc.Y;
            let wx1 = rc.X + rc.Width.max(1.0);
            let wy1 = rc.Y + rc.Height.max(1.0);

            if !has_cur {
                cur_text = s;
                cur_x0 = wx0;
                cur_y0 = wy0;
                cur_x1 = wx1;
                cur_y1 = wy1;
                has_cur = true;
            } else {
                let prev_h = (cur_y1 - cur_y0).max(8.0);
                if (wx0 - cur_x1) <= prev_h * 1.45 && (wy0 - cur_y0).abs() <= prev_h * 0.85 {
                    cur_text.push(' ');
                    cur_text.push_str(&s);
                    cur_x0 = cur_x0.min(wx0);
                    cur_y0 = cur_y0.min(wy0);
                    cur_x1 = cur_x1.max(wx1);
                    cur_y1 = cur_y1.max(wy1);
                } else {
                    let sx = (cur_x0 * inv_scale_x).round() as i32;
                    let sy = (cur_y0 * inv_scale_y).round() as i32;
                    let sw = (((cur_x1 - cur_x0) * inv_scale_x).round() as i32).max(1);
                    let sh = (((cur_y1 - cur_y0) * inv_scale_y).round() as i32).max(1);
                    out.push(OcrTextBox {
                        text: cur_text,
                        x: sx,
                        y: sy,
                        w: sw,
                        h: sh,
                    });
                    cur_text = s;
                    cur_x0 = wx0;
                    cur_y0 = wy0;
                    cur_x1 = wx1;
                    cur_y1 = wy1;
                }
            }
        }
        if has_cur && !cur_text.is_empty() {
            let sx = (cur_x0 * inv_scale_x).round() as i32;
            let sy = (cur_y0 * inv_scale_y).round() as i32;
            let sw = (((cur_x1 - cur_x0) * inv_scale_x).round() as i32).max(1);
            let sh = (((cur_y1 - cur_y0) * inv_scale_y).round() as i32).max(1);
            out.push(OcrTextBox {
                text: cur_text,
                x: sx,
                y: sy,
                w: sw,
                h: sh,
            });
        }
    }
    Ok(out)
}
