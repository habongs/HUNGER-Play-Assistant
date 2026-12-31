//! Pure-Rust Loopback HTTP Server (`127.0.0.1`) serving `web_ui/` & Full Tactical REST API.
//!
//! Provides 100% endpoint parity with `web_ui/api.js` inside `PlayAssistant.exe` with zero Python runtime!

use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::{mpsc, Arc, Mutex, OnceLock, RwLock};
use std::thread;

use pa_db::{
    build_item_decision_json_lang, check_cached_tile_validation, discover_game_packs,
    evaluate_full_bag_swap_lang, get_embedded_asset, invalidate_cached_tile_validation,
    load_launcher_config, normalize_lookup_key, parse_expected_profile_id,
    parse_nullable_qty_field, record_cached_tile_validation, release_build_id,
    save_launcher_config, winhttp_get_bytes, NativeStore, ENGINE_VERSION, ROOT_VERSION,
};
use rusqlite::params;
use serde_json::{json, Value};
use tiny_http::{Header, Method, Request, Response, Server, StatusCode};

use crate::overlay_runtime::{
    execute_live_quest_auto_sync, execute_live_stash_scan, teach_unknown_mirror_patch,
    CompassFilterConfig, HudDiagSessionConfig, SharedOverlayState,
};

fn parse_query(raw_query: Option<&str>) -> HashMap<String, String> {
    let mut map = HashMap::new();
    let Some(qs) = raw_query else { return map };
    for pair in qs.split('&') {
        if pair.is_empty() {
            continue;
        }
        let mut it = pair.splitn(2, '=');
        let k = url_decode(it.next().unwrap_or(""));
        let v = url_decode(it.next().unwrap_or(""));
        map.insert(k, v);
    }
    map
}

fn url_decode(s: &str) -> String {
    let mut bytes = Vec::with_capacity(s.len());
    let raw = s.as_bytes();
    let mut i = 0;
    while i < raw.len() {
        match raw[i] {
            b'+' => {
                bytes.push(b' ');
                i += 1;
            }
            b'%' if i + 2 < raw.len() => {
                if let Ok(hex_str) = std::str::from_utf8(&raw[i + 1..i + 3]) {
                    if let Ok(val) = u8::from_str_radix(hex_str, 16) {
                        bytes.push(val);
                        i += 3;
                        continue;
                    }
                }
                bytes.push(raw[i]);
                i += 1;
            }
            b => {
                bytes.push(b);
                i += 1;
            }
        }
    }
    String::from_utf8_lossy(&bytes).into_owned()
}

fn json_response(status: u16, body: &Value) -> Response<std::io::Cursor<Vec<u8>>> {
    let bytes = serde_json::to_vec(body).unwrap_or_else(|_| b"{}".to_vec());
    let ct =
        Header::from_bytes(&b"Content-Type"[..], &b"application/json; charset=utf-8"[..]).unwrap();
    let cc = Header::from_bytes(&b"Cache-Control"[..], &b"no-store"[..]).unwrap();
    Response::from_data(bytes)
        .with_status_code(StatusCode(status))
        .with_header(ct)
        .with_header(cc)
}

fn mime_for_path(path: &Path) -> &'static [u8] {
    match path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase()
        .as_str()
    {
        "html" => b"text/html; charset=utf-8",
        "js" | "mjs" => b"application/javascript; charset=utf-8",
        "css" => b"text/css; charset=utf-8",
        "json" => b"application/json; charset=utf-8",
        "svg" => b"image/svg+xml",
        "png" => b"image/png",
        "webp" => b"image/webp",
        "jpg" | "jpeg" => b"image/jpeg",
        "ico" => b"image/x-icon",
        _ => b"application/octet-stream",
    }
}

fn read_body_json(req: &mut Request) -> Value {
    let mut buf = String::new();
    let _ = req.as_reader().read_to_string(&mut buf);
    serde_json::from_str::<Value>(&buf).unwrap_or_else(|_| json!({}))
}

fn parse_opt_bool(s: Option<&String>) -> Option<bool> {
    match s.map(|x| x.trim().to_ascii_lowercase()).as_deref() {
        Some("1" | "true" | "yes" | "on") => Some(true),
        Some("0" | "false" | "no" | "off") => Some(false),
        _ => None,
    }
}

