//! Pure-Rust Visual Auto-Map Detector, Precomputed 2D Radix-2 FFT `TM_CCOEFF_NORMED` +
//! `3x3` Grid `512/1024` Sub-Pixel Zoom/Pan Camera, Declarative Printed-Landmark OCR Anchor
//! & Crimson Player Arrow Tracker.
//!
//! Zero hardcoded map or place names: reference maps, aliases, and printed landmarks
//! are injected declaratively from `NativeStore::declared_map_specs()`.

use std::time::{Duration, Instant};

use pa_db::{DeclaredMapDef, MapLandmarkDef};
use pa_protocol::ScreenRect;

use crate::ocr::{
    decode_image_file_gray_resized, recognize_bgr_winrt_boxes, recognize_bgr_winrt_lines,
    OcrTextBox,
};

const COARSE_FFT_N: usize = 128;
const FINE_FFT_N: usize = 256;
const GRID_MID_W: usize = 512;
const GRID_DEEP_W: usize = 1024;

#[derive(Clone, Copy, Debug)]
pub struct MapViewCamera {
    pub tx: f64,
    pub ty: f64,
    pub sx: f64,
    pub sy: f64,
    pub score: f32,
}

impl MapViewCamera {
    #[inline]
    pub fn project(&self, nx: f64, ny: f64) -> (i32, i32) {
        (
            (self.tx + nx * self.sx).round() as i32,
            (self.ty + ny * self.sy).round() as i32,
        )
    }

    #[inline]
    pub fn unproject(&self, px: i32, py: i32) -> (f64, f64) {
        let nx = ((px as f64 - self.tx) / self.sx.max(10.0)).clamp(0.0, 1.0);
        let ny = ((py as f64 - self.ty) / self.sy.max(10.0)).clamp(0.0, 1.0);
        (nx, ny)
    }
}

#[derive(Clone, Debug)]
pub struct DetectedMapView {
    pub map_id: String,
    pub parchment_rect: ScreenRect,
    pub is_square_1x: bool,
    pub camera: MapViewCamera,
    pub player_arrow: Option<(f64, f64)>,
}

struct RefMapEntry {
    map_id: String,
    aliases_compact: Vec<String>,
    landmarks: Vec<MapLandmarkDef>,
    aspect: f32,
    gray64_unit: Vec<f32>,
    fft128: Vec<(f32, f32)>,
    isum128: Vec<i64>,
    isq128: Vec<i64>,
    fft256: Vec<(f32, f32)>,
    isum256: Vec<i64>,
    isq256: Vec<i64>,
    gray512: Vec<u8>,
    gray1024: Vec<u8>,
}

pub struct MapAutoDetector {
    refs: Vec<RefMapEntry>,
    loaded_for_game: String,
    last_ocr_anchor_at: Option<Instant>,
}

fn compact_alnum(s: &str) -> String {
    s.chars()
        .filter(|c| c.is_alphanumeric())
        .flat_map(|c| c.to_lowercase())
        .collect()
}

fn make_unit_vec_f32(gray: &[u8]) -> Option<Vec<f32>> {
    if gray.is_empty() {
        return None;
    }
    let mean = gray.iter().map(|&v| v as f32).sum::<f32>() / (gray.len() as f32);
    let mut out = Vec::with_capacity(gray.len());
    let mut nsq = 0.0f32;
    for &v in gray {
        let d = v as f32 - mean;
        nsq += d * d;
        out.push(d);
    }
    let norm = nsq.sqrt();
    if norm < 1e-3 {
        return None;
    }
    let inv = 1.0f32 / norm;
    for d in &mut out {
        *d *= inv;
    }
    Some(out)
}

/// Phase-unbiased continuous box-filter area downsampler (`INTER_AREA` parity).
fn resize_gray_area(src: &[u8], sw: usize, sh: usize, dw: usize, dh: usize) -> Vec<u8> {
    if sw == 0 || sh == 0 || dw == 0 || dh == 0 || src.len() < sw * sh {
        return vec![0u8; dw * dh];
    }
    if sw == dw && sh == dh {
        return src[..sw * sh].to_vec();
    }
    let scale_x = sw as f32 / (dw as f32);
    let scale_y = sh as f32 / (dh as f32);
    let inv_sx = 1.0f32 / scale_x.max(1e-4);
    let inv_sy = 1.0f32 / scale_y.max(1e-4);

    let mut x_spans: Vec<(usize, usize, f32, f32)> = Vec::with_capacity(dw);
    for dx in 0..dw {
        let fx0 = (dx as f32) * scale_x;
        let fx1 = ((dx + 1) as f32 * scale_x).min(sw as f32);
        let ix0 = (fx0.floor() as usize).min(sw - 1);
        let ix1 = ((fx1.ceil() as usize).saturating_sub(1)).clamp(ix0, sw - 1);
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
        x_spans.push((ix0, ix1, w0, w1));
    }

    let mut hbuf = vec![0.0f32; sh * dw];
    for sy in 0..sh {
        let srow = &src[sy * sw..(sy + 1) * sw];
        let drow = &mut hbuf[sy * dw..(sy + 1) * dw];
        for (dx, &(ix0, ix1, w0, w1)) in x_spans.iter().enumerate() {
            if ix0 == ix1 {
                drow[dx] = srow[ix0] as f32;
            } else {
                let mut acc = (srow[ix0] as f32) * w0 + (srow[ix1] as f32) * w1;
                for xx in (ix0 + 1)..ix1 {
                    acc += srow[xx] as f32;
                }
                drow[dx] = acc * inv_sx;
            }
        }
    }

    let mut dst = vec![0u8; dw * dh];
    for dy in 0..dh {
        let fy0 = (dy as f32) * scale_y;
        let fy1 = ((dy + 1) as f32 * scale_y).min(sh as f32);
        let iy0 = (fy0.floor() as usize).min(sh - 1);
        let iy1 = ((fy1.ceil() as usize).saturating_sub(1)).clamp(iy0, sh - 1);
        let drow = &mut dst[dy * dw..(dy + 1) * dw];
        if iy0 == iy1 {
            let srow = &hbuf[iy0 * dw..(iy0 + 1) * dw];
            for dx in 0..dw {
                drow[dx] = srow[dx].round().clamp(0.0, 255.0) as u8;
            }
        } else {
            let wy0 = ((iy0 + 1) as f32 - fy0).clamp(0.0, 1.0);
            let wy1 = (fy1 - (iy1 as f32)).clamp(0.0, 1.0);
            for dx in 0..dw {
                let mut acc = hbuf[iy0 * dw + dx] * wy0 + hbuf[iy1 * dw + dx] * wy1;
                for yy in (iy0 + 1)..iy1 {
                    acc += hbuf[yy * dw + dx];
                }
                drow[dx] = (acc * inv_sy).round().clamp(0.0, 255.0) as u8;
            }
        }
    }
    dst
}

fn build_integral_tables(img: &[u8], w: usize, h: usize) -> (Vec<i64>, Vec<i64>) {
    let stride = w + 1;
    let mut isum = vec![0i64; (h + 1) * stride];
    let mut isq = vec![0i64; (h + 1) * stride];
    for y in 0..h {
        let mut rs = 0i64;
        let mut rsq = 0i64;
        for x in 0..w {
            let v = img[y * w + x] as i64;
            rs += v;
            rsq += v * v;
            isum[(y + 1) * stride + (x + 1)] = isum[y * stride + (x + 1)] + rs;
            isq[(y + 1) * stride + (x + 1)] = isq[y * stride + (x + 1)] + rsq;
        }
    }
    (isum, isq)
}

#[inline]
fn rect_variance_from_integrals(
    isum: &[i64],
    isq: &[i64],
    stride: usize,
    rx: usize,
    ry: usize,
    tw: usize,
    th: usize,
) -> f64 {
    let x1 = rx + tw;
    let y1 = ry + th;
    let s1 = isum[y1 * stride + x1] - isum[ry * stride + x1] - isum[y1 * stride + rx]
        + isum[ry * stride + rx];
    let s2 = isq[y1 * stride + x1] - isq[ry * stride + x1] - isq[y1 * stride + rx]
        + isq[ry * stride + rx];
    let n = (tw * th) as f64;
    (s2 as f64) - ((s1 as f64) * (s1 as f64) / n)
}

/// Precomputed `cos(-2*pi / 2^s)` and `sin(-2*pi / 2^s)` for `s = 1..=10` (`len = 2..=1024`).
/// Eliminates all runtime trigonometric calls inside the 2D FFT butterfly loops.
const FFT_TWIDDLE_COS: [f32; 11] = [
    1.0,
    -1.0,                // len = 2
    0.0,                 // len = 4
    0.707_106_77,        // len = 8
    0.923_879_5,         // len = 16
    0.980_785_3,         // len = 32
    0.995_184_7,         // len = 64
    0.998_795_45,        // len = 128
    0.999_698_8,         // len = 256
    0.999_924_7,         // len = 512
    0.999_981_2,         // len = 1024
];
const FFT_TWIDDLE_SIN_FWD: [f32; 11] = [
    0.0,
    0.0,                 // len = 2
    -1.0,                // len = 4
    -0.707_106_77,       // len = 8
    -0.382_683_43,       // len = 16
    -0.195_090_32,       // len = 32
    -0.098_017_14,       // len = 64
    -0.049_067_674,      // len = 128
    -0.024_541_229,      // len = 256
    -0.012_271_538,      // len = 512
    -0.006_135_884_6,    // len = 1024
];

/// In-place Radix-2 Cooley-Tukey 1D complex FFT (`n` must be a power of 2 <= 1024).
#[inline]
fn fft_1d_radix2(buf: &mut [(f32, f32)], inverse: bool) {
    let n = buf.len();
    let mut j = 0usize;
    for i in 1..n {
        let mut bit = n >> 1;
        while (j & bit) != 0 {
            j ^= bit;
            bit >>= 1;
        }
        j ^= bit;
        if i < j {
            buf.swap(i, j);
        }
    }

    let mut stage = 1usize;
    let mut len = 2usize;
    while len <= n {
        let half = len >> 1;
        let wc = FFT_TWIDDLE_COS[stage];
        let ws = if inverse {
            -FFT_TWIDDLE_SIN_FWD[stage]
        } else {
            FFT_TWIDDLE_SIN_FWD[stage]
        };
        let mut i = 0usize;
        while i < n {
            let mut w = (1.0f32, 0.0f32);
            for k in 0..half {
                let u = buf[i + k];
                let t = buf[i + k + half];
                let v = (t.0 * w.0 - t.1 * w.1, t.0 * w.1 + t.1 * w.0);
                buf[i + k] = (u.0 + v.0, u.1 + v.1);
                buf[i + k + half] = (u.0 - v.0, u.1 - v.1);
                w = (w.0 * wc - w.1 * ws, w.0 * ws + w.1 * wc);
            }
            i += len;
        }
        len <<= 1;
        stage += 1;
    }

    if inverse {
        let inv_n = 1.0f32 / (n as f32);
        for c in buf.iter_mut() {
            c.0 *= inv_n;
            c.1 *= inv_n;
        }
    }
}

fn fft_2d_square(buf: &mut [(f32, f32)], n: usize, inverse: bool, scratch: &mut [(f32, f32)]) {
    for y in 0..n {
        fft_1d_radix2(&mut buf[y * n..(y + 1) * n], inverse);
    }
    for y in 0..n {
        let row = &buf[y * n..(y + 1) * n];
        for x in 0..n {
            scratch[x * n + y] = row[x];
        }
    }
    for x in 0..n {
        fft_1d_radix2(&mut scratch[x * n..(x + 1) * n], inverse);
    }
    for x in 0..n {
        let col = &scratch[x * n..(x + 1) * n];
        for y in 0..n {
            buf[y * n + x] = col[y];
        }
    }
}

