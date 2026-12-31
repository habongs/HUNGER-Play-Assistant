//! Pure-Rust Declarative Appearance (`외형`) & Château Crafting/Refining (`샤토 제작/정제`)
//! Screen Scanner (`[` hotkey).
//!
//! 100% Game-Agnostic: resolves items, professions, and characters declaratively from
//! `NativeStore` (`GameDataBundle` + `HA_CanonicalDictionary` + `HA_CosmeticSchema`).

use std::collections::HashSet;

use pa_db::{normalize_lookup_key, split_bilingual_smart_rust, NativeStore};
use regex::Regex;
use serde_json::{json, Value};

use crate::growth_scan::{GrowthScanStatusKind, NativeGrowthScanResult};
use crate::ocr::{recognize_bgr_winrt_boxes, recognize_bgr_winrt_lines, OcrTextBox};
use crate::ops::resize_bgr_area;

fn compact_norm(s: &str) -> String {
    s.chars()
        .filter(|c| c.is_alphanumeric())
        .flat_map(|c| c.to_lowercase())
        .collect()
}

fn crop_bgr(bgr: &[u8], fw: usize, fh: usize, x: usize, y: usize, cw: usize, ch: usize) -> Option<Vec<u8>> {
    if cw < 2 || ch < 2 || x + cw > fw || y + ch > fh || bgr.len() < fw * fh * 3 {
        return None;
    }
    let mut out = vec![0u8; cw * ch * 3];
    for r in 0..ch {
        let so = ((y + r) * fw + x) * 3;
        let doff = r * cw * 3;
        out[doff..doff + cw * 3].copy_from_slice(&bgr[so..so + cw * 3]);
    }
    Some(out)
}

fn bgr_to_gray(bgr: &[u8], w: usize, h: usize) -> Vec<u8> {
    let mut g = Vec::with_capacity(w * h);
    for px in bgr.chunks_exact(3).take(w * h) {
        g.push(((px[0] as u32 * 29 + px[1] as u32 * 150 + px[2] as u32 * 77 + 128) >> 8) as u8);
    }
    g
}

fn bgr_max_channel(bgr: &[u8], w: usize, h: usize) -> Vec<u8> {
    let mut m = Vec::with_capacity(w * h);
    for px in bgr.chunks_exact(3).take(w * h) {
        m.push(px[0].max(px[1]).max(px[2]));
    }
    m
}

fn gray_inverted_stretched_bgr(
    gray: &[u8],
    w: usize,
    h: usize,
    scale: usize,
    denom: i32,
    pad: usize,
) -> (Vec<u8>, usize, usize) {
    let gray_bgr: Vec<u8> = gray.iter().flat_map(|&v| [v, v, v]).collect();
    let uw = w * scale.max(1);
    let uh = h * scale.max(1);
    let up = if scale > 1 {
        resize_bgr_area(&gray_bgr, w, h, uw, uh)
    } else {
        gray_bgr
    };
    let ow = uw + pad * 2;
    let oh = uh + pad * 2;
    let mut out = vec![255u8; ow * oh * 3];
    let d = denom.max(40);
    for r in 0..uh {
        for c in 0..uw {
            let v = up[(r * uw + c) * 3] as i32;
            let inv = (255 - (v * 255 / d)).clamp(0, 255) as u8;
            let o = ((r + pad) * ow + (c + pad)) * 3;
            out[o] = inv;
            out[o + 1] = inv;
            out[o + 2] = inv;
        }
    }
    (out, ow, oh)
}

fn char_similarity_ratio(a: &str, b: &str) -> f32 {
    let ca: Vec<char> = a.chars().collect();
    let cb: Vec<char> = b.chars().collect();
    if ca.is_empty() || cb.is_empty() {
        return 0.0;
    }
    if ca == cb {
        return 1.0;
    }
    let m = ca.len();
    let n = cb.len();
    let mut dp = vec![0usize; n + 1];
    for i in 0..m {
        let mut prev = 0usize;
        for j in 0..n {
            let tmp = dp[j + 1];
            if ca[i] == cb[j] {
                dp[j + 1] = prev + 1;
            } else {
                dp[j + 1] = dp[j + 1].max(dp[j]);
            }
            prev = tmp;
        }
    }
    (2.0 * dp[n] as f32) / ((m + n) as f32)
}

