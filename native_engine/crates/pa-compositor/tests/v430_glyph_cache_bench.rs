use std::time::Instant;

use pa_compositor::canvas::{GlyphMaskCache, NativeCanvas, Rgba};

struct BenchMarker {
    rel_deg: f32,
    label: &'static str,
    symbol: &'static str,
    color: Rgba,
}

fn draw_hud_reference(
    heading_deg: f32,
    cardinal: &str,
    markers: &[BenchMarker],
) -> NativeCanvas {
    let (hud_w, hud_h) = (860i32, 60i32);
    let mut cv = NativeCanvas::new(hud_w, hud_h);
    let center_x = hud_w / 2;
    let px_per_deg = 2.7718f32;

    let head_txt = format!("{cardinal} · {}°", heading_deg.round() as i32);
    let (tw, _) = NativeCanvas::measure_text(&head_txt, 11, true);
    let pill_w = tw + 18;
    cv.rounded_panel(
        center_x - pill_w / 2,
        38,
        pill_w,
        19,
        5,
        Rgba::new(9, 17, 22, 188),
        None,
    );
    cv.draw_text(
        center_x - tw / 2,
        40,
        &head_txt,
        11,
        true,
        Rgba::new(205, 224, 232, 235),
    );

    for (idx, mk) in markers.iter().enumerate() {
        let mx = (center_x as f32 + mk.rel_deg * px_per_deg).round() as i32;
        let mx_clamped = mx.clamp(48, hud_w - 48);
        let row_y = if idx % 2 == 1 && markers.len() > 2 {
            19
        } else {
            2
        };
        let badge = format!("{} {}", mk.symbol, mk.label);
        let (bw, _) = NativeCanvas::measure_text(&badge, 11, true);
        let box_w = bw + 14;
        let bx = (mx_clamped - box_w / 2).clamp(2, hud_w - box_w - 2);
        cv.rounded_panel(
            bx,
            row_y,
            box_w,
            18,
            5,
            Rgba::new(9, 16, 22, 218),
            Some((mk.color, 1)),
        );
        cv.draw_text(bx + 7, row_y + 2, &badge, 11, true, mk.color);
    }
    cv
}

fn draw_hud_cached(
    cv: &mut NativeCanvas,
    glyphs: &mut GlyphMaskCache,
    heading_deg: f32,
    cardinal: &str,
    markers: &[BenchMarker],
) {
    let (hud_w, hud_h) = (860i32, 60i32);
    cv.resize_or_clear(hud_w, hud_h);
    let center_x = hud_w / 2;
    let px_per_deg = 2.7718f32;

    let head_txt = format!("{cardinal} · {}°", heading_deg.round() as i32);
    let (tw, _) = glyphs.measure(&head_txt, 11, true);
    let pill_w = tw + 18;
    cv.rounded_panel(
        center_x - pill_w / 2,
        38,
        pill_w,
        19,
        5,
        Rgba::new(9, 17, 22, 188),
        None,
    );
    glyphs.draw(
        cv,
        center_x - tw / 2,
        40,
        &head_txt,
        11,
        true,
        Rgba::new(205, 224, 232, 235),
    );

    for (idx, mk) in markers.iter().enumerate() {
        let mx = (center_x as f32 + mk.rel_deg * px_per_deg).round() as i32;
        let mx_clamped = mx.clamp(48, hud_w - 48);
        let row_y = if idx % 2 == 1 && markers.len() > 2 {
            19
        } else {
            2
        };
        let badge = format!("{} {}", mk.symbol, mk.label);
        let (bw, _) = glyphs.measure(&badge, 11, true);
        let box_w = bw + 14;
        let bx = (mx_clamped - box_w / 2).clamp(2, hud_w - box_w - 2);
        cv.rounded_panel(
            bx,
            row_y,
            box_w,
            18,
            5,
            Rgba::new(9, 16, 22, 218),
            Some((mk.color, 1)),
        );
        glyphs.draw(cv, bx + 7, row_y + 2, &badge, 11, true, mk.color);
    }
}

#[test]
fn glyph_mask_cache_and_canvas_reuse_bit_exact_and_speed() {
    let markers_5 = vec![
        BenchMarker {
            rel_deg: -42.0,
            label: "주요 의뢰 지점 · 145m",
            symbol: "◆",
            color: Rgba::new(83, 242, 145, 255),
        },
        BenchMarker {
            rel_deg: -16.0,
            label: "반복 수색 목표 · 88m",
            symbol: "◆",
            color: Rgba::new(83, 180, 255, 255),
        },
        BenchMarker {
            rel_deg: 4.0,
            label: "핑 1 · 62m",
            symbol: "①",
            color: Rgba::new(255, 71, 87, 255),
        },
        BenchMarker {
            rel_deg: 27.0,
            label: "보급 상자 북마크 · 210m",
            symbol: "★",
            color: Rgba::new(255, 71, 87, 255),
        },
        BenchMarker {
            rel_deg: 54.0,
            label: "탈출 경로 확인 · 310m",
            symbol: "◆",
            color: Rgba::new(83, 242, 145, 255),
        },
    ];

    let mut cv = NativeCanvas::new(860, 60);
    let mut cache = GlyphMaskCache::default();

    // 1. Verify 100% bit-exact BGRA pixel parity across 36 turning frames!
    for step in 0..36 {
        let hdg = (step as f32) * 10.0;
        let expected = draw_hud_reference(hdg, "남서", &markers_5);
        draw_hud_cached(&mut cv, &mut cache, hdg, "남서", &markers_5);
        assert_eq!(
            cv.bgra, expected.bgra,
            "pixel mismatch between GlyphMaskCache and direct GDI draw_text at heading {hdg}°"
        );
    }

    // 2. Benchmark warm 1-marker and 5-marker render time
    for count in [1usize, 5usize] {
        let slice = &markers_5[..count];
        let mut samples_us = Vec::with_capacity(200);
        for i in 0..200 {
            let hdg = ((i * 3) % 360) as f32;
            let t0 = Instant::now();
            draw_hud_cached(&mut cv, &mut cache, hdg, "남서", slice);
            samples_us.push(t0.elapsed().as_secs_f64() * 1_000_000.0);
        }
        samples_us.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let p50_us = samples_us[samples_us.len() / 2];
        let p95_us = samples_us[(samples_us.len() * 95) / 100];
        println!(
            "[BENCH v4.3.0] Cached Compass HUD render ({count} markers, 860x60): p50={p50_us:.1}us ({:.3}ms) p95={p95_us:.1}us",
            p50_us / 1000.0
        );
    }
}
