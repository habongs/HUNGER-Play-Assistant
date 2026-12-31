//! Build-time Asset Packer & Windows PE Icon/Version Resource Compiler for `PlayAssistant.exe`.
//!
//! 1. Embeds `build/play_assistant.ico` + Windows VersionInfo directly into `PlayAssistant.exe`.
//! 2. Zlib-compresses `web_ui/*` and `games/*/*.json` into `$OUT_DIR/embedded_bundle.rs` so
//!    `PlayAssistant.exe` runs as a TRUE SINGLE-FILE PORTABLE `.exe` anywhere on Windows without
//!    needing `_internal/`, `.bat` files, Python, or external folders!
//! 3. Strictly enforces `AGENTS.md` Rule 4: never embeds `.sqlite3`, `.db`, `.locres`, `.pak`, `.env`, or `.py`.

use std::collections::BTreeSet;
use std::env;
use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};

use flate2::write::ZlibEncoder;
use flate2::Compression;
use serde_json::Value;

fn extract_placeholders(s: &str) -> BTreeSet<String> {
    let mut set = BTreeSet::new();
    let bytes = s.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'{' {
            if let Some(rel_end) = s[i + 1..].find('}') {
                let tok = &s[i + 1..i + 1 + rel_end];
                if !tok.is_empty() && tok.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') {
                    set.insert(tok.to_string());
                    i += rel_end + 2;
                    continue;
                }
            }
        }
        i += 1;
    }
    set
}

fn contains_hangul(s: &str) -> bool {
    s.chars()
        .any(|c| ('\u{AC00}'..='\u{D7A3}').contains(&c) || ('\u{3131}'..='\u{318E}').contains(&c))
}

fn validate_i18n_and_seed_catalogs(repo_root: &Path) {
    let msg_json_path = repo_root.join("web_ui").join("ui_messages.json");
    let msg_js_path = repo_root.join("web_ui").join("ui_messages.js");
    let raw_json = fs::read_to_string(&msg_json_path)
        .unwrap_or_else(|e| panic!("Missing web_ui/ui_messages.json: {e}"));
    let catalog: Value = serde_json::from_str(&raw_json)
        .unwrap_or_else(|e| panic!("Invalid JSON in web_ui/ui_messages.json: {e}"));
    let raw_js = fs::read_to_string(&msg_js_path)
        .unwrap_or_else(|e| panic!("Missing web_ui/ui_messages.js: {e}"));
    let prefix = "export const UI_MESSAGES = ";
    let idx = raw_js
        .find(prefix)
        .expect("web_ui/ui_messages.js must contain `export const UI_MESSAGES = `");
    let js_json_body = raw_js[idx + prefix.len()..].trim().trim_end_matches(';');
    let js_catalog: Value = serde_json::from_str(js_json_body)
        .unwrap_or_else(|e| panic!("Invalid JSON payload in web_ui/ui_messages.js: {e}"));
    assert_eq!(
        catalog, js_catalog,
        "web_ui/ui_messages.js is out of sync with web_ui/ui_messages.json"
    );

    let obj = catalog
        .as_object()
        .expect("web_ui/ui_messages.json root must be an object");
    assert!(!obj.is_empty(), "web_ui/ui_messages.json must not be empty");
    for (key, entry) in obj {
        let map = entry
            .as_object()
            .unwrap_or_else(|| panic!("ui_messages[{key}] must be a language map"));
        let mut expected_vars: Option<BTreeSet<String>> = None;
        for lang in ["ko", "en", "zh", "ja"] {
            let val = map
                .get(lang)
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .unwrap_or_else(|| panic!("ui_messages[{key}.{lang}] is missing or empty"));
            assert!(
                !val.contains("${") && !val.contains("%s") && !val.contains("%d"),
                "ui_messages[{key}.{lang}] contains forbidden format token: {val}"
            );
            let vars = extract_placeholders(val);
            if let Some(ref exp) = expected_vars {
                assert_eq!(
                    exp, &vars,
                    "ui_messages[{key}.{lang}] placeholder mismatch: expected {exp:?}, got {vars:?}"
                );
            } else {
                expected_vars = Some(vars);
            }
            if lang != "ko" {
                assert!(
                    !contains_hangul(val),
                    "ui_messages[{key}.{lang}] leaked Hangul into non-Korean UI message: {val}"
                );
            }
        }
    }

    // Generically validate `games/*/data/quest_chains.json` so every game pack with `raw_chains` has localized Korean summaries.
    if let Ok(packs) = fs::read_dir(repo_root.join("games")) {
        for entry in packs.flatten() {
            let qc_path = entry.path().join("data").join("quest_chains.json");
            if !qc_path.is_file() {
                continue;
            }
            let qc_raw = fs::read_to_string(&qc_path)
                .unwrap_or_else(|e| panic!("Failed reading {}: {e}", qc_path.display()));
            let qc_val: Value = serde_json::from_str(&qc_raw)
                .unwrap_or_else(|e| panic!("Invalid JSON in {}: {e}", qc_path.display()));
            if let Some(chains) = qc_val.get("raw_chains").and_then(Value::as_array) {
                for ch in chains {
                    let ck = ch.get("chain_key").and_then(Value::as_str).unwrap_or("?");
                    let sen = ch.get("summary_en").and_then(Value::as_str).unwrap_or("").trim();
                    if !sen.is_empty() {
                        let sko = ch.get("summary_ko").and_then(Value::as_str).unwrap_or("").trim();
                        assert!(
                            !sko.is_empty() && sko != sen && contains_hangul(sko),
                            "Missing or untranslated summary_ko in {} chain_key={ck}",
                            qc_path.display()
                        );
                    }
                }
            }
        }
    }
}

