//! Pure-Rust Declarative Character Growth, Mastery (Skull Overview & Sub-Tree),
//! Experience Timeline, Ability, and Profession Screen Scanner (`[` hotkey).
//!
//! 100% Game-Agnostic: all branch names, skill trees, tier row layouts, per-rank scaling
//! formulas, character keys, and profession aliases are injected declaratively from
//! `NativeStore` (`GameDataBundle.growth_seed`, `profession_and_cosmetics`, and SQLite
//! `HA_CanonicalDictionary`).

use std::collections::{HashMap, HashSet};

use pa_db::{NativeStore, ProfessionObs, ProfessionSaveOutcome};
use pa_protocol::ScreenRect;
use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::ocr::{recognize_bgr_winrt_boxes, recognize_bgr_winrt_lines, OcrTextBox};
use crate::ops::resize_bgr_area;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum GrowthScanStatusKind {
    #[default]
    Synced,
    PartialSynced,
    ProtectedHold,
    UnreadableHold,
    PreviewOnly,
    UnknownScreen,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct NativeGrowthScanResult {
    pub screen_kind: String, // "mastery_overview" | "mastery_branch" | "xp" | "profession" | "ability" | "cosmetic" | "chateau_crafting" | "unknown"
    #[serde(default)]
    pub status_kind: GrowthScanStatusKind,
    pub detected_branch: Option<String>,
    pub branch_boxes: HashMap<String, ScreenRect>,
    pub node_boxes: HashMap<String, ScreenRect>,
    pub hovered_skill_id: Option<String>,
    pub remaining_points: Option<i64>,
    pub scanned_level: Option<i64>,
    pub scanned_xp: Option<(i64, i64)>,
    pub scanned_xp_pct: Option<f64>,
    pub scanned_prestige: Option<i64>,
    pub scanned_professions: Vec<(String, i64)>,
    pub scanned_skill_ranks: HashMap<String, i64>,
    pub updates_applied: Vec<String>,
    pub status_message: String,
    pub growth_state: Value,
    #[serde(default)]
    pub cosmetic_detail: Option<Value>,
}

fn compact_norm(s: &str) -> String {
    s.chars()
        .filter(|c| c.is_alphanumeric())
        .flat_map(|c| c.to_lowercase())
        .collect()
}

fn crop_bgr(bgr: &[u8], fw: usize, fh: usize, x: usize, y: usize, cw: usize, ch: usize) -> Option<Vec<u8>> {
    if cw < 2 || ch < 2 || x + cw > fw || y + ch > fh || bgr.len() < fw * fh * 3 {
        return None;
    }
    let mut out = vec![0u8; cw * ch * 3];
    for r in 0..ch {
        let so = ((y + r) * fw + x) * 3;
        let doff = r * cw * 3;
        out[doff..doff + cw * 3].copy_from_slice(&bgr[so..so + cw * 3]);
    }
    Some(out)
}

fn bgr_to_gray(bgr: &[u8], w: usize, h: usize) -> Vec<u8> {
    let mut g = Vec::with_capacity(w * h);
    for px in bgr.chunks_exact(3).take(w * h) {
        g.push(((px[0] as u32 * 29 + px[1] as u32 * 150 + px[2] as u32 * 77 + 128) >> 8) as u8);
    }
    g
}

fn bgr_max_channel(bgr: &[u8], w: usize, h: usize) -> Vec<u8> {
    let mut m = Vec::with_capacity(w * h);
    for px in bgr.chunks_exact(3).take(w * h) {
        m.push(px[0].max(px[1]).max(px[2]));
    }
    m
}

fn gray_inverted_stretched_bgr(gray: &[u8], w: usize, h: usize, scale: usize, denom: i32, pad: usize) -> (Vec<u8>, usize, usize) {
    let gray_bgr: Vec<u8> = gray.iter().flat_map(|&v| [v, v, v]).collect();
    let uw = w * scale.max(1);
    let uh = h * scale.max(1);
    let up = if scale > 1 {
        resize_bgr_area(&gray_bgr, w, h, uw, uh)
    } else {
        gray_bgr
    };
    let ow = uw + pad * 2;
    let oh = uh + pad * 2;
    let mut out = vec![255u8; ow * oh * 3];
    let d = denom.max(40);
    for r in 0..uh {
        for c in 0..uw {
            let v = up[(r * uw + c) * 3] as i32;
            let inv = (255 - (v * 255 / d)).clamp(0, 255) as u8;
            let o = ((r + pad) * ow + (c + pad)) * 3;
            out[o] = inv;
            out[o + 1] = inv;
            out[o + 2] = inv;
        }
    }
    (out, ow, oh)
}

fn rgb_to_hsv_pixel(b: u8, g: u8, r: u8) -> (u8, u8, u8) {
    let rf = r as f32;
    let gf = g as f32;
    let bf = b as f32;
    let mx = rf.max(gf).max(bf);
    let mn = rf.min(gf).min(bf);
    let diff = mx - mn;
    let v = mx.round() as u8;
    let s = if mx > 1e-3 {
        ((diff / mx) * 255.0).round() as u8
    } else {
        0
    };
    let h_deg = if diff <= 1e-3 {
        0.0
    } else if (mx - rf).abs() < 1e-3 {
        60.0 * (((gf - bf) / diff).rem_euclid(6.0))
    } else if (mx - gf).abs() < 1e-3 {
        60.0 * (((bf - rf) / diff) + 2.0)
    } else {
        60.0 * (((rf - gf) / diff) + 4.0)
    };
    ((h_deg * 0.5).round() as u8, s, v) // OpenCV H range [0..180]
}

fn extract_nearby_int(anchor: &OcrTextBox, boxes: &[OcrTextBox], lo: i64, hi: i64, max_dx: i32, max_dy: i32) -> Option<i64> {
    let num_re = Regex::new(r"\b(\d{1,3})\b").ok()?;
    for cap in num_re.captures_iter(&anchor.text) {
        if let Ok(v) = cap[1].parse::<i64>() {
            if (lo..=hi).contains(&v) {
                return Some(v);
            }
        }
    }
    let acx = anchor.x + anchor.w / 2;
    let acy = anchor.y + anchor.h / 2;
    let mut best: Option<(i32, i64)> = None;
    for b in boxes {
        let bcx = b.x + b.w / 2;
        let bcy = b.y + b.h / 2;
        let dx = (bcx - acx).abs();
        let dy = (bcy - acy).abs();
        if dx == 0 && dy == 0 {
            continue;
        }
        if dx > max_dx || dy > max_dy {
            continue;
        }
        for cap in num_re.captures_iter(&b.text) {
            if let Ok(v) = cap[1].parse::<i64>() {
                if (lo..=hi).contains(&v) {
                    let dist = dx + dy * 2;
                    if best.is_none_or(|(bd, _)| dist < bd) {
                        best = Some((dist, v));
                    }
                    break;
                }
            }
        }
    }
    best.map(|(_, v)| v)
}

/// Detect horizontal Experience (`경험치`) diamond milestone timeline + `cur_xp / next_xp`.
fn scan_xp_timeline(bgr: &[u8], w: usize, h: usize, boxes: &[OcrTextBox]) -> (bool, Option<i64>, Option<i64>, Option<i64>) {
    if w < 640 || h < 400 || bgr.len() < w * h * 3 {
        return (false, None, None, None);
    }
    let body_text: String = boxes
        .iter()
        .filter(|b| b.y >= (h as i32 * 9) / 100)
        .map(|b| b.text.as_str())
        .collect::<Vec<_>>()
        .join(" ");
    if ["패시브", "전술", "궁극", "자동 해금", "초기화", "강화"]
        .iter()
        .any(|tok| body_text.contains(tok))
    {
        return (false, None, None, None);
    }

    // Active top bar tab underline check
    let mut top_xp_active = false;
    for tb in boxes.iter().filter(|b| b.y < (h as i32 * 9) / 100) {
        let tc = compact_norm(&tb.text);
        if ["경험치", "경험처", "경험지", "experience"]
            .iter()
            .any(|k| tc.contains(k))
        {
            let ux0 = (tb.x - 6).max(0) as usize;
            let ux1 = ((tb.x + tb.w + 6) as usize).min(w);
            let uy0 = (tb.y + tb.h).max(0) as usize;
            let uy1 = (uy0 + (h / 40).max(6)).min(h);
            let mut ul_max = 0u8;
            for yy in uy0..uy1 {
                for xx in ux0..ux1 {
                    let o = (yy * w + xx) * 3;
                    ul_max = ul_max.max(bgr[o]).max(bgr[o + 1]).max(bgr[o + 2]);
                }
            }
            if ul_max >= 160 {
                top_xp_active = true;
                break;
            }
        }
    }

    let ratio_re = Regex::new(r"(\d{1,3}(?:,\d{3})+|\d{2,7})\s*/\s*(\d{1,3}(?:,\d{3})+|\d{3,7})").ok();
    let has_xp_kw = top_xp_active
        || ["경험치", "프레스티지", "정신의 씨앗", "Mastery", "mastery", "Prestige"]
            .iter()
            .any(|k| body_text.contains(k))
        || ratio_re.as_ref().is_some_and(|re| re.is_match(&body_text));

    // Locate horizontal timeline axis `yc` in `[0.245h .. 0.335h]`
    let y0 = (h * 245) / 1000;
    let y1 = ((h * 335) / 1000).min(h);
    let mut best_yc = (y0 + y1) / 2;
    let mut best_row_sum = 0u64;
    for yy in y0..y1 {
        let mut rs = 0u64;
        for xx in 0..w {
            let o = (yy * w + xx) * 3;
            rs += bgr[o] as u64 + bgr[o + 1] as u64 + bgr[o + 2] as u64;
        }
        if rs > best_row_sum {
            best_row_sum = rs;
            best_yc = yy;
        }
    }
    let yc = best_yc;
    let rd = ((h as f32 * 0.0205).round() as usize).max(11);

    let mut peaks: Vec<usize> = Vec::new();
    if yc > rd + 4 && yc + rd + 5 < h && w > rd * 2 + 16 {
        let mut top_v = vec![0f32; w];
        let mut bot_v = vec![0f32; w];
        let mut row_c = vec![0f32; w];
        for xx in 0..w {
            for yy in (yc - rd - 3)..=(yc - rd + 3) {
                let o = (yy * w + xx) * 3;
                let g = ((bgr[o] as u32 * 29 + bgr[o + 1] as u32 * 150 + bgr[o + 2] as u32 * 77) >> 8) as f32;
                top_v[xx] = top_v[xx].max(g);
            }
            for yy in (yc + rd - 3)..=(yc + rd + 3) {
                let o = (yy * w + xx) * 3;
                let g = ((bgr[o] as u32 * 29 + bgr[o + 1] as u32 * 150 + bgr[o + 2] as u32 * 77) >> 8) as f32;
                bot_v[xx] = bot_v[xx].max(g);
            }
            for yy in yc.saturating_sub(2)..=(yc + 2).min(h - 1) {
                let o = (yy * w + xx) * 3;
                let g = ((bgr[o] as u32 * 29 + bgr[o + 1] as u32 * 150 + bgr[o + 2] as u32 * 77) >> 8) as f32;
                row_c[xx] = row_c[xx].max(g);
            }
        }
        let mut scored: Vec<(f32, usize)> = Vec::new();
        for xx in (rd + 4)..(w - rd - 4) {
            let sc = top_v[xx].min(bot_v[xx]) + 0.5 * row_c[xx - rd].min(row_c[xx + rd]);
            if sc >= 130.0 {
                scored.push((sc, xx));
            }
        }
        scored.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
        let min_sep = (w * 14 / 100).max(60);
        for (_, cx) in scored {
            if peaks.iter().any(|&px| cx.abs_diff(px) < min_sep) {
                continue;
            }
            // Reject solid bright blocks (diamond center background around digits has dark pixels)
            let mut min_center = 255u8;
            for yy in yc.saturating_sub(6)..=(yc + 6).min(h - 1) {
                for xx in cx.saturating_sub(6)..=(cx + 6).min(w - 1) {
                    let o = (yy * w + xx) * 3;
                    let g = ((bgr[o] as u32 * 29 + bgr[o + 1] as u32 * 150 + bgr[o + 2] as u32 * 77) >> 8) as u8;
                    min_center = min_center.min(g);
                }
            }
            if min_center > 125 {
                continue;
            }
            peaks.push(cx);
            if peaks.len() >= 6 {
                break;
            }
        }
        peaks.sort_unstable();
    }

    if !has_xp_kw && peaks.len() < 3 {
        return (false, None, None, None);
    }

    // Bright white vertical progress spark along timeline band (excluding diamond interiors)
    let mut white_col = vec![0u32; w];
    for yy in y0..y1 {
        for xx in 0..w {
            let o = (yy * w + xx) * 3;
            if bgr[o] >= 212 && bgr[o + 1] >= 212 && bgr[o + 2] >= 212 {
                white_col[xx] += 1;
            }
        }
    }
    for &cx in &peaks {
        let s0 = cx.saturating_sub(rd + 8);
        let s1 = (cx + rd + 9).min(w);
        for v in &mut white_col[s0..s1] {
            *v = 0;
        }
    }
    let spark_x = white_col
        .iter()
        .enumerate()
        .max_by_key(|(_, &c)| c)
        .and_then(|(idx, &c)| (c >= 6).then_some(idx));

    let mut scanned_lvl: Option<i64> = None;
    if peaks.len() >= 2 {
        let gold_thresh = ((rd * rd) as f32 * 0.16).round() as usize;
        let gold_thresh = gold_thresh.max(24);
        let rx_g = rd + 5;
        let mut is_gold = Vec::with_capacity(peaks.len());
        for &cx in &peaks {
            let mut g_cnt = 0usize;
            for yy in yc.saturating_sub(rx_g)..=(yc + rx_g).min(h - 1) {
                for xx in cx.saturating_sub(rx_g)..=(cx + rx_g).min(w - 1) {
                    let o = (yy * w + xx) * 3;
                    let pb = bgr[o] as i32;
                    let pg = bgr[o + 1] as i32;
                    let pr = bgr[o + 2] as i32;
                    if (pr - pb) >= 34 && pr >= 112 && pg >= 68 {
                        g_cnt += 1;
                    }
                }
            }
            is_gold.push(g_cnt >= gold_thresh);
        }

        let mut base_votes: HashMap<i64, i32> = HashMap::new();
        // 1) Votes from full-frame boxes near diamond centers
        for (i_d, &cx) in peaks.iter().enumerate() {
            for b in boxes {
                let bcx = b.x + b.w / 2;
                let bcy = b.y + b.h / 2;
                if (bcx - cx as i32).abs() <= (rd as i32 * 6) / 5
                    && (bcy - yc as i32).abs() <= (rd as i32 * 5) / 4
                {
                    if let Ok(val) = b.text.trim().parse::<i64>() {
                        if (1..=100).contains(&val) {
                            let bv = val - (i_d as i64);
                            if (0..=100).contains(&bv) {
                                *base_votes.entry(bv).or_insert(0) += 1;
                            }
                        }
                    }
                }
            }
        }

        // 2) Tight Manhattan-masked 3x inverted strip OCR across all diamonds
        let r_in = ((h as f32 * 0.013).round() as usize).max(10);
        let side = r_in * 2 + 1;
        let up_side = side * 3;
        let tile_w = up_side + 44;
        let tile_h = up_side + 28;
        let comb_w = tile_w * peaks.len();
        let mut combined = vec![255u8; comb_w * tile_h * 3];
        let mut built_all = true;
        for (t_idx, &cx) in peaks.iter().enumerate() {
            if yc < r_in || yc + r_in + 1 > h || cx < r_in || cx + r_in + 1 > w {
                built_all = false;
                break;
            }
            let mut clean_bgr = vec![0u8; side * side * 3];
            let man_lim = ((r_in as f32) * 1.18) as i32;
            for dy in 0..side {
                for dx in 0..side {
                    let sy = dy as i32 - r_in as i32;
                    let sx = dx as i32 - r_in as i32;
                    if sx.abs() + sy.abs() <= man_lim {
                        let o = ((yc - r_in + dy) * w + (cx - r_in + dx)) * 3;
                        let g = ((bgr[o] as u32 * 29 + bgr[o + 1] as u32 * 150 + bgr[o + 2] as u32 * 77) >> 8) as u8;
                        let co = (dy * side + dx) * 3;
                        clean_bgr[co] = g;
                        clean_bgr[co + 1] = g;
                        clean_bgr[co + 2] = g;
                    }
                }
            }
            let up = resize_bgr_area(&clean_bgr, side, side, up_side, up_side);
            let x_off = t_idx * tile_w + 22;
            for r in 0..up_side {
                for c in 0..up_side {
                    let v = up[(r * up_side + c) * 3] as i32;
                    let inv = (255 - (v * 255 / 185)).clamp(0, 255) as u8;
                    let dst = ((r + 14) * comb_w + (x_off + c)) * 3;
                    combined[dst] = inv;
                    combined[dst + 1] = inv;
                    combined[dst + 2] = inv;
                }
            }
        }
        if built_all {
            if let Ok(d_boxes) = recognize_bgr_winrt_boxes(&combined, comb_w, tile_h, "en-US") {
                let d_re = Regex::new(r"\d{1,3}").ok();
                for db in d_boxes {
                    let Some(ref re) = d_re else { continue };
                    let nums: Vec<i64> = re
                        .find_iter(&db.text)
                        .filter_map(|m| m.as_str().parse::<i64>().ok())
                        .filter(|v| (1..=100).contains(v))
                        .collect();
                    if nums.is_empty() {
                        continue;
                    }
                    for (k_n, val) in nums.iter().enumerate() {
                        let frac = (k_n as f32 + 0.5) / (nums.len() as f32);
                        let sample_x = db.x as f32 + (db.w.max(1) as f32) * frac;
                        let t_idx = ((sample_x as usize) / tile_w).min(peaks.len() - 1);
                        let bv = *val - (t_idx as i64);
                        if (0..=100).contains(&bv) {
                            *base_votes.entry(bv).or_insert(0) += 3;
                        }
                    }
                }
            }
        }

        if let Some((&best_base, _)) = base_votes.iter().max_by_key(|(k, v)| (*v, *k)) {
            let diamond_lvls: Vec<i64> = (0..peaks.len()).map(|i| best_base + i as i64).collect();
            let reached: Vec<i64> = diamond_lvls
                .iter()
                .zip(is_gold.iter())
                .filter_map(|(&lv, &g)| (g && (1..=100).contains(&lv)).then_some(lv))
                .collect();
            if let Some(&mx_lv) = reached.iter().max() {
                scanned_lvl = Some(mx_lv);
            } else if let Some(sx) = spark_x {
                let left: Vec<i64> = diamond_lvls
                    .iter()
                    .zip(peaks.iter())
                    .filter_map(|(&lv, &cx)| (cx <= sx + rd / 2 && (1..=100).contains(&lv)).then_some(lv))
                    .collect();
                scanned_lvl = left
                    .into_iter()
                    .max()
                    .or_else(|| Some((diamond_lvls[0] - 1).max(1)));
            } else if (1..=100).contains(&diamond_lvls[0]) {
                scanned_lvl = Some((diamond_lvls[0] - 1).max(1));
            }
        }
    }

    // Luminance-split `cur_xp / next_xp` crop directly below `spark_x`
    let mut cur_xp: Option<i64> = None;
    let mut next_xp: Option<i64> = None;
    let ref_x = spark_x.unwrap_or(w / 2);
    let xy0 = (h * 328) / 1000;
    let xy1 = ((h * 364) / 1000).min(h);
    let half_w = (w * 85) / 1000;
    let xx0 = ref_x.saturating_sub(half_w);
    let xx1 = (ref_x + half_w).min(w);
    if xy1 > xy0 + 6 && xx1 > xx0 + 20 {
        let cw = xx1 - xx0;
        let ch = xy1 - xy0;
        if let Some(xcrop) = crop_bgr(bgr, w, h, xx0, xy0, cw, ch) {
            let xgray = bgr_to_gray(&xcrop, cw, ch);
            let mut col_max = vec![0u8; cw];
            for r in 0..ch {
                for c in 0..cw {
                    col_max[c] = col_max[c].max(xgray[r * cw + c]);
                }
            }
            let bright_xs: Vec<usize> = col_max
                .iter()
                .enumerate()
                .filter_map(|(i, &v)| (v >= 170).then_some(i))
                .collect();
            if bright_xs.len() >= 3 {
                let bx0 = bright_xs[0].saturating_sub(3);
                let bx1 = (bright_xs[bright_xs.len() - 1] + 4).min(cw);
                let r_start = (bright_xs[bright_xs.len() - 1] + 3).min(cw);
                let dim_xs: Vec<usize> = (r_start..cw).filter(|&c| col_max[c] >= 65).collect();
                if dim_xs.len() >= 4 && bx1 > bx0 + 3 {
                    // Skip narrow `/` slash run if separated
                    let mut runs: Vec<(usize, usize)> = Vec::new();
                    let mut sx = dim_xs[0];
                    let mut px = sx;
                    for &ix in &dim_xs[1..] {
                        if ix <= px + 2 {
                            px = ix;
                        } else {
                            runs.push((sx, px + 1));
                            sx = ix;
                            px = ix;
                        }
                    }
                    runs.push((sx, px + 1));
                    let dx0 = if runs.len() >= 2 && (runs[0].1 - runs[0].0) <= (ch / 3).max(10) {
                        runs[1].0.saturating_sub(2)
                    } else {
                        runs[0].0.saturating_sub(2)
                    };
                    let dx1 = (runs[runs.len() - 1].1 + 3).min(cw);
                    if dx1 > dx0 + 3 {
                        let lw = bx1 - bx0;
                        let rw = dx1 - dx0;
                        let mut lg = vec![0u8; lw * ch];
                        let mut rg = vec![0u8; rw * ch];
                        for r in 0..ch {
                            lg[r * lw..(r + 1) * lw].copy_from_slice(&xgray[r * cw + bx0..r * cw + bx1]);
                            rg[r * rw..(r + 1) * rw].copy_from_slice(&xgray[r * cw + dx0..r * cw + dx1]);
                        }
                        let (l_inv, luw, luh) = gray_inverted_stretched_bgr(&lg, lw, ch, 3, 185, 8);
                        let (r_inv, ruw, ruh) = gray_inverted_stretched_bgr(&rg, rw, ch, 3, 105, 8);
                        let th = luh.max(ruh) + 16;
                        let tw = luw + ruw + 64;
                        let mut canvas = vec![255u8; tw * th * 3];
                        for r in 0..luh {
                            let src = r * luw * 3;
                            let dst = ((r + 8) * tw + 8) * 3;
                            canvas[dst..dst + luw * 3].copy_from_slice(&l_inv[src..src + luw * 3]);
                        }
                        let ox = 8 + luw + 48;
                        for r in 0..ruh {
                            let src = r * ruw * 3;
                            let dst = ((r + 8) * tw + ox) * 3;
                            canvas[dst..dst + ruw * 3].copy_from_slice(&r_inv[src..src + ruw * 3]);
                        }
                        if let Ok(xlines) = recognize_bgr_winrt_lines(&canvas, tw, th, "en-US") {
                            let joined = xlines.join(" ");
                            if let Ok(nre) = Regex::new(r"\d[\d,]*") {
                                let xnums: Vec<i64> = nre
                                    .find_iter(&joined)
                                    .filter_map(|m| m.as_str().replace(',', "").parse::<i64>().ok())
                                    .collect();
                                if xnums.len() >= 2 && xnums[1] >= 100 && xnums[0] >= 0 && xnums[0] <= xnums[1] * 2 {
                                    cur_xp = Some(xnums[0]);
                                    next_xp = Some(xnums[1]);
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    if (cur_xp.is_none() || next_xp.is_none()) && ratio_re.is_some() {
        if let Some(cap) = ratio_re.as_ref().and_then(|re| re.captures(&body_text)) {
            let c = cap[1].replace(',', "").parse::<i64>().ok();
            let n = cap[2].replace(',', "").parse::<i64>().ok();
            if let (Some(cv), Some(nv)) = (c, n) {
                if nv >= 100 && cv >= 0 && cv <= nv * 2 {
                    cur_xp = Some(cv);
                    next_xp = Some(nv);
                }
            }
        }
    }

    (true, scanned_lvl, cur_xp, next_xp)
}

/// Read remaining Mastery points (`0..91`) from the right Mastery panel (`x = 70%..98% w`, `y = 36%..92% h`).
fn read_mastery_points_right_panel(bgr: &[u8], w: usize, h: usize, boxes: &[OcrTextBox]) -> Option<i64> {
    let parse_after_point_kw = |txt: &str| -> Option<i64> {
        let pos = txt.find("포인트").or_else(|| txt.find("Points")).or_else(|| txt.find("POINTS"))?;
        let mut after = &txt[pos..];
        for stop in ["초기화", "강화", "리셋", "Reset", "Upgrade"] {
            if let Some(sp) = after.find(stop) {
                after = &after[..sp];
            }
        }
        let re = Regex::new(r"\b(\d{1,2})\b").ok()?;
        let v = re.captures(after)?[1].parse::<i64>().ok()?;
        (0..=91).contains(&v).then_some(v)
    };

    let mut rp_boxes: Vec<&OcrTextBox> = boxes
        .iter()
        .filter(|b| b.x >= (w as i32 * 68) / 100 && b.y >= (h as i32 * 34) / 100 && b.y <= (h as i32 * 94) / 100)
        .collect();
    rp_boxes.sort_by_key(|b| (b.y, b.x));
    let rp_joined = rp_boxes.iter().map(|b| b.text.as_str()).collect::<Vec<_>>().join(" ");
    if let Some(v) = parse_after_point_kw(&rp_joined) {
        return Some(v);
    }

    let rx0 = (w * 70) / 100;
    let rx1 = ((w * 98) / 100).min(w);
    let ry0 = (h * 36) / 100;
    let ry1 = ((h * 92) / 100).min(h);
    let pw = rx1.saturating_sub(rx0);
    let ph = ry1.saturating_sub(ry0);
    let panel = crop_bgr(bgr, w, h, rx0, ry0, pw, ph)?;

    // Check header y hint from `포인트`/`숙련` box or first bright row
    let hdr_y = rp_boxes
        .iter()
        .find(|b| b.text.contains("포인트") || b.text.contains("숙련"))
        .map(|b| (b.y as usize).saturating_sub(ry0))
        .unwrap_or_else(|| {
            let pg = bgr_to_gray(&panel, pw, ph);
            (0..ph)
                .find(|&r| pg[r * pw..(r + 1) * pw].iter().copied().max().unwrap_or(0) >= 120)
                .unwrap_or(ph / 4)
        });

    let dy0 = (hdr_y + (h * 16 / 1000).max(12)).min(ph.saturating_sub(2));
    let dy1 = (hdr_y + (h * 115 / 1000).max(58)).min(ph);
    let dx0 = (pw * 15) / 100;
    let dx1 = ((pw * 85) / 100).min(pw);
    if dy1 > dy0 + 10 && dx1 > dx0 + 10 {
        let dw = dx1 - dx0;
        let dh = dy1 - dy0;
        if let Some(droi) = crop_bgr(&panel, pw, ph, dx0, dy0, dw, dh) {
            let dgray = bgr_to_gray(&droi, dw, dh);
            for thresh in [130u8, 78u8] {
                // Connected components on `dgray >= thresh` to separate left skull emblem (~35x42)
                // from right-side digit glyph(s) (`0`..`91`, ~12..26px tall)!
                let mut vis = vec![false; dw * dh];
                let mut stack = Vec::new();
                let mut comps: Vec<(usize, usize, usize, usize, usize)> = Vec::new(); // (x, y, w, h, area)
                for r in 0..dh {
                    for c in (dw / 8)..(dw * 7 / 8) {
                        let idx = r * dw + c;
                        if dgray[idx] < thresh || vis[idx] {
                            continue;
                        }
                        vis[idx] = true;
                        stack.clear();
                        stack.push((c, r));
                        let (mut x0, mut x1, mut y0, mut y1, mut area) = (c, c, r, r, 0usize);
                        while let Some((cx, cy)) = stack.pop() {
                            area += 1;
                            x0 = x0.min(cx);
                            x1 = x1.max(cx);
                            y0 = y0.min(cy);
                            y1 = y1.max(cy);
                            for (nx, ny) in [
                                (cx.saturating_sub(1), cy),
                                ((cx + 1).min(dw - 1), cy),
                                (cx, cy.saturating_sub(1)),
                                (cx, (cy + 1).min(dh - 1)),
                            ] {
                                let ni = ny * dw + nx;
                                if dgray[ni] >= thresh && !vis[ni] {
                                    vis[ni] = true;
                                    stack.push((nx, ny));
                                }
                            }
                        }
                        if area >= 14 {
                            comps.push((x0, y0, x1 - x0 + 1, y1 - y0 + 1, area));
                        }
                    }
                }
                let emblem = comps
                    .iter()
                    .copied()
                    .filter(|&(cx, _, cw, ch, ca)| {
                        ca >= 220
                            && cw >= (h * 24 / 1000).max(20)
                            && ch >= (h * 28 / 1000).max(24)
                            && cx < (dw * 62) / 100
                    })
                    .max_by_key(|c| c.4);

                let digit_cands: Vec<(usize, usize, usize, usize)> = if let Some((ex, ey, ew, eh, _)) = emblem {
                    let ey_mid = ey as f32 + eh as f32 * 0.5;
                    comps
                        .iter()
                        .filter_map(|&(cx, cy, cw, ch, ca)| {
                            let cy_mid = cy as f32 + ch as f32 * 0.5;
                            (ca >= 16
                                && ch >= (h * 11 / 1000).max(10)
                                && ch <= (h * 42 / 1000).max(36)
                                && cx >= ex + ew + 3
                                && cx <= ex + ew + (dw * 28 / 100).max(70)
                                && (cy_mid - ey_mid).abs() <= eh as f32 * 0.55)
                                .then_some((cx, cy, cw, ch))
                        })
                        .collect()
                } else {
                    comps
                        .iter()
                        .filter_map(|&(cx, cy, cw, ch, ca)| {
                            (ca >= 16
                                && ch >= (h * 11 / 1000).max(10)
                                && cw <= (dw * 60) / 100)
                                .then_some((cx, cy, cw, ch))
                        })
                        .collect()
                };

                if !digit_cands.is_empty() {
                    let min_x = digit_cands.iter().map(|c| c.0).min().unwrap();
                    let min_y = digit_cands.iter().map(|c| c.1).min().unwrap();
                    let max_x = digit_cands.iter().map(|c| c.0 + c.2 - 1).max().unwrap();
                    let max_y = digit_cands.iter().map(|c| c.1 + c.3 - 1).max().unwrap();

                    // Topological enclosed-hole check on single-digit '0' (immune to italic slant!)
                    let gw = max_x - min_x + 1;
                    let gh = max_y - min_y + 1;
                    let aspect = (gw as f32) / (gh.max(1) as f32);
                    let is_hollow_zero = if digit_cands.len() == 1 && (0.34..=0.98).contains(&aspect) && gh >= 11 && gw >= 5 {
                        let mut bg_vis = vec![false; gw * gh];
                        let mut bg_stack = Vec::new();
                        let mut enclosed_holes = 0usize;
                        let mut max_hole_h = 0usize;
                        for rr in 0..gh {
                            for cc in 0..gw {
                                let bi = rr * gw + cc;
                                if bg_vis[bi] || dgray[(min_y + rr) * dw + (min_x + cc)] >= thresh {
                                    continue;
                                }
                                bg_vis[bi] = true;
                                bg_stack.clear();
                                bg_stack.push((cc, rr));
                                let mut touches_edge = false;
                                let mut hy0 = rr;
                                let mut hy1 = rr;
                                let mut h_area = 0usize;
                                while let Some((bc, br)) = bg_stack.pop() {
                                    h_area += 1;
                                    hy0 = hy0.min(br);
                                    hy1 = hy1.max(br);
                                    if bc == 0 || bc + 1 == gw || br == 0 || br + 1 == gh {
                                        touches_edge = true;
                                    }
                                    for (nc, nr) in [
                                        (bc.saturating_sub(1), br),
                                        ((bc + 1).min(gw - 1), br),
                                        (bc, br.saturating_sub(1)),
                                        (bc, (br + 1).min(gh - 1)),
                                    ] {
                                        let ni = nr * gw + nc;
                                        if !bg_vis[ni] && dgray[(min_y + nr) * dw + (min_x + nc)] < thresh {
                                            bg_vis[ni] = true;
                                            bg_stack.push((nc, nr));
                                        }
                                    }
                                }
                                if !touches_edge && h_area >= 4 {
                                    enclosed_holes += 1;
                                    max_hole_h = max_hole_h.max(hy1 - hy0 + 1);
                                }
                            }
                        }
                        enclosed_holes == 1 && max_hole_h >= (gh * 38) / 100
                    } else {
                        false
                    };

                    let tx0 = min_x.saturating_sub(5);
                    let tx1 = (max_x + 6).min(dw);
                    let ty0 = min_y.saturating_sub(5);
                    let ty1 = (max_y + 6).min(dh);
                    let tw = tx1 - tx0;
                    let th = ty1 - ty0;
                    let mut sub_g = vec![0u8; tw * th];
                    for r in 0..th {
                        sub_g[r * tw..(r + 1) * tw]
                            .copy_from_slice(&dgray[(ty0 + r) * dw + tx0..(ty0 + r) * dw + tx1]);
                    }
                    let (up_inv, uw, uh) = gray_inverted_stretched_bgr(&sub_g, tw, th, 4, 175, 12);
                    if let Ok(lines) = recognize_bgr_winrt_lines(&up_inv, uw, uh, "en-US") {
                        let raw_d = lines.join("").trim().to_string();
                        if let Ok(re) = Regex::new(r"\d+") {
                            if let Some(m) = re.find(&raw_d) {
                                if let Ok(v) = m.as_str().parse::<i64>() {
                                    if (0..=91).contains(&v) {
                                        return Some(v);
                                    }
                                }
                            }
                        }
                        if is_hollow_zero || matches!(raw_d.as_str(), "O" | "o" | "ㅇ") {
                            return Some(0);
                        }
                    } else if is_hollow_zero {
                        return Some(0);
                    }
                    if is_hollow_zero {
                        return Some(0);
                    }
                }
            }
        }
    }
    None
}





/// Integral-image `31x31` local-background-subtracted Mastery sub-tree square tile row detector.
fn detect_mastery_tile_rows(bgr: &[u8], w: usize, h: usize) -> Vec<Vec<ScreenRect>> {
    if w < 640 || h < 400 || bgr.len() < w * h * 3 {
        return Vec::new();
    }
    let gx0 = (w * 14) / 100;
    let gx1 = (w * 64) / 100;
    let gy0 = (h * 14) / 100;
    let gy1 = (h * 892) / 1000;
    let rw = gx1.saturating_sub(gx0);
    let rh = gy1.saturating_sub(gy0);
    let Some(roi) = crop_bgr(bgr, w, h, gx0, gy0, rw, rh) else {
        return Vec::new();
    };
    let mx = bgr_max_channel(&roi, rw, rh);

    // Build integral image for O(1) 31x31 box mean
    let iw = rw + 1;
    let mut integ = vec![0u64; iw * (rh + 1)];
    for r in 0..rh {
        let mut row_s = 0u64;
        for c in 0..rw {
            row_s += mx[r * rw + c] as u64;
            integ[(r + 1) * iw + (c + 1)] = integ[r * iw + (c + 1)] + row_s;
        }
    }
    let mut fg = vec![0u8; rw * rh];
    for r in 0..rh {
        let y0 = r.saturating_sub(15);
        let y1 = (r + 16).min(rh);
        for c in 0..rw {
            let x0 = c.saturating_sub(15);
            let x1 = (c + 16).min(rw);
            let sum = integ[y1 * iw + x1] + integ[y0 * iw + x0] - integ[y1 * iw + x0] - integ[y0 * iw + x1];
            let area = ((y1 - y0) * (x1 - x0)).max(1) as u64;
            let bg = (sum / area) as i32;
            let v = mx[r * rw + c] as i32;
            if v >= 55 && (v - bg) >= 17 {
                fg[r * rw + c] = 1;
            }
        }
    }
    // 3x3 morphological dilate -> erode (close) so thin ornate borders connect cleanly
    let mut dil = vec![0u8; rw * rh];
    for r in 1..rh.saturating_sub(1) {
        for c in 1..rw.saturating_sub(1) {
            let mut hit = 0u8;
            for dy in 0..3 {
                for dx in 0..3 {
                    hit |= fg[(r + dy - 1) * rw + (c + dx - 1)];
                }
            }
            dil[r * rw + c] = hit;
        }
    }

    // BFS connected components (shortest-side UI height handles 16:9, 16:10, and 21:9 cleanly)
    let ui_h = (h as f32).min(w as f32 * 9.0 / 16.0);
    let min_s = ((ui_h * 0.072).round() as i32).max(36);
    let max_s = (ui_h * 0.125).round() as i32;
    let max_tile_bot = (h * 885 / 1000) as i32;
    let mut vis = vec![false; rw * rh];
    let mut stack = Vec::with_capacity(512);
    let mut boxes: Vec<ScreenRect> = Vec::new();

    for r in 0..rh {
        for c in 0..rw {
            let idx0 = r * rw + c;
            if dil[idx0] == 0 || vis[idx0] {
                continue;
            }
            vis[idx0] = true;
            stack.clear();
            stack.push((c, r));
            let mut x0 = c;
            let mut x1 = c;
            let mut y0 = r;
            let mut y1 = r;
            let mut area = 0usize;
            while let Some((cx, cy)) = stack.pop() {
                area += 1;
                x0 = x0.min(cx);
                x1 = x1.max(cx);
                y0 = y0.min(cy);
                y1 = y1.max(cy);
                for (nx, ny) in [
                    (cx.saturating_sub(1), cy),
                    ((cx + 1).min(rw - 1), cy),
                    (cx, cy.saturating_sub(1)),
                    (cx, (cy + 1).min(rh - 1)),
                ] {
                    let ni = ny * rw + nx;
                    if dil[ni] != 0 && !vis[ni] {
                        vis[ni] = true;
                        stack.push((nx, ny));
                    }
                }
            }
            let cw = (x1 - x0 + 1) as i32;
            let ch = (y1 - y0 + 1) as i32;
            let abs_y = gy0 as i32 + y0 as i32;
            if cw >= min_s && cw <= max_s && ch >= min_s && ch <= max_s && (abs_y + ch) <= max_tile_bot {
                let asp = (cw as f32) / (ch.max(1) as f32);
                if (0.84..=1.18).contains(&asp) && area >= ((cw * ch) as usize) / 10 {
                    boxes.push(ScreenRect {
                        x: gx0 as i32 + x0 as i32,
                        y: abs_y,
                        w: cw,
                        h: ch,
                    });
                }
            }
        }
    }
    if boxes.is_empty() {
        return Vec::new();
    }

    let mut hs: Vec<i32> = boxes.iter().map(|b| b.h).collect();
    hs.sort_unstable();
    let med_h = hs[hs.len() / 2] as f32;
    boxes.sort_by_key(|b| b.y + b.h / 2);

    let mut clusters: Vec<(f32, Vec<ScreenRect>)> = Vec::new();
    for b in boxes {
        let cy = b.y as f32 + (b.h as f32) * 0.5;
        if let Some(last) = clusters.last_mut() {
            if (cy - last.0).abs() <= med_h * 0.45 {
                last.1.push(b);
                let sum_cy: f32 = last.1.iter().map(|r| r.y as f32 + r.h as f32 * 0.5).sum();
                last.0 = sum_cy / (last.1.len() as f32);
                continue;
            }
        }
        clusters.push((cy, vec![b]));
    }
    let mut rows = Vec::with_capacity(clusters.len());
    for (_, mut rboxes) in clusters {
        rboxes.sort_by_key(|b| b.x);
        rows.push(rboxes);
    }
    rows
}

const DIGIT_PATTERNS_12X8: [(i64, [&str; 12]); 6] = [
    (
        0,
        [
            "..######", "..######", ".###..##", ".##...##", ".##...##", ".##...##",
            "###...##", "###...##", "###..##.", "###.###.", "######..", ".###....",
        ],
    ),
    (
        1,
        [
            "########", "########", "..######", "..######", "..######", "..####..",
            "######..", "#####...", "###.....", "######..", "######..", "######..",
        ],
    ),
    (
        2,
        [
            "..#####.", ".#######", ".##...##", "......##", ".....###", "....###.",
            "...###..", "..###...", ".###....", "###.....", "########", "########",
        ],
    ),
    (
        3,
        [
            "...####.", "...#####", "......##", "......##", "...####.", "..####..",
            "...####.", "....###.", "....###.", "....###.", "######..", ".###....",
        ],
    ),
    (
        4,
        [
            "......#.", "......#.", ".....##.", "...####.", "..#####.", ".##..##.",
            "##..###.", "########", "########", "....##..", "....##..", "...###..",
        ],
    ),
    (
        5,
        [
            "....####", "...#####", "..##....", "..###...", "..###...", "...##...",
            "...###..", "...###..", "...##...", "...##...", ".###....", "###.....",
        ],
    ),
];

fn has_enclosed_dark_hole(crop: &[u8], nw: usize, nh: usize) -> bool {
    if nw < 4 || nh < 6 || crop.len() < nw * nh {
        return false;
    }
    let mut bg_vis = vec![false; nw * nh];
    let mut stack = Vec::new();
    let mut enclosed = 0usize;
    let mut max_hh = 0usize;
    for r in 0..nh {
        for c in 0..nw {
            let idx = r * nw + c;
            if bg_vis[idx] || crop[idx] > 0 {
                continue;
            }
            bg_vis[idx] = true;
            stack.clear();
            stack.push((c, r));
            let mut touches_edge = false;
            let mut y0 = r;
            let mut y1 = r;
            let mut area = 0usize;
            while let Some((cx, cy)) = stack.pop() {
                area += 1;
                y0 = y0.min(cy);
                y1 = y1.max(cy);
                if cx == 0 || cx + 1 == nw || cy == 0 || cy + 1 == nh {
                    touches_edge = true;
                }
                for (nx, ny) in [
                    (cx.saturating_sub(1), cy),
                    ((cx + 1).min(nw - 1), cy),
                    (cx, cy.saturating_sub(1)),
                    (cx, (cy + 1).min(nh - 1)),
                ] {
                    let ni = ny * nw + nx;
                    if !bg_vis[ni] && crop[ni] == 0 {
                        bg_vis[ni] = true;
                        stack.push((nx, ny));
                    }
                }
            }
            if !touches_edge && area >= 2 {
                enclosed += 1;
                max_hh = max_hh.max(y1 - y0 + 1);
            }
        }
    }
    enclosed >= 1 && max_hh >= (nh * 28) / 100
}

fn match_badge_digit_glyph(crop: &[u8], nw: usize, nh: usize, max_rank: i64, is_invested: bool) -> Option<i64> {
    if nh < 4 || nw < 2 || crop.len() < nw * nh {
        return None;
    }
    let cy0 = (nh / 2).saturating_sub(1);
    let cy1 = (nh / 2 + 1).min(nh).max(cy0 + 1);
    let cx0 = (nw / 2).saturating_sub(1);
    let cx1 = (nw / 2 + 1).min(nw).max(cx0 + 1);
    let mut ctr_on = 0usize;
    let mut ctr_n = 0usize;
    for r in cy0..cy1 {
        for c in cx0..cx1 {
            ctr_n += 1;
            if crop[r * nw + c] > 0 {
                ctr_on += 1;
            }
        }
    }
    let ctr_ratio = if ctr_n > 0 {
        ctr_on as f32 / ctr_n as f32
    } else {
        0.0
    };
    let hollow_zero = has_enclosed_dark_hole(crop, nw, nh);
    if !is_invested && (hollow_zero || ctr_ratio <= 0.22) {
        return Some(0);
    }
    let asp = (nw as f32) / (nh.max(1) as f32);
    // Narrow solid stem `'1'` (including slanted italic `'1'` in `1/1` crimson/steel combat trees where `r_sat` is low!)
    if asp <= 0.55 && !hollow_zero && (is_invested || ctr_ratio >= 0.34) {
        return Some(1);
    }
    if max_rank <= 1 && !hollow_zero && ctr_ratio >= 0.42 {
        return Some(1);
    }

    // Resize binary crop to 8x12
    let crop_bgr: Vec<u8> = crop.iter().flat_map(|&v| [v, v, v]).collect();
    let norm = resize_bgr_area(&crop_bgr, nw, nh, 8, 12);
    let mut b = [0.0f32; 96];
    let mut vec = [0.0f32; 96];
    let mut vnsq = 0.0f32;
    for i in 0..96 {
        let on = norm[i * 3] > 90;
        b[i] = if on { 1.0 } else { 0.0 };
        vec[i] = if on { 1.0 } else { -1.0 };
        vnsq += vec[i] * vec[i];
    }
    if vnsq < 1e-6 {
        return None;
    }
    let vinv = 1.0 / vnsq.sqrt();
    for v in &mut vec {
        *v *= vinv;
    }

    // Even when a tile has colorful artwork (`is_invested == true`), an unmistakable hollow `'0'`
    // without a `'4'` crossbar MUST be recognized as `0` instead of forced into `1..5`!
    let crossbar4: f32 = b[7 * 8..9 * 8].iter().sum::<f32>() / 16.0;
    if hollow_zero && ctr_ratio <= 0.24 && !(max_rank >= 4 && crossbar4 >= 0.72) {
        return Some(0);
    }

    // Evaluate all valid digits `0..=max_rank` on glyph shape so neither low-saturation combat
    // tiles (`1..5`) nor high-saturation uninvested tiles (`0`) are biased by border/art color!
    let mut best: Option<(f32, i64)> = None;
    for &(d, rows) in &DIGIT_PATTERNS_12X8 {
        if d > max_rank.min(5) {
            continue;
        }
        if !is_invested && hollow_zero && ctr_ratio <= 0.26 && d != 0 {
            continue;
        }
        let mut pat = [0.0f32; 96];
        let mut pnsq = 0.0f32;
        for (ri, rstr) in rows.iter().enumerate() {
            for (ci, ch) in rstr.bytes().enumerate().take(8) {
                let pv = if ch == b'#' { 1.0 } else { -1.0 };
                pat[ri * 8 + ci] = pv;
                pnsq += pv * pv;
            }
        }
        let pinv = 1.0 / pnsq.sqrt();
        let mut sc: f32 = vec
            .iter()
            .zip(pat.iter())
            .map(|(x, y)| x * (*y * pinv))
            .sum();

        if d == 4 {
            let crossbar: f32 = b[7 * 8..9 * 8].iter().sum::<f32>() / 16.0;
            let tl_ink: f32 = (0..4).flat_map(|r| [b[r * 8], b[r * 8 + 1]]).sum::<f32>() / 8.0;
            if crossbar >= 0.72 && (1.0 - tl_ink) >= 0.75 {
                sc += 0.14;
            }
        } else if d == 5 {
            let ur_ink: f32 = (2..6)
                .flat_map(|r| [b[r * 8 + 5], b[r * 8 + 6], b[r * 8 + 7]])
                .sum::<f32>()
                / 12.0;
            let top_bar: f32 = (0..2)
                .flat_map(|r| [b[r * 8 + 4], b[r * 8 + 5], b[r * 8 + 6], b[r * 8 + 7]])
                .sum::<f32>()
                / 8.0;
            if (1.0 - ur_ink) >= 0.85 && top_bar >= 0.65 {
                sc += 0.14;
            }
        } else if d == 3 {
            let ul_ink: f32 = (2..4).flat_map(|r| [b[r * 8], b[r * 8 + 1], b[r * 8 + 2]]).sum::<f32>() / 6.0;
            let r_arc: f32 = (1..4).flat_map(|r| [b[r * 8 + 6], b[r * 8 + 7]]).sum::<f32>() / 6.0;
            if (1.0 - ul_ink) >= 0.85 && r_arc >= 0.65 {
                sc += 0.12;
            }
        }

        if sc >= 0.28 && best.is_none_or(|(bs, _)| sc > bs) {
            best = Some((sc, d));
        }
    }
    best.map(|(_, d)| d)
}

/// Classify a single Mastery sub-tree tile
/// `(rank_opt, selection_ring_ratio, valid_tile, exact_zero_confirmed)`.
fn classify_mastery_tile(
    tile_bgr: &[u8],
    tw: usize,
    th: usize,
    max_rank: i64,
) -> (Option<i64>, f32, bool, bool) {
    if tw < 32 || th < 32 || tile_bgr.len() < tw * th * 3 {
        return (None, 0.0, false, false);
    }
    let bw = ((tw as f32 * 0.06).round() as usize).clamp(4, 8);
    let sel_bw = (bw / 2).max(2);
    let mut ring_v = Vec::new();
    let mut all_v = Vec::with_capacity(tw * th);
    let mut ring_s_sum = 0f32;
    let mut ring_n = 0usize;
    let mut gold_cnt = 0usize;
    let mut sel_cnt = 0usize;
    let mut sel_n = 0usize;
    let mut art_s_sum = 0f32;
    let mut art_n = 0usize;
    let mut hsv_buf = Vec::with_capacity(tw * th);

    for r in 0..th {
        for c in 0..tw {
            let o = (r * tw + c) * 3;
            let (h_v, s_v, v_v) = rgb_to_hsv_pixel(tile_bgr[o], tile_bgr[o + 1], tile_bgr[o + 2]);
            hsv_buf.push((h_v, s_v, v_v));
            all_v.push(v_v);
            if r < bw || r >= th - bw || c < bw || c >= tw - bw {
                ring_v.push(v_v);
                ring_s_sum += s_v as f32;
                ring_n += 1;
                // Include gold/amber (`10..=38`) AND crimson/bronze (`0..=10`, `165..=180`) invested borders!
                if (h_v <= 38 || h_v >= 165) && s_v >= 42 && v_v >= 112 {
                    gold_cnt += 1;
                }
            } else {
                art_s_sum += s_v as f32;
                art_n += 1;
            }
            if r < sel_bw || r >= th - sel_bw || c < sel_bw || c >= tw - sel_bw {
                sel_n += 1;
                if v_v >= 210 && s_v <= 85 {
                    sel_cnt += 1;
                }
            }
        }
    }
    ring_v.sort_unstable();
    all_v.sort_unstable();
    let p90 = ring_v.get((ring_v.len() * 9) / 10).copied().unwrap_or(0) as f32;
    let p15 = all_v.get((all_v.len() * 15) / 100).copied().unwrap_or(0) as f32;
    if (p90 - p15) < 16.0 {
        return (None, 0.0, false, false);
    }

    let gold_ratio = gold_cnt as f32 / (ring_n.max(1) as f32);
    let r_sat = ring_s_sum / (ring_n.max(1) as f32);
    let art_s = art_s_sum / (art_n.max(1) as f32);
    let sel_ratio = sel_cnt as f32 / (sel_n.max(1) as f32);
    let is_invested = r_sat >= 56.0 || art_s >= 64.0 || gold_ratio >= 0.20;

    // Top-right crimson padlock on uninvested higher-tier tiles
    if !is_invested {
        let mut red_cnt = 0usize;
        let mut tr_n = 0usize;
        for r in (th * 8 / 100)..(th * 30 / 100) {
            for c in (tw * 70 / 100)..(tw * 92 / 100) {
                let o = (r * tw + c) * 3;
                let g_c = tile_bgr[o + 1] as i32;
                let r_c = tile_bgr[o + 2] as i32;
                tr_n += 1;
                if r_c >= 120 && g_c <= 125 && (r_c - g_c) >= 45 {
                    red_cnt += 1;
                }
            }
        }
        if tr_n > 0 && (red_cnt as f32 / tr_n as f32) >= 0.035 {
            return (Some(0), sel_ratio, true, true);
        }
    }

    // Bottom-right white `N/M` badge numerator (`x = 54%..97% tw`, `y = 72%..97% th`)
    let mut glyph_rk: Option<i64> = None;
    let bx0 = (tw * 54) / 100;
    let bx1 = ((tw * 97) / 100).min(tw);
    let by0 = (th * 72) / 100;
    let by1 = ((th * 97) / 100).min(th);
    if bx1 > bx0 + 6 && by1 > by0 + 6 {
        let bw_b = bx1 - bx0;
        let bh_b = by1 - by0;
        let mut white = vec![0u8; bw_b * bh_b];
        for r in 0..bh_b {
            for c in 0..bw_b {
                let (_, sv, vv) = hsv_buf[(by0 + r) * tw + (bx0 + c)];
                if vv >= 155 && sv <= 85 {
                    white[r * bw_b + c] = 255;
                }
            }
        }
        // Connected components on `white`
        let mut vis = vec![false; bw_b * bh_b];
        let mut stack = Vec::new();
        let mut comps: Vec<(usize, usize, usize, usize)> = Vec::new();
        for r in 0..bh_b {
            for c in 0..bw_b {
                let idx = r * bw_b + c;
                if white[idx] == 0 || vis[idx] {
                    continue;
                }
                vis[idx] = true;
                stack.clear();
                stack.push((c, r));
                let (mut x0, mut x1, mut y0, mut y1, mut area) = (c, c, r, r, 0usize);
                while let Some((cx, cy)) = stack.pop() {
                    area += 1;
                    x0 = x0.min(cx);
                    x1 = x1.max(cx);
                    y0 = y0.min(cy);
                    y1 = y1.max(cy);
                    for (nx, ny) in [
                        (cx.saturating_sub(1), cy),
                        ((cx + 1).min(bw_b - 1), cy),
                        (cx, cy.saturating_sub(1)),
                        (cx, (cy + 1).min(bh_b - 1)),
                    ] {
                        let ni = ny * bw_b + nx;
                        if white[ni] != 0 && !vis[ni] {
                            vis[ni] = true;
                            stack.push((nx, ny));
                        }
                    }
                }
                let cw = x1 - x0 + 1;
                let ch = y1 - y0 + 1;
                let mid_x = x0 as f32 + cw as f32 * 0.5;
                let mid_y = y0 as f32 + ch as f32 * 0.5;
                if area >= 4
                    && ch >= ((bh_b * 24) / 100).max(5)
                    && cw <= (bw_b * 38) / 100
                    && mid_x >= bw_b as f32 * 0.28
                    && mid_x <= bw_b as f32 * 0.68
                    && mid_y >= bh_b as f32 * 0.10
                    && mid_y <= bh_b as f32 * 0.62
                {
                    comps.push((x0, y0, cw, ch));
                }
            }
        }
        comps.sort_by_key(|t| t.0);
        if let Some(&(nx, ny, nw, nh)) = comps.first() {
            let mut sub = vec![0u8; nw * nh];
            for r in 0..nh {
                sub[r * nw..(r + 1) * nw].copy_from_slice(&white[(ny + r) * bw_b + nx..(ny + r) * bw_b + nx + nw]);
            }
            if let Some(d) = match_badge_digit_glyph(&sub, nw, nh, max_rank, is_invested) {
                glyph_rk = Some(d.min(max_rank));
            }
        }
    }

    // Fast path: clearly uninvested tile reading `0`
    if glyph_rk == Some(0) && !is_invested {
        return (Some(0), sel_ratio, true, true);
    }

    // Tight 4x inverted `N/M` OCR verification whenever glyph matching missed OR color/glyph disagree
    // OR a positive rank lacks a strong invested gold border — explicit `0/M` OCR ALWAYS wins over color!
    let need_ocr_verify = glyph_rk.is_none()
        || (glyph_rk == Some(0) && is_invested)
        || glyph_rk.is_some_and(|v| v > 0 && (!is_invested || (r_sat < 68.0 && gold_ratio < 0.28)));
    if need_ocr_verify {
        if let Some(bbgr) = crop_bgr(tile_bgr, tw, th, tw * 52 / 100, th * 70 / 100, tw * 46 / 100, th * 28 / 100) {
            let bw2 = tw * 46 / 100;
            let bh2 = th * 28 / 100;
            let bg = bgr_to_gray(&bbgr, bw2, bh2);
            let (inv, uw, uh) = gray_inverted_stretched_bgr(&bg, bw2, bh2, 4, 180, 10);
            if let Ok(lines) = recognize_bgr_winrt_lines(&inv, uw, uh, "en-US") {
                let joined = lines.join(" ");
                if let Ok(re) = Regex::new(r"(\d)\s*/\s*(\d)") {
                    if let Some(cap) = re.captures(&joined) {
                        let cv = cap[1].parse::<i64>().unwrap_or(-1);
                        let mv = cap[2].parse::<i64>().unwrap_or(-1);
                        if mv == max_rank && (0..=max_rank).contains(&cv) {
                            return (Some(cv), sel_ratio, true, cv == 0);
                        }
                    }
                }
            }
        }
    }

    if let Some(d) = glyph_rk {
        return (Some(d), sel_ratio, true, d == 0);
    }

    // NEVER fabricate `max_rank` (`5/5`) purely from warm border pixels when no digit was readable!
    if !is_invested {
        return (Some(0), sel_ratio, true, false);
    }
    (None, sel_ratio, true, false)
}

/// 2nd-stage Mastery rank verifier using right-panel description arrow (`15% → 20%`)
/// or declarative per-rank scaling (`100% / 20% = 5`).
fn infer_rank_from_right_description(
    skill_id: &str,
    right_desc: &str,
    max_rank: i64,
    scaling_map: Option<&serde_json::Map<String, Value>>,
) -> Option<i64> {
    if right_desc.trim().is_empty() || max_rank <= 1 {
        return None;
    }
    // 2A. Universal linear arrow formula (`cur -> nxt`)
    if let Ok(arrow_re) = Regex::new(r"(\d+(?:\.\d+)?)\s*(?:%|m|칸)?\s*(?:→|->|=>|─>|—>|~)\s*(\d+(?:\.\d+)?)") {
        for cap in arrow_re.captures_iter(right_desc) {
            let cur_v = cap[1].parse::<f64>().unwrap_or(0.0);
            let nxt_v = cap[2].parse::<f64>().unwrap_or(0.0);
            let step = nxt_v - cur_v;
            if step > 0.0 && cur_v > 0.0 {
                let est = (cur_v / step).round() as i64;
                let tol = (step * 0.12).max(0.25);
                if (1..max_rank).contains(&est) && (cur_v - (est as f64) * step).abs() <= tol {
                    return Some(est);
                }
            }
        }
    }
    // 2B. Declarative single-value per-rank scaling (`100% / 20% = 5`)
    let arr = scaling_map?.get(skill_id)?.as_array()?;
    let per_rank = arr.first()?.as_f64()?;
    let unit = arr.get(1).and_then(Value::as_str).unwrap_or("");
    if per_rank <= 0.0 {
        return None;
    }
    let clean = Regex::new(r"\d+\s*/\s*\d+")
        .ok()?
        .replace_all(right_desc, " ")
        .into_owned();
    let pat = match unit {
        "%" => r"(\d+(?:\.\d+)?)\s*%",
        "m" => r"(?i)(\d+(?:\.\d+)?)\s*m\b",
        _ => r"\b(\d+(?:\.\d+)?)\b",
    };
    let val_re = Regex::new(pat).ok()?;
    for cap in val_re.captures_iter(&clean) {
        let val = cap[1].parse::<f64>().unwrap_or(0.0);
        if val <= 0.0 {
            continue;
        }
        let est = (val / per_rank).round() as i64;
        let tol = (per_rank * 0.12).max(0.25);
        if (2..=max_rank).contains(&est) && (val - (est as f64) * per_rank).abs() <= tol {
            return Some(est);
        }
    }
    None
}





fn roman_token_to_tier(raw: &str) -> Option<i64> {
    let s = raw.trim();
    if s.is_empty() || s.len() > 10 {
        return None;
    }
    let re = Regex::new(r"[IVX1l|!ㅣIY]+").ok()?;
    for m in re.find_iter(s) {
        let cleaned = m
            .as_str()
            .to_uppercase()
            .replace(['1', 'L', '|', '!', 'ㅣ'], "I")
            .replace("IY", "IV");
        let t = match cleaned.as_str() {
            "I" => Some(1),
            "II" => Some(2),
            "III" => Some(3),
            "IV" => Some(4),
            "V" => Some(5),
            "VI" => Some(6),
            "VII" => Some(7),
            "VIII" => Some(8),
            _ => None,
        };
        if t.is_some() {
            return t;
        }
    }
    None
}



/// Scan a live BGR24 game window frame on `[` press (or left-click auto-rescan) and persist updates into `NativeStore`.
pub fn scan_and_persist_growth_screen(
    bgr: &[u8],
    w: usize,
    h: usize,
    store: &mut NativeStore,
    persist: bool,
    monotonic_ranks: bool,
) -> NativeGrowthScanResult {
    let boxes = recognize_bgr_winrt_boxes(bgr, w, h, "ko").unwrap_or_default();
    scan_and_persist_growth_screen_with_boxes(bgr, w, h, boxes, store, persist, monotonic_ranks)
}

/// Lock-friendly variant where full-frame WinRT OCR `boxes` were already recognized outside `store.lock()`.
pub fn scan_and_persist_growth_screen_with_boxes(
    bgr: &[u8],
    w: usize,
    h: usize,
    boxes: Vec<OcrTextBox>,
    store: &mut NativeStore,
    persist: bool,
    monotonic_ranks: bool,
) -> NativeGrowthScanResult {
    if let Some(res) = crate::cosmetic_scan::try_scan_cosmetic_or_crafting(bgr, w, h, &boxes, store, persist) {
        return res;
    }
    let body_boxes: Vec<&OcrTextBox> = boxes.iter().filter(|b| b.y >= (h as i32 * 68) / 1000).collect();
    let body_text = body_boxes.iter().map(|b| b.text.as_str()).collect::<Vec<_>>().join(" ");
    let body_compact = compact_norm(&body_text);

    // Load declarative metadata from `store.bundle` + `HA_CanonicalDictionary`
    let dict_branches = store.load_dictionary_aliases("branch");
    let dict_skills = store.load_dictionary_aliases("skill");
    let dict_profs = store.load_dictionary_aliases("profession");

    // 1. Branch metadata & OCR alias index
    let mut branch_defs: Vec<(String, String, String)> = Vec::new();
    let mut branch_aliases: HashMap<String, Vec<String>> = HashMap::new();
    if let Some(brs) = store.bundle.growth_seed.get("mastery_branches").and_then(Value::as_array) {
        for b in brs {
            let bk = b.get("branch").and_then(Value::as_str).unwrap_or("").to_string();
            let bko = b.get("name_ko").and_then(Value::as_str).unwrap_or(&bk).to_string();
            let ben = b.get("name_en").and_then(Value::as_str).unwrap_or(&bk).to_string();
            if bk.is_empty() {
                continue;
            }
            let mut als = vec![compact_norm(&bko), compact_norm(&ben)];
            if let Some(d_als) = dict_branches.get(&bk) {
                for da in d_als {
                    let cn = compact_norm(da);
                    if !cn.is_empty() && !als.contains(&cn) {
                        als.push(cn);
                    }
                }
            }
            // Common 1-jamo WinRT confusions on dim gold labels
            match bk.as_str() {
                "cunning" => als.extend(["기묘".into(), "기쿄".into()]),
                "physiology" => als.extend(["신제".into(), "산체".into()]),
                "survival" => als.push("생준".into()),
                "arms" => als.push("근접".into()),
                "martial" => als.push("총기".into()),
                _ => {}
            }
            branch_aliases.insert(bk.clone(), als);
            branch_defs.push((bk, bko, ben));
        }
    }

    // Skill catalog from `all_tree_skills` + `seed_skills`
    let mut all_skills: HashMap<String, Value> = HashMap::new();
    if let Some(sks) = store.bundle.growth_seed.get("seed_skills").and_then(Value::as_array) {
        for sk in sks {
            if let Some(sid) = sk.get("skill_id").and_then(Value::as_str) {
                all_skills.insert(sid.to_string(), sk.clone());
            }
        }
    }
    if let Some(sks) = store.bundle.growth_seed.get("all_tree_skills").and_then(Value::as_array) {
        for sk in sks {
            if let Some(sid) = sk.get("skill_id").and_then(Value::as_str) {
                all_skills.insert(sid.to_string(), sk.clone());
            }
        }
    }
    let extra_skill_aliases = store.bundle.growth_seed.get("skill_scan_aliases").and_then(Value::as_object);

    let mut skill_alias_map: HashMap<String, Vec<String>> = HashMap::new();
    for (sid, sk) in &all_skills {
        let mut als = Vec::new();
        if let Some(ko) = sk.get("name_ko").and_then(Value::as_str) {
            let base = ko.split('(').next().unwrap_or(ko).trim();
            let ck = compact_norm(base);
            if ck.chars().count() >= 2 {
                als.push(ck);
            }
        }
        if let Some(en) = sk.get("name_en").and_then(Value::as_str) {
            let ce = compact_norm(en);
            if ce.len() >= 4 {
                als.push(ce);
            }
        }
        if let Some(d_als) = dict_skills.get(sid) {
            for da in d_als {
                let cn = compact_norm(da.split('(').next().unwrap_or(da));
                if cn.chars().count() >= 2 && !als.contains(&cn) {
                    als.push(cn);
                }
            }
        }
        if let Some(ex_arr) = extra_skill_aliases.and_then(|m| m.get(sid)).and_then(Value::as_array) {
            for ex in ex_arr.iter().filter_map(Value::as_str) {
                let cn = compact_norm(ex);
                if cn.chars().count() >= 2 && !als.contains(&cn) {
                    als.push(cn);
                }
            }
        }
        skill_alias_map.insert(sid.clone(), als);
    }

    // Detect branch boxes on screen
    let mut branch_boxes: HashMap<String, ScreenRect> = HashMap::new();
    for (bk, bko, _) in &branch_defs {
        let ko_key = compact_norm(bko);
        let Some(als) = branch_aliases.get(bk) else { continue };
        for b in &body_boxes {
            let cn = compact_norm(&b.text);
            if cn.is_empty() || cn.chars().count() > 16 || cn.contains("총기장인") {
                continue;
            }
            if als.iter().any(|a| !a.is_empty() && cn == *a)
                || (ko_key.chars().count() >= 2 && cn.contains(&ko_key) && cn.chars().count() <= ko_key.chars().count() + 3)
            {
                branch_boxes.insert(
                    bk.clone(),
                    ScreenRect {
                        x: b.x,
                        y: b.y,
                        w: b.w,
                        h: b.h,
                    },
                );
                break;
            }
        }
    }

    let tile_rows = detect_mastery_tile_rows(bgr, w, h);
    let is_tile_subtree = tile_rows.iter().map(Vec::len).sum::<usize>() >= 2 && tile_rows.len() >= 2;

    // Contrast-enhanced center skull pass when 1..2 skull branch labels matched on overview
    if !is_tile_subtree && (1..3).contains(&branch_boxes.len()) {
        if ["숙련", "포인트", "초기화", "기교", "신체", "생존", "근접", "총기"]
            .iter()
            .any(|k| body_text.contains(k))
        {
            let sx0 = (w * 22) / 100;
            let sx1 = (w * 78) / 100;
            let sy0 = (h * 7) / 100;
            let sy1 = (h * 86) / 100;
            if let Some(scrop) = crop_bgr(bgr, w, h, sx0, sy0, sx1 - sx0, sy1 - sy0) {
                let sg = bgr_to_gray(&scrop, sx1 - sx0, sy1 - sy0);
                let (sinv, suw, suh) = gray_inverted_stretched_bgr(&sg, sx1 - sx0, sy1 - sy0, 1, 175, 0);
                if let Ok(sboxes) = recognize_bgr_winrt_boxes(&sinv, suw, suh, "ko") {
                    for sb in sboxes {
                        let sc = compact_norm(&sb.text);
                        if sc.is_empty() || sc.chars().count() > 14 || sc.contains("총기장인") {
                            continue;
                        }
                        for (bk, bko, _) in &branch_defs {
                            if branch_boxes.contains_key(bk) {
                                continue;
                            }
                            let ko_k = compact_norm(bko);
                            if branch_aliases
                                .get(bk)
                                .is_some_and(|als| als.iter().any(|a| !a.is_empty() && sc == *a))
                                || (ko_k.chars().count() >= 2 && sc.contains(&ko_k))
                            {
                                branch_boxes.insert(
                                    bk.clone(),
                                    ScreenRect {
                                        x: sx0 as i32 + sb.x,
                                        y: sy0 as i32 + sb.y,
                                        w: sb.w,
                                        h: sb.h,
                                    },
                                );
                            }
                        }
                    }
                }
            }
        }
    }

    let mut updates = Vec::new();

    // =========================================================================
    // A. MASTERY SKULL OVERVIEW (`screen_kind = "mastery_overview"`)
    // =========================================================================
    let is_skull_overview = !is_tile_subtree
        && (branch_boxes.len() >= 3
            || (branch_boxes.len() >= 2
                && ["숙련", "포인트", "초기화"].iter().any(|k| body_text.contains(k))));
    if is_skull_overview {
        // Canonical 5-branch skull anchor fallbacks for any dim label missed by OCR
        let anchors = [
            ("cunning", 0.465f32, 0.165f32),
            ("physiology", 0.340, 0.435),
            ("survival", 0.585, 0.435),
            ("arms", 0.365, 0.695),
            ("martial", 0.565, 0.695),
        ];
        for (bk, ax, ay) in anchors {
            branch_boxes.entry(bk.to_string()).or_insert(ScreenRect {
                x: (w as f32 * ax).round() as i32,
                y: (h as f32 * ay).round() as i32,
                w: (w as f32 * 0.055).round() as i32,
                h: (h as f32 * 0.032).round() as i32,
            });
        }

        let rem_pts = read_mastery_points_right_panel(bgr, w, h, &boxes);
        if persist {
            if let Some(pts) = rem_pts {
                if store.active_profile().mastery_points != pts {
                    store.set_mastery_points(pts);
                    updates.push(format!("잔여 숙련 포인트 {pts}pt 동기화"));
                }
            }
        }

        // Parse hovered branch tooltip `N 할당된 포인트` / `N Allocated Points` (for non-Lv.1 initial sync!)
        let alloc_re = Regex::new(
            r"(?i)(\d{1,2})\s*(?:할당된\s*포인트|할당\s*포인트|할당된|allocated\s*points?)",
        )
        .ok();
        let alloc_label_re =
            Regex::new(r"(?i)(?:할당된\s*포인트|할당\s*포인트|allocated\s*points?)").ok();
        let mut alloc_hit: Option<(i64, i32, i32)> = None;
        for b in &body_boxes {
            if let Some(cap) = alloc_re.as_ref().and_then(|re| re.captures(&b.text)) {
                if let Ok(pts) = cap[1].parse::<i64>() {
                    if (0..=91).contains(&pts) {
                        alloc_hit = Some((pts, b.x, b.y));
                        break;
                    }
                }
            } else if alloc_label_re.as_ref().is_some_and(|re| re.is_match(&b.text)) {
                if let Some(pts) = extract_nearby_int(
                    b,
                    &boxes,
                    0,
                    91,
                    (w as i32 * 10) / 100,
                    (h as i32 * 4) / 100,
                ) {
                    alloc_hit = Some((pts, b.x, b.y));
                    break;
                }
            }
        }
        if let Some((apts, ax, ay)) = alloc_hit {
            // Find the branch title located directly above the `N 할당된 포인트` line inside the hover card
            let mut hovered_branch: Option<(String, String, i32)> = None;
            let max_dy = (h as i32 * 18) / 100;
            let max_dx = (w as i32 * 22) / 100;
            for b in &body_boxes {
                let dy = ay - b.y;
                let dx = (ax - b.x).abs();
                if dy <= 0 || dy > max_dy || dx > max_dx {
                    continue;
                }
                let cn = compact_norm(&b.text);
                if cn.is_empty() || cn.chars().count() > 16 || cn.contains("총기장인") {
                    continue;
                }
                for (bk, bko, _) in &branch_defs {
                    let ko_k = compact_norm(bko);
                    let matched = branch_aliases
                        .get(bk)
                        .is_some_and(|als| als.iter().any(|a| !a.is_empty() && cn == *a))
                        || (ko_k.chars().count() >= 2 && cn.contains(&ko_k));
                    if matched {
                        let dist = dy + dx;
                        if hovered_branch.as_ref().map_or(true, |hb| dist < hb.2) {
                            hovered_branch = Some((bk.clone(), bko.clone(), dist));
                        }
                    }
                }
            }
            if let Some((bk, bko, _)) = hovered_branch {
                if persist {
                    store.set_branch_allocated_point(&bk, apts);
                }
                updates.push(format!("{bko} 할당된 포인트 {apts}pt 기록"));
            }
        }

        let gstate = store.build_full_growth_json();
        let bname = gstate["mastery_plan"]["build_name"]
            .as_str()
            .unwrap_or("미설정");
        let pt_lbl = gstate["mastery_plan"]["point_status_label"]
            .as_str()
            .unwrap_or("");
        let upd_suffix = if updates.is_empty() {
            String::new()
        } else {
            format!(" · {}", updates.join(" / "))
        };
        let ui_lang = store.ui_language();
        let status_msg = match ui_lang.as_str() {
            "en" => format!("Mastery overview scanned · {bname} ({pt_lbl}){upd_suffix}"),
            "zh" => format!("熟练度总览扫描完成 · {bname} ({pt_lbl}){upd_suffix}"),
            "ja" => format!("熟練度概要スキャン完了 · {bname} ({pt_lbl}){upd_suffix}"),
            _ => format!("숙련 개요(해골) 스캔 완료 · {bname} ({pt_lbl}){upd_suffix}"),
        };
        return NativeGrowthScanResult {
            screen_kind: "mastery_overview".into(),
            status_kind: if persist {
                GrowthScanStatusKind::Synced
            } else {
                GrowthScanStatusKind::PreviewOnly
            },
            detected_branch: None,
            branch_boxes,
            node_boxes: HashMap::new(),
            hovered_skill_id: None,
            remaining_points: rem_pts,
            scanned_level: None,
            scanned_xp: None,
            scanned_xp_pct: None,
            scanned_prestige: None,
            scanned_professions: Vec::new(),
            scanned_skill_ranks: HashMap::new(),
            updates_applied: updates,
            status_message: status_msg,
            growth_state: gstate,
            cosmetic_detail: None,
        };
    }

    // =========================================================================
    // B. PROFESSION 2-SLOT SCREEN (`screen_kind = "profession"`)
    // =========================================================================
    if !is_tile_subtree {
        let mut prof_order: Vec<(String, Vec<String>)> = Vec::new();
        if let Some(pobj) = store.bundle.profession_and_cosmetics.get("professions").and_then(Value::as_object) {
            for (pk, pv) in pobj {
                let mut als = Vec::new();
                let mut push_alias = |raw: &str| {
                    let cn = compact_norm(raw);
                    if cn.chars().count() >= 2 && !als.contains(&cn) {
                        als.push(cn);
                    }
                };
                for fld in ["name_ko", "short_ko", "name_en"] {
                    if let Some(s) = pv.get(fld).and_then(Value::as_str) {
                        let base = s.split('(').next().unwrap_or(s).trim();
                        push_alias(base);
                        if let Some((_, rhs)) = s.split_once('(') {
                            let inner = rhs.trim_end_matches(')').trim();
                            push_alias(inner);
                        }
                    }
                }
                if let Some(al_arr) = pv.get("aliases").and_then(Value::as_array) {
                    for a in al_arr.iter().filter_map(Value::as_str) {
                        push_alias(a);
                    }
                }
                if let Some(d_als) = dict_profs.get(pk) {
                    for da in d_als {
                        push_alias(da.split('(').next().unwrap_or(da));
                        if let Some((_, rhs)) = da.split_once('(') {
                            push_alias(rhs.trim_end_matches(')'));
                        }
                    }
                }
                prof_order.push((pk.clone(), als));
            }
        }
        // Match longest aliases first (`총기장인` before `장인`)
        prof_order.sort_by_key(|(_, als)| std::cmp::Reverse(als.iter().map(String::len).max().unwrap_or(0)));

        let scan_prof_boxes = |search_boxes: &[OcrTextBox]| -> Vec<(String, Option<i64>, i32)> {
            let min_y = (h as i32 * 68) / 1000;
            let mut hits: Vec<(String, Option<i64>, i32)> = Vec::new();
            let mut used_bi = HashSet::new();
            for (pk, als) in &prof_order {
                for (bi, b) in search_boxes.iter().enumerate() {
                    if b.y < min_y || used_bi.contains(&bi) {
                        continue;
                    }
                    let cn = compact_norm(&b.text);
                    if cn.is_empty() || cn.chars().count() > 32 {
                        continue;
                    }
                    if pk == "artificer"
                        && (cn.contains("총기")
                            || cn.contains("장비")
                            || cn.contains("등급")
                            || cn.contains("artisan"))
                    {
                        continue;
                    }
                    if als.iter().any(|al| !al.is_empty() && cn.contains(al)) {
                        let lvl_opt = extract_nearby_int(
                            b,
                            search_boxes,
                            1,
                            300,
                            (w as i32 * 28) / 100,
                            (h as i32 * 14) / 100,
                        );
                        used_bi.insert(bi);
                        hits.push((pk.clone(), lvl_opt, b.y));
                        break;
                    }
                }
            }
            hits
        };

        let mut prof_hits = scan_prof_boxes(&boxes);
        let mut combined_body_low = body_text.to_lowercase();
        if prof_hits.len() < 2 {
            // Run `en-US` pass whenever fewer than 2 professions were found (or any level is missing)
            if let Ok(en_boxes) = recognize_bgr_winrt_boxes(bgr, w, h, "en-US") {
                let en_hits = scan_prof_boxes(&en_boxes);
                if !en_hits.is_empty() {
                    for (epk, elv, ey) in en_hits {
                        if let Some(ex) = prof_hits.iter_mut().find(|(k, _, _)| k == &epk) {
                            if ex.1.is_none() && elv.is_some() {
                                ex.1 = elv;
                            }
                        } else {
                            prof_hits.push((epk, elv, ey));
                        }
                    }
                    combined_body_low.push(' ');
                    combined_body_low.push_str(
                        &en_boxes
                            .iter()
                            .map(|b| b.text.to_lowercase())
                            .collect::<Vec<_>>()
                            .join(" "),
                    );
                }
            }
        }

        let prof_ctx = !prof_hits.is_empty()
            && (prof_hits.len() >= 2
                || [
                    "채집", "제작", "수습", "견습", "숙련공", "전문가", "대가", "직업",
                    "기술 레벨", "/75", "/150", "/225", "/300",
                    "gathering", "crafting", "profession", "apprentice", "journeyman",
                    "expert", "artisan", "master", "skill level",
                ]
                .iter()
                .any(|k| body_text.contains(k) || combined_body_low.contains(k)));
        if prof_ctx {
            prof_hits.sort_by_key(|(_, lv, y)| (std::cmp::Reverse(lv.unwrap_or(0)), *y));
            let obs_vec: Vec<ProfessionObs> = prof_hits
                .into_iter()
                .take(2)
                .map(|(name, level, _)| ProfessionObs { name, level })
                .collect();
            let ui_lang = store.ui_language();
            let prof_meta_map = store
                .bundle
                .profession_and_cosmetics
                .get("professions")
                .and_then(Value::as_object);
            let prof_disp = |k: &str| -> String {
                prof_meta_map
                    .and_then(|m| m.get(k))
                    .map(|v| {
                        let p = pa_db::NativeStore::pick_json_lang_str(v, "name", &ui_lang);
                        if !p.is_empty() {
                            p.to_string()
                        } else {
                            v.get("short_ko")
                                .or_else(|| v.get("name_ko"))
                                .and_then(Value::as_str)
                                .unwrap_or(k)
                                .to_string()
                        }
                    })
                    .unwrap_or_else(|| k.to_string())
            };
            let status_msg;
            let status_kind;
            let mut saved_pairs: Vec<(String, i64)> = Vec::new();
            if persist {
                match store.apply_profession_observations(&obs_vec, false) {
                    Ok(ProfessionSaveOutcome::Updated(final_slots)) => {
                        let is_full_two =
                            obs_vec.len() >= 2 && obs_vec.iter().all(|o| o.level.is_some());
                        status_kind = if is_full_two {
                            GrowthScanStatusKind::Synced
                        } else {
                            GrowthScanStatusKind::PartialSynced
                        };
                        saved_pairs = final_slots;
                        for o in &obs_vec {
                            let eff_lv = saved_pairs
                                .iter()
                                .find(|(k, _)| k == &o.name)
                                .map(|(_, l)| *l)
                                .or(o.level)
                                .unwrap_or(1);
                            let lv_note = if o.level.is_some() {
                                format!("Lv.{eff_lv}")
                            } else {
                                match ui_lang.as_str() {
                                    "en" => format!("Lv.{eff_lv} kept"),
                                    "zh" => format!("保留 Lv.{eff_lv}"),
                                    "ja" => format!("Lv.{eff_lv} 維持"),
                                    _ => format!("Lv.{eff_lv} 유지"),
                                }
                            };
                            updates.push(match ui_lang.as_str() {
                                "en" => format!("{} {lv_note} synced", prof_disp(&o.name)),
                                "zh" => format!("{} {lv_note} 已保存", prof_disp(&o.name)),
                                "ja" => format!("{} {lv_note} 自動保存", prof_disp(&o.name)),
                                _ => format!("{} {lv_note} 자동 저장", prof_disp(&o.name)),
                            });
                        }
                        let desc = saved_pairs
                            .iter()
                            .map(|(k, l)| format!("{} Lv.{l}", prof_disp(k)))
                            .collect::<Vec<_>>()
                            .join(" + ");
                        status_msg = match ui_lang.as_str() {
                            "en" => format!("Saved {} profession(s): {desc}", saved_pairs.len()),
                            "zh" => format!("已自动保存 {} 个职业: {desc}", saved_pairs.len()),
                            "ja" => format!("職業{}枠を自動保存: {desc}", saved_pairs.len()),
                            _ => format!(
                                "직업 {}개 자동 저장 완료 (별도 저장 불필요): {desc}",
                                saved_pairs.len()
                            ),
                        };
                    }
                    Ok(ProfessionSaveOutcome::HeldThirdProfession { observed, existing }) => {
                        status_kind = GrowthScanStatusKind::ProtectedHold;
                        status_msg = match ui_lang.as_str() {
                            "en" => format!(
                                "Existing 2 slots ({} · {}) protected — only '{}' detected (change in Dashboard)",
                                prof_disp(&existing.0),
                                prof_disp(&existing.1),
                                prof_disp(&observed)
                            ),
                            "zh" => format!(
                                "已保护现有双职业（{} · {}）— 仅识别到“{}”（请在面板中切换）",
                                prof_disp(&existing.0),
                                prof_disp(&existing.1),
                                prof_disp(&observed)
                            ),
                            "ja" => format!(
                                "既存2職業（{} · {}）を保護 — 「{}」1件のみ検出（変更はダッシュボードで選択）",
                                prof_disp(&existing.0),
                                prof_disp(&existing.1),
                                prof_disp(&observed)
                            ),
                            _ => format!(
                                "기존 2직업({} · {}) 보호됨 — '{}' 1개만 인식되어 덮어쓰지 않음 (교체는 대시보드에서 선택)",
                                prof_disp(&existing.0),
                                prof_disp(&existing.1),
                                prof_disp(&observed)
                            ),
                        };
                    }
                    Err(e) => {
                        status_kind = GrowthScanStatusKind::UnreadableHold;
                        status_msg = match ui_lang.as_str() {
                            "en" => format!("Profession scan held: {e}"),
                            "zh" => format!("职业扫描暂缓保存: {e}"),
                            "ja" => format!("職業スキャン保存保留: {e}"),
                            _ => format!("직업 스캔 저장 보류: {e}"),
                        };
                    }
                }
            } else {
                status_kind = GrowthScanStatusKind::PreviewOnly;
                saved_pairs = obs_vec
                    .iter()
                    .map(|o| (o.name.clone(), o.level.unwrap_or(1)))
                    .collect();
                let desc = saved_pairs
                    .iter()
                    .map(|(k, l)| format!("{} Lv.{l}", prof_disp(k)))
                    .collect::<Vec<_>>()
                    .join(" + ");
                status_msg = match ui_lang.as_str() {
                    "en" => format!("Profession preview: {desc}"),
                    "zh" => format!("职业识别预览: {desc}"),
                    "ja" => format!("職業認識プレビュー: {desc}"),
                    _ => format!("직업 인식 미리보기: {desc}"),
                };
            }
            let gstate = store.build_full_growth_json();
            return NativeGrowthScanResult {
                screen_kind: "profession".into(),
                status_kind,
                detected_branch: None,
                branch_boxes: HashMap::new(),
                node_boxes: HashMap::new(),
                hovered_skill_id: None,
                remaining_points: None,
                scanned_level: None,
                scanned_xp: None,
                scanned_xp_pct: None,
                scanned_prestige: None,
                scanned_professions: saved_pairs,
                scanned_skill_ranks: HashMap::new(),
                updates_applied: updates,
                status_message: status_msg,
                growth_state: gstate,
                cosmetic_detail: None,
            };
        }
    }

    // =========================================================================
    // C. MASTERY SUB-TREE (`screen_kind = "mastery_branch"`, all 5 trees!)
    // =========================================================================
    let mut branch_votes: HashMap<String, usize> = HashMap::new();
    let mut hovered_sid: Option<String> = None;

    // Identify hovered/selected skill in right detail panel (`x >= 60% w`, `y = 14%..48% h`)
    let right_boxes: Vec<&OcrTextBox> = body_boxes
        .iter()
        .copied()
        .filter(|b| b.x >= (w as i32 * 60) / 100 && b.y >= (h as i32 * 14) / 100 && b.y <= (h as i32 * 48) / 100)
        .collect();
    if !right_boxes.is_empty() {
        let rc_text = compact_norm(&right_boxes.iter().map(|b| b.text.as_str()).collect::<Vec<_>>().join(" "));
        let mut best_len = 0usize;
        for (sid, als) in &skill_alias_map {
            for al in als {
                if al.chars().count() >= 2 && rc_text.contains(al) && al.len() > best_len {
                    best_len = al.len();
                    hovered_sid = Some(sid.clone());
                }
            }
        }
    }

    for (sid, als) in &skill_alias_map {
        let Some(sk) = all_skills.get(sid) else { continue };
        let Some(br) = sk.get("branch").and_then(Value::as_str) else { continue };
        let hits = body_boxes
            .iter()
            .filter(|b| {
                let cn = compact_norm(&b.text);
                !cn.is_empty() && als.iter().any(|al| cn.contains(al))
            })
            .count();
        if hits == 1 {
            *branch_votes.entry(br.to_string()).or_insert(0) += 2;
        }
    }

    let mut detected_branch = branch_votes
        .into_iter()
        .max_by_key(|(_, v)| *v)
        .map(|(k, _)| k)
        .or_else(|| (branch_boxes.len() == 1).then(|| branch_boxes.keys().next().cloned()).flatten());

    // Top-left 3x max-channel inverted header OCR (`기교` / `신체` / `생존` / `근접 전투` / `총기술`)
    if detected_branch.is_none() {
        let hx0 = (w * 15) / 1000;
        let hx1 = (w * 26) / 100;
        let hy0 = (h * 85) / 1000;
        let hy1 = (h * 168) / 1000;
        if let Some(hcrop) = crop_bgr(bgr, w, h, hx0, hy0, hx1 - hx0, hy1 - hy0) {
            let hmx = bgr_max_channel(&hcrop, hx1 - hx0, hy1 - hy0);
            let (hinv, huw, huh) = gray_inverted_stretched_bgr(&hmx, hx1 - hx0, hy1 - hy0, 3, 175, 10);
            if let Ok(hlines) = recognize_bgr_winrt_lines(&hinv, huw, huh, "ko") {
                let hj = compact_norm(&hlines.join(" "));
                for (bk, _, _) in &branch_defs {
                    if branch_aliases
                        .get(bk)
                        .is_some_and(|als| als.iter().any(|a| !a.is_empty() && hj.contains(a)))
                    {
                        detected_branch = Some(bk.clone());
                        break;
                    }
                }
            }
        }
    }
    if detected_branch.is_none() {
        if let Some(ref hsid) = hovered_sid {
            detected_branch = all_skills
                .get(hsid)
                .and_then(|sk| sk.get("branch"))
                .and_then(Value::as_str)
                .map(String::from);
        }
    }

    if let Some(ref br) = detected_branch {
        if is_tile_subtree
            || hovered_sid.is_some()
            || ["티어", "랭크", "포인트", "초기화", "숙련", "강화", "단계"]
                .iter()
                .any(|k| body_text.contains(k))
        {
            // Align tile rows to Tiers 1..8 via left Roman numerals + hovered selection ring!
            let mut roman_map: HashMap<usize, i64> = HashMap::new();
            if !tile_rows.is_empty() {
                let row_cys: Vec<i32> = tile_rows
                    .iter()
                    .map(|r| r.iter().map(|b| b.y + b.h / 2).sum::<i32>() / (r.len().max(1) as i32))
                    .collect();
                for b in boxes.iter().filter(|b| b.x <= (w as i32 * 165) / 1000) {
                    if let Some(tv) = roman_token_to_tier(&b.text) {
                        let bcy = b.y + b.h / 2;
                        if let Some((best_i, &rcy)) = row_cys.iter().enumerate().min_by_key(|(_, &cy)| (cy - bcy).abs()) {
                            if (rcy - bcy).abs() <= (h as i32 * 65) / 1000 {
                                roman_map.insert(best_i, tv);
                            }
                        }
                    }
                }
                if roman_map.is_empty() {
                    let lx0 = (w * 25) / 1000;
                    let lx1 = (w * 162) / 1000;
                    let ly0 = (h * 135) / 1000;
                    let ly1 = (h * 885) / 1000;
                    if let Some(lstrip) = crop_bgr(bgr, w, h, lx0, ly0, lx1 - lx0, ly1 - ly0) {
                        let lg = bgr_to_gray(&lstrip, lx1 - lx0, ly1 - ly0);
                        let (linv, luw, luh) = gray_inverted_stretched_bgr(&lg, lx1 - lx0, ly1 - ly0, 2, 165, 0);
                        if let Ok(rboxes) = recognize_bgr_winrt_boxes(&linv, luw, luh, "en-US") {
                            for rb in rboxes {
                                if let Some(tv) = roman_token_to_tier(&rb.text) {
                                    let bcy = ly0 as i32 + (rb.y + rb.h / 2) / 2;
                                    if let Some((best_i, &rcy)) = row_cys.iter().enumerate().min_by_key(|(_, &cy)| (cy - bcy).abs()) {
                                        if (rcy - bcy).abs() <= (h as i32 * 65) / 1000 {
                                            roman_map.insert(best_i, tv);
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            let mut tier_nums: Vec<i64> = if !roman_map.is_empty() {
                let mut bases: Vec<i64> = roman_map
                    .iter()
                    .map(|(&ri, &tv)| tv - ri as i64)
                    .filter(|b| (1..=8).contains(b))
                    .collect();
                bases.sort_unstable();
                let base = bases.get(bases.len() / 2).copied().unwrap_or(1);
                (0..tile_rows.len()).map(|i| base + i as i64).collect()
            } else {
                (0..tile_rows.len()).map(|i| 1 + i as i64).collect()
            };

            // Pre-classify tiles & check bright selection ring anchor
            let mut best_sel: Option<(f32, usize, ScreenRect)> = None;
            let mut raw_tile_cls: Vec<Vec<(Option<i64>, f32, bool, bool)>> = Vec::with_capacity(tile_rows.len());
            for (ri, rboxes) in tile_rows.iter().enumerate() {
                let mut r_vec = Vec::with_capacity(rboxes.len());
                for rc in rboxes {
                    let cls = crop_bgr(bgr, w, h, rc.x as usize, rc.y as usize, rc.w as usize, rc.h as usize)
                        .map(|tb| classify_mastery_tile(&tb, rc.w as usize, rc.h as usize, 5))
                        .unwrap_or((None, 0.0, false, false));
                    if cls.2 && best_sel.is_none_or(|(bs, _, _)| cls.1 > bs) {
                        best_sel = Some((cls.1, ri, *rc));
                    }
                    r_vec.push(cls);
                }
                raw_tile_cls.push(r_vec);
            }

            if roman_map.is_empty() {
                if let (Some(ref hsid), Some((sel_r, sel_ri, _))) = (&hovered_sid, best_sel) {
                    if sel_r >= 0.12 {
                        if let Some(sk_h) = all_skills.get(hsid) {
                            if sk_h.get("branch").and_then(Value::as_str) == Some(br.as_str()) {
                                let h_tier = sk_h.get("tier").and_then(Value::as_i64).unwrap_or(1);
                                let cand_base = h_tier - sel_ri as i64;
                                if (1..=8).contains(&cand_base) {
                                    tier_nums = (0..tile_rows.len()).map(|i| cand_base + i as i64).collect();
                                }
                            }
                        }
                    }
                }
            }

            let tier_slots_obj = store.bundle.growth_seed.get("tier_row_slots").and_then(Value::as_object);
            let left_labels: Vec<&OcrTextBox> = body_boxes
                .iter()
                .copied()
                .filter(|b| b.x >= (w as i32 * 14) / 100 && b.x < (w as i32 * 62) / 100)
                .collect();

            let mut node_boxes: HashMap<String, ScreenRect> = HashMap::new();
            let mut scanned_ranks: HashMap<String, i64> = HashMap::new();
            let mut exact_zeros: HashSet<String> = HashSet::new();

            for (ri, rboxes) in tile_rows.iter().enumerate() {
                let tier = tier_nums.get(ri).copied().unwrap_or(ri as i64 + 1);
                if !(1..=8).contains(&tier) {
                    continue;
                }
                let slot_key = format!("{br}:{tier}:{}", rboxes.len());
                let row_sids = tier_slots_obj
                    .and_then(|m| m.get(&slot_key))
                    .and_then(Value::as_array);

                for (ci, rc) in rboxes.iter().enumerate() {
                    let mut sid_opt: Option<String> = row_sids
                        .and_then(|arr| arr.get(ci))
                        .and_then(Value::as_str)
                        .map(String::from);

                    // Fallback: match nearby tile label or single-skill tier
                    if sid_opt.is_none() {
                        let tier_cands: Vec<&String> = all_skills
                            .iter()
                            .filter_map(|(k, v)| {
                                (v.get("branch").and_then(Value::as_str) == Some(br.as_str())
                                    && v.get("tier").and_then(Value::as_i64) == Some(tier))
                                .then_some(k)
                            })
                            .collect();
                        if rboxes.len() == 1 && tier_cands.len() == 1 {
                            sid_opt = Some(tier_cands[0].clone());
                        } else {
                            let tcx = rc.x + rc.w / 2;
                            let tcy = rc.y + rc.h / 2;
                            'cand_search: for &cid in &tier_cands {
                                let Some(als) = skill_alias_map.get(cid) else { continue };
                                for lb in &left_labels {
                                    let lcx = lb.x + lb.w / 2;
                                    let lcy = lb.y + lb.h / 2;
                                    if (lcx - tcx).abs() <= (rc.w * 12) / 10 && (lcy - tcy).abs() <= (rc.h * 14) / 10 {
                                        let lc = compact_norm(&lb.text);
                                        if als.iter().any(|a| lc.contains(a)) {
                                            sid_opt = Some(cid.clone());
                                            break 'cand_search;
                                        }
                                    }
                                }
                            }
                        }
                    }

                    let Some(sid) = sid_opt else { continue };
                    let Some(sk) = all_skills.get(&sid) else { continue };
                    let max_r = sk.get("max_rank").and_then(Value::as_i64).unwrap_or(5);
                    let (rk_opt, _, valid, is_exact_zero) = if max_r == 5 {
                        raw_tile_cls[ri][ci]
                    } else {
                        crop_bgr(bgr, w, h, rc.x as usize, rc.y as usize, rc.w as usize, rc.h as usize)
                            .map(|tb| classify_mastery_tile(&tb, rc.w as usize, rc.h as usize, max_r))
                            .unwrap_or((None, 0.0, false, false))
                    };
                    if !valid {
                        continue;
                    }
                    node_boxes.insert(sid.clone(), *rc);
                    if let Some(rk) = rk_opt {
                        let clamped = rk.clamp(0, max_r);
                        if clamped == 0 && is_exact_zero {
                            exact_zeros.insert(sid.clone());
                        }
                        scanned_ranks.insert(sid, clamped);
                    }
                }
            }

            // Anchor hovered right-panel skill + 2nd-stage description formula verification!
            if let Some(ref hsid) = hovered_sid {
                if let Some(sk_h) = all_skills.get(hsid) {
                    if sk_h.get("branch").and_then(Value::as_str) == Some(br.as_str()) {
                        let max_r = sk_h.get("max_rank").and_then(Value::as_i64).unwrap_or(5);
                        if !node_boxes.contains_key(hsid) {
                            if let Some((sel_r, _, h_rc)) = best_sel {
                                if sel_r >= 0.12 {
                                    node_boxes.insert(hsid.clone(), h_rc);
                                    if let Some(tb) = crop_bgr(bgr, w, h, h_rc.x as usize, h_rc.y as usize, h_rc.w as usize, h_rc.h as usize) {
                                        if let (Some(rk), _, true, is_ez) = classify_mastery_tile(&tb, h_rc.w as usize, h_rc.h as usize, max_r) {
                                            let clamped = rk.clamp(0, max_r);
                                            if clamped == 0 && is_ez {
                                                exact_zeros.insert(hsid.clone());
                                            }
                                            scanned_ranks.insert(hsid.clone(), clamped);
                                        }
                                    }
                                }
                            }
                        }
                        let right_desc = right_boxes.iter().map(|b| b.text.as_str()).collect::<Vec<_>>().join(" ");
                        let scaling_map = store.bundle.growth_seed.get("skill_per_rank_scaling").and_then(Value::as_object);
                        if let Some(desc_rk) = infer_rank_from_right_description(hsid, &right_desc, max_r, scaling_map) {
                            let clamped = desc_rk.clamp(0, max_r);
                            if clamped > 0 {
                                exact_zeros.remove(hsid);
                            }
                            scanned_ranks.insert(hsid.clone(), clamped);
                        }
                    }
                }
            }

            // Guard against phantom positive ranks using known branch allocated_points & tier gates!
            let active_pid = store.active_profile().profile_id;
            let known_branch_alloc = store
                .get_branch_allocated_points(active_pid)
                .get(br)
                .copied();
            let (_, prestige_kept_vec) = store.get_prestige_state(active_pid);
            let prestige_kept_set: HashSet<String> = prestige_kept_vec.into_iter().collect();
            if let Some(alloc_pts) = known_branch_alloc {
                let mut guarded = 0usize;
                for (sid, rk) in scanned_ranks.iter_mut() {
                    if *rk <= 0 || prestige_kept_set.contains(sid) {
                        continue;
                    }
                    let tier_n = all_skills
                        .get(sid)
                        .and_then(|v| v.get("tier"))
                        .and_then(Value::as_i64)
                        .unwrap_or(1);
                    let need_bp = (tier_n - 1).max(0) * 5;
                    if alloc_pts == 0 || alloc_pts < need_bp {
                        *rk = 0;
                        exact_zeros.insert(sid.clone());
                        guarded += 1;
                    }
                }
                if guarded > 0 {
                    updates.push(format!("할당 {alloc_pts}pt 기준 미투자 {guarded}종 오판 차단"));
                }
            }

            let rem_pts = read_mastery_points_right_panel(bgr, w, h, &boxes);
            if persist {
                if let Some(pts) = rem_pts {
                    if store.active_profile().mastery_points != pts {
                        store.set_mastery_points(pts);
                        updates.push(format!("잔여 포인트 {pts}pt"));
                    }
                }
                let rank_vec: Vec<(String, i64)> = scanned_ranks.iter().map(|(k, &v)| (k.clone(), v)).collect();
                let chg = store.set_skill_ranks_batch_with_exact_zeros(
                    &rank_vec,
                    &exact_zeros,
                    monotonic_ranks && !body_text.contains("초기화하시겠습니까"),
                );
                if chg > 0 {
                    updates.push(format!("스킬 {chg}종 랭크 동기화"));
                }
            }

            let pos_cnt = scanned_ranks.values().filter(|&&v| v > 0).count();
            let gstate = store.build_full_growth_json();
            let br_ko = branch_defs
                .iter()
                .find(|(bk, _, _)| bk == br)
                .map(|(_, ko, _)| ko.as_str())
                .unwrap_or(br.as_str());
            let bname = gstate["mastery_plan"]["build_name"].as_str().unwrap_or("미설정");
            let upd_suffix = if updates.is_empty() {
                String::new()
            } else {
                format!(" · {}", updates.join(" / "))
            };
            let ui_lang = store.ui_language();
            let br_disp = gstate["mastery_plan"]["branches"]
                .as_array()
                .and_then(|arr| arr.iter().find(|b| b["branch"].as_str() == Some(br.as_str())))
                .and_then(|b| b.get("name").or_else(|| b.get("name_ko")).and_then(Value::as_str))
                .unwrap_or(br_ko);
            let status_msg = match ui_lang.as_str() {
                "en" => format!("[{br_disp}] Branch scanned ({pos_cnt} invested · {bname}){upd_suffix}"),
                "zh" => format!("[{br_disp}] 节点扫描完成（已投入 {pos_cnt}项 · {bname}）{upd_suffix}"),
                "ja" => format!("[{br_disp}] タイル認識完了（投資 {pos_cnt}種 · {bname}）{upd_suffix}"),
                _ => format!("[{br_disp}] 타일 스캔 완료 (투자 {pos_cnt}종 · {bname}){upd_suffix}"),
            };
            return NativeGrowthScanResult {
                screen_kind: "mastery_branch".into(),
                status_kind: if persist {
                    GrowthScanStatusKind::Synced
                } else {
                    GrowthScanStatusKind::PreviewOnly
                },
                detected_branch: Some(br.clone()),
                branch_boxes,
                node_boxes,
                hovered_skill_id: hovered_sid,
                remaining_points: rem_pts,
                scanned_level: None,
                scanned_xp: None,
                scanned_xp_pct: None,
                scanned_prestige: None,
                scanned_professions: Vec::new(),
                scanned_skill_ranks: scanned_ranks,
                updates_applied: updates,
                status_message: status_msg,
                growth_state: gstate,
                cosmetic_detail: None,
            };
        }
    }

    // =========================================================================
    // D. EXPERIENCE (`screen_kind = "xp"`) & ABILITY (`screen_kind = "ability"`)
    // =========================================================================
    let mut scanned_char: Option<String> = None;
    if let Some(chars) = store.bundle.growth_seed.get("living_characters").and_then(Value::as_array) {
        for c in chars {
            let ck = c.get("character_key").and_then(Value::as_str).unwrap_or("");
            let cko = c.get("name_ko").and_then(Value::as_str).unwrap_or("");
            let cen = c.get("name_en").and_then(Value::as_str).unwrap_or("");
            if (!cko.is_empty() && body_compact.contains(&compact_norm(cko)))
                || (!cen.is_empty() && body_compact.contains(&compact_norm(cen)))
            {
                scanned_char = Some(ck.to_string());
                break;
            }
        }
    }

    let mut scanned_lvl: Option<i64> = None;
    if let Ok(lv_re) = Regex::new(r"(?i)(?:lv\.?|level|레벨)\s*(\d{1,3})\b") {
        for b in &boxes {
            if let Some(cap) = lv_re.captures(&b.text) {
                if let Ok(v) = cap[1].parse::<i64>() {
                    if (1..=100).contains(&v) {
                        scanned_lvl = Some(v);
                        break;
                    }
                }
            }
        }
    }

    let has_ability_slots = ["패시브", "전술", "궁극", "자동 해금"].iter().any(|k| body_text.contains(k));
    let (tl_is_xp, tl_lvl, tl_cur, tl_nxt) = if !has_ability_slots {
        scan_xp_timeline(bgr, w, h, &boxes)
    } else {
        (false, None, None, None)
    };
    let all_text = boxes.iter().map(|b| b.text.as_str()).collect::<Vec<_>>().join(" ");
    let xp_pct_opt = Regex::new(r"(\d{1,3}(?:\.\d)?)\s*%")
        .ok()
        .and_then(|re| re.captures(&body_text).and_then(|c| c[1].parse::<f64>().ok()))
        .filter(|v| (0.0..=100.0).contains(v));
    let prestige_opt = Regex::new(r"(?i)(?:프레스티지|prestige)\s*(?:레벨|lv\.?|rank|랭크)?\s*(\d{1,2})\b")
        .ok()
        .and_then(|re| re.captures(&body_text).and_then(|c| c[1].parse::<i64>().ok()));

    if !has_ability_slots
        && (tl_is_xp
            || ["경험치", "프레스티지", "정신의 씨앗", "다음 레벨", "Prestige", "Mastery Point"]
                .iter()
                .any(|k| body_text.contains(k))
            || ["경험치", "경험처", "경험지"].iter().any(|k| all_text.contains(k)))
    {
        let eff_lvl = tl_lvl.or(scanned_lvl);
        let old_lvl = store.active_profile().character_level;
        if persist {
            store.set_character_level_and_key(eff_lvl, scanned_char.as_deref());
            store.save_xp_snapshot(eff_lvl, tl_cur, tl_nxt, xp_pct_opt, prestige_opt, "native_hotkey_scan");
            if let Some(lv) = eff_lvl {
                updates.push(format!("레벨 Lv.{lv} 동기화"));
            }
            if let (Some(cx), Some(nx)) = (tl_cur, tl_nxt) {
                updates.push(format!("경험치 {cx}/{nx} 동기화"));
            }
        }
        let ui_lang = store.ui_language();
        let gstate = store.build_full_growth_json();
        let (xp_kind, xp_status) = if let Some(lv) = eff_lvl {
            (
                GrowthScanStatusKind::Synced,
                match ui_lang.as_str() {
                    "en" => format!("XP screen scanned · Lv.{lv}"),
                    "zh" => format!("经验页面扫描完成 · Lv.{lv}"),
                    "ja" => format!("経験値画面スキャン完了 · Lv.{lv}"),
                    _ => format!("경험치 탭 스캔 완료 · Lv.{lv}"),
                },
            )
        } else if tl_cur.is_some() || xp_pct_opt.is_some() || prestige_opt.is_some() {
            (
                GrowthScanStatusKind::PartialSynced,
                match ui_lang.as_str() {
                    "en" => format!("XP synced · Level unreadable (kept Lv.{old_lvl})"),
                    "zh" => format!("经验数值已同步 · 等级未读出（保留 Lv.{old_lvl}）"),
                    "ja" => format!("経験値同期完了 · レベル未判読（Lv.{old_lvl} 維持）"),
                    _ => format!("경험치 수치 동기화 완료 · 레벨 미판독 (기존 Lv.{old_lvl} 유지)"),
                },
            )
        } else {
            (
                GrowthScanStatusKind::UnreadableHold,
                match ui_lang.as_str() {
                    "en" => format!("XP screen detected · Level/XP unreadable (kept Lv.{old_lvl})"),
                    "zh" => format!("检测到经验页 · 等级/数值未读出（保留 Lv.{old_lvl}）"),
                    "ja" => format!("経験値画面検出 · レベル/数値未判読（Lv.{old_lvl} 維持）"),
                    _ => format!("경험치 탭 감지됨 · 레벨/수치 미판독 (기존 Lv.{old_lvl} 유지)"),
                },
            )
        };
        return NativeGrowthScanResult {
            screen_kind: "xp".into(),
            status_kind: if persist {
                xp_kind
            } else {
                GrowthScanStatusKind::PreviewOnly
            },
            detected_branch: None,
            branch_boxes: HashMap::new(),
            node_boxes: HashMap::new(),
            hovered_skill_id: None,
            remaining_points: None,
            scanned_level: eff_lvl,
            scanned_xp: tl_cur.zip(tl_nxt),
            scanned_xp_pct: xp_pct_opt,
            scanned_prestige: prestige_opt,
            scanned_professions: Vec::new(),
            scanned_skill_ranks: HashMap::new(),
            updates_applied: updates,
            status_message: xp_status,
            growth_state: gstate,
            cosmetic_detail: None,
        };
    }

    if has_ability_slots || body_text.contains("능력") || (scanned_char.is_some() && scanned_lvl.is_some()) {
        if persist {
            store.set_character_level_and_key(scanned_lvl, scanned_char.as_deref());
            if let Some(lv) = scanned_lvl {
                updates.push(format!("Lv.{lv}"));
            }
        }
        let ui_lang = store.ui_language();
        let gstate = store.build_full_growth_json();
        let ab_msg = match ui_lang.as_str() {
            "en" => "Ability screen scanned · Showing character unlock & build roadmap".into(),
            "zh" => "能力页面扫描完成 · 显示角色解锁与育成路线".into(),
            "ja" => "能力タブスキャン完了 · キャラ解放と育成ロードマップを表示".into(),
            _ => "능력 탭 스캔 완료 · 캐릭터 자동 해금 및 육성 로드맵 표시".into(),
        };
        return NativeGrowthScanResult {
            screen_kind: "ability".into(),
            status_kind: if persist {
                GrowthScanStatusKind::Synced
            } else {
                GrowthScanStatusKind::PreviewOnly
            },
            detected_branch: None,
            branch_boxes: HashMap::new(),
            node_boxes: HashMap::new(),
            hovered_skill_id: None,
            remaining_points: None,
            scanned_level: scanned_lvl,
            scanned_xp: None,
            scanned_xp_pct: None,
            scanned_prestige: None,
            scanned_professions: Vec::new(),
            scanned_skill_ranks: HashMap::new(),
            updates_applied: updates,
            status_message: ab_msg,
            growth_state: gstate,
            cosmetic_detail: None,
        };
    }

    let ui_lang = store.ui_language();
    let gstate = store.build_full_growth_json();
    let unk_msg = match ui_lang.as_str() {
        "en" => "Showing active build summary (press [ on Mastery, XP, Ability, Profession, Cosmetic, or Crafting screens)".into(),
        "zh" => "显示当前育成路线摘要（在熟练度·经验·能力·职业·外观·制作页面按 [ 键精准扫描）".into(),
        "ja" => "現在の育成ロードマップ要約を表示（熟練・経験値・能力・職業・外見・製作画面で [ キーを押してスキャン）".into(),
        _ => "현재 활성 아키타입 성장 로드맵 요약 표시 (숙련·경험치·능력·직업·외형·샤토 제작 탭에서 [ 키로 정밀 스캔)".into(),
    };
    NativeGrowthScanResult {
        screen_kind: "unknown".into(),
        status_kind: GrowthScanStatusKind::UnknownScreen,
        detected_branch: None,
        branch_boxes: HashMap::new(),
        node_boxes: HashMap::new(),
        hovered_skill_id: None,
        remaining_points: None,
        scanned_level: None,
        scanned_xp: None,
        scanned_xp_pct: None,
        scanned_prestige: None,
        scanned_professions: Vec::new(),
        scanned_skill_ranks: HashMap::new(),
        updates_applied: Vec::new(),
        status_message: unk_msg,
        growth_state: gstate,
        cosmetic_detail: None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn colorful_uninvested_zero_tile_never_fabricates_positive_or_max_rank() {
        let (tw, th) = (96usize, 96usize);
        // 1) Colorful artwork (`art_s > 90`) + warm golden border (`gold_ratio > 0.4`) with clear hollow `'0'` badge
        let mut bgr = vec![0u8; tw * th * 3];
        for r in 0..th {
            for c in 0..tw {
                let o = (r * tw + c) * 3;
                if r < 6 || r >= th - 6 || c < 6 || c >= tw - 6 {
                    // Warm gold border (B=30, G=165, R=210)
                    bgr[o] = 30;
                    bgr[o + 1] = 165;
                    bgr[o + 2] = 210;
                } else {
                    // Saturated colorful interior artwork (B=30, G=120, R=180)
                    bgr[o] = 30;
                    bgr[o + 1] = 120;
                    bgr[o + 2] = 180;
                }
            }
        }
        // Dark badge background box in bottom-right (`x=52..94, y=68..94`)
        for r in 68..94 {
            for c in 52..94 {
                let o = (r * tw + c) * 3;
                bgr[o] = 18;
                bgr[o + 1] = 18;
                bgr[o + 2] = 18;
            }
        }
        // Draw crisp white hollow `'0'` numerator inside `(bx0=51..93, by0=69..93)` -> mid_x ~ 42% of badge box
        let ox = 66usize;
        let oy = 73usize;
        for dr in 0..10usize {
            for dc in 0..7usize {
                let is_ring = dr == 0 || dr == 9 || dc == 0 || dc == 6;
                if is_ring {
                    let o = ((oy + dr) * tw + (ox + dc)) * 3;
                    bgr[o] = 245;
                    bgr[o + 1] = 245;
                    bgr[o + 2] = 245;
                }
            }
        }
        let (rk, _, valid, exact_zero) = classify_mastery_tile(&bgr, tw, th, 5);
        assert!(valid, "tile should be detected as valid");
        assert_eq!(rk, Some(0), "colorful 0/5 tile with hollow '0' must NEVER be forced to 1..5!");
        assert!(exact_zero, "hollow '0' must mark exact_zero=true for downward self-healing");

        // 2) Warm golden border with NO readable badge digit must return None (NEVER fabricate 5/5 max_rank!)
        for r in 68..94 {
            for c in 52..94 {
                let o = (r * tw + c) * 3;
                bgr[o] = 18;
                bgr[o + 1] = 18;
                bgr[o + 2] = 18;
            }
        }
        let (rk_nodigit, _, valid2, _) = classify_mastery_tile(&bgr, tw, th, 5);
        assert!(valid2);
        assert_eq!(rk_nodigit, None, "unreadable warm-border tile must return None instead of fabricating max_rank=5!");

        // 3) Locked crimson padlock tile on dark grey tile -> Some(0), exact_zero=true
        let mut locked = vec![40u8; tw * th * 3];
        for r in 0..th {
            for c in 0..tw {
                let o = (r * tw + c) * 3;
                if r < 5 || r >= th - 5 || c < 5 || c >= tw - 5 {
                    locked[o] = 105;
                    locked[o + 1] = 105;
                    locked[o + 2] = 105;
                }
            }
        }
        for r in 10..24 {
            for c in 72..86 {
                let o = (r * tw + c) * 3;
                locked[o] = 25;
                locked[o + 1] = 35;
                locked[o + 2] = 210;
            }
        }
        let (rk_lock, _, valid3, ez_lock) = classify_mastery_tile(&locked, tw, th, 5);
        assert!(valid3);
        assert_eq!(rk_lock, Some(0));
        assert!(ez_lock);
    }
}
