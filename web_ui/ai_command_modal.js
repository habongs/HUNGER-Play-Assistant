// 3-Tier Hybrid AI Command Palette Modal (v2.3.0) — Ctrl+K / Topbar '✦ AI 명령'
//   Tier 0: 100% Free Local Korean Parser (0ms, offline)
//   Tier 1: 100% Free Web AI Prompt Bridge (Copy prompt -> Free ChatGPT/Gemini -> Paste JSON)
//   Tier 2: Optional BYOK (Gemini AI Studio / OpenAI) or 100% Free Local Ollama
// Always previews validated JSON actions before applying anything to SQLite!

import { api } from "./api.js";

let _modalState = {
  open: false,
  tab: "local", // 'local' | 'bridge' | 'byok'
  promptText: "",
  bridgePrompt: "",
  bridgeJson: "",
  plan: null,
  aiConfig: null,
  busy: false,
};

export function isAICommandModalOpen() {
  return _modalState.open;
}

export function closeAICommandModal() {
  _modalState.open = false;
  document.getElementById("ai-modal-backdrop")?.classList.add("hidden");
  document.getElementById("ai-modal-root")?.classList.add("hidden");
}

export async function openAICommandModal({ esc, toast, onApplied }) {
  _modalState.open = true;
  _modalState.plan = null;
  document.getElementById("ai-modal-backdrop")?.classList.remove("hidden");
  document.getElementById("ai-modal-root")?.classList.remove("hidden");

  if (!_modalState.aiConfig) {
    _modalState.aiConfig = await api.aiConfig().catch(() => null);
  }
  renderModal({ esc, toast, onApplied });
}

function renderPreviewCard(esc) {
  const plan = _modalState.plan;
  if (!plan) return "";

  const warnHtml = (plan.warnings || []).length
    ? `<div style="padding:8px 10px; border-radius:8px; background:rgba(251,191,36,0.10); border:1px solid rgba(251,191,36,0.4); color:#FDE68A; font-size:12px; margin-bottom:8px">
        ${plan.warnings.map((w) => `<div>⚠ ${esc(w)}</div>`).join("")}
      </div>`
    : "";

  if (!plan.ok) {
    return `
      <div class="settings-section" style="margin-top:12px; border-color:rgba(239,68,68,0.45)">
        ${warnHtml}
        <div style="color:#FCA5A5; font-size:12.5px"><strong>실행 계획 생성 불가:</strong> ${esc(plan.error || plan.summary)}</div>
      </div>
    `;
  }

  const linesHtml = (plan.preview_lines || [])
    .map((ln, idx) => `<div style="padding:4px 0; font-size:12.5px"><span class="badge badge-essential mono" style="margin-right:6px">${idx + 1}</span>${esc(ln)}</div>`)
    .join("");

  return `
    <div class="settings-section" style="margin-top:12px; border-color:var(--green); background:rgba(83,242,145,0.06)">
      <div class="row-between" style="margin-bottom:6px">
        <strong style="color:var(--green)">✔ 미리보기 · ${esc(plan.summary)}</strong>
        <span class="badge badge-neutral mono">${esc(plan.tier.toUpperCase())}</span>
      </div>
      ${warnHtml}
      <div style="margin-bottom:10px">${linesHtml}</div>
      <div class="chip-row" style="gap:8px; justify-content:flex-end">
        <button type="button" class="btn btn-ghost btn-sm" id="btn-ai-clear-plan">취소</button>
        <button type="button" class="btn btn-primary btn-sm" id="btn-ai-apply-plan" ${_modalState.busy ? "disabled" : ""}>확인 · 그대로 적용</button>
      </div>
    </div>
  `;
}

