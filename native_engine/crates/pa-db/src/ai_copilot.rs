//! 3-Tier Hybrid AI Tactical Copilot & Domain-Sandboxed Command Engine (`pa-db`).
//!
//! - Strict 3-Way Domain Guardrail (`code_or_system`, `combat_policy`, `off_topic`)
//! - Tier 1: 0ms Offline Korean Tactical Parser (`HA_CustomItem`, OCR aliases, Survival Meta &
//!   1H/2H Weapon Preference switching, Profile/Profession/Item/Quest actions, Multi-Angle Advisory)
//! - Tier 2: Zero-Token Web AI Prompt Bridge & JSON Validator
//! - Tier 3: Native WinHttp BYOK / Local Ollama Client (Gemini, OpenAI, Ollama)
//! - Reversible Execution & 1-Click Undo (`HA_AiActionLog`)

use std::sync::OnceLock;

use regex::Regex;
use rusqlite::{params, OptionalExtension};
use serde_json::{json, Value};

use crate::store::{normalize_lookup_key, NativeStore};
use crate::winhttp_client::winhttp_request;

const AI_PROVIDER_KEY: &str = "ai.provider.v1";
const AI_MODEL_KEY: &str = "ai.model.v1";
const AI_BASE_URL_KEY: &str = "ai.base_url.v1";
const AI_API_KEY_SETTING: &str = "ai.api_key.v1";
const AI_AUTO_APPLY_SINGLE_KEY: &str = "ai.auto_apply_single.v1";

fn provider_catalog() -> Vec<Value> {
    vec![
        json!({
            "id": "gemini",
            "label": "Google Gemini (AI Studio 무료 티어 권장)",
            "default_model": "gemini-2.5-flash",
            "default_base_url": "https://generativelanguage.googleapis.com/v1beta",
        }),
        json!({
            "id": "ollama",
            "label": "로컬 Ollama (100% 무료 · 오프라인 · 키 불필요)",
            "default_model": "qwen2.5:7b",
            "default_base_url": "http://127.0.0.1:11434",
        }),
        json!({
            "id": "openai",
            "label": "OpenAI 호환 API (GPT-4o-mini 등)",
            "default_model": "gpt-4o-mini",
            "default_base_url": "https://api.openai.com/v1",
        }),
    ]
}

fn mask_api_key(k: &str) -> String {
    let chars: Vec<char> = k.trim().chars().collect();
    if chars.len() <= 8 {
        "••••".into()
    } else {
        let head: String = chars[..4].iter().collect();
        let tail: String = chars[chars.len() - 4..].iter().collect();
        format!("{head}••••{tail}")
    }
}

fn check_domain_guardrail(prompt: &str) -> Option<(&'static str, &'static str)> {
    let low = prompt.to_lowercase();

    // 1. Source-code / system / SQL / cheat-engine tampering
    static CODE_RE: OnceLock<Regex> = OnceLock::new();
    let code_re = CODE_RE.get_or_init(|| {
        Regex::new(
            r"(?i)(\b[a-z0-9_\-]{1,40}\.(?:py|rs|js|mjs|ts|css|html|bat|ps1|sql|exe|dll|pak|locres)\b|소스\s*코드|프로그램\s*코드|코드\s*(?:수정|변경|작성|짜|고쳐|삭제|리팩토링)|drop\s+table|truncate\s+table|alter\s+table|delete\s+from|powershell|cmd\.exe|치트\s*엔진|cheat\s*engine|메모리\s*(?:변조|읽기|쓰기|후킹)|dll\s*인젝션|패킷\s*(?:감청|변조|분석)|오토핫키|매크로\s*(?:제작|만들|실행)|안티치트\s*우회)",
        )
        .expect("valid code guardrail regex")
    });
    if code_re.is_match(prompt) {
        return Some((
            "code_or_system",
            "보안 및 EAC 안전 원칙에 따라 소스코드·시스템·SQL·매크로/메모리 관련 요청은 처리하지 않습니다.",
        ));
    }

    // 2. Real-time combat assistance / DPS calculators (`AGENTS.md` Rule 2)
    static COMBAT_RE: OnceLock<Regex> = OnceLock::new();
    let combat_re = COMBAT_RE.get_or_init(|| {
        Regex::new(
            r"(?i)(무기\s*(?:데미지|피해량|딜량|ttk|btk)\s*(?:계산|비교|표)|타격\s*횟수\s*계산|패링\s*(?:타이밍|보조|알림|자동|봇)|발소리\s*(?:시각화|레이더|방향\s*표시)|교전\s*(?:복기|리플레이)|에임\s*(?:보정|어시스트|봇)|자동\s*(?:공격|사격|패링))",
        )
        .expect("valid combat guardrail regex")
    });
    if combat_re.is_match(prompt) {
        return Some((
            "combat_policy",
            "AGENTS.md 비전투 원칙에 따라 실시간 교전 보조·피해량 계산기·발소리 레이더·패링 보조 기능은 제공하지 않습니다. (숙련 스킬 트리 및 선호 무기 육성 순서 설정은 가능합니다.)",
        ));
    }

    // 3. Explicit non-game off-topic subjects
    if [
        "오늘 날씨", "내일 날씨", "미세먼지", "주식 추천", "주가 전망", "비트코인", "이더리움",
        "나스닥", "환율 알려", "부동산", "숙제 해줘", "번역기 만들어",
    ]
    .iter()
    .any(|kw| low.contains(kw))
    {
        return Some((
            "off_topic",
            "게임 플레이 어시스턴트 도메인 외 일반 질문은 무시됩니다. 출격 맵·창고 정리·미등록 아이템·숙련 빌드·직업/스킨 재료를 물어보세요.",
        ));
    }
    None
}

