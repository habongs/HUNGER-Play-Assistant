//! Quest-Shortage-First Common Recommendation, Full-Bag Swap & Post-Raid Triage Engine (Pure Rust).
//!
//! Strictly enforces the project's canonical priority hierarchy across all single-screen overlays
//! and web views:
//!   1. `Q!` (`essential` `#53F291`): Active/pinned quest with confirmed shortage (always beats price!)
//!   2. `Q?` (`quest` `#FF6068`): Active quest with unconfirmed stock/requirement (never discard!)
//!   3. `확보·제출 대기` (`quest_ready` `#94A3B8`): Active quest satisfied, protects required count
//!   4. `보호·목표` (`essential` `#53F291`): Locked or positive personal target shortage
//!   5. `고가` (`valuable` `#53B4FF`): Unit/trader price >= `high_price`
//!   6. `미래 퀘스트` (`future` `#FBBF24`): Unaccepted main quest (excluding passed predecessors via DAG)
//!   7. `외형(스킨)` (`#C084FC` `스`) / `직업 재료·제작법` (`#2DD4BF` `직`)
//!   8. `일반` (`neutral` `#C0C9D1`)

use serde::Serialize;

#[derive(Clone, Debug, Serialize)]
pub struct QuestNeedDetail {
    pub quest_id: String,
    pub title_ko: String,
    pub status: String,
    pub required_qty: i64,
    pub submitted_qty: i64,
    pub remaining_need: i64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub enum StockConfidence {
    /// Observed directly on the current live screen right now (highest trust).
    LiveRecognized,
    /// Recently synced or confirmed with zero intervening invalidation events.
    TrustedRecentSync,
    /// Older DB sync record after intervening raid, shop, quest, crafting, or session transition events.
    StaleSyncRecord,
    /// Never scanned or not observed (`None` is strictly distinct from `Some(0)`).
    Unscanned,
    /// Occupied slot exists on screen, but item identity could not be confirmed (`?` / low score / occluded).
    ItemUnidentified,
    /// Item identity confirmed, but stack digit badge could not be read reliably (`×?`).
    QuantityUncertain,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub enum EvaluationMode {
    /// Raid / Field (`Live Bag First`): prioritizes live bag + trusted safe pocket;
    /// counts stash ONLY when `stash_confidence` is `TrustedRecentSync` or `LiveRecognized`.
    RaidLiveBagFirst,
    /// Town / Stash / Web Dashboard: combines trusted stash + bag comprehensively.
    TownComprehensive,
}

#[derive(Clone, Debug)]
pub struct StockTrustContext {
    pub mode: EvaluationMode,
    pub stash_confidence: StockConfidence,
    pub bag_confidence: StockConfidence,
    pub safe_pocket_confidence: StockConfidence,
    pub last_stash_sync_at: Option<String>,
}

impl StockTrustContext {
    pub fn from_basic_input(inp: &EvalInput<'_>) -> Self {
        Self {
            mode: EvaluationMode::RaidLiveBagFirst,
            stash_confidence: if inp.stash_qty.is_some() {
                StockConfidence::TrustedRecentSync
            } else {
                StockConfidence::Unscanned
            },
            bag_confidence: if inp.bag_qty.is_some() {
                StockConfidence::LiveRecognized
            } else {
                StockConfidence::Unscanned
            },
            safe_pocket_confidence: if inp.safe_pocket_qty > 0 {
                StockConfidence::TrustedRecentSync
            } else {
                StockConfidence::Unscanned
            },
            last_stash_sync_at: None,
        }
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct LiveSafePocketObservation {
    /// Identified items in the live safe pocket: `item_id -> (observed_qty, qty_uncertain)`.
    pub totals: std::collections::HashMap<String, (i64, bool)>,
    /// True when at least one occupied slot in the live safe pocket failed icon ID or was occluded.
    pub has_unidentified_slot: bool,
}

impl LiveSafePocketObservation {
    pub fn empty_confirmed() -> Self {
        Self::default()
    }

    pub fn from_counts(counts: std::collections::HashMap<String, i64>) -> Self {
        Self {
            totals: counts
                .into_iter()
                .map(|(k, v)| (k, (v.max(0), false)))
                .collect(),
            has_unidentified_slot: false,
        }
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct ItemEvaluation {
    pub item_id: String,
    pub tier: String,
    pub badge_short: String,
    pub color_hex: String,
    pub headline: String,
    pub action_label: String,
    pub active_quest_required: i64,
    pub active_quest_missing: i64,
    pub active_quest_unknown: bool,
    pub future_quest_required: i64,
    pub future_quest_missing: i64,
    pub personal_target_missing: i64,
    pub is_valuable: bool,
    pub protected_qty: i64,
    pub safe_dispose_qty: i64,
    pub unit_price: i64,
    pub best_trader: String,
    pub stash_qty: Option<i64>,
    pub reference_stash_qty: Option<i64>,
    pub stash_confidence: StockConfidence,
    pub bag_qty: Option<i64>,
    pub bag_confidence: StockConfidence,
    pub last_stash_sync_at: Option<String>,
    pub safe_pocket_qty: i64,
    pub reference_safe_pocket_qty: Option<i64>,
    pub safe_pocket_confidence: StockConfidence,
    pub locked: bool,
    pub personal_target: Option<i64>,
    pub is_cosmetic_needed: bool,
    pub cosmetic_need_qty: i64,
    pub cosmetic_note: String,
    pub is_profession_needed: bool,
    pub profession_note: String,
    pub disposal_excluded: bool,
    pub disposal_exclude_reason: String,
    pub active_quests: Vec<QuestNeedDetail>,
    pub future_quests: Vec<String>,
}

impl ItemEvaluation {
    /// Unified automatic disposal protection policy shared across `evaluate_item`, `/api/stash/cleanup`,
    /// `/api/triage`, `/api/triage/deposit`, `/api/triage/settle`, live-bag drop, and full-bag swap:
    /// whenever `true`, automatic sell / discard / swap-victim quantity MUST be `0`.
    #[inline]
    pub fn is_auto_disposal_blocked(&self, protect_prof_mats: bool) -> bool {
        self.locked
            || self.disposal_excluded
            || self.unit_price <= 0
            || self.active_quest_unknown
            || (self.tier == "protected" && self.personal_target.unwrap_or(0) <= 0)
            || (self.is_cosmetic_needed && self.cosmetic_need_qty == 0 && self.protected_qty > 0)
            || (protect_prof_mats && self.is_profession_needed)
    }

    /// Computes automatically sellable surplus quantity inside `bag_qty` (`0` for all protected
    /// 5-group items, unverified `0`-price items, locked items, and unknown-qty quest items).
    #[inline]
    pub fn auto_sellable_bag_qty(&self, bag_qty: i64, protect_prof_mats: bool) -> i64 {
        let b = bag_qty.max(0);
        if b == 0 || self.is_auto_disposal_blocked(protect_prof_mats) {
            0
        } else {
            self.safe_dispose_qty.clamp(0, b)
        }
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct FullBagSwapVerdict {
    pub action: String, // "swap" | "stack" | "stack_partial" | "loot_free" | "keep_bag" | "drop_candidate" | "drop_pass" | "no_safe_swap"
    pub replace_item_id: Option<String>,
    pub replace_name_ko: Option<String>,
    pub replace_slot_index: Option<usize>,
    pub merge_slot_index: Option<usize>,
    pub mergeable_qty: i64,
    pub overflow_qty: i64,
    pub multi_stack_merge: bool,
    pub value_delta_uncertain: bool,
    pub net_value_delta: i64,
    pub label_ko: String,
    pub color_hex: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub enum CompactHoverTone {
    Positive,
    Warning,
    Swap,
    Muted,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct CompactHoverCardSpec {
    pub line1: String,
    pub line1_tone: CompactHoverTone,
    pub line2: Option<String>,
    pub line2_tone: CompactHoverTone,
    pub border_tone: CompactHoverTone,
}

/// Strip duplicate leading quest cadence brackets/symbols such as `"[일일] [일일] 조용한 친구"` -> `"조용한 친구"`.
pub fn strip_redundant_quest_prefixes(raw_title: &str) -> String {
    let mut s = raw_title.trim();
    loop {
        if let Some(first_ch) = s.chars().next() {
            if matches!(first_ch, '◆' | '◈' | '★' | '•') {
                let after_sym = &s[first_ch.len_utf8()..];
                let after_digits = after_sym.trim_start_matches(|c: char| c.is_ascii_digit());
                s = after_digits.trim_start();
                continue;
            }
        }
        let Some(rest) = s.strip_prefix('[') else {
            break;
        };
        let Some(close_idx) = rest.find(']') else {
            break;
        };
        let tag = rest[..close_idx].trim();
        let is_cadence_tag = matches!(
            tag.to_ascii_lowercase().as_str(),
            "일일"
                | "일간"
                | "주간"
                | "월간"
                | "반복"
                | "탐험"
                | "메인"
                | "스토리"
                | "일퀘"
                | "주퀘"
                | "일일·파밍"
                | "일간·파밍"
                | "주간·파밍"
                | "daily"
                | "weekly"
                | "monthly"
                | "story"
                | "main"
                | "d"
                | "w"
                | "d~"
                | "w~"
                | "日"
                | "周"
                | "週"
                | "日~"
                | "周~"
                | "週~"
        );
        if !is_cadence_tag {
            break;
        }
        s = rest[close_idx + 1..].trim_start();
    }
    s.to_string()
}

/// Build an ultra-compact 1~2 line action-first hover card (`v4.8.17` Minimal & Smart modes).
/// Omits redundant item names (already visible in the game's own tooltip) and prioritizes
/// immediate action + price + stock shortage/swap target across `ko`/`en`/`zh`/`ja`.
#[allow(clippy::too_many_arguments)]
pub fn format_compact_hover_card(
    ev: &ItemEvaluation,
    price_str: &str,
    live_swap: Option<&FullBagSwapVerdict>,
    bag_is_full_external: bool,
    single_line_only: bool,
    in_town_stash: bool,
    format_currency: impl Fn(i64) -> String,
    lang: &str,
) -> CompactHoverCardSpec {
    let l = crate::game_pack::normalize_ui_language(lang);
    let stash_trusted = matches!(
        ev.stash_confidence,
        StockConfidence::TrustedRecentSync | StockConfidence::LiveRecognized
    );
    let stash_v = if in_town_stash || stash_trusted {
        ev.stash_qty.unwrap_or(0).max(0)
    } else {
        0
    };
    let bag_v = ev.bag_qty.unwrap_or(0).max(0);
    let total_owned = stash_v + bag_v + ev.safe_pocket_qty.max(0);

    // 1. Full-Bag Focus Mode (external item hovered while live bag is 100% full)
    if bag_is_full_external {
        if let Some(sv) = live_swap {
            match sv.action.as_str() {
                "stack" => {
                    let gain_txt = if sv.value_delta_uncertain {
                        price_str.to_string()
                    } else {
                        format_currency(sv.net_value_delta.max(0))
                    };
                    let line1 = if sv.multi_stack_merge && sv.mergeable_qty > 0 {
                        let mq = sv.mergeable_qty;
                        match l {
                            "en" => format!("● Split-Stack +{mq} (0 slots) · +{gain_txt}"),
                            "zh" => format!("● 分摊合入 +{mq} (占0格) · +{gain_txt}"),
                            "ja" => format!("● 分割合流 +{mq} (0枠) · +{gain_txt}"),
                            _ => format!("● 복수 스택 +{mq}개 합치기 · +{gain_txt}"),
                        }
                    } else if sv.mergeable_qty > 0 {
                        let mq = sv.mergeable_qty;
                        match l {
                            "en" => format!("● Stack +{mq} (0 slots) · +{gain_txt}"),
                            "zh" => format!("● 合入已有格 +{mq} · +{gain_txt}"),
                            "ja" => format!("● 既存枠へ +{mq}合流 · +{gain_txt}"),
                            _ => format!("● 기존 스택 +{mq}개 합치기 · +{gain_txt}"),
                        }
                    } else {
                        match l {
                            "en" => format!("● Stack Merge (0 slots) · +{gain_txt}"),
                            "zh" => format!("● 可叠入已有格 (占0格) · +{gain_txt}"),
                            "ja" => format!("● 既存枠へ合流 (0枠) · +{gain_txt}"),
                            _ => format!("● 기존 스택 합치기 · +{gain_txt}"),
                        }
                    };
                    return CompactHoverCardSpec {
                        line1,
                        line1_tone: CompactHoverTone::Positive,
                        line2: None,
                        line2_tone: CompactHoverTone::Muted,
                        border_tone: CompactHoverTone::Positive,
                    };
                }
                "stack_partial" => {
                    let mq = sv.mergeable_qty.max(0);
                    let oq = sv.overflow_qty.max(0);
                    let (line1, line2) = if sv.value_delta_uncertain {
                        let l1 = match l {
                            "en" => format!("● Stack room +{mq} · {price_str}"),
                            "zh" => format!("● 已有格余量 +{mq} · {price_str}"),
                            "ja" => format!("● 既存枠空き +{mq} · {price_str}"),
                            _ => format!("● 기존 스택 여유 +{mq}개 · {price_str}"),
                        };
                        let l2 = match l {
                            "en" => "! Verify stack qty".to_string(),
                            "zh" => "! 需确认堆叠数量".to_string(),
                            "ja" => "! スタック数確認必要".to_string(),
                            _ => "! 획득 수량 확인 필요".to_string(),
                        };
                        (l1, l2)
                    } else {
                        let fit_str = format_currency(sv.net_value_delta.max(0));
                        let l1 = match l {
                            "en" => format!("● Merge +{mq} possible · +{fit_str}"),
                            "zh" => format!("● 可合入 {mq}个 · +{fit_str}"),
                            "ja" => format!("● {mq}個合流可能 · +{fit_str}"),
                            _ => format!("● {mq}개 합치기 가능 · +{fit_str}"),
                        };
                        let l2 = match l {
                            "en" => format!("! {oq} no space left"),
                            "zh" => format!("! 剩余 {oq}个空间不足"),
                            "ja" => format!("! 残り{oq}個は空き不足"),
                            _ => format!("! {oq}개 공간 부족"),
                        };
                        (l1, l2)
                    };
                    if single_line_only {
                        return CompactHoverCardSpec {
                            line1: format!("{line1} ({line2})"),
                            line1_tone: CompactHoverTone::Positive,
                            line2: None,
                            line2_tone: CompactHoverTone::Warning,
                            border_tone: CompactHoverTone::Warning,
                        };
                    }
                    return CompactHoverCardSpec {
                        line1,
                        line1_tone: CompactHoverTone::Positive,
                        line2: Some(line2),
                        line2_tone: CompactHoverTone::Warning,
                        border_tone: CompactHoverTone::Warning,
                    };
                }
                "swap" => {
                    let head = if ev.active_quest_missing > 0 {
                        let miss = ev.active_quest_missing;
                        match l {
                            "en" => format!("● Loot +{miss} needed · {price_str}"),
                            "zh" => format!("● 拾取 缺+{miss} · {price_str}"),
                            "ja" => format!("● 回収 +{miss}不足 · {price_str}"),
                            _ => format!("● 획득 +{miss} 필요 · {price_str}"),
                        }
                    } else if ev.active_quest_unknown {
                        match l {
                            "en" => format!("! Quest Item (Verify Qty) · {price_str}"),
                            "zh" => format!("! 任务物品 (需确认数量) · {price_str}"),
                            "ja" => format!("! クエスト品 (数確認) · {price_str}"),
                            _ => format!("! 퀘스트 필요 (수량 확인) · {price_str}"),
                        }
                    } else if ev.personal_target_missing > 0 {
                        let miss = ev.personal_target_missing;
                        match l {
                            "en" => format!("● Target +{miss} needed · {price_str}"),
                            "zh" => format!("● 目标 缺+{miss} · {price_str}"),
                            "ja" => format!("● 目標 +{miss}不足 · {price_str}"),
                            _ => format!("● 목표 +{miss} 필요 · {price_str}"),
                        }
                    } else {
                        match l {
                            "en" => format!("● Loot Recommended · {price_str}"),
                            "zh" => format!("● 推荐拾取 · {price_str}"),
                            "ja" => format!("● 回収推奨 · {price_str}"),
                            _ => format!("● 획득 권장 · {price_str}"),
                        }
                    };
                    let cand_raw = sv.replace_name_ko.as_deref().unwrap_or("—");
                    let cand: String = if cand_raw.chars().count() > 14 {
                        let mut t: String = cand_raw.chars().take(13).collect();
                        t.push('…');
                        t
                    } else {
                        cand_raw.to_string()
                    };
                    let swap_l = if sv.value_delta_uncertain {
                        match l {
                            "en" => format!("⇄ Swap → {cand} · Qty ?"),
                            "zh" => format!("⇄ 替换 → {cand} · 数量待确认"),
                            "ja" => format!("⇄ 入替 → {cand} · 数確認"),
                            _ => format!("⇄ 교체 → {cand} · 수량 확인"),
                        }
                    } else {
                        let delta_str = if sv.net_value_delta >= 0 {
                            format!("+{}", format_currency(sv.net_value_delta))
                        } else {
                            format!("-{}", format_currency(-sv.net_value_delta))
                        };
                        match l {
                            "en" => format!("⇄ Swap → {cand} · {delta_str}"),
                            "zh" => format!("⇄ 替换 → {cand} · {delta_str}"),
                            "ja" => format!("⇄ 入替 → {cand} · {delta_str}"),
                            _ => format!("⇄ 교체 → {cand} · {delta_str}"),
                        }
                    };
                    if single_line_only {
                        return CompactHoverCardSpec {
                            line1: format!("{head}  {swap_l}"),
                            line1_tone: CompactHoverTone::Positive,
                            line2: None,
                            line2_tone: CompactHoverTone::Swap,
                            border_tone: CompactHoverTone::Swap,
                        };
                    }
                    return CompactHoverCardSpec {
                        line1: head,
                        line1_tone: CompactHoverTone::Positive,
                        line2: Some(swap_l),
                        line2_tone: CompactHoverTone::Swap,
                        border_tone: CompactHoverTone::Swap,
                    };
                }
                "no_safe_swap" => {
                    let head = if ev.active_quest_missing > 0 {
                        let miss = ev.active_quest_missing;
                        match l {
                            "en" => format!("● Loot +{miss} needed · {price_str}"),
                            "zh" => format!("● 拾取 缺+{miss} · {price_str}"),
                            "ja" => format!("● 回収 +{miss}不足 · {price_str}"),
                            _ => format!("● 획득 +{miss} 필요 · {price_str}"),
                        }
                    } else {
                        match l {
                            "en" => format!("! Bag Full · {price_str}"),
                            "zh" => format!("! 背包已满 · {price_str}"),
                            "ja" => format!("! バッグ満杯 · {price_str}"),
                            _ => format!("! 가방 포화 · {price_str}"),
                        }
                    };
                    let hold_l = if sv.value_delta_uncertain {
                        match l {
                            "en" => "! Hold · Verify stack quantity".to_string(),
                            "zh" => "! 暂缓 · 需确认堆叠数量".to_string(),
                            "ja" => "! 保留 · 数量確認が必要".to_string(),
                            _ => "! 교체 보류 · 수량 확인 필요".to_string(),
                        }
                    } else {
                        match l {
                            "en" => "! Hold · No swappable bag slot".to_string(),
                            "zh" => "! 保留 · 背包无可替换物品".to_string(),
                            "ja" => "! 保留 · 入替可能な枠なし".to_string(),
                            _ => "! 보류 · 교체 가능한 아이템 없음".to_string(),
                        }
                    };
                    if single_line_only {
                        return CompactHoverCardSpec {
                            line1: format!("{hold_l} · {price_str}"),
                            line1_tone: CompactHoverTone::Warning,
                            line2: None,
                            line2_tone: CompactHoverTone::Warning,
                            border_tone: CompactHoverTone::Warning,
                        };
                    }
                    return CompactHoverCardSpec {
                        line1: head,
                        line1_tone: if ev.active_quest_missing > 0 {
                            CompactHoverTone::Positive
                        } else {
                            CompactHoverTone::Warning
                        },
                        line2: Some(hold_l),
                        line2_tone: CompactHoverTone::Warning,
                        border_tone: CompactHoverTone::Warning,
                    };
                }
                "drop_pass" => {
                    let pass_l = match l {
                        "en" => format!("— Skip · Current bag items better ({price_str})"),
                        "zh" => format!("— 跳过 · 当前背包物品更优 ({price_str})"),
                        "ja" => format!("— スルー · 現在のバッグ品が有利 ({price_str})"),
                        _ => format!("— 패스 · 현재 가방 아이템이 더 유리함 ({price_str})"),
                    };
                    return CompactHoverCardSpec {
                        line1: pass_l,
                        line1_tone: CompactHoverTone::Muted,
                        line2: None,
                        line2_tone: CompactHoverTone::Muted,
                        border_tone: CompactHoverTone::Muted,
                    };
                }
                _ => {}
            }
        }
    }

    // 2. Standard Compact Decision Formatting:
    //    Confirmed shortage (`active_quest_missing > 0`) ALWAYS takes priority over `active_quest_unknown` (`[P0-2]`),
    //    while unknown quest requirement qty (`active_quest_unknown`) preserves quest importance & blocks disposal!
    if ev.active_quest_missing > 0 {
        let miss = ev.active_quest_missing;
        let req = ev.active_quest_required.max(total_owned + miss);
        let line1 = match l {
            "en" => format!("● Loot +{miss} · Owned {total_owned}/{req} · {price_str}"),
            "zh" => format!("● 拾取 +{miss} · 持有 {total_owned}/{req} · {price_str}"),
            "ja" => format!("● 回収 +{miss} · 保有 {total_owned}/{req} · {price_str}"),
            _ => format!("● 획득 +{miss} 필요 · 보유 {total_owned}/{req} · {price_str}"),
        };
        return CompactHoverCardSpec {
            line1,
            line1_tone: CompactHoverTone::Positive,
            line2: None,
            line2_tone: CompactHoverTone::Muted,
            border_tone: CompactHoverTone::Positive,
        };
    }

    if ev.active_quest_unknown {
        let line1 = match l {
            "en" => format!("! Verify Qty · Hold disposal · {price_str}"),
            "zh" => format!("! 数量待确认 · 暂勿处理 · {price_str}"),
            "ja" => format!("! 数量確認必要 · 処分保留 · {price_str}"),
            _ => format!("! 수량 확인 필요 · 처분 보류 · {price_str}"),
        };
        return CompactHoverCardSpec {
            line1,
            line1_tone: CompactHoverTone::Warning,
            line2: None,
            line2_tone: CompactHoverTone::Muted,
            border_tone: CompactHoverTone::Warning,
        };
    }

    if ev.tier == "quest_ready" && ev.active_quest_required > 0 {
        let req = ev.active_quest_required;
        let line1 = match l {
            "en" => format!("✓ Ready {total_owned}/{req} · {price_str}"),
            "zh" => format!("✓ 已集齐 {total_owned}/{req} · {price_str}"),
            "ja" => format!("✓ 確保完了 {total_owned}/{req} · {price_str}"),
            _ => format!("✓ 확보 완료 {total_owned}/{req} · {price_str}"),
        };
        return CompactHoverCardSpec {
            line1,
            line1_tone: CompactHoverTone::Muted,
            line2: None,
            line2_tone: CompactHoverTone::Muted,
            border_tone: CompactHoverTone::Muted,
        };
    }

    if ev.locked || ev.tier == "protected" {
        let pt = ev.personal_target.unwrap_or(0);
        let p_miss = ev.personal_target_missing.max((pt - total_owned).max(0));
        if p_miss > 0 {
            let line1 = match l {
                "en" => format!("● Target +{p_miss} · Owned {total_owned}/{pt} · {price_str}"),
                "zh" => format!("● 目标 +{p_miss} · 持有 {total_owned}/{pt} · {price_str}"),
                "ja" => format!("● 目標 +{p_miss} · 保有 {total_owned}/{pt} · {price_str}"),
                _ => format!("● 목표 +{p_miss} 필요 · 보유 {total_owned}/{pt} · {price_str}"),
            };
            return CompactHoverCardSpec {
                line1,
                line1_tone: CompactHoverTone::Positive,
                line2: None,
                line2_tone: CompactHoverTone::Muted,
                border_tone: CompactHoverTone::Positive,
            };
        }
        if pt > 0 && !ev.locked && ev.safe_dispose_qty > 0 {
            let surp = ev.safe_dispose_qty;
            let line1 = match l {
                "en" => format!("✓ Target {pt} kept (+{surp} surplus) · {price_str}"),
                "zh" => format!("✓ 目标保{pt}个 (余+{surp}可处理) · {price_str}"),
                "ja" => format!("✓ 目標{pt}個保護 (余剰+{surp}) · {price_str}"),
                _ => format!("✓ 목표 {pt}개 보호 (잉여 +{surp}) · {price_str}"),
            };
            return CompactHoverCardSpec {
                line1,
                line1_tone: CompactHoverTone::Muted,
                line2: None,
                line2_tone: CompactHoverTone::Muted,
                border_tone: CompactHoverTone::Muted,
            };
        }
        if pt > 0 && !ev.locked {
            let line1 = match l {
                "en" => format!("✓ Target Ready {total_owned}/{pt} · {price_str}"),
                "zh" => format!("✓ 目标已达成 {total_owned}/{pt} · {price_str}"),
                "ja" => format!("✓ 目標達成 {total_owned}/{pt} · {price_str}"),
                _ => format!("✓ 목표 확보 {total_owned}/{pt} · {price_str}"),
            };
            return CompactHoverCardSpec {
                line1,
                line1_tone: CompactHoverTone::Muted,
                line2: None,
                line2_tone: CompactHoverTone::Muted,
                border_tone: CompactHoverTone::Muted,
            };
        }
        let line1 = match l {
            "en" => format!("🔒 Protected · Owned {total_owned} · {price_str}"),
            "zh" => format!("🔒 已锁定保护 · 持有 {total_owned} · {price_str}"),
            "ja" => format!("🔒 保護中 · 保有 {total_owned} · {price_str}"),
            _ => format!("🔒 보호 대상 · 보유 {total_owned} · {price_str}"),
        };
        return CompactHoverCardSpec {
            line1,
            line1_tone: CompactHoverTone::Warning,
            line2: None,
            line2_tone: CompactHoverTone::Muted,
            border_tone: CompactHoverTone::Warning,
        };
    }

    if ev.future_quest_missing > 0 {
        let fm = ev.future_quest_missing;
        let line1 = match l {
            "en" => format!("◇ Future +{fm} needed · {price_str}"),
            "zh" => format!("◇ 后续需 {fm}个 · {price_str}"),
            "ja" => format!("◇ 今後 +{fm}必要 · {price_str}"),
            _ => format!("◇ 추후 필요 {fm}개 · {price_str}"),
        };
        return CompactHoverCardSpec {
            line1,
            line1_tone: CompactHoverTone::Warning,
            line2: None,
            line2_tone: CompactHoverTone::Muted,
            border_tone: CompactHoverTone::Warning,
        };
    }

    if ev.is_cosmetic_needed {
        let cm = ev.cosmetic_need_qty.max(0);
        let line1 = if cm > 0 {
            match l {
                "en" => format!("◇ Skin +{cm} · {price_str}"),
                "zh" => format!("◇ 外观材料 +{cm} · {price_str}"),
                "ja" => format!("◇ 外見素材 +{cm} · {price_str}"),
                _ => format!("◇ 외형 재료 +{cm} · {price_str}"),
            }
        } else {
            match l {
                "en" => format!("◇ Skin Blueprint · {price_str}"),
                "zh" => format!("◇ 外观图纸 · {price_str}"),
                "ja" => format!("◇ 外見図面 · {price_str}"),
                _ => format!("◇ 외형 도안/재료 · {price_str}"),
            }
        };
        return CompactHoverCardSpec {
            line1,
            line1_tone: CompactHoverTone::Warning,
            line2: None,
            line2_tone: CompactHoverTone::Muted,
            border_tone: CompactHoverTone::Warning,
        };
    }

    if ev.is_profession_needed {
        let stock_sfx = match ev.stash_qty {
            Some(s) => match l {
                "en" => format!(" · Stash {s}"),
                "zh" => format!(" · 仓库 {s}"),
                "ja" => format!(" · 倉庫 {s}"),
                _ => format!(" · 창고 {s}"),
            },
            None => String::new(),
        };
        let line1 = match l {
            "en" => format!("◇ Prof Material · {price_str}{stock_sfx}"),
            "zh" => format!("◇ 职业材料 · {price_str}{stock_sfx}"),
            "ja" => format!("◇ 職業素材 · {price_str}{stock_sfx}"),
            _ => format!("◇ 직업 재료 · {price_str}{stock_sfx}"),
        };
        return CompactHoverCardSpec {
            line1,
            line1_tone: CompactHoverTone::Warning,
            line2: None,
            line2_tone: CompactHoverTone::Muted,
            border_tone: CompactHoverTone::Warning,
        };
    }

    // Valuable or Neutral item: concise 1-line price + stock summary
    let stock_part = match (ev.stash_qty, ev.bag_qty) {
        (Some(s), Some(b)) => match l {
            "en" => format!(" · Stash {s} · Bag {b}"),
            "zh" => format!(" · 仓库 {s} · 背包 {b}"),
            "ja" => format!(" · 倉庫 {s} · バッグ {b}"),
            _ => format!(" · 창고 {s} · 가방 {b}"),
        },
        (Some(s), None) => match l {
            "en" => format!(" · Stash {s}"),
            "zh" => format!(" · 仓库 {s}"),
            "ja" => format!(" · 倉庫 {s}"),
            _ => format!(" · 창고 {s}"),
        },
        (None, Some(b)) if b > 0 => match l {
            "en" => format!(" · Bag {b}"),
            "zh" => format!(" · 背包 {b}"),
            "ja" => format!(" · バッグ {b}"),
            _ => format!(" · 가방 {b}"),
        },
        _ => String::new(),
    };
    let trader_sfx = if in_town_stash && !ev.best_trader.is_empty() {
        format!("({})", ev.best_trader)
    } else {
        String::new()
    };
    if ev.tier == "valuable" {
        let line1 = match l {
            "en" => format!("◆ High Value {price_str}{trader_sfx}{stock_part}"),
            "zh" => format!("◆ 高价 {price_str}{trader_sfx}{stock_part}"),
            "ja" => format!("◆ 高額 {price_str}{trader_sfx}{stock_part}"),
            _ => format!("◆ 고가 {price_str}{trader_sfx}{stock_part}"),
        };
        return CompactHoverCardSpec {
            line1,
            line1_tone: CompactHoverTone::Warning,
            line2: None,
            line2_tone: CompactHoverTone::Muted,
            border_tone: CompactHoverTone::Warning,
        };
    }

    CompactHoverCardSpec {
        line1: format!("{price_str}{trader_sfx}{stock_part}"),
        line1_tone: CompactHoverTone::Muted,
        line2: None,
        line2_tone: CompactHoverTone::Muted,
        border_tone: CompactHoverTone::Muted,
    }
}

#[derive(Default)]
pub struct EvalInput<'a> {
    pub item_id: &'a str,
    pub name_ko: &'a str,
    pub category: &'a str,
    pub base_price: i64,
    pub best_trader_price: Option<(String, i64)>,
    pub stash_qty: Option<i64>,
    pub bag_qty: Option<i64>,
    pub safe_pocket_qty: i64,
    pub locked: bool,
    pub personal_target: Option<i64>,
    pub recipe_known: bool,
    pub active_quests: Vec<QuestNeedDetail>,
    pub active_unknown: bool,
    pub future_quests: Vec<(String, i64)>,
    pub cosmetic_need_qty: i64,
    pub cosmetic_blueprint: bool,
    pub cosmetic_note: String,
    pub profession_need: bool,
    pub profession_note: String,
    pub protect_prof_mats: bool,
    pub high_price: i64,
    pub disposal_excluded: bool,
    pub disposal_exclude_reason: String,
}

pub fn evaluate_item(inp: EvalInput<'_>) -> ItemEvaluation {
    let trust = StockTrustContext::from_basic_input(&inp);
    evaluate_item_with_trust(inp, trust)
}

pub fn evaluate_item_with_trust(inp: EvalInput<'_>, trust: StockTrustContext) -> ItemEvaluation {
    let (best_trader, eff_price) = match inp.best_trader_price {
        Some((tr, p)) if p > inp.base_price => (tr, p),
        _ => (String::new(), inp.base_price.max(0)),
    };

    let stash_trusted = matches!(
        trust.stash_confidence,
        StockConfidence::TrustedRecentSync | StockConfidence::LiveRecognized
    );
    let counted_stash = match trust.mode {
        EvaluationMode::RaidLiveBagFirst => {
            if stash_trusted {
                inp.stash_qty.unwrap_or(0).max(0)
            } else {
                0
            }
        }
        EvaluationMode::TownComprehensive => inp.stash_qty.unwrap_or(0).max(0),
    };
    let effective_stash_opt = match trust.mode {
        EvaluationMode::RaidLiveBagFirst if !stash_trusted => None,
        _ => inp.stash_qty,
    };
    let bag = inp.bag_qty.unwrap_or(0).max(0);
    let safe_trusted = matches!(
        trust.safe_pocket_confidence,
        StockConfidence::TrustedRecentSync | StockConfidence::LiveRecognized
    );
    let safe_p = match trust.mode {
        EvaluationMode::RaidLiveBagFirst => {
            if safe_trusted {
                inp.safe_pocket_qty.max(0)
            } else {
                0
            }
        }
        EvaluationMode::TownComprehensive => {
            if matches!(
                trust.safe_pocket_confidence,
                StockConfidence::QuantityUncertain
                    | StockConfidence::ItemUnidentified
                    | StockConfidence::Unscanned
            ) {
                0
            } else {
                inp.safe_pocket_qty.max(0)
            }
        }
    };
    let reference_safe_pocket_qty = match trust.safe_pocket_confidence {
        StockConfidence::Unscanned | StockConfidence::ItemUnidentified => None,
        _ => Some(inp.safe_pocket_qty.max(0)),
    };
    let total_owned = counted_stash + bag + safe_p;

    let active_req: i64 = inp.active_quests.iter().map(|q| q.remaining_need.max(0)).sum();
    // `[P0-2]` Separate quest-requirement-quantity uncertainty (`inp.active_unknown`) from unscanned/stale stash!
    // - Unscanned or stale stash NEVER suppresses `active_missing` or degrades `Q!` into `Q?`.
    // - When the quest's required count itself is uncertain (`inp.active_unknown == true`), do NOT print a fake exact
    //   deficit (`active_missing = 0`), preserve quest importance (`quest_uncertain`), and block disposal (`[P0-2.4]`).
    let quest_req_unknown = !inp.active_quests.is_empty() && inp.active_unknown;
    let active_missing = if !quest_req_unknown && active_req > 0 {
        (active_req - total_owned).max(0)
    } else {
        0
    };

    let future_req: i64 = inp.future_quests.iter().map(|(_, q)| (*q).max(0)).sum();
    let remaining_after_active = (total_owned - active_req).max(0);
    let future_missing = if future_req > 0 {
        (future_req - remaining_after_active).max(0)
    } else {
        0
    };

    let personal_req = inp.personal_target.unwrap_or(0).max(0);
    let personal_missing = if personal_req > 0 {
        (personal_req - total_owned).max(0)
    } else {
        0
    };

    let is_unlearned_special = (inp.cosmetic_blueprint || inp.profession_need)
        && inp.category.eq_ignore_ascii_case("Recipes")
        && !inp.recipe_known;
    // Deduct sequentially (active quest -> future quest -> cosmetic skin) so the same stash units
    // are NEVER double-counted across both a future quest and a cosmetic skin requirement!
    let remaining_after_future = (remaining_after_active - future_req).max(0);
    let cosmetic_rem = if inp.cosmetic_need_qty > 0 {
        (inp.cosmetic_need_qty - remaining_after_future).max(0)
    } else {
        0
    };
    let is_cosmetic = cosmetic_rem > 0 || (inp.cosmetic_blueprint && !inp.recipe_known);
    let is_prof = inp.profession_need && !(inp.category.eq_ignore_ascii_case("Recipes") && inp.recipe_known);

    let protected_qty = if inp.locked
        || quest_req_unknown
        || is_unlearned_special
        || (inp.protect_prof_mats && is_prof)
    {
        total_owned.max(1)
    } else {
        active_req.max(personal_req) + future_req + inp.cosmetic_need_qty.max(0)
    };
    // Never induce disposal using unverified/stale stash or uncertain stack quantities (`[P0-1]`, `[P0-2]`),
    // while still recognizing confirmed live-bag surplus (`T08`) even when stash has never been scanned!
    let verified_safe_for_dispose = if safe_trusted {
        inp.safe_pocket_qty.max(0)
    } else {
        0
    };
    let verified_owned_for_dispose = (if stash_trusted {
        inp.stash_qty.unwrap_or(0).max(0)
    } else {
        0
    }) + (if matches!(
        trust.bag_confidence,
        StockConfidence::QuantityUncertain | StockConfidence::ItemUnidentified
    ) {
        0
    } else {
        bag
    }) + verified_safe_for_dispose;
    let safe_dispose_qty = if inp.locked
        || inp.disposal_excluded
        || eff_price <= 0
        || quest_req_unknown
        || is_unlearned_special
        || (inp.protect_prof_mats && is_prof)
    {
        0
    } else {
        (verified_owned_for_dispose - protected_qty).max(0)
    };
    let is_valuable = eff_price >= inp.high_price.max(1);

    let (tier, badge_short, color_hex, headline, action_label) = if active_missing > 0 {
        (
            "quest_essential",
            "Q!",
            "#53F291",
            format!("{} · 필수 획득 (+{}개 부족)", inp.name_ko, active_missing),
            format!("반드시 획득 ({}개 더 필요)", active_missing),
        )
    } else if !inp.active_quests.is_empty() && quest_req_unknown {
        (
            "quest_uncertain",
            "Q?",
            "#FF6068",
            format!("{} · 수량 확인 필요", inp.name_ko),
            "요구량/재고 확인 전 처분 금지".to_string(),
        )
    } else if !inp.active_quests.is_empty() && active_req > 0 {
        let bag_note = if bag + safe_p > 0 && counted_stash < active_req {
            " (반출 후 충족)"
        } else {
            ""
        };
        (
            "quest_ready",
            "제출",
            "#94A3B8",
            format!("{} · 확보·제출 대기{}", inp.name_ko, bag_note),
            "필요분 보호 · 의뢰 제출 대기".to_string(),
        )
    } else if personal_missing > 0 {
        let reason = if inp.locked {
            format!("개인 잠금 · 개인 목표 +{}개 부족", personal_missing)
        } else {
            format!("개인 목표 +{}개 부족", personal_missing)
        };
        (
            "protected",
            "보",
            "#53F291",
            format!("{} · {}", inp.name_ko, reason),
            format!("목표 부족분 획득 (+{}개 더 필요) · 보유분 보호", personal_missing),
        )
    } else if inp.locked {
        (
            "protected",
            "보",
            "#53F291",
            format!("{} · 개인 잠금 보호", inp.name_ko),
            "보유분 보호 (매각·폐기·교체 제외)".to_string(),
        )
    } else if personal_req > 0 && safe_dispose_qty == 0 {
        (
            "protected",
            "보",
            "#53F291",
            format!("{} · 개인 목표 충족 ({}개 보호)", inp.name_ko, personal_req),
            "목표 수량 보호 · 매각/폐기 제외".to_string(),
        )
    } else if future_missing > 0 {
        (
            "future_quest",
            "미",
            "#FBBF24",
            format!("{} · 미래 퀘스트 (+{}개 예정)", inp.name_ko, future_missing),
            "여유 시 미리 비축 권장".to_string(),
        )
    } else if is_valuable {
        (
            "valuable",
            "₩",
            "#53B4FF",
            format!("{} · 고가 전리품", inp.name_ko),
            "획득 추천 (상인 매각 고수익)".to_string(),
        )
    } else if is_cosmetic {
        let act = if cosmetic_rem > 0 && !inp.cosmetic_note.is_empty() {
            format!("{} (+{}개 부족)", inp.cosmetic_note, cosmetic_rem)
        } else if !inp.cosmetic_note.is_empty() {
            inp.cosmetic_note.clone()
        } else if cosmetic_rem > 0 {
            format!("외형 해금 재료 (+{}개 부족)", cosmetic_rem)
        } else {
            "외형 해금 재료·도안 보관".to_string()
        };
        (
            "cosmetic",
            "스",
            "#C084FC",
            if cosmetic_rem > 0 {
                format!("{} · 외형 재료 (+{}개 부족)", inp.name_ko, cosmetic_rem)
            } else {
                format!("{} · 외형(스킨)", inp.name_ko)
            },
            act,
        )
    } else if is_prof {
        let act = if !inp.profession_note.is_empty() {
            inp.profession_note.clone()
        } else {
            "선택 직업 제작 재료·도안".to_string()
        };
        (
            "profession",
            "직",
            "#2DD4BF",
            format!("{} · 직업 활용", inp.name_ko),
            act,
        )
    } else if personal_req > 0 && safe_dispose_qty > 0 {
        (
            "protected",
            "보",
            "#94A3B8",
            format!(
                "{} · 개인 목표 {}개 보호 (잉여 +{}개)",
                inp.name_ko, personal_req, safe_dispose_qty
            ),
            format!(
                "목표 {}개 보호 유지 · 초과 {}개만 처분 허용",
                personal_req, safe_dispose_qty
            ),
        )
    } else if inp.disposal_excluded {
        let act = if !inp.disposal_exclude_reason.trim().is_empty() {
            format!("{} · 판매·교체 제외", inp.disposal_exclude_reason.trim())
        } else {
            "자동 보호 · 판매·교체 제외".to_string()
        };
        (
            "neutral",
            "",
            "#C0C9D1",
            format!("{} · 자동 보호", inp.name_ko),
            act,
        )
    } else if eff_price <= 0 {
        (
            "neutral",
            "",
            "#C0C9D1",
            format!("{} · 시세 미확인", inp.name_ko),
            "기준가 미확인 · 자동 처분 보류".to_string(),
        )
    } else {
        (
            "neutral",
            "",
            "#C0C9D1",
            format!("{} · 일반", inp.name_ko),
            "가방 여유 시 획득 / 교체 가능".to_string(),
        )
    };

    ItemEvaluation {
        item_id: inp.item_id.to_string(),
        tier: tier.to_string(),
        badge_short: badge_short.to_string(),
        color_hex: color_hex.to_string(),
        headline,
        action_label,
        active_quest_required: active_req,
        active_quest_missing: active_missing,
        active_quest_unknown: quest_req_unknown,
        future_quest_required: future_req,
        future_quest_missing: future_missing,
        personal_target_missing: personal_missing,
        is_valuable,
        protected_qty,
        safe_dispose_qty,
        unit_price: eff_price,
        best_trader,
        stash_qty: effective_stash_opt,
        reference_stash_qty: inp.stash_qty,
        stash_confidence: trust.stash_confidence,
        bag_qty: inp.bag_qty,
        bag_confidence: trust.bag_confidence,
        last_stash_sync_at: trust.last_stash_sync_at,
        safe_pocket_qty: safe_p,
        reference_safe_pocket_qty,
        safe_pocket_confidence: trust.safe_pocket_confidence,
        locked: inp.locked,
        personal_target: inp.personal_target,
        is_cosmetic_needed: is_cosmetic,
        cosmetic_need_qty: cosmetic_rem,
        cosmetic_note: inp.cosmetic_note,
        is_profession_needed: is_prof,
        profession_note: inp.profession_note,
        disposal_excluded: inp.disposal_excluded,
        disposal_exclude_reason: inp.disposal_exclude_reason,
        active_quests: inp.active_quests,
        future_quests: inp.future_quests.into_iter().map(|(t, _)| t).collect(),
    }
}

/// Acquisition priority rank for a NEW external item (or residual value tier of an already-disposable surplus slot).
/// `[P1]` Strictly separates protection of owned items (`locked` / satisfied `personal_target`) from new acquisition priority:
/// - `personal_target` boosts acquisition (`80`) ONLY while unmet (`personal_target_missing > 0`).
/// - `locked` protects owned copies from disposal, NEVER forcing unconditional acquisition of new external copies.
fn priority_rank_for_swap(ev: &ItemEvaluation) -> i32 {
    if ev.active_quest_missing > 0 {
        100
    } else if ev.active_quest_unknown {
        92
    } else if ev.personal_target_missing > 0 {
        80
    } else if ev.future_quest_missing > 0 {
        70
    } else if ev.is_cosmetic_needed {
        65
    } else if ev.is_profession_needed {
        58
    } else if ev.is_valuable || ev.tier == "valuable" {
        48
    } else {
        10
    }
}

pub fn localize_tier_badge(tier: &str, lang: &str) -> &'static str {
    let l = crate::game_pack::normalize_ui_language(lang);
    match tier {
        "quest_essential" => "Q!",
        "quest_uncertain" => "Q?",
        "quest_ready" => match l {
            "en" => "OK",
            "zh" => "交",
            "ja" => "済",
            _ => "제출",
        },
        "protected" => match l {
            "en" => "LK",
            "zh" => "保",
            "ja" => "保",
            _ => "보",
        },
        "future_quest" => match l {
            "en" => "F",
            "zh" => "后",
            "ja" => "後",
            _ => "미",
        },
        "valuable" => match l {
            "en" => "$",
            "zh" => "¥",
            "ja" => "¥",
            _ => "₩",
        },
        "cosmetic" => match l {
            "en" => "S",
            "zh" => "皮",
            "ja" => "外",
            _ => "스",
        },
        "profession" => match l {
            "en" => "P",
            "zh" => "职",
            "ja" => "職",
            _ => "직",
        },
        _ => "",
    }
}

fn extract_quest_label_for_lang(raw_title: &str, lang: &str) -> String {
    let last = raw_title.split(" · ").last().unwrap_or(raw_title).trim();
    if lang == "ko" {
        return last.to_string();
    }
    if let (Some(open), Some(close)) = (last.rfind('('), last.rfind(')')) {
        if close > open + 1 {
            let inner = last[open + 1..close].trim();
            if inner.is_ascii() && inner.chars().any(|c| c.is_ascii_alphabetic()) {
                return inner.to_string();
            }
        }
    }
    last.to_string()
}

/// Produce localized `(badge_short, headline, detail_line)` for the in-game hover card & mirror board.
/// For `"ko"`, preserves the exact canonical Korean wording; for `"en"`/`"zh"`/`"ja"`, uses `display_name`
/// (typically canonical English item name) plus localized badges and guidance.
pub fn localize_hover_verdict(
    ev: &ItemEvaluation,
    display_name: &str,
    lang: &str,
) -> (String, String, String) {
    let l = crate::game_pack::normalize_ui_language(lang);
    let badge = localize_tier_badge(&ev.tier, l).to_string();
    if l == "ko" {
        let mut detail = ev.action_label.clone();
        if let Some(aq) = ev.active_quests.first() {
            let qt = extract_quest_label_for_lang(&aq.title_ko, "ko");
            detail = format!("의뢰 '{qt}' · {}", ev.action_label);
        } else if !ev.profession_note.is_empty() && ev.is_profession_needed {
            detail = format!("직업: {}", ev.profession_note);
        } else if !ev.cosmetic_note.is_empty() && ev.is_cosmetic_needed {
            detail = format!("스킨: {}", ev.cosmetic_note);
        } else if let Some(fq) = ev.future_quests.first() {
            let ft = extract_quest_label_for_lang(fq, "ko");
            detail = format!("미래 의뢰 '{ft}' (+{}개 예정)", ev.future_quest_missing);
        }
        return (badge, ev.headline.clone(), detail);
    }

    let name = if display_name.trim().is_empty() {
        ev.item_id.as_str()
    } else {
        display_name.trim()
    };

    let headline = match ev.tier.as_str() {
        "quest_uncertain" => match l {
            "en" => format!("{name} · Check Qty"),
            "zh" => format!("{name} · 需核对数量"),
            "ja" => format!("{name} · 数量要確認"),
            _ => ev.headline.clone(),
        },
        "quest_essential" => match l {
            "en" => format!("{name} · Must Keep (+{})", ev.active_quest_missing),
            "zh" => format!("{name} · 任务急需 (+{})", ev.active_quest_missing),
            "ja" => format!("{name} · 必須回収 (+{})", ev.active_quest_missing),
            _ => ev.headline.clone(),
        },
        "quest_ready" => match l {
            "en" => format!("{name} · Ready to Turn In"),
            "zh" => format!("{name} · 已备齐待交"),
            "ja" => format!("{name} · 納品準備完了"),
            _ => ev.headline.clone(),
        },
        "protected" => {
            if ev.personal_target_missing > 0 {
                let pm = ev.personal_target_missing;
                match l {
                    "en" => format!("{name} · Target +{pm} Needed"),
                    "zh" => format!("{name} · 目标还缺 +{pm}"),
                    "ja" => format!("{name} · 目標 +{pm}不足"),
                    _ => ev.headline.clone(),
                }
            } else if !ev.locked && ev.personal_target.unwrap_or(0) > 0 && ev.safe_dispose_qty > 0 {
                let pt = ev.personal_target.unwrap_or(0);
                let surp = ev.safe_dispose_qty;
                match l {
                    "en" => format!("{name} · Target {pt} Protected (+{surp} surplus)"),
                    "zh" => format!("{name} · 目标保护{pt}个 (余+{surp})"),
                    "ja" => format!("{name} · 目標{pt}個保護 (余剰+{surp})"),
                    _ => ev.headline.clone(),
                }
            } else {
                match l {
                    "en" => format!("{name} · Protected"),
                    "zh" => format!("{name} · 已锁定保护"),
                    "ja" => format!("{name} · 保護対象"),
                    _ => ev.headline.clone(),
                }
            }
        }
        "future_quest" => match l {
            "en" => format!("{name} · Future Quest (+{})", ev.future_quest_missing),
            "zh" => format!("{name} · 后续任务 (+{})", ev.future_quest_missing),
            "ja" => format!("{name} · 今後クエスト (+{})", ev.future_quest_missing),
            _ => ev.headline.clone(),
        },
        "valuable" => match l {
            "en" => format!("{name} · High Value"),
            "zh" => format!("{name} · 高价战利品"),
            "ja" => format!("{name} · 高額アイテム"),
            _ => ev.headline.clone(),
        },
        "cosmetic" => {
            if ev.cosmetic_need_qty > 0 {
                match l {
                    "en" => format!("{name} · Skin Mat (+{})", ev.cosmetic_need_qty),
                    "zh" => format!("{name} · 外观材料 (+{})", ev.cosmetic_need_qty),
                    "ja" => format!("{name} · 外見素材 (+{})", ev.cosmetic_need_qty),
                    _ => ev.headline.clone(),
                }
            } else {
                match l {
                    "en" => format!("{name} · Cosmetic / Skin"),
                    "zh" => format!("{name} · 外观图纸/材料"),
                    "ja" => format!("{name} · 外見・スキン"),
                    _ => ev.headline.clone(),
                }
            }
        }
        "profession" => match l {
            "en" => format!("{name} · Profession Mat"),
            "zh" => format!("{name} · 职业材料"),
            "ja" => format!("{name} · 職業素材"),
            _ => ev.headline.clone(),
        },
        _ => {
            if ev.disposal_excluded {
                match l {
                    "en" => format!("{name} · Auto-Protected"),
                    "zh" => format!("{name} · 自动保护"),
                    "ja" => format!("{name} · 自動保護"),
                    _ => ev.headline.clone(),
                }
            } else if ev.unit_price <= 0 {
                match l {
                    "en" => format!("{name} · Unverified Price"),
                    "zh" => format!("{name} · 价格未确认"),
                    "ja" => format!("{name} · 価格未確認"),
                    _ => ev.headline.clone(),
                }
            } else {
                match l {
                    "en" => format!("{name} · Common"),
                    "zh" => format!("{name} · 普通"),
                    "ja" => format!("{name} · 一般"),
                    _ => ev.headline.clone(),
                }
            }
        }
    };

    let detail = if let Some(aq) = ev.active_quests.first() {
        let qt = extract_quest_label_for_lang(&aq.title_ko, l);
        if ev.active_quest_unknown {
            match l {
                "en" => format!("Quest '{qt}' · Verify qty before discarding"),
                "zh" => format!("任务 '{qt}' · 核对数量前请勿丢弃"),
                "ja" => format!("クエスト '{qt}' · 確認前の処分禁止"),
                _ => ev.action_label.clone(),
            }
        } else if ev.active_quest_missing > 0 {
            match l {
                "en" => format!("Quest '{qt}' · Need {} more", ev.active_quest_missing),
                "zh" => format!("任务 '{qt}' · 还缺 {} 个", ev.active_quest_missing),
                "ja" => format!("クエスト '{qt}' · あと{}個必要", ev.active_quest_missing),
                _ => ev.action_label.clone(),
            }
        } else {
            match l {
                "en" => format!("Quest '{qt}' · Required qty ready"),
                "zh" => format!("任务 '{qt}' · 数量已备齐"),
                "ja" => format!("クエスト '{qt}' · 必要数確保済み"),
                _ => ev.action_label.clone(),
            }
        }
    } else if ev.is_profession_needed {
        match l {
            "en" => "Equipped profession crafting / upgrade material".into(),
            "zh" => "当前双职业制作 / 晋升所需材料".into(),
            "ja" => "装備中職業の製作・昇格用素材".into(),
            _ => ev.action_label.clone(),
        }
    } else if ev.is_cosmetic_needed {
        if ev.cosmetic_need_qty > 0 {
            match l {
                "en" => format!("Registered skin material (+{} needed)", ev.cosmetic_need_qty),
                "zh" => format!("已登记外观制作材料 (还缺 {} 个)", ev.cosmetic_need_qty),
                "ja" => format!("登録済み外見素材 (あと{}個不足)", ev.cosmetic_need_qty),
                _ => ev.action_label.clone(),
            }
        } else {
            match l {
                "en" => "Cosmetic / skin crafting material or blueprint".into(),
                "zh" => "外观 / 皮肤制作材料或图纸".into(),
                "ja" => "外見・スキン製作素材または設計図".into(),
                _ => ev.action_label.clone(),
            }
        }
    } else if let Some(fq) = ev.future_quests.first() {
        let ft = extract_quest_label_for_lang(fq, l);
        match l {
            "en" => format!("Upcoming '{ft}' (+{} needed later)", ev.future_quest_missing),
            "zh" => format!("后续任务 '{ft}' (预计还需 {})", ev.future_quest_missing),
            "ja" => format!("今後クエスト '{ft}' (+{}個予定)", ev.future_quest_missing),
            _ => ev.action_label.clone(),
        }
    } else {
        match ev.tier.as_str() {
            "valuable" => match l {
                "en" => "High value loot — recommended to keep & sell".into(),
                "zh" => "高单格价值 — 推荐带出出售".into(),
                "ja" => "高単価アイテム — 持ち帰り売却おすすめ".into(),
                _ => ev.action_label.clone(),
            },
            "protected" => match l {
                "en" => "Personal lock / target protected".into(),
                "zh" => "个人锁定 / 目标数量保护中".into(),
                "ja" => "個人ロック・目標数保護中".into(),
                _ => ev.action_label.clone(),
            },
            _ => {
                if ev.disposal_excluded {
                    if !ev.disposal_exclude_reason.trim().is_empty()
                        && !ev
                            .disposal_exclude_reason
                            .chars()
                            .any(|c| ('\u{AC00}'..='\u{D7A3}').contains(&c))
                    {
                        ev.disposal_exclude_reason.clone()
                    } else {
                        match l {
                            "en" => "Auto-protected · Excluded from sale & swap".into(),
                            "zh" => "自动保护 · 排除出售与替换".into(),
                            "ja" => "自動保護 · 売却・入替対象外".into(),
                            _ => ev.action_label.clone(),
                        }
                    }
                } else if ev.unit_price <= 0 {
                    match l {
                        "en" => "Unverified base price · Auto-disposal held".into(),
                        "zh" => "基准价格未确认 · 暂缓自动处理".into(),
                        "ja" => "基準価格未確認 · 自動処分保留".into(),
                        _ => ev.action_label.clone(),
                    }
                } else {
                    match l {
                        "en" => "Loot if space permits / safe to swap".into(),
                        "zh" => "背包有空位可拾取 / 可放心替换".into(),
                        "ja" => "空きがあれば回収 / 入れ替え可".into(),
                        _ => ev.action_label.clone(),
                    }
                }
            }
        }
    };

    (badge, headline, detail)
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct LiveBagSlotInput {
    pub slot_index: usize,
    pub item_id: String,
    pub qty: i64,
    pub max_stack: i64,
    pub is_hovered: bool,
    pub item_unidentified: bool,
    pub qty_uncertain: bool,
}

impl LiveBagSlotInput {
    pub fn identified(
        slot_index: usize,
        item_id: impl Into<String>,
        qty: i64,
        max_stack: i64,
        is_hovered: bool,
    ) -> Self {
        Self {
            slot_index,
            item_id: item_id.into(),
            qty: qty.max(1),
            max_stack: max_stack.max(1),
            is_hovered,
            item_unidentified: false,
            qty_uncertain: false,
        }
    }

    pub fn unidentified(slot_index: usize, is_hovered: bool) -> Self {
        Self {
            slot_index,
            item_id: String::new(),
            qty: 1,
            max_stack: 1,
            is_hovered,
            item_unidentified: true,
            qty_uncertain: false,
        }
    }

    pub fn uncertain_qty(
        slot_index: usize,
        item_id: impl Into<String>,
        max_stack: i64,
        is_hovered: bool,
    ) -> Self {
        Self {
            slot_index,
            item_id: item_id.into(),
            qty: 1,
            max_stack: max_stack.max(1),
            is_hovered,
            item_unidentified: false,
            qty_uncertain: true,
        }
    }
}

#[derive(Clone, Debug)]
pub struct LiveBagContext {
    pub capacity: usize,
    pub used: usize,
    pub hovered_in_bag: bool,
    pub hovered_qty: i64,
    pub hovered_qty_uncertain: bool,
    pub hovered_max_stack: i64,
    pub slots: Vec<LiveBagSlotInput>,
}

/// Real-time On-Screen Live-Bag-First Keep / Stack / Swap / Drop Evaluator (`v4.8.18`).
///
/// - Works 100% from the live `bag` grid currently visible on screen (`0` stash-scan dependency).
/// - Never double-counts DB bag with live bag; never unprotects required bag items using stale stash records.
/// - Excludes unidentified (`item_unidentified`) and unreadable-quantity (`qty_uncertain`) bag slots from disposal
///   without halting recommendations for other valid slots (`[P0-2]`).
/// - Computes exact single-slot and multi-stack merge capacity, partial merge overflow, and optimal target stack (`[P1-1]`).
pub fn evaluate_live_bag_swap_lang<F>(
    hovered: &ItemEvaluation,
    live_bag: &LiveBagContext,
    all_evals: &std::collections::HashMap<String, ItemEvaluation>,
    name_lookup: &std::collections::HashMap<String, String>,
    format_currency: F,
    lang: &str,
) -> Option<FullBagSwapVerdict>
where
    F: Fn(i64) -> String,
{
    if live_bag.capacity == 0 && live_bag.slots.is_empty() {
        return None;
    }
    let l = crate::game_pack::normalize_ui_language(lang);
    let h_rank = priority_rank_for_swap(hovered);
    let h_qty = live_bag.hovered_qty.max(1);
    let h_qty_unc = live_bag.hovered_qty_uncertain;
    let h_max_stack = live_bag.hovered_max_stack.max(1);
    let h_slot_val = hovered.unit_price.saturating_mul(h_qty);
    let h_val_fmt = format_currency(h_slot_val);
    let cap = live_bag.capacity.max(live_bag.used);
    let used = live_bag.used.min(cap);
    let free = cap.saturating_sub(used);

    let trusted_stash_for_disposal = |ev: &ItemEvaluation| -> i64 {
        if matches!(
            ev.stash_confidence,
            StockConfidence::TrustedRecentSync | StockConfidence::LiveRecognized
        ) {
            ev.stash_qty.unwrap_or(0).max(0)
        } else {
            0
        }
    };
    let trusted_safe_for_disposal = |ev: &ItemEvaluation| -> i64 {
        if matches!(
            ev.safe_pocket_confidence,
            StockConfidence::TrustedRecentSync | StockConfidence::LiveRecognized
        ) {
            ev.safe_pocket_qty.max(0)
        } else {
            0
        }
    };

    let is_unconditionally_protected =
        |ev: &ItemEvaluation| -> bool { ev.is_auto_disposal_blocked(true) };

    // Sum live on-screen bag quantities per `item_id` (counting `qty_uncertain` conservatively as `1`
    // so an unreadable stack NEVER falsely unlocks another required stack for disposal!).
    let mut live_bag_totals: std::collections::HashMap<&str, i64> =
        std::collections::HashMap::with_capacity(live_bag.slots.len());
    for sl in &live_bag.slots {
        if sl.item_unidentified || sl.item_id.is_empty() {
            continue;
        }
        let add_q = if sl.qty_uncertain { 1 } else { sl.qty.max(1) };
        *live_bag_totals.entry(sl.item_id.as_str()).or_insert(0) += add_q;
    }

    let is_slot_protected_in_bag = |sl: &LiveBagSlotInput, ev: &ItemEvaluation| -> bool {
        if sl.item_unidentified || sl.item_id.is_empty() || sl.qty_uncertain {
            return true;
        }
        if is_unconditionally_protected(ev) {
            return true;
        }
        if ev.protected_qty > 0 {
            let live_b_sum = live_bag_totals.get(sl.item_id.as_str()).copied().unwrap_or(0);
            let eff_total =
                trusted_stash_for_disposal(ev) + live_b_sum + trusted_safe_for_disposal(ev);
            if eff_total.saturating_sub(sl.qty.max(1)) < ev.protected_qty {
                return true;
            }
        }
        false
    };

    let mut any_qty_uncertain_blocked = false;
    let mut worst_other: Option<(&LiveBagSlotInput, &ItemEvaluation, i32, i64)> = None;
    let mut worst_any: Option<(&LiveBagSlotInput, &ItemEvaluation, i32, i64)> = None;

    // Collect partial same-item stacks in the live bag for exact `[P1-1]` stack-merge capacity math!
    let mut confirmed_partials: Vec<(usize, i64, i64)> = Vec::new(); // (slot_index, cur_qty, rem_cap)
    let mut has_uncertain_same_item_stack = false;

    for sl in &live_bag.slots {
        if sl.item_unidentified || sl.item_id.is_empty() {
            continue;
        }
        let eff_max_for_sl = sl.max_stack.max(h_max_stack);
        if !live_bag.hovered_in_bag
            && !sl.is_hovered
            && sl.item_id == hovered.item_id
            && eff_max_for_sl > 1
        {
            if sl.qty_uncertain {
                has_uncertain_same_item_stack = true;
            } else {
                let cur_q = sl.qty.max(1);
                if cur_q < eff_max_for_sl {
                    confirmed_partials.push((sl.slot_index, cur_q, eff_max_for_sl - cur_q));
                }
            }
        }
        if sl.qty_uncertain {
            any_qty_uncertain_blocked = true;
            continue;
        }
        let Some(ev) = all_evals.get(&sl.item_id) else {
            continue;
        };
        if is_slot_protected_in_bag(sl, ev) {
            continue;
        }
        let rk = priority_rank_for_swap(ev);
        let sval = ev.unit_price.saturating_mul(sl.qty.max(1));
        let better_any = match worst_any {
            None => true,
            Some((psl, _, prk, pval)) => {
                rk < prk || (rk == prk && (sval < pval || (sval == pval && sl.slot_index < psl.slot_index)))
            }
        };
        if better_any {
            worst_any = Some((sl, ev, rk, sval));
        }
        if !sl.is_hovered && sl.item_id != hovered.item_id {
            let better_other = match worst_other {
                None => true,
                Some((psl, _, prk, pval)) => {
                    rk < prk || (rk == prk && (sval < pval || (sval == pval && sl.slot_index < psl.slot_index)))
                }
            };
            if better_other {
                worst_other = Some((sl, ev, rk, sval));
            }
        }
    }

    // Case A: Hovering an item ALREADY INSIDE your LIVE on-screen bag
    if live_bag.hovered_in_bag {
        let hov_sl_opt = live_bag.slots.iter().find(|s| s.is_hovered);
        let hov_qty_unc = h_qty_unc || hov_sl_opt.is_some_and(|s| s.qty_uncertain);
        if hov_qty_unc && hovered.protected_qty > 0 {
            let lbl = match l {
                "en" => format!("Verify stack qty ({used}/{cap}) · Hold disposal"),
                "zh" => format!("需核对数量 ({used}/{cap}) · 暂勿丢弃"),
                "ja" => format!("数量確認必要 ({used}/{cap}) · 処分保留"),
                _ => format!("수량 확인 필요 (가방 {used}/{cap}칸 · 처분 보류)"),
            };
            return Some(FullBagSwapVerdict {
                action: "keep_bag".into(),
                replace_item_id: None,
                replace_name_ko: None,
                replace_slot_index: None,
                merge_slot_index: None,
                mergeable_qty: 0,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: true,
                net_value_delta: 0,
                label_ko: lbl,
                color_hex: "#FBBF24".into(),
            });
        }
        let hov_slot_prot = hov_sl_opt.is_some_and(|s| is_slot_protected_in_bag(s, hovered))
            || is_unconditionally_protected(hovered);
        if hov_slot_prot {
            let only_disposal_rule = !hovered.locked
                && !hovered.active_quest_unknown
                && hovered.protected_qty <= 0
                && !hovered.is_cosmetic_needed
                && !hovered.is_profession_needed;
            let lbl = if only_disposal_rule && hovered.disposal_excluded && !hovered.disposal_exclude_reason.is_empty() {
                let rsn = hovered.disposal_exclude_reason.as_str();
                match l {
                    "en" => format!("Keep in Bag ({used}/{cap}) · {rsn}"),
                    "zh" => format!("保留勿丢 ({used}/{cap}) · {rsn}"),
                    "ja" => format!("保管維持 ({used}/{cap}) · {rsn}"),
                    _ => format!("보관 유지 (가방 {used}/{cap}칸 · {rsn})"),
                }
            } else if only_disposal_rule && hovered.unit_price <= 0 {
                match l {
                    "en" => format!("Keep in Bag ({used}/{cap}) · Unverified price (hold disposal)"),
                    "zh" => format!("保留勿丢 ({used}/{cap}) · 价格未确认（暂勿丢弃）"),
                    "ja" => format!("保管維持 ({used}/{cap}) · 価格未確認（処分保留）"),
                    _ => format!("보관 유지 (가방 {used}/{cap}칸 · 기준가 미확인 처분 보류)"),
                }
            } else {
                match l {
                    "en" => format!("Keep in Bag ({used}/{cap}) · Quest/Material protected"),
                    "zh" => format!("务必保留 ({used}/{cap}) · 任务/材料保护"),
                    "ja" => format!("保管必須 ({used}/{cap}) · クエスト/素材保護"),
                    "ko" | _ => format!("보관 필수 (가방 {used}/{cap}칸 · 퀘스트/재료 보호)"),
                }
            };
            return Some(FullBagSwapVerdict {
                action: "keep_bag".into(),
                replace_item_id: None,
                replace_name_ko: None,
                replace_slot_index: None,
                merge_slot_index: None,
                mergeable_qty: 0,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: false,
                net_value_delta: 0,
                label_ko: lbl,
                color_hex: "#53F291".into(),
            });
        }
        if !hov_qty_unc {
            let is_cheapest_drop = worst_any.is_some_and(|(wsl, _, wrk, wval)| {
                wsl.is_hovered || (h_rank <= wrk && h_slot_val <= wval)
            });
            if is_cheapest_drop {
                let hov_idx = hov_sl_opt.map(|s| s.slot_index);
                let lbl = match l {
                    "en" => format!("Top Drop Candidate (lowest bag slot {h_val_fmt} · {used}/{cap})"),
                    "zh" => format!("优先丢弃候选（背包最低格 {h_val_fmt} · {used}/{cap}）"),
                    "ja" => format!("処分候補1位（バッグ最安枠 {h_val_fmt} · {used}/{cap}）"),
                    _ => format!("버리기 1순위 후보 (현재 가방 최저가 {h_val_fmt} · {used}/{cap}칸)"),
                };
                return Some(FullBagSwapVerdict {
                    action: "drop_candidate".into(),
                    replace_item_id: Some(hovered.item_id.clone()),
                    replace_name_ko: name_lookup.get(&hovered.item_id).cloned(),
                    replace_slot_index: hov_idx,
                    merge_slot_index: None,
                    mergeable_qty: 0,
                    overflow_qty: 0,
                    multi_stack_merge: false,
                    value_delta_uncertain: false,
                    net_value_delta: 0,
                    label_ko: lbl,
                    color_hex: "#FBBF24".into(),
                });
            }
        }
        if let Some((csl, _, _, cval)) = worst_other {
            let cname = name_lookup
                .get(&csl.item_id)
                .cloned()
                .unwrap_or_else(|| csl.item_id.clone());
            let cval_s = format_currency(cval);
            let lbl = match l {
                "en" => format!("In Bag ({h_val_fmt}) · Drop '{cname}' ({cval_s}) first"),
                "zh" => format!("背包内 ({h_val_fmt}) · 满包优先丢 '{cname}' ({cval_s})"),
                "ja" => format!("バッグ内 ({h_val_fmt}) · 満杯時は '{cname}' ({cval_s}) を先に処分"),
                _ => format!("가방 보관 중 ({h_val_fmt}) · 정리 시 '{cname}'({cval_s}) 먼저 비우기"),
            };
            return Some(FullBagSwapVerdict {
                action: "keep_bag".into(),
                replace_item_id: Some(csl.item_id.clone()),
                replace_name_ko: Some(cname),
                replace_slot_index: Some(csl.slot_index),
                merge_slot_index: None,
                mergeable_qty: 0,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: hov_qty_unc,
                net_value_delta: if hov_qty_unc { 0 } else { h_slot_val - cval },
                label_ko: lbl,
                color_hex: "#94A3B8".into(),
            });
        }
        let lbl = match l {
            "en" => format!("In Bag ({used}/{cap}) · Slot value {h_val_fmt}"),
            "zh" => format!("背包内 ({used}/{cap}) · 单格价值 {h_val_fmt}"),
            "ja" => format!("バッグ内 ({used}/{cap}) · 枠価値 {h_val_fmt}"),
            _ => format!("가방 보관 중 ({used}/{cap}칸 · 슬롯 가치 {h_val_fmt})"),
        };
        return Some(FullBagSwapVerdict {
            action: "keep_bag".into(),
            replace_item_id: None,
            replace_name_ko: None,
            replace_slot_index: None,
            merge_slot_index: None,
            mergeable_qty: 0,
            overflow_qty: 0,
            multi_stack_merge: false,
            value_delta_uncertain: hov_qty_unc,
            net_value_delta: 0,
            label_ko: lbl,
            color_hex: "#94A3B8".into(),
        });
    }

    // Case B: Hovering an item OUTSIDE your live bag (field crate / corpse / shop / stash)
    // `[P1-1]` Exact single-slot & multi-stack merge capacity calculation:
    let total_merge_cap: i64 = confirmed_partials.iter().map(|&(_, _, rem)| rem).sum();
    // Prefer a single stack that can absorb the ENTIRE `h_qty` (`rem >= h_qty`, Example 3 / `T18`);
    // otherwise pick the stack with the LARGEST remaining capacity (`max(rem)`, Example 2 / `T18`).
    let best_merge_slot: Option<(usize, i64, i64)> = if !h_qty_unc {
        confirmed_partials
            .iter()
            .copied()
            .filter(|&(_, _, rem)| rem >= h_qty)
            .min_by_key(|&(sidx, _, rem)| (rem, sidx))
            .or_else(|| {
                confirmed_partials
                    .iter()
                    .copied()
                    .max_by(|a, b| a.2.cmp(&b.2).then_with(|| b.0.cmp(&a.0)))
            })
    } else {
        confirmed_partials
            .iter()
            .copied()
            .max_by(|a, b| a.2.cmp(&b.2).then_with(|| b.0.cmp(&a.0)))
    };

    if let Some((m_idx, _, best_rem)) = best_merge_slot {
        if h_qty_unc {
            if free == 0 {
                let lbl = match l {
                    "en" => format!("Stack room +{total_merge_cap} available (verify stack qty)"),
                    "zh" => format!("已有格可再叠 +{total_merge_cap} 个（需确认拾取数量）"),
                    "ja" => format!("既存枠に +{total_merge_cap}個合流可（拾得数の確認必要）"),
                    _ => format!("기존 스택 여유 +{total_merge_cap}개 (획득 수량 확인 필요)"),
                };
                return Some(FullBagSwapVerdict {
                    action: "stack_partial".into(),
                    replace_item_id: None,
                    replace_name_ko: None,
                    replace_slot_index: None,
                    merge_slot_index: Some(m_idx),
                    mergeable_qty: total_merge_cap,
                    overflow_qty: 0,
                    multi_stack_merge: confirmed_partials.len() > 1,
                    value_delta_uncertain: true,
                    net_value_delta: 0,
                    label_ko: lbl,
                    color_hex: "#FBBF24".into(),
                });
            }
        } else if best_rem >= h_qty {
            // Single target stack absorbs 100% of `h_qty` (`0` extra slots!)
            let lbl = match l {
                "en" => format!("Stack +{h_qty} into existing bag slot (0 extra slots · +{h_val_fmt})"),
                "zh" => format!("可叠入背包已有格 +{h_qty}（不占新格 · +{h_val_fmt}）"),
                "ja" => format!("既存バッグ枠に +{h_qty}個スタック可（追加枠0 · +{h_val_fmt}）"),
                _ => format!("기존 가방 스택에 +{h_qty}개 합치기 가능 (칸 소모 0 · +{h_val_fmt})"),
            };
            return Some(FullBagSwapVerdict {
                action: "stack".into(),
                replace_item_id: None,
                replace_name_ko: None,
                replace_slot_index: None,
                merge_slot_index: Some(m_idx),
                mergeable_qty: h_qty,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: false,
                net_value_delta: h_slot_val,
                label_ko: lbl,
                color_hex: "#53F291".into(),
            });
        } else if total_merge_cap >= h_qty {
            // Multiple partial stacks together absorb 100% of `h_qty` (`Example 2` / `T18`!)
            let lbl = match l {
                "en" => format!("Split-stack +{h_qty} across existing stacks (cap {total_merge_cap} · +{h_val_fmt})"),
                "zh" => format!("可分摊合入多个已有格 +{h_qty}（总余量 {total_merge_cap} · +{h_val_fmt}）"),
                "ja" => format!("複数既存枠へ +{h_qty}個分割合流可（空き計{total_merge_cap} · +{h_val_fmt}）"),
                _ => format!("복수 스택 분배 합치기 가능 (+{h_qty}개 수용 · 잔여 용량 {total_merge_cap} · +{h_val_fmt})"),
            };
            return Some(FullBagSwapVerdict {
                action: "stack".into(),
                replace_item_id: None,
                replace_name_ko: None,
                replace_slot_index: None,
                merge_slot_index: Some(m_idx),
                mergeable_qty: h_qty,
                overflow_qty: 0,
                multi_stack_merge: true,
                value_delta_uncertain: false,
                net_value_delta: h_slot_val,
                label_ko: lbl,
                color_hex: "#53F291".into(),
            });
        } else if free == 0 {
            // Partial merge only (`0 < total_merge_cap < h_qty` and `free == 0` — `Example 1` / `T17`!):
            // Only `total_merge_cap` units actually fit without dropping anything!
            let fit_qty = total_merge_cap;
            let over_qty = h_qty - fit_qty;
            let fit_val = hovered.unit_price.saturating_mul(fit_qty);
            let fit_fmt = format_currency(fit_val);
            let lbl = match l {
                "en" => format!("Merge +{fit_qty} possible / {over_qty} no space (+{fit_fmt})"),
                "zh" => format!("可合入 {fit_qty} 个 / {over_qty} 个空间不足 (+{fit_fmt})"),
                "ja" => format!("{fit_qty}個合流可能 / 残り{over_qty}個は空き不足 (+{fit_fmt})"),
                _ => format!("{fit_qty}개 합치기 가능 / {over_qty}개 공간 부족 (+{fit_fmt})"),
            };
            return Some(FullBagSwapVerdict {
                action: "stack_partial".into(),
                replace_item_id: None,
                replace_name_ko: None,
                replace_slot_index: None,
                merge_slot_index: Some(m_idx),
                mergeable_qty: fit_qty,
                overflow_qty: over_qty,
                multi_stack_merge: confirmed_partials.len() > 1,
                value_delta_uncertain: false,
                net_value_delta: fit_val,
                label_ko: lbl,
                color_hex: "#FBBF24".into(),
            });
        }
    } else if free == 0 && has_uncertain_same_item_stack {
        let lbl = match l {
            "en" => "Existing stack qty unreadable · Verify before swap/merge".to_string(),
            "zh" => "背包同物品数量未识别 · 请核对后再替换/合并".to_string(),
            "ja" => "バッグ内同アイテムの数未確認 · 確認後に判断".to_string(),
            _ => "동일 아이템 스택 수량 미확인 · 확인 후 합치기/교체 권장".to_string(),
        };
        return Some(FullBagSwapVerdict {
            action: "no_safe_swap".into(),
            replace_item_id: None,
            replace_name_ko: None,
            replace_slot_index: None,
            merge_slot_index: None,
            mergeable_qty: 0,
            overflow_qty: 0,
            multi_stack_merge: false,
            value_delta_uncertain: true,
            net_value_delta: 0,
            label_ko: lbl,
            color_hex: "#FBBF24".into(),
        });
    }

    if free > 0 {
        let val_unc = h_qty_unc;
        let net_v = if val_unc { 0 } else { h_slot_val };
        if h_rank >= 48 {
            let lbl = match l {
                "en" => format!("Loot! {free} bag slots free ({used}/{cap})"),
                "zh" => format!("直接拾取！背包余 {free} 格 ({used}/{cap})"),
                "ja" => format!("回収推奨！バッグ空き{free}枠 ({used}/{cap})"),
                _ => format!("바로 획득 추천! 가방 여유 {free}칸 ({used}/{cap})"),
            };
            return Some(FullBagSwapVerdict {
                action: "loot_free".into(),
                replace_item_id: None,
                replace_name_ko: None,
                replace_slot_index: None,
                merge_slot_index: None,
                mergeable_qty: 0,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: val_unc,
                net_value_delta: net_v,
                label_ko: lbl,
                color_hex: "#53F291".into(),
            });
        }
        let lbl = match l {
            "en" => format!("Bag free {free} ({used}/{cap}) · {h_val_fmt} (loot if wanted)"),
            "zh" => format!("背包余 {free} 格 ({used}/{cap}) · {h_val_fmt}（有空可拿）"),
            "ja" => format!("バッグ空き{free}枠 ({used}/{cap}) · {h_val_fmt}（余裕時回収）"),
            _ => format!("가방 여유 {free}칸 ({used}/{cap}) · 슬롯 {h_val_fmt} (여유 시 챙김)"),
        };
        return Some(FullBagSwapVerdict {
            action: "loot_free".into(),
            replace_item_id: None,
            replace_name_ko: None,
            replace_slot_index: None,
            merge_slot_index: None,
            mergeable_qty: 0,
            overflow_qty: 0,
            multi_stack_merge: false,
            value_delta_uncertain: val_unc,
            net_value_delta: net_v,
            label_ko: lbl,
            color_hex: "#94A3B8".into(),
        });
    }

    // Bag is FULL (`used >= cap`): compare directly against the cheapest droppable LIVE bag slot!
    if let Some((csl, _, c_rank, c_val)) = worst_other {
        let cand_name = name_lookup
            .get(&csl.item_id)
            .cloned()
            .unwrap_or_else(|| csl.item_id.clone());
        let c_val_fmt = format_currency(cval_safe(c_val));
        let delta = h_slot_val - c_val;
        if h_rank > c_rank && h_rank >= 58 {
            let reason_tag = if hovered.active_quest_missing > 0 || hovered.active_quest_unknown {
                match l {
                    "en" => "Quest",
                    "zh" => "任务优先",
                    "ja" => "クエスト",
                    _ => "퀘스트 우선",
                }
            } else if hovered.personal_target_missing > 0 {
                match l {
                    "en" => "Target",
                    "zh" => "个人目标",
                    "ja" => "個人目標",
                    _ => "개인 목표",
                }
            } else if hovered.is_cosmetic_needed {
                match l {
                    "en" => "Skin Mat",
                    "zh" => "外观材料",
                    "ja" => "外見素材",
                    _ => "외형 재료",
                }
            } else if hovered.future_quest_missing > 0 {
                match l {
                    "en" => "Future Quest",
                    "zh" => "后续任务",
                    "ja" => "今後クエスト",
                    _ => "미래 의뢰",
                }
            } else if hovered.is_profession_needed {
                match l {
                    "en" => "Prof Mat",
                    "zh" => "职业材料",
                    "ja" => "職業素材",
                    _ => "직업 재료",
                }
            } else {
                match l {
                    "en" => "Protected",
                    "zh" => "保护目标",
                    "ja" => "保護対象",
                    _ => "보호 우선",
                }
            };
            let lbl = if h_qty_unc {
                match l {
                    "en" => format!("Swap: drop '{cand_name}' ({c_val_fmt}) → Loot ({reason_tag} · verify qty)"),
                    "zh" => format!("替换推荐：丢 '{cand_name}'({c_val_fmt}) 拿此物 ({reason_tag} · 数量待确认)"),
                    "ja" => format!("入替推奨：'{cand_name}'({c_val_fmt}) を捨てて回収 ({reason_tag} · 数確認)"),
                    _ => format!("교체 추천: 가방 '{cand_name}'({c_val_fmt}) 버리고 획득 ({reason_tag} · 수량 확인)"),
                }
            } else {
                let delta_txt = if delta >= 0 {
                    format!("+{}", format_currency(delta))
                } else {
                    format!("-{}", format_currency(-delta))
                };
                match l {
                    "en" => format!("Swap: drop '{cand_name}' ({c_val_fmt}) → Loot ({reason_tag} · {delta_txt})"),
                    "zh" => format!("替换推荐：丢 '{cand_name}'({c_val_fmt}) 拿此物 ({reason_tag} · {delta_txt})"),
                    "ja" => format!("入替推奨：'{cand_name}'({c_val_fmt}) を捨てて回収 ({reason_tag} · {delta_txt})"),
                    _ => format!("교체 추천: 가방 '{cand_name}'({c_val_fmt}) 버리고 획득 ({reason_tag} · {delta_txt})"),
                }
            };
            return Some(FullBagSwapVerdict {
                action: "swap".into(),
                replace_item_id: Some(csl.item_id.clone()),
                replace_name_ko: Some(cand_name),
                replace_slot_index: Some(csl.slot_index),
                merge_slot_index: None,
                mergeable_qty: 0,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: h_qty_unc,
                net_value_delta: if h_qty_unc { 0 } else { delta },
                label_ko: lbl,
                color_hex: "#53F291".into(),
            });
        }
        // `[P0-2.3]` / `T19`: Never recommend a purely economic value swap when hovered stack quantity is uncertain!
        if h_qty_unc {
            let lbl = match l {
                "en" => "Stack qty unreadable · Economic swap held".to_string(),
                "zh" => "堆叠数量未识别 · 暂不计算替换收益".to_string(),
                "ja" => "スタック数未確認 · 経済入替を保留".to_string(),
                _ => "스택 수량 확인 필요 · 교체 이익 산출 보류".to_string(),
            };
            return Some(FullBagSwapVerdict {
                action: "no_safe_swap".into(),
                replace_item_id: None,
                replace_name_ko: None,
                replace_slot_index: None,
                merge_slot_index: None,
                mergeable_qty: 0,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: true,
                net_value_delta: 0,
                label_ko: lbl,
                color_hex: "#FBBF24".into(),
            });
        }
        if h_rank >= c_rank && delta > 0 {
            let d_fmt = format_currency(delta);
            let lbl = match l {
                "en" => format!("Swap: drop '{cand_name}' ({c_val_fmt}) → +{d_fmt} profit"),
                "zh" => format!("替换推荐：丢 '{cand_name}'({c_val_fmt}) 净赚 +{d_fmt}"),
                "ja" => format!("入替推奨：'{cand_name}'({c_val_fmt}) と交換 (+{d_fmt} 利益)"),
                _ => format!("교체 추천: 가방 '{cand_name}'({c_val_fmt}) 버리고 획득 (+{d_fmt} 이득)"),
            };
            return Some(FullBagSwapVerdict {
                action: "swap".into(),
                replace_item_id: Some(csl.item_id.clone()),
                replace_name_ko: Some(cand_name),
                replace_slot_index: Some(csl.slot_index),
                merge_slot_index: None,
                mergeable_qty: 0,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: false,
                net_value_delta: delta,
                label_ko: lbl,
                color_hex: "#53B4FF".into(),
            });
        }
        let lbl = match l {
            "en" => format!("Skip: worth less than bag '{cand_name}' ({c_val_fmt})"),
            "zh" => format!("建议跳过：低于背包最低 '{cand_name}'({c_val_fmt})"),
            "ja" => format!("スルー推奨：バッグ最安 '{cand_name}'({c_val_fmt}) 未満"),
            _ => format!("패스 권장: 가방 최저가 '{cand_name}'({c_val_fmt})보다 가치 낮음"),
        };
        return Some(FullBagSwapVerdict {
            action: "drop_pass".into(),
            replace_item_id: None,
            replace_name_ko: None,
            replace_slot_index: None,
            merge_slot_index: None,
            mergeable_qty: 0,
            overflow_qty: 0,
            multi_stack_merge: false,
            value_delta_uncertain: false,
            net_value_delta: delta,
            label_ko: lbl,
            color_hex: "#94A3B8".into(),
        });
    }

    if any_qty_uncertain_blocked {
        let lbl = match l {
            "en" => format!("Bag stack qty unreadable ({used}/{cap}) · Swap held"),
            "zh" => format!("背包部分数量未识别 ({used}/{cap}) · 暂缓替换"),
            "ja" => format!("バッグ内一部数量未確認 ({used}/{cap}) · 入替保留"),
            _ => format!("가방 일부 수량 확인 필요 ({used}/{cap}칸) · 교체 보류"),
        };
        return Some(FullBagSwapVerdict {
            action: "no_safe_swap".into(),
            replace_item_id: None,
            replace_name_ko: None,
            replace_slot_index: None,
            merge_slot_index: None,
            mergeable_qty: 0,
            overflow_qty: 0,
            multi_stack_merge: false,
            value_delta_uncertain: true,
            net_value_delta: 0,
            label_ko: lbl,
            color_hex: "#FBBF24".into(),
        });
    }

    // `[P0-2.5]`: Every occupied slot in the full bag is protected or unidentifiable (`worst_other.is_none()`):
    // Never fabricate a candidate and never mislabel an all-protected bag as "bag item has higher value" (`drop_pass`);
    // emit `no_safe_swap` (`! 보류 · 교체 가능한 아이템 없음`) cleanly!
    let lbl = if h_rank >= 58 {
        match l {
            "en" => format!("Bag full of protected items ({used}/{cap}) · No swappable slot"),
            "zh" => format!("背包全是保护/必需品 ({used}/{cap}) · 无可替换物品"),
            "ja" => format!("バッグ内は保護品のみ ({used}/{cap}) · 入替可能な枠なし"),
            _ => format!("가방 전체 보호·필수품 ({used}/{cap}칸) · 교체 가능한 아이템 없음"),
        }
    } else {
        match l {
            "en" => format!("All bag slots protected ({used}/{cap}) · Hold swap"),
            "zh" => format!("背包全为保护物品 ({used}/{cap}) · 暂缓替换"),
            "ja" => format!("バッグ全枠が保護対象 ({used}/{cap}) · 入替保留"),
            _ => format!("가방 전체 보호 대상 ({used}/{cap}칸) · 교체 가능한 아이템 없음"),
        }
    };
    Some(FullBagSwapVerdict {
        action: "no_safe_swap".into(),
        replace_item_id: None,
        replace_name_ko: None,
        replace_slot_index: None,
        merge_slot_index: None,
        mergeable_qty: 0,
        overflow_qty: 0,
        multi_stack_merge: false,
        value_delta_uncertain: false,
        net_value_delta: 0,
        label_ko: lbl,
        color_hex: "#FBBF24".into(),
    })
}

#[inline]
fn cval_safe(v: i64) -> i64 {
    v.max(0)
}

/// Evaluate whether a hovered/found item should be picked up by swapping out a lower-priority
/// or cheaper safely-disposable item currently in the player's bag (using remembered stash data).
pub fn evaluate_full_bag_swap<F>(
    hovered: &ItemEvaluation,
    all_evals: &std::collections::HashMap<String, ItemEvaluation>,
    name_lookup: &std::collections::HashMap<String, String>,
    format_currency: F,
) -> Option<FullBagSwapVerdict>
where
    F: Fn(i64) -> String,
{
    evaluate_full_bag_swap_lang(hovered, all_evals, name_lookup, format_currency, "ko")
}

/// Language-aware full-bag swap evaluator (`ko` / `en` / `zh` / `ja`).
pub fn evaluate_full_bag_swap_lang<F>(
    hovered: &ItemEvaluation,
    all_evals: &std::collections::HashMap<String, ItemEvaluation>,
    name_lookup: &std::collections::HashMap<String, String>,
    format_currency: F,
    lang: &str,
) -> Option<FullBagSwapVerdict>
where
    F: Fn(i64) -> String,
{
    let l = crate::game_pack::normalize_ui_language(lang);
    let h_rank = priority_rank_for_swap(hovered);
    let h_stash = hovered.stash_qty.unwrap_or(0);

    // Find lowest-priority, lowest-price safely swappable item currently in bag
    let mut bag_has_any = false;
    let mut worst_cand: Option<(&ItemEvaluation, i32)> = None;
    for ev in all_evals.values() {
        let bq = ev.bag_qty.unwrap_or(0);
        if bq <= 0 || ev.item_id == hovered.item_id {
            continue;
        }
        bag_has_any = true;
        if ev.auto_sellable_bag_qty(bq, true) <= 0 {
            continue;
        }
        let rk = priority_rank_for_swap(ev);
        let replace_better = match worst_cand {
            None => true,
            Some((prev, prev_rk)) => rk < prev_rk || (rk == prev_rk && ev.unit_price < prev.unit_price),
        };
        if replace_better {
            worst_cand = Some((ev, rk));
        }
    }

    if let Some((cand, c_rank)) = worst_cand {
        let cand_name = name_lookup
            .get(&cand.item_id)
            .cloned()
            .unwrap_or_else(|| cand.item_id.clone());
        let delta = hovered.unit_price - cand.unit_price;
        if h_rank > c_rank && h_rank >= 58 {
            let reason_tag = if hovered.active_quest_missing > 0 {
                match l {
                    "en" => "Quest priority",
                    "zh" => "任务优先",
                    "ja" => "クエスト優先",
                    _ => "퀘스트 우선",
                }
            } else if hovered.personal_target_missing > 0 {
                match l {
                    "en" => "Target",
                    "zh" => "个人目标",
                    "ja" => "個人目標",
                    _ => "개인 목표",
                }
            } else if hovered.is_cosmetic_needed {
                match l {
                    "en" => "Skin priority",
                    "zh" => "外观材料优先",
                    "ja" => "外見素材優先",
                    _ => "외형 재료 우선",
                }
            } else if hovered.future_quest_missing > 0 {
                match l {
                    "en" => "Future quest",
                    "zh" => "后续任务优先",
                    "ja" => "今後クエスト優先",
                    _ => "미래 의뢰 우선",
                }
            } else if hovered.is_profession_needed {
                match l {
                    "en" => "Prof priority",
                    "zh" => "职业材料优先",
                    "ja" => "職業素材優先",
                    _ => "직업 재료 우선",
                }
            } else {
                match l {
                    "en" => "Protected",
                    "zh" => "保护目标优先",
                    "ja" => "保護対象優先",
                    _ => "보호/목표 우선",
                }
            };
            let delta_txt = if delta >= 0 {
                format!("+{}", format_currency(delta))
            } else {
                format!("-{}", format_currency(-delta))
            };
            let lbl = match l {
                "en" => format!("Swap: drop '{cand_name}' ({reason_tag} · {delta_txt})"),
                "zh" => format!("推荐替换：丢弃 '{cand_name}' 拾取 ({reason_tag} · {delta_txt})"),
                "ja" => format!("入替推奨：'{cand_name}' を捨てて回収 ({reason_tag} · {delta_txt})"),
                _ => format!("교체 추천: 가방 '{cand_name}' 비우고 획득 ({reason_tag} · {delta_txt})"),
            };
            return Some(FullBagSwapVerdict {
                action: "swap".into(),
                replace_item_id: Some(cand.item_id.clone()),
                replace_name_ko: Some(cand_name),
                replace_slot_index: None,
                merge_slot_index: None,
                mergeable_qty: 0,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: false,
                net_value_delta: delta,
                label_ko: lbl,
                color_hex: "#53F291".into(),
            });
        }
        if h_rank >= c_rank && delta > 0 {
            let d_fmt = format_currency(delta);
            let lbl = match l {
                "en" => format!("Swap: replace '{cand_name}' (+{d_fmt} profit)"),
                "zh" => format!("推荐替换：换掉 '{cand_name}' (+{d_fmt} 净赚)"),
                "ja" => format!("入替推奨：'{cand_name}' と交換 (+{d_fmt} 利益)"),
                _ => format!("교체 추천: 가방 '{cand_name}' 교체 (+{d_fmt} 순이익)"),
            };
            return Some(FullBagSwapVerdict {
                action: "swap".into(),
                replace_item_id: Some(cand.item_id.clone()),
                replace_name_ko: Some(cand_name),
                replace_slot_index: None,
                merge_slot_index: None,
                mergeable_qty: 0,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: false,
                net_value_delta: delta,
                label_ko: lbl,
                color_hex: "#53B4FF".into(),
            });
        }
        let stash_msg = if hovered.disposal_excluded {
            match l {
                "en" => format!("Lower price than '{cand_name}' · Loot only if free/stackable (protected)"),
                "zh" => format!("单价低于 '{cand_name}' · 仅空位/叠放时拾取（已有受保护）"),
                "ja" => format!("'{cand_name}' より低単価・空き/合流時のみ回収（所持分保護）"),
                _ => format!("가방 최저가 '{cand_name}'보다 단가 낮음 · 빈칸/스택 시에만 획득 (보유분 보호)"),
            }
        } else if h_stash > 0 && hovered.safe_dispose_qty > 0 {
            match l {
                "en" => format!("Stash has {h_stash} (enough) · Safe to skip"),
                "zh" => format!("仓库已有 {h_stash} 个（足够）· 无需替换可跳过"),
                "ja" => format!("倉庫に{h_stash}個保有（十分）・スルー可"),
                _ => format!("창고 {h_stash}개 보유(충분) · 교체 불필요 (패스/처분 가능)"),
            }
        } else {
            match l {
                "en" => format!("Lower value than '{cand_name}' · Skip"),
                "zh" => format!("价值低于背包 '{cand_name}' · 建议跳过"),
                "ja" => format!("'{cand_name}' より低価値・スルー推奨"),
                _ => format!("가방 최저가 '{cand_name}'보다 가치 낮음 · 패스/처분 권장"),
            }
        };
        return Some(FullBagSwapVerdict {
            action: "drop_pass".into(),
            replace_item_id: None,
            replace_name_ko: None,
            replace_slot_index: None,
            merge_slot_index: None,
            mergeable_qty: 0,
            overflow_qty: 0,
            multi_stack_merge: false,
            value_delta_uncertain: false,
            net_value_delta: delta,
            label_ko: stash_msg,
            color_hex: "#94A3B8".into(),
        });
    }

    if bag_has_any {
        if h_rank >= 58 {
            let lbl = match l {
                "en" => "Bag holds protected items only · Decide manually",
                "zh" => "背包全是保护/必需品 · 请手动斟酌替换",
                "ja" => "バッグ内は保護品のみ・手動判断してください",
                _ => "가방에 보호·필수품만 있어 자동 교체 보류 (직접 판단)",
            };
            return Some(FullBagSwapVerdict {
                action: "no_safe_swap".into(),
                replace_item_id: None,
                replace_name_ko: None,
                replace_slot_index: None,
                merge_slot_index: None,
                mergeable_qty: 0,
                overflow_qty: 0,
                multi_stack_merge: false,
                value_delta_uncertain: false,
                net_value_delta: 0,
                label_ko: lbl.into(),
                color_hex: "#FBBF24".into(),
            });
        }
        let lbl = if h_stash > 0 {
            match l {
                "en" => format!("Stash has {h_stash} · Keep bag protected items (Skip)"),
                "zh" => format!("仓库已有 {h_stash} 个 · 保留背包保护品（建议跳过）"),
                "ja" => format!("倉庫に{h_stash}個保有・バッグ保護品を維持（スルー）"),
                _ => format!("창고 {h_stash}개 보유 · 가방 보호품 유지(패스 권장)"),
            }
        } else {
            match l {
                "en" => "Keep bag items · Loot only if free space".into(),
                "zh" => "保留背包保护品 · 仅在有空位时拾取".into(),
                "ja" => "バッグ保護品を維持・空きがある場合のみ回収".into(),
                _ => "가방 보호품 유지 · 여유 칸 있을 때만 획득".into(),
            }
        };
        return Some(FullBagSwapVerdict {
            action: "drop_pass".into(),
            replace_item_id: None,
            replace_name_ko: None,
            replace_slot_index: None,
            merge_slot_index: None,
            mergeable_qty: 0,
            overflow_qty: 0,
            multi_stack_merge: false,
            value_delta_uncertain: false,
            net_value_delta: 0,
            label_ko: lbl,
            color_hex: "#94A3B8".into(),
        });
    }

    if h_stash > 0
        && hovered.active_quest_missing == 0
        && hovered.future_quest_missing == 0
        && !hovered.is_cosmetic_needed
        && !hovered.is_profession_needed
        && !hovered.locked
        && hovered.safe_dispose_qty > 0
    {
        let lbl = match l {
            "en" => format!(
                "Stash has {h_stash} (enough · {} surplus to sell)",
                hovered.safe_dispose_qty
            ),
            "zh" => format!(
                "仓库已记录 {h_stash} 个（足够 · 盈余 {} 个可卖）",
                hovered.safe_dispose_qty
            ),
            "ja" => format!(
                "倉庫{h_stash}個記憶中（十分・余剰{}個売却可）",
                hovered.safe_dispose_qty
            ),
            _ => format!(
                "창고 {h_stash}개 기억 중 · 필요분 충족 (잉여 {}개 판매/정리 가능)",
                hovered.safe_dispose_qty
            ),
        };
        return Some(FullBagSwapVerdict {
            action: "drop_pass".into(),
            replace_item_id: None,
            replace_name_ko: None,
            replace_slot_index: None,
            merge_slot_index: None,
            mergeable_qty: 0,
            overflow_qty: 0,
            multi_stack_merge: false,
            value_delta_uncertain: false,
            net_value_delta: 0,
            label_ko: lbl,
            color_hex: "#94A3B8".into(),
        });
    }
    None
}

#[cfg(test)]
mod i18n_tests {
    use super::*;
    use crate::game_pack::GameSpec;

    #[test]
    fn test_four_language_badges_hover_verdicts_and_currency_option_a() {
        // Verify Option A badge mapping across KO / EN / ZH / JA
        assert_eq!(localize_tier_badge("quest_essential", "ko"), "Q!");
        assert_eq!(localize_tier_badge("quest_essential", "en"), "Q!");
        assert_eq!(localize_tier_badge("quest_ready", "en"), "OK");
        assert_eq!(localize_tier_badge("quest_ready", "zh"), "交");
        assert_eq!(localize_tier_badge("quest_ready", "ja"), "済");
        assert_eq!(localize_tier_badge("protected", "en"), "LK");
        assert_eq!(localize_tier_badge("future_quest", "ko"), "미");
        assert_eq!(localize_tier_badge("future_quest", "en"), "F");
        assert_eq!(localize_tier_badge("future_quest", "zh"), "后");
        assert_eq!(localize_tier_badge("future_quest", "ja"), "後");
        assert_eq!(localize_tier_badge("valuable", "ko"), "₩");
        assert_eq!(localize_tier_badge("valuable", "en"), "$");
        assert_eq!(localize_tier_badge("valuable", "zh"), "¥");
        assert_eq!(localize_tier_badge("valuable", "ja"), "¥");
        assert_eq!(localize_tier_badge("cosmetic", "en"), "S");
        assert_eq!(localize_tier_badge("cosmetic", "zh"), "皮");
        assert_eq!(localize_tier_badge("cosmetic", "ja"), "外");
        assert_eq!(localize_tier_badge("profession", "en"), "P");
        assert_eq!(localize_tier_badge("profession", "zh"), "职");
        assert_eq!(localize_tier_badge("profession", "ja"), "職");

        // Verify Option A copper currency formatting & non-copper game preservation
        let spec_copper: GameSpec = serde_json::from_str(
            r#"{"game_id":"test_a","display_name":"Test A","currency":{"base_unit_name":"copper","base_unit_symbol":"동"}}"#,
        )
        .unwrap();
        assert_eq!(spec_copper.format_currency_lang(1250, "ko"), "1,250동");
        assert_eq!(spec_copper.format_currency_lang(1250, "en"), "1,250c");
        assert_eq!(spec_copper.format_currency_lang(1250, "zh"), "1,250铜");
        assert_eq!(spec_copper.format_currency_lang(1250, "ja"), "1,250銅");

        let spec_ruble: GameSpec = serde_json::from_str(
            r#"{"game_id":"test_b","display_name":"Test B","currency":{"base_unit_name":"ruble","base_unit_symbol":"₽"}}"#,
        )
        .unwrap();
        assert_eq!(spec_ruble.format_currency_lang(1250, "en"), "1,250₽");

        // Verify declarative 3-tier currency math (100동=1실, 100실=1금) & per-tier colored spans across 4 languages
        let spec_tiered: GameSpec = serde_json::from_str(
            r##"{
                "game_id":"test_tiered",
                "display_name":"Test Tiered",
                "currency":{
                    "base_unit_name":"copper",
                    "base_unit_symbol":"동",
                    "tiered_display":true,
                    "tiers":[
                        {"id":"gold","divisor":10000,"color_hex":"#FFD24D","symbols":{"ko":"금","en":"g","zh":"金","ja":"金"}},
                        {"id":"silver","divisor":100,"color_hex":"#DCE6F2","symbols":{"ko":"실","en":"s","zh":"银","ja":"銀"}},
                        {"id":"copper","divisor":1,"color_hex":"#E08B58","symbols":{"ko":"동","en":"c","zh":"铜","ja":"銅"}}
                    ]
                }
            }"##,
        )
        .unwrap();
        assert_eq!(spec_tiered.format_currency_lang(0, "ko"), "0동");
        assert_eq!(spec_tiered.format_currency_lang(85, "ko"), "85동");
        assert_eq!(spec_tiered.format_currency_lang(100, "ko"), "1실");
        assert_eq!(spec_tiered.format_currency_lang(120, "ko"), "1실 20동");
        assert_eq!(spec_tiered.format_currency_lang(1250, "ko"), "12실 50동");
        assert_eq!(spec_tiered.format_currency_lang(10000, "ko"), "1금");
        assert_eq!(spec_tiered.format_currency_lang(10005, "ko"), "1금 5동");
        assert_eq!(spec_tiered.format_currency_lang(10500, "ko"), "1금 5실");
        assert_eq!(spec_tiered.format_currency_lang(12345, "ko"), "1금 23실 45동");
        assert_eq!(spec_tiered.format_currency_lang(-250, "ko"), "-2실 50동");
        assert_eq!(spec_tiered.format_currency_lang(12345, "en"), "1g 23s 45c");
        assert_eq!(spec_tiered.format_currency_lang(12345, "zh"), "1金 23银 45铜");
        assert_eq!(spec_tiered.format_currency_lang(12345, "ja"), "1金 23銀 45銅");

        let spans_ko = spec_tiered.currency.tokenize_colored_spans(
            "단가 1금 23실 45동 · 칸당 6금 17실 25동(×5) · 제1실습실 · 1금고",
            "ko",
        );
        let colored_ko: Vec<(&str, &str)> = spans_ko
            .iter()
            .filter_map(|s| s.color_hex.as_deref().map(|c| (s.text.as_str(), c)))
            .collect();
        assert_eq!(
            colored_ko,
            vec![
                ("1금", "#FFD24D"),
                ("23실", "#DCE6F2"),
                ("45동", "#E08B58"),
                ("6금", "#FFD24D"),
                ("17실", "#DCE6F2"),
                ("25동", "#E08B58"),
            ],
            "must colorize every gold/silver/copper denomination while ignoring non-currency words like 제1실습실 / 1금고"
        );

        let spans_en = spec_tiered.currency.tokenize_colored_spans(
            "Price 1g 23s 45c/slot · Bag 0 slots · 100ms · MP5s",
            "en",
        );
        let colored_en: Vec<(&str, &str)> = spans_en
            .iter()
            .filter_map(|s| s.color_hex.as_deref().map(|c| (s.text.as_str(), c)))
            .collect();
        assert_eq!(
            colored_en,
            vec![("1g", "#FFD24D"), ("23s", "#DCE6F2"), ("45c", "#E08B58")],
            "must colorize 1g/23s/45c while ignoring 0 slots, 100ms, MP5s"
        );

        let spans_ja = spec_tiered.currency.tokenize_colored_spans(
            "単価 2金 5銀 90銅 · 1金庫",
            "ja",
        );
        let colored_ja: Vec<(&str, &str)> = spans_ja
            .iter()
            .filter_map(|s| s.color_hex.as_deref().map(|c| (s.text.as_str(), c)))
            .collect();
        assert_eq!(
            colored_ja,
            vec![("2金", "#FFD24D"), ("5銀", "#DCE6F2"), ("90銅", "#E08B58")],
            "must colorize 2金/5銀/90銅 while ignoring 1金庫 (Safe Pocket)"
        );

        assert_eq!(spec_tiered.currency.parse_amount_from_text("기준가 18실 1스택"), Some(1800));
        assert_eq!(spec_tiered.currency.parse_amount_from_text("1금 50실 25동"), Some(15025));
        assert_eq!(spec_tiered.currency.parse_amount_from_text("2,600동"), Some(2600));

        // Verify localized hover card verdict & swap wording
        let ev = evaluate_item(EvalInput {
            item_id: "ID_Test_Egg",
            name_ko: "신선한 달걀",
            category: "Provisions",
            base_price: 250,
            best_trader_price: None,
            stash_qty: Some(1),
            bag_qty: Some(0),
            safe_pocket_qty: 0,
            locked: false,
            personal_target: None,
            recipe_known: false,
            active_quests: vec![],
            active_unknown: false,
            future_quests: vec![("메인 · 스토리 (Future Step)".into(), 4)],
            cosmetic_need_qty: 0,
            cosmetic_blueprint: false,
            cosmetic_note: String::new(),
            profession_need: false,
            profession_note: String::new(),
            protect_prof_mats: true,
            high_price: 500,
            ..Default::default()
        });
        let (b_en, h_en, d_en) = localize_hover_verdict(&ev, "Fresh Egg", "en");
        assert_eq!(b_en, "F");
        assert!(h_en.contains("Fresh Egg") && h_en.contains("Future Quest (+3)"));
        assert!(d_en.contains("Future Step"));

        let (b_zh, h_zh, _) = localize_hover_verdict(&ev, "Fresh Egg", "zh");
        assert_eq!(b_zh, "后");
        assert!(h_zh.contains("后续任务"));

        let (b_ja, h_ja, _) = localize_hover_verdict(&ev, "Fresh Egg", "ja");
        assert_eq!(b_ja, "後");
        assert!(h_ja.contains("今後クエスト"));
    }

    #[test]
    fn test_live_bag_swap_works_with_zero_stash_and_stack_values() {
        let mk_eval = |id: &str, ko: &str, price: i64, q_req: Option<i64>| -> ItemEvaluation {
            let qs = if let Some(rq) = q_req {
                vec![QuestNeedDetail {
                    quest_id: "[일간] 테스트".into(),
                    title_ko: "테스트".into(),
                    status: "in_progress".into(),
                    required_qty: rq,
                    submitted_qty: 0,
                    remaining_need: rq,
                }]
            } else {
                Vec::new()
            };
            evaluate_item(EvalInput {
                item_id: id,
                name_ko: ko,
                category: "Materials",
                base_price: price,
                best_trader_price: None,
                stash_qty: None, // Clean PC: NEVER scanned stash!
                bag_qty: None,
                safe_pocket_qty: 0,
                locked: false,
                personal_target: None,
                recipe_known: false,
                active_quests: qs,
                active_unknown: false,
                future_quests: Vec::new(),
                cosmetic_need_qty: 0,
                cosmetic_blueprint: false,
                cosmetic_note: String::new(),
                profession_need: false,
                profession_note: String::new(),
                protect_prof_mats: true,
                high_price: 1000,
                ..Default::default()
            })
        };

        let ev_cheap = mk_eval("ID_Scrap", "고철", 50, None);
        let ev_stack_herbs = mk_eval("ID_Herb", "약초", 40, None); // x5 stack = 200c > 50c!
        let ev_good = mk_eval("ID_Gold", "금괴", 600, None);
        let ev_quest = mk_eval("ID_QuestItem", "임무품", 10, Some(2));
        let mut evals = std::collections::HashMap::new();
        for e in [&ev_cheap, &ev_stack_herbs, &ev_good, &ev_quest] {
            evals.insert(e.item_id.clone(), e.clone());
        }
        let names: std::collections::HashMap<String, String> = [
            ("ID_Scrap".into(), "고철".into()),
            ("ID_Herb".into(), "약초".into()),
            ("ID_Gold".into(), "금괴".into()),
            ("ID_QuestItem".into(), "임무품".into()),
        ]
        .into_iter()
        .collect();

        // Full 18/18 live bag with 1x 고철(50동) and 5x 약초(200동): hovering 금괴(600동) must drop 고철(50동), NOT 약초(200동)!
        let bag_full = LiveBagContext {
            capacity: 18,
            used: 18,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 1,
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_Herb", 5, 10, false),
                LiveBagSlotInput::identified(1, "ID_Scrap", 1, 5, false),
            ],
        };
        let sv = evaluate_live_bag_swap_lang(&ev_good, &bag_full, &evals, &names, |v| format!("{v}동"), "ko")
            .expect("swap verdict");
        assert_eq!(sv.action, "swap");
        assert_eq!(sv.replace_item_id.as_deref(), Some("ID_Scrap"));
        assert_eq!(sv.replace_slot_index, Some(1));
        assert_eq!(sv.net_value_delta, 550);

        // Hovering 약초 while bag already has 5/10 약초 -> stack merge (0 extra slots!) even when 18/18 full!
        let sv_stack = evaluate_live_bag_swap_lang(&ev_stack_herbs, &bag_full, &evals, &names, |v| format!("{v}동"), "ko")
            .expect("stack verdict");
        assert_eq!(sv_stack.action, "stack");
        assert_eq!(sv_stack.merge_slot_index, Some(0));

        // Hovering 퀘스트 임무품 (only 10동!) -> still beats 고철(50동) by quest priority!
        let sv_q = evaluate_live_bag_swap_lang(&ev_quest, &bag_full, &evals, &names, |v| format!("{v}동"), "ko")
            .expect("quest swap verdict");
        assert_eq!(sv_q.action, "swap");
        assert_eq!(sv_q.replace_item_id.as_deref(), Some("ID_Scrap"));

        // Hovering 고철 INSIDE the live bag -> flagged as #1 drop candidate!
        let bag_inside = LiveBagContext {
            capacity: 18,
            used: 18,
            hovered_in_bag: true,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 5,
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_Herb", 5, 10, false),
                LiveBagSlotInput::identified(1, "ID_Scrap", 1, 5, true),
            ],
        };
        let sv_drop = evaluate_live_bag_swap_lang(&ev_cheap, &bag_inside, &evals, &names, |v| format!("{v}동"), "ko")
            .expect("drop candidate");
        assert_eq!(sv_drop.action, "drop_candidate");
    }

    #[test]
    fn test_v4817_focus_mode_slot_index_duplicate_stacks_and_quest_ready_residual_guard() {
        let mk_eval_full = |id: &str,
                            ko: &str,
                            price: i64,
                            stash_q: Option<i64>,
                            bag_q: Option<i64>,
                            locked: bool,
                            q_req: Option<i64>,
                            q_unk: bool,
                            fut_req: i64|
         -> ItemEvaluation {
            let qs = if let Some(rq) = q_req {
                vec![QuestNeedDetail {
                    quest_id: "Q_Active".into(),
                    title_ko: "[일일] [일일] 조용한 친구".into(),
                    status: "in_progress".into(),
                    required_qty: rq,
                    submitted_qty: 0,
                    remaining_need: rq,
                }]
            } else {
                Vec::new()
            };
            let fqs = if fut_req > 0 {
                vec![("후속 의뢰".into(), fut_req)]
            } else {
                Vec::new()
            };
            evaluate_item(EvalInput {
                item_id: id,
                name_ko: ko,
                category: "Materials",
                base_price: price,
                best_trader_price: None,
                stash_qty: stash_q,
                bag_qty: bag_q,
                safe_pocket_qty: 0,
                locked,
                personal_target: None,
                recipe_known: false,
                active_quests: qs,
                active_unknown: q_unk,
                future_quests: fqs,
                cosmetic_need_qty: 0,
                cosmetic_blueprint: false,
                cosmetic_note: String::new(),
                profession_need: false,
                profession_note: String::new(),
                protect_prof_mats: true,
                high_price: 500,
                ..Default::default()
            })
        };

        let ev_cloth = mk_eval_full("ID_Cloth", "낡은 천", 40, Some(0), Some(7), false, None, false, 0);
        let ev_low = mk_eval_full("ID_Pebble", "자갈", 15, Some(0), Some(0), false, None, false, 0);
        let ev_flour_need =
            mk_eval_full("ID_Flour", "밀가루", 120, Some(3), Some(1), false, Some(6), false, 0);
        let ev_ready_tight =
            mk_eval_full("ID_ReadyTight", "필수 보급품", 80, Some(2), Some(4), false, Some(6), false, 0);
        let ev_ready_surplus =
            mk_eval_full("ID_ReadySurplus", "여유 보급품", 35, Some(6), Some(2), false, Some(6), false, 0);
        let ev_uncertain =
            mk_eval_full("ID_Unk", "미확인 재료", 90, None, Some(1), false, Some(3), true, 0);
        let ev_locked =
            mk_eval_full("ID_Locked", "잠금 유물", 30, Some(0), Some(1), true, None, false, 0);
        let ev_future =
            mk_eval_full("ID_Future", "예비 광석", 110, Some(0), Some(0), false, None, false, 3);

        assert_eq!(ev_ready_tight.tier, "quest_ready");
        assert_eq!(ev_ready_tight.protected_qty, 6);

        let mut evals = std::collections::HashMap::new();
        for e in [
            &ev_cloth,
            &ev_low,
            &ev_flour_need,
            &ev_ready_tight,
            &ev_ready_surplus,
            &ev_uncertain,
            &ev_locked,
            &ev_future,
        ] {
            evals.insert(e.item_id.clone(), e.clone());
        }
        let names: std::collections::HashMap<String, String> = [
            ("ID_Cloth".into(), "낡은 천".into()),
            ("ID_Pebble".into(), "자갈".into()),
            ("ID_Flour".into(), "밀가루".into()),
            ("ID_ReadyTight".into(), "필수 보급품".into()),
            ("ID_ReadySurplus".into(), "여유 보급품".into()),
            ("ID_Unk".into(), "미확인 재료".into()),
            ("ID_Locked".into(), "잠금 유물".into()),
            ("ID_Future".into(), "예비 광석".into()),
        ]
        .into_iter()
        .collect();

        // 1) Duplicate item across multiple slots (`낡은 천 ×5` at slot 3 = 200동 vs `낡은 천 ×2` at slot 11 = 80동):
        //    MUST select structured `slot_index == 11` (the exact 2-stack slot, zero string parsing!).
        let bag_dup = LiveBagContext {
            capacity: 20,
            used: 20,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 5,
            slots: vec![
                LiveBagSlotInput::identified(3, "ID_Cloth", 5, 10, false),
                LiveBagSlotInput::identified(7, "ID_ReadyTight", 4, 10, false),
                LiveBagSlotInput::identified(11, "ID_Cloth", 2, 10, false),
            ],
        };
        let sv_dup = evaluate_live_bag_swap_lang(&ev_flour_need, &bag_dup, &evals, &names, |v| format!("₩{v}"), "ko")
            .expect("swap verdict");
        assert_eq!(sv_dup.action, "swap");
        assert_eq!(sv_dup.replace_slot_index, Some(11));
        assert_eq!(sv_dup.net_value_delta, 120 - 80);

        // 2) Full bag + external lower-value item (`자갈` 15동 vs lowest bag `낡은 천 ×2` 80동) -> `drop_pass` (`패스`)
        let sv_pass = evaluate_live_bag_swap_lang(&ev_low, &bag_dup, &evals, &names, |v| format!("₩{v}"), "ko")
            .expect("pass verdict");
        assert_eq!(sv_pass.action, "drop_pass");
        assert_eq!(sv_pass.replace_slot_index, None);

        // 3) Critical Fail-Safe: `quest_ready` stack in bag (`stash=2` + `bag=4` = `6/6`), `locked`, and `quest_uncertain`
        //    MUST ALL be protected -> hovering external quest item yields `no_safe_swap` (`보류`), NEVER swapping `quest_ready`!
        let bag_all_protected = LiveBagContext {
            capacity: 20,
            used: 20,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 5,
            slots: vec![
                LiveBagSlotInput::identified(2, "ID_ReadyTight", 4, 10, false),
                LiveBagSlotInput::identified(5, "ID_Locked", 1, 1, false),
                LiveBagSlotInput::identified(9, "ID_Unk", 1, 5, false),
            ],
        };
        let sv_hold = evaluate_live_bag_swap_lang(
            &ev_flour_need,
            &bag_all_protected,
            &evals,
            &names,
            |v| format!("₩{v}"),
            "ko",
        )
        .expect("no_safe_swap verdict");
        assert_eq!(sv_hold.action, "no_safe_swap");
        assert_eq!(sv_hold.replace_slot_index, None);

        // Whereas if stash ALREADY holds 6/6 (`ID_ReadySurplus` stash=6, bag slot 8 = 2 -> residual 6 >= 6),
        // slot 8 IS safely swappable!
        let bag_with_surplus = LiveBagContext {
            capacity: 20,
            used: 20,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 5,
            slots: vec![
                LiveBagSlotInput::identified(2, "ID_ReadyTight", 4, 10, false),
                LiveBagSlotInput::identified(8, "ID_ReadySurplus", 2, 10, false),
            ],
        };
        let sv_surplus = evaluate_live_bag_swap_lang(
            &ev_flour_need,
            &bag_with_surplus,
            &evals,
            &names,
            |v| format!("₩{v}"),
            "ko",
        )
        .expect("surplus swap verdict");
        assert_eq!(sv_surplus.action, "swap");
        assert_eq!(sv_surplus.replace_slot_index, Some(8));

        // 4) Redundant prefix deduplication (`[일일] [일일] 조용한 친구 ...` -> `조용한 친구 ...`)
        assert_eq!(
            strip_redundant_quest_prefixes("[일일] [일일] 조용한 친구 · 북쪽 숲"),
            "조용한 친구 · 북쪽 숲"
        );
        assert_eq!(
            strip_redundant_quest_prefixes("[Daily][Daily] Quiet Friend"),
            "Quiet Friend"
        );
        assert_eq!(
            strip_redundant_quest_prefixes("◆1 [주간] [반복] 순찰 임무"),
            "순찰 임무"
        );

        // 5) Compact 1~2 line hover card formatting across KO/EN/ZH/JA (zero redundant item name!)
        let c_norm = format_compact_hover_card(
            &ev_cloth,
            "₩40",
            None,
            false,
            false,
            false,
            |v| format!("₩{v}"),
            "ko",
        );
        assert!(!c_norm.line1.contains("낡은 천"), "Compact card must not repeat game tooltip item name");
        assert!(c_norm.line1.contains("₩40") && c_norm.line1.contains("창고 0") && c_norm.line1.contains("가방 7"));
        assert!(c_norm.line2.is_none());

        let c_focus_ko = format_compact_hover_card(
            &ev_flour_need,
            "₩120",
            Some(&sv_dup),
            true,
            false,
            false,
            |v| format!("₩{v}"),
            "ko",
        );
        assert!(c_focus_ko.line1.contains("획득 +2 필요") && c_focus_ko.line1.contains("₩120"));
        assert_eq!(c_focus_ko.line2.as_deref(), Some("⇄ 교체 → 낡은 천 · +₩40"));

        let c_focus_en = format_compact_hover_card(
            &ev_flour_need,
            "120c",
            Some(&sv_dup),
            true,
            false,
            false,
            |v| format!("{v}c"),
            "en",
        );
        assert!(c_focus_en.line1.contains("Loot +2 needed"));
        assert_eq!(c_focus_en.line2.as_deref(), Some("⇄ Swap → 낡은 천 · +40c"));

        let c_pass_ko = format_compact_hover_card(
            &ev_low,
            "₩15",
            Some(&sv_pass),
            true,
            false,
            false,
            |v| format!("₩{v}"),
            "ko",
        );
        assert!(c_pass_ko.line1.contains("패스") && c_pass_ko.line2.is_none());

        let c_hold_ko = format_compact_hover_card(
            &ev_flour_need,
            "₩120",
            Some(&sv_hold),
            true,
            false,
            false,
            |v| format!("₩{v}"),
            "ko",
        );
        assert!(c_hold_ko.line2.as_deref().unwrap_or("").contains("보류 · 교체 가능한 아이템 없음"));

        let c_unk_ja = format_compact_hover_card(
            &ev_uncertain,
            "90銅",
            None,
            false,
            false,
            false,
            |v| format!("{v}銅"),
            "ja",
        );
        assert!(c_unk_ja.line1.contains("数量確認必要") && c_unk_ja.line1.contains("処分保留"));

        let c_fut_zh = format_compact_hover_card(
            &ev_future,
            "110铜",
            None,
            false,
            false,
            false,
            |v| format!("{v}铜"),
            "zh",
        );
        assert!(c_fut_zh.line1.contains("后续需 3个"));
    }

    #[test]
    fn test_v4818_repro_unscanned_stash_partial_stack_and_multistack_bugs() {
        // Pre-fix reproduction test verifying exact v4.8.17 failure modes on T01, T17, T18:
        let ev_unscanned_quest = evaluate_item(EvalInput {
            item_id: "ID_QuestGrain",
            name_ko: "밀가루",
            category: "Provisions",
            base_price: 120,
            best_trader_price: None,
            stash_qty: None, // T01: User NEVER scanned stash!
            bag_qty: Some(1), // Live bag has 1/4
            safe_pocket_qty: 0,
            locked: false,
            personal_target: None,
            recipe_known: false,
            active_quests: vec![QuestNeedDetail {
                quest_id: "Q_Main".into(),
                title_ko: "보급".into(),
                status: "in_progress".into(),
                required_qty: 4,
                submitted_qty: 0,
                remaining_need: 4,
            }],
            active_unknown: false,
            future_quests: Vec::new(),
            cosmetic_need_qty: 0,
            cosmetic_blueprint: false,
            cosmetic_note: String::new(),
            profession_need: false,
            profession_note: String::new(),
            protect_prof_mats: true,
            high_price: 500,
            ..Default::default()
        });
        // T01: Must recommend acquiring +3 (`quest_essential`), NOT block as `quest_uncertain`!
        assert_eq!(ev_unscanned_quest.tier, "quest_essential", "T01 failed: unscanned stash degraded active shortage to {}", ev_unscanned_quest.tier);
    }

    #[test]
    fn test_v4818_repro_t17_t18_stack_merge_bugs() {
        // T17 & T18: Stack capacity & best target stack selection
        let ev_herb = evaluate_item(EvalInput {
            item_id: "ID_Herb",
            name_ko: "약초",
            category: "Materials",
            base_price: 100,
            best_trader_price: None,
            stash_qty: None,
            bag_qty: None,
            safe_pocket_qty: 0,
            locked: false,
            personal_target: None,
            recipe_known: false,
            active_quests: Vec::new(),
            active_unknown: false,
            future_quests: Vec::new(),
            cosmetic_need_qty: 0,
            cosmetic_blueprint: false,
            cosmetic_note: String::new(),
            profession_need: false,
            profession_note: String::new(),
            protect_prof_mats: true,
            high_price: 500,
            ..Default::default()
        });
        let mut evals = std::collections::HashMap::new();
        evals.insert("ID_Herb".into(), ev_herb.clone());
        let names: std::collections::HashMap<String, String> = [("ID_Herb".into(), "약초".into())].into_iter().collect();

        // T18 (Example 3): Slot 0 has 9/10 (cap 1), Slot 1 has 5/10 (cap 5), hovered_qty = 3 -> MUST pick Slot 1!
        let bag_t18 = LiveBagContext {
            capacity: 2,
            used: 2,
            hovered_in_bag: false,
            hovered_qty: 3,
            hovered_qty_uncertain: false,
            hovered_max_stack: 10,
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_Herb", 9, 10, false),
                LiveBagSlotInput::identified(1, "ID_Herb", 5, 10, false),
            ],
        };
        let sv_t18 = evaluate_live_bag_swap_lang(&ev_herb, &bag_t18, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_t18.action, "stack");
        assert_eq!(sv_t18.merge_slot_index, Some(1), "T18 failed: picked {:?} instead of full-fit slot 1", sv_t18.merge_slot_index);
        assert_eq!(sv_t18.mergeable_qty, 3);
        assert_eq!(sv_t18.overflow_qty, 0);
        assert!(!sv_t18.multi_stack_merge);

        // T18 (Example 2): Slot 0 has 9/10 (cap 1), Slot 1 has 7/10 (cap 3), hovered_qty = 4, free = 0 -> total cap 4!
        let bag_t18_split = LiveBagContext {
            capacity: 2,
            used: 2,
            hovered_in_bag: false,
            hovered_qty: 4,
            hovered_qty_uncertain: false,
            hovered_max_stack: 10,
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_Herb", 9, 10, false),
                LiveBagSlotInput::identified(1, "ID_Herb", 7, 10, false),
            ],
        };
        let sv_t18_split = evaluate_live_bag_swap_lang(&ev_herb, &bag_t18_split, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_t18_split.action, "stack");
        assert!(sv_t18_split.multi_stack_merge);
        assert_eq!(sv_t18_split.merge_slot_index, Some(1), "Should highlight largest-room partial stack first");
        assert_eq!(sv_t18_split.mergeable_qty, 4);
        assert_eq!(sv_t18_split.overflow_qty, 0);
        assert_eq!(sv_t18_split.net_value_delta, 400);

        // T17 (Example 1): Slot 0 has 9/10 (cap 1), hovered_qty = 3, free = 0 -> only 1 unit fits (economic gain = 100, NOT 300!)
        let bag_t17 = LiveBagContext {
            capacity: 1,
            used: 1,
            hovered_in_bag: false,
            hovered_qty: 3,
            hovered_qty_uncertain: false,
            hovered_max_stack: 10,
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_Herb", 9, 10, false),
            ],
        };
        let sv_t17 = evaluate_live_bag_swap_lang(&ev_herb, &bag_t17, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_t17.action, "stack_partial");
        assert_eq!(sv_t17.mergeable_qty, 1);
        assert_eq!(sv_t17.overflow_qty, 2);
        assert_eq!(sv_t17.net_value_delta, 100, "T17 failed: over-counted partial stack economic gain as {}", sv_t17.net_value_delta);
        assert!(sv_t17.label_ko.contains("1개 합치기 가능") && sv_t17.label_ko.contains("2개 공간 부족"));
    }

    #[test]
    fn test_v4818_t01_to_t08_and_t19_live_bag_first_and_uncertainty_safety() {
        let active_q = |req: i64| -> Vec<QuestNeedDetail> {
            vec![QuestNeedDetail {
                quest_id: "Q_Main".into(),
                title_ko: "보급 의뢰".into(),
                status: "in_progress".into(),
                required_qty: req,
                submitted_qty: 0,
                remaining_need: req,
            }]
        };

        // T01: Unscanned stash (`None`) + live bag quest shortage (`1/4`) -> normal acquire recommendation (`quest_essential`, `+3`)
        let ev_t01 = evaluate_item_with_trust(
            EvalInput {
                item_id: "ID_Grain",
                name_ko: "곡물",
                category: "Provisions",
                base_price: 120,
                best_trader_price: None,
                stash_qty: None,
                bag_qty: Some(1),
                safe_pocket_qty: 0,
                locked: false,
                personal_target: None,
                recipe_known: false,
                active_quests: active_q(4),
                active_unknown: false,
                future_quests: Vec::new(),
                cosmetic_need_qty: 0,
                cosmetic_blueprint: false,
                cosmetic_note: String::new(),
                profession_need: false,
                profession_note: String::new(),
                protect_prof_mats: true,
                high_price: 500,
                ..Default::default()
            },
            StockTrustContext {
                mode: EvaluationMode::RaidLiveBagFirst,
                stash_confidence: StockConfidence::Unscanned,
                bag_confidence: StockConfidence::LiveRecognized,
                safe_pocket_confidence: StockConfidence::TrustedRecentSync,
                last_stash_sync_at: None,
            },
        );
        assert_eq!(ev_t01.tier, "quest_essential");
        assert_eq!(ev_t01.active_quest_missing, 3);
        assert!(!ev_t01.active_quest_unknown);
        let c_t01 = format_compact_hover_card(&ev_t01, "₩120", None, false, false, false, |v| format!("₩{v}"), "ko");
        assert!(c_t01.line1.contains("획득 +3 필요"));

        // T02: Stale stash record claims `6` (>= 4), but live bag only has `1` -> MUST keep raid acquire recommendation (`+3`) & protect live bag!
        let ev_t02 = evaluate_item_with_trust(
            EvalInput {
                item_id: "ID_Grain",
                name_ko: "곡물",
                category: "Provisions",
                base_price: 120,
                best_trader_price: None,
                stash_qty: Some(6),
                bag_qty: Some(1),
                safe_pocket_qty: 0,
                locked: false,
                personal_target: None,
                recipe_known: false,
                active_quests: active_q(4),
                active_unknown: false,
                future_quests: Vec::new(),
                cosmetic_need_qty: 0,
                cosmetic_blueprint: false,
                cosmetic_note: String::new(),
                profession_need: false,
                profession_note: String::new(),
                protect_prof_mats: true,
                high_price: 500,
                ..Default::default()
            },
            StockTrustContext {
                mode: EvaluationMode::RaidLiveBagFirst,
                stash_confidence: StockConfidence::StaleSyncRecord,
                bag_confidence: StockConfidence::LiveRecognized,
                safe_pocket_confidence: StockConfidence::TrustedRecentSync,
                last_stash_sync_at: Some("2026-12-28 19:00:00".into()),
            },
        );
        assert_eq!(ev_t02.tier, "quest_essential");
        assert_eq!(ev_t02.active_quest_missing, 3);
        assert_eq!(ev_t02.stash_qty, None, "Raid mode must not expose stale stash as confirmed stash");
        assert_eq!(ev_t02.reference_stash_qty, Some(6), "Reference stash preserved for Alt detail card");
        assert_eq!(ev_t02.safe_dispose_qty, 0, "Stale stash must never unlock disposal");

        // T03: Trusted recent stash (`3`) + live bag (`1`) = `4/4` -> removes unnecessary acquire recommendation (`quest_ready`)
        let ev_t03 = evaluate_item_with_trust(
            EvalInput {
                item_id: "ID_Grain",
                name_ko: "곡물",
                category: "Provisions",
                base_price: 120,
                best_trader_price: None,
                stash_qty: Some(3),
                bag_qty: Some(1),
                safe_pocket_qty: 0,
                locked: false,
                personal_target: None,
                recipe_known: false,
                active_quests: active_q(4),
                active_unknown: false,
                future_quests: Vec::new(),
                cosmetic_need_qty: 0,
                cosmetic_blueprint: false,
                cosmetic_note: String::new(),
                profession_need: false,
                profession_note: String::new(),
                protect_prof_mats: true,
                high_price: 500,
                ..Default::default()
            },
            StockTrustContext {
                mode: EvaluationMode::RaidLiveBagFirst,
                stash_confidence: StockConfidence::TrustedRecentSync,
                bag_confidence: StockConfidence::LiveRecognized,
                safe_pocket_confidence: StockConfidence::TrustedRecentSync,
                last_stash_sync_at: Some("2026-12-29 15:00:00".into()),
            },
        );
        assert_eq!(ev_t03.tier, "quest_ready");
        assert_eq!(ev_t03.active_quest_missing, 0);
        let c_t03 = format_compact_hover_card(&ev_t03, "₩120", None, false, false, false, |v| format!("₩{v}"), "ko");
        assert!(c_t03.line1.contains("확보 완료 4/4"));

        // T05, T06, T07, T08, T19 in full-bag swap evaluator:
        let ev_scrap = evaluate_item(EvalInput {
            item_id: "ID_Scrap",
            name_ko: "고철",
            category: "Materials",
            base_price: 40,
            best_trader_price: None,
            stash_qty: None,
            bag_qty: Some(1),
            safe_pocket_qty: 0,
            locked: false,
            personal_target: None,
            recipe_known: false,
            active_quests: Vec::new(),
            active_unknown: false,
            future_quests: Vec::new(),
            cosmetic_need_qty: 0,
            cosmetic_blueprint: false,
            cosmetic_note: String::new(),
            profession_need: false,
            profession_note: String::new(),
            protect_prof_mats: true,
            high_price: 500,
            ..Default::default()
        });
        let ev_loot = evaluate_item(EvalInput {
            item_id: "ID_Silver",
            name_ko: "은잔",
            category: "Valuables",
            base_price: 380,
            best_trader_price: None,
            stash_qty: None,
            bag_qty: Some(0),
            safe_pocket_qty: 0,
            locked: false,
            personal_target: None,
            recipe_known: false,
            active_quests: Vec::new(),
            active_unknown: false,
            future_quests: Vec::new(),
            cosmetic_need_qty: 0,
            cosmetic_blueprint: false,
            cosmetic_note: String::new(),
            profession_need: false,
            profession_note: String::new(),
            protect_prof_mats: true,
            high_price: 300,
            ..Default::default()
        });
        let ev_q_surplus = evaluate_item_with_trust(
            EvalInput {
                item_id: "ID_Grain",
                name_ko: "곡물",
                category: "Provisions",
                base_price: 60,
                best_trader_price: None,
                stash_qty: None,
                bag_qty: Some(6), // Two stacks in live bag: 4 + 2 = 6 (req 4 -> surplus 2!)
                safe_pocket_qty: 0,
                locked: false,
                personal_target: None,
                recipe_known: false,
                active_quests: active_q(4),
                active_unknown: false,
                future_quests: Vec::new(),
                cosmetic_need_qty: 0,
                cosmetic_blueprint: false,
                cosmetic_note: String::new(),
                profession_need: false,
                profession_note: String::new(),
                protect_prof_mats: true,
                high_price: 500,
                ..Default::default()
            },
            StockTrustContext {
                mode: EvaluationMode::RaidLiveBagFirst,
                stash_confidence: StockConfidence::Unscanned,
                bag_confidence: StockConfidence::LiveRecognized,
                safe_pocket_confidence: StockConfidence::TrustedRecentSync,
                last_stash_sync_at: None,
            },
        );
        assert_eq!(ev_q_surplus.safe_dispose_qty, 2, "T08: 6 in live bag vs 4 required must yield 2 confirmed surplus");

        let mut evals = std::collections::HashMap::new();
        evals.insert("ID_Scrap".into(), ev_scrap.clone());
        evals.insert("ID_Silver".into(), ev_loot.clone());
        evals.insert("ID_Grain".into(), ev_t02.clone()); // Stale stash 6, live bag 1/4 -> protected!
        let names: std::collections::HashMap<String, String> = [
            ("ID_Scrap".into(), "고철".into()),
            ("ID_Silver".into(), "은잔".into()),
            ("ID_Grain".into(), "곡물".into()),
        ]
        .into_iter()
        .collect();

        // T05 & T06: Unscanned/stale stash + 100% full bag + Slot 0 unidentified (`?`) + Slot 1 quest item (`1/4`, stale stash=6) + Slot 2 scrap (`₩40`)
        // -> Slot 0 (`?`) excluded, Slot 1 protected (stale stash ignored!), Slot 2 recommended cleanly!
        let bag_t06 = LiveBagContext {
            capacity: 3,
            used: 3,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 1,
            slots: vec![
                LiveBagSlotInput::unidentified(0, false),
                LiveBagSlotInput::identified(1, "ID_Grain", 1, 10, false),
                LiveBagSlotInput::identified(2, "ID_Scrap", 1, 5, false),
            ],
        };
        let sv_t06 = evaluate_live_bag_swap_lang(&ev_loot, &bag_t06, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_t06.action, "swap");
        assert_eq!(sv_t06.replace_slot_index, Some(2));

        // T07: Live bag holds ONLY essential quest count (`4/4` in bag, stale stash=6 ignored) -> NEVER recommends swapping quest item!
        let bag_t07 = LiveBagContext {
            capacity: 2,
            used: 2,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 1,
            slots: vec![
                LiveBagSlotInput::unidentified(0, false),
                LiveBagSlotInput::identified(1, "ID_Grain", 4, 10, false),
            ],
        };
        let sv_t07 = evaluate_live_bag_swap_lang(&ev_loot, &bag_t07, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_ne!(sv_t07.action, "swap", "T07: must never swap essential quest count or unidentified slot");
        assert_eq!(sv_t07.replace_slot_index, None);

        // T08: Multiple stacks of quest item exceeding required 4 (`Slot 0 = 4`, `Slot 1 = 2`, total `6 > 4`)
        // -> Slot 0 (`4`) is protected (dropping it leaves `2 < 4`), while surplus Slot 1 (`2`, `₩120`) IS safely swappable for `은잔` (`₩380`)!
        let mut evals_t08 = evals.clone();
        evals_t08.insert("ID_Grain".into(), ev_q_surplus);
        let bag_t08 = LiveBagContext {
            capacity: 2,
            used: 2,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 1,
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_Grain", 4, 10, false),
                LiveBagSlotInput::identified(1, "ID_Grain", 2, 10, false),
            ],
        };
        let sv_t08 = evaluate_live_bag_swap_lang(&ev_loot, &bag_t08, &evals_t08, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_t08.action, "swap");
        assert_eq!(sv_t08.replace_slot_index, Some(1), "T08: must pick surplus stack (slot 1), preserving required 4 in slot 0");
        assert_eq!(sv_t08.net_value_delta, 380 - 120);

        // T19: Stack quantity OCR failure (`qty_uncertain`) -> blocks disposal of uncertain bag slot AND suppresses fake exact economic swap profit!
        let bag_t19_bag_unc = LiveBagContext {
            capacity: 1,
            used: 1,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 1,
            slots: vec![LiveBagSlotInput::uncertain_qty(0, "ID_Scrap", 10, false)],
        };
        let sv_t19_a = evaluate_live_bag_swap_lang(&ev_loot, &bag_t19_bag_unc, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_t19_a.action, "no_safe_swap", "T19: uncertain bag stack qty must hold disposal");
        assert!(sv_t19_a.value_delta_uncertain);

        let bag_t19_hov_unc = LiveBagContext {
            capacity: 1,
            used: 1,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: true, // Hovered external stack has unreadable digit!
            hovered_max_stack: 10,
            slots: vec![LiveBagSlotInput::identified(0, "ID_Scrap", 2, 10, false)],
        };
        let sv_t19_b = evaluate_live_bag_swap_lang(&ev_loot, &bag_t19_hov_unc, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_t19_b.action, "no_safe_swap", "T19: uncertain hovered stack qty must not emit fake exact profit swap");
        assert!(sv_t19_b.value_delta_uncertain);
        assert_eq!(sv_t19_b.net_value_delta, 0);
    }

    fn mk_target_or_lock_eval(
        item_id: &str,
        name_ko: &str,
        price: i64,
        bag_qty: i64,
        locked: bool,
        personal_target: Option<i64>,
    ) -> ItemEvaluation {
        evaluate_item_with_trust(
            EvalInput {
                item_id,
                name_ko,
                category: "Materials",
                base_price: price,
                best_trader_price: None,
                stash_qty: None,
                bag_qty: Some(bag_qty),
                safe_pocket_qty: 0,
                locked,
                personal_target,
                recipe_known: false,
                active_quests: Vec::new(),
                active_unknown: false,
                future_quests: Vec::new(),
                cosmetic_need_qty: 0,
                cosmetic_blueprint: false,
                cosmetic_note: String::new(),
                profession_need: false,
                profession_note: String::new(),
                protect_prof_mats: true,
                high_price: 500,
                ..Default::default()
            },
            StockTrustContext {
                mode: EvaluationMode::RaidLiveBagFirst,
                stash_confidence: StockConfidence::Unscanned,
                bag_confidence: StockConfidence::LiveRecognized,
                safe_pocket_confidence: StockConfidence::Unscanned,
                last_stash_sync_at: None,
            },
        )
    }

    #[test]
    fn test_t27_personal_target_5_owned_4() {
        // T27: Personal target 5, currently owned 4 -> owned 4 protected AND +1 unmet target receives acquire priority!
        let ev_t27 = mk_target_or_lock_eval("ID_Target", "목표 재료", 50, 4, false, Some(5));
        let ev_t27_locked = mk_target_or_lock_eval("ID_Target", "목표 재료", 50, 4, true, Some(5));
        let ev_scrap = mk_target_or_lock_eval("ID_Scrap", "고철", 100, 1, false, None);
        let ev_silver = mk_target_or_lock_eval("ID_Silver", "은잔", 380, 0, false, None);

        assert_eq!(ev_t27.protected_qty, 5);
        assert_eq!(ev_t27.safe_dispose_qty, 0);
        assert!(
            ev_t27_locked.headline.contains("+1"),
            "T27: locked item with unmet target 4/5 must still report +1 target shortage in headline, got: {}",
            ev_t27_locked.headline
        );

        let mut evals = std::collections::HashMap::new();
        evals.insert("ID_Target".into(), ev_t27.clone());
        evals.insert("ID_Scrap".into(), ev_scrap);
        evals.insert("ID_Silver".into(), ev_silver.clone());
        let names: std::collections::HashMap<String, String> = [
            ("ID_Target".into(), "목표 재료".into()),
            ("ID_Scrap".into(), "고철".into()),
            ("ID_Silver".into(), "은잔".into()),
        ]
        .into_iter()
        .collect();

        let full_bag = LiveBagContext {
            capacity: 2,
            used: 2,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 4, // max_stack 4 so Slot 0 (4/4) is full; external 5th unit requires swap
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_Target", 4, 4, false),
                LiveBagSlotInput::identified(1, "ID_Scrap", 1, 5, false),
            ],
        };
        // 1) Owned 4 units at Slot 0 are strictly protected when hovering valuable loot
        let sv_prot = evaluate_live_bag_swap_lang(&ev_silver, &full_bag, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_prot.action, "swap");
        assert_eq!(sv_prot.replace_slot_index, Some(1), "T27: must protect 4/5 target slot 0 and swap slot 1");

        // 2) External 5th unit (`₩50`) gets unmet-target acquire priority over `고철` (`₩100`)
        let sv_acq = evaluate_live_bag_swap_lang(&ev_t27, &full_bag, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_acq.action, "swap", "T27: unmet target 4/5 must recommend swap to acquire 5th unit");
        assert_eq!(sv_acq.replace_slot_index, Some(1));
        let card = format_compact_hover_card(&ev_t27, "₩50", Some(&sv_acq), true, false, false, |v| format!("₩{v}"), "ko");
        assert!(
            card.line1.contains("+1"),
            "T27: Focus Mode swap card must display +1 target shortage, got: {}",
            card.line1
        );
    }

    #[test]
    fn test_t28_personal_target_5_owned_5() {
        // T28: Personal target 5, currently owned 5 -> owned 5 remain protected, NO target-acquire priority for 6th external unit!
        let ev_t28 = mk_target_or_lock_eval("ID_Target", "목표 재료", 50, 5, false, Some(5));
        let ev_scrap = mk_target_or_lock_eval("ID_Scrap", "고철", 100, 1, false, None);
        let ev_silver = mk_target_or_lock_eval("ID_Silver", "은잔", 380, 0, false, None);

        assert_eq!(ev_t28.protected_qty, 5);
        assert_eq!(ev_t28.safe_dispose_qty, 0);

        let mut evals = std::collections::HashMap::new();
        evals.insert("ID_Target".into(), ev_t28.clone());
        evals.insert("ID_Scrap".into(), ev_scrap);
        evals.insert("ID_Silver".into(), ev_silver.clone());
        let names: std::collections::HashMap<String, String> = [
            ("ID_Target".into(), "목표 재료".into()),
            ("ID_Scrap".into(), "고철".into()),
            ("ID_Silver".into(), "은잔".into()),
        ]
        .into_iter()
        .collect();

        let full_bag = LiveBagContext {
            capacity: 2,
            used: 2,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 5,
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_Target", 5, 5, false),
                LiveBagSlotInput::identified(1, "ID_Scrap", 1, 5, false),
            ],
        };
        // 1) Owned 5 units remain 100% protected from disposal
        let sv_prot = evaluate_live_bag_swap_lang(&ev_silver, &full_bag, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_prot.action, "swap");
        assert_eq!(sv_prot.replace_slot_index, Some(1), "T28: must protect 5/5 target slot 0");

        // 2) External 6th unit (`₩50`) MUST NOT receive target-acquire boost against `고철` (`₩100`)!
        let sv_6th = evaluate_live_bag_swap_lang(&ev_t28, &full_bag, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(
            sv_6th.action, "drop_pass",
            "T28: already-satisfied target (5/5) must NOT recommend sacrificing ₩100 scrap for 6th ₩50 unit, got {}",
            sv_6th.action
        );
        assert_eq!(sv_6th.replace_slot_index, None);
    }

    #[test]
    fn test_t29_personal_target_5_owned_6() {
        // T29: Personal target 5, currently owned 6 -> 5 protected, ONLY 1 surplus disposable, NO target-acquire boost!
        let ev_t29 = mk_target_or_lock_eval("ID_Target", "목표 재료", 50, 6, false, Some(5));
        let ev_scrap = mk_target_or_lock_eval("ID_Scrap", "고철", 100, 1, false, None);
        let ev_silver = mk_target_or_lock_eval("ID_Silver", "은잔", 380, 0, false, None);

        assert_eq!(ev_t29.protected_qty, 5, "T29: required 5 units must stay protected");
        assert_eq!(ev_t29.safe_dispose_qty, 1, "T29: only 1 surplus unit may be disposed");
        assert!(
            ev_t29.headline.contains("목표") && !ev_t29.headline.ends_with("일반"),
            "T29: 6/5 item must retain target-protection + surplus awareness instead of generic neutral, got: {}",
            ev_t29.headline
        );

        let mut evals = std::collections::HashMap::new();
        evals.insert("ID_Target".into(), ev_t29.clone());
        evals.insert("ID_Scrap".into(), ev_scrap);
        evals.insert("ID_Silver".into(), ev_silver.clone());
        let names: std::collections::HashMap<String, String> = [
            ("ID_Target".into(), "목표 재료".into()),
            ("ID_Scrap".into(), "고철".into()),
            ("ID_Silver".into(), "은잔".into()),
        ]
        .into_iter()
        .collect();

        // Slot 0 holds 5 (protected target), Slot 1 holds 1 (surplus) -> ONLY Slot 1 may be swapped!
        let bag_split_6 = LiveBagContext {
            capacity: 2,
            used: 2,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 1,
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_Target", 5, 5, false),
                LiveBagSlotInput::identified(1, "ID_Target", 1, 5, false),
            ],
        };
        let sv_surplus = evaluate_live_bag_swap_lang(&ev_silver, &bag_split_6, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_surplus.action, "swap");
        assert_eq!(sv_surplus.replace_slot_index, Some(1), "T29: must only swap surplus 1-unit slot 1, keeping 5-unit slot 0");

        // Single stack of 6 (Slot 0 = 6/10) cannot be dropped whole without leaving 0 < 5 -> whole-slot swap holds!
        let bag_single_6 = LiveBagContext {
            capacity: 1,
            used: 1,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 1,
            slots: vec![LiveBagSlotInput::identified(0, "ID_Target", 6, 10, false)],
        };
        let sv_single = evaluate_live_bag_swap_lang(&ev_silver, &bag_single_6, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_single.action, "no_safe_swap", "T29: dropping a single 6-stack would leave 0 < 5 target");

        // External 7th unit (`₩50`) against `고철` (`₩100`) gets no target-acquire priority (`drop_pass`)
        let bag_vs_scrap = LiveBagContext {
            capacity: 3,
            used: 3,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 3,
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_Target", 3, 3, false),
                LiveBagSlotInput::identified(1, "ID_Target", 3, 3, false),
                LiveBagSlotInput::identified(2, "ID_Scrap", 1, 5, false),
            ],
        };
        let sv_7th = evaluate_live_bag_swap_lang(&ev_t29, &bag_vs_scrap, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_7th.action, "drop_pass");
    }

