//! Pure-Rust Lighting-Resilient Fused Icon & Weapon Template Matcher
//! (`vision_v2.templates.v1` + `vision_v2.wide_templates.v1` + `slot.tooltips.v1` + `slot.icons.v1`).
//!
//! Combines:
//!   1. `6*M` Fused Unit Descriptor (`0.62` zero-mean BGR + `0.23` percentile-clamped luma gradient +
//!      `0.15` exposure-normalized opponent chroma) + `exposure_chroma_diff` tint/hue verification.
//!   2. Exhaustive scan across all learned templates (zero lossy L1 prefilter drop!).
//!   3. `±2px` sub-slot alignment shift recovery on canonical `80x80` slots for stash grid offset tolerance.
//!   4. Byte-exact 75-byte `slot_scan.signature` + `tooltip_icons.same_art` legacy memory fallback
//!      (unlocking items learned in `slot.tooltips.v1` / `slot.icons.v1` before v0.6.1!).
//!   5. Shared-scroll detection (`ID_Rec_*` / `ID_Lore_*`) so identical scroll artwork is labeled
//!      cleanly as a blueprint/recipe scroll rather than an unlearned `?` error.

use std::collections::{HashMap, HashSet};
use std::io::{Read, Write};
use std::sync::atomic::{AtomicU64, Ordering as AtomicOrdering};

use base64::engine::general_purpose::STANDARD as B64;
use base64::Engine;
use flate2::read::ZlibDecoder;
use flate2::write::ZlibEncoder;
use flate2::Compression;
use pa_db::game_pack::{IconMaskSpec, VisionSpec};
use serde::Deserialize;

use crate::ops::resize_bgr_area;

const SQ_BGR: f32 = 0.7874008;  // sqrt(0.62)
const SQ_EDGE: f32 = 0.47958315; // sqrt(0.23)
const SQ_OPP: f32 = 0.38729835;  // sqrt(0.15)
const LEGACY_MATCH_L1: i32 = 24;
const MAX_COLOR_DIFF: f32 = 19.5;

/// Compute a fast 64-bit interior perceptual difference hash (`dHash` on 9×8 interior luma)
/// for scroll row-overlap stitching even across unidentified `?` slots.
pub fn compute_slot_visual_sig64(bgr: &[u8], w: usize, h: usize) -> u64 {
    if w < 8 || h < 8 || bgr.len() < w * h * 3 {
        return 0;
    }
    let x0 = (w / 7).min(w - 1);
    let y0 = (h / 7).min(h - 1);
    let cw = (w.saturating_sub(x0 * 2)).max(4);
    let ch = (h.saturating_sub(y0 * 2)).max(4);
    let mut grid = [0u32; 9 * 8];
    for gy in 0..8usize {
        let sy = (y0 + (gy * ch) / 8).min(h - 1);
        for gx in 0..9usize {
            let sx = (x0 + (gx * cw) / 9).min(w - 1);
            let o = (sy * w + sx) * 3;
            let lum = (bgr[o] as u32 * 114 + bgr[o + 1] as u32 * 587 + bgr[o + 2] as u32 * 299) / 1000;
            grid[gy * 9 + gx] = lum;
        }
    }
    let mut sig = 0u64;
    let mut bit = 0u32;
    for gy in 0..8usize {
        for gx in 0..8usize {
            if grid[gy * 9 + gx] > grid[gy * 9 + gx + 1] {
                sig |= 1u64 << bit;
            }
            bit += 1;
        }
    }
    sig
}

/// Zero-dependency BMP data URL encoder (`data:image/bmp;base64,...`) for CSP-safe `?` cell icon thumbnails.
pub fn encode_bgr_bmp_data_url(bgr: &[u8], w: usize, h: usize, out_w: usize, out_h: usize) -> String {
    if w < 4 || h < 4 || out_w < 4 || out_h < 4 || bgr.len() < w * h * 3 {
        return String::new();
    }
    let resized = resize_bgr_area(bgr, w, h, out_w, out_h);
    let row_bytes = out_w * 3;
    let pad = (4 - (row_bytes % 4)) % 4;
    let stride = row_bytes + pad;
    let pixel_bytes = stride * out_h;
    let file_size = 54 + pixel_bytes;
    let mut bmp = Vec::with_capacity(file_size);
    // BITMAPFILEHEADER (14 bytes)
    bmp.extend_from_slice(b"BM");
    bmp.extend_from_slice(&(file_size as u32).to_le_bytes());
    bmp.extend_from_slice(&0u32.to_le_bytes());
    bmp.extend_from_slice(&54u32.to_le_bytes());
    // BITMAPINFOHEADER (40 bytes, bottom-up 24-bit BGR)
    bmp.extend_from_slice(&40u32.to_le_bytes());
    bmp.extend_from_slice(&(out_w as i32).to_le_bytes());
    bmp.extend_from_slice(&(out_h as i32).to_le_bytes());
    bmp.extend_from_slice(&1u16.to_le_bytes());
    bmp.extend_from_slice(&24u16.to_le_bytes());
    bmp.extend_from_slice(&0u32.to_le_bytes());
    bmp.extend_from_slice(&(pixel_bytes as u32).to_le_bytes());
    bmp.extend_from_slice(&2835i32.to_le_bytes());
    bmp.extend_from_slice(&2835i32.to_le_bytes());
    bmp.extend_from_slice(&0u32.to_le_bytes());
    bmp.extend_from_slice(&0u32.to_le_bytes());
    for y in (0..out_h).rev() {
        let off = y * out_w * 3;
        bmp.extend_from_slice(&resized[off..off + row_bytes]);
        for _ in 0..pad {
            bmp.push(0);
        }
    }
    format!("data:image/bmp;base64,{}", B64.encode(&bmp))
}

#[derive(Clone, Debug)]
pub struct IconMatchResult {
    pub item_id: String,
    pub score: f32,
    pub margin: f32,
    pub uncertain: bool,
    pub ambiguous_scroll: bool,
}

struct CompiledTemplate {
    item_id: String,
    raw_masked: Vec<[u8; 3]>,
    fused_unit: Vec<i16>,
}

struct LegacySigEntry {
    sig: [u8; 75],
    item_id: String,
}

#[derive(Deserialize)]
struct StoredTemplateRow {
    id: String,
    t: String,
}

#[derive(Clone, Copy, Debug, Default)]
pub struct MatcherTelemetrySnapshot {
    pub queries: u64,
    pub center_hits: u64,
    pub shift_retries: u64,
    pub chroma_rejects: u64,
}