/// Pure-Rust FIPS 180-4 streaming SHA-256 for on-demand diagnostic executable identity verification.
/// Never invoked inside the HUD loop or `/api/health`.
fn sha256_file_upper_hex(path: &Path) -> Result<(u64, String), String> {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
        0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
        0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
        0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
        0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
        0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
        0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
        0xc67178f2,
    ];
    let mut state: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
        0x5be0cd19,
    ];
    let compress = |st: &mut [u32; 8], block: &[u8; 64]| {
        let mut w = [0u32; 64];
        for i in 0..16 {
            let b = i * 4;
            w[i] = u32::from_be_bytes([block[b], block[b + 1], block[b + 2], block[b + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h) =
            (st[0], st[1], st[2], st[3], st[4], st[5], st[6], st[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = h
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            h = g;
            g = f;
            f = e;
            e = d.wrapping_add(t1);
            d = c;
            c = b;
            b = a;
            a = t1.wrapping_add(t2);
        }
        st[0] = st[0].wrapping_add(a);
        st[1] = st[1].wrapping_add(b);
        st[2] = st[2].wrapping_add(c);
        st[3] = st[3].wrapping_add(d);
        st[4] = st[4].wrapping_add(e);
        st[5] = st[5].wrapping_add(f);
        st[6] = st[6].wrapping_add(g);
        st[7] = st[7].wrapping_add(h);
    };

    let mut file = fs::File::open(path).map_err(|e| format!("open failed: {e}"))?;
    let mut total_bytes: u64 = 0;
    let mut rem = Vec::with_capacity(128);
    let mut chunk = vec![0u8; 65536];
    loop {
        let n = file.read(&mut chunk).map_err(|e| format!("read failed: {e}"))?;
        if n == 0 {
            break;
        }
        total_bytes += n as u64;
        rem.extend_from_slice(&chunk[..n]);
        let full_blocks = rem.len() / 64;
        for bi in 0..full_blocks {
            let mut blk = [0u8; 64];
            blk.copy_from_slice(&rem[bi * 64..(bi + 1) * 64]);
            compress(&mut state, &blk);
        }
        if full_blocks > 0 {
            rem.drain(0..full_blocks * 64);
        }
    }
    rem.push(0x80);
    while (rem.len() % 64) != 56 {
        rem.push(0x00);
    }
    rem.extend_from_slice(&(total_bytes * 8).to_be_bytes());
    for bi in 0..(rem.len() / 64) {
        let mut blk = [0u8; 64];
        blk.copy_from_slice(&rem[bi * 64..(bi + 1) * 64]);
        compress(&mut state, &blk);
    }
    let mut hex = String::with_capacity(64);
    for word in state {
        use std::fmt::Write as _;
        let _ = write!(&mut hex, "{word:08X}");
    }
    Ok((total_bytes, hex))
}

fn parse_semver_tuple_and_channel(raw: &str) -> Option<((u64, u64, u64), String)> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return None;
    }
    let no_v = trimmed
        .strip_prefix('v')
        .or_else(|| trimmed.strip_prefix('V'))
        .unwrap_or(trimmed);
    let (num_part, channel) = match no_v.split_once('-') {
        Some((n, ch)) => (n.trim(), ch.trim().to_ascii_lowercase()),
        None => (no_v.trim(), String::new()),
    };
    let segs: Vec<&str> = num_part.split('.').collect();
    if segs.len() != 3 {
        return None;
    }
    let maj = segs[0].parse::<u64>().ok()?;
    let min = segs[1].parse::<u64>().ok()?;
    let pat = segs[2].parse::<u64>().ok()?;
    Some(((maj, min, pat), channel))
}

fn extract_remote_build_meta(release_body: &str) -> (Option<String>, Option<String>) {
    let mut remote_bid: Option<String> = None;
    let mut remote_sha: Option<String> = None;
    for line in release_body.lines() {
        let low = line.to_ascii_lowercase();
        if remote_bid.is_none() {
            if let Some(pos) = low.find("release_build_id") {
                let after = line[pos + "release_build_id".len()..]
                    .trim_start_matches(|c: char| matches!(c, ':' | '=' | ' ' | '"' | '`'));
                let tok: String = after
                    .chars()
                    .take_while(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
                    .collect();
                if tok.len() >= 6 {
                    remote_bid = Some(tok);
                }
            }
        }
        if remote_sha.is_none() && (low.contains("playassistant.exe") || low.contains("exe_sha256")) {
            for word in line.split(|c: char| !c.is_ascii_hexdigit()) {
                if word.len() == 64 {
                    remote_sha = Some(word.to_ascii_uppercase());
                    break;
                }
            }
        }
    }
    (remote_bid, remote_sha)
}

fn evaluate_remote_update_status(
    cur_ver: &str,
    cur_build_id: &str,
    cur_exe_sha: Option<&str>,
    remote_tag: &str,
    remote_url: &str,
    remote_build_id: Option<&str>,
    remote_exe_sha: Option<&str>,
    ui_lang: &str,
) -> Value {
    let Some((cur_sem, cur_chan)) = parse_semver_tuple_and_channel(cur_ver) else {
        return json!({
            "ok": false,
            "status": "invalid_local_version",
            "current_version": cur_ver,
            "release_build_id": cur_build_id,
            "update_available": false,
            "repair_available": false,
        });
    };
    let Some((rem_sem, rem_chan)) = parse_semver_tuple_and_channel(remote_tag) else {
        let msg = match ui_lang {
            "en" => format!("Unrecognized remote release tag ({remote_tag})."),
            "zh" => format!("无法解析远程版本号（{remote_tag}）。"),
            "ja" => format!("リモートのバージョンタグを認識できません（{remote_tag}）。"),
            _ => format!("원격 릴리즈 태그 형식을 확인할 수 없습니다 ({remote_tag})."),
        };
        return json!({
            "ok": false,
            "status": "invalid_remote_tag",
            "current_version": cur_ver,
            "current_channel": cur_chan,
            "release_build_id": cur_build_id,
            "latest_tag": remote_tag,
            "update_available": false,
            "repair_available": false,
            "release_url": remote_url,
            "message": msg,
        });
    };

    if rem_sem > cur_sem {
        let msg = match ui_lang {
            "en" => format!("New release ({remote_tag}) available! (Current v{cur_ver})"),
            "zh" => format!("发现新版本（{remote_tag}）！（当前 v{cur_ver}）"),
            "ja" => format!("新しい配布版（{remote_tag}）があります！（現在 v{cur_ver}）"),
            _ => format!("새 배포 버전({remote_tag})이 있습니다! (현재 v{cur_ver})"),
        };
        return json!({
            "ok": true,
            "status": "update_available",
            "current_version": cur_ver,
            "current_channel": cur_chan,
            "remote_channel": rem_chan,
            "release_build_id": cur_build_id,
            "latest_tag": remote_tag,
            "update_available": true,
            "repair_available": false,
            "release_url": remote_url,
            "message": msg,
        });
    }

    if rem_sem < cur_sem {
        let msg = match ui_lang {
            "en" => format!("Current local build (v{cur_ver}) is newer than remote ({remote_tag})."),
            "zh" => format!("当前本地版本（v{cur_ver}）高于远程版本（{remote_tag}）。"),
            "ja" => format!("現在のローカル版（v{cur_ver}）はリモート公開版（{remote_tag}）より新しいです。"),
            _ => format!("현재 실행 중인 버전(v{cur_ver})이 원격 공개 버전({remote_tag})보다 높습니다."),
        };
        return json!({
            "ok": true,
            "status": "ahead_of_remote",
            "current_version": cur_ver,
            "current_channel": cur_chan,
            "remote_channel": rem_chan,
            "release_build_id": cur_build_id,
            "latest_tag": remote_tag,
            "update_available": false,
            "repair_available": false,
            "release_url": remote_url,
            "message": msg,
        });
    }

    // Exact same numeric semver (`rem_sem == cur_sem`): verify build identity / SHA-256!
    let sha_cmp = match (
        cur_exe_sha.map(str::trim).filter(|s| !s.is_empty()),
        remote_exe_sha.map(str::trim).filter(|s| !s.is_empty()),
    ) {
        (Some(cs), Some(rs)) => Some(cs.eq_ignore_ascii_case(rs)),
        _ => None,
    };
    let bid_cmp = match (
        cur_build_id.trim(),
        remote_build_id.map(str::trim).filter(|s| !s.is_empty()),
    ) {
        (cb, Some(rb)) if !cb.is_empty() => Some(cb == rb),
        _ => None,
    };

    match sha_cmp.or(bid_cmp) {
        Some(true) => {
            let msg = match ui_lang {
                "en" => format!("Up to date and build identity verified (v{cur_ver})."),
                "zh" => format!("当前已是最新版本且构建标识一致（v{cur_ver}）。"),
                "ja" => format!("最新バージョン・同一ビルド確認済みです（v{cur_ver}）。"),
                _ => format!("현재 최신 버전(v{cur_ver})이며 동일 빌드가 확인되었습니다."),
            };
            json!({
                "ok": true,
                "status": "up_to_date_verified",
                "current_version": cur_ver,
                "current_channel": cur_chan,
                "remote_channel": rem_chan,
                "release_build_id": cur_build_id,
                "remote_build_id": remote_build_id,
                "remote_exe_sha256": remote_exe_sha,
                "latest_tag": remote_tag,
                "update_available": false,
                "repair_available": false,
                "release_url": remote_url,
                "message": msg,
            })
        }
        Some(false) => {
            let msg = match ui_lang {
                "en" => format!("Different build detected for v{cur_ver} · Repair install available."),
                "zh" => format!("检测到同版本号不同构建（v{cur_ver}）· 可进行修复安装。"),
                "ja" => format!("同一バージョンで別ビルドを確認（v{cur_ver}）・修復インストール可能"),
                _ => format!("다른 빌드 확인 · 복구 설치 가능 (v{cur_ver})"),
            };
            json!({
                "ok": true,
                "status": "same_version_different_build",
                "current_version": cur_ver,
                "current_channel": cur_chan,
                "remote_channel": rem_chan,
                "release_build_id": cur_build_id,
                "remote_build_id": remote_build_id,
                "remote_exe_sha256": remote_exe_sha,
                "latest_tag": remote_tag,
                "update_available": false,
                "repair_available": true,
                "release_url": remote_url,
                "message": msg,
            })
        }
        None => {
            let msg = match ui_lang {
                "en" => format!("Same version (v{cur_ver}) · Remote build identity unverified."),
                "zh" => format!("版本号相同（v{cur_ver}）· 无法核对构建标识"),
                "ja" => format!("バージョン同一（v{cur_ver}）・ビルド確認不可"),
                _ => format!("버전 동일 · 빌드 확인 불가 (v{cur_ver})"),
            };
            json!({
                "ok": true,
                "status": "same_version_build_unverified",
                "current_version": cur_ver,
                "current_channel": cur_chan,
                "remote_channel": rem_chan,
                "release_build_id": cur_build_id,
                "latest_tag": remote_tag,
                "update_available": false,
                "repair_available": false,
                "release_url": remote_url,
                "message": msg,
            })
        }
    }
}

type TileWaiterMap = HashMap<PathBuf, Vec<mpsc::Sender<Result<Vec<u8>, ()>>>>;

static INFLIGHT_TILE_WAITERS: OnceLock<Mutex<TileWaiterMap>> = OnceLock::new();

fn inflight_tile_waiters() -> &'static Mutex<TileWaiterMap> {
    INFLIGHT_TILE_WAITERS.get_or_init(|| Mutex::new(HashMap::new()))
}

/// Worker-thread dungeon WebP tile validator, coalescer, and atomic disk cache updater (`P1-5`):
/// - Never called under `store.lock()` or on the HUD loop.
/// - Validates both local cached tiles and upstream bytes via full WebP pixel decode (`<= 4 MB`, `16..=2048 px`).
/// - On `?retry=...` (`force_retry == true`), bypasses local disk cache for that single tile,
///   but preserves any prior valid cached file on disk if upstream fetch/decode fails!
fn resolve_dungeon_tile_bytes_with_fetcher<F>(
    cache_path: &Path,
    upstream_url: &str,
    force_retry: bool,
    fetcher: F,
) -> Result<Vec<u8>, ()>
where
    F: FnOnce(&str) -> Result<(u16, Vec<u8>), String>,
{
    const MAX_TILE_BYTES: u64 = 4 * 1024 * 1024;
    let mut prior_local_valid = false;
    if !force_retry {
        if check_cached_tile_validation(cache_path) == Some(true) {
            if let Ok(meta) = fs::metadata(cache_path) {
                if meta.is_file() && (30..=MAX_TILE_BYTES).contains(&meta.len()) {
                    if let Ok(bytes) = fs::read(cache_path) {
                        return Ok(bytes);
                    }
                }
            }
            invalidate_cached_tile_validation(cache_path);
        }
        if let Ok(meta) = fs::metadata(cache_path) {
            if meta.is_file() {
                if (30..=MAX_TILE_BYTES).contains(&meta.len()) {
                    if let Ok(bytes) = fs::read(cache_path) {
                        if pa_vision::decode_validate_webp_tile(&bytes).is_ok() {
                            record_cached_tile_validation(cache_path, true);
                            return Ok(bytes);
                        }
                    }
                }
                record_cached_tile_validation(cache_path, false);
            }
        }
    } else if let Ok(meta) = fs::metadata(cache_path) {
        if meta.is_file() {
            if check_cached_tile_validation(cache_path) == Some(true) {
                prior_local_valid = true;
            } else if (30..=MAX_TILE_BYTES).contains(&meta.len()) {
                if let Ok(bytes) = fs::read(cache_path) {
                    if pa_vision::decode_validate_webp_tile(&bytes).is_ok() {
                        record_cached_tile_validation(cache_path, true);
                        prior_local_valid = true;
                    } else {
                        record_cached_tile_validation(cache_path, false);
                    }
                }
            } else {
                record_cached_tile_validation(cache_path, false);
            }
        }
    }

    // Per-tile-key in-flight request coalescing: if another worker is already fetching this exact tile,
    // wait on its result instead of issuing duplicate upstream requests or racing temp-file swaps!
    let waiter_rx = {
        let mut map = inflight_tile_waiters().lock().unwrap();
        if let Some(waiters) = map.get_mut(cache_path) {
            let (tx, rx) = mpsc::channel();
            waiters.push(tx);
            Some(rx)
        } else {
            map.insert(cache_path.to_path_buf(), Vec::new());
            None
        }
    };
    if let Some(rx) = waiter_rx {
        return rx
            .recv_timeout(std::time::Duration::from_secs(12))
            .unwrap_or(Err(()));
    }

    let result: Result<Vec<u8>, ()> = match fetcher(upstream_url) {
        Ok((200, bytes))
            if (bytes.len() as u64) <= MAX_TILE_BYTES
                && pa_vision::decode_validate_webp_tile(&bytes).is_ok() =>
        {
            if let Some(parent) = cache_path.parent() {
                let _ = fs::create_dir_all(parent);
            }
            static TILE_TMP_SEQ: AtomicU64 = AtomicU64::new(1);
            let seq_id = TILE_TMP_SEQ.fetch_add(1, Ordering::Relaxed);
            let tmp = cache_path.with_extension(format!("tmp.{}.{}", std::process::id(), seq_id));
            if fs::write(&tmp, &bytes).is_ok() {
                if fs::rename(&tmp, cache_path).is_ok() {
                    record_cached_tile_validation(cache_path, true);
                } else {
                    let _ = fs::remove_file(&tmp);
                }
            }
            Ok(bytes)
        }
        _ => {
            if !prior_local_valid && cache_path.is_file() {
                record_cached_tile_validation(cache_path, false);
            }
            Err(())
        }
    };

    if let Ok(mut map) = inflight_tile_waiters().lock() {
        if let Some(waiters) = map.remove(cache_path) {
            for tx in waiters {
                let _ = tx.send(result.clone());
            }
        }
    }
    result
}

pub fn spawn_http_server(
    port: u16,
    store: Arc<Mutex<NativeStore>>,
    overlay: Arc<SharedOverlayState>,
    on_quit: Arc<dyn Fn() + Send + Sync>,
) -> Result<(u16, thread::JoinHandle<()>), String> {
    let server = Arc::new(
        Server::http(("127.0.0.1", port))
            .or_else(|_| Server::http(("127.0.0.1", 0)))
            .map_err(|e| format!("Failed to bind 127.0.0.1 HTTP server: {e}"))?,
    );
    let bound_port = server
        .server_addr()
        .to_ip()
        .map(|a| a.port())
        .unwrap_or(port);

    // Pre-cache static `web_ui/` directory & initial `/api/health` JSON snapshot so static asset requests
    // NEVER touch `store.lock()` and `/api/health` 3s polls NEVER stall behind slow import/sync operations!
    let (web_dir, initial_health) = {
        let mut st = store.lock().unwrap();
        st.sync_if_external_changed();
        (st.workspace_root.join("web_ui"), st.build_health_json())
    };
    let canon_web_base: Option<PathBuf> = web_dir.canonicalize().ok();
    let health_snapshot: Arc<RwLock<Value>> = Arc::new(RwLock::new(initial_health));

    let tile_fetch_inflight = Arc::new(AtomicUsize::new(0));
    let mut peer_handles: Vec<thread::JoinHandle<()>> = Vec::with_capacity(3);
    let mut primary_handle: Option<thread::JoinHandle<()>> = None;
    for worker_idx in (0..4usize).rev() {
        let srv = Arc::clone(&server);
        let store = Arc::clone(&store);
        let overlay = Arc::clone(&overlay);
        let on_quit = Arc::clone(&on_quit);
        let web_dir = web_dir.clone();
        let canon_web_base = canon_web_base.clone();
        let health_snapshot = Arc::clone(&health_snapshot);
        let tile_fetch_inflight = Arc::clone(&tile_fetch_inflight);
        let join_peers = if worker_idx == 0 {
            std::mem::take(&mut peer_handles)
        } else {
            Vec::new()
        };
        let h = thread::Builder::new()
            .name(format!("pa-native-http-{worker_idx}"))
            .spawn(move || {
                while !overlay.stop.load(Ordering::Acquire) {
                    let mut req = match srv.recv_timeout(std::time::Duration::from_millis(120)) {
                        Ok(Some(r)) => r,
                        Ok(None) | Err(_) => continue,
                    };
                    if overlay.stop.load(Ordering::Acquire) {
                        break;
                    }
                    let full_url = req.url().to_string();
                    let mut parts = full_url.splitn(2, '?');
                    let path = parts.next().unwrap_or("/");
                    let qmap = parse_query(parts.next());
                    let method = req.method().clone();

                    // Static `web_ui/` files (100% Lock-Free: Disk dev override -> Embedded single-file EXE RAM fallback!)
                    if !path.starts_with("/api/") {
                        let rel = path.trim_start_matches('/');
                        let rel_clean = if rel.is_empty() { "index.html" } else { rel };
                        if let Some(ref cbase) = canon_web_base {
                            let target = web_dir.join(rel_clean);
                            if let Ok(canon_file) = target.canonicalize() {
                                if canon_file.starts_with(cbase) && canon_file.is_file() {
                                    if let Ok(bytes) = fs::read(&canon_file) {
                                        let ct = Header::from_bytes(
                                            &b"Content-Type"[..],
                                            mime_for_path(&canon_file),
                                        )
                                        .unwrap();
                                        let _ =
                                            req.respond(Response::from_data(bytes).with_header(ct));
                                        continue;
                                    }
                                }
                            }
                        }
                        let emb_key = format!("web_ui/{rel_clean}");
                        if let Some(bytes) = get_embedded_asset(&emb_key) {
                            let ct = Header::from_bytes(
                                &b"Content-Type"[..],
                                mime_for_path(Path::new(rel_clean)),
                            )
                            .unwrap();
                            let _ =
                                req.respond(Response::from_data(bytes.to_vec()).with_header(ct));
                            continue;
                        }
                        let _ = req.respond(
                            Response::from_string("Not Found").with_status_code(StatusCode(404)),
                        );
                        continue;
                    }

                    // Non-blocking `/api/health` fast path: updates snapshot whenever `store` mutex is uncontended,
                    // and serves cached snapshot in `< 0.02ms` when another worker holds `store.lock()`!
                    if method == Method::Get && path == "/api/health" {
                        let payload = if let Ok(mut st) = store.try_lock() {
                            st.sync_if_external_changed();
                            let fresh = st.build_health_json();
                            if let Ok(mut w) = health_snapshot.write() {
                                *w = fresh.clone();
                            }
                            fresh
                        } else {
                            health_snapshot
                                .read()
                                .map(|r| r.clone())
                                .unwrap_or_else(|_| json!({"status": "ok"}))
                        };
                        let _ = req.respond(json_response(200, &payload));
                        continue;
                    }

                // Same-Origin CSP-Safe Offline-Caching Floor Tile Proxy
                // (`/api/maps/<id>/floors/<floor_id>/tile/<z>/<x>_<y>.webp`)
                if method == Method::Get
                    && path.starts_with("/api/maps/")
                    && path.contains("/floors/")
                    && path.contains("/tile/")
                {
                    let segs: Vec<&str> = path.split('/').collect();
                    // ["", "api", "maps", mid, "floors", fid, "tile", z_str, "x_y.webp"]
                    if segs.len() >= 9 {
                        let mid = url_decode(segs[3]);
                        let fid = url_decode(segs[5]);
                        let z_opt = segs[7].parse::<i64>().ok();
                        let stem = segs[8].trim_end_matches(".webp").trim_end_matches(".png");
                        let xy_opt = stem.split_once('_').and_then(|(xs, ys)| {
                            Some((xs.parse::<i64>().ok()?, ys.parse::<i64>().ok()?))
                        });
                        if let (Some(z), Some((x, y))) = (z_opt, xy_opt) {
                            let spec_opt = {
                                let st = store.lock().unwrap();
                                st.resolve_dungeon_tile_spec(&mid, &fid, z, x, y)
                            };
                            if let Some((cache_path, raw_upstream_url)) = spec_opt {
                                let upstream_url = std::env::var("PA_TEST_TILE_UPSTREAM_ORIGIN")
                                    .ok()
                                    .map(|s| s.trim().trim_end_matches('/').to_string())
                                    .filter(|s| s.starts_with("http://127.0.0.1:"))
                                    .and_then(|origin| {
                                        let idx = raw_upstream_url.find("://")?;
                                        let rest = &raw_upstream_url[idx + 3..];
                                        let slash = rest.find('/')?;
                                        Some(format!("{origin}{}", &rest[slash..]))
                                    })
                                    .unwrap_or(raw_upstream_url);
                                let force_retry = qmap.contains_key("retry");
                                // Lock-free fast path ONLY when the tile has ALREADY passed full WebP decode
                                // on the current `(len, mtime)` and `!force_retry`!
                                if !force_retry && check_cached_tile_validation(&cache_path) == Some(true) {
                                    if let Ok(bytes) = fs::read(&cache_path) {
                                        if bytes.len() >= 30 && bytes.len() <= 4 * 1024 * 1024 {
                                            let ct = Header::from_bytes(
                                                &b"Content-Type"[..],
                                                &b"image/webp"[..],
                                            )
                                            .unwrap();
                                            let cc = Header::from_bytes(
                                                &b"Cache-Control"[..],
                                                &b"public, max-age=604800"[..],
                                            )
                                            .unwrap();
                                            let _ = req.respond(
                                                Response::from_data(bytes)
                                                    .with_header(ct)
                                                    .with_header(cc),
                                            );
                                            continue;
                                        }
                                    }
                                    invalidate_cached_tile_validation(&cache_path);
                                }
                                // Offload local WebP decode verification / upstream recovery + coalescing to tile worker (`<= 24`)
                                let prev = tile_fetch_inflight.fetch_add(1, Ordering::AcqRel);
                                if prev < 24 {
                                    let inflight = Arc::clone(&tile_fetch_inflight);
                                    let ua = format!("PlayAssistant/{ENGINE_VERSION} (local-tile-cache)");
                                    let _ = thread::Builder::new()
                                        .name("pa-tile-fetch".into())
                                        .spawn(move || {
                                            struct Guard(Arc<AtomicUsize>);
                                            impl Drop for Guard {
                                                fn drop(&mut self) {
                                                    self.0.fetch_sub(1, Ordering::AcqRel);
                                                }
                                            }
                                            let _g = Guard(inflight);
                                            match resolve_dungeon_tile_bytes_with_fetcher(
                                                &cache_path,
                                                &upstream_url,
                                                force_retry,
                                                |url| winhttp_get_bytes(url, &ua, 10_000),
                                            ) {
                                                Ok(bytes) => {
                                                    let ct = Header::from_bytes(
                                                        &b"Content-Type"[..],
                                                        &b"image/webp"[..],
                                                    )
                                                    .unwrap();
                                                    let cc_val: &[u8] = if force_retry {
                                                        &b"no-cache, max-age=604800"[..]
                                                    } else {
                                                        &b"public, max-age=604800"[..]
                                                    };
                                                    let cc = Header::from_bytes(
                                                        &b"Cache-Control"[..],
                                                        cc_val,
                                                    )
                                                    .unwrap();
                                                    let _ = req.respond(
                                                        Response::from_data(bytes)
                                                            .with_header(ct)
                                                            .with_header(cc),
                                                    );
                                                }
                                                Err(()) => {
                                                    let cc = Header::from_bytes(
                                                        &b"Cache-Control"[..],
                                                        &b"no-store"[..],
                                                    )
                                                    .unwrap();
                                                    let _ = req.respond(
                                                        Response::from_string("Tile unavailable")
                                                            .with_status_code(StatusCode(502))
                                                            .with_header(cc),
                                                    );
                                                }
                                            }
                                        });
                                    continue;
                                } else {
                                    tile_fetch_inflight.fetch_sub(1, Ordering::AcqRel);
                                    let cc = Header::from_bytes(
                                        &b"Cache-Control"[..],
                                        &b"no-store"[..],
                                    )
                                    .unwrap();
                                    let _ = req.respond(
                                        Response::from_string("Busy")
                                            .with_status_code(StatusCode(503))
                                            .with_header(cc),
                                    );
                                    continue;
                                }
                            }
                        }
                    }
                    let _ = req.respond(
                        Response::from_string("Not Found").with_status_code(StatusCode(404)),
                    );
                    continue;
                }

                // Map Floor Overlay PNG/WebP binary route (`/api/maps/<id>/floors/<floor_id>/image`)
                if method == Method::Get
                    && path.starts_with("/api/maps/")
                    && path.contains("/floors/")
                    && path.ends_with("/image")
                {
                    let segs: Vec<&str> = path.split('/').collect();
                    if segs.len() >= 7 {
                        let mid = url_decode(segs[3]);
                        let fid = url_decode(segs[5]);
                        let img_opt = {
                            let st = store.lock().unwrap();
                            st.resolve_map_floor_image_path(&mid, &fid)
                        };
                        if let Some(img_path) = img_opt {
                            if let Ok(bytes) = fs::read(&img_path) {
                                let ct = Header::from_bytes(
                                    &b"Content-Type"[..],
                                    mime_for_path(&img_path),
                                )
                                .unwrap();
                                let _ = req.respond(Response::from_data(bytes).with_header(ct));
                                continue;
                            }
                        }
                    }
                    let _ = req.respond(json_response(404, &json!({"error": "층 지도 이미지 없음"})));
                    continue;
                }

                // Map image binary route (`/api/maps/<id>/image`) — disk override -> materialized embedded -> direct RAM
                if method == Method::Get && path.starts_with("/api/maps/") && path.ends_with("/image")
                {
                    let segs: Vec<&str> = path.split('/').collect();
                    if segs.len() >= 5 {
                        let mid = url_decode(segs[3]);
                        let (img_opt, emb_opt) = {
                            let st = store.lock().unwrap();
                            (
                                st.resolve_map_image_path(&mid),
                                st.get_embedded_map_image_bytes(&mid),
                            )
                        };
                        let cc = Header::from_bytes(
                            &b"Cache-Control"[..],
                            &b"public, max-age=86400"[..],
                        )
                        .unwrap();
                        if let Some(img_path) = img_opt {
                            if let Ok(bytes) = fs::read(&img_path) {
                                if pa_db::is_valid_raster_image_bytes(&bytes) {
                                    let ct = Header::from_bytes(
                                        &b"Content-Type"[..],
                                        mime_for_path(&img_path),
                                    )
                                    .unwrap();
                                    let _ = req.respond(
                                        Response::from_data(bytes).with_header(ct).with_header(cc),
                                    );
                                    continue;
                                }
                            }
                        }
                        if let Some((bytes, mime)) = emb_opt {
                            let ct = Header::from_bytes(&b"Content-Type"[..], mime).unwrap();
                            let _ = req.respond(
                                Response::from_data(bytes.to_vec())
                                    .with_header(ct)
                                    .with_header(cc),
                            );
                            continue;
                        }
                    }
                    let _ = req.respond(json_response(404, &json!({"error": "지도 이미지 없음"})));
                    continue;
                }

                let body_val = if matches!(
                    method,
                    Method::Post | Method::Patch | Method::Put | Method::Delete
                ) {
                    read_body_json(&mut req)
                } else {
                    Value::Null
                };

                let (status, payload) =
                    dispatch_api(&method, path, &qmap, &body_val, &store, &overlay, &on_quit);
                if method != Method::Get {
                    if let Ok(st) = store.try_lock() {
                        if let Ok(mut w) = health_snapshot.write() {
                            *w = st.build_health_json();
                        }
                    }
                }
                let _ = req.respond(json_response(status, &payload));

                if path == "/api/system/shutdown" && method == Method::Post {
                    overlay.stop.store(true, Ordering::Release);
                    for _ in 0..8 {
                        srv.unblock();
                    }
                    break;
                }
            }
                for ph in join_peers {
                    let _ = ph.join();
                }
            })
            .map_err(|e| format!("Failed to spawn HTTP worker {worker_idx}: {e}"))?;
        if worker_idx == 0 {
            primary_handle = Some(h);
        } else {
            peer_handles.push(h);
        }
    }

    Ok((bound_port, primary_handle.expect("worker 0 spawned")))
}

pub(crate) fn dispatch_api(
    method: &Method,
    path: &str,
    q: &HashMap<String, String>,
    body: &Value,
    store: &Arc<Mutex<NativeStore>>,
    overlay: &Arc<SharedOverlayState>,
    on_quit: &Arc<dyn Fn() + Send + Sync>,
) -> (u16, Value) {
    match (method, path) {
        // ---------------------------------------------------------------------
        // Core Health / Summary / Profiles / Items / Briefing
        // ---------------------------------------------------------------------
        (&Method::Get, "/api/health") => {
            let mut st = store.lock().unwrap();
            st.sync_if_external_changed();
            (200, st.build_health_json())
        }
        (&Method::Get, "/api/summary") => {
            let mut st = store.lock().unwrap();
            st.sync_if_external_changed();
            let evals = st.evaluate_all_items();
            let needed = evals.values().filter(|e| e.active_quest_missing > 0).count();
            let uncertain = evals.values().filter(|e| e.active_quest_unknown).count();
            let future = evals.values().filter(|e| e.future_quest_missing > 0).count();
            let valuable = evals.values().filter(|e| e.tier == "valuable").count();
            let pid = st.active_profile().profile_id;
            let act_q: i64 = st
                .conn
                .query_row(
                    "SELECT COUNT(*) FROM HA_UserQuestProgress WHERE profile_id=?1 AND status IN ('in_progress', 'pinned', 'satisfied', 'ready_to_turn_in')",
                    params![pid],
                    |r| r.get(0),
                )
                .unwrap_or(0);
            (
                200,
                json!({
                    "profile": st.active_profile(),
                    "total_items": st.total_active_items(),
                    "needed_count": needed,
                    "future_count": future,
                    "valuable_count": valuable,
                    "quests": { "active": act_q, "active_count": act_q },
                    "decision_counts": {
                        "essential": needed,
                        "quest": uncertain,
                        "valuable": valuable,
                    }
                }),
            )
        }
        (&Method::Get, "/api/profiles") => {
            let st = store.lock().unwrap();
            let act = st.active_profile();
            (
                200,
                json!({
                    "active_profile_id": act.profile_id,
                    "active": act,
                    "profiles": st.list_profiles(),
                }),
            )
        }
        (&Method::Post, "/api/profiles") => {
            let mut st = store.lock().unwrap();
            let name = body.get("profile_name").and_then(Value::as_str).unwrap_or("");
            let ck = body
                .get("character_key")
                .and_then(Value::as_str)
                .unwrap_or(&st.spec.rules.default_character_key)
                .to_string();
            let lvl = body
                .get("character_level")
                .and_then(Value::as_i64)
                .unwrap_or(1);
            match st.create_profile(name, &ck, lvl) {
                Ok(p) => (
                    200,
                    json!({
                        "ok": true,
                        "active_profile_id": p.profile_id,
                        "active": p,
                        "profiles": st.list_profiles(),
                    }),
                ),
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/profiles/switch") => {
            let mut st = store.lock().unwrap();
            let pid = body.get("profile_id").and_then(Value::as_i64).unwrap_or(1);
            match st.switch_profile(pid) {
                Ok(p) => {
                    overlay.reload_templates.store(true, Ordering::Release);
                    (
                        200,
                        json!({
                            "ok": true,
                            "active_profile_id": p.profile_id,
                            "active": p,
                            "profiles": st.list_profiles(),
                        }),
                    )
                }
                Err(e) => (404, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/profiles/delete") => {
            let mut st = store.lock().unwrap();
            let pid = body.get("profile_id").and_then(Value::as_i64).unwrap_or(0);
            match st.delete_profile(pid) {
                Ok(p) => {
                    overlay.reload_templates.store(true, Ordering::Release);
                    (
                        200,
                        json!({
                            "ok": true,
                            "deleted_profile_id": pid,
                            "active_profile_id": p.profile_id,
                            "active": p,
                            "profiles": st.list_profiles(),
                        }),
                    )
                }
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Get, "/api/categories") => {
            let st = store.lock().unwrap();
            let mut cats: Vec<String> = Vec::new();
            if let Ok(mut stmt) = st.conn.prepare(
                "SELECT DISTINCT category FROM items WHERE active=1 AND category!='' ORDER BY category",
            ) {
                if let Ok(rows) = stmt.query_map([], |r| r.get::<_, String>(0)) {
                    cats.extend(rows.flatten());
                }
            }
            (200, json!({"categories": cats}))
        }
        (&Method::Get, "/api/items") => {
            let mut st = store.lock().unwrap();
            st.sync_if_external_changed();
            let search = q.get("q").map(String::as_str).unwrap_or("");
            let cat = q.get("category").map(String::as_str).unwrap_or("");
            let mac = q.get("macro").map(String::as_str).unwrap_or("");
            let lim = q
                .get("limit")
                .and_then(|s| s.parse::<usize>().ok())
                .unwrap_or(180);
            let off = q
                .get("offset")
                .and_then(|s| s.parse::<usize>().ok())
                .unwrap_or(0);
            (200, st.build_items_paged_json(search, cat, mac, lim, off))
        }
        (&Method::Get, "/api/equipment") => {
            let mut st = store.lock().unwrap();
            st.sync_if_external_changed();
            let search = q.get("q").map(String::as_str).unwrap_or("");
            let cat = q.get("category").map(String::as_str).unwrap_or("Weapons");
            let lim = q
                .get("limit")
                .and_then(|s| s.parse::<usize>().ok())
                .unwrap_or(250);
            let off = q
                .get("offset")
                .and_then(|s| s.parse::<usize>().ok())
                .unwrap_or(0);
            (200, st.build_items_paged_json(search, cat, "", lim, off))
        }
        (&Method::Get, "/api/briefing") => {
            let mut st = store.lock().unwrap();
            if !st.spec.supports("maps") {
                return (
                    403,
                    json!({
                        "error": format!("현재 게임 팩('{}')은 원정 지도 브리핑을 지원하지 않습니다.", st.spec.display_name),
                        "supported": false,
                        "capability": "maps",
                    }),
                );
            }
            st.sync_if_external_changed();
            (200, st.build_briefing_json())
        }

        (&Method::Get, "/api/traders/reputation") => {
            let st = store.lock().unwrap();
            (200, st.build_trader_reputations_json())
        }
        (&Method::Post, "/api/traders/reputation")
        | (&Method::Patch, "/api/traders/reputation") => {
            let st = store.lock().unwrap();
            let pid = st.active_profile().profile_id;
            let mut updates: HashMap<String, i64> = HashMap::new();
            if let Some(ranks_obj) = body.get("ranks").and_then(Value::as_object) {
                for (tid, rv) in ranks_obj {
                    if let Some(r) = rv.as_i64() {
                        updates.insert(tid.clone(), r);
                    }
                }
            }
            if let (Some(tid), Some(rk)) = (
                body.get("trader_id").and_then(Value::as_str),
                body.get("rank").and_then(Value::as_i64),
            ) {
                if !tid.trim().is_empty() {
                    updates.insert(tid.trim().to_string(), rk);
                }
            }
            let pref_opt = body.get("preferred_trader").and_then(Value::as_str);
            let updated = st.set_trader_reputations(pid, &updates, pref_opt);
            overlay.reload_templates.store(true, Ordering::Release);
            (200, updated)
        }

        // ---------------------------------------------------------------------
        // Quests (`GET`, `PATCH/POST status`, `auto-sync`, `reset`, `undo`)
        // ---------------------------------------------------------------------
        (&Method::Get, "/api/quests") => {
            let st = store.lock().unwrap();
            let pid = st.active_profile().profile_id;
            let alias_to_canon = st.quest_alias_to_canonical_arc();
            let evals_arc = st.evaluate_all_items_arc();
            let dashboard_slim = q.get("view").map(String::as_str) == Some("dashboard");
            let mut progress_map: HashMap<String, (String, bool, String)> = HashMap::new();
            let mut raw_status_only: HashMap<String, String> = HashMap::new();
            if let Ok(mut stmt) = st.conn.prepare(
                "SELECT quest_id, status, manual_confirmed, updated_at
                 FROM HA_UserQuestProgress WHERE profile_id=?1",
            ) {
                if let Ok(rows) = stmt.query_map(params![pid], |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, i64>(2)? != 0,
                        r.get::<_, String>(3)?,
                    ))
                }) {
                    for (qid, st_s, mc, upd) in rows.flatten() {
                        let canon = alias_to_canon
                            .get(&normalize_lookup_key(&qid))
                            .cloned()
                            .unwrap_or_else(|| qid.clone());
                        raw_status_only.insert(canon.clone(), st_s.clone());
                        progress_map
                            .entry(canon)
                            .or_insert_with(|| (st_s.clone(), mc, upd.clone()));
                        progress_map.insert(qid, (st_s, mc, upd));
                    }
                }
            }
            let passed_preds = st.compute_passed_predecessors(&raw_status_only);

            let ui_lang = st.ui_language();
            // Build per-quest item requirements (`[{item_id, name, ko, en, zh, ja, name_ko, name_en, name_zh, name_ja, required_qty, owned_qty, missing_qty}]`)
            let mut reqs_by_qid: HashMap<String, Vec<Value>> = HashMap::new();
            for it in &st.cached_items {
                if it.parsed_quests.is_empty() {
                    continue;
                }
                let mut per_item_q: Vec<(String, i64)> = Vec::new();
                for (raw_qk, exp_req) in &it.parsed_quests {
                    let canon_q = alias_to_canon
                        .get(&normalize_lookup_key(raw_qk))
                        .cloned()
                        .unwrap_or_else(|| raw_qk.clone());
                    let rq = exp_req.unwrap_or(1).max(1);
                    if let Some(ex) = per_item_q.iter_mut().find(|(eq, _)| *eq == canon_q) {
                        ex.1 = ex.1.max(rq);
                    } else {
                        per_item_q.push((canon_q, rq));
                    }
                }
                let owned = evals_arc
                    .get(&it.id)
                    .map(|ev| {
                        ev.stash_qty.unwrap_or(0).max(0)
                            + ev.bag_qty.unwrap_or(0).max(0)
                            + ev.safe_pocket_qty.max(0)
                    })
                    .unwrap_or(0);
                let n_ko = if it.ko.is_empty() { &it.en } else { &it.ko };
                let n_disp = it.name_for_lang(&ui_lang);
                for (cq, rq) in per_item_q {
                    let req_val = if dashboard_slim {
                        json!({
                            "item_id": it.id,
                            "name": n_disp,
                            "required_qty": rq,
                            "owned_qty": owned,
                            "missing_qty": (rq - owned).max(0),
                        })
                    } else {
                        json!({
                            "item_id": it.id,
                            "name": n_disp,
                            "ko": n_ko,
                            "en": it.en,
                            "zh": it.zh,
                            "ja": it.ja,
                            "name_ko": n_ko,
                            "name_en": it.en,
                            "name_zh": it.zh,
                            "name_ja": it.ja,
                            "required_qty": rq,
                            "owned_qty": owned,
                            "missing_qty": (rq - owned).max(0),
                        })
                    };
                    reqs_by_qid.entry(cq).or_default().push(req_val);
                }
            }

            let group_labels = st
                .bundle
                .quest_chains
                .get("chain_group_labels")
                .and_then(Value::as_object);
            let tips_obj = st
                .bundle
                .quest_tips
                .get("tips_by_quest_id")
                .and_then(Value::as_object);
            let mut rows_out = Vec::new();
            let mut seen_qids: HashSet<String> = HashSet::new();

            if let Some(chains) = st
                .bundle
                .quest_chains
                .get("raw_chains")
                .and_then(Value::as_array)
            {
                for ch in chains {
                    let Some(qid) = ch.get("quest_id").and_then(Value::as_str) else {
                        continue;
                    };
                    seen_qids.insert(qid.to_string());
                    let (mut state_s, mc, upd) = progress_map
                        .get(qid)
                        .cloned()
                        .unwrap_or_else(|| ("reference_candidate".into(), false, String::new()));
                    let inferred_completed = !mc
                        && state_s != "excluded"
                        && state_s != "completed"
                        && passed_preds.contains(qid);
                    if inferred_completed {
                        state_s = "completed".into();
                    }
                    let cg = ch.get("chain_group").and_then(Value::as_str).unwrap_or("");
                    let cg_lbl_ko = group_labels
                        .and_then(|m| m.get(cg))
                        .and_then(Value::as_str)
                        .unwrap_or(cg);
                    let cg_lbl_disp = st.chain_group_label_for_lang(cg, cg_lbl_ko, &ui_lang);
                    let giver = ch.get("giver").and_then(Value::as_str).unwrap_or("");
                    let giver_disp = st.giver_for_lang(giver, &ui_lang);
                    let t_ko = ch
                        .get("title_ko_patch")
                        .and_then(Value::as_str)
                        .unwrap_or(qid);
                    let t_en = ch.get("title_en").and_then(Value::as_str).unwrap_or("");
                    let t_zh = ch.get("title_zh").and_then(Value::as_str).unwrap_or("");
                    let t_ja = ch.get("title_ja").and_then(Value::as_str).unwrap_or("");
                    let t_disp = {
                        let s = NativeStore::pick_json_lang_str(ch, "title", &ui_lang);
                        if s.is_empty() { t_ko } else { s }
                    };
                    let tip_ko = tips_obj
                        .and_then(|m| m.get(qid))
                        .and_then(Value::as_str)
                        .unwrap_or("");
                    let tip_disp = st.quest_tip_for_lang(qid, t_en, tip_ko, &ui_lang);
                    let sum_disp = NativeStore::pick_json_lang_str(ch, "summary", &ui_lang);
                    let cadence = if let (Some(s), Some(e)) = (qid.find('['), qid.find(']')) {
                        if e > s + 1 { &qid[s + 1..e] } else { "메인" }
                    } else {
                        "메인"
                    };
                    let cad_disp = st.cadence_for_lang(cadence, &ui_lang);
                    let cad_code = NativeStore::canonical_cadence_code(cadence, true);
                    let sum_ko = ch.get("summary_ko").and_then(Value::as_str).unwrap_or("");
                    let reqs = reqs_by_qid.remove(qid).unwrap_or_default();
                    if dashboard_slim {
                        rows_out.push(json!({
                            "key": qid,
                            "quest_key": qid,
                            "quest_id": qid,
                            "title": t_disp,
                            "giver": giver,
                            "giver_display": giver_disp,
                            "cadence": cadence,
                            "cadence_code": cad_code,
                            "cadence_display": cad_disp,
                            "chain_group": cg,
                            "chain_group_label": cg_lbl_disp,
                            "chain_order": ch.get("chain_order").and_then(Value::as_i64),
                            "state": state_s,
                            "status": state_s,
                            "inferred_completed": inferred_completed,
                            "manual_confirmed": mc,
                            "summary": sum_disp,
                            "summary_ko": sum_ko,
                            "tip": tip_disp,
                            "requirements": reqs,
                            "updated_at": upd,
                        }));
                    } else {
                        rows_out.push(json!({
                            "key": qid,
                            "quest_key": qid,
                            "quest_id": qid,
                            "title": t_disp,
                            "title_ko": t_ko,
                            "title_ko_patch": t_ko,
                            "title_ko_companion": ch.get("title_ko_companion").and_then(Value::as_str).unwrap_or(t_ko),
                            "title_en": t_en,
                            "title_zh": t_zh,
                            "title_ja": t_ja,
                            "giver": giver,
                            "giver_display": giver_disp,
                            "giver_en": ch.get("giver_en").and_then(Value::as_str).unwrap_or(""),
                            "giver_zh": ch.get("giver_zh").and_then(Value::as_str).unwrap_or(""),
                            "giver_ja": ch.get("giver_ja").and_then(Value::as_str).unwrap_or(""),
                            "cadence": cadence,
                            "cadence_code": cad_code,
                            "cadence_display": cad_disp,
                            "chain_group": cg,
                            "chain_group_label": cg_lbl_disp,
                            "chain_group_label_ko": cg_lbl_ko,
                            "chain_order": ch.get("chain_order").and_then(Value::as_i64),
                            "state": state_s,
                            "status": state_s,
                            "inferred_completed": inferred_completed,
                            "manual_confirmed": mc,
                            "summary": sum_disp,
                            "summary_ko": sum_ko,
                            "summary_en": ch.get("summary_en").and_then(Value::as_str).unwrap_or(""),
                            "summary_zh": ch.get("summary_zh").and_then(Value::as_str).unwrap_or(""),
                            "summary_ja": ch.get("summary_ja").and_then(Value::as_str).unwrap_or(""),
                            "tip": tip_disp,
                            "tip_ko": tip_ko,
                            "requirements": reqs,
                            "updated_at": upd,
                        }));
                    }
                }
            }
            if let Some(pins) = st
                .bundle
                .map_guides
                .get("quest_map_pins")
                .and_then(Value::as_array)
            {
                for p in pins {
                    let Some(qid) = p.get("quest_id").and_then(Value::as_str) else { continue };
                    if seen_qids.insert(qid.to_string()) {
                        let (mut state_s, mc, upd) = progress_map
                            .get(qid)
                            .cloned()
                            .unwrap_or_else(|| ("reference_candidate".into(), false, String::new()));
                        let inferred_completed = !mc
                            && state_s != "excluded"
                            && state_s != "completed"
                            && passed_preds.contains(qid);
                        if inferred_completed {
                            state_s = "completed".into();
                        }
                        let raw_cad = p.get("cadence").and_then(Value::as_str).unwrap_or("반복");
                        let cadence = if let (Some(s), Some(e)) = (qid.find('['), qid.find(']')) {
                            if e > s + 1 { &qid[s + 1..e] } else { raw_cad }
                        } else {
                            raw_cad
                        };
                        let cad_disp = st.cadence_for_lang(cadence, &ui_lang);
                        let cad_code = NativeStore::canonical_cadence_code(cadence, false);
                        let t_ko = p.get("title_ko").and_then(Value::as_str).unwrap_or(qid);
                        let t_en = p.get("title_en").and_then(Value::as_str).unwrap_or("");
                        let t_zh = p.get("title_zh").and_then(Value::as_str).unwrap_or("");
                        let t_ja = p.get("title_ja").and_then(Value::as_str).unwrap_or("");
                        let t_disp = {
                            let s = NativeStore::pick_json_lang_str(p, "title", &ui_lang);
                            if s.is_empty() { t_ko } else { s }
                        };
                        let giver = p.get("giver").and_then(Value::as_str).unwrap_or("");
                        let giver_disp = st.giver_for_lang(giver, &ui_lang);
                        let tip_ko = p
                            .get("tip_ko")
                            .and_then(Value::as_str)
                            .filter(|s| !s.is_empty())
                            .or_else(|| tips_obj.and_then(|m| m.get(qid)).and_then(Value::as_str))
                            .unwrap_or("");
                        let tip_disp = st.quest_tip_for_lang(qid, t_en, tip_ko, &ui_lang);
                        let sum_disp = NativeStore::pick_json_lang_str(p, "summary", &ui_lang);
                        let sum_ko = p.get("summary_ko").and_then(Value::as_str).unwrap_or("");
                        let reqs = reqs_by_qid.remove(qid).unwrap_or_default();
                        if dashboard_slim {
                            rows_out.push(json!({
                                "key": qid,
                                "quest_key": qid,
                                "quest_id": qid,
                                "title": t_disp,
                                "giver": giver,
                                "giver_display": giver_disp,
                                "cadence": cadence,
                                "cadence_code": cad_code,
                                "cadence_display": cad_disp,
                                "state": state_s,
                                "status": state_s,
                                "inferred_completed": inferred_completed,
                                "manual_confirmed": mc,
                                "summary": sum_disp,
                                "summary_ko": sum_ko,
                                "tip": tip_disp,
                                "requirements": reqs,
                                "updated_at": upd,
                            }));
                        } else {
                            rows_out.push(json!({
                                "key": qid,
                                "quest_key": qid,
                                "quest_id": qid,
                                "title": t_disp,
                                "title_ko": t_ko,
                                "title_ko_patch": t_ko,
                                "title_en": t_en,
                                "title_zh": t_zh,
                                "title_ja": t_ja,
                                "giver": giver,
                                "giver_display": giver_disp,
                                "giver_en": p.get("giver_en").and_then(Value::as_str).unwrap_or(""),
                                "giver_zh": p.get("giver_zh").and_then(Value::as_str).unwrap_or(""),
                                "giver_ja": p.get("giver_ja").and_then(Value::as_str).unwrap_or(""),
                                "cadence": cadence,
                                "cadence_code": cad_code,
                                "cadence_display": cad_disp,
                                "state": state_s,
                                "status": state_s,
                                "inferred_completed": inferred_completed,
                                "manual_confirmed": mc,
                                "summary": sum_disp,
                                "summary_ko": sum_ko,
                                "summary_en": p.get("summary_en").and_then(Value::as_str).unwrap_or(""),
                                "summary_zh": p.get("summary_zh").and_then(Value::as_str).unwrap_or(""),
                                "summary_ja": p.get("summary_ja").and_then(Value::as_str).unwrap_or(""),
                                "tip": tip_disp,
                                "tip_ko": tip_ko,
                                "requirements": reqs,
                                "updated_at": upd,
                            }));
                        }
                    }
                }
            }
            for (qid, (state_s, mc, upd)) in &progress_map {
                let canon = alias_to_canon
                    .get(&normalize_lookup_key(qid))
                    .map(String::as_str)
                    .unwrap_or(qid.as_str());
                if seen_qids.contains(qid) || seen_qids.contains(canon) {
                    continue;
                }
                let cadence = if let (Some(s), Some(e)) = (qid.find('['), qid.find(']')) {
                    if e > s + 1 { &qid[s + 1..e] } else { "기타" }
                } else {
                    "기타"
                };
                let cad_disp = st.cadence_for_lang(cadence, &ui_lang);
                let cad_code = NativeStore::canonical_cadence_code(cadence, false);
                let tip_ko = tips_obj
                    .and_then(|m| m.get(qid))
                    .and_then(Value::as_str)
                    .unwrap_or("");
                let t_disp = st.quest_title_for_id_and_lang(qid, &ui_lang);
                let tip_disp = st.quest_tip_for_lang(qid, &t_disp, tip_ko, &ui_lang);
                let reqs = reqs_by_qid.remove(qid).unwrap_or_default();
                rows_out.push(json!({
                    "key": qid,
                    "quest_key": qid,
                    "quest_id": qid,
                    "title": t_disp,
                    "title_ko": qid,
                    "title_ko_patch": qid.split(" · ").last().unwrap_or(qid),
                    "giver": "",
                    "giver_display": "",
                    "cadence": cadence,
                    "cadence_code": cad_code,
                    "cadence_display": cad_disp,
                    "state": state_s,
                    "status": state_s,
                    "manual_confirmed": mc,
                    "tip": tip_disp,
                    "tip_ko": tip_ko,
                    "requirements": reqs,
                    "updated_at": upd,
                }));
            }
            (200, json!({"quests": rows_out, "total": rows_out.len()}))
        }
        (&Method::Patch, "/api/quests/status") | (&Method::Post, "/api/quests/status") => {
            let st = store.lock().unwrap();
            let qk = body
                .get("quest_key")
                .or_else(|| body.get("quest_id"))
                .and_then(Value::as_str)
                .unwrap_or("");
            let state = body
                .get("state")
                .or_else(|| body.get("status"))
                .and_then(Value::as_str)
                .unwrap_or("in_progress");
            match st.update_quest_status_logged(qk, state, "native_ui") {
                Ok(val) => (200, val),
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/quests/auto-sync") => {
            let apply = body.get("apply").and_then(Value::as_bool).unwrap_or(true);
            match execute_live_quest_auto_sync(store, apply) {
                Ok(res) => (200, serde_json::to_value(res).unwrap_or_else(|_| json!({"ok": true}))),
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/quests/reset") => {
            let st = store.lock().unwrap();
            (200, st.reset_quests_logged(body))
        }
        (&Method::Post, "/api/quests/undo") => {
            let st = store.lock().unwrap();
            match st.undo_quest_changes() {
                Ok(val) => (200, val),
                Err(e) => (400, json!({"error": e})),
            }
        }

        // ---------------------------------------------------------------------
        // Growth / Survival Meta / Preferred Weapon / Professions / Cosmetics
        // ---------------------------------------------------------------------
        (&Method::Get, "/api/growth") | (&Method::Get, "/api/growth/mastery-plan") => {
            let mut st = store.lock().unwrap();
            if !st.spec.supports("growth") {
                return (
                    403,
                    json!({
                        "error": format!("현재 게임 팩('{}')은 캐릭터 성장/숙련 기능을 지원하지 않습니다.", st.spec.display_name),
                        "supported": false,
                        "capability": "growth",
                    }),
                );
            }
            st.sync_if_external_changed();
            (200, st.build_full_growth_json())
        }
        (&Method::Post, "/api/growth/build") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("growth") {
                return (403, json!({"error": "현재 게임 팩은 성장 빌드를 지원하지 않습니다.", "supported": false, "capability": "growth"}));
            }
            let bid = body
                .get("build_id")
                .and_then(Value::as_str)
                .unwrap_or("");
            st.set_active_build_for_profile(bid);
            drop(st);
            dispatch_api(&Method::Get, "/api/growth", q, body, store, overlay, on_quit)
        }
        (&Method::Post, "/api/growth/prestige") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("growth") {
                return (403, json!({"error": "현재 게임 팩은 프레스티지 기능을 지원하지 않습니다.", "supported": false, "capability": "growth"}));
            }
            let cnt = body
                .get("count")
                .or_else(|| body.get("prestige_level"));
            let cnt = match cnt {
                None | Some(Value::Null) => None,
                Some(v) => match v.as_i64() {
                    Some(n) if (0..=99).contains(&n) => Some(n),
                    _ => {
                        return (
                            400,
                            json!({"ok": false, "error": "프레스티지 단계는 0~99 범위의 정수여야 합니다."}),
                        );
                    }
                },
            };
            let kept = body
                .get("kept_skills")
                .and_then(Value::as_array)
                .map(|a| {
                    a.iter()
                        .filter_map(Value::as_str)
                        .map(String::from)
                        .collect::<Vec<_>>()
                });
            let p_state = st.save_prestige_state(cnt, kept);
            let g = st.build_full_growth_json();
            (200, json!({"ok": true, "prestige": p_state, "growth": g}))
        }
        (&Method::Post, "/api/growth/branch-allocated") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("growth") {
                return (403, json!({"error": "현재 게임 팩은 숙련 할당 기능을 지원하지 않습니다.", "supported": false, "capability": "growth"}));
            }
            if let Some(obj) = body
                .get("branches")
                .and_then(Value::as_object)
                .or_else(|| body.as_object())
            {
                st.set_branch_allocated_map(obj);
            }
            let g = st.build_full_growth_json();
            (200, json!({"ok": true, "growth": g}))
        }
        (&Method::Post, "/api/growth/custom-build") => {
            let mut st = store.lock().unwrap();
            if !st.spec.supports("growth") {
                return (403, json!({"error": "현재 게임 팩은 커스텀 숙련 빌드를 지원하지 않습니다.", "supported": false, "capability": "growth"}));
            }
            match st.save_custom_mastery_build(body) {
                Ok(val) => (200, val),
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/growth/weapon-pref") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("growth") {
                return (403, json!({"error": "현재 게임 팩은 성장 빌드를 지원하지 않습니다.", "supported": false, "capability": "growth"}));
            }
            let pid = st.active_profile().profile_id;
            let wp = body
                .get("weapon_pref")
                .and_then(Value::as_str)
                .unwrap_or("auto");
            st.set_weapon_preference(pid, wp);
            drop(st);
            dispatch_api(&Method::Get, "/api/growth", q, body, store, overlay, on_quit)
        }
        (&Method::Post, "/api/growth/xp") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("growth") {
                return (403, json!({"error": "현재 게임 팩은 성장/경험치 기능을 지원하지 않습니다.", "supported": false, "capability": "growth"}));
            }
            let parse_bounded_i64 = |key: &str, min_v: i64, max_v: i64, label: &str| -> Result<Option<i64>, (u16, Value)> {
                match body.get(key) {
                    None | Some(Value::Null) => Ok(None),
                    Some(v) => match v.as_i64() {
                        Some(n) if (min_v..=max_v).contains(&n) => Ok(Some(n)),
                        _ => Err((
                            400,
                            json!({"ok": false, "error": format!("{label} 값은 {min_v}~{max_v} 범위의 정수여야 합니다.")}),
                        )),
                    },
                }
            };
            let lvl = match parse_bounded_i64("level", 1, 100, "레벨") {
                Ok(v) => v,
                Err(err) => return err,
            };
            let cur_xp = match parse_bounded_i64("current_xp", 0, i64::MAX / 2, "현재 경험치") {
                Ok(v) => v,
                Err(err) => return err,
            };
            let nxt_xp = match parse_bounded_i64("next_xp", 1, i64::MAX / 2, "다음 레벨 경험치") {
                Ok(v) => v,
                Err(err) => return err,
            };
            let prest = match parse_bounded_i64("prestige_level", 0, 99, "프레스티지 단계") {
                Ok(v) => v,
                Err(err) => return err,
            };
            let xp_pct = match body.get("xp_pct") {
                None | Some(Value::Null) => None,
                Some(v) => match v.as_f64() {
                    Some(p) if p.is_finite() && (0.0..=100.0).contains(&p) => Some(p),
                    _ => {
                        return (
                            400,
                            json!({"ok": false, "error": "xp_pct 값은 0~100 범위의 숫자여야 합니다."}),
                        );
                    }
                },
            };
            if lvl.is_none() && cur_xp.is_none() && nxt_xp.is_none() && prest.is_none() && xp_pct.is_none() {
                return (
                    400,
                    json!({"ok": false, "error": "변경할 경험치 또는 레벨 필드를 1개 이상 지정하세요."}),
                );
            }
            let snap = st.save_xp_snapshot(lvl, cur_xp, nxt_xp, xp_pct, prest, "web_manual");
            let g = st.build_full_growth_json();
            (200, json!({"ok": true, "xp": snap, "growth": g}))
        }
        (&Method::Patch, "/api/growth/skill") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("growth") {
                return (403, json!({"error": "현재 게임 팩은 숙련 스킬 기능을 지원하지 않습니다.", "supported": false, "capability": "growth"}));
            }
            let sid = body.get("skill_id").and_then(Value::as_str).unwrap_or("");
            let rk = body.get("rank").and_then(Value::as_i64).unwrap_or(0).max(0);
            st.set_skill_rank_single(sid, rk);
            drop(st);
            dispatch_api(&Method::Get, "/api/growth", q, body, store, overlay, on_quit)
        }
        (&Method::Post, "/api/growth/skills/reset") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("growth") {
                return (403, json!({"error": "현재 게임 팩은 숙련 스킬 기능을 지원하지 않습니다.", "supported": false, "capability": "growth"}));
            }
            let br_opt = body
                .get("branch")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty());
            let cleared = st.reset_user_skill_ranks(br_opt);
            let g = st.build_full_growth_json();
            (200, json!({"ok": true, "cleared_count": cleared, "growth": g}))
        }
        (&Method::Get, "/api/professions") | (&Method::Get, "/api/professions/materials") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("professions") {
                return (403, json!({"error": "현재 게임 팩은 직업 제작 기능을 지원하지 않습니다.", "supported": false, "capability": "professions"}));
            }
            (200, st.build_profession_materials_json())
        }
        (&Method::Post, "/api/professions") => {
            let st = store.lock().unwrap();
            let replace_slots = body
                .get("replace_slots")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let clear_all = body
                .get("clear_all")
                .and_then(Value::as_bool)
                .unwrap_or(false);

            // Build optional canonical profession lookup map when the active game pack defines professions
            let defined_profs = st
                .bundle
                .profession_and_cosmetics
                .get("professions")
                .and_then(Value::as_object);
            let resolve_prof_name = |raw_nm: &str| -> Option<String> {
                let clean = raw_nm.trim().to_lowercase();
                if clean.is_empty() {
                    return None;
                }
                let Some(pmap) = defined_profs.filter(|m| !m.is_empty()) else {
                    return Some(clean);
                };
                if pmap.contains_key(&clean) {
                    return Some(clean);
                }
                for (canon_id, meta) in pmap {
                    for k in ["name_en", "name_ko", "short_ko", "name_zh", "name_ja"] {
                        if meta
                            .get(k)
                            .and_then(Value::as_str)
                            .is_some_and(|s| s.trim().eq_ignore_ascii_case(&clean))
                        {
                            return Some(canon_id.clone());
                        }
                    }
                    if let Some(als) = meta.get("aliases").and_then(Value::as_array) {
                        if als
                            .iter()
                            .filter_map(Value::as_str)
                            .any(|s| s.trim().eq_ignore_ascii_case(&clean))
                        {
                            return Some(canon_id.clone());
                        }
                    }
                }
                None
            };
            let parse_opt_level = |v_opt: Option<&Value>| -> Result<Option<i64>, (u16, Value)> {
                match v_opt {
                    None | Some(Value::Null) => Ok(None),
                    Some(v) => match v.as_i64() {
                        Some(lv) if (1..=300).contains(&lv) => Ok(Some(lv)),
                        _ => Err((
                            400,
                            json!({"ok": false, "error": "직업 레벨은 1~300 범위의 정수여야 합니다."}),
                        )),
                    },
                }
            };

            if let Some(prof_val) = body.get("professions") {
                let Some(arr) = prof_val.as_array() else {
                    return (
                        400,
                        json!({"ok": false, "error": "professions 필드는 배열이어야 합니다."}),
                    );
                };
                if arr.len() > 2 {
                    return (
                        400,
                        json!({"ok": false, "error": "직업은 최대 2개 슬롯까지만 지정할 수 있습니다."}),
                    );
                }
                if arr.is_empty() {
                    if !clear_all {
                        return (
                            400,
                            json!({"ok": false, "error": "빈 직업 배열 요청은 거부되었습니다. 전체 장착 해제는 clear_all=true를 함께 전달하세요."}),
                        );
                    }
                    if let Err(e) = st.apply_profession_observations(&[], true) {
                        return (500, json!({"ok": false, "error": e}));
                    }
                } else {
                    if clear_all {
                        return (
                            400,
                            json!({"ok": false, "error": "clear_all=true 요청에는 직업 항목을 함께 지정할 수 없습니다."}),
                        );
                    }
                    let mut obs: Vec<pa_db::ProfessionObs> = Vec::new();
                    let mut seen_names = std::collections::HashSet::new();
                    for p in arr {
                        let Some(p_obj) = p.as_object() else {
                            return (
                                400,
                                json!({"ok": false, "error": "각 직업 항목은 객체({name, level})여야 합니다."}),
                            );
                        };
                        let raw_nm = p_obj.get("name").and_then(Value::as_str).unwrap_or("").trim();
                        if raw_nm.is_empty() {
                            return (
                                400,
                                json!({"ok": false, "error": "직업 이름(name)이 비어 있습니다."}),
                            );
                        }
                        let Some(nm) = resolve_prof_name(raw_nm) else {
                            return (
                                400,
                                json!({"ok": false, "error": format!("알 수 없는 직업 이름입니다: '{raw_nm}'")}),
                            );
                        };
                        if !seen_names.insert(nm.clone()) {
                            return (
                                400,
                                json!({"ok": false, "error": "동일한 직업을 2개 슬롯에 중복 지정할 수 없습니다."}),
                            );
                        }
                        let lv_opt = match parse_opt_level(p_obj.get("level")) {
                            Ok(v) => v,
                            Err(err_resp) => return err_resp,
                        };
                        obs.push(pa_db::ProfessionObs {
                            name: nm,
                            level: lv_opt,
                        });
                    }
                    match st.apply_profession_observations(&obs, replace_slots) {
                        Ok(pa_db::ProfessionSaveOutcome::Updated(_)) => {}
                        Ok(pa_db::ProfessionSaveOutcome::HeldThirdProfession {
                            observed,
                            existing,
                        }) => {
                            return (
                                409,
                                json!({
                                    "ok": false,
                                    "held": true,
                                    "error": format!(
                                        "이미 2개 직업({} · {})이 장착되어 있어 단일 직업 '{}' 요청으로 덮어쓰지 않았습니다. 교체 시 replace_slots=true로 전송하세요.",
                                        existing.0, existing.1, observed
                                    ),
                                    "profile": st.active_profile(),
                                    "growth": st.build_full_growth_json(),
                                }),
                            );
                        }
                        Err(e) => return (400, json!({"ok": false, "error": e})),
                    }
                }
            } else {
                let has_p1_key = body.get("primary_profession").is_some();
                let has_p2_key = body.get("secondary_profession").is_some();
                let has_l1_key = body.get("primary_prof_level").is_some();
                let has_l2_key = body.get("secondary_prof_level").is_some();
                let has_legacy_keys = has_p1_key || has_p2_key || has_l1_key || has_l2_key;
                if !has_legacy_keys && !clear_all {
                    return (
                        400,
                        json!({"ok": false, "error": "변경할 직업 정보(professions 배열 또는 primary_profession)가 없습니다."}),
                    );
                }
                if let Some(v) = body.get("primary_profession") {
                    if !v.is_string() && !v.is_null() {
                        return (
                            400,
                            json!({"ok": false, "error": "primary_profession 값은 문자열이어야 합니다."}),
                        );
                    }
                }
                if let Some(v) = body.get("secondary_profession") {
                    if !v.is_string() && !v.is_null() {
                        return (
                            400,
                            json!({"ok": false, "error": "secondary_profession 값은 문자열이어야 합니다."}),
                        );
                    }
                }
                let l1 = match parse_opt_level(body.get("primary_prof_level")) {
                    Ok(v) => v,
                    Err(err_resp) => return err_resp,
                };
                let l2 = match parse_opt_level(body.get("secondary_prof_level")) {
                    Ok(v) => v,
                    Err(err_resp) => return err_resp,
                };
                if clear_all {
                    let p1_non_empty = body
                        .get("primary_profession")
                        .and_then(Value::as_str)
                        .is_some_and(|s| !s.trim().is_empty());
                    let p2_non_empty = body
                        .get("secondary_profession")
                        .and_then(Value::as_str)
                        .is_some_and(|s| !s.trim().is_empty());
                    if p1_non_empty || p2_non_empty || l1.is_some() || l2.is_some() {
                        return (
                            400,
                            json!({"ok": false, "error": "clear_all=true 요청에는 직업 이름이나 레벨을 함께 지정할 수 없습니다."}),
                        );
                    }
                }

                let cur = st.active_profile();
                let cur_p1 = cur.primary_profession.trim().to_lowercase();
                let cur_l1 = cur.primary_prof_level.clamp(1, 300);
                let cur_p2 = cur.secondary_profession.trim().to_lowercase();
                let cur_l2 = cur.secondary_prof_level.clamp(1, 300);

                let (eff_p1, eff_l1) = if clear_all && !has_p1_key && !has_p2_key {
                    (String::new(), None)
                } else if has_p1_key {
                    let p1_raw = body
                        .get("primary_profession")
                        .and_then(Value::as_str)
                        .unwrap_or("")
                        .trim();
                    if p1_raw.is_empty() {
                        if has_l1_key && l1.is_some() {
                            return (
                                400,
                                json!({"ok": false, "error": "주 직업이 비어 있는 상태에서 primary_prof_level만 지정할 수 없습니다."}),
                            );
                        }
                        (String::new(), None)
                    } else if let Some(c) = resolve_prof_name(p1_raw) {
                        (c, l1)
                    } else {
                        return (
                            400,
                            json!({"ok": false, "error": format!("알 수 없는 주 직업입니다: '{p1_raw}'")}),
                        );
                    }
                } else if cur_p1.is_empty() {
                    if has_l1_key && l1.is_some() {
                        return (
                            400,
                            json!({"ok": false, "error": "장착된 주 직업이 없어 primary_prof_level만 갱신할 수 없습니다."}),
                        );
                    }
                    (String::new(), None)
                } else {
                    (cur_p1.clone(), Some(l1.unwrap_or(cur_l1)))
                };

                let (eff_p2, eff_l2) = if clear_all && !has_p1_key && !has_p2_key {
                    (String::new(), None)
                } else if has_p2_key {
                    let p2_raw = body
                        .get("secondary_profession")
                        .and_then(Value::as_str)
                        .unwrap_or("")
                        .trim();
                    if p2_raw.is_empty() {
                        if has_l2_key && l2.is_some() {
                            return (
                                400,
                                json!({"ok": false, "error": "보조 직업이 비어 있는 상태에서 secondary_prof_level만 지정할 수 없습니다."}),
                            );
                        }
                        (String::new(), None)
                    } else if let Some(c) = resolve_prof_name(p2_raw) {
                        (c, l2)
                    } else {
                        return (
                            400,
                            json!({"ok": false, "error": format!("알 수 없는 보조 직업입니다: '{p2_raw}'")}),
                        );
                    }
                } else if cur_p2.is_empty() {
                    if has_l2_key && l2.is_some() {
                        return (
                            400,
                            json!({"ok": false, "error": "장착된 보조 직업이 없어 secondary_prof_level만 갱신할 수 없습니다."}),
                        );
                    }
                    (String::new(), None)
                } else {
                    (cur_p2.clone(), Some(l2.unwrap_or(cur_l2)))
                };

                if !eff_p1.is_empty() && eff_p1 == eff_p2 {
                    return (
                        400,
                        json!({"ok": false, "error": "동일한 직업을 2개 슬롯에 중복 지정할 수 없습니다."}),
                    );
                }
                let mut obs = Vec::new();
                if !eff_p1.is_empty() {
                    obs.push(pa_db::ProfessionObs {
                        name: eff_p1,
                        level: eff_l1,
                    });
                }
                if !eff_p2.is_empty() {
                    obs.push(pa_db::ProfessionObs {
                        name: eff_p2,
                        level: eff_l2,
                    });
                }
                if obs.is_empty() && !clear_all {
                    return (
                        400,
                        json!({"ok": false, "error": "전체 직업 장착 해제는 clear_all=true를 함께 전달하세요."}),
                    );
                }
                if let Err(e) = st.apply_profession_observations(&obs, true) {
                    return (400, json!({"ok": false, "error": e}));
                }
            }
            (
                200,
                json!({
                    "ok": true,
                    "profile": st.active_profile(),
                    "profession_materials": st.build_profession_materials_json(),
                    "growth": st.build_full_growth_json(),
                }),
            )
        }
        (&Method::Post, "/api/professions/recipes") => {
            let st = store.lock().unwrap();
            let prof_k = body.get("profession").and_then(Value::as_str).unwrap_or("");
            let rname = body.get("name_ko").and_then(Value::as_str).unwrap_or("");
            let rtier = body.get("rank_tier").and_then(Value::as_str).unwrap_or("apprentice");
            let lv = body.get("min_skill_level").and_then(Value::as_i64);
            let out_id = body.get("output_item_id").and_then(Value::as_str).unwrap_or("");
            let mut ings = Vec::new();
            if let Some(arr) = body.get("ingredients").and_then(Value::as_array) {
                for ing in arr {
                    if let Some(iid) = ing.get("item_id").and_then(Value::as_str) {
                        if !iid.trim().is_empty() {
                            let rq = ing.get("required_qty").and_then(Value::as_i64);
                            ings.push((iid.trim().to_string(), rq));
                        }
                    }
                }
            }
            let (rk, details) =
                st.upsert_scanned_crafting_recipe(prof_k, lv, rtier, rname, out_id, &ings);
            (
                200,
                json!({
                    "ok": true,
                    "recipe_key": rk,
                    "ingredients": details,
                    "profession_materials": st.build_profession_materials_json(),
                }),
            )
        }
        (&Method::Get, "/api/cosmetics") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("cosmetics") {
                return (403, json!({"error": "현재 게임 팩은 외형/스킨 기능을 지원하지 않습니다.", "supported": false, "capability": "cosmetics"}));
            }
            let ck = q.get("character_key").map(String::as_str).filter(|s| !s.is_empty());
            let list = st.list_cosmetics_vec(ck);
            (200, json!({"cosmetics": list, "schemas": list}))
        }
        (&Method::Post, "/api/cosmetics") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("cosmetics") {
                return (403, json!({"error": "현재 게임 팩은 외형/스킨 기능을 지원하지 않습니다.", "supported": false, "capability": "cosmetics"}));
            }
            match st.save_cosmetic_from_body(body) {
                Ok(val) => {
                    overlay.reload_templates.store(true, Ordering::Release);
                    (200, val)
                }
                Err(e) => (400, json!({"error": e})),
            }
        }

        // ---------------------------------------------------------------------
        // Stash Cleanup / Sync / Mirror / Post-Raid Triage / Economy Raids
        // ---------------------------------------------------------------------
        (&Method::Get, "/api/stash/cleanup") => {
            let st = store.lock().unwrap();
            let cap = q.get("capacity").and_then(|s| s.parse::<i64>().ok());
            let obs = q.get("observed_used").and_then(|s| s.parse::<i64>().ok());
            let tgt = q.get("target_free_slots").and_then(|s| s.parse::<i64>().ok());
            let pf = parse_opt_bool(q.get("protect_future_quests"));
            let ph = parse_opt_bool(q.get("protect_high_value"));
            let uf = parse_opt_bool(q.get("use_real_footprint"));
            let fs_only = parse_opt_bool(q.get("full_stacks_only"));
            (200, st.build_stash_cleanup_json(cap, obs, tgt, pf, ph, uf, fs_only))
        }
        (&Method::Post, "/api/stash/config") => {
            let st = store.lock().unwrap();
            let pid = st.active_profile().profile_id;
            if let Some(cap) = body.get("capacity").and_then(Value::as_i64) {
                st.set_setting(&format!("stash.capacity.p{pid}.v2"), &cap.max(1).to_string());
            }
            if let Some(bcap) = body.get("bag_capacity").and_then(Value::as_i64) {
                st.set_setting(&format!("bag.capacity.p{pid}.v1"), &bcap.max(4).to_string());
            }
            if let Some(tgt) = body.get("target_free_slots").and_then(Value::as_i64) {
                st.set_setting(&format!("stash.target_free.p{pid}.v2"), &tgt.max(0).to_string());
            }
            drop(st);
            dispatch_api(&Method::Get, "/api/stash/cleanup", q, body, store, overlay, on_quit)
        }
        (&Method::Get, "/api/stash/sync-preview") => {
            let st = store.lock().unwrap();
            (200, st.build_stash_sync_preview_json())
        }
        (&Method::Post, "/api/stash/sync-preview") => {
            let place = body.get("place").and_then(Value::as_str);
            let reset = body.get("reset").and_then(Value::as_bool).unwrap_or(true);
            match execute_live_stash_scan(store, place, reset) {
                Ok((prev, _)) => (200, prev),
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/stash/sync-commit") => {
            let mut st = store.lock().unwrap();
            match st.commit_stash_sync_checked(body) {
                Ok(val) => (200, val),
                Err(e) => (e.http_status(), json!({"error": e.message()})),
            }
        }
        (&Method::Post, "/api/stash/sync-undo") => {
            let mut st = store.lock().unwrap();
            match st.undo_stash_sync_checked(body) {
                Ok(val) => (200, val),
                Err(e) => (e.http_status(), json!({"error": e.message()})),
            }
        }
        (&Method::Get, "/api/mirror/board") => {
            let st = store.lock().unwrap();
            (200, st.mirror_board.clone())
        }
        (&Method::Post, "/api/mirror/config") => {
            if let Some(en) = body.get("enabled").and_then(Value::as_bool) {
                let mut st = store.lock().unwrap();
                st.mirror_enabled = en;
                if let Some(obj) = st.mirror_board.as_object_mut() {
                    obj.insert("enabled".into(), json!(en));
                }
            }
            if body.get("clear_mirror").and_then(Value::as_bool) == Some(true) {
                let mut st = store.lock().unwrap();
                let cleared = st.clear_stitched_mirror();
                return (200, cleared);
            }
            let mut scan_msg: Option<String> = None;
            let mut scan_err: Option<String> = None;
            if body.get("scan_now").and_then(Value::as_bool) == Some(true) {
                let reset_pages = body
                    .get("reset_pages")
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                let place_ov = body.get("place").and_then(Value::as_str);
                match execute_live_stash_scan(store, place_ov, reset_pages) {
                    Ok((_, msg)) => scan_msg = Some(msg),
                    Err(e) => scan_err = Some(e),
                }
            }
            let st = store.lock().unwrap();
            let mut out = st.mirror_board.clone();
            if let Some(obj) = out.as_object_mut() {
                if let Some(m) = scan_msg {
                    obj.insert("message".into(), json!(m));
                } else if let Some(e) = scan_err {
                    obj.insert("message".into(), json!(e));
                }
            }
            (200, out)
        }
        (&Method::Post, "/api/vision/teach-unknown") => {
            let pk = body.get("patch_key").and_then(Value::as_str).unwrap_or("");
            let iid = body.get("item_id").and_then(Value::as_str).unwrap_or("");
            match teach_unknown_mirror_patch(store, overlay, pk, iid) {
                Ok(val) => (200, val),
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Get, "/api/triage") => {
            let st = store.lock().unwrap();
            (200, st.build_triage_json())
        }
        (&Method::Post, "/api/triage/deposit") => {
            let mut st = store.lock().unwrap();
            match st.deposit_triage_to_stash_checked(body) {
                Ok(val) => (200, val),
                Err(e) => (e.http_status(), json!({"error": e.message()})),
            }
        }
        (&Method::Post, "/api/triage/settle") => {
            let mut st = store.lock().unwrap();
            match st.settle_raid_outcome_checked(body) {
                Ok(val) => (200, val),
                Err(e) => (e.http_status(), json!({"error": e.message()})),
            }
        }
        (&Method::Post, "/api/triage/undo") => {
            let mut st = store.lock().unwrap();
            match st.undo_last_raid_settlement_checked(body) {
                Ok(val) => (200, val),
                Err(e) => (e.http_status(), json!({"error": e.message()})),
            }
        }
        (&Method::Get, "/api/economy/raids") => {
            let st = store.lock().unwrap();
            let lim = q
                .get("limit")
                .and_then(|s| s.parse::<usize>().ok())
                .unwrap_or(40);
            (200, st.build_raid_analytics_json(lim))
        }
        (&Method::Post, "/api/economy/raids") => {
            let st = store.lock().unwrap();
            (200, st.record_raid_entry(body))
        }
        (&Method::Post, "/api/economy/quotes") => {
            let st = store.lock().unwrap();
            match st.record_trader_quote(body) {
                Ok(val) => (200, val),
                Err(e) => (e.http_status(), json!({"ok": false, "error": e.message()})),
            }
        }
        (&Method::Get, "/api/economy/shop-status") => (200, json!({"active": false, "slots": []})),

        // ---------------------------------------------------------------------
        // Maps / Pin Calibration & Reset / Bookmarks / Temp Waypoints / Locations
        // ---------------------------------------------------------------------
        (&Method::Post, "/api/maps/pin-override") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("maps") {
                return (403, json!({"error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.", "supported": false, "capability": "maps"}));
            }
            let mid = body
                .get("map_id")
                .and_then(Value::as_str)
                .unwrap_or(&st.active_map_id)
                .to_lowercase();
            let pin_id = body.get("pin_id").and_then(Value::as_str).unwrap_or("");
            let qid = body.get("quest_id").and_then(Value::as_str).unwrap_or("");
            let lbl = body.get("label").and_then(Value::as_str).unwrap_or("");
            let nx = body.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
            let ny = body.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
            match st.save_map_pin_override(&mid, pin_id, qid, nx, ny, lbl) {
                Ok(()) => (
                    200,
                    json!({
                        "ok": true,
                        "message": format!("핀 위치가 보정되었습니다 ({nx:.3}, {ny:.3}) · 인게임 지도에 즉시 반영됩니다."),
                        "map": st.build_map_pins_json(&mid),
                    }),
                ),
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/maps/pin-reset") | (&Method::Delete, "/api/maps/pin-override") => {
            let st = store.lock().unwrap();
            let mid = body
                .get("map_id")
                .and_then(Value::as_str)
                .or_else(|| q.get("map_id").map(String::as_str))
                .unwrap_or(&st.active_map_id)
                .to_lowercase();
            let pin_id = body
                .get("pin_id")
                .and_then(Value::as_str)
                .or_else(|| q.get("pin_id").map(String::as_str))
                .unwrap_or("");
            let qid = body
                .get("quest_id")
                .and_then(Value::as_str)
                .or_else(|| q.get("quest_id").map(String::as_str))
                .unwrap_or("");
            let deleted = st.reset_map_pin_override(&mid, pin_id, qid);
            (
                200,
                json!({
                    "ok": true,
                    "deleted": deleted,
                    "message": "기본 검증 좌표로 되돌렸습니다.",
                    "map": st.build_map_pins_json(&mid),
                }),
            )
        }
        (&Method::Post, "/api/maps/calibrated-scale/reset")
        | (&Method::Delete, "/api/maps/calibrated-scale") => {
            let st = store.lock().unwrap();
            let mid_opt = body
                .get("map_id")
                .and_then(Value::as_str)
                .or_else(|| q.get("map_id").map(String::as_str));
            let deleted = st.reset_calibrated_map_scale(mid_opt);
            let cur_mid = mid_opt
                .filter(|s| !s.trim().is_empty() && !s.eq_ignore_ascii_case("all"))
                .unwrap_or(&st.active_map_id);
            (
                200,
                json!({
                    "ok": true,
                    "deleted": deleted,
                    "map_id": cur_mid,
                    "effective_scale_meters": st.effective_map_scale_meters(cur_mid),
                }),
            )
        }
        (&Method::Get, "/api/maps/ingame-nodes") => {
            let st = store.lock().unwrap();
            let mid = q
                .get("map_id")
                .map(String::as_str)
                .unwrap_or(&st.active_map_id)
                .to_lowercase();
            let cfg = st.get_ingame_map_nodes_config_json();
            let map_j = st.build_map_pins_json(&mid);
            let cnt = map_j
                .get("ingame_nodes")
                .and_then(Value::as_array)
                .map(Vec::len)
                .unwrap_or(0);
            (
                200,
                json!({
                    "ok": true,
                    "config": cfg,
                    "node_count": cnt,
                    "map": map_j,
                }),
            )
        }
        (&Method::Post, "/api/maps/ingame-nodes") => {
            let st = store.lock().unwrap();
            let mid_opt = body.get("map_id").and_then(Value::as_str);
            match st.update_ingame_map_nodes_config(body, mid_opt) {
                Ok(val) => (200, val),
                Err((status, msg)) => (status, json!({"ok": false, "error": msg})),
            }
        }
        (&Method::Post, "/api/maps/bookmarks") => {
            let st = store.lock().unwrap();
            if !st.spec.supports("maps") {
                return (
                    403,
                    json!({
                        "ok": false,
                        "error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.",
                        "supported": false,
                        "capability": "maps",
                    }),
                );
            }
            let mid = body
                .get("map_id")
                .and_then(Value::as_str)
                .unwrap_or(&st.active_map_id)
                .to_lowercase();
            if let Err(e) = st.resolve_map_floors(&mid) {
                return (400, json!({"ok": false, "error": e}));
            }
            if let Some(fid_val) = body.get("floor_id") {
                if !fid_val.is_null() {
                    let Some(fid_s) = fid_val.as_str() else {
                        return (
                            400,
                            json!({"ok": false, "error": "floor_id는 문자열이어야 합니다."}),
                        );
                    };
                    let f_trim = fid_s.trim();
                    if !f_trim.is_empty() && f_trim != "surface" {
                        return (
                            400,
                            json!({
                                "ok": false,
                                "error": "영구 북마크는 현재 지상(surface) 지점만 저장할 수 있습니다. 지하 층 지점은 HUD 임시 핑 또는 스쿼드 공유 코드를 사용해 주세요.",
                            }),
                        );
                    }
                }
            }
            let Some(nx) = body.get("nx").and_then(Value::as_f64).filter(|x| x.is_finite()) else {
                return (400, json!({"ok": false, "error": "유효한 nx 좌표가 필요합니다."}));
            };
            let Some(ny) = body.get("ny").and_then(Value::as_f64).filter(|y| y.is_finite()) else {
                return (400, json!({"ok": false, "error": "유효한 ny 좌표가 필요합니다."}));
            };
            if !(-0.10..=1.02).contains(&nx) || !(-0.10..=1.02).contains(&ny) {
                return (
                    400,
                    json!({"ok": false, "error": "좌표가 지도 허용 범위(-0.10~1.02)를 벗어났습니다."}),
                );
            }
            let cat = body.get("category").and_then(Value::as_str).unwrap_or("bookmark");
            let default_lbl = if matches!(cat, "gathering" | "herb" | "ore" | "resource") {
                "내 채집 장소"
            } else {
                "내 거점 핑"
            };
            let lbl = body
                .get("label")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .unwrap_or(default_lbl);
            let memo = body.get("memo").and_then(Value::as_str).unwrap_or("");
            let col = match cat {
                "gathering" | "herb" | "ore" | "resource" => "#2DD4BF",
                "extract" => "#53F291",
                "container" | "loot" => "#FBBF24",
                "key" => "#C084FC",
                _ => "#FF4757",
            };
            match st.add_user_bookmark(&mid, cat, lbl, col, nx, ny, memo) {
                Ok(bmid) => (
                    200,
                    json!({
                        "ok": true,
                        "bookmark_id": bmid,
                        "bookmark": {"bookmark_id": bmid, "category": cat, "label": lbl, "color_hex": col, "nx": nx, "ny": ny, "floor_id": "surface"},
                        "message": format!("[{lbl}] 영구 북마크를 저장했습니다."),
                        "map": st.build_map_pins_json(&mid),
                    }),
                ),
                Err(e) => (400, json!({"ok": false, "error": e})),
            }
        }
        (&Method::Post, "/api/maps/temp-bookmarks") => {
            let mut st = store.lock().unwrap();
            if !st.spec.supports("maps") {
                return (
                    403,
                    json!({
                        "ok": false,
                        "error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.",
                        "supported": false,
                        "capability": "maps",
                    }),
                );
            }
            let fallback_mid = st.active_map_id.clone();
            let mid = body
                .get("map_id")
                .and_then(Value::as_str)
                .unwrap_or(&fallback_mid)
                .trim()
                .to_lowercase();
            let floor_rank = match st.resolve_map_floors(&mid) {
                Ok(fr) => fr,
                Err(e) => return (400, json!({"ok": false, "error": e})),
            };
            let Some(nx) = body.get("nx").and_then(Value::as_f64).filter(|x| x.is_finite()) else {
                return (400, json!({"ok": false, "error": "유효한 nx 좌표가 필요합니다."}));
            };
            let Some(ny) = body.get("ny").and_then(Value::as_f64).filter(|y| y.is_finite()) else {
                return (400, json!({"ok": false, "error": "유효한 ny 좌표가 필요합니다."}));
            };
            if !(-0.10..=1.02).contains(&nx) || !(-0.10..=1.02).contains(&ny) {
                return (
                    400,
                    json!({"ok": false, "error": "임시 핑 좌표가 허용 범위(-0.10~1.02)를 벗어났습니다."}),
                );
            }
            let fid = match body.get("floor_id") {
                None | Some(Value::Null) => "surface".to_string(),
                Some(Value::String(s)) => {
                    let t = s.trim();
                    if t.is_empty() {
                        "surface".to_string()
                    } else if floor_rank.contains_key(t) {
                        t.to_string()
                    } else {
                        return (
                            400,
                            json!({"ok": false, "error": format!("지도 '{mid}'에 등록되지 않은 층('{t}')입니다.")}),
                        );
                    }
                }
                Some(_) => {
                    return (
                        400,
                        json!({"ok": false, "error": "floor_id는 문자열이어야 합니다."}),
                    );
                }
            };
            let lbl = body.get("label").and_then(Value::as_str).unwrap_or("");
            let wp = st.add_temp_waypoint_on_floor(&mid, nx, ny, &fid, lbl);
            let map_j = st.build_map_pins_json(&mid);
            (
                200,
                json!({
                    "ok": true,
                    "temp_bookmark": wp,
                    "message": format!("[{}] 임시 핑을 추가했습니다.", wp.label),
                    "map": map_j,
                }),
            )
        }
        (&Method::Post, "/api/maps/temp-bookmarks/batch") => {
            let mut st = store.lock().unwrap();
            if !st.spec.supports("maps") {
                return (
                    403,
                    json!({
                        "ok": false,
                        "error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.",
                        "supported": false,
                        "capability": "maps",
                    }),
                );
            }
            let fallback_mid = st.active_map_id.clone();
            let mid = body
                .get("map_id")
                .and_then(Value::as_str)
                .unwrap_or(&fallback_mid)
                .trim()
                .to_lowercase();
            let floor_rank = match st.resolve_map_floors(&mid) {
                Ok(fr) => fr,
                Err(e) => return (400, json!({"ok": false, "error": e})),
            };
            let Some(arr) = body.get("items").and_then(Value::as_array) else {
                return (
                    400,
                    json!({"ok": false, "error": "임시 핑 목록(items 배열)이 필요합니다."}),
                );
            };
            if arr.is_empty() {
                return (
                    400,
                    json!({"ok": false, "error": "최소 1개 이상의 임시 핑 항목이 필요합니다."}),
                );
            }
            if arr.len() > 24 {
                return (
                    400,
                    json!({
                        "ok": false,
                        "error": format!(
                            "선택 지점이 {}곳입니다. 임시 핑 일괄 추가는 최대 24곳까지 지원합니다.",
                            arr.len()
                        ),
                    }),
                );
            }
            let mut validated: Vec<(f64, f64, String, String)> = Vec::with_capacity(arr.len());
            for (i, entry) in arr.iter().enumerate() {
                let Some(nx) = entry.get("nx").and_then(Value::as_f64).filter(|x| x.is_finite()) else {
                    return (
                        400,
                        json!({"ok": false, "error": format!("items[{i}].nx 좌표가 유효하지 않습니다.")}),
                    );
                };
                let Some(ny) = entry.get("ny").and_then(Value::as_f64).filter(|y| y.is_finite()) else {
                    return (
                        400,
                        json!({"ok": false, "error": format!("items[{i}].ny 좌표가 유효하지 않습니다.")}),
                    );
                };
                if !(-0.10..=1.02).contains(&nx) || !(-0.10..=1.02).contains(&ny) {
                    return (
                        400,
                        json!({"ok": false, "error": format!("items[{i}] 좌표가 허용 범위(-0.10~1.02)를 벗어났습니다.")}),
                    );
                }
                let fid = match entry.get("floor_id") {
                    None | Some(Value::Null) => "surface".to_string(),
                    Some(Value::String(s)) => {
                        let t = s.trim();
                        if t.is_empty() {
                            "surface".to_string()
                        } else if floor_rank.contains_key(t) {
                            t.to_string()
                        } else {
                            return (
                                400,
                                json!({"ok": false, "error": format!("items[{i}].floor_id('{t}')는 지도 '{mid}'에 등록되지 않은 층입니다.")}),
                            );
                        }
                    }
                    Some(_) => {
                        return (
                            400,
                            json!({"ok": false, "error": format!("items[{i}].floor_id는 문자열이어야 합니다.")}),
                        );
                    }
                };
                let lbl = entry
                    .get("label")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                validated.push((nx, ny, fid, lbl));
            }
            let mut added = Vec::new();
            for (nx, ny, fid, lbl) in validated {
                let dup = st.temp_waypoints.iter().any(|w| {
                    w.map_id == mid
                        && w.floor_id == fid
                        && (w.nx - nx).abs() < 0.0005
                        && (w.ny - ny).abs() < 0.0005
                });
                if dup {
                    continue;
                }
                let wp = st.add_temp_waypoint_on_floor(&mid, nx, ny, &fid, &lbl);
                added.push(wp);
            }
            let map_j = st.build_map_pins_json(&mid);
            (
                200,
                json!({
                    "ok": true,
                    "added_count": added.len(),
                    "added": added,
                    "message": format!("방향 HUD 임시 핑 {}곳을 일괄 추가했습니다.", added.len()),
                    "map": map_j,
                }),
            )
        }
        (&Method::Post, "/api/maps/bookmarks/batch") => {
            let mut st = store.lock().unwrap();
            if !st.spec.supports("maps") {
                return (
                    403,
                    json!({
                        "ok": false,
                        "error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.",
                        "supported": false,
                        "capability": "maps",
                    }),
                );
            }
            let mid = body
                .get("map_id")
                .and_then(Value::as_str)
                .unwrap_or(&st.active_map_id)
                .trim()
                .to_lowercase();
            if let Err(e) = st.resolve_map_floors(&mid) {
                return (400, json!({"ok": false, "error": e}));
            }
            let Some(arr) = body.get("items").and_then(Value::as_array) else {
                return (
                    400,
                    json!({"ok": false, "error": "영구 북마크 목록(items 배열)이 필요합니다."}),
                );
            };
            if arr.is_empty() {
                return (
                    400,
                    json!({"ok": false, "error": "최소 1개 이상의 영구 북마크 항목이 필요합니다."}),
                );
            }
            if arr.len() > 30 {
                return (
                    400,
                    json!({
                        "ok": false,
                        "error": format!(
                            "선택 지점이 {}곳입니다. 영구 북마크 일괄 저장은 최대 30곳까지 지원합니다.",
                            arr.len()
                        ),
                    }),
                );
            }
            let mut validated_bms: Vec<(String, String, String, f64, f64, &'static str)> =
                Vec::with_capacity(arr.len());
            for (i, entry) in arr.iter().enumerate() {
                if let Some(fid_val) = entry.get("floor_id") {
                    if !fid_val.is_null() {
                        let Some(fid_s) = fid_val.as_str() else {
                            return (
                                400,
                                json!({"ok": false, "error": format!("items[{i}].floor_id는 문자열이어야 합니다.")}),
                            );
                        };
                        let f_trim = fid_s.trim();
                        if !f_trim.is_empty() && f_trim != "surface" {
                            return (
                                400,
                                json!({
                                    "ok": false,
                                    "error": format!(
                                        "영구 북마크는 현재 지상(surface) 지점만 저장할 수 있습니다 (items[{i}]: '{f_trim}'). 지하 층 지점은 HUD 임시 핑 또는 스쿼드 공유 코드를 사용해 주세요."
                                    ),
                                }),
                            );
                        }
                    }
                }
                let Some(nx) = entry.get("nx").and_then(Value::as_f64).filter(|x| x.is_finite()) else {
                    return (
                        400,
                        json!({"ok": false, "error": format!("items[{i}].nx 좌표가 유효하지 않습니다.")}),
                    );
                };
                let Some(ny) = entry.get("ny").and_then(Value::as_f64).filter(|y| y.is_finite()) else {
                    return (
                        400,
                        json!({"ok": false, "error": format!("items[{i}].ny 좌표가 유효하지 않습니다.")}),
                    );
                };
                if !(-0.10..=1.02).contains(&nx) || !(-0.10..=1.02).contains(&ny) {
                    return (
                        400,
                        json!({"ok": false, "error": format!("items[{i}] 좌표가 허용 범위(-0.10~1.02)를 벗어났습니다.")}),
                    );
                }
                let cat = entry
                    .get("category")
                    .and_then(Value::as_str)
                    .unwrap_or("item")
                    .to_string();
                let lbl = entry
                    .get("label")
                    .and_then(Value::as_str)
                    .unwrap_or("파밍 노드")
                    .to_string();
                let memo = entry
                    .get("memo")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                let col = match cat.as_str() {
                    "gathering" | "herb" | "ore" | "resource" => "#2DD4BF",
                    "extract" => "#53F291",
                    "container" | "loot" => "#FBBF24",
                    "key" => "#C084FC",
                    _ => "#FF4757",
                };
                validated_bms.push((cat, lbl, memo, nx, ny, col));
            }
            let mut added_ids = Vec::with_capacity(validated_bms.len());
            for (cat, lbl, memo, nx, ny, col) in validated_bms {
                match st.add_user_bookmark(&mid, &cat, &lbl, col, nx, ny, &memo) {
                    Ok(bmid) => added_ids.push(bmid),
                    Err(e) => return (500, json!({"ok": false, "error": e})),
                }
            }
            let _ = &mut st;
            (
                200,
                json!({
                    "ok": true,
                    "added_count": added_ids.len(),
                    "bookmark_ids": added_ids,
                    "message": format!("영구 북마크 {}곳을 일괄 저장했습니다.", added_ids.len()),
                    "map": st.build_map_pins_json(&mid),
                }),
            )
        }
        (&Method::Get, "/api/items/locations/search") => {
            let st = store.lock().unwrap();
            let sq = q.get("q").map(String::as_str).unwrap_or("");
            let mid = q.get("map_id").map(String::as_str).unwrap_or("");
            let lim = q
                .get("limit")
                .and_then(|s| s.parse::<usize>().ok())
                .unwrap_or(40);
            (200, st.search_location_items_json(sq, mid, lim))
        }
        (&Method::Post, "/api/items/locations/import") => (
            200,
            json!({
                "ok": true,
                "message": "품목 드롭 위치는 로컬 DB 및 MetaForge 저부하 동기화(/api/metaforge/sync)를 통해 관리됩니다.",
            }),
        ),

        // ---------------------------------------------------------------------
        // MetaForge Polite Low-Load Sync & Cache Readers
        // ---------------------------------------------------------------------
        (&Method::Get, "/api/metaforge/consensus") => {
            let st = store.lock().unwrap();
            (200, st.get_metaforge_consensus_json())
        }
        (&Method::Get, "/api/metaforge/quests") => {
            let st = store.lock().unwrap();
            let kind = q.get("kind").map(String::as_str).unwrap_or("");
            (200, st.get_metaforge_quests_json(kind))
        }
        (&Method::Post, "/api/metaforge/sync") => {
            let mut st = store.lock().unwrap();
            match st.sync_metaforge_polite(body) {
                Ok(val) => (200, val),
                Err(e) => (400, json!({"error": e})),
            }
        }

        // ---------------------------------------------------------------------
        // 3-Tier Hybrid AI Tactical Copilot (`Ctrl+K` / `✦ AI`)
        // ---------------------------------------------------------------------
        (&Method::Get, "/api/ai/config") => {
            let st = store.lock().unwrap();
            (200, st.get_ai_config_json())
        }
        (&Method::Post, "/api/ai/config") => {
            let st = store.lock().unwrap();
            (200, st.save_ai_config(body))
        }
        (&Method::Get, "/api/ai/history") => {
            let st = store.lock().unwrap();
            let lim = q
                .get("limit")
                .and_then(|s| s.parse::<usize>().ok())
                .unwrap_or(10);
            (200, st.get_ai_history_json(lim))
        }
        (&Method::Post, "/api/ai/plan") => {
            let st = store.lock().unwrap();
            let prompt = body.get("prompt").and_then(Value::as_str).unwrap_or("");
            let mode = body.get("mode").and_then(Value::as_str).unwrap_or("local");
            (200, st.plan_ai_command(prompt, mode))
        }
        (&Method::Post, "/api/ai/bridge-prompt") => {
            let st = store.lock().unwrap();
            let prompt = body.get("prompt").and_then(Value::as_str).unwrap_or("");
            (200, st.build_ai_bridge_prompt(prompt))
        }
        (&Method::Post, "/api/ai/context-pack") => {
            let st = store.lock().unwrap();
            let goal = body
                .get("prompt")
                .or_else(|| body.get("goal"))
                .and_then(Value::as_str)
                .unwrap_or("");
            (200, st.build_zero_cost_context_pack(goal))
        }
        (&Method::Post, "/api/ai/parse-json") => {
            let st = store.lock().unwrap();
            let raw_t = body
                .get("raw_text")
                .or_else(|| body.get("json_text"))
                .and_then(Value::as_str)
                .unwrap_or("");
            (200, st.parse_ai_bridge_json(raw_t))
        }
        (&Method::Post, "/api/ai/apply") => {
            let mut st = store.lock().unwrap();
            match st.apply_ai_actions(body) {
                Ok(val) => {
                    overlay.reload_templates.store(true, Ordering::Release);
                    (200, val)
                }
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/ai/undo") => {
            let mut st = store.lock().unwrap();
            let lid = body.get("log_id").and_then(Value::as_i64);
            match st.undo_ai_action(lid) {
                Ok(val) => {
                    overlay.reload_templates.store(true, Ordering::Release);
                    (200, val)
                }
                Err(e) => (400, json!({"error": e})),
            }
        }

        // ---------------------------------------------------------------------
        // Vision Templates / Translations / Personal Backup / Desktop Shortcut
        // ---------------------------------------------------------------------
        (&Method::Get, "/api/vision/templates") => {
            let st = store.lock().unwrap();
            let iid = q.get("item_id").map(String::as_str).filter(|s| !s.is_empty());
            (200, st.get_vision_templates_json(iid))
        }
        (&Method::Post, "/api/vision/forget") => {
            let st = store.lock().unwrap();
            let iid = body.get("item_id").and_then(Value::as_str).unwrap_or("");
            match st.forget_vision_templates(iid) {
                Ok(val) => {
                    overlay.reload_templates.store(true, Ordering::Release);
                    (200, val)
                }
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/vision/reassign") => {
            let st = store.lock().unwrap();
            let from_id = body
                .get("from_item_id")
                .or_else(|| body.get("from_id"))
                .and_then(Value::as_str)
                .unwrap_or("");
            let to_id = body
                .get("to_item_id")
                .or_else(|| body.get("to_id"))
                .and_then(Value::as_str)
                .unwrap_or("");
            match st.reassign_vision_templates(from_id, to_id) {
                Ok(val) => {
                    overlay.reload_templates.store(true, Ordering::Release);
                    (200, val)
                }
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Get, "/api/translations/history") => {
            let st = store.lock().unwrap();
            (200, st.get_translation_history_json())
        }
        (&Method::Post, "/api/translations/rollback") => {
            let mut st = store.lock().unwrap();
            match st.rollback_translations(body) {
                Ok(val) => (200, val),
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Get, "/api/backup/export") => {
            let st = store.lock().unwrap();
            (200, st.export_personal_backup_json())
        }
        (&Method::Post, "/api/backup/import") => {
            let mut st = store.lock().unwrap();
            match st.import_personal_backup_json(body) {
                Ok(val) => {
                    overlay.reload_templates.store(true, Ordering::Release);
                    (200, val)
                }
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/system/desktop-shortcut") => {
            // Run PowerShell COM shortcut creation without holding `store.lock()`!
            let exe_res = std::env::current_exe();
            match exe_res {
                Ok(exe_path) => {
                    let work_dir = exe_path
                        .parent()
                        .map(|p| p.display().to_string())
                        .unwrap_or_default();
                    let exe_str = exe_path.display().to_string().replace('\'', "''");
                    let wd_str = work_dir.replace('\'', "''");
                    let ps = format!(
                        "$ws = New-Object -ComObject WScript.Shell; $dt = [Environment]::GetFolderPath('Desktop'); $lnk = Join-Path $dt 'Play Assistant.lnk'; $s = $ws.CreateShortcut($lnk); $s.TargetPath = '{exe_str}'; $s.WorkingDirectory = '{wd_str}'; $s.IconLocation = '{exe_str},0'; $s.Save(); Write-Output $lnk"
                    );
                    match std::process::Command::new("powershell")
                        .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &ps])
                        .output()
                    {
                        Ok(out) if out.status.success() => {
                            let lnk_path = String::from_utf8_lossy(&out.stdout).trim().to_string();
                            (
                                200,
                                json!({
                                    "ok": true,
                                    "shortcut_path": lnk_path,
                                    "message": "바탕화면에 'Play Assistant' 1클릭 실행 아이콘을 생성했습니다.",
                                }),
                            )
                        }
                        _ => (400, json!({"error": "바탕화면 바로가기 생성에 실패했습니다."})),
                    }
                }
                Err(e) => (400, json!({"error": format!("실행 파일 경로 확인 실패: {e}")})),
            }
        }

        // ---------------------------------------------------------------------
        // Live Overlay Settings / Hub / Games / Onboarding / Diagnostics
        // ---------------------------------------------------------------------
        (&Method::Get, "/api/settings/overlay") => {
            let st = store.lock().unwrap();
            let hp = st.high_price_threshold();
            let fut = st
                .get_setting("overlay.future_alpha.v1", "70")
                .parse::<i64>()
                .unwrap_or(70);
            let mas = st
                .get_setting("overlay.mastery_alpha.v1", "95")
                .parse::<i64>()
                .unwrap_or(95);
            let h_alpha = st
                .get_setting("overlay.hotkey_hud_alpha.v1", "72")
                .parse::<i64>()
                .unwrap_or(72);
            let h_col = st
                .get_setting("overlay.hotkey_hud_collapse_sec.v1", "8")
                .parse::<i64>()
                .unwrap_or(8);
            let ui_lang_opts = json!([
                {"key": "ko", "label": "한국어 (Korean)"},
                {"key": "en", "label": "English"},
                {"key": "zh", "label": "简体中文 (Chinese)"},
                {"key": "ja", "label": "日本語 (Japanese)"},
            ]);
            let loc_source = st.get_setting("loc_source", "");
            let loc_hash = st.get_setting("loc_hash", "");
            let loc_connected = !loc_source.is_empty() || !loc_hash.is_empty();
            let raw_loc_sel_path = st.get_setting("loc_selected_path", "");
            let loc_selected_path = if raw_loc_sel_path.is_empty() {
                loc_source.clone()
            } else {
                raw_loc_sel_path
            };
            let ui_lang_cur = st.ui_language();
            let tr_opt = |ko: &'static str, en: &'static str, zh: &'static str, ja: &'static str| -> &'static str {
                match ui_lang_cur.as_str() {
                    "en" => en,
                    "zh" => zh,
                    "ja" => ja,
                    _ => ko,
                }
            };
            let payload = json!({
                "ok": true,
                "db_revision": st.current_db_revision(),
                "ux_preset": st.get_setting("overlay.ux_preset.v1", "smart"),
                "ux_preset_options": [
                    {"key": "minimal", "label": tr_opt("미니멀 (Minimal · 필수 정보만 1줄)", "Minimal (1-line essentials only)", "极简（仅显示1行核心判断）", "ミニマル（必須情報のみ1行）")},
                    {"key": "smart", "label": tr_opt("스마트 (Smart · 상황별 자동 · 권장)", "Smart (Context-aware · Recommended)", "智能（按情境自动显示 · 推荐）", "スマート（状況別自動・推奨）")},
                    {"key": "detailed", "label": tr_opt("상세 (Detailed · 전체 분류·4~5줄 카드)", "Detailed (All tiers · 4–5 line cards)", "详细（全部分类 · 4~5行详情卡）", "詳細（全分類・4〜5行カード）")},
                ],
                "smart_migration_prompt": st.get_setting("overlay.smart_migration_prompt.v1", "0") == "1",
                "slot_display_mode": st.get_setting("overlay.slot_display_mode.v1", "context"),
                "hover_density": st.get_setting("overlay.hover_density.v1", "smart"),
                "focus_mode_enabled": st.get_setting("overlay.focus_mode.v1", "1") != "0",
                "track_prof_slots": st.get_setting("overlay.track_prof_slots.v1", "0") == "1",
                "track_cosmetic_slots": st.get_setting("overlay.track_cosmetic_slots.v1", "0") == "1",
                "detail_hold_key": st.get_setting("overlay.detail_hold_key.v1", "alt"),
                "detail_hold_key_options": [
                    {"key": "alt", "label": tr_opt("Alt 누르는 동안 상세 카드 펼치기 (권장)", "Hold Alt to expand detailed card (Recommended)", "按住 Alt 展开详情卡（推荐）", "Alt 押下中に詳細カード展開（推奨）")},
                    {"key": "shift", "label": tr_opt("Shift 누르는 동안 상세 카드 펼치기", "Hold Shift to expand detailed card", "按住 Shift 展开详情卡", "Shift 押下中に詳細カード展開")},
                    {"key": "ctrl", "label": tr_opt("Ctrl 누르는 동안 상세 카드 펼치기", "Hold Ctrl to expand detailed card", "按住 Ctrl 展开详情卡", "Ctrl 押下中に詳細カード展開")},
                    {"key": "v", "label": tr_opt("V 누르는 동안 상세 카드 펼치기", "Hold V to expand detailed card", "按住 V 展开详情卡", "V 押下中に詳細カード展開")},
                    {"key": "off", "label": tr_opt("상세 펼치기 키 사용 안 함", "Disable detail hold key", "停用详情展开键", "詳細展開キーを使用しない")},
                ],
                "help_hold_key": st.get_setting("overlay.help_hold_key.v1", "alt_slash"),
                "help_hold_key_options": [
                    {"key": "alt_slash", "label": tr_opt("Alt + / (?) 누르는 동안 단축키 보기 (권장 · 무충돌)", "Hold Alt + / (?) to show hotkeys (Recommended · conflict-free)", "按住 Alt + / (?) 查看快捷键（推荐 · 无冲突）", "Alt + / (?) 押下中にショートカット表示（推奨・競合なし）")},
                    {"key": "f1", "label": tr_opt("F1 누르는 동안 단축키 보기", "Hold F1 to show hotkeys", "按住 F1 查看快捷键", "F1 押下中にショートカット表示")},
                    {"key": "off", "label": tr_opt("도움말 홀드 키 끄기", "Disable hotkey help hold key", "停用帮助按住键", "ヘルプホールドキーをオフ")},
                ],
                "compass_primary_only": st.get_setting("overlay.compass_primary_only.v1", "1") != "0",
                "compass_show_bookmarks": st.get_setting("overlay.compass_show_bookmarks.v1", "0") == "1",
                "theme": st.spec.theme,
                "high_price": hp,
                "future_alpha_pct": fut,
                "ui_language": ui_lang_cur,
                "ui_language_options": ui_lang_opts,
                "onboarding_dismissed": st.get_setting("onboarding.dismissed.v1", "0") == "1",
                "loc_connected": loc_connected,
                "loc_source": loc_source,
                "loc_mode": st.get_setting("loc_mode", ""),
                "loc_selected_path": loc_selected_path,
                "loc_selected_name": st.get_setting("loc_selected_name", ""),
                "loc_selected_entry": st.get_setting("loc_selected_entry", ""),
                "loc_origin": st.get_setting("loc_origin", ""),
                "loc_last_summary": st.get_setting("loc_last_summary", ""),
                "hover_compact": st.get_setting("hover.compact_verdict.v1", "1") != "0",
                "hover_skin": st.get_setting("overlay.hover_skin.v1", "parchment"),
                "hover_skin_options": [
                    {"key": "parchment", "label": tr_opt("게임 네이티브 다크 양피지 (#181713 · 권장)", "Game-Native Dark Parchment (#181713 · Recommended)", "游戏原生深色羊皮纸（#181713 · 推荐）", "ゲームネイティブ濃色羊皮紙（#181713・推奨）")},
                    {"key": "glass", "label": tr_opt("저채도 반투명 슬레이트", "Translucent Low-Saturation Slate", "低饱和半透明石板灰", "低彩度半透明スレート")},
                    {"key": "tactical", "label": tr_opt("고대비 다크 차콜", "High-Contrast Dark Charcoal", "高对比度深炭黑", "高コントラスト・ダークチャコール")},
                ],
                "mastery_alpha_pct": mas,
                "capture_visible": st.get_setting("overlay.capture_visible.v1", "0") == "1",
                "protect_prof_mats": st.get_setting("overlay.protect_prof_mats.v1", "1") != "0",
                "radial_key": st.get_setting("overlay.radial_key.v1", "backslash"),
                "radial_key_options": [
                    {"key": "backslash", "label": tr_opt("\\ (역슬래시 · 권장 · 기본키 무충돌)", "\\ (Backslash · Recommended · conflict-free)", "\\（反斜杠 · 推荐 · 无冲突）", "\\（バックスラッシュ・推奨・競合なし）")},
                    {"key": "tilde", "label": tr_opt("~ / ` (물결표)", "~ / ` (Tilde / Grave)", "~ / `（波浪号）", "~ / `（チルダ）")},
                    {"key": "alt_q", "label": "Alt + Q"},
                    {"key": "alt_e", "label": "Alt + E"},
                    {"key": "mb4", "label": tr_opt("마우스 뒤로가기 (MB4)", "Mouse Back Button (MB4)", "鼠标侧键后退 (MB4)", "マウス戻るボタン (MB4)")},
                    {"key": "mb5", "label": tr_opt("마우스 앞으로가기 (MB5)", "Mouse Forward Button (MB5)", "鼠标侧键前进 (MB5)", "マウス進むボタン (MB5)")},
                    {"key": "off", "label": tr_opt("라디얼 휠 끄기", "Disable Radial Wheel", "关闭快捷轮盘", "ラジアルホイールをオフ")},
                ],
                "map_bookmark_key": st.get_setting("overlay.map_bookmark_key.v1", "alt_b"),
                "map_bookmark_key_options": [
                    {"key": "alt_b", "label": tr_opt("Alt + B (권장 · 60%/텐키리스 포함 모든 키보드)", "Alt + B (Recommended · 60%/TKL & full keyboards)", "Alt + B（推荐 · 适配 60%/TKL 全部键盘）", "Alt + B（推奨・60%/TKL含む全キーボード）")},
                    {"key": "b", "label": tr_opt("B (지도 열린 동안 단독 키)", "B (Single key while Map is open)", "B（打开地图时单键）", "B（マップ表示中の単独キー）")},
                    {"key": "semicolon", "label": tr_opt("; (세미콜론 · ] 키 바로 옆)", "; (Semicolon · next to ] key)", ";（分号 · ] 键旁）", ";（セミコロン・] キー横）")},
                    {"key": "f2", "label": "F2"},
                    {"key": "insert", "label": tr_opt("Insert (풀배열 키보드)", "Insert (Full-size keyboard)", "Insert（全尺寸键盘）", "Insert（フルサイズキーボード）")},
                    {"key": "mb4", "label": tr_opt("마우스 뒤로가기 (MB4)", "Mouse Back Button (MB4)", "鼠标侧键后退 (MB4)", "マウス戻るボタン (MB4)")},
                    {"key": "mb5", "label": tr_opt("마우스 앞으로가기 (MB5)", "Mouse Forward Button (MB5)", "鼠标侧键前进 (MB5)", "マウス進むボタン (MB5)")},
                    {"key": "off", "label": tr_opt("사용 안 함 (웹 지도에서만 북마크 추가)", "Disabled (Add bookmarks on Web Map only)", "不使用（仅在网页地图添加书签）", "使用しない（Webマップのみでブックマーク追加）")},
                ],
                "map_temp_bookmark_key": st.get_setting("overlay.map_temp_bookmark_key.v1", "mmb"),
                "map_temp_bookmark_key_options": [
                    {"key": "mmb", "label": tr_opt("마우스 휠 클릭 + Alt+T (권장 · 다시 누르면 즉시 삭제)", "Middle Mouse Click + Alt+T (Recommended · click again to remove)", "鼠标中键点击 + Alt+T（推荐 · 再次点击即删）", "ホイールクリック + Alt+T（推奨・再押下で即時削除）")},
                    {"key": "alt_t", "label": tr_opt("Alt + T (60%/텐키리스 호환)", "Alt + T (60%/TKL compatible)", "Alt + T（兼容 60%/TKL）", "Alt + T（60%/TKL対応）")},
                    {"key": "t", "label": tr_opt("T (지도 열린 동안 단독 키)", "T (Single key while Map is open)", "T（打开地图时单键）", "T（マップ表示中の単独キー）")},
                    {"key": "mb4", "label": tr_opt("마우스 뒤로가기 (MB4)", "Mouse Back Button (MB4)", "鼠标侧键后退 (MB4)", "マウス戻るボタン (MB4)")},
                    {"key": "mb5", "label": tr_opt("마우스 앞으로가기 (MB5)", "Mouse Forward Button (MB5)", "鼠标侧键前进 (MB5)", "マウス進むボタン (MB5)")},
                    {"key": "off", "label": tr_opt("사용 안 함", "Disabled", "不使用", "使用しない")},
                ],
                "map_bookmark_delete_key": st.get_setting("overlay.map_bookmark_delete_key.v1", "del_or_alt_x"),
                "map_bookmark_delete_key_options": [
                    {"key": "del_or_alt_x", "label": tr_opt("Delete / Backspace / Alt+X (권장 · 호버 또는 최근 핑 삭제)", "Delete / Backspace / Alt+X (Recommended · removes hovered or latest pin)", "Delete / Backspace / Alt+X（推荐 · 删除悬停或最近标点）", "Delete / Backspace / Alt+X（推奨・ホバーまたは最新ピン削除）")},
                    {"key": "alt_x", "label": tr_opt("Alt + X (60%/텐키리스 권장)", "Alt + X (Recommended for 60%/TKL)", "Alt + X（60%/TKL 推荐）", "Alt + X（60%/TKL推奨）")},
                    {"key": "delete", "label": tr_opt("Delete 단독 키", "Delete key only", "仅 Delete 键", "Delete 単独キー")},
                    {"key": "backspace", "label": tr_opt("Backspace 단독 키", "Backspace key only", "仅 Backspace 键", "Backspace 単独キー")},
                    {"key": "off", "label": tr_opt("인게임 삭제 단축키 끄기 (웹 지도에서만 삭제)", "Disable in-game delete hotkey (Web Map only)", "关闭游戏内删除键（仅在网页地图删除）", "ゲーム内削除キーをオフ（Webマップのみで削除）")},
                ],
                "map_auto_open": overlay.map_auto_open.load(Ordering::Relaxed),
                "compass_hud_enabled": st.get_setting("overlay.compass_hud.v1", "1") != "0",
                "compass_filter_mode": overlay.compass_filter().mode_key(),
                "compass_filter_mode_options": [
                    {"key": "pings", "label": tr_opt("내 핑만 (기본 · 임시 핑 · 영구 북마크만 깔끔하게 표시)", "My Pings Only (Default · temp waypoints & bookmarks)", "仅我的标点（默认 · 仅显示临时标点与永久书签）", "マイピンのみ（既定・一時ピン・永久ブックマークのみ）")},
                    {"key": "story", "label": tr_opt("스토리 퀘스트만 (초록 Q!)", "Story Quests Only (Green Q!)", "仅主线任务（绿色 Q!）", "ストーリークエストのみ（緑 Q!）")},
                    {"key": "daily", "label": tr_opt("일일 · 주간 · 반복 퀘스트만 (파랑)", "Daily / Weekly / Repeatable Quests Only (Blue)", "仅每日·每周·重复任务（蓝色）", "デイリー・ウィークリー・反復のみ（青）")},
                    {"key": "all_split", "label": tr_opt("전체 2단 분리 (1단 핑/스토리 · 2단 일퀘/주간)", "All 2-Row Split (Row 1 Pings/Story · Row 2 Daily/Weekly)", "全部双行分离（第1行标点/主线 · 第2行每日/每周）", "全体2段分離（1段ピン/ストーリー・2段デイリー/週間）")},
                    {"key": "custom", "label": tr_opt("사용자 직접 조합 (아래 체크박스 선택)", "Custom Combination (choose checkboxes below)", "自定义组合（勾选下方复选框）", "カスタム組み合わせ（下のチェックボックスを選択）")},
                ],
                "compass_show_pings": overlay.compass_filter().show_pings,
                "compass_show_story": overlay.compass_filter().show_story,
                "compass_show_daily": overlay.compass_filter().show_daily,
                "compass_show_quests": overlay.compass_filter().show_any_quests(),
                "compass_display_mode": st.get_setting("overlay.compass_display_mode.v1", "always"),
                "compass_display_mode_options": [
                    {"key": "always", "label": tr_opt("상시 표시 (Zero-D3D11 GDI Sprite Pool + DXGI Hold)", "Always On (Zero-D3D11 GDI Sprite Pool + DXGI Hold)", "常驻显示（Zero-D3D11 GDI Sprite Pool + DXGI Hold）", "常時表示（Zero-D3D11 GDI Sprite Pool + DXGI Hold）")},
                    {"key": "peek", "label": tr_opt("3D 피크(Peek) 모드 (Alt+V 4초 표시 · 평소 평면 0개 = 0.00% 손실)", "3D Peek Mode (Alt+V shows for 4s · 0 idle planes)", "3D 窥视模式（按 Alt+V 显示4秒 · 平时0图层）", "3Dピークモード（Alt+Vで4秒表示・平常時0レイヤー）")},
                    {"key": "menu_only", "label": tr_opt("2D 메뉴·지도 전용 (3D 전투 중 캡처·HUD 완전 0회)", "2D Menu & Map Only (Zero capture/HUD during 3D play)", "仅 2D 菜单与地图（3D 战斗中 0 捕获/HUD）", "2Dメニュー・地図専用（3D戦闘中はキャプチャ・HUD完全ゼロ）")},
                ],
                "compass_peek_sec": st
                    .get_setting("overlay.compass_peek_sec.v1", "4")
                    .parse::<i64>()
                    .unwrap_or(4)
                    .clamp(2, 15),
                "perf_governor_enabled": st.get_setting("overlay.perf_governor.v1", "1") != "0",
                "compositor_backend": st.get_setting("overlay.compositor_backend.v1", "auto"),
                "compositor_backend_options": [
                    {"key": "auto", "label": tr_opt("Win32 GDI Sprite Pool (권장 · Zero-D3D11/DComp · 0-Upload 이동)", "Win32 GDI Sprite Pool (Recommended · Zero-D3D11/DComp · 0-Upload Move)", "Win32 GDI Sprite Pool（推荐 · 零 D3D11/DComp · 0上传位移）", "Win32 GDI Sprite Pool（推奨・Zero-D3D11/DComp・0アップロード移動）")},
                    {"key": "gdi_layered", "label": tr_opt("Win32 GDI Sprite Pool 강제 (UpdateLayeredWindow + DeferWindowPos)", "Force Win32 GDI Sprite Pool (UpdateLayeredWindow + DeferWindowPos)", "强制 Win32 GDI Sprite Pool (UpdateLayeredWindow + DeferWindowPos)", "Win32 GDI Sprite Pool 強制 (UpdateLayeredWindow + DeferWindowPos)")},
                    {"key": "gdi_single", "label": tr_opt("Win32 GDI 단일 Tight 창 (1-HWND A/B 비교용)", "Win32 GDI Single Tight Window (1-HWND A/B test)", "Win32 GDI 单一紧凑窗口（1-HWND A/B 对比用）", "Win32 GDI 単一Tightウィンドウ（1-HWND A/B比較用）")},
                    {"key": "dcomp_layered", "label": tr_opt("GPU DirectComposition + WS_EX_LAYERED (A/B 비교용)", "GPU DirectComposition + WS_EX_LAYERED (A/B test)", "GPU DirectComposition + WS_EX_LAYERED（A/B 对比用）", "GPU DirectComposition + WS_EX_LAYERED（A/B比較用）")},
                    {"key": "dcomp_d3d11", "label": tr_opt("GPU DirectComposition MPO (WS_EX_LAYERED 제외 · A/B 비교용)", "GPU DirectComposition MPO (No WS_EX_LAYERED · A/B test)", "GPU DirectComposition MPO（无 WS_EX_LAYERED · A/B 对比用）", "GPU DirectComposition MPO（WS_EX_LAYERED除外・A/B比較用）")},
                ],
                "capture_backend": st.get_setting("overlay.capture_backend.v1", "auto"),
                "capture_backend_options": [
                    {"key": "auto", "label": tr_opt("GPU DXGI Desktop Duplication (기본 권장 · 다음 획득 직전 반환 Hold)", "GPU DXGI Desktop Duplication (Default · Release before next Acquire Hold)", "GPU DXGI 桌面复制（默认推荐 · 下次获取前释放 Hold）", "GPU DXGI Desktop Duplication（既定推奨・次回取得直前解放 Hold）")},
                    {"key": "dxgi_duplication_hold", "label": tr_opt("DXGI Duplication (MS 권장: 다음 획득 직전 ReleaseFrame)", "DXGI Duplication (MS Recommended: ReleaseFrame before next Acquire)", "DXGI Duplication（微软推荐：下次获取前 ReleaseFrame）", "DXGI Duplication（MS推奨：次回取得直前 ReleaseFrame）")},
                    {"key": "dxgi_duplication", "label": tr_opt("DXGI Duplication (즉시 ReleaseFrame · A/B 비교용)", "DXGI Duplication (Immediate ReleaseFrame · A/B test)", "DXGI Duplication（立即 ReleaseFrame · A/B 对比用）", "DXGI Duplication（即時 ReleaseFrame・A/B比較用）")},
                    {"key": "dxgi_acquire_only", "label": tr_opt("DXGI 진단: 획득·반환만 (GPU 복사·Map 생략)", "DXGI Diag: Acquire/Release only (skip GPU copy & Map)", "DXGI 诊断：仅获取与释放（跳过 GPU 拷贝与 Map）", "DXGI診断：取得・解放のみ（GPUコピー・Map省略）")},
                    {"key": "dxgi_copy_no_map", "label": tr_opt("DXGI 진단: GPU 영역 복사까지만 (CPU Map 생략)", "DXGI Diag: GPU ROI copy only (skip CPU Map)", "DXGI 诊断：仅到 GPU 区域拷贝（跳过 CPU Map）", "DXGI診断：GPU領域コピーまで（CPU Map省略）")},
                    {"key": "gdi_bitblt", "label": tr_opt("GDI BitBlt 바탕화면 DC (A/B 비교용)", "GDI BitBlt Desktop DC (A/B test)", "GDI BitBlt 桌面 DC（A/B 对比用）", "GDI BitBlt デスクトップDC（A/B比較用）")},
                    {"key": "gdi_window_dc", "label": tr_opt("GDI BitBlt 게임 창 DC (GetDC(hwnd) A/B 비교용)", "GDI BitBlt Game Window DC (GetDC(hwnd) A/B test)", "GDI BitBlt 游戏窗口 DC（GetDC(hwnd) A/B 对比用）", "GDI BitBlt ゲームウィンドウDC（GetDC(hwnd) A/B比較用）")},
                ],
                "compass_mode": "sidecar",
                "compass_mode_options": ["sidecar"],
                "hotkey_hud_enabled": st.get_setting("overlay.hotkey_hud_enabled.v1", "0") != "0",
                "hotkey_hud_alpha_pct": h_alpha,
                "hotkey_hud_auto_collapse_sec": h_col,
                "hotkey_hud_corner": st.get_setting("overlay.hotkey_hud_corner.v1", "top_left"),
                "hotkey_hud_corner_options": [
                    {"key": "top_left", "label": tr_opt("좌상단 (권장 · 무기/캐릭터 창 비침범)", "Top-Left (Recommended · non-intrusive)", "左上角（推荐 · 不遮挡武器/角色面板）", "左上（推奨・武器/キャラ欄に非干渉）")},
                    {"key": "top_right", "label": tr_opt("우상단", "Top-Right", "右上角", "右上")},
                    {"key": "bottom_left", "label": tr_opt("좌하단", "Bottom-Left", "左下角", "左下")},
                    {"key": "bottom_right", "label": tr_opt("우하단", "Bottom-Right", "右下角", "右下")},
                ],
                "vision_engine": "opencv_v2",
            });
            let mut out = payload.clone();
            if let Some(obj) = out.as_object_mut() {
                obj.insert("settings".into(), payload);
            }
            (200, out)
        }
        (&Method::Post, "/api/settings/overlay") => {
            let st = store.lock().unwrap();
            if let Some(raw_lang_val) = body.get("ui_language") {
                let Some(lang) = raw_lang_val.as_str() else {
                    let cur_l = st.ui_language();
                    let cur_rev = st.current_db_revision();
                    return (
                        400,
                        json!({
                            "ok": false,
                            "error": "ui_language 필드는 문자열이어야 합니다.",
                            "ui_language": cur_l,
                            "db_revision": cur_rev,
                            "settings": {"ui_language": cur_l},
                        }),
                    );
                };
                if let Err(err) = st.set_ui_language_checked(lang) {
                    let cur_l = st.ui_language();
                    let cur_rev = st.current_db_revision();
                    return (
                        err.http_status(),
                        json!({
                            "ok": false,
                            "error": err.message(),
                            "ui_language": cur_l,
                            "db_revision": cur_rev,
                            "settings": {"ui_language": cur_l},
                        }),
                    );
                }
            }
            if let Some(ap) = body
                .get("apply_preset")
                .or_else(|| body.get("ux_preset"))
                .and_then(Value::as_str)
            {
                if body.get("apply_preset").is_some() {
                    st.apply_ux_preset(ap);
                } else {
                    let norm_p = match ap.trim().to_ascii_lowercase().as_str() {
                        "minimal" => "minimal",
                        "detailed" => "detailed",
                        _ => "smart",
                    };
                    st.set_setting("overlay.ux_preset.v1", norm_p);
                }
            }
            if let Some(smp) = body.get("smart_migration_prompt").and_then(Value::as_bool) {
                st.set_setting("overlay.smart_migration_prompt.v1", if smp { "1" } else { "0" });
            }
            if let Some(sdm) = body.get("slot_display_mode").and_then(Value::as_str) {
                let norm = match sdm.trim().to_ascii_lowercase().as_str() {
                    "minimal" => "minimal",
                    "detailed" => "detailed",
                    _ => "context",
                };
                st.set_setting("overlay.slot_display_mode.v1", norm);
            }
            if let Some(hd) = body.get("hover_density").and_then(Value::as_str) {
                let norm = match hd.trim().to_ascii_lowercase().as_str() {
                    "minimal" => "minimal",
                    "detailed" => "detailed",
                    _ => "smart",
                };
                st.set_setting("overlay.hover_density.v1", norm);
                st.set_setting(
                    "hover.compact_verdict.v1",
                    if norm == "detailed" { "0" } else { "1" },
                );
            }
            if let Some(fm_en) = body.get("focus_mode_enabled").and_then(Value::as_bool) {
                st.set_setting("overlay.focus_mode.v1", if fm_en { "1" } else { "0" });
            }
            if let Some(tp) = body.get("track_prof_slots").and_then(Value::as_bool) {
                st.set_setting("overlay.track_prof_slots.v1", if tp { "1" } else { "0" });
            }
            if let Some(tc) = body.get("track_cosmetic_slots").and_then(Value::as_bool) {
                st.set_setting("overlay.track_cosmetic_slots.v1", if tc { "1" } else { "0" });
            }
            if let Some(dhk) = body.get("detail_hold_key").and_then(Value::as_str) {
                let norm = match dhk.trim().to_ascii_lowercase().as_str() {
                    "shift" | "ctrl" | "v" | "off" => dhk.trim().to_ascii_lowercase(),
                    _ => "alt".to_string(),
                };
                st.set_setting("overlay.detail_hold_key.v1", &norm);
            }
            if let Some(hhk) = body.get("help_hold_key").and_then(Value::as_str) {
                let norm = match hhk.trim().to_ascii_lowercase().as_str() {
                    "f1" | "off" => hhk.trim().to_ascii_lowercase(),
                    _ => "alt_slash".to_string(),
                };
                st.set_setting("overlay.help_hold_key.v1", &norm);
            }
            if let Some(cpo) = body.get("compass_primary_only").and_then(Value::as_bool) {
                st.set_setting("overlay.compass_primary_only.v1", if cpo { "1" } else { "0" });
            }
            if let Some(csb) = body.get("compass_show_bookmarks").and_then(Value::as_bool) {
                st.set_setting("overlay.compass_show_bookmarks.v1", if csb { "1" } else { "0" });
            }
            if let Some(hp) = body.get("high_price").and_then(Value::as_i64) {
                st.set_setting("hover.price.v1", &hp.max(1).to_string());
            }
            if let Some(fa) = body.get("future_alpha_pct").and_then(Value::as_i64) {
                st.set_setting("overlay.future_alpha.v1", &fa.clamp(10, 100).to_string());
            }
            if let Some(ma_pct) = body.get("mastery_alpha_pct").and_then(Value::as_i64) {
                st.set_setting("overlay.mastery_alpha.v1", &ma_pct.clamp(35, 100).to_string());
            }
            if let Some(od) = body.get("onboarding_dismissed").and_then(Value::as_bool) {
                st.set_setting("onboarding.dismissed.v1", if od { "1" } else { "0" });
            }
            if let Some(hc) = body.get("hover_compact").and_then(Value::as_bool) {
                st.set_setting("hover.compact_verdict.v1", if hc { "1" } else { "0" });
            }
            if let Some(hs) = body.get("hover_skin").and_then(Value::as_str) {
                st.set_setting("overlay.hover_skin.v1", hs.trim());
            }
            if let Some(cv) = body.get("capture_visible").and_then(Value::as_bool) {
                st.set_setting("overlay.capture_visible.v1", if cv { "1" } else { "0" });
            }
            if let Some(pp) = body.get("protect_prof_mats").and_then(Value::as_bool) {
                st.set_setting("overlay.protect_prof_mats.v1", if pp { "1" } else { "0" });
            }
            if let Some(rk) = body.get("radial_key").and_then(Value::as_str) {
                st.set_setting("overlay.radial_key.v1", rk.trim());
            }
            if let Some(mk) = body.get("map_bookmark_key").and_then(Value::as_str) {
                st.set_setting("overlay.map_bookmark_key.v1", mk.trim());
            }
            if let Some(tk) = body.get("map_temp_bookmark_key").and_then(Value::as_str) {
                st.set_setting("overlay.map_temp_bookmark_key.v1", tk.trim());
            }
            if let Some(dk) = body.get("map_bookmark_delete_key").and_then(Value::as_str) {
                st.set_setting("overlay.map_bookmark_delete_key.v1", dk.trim());
            }
            if let Some(ma) = body.get("map_auto_open").and_then(Value::as_bool) {
                overlay.map_auto_open.store(ma, Ordering::Relaxed);
                st.set_setting("overlay.map_auto_open.v1", if ma { "1" } else { "0" });
            }
            if let Some(ch) = body.get("compass_hud_enabled").and_then(Value::as_bool) {
                st.set_setting("overlay.compass_hud.v1", if ch { "1" } else { "0" });
            }
            let mut c_filter = overlay.compass_filter();
            let mut c_filter_changed = false;
            let has_granular_compass = body.get("compass_filter_mode").is_some()
                || body.get("compass_show_pings").is_some()
                || body.get("compass_show_story").is_some()
                || body.get("compass_show_daily").is_some();
            if let Some(fm) = body.get("compass_filter_mode").and_then(Value::as_str) {
                if let Some(preset) = CompassFilterConfig::from_mode_str(fm) {
                    c_filter = preset;
                    c_filter_changed = true;
                }
            }
            if let Some(sp) = body.get("compass_show_pings").and_then(Value::as_bool) {
                c_filter.show_pings = sp;
                c_filter_changed = true;
            }
            if let Some(ss) = body.get("compass_show_story").and_then(Value::as_bool) {
                c_filter.show_story = ss;
                c_filter_changed = true;
            }
            if let Some(sd) = body.get("compass_show_daily").and_then(Value::as_bool) {
                c_filter.show_daily = sd;
                c_filter_changed = true;
            }
            if !has_granular_compass {
                if let Some(sq) = body.get("compass_show_quests").and_then(Value::as_bool) {
                    c_filter.show_story = sq;
                    c_filter.show_daily = sq;
                    c_filter_changed = true;
                }
            }
            if c_filter_changed {
                overlay.set_compass_filter(c_filter);
                c_filter.save_to_store(&st);
            }
            if let Some(dm) = body.get("compass_display_mode").and_then(Value::as_str) {
                let norm = match dm.trim().to_ascii_lowercase().as_str() {
                    "peek" | "menu_only" => dm.trim().to_ascii_lowercase(),
                    _ => "always".to_string(),
                };
                st.set_setting("overlay.compass_display_mode.v1", &norm);
            }
            if let Some(ps) = body.get("compass_peek_sec").and_then(Value::as_i64) {
                st.set_setting("overlay.compass_peek_sec.v1", &ps.clamp(2, 15).to_string());
            }
            if let Some(pg) = body.get("perf_governor_enabled").and_then(Value::as_bool) {
                st.set_setting("overlay.perf_governor.v1", if pg { "1" } else { "0" });
            }
            if let Some(cb) = body.get("compositor_backend").and_then(Value::as_str) {
                let norm = match cb.trim().to_ascii_lowercase().as_str() {
                    "dcomp_d3d11" | "dcomp_layered" | "gdi_layered" | "gdi_single" => {
                        cb.trim().to_ascii_lowercase()
                    }
                    _ => "auto".to_string(),
                };
                st.set_setting("overlay.compositor_backend.v1", &norm);
            }
            if let Some(capb) = body.get("capture_backend").and_then(Value::as_str) {
                let norm = match capb.trim().to_ascii_lowercase().as_str() {
                    "dxgi_duplication"
                    | "dxgi_duplication_hold"
                    | "dxgi_acquire_only"
                    | "dxgi_acquire_only_hold"
                    | "dxgi_copy_no_map"
                    | "gdi_bitblt"
                    | "gdi_window_dc" => capb.trim().to_ascii_lowercase(),
                    _ => "auto".to_string(),
                };
                st.set_setting("overlay.capture_backend.v1", &norm);
            }
            if let Some(he) = body.get("hotkey_hud_enabled").and_then(Value::as_bool) {
                st.set_setting("overlay.hotkey_hud_enabled.v1", if he { "1" } else { "0" });
            }
            if let Some(ha) = body.get("hotkey_hud_alpha_pct").and_then(Value::as_i64) {
                st.set_setting("overlay.hotkey_hud_alpha.v1", &ha.clamp(20, 95).to_string());
            }
            if let Some(hs_sec) = body.get("hotkey_hud_auto_collapse_sec").and_then(Value::as_i64) {
                st.set_setting(
                    "overlay.hotkey_hud_collapse_sec.v1",
                    &hs_sec.clamp(0, 60).to_string(),
                );
            }
            if let Some(hcor) = body.get("hotkey_hud_corner").and_then(Value::as_str) {
                st.set_setting("overlay.hotkey_hud_corner.v1", hcor.trim());
            }
            drop(st);
            dispatch_api(
                &Method::Get,
                "/api/settings/overlay",
                q,
                body,
                store,
                overlay,
                on_quit,
            )
        }
        (&Method::Get, "/api/samples")
        | (&Method::Post, "/api/samples/hotkey")
        | (&Method::Post, "/api/samples/watch")
        | (&Method::Post, "/api/samples/import-folder") => {
            (200, json!({"ok": true, "total": 0, "samples": []}))
        }
        (&Method::Get, "/api/diagnostics/overlay-locale") => {
            let st = store.lock().unwrap();
            let snap = crate::overlay_runtime::build_prerender_locale_diagnostic_json(&st, overlay);
            (200, snap)
        }
        (&Method::Get, "/api/diagnostics/hud") => {
            let sess = overlay.hud_diag_session.lock().unwrap().clone();
            let mut tel = overlay.telemetry.lock().unwrap().clone();
            tel.diag_build_version = pa_db::ENGINE_VERSION.into();
            tel.diag_generation = sess.generation;
            tel.diag_started_utc_ms = sess.started_utc_ms;
            tel.diag_elapsed_ms = sess.started_mono.elapsed().as_millis() as u64;
            tel.hud_diag_mode = sess.mode.clone();
            tel.active_stages = HudDiagSessionConfig::active_stages_for_mode(&sess.mode)
                .into_iter()
                .map(String::from)
                .collect();
            tel.ephemeral_overrides_active = sess.has_ephemeral_overrides();
            tel.beacon_detect_enabled = sess.beacon_detect_enabled;
            tel.polar_calibration_enabled = sess.polar_calibration_enabled;
            (
                200,
                json!({
                    "engine": "pure_rust_phase_c_inprocess",
                    "python_gil": false,
                    "hud_diag_mode": sess.mode,
                    "diag_generation": sess.generation,
                    "ephemeral_overrides": {
                        "active": sess.has_ephemeral_overrides(),
                        "capture_backend": sess.capture_backend_override,
                        "compositor_backend": sess.compositor_backend_override,
                        "poll_ms": sess.poll_ms_override,
                        "present_ms": sess.present_ms_override,
                        "pacing_mode": sess.pacing_mode_override,
                    },
                    "supported_modes": [
                        "full",
                        "top_hud_off",
                        "off",
                        "capture_only",
                        "detect_only",
                        "render_static",
                        "render_only",
                        "compass_only"
                    ],
                    "telemetry": tel,
                }),
            )
        }
        (&Method::Post, "/api/diagnostics/hud") => {
            let mut bump_gen = false;
            let mut sess = overlay.hud_diag_session.lock().unwrap().clone();

            if let Some(m) = body
                .get("mode")
                .or_else(|| body.get("hud_diag_mode"))
                .and_then(Value::as_str)
            {
                let norm = m.trim().to_lowercase();
                if !matches!(
                    norm.as_str(),
                    "full"
                        | "top_hud_off"
                        | "off"
                        | "capture_only"
                        | "detect_only"
                        | "render_static"
                        | "render_only"
                        | "compass_only"
                ) {
                    return (
                        400,
                        json!({"error": format!("지원하지 않는 HUD 진단 모드입니다: '{norm}'")}),
                    );
                }
                if sess.mode != norm {
                    sess.mode = norm;
                    bump_gen = true;
                }
            }
            if body.get("clear_overrides").and_then(Value::as_bool) == Some(true) {
                if sess.has_ephemeral_overrides()
                    || !sess.beacon_detect_enabled
                    || !sess.polar_calibration_enabled
                {
                    bump_gen = true;
                }
                sess.capture_backend_override = None;
                sess.compositor_backend_override = None;
                sess.poll_ms_override = None;
                sess.present_ms_override = None;
                sess.pacing_mode_override = None;
                sess.beacon_detect_enabled = true;
                sess.polar_calibration_enabled = true;
            }
            if let Some(cap_ov) = body.get("capture_backend_override") {
                let next_ov = cap_ov
                    .as_str()
                    .map(|s| s.trim().to_ascii_lowercase())
                    .filter(|s| !s.is_empty() && s != "saved" && s != "none");
                if let Some(ref c) = next_ov {
                    if !matches!(
                        c.as_str(),
                        "auto"
                            | "dxgi_duplication"
                            | "dxgi_duplication_hold"
                            | "dxgi_acquire_only"
                            | "dxgi_acquire_only_hold"
                            | "dxgi_copy_no_map"
                            | "gdi_bitblt"
                            | "gdi_window_dc"
                    ) {
                        return (
                            400,
                            json!({"error": format!("지원하지 않는 임시 캡처 백엔드입니다: '{c}'")}),
                        );
                    }
                }
                if sess.capture_backend_override != next_ov {
                    sess.capture_backend_override = next_ov;
                    bump_gen = true;
                }
            }
            if let Some(comp_ov) = body.get("compositor_backend_override") {
                let next_ov = comp_ov
                    .as_str()
                    .map(|s| s.trim().to_ascii_lowercase())
                    .filter(|s| !s.is_empty() && s != "saved" && s != "none");
                if let Some(ref c) = next_ov {
                    if !matches!(
                        c.as_str(),
                        "auto"
                            | "dcomp_d3d11"
                            | "dcomp_layered"
                            | "gdi_layered"
                            | "gdi_sprite_pool"
                            | "gdi_single"
                    ) {
                        return (
                            400,
                            json!({"error": format!("지원하지 않는 임시 합성 백엔드입니다: '{c}'")}),
                        );
                    }
                }
                if sess.compositor_backend_override != next_ov {
                    sess.compositor_backend_override = next_ov;
                    bump_gen = true;
                }
            }
            if let Some(pm_val) = body.get("poll_ms_override") {
                let next_pm = pm_val
                    .as_u64()
                    .filter(|&v| v > 0)
                    .map(|v| v.clamp(8, 500));
                if sess.poll_ms_override != next_pm {
                    sess.poll_ms_override = next_pm;
                    bump_gen = true;
                }
            }
            if let Some(pr_val) = body.get("present_ms_override") {
                let next_pr = pr_val
                    .as_u64()
                    .filter(|&v| v > 0)
                    .map(|v| v.clamp(4, 250));
                if sess.present_ms_override != next_pr {
                    sess.present_ms_override = next_pr;
                    bump_gen = true;
                }
            }
            if let Some(pm_str) = body.get("pacing_mode_override") {
                let next_pacing = pm_str
                    .as_str()
                    .map(|s| s.trim().to_ascii_lowercase())
                    .filter(|s| !s.is_empty() && s != "saved" && s != "none" && s != "default");
                if let Some(ref p) = next_pacing {
                    if !matches!(p.as_str(), "deadline" | "legacy_8ms") {
                        return (
                            400,
                            json!({"error": format!("Unsupported pacing_mode_override: '{p}'")}),
                        );
                    }
                }
                if sess.pacing_mode_override != next_pacing {
                    sess.pacing_mode_override = next_pacing;
                    bump_gen = true;
                }
            }
            if let Some(be) = body.get("beacon_detect_enabled").and_then(Value::as_bool) {
                if sess.beacon_detect_enabled != be {
                    sess.beacon_detect_enabled = be;
                    bump_gen = true;
                }
                overlay.beacon_detect_enabled.store(be, Ordering::Relaxed);
            }
            if let Some(pe) = body
                .get("polar_calibration_enabled")
                .and_then(Value::as_bool)
            {
                if sess.polar_calibration_enabled != pe {
                    sess.polar_calibration_enabled = pe;
                    bump_gen = true;
                }
                overlay
                    .polar_calibration_enabled
                    .store(pe, Ordering::Relaxed);
            }
            if body.get("trigger_peek").and_then(Value::as_bool) == Some(true) {
                overlay.peek_trigger_gen.fetch_add(1, Ordering::AcqRel);
            }
            let explicit_reset =
                body.get("reset_counters").and_then(Value::as_bool) == Some(true);
            if explicit_reset {
                bump_gen = true;
            }
            if bump_gen {
                sess.bump_generation();
                overlay.reset_stats_gen.fetch_add(1, Ordering::AcqRel);
            }
            if let Ok(mut m_guard) = overlay.hud_diag_mode.lock() {
                *m_guard = sess.mode.clone();
            }
            if let Ok(mut s_guard) = overlay.hud_diag_session.lock() {
                *s_guard = sess.clone();
            }
            if bump_gen {
                if let Ok(mut tel) = overlay.telemetry.lock() {
                    tel.diag_build_version = pa_db::ENGINE_VERSION.into();
                    tel.diag_generation = sess.generation;
                    tel.diag_started_utc_ms = sess.started_utc_ms;
                    tel.diag_elapsed_ms = 0;
                    tel.hud_diag_mode = sess.mode.clone();
                    tel.active_stages = HudDiagSessionConfig::active_stages_for_mode(&sess.mode)
                        .into_iter()
                        .map(String::from)
                        .collect();
                    tel.ephemeral_overrides_active = sess.has_ephemeral_overrides();
                    tel.beacon_detect_enabled = sess.beacon_detect_enabled;
                    tel.polar_calibration_enabled = sess.polar_calibration_enabled;
                    tel.compass_visible_ms = 0;
                    tel.compass_frames = 0;
                    tel.compass_sprite_uploads = 0;
                    tel.compass_sprite_moves = 0;
                    tel.compass_dcomp_commits = 0;
                    tel.compass_skipped_unchanged = 0;
                    tel.compass_dxgi_unchanged_skips = 0;
                    tel.compass_rate_limited_skips = 0;
                    tel.compass_hidden_empty_fov = 0;
                    tel.compass_submit_failures = 0;
                    tel.compass_stale_gen_discards = 0;
                    tel.compass_capture_attempts = 0;
                    tel.compass_capture_successes = 0;
                    tel.compass_capture_failures = 0;
                    tel.compass_capture_fallbacks = 0;
                    tel.compass_detect_attempts = 0;
                    tel.compass_detect_successes = 0;
                    tel.compass_detect_failures = 0;
                    tel.compass_last_frame_seq = 0;
                    tel.compass_prev_slot_reuses = 0;
                    tel.compass_slot_age_last_us = 0;
                    tel.compass_slot_age_p99_us = 0;
                    tel.compass_capture_samples = 0;
                    tel.compass_detect_samples = 0;
                    tel.compass_capture_us = 0;
                    tel.compass_detect_us = 0;
                    tel.compass_render_prep_us = 0;
                    tel.compass_render_miss_us = 0;
                    tel.compass_render_us = 0;
                    tel.compass_submit_us = 0;
                    tel.compass_submit_inclusive_us = 0;
                    tel.compass_e2e_last_us = 0;
                    tel.compass_capture_p99_us = 0;
                    tel.compass_detect_p99_us = 0;
                    tel.compass_render_p99_us = 0;
                    tel.compass_submit_p99_us = 0;
                    tel.compass_e2e_p99_us = 0;
                    tel.compass_stage_stats = Default::default();
                    tel.dxgi_access_lost_count = 0;
                    tel.compass_beacon_heading_assists = 0;
                    tel.compass_beacon_pos_fixes = 0;
                    tel.governor_throttle_count = 0;
                    tel.compass_ema_total_us = 0;
                    tel.map_indicator_probes = 0;
                    tel.map_patch_probes = 0;
                    tel.map_full_captures = 0;
                    tel.map_pins_uploads = 0;
                    tel.map_pins_render_us = 0;
                    tel.map_pins_submit_us = 0;
                    tel.map_drag_moves = 0;
                    tel.matcher_queries = 0;
                    tel.matcher_center_hits = 0;
                    tel.matcher_shift_retries = 0;
                    tel.matcher_chroma_rejects = 0;
                    tel.hover_hits = 0;
                    tel.stash_scans = 0;
                    tel.growth_scans = 0;
                    tel.compass_pacing_mode = sess.effective_pacing_mode().into();
                    tel.compass_changed_before_due = 0;
                    tel.compass_max_consecutive_rate_skips = 0;
                    tel.compass_gdi_batches = 0;
                    tel.compass_dcomp_real_commits = 0;
                    tel.compass_mixed_upload_move_frames = 0;
                    tel.compass_uploaded_pixels = 0;
                    tel.compass_window_show_ops = 0;
                    tel.compass_window_hide_ops = 0;
                    tel.compass_window_move_ops = 0;
                    tel.compass_defer_batch_us = 0;
                    tel.compass_defer_batch_fallbacks = 0;
                    tel.compass_defer_batch_failures = 0;
                    tel.dxgi_no_new_desktop_frame = 0;
                    tel.dxgi_pointer_only = 0;
                    tel.dxgi_newest_not_ready = 0;
                    tel.dxgi_older_ready = 0;
                    tel.dxgi_no_ready_slot = 0;
                    tel.heading_samples_accepted = 0;
                    tel.heading_samples_interpolated_same = 0;
                    tel.heading_samples_superseded_before_submit = 0;
                    tel.heading_samples_rejected_empty = 0;
                    tel.heading_samples_rejected_spike = 0;
                    tel.heading_samples_unchanged_skip = 0;
                    tel.heading_samples_hidden_discard = 0;
                    tel.heading_samples_submit_failed = 0;
                    tel.heading_reject_streak_max_us = 0;
                    tel.beacon_fix_jump_deg_x100_max = 0;
                }
            }
            let tel = overlay.telemetry.lock().unwrap().clone();
            (
                200,
                json!({
                    "ok": true,
                    "engine": "pure_rust_phase_c_inprocess",
                    "hud_diag_mode": sess.mode,
                    "diag_generation": sess.generation,
                    "ephemeral_overrides": {
                        "active": sess.has_ephemeral_overrides(),
                        "capture_backend": sess.capture_backend_override,
                        "compositor_backend": sess.compositor_backend_override,
                        "poll_ms": sess.poll_ms_override,
                        "present_ms": sess.present_ms_override,
                        "pacing_mode": sess.pacing_mode_override,
                    },
                    "telemetry": tel,
                }),
            )
        }
        (&Method::Get, "/api/hub") | (&Method::Get, "/api/games") => {
            let st = store.lock().unwrap();
            let inc = q.get("include_templates").map(String::as_str) == Some("1");
            (200, st.build_games_hub_json(inc))
        }
        (&Method::Post, "/api/hub/acknowledge") => {
            let mut st = store.lock().unwrap();
            let requested_gid = body
                .get("game_id")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .unwrap_or(&st.spec.game_id)
                .to_string();
            let skip = body.get("skip_hub_on_startup").and_then(Value::as_bool);
            let root = st.workspace_root.clone();
            let packs = discover_game_packs(&root, false);
            let Some((target_spec, _)) = packs
                .into_iter()
                .find(|(s, _)| s.game_id.eq_ignore_ascii_case(&requested_gid))
            else {
                return (
                    400,
                    json!({"error": format!("등록되지 않은 게임 팩입니다: '{requested_gid}'")}),
                );
            };
            let canonical_gid = target_spec.game_id.clone();
            if !st.spec.game_id.eq_ignore_ascii_case(&canonical_gid) {
                match NativeStore::open_for_game(&root, &canonical_gid, None) {
                    Ok(new_store) => {
                        *st = new_store;
                        overlay.reload_templates.store(true, Ordering::Release);
                    }
                    Err(e) => return (400, json!({"error": e})),
                }
            }
            let mut cfg = load_launcher_config();
            cfg.active_game_id = canonical_gid.clone();
            let ver = if target_spec.safety.policy_version.is_empty() {
                "v1".to_string()
            } else {
                target_spec.safety.policy_version.clone()
            };
            cfg.acknowledged_policies.insert(canonical_gid, ver);
            if let Some(sk) = skip {
                cfg.skip_hub_on_startup = sk;
            }
            save_launcher_config(&cfg);
            (200, st.build_games_hub_json(false))
        }
        (&Method::Post, "/api/hub/bootstrap-starter") => {
            let mut st = store.lock().unwrap();
            let before = st.total_active_items();
            st.seed_starter_items_if_empty();
            let after = st.total_active_items();
            (
                200,
                json!({
                    "ok": true,
                    "imported_items": after.saturating_sub(before).max(after),
                    "active_item_count": after,
                    "message": format!("내장 카탈로그 {after}종이 준비되어 있습니다."),
                }),
            )
        }
        (&Method::Post, "/api/onboarding/auto-import") => {
            let mut st = store.lock().unwrap();
            match st.onboarding_auto_import(&body) {
                Ok(v) => {
                    overlay.reload_templates.store(true, Ordering::Release);
                    (200, v)
                }
                Err(e) => (400, json!({"ok": false, "error": e})),
            }
        }
        (&Method::Post, "/api/onboarding/upload") => {
            let mut st = store.lock().unwrap();
            match st.onboarding_upload(&body) {
                Ok(v) => {
                    overlay.reload_templates.store(true, Ordering::Release);
                    (200, v)
                }
                Err(e) => (400, json!({"ok": false, "error": e})),
            }
        }
        (&Method::Post, "/api/games/select") => {
            let mut st = store.lock().unwrap();
            let root = st.workspace_root.clone();
            let switched_game = body
                .get("game_id")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(String::from);
            if let Some(ref gid) = switched_game {
                if !st.spec.game_id.eq_ignore_ascii_case(gid) {
                    match NativeStore::open_for_game(&root, gid, None) {
                        Ok(new_store) => {
                            overlay.sync_from_store(&new_store);
                            *st = new_store;
                            overlay.reload_templates.store(true, Ordering::Release);
                        }
                        Err(e) => return (400, json!({"error": e})),
                    }
                }
            }
            let mut cfg = load_launcher_config();
            if let Some(sk) = body.get("skip_hub_on_startup").and_then(Value::as_bool) {
                cfg.skip_hub_on_startup = sk;
            }
            if let Some(mt) = body.get("start_minimized_to_tray").and_then(Value::as_bool) {
                cfg.start_minimized_to_tray = mt;
            }
            cfg.active_game_id = st.spec.game_id.clone();
            save_launcher_config(&cfg);
            (200, st.build_games_hub_json(false))
        }
        (&Method::Get, "/api/preflight") => {
            let ocr_langs = pa_vision::available_winrt_ocr_languages();
            let tel = overlay.telemetry.lock().unwrap().clone();
            let (total_items, ui_lang) = {
                let st = store.lock().unwrap();
                (st.total_active_items(), st.ui_language())
            };
            let ocr_ready = !ocr_langs.is_empty();
            let (lbl_rust, det_rust, lbl_sql, det_sql, lbl_ico, det_ico, lbl_ocr, ocr_detail) = match ui_lang.as_str() {
                "en" => (
                    "Pure Native Rust Engine",
                    "Zero Python/GIL dependency · In-process Win32/DComp overlay",
                    "SQLite WAL Database",
                    format!("{} active catalog items loaded", total_items),
                    "Learned Icon Templates",
                    format!("{} square · {} wide weapon icons", tel.learned_square_templates, tel.learned_wide_templates),
                    "Windows WinRT In-Memory OCR",
                    if ocr_ready {
                        format!("Live OCR ready ({})", ocr_langs.join(", "))
                    } else {
                        "Windows OCR pack not detected — icon, map & compass work immediately; install an OCR language pack in Windows Settings > Time & language for text scans (F5/[).".to_string()
                    },
                ),
                "zh" => (
                    "纯原生 Rust 引擎",
                    "零 Python/GIL 依赖 · 进程内硬件合成覆盖层",
                    "SQLite WAL 数据库",
                    format!("已加载 {} 种有效物品", total_items),
                    "已学习图标模板",
                    format!("常规 {} 件 · 武器 {} 件", tel.learned_square_templates, tel.learned_wide_templates),
                    "Windows WinRT 内存 OCR",
                    if ocr_ready {
                        format!("实时识别已就绪 ({})", ocr_langs.join(", "))
                    } else {
                        "未检测到 Windows OCR 语言包 — 图标、地图与罗盘立即可用；如需文本扫描(F5/[)，请在 Windows 设置 > 时间和语言中添加语言包(光学字符识别)。".to_string()
                    },
                ),
                "ja" => (
                    "純粋ネイティブ Rust エンジン",
                    "Python/GIL 依存ゼロ · インプロセス GPU オーバーレイ",
                    "SQLite WAL データベース",
                    format!("有効アイテム {}種 ロード済み", total_items),
                    "学習済みアイコンテンプレート",
                    format!("一般 {}件 · 武器 {}件", tel.learned_square_templates, tel.learned_wide_templates),
                    "Windows WinRT インメモリ OCR",
                    if ocr_ready {
                        format!("リアルタイム読取準備完了 ({})", ocr_langs.join(", "))
                    } else {
                        "Windows OCR 言語パック未検出 — アイコン・地図・コンパスは即時動作します。テキストスキャン(F5/[)には Windows 設定 > 時刻と言語から OCR 言語パックを追加してください。".to_string()
                    },
                ),
                _ => (
                    "순수 네이티브 Rust 엔진",
                    "Python / GIL 의존성 0개 · 인프로세스 Win32 ARGB 오버레이",
                    "SQLite WAL 데이터베이스",
                    format!("활성 품목 {}종 로드됨", total_items),
                    "학습된 아이콘 템플릿",
                    format!("일반 {}건 · 무기 {}건", tel.learned_square_templates, tel.learned_wide_templates),
                    "Windows WinRT 인메모리 OCR",
                    if ocr_ready {
                        format!("실시간 판독 준비 완료 ({})", ocr_langs.join(", "))
                    } else {
                        "Windows OCR 언어팩 미감지 — 아이콘·지도·나침반은 즉시 동작하며, 텍스트 스캔(F5/[)은 Windows 설정 > 시간 및 언어 > 언어 및 지역에서 한국어 언어팩(광학 문자 인식) 추가 시 활성화됩니다.".to_string()
                    },
                ),
            };
            (
                200,
                json!({
                    "ok": true,
                    "version": ENGINE_VERSION,
                    "ocr_languages": ocr_langs,
                    "checks": [
                        {"id": "native_rust", "ok": true, "status": "ok", "label": lbl_rust, "detail": det_rust},
                        {"id": "sqlite_wal", "ok": true, "status": "ok", "label": lbl_sql, "detail": det_sql},
                        {"id": "learned_icons", "ok": true, "status": "ok", "label": lbl_ico, "detail": det_ico},
                        {"id": "winrt_ocr", "ok": ocr_ready, "status": if ocr_ready { "ok" } else { "warn" }, "label": lbl_ocr, "detail": ocr_detail},
                    ]
                }),
            )
        }
        (&Method::Get, "/api/onboarding/status") => {
            let st = store.lock().unwrap();
            (200, st.build_onboarding_status_json())
        }
        (&Method::Post, "/api/system/shutdown") => {
            overlay.stop.store(true, Ordering::Release);
            on_quit();
            (200, json!({"ok": true, "shutting_down": true}))
        }
        (&Method::Get, "/api/system/build-identity") => {
            let exe_info = std::env::current_exe().ok().and_then(|p| {
                let (sz, sha) = sha256_file_upper_hex(&p).ok()?;
                let install_manifest_p = p.parent().map(|d| d.join("INSTALL_MANIFEST.json"));
                let install_manifest = install_manifest_p
                    .and_then(|mp| fs::read(&mp).ok())
                    .and_then(|b| serde_json::from_slice::<Value>(&b).ok());
                Some((p.display().to_string(), sz, sha, install_manifest))
            });
            match exe_info {
                Some((exe_path, exe_size, exe_sha, install_manifest)) => (
                    200,
                    json!({
                        "ok": true,
                        "version": ENGINE_VERSION,
                        "root_version": ROOT_VERSION,
                        "release_build_id": release_build_id(),
                        "exe_path": exe_path,
                        "exe_size": exe_size,
                        "exe_sha256": exe_sha,
                        "exe_sha256_short": &exe_sha[..8.min(exe_sha.len())],
                        "install_manifest": install_manifest,
                    }),
                ),
                None => (
                    500,
                    json!({
                        "ok": false,
                        "version": ENGINE_VERSION,
                        "release_build_id": release_build_id(),
                        "error": "실행 파일 해시를 계산할 수 없습니다.",
                    }),
                ),
            }
        }
        (&Method::Get, "/api/system/check-update") => {
            let ui_lang = store.lock().map(|st| st.ui_language()).unwrap_or_else(|_| "ko".into());
            let cur_bid = release_build_id();
            let repo_raw = q.get("repo").map(String::as_str).unwrap_or("").trim();
            let valid_repo = repo_raw.split_once('/').is_some_and(|(o, r)| {
                !o.is_empty()
                    && !r.is_empty()
                    && o.len() <= 39
                    && r.len() <= 100
                    && !r.contains('/')
                    && !o.contains("..")
                    && !r.contains("..")
                    && o != "."
                    && r != "."
                    && o.bytes().next().is_some_and(|b| b.is_ascii_alphanumeric())
                    && r.bytes().next().is_some_and(|b| b.is_ascii_alphanumeric())
                    && o.chars()
                        .all(|c| c.is_ascii_alphanumeric() || c == '-')
                    && r.chars()
                        .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
            });
            if !valid_repo {
                return (
                    400,
                    json!({"ok": false, "error": "유효한 저장소(owner/repo) 파라미터가 필요합니다."}),
                );
            }
            let api_url = std::env::var("PA_TEST_UPDATE_CHECK_URL")
                .ok()
                .map(|s| s.trim().to_string())
                .filter(|s| s.starts_with("http://127.0.0.1:"))
                .unwrap_or_else(|| format!("https://api.github.com/repos/{repo_raw}/releases/latest"));
            match winhttp_get_bytes(&api_url, "PlayAssistant-UpdateCheck/1.0", 6_000) {
                Ok((200, body_bytes)) => {
                    let parsed: Value =
                        serde_json::from_slice(&body_bytes).unwrap_or_else(|_| json!({}));
                    let tag = parsed
                        .get("tag_name")
                        .and_then(Value::as_str)
                        .unwrap_or("")
                        .trim()
                        .to_string();
                    let html_url = parsed
                        .get("html_url")
                        .and_then(Value::as_str)
                        .unwrap_or("")
                        .to_string();
                    let rel_body = parsed
                        .get("body")
                        .and_then(Value::as_str)
                        .unwrap_or("");
                    let (rem_bid, rem_sha) = extract_remote_build_meta(rel_body);
                    let cur_sha_opt = if rem_sha.is_some() {
                        std::env::current_exe()
                            .ok()
                            .and_then(|p| sha256_file_upper_hex(&p).ok().map(|(_, h)| h))
                    } else {
                        None
                    };
                    (
                        200,
                        evaluate_remote_update_status(
                            ENGINE_VERSION,
                            cur_bid,
                            cur_sha_opt.as_deref(),
                            &tag,
                            &html_url,
                            rem_bid.as_deref(),
                            rem_sha.as_deref(),
                            &ui_lang,
                        ),
                    )
                }
                Ok((404, _)) => (
                    200,
                    json!({
                        "ok": true,
                        "status": "no_remote_release",
                        "current_version": ENGINE_VERSION,
                        "release_build_id": cur_bid,
                        "latest_tag": "",
                        "update_available": false,
                        "repair_available": false,
                        "release_url": format!("https://github.com/{repo_raw}/releases"),
                        "message": match ui_lang.as_str() {
                            "en" => format!("No public online release yet (Current v{ENGINE_VERSION})."),
                            "zh" => format!("尚无公开的在线版本（当前 v{ENGINE_VERSION}）。"),
                            "ja" => format!("公開オンラインリリースはまだありません（現在 v{ENGINE_VERSION}）。"),
                            _ => format!("아직 공개된 온라인 릴리즈가 없습니다 (현재 v{ENGINE_VERSION})."),
                        },
                    }),
                ),
                Ok((status_code, _)) => (
                    200,
                    json!({
                        "ok": false,
                        "status": "remote_http_error",
                        "current_version": ENGINE_VERSION,
                        "release_build_id": cur_bid,
                        "update_available": false,
                        "repair_available": false,
                        "message": match ui_lang.as_str() {
                            "en" => format!("Update check failed (HTTP {status_code})"),
                            "zh" => format!("检查更新失败（HTTP {status_code}）"),
                            "ja" => format!("アップデート確認失敗（HTTP {status_code}）"),
                            _ => format!("업데이트 확인 실패 (HTTP {status_code})"),
                        },
                    }),
                ),
                Err(e) => (
                    200,
                    json!({
                        "ok": false,
                        "status": "offline",
                        "current_version": ENGINE_VERSION,
                        "release_build_id": cur_bid,
                        "update_available": false,
                        "repair_available": false,
                        "message": match ui_lang.as_str() {
                            "en" => format!("Offline or unable to reach update server ({e})"),
                            "zh" => format!("当前处于离线状态或无法连接更新服务器（{e}）"),
                            "ja" => format!("オフライン、または更新サーバーに接続できません（{e}）"),
                            _ => format!("오프라인 상태이거나 업데이트 서버에 연결할 수 없습니다 ({e})"),
                        },
                    }),
                ),
            }
        }

        // ---------------------------------------------------------------------
        // Dynamic Parameterized Routes
        // ---------------------------------------------------------------------
        _ => {
            if let Some(bid_enc) = path.strip_prefix("/api/growth/custom-build/") {
                if method == &Method::Delete {
                    let bid = url_decode(bid_enc);
                    let mut st = store.lock().unwrap();
                    return match st.delete_custom_mastery_build(&bid) {
                        Ok(val) => (200, val),
                        Err(e) => (400, json!({"error": e})),
                    };
                }
            }
            if let Some(pid_str) = path.strip_prefix("/api/profiles/") {
                if method == &Method::Delete {
                    if let Ok(pid) = url_decode(pid_str).parse::<i64>() {
                        let mut st = store.lock().unwrap();
                        return match st.delete_profile(pid) {
                            Ok(p) => {
                                overlay.reload_templates.store(true, Ordering::Release);
                                (
                                    200,
                                    json!({
                                        "ok": true,
                                        "deleted_profile_id": pid,
                                        "active_profile_id": p.profile_id,
                                        "active": p,
                                        "profiles": st.list_profiles(),
                                    }),
                                )
                            }
                            Err(e) => (400, json!({"error": e})),
                        };
                    }
                }
            }
            if let Some(sid_enc) = path.strip_prefix("/api/cosmetics/") {
                if method == &Method::Delete {
                    let sid = url_decode(sid_enc);
                    let st = store.lock().unwrap();
                    return match st.delete_cosmetic(&sid) {
                        Ok(val) => {
                            overlay.reload_templates.store(true, Ordering::Release);
                            (200, val)
                        }
                        Err(e) => (400, json!({"error": e})),
                    };
                }
            }
            if let Some(rid_str) = path.strip_prefix("/api/economy/raids/") {
                if method == &Method::Delete {
                    if let Ok(rid) = rid_str.parse::<i64>() {
                        let st = store.lock().unwrap();
                        return (200, st.delete_raid_entry(rid));
                    }
                }
            }
            if path.starts_with("/api/samples/") && method == &Method::Delete {
                return (200, json!({"ok": true}));
            }
            if let Some(mid_enc) = path.strip_prefix("/api/metaforge/maps/") {
                if method == &Method::Get {
                    let mid = url_decode(mid_enc);
                    let cats: Vec<String> = q
                        .get("categories")
                        .map(|s| {
                            s.split(',')
                                .map(|t| t.trim().to_string())
                                .filter(|t| !t.is_empty())
                                .collect()
                        })
                        .unwrap_or_default();
                    let st = store.lock().unwrap();
                    return (200, st.get_metaforge_map_intel_json(&mid, &cats));
                }
            }
            if let Some(bm_id_str) = path.strip_prefix("/api/maps/bookmarks/") {
                if method == &Method::Delete {
                    if let Ok(bmid) = bm_id_str.parse::<i64>() {
                        let st = store.lock().unwrap();
                        st.delete_user_bookmark(bmid);
                        let mid = st.active_map_id.clone();
                        return (200, json!({"ok": true, "map": st.build_map_pins_json(&mid)}));
                    }
                }
            }
            if let Some(tid_str) = path.strip_prefix("/api/maps/temp-bookmarks/") {
                if method == &Method::Delete {
                    if let Ok(tid) = tid_str.parse::<i64>() {
                        let mut st = store.lock().unwrap();
                        st.remove_temp_waypoint(tid);
                        let mid = st.active_map_id.clone();
                        return (200, json!({"ok": true, "map": st.build_map_pins_json(&mid)}));
                    }
                }
            }
            if path.starts_with("/api/maps/")
                && path.ends_with("/temp-bookmarks")
                && method == &Method::Delete
            {
                let segs: Vec<&str> = path.split('/').collect();
                if segs.len() >= 5 {
                    let mid = url_decode(segs[3]).to_lowercase();
                    let mut st = store.lock().unwrap();
                    st.clear_temp_waypoints(Some(&mid));
                    return (200, json!({"ok": true, "map": st.build_map_pins_json(&mid)}));
                }
            }
            if path.starts_with("/api/maps/") && path.ends_with("/bookmarks") && method == &Method::Get {
                let segs: Vec<&str> = path.split('/').collect();
                if segs.len() >= 5 {
                    let mid = url_decode(segs[3]);
                    let st = store.lock().unwrap();
                    let mp = st.build_map_pins_json(&mid);
                    return (
                        200,
                        json!({
                            "map_id": mid,
                            "bookmarks": mp["bookmarks"],
                            "temp_bookmarks": mp["temp_bookmarks"],
                        }),
                    );
                }
            }
            if path.starts_with("/api/maps/")
                && path.ends_with("/optimize-route")
                && method == &Method::Post
            {
                let segs: Vec<&str> = path.split('/').collect();
                if segs.len() >= 5 {
                    let mid = url_decode(segs[3]).to_lowercase();
                    let mut st = store.lock().unwrap();
                    if !st.spec.supports("maps") {
                        return (
                            403,
                            json!({
                                "ok": false,
                                "error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.",
                                "supported": false,
                                "capability": "maps",
                                "applied_to_hud": false,
                            }),
                        );
                    }
                    return match st.optimize_map_route_json(&mid, body) {
                        Ok(val) => (200, val),
                        Err(e) => (
                            400,
                            json!({
                                "ok": false,
                                "error": e,
                                "applied_to_hud": false,
                                "applied_count": 0,
                            }),
                        ),
                    };
                }
            }
            if path.starts_with("/api/maps/")
                && path.ends_with("/item-spawns")
                && method == &Method::Get
            {
                let segs: Vec<&str> = path.split('/').collect();
                if segs.len() >= 5 {
                    let mid = url_decode(segs[3]);
                    let iid = q.get("item_id").map(String::as_str).unwrap_or("");
                    let st = store.lock().unwrap();
                    return (200, st.get_map_item_spawns_json(&mid, iid));
                }
            }
            if path.starts_with("/api/maps/") && path.ends_with("/floors") && method == &Method::Get {
                let segs: Vec<&str> = path.split('/').collect();
                if segs.len() >= 5 {
                    let mid = url_decode(segs[3]);
                    let st = store.lock().unwrap();
                    if !st.spec.supports("maps") {
                        return (
                            403,
                            json!({
                                "ok": false,
                                "error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.",
                                "supported": false,
                                "capability": "maps"
                            }),
                        );
                    }
                    return match st.get_map_floors_readonly_json(&mid) {
                        Ok(val) => (200, val),
                        Err(e) => (404, json!({"ok": false, "error": e.message()})),
                    };
                }
            }
            if path.starts_with("/api/maps/") && path.ends_with("/pins") && method == &Method::Get {
                let segs: Vec<&str> = path.split('/').collect();
                if segs.len() >= 5 {
                    let mid = url_decode(segs[3]);
                    let dashboard_slim = q.get("view").map(String::as_str) == Some("dashboard");
                    let mut st = store.lock().unwrap();
                    if !st.spec.supports("maps") {
                        return (403, json!({"error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.", "supported": false, "capability": "maps"}));
                    }
                    st.active_map_id = mid.clone();
                    let mut out = st.build_map_pins_json(&mid);
                    if dashboard_slim {
                        if let Some(root_obj) = out.as_object_mut() {
                            if let Some(tarr) = root_obj
                                .get_mut("dungeon_tactical_pins")
                                .and_then(Value::as_array_mut)
                            {
                                for tp in tarr {
                                    if let Some(m) = tp.as_object_mut() {
                                        for k in [
                                            "name_ko",
                                            "name_en",
                                            "name_zh",
                                            "name_ja",
                                            "note_ko",
                                            "note_en",
                                            "note_zh",
                                            "note_ja",
                                            "required_key_ko",
                                            "required_key_en",
                                            "required_key_zh",
                                            "required_key_ja",
                                        ] {
                                            m.remove(k);
                                        }
                                    }
                                }
                            }
                            if let Some(parr) = root_obj.get_mut("pins").and_then(Value::as_array_mut) {
                                for p in parr {
                                    if let Some(m) = p.as_object_mut() {
                                        for k in [
                                            "title_ko",
                                            "title_en",
                                            "title_zh",
                                            "title_ja",
                                            "landmark_ko",
                                            "landmark_en",
                                            "landmark_zh",
                                            "landmark_ja",
                                            "summary_ko",
                                            "summary_en",
                                            "summary_zh",
                                            "summary_ja",
                                            "giver_ko",
                                            "cadence_ko",
                                        ] {
                                            m.remove(k);
                                        }
                                    }
                                }
                            }
                        }
                    }
                    return (200, out);
                }
            }
            if path.starts_with("/api/items/") {
                let tail = &path["/api/items/".len()..];
                if let Some(id_enc) = tail.strip_suffix("/stock") {
                    if method == &Method::Patch {
                        let iid = url_decode(id_enc);
                        let exp_pid = match parse_expected_profile_id(body) {
                            Ok(v) => v,
                            Err(e) => return (e.http_status(), json!({"error": e.message()})),
                        };
                        let exp_gid = body.get("expected_game_id").and_then(Value::as_str);
                        let stash = match parse_nullable_qty_field(body, "stash", "창고") {
                            Ok(v) => v,
                            Err(e) => return (e.http_status(), json!({"error": e.message()})),
                        };
                        let bag = match parse_nullable_qty_field(body, "bag", "가방") {
                            Ok(v) => v,
                            Err(e) => return (e.http_status(), json!({"error": e.message()})),
                        };
                        let sp = match parse_nullable_qty_field(body, "safe_pocket", "안전 포켓") {
                            Ok(v) => v,
                            Err(e) => return (e.http_status(), json!({"error": e.message()})),
                        };
                        let tgt = if body.get("personal_target").is_some() {
                            match parse_nullable_qty_field(body, "personal_target", "개인 목표") {
                                Ok(v) => v,
                                Err(e) => return (e.http_status(), json!({"error": e.message()})),
                            }
                        } else {
                            match parse_nullable_qty_field(body, "target", "개인 목표") {
                                Ok(v) => v,
                                Err(e) => return (e.http_status(), json!({"error": e.message()})),
                            }
                        };
                        let lck = body.get("locked").and_then(Value::as_bool);
                        let rec = body.get("recipe_known").and_then(Value::as_bool);
                        let mut st = store.lock().unwrap();
                        if !st.spec.rules.has_safe_pocket && sp.flatten().unwrap_or(0) > 0 {
                            return (
                                400,
                                json!({"error": format!("현재 게임 팩('{}')은 안전 포켓/금고 기능을 지원하지 않습니다.", st.spec.display_name)}),
                            );
                        }
                        let eff_sp = if st.spec.rules.has_safe_pocket { sp } else { None };
                        if let Err(e) = st.validate_mutation_context(body) {
                            return (e.http_status(), json!({"error": e.message()}));
                        }
                        return match st.update_item_stock_and_pref_checked(
                            exp_pid, exp_gid, &iid, stash, bag, eff_sp, lck, tgt, rec,
                        ) {
                            Ok(()) => (200, json!({"ok": true, "item_id": iid, "db_revision": st.current_db_revision()})),
                            Err(e) => (e.http_status(), json!({"error": e.message()})),
                        };
                    }
                }
                if let Some(id_enc) = tail.strip_suffix("/pref") {
                    if method == &Method::Patch {
                        let iid = url_decode(id_enc);
                        let exp_pid = match parse_expected_profile_id(body) {
                            Ok(v) => v,
                            Err(e) => return (e.http_status(), json!({"error": e.message()})),
                        };
                        let exp_gid = body.get("expected_game_id").and_then(Value::as_str);
                        let lck = body.get("locked").and_then(Value::as_bool);
                        let tgt = if body.get("personal_target").is_some() {
                            match parse_nullable_qty_field(body, "personal_target", "개인 목표") {
                                Ok(v) => v,
                                Err(e) => return (e.http_status(), json!({"error": e.message()})),
                            }
                        } else {
                            match parse_nullable_qty_field(body, "target", "개인 목표") {
                                Ok(v) => v,
                                Err(e) => return (e.http_status(), json!({"error": e.message()})),
                            }
                        };
                        let rec = body.get("recipe_known").and_then(Value::as_bool);
                        let mut st = store.lock().unwrap();
                        if let Err(e) = st.validate_mutation_context(body) {
                            return (e.http_status(), json!({"error": e.message()}));
                        }
                        return match st.update_item_stock_and_pref_checked(
                            exp_pid, exp_gid, &iid, None, None, None, lck, tgt, rec,
                        ) {
                            Ok(()) => (200, json!({"ok": true, "item_id": iid, "db_revision": st.current_db_revision()})),
                            Err(e) => (e.http_status(), json!({"error": e.message()})),
                        };
                    }
                }
                if let Some(id_enc) = tail.strip_suffix("/locations") {
                    if method == &Method::Get {
                        let iid = url_decode(id_enc);
                        let map_f = q.get("map_id").map(String::as_str).unwrap_or("");
                        let st = store.lock().unwrap();
                        return (200, st.get_item_locations_json(&iid, map_f));
                    }
                }
                if !tail.contains('/') && method == &Method::Get {
                    let iid = url_decode(tail);
                    let st = store.lock().unwrap();
                    let pid = st.active_profile().profile_id;
                    let evals = st.evaluate_all_items_arc();
                    if let (Some(it), Some(ev)) = (st.get_item_by_id(&iid), evals.get(&iid)) {
                        let ui_lang = st.ui_language();
                        let disp_name = it.name_for_lang(&ui_lang);
                        let mut loc_ev = st.localize_evaluation_quests(ev, &ui_lang);
                        let decision = build_item_decision_json_lang(&loc_ev, disp_name, &ui_lang);
                        if ui_lang != "ko" {
                            if let Some(ct) = decision.get("card_title").and_then(Value::as_str) {
                                loc_ev.headline = ct.to_string();
                            }
                            if let Some(cd) = decision.get("card_detail").and_then(Value::as_str) {
                                loc_ev.action_label = cd.to_string();
                            }
                            if let Some(bs) = decision.get("badge_short").and_then(Value::as_str) {
                                loc_ev.badge_short = bs.to_string();
                            }
                        }
                        let names_map: HashMap<String, String> = st
                            .cached_items
                            .iter()
                            .map(|c| (c.id.clone(), c.name_for_lang(&ui_lang).to_string()))
                            .collect();
                        let swap_verdict = evaluate_full_bag_swap_lang(
                            &loc_ev,
                            &evals,
                            &names_map,
                            |v| st.spec.format_currency_lang(v, &ui_lang),
                            &ui_lang,
                        );
                        let vps = ev.unit_price.saturating_mul(it.stack.max(1));
                        let trader_payouts =
                            st.build_item_trader_payouts_json(it.price, &it.category);
                        let psrc = st.describe_item_price_source(it, ev);
                        let recipe_known: bool = st
                            .conn
                            .query_row(
                                "SELECT recipe_known FROM HA_ProfilePreference WHERE profile_id=?1 AND item_id=?2",
                                params![pid, iid],
                                |r| Ok(r.get::<_, i64>(0)? != 0),
                            )
                            .unwrap_or(false);
                        let mut quotes = Vec::new();
                        if let Ok(mut qstmt) = st.conn.prepare(
                            "SELECT trader, price FROM HA_quotes WHERE item_id=?1 ORDER BY price DESC",
                        ) {
                            if let Ok(qrows) = qstmt.query_map(params![iid], |r| {
                                let tr: String = r.get(0)?;
                                let pr: i64 = r.get(1)?;
                                Ok(json!({
                                    "trader": tr,
                                    "price": pr,
                                    "price_formatted": st.spec.format_currency_lang(pr, &ui_lang),
                                }))
                            }) {
                                quotes.extend(qrows.flatten());
                            }
                        }
                        return (
                            200,
                            json!({
                                "item": {
                                    "id": it.id,
                                    "item_id": it.id,
                                    "profile_id": pid,
                                    "name": disp_name,
                                    "ko": if it.ko.is_empty() { &it.en } else { &it.ko },
                                    "en": it.en,
                                    "zh": it.zh,
                                    "ja": it.ja,
                                    "category": it.category,
                                    "rarity": it.rarity,
                                    "base_price": it.price,
                                    "base_price_formatted": st.spec.format_currency_lang(it.price, &ui_lang),
                                    "price": ev.unit_price,
                                    "price_formatted": st.spec.format_currency_lang(ev.unit_price, &ui_lang),
                                    "price_source": psrc["price_source"],
                                    "price_source_label": psrc["price_source_label"],
                                    "recorded_quote_trader": psrc["recorded_quote_trader"],
                                    "recorded_quote_price": psrc["recorded_quote_price"],
                                    "recorded_quote_price_formatted": psrc["recorded_quote_price_formatted"],
                                    "reputation_expected_trader": psrc["reputation_expected_trader"],
                                    "reputation_expected_price": psrc["reputation_expected_price"],
                                    "reputation_expected_price_formatted": psrc["reputation_expected_price_formatted"],
                                    "best_trader": if ev.best_trader.is_empty() { Value::Null } else { Value::String(ev.best_trader.clone()) },
                                    "best_trader_price_formatted": st.spec.format_currency_lang(ev.unit_price, &ui_lang),
                                    "value_per_slot": vps,
                                    "value_per_slot_formatted": st.spec.format_currency_lang(vps, &ui_lang),
                                    "stack": it.stack,
                                    "stash_qty": ev.stash_qty,
                                    "bag_qty": ev.bag_qty,
                                    "safe_pocket_qty": ev.safe_pocket_qty,
                                    "locked": ev.locked,
                                    "personal_target": ev.personal_target,
                                    "recipe_known": recipe_known,
                                    "profession_material": ev.is_profession_needed,
                                    "profession_note": ev.profession_note,
                                    "is_cosmetic_needed": ev.is_cosmetic_needed,
                                    "cosmetic_need_qty": ev.cosmetic_need_qty,
                                    "cosmetic_note": ev.cosmetic_note,
                                    "swap_verdict": swap_verdict,
                                    "trader_payouts": trader_payouts,
                                    "quotes": quotes,
                                    "decision": decision,
                                },
                                "evaluation": loc_ev,
                                "trader_payouts": trader_payouts,
                                "price_formatted": st.spec.format_currency_lang(ev.unit_price, &ui_lang),
                            }),
                        );
                    }
                    return (404, json!({"error": "아이템 없음"}));
                }
            }
            (404, json!({"error": format!("Unknown endpoint: {path}")}))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_hud_diagnostics_api_ephemeral_overrides_generations_and_zero_db_mutation() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_http_hud_diag_test_{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let _ = std::fs::remove_dir_all(&tmp_dir);
        let spec_dir = tmp_dir.join("games").join("generic_test");
        std::fs::create_dir_all(&spec_dir).unwrap();
        std::fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test"}"#,
        )
        .unwrap();
        let db_path = tmp_dir.join("http_hud_diag.sqlite3");
        let st_raw = NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).unwrap();
        st_raw.set_setting("overlay.capture_backend.v1", "auto");
        st_raw.set_setting("overlay.compositor_backend.v1", "auto");
        let store = Arc::new(Mutex::new(st_raw));
        let overlay = Arc::new(SharedOverlayState::default());
        let on_quit: Arc<dyn Fn() + Send + Sync> = Arc::new(|| {});
        let q = HashMap::new();

        // 1) Initial GET /api/diagnostics/hud
        let (code0, v0) = dispatch_api(
            &Method::Get,
            "/api/diagnostics/hud",
            &q,
            &Value::Null,
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(code0, 200);
        let gen0 = v0["diag_generation"].as_u64().unwrap();
        assert_eq!(v0["hud_diag_mode"], "full");
        assert_eq!(v0["ephemeral_overrides"]["active"], false);

        // 2) Switch to `capture_only` + ephemeral `gdi_bitblt` & `gdi_layered` overrides:
        //    MUST advance `diag_generation`, update `active_stages == ["capture"]`, and NEVER touch SQLite `HA_AppSetting`!
        let (code1, v1) = dispatch_api(
            &Method::Post,
            "/api/diagnostics/hud",
            &q,
            &json!({
                "mode": "capture_only",
                "capture_backend_override": "gdi_bitblt",
                "compositor_backend_override": "gdi_layered",
                "poll_ms_override": 33,
            }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(code1, 200);
        let gen1 = v1["diag_generation"].as_u64().unwrap();
        assert_eq!(gen1, gen0 + 1);
        assert_eq!(v1["hud_diag_mode"], "capture_only");
        assert_eq!(v1["ephemeral_overrides"]["active"], true);
        assert_eq!(v1["ephemeral_overrides"]["capture_backend"], "gdi_bitblt");
        assert_eq!(v1["ephemeral_overrides"]["compositor_backend"], "gdi_layered");
        assert_eq!(v1["telemetry"]["active_stages"], json!(["capture"]));
        {
            let st = store.lock().unwrap();
            assert_eq!(
                st.get_setting("overlay.capture_backend.v1", ""),
                "auto",
                "Ephemeral capture override MUST NOT mutate SQLite HA_AppSetting!"
            );
            assert_eq!(
                st.get_setting("overlay.compositor_backend.v1", ""),
                "auto",
                "Ephemeral compositor override MUST NOT mutate SQLite HA_AppSetting!"
            );
        }

        // 3) `top_hud_off` and `detect_only` transitions advance generation & clear telemetry counters
        overlay.telemetry.lock().unwrap().compass_capture_attempts = 42;
        let (code2, v2) = dispatch_api(
            &Method::Post,
            "/api/diagnostics/hud",
            &q,
            &json!({ "mode": "top_hud_off" }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(code2, 200);
        assert_eq!(v2["diag_generation"].as_u64().unwrap(), gen1 + 1);
        assert_eq!(v2["telemetry"]["active_stages"], json!([]));
        assert_eq!(v2["telemetry"]["compass_capture_attempts"], 0);

        let (code3, v3) = dispatch_api(
            &Method::Post,
            "/api/diagnostics/hud",
            &q,
            &json!({ "mode": "detect_only" }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(code3, 200);
        assert_eq!(v3["diag_generation"].as_u64().unwrap(), gen1 + 2);
        assert_eq!(v3["telemetry"]["active_stages"], json!(["capture", "detect"]));

        // 4) `clear_overrides: true` restores RAM overrides & returns to `full` cleanly
        let (code4, v4) = dispatch_api(
            &Method::Post,
            "/api/diagnostics/hud",
            &q,
            &json!({ "mode": "full", "clear_overrides": true }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(code4, 200);
        assert_eq!(v4["ephemeral_overrides"]["active"], false);
        assert_eq!(v4["hud_diag_mode"], "full");

        // 5) Reject invalid mode or invalid ephemeral backend with HTTP 400 without corrupting state
        let (bad_mode_code, _) = dispatch_api(
            &Method::Post,
            "/api/diagnostics/hud",
            &q,
            &json!({ "mode": "nonexistent_mode" }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(bad_mode_code, 400);
        let (bad_cap_code, _) = dispatch_api(
            &Method::Post,
            "/api/diagnostics/hud",
            &q,
            &json!({ "capture_backend_override": "invalid_backend" }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(bad_cap_code, 400);

        drop(store);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_ingame_map_nodes_presets_item_sync_cycle_and_gathering_bookmarks() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_http_map_nodes_test_{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let _ = std::fs::remove_dir_all(&tmp_dir);
        let spec_dir = tmp_dir.join("games").join("generic_test");
        std::fs::create_dir_all(&spec_dir).unwrap();
        std::fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test"}"#,
        )
        .unwrap();
        let db_path = tmp_dir.join("http_map_nodes.sqlite3");
        let mut st_raw = NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).unwrap();
        st_raw.ensure_extra_logistics_schema();
        st_raw
            .conn
            .execute_batch(
                "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active) VALUES
                   ('ID_Herb_A', 'Wild Lavender', '들판 라벤더 (Wild Lavender)', '들판 라벤더', 'Herbal', 'Common', 60, 10, 'C', '[]', 1),
                   ('ID_Ore_A',  'Gold Ore',      '금광석 (Gold Ore)',           '금광석',      'Generic','Rare',   320, 5, 'A', '[]', 1),
                   ('ID_Key_A',  'Crypt Key',     '지하 묘실 열쇠',              '지하 묘실 열쇠','Keys',  'Rare',   400, 1, 'S', '[]', 1);
                 INSERT INTO HA_ItemSpawnPoint(point_id, source_kind, source_slug, source_name_ko, item_id, map_id, floor_id, nx, ny) VALUES
                   ('pt_h1', 'gathering', 'gather:lavender', '들판 라벤더 채집 노드', 'ID_Herb_A', 'alpha_valley', 'surface', 0.25, 0.35),
                   ('pt_o1', 'gathering', 'gather:gold-ore', '금광석 채집 노드',      'ID_Ore_A',  'alpha_valley', 'surface', 0.62, 0.44),
                   ('pt_k1', 'key_spawn', 'key:crypt',       '지하 묘실 열쇠 스폰',  'ID_Key_A',  'alpha_valley', 'surface', 0.48, 0.71),
                   ('pt_b1', 'container', 'boss_spawn:miniboss', '보스 스폰 (북부 협곡)', '',     'alpha_valley', 'surface', 0.18, 0.28);",
            )
            .unwrap();
        st_raw.refresh_catalog_cache();
        st_raw.active_map_id = "alpha_valley".into();

        let store = Arc::new(Mutex::new(st_raw));
        let overlay = Arc::new(SharedOverlayState::default());
        let on_quit: Arc<dyn Fn() + Send + Sync> = Arc::new(|| {});
        let q = HashMap::new();

        // 1) Default state: Minimal by Default -> 0 active in-game map nodes
        let (c0, v0) = dispatch_api(
            &Method::Get,
            "/api/maps/ingame-nodes",
            &q,
            &Value::Null,
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c0, 200);
        assert_eq!(v0["node_count"], 0);

        // 2) Toggle `herbs` preset -> returns `들판 라벤더` (stripped of `채집 노드` and parenthesized English)
        let (c1, v1) = dispatch_api(
            &Method::Post,
            "/api/maps/ingame-nodes",
            &q,
            &json!({ "map_id": "alpha_valley", "toggle_preset": "herbs" }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c1, 200);
        assert_eq!(v1["node_count"], 1);
        assert_eq!(v1["map"]["ingame_nodes"][0]["label"], "들판 라벤더");

        // 3) Sync custom `item_ids: ["ID_Ore_A"]` while clearing presets -> returns `금광석`
        let (c2, v2) = dispatch_api(
            &Method::Post,
            "/api/maps/ingame-nodes",
            &q,
            &json!({ "map_id": "alpha_valley", "presets": [], "item_ids": ["ID_Ore_A"] }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c2, 200);
        assert_eq!(v2["node_count"], 1);
        assert_eq!(v2["map"]["ingame_nodes"][0]["label"], "금광석");

        // 4) `Alt+G` cycle (`cycle_ingame_map_nodes`) steps cleanly through all 10 tactical presets and back to `숨김`
        {
            let st = store.lock().unwrap();
            let _ = st.update_ingame_map_nodes_config(&json!({"clear_all": true}), Some("alpha_valley"));
            let (m1, _, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m1, "부족 재료");
            let (m_boss, n_boss, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m_boss, "보스 스폰");
            assert_eq!(n_boss, 1);
            let (m_ex, _, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m_ex, "탈출구·스폰");
            let (m_kv, n_kv, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m_kv, "열쇠·잠금·금고");
            assert_eq!(n_kv, 1);
            let (m_ls, _, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m_ls, "바닥 도안·전리품");
            let (m_tr, _, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m_tr, "위험 함정");
            let (m2, n2, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m2, "약초·향신료");
            assert_eq!(n2, 1);
            let (m3, n3, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m3, "광석·채광");
            assert_eq!(n3, 1);
            let (m4, _, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m4, "섬유·화약·기계");
            let (m_bk, _, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m_bk, "파괴 지름길·모닥불");
            let (m6, n6, _) = st.cycle_ingame_map_nodes("alpha_valley").unwrap();
            assert_eq!(m6, "숨김");
            assert_eq!(n6, 0);
        }

        // 5) Custom permanent `gathering` bookmark (`❖ 채집 · 자원`, `#2DD4BF`)
        let (cb, vb) = dispatch_api(
            &Method::Post,
            "/api/maps/bookmarks",
            &q,
            &json!({
                "map_id": "alpha_valley",
                "category": "gathering",
                "label": "",
                "nx": 0.33,
                "ny": 0.55,
            }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(cb, 200);
        let bms = vb["map"]["bookmarks"].as_array().unwrap();
        assert_eq!(bms.len(), 1);
        assert_eq!(bms[0]["category"], "gathering");
        assert_eq!(bms[0]["label"], "내 채집 장소");
        assert_eq!(bms[0]["symbol"], "❖");
        assert_eq!(bms[0]["color_hex"], "#2DD4BF");

        drop(store);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_v4829_multifloor_route_contracts_and_transactional_ingame_nodes() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_http_v4829_contracts_{}_{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let _ = std::fs::remove_dir_all(&tmp_dir);
        let data_dir = tmp_dir.join("games").join("generic_test").join("data");
        std::fs::create_dir_all(&data_dir).unwrap();
        std::fs::write(
            tmp_dir.join("games").join("generic_test").join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test","capabilities":{"maps":true}}"#,
        )
        .unwrap();
        std::fs::write(
            data_dir.join("map_guides.json"),
            r#"{
              "expedition_maps": {
                "alpha_valley": {"name_ko":"알파 계곡","name_en":"Alpha Valley","scale_meters":1000.0},
                "flat_meadow": {"name_ko":"단층 초원","name_en":"Flat Meadow","scale_meters":1000.0},
                "portal_less": {"name_ko":"무입구 시험장","name_en":"No Entrance Map","scale_meters":1000.0},
                "legacy_idx_map": {"name_ko":"구형 필드 맵","name_en":"Legacy Index Map","scale_meters":1000.0},
                "conflict_map": {"name_ko":"충돌 맵","name_en":"Conflict Map","scale_meters":1000.0},
                "missing_ug_idx_map": {"name_ko":"순번 누락 맵","name_en":"Missing UG Index","scale_meters":1000.0}
              },
              "extraction_points": {
                "alpha_valley": [
                  {"beacon_id":"ex_1","label":"북문 탈출구","nx":0.5000,"ny":0.2000}
                ]
              }
            }"#,
        )
        .unwrap();
        std::fs::write(
            data_dir.join("dungeon_maps.json"),
            r#"{
              "maps": {
                "alpha_valley": {
                  "floors": [
                    {"floor_id":"surface","floor_idx":0,"is_dungeon":false},
                    {"floor_id":"crypt-upper","floor_idx":1,"is_dungeon":true},
                    {"floor_id":"crypt-mid","floor_idx":2,"is_dungeon":true},
                    {"floor_id":"crypt-deep","floor_idx":3,"is_dungeon":true}
                  ],
                  "tactical_pins": [
                    {"pin_id":"ent_s","kind":"entrance","floor_id":"surface","nx":0.4000,"ny":0.2000},
                    {"pin_id":"ent_u","kind":"entrance","floor_id":"crypt-upper","nx":0.4000,"ny":0.2000},
                    {"pin_id":"ex_1","kind":"extraction","floor_id":"surface","name_ko":"북문 탈출구","nx":0.5000,"ny":0.2000}
                  ]
                },
                "portal_less": {
                  "floors": [
                    {"floor_id":"surface","floor_idx":0,"is_dungeon":false},
                    {"floor_id":"bunker-1","floor_idx":1,"is_dungeon":true}
                  ],
                  "tactical_pins": []
                },
                "legacy_idx_map": {
                  "floors": [
                    {"floor_id":"surface","floor_index":0,"is_dungeon":false},
                    {"floor_id":"old-cellar","floor_index":2,"is_dungeon":true}
                  ],
                  "tactical_pins": []
                },
                "conflict_map": {
                  "floors": [
                    {"floor_id":"surface","floor_idx":0,"is_dungeon":false},
                    {"floor_id":"bad-floor","floor_idx":1,"floor_index":2,"is_dungeon":true}
                  ]
                },
                "missing_ug_idx_map": {
                  "floors": [
                    {"floor_id":"surface","floor_idx":0,"is_dungeon":false},
                    {"floor_id":"unindexed-ug","is_dungeon":true}
                  ]
                }
              }
            }"#,
        )
        .unwrap();

        let db_path = tmp_dir.join("v4829_contracts.sqlite3");
        let mut st_raw =
            NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).unwrap();
        st_raw.active_map_id = "alpha_valley".into();
        let store = Arc::new(Mutex::new(st_raw));
        let overlay = Arc::new(SharedOverlayState::default());
        let on_quit: Arc<dyn Fn() + Send + Sync> = Arc::new(|| {});
        let q = HashMap::new();

        // 1) Legacy `floor_index` compatibility + conflicting / missing index rejection
        let (c_leg, v_leg) = dispatch_api(
            &Method::Post,
            "/api/maps/legacy_idx_map/optimize-route",
            &q,
            &json!({
                "nodes": [
                    {"key":"s","nx":0.2,"ny":0.2,"floor_id":"surface"},
                    {"key":"u","nx":0.2,"ny":0.2,"floor_id":"old-cellar"}
                ],
                "include_extract": false,
                "apply_to_hud": false
            }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_leg, 200);
        assert_eq!(v_leg["floor_transitions"], 1);
        assert_eq!(v_leg["total_meters"], 170);

        let (c_conf, v_conf) = dispatch_api(
            &Method::Post,
            "/api/maps/conflict_map/optimize-route",
            &q,
            &json!({"nodes":[{"nx":0.2,"ny":0.2,"floor_id":"surface"}]}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_conf, 400);
        assert_eq!(v_conf["ok"], false);

        let (c_miss, _) = dispatch_api(
            &Method::Post,
            "/api/maps/missing_ug_idx_map/optimize-route",
            &q,
            &json!({"nodes":[{"nx":0.2,"ny":0.2,"floor_id":"unindexed-ug"}]}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_miss, 400);

        // 2) Underground 1 <-> 3 transition, negative `ny` 0m start=dest, no-entrance fallback, single-floor map
        let (c_ug13, v_ug13) = dispatch_api(
            &Method::Post,
            "/api/maps/alpha_valley/optimize-route",
            &q,
            &json!({
                "nodes": [
                    {"key":"u1","nx":0.42,"ny":0.22,"floor_id":"crypt-upper"},
                    {"key":"u3","nx":0.42,"ny":0.22,"floor_id":"crypt-deep"}
                ],
                "include_extract": false,
                "apply_to_hud": false
            }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_ug13, 200);
        assert_eq!(v_ug13["floor_transitions"], 1);
        assert_eq!(v_ug13["total_meters"], 170);

        let (c_neg, v_neg) = dispatch_api(
            &Method::Post,
            "/api/maps/alpha_valley/optimize-route",
            &q,
            &json!({
                "start": {"nx":0.37904,"ny":-0.06198,"floor_id":"crypt-upper"},
                "nodes": [{"key":"neg","nx":0.37904,"ny":-0.06198,"floor_id":"crypt-upper"}],
                "include_extract": false,
                "apply_to_hud": false
            }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_neg, 200);
        assert_eq!(v_neg["total_meters"], 0);
        assert_eq!(v_neg["floor_transitions"], 0);

        let (c_noent, v_noent) = dispatch_api(
            &Method::Post,
            "/api/maps/portal_less/optimize-route",
            &q,
            &json!({
                "nodes": [
                    {"nx":0.10,"ny":0.10,"floor_id":"surface"},
                    {"nx":0.20,"ny":0.10,"floor_id":"bunker-1"}
                ],
                "include_extract": false
            }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_noent, 200);
        assert!(v_noent["total_meters"].as_i64().unwrap() >= 180);

        let (c_flat_ok, _) = dispatch_api(
            &Method::Post,
            "/api/maps/flat_meadow/optimize-route",
            &q,
            &json!({"nodes":[{"nx":0.3,"ny":0.4}]}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_flat_ok, 200);
        let (c_flat_bad, _) = dispatch_api(
            &Method::Post,
            "/api/maps/flat_meadow/optimize-route",
            &q,
            &json!({"nodes":[{"nx":0.3,"ny":0.4,"floor_id":"crypt-upper"}]}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_flat_bad, 400);

        // 3) `apply_to_hud=true` with extract OFF vs ON preserves `floor_id` & atomic rollback on invalid 25-node request
        let (c_ap_noex, v_ap_noex) = dispatch_api(
            &Method::Post,
            "/api/maps/alpha_valley/optimize-route",
            &q,
            &json!({
                "nodes": [
                    {"key":"e_s","label":"입구 지상","nx":0.4000,"ny":0.2000,"floor_id":"surface"},
                    {"key":"e_u","label":"입구 지하","nx":0.4000,"ny":0.2000,"floor_id":"crypt-upper"}
                ],
                "include_extract": false,
                "apply_to_hud": true
            }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_ap_noex, 200);
        assert_eq!(v_ap_noex["applied_count"], 2);
        assert!(v_ap_noex["recommended_extract"].is_null());

        let (c_ap, v_ap) = dispatch_api(
            &Method::Post,
            "/api/maps/alpha_valley/optimize-route",
            &q,
            &json!({
                "nodes": [
                    {"key":"e_s","label":"입구 지상","nx":0.4000,"ny":0.2000,"floor_id":"surface"},
                    {"key":"e_u","label":"입구 지하","nx":0.4000,"ny":0.2000,"floor_id":"crypt-upper"}
                ],
                "include_extract": true,
                "apply_to_hud": true
            }),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_ap, 200);
        assert_eq!(v_ap["applied_to_hud"], true);
        assert_eq!(v_ap["applied_count"], 3); // 2 nodes + 1 extract
        assert_eq!(v_ap["total_meters"], 85); // visited-only
        assert!(v_ap["recommended_extract"]["leg_meters"].as_i64().unwrap() > 0);
        let tb_before = v_ap["map"]["temp_bookmarks"].as_array().unwrap().clone();
        assert_eq!(tb_before.len(), 3);
        let has_ug_wp = tb_before
            .iter()
            .any(|w| w["floor_id"] == "crypt-upper" && w["label"] == "입구 지하");
        assert!(has_ug_wp);

        // Invalid 25-node request with `apply_to_hud=true` MUST NOT wipe or mutate existing `temp_waypoints`!
        let nodes_25: Vec<Value> = (0..25)
            .map(|i| json!({"nx": 0.1 + (i as f64) * 0.02, "ny": 0.2, "floor_id": "surface"}))
            .collect();
        let (c_25, v_25) = dispatch_api(
            &Method::Post,
            "/api/maps/alpha_valley/optimize-route",
            &q,
            &json!({"nodes": nodes_25, "apply_to_hud": true}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_25, 400);
        assert_eq!(v_25["applied_to_hud"], false);
        let (_, mp_after) = dispatch_api(
            &Method::Get,
            "/api/maps/alpha_valley/pins",
            &q,
            &Value::Null,
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(mp_after["temp_bookmarks"].as_array().unwrap().len(), 3);

        // Permanent bookmark rejects underground `floor_id` instead of silently saving as surface
        let (c_perm_ug, _) = dispatch_api(
            &Method::Post,
            "/api/maps/bookmarks",
            &q,
            &json!({"map_id":"alpha_valley","nx":0.4,"ny":0.2,"floor_id":"crypt-upper","label":"지하"}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_perm_ug, 400);

        // 4) Map-unsupported pack rejects `/optimize-route` with 403
        {
            let mut st = store.lock().unwrap();
            st.spec.capabilities.insert("maps".into(), false);
        }
        let (c_nomap, _) = dispatch_api(
            &Method::Post,
            "/api/maps/alpha_valley/optimize-route",
            &q,
            &json!({"nodes":[{"nx":0.3,"ny":0.3}]}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_nomap, 403);
        {
            let mut st = store.lock().unwrap();
            st.spec.capabilities.insert("maps".into(), true);
        }

        // 5) Transactional `set_preset` & SQLite write-failure (`PRAGMA query_only=ON`) zero false-success guarantee
        let (c_s1, _v_s1) = dispatch_api(
            &Method::Post,
            "/api/maps/ingame-nodes",
            &q,
            &json!({"map_id":"alpha_valley","presets":["herbs"],"enabled":false}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_s1, 200);
        let (c_bon1, v_bon1) = dispatch_api(
            &Method::Post,
            "/api/maps/ingame-nodes",
            &q,
            &json!({"map_id":"alpha_valley","set_preset":{"key":"bosses","active":true}}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_bon1, 200);
        assert_eq!(v_bon1["config"]["enabled"], true);
        assert_eq!(v_bon1["re_enabled_others"], true);
        assert_eq!(v_bon1["re_enabled_other_count"], 1);
        let rev_after_on = v_bon1["db_revision"].clone();

        // Idempotent second ON does not toggle OFF or bump revision
        let (c_bon2, v_bon2) = dispatch_api(
            &Method::Post,
            "/api/maps/ingame-nodes",
            &q,
            &json!({"map_id":"alpha_valley","set_preset":{"key":"bosses","active":true}}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_bon2, 200);
        assert_eq!(v_bon2["changed"], false);
        assert_eq!(v_bon2["db_revision"], rev_after_on);

        // Simultaneous `set_preset` + `toggle_preset` rejected (`400`)
        let (c_both, _) = dispatch_api(
            &Method::Post,
            "/api/maps/ingame-nodes",
            &q,
            &json!({"map_id":"alpha_valley","set_preset":{"key":"bosses","active":true},"toggle_preset":"bosses"}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_both, 400);

        // Turn bosses OFF, then lock DB with `PRAGMA query_only = ON` and verify next ON returns 500 without mutating revision or state!
        let (c_boff, _v_boff) = dispatch_api(
            &Method::Post,
            "/api/maps/ingame-nodes",
            &q,
            &json!({"map_id":"alpha_valley","set_preset":{"key":"bosses","active":false}}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_boff, 200);
        let rev_off = store.lock().unwrap().mutation_count();
        store
            .lock()
            .unwrap()
            .conn
            .execute_batch("PRAGMA query_only = ON;")
            .unwrap();

        let (c_fail, v_fail) = dispatch_api(
            &Method::Post,
            "/api/maps/ingame-nodes",
            &q,
            &json!({"map_id":"alpha_valley","set_preset":{"key":"bosses","active":true}}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(c_fail, 500);
        assert_eq!(v_fail["ok"], false);
        {
            let st = store.lock().unwrap();
            assert_eq!(st.mutation_count(), rev_off);
            assert!(st.cycle_ingame_map_nodes("alpha_valley").is_err());
            assert_eq!(st.mutation_count(), rev_off);
            let cfg_now = st.get_ingame_map_nodes_config_json();
            let p_arr = cfg_now["presets"].as_array().unwrap();
            assert_eq!(p_arr, &vec![json!("herbs")]);
            st.conn.execute_batch("PRAGMA query_only = OFF;").unwrap();
        }

        drop(store);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn test_v4830_http_quotes_500_readonly_floors_update_semver_and_webp_tile_recovery() {
        // 1) Semantic update status matrix (`4.8.9`, `4.8.30` same/diff/unverified, `4.8.31`, invalid tag)
        let u_old = evaluate_remote_update_status(
            "4.8.30-native",
            "4.8.30-20261231-abc",
            Some("AABBCC"),
            "v4.8.9",
            "https://example.invalid/releases/v4.8.9",
            None,
            None,
            "ko",
        );
        assert_eq!(u_old["update_available"], false);
        assert_eq!(u_old["status"], "ahead_of_remote");

        let u_same_unv = evaluate_remote_update_status(
            "4.8.30-native",
            "4.8.30-20261231-abc",
            None,
            "v4.8.30-native",
            "https://example.invalid/releases/v4.8.30",
            None,
            None,
            "ko",
        );
        assert_eq!(u_same_unv["update_available"], false);
        assert_eq!(u_same_unv["status"], "same_version_build_unverified");

        let u_same_diff = evaluate_remote_update_status(
            "4.8.30-native",
            "4.8.30-20261231-abc",
            None,
            "v4.8.30-native",
            "https://example.invalid/releases/v4.8.30",
            Some("4.8.30-20261231-xyz"),
            None,
            "ko",
        );
        assert_eq!(u_same_diff["update_available"], false);
        assert_eq!(u_same_diff["repair_available"], true);
        assert_eq!(u_same_diff["status"], "same_version_different_build");

        let u_same_ok = evaluate_remote_update_status(
            "4.8.30-native",
            "4.8.30-20261231-abc",
            None,
            "v4.8.30-native",
            "https://example.invalid/releases/v4.8.30",
            Some("4.8.30-20261231-abc"),
            None,
            "ko",
        );
        assert_eq!(u_same_ok["update_available"], false);
        assert_eq!(u_same_ok["repair_available"], false);
        assert_eq!(u_same_ok["status"], "up_to_date_verified");

        let u_new = evaluate_remote_update_status(
            "4.8.30-native",
            "4.8.30-20261231-abc",
            None,
            "v4.8.31",
            "https://example.invalid/releases/v4.8.31",
            None,
            None,
            "ko",
        );
        assert_eq!(u_new["update_available"], true);
        assert_eq!(u_new["status"], "update_available");

        let u_bad = evaluate_remote_update_status(
            "4.8.30-native",
            "4.8.30-20261231-abc",
            None,
            "nightly-broken-tag",
            "https://example.invalid",
            None,
            None,
            "ko",
        );
        assert_eq!(u_bad["ok"], false);
        assert_eq!(u_bad["update_available"], false);
        assert_eq!(u_bad["status"], "invalid_remote_tag");

        // 2) HTTP `/api/economy/quotes` (`400` vs `500` on ABORT/IGNORE) + `/api/maps/{id}/floors` read-only
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_http_v4830_test_{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let _ = std::fs::remove_dir_all(&tmp_dir);
        let spec_dir = tmp_dir.join("games").join("generic_test");
        std::fs::create_dir_all(&spec_dir).unwrap();
        std::fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test","capabilities":{"maps":true}}"#,
        )
        .unwrap();
        let db_path = tmp_dir.join("http_v4830.sqlite3");
        let mut st_raw =
            NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).unwrap();
        st_raw
            .conn
            .execute(
                "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
                 VALUES('ID_Test_Med', 'Test Med', '테스트 약품', '테스트 약품', 'Medical', 'Rare', 520, 1, '', '[]', 1)",
                [],
            )
            .unwrap();
        st_raw.bundle.map_guides = json!({
            "expedition_maps": {
                "zone_one": { "map_id": "zone_one", "name_ko": "구역 1", "name_en": "Zone One" },
                "zone_two": { "map_id": "zone_two", "name_ko": "구역 2", "name_en": "Zone Two" }
            }
        });
        st_raw.bundle.dungeon_maps = json!({
            "maps": {
                "zone_one": { "floors": [{ "floor_id": "surface", "floor_idx": 0, "name_en": "Surface" }] },
                "zone_two": {
                    "floors": [
                        { "floor_id": "surface", "floor_idx": 0, "name_en": "Surface" },
                        { "floor_id": "crypt-lower", "floor_idx": 1, "name_en": "Crypt Lower" }
                    ]
                }
            }
        });
        st_raw.active_map_id = "zone_one".into();
        st_raw.refresh_catalog_cache();
        let store = Arc::new(Mutex::new(st_raw));
        let overlay = Arc::new(SharedOverlayState::default());
        let on_quit: Arc<dyn Fn() + Send + Sync> = Arc::new(|| {});
        let q = HashMap::new();

        // Read-only `/api/maps/zone_two/floors` keeps `active_map_id == "zone_one"` & `db_revision` unchanged
        let rev0 = store.lock().unwrap().current_db_revision();
        let (cf_ok, vf_ok) = dispatch_api(
            &Method::Get,
            "/api/maps/zone_two/floors",
            &q,
            &Value::Null,
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(cf_ok, 200);
        assert_eq!(vf_ok["floor_ids"], json!(["surface", "crypt-lower"]));
        assert_eq!(store.lock().unwrap().active_map_id, "zone_one");
        assert_eq!(store.lock().unwrap().current_db_revision(), rev0);

        // Quote HTTP status codes: 400 invalid, 200 ok, 500 ABORT, 500 IGNORE
        let (cq_bad, _) = dispatch_api(
            &Method::Post,
            "/api/economy/quotes",
            &q,
            &json!({"item_id": "ID_Test_Med", "trader": "qa", "price": -5}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(cq_bad, 400);

        let (cq_ok, _) = dispatch_api(
            &Method::Post,
            "/api/economy/quotes",
            &q,
            &json!({"item_id": "ID_Test_Med", "trader": "qa", "price": 790}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(cq_ok, 200);

        store
            .lock()
            .unwrap()
            .conn
            .execute_batch(
                "CREATE TRIGGER qa_ignore BEFORE UPDATE ON HA_quotes BEGIN SELECT RAISE(IGNORE); END;",
            )
            .unwrap();
        let (cq_ig, vq_ig) = dispatch_api(
            &Method::Post,
            "/api/economy/quotes",
            &q,
            &json!({"item_id": "ID_Test_Med", "trader": "qa", "price": 999}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(cq_ig, 500);
        assert_eq!(vq_ig["ok"], false);
        assert_eq!(vq_ig["error"], "매입가를 저장하지 못했습니다.");

        // 3) P1-5: WebP tile decode validation, corrupt cache rejection, prior valid cache preservation,
        //    `?retry=1` single-tile recovery, and concurrent duplicate request coalescing!
        // Minimal valid 16x16 lossless VP8L WebP bitstream:
        let valid_webp_16x16: Vec<u8> = vec![
            0x52, 0x49, 0x46, 0x46, 0x1E, 0x00, 0x00, 0x00, 0x57, 0x45, 0x42, 0x50, 0x56, 0x50,
            0x38, 0x4C, 0x11, 0x00, 0x00, 0x00, 0x2F, 0x0F, 0xC0, 0x03, 0x00, 0x07, 0x50, 0xA8,
            0xA2, 0x14, 0xAF, 0xFF, 0x81, 0x88, 0xE8, 0x7F, 0x00, 0x00,
        ];
        assert_eq!(
            pa_vision::decode_validate_webp_tile(&valid_webp_16x16).unwrap(),
            (16, 16)
        );

        let tile_path = tmp_dir.join("tiles").join("4_11_12.webp");
        std::fs::create_dir_all(tile_path.parent().unwrap()).unwrap();

        // Corrupt cases: 0-byte, "qa-not-a-webp", truncated header-valid WebP
        let mut truncated_webp = valid_webp_16x16[..24].to_vec();
        // Forge RIFF size to 16 so outer framing matches 24 bytes, leaving VP8L bitstream truncated!
        truncated_webp[4..8].copy_from_slice(&16u32.to_le_bytes());
        truncated_webp[16..20].copy_from_slice(&4u32.to_le_bytes());
        assert!(pa_vision::decode_validate_webp_tile(&truncated_webp).is_err());

        for bad_bytes in [&b""[..], &b"qa-not-a-webp-payload-at-all-12345"[..], &truncated_webp[..]] {
            std::fs::write(&tile_path, bad_bytes).unwrap();
            // Upstream returns HTML 200 error page -> must reject (`Err(())`), never return corrupt bytes!
            let res_html = resolve_dungeon_tile_bytes_with_fetcher(
                &tile_path,
                "https://mock.invalid/tile.webp",
                false,
                |_| Ok((200, b"<html>Error 502</html>".to_vec())),
            );
            assert!(res_html.is_err());
            assert_eq!(check_cached_tile_validation(&tile_path), Some(false));
        }

        // Now upstream recovers with valid WebP -> atomically replaces corrupt file on disk
        let recovered = resolve_dungeon_tile_bytes_with_fetcher(
            &tile_path,
            "https://mock.invalid/tile.webp",
            true,
            |_| Ok((200, valid_webp_16x16.clone())),
        )
        .expect("recover valid webp");
        assert_eq!(recovered, valid_webp_16x16);
        assert_eq!(check_cached_tile_validation(&tile_path), Some(true));

        // If `force_retry == true` runs while offline/upstream fails, prior valid cached file on disk MUST be preserved!
        let retry_offline = resolve_dungeon_tile_bytes_with_fetcher(
            &tile_path,
            "https://mock.invalid/tile.webp",
            true,
            |_| Err("offline".into()),
        );
        assert!(retry_offline.is_err());
        assert_eq!(std::fs::read(&tile_path).unwrap(), valid_webp_16x16);
        // Subsequent normal load succeeds from preserved disk cache without calling upstream!
        let from_preserved = resolve_dungeon_tile_bytes_with_fetcher(
            &tile_path,
            "https://mock.invalid/tile.webp",
            false,
            |_| panic!("must not hit upstream when preserved valid cache exists"),
        )
        .unwrap();
        assert_eq!(from_preserved, valid_webp_16x16);

        // Concurrent duplicate requests for the same uncached tile coalesce into 1 upstream fetch!
        let coal_path = tmp_dir.join("tiles").join("4_12_12.webp");
        let fetch_calls = Arc::new(AtomicUsize::new(0));
        let mut handles = Vec::new();
        for _ in 0..4 {
            let cp = coal_path.clone();
            let fc = Arc::clone(&fetch_calls);
            let wb = valid_webp_16x16.clone();
            handles.push(thread::spawn(move || {
                resolve_dungeon_tile_bytes_with_fetcher(
                    &cp,
                    "https://mock.invalid/4_12_12.webp",
                    false,
                    |_| {
                        fc.fetch_add(1, Ordering::SeqCst);
                        thread::sleep(std::time::Duration::from_millis(40));
                        Ok((200, wb))
                    },
                )
            }));
        }
        for h in handles {
            assert_eq!(h.join().unwrap().unwrap(), valid_webp_16x16);
        }
        assert_eq!(
            fetch_calls.load(Ordering::SeqCst),
            1,
            "4 concurrent requests for the same tile must coalesce into 1 upstream fetch!"
        );

        // 4) Transactional `ui.language.v1` persistence & trigger rollback (`400` invalid code, `500` DB trigger abort)
        let rev_before_lang = store.lock().unwrap().current_db_revision();
        let (st_bad_code, res_bad_code) = dispatch_api(
            &Method::Post,
            "/api/settings/overlay",
            &q,
            &json!({"ui_language": "fr-FR"}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(st_bad_code, 400);
        assert_eq!(res_bad_code["ok"], false);
        assert_eq!(res_bad_code["ui_language"], "ko");
        assert_eq!(store.lock().unwrap().current_db_revision(), rev_before_lang);

        let (st_ok_en, res_ok_en) = dispatch_api(
            &Method::Post,
            "/api/settings/overlay",
            &q,
            &json!({"ui_language": "en"}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(st_ok_en, 200);
        assert_eq!(res_ok_en["ok"], true);
        assert_eq!(res_ok_en["ui_language"], "en");

        // Inject SQLite BEFORE INSERT & BEFORE UPDATE ABORT triggers on `ui.language.v1`
        {
            let st_guard = store.lock().unwrap();
            st_guard
                .conn
                .execute_batch(
                    "CREATE TRIGGER qa_deny_lang_ins BEFORE INSERT ON settings WHEN NEW.k='ui.language.v1' BEGIN SELECT RAISE(ABORT,'qa: deny'); END;
                     CREATE TRIGGER qa_deny_lang_upd BEFORE UPDATE ON settings WHEN NEW.k='ui.language.v1' BEGIN SELECT RAISE(ABORT,'qa: deny'); END;",
                )
                .unwrap();
        }
        let rev_before_deny = store.lock().unwrap().current_db_revision();
        let (st_deny, res_deny) = dispatch_api(
            &Method::Post,
            "/api/settings/overlay",
            &q,
            &json!({"ui_language": "ja"}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(st_deny, 500);
        assert_eq!(res_deny["ok"], false);
        assert_eq!(res_deny["ui_language"], "en");
        assert_eq!(store.lock().unwrap().ui_language(), "en");
        assert_eq!(store.lock().unwrap().current_db_revision(), rev_before_deny);

        let (st_diag_loc, res_diag_loc) = dispatch_api(
            &Method::Get,
            "/api/diagnostics/overlay-locale",
            &q,
            &json!({}),
            &store,
            &overlay,
            &on_quit,
        );
        assert_eq!(st_diag_loc, 200);
        assert_eq!(res_diag_loc["ok"], true);
        assert_eq!(res_diag_loc["ui_language"], "en");

        drop(store);
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }
}
