// 3-Tier Hybrid AI Tactical Copilot Modal (v2.9.0) — Ctrl+K / Topbar '✦ AI 명령' / MiniBar '✦ AI'
//   - Strict 3-Way Domain Guardrail: ignores source-code/system, non-game off-topic, and combat-assist requests
//   - Self-Service Unregistered Item & OCR Alias Registration (`HA_CustomItem`)
//   - Multi-Angle Tactical Direction Advisor (Raid map/keys, Stash cleanup, Triage/P&L, Profession/Skin shortages)
//   - Reversible Execution (`HA_AiActionLog`) with 1-Click Undo & optional Single-Action Instant Apply

import { api } from "./api.js";
import { colorizeCurrencyHtml } from "./i18n.js";

let _modalState = {
  open: false,
  tab: "local", // 'local' | 'bridge' | 'byok'
  promptText: "",
  bridgePrompt: "",
  bridgeJson: "",
  plan: null,
  lastInstantApplied: null,
  aiConfig: null,
  history: [],
  busy: false,
};

const QUICK_PRESETS = [
  {
    label: "🧭 최단 동선 → HUD 자동 세팅",
    prompt: "이번 판 추천 맵 진행 퀘스트랑 던전 열쇠 위주로 최단 동선 짜서 인게임 HUD에 자동 세팅해줘",
  },
  {
    label: "🎮 커스텀 숙련 트리 자동 조립",
    prompt: "생존 메타 + 파밍 균형으로 Lv.50 기준 커스텀 숙련 트리 조립해서 플래너에 저장해줘",
  },
  {
    label: "🧹 창고 안전 정리·판매 추천",
    prompt: "창고 여유 칸 확보하려면 손해 안 보고 뭐부터 처분할지 추천해줘",
  },
  {
    label: "🛠 직업 등급·스킨 재료",
    prompt: "내 직업 다음 등급이랑 발견 스킨 만들려면 부족한 재료 추천해줘",
  },
  {
    label: "➕ 미등록 아이템 등록",
    prompt: "미등록 아이템 '은도금 성배' 영문 Silver Chalice 기준가 18실 1스택 귀중품 목표 2개 보호 추가해줘",
  },
  {
    label: "🔗 OCR 별칭 연결",
    prompt: "OCR '0법풀' 뜨면 '조잡한 앰풀' 별칭으로 연결해줘",
  },
];

export function isAICommandModalOpen() {
  return _modalState.open;
}

export function closeAICommandModal() {
  _modalState.open = false;
  document.getElementById("ai-modal-backdrop")?.classList.add("hidden");
  document.getElementById("ai-modal-root")?.classList.add("hidden");
}

async function refreshAiMeta() {
  const [cfg, histRes] = await Promise.all([
    api.aiConfig().catch(() => null),
    api.aiHistory(6).catch(() => ({ history: [] })),
  ]);
  if (cfg) _modalState.aiConfig = cfg;
  _modalState.history = histRes?.history || [];
}

export async function openAICommandModal({ esc, toast, onApplied, initialPrompt = "" }) {
  _modalState.open = true;
  _modalState.plan = null;
  _modalState.lastInstantApplied = null;
  if (initialPrompt) {
    _modalState.promptText = initialPrompt;
  }
  document.getElementById("ai-modal-backdrop")?.classList.remove("hidden");
  document.getElementById("ai-modal-root")?.classList.remove("hidden");

  await refreshAiMeta();
  renderModal({ esc, toast, onApplied });
  document.getElementById("ai-prompt-input")?.focus();
}

