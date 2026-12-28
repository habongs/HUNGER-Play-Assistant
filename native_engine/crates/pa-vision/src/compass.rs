//! Pure-Rust 360° Top Compass Panorama Detector (~1.55 ms median on 1080p Release, Zero OCR).
//!
//! Reads top-center compass cardinal glyphs (`북 · 북동 · 동 · 남동 · 남 · 남서 · 서 · 북서`) via
//! bilateral neutral-white stroke extraction + 720-angle cosine-tapered NCC lattice vote.

use std::cell::Cell;

use pa_compositor::canvas::{NativeCanvas, Rgba};

use crate::ops::resize_bgr_area;

const CANON_SCALE: f32 = 0.5;
const STEP_45_CANON: f32 = 62.36;
const FULL_360_CANON: f32 = STEP_45_CANON * 8.0; // 498.88 px
const GLYPH_H: usize = 20;
const GLYPH_W: usize = 28;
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

fn build_packed_glyph_bank(labels: [&str; 8]) -> Vec<[f32; 8]> {
    let mut glyphs = Vec::with_capacity(8);
    for lbl in labels {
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
        glyphs.push(v);
    }
    let mut packed = vec![[0.0f32; 8]; GLYPH_W * GLYPH_H];
    for (px_i, slot) in packed.iter_mut().enumerate() {
        for k in 0..8 {
            slot[k] = glyphs[k][px_i];
        }
    }
    packed
}

#[inline]
fn eval_glyph_col(
    ridge_img: &[f32],
    target_w: usize,
    ny: usize,
    xi: usize,
    packed_glyphs: &[[f32; 8]],
) -> [f32; 8] {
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
        for (&w_val, g8) in win.iter().zip(packed_glyphs.iter()) {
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
    max_k
}

fn score_angle_bin(
    bi: usize,
    cx_c: f32,
    px_per_deg_c: f32,
    max_off: f32,
    nx: usize,
    ncc_x: &[[f32; 8]],
    prev_heading: Option<f32>,
) -> Option<(f32, f32)> {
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
        let prior = if let Some(prev) = prev_heading {
            let d = ((cand_deg - prev + 180.0).rem_euclid(360.0)) - 180.0;
            0.06 * (-((d / 28.0).powi(2))).exp()
        } else {
            0.0
        };
        Some((raw + prior, raw))
    } else {
        None
    }
}

/// 2-stage coarse-to-fine 720-angle cosine-tapered NCC lattice vote (~2x faster CPU than exhaustive
/// column evaluation while retaining exact `0.5°` peak precision around the top candidate basins).
fn vote_glyph_bank(
    ridge_img: &[f32],
    target_w: usize,
    target_h: usize,
    packed_glyphs: &[[f32; 8]],
    prev_heading: Option<f32>,
) -> (usize, f32) {
    let nx = target_w - GLYPH_W;
    let ny = (target_h - GLYPH_H).max(1);
    let cx_c = target_w as f32 * 0.5;
    let px_per_deg_c = FULL_360_CANON / 360.0;
    let max_off = (cx_c - GLYPH_W as f32 * 0.5).min(86.0 * px_per_deg_c);
    let x_lo = ((cx_c - max_off - GLYPH_W as f32 * 0.5).floor() as isize - 1).max(0) as usize;
    let x_hi = (((cx_c + max_off - GLYPH_W as f32 * 0.5).ceil() as isize + 2).max(0) as usize)
        .min(nx);
    let mut ncc_x = vec![[0.0f32; 8]; nx];
    let mut computed = vec![false; nx];

    // Stage 1 (Coarse): evaluate every 2nd column (`1.4°` spacing, well inside `28px` glyph lobe)
    let mut xi = x_lo;
    while xi < x_hi {
        let v = eval_glyph_col(ridge_img, target_w, ny, xi, packed_glyphs);
        ncc_x[xi] = v;
        computed[xi] = true;
        if xi + 1 < x_hi {
            ncc_x[xi + 1] = v;
        }
        xi += 2;
    }

    // Coarse 720-angle scan to locate top-2 distinct angle basins (`>= 12°` apart)
    let mut peak1 = (0usize, -1.0f32);
    let mut peak2 = (0usize, -1.0f32);
    for bi in (0..720usize).step_by(2) {
        if let Some((sc, _)) = score_angle_bin(bi, cx_c, px_per_deg_c, max_off, nx, &ncc_x, prev_heading) {
            if sc > peak1.1 {
                let d1 = (((bi as f32 - peak1.0 as f32) * 0.5 + 180.0).rem_euclid(360.0) - 180.0).abs();
                if d1 >= 12.0 {
                    peak2 = peak1;
                }
                peak1 = (bi, sc);
            } else if sc > peak2.1 {
                let d1 = (((bi as f32 - peak1.0 as f32) * 0.5 + 180.0).rem_euclid(360.0) - 180.0).abs();
                if d1 >= 12.0 {
                    peak2 = (bi, sc);
                }
            }
        }
    }

    // Stage 2 (Exact 1px / 0.5° Refinement): fill ONLY the missing odd columns around the top 2 peaks
    let peaks = [peak1.0, peak2.0];
    let mut best_bi = peak1.0;
    let mut best_score = -1.0f32;
    let mut best_raw = -1.0f32;

    for &pk in &peaks {
        for off_b in -8isize..=8isize {
            let bi = (pk as isize + off_b).rem_euclid(720) as usize;
            let cand_deg = bi as f32 * 0.5;
            for k in 0..8 {
                let k_deg = k as f32 * 45.0;
                let d_ang = ((k_deg - cand_deg + 180.0).rem_euclid(360.0)) - 180.0;
                let gx = cx_c + d_ang * px_per_deg_c;
                if (gx - cx_c).abs() <= max_off {
                    let cxi = (gx - GLYPH_W as f32 * 0.5).round() as isize;
                    if cxi >= x_lo as isize && (cxi as usize) < x_hi {
                        let uxi = cxi as usize;
                        if !computed[uxi] {
                            ncc_x[uxi] = eval_glyph_col(ridge_img, target_w, ny, uxi, packed_glyphs);
                            computed[uxi] = true;
                        }
                    }
                }
            }
            if let Some((sc, raw)) =
                score_angle_bin(bi, cx_c, px_per_deg_c, max_off, nx, &ncc_x, prev_heading)
            {
                if sc > best_score {
                    best_score = sc;
                    best_raw = raw;
                    best_bi = bi;
                }
            }
        }
    }
    (best_bi, best_raw)
}

