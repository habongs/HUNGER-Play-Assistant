// In-App Bug Report & Feedback Modal (`v4.8.0`).
// Provides 1-click clipboard copy for developer email, Discord ID, and non-personal diagnostic summary.

import { getLang, langDisplayName, t } from "./i18n.js";

const DEFAULT_EMAIL = "gasigogi14@gmail.com";
const DEFAULT_DISCORD = "thirty30.";

async function copyToClipboard(text) {
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (_) {}
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch (_) {
    return false;
  }
}

export function closeFeedbackModal() {
  document.getElementById("feedback-modal-backdrop")?.classList.add("hidden");
  const root = document.getElementById("feedback-modal-root");
  if (root) {
    root.classList.add("hidden");
    root.innerHTML = "";
  }
}

export function isFeedbackModalOpen() {
  const root = document.getElementById("feedback-modal-root");
  return Boolean(root && !root.classList.contains("hidden"));
}

export function openFeedbackModal({ state, esc, toast }) {
  const backdrop = document.getElementById("feedback-modal-backdrop");
  const root = document.getElementById("feedback-modal-root");
  if (!backdrop || !root) return;

  const email = state.health?.feedback?.email || DEFAULT_EMAIL;
  const discord = state.health?.feedback?.discord || DEFAULT_DISCORD;
  const version = state.health?.version || "4.8.0";
  const gameName = state.health?.game?.display_name || "HUNGER";
  const engine = state.health?.runtime?.engine || "local";
  const port = state.health?.port || window.location.port || "39421";
  const langCode = getLang();
  const resText = `${window.screen?.width || "?"}x${window.screen?.height || "?"} (DPR ${window.devicePixelRatio || 1})`;

  const diagText = [
    `[Play Assistant Bug Report / Feedback]`,
    `- Version: v${version} (${engine})`,
    `- Game Pack: ${gameName}`,
    `- UI Language: ${langCode} (${langDisplayName(langCode)})`,
    `- Local Port: ${port}`,
    `- Display: ${resText}`,
    `- Description: `,
  ].join("\n");

  const mailSubject = encodeURIComponent(`[Play Assistant v${version}] Bug Report / Feedback`);
  const mailBody = encodeURIComponent(diagText);
  const mailtoHref = `mailto:${email}?subject=${mailSubject}&body=${mailBody}`;

  backdrop.classList.remove("hidden");
  root.classList.remove("hidden");
  root.innerHTML = `
    <div class="hub-modal" role="dialog" aria-modal="true" style="max-width:560px">
      <div class="drawer-header" style="padding:16px 20px">
        <div>
          <div class="drawer-kicker">${esc(t("fb.kicker"))}</div>
          <h2 class="drawer-title">${esc(t("fb.title"))}</h2>
        </div>
        <button type="button" class="icon-btn" id="btn-fb-close" aria-label="${esc(t("fb.close"))}">✕</button>
      </div>
      <div style="padding:18px 20px; display:flex; flex-direction:column; gap:14px">
        <div class="muted" style="font-size:12.5px; line-height:1.55; color:var(--text-1)">
          ${esc(t("fb.subtitle"))}
        </div>

        <div class="panel" style="padding:12px 14px; border-color:rgba(83,242,145,0.35)">
          <div class="field-label" style="margin-bottom:6px">${esc(t("fb.email_label"))}</div>
          <div class="row-between" style="gap:8px; flex-wrap:wrap">
            <code class="mono" style="font-size:14px; font-weight:700; color:var(--green)" data-no-i18n="1">${esc(email)}</code>
            <div class="chip-row" style="gap:6px">
              <button type="button" class="btn btn-primary btn-sm" id="btn-fb-copy-email">${esc(t("fb.copy_email"))}</button>
              <a class="btn btn-ghost btn-sm" href="${mailtoHref}" style="text-decoration:none">${esc(t("fb.open_mail"))}</a>
            </div>
          </div>
        </div>

        <div class="panel" style="padding:12px 14px; border-color:rgba(56,189,248,0.32)">
          <div class="field-label" style="margin-bottom:6px">${esc(t("fb.discord_label"))}</div>
          <div class="row-between" style="gap:8px; flex-wrap:wrap">
            <code class="mono" style="font-size:14px; font-weight:700; color:#7DD3FC" data-no-i18n="1">${esc(discord)}</code>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-fb-copy-discord">${esc(t("fb.copy_discord"))}</button>
          </div>
        </div>

        <div class="panel" style="padding:12px 14px">
          <div class="row-between" style="margin-bottom:6px">
            <span class="field-label" style="margin:0">${esc(t("fb.diag_label"))}</span>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-fb-copy-diag">${esc(t("fb.copy_diag"))}</button>
          </div>
          <pre class="mono muted" style="margin:0; font-size:11.5px; white-space:pre-wrap; background:rgba(0,0,0,0.28); padding:8px 10px; border-radius:6px; border:1px solid var(--border)" data-no-i18n="1">${esc(diagText)}</pre>
        </div>

        <div style="font-size:12px; line-height:1.5; color:#FDE68A; background:rgba(251,191,36,0.09); border-left:3px solid #FBBF24; padding:8px 10px; border-radius:4px">
          ${esc(t("fb.tip_capture"))}
        </div>

        <div style="display:flex; justify-content:flex-end">
          <button type="button" class="btn btn-ghost btn-sm" id="btn-fb-done">${esc(t("fb.close"))}</button>
        </div>
      </div>
    </div>
  `;

  backdrop.onclick = closeFeedbackModal;
  root.querySelector("#btn-fb-close")?.addEventListener("click", closeFeedbackModal);
  root.querySelector("#btn-fb-done")?.addEventListener("click", closeFeedbackModal);
  root.querySelector("#btn-fb-copy-email")?.addEventListener("click", async () => {
    const ok = await copyToClipboard(email);
    toast(ok ? t("fb.copied_email", { val: email }) : email, ok ? "ok" : "err");
  });
  root.querySelector("#btn-fb-copy-discord")?.addEventListener("click", async () => {
    const ok = await copyToClipboard(discord);
    toast(ok ? t("fb.copied_discord", { val: discord }) : discord, ok ? "ok" : "err");
  });
  root.querySelector("#btn-fb-copy-diag")?.addEventListener("click", async () => {
    const ok = await copyToClipboard(diagText);
    toast(ok ? t("fb.copied_diag") : "Copy failed", ok ? "ok" : "err");
  });
}