function renderResultCard(esc) {
  if (_modalState.lastInstantApplied) {
    const inst = _modalState.lastInstantApplied;
    return `
      <div class="settings-section" style="margin-top:12px; border-color:var(--green); background:rgba(83,242,145,0.08)">
        <div class="row-between" style="margin-bottom:6px">
          <strong style="color:var(--green)">⚡ 단건 즉시 반영 완료 · ${esc(inst.message)}</strong>
          <button type="button" class="btn btn-ghost btn-sm" data-ai-undo-id="${inst.log_id}">↩ 바로 되돌리기</button>
        </div>
        ${(inst.applied || []).map((ln) => `<div style="font-size:12.5px; padding:2px 0">• ${colorizeCurrencyHtml(ln)}</div>`).join("")}
      </div>
    `;
  }

  const plan = _modalState.plan;
  if (!plan) return "";

  const warnHtml = (plan.warnings || []).length
    ? `<div style="padding:8px 10px; border-radius:8px; background:rgba(251,191,36,0.10); border:1px solid rgba(251,191,36,0.4); color:#FDE68A; font-size:12px; margin-bottom:8px">
        ${plan.warnings.map((w) => `<div>⚠ ${esc(w)}</div>`).join("")}
      </div>`
    : "";

  if (!plan.ok) {
    const isGuard = Boolean(plan.blocked_reason);
    const reasonBadge =
      plan.blocked_reason === "code_or_system"
        ? "소스코드·시스템 수정 차단"
        : plan.blocked_reason === "combat_policy"
        ? "비전투·EAC 안전 원칙"
        : plan.blocked_reason === "off_topic"
        ? "게임 외 요청 무시"
        : "";
    return `
      <div class="settings-section" style="margin-top:12px; border-color:${isGuard ? "rgba(251,191,36,0.5)" : "rgba(239,68,68,0.45)"}">
        ${
          isGuard
            ? `<div class="row-between" style="margin-bottom:6px">
                 <strong style="color:#FBBF24">🛡 도메인 가드레일 작동 · 요청 무시됨</strong>
                 <span class="badge badge-quest">${esc(reasonBadge)}</span>
               </div>`
            : ""
        }
        ${warnHtml}
        <div style="color:${isGuard ? "#FDE68A" : "#FCA5A5"}; font-size:12.5px">${esc(plan.error || plan.summary)}</div>
      </div>
    `;
  }

  const advLines = plan.advisory_lines || [];
  const advHtml = advLines.length
    ? `
      <div style="padding:10px 12px; border-radius:8px; background:rgba(83,180,255,0.08); border:1px solid rgba(83,180,255,0.30); margin-bottom:${(plan.actions || []).length ? "10px" : "4px"}">
        <div style="font-weight:800; color:var(--blue); font-size:13px; margin-bottom:6px">
          🧭 ${esc(plan.advisory_title || "맞춤 플레이 방향 추천")}
        </div>
        ${advLines
          .map((ln) => `<div style="font-size:12.5px; line-height:1.55; padding:2px 0; color:var(--text-0)">${colorizeCurrencyHtml(ln)}</div>`)
          .join("")}
      </div>
    `
    : "";

  const linesHtml = (plan.preview_lines || [])
    .map(
      (ln, idx) =>
        `<div style="padding:4px 0; font-size:12.5px"><span class="badge badge-essential mono" style="margin-right:6px">${idx + 1}</span>${colorizeCurrencyHtml(ln)}</div>`
    )
    .join("");

  const actionsFooter = (plan.actions || []).length
    ? `
      <div style="margin-bottom:10px">${linesHtml}</div>
      <div class="chip-row" style="gap:8px; justify-content:flex-end">
        <button type="button" class="btn btn-ghost btn-sm" id="btn-ai-clear-plan">닫기</button>
        <button type="button" class="btn btn-primary btn-sm" id="btn-ai-apply-plan" ${_modalState.busy ? "disabled" : ""}>확인 · 그대로 적용 (${plan.actions.length}건)</button>
      </div>
    `
    : `
      <div class="chip-row" style="justify-content:flex-end; margin-top:6px">
        <button type="button" class="btn btn-ghost btn-sm" id="btn-ai-clear-plan">브리핑 닫기</button>
      </div>
    `;

  return `
    <div class="settings-section" style="margin-top:12px; border-color:var(--green); background:rgba(83,242,145,0.05)">
      <div class="row-between" style="margin-bottom:8px">
        <strong style="color:var(--green)">✔ ${esc(plan.summary)}</strong>
        <span class="badge badge-neutral mono">${esc(plan.tier.toUpperCase())}</span>
      </div>
      ${warnHtml}
      ${advHtml}
      ${actionsFooter}
    </div>
  `;
}

function renderUndoStrip(esc) {
  const activeHist = (_modalState.history || []).filter((h) => !h.undone);
  if (!activeHist.length) return "";
  const latest = activeHist[0];
  return `
    <div class="row-between" style="margin-top:10px; padding:8px 10px; border-radius:8px; background:rgba(255,255,255,0.03); border:1px solid var(--border-0); font-size:12px">
      <div class="muted" style="min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap">
        최근 AI 수정: <strong style="color:var(--text-0)">${esc(latest.summary)}</strong>
        ${latest.prompt_text ? ` · "${esc(latest.prompt_text.slice(0, 42))}"` : ""}
      </div>
      <button type="button" class="btn btn-ghost btn-sm" data-ai-undo-id="${latest.log_id}" style="flex-shrink:0; margin-left:8px" ${_modalState.busy ? "disabled" : ""}>
        ↩ 직전 수정 되돌리기
      </button>
    </div>
  `;
}