pub struct NativeIconLibrary {
    sq_size: usize,
    sq_mask: Vec<bool>,
    sq_templates: Vec<CompiledTemplate>,
    wide_w: usize,
    wide_h: usize,
    wide_mask: Vec<bool>,
    wide_templates: Vec<CompiledTemplate>,
    legacy_confirmed: Vec<LegacySigEntry>,
    legacy_tooltips: Vec<LegacySigEntry>,
    min_ncc: f32,
    min_margin: f32,
    stat_queries: AtomicU64,
    stat_center_hits: AtomicU64,
    stat_shift_retries: AtomicU64,
    stat_chroma_rejects: AtomicU64,
}

fn build_square_mask(size: usize, spec: &IconMaskSpec) -> Vec<bool> {
    let mut mask = vec![false; size * size];
    let margin = ((size as f32 * spec.border_margin_ratio).round() as usize)
        .max(spec.min_border_px.min(size / 4));
    for y in margin..size.saturating_sub(margin) {
        for x in margin..size.saturating_sub(margin) {
            mask[y * size + x] = true;
        }
    }
    for ex in &spec.exclude_rects {
        let x0 = ((ex.x0 * size as f32).floor() as usize).min(size);
        let y0 = ((ex.y0 * size as f32).floor() as usize).min(size);
        let x1 = ((ex.x1 * size as f32).ceil() as usize).min(size);
        let y1 = ((ex.y1 * size as f32).ceil() as usize).min(size);
        for y in y0..y1 {
            for x in x0..x1 {
                mask[y * size + x] = false;
            }
        }
    }
    mask
}

fn build_wide_mask(w: usize, h: usize) -> Vec<bool> {
    let mut mask = vec![false; w * h];
    let bx = ((w as f32 * 0.045).round() as usize).max(2);
    let by = ((h as f32 * 0.085).round() as usize).max(2);
    for y in by..h.saturating_sub(by) {
        for x in bx..w.saturating_sub(bx) {
            mask[y * w + x] = true;
        }
    }
    for y in 0..((h as f32 * 0.28).round() as usize).min(h) {
        for x in 0..((w as f32 * 0.14).round() as usize).min(w) {
            mask[y * w + x] = false;
        }
    }
    for y in 0..((h as f32 * 0.34).round() as usize).min(h) {
        for x in ((w as f32 * 0.78).round() as usize).min(w)..w {
            mask[y * w + x] = false;
        }
    }
    for y in ((h as f32 * 0.64).round() as usize).min(h)..h {
        for x in ((w as f32 * 0.56).round() as usize).min(w)..w {
            mask[y * w + x] = false;
        }
    }
    for y in ((h as f32 * 0.80).round() as usize).min(h)..h {
        for x in 0..((w as f32 * 0.10).round() as usize).min(w) {
            mask[y * w + x] = false;
        }
    }
    mask
}

/// Port of `core.matching_math.extract_fused_template_features` (`(raw_masked, 6*M_fused_unit)`).
fn extract_fused_features(
    bgr: &[u8],
    w: usize,
    h: usize,
    mask: &[bool],
) -> Option<(Vec<[f32; 3]>, Vec<f32>)> {
    if bgr.len() < w * h * 3 || mask.len() != w * h {
        return None;
    }
    let m_cnt = mask.iter().filter(|&&k| k).count();
    if m_cnt < 16 {
        return None;
    }

    let mut raw = Vec::with_capacity(m_cnt);
    let mut luma = vec![0.0f32; w * h];
    let mut masked_luma = Vec::with_capacity(m_cnt);

    for i in 0..(w * h) {
        let b = bgr[i * 3] as f32;
        let g = bgr[i * 3 + 1] as f32;
        let r = bgr[i * 3 + 2] as f32;
        let lum = 0.114 * b + 0.587 * g + 0.299 * r;
        luma[i] = lum;
        if mask[i] {
            raw.push([b, g, r]);
            masked_luma.push(lum);
        }
    }

    // 1. Zero-mean BGR unit vector (`3 * M`)
    let mut mean_bgr = [0.0f32; 3];
    for px in &raw {
        mean_bgr[0] += px[0];
        mean_bgr[1] += px[1];
        mean_bgr[2] += px[2];
    }
    let inv_m = 1.0 / (m_cnt as f32);
    mean_bgr[0] *= inv_m;
    mean_bgr[1] *= inv_m;
    mean_bgr[2] *= inv_m;

    let mut bgr_unit = Vec::with_capacity(m_cnt * 3);
    let mut bgr_nsq = 0.0f32;
    for px in &raw {
        let db = px[0] - mean_bgr[0];
        let dg = px[1] - mean_bgr[1];
        let dr = px[2] - mean_bgr[2];
        bgr_nsq += db * db + dg * dg + dr * dr;
        bgr_unit.push(db);
        bgr_unit.push(dg);
        bgr_unit.push(dr);
    }
    if bgr_nsq < 120.0 {
        return None; // low-contrast blank slot
    }
    let bgr_inv = 1.0 / bgr_nsq.sqrt();
    for v in &mut bgr_unit {
        *v *= bgr_inv;
    }

    // 2. 5th..95th percentile clamped luma + central-difference gradient magnitude (`M`)
    masked_luma.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let k_lo = ((0.05 * ((m_cnt - 1) as f32)).round() as usize).min(m_cnt - 1);
    let k_hi = ((0.95 * ((m_cnt - 1) as f32)).round() as usize).min(m_cnt - 1);
    let p_lo = masked_luma[k_lo];
    let p_hi = masked_luma[k_hi];
    let mut luma_norm = vec![0.0f32; w * h];
    if p_hi - p_lo > 4.0 {
        let sc = 255.0 / (p_hi - p_lo);
        for i in 0..(w * h) {
            luma_norm[i] = (luma[i].clamp(p_lo, p_hi) - p_lo) * sc;
        }
    } else {
        luma_norm.copy_from_slice(&luma);
    }

    let mut edge_vals = Vec::with_capacity(m_cnt);
    for y in 0..h {
        let ym = y.saturating_sub(1);
        let yp = (y + 1).min(h - 1);
        for x in 0..w {
            if !mask[y * w + x] {
                continue;
            }
            let xm = x.saturating_sub(1);
            let xp = (x + 1).min(w - 1);
            let gx = 0.5 * (luma_norm[y * w + xp] - luma_norm[y * w + xm]);
            let gy = 0.5 * (luma_norm[yp * w + x] - luma_norm[ym * w + x]);
            edge_vals.push((gx * gx + gy * gy).sqrt());
        }
    }
    let edge_mean = edge_vals.iter().sum::<f32>() * inv_m;
    let mut edge_nsq = 0.0f32;
    for v in &mut edge_vals {
        *v -= edge_mean;
        edge_nsq += *v * *v;
    }
    let edge_inv = if edge_nsq > 1e-6 { 1.0 / edge_nsq.sqrt() } else { 0.0 };
    for v in &mut edge_vals {
        *v *= edge_inv;
    }

    // 3. Exposure-normalized opponent chromaticity (`2 * M`)
    let mut opp_rg = Vec::with_capacity(m_cnt);
    let mut opp_yb = Vec::with_capacity(m_cnt);
    for px in &raw {
        let denom = px[0] * 0.114 + px[1] * 0.587 + px[2] * 0.299 + 28.0;
        opp_rg.push((px[2] - px[1]) / denom);
        opp_yb.push((0.5 * (px[2] + px[1]) - px[0]) / denom);
    }
    let mean_rg = opp_rg.iter().sum::<f32>() * inv_m;
    let mean_yb = opp_yb.iter().sum::<f32>() * inv_m;
    let mut opp_unit = Vec::with_capacity(m_cnt * 2);
    let mut opp_nsq = 0.0f32;
    for i in 0..m_cnt {
        let drg = opp_rg[i] - mean_rg;
        let dyb = opp_yb[i] - mean_yb;
        opp_nsq += drg * drg + dyb * dyb;
        opp_unit.push(drg);
        opp_unit.push(dyb);
    }
    let opp_inv = if opp_nsq > 1e-6 { 1.0 / opp_nsq.sqrt() } else { 0.0 };
    for v in &mut opp_unit {
        *v *= opp_inv;
    }

    let mut fused = Vec::with_capacity(m_cnt * 6);
    for v in bgr_unit {
        fused.push(SQ_BGR * v);
    }
    for v in edge_vals {
        fused.push(SQ_EDGE * v);
    }
    for v in opp_unit {
        fused.push(SQ_OPP * v);
    }
    let f_nsq: f32 = fused.iter().map(|v| v * v).sum();
    if f_nsq <= 1e-6 {
        return None;
    }
    let f_inv = 1.0 / f_nsq.sqrt();
    for v in &mut fused {
        *v *= f_inv;
    }
    Some((raw, fused))
}

