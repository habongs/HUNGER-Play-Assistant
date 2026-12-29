//! Pure-Rust Scale-Adaptive Highlighted Slot, Tooltip Rule Detector, Full-Slot Lattice Scanner & Stack Digit Reader.
//!
//! 100% game-agnostic: all geometry ratios, highlight colors, and mosaic landmark tiles come from `VisionSpec`.

use std::collections::{HashMap, HashSet};

use pa_db::game_pack::{LandmarkSpec, VisionSpec};
use pa_protocol::ScreenRect;

use crate::ops::resize_bgr_area;

#[derive(Clone, Debug)]
pub struct HoveredTooltipRegion {
    pub slot_rect: ScreenRect,
    pub panel_rect: ScreenRect,
    pub title_crop: ScreenRect,
}

#[derive(Clone, Debug)]
pub struct DetectedSlotCell {
    pub rect: ScreenRect,
    pub row: usize,
    pub col: usize,
    pub region: String,
    pub is_wide: bool,
    pub empty: bool,
    pub occluded: bool,
    pub qty: Option<i64>,
    pub marker: String,
}

#[derive(Clone, Debug)]
pub struct DetectedSlotGrid {
    pub region: String,
    pub rows: usize,
    pub cols: usize,
    pub is_wide: bool,
    pub cells: Vec<DetectedSlotCell>,
}

#[derive(Clone, Debug)]
pub struct InventoryGridScan {
    pub screen_type: String,
    pub tooltip_rect: Option<ScreenRect>,
    pub grids: Vec<DetectedSlotGrid>,
    pub stash_used: Option<usize>,
    pub stash_capacity: Option<usize>,
    pub bag_used: Option<usize>,
    pub bag_capacity: Option<usize>,
    pub safe_pocket_used: Option<usize>,
    pub safe_pocket_capacity: Option<usize>,
}

#[inline]
fn is_highlight_pixel(bgr: &[u8], o: usize, low: [u8; 3], high: [u8; 3]) -> bool {
    bgr[o] >= low[0]
        && bgr[o] <= high[0]
        && bgr[o + 1] >= low[1]
        && bgr[o + 1] <= high[1]
        && bgr[o + 2] >= low[2]
        && bgr[o + 2] <= high[2]
}

#[inline]
fn bgr_to_luma(b: u8, g: u8, r: u8) -> u8 {
    ((b as u32 * 29 + g as u32 * 150 + r as u32 * 77 + 128) >> 8) as u8
}

/// Compute engine-standard shortest-side UI scale factor relative to `vspec.reference_width` (16:9 baseline).
/// Matches FHD (`1920x1080` -> `1.0`), QHD (`2560x1440` -> `1.333`), Ultrawide QHD (`3440x1440` -> `1.333`),
/// 16:10 (`2560x1600` -> `1.333`), and 4K UHD (`3840x2160` -> `2.0`).
#[inline]
pub fn compute_ui_scale(viewport_w: i32, viewport_h: i32, vspec: &VisionSpec) -> f32 {
    let ref_w = vspec.reference_width.max(640) as f32;
    let ref_h = (ref_w * 9.0 / 16.0).max(360.0);
    let sw = if viewport_w > 400 {
        viewport_w as f32 / ref_w
    } else {
        1.0
    };
    let s = if viewport_h > 240 {
        sw.min(viewport_h as f32 / ref_h)
    } else {
        sw
    };
    s.clamp(0.55, 2.5)
}

/// Detect the highlighted item slot containing `(cursor_x, cursor_y)` (or anywhere if `cursor_x < 0`)
/// and its adjacent left/right dark tooltip panel & header crop.
///
/// Uses full game client `(viewport_w, viewport_h)` rather than cropped ROI dimensions so slot dimensions
/// (`80x80` FHD -> `107x107` QHD -> `160x160` 4K) remain exact on every aspect ratio (16:9, 16:10, 21:9)!
#[allow(clippy::too_many_arguments)]
pub fn find_highlighted_slot_and_tooltip(
    bgr: &[u8],
    w: usize,
    h: usize,
    viewport_w: i32,
    viewport_h: i32,
    cursor_x: i32,
    cursor_y: i32,
    vspec: &VisionSpec,
) -> Option<HoveredTooltipRegion> {
    if w < 140 || h < 100 || bgr.len() < w * h * 3 {
        return None;
    }
    let eff_vw = if viewport_w > 400 {
        viewport_w
    } else {
        w as i32
    };
    let eff_vh = if viewport_h > 240 {
        viewport_h
    } else {
        0
    };
    let scale = compute_ui_scale(eff_vw, eff_vh, vspec);
    let pitch = ((vspec.reference_pitch as f32 * scale).round() as i32).clamp(38, 260);
    let sq = ((vspec.reference_slot_size as f32 * scale).round() as i32).clamp(36, 240);
    let gutter = (pitch - sq).max(1);
    let wide = (sq * (vspec.wide_slot_multiplier.max(2) as i32) + gutter).clamp(72, 500);

    let slot = find_highlighted_slot_only(bgr, w, h, scale, sq, wide, cursor_x, cursor_y, vspec)?;

    // Convert ROI to luma once for fast top/bottom tooltip rule detection
    let mut gray = vec![0u8; w * h];
    for i in 0..(w * h) {
        let o = i * 3;
        gray[i] = bgr_to_luma(bgr[o], bgr[o + 1], bgr[o + 2]);
    }

    let (panel_rect, title_crop) = locate_tooltip_beside_slot(&gray, w, h, slot, scale)?;
    Some(HoveredTooltipRegion {
        slot_rect: slot,
        panel_rect,
        title_crop,
    })
}

fn find_highlighted_slot_only(
    bgr: &[u8],
    w: usize,
    h: usize,
    scale: f32,
    sq: i32,
    wide: i32,
    cursor_x: i32,
    cursor_y: i32,
    vspec: &VisionSpec,
) -> Option<ScreenRect> {
    let low = vspec.highlight.bgr_low;
    let high = vspec.highlight.bgr_high;

    // 1. Raw highlight mask + 2px dilated horizontal/vertical border prefix sums (catches 1px borders at any parity!)
    let mut raw = vec![0u8; w * h];
    let mut nz = 0usize;
    for i in 0..(w * h) {
        if is_highlight_pixel(bgr, i * 3, low, high) {
            raw[i] = 1;
            nz += 1;
        }
    }
    if nz < (sq as usize) * 2 {
        return None;
    }

    // `h_psum[y * (w + 1) + x + 1]` = prefix sum along row `y` of 2px (FHD) or 3px (QHD/4K) dilated border mask
    let dilate3 = scale >= 1.20;
    let mut h_psum = vec![0u16; h * (w + 1)];
    for y in 0..h {
        let yn = (y + 1).min(h - 1);
        let yn2 = if dilate3 { (y + 2).min(h - 1) } else { yn };
        let row_base = y * (w + 1);
        let mut acc = 0u16;
        for x in 0..w {
            let v = raw[y * w + x] | raw[yn * w + x] | raw[yn2 * w + x];
            acc += v as u16;
            h_psum[row_base + x + 1] = acc;
        }
    }
    // `v_psum[x * (h + 1) + y + 1]` = prefix sum along col `x` of 2px (FHD) or 3px (QHD/4K) dilated border mask
    let mut v_psum = vec![0u16; w * (h + 1)];
    for x in 0..w {
        let xn = (x + 1).min(w - 1);
        let xn2 = if dilate3 { (x + 2).min(w - 1) } else { xn };
        let col_base = x * (h + 1);
        let mut acc = 0u16;
        for y in 0..h {
            let v = raw[y * w + x] | raw[y * w + xn] | raw[y * w + xn2];
            acc += v as u16;
            v_psum[col_base + y + 1] = acc;
        }
    }

    let hit_ratio = (vspec.highlight.side_hit_ratio * 0.88).clamp(0.42, 0.85);
    let inward = ((sq as f32 * 0.06).round() as usize).clamp(3, 14);
    let edge_off: usize = if scale >= 1.45 { 3 } else { 2 };
    let mut best: Option<(f32, ScreenRect)> = None;

    let full_frame_scan = cursor_x < 0 || cursor_y < 0;
    let mut sizes: Vec<(i32, i32)> = if full_frame_scan && scale >= 1.20 {
        vec![(sq, sq), (wide, sq)]
    } else {
        vec![
            (sq, sq),
            (sq - 1, sq - 1),
            (sq + 1, sq + 1),
            (wide, sq),
            (wide - 1, sq),
            (wide + 1, sq),
        ]
    };
    if !full_frame_scan && scale >= 1.20 {
        sizes.push((sq - 2, sq - 2));
        sizes.push((sq + 2, sq + 2));
        sizes.push((wide - 2, sq - 1));
        sizes.push((wide + 2, sq + 1));
    }
    let scan_step: usize = if full_frame_scan && scale >= 1.20 { 2 } else { 1 };

    for &(cw, ch) in &sizes {
        if cw < 24 || ch < 24 || cw as usize + edge_off + 2 >= w || ch as usize + edge_off + 2 >= h {
            continue;
        }
        let (min_x, max_x, min_y, max_y) = if cursor_x >= 0 && cursor_y >= 0 {
            (
                (cursor_x - cw + 1).max(1),
                cursor_x.min(w as i32 - cw - 2),
                (cursor_y - ch + 1).max(1),
                cursor_y.min(h as i32 - ch - 2),
            )
        } else {
            (1, w as i32 - cw - 2, 1, h as i32 - ch - 2)
        };
        if max_x < min_x || max_y < min_y {
            continue;
        }

        let mx = (cw / 16).max(3) as usize;
        let my = (ch / 16).max(3) as usize;
        let span_x = (cw as usize).saturating_sub(2 * mx).max(8);
        let span_y = (ch as usize).saturating_sub(2 * my).max(8);
        let min_hx = ((span_x as f32) * hit_ratio) as u16;
        let min_hy = ((span_y as f32) * hit_ratio) as u16;

        for sy in (min_y..=max_y).step_by(scan_step) {
            let syu = sy as usize;
            let bot_y = syu + (ch as usize).saturating_sub(edge_off);
            let top_row = syu * (w + 1);
            let bot_row = bot_y * (w + 1);
            for sx in (min_x..=max_x).step_by(scan_step) {
                let sxu = sx as usize;
                let top_hits = h_psum[top_row + sxu + mx + span_x] - h_psum[top_row + sxu + mx];
                if top_hits < min_hx {
                    continue;
                }
                let bot_hits = h_psum[bot_row + sxu + mx + span_x] - h_psum[bot_row + sxu + mx];
                if bot_hits < min_hx {
                    continue;
                }
                let l_col = sxu * (h + 1);
                let l_hits = v_psum[l_col + syu + my + span_y] - v_psum[l_col + syu + my];
                if l_hits < min_hy {
                    continue;
                }
                let r_col = (sxu + (cw as usize).saturating_sub(edge_off)) * (h + 1);
                let r_hits = v_psum[r_col + syu + my + span_y] - v_psum[r_col + syu + my];
                if r_hits < min_hy {
                    continue;
                }

                // Verify inward green-channel border contrast so bright item icons never spoof a frame
                let mut g_border_sum = 0i32;
                let mut g_inner_sum = 0i32;
                let mut samples = 0i32;
                for xx in ((sxu + mx)..(sxu + mx + span_x)).step_by(3) {
                    let gb_t = bgr[(syu * w + xx) * 3 + 1].max(bgr[((syu + 1) * w + xx) * 3 + 1]) as i32;
                    let gi_t = bgr[((syu + inward) * w + xx) * 3 + 1] as i32;
                    let gb_b = bgr[(bot_y * w + xx) * 3 + 1].max(bgr[((bot_y + 1) * w + xx) * 3 + 1]) as i32;
                    let gi_b = bgr[((bot_y.saturating_sub(inward)) * w + xx) * 3 + 1] as i32;
                    g_border_sum += gb_t + gb_b;
                    g_inner_sum += gi_t + gi_b;
                    samples += 2;
                }
                if samples == 0 {
                    continue;
                }
                let mean_diff = (g_border_sum - g_inner_sum) as f32 / (samples as f32);
                if mean_diff < 22.0 * scale.min(1.0) {
                    continue;
                }
                let hit_score = (top_hits as f32 / span_x as f32)
                    + (bot_hits as f32 / span_x as f32)
                    + (l_hits as f32 / span_y as f32)
                    + (r_hits as f32 / span_y as f32)
                    + (mean_diff * 0.01);
                if best.as_ref().map_or(true, |(bs, _)| hit_score > *bs) {
                    best = Some((
                        hit_score,
                        ScreenRect {
                            x: sx,
                            y: sy,
                            w: cw,
                            h: ch,
                        },
                    ));
                }
            }
        }
    }
    best.map(|(_, r)| r)
}

