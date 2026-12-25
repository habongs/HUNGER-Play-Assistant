//! Phase B Native Capture & Overlay Sidecar Daemon (`pa_overlay_sidecar.exe`).
//!
//! Runs completely outside Python's GIL with:
//! - Per-Monitor DPI Awareness v2
//! - Dedicated Win32 UI thread owning all click-through ARGB overlay HWNDs
//! - Parent-PID watchdog (`SYNCHRONIZE` wait) guaranteeing `<100ms` zero-orphan cleanup on crash
//! - Direct reusable path into Phase C (`pa-app` full native multi-game engine)

use std::io::{self, BufRead, Write};
use std::ptr::null_mut;
use std::sync::mpsc;
use std::thread;

use pa_capture::NativeRoiCapturer;
use pa_compositor::NativeCompositor;
use pa_protocol::{
    CaptureRoiSpec, IpcCommand, IpcEnvelope, ScreenRect, PROTOCOL_VERSION,
};
use serde_json::json;
use windows_sys::Win32::Foundation::{CloseHandle, WAIT_OBJECT_0};
use windows_sys::Win32::System::Threading::{
    OpenProcess, WaitForSingleObject, INFINITE, PROCESS_SYNCHRONIZE,
};
use windows_sys::Win32::UI::HiDpi::{
    SetProcessDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    DispatchMessageW, PeekMessageW, PostThreadMessageW, TranslateMessage, MSG, PM_REMOVE, WM_QUIT,
};

fn parse_parent_pid() -> Option<u32> {
    let mut args = std::env::args().skip(1);
    while let Some(a) = args.next() {
        if a == "--parent-pid" {
            if let Some(v) = args.next() {
                return v.parse::<u32>().ok();
            }
        }
    }
    None
}