fn resolve_item_name_for_scan_native(store: &NativeStore, raw_name: &str) -> Option<(String, String)> {
    let cleaned = raw_name
        .trim()
        .trim_start_matches(|c: char| {
            c.is_whitespace()
                || c.is_ascii_digit()
                || matches!(
                    c,
                    '☆' | '★' | '✦' | '✧' | '•' | '·' | '-' | '+' | '*' | '◆' | '◇' | '○' | '●' | '[' | ']' | '(' | ')' | '<' | '>'
                )
        })
        .trim_end_matches(|c: char| c.is_whitespace() || matches!(c, '+' | '-' | '☆' | '★' | '•' | '·'))
        .trim();
    if cleaned.chars().count() < 2 {
        return None;
    }
    if let Some(it) = store.match_ocr_title_to_item(cleaned) {
        if !it.id.starts_with("Tutorial_") {
            let ko = if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() };
            return Some((it.id.clone(), ko));
        }
    }

    let (ko_part, en_part, is_closed) = split_bilingual_smart_rust(cleaned);
    if is_closed {
        if let Some(ref en_s) = en_part {
            let en_k = normalize_lookup_key(en_s);
            if en_k.len() >= 2 {
                let mut hits = Vec::new();
                for it in &store.cached_items {
                    if !it.id.starts_with("Tutorial_") && normalize_lookup_key(&it.en) == en_k {
                        hits.push((
                            it.id.clone(),
                            if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() },
                            it.category == "Recipes",
                        ));
                    }
                }
                if hits.len() == 1 {
                    return Some((hits[0].0.clone(), hits[0].1.clone()));
                }
                let non_rec: Vec<_> = hits.into_iter().filter(|h| !h.2).collect();
                if non_rec.len() == 1 {
                    return Some((non_rec[0].0.clone(), non_rec[0].1.clone()));
                }
            }
        }
    }

    let fuzzy_q = compact_norm(if ko_part.is_empty() { cleaned } else { &ko_part });
    if fuzzy_q.chars().count() < 2 {
        return None;
    }
    let mut best_score = 0.0f32;
    let mut second_score = 0.0f32;
    let mut best_hit: Option<(String, String)> = None;
    for it in &store.cached_items {
        if it.id.starts_with("Tutorial_") || it.category == "Recipes" {
            continue;
        }
        let kc = compact_norm(&it.ko);
        if kc.is_empty() {
            continue;
        }
        let sc = char_similarity_ratio(&fuzzy_q, &kc);
        if sc > best_score {
            second_score = best_score;
            best_score = sc;
            best_hit = Some((
                it.id.clone(),
                if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() },
            ));
        } else if sc > second_score {
            second_score = sc;
        }
    }
    if best_score >= 0.80 && (best_score - second_score >= 0.06 || best_score >= 0.92) {
        return best_hit;
    }
    None
}

fn detect_cosmetic_or_crafting_screen(boxes: &[OcrTextBox], w: usize, h: usize) -> Option<&'static str> {
    if boxes.is_empty() {
        return None;
    }
    let joined = boxes
        .iter()
        .map(|b| b.text.as_str())
        .collect::<Vec<_>>()
        .join(" ");
    let low = joined.to_lowercase();

    let top_nav_early = boxes
        .iter()
        .filter(|b| b.y < (h as i32 * 10) / 100)
        .map(|b| b.text.as_str())
        .collect::<Vec<_>>()
        .join(" ");
    let is_char_menu_bar = ["능력", "숙련", "경험치", "abilities", "masteries", "experience"]
        .iter()
        .filter(|tok| {
            let t = tok.to_lowercase();
            top_nav_early.contains(*tok) || top_nav_early.to_lowercase().contains(&t)
        })
        .count()
        >= 2;

    let has_req_hdr =
        low.contains("required materials") || joined.contains("필요 재료") || joined.contains("필수 재료");
    let has_bench_action = ["아이템 제작", "아이템 정제", "제작하기", "정제하기", "craft item", "refine item"]
        .iter()
        .any(|tok| joined.contains(tok) || low.contains(tok));
    let has_prof_bench = !is_char_menu_bar
        && (joined.contains("기술 레벨") || low.contains("skill level"))
        && has_bench_action;
    if has_req_hdr || has_prof_bench {
        return Some("chateau_crafting");
    }

    if ["재료 추가", "외형 제작", "성장 외형", "발견 외형", "도안 발견", "도안 필요"]
        .iter()
        .any(|tok| joined.contains(tok))
    {
        return Some("cosmetic");
    }

    let top_nav = boxes
        .iter()
        .filter(|b| b.y < (h as i32 * 10) / 100)
        .map(|b| b.text.as_str())
        .collect::<Vec<_>>()
        .join(" ");
    let body_only = boxes
        .iter()
        .filter(|b| b.y >= (h as i32 * 10) / 100)
        .map(|b| b.text.as_str())
        .collect::<Vec<_>>()
        .join(" ");
    let left_hdr = boxes
        .iter()
        .filter(|b| b.x < (w as i32 * 36) / 100 && b.y < (h as i32 * 28) / 100)
        .map(|b| b.text.as_str())
        .collect::<Vec<_>>()
        .join(" ");
    let has_hide_detail = boxes.iter().any(|b| {
        b.x > (w as i32 * 62) / 100
            && b.y > (h as i32 * 88) / 100
            && (b.text.contains("상세 정보") || b.text.contains("상세정보"))
    });
    if (top_nav.contains("외형") || top_nav.contains("의형"))
        && (has_hide_detail
            || ["의상", "복장", "가방", "배낭", "무기", "소총", "권총", "근접", "휘장"]
                .iter()
                .any(|tok| left_hdr.contains(tok)))
        && !["공구 벨트", "보관 무기", "숙련 포인트", "용량"]
            .iter()
            .any(|tok| body_only.contains(tok))
    {
        return Some("cosmetic");
    }
    None
}

fn ocr_crop_scaled_lines(crop: &[u8], cw: usize, ch: usize, scale: usize, lang: &str) -> Vec<String> {
    let uw = cw * scale.max(1);
    let uh = ch * scale.max(1);
    let up = if scale > 1 {
        resize_bgr_area(crop, cw, ch, uw, uh)
    } else {
        crop.to_vec()
    };
    let pad = 12usize;
    let ow = uw + pad * 2;
    let oh = uh + pad * 2;
    let bg_b = up.first().copied().unwrap_or(24);
    let bg_g = up.get(1).copied().unwrap_or(24);
    let bg_r = up.get(2).copied().unwrap_or(24);
    let mut padded = vec![0u8; ow * oh * 3];
    for px in padded.chunks_exact_mut(3) {
        px[0] = bg_b;
        px[1] = bg_g;
        px[2] = bg_r;
    }
    for r in 0..uh {
        let so = r * uw * 3;
        let doff = ((r + pad) * ow + pad) * 3;
        padded[doff..doff + uw * 3].copy_from_slice(&up[so..so + uw * 3]);
    }
    recognize_bgr_winrt_lines(&padded, ow, oh, lang).unwrap_or_default()
}

