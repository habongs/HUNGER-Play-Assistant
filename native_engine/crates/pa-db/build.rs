//! Build-time single-source-of-truth version & release build ID injector (`pa-db`).
//!
//! Reads the repository root `VERSION` file so `ENGINE_VERSION` (`"<VERSION>-native"`)
//! can never drift from `VERSION`, and injects `PA_RELEASE_BUILD_ID` when provided by
//! `build_tools/build_native_exe.py` (or a deterministic `dev-<VERSION>` fallback for `cargo test`).

use std::env;
use std::fs;
use std::path::{Path, PathBuf};

fn main() {
    let manifest_dir = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let repo_root = manifest_dir
        .parent()
        .and_then(Path::parent)
        .and_then(Path::parent)
        .expect("Failed to locate repository root from pa-db");

    let version_path = repo_root.join("VERSION");
    println!("cargo:rerun-if-changed={}", version_path.display());
    println!("cargo:rerun-if-env-changed=PA_RELEASE_BUILD_ID");

    let raw_ver = fs::read_to_string(&version_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", version_path.display()));
    let base_ver = raw_ver.trim();
    assert!(
        !base_ver.is_empty(),
        "Repository root VERSION file must not be empty"
    );
    let parts: Vec<&str> = base_ver.split('.').collect();
    assert!(
        parts.len() == 3 && parts.iter().all(|p| !p.is_empty() && p.chars().all(|c| c.is_ascii_digit())),
        "VERSION must be a 3-part numeric semver (got {base_ver:?})"
    );

    let engine_ver = format!("{base_ver}-native");
    let build_id = env::var("PA_RELEASE_BUILD_ID")
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| format!("dev-{base_ver}"));

    println!("cargo:rustc-env=PA_ROOT_VERSION={base_ver}");
    println!("cargo:rustc-env=PA_ENGINE_VERSION={engine_ver}");
    println!("cargo:rustc-env=PA_RELEASE_BUILD_ID={build_id}");
}