fn locate_tooltip_beside_slot(
    gray: &[u8],
    w: usize,
    h: usize,
    slot: ScreenRect,
    scale: f32,
) -> Option<(ScreenRect, ScreenRect)> {
    let min_pw = ((230.0 * scale).round() as i32).clamp(130, 620) as usize;
    let max_pw = ((760.0 * scale).round() as i32).clamp(240, (w.saturating_sub(4)) as i32) as usize;
    let header_h = ((84.0 * scale).round() as i32).clamp(44, 240) as usize;
    if h <= header_h + 6 || w <= min_pw + 6 {
        return None;
    }

    let bg12 = ((12.0 * scale).round() as usize).clamp(5, 30);
    let tol_x = ((18.0 * scale).round() as i32).clamp(6, 48);
    let anchor_pad = ((8.0 * scale).round() as i32).max(6);
    let max_gaps = ((12.0 * scale).round() as usize).clamp(12, 32);
    let y_start = (slot.y - ((480.0 * scale).round() as i32)).max(2) as usize;
    let y_end = ((slot.y + ((48.0 * scale).round() as i32)).max(2) as usize).min(h - header_h - 2);

    let mut best_panel: Option<(f32, ScreenRect)> = None;

    for side in ["right", "left"] {
        if side == "right" {
            let x_anchor = slot.x + slot.w + ((5.0 * scale).round() as i32).max(2);
            if (x_anchor as usize) + min_pw >= w {
                continue;
            }
            let s_lo = (slot.x + slot.w).max(x_anchor - anchor_pad) as usize;
            let s_hi = ((x_anchor + tol_x).max(s_lo as i32) as usize).min(w - min_pw - 1);
            if s_lo > s_hi {
                continue;
            }
            let probe_x = (s_lo + min_pw / 2).min(w - 2);

            for y in y_start..=y_end {
                let pr = gray[y * w + probe_x] as i32;
                let pb = gray[(y + bg12) * w + probe_x] as i32;
                if pb > 46 || pr - pb < 10 {
                    continue;
                }
                let mut left_opt = None;
                for x in s_lo..=s_hi {
                    if x + 3 < w
                        && gray[y * w + x] >= 20
                        && gray[y * w + x + 1] >= 20
                        && (gray[y * w + x + 2] as i32 - gray[(y + bg12) * w + x + 2] as i32) >= 9
                    {
                        left_opt = Some(x);
                        break;
                    }
                }
                let Some(left) = left_opt else { continue };
                let mut right = left + 2;
                let mut gaps = 0usize;
                let lim_x = (left + max_pw).min(w - 1);
                while right < lim_x {
                    let g = gray[y * w + right] as i32;
                    let b = gray[(y + bg12) * w + right] as i32;
                    let ok = (20..=165).contains(&g) && (b < 26 || (b < 46 && g - b >= 9));
                    if ok {
                        right += 1;
                    } else if gaps < max_gaps && b < 42 {
                        gaps += 1;
                        right += 1;
                    } else {
                        break;
                    }
                }
                let pw = right.saturating_sub(left);
                if pw < min_pw {
                    continue;
                }
                if let Some((sc, prc)) = score_and_measure_panel(gray, w, h, left, y, pw, slot.y, scale) {
                    if best_panel.as_ref().map_or(true, |(bs, _)| sc > *bs) {
                        best_panel = Some((sc, prc));
                    }
                }
            }
        } else {
            let x_anchor = slot.x - ((5.0 * scale).round() as i32).max(2);
            if x_anchor <= min_pw as i32 {
                continue;
            }
            let e_lo = (x_anchor - tol_x).max(min_pw as i32) as usize;
            let e_hi = ((slot.x - 1).min(x_anchor + anchor_pad)).max(e_lo as i32) as usize;
            if e_lo > e_hi || e_hi >= w {
                continue;
            }
            let probe_x = e_hi.saturating_sub(min_pw / 2);

            for y in y_start..=y_end {
                let pr = gray[y * w + probe_x] as i32;
                let pb = gray[(y + bg12) * w + probe_x] as i32;
                if pb > 46 || pr - pb < 10 {
                    continue;
                }
                let mut right_opt = None;
                for x in (e_lo..=e_hi).rev() {
                    if x >= 3
                        && gray[y * w + x] >= 20
                        && gray[y * w + x - 1] >= 20
                        && (gray[y * w + x - 2] as i32 - gray[(y + bg12) * w + x - 2] as i32) >= 9
                    {
                        right_opt = Some(x + 1);
                        break;
                    }
                }
                let Some(right) = right_opt else { continue };
                let mut x = right.saturating_sub(3);
                let mut gaps = 0usize;
                let min_x = right.saturating_sub(max_pw);
                while x > min_x {
                    let g = gray[y * w + x] as i32;
                    let b = gray[(y + bg12) * w + x] as i32;
                    let ok = (20..=165).contains(&g) && (b < 26 || (b < 46 && g - b >= 9));
                    if ok {
                        x -= 1;
                    } else if gaps < max_gaps && b < 42 {
                        gaps += 1;
                        x -= 1;
                    } else {
                        break;
                    }
                }
                let left = x + 1;
                let pw = right.saturating_sub(left);
                if pw < min_pw {
                    continue;
                }
                if let Some((sc, prc)) = score_and_measure_panel(gray, w, h, left, y, pw, slot.y, scale) {
                    if best_panel.as_ref().map_or(true, |(bs, _)| sc > *bs) {
                        best_panel = Some((sc, prc));
                    }
                }
            }
        }
    }

    // Dark-interior fallback when top rule is partially clipped near window top
    let panel = if let Some((_, p)) = best_panel {
        p
    } else {
        let def_pw = ((380.0 * scale).round() as i32).clamp(220, 920);
        let def_ph = ((175.0 * scale).round() as i32).clamp(96, 440);
        let rx = slot.x + slot.w + ((8.0 * scale).round() as i32);
        let px = if rx + def_pw <= w as i32 - 4 {
            rx
        } else {
            (slot.x - def_pw - ((8.0 * scale).round() as i32)).max(4)
        };
        let py = slot.y.clamp(4, (h as i32 - def_ph - 4).max(4));
        let pw = def_pw.min(w as i32 - px - 2);
        let ph = def_ph.min(h as i32 - py - 2);
        if pw < 140 || ph < 70 {
            return None;
        }
        let mut lsum = 0u64;
        let mut cnt = 0u64;
        for yy in ((py + 12) as usize)..((py + ph.min(84)) as usize) {
            for xx in (((px + 12) as usize)..((px + pw.min(260)) as usize)).step_by(4) {
                lsum += gray[yy * w + xx] as u64;
                cnt += 1;
            }
        }
        if cnt == 0 || (lsum / cnt) > 68 {
            return None;
        }
        ScreenRect {
            x: px,
            y: py,
            w: pw,
            h: ph,
        }
    };

    // Full header crop (`top + 12*scale .. top + 90*scale`) includes category/rarity AND 1-2 line title + `×N`
    let tx = panel.x + ((10.0 * scale).round() as i32).max(4);
    let ty = panel.y + ((12.0 * scale).round() as i32).max(4);
    let tw = (panel.w - ((20.0 * scale).round() as i32)).max(80);
    let th = ((78.0 * scale).round() as i32).clamp(36, (panel.h - 16).max(36));
    Some((
        panel,
        ScreenRect {
            x: tx,
            y: ty,
            w: tw,
            h: th,
        },
    ))
}

fn score_and_measure_panel(
    gray: &[u8],
    w: usize,
    h: usize,
    left: usize,
    top: usize,
    pw: usize,
    slot_y: i32,
    scale: f32,
) -> Option<(f32, ScreenRect)> {
    let check_h = ((74.0 * scale).round() as usize).clamp(36, h.saturating_sub(top + 2));
    let mut bg_sum = 0u64;
    let mut bright_ink = 0u64;
    let mut cnt = 0u64;
    for yy in (top + 8)..(top + check_h) {
        for xx in ((left + 10)..(left + pw.saturating_sub(10))).step_by(3) {
            let v = gray[yy * w + xx];
            bg_sum += v as u64;
            if v >= 115 {
                bright_ink += 1;
            }
            cnt += 1;
        }
    }
    if cnt == 0 {
        return None;
    }
    let mean_interior = (bg_sum as f32) / (cnt as f32);
    // Genuine tooltip interior is dark (`<= 58`) yet contains readable title text (`bright_ink >= 4`)
    if mean_interior > 58.0 || bright_ink < 4 {
        return None;
    }

    // Locate bottom horizontal rule for accurate tooltip occlusion height
    let y_min = (top + ((92.0 * scale).round() as usize)).min(h.saturating_sub(3));
    let y_max = (top + ((580.0 * scale).round() as usize)).min(h.saturating_sub(3));
    let in_off = ((6.0 * scale).round() as usize).clamp(3, 12);
    let mut bottom = (top + ((175.0 * scale).round() as usize)).min(h - 1);
    for yy in y_min..y_max {
        let mut rule_hits = 0usize;
        let mut in_sum = 0u32;
        let mut cols = 0usize;
        for xx in ((left + 10)..(left + pw.saturating_sub(10))).step_by(4) {
            let rb = gray[yy * w + xx].max(gray[(yy + 1) * w + xx]) as i32;
            let ri = gray[(yy.saturating_sub(in_off)) * w + xx] as i32;
            if rb >= 22 && rb - ri >= 11 {
                rule_hits += 1;
            }
            in_sum += ri as u32;
            cols += 1;
        }
        if cols > 0 && (rule_hits * 100 / cols) >= 78 && (in_sum / cols as u32) <= 28 {
            bottom = yy + 1;
            break;
        }
    }

    let dist_penalty = ((top as i32 - slot_y).abs() as f32) * 0.04;
    let score = (62.0 - mean_interior) + (pw as f32 * 0.05) - dist_penalty;
    Some((
        score,
        ScreenRect {
            x: left as i32,
            y: top as i32,
            w: pw as i32,
            h: (bottom.saturating_sub(top)).max(72) as i32,
        },
    ))
}

// ======================================================================================
// Canonical 80x80 Stack Quantity Digit Reader (`grid.py:_DIGITS` port)
// ======================================================================================

fn lookup_canonical_digit(width: i32, top: i32, bottom: i32, area: usize) -> Option<i64> {
    let (digit, min_a, max_a) = match (width, top, bottom) {
        (7, 62, 71) => (0, 28, 38),
        (4, 62, 71) | (3, 62, 71) | (5, 62, 71) => (1, 15, 24),
        (6, 62, 71) => (2, 19, 29),
        (6, 62, 75) => (3, 26, 35),
        (8, 62, 76) => (4, 38, 50),
        (7, 63, 75) => (5, 22, 32),
        (9, 59, 71) => (6, 32, 43),
        (7, 62, 72) => (7, 22, 30),
        (7, 58, 71) => (8, 35, 43),
        (8, 58, 71) => (8, 39, 47),
        (8, 62, 75) => (9, 37, 45),
        (9, 62, 75) => (9, 39, 49),
        _ => return None,
    };
    (area >= min_a && area <= max_a).then_some(digit)
}

fn connected_components_8(pts: &mut HashSet<(i32, i32)>) -> Vec<(i32, i32, i32, i32, usize)> {
    let mut comps = Vec::new();
    while let Some(&seed) = pts.iter().next() {
        pts.remove(&seed);
        let (mut l, mut t, mut r, mut b) = (seed.0, seed.1, seed.0, seed.1);
        let mut stack = vec![seed];
        let mut area = 0usize;
        while let Some((x, y)) = stack.pop() {
            area += 1;
            l = l.min(x);
            r = r.max(x);
            t = t.min(y);
            b = b.max(y);
            for u in (x - 1)..=(x + 1) {
                for v in (y - 1)..=(y + 1) {
                    if pts.remove(&(u, v)) {
                        stack.push((u, v));
                    }
                }
            }
        }
        comps.push((l, t, r + 1, b + 1, area));
    }
    comps
}

/// Read bottom-right stack count (`1..99`) and capacity/counter marker from any square slot patch.
pub fn read_slot_quantity(patch_bgr: &[u8], w: usize, h: usize) -> (Option<i64>, String) {
    if w < 24 || h < 24 || patch_bgr.len() < w * h * 3 {
        return (None, String::new());
    }
    let canon = if w == 80 && h == 80 {
        patch_bgr[..80 * 80 * 3].to_vec()
    } else {
        resize_bgr_area(patch_bgr, w, h, 80, 80)
    };

    let mut ink = HashSet::new();
    let mut bright = HashSet::new();
    for v in 58..77i32 {
        let base = (v as usize) * 80 * 3;
        for u in 39..76i32 {
            let o = base + (u as usize) * 3;
            let lvl = canon[o].min(canon[o + 1]).min(canon[o + 2]);
            if u >= 52 && lvl >= 115 {
                ink.insert((u, v));
            }
            if u < 62 && v < 73 && lvl >= 185 {
                bright.insert((u, v));
            }
        }
    }

    let bright_len = bright.len();
    let squares = connected_components_8(&mut bright)
        .into_iter()
        .filter(|&(l, t, r, b, a)| (3..=4).contains(&(r - l)) && (3..=4).contains(&(b - t)) && a >= 7)
        .count();
    let marker = if squares >= 4 {
        "capacity".to_string()
    } else if bright_len >= 32 {
        "counter".to_string()
    } else {
        String::new()
    };

    let mut figures: Vec<_> = connected_components_8(&mut ink)
        .into_iter()
        .filter(|&(_, t, _, b, _)| b - t >= 6)
        .collect();
    figures.sort_by_key(|c| c.0);
    if !(1..=2).contains(&figures.len()) {
        return (None, marker);
    }
    let last_r = figures.last().unwrap().2;
    if !(71..=75).contains(&last_r) {
        return (None, marker);
    }
    if figures.len() == 2 && !(1..=4).contains(&(figures[1].0 - figures[0].2)) {
        return (None, marker);
    }
    let mut val = 0i64;
    for (l, t, r, b, area) in figures {
        let Some(d) = lookup_canonical_digit(r - l, t, b, area) else {
            return (None, marker);
        };
        if val == 0 && d == 0 {
            return (None, marker);
        }
        val = val * 10 + d;
    }
    let qty = if marker.is_empty() { Some(val) } else { None };
    (qty, marker)
}