    #[test]
    fn test_t31_safe_pocket_quantity_ocr_failure() {
        // T31: Safe pocket item recognized, but stack quantity OCR failed (`QuantityUncertain`):
        // 1) Uncertainty state MUST be preserved on `ItemEvaluation` (`safe_pocket_confidence == "QuantityUncertain"`),
        // 2) Must NOT suppress active quest acquire recommendation,
        // 3) Must NOT unlock disposal of required items in live bag!
        let ev_t31 = evaluate_item_with_trust(
            EvalInput {
                item_id: "ID_Q_Herb",
                name_ko: "약초",
                category: "Provisions",
                base_price: 80,
                best_trader_price: None,
                stash_qty: None,
                bag_qty: Some(2),
                safe_pocket_qty: 3, // Unreliable OCR read with `QuantityUncertain`
                locked: false,
                personal_target: None,
                recipe_known: false,
                active_quests: vec![QuestNeedDetail {
                    quest_id: "Q_Herb".into(),
                    title_ko: "약초 채집".into(),
                    status: "in_progress".into(),
                    required_qty: 3,
                    submitted_qty: 0,
                    remaining_need: 3,
                }],
                active_unknown: false,
                future_quests: Vec::new(),
                cosmetic_need_qty: 0,
                cosmetic_blueprint: false,
                cosmetic_note: String::new(),
                profession_need: false,
                profession_note: String::new(),
                protect_prof_mats: true,
                high_price: 500,
                ..Default::default()
            },
            StockTrustContext {
                mode: EvaluationMode::RaidLiveBagFirst,
                stash_confidence: StockConfidence::Unscanned,
                bag_confidence: StockConfidence::LiveRecognized,
                safe_pocket_confidence: StockConfidence::QuantityUncertain,
                last_stash_sync_at: None,
            },
        );
        assert_eq!(ev_t31.tier, "quest_essential", "T31: uncertain safe pocket qty must not suppress quest shortage");
        assert_eq!(ev_t31.active_quest_missing, 1);
        assert_eq!(ev_t31.safe_dispose_qty, 0, "T31: uncertain safe pocket qty must never unlock disposal");
        let ev_json = serde_json::to_value(&ev_t31).expect("serialize ItemEvaluation");
        assert_eq!(
            ev_json.get("safe_pocket_confidence").and_then(|v| v.as_str()),
            Some("QuantityUncertain"),
            "T31: ItemEvaluation must preserve safe_pocket_confidence == QuantityUncertain"
        );
    }