fn is_allowed_asset(rel: &str) -> bool {
    let low = rel.to_ascii_lowercase();
    if low.contains("__pycache__") || low.contains("/samples/") || low.contains("/logs/") {
        return false;
    }
    let allowed_exts = [".html", ".js", ".mjs", ".css", ".json", ".svg", ".ico"];
    allowed_exts.iter().any(|ext| low.ends_with(ext))
}

fn collect_files(base_root: &Path, sub: &str, out: &mut Vec<(String, PathBuf)>) {
    let dir = base_root.join(sub);
    let Ok(entries) = fs::read_dir(&dir) else { return };
    for entry in entries.flatten() {
        let p = entry.path();
        if p.is_dir() {
            if let Ok(rel) = p.strip_prefix(base_root) {
                let rel_s = rel.to_string_lossy().replace('\\', "/");
                collect_files(base_root, &rel_s, out);
            }
        } else if p.is_file() {
            if let Ok(rel) = p.strip_prefix(base_root) {
                let rel_s = rel.to_string_lossy().replace('\\', "/");
                if is_allowed_asset(&rel_s) {
                    out.push((rel_s, p));
                }
            }
        }
    }
}

fn collect_map_assets(map_assets_root: &Path, out: &mut Vec<(String, PathBuf)>) {
    fn walk(base: &Path, cur: &Path, out: &mut Vec<(String, PathBuf)>) {
        let Ok(entries) = fs::read_dir(cur) else { return };
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_dir() {
                walk(base, &p, out);
            } else if p.is_file() {
                if let Ok(rel) = p.strip_prefix(base) {
                    let rel_s = rel.to_string_lossy().replace('\\', "/");
                    let low = rel_s.to_ascii_lowercase();
                    if low.ends_with(".jpg")
                        || low.ends_with(".jpeg")
                        || low.ends_with(".webp")
                        || low.ends_with(".png")
                    {
                        out.push((format!("map_assets/{rel_s}"), p));
                    }
                }
            }
        }
    }
    if map_assets_root.is_dir() {
        walk(map_assets_root, map_assets_root, out);
    }
}

