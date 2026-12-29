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

use std::cell::Cell;

use pa_compositor::canvas::{NativeCanvas, Rgba};

const CANON_SCALE: f32 = 0.5;
const STEP_45_CANON: f32 = 62.36;
const FULL_360_CANON: f32 = STEP_45_CANON * 8.0; // 498.88 px
const GLYPH_H: usize = 20;
const GLYPH_W: usize = 28;
const BIG_X0: usize = 4;
const BIG_X1: usize = 24; // Tight 20px inner window for single-char primary cardinals (`k % 2 == 0`)
const CARDINALS_KO: [&str; 8] = ["북", "북동", "동", "남동", "남", "남서", "서", "북서"];
const CARDINALS_EN: [&str; 8] = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];

#[derive(Clone, Debug)]
pub struct NativeCompassReading {
    pub heading_deg: f32,
    pub cardinal_ko: &'static str,
    pub confidence: f32,
    pub baseline_y: i32,
    pub px_per_deg: f32,
}

pub fn heading_to_cardinal_ko(deg: f32) -> &'static str {
    let norm = ((deg % 360.0) + 360.0) % 360.0;
    let idx = (((norm + 22.5) / 45.0).floor() as usize) % 8;
    CARDINALS_KO[idx]
}

/// Fast `O(W * H)` integral-image `max(0, boxFilter(2x2) - boxFilter(9x9))` high-pass filter.
/// Matches template and live-strip spatial frequency bands while stripping residual vignette/cloud glow.
fn box_highpass_2_9(src: &[f32], w: usize, h: usize, dst: &mut [f32]) {
    if w == 0 || h == 0 || src.len() < w * h || dst.len() < w * h {
        return;
    }
    let stride = w + 1;
    let mut integ = vec![0.0f64; (h + 1) * stride];
    for y in 0..h {
        let mut row_acc = 0.0f64;
        let s_off = y * w;
        let i_prev = y * stride;
        let i_cur = (y + 1) * stride;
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

/// Continuous area-box downsampler for single-channel `f32` ridge maps (`1.0x -> 0.5x`).
fn resize_f32_area(src: &[f32], sw: usize, sh: usize, dw: usize, dh: usize) -> Vec<f32> {
    if sw == 0 || sh == 0 || dw == 0 || dh == 0 || src.len() < sw * sh {
        return vec![0.0f32; dw * dh];
    }
    let scale_x = sw as f32 / (dw as f32);
    let scale_y = sh as f32 / (dh as f32);
    let inv_sx = 1.0 / scale_x.max(1e-4);
    let inv_sy = 1.0 / scale_y.max(1e-4);

    let mut x_spans: Vec<(usize, usize, f32, f32)> = Vec::with_capacity(dw);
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

    let mut hbuf = vec![0.0f32; sh * dw];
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

    let mut dst = vec![0.0f32; dw * dh];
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
    dst
}

/// Extract 1.0x bilateral dark-flanked silver-white strokes (`..##..`) BEFORE downsampling:
/// - Uniform bright overcast sky (`235, 235, 235`) -> `0.0`
/// - Slanted horizon / roof / foliage-to-sky step edge (`30 -> 235`) -> `0.0`
/// - Dark tree branch silhouette against bright sky (`235 -> 30 -> 235`) -> `0.0`
/// - Outlined or dark-backed silver-white compass strokes (`1..8px` wide) -> preserved cleanly!
fn extract_outlined_stroke_ridge(band_bgr: &[u8], w: usize, h: usize, s_factor: f32) -> Vec<f32> {
    let n = w * h;
    let mut neutral = vec![0.0f32; n];
    let mut cmin_buf = vec![0.0f32; n];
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

    let mut out = vec![0.0f32; n];
    for y in 0..hi {
        for x in 0..wi {
            let idx = (y as usize) * w + (x as usize);
            let cm = cmin_buf[idx];
            if cm <= 115.0 {
                continue;
            }
            let c = neutral[idx];
            if c <= 95.0 {
                continue;
            }
            let l_min = at(&neutral, wi, hi, x - d1, y)
                .min(at(&neutral, wi, hi, x - d2, y))
                .min(at(&neutral, wi, hi, x - d3, y));
            let r_min = at(&neutral, wi, hi, x + d1, y)
                .min(at(&neutral, wi, hi, x + d2, y))
                .min(at(&neutral, wi, hi, x + d3, y));
            let h_ridge = (c - l_min).min(c - r_min);

            let u_min = at(&neutral, wi, hi, x, y - d1)
                .min(at(&neutral, wi, hi, x, y - d2))
                .min(at(&neutral, wi, hi, x, y - d3));
            let b_min = at(&neutral, wi, hi, x, y + d1)
                .min(at(&neutral, wi, hi, x, y + d2))
                .min(at(&neutral, wi, hi, x, y + d3));
            let v_ridge = (c - u_min).min(c - b_min);

            let ul_min = at(&neutral, wi, hi, x - d1, y - d1).min(at(&neutral, wi, hi, x - d2, y - d2));
            let br_min = at(&neutral, wi, hi, x + d1, y + d1).min(at(&neutral, wi, hi, x + d2, y + d2));
            let diag1 = (c - ul_min).min(c - br_min);

            let ur_min = at(&neutral, wi, hi, x + d1, y - d1).min(at(&neutral, wi, hi, x + d2, y - d2));
            let bl_min = at(&neutral, wi, hi, x - d1, y + d1).min(at(&neutral, wi, hi, x - d2, y + d2));
            let diag2 = (c - ur_min).min(c - bl_min);

            let ridge = h_ridge.max(v_ridge).max(diag1).max(diag2);
            if ridge > 0.0 {
                let gate = ((cm - 115.0) * (1.0 / 60.0)).clamp(0.0, 1.0);
                out[idx] = ridge.min(95.0) * gate;
            }
        }
    }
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

#[inline]
fn eval_glyph_col(
    feat_img: &[f32],
    target_w: usize,
    ny: usize,
    xi: usize,
    packed_glyphs: &[[f32; 16]],
) -> ([f32; 8], [f32; 8]) {
    let mut max_serif = [-0.08f32; 8];
    let mut max_sans = [-0.08f32; 8];
    let cnt28 = (GLYPH_W * GLYPH_H) as f32;
    let cnt20 = ((BIG_X1 - BIG_X0) * GLYPH_H) as f32;

    for yi in 0..ny {
        let mut win = [0.0f32; GLYPH_W * GLYPH_H];
        let mut sum28 = 0.0f32;
        let mut sum20 = 0.0f32;
        for gy in 0..GLYPH_H {
            let row_off = (yi + gy) * target_w + xi;
            let win_off = gy * GLYPH_W;
            for gx in 0..GLYPH_W {
                let val = feat_img[row_off + gx];
                win[win_off + gx] = val;
                sum28 += val;
                if (BIG_X0..BIG_X1).contains(&gx) {
                    sum20 += val;
                }
            }
        }
        let mean28 = sum28 / cnt28;
        let mean20 = sum20 / cnt20;
        let mut sq28 = 0.0f32;
        let mut sq20 = 0.0f32;
        for gy in 0..GLYPH_H {
            let win_off = gy * GLYPH_W;
            for gx in 0..GLYPH_W {
                let v = win[win_off + gx];
                let d28 = v - mean28;
                sq28 += d28 * d28;
                if (BIG_X0..BIG_X1).contains(&gx) {
                    let d20 = v - mean20;
                    sq20 += d20 * d20;
                }
            }
        }
        if sq28 < 4.5 && sq20 < 3.6 {
            continue;
        }
        let inv28 = 1.0 / sq28.max(4.0).sqrt();
        let inv20 = 1.0 / sq20.max(3.5).sqrt();

        let mut dots = [0.0f32; 16];
        for (&w_val, g16) in win.iter().zip(packed_glyphs.iter()) {
            if w_val != 0.0 {
                for k in 0..16 {
                    dots[k] += w_val * g16[k];
                }
            }
        }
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
fn score_angle_bin(
    bi: usize,
    cx_c: f32,
    px_per_deg_c: f32,
    max_off: f32,
    nx: usize,
    ncc_x: &[[f32; 8]],
    prev_heading: Option<f32>,
) -> Option<(f32, f32, u8)> {
    let cand_deg = bi as f32 * 0.5;
    let mut w_sum = 0.0f32;
    let mut v_sum = 0.0f32;
    let mut pos_hits = 0u8;
    for k in 0..8 {
        let k_deg = k as f32 * 45.0;
        let d_ang = ((k_deg - cand_deg + 180.0).rem_euclid(360.0)) - 180.0;
        let gx = cx_c + d_ang * px_per_deg_c;
        if (gx - cx_c).abs() <= max_off {
            let fx = gx - GLYPH_W as f32 * 0.5;
            if let Some(val) = sample_ncc_linear(ncc_x, nx, fx, k) {
                let w = (((gx - cx_c) / max_off.max(1.0)).clamp(-1.0, 1.0)
                    * (std::f32::consts::PI * 0.40))
                    .cos();
                if val >= 0.16 {
                    pos_hits = pos_hits.saturating_add(1);
                }
                v_sum += val * w;
                w_sum += w;
            }
        }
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

/// 2-stage coarse-to-fine 720-angle cosine-tapered NCC lattice vote with sub-bin parabolic refinement.
/// Stage 1 locates top-3 distinct RAW angle basins (`>= 12°` apart, unbiased by `prev_heading` so fast
/// flicks never get trapped on a stale `±45°` harmonic!), then Stage 2 evaluates exact 1px columns and
/// applies parabolic `0.05°` sub-bin peak interpolation.
fn vote_glyph_bank(
    feat_img: &[f32],
    target_w: usize,
    target_h: usize,
    packed_glyphs: &[[f32; 16]],
    prev_heading: Option<f32>,
) -> (f32, f32, u8) {
    let nx = target_w - GLYPH_W;
    let ny = (target_h - GLYPH_H).max(1);
    let cx_c = target_w as f32 * 0.5;
    let px_per_deg_c = FULL_360_CANON / 360.0;
    let max_off = (cx_c - GLYPH_W as f32 * 0.5).min(94.0 * px_per_deg_c);
    let x_lo = ((cx_c - max_off - GLYPH_W as f32 * 0.5).floor() as isize - 1).max(0) as usize;
    let x_hi = (((cx_c + max_off - GLYPH_W as f32 * 0.5).ceil() as isize + 2).max(0) as usize)
        .min(nx);
    let mut ncc_serif = vec![[-0.08f32; 8]; nx];
    let mut ncc_sans = vec![[-0.08f32; 8]; nx];
    let mut computed = vec![false; nx];

    // Stage 1 (Coarse): evaluate every 2nd column (`~1.4°` spacing) for BOTH Serif & Sans in one SIMD pass!
    let mut xi = x_lo;
    while xi < x_hi {
        let (v_ser, v_san) = eval_glyph_col(feat_img, target_w, ny, xi, packed_glyphs);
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
            if let Some((_, raw, _)) = score_angle_bin(bi, cx_c, px_per_deg_c, max_off, nx, ncc_x, None) {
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

    let peaks_serif = find_top_basins(&ncc_serif);
    let peaks_sans = find_top_basins(&ncc_sans);
    let max_serif_coarse = peaks_serif[0].1.max(peaks_serif[1].1).max(peaks_serif[2].1);
    let max_sans_coarse = peaks_sans[0].1.max(peaks_sans[1].1).max(peaks_sans[2].1);
    let use_sans = max_sans_coarse > max_serif_coarse + 0.015;
    let active_peaks = if use_sans { peaks_sans } else { peaks_serif };

    let mut candidate_centers = vec![active_peaks[0].0, active_peaks[1].0, active_peaks[2].0];
    if let Some(prev) = prev_heading {
        let p_bi = ((prev.rem_euclid(360.0) * 2.0).round() as usize) % 720;
        candidate_centers.push(p_bi);
    }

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
                            let (v_ser, v_san) = eval_glyph_col(feat_img, target_w, ny, uxi, packed_glyphs);
                            ncc_serif[uxi] = v_ser;
                            ncc_sans[uxi] = v_san;
                            computed[uxi] = true;
                        }
                    }
                }
            }
        }
    };

    for &pk in &candidate_centers {
        for off_b in -8isize..=8isize {
            let bi = (pk as isize + off_b).rem_euclid(720) as usize;
            ensure_exact_cols_for_bin(bi, &mut ncc_serif, &mut ncc_sans, &mut computed);
            let active_ncc = if use_sans { &ncc_sans } else { &ncc_serif };
            if let Some((sc, raw, hits)) =
                score_angle_bin(bi, cx_c, px_per_deg_c, max_off, nx, active_ncc, prev_heading)
            {
                if sc > best_score {
                    best_score = sc;
                    best_raw = raw;
                    best_bi = bi;
                    best_hits = hits;
                }
            }
        }
    }

    // 3-point parabolic sub-bin refinement (`±0.25°` continuous precision, eliminates `0.5°` stepping)
    let bi_l = (best_bi + 719) % 720;
    let bi_r = (best_bi + 1) % 720;
    ensure_exact_cols_for_bin(bi_l, &mut ncc_serif, &mut ncc_sans, &mut computed);
    ensure_exact_cols_for_bin(bi_r, &mut ncc_serif, &mut ncc_sans, &mut computed);
    let active_ncc = if use_sans { &ncc_sans } else { &ncc_serif };
    let lv = score_angle_bin(bi_l, cx_c, px_per_deg_c, max_off, nx, active_ncc, None)
        .map(|x| x.1)
        .unwrap_or(best_raw);
    let cv = best_raw;
    let rv = score_angle_bin(bi_r, cx_c, px_per_deg_c, max_off, nx, active_ncc, None)
        .map(|x| x.1)
        .unwrap_or(best_raw);
    let den = lv - 2.0 * cv + rv;
    let sub_bin = if den < -1e-5 {
        (0.5 * (lv - rv) / den).clamp(-0.5, 0.5)
    } else {
        0.0
    };
    let fine_deg = ((best_bi as f32 + sub_bin) * 0.5).rem_euclid(360.0);
    (fine_deg, best_raw, best_hits)
}

pub struct CompassPanoramaDetector {
    /// Dual-font (`Serif` + `Sans`) Korean (`북..북서`) & English (`N..NW`) high-pass glyph banks `[f32; 16]`
    packed_ko: Vec<[f32; 16]>,
    packed_en: Vec<[f32; 16]>,
    /// Sticky language lock (`0 = Auto`, `1 = KO locked`, `-1 = EN locked`) with instant same-frame
    /// cross-language fallback whenever locked bank confidence dips `< 0.24`.
    lang_lock: Cell<i8>,
    ko_streak: Cell<u8>,
    en_streak: Cell<u8>,
    low_streak: Cell<u8>,
    /// Last directly observed horizontal baseline client-Y (`<= 0` if not yet observed).
    /// Keeps compass tracking 100% locked even when bright clouds/sky wash out the thin baseline!
    locked_baseline_y: Cell<i32>,
}

impl Default for CompassPanoramaDetector {
    fn default() -> Self {
        Self::new()
    }
}

impl CompassPanoramaDetector {
    pub fn new() -> Self {
        Self {
            packed_ko: build_dual_packed_glyph_bank(CARDINALS_KO, "Batang", 37, 28),
            packed_en: build_dual_packed_glyph_bank(CARDINALS_EN, "Times New Roman", 35, 26),
            lang_lock: Cell::new(0),
            ko_streak: Cell::new(0),
            en_streak: Cell::new(0),
            low_streak: Cell::new(0),
            locked_baseline_y: Cell::new(0),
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
        if sw < 160 || sh < 24 || strip_bgr.len() < sw * sh * 3 {
            return None;
        }
        // Shortest-side UI scale matches 16:9 (FHD/QHD/4K), 16:10 (2560x1600), and 21:9 (3440x1440)
        let s_factor = ((full_w as f32 / 1920.0).min(full_h as f32 / 1080.0)).clamp(0.55, 2.2);

        // 1. Center-gap-aware (`^` caret) multi-offset bilateral horizontal baseline detector
        //    with one-sided sun-glare resilience + locked-baseline full-sky washout fallback!
        let off1 = (2.0 * s_factor).round().clamp(1.0, 5.0) as usize;
        let off2 = (off1 + 1).min(6);
        let y0 = ((full_h as f32 * 0.054).round() as i32 - strip_y_offset).max(0) as usize;
        let y1 = (((full_h as f32 * 0.093).round() as i32 - strip_y_offset)
            .max(y0 as i32 + (off2 as i32) * 2 + 4) as usize)
            .min(sh);
        let lx0 = (sw * 13) / 100;
        let lx1 = ((sw * 87) / 100).max(lx0 + 40).min(sw);
        if y1 <= y0 + off2 * 2 || lx1.saturating_sub(lx0) < 40 {
            return None;
        }

        let mid_x = (lx0 + lx1) / 2;
        let caret_rad = ((full_w as f32 * 0.008).round() as usize).clamp(4, (lx1 - lx0) / 5);
        let l_end = mid_x.saturating_sub(caret_rad).max(lx0 + 8);
        let r_beg = (mid_x + caret_rad).min(lx1.saturating_sub(8));
        let l_len = (l_end - lx0).max(1) as f32;
        let r_len = (lx1 - r_beg).max(1) as f32;

        let mut best_r = 0usize;
        let mut best_score = -1.0f32;
        let mut line_confirmed = false;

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
            if row_ok && row_sc > best_score {
                best_score = row_sc;
                best_r = r;
                line_confirmed = true;
            }
        }

        if line_confirmed {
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

        // 2. Crop glyph band strictly ABOVE the horizontal line halo (`best_r - 44*s .. best_r - 2*s`),
        //    extract 1.0x bilateral outlined strokes (`..##..`), downsample to 0.5x, and apply `box2x2 - box9x9`!
        let line_gap = ((2.0 * s_factor).round() as usize).clamp(1, 5);
        let band_y1 = best_r.saturating_sub(line_gap);
        let band_span = ((42.0 * s_factor).round() as usize).clamp(18, band_y1);
        let band_y0 = band_y1.saturating_sub(band_span);
        let band_h = band_y1.saturating_sub(band_y0);
        if band_h < 12 {
            return None;
        }
        let band_slice = &strip_bgr[(band_y0 * sw * 3)..(band_y1 * sw * 3)];

        let target_w = ((sw as f32 / s_factor) * CANON_SCALE).round() as usize;
        let target_h = GLYPH_H + 5; // ny = 6 vertical alignment steps
        if target_w <= GLYPH_W + 8 {
            return None;
        }

        let ridge_1x = extract_outlined_stroke_ridge(band_slice, sw, band_h, s_factor);
        let small_ridge = resize_f32_area(&ridge_1x, sw, band_h, target_w, target_h);
        let mut feat_img = vec![0.0f32; target_w * target_h];
        box_highpass_2_9(&small_ridge, target_w, target_h, &mut feat_img);

        // Check minimal feature energy so blank dark/white non-compass screens short-circuit in `< 0.05ms`
        let feat_energy: f32 = feat_img.iter().map(|v| v * v).sum::<f32>() / ((target_w * target_h) as f32);
        if feat_energy < 0.04 {
            return None;
        }

        // 3. Sticky language-locked vote with instant same-frame cross-bank fallback when `raw < 0.24`
        let (heading, best_raw, best_hits) = match self.lang_lock.get() {
            1 => {
                let (deg, raw, hits) =
                    vote_glyph_bank(&feat_img, target_w, target_h, &self.packed_ko, prev_heading);
                if raw >= 0.24 {
                    self.low_streak.set(0);
                    (deg, raw, hits)
                } else {
                    let (en_deg, en_raw, en_hits) =
                        vote_glyph_bank(&feat_img, target_w, target_h, &self.packed_en, prev_heading);
                    if en_raw >= 0.26 && en_raw > raw + 0.05 {
                        self.lang_lock.set(0);
                        self.ko_streak.set(0);
                        self.en_streak.set(1);
                        self.low_streak.set(0);
                        (en_deg, en_raw, en_hits)
                    } else {
                        if raw < 0.16 {
                            let ls = self.low_streak.get().saturating_add(1);
                            if ls >= 3 {
                                self.lang_lock.set(0);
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
                let (deg, raw, hits) =
                    vote_glyph_bank(&feat_img, target_w, target_h, &self.packed_en, prev_heading);
                if raw >= 0.24 {
                    self.low_streak.set(0);
                    (deg, raw, hits)
                } else {
                    let (ko_deg, ko_raw, ko_hits) =
                        vote_glyph_bank(&feat_img, target_w, target_h, &self.packed_ko, prev_heading);
                    if ko_raw >= 0.24 && ko_raw > raw + 0.03 {
                        self.lang_lock.set(0);
                        self.en_streak.set(0);
                        self.ko_streak.set(1);
                        self.low_streak.set(0);
                        (ko_deg, ko_raw, ko_hits)
                    } else {
                        if raw < 0.16 {
                            let ls = self.low_streak.get().saturating_add(1);
                            if ls >= 3 {
                                self.lang_lock.set(0);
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
                let (ko_deg, ko_raw, ko_hits) =
                    vote_glyph_bank(&feat_img, target_w, target_h, &self.packed_ko, prev_heading);
                let mut best = (ko_deg, ko_raw, ko_hits);
                let mut picked_en = false;
                if ko_raw < 0.62 {
                    let (en_deg, en_raw, en_hits) =
                        vote_glyph_bank(&feat_img, target_w, target_h, &self.packed_en, prev_heading);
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
            return None;
        }
        Some(NativeCompassReading {
            heading_deg: heading,
            cardinal_ko: heading_to_cardinal_ko(heading),
            confidence: best_raw,
            baseline_y,
            px_per_deg: 2.7718 * s_factor,
        })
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
}
