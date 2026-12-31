//! Phase C Multi-Game Pure Native Engine (`PlayAssistantNative.exe`).
//!
//! Zero Python (`python.exe` = 0), Zero legacy UI toolkit, Zero PyInstaller:
//! - Combines `pa-db` (`rusqlite` bundled SQLite 3 + Multi-Game `GamePack` + Quest-First Recommendation),
//!   `pa-vision` (Pure-Rust SIMD icon/weapon template NCC + 360° Compass + Native WinRT In-Memory OCR),
//!   `pa-compositor` (`NativeCanvas` TrueType ARGB + Geometric `WDA_NONE` / `WDA_EXCLUDEFROMCAPTURE`),
//!   and Tauri's `tao` + `wry` WebView2 desktop shell hosting the existing 4-tab `web_ui/`!

#![recursion_limit = "256"]
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod http_api;
mod overlay_runtime;

mod embedded {
    include!(concat!(env!("OUT_DIR"), "/embedded_bundle.rs"));
}

use std::collections::HashMap;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use flate2::read::ZlibDecoder;
use pa_db::{
    discover_game_packs, get_embedded_asset, load_launcher_config, locate_workspace_root,
    register_embedded_assets, save_launcher_config, NativeStore, ENGINE_VERSION,
};
use pa_vision::{recognize_bgr_winrt_lines, NativeIconLibrary};
use serde_json::json;
use tao::dpi::LogicalSize;
use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoopBuilder};
use tao::window::WindowBuilder;
use windows_sys::Win32::UI::HiDpi::{
    SetProcessDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
};
use wry::{WebContext, WebViewBuilder};

use crate::http_api::spawn_http_server;
use crate::overlay_runtime::{spawn_native_overlay_thread, SharedOverlayState};

#[derive(Clone, Debug)]
enum AppUserEvent {
    Shutdown,
}

struct CliArgs {
    game_id: Option<String>,
    port: Option<u16>,
    lang: Option<String>,
    db_path: Option<PathBuf>,
    smoke_test: bool,
    headless: bool,
}

fn unpack_embedded_assets_to_ram() {
    let mut dec = ZlibDecoder::new(embedded::EMBEDDED_ZLIB_BLOB);
    let mut raw = Vec::with_capacity(embedded::EMBEDDED_UNCOMPRESSED_LEN);
    if dec.read_to_end(&mut raw).is_ok() {
        let mut map = HashMap::with_capacity(embedded::EMBEDDED_INDEX.len());
        for &(key, off, len) in embedded::EMBEDDED_INDEX {
            if off + len <= raw.len() {
                map.insert(key.to_string(), raw[off..off + len].to_vec());
            }
        }
        register_embedded_assets(map);
    }
}

fn parse_cli() -> CliArgs {
    let mut args = std::env::args().skip(1);
    let mut out = CliArgs {
        game_id: None,
        port: None,
        lang: None,
        db_path: None,
        smoke_test: false,
        headless: false,
    };
    while let Some(a) = args.next() {
        match a.as_str() {
            "--game" => out.game_id = args.next(),
            "--port" => out.port = args.next().and_then(|v| v.parse::<u16>().ok()),
            "--lang" => out.lang = args.next(),
            "--db" => out.db_path = args.next().map(PathBuf::from),
            "--smoke-test" => out.smoke_test = true,
            "--headless" | "--no-window" => out.headless = true,
            other if other.starts_with("--lang=") => {
                out.lang = Some(other["--lang=".len()..].to_string());
            }
            _ => {}
        }
    }
    out
}

/// Verify via `GET /api/health` that the process listening on `port` is actually Play Assistant
/// BEFORE sending `POST /api/system/shutdown` (never shut down unrelated local dev servers!).
fn is_play_assistant_listening(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(220)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(350)));
    let req = format!(
        "GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let mut resp = String::new();
    if stream.read_to_string(&mut resp).is_err() {
        return false;
    }
    resp.contains("200 OK")
        && (resp.contains("\"play_assistant\"")
            || resp.contains("\"pure_rust_native_phase_c\"")
            || resp.contains("\"native_phase_c\"")
            || resp.contains("\"app_title_prefix\""))
}

