//! Pure-Rust Read-Only Unreal Engine `Game.locres` Parser, Multi-Variant ZIP Reader,
//! Multi-Drive Steam Library Auto-Discovery (`C:`..`Z:`), and Non-Destructive Translation Importer.
//!
//! Design guarantees (`AGENTS.md` Rules 2, 3, 4, 5):
//! - 100% Game-Agnostic: all Steam folder names, relative `.locres` paths, and ZIP hints are
//!   loaded declaratively from `GameSpec.localization` (`game_spec.json`).
//! - Strictly read-only on game/Steam files and downloads; never modifies or copies `.locres`/`.zip`.
//! - Strictly preserves all 6 personal SQLite tables (`HA_UserProfile`, `HA_StashInventory`,
//!   `HA_UserQuestProgress`, `HA_EquipmentChecklist`, `HA_MapBookmark`, `HA_AppSetting`).

use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};

use flate2::read::DeflateDecoder;
use regex::Regex;
use rusqlite::params;
use serde_json::{json, Value};

use crate::store::{normalize_lookup_key, split_bilingual_smart_rust, NativeStore};

const LOCRES_MAGIC: [u8; 16] = [
    0x0e, 0x14, 0x74, 0x75, 0x67, 0x4a, 0x03, 0xfc, 0x4a, 0x15, 0x90, 0x9d, 0xc3, 0x37, 0x7f, 0x1b,
];
const MAX_LOCRES_BYTES: usize = 32 * 1024 * 1024;
const MAX_JSON_BYTES: usize = 24 * 1024 * 1024;
const MAX_ZIP_SCAN_BYTES: u64 = 96 * 1024 * 1024;

#[derive(Clone, Debug)]
pub struct LocresEntry {
    pub namespace: String,
    pub key: String,
    pub source_hash: u32,
    pub text: String,
}

#[derive(Clone, Debug)]
pub struct ZipLocresCandidate {
    pub entry_name: String,
    pub variant: String, // "bilingual" | "korean" | "english" | "unknown"
    pub bytes: Vec<u8>,
}

/// Remove zero-width / BOM characters and trim whitespace.
pub fn clean_loc_text(s: &str) -> String {
    s.chars()
        .filter(|&c| !matches!(c, '\u{200b}' | '\u{200c}' | '\u{200d}' | '\u{feff}' | '\u{2060}'))
        .collect::<String>()
        .trim()
        .to_string()
}

fn has_hangul(s: &str) -> bool {
    s.chars().any(|c| ('\u{AC00}'..='\u{D7A3}').contains(&c))
}

/// Extract a clean file basename from a full disk path or annotated source label.
fn extract_display_basename(path_or_label: &str) -> String {
    let trimmed = path_or_label.trim();
    if trimmed.is_empty() {
        return String::new();
    }
    let without_variant = if let Some(idx) = trimmed.rfind(" (") {
        let tail = &trimmed[idx..];
        if tail.ends_with(')') && !tail.contains('\\') && !tail.contains('/') {
            &trimmed[..idx]
        } else {
            trimmed
        }
    } else {
        trimmed
    };
    let unwrapped = if let (Some(lp), Some(rp)) = (without_variant.find('('), without_variant.rfind(')')) {
        if lp < rp {
            let inner = &without_variant[lp + 1..rp];
            if inner.contains('\\') || inner.contains('/') {
                inner
            } else {
                without_variant
            }
        } else {
            without_variant
        }
    } else {
        without_variant
    };
    let stripped = unwrapped.strip_prefix("[직접 선택한 파일] ").unwrap_or(unwrapped);
    Path::new(stripped)
        .file_name()
        .and_then(|n| n.to_str())
        .filter(|s| !s.is_empty())
        .unwrap_or(stripped)
        .to_string()
}

/// Standard IEEE CRC32 over UTF-32-LE code units — exact match to UE `FCrc::StrCrc32` /
/// `FTextLocalizationResource::HashString`.
pub fn ue_str_crc32(text: &str) -> u32 {
    if text.is_empty() {
        return 0;
    }
    let mut crc: u32 = 0xFFFF_FFFF;
    for ch in text.chars() {
        for b in (ch as u32).to_le_bytes() {
            crc ^= b as u32;
            for _ in 0..8 {
                if (crc & 1) != 0 {
                    crc = (crc >> 1) ^ 0xEDB8_8320;
                } else {
                    crc >>= 1;
                }
            }
        }
    }
    !crc
}

fn title_case_ascii(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut prev_alpha = false;
    for ch in s.chars() {
        if ch.is_alphabetic() {
            if !prev_alpha {
                for uc in ch.to_uppercase() {
                    out.push(uc);
                }
            } else {
                for lc in ch.to_lowercase() {
                    out.push(lc);
                }
            }
            prev_alpha = true;
        } else {
            out.push(ch);
            prev_alpha = ch == '\'';
        }
    }
    out
}

/// Ordered UE DataTable `source_hash` candidates for an English canonical label.
pub fn ue_candidate_hashes(name_en: &str) -> Vec<u32> {
    let base = clean_loc_text(name_en);
    if base.is_empty() {
        return Vec::new();
    }
    let mut variants = vec![base.clone(), format!("{base} "), format!(" {base}")];
    if base.contains(" - ") {
        variants.push(base.replace(" - ", " • "));
        variants.push(base.replace(" - ", " · "));
    }
    if base.contains(" • ") {
        variants.push(base.replace(" • ", " - "));
    }
    let tc = if base.chars().all(|c| !c.is_ascii_lowercase())
        || base.chars().all(|c| !c.is_ascii_uppercase())
    {
        let t = title_case_ascii(&base);
        variants.push(t.clone());
        variants.push(format!("{t} "));
        t
    } else {
        base.clone()
    };
    if tc.contains(" of ") && !tc.contains(" of the ") {
        let ot = tc.replacen(" of ", " of the ", 1);
        variants.push(ot.clone());
        variants.push(format!("{ot} "));
    }
    if !tc.to_ascii_lowercase().starts_with("the ") {
        variants.push(format!("The {tc}"));
        variants.push(format!("The {tc} "));
    }
    let mut out = Vec::with_capacity(variants.len());
    let mut seen = HashSet::new();
    for v in variants {
        let h = ue_str_crc32(&v);
        if h != 0 && seen.insert(h) {
            out.push(h);
        }
    }
    out
}

/// FIPS 180-4 SHA-256 hex digest (zero external crates).
pub fn sha256_hex(data: &[u8]) -> String {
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
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
        0x5be0cd19,
    ];
    let bit_len = (data.len() as u64) * 8;
    let mut msg = data.to_vec();
    msg.push(0x80);
    while (msg.len() % 64) != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_be_bytes());
    for chunk in msg.chunks_exact(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([
                chunk[i * 4],
                chunk[i * 4 + 1],
                chunk[i * 4 + 2],
                chunk[i * 4 + 3],
            ]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }
        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh] = h;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(t1);
            d = c;
            c = b;
            b = a;
            a = t1.wrapping_add(t2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }
    let mut out = String::with_capacity(64);
    for v in h {
        out.push_str(&format!("{v:08x}"));
    }
    out
}

/// Standard Base64 decoder accepting raw base64 or Data URLs (`data:...;base64,...`).
pub fn decode_base64_payload(input: &str) -> Result<Vec<u8>, String> {
    let trimmed = input.trim();
    let b64 = if let Some((_, rhs)) = trimmed.split_once(";base64,") {
        rhs
    } else if let Some((_, rhs)) = trimmed.split_once(',') {
        if trimmed.starts_with("data:") {
            rhs
        } else {
            trimmed
        }
    } else {
        trimmed
    };
    let mut out = Vec::with_capacity((b64.len() * 3) / 4);
    let mut buf: u32 = 0;
    let mut bits: u8 = 0;
    for b in b64.bytes() {
        let val = match b {
            b'A'..=b'Z' => b - b'A',
            b'a'..=b'z' => b - b'a' + 26,
            b'0'..=b'9' => b - b'0' + 52,
            b'+' | b'-' => 62,
            b'/' | b'_' => 63,
            b'=' | b'\r' | b'\n' | b' ' | b'\t' => continue,
            _ => return Err("잘못된 Base64 파일 데이터입니다.".into()),
        };
        buf = (buf << 6) | (val as u32);
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push(((buf >> bits) & 0xFF) as u8);
        }
    }
    Ok(out)
}

// =============================================================================
// 1. Unreal Engine `Game.locres` Binary Parser (Compact v1 / v2 / v3)
// =============================================================================

struct BinReader<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> BinReader<'a> {
    fn new(data: &'a [u8]) -> Self {
        Self { data, pos: 0 }
    }
    fn seek(&mut self, pos: usize) -> Result<(), String> {
        if pos > self.data.len() {
            return Err("잘린 locres 파일입니다(offset 범위 초과).".into());
        }
        self.pos = pos;
        Ok(())
    }
    fn read_bytes(&mut self, n: usize) -> Result<&'a [u8], String> {
        if n > MAX_LOCRES_BYTES || self.pos.saturating_add(n) > self.data.len() {
            return Err("잘린 locres 파일입니다.".into());
        }
        let s = &self.data[self.pos..self.pos + n];
        self.pos += n;
        Ok(s)
    }
    fn read_i32(&mut self) -> Result<i32, String> {
        let b = self.read_bytes(4)?;
        Ok(i32::from_le_bytes([b[0], b[1], b[2], b[3]]))
    }
    fn read_u32(&mut self) -> Result<u32, String> {
        let b = self.read_bytes(4)?;
        Ok(u32::from_le_bytes([b[0], b[1], b[2], b[3]]))
    }
    fn read_i64(&mut self) -> Result<i64, String> {
        let b = self.read_bytes(8)?;
        Ok(i64::from_le_bytes([
            b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7],
        ]))
    }
    fn read_count(&mut self) -> Result<usize, String> {
        let n = self.read_i32()?;
        if !(0..=250_000).contains(&n) {
            return Err(format!("locres 항목 개수 오류: {n}"));
        }
        Ok(n as usize)
    }
    fn read_fstring(&mut self) -> Result<String, String> {
        let n = self.read_i32()?;
        if n == 0 {
            return Ok(String::new());
        }
        if n < 0 {
            let units = (-n) as usize;
            if units > 1_000_000 {
                return Err("locres UTF-16 문자열 길이 오류".into());
            }
            let raw = self.read_bytes(units * 2)?;
            let mut u16s = Vec::with_capacity(units);
            for c in raw.chunks_exact(2) {
                u16s.push(u16::from_le_bytes([c[0], c[1]]));
            }
            while u16s.last() == Some(&0) {
                u16s.pop();
            }
            Ok(String::from_utf16_lossy(&u16s))
        } else {
            let len = n as usize;
            if len > 2_000_000 {
                return Err("locres UTF-8 문자열 길이 오류".into());
            }
            let raw = self.read_bytes(len)?;
            let mut slice = raw;
            while slice.last() == Some(&0) {
                slice = &slice[..slice.len() - 1];
            }
            Ok(String::from_utf8_lossy(slice).into_owned())
        }
    }
}