    #[test]
    fn test_t32_personal_lock_separates_protection_from_acquisition() {
        // T32: Personal lock (`locked = true`, no quest/target deficit) protects owned copies in bag/stash,
        //      but MUST NOT force acquiring a new external low-value copy over higher-value bag items!
        let ev_locked = mk_target_or_lock_eval("ID_LockedBandage", "잠금 붕대", 50, 1, true, None);
        let ev_scrap = mk_target_or_lock_eval("ID_Scrap", "고철", 100, 1, false, None);
        let ev_silver = mk_target_or_lock_eval("ID_Silver", "은잔", 380, 0, false, None);

        assert!(ev_locked.locked);
        assert_eq!(ev_locked.safe_dispose_qty, 0);
        assert!(
            !ev_locked.action_label.contains("획득 우선"),
            "T32: pure personal lock without unmet target must not instruct acquisition priority, got: {}",
            ev_locked.action_label
        );

        let mut evals = std::collections::HashMap::new();
        evals.insert("ID_LockedBandage".into(), ev_locked.clone());
        evals.insert("ID_Scrap".into(), ev_scrap);
        evals.insert("ID_Silver".into(), ev_silver.clone());
        let names: std::collections::HashMap<String, String> = [
            ("ID_LockedBandage".into(), "잠금 붕대".into()),
            ("ID_Scrap".into(), "고철".into()),
            ("ID_Silver".into(), "은잔".into()),
        ]
        .into_iter()
        .collect();

        // 1) Owned locked item in bag (`Slot 0 = ₩50`) is protected even when cheaper than unlocked `고철` (`Slot 1 = ₩100`)
        let bag_with_locked = LiveBagContext {
            capacity: 2,
            used: 2,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 1,
            slots: vec![
                LiveBagSlotInput::identified(0, "ID_LockedBandage", 1, 1, false),
                LiveBagSlotInput::identified(1, "ID_Scrap", 1, 5, false),
            ],
        };
        let sv_prot = evaluate_live_bag_swap_lang(&ev_silver, &bag_with_locked, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(sv_prot.action, "swap");
        assert_eq!(sv_prot.replace_slot_index, Some(1), "T32: owned locked slot 0 must never be swapped out");

        // 2) Hovering a NEW external copy of `ID_LockedBandage` (`₩50`) when full bag holds `고철` (`₩100`):
        //    Lock protects owned items — it MUST NOT tell user to throw away `₩100` to pick up `₩50`!
        let bag_only_scrap = LiveBagContext {
            capacity: 1,
            used: 1,
            hovered_in_bag: false,
            hovered_qty: 1,
            hovered_qty_uncertain: false,
            hovered_max_stack: 1,
            slots: vec![LiveBagSlotInput::identified(0, "ID_Scrap", 1, 5, false)],
        };
        let sv_new_ext = evaluate_live_bag_swap_lang(&ev_locked, &bag_only_scrap, &evals, &names, |v| format!("₩{v}"), "ko").unwrap();
        assert_eq!(
            sv_new_ext.action, "drop_pass",
            "T32: pure personal lock must NOT force acquiring external ₩50 copy over ₩100 bag item, got {}",
            sv_new_ext.action
        );
        assert_eq!(sv_new_ext.replace_slot_index, None);
    }
}