/// Detect bottom-right white `'재료 추가'` parchment card, count dark `'◇✓'` consumed checkmarks,
/// and paint consumed rows with parchment background so remaining ingredients OCR cleanly.
fn analyze_cosmetic_parchment_card(bgr: &[u8], w: usize, h: usize) -> (bool, usize, Vec<u8>, usize, usize) {
    let cx0 = (w * 69) / 100;
    let cx1 = (w * 97) / 100;
    let cy0 = (h * 63) / 100;
    let cy1 = (h * 90) / 100;
    let cw = cx1.saturating_sub(cx0);
    let ch = cy1.saturating_sub(cy0);
    let Some(card) = crop_bgr(bgr, w, h, cx0, cy0, cw, ch) else {
        return (false, 0, Vec::new(), 0, 0);
    };
    let gray = bgr_to_gray(&card, cw, ch);
    let bright_cnt = gray.iter().filter(|&&g| g >= 165).count();
    if (bright_cnt as f32) / (gray.len().max(1) as f32) < 0.22 {
        return (false, 0, card, cw, ch);
    }

    let mut x_hits = Vec::new();
    for x in 0..cw {
        let col_b = (0..ch).filter(|&y| gray[y * cw + x] >= 165).count();
        if (col_b as f32) / (ch.max(1) as f32) >= 0.35 {
            x_hits.push(x);
        }
    }
    let mut y_hits = Vec::new();
    for y in 0..ch {
        let row_b = (0..cw).filter(|&x| gray[y * cw + x] >= 165).count();
        if (row_b as f32) / (cw.max(1) as f32) >= 0.35 {
            y_hits.push(y);
        }
    }
    if x_hits.len() < 60 || y_hits.len() < 60 {
        return (true, 0, card, cw, ch);
    }
    let px0 = *x_hits.first().unwrap_or(&0);
    let px1 = (*x_hits.last().unwrap_or(&(cw - 1)) + 1).min(cw);
    let py0 = *y_hits.first().unwrap_or(&0);
    let py1 = (*y_hits.last().unwrap_or(&(ch - 1)) + 1).min(ch);
    let pw = px1.saturating_sub(px0);
    let ph = py1.saturating_sub(py0);
    let Some(mut pbox) = crop_bgr(&card, cw, ch, px0, py0, pw, ph) else {
        return (true, 0, card, cw, ch);
    };

    let ry0 = (ph * 22) / 100;
    let ry1 = (ph * 66) / 100;
    let rx0 = (pw * 82) / 100;
    let rx1 = (pw * 95) / 100;
    let mut ys_hit = Vec::new();
    for y in ry0..ry1.min(ph) {
        let mut dark_neutral = 0usize;
        for x in rx0..rx1.min(pw) {
            let o = (y * pw + x) * 3;
            let pb = pbox[o] as i32;
            let pg = pbox[o + 1] as i32;
            let pr = pbox[o + 2] as i32;
            if pr < 115 && pg < 115 && pb < 115 && (pr - pg).abs() <= 20 {
                dark_neutral += 1;
            }
        }
        if dark_neutral >= 2 {
            ys_hit.push(y - ry0);
        }
    }

    let mut clusters_y: Vec<usize> = Vec::new();
    let mut cur_grp: Vec<usize> = Vec::new();
    for yi in ys_hit {
        if cur_grp.is_empty() || yi.saturating_sub(*cur_grp.last().unwrap_or(&yi)) <= 12 {
            cur_grp.push(yi);
        } else {
            clusters_y.push(cur_grp.iter().sum::<usize>() / cur_grp.len());
            cur_grp = vec![yi];
        }
    }
    if !cur_grp.is_empty() {
        clusters_y.push(cur_grp.iter().sum::<usize>() / cur_grp.len());
    }

    if !clusters_y.is_empty() {
        let sx = ((pw * 66) / 100).min(pw.saturating_sub(1));
        let sy = ((ph * 30) / 100).min(ph.saturating_sub(1));
        let so = (sy * pw + sx) * 3;
        let fill_bgr = [
            pbox.get(so).copied().unwrap_or(232),
            pbox.get(so + 1).copied().unwrap_or(235),
            pbox.get(so + 2).copied().unwrap_or(238),
        ];
        let half_band = ((ph * 68) / 1000).max(14);
        let mx0 = (pw * 4) / 100;
        let mx1 = ((pw * 96) / 100).min(pw);
        for &cy_rel in &clusters_y {
            let cy_abs = ry0 + cy_rel;
            let by0 = cy_abs.saturating_sub(half_band).max((ph * 19) / 100);
            let by1 = (cy_abs + half_band).min((ph * 68) / 100).min(ph);
            for y in by0..by1 {
                for x in mx0..mx1 {
                    let o = (y * pw + x) * 3;
                    pbox[o] = fill_bgr[0];
                    pbox[o + 1] = fill_bgr[1];
                    pbox[o + 2] = fill_bgr[2];
                }
            }
        }
    }
    (true, clusters_y.len(), pbox, pw, ph)
}

