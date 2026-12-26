use std::time::Instant;

use pa_compositor::canvas::{NativeCanvas, Rgba};
use pa_db::game_pack::VisionSpec;
use pa_vision::{parchment_roi_warmth_ratio, CompassPanoramaDetector, NativeIconLibrary};
use serde_json::json;

const CARDINALS_KO: [&str; 8] = ["북", "북동", "동", "남동", "남", "남서", "서", "북서"];

fn ang_diff_deg(a: f32, b: f32) -> f32 {
    let mut d = (a - b) % 360.0;
    if d > 180.0 {
        d -= 360.0;
    } else if d < -180.0 {
        d += 360.0;
    }
    d.abs()
}

fn synth_compass_strip_bgr(heading_deg: f32, sw: usize, sh: usize) -> Vec<u8> {
    // 1080p top strip (`sw = 845, sh = 95, strip_y_offset = 8`, baseline around r = 68)
    let mut cv = NativeCanvas::new(sw as i32, sh as i32);
    // Dark forest sky backdrop
    for y in 0..sh {
        for x in 0..sw {
            let off = (y * sw + x) * 4;
            cv.bgra[off] = 34;
            cv.bgra[off + 1] = 38;
            cv.bgra[off + 2] = 36;
            cv.bgra[off + 3] = 255;
        }
    }
    let baseline_r = 68i32;
    // Silver horizontal compass baseline
    cv.fill_rect(
        60,
        baseline_r,
        (sw as i32) - 120,
        1,
        Rgba::new(205, 210, 214, 255),
    );

    // 1.0x 1080p scale: 45 deg = 124.72 px (`2.77155 px/deg`)
    let px_per_deg = 124.72f32 / 45.0f32;
    let center_x = (sw as f32) * 0.5;
    for (k, lbl) in CARDINALS_KO.iter().enumerate() {
        let card_deg = (k as f32) * 45.0;
        let mut rel = (card_deg - heading_deg) % 360.0;
        if rel > 180.0 {
            rel -= 360.0;
        } else if rel < -180.0 {
            rel += 360.0;
        }
        let cx = center_x + rel * px_per_deg;
        if cx > 28.0 && cx < (sw as f32) - 28.0 {
            let font_px = if lbl.chars().count() == 1 { 26 } else { 22 };
            let (tw, th) = NativeCanvas::measure_text(lbl, font_px, true);
            let tx = (cx.round() as i32) - tw / 2;
            let ty = baseline_r - 19 - th / 2;
            cv.draw_text(tx, ty, lbl, font_px, true, Rgba::new(238, 242, 245, 255));
        }
    }

    let mut bgr = vec![0u8; sw * sh * 3];
    for i in 0..(sw * sh) {
        bgr[i * 3] = cv.bgra[i * 4];
        bgr[i * 3 + 1] = cv.bgra[i * 4 + 1];
        bgr[i * 3 + 2] = cv.bgra[i * 4 + 2];
    }
    bgr
}

#[test]
fn compass_detector_288_angle_accuracy_and_speed() {
    let det = CompassPanoramaDetector::new();
    let (sw, sh) = (845usize, 95usize);
    let strips: Vec<(f32, Vec<u8>)> = (0..288)
        .map(|i| {
            let deg = (i as f32) * 1.25;
            (deg, synth_compass_strip_bgr(deg, sw, sh))
        })
        .collect();

    let mut detected = 0usize;
    let mut max_err = 0.0f32;
    for (exp_deg, bgr) in &strips {
        let rd = det
            .detect_heading(bgr, sw, sh, 1920, 1080, 8, None)
            .unwrap_or_else(|| panic!("failed to detect synthetic strip at {exp_deg}°"));
        let err = ang_diff_deg(rd.heading_deg, *exp_deg);
        if err > max_err {
            max_err = err;
        }
        assert!(
            err <= 2.5,
            "compass angle error too high at {exp_deg}°: got {:.2}° (err={err:.2}°)",
            rd.heading_deg
        );
        detected += 1;
    }
    assert_eq!(detected, 288);

    // Measure median single-strip detection time across 288 strips
    let mut times_us = Vec::with_capacity(288);
    let mut prev: Option<f32> = None;
    for (_, bgr) in &strips {
        let t0 = Instant::now();
        let rd = det.detect_heading(bgr, sw, sh, 1920, 1080, 8, prev);
        times_us.push(t0.elapsed().as_secs_f64() * 1_000_000.0);
        prev = rd.map(|r| r.heading_deg);
    }
    times_us.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let p50_ms = times_us[times_us.len() / 2] / 1000.0;
    let p95_ms = times_us[(times_us.len() * 95) / 100] / 1000.0;
    println!(
        "[BENCH v4.3.0] CompassPanoramaDetector 288 strips: 288/288 matched (max_err={max_err:.2}°), p50={p50_ms:.3}ms p95={p95_ms:.3}ms"
    );
}