/// Read slot stack quantity while explicitly distinguishing:
/// - confirmed single item (`max_stack <= 1` or clean bottom-right corner without digit badge -> `(Some(1), false, "")`)
/// - confirmed multi-stack digit (`(Some(N), false, "")`)
/// - unreadable/uncertain stack badge (`max_stack > 1` and bottom-right white digit strokes exist with dark shadow
///   contrast, yet glyph decoding failed -> `(None, true, "qty_uncertain")` — NEVER silently coerced to confirmed `1`!).
pub fn read_slot_quantity_with_uncertainty(
    patch_bgr: &[u8],
    w: usize,
    h: usize,
    max_stack: i64,
) -> (Option<i64>, bool, String) {
    if max_stack <= 1 {
        return (Some(1), false, String::new());
    }
    let (parsed, marker) = read_slot_quantity(patch_bgr, w, h);
    if !marker.is_empty() {
        // Equipment capacity / counter badge, not a stack count
        return (Some(1), false, marker);
    }
    if let Some(q) = parsed {
        return (Some(q.max(1)), false, String::new());
    }
    if w < 24 || h < 24 || patch_bgr.len() < w * h * 3 {
        return (None, true, "qty_uncertain".to_string());
    }
    let canon = if w == 80 && h == 80 {
        patch_bgr[..80 * 80 * 3].to_vec()
    } else {
        resize_bgr_area(patch_bgr, w, h, 80, 80)
    };
    let mut white_stroke_px = 0usize;
    for v in 60..76usize {
        for u in 56..76usize {
            let o = (v * 80 + u) * 3;
            let min_c = canon[o].min(canon[o + 1]).min(canon[o + 2]);
            let max_c = canon[o].max(canon[o + 1]).max(canon[o + 2]);
            if min_c >= 145 && max_c.saturating_sub(min_c) <= 42 {
                // Verify dark outline/shadow neighbor typical of HUD quantity digits (prevents bright artwork false-positives)
                let mut has_dark_neighbor = false;
                for (du, dv) in [(-2i32, 0), (2, 0), (0, -2), (0, 2)] {
                    let nu = (u as i32 + du).clamp(0, 79) as usize;
                    let nv = (v as i32 + dv).clamp(0, 79) as usize;
                    let no = (nv * 80 + nu) * 3;
                    let nl = ((canon[no] as u32 + canon[no + 1] as u32 + canon[no + 2] as u32) / 3) as u8;
                    if nl <= 78 {
                        has_dark_neighbor = true;
                        break;
                    }
                }
                if has_dark_neighbor {
                    white_stroke_px += 1;
                }
            }
        }
    }
    if white_stroke_px >= 9 {
        (None, true, "qty_uncertain".to_string())
    } else {
        (Some(1), false, String::new())
    }
}

// ======================================================================================
// Fast Pure-Rust Full-Screen Inventory Slot Lattice Detector (`stash`, `weapon_locker`, `bag`, `field_container`, `shop`)
// ======================================================================================

struct BorderPrefixMaps {
    w: usize,
    h: usize,
    scale: f32,
    top_p: Vec<u16>,
    bot_p: Vec<u16>,
    left_p: Vec<u16>,
    right_p: Vec<u16>,
}

impl BorderPrefixMaps {
    fn build(gray: &[u8], w: usize, h: usize, inward: usize, scale: f32) -> Self {
        let inw = inward.clamp(2, 12);
        let dilate5 = scale >= 1.25;
        let mut top_p = vec![0u16; h * (w + 1)];
        let mut bot_p = vec![0u16; h * (w + 1)];
        for y in 0..h {
            // Symmetric vertical dilation (`y-1..=y+1` FHD, `y-2..=y+2` QHD/4K) prevents 1px
            // fractional slot-height jitter (`106px` vs `107px` at QHD 1.333x) from missing hairlines!
            let yp = y.saturating_sub(1);
            let yn = (y + 1).min(h - 1);
            let yp2 = if dilate5 { y.saturating_sub(2) } else { yp };
            let yn2 = if dilate5 { (y + 2).min(h - 1) } else { yn };
            let yd = (y + inw).min(h - 1);
            let yu = y.saturating_sub(inw);
            let base = y * (w + 1);
            let mut at = 0u16;
            let mut ab = 0u16;
            for x in 0..w {
                let b = gray[yp2 * w + x]
                    .max(gray[yp * w + x])
                    .max(gray[y * w + x])
                    .max(gray[yn * w + x])
                    .max(gray[yn2 * w + x]);
                let idn = gray[yd * w + x];
                let iup = gray[yu * w + x];
                if (b >= 22 && idn <= 68 && b as i32 - idn as i32 >= 8)
                    || (b >= 140 && idn <= 118 && b as i32 - idn as i32 >= 12)
                {
                    at += 1;
                }
                if (b >= 22 && iup <= 68 && b as i32 - iup as i32 >= 8)
                    || (b >= 140 && iup <= 118 && b as i32 - iup as i32 >= 12)
                {
                    ab += 1;
                }
                top_p[base + x + 1] = at;
                bot_p[base + x + 1] = ab;
            }
        }

        let mut left_p = vec![0u16; w * (h + 1)];
        let mut right_p = vec![0u16; w * (h + 1)];
        for x in 0..w {
            // Symmetric horizontal dilation (`x-1..=x+1` FHD, `x-2..=x+2` QHD/4K)
            let xp = x.saturating_sub(1);
            let xn = (x + 1).min(w - 1);
            let xp2 = if dilate5 { x.saturating_sub(2) } else { xp };
            let xn2 = if dilate5 { (x + 2).min(w - 1) } else { xn };
            let xr = (x + inw).min(w - 1);
            let xl = x.saturating_sub(inw);
            let base = x * (h + 1);
            let mut al = 0u16;
            let mut ar = 0u16;
            for y in 0..h {
                let b = gray[y * w + xp2]
                    .max(gray[y * w + xp])
                    .max(gray[y * w + x])
                    .max(gray[y * w + xn])
                    .max(gray[y * w + xn2]);
                let irt = gray[y * w + xr];
                let ilt = gray[y * w + xl];
                if (b >= 22 && irt <= 68 && b as i32 - irt as i32 >= 8)
                    || (b >= 140 && irt <= 118 && b as i32 - irt as i32 >= 12)
                {
                    al += 1;
                }
                if (b >= 22 && ilt <= 68 && b as i32 - ilt as i32 >= 8)
                    || (b >= 140 && ilt <= 118 && b as i32 - ilt as i32 >= 12)
                {
                    ar += 1;
                }
                left_p[base + y + 1] = al;
                right_p[base + y + 1] = ar;
            }
        }

        Self {
            w,
            h,
            scale,
            top_p,
            bot_p,
            left_p,
            right_p,
        }
    }

    #[inline]
    fn cell_ok(&self, sx: i32, sy: i32, cw: i32, ch: i32) -> (bool, f32) {
        if sx < 2 || sy < 2 || (sx + cw) as usize >= self.w - 1 || (sy + ch) as usize >= self.h - 1 {
            return (false, 0.0);
        }
        let x = sx as usize;
        let y = sy as usize;
        let wu = cw as usize;
        let hu = ch as usize;
        let mx = (wu / 14).max(3);
        let my = (hu / 14).max(3);
        let span_x = wu.saturating_sub(2 * mx).max(6);
        let span_y = hu.saturating_sub(2 * my).max(6);
        let min_ratio = if self.scale >= 1.20 { 0.50 } else { 0.56 };

        let tr = (self.top_p[y * (self.w + 1) + x + mx + span_x]
            - self.top_p[y * (self.w + 1) + x + mx]) as f32
            / (span_x as f32);
        if tr < min_ratio {
            return (false, 0.0);
        }
        let by = y + hu - 2;
        let br = (self.bot_p[by * (self.w + 1) + x + mx + span_x]
            - self.bot_p[by * (self.w + 1) + x + mx]) as f32
            / (span_x as f32);
        if br < min_ratio {
            return (false, 0.0);
        }
        let lr = (self.left_p[x * (self.h + 1) + y + my + span_y]
            - self.left_p[x * (self.h + 1) + y + my]) as f32
            / (span_y as f32);
        if lr < min_ratio {
            return (false, 0.0);
        }
        let rx = x + wu - 2;
        let rr = (self.right_p[rx * (self.h + 1) + y + my + span_y]
            - self.right_p[rx * (self.h + 1) + y + my]) as f32
            / (span_y as f32);
        if rr < min_ratio {
            return (false, 0.0);
        }
        (true, 0.25 * (tr + br + lr + rr))
    }

    #[inline]
    fn border_sides_count(&self, sx: i32, sy: i32, cw: i32, ch: i32) -> usize {
        if sx < 2 || sy < 2 || (sx + cw) as usize >= self.w - 1 || (sy + ch) as usize >= self.h - 1 {
            return 0;
        }
        let x = sx as usize;
        let y = sy as usize;
        let wu = cw as usize;
        let hu = ch as usize;
        let mx = (wu / 14).max(3);
        let my = (hu / 14).max(3);
        let span_x = wu.saturating_sub(2 * mx).max(6);
        let span_y = hu.saturating_sub(2 * my).max(6);
        let min_ratio = if self.scale >= 1.20 { 0.50 } else { 0.56 };

        let tr = (self.top_p[y * (self.w + 1) + x + mx + span_x]
            - self.top_p[y * (self.w + 1) + x + mx]) as f32
            / (span_x as f32);
        let by = y + hu - 2;
        let br = (self.bot_p[by * (self.w + 1) + x + mx + span_x]
            - self.bot_p[by * (self.w + 1) + x + mx]) as f32
            / (span_x as f32);
        let lr = (self.left_p[x * (self.h + 1) + y + my + span_y]
            - self.left_p[x * (self.h + 1) + y + my]) as f32
            / (span_y as f32);
        let rx = x + wu - 2;
        let rr = (self.right_p[rx * (self.h + 1) + y + my + span_y]
            - self.right_p[rx * (self.h + 1) + y + my]) as f32
            / (span_y as f32);
        usize::from(tr >= min_ratio)
            + usize::from(br >= min_ratio)
            + usize::from(lr >= min_ratio)
            + usize::from(rr >= min_ratio)
    }

    #[inline]
    fn cell_ok_near(&self, sx: i32, sy: i32, cw: i32, ch: i32) -> Option<(i32, i32, f32)> {
        let (ok, sc) = self.cell_ok(sx, sy, cw, ch);
        if ok {
            return Some((sx, sy, sc));
        }
        let mut best: Option<(i32, i32, f32)> = None;
        let offsets: &[(i32, i32)] = if self.scale >= 1.20 {
            &[
                (1, 0), (-1, 0), (0, 1), (0, -1),
                (2, 0), (-2, 0), (0, 2), (0, -2),
                (1, 1), (-1, -1), (1, -1), (-1, 1),
            ]
        } else {
            &[(1, 0), (-1, 0), (0, 1), (0, -1)]
        };
        for &(dx, dy) in offsets {
            let (ok2, sc2) = self.cell_ok(sx + dx, sy + dy, cw, ch);
            if ok2 && best.as_ref().map_or(true, |b| sc2 > b.2) {
                best = Some((sx + dx, sy + dy, sc2));
            }
        }
        best
    }
}

fn synthesize_landmark_template(lm: &LandmarkSpec, target_sz: usize) -> (Vec<f32>, usize) {
    let base = lm.base_size.max(12);
    let mut img = vec![lm.bg_value; base * base];
    for r in 0..lm.grid_rows {
        for c in 0..lm.grid_cols {
            let is_bright = lm.bright_tiles.iter().any(|t| t[0] == r && t[1] == c);
            let val = if is_bright {
                lm.bright_value
            } else {
                lm.dark_value
            };
            let y0 = lm.tile_offset + r * lm.tile_step;
            let x0 = lm.tile_offset + c * lm.tile_step;
            for yy in y0..(y0 + lm.tile_size).min(base) {
                for xx in x0..(x0 + lm.tile_size).min(base) {
                    img[yy * base + xx] = val;
                }
            }
        }
    }
    let sz = target_sz.max(10);
    let mut out = vec![0.0f32; sz * sz];
    for y in 0..sz {
        let sy = (y * base / sz).min(base - 1);
        for x in 0..sz {
            let sx = (x * base / sz).min(base - 1);
            out[y * sz + x] = img[sy * base + sx];
        }
    }
    let mean = out.iter().sum::<f32>() / (out.len() as f32);
    let mut norm_sq = 0.0f32;
    for v in &mut out {
        *v -= mean;
        norm_sq += *v * *v;
    }
    let norm = norm_sq.sqrt().max(1e-5);
    for v in &mut out {
        *v /= norm;
    }
    (out, sz)
}