/// Parse UE `Game.locres` binary (Compact v1, v2, or v3).
pub fn parse_locres(data: &[u8]) -> Result<Vec<LocresEntry>, String> {
    if data.len() < 25 || data.len() > MAX_LOCRES_BYTES {
        return Err("유효한 Game.locres 파일 크기가 아닙니다.".into());
    }
    if data[..16] != LOCRES_MAGIC {
        return Err("지원하지 않는 locres 헤더입니다(UE Compact 포맷 필요).".into());
    }
    let version = data[16];
    if !matches!(version, 1 | 2 | 3) {
        return Err(format!("지원하지 않는 locres 버전(v{version})입니다."));
    }

    let mut r = BinReader::new(data);
    r.seek(17)?;
    let str_offset_i64 = r.read_i64()?;
    if str_offset_i64 < 25 || (str_offset_i64 as usize) >= data.len() {
        return Err("locres 문자열 테이블 위치 오류".into());
    }
    let str_offset = str_offset_i64 as usize;

    // 1. Read string table
    r.seek(str_offset)?;
    let str_count = r.read_count()?;
    let mut strings = Vec::with_capacity(str_count);
    for _ in 0..str_count {
        let s = r.read_fstring()?;
        if version >= 2 {
            let _ref_cnt = r.read_i32()?;
        }
        strings.push(s);
    }

    // 2. Read namespace / key table
    r.seek(25)?;
    if version >= 2 {
        let _total_entries = r.read_u32()?;
    }
    let ns_count = r.read_count()?;
    let mut out = Vec::new();
    for _ in 0..ns_count {
        if version >= 3 {
            let _ns_hash = r.read_u32()?;
        }
        let ns = r.read_fstring()?;
        let key_count = r.read_count()?;
        for _ in 0..key_count {
            if version >= 3 {
                let _key_hash = r.read_u32()?;
            }
            let key = r.read_fstring()?;
            let source_hash = r.read_u32()?;
            let idx = r.read_i32()?;
            if idx < 0 || (idx as usize) >= strings.len() {
                return Err("locres 문자열 인덱스 범위 오류".into());
            }
            out.push(LocresEntry {
                namespace: ns.clone(),
                key,
                source_hash,
                text: strings[idx as usize].clone(),
            });
        }
    }
    Ok(out)
}

/// Content-based variant classification — 100% immune to CP949/ALZip garbled ZIP folder names!
pub fn classify_locres_variant(entries: &[LocresEntry], raw_name_bytes: &[u8]) -> &'static str {
    let mut hangul_total = 0usize;
    let mut bilingual_hits = 0usize;
    for e in entries {
        let t = clean_loc_text(&e.text);
        if t.len() < 3 || !has_hangul(&t) {
            continue;
        }
        hangul_total += 1;
        let (_, en_opt, closed) = split_bilingual_smart_rust(&t);
        if closed {
            if let Some(en) = en_opt {
                if en.chars().filter(|c| c.is_ascii_alphabetic()).count() >= 2 {
                    bilingual_hits += 1;
                }
            }
        }
        if hangul_total >= 1200 {
            break;
        }
    }
    if hangul_total == 0 {
        return "english";
    }
    if bilingual_hits >= 100
        || (hangul_total >= 20 && bilingual_hits * 100 / hangul_total >= 12)
        || (hangul_total > 0 && hangul_total < 20 && bilingual_hits * 100 / hangul_total >= 50)
    {
        return "bilingual";
    }
    // Secondary filename hint check (UTF-8 or CP949 `병기` = BA B4 B1 E2, ASCII `bilingual`)
    let name_lossy = String::from_utf8_lossy(raw_name_bytes).to_lowercase();
    let has_cp949_bi = raw_name_bytes.windows(4).any(|w| w == [0xBA, 0xB4, 0xB1, 0xE2]);
    if name_lossy.contains("병기") || name_lossy.contains("bilingual") || has_cp949_bi {
        if bilingual_hits >= 10 {
            return "bilingual";
        }
    }
    "korean"
}

fn classify_zip_entry_name_hint(raw_name: &[u8]) -> &'static str {
    let lossy = String::from_utf8_lossy(raw_name).to_lowercase();
    let has_cp949_bi = raw_name.windows(4).any(|w| w == [0xBA, 0xB4, 0xB1, 0xE2]);
    let has_cp949_en = raw_name.windows(4).any(|w| w == [0xBF, 0xB5, 0xB9, 0xAE]); // 영문
    if lossy.contains("병기") || lossy.contains("bilingual") || has_cp949_bi || has_cp949_en {
        return "bilingual";
    }
    let has_cp949_ko = raw_name.windows(4).any(|w| w == [0xC7, 0xD1, 0xB1, 0xDB]); // 한글
    if lossy.contains("한글") || lossy.contains("korean") || has_cp949_ko {
        return "korean";
    }
    "auto"
}

fn variant_label_ko(v: &str) -> &'static str {
    match v {
        "bilingual" => "한영 병기",
        "korean" => "한글 전용",
        "english" => "영문 원본",
        _ => "자동 감지",
    }
}

// =============================================================================
// 2. Pure-Rust Minimal ZIP Reader (`stored` + `deflate`, CP949-safe filenames)
// =============================================================================

#[derive(Clone, Debug)]
struct ZipCdEntry {
    raw_name: Vec<u8>,
    method: u16,
    comp_size: usize,
    uncomp_size: usize,
    local_offset: usize,
}

fn read_u16_le(d: &[u8], off: usize) -> u16 {
    u16::from_le_bytes([d[off], d[off + 1]])
}
fn read_u32_le(d: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([d[off], d[off + 1], d[off + 2], d[off + 3]])
}

fn parse_zip_central_directory(zip_bytes: &[u8]) -> Result<Vec<ZipCdEntry>, String> {
    if zip_bytes.len() < 22 {
        return Err("유효한 ZIP 파일이 아닙니다.".into());
    }
    // Locate End of Central Directory signature `PK\x05\x06`
    let search_start = zip_bytes.len().saturating_sub(65_557);
    let mut eocd_pos = None;
    for i in (search_start..=zip_bytes.len() - 22).rev() {
        if &zip_bytes[i..i + 4] == b"PK\x05\x06" {
            let comment_len = read_u16_le(zip_bytes, i + 20) as usize;
            if i + 22 + comment_len == zip_bytes.len() {
                eocd_pos = Some(i);
                break;
            }
        }
    }
    let eocd = eocd_pos.ok_or_else(|| "ZIP 끝 헤더(EOCD)를 찾을 수 없습니다.".to_string())?;
    let total_entries = read_u16_le(zip_bytes, eocd + 10) as usize;
    let cd_size = read_u32_le(zip_bytes, eocd + 12) as usize;
    let cd_offset = read_u32_le(zip_bytes, eocd + 16) as usize;
    if cd_offset.saturating_add(cd_size) > zip_bytes.len() {
        return Err("ZIP 중앙 디렉토리 범위 오류".into());
    }
    let mut pos = cd_offset;
    let cd_end = cd_offset + cd_size;
    let mut entries = Vec::with_capacity(total_entries.min(4096));
    while pos + 46 <= cd_end && entries.len() < 20_000 {
        if &zip_bytes[pos..pos + 4] != b"PK\x01\x02" {
            break;
        }
        let method = read_u16_le(zip_bytes, pos + 10);
        let comp_size = read_u32_le(zip_bytes, pos + 20) as usize;
        let uncomp_size = read_u32_le(zip_bytes, pos + 24) as usize;
        let name_len = read_u16_le(zip_bytes, pos + 28) as usize;
        let extra_len = read_u16_le(zip_bytes, pos + 30) as usize;
        let comment_len = read_u16_le(zip_bytes, pos + 32) as usize;
        let local_offset = read_u32_le(zip_bytes, pos + 42) as usize;
        let next_pos = pos + 46 + name_len + extra_len + comment_len;
        if next_pos > cd_end {
            break;
        }
        let raw_name = zip_bytes[pos + 46..pos + 46 + name_len].to_vec();
        entries.push(ZipCdEntry {
            raw_name,
            method,
            comp_size,
            uncomp_size,
            local_offset,
        });
        pos = next_pos;
    }
    Ok(entries)
}

fn extract_zip_entry(zip_bytes: &[u8], ent: &ZipCdEntry, max_bytes: usize) -> Result<Vec<u8>, String> {
    if ent.uncomp_size > max_bytes {
        return Err(format!("ZIP 내부 파일 크기 초과 ({} bytes)", ent.uncomp_size));
    }
    let lo = ent.local_offset;
    if lo + 30 > zip_bytes.len() || &zip_bytes[lo..lo + 4] != b"PK\x03\x04" {
        return Err("ZIP 로컬 헤더 손상".into());
    }
    let fname_len = read_u16_le(zip_bytes, lo + 26) as usize;
    let extra_len = read_u16_le(zip_bytes, lo + 28) as usize;
    let data_start = lo + 30 + fname_len + extra_len;
    let data_end = data_start.saturating_add(ent.comp_size);
    if data_end > zip_bytes.len() {
        return Err("ZIP 압축 데이터 범위 초과".into());
    }
    let payload = &zip_bytes[data_start..data_end];
    match ent.method {
        0 => Ok(payload.to_vec()),
        8 => {
            let mut dec = DeflateDecoder::new(payload);
            let mut out = Vec::with_capacity(ent.uncomp_size.min(max_bytes));
            let mut limited = dec.by_ref().take((max_bytes + 1) as u64);
            limited
                .read_to_end(&mut out)
                .map_err(|e| format!("ZIP 압축 해제 실패: {e}"))?;
            if out.len() > max_bytes {
                return Err("ZIP 압축 해제 크기 제한 초과".into());
            }
            Ok(out)
        }
        m => Err(format!("지원하지 않는 ZIP 압축 방식(method={m})")),
    }
}