function renderModal({ esc, toast, onApplied }) {
  const host = document.getElementById("ai-modal-root");
  if (!host) return;

  const cfg = _modalState.aiConfig || {
    provider: "gemini",
    model: "gemini-2.5-flash",
    base_url: "",
    has_api_key: false,
    api_key_masked: "",
    auto_apply_single: false,
    providers: [],
  };

  const tabBtn = (id, label, sub) => `
    <button type="button" class="btn ${_modalState.tab === id ? "btn-primary" : "btn-ghost"} btn-sm" data-ai-tab="${id}" style="flex:1">
      ${label} <span class="muted" style="font-size:10.5px; margin-left:4px">${sub}</span>
    </button>
  `;

  const presetChipsHtml = `
    <div class="chip-row" style="gap:6px; flex-wrap:wrap; margin:8px 0">
      ${QUICK_PRESETS.map(
        (p, i) =>
          `<button type="button" class="btn btn-ghost btn-sm" data-ai-preset="${i}" style="font-size:11px">${esc(p.label)}</button>`
      ).join("")}
    </div>
  `;

  const instantToggleHtml = `
    <label class="muted" style="display:flex; align-items:center; gap:6px; font-size:12px; margin:6px 0 10px; cursor:pointer">
      <input type="checkbox" id="chk-ai-instant-single" ${cfg.auto_apply_single ? "checked" : ""} />
      단건 수정(미등록 아이템 추가·별칭·단일 설정 등)은 미리보기 없이 즉시 반영 <span class="mono" style="color:var(--green)">(1클릭 되돌리기 지원)</span>
    </label>
  `;

  let bodyHtml = "";
  if (_modalState.tab === "local") {
    bodyHtml = `
      <div class="muted" style="font-size:12px; margin-bottom:8px">
        API 키·토큰·인터넷 없이 <strong>0ms 무료 오프라인</strong>으로 <strong>미등록 아이템 DB 등록·OCR 별칭 연결</strong>, <strong>출격/창고 정리/직업·스킨 방향 추천</strong>, 비전투 빌드·프로필·설정을 처리합니다.
      </div>
      <textarea id="ai-prompt-input" class="text-input" rows="3" style="width:100%; resize:vertical" placeholder="예: 미등록 아이템 '은도금 성배' 18실 1스택 귀중품 추가해줘 / 이번 판 어디 가서 뭐 파밍할지 추천해줘">${esc(_modalState.promptText)}</textarea>
      ${presetChipsHtml}
      ${instantToggleHtml}
      <button type="button" class="btn btn-primary" id="btn-ai-run-local" style="width:100%" ${_modalState.busy ? "disabled" : ""}>실행 (무료 · 오프라인 · Ctrl+Enter)</button>
    `;
  } else if (_modalState.tab === "bridge") {
    bodyHtml = `
      <div class="muted" style="font-size:12px; margin-bottom:8px">
        <strong>토큰 비용 0원:</strong> 실시간 창고·퀘스트·직업 브리핑이 담긴 프롬프트를 복사해 무료 웹 ChatGPT·Gemini·Claude에 묻고, 돌아온 JSON만 붙여넣으면 검증 후 적용됩니다.
      </div>
      <textarea id="ai-prompt-input" class="text-input" rows="2" style="width:100%; resize:vertical" placeholder="복잡한 파밍 전략·미등록 패치 아이템 정리·맞춤 빌드 요청 입력">${esc(_modalState.promptText)}</textarea>
      ${presetChipsHtml}
      <div class="chip-row" style="gap:6px; margin:6px 0; flex-wrap:wrap">
        <button type="button" class="btn btn-primary btn-sm" id="btn-ai-make-bridge">1. 무료 웹 AI용 전체 상태 팩 복사 (토큰 0원)</button>
        <button type="button" class="btn btn-ghost btn-sm" id="btn-ai-copy-ctx-only">📋 내 캐릭터·창고·퀘스트 요약만 복사</button>
      </div>
      ${
        _modalState.bridgePrompt
          ? `<details open style="margin-bottom:8px"><summary class="muted" style="cursor:pointer; font-size:11.5px">생성된 프롬프트 (${_modalState.bridgePrompt.length}자)</summary><textarea readonly class="text-input mono" rows="4" style="width:100%; font-size:11px; margin-top:4px">${esc(_modalState.bridgePrompt)}</textarea></details>`
          : ""
      }
      <label class="field-label" style="display:block; margin-top:6px">
        2. 웹 AI가 답변한 JSON 붙여넣기
        <textarea id="ai-bridge-json" class="text-input mono" rows="4" style="width:100%; margin-top:4px; font-size:11.5px" placeholder='{"summary":"...", "advisory_lines":[...], "actions":[...]}'>${esc(_modalState.bridgeJson)}</textarea>
      </label>
      <button type="button" class="btn btn-primary" id="btn-ai-parse-bridge" style="width:100%; margin-top:8px">JSON 검증 & 결과 보기</button>
    `;
  } else {
    const provOpts = (cfg.providers || [])
      .map((p) => `<option value="${esc(p.id)}" ${cfg.provider === p.id ? "selected" : ""}>${esc(p.label)}</option>`)
      .join("");
    bodyHtml = `
      <div class="muted" style="font-size:12px; margin-bottom:8px">
        <strong>내 API 키(Gemini 무료 티어 권장 / OpenAI · 게임 GPU 점유 0%)</strong> 또는 <strong>로컬 Ollama</strong>를 연결해 자유 자연어로 질문·수정합니다.
      </div>
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:8px">
        <label class="field-label">제공자 <select id="ai-cfg-provider" class="select-input" style="width:100%; margin-top:3px">${provOpts}</select></label>
        <label class="field-label">모델 <input id="ai-cfg-model" class="text-input mono" value="${esc(cfg.model)}" style="width:100%; margin-top:3px" /></label>
      </div>
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:8px">
        <label class="field-label">Base URL <input id="ai-cfg-url" class="text-input mono" value="${esc(cfg.base_url)}" style="width:100%; margin-top:3px" /></label>
        <label class="field-label">API 키 ${cfg.has_api_key ? `<span class="badge badge-essential" style="margin-left:4px">저장됨 ${esc(cfg.api_key_masked)}</span>` : ""}
          <input id="ai-cfg-key" class="text-input mono" type="password" placeholder="${cfg.provider === "ollama" ? "Ollama는 키 불필요" : "새 키 입력 (비워두면 유지)"}" style="width:100%; margin-top:3px" />
        </label>
      </div>
      <div class="chip-row" style="gap:6px; margin-bottom:8px">
        <button type="button" class="btn btn-ghost btn-sm" id="btn-ai-save-cfg">연동 설정 저장</button>
        ${cfg.has_api_key ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-ai-clear-key">저장된 키 삭제</button>` : ""}
      </div>
      <textarea id="ai-prompt-input" class="text-input" rows="3" style="width:100%; resize:vertical" placeholder="예: 패치로 새로 나온 '심연의 인장' 26실 1스택 귀중품으로 등록하고, 이번 판 파밍 루트도 같이 추천해줘">${esc(_modalState.promptText)}</textarea>
      ${presetChipsHtml}
      ${instantToggleHtml}
      <button type="button" class="btn btn-primary" id="btn-ai-run-byok" style="width:100%" ${_modalState.busy ? "disabled" : ""}>${_modalState.busy ? "AI 코파일럿 분석 중..." : "AI 코파일럿 실행 (Ctrl+Enter)"}</button>
    `;
  }

  host.innerHTML = `
    <div class="hub-modal" style="max-width:720px; width:94vw; max-height:90vh; overflow:auto">
      <div class="row-between" style="margin-bottom:10px">
        <div>
          <div class="drawer-kicker">AI TACTICAL COPILOT · DOMAIN-SANDBOXED · Ctrl+K</div>
          <h2 style="margin:2px 0 0; font-size:18px">✦ AI 전술 코파일럿 (미등록 템 보완 · 방향 추천 · 설정 수정)</h2>
        </div>
        <button type="button" class="icon-btn" id="btn-ai-close" aria-label="닫기">✕</button>
      </div>
      <div class="chip-row" style="gap:6px; margin-bottom:12px">
        ${tabBtn("local", "1. 즉시 오프라인 코파일럿", "0원·0ms")}
        ${tabBtn("bridge", "2. 무료 웹 AI 브릿지", "토큰 0원")}
        ${tabBtn("byok", "3. API / Ollama 직결", "자유 추론")}
      </div>
      ${bodyHtml}
      ${renderResultCard(esc)}
      ${renderUndoStrip(esc)}
      <div class="muted" style="font-size:11px; margin-top:10px; padding-top:8px; border-top:1px solid rgba(255,255,255,0.08)">
        🛡 <strong>도메인 가드레일:</strong> 프로그램 소스코드·시스템·SQL 변경, 게임 외 일반 질문, 전투 보조(데미지 계산·패링·매크로) 요청은 자동 무시되며 허용된 게임 데이터만 안전하게 다룹니다.
      </div>
    </div>
  `;

  // Bindings
  host.querySelector("#btn-ai-close")?.addEventListener("click", closeAICommandModal);

  host.querySelectorAll("[data-ai-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const inp = host.querySelector("#ai-prompt-input");
      if (inp) _modalState.promptText = inp.value;
      const jb = host.querySelector("#ai-bridge-json");
      if (jb) _modalState.bridgeJson = jb.value;
      _modalState.tab = btn.dataset.aiTab;
      _modalState.plan = null;
      _modalState.lastInstantApplied = null;
      renderModal({ esc, toast, onApplied });
    });
  });

  host.querySelectorAll("[data-ai-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const preset = QUICK_PRESETS[Number(btn.dataset.aiPreset)];
      if (preset) {
        _modalState.promptText = preset.prompt;
        _modalState.plan = null;
        _modalState.lastInstantApplied = null;
        renderModal({ esc, toast, onApplied });
        host.querySelector("#ai-prompt-input")?.focus();
      }
    });
  });

  host.querySelector("#chk-ai-instant-single")?.addEventListener("change", async (e) => {
    try {
      const res = await api.saveAiConfig({ auto_apply_single: Boolean(e.target.checked) });
      _modalState.aiConfig = res.config;
    } catch (err) {
      toast(err.message, "err");
    }
  });

  const handlePlanOutcome = async (plan, promptUsed) => {
    _modalState.lastInstantApplied = null;
    if (
      plan?.ok &&
      plan.actions?.length === 1 &&
      !(plan.advisory_lines || []).length &&
      Boolean(_modalState.aiConfig?.auto_apply_single)
    ) {
      const appliedRes = await api.aiApply({
        actions: plan.actions,
        prompt: promptUsed,
        tier: plan.tier,
        summary: plan.summary,
      });
      _modalState.plan = null;
      _modalState.lastInstantApplied = appliedRes;
      await refreshAiMeta();
      toast(appliedRes.message || "단건 수정을 즉시 반영했습니다.");
      if (onApplied) await onApplied();
      return;
    }
    _modalState.plan = plan;
  };

  const runMode = async (mode) => {
    _modalState.promptText = (host.querySelector("#ai-prompt-input")?.value || "").trim();
    if (!_modalState.promptText) return toast("요청 내용을 입력하세요.", "err");
    _modalState.busy = true;
    renderModal({ esc, toast, onApplied });
    try {
      const plan = await api.aiPlan({ prompt: _modalState.promptText, mode });
      await handlePlanOutcome(plan, _modalState.promptText);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      _modalState.busy = false;
      renderModal({ esc, toast, onApplied });
    }
  };

  host.querySelector("#btn-ai-run-local")?.addEventListener("click", () => runMode("local"));
  host.querySelector("#btn-ai-run-byok")?.addEventListener("click", () => runMode("byok"));

  host.querySelector("#ai-prompt-input")?.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      if (_modalState.tab === "local") runMode("local");
      else if (_modalState.tab === "byok") runMode("byok");
    }
  });

  host.querySelector("#btn-ai-copy-ctx-only")?.addEventListener("click", async () => {
    try {
      const q = (host.querySelector("#ai-prompt-input")?.value || _modalState.promptText || "").trim();
      const res = await api.aiContextPack({ prompt: q });
      _modalState.bridgePrompt = res.context_pack || "";
      if (navigator.clipboard && _modalState.bridgePrompt) {
        await navigator.clipboard.writeText(_modalState.bridgePrompt).catch(() => {});
        toast(`내 캐릭터·숙련·창고·퀘스트 상태 팩(${res.char_count || 0}자)을 복사했습니다! 무료 ChatGPT/Gemini에 바로 붙여넣으세요.`);
      }
      renderModal({ esc, toast, onApplied });
    } catch (err) {
      toast(err.message, "err");
    }
  });

  host.querySelector("#btn-ai-make-bridge")?.addEventListener("click", async () => {
    _modalState.promptText = (host.querySelector("#ai-prompt-input")?.value || "").trim();
    if (!_modalState.promptText) return toast("먼저 요청 내용을 입력하세요.", "err");
    try {
      const res = await api.aiBridgePrompt({ prompt: _modalState.promptText });
      _modalState.bridgePrompt = res.prompt || "";
      if (navigator.clipboard && _modalState.bridgePrompt) {
        await navigator.clipboard.writeText(_modalState.bridgePrompt).catch(() => {});
        toast("프롬프트를 클립보드에 복사했습니다! 무료 ChatGPT/Gemini에 붙여넣으세요.");
      } else {
        toast("프롬프트를 생성했습니다. 아래 칸에서 복사하세요.");
      }
      renderModal({ esc, toast, onApplied });
    } catch (err) {
      toast(err.message, "err");
    }
  });

  host.querySelector("#btn-ai-parse-bridge")?.addEventListener("click", async () => {
    _modalState.bridgeJson = (host.querySelector("#ai-bridge-json")?.value || "").trim();
    if (!_modalState.bridgeJson) return toast("웹 AI의 JSON 응답을 붙여넣으세요.", "err");
    try {
      const plan = await api.aiParseJson({ raw_text: _modalState.bridgeJson });
      await handlePlanOutcome(plan, _modalState.promptText || "bridge_json");
      renderModal({ esc, toast, onApplied });
    } catch (err) {
      toast(err.message, "err");
    }
  });

  host.querySelector("#ai-cfg-provider")?.addEventListener("change", (e) => {
    const prov = e.target.value;
    const meta = (_modalState.aiConfig?.providers || []).find((p) => p.id === prov);
    if (meta) {
      const mEl = host.querySelector("#ai-cfg-model");
      const uEl = host.querySelector("#ai-cfg-url");
      if (mEl) mEl.value = meta.default_model;
      if (uEl) uEl.value = meta.default_base_url;
    }
  });

  host.querySelector("#btn-ai-save-cfg")?.addEventListener("click", async () => {
    try {
      const payload = {
        provider: host.querySelector("#ai-cfg-provider").value,
        model: host.querySelector("#ai-cfg-model").value.trim(),
        base_url: host.querySelector("#ai-cfg-url").value.trim(),
      };
      const k = host.querySelector("#ai-cfg-key").value.trim();
      if (k) payload.api_key = k;
      const res = await api.saveAiConfig(payload);
      _modalState.aiConfig = res.config;
      toast("AI 연동 설정을 로컬 DB에 안전하게 저장했습니다.");
      renderModal({ esc, toast, onApplied });
    } catch (err) {
      toast(err.message, "err");
    }
  });

  host.querySelector("#btn-ai-clear-key")?.addEventListener("click", async () => {
    try {
      const res = await api.saveAiConfig({ clear_api_key: true });
      _modalState.aiConfig = res.config;
      toast("저장된 API 키를 삭제했습니다.");
      renderModal({ esc, toast, onApplied });
    } catch (err) {
      toast(err.message, "err");
    }
  });

  host.querySelector("#btn-ai-clear-plan")?.addEventListener("click", () => {
    _modalState.plan = null;
    _modalState.lastInstantApplied = null;
    renderModal({ esc, toast, onApplied });
  });

  host.querySelector("#btn-ai-apply-plan")?.addEventListener("click", async () => {
    if (!_modalState.plan?.ok || !_modalState.plan.actions?.length) return;
    _modalState.busy = true;
    renderModal({ esc, toast, onApplied });
    try {
      const res = await api.aiApply({
        actions: _modalState.plan.actions,
        prompt: _modalState.promptText,
        tier: _modalState.plan.tier,
        summary: _modalState.plan.summary,
      });
      toast(res.message || "AI 명령을 적용했습니다.");
      _modalState.plan = null;
      await refreshAiMeta();
      if (onApplied) await onApplied();
      renderModal({ esc, toast, onApplied });
    } catch (err) {
      toast(err.message, "err");
    } finally {
      _modalState.busy = false;
      renderModal({ esc, toast, onApplied });
    }
  });

  host.querySelectorAll("[data-ai-undo-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const lid = Number(btn.dataset.aiUndoId);
      _modalState.busy = true;
      renderModal({ esc, toast, onApplied });
      try {
        const res = await api.aiUndo(Number.isFinite(lid) && lid > 0 ? { log_id: lid } : {});
        _modalState.lastInstantApplied = null;
        toast(res.message || "직전 AI 수정을 되돌렸습니다.");
        await refreshAiMeta();
        if (onApplied) await onApplied();
      } catch (err) {
        toast(err.message, "err");
      } finally {
        _modalState.busy = false;
        renderModal({ esc, toast, onApplied });
      }
    });
  });
}
