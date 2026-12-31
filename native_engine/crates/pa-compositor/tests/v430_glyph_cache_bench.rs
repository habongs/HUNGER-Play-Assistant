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

#[test]
fn gpu_directcomposition_and_gdi_fallback_present_and_hide() {
    use pa_compositor::{CompositorBackendMode, NativeCompositor};
    use pa_protocol::{AffinityPolicy, ScreenRect};

    let mut comp = NativeCompositor::with_mode(CompositorBackendMode::Auto);
    let active = comp.active_backend_name();
    println!(
        "[DCOMP v4.4.0] Auto compositor backend = {active} (err={:?})",
        comp.dcomp_init_error()
    );

    let mut cv = NativeCanvas::new(320, 44);
    cv.rounded_panel(
        0,
        0,
        320,
        44,
        6,
        Rgba::new(10, 20, 26, 210),
        Some((Rgba::new(83, 242, 145, 245), 1)),
    );
    let rc = ScreenRect {
        x: 40,
        y: 40,
        w: 320,
        h: 44,
    };

    let t0 = Instant::now();
    let res = comp
        .upsert_bgra_bytes(
            "test_compass_gpu",
            rc,
            245,
            true,
            AffinityPolicy::AutoDisjoint,
            &cv.bgra,
            1,
        )
        .expect("upsert_bgra_bytes on Auto backend");
    let sub_us = t0.elapsed().as_micros();
    assert_eq!(res.backend, active);
    assert!(res.uploaded);
    assert_eq!(res.effective_affinity, 0, "disjoint layer must use WDA_NONE(0)");
    println!("[DCOMP v4.4.0] Initial present ({active}): {sub_us}us");

    // Measure warm GPU upload + Present(0) + Commit() latency
    let mut warm_us = Vec::with_capacity(20);
    for seq in 2..=21u64 {
        let ts = Instant::now();
        let o = comp
            .upsert_bgra_bytes(
                "test_compass_gpu",
                rc,
                245,
                true,
                AffinityPolicy::AutoDisjoint,
                &cv.bgra,
                seq,
            )
            .expect("warm present");
        assert!(o.uploaded);
        warm_us.push(ts.elapsed().as_micros());
    }
    warm_us.sort_unstable();
    println!(
        "[DCOMP v4.4.0] Warm present ({active}, 320x44): p50={}us p95={}us",
        warm_us[warm_us.len() / 2],
        warm_us[(warm_us.len() * 95) / 100]
    );

    // Zero-upload move + instant hide
    assert!(comp.move_layer("test_compass_gpu", 48, 44, 320, 44));
    assert_eq!(comp.hide_all(), 1);

    // Empirical Win32 click-through, WM_MOUSEWHEEL / WM_SETCURSOR pass-through & DWM visibility check
    {
        use windows_sys::Win32::Foundation::POINT;
        use windows_sys::Win32::Graphics::Gdi::{GetDC, GetPixel, ReleaseDC};
        use windows_sys::Win32::UI::WindowsAndMessaging::{GetWindowLongPtrW, WindowFromPoint, GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_NOREDIRECTIONBITMAP, WS_EX_TRANSPARENT};

        let mut mag = NativeCanvas::new(120, 120);
        mag.fill_rect(0, 0, 120, 120, Rgba::new(255, 0, 255, 255));
        let test_rc = ScreenRect { x: 160, y: 160, w: 120, h: 120 };
        let res_vis = comp
            .upsert_bgra_bytes(
                "test_dcomp_hittest",
                test_rc,
                255,
                true,
                AffinityPolicy::None,
                &mag.bgra,
                1,
            )
            .expect("dcomp hit-test visibility layer");
        std::thread::sleep(std::time::Duration::from_millis(80));

        let raw_hwnd = res_vis.hwnd as *mut core::ffi::c_void;
        let ex_bits = unsafe { GetWindowLongPtrW(raw_hwnd, GWL_EXSTYLE) } as u32;
        assert_ne!(ex_bits & WS_EX_TRANSPARENT, 0, "DComp HWND must have WS_EX_TRANSPARENT");
        assert_ne!(ex_bits & WS_EX_LAYERED, 0, "DComp HWND must have WS_EX_LAYERED for cross-process wheel/cursor pass-through");
        if active == "dcomp_d3d11" {
            assert_ne!(ex_bits & WS_EX_NOREDIRECTIONBITMAP, 0, "DComp HWND must preserve WS_EX_NOREDIRECTIONBITMAP");
        }

        // WindowFromPoint at center MUST skip the overlay HWND (guarantees WM_MOUSEWHEEL & WM_SETCURSOR go to the game!)
        let hit_hwnd = unsafe { WindowFromPoint(POINT { x: 220, y: 220 }) };
        println!(
            "[DCOMP v4.5.1] ex_style=0x{ex_bits:08X} overlay_hwnd={:?} WindowFromPoint(220,220)={:?}",
            raw_hwnd, hit_hwnd
        );
        assert_ne!(
            hit_hwnd, raw_hwnd,
            "DComp overlay MUST NOT intercept WindowFromPoint (breaks game scroll wheel & cursor)!"
        );

        // Desktop pixel readback verifies DirectComposition actually composited visible pixels on screen!
        let px = unsafe {
            let sdc = GetDC(core::ptr::null_mut());
            let c = GetPixel(sdc, 220, 220);
            ReleaseDC(core::ptr::null_mut(), sdc);
            c
        };
        let r = px & 0xFF;
        let g = (px >> 8) & 0xFF;
        let b = (px >> 16) & 0xFF;
        println!("[DCOMP v4.5.1] Desktop readback at (220,220): RGB=({r},{g},{b})");
        assert!(
            r > 200 && g < 50 && b > 200,
            "DComp layer with WS_EX_LAYERED|WS_EX_NOREDIRECTIONBITMAP must actually render visible pixels (got RGB=({r},{g},{b}))"
        );
        let _ = comp.hide_all();
    }

    // Runtime switch to explicit GDI Layered & pixel-verified zero-upload DeferWindowPos move check
    assert!(comp.set_backend_mode(CompositorBackendMode::GdiLayered));
    assert_eq!(comp.active_backend_name(), "gdi_layered");
    {
        use pa_compositor::SpritePlacement;
        use windows_sys::Win32::Graphics::Gdi::{GetDC, GetPixel, ReleaseDC};

        let mut sp_cv = NativeCanvas::new(80, 32);
        sp_cv.fill_rect(0, 0, 80, 32, Rgba::new(0, 230, 120, 255));
        let strip_rc = ScreenRect {
            x: 180,
            y: 160,
            w: 400,
            h: 48,
        };
        let o1 = comp
            .present_sprites(
                "test_pool_vis",
                strip_rc,
                255,
                true,
                AffinityPolicy::None,
                &[SpritePlacement {
                    key: "vis_emerald".into(),
                    x: 20,
                    y: 4,
                    w: 80,
                    h: 32,
                }],
                |_, _, _| sp_cv.bgra.clone(),
            )
            .expect("initial gdi_sprite_pool present");
        assert_eq!(o1.backend, "gdi_sprite_pool");
        assert_eq!(o1.total_uploads, 1);

        // Move sprite horizontally by +140px via zero-upload DeferWindowPos
        let o2 = comp
            .present_sprites(
                "test_pool_vis",
                strip_rc,
                255,
                true,
                AffinityPolicy::None,
                &[SpritePlacement {
                    key: "vis_emerald".into(),
                    x: 160,
                    y: 4,
                    w: 80,
                    h: 32,
                }],
                |_, _, _| panic!("must NOT re-render cached sprite on move"),
            )
            .expect("moved gdi_sprite_pool present");
        assert_eq!(o2.total_uploads, 1, "DeferWindowPos move must perform 0 uploads");
        assert_eq!(o2.total_moves, 1);
        std::thread::sleep(std::time::Duration::from_millis(50));

        let px_moved = unsafe {
            let sdc = GetDC(core::ptr::null_mut());
            let c = GetPixel(sdc, 180 + 160 + 40, 160 + 4 + 16);
            ReleaseDC(core::ptr::null_mut(), sdc);
            c
        };
        let r = px_moved & 0xFF;
        let g = (px_moved >> 8) & 0xFF;
        let b = (px_moved >> 16) & 0xFF;
        println!("[GDI_POOL v4.8.23] Moved sprite desktop readback: RGB=({r},{g},{b})");
        assert!(
            r < 40 && g > 190 && b > 80,
            "Moved GDI sprite pool window must render visible emerald pixels at new coordinate (got RGB=({r},{g},{b}))"
        );
        let _ = comp.hide_all();
    }

    let gdi_res = comp
        .upsert_bgra_bytes(
            "test_compass_gdi",
            rc,
            245,
            false,
            AffinityPolicy::None,
            &cv.bgra,
            1,
        )
        .expect("GDI fallback upsert");
    assert_eq!(gdi_res.backend, "gdi_layered");
    comp.destroy_all();
}