/// Gracefully hand off port `39421` (or legacy `4173`) ONLY if a verified Play Assistant instance is listening.
fn request_existing_instance_shutdown(port: u16) {
    if !is_play_assistant_listening(port) {
        return;
    }
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    if let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(250)) {
        let _ = stream.set_read_timeout(Some(Duration::from_millis(800)));
        let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
        let body = r#"{"reason":"handoff_to_phase_c_native"}"#;
        let req = format!(
            "POST /api/system/shutdown HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
            body.len()
        );
        if stream.write_all(req.as_bytes()).is_ok() {
            let mut resp = String::new();
            let _ = stream.read_to_string(&mut resp);
            std::thread::sleep(Duration::from_millis(450));
        }
    }
}

fn run_smoke_test(cli: &CliArgs) -> i32 {
    let root = locate_workspace_root();
    let packs = discover_game_packs(&root, false);
    let pack_ids: Vec<String> = packs.iter().map(|(s, _)| s.game_id.clone()).collect();
    let target_game = cli
        .game_id
        .clone()
        .unwrap_or_else(|| load_launcher_config().active_game_id);

    let store_res = NativeStore::open_for_game(&root, &target_game, cli.db_path.as_deref());
    let Ok(st) = store_res else {
        let err = store_res.err().unwrap_or_default();
        println!(
            "{}",
            json!({"ok": false, "error": err, "registered_games": pack_ids})
        );
        return 1;
    };

    let (sq_b, wide_b, _) = st.load_learned_vision_blobs();
    let lib = NativeIconLibrary::from_spec_and_blobs(&st.spec.vision, &sq_b, &wide_b);
    let (sq_cnt, wide_cnt) = lib.template_counts();
    let evals = st.evaluate_all_items();

    // Smoke-test WinRT in-memory OCR on a tiny synthetic blank bitmap (non-fatal on OCR-less OS images)
    let ocr_langs = pa_vision::available_winrt_ocr_languages();
    let blank = vec![0u8; 64 * 24 * 3];
    let winrt_ocr_ok = recognize_bgr_winrt_lines(&blank, 64, 24, "ko").is_ok();
    let web_ui_ok = (root.join("web_ui").join("index.html").is_file()
        && root.join("web_ui").join("app.js").is_file())
        || (get_embedded_asset("web_ui/index.html").is_some()
            && get_embedded_asset("web_ui/app.js").is_some());

    let ok = !pack_ids.is_empty() && web_ui_ok;
    let report = json!({
        "ok": ok,
        "engine_version": ENGINE_VERSION,
        "architecture": "phase_c_pure_rust_native",
        "python_dependency": false,
        "active_game": st.spec.game_id,
        "overlay_permitted": st.spec.overlay_permitted(),
        "registered_games": pack_ids,
        "active_profile": st.active_profile().profile_name,
        "catalog_items": st.total_active_items(),
        "evaluated_items": evals.len(),
        "learned_square_templates": sq_cnt,
        "learned_wide_templates": wide_cnt,
        "winrt_ocr_ready": winrt_ocr_ok,
        "winrt_ocr_languages": ocr_langs,
        "web_ui_ready": web_ui_ok,
    });
    println!("{report}");
    if ok { 0 } else { 1 }
}