fn main() {
    let manifest_dir = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let repo_root = manifest_dir
        .parent()
        .and_then(Path::parent)
        .and_then(Path::parent)
        .expect("Failed to locate repository root from pa-app");

    // 1. Single-source-of-truth root `VERSION` + Windows `.ico` & PE Version Info
    let version_path = repo_root.join("VERSION");
    println!("cargo:rerun-if-changed={}", version_path.display());
    println!("cargo:rerun-if-env-changed=PA_RELEASE_BUILD_ID");
    let base_ver = fs::read_to_string(&version_path)
        .expect("Failed to read root VERSION in pa-app/build.rs")
        .trim()
        .to_string();
    assert!(!base_ver.is_empty(), "Root VERSION must not be empty");
    let engine_ver = format!("{base_ver}-native");

    let ico_path = repo_root.join("build").join("play_assistant.ico");
    println!("cargo:rerun-if-changed={}", ico_path.display());
    if env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut res = winresource::WindowsResource::new();
        if ico_path.is_file() {
            res.set_icon(ico_path.to_str().unwrap());
        }
        res.set("ProductName", "Play Assistant");
        res.set("ProductVersion", &engine_ver);
        res.set("FileVersion", &format!("{base_ver}.0"));
        res.set(
            "FileDescription",
            "Play Assistant — Multi-Game Pure Native Tactical Companion",
        );
        res.set("LegalCopyright", "PlayAssistant Local Companion");
        let _ = res.compile();
    }

    // 2. Pack `web_ui/`, `games/` JSON/JS/HTML/CSS, & staged `build/map_assets/` JPEGs into single zlib blob
    println!("cargo:rerun-if-changed={}", repo_root.join("web_ui").display());
    println!("cargo:rerun-if-changed={}", repo_root.join("games").display());
    let map_assets_dir = repo_root.join("build").join("map_assets");
    println!("cargo:rerun-if-changed={}", map_assets_dir.display());
    validate_i18n_and_seed_catalogs(repo_root);

    let mut files = Vec::new();
    collect_files(repo_root, "web_ui", &mut files);
    collect_files(repo_root, "games", &mut files);
    collect_map_assets(&map_assets_dir, &mut files);
    files.sort_by(|a, b| a.0.cmp(&b.0));
    for (_, disk_path) in &files {
        println!("cargo:rerun-if-changed={}", disk_path.display());
    }

    let out_dir = PathBuf::from(env::var("OUT_DIR").unwrap());
    let blob_path = out_dir.join("embedded_assets.zlib");
    let index_rs_path = out_dir.join("embedded_bundle.rs");

    let mut raw_concat = Vec::new();
    let mut entries_meta: Vec<(String, usize, usize)> = Vec::new();

    for (rel_key, disk_path) in &files {
        if let Ok(bytes) = fs::read(disk_path) {
            let offset = raw_concat.len();
            let len = bytes.len();
            raw_concat.extend_from_slice(&bytes);
            entries_meta.push((rel_key.clone(), offset, len));
        }
    }

    let mut enc = ZlibEncoder::new(Vec::new(), Compression::best());
    enc.write_all(&raw_concat).expect("zlib encode failed");
    let compressed = enc.finish().expect("zlib finish failed");
    fs::write(&blob_path, &compressed).expect("write embedded_assets.zlib failed");

    let mut rs = File::create(&index_rs_path).expect("create embedded_bundle.rs failed");
    writeln!(
        rs,
        "pub static EMBEDDED_ZLIB_BLOB: &[u8] = include_bytes!(concat!(env!(\"OUT_DIR\"), \"/embedded_assets.zlib\"));"
    )
    .unwrap();
    writeln!(rs, "pub static EMBEDDED_UNCOMPRESSED_LEN: usize = {};", raw_concat.len()).unwrap();
    writeln!(rs, "pub static EMBEDDED_INDEX: &[(&str, usize, usize)] = &[").unwrap();
    for (k, off, len) in &entries_meta {
        writeln!(rs, "    ({k:?}, {off}, {len}),").unwrap();
    }
    writeln!(rs, "];").unwrap();
}