#[test]
fn multi_span_outlined_text_preserves_distinct_segment_colors() {
    let mut cv = NativeCanvas::new(220, 32);
    let mut cache = GlyphMaskCache::default();
    let gold = Rgba::from_hex("#FFD24D", 255);
    let silver = Rgba::from_hex("#DCE6F2", 255);
    let copper = Rgba::from_hex("#E08B58", 255);
    let outline = Rgba::from_hex("#0E0D0A", 220);

    let spans = [
        ("1A", gold),
        (" ", silver),
        ("23B", silver),
        (" ", silver),
        ("45C", copper),
    ];
    let (total_w, max_h) = cache.draw_spans_outlined(&mut cv, 8, 6, &spans, 13, true, outline);
    let (meas_w, meas_h) = cache.measure_spans(&["1A", " ", "23B", " ", "45C"], 13, true);
    assert_eq!((total_w, max_h), (meas_w, meas_h));
    assert!(total_w > 40 && max_h >= 13);

    // Verify each colored segment emitted pixels matching its distinct RGB channel signature!
    let mut saw_gold = false;
    let mut saw_silver = false;
    let mut saw_copper = false;
    for px in cv.bgra.chunks_exact(4) {
        let (b, g, r, a) = (px[0], px[1], px[2], px[3]);
        if a > 200 {
            if r > 230 && g > 190 && b < 110 {
                saw_gold = true;
            }
            if r > 200 && g > 215 && b > 225 {
                saw_silver = true;
            }
            if r > 200 && (120..165).contains(&g) && b < 115 {
                saw_copper = true;
            }
        }
    }
    assert!(saw_gold && saw_silver && saw_copper, "all 3 distinct span colors must be rendered cleanly");
}