#[test]
fn closed_map_parchment_indicator_roi_fast_reject() {
    let (rw, rh) = (320usize, 180usize);
    // Dark field gameplay ROI (cool foliage/stone BGR)
    let mut dark_roi = vec![0u8; rw * rh * 3];
    for i in 0..(rw * rh) {
        dark_roi[i * 3] = 42;
        dark_roi[i * 3 + 1] = 48;
        dark_roi[i * 3 + 2] = 44;
    }
    let t0 = Instant::now();
    let ratio_closed = parchment_roi_warmth_ratio(&dark_roi, rw, rh);
    let closed_us = t0.elapsed().as_secs_f64() * 1_000_000.0;
    assert!(ratio_closed < 0.05, "dark field ROI must reject map open");

    // 4.3.1 audit counterexample (#11): uniform neutral grays 101/102/128/245 MUST return 0.00!
    for gray_v in [101u8, 102u8, 128u8, 245u8] {
        let gray_roi = vec![gray_v; rw * rh * 3];
        let g_ratio = parchment_roi_warmth_ratio(&gray_roi, rw, rh);
        assert_eq!(
            g_ratio, 0.0,
            "neutral gray {gray_v} must not trigger parchment warmth (got {g_ratio})"
        );
    }

    // Warm parchment map ROI (desaturated sepia paper BGR: B=126, G=148, R=164 -> |R-B|=38 <= 62)
    let mut warm_roi = vec![0u8; rw * rh * 3];
    for i in 0..(rw * rh) {
        warm_roi[i * 3] = 126;
        warm_roi[i * 3 + 1] = 148;
        warm_roi[i * 3 + 2] = 164;
    }
    let ratio_open = parchment_roi_warmth_ratio(&warm_roi, rw, rh);
    assert!(
        ratio_open > 0.80,
        "warm parchment ROI must trigger full map confirmation"
    );
    println!(
        "[BENCH v4.3.0] parchment_roi_warmth_ratio(320x180, 0.17MB vs 6.22MB): {closed_us:.2}us (closed={ratio_closed:.3}, open={ratio_open:.3})"
    );
}