fn precompute_real_fft2(gray: &[u8], n: usize) -> Vec<(f32, f32)> {
    let mut buf: Vec<(f32, f32)> = gray.iter().take(n * n).map(|&v| (v as f32, 0.0f32)).collect();
    let mut scratch = vec![(0.0f32, 0.0f32); n * n];
    fft_2d_square(&mut buf, n, false, &mut scratch);
    buf
}

/// Exact every-pixel (`stride = 1`) 2D FFT `TM_CCOEFF_NORMED` with 3-point parabolic sub-pixel peak!
/// Evaluates ALL `(n - tw + 1) * (n - th + 1)` shifts simultaneously with zero missed peaks.
fn match_template_fft_ncc(
    ref_fft: &[(f32, f32)],
    isum: &[i64],
    isq: &[i64],
    n: usize,
    q_unit: &[f32],
    tw: usize,
    th: usize,
    p_buf: &mut [(f32, f32)],
    scratch: &mut [(f32, f32)],
) -> Option<(f32, f64, f64)> {
    if tw < 10 || th < 10 || tw >= n - 1 || th >= n - 1 {
        return None;
    }
    p_buf.fill((0.0f32, 0.0f32));
    for ty in 0..th {
        let qrow = &q_unit[ty * tw..(ty + 1) * tw];
        let prow = &mut p_buf[ty * n..ty * n + tw];
        for tx in 0..tw {
            prow[tx].0 = qrow[tx];
        }
    }
    fft_2d_square(p_buf, n, false, scratch);
    for k in 0..(n * n) {
        let (ar, ai) = ref_fft[k];
        let (br, bi) = p_buf[k];
        // `FFT(R) * conj(FFT(P))` -> circular cross-correlation
        p_buf[k] = (ar * br + ai * bi, ai * br - ar * bi);
    }
    fft_2d_square(p_buf, n, true, scratch);

    let max_x = n - tw;
    let max_y = n - th;
    let min_var = ((tw * th) as f64) * 4.0;
    let mut best = (-1.0f32, 0usize, 0usize);

    let ncc_at = |rx: usize, ry: usize| -> f32 {
        let var = rect_variance_from_integrals(isum, isq, n + 1, rx, ry, tw, th);
        if var < min_var {
            -1.0
        } else {
            p_buf[ry * n + rx].0 / (var.sqrt() as f32)
        }
    };

    for ry in 0..=max_y {
        for rx in 0..=max_x {
            let sc = ncc_at(rx, ry);
            if sc > best.0 {
                best = (sc, rx, ry);
            }
        }
    }
    if best.0 < 0.15 {
        return None;
    }

    let bx = best.1;
    let by = best.2;
    let dx = if bx > 0 && bx < max_x {
        parabolic_subpixel_offset(ncc_at(bx - 1, by), best.0, ncc_at(bx + 1, by))
    } else {
        0.0
    };
    let dy = if by > 0 && by < max_y {
        parabolic_subpixel_offset(ncc_at(bx, by - 1), best.0, ncc_at(bx, by + 1))
    } else {
        0.0
    };
    Some((best.0, (bx as f64) + dx, (by as f64) + dy))
}

#[inline]
fn eval_ncc_at(
    ref_img: &[u8],
    isum: &[i64],
    isq: &[i64],
    rw: usize,
    rx: usize,
    ry: usize,
    q_unit: &[f32],
    tw: usize,
    th: usize,
    min_var: f64,
) -> f32 {
    let var = rect_variance_from_integrals(isum, isq, rw + 1, rx, ry, tw, th);
    if var < min_var {
        return -1.0;
    }
    let mut dot0 = 0.0f32;
    let mut dot1 = 0.0f32;
    let mut dot2 = 0.0f32;
    let mut dot3 = 0.0f32;
    let chunks4 = tw / 4;
    for ty in 0..th {
        let r_row = &ref_img[(ry + ty) * rw + rx..(ry + ty) * rw + rx + tw];
        let q_row = &q_unit[ty * tw..ty * tw + tw];
        for c in 0..chunks4 {
            let b = c * 4;
            dot0 += (r_row[b] as f32) * q_row[b];
            dot1 += (r_row[b + 1] as f32) * q_row[b + 1];
            dot2 += (r_row[b + 2] as f32) * q_row[b + 2];
            dot3 += (r_row[b + 3] as f32) * q_row[b + 3];
        }
        for i in (chunks4 * 4)..tw {
            dot0 += (r_row[i] as f32) * q_row[i];
        }
    }
    (dot0 + dot1 + dot2 + dot3) / (var.sqrt() as f32)
}

#[inline]
fn parabolic_subpixel_offset(xm: f32, x0: f32, xp: f32) -> f64 {
    if xm <= -0.9 || xp <= -0.9 {
        return 0.0;
    }
    let denom = 2.0 * (xm - 2.0 * x0 + xp);
    if denom.abs() < 1e-5 {
        return 0.0;
    }
    ((xm - xp) / denom).clamp(-0.5, 0.5) as f64
}

fn compile_ref_entry(
    map_id: String,
    name_ko: &str,
    name_en: &str,
    aliases: &[String],
    landmarks: Vec<MapLandmarkDef>,
    gray1024: &[u8],
    aspect: f32,
) -> Option<RefMapEntry> {
    if gray1024.len() < GRID_DEEP_W * GRID_DEEP_W {
        return None;
    }
    let g512 = resize_gray_area(gray1024, GRID_DEEP_W, GRID_DEEP_W, GRID_MID_W, GRID_MID_W);
    let g256 = resize_gray_area(&g512, GRID_MID_W, GRID_MID_W, FINE_FFT_N, FINE_FFT_N);
    let g128 = resize_gray_area(&g256, FINE_FFT_N, FINE_FFT_N, COARSE_FFT_N, COARSE_FFT_N);
    let g64 = resize_gray_area(&g128, COARSE_FFT_N, COARSE_FFT_N, 64, 64);
    let u64_vec = make_unit_vec_f32(&g64)?;

    let (isum128, isq128) = build_integral_tables(&g128, COARSE_FFT_N, COARSE_FFT_N);
    let fft128 = precompute_real_fft2(&g128, COARSE_FFT_N);
    let (isum256, isq256) = build_integral_tables(&g256, FINE_FFT_N, FINE_FFT_N);
    let fft256 = precompute_real_fft2(&g256, FINE_FFT_N);

    let mut aliases_compact: Vec<String> = aliases
        .iter()
        .map(|a| compact_alnum(a))
        .filter(|s| s.len() >= 2)
        .collect();
    for base in [name_ko, name_en, map_id.as_str()] {
        let c = compact_alnum(base);
        if c.len() >= 2 && !aliases_compact.contains(&c) {
            aliases_compact.push(c);
        }
    }

    Some(RefMapEntry {
        map_id,
        aliases_compact,
        landmarks,
        aspect: aspect.clamp(0.75, 1.35),
        gray64_unit: u64_vec,
        fft128,
        isum128,
        isq128,
        fft256,
        isum256,
        isq256,
        gray512: g512,
        gray1024: gray1024[..GRID_DEEP_W * GRID_DEEP_W].to_vec(),
    })
}

/// Ultra-lightweight (`< 0.02 ms`) warmth check on a small closed-map indicator crop (`~320x180`, `< 0.18 MB`),
/// eliminating `6.22 MB` full-screen `1920x1080` captures whenever the map is closed!
pub fn parchment_roi_warmth_ratio(roi_bgr: &[u8], rw: usize, rh: usize) -> f32 {
    if rw < 24 || rh < 24 || roi_bgr.len() < rw * rh * 3 {
        return 0.0;
    }
    let mut warm = 0usize;
    let mut tot = 0usize;
    for yy in (2..(rh - 2)).step_by(4) {
        let row = yy * rw;
        for xx in (2..(rw - 2)).step_by(4) {
            let o = (row + xx) * 3;
            let b = roi_bgr[o] as i16;
            let g = roi_bgr[o + 1] as i16;
            let r = roi_bgr[o + 2] as i16;
            tot += 1;
            // Require genuine warm parchment sepia chroma (`R > G > B` with `R - B >= 8`)
            // so neutral gray UI/fog (`R == G == B`, e.g. 102/128/245) returns 0.00!
            let rb = r - b;
            if r >= 108 && g >= 94 && b >= 70 && rb >= 8 && rb <= 68 && g >= b + 2 && r >= g - 4 {
                warm += 1;
            }
        }
    }
    if tot == 0 {
        0.0
    } else {
        warm as f32 / (tot as f32)
    }
}

/// Fast (`0.05 ms`) check of warm parchment occupancy across the active map region (`x = 22%..92%`).
pub fn central_parchment_warmth_ratio(bgr: &[u8], w: usize, h: usize) -> f32 {
    if w < 160 || h < 120 || bgr.len() < w * h * 3 {
        return 0.0;
    }
    let x0 = w * 22 / 100;
    let x1 = w * 92 / 100;
    let y0 = h * 12 / 100;
    let y1 = h * 88 / 100;
    let mut warm = 0usize;
    let mut tot = 0usize;
    for yy in (y0..y1).step_by(8) {
        let row = yy * w;
        for xx in (x0..x1).step_by(8) {
            let o = (row + xx) * 3;
            let b = bgr[o] as i16;
            let g = bgr[o + 1] as i16;
            let r = bgr[o + 2] as i16;
            tot += 1;
            let rb = r - b;
            if r >= 102 && g >= 88 && b >= 66 && rb >= 8 && rb <= 72 && g >= b + 2 && r >= g - 4 {
                warm += 1;
            }
        }
    }
    if tot == 0 {
        0.0
    } else {
        warm as f32 / (tot as f32)
    }
}

impl Default for MapAutoDetector {
    fn default() -> Self {
        Self::new()
    }
}

impl MapAutoDetector {
    pub fn new() -> Self {
        Self {
            refs: Vec::new(),
            loaded_for_game: String::new(),
            last_ocr_anchor_at: None,
        }
    }

    /// Load or refresh declarative map definitions (precomputing 128/256 2D FFTs + 512/1024 grids + landmarks).
    pub fn ensure_loaded_specs(&mut self, game_id: &str, specs: &[DeclaredMapDef]) {
        if self.loaded_for_game == game_id && !self.refs.is_empty() {
            return;
        }
        self.loaded_for_game = game_id.to_string();
        self.refs.clear();
        for sp in specs {
            if let Some(ref path) = sp.image_path {
                if let Ok((g1024, aspect)) =
                    decode_image_file_gray_resized(path, GRID_DEEP_W, GRID_DEEP_W)
                {
                    if let Some(entry) = compile_ref_entry(
                        sp.map_id.clone(),
                        &sp.name_ko,
                        &sp.name_en,
                        &sp.aliases,
                        sp.landmarks.clone(),
                        &g1024,
                        aspect,
                    ) {
                        self.refs.push(entry);
                        continue;
                    }
                }
            }
            self.refs.push(RefMapEntry {
                map_id: sp.map_id.clone(),
                aliases_compact: sp
                    .aliases
                    .iter()
                    .map(|a| compact_alnum(a))
                    .filter(|s| s.len() >= 2)
                    .collect(),
                landmarks: sp.landmarks.clone(),
                aspect: 1.0,
                gray64_unit: Vec::new(),
                fft128: Vec::new(),
                isum128: Vec::new(),
                isq128: Vec::new(),
                fft256: Vec::new(),
                isum256: Vec::new(),
                isq256: Vec::new(),
                gray512: Vec::new(),
                gray1024: Vec::new(),
            });
        }
    }