fn parse_cosmetic_parchment_lines(
    lines: &[String],
    store: &NativeStore,
) -> Vec<(String, Option<i64>, i64, bool)> {
    let mut clean_lines = Vec::new();
    for raw in lines {
        let t = raw.split_whitespace().collect::<Vec<_>>().join(" ");
        if t.is_empty() || t.contains("재료 추가") || t.contains("재료추가") {
            continue;
        }
        if t.contains("외형 제작") || t.contains("외형제작") {
            break;
        }
        clean_lines.push(t);
    }

    let next_qty_re = Regex::new(r"^[x×X\*乂メ✕✖]?\s*\d{1,3}\s*\+?$").ok();
    let mut merged = Vec::new();
    let mut i = 0usize;
    while i < clean_lines.len() {
        if i + 1 < clean_lines.len()
            && next_qty_re
                .as_ref()
                .is_some_and(|re| re.is_match(&clean_lines[i + 1]))
        {
            merged.push(format!("{} {}", clean_lines[i], clean_lines[i + 1]));
            i += 2;
        } else {
            merged.push(clean_lines[i].clone());
            i += 1;
        }
    }

    let mul_re = Regex::new(r"^(.*?)\s*[x×X\*乂メ✕✖]\s*(\d{1,3})\s*\+?\s*$").ok();
    let slash_re = Regex::new(r"^(.*?)\s+(\d{1,4})\s*/\s*(\d{1,4})\s*$").ok();
    let trail_re = Regex::new(r"^(.*?)\s+(\d{1,2})\s*\+?\s*$").ok();

    let mut out = Vec::new();
    let mut seen = HashSet::new();
    for line in merged {
        let (name_part, qty_opt) = if let Some(cap) = mul_re.as_ref().and_then(|re| re.captures(&line)) {
            (cap[1].to_string(), cap[2].parse::<i64>().ok())
        } else if let Some(cap) = slash_re.as_ref().and_then(|re| re.captures(&line)) {
            (cap[1].to_string(), cap[3].parse::<i64>().ok())
        } else if let Some(cap) = trail_re.as_ref().and_then(|re| re.captures(&line)) {
            (cap[1].to_string(), cap[2].parse::<i64>().ok())
        } else {
            (line, None)
        };
        if let Some((iid, _)) = resolve_item_name_for_scan_native(store, &name_part) {
            if seen.insert(iid.clone()) {
                if qty_opt == Some(0) {
                    out.push((iid, Some(1), 1, true));
                } else {
                    out.push((iid, qty_opt.filter(|&q| q >= 1), 0, false));
                }
            }
        }
    }
    out
}