fn find_bag_landmark(gray: &[u8], w: usize, h: usize, scale: f32, lm: &LandmarkSpec) -> Option<(i32, i32, bool)> {
    let tw = ((lm.base_size as f32 * scale).round() as usize).clamp(12, 64);
    let (tmpl, sz) = synthesize_landmark_template(lm, tw);
    let (tmpl_half, sz_h) = synthesize_landmark_template(lm, (tw / 2).max(8));

    let x1 = ((w as f32 * 0.88) as usize).min(w.saturating_sub(sz + 2));
    let y0 = ((h as f32 * 0.06) as usize).min(h.saturating_sub(sz + 2));
    let y1 = ((h as f32 * 0.80) as usize).min(h.saturating_sub(sz + 2));
    if x1 <= sz + 4 || y1 <= y0 + sz + 4 {
        return None;
    }

    // Coarse stride-2 search (max ±1px phase error on 3x3 mosaic at any resolution!) -> top-8 -> 1px fine NCC
    let mut coarse_peaks: Vec<(f32, usize, usize)> = Vec::new();
    for y in (y0..=y1.saturating_sub(sz_h * 2)).step_by(2) {
        for x in (8..=x1.saturating_sub(sz_h * 2)).step_by(2) {
            let mut sum = 0.0f32;
            for ty in 0..sz_h {
                let row = (y + ty * 2) * w + x;
                for tx in 0..sz_h {
                    sum += gray[row + tx * 2] as f32;
                }
            }
            let mean = sum / ((sz_h * sz_h) as f32);
            let mut dot = 0.0f32;
            let mut nsq = 0.0f32;
            for ty in 0..sz_h {
                let row = (y + ty * 2) * w + x;
                for tx in 0..sz_h {
                    let d = gray[row + tx * 2] as f32 - mean;
                    nsq += d * d;
                    dot += d * tmpl_half[ty * sz_h + tx];
                }
            }
            if nsq < 320.0 {
                continue;
            }
            let ncc = dot / nsq.sqrt();
            if ncc >= 0.36 {
                coarse_peaks.push((ncc, x, y));
            }
        }
    }
    coarse_peaks.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));

    let mut best: Option<(f32, usize, usize)> = None;
    let mut checked = 0usize;
    for &(_, cx, cy) in &coarse_peaks {
        if checked >= 8 {
            break;
        }
        if best.as_ref().is_some_and(|b| {
            (cx as i32 - b.1 as i32).abs() < sz as i32 && (cy as i32 - b.2 as i32).abs() < sz as i32
        }) {
            continue;
        }
        checked += 1;
        let fx0 = cx.saturating_sub(6);
        let fx1 = (cx + 6).min(x1);
        let fy0 = cy.saturating_sub(6);
        let fy1 = (cy + 6).min(y1);
        for fy in fy0..=fy1 {
            for fx in fx0..=fx1 {
                let mut sum = 0.0f32;
                let mut hi = 0u8;
                let mut lo = 255u8;
                for ty in 0..sz {
                    let row = (fy + ty) * w + fx;
                    for tx in 0..sz {
                        let v = gray[row + tx];
                        sum += v as f32;
                        hi = hi.max(v);
                        lo = lo.min(v);
                    }
                }
                if hi < 140 || hi.saturating_sub(lo) < 65 {
                    continue;
                }
                let mean = sum / ((sz * sz) as f32);
                let mut dot = 0.0f32;
                let mut nsq = 0.0f32;
                for ty in 0..sz {
                    let row = (fy + ty) * w + fx;
                    for tx in 0..sz {
                        let d = gray[row + tx] as f32 - mean;
                        nsq += d * d;
                        dot += d * tmpl[ty * sz + tx];
                    }
                }
                if nsq < 800.0 {
                    continue;
                }
                let ncc = dot / nsq.sqrt();
                if ncc >= lm.min_match_score && best.as_ref().map_or(true, |b| ncc > b.0) {
                    best = Some((ncc, fx, fy));
                }
            }
        }
    }

    let (_, mx, my) = best?;
    let cx_full = (mx + sz / 2) as i32;
    let cy_full = (my + sz / 2) as i32;
    let is_left = (cx_full as f32) < (w as f32 * lm.left_side_max_x_ratio);
    Some((cx_full, cy_full, is_left))
}

fn rect_overlap_frac(cell: ScreenRect, panel: ScreenRect) -> f32 {
    let ix1 = cell.x.max(panel.x);
    let iy1 = cell.y.max(panel.y);
    let ix2 = (cell.x + cell.w).min(panel.x + panel.w);
    let iy2 = (cell.y + cell.h).min(panel.y + panel.h);
    if ix2 <= ix1 || iy2 <= iy1 || cell.w <= 0 || cell.h <= 0 {
        return 0.0;
    }
    ((ix2 - ix1) * (iy2 - iy1)) as f32 / ((cell.w * cell.h) as f32)
}

/// Measure undilated 1-2px border hairline contrast against the inner dark frame margin (`inw` px inward).
/// Centers QHD/4K lattice coordinates onto the true hairline peak rather than the `-2px` leading edge of `dilate5`.
fn raw_cell_border_contrast(
    gray: &[u8],
    w: usize,
    h: usize,
    sx: i32,
    sy: i32,
    cw: i32,
    ch: i32,
    inw: usize,
) -> f32 {
    if sx < 2 || sy < 2 || cw < 16 || ch < 16 || (sx + cw) as usize >= w - 1 || (sy + ch) as usize >= h - 1 {
        return -999.0;
    }
    let x0 = sx as usize;
    let y0 = sy as usize;
    let wu = cw as usize;
    let hu = ch as usize;
    let in_d = inw.clamp(2, (hu / 4).max(2));
    let mx = (wu / 10).max(4);
    let my = (hu / 10).max(4);
    let mut diff_sum = 0i32;
    let mut cnt = 0i32;

    let by = y0 + hu - 2;
    for xx in ((x0 + mx)..(x0 + wu.saturating_sub(mx))).step_by(4) {
        let bt = gray[y0 * w + xx].max(gray[(y0 + 1) * w + xx]) as i32;
        let it = gray[(y0 + in_d) * w + xx] as i32;
        let bb = gray[by * w + xx].max(gray[(by + 1) * w + xx]) as i32;
        let ib = gray[(by.saturating_sub(in_d)) * w + xx] as i32;
        diff_sum += (bt - it) + (bb - ib);
        cnt += 2;
    }
    let rx = x0 + wu - 2;
    for yy in ((y0 + my)..(y0 + hu.saturating_sub(my))).step_by(4) {
        let bl = gray[yy * w + x0].max(gray[yy * w + x0 + 1]) as i32;
        let il = gray[yy * w + x0 + in_d] as i32;
        let br = gray[yy * w + rx].max(gray[yy * w + rx + 1]) as i32;
        let ir = gray[yy * w + rx.saturating_sub(in_d)] as i32;
        diff_sum += (bl - il) + (br - ir);
        cnt += 2;
    }
    if cnt == 0 {
        -999.0
    } else {
        (diff_sum as f32) / (cnt as f32)
    }
}

fn inspect_cell_occupancy_and_qty(
    bgr: &[u8],
    gray: &[u8],
    w: usize,
    rect: ScreenRect,
    is_wide: bool,
    read_qty: bool,
) -> (bool, Option<i64>, String) {
    let mx0 = rect.x as usize + ((rect.w as usize) * 16) / 100;
    let mx1 = rect.x as usize + ((rect.w as usize) * 84) / 100;
    let my0 = rect.y as usize + ((rect.h as usize) * 16) / 100;
    let my1 = rect.y as usize + ((rect.h as usize) * 80) / 100;

    let mut sum = 0.0f32;
    let mut sum_sq = 0.0f32;
    let mut cnt = 0.0f32;
    let mut max_chroma = 0i32;
    for yy in (my0..my1).step_by(2) {
        for xx in (mx0..mx1).step_by(2) {
            let g = gray[yy * w + xx] as f32;
            sum += g;
            sum_sq += g * g;
            cnt += 1.0;
            let o = (yy * w + xx) * 3;
            let b = bgr[o] as i32;
            let gc = bgr[o + 1] as i32;
            let r = bgr[o + 2] as i32;
            let chr = r.max(gc).max(b) - r.min(gc).min(b);
            max_chroma = max_chroma.max(chr);
        }
    }
    if cnt < 4.0 {
        return (true, None, String::new());
    }
    let mean = sum / cnt;
    let var = (sum_sq / cnt - mean * mean).max(0.0);
    let std = var.sqrt();
    let empty = std < 8.8 && max_chroma < 26 && mean < 44.0;
    if empty || !read_qty || is_wide {
        return (empty, None, String::new());
    }

    let cw = rect.w as usize;
    let ch = rect.h as usize;
    let mut patch = vec![0u8; cw * ch * 3];
    for r in 0..ch {
        let so = ((rect.y as usize + r) * w + rect.x as usize) * 3;
        let doff = r * cw * 3;
        patch[doff..doff + cw * 3].copy_from_slice(&bgr[so..so + cw * 3]);
    }
    let (qty, marker) = read_slot_quantity(&patch, cw, ch);
    (false, qty, marker)
}