    pub fn ensure_loaded(
        &mut self,
        game_id: &str,
        maps: &[(String, String, String, Option<std::path::PathBuf>)],
    ) {
        let specs: Vec<DeclaredMapDef> = maps
            .iter()
            .map(|(id, ko, en, p)| DeclaredMapDef {
                map_id: id.clone(),
                name_ko: ko.clone(),
                name_en: en.clone(),
                aliases: vec![ko.clone(), en.clone()],
                image_path: p.clone(),
                landmarks: Vec::new(),
            })
            .collect();
        self.ensure_loaded_specs(game_id, &specs);
    }

    pub fn register_in_memory_ref(
        &mut self,
        game_id: &str,
        map_id: &str,
        name_ko: &str,
        name_en: &str,
        gray1024: &[u8],
        aspect: f32,
        landmarks: Vec<MapLandmarkDef>,
    ) {
        if self.loaded_for_game != game_id {
            self.loaded_for_game = game_id.to_string();
            self.refs.clear();
        }
        self.refs.retain(|r| r.map_id != map_id);
        if let Some(entry) = compile_ref_entry(
            map_id.to_string(),
            name_ko,
            name_en,
            &[name_ko.to_string(), name_en.to_string()],
            landmarks,
            gray1024,
            aspect,
        ) {
            self.refs.push(entry);
        }
    }

    pub fn detect_parchment_rect(&self, bgr: &[u8], w: usize, h: usize) -> Option<(ScreenRect, bool)> {
        self.detect_parchment_rect_tracked(bgr, w, h, false)
    }