/// Port of `vision_v2.matcher._exposure_chroma_diff`.
fn exposure_chroma_diff(q_raw: &[[f32; 3]], r_raw: &[[u8; 3]], is_hover: bool) -> f32 {
    let n = q_raw.len().min(r_raw.len());
    if n == 0 {
        return 999.0;
    }
    let inv_n = 1.0 / (n as f32);
    let mut q_lm = 0.0f32;
    let mut r_lm = 0.0f32;
    for i in 0..n {
        q_lm += (q_raw[i][0] + q_raw[i][1] + q_raw[i][2]) / 3.0;
        r_lm += (r_raw[i][0] as f32 + r_raw[i][1] as f32 + r_raw[i][2] as f32) / 3.0;
    }
    q_lm *= inv_n;
    r_lm *= inv_n;

    let mut cov = 0.0f32;
    let mut var_q = 0.0f32;
    for i in 0..n {
        let ql = (q_raw[i][0] + q_raw[i][1] + q_raw[i][2]) / 3.0 - q_lm;
        let rl = (r_raw[i][0] as f32 + r_raw[i][1] as f32 + r_raw[i][2] as f32) / 3.0 - r_lm;
        cov += ql * rl;
        var_q += ql * ql;
    }
    let gain = if var_q > 1e-3 {
        (cov / var_q).clamp(0.48, 2.20)
    } else {
        1.0
    };
    let bias = (r_lm - gain * q_lm).clamp(-48.0, 48.0);

    let mut res = Vec::with_capacity(n);
    let mut all_mean = [0.0f32; 3];
    let mut fg_mean = [0.0f32; 3];
    let mut fg_cnt = 0usize;
    let r_fg_thresh = r_lm + 6.0;
    let q_fg_thresh = q_lm + 6.0;
    for i in 0..n {
        let ql = (q_raw[i][0] + q_raw[i][1] + q_raw[i][2]) / 3.0;
        let rl = (r_raw[i][0] as f32 + r_raw[i][1] as f32 + r_raw[i][2] as f32) / 3.0;
        let d0 = (q_raw[i][0] * gain + bias) - (r_raw[i][0] as f32);
        let d1 = (q_raw[i][1] * gain + bias) - (r_raw[i][1] as f32);
        let d2 = (q_raw[i][2] * gain + bias) - (r_raw[i][2] as f32);
        all_mean[0] += d0;
        all_mean[1] += d1;
        all_mean[2] += d2;
        if rl > r_fg_thresh || ql > q_fg_thresh {
            fg_mean[0] += d0;
            fg_mean[1] += d1;
            fg_mean[2] += d2;
            fg_cnt += 1;
        }
        res.push([d0, d1, d2]);
    }
    all_mean[0] *= inv_n;
    all_mean[1] *= inv_n;
    all_mean[2] *= inv_n;

    let wb_cap = if is_hover { 10.0 } else { 4.5 };
    let mut wb = [0.0f32; 3];
    for c in 0..3 {
        let mut ch_vals: Vec<f32> = res.iter().map(|p| p[c]).collect();
        ch_vals.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        wb[c] = ch_vals[n / 2].clamp(-wb_cap, wb_cap);
    }

    let mut abs_sum = 0.0f32;
    for p in &res {
        abs_sum += (p[0] - wb[0]).abs() + (p[1] - wb[1]).abs() + (p[2] - wb[2]).abs();
    }
    let mut base_diff = abs_sum / ((n * 3) as f32);

    let eff_spread = all_mean[0]
        .max(all_mean[1])
        .max(all_mean[2])
        - all_mean[0].min(all_mean[1]).min(all_mean[2]);
    let spread_lim = if is_hover { 13.5 } else { 9.5 };
    if eff_spread > spread_lim {
        base_diff += (eff_spread - spread_lim) * 2.4;
    }

    // Foreground-isolated hue/tint check: prevents sparse foreground icons whose hue was shifted
    // (e.g. different vial/reagent color on identical dark slot background) from diluting chroma diff!
    if fg_cnt >= 16 {
        let inv_fg = 1.0 / (fg_cnt as f32);
        let f0 = fg_mean[0] * inv_fg;
        let f1 = fg_mean[1] * inv_fg;
        let f2 = fg_mean[2] * inv_fg;
        let fg_spread = f0.max(f1).max(f2) - f0.min(f1).min(f2);
        let fg_lim = if is_hover { 14.5 } else { 10.5 };
        if fg_spread > fg_lim {
            base_diff += (fg_spread - fg_lim) * 2.35;
        }
    }
    base_diff
}