fn main() {
    unsafe {
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    }

    let (cmd_tx, cmd_rx) = mpsc::channel::<(IpcEnvelope, mpsc::Sender<serde_json::Value>)>();

    // Dedicated Win32 UI & Capture worker thread with Win32 message queue
    let ui_handle = thread::Builder::new()
        .name("pa-native-ui".into())
        .spawn(move || {
            let mut msg: MSG = unsafe { core::mem::zeroed() };
            unsafe {
                // Force creation of Win32 thread message queue
                let _ = PeekMessageW(&mut msg, null_mut(), 0, 0, PM_REMOVE);
            }
            let mut capturer = NativeRoiCapturer::new();
            let mut compositor = NativeCompositor::new();
            let mut active_rois: Vec<CaptureRoiSpec> = Vec::new();

            loop {
                unsafe {
                    while PeekMessageW(&mut msg, null_mut(), 0, 0, PM_REMOVE) != 0 {
                        if msg.message == WM_QUIT {
                            compositor.destroy_all();
                            return;
                        }
                        TranslateMessage(&msg);
                        DispatchMessageW(&msg);
                    }
                }

                match cmd_rx.recv_timeout(std::time::Duration::from_millis(15)) {
                    Ok((env, reply_tx)) => {
                        let id = env.id;
                        let mut shutdown_now = false;
                        let resp = match env.command {
                            IpcCommand::Ping => json!({
                                "id": id,
                                "ok": true,
                                "event": "pong",
                                "protocol": PROTOCOL_VERSION,
                                "engine_kind": "rust_native",
                                "pid": std::process::id(),
                            }),
                            IpcCommand::SetCaptureRois { rois } => {
                                active_rois = rois.clone();
                                compositor.set_capture_rois(rois);
                                json!({ "id": id, "ok": true, "roi_count": active_rois.len() })
                            }
                            IpcCommand::CaptureRoi {
                                roi_id,
                                x,
                                y,
                                w,
                                h,
                                expected_hwnd,
                                shm_name,
                            } => {
                                if let Some(existing) =
                                    active_rois.iter_mut().find(|r| r.roi_id == roi_id)
                                {
                                    existing.x = x;
                                    existing.y = y;
                                    existing.w = w;
                                    existing.h = h;
                                } else {
                                    active_rois.push(CaptureRoiSpec {
                                        roi_id: roi_id.clone(),
                                        x,
                                        y,
                                        w,
                                        h,
                                    });
                                }
                                compositor.set_capture_rois(active_rois.clone());
                                match capturer.capture_into_shm(
                                    &roi_id,
                                    x,
                                    y,
                                    w,
                                    h,
                                    expected_hwnd,
                                    &shm_name,
                                ) {
                                    Ok(out) => json!({
                                        "id": id,
                                        "ok": true,
                                        "seq": out.seq,
                                        "w": out.width,
                                        "h": out.height,
                                        "stride": out.stride,
                                        "hash64": out.hash64,
                                        "same": out.same,
                                        "elapsed_us": out.elapsed_us,
                                    }),
                                    Err(err) => json!({ "id": id, "ok": false, "error": err }),
                                }
                            }
                            IpcCommand::UpsertLayer {
                                layer_id,
                                x,
                                y,
                                w,
                                h,
                                opacity,
                                visible,
                                affinity_policy,
                                shm_name,
                                seq,
                            } => match compositor.upsert_from_shm(
                                &layer_id,
                                ScreenRect { x, y, w, h },
                                opacity,
                                visible,
                                affinity_policy,
                                &shm_name,
                                seq,
                            ) {
                                Ok(out) => json!({
                                    "id": id,
                                    "ok": true,
                                    "hwnd": out.hwnd,
                                    "effective_affinity": out.effective_affinity,
                                    "uploaded": out.uploaded,
                                }),
                                Err(err) => json!({ "id": id, "ok": false, "error": err }),
                            },
                            IpcCommand::MoveLayer {
                                layer_id,
                                x,
                                y,
                                w,
                                h,
                            } => {
                                let moved = compositor.move_layer(&layer_id, x, y, w, h);
                                json!({ "id": id, "ok": moved, "moved": moved })
                            }
                            IpcCommand::SetLayerVisible { layer_id, visible } => {
                                let found = compositor.set_visible(&layer_id, visible);
                                json!({ "id": id, "ok": true, "found": found })
                            }
                            IpcCommand::HideAll => {
                                let count = compositor.hide_all();
                                json!({ "id": id, "ok": true, "hidden": count })
                            }
                            IpcCommand::DestroyLayer { layer_id } => {
                                let removed = compositor.destroy_layer(&layer_id);
                                json!({ "id": id, "ok": true, "removed": removed })
                            }
                            IpcCommand::GetStats => json!({
                                "id": id,
                                "ok": true,
                                "engine_kind": "rust_native",
                                "protocol": PROTOCOL_VERSION,
                                "pid": std::process::id(),
                                "capture_calls": capturer.total_calls,
                                "capture_same_skips": capturer.same_skips,
                                "last_capture_us": capturer.last_capture_us,
                                "active_rois": active_rois,
                                "layers": compositor.telemetry(),
                            }),
                            IpcCommand::Shutdown => {
                                shutdown_now = true;
                                compositor.destroy_all();
                                json!({ "id": id, "ok": true })
                            }
                        };
                        let _ = reply_tx.send(resp);
                        if shutdown_now {
                            return;
                        }
                    }
                    Err(mpsc::RecvTimeoutError::Timeout) => {}
                    Err(mpsc::RecvTimeoutError::Disconnected) => {
                        compositor.destroy_all();
                        return;
                    }
                }
            }
        })
        .expect("Failed to start pa-native-ui thread");

    // Parent process crash watchdog: destroy overlays and exit immediately if parent dies
    if let Some(ppid) = parse_parent_pid() {
        thread::Builder::new()
            .name("pa-parent-watchdog".into())
            .spawn(move || unsafe {
                let h_proc = OpenProcess(PROCESS_SYNCHRONIZE, 0, ppid);
                if !h_proc.is_null() {
                    let wait_rc = WaitForSingleObject(h_proc, INFINITE);
                    CloseHandle(h_proc);
                    if wait_rc == WAIT_OBJECT_0 {
                        std::process::exit(0);
                    }
                }
            })
            .ok();
    }

    let stdin = io::stdin();
    let mut stdout = io::stdout();
    for line_res in stdin.lock().lines() {
        let Ok(line) = line_res else { break };
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        match serde_json::from_str::<IpcEnvelope>(trimmed) {
            Ok(env) => {
                let is_shutdown = matches!(env.command, IpcCommand::Shutdown);
                let (rtx, rrx) = mpsc::channel();
                if cmd_tx.send((env, rtx)).is_err() {
                    break;
                }
                if let Ok(resp) = rrx.recv() {
                    let _ = writeln!(stdout, "{}", resp);
                    let _ = stdout.flush();
                }
                if is_shutdown {
                    break;
                }
            }
            Err(err) => {
                let _ = writeln!(
                    stdout,
                    "{}",
                    json!({ "ok": false, "error": format!("parse_error: {err}") })
                );
                let _ = stdout.flush();
            }
        }
    }

    drop(cmd_tx);
    let _ = ui_handle.join();
    unsafe {
        let _ = PostThreadMessageW(0, WM_QUIT, 0, 0);
    }
}
