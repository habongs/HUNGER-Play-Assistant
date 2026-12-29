//! Pure-Rust Loopback HTTP Server (`127.0.0.1`) serving `web_ui/` & Full Tactical REST API.
//!
//! Provides 100% endpoint parity with `web_ui/api.js` inside `PlayAssistant.exe` with zero Python runtime!

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::Path;
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;

use pa_db::{
    build_item_decision_json, discover_game_packs, evaluate_full_bag_swap, get_embedded_asset,
    load_launcher_config, parse_expected_profile_id, parse_nullable_qty_field,
    save_launcher_config, winhttp_get_bytes, NativeStore, ENGINE_VERSION,
};
use rusqlite::params;
use serde_json::{json, Value};
use tiny_http::{Header, Method, Request, Response, Server, StatusCode};

use crate::overlay_runtime::{
    execute_live_quest_auto_sync, execute_live_stash_scan, teach_unknown_mirror_patch,
    CompassFilterConfig, SharedOverlayState,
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

pub fn spawn_http_server(
    port: u16,
    store: Arc<Mutex<NativeStore>>,
    overlay: Arc<SharedOverlayState>,
    on_quit: Arc<dyn Fn() + Send + Sync>,
) -> Result<(u16, thread::JoinHandle<()>), String> {
    let server = Server::http(("127.0.0.1", port))
        .or_else(|_| Server::http(("127.0.0.1", 0)))
        .map_err(|e| format!("Failed to bind 127.0.0.1 HTTP server: {e}"))?;
    let bound_port = server
        .server_addr()
        .to_ip()
        .map(|a| a.port())
        .unwrap_or(port);

    let tile_fetch_inflight = Arc::new(AtomicUsize::new(0));
    let handle = thread::Builder::new()
        .name("pa-native-http".into())
        .spawn(move || {
            for mut req in server.incoming_requests() {
                if overlay.stop.load(Ordering::Relaxed) {
                    break;
                }
                let full_url = req.url().to_string();
                let mut parts = full_url.splitn(2, '?');
                let path = parts.next().unwrap_or("/");
                let qmap = parse_query(parts.next());
                let method = req.method().clone();

                // Static `web_ui/` files (Disk dev override -> Embedded single-file EXE RAM fallback!)
                if !path.starts_with("/api/") {
                    let web_dir = {
                        let st = store.lock().unwrap();
                        st.workspace_root.join("web_ui")
                    };
                    let rel = path.trim_start_matches('/');
                    let rel_clean = if rel.is_empty() { "index.html" } else { rel };
                    let target = web_dir.join(rel_clean);
                    if let (Ok(canon_base), Ok(canon_file)) =
                        (web_dir.canonicalize(), target.canonicalize())
                    {
                        if canon_file.starts_with(&canon_base) && canon_file.is_file() {
                            if let Ok(bytes) = fs::read(&canon_file) {
                                let ct = Header::from_bytes(
                                    &b"Content-Type"[..],
                                    mime_for_path(&canon_file),
                                )
                                .unwrap();
                                let _ = req.respond(Response::from_data(bytes).with_header(ct));
                                continue;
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
                        let _ = req.respond(Response::from_data(bytes.to_vec()).with_header(ct));
                        continue;
                    }
                    let _ = req.respond(
                        Response::from_string("Not Found").with_status_code(StatusCode(404)),
                    );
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
                            if let Some((cache_path, upstream_url)) = spec_opt {
                                // Fast path: 100% offline disk cache hit (<0.2ms)
                                if cache_path.is_file() {
                                    if let Ok(bytes) = fs::read(&cache_path) {
                                        if !bytes.is_empty() {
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
                                }
                                // Cache miss: non-blocking parallel worker fetch + atomic cache save!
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
                                            match winhttp_get_bytes(&upstream_url, &ua, 10_000) {
                                                Ok((200, bytes)) if !bytes.is_empty() => {
                                                    if let Some(parent) = cache_path.parent() {
                                                        let _ = fs::create_dir_all(parent);
                                                    }
                                                    static TILE_TMP_SEQ: AtomicU64 =
                                                        AtomicU64::new(1);
                                                    let seq_id = TILE_TMP_SEQ
                                                        .fetch_add(1, Ordering::Relaxed);
                                                    let tmp = cache_path.with_extension(format!(
                                                        "tmp.{}.{}",
                                                        std::process::id(),
                                                        seq_id
                                                    ));
                                                    if fs::write(&tmp, &bytes).is_ok() {
                                                        if fs::rename(&tmp, &cache_path).is_err() {
                                                            let _ = fs::remove_file(&tmp);
                                                        }
                                                    }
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
                                                }
                                                _ => {
                                                    let _ = req.respond(
                                                        Response::from_string("Tile unavailable")
                                                            .with_status_code(StatusCode(502)),
                                                    );
                                                }
                                            }
                                        });
                                    continue;
                                } else {
                                    tile_fetch_inflight.fetch_sub(1, Ordering::AcqRel);
                                    let _ = req.respond(
                                        Response::from_string("Busy")
                                            .with_status_code(StatusCode(503)),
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
                let _ = req.respond(json_response(status, &payload));

                if path == "/api/system/shutdown" && method == Method::Post {
                    break;
                }
            }
        })
        .map_err(|e| format!("Failed to spawn HTTP thread: {e}"))?;

    Ok((bound_port, handle))
}

fn dispatch_api(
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
                    "SELECT COUNT(*) FROM HA_UserQuestProgress WHERE profile_id=?1 AND status IN ('in_progress', 'pinned')",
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

        // ---------------------------------------------------------------------
        // Quests (`GET`, `PATCH/POST status`, `auto-sync`, `reset`, `undo`)
        // ---------------------------------------------------------------------
        (&Method::Get, "/api/quests") => {
            let st = store.lock().unwrap();
            let pid = st.active_profile().profile_id;
            let mut progress_map: HashMap<String, (String, bool, String)> = HashMap::new();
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
                        progress_map.insert(qid, (st_s, mc, upd));
                    }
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
                    let (state_s, mc, upd) = progress_map
                        .get(qid)
                        .cloned()
                        .unwrap_or_else(|| ("reference_candidate".into(), false, String::new()));
                    let cg = ch.get("chain_group").and_then(Value::as_str).unwrap_or("");
                    let cg_lbl = group_labels
                        .and_then(|m| m.get(cg))
                        .and_then(Value::as_str)
                        .unwrap_or(cg);
                    let giver = ch.get("giver").and_then(Value::as_str).unwrap_or("");
                    let t_ko = ch
                        .get("title_ko_patch")
                        .and_then(Value::as_str)
                        .unwrap_or(qid);
                    let tip = tips_obj
                        .and_then(|m| m.get(qid))
                        .and_then(Value::as_str)
                        .unwrap_or("");
                    let cadence = if let (Some(s), Some(e)) = (qid.find('['), qid.find(']')) {
                        if e > s + 1 { &qid[s + 1..e] } else { "메인" }
                    } else {
                        "메인"
                    };
                    rows_out.push(json!({
                        "key": qid,
                        "quest_key": qid,
                        "quest_id": qid,
                        "title_ko": t_ko,
                        "title_ko_patch": t_ko,
                        "title_ko_companion": ch.get("title_ko_companion").and_then(Value::as_str).unwrap_or(t_ko),
                        "giver": giver,
                        "cadence": cadence,
                        "chain_group": cg,
                        "chain_group_label": cg_lbl,
                        "chain_order": ch.get("chain_order").and_then(Value::as_i64),
                        "state": state_s,
                        "status": state_s,
                        "manual_confirmed": mc,
                        "tip_ko": tip,
                        "requirements": [],
                        "updated_at": upd,
                    }));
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
                        let (state_s, mc, upd) = progress_map
                            .get(qid)
                            .cloned()
                            .unwrap_or_else(|| ("reference_candidate".into(), false, String::new()));
                        let raw_cad = p.get("cadence").and_then(Value::as_str).unwrap_or("반복");
                        let cadence = if let (Some(s), Some(e)) = (qid.find('['), qid.find(']')) {
                            if e > s + 1 { &qid[s + 1..e] } else { raw_cad }
                        } else {
                            raw_cad
                        };
                        let t_ko = p.get("title_ko").and_then(Value::as_str).unwrap_or(qid);
                        let tip = p
                            .get("tip_ko")
                            .and_then(Value::as_str)
                            .filter(|s| !s.is_empty())
                            .or_else(|| tips_obj.and_then(|m| m.get(qid)).and_then(Value::as_str))
                            .unwrap_or("");
                        rows_out.push(json!({
                            "key": qid,
                            "quest_key": qid,
                            "quest_id": qid,
                            "title_ko": t_ko,
                            "title_ko_patch": t_ko,
                            "giver": p.get("giver").and_then(Value::as_str).unwrap_or(""),
                            "cadence": cadence,
                            "state": state_s,
                            "status": state_s,
                            "manual_confirmed": mc,
                            "tip_ko": tip,
                            "requirements": [],
                            "updated_at": upd,
                        }));
                    }
                }
            }
            for (qid, (state_s, mc, upd)) in &progress_map {
                if seen_qids.contains(qid) {
                    continue;
                }
                let cadence = if let (Some(s), Some(e)) = (qid.find('['), qid.find(']')) {
                    if e > s + 1 { &qid[s + 1..e] } else { "기타" }
                } else {
                    "기타"
                };
                let tip = tips_obj
                    .and_then(|m| m.get(qid))
                    .and_then(Value::as_str)
                    .unwrap_or("");
                rows_out.push(json!({
                    "key": qid,
                    "quest_key": qid,
                    "quest_id": qid,
                    "title_ko": qid,
                    "title_ko_patch": qid.split(" · ").last().unwrap_or(qid),
                    "giver": "",
                    "cadence": cadence,
                    "state": state_s,
                    "status": state_s,
                    "manual_confirmed": mc,
                    "tip_ko": tip,
                    "requirements": [],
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
                    for k in ["name_en", "name_ko", "short_ko"] {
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
                Err(e) => (400, json!({"error": e})),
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
        (&Method::Post, "/api/maps/bookmarks") => {
            let st = store.lock().unwrap();
            let mid = body
                .get("map_id")
                .and_then(Value::as_str)
                .unwrap_or(&st.active_map_id)
                .to_lowercase();
            let cat = body.get("category").and_then(Value::as_str).unwrap_or("bookmark");
            let lbl = body.get("label").and_then(Value::as_str).unwrap_or("내 거점 핑");
            let memo = body.get("memo").and_then(Value::as_str).unwrap_or("");
            let nx = body.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
            let ny = body.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
            let col = match cat {
                "extract" => "#53F291",
                "container" | "loot" => "#FBBF24",
                "key" => "#C084FC",
                _ => "#FF4757",
            };
            match st.add_user_bookmark(&mid, cat, lbl, col, nx, ny, memo) {
                Ok(bmid) => (
                    200,
                    json!({"ok": true, "bookmark_id": bmid, "map": st.build_map_pins_json(&mid)}),
                ),
                Err(e) => (400, json!({"error": e})),
            }
        }
        (&Method::Post, "/api/maps/temp-bookmarks") => {
            let mut st = store.lock().unwrap();
            let fallback_mid = st.active_map_id.clone();
            let mid = body
                .get("map_id")
                .and_then(Value::as_str)
                .unwrap_or(&fallback_mid)
                .to_string();
            let nx = body.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
            let ny = body.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
            let lbl = body.get("label").and_then(Value::as_str).unwrap_or("");
            let wp = st.add_temp_waypoint(&mid, nx, ny, lbl);
            let map_j = st.build_map_pins_json(&mid);
            (200, json!({"ok": true, "temp_bookmark": wp, "map": map_j}))
        }
        (&Method::Post, "/api/maps/temp-bookmarks/batch") => {
            let mut st = store.lock().unwrap();
            if !st.spec.supports("maps") {
                return (403, json!({"error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.", "supported": false, "capability": "maps"}));
            }
            let fallback_mid = st.active_map_id.clone();
            let mid = body
                .get("map_id")
                .and_then(Value::as_str)
                .unwrap_or(&fallback_mid)
                .to_lowercase();
            let mut added = Vec::new();
            if let Some(arr) = body.get("items").and_then(Value::as_array) {
                for entry in arr.iter().take(24) {
                    let nx = entry.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
                    let ny = entry.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
                    let lbl = entry.get("label").and_then(Value::as_str).unwrap_or("");
                    let dup = st.temp_waypoints.iter().any(|w| {
                        w.map_id == mid
                            && (w.nx - nx).abs() < 0.004
                            && (w.ny - ny).abs() < 0.004
                    });
                    if dup {
                        continue;
                    }
                    let wp = st.add_temp_waypoint(&mid, nx, ny, lbl);
                    added.push(wp);
                }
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
            let st = store.lock().unwrap();
            if !st.spec.supports("maps") {
                return (403, json!({"error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.", "supported": false, "capability": "maps"}));
            }
            let mid = body
                .get("map_id")
                .and_then(Value::as_str)
                .unwrap_or(&st.active_map_id)
                .to_lowercase();
            let mut added_ids = Vec::new();
            if let Some(arr) = body.get("items").and_then(Value::as_array) {
                for entry in arr.iter().take(30) {
                    let cat = entry
                        .get("category")
                        .and_then(Value::as_str)
                        .unwrap_or("item");
                    let lbl = entry
                        .get("label")
                        .and_then(Value::as_str)
                        .unwrap_or("파밍 노드");
                    let memo = entry.get("memo").and_then(Value::as_str).unwrap_or("");
                    let nx = entry.get("nx").and_then(Value::as_f64).unwrap_or(0.5);
                    let ny = entry.get("ny").and_then(Value::as_f64).unwrap_or(0.5);
                    let col = match cat {
                        "extract" => "#53F291",
                        "container" | "loot" => "#FBBF24",
                        "key" => "#C084FC",
                        _ => "#FF4757",
                    };
                    if let Ok(bmid) = st.add_user_bookmark(&mid, cat, lbl, col, nx, ny, memo) {
                        added_ids.push(bmid);
                    }
                }
            }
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
            let st = store.lock().unwrap();
            match st.create_desktop_shortcut() {
                Ok(val) => (200, val),
                Err(e) => (400, json!({"error": e})),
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
            let payload = json!({
                "ux_preset": st.get_setting("overlay.ux_preset.v1", "smart"),
                "ux_preset_options": [
                    {"key": "minimal", "label": "미니멀 (Minimal · 필수 정보만 1줄)"},
                    {"key": "smart", "label": "스마트 (Smart · 상황별 자동 · 권장)"},
                    {"key": "detailed", "label": "상세 (Detailed · 전체 분류·4~5줄 카드)"},
                ],
                "smart_migration_prompt": st.get_setting("overlay.smart_migration_prompt.v1", "0") == "1",
                "slot_display_mode": st.get_setting("overlay.slot_display_mode.v1", "context"),
                "hover_density": st.get_setting("overlay.hover_density.v1", "smart"),
                "focus_mode_enabled": st.get_setting("overlay.focus_mode.v1", "1") != "0",
                "track_prof_slots": st.get_setting("overlay.track_prof_slots.v1", "0") == "1",
                "track_cosmetic_slots": st.get_setting("overlay.track_cosmetic_slots.v1", "0") == "1",
                "detail_hold_key": st.get_setting("overlay.detail_hold_key.v1", "alt"),
                "detail_hold_key_options": [
                    {"key": "alt", "label": "Alt 누르는 동안 상세 카드 펼치기 (권장)"},
                    {"key": "shift", "label": "Shift 누르는 동안 상세 카드 펼치기"},
                    {"key": "ctrl", "label": "Ctrl 누르는 동안 상세 카드 펼치기"},
                    {"key": "v", "label": "V 누르는 동안 상세 카드 펼치기"},
                    {"key": "off", "label": "상세 펼치기 키 사용 안 함"},
                ],
                "help_hold_key": st.get_setting("overlay.help_hold_key.v1", "alt_slash"),
                "help_hold_key_options": [
                    {"key": "alt_slash", "label": "Alt + / (?) 누르는 동안 단축키 보기 (권장 · 무충돌)"},
                    {"key": "f1", "label": "F1 누르는 동안 단축키 보기"},
                    {"key": "off", "label": "도움말 홀드 키 끄기"},
                ],
                "compass_primary_only": st.get_setting("overlay.compass_primary_only.v1", "1") != "0",
                "compass_show_bookmarks": st.get_setting("overlay.compass_show_bookmarks.v1", "0") == "1",
                "theme": st.spec.theme,
                "high_price": hp,
                "future_alpha_pct": fut,
                "ui_language": st.ui_language(),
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
                    {"key": "parchment", "label": "게임 네이티브 다크 양피지 (#181713 · 권장)"},
                    {"key": "glass", "label": "저채도 반투명 슬레이트"},
                    {"key": "tactical", "label": "고대비 다크 차콜"},
                ],
                "mastery_alpha_pct": mas,
                "capture_visible": st.get_setting("overlay.capture_visible.v1", "0") == "1",
                "protect_prof_mats": st.get_setting("overlay.protect_prof_mats.v1", "1") != "0",
                "radial_key": st.get_setting("overlay.radial_key.v1", "backslash"),
                "radial_key_options": [
                    {"key": "backslash", "label": "\\ (역슬래시 · 권장 · 기본키 무충돌)"},
                    {"key": "tilde", "label": "~ / ` (물결표)"},
                    {"key": "alt_q", "label": "Alt + Q"},
                    {"key": "alt_e", "label": "Alt + E"},
                    {"key": "mb4", "label": "마우스 뒤로가기 (MB4)"},
                    {"key": "mb5", "label": "마우스 앞으로가기 (MB5)"},
                    {"key": "off", "label": "라디얼 휠 끄기"},
                ],
                "map_bookmark_key": st.get_setting("overlay.map_bookmark_key.v1", "alt_b"),
                "map_bookmark_key_options": [
                    {"key": "alt_b", "label": "Alt + B (권장 · 60%/텐키리스 포함 모든 키보드)"},
                    {"key": "b", "label": "B (지도 열린 동안 단독 키)"},
                    {"key": "semicolon", "label": "; (세미콜론 · ] 키 바로 옆)"},
                    {"key": "f2", "label": "F2"},
                    {"key": "insert", "label": "Insert (풀배열 키보드)"},
                    {"key": "mb4", "label": "마우스 뒤로가기 (MB4)"},
                    {"key": "mb5", "label": "마우스 앞으로가기 (MB5)"},
                    {"key": "off", "label": "사용 안 함 (웹 지도에서만 북마크 추가)"},
                ],
                "map_temp_bookmark_key": st.get_setting("overlay.map_temp_bookmark_key.v1", "mmb"),
                "map_temp_bookmark_key_options": [
                    {"key": "mmb", "label": "마우스 휠 클릭 + Alt+T (권장 · 다시 누르면 즉시 삭제)"},
                    {"key": "alt_t", "label": "Alt + T (60%/텐키리스 호환)"},
                    {"key": "t", "label": "T (지도 열린 동안 단독 키)"},
                    {"key": "mb4", "label": "마우스 뒤로가기 (MB4)"},
                    {"key": "mb5", "label": "마우스 앞으로가기 (MB5)"},
                    {"key": "off", "label": "사용 안 함"},
                ],
                "map_bookmark_delete_key": st.get_setting("overlay.map_bookmark_delete_key.v1", "del_or_alt_x"),
                "map_bookmark_delete_key_options": [
                    {"key": "del_or_alt_x", "label": "Delete / Backspace / Alt+X (권장 · 호버 또는 최근 핑 삭제)"},
                    {"key": "alt_x", "label": "Alt + X (60%/텐키리스 권장)"},
                    {"key": "delete", "label": "Delete 단독 키"},
                    {"key": "backspace", "label": "Backspace 단독 키"},
                    {"key": "off", "label": "인게임 삭제 단축키 끄기 (웹 지도에서만 삭제)"},
                ],
                "map_auto_open": overlay.map_auto_open.load(Ordering::Relaxed),
                "compass_hud_enabled": st.get_setting("overlay.compass_hud.v1", "1") != "0",
                "compass_filter_mode": overlay.compass_filter().mode_key(),
                "compass_filter_mode_options": [
                    {"key": "pings", "label": "내 핑만 (기본 · 임시 핑 · 영구 북마크만 깔끔하게 표시)"},
                    {"key": "story", "label": "스토리 퀘스트만 (초록 Q!)"},
                    {"key": "daily", "label": "일일 · 주간 · 반복 퀘스트만 (파랑)"},
                    {"key": "all_split", "label": "전체 2단 분리 (1단 핑/스토리 · 2단 일퀘/주간)"},
                    {"key": "custom", "label": "사용자 직접 조합 (아래 체크박스 선택)"},
                ],
                "compass_show_pings": overlay.compass_filter().show_pings,
                "compass_show_story": overlay.compass_filter().show_story,
                "compass_show_daily": overlay.compass_filter().show_daily,
                "compass_show_quests": overlay.compass_filter().show_any_quests(),
                "compass_display_mode": st.get_setting("overlay.compass_display_mode.v1", "always"),
                "compass_display_mode_options": [
                    {"key": "always", "label": "상시 표시 (GPU DirectComposition + DXGI)"},
                    {"key": "peek", "label": "3D 피크(Peek) 모드 (Alt+V 4초 표시 · 평소 평면 0개 = 0.00% 손실)"},
                    {"key": "menu_only", "label": "2D 메뉴·지도 전용 (3D 전투 중 캡처·HUD 완전 0회)"},
                ],
                "compass_peek_sec": st
                    .get_setting("overlay.compass_peek_sec.v1", "4")
                    .parse::<i64>()
                    .unwrap_or(4)
                    .clamp(2, 15),
                "perf_governor_enabled": st.get_setting("overlay.perf_governor.v1", "1") != "0",
                "compositor_backend": st.get_setting("overlay.compositor_backend.v1", "auto"),
                "compositor_backend_options": [
                    {"key": "auto", "label": "GPU DirectComposition + D3D11 (권장 · MPO 프레임 무손실)"},
                    {"key": "dcomp_d3d11", "label": "GPU DirectComposition 강제 (WS_EX_LAYERED 제외)"},
                    {"key": "dcomp_layered", "label": "GPU DirectComposition + WS_EX_LAYERED (커널 클릭통과 A/B용)"},
                    {"key": "gdi_layered", "label": "GDI Layered 호환 모드 (UpdateLayeredWindow A/B용)"},
                ],
                "capture_backend": st.get_setting("overlay.capture_backend.v1", "auto"),
                "capture_backend_options": [
                    {"key": "auto", "label": "GPU DXGI Desktop Duplication (기본 · 즉시 반환)"},
                    {"key": "dxgi_duplication", "label": "DXGI Duplication (즉시 ReleaseFrame)"},
                    {"key": "dxgi_duplication_hold", "label": "DXGI Duplication (MS 권장: 다음 획득 직전 ReleaseFrame)"},
                    {"key": "dxgi_acquire_only", "label": "DXGI 진단: 획득·반환만 (GPU 복사·Map 생략)"},
                    {"key": "dxgi_copy_no_map", "label": "DXGI 진단: GPU 영역 복사까지만 (CPU Map 생략)"},
                    {"key": "gdi_bitblt", "label": "GDI BitBlt 바탕화면 DC (A/B 비교용)"},
                    {"key": "gdi_window_dc", "label": "GDI BitBlt 게임 창 DC (GetDC(hwnd) A/B 비교용)"},
                ],
                "compass_mode": "sidecar",
                "compass_mode_options": ["sidecar"],
                "hotkey_hud_enabled": st.get_setting("overlay.hotkey_hud_enabled.v1", "0") != "0",
                "hotkey_hud_alpha_pct": h_alpha,
                "hotkey_hud_auto_collapse_sec": h_col,
                "hotkey_hud_corner": st.get_setting("overlay.hotkey_hud_corner.v1", "top_left"),
                "hotkey_hud_corner_options": [
                    {"key": "top_left", "label": "좌상단 (권장 · 무기/캐릭터 창 비침범)"},
                    {"key": "top_right", "label": "우상단"},
                    {"key": "bottom_left", "label": "좌하단"},
                    {"key": "bottom_right", "label": "우하단"},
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
            if let Some(lang) = body.get("ui_language").and_then(Value::as_str) {
                let _ = st.set_ui_language(lang);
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
                    "dcomp_d3d11" | "dcomp_layered" | "gdi_layered" => {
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
        (&Method::Get, "/api/diagnostics/hud") => {
            let mut tel = overlay.telemetry.lock().unwrap().clone();
            tel.beacon_detect_enabled = overlay.beacon_detect_enabled.load(Ordering::Relaxed);
            tel.polar_calibration_enabled =
                overlay.polar_calibration_enabled.load(Ordering::Relaxed);
            let mode = overlay
                .hud_diag_mode
                .lock()
                .map(|m| m.clone())
                .unwrap_or_else(|_| "full".into());
            (
                200,
                json!({
                    "engine": "pure_rust_phase_c_inprocess",
                    "python_gil": false,
                    "hud_diag_mode": mode,
                    "supported_modes": [
                        "full",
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
            if let Some(m) = body
                .get("mode")
                .or_else(|| body.get("hud_diag_mode"))
                .and_then(Value::as_str)
            {
                let norm = m.trim().to_lowercase();
                if !matches!(
                    norm.as_str(),
                    "full"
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
                if let Ok(mut guard) = overlay.hud_diag_mode.lock() {
                    *guard = norm.clone();
                }
                if let Ok(mut tel) = overlay.telemetry.lock() {
                    tel.hud_diag_mode = norm;
                }
            }
            if let Some(be) = body.get("beacon_detect_enabled").and_then(Value::as_bool) {
                overlay.beacon_detect_enabled.store(be, Ordering::Relaxed);
                if let Ok(mut tel) = overlay.telemetry.lock() {
                    tel.beacon_detect_enabled = be;
                }
            }
            if let Some(pe) = body
                .get("polar_calibration_enabled")
                .and_then(Value::as_bool)
            {
                overlay
                    .polar_calibration_enabled
                    .store(pe, Ordering::Relaxed);
                if let Ok(mut tel) = overlay.telemetry.lock() {
                    tel.polar_calibration_enabled = pe;
                }
            }
            if body.get("trigger_peek").and_then(Value::as_bool) == Some(true) {
                overlay.peek_trigger_gen.fetch_add(1, Ordering::AcqRel);
            }
            if body.get("reset_counters").and_then(Value::as_bool) == Some(true) {
                overlay.reset_stats_gen.fetch_add(1, Ordering::AcqRel);
                if let Ok(mut tel) = overlay.telemetry.lock() {
                    tel.compass_frames = 0;
                    tel.compass_sprite_uploads = 0;
                    tel.compass_sprite_moves = 0;
                    tel.compass_dcomp_commits = 0;
                    tel.compass_skipped_unchanged = 0;
                    tel.compass_dxgi_unchanged_skips = 0;
                    tel.compass_rate_limited_skips = 0;
                    tel.compass_hidden_empty_fov = 0;
                    tel.compass_submit_failures = 0;
                    tel.compass_capture_samples = 0;
                    tel.compass_detect_samples = 0;
                    tel.compass_capture_us = 0;
                    tel.compass_detect_us = 0;
                    tel.compass_render_us = 0;
                    tel.compass_submit_us = 0;
                    tel.compass_e2e_last_us = 0;
                    tel.compass_capture_p99_us = 0;
                    tel.compass_detect_p99_us = 0;
                    tel.compass_render_p99_us = 0;
                    tel.compass_submit_p99_us = 0;
                    tel.compass_e2e_p99_us = 0;
                    tel.compass_stage_stats = Default::default();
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
                }
            }
            let tel = overlay.telemetry.lock().unwrap().clone();
            (
                200,
                json!({
                    "ok": true,
                    "engine": "pure_rust_phase_c_inprocess",
                    "hud_diag_mode": tel.hud_diag_mode,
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
            let st = store.lock().unwrap();
            let tel = overlay.telemetry.lock().unwrap().clone();
            let ocr_langs = pa_vision::available_winrt_ocr_languages();
            let ocr_ready = !ocr_langs.is_empty();
            let ocr_detail = if ocr_ready {
                format!("실시간 판독 준비 완료 ({})", ocr_langs.join(", "))
            } else {
                "Windows OCR 언어팩 미감지 — 아이콘·지도·나침반은 즉시 동작하며, 텍스트 스캔(F5/[)은 Windows 설정 > 시간 및 언어 > 언어 및 지역에서 한국어 언어팩(광학 문자 인식) 추가 시 활성화됩니다.".to_string()
            };
            (
                200,
                json!({
                    "ok": true,
                    "version": ENGINE_VERSION,
                    "ocr_languages": ocr_langs,
                    "checks": [
                        {"id": "native_rust", "ok": true, "status": "ok", "label": "순수 네이티브 Rust 엔진", "detail": "Python / GIL 의존성 0개 · 인프로세스 Win32 ARGB 오버레이"},
                        {"id": "sqlite_wal", "ok": true, "status": "ok", "label": "SQLite WAL 데이터베이스", "detail": format!("활성 품목 {}종 로드됨", st.total_active_items())},
                        {"id": "learned_icons", "ok": true, "status": "ok", "label": "학습된 아이콘 템플릿", "detail": format!("일반 {}건 · 무기 {}건", tel.learned_square_templates, tel.learned_wide_templates)},
                        {"id": "winrt_ocr", "ok": ocr_ready, "status": if ocr_ready { "ok" } else { "warn" }, "label": "Windows WinRT 인메모리 OCR", "detail": ocr_detail},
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
        (&Method::Get, "/api/system/check-update") => {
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
            let api_url = format!("https://api.github.com/repos/{repo_raw}/releases/latest");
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
                    let norm_cur = ENGINE_VERSION
                        .trim_start_matches('v')
                        .split('-')
                        .next()
                        .unwrap_or(ENGINE_VERSION);
                    let norm_tag = tag
                        .trim_start_matches('v')
                        .split('-')
                        .next()
                        .unwrap_or(&tag);
                    let update_avail = !norm_tag.is_empty() && norm_tag != norm_cur;
                    (
                        200,
                        json!({
                            "ok": true,
                            "current_version": ENGINE_VERSION,
                            "latest_tag": tag,
                            "update_available": update_avail,
                            "release_url": html_url,
                            "message": if update_avail {
                                format!("새 배포 버전({tag})이 있습니다! (현재 v{ENGINE_VERSION})")
                            } else {
                                format!("현재 최신 버전(v{ENGINE_VERSION})을 사용 중입니다.")
                            }
                        }),
                    )
                }
                Ok((404, _)) => (
                    200,
                    json!({
                        "ok": true,
                        "current_version": ENGINE_VERSION,
                        "latest_tag": "",
                        "update_available": false,
                        "release_url": format!("https://github.com/{repo_raw}/releases"),
                        "message": format!("아직 공개된 온라인 릴리즈가 없습니다 (현재 v{ENGINE_VERSION})."),
                    }),
                ),
                Ok((status_code, _)) => (
                    200,
                    json!({
                        "ok": false,
                        "current_version": ENGINE_VERSION,
                        "message": format!("업데이트 확인 실패 (HTTP {status_code})"),
                    }),
                ),
                Err(e) => (
                    200,
                    json!({
                        "ok": false,
                        "current_version": ENGINE_VERSION,
                        "message": format!("오프라인 상태이거나 업데이트 서버에 연결할 수 없습니다 ({e})"),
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
                        return (403, json!({"error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.", "supported": false, "capability": "maps"}));
                    }
                    return match st.optimize_map_route_json(&mid, body) {
                        Ok(val) => (200, val),
                        Err(e) => (400, json!({"error": e})),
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
            if path.starts_with("/api/maps/") && path.ends_with("/pins") && method == &Method::Get {
                let segs: Vec<&str> = path.split('/').collect();
                if segs.len() >= 5 {
                    let mid = url_decode(segs[3]);
                    let mut st = store.lock().unwrap();
                    if !st.spec.supports("maps") {
                        return (403, json!({"error": "현재 게임 팩은 원정 지도 기능을 지원하지 않습니다.", "supported": false, "capability": "maps"}));
                    }
                    st.active_map_id = mid.clone();
                    return (200, st.build_map_pins_json(&mid));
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
                    let evals = st.evaluate_all_items();
                    if let (Some(it), Some(ev)) = (st.get_item_by_id(&iid), evals.get(&iid)) {
                        let decision = build_item_decision_json(ev);
                        let names_map: HashMap<String, String> = st
                            .cached_items
                            .iter()
                            .map(|c| {
                                (
                                    c.id.clone(),
                                    if c.ko.is_empty() {
                                        c.en.clone()
                                    } else {
                                        c.ko.clone()
                                    },
                                )
                            })
                            .collect();
                        let swap_verdict = evaluate_full_bag_swap(ev, &evals, &names_map, |v| {
                            st.spec.format_currency(v)
                        });
                        let vps = ev.unit_price.saturating_mul(it.stack.max(1));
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
                                    "price_formatted": st.spec.format_currency(pr),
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
                                    "ko": if it.ko.is_empty() { &it.en } else { &it.ko },
                                    "en": it.en,
                                    "category": it.category,
                                    "rarity": it.rarity,
                                    "price": ev.unit_price,
                                    "price_formatted": st.spec.format_currency(ev.unit_price),
                                    "best_trader": if ev.best_trader.is_empty() { Value::Null } else { Value::String(ev.best_trader.clone()) },
                                    "best_trader_price_formatted": st.spec.format_currency(ev.unit_price),
                                    "value_per_slot": vps,
                                    "value_per_slot_formatted": st.spec.format_currency(vps),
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
                                    "quotes": quotes,
                                    "decision": decision,
                                },
                                "evaluation": ev,
                                "price_formatted": st.spec.format_currency(ev.unit_price),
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