/// Byte-for-byte port of `slot_scan.signature` on a canonical `80x80` BGR patch (outputs 75-byte quantized RGB!).
pub fn legacy_signature_75_canonical80(bgr80: &[u8]) -> [u8; 75] {
    let mut out = [0u8; 75];
    if bgr80.len() < 80 * 80 * 3 {
        return out;
    }
    let mut idx = 0usize;
    for dy in (16..56usize).step_by(8) {
        for dx in (15..65usize).step_by(10) {
            let mut sum_r = 0u32;
            let mut sum_g = 0u32;
            let mut sum_b = 0u32;
            for j in [1usize, 3, 5, 7] {
                for i in [2usize, 4, 6, 8] {
                    let o = ((dy + j) * 80 + (dx + i)) * 3;
                    sum_b += bgr80[o] as u32;
                    sum_g += bgr80[o + 1] as u32;
                    sum_r += bgr80[o + 2] as u32;
                }
            }
            out[idx] = (sum_r / 64) as u8;
            out[idx + 1] = (sum_g / 64) as u8;
            out[idx + 2] = (sum_b / 64) as u8;
            idx += 3;
        }
    }
    out
}

#[inline]
fn l1_75(a: &[u8; 75], b: &[u8; 75]) -> i32 {
    let mut s = 0i32;
    for i in 0..75 {
        s += (a[i] as i32 - b[i] as i32).abs();
    }
    s
}

/// Byte-for-byte port of `tooltip_icons.same_art(hover, plain)`.
fn same_art_75(hover: &[u8; 75], plain: &[u8; 75]) -> bool {
    let mut total_diff = 0i32;
    let mut min_d = i32::MAX;
    let mut max_d = i32::MIN;
    let mut delta = [0i32; 75];
    for i in 0..75 {
        let d = hover[i] as i32 - plain[i] as i32;
        delta[i] = d;
        total_diff += d;
        min_d = min_d.min(d);
        max_d = max_d.max(d);
    }
    if !(-12..=265).contains(&total_diff) || min_d < -2 || max_d > 14 {
        return false;
    }
    let mut tint = [0i32; 3];
    for ch in 0..3 {
        let mut vals = [0i32; 25];
        for k in 0..25 {
            vals[k] = delta[k * 3 + ch];
        }
        vals.sort_unstable();
        let med = vals[12];
        if !(0..=6).contains(&med) {
            return false;
        }
        tint[ch] = med;
    }
    let mut resid = 0i32;
    for i in 0..75 {
        resid += (delta[i] - tint[i % 3]).abs();
    }
    resid <= 90
}

fn decode_hex_75(hex_s: &str) -> Option<[u8; 75]> {
    if hex_s.len() != 150 {
        return None;
    }
    let mut out = [0u8; 75];
    for i in 0..75 {
        out[i] = u8::from_str_radix(&hex_s[i * 2..i * 2 + 2], 16).ok()?;
    }
    Some(out)
}

fn parse_legacy_icon_map(json_str: &str) -> Vec<LegacySigEntry> {
    let mut out = Vec::new();
    if let Ok(map) = serde_json::from_str::<HashMap<String, String>>(json_str) {
        if map.len() <= 5000 {
            for (k, v) in map {
                if !v.is_empty() {
                    if let Some(sig) = decode_hex_75(&k) {
                        out.push(LegacySigEntry { sig, item_id: v });
                    }
                }
            }
        }
    }
    out
}

fn shift_patch_rect(bgr: &[u8], w: usize, h: usize, dx: i32, dy: i32) -> Vec<u8> {
    let mut out = vec![0u8; w * h * 3];
    let w_i = w as i32;
    let h_i = h as i32;
    for y in 0..h_i {
        let sy = (y - dy).clamp(0, h_i - 1) as usize;
        for x in 0..w_i {
            let sx = (x - dx).clamp(0, w_i - 1) as usize;
            let so = (sy * w + sx) * 3;
            let doff = ((y as usize) * w + (x as usize)) * 3;
            out[doff] = bgr[so];
            out[doff + 1] = bgr[so + 1];
            out[doff + 2] = bgr[so + 2];
        }
    }
    out
}

fn shift_patch_80(bgr80: &[u8], dx: i32, dy: i32) -> Vec<u8> {
    shift_patch_rect(bgr80, 80, 80, dx, dy)
}

fn is_scroll_item_id(id: &str) -> bool {
    id.starts_with("ID_Rec_") || id.starts_with("ID_Lore_")
}

fn decode_zlib_b64_bgr(encoded: &str, expected_len: usize) -> Option<Vec<u8>> {
    let compressed = B64.decode(encoded.trim()).ok()?;
    let mut dec = ZlibDecoder::new(&compressed[..]);
    let mut raw = Vec::with_capacity(expected_len);
    dec.read_to_end(&mut raw).ok()?;
    (raw.len() == expected_len).then_some(raw)
}

impl NativeIconLibrary {
    pub fn from_spec_and_blobs(
        vspec: &VisionSpec,
        sq_json: &str,
        wide_json: &str,
    ) -> Self {
        Self::from_spec_and_all_blobs(vspec, sq_json, wide_json, "{}", "{}")
    }

