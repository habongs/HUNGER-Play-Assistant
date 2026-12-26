//! Pure-Rust 360° Top Compass Panorama Detector (~1.55 ms median on 1080p Release, Zero OCR).
//!
//! Reads top-center compass cardinal glyphs (`북 · 북동 · 동 · 남동 · 남 · 남서 · 서 · 북서`) via
//! bilateral neutral-white stroke extraction + 720-angle cosine-tapered NCC lattice vote.

use pa_compositor::canvas::{NativeCanvas, Rgba};

use crate::ops::resize_bgr_area;

const CANON_SCALE: f32 = 0.5;
const STEP_45_CANON: f32 = 62.36;
const FULL_360_CANON: f32 = STEP_45_CANON * 8.0; // 498.88 px
const GLYPH_H: usize = 20;
const GLYPH_W: usize = 28;
const CARDINALS_KO: [&str; 8] = ["북", "북동", "동", "남동", "남", "남서", "서", "북서"];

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

pub struct CompassPanoramaDetector {
    /// 8 zero-mean unit-norm `20 x 28` glyph templates packed per pixel `[f32; 8]` for cache-local SIMD dot product
    packed_glyphs: Vec<[f32; 8]>,
}

impl Default for CompassPanoramaDetector {
    fn default() -> Self {
        Self::new()
    }
}