function renderModal({ esc, toast, onApplied }) {
  const host = document.getElementById("ai-modal-root");
  if (!host) return;

  const tabBtn = (id, label, sub) => `
    <button type="button" class="btn ${_modalState.tab === id ? "btn-primary" : "btn-ghost"} btn-sm" data-ai-tab="${id}" style="flex:1">
      ${label} <span class="muted" style="font-size:10.5px; margin-left:4px">${sub}</span>
    </button>
  `;

  const examples = [
    "휴고 새로 키우고 보관·운반형으로 설정하고 수집가 50 야금술사 30으로 맞춰줘",
    "에바로 전환하고 파밍 효율형 빌드 적용해줘",
    "스킬 순서 안목 5 무쇠 척추 5 지구력 5 함정 탐지 5 커스텀 빌드 만들어줘",
    "고가 기준 1500동으로 바꾸고 단축키 HUD 10초 후 자동 접기",
  ];

  let bodyHtml = "";
  if (_modalState.tab === "local") {
    bodyHtml = `
      <div class="muted" style="font-size:12px; margin-bottom:8px">
        API 키·토큰·인터넷 없이 <strong>0ms 무료 오프라인</strong>으로 캐릭터 생성·전환, 비전투 빌드/스킬 순서, 2직업, 아이템 목표·보호, 오버레이 설정을 바꿉니다.
      </div>
      <textarea id="ai-prompt-input" class="text-input" rows="3" style="width:100%; resize:vertical" placeholder="예: 휴고 새로 키우고 보관·운반형으로 설정하고 수집가 50 야금술사 30으로 맞춰줘">${esc(_modalState.promptText)}</textarea>
      <div class="chip-row" style="gap:6px; flex-wrap:wrap; margin:8px 0">
        ${examples
          .map((ex, i) => `<button type="button" class="btn btn-ghost btn-sm" data-ai-example="${i}" style="font-size:11px">예시 ${i + 1}</button>`)
          .join("")}
      </div>
      <button type="button" class="btn btn-primary" id="btn-ai-run-local" style="width:100%" ${_modalState.busy ? "disabled" : ""}>미리보기 생성 (무료 · 오프라인)</button>
    `;
  } else if (_modalState.tab === "bridge") {
    bodyHtml = `
      <div class="muted" style="font-size:12px; margin-bottom:8px">
        <strong>토큰 비용 0원:</strong> 현재 프로필·허용 스킬 목록이 포함된 프롬프트를 복사해 무료 웹 ChatGPT·Gemini·Claude에 묻고, 돌아온 JSON만 붙여넣으면 검증 후 1클릭 적용됩니다.
      </div>
      <textarea id="ai-prompt-input" class="text-input" rows="2" style="width:100%; resize:vertical" placeholder="복잡한 빌드/성장 요청 입력 (예: 휴고로 솔로 광석·금속 파밍 최적 스킬 순서와 2직업 짜줘)">${esc(_modalState.promptText)}</textarea>
      <div class="chip-row" style="gap:6px; margin:8px 0">
        <button type="button" class="btn btn-primary btn-sm" id="btn-ai-make-bridge">1. 프롬프트 생성 & 복사</button>
      </div>
      ${
        _modalState.bridgePrompt
          ? `<details open style="margin-bottom:8px"><summary class="muted" style="cursor:pointer; font-size:11.5px">생성된 프롬프트 (${_modalState.bridgePrompt.length}자)</summary><textarea readonly class="text-input mono" rows="4" style="width:100%; font-size:11px; margin-top:4px">${esc(_modalState.bridgePrompt)}</textarea></details>`
          : ""
      }
      <label class="field-label" style="display:block; margin-top:6px">
        2. 웹 AI가 답변한 JSON 붙여넣기
        <textarea id="ai-bridge-json" class="text-input mono" rows="4" style="width:100%; margin-top:4px; font-size:11.5px" placeholder='{"summary":"...", "actions":[...]}'>${esc(_modalState.bridgeJson)}</textarea>
      </label>
      <button type="button" class="btn btn-primary" id="btn-ai-parse-bridge" style="width:100%; margin-top:8px">JSON 검증 & 미리보기</button>
    `;
  } else {
    const cfg = _modalState.aiConfig || { provider: "gemini", model: "gemini-2.5-flash", base_url: "", has_api_key: false, api_key_masked: "", providers: [] };
    const provOpts = (cfg.providers || [])
      .map((p) => `<option value="${esc(p.id)}" ${cfg.provider === p.id ? "selected" : ""}>${esc(p.label)}</option>`)
      .join("");
    bodyHtml = `
      <div class="muted" style="font-size:12px; margin-bottom:8px">
        <strong>내 API 키(Gemini 무료 티어 / OpenAI)</strong> 또는 <strong>로컬 Ollama(완전 무료)</strong>를 직접 연결합니다. 키는 이 PC의 SQLite에만 저장되며 외부로 공유되지 않습니다.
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
      <div class="chip-row" style="gap:6px; margin-bottom:10px">
        <button type="button" class="btn btn-ghost btn-sm" id="btn-ai-save-cfg">연동 설정 저장</button>
        ${cfg.has_api_key ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-ai-clear-key">저장된 키 삭제</button>` : ""}
      </div>
      <textarea id="ai-prompt-input" class="text-input" rows="3" style="width:100%; resize:vertical" placeholder="예: 휴고 새로 키우고 생존·운반 중심으로 커스텀 스킬 순서와 추천 직업 2개 세팅해줘">${esc(_modalState.promptText)}</textarea>
      <button type="button" class="btn btn-primary" id="btn-ai-run-byok" style="width:100%; margin-top:8px" ${_modalState.busy ? "disabled" : ""}>${_modalState.busy ? "AI 응답 분석 중..." : "AI에게 계획 요청 & 미리보기"}</button>
    `;
  }

  host.innerHTML = `
    <div class="hub-modal" style="max-width:680px; width:94vw; max-height:88vh; overflow:auto">
      <div class="row-between" style="margin-bottom:10px">
        <div>
          <div class="drawer-kicker">HYBRID AI COMMANDER · Ctrl+K</div>
          <h2 style="margin:2px 0 0; font-size:18px">✦ AI 자연어 프로필 · 빌드 설정</h2>
        </div>
        <button type="button" class="icon-btn" id="btn-ai-close" aria-label="닫기">✕</button>
      </div>
      <div class="chip-row" style="gap:6px; margin-bottom:12px">
        ${tabBtn("local", "1. 빠른 로컬 명령", "0원·오프라인")}
        ${tabBtn("bridge", "2. 무료 웹 AI 브릿지", "토큰 0원")}
        ${tabBtn("byok", "3. API / Ollama 연동", "직접 실행")}
      </div>
      ${bodyHtml}
      ${renderPreviewCard(esc)}
      <div class="muted" style="font-size:11px; margin-top:10px; padding-top:8px; border-top:1px solid rgba(255,255,255,0.08)">
        ※ 모든 AI 명령은 검증된 비전투 설정 JSON으로만 변환되며, [확인 · 그대로 적용]을 누르기 전까지 DB를 절대 수정하지 않습니다.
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
      renderModal({ esc, toast, onApplied });
    });
  });

  host.querySelectorAll("[data-ai-example]").forEach((btn) => {
    btn.addEventListener("click", () => {
      _modalState.promptText = examples[Number(btn.dataset.aiExample)] || "";
      renderModal({ esc, toast, onApplied });
    });
  });

  host.querySelector("#btn-ai-run-local")?.addEventListener("click", async () => {
    _modalState.promptText = (host.querySelector("#ai-prompt-input")?.value || "").trim();
    if (!_modalState.promptText) return toast("명령을 입력하세요.", "err");
    _modalState.busy = true;
    renderModal({ esc, toast, onApplied });
    try {
      _modalState.plan = await api.aiPlan({ prompt: _modalState.promptText, mode: "local" });
    } catch (err) {
      toast(err.message, "err");
    } finally {
      _modalState.busy = false;
      renderModal({ esc, toast, onApplied });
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
      _modalState.plan = await api.aiParseJson({ raw_text: _modalState.bridgeJson });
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

  host.querySelector("#btn-ai-run-byok")?.addEventListener("click", async () => {
    _modalState.promptText = (host.querySelector("#ai-prompt-input")?.value || "").trim();
    if (!_modalState.promptText) return toast("요청 내용을 입력하세요.", "err");
    _modalState.busy = true;
    renderModal({ esc, toast, onApplied });
    try {
      _modalState.plan = await api.aiPlan({ prompt: _modalState.promptText, mode: "byok" });
    } catch (err) {
      toast(err.message, "err");
    } finally {
      _modalState.busy = false;
      renderModal({ esc, toast, onApplied });
    }
  });

  host.querySelector("#btn-ai-clear-plan")?.addEventListener("click", () => {
    _modalState.plan = null;
    renderModal({ esc, toast, onApplied });
  });

  host.querySelector("#btn-ai-apply-plan")?.addEventListener("click", async () => {
    if (!_modalState.plan?.ok || !_modalState.plan.actions?.length) return;
    _modalState.busy = true;
    renderModal({ esc, toast, onApplied });
    try {
      const res = await api.aiApply({ actions: _modalState.plan.actions });
      toast(res.message || "AI 명령을 적용했습니다.");
      _modalState.plan = null;
      closeAICommandModal();
      if (onApplied) await onApplied();
    } catch (err) {
      toast(err.message, "err");
    } finally {
      _modalState.busy = false;
    }
  });
}