    pub fn from_spec_and_all_blobs(
        vspec: &VisionSpec,
        sq_json: &str,
        wide_json: &str,
        legacy_tooltips_json: &str,
        legacy_icons_json: &str,
    ) -> Self {
        let sq_size = vspec.template_size.max(24);
        let sq_mask = build_square_mask(sq_size, &vspec.icon_mask);
        let wide_w = sq_size * 2;
        let wide_h = sq_size;
        let wide_mask = build_wide_mask(wide_w, wide_h);

        let mut sq_templates = Vec::new();
        if let Ok(rows) = serde_json::from_str::<Vec<StoredTemplateRow>>(sq_json) {
            let exp_bytes = sq_size * sq_size * 3;
            for r in rows {
                if let Some(raw) = decode_zlib_b64_bgr(&r.t, exp_bytes) {
                    if let Some((raw_masked, fused_unit)) =
                        extract_fused_features(&raw, sq_size, sq_size, &sq_mask)
                    {
                        sq_templates.push(CompiledTemplate {
                            item_id: r.id,
                            raw_masked: raw_masked
                                .into_iter()
                                .map(|p| [p[0].round() as u8, p[1].round() as u8, p[2].round() as u8])
                                .collect(),
                            fused_unit: fused_unit
                                .into_iter()
                                .map(|v| (v * 16384.0).round().clamp(-32767.0, 32767.0) as i16)
                                .collect(),
                        });
                    }
                }
            }
        }

        let mut wide_templates = Vec::new();
        if let Ok(rows) = serde_json::from_str::<Vec<StoredTemplateRow>>(wide_json) {
            let exp_bytes = wide_w * wide_h * 3;
            for r in rows {
                if let Some(raw) = decode_zlib_b64_bgr(&r.t, exp_bytes) {
                    if let Some((raw_masked, fused_unit)) =
                        extract_fused_features(&raw, wide_w, wide_h, &wide_mask)
                    {
                        wide_templates.push(CompiledTemplate {
                            item_id: r.id,
                            raw_masked: raw_masked
                                .into_iter()
                                .map(|p| [p[0].round() as u8, p[1].round() as u8, p[2].round() as u8])
                                .collect(),
                            fused_unit: fused_unit
                                .into_iter()
                                .map(|v| (v * 16384.0).round().clamp(-32767.0, 32767.0) as i16)
                                .collect(),
                        });
                    }
                }
            }
        }

        Self {
            sq_size,
            sq_mask,
            sq_templates,
            wide_w,
            wide_h,
            wide_mask,
            wide_templates,
            legacy_confirmed: parse_legacy_icon_map(legacy_icons_json),
            legacy_tooltips: parse_legacy_icon_map(legacy_tooltips_json),
            min_ncc: vspec.min_ncc,
            min_margin: vspec.min_margin,
            stat_queries: AtomicU64::new(0),
            stat_center_hits: AtomicU64::new(0),
            stat_shift_retries: AtomicU64::new(0),
            stat_chroma_rejects: AtomicU64::new(0),
        }
    }

    pub fn telemetry_snapshot(&self) -> MatcherTelemetrySnapshot {
        MatcherTelemetrySnapshot {
            queries: self.stat_queries.load(AtomicOrdering::Relaxed),
            center_hits: self.stat_center_hits.load(AtomicOrdering::Relaxed),
            shift_retries: self.stat_shift_retries.load(AtomicOrdering::Relaxed),
            chroma_rejects: self.stat_chroma_rejects.load(AtomicOrdering::Relaxed),
        }
    }

    pub fn template_counts(&self) -> (usize, usize) {
        (self.sq_templates.len(), self.wide_templates.len())
    }

    pub fn legacy_tooltip_count(&self) -> usize {
        self.legacy_tooltips.len() + self.legacy_confirmed.len()
    }

    /// Encode a clean non-degenerate slot patch into `(base64_zlib_bgr, is_wide)` for SQLite persistence.
    pub fn encode_patch_template(&self, bgr: &[u8], w: usize, h: usize) -> Option<(String, bool)> {
        if w < 16 || h < 16 || bgr.len() < w * h * 3 {
            return None;
        }
        let is_wide = (w as f32 / h as f32) >= 1.45;
        let (tw, th, mask) = if is_wide {
            (self.wide_w, self.wide_h, &self.wide_mask)
        } else {
            (self.sq_size, self.sq_size, &self.sq_mask)
        };
        let resized = resize_bgr_area(bgr, w, h, tw, th);
        let _ = extract_fused_features(&resized, tw, th, mask)?;
        let mut enc = ZlibEncoder::new(Vec::new(), Compression::default());
        enc.write_all(&resized).ok()?;
        let compressed = enc.finish().ok()?;
        Some((B64.encode(&compressed), is_wide))
    }