fn draw_procedural_icon_80(seed: usize, hue_shift: [i32; 3]) -> Vec<u8> {
    let mut bgr = vec![30u8; 80 * 80 * 3];
    let base_b = (65 + ((seed * 37) % 140)) as i32 + hue_shift[0];
    let base_g = (60 + ((seed * 73) % 145)) as i32 + hue_shift[1];
    let base_r = (70 + ((seed * 113) % 135)) as i32 + hue_shift[2];
    let col = [
        base_b.clamp(15, 248) as u8,
        base_g.clamp(15, 248) as u8,
        base_r.clamp(15, 248) as u8,
    ];
    let acc = [
        (base_b + 36).clamp(20, 252) as u8,
        (base_g - 24).clamp(20, 252) as u8,
        (base_r + 28).clamp(20, 252) as u8,
    ];

    let cx = 24 + ((seed * 7) % 32) as i32;
    let cy = 24 + ((seed * 11) % 30) as i32;
    let rx = 10 + ((seed * 5) % 9) as i32;
    let ry = 9 + ((seed * 13) % 10) as i32;
    let angle = ((seed * 29) % 180) as f32 * std::f32::consts::PI / 180.0;
    let (sa, ca) = angle.sin_cos();

    let bar_x0 = 18 + ((seed * 17) % 28) as i32;
    let bar_y0 = 18 + ((seed * 19) % 28) as i32;
    let bar_w = 8 + ((seed * 3) % 14) as i32;
    let bar_h = 20 + ((seed * 23) % 16) as i32;

    for y in 10..70i32 {
        for x in 10..70i32 {
            let dx = (x - cx) as f32;
            let dy = (y - cy) as f32;
            let ux = dx * ca + dy * sa;
            let uy = -dx * sa + dy * ca;
            let in_ellipse =
                (ux * ux) / ((rx * rx) as f32) + (uy * uy) / ((ry * ry) as f32) <= 1.0;
            let in_bar =
                x >= bar_x0 && x < bar_x0 + bar_w && y >= bar_y0 && y < bar_y0 + bar_h;
            let in_notch = ((x + y + (seed as i32)) % 9 < 3) && in_ellipse;
            let off = ((y as usize) * 80 + (x as usize)) * 3;
            if in_notch {
                bgr[off] = acc[0];
                bgr[off + 1] = acc[1];
                bgr[off + 2] = acc[2];
            } else if in_ellipse || in_bar {
                bgr[off] = col[0];
                bgr[off + 1] = col[1];
                bgr[off + 2] = col[2];
            }
        }
    }
    bgr
}

fn shift_80(src: &[u8], dx: i32, dy: i32) -> Vec<u8> {
    let mut out = vec![30u8; 80 * 80 * 3];
    for y in 0..80i32 {
        let sy = (y - dy).clamp(0, 79) as usize;
        for x in 0..80i32 {
            let sx = (x - dx).clamp(0, 79) as usize;
            let so = (sy * 80 + sx) * 3;
            let doff = ((y as usize) * 80 + (x as usize)) * 3;
            out[doff] = src[so];
            out[doff + 1] = src[so + 1];
            out[doff + 2] = src[so + 2];
        }
    }
    out
}

fn scale_brightness(src: &[u8], factor: f32) -> Vec<u8> {
    src.iter()
        .map(|&v| ((v as f32) * factor).round().clamp(0.0, 255.0) as u8)
        .collect()
}

fn add_corner_overlays(src: &[u8]) -> Vec<u8> {
    let mut out = src.to_vec();
    // Bottom-right quantity digits + top-right quest badge (inside excluded corner mask)
    for y in 56..78usize {
        for x in 48..78usize {
            let off = (y * 80 + x) * 3;
            out[off] = 245;
            out[off + 1] = 245;
            out[off + 2] = 245;
        }
    }
    for y in 4..20usize {
        for x in 60..76usize {
            let off = (y * 80 + x) * 3;
            out[off] = 40;
            out[off + 1] = 220;
            out[off + 2] = 250;
        }
    }
    out
}

