//! Build-time Asset Packer & Windows PE Icon/Version Resource Compiler for `PlayAssistant.exe`.
//!
//! 1. Embeds `build/play_assistant.ico` + Windows VersionInfo directly into `PlayAssistant.exe`.
//! 2. Zlib-compresses `web_ui/*` and `games/*/*.json` into `$OUT_DIR/embedded_bundle.rs` so
//!    `PlayAssistant.exe` runs as a TRUE SINGLE-FILE PORTABLE `.exe` anywhere on Windows without
//!    needing `_internal/`, `.bat` files, Python, or external folders!
//! 3. Strictly enforces `AGENTS.md` Rule 4: never embeds `.sqlite3`, `.db`, `.locres`, `.pak`, `.env`, or `.py`.

use std::env;
use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};

use flate2::write::ZlibEncoder;
use flate2::Compression;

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

fn main() {
    let manifest_dir = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let repo_root = manifest_dir
        .parent()
        .and_then(Path::parent)
        .and_then(Path::parent)
        .expect("Failed to locate repository root from pa-app");

    // 1. Embed Windows multi-resolution `.ico` & PE Version Info
    let ico_path = repo_root.join("build").join("play_assistant.ico");
    println!("cargo:rerun-if-changed={}", ico_path.display());
    if env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut res = winresource::WindowsResource::new();
        if ico_path.is_file() {
            res.set_icon(ico_path.to_str().unwrap());
        }
        res.set("ProductName", "Play Assistant");
        res.set(
            "FileDescription",
            "Play Assistant — Multi-Game Pure Native Tactical Companion",
        );
        res.set("LegalCopyright", "PlayAssistant Local Companion");
        let _ = res.compile();
    }

    // 2. Pack `web_ui/` & `games/` JSON/JS/HTML/CSS assets into single zlib-compressed blob
    println!("cargo:rerun-if-changed={}", repo_root.join("web_ui").display());
    println!("cargo:rerun-if-changed={}", repo_root.join("games").display());

    let mut files = Vec::new();
    collect_files(repo_root, "web_ui", &mut files);
    collect_files(repo_root, "games", &mut files);
    files.sort_by(|a, b| a.0.cmp(&b.0));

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
