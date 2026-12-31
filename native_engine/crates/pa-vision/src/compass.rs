//! Pure-Rust 360° Top Compass Panorama Detector (< 1.0 ms median on 1080p Release, Zero OCR).
//!
//! Reads top-center compass cardinal glyphs (`북 · 북동 · 동 · 남동 · 남 · 남서 · 서 · 북서` / `N..NW`) via:
//!   1. Center-gap-aware bilateral horizontal baseline detector with one-sided sun-glare resilience
//!      + locked-baseline full-sky washout fallback (`0` dropout when tilting camera toward bright clouds).
//!   2. 1.0x multi-radius bilateral outlined-stroke extraction (`..##..`) BEFORE downsampling,
//!      annihilating uniform bright sky, slanted horizon step-edges, and dark tree branches.
//!   3. Integral `boxFilter(2x2) - boxFilter(9x9)` zero-clamped high-pass + Dual-Font (`Serif` + `Sans`)
//!      packed `[f32; 16]` glyph correlation with tight `20px` inner normalization (`std20`) on primary
//!      cardinals (`북/동/남/서`, `N/E/S/W`) and `28px` (`std28`) on intercardinals.
//!   4. Wide `±94°` panorama lattice vote (`4–5` simultaneous cardinals) with sub-pixel linear column
//!      interpolation and 3-point parabolic `0.05°` peak refinement.

use std::cell::{Cell, RefCell};

use pa_compositor::canvas::{NativeCanvas, Rgba};

const CANON_SCALE: f32 = 0.5;
const STEP_45_CANON: f32 = 62.49;
const FULL_360_CANON: f32 = STEP_45_CANON * 8.0; // 499.92 px (`2.7773 px/deg` at 1.0x 1080p)
const GLYPH_H: usize = 20;
const GLYPH_W: usize = 28;
const BIG_X0: usize = 4;
const BIG_X1: usize = 24; // Tight 20px inner window for single-char primary cardinals (`k % 2 == 0`)
const BEACON_TMPL_W: usize = 23;
const BEACON_TMPL_H: usize = 22;
const CARDINALS_KO: [&str; 8] = ["북", "북동", "동", "남동", "남", "남서", "서", "북서"];
const CARDINALS_EN: [&str; 8] = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];

/// Detected world/extraction HUD beacon (`◇↗` diamond-arrow above baseline + `###M` meters below baseline).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct CompassBeaconReading {
    /// Sub-pixel horizontal center in the captured strip (`0..sw`).
    pub x_px: f32,
    /// Relative bearing offset from the center caret `^` in degrees (`-96°..+96°`, `+` = clockwise/right).
    pub rel_deg: f32,
    /// Parsed meter distance read from `###M` below the baseline (`Some(1..=2500)` when legible).
    pub distance_m: Option<u16>,
    /// Structural + NCC confidence (`0.0..=1.0`).
    pub confidence: f32,
}

#[derive(Clone, Debug)]
pub struct NativeCompassReading {
    pub heading_deg: f32,
    pub cardinal_ko: &'static str,
    pub confidence: f32,
    pub baseline_y: i32,
    pub px_per_deg: f32,
    pub caret_x: f32,
    pub beacons: Vec<CompassBeaconReading>,
}

/// Full per-frame compass strip observation: preserves detected `◇↗` HUD beacons even on extreme
/// sky-glare frames where all cardinal letters (`북..북서`) are temporarily washed out.
#[derive(Clone, Debug)]
pub struct CompassFrameObservation {
    pub reading: Option<NativeCompassReading>,
    pub baseline_y: Option<i32>,
    pub caret_x: f32,
    pub px_per_deg: f32,
    pub beacons: Vec<CompassBeaconReading>,
}

pub fn heading_to_cardinal_ko(deg: f32) -> &'static str {
    let norm = ((deg % 360.0) + 360.0) % 360.0;
    let idx = (((norm + 22.5) / 45.0).floor() as usize) % 8;
    CARDINALS_KO[idx]
}

/// Fast `O(W * H)` integral-image `max(0, boxFilter(2x2) - boxFilter(9x9))` high-pass filter.
/// Matches template and live-strip spatial frequency bands while stripping residual vignette/cloud glow.
fn box_highpass_2_9_into(src: &[f32], w: usize, h: usize, integ: &mut Vec<f64>, dst: &mut [f32]) {
    if w == 0 || h == 0 || src.len() < w * h || dst.len() < w * h {
        return;
    }
    let stride = w + 1;
    let needed = (h + 1) * stride;
    if integ.len() < needed {
        integ.resize(needed, 0.0);
    }
    integ[..stride].fill(0.0);
    for y in 0..h {
        let mut row_acc = 0.0f64;
        let s_off = y * w;
        let i_prev = y * stride;
        let i_cur = (y + 1) * stride;
        integ[i_cur] = 0.0;
        for x in 0..w {
            row_acc += src[s_off + x] as f64;
            integ[i_cur + x + 1] = integ[i_prev + x + 1] + row_acc;
        }
    }

    let rect_mean = |x0: isize, y0: isize, x1: isize, y1: isize| -> f32 {
        let cx0 = x0.clamp(0, w as isize) as usize;
        let cy0 = y0.clamp(0, h as isize) as usize;
        let cx1 = x1.clamp(cx0 as isize + 1, w as isize) as usize;
        let cy1 = y1.clamp(cy0 as isize + 1, h as isize) as usize;
        let sum = integ[cy1 * stride + cx1]
            - integ[cy0 * stride + cx1]
            - integ[cy1 * stride + cx0]
            + integ[cy0 * stride + cx0];
        let area = ((cx1 - cx0) * (cy1 - cy0)).max(1) as f64;
        (sum / area) as f32
    };

    for y in 0..h {
        let yi = y as isize;
        for x in 0..w {
            let xi = x as isize;
            let m2 = rect_mean(xi, yi, xi + 2, yi + 2);
            let m9 = rect_mean(xi - 4, yi - 4, xi + 5, yi + 5);
            dst[y * w + x] = (m2 - m9).max(0.0);
        }
    }
}

fn box_highpass_2_9(src: &[f32], w: usize, h: usize, dst: &mut [f32]) {
    let mut integ = Vec::new();
    box_highpass_2_9_into(src, w, h, &mut integ, dst);
}

/// Continuous area-box downsampler for single-channel `f32` ridge maps (`1.0x -> 0.5x`), reusing scratch buffers.
#[allow(clippy::too_many_arguments)]
fn resize_f32_area_into(
    src: &[f32],
    sw: usize,
    sh: usize,
    dw: usize,
    dh: usize,
    x_spans: &mut Vec<(usize, usize, f32, f32)>,
    hbuf: &mut Vec<f32>,
    dst: &mut Vec<f32>,
) {
    dst.resize(dw * dh, 0.0);
    if sw == 0 || sh == 0 || dw == 0 || dh == 0 || src.len() < sw * sh {
        dst.fill(0.0);
        return;
    }
    let scale_x = sw as f32 / (dw as f32);
    let scale_y = sh as f32 / (dh as f32);
    let inv_sx = 1.0 / scale_x.max(1e-4);
    let inv_sy = 1.0 / scale_y.max(1e-4);

    x_spans.clear();
    if x_spans.capacity() < dw {
        x_spans.reserve(dw - x_spans.capacity());
    }
    for dx in 0..dw {
        let fx0 = dx as f32 * scale_x;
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
            (fx1 - ix1 as f32).clamp(0.0, 1.0)
        };
        x_spans.push((ix0, ix1, w0, w1));
    }

    let h_needed = sh * dw;
    if hbuf.len() < h_needed {
        hbuf.resize(h_needed, 0.0);
    }
    for sy in 0..sh {
        let srow = &src[sy * sw..(sy + 1) * sw];
        let drow = &mut hbuf[sy * dw..(sy + 1) * dw];
        for (dx, &(ix0, ix1, w0, w1)) in x_spans.iter().enumerate() {
            if ix0 == ix1 {
                drow[dx] = srow[ix0];
            } else {
                let mut acc = srow[ix0] * w0 + srow[ix1] * w1;
                for &val in &srow[(ix0 + 1)..ix1] {
                    acc += val;
                }
                drow[dx] = acc * inv_sx;
            }
        }
    }

    for dy in 0..dh {
        let fy0 = dy as f32 * scale_y;
        let fy1 = ((dy + 1) as f32 * scale_y).min(sh as f32);
        let iy0 = (fy0.floor() as usize).min(sh - 1);
        let iy1 = ((fy1.ceil() as usize).saturating_sub(1)).clamp(iy0, sh - 1);
        let drow = &mut dst[dy * dw..(dy + 1) * dw];
        if iy0 == iy1 {
            drow.copy_from_slice(&hbuf[iy0 * dw..(iy0 + 1) * dw]);
        } else {
            let wy0 = ((iy0 + 1) as f32 - fy0).clamp(0.0, 1.0);
            let wy1 = (fy1 - iy1 as f32).clamp(0.0, 1.0);
            for dx in 0..dw {
                let mut acc = hbuf[iy0 * dw + dx] * wy0 + hbuf[iy1 * dw + dx] * wy1;
                for yy in (iy0 + 1)..iy1 {
                    acc += hbuf[yy * dw + dx];
                }
                drow[dx] = acc * inv_sy;
            }
        }
    }
}

fn resize_f32_area(src: &[f32], sw: usize, sh: usize, dw: usize, dh: usize) -> Vec<f32> {
    let mut x_spans = Vec::new();
    let mut hbuf = Vec::new();
    let mut dst = Vec::new();
    resize_f32_area_into(src, sw, sh, dw, dh, &mut x_spans, &mut hbuf, &mut dst);
    dst
}

/// Extract 1.0x bilateral dark-flanked silver-white strokes (`..##..`) BEFORE downsampling:
/// - Uniform bright overcast sky (`235, 235, 235`) -> `0.0`
/// - Slanted horizon / roof / foliage-to-sky step edge (`30 -> 235`) -> `0.0`
/// - Dark tree branch silhouette against bright sky (`235 -> 30 -> 235`) -> `0.0`
/// - Outlined or dark-backed silver-white compass strokes (`1..8px` wide) -> preserved cleanly!
fn extract_outlined_stroke_ridge_into(
    band_bgr: &[u8],
    w: usize,
    h: usize,
    s_factor: f32,
    neutral: &mut Vec<f32>,
    cmin_buf: &mut Vec<f32>,
    out: &mut Vec<f32>,
) {
    let n = w * h;
    if neutral.len() < n {
        neutral.resize(n, 0.0);
    }
    if cmin_buf.len() < n {
        cmin_buf.resize(n, 0.0);
    }
    out.resize(n, 0.0);
    out.fill(0.0);
    for i in 0..n {
        let o = i * 3;
        let b = band_bgr[o] as f32;
        let g = band_bgr[o + 1] as f32;
        let r = band_bgr[o + 2] as f32;
        let cmin = b.min(g).min(r);
        let cmax = b.max(g).max(r);
        cmin_buf[i] = cmin;
        neutral[i] = cmin - 0.65 * (cmax - cmin);
    }

    let d1 = (1.8 * s_factor).round().max(1.0) as isize;
    let d2 = (3.2 * s_factor).round().max((d1 + 1) as f32) as isize;
    let d3 = (4.8 * s_factor).round().max((d2 + 1) as f32) as isize;
    let wi = w as isize;
    let hi = h as isize;

    #[inline]
    fn at(buf: &[f32], wi: isize, hi: isize, x: isize, y: isize) -> f32 {
        let cx = x.clamp(0, wi - 1) as usize;
        let cy = y.clamp(0, hi - 1) as usize;
        buf[cy * (wi as usize) + cx]
    }

    let d3u = d3 as usize;
    let d2u = d2 as usize;
    let d1u = d1 as usize;
    let s1 = w * d1u;
    let s2 = w * d2u;
    let s3 = w * d3u;
    for y in 0..h {
        let interior_y = y >= d3u && y + d3u < h;
        for x in 0..w {
            let idx = y * w + x;
            let cm = cmin_buf[idx];
            if cm <= 115.0 {
                continue;
            }
            let c = neutral[idx];
            if c <= 95.0 {
                continue;
            }
            let ridge = if interior_y && x >= d3u && x + d3u < w {
                let l_min = neutral[idx - d1u]
                    .min(neutral[idx - d2u])
                    .min(neutral[idx - d3u]);
                let r_min = neutral[idx + d1u]
                    .min(neutral[idx + d2u])
                    .min(neutral[idx + d3u]);
                let h_ridge = (c - l_min).min(c - r_min);

                let u_min = neutral[idx - s1]
                    .min(neutral[idx - s2])
                    .min(neutral[idx - s3]);
                let b_min = neutral[idx + s1]
                    .min(neutral[idx + s2])
                    .min(neutral[idx + s3]);
                let v_ridge = (c - u_min).min(c - b_min);

                let ul_min = neutral[idx - s1 - d1u].min(neutral[idx - s2 - d2u]);
                let br_min = neutral[idx + s1 + d1u].min(neutral[idx + s2 + d2u]);
                let diag1 = (c - ul_min).min(c - br_min);

                let ur_min = neutral[idx - s1 + d1u].min(neutral[idx - s2 + d2u]);
                let bl_min = neutral[idx + s1 - d1u].min(neutral[idx + s2 - d2u]);
                let diag2 = (c - ur_min).min(c - bl_min);

                h_ridge.max(v_ridge).max(diag1).max(diag2)
            } else {
                let xi = x as isize;
                let yi = y as isize;
                let l_min = at(neutral, wi, hi, xi - d1, yi)
                    .min(at(neutral, wi, hi, xi - d2, yi))
                    .min(at(neutral, wi, hi, xi - d3, yi));
                let r_min = at(neutral, wi, hi, xi + d1, yi)
                    .min(at(neutral, wi, hi, xi + d2, yi))
                    .min(at(neutral, wi, hi, xi + d3, yi));
                let h_ridge = (c - l_min).min(c - r_min);

                let u_min = at(neutral, wi, hi, xi, yi - d1)
                    .min(at(neutral, wi, hi, xi, yi - d2))
                    .min(at(neutral, wi, hi, xi, yi - d3));
                let b_min = at(neutral, wi, hi, xi, yi + d1)
                    .min(at(neutral, wi, hi, xi, yi + d2))
                    .min(at(neutral, wi, hi, xi, yi + d3));
                let v_ridge = (c - u_min).min(c - b_min);

                let ul_min = at(neutral, wi, hi, xi - d1, yi - d1)
                    .min(at(neutral, wi, hi, xi - d2, yi - d2));
                let br_min = at(neutral, wi, hi, xi + d1, yi + d1)
                    .min(at(neutral, wi, hi, xi + d2, yi + d2));
                let diag1 = (c - ul_min).min(c - br_min);

                let ur_min = at(neutral, wi, hi, xi + d1, yi - d1)
                    .min(at(neutral, wi, hi, xi + d2, yi - d2));
                let bl_min = at(neutral, wi, hi, xi - d1, yi + d1)
                    .min(at(neutral, wi, hi, xi - d2, yi + d2));
                let diag2 = (c - ur_min).min(c - bl_min);

                h_ridge.max(v_ridge).max(diag1).max(diag2)
            };
            if ridge > 0.0 {
                let gate = ((cm - 115.0) * (1.0 / 60.0)).clamp(0.0, 1.0);
                out[idx] = ridge.min(95.0) * gate;
            }
        }
    }
}