impl CompassPanoramaDetector {
    pub fn new() -> Self {
        let mut ko_glyphs = Vec::with_capacity(8);
        for lbl in CARDINALS_KO {
            let mut cv = NativeCanvas::new(GLYPH_W as i32, GLYPH_H as i32);
            let font_px = if lbl.chars().count() == 1 { 13 } else { 11 };
            let (tw, th) = NativeCanvas::measure_text(lbl, font_px, true);
            let tx = ((GLYPH_W as i32 - tw) / 2).max(1);
            let ty = ((GLYPH_H as i32 - th) / 2).max(1);
            cv.draw_text(tx, ty, lbl, font_px, true, Rgba::new(255, 255, 255, 255));

            let mut v = Vec::with_capacity(GLYPH_W * GLYPH_H);
            for i in 0..(GLYPH_W * GLYPH_H) {
                v.push(cv.bgra[i * 4 + 3] as f32);
            }
            let mean = v.iter().sum::<f32>() / (v.len() as f32);
            let mut sq = 0.0f32;
            for x in &mut v {
                *x -= mean;
                sq += (*x) * (*x);
            }
            let inv = 1.0 / sq.sqrt().max(1e-3);
            for x in &mut v {
                *x *= inv;
            }
            ko_glyphs.push(v);
        }
        let mut packed_glyphs = vec![[0.0f32; 8]; GLYPH_W * GLYPH_H];
        for (px_i, slot) in packed_glyphs.iter_mut().enumerate() {
            for k in 0..8 {
                slot[k] = ko_glyphs[k][px_i];
            }
        }
        Self { packed_glyphs }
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
        let s_factor = (full_h as f32 / 1080.0).clamp(0.55, 2.2);

        // 1. Bilateral vertical-ridge horizontal compass line detector
        let y0 = ((full_h as f32 * 0.055).round() as i32 - strip_y_offset).max(0) as usize;
        let y1 = (((full_h as f32 * 0.089).round() as i32 - strip_y_offset).max(y0 as i32 + 8) as usize).min(sh);
        let lx0 = (sw * 15) / 100;
        let lx1 = ((sw * 85) / 100).max(lx0 + 40).min(sw);
        if y1.saturating_sub(y0) < 6 || lx1.saturating_sub(lx0) < 40 {
            return None;
        }

        let mut best_r = 0usize;
        let mut peak_line = -1.0f32;
        let mut best_cov = 0.0f32;
        let span_w = lx1 - lx0;
        for r in (y0 + 2)..(y1 - 2) {
            let mut sum = 0.0f32;
            let mut hits = 0usize;
            for x in lx0..lx1 {
                let g_c = strip_bgr[(r * sw + x) * 3 + 1] as f32;
                let g_up = strip_bgr[((r - 2) * sw + x) * 3 + 1] as f32;
                let g_dn = strip_bgr[((r + 2) * sw + x) * 3 + 1] as f32;
                let ridge = (g_c - g_up).min(g_c - g_dn);
                sum += ridge;
                if ridge > 4.5 {
                    hits += 1;
                }
            }
            let mean_r = sum / (span_w as f32);
            if mean_r > peak_line {
                peak_line = mean_r;
                best_r = r;
                best_cov = hits as f32 / (span_w as f32);
            }
        }
        if peak_line < 7.0 || best_cov < 0.36 {
            return None;
        }
        let baseline_y = strip_y_offset + best_r as i32;

        // 2. Crop glyph band right above baseline_y & downsample to 0.5x canonical scale
        let band_h = ((38.0 * s_factor).round() as usize).clamp(18, best_r);
        let band_y0 = best_r.saturating_sub(band_h);
        let band_slice = &strip_bgr[(band_y0 * sw * 3)..(best_r * sw * 3)];

        let target_w = ((sw as f32 / s_factor) * CANON_SCALE).round() as usize;
        let target_h = GLYPH_H + 4;
        if target_w <= GLYPH_W + 8 {
            return None;
        }
        let canon_bgr = resize_bgr_area(band_slice, sw, band_h, target_w, target_h);

        // Extract neutral silver-white bilateral stroke intensity
        let mut ridge_img = vec![0.0f32; target_w * target_h];
        for y in 0..target_h {
            for x in 0..target_w {
                let o = (y * target_w + x) * 3;
                let b = canon_bgr[o] as f32;
                let g = canon_bgr[o + 1] as f32;
                let r = canon_bgr[o + 2] as f32;
                let cmin = b.min(g.min(r));
                let cmax = b.max(g.max(r));
                let neu = (cmin - 0.65 * (cmax - cmin)).max(0.0);
                ridge_img[y * target_w + x] = neu;
            }
        }

        // Precompute sliding `(GLYPH_H x GLYPH_W)` NCC strictly within the voting reach (`x_lo..x_hi`)
        let nx = target_w - GLYPH_W;
        let ny = (target_h - GLYPH_H).max(1);
        let cx_c = target_w as f32 * 0.5;
        let px_per_deg_c = FULL_360_CANON / 360.0;
        let max_off = (cx_c - GLYPH_W as f32 * 0.5).min(86.0 * px_per_deg_c);
        let x_lo = ((cx_c - max_off - GLYPH_W as f32 * 0.5).floor() as isize - 1).max(0) as usize;
        let x_hi = (((cx_c + max_off - GLYPH_W as f32 * 0.5).ceil() as isize + 2).max(0) as usize)
            .min(nx);
        let mut ncc_x = vec![[0.0f32; 8]; nx];

        for xi in x_lo..x_hi {
            let mut max_k = [-0.1f32; 8];
            for yi in 0..ny {
                let mut win = [0.0f32; GLYPH_W * GLYPH_H];
                let mut sum = 0.0f32;
                for gy in 0..GLYPH_H {
                    let row_off = (yi + gy) * target_w + xi;
                    let win_off = gy * GLYPH_W;
                    for gx in 0..GLYPH_W {
                        let val = ridge_img[row_off + gx];
                        win[win_off + gx] = val;
                        sum += val;
                    }
                }
                let mean = sum / ((GLYPH_W * GLYPH_H) as f32);
                let mut sq = 0.0f32;
                for v in &mut win {
                    *v -= mean;
                    sq += (*v) * (*v);
                }
                let std = sq.sqrt();
                if std < 12.0 {
                    continue;
                }
                let inv = 1.0 / std;
                let mut dots = [0.0f32; 8];
                for (&w_val, g8) in win.iter().zip(self.packed_glyphs.iter()) {
                    for k in 0..8 {
                        dots[k] += w_val * g8[k];
                    }
                }
                for k in 0..8 {
                    let dot = dots[k] * inv;
                    if dot > max_k[k] {
                        max_k[k] = dot;
                    }
                }
            }
            ncc_x[xi] = max_k;
        }

        // 720-candidate (0.5° step) lattice vote

        let mut best_bi = 0usize;
        let mut best_score = -1.0f32;
        let mut best_raw = -1.0f32;

        for bi in 0..720usize {
            let cand_deg = bi as f32 * 0.5;
            let mut w_sum = 0.0f32;
            let mut v_sum = 0.0f32;
            for k in 0..8 {
                let k_deg = k as f32 * 45.0;
                let d_ang = ((k_deg - cand_deg + 180.0).rem_euclid(360.0)) - 180.0;
                let gx = cx_c + d_ang * px_per_deg_c;
                if (gx - cx_c).abs() <= max_off {
                    let xi = (gx - GLYPH_W as f32 * 0.5).round() as isize;
                    if xi >= 0 && (xi as usize) < nx {
                        let w = (((gx - cx_c) / max_off.max(1.0)).clamp(-1.0, 1.0)
                            * (std::f32::consts::PI * 0.40))
                            .cos();
                        v_sum += ncc_x[xi as usize][k] * w;
                        w_sum += w;
                    }
                }
            }
            if w_sum > 1e-3 {
                let raw = v_sum / w_sum;
                if raw > best_raw {
                    best_raw = raw;
                }
                let prior = if let Some(prev) = prev_heading {
                    let d = ((cand_deg - prev + 180.0).rem_euclid(360.0)) - 180.0;
                    0.06 * (-((d / 28.0).powi(2))).exp()
                } else {
                    0.0
                };
                let sc = raw + prior;
                if sc > best_score {
                    best_score = sc;
                    best_bi = bi;
                }
            }
        }

        if best_raw < 0.14 {
            return None;
        }
        let heading = (best_bi as f32 * 0.5).rem_euclid(360.0);
        let _ = full_w;
        Some(NativeCompassReading {
            heading_deg: heading,
            cardinal_ko: heading_to_cardinal_ko(heading),
            confidence: best_raw,
            baseline_y,
            px_per_deg: 2.7718 * s_factor,
        })
    }
}