    fn score_bank<'a>(
        bank: &'a [CompiledTemplate],
        q_raw: &[[f32; 3]],
        q_unit: &[f32],
        is_hover: bool,
        shift_penalty: f32,
        scores_by_id: &mut HashMap<&'a str, (f32, f32, f32)>,
        raw_dots_by_id: &mut HashMap<&'a str, f32>,
    ) -> (f32, bool) {
        let mut max_raw_dot = -1.0f32;
        let mut high_dot_chroma_rejected = false;
        for tmpl in bank {
            let dot: f32 = q_unit
                .iter()
                .zip(tmpl.fused_unit.iter())
                .map(|(a, &b)| a * (b as f32 * (1.0 / 16384.0)))
                .sum();
            if dot > max_raw_dot {
                max_raw_dot = dot;
            }
            if dot >= 0.55 {
                let rd = raw_dots_by_id
                    .entry(tmpl.item_id.as_str())
                    .or_insert(-1.0);
                if dot > *rd {
                    *rd = dot;
                }
            }
            if dot < 0.72 {
                continue;
            }
            let cdiff = exposure_chroma_diff(q_raw, &tmpl.raw_masked, is_hover);
            if cdiff > MAX_COLOR_DIFF {
                if dot >= 0.92 {
                    high_dot_chroma_rejected = true;
                }
                continue;
            }
            let combined = dot - (cdiff - 8.0).max(0.0) * 0.008 - shift_penalty;
            let entry = scores_by_id
                .entry(tmpl.item_id.as_str())
                .or_insert((-1.0, 999.0, -1.0));
            if combined > entry.0 {
                entry.0 = combined;
                entry.1 = cdiff;
            }
            if cdiff <= 15.0 && combined > entry.2 {
                entry.2 = combined;
            }
        }
        (max_raw_dot, high_dot_chroma_rejected)
    }

    fn match_wide_core(
        &self,
        bgr: &[u8],
        w: usize,
        h: usize,
        is_hover: bool,
    ) -> Option<IconMatchResult> {
        if self.wide_templates.is_empty() {
            return None;
        }
        // Canonical 164x80 normalization + fallback ±1..3px shift recovery for QHD/4K wide slots
        let patch_wide = if w == 164 && h == 80 {
            bgr[..164 * 80 * 3].to_vec()
        } else {
            resize_bgr_area(bgr, w, h, 164, 80)
        };
        let resized = resize_bgr_area(&patch_wide, 164, 80, self.wide_w, self.wide_h);
        let (q_raw, q_unit) =
            extract_fused_features(&resized, self.wide_w, self.wide_h, &self.wide_mask)?;
        let mut scores: HashMap<&str, (f32, f32, f32)> = HashMap::new();
        let mut raw_dots: HashMap<&str, f32> = HashMap::new();
        let (center_raw_dot, chroma_rej) = Self::score_bank(
            &self.wide_templates,
            &q_raw,
            &q_unit,
            is_hover,
            0.0,
            &mut scores,
            &mut raw_dots,
        );
        if chroma_rej {
            self.stat_chroma_rejects.fetch_add(1, AtomicOrdering::Relaxed);
        }
        let best_unshifted = scores.values().map(|v| v.0).fold(0.0f32, f32::max);
        if best_unshifted >= 0.86 {
            self.stat_center_hits.fetch_add(1, AtomicOrdering::Relaxed);
        } else if center_raw_dot >= 0.20 && !(best_unshifted < 0.72 && chroma_rej) {
            self.stat_shift_retries.fetch_add(1, AtomicOrdering::Relaxed);
            // Pass 1: ±1px cardinal shifts close the QHD `dy = -1 / +2` 1.0..1.25px dead zone!
            for &(dx, dy) in &[(0, -1), (0, 1), (-1, 0), (1, 0)] {
                let sh_w = shift_patch_rect(&patch_wide, 164, 80, dx, dy);
                let sh_res = resize_bgr_area(&sh_w, 164, 80, self.wide_w, self.wide_h);
                if let Some((sr, su)) =
                    extract_fused_features(&sh_res, self.wide_w, self.wide_h, &self.wide_mask)
                {
                    let _ = Self::score_bank(
                        &self.wide_templates,
                        &sr,
                        &su,
                        is_hover,
                        0.005,
                        &mut scores,
                        &mut raw_dots,
                    );
                }
            }
            let best_after_p1 = scores.values().map(|v| v.0).fold(0.0f32, f32::max);
            if best_after_p1 < 0.86 {
                for &(dx, dy) in &[(0, -2), (0, 2), (-2, 0), (2, 0), (0, -3), (0, 3)] {
                    let sh_w = shift_patch_rect(&patch_wide, 164, 80, dx, dy);
                    let sh_res = resize_bgr_area(&sh_w, 164, 80, self.wide_w, self.wide_h);
                    if let Some((sr, su)) =
                        extract_fused_features(&sh_res, self.wide_w, self.wide_h, &self.wide_mask)
                    {
                        let _ = Self::score_bank(
                            &self.wide_templates,
                            &sr,
                            &su,
                            is_hover,
                            0.010,
                            &mut scores,
                            &mut raw_dots,
                        );
                    }
                }
            }
        }
        self.finalize_ranked_scores(scores, &raw_dots)
    }

    pub fn match_patch(&self, bgr: &[u8], w: usize, h: usize) -> Option<IconMatchResult> {
        self.match_patch_ex(bgr, w, h, false)
    }

    pub fn match_patch_ex(&self, bgr: &[u8], w: usize, h: usize, is_hover: bool) -> Option<IconMatchResult> {
        if w < 16 || h < 16 || bgr.len() < w * h * 3 {
            return None;
        }
        self.stat_queries.fetch_add(1, AtomicOrdering::Relaxed);
        let is_wide = (w as f32 / h as f32) >= 1.45;
        if is_wide {
            let base = self.match_wide_core(bgr, w, h, is_hover);
            if is_hover {
                return base;
            }
            let Some(ref base_res) = base else {
                return None;
            };
            // Keep all already-confirmed wide slots untouched; probe native ±1px X/Y shifts
            // ONLY on unconfirmed wide slots and require strict 3-position same-ID consensus.
            if !base_res.uncertain || base_res.ambiguous_scroll {
                return base;
            }
            for &((dx1, dy1), (dx2, dy2)) in &[((1, 0), (-1, 0)), ((0, 1), (0, -1))] {
                let sh_a = shift_patch_rect(bgr, w, h, dx1, dy1);
                let sh_b = shift_patch_rect(bgr, w, h, dx2, dy2);
                let opt_a = self.match_wide_core(&sh_a, w, h, false);
                let opt_b = self.match_wide_core(&sh_b, w, h, false);
                let same_a = opt_a
                    .as_ref()
                    .is_some_and(|m| m.item_id == base_res.item_id);
                let same_b = opt_b
                    .as_ref()
                    .is_some_and(|m| m.item_id == base_res.item_id);
                if same_a && same_b {
                    let mut best_confirmed: Option<IconMatchResult> = None;
                    for cand in [opt_a, opt_b].into_iter().flatten() {
                        if !cand.uncertain
                            && !cand.ambiguous_scroll
                            && cand.item_id == base_res.item_id
                            && cand.score >= 0.785
                            && best_confirmed
                                .as_ref()
                                .is_none_or(|prev| cand.score > prev.score)
                        {
                            best_confirmed = Some(cand);
                        }
                    }
                    if let Some(confirmed) = best_confirmed {
                        return Some(confirmed);
                    }
                }
            }
            return base;
        }

        // Canonical 80x80 normalization (matches Python `normalize_slot`)
        let patch80 = if w == 80 && h == 80 {
            bgr[..80 * 80 * 3].to_vec()
        } else {
            resize_bgr_area(bgr, w, h, 80, 80)
        };
        let sig75 = legacy_signature_75_canonical80(&patch80);

        // Stage 0: Manual confirmed 75-byte icons (`slot.icons.v1`) have highest authority
        if !self.legacy_confirmed.is_empty() {
            let mut hits: HashSet<&str> = HashSet::new();
            for e in &self.legacy_confirmed {
                let d = l1_75(&sig75, &e.sig);
                if d <= LEGACY_MATCH_L1 || (is_hover && d <= 260 && same_art_75(&sig75, &e.sig)) {
                    hits.insert(e.item_id.as_str());
                }
            }
            if hits.len() == 1 {
                let id = (*hits.iter().next().unwrap()).to_string();
                return Some(IconMatchResult {
                    item_id: id,
                    score: 1.0,
                    margin: 1.0,
                    uncertain: false,
                    ambiguous_scroll: false,
                });
            }
        }

        // Stage 1 + 2: Full-library 6*M Fused NCC + Chroma check + `±2..3px` sub-slot shift recovery
        let mut best_ambiguous: Option<IconMatchResult> = None;
        if !self.sq_templates.is_empty() {
            let tmpl36 = resize_bgr_area(&patch80, 80, 80, self.sq_size, self.sq_size);
            if let Some((q_raw, q_unit)) =
                extract_fused_features(&tmpl36, self.sq_size, self.sq_size, &self.sq_mask)
            {
                let mut scores: HashMap<&str, (f32, f32, f32)> = HashMap::new();
                let mut raw_dots: HashMap<&str, f32> = HashMap::new();
                let (center_raw_dot, center_chroma_rej) = Self::score_bank(
                    &self.sq_templates,
                    &q_raw,
                    &q_unit,
                    is_hover,
                    0.0,
                    &mut scores,
                    &mut raw_dots,
                );
                if center_chroma_rej {
                    self.stat_chroma_rejects.fetch_add(1, AtomicOrdering::Relaxed);
                }

                let best_unshifted = scores.values().map(|v| v.0).fold(0.0f32, f32::max);
                if best_unshifted >= 0.88 {
                    self.stat_center_hits.fetch_add(1, AtomicOrdering::Relaxed);
                } else if center_raw_dot >= 0.25 && !(best_unshifted < 0.72 && center_chroma_rej) {
                    self.stat_shift_retries.fetch_add(1, AtomicOrdering::Relaxed);
                    // Pass 1: 4 cardinal `±2px` shifts (resolves 1D/2D axis shifts in 4 checks instead of 12!)
                    for &(dx, dy) in &[(-2, 0), (2, 0), (0, -2), (0, 2)] {
                        let sh80 = shift_patch_80(&patch80, dx, dy);
                        let sh36 = resize_bgr_area(&sh80, 80, 80, self.sq_size, self.sq_size);
                        if let Some((sr, su)) =
                            extract_fused_features(&sh36, self.sq_size, self.sq_size, &self.sq_mask)
                        {
                            let _ = Self::score_bank(
                                &self.sq_templates,
                                &sr,
                                &su,
                                is_hover,
                                0.010,
                                &mut scores,
                                &mut raw_dots,
                            );
                        }
                    }
                    let is_confident = |m: &HashMap<&str, (f32, f32, f32)>, min_sc: f32, min_mg: f32| -> bool {
                        let mut top1 = 0.0f32;
                        let mut top2 = 0.0f32;
                        for &(sc, _, _) in m.values() {
                            if sc > top1 {
                                top2 = top1;
                                top1 = sc;
                            } else if sc > top2 {
                                top2 = sc;
                            }
                        }
                        top1 >= min_sc && (top1 - top2) >= min_mg
                    };
                    if !is_confident(&scores, 0.88, self.min_margin) {
                        for &(dx, dy) in &[
                            (-2, -2),
                            (2, -2),
                            (-2, 2),
                            (2, 2),
                            (-3, 0),
                            (3, 0),
                            (0, -3),
                            (0, 3),
                        ] {
                            let sh80 = shift_patch_80(&patch80, dx, dy);
                            let sh36 = resize_bgr_area(&sh80, 80, 80, self.sq_size, self.sq_size);
                            if let Some((sr, su)) = extract_fused_features(
                                &sh36,
                                self.sq_size,
                                self.sq_size,
                                &self.sq_mask,
                            ) {
                                let _ = Self::score_bank(
                                    &self.sq_templates,
                                    &sr,
                                    &su,
                                    is_hover,
                                    0.010,
                                    &mut scores,
                                    &mut raw_dots,
                                );
                            }
                        }
                    }
                    if !is_confident(&scores, 0.88, self.min_margin) {
                        for &(dx, dy) in &[(-4, 0), (4, 0), (0, -4), (0, 4)] {
                            let sh80 = shift_patch_80(&patch80, dx, dy);
                            let sh36 = resize_bgr_area(&sh80, 80, 80, self.sq_size, self.sq_size);
                            if let Some((sr, su)) = extract_fused_features(
                                &sh36,
                                self.sq_size,
                                self.sq_size,
                                &self.sq_mask,
                            ) {
                                let _ = Self::score_bank(
                                    &self.sq_templates,
                                    &sr,
                                    &su,
                                    is_hover,
                                    0.012,
                                    &mut scores,
                                    &mut raw_dots,
                                );
                            }
                        }
                    }
                }

                if let Some(res) = self.finalize_ranked_scores(scores, &raw_dots) {
                    if !res.uncertain {
                        return Some(res);
                    }
                    best_ambiguous = Some(res);
                }
            }
        }

        // Stage 3: Legacy 75-byte Tooltip Memory Fallback (`slot.tooltips.v1`, 874+ signatures!)
        if !self.legacy_tooltips.is_empty() {
            let mut hits: HashSet<&str> = HashSet::new();
            for e in &self.legacy_tooltips {
                let d = l1_75(&sig75, &e.sig);
                let ok = d <= LEGACY_MATCH_L1
                    || (!is_hover && d <= 265 && same_art_75(&e.sig, &sig75))
                    || (is_hover && d <= 265 && same_art_75(&sig75, &e.sig));
                if ok {
                    hits.insert(e.item_id.as_str());
                }
            }
            if hits.len() == 1 {
                let id = (*hits.iter().next().unwrap()).to_string();
                if !is_scroll_item_id(&id) {
                    return Some(IconMatchResult {
                        item_id: id,
                        score: 0.87,
                        margin: 0.12,
                        uncertain: false,
                        ambiguous_scroll: false,
                    });
                }
            }
        }

        best_ambiguous
    }

    fn finalize_ranked_scores(
        &self,
        scores: HashMap<&str, (f32, f32, f32)>,
        raw_dots: &HashMap<&str, f32>,
    ) -> Option<IconMatchResult> {
        if scores.is_empty() {
            return None;
        }
        let mut ranked: Vec<(&str, f32, f32, f32)> = scores
            .into_iter()
            .map(|(id, (sc, cd, sole_sc))| (id, sc, cd, sole_sc))
            .collect();
        ranked.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));
        let (top_id, top_score, top_cdiff, top_sole_score) = ranked[0];
        if top_score < 0.72 {
            return None;
        }
        let second_score = ranked.get(1).map(|x| x.1).unwrap_or(0.0);
        let second_raw_dot = raw_dots
            .iter()
            .filter(|&(&id, _)| id != top_id)
            .map(|(_, &d)| d)
            .fold(0.0f32, f32::max);
        let runner_up_floor = second_raw_dot.max(second_score);
        let margin = (top_score - second_score).max(0.0);
        let true_margin = (top_score - runner_up_floor).max(0.0);
        let sole_true_margin = (top_sole_score - runner_up_floor).max(0.0);
        // Primary gate: standard min_ncc + min_margin.
        // Secondary gate: sole unambiguous hover-vs-unhover glow recovery using true runner-up
        // separation (`raw_dots` down to 0.55) so novel unseen shapes never false-accept (`0/64`)
        // while hover-learned real templates viewed unhovered in stash cleanly recover.
        // Preserves `top_sole_score` (`cdiff <= 15.0`) so a slightly higher-scoring `cdiff > 15.0`
        // shift never invalidates a passing `cdiff <= 15.0` shift of the same item.
        let standard_ok = top_score >= self.min_ncc && margin >= self.min_margin;
        let sole_unambiguous_ok = !is_scroll_item_id(top_id)
            && ((top_score >= 0.795 && true_margin >= 0.135 && top_cdiff <= 15.0)
                || (top_sole_score >= 0.795 && sole_true_margin >= 0.135));
        let uncertain = !(standard_ok || sole_unambiguous_ok);
        let ambiguous_scroll = uncertain
            && top_score >= 0.86
            && is_scroll_item_id(top_id)
            && ranked.get(1).is_some_and(|(sid, _, _, _)| is_scroll_item_id(sid));
        Some(IconMatchResult {
            item_id: top_id.to_string(),
            score: top_score,
            margin,
            uncertain,
            ambiguous_scroll,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_synthetic_wide_weapon(w: usize, h: usize, variant: usize) -> Vec<u8> {
        let mut bgr = vec![16u8; w * h * 3];
        for y in 0..h {
            for x in 0..w {
                let o = (y * w + x) * 3;
                let nx = x as f32 / (w as f32);
                let ny = y as f32 / (h as f32);
                let hit = match variant {
                    0 => (ny - (0.30 + 0.36 * nx)).abs() < 0.08 && nx > 0.14 && nx < 0.86,
                    1 => (ny - (0.68 - 0.38 * nx)).abs() < 0.08 && nx > 0.14 && nx < 0.86,
                    2 => (ny - 0.48).abs() < 0.09 && nx > 0.16 && nx < 0.84,
                    _ => ((nx - 0.50).powi(2) + (ny - 0.50).powi(2)).sqrt() < 0.24,
                };
                if hit {
                    bgr[o] = (65 + variant * 35) as u8;
                    bgr[o + 1] = (145 + variant * 20) as u8;
                    bgr[o + 2] = (210 - variant * 25) as u8;
                }
            }
        }
        bgr
    }

    #[test]
    fn wide_qhd_vertical_offset_sweep_eliminates_minus1_and_plus2_dead_zone() {
        let vspec = VisionSpec::default();
        let empty_lib = NativeIconLibrary::from_spec_and_blobs(&vspec, "[]", "{}");
        let mut rows = Vec::new();
        for idx in 0..4usize {
            let fhd_patch = make_synthetic_wide_weapon(164, 80, idx);
            let (b64, is_wide) = empty_lib.encode_patch_template(&fhd_patch, 164, 80).unwrap();
            assert!(is_wide);
            rows.push(serde_json::json!({
                "id": format!("ID_TestWide_{idx}"),
                "t": b64,
            }));
        }
        let wide_json = serde_json::to_string(&rows).unwrap();
        let lib = NativeIconLibrary::from_spec_and_all_blobs(&vspec, "[]", &wide_json, "{}", "{}");

        // Build a full FHD frame with slot at (50, 206, 164x80), resize to QHD (2560x1440),
        // and sweep vertical crop offsets `dy = -3..=5` around QHD `y = 274`.
        let fw = 1920usize;
        let fh = 1080usize;
        let mut fhd_frame = vec![16u8; fw * fh * 3];
        let weapon0 = make_synthetic_wide_weapon(164, 80, 0);
        for r in 0..80usize {
            let dst = ((206 + r) * fw + 50) * 3;
            let src = r * 164 * 3;
            fhd_frame[dst..dst + 164 * 3].copy_from_slice(&weapon0[src..src + 164 * 3]);
        }
        let qhd_frame = resize_bgr_area(&fhd_frame, fw, fh, 2560, 1440);
        let qw = 2560usize;
        let cw = 219usize;
        let ch = 107usize;
        for dy in -3..=5i32 {
            let x0 = 67usize;
            let y0 = (274 + dy) as usize;
            let mut crop = vec![0u8; cw * ch * 3];
            for r in 0..ch {
                let src = ((y0 + r) * qw + x0) * 3;
                crop[r * cw * 3..(r + 1) * cw * 3].copy_from_slice(&qhd_frame[src..src + cw * 3]);
            }
            let res = lib
                .match_patch(&crop, cw, ch)
                .unwrap_or_else(|| panic!("Expected match at dy={dy}"));
            assert_eq!(res.item_id, "ID_TestWide_0", "Wrong ID at dy={dy}");
            assert!(
                !res.uncertain && res.score >= 0.785,
                "Expected confirmed match at dy={dy}, got score={} uncertain={}",
                res.score,
                res.uncertain
            );
        }
    }

    #[test]
    fn finalize_ranked_scores_preserves_passing_cdiff_against_higher_cdiff_shift() {
        let vspec = VisionSpec::default();
        let lib = NativeIconLibrary::from_spec_and_blobs(&vspec, "[]", "{}");
        let mut scores: HashMap<&str, (f32, f32, f32)> = HashMap::new();
        let mut raw_dots: HashMap<&str, f32> = HashMap::new();
        // Shift A scored slightly higher (0.828) with cdiff=15.4 (> 15.0),
        // while Shift B scored 0.823 with cdiff=14.4 (<= 15.0).
        scores.insert("ID_Target", (0.828, 15.4, 0.823));
        scores.insert("ID_Other", (0.660, 12.0, 0.660));
        raw_dots.insert("ID_Target", 0.855);
        raw_dots.insert("ID_Other", 0.670);

        let res = lib.finalize_ranked_scores(scores, &raw_dots).unwrap();
        assert_eq!(res.item_id, "ID_Target");
        assert!(
            !res.uncertain,
            "Passing cdiff<=15.0 shift (0.823) must not be invalidated by 0.828 shift with cdiff=15.4"
        );
    }
}