    pub fn detect_parchment_rect_tracked(
        &self,
        bgr: &[u8],
        w: usize,
        h: usize,
        already_open: bool,
    ) -> Option<(ScreenRect, bool)> {
        if w < 320 || h < 240 || bgr.len() < w * h * 3 {
            return None;
        }
        let scale = (240.0f32 / (h as f32)).min(1.0);
        let sw = ((w as f32 * scale).round() as usize).max(80);
        let sh = ((h as f32 * scale).round() as usize).max(60);

        let mut mask = vec![0u8; sw * sh];
        for y in 0..sh {
            let sy0 = (y * h) / sh;
            let sy1 = (((y + 1) * h) / sh).min(h - 1);
            let sy_m = (sy0 + sy1) >> 1;
            for x in 0..sw {
                let sx0 = (x * w) / sw;
                let sx1 = (((x + 1) * w) / sw).min(w - 1);
                let sx_m = (sx0 + sx1) >> 1;
                let o1 = (sy0 * w + sx0) * 3;
                let o2 = (sy_m * w + sx_m) * 3;
                let b = (bgr[o1] as i16 + bgr[o2] as i16) >> 1;
                let g = (bgr[o1 + 1] as i16 + bgr[o2 + 1] as i16) >> 1;
                let r = (bgr[o1 + 2] as i16 + bgr[o2 + 2] as i16) >> 1;
                let is_parch = if already_open {
                    r >= 96 && g >= 88 && b >= 72 && (r - b).abs() <= 66 && r >= b - 18
                } else {
                    r >= 108 && g >= 100 && b >= 84 && (r - b).abs() <= 58 && r >= b - 16
                };
                if is_parch {
                    mask[y * sw + x] = 1;
                }
            }
        }

        // 5x5 morphological close
        let mut dil = vec![0u8; sw * sh];
        for y in 2..(sh - 2) {
            for x in 2..(sw - 2) {
                let mut any = 0u8;
                'd: for dy in -2..=2i32 {
                    let row = ((y as i32 + dy) as usize) * sw;
                    for dx in -2..=2i32 {
                        if mask[row + (x as i32 + dx) as usize] != 0 {
                            any = 1;
                            break 'd;
                        }
                    }
                }
                dil[y * sw + x] = any;
            }
        }
        let mut closed = vec![0u8; sw * sh];
        for y in 2..(sh - 2) {
            for x in 2..(sw - 2) {
                let mut all = 1u8;
                'e: for dy in -2..=2i32 {
                    let row = ((y as i32 + dy) as usize) * sw;
                    for dx in -2..=2i32 {
                        if dil[row + (x as i32 + dx) as usize] == 0 {
                            all = 0;
                            break 'e;
                        }
                    }
                }
                closed[y * sw + x] = all;
            }
        }

        let mut vis = vec![false; sw * sh];
        let min_h = ((sh as f32) * if already_open { 0.28 } else { 0.42 }) as usize;
        let mut best: Option<(usize, usize, usize, usize, usize)> = None;

        for y in 0..sh {
            for x in 0..sw {
                let idx = y * sw + x;
                if closed[idx] == 0 || vis[idx] {
                    continue;
                }
                let mut stack = vec![(x, y)];
                vis[idx] = true;
                let (mut lx, mut rx, mut ty, mut by) = (x, x, y, y);
                let mut area = 0usize;
                while let Some((cx, cy)) = stack.pop() {
                    area += 1;
                    lx = lx.min(cx);
                    rx = rx.max(cx);
                    ty = ty.min(cy);
                    by = by.max(cy);
                    for ny in cy.saturating_sub(1)..=(cy + 1).min(sh - 1) {
                        for nx in cx.saturating_sub(1)..=(cx + 1).min(sw - 1) {
                            let ni = ny * sw + nx;
                            if closed[ni] != 0 && !vis[ni] {
                                vis[ni] = true;
                                stack.push((nx, ny));
                            }
                        }
                    }
                }
                let cw = rx - lx + 1;
                let ch = by - ty + 1;
                if ch < min_h || cw < min_h {
                    continue;
                }
                let aspect = cw as f32 / (ch as f32);
                let fill = area as f32 / ((cw * ch) as f32);
                let right_frac = (rx + 1) as f32 / (sw as f32);
                let left_frac = lx as f32 / (sw as f32);
                // Reject narrow portrait Journal center sheet (`x ≈ 28%..65% w`, `aspect ≈ 0.84`)
                // so Journal (`일지`) never triggers map 2D-FFT or OCR!
                if !already_open
                    && right_frac < 0.71
                    && left_frac > 0.21
                    && aspect < 0.92
                    && cw < (sh * 74 / 100)
                {
                    continue;
                }
                // Height-anchored horizontal reach supports 16:9, 21:9 (3440x1440), and 32:9 (5120x1440)
                // where the center-right map sheet ends < 0.68*sw due to wide side pillar margins!
                let right_margin_px = sw.saturating_sub(rx + 1);
                let sq_reach_ok = right_frac >= 0.68
                    || (right_margin_px <= (sh * 62 / 100) && (rx + 1) > sw / 2);
                let wide_reach_ok = right_frac >= 0.74
                    || (right_margin_px <= (sh * 48 / 100) && (rx + 1) > (sw * 54 / 100));
                let is_sq = (0.88..=1.22).contains(&aspect)
                    && sq_reach_ok
                    && fill >= if already_open { 0.22 } else { 0.34 };
                let is_wide = (1.18..=2.55).contains(&aspect)
                    && wide_reach_ok
                    && ch >= ((sh as f32 * if already_open { 0.42 } else { 0.56 }) as usize)
                    && fill >= if already_open { 0.20 } else { 0.30 };
                if (is_sq || is_wide) && best.as_ref().map_or(true, |b| area > b.0) {
                    best = Some((area, lx, ty, cw, ch));
                }
            }
        }

        if let Some((_, mut rx, mut ry, mut rw, mut rh)) = best {
            let density_thr = if already_open { 0.25 } else { 0.40 };
            let mut good_r = Vec::new();
            for yy in ry..(ry + rh) {
                let cnt = (rx..(rx + rw)).filter(|&xx| closed[yy * sw + xx] != 0).count();
                if (cnt as f32 / rw as f32) >= density_thr {
                    good_r.push(yy);
                }
            }
            let mut good_c = Vec::new();
            for xx in rx..(rx + rw) {
                let cnt = (ry..(ry + rh)).filter(|&yy| closed[yy * sw + xx] != 0).count();
                if (cnt as f32 / rh as f32) >= density_thr {
                    good_c.push(xx);
                }
            }
            if good_r.len() >= (rh * 70 / 100) && good_c.len() >= (rw * 70 / 100) {
                let nx0 = *good_c.first().unwrap();
                let nx1 = *good_c.last().unwrap() + 1;
                let ny0 = *good_r.first().unwrap();
                let ny1 = *good_r.last().unwrap() + 1;
                let n_asp = (nx1 - nx0) as f32 / ((ny1 - ny0).max(1) as f32);
                if (0.83..=2.45).contains(&n_asp) {
                    rx = nx0;
                    ry = ny0;
                    rw = nx1 - nx0;
                    rh = ny1 - ny0;
                }
            }

            let mx = ((rx as f32 / scale).round() as i32).clamp(0, w as i32 - 2);
            let my = ((ry as f32 / scale).round() as i32).clamp(0, h as i32 - 2);
            let mw = ((rw as f32 / scale).round() as i32).clamp(64, w as i32 - mx);
            let mh = ((rh as f32 / scale).round() as i32).clamp(64, h as i32 - my);
            let full_asp = mw as f32 / (mh as f32);
            let is_square_1x = (0.85..=1.18).contains(&full_asp) && mw < ((w as f32 * 0.82) as i32);
            return Some((
                ScreenRect {
                    x: mx,
                    y: my,
                    w: mw,
                    h: mh,
                },
                is_square_1x,
            ));
        }

        // Deep-zoom fallback when dense dark forest/river ink splits bright connected components:
        // works both when `already_open` (`warmth >= 0.12`) AND when opening an already-zoomed dark forest map
        // (`warmth >= 0.24` on the right map area `x = 22%..94%` while the left legend sidebar `x = 1%..14%` is dark!).
        let warmth = central_parchment_warmth_ratio(bgr, w, h);
        let cold_zoomed_map_likely = if !already_open && warmth >= 0.17 {
            let mut l_sum = 0u64;
            let mut l_cnt = 0u64;
            let mut r_warm = 0u64;
            let mut r_cnt = 0u64;
            for yy in (h * 18 / 100..h * 82 / 100).step_by(12) {
                for xx in (w / 100..w * 13 / 100).step_by(8) {
                    let o = (yy * w + xx) * 3;
                    l_sum += (bgr[o] as u64 + bgr[o + 1] as u64 + bgr[o + 2] as u64) / 3;
                    l_cnt += 1;
                }
                for xx in (w * 64 / 100..w * 92 / 100).step_by(8) {
                    let o = (yy * w + xx) * 3;
                    let b = bgr[o] as i16;
                    let g = bgr[o + 1] as i16;
                    let r = bgr[o + 2] as i16;
                    r_cnt += 1;
                    if r >= 92 && g >= 84 && b >= 68 && (r - b).abs() <= 68 && r >= b - 18 {
                        r_warm += 1;
                    }
                }
            }
            let left_dark = l_cnt > 0 && (l_sum / l_cnt) <= 60;
            let right_has_paper = r_cnt > 0 && (r_warm as f32 / r_cnt as f32) >= 0.14;
            left_dark && right_has_paper
        } else {
            false
        };
        if (already_open && warmth >= 0.12) || cold_zoomed_map_likely {
            return Some((
                ScreenRect {
                    x: (w as i32) * 16 / 100,
                    y: (h as i32) * 6 / 100,
                    w: (w as i32) * 81 / 100,
                    h: (h as i32) * 91 / 100,
                },
                false,
            ));
        }

        None
    }

    pub fn detect_map_view(
        &mut self,
        bgr: &[u8],
        w: usize,
        h: usize,
        preferred_map_id: &str,
        prev_camera: Option<MapViewCamera>,
    ) -> Option<DetectedMapView> {
        self.detect_map_view_tracked(bgr, w, h, preferred_map_id, prev_camera, prev_camera.is_some())
    }

    /// Detect expedition map, identify `map_id`, solve exact 2D FFT + `3x3` Grid `512/1024` Sub-Pixel Camera
    /// (with 75+ printed-landmark WinRT OCR anchor fallback), and locate crimson player arrow.
    pub fn detect_map_view_tracked(
        &mut self,
        bgr: &[u8],
        w: usize,
        h: usize,
        preferred_map_id: &str,
        prev_camera: Option<MapViewCamera>,
        already_open: bool,
    ) -> Option<DetectedMapView> {
        self.detect_map_view_tracked_masked(
            bgr,
            w,
            h,
            preferred_map_id,
            prev_camera,
            already_open,
            &[],
        )
    }

    /// Mask-aware variant allowing `WDA_NONE(0)` map pin overlays (zero Windows 11 DWM protected
    /// re-composition stall!) without letting drawn pins/pings perturb 2D FFT, `3x3` grid polish,
    /// or crimson player-arrow detection.
    #[allow(clippy::too_many_arguments)]
    pub fn detect_map_view_tracked_masked(
        &mut self,
        bgr: &[u8],
        w: usize,
        h: usize,
        preferred_map_id: &str,
        prev_camera: Option<MapViewCamera>,
        already_open: bool,
        overlay_mask_rects: &[ScreenRect],
    ) -> Option<DetectedMapView> {
        let (parch, is_sq_1x) = self.detect_parchment_rect_tracked(bgr, w, h, already_open)?;

        let mut sq_map_idx: Option<usize> = None;
        let mut sq_top_margin: f32 = 0.0;
        let mut sq_hint_cam: Option<MapViewCamera> = None;

        // 1. Fast 0.05ms 64x64 global pre-ranking when square container is visible
        if is_sq_1x && !self.refs.is_empty() {
            let pw = parch.w as usize;
            let ph = parch.h as usize;
            let mut crop_gray = Vec::with_capacity(pw * ph);
            for yy in (parch.y as usize)..(parch.y as usize + ph) {
                for xx in (parch.x as usize)..(parch.x as usize + pw) {
                    let o = (yy * w + xx) * 3;
                    let g = ((bgr[o] as u32 * 29 + bgr[o + 1] as u32 * 150 + bgr[o + 2] as u32 * 77 + 128)
                        >> 8) as u8;
                    crop_gray.push(g);
                }
            }
            let q64 = resize_gray_area(&crop_gray, pw, ph, 64, 64);
            if let Some(q_unit) = make_unit_vec_f32(&q64) {
                let mut scores: Vec<(f32, usize)> = Vec::new();
                for (i, r) in self.refs.iter().enumerate() {
                    if !r.gray64_unit.is_empty() {
                        let dot: f32 = q_unit.iter().zip(r.gray64_unit.iter()).map(|(a, b)| a * b).sum();
                        scores.push((dot, i));
                    }
                }
                scores.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
                if let Some(&(best_sc, best_idx)) = scores.first() {
                    let sec_sc = scores.get(1).map(|s| s.0).unwrap_or(0.0);
                    if best_sc >= 0.36 {
                        sq_map_idx = Some(best_idx);
                        sq_top_margin = best_sc - sec_sc;
                        sq_hint_cam = Some(MapViewCamera {
                            tx: parch.x as f64,
                            ty: parch.y as f64,
                            sx: parch.w as f64,
                            sy: parch.h as f64,
                            score: best_sc,
                        });
                    }
                }
            }
        }

        // 2. Exact 2D Radix-2 FFT `TM_CCOEFF_NORMED` (`128 -> 256`) + `3x3` Grid `512/1024` Sub-Pixel Polish!
        let mut detected_idx: Option<usize> = None;
        let mut camera: Option<MapViewCamera> = None;

        if !self.refs.is_empty() {
            // Fast path A: if `already_open` on `preferred_map_id` (or `preferred_map_id` locks >= 0.68 cold),
            // probe `preferred_map_id` first!
            if let Some(p_idx) = self
                .refs
                .iter()
                .position(|r| r.map_id == preferred_map_id && !r.fft256.is_empty())
            {
                // Skip cold preferred_map short-circuit if 1x square global pre-rank strongly points to a DIFFERENT map!
                let sq_disagrees = !already_open
                    && sq_map_idx.is_some_and(|si| si != p_idx && sq_top_margin >= 0.025);
                if !sq_disagrees {
                    let prior = prev_camera.or(sq_hint_cam);
                    if let Some(cam) = estimate_fft_and_grid_camera(
                        bgr,
                        w,
                        h,
                        parch,
                        &self.refs[p_idx],
                        prior,
                        overlay_mask_rects,
                    ) {
                        let fast_thr = if already_open {
                            0.42
                        } else if sq_map_idx == Some(p_idx) {
                            0.68
                        } else {
                            0.76
                        };
                        if cam.score >= fast_thr {
                            detected_idx = Some(p_idx);
                            camera = Some(cam);
                        }
                    }
                }
            }

            // Fast path B: if `sq_map_idx` won 64x64 correlation decisively (`>= 0.54` with `>= 0.16` margin)
            if camera.is_none() {
                if let Some(s_idx) = sq_map_idx {
                    if sq_hint_cam.is_some_and(|c| c.score >= 0.54) && sq_top_margin >= 0.16 {
                        let prior = prev_camera.or(sq_hint_cam);
                        if let Some(cam) = estimate_fft_and_grid_camera(
                            bgr,
                            w,
                            h,
                            parch,
                            &self.refs[s_idx],
                            prior,
                            overlay_mask_rects,
                        ) {
                            if cam.score >= 0.48 {
                                detected_idx = Some(s_idx);
                                camera = Some(cam);
                            }
                        }
                    }
                }
            }

            // Full multi-map visual ranking across all loaded maps (identifies zoomed maps even when
            // the top-left title banner is scrolled completely off screen!)
            if camera.is_none() {
                let mut ranked: Vec<(f32, usize, MapViewCamera)> = Vec::new();
                for (idx, r) in self.refs.iter().enumerate() {
                    if r.fft256.is_empty() {
                        continue;
                    }
                    let prior = if Some(idx) == sq_map_idx {
                        sq_hint_cam
                    } else {
                        None
                    };
                    if let Some(cam) = estimate_fft_and_grid_camera(
                        bgr,
                        w,
                        h,
                        parch,
                        r,
                        prior,
                        overlay_mask_rects,
                    ) {
                        ranked.push((cam.score, idx, cam));
                    }
                }
                ranked.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
                if let Some(&(top_sc, top_idx, top_cam)) = ranked.first() {
                    let sec_sc = ranked.get(1).map(|x| x.0).unwrap_or(0.0);
                    let min_sc = if already_open { 0.42 } else { 0.50 };
                    let min_margin = if already_open || self.refs[top_idx].map_id == preferred_map_id {
                        0.03
                    } else {
                        0.07
                    };
                    if top_sc >= min_sc && (ranked.len() == 1 || (top_sc - sec_sc) >= min_margin || top_sc >= 0.72) {
                        detected_idx = Some(top_idx);
                        camera = Some(top_cam);
                    }
                }
            }
        }

        if camera.is_none() {
            if let (Some(idx), Some(scam)) = (sq_map_idx, sq_hint_cam) {
                if scam.score >= 0.46 {
                    detected_idx = Some(idx);
                    camera = Some(scam);
                }
            }
        }

        // 3. Declarative Printed-Landmark WinRT OCR Anchor Fallback (`2.2s` cooldown, ONLY when `already_open`
        //    on deep zoom where FFT confidence dropped `< 0.45`, NEVER spamming full-screen OCR on non-map menus!)
        let any_ref_has_fft = self.refs.iter().any(|r| !r.fft256.is_empty());
        let now = Instant::now();
        let ocr_ready = self
            .last_ocr_anchor_at
            .map_or(true, |t| now.duration_since(t) >= Duration::from_millis(2200));
        if (already_open || !any_ref_has_fft)
            && camera.as_ref().map_or(true, |c| c.score < 0.45)
            && ocr_ready
            && !self.refs.is_empty()
        {
            self.last_ocr_anchor_at = Some(now);
            if let Ok(boxes) = recognize_bgr_winrt_boxes(bgr, w, h, "en-US") {
                if !boxes.is_empty() {
                    let mut lm_order: Vec<usize> = (0..self.refs.len()).collect();
                    lm_order.sort_by_key(|&i| {
                        if self.refs[i].map_id == preferred_map_id {
                            0usize
                        } else if Some(i) == sq_map_idx {
                            1
                        } else {
                            2
                        }
                    });
                    for idx in lm_order {
                        let r = &self.refs[idx];
                        if r.landmarks.is_empty() {
                            continue;
                        }
                        let scale_prior = camera.or(prev_camera).or(sq_hint_cam);
                        if let Some(ocr_cam) = solve_camera_from_ocr_landmarks_boxes(
                            &boxes,
                            &r.landmarks,
                            r.aspect,
                            h,
                            scale_prior,
                        ) {
                            detected_idx = Some(idx);
                            camera = Some(ocr_cam);
                            break;
                        }
                    }
                }
            }
        }

        // 4. Top-left banner WinRT OCR fallback ONLY when 1.0x square parchment is open AND reference PNGs are absent!
        if detected_idx.is_none() && !any_ref_has_fft && is_sq_1x && !self.refs.is_empty() {
            let bx = parch.x + ((parch.w as f32 * 0.015) as i32);
            let by = parch.y + ((parch.h as f32 * 0.015) as i32);
            let bw = ((parch.w as f32 * 0.44) as i32).clamp(60, parch.w - 4);
            let bh = ((parch.h as f32 * 0.115) as i32).clamp(24, parch.h - 4);
            let mut banner = vec![0u8; (bw * bh * 3) as usize];
            for rr in 0..(bh as usize) {
                let so = (((by as usize) + rr) * w + (bx as usize)) * 3;
                let doff = rr * (bw as usize) * 3;
                banner[doff..doff + (bw as usize) * 3]
                    .copy_from_slice(&bgr[so..so + (bw as usize) * 3]);
            }
            for lang in ["en-US", "ko"] {
                if let Ok(lines) = recognize_bgr_winrt_lines(&banner, bw as usize, bh as usize, lang) {
                    let joined = compact_alnum(&lines.join(" "));
                    for (idx, r) in self.refs.iter().enumerate() {
                        if r.aliases_compact
                            .iter()
                            .any(|al| al.len() >= 3 && joined.contains(al))
                        {
                            detected_idx = Some(idx);
                            camera = Some(MapViewCamera {
                                tx: parch.x as f64,
                                ty: parch.y as f64,
                                sx: parch.w as f64,
                                sy: parch.h as f64,
                                score: 0.68,
                            });
                            break;
                        }
                    }
                }
                if detected_idx.is_some() {
                    break;
                }
            }
        }

        let idx = detected_idx?;
        let cam = camera?;
        let map_id = self.refs[idx].map_id.clone();
        let effective_sq_1x = is_sq_1x && cam.sx <= (parch.w as f64) * 1.07;
        let arrow = detect_crimson_player_arrow(bgr, w, h, parch, &cam, overlay_mask_rects);

        Some(DetectedMapView {
            map_id,
            parchment_rect: parch,
            is_square_1x: effective_sq_1x,
            camera: cam,
            player_arrow: arrow,
        })
    }
}