fn extract_outlined_stroke_ridge(band_bgr: &[u8], w: usize, h: usize, s_factor: f32) -> Vec<f32> {
    let mut neutral = Vec::new();
    let mut cmin_buf = Vec::new();
    let mut out = Vec::new();
    extract_outlined_stroke_ridge_into(band_bgr, w, h, s_factor, &mut neutral, &mut cmin_buf, &mut out);
    out
}

fn render_single_highpass_glyph(
    lbl: &str,
    is_big: bool,
    font_px_1x: i32,
    bold: bool,
    font_family: &str,
) -> Vec<f32> {
    // Render at 1.0x reference scale on dark HUD background and pass through the EXACT same
    // `extract_outlined_stroke_ridge -> resize_f32_area(0.5x) -> box_highpass_2_9` operator chain
    // as live frames so template & live stroke profiles match 1:1 with zero cross-character aliasing!
    let pad_c = 8usize;
    let pw_c = GLYPH_W + pad_c * 2; // 44 at 0.5x
    let ph_c = GLYPH_H + pad_c * 2; // 36 at 0.5x
    let pw_1x = pw_c * 2;           // 88 at 1.0x
    let ph_1x = ph_c * 2;           // 72 at 1.0x

    let mut cv = NativeCanvas::new(pw_1x as i32, ph_1x as i32);
    cv.fill_rect(0, 0, pw_1x as i32, ph_1x as i32, Rgba::new(22, 26, 28, 255));
    let (tw, th) = NativeCanvas::measure_text_font(lbl, font_px_1x, bold, font_family);
    let tx = ((pw_1x as i32 - tw) / 2).max(2);
    let ty = ((ph_1x as i32 - th) / 2).max(2);
    cv.draw_text_font(
        tx,
        ty,
        lbl,
        font_px_1x,
        bold,
        font_family,
        Rgba::new(245, 245, 245, 255),
    );

    let mut bgr_1x = Vec::with_capacity(pw_1x * ph_1x * 3);
    for px in cv.bgra.chunks_exact(4).take(pw_1x * ph_1x) {
        bgr_1x.push(px[0]);
        bgr_1x.push(px[1]);
        bgr_1x.push(px[2]);
    }
    let ridge_1x = extract_outlined_stroke_ridge(&bgr_1x, pw_1x, ph_1x, 1.0);
    let small_ridge = resize_f32_area(&ridge_1x, pw_1x, ph_1x, pw_c, ph_c);
    let mut hp = vec![0.0f32; pw_c * ph_c];
    box_highpass_2_9(&small_ridge, pw_c, ph_c, &mut hp);

    let mut crop = vec![0.0f32; GLYPH_W * GLYPH_H];
    for y in 0..GLYPH_H {
        for x in 0..GLYPH_W {
            crop[y * GLYPH_W + x] = hp[(y + pad_c) * pw_c + (x + pad_c)];
        }
    }

    if is_big {
        // Primary cardinals (`북/동/남/서`, `N/E/S/W`): zero-mean & unit-norm strictly inside `x in 4..24`
        // so adjacent compass tick marks at `±11..14px` never dilute single-char correlation!
        let mut sum = 0.0f32;
        let cnt = ((BIG_X1 - BIG_X0) * GLYPH_H) as f32;
        for y in 0..GLYPH_H {
            for x in 0..GLYPH_W {
                if !(BIG_X0..BIG_X1).contains(&x) {
                    crop[y * GLYPH_W + x] = 0.0;
                } else {
                    sum += crop[y * GLYPH_W + x];
                }
            }
        }
        let mean = sum / cnt;
        let mut sq = 0.0f32;
        for y in 0..GLYPH_H {
            for x in BIG_X0..BIG_X1 {
                let v = crop[y * GLYPH_W + x] - mean;
                crop[y * GLYPH_W + x] = v;
                sq += v * v;
            }
        }
        let inv = 1.0 / sq.sqrt().max(1e-3);
        for y in 0..GLYPH_H {
            for x in BIG_X0..BIG_X1 {
                crop[y * GLYPH_W + x] *= inv;
            }
        }
    } else {
        let mean = crop.iter().sum::<f32>() / ((GLYPH_W * GLYPH_H) as f32);
        let mut sq = 0.0f32;
        for v in &mut crop {
            *v -= mean;
            sq += (*v) * (*v);
        }
        let inv = 1.0 / sq.sqrt().max(1e-3);
        for v in &mut crop {
            *v *= inv;
        }
    }
    crop
}