/// Detect visible inventory slot lattices (`stash`, `weapon_locker`, `bag`, `field_container`, `shop`) on a full client frame.
pub fn detect_inventory_grids(
    bgr: &[u8],
    w: usize,
    h: usize,
    vspec: &VisionSpec,
    read_qty: bool,
) -> InventoryGridScan {
    let mut empty_res = InventoryGridScan {
        screen_type: "none".into(),
        tooltip_rect: None,
        grids: Vec::new(),
        stash_used: None,
        stash_capacity: None,
        bag_used: None,
        bag_capacity: None,
        safe_pocket_used: None,
        safe_pocket_capacity: None,
    };
    if w < 640 || h < 360 || bgr.len() < w * h * 3 {
        return empty_res;
    }

    let scale = compute_ui_scale(w as i32, h as i32, vspec);
    let pitch = ((vspec.reference_pitch as f32 * scale).round() as i32).clamp(38, 260);
    let sw = ((vspec.reference_slot_size as f32 * scale).round() as i32).clamp(36, 240);
    let gutter = (pitch - sw).max(1);
    let wide_w = (sw * (vspec.wide_slot_multiplier.max(2) as i32) + gutter).clamp(72, 500);

    let mut gray = vec![0u8; w * h];
    for i in 0..(w * h) {
        let o = i * 3;
        gray[i] = bgr_to_luma(bgr[o], bgr[o + 1], bgr[o + 2]);
    }

    // 1. Detect any active highlighted slot & open tooltip panel for occlusion protection
    if let Some(hl_slot) = find_highlighted_slot_only(bgr, w, h, scale, sw, wide_w, -1, -1, vspec) {
        if let Some((p_rect, _)) = locate_tooltip_beside_slot(&gray, w, h, hl_slot, scale) {
            empty_res.tooltip_rect = Some(p_rect);
        }
    }
    let tip_rect = empty_res.tooltip_rect;

    let inward = ((sw as f32 * 0.045).round() as usize).clamp(2, 10);
    let maps = BorderPrefixMaps::build(&gray, w, h, inward, scale);

    let mut grids = Vec::new();
    let mut bag_is_left = false;

    // 2. Landmark-anchored Bag Grid (`"bag"`)
    if let Some((lm_x, lm_y, is_left)) = find_bag_landmark(&gray, w, h, scale, &vspec.landmark) {
        bag_is_left = is_left;
        let max_cols = if is_left { 12usize } else { 10usize };
        let anchor_y = lm_y + ((29.0 * scale).round() as i32);

        let mut bx0 = lm_x;
        let mut by0 = anchor_y;
        let mut best_hits = 0usize;
        let dy_lim = ((7.0 * scale).round() as i32).clamp(6, 18);
        let dx_lim = ((16.0 * scale).round() as i32).clamp(16, 36);
        for dy in -dy_lim..=dy_lim {
            for dx in -dx_lim..=dx_lim {
                let tx = lm_x + dx;
                let ty = anchor_y + dy;
                let mut hits = 0usize;
                for c in 0..max_cols {
                    let sx = tx + (c as i32) * pitch;
                    if maps.cell_ok(sx, ty, sw, sw).0 {
                        hits += 1;
                    }
                }
                if hits > best_hits {
                    best_hits = hits;
                    bx0 = tx;
                    by0 = ty;
                }
            }
        }

        if best_hits >= 2 {
            // Check row 1 vertical pitch: standard `pitch` vs shop `~1.357 * pitch`
            let shop_pitch_y = ((pitch as f32) * 1.357).round() as i32;
            let mut std_r1 = 0usize;
            let mut shop_r1 = 0usize;
            for c in 0..max_cols {
                let sx = bx0 + (c as i32) * pitch;
                if maps.cell_ok_near(sx, by0 + pitch, sw, sw).is_some() {
                    std_r1 += 1;
                }
                if maps.cell_ok_near(sx, by0 + shop_pitch_y, sw, sw).is_some() {
                    shop_r1 += 1;
                }
            }
            let pitch_y = if shop_r1 > std_r1 + 1 && shop_r1 >= 3 {
                shop_pitch_y
            } else {
                pitch
            };

            let mut bag_cells = Vec::new();
            let mut max_col_seen = 0usize;
            let mut rows_seen = 0usize;
            for r in 0..5usize {
                let sy = by0 + (r as i32) * pitch_y;
                if (sy + sw) as usize >= h - 2 {
                    break;
                }
                let mut row_cells = Vec::new();
                let mut vis_in_row = 0usize;
                let mut occ_in_row = 0usize;
                for c in 0..max_cols {
                    let sx = bx0 + (c as i32) * pitch;
                    if (sx + sw) as usize >= w - 2 {
                        break;
                    }
                    let cand_rc = ScreenRect {
                        x: sx,
                        y: sy,
                        w: sw,
                        h: sw,
                    };
                    let overlaps_tip = tip_rect.is_some_and(|tr| rect_overlap_frac(cand_rc, tr) >= 0.08);
                    if let Some((fx, fy, _)) = maps.cell_ok_near(sx, sy, sw, sw) {
                        if !overlaps_tip {
                            let rc = ScreenRect {
                                x: fx,
                                y: fy,
                                w: sw,
                                h: sw,
                            };
                            let (emp, qty, marker) =
                                inspect_cell_occupancy_and_qty(bgr, &gray, w, rc, false, read_qty);
                            row_cells.push(DetectedSlotCell {
                                rect: rc,
                                row: r,
                                col: c,
                                region: "bag".into(),
                                is_wide: false,
                                empty: emp,
                                occluded: false,
                                qty,
                                marker,
                            });
                            vis_in_row += 1;
                            max_col_seen = max_col_seen.max(c + 1);
                            continue;
                        }
                    }
                    if overlaps_tip {
                        row_cells.push(DetectedSlotCell {
                            rect: cand_rc,
                            row: r,
                            col: c,
                            region: "bag".into(),
                            is_wide: false,
                            empty: false,
                            occluded: true,
                            qty: None,
                            marker: String::new(),
                        });
                        occ_in_row += 1;
                    }
                }
                if vis_in_row + occ_in_row < 2 {
                    break;
                }
                // Trim trailing tooltip-only phantom columns beyond detected row width
                let eff_cols = if max_col_seen >= 6 { max_col_seen } else { max_cols };
                for cell in row_cells {
                    if cell.col < eff_cols {
                        bag_cells.push(cell);
                    }
                }
                rows_seen = r + 1;
            }

            if bag_cells.len() >= 4 {
                let cap = bag_cells.len();
                let used = bag_cells.iter().filter(|c| !c.empty && !c.occluded).count();
                empty_res.bag_capacity = Some(cap);
                empty_res.bag_used = Some(used);
                grids.push(DetectedSlotGrid {
                    region: "bag".into(),
                    rows: rows_seen,
                    cols: max_col_seen.max(1),
                    is_wide: false,
                    cells: bag_cells,
                });

                // 2B. Separate lower Safe-Pocket / Lockbox row(s) below bag + optional weapon row
                let sp_y_min = by0 + (rows_seen as i32) * pitch_y + (pitch / 2).max(16);
                let sp_y_max = (sp_y_min + pitch * 4).min(h as i32 - sw - 4);
                if sp_y_min < sp_y_max {
                    let mut sp_best: Option<(usize, i32, i32)> = None;
                    for ty in (sp_y_min..=sp_y_max).step_by(2) {
                        for dx in -4..=4 {
                            let tx = bx0 + dx;
                            let mut hits = 0usize;
                            for c in 0..6usize {
                                let sx = tx + (c as i32) * pitch;
                                if (sx + sw) as usize >= w - 2 {
                                    break;
                                }
                                if maps.cell_ok(sx, ty, sw, sw).0 {
                                    hits += 1;
                                } else if c >= 2 {
                                    break;
                                }
                            }
                            if hits >= 2 && hits <= 6 {
                                if sp_best.map_or(true, |(bh, _, _)| hits > bh) {
                                    sp_best = Some((hits, tx, ty));
                                }
                            }
                        }
                    }
                    if let Some((sp_cols, sp_x0, sp_y0)) = sp_best {
                        let mut sp_cells = Vec::new();
                        let mut sp_rows = 0usize;
                        for rr in 0..2usize {
                            let sy = sp_y0 + (rr as i32) * pitch;
                            if (sy + sw) as usize >= h - 2 {
                                break;
                            }
                            let mut row_hits = 0usize;
                            let mut row_vec = Vec::new();
                            for c in 0..sp_cols {
                                let sx = sp_x0 + (c as i32) * pitch;
                                if let Some((fx, fy, _)) = maps.cell_ok_near(sx, sy, sw, sw) {
                                    let rc = ScreenRect {
                                        x: fx,
                                        y: fy,
                                        w: sw,
                                        h: sw,
                                    };
                                    let occ = tip_rect
                                        .is_some_and(|tr| rect_overlap_frac(rc, tr) >= 0.08);
                                    let (emp, qty, marker) = if occ {
                                        (false, None, String::new())
                                    } else {
                                        inspect_cell_occupancy_and_qty(
                                            bgr, &gray, w, rc, false, read_qty,
                                        )
                                    };
                                    row_vec.push(DetectedSlotCell {
                                        rect: rc,
                                        row: rr,
                                        col: c,
                                        region: "safe_pocket".into(),
                                        is_wide: false,
                                        empty: emp,
                                        occluded: occ,
                                        qty,
                                        marker,
                                    });
                                    row_hits += 1;
                                }
                            }
                            if row_hits >= 2 {
                                sp_cells.extend(row_vec);
                                sp_rows = rr + 1;
                            } else {
                                break;
                            }
                        }
                        if sp_cells.len() >= 2 {
                            let sp_used =
                                sp_cells.iter().filter(|c| !c.empty && !c.occluded).count();
                            empty_res.safe_pocket_capacity = Some(sp_cells.len());
                            empty_res.safe_pocket_used = Some(sp_used);
                            grids.push(DetectedSlotGrid {
                                region: "safe_pocket".into(),
                                rows: sp_rows,
                                cols: sp_cols,
                                is_wide: false,
                                cells: sp_cells,
                            });
                        }
                    }
                }
            }
        }
    }

    // 3. Left-Panel Lattice (`stash`, `weapon_locker`, `field_container`, `shop`)
    if !bag_is_left {
        let has_right_bag = grids.iter().any(|g| g.region == "bag");
        let lx1 = ((w as f32 * 0.52) as i32).min(w as i32 - 4);
        let ly0 = (h as f32 * 0.11) as i32;
        let ly1 = (h as f32 * 0.93) as i32;

        if let Some(sq_grid) = detect_left_lattice(
            bgr, &gray, w, &maps, lx1, ly0, ly1, sw, sw, pitch, pitch, false, tip_rect, read_qty, has_right_bag,
        ) {
            if sq_grid.cols >= 8 {
                let used = sq_grid.cells.iter().filter(|c| !c.empty && !c.occluded).count();
                empty_res.stash_used = Some(used);
                grids.insert(0, sq_grid);
            } else {
                // Check if wide weapon locker exists before accepting a tiny 2-3 col false square match
                let wide_opt = detect_left_lattice(
                    bgr,
                    &gray,
                    w,
                    &maps,
                    lx1,
                    ly0,
                    ly1,
                    wide_w,
                    sw,
                    pitch * (vspec.wide_slot_multiplier.max(2) as i32),
                    pitch,
                    true,
                    tip_rect,
                    read_qty,
                    has_right_bag,
                );
                if let Some(wg) = wide_opt.filter(|g| g.cols >= 4 && g.cells.len() >= 8) {
                    let used = wg.cells.iter().filter(|c| !c.empty && !c.occluded).count();
                    empty_res.stash_used = Some(used);
                    grids.insert(0, wg);
                } else {
                    grids.insert(0, sq_grid);
                }
            }
        } else if let Some(wg) = detect_left_lattice(
            bgr,
            &gray,
            w,
            &maps,
            lx1,
            ly0,
            ly1,
            wide_w,
            sw,
            pitch * (vspec.wide_slot_multiplier.max(2) as i32),
            pitch,
            true,
            tip_rect,
            read_qty,
            has_right_bag,
        ) {
            if wg.cols >= 3 && wg.cells.len() >= 6 {
                let used = wg.cells.iter().filter(|c| !c.empty && !c.occluded).count();
                empty_res.stash_used = Some(used);
                grids.insert(0, wg);
            }
        }
    }

    empty_res.screen_type = if grids.iter().any(|g| g.region == "weapon_locker") {
        "weapon_locker".into()
    } else if grids.iter().any(|g| g.region == "stash") {
        "stash_split".into()
    } else if grids.iter().any(|g| g.region == "field_container") {
        "field_container".into()
    } else if grids.iter().any(|g| g.region == "bag") {
        "standalone_inventory".into()
    } else {
        "none".into()
    };
    empty_res.grids = grids;
    empty_res
}

