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
    pub protected_qty: i64,
    pub safe_dispose_qty: i64,
    pub unit_price: i64,
    pub best_trader: String,
    pub stash_qty: Option<i64>,
    pub bag_qty: Option<i64>,
    pub safe_pocket_qty: i64,
    pub locked: bool,
    pub personal_target: Option<i64>,
    pub is_cosmetic_needed: bool,
    pub cosmetic_need_qty: i64,
    pub cosmetic_note: String,
    pub is_profession_needed: bool,
    pub profession_note: String,
    pub active_quests: Vec<QuestNeedDetail>,
    pub future_quests: Vec<String>,
}

#[derive(Clone, Debug, Serialize)]
pub struct FullBagSwapVerdict {
    pub action: String, // "swap" | "drop_pass" | "no_safe_swap"
    pub replace_item_id: Option<String>,
    pub replace_name_ko: Option<String>,
    pub net_value_delta: i64,
    pub label_ko: String,
    pub color_hex: String,
}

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
}

pub fn evaluate_item(inp: EvalInput<'_>) -> ItemEvaluation {
    let (best_trader, eff_price) = match inp.best_trader_price {
        Some((tr, p)) if p > inp.base_price => (tr, p),
        _ => (String::new(), inp.base_price.max(0)),
    };

    let stash_known = inp.stash_qty.is_some();
    let stash = inp.stash_qty.unwrap_or(0).max(0);
    let bag = inp.bag_qty.unwrap_or(0).max(0);
    let safe_p = inp.safe_pocket_qty.max(0);
    let total_owned = stash + bag + safe_p;

    let active_req: i64 = inp.active_quests.iter().map(|q| q.remaining_need.max(0)).sum();
    let stock_uncertain = !inp.active_quests.is_empty() && (!stash_known || inp.active_unknown);
    let active_missing = if active_req > 0 {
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
        || stock_uncertain
        || is_unlearned_special
        || (inp.protect_prof_mats && is_prof)
    {
        total_owned.max(1)
    } else {
        active_req.max(personal_req) + future_req + inp.cosmetic_need_qty.max(0)
    };
    let safe_dispose_qty = if inp.locked
        || stock_uncertain
        || is_unlearned_special
        || (inp.protect_prof_mats && is_prof)
    {
        0
    } else {
        (total_owned - protected_qty).max(0)
    };

    let (tier, badge_short, color_hex, headline, action_label) = if !inp.active_quests.is_empty() && stock_uncertain {
        (
            "quest_uncertain",
            "Q?",
            "#FF6068",
            format!("{} · 수량 확인 필요", inp.name_ko),
            "재고/요구량 확인 전 처분 금지".to_string(),
        )
    } else if active_missing > 0 {
        (
            "quest_essential",
            "Q!",
            "#53F291",
            format!("{} · 필수 획득 (+{}개 부족)", inp.name_ko, active_missing),
            format!("반드시 획득 ({}개 더 필요)", active_missing),
        )
    } else if active_req > 0 {
        let bag_note = if bag + safe_p > 0 && stash < active_req {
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
    } else if inp.locked || personal_missing > 0 {
        let reason = if inp.locked {
            "개인 잠금 보호".to_string()
        } else {
            format!("개인 목표 +{}개 부족", personal_missing)
        };
        (
            "protected",
            "보",
            "#53F291",
            format!("{} · {}", inp.name_ko, reason),
            "보관/획득 우선".to_string(),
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
    } else if eff_price >= inp.high_price.max(1) {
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
        active_quest_unknown: stock_uncertain,
        future_quest_required: future_req,
        future_quest_missing: future_missing,
        protected_qty,
        safe_dispose_qty,
        unit_price: eff_price,
        best_trader,
        stash_qty: inp.stash_qty,
        bag_qty: inp.bag_qty,
        safe_pocket_qty: safe_p,
        locked: inp.locked,
        personal_target: inp.personal_target,
        is_cosmetic_needed: is_cosmetic,
        cosmetic_need_qty: cosmetic_rem,
        cosmetic_note: inp.cosmetic_note,
        is_profession_needed: is_prof,
        profession_note: inp.profession_note,
        active_quests: inp.active_quests,
        future_quests: inp.future_quests.into_iter().map(|(t, _)| t).collect(),
    }
}

fn priority_rank_for_swap(ev: &ItemEvaluation) -> i32 {
    if ev.active_quest_missing > 0 {
        100
    } else if ev.active_quest_unknown {
        92
    } else if ev.locked || (ev.personal_target.unwrap_or(0) > 0 && ev.safe_dispose_qty == 0) {
        80
    } else if ev.future_quest_missing > 0 {
        70
    } else if ev.is_cosmetic_needed {
        65
    } else if ev.is_profession_needed {
        58
    } else if ev.tier == "valuable" {
        48
    } else {
        10
    }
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
        if ev.locked || ev.active_quest_unknown || ev.safe_dispose_qty <= 0 {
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
                "퀘스트 우선"
            } else if hovered.is_cosmetic_needed {
                "외형 재료 우선"
            } else if hovered.future_quest_missing > 0 {
                "미래 의뢰 우선"
            } else if hovered.is_profession_needed {
                "직업 재료 우선"
            } else {
                "보호/목표 우선"
            };
            let delta_txt = if delta >= 0 {
                format!("+{}", format_currency(delta))
            } else {
                format!("-{}", format_currency(-delta))
            };
            return Some(FullBagSwapVerdict {
                action: "swap".into(),
                replace_item_id: Some(cand.item_id.clone()),
                replace_name_ko: Some(cand_name.clone()),
                net_value_delta: delta,
                label_ko: format!("교체 추천: 가방 '{cand_name}' 비우고 획득 ({reason_tag} · {delta_txt})"),
                color_hex: "#53F291".into(),
            });
        }
        if h_rank >= c_rank && delta > 0 {
            return Some(FullBagSwapVerdict {
                action: "swap".into(),
                replace_item_id: Some(cand.item_id.clone()),
                replace_name_ko: Some(cand_name.clone()),
                net_value_delta: delta,
                label_ko: format!(
                    "교체 추천: 가방 '{cand_name}' 교체 (+{} 순이익)",
                    format_currency(delta)
                ),
                color_hex: "#53B4FF".into(),
            });
        }
        // Not worth swapping out anything in bag!
        let stash_msg = if h_stash > 0 && hovered.safe_dispose_qty > 0 {
            format!("창고 {h_stash}개 보유(충분) · 교체 불필요 (패스/처분 가능)")
        } else {
            format!("가방 최저가 '{cand_name}'보다 가치 낮음 · 패스/처분 권장")
        };
        return Some(FullBagSwapVerdict {
            action: "drop_pass".into(),
            replace_item_id: None,
            replace_name_ko: None,
            net_value_delta: delta,
            label_ko: stash_msg,
            color_hex: "#94A3B8".into(),
        });
    }

    if bag_has_any {
        if h_rank >= 58 {
            return Some(FullBagSwapVerdict {
                action: "no_safe_swap".into(),
                replace_item_id: None,
                replace_name_ko: None,
                net_value_delta: 0,
                label_ko: "가방에 보호·필수품만 있어 자동 교체 보류 (직접 판단)".into(),
                color_hex: "#FBBF24".into(),
            });
        }
        return Some(FullBagSwapVerdict {
            action: "drop_pass".into(),
            replace_item_id: None,
            replace_name_ko: None,
            net_value_delta: 0,
            label_ko: if h_stash > 0 {
                format!("창고 {h_stash}개 보유 · 가방 보호품 유지(패스 권장)")
            } else {
                "가방 보호품 유지 · 여유 칸 있을 때만 획득".into()
            },
            color_hex: "#94A3B8".into(),
        });
    }

    // Even when bag is empty/unscanned, give a crystal-clear remembered-stash verdict!
    if h_stash > 0 && hovered.active_quest_missing == 0 && hovered.future_quest_missing == 0 && !hovered.is_cosmetic_needed && !hovered.is_profession_needed && !hovered.locked && hovered.safe_dispose_qty > 0 {
        return Some(FullBagSwapVerdict {
            action: "drop_pass".into(),
            replace_item_id: None,
            replace_name_ko: None,
            net_value_delta: 0,
            label_ko: format!(
                "창고 {h_stash}개 기억 중 · 필요분 충족 (잉여 {}개 판매/정리 가능)",
                hovered.safe_dispose_qty
            ),
            color_hex: "#94A3B8".into(),
        });
    }
    None
}