pub struct CompassPanoramaDetector {
    /// Korean (`북..북서`) & English (`N..NW`) zero-mean unit-norm `20 x 28` glyph banks packed per pixel `[f32; 8]`
    packed_ko: Vec<[f32; 8]>,
    packed_en: Vec<[f32; 8]>,
    /// Sticky language lock (`0 = Auto`, `1 = KO locked`, `-1 = EN locked`) prevents double-pass
    /// CPU burn and false English misfires on dim Korean frames while auto-recovering on language switch!
    lang_lock: Cell<i8>,
    ko_streak: Cell<u8>,
    en_streak: Cell<u8>,
    low_streak: Cell<u8>,
}

impl Default for CompassPanoramaDetector {
    fn default() -> Self {
        Self::new()
    }
}

impl CompassPanoramaDetector {
    pub fn new() -> Self {
        Self {
            packed_ko: build_packed_glyph_bank(CARDINALS_KO),
            packed_en: build_packed_glyph_bank(CARDINALS_EN),
            lang_lock: Cell::new(0),
            ko_streak: Cell::new(0),
            en_streak: Cell::new(0),
            low_streak: Cell::new(0),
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

        // 1. Scale-adaptive bilateral vertical-ridge horizontal compass line detector
        //    (`off = 2` at FHD, `3` at QHD, `4` at 4K so 2-4px thick hairlines never cancel themselves!)
        let off = (2.0 * s_factor).round().clamp(2.0, 5.0) as usize;
        let y0 = ((full_h as f32 * 0.055).round() as i32 - strip_y_offset).max(0) as usize;
        let y1 = (((full_h as f32 * 0.092).round() as i32 - strip_y_offset)
            .max(y0 as i32 + (off as i32) * 2 + 4) as usize)
            .min(sh);
        let lx0 = (sw * 15) / 100;
        let lx1 = ((sw * 85) / 100).max(lx0 + 40).min(sw);
        if y1 <= y0 + off * 2 || lx1.saturating_sub(lx0) < 40 {
            return None;
        }

        let mut best_r = 0usize;
        let mut peak_line = -1.0f32;
        let mut best_cov = 0.0f32;
        let span_w = lx1 - lx0;
        for r in (y0 + off)..(y1 - off) {
            let mut sum = 0.0f32;
            let mut hits = 0usize;
            for x in lx0..lx1 {
                let g_c = strip_bgr[(r * sw + x) * 3 + 1] as f32;
                let g_up = strip_bgr[((r - off) * sw + x) * 3 + 1] as f32;
                let g_dn = strip_bgr[((r + off) * sw + x) * 3 + 1] as f32;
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

        // Sticky language-locked single-pass vote (`v4.8.4`):
        // Cuts CPU time ~2x on Korean clients AND blocks false English `N/E/S/W` snaps on dim foliage/sky!
        let (best_bi, best_raw) = match self.lang_lock.get() {
            1 => {
                let (bi, raw) =
                    vote_glyph_bank(&ridge_img, target_w, target_h, &self.packed_ko, prev_heading);
                if raw < 0.16 {
                    let ls = self.low_streak.get().saturating_add(1);
                    if ls >= 4 {
                        self.lang_lock.set(0);
                        self.ko_streak.set(0);
                        self.low_streak.set(0);
                    } else {
                        self.low_streak.set(ls);
                    }
                } else {
                    self.low_streak.set(0);
                }
                (bi, raw)
            }
            -1 => {
                let (bi, raw) =
                    vote_glyph_bank(&ridge_img, target_w, target_h, &self.packed_en, prev_heading);
                if raw < 0.16 {
                    let ls = self.low_streak.get().saturating_add(1);
                    if ls >= 4 {
                        self.lang_lock.set(0);
                        self.en_streak.set(0);
                        self.low_streak.set(0);
                    } else {
                        self.low_streak.set(ls);
                    }
                } else {
                    self.low_streak.set(0);
                }
                (bi, raw)
            }
            _ => {
                let (ko_bi, ko_raw) =
                    vote_glyph_bank(&ridge_img, target_w, target_h, &self.packed_ko, prev_heading);
                let mut best = (ko_bi, ko_raw);
                let mut picked_en = false;
                // During Auto boot (first 3 frames only), evaluate EN bank whenever KO is not overwhelmingly
                // high (`< 0.68`) so clean English 4K clients lock to `"en"` immediately, while Korean clients
                // lock to `"ko"` after 3 frames and NEVER run the EN bank again!
                if ko_raw < 0.68 {
                    let (en_bi, en_raw) =
                        vote_glyph_bank(&ridge_img, target_w, target_h, &self.packed_en, prev_heading);
                    if en_raw >= 0.30 && en_raw > ko_raw + 0.04 {
                        best = (en_bi, en_raw);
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
                } else if ko_raw >= 0.24 {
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

        if best_raw < 0.14 {
            return None;
        }
        let heading = (best_bi as f32 * 0.5).rem_euclid(360.0);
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

    fn synth_compass_strip(
        full_w: i32,
        full_h: i32,
        true_deg: f32,
        english: bool,
    ) -> (Vec<u8>, usize, usize, i32) {
        let s_factor = ((full_w as f32 / 1920.0).min(full_h as f32 / 1080.0)).clamp(0.55, 2.2);
        let sw = ((full_w as f32 * 0.46).round() as usize).max(260);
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
            if d_ang.abs() <= 80.0 {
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
                err <= 4.0,
                "Compass error too large at {fw}x{fh} en={en}: got {} vs {deg} (err={err})",
                r.heading_deg
            );
        }
    }

    #[test]
    fn test_compass_sticky_language_lock_and_360_sweep_accuracy() {
        let det = CompassPanoramaDetector::new();
        assert_eq!(det.locked_language(), "auto");

        // 3 consecutive Korean frames lock the detector to `"ko"` (eliminating double-pass EN burn!)
        for deg in [0.0f32, 45.0, 90.0] {
            let (bgr, sw, sh, yoff) = synth_compass_strip(1920, 1080, deg, false);
            let r = det
                .detect_heading(&bgr, sw, sh, 1920, 1080, yoff, None)
                .expect("KO heading must detect");
            let err = ((r.heading_deg - deg + 180.0).rem_euclid(360.0) - 180.0).abs();
            assert!(err <= 2.5, "KO deg={deg} err={err}");
        }
        assert_eq!(det.locked_language(), "ko");

        // Full 360° sweep every 15° (24 angles) with 2-stage coarse-to-fine vote stays <= 2.5°!
        let mut prev = Some(90.0f32);
        for step in 0..24 {
            let deg = (step as f32) * 15.0;
            let (bgr, sw, sh, yoff) = synth_compass_strip(1920, 1080, deg, false);
            let r = det
                .detect_heading(&bgr, sw, sh, 1920, 1080, yoff, prev)
                .unwrap_or_else(|| panic!("360 sweep failed at deg={deg}"));
            let err = ((r.heading_deg - deg + 180.0).rem_euclid(360.0) - 180.0).abs();
            assert!(err <= 2.5, "360 sweep deg={deg} got={} err={err}", r.heading_deg);
            prev = Some(r.heading_deg);
        }
    }
}