#[allow(clippy::too_many_arguments)]
fn detect_left_lattice(
    bgr: &[u8],
    gray: &[u8],
    w: usize,
    maps: &BorderPrefixMaps,
    lx1: i32,
    ly0: i32,
    ly1: i32,
    cell_w: i32,
    cell_h: i32,
    pitch_x: i32,
    pitch_y: i32,
    is_wide: bool,
    tip_rect: Option<ScreenRect>,
    read_qty: bool,
    has_right_bag: bool,
) -> Option<DetectedSlotGrid> {
    let lx0 = 8i32;
    if lx1 - lx0 < cell_w * 2 || ly1 - ly0 < cell_h * 2 || pitch_x <= 10 || pitch_y <= 10 {
        return None;
    }

    let mut x_hist = vec![0u32; pitch_x as usize];
    let mut y_hist = vec![0u32; pitch_y as usize];
    for sy in (ly0..=(ly1 - cell_h)).step_by(2) {
        for sx in (lx0..=(lx1 - cell_w)).step_by(2) {
            if maps.cell_ok(sx, sy, cell_w, cell_h).0 {
                let xp = ((sx - lx0).rem_euclid(pitch_x)) as usize;
                let yp = ((sy - ly0).rem_euclid(pitch_y)) as usize;
                x_hist[xp] += 1;
                y_hist[yp] += 1;
            }
        }
    }

    let top_phases = |hist: &[u32], period: usize| -> Vec<i32> {
        let mut idxs: Vec<usize> = (0..hist.len()).filter(|&i| hist[i] > 0).collect();
        idxs.sort_by(|&a, &b| hist[b].cmp(&hist[a]));
        let mut picked: Vec<usize> = Vec::new();
        let min_sep = (period / 10).max(3);
        for idx in idxs {
            if picked
                .iter()
                .all(|&q| (idx + period - q) % period > min_sep && (q + period - idx) % period > min_sep)
            {
                picked.push(idx);
                if picked.len() >= 3 {
                    break;
                }
            }
        }
        picked.into_iter().map(|i| i as i32).collect()
    };

    let x_phases = top_phases(&x_hist, pitch_x as usize);
    let y_phases = top_phases(&y_hist, pitch_y as usize);

    let mut best_grid: Option<DetectedSlotGrid> = None;

    for xp in &x_phases {
        for yp in &y_phases {
            let mut valid: HashMap<(i32, i32), (i32, i32)> = HashMap::new();
            let max_c = (lx1 - (lx0 + *xp) - cell_w) / pitch_x + 1;
            let max_r = (ly1 - (ly0 + *yp) - cell_h) / pitch_y + 1;
            if max_c < 2 || max_r < 2 {
                continue;
            }
            for r in 0..max_r {
                let cy = ly0 + *yp + r * pitch_y;
                for c in 0..max_c {
                    let cx = lx0 + *xp + c * pitch_x;
                    if let Some((fx, fy, _)) = maps.cell_ok_near(cx, cy, cell_w, cell_h) {
                        valid.insert((r, c), (fx, fy));
                    }
                }
            }
            if valid.len() < 4 {
                continue;
            }

            // Connected lattice component bridging across up to 3 tooltip-occluded columns/rows
            // Use `BTreeSet` + sorted `comp` so component extraction & 16-cell origin sampling
            // are 100% deterministic across builds, OS processes, and `SipHash` seeds!
            let mut rem: std::collections::BTreeSet<(i32, i32)> = valid.keys().copied().collect();
            while let Some(seed) = rem.pop_first() {
                let mut comp = vec![seed];
                let mut stack = vec![seed];
                while let Some((r, c)) = stack.pop() {
                    for dr in -2..=2 {
                        for dc in -3..=3 {
                            if dr == 0 && dc == 0 {
                                continue;
                            }
                            let nxt = (r + dr, c + dc);
                            if rem.remove(&nxt) {
                                comp.push(nxt);
                                stack.push(nxt);
                            }
                        }
                    }
                }
                if comp.len() < 4 {
                    continue;
                }
                comp.sort_unstable();
                let min_r = comp.iter().map(|x| x.0).min().unwrap();
                let max_rc = comp.iter().map(|x| x.0).max().unwrap();
                let min_c = comp.iter().map(|x| x.1).min().unwrap();
                let max_cc = comp.iter().map(|x| x.1).max().unwrap();
                let n_rows = (max_rc - min_r + 1) as usize;
                let n_cols = (max_cc - min_c + 1) as usize;
                if n_cols < 2 || n_rows < 2 {
                    continue;
                }

                // Estimate lattice origin `(ox, oy)` from valid points, then snap `(ox, oy)` onto
                // the true undilated 1px border hairline peak (eliminates `dilate5` -2px leading-edge bias at QHD/4K!)
                let mut ox_list: Vec<i32> = comp
                    .iter()
                    .map(|&(r, c)| valid[&(r, c)].0 - (c - min_c) * pitch_x)
                    .collect();
                let mut oy_list: Vec<i32> = comp
                    .iter()
                    .map(|&(r, c)| valid[&(r, c)].1 - (r - min_r) * pitch_y)
                    .collect();
                ox_list.sort_unstable();
                oy_list.sort_unstable();
                let base_ox = ox_list[ox_list.len() / 2];
                let base_oy = oy_list[oy_list.len() / 2];

                let h_img = gray.len() / w.max(1);
                let inw_ref = ((cell_h as f32 * 0.05).round() as usize).clamp(2, 10);
                let sample_pts: Vec<(i32, i32)> = if comp.len() <= 16 {
                    comp.clone()
                } else {
                    (0..16)
                        .map(|i| comp[i * (comp.len() - 1) / 15])
                        .collect()
                };
                let mut ox = base_ox;
                let mut oy = base_oy;
                let mut best_raw_sc = f32::NEG_INFINITY;
                for dy in -3..=3 {
                    for dx in -3..=3 {
                        let mut acc = 0.0f32;
                        for &(r, c) in &sample_pts {
                            let sx = base_ox + dx + (c - min_c) * pitch_x;
                            let sy = base_oy + dy + (r - min_r) * pitch_y;
                            acc += raw_cell_border_contrast(gray, w, h_img, sx, sy, cell_w, cell_h, inw_ref);
                        }
                        if acc > best_raw_sc {
                            best_raw_sc = acc;
                            ox = base_ox + dx;
                            oy = base_oy + dy;
                        }
                    }
                }

                // Reject non-inventory bright backgrounds (e.g. open sepia parchment maps or daylight terrain):
                // real inventory/stash/container panels have dark UI gutters/inner margins (`median luma <= 88`).
                let mut frame_lumas: Vec<u8> = Vec::with_capacity(sample_pts.len() * 4);
                let in_m = inw_ref.clamp(2, 6) as i32;
                let gut_x = ((pitch_x - cell_w) / 2).max(1);
                let gut_y = ((pitch_y - cell_h) / 2).max(1);
                for &(r, c) in &sample_pts {
                    let sx = ox + (c - min_c) * pitch_x;
                    let sy = oy + (r - min_r) * pitch_y;
                    for &(px, py) in &[
                        (sx + in_m, sy + in_m),
                        (sx + cell_w - 1 - in_m, sy + in_m),
                        (sx - gut_x, sy + cell_h / 2),
                        (sx + cell_w / 2, sy - gut_y),
                    ] {
                        if px >= 0 && py >= 0 && (px as usize) < w && (py as usize) < h_img {
                            frame_lumas.push(gray[(py as usize) * w + (px as usize)]);
                        }
                    }
                }
                let mut med_bg_luma = 0u8;
                if !frame_lumas.is_empty() {
                    frame_lumas.sort_unstable();
                    med_bg_luma = frame_lumas[frame_lumas.len() / 2];
                    if med_bg_luma > 88 {
                        continue;
                    }
                }

                let region = if is_wide {
                    "weapon_locker"
                } else if n_cols >= 8 {
                    "stash"
                } else {
                    "field_container"
                };

                // Guard against QHD `dilate5` outdoor 3D texture false-positives (e.g. stone/wood 3x3 patterns
                // when NO right-side player bag landmark is open on screen):
                // Real standalone UI panels have dark gutters (`med_bg_luma <= 52`), sharp 1-2px hairline
                // contrast (`avg_raw_sc >= 10.0`), and strong border coverage (`sc >= 0.60`).
                if region == "field_container" && !has_right_bag {
                    let avg_raw_sc = best_raw_sc / (sample_pts.len().max(1) as f32);
                    let strong_hits = sample_pts
                        .iter()
                        .filter(|&&(r, c)| {
                            let sx = ox + (c - min_c) * pitch_x;
                            let sy = oy + (r - min_r) * pitch_y;
                            maps.cell_ok_near(sx, sy, cell_w, cell_h)
                                .is_some_and(|(_, _, sc)| sc >= 0.60)
                        })
                        .count();
                    if med_bg_luma > 52
                        || avg_raw_sc < 10.0
                        || strong_hits * 5 < sample_pts.len() * 3
                    {
                        continue;
                    }
                }

                // Row-wise and column-wise collinear ±1px hairline consensus snap:
                // Tracks fractional QHD/4K pitch rounding cleanly while ensuring every cell in row `rr`
                // shares the exact same `y` and every cell in col `cc` shares the exact same `x`
                // (eliminates single-cell artwork border pull such as col 4 drifting to x=721 on row 2).
                let mut row_y = Vec::with_capacity(n_rows);
                for rr in 0..n_rows {
                    let gr = min_r + rr as i32;
                    let def_y = oy + (rr as i32) * pitch_y;
                    let valid_cols: Vec<usize> = (0..n_cols)
                        .filter(|&cc| valid.contains_key(&(gr, min_c + cc as i32)))
                        .collect();
                    if valid_cols.is_empty() {
                        row_y.push(def_y);
                    } else {
                        let inv_n = 1.0 / (valid_cols.len() as f32);
                        let eval_dy = |ldy: i32| -> f32 {
                            valid_cols
                                .iter()
                                .map(|&cc| {
                                    let sx = ox + (cc as i32) * pitch_x;
                                    raw_cell_border_contrast(
                                        gray,
                                        w,
                                        h_img,
                                        sx,
                                        def_y + ldy,
                                        cell_w,
                                        cell_h,
                                        inw_ref,
                                    )
                                })
                                .sum::<f32>()
                                * inv_n
                        };
                        let mut best_y = def_y;
                        let mut best_sc = eval_dy(0);
                        for ldy in [-1, 1] {
                            let sc = eval_dy(ldy);
                            if sc > best_sc + 0.35 {
                                best_sc = sc;
                                best_y = def_y + ldy;
                            }
                        }
                        row_y.push(best_y);
                    }
                }

                let mut col_x = Vec::with_capacity(n_cols);
                for cc in 0..n_cols {
                    let gc = min_c + cc as i32;
                    let def_x = ox + (cc as i32) * pitch_x;
                    let valid_rows: Vec<usize> = (0..n_rows)
                        .filter(|&rr| valid.contains_key(&(min_r + rr as i32, gc)))
                        .collect();
                    if valid_rows.is_empty() {
                        col_x.push(def_x);
                    } else {
                        let inv_n = 1.0 / (valid_rows.len() as f32);
                        let eval_dx = |ldx: i32| -> f32 {
                            valid_rows
                                .iter()
                                .map(|&rr| {
                                    raw_cell_border_contrast(
                                        gray,
                                        w,
                                        h_img,
                                        def_x + ldx,
                                        row_y[rr],
                                        cell_w,
                                        cell_h,
                                        inw_ref,
                                    )
                                })
                                .sum::<f32>()
                                * inv_n
                        };
                        let mut best_x = def_x;
                        let mut best_sc = eval_dx(0);
                        for ldx in [-1, 1] {
                            let sc = eval_dx(ldx);
                            if sc > best_sc + 0.35 {
                                best_sc = sc;
                                best_x = def_x + ldx;
                            }
                        }
                        col_x.push(best_x);
                    }
                }

                let mut cells = Vec::with_capacity(n_rows * n_cols);
                for rr in 0..n_rows {
                    for cc in 0..n_cols {
                        let gr = min_r + rr as i32;
                        let gc = min_c + cc as i32;
                        let rc = ScreenRect {
                            x: col_x[cc],
                            y: row_y[rr],
                            w: cell_w,
                            h: cell_h,
                        };
                        let overlaps_tip = tip_rect.is_some_and(|tr| rect_overlap_frac(rc, tr) >= 0.08);
                        let is_valid_cell = valid.contains_key(&(gr, gc));
                        // Restore genuine interior `stash` cells where a bright white/gold icon touched 1-2 inner
                        // edges (`idn > 118`), preventing false `occluded: true` drops on unoccluded stash items!
                        let restored_bright_interior = !is_valid_cell
                            && !overlaps_tip
                            && region == "stash"
                            && (valid.contains_key(&(gr, gc - 1)) || valid.contains_key(&(gr, gc + 1)))
                            && (valid.contains_key(&(gr - 1, gc)) || valid.contains_key(&(gr + 1, gc)))
                            && (maps.border_sides_count(rc.x, rc.y, cell_w, cell_h) >= 2
                                || raw_cell_border_contrast(
                                    gray, w, h_img, rc.x, rc.y, cell_w, cell_h, inw_ref,
                                ) >= 3.5);
                        if overlaps_tip || (!is_valid_cell && !restored_bright_interior) {
                            cells.push(DetectedSlotCell {
                                rect: rc,
                                row: rr,
                                col: cc,
                                region: region.into(),
                                is_wide,
                                empty: false,
                                occluded: true,
                                qty: None,
                                marker: String::new(),
                            });
                        } else {
                            let (emp, qty, marker) =
                                inspect_cell_occupancy_and_qty(bgr, gray, w, rc, is_wide, read_qty);
                            cells.push(DetectedSlotCell {
                                rect: rc,
                                row: rr,
                                col: cc,
                                region: region.into(),
                                is_wide,
                                empty: emp,
                                occluded: false,
                                qty,
                                marker,
                            });
                        }
                    }
                }

                let vis_cnt = cells.iter().filter(|c| !c.occluded).count();
                if vis_cnt >= 4 && best_grid.as_ref().map_or(true, |bg| vis_cnt > bg.cells.len()) {
                    best_grid = Some(DetectedSlotGrid {
                        region: region.into(),
                        rows: n_rows,
                        cols: n_cols,
                        is_wide,
                        cells,
                    });
                }
            }
        }
    }

    best_grid
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_hover_slot_detects_80px_slot_inside_780px_roi_at_1920_viewport() {
        let rw = 780usize;
        let rh = 460usize;
        let mut bgr = vec![18u8; rw * rh * 3];

        // Paint an 80x80 highlighted slot at (120, 140) with bright 1px border (B=180, G=230, R=220)
        let sx = 120usize;
        let sy = 140usize;
        let sw = 80usize;
        for x in sx..(sx + sw) {
            for &y in &[sy, sy + sw - 1] {
                let o = (y * rw + x) * 3;
                bgr[o] = 180;
                bgr[o + 1] = 230;
                bgr[o + 2] = 220;
            }
        }
        for y in sy..(sy + sw) {
            for &x in &[sx, sx + sw - 1] {
                let o = (y * rw + x) * 3;
                bgr[o] = 180;
                bgr[o + 1] = 230;
                bgr[o + 2] = 220;
            }
        }

        // Paint an adjacent dark tooltip panel at (208, 136, 360x180) with top rule + bright title ink
        let px = 208usize;
        let py = 136usize;
        let pw = 360usize;
        let ph = 180usize;
        for y in (py + 1)..(py + ph) {
            for x in px..(px + pw) {
                let o = (y * rw + x) * 3;
                bgr[o] = 10;
                bgr[o + 1] = 10;
                bgr[o + 2] = 10;
            }
        }
        for x in px..(px + pw) {
            for &y in &[py, py + ph - 1] {
                let o = (y * rw + x) * 3;
                bgr[o] = 85;
                bgr[o + 1] = 85;
                bgr[o + 2] = 85;
            }
        }
        // Title ink around y = py + 54
        for y in (py + 48)..(py + 64) {
            for x in (px + 20)..(px + 140) {
                if (x + y) % 3 == 0 {
                    let o = (y * rw + x) * 3;
                    bgr[o] = 230;
                    bgr[o + 1] = 230;
                    bgr[o + 2] = 230;
                }
            }
        }

        let vspec = VisionSpec::default();
        let det = find_highlighted_slot_and_tooltip(
            &bgr,
            rw,
            rh,
            1920, // full FHD client width!
            1080,
            (sx + 40) as i32,
            (sy + 40) as i32,
            &vspec,
        )
        .expect("Should detect 80x80 highlighted slot inside 780x460 ROI when viewport_w=1920");

        assert!((det.slot_rect.w - 80).abs() <= 1);
        assert!((det.slot_rect.h - 80).abs() <= 1);
        assert!((det.slot_rect.x - sx as i32).abs() <= 1);
        assert!((det.slot_rect.y - sy as i32).abs() <= 1);
        // Title crop must cover the title line at py + 48..64
        assert!(det.title_crop.y <= (py + 48) as i32);
        assert!(det.title_crop.y + det.title_crop.h >= (py + 64) as i32);
    }

    #[test]
    fn test_hover_slot_and_tooltip_at_qhd_ultrawide_and_4k() {
        let vspec = VisionSpec::default();
        assert!((compute_ui_scale(2560, 1440, &vspec) - 4.0 / 3.0).abs() < 0.005);
        assert!((compute_ui_scale(3440, 1440, &vspec) - 4.0 / 3.0).abs() < 0.005);
        assert!((compute_ui_scale(2560, 1080, &vspec) - 1.0).abs() < 0.005);
        assert!((compute_ui_scale(3840, 2160, &vspec) - 2.0).abs() < 0.005);

        for (vw, vh, sw, bthick, pw) in [
            (2560i32, 1440i32, 105usize, 2usize, 500usize),
            (3440i32, 1440i32, 107usize, 2usize, 510usize),
            (3840i32, 2160i32, 160usize, 2usize, 740usize),
        ] {
            let sc = compute_ui_scale(vw, vh, &vspec);
            let rw = ((1100.0 * sc).round() as usize).min(2400);
            let rh = ((700.0 * sc).round() as usize).min(1500);
            let mut bgr = vec![18u8; rw * rh * 3];
            let sx = (120.0 * sc).round() as usize;
            let sy = (140.0 * sc).round() as usize;
            for t in 0..bthick {
                for x in sx..(sx + sw) {
                    for &y in &[sy + t, sy + sw - 1 - t] {
                        let o = (y * rw + x) * 3;
                        bgr[o] = 180;
                        bgr[o + 1] = 232;
                        bgr[o + 2] = 222;
                    }
                }
                for y in sy..(sy + sw) {
                    for &x in &[sx + t, sx + sw - 1 - t] {
                        let o = (y * rw + x) * 3;
                        bgr[o] = 180;
                        bgr[o + 1] = 232;
                        bgr[o + 2] = 222;
                    }
                }
            }
            let px = sx + sw + ((8.0 * sc).round() as usize);
            let py = sy.saturating_sub(4);
            let ph = (200.0 * sc).round() as usize;
            for y in (py + 1)..(py + ph) {
                for x in px..(px + pw) {
                    let o = (y * rw + x) * 3;
                    bgr[o] = 10;
                    bgr[o + 1] = 10;
                    bgr[o + 2] = 10;
                }
            }
            for x in px..(px + pw) {
                for &y in &[py, py + ph - 1] {
                    let o = (y * rw + x) * 3;
                    bgr[o] = 88;
                    bgr[o + 1] = 88;
                    bgr[o + 2] = 88;
                }
            }
            let ink_y0 = py + ((48.0 * sc).round() as usize);
            let ink_y1 = py + ((64.0 * sc).round() as usize);
            for y in ink_y0..ink_y1 {
                for x in (px + 20)..(px + 200) {
                    if (x + y) % 3 == 0 {
                        let o = (y * rw + x) * 3;
                        bgr[o] = 235;
                        bgr[o + 1] = 235;
                        bgr[o + 2] = 235;
                    }
                }
            }
            let det = find_highlighted_slot_and_tooltip(
                &bgr,
                rw,
                rh,
                vw,
                vh,
                (sx + sw / 2) as i32,
                (sy + sw / 2) as i32,
                &vspec,
            )
            .unwrap_or_else(|| panic!("Must detect slot+tooltip at {vw}x{vh} (sw={sw})"));
            assert!((det.slot_rect.w - sw as i32).abs() <= 2);
            assert!(det.title_crop.y <= ink_y0 as i32);
            assert!(det.title_crop.y + det.title_crop.h >= ink_y1 as i32);
        }
    }

    #[test]
    fn test_detect_inventory_grids_separates_safe_pocket_from_bag() {
        let w = 1920usize;
        let h = 1080usize;
        let mut bgr = vec![14u8; w * h * 3];
        let vspec = VisionSpec::default();

        // Paint standard bag landmark directly from `synthesize_landmark_template` at (1000, 480)
        let lm_x = 1000usize;
        let lm_y = 480usize;
        let (tmpl, sz) = synthesize_landmark_template(&vspec.landmark, vspec.landmark.base_size as usize);
        let t_min = tmpl.iter().copied().fold(f32::INFINITY, f32::min);
        let t_max = tmpl.iter().copied().fold(f32::NEG_INFINITY, f32::max);
        let t_span = (t_max - t_min).max(1e-5);
        for ty in 0..sz {
            for tx in 0..sz {
                let norm = (tmpl[ty * sz + tx] - t_min) / t_span;
                let v = (24.0 + norm * 206.0).round().clamp(0.0, 255.0) as u8;
                let o = ((lm_y + ty) * w + (lm_x + tx)) * 3;
                bgr[o] = v;
                bgr[o + 1] = v;
                bgr[o + 2] = v;
            }
        }

        let draw_slot = |buf: &mut [u8], sx: usize, sy: usize, sw: usize, fill_icon: bool| {
            for x in sx..(sx + sw) {
                for &y in &[sy, sy + sw - 1] {
                    let o = (y * w + x) * 3;
                    buf[o] = 110;
                    buf[o + 1] = 128;
                    buf[o + 2] = 115;
                }
            }
            for y in sy..(sy + sw) {
                for &x in &[sx, sx + sw - 1] {
                    let o = (y * w + x) * 3;
                    buf[o] = 110;
                    buf[o + 1] = 128;
                    buf[o + 2] = 115;
                }
            }
            if fill_icon {
                for y in (sy + 20)..(sy + sw - 20) {
                    for x in (sx + 20)..(sx + sw - 20) {
                        let o = (y * w + x) * 3;
                        buf[o] = 40;
                        buf[o + 1] = 175;
                        buf[o + 2] = 220;
                    }
                }
            }
        };

        // Bag grid: 6 cols x 2 rows starting at (1011, 520), pitch=84, sw=80
        let bx0 = lm_x + sz / 2;
        let by0 = lm_y + sz / 2 + 29;
        for r in 0..2usize {
            for c in 0..6usize {
                draw_slot(&mut bgr, bx0 + c * 84, by0 + r * 84, 80, r == 0 && c < 2);
            }
        }
        // Safe-pocket lockbox row separated below bag by 112px: 3 cols x 1 row (1 occupied)
        let sp_y = by0 + 2 * 84 + 112;
        for c in 0..3usize {
            draw_slot(&mut bgr, bx0 + c * 84, sp_y, 80, c == 0);
        }

        let scan = detect_inventory_grids(&bgr, w, h, &vspec, false);
        assert_eq!(scan.bag_capacity, Some(12));
        assert_eq!(scan.bag_used, Some(2));
        assert_eq!(scan.safe_pocket_capacity, Some(3));
        assert_eq!(scan.safe_pocket_used, Some(1));
        assert!(scan.grids.iter().any(|g| g.region == "bag"));
        assert!(scan.grids.iter().any(|g| g.region == "safe_pocket"));
    }

    #[test]
    fn test_detect_inventory_grids_at_qhd_2560x1440() {
        let w = 2560usize;
        let h = 1440usize;
        let mut bgr = vec![14u8; w * h * 3];
        let vspec = VisionSpec::default();
        let sc = compute_ui_scale(w as i32, h as i32, &vspec);
        let sw = (vspec.reference_slot_size as f32 * sc).round() as usize; // 107
        let pitch = (vspec.reference_pitch as f32 * sc).round() as usize; // 112

        let lm_x = (1000.0 * sc).round() as usize;
        let lm_y = (480.0 * sc).round() as usize;
        let tw = ((vspec.landmark.base_size as f32) * sc).round() as usize;
        let (tmpl, sz) = synthesize_landmark_template(&vspec.landmark, tw);
        let t_min = tmpl.iter().copied().fold(f32::INFINITY, f32::min);
        let t_max = tmpl.iter().copied().fold(f32::NEG_INFINITY, f32::max);
        let t_span = (t_max - t_min).max(1e-5);
        for ty in 0..sz {
            for tx in 0..sz {
                let norm = (tmpl[ty * sz + tx] - t_min) / t_span;
                let v = (24.0 + norm * 206.0).round().clamp(0.0, 255.0) as u8;
                let o = ((lm_y + ty) * w + (lm_x + tx)) * 3;
                bgr[o] = v;
                bgr[o + 1] = v;
                bgr[o + 2] = v;
            }
        }

        let draw_qhd_slot = |buf: &mut [u8], sx: usize, sy: usize, s: usize, fill_icon: bool| {
            for t in 0..2usize {
                for x in sx..(sx + s) {
                    for &y in &[sy + t, sy + s - 1 - t] {
                        let o = (y * w + x) * 3;
                        buf[o] = 110;
                        buf[o + 1] = 128;
                        buf[o + 2] = 115;
                    }
                }
                for y in sy..(sy + s) {
                    for &x in &[sx + t, sx + s - 1 - t] {
                        let o = (y * w + x) * 3;
                        buf[o] = 110;
                        buf[o + 1] = 128;
                        buf[o + 2] = 115;
                    }
                }
            }
            if fill_icon {
                for y in (sy + 26)..(sy + s - 26) {
                    for x in (sx + 26)..(sx + s - 26) {
                        let o = (y * w + x) * 3;
                        buf[o] = 40;
                        buf[o + 1] = 175;
                        buf[o + 2] = 220;
                    }
                }
            }
        };

        let bx0 = lm_x + sz / 2;
        let by0 = lm_y + sz / 2 + ((29.0 * sc).round() as usize);
        for r in 0..2usize {
            for c in 0..6usize {
                draw_qhd_slot(&mut bgr, bx0 + c * pitch, by0 + r * pitch, sw, r == 0 && c < 3);
            }
        }
        let sp_y = by0 + 2 * pitch + ((112.0 * sc).round() as usize);
        for c in 0..3usize {
            draw_qhd_slot(&mut bgr, bx0 + c * pitch, sp_y, sw, c == 0);
        }

        let scan = detect_inventory_grids(&bgr, w, h, &vspec, false);
        assert_eq!(scan.bag_capacity, Some(12), "QHD bag must detect all 12 slots");
        assert_eq!(scan.bag_used, Some(3), "QHD bag must count 3 occupied slots");
        assert_eq!(scan.safe_pocket_capacity, Some(3), "QHD safe_pocket must detect 3 slots");
        assert_eq!(scan.safe_pocket_used, Some(1));
    }

    #[test]
    fn qhd_1440p_fractional_1px_hairline_stash_lattice_no_flicker() {
        let w = 2560usize;
        let h = 1440usize;
        let vspec = VisionSpec::default();
        let sc = compute_ui_scale(w as i32, h as i32, &vspec);
        let pitch = (vspec.reference_pitch as f32 * sc).round() as usize; // 112
        let mut bgr = vec![14u8; w * h * 3];

        // Draw a 10x5 left stash with realistic 1px thin hairlines AND alternating 105px/106px
        // fractional QHD slot widths/heights (`80 * 1.333 = 106.67` minus 1px inner inset).
        let x0 = 64usize;
        let y0 = 216usize;
        for r in 0..5usize {
            for c in 0..10usize {
                let sx = x0 + c * pitch;
                let sy = y0 + r * pitch;
                let cw = if (r + c) % 2 == 0 { 105usize } else { 106usize };
                let ch = if c % 3 == 0 { 105usize } else { 106usize };
                for x in sx..(sx + cw) {
                    for &y in &[sy, sy + ch - 1] {
                        let o = (y * w + x) * 3;
                        bgr[o] = 74;
                        bgr[o + 1] = 88;
                        bgr[o + 2] = 78;
                    }
                }
                for y in sy..(sy + ch) {
                    for &x in &[sx, sx + cw - 1] {
                        let o = (y * w + x) * 3;
                        bgr[o] = 74;
                        bgr[o + 1] = 88;
                        bgr[o + 2] = 78;
                    }
                }
                if r == 0 && c < 4 {
                    for y in (sy + 26)..(sy + ch - 26) {
                        for x in (sx + 26)..(sx + cw - 26) {
                            let o = (y * w + x) * 3;
                            bgr[o] = 60;
                            bgr[o + 1] = 190;
                            bgr[o + 2] = 210;
                        }
                    }
                }
            }
        }
        let scan = detect_inventory_grids(&bgr, w, h, &vspec, false);
        assert_eq!(scan.screen_type, "stash_split");
        let stash = scan.grids.iter().find(|g| g.region == "stash").expect("QHD stash grid");
        assert_eq!(stash.cols, 10, "all 10 fractional QHD columns must be detected");
        assert_eq!(stash.rows, 5, "all 5 fractional QHD rows must be detected");
        assert_eq!(scan.stash_used, Some(4));
    }

    #[test]
    fn bright_parchment_map_never_false_triggers_stash_lattice() {
        let vspec = VisionSpec::default();
        for &(w, h) in &[(1920usize, 1080usize), (2560usize, 1440usize)] {
            let mut bgr = vec![0u8; w * h * 3];
            // Warm sepia map paper (`luma ~ 145..170`) with dark map hatching / road lines
            for y in 0..h {
                for x in 0..w {
                    let o = (y * w + x) * 3;
                    let road = (x % 112 == 0) || (y % 112 == 0);
                    if road {
                        bgr[o] = 95;
                        bgr[o + 1] = 104;
                        bgr[o + 2] = 112;
                    } else {
                        bgr[o] = 148;
                        bgr[o + 1] = 162;
                        bgr[o + 2] = 170;
                    }
                }
            }
            let scan = detect_inventory_grids(&bgr, w, h, &vspec, false);
            assert_eq!(
                scan.screen_type, "none",
                "Sepia parchment map at {w}x{h} must never be misclassified as stash_split"
            );
            assert!(scan.grids.is_empty());
        }
    }

    #[test]
    fn qhd_2560x1440_wide_weapon_locker_snaps_to_true_hairline() {
        let fw = 1920usize;
        let fh = 1080usize;
        let vspec = VisionSpec::default();
        let mut fhd = vec![16u8; fw * fh * 3];

        // 5x4 wide weapon locker at FHD (`x0=50, y0=206, cell=164x80, pitch=168x84`)
        for r in 0..4usize {
            for c in 0..5usize {
                let sx = 50 + c * 168;
                let sy = 206 + r * 84;
                for x in sx..(sx + 164) {
                    for &y in &[sy, sy + 79] {
                        let o = (y * fw + x) * 3;
                        fhd[o] = 72;
                        fhd[o + 1] = 86;
                        fhd[o + 2] = 78;
                    }
                }
                for y in sy..(sy + 80) {
                    for &x in &[sx, sx + 163] {
                        let o = (y * fw + x) * 3;
                        fhd[o] = 72;
                        fhd[o + 1] = 86;
                        fhd[o + 2] = 78;
                    }
                }
                // Distinct diagonal weapon silhouette inside cell
                for k in 14..66usize {
                    let wy = sy + k;
                    let wx = sx + 22 + k * 2;
                    for dy in 0..3 {
                        for dx in 0..4 {
                            let o = ((wy + dy) * fw + (wx + dx)) * 3;
                            fhd[o] = 90 + (c as u8) * 20;
                            fhd[o + 1] = 155 + (r as u8) * 18;
                            fhd[o + 2] = 205;
                        }
                    }
                }
            }
        }

        let qhd = crate::ops::resize_bgr_area(&fhd, fw, fh, 2560, 1440);
        let scan_qhd = detect_inventory_grids(&qhd, 2560, 1440, &vspec, false);
        assert_eq!(scan_qhd.screen_type, "weapon_locker");
        let wg = scan_qhd
            .grids
            .iter()
            .find(|g| g.region == "weapon_locker")
            .expect("QHD weapon_locker grid");
        assert_eq!((wg.cols, wg.rows), (5, 4));
        let row0_y = wg.cells[0].rect.y;
        // True scaled y0 is `206 * 1440 / 1080 = 274.67` -> MUST snap to 274..=275 (not 272!)
        assert!(
            (274..=276).contains(&row0_y),
            "Expected QHD wide row0 y in 274..=276, got {row0_y}"
        );
        // Collinear row/col invariant: every cell in row `r` shares identical `y` and col `c` shares identical `x`!
        for r in 0..wg.rows {
            let y_ref = wg.cells[r * wg.cols].rect.y;
            for c in 0..wg.cols {
                assert_eq!(wg.cells[r * wg.cols + c].rect.y, y_ref, "Row {r} Y must be collinear");
            }
        }
        for c in 0..wg.cols {
            let x_ref = wg.cells[c].rect.x;
            for r in 0..wg.rows {
                assert_eq!(wg.cells[r * wg.cols + c].rect.x, x_ref, "Col {c} X must be collinear");
            }
        }
    }

    #[test]
    fn stash_interior_bright_icon_cell_is_restored_and_not_occluded() {
        let w = 1920usize;
        let h = 1080usize;
        let vspec = VisionSpec::default();
        let mut bgr = vec![16u8; w * h * 3];
        let x0 = 52usize;
        let y0 = 180usize;
        let pitch = 84usize;
        let sw = 80usize;

        for r in 0..4usize {
            for c in 0..10usize {
                let sx = x0 + c * pitch;
                let sy = y0 + r * pitch;
                for x in sx..(sx + sw) {
                    for &y in &[sy, sy + sw - 1] {
                        let o = (y * w + x) * 3;
                        bgr[o] = 80;
                        bgr[o + 1] = 92;
                        bgr[o + 2] = 84;
                    }
                }
                for y in sy..(sy + sw) {
                    for &x in &[sx, sx + sw - 1] {
                        let o = (y * w + x) * 3;
                        bgr[o] = 80;
                        bgr[o + 1] = 92;
                        bgr[o + 2] = 84;
                    }
                }
                // Cell (1, 4): bright white/gold item fills up to 2px inside top & left borders (`idn > 118`),
                // which previously caused `cell_ok` to fail and falsely mark the cell `occluded: true`!
                if r == 1 && c == 4 {
                    for y in (sy + 1)..(sy + sw - 12) {
                        for x in (sx + 1)..(sx + sw - 12) {
                            let o = (y * w + x) * 3;
                            bgr[o] = 195;
                            bgr[o + 1] = 215;
                            bgr[o + 2] = 230;
                        }
                    }
                } else {
                    for y in (sy + 20)..(sy + sw - 20) {
                        for x in (sx + 20)..(sx + sw - 20) {
                            let o = (y * w + x) * 3;
                            bgr[o] = 55;
                            bgr[o + 1] = 165;
                            bgr[o + 2] = 205;
                        }
                    }
                }
            }
        }

        let scan = detect_inventory_grids(&bgr, w, h, &vspec, false);
        assert_eq!(scan.screen_type, "stash_split");
        let stash = scan.grids.iter().find(|g| g.region == "stash").unwrap();
        let target = stash
            .cells
            .iter()
            .find(|c| c.row == 1 && c.col == 4)
            .expect("cell (1,4)");
        assert!(
            !target.occluded && !target.empty,
            "Bright-icon interior stash cell must not be marked occluded"
        );
        assert_eq!(scan.stash_used, Some(40));
    }

    #[test]
    fn qhd_outdoor_3x3_texture_without_bag_never_false_triggers_field_container() {
        let w = 2560usize;
        let h = 1440usize;
        let vspec = VisionSpec::default();
        // Dusk outdoor stone/timber background (`luma ~ 64`, no player bag landmark on right)
        let mut bgr = vec![64u8; w * h * 3];
        let pitch = 112usize;
        let sw = 107usize;
        let x0 = 180usize;
        let y0 = 320usize;
        for r in 0..3usize {
            for c in 0..3usize {
                let sx = x0 + c * pitch;
                let sy = y0 + r * pitch;
                for x in sx..(sx + sw) {
                    for &y in &[sy, sy + sw - 1] {
                        if x % 2 == 0 {
                            let o = (y * w + x) * 3;
                            bgr[o] = 78;
                            bgr[o + 1] = 80;
                            bgr[o + 2] = 82;
                        }
                    }
                }
                for y in sy..(sy + sw) {
                    for &x in &[sx, sx + sw - 1] {
                        if y % 2 == 0 {
                            let o = (y * w + x) * 3;
                            bgr[o] = 78;
                            bgr[o + 1] = 80;
                            bgr[o + 2] = 82;
                        }
                    }
                }
            }
        }
        let scan = detect_inventory_grids(&bgr, w, h, &vspec, false);
        assert_eq!(
            scan.screen_type, "none",
            "Outdoor QHD 3x3 texture without bag landmark must not false-trigger field_container"
        );
        assert!(scan.grids.is_empty());
    }

    #[test]
    fn env_diag_qhd_samples_replay_if_set() {
        let Ok(samples_dir) = std::env::var("PA_DIAG_SAMPLES_DIR") else {
            return;
        };
        let Ok(templates_path) = std::env::var("PA_DIAG_TEMPLATES_JSON") else {
            return;
        };
        let vspec = VisionSpec::default();
        let raw_json = std::fs::read_to_string(&templates_path).expect("read templates");
        let val: serde_json::Value = serde_json::from_str(&raw_json).expect("parse templates");
        let sq_s = serde_json::to_string(&val["square_templates"]).unwrap();
        let wd_s = serde_json::to_string(&val["wide_templates"]).unwrap();
        let ti_s = serde_json::to_string(&val["tooltip_75b"]).unwrap();
        let lib = crate::matcher::NativeIconLibrary::from_spec_and_all_blobs(&vspec, &sq_s, &wd_s, &ti_s, "{}");

        let mut dirs: Vec<std::path::PathBuf> = std::fs::read_dir(&samples_dir)
            .unwrap()
            .flatten()
            .map(|e| e.path())
            .filter(|p| p.is_dir())
            .collect();
        dirs.sort();
        let mut frames = Vec::new();
        for d in dirs {
            for fnm in ["frame.png", "frame.jpg"] {
                let fp = d.join(fnm);
                if fp.is_file() {
                    frames.push(fp);
                }
            }
        }
        for &idx in &[19usize, 27, 63, 65, 70] {
            if idx >= frames.len() {
                continue;
            }
            let (bgr1080, fw, fh) = crate::ocr::decode_image_file_bgr(&frames[idx]).unwrap();
            for &(tw, th) in &[(1920usize, 1080usize), (2560usize, 1440usize)] {
                let img = if fw == tw && fh == th {
                    bgr1080.clone()
                } else {
                    crate::ops::resize_bgr_area(&bgr1080, fw, fh, tw, th)
                };
                let g = detect_inventory_grids(&img, tw, th, &vspec, true);
                let mut occ_n = 0usize;
                let mut ok_n = 0usize;
                for gr in &g.grids {
                    for cell in &gr.cells {
                        if cell.empty || cell.occluded {
                            continue;
                        }
                        occ_n += 1;
                        let x0 = cell.rect.x as usize;
                        let y0 = cell.rect.y as usize;
                        let cw = cell.rect.w as usize;
                        let ch = cell.rect.h as usize;
                        let mut patch = vec![0u8; cw * ch * 3];
                        for r in 0..ch {
                            let so = ((y0 + r) * tw + x0) * 3;
                            patch[r * cw * 3..(r + 1) * cw * 3].copy_from_slice(&img[so..so + cw * 3]);
                        }
                        if let Some(m) = lib.match_patch(&patch, cw, ch) {
                            if !m.ambiguous_scroll && !m.uncertain && m.score >= 0.785 {
                                ok_n += 1;
                            }
                        }
                    }
                }
                let r0 = g.grids.first().and_then(|gr| gr.cells.first()).map(|c| c.rect.y).unwrap_or(-1);
                println!("DIAG_SAMPLE idx={idx} res={tw}x{th} screen={} occ={occ_n} ok={ok_n} r0_y={r0}", g.screen_type);
            }
        }
    }

    #[test]
    fn test_read_slot_quantity_with_uncertainty_distinguishes_single_vs_unreadable_badge() {
        let sw = 80usize;
        let sh = 80usize;
        // 1) Clean 1x item slot (bright icon in center, dark clean bottom-right corner) -> confirmed `1`, `uncertain == false`
        let mut single_bgr = vec![24u8; sw * sh * 3];
        for y in 20..52 {
            for x in 20..52 {
                let o = (y * sw + x) * 3;
                single_bgr[o] = 70;
                single_bgr[o + 1] = 150;
                single_bgr[o + 2] = 190;
            }
        }
        let (q1, unc1, note1) = read_slot_quantity_with_uncertainty(&single_bgr, sw, sh, 10);
        assert_eq!(q1, Some(1));
        assert!(!unc1, "Clean 1x slot without bottom-right digit strokes must not be uncertain ({note1})");

        // 2) Stackable slot (`max_stack = 10`) with a garbled/blurred white digit badge + dark outline in bottom-right
        //    that fails digit template threshold -> MUST return `(None, true, "qty_uncertain")` instead of fake `Some(1)`!
        let mut garbled_bgr = single_bgr.clone();
        // Dark outline halo around bottom-right badge
        for y in 58..76 {
            for x in 52..76 {
                let o = (y * sw + x) * 3;
                garbled_bgr[o] = 8;
                garbled_bgr[o + 1] = 8;
                garbled_bgr[o + 2] = 8;
            }
        }
        // Unreadable blurred white smudge (`>= 12` bright neutral pixels, non-digit geometry)
        for (dx, dy) in [
            (56, 62), (57, 62), (58, 63), (61, 63), (62, 64), (65, 65),
            (57, 68), (60, 68), (63, 68), (66, 68), (59, 71), (64, 71), (67, 70), (68, 64),
        ] {
            let o = (dy * sw + dx) * 3;
            garbled_bgr[o] = 236;
            garbled_bgr[o + 1] = 238;
            garbled_bgr[o + 2] = 240;
        }
        let (qg, uncg, noteg) = read_slot_quantity_with_uncertainty(&garbled_bgr, sw, sh, 10);
        assert_eq!(qg, None);
        assert!(uncg, "Garbled bottom-right stack badge on stackable item must flag qty_uncertain, got {noteg}");

        // 3) Non-stackable equipment (`max_stack = 1`) -> always confirmed `1`, never `qty_uncertain`
        let (q_eq, unc_eq, _) = read_slot_quantity_with_uncertainty(&garbled_bgr, sw, sh, 1);
        assert_eq!(q_eq, Some(1));
        assert!(!unc_eq);
    }
}