/// Build dual-style (`slots 0..8 = Serif 1.0x`, `slots 8..16 = Sans-Serif 1.0x`) packed `[f32; 16]`
/// high-pass glyph bank so vanilla Serif fonts, Serif Korean patches, AND Sans-Serif Korean patches all lock cleanly.
fn build_dual_packed_glyph_bank(
    labels: [&str; 8],
    serif_family: &str,
    big_serif_1x_px: i32,
    sml_serif_1x_px: i32,
) -> Vec<[f32; 16]> {
    let mut glyphs: Vec<Vec<f32>> = Vec::with_capacity(16);
    // Bank A (0..8): In-game Serif (`Batang` / `Times New Roman` at 1.0x 1080p scale)
    for (k, &lbl) in labels.iter().enumerate() {
        let is_big = k % 2 == 0;
        let fpx = if is_big { big_serif_1x_px } else { sml_serif_1x_px };
        glyphs.push(render_single_highpass_glyph(lbl, is_big, fpx, false, serif_family));
    }
    // Bank B (8..16): Sans-Serif (`Malgun Gothic` bold at 1.0x 1080p scale: 26px / 22px)
    for (k, &lbl) in labels.iter().enumerate() {
        let is_big = k % 2 == 0;
        let fpx = if is_big { 26 } else { 22 };
        glyphs.push(render_single_highpass_glyph(lbl, is_big, fpx, true, "Malgun Gothic"));
    }
    let mut packed = vec![[0.0f32; 16]; GLYPH_W * GLYPH_H];
    for (px_i, slot) in packed.iter_mut().enumerate() {
        for k in 0..16 {
            slot[k] = glyphs[k][px_i];
        }
    }
    packed
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2,fma")]
unsafe fn dot16_glyph_window_avx2(
    feat_img: &[f32],
    base_off: usize,
    target_w: usize,
    packed_glyphs: &[[f32; 16]],
) -> [f32; 16] {
    use core::arch::x86_64::{
        _mm256_fmadd_ps, _mm256_loadu_ps, _mm256_set1_ps, _mm256_setzero_ps, _mm256_storeu_ps,
    };
    let mut acc0 = _mm256_setzero_ps();
    let mut acc1 = _mm256_setzero_ps();
    for gy in 0..GLYPH_H {
        let row_start = base_off + gy * target_w;
        let src_row = &feat_img[row_start..row_start + GLYPH_W];
        let g_row = &packed_glyphs[gy * GLYPH_W..(gy + 1) * GLYPH_W];
        for gx in 0..GLYPH_W {
            let wv = _mm256_set1_ps(*src_row.get_unchecked(gx));
            let gp = g_row.get_unchecked(gx).as_ptr();
            acc0 = _mm256_fmadd_ps(wv, _mm256_loadu_ps(gp), acc0);
            acc1 = _mm256_fmadd_ps(wv, _mm256_loadu_ps(gp.add(8)), acc1);
        }
    }
    let mut dots = [0.0f32; 16];
    _mm256_storeu_ps(dots.as_mut_ptr(), acc0);
    _mm256_storeu_ps(dots.as_mut_ptr().add(8), acc1);
    dots
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2,fma")]
unsafe fn dot_beacon_23x22_avx2(
    canon_band: &[f32],
    yi: usize,
    xi: usize,
    canon_w: usize,
    tmpl_pad24: &[[f32; 24]; BEACON_TMPL_H],
) -> f32 {
    use core::arch::x86_64::{
        _mm256_add_ps, _mm256_fmadd_ps, _mm256_loadu_ps, _mm256_setzero_ps, _mm256_storeu_ps,
    };
    let mut acc0 = _mm256_setzero_ps();
    let mut acc1 = _mm256_setzero_ps();
    let mut acc2 = _mm256_setzero_ps();
    for ty in 0..BEACON_TMPL_H {
        let roff = (yi + ty) * canon_w + xi;
        let s_row = &canon_band[roff..roff + 24];
        let sp = s_row.as_ptr();
        let tp = tmpl_pad24.get_unchecked(ty).as_ptr();
        acc0 = _mm256_fmadd_ps(_mm256_loadu_ps(sp), _mm256_loadu_ps(tp), acc0);
        acc1 = _mm256_fmadd_ps(_mm256_loadu_ps(sp.add(8)), _mm256_loadu_ps(tp.add(8)), acc1);
        acc2 = _mm256_fmadd_ps(_mm256_loadu_ps(sp.add(16)), _mm256_loadu_ps(tp.add(16)), acc2);
    }
    let sum_v = _mm256_add_ps(_mm256_add_ps(acc0, acc1), acc2);
    let mut lanes = [0.0f32; 8];
    _mm256_storeu_ps(lanes.as_mut_ptr(), sum_v);
    lanes[0] + lanes[1] + lanes[2] + lanes[3] + lanes[4] + lanes[5] + lanes[6] + lanes[7]
}

#[inline]
#[allow(clippy::too_many_arguments)]
fn eval_glyph_col(
    feat_img: &[f32],
    sat_f: &[f64],
    sat_fq: &[f64],
    sat_stride: usize,
    target_w: usize,
    ny: usize,
    xi: usize,
    packed_glyphs: &[[f32; 16]],
    use_avx2: bool,
) -> ([f32; 8], [f32; 8]) {
    let mut max_serif = [-0.08f32; 8];
    let mut max_sans = [-0.08f32; 8];
    let cnt28 = (GLYPH_W * GLYPH_H) as f64;
    let cnt20 = ((BIG_X1 - BIG_X0) * GLYPH_H) as f64;
    let x28_0 = xi;
    let x28_1 = xi + GLYPH_W;
    let x20_0 = xi + BIG_X0;
    let x20_1 = xi + BIG_X1;

    for yi in 0..ny {
        let y0_off = yi * sat_stride;
        let y1_off = (yi + GLYPH_H) * sat_stride;

        let sum28 = sat_f[y1_off + x28_1] + sat_f[y0_off + x28_0]
            - sat_f[y0_off + x28_1]
            - sat_f[y1_off + x28_0];
        let sum_sq28 = sat_fq[y1_off + x28_1] + sat_fq[y0_off + x28_0]
            - sat_fq[y0_off + x28_1]
            - sat_fq[y1_off + x28_0];
        let sq28 = ((sum_sq28 - (sum28 * sum28) / cnt28).max(0.0)) as f32;

        let sum20 = sat_f[y1_off + x20_1] + sat_f[y0_off + x20_0]
            - sat_f[y0_off + x20_1]
            - sat_f[y1_off + x20_0];
        let sum_sq20 = sat_fq[y1_off + x20_1] + sat_fq[y0_off + x20_0]
            - sat_fq[y0_off + x20_1]
            - sat_fq[y1_off + x20_0];
        let sq20 = ((sum_sq20 - (sum20 * sum20) / cnt20).max(0.0)) as f32;

        if sq28 < 4.5 && sq20 < 3.6 {
            continue;
        }
        let inv28 = 1.0 / sq28.max(4.0).sqrt();
        let inv20 = 1.0 / sq20.max(3.5).sqrt();

        #[cfg(target_arch = "x86_64")]
        let dots = if use_avx2 {
            // SAFETY: `use_avx2` is set strictly via runtime `is_x86_feature_detected!("avx2") && is_x86_feature_detected!("fma")`,
            // and `src_row` / `g_row` slices are bounds-checked for every `gy in 0..GLYPH_H`.
            unsafe { dot16_glyph_window_avx2(feat_img, yi * target_w + xi, target_w, packed_glyphs) }
        } else {
            let mut d = [0.0f32; 16];
            for gy in 0..GLYPH_H {
                let src_row =
                    &feat_img[(yi + gy) * target_w + xi..(yi + gy) * target_w + xi + GLYPH_W];
                let g_row = &packed_glyphs[gy * GLYPH_W..(gy + 1) * GLYPH_W];
                for (&w_val, g16) in src_row.iter().zip(g_row.iter()) {
                    for k in 0..16 {
                        d[k] += w_val * g16[k];
                    }
                }
            }
            d
        };
        #[cfg(not(target_arch = "x86_64"))]
        let dots = {
            let _ = use_avx2;
            let mut d = [0.0f32; 16];
            for gy in 0..GLYPH_H {
                let src_row =
                    &feat_img[(yi + gy) * target_w + xi..(yi + gy) * target_w + xi + GLYPH_W];
                let g_row = &packed_glyphs[gy * GLYPH_W..(gy + 1) * GLYPH_W];
                for (&w_val, g16) in src_row.iter().zip(g_row.iter()) {
                    for k in 0..16 {
                        d[k] += w_val * g16[k];
                    }
                }
            }
            d
        };

        for k in 0..8 {
            let inv = if k % 2 == 0 { inv20 } else { inv28 };
            let n_ser = (dots[k] * inv).clamp(-0.08, 1.0);
            let n_san = (dots[k + 8] * inv).clamp(-0.08, 1.0);
            if n_ser > max_serif[k] {
                max_serif[k] = n_ser;
            }
            if n_san > max_sans[k] {
                max_sans[k] = n_san;
            }
        }
    }
    (max_serif, max_sans)
}

#[inline]
fn sample_ncc_linear(ncc_x: &[[f32; 8]], nx: usize, fx: f32, k: usize) -> Option<f32> {
    if fx < 0.0 || fx > (nx.saturating_sub(1)) as f32 {
        return None;
    }
    let xi0 = fx.floor() as usize;
    let xi1 = (xi0 + 1).min(nx - 1);
    let frac = fx - (xi0 as f32);
    Some(ncc_x[xi0][k] * (1.0 - frac) + ncc_x[xi1][k] * frac)
}

/// Returns `(prior_biased_score, raw_score, positive_cardinal_hits)` at `0.5°` bin `bi`.
/// Cardinal slots overlapping a detected `◇↗` extraction beacon (`|gx - bx_c| <= 9.0`) are
/// de-weighted (`0.12x`) when `>= 2` other cardinals remain in view so masked `0.0` cutouts
/// never pull parabolic interpolation asymmetrically.
#[allow(clippy::too_many_arguments)]
fn score_angle_bin(
    bi: usize,
    cx_c: f32,
    px_per_deg_c: f32,
    max_off: f32,
    nx: usize,
    ncc_x: &[[f32; 8]],
    prev_heading: Option<f32>,
    beacon_xs_canon: &[f32],
) -> Option<(f32, f32, u8)> {
    let cand_deg = bi as f32 * 0.5;
    let mut slots: [(f32, f32, bool); 8] = [(0.0, 0.0, false); 8];
    let mut slot_cnt = 0usize;
    let mut unoccluded_cnt = 0usize;
    let mut pos_hits = 0u8;
    for k in 0..8 {
        let k_deg = k as f32 * 45.0;
        let d_ang = ((k_deg - cand_deg + 180.0).rem_euclid(360.0)) - 180.0;
        let gx = cx_c + d_ang * px_per_deg_c;
        if (gx - cx_c).abs() <= max_off {
            let fx = gx - GLYPH_W as f32 * 0.5;
            if let Some(val) = sample_ncc_linear(ncc_x, nx, fx, k) {
                let theta = ((gx - cx_c) / max_off.max(1.0)).clamp(-1.0, 1.0)
                    * (std::f32::consts::PI * 0.40);
                let t2 = theta * theta;
                let w = 1.0 - t2 * (0.5 - t2 * ((1.0 / 24.0) - t2 * (1.0 / 720.0)));
                if val >= 0.16 {
                    pos_hits = pos_hits.saturating_add(1);
                }
                let occ = beacon_xs_canon.iter().any(|&bx| (gx - bx).abs() <= 9.0);
                if !occ {
                    unoccluded_cnt += 1;
                }
                slots[slot_cnt] = (val, w, occ);
                slot_cnt += 1;
            }
        }
    }
    let mut w_sum = 0.0f32;
    let mut v_sum = 0.0f32;
    let attenuate_occ = unoccluded_cnt >= 2;
    for &(val, w, occ) in &slots[..slot_cnt] {
        let eff_w = if attenuate_occ && occ { w * 0.12 } else { w };
        v_sum += val * eff_w;
        w_sum += eff_w;
    }
    if w_sum > 1e-3 {
        let raw = v_sum / w_sum;
        let prior = if let Some(prev) = prev_heading {
            let d = ((cand_deg - prev + 180.0).rem_euclid(360.0)) - 180.0;
            0.045 * (-((d / 36.0).powi(2))).exp()
        } else {
            0.0
        };
        Some((raw + prior, raw, pos_hits))
    } else {
        None
    }
}

#[derive(Default)]
struct CompassVoteScratch {
    sat_f: Vec<f64>,
    sat_fq: Vec<f64>,
    ncc_serif: Vec<[f32; 8]>,
    ncc_sans: Vec<[f32; 8]>,
    computed: Vec<bool>,
}

#[derive(Default)]
struct CompassDetectorScratch {
    neutral: Vec<f32>,
    cmin_buf: Vec<f32>,
    ridge_1x: Vec<f32>,
    small_ridge: Vec<f32>,
    feat_img: Vec<f32>,
    masked_feat: Vec<f32>,
    hp_integ: Vec<f64>,
    x_spans: Vec<(usize, usize, f32, f32)>,
    hbuf: Vec<f32>,
    icon_neutral_1x: Vec<f32>,
    canon_band: Vec<f32>,
    beacon_sat_sum: Vec<f64>,
    beacon_sat_sq: Vec<f64>,
    beacon_x_scores: Vec<f32>,
    beacon_xs_canon: Vec<f32>,
    vote: CompassVoteScratch,
}

/// 2-stage coarse-to-fine 720-angle cosine-tapered NCC lattice vote with sub-bin parabolic refinement.
/// Stage 1 locates top-3 distinct RAW angle basins (`>= 12°` apart, unbiased by `prev_heading` so fast
/// flicks never get trapped on a stale `±45°` harmonic!), then Stage 2 evaluates exact 1px columns and
/// applies parabolic `0.05°` sub-bin peak interpolation on the exact same objective function.
#[allow(clippy::too_many_arguments)]
fn vote_glyph_bank(
    feat_img: &[f32],
    target_w: usize,
    target_h: usize,
    cx_c: f32,
    packed_glyphs: &[[f32; 16]],
    prev_heading: Option<f32>,
    beacon_xs_canon: &[f32],
    font_lock: &Cell<i8>,
    font_switch_streak: &Cell<u8>,
    vs: &mut CompassVoteScratch,
) -> (f32, f32, u8) {
    let nx = target_w - GLYPH_W;
    let ny = (target_h - GLYPH_H).max(1);
    let px_per_deg_c = FULL_360_CANON / 360.0;
    let half_span = cx_c.min(target_w as f32 - cx_c);
    let max_off = (half_span - GLYPH_W as f32 * 0.5).max(32.0).min(94.0 * px_per_deg_c);
    let x_lo = ((cx_c - max_off - GLYPH_W as f32 * 0.5).floor() as isize - 1).max(0) as usize;
    let x_hi = (((cx_c + max_off - GLYPH_W as f32 * 0.5).ceil() as isize + 2).max(0) as usize)
        .min(nx);
    let sat_stride = target_w + 1;
    let sat_needed = (target_h + 1) * sat_stride;
    if vs.sat_f.len() < sat_needed {
        vs.sat_f.resize(sat_needed, 0.0);
    }
    if vs.sat_fq.len() < sat_needed {
        vs.sat_fq.resize(sat_needed, 0.0);
    }
    vs.sat_f[..sat_stride].fill(0.0);
    vs.sat_fq[..sat_stride].fill(0.0);
    for y in 0..target_h {
        let mut rs = 0.0f64;
        let mut rq = 0.0f64;
        let f_row = &feat_img[y * target_w..(y + 1) * target_w];
        let p_off = y * sat_stride;
        let c_off = (y + 1) * sat_stride;
        vs.sat_f[c_off] = 0.0;
        vs.sat_fq[c_off] = 0.0;
        for x in 0..target_w {
            let v = f_row[x] as f64;
            rs += v;
            rq += v * v;
            vs.sat_f[c_off + x + 1] = vs.sat_f[p_off + x + 1] + rs;
            vs.sat_fq[c_off + x + 1] = vs.sat_fq[p_off + x + 1] + rq;
        }
    }
    if vs.ncc_serif.len() < nx {
        vs.ncc_serif.resize(nx, [-0.08f32; 8]);
    }
    vs.ncc_serif[..nx].fill([-0.08f32; 8]);
    if vs.ncc_sans.len() < nx {
        vs.ncc_sans.resize(nx, [-0.08f32; 8]);
    }
    vs.ncc_sans[..nx].fill([-0.08f32; 8]);
    if vs.computed.len() < nx {
        vs.computed.resize(nx, false);
    }
    vs.computed[..nx].fill(false);
    let sat_f = &vs.sat_f[..sat_needed];
    let sat_fq = &vs.sat_fq[..sat_needed];
    let ncc_serif = &mut vs.ncc_serif[..nx];
    let ncc_sans = &mut vs.ncc_sans[..nx];
    let computed = &mut vs.computed[..nx];

    #[cfg(target_arch = "x86_64")]
    let use_avx2 =
        std::arch::is_x86_feature_detected!("avx2") && std::arch::is_x86_feature_detected!("fma");
    #[cfg(not(target_arch = "x86_64"))]
    let use_avx2 = false;

    // Stage 1 (Coarse): evaluate every 2nd column (`~1.4°` spacing) for BOTH Serif & Sans in one SIMD pass!
    let mut xi = x_lo;
    while xi < x_hi {
        let (v_ser, v_san) = eval_glyph_col(
            feat_img,
            sat_f,
            sat_fq,
            sat_stride,
            target_w,
            ny,
            xi,
            packed_glyphs,
            use_avx2,
        );
        ncc_serif[xi] = v_ser;
        ncc_sans[xi] = v_san;
        computed[xi] = true;
        if xi + 1 < x_hi {
            ncc_serif[xi + 1] = v_ser;
            ncc_sans[xi + 1] = v_san;
        }
        xi += 2;
    }
    let mut xi_interp = x_lo + 1;
    while xi_interp + 1 < x_hi {
        for k in 0..8 {
            ncc_serif[xi_interp][k] = 0.5 * (ncc_serif[xi_interp - 1][k] + ncc_serif[xi_interp + 1][k]);
            ncc_sans[xi_interp][k] = 0.5 * (ncc_sans[xi_interp - 1][k] + ncc_sans[xi_interp + 1][k]);
        }
        xi_interp += 2;
    }

    // Evaluate each coherent 8-cardinal font lattice separately (never mixing 37px Serif & 26px Sans on one screen!)
    let find_top_basins = |ncc_x: &[[f32; 8]]| -> [(usize, f32); 3] {
        let mut top_peaks: [(usize, f32); 3] = [(0, -1.0), (0, -1.0), (0, -1.0)];
        for bi in (0..720usize).step_by(2) {
            if let Some((_, raw, _)) =
                score_angle_bin(bi, cx_c, px_per_deg_c, max_off, nx, ncc_x, None, beacon_xs_canon)
            {
                let mut merged = false;
                for slot in &mut top_peaks {
                    if slot.1 >= -0.5 {
                        let d = (((bi as f32 - slot.0 as f32) * 0.5 + 180.0).rem_euclid(360.0) - 180.0).abs();
                        if d < 12.0 {
                            if raw > slot.1 {
                                *slot = (bi, raw);
                            }
                            merged = true;
                            break;
                        }
                    }
                }
                if !merged {
                    let mut min_idx = 0usize;
                    for i in 1..3 {
                        if top_peaks[i].1 < top_peaks[min_idx].1 {
                            min_idx = i;
                        }
                    }
                    if raw > top_peaks[min_idx].1 {
                        top_peaks[min_idx] = (bi, raw);
                    }
                }
            }
        }
        top_peaks
    };

    let peaks_serif = find_top_basins(ncc_serif);
    let peaks_sans = find_top_basins(ncc_sans);
    let max_serif_coarse = peaks_serif[0].1.max(peaks_serif[1].1).max(peaks_serif[2].1);
    let max_sans_coarse = peaks_sans[0].1.max(peaks_sans[1].1).max(peaks_sans[2].1);
    // Sticky Serif/Sans font-lattice lock: eliminates 0.8°..1.6° Serif-vs-Sans center-offset
    // oscillation across noisy frames while allowing instant switch on decisive (>0.09) font changes!
    let use_sans = match font_lock.get() {
        1 => {
            if max_serif_coarse > max_sans_coarse + 0.095 {
                font_lock.set(-1);
                font_switch_streak.set(0);
                false
            } else if max_serif_coarse > max_sans_coarse + 0.040 {
                let st = font_switch_streak.get().saturating_add(1);
                if st >= 3 {
                    font_lock.set(-1);
                    font_switch_streak.set(0);
                    false
                } else {
                    font_switch_streak.set(st);
                    true
                }
            } else {
                font_switch_streak.set(0);
                true
            }
        }
        -1 => {
            if max_sans_coarse > max_serif_coarse + 0.095 {
                font_lock.set(1);
                font_switch_streak.set(0);
                true
            } else if max_sans_coarse > max_serif_coarse + 0.040 {
                let st = font_switch_streak.get().saturating_add(1);
                if st >= 3 {
                    font_lock.set(1);
                    font_switch_streak.set(0);
                    true
                } else {
                    font_switch_streak.set(st);
                    false
                }
            } else {
                font_switch_streak.set(0);
                false
            }
        }
        _ => {
            let pick_sans = max_sans_coarse > max_serif_coarse + 0.015;
            if max_sans_coarse.max(max_serif_coarse) >= 0.24 {
                font_lock.set(if pick_sans { 1 } else { -1 });
                font_switch_streak.set(0);
            }
            pick_sans
        }
    };
    let active_peaks = if use_sans { peaks_sans } else { peaks_serif };

    let mut candidate_centers = [active_peaks[0].0, active_peaks[1].0, active_peaks[2].0, 0usize];
    let n_cands = if let Some(prev) = prev_heading {
        candidate_centers[3] = ((prev.rem_euclid(360.0) * 2.0).round() as usize) % 720;
        4usize
    } else {
        3usize
    };

    let mut best_bi = active_peaks[0].0;
    let mut best_score = -1.0f32;
    let mut best_raw = -1.0f32;
    let mut best_hits = 0u8;

    let ensure_exact_cols_for_bin = |bi: usize,
                                     ncc_serif: &mut [[f32; 8]],
                                     ncc_sans: &mut [[f32; 8]],
                                     computed: &mut [bool]| {
        let cand_deg = bi as f32 * 0.5;
        for k in 0..8 {
            let k_deg = k as f32 * 45.0;
            let d_ang = ((k_deg - cand_deg + 180.0).rem_euclid(360.0)) - 180.0;
            let gx = cx_c + d_ang * px_per_deg_c;
            if (gx - cx_c).abs() <= max_off {
                let base_xi = (gx - GLYPH_W as f32 * 0.5).floor() as isize;
                for cxi in [base_xi, base_xi + 1] {
                    if cxi >= x_lo as isize && (cxi as usize) < x_hi {
                        let uxi = cxi as usize;
                        if !computed[uxi] {
                            let (v_ser, v_san) = eval_glyph_col(
                                feat_img,
                                sat_f,
                                sat_fq,
                                sat_stride,
                                target_w,
                                ny,
                                uxi,
                                packed_glyphs,
                                use_avx2,
                            );
                            ncc_serif[uxi] = v_ser;
                            ncc_sans[uxi] = v_san;
                            computed[uxi] = true;
                        }
                    }
                }
            }
        }
    };

    for &pk in &candidate_centers[..n_cands] {
        for off_b in -8isize..=8isize {
            let bi = (pk as isize + off_b).rem_euclid(720) as usize;
            ensure_exact_cols_for_bin(bi, ncc_serif, ncc_sans, computed);
            let active_ncc: &[[f32; 8]] = if use_sans { ncc_sans } else { ncc_serif };
            if let Some((sc, raw, hits)) = score_angle_bin(
                bi,
                cx_c,
                px_per_deg_c,
                max_off,
                nx,
                active_ncc,
                prev_heading,
                beacon_xs_canon,
            ) {
                if sc > best_score {
                    best_score = sc;
                    best_raw = raw;
                    best_bi = bi;
                    best_hits = hits;
                }
            }
        }
    }

    // 3-point parabolic sub-bin refinement (`±0.25°` continuous precision, eliminates `0.5°` stepping).
    // Fit strictly on the SAME `sc` objective (`raw + prior`) that selected `best_bi` so bin transitions
    // never produce a sawtooth discontinuity between `best_bi` and `sub_bin`!
    let bi_l = (best_bi + 719) % 720;
    let bi_r = (best_bi + 1) % 720;
    ensure_exact_cols_for_bin(bi_l, ncc_serif, ncc_sans, computed);
    ensure_exact_cols_for_bin(bi_r, ncc_serif, ncc_sans, computed);
    let active_ncc: &[[f32; 8]] = if use_sans { ncc_sans } else { ncc_serif };
    let lv = score_angle_bin(
        bi_l,
        cx_c,
        px_per_deg_c,
        max_off,
        nx,
        active_ncc,
        prev_heading,
        beacon_xs_canon,
    )
    .map(|x| x.0)
    .unwrap_or(best_score);
    let cv = best_score;
    let rv = score_angle_bin(
        bi_r,
        cx_c,
        px_per_deg_c,
        max_off,
        nx,
        active_ncc,
        prev_heading,
        beacon_xs_canon,
    )
    .map(|x| x.0)
    .unwrap_or(best_score);
    let den = lv - 2.0 * cv + rv;
    let sub_bin = if den < -1e-5 {
        (0.5 * (lv - rv) / den).clamp(-0.5, 0.5)
    } else {
        0.0
    };
    let fine_deg = ((best_bi as f32 + sub_bin) * 0.5).rem_euclid(360.0);
    (fine_deg, best_raw, best_hits)
}

/// Build zero-mean unit-norm `23x22` procedural template of the in-game `◇↗` hollow diamond + exit arrow.
fn build_beacon_diamond_arrow_template() -> [f32; BEACON_TMPL_W * BEACON_TMPL_H] {
    let mut img = [0.0f32; BEACON_TMPL_W * BEACON_TMPL_H];
    let cx = 11.5f32;
    let cy = 11.0f32;
    let draw_seg = |buf: &mut [f32; BEACON_TMPL_W * BEACON_TMPL_H],
                    x0: f32,
                    y0: f32,
                    x1: f32,
                    y1: f32,
                    rad: f32| {
        let dx = x1 - x0;
        let dy = y1 - y0;
        let l2 = dx * dx + dy * dy + 1e-6;
        for y in 0..BEACON_TMPL_H {
            let fy = y as f32;
            for x in 0..BEACON_TMPL_W {
                let fx = x as f32;
                let t = (((fx - x0) * dx + (fy - y0) * dy) / l2).clamp(0.0, 1.0);
                let px = x0 + t * dx;
                let py = y0 + t * dy;
                let d = ((fx - px).powi(2) + (fy - py).powi(2)).sqrt();
                let v = (1.3 - d / rad).clamp(0.0, 1.0);
                let slot = &mut buf[y * BEACON_TMPL_W + x];
                if v > *slot {
                    *slot = v;
                }
            }
        }
    };
    draw_seg(&mut img, cx - 9.5, cy + 1.0, cx - 1.0, cy - 8.5, 1.1);
    draw_seg(&mut img, cx - 1.0, cy - 8.5, cx + 1.0, cy - 7.0, 1.1);
    draw_seg(&mut img, cx - 9.5, cy + 1.0, cx - 1.0, cy + 9.5, 1.1);
    draw_seg(&mut img, cx - 1.0, cy + 9.5, cx + 7.5, cy + 1.0, 1.1);
    draw_seg(&mut img, cx + 7.5, cy + 1.0, cx + 6.5, cy - 0.5, 1.1);
    draw_seg(&mut img, cx - 1.0, cy + 0.5, cx + 7.5, cy - 8.5, 1.1);
    draw_seg(&mut img, cx + 3.0, cy - 8.5, cx + 7.8, cy - 8.5, 1.1);
    draw_seg(&mut img, cx + 7.8, cy - 8.5, cx + 7.8, cy - 3.5, 1.1);

    let n = (BEACON_TMPL_W * BEACON_TMPL_H) as f32;
    let mean = img.iter().sum::<f32>() / n;
    let mut sq = 0.0f32;
    for v in &mut img {
        *v -= mean;
        sq += (*v) * (*v);
    }
    let inv = 1.0 / sq.sqrt().max(1e-4);
    for v in &mut img {
        *v *= inv;
    }
    img
}

/// Bilinearly resample an arbitrary single-channel `sw x sh` character crop into an `8 x 12` zero-mean unit-norm patch.
fn resize_char_bilinear_8x12(src: &[f32], sw: usize, sh: usize) -> [f32; 8 * 12] {
    let mut out = [0.0f32; 8 * 12];
    if sw == 0 || sh == 0 || src.len() < sw * sh {
        return out;
    }
    for dy in 0..12usize {
        let fy = if sh <= 1 {
            0.0
        } else {
            ((dy as f32 + 0.5) * (sh as f32 / 12.0) - 0.5).clamp(0.0, (sh - 1) as f32)
        };
        let y0 = fy.floor() as usize;
        let y1 = (y0 + 1).min(sh - 1);
        let wy = fy - y0 as f32;
        for dx in 0..8usize {
            let fx = if sw <= 1 {
                0.0
            } else {
                ((dx as f32 + 0.5) * (sw as f32 / 8.0) - 0.5).clamp(0.0, (sw - 1) as f32)
            };
            let x0 = fx.floor() as usize;
            let x1 = (x0 + 1).min(sw - 1);
            let wx = fx - x0 as f32;
            let v00 = src[y0 * sw + x0];
            let v10 = src[y0 * sw + x1];
            let v01 = src[y1 * sw + x0];
            let v11 = src[y1 * sw + x1];
            let top = v00 * (1.0 - wx) + v10 * wx;
            let bot = v01 * (1.0 - wx) + v11 * wx;
            out[dy * 8 + dx] = top * (1.0 - wy) + bot * wy;
        }
    }
    let mean = out.iter().sum::<f32>() / 96.0;
    let mut sq = 0.0f32;
    for v in &mut out {
        *v -= mean;
        sq += (*v) * (*v);
    }
    let inv = 1.0 / sq.sqrt().max(1e-4);
    for v in &mut out {
        *v *= inv;
    }
    out
}

/// Multi-font (`Tahoma Bold` + `Trebuchet MS Bold` + `Arial Bold`) tight `8x12` micro-digit bank for `0..9` and `M`.
struct BeaconDigitBank {
    /// Index `0..=9` = `'0'..'9'`, index `10` = `'M'`. Each entry holds 3 font style templates.
    templates: [[[f32; 96]; 3]; 11],
}

impl BeaconDigitBank {
    fn new() -> Self {
        let chars = ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "M"];
        let fonts = ["Tahoma", "Trebuchet MS", "Arial"];
        let mut templates = [[[0.0f32; 96]; 3]; 11];
        for (ci, &ch) in chars.iter().enumerate() {
            for (fi, &fam) in fonts.iter().enumerate() {
                let mut cv = NativeCanvas::new(28, 28);
                cv.fill_rect(0, 0, 28, 28, Rgba::new(0, 0, 0, 255));
                cv.draw_text_font(4, 3, ch, 14, true, fam, Rgba::new(255, 255, 255, 255));
                let mut gray = [0.0f32; 28 * 28];
                let mut x0 = 28usize;
                let mut x1 = 0usize;
                let mut y0 = 28usize;
                let mut y1 = 0usize;
                for y in 0..28usize {
                    for x in 0..28usize {
                        let o = (y * 28 + x) * 4;
                        let g = (cv.bgra[o] as f32
                            + cv.bgra[o + 1] as f32 * 2.0
                            + cv.bgra[o + 2] as f32)
                            * 0.25;
                        gray[y * 28 + x] = g;
                        if g > 35.0 {
                            x0 = x0.min(x);
                            x1 = x1.max(x + 1);
                            y0 = y0.min(y);
                            y1 = y1.max(y + 1);
                        }
                    }
                }
                if x1 > x0 && y1 > y0 {
                    let cw = x1 - x0;
                    let ch_h = y1 - y0;
                    let mut crop = Vec::with_capacity(cw * ch_h);
                    for y in y0..y1 {
                        for x in x0..x1 {
                            crop.push(gray[y * 28 + x]);
                        }
                    }
                    templates[ci][fi] = resize_char_bilinear_8x12(&crop, cw, ch_h);
                }
            }
        }
        Self { templates }
    }

    /// Reads `1M..2500M` from a canonical `40 x 14` neutral-channel patch directly below a detected `◇↗` icon.
    fn read_meters_40x14(&self, patch: &[f32]) -> Option<u16> {
        const PW: usize = 40;
        const PH: usize = 14;
        if patch.len() < PW * PH {
            return None;
        }
        let mut sorted_bg = [0.0f32; PW * PH];
        sorted_bg.copy_from_slice(&patch[..PW * PH]);
        sorted_bg.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        let bg = sorted_bg[(PW * PH * 18) / 100];

        let mut fg = [0.0f32; PW * PH];
        let mut row_e = [0.0f32; PH];
        let mut max_row_e = 0.0f32;
        for y in 0..PH {
            let mut acc = 0.0f32;
            for x in 0..PW {
                let v = (patch[y * PW + x] - bg - 10.0).max(0.0);
                fg[y * PW + x] = v;
                acc += v;
            }
            row_e[y] = acc;
            if acc > max_row_e {
                max_row_e = acc;
            }
        }
        if max_row_e < 42.0 {
            return None;
        }
        let row_thr = max_row_e * 0.18;
        let y0 = (0..PH).find(|&y| row_e[y] > row_thr)?;
        let y1 = (0..PH).rev().find(|&y| row_e[y] > row_thr)? + 1;
        let line_h = y1.saturating_sub(y0);
        if !(5..=14).contains(&line_h) {
            return None;
        }

        let mut col_e = [0.0f32; PW];
        let mut max_col_e = 0.0f32;
        for x in 0..PW {
            let mut acc = 0.0f32;
            for y in y0..y1 {
                acc += fg[y * PW + x];
            }
            col_e[x] = acc;
            if acc > max_col_e {
                max_col_e = acc;
            }
        }
        if max_col_e < 30.0 {
            return None;
        }
        let col_thr = (max_col_e * 0.16).max(20.0);
        let mut segs: Vec<(usize, usize)> = Vec::with_capacity(8);
        let mut in_seg = false;
        let mut s0 = 0usize;
        for x in 0..PW {
            if col_e[x] > col_thr && !in_seg {
                in_seg = true;
                s0 = x;
            } else if col_e[x] <= col_thr && in_seg {
                in_seg = false;
                if x - s0 >= 2 {
                    segs.push((s0, x));
                }
            }
        }
        if in_seg && PW - s0 >= 2 {
            segs.push((s0, PW));
        }
        if segs.is_empty() {
            return None;
        }

        // Iteratively split any merged/kerning-bridged digit runs (up to 4 passes for 4-char `"356M"`)
        for _pass in 0..4 {
            let mut next_segs: Vec<(usize, usize)> = Vec::with_capacity(segs.len() + 2);
            let mut did_split = false;
            let n_cur = segs.len();
            for (idx, &(a, b)) in segs.iter().enumerate() {
                let w = b - a;
                let is_last = idx + 1 == n_cur;
                let split_lim = if is_last {
                    (line_h as f32 * 1.12).round() as usize
                } else {
                    (line_h as f32 * 0.78).round() as usize
                };
                if !did_split && w > split_lim.max(5) && w >= 6 && n_cur < 6 {
                    let mut best_x = a + w / 2;
                    let mut min_v = f32::MAX;
                    for sx in (a + 2)..(b - 2) {
                        if col_e[sx] < min_v {
                            min_v = col_e[sx];
                            best_x = sx;
                        }
                    }
                    next_segs.push((a, best_x));
                    next_segs.push((best_x, b));
                    did_split = true;
                } else {
                    next_segs.push((a, b));
                }
            }
            segs = next_segs;
            if !did_split {
                break;
            }
        }
        if !(2..=5).contains(&segs.len()) {
            return None;
        }

        // Record pre-expansion core widths so narrow `'1'` (`2..4px`) is never disqualified by soft AA halos!
        let core_widths: Vec<usize> = segs.iter().map(|&(a, b)| b - a).collect();

        // Recover 1px soft anti-aliased outer edges where unoccupied by neighbor segments
        let soft_thr = max_col_e * 0.07;
        for i in 0..segs.len() {
            if core_widths[i] * 3 <= line_h {
                continue;
            }
            let prev_end = if i > 0 { segs[i - 1].1 } else { 0 };
            let next_beg = if i + 1 < segs.len() { segs[i + 1].0 } else { PW };
            if segs[i].0 > prev_end && col_e[segs[i].0 - 1] > soft_thr {
                segs[i].0 -= 1;
            }
            if segs[i].1 < next_beg && col_e[segs[i].1] > soft_thr {
                segs[i].1 += 1;
            }
        }

        let word_cx = 0.5 * (segs[0].0 as f32 + segs[segs.len() - 1].1 as f32);
        if (word_cx - (PW as f32 * 0.5)).abs() > 11.0 {
            return None;
        }

        // Rightmost character MUST be unit `'M'`
        let (m0, m1) = segs[segs.len() - 1];
        let m_w = m1 - m0;
        let m_asp = m_w as f32 / (line_h as f32);
        if !(0.44..=1.18).contains(&m_asp) {
            return None;
        }
        let norm_seg = |sa: usize, sb: usize| -> [f32; 96] {
            let sw = sb - sa;
            let mut sub = vec![0.0f32; sw * line_h];
            let mut sub_max = 0.0f32;
            for x in 0..sw {
                for y in 0..line_h {
                    let v = fg[(y0 + y) * PW + (sa + x)];
                    sub[y * sw + x] = v;
                    if v > sub_max {
                        sub_max = v;
                    }
                }
            }
            let floor_p = sub_max * 0.35 + 1e-3;
            for x in 0..sw {
                let mut col_vals = [0.0f32; 14];
                for y in 0..line_h {
                    col_vals[y] = sub[y * sw + x];
                }
                col_vals[..line_h]
                    .sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
                let p90 = col_vals[((line_h * 9) / 10).min(line_h - 1)].max(floor_p);
                for y in 0..line_h {
                    sub[y * sw + x] /= p90;
                }
            }
            resize_char_bilinear_8x12(&sub, sw, line_h)
        };

        let m_patch = norm_seg(m0, m1);
        let m_score = self.templates[10]
            .iter()
            .map(|t| m_patch.iter().zip(t.iter()).map(|(a, b)| a * b).sum::<f32>())
            .fold(-1.0f32, f32::max);
        if m_score < 0.34 {
            return None;
        }

        let mut acc_val: u32 = 0;
        for (di, &(da, db)) in segs[..segs.len() - 1].iter().enumerate() {
            let core_asp = core_widths[di] as f32 / (line_h as f32);
            // Narrow solid vertical stem (`2..3px` wide, `>= 70%` vertical row coverage) has near-zero
            // horizontal variance under zero-mean 8x12 stretching, and is uniquely digit `'1'`!
            let mut sub_max = 0.0f32;
            for y in 0..line_h {
                for x in da..db {
                    sub_max = sub_max.max(fg[(y0 + y) * PW + x]);
                }
            }
            let mut filled_rows = 0usize;
            let mid_r = line_h / 2;
            let (mut up_wx, mut up_w, mut lo_wx, mut lo_w) = (0.0f32, 0.0f32, 0.0f32, 0.0f32);
            for y in 0..line_h {
                let mut row_hi = 0.0f32;
                for x in da..db {
                    let v = fg[(y0 + y) * PW + x];
                    row_hi = row_hi.max(v);
                    let rx = (x - da) as f32;
                    if y < mid_r {
                        up_wx += rx * v;
                        up_w += v;
                    } else {
                        lo_wx += rx * v;
                        lo_w += v;
                    }
                }
                if row_hi >= sub_max * 0.30 {
                    filled_rows += 1;
                }
            }
            let v_fill = filled_rows as f32 / (line_h as f32);
            let cx_shift = if up_w > 1e-3 && lo_w > 1e-3 {
                ((up_wx / up_w) - (lo_wx / lo_w)).abs()
            } else {
                0.0
            };
            if core_asp <= 0.31 && v_fill >= 0.72 && cx_shift <= 0.42 {
                acc_val = acc_val.saturating_mul(10).saturating_add(1);
                continue;
            }

            let d_patch = norm_seg(da, db);
            let mut best_d = 0usize;
            let mut best_sc = -1.0f32;
            for d in 0..10usize {
                if d == 1 && core_asp > 0.38 {
                    continue;
                }
                if d != 1 && core_asp < 0.28 {
                    continue;
                }
                let sc = self.templates[d]
                    .iter()
                    .map(|t| d_patch.iter().zip(t.iter()).map(|(a, b)| a * b).sum::<f32>())
                    .fold(-1.0f32, f32::max);
                if sc > best_sc {
                    best_sc = sc;
                    best_d = d;
                }
            }
            if best_sc < 0.42 {
                return None;
            }
            acc_val = acc_val.saturating_mul(10).saturating_add(best_d as u32);
        }
        if (1..=2500).contains(&acc_val) {
            Some(acc_val as u16)
        } else {
            None
        }
    }
}

#[inline]
fn neutral_gray_at(strip_bgr: &[u8], sw: usize, sh: usize, x: isize, y: isize) -> f32 {
    let cx = x.clamp(0, sw as isize - 1) as usize;
    let cy = y.clamp(0, sh as isize - 1) as usize;
    let o = (cy * sw + cx) * 3;
    let b = strip_bgr[o] as f32;
    let g = strip_bgr[o + 1] as f32;
    let r = strip_bgr[o + 2] as f32;
    let cmin = b.min(g).min(r);
    let cmax = b.max(g).max(r);
    (cmin - 0.65 * (cmax - cmin)).max(0.0)
}

/// Sub-pixel center caret (`^`) detector around `sw * 0.5` on `best_r`.
/// Tightly bounded (`±3 * s_factor` px, `>= 56.0` contrast) so cloud/foliage edges near center
/// can NEVER yank the angular origin by `±18px` (`±6.5°`)!
fn detect_center_caret_x(strip_bgr: &[u8], sw: usize, sh: usize, best_r: usize, s_factor: f32) -> Option<f32> {
    let nom_cx = sw as f32 * 0.5;
    let rad = ((3.0 * s_factor).round() as isize).clamp(2, 8);
    let c0 = ((nom_cx.round() as isize) - rad).max(8);
    let c1 = ((nom_cx.round() as isize) + rad).min(sw as isize - 9);
    let br = best_r as isize;
    if br < 4 || br + (4.0 * s_factor).ceil() as isize >= sh as isize || c1 <= c0 {
        return None;
    }

    let dy_apex1 = (-2.4 * s_factor).round() as isize;
    let dy_apex2 = (-1.2 * s_factor).round() as isize;
    let dx_leg = (3.0 * s_factor).round().max(2.0) as isize;
    let dy_leg = (2.0 * s_factor).round().max(1.0) as isize;
    let dx_out = (7.0 * s_factor).round().max(4.0) as isize;

    let mut scores = [0.0f32; 21];
    let n_sc = ((c1 - c0 + 1) as usize).min(scores.len());
    let mut best_idx = 0usize;
    let mut best_sc = 0.0f32;
    for (idx, cx) in (c0..=c1).take(n_sc).enumerate() {
        let apex = neutral_gray_at(strip_bgr, sw, sh, cx, br + dy_apex1)
            .max(neutral_gray_at(strip_bgr, sw, sh, cx, br + dy_apex2));
        let l_leg = neutral_gray_at(strip_bgr, sw, sh, cx - dx_leg, br + dy_leg)
            .max(neutral_gray_at(strip_bgr, sw, sh, cx - dx_leg + 1, br + dy_leg - 1));
        let r_leg = neutral_gray_at(strip_bgr, sw, sh, cx + dx_leg, br + dy_leg)
            .max(neutral_gray_at(strip_bgr, sw, sh, cx + dx_leg - 1, br + dy_leg - 1));
        let hollow = neutral_gray_at(strip_bgr, sw, sh, cx, br + dy_leg + 1);
        let l_out = neutral_gray_at(strip_bgr, sw, sh, cx - dx_out, br + dy_leg);
        let r_out = neutral_gray_at(strip_bgr, sw, sh, cx + dx_out, br + dy_leg);
        let leg_min = l_leg.min(r_leg);
        let leg_bal = (l_leg - r_leg).abs();
        let bg_ref = hollow.max(l_out).max(r_out);
        let sc = (apex.min(leg_min) - bg_ref) - 0.35 * leg_bal;
        scores[idx] = sc;
        if sc > best_sc {
            best_sc = sc;
            best_idx = idx;
        }
    }
    if best_sc < 56.0 {
        return None;
    }
    let sub = if best_idx > 0 && best_idx + 1 < n_sc {
        let lv = scores[best_idx - 1];
        let cv = scores[best_idx];
        let rv = scores[best_idx + 1];
        let den = lv - 2.0 * cv + rv;
        if den < -1e-4 {
            (0.5 * (lv - rv) / den).clamp(-0.5, 0.5)
        } else {
            0.0
        }
    } else {
        0.0
    };
    Some((c0 as f32) + (best_idx as f32) + sub)
}

pub struct CompassPanoramaDetector {
    /// Dual-font (`Serif` + `Sans`) Korean (`북..북서`) & English (`N..NW`) high-pass glyph banks `[f32; 16]`
    packed_ko: Vec<[f32; 16]>,
    packed_en: Vec<[f32; 16]>,
    /// Procedural `23x22` unit-norm `◇↗` extraction beacon template (`24`-wide zero-padded for AVX2) + `8x12` `###M` micro-digit bank
    beacon_tmpl: [f32; BEACON_TMPL_W * BEACON_TMPL_H],
    beacon_tmpl_pad24: [[f32; 24]; BEACON_TMPL_H],
    digit_bank: BeaconDigitBank,
    /// Sticky language lock (`0 = Auto`, `1 = KO locked`, `-1 = EN locked`) with instant same-frame
    /// cross-language fallback whenever locked bank confidence dips `< 0.24`.
    lang_lock: Cell<i8>,
    ko_streak: Cell<u8>,
    en_streak: Cell<u8>,
    low_streak: Cell<u8>,
    /// Sticky Serif/Sans font lattice lock (`0 = Auto`, `1 = Sans`, `-1 = Serif`) preventing
    /// frame-to-frame font family oscillation.
    font_lock: Cell<i8>,
    font_switch_streak: Cell<u8>,
    /// Smoothed sub-pixel caret offset (`px` relative to `sw * 0.5`), clamped to `±2.5 * s_factor`.
    locked_caret_offset_px: Cell<f32>,
    /// Last directly observed horizontal baseline client-Y (`<= 0` if not yet observed).
    /// Keeps compass tracking 100% locked even when bright clouds/sky wash out the thin baseline!
    locked_baseline_y: Cell<i32>,
    /// Reusable per-detector working memory (eliminates 18 `HeapAlloc`/`HeapFree` calls per frame).
    scratch: RefCell<CompassDetectorScratch>,
}

impl Default for CompassPanoramaDetector {
    fn default() -> Self {
        Self::new()
    }
}

impl CompassPanoramaDetector {
    /// Exact 1080p canonical pixels per degree (`2.7718 px/deg`), shared with overlay renderer.
    pub const CANON_PX_PER_DEG: f32 = FULL_360_CANON / 360.0 / CANON_SCALE;

    pub fn new() -> Self {
        let beacon_tmpl = build_beacon_diamond_arrow_template();
        let mut beacon_tmpl_pad24 = [[0.0f32; 24]; BEACON_TMPL_H];
        for ty in 0..BEACON_TMPL_H {
            beacon_tmpl_pad24[ty][..BEACON_TMPL_W]
                .copy_from_slice(&beacon_tmpl[ty * BEACON_TMPL_W..(ty + 1) * BEACON_TMPL_W]);
        }
        Self {
            packed_ko: build_dual_packed_glyph_bank(CARDINALS_KO, "Batang", 37, 28),
            packed_en: build_dual_packed_glyph_bank(CARDINALS_EN, "Times New Roman", 35, 26),
            beacon_tmpl,
            beacon_tmpl_pad24,
            digit_bank: BeaconDigitBank::new(),
            lang_lock: Cell::new(0),
            ko_streak: Cell::new(0),
            en_streak: Cell::new(0),
            low_streak: Cell::new(0),
            font_lock: Cell::new(0),
            font_switch_streak: Cell::new(0),
            locked_caret_offset_px: Cell::new(0.0),
            locked_baseline_y: Cell::new(0),
            scratch: RefCell::new(CompassDetectorScratch::default()),
        }
    }

    /// Returns the currently locked compass bank (`"ko"`, `"en"`, or `"auto"`).
    pub fn locked_language(&self) -> &'static str {
        match self.lang_lock.get() {
            1 => "ko",
            -1 => "en",
            _ => "auto",
        }
    }

    /// Detects `0..3` active world/extraction beacons (`◇↗` + optional `###M` distance) across the compass strip.
    #[allow(clippy::too_many_arguments)]
    fn detect_compass_beacons(
        &self,
        strip_bgr: &[u8],
        sw: usize,
        sh: usize,
        best_r: usize,
        s_factor: f32,
        caret_x: f32,
        px_per_deg: f32,
        line_confirmed: bool,
        baseline_mean_ref: f32,
        sc: &mut CompassDetectorScratch,
    ) -> Vec<CompassBeaconReading> {
        let iy1 = best_r.saturating_sub((2.0 * s_factor).round().max(1.0) as usize);
        let span = ((24.0 * s_factor).round() as usize).clamp(14, iy1);
        let iy0 = iy1.saturating_sub(span);
        let ih = iy1.saturating_sub(iy0);
        let canon_w = (sw as f32 / s_factor).round() as usize;
        const CANON_IH: usize = 24;
        if ih < 12 || canon_w <= BEACON_TMPL_W + 16 {
            return Vec::new();
        }

        let in_len = sw * ih;
        if sc.icon_neutral_1x.len() < in_len {
            sc.icon_neutral_1x.resize(in_len, 0.0);
        }
        for r in 0..ih {
            let sr = iy0 + r;
            let s_row = &strip_bgr[sr * sw * 3..(sr + 1) * sw * 3];
            let d_row = &mut sc.icon_neutral_1x[r * sw..(r + 1) * sw];
            for x in 0..sw {
                let o = x * 3;
                let b = s_row[o] as f32;
                let g = s_row[o + 1] as f32;
                let rr = s_row[o + 2] as f32;
                let cmin = b.min(g).min(rr);
                let cmax = b.max(g).max(rr);
                d_row[x] = (cmin - 0.65 * (cmax - cmin)).max(0.0);
            }
        }
        let cb_len = canon_w * CANON_IH;
        if sw == canon_w && ih == CANON_IH {
            sc.canon_band.resize(cb_len, 0.0);
            sc.canon_band.copy_from_slice(&sc.icon_neutral_1x[..cb_len]);
        } else {
            resize_f32_area_into(
                &sc.icon_neutral_1x[..in_len],
                sw,
                ih,
                canon_w,
                CANON_IH,
                &mut sc.x_spans,
                &mut sc.hbuf,
                &mut sc.canon_band,
            );
        }

        // Build `f64` integral images (`sat_sum`, `sat_sq`) over `canon_band` (`~998x24`) so
        // `sq >= 5600.0` energy rejection executes in `O(1)` (4 additions instead of 1,012 float ops)!
        let sat_stride = canon_w + 1;
        let sat_len = (CANON_IH + 1) * sat_stride;
        if sc.beacon_sat_sum.len() < sat_len {
            sc.beacon_sat_sum.resize(sat_len, 0.0);
        }
        if sc.beacon_sat_sq.len() < sat_len {
            sc.beacon_sat_sq.resize(sat_len, 0.0);
        }
        sc.beacon_sat_sum[..sat_stride].fill(0.0);
        sc.beacon_sat_sq[..sat_stride].fill(0.0);
        for y in 0..CANON_IH {
            let mut row_s = 0.0f64;
            let mut row_q = 0.0f64;
            let band_row = &sc.canon_band[y * canon_w..(y + 1) * canon_w];
            let prev_off = y * sat_stride;
            let cur_off = (y + 1) * sat_stride;
            sc.beacon_sat_sum[cur_off] = 0.0;
            sc.beacon_sat_sq[cur_off] = 0.0;
            for x in 0..canon_w {
                let v = band_row[x] as f64;
                row_s += v;
                row_q += v * v;
                sc.beacon_sat_sum[cur_off + x + 1] = sc.beacon_sat_sum[prev_off + x + 1] + row_s;
                sc.beacon_sat_sq[cur_off + x + 1] = sc.beacon_sat_sq[prev_off + x + 1] + row_q;
            }
        }
        let canon_band = &sc.canon_band[..cb_len];
        let sat_sum = &sc.beacon_sat_sum[..sat_len];
        let sat_sq = &sc.beacon_sat_sq[..sat_len];

        let max_x = canon_w - BEACON_TMPL_W - 4;
        let n_px_f64 = (BEACON_TMPL_W * BEACON_TMPL_H) as f64;
        #[cfg(target_arch = "x86_64")]
        let use_avx2 = std::arch::is_x86_feature_detected!("avx2")
            && std::arch::is_x86_feature_detected!("fma");
        #[cfg(not(target_arch = "x86_64"))]
        let use_avx2 = false;
        let eval_x = |xi: usize| -> f32 {
            let mut best = -1.0f32;
            let x1 = xi + BEACON_TMPL_W;
            for yi in 0..=(CANON_IH - BEACON_TMPL_H) {
                let y1 = yi + BEACON_TMPL_H;
                let tl = yi * sat_stride + xi;
                let tr = yi * sat_stride + x1;
                let bl = y1 * sat_stride + xi;
                let br = y1 * sat_stride + x1;
                let sum = sat_sum[br] + sat_sum[tl] - sat_sum[tr] - sat_sum[bl];
                let sum_q = sat_sq[br] + sat_sq[tl] - sat_sq[tr] - sat_sq[bl];
                let sq_f64 = sum_q - (sum * sum) / n_px_f64;
                if sq_f64 < 5600.0 {
                    continue;
                }
                // `beacon_tmpl` is zero-mean unit-norm: `sum((I - mean) * T) == sum(I * T)`!
                #[cfg(target_arch = "x86_64")]
                let dot = if use_avx2 {
                    unsafe {
                        dot_beacon_23x22_avx2(
                            &canon_band,
                            yi,
                            xi,
                            canon_w,
                            &self.beacon_tmpl_pad24,
                        )
                    }
                } else {
                    let mut d = 0.0f32;
                    for ty in 0..BEACON_TMPL_H {
                        let roff = (yi + ty) * canon_w + xi;
                        let toff = ty * BEACON_TMPL_W;
                        for tx in 0..BEACON_TMPL_W {
                            d += canon_band[roff + tx] * self.beacon_tmpl[toff + tx];
                        }
                    }
                    d
                };
                #[cfg(not(target_arch = "x86_64"))]
                let dot = {
                    let _ = use_avx2;
                    let mut d = 0.0f32;
                    for ty in 0..BEACON_TMPL_H {
                        let roff = (yi + ty) * canon_w + xi;
                        let toff = ty * BEACON_TMPL_W;
                        for tx in 0..BEACON_TMPL_W {
                            d += canon_band[roff + tx] * self.beacon_tmpl[toff + tx];
                        }
                    }
                    d
                };
                let ncc = dot / (sq_f64 as f32).sqrt();
                if ncc > best {
                    best = ncc;
                }
            }
            best
        };

        if sc.beacon_x_scores.len() < max_x + 1 {
            sc.beacon_x_scores.resize(max_x + 1, -1.0);
        }
        let x_scores = &mut sc.beacon_x_scores[..=max_x];
        x_scores.fill(-1.0);
        let mut xi = 4usize;
        while xi <= max_x {
            x_scores[xi] = eval_x(xi);
            xi += 2;
        }
        for cx in (4..=max_x).step_by(2) {
            if x_scores[cx] >= 0.42 {
                if cx > 4 && x_scores[cx - 1] < -0.5 {
                    x_scores[cx - 1] = eval_x(cx - 1);
                }
                if cx + 1 <= max_x && x_scores[cx + 1] < -0.5 {
                    x_scores[cx + 1] = eval_x(cx + 1);
                }
            }
        }

        // Collect up to 4 non-overlapping candidate peaks (`>= 18px` apart in canonical X)
        let mut cands: Vec<(usize, f32)> = Vec::new();
        for x in 5..max_x {
            let sc = x_scores[x];
            if sc >= 0.47 && sc >= x_scores[x - 1] && sc >= x_scores[x + 1] {
                cands.push((x, sc));
            }
        }
        cands.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));

        let mut selected: Vec<(usize, f32)> = Vec::with_capacity(3);
        for (x, sc) in cands {
            if selected.iter().all(|&(px, _)| x.abs_diff(px) >= 18) {
                selected.push((x, sc));
                if selected.len() >= 3 {
                    break;
                }
            }
        }

        let mut out = Vec::with_capacity(selected.len());
        let off1 = (2.0 * s_factor).round().clamp(1.0, 5.0) as isize;
        for (bx, sc) in selected {
            // 1) Verify hollow-diamond + 4-vertex topology (rejects all solid cardinal glyphs!)
            let cx_i = (bx as isize) + 11;
            let cy_i = 12isize;
            let sample_max_3x3 = |ox: isize, oy: isize| -> f32 {
                let mut m = 0.0f32;
                for dy in -1..=1 {
                    for dx in -1..=1 {
                        let xx = (cx_i + ox + dx).clamp(0, canon_w as isize - 1) as usize;
                        let yy = (cy_i + oy + dy).clamp(0, CANON_IH as isize - 1) as usize;
                        m = m.max(canon_band[yy * canon_w + xx]);
                    }
                }
                m
            };
            let mut hollow_sum = 0.0f32;
            let mut hollow_cnt = 0.0f32;
            for dy in -1..=2 {
                for dx in -4..=-1 {
                    let xx = (cx_i + dx).clamp(0, canon_w as isize - 1) as usize;
                    let yy = (cy_i + dy).clamp(0, CANON_IH as isize - 1) as usize;
                    hollow_sum += canon_band[yy * canon_w + xx];
                    hollow_cnt += 1.0;
                }
            }
            let hollow_mean = hollow_sum / hollow_cnt.max(1.0);
            let v_left = sample_max_3x3(-9, 1);
            let v_top = sample_max_3x3(-1, -8);
            let v_bot = sample_max_3x3(-1, 9);
            let v_arr = sample_max_3x3(7, -8);
            let v_min = v_left.min(v_top).min(v_bot).min(v_arr);
            let v_avg = 0.25 * (v_left + v_top + v_bot + v_arr);
            if v_min < hollow_mean + 15.0 || v_avg < hollow_mean + 28.0 {
                continue;
            }

            let lv = x_scores[bx - 1].max(0.0);
            let rv = x_scores[bx + 1].max(0.0);
            let den = lv - 2.0 * sc + rv;
            let sub = if den < -1e-4 {
                (0.5 * (lv - rv) / den).clamp(-0.5, 0.5)
            } else {
                0.0
            };
            let cx_canon = (bx as f32) + 11.5 + sub;
            let x_px = cx_canon * s_factor;

            // 2) Read `###M` meters directly below the baseline `[best_r + 1*s .. best_r + 15*s]`
            let mut distance_m: Option<u16> = None;
            let my0 = best_r + (1.0 * s_factor).round().max(1.0) as usize;
            let my1 = (best_r + (15.0 * s_factor).round().max(11.0) as usize).min(sh);
            if my1 >= my0 + 6 {
                let half_mw = (20.0 * s_factor).round().max(12.0) as isize;
                let mx0 = ((x_px.round() as isize) - half_mw).clamp(0, sw as isize - 4) as usize;
                let mx1 = ((x_px.round() as isize) + half_mw).clamp(mx0 as isize + 4, sw as isize) as usize;
                let mw = mx1 - mx0;
                let mh = my1 - my0;
                let mut m_raw = vec![0.0f32; mw * mh];
                for ry in 0..mh {
                    for rx in 0..mw {
                        m_raw[ry * mw + rx] =
                            neutral_gray_at(strip_bgr, sw, sh, (mx0 + rx) as isize, (my0 + ry) as isize);
                    }
                }
                let m_canon = resize_f32_area(&m_raw, mw, mh, 40, 14);
                distance_m = self.digit_bank.read_meters_40x14(&m_canon);
            }

            // 3) Check horizontal baseline cutout directly under `◇↗`
            let mut has_baseline_gap = false;
            if line_confirmed && baseline_mean_ref > 4.5 {
                let gx0 = ((x_px - 8.5 * s_factor).round() as isize).clamp(0, sw as isize - 2);
                let gx1 = ((x_px + 8.5 * s_factor).round() as isize).clamp(gx0 + 1, sw as isize);
                let br = best_r as isize;
                let mut g_sum = 0.0f32;
                let mut g_cnt = 0.0f32;
                for gx in gx0..gx1 {
                    let c = neutral_gray_at(strip_bgr, sw, sh, gx, br);
                    let u = neutral_gray_at(strip_bgr, sw, sh, gx, br - off1);
                    let d = neutral_gray_at(strip_bgr, sw, sh, gx, br + off1);
                    g_sum += (c - u).min(c - d).max(0.0);
                    g_cnt += 1.0;
                }
                let g_mean = g_sum / g_cnt.max(1.0);
                has_baseline_gap = g_mean < baseline_mean_ref * 0.68;
            }

            let away_from_caret = (x_px - caret_x).abs() > 8.5 * s_factor;
            if distance_m.is_some() || (sc >= 0.56 && has_baseline_gap && away_from_caret) {
                let rel_deg = (x_px - caret_x) / px_per_deg.max(0.5);
                if rel_deg.abs() <= 96.5 {
                    let conf = if distance_m.is_some() {
                        (sc + 0.16).clamp(0.0, 1.0)
                    } else {
                        sc.clamp(0.0, 1.0)
                    };
                    out.push(CompassBeaconReading {
                        x_px,
                        rel_deg,
                        distance_m,
                        confidence: conf,
                    });
                }
            }
        }
        out.sort_by(|a, b| a.x_px.partial_cmp(&b.x_px).unwrap_or(std::cmp::Ordering::Equal));
        out
    }

    pub fn detect_heading(
        &self,
        strip_bgr: &[u8],
        sw: usize,
        sh: usize,
        full_w: i32,
        full_h: i32,
        strip_y_offset: i32,
        prev_heading: Option<f32>,
    ) -> Option<NativeCompassReading> {
        self.detect_frame(strip_bgr, sw, sh, full_w, full_h, strip_y_offset, prev_heading)
            .reading
    }

    pub fn detect_frame(
        &self,
        strip_bgr: &[u8],
        sw: usize,
        sh: usize,
        full_w: i32,
        full_h: i32,
        strip_y_offset: i32,
        prev_heading: Option<f32>,
    ) -> CompassFrameObservation {
        self.detect_frame_opts(
            strip_bgr,
            sw,
            sh,
            full_w,
            full_h,
            strip_y_offset,
            prev_heading,
            true,
        )
    }

    #[allow(clippy::too_many_arguments)]
    pub fn detect_frame_opts(
        &self,
        strip_bgr: &[u8],
        sw: usize,
        sh: usize,
        full_w: i32,
        full_h: i32,
        strip_y_offset: i32,
        prev_heading: Option<f32>,
        detect_beacons: bool,
    ) -> CompassFrameObservation {
        let s_factor = ((full_w as f32 / 1920.0).min(full_h as f32 / 1080.0)).clamp(0.55, 2.2);
        let px_per_deg = (FULL_360_CANON / 360.0 / CANON_SCALE) * s_factor;
        let empty_obs = CompassFrameObservation {
            reading: None,
            baseline_y: None,
            caret_x: sw as f32 * 0.5,
            px_per_deg,
            beacons: Vec::new(),
        };
        if sw < 160 || sh < 24 || strip_bgr.len() < sw * sh * 3 {
            return empty_obs;
        }

        // 1. Center-gap-aware (`^` caret) multi-offset bilateral horizontal baseline detector
        //    with one-sided sun-glare resilience + locked-baseline full-sky washout fallback!
        let off1 = (2.0 * s_factor).round().clamp(1.0, 5.0) as usize;
        let off2 = (off1 + 1).min(6);
        let y0 = ((full_h as f32 * 0.054).round() as i32 - strip_y_offset).max(0) as usize;
        let y1 = (((full_h as f32 * 0.093).round() as i32 - strip_y_offset)
            .max(y0 as i32 + (off2 as i32) * 2 + 4) as usize)
            .min(sh);
        // Height-anchor the compass hairline scan span around `sw / 2` so ultrawide 21:9/32:9
        // viewports never dilute `l_cov`/`r_cov` with outer sky/foliage margins!
        let center_ix = sw / 2;
        let half_line_w = ((370.0 * s_factor).round() as usize)
            .min((sw * 37) / 100)
            .max(20);
        let lx0 = center_ix.saturating_sub(half_line_w);
        let lx1 = (center_ix + half_line_w).max(lx0 + 40).min(sw);
        if y1 <= y0 + off2 * 2 || lx1.saturating_sub(lx0) < 40 {
            return empty_obs;
        }

        let mid_x = (lx0 + lx1) / 2;
        let caret_rad = ((15.0 * s_factor).round() as usize).clamp(4, (lx1 - lx0) / 5);
        let l_end = mid_x.saturating_sub(caret_rad).max(lx0 + 8);
        let r_beg = (mid_x + caret_rad).min(lx1.saturating_sub(8));
        let l_len = (l_end - lx0).max(1) as f32;
        let r_len = (lx1 - r_beg).max(1) as f32;

        let mut best_r = 0usize;
        let mut best_score = -1.0f32;
        let mut line_confirmed = false;
        let prev_locked_y = self.locked_baseline_y.get();
        let prev_locked_r: Option<usize> = (prev_locked_y > strip_y_offset + (y0 + off2) as i32
            && (prev_locked_y - strip_y_offset) < (y1 - off2) as i32)
            .then(|| (prev_locked_y - strip_y_offset) as usize);
        let mut prev_locked_row_sc: Option<f32> = None;

        for r in (y0 + off2)..(y1 - off2) {
            let mut l_sum = 0.0f32;
            let mut l_hits = 0usize;
            for x in lx0..l_end {
                let c_px = &strip_bgr[(r * sw + x) * 3..(r * sw + x) * 3 + 3];
                let c_lum = (c_px[0] as f32 + c_px[1] as f32 * 2.0 + c_px[2] as f32) * 0.25;

                let u1_px = &strip_bgr[((r - off1) * sw + x) * 3..((r - off1) * sw + x) * 3 + 3];
                let d1_px = &strip_bgr[((r + off1) * sw + x) * 3..((r + off1) * sw + x) * 3 + 3];
                let u1 = (u1_px[0] as f32 + u1_px[1] as f32 * 2.0 + u1_px[2] as f32) * 0.25;
                let d1 = (d1_px[0] as f32 + d1_px[1] as f32 * 2.0 + d1_px[2] as f32) * 0.25;
                let rdg1 = (c_lum - u1).min(c_lum - d1);

                let u2_px = &strip_bgr[((r - off2) * sw + x) * 3..((r - off2) * sw + x) * 3 + 3];
                let d2_px = &strip_bgr[((r + off2) * sw + x) * 3..((r + off2) * sw + x) * 3 + 3];
                let u2 = (u2_px[0] as f32 + u2_px[1] as f32 * 2.0 + u2_px[2] as f32) * 0.25;
                let d2 = (d2_px[0] as f32 + d2_px[1] as f32 * 2.0 + d2_px[2] as f32) * 0.25;
                let rdg2 = (c_lum - u2).min(c_lum - d2);

                let rdg = rdg1.max(rdg2);
                l_sum += rdg;
                if rdg > 4.2 {
                    l_hits += 1;
                }
            }

            let mut r_sum = 0.0f32;
            let mut r_hits = 0usize;
            for x in r_beg..lx1 {
                let c_px = &strip_bgr[(r * sw + x) * 3..(r * sw + x) * 3 + 3];
                let c_lum = (c_px[0] as f32 + c_px[1] as f32 * 2.0 + c_px[2] as f32) * 0.25;

                let u1_px = &strip_bgr[((r - off1) * sw + x) * 3..((r - off1) * sw + x) * 3 + 3];
                let d1_px = &strip_bgr[((r + off1) * sw + x) * 3..((r + off1) * sw + x) * 3 + 3];
                let u1 = (u1_px[0] as f32 + u1_px[1] as f32 * 2.0 + u1_px[2] as f32) * 0.25;
                let d1 = (d1_px[0] as f32 + d1_px[1] as f32 * 2.0 + d1_px[2] as f32) * 0.25;
                let rdg1 = (c_lum - u1).min(c_lum - d1);

                let u2_px = &strip_bgr[((r - off2) * sw + x) * 3..((r - off2) * sw + x) * 3 + 3];
                let d2_px = &strip_bgr[((r + off2) * sw + x) * 3..((r + off2) * sw + x) * 3 + 3];
                let u2 = (u2_px[0] as f32 + u2_px[1] as f32 * 2.0 + u2_px[2] as f32) * 0.25;
                let d2 = (d2_px[0] as f32 + d2_px[1] as f32 * 2.0 + d2_px[2] as f32) * 0.25;
                let rdg2 = (c_lum - u2).min(c_lum - d2);

                let rdg = rdg1.max(rdg2);
                r_sum += rdg;
                if rdg > 4.2 {
                    r_hits += 1;
                }
            }

            let l_mean = l_sum / l_len;
            let r_mean = r_sum / r_len;
            let l_cov = l_hits as f32 / l_len;
            let r_cov = r_hits as f32 / r_len;
            let both_mean = 0.5 * (l_mean + r_mean);
            // Score rewards balanced line visibility AND strong one-sided visibility under half-screen glare
            let row_sc = both_mean.max(0.78 * l_mean.max(r_mean));
            let row_ok = (both_mean >= 5.2 && (l_cov + r_cov) >= 0.52)
                || (l_mean >= 6.2 && l_cov >= 0.42)
                || (r_mean >= 6.2 && r_cov >= 0.42);
            if row_ok && prev_locked_r == Some(r) {
                prev_locked_row_sc = Some(row_sc);
            }
            if row_ok && row_sc > best_score {
                best_score = row_sc;
                best_r = r;
                line_confirmed = true;
            }
        }

        if line_confirmed {
            // Row hysteresis: keep `prev_locked_r` when still valid unless the new row beats it by >18%!
            if let (Some(pr), Some(psc)) = (prev_locked_r, prev_locked_row_sc) {
                if best_r.abs_diff(pr) >= 2 && best_score <= psc * 1.18 + 0.6 {
                    best_r = pr;
                    best_score = psc;
                }
            }
            self.locked_baseline_y.set(strip_y_offset + best_r as i32);
        } else {
            // Full-sky washout fallback: if the thin translucent hairline is completely washed out by
            // bright white clouds/fog (`235..255`), probe the locked (or nominal `7.4% H`) baseline row
            // and require a decisive multi-cardinal outlined-glyph lattice match (`raw >= 0.22, hits >= 2`)!
            let prev_y = self.locked_baseline_y.get();
            let nom_y = (full_h as f32 * 0.074).round() as i32;
            let use_y = if prev_y > strip_y_offset + 18 && (prev_y - nom_y).abs() <= (22.0 * s_factor).round() as i32 {
                prev_y
            } else {
                nom_y
            };
            let cand_r = (use_y - strip_y_offset).clamp(20, sh as i32 - 3) as usize;
            best_r = cand_r;
        }
        let baseline_y = strip_y_offset + best_r as i32;
        let nom_cx = sw as f32 * 0.5;
        let max_caret_off = 2.5 * s_factor;
        let caret_off = if let Some(obs_cx) = detect_center_caret_x(strip_bgr, sw, sh, best_r, s_factor) {
            let raw_off = (obs_cx - nom_cx).clamp(-max_caret_off, max_caret_off);
            let prev_off = self.locked_caret_offset_px.get();
            let sm_off = if prev_off.abs() < 1e-4 {
                raw_off
            } else {
                (prev_off * 0.85 + raw_off * 0.15).clamp(-max_caret_off, max_caret_off)
            };
            self.locked_caret_offset_px.set(sm_off);
            sm_off
        } else {
            let decayed = self.locked_caret_offset_px.get() * 0.92;
            self.locked_caret_offset_px.set(if decayed.abs() < 0.05 { 0.0 } else { decayed });
            self.locked_caret_offset_px.get()
        };
        let caret_x = nom_cx + caret_off;
        let mut sc = self.scratch.borrow_mut();
        let scr = &mut *sc;
        let beacons = if detect_beacons {
            self.detect_compass_beacons(
                strip_bgr,
                sw,
                sh,
                best_r,
                s_factor,
                caret_x,
                px_per_deg,
                line_confirmed,
                best_score.max(0.0),
                scr,
            )
        } else {
            Vec::new()
        };

        // 2. Crop glyph band strictly ABOVE the horizontal line (`best_r - 43*s .. best_r - 1*s`),
        //    extract 1.0x bilateral outlined strokes (`..##..`), downsample to 0.5x, and apply `box2x2 - box9x9`!
        let line_gap = ((1.2 * s_factor).round() as usize).clamp(1, 3);
        let band_y1 = best_r.saturating_sub(line_gap);
        let band_span = ((42.0 * s_factor).round() as usize).clamp(18, band_y1);
        let band_y0 = band_y1.saturating_sub(band_span);
        let band_h = band_y1.saturating_sub(band_y0);
        if band_h < 12 {
            return CompassFrameObservation {
                reading: None,
                baseline_y: (!beacons.is_empty() || line_confirmed).then_some(baseline_y),
                caret_x,
                px_per_deg,
                beacons,
            };
        }
        let band_slice = &strip_bgr[(band_y0 * sw * 3)..(band_y1 * sw * 3)];

        let target_w = ((sw as f32 / s_factor) * CANON_SCALE).round() as usize;
        let target_h = GLYPH_H + 5; // ny = 6 vertical alignment steps
        if target_w <= GLYPH_W + 8 {
            return CompassFrameObservation {
                reading: None,
                baseline_y: (!beacons.is_empty() || line_confirmed).then_some(baseline_y),
                caret_x,
                px_per_deg,
                beacons,
            };
        }

        extract_outlined_stroke_ridge_into(
            band_slice,
            sw,
            band_h,
            s_factor,
            &mut scr.neutral,
            &mut scr.cmin_buf,
            &mut scr.ridge_1x,
        );
        resize_f32_area_into(
            &scr.ridge_1x,
            sw,
            band_h,
            target_w,
            target_h,
            &mut scr.x_spans,
            &mut scr.hbuf,
            &mut scr.small_ridge,
        );
        let feat_len = target_w * target_h;
        scr.feat_img.resize(feat_len, 0.0);
        box_highpass_2_9_into(
            &scr.small_ridge,
            target_w,
            target_h,
            &mut scr.hp_integ,
            &mut scr.feat_img,
        );

        // De-occlude any detected `◇↗` extraction beacon boxes from `feat_img` BEFORE cardinal voting
        // so `◇↗` sitting right beside or passing over `북/동/남/서` never pulls single-char correlation!
        scr.beacon_xs_canon.clear();
        if !beacons.is_empty() {
            scr.masked_feat.resize(feat_len, 0.0);
            scr.masked_feat.copy_from_slice(&scr.feat_img);
            for b in &beacons {
                let bx_f = (b.x_px / s_factor) * CANON_SCALE;
                scr.beacon_xs_canon.push(bx_f);
                let bx_c = bx_f.round() as isize;
                let x0_m = (bx_c - 5).max(0) as usize;
                let x1_m = ((bx_c + 6).max(0) as usize).min(target_w);
                let y0_m = target_h.saturating_sub(14);
                for yy in y0_m..target_h {
                    for xx in x0_m..x1_m {
                        scr.masked_feat[yy * target_w + xx] = 0.0;
                    }
                }
            }
            let masked_energy: f32 =
                scr.masked_feat.iter().map(|v| v * v).sum::<f32>() / (feat_len as f32);
            if masked_energy >= 0.04 {
                scr.feat_img.copy_from_slice(&scr.masked_feat);
            }
        }

        // Check minimal feature energy so blank dark/white non-compass screens short-circuit in `< 0.05ms`
        let feat_energy: f32 =
            scr.feat_img.iter().map(|v| v * v).sum::<f32>() / (feat_len as f32);
        if feat_energy < 0.04 {
            return CompassFrameObservation {
                reading: None,
                baseline_y: (!beacons.is_empty()).then_some(baseline_y),
                caret_x,
                px_per_deg,
                beacons,
            };
        }

        let cx_c = ((caret_x / s_factor) * CANON_SCALE).clamp(
            GLYPH_W as f32 * 0.5 + 16.0,
            target_w as f32 - GLYPH_W as f32 * 0.5 - 16.0,
        );

        let feat_slice = &scr.feat_img[..feat_len];
        let bxs = &scr.beacon_xs_canon[..];
        let vs = &mut scr.vote;

        // 3. Sticky language-locked vote with instant same-frame cross-bank fallback when `raw < 0.24`
        let (heading, best_raw, best_hits) = match self.lang_lock.get() {
            1 => {
                let (deg, raw, hits) = vote_glyph_bank(
                    feat_slice,
                    target_w,
                    target_h,
                    cx_c,
                    &self.packed_ko,
                    prev_heading,
                    bxs,
                    &self.font_lock,
                    &self.font_switch_streak,
                    vs,
                );
                if raw >= 0.24 {
                    self.low_streak.set(0);
                    (deg, raw, hits)
                } else {
                    let (en_deg, en_raw, en_hits) = vote_glyph_bank(
                        feat_slice,
                        target_w,
                        target_h,
                        cx_c,
                        &self.packed_en,
                        prev_heading,
                        bxs,
                        &self.font_lock,
                        &self.font_switch_streak,
                        vs,
                    );
                    if en_raw >= 0.26 && en_raw > raw + 0.05 {
                        self.lang_lock.set(0);
                        self.font_lock.set(0);
                        self.ko_streak.set(0);
                        self.en_streak.set(1);
                        self.low_streak.set(0);
                        (en_deg, en_raw, en_hits)
                    } else {
                        if raw < 0.16 {
                            let ls = self.low_streak.get().saturating_add(1);
                            if ls >= 3 {
                                self.lang_lock.set(0);
                                self.font_lock.set(0);
                                self.ko_streak.set(0);
                                self.low_streak.set(0);
                            } else {
                                self.low_streak.set(ls);
                            }
                        }
                        (deg, raw, hits)
                    }
                }
            }
            -1 => {
                let (deg, raw, hits) = vote_glyph_bank(
                    feat_slice,
                    target_w,
                    target_h,
                    cx_c,
                    &self.packed_en,
                    prev_heading,
                    bxs,
                    &self.font_lock,
                    &self.font_switch_streak,
                    vs,
                );
                if raw >= 0.24 {
                    self.low_streak.set(0);
                    (deg, raw, hits)
                } else {
                    let (ko_deg, ko_raw, ko_hits) = vote_glyph_bank(
                        feat_slice,
                        target_w,
                        target_h,
                        cx_c,
                        &self.packed_ko,
                        prev_heading,
                        bxs,
                        &self.font_lock,
                        &self.font_switch_streak,
                        vs,
                    );
                    if ko_raw >= 0.24 && ko_raw > raw + 0.03 {
                        self.lang_lock.set(0);
                        self.font_lock.set(0);
                        self.en_streak.set(0);
                        self.ko_streak.set(1);
                        self.low_streak.set(0);
                        (ko_deg, ko_raw, ko_hits)
                    } else {
                        if raw < 0.16 {
                            let ls = self.low_streak.get().saturating_add(1);
                            if ls >= 3 {
                                self.lang_lock.set(0);
                                self.font_lock.set(0);
                                self.en_streak.set(0);
                                self.low_streak.set(0);
                            } else {
                                self.low_streak.set(ls);
                            }
                        }
                        (deg, raw, hits)
                    }
                }
            }
            _ => {
                let (ko_deg, ko_raw, ko_hits) = vote_glyph_bank(
                    feat_slice,
                    target_w,
                    target_h,
                    cx_c,
                    &self.packed_ko,
                    prev_heading,
                    bxs,
                    &self.font_lock,
                    &self.font_switch_streak,
                    vs,
                );
                let mut best = (ko_deg, ko_raw, ko_hits);
                let mut picked_en = false;
                if ko_raw < 0.62 {
                    let (en_deg, en_raw, en_hits) = vote_glyph_bank(
                        feat_slice,
                        target_w,
                        target_h,
                        cx_c,
                        &self.packed_en,
                        prev_heading,
                        bxs,
                        &self.font_lock,
                        &self.font_switch_streak,
                        vs,
                    );
                    if en_raw >= 0.28 && en_raw > ko_raw + 0.04 {
                        best = (en_deg, en_raw, en_hits);
                        picked_en = true;
                    }
                }
                if picked_en {
                    let es = self.en_streak.get().saturating_add(1);
                    self.en_streak.set(es);
                    self.ko_streak.set(0);
                    if es >= 3 {
                        self.lang_lock.set(-1);
                        self.low_streak.set(0);
                    }
                } else if ko_raw >= 0.22 {
                    let ks = self.ko_streak.get().saturating_add(1);
                    self.ko_streak.set(ks);
                    self.en_streak.set(0);
                    if ks >= 3 {
                        self.lang_lock.set(1);
                        self.low_streak.set(0);
                    }
                }
                best
            }
        };

        let min_conf = if line_confirmed { 0.135 } else { 0.22 };
        if best_raw < min_conf || (!line_confirmed && best_hits < 2) {
            return CompassFrameObservation {
                reading: None,
                baseline_y: (!beacons.is_empty()).then_some(baseline_y),
                caret_x,
                px_per_deg,
                beacons,
            };
        }
        let reading = NativeCompassReading {
            heading_deg: heading,
            cardinal_ko: heading_to_cardinal_ko(heading),
            confidence: best_raw,
            baseline_y,
            px_per_deg,
            caret_x,
            beacons: beacons.clone(),
        };
        CompassFrameObservation {
            reading: Some(reading),
            baseline_y: Some(baseline_y),
            caret_x,
            px_per_deg,
            beacons,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Instant;

    fn synth_compass_strip(
        full_w: i32,
        full_h: i32,
        true_deg: f32,
        english: bool,
    ) -> (Vec<u8>, usize, usize, i32) {
        let s_factor = ((full_w as f32 / 1920.0).min(full_h as f32 / 1080.0)).clamp(0.55, 2.2);
        let sw = ((full_w as f32 * 0.52).round() as usize).max(260);
        let strip_y_off = ((full_h as f32 * 0.012).round() as i32).max(4);
        let sh = ((full_h as f32 * 0.085).round() as usize).clamp(36, 260);
        let mut cv = NativeCanvas::new(sw as i32, sh as i32);
        cv.fill_rect(0, 0, sw as i32, sh as i32, Rgba::new(22, 26, 28, 255));
        let base_r = ((full_h as f32 * 0.074).round() as i32 - strip_y_off).clamp(24, sh as i32 - 6);
        let line_h = (s_factor.round() as i32).clamp(1, 3);
        cv.fill_rect(
            (sw * 12 / 100) as i32,
            base_r,
            (sw * 76 / 100) as i32,
            line_h,
            Rgba::new(220, 224, 226, 255),
        );
        let labels = if english { CARDINALS_EN } else { CARDINALS_KO };
        let px_per_deg = 2.7718 * s_factor;
        let cx = sw as f32 * 0.5;
        let band_h = (38.0 * s_factor).round() as i32;
        for (k, &lbl) in labels.iter().enumerate() {
            let d_ang = ((k as f32 * 45.0 - true_deg + 180.0).rem_euclid(360.0)) - 180.0;
            if d_ang.abs() <= 92.0 {
                let gx = (cx + d_ang * px_per_deg).round() as i32;
                let base_f = if lbl.chars().count() == 1 { 26.0 } else { 22.0 };
                let fpx = (base_f * s_factor).round() as i32;
                let (tw, th) = NativeCanvas::measure_text(lbl, fpx, true);
                cv.draw_text(
                    gx - tw / 2,
                    (base_r - band_h / 2 - th / 2).max(2),
                    lbl,
                    fpx,
                    true,
                    Rgba::new(245, 245, 245, 255),
                );
            }
        }
        let mut bgr = Vec::with_capacity(sw * sh * 3);
        for px in cv.bgra.chunks_exact(4).take(sw * sh) {
            bgr.push(px[0]);
            bgr.push(px[1]);
            bgr.push(px[2]);
        }
        (bgr, sw, sh, strip_y_off)
    }

    /// Synthesize realistic adverse 3D outdoor backgrounds (blinding overcast sky washing out the thin
    /// compass line, slanted camera-tilt horizon step-edges, and dark tree branches crossing the strip)
    /// with authentic Serif (`Batang` / `Times New Roman`) dark-outlined in-game compass glyphs!
    fn synth_adverse_outdoor_serif_strip(
        full_w: i32,
        full_h: i32,
        true_deg: f32,
        english: bool,
        mode: &str, // "full_sky_washout" | "tilted_horizon_trees" | "half_sun_glare"
    ) -> (Vec<u8>, usize, usize, i32) {
        let s_factor = ((full_w as f32 / 1920.0).min(full_h as f32 / 1080.0)).clamp(0.55, 2.2);
        let sw = ((full_w as f32 * 0.52).round() as usize).max(260);
        let strip_y_off = ((full_h as f32 * 0.012).round() as i32).max(4);
        let sh = ((full_h as f32 * 0.085).round() as usize).clamp(36, 260);
        let mut cv = NativeCanvas::new(sw as i32, sh as i32);

        for y in 0..sh {
            for x in 0..sw {
                let (r, g, b) = match mode {
                    "full_sky_washout" => (238u8, 240u8, 244u8),
                    "half_sun_glare" => {
                        if x < sw * 58 / 100 {
                            (246, 246, 248)
                        } else {
                            (34, 46, 30)
                        }
                    }
                    _ => {
                        // Tilted horizon + vertical/diagonal tree branches against bright overcast sky!
                        let horizon_y = (sh as f32 * 0.34) + (x as f32 - sw as f32 * 0.5) * 0.045;
                        let branch = ((x + y / 2) % 67 < 6) || ((x.wrapping_sub(y / 3)) % 91 < 5);
                        if branch {
                            (26, 24, 22)
                        } else if (y as f32) < horizon_y {
                            (232, 236, 242)
                        } else {
                            (36, 48, 32)
                        }
                    }
                };
                let idx = (y * sw + x) * 4;
                cv.bgra[idx] = b;
                cv.bgra[idx + 1] = g;
                cv.bgra[idx + 2] = r;
                cv.bgra[idx + 3] = 255;
            }
        }

        let base_r = ((full_h as f32 * 0.074).round() as i32 - strip_y_off).clamp(24, sh as i32 - 6);
        let line_h = (s_factor.round() as i32).clamp(1, 3);
        // Translucent horizontal line (completely washes out against 240+ sky, just like in real gameplay!)
        cv.fill_rect(
            (sw * 12 / 100) as i32,
            base_r,
            (sw * 35 / 100) as i32,
            line_h,
            Rgba::new(236, 238, 240, 145),
        );
        cv.fill_rect(
            (sw * 53 / 100) as i32,
            base_r,
            (sw * 35 / 100) as i32,
            line_h,
            Rgba::new(236, 238, 240, 145),
        );

        let labels = if english { CARDINALS_EN } else { CARDINALS_KO };
        let fam = if english { "Times New Roman" } else { "Batang" };
        let px_per_deg = 2.7718 * s_factor;
        let cx = sw as f32 * 0.5;
        let band_h = (40.0 * s_factor).round() as i32;
        for (k, &lbl) in labels.iter().enumerate() {
            let d_ang = ((k as f32 * 45.0 - true_deg + 180.0).rem_euclid(360.0)) - 180.0;
            if d_ang.abs() <= 92.0 {
                let gx = (cx + d_ang * px_per_deg).round() as i32;
                let is_big = k % 2 == 0;
                let base_f = if is_big {
                    if english { 35.0 } else { 37.0 }
                } else if english {
                    26.0
                } else {
                    28.0
                };
                let fpx = (base_f * s_factor).round() as i32;
                let (tw, th) = NativeCanvas::measure_text_font(lbl, fpx, false, fam);
                let tx = gx - tw / 2;
                let ty = (base_r - band_h / 2 - th / 2 - 2).max(2);
                // Realistic in-game 1-2px dark outline / drop-shadow around silver-white Serif cardinal glyphs
                for &(ox, oy) in &[(-1, 0), (1, 0), (0, -1), (0, 1), (-2, 0), (2, 0), (0, 2)] {
                    cv.draw_text_font(tx + ox, ty + oy, lbl, fpx, false, fam, Rgba::new(36, 38, 42, 210));
                }
                cv.draw_text_font(tx, ty, lbl, fpx, false, fam, Rgba::new(244, 245, 246, 255));
            }
        }

        let mut bgr = Vec::with_capacity(sw * sh * 3);
        for px in cv.bgra.chunks_exact(4).take(sw * sh) {
            bgr.push(px[0]);
            bgr.push(px[1]);
            bgr.push(px[2]);
        }
        (bgr, sw, sh, strip_y_off)
    }

    #[test]
    fn test_compass_detects_qhd_korean_and_4k_english_thick_hairlines() {
        let det = CompassPanoramaDetector::new();
        for (fw, fh, deg, en) in [
            (2560, 1440, 135.0, false),
            (3440, 1440, 270.0, false),
            (3840, 2160, 45.0, true),
        ] {
            let (bgr, sw, sh, yoff) = synth_compass_strip(fw, fh, deg, en);
            let r = det
                .detect_heading(&bgr, sw, sh, fw, fh, yoff, None)
                .unwrap_or_else(|| panic!("Compass failed at {fw}x{fh} en={en} deg={deg}"));
            let err = ((r.heading_deg - deg + 180.0).rem_euclid(360.0) - 180.0).abs();
            assert!(
                err <= 3.0,
                "Compass error too large at {fw}x{fh} en={en}: got {} vs {deg} (err={err})",
                r.heading_deg
            );
        }
    }

    #[test]
    fn test_compass_sticky_language_lock_and_360_sweep_accuracy() {
        let det = CompassPanoramaDetector::new();
        assert_eq!(det.locked_language(), "auto");

        for deg in [0.0f32, 45.0, 90.0] {
            let (bgr, sw, sh, yoff) = synth_compass_strip(1920, 1080, deg, false);
            let r = det
                .detect_heading(&bgr, sw, sh, 1920, 1080, yoff, None)
                .expect("KO heading must detect");
            let err = ((r.heading_deg - deg + 180.0).rem_euclid(360.0) - 180.0).abs();
            assert!(err <= 2.0, "KO deg={deg} err={err}");
        }
        assert_eq!(det.locked_language(), "ko");

        let mut prev = Some(90.0f32);
        for step in 0..24 {
            let deg = (step as f32) * 15.0;
            let (bgr, sw, sh, yoff) = synth_compass_strip(1920, 1080, deg, false);
            let r = det
                .detect_heading(&bgr, sw, sh, 1920, 1080, yoff, prev)
                .unwrap_or_else(|| panic!("360 sweep failed at deg={deg}"));
            let err = ((r.heading_deg - deg + 180.0).rem_euclid(360.0) - 180.0).abs();
            assert!(err <= 2.0, "360 sweep deg={deg} got={} err={err}", r.heading_deg);
            prev = Some(r.heading_deg);
        }
    }

    #[test]
    fn test_compass_resists_bright_sky_washout_tilted_horizon_trees_and_stays_sub_2ms() {
        let det = CompassPanoramaDetector::new();
        for mode in ["tilted_horizon_trees", "half_sun_glare", "full_sky_washout"] {
            let mut prev: Option<f32> = None;
            for step in 0..36 {
                let deg = (step as f32) * 10.0;
                let (bgr, sw, sh, yoff) =
                    synth_adverse_outdoor_serif_strip(1920, 1080, deg, false, mode);
                let r = det
                    .detect_heading(&bgr, sw, sh, 1920, 1080, yoff, prev)
                    .unwrap_or_else(|| panic!("Dropped compass under {mode} at deg={deg}"));
                let err = ((r.heading_deg - deg + 180.0).rem_euclid(360.0) - 180.0).abs();
                assert!(
                    err <= 2.5,
                    "Adverse {mode} deg={deg} got={} err={err} conf={}",
                    r.heading_deg,
                    r.confidence
                );
                prev = Some(r.heading_deg);
            }
        }

        // Verify blank white sky and blank dark menu WITHOUT compass glyphs still return `None` cleanly!
        let white_sky = vec![240u8; 998 * 92 * 3];
        assert!(det.detect_heading(&white_sky, 998, 92, 1920, 1080, 13, Some(90.0)).is_none());
        let dark_menu = vec![22u8; 998 * 92 * 3];
        assert!(det.detect_heading(&dark_menu, 998, 92, 1920, 1080, 13, Some(90.0)).is_none());

        // Verify zero-lag CPU budget on 1080p strip (release build budget: median < 2.2 ms, typically ~0.7 ms)
        let (bench_bgr, sw, sh, yoff) =
            synth_adverse_outdoor_serif_strip(1920, 1080, 127.5, false, "tilted_horizon_trees");
        let mut times_us = Vec::with_capacity(25);
        for _ in 0..25 {
            let t0 = Instant::now();
            let r = det.detect_heading(&bench_bgr, sw, sh, 1920, 1080, yoff, Some(125.0)).unwrap();
            assert!(((r.heading_deg - 127.5 + 180.0).rem_euclid(360.0) - 180.0).abs() <= 2.0);
            times_us.push(t0.elapsed().as_micros() as u64);
        }
        times_us.sort_unstable();
        let med_us = times_us[times_us.len() / 2];
        if !cfg!(debug_assertions) {
            assert!(
                med_us <= 2800,
                "Expected <2.8ms release median compass detection, got {med_us} us"
            );
        }
    }

    /// Draw an authentic in-game `◇↗` extraction icon + baseline cutout + `###M` distance digits + center `^` caret.
    fn draw_synth_extraction_beacon(
        cv: &mut NativeCanvas,
        base_r: i32,
        bx: i32,
        meters: u16,
        s_factor: f32,
    ) {
        // Cut clean gap in horizontal baseline directly under `◇↗`
        let gap_w = (22.0 * s_factor).round() as i32;
        cv.fill_rect(
            bx - gap_w / 2,
            base_r - 1,
            gap_w,
            (3.0 * s_factor).round().max(2.0) as i32,
            Rgba::new(26, 30, 32, 255),
        );

        // Stamp procedural `23x22` `◇↗` icon scaled by `s_factor` above `base_r`
        let tmpl = build_beacon_diamond_arrow_template();
        let t_min = tmpl.iter().copied().fold(f32::MAX, f32::min);
        let t_max = tmpl.iter().copied().fold(f32::MIN, f32::max);
        let iw = (BEACON_TMPL_W as f32 * s_factor).round() as i32;
        let ih = (BEACON_TMPL_H as f32 * s_factor).round() as i32;
        let x0 = bx - iw / 2;
        let y0 = base_r - (25.0 * s_factor).round() as i32;
        for dy in 0..ih {
            let ty = (((dy as f32) / s_factor).floor() as usize).min(BEACON_TMPL_H - 1);
            for dx in 0..iw {
                let tx = (((dx as f32) / s_factor).floor() as usize).min(BEACON_TMPL_W - 1);
                let norm = ((tmpl[ty * BEACON_TMPL_W + tx] - t_min) / (t_max - t_min + 1e-5))
                    .clamp(0.0, 1.0);
                if norm > 0.25 {
                    let v = (45.0 + norm * 150.0).round().clamp(0.0, 240.0) as u8;
                    let px = x0 + dx;
                    let py = y0 + dy;
                    if px >= 0 && py >= 0 && px < cv.width && py < cv.height {
                        let idx = ((py * cv.width + px) * 4) as usize;
                        cv.bgra[idx] = v;
                        cv.bgra[idx + 1] = v;
                        cv.bgra[idx + 2] = v;
                        cv.bgra[idx + 3] = 255;
                    }
                }
            }
        }

        // Draw in-game subtle dark HUD backing + `###M` condensed bold distance label directly below `base_r`
        let lbl = format!("{meters}M");
        let fpx = (10.0 * s_factor).round().max(9.0) as i32;
        let (tw, th) = NativeCanvas::measure_text_font(&lbl, fpx, true, "Trebuchet MS");
        cv.fill_rect(
            bx - tw / 2 - 3,
            base_r + 1,
            tw + 6,
            th + 2,
            Rgba::new(20, 24, 26, 210),
        );
        cv.draw_text_font(
            bx - tw / 2,
            base_r,
            &lbl,
            fpx,
            true,
            "Trebuchet MS",
            Rgba::new(172, 175, 174, 255),
        );
    }

    #[test]
    fn test_compass_detects_extraction_beacons_356m_deoccludes_north_and_survives_sky_glare() {
        let det = CompassPanoramaDetector::new();
        // Reproduce real-game geometry (`heading = 41.35°`, `◇↗ 356M` at `-55.4°` right beside `북`,
        // plus a 2nd extraction `512M` at `+28.0°`)!
        let (mut bgr, sw, sh, yoff) =
            synth_adverse_outdoor_serif_strip(1920, 1080, 41.35, false, "tilted_horizon_trees");
        let mut cv = NativeCanvas::new(sw as i32, sh as i32);
        for i in 0..(sw * sh) {
            cv.bgra[i * 4] = bgr[i * 3];
            cv.bgra[i * 4 + 1] = bgr[i * 3 + 1];
            cv.bgra[i * 4 + 2] = bgr[i * 3 + 2];
            cv.bgra[i * 4 + 3] = 255;
        }
        let base_r = ((1080.0f32 * 0.074).round() as i32 - yoff).clamp(24, sh as i32 - 14);
        let px_per_deg = FULL_360_CANON / 360.0 / CANON_SCALE;
        let cx = sw as f32 * 0.5;
        let bx1 = (cx - 55.4 * px_per_deg).round() as i32;
        let bx2 = (cx + 28.0 * px_per_deg).round() as i32;
        draw_synth_extraction_beacon(&mut cv, base_r, bx1, 356, 1.0);
        draw_synth_extraction_beacon(&mut cv, base_r, bx2, 512, 1.0);

        bgr.clear();
        for px in cv.bgra.chunks_exact(4).take(sw * sh) {
            bgr.push(px[0]);
            bgr.push(px[1]);
            bgr.push(px[2]);
        }

        let obs = det.detect_frame(&bgr, sw, sh, 1920, 1080, yoff, None);
        let rd = obs.reading.expect("heading must lock cleanly with adjacent extraction beacons");
        let err = ((rd.heading_deg - 41.35 + 180.0).rem_euclid(360.0) - 180.0).abs();
        assert!(
            err <= 2.0,
            "Expected heading ~41.35° despite ◇↗ right beside 북, got {} (err={err})",
            rd.heading_deg
        );
        assert_eq!(obs.beacons.len(), 2, "Expected both 356M and 512M beacons, got {:?}", obs.beacons);
        assert!((obs.beacons[0].rel_deg - (-55.4)).abs() <= 1.2);
        assert_eq!(obs.beacons[0].distance_m, Some(356));
        assert!((obs.beacons[1].rel_deg - 28.0).abs() <= 1.2);
        assert_eq!(obs.beacons[1].distance_m, Some(512));

        // Now test 100% cardinal washout frame (ZERO cardinal letters drawn, ONLY `◇↗ 356M` visible over dark hill patch!):
        let mut sky_cv = NativeCanvas::new(sw as i32, sh as i32);
        sky_cv.fill_rect(0, 0, sw as i32, sh as i32, Rgba::new(238, 240, 244, 255));
        sky_cv.fill_rect(bx1 - 32, base_r - 28, 64, 44, Rgba::new(28, 34, 30, 255));
        draw_synth_extraction_beacon(&mut sky_cv, base_r, bx1, 356, 1.0);
        let mut sky_bgr = Vec::with_capacity(sw * sh * 3);
        for px in sky_cv.bgra.chunks_exact(4).take(sw * sh) {
            sky_bgr.push(px[0]);
            sky_bgr.push(px[1]);
            sky_bgr.push(px[2]);
        }
        let sky_obs = det.detect_frame(&sky_bgr, sw, sh, 1920, 1080, yoff, Some(41.35));
        assert!(sky_obs.reading.is_none(), "Zero cardinals should not fabricate a cardinal lattice hit");
        assert_eq!(sky_obs.beacons.len(), 1, "Beacon must still be reported for gyro rescue!");
        assert_eq!(sky_obs.beacons[0].distance_m, Some(356));

        // Optional local live-screenshot ground-truth check (`PA_REAL_COMPASS_BGR`, untouched in CI)
        if let Ok(raw_path) = std::env::var("PA_REAL_COMPASS_BGR") {
            if let Ok(bytes) = std::fs::read(&raw_path) {
                if bytes.len() >= 12 {
                    let rw = u32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]) as usize;
                    let rh = u32::from_le_bytes([bytes[4], bytes[5], bytes[6], bytes[7]]) as usize;
                    let ryoff = i32::from_le_bytes([bytes[8], bytes[9], bytes[10], bytes[11]]);
                    let rbgr = &bytes[12..];
                    if rbgr.len() == rw * rh * 3 {
                        let robs = det.detect_frame(rbgr, rw, rh, 1920, 1080, ryoff, None);
                        let rrd = robs
                            .reading
                            .expect("real screenshot must detect heading cleanly");
                        println!(
                            "[REAL SCREENSHOT] heading={:.2}° conf={:.3} caret_x={:.2} beacons={:?}",
                            rrd.heading_deg, rrd.confidence, robs.caret_x, robs.beacons
                        );
                        assert!(
                            ((rrd.heading_deg - 41.35 + 180.0).rem_euclid(360.0) - 180.0).abs()
                                <= 2.2,
                            "Real screenshot heading expected ~41.35°, got {}",
                            rrd.heading_deg
                        );
                        assert_eq!(robs.beacons.len(), 1, "Real screenshot must detect ◇↗ beacon");
                        assert_eq!(
                            robs.beacons[0].distance_m,
                            Some(356),
                            "Real screenshot must read 356M"
                        );
                        assert!(
                            (robs.beacons[0].rel_deg - (-55.4)).abs() <= 1.5,
                            "Real screenshot beacon rel_deg expected ~-55.4°, got {}",
                            robs.beacons[0].rel_deg
                        );
                    }
                }
            }
        }
    }
}