fn extract_quoted_segments(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    static QUOTED_RE: OnceLock<Regex> = OnceLock::new();
    let re = QUOTED_RE.get_or_init(|| {
        Regex::new(r#"['"“”‘’「」『』]([^'"“”‘’「」『』]{1,64})['"“”‘’「」『』]"#)
            .expect("valid quoted segment regex")
    });
    for cap in re.captures_iter(text) {
        let s = cap[1].trim();
        if !s.is_empty() {
            out.push(s.to_string());
        }
    }
    out
}

fn extract_first_json_object(raw: &str) -> Option<Value> {
    let trimmed = raw.trim();
    if let Ok(v) = serde_json::from_str::<Value>(trimmed) {
        if v.is_object() {
            return Some(v);
        }
    }
    let start = trimmed.find('{')?;
    let end = trimmed.rfind('}')?;
    if end > start {
        if let Ok(v) = serde_json::from_str::<Value>(&trimmed[start..=end]) {
            if v.is_object() {
                return Some(v);
            }
        }
    }
    None
}

impl NativeStore {
    pub fn ensure_ai_schema(&self) {
        if self
            .ai_schema_seeded
            .load(std::sync::atomic::Ordering::Acquire)
        {
            return;
        }
        let _ = self.conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS HA_CustomItem (
                 item_id       TEXT PRIMARY KEY,
                 en            TEXT NOT NULL,
                 ko            TEXT NOT NULL,
                 category      TEXT NOT NULL DEFAULT 'Generic',
                 rarity        TEXT NOT NULL DEFAULT 'Common',
                 price         INTEGER,
                 stack         INTEGER NOT NULL DEFAULT 1,
                 tier          TEXT NOT NULL DEFAULT '',
                 quests_json   TEXT NOT NULL DEFAULT '[]',
                 aliases_json  TEXT NOT NULL DEFAULT '[]',
                 note          TEXT NOT NULL DEFAULT '',
                 source        TEXT NOT NULL DEFAULT 'ai_prompt',
                 updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
             );
             CREATE TABLE IF NOT EXISTS HA_AiActionLog (
                 log_id        INTEGER PRIMARY KEY AUTOINCREMENT,
                 profile_id    INTEGER NOT NULL DEFAULT 1,
                 tier          TEXT NOT NULL DEFAULT 'local',
                 prompt_text   TEXT NOT NULL DEFAULT '',
                 summary       TEXT NOT NULL DEFAULT '',
                 actions_json  TEXT NOT NULL,
                 undo_json     TEXT NOT NULL,
                 undone        INTEGER NOT NULL DEFAULT 0,
                 created_at    TEXT NOT NULL DEFAULT (datetime('now'))
             );",
        );
        self.ai_schema_seeded
            .store(true, std::sync::atomic::Ordering::Release);
    }

    pub fn get_ai_config_json(&self) -> Value {
        self.ensure_ai_schema();
        let prov = self.get_setting(AI_PROVIDER_KEY, "gemini");
        let default_model = match prov.as_str() {
            "ollama" => "qwen2.5:7b",
            "openai" => "gpt-4o-mini",
            _ => "gemini-2.5-flash",
        };
        let default_url = match prov.as_str() {
            "ollama" => "http://127.0.0.1:11434",
            "openai" => "https://api.openai.com/v1",
            _ => "https://generativelanguage.googleapis.com/v1beta",
        };
        let model = self.get_setting(AI_MODEL_KEY, default_model);
        let base_url = self.get_setting(AI_BASE_URL_KEY, default_url);
        let key = self.get_setting(AI_API_KEY_SETTING, "");
        let auto_single = self.get_setting(AI_AUTO_APPLY_SINGLE_KEY, "0") == "1";
        json!({
            "provider": prov,
            "model": model,
            "base_url": base_url,
            "has_api_key": !key.trim().is_empty(),
            "api_key_masked": if key.trim().is_empty() { String::new() } else { mask_api_key(&key) },
            "auto_apply_single": auto_single,
            "providers": provider_catalog(),
        })
    }

    pub fn save_ai_config(&self, body: &Value) -> Value {
        self.ensure_ai_schema();
        if let Some(p) = body.get("provider").and_then(Value::as_str) {
            let clean = match p.trim().to_lowercase().as_str() {
                "ollama" => "ollama",
                "openai" => "openai",
                _ => "gemini",
            };
            self.set_setting(AI_PROVIDER_KEY, clean);
        }
        if let Some(m) = body.get("model").and_then(Value::as_str) {
            if !m.trim().is_empty() {
                self.set_setting(AI_MODEL_KEY, m.trim());
            }
        }
        if let Some(u) = body.get("base_url").and_then(Value::as_str) {
            if !u.trim().is_empty() {
                self.set_setting(AI_BASE_URL_KEY, u.trim());
            }
        }
        if body.get("clear_api_key").and_then(Value::as_bool) == Some(true) {
            self.set_setting(AI_API_KEY_SETTING, "");
        } else if let Some(k) = body.get("api_key").and_then(Value::as_str) {
            if !k.trim().is_empty() {
                self.set_setting(AI_API_KEY_SETTING, k.trim());
            }
        }
        if let Some(a) = body.get("auto_apply_single").and_then(Value::as_bool) {
            self.set_setting(AI_AUTO_APPLY_SINGLE_KEY, if a { "1" } else { "0" });
        }
        let cfg = self.get_ai_config_json();
        json!({"ok": true, "config": cfg})
    }

    pub fn get_ai_history_json(&self, limit: usize) -> Value {
        self.ensure_ai_schema();
        let pid = self.active_profile().profile_id;
        let mut hist = Vec::new();
        if let Ok(mut stmt) = self.conn.prepare(
            "SELECT log_id, tier, prompt_text, summary, undone, created_at
             FROM HA_AiActionLog WHERE profile_id=?1 ORDER BY log_id DESC LIMIT ?2",
        ) {
            if let Ok(rows) = stmt.query_map(params![pid, limit.clamp(1, 50) as i64], |r| {
                Ok(json!({
                    "log_id": r.get::<_, i64>(0)?,
                    "tier": r.get::<_, String>(1)?,
                    "prompt_text": r.get::<_, String>(2)?,
                    "summary": r.get::<_, String>(3)?,
                    "undone": r.get::<_, i64>(4)? != 0,
                    "created_at": r.get::<_, String>(5)?,
                }))
            }) {
                hist.extend(rows.flatten());
            }
        }
        json!({"history": hist})
    }

    fn build_tactical_advisory_lines(&self, prompt: &str) -> (String, Vec<String>) {
        let mut lines = Vec::new();
        let prof = self.active_profile();
        let br = self.build_briefing_json();
        let cl = self.build_stash_cleanup_json(None, None, None, None, None, None, None);
        let tr = self.build_triage_json();
        let pm = self.build_profession_materials_json();
        let coss = self.list_cosmetics_vec(None);

        let rec_map = br["recommended_map_name"].as_str().unwrap_or("-");
        let rec_rsn = br["recommended_reason"].as_str().unwrap_or("");
        lines.push(format!(
            "1) 추천 출격 지역: [{rec_map}] — {rec_rsn} ({})",
            prof.display_tag
        ));

        let rep_info = self.build_trader_reputations_json();
        if let Some(best_lbl) = rep_info
            .get("best_active_trader_label")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
        {
            lines.push(format!("• 상인 평판 매입 보너스 적용 중: {best_lbl}"));
        }

        if let Some(shorts) = br["shortage_items"].as_array() {
            if !shorts.is_empty() {
                let top_s: Vec<String> = shorts
                    .iter()
                    .take(5)
                    .filter_map(|x| {
                        let ko = x.get("ko").or_else(|| x.get("name_ko")).and_then(Value::as_str)?;
                        let m = x.get("missing").and_then(Value::as_i64).unwrap_or(1);
                        Some(format!("{ko}(+{m})"))
                    })
                    .collect();
                if !top_s.is_empty() {
                    lines.push(format!("2) 최우선 퀘스트 부족 파밍품(Q!): {}", top_s.join(" · ")));
                }
            }
        }

        if let Some(recs) = cl["recommended"].as_array() {
            if !recs.is_empty() {
                let disp: Vec<String> = recs
                    .iter()
                    .take(4)
                    .filter_map(|c| {
                        let ko = c.get("name_ko").and_then(Value::as_str)?;
                        let dq = c.get("dispose_qty").and_then(Value::as_i64).unwrap_or(1);
                        let sf = c.get("slots_freed").and_then(Value::as_i64).unwrap_or(1);
                        Some(format!("{ko} {dq}개(+{sf}칸)"))
                    })
                    .collect();
                lines.push(format!("3) 무손실 창고 공간 확보 추천: {}", disp.join(" · ")));
            } else {
                let free = cl["current_free_slots"].as_i64().unwrap_or(0);
                lines.push(format!("3) 창고 여유 공간: 현재 {free}칸 여유 (처분 필요 초과 스택 없음)"));
            }
        }

        let disc_skins: Vec<String> = coss
            .iter()
            .filter(|c| c.get("status").and_then(Value::as_str) == Some("discovered"))
            .take(3)
            .filter_map(|c| {
                let nko = c.get("name_ko").and_then(Value::as_str)?;
                let ings = c.get("ingredients").and_then(Value::as_array)?;
                let miss: Vec<String> = ings
                    .iter()
                    .filter_map(|i| {
                        let sh = i.get("shortage").and_then(Value::as_i64).unwrap_or(0);
                        (sh > 0).then(|| {
                            format!(
                                "{} ×{sh}",
                                i.get("name_ko").and_then(Value::as_str).unwrap_or("재료")
                            )
                        })
                    })
                    .collect();
                if miss.is_empty() {
                    Some(format!("{nko}(지금 제작 가능!)"))
                } else {
                    Some(format!("{nko}(부족: {})", miss.join(", ")))
                }
            })
            .collect();
        if !disc_skins.is_empty() {
            lines.push(format!("4) 도안 발견 외형(스킨) 현황: {}", disc_skins.join(" / ")));
        }

        if let Some(p_arr) = pm["professions"].as_array() {
            if !p_arr.is_empty() {
                let p_notes: Vec<String> = p_arr
                    .iter()
                    .filter_map(|p| {
                        let nko = p.get("name_ko").and_then(Value::as_str)?;
                        let lv = p.get("level").and_then(Value::as_i64).unwrap_or(1);
                        let nr = p.get("next_rank_ko").and_then(Value::as_str).unwrap_or("최고 등급");
                        Some(format!("{nko} Lv.{lv} (다음: {nr})"))
                    })
                    .collect();
                lines.push(format!("5) 장착 직업 진행도: {}", p_notes.join(" · ")));
            }
        }

        let sell_est = tr["est_sell_formatted"].as_str().unwrap_or("");
        if !sell_est.is_empty() && tr["safe_sell"].as_array().is_some_and(|a| !a.is_empty()) {
            lines.push(format!("6) 가방 즉시 판매 가능 예상 수익: {sell_est}"));
        }

        let low = prompt.to_lowercase();
        if low.contains("메타") || low.contains("숙련") || low.contains("스킬") || low.contains("돈벌이") || low.contains("세팅") {
            lines.push(
                "7) 현행 숙련 메타 요약: 기교(파밍)는 슬링 1pt + 안목 5pt(6pt)로 한정하고, 생존 36pt(다리 방어구·고정 방어판 수리 +50%·수술·필멸자의 기지·두 번째 기회) + 주력 무기(양손 근접 vs 한손 근접 분리)를 완성하는 것이 가장 생존율이 높습니다."
                    .into(),
            );
        }

        ("실시간 창고·퀘스트·직업·생존 메타 종합 전술 브리핑".into(), lines)
    }

    pub fn plan_ai_command(&self, prompt: &str, mode: &str) -> Value {
        self.ensure_ai_schema();
        let trimmed = prompt.trim();
        if trimmed.is_empty() {
            return json!({"ok": false, "error": "명령을 입력하세요."});
        }
        if let Some((reason_code, msg)) = check_domain_guardrail(trimmed) {
            return json!({
                "ok": false,
                "blocked_reason": reason_code,
                "error": msg,
                "summary": msg,
            });
        }

        if mode.eq_ignore_ascii_case("byok") {
            return self.plan_ai_byok(trimmed);
        }
        self.plan_ai_local_rules(trimmed)
    }

    fn plan_ai_local_rules(&self, prompt: &str) -> Value {
        let low = prompt.to_lowercase();
        let quotes = extract_quoted_segments(prompt);
        let mut actions: Vec<Value> = Vec::new();
        let mut preview_lines: Vec<String> = Vec::new();

        // 1. OCR Alias Registration (`별칭`)
        if (low.contains("별칭") || low.contains("alias")) && quotes.len() >= 2 {
            let alias_str = &quotes[0];
            let target_name = &quotes[1];
            if let Some(it) = self.match_ocr_title_to_item(target_name) {
                actions.push(json!({
                    "type": "add_item_alias",
                    "item_id": it.id,
                    "alias": alias_str,
                }));
                preview_lines.push(format!(
                    "OCR 별칭 연결: '{}' → {} ({})",
                    alias_str,
                    if it.ko.is_empty() { &it.en } else { &it.ko },
                    it.id
                ));
            }
        }

        // 2. Unregistered Custom Item Registration (`미등록 아이템` / `아이템 등록`)
        if actions.is_empty()
            && (low.contains("미등록") || (low.contains("아이템") && (low.contains("등록") || low.contains("추가"))))
            && !quotes.is_empty()
        {
            let ko_name = quotes[0].clone();
            let en_name = Regex::new(r"(?i)영문\s+([A-Za-z][A-Za-z0-9 '\-]{1,48}?)(?:\s+(?:기준가|가격|\d+|귀중품|의약품|무기|방어구|약초|재료|목표|보호)|$)")
                .ok()
                .and_then(|re| re.captures(prompt))
                .map(|c| c[1].trim().to_string())
                .unwrap_or_else(|| ko_name.clone());
            let price = self
                .spec
                .currency
                .parse_amount_from_text(prompt)
                .or_else(|| {
                    Regex::new(r"(\d[\d,]*)\s*(?:동|원|루블)")
                        .ok()
                        .and_then(|re| re.captures(prompt))
                        .and_then(|c| c[1].replace(',', "").parse::<i64>().ok())
                })
                .unwrap_or(500);
            let stack = Regex::new(r"(\d{1,3})\s*스택")
                .ok()
                .and_then(|re| re.captures(prompt))
                .and_then(|c| c[1].parse::<i64>().ok())
                .unwrap_or(1)
                .max(1);
            let target_qty = Regex::new(r"목표\s*(\d{1,3})\s*개")
                .ok()
                .and_then(|re| re.captures(prompt))
                .and_then(|c| c[1].parse::<i64>().ok());
            let locked = low.contains("보호") || low.contains("잠금");
            let category = if low.contains("귀중품") || low.contains("보석") {
                "Valuables"
            } else if low.contains("의약품") {
                "Medical"
            } else if low.contains("약초") {
                "Herbal"
            } else if low.contains("열쇠") {
                "Keys"
            } else if low.contains("제작법") || low.contains("도안") {
                "Recipes"
            } else {
                "Generic"
            };
            let slug: String = en_name
                .chars()
                .map(|c| if c.is_ascii_alphanumeric() { c } else { '_' })
                .collect::<String>()
                .trim_matches('_')
                .to_string();
            let item_id = if slug.is_empty() {
                format!("ID_Custom_{}", normalize_lookup_key(&ko_name))
            } else {
                format!("ID_Custom_{slug}")
            };

            actions.push(json!({
                "type": "upsert_custom_item",
                "item_id": item_id,
                "ko": ko_name,
                "en": en_name,
                "category": category,
                "price": price,
                "stack": stack,
            }));
            preview_lines.push(format!(
                "미등록 커스텀 아이템 DB 등록: {} ({}) · {} · 단가 {} · {}스택",
                ko_name,
                en_name,
                category,
                self.spec.format_currency(price),
                stack
            ));
            if let Some(tq) = target_qty {
                actions.push(json!({"type": "set_item_target", "item_id": item_id, "target_qty": tq}));
                preview_lines.push(format!("개인 목표 수량 설정: {ko_name} → {tq}개"));
            }
            if locked {
                actions.push(json!({"type": "set_item_lock", "item_id": item_id, "locked": true}));
                preview_lines.push(format!("처분 보호 잠금 활성화: {ko_name}"));
            }
        }

        // 3. Declarative Character Switch / Profile Creation (driven by `bundle.growth_seed.living_characters`)
        if let Some(chars) = self.bundle.growth_seed.get("living_characters").and_then(Value::as_array) {
            for ch in chars {
                let ck = ch.get("character_key").and_then(Value::as_str).unwrap_or("");
                let cko = ch.get("name_ko").and_then(Value::as_str).unwrap_or("");
                let cen = ch.get("name_en").and_then(Value::as_str).unwrap_or("");
                if (!cko.is_empty() && prompt.contains(cko))
                    || (!cen.is_empty() && low.contains(&cen.to_lowercase()))
                {
                    if low.contains("키우") || low.contains("프로필") || low.contains("캐릭") || low.contains("변경") || low.contains("전환") {
                        let existing = self
                            .list_profiles()
                            .into_iter()
                            .find(|p| p.character_key.eq_ignore_ascii_case(ck));
                        if let Some(ep) = existing {
                            if !ep.is_active {
                                actions.push(json!({"type": "switch_profile", "profile_id": ep.profile_id}));
                                preview_lines.push(format!("기존 {cko} 프로필('{}')로 전환", ep.profile_name));
                            }
                        } else {
                            actions.push(json!({
                                "type": "create_profile",
                                "profile_name": format!("{cko} 프로필"),
                                "character_key": ck,
                                "character_level": 1,
                            }));
                            preview_lines.push(format!("새 {cko} 캐릭터 프로필 생성 및 활성화"));
                        }
                    }
                    break;
                }
            }
        }

        // 4. Weapon Preference (`양손무기` vs `한손무기` vs `장총/소총` vs `권총` vs `비전투`)
        let detected_wpref = if low.contains("양손") && (low.contains("화기") || low.contains("소총") || low.contains("장총")) {
            Some(("2h_ranged", "양손 화기 · 장총/소총"))
        } else if low.contains("양손") || low.contains("롱소드") || low.contains("할버드") || prompt.contains("창 ") || prompt.contains("창·") {
            Some(("2h_melee", "양손 근접 무기 (창 · 롱소드)"))
        } else if low.contains("한손") && (low.contains("권총") || low.contains("화기")) {
            Some(("1h_ranged", "한손 화기 · 권총 기동"))
        } else if low.contains("한손") || low.contains("사브르") || low.contains("숏소드") || low.contains("레이피어") || low.contains("단검") {
            Some(("1h_melee", "한손 근접 무기 (사브르 · 숏소드)"))
        } else if low.contains("권총") || low.contains("마렝고") {
            Some(("1h_ranged", "한손 화기 · 권총 기동"))
        } else if low.contains("소총") || low.contains("장총") || low.contains("머스킷") {
            Some(("2h_ranged", "양손 화기 · 장총/소총"))
        } else if low.contains("최소 무장") || low.contains("비전투 무기") {
            Some(("noncombat", "최소 무장 · 순수 생존/운반"))
        } else {
            None
        };

        // 5. Survival Meta / Archetype Build Selection
        let detected_build = if detected_wpref.map(|x| x.0) == Some("1h_melee")
            && (low.contains("빌드") || low.contains("스킬") || low.contains("메타") || low.contains("근접") || low.contains("전투"))
        {
            Some(("mf_archetype_survival_1h_duelist", "[생존 + 한손 근접 메타] 사브르·숏소드 기동 결투가"))
        } else if (detected_wpref.map(|x| x.0) == Some("2h_melee") || low.contains("근접") || low.contains("브루저") || low.contains("전투 집중"))
            && !low.contains("화기")
            && !low.contains("사격")
        {
            Some(("mf_archetype_combat_melee", "[생존 + 양손 근접 메타] 창·롱소드 브루저"))
        } else if low.contains("화기") || low.contains("사격") || detected_wpref.map(|x| x.0) == Some("2h_ranged") || detected_wpref.map(|x| x.0) == Some("1h_ranged") {
            Some(("mf_archetype_combat_ranged", "[생존 + 화기 메타] 장총·권총 마크스맨"))
        } else if low.contains("생존 메타") || low.contains("생존메타") || low.contains("생존형") || low.contains("불사") {
            Some(("mf_archetype_survival_medic", "★ [현행 1티어 생존 메타] 생존 36pt · 조준 경보 · 불사 올라운더"))
        } else if low.contains("운반") || low.contains("가방 확장") || low.contains("경제형") {
            Some(("mf_archetype_carry_economy", "[한정 파밍 + 생존 운반형] 가방 +10칸 · 불사 귀환 경제형"))
        } else if low.contains("은신") || low.contains("금고 런") || low.contains("파밍형") {
            Some(("mf_archetype_farming_stealth", "[솔로 특수 목적] 금고(+2칸) · 무소음 은신 런 전용"))
        } else {
            None
        };

        if let Some((bid, blabel)) = detected_build {
            actions.push(json!({"type": "set_active_build", "build_id": bid}));
            preview_lines.push(format!("육성 아키타입 전환: {blabel}"));
        }
        if let Some((wkey, wlabel)) = detected_wpref {
            actions.push(json!({"type": "set_weapon_preference", "weapon_pref": wkey}));
            preview_lines.push(format!("선호 무기 스킬 트리 맞춤 설정: {wlabel}"));
        }

        // 5b. Auto-Synthesize Custom Mastery Build into Interactive Planner (`커스텀` / `플래너` / `트리 짜` / `트리 조립`)
        let wants_custom_tree = (low.contains("커스텀") || low.contains("플래너") || low.contains("조립") || low.contains("트리"))
            && (low.contains("숙련") || low.contains("스킬") || low.contains("트리") || low.contains("빌드"));
        if wants_custom_tree {
            let base_bid = detected_build
                .map(|x| x.0)
                .unwrap_or("mf_archetype_survival_medic");
            let wpref = detected_wpref.map(|x| x.0).unwrap_or("auto");
            let target_lvl = Regex::new(r"(?i)(?:lv\.?|레벨)\s*(\d{1,3})")
                .ok()
                .and_then(|re| re.captures(prompt))
                .and_then(|c| c[1].parse::<i64>().ok())
                .map(|v| v.clamp(10, 100));
            let point_cap = target_lvl.map(|lv| (lv - 9).clamp(1, 91)).unwrap_or(91);

            let mut skill_meta: std::collections::HashMap<String, Value> =
                std::collections::HashMap::new();
            for key in ["seed_skills", "all_tree_skills"] {
                if let Some(arr) = self.bundle.growth_seed.get(key).and_then(Value::as_array) {
                    for sk in arr {
                        if let Some(sid) = sk.get("skill_id").and_then(Value::as_str) {
                            skill_meta.insert(sid.to_string(), sk.clone());
                        }
                    }
                }
            }
            let base_arch = self
                .bundle
                .growth_seed
                .get("metaforge_archetypes")
                .and_then(Value::as_array)
                .and_then(|arr| {
                    arr.iter()
                        .find(|b| b.get("build_id").and_then(Value::as_str) == Some(base_bid))
                        .or_else(|| arr.first())
                });
            if let Some(arch) = base_arch {
                if let Some(raw_steps) = arch.get("steps").and_then(Value::as_array) {
                    let adapted = self.adapt_steps_for_weapon_preference(raw_steps, wpref, &skill_meta);
                    let mut synth_steps: Vec<Value> = Vec::new();
                    let mut alloc: std::collections::HashMap<String, i64> =
                        std::collections::HashMap::new();
                    let mut used_pts = 0i64;
                    for s in &adapted {
                        let Some(arr) = s.as_array() else { continue };
                        if arr.len() < 4 || used_pts >= point_cap {
                            continue;
                        }
                        let sid = arr[1].as_str().unwrap_or("");
                        let tgt = arr[2].as_i64().unwrap_or(1);
                        let rsn = arr[3].as_str().unwrap_or("");
                        let prev = alloc.get(sid).copied().unwrap_or(0);
                        let need = (tgt - prev).max(0);
                        if need <= 0 {
                            continue;
                        }
                        let add = need.min(point_cap - used_pts);
                        if add <= 0 {
                            continue;
                        }
                        let next_r = prev + add;
                        alloc.insert(sid.to_string(), next_r);
                        used_pts += add;
                        synth_steps.push(json!({
                            "skill_id": sid,
                            "target_rank": next_r,
                            "reason": rsn,
                        }));
                    }
                    if !synth_steps.is_empty() {
                        let prof = self.active_profile();
                        let bname = format!(
                            "AI 맞춤 {} (Lv.{} · {}pt)",
                            if wpref != "auto" { wpref } else { "생존+파밍" },
                            target_lvl.unwrap_or((9 + used_pts).min(100)),
                            used_pts
                        );
                        actions.push(json!({
                            "type": "save_custom_mastery_build",
                            "name": bname,
                            "role_kind": arch.get("archetype_kind").and_then(Value::as_str).unwrap_or("hybrid"),
                            "color_hex": "#38BDF8",
                            "description": format!("{} 기준 AI 자동 조립 커스텀 숙련 트리", prof.display_tag),
                            "activate": true,
                            "steps": synth_steps,
                        }));
                        preview_lines.push(format!(
                            "커스텀 숙련 플래너 자동 조립 & 인게임 [ 오버레이 적용: '{bname}' ({used_pts}pt · {}단계)",
                            synth_steps.len()
                        ));
                    }
                }
            }
        }

        // 5c. Auto-Assemble & Apply Floor-Aware Shortest Raid Route to In-Game Compass HUD (`동선` / `루트`)
        let wants_raid_route = (low.contains("동선") || low.contains("루트") || low.contains("경로"))
            && (low.contains("세팅")
                || low.contains("짜")
                || low.contains("추천")
                || low.contains("꽂")
                || low.contains("hud")
                || low.contains("적용"));
        if wants_raid_route && self.spec.supports("maps") {
            let mut target_mid = String::new();
            let mut target_mko = String::new();
            for (mid, mko, men) in self.declared_maps() {
                if (!mko.is_empty() && prompt.contains(&mko))
                    || (!men.is_empty() && low.contains(&men.to_lowercase()))
                    || low.contains(&mid.to_lowercase())
                {
                    target_mid = mid;
                    target_mko = mko;
                    break;
                }
            }
            if target_mid.is_empty() {
                let br = self.build_briefing_json();
                target_mid = br["recommended_map_id"]
                    .as_str()
                    .filter(|s| !s.is_empty())
                    .map(String::from)
                    .unwrap_or_else(|| self.active_map_id.clone());
                target_mko = br["recommended_map_name"]
                    .as_str()
                    .unwrap_or(&target_mid)
                    .to_string();
            }
            let include_keys = low.contains("열쇠") || low.contains("던전") || low.contains("금고");
            actions.push(json!({
                "type": "optimize_and_apply_raid_route",
                "map_id": target_mid,
                "include_keys": include_keys,
                "max_nodes": 6,
            }));
            preview_lines.push(format!(
                "[{target_mko}] 진행 퀘스트{} 최단 동선(Floor-Aware TSP + 탈출구) 자동 계산 → 인게임 상단 HUD 경유지 즉시 세팅",
                if include_keys { " + 던전 열쇠 스폰" } else { "" }
            ));
        }

        // 6. Professions Setup (driven by `bundle.profession_and_cosmetics.professions`)
        if let Some(pobj) = self.bundle.profession_and_cosmetics.get("professions").and_then(Value::as_object) {
            let mut matched_profs: Vec<(String, String)> = Vec::new();
            for (pk, pv) in pobj {
                let nko = pv.get("name_ko").and_then(Value::as_str).unwrap_or("");
                let sko = pv.get("short_ko").and_then(Value::as_str).unwrap_or("");
                if (!nko.is_empty() && prompt.contains(nko.split('(').next().unwrap_or(nko).trim()))
                    || (!sko.is_empty() && prompt.contains(sko))
                    || low.contains(pk.as_str())
                {
                    if matched_profs.len() < 2 && !matched_profs.iter().any(|x| &x.0 == pk) {
                        matched_profs.push((pk.clone(), if sko.is_empty() { pk.clone() } else { sko.to_string() }));
                    }
                }
            }
            if !matched_profs.is_empty() && (low.contains("직업") || low.contains("설정") || low.contains("변경")) {
                let p1 = &matched_profs[0].0;
                let p2 = matched_profs.get(1).map(|x| x.0.as_str()).unwrap_or("");
                actions.push(json!({"type": "set_professions", "primary": p1, "secondary": p2}));
                let labels: Vec<&str> = matched_profs.iter().map(|x| x.1.as_str()).collect();
                preview_lines.push(format!("장착 직업 설정: {}", labels.join(" + ")));
            }
        }

        // 7. High-Price Overlay Threshold (`고가 기준 N금 M실 K동`)
        if low.contains("고가") {
            if let Some(hp) = self
                .spec
                .currency
                .parse_amount_from_text(prompt)
                .or_else(|| {
                    Regex::new(r"(\d[\d,]*)\s*(?:동|원|루블)")
                        .ok()
                        .and_then(|re| re.captures(prompt))
                        .and_then(|c| c[1].replace(',', "").parse::<i64>().ok())
                })
            {
                actions.push(json!({"type": "update_overlay_settings", "high_price": hp.max(1)}));
                preview_lines.push(format!("고가 전리품 기준가 변경: {}", self.spec.format_currency(hp)));
            }
        }

        // 8. Existing Catalog Item Lock / Target (`'아이템명' 보호 / 목표 N개`)
        if actions.is_empty() && !quotes.is_empty() {
            if let Some(it) = self.match_ocr_title_to_item(&quotes[0]) {
                let iko = if it.ko.is_empty() { it.en.clone() } else { it.ko.clone() };
                if let Some(tq) = Regex::new(r"목표\s*(\d{1,3})\s*개")
                    .ok()
                    .and_then(|re| re.captures(prompt))
                    .and_then(|c| c[1].parse::<i64>().ok())
                {
                    actions.push(json!({"type": "set_item_target", "item_id": it.id, "target_qty": tq}));
                    preview_lines.push(format!("{iko} 개인 목표 수량 → {tq}개"));
                }
                if low.contains("보호 해제") || low.contains("잠금 해제") {
                    actions.push(json!({"type": "set_item_lock", "item_id": it.id, "locked": false}));
                    preview_lines.push(format!("{iko} 보관 잠금 해제"));
                } else if low.contains("보호") || low.contains("잠금") {
                    actions.push(json!({"type": "set_item_lock", "item_id": it.id, "locked": true}));
                    preview_lines.push(format!("{iko} 보관 잠금 설정"));
                }
            }
        }

        let wants_advisory = actions.is_empty()
            || low.contains("추천")
            || low.contains("어디")
            || low.contains("정리")
            || low.contains("브리핑")
            || low.contains("세팅")
            || low.contains("방향");
        let (adv_title, adv_lines) = if wants_advisory {
            self.build_tactical_advisory_lines(prompt)
        } else {
            (String::new(), Vec::new())
        };

        let summary = if !actions.is_empty() {
            format!("오프라인 전술 코파일럿 실행 계획 ({}건)", actions.len())
        } else {
            "실시간 재고·퀘스트·생존 메타 기반 맞춤 전술 브리핑".into()
        };

        json!({
            "ok": true,
            "tier": "local",
            "summary": summary,
            "advisory_title": adv_title,
            "advisory_lines": adv_lines,
            "actions": actions,
            "preview_lines": preview_lines,
            "warnings": [],
        })
    }

    /// Build a token-compact (~25-line) full-state snapshot for 1-click pasting into FREE Web AI
    /// (ChatGPT / Gemini / Claude — $0 API cost!) with strict JSON patch output schema.
    pub fn build_zero_cost_context_pack(&self, user_goal: &str) -> Value {
        let prof = self.active_profile();
        let (_, adv_lines) = self.build_tactical_advisory_lines(user_goal);
        let growth = self.build_full_growth_json();
        let live_ranks: Vec<String> = growth["skills"]
            .as_array()
            .map(|arr| {
                arr.iter()
                    .filter_map(|sk| {
                        let rk = sk.get("current_rank").and_then(Value::as_i64).unwrap_or(0);
                        if rk <= 0 {
                            return None;
                        }
                        let nm = sk.get("name_ko").and_then(Value::as_str).unwrap_or("");
                        let sid = sk.get("skill_id").and_then(Value::as_str).unwrap_or("");
                        Some(format!("{nm}({sid}):{rk}"))
                    })
                    .take(25)
                    .collect()
            })
            .unwrap_or_default();
        let active_quests: Vec<String> = self
            .build_briefing_json()["maps"]
            .as_array()
            .map(|ms| {
                ms.iter()
                    .flat_map(|m| {
                        let mko = m.get("name_ko").and_then(Value::as_str).unwrap_or("");
                        m.get("quests")
                            .and_then(Value::as_array)
                            .into_iter()
                            .flatten()
                            .take(4)
                            .filter_map(move |q| {
                                Some(format!(
                                    "[{mko}] {}",
                                    q.get("title_ko").and_then(Value::as_str)?
                                ))
                            })
                    })
                    .take(10)
                    .collect()
            })
            .unwrap_or_default();

        let goal_line = if user_goal.trim().is_empty() {
            "내 현재 캐릭터·퀘스트·창고 상태를 보고 오늘 최단 파밍 동선, 창고 정리, 숙련 투자 순서를 제안해 줘."
        } else {
            user_goal.trim()
        };

        let pack_text = format!(
            "당신은 오프라인 익스트랙션 게임 전술 어시스턴트입니다. 비전투·비개입 원칙을 지키며 마지막에 반드시 적용 가능한 JSON 블록 1개를 포함하세요.\n\n[캐릭터]\n- 프로필: {} (Lv.{} · 잔여 숙련 {}pt · 활성 빌드 {})\n- 현재 찍힌 숙련: {}\n- 진행 중 주요 퀘스트: {}\n\n[실시간 요약]\n{}\n\n[요청]\n{}\n\n[선택적 앱 자동 반영 JSON 스키마]\n{{\"summary\":\"한 줄 요약\",\"advisory_lines\":[\"핵심 조언1\",\"조언2\"],\"actions\":[{{\"type\":\"optimize_and_apply_raid_route\",\"map_id\":\"{}\",\"include_keys\":true}},{{\"type\":\"save_custom_mastery_build\",\"name\":\"AI 추천 트리\",\"activate\":true,\"steps\":[{{\"skill_id\":\"...\",\"target_rank\":1}}]}}]}}\n허용 action: save_custom_mastery_build, optimize_and_apply_raid_route, set_active_build, set_weapon_preference, set_professions, upsert_custom_item, add_item_alias, set_item_target, set_item_lock, update_overlay_settings",
            prof.display_tag,
            prof.character_level,
            prof.mastery_points,
            prof.active_build_id,
            if live_ranks.is_empty() { "없음/미스캔".into() } else { live_ranks.join(", ") },
            if active_quests.is_empty() { "없음".into() } else { active_quests.join(" / ") },
            adv_lines.join("\n"),
            goal_line,
            self.active_map_id,
        );
        json!({
            "ok": true,
            "context_pack": pack_text,
            "char_count": pack_text.chars().count(),
        })
    }

    pub fn build_ai_bridge_prompt(&self, user_prompt: &str) -> Value {
        if let Some((reason_code, msg)) = check_domain_guardrail(user_prompt) {
            return json!({"ok": false, "blocked_reason": reason_code, "error": msg});
        }
        let pack = self.build_zero_cost_context_pack(user_prompt);
        json!({"ok": true, "prompt": pack["context_pack"]})
    }

    pub fn parse_ai_bridge_json(&self, raw_text: &str) -> Value {
        let Some(parsed) = extract_first_json_object(raw_text) else {
            return json!({"ok": false, "error": "유효한 JSON 객체를 찾지 못했습니다. 웹 AI의 JSON 블록을 그대로 붙여넣어 주세요."});
        };
        let allowed = [
            "switch_profile",
            "create_profile",
            "set_active_build",
            "save_custom_mastery_build",
            "optimize_and_apply_raid_route",
            "set_weapon_preference",
            "set_professions",
            "upsert_custom_item",
            "add_item_alias",
            "set_item_target",
            "set_item_lock",
            "update_overlay_settings",
            "update_quest_status",
        ];
        let mut clean_actions = Vec::new();
        let mut previews = Vec::new();
        let mut warnings = Vec::new();
        if let Some(arr) = parsed.get("actions").and_then(Value::as_array) {
            for act in arr {
                let Some(t) = act.get("type").and_then(Value::as_str) else { continue };
                if allowed.contains(&t) {
                    previews.push(format!("{t}: {act}"));
                    clean_actions.push(act.clone());
                } else {
                    warnings.push(format!("허용되지 않은 액션 유형 제외됨: {t}"));
                }
            }
        }
        json!({
            "ok": true,
            "tier": "bridge",
            "summary": parsed.get("summary").and_then(Value::as_str).unwrap_or("웹 AI 브릿지 계획 검증 완료"),
            "advisory_title": parsed.get("advisory_title").and_then(Value::as_str).unwrap_or("웹 AI 전술 제안"),
            "advisory_lines": parsed.get("advisory_lines").cloned().unwrap_or_else(|| json!([])),
            "actions": clean_actions,
            "preview_lines": previews,
            "warnings": warnings,
        })
    }

    fn plan_ai_byok(&self, prompt: &str) -> Value {
        let prov = self.get_setting(AI_PROVIDER_KEY, "gemini");
        let model = self.get_setting(AI_MODEL_KEY, "gemini-2.5-flash");
        let base_url = self.get_setting(AI_BASE_URL_KEY, "").trim_end_matches('/').to_string();
        let api_key = self.get_setting(AI_API_KEY_SETTING, "");

        if prov != "ollama" && api_key.trim().is_empty() {
            let mut fallback = self.plan_ai_local_rules(prompt);
            if let Some(obj) = fallback.as_object_mut() {
                obj.insert(
                    "warnings".into(),
                    json!(["API 키가 저장되지 않아 무료 오프라인 코파일럿으로 즉시 처리했습니다. (3번 탭에서 Gemini/OpenAI 키 또는 로컬 Ollama를 설정할 수 있습니다.)"]),
                );
            }
            return fallback;
        }

        let sys_prompt = self
            .build_ai_bridge_prompt(prompt)
            .get("prompt")
            .and_then(Value::as_str)
            .unwrap_or(prompt)
            .to_string();

        let llm_res: Result<String, String> = match prov.as_str() {
            "ollama" => {
                let url = format!(
                    "{}/api/chat",
                    if base_url.is_empty() { "http://127.0.0.1:11434" } else { &base_url }
                );
                let body = json!({
                    "model": if model.is_empty() { "qwen2.5:7b" } else { &model },
                    "stream": false,
                    "format": "json",
                    "messages": [{"role": "user", "content": sys_prompt}],
                });
                winhttp_request(
                    "POST",
                    &url,
                    "PlayAssistantNative/4.2",
                    &[("Content-Type", "application/json")],
                    Some(body.to_string().as_bytes()),
                    25000,
                )
                .and_then(|r| {
                    if r.status != 200 {
                        Err(format!("Ollama 응답 오류 (HTTP {})", r.status))
                    } else {
                        serde_json::from_str::<Value>(&r.body)
                            .ok()
                            .and_then(|v| v["message"]["content"].as_str().map(String::from))
                            .ok_or_else(|| "Ollama JSON 응답 파싱 실패".into())
                    }
                })
            }
            "openai" => {
                let url = format!(
                    "{}/chat/completions",
                    if base_url.is_empty() { "https://api.openai.com/v1" } else { &base_url }
                );
                let auth = format!("Bearer {}", api_key.trim());
                let body = json!({
                    "model": if model.is_empty() { "gpt-4o-mini" } else { &model },
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": sys_prompt}],
                });
                winhttp_request(
                    "POST",
                    &url,
                    "PlayAssistantNative/4.2",
                    &[("Content-Type", "application/json"), ("Authorization", &auth)],
                    Some(body.to_string().as_bytes()),
                    25000,
                )
                .and_then(|r| {
                    if r.status != 200 {
                        Err(format!("OpenAI 호환 API 오류 (HTTP {})", r.status))
                    } else {
                        serde_json::from_str::<Value>(&r.body)
                            .ok()
                            .and_then(|v| v["choices"][0]["message"]["content"].as_str().map(String::from))
                            .ok_or_else(|| "OpenAI 응답 파싱 실패".into())
                    }
                })
            }
            _ => {
                let m = if model.is_empty() { "gemini-2.5-flash" } else { &model };
                let root_u = if base_url.is_empty() {
                    "https://generativelanguage.googleapis.com/v1beta"
                } else {
                    &base_url
                };
                let url = format!("{root_u}/models/{m}:generateContent?key={}", api_key.trim());
                let body = json!({
                    "contents": [{"parts": [{"text": sys_prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json"},
                });
                winhttp_request(
                    "POST",
                    &url,
                    "PlayAssistantNative/4.2",
                    &[("Content-Type", "application/json")],
                    Some(body.to_string().as_bytes()),
                    25000,
                )
                .and_then(|r| {
                    if r.status != 200 {
                        Err(format!("Gemini API 오류 (HTTP {})", r.status))
                    } else {
                        serde_json::from_str::<Value>(&r.body)
                            .ok()
                            .and_then(|v| {
                                v["candidates"][0]["content"]["parts"][0]["text"]
                                    .as_str()
                                    .map(String::from)
                            })
                            .ok_or_else(|| "Gemini 응답 파싱 실패".into())
                    }
                })
            }
        };

        match llm_res {
            Ok(raw_json) => {
                let mut res = self.parse_ai_bridge_json(&raw_json);
                if let Some(obj) = res.as_object_mut() {
                    obj.insert("tier".into(), json!(prov));
                }
                res
            }
            Err(e) => {
                let mut fallback = self.plan_ai_local_rules(prompt);
                if let Some(obj) = fallback.as_object_mut() {
                    obj.insert(
                        "warnings".into(),
                        json!([format!("외부 AI 호출 실패({e}) → 오프라인 코파일럿으로 자동 대체했습니다.")]),
                    );
                }
                fallback
            }
        }
    }

    pub fn apply_ai_actions(&mut self, body: &Value) -> Result<Value, String> {
        self.ensure_ai_schema();
        let Some(actions) = body.get("actions").and_then(Value::as_array) else {
            return Err("적용할 actions 배열이 없습니다.".into());
        };
        if actions.is_empty() {
            return Err("적용할 작업이 비어 있습니다.".into());
        }
        let prompt = body.get("prompt").and_then(Value::as_str).unwrap_or("");
        let tier = body.get("tier").and_then(Value::as_str).unwrap_or("local");
        let summary = body.get("summary").and_then(Value::as_str).unwrap_or("AI 전술 명령 반영");

        let mut undo_ops: Vec<Value> = Vec::new();
        let mut applied_lines: Vec<String> = Vec::new();
        let mut need_refresh_catalog = false;

        for act in actions {
            let atype = act.get("type").and_then(Value::as_str).unwrap_or("");
            match atype {
                "switch_profile" => {
                    let prev_pid = self.active_profile().profile_id;
                    let pid = act.get("profile_id").and_then(Value::as_i64).unwrap_or(prev_pid);
                    if let Ok(np) = self.switch_profile(pid) {
                        undo_ops.push(json!({"op": "switch_profile", "profile_id": prev_pid}));
                        applied_lines.push(format!("활성 프로필 전환 → {}", np.display_tag));
                    }
                }
                "create_profile" => {
                    let prev_pid = self.active_profile().profile_id;
                    let nm = act.get("profile_name").and_then(Value::as_str).unwrap_or("신규 프로필");
                    let ck = act
                        .get("character_key")
                        .and_then(Value::as_str)
                        .unwrap_or(&self.spec.rules.default_character_key)
                        .to_string();
                    let lv = act.get("character_level").and_then(Value::as_i64).unwrap_or(1);
                    if let Ok(np) = self.create_profile(nm, &ck, lv) {
                        undo_ops.push(json!({"op": "delete_created_profile", "created_id": np.profile_id, "prev_id": prev_pid}));
                        applied_lines.push(format!("새 프로필 생성 및 전환 → {}", np.display_tag));
                    }
                }
                "set_active_build" => {
                    let prof = self.active_profile();
                    let bid = act.get("build_id").and_then(Value::as_str).unwrap_or("mf_archetype_survival_medic");
                    undo_ops.push(json!({"op": "set_active_build", "profile_id": prof.profile_id, "build_id": prof.active_build_id}));
                    let _ = self.conn.execute(
                        "UPDATE HA_UserProfile SET active_build_id=?1, updated_at=datetime('now') WHERE profile_id=?2",
                        params![bid, prof.profile_id],
                    );
                    applied_lines.push(format!("활성 육성 빌드 적용 → {bid}"));
                }
                "save_custom_mastery_build" => {
                    let prof = self.active_profile();
                    let prev_bid = prof.active_build_id.clone();
                    match self.save_custom_mastery_build(act) {
                        Ok(res) => {
                            let new_bid = res
                                .get("build_id")
                                .and_then(Value::as_str)
                                .unwrap_or("")
                                .to_string();
                            let bname = res.get("name").and_then(Value::as_str).unwrap_or(&new_bid);
                            let pts = res.get("total_points").and_then(Value::as_i64).unwrap_or(0);
                            undo_ops.push(json!({
                                "op": "delete_custom_build",
                                "profile_id": prof.profile_id,
                                "created_build_id": new_bid,
                                "prev_build_id": prev_bid,
                            }));
                            applied_lines.push(format!(
                                "커스텀 숙련 트리 저장 & 인게임 [ 오버레이 활성화 → '{bname}' ({pts}pt)"
                            ));
                        }
                        Err(e) => {
                            applied_lines.push(format!("커스텀 숙련 빌드 저장 건너뜀: {e}"));
                        }
                    }
                }
                "optimize_and_apply_raid_route" => {
                    let mid = act
                        .get("map_id")
                        .and_then(Value::as_str)
                        .filter(|s| !s.is_empty())
                        .map(String::from)
                        .unwrap_or_else(|| self.active_map_id.clone());
                    let include_keys = act
                        .get("include_keys")
                        .and_then(Value::as_bool)
                        .unwrap_or(true);
                    let max_nodes = act
                        .get("max_nodes")
                        .and_then(Value::as_u64)
                        .unwrap_or(6)
                        .clamp(1, 10) as usize;
                    let prev_wps: Vec<Value> = self
                        .temp_waypoints
                        .iter()
                        .filter(|w| w.map_id == mid)
                        .map(|w| json!({"nx": w.nx, "ny": w.ny, "label": w.label}))
                        .collect();

                    let mp = self.build_map_pins_json(&mid);
                    let mut nodes: Vec<Value> = Vec::new();
                    if let Some(qpins) = mp.get("pins").and_then(Value::as_array) {
                        for p in qpins {
                            if nodes.len() >= max_nodes {
                                break;
                            }
                            if !p.get("is_active").and_then(Value::as_bool).unwrap_or(false) {
                                continue;
                            }
                            if let (Some(nx), Some(ny)) = (
                                p.get("nx").and_then(Value::as_f64),
                                p.get("ny").and_then(Value::as_f64),
                            ) {
                                let lbl = p
                                    .get("title_ko")
                                    .and_then(Value::as_str)
                                    .unwrap_or("의뢰")
                                    .chars()
                                    .take(14)
                                    .collect::<String>();
                                nodes.push(json!({"label": lbl, "nx": nx, "ny": ny, "floor_id": "surface"}));
                            }
                        }
                    }
                    if include_keys && nodes.len() < max_nodes {
                        if let Some(dpins) = mp.get("dungeon_tactical_pins").and_then(Value::as_array) {
                            for dp in dpins {
                                if nodes.len() >= max_nodes {
                                    break;
                                }
                                let kind = dp.get("kind").and_then(Value::as_str).unwrap_or("");
                                if kind != "key_spawn" && kind != "entrance" {
                                    continue;
                                }
                                if let (Some(nx), Some(ny)) = (
                                    dp.get("nx").and_then(Value::as_f64),
                                    dp.get("ny").and_then(Value::as_f64),
                                ) {
                                    let lbl = dp
                                        .get("name_ko")
                                        .and_then(Value::as_str)
                                        .unwrap_or("던전 열쇠")
                                        .chars()
                                        .take(14)
                                        .collect::<String>();
                                    let fid = dp.get("floor_id").and_then(Value::as_str).unwrap_or("surface");
                                    nodes.push(json!({"label": lbl, "nx": nx, "ny": ny, "floor_id": fid}));
                                }
                            }
                        }
                    }
                    if nodes.is_empty() {
                        applied_lines.push(format!("[{mid}] 자동 동선을 구성할 활성 의뢰·열쇠 핀이 없습니다."));
                    } else {
                        match self.optimize_map_route_json(
                            &mid,
                            &json!({
                                "nodes": nodes,
                                "include_extract": true,
                                "apply_to_hud": true,
                            }),
                        ) {
                            Ok(opt) => {
                                undo_ops.push(json!({
                                    "op": "restore_temp_waypoints",
                                    "map_id": mid,
                                    "waypoints": prev_wps,
                                }));
                                let dist = opt.get("total_distance_m").and_then(Value::as_i64).unwrap_or(0);
                                let saved = opt.get("saved_meters").and_then(Value::as_i64).unwrap_or(0);
                                let cnt = opt.get("applied_count").and_then(Value::as_u64).unwrap_or(0);
                                applied_lines.push(format!(
                                    "[{mid}] 최단 동선 {cnt}개 경유지(총 {dist}m · -{saved}m 단축 + 탈출구) → 인게임 HUD 즉시 세팅 완료"
                                ));
                            }
                            Err(e) => {
                                applied_lines.push(format!("동선 최적화 실패: {e}"));
                            }
                        }
                    }
                }
                "set_weapon_preference" => {
                    let pid = self.active_profile().profile_id;
                    let prev_w = self.get_weapon_preference(pid);
                    let next_w = act.get("weapon_pref").and_then(Value::as_str).unwrap_or("auto");
                    undo_ops.push(json!({"op": "set_weapon_pref", "profile_id": pid, "weapon_pref": prev_w}));
                    self.set_weapon_preference(pid, next_w);
                    applied_lines.push(format!("선호 무기 트리 전환 → {next_w}"));
                }
                "set_professions" => {
                    let prof = self.active_profile();
                    undo_ops.push(json!({
                        "op": "restore_professions",
                        "profile_id": prof.profile_id,
                        "p1": prof.primary_profession,
                        "l1": prof.primary_prof_level,
                        "p2": prof.secondary_profession,
                        "l2": prof.secondary_prof_level,
                    }));
                    let p1 = act.get("primary").and_then(Value::as_str).unwrap_or("");
                    let p2 = act.get("secondary").and_then(Value::as_str).unwrap_or("");
                    let mut pairs = Vec::new();
                    if !p1.is_empty() {
                        pairs.push((p1.to_string(), prof.primary_prof_level.max(1)));
                    }
                    if !p2.is_empty() && p2 != p1 {
                        pairs.push((p2.to_string(), prof.secondary_prof_level.max(1)));
                    }
                    self.set_equipped_professions_list(&pairs);
                    applied_lines.push(format!("장착 직업 갱신 → {p1} {p2}"));
                }
                "upsert_custom_item" => {
                    let iid = act.get("item_id").and_then(Value::as_str).unwrap_or("");
                    let ko = act.get("ko").and_then(Value::as_str).unwrap_or(iid);
                    let en = act.get("en").and_then(Value::as_str).unwrap_or(ko);
                    let cat = act.get("category").and_then(Value::as_str).unwrap_or("Generic");
                    let price = act.get("price").and_then(Value::as_i64).unwrap_or(0).max(0);
                    let stack = act.get("stack").and_then(Value::as_i64).unwrap_or(1).max(1);
                    if !iid.is_empty() {
                        let existed: bool = self
                            .conn
                            .query_row("SELECT 1 FROM items WHERE id=?1", params![iid], |_| Ok(true))
                            .optional()
                            .ok()
                            .flatten()
                            .unwrap_or(false);
                        if !existed {
                            undo_ops.push(json!({"op": "delete_custom_item", "item_id": iid}));
                        }
                        let _ = self.conn.execute(
                            "INSERT OR REPLACE INTO HA_CustomItem(item_id, en, ko, category, price, stack, updated_at)
                             VALUES(?1, ?2, ?3, ?4, ?5, ?6, datetime('now'))",
                            params![iid, en, ko, cat, price, stack],
                        );
                        let _ = self.conn.execute(
                            "INSERT OR REPLACE INTO items(id, en, ko, base_ko, category, rarity, price, stack, quests, active)
                             VALUES(?1, ?2, ?3, ?3, ?4, 'Common', ?5, ?6, '[]', 1)",
                            params![iid, en, ko, cat, price, stack],
                        );
                        need_refresh_catalog = true;
                        applied_lines.push(format!("커스텀 아이템 등록: {ko} ({iid})"));
                    }
                }
                "add_item_alias" => {
                    let iid = act.get("item_id").and_then(Value::as_str).unwrap_or("");
                    let al = act.get("alias").and_then(Value::as_str).unwrap_or("").trim();
                    let norm = normalize_lookup_key(al);
                    if !iid.is_empty() && !norm.is_empty() {
                        undo_ops.push(json!({"op": "delete_alias", "item_id": iid, "normalized": norm}));
                        let _ = self.conn.execute(
                            "INSERT INTO aliases(id, name, normalized) VALUES(?1, ?2, ?3)",
                            params![iid, al, norm],
                        );
                        need_refresh_catalog = true;
                        applied_lines.push(format!("OCR 별칭 추가: '{al}' → {iid}"));
                    }
                }
                "set_item_target" => {
                    let pid = self.active_profile().profile_id;
                    let iid = act.get("item_id").and_then(Value::as_str).unwrap_or("");
                    let tq = act.get("target_qty").and_then(Value::as_i64);
                    let prev_tq: Option<i64> = self
                        .conn
                        .query_row(
                            "SELECT custom_target_qty FROM HA_ProfilePreference WHERE profile_id=?1 AND item_id=?2",
                            params![pid, iid],
                            |r| r.get(0),
                        )
                        .optional()
                        .ok()
                        .flatten()
                        .flatten();
                    undo_ops.push(json!({"op": "restore_target", "profile_id": pid, "item_id": iid, "target_qty": prev_tq}));
                    let _ = self.update_item_pref(iid, None, Some(tq), None);
                    applied_lines.push(format!("개인 목표 수량 반영: {iid} → {:?}", tq));
                }
                "set_item_lock" => {
                    let pid = self.active_profile().profile_id;
                    let iid = act.get("item_id").and_then(Value::as_str).unwrap_or("");
                    let lck = act.get("locked").and_then(Value::as_bool).unwrap_or(true);
                    let prev_lck: bool = self
                        .conn
                        .query_row(
                            "SELECT locked FROM HA_ProfilePreference WHERE profile_id=?1 AND item_id=?2",
                            params![pid, iid],
                            |r| Ok(r.get::<_, i64>(0)? != 0),
                        )
                        .unwrap_or(false);
                    undo_ops.push(json!({"op": "restore_lock", "profile_id": pid, "item_id": iid, "locked": prev_lck}));
                    let _ = self.update_item_pref(iid, Some(lck), None, None);
                    applied_lines.push(format!("아이템 보호 잠금 변경: {iid} → {lck}"));
                }
                "update_overlay_settings" => {
                    if let Some(hp) = act.get("high_price").and_then(Value::as_i64) {
                        let prev_hp = self.high_price_threshold();
                        undo_ops.push(json!({"op": "restore_setting", "k": "hover.price.v1", "v": prev_hp.to_string()}));
                        self.set_setting("hover.price.v1", &hp.max(1).to_string());
                        applied_lines.push(format!("고가 기준가 → {}", self.spec.format_currency(hp)));
                    }
                }
                "update_quest_status" => {
                    let pid = self.active_profile().profile_id;
                    let qk = act.get("quest_key").or_else(|| act.get("quest_id")).and_then(Value::as_str).unwrap_or("");
                    let st = act.get("state").or_else(|| act.get("status")).and_then(Value::as_str).unwrap_or("in_progress");
                    if !qk.is_empty() {
                        let prev_st: Option<String> = self
                            .conn
                            .query_row(
                                "SELECT status FROM HA_UserQuestProgress WHERE profile_id=?1 AND quest_id=?2",
                                params![pid, qk],
                                |r| r.get(0),
                            )
                            .optional()
                            .ok()
                            .flatten();
                        undo_ops.push(json!({"op": "restore_quest", "profile_id": pid, "quest_id": qk, "status": prev_st}));
                        let _ = self.conn.execute(
                            "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed, last_source, updated_at)
                             VALUES(?1, ?2, ?3, 1, 'ai_copilot', datetime('now'))",
                            params![pid, qk, st],
                        );
                        applied_lines.push(format!("퀘스트 상태 변경: {qk} → {st}"));
                    }
                }
                _ => {}
            }
        }

        if need_refresh_catalog {
            self.refresh_catalog_cache();
        }
        let pid = self.active_profile().profile_id;
        let _ = self.conn.execute(
            "INSERT INTO HA_AiActionLog(profile_id, tier, prompt_text, summary, actions_json, undo_json, undone)
             VALUES(?1, ?2, ?3, ?4, ?5, ?6, 0)",
            params![
                pid,
                tier,
                prompt,
                summary,
                serde_json::to_string(actions).unwrap_or_else(|_| "[]".into()),
                serde_json::to_string(&undo_ops).unwrap_or_else(|_| "[]".into()),
            ],
        );
        let log_id = self.conn.last_insert_rowid();
        self.bump_revision();
        Ok(json!({
            "ok": true,
            "log_id": log_id,
            "applied": applied_lines,
            "message": format!("AI 명령 {}건 적용 완료 (1클릭 되돌리기 가능)", applied_lines.len()),
        }))
    }

    pub fn undo_ai_action(&mut self, target_log_id: Option<i64>) -> Result<Value, String> {
        self.ensure_ai_schema();
        let pid = self.active_profile().profile_id;
        let row: Option<(i64, String, String)> = if let Some(lid) = target_log_id.filter(|&v| v > 0) {
            self.conn
                .query_row(
                    "SELECT log_id, summary, undo_json FROM HA_AiActionLog WHERE log_id=?1 AND undone=0",
                    params![lid],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
                )
                .optional()
                .ok()
                .flatten()
        } else {
            self.conn
                .query_row(
                    "SELECT log_id, summary, undo_json FROM HA_AiActionLog WHERE profile_id=?1 AND undone=0 ORDER BY log_id DESC LIMIT 1",
                    params![pid],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
                )
                .optional()
                .ok()
                .flatten()
        };
        let Some((lid, sum, undo_str)) = row else {
            return Err("되돌릴 AI 명령 이력이 없습니다.".into());
        };
        let undo_ops: Vec<Value> = serde_json::from_str(&undo_str).unwrap_or_default();
        let mut refresh_cat = false;
        for op in undo_ops.iter().rev() {
            match op.get("op").and_then(Value::as_str).unwrap_or("") {
                "switch_profile" => {
                    if let Some(p) = op.get("profile_id").and_then(Value::as_i64) {
                        let _ = self.switch_profile(p);
                    }
                }
                "delete_created_profile" => {
                    if let Some(prev) = op.get("prev_id").and_then(Value::as_i64) {
                        let _ = self.switch_profile(prev);
                    }
                    if let Some(cid) = op.get("created_id").and_then(Value::as_i64) {
                        let _ = self.conn.execute("DELETE FROM HA_UserProfile WHERE profile_id=?1", params![cid]);
                    }
                }
                "set_active_build" => {
                    let p = op.get("profile_id").and_then(Value::as_i64).unwrap_or(pid);
                    let b = op.get("build_id").and_then(Value::as_str).unwrap_or("");
                    let _ = self.conn.execute("UPDATE HA_UserProfile SET active_build_id=?1 WHERE profile_id=?2", params![b, p]);
                }
                "delete_custom_build" => {
                    if let Some(cbid) = op.get("created_build_id").and_then(Value::as_str) {
                        let _ = self.delete_custom_mastery_build(cbid);
                    }
                    let p = op.get("profile_id").and_then(Value::as_i64).unwrap_or(pid);
                    if let Some(pb) = op.get("prev_build_id").and_then(Value::as_str) {
                        if !pb.is_empty() {
                            let _ = self.conn.execute(
                                "UPDATE HA_UserProfile SET active_build_id=?1 WHERE profile_id=?2",
                                params![pb, p],
                            );
                        }
                    }
                }
                "restore_temp_waypoints" => {
                    if let Some(mid) = op.get("map_id").and_then(Value::as_str) {
                        self.clear_temp_waypoints(Some(mid));
                        if let Some(arr) = op.get("waypoints").and_then(Value::as_array) {
                            for w in arr {
                                if let (Some(nx), Some(ny)) = (
                                    w.get("nx").and_then(Value::as_f64),
                                    w.get("ny").and_then(Value::as_f64),
                                ) {
                                    let lbl = w.get("label").and_then(Value::as_str).unwrap_or("");
                                    self.add_temp_waypoint(mid, nx, ny, lbl);
                                }
                            }
                        }
                    }
                }
                "set_weapon_pref" => {
                    let p = op.get("profile_id").and_then(Value::as_i64).unwrap_or(pid);
                    let w = op.get("weapon_pref").and_then(Value::as_str).unwrap_or("auto");
                    self.set_weapon_preference(p, w);
                }
                "restore_professions" => {
                    let p = op.get("profile_id").and_then(Value::as_i64).unwrap_or(pid);
                    let p1 = op.get("p1").and_then(Value::as_str).unwrap_or("");
                    let l1 = op.get("l1").and_then(Value::as_i64).unwrap_or(1);
                    let p2 = op.get("p2").and_then(Value::as_str).unwrap_or("");
                    let l2 = op.get("l2").and_then(Value::as_i64).unwrap_or(1);
                    let _ = self.conn.execute(
                        "UPDATE HA_UserProfile SET primary_profession=?1, primary_prof_level=?2, secondary_profession=?3, secondary_prof_level=?4 WHERE profile_id=?5",
                        params![p1, l1, p2, l2, p],
                    );
                }
                "delete_custom_item" => {
                    if let Some(iid) = op.get("item_id").and_then(Value::as_str) {
                        let _ = self.conn.execute("DELETE FROM HA_CustomItem WHERE item_id=?1", params![iid]);
                        let _ = self.conn.execute("DELETE FROM items WHERE id=?1", params![iid]);
                        refresh_cat = true;
                    }
                }
                "delete_alias" => {
                    if let (Some(iid), Some(nm)) = (
                        op.get("item_id").and_then(Value::as_str),
                        op.get("normalized").and_then(Value::as_str),
                    ) {
                        let _ = self.conn.execute("DELETE FROM aliases WHERE id=?1 AND normalized=?2", params![iid, nm]);
                        refresh_cat = true;
                    }
                }
                "restore_target" => {
                    if let Some(iid) = op.get("item_id").and_then(Value::as_str) {
                        let tq = op.get("target_qty").and_then(Value::as_i64);
                        let _ = self.update_item_pref(iid, None, Some(tq), None);
                    }
                }
                "restore_lock" => {
                    if let Some(iid) = op.get("item_id").and_then(Value::as_str) {
                        let lck = op.get("locked").and_then(Value::as_bool).unwrap_or(false);
                        let _ = self.update_item_pref(iid, Some(lck), None, None);
                    }
                }
                "restore_setting" => {
                    if let (Some(k), Some(v)) = (
                        op.get("k").and_then(Value::as_str),
                        op.get("v").and_then(Value::as_str),
                    ) {
                        self.set_setting(k, v);
                    }
                }
                "restore_quest" => {
                    let p = op.get("profile_id").and_then(Value::as_i64).unwrap_or(pid);
                    if let Some(qid) = op.get("quest_id").and_then(Value::as_str) {
                        if let Some(st) = op.get("status").and_then(Value::as_str) {
                            let _ = self.conn.execute(
                                "UPDATE HA_UserQuestProgress SET status=?1 WHERE profile_id=?2 AND quest_id=?3",
                                params![st, p, qid],
                            );
                        } else {
                            let _ = self.conn.execute(
                                "DELETE FROM HA_UserQuestProgress WHERE profile_id=?1 AND quest_id=?2",
                                params![p, qid],
                            );
                        }
                    }
                }
                _ => {}
            }
        }
        if refresh_cat {
            self.refresh_catalog_cache();
        }
        let _ = self.conn.execute("UPDATE HA_AiActionLog SET undone=1 WHERE log_id=?1", params![lid]);
        self.bump_revision();
        Ok(json!({
            "ok": true,
            "undone_log_id": lid,
            "message": format!("AI 수정 되돌리기 완료: {sum}"),
        }))
    }
}