fn raw_name_ends_with_filename(raw_name: &[u8], target_ascii_lower: &[u8]) -> bool {
    let n = target_ascii_lower.len();
    if raw_name.len() < n {
        return false;
    }
    let tail = &raw_name[raw_name.len() - n..];
    if !tail
        .iter()
        .zip(target_ascii_lower.iter())
        .all(|(&a, &b)| a.to_ascii_lowercase() == b)
    {
        return false;
    }
    if raw_name.len() == n {
        return true;
    }
    let prev = raw_name[raw_name.len() - n - 1];
    prev == b'/' || prev == b'\\'
}

/// Extract ALL `Game.locres` files from a ZIP archive (at any nesting depth, UTF-8 or CP949 names).
pub fn extract_zip_locres_candidates(zip_bytes: &[u8]) -> Result<Vec<ZipLocresCandidate>, String> {
    let entries = parse_zip_central_directory(zip_bytes)?;
    let mut out = Vec::new();
    for ent in &entries {
        if raw_name_ends_with_filename(&ent.raw_name, b"game.locres") {
            let bytes = extract_zip_entry(zip_bytes, ent, MAX_LOCRES_BYTES)?;
            if let Ok(parsed) = parse_locres(&bytes) {
                let variant = classify_locres_variant(&parsed, &ent.raw_name).to_string();
                let entry_name = String::from_utf8_lossy(&ent.raw_name).into_owned();
                out.push(ZipLocresCandidate {
                    entry_name,
                    variant,
                    bytes,
                });
            }
        }
    }
    Ok(out)
}

pub fn extract_zip_items_json(zip_bytes: &[u8], filenames: &[String]) -> Result<Option<Vec<u8>>, String> {
    let entries = parse_zip_central_directory(zip_bytes)?;
    let targets: Vec<Vec<u8>> = if filenames.is_empty() {
        vec![b"items_db.json".to_vec()]
    } else {
        filenames
            .iter()
            .map(|s| s.to_ascii_lowercase().into_bytes())
            .collect()
    };
    for ent in &entries {
        if targets
            .iter()
            .any(|t| raw_name_ends_with_filename(&ent.raw_name, t))
        {
            let bytes = extract_zip_entry(zip_bytes, ent, MAX_JSON_BYTES)?;
            return Ok(Some(bytes));
        }
    }
    Ok(None)
}

/// Fast ZIP Central Directory peek without decompressing the entire archive.
fn peek_zip_for_onboarding(path: &Path, items_names: &[String]) -> (bool, Vec<String>) {
    let Ok(meta) = fs::metadata(path) else {
        return (false, Vec::new());
    };
    if meta.len() > MAX_ZIP_SCAN_BYTES || meta.len() < 22 {
        return (false, Vec::new());
    }
    let Ok(bytes) = fs::read(path) else {
        return (false, Vec::new());
    };
    let Ok(entries) = parse_zip_central_directory(&bytes) else {
        return (false, Vec::new());
    };
    let targets: Vec<Vec<u8>> = if items_names.is_empty() {
        vec![b"items_db.json".to_vec()]
    } else {
        items_names
            .iter()
            .map(|s| s.to_ascii_lowercase().into_bytes())
            .collect()
    };
    let mut has_items = false;
    let mut locres_variants = Vec::new();
    for ent in &entries {
        if targets
            .iter()
            .any(|t| raw_name_ends_with_filename(&ent.raw_name, t))
        {
            has_items = true;
        }
        if raw_name_ends_with_filename(&ent.raw_name, b"game.locres") {
            let hint = classify_zip_entry_name_hint(&ent.raw_name);
            locres_variants.push(hint.to_string());
        }
    }
    (has_items, locres_variants)
}

// =============================================================================
// 3. Multi-Drive Windows Steam Library & Downloads Auto-Discovery (`C:`..`Z:`)
// =============================================================================

#[cfg(windows)]
fn read_registry_string(hkey_root: windows_sys::Win32::System::Registry::HKEY, subkey: &str, value_name: &str) -> Option<String> {
    use windows_sys::Win32::System::Registry::{
        RegCloseKey, RegOpenKeyExW, RegQueryValueExW, KEY_READ, REG_EXPAND_SZ, REG_SZ,
    };
    let sub_w: Vec<u16> = subkey.encode_utf16().chain(std::iter::once(0)).collect();
    let val_w: Vec<u16> = value_name.encode_utf16().chain(std::iter::once(0)).collect();
    let mut hkey = std::ptr::null_mut();
    let rc = unsafe { RegOpenKeyExW(hkey_root, sub_w.as_ptr(), 0, KEY_READ, &mut hkey) };
    if rc != 0 || hkey.is_null() {
        return None;
    }
    let mut vtype: u32 = 0;
    let mut buf_bytes: u32 = 0;
    let rc_q = unsafe {
        RegQueryValueExW(
            hkey,
            val_w.as_ptr(),
            std::ptr::null_mut(),
            &mut vtype,
            std::ptr::null_mut(),
            &mut buf_bytes,
        )
    };
    if rc_q != 0 || buf_bytes == 0 || (vtype != REG_SZ && vtype != REG_EXPAND_SZ) {
        unsafe { RegCloseKey(hkey) };
        return None;
    }
    let mut buf = vec![0u16; (buf_bytes as usize / 2) + 2];
    let mut actual = buf_bytes;
    let rc_q2 = unsafe {
        RegQueryValueExW(
            hkey,
            val_w.as_ptr(),
            std::ptr::null_mut(),
            &mut vtype,
            buf.as_mut_ptr() as *mut u8,
            &mut actual,
        )
    };
    unsafe { RegCloseKey(hkey) };
    if rc_q2 != 0 {
        return None;
    }
    let end = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
    let s = String::from_utf16_lossy(&buf[..end]).trim().to_string();
    if s.is_empty() {
        None
    } else {
        Some(s)
    }
}

#[cfg(windows)]
fn list_local_fixed_drives() -> Vec<PathBuf> {
    use windows_sys::Win32::Storage::FileSystem::{GetDriveTypeW, GetLogicalDrives};
    const DRIVE_REMOVABLE: u32 = 2;
    const DRIVE_FIXED: u32 = 3;
    let mask = unsafe { GetLogicalDrives() };
    let mut out = Vec::new();
    for bit in 0u32..26u32 {
        if (mask & (1u32 << bit)) == 0 {
            continue;
        }
        let letter = (b'A' + bit as u8) as char;
        let root_str = format!("{letter}:\\");
        let w: Vec<u16> = root_str.encode_utf16().chain(std::iter::once(0)).collect();
        let dtype = unsafe { GetDriveTypeW(w.as_ptr()) };
        if dtype == DRIVE_FIXED || dtype == DRIVE_REMOVABLE {
            out.push(PathBuf::from(root_str));
        }
    }
    out
}

#[cfg(not(windows))]
fn list_local_fixed_drives() -> Vec<PathBuf> {
    Vec::new()
}

fn parse_steam_libraryfolders_vdf(vdf_text: &str) -> Vec<PathBuf> {
    let mut out = Vec::new();
    let Ok(re) = Regex::new(r#"(?i)"path"\s+"([^"]+)""#) else {
        return out;
    };
    for cap in re.captures_iter(vdf_text) {
        let raw = cap[1].replace("\\\\", "\\");
        let p = PathBuf::from(raw.trim());
        if p.is_dir() {
            out.push(p);
        }
    }
    out
}