/// Stage 1 (`128x128` -> `256x256` Exact 2D Radix-2 FFT `TM_CCOEFF_NORMED` across every pixel)
/// + Stage 2 (`3x3` Grid Multi-Sector `512x512`/`1024x1024` Sub-Pixel Polish & Scale Triangulation).
#[inline]
fn point_in_any_rect_pad(x: i32, y: i32, rects: &[ScreenRect], pad: i32) -> bool {
    for r in rects {
        if x >= r.x - pad && x < r.x + r.w + pad && y >= r.y - pad && y < r.y + r.h + pad {
            return true;
        }
    }
    false
}

fn estimate_fft_and_grid_camera(
    bgr: &[u8],
    fw: usize,
    fh: usize,
    parch: ScreenRect,
    rmap: &RefMapEntry,
    prev_cam: Option<MapViewCamera>,
    overlay_mask_rects: &[ScreenRect],
) -> Option<MapViewCamera> {
    if rmap.fft128.is_empty() || rmap.fft256.is_empty() {
        return None;
    }

    // Center the clean square FFT query patch inside `parch` (which automatically avoids the left
    // black legend sidebar `[0..322]` on zoomed maps as well as top/bottom HUD chrome!).
    let parch_cx = (parch.x as f32) + (parch.w as f32) * 0.5;
    let parch_cy = (parch.y as f32) + (parch.h as f32) * 0.5;
    let ps = ((parch.w.min(parch.h) as f32 * 0.48).round() as i32)
        .clamp(128, 480.min(fw as i32 - 16).min(fh as i32 - 16));
    let px0 = ((parch_cx - (ps as f32) * 0.5).round() as i32).clamp(0, fw as i32 - ps) as usize;
    let py0 = ((parch_cy - (ps as f32) * 0.5).round() as i32).clamp(0, fh as i32 - ps) as usize;
    let ps_u = ps as usize;
    let pcx = (px0 as f64) + (ps_u as f64) * 0.5;
    let pcy = (py0 as f64) + (ps_u as f64) * 0.5;

    let mut patch_gray = vec![0u8; ps_u * ps_u];
    let has_masks = !overlay_mask_rects.is_empty();
    let mut masked_indices: Vec<usize> = Vec::new();
    let mut clean_sum = 0u64;
    let mut clean_cnt = 0u64;
    for yy in 0..ps_u {
        let sy = py0 + yy;
        let srow = sy * fw + px0;
        let drow = yy * ps_u;
        for xx in 0..ps_u {
            let sx = px0 + xx;
            if has_masks && point_in_any_rect_pad(sx as i32, sy as i32, overlay_mask_rects, 2) {
                masked_indices.push(drow + xx);
                continue;
            }
            let o = (srow + xx) * 3;
            let g = ((bgr[o] as u32 * 29 + bgr[o + 1] as u32 * 150 + bgr[o + 2] as u32 * 77 + 128)
                >> 8) as u8;
            patch_gray[drow + xx] = g;
            clean_sum += g as u64;
            clean_cnt += 1;
        }
    }
    if !masked_indices.is_empty() {
        let fill_g = if clean_cnt > 0 {
            (clean_sum / clean_cnt) as u8
        } else {
            136u8
        };
        for idx in masked_indices {
            patch_gray[idx] = fill_g;
        }
    }

    let patch_144 = resize_gray_area(&patch_gray, ps_u, ps_u, 144, 144);
    let patch_96 = resize_gray_area(&patch_144, 144, 144, 96, 96);

    let aspect = (rmap.aspect as f64).clamp(0.75, 1.35);
    let min_s = ((ps_u as f64) * 1.05).max((fh as f64) * 0.72);
    let max_s = (fh as f64) * 4.85;

    // Stage 1A: `128x128` 2D FFT multi-scale coarse lock (`0.18 ms` per scale, `stride = 1`!)
    let mut p128 = vec![(0.0f32, 0.0f32); COARSE_FFT_N * COARSE_FFT_N];
    let mut sc128 = vec![(0.0f32, 0.0f32); COARSE_FFT_N * COARSE_FFT_N];
    let mut coarse_tried: Vec<(usize, usize)> = Vec::with_capacity(28);
    let mut coarse_best_sc = -1.0f32;
    let mut coarse_best_s = fh as f64;

    let mut probe_coarse = |scale_px: f64, best_sc: &mut f32, best_s: &mut f64| {
        let ctw = ((COARSE_FFT_N as f64) * (ps_u as f64) / scale_px).round() as usize;
        let cth = ((COARSE_FFT_N as f64) * (ps_u as f64) / (scale_px * aspect)).round() as usize;
        if ctw < 11 || cth < 11 || ctw >= COARSE_FFT_N - 1 || cth >= COARSE_FFT_N - 1 {
            return;
        }
        if coarse_tried.contains(&(ctw, cth)) {
            return;
        }
        coarse_tried.push((ctw, cth));
        let qc = resize_gray_area(&patch_96, 96, 96, ctw, cth);
        let Some(qu) = make_unit_vec_f32(&qc) else { return };
        if let Some((sc, _, _)) = match_template_fft_ncc(
            &rmap.fft128,
            &rmap.isum128,
            &rmap.isq128,
            COARSE_FFT_N,
            &qu,
            ctw,
            cth,
            &mut p128,
            &mut sc128,
        ) {
            if sc > *best_sc {
                *best_sc = sc;
                *best_s = scale_px;
            }
        }
    };

    let mut coarse_locked = false;
    if let Some(pc) = prev_cam {
        if pc.sx >= min_s && pc.sx <= max_s {
            probe_coarse(pc.sx, &mut coarse_best_sc, &mut coarse_best_s);
            if coarse_best_sc >= 0.76 {
                coarse_locked = true;
            } else {
                for mult in [0.72, 0.80, 0.88, 0.94, 0.97, 1.03, 1.06, 1.12, 1.20, 1.30, 1.42] {
                    let cand = pc.sx * mult;
                    if cand >= min_s && cand <= max_s {
                        probe_coarse(cand, &mut coarse_best_sc, &mut coarse_best_s);
                    }
                }
            }
        }
    }
    if coarse_best_sc < 0.60 {
        for step in 0..24 {
            let frac = step as f64 / 23.0;
            probe_coarse(
                min_s * (max_s / min_s).powf(frac),
                &mut coarse_best_sc,
                &mut coarse_best_s,
            );
        }
    }
    if coarse_best_sc < 0.28 {
        return None;
    }

    // Stage 1B: `256x256` 2D FFT fine scale polish + 3-point parabolic sub-pixel peak!
    let mut p256 = vec![(0.0f32, 0.0f32); FINE_FFT_N * FINE_FFT_N];
    let mut sc256 = vec![(0.0f32, 0.0f32); FINE_FFT_N * FINE_FFT_N];
    let mut fine_tried: Vec<(usize, usize)> = Vec::with_capacity(10);
    let mut best_fft_sc = -1.0f32;
    let mut best_pt = (0.0f64, 0.0f64);
    let mut best_tw_th = (128usize, 128usize);

    let fine_mults: &[f64] = if coarse_locked {
        &[0.985, 1.00, 1.015]
    } else {
        &[0.94, 0.97, 0.99, 1.00, 1.01, 1.03, 1.06]
    };
    for &mult in fine_mults {
        let s_px = (coarse_best_s * mult).clamp(min_s, max_s);
        let tw = ((FINE_FFT_N as f64) * (ps_u as f64) / s_px).round() as usize;
        let th = ((FINE_FFT_N as f64) * (ps_u as f64) / (s_px * aspect)).round() as usize;
        if tw < 16 || th < 16 || tw >= FINE_FFT_N - 2 || th >= FINE_FFT_N - 2 {
            continue;
        }
        if fine_tried.contains(&(tw, th)) {
            continue;
        }
        fine_tried.push((tw, th));
        let qf = resize_gray_area(&patch_144, 144, 144, tw, th);
        let Some(qu) = make_unit_vec_f32(&qf) else { continue };
        if let Some((sc, rx_sub, ry_sub)) = match_template_fft_ncc(
            &rmap.fft256,
            &rmap.isum256,
            &rmap.isq256,
            FINE_FFT_N,
            &qu,
            tw,
            th,
            &mut p256,
            &mut sc256,
        ) {
            if sc > best_fft_sc {
                best_fft_sc = sc;
                best_pt = (rx_sub, ry_sub);
                best_tw_th = (tw, th);
            }
        }
    }

    if best_fft_sc < 0.36 {
        return None;
    }

    let (tw_u, th_u) = best_tw_th;
    let fft_sx = (FINE_FFT_N as f64) * (ps_u as f64) / (tw_u as f64);
    let fft_sy = (FINE_FFT_N as f64) * (ps_u as f64) / (th_u as f64);
    let uc = (best_pt.0 + (tw_u as f64) * 0.5) / (FINE_FFT_N as f64);
    let vc = (best_pt.1 + (th_u as f64) * 0.5) / (FINE_FFT_N as f64);
    let cam_fft = MapViewCamera {
        tx: pcx - uc * fft_sx,
        ty: pcy - vc * fft_sy,
        sx: fft_sx,
        sy: fft_sy,
        score: best_fft_sc,
    };

    // Stage 2: `3x3` Grid Multi-Sector `512x512` / `1024x1024` Sub-Pixel Refinement!
    // Polishes `(tx, ty, sx, sy)` across spaced screen quadrants within `±6` ref-px (`< half a hatching period`)
    // and NEVER discards `cam_fft` if fewer than 2 grid sectors lock cleanly.
    if let Some(polished) = polish_camera_with_3x3_grid(
        bgr,
        fw,
        fh,
        parch,
        rmap,
        cam_fft,
        min_s,
        max_s,
        overlay_mask_rects,
    ) {
        return Some(polished);
    }

    Some(cam_fft)
}

