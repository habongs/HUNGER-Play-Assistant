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
    let cosmetic_rem = if inp.cosmetic_need_qty > 0 {
        (inp.cosmetic_need_qty - remaining_after_active).max(0)
    } else {
        0
    };
    let is_cosmetic = cosmetic_rem > 0 || (inp.cosmetic_blueprint && !inp.recipe_known);
    let is_prof = inp.profession_need && !(inp.category.eq_ignore_ascii_case("Recipes") && inp.recipe_known);

    let protected_qty = if inp.locked || stock_uncertain || is_unlearned_special {
        total_owned.max(1)
    } else {
        active_req.max(personal_req) + future_req + inp.cosmetic_need_qty.max(0)
    };
    let safe_dispose_qty = if inp.locked || stock_uncertain {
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
        let act = if !inp.cosmetic_note.is_empty() {
            inp.cosmetic_note.clone()
        } else {
            "외형 해금 재료·도안 보관".to_string()
        };
        (
            "cosmetic",
            "스",
            "#C084FC",
            format!("{} · 외형(스킨)", inp.name_ko),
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