#[test]
fn matcher_64_shape_shift_exposure_novel_and_tint_rejection_benchmark() {
    let vspec: VisionSpec = serde_json::from_value(json!({
        "template_size": 36,
        "min_ncc": 0.84,
        "min_margin": 0.045,
        "icon_mask": {
            "border_margin_ratio": 0.125,
            "min_border_px": 4,
            "exclude_rects": [
                {"label": "qty", "x0": 0.56, "y0": 0.66, "x1": 1.0, "y1": 1.0},
                {"label": "badge_tr", "x0": 0.72, "y0": 0.0, "x1": 1.0, "y1": 0.28},
                {"label": "badge_tl", "x0": 0.0, "y0": 0.0, "x1": 0.28, "y1": 0.28}
            ]
        }
    }))
    .unwrap();

    let encoder = NativeIconLibrary::from_spec_and_blobs(&vspec, "[]", "[]");
    let mut base_icons = Vec::with_capacity(64);
    let mut rows = Vec::with_capacity(64);
    for i in 0..64usize {
        let img = draw_procedural_icon_80(i + 1, [0, 0, 0]);
        let id = format!("ID_Shape_{i:03}");
        let (b64, is_wide) = encoder.encode_patch_template(&img, 80, 80).unwrap();
        assert!(!is_wide);
        rows.push(json!({"id": id, "t": b64}));
        base_icons.push((format!("ID_Shape_{i:03}"), img));
    }
    let sq_json = serde_json::to_string(&rows).unwrap();
    let lib = NativeIconLibrary::from_spec_and_blobs(&vspec, &sq_json, "[]");

    let t0 = Instant::now();
    let mut hit_base = 0usize;
    let mut hit_corner = 0usize;
    let mut hit_shift2 = 0usize;
    let mut hit_shift4 = 0usize;
    let mut hit_dark = 0usize;
    let mut hit_light = 0usize;
    let mut false_novel = 0usize;
    let mut false_tint = 0usize;

    for (idx, (exp_id, img)) in base_icons.iter().enumerate() {
        if lib
            .match_patch(img, 80, 80)
            .is_some_and(|m| !m.uncertain && &m.item_id == exp_id)
        {
            hit_base += 1;
        }
        let corner = add_corner_overlays(img);
        if lib
            .match_patch(&corner, 80, 80)
            .is_some_and(|m| !m.uncertain && &m.item_id == exp_id)
        {
            hit_corner += 1;
        }
        let s2 = shift_80(img, 2, -2);
        if lib
            .match_patch(&s2, 80, 80)
            .is_some_and(|m| !m.uncertain && &m.item_id == exp_id)
        {
            hit_shift2 += 1;
        }
        let s4 = shift_80(img, 4, 0);
        let m_s4 = lib.match_patch(&s4, 80, 80);
        if m_s4
            .as_ref()
            .is_some_and(|m| !m.uncertain && &m.item_id == exp_id)
        {
            hit_shift4 += 1;
        } else {
            println!("  [MISS shift4] idx={idx} exp={exp_id} got={m_s4:?}");
        }
        let dark = scale_brightness(img, 0.80);
        if lib
            .match_patch(&dark, 80, 80)
            .is_some_and(|m| !m.uncertain && &m.item_id == exp_id)
        {
            hit_dark += 1;
        }
        let light = scale_brightness(img, 1.22);
        if lib
            .match_patch(&light, 80, 80)
            .is_some_and(|m| !m.uncertain && &m.item_id == exp_id)
        {
            hit_light += 1;
        }

        // Unseen novel shape must not false-accept
        let novel = draw_procedural_icon_80(idx + 500, [18, -22, 15]);
        if lib.match_patch(&novel, 80, 80).is_some_and(|m| !m.uncertain) {
            false_novel += 1;
        }

        // Same silhouette with foreground hue shift `[+23, -20, +26]` (`tint` probe from 4.2.1 audit)
        // MUST have 0/64 false accepts!
        let tinted = draw_procedural_icon_80(idx + 1, [23, -20, 26]);
        if lib.match_patch(&tinted, 80, 80).is_some_and(|m| !m.uncertain) {
            false_tint += 1;
        }
    }
    let total_ms = t0.elapsed().as_secs_f64() * 1000.0;
    let snap = lib.telemetry_snapshot();
    println!(
        "[BENCH v4.3.0] NativeIconLibrary 64-shape suite ({:.2}ms total, {:.1}us/query): base={hit_base}/64 corner={hit_corner}/64 shift2={hit_shift2}/64 shift4={hit_shift4}/64 dark={hit_dark}/64 light={hit_light}/64 novel_fa={false_novel}/64 tint_fa={false_tint}/64 stats={snap:?}",
        total_ms,
        (total_ms * 1000.0) / (snap.queries.max(1) as f64)
    );

    assert_eq!(hit_base, 64);
    assert_eq!(hit_corner, 64);
    assert_eq!(hit_shift2, 64);
    assert_eq!(
        hit_shift4, 64,
        "expected 64/64 on 4px shift after Pass-3 shift recovery, got {hit_shift4}/64"
    );
    assert_eq!(hit_dark, 64);
    assert_eq!(hit_light, 64);
    assert_eq!(false_novel, 0, "novel shapes must have 0 false accepts");
    assert_eq!(
        false_tint, 0,
        "hue-tinted same-silhouette shapes must have 0/64 false accepts"
    );
}