fn scan_cosmetic_screen_native(
    bgr: &[u8],
    w: usize,
    h: usize,
    boxes: &[OcrTextBox],
    store: &mut NativeStore,
    persist: bool,
) -> NativeGrowthScanResult {
    let prof = store.active_profile();
    let left_text = boxes
        .iter()
        .filter(|b| b.x < (w as i32 * 30) / 100 && b.y < (h as i32 * 25) / 100)
        .map(|b| b.text.as_str())
        .collect::<Vec<_>>()
        .join(" ");
    let right_text = boxes
        .iter()
        .filter(|b| b.x > (w as i32 * 58) / 100)
        .map(|b| b.text.as_str())
        .collect::<Vec<_>>()
        .join(" ");

    let mut char_key = prof.character_key.clone();
    let lr_compact = compact_norm(&format!("{left_text} {right_text}"));
    if let Some(chars) = store.bundle.growth_seed.get("living_characters").and_then(Value::as_array) {
        for c in chars {
            let ck = c.get("character_key").and_then(Value::as_str).unwrap_or("");
            let cko = c.get("name_ko").and_then(Value::as_str).unwrap_or("");
            let cen = c.get("name_en").and_then(Value::as_str).unwrap_or("");
            if (!cko.is_empty() && lr_compact.contains(&compact_norm(cko)))
                || (!cen.is_empty() && lr_compact.contains(&compact_norm(cen)))
            {
                char_key = ck.to_string();
                break;
            }
        }
    }

    let left_low = left_text.to_lowercase();
    let slot_type = if ["가방", "배낭", "허리 가방", "무기 가방", "bag"]
        .iter()
        .any(|k| left_low.contains(k))
    {
        "bag"
    } else if ["무기", "소총", "권총", "근접", "weapon"]
        .iter()
        .any(|k| left_low.contains(k))
    {
        "weapon"
    } else if ["휘장", "문장", "emblem"].iter().any(|k| left_low.contains(k)) {
        "emblem"
    } else {
        "outfit"
    };
    if matches!(slot_type, "bag" | "weapon" | "emblem") {
        char_key = "all".into();
    }

    let tx0 = (w * 64) / 100;
    let tx1 = (w * 98) / 100;
    let ty0 = (h * 11) / 100;
    let ty1 = (h * 22) / 100;
    let title_lines = crop_bgr(bgr, w, h, tx0, ty0, tx1.saturating_sub(tx0), ty1.saturating_sub(ty0))
        .map(|tc| ocr_crop_scaled_lines(&tc, tx1 - tx0, ty1 - ty0, 2, "ko"))
        .unwrap_or_default();
    let title_joined = title_lines.join(" ");

    let (has_parchment, consumed_marks, cleaned_card, pcw, pch) =
        analyze_cosmetic_parchment_card(bgr, w, h);

    let combined_right = format!("{right_text} {title_joined}");
    let status = if combined_right.contains("성장 외형") {
        "locked_level"
    } else if combined_right.contains("발견 외형")
        || combined_right.contains("도안 필요")
        || combined_right.contains("도안필요")
    {
        "locked_drop"
    } else if has_parchment
        || right_text.contains("재료 추가")
        || right_text.contains("외형 제작")
        || combined_right.contains("도안 발견")
    {
        "discovered"
    } else {
        "crafted"
    };

    let strip_tokens = [
        "도안 발견", "도안발견", "도안 필요", "도안필요", "성장 외형", "발견 외형", "보유 중", "장착 중", "미보유",
    ];
    let mut skin_name = String::new();
    for ln in &title_lines {
        let mut cand = ln.clone();
        for st in strip_tokens {
            cand = cand.replace(st, "");
        }
        let cand = cand
            .trim_matches(|c: char| c.is_whitespace() || matches!(c, '•' | '·' | '|'))
            .to_string();
        if cand.chars().count() >= 2 && !matches!(cand.as_str(), "외형" | "의상" | "가방" | "무기" | "휘장") {
            skin_name = cand;
            break;
        }
    }
    if skin_name.is_empty() {
        for b in boxes {
            if b.x >= (w as i32 * 63) / 100 && b.y >= (h as i32 * 11) / 100 && b.y <= (h as i32 * 22) / 100 {
                let mut cand = b.text.clone();
                for st in strip_tokens {
                    cand = cand.replace(st, "");
                }
                let cand = cand.trim().to_string();
                if cand.chars().count() >= 2 {
                    skin_name = cand;
                    break;
                }
            }
        }
    }

    let mut unlock_level: Option<i64> = None;
    let mut scanned_ings: Vec<(String, Option<i64>, i64, bool)> = Vec::new();
    let source_note = match status {
        "locked_level" => {
            let lx0 = (w * 66) / 100;
            let lx1 = (w * 78) / 100;
            let ly0 = (h * 47) / 100;
            let ly1 = (h * 56) / 100;
            if let Some(lcrop) = crop_bgr(bgr, w, h, lx0, ly0, lx1 - lx0, ly1 - ly0) {
                let llines = ocr_crop_scaled_lines(&lcrop, lx1 - lx0, ly1 - ly0, 3, "ko");
                let ltxt = llines.join(" ");
                if let Ok(re) = Regex::new(r"\b(\d{1,3})\b") {
                    for cap in re.captures_iter(&ltxt) {
                        if let Ok(v) = cap[1].parse::<i64>() {
                            if (2..=300).contains(&v) {
                                unlock_level = Some(v);
                                break;
                            }
                        }
                    }
                }
            }
            if let Some(ulv) = unlock_level {
                format!("성장 외형 · Lv.{ulv} 레벨업 시 설계도 자동 해제")
            } else {
                "성장 외형 · 레벨업 시 설계도 자동 해제".into()
            }
        }
        "locked_drop" => "발견 외형 · 원정 중 발견하거나 샤토에서 구매".into(),
        "discovered" => {
            if !cleaned_card.is_empty() && pcw >= 20 && pch >= 20 {
                let clines3 = ocr_crop_scaled_lines(&cleaned_card, pcw, pch, 3, "ko");
                scanned_ings = parse_cosmetic_parchment_lines(&clines3, store);
                if scanned_ings.is_empty() && consumed_marks == 0 {
                    let clines2 = ocr_crop_scaled_lines(&cleaned_card, pcw, pch, 2, "ko");
                    scanned_ings = parse_cosmetic_parchment_lines(&clines2, store);
                }
            }
            "도안 발견 · [ 키 인게임 외형 스캔으로 재료 자동 등록".into()
        }
        _ => "제작/보유 완료 외형".into(),
    };

    let mut updates = Vec::new();
    let (saved_id, resolved_name, ing_details) = if persist && !skin_name.is_empty() {
        let res = store.persist_scanned_cosmetic(
            &skin_name,
            &char_key,
            slot_type,
            status,
            unlock_level,
            &source_note,
            &scanned_ings,
            consumed_marks,
        );
        match status {
            "crafted" => updates.push(format!("외형 '{}' 보유/완성 처리 ('스' 강조 자동 해제)", res.1)),
            "discovered" => updates.push(format!("외형 '{}' 재료 {}종 동기화", res.1, res.2.len())),
            "locked_level" => updates.push(format!("성장 외형 '{}' 저장", res.1)),
            _ => updates.push(format!("발견 외형 '{}' 상태 저장", res.1)),
        }
        res
    } else {
        (String::new(), skin_name.clone(), Vec::new())
    };

    let ui_lang = store.ui_language();
    let status_lbl = match (ui_lang.as_str(), status) {
        ("en", "discovered") => "Blueprint discovered · Collecting materials".to_string(),
        ("zh", "discovered") => "已发现图纸 · 材料收集中".to_string(),
        ("ja", "discovered") => "図案発見済 · 素材収集中".to_string(),
        (_, "discovered") => "도안 발견 · 재료 수집 중".to_string(),
        ("en", "locked_level") => unlock_level
            .map(|l| format!("Level cosmetic · Unlocks at Lv.{l}"))
            .unwrap_or_else(|| "Level cosmetic · Level-up unlock".into()),
        ("zh", "locked_level") => unlock_level
            .map(|l| format!("成长外观 · Lv.{l} 解锁"))
            .unwrap_or_else(|| "成长外观 · 升级解锁".into()),
        ("ja", "locked_level") => unlock_level
            .map(|l| format!("成長外見 · Lv.{l} 解放"))
            .unwrap_or_else(|| "成長外見 · レベル解放".into()),
        (_, "locked_level") => unlock_level
            .map(|l| format!("성장 외형 · Lv.{l} 해제"))
            .unwrap_or_else(|| "성장 외형 · 레벨업 해제".into()),
        ("en", "locked_drop") => "Drop/Shop blueprint required".to_string(),
        ("zh", "locked_drop") => "需远征/商店图纸解锁".to_string(),
        ("ja", "locked_drop") => "遠征/商店の図案が必要".to_string(),
        (_, "locked_drop") => "발견 외형 · 원정/상점 도안 필요".to_string(),
        ("en", _) => "Owned / Crafted (material border cleared)".to_string(),
        ("zh", _) => "已拥有/已完成（材料边框已解除）".to_string(),
        ("ja", _) => "保有/製作完了（素材枠ハイライト解除）".to_string(),
        (_, _) => "보유/제작 완료 ('스' 강조 해제)".to_string(),
    };
    let disp_title = if resolved_name.is_empty() {
        match ui_lang.as_str() {
            "en" => "Cosmetic Skin".to_string(),
            "zh" => "外观皮肤".to_string(),
            "ja" => "外見スキン".to_string(),
            _ => "외형 스킨".to_string(),
        }
    } else {
        resolved_name.clone()
    };
    let gstate = store.build_full_growth_json();
    let detail = json!({
        "kind": "cosmetic",
        "schema_id": saved_id,
        "title": disp_title,
        "subtitle": status_lbl,
        "character_key": char_key,
        "slot_type": slot_type,
        "status": status,
        "unlock_level": unlock_level,
        "consumed_checkmarks": consumed_marks,
        "ingredients": ing_details,
    });
    let status_msg = match ui_lang.as_str() {
        "en" => format!("[Cosmetic Scan] {} · {}", disp_title, status_lbl),
        "zh" => format!("[外观扫描] {} · {}", disp_title, status_lbl),
        "ja" => format!("[外見スキャン] {} · {}", disp_title, status_lbl),
        _ => format!("[외형 스캔] {} · {}", disp_title, status_lbl),
    };
    NativeGrowthScanResult {
        screen_kind: "cosmetic".into(),
        status_kind: if persist {
            GrowthScanStatusKind::Synced
        } else {
            GrowthScanStatusKind::PreviewOnly
        },
        detected_branch: None,
        branch_boxes: Default::default(),
        node_boxes: Default::default(),
        hovered_skill_id: None,
        remaining_points: None,
        scanned_level: None,
        scanned_xp: None,
        scanned_xp_pct: None,
        scanned_prestige: None,
        scanned_professions: Vec::new(),
        scanned_skill_ranks: Default::default(),
        updates_applied: updates,
        status_message: status_msg,
        growth_state: gstate,
        cosmetic_detail: Some(detail),
    }
}