#[allow(clippy::too_many_arguments)]
fn polish_camera_with_3x3_grid(
    bgr: &[u8],
    fw: usize,
    fh: usize,
    parch: ScreenRect,
    rmap: &RefMapEntry,
    base_cam: MapViewCamera,
    min_s: f64,
    max_s: f64,
    overlay_mask_rects: &[ScreenRect],
) -> Option<MapViewCamera> {
    let (ref_w, ref_gray) = if base_cam.sx >= (fh as f64) * 1.75 {
        if rmap.gray1024.is_empty() {
            return None;
        }
        (GRID_DEEP_W, &rmap.gray1024)
    } else {
        if rmap.gray512.is_empty() {
            return None;
        }
        (GRID_MID_W, &rmap.gray512)
    };

    let mx0 = (parch.x + (parch.w * 8 / 100)).clamp(16, fw as i32 - 120) as usize;
    let my0 = (parch.y + (parch.h * 8 / 100)).clamp(16, fh as i32 - 120) as usize;
    let mx1 = (parch.x + parch.w - (parch.w * 8 / 100)).clamp((mx0 as i32) + 96, fw as i32 - 8) as usize;
    let my1 = (parch.y + parch.h - (parch.h * 8 / 100)).clamp((my0 as i32) + 96, fh as i32 - 8) as usize;
    let vw = mx1 - mx0;
    let vh = my1 - my0;
    if vw < 180 || vh < 180 {
        return None;
    }

    let cell_w = vw / 3;
    let cell_h = vh / 3;
    let target_t = 52usize;
    let spw = (((target_t as f64) * base_cam.sx / (ref_w as f64)).round() as usize).clamp(36, cell_w.max(36));
    let sph = (((target_t as f64) * base_cam.sy / (ref_w as f64)).round() as usize).clamp(36, cell_h.max(36));
    let tw = (((ref_w as f64) * (spw as f64) / base_cam.sx).round() as usize).clamp(20, 64);
    let th = (((ref_w as f64) * (sph as f64) / base_cam.sy).round() as usize).clamp(20, 64);
    if tw >= ref_w - 8 || th >= ref_w - 8 {
        return None;
    }
    let eff_sx = (ref_w as f64) * (spw as f64) / (tw as f64);
    let eff_sy = (ref_w as f64) * (sph as f64) / (th as f64);

    // Evaluate all 9 `3x3` grid cell centers directly on pure grayscale within a tight local radius!
    let search_rad = if ref_w == GRID_DEEP_W { 16i32 } else { 8i32 };
    let mut votes: Vec<(f32, f64, f64, f64, f64, f64, f64)> = Vec::with_capacity(9);

    for gr in 0..3 {
        for gc in 0..3 {
            let cx_scr = mx0 + gc * cell_w + cell_w / 2;
            let cy_scr = my0 + gr * cell_h + cell_h / 2;
            let lx0 = cx_scr.saturating_sub(spw / 2).min(fw - spw);
            let ly0 = cy_scr.saturating_sub(sph / 2).min(fh - sph);
            let pcx = (lx0 as f64) + (spw as f64) * 0.5;
            let pcy = (ly0 as f64) + (sph as f64) * 0.5;

            let rx_pred = (((pcx - base_cam.tx) / base_cam.sx) * (ref_w as f64) - (tw as f64) * 0.5)
                .round() as i32;
            let ry_pred = (((pcy - base_cam.ty) / base_cam.sy) * (ref_w as f64) - (th as f64) * 0.5)
                .round() as i32;
            // Skip cells projecting near/outside the banner or outer parchment edges
            if rx_pred < 6
                || ry_pred < 6
                || rx_pred > (ref_w as i32 - tw as i32 - 6)
                || ry_pred > (ref_w as i32 - th as i32 - 6)
            {
                continue;
            }

            let mut patch = vec![0u8; spw * sph];
            let mut dark_cnt = 0usize;
            let mut masked_cnt = 0usize;
            let has_masks = !overlay_mask_rects.is_empty();
            for yy in 0..sph {
                let sy = ly0 + yy;
                let srow = sy * fw + lx0;
                let drow = yy * spw;
                for xx in 0..spw {
                    let sx = lx0 + xx;
                    if has_masks
                        && point_in_any_rect_pad(sx as i32, sy as i32, overlay_mask_rects, 2)
                    {
                        masked_cnt += 1;
                    }
                    let o = (srow + xx) * 3;
                    let g = ((bgr[o] as u32 * 29 + bgr[o + 1] as u32 * 150 + bgr[o + 2] as u32 * 77 + 128)
                        >> 8) as u8;
                    if g < 44 {
                        dark_cnt += 1;
                    }
                    patch[drow + xx] = g;
                }
            }
            if masked_cnt * 100 > spw * sph * 12 {
                continue;
            }
            // Reject grid cells occluded by dark UI tooltips
            if (dark_cnt as f32 / ((spw * sph) as f32)) > 0.30 {
                continue;
            }

            let qg = resize_gray_area(&patch, spw, sph, tw, th);
            let Some(qu) = make_unit_vec_f32(&qg) else { continue };

            let x0 = (rx_pred - search_rad).clamp(0, (ref_w - tw) as i32) as usize;
            let x1 = (rx_pred + search_rad).clamp(0, (ref_w - tw) as i32) as usize;
            let y0 = (ry_pred - search_rad).clamp(0, (ref_w - th) as i32) as usize;
            let y1 = (ry_pred + search_rad).clamp(0, (ref_w - th) as i32) as usize;

            let sub_w = (x1 - x0) + tw;
            let sub_h = (y1 - y0) + th;
            let mut sub_ref = vec![0u8; sub_w * sub_h];
            for sy_i in 0..sub_h {
                let s_off = (y0 + sy_i) * ref_w + x0;
                let d_off = sy_i * sub_w;
                sub_ref[d_off..d_off + sub_w].copy_from_slice(&ref_gray[s_off..s_off + sub_w]);
            }
            let (sub_isum, sub_isq) = build_integral_tables(&sub_ref, sub_w, sub_h);
            let max_lx = x1 - x0;
            let max_ly = y1 - y0;
            let min_var = ((tw * th) as f64) * 6.0;

            let mut best = (-1.0f32, 0usize, 0usize);
            for ly in 0..=max_ly {
                for lx in 0..=max_lx {
                    let sc = eval_ncc_at(
                        &sub_ref, &sub_isum, &sub_isq, sub_w, lx, ly, &qu, tw, th, min_var,
                    );
                    if sc > best.0 {
                        best = (sc, lx, ly);
                    }
                }
            }
            if best.0 < 0.46 {
                continue;
            }

            let blx = best.1;
            let bly = best.2;
            let dx = if blx > 0 && blx < max_lx {
                let xm = eval_ncc_at(
                    &sub_ref,
                    &sub_isum,
                    &sub_isq,
                    sub_w,
                    blx - 1,
                    bly,
                    &qu,
                    tw,
                    th,
                    min_var,
                );
                let xp = eval_ncc_at(
                    &sub_ref,
                    &sub_isum,
                    &sub_isq,
                    sub_w,
                    blx + 1,
                    bly,
                    &qu,
                    tw,
                    th,
                    min_var,
                );
                parabolic_subpixel_offset(xm, best.0, xp)
            } else {
                0.0
            };
            let dy = if bly > 0 && bly < max_ly {
                let ym = eval_ncc_at(
                    &sub_ref,
                    &sub_isum,
                    &sub_isq,
                    sub_w,
                    blx,
                    bly - 1,
                    &qu,
                    tw,
                    th,
                    min_var,
                );
                let yp = eval_ncc_at(
                    &sub_ref,
                    &sub_isum,
                    &sub_isq,
                    sub_w,
                    blx,
                    bly + 1,
                    &qu,
                    tw,
                    th,
                    min_var,
                );
                parabolic_subpixel_offset(ym, best.0, yp)
            } else {
                0.0
            };

            let u_sub = ((x0 + blx) as f64 + dx + (tw as f64) * 0.5) / (ref_w as f64);
            let v_sub = ((y0 + bly) as f64 + dy + (th as f64) * 0.5) / (ref_w as f64);
            votes.push((
                best.0,
                pcx,
                pcy,
                u_sub,
                v_sub,
                pcx - u_sub * eff_sx,
                pcy - v_sub * eff_sy,
            ));
        }
    }

    if votes.len() < 2 {
        return None;
    }

    let mut txs: Vec<f64> = votes.iter().map(|v| v.5).collect();
    let mut tys: Vec<f64> = votes.iter().map(|v| v.6).collect();
    txs.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    tys.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let med_tx = txs[txs.len() / 2];
    let med_ty = tys[tys.len() / 2];
    let tol = (base_cam.sx * 0.018).max(12.0);

    let inliers: Vec<&(f32, f64, f64, f64, f64, f64, f64)> = votes
        .iter()
        .filter(|v| (v.5 - med_tx).abs() <= tol && (v.6 - med_ty).abs() <= tol)
        .collect();
    if inliers.len() < 2 {
        return None;
    }

    let aspect = (rmap.aspect as f64).clamp(0.75, 1.35);
    let mut pair_sxs: Vec<f64> = Vec::new();
    for i in 0..inliers.len() {
        for j in (i + 1)..inliers.len() {
            let dx_px = inliers[j].1 - inliers[i].1;
            let du = inliers[j].3 - inliers[i].3;
            if dx_px.abs() >= 140.0 && du.abs() >= 0.05 {
                let s_est = dx_px / du;
                if s_est >= base_cam.sx * 0.96 && s_est <= base_cam.sx * 1.04 {
                    pair_sxs.push(s_est);
                }
            }
            let dy_px = inliers[j].2 - inliers[i].2;
            let dv = inliers[j].4 - inliers[i].4;
            if dy_px.abs() >= 120.0 && dv.abs() >= 0.05 {
                let s_est = (dy_px / dv) / aspect;
                if s_est >= base_cam.sx * 0.96 && s_est <= base_cam.sx * 1.04 {
                    pair_sxs.push(s_est);
                }
            }
        }
    }

    let sx_final = if pair_sxs.len() >= 2 {
        pair_sxs.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        let med_s = pair_sxs[pair_sxs.len() / 2];
        (med_s * 0.90 + base_cam.sx * 0.10).clamp(min_s, max_s)
    } else {
        base_cam.sx
    };
    let sy_final = sx_final * aspect;

    let mut w_sum = 0.0f64;
    let mut tx_acc = 0.0f64;
    let mut ty_acc = 0.0f64;
    for v in &inliers {
        let w_i = (v.0 as f64) * (v.0 as f64);
        w_sum += w_i;
        tx_acc += w_i * (v.1 - v.3 * sx_final);
        ty_acc += w_i * (v.2 - v.4 * sy_final);
    }
    let tx_pol = tx_acc / w_sum;
    let ty_pol = ty_acc / w_sum;

    // Sanity check: polished grid translation must stay consistent with 2D-FFT lock
    if (tx_pol - base_cam.tx).abs() > 38.0 || (ty_pol - base_cam.ty).abs() > 38.0 {
        return None;
    }

    Some(MapViewCamera {
        tx: tx_pol,
        ty: ty_pol,
        sx: sx_final,
        sy: sy_final,
        score: base_cam.score,
    })
}

/// Solve or anchor `(tx, ty, sx, sy)` directly from WinRT OCR bounding boxes matched against
/// declarative printed map landmarks (`MapLandmarkDef`).
pub fn solve_camera_from_ocr_landmarks_boxes(
    boxes: &[OcrTextBox],
    landmarks: &[MapLandmarkDef],
    aspect: f32,
    frame_h: usize,
    prior_cam: Option<MapViewCamera>,
) -> Option<MapViewCamera> {
    if boxes.is_empty() || landmarks.is_empty() {
        return None;
    }

    let mut matched: Vec<(usize, f64, f64, f64, f64)> = Vec::new();
    for b in boxes {
        let bt = compact_alnum(&b.text);
        if bt.len() < 4 {
            continue;
        }
        let bx = (b.x as f64) + (b.w as f64) * 0.5;
        let by = (b.y as f64) + (b.h as f64) * 0.5;

        let mut hit_idx: Option<usize> = None;
        let mut best_len = 0usize;
        for (li, lm) in landmarks.iter().enumerate() {
            for al in &lm.aliases {
                let ac = compact_alnum(al);
                if ac.len() < 4 {
                    continue;
                }
                if bt == ac
                    || (ac.len() >= 5 && bt.contains(&ac))
                    || (bt.len() >= 6 && ac.contains(&bt))
                {
                    if ac.len() > best_len {
                        best_len = ac.len();
                        hit_idx = Some(li);
                    }
                }
            }
        }
        if let Some(li) = hit_idx {
            if !matched.iter().any(|m| m.0 == li) {
                matched.push((li, bx, by, landmarks[li].nx, landmarks[li].ny));
            }
        }
    }

    if matched.is_empty() {
        return None;
    }

    let asp = (aspect as f64).clamp(0.75, 1.35);
    let min_s = (frame_h as f64) * 0.70;
    let max_s = (frame_h as f64) * 5.40;

    if matched.len() >= 2 {
        let mut pair_scales: Vec<f64> = Vec::new();
        for i in 0..matched.len() {
            for j in (i + 1)..matched.len() {
                let dpx = matched[j].1 - matched[i].1;
                let dpy_norm = (matched[j].2 - matched[i].2) / asp;
                let dnx = matched[j].3 - matched[i].3;
                let dny = matched[j].4 - matched[i].4;
                let dist_px = dpx.hypot(dpy_norm);
                let dist_n = dnx.hypot(dny);
                if dist_px >= 60.0 && dist_n >= 0.055 {
                    let s_est = dist_px / dist_n;
                    if s_est >= min_s && s_est <= max_s {
                        pair_scales.push(s_est);
                    }
                }
            }
        }
        if !pair_scales.is_empty() {
            pair_scales.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
            let sx = pair_scales[pair_scales.len() / 2];
            let sy = sx * asp;
            let mut txs: Vec<f64> = matched.iter().map(|m| m.1 - m.3 * sx).collect();
            let mut tys: Vec<f64> = matched.iter().map(|m| m.2 - m.4 * sy).collect();
            txs.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
            tys.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
            return Some(MapViewCamera {
                tx: txs[txs.len() / 2],
                ty: tys[tys.len() / 2],
                sx,
                sy,
                score: 0.74,
            });
        }
    }

    if let Some(pc) = prior_cam {
        if pc.sx >= min_s && pc.sx <= max_s {
            let m = matched[0];
            return Some(MapViewCamera {
                tx: m.1 - m.3 * pc.sx,
                ty: m.2 - m.4 * pc.sy,
                sx: pc.sx,
                sy: pc.sy,
                score: 0.62,
            });
        }
    }

    None
}