fn main() {
    unsafe {
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    }
    unpack_embedded_assets_to_ram();

    let cli = parse_cli();
    if cli.smoke_test {
        std::process::exit(run_smoke_test(&cli));
    }

    let mut cfg = load_launcher_config();
    if let Some(ref lang_arg) = cli.lang {
        let norm = pa_db::normalize_ui_language(lang_arg);
        if cfg.ui_language != norm {
            cfg.ui_language = norm.to_string();
            save_launcher_config(&cfg);
        }
    }
    let game_id = cli.game_id.unwrap_or(cfg.active_game_id.clone());
    let desired_port = cli.port.unwrap_or(cfg.port);
    let root = locate_workspace_root();

    request_existing_instance_shutdown(desired_port);
    if desired_port != pa_db::LEGACY_DEFAULT_PORT {
        request_existing_instance_shutdown(pa_db::LEGACY_DEFAULT_PORT);
    }

    let store = match NativeStore::open_for_game(&root, &game_id, cli.db_path.as_deref()) {
        Ok(s) => {
            if let Some(ref lang_arg) = cli.lang {
                let _ = s.set_ui_language(lang_arg);
            } else if s.get_setting("ui.language.v1", "").trim().is_empty() {
                s.set_setting("ui.language.v1", &cfg.ui_language);
            }
            Arc::new(Mutex::new(s))
        }
        Err(err) => {
            eprintln!("[FATAL] {err}");
            std::process::exit(2);
        }
    };

    let overlay_state = Arc::new(SharedOverlayState::default());
    {
        let st = store.lock().unwrap();
        overlay_state.sync_from_store(&st);
    }

    if cli.headless {
        let overlay_quit = Arc::clone(&overlay_state);
        let (bound_port, http_handle) = spawn_http_server(
            desired_port,
            Arc::clone(&store),
            Arc::clone(&overlay_state),
            Arc::new(move || {
                overlay_quit.stop.store(true, Ordering::Release);
            }),
        )
        .expect("Failed to start headless HTTP server");
        println!("http://127.0.0.1:{bound_port}/");
        let _ = http_handle.join();
        overlay_state.stop.store(true, Ordering::Release);
        return;
    }

    let _overlay_thread = spawn_native_overlay_thread(Arc::clone(&store), Arc::clone(&overlay_state));

    let event_loop = EventLoopBuilder::<AppUserEvent>::with_user_event().build();
    let proxy = event_loop.create_proxy();

    let (bound_port, _http_handle) = spawn_http_server(
        desired_port,
        Arc::clone(&store),
        Arc::clone(&overlay_state),
        Arc::new(move || {
            let _ = proxy.send_event(AppUserEvent::Shutdown);
        }),
    )
    .expect("Failed to start local HTTP server");

    let title = {
        let st = store.lock().unwrap();
        let port_suffix = if bound_port != desired_port {
            format!(" [127.0.0.1:{bound_port}]")
        } else {
            String::new()
        };
        format!(
            "{} · Pure Native Engine ({ENGINE_VERSION}){port_suffix}",
            if st.spec.app_title_prefix.is_empty() {
                &st.spec.display_name
            } else {
                &st.spec.app_title_prefix
            }
        )
    };

    let (init_w, init_h) = if let Some(mon) = event_loop.primary_monitor() {
        let scale = mon.scale_factor().max(1.0);
        let logical_w = (mon.size().width as f64) / scale;
        let logical_h = (mon.size().height as f64) / scale;
        // Leave generous room (~76 logical px) for the Windows taskbar & window frame so bottom buttons never clip
        let max_w = (logical_w - 48.0).max(960.0);
        let max_h = (logical_h - 76.0).max(620.0);
        (1380.0_f64.min(max_w), 920.0_f64.min(max_h))
    } else {
        (1340.0, 880.0)
    };

    let window = WindowBuilder::new()
        .with_title(title)
        .with_inner_size(LogicalSize::new(init_w, init_h))
        .with_min_inner_size(LogicalSize::new(960.0, 620.0))
        .build(&event_loop)
        .expect("Failed to create native window");

    let wv_data_dir = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| root.join("build"))
        .join("PlayAssistant")
        .join("WebView2");
    let _ = std::fs::create_dir_all(&wv_data_dir);
    let mut web_context = WebContext::new(Some(wv_data_dir));

    let url = format!("http://127.0.0.1:{bound_port}/");
    let _webview = WebViewBuilder::with_web_context(&mut web_context)
        .with_url(&url)
        .with_background_color((9, 16, 21, 255))
        .build(&window)
        .expect("Failed to initialize Windows EdgeWebView2");

    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;
        match event {
            Event::UserEvent(AppUserEvent::Shutdown) => {
                overlay_state.stop.store(true, Ordering::Release);
                *control_flow = ControlFlow::Exit;
            }
            Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                ..
            } => {
                overlay_state.stop.store(true, Ordering::Release);
                *control_flow = ControlFlow::Exit;
            }
            _ => {}
        }
    });
}