/// Discover ALL Steam library folders across Windows Registry, `libraryfolders.vdf`, AND all
/// fixed/removable drives (`C:`..`Z:`) without stalling on empty optical/network drives.
pub fn discover_all_steam_libraries() -> Vec<PathBuf> {
    let mut roots: Vec<PathBuf> = Vec::new();
    #[cfg(windows)]
    {
        use windows_sys::Win32::System::Registry::{HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE};
        for (hk, sub, val) in [
            (HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamExe"),
            (
                HKEY_LOCAL_MACHINE,
                r"SOFTWARE\WOW6432Node\Valve\Steam",
                "InstallPath",
            ),
            (HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ] {
            if let Some(s) = read_registry_string(hk, sub, val) {
                let p = PathBuf::from(s.replace('/', "\\"));
                let dir = if p.is_file() {
                    p.parent().map(Path::to_path_buf).unwrap_or(p)
                } else {
                    p
                };
                if dir.is_dir() {
                    roots.push(dir);
                }
            }
        }
    }

    // Probe standard library paths on EVERY fixed drive `C:`..`Z:`
    for drv in list_local_fixed_drives() {
        for sub in [
            "SteamLibrary",
            "Steam",
            r"Program Files (x86)\Steam",
            r"Program Files\Steam",
            r"Games\Steam",
            r"Games\SteamLibrary",
        ] {
            let cand = drv.join(sub);
            if cand.is_dir() {
                roots.push(cand);
            }
        }
    }

    // Expand `libraryfolders.vdf` from every discovered Steam root
    let mut expanded = roots.clone();
    for r in &roots {
        for vdf_rel in [r"steamapps\libraryfolders.vdf", r"config\libraryfolders.vdf"] {
            let vdf_p = r.join(vdf_rel);
            if let Ok(txt) = fs::read_to_string(&vdf_p) {
                expanded.extend(parse_steam_libraryfolders_vdf(&txt));
            }
        }
    }

    // Deduplicate case-insensitively on Windows
    let mut seen = HashSet::new();
    let mut unique = Vec::new();
    for p in expanded {
        let canon = p.canonicalize().unwrap_or(p);
        let key = canon.to_string_lossy().to_ascii_lowercase();
        if seen.insert(key) {
            unique.push(canon);
        }
    }
    unique
}

fn find_case_insensitive_child(parent: &Path, target_name: &str) -> Option<PathBuf> {
    let direct = parent.join(target_name);
    if direct.exists() {
        return Some(direct);
    }
    let target_low = target_name.to_ascii_lowercase();
    let Ok(rd) = fs::read_dir(parent) else {
        return None;
    };
    for ent in rd.flatten() {
        if ent
            .file_name()
            .to_string_lossy()
            .to_ascii_lowercase()
            == target_low
        {
            return Some(ent.path());
        }
    }
    None
}

fn strip_win_verbatim_prefix(p: &Path) -> String {
    let s = p.to_string_lossy().into_owned();
    s.strip_prefix(r"\\?\").unwrap_or(&s).to_string()
}

/// Bounded recursive + fast-probe scan of an unpacked localization patch folder (up to depth 8).
pub(crate) fn scan_unpacked_patch_dir(root_dir: &Path, locres_rel_paths: &[String]) -> Vec<Value> {
    let mut found = Vec::new();
    if !root_dir.is_dir() {
        return found;
    }
    let mut seen_cand_files = HashSet::new();
    let mut stack = vec![(root_dir.to_path_buf(), 0usize)];
    while let Some((cur, depth)) = stack.pop() {
        if depth <= 3 {
            for rel in locres_rel_paths {
                let direct = cur.join(rel.replace('/', "\\"));
                if direct.is_file() {
                    let k = strip_win_verbatim_prefix(&direct).to_ascii_lowercase();
                    if seen_cand_files.insert(k) {
                        if let Some(meta) = inspect_locres_file_meta(&direct) {
                            found.push(meta);
                        }
                    }
                }
            }
        }
        if depth >= 8 {
            continue;
        }
        if let Ok(sub_rd) = fs::read_dir(&cur) {
            for sub_e in sub_rd.flatten() {
                let sp = sub_e.path();
                if sp.is_dir() {
                    let dn = sp
                        .file_name()
                        .and_then(|n| n.to_str())
                        .unwrap_or_default()
                        .to_ascii_lowercase();
                    if dn.starts_with('.')
                        || matches!(
                            dn.as_str(),
                            "node_modules" | "target" | "__pycache__" | "binaries"
                        )
                    {
                        continue;
                    }
                    stack.push((sp, depth + 1));
                } else if sp
                    .file_name()
                    .and_then(|n| n.to_str())
                    .is_some_and(|n| n.eq_ignore_ascii_case("game.locres"))
                {
                    let k = strip_win_verbatim_prefix(&sp).to_ascii_lowercase();
                    if seen_cand_files.insert(k) {
                        if let Some(meta) = inspect_locres_file_meta(&sp) {
                            found.push(meta);
                        }
                    }
                }
            }
        }
    }
    found
}

fn inspect_locres_file_meta(path: &Path) -> Option<Value> {
    let meta = fs::metadata(path).ok()?;
    if !meta.is_file() || meta.len() == 0 || meta.len() > MAX_LOCRES_BYTES as u64 {
        return None;
    }
    let bytes = fs::read(path).ok()?;
    let entries = parse_locres(&bytes).ok()?;
    let variant = classify_locres_variant(&entries, path.to_string_lossy().as_bytes());
    let clean_path = strip_win_verbatim_prefix(path);
    Some(json!({
        "path": clean_path,
        "name": path.file_name().and_then(|n| n.to_str()).unwrap_or("Game.locres"),
        "size_bytes": meta.len(),
        "entry_count": entries.len(),
        "variant": variant,
        "variant_label": variant_label_ko(variant),
        "is_patched": variant == "bilingual" || variant == "korean",
    }))
}

fn user_candidate_dirs() -> Vec<PathBuf> {
    let mut dirs = Vec::new();
    if let Some(home) = std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .map(PathBuf::from)
    {
        for sub in ["Downloads", "Desktop"] {
            let p = home.join(sub);
            if p.is_dir() {
                dirs.push(p);
            }
        }
    }
    dirs
}

// =============================================================================
// 4. `NativeStore` Integration: Status, Auto-Import, Upload & DB Translation Sync
// =============================================================================

impl NativeStore {
    /// Inspect multi-drive Steam libraries + Downloads/Desktop for real `.locres`, patch `.zip`,
    /// and `items_db.json` candidates (read-only).
    pub fn build_onboarding_status_json(&self) -> Value {
        let active_cnt = self.total_active_items();
        let loc_spec = &self.spec.localization;
        let steam_libs = discover_all_steam_libraries();

        // 1. Scan all Steam libraries for declared `steam_app_dir` + `locres_rel_paths`
        let mut steam_locres = Vec::new();
        let mut seen_paths = HashSet::new();
        if !loc_spec.steam_app_dir.trim().is_empty() && !loc_spec.locres_rel_paths.is_empty() {
            for lib in &steam_libs {
                let common = lib.join("steamapps").join("common");
                let Some(game_dir) = find_case_insensitive_child(&common, &loc_spec.steam_app_dir) else {
                    continue;
                };
                for rel in &loc_spec.locres_rel_paths {
                    let cand = game_dir.join(rel.replace('/', "\\"));
                    if cand.is_file() {
                        let key = strip_win_verbatim_prefix(&cand).to_ascii_lowercase();
                        if seen_paths.insert(key) {
                            if let Some(meta) = inspect_locres_file_meta(&cand) {
                                steam_locres.push(meta);
                            }
                        }
                    }
                }
            }
        }

        // 2. Scan Downloads / Desktop for `.locres`, patch `.zip`, and `items_db.json`
        let mut items_candidates: Vec<(u64, Value)> = Vec::new();
        let mut patch_candidates: Vec<(u64, Value)> = Vec::new();
        let hints_low: Vec<String> = loc_spec
            .patch_zip_hints
            .iter()
            .map(|h| h.to_lowercase())
            .collect();
        let items_names: Vec<String> = if loc_spec.items_db_filenames.is_empty() {
            vec!["items_db.json".into()]
        } else {
            loc_spec.items_db_filenames.clone()
        };

        for dir in user_candidate_dirs() {
            let Ok(rd) = fs::read_dir(&dir) else { continue };
            for ent in rd.flatten() {
                let p = ent.path();
                let mtime = ent
                    .metadata()
                    .ok()
                    .and_then(|m| m.modified().ok())
                    .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                    .map(|d| d.as_secs())
                    .unwrap_or(0);
                let fname = p
                    .file_name()
                    .and_then(|n| n.to_str())
                    .unwrap_or_default()
                    .to_string();
                let fname_low = fname.to_lowercase();
                if p.is_file() {
                    if fname_low.ends_with(".locres") {
                        if let Some(meta) = inspect_locres_file_meta(&p) {
                            patch_candidates.push((mtime, meta));
                        }
                    } else if items_names
                        .iter()
                        .any(|n| fname_low == n.to_ascii_lowercase())
                    {
                        items_candidates.push((
                            mtime,
                            json!({
                                "path": strip_win_verbatim_prefix(&p),
                                "name": fname,
                                "kind": "json",
                            }),
                        ));
                    } else if fname_low.ends_with(".zip") {
                        let name_matches_hint = hints_low.is_empty()
                            || hints_low.iter().any(|h| fname_low.contains(h))
                            || fname_low.contains("locres")
                            || fname_low.contains("items");
                        if name_matches_hint {
                            let (has_items, loc_vars) = peek_zip_for_onboarding(&p, &items_names);
                            if has_items {
                                items_candidates.push((
                                    mtime,
                                    json!({
                                        "path": strip_win_verbatim_prefix(&p),
                                        "name": fname,
                                        "kind": "zip",
                                    }),
                                ));
                            }
                            if !loc_vars.is_empty() {
                                let mut uniq_vars: Vec<String> = Vec::new();
                                for v in &loc_vars {
                                    if !uniq_vars.contains(v) {
                                        uniq_vars.push(v.clone());
                                    }
                                }
                                patch_candidates.push((
                                    mtime,
                                    json!({
                                        "path": strip_win_verbatim_prefix(&p),
                                        "name": fname,
                                        "kind": "zip",
                                        "locres_count": loc_vars.len(),
                                        "variants": uniq_vars,
                                    }),
                                ));
                            }
                        }
                    }
                } else if p.is_dir() && hints_low.iter().any(|h| fname_low.contains(h)) {
                    for meta in scan_unpacked_patch_dir(&p, &loc_spec.locres_rel_paths) {
                        patch_candidates.push((mtime, meta));
                    }
                }
            }
        }

        // Most recently modified first
        items_candidates.sort_by(|a, b| b.0.cmp(&a.0));
        patch_candidates.sort_by(|a, b| b.0.cmp(&a.0));
        let items_out: Vec<Value> = items_candidates.into_iter().take(12).map(|(_, v)| v).collect();
        let patch_out: Vec<Value> = patch_candidates.into_iter().take(12).map(|(_, v)| v).collect();

        let loc_mode = self.get_setting("loc_mode", "");
        let loc_source = self.get_setting("loc_source", "");
        let loc_hash = self.get_setting("loc_hash", "");
        let raw_sel_path = self.get_setting("loc_selected_path", "");
        let raw_sel_name = self.get_setting("loc_selected_name", "");
        let loc_selected_entry = self.get_setting("loc_selected_entry", "");
        let loc_origin = self.get_setting("loc_origin", "");
        let loc_last_summary = self.get_setting("loc_last_summary", "");
        let loc_selected_path = if !raw_sel_path.is_empty() {
            raw_sel_path
        } else {
            loc_source.clone()
        };
        let loc_selected_name = if !raw_sel_name.is_empty() {
            raw_sel_name
        } else if !loc_source.is_empty() {
            extract_display_basename(&loc_source)
        } else {
            String::new()
        };
        let loc_connected = !loc_source.is_empty() || !loc_hash.is_empty();
        let loc_variant_label = if loc_mode == "bilingual" || loc_mode == "korean" {
            variant_label_ko(&loc_mode).to_string()
        } else {
            String::new()
        };
        let translated_cnt: i64 = self
            .conn
            .query_row(
                "SELECT COUNT(*) FROM items WHERE active=1 AND base_ko != '' AND ko != base_ko",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);

        json!({
            "ready": active_cnt > 0,
            "has_items": active_cnt > 0,
            "active_item_count": active_cnt,
            "translated_item_count": translated_cnt,
            "has_starter_catalog": true,
            "loc_connected": loc_connected,
            "loc_mode": loc_mode,
            "loc_variant_label": loc_variant_label,
            "loc_source": loc_source,
            "loc_selected_path": loc_selected_path,
            "loc_selected_name": loc_selected_name,
            "loc_selected_entry": loc_selected_entry,
            "loc_origin": loc_origin,
            "loc_last_summary": loc_last_summary,
            "loc_hash_short": loc_hash.chars().take(10).collect::<String>(),
            "steam_libraries_scanned": steam_libs.len(),
            "items_candidates": items_out,
            "patch_candidates": patch_out,
            "steam_locres": steam_locres,
        })
    }

    fn ensure_loc_keys_table(&self) {
        let _ = self.conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS loc_keys(
                 id TEXT NOT NULL,
                 ns TEXT NOT NULL,
                 k TEXT NOT NULL,
                 source_hash INTEGER NOT NULL,
                 PRIMARY KEY(id, ns, k)
             );
             CREATE TABLE IF NOT EXISTS translation_history(
                 ts TEXT DEFAULT CURRENT_TIMESTAMP,
                 id TEXT,
                 old TEXT,
                 new TEXT,
                 hash TEXT
             );",
        );
    }

    fn insert_item_alias(&self, item_id: &str, name: &str) {
        let cleaned = clean_loc_text(name);
        if cleaned.is_empty() {
            return;
        }
        let norm = normalize_lookup_key(&cleaned);
        if norm.is_empty() {
            return;
        }
        let exists: i64 = self
            .conn
            .query_row(
                "SELECT COUNT(*) FROM aliases WHERE id=?1 AND normalized=?2",
                params![item_id, norm],
                |r| r.get(0),
            )
            .unwrap_or(0);
        if exists == 0 {
            let _ = self.conn.execute(
                "INSERT INTO aliases(id, name, normalized) VALUES(?1, ?2, ?3)",
                params![item_id, cleaned, norm],
            );
        }
    }

    /// Apply parsed `Game.locres` bytes directly to active items + aliases + `HA_CanonicalDictionary`
    /// + `translation_history`, NEVER touching any of the 6 personal user tables!
    pub fn apply_locres_bytes(
        &mut self,
        active_bytes: &[u8],
        bilingual_index_bytes: Option<&[u8]>,
        mode_requested: &str,
        source_label: &str,
    ) -> Result<Value, String> {
        self.ensure_loc_keys_table();
        self.ensure_extra_logistics_schema();

        let records_vec = parse_locres(active_bytes)?;
        let detected_variant = classify_locres_variant(&records_vec, source_label.as_bytes());
        let digest = sha256_hex(active_bytes);

        let mut records_map: HashMap<(String, String), (u32, String)> =
            HashMap::with_capacity(records_vec.len());
        let mut by_hash: HashMap<u32, Vec<(String, String, u32)>> = HashMap::new();
        for e in &records_vec {
            records_map.insert(
                (e.namespace.clone(), e.key.clone()),
                (e.source_hash, e.text.clone()),
            );
            by_hash
                .entry(e.source_hash)
                .or_default()
                .push((e.namespace.clone(), e.key.clone(), e.source_hash));
        }

        // Build English -> (ns, key, hash) index from bilingual records if available
        let mut bi_en_idx: HashMap<String, Vec<(String, String, u32)>> = HashMap::new();
        let bi_records_owned = match bilingual_index_bytes {
            Some(bb) => parse_locres(bb).ok(),
            None if detected_variant == "bilingual" => Some(records_vec.clone()),
            None => None,
        };
        if let Some(ref bi_list) = bi_records_owned {
            for e in bi_list {
                let cleaned = clean_loc_text(&e.text);
                let (_, en_opt, closed) = split_bilingual_smart_rust(&cleaned);
                if closed {
                    if let Some(en) = en_opt {
                        let k = normalize_lookup_key(&en);
                        if !k.is_empty() {
                            bi_en_idx
                                .entry(k)
                                .or_default()
                                .push((e.namespace.clone(), e.key.clone(), e.source_hash));
                        }
                    }
                }
            }
        }

        // Load active catalog items
        let mut active_items: Vec<(String, String, String, String)> = Vec::new();
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT id, en, ko, base_ko FROM items WHERE active=1")
        {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                ))
            }) {
                active_items.extend(rows.flatten());
            }
        }
        if active_items.is_empty() {
            return Err("먼저 아이템 카탈로그가 로드되어 있어야 합니다.".into());
        }

        // Load existing saved loc_keys
        let mut saved_loc_keys: HashMap<String, Vec<(String, String, u32)>> = HashMap::new();
        if let Ok(mut stmt) = self
            .conn
            .prepare("SELECT id, ns, k, source_hash FROM loc_keys")
        {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, i64>(3)? as u32,
                ))
            }) {
                for (id, ns, k, h) in rows.flatten() {
                    saved_loc_keys.entry(id).or_default().push((ns, k, h));
                }
            }
        }

        let mut matched = 0usize;
        let mut changed = 0usize;
        let mut missing_cnt = 0usize;
        let mut ambiguous_cnt = 0usize;
        let mut sample_changes: Vec<Value> = Vec::new();

        let tx_ok = self.conn.execute_batch("BEGIN IMMEDIATE").is_ok();
        for (id, en, old_ko, base_ko) in &active_items {
            let en_norm = normalize_lookup_key(en);
            let mut candidate_keys: Vec<(String, String, u32)> = Vec::new();
            let mut used_new_keys = false;

            // Priority 1: bilingual exact English match (highest precision)
            if let Some(ks) = bi_en_idx.get(&en_norm) {
                candidate_keys = ks.clone();
                used_new_keys = true;
            }
            // Priority 2: previously saved loc_keys
            if candidate_keys.is_empty() {
                if let Some(ks) = saved_loc_keys.get(id) {
                    candidate_keys = ks.clone();
                }
            }
            // Priority 3: UE source_hash CRC32 over UTF-32-LE (works even on standalone ko-only Game.locres!)
            if candidate_keys.is_empty() {
                for h in ue_candidate_hashes(en) {
                    if let Some(hits) = by_hash.get(&h) {
                        let pref: Vec<_> = hits
                            .iter()
                            .filter(|(ns, _, _)| ns.is_empty() || ns == "Herbs" || ns == "Items")
                            .cloned()
                            .collect();
                        candidate_keys = if pref.is_empty() { hits.clone() } else { pref };
                        used_new_keys = true;
                        break;
                    }
                }
            }

            let valid: Vec<(&str, &str, u32, String)> = candidate_keys
                .iter()
                .filter_map(|(ns, k, h)| {
                    let (rec_h, rec_t) = records_map.get(&(ns.clone(), k.clone()))?;
                    if *rec_h == *h {
                        let cleaned = clean_loc_text(rec_t);
                        if !cleaned.is_empty() {
                            return Some((ns.as_str(), k.as_str(), *h, cleaned));
                        }
                    }
                    None
                })
                .collect();

            if valid.is_empty() {
                missing_cnt += 1;
                continue;
            }
            let uniq_texts: HashSet<&str> = valid.iter().map(|v| v.3.as_str()).collect();
            let display = if uniq_texts.len() == 1 {
                valid[0].3.clone()
            } else {
                // Prefer root/empty namespace when multiple texts collide
                if let Some(v0) = valid.iter().find(|v| v.0.is_empty()) {
                    v0.3.clone()
                } else {
                    ambiguous_cnt += 1;
                    continue;
                }
            };

            let (ko_part, en_part, is_closed) = split_bilingual_smart_rust(&display);
            let new_ko = if is_closed
                && en_part
                    .as_deref()
                    .is_some_and(|ep| normalize_lookup_key(ep) == en_norm)
                && !ko_part.is_empty()
            {
                clean_loc_text(&ko_part)
            } else {
                display.clone()
            };
            if new_ko.is_empty() {
                missing_cnt += 1;
                continue;
            }
            matched += 1;

            // Preserve original base_ko if empty so rollback works cleanly
            if base_ko.is_empty() && !old_ko.is_empty() {
                let _ = self
                    .conn
                    .execute("UPDATE items SET base_ko=?1 WHERE id=?2", params![old_ko, id]);
            }
            if used_new_keys {
                let _ = self.conn.execute("DELETE FROM loc_keys WHERE id=?1", params![id]);
                for (ns, k, h, _) in &valid {
                    let _ = self.conn.execute(
                        "INSERT OR IGNORE INTO loc_keys(id, ns, k, source_hash) VALUES(?1, ?2, ?3, ?4)",
                        params![id, ns, k, *h as i64],
                    );
                }
            }
            for alias_s in [
                old_ko.as_str(),
                new_ko.as_str(),
                display.as_str(),
                &format!("{new_ko} ({en})"),
            ] {
                self.insert_item_alias(id, alias_s);
            }
            if new_ko != *old_ko {
                changed += 1;
                let _ = self
                    .conn
                    .execute("UPDATE items SET ko=?1 WHERE id=?2", params![new_ko, id]);
                let _ = self.conn.execute(
                    "INSERT INTO translation_history(id, old, new, hash) VALUES(?1, ?2, ?3, ?4)",
                    params![id, old_ko, new_ko, digest],
                );
                if sample_changes.len() < 8 {
                    sample_changes.push(json!({"id": id, "old": old_ko, "new": new_ko}));
                }
            }
        }

        // Also update `HA_CanonicalDictionary` entries (`item`, `quest`, `profession`, `skill`, `place`, ...)
        // by matching `ue_source_hash` so profession/quest/skill aliases stay synced with the user's patch!
        let mut dict_updated = 0usize;
        let mut dict_rows: Vec<(i64, String, String, u32, String)> = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT dict_id, name_en, name_ko_current, ue_source_hash, aliases_json FROM HA_CanonicalDictionary",
        ) {
            if let Ok(rows) = stmt.query_map([], |r| {
                Ok((
                    r.get::<_, i64>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, i64>(3)? as u32,
                    r.get::<_, String>(4)?,
                ))
            }) {
                dict_rows.extend(rows.flatten());
            }
        }
        for (dict_id, name_en, old_ko, saved_h, aliases_raw) in dict_rows {
            let mut found_text: Option<String> = None;
            let mut hashes = vec![saved_h];
            hashes.extend(ue_candidate_hashes(&name_en));
            for h in hashes {
                if h == 0 {
                    continue;
                }
                if let Some(hits) = by_hash.get(&h) {
                    if let Some((ns, k, _)) = hits.first() {
                        if let Some((_, txt)) = records_map.get(&(ns.clone(), k.clone())) {
                            let c = clean_loc_text(txt);
                            if !c.is_empty() {
                                found_text = Some(c);
                                break;
                            }
                        }
                    }
                }
            }
            if let Some(disp) = found_text {
                let (ko_p, _, closed) = split_bilingual_smart_rust(&disp);
                let pure_ko = if closed && !ko_p.is_empty() {
                    clean_loc_text(&ko_p)
                } else {
                    disp.clone()
                };
                let mut aliases: Vec<String> =
                    serde_json::from_str(&aliases_raw).unwrap_or_default();
                for cand in [&old_ko, &pure_ko, &disp] {
                    if !cand.is_empty() && !aliases.iter().any(|x| x == cand) {
                        aliases.push(cand.clone());
                    }
                }
                let aliases_json = serde_json::to_string(&aliases).unwrap_or_else(|_| "[]".into());
                let _ = self.conn.execute(
                    "UPDATE HA_CanonicalDictionary
                     SET name_ko_current=?1, bilingual_display=?2, aliases_json=?3, patch_hash=?4,
                         updated_at=datetime('now')
                     WHERE dict_id=?5",
                    params![pure_ko, disp, aliases_json, digest, dict_id],
                );
                dict_updated += 1;
            }
        }

        if tx_ok {
            let _ = self.conn.execute_batch("COMMIT");
        }

        if matched == 0 {
            return Err("Game.locres에서 활성 아이템과 일치하는 번역 항목을 찾지 못했습니다.".into());
        }

        let eff_mode = if detected_variant == "bilingual" || detected_variant == "korean" {
            detected_variant
        } else if !mode_requested.is_empty() {
            mode_requested
        } else {
            "korean"
        };
        let sel_name = extract_display_basename(source_label);
        let summary = format!(
            "{matched}종 매칭 · {changed}종 명칭 갱신 (사전 {dict_updated}건 동기화)"
        );
        self.set_setting("loc_hash", &digest);
        self.set_setting("loc_mode", eff_mode);
        self.set_setting("loc_source", source_label);
        self.set_setting("loc_selected_path", source_label);
        self.set_setting("loc_selected_name", &sel_name);
        self.set_setting("loc_selected_entry", "");
        self.set_setting("loc_origin", "direct");
        self.set_setting("loc_last_summary", &summary);
        self.refresh_catalog_cache();
        self.bump_revision();

        let v_lbl = variant_label_ko(detected_variant);
        Ok(json!({
            "ok": true,
            "source": source_label,
            "selected_path": source_label,
            "selected_name": sel_name,
            "selected_entry": "",
            "selected_origin": "direct",
            "summary": summary,
            "variant": detected_variant,
            "variant_label": v_lbl,
            "entries": records_vec.len(),
            "matched": matched,
            "changed": changed,
            "dict_updated": dict_updated,
            "missing_count": missing_cnt,
            "ambiguous_count": ambiguous_cnt,
            "sha": digest,
            "active_item_count": self.total_active_items(),
            "sample_changes": sample_changes,
            "message": format!(
                "한글패치({v_lbl}) 적용 완료: {matched}종 매칭 · {changed}종 명칭 갱신 (사전 {dict_updated}건 동기화, 출처: {source_label})"
            ),
        }))
    }

    /// Pick the requested variant (`bilingual` | `korean` | `auto`) from a multi-variant ZIP and apply it.
    pub fn apply_locres_zip_bytes(
        &mut self,
        zip_bytes: &[u8],
        mode_requested: &str,
        source_label: &str,
    ) -> Result<Value, String> {
        let mut items_imported = 0usize;
        let items_names = self.spec.localization.items_db_filenames.clone();
        if let Ok(Some(json_bytes)) = extract_zip_items_json(zip_bytes, &items_names) {
            if let Ok(cnt) = self.import_items_json_bytes(&json_bytes) {
                items_imported = cnt;
            }
        }

        let cands = extract_zip_locres_candidates(zip_bytes)?;
        if cands.is_empty() {
            if items_imported > 0 {
                let sel_name = extract_display_basename(source_label);
                let summary = format!("아이템 카탈로그 {items_imported}종 반영");
                return Ok(json!({
                    "ok": true,
                    "source": source_label,
                    "selected_path": source_label,
                    "selected_name": sel_name,
                    "selected_entry": "items_db.json",
                    "summary": summary,
                    "imported_items": items_imported,
                    "active_item_count": self.total_active_items(),
                    "message": format!("ZIP에서 아이템 카탈로그 {items_imported}종을 가져왔습니다."),
                }));
            }
            return Err(
                "ZIP 파일 안에서 유효한 Game.locres 또는 items_db.json을 찾지 못했습니다.".into(),
            );
        }

        let want = match mode_requested.trim().to_ascii_lowercase().as_str() {
            "bilingual" | "bi" | "both" => "bilingual",
            "korean" | "ko" | "ko_only" => "korean",
            _ => "auto",
        };
        let bi_cand = cands.iter().find(|c| c.variant == "bilingual");
        let ko_cand = cands.iter().find(|c| c.variant == "korean");

        let chosen = match want {
            "bilingual" => bi_cand.or(ko_cand).unwrap_or(&cands[0]),
            "korean" => ko_cand.or(bi_cand).unwrap_or(&cands[0]),
            _ => bi_cand.or(ko_cand).unwrap_or(&cands[0]),
        };

        let bi_index_bytes = bi_cand.map(|c| c.bytes.as_slice());
        let clean_name = extract_display_basename(source_label);
        let label = format!("{clean_name} ({})", variant_label_ko(&chosen.variant));
        let mut res = self.apply_locres_bytes(&chosen.bytes, bi_index_bytes, want, &label)?;
        self.set_setting("loc_selected_path", source_label);
        self.set_setting("loc_selected_name", &clean_name);
        self.set_setting("loc_selected_entry", &chosen.entry_name);
        if let Some(obj) = res.as_object_mut() {
            obj.insert("selected_path".into(), json!(source_label));
            obj.insert("selected_name".into(), json!(clean_name));
            obj.insert("selected_entry".into(), json!(chosen.entry_name));
            obj.insert(
                "available_variants".into(),
                json!(cands.iter().map(|c| c.variant.clone()).collect::<Vec<_>>()),
            );
            if items_imported > 0 {
                obj.insert("imported_items".into(), json!(items_imported));
            }
        }
        Ok(res)
    }

    /// Import an `items_db.json` payload without modifying any of the 6 personal tables.
    pub fn import_items_json_bytes(&mut self, json_bytes: &[u8]) -> Result<usize, String> {
        if json_bytes.len() > MAX_JSON_BYTES {
            return Err("아이템 DB 파일이 너무 큽니다.".into());
        }
        let val: Value =
            serde_json::from_slice(json_bytes).map_err(|e| format!("JSON 파싱 실패: {e}"))?;
        let arr = val
            .get("items")
            .and_then(Value::as_array)
            .or_else(|| val.as_array())
            .ok_or_else(|| "유효한 items 배열이 없는 JSON입니다.".to_string())?;
        if arr.is_empty() {
            return Err("아이템 목록이 비어 있습니다.".into());
        }
        let tx_ok = self.conn.execute_batch("BEGIN IMMEDIATE").is_ok();
        let mut count = 0usize;
        for row in arr {
            let Some(id) = row.get("id").and_then(Value::as_str).map(str::trim) else {
                continue;
            };
            if id.is_empty() {
                continue;
            }
            let en = row.get("en").and_then(Value::as_str).unwrap_or(id).trim();
            let ko_raw = row.get("ko").and_then(Value::as_str).unwrap_or(en).trim();
            let ko = if ko_raw.is_empty() { en } else { ko_raw };
            let cat = row.get("category").and_then(Value::as_str).unwrap_or("");
            let rar = row.get("rarity").and_then(Value::as_str).unwrap_or("");
            let price = row
                .get("base_price")
                .or_else(|| row.get("price"))
                .and_then(Value::as_i64)
                .unwrap_or(0)
                .max(0);
            let stack = row
                .get("max_stack")
                .or_else(|| row.get("stack"))
                .and_then(Value::as_i64)
                .unwrap_or(1)
                .max(1);
            let tier = row.get("tier").and_then(Value::as_str).unwrap_or("");
            let quests = row
                .get("quests")
                .map(|q| serde_json::to_string(q).unwrap_or_else(|_| "[]".into()))
                .unwrap_or_else(|| "[]".into());

            let existing_ko: Option<(String, String)> = self
                .conn
                .query_row(
                    "SELECT en, ko FROM items WHERE id=?1",
                    params![id],
                    |r| Ok((r.get(0)?, r.get(1)?)),
                )
                .ok();
            let keep_ko = match existing_ko {
                Some((old_en, old_ko)) if old_en == en && !old_ko.is_empty() => old_ko,
                _ => ko.to_string(),
            };
            let _ = self.conn.execute(
                "INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
                 VALUES(?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, 1)
                 ON CONFLICT(id) DO UPDATE SET
                   en=excluded.en, ko=?3, base_ko=excluded.base_ko, category=excluded.category,
                   rarity=excluded.rarity, price=excluded.price, stack=excluded.stack,
                   tier=excluded.tier, quests=excluded.quests, active=1",
                params![id, en, keep_ko, ko, cat, rar, price, stack, tier, quests],
            );
            self.insert_item_alias(id, en);
            self.insert_item_alias(id, ko);
            self.insert_item_alias(id, &keep_ko);
            count += 1;
        }
        if tx_ok {
            let _ = self.conn.execute_batch("COMMIT");
        }
        self.refresh_catalog_cache();
        self.bump_revision();
        Ok(count)
    }

    fn finalize_selected_file_meta(
        &self,
        mut res: Value,
        selected_path: &str,
        selected_name: &str,
        origin: &str,
        persist_loc_settings: bool,
    ) -> Value {
        if persist_loc_settings {
            self.set_setting("loc_selected_path", selected_path);
            self.set_setting("loc_selected_name", selected_name);
            self.set_setting("loc_origin", origin);
        }
        if let Some(obj) = res.as_object_mut() {
            obj.insert("selected_path".into(), json!(selected_path));
            obj.insert("selected_name".into(), json!(selected_name));
            obj.insert("selected_origin".into(), json!(origin));
        }
        res
    }

    /// Auto-detect and import from Steam libraries (`C:`..`Z:`) or Downloads/Desktop candidates.
    pub fn onboarding_auto_import(&mut self, body: &Value) -> Result<Value, String> {
        let mode = body
            .get("mode")
            .and_then(Value::as_str)
            .unwrap_or("auto")
            .trim()
            .to_ascii_lowercase();
        let prefer_path = body
            .get("path")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty());

        if let Some(p_str) = prefer_path {
            let p = PathBuf::from(p_str);
            if p.is_dir() {
                let cands = scan_unpacked_patch_dir(&p, &self.spec.localization.locres_rel_paths);
                if cands.is_empty() {
                    return Err(format!("선택한 폴더 안에서 Game.locres를 찾지 못했습니다: {p_str}"));
                }
                let want_var = if mode == "korean" { "korean" } else { "bilingual" };
                let chosen = cands
                    .iter()
                    .find(|c| c.get("variant").and_then(Value::as_str) == Some(want_var))
                    .unwrap_or(&cands[0]);
                let chosen_path = chosen
                    .get("path")
                    .and_then(Value::as_str)
                    .ok_or_else(|| "패치 경로 오류".to_string())?;
                let bi_bytes = cands
                    .iter()
                    .find(|c| c.get("variant").and_then(Value::as_str) == Some("bilingual"))
                    .and_then(|c| c.get("path").and_then(Value::as_str))
                    .and_then(|bp| fs::read(bp).ok());
                let raw = fs::read(chosen_path).map_err(|e| format!("파일 읽기 실패: {e}"))?;
                let res = self.apply_locres_bytes(&raw, bi_bytes.as_deref(), &mode, chosen_path)?;
                let disp_name = extract_display_basename(chosen_path);
                return Ok(self.finalize_selected_file_meta(
                    res,
                    chosen_path,
                    &disp_name,
                    "manual_path",
                    true,
                ));
            }
            if !p.is_file() {
                return Err(format!("선택한 파일을 찾을 수 없습니다: {p_str}"));
            }
            let fname = p
                .file_name()
                .and_then(|n| n.to_str())
                .unwrap_or(p_str)
                .to_string();
            let raw = fs::read(&p).map_err(|e| format!("파일 읽기 실패: {e}"))?;
            let is_json_only = fname.to_ascii_lowercase().ends_with(".json");
            let res = self.import_uploaded_bytes(p_str, &raw, "auto", &mode)?;
            return Ok(self.finalize_selected_file_meta(
                res,
                p_str,
                &fname,
                "manual_path",
                !is_json_only,
            ));
        }

        let status = self.build_onboarding_status_json();
        let steam_list = status
            .get("steam_locres")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        let patch_list = status
            .get("patch_candidates")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();

        // 1. Prefer an actually-patched Steam `Game.locres` first when mode == "auto"
        // (or when Steam's variant matches the user's explicit mode!).
        let steam_pick = steam_list.iter().find(|s| {
            let patched = s.get("is_patched").and_then(Value::as_bool).unwrap_or(false);
            let var = s.get("variant").and_then(Value::as_str).unwrap_or("");
            patched && (mode == "auto" || mode.is_empty() || var == mode)
        });
        if let Some(sp) = steam_pick {
            if let Some(p_str) = sp.get("path").and_then(Value::as_str) {
                let raw = fs::read(p_str).map_err(|e| format!("스팀 Game.locres 읽기 실패: {e}"))?;
                let res = self.apply_locres_bytes(
                    &raw,
                    None,
                    &mode,
                    &format!("스팀 설치본 ({p_str})"),
                )?;
                return Ok(self.finalize_selected_file_meta(
                    res,
                    p_str,
                    "Game.locres (스팀 설치본)",
                    "steam",
                    true,
                ));
            }
        }

        // 2. Otherwise pick the best Downloads/Desktop patch ZIP or `.locres` matching `mode`
        let want_var = if mode == "korean" { "korean" } else { "bilingual" };
        let picked_cand = patch_list
            .iter()
            .find(|pc| {
                pc.get("variant").and_then(Value::as_str) == Some(want_var)
                    || pc
                        .get("variants")
                        .and_then(Value::as_array)
                        .is_some_and(|arr| arr.iter().any(|v| v.as_str() == Some(want_var)))
            })
            .or_else(|| patch_list.first());
        if let Some(pc) = picked_cand {
            if let Some(p_str) = pc.get("path").and_then(Value::as_str) {
                let fname = pc
                    .get("name")
                    .and_then(Value::as_str)
                    .unwrap_or_else(|| p_str);
                let disp_name = extract_display_basename(fname);
                let raw = fs::read(p_str).map_err(|e| format!("패치 파일 읽기 실패: {e}"))?;
                if disp_name.to_ascii_lowercase().ends_with(".locres") {
                    let bi_sibling = patch_list
                        .iter()
                        .find(|c| c.get("variant").and_then(Value::as_str) == Some("bilingual"))
                        .and_then(|c| c.get("path").and_then(Value::as_str))
                        .and_then(|bp| fs::read(bp).ok());
                    let res = self.apply_locres_bytes(&raw, bi_sibling.as_deref(), &mode, p_str)?;
                    return Ok(self.finalize_selected_file_meta(
                        res,
                        p_str,
                        &disp_name,
                        "auto_file",
                        true,
                    ));
                }
                let res = self.import_uploaded_bytes(p_str, &raw, "auto", &mode)?;
                return Ok(self.finalize_selected_file_meta(
                    res,
                    p_str,
                    &disp_name,
                    "auto_file",
                    true,
                ));
            }
        }

        // 3. Fallback: if Steam has an unpatched English Game.locres, report clearly instead of faking success!
        if !steam_list.is_empty() {
            return Err(
                "스팀 게임 폴더는 감지했으나 아직 영문 원본 Game.locres 상태입니다. 다운로드한 한글패치 .zip 또는 Game.locres 파일을 [파일 직접 선택]으로 지정해 주세요."
                    .into(),
            );
        }

        Err(
            "스팀 설치 폴더 및 다운로드 폴더에서 한글패치(.zip / Game.locres)를 찾지 못했습니다. [파일 직접 선택] 버튼으로 한글패치 .zip 또는 Game.locres 파일을 선택해 주세요."
                .into(),
        )
    }

    pub fn import_uploaded_bytes(
        &mut self,
        filename: &str,
        raw: &[u8],
        kind: &str,
        mode: &str,
    ) -> Result<Value, String> {
        let low = filename.trim().to_ascii_lowercase();
        let is_zip = kind == "zip"
            || low.ends_with(".zip")
            || (raw.len() >= 4 && &raw[..4] == b"PK\x03\x04");
        let is_locres = kind == "locres"
            || low.ends_with(".locres")
            || (raw.len() >= 16 && raw[..16] == LOCRES_MAGIC);
        let is_json = kind == "json" || low.ends_with(".json");

        if is_zip {
            return self.apply_locres_zip_bytes(raw, mode, filename);
        }
        if is_locres {
            return self.apply_locres_bytes(raw, None, mode, filename);
        }
        if is_json {
            let cnt = self.import_items_json_bytes(raw)?;
            let clean_name = extract_display_basename(filename);
            let summary = format!("아이템 카탈로그 {cnt}종 반영");
            return Ok(json!({
                "ok": true,
                "source": filename,
                "selected_path": filename,
                "selected_name": clean_name,
                "selected_entry": "",
                "summary": summary,
                "imported_items": cnt,
                "active_item_count": self.total_active_items(),
                "message": format!("'{clean_name}'에서 아이템 {cnt}종을 가져왔습니다."),
            }));
        }
        Err(format!(
            "지원하지 않는 파일 형식입니다: '{filename}' (.zip / .locres / .json 파일만 지원)"
        ))
    }

    pub fn onboarding_upload(&mut self, body: &Value) -> Result<Value, String> {
        let filename = body
            .get("filename")
            .and_then(Value::as_str)
            .unwrap_or("upload.bin");
        let b64 = body
            .get("content_base64")
            .and_then(Value::as_str)
            .ok_or_else(|| "업로드 파일 내용(content_base64)이 비어 있습니다.".to_string())?;
        let kind = body.get("kind").and_then(Value::as_str).unwrap_or("auto");
        let mode = body.get("mode").and_then(Value::as_str).unwrap_or("auto");
        let raw = decode_base64_payload(b64)?;
        if raw.is_empty() {
            return Err("업로드 파일이 비어 있습니다.".into());
        }
        let clean_name = extract_display_basename(filename);
        let is_json_only = clean_name.to_ascii_lowercase().ends_with(".json");
        let res = self.import_uploaded_bytes(&clean_name, &raw, kind, mode)?;
        let manual_label = format!("[직접 선택한 파일] {clean_name}");
        Ok(self.finalize_selected_file_meta(
            res,
            &manual_label,
            &clean_name,
            "manual_upload",
            !is_json_only,
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use flate2::write::DeflateEncoder;
    use flate2::Compression;
    use std::io::Write;

    fn write_ue_string(buf: &mut Vec<u8>, s: &str) {
        if s.is_empty() {
            buf.extend_from_slice(&0i32.to_le_bytes());
            return;
        }
        if s.is_ascii() {
            let n = (s.len() + 1) as i32;
            buf.extend_from_slice(&n.to_le_bytes());
            buf.extend_from_slice(s.as_bytes());
            buf.push(0);
        } else {
            let mut u16s: Vec<u16> = s.encode_utf16().collect();
            u16s.push(0);
            let n = -(u16s.len() as i32);
            buf.extend_from_slice(&n.to_le_bytes());
            for u in u16s {
                buf.extend_from_slice(&u.to_le_bytes());
            }
        }
    }

    fn build_compact_v1_locres(entries: &[(&str, &str, u32, &str)]) -> Vec<u8> {
        let mut strings: Vec<&str> = Vec::new();
        let mut str_idx: HashMap<&str, i32> = HashMap::new();
        let mut by_ns: HashMap<&str, Vec<(&str, u32, i32)>> = HashMap::new();
        for &(ns, k, h, txt) in entries {
            let idx = *str_idx.entry(txt).or_insert_with(|| {
                let i = strings.len() as i32;
                strings.push(txt);
                i
            });
            by_ns.entry(ns).or_default().push((k, h, idx));
        }
        let mut keys_buf = Vec::new();
        keys_buf.extend_from_slice(&(by_ns.len() as i32).to_le_bytes());
        for (ns, list) in &by_ns {
            write_ue_string(&mut keys_buf, ns);
            keys_buf.extend_from_slice(&(list.len() as i32).to_le_bytes());
            for &(k, h, idx) in list {
                write_ue_string(&mut keys_buf, k);
                keys_buf.extend_from_slice(&h.to_le_bytes());
                keys_buf.extend_from_slice(&idx.to_le_bytes());
            }
        }
        let str_offset = (17 + 8 + keys_buf.len()) as i64;
        let mut out = Vec::new();
        out.extend_from_slice(&LOCRES_MAGIC);
        out.push(1);
        out.extend_from_slice(&str_offset.to_le_bytes());
        out.extend_from_slice(&keys_buf);
        out.extend_from_slice(&(strings.len() as i32).to_le_bytes());
        for s in strings {
            write_ue_string(&mut out, s);
        }
        out
    }

    fn build_test_zip(files: &[(&[u8], &[u8], bool)]) -> Vec<u8> {
        let mut out = Vec::new();
        let mut cd = Vec::new();
        for &(name, content, deflate) in files {
            let local_off = out.len() as u32;
            let (method, payload): (u16, Vec<u8>) = if deflate {
                let mut enc = DeflateEncoder::new(Vec::new(), Compression::default());
                enc.write_all(content).unwrap();
                (8, enc.finish().unwrap())
            } else {
                (0, content.to_vec())
            };
            out.extend_from_slice(b"PK\x03\x04");
            out.extend_from_slice(&20u16.to_le_bytes());
            out.extend_from_slice(&0u16.to_le_bytes());
            out.extend_from_slice(&method.to_le_bytes());
            out.extend_from_slice(&0u32.to_le_bytes()); // time+date
            out.extend_from_slice(&0u32.to_le_bytes()); // crc
            out.extend_from_slice(&(payload.len() as u32).to_le_bytes());
            out.extend_from_slice(&(content.len() as u32).to_le_bytes());
            out.extend_from_slice(&(name.len() as u16).to_le_bytes());
            out.extend_from_slice(&0u16.to_le_bytes());
            out.extend_from_slice(name);
            out.extend_from_slice(&payload);

            cd.extend_from_slice(b"PK\x01\x02");
            cd.extend_from_slice(&20u16.to_le_bytes());
            cd.extend_from_slice(&20u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&method.to_le_bytes());
            cd.extend_from_slice(&0u32.to_le_bytes());
            cd.extend_from_slice(&0u32.to_le_bytes());
            cd.extend_from_slice(&(payload.len() as u32).to_le_bytes());
            cd.extend_from_slice(&(content.len() as u32).to_le_bytes());
            cd.extend_from_slice(&(name.len() as u16).to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u32.to_le_bytes());
            cd.extend_from_slice(&local_off.to_le_bytes());
            cd.extend_from_slice(name);
        }
        let cd_off = out.len() as u32;
        let cd_size = cd.len() as u32;
        out.extend_from_slice(&cd);
        out.extend_from_slice(b"PK\x05\x06");
        out.extend_from_slice(&0u32.to_le_bytes());
        out.extend_from_slice(&(files.len() as u16).to_le_bytes());
        out.extend_from_slice(&(files.len() as u16).to_le_bytes());
        out.extend_from_slice(&cd_size.to_le_bytes());
        out.extend_from_slice(&cd_off.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out
    }

    #[test]
    fn parses_multi_variant_cp949_zip_and_ue_hash() {
        let h_flask = ue_str_crc32("Iron Flask");
        let h_herb = ue_str_crc32("Silver Leaf");
        assert_ne!(h_flask, 0);
        let ko_loc = build_compact_v1_locres(&[
            ("", "K1", h_flask, "철 플라스크"),
            ("Herbs", "K2", h_herb, "은빛 잎사귀"),
        ]);
        let bi_loc = build_compact_v1_locres(&[
            ("", "K1", h_flask, "강철 물병 (Iron Flask)"),
            ("Herbs", "K2", h_herb, "은빛 잎 (Silver Leaf)"),
        ]);
        // Simulate CP949 non-UTF-8 folder bytes (Korean Windows ALZip!)
        let cp949_ko_path = b"\xC7\xD1\xB1\xDB/Content/Localization/Game/en/Game.locres";
        let cp949_bi_path = b"\xC7\xD1\xBF\xB5 \xBA\xB4\xB1\xE2/Content/Localization/Game/en/Game.locres";
        let zip = build_test_zip(&[
            (cp949_ko_path, &ko_loc, true),
            (cp949_bi_path, &bi_loc, true),
        ]);
        let cands = extract_zip_locres_candidates(&zip).expect("extract zip");
        assert_eq!(cands.len(), 2);
        assert!(cands.iter().any(|c| c.variant == "korean"));
        assert!(cands.iter().any(|c| c.variant == "bilingual"));
    }

    #[test]
    fn discovers_depth7_unpacked_dual_variant_patch_dir() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_v489_unpacked_locres_test_{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&tmp_dir);
        let patch_root = tmp_dir.join("Sample 한글패치 - 12.23");
        let ko_file = patch_root
            .join("한글")
            .join("SampleApp")
            .join("Content")
            .join("Localization")
            .join("Game")
            .join("en")
            .join("Game.locres");
        let bi_file = patch_root
            .join("한영 병기")
            .join("SampleApp")
            .join("Content")
            .join("Localization")
            .join("Game")
            .join("en")
            .join("Game.locres");
        fs::create_dir_all(ko_file.parent().unwrap()).unwrap();
        fs::create_dir_all(bi_file.parent().unwrap()).unwrap();

        let h1 = ue_str_crc32("Iron Flask");
        let h2 = ue_str_crc32("Silver Leaf");
        fs::write(
            &ko_file,
            build_compact_v1_locres(&[("", "K1", h1, "철 물병"), ("", "K2", h2, "은 잎")]),
        )
        .unwrap();
        fs::write(
            &bi_file,
            build_compact_v1_locres(&[
                ("", "K1", h1, "철 물병 (Iron Flask)"),
                ("", "K2", h2, "은 잎 (Silver Leaf)"),
            ]),
        )
        .unwrap();

        let rels = vec!["Content/Localization/Game/en/Game.locres".to_string()];
        let found = scan_unpacked_patch_dir(&patch_root, &rels);
        assert_eq!(found.len(), 2, "both depth-7 unpacked variants must be discovered");
        assert!(found.iter().any(|v| v["variant"].as_str() == Some("korean")));
        assert!(found.iter().any(|v| v["variant"].as_str() == Some("bilingual")));

        let _ = fs::remove_dir_all(&tmp_dir);
    }

    #[test]
    fn auto_import_and_candidate_switch_expose_selected_file_metadata() {
        let tmp_dir = std::env::temp_dir().join(format!(
            "pa_v4819_selected_file_meta_test_{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&tmp_dir);
        fs::create_dir_all(&tmp_dir).unwrap();

        let db_path = tmp_dir.join("meta_test.sqlite3");
        let spec_dir = tmp_dir.join("games").join("generic_test");
        fs::create_dir_all(&spec_dir).unwrap();
        fs::write(
            spec_dir.join("game_spec.json"),
            r#"{"game_id":"generic_test","display_name":"Generic Test"}"#,
        )
        .unwrap();
        let mut st = NativeStore::open_for_game(&tmp_dir, "generic_test", Some(&db_path)).expect("open store");

        // Insert two synthetic game-agnostic items so UE hash matching succeeds on any GamePack
        let _ = st.conn.execute(
            "INSERT OR REPLACE INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
             VALUES('IT_FLASK', 'Iron Flask', '기본 물병', '기본 물병', 'Misc', 'Common', 100, 1, 'C', '[]', 1),
                   ('IT_LEAF', 'Silver Leaf', '기본 잎', '기본 잎', 'Misc', 'Common', 80, 5, 'C', '[]', 1)",
            [],
        );
        st.refresh_catalog_cache();

        // Fresh DB must default `onboarding.dismissed.v1` to "0" (Quick Setup visible on first launch!)
        assert_eq!(st.get_setting("onboarding.dismissed.v1", "0"), "0");

        let h1 = ue_str_crc32("Iron Flask");
        let h2 = ue_str_crc32("Silver Leaf");
        let ko_loc = build_compact_v1_locres(&[("", "K1", h1, "강철 물병"), ("", "K2", h2, "은빛 잎")]);
        let bi_loc = build_compact_v1_locres(&[
            ("", "K1", h1, "강철 물병 (Iron Flask)"),
            ("", "K2", h2, "은빛 잎 (Silver Leaf)"),
        ]);
        let zip_a = tmp_dir.join("Patch_Alpha_v1.zip");
        let zip_b = tmp_dir.join("Patch_Beta_v2.zip");
        fs::write(
            &zip_a,
            build_test_zip(&[
                (b"korean/Game.locres", &ko_loc, true),
                (b"bilingual/Game.locres", &bi_loc, true),
            ]),
        )
        .unwrap();
        fs::write(
            &zip_b,
            build_test_zip(&[(b"korean_only/Game.locres", &ko_loc, true)]),
        )
        .unwrap();

        let zip_a_str = zip_a.to_string_lossy().to_string();
        let res_a = st
            .onboarding_auto_import(&json!({ "path": zip_a_str, "mode": "auto" }))
            .expect("import zip_a");
        assert_eq!(res_a["selected_path"].as_str(), Some(zip_a_str.as_str()));
        assert_eq!(res_a["selected_name"].as_str(), Some("Patch_Alpha_v1.zip"));
        assert_eq!(res_a["selected_entry"].as_str(), Some("bilingual/Game.locres"));
        assert_eq!(res_a["variant"].as_str(), Some("bilingual"));

        let status_a = st.build_onboarding_status_json();
        assert_eq!(status_a["loc_connected"].as_bool(), Some(true));
        assert_eq!(status_a["loc_selected_path"].as_str(), Some(zip_a_str.as_str()));
        assert_eq!(status_a["loc_selected_name"].as_str(), Some("Patch_Alpha_v1.zip"));
        assert_eq!(status_a["loc_selected_entry"].as_str(), Some("bilingual/Game.locres"));
        assert!(
            status_a["loc_last_summary"]
                .as_str()
                .unwrap_or("")
                .contains("매칭"),
            "summary must describe matched items"
        );

        // Switching to a second candidate updates every persisted metadata field cleanly
        let zip_b_str = zip_b.to_string_lossy().to_string();
        let res_b = st
            .onboarding_auto_import(&json!({ "path": zip_b_str, "mode": "korean" }))
            .expect("switch to zip_b");
        assert_eq!(res_b["selected_path"].as_str(), Some(zip_b_str.as_str()));
        assert_eq!(res_b["selected_name"].as_str(), Some("Patch_Beta_v2.zip"));
        assert_eq!(res_b["selected_entry"].as_str(), Some("korean_only/Game.locres"));

        let status_b = st.build_onboarding_status_json();
        assert_eq!(status_b["loc_selected_path"].as_str(), Some(zip_b_str.as_str()));
        assert_eq!(status_b["loc_selected_name"].as_str(), Some("Patch_Beta_v2.zip"));

        drop(st);
        let _ = fs::remove_dir_all(&tmp_dir);
    }
}