fn detect_crimson_player_arrow(
    bgr: &[u8],
    w: usize,
    h: usize,
    parch: ScreenRect,
    cam: &MapViewCamera,
    overlay_mask_rects: &[ScreenRect],
) -> Option<(f64, f64)> {
    let x0 = (parch.x.max(4)) as usize;
    let y0 = (parch.y.max(4)) as usize;
    let x1 = ((parch.x + parch.w).min(w as i32 - 4)) as usize;
    let y1 = ((parch.y + parch.h).min(h as i32 - 4)) as usize;
    if x1 <= x0 + 20 || y1 <= y0 + 20 {
        return None;
    }

    let gw = (x1 - x0) / 2;
    let gh = (y1 - y0) / 2;
    if gw < 10 || gh < 10 {
        return None;
    }
    let ui_s = ((w as f32 / 1920.0).min(h as f32 / 1080.0)).clamp(0.65, 2.5);
    let mask_pad = (3.0 * ui_s).round() as i32;
    let has_masks = !overlay_mask_rects.is_empty();
    let mut red_mask = vec![0u8; gw * gh];
    for gy in 0..gh {
        let yy = y0 + gy * 2;
        for gx in 0..gw {
            let xx = x0 + gx * 2;
            if has_masks && point_in_any_rect_pad(xx as i32, yy as i32, overlay_mask_rects, mask_pad) {
                continue;
            }
            let o = (yy * w + xx) * 3;
            let b = bgr[o] as i32;
            let g = bgr[o + 1] as i32;
            let r = bgr[o + 2] as i32;
            let max_gb = g.max(b);
            let dark_crimson = (r - max_gb) >= 22 && r >= 58 && r * 100 >= max_gb * 138 && g <= 122 && b <= 126;
            let bright_scarlet = (r - max_gb) >= 34 && r >= 135 && r * 100 >= max_gb * 132 && g <= 156 && b <= 152;
            if dark_crimson || bright_scarlet {
                red_mask[gy * gw + gx] = 1;
            }
        }
    }

    let mut vis = vec![false; gw * gh];
    let mut best_cluster: Option<(usize, f64, f64)> = None;
    for gy in 0..gh {
        for gx in 0..gw {
            let i = gy * gw + gx;
            if red_mask[i] == 0 || vis[i] {
                continue;
            }
            let mut stack = vec![(gx, gy)];
            vis[i] = true;
            let mut sx_acc = 0.0f64;
            let mut sy_acc = 0.0f64;
            let mut cnt = 0usize;
            let (mut lx, mut rx, mut ty, mut by) = (gx, gx, gy, gy);
            while let Some((cx, cy)) = stack.pop() {
                cnt += 1;
                sx_acc += (x0 + cx * 2) as f64;
                sy_acc += (y0 + cy * 2) as f64;
                lx = lx.min(cx);
                rx = rx.max(cx);
                ty = ty.min(cy);
                by = by.max(cy);
                for ny in cy.saturating_sub(1)..=(cy + 1).min(gh - 1) {
                    for nx in cx.saturating_sub(1)..=(cx + 1).min(gw - 1) {
                        let ni = ny * gw + nx;
                        if red_mask[ni] != 0 && !vis[ni] {
                            vis[ni] = true;
                            stack.push((nx, ny));
                        }
                    }
                }
            }
            let bw = rx - lx + 1;
            let bh = by - ty + 1;
            let max_cnt = ((220.0 * ui_s * ui_s).round() as usize).max(220);
            let max_box = ((32.0 * ui_s).round() as usize).max(32);
            if (4..=max_cnt).contains(&cnt)
                && bw >= 2
                && bh >= 2
                && bw <= max_box
                && bh <= max_box
                && best_cluster.as_ref().map_or(true, |b| cnt > b.0)
            {
                best_cluster = Some((cnt, sx_acc / (cnt as f64), sy_acc / (cnt as f64)));
            }
        }
    }

    let (_, px, py) = best_cluster?;
    let (nx, ny) = cam.unproject(px.round() as i32, py.round() as i32);
    Some((nx, ny))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn synth_procedural_parchment_1024(seed: u32) -> Vec<u8> {
        const N: usize = 1024;
        let mut g = vec![196u8; N * N];
        for y in 0..N {
            for x in 0..N {
                let fx = x as f32 / (N as f32);
                let fy = y as f32 / (N as f32);
                let h1 = ((fx * 19.0 + seed as f32 * 1.7).sin()
                    * (fy * 23.0 + seed as f32 * 0.9).cos()
                    * 18.0) as i32;
                let h2 = (((fx * 61.0 + fy * 47.0 + seed as f32 * 3.1).sin()) * 12.0) as i32;
                let h3 = (((fx * 137.0 - fy * 113.0).cos()) * 7.0) as i32;
                let mut val = (192 + h1 + h2 + h3).clamp(135, 232);
                let road1 = (fy - (0.22 + 0.55 * fx + 0.08 * (fx * 9.0 + seed as f32).sin())).abs();
                let road2 = (fx - (0.78 - 0.52 * fy + 0.07 * (fy * 11.0 + seed as f32).cos())).abs();
                let trail_h = ((fy * 7.0 + (fx * 13.0 + seed as f32).sin() * 0.22).fract() - 0.5).abs();
                let trail_v = ((fx * 6.0 + (fy * 11.0 + seed as f32 * 1.3).cos() * 0.22).fract() - 0.5).abs();
                let ring = ((fx - 0.44).hypot(fy - 0.48) - (0.21 + 0.02 * (seed as f32))).abs();
                if road1 < 0.0045 || road2 < 0.0045 || ring < 0.0038 || trail_h < 0.014 || trail_v < 0.014 {
                    val = 58;
                }
                g[y * N + x] = val as u8;
            }
        }
        for idx in 0..36usize {
            let bx = ((idx * 173 + (seed as usize) * 97) % 880) + 48;
            let by = ((idx * 251 + (seed as usize) * 53) % 880) + 48;
            let bw = 14 + (idx % 5) * 6;
            let bh = 12 + ((idx * 3) % 5) * 6;
            let shade = if idx % 2 == 0 { 52u8 } else { 82u8 };
            for yy in by..(by + bh).min(N - 1) {
                for xx in bx..(bx + bw).min(N - 1) {
                    if yy == by || yy + 1 == by + bh || xx == bx || xx + 1 == bx + bw {
                        g[yy * N + xx] = 36;
                    } else {
                        g[yy * N + xx] = shade;
                    }
                }
            }
        }
        g
    }

    fn render_simulated_screen(
        map1024: &[u8],
        fw: usize,
        fh: usize,
        container: ScreenRect,
        true_cam: MapViewCamera,
    ) -> Vec<u8> {
        let mut bgr = vec![18u8; fw * fh * 3];
        let x0 = container.x.max(0) as usize;
        let y0 = container.y.max(0) as usize;
        let x1 = (container.x + container.w).min(fw as i32) as usize;
        let y1 = (container.y + container.h).min(fh as i32) as usize;

        for py in y0..y1 {
            for px in x0..x1 {
                let u = (px as f64 - true_cam.tx) / true_cam.sx;
                let v = (py as f64 - true_cam.ty) / true_cam.sy;
                if !(0.0..1.0).contains(&u) || !(0.0..1.0).contains(&v) {
                    continue;
                }
                let fx = (u * 1023.0).clamp(0.0, 1022.999);
                let fy = (v * 1023.0).clamp(0.0, 1022.999);
                let ix = fx as usize;
                let iy = fy as usize;
                let wx = fx - ix as f64;
                let wy = fy - iy as f64;
                let p00 = map1024[iy * 1024 + ix] as f64;
                let p10 = map1024[iy * 1024 + ix + 1] as f64;
                let p01 = map1024[(iy + 1) * 1024 + ix] as f64;
                let p11 = map1024[(iy + 1) * 1024 + ix + 1] as f64;
                let lum = (p00 * (1.0 - wx) * (1.0 - wy)
                    + p10 * wx * (1.0 - wy)
                    + p01 * (1.0 - wx) * wy
                    + p11 * wx * wy)
                    .round()
                    .clamp(0.0, 255.0) as u8;
                let o = (py * fw + px) * 3;
                bgr[o] = ((lum as u32 * 212) >> 8) as u8;
                bgr[o + 1] = ((lum as u32 * 238) >> 8) as u8;
                bgr[o + 2] = lum;
            }
        }
        bgr
    }

    #[test]
    fn test_fft_and_grid_camera_tracks_1x_inside_square_and_deep_zoom() {
        let map_a_1024 = synth_procedural_parchment_1024(1);
        let map_b_1024 = synth_procedural_parchment_1024(2);

        let mut det = MapAutoDetector::new();
        det.register_in_memory_ref("test_pack", "region_alpha", "알파 지구", "Alpha Region", &map_a_1024, 1.0, vec![]);
        det.register_in_memory_ref("test_pack", "region_beta", "베타 지구", "Beta Region", &map_b_1024, 1.0, vec![]);

        let fw = 1920usize;
        let fh = 1080usize;
        let sq_rect = ScreenRect { x: 496, y: 76, w: 928, h: 928 };
        let wide_rect = ScreenRect { x: 322, y: 79, w: 1534, h: 994 };

        // 1.0x unzoomed
        let cam_1x = MapViewCamera { tx: 496.0, ty: 76.0, sx: 928.0, sy: 928.0, score: 1.0 };
        let frame_1x = render_simulated_screen(&map_a_1024, fw, fh, sq_rect, cam_1x);
        let t0 = Instant::now();
        let mv1 = det.detect_map_view(&frame_1x, fw, fh, "", None).expect("1.0x map detected");
        let ms_1x = t0.elapsed().as_secs_f64() * 1000.0;
        assert_eq!(mv1.map_id, "region_alpha");

        // 1.38x zoom inside square
        let s_138 = 928.0 * 1.38;
        let cam_138 = MapViewCamera {
            tx: 960.0 - 0.58 * s_138,
            ty: 540.0 - 0.42 * s_138,
            sx: s_138,
            sy: s_138,
            score: 1.0,
        };
        let frame_138 = render_simulated_screen(&map_a_1024, fw, fh, sq_rect, cam_138);
        let mv138 = det
            .detect_map_view(&frame_138, fw, fh, "region_alpha", Some(mv1.camera))
            .expect("1.38x inside-square zoom detected");
        assert!(!mv138.is_square_1x);
        let (p2x, p2y) = mv138.camera.project(0.62, 0.37);
        let (e2x, e2y) = cam_138.project(0.62, 0.37);
        assert!((p2x - e2x).abs() <= 4 && (p2y - e2y).abs() <= 4);

        // 2.65x cold wide zoom with left black sidebar `(322..1856)`
        let s_265 = 1080.0 * 2.65;
        let cam_265 = MapViewCamera {
            tx: 1089.0 - 0.33 * s_265,
            ty: 575.0 - 0.68 * s_265,
            sx: s_265,
            sy: s_265,
            score: 1.0,
        };
        let frame_265 = render_simulated_screen(&map_a_1024, fw, fh, wide_rect, cam_265);
        let t_cold = Instant::now();
        let mv265 = det
            .detect_map_view(&frame_265, fw, fh, "", None)
            .expect("2.65x cold wide zoom detected");
        let ms_cold = t_cold.elapsed().as_secs_f64() * 1000.0;
        assert_eq!(mv265.map_id, "region_alpha");
        let (p3x, p3y) = mv265.camera.project(0.35, 0.66);
        let (e3x, e3y) = cam_265.project(0.35, 0.66);
        assert!(
            (p3x - e3x).abs() <= 8 && (p3y - e3y).abs() <= 8,
            "2.65x synthetic err: ({p3x},{p3y}) vs ({e3x},{e3y}) cam={:?}",
            mv265.camera
        );

        // 3.40x deep zoom tracked from 2.65x
        let s_340 = 1080.0 * 3.40;
        let cam_340 = MapViewCamera {
            tx: 1089.0 - 0.36 * s_340,
            ty: 575.0 - 0.64 * s_340,
            sx: s_340,
            sy: s_340,
            score: 1.0,
        };
        let frame_340 = render_simulated_screen(&map_a_1024, fw, fh, wide_rect, cam_340);
        let t_warm = Instant::now();
        let mv340 = det
            .detect_map_view(&frame_340, fw, fh, "region_alpha", Some(mv265.camera))
            .expect("3.40x deep zoom tracked");
        let ms_warm = t_warm.elapsed().as_secs_f64() * 1000.0;
        let (p4x, p4y) = mv340.camera.project(0.36, 0.64);
        let (e4x, e4y) = cam_340.project(0.36, 0.64);
        println!(
            "[2D-FFT + 3x3-Grid bench] 1x={ms_1x:.2}ms | 2.65x_cold={ms_cold:.2}ms | 3.40x_tracked={ms_warm:.2}ms | p4=({p4x},{p4y}) vs ({e4x},{e4y})"
        );
        assert!((p4x - e4x).abs() <= 5 && (p4y - e4y).abs() <= 5);
    }

    #[test]
    fn test_ocr_landmark_anchor_solver_triangulates_zoom_and_pan() {
        let landmarks = vec![
            MapLandmarkDef {
                label: "NORTH WATCHTOWER".into(),
                aliases: vec!["NORTH WATCHTOWER".into(), "WATCHTOWER".into()],
                nx: 0.28,
                ny: 0.24,
            },
            MapLandmarkDef {
                label: "OLD STONE MILL".into(),
                aliases: vec!["OLD STONE MILL".into(), "STONE MILL".into()],
                nx: 0.64,
                ny: 0.58,
            },
        ];
        let true_cam = MapViewCamera {
            tx: -420.0,
            ty: -310.0,
            sx: 2700.0,
            sy: 2700.0,
            score: 1.0,
        };
        let (x1, y1) = true_cam.project(0.28, 0.24);
        let (x2, y2) = true_cam.project(0.64, 0.58);
        let boxes = vec![
            OcrTextBox {
                text: "NORTH WATCHTOWER".into(),
                x: x1 - 60,
                y: y1 - 10,
                w: 120,
                h: 20,
            },
            OcrTextBox {
                text: "OLD STONE MILL".into(),
                x: x2 - 50,
                y: y2 - 10,
                w: 100,
                h: 20,
            },
        ];
        let solved = solve_camera_from_ocr_landmarks_boxes(&boxes, &landmarks, 1.0, 1080, None)
            .expect("2-landmark OCR camera solved");
        assert!((solved.sx - 2700.0).abs() <= 4.0);
        let (px, py) = solved.project(0.50, 0.45);
        let (ex, ey) = true_cam.project(0.50, 0.45);
        assert!((px - ex).abs() <= 2 && (py - ey).abs() <= 2);
    }

    #[test]
    fn test_env_diag_live_frame_if_set() {
        let Ok(frame_path) = std::env::var("PA_DIAG_LIVE_FRAME") else {
            return;
        };
        let Ok(root_dir) = std::env::var("PA_DIAG_ROOT") else {
            return;
        };
        let Ok(game_key) = std::env::var("PA_DIAG_GAME") else {
            return;
        };
        let st = pa_db::NativeStore::open_for_game(std::path::Path::new(&root_dir), &game_key, None)
            .expect("open store");
        let specs = st.declared_map_specs();
        let mut det = MapAutoDetector::new();
        det.ensure_loaded_specs(&game_key, &specs);
        let raw_bgr = std::fs::read(&frame_path).expect("read raw bgr");
        let fw = 1920usize;
        let fh = 1080usize;
        let t0 = Instant::now();
        let mv = det.detect_map_view(&raw_bgr, fw, fh, "", None);
        let ms_cold = t0.elapsed().as_secs_f64() * 1000.0;
        let mv_unwrapped = mv.expect("MUST detect real zoomed map frame!");
        let t1 = Instant::now();
        let mv_tracked = det
            .detect_map_view_tracked(
                &raw_bgr,
                fw,
                fh,
                &mv_unwrapped.map_id,
                Some(mv_unwrapped.camera),
                true,
            )
            .expect("MUST track real zoomed map frame!");
        let ms_tracked = t1.elapsed().as_secs_f64() * 1000.0;
        println!(
            "LIVE_FRAME cold={ms_cold:.2}ms tracked={ms_tracked:.2}ms -> map={} cam={:?}",
            mv_tracked.map_id, mv_tracked.camera
        );
        assert!(
            mv_unwrapped.camera.score >= 0.75,
            "expected high real-map score, got {}",
            mv_unwrapped.camera.score
        );

        // Also simulate 2.5x and 3.6x deep zoom directly on the REAL decoded reference map!
        let r0_map_id = det.refs[0].map_id.clone();
        let r0_gray1024 = det.refs[0].gray1024.clone();
        let wide_rect = ScreenRect { x: 322, y: 79, w: 1534, h: 994 };
        let mut prev_c = mv_tracked.camera;
        for &(zf, u_foc, v_foc) in &[(2.2, 0.42, 0.35), (3.1, 0.38, 0.12), (3.8, 0.75, 0.78)] {
            let s_true = 1080.0 * zf;
            let sy_true = s_true * (det.refs[0].aspect as f64);
            let true_c = MapViewCamera {
                tx: 1089.0 - u_foc * s_true,
                ty: 575.0 - v_foc * sy_true,
                sx: s_true,
                sy: sy_true,
                score: 1.0,
            };
            let sim_bgr = render_simulated_screen(&r0_gray1024, fw, fh, wide_rect, true_c);
            let tz = Instant::now();
            let det_z = det
                .detect_map_view_tracked(&sim_bgr, fw, fh, &r0_map_id, Some(prev_c), true)
                .unwrap_or_else(|| panic!("failed real-map {zf}x zoom at ({u_foc},{v_foc})"));
            let msz = tz.elapsed().as_secs_f64() * 1000.0;
            let (px, py) = det_z.camera.project(u_foc, v_foc);
            let (ex, ey) = true_c.project(u_foc, v_foc);
            println!(
                "REAL_REF {zf:.1}x zoom ({msz:.2}ms): score={:.3} pin=({px},{py}) vs ({ex},{ey})",
                det_z.camera.score
            );
            assert!(
                (px - ex).abs() <= 6 && (py - ey).abs() <= 6,
                "real-ref {zf}x err: ({px},{py}) vs ({ex},{ey})"
            );
            prev_c = det_z.camera;
        }
    }

    #[test]
    fn test_wda_none_overlay_mask_blocks_red_ping_decoy_and_keeps_player_arrow() {
        let (w, h) = (1280usize, 720usize);
        let parch = ScreenRect {
            x: 240,
            y: 40,
            w: 800,
            h: 640,
        };
        let cam = MapViewCamera {
            tx: 240.0,
            ty: 40.0,
            sx: 800.0,
            sy: 640.0,
            score: 1.0,
        };
        // Fill desaturated parchment paper
        let mut bgr = vec![0u8; w * h * 3];
        for i in 0..(w * h) {
            bgr[i * 3] = 126;
            bgr[i * 3 + 1] = 148;
            bgr[i * 3 + 2] = 164;
        }
        // Draw genuine player crimson arrow around (0.30, 0.40) -> (480, 296), size 14x14
        let (ax, ay) = (480usize, 296usize);
        for y in (ay - 7)..=(ay + 7) {
            for x in (ax - 7)..=(ax + 7) {
                let o = (y * w + x) * 3;
                bgr[o] = 40;
                bgr[o + 1] = 35;
                bgr[o + 2] = 178;
            }
        }
        // Draw a larger bright red `#FF4757` user ping decoy at (0.75, 0.70) -> (840, 488), size 18x18
        let (dx, dy) = (840usize, 488usize);
        for y in (dy - 9)..=(dy + 9) {
            for x in (dx - 9)..=(dx + 9) {
                let o = (y * w + x) * 3;
                bgr[o] = 87;
                bgr[o + 1] = 71;
                bgr[o + 2] = 255;
            }
        }
        let masks = vec![ScreenRect {
            x: (dx - 11) as i32,
            y: (dy - 11) as i32,
            w: 24,
            h: 24,
        }];
        let found = detect_crimson_player_arrow(&bgr, w, h, parch, &cam, &masks)
            .expect("must still detect genuine crimson player arrow when red user pings are masked");
        assert!(
            (found.0 - 0.30).abs() <= 0.03 && (found.1 - 0.40).abs() <= 0.03,
            "expected player arrow near (0.30, 0.40), got {:?}",
            found
        );

        // Verify large zoomed player arrow on QHD (2560x1440) and 4K (3840x2160) is NOT rejected by FHD pixel caps!
        for (rw, rh, arrow_half) in [(2560usize, 1440usize, 18usize), (3840usize, 2160usize, 24usize)] {
            let mut buf = vec![0u8; rw * rh * 3];
            for i in 0..(rw * rh) {
                buf[i * 3] = 128;
                buf[i * 3 + 1] = 148;
                buf[i * 3 + 2] = 164;
            }
            let pr = ScreenRect {
                x: (rw / 5) as i32,
                y: 60,
                w: (rw * 3 / 5) as i32,
                h: (rh - 120) as i32,
            };
            let qcam = MapViewCamera {
                tx: pr.x as f64,
                ty: pr.y as f64,
                sx: pr.w as f64,
                sy: pr.h as f64,
                score: 0.9,
            };
            let (qax, qay) = qcam.project(0.42, 0.58);
            for y in (qay as usize - arrow_half)..=(qay as usize + arrow_half) {
                for x in (qax as usize - arrow_half)..=(qax as usize + arrow_half) {
                    let o = (y * rw + x) * 3;
                    buf[o] = 40;
                    buf[o + 1] = 35;
                    buf[o + 2] = 178;
                }
            }
            let qfound = detect_crimson_player_arrow(&buf, rw, rh, pr, &qcam, &[])
                .unwrap_or_else(|| panic!("Must detect zoomed crimson arrow at {rw}x{rh}"));
            assert!(
                (qfound.0 - 0.42).abs() <= 0.03 && (qfound.1 - 0.58).abs() <= 0.03,
                "arrow mismatch at {rw}x{rh}: {:?}",
                qfound
            );
        }
    }
}