fn scan_chateau_crafting_screen_native(
    bgr: &[u8],
    w: usize,
    h: usize,
    boxes: &[OcrTextBox],
    store: &mut NativeStore,
    persist: bool,
) -> NativeGrowthScanResult {
    let dict_profs = store.load_dictionary_aliases("profession");
    let mut prof_aliases: Vec<(String, String, Vec<String>)> = Vec::new();
    if let Some(pobj) = store
        .bundle
        .profession_and_cosmetics
        .get("professions")
        .and_then(Value::as_object)
    {
        for (pk, pv) in pobj {
            let short_ko = pv
                .get("short_ko")
                .or_else(|| pv.get("name_ko"))
                .and_then(Value::as_str)
                .unwrap_or(pk)
                .to_string();
            let mut als = Vec::new();
            for fld in ["name_ko", "short_ko", "name_en"] {
                if let Some(s) = pv.get(fld).and_then(Value::as_str) {
                    let cn = compact_norm(s.split('(').next().unwrap_or(s));
                    if cn.chars().count() >= 2 && !als.contains(&cn) {
                        als.push(cn);
                    }
                }
            }
            if let Some(d_als) = dict_profs.get(pk) {
                for da in d_als {
                    let cn = compact_norm(da.split('(').next().unwrap_or(da));
                    if cn.chars().count() >= 2 && !als.contains(&cn) {
                        als.push(cn);
                    }
                }
            }
            prof_aliases.push((pk.clone(), short_ko, als));
        }
    }
    prof_aliases.sort_by_key(|(_, _, als)| std::cmp::Reverse(als.iter().map(String::len).max().unwrap_or(0)));

    let tlx0 = (w * 4) / 100;
    let tlx1 = (w * 30) / 100;
    let tly0 = (h * 3) / 100;
    let tly1 = (h * 15) / 100;
    let mut tl_text = crop_bgr(bgr, w, h, tlx0, tly0, tlx1 - tlx0, tly1 - tly0)
        .map(|c| ocr_crop_scaled_lines(&c, tlx1 - tlx0, tly1 - tly0, 2, "ko").join(" "))
        .unwrap_or_default();
    for b in boxes {
        if b.x < (w as i32 * 30) / 100 && b.y < (h as i32 * 16) / 100 {
            tl_text.push(' ');
            tl_text.push_str(&b.text);
        }
    }
    let tl_c = compact_norm(&tl_text);
    let mut prof_key = String::new();
    let mut prof_ko = String::from("직업");
    for (pk, sko, als) in &prof_aliases {
        if als.iter().any(|a| !a.is_empty() && tl_c.contains(a)) {
            prof_key = pk.clone();
            prof_ko = sko.clone();
            break;
        }
    }

    let trx0 = (w * 62) / 100;
    let trx1 = (w * 98) / 100;
    let try0 = (h * 55) / 1000;
    let try1 = (h * 155) / 1000;
    let wm_re = Regex::new(r"(?i)[s5]\.\d+\.\d+.*|ea[- ]?\d.*|rlh.*").ok();
    let mut skill_level: Option<i64> = None;
    let mut rank_tier = "apprentice";
    if let Some(trc) = crop_bgr(bgr, w, h, trx0, try0, trx1 - trx0, try1 - try0) {
        let col_lines = ocr_crop_scaled_lines(&trc, trx1 - trx0, try1 - try0, 2, "ko");
        let mx = bgr_max_channel(&trc, trx1 - trx0, try1 - try0);
        let (inv, iuw, iuh) = gray_inverted_stretched_bgr(&mx, trx1 - trx0, try1 - try0, 2, 180, 10);
        let inv_lines = recognize_bgr_winrt_lines(&inv, iuw, iuh, "ko").unwrap_or_default();
        let mut all_tr = String::new();
        for ln in col_lines.iter().chain(inv_lines.iter()) {
            let clean = wm_re
                .as_ref()
                .map(|re| re.replace_all(ln, "").into_owned())
                .unwrap_or_else(|| ln.clone());
            all_tr.push(' ');
            all_tr.push_str(&clean);
        }
        if all_tr.contains("대가") {
            rank_tier = "mastercrafter";
        } else if all_tr.contains("장인") {
            rank_tier = "artisan";
        } else if all_tr.contains("전문가") {
            rank_tier = "expert";
        } else if all_tr.contains("숙련공") {
            rank_tier = "journeyman";
        }
        if let Ok(nre) = Regex::new(r"\b(\d{1,3})\b") {
            let nums: Vec<i64> = nre
                .captures_iter(&all_tr)
                .filter_map(|c| c[1].parse::<i64>().ok())
                .filter(|&v| (1..=375).contains(&v))
                .collect();
            for &a in &nums {
                if nums.contains(&(a + 1)) {
                    skill_level = Some(a);
                    break;
                }
            }
            if skill_level.is_none() {
                skill_level = nums.into_iter().min();
            }
        }
    }

    let mx0 = (w * 41) / 100;
    let mx1 = (w * 70) / 100;
    let my0 = (h * 21) / 100;
    let my1 = (h * 40) / 100;
    let mid_lines = crop_bgr(bgr, w, h, mx0, my0, mx1 - mx0, my1 - my0)
        .map(|c| ocr_crop_scaled_lines(&c, mx1 - mx0, my1 - my0, 2, "ko"))
        .unwrap_or_default();
    let rarity_words = [
        "일반", "고급", "희귀", "영웅", "전설", "common", "uncommon", "rare", "epic", "legendary",
    ];
    let mut recipe_name = String::new();
    let mut output_item_id = String::new();
    for ln in &mid_lines {
        let clean = ln.split_whitespace().collect::<Vec<_>>().join(" ");
        let low = clean.to_lowercase();
        if clean.chars().count() < 2 {
            continue;
        }
        if rarity_words.iter().any(|rw| low.contains(rw)) && (clean.contains('•') || clean.contains('·')) {
            continue;
        }
        if let Some((iid, ko)) = resolve_item_name_for_scan_native(store, &clean) {
            output_item_id = iid;
            recipe_name = ko;
            break;
        }
    }
    if recipe_name.is_empty() {
        for ln in &mid_lines {
            let clean = ln.split_whitespace().collect::<Vec<_>>().join(" ");
            let low = clean.to_lowercase();
            if clean.chars().count() >= 2 && !rarity_words.iter().any(|rw| low.contains(rw)) {
                recipe_name = clean;
                break;
            }
        }
    }

    let rx0 = (w * 35) / 100;
    let rx1 = (w * 95) / 100;
    let ry0 = (h * 45) / 100;
    let ry1 = (h * 86) / 100;
    let mut ingredients: Vec<(String, Option<i64>)> = Vec::new();
    if let Some(mcrop) = crop_bgr(bgr, w, h, rx0, ry0, rx1 - rx0, ry1 - ry0) {
        let uw = (rx1 - rx0) * 2;
        let uh = (ry1 - ry0) * 2;
        let mup = resize_bgr_area(&mcrop, rx1 - rx0, ry1 - ry0, uw, uh);
        let ko_boxes = recognize_bgr_winrt_boxes(&mup, uw, uh, "ko").unwrap_or_default();
        let en_boxes = recognize_bgr_winrt_boxes(&mup, uw, uh, "en-US").unwrap_or_default();
        let frac_only_re = Regex::new(r"^\d{1,4}\s*/\s*\d{1,4}$").ok();
        let slash_re = Regex::new(r"^(.*?)\s+(\d{1,4})\s*/\s*(\d{1,4})\s*$").ok();
        let mul_re = Regex::new(r"^(.*?)\s*[x×X\*乂メ✕✖]\s*(\d{1,3})\s*\+?\s*$").ok();

        let mut en_fracs = Vec::new();
        for eb in &en_boxes {
            let et = eb.text.split_whitespace().collect::<Vec<_>>().join(" ");
            if frac_only_re.as_ref().is_some_and(|re| re.is_match(&et)) {
                en_fracs.push((eb.y + eb.h / 2, et));
            }
        }
        let mut seen = HashSet::new();
        for kb in &ko_boxes {
            let mut kt = kb.text.split_whitespace().collect::<Vec<_>>().join(" ");
            if kt.is_empty()
                || kt.to_lowercase().contains("required material")
                || kt.contains("필요 재료")
                || kt.contains("아이템 제작")
                || kt.contains("아이템 정제")
            {
                continue;
            }
            let kcy = kb.y + kb.h / 2;
            if !kt.contains('/') {
                if let Some((_, frac)) = en_fracs
                    .iter()
                    .filter(|(ecy, _)| (*ecy - kcy).abs() < 26)
                    .min_by_key(|(ecy, _)| (*ecy - kcy).abs())
                {
                    kt = format!("{kt} {frac}");
                }
            }
            let (name_part, req_q) = if let Some(cap) = slash_re.as_ref().and_then(|re| re.captures(&kt)) {
                (cap[1].to_string(), cap[3].parse::<i64>().ok())
            } else if let Some(cap) = mul_re.as_ref().and_then(|re| re.captures(&kt)) {
                (cap[1].to_string(), cap[2].parse::<i64>().ok())
            } else {
                (kt, None)
            };
            if let Some((iid, _)) = resolve_item_name_for_scan_native(store, &name_part) {
                if seen.insert(iid.clone()) {
                    ingredients.push((iid, req_q.filter(|&q| q >= 1)));
                }
            }
        }
    }

    let mut updates = Vec::new();
    let (rkey, ing_details) = if persist {
        let res = store.upsert_scanned_crafting_recipe(
            &prof_key,
            skill_level,
            rank_tier,
            &recipe_name,
            &output_item_id,
            &ingredients,
        );
        if let Some(lv) = skill_level {
            if !prof_key.is_empty() {
                updates.push(format!("{prof_ko} 기술 레벨 Lv.{lv} 동기화"));
            }
        }
        if !res.0.is_empty() {
            updates.push(format!("레시피 '{}' 재료 {}종 저장", recipe_name, res.1.len()));
        }
        res
    } else {
        (String::new(), Vec::new())
    };

    let ui_lang = store.ui_language();
    let prof_disp = store
        .bundle
        .profession_and_cosmetics
        .get("professions")
        .and_then(|m| m.get(&prof_key))
        .map(|v| pa_db::NativeStore::pick_json_lang_str(v, "name", &ui_lang))
        .filter(|s| !s.is_empty())
        .unwrap_or(&prof_ko)
        .to_string();
    let lv_s = skill_level
        .map(|l| format!("Lv.{l}"))
        .unwrap_or_else(|| "Lv.?".into());
    let gstate = store.build_full_growth_json();
    let fallback_rec = match ui_lang.as_str() {
        "en" => "Recipe",
        "zh" => "配方",
        "ja" => "レシピ",
        _ => "레시피",
    };
    let craft_title = if recipe_name.is_empty() {
        match ui_lang.as_str() {
            "en" => format!("{prof_disp} Crafting"),
            "zh" => format!("{prof_disp} 制作"),
            "ja" => format!("{prof_disp} 製作"),
            _ => format!("{prof_disp} 샤토 제작"),
        }
    } else {
        recipe_name.clone()
    };
    let detail = json!({
        "kind": "chateau_crafting",
        "recipe_key": rkey,
        "title": craft_title,
        "subtitle": format!("{prof_disp} {lv_s}"),
        "profession": prof_key,
        "skill_level": skill_level,
        "ingredients": ing_details,
    });
    let craft_msg = match ui_lang.as_str() {
        "en" => format!(
            "[Crafting Scan] {prof_disp} {lv_s} · {}",
            if recipe_name.is_empty() { fallback_rec } else { &recipe_name }
        ),
        "zh" => format!(
            "[制作扫描] {prof_disp} {lv_s} · {}",
            if recipe_name.is_empty() { fallback_rec } else { &recipe_name }
        ),
        "ja" => format!(
            "[製作スキャン] {prof_disp} {lv_s} · {}",
            if recipe_name.is_empty() { fallback_rec } else { &recipe_name }
        ),
        _ => format!(
            "[샤토 제작 스캔] {prof_disp} {lv_s} · {}",
            if recipe_name.is_empty() { fallback_rec } else { &recipe_name }
        ),
    };
    NativeGrowthScanResult {
        screen_kind: "chateau_crafting".into(),
        status_kind: if persist {
            GrowthScanStatusKind::Synced
        } else {
            GrowthScanStatusKind::PreviewOnly
        },
        detected_branch: None,
        branch_boxes: Default::default(),
        node_boxes: Default::default(),
        hovered_skill_id: None,
        remaining_points: None,
        scanned_level: None,
        scanned_xp: None,
        scanned_xp_pct: None,
        scanned_prestige: None,
        scanned_professions: Vec::new(),
        scanned_skill_ranks: Default::default(),
        updates_applied: updates,
        status_message: craft_msg,
        growth_state: gstate,
        cosmetic_detail: Some(detail),
    }
}

pub fn try_scan_cosmetic_or_crafting(
    bgr: &[u8],
    w: usize,
    h: usize,
    boxes: &[OcrTextBox],
    store: &mut NativeStore,
    persist: bool,
) -> Option<NativeGrowthScanResult> {
    match detect_cosmetic_or_crafting_screen(boxes, w, h)? {
        "cosmetic" => Some(scan_cosmetic_screen_native(bgr, w, h, boxes, store, persist)),
        "chateau_crafting" => Some(scan_chateau_crafting_screen_native(bgr, w, h, boxes, store, persist)),
        _ => None,
    }
}
