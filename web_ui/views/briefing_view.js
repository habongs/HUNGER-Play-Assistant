/* ==================== TAB 1: 출격 브리핑 (Pre-Raid Tactical Home) ==================== */
import {
  SUPPORTED_LANGS,
  getLang,
  localizedItemName,
  localizedMapName,
  t,
} from "../i18n.js";
import { attachGridSplitResizer } from "../layout_resizer.js";

export function renderBriefingView(root, ctx) {
  const {
    state,
    api,
    esc,
    toast,
    badgeClass,
    renderView,
    switchView,
    openItemDrawer,
    openAICopilot,
    switchUiLanguage,
    openFeedback,
  } = ctx;
  const b = state.briefing;
  const cl = state.stashCleanup;
  if (!b) return;

  const curLang = getLang();
  const localPort = state.health?.port || window.location.port || "39421";
  const langBarHtml = `
    <div class="panel" style="margin-bottom:12px; padding:10px 14px; border-color:rgba(83,242,145,0.28); background:linear-gradient(90deg, rgba(16,36,42,0.85), rgba(13,22,29,0.92))">
      <div class="row-between" style="gap:10px; flex-wrap:wrap">
        <div class="chip-row" style="gap:6px; align-items:center; flex-wrap:wrap">
          <span style="font-size:12px; font-weight:700; color:var(--text-1)">🌐 ${esc(t("brief.lang_bar_title"))}:</span>
          ${SUPPORTED_LANGS.map((lg) => {
            const active = curLang === lg.code;
            return `<button type="button" class="chip ${active ? "active" : ""}" data-brief-lang="${lg.code}" data-no-i18n="1" style="padding:4px 11px; font-size:12px; ${active ? "border-color:var(--green); color:var(--green); font-weight:700" : ""}">${esc(lg.native)}</button>`;
          }).join("")}
        </div>
        <div class="chip-row" style="gap:8px; align-items:center">
          <span class="muted mono" style="font-size:11px" data-no-i18n="1">127.0.0.1:${esc(localPort)}</span>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-brief-feedback" style="border-color:rgba(251,191,36,0.42); color:#FDE68A">${esc(t("brief.feedback_btn"))}</button>
        </div>
      </div>
    </div>
  `;

  const maps = b.maps || [];
  const curMap = maps.find((m) => m.map_id === state.selectedBriefingMap) || maps[0];

  const mapCards = maps
    .map((m) => {
      const isRec = m.map_id === b.recommended_map_id && m.active_quest_count > 0;
      const isSel = m.map_id === curMap?.map_id;
      const dispName = localizedMapName(m.map_id, m.name_ko, m.name_en);
      return `
        <button type="button" class="map-select-card ${isSel ? "active" : ""}" data-bmap="${m.map_id}">
          <div class="row-between">
            <strong style="font-size:15px">${esc(dispName)}</strong>
            ${isRec ? `<span class="badge badge-essential">${esc(t("brief.most_quests"))}</span>` : `<span class="muted mono">${esc(m.name_en)}</span>`}
          </div>
          <div class="chip-row" style="gap:6px; margin-top:2px">
            <span class="badge ${m.active_quest_count > 0 ? "badge-essential" : "badge-neutral"}">${esc(t("brief.active_quests", { n: m.active_quest_count }))}</span>
            ${m.shortage_count > 0 ? `<span class="badge badge-quest">${esc(t("brief.shortages", { n: m.shortage_count }))}</span>` : ""}
            ${m.keys.length > 0 ? `<span class="badge badge-valuable">${esc(t("brief.keys_cnt", { n: m.keys.length }))}</span>` : ""}
          </div>
        </button>
      `;
    })
    .join("");

  const questListHtml = curMap?.quests?.length
    ? curMap.quests
        .map(
          (q) => {
            const isRep =
              q.cadence === "일간" ||
              q.cadence === "주간" ||
              q.cadence === "월간" ||
              String(q.quest_id || "").startsWith("[일간]") ||
              String(q.quest_id || "").startsWith("[주간]") ||
              String(q.quest_id || "").startsWith("[월간]");
            const cadTag = q.cadence && q.cadence !== "메인"
              ? `<span class="badge ${isRep ? "badge-valuable" : "badge-neutral"}" style="margin-right:6px">${esc(q.cadence)}</span>`
              : "";
            return `
          <div class="chain-step-row is-active" style="flex-direction:column; align-items:stretch; gap:6px; padding:12px">
            <div class="row-between" style="gap:8px; flex-wrap:wrap">
              <div>
                <div style="font-weight:800; font-size:14.5px">${cadTag}${esc(q.title_ko)}</div>
                <div class="muted">${esc(q.giver)}${q.chain_label ? ` · ${esc(q.chain_label)}` : ""} · ${esc(q.landmark_ko)}</div>
              </div>
              <div class="chip-row" style="gap:6px">
                <button type="button" class="btn btn-ghost btn-sm" data-brief-reset-quest="${esc(q.quest_id)}" style="color:#FB7185">${esc(t("brief.unpin"))}</button>
                <button type="button" class="btn btn-ghost btn-sm" data-goto-map="${curMap.map_id}" data-focus-quest="${esc(q.quest_id)}" data-focus-pin="${esc(q.pin_id || "")}">${esc(t("brief.view_pin"))}</button>
              </div>
            </div>
            <div class="muted" style="white-space:pre-line; font-size:12.5px; color:var(--text-1)">${esc(q.summary_ko)}</div>
            ${
              q.tip_ko
                ? `<div style="font-size:12px; line-height:1.45; color:#FDE68A; background:rgba(251,191,36,0.09); border-left:3px solid #FBBF24; padding:6px 9px; border-radius:4px">💡 <strong>${esc(t("brief.tip_label"))}</strong> ${esc(q.tip_ko)}</div>`
                : ""
            }
            ${
              q.stock_lines?.length
                ? `<div class="chip-row" style="gap:6px; flex-wrap:wrap">${q.stock_lines
                    .map((line) => `<span class="badge badge-neutral">${esc(line)}</span>`)
                    .join("")}</div>`
                : ""
            }
          </div>
        `;
          }
        )
        .join("")
    : `<div class="empty-state" style="padding:26px">${t("brief.no_quests")}</div>`;

  const keysHtml = curMap?.keys?.length
    ? curMap.keys
        .map(
          (k) => {
            const carried = (k.bag_qty ?? 0) + (k.safe_pocket_qty ?? 0);
            const cls = k.ready ? "badge-essential" : k.in_stash ? "badge-valuable" : "badge-quest";
            const txt = k.ready
              ? t("brief.key_ready", { carried, stash: k.stash_qty ?? 0 })
              : k.in_stash
                ? t("brief.key_stash", { stash: k.stash_qty ?? 0 })
                : t("brief.key_unknown");
            return `
          <div class="key-row">
            <div>
              <div style="font-weight:700">${esc(localizedItemName(k))}</div>
              <div class="muted" style="font-size:12px">${esc(k.purpose)}</div>
            </div>
            <span class="badge ${cls}">${esc(txt)}</span>
          </div>
        `;
          }
        )
        .join("")
    : `<div class="muted" style="padding:8px 0">${esc(t("brief.no_keys"))}</div>`;

  const itemsHtml = curMap?.items_to_loot?.length
    ? curMap.items_to_loot
        .map(
          (it) => `
          <div class="key-row" style="cursor:pointer" data-open-item="${esc(it.item_id)}">
            <div>
              <div style="font-weight:700">${esc(localizedItemName(it))}</div>
              <div class="muted mono" style="font-size:12px">${esc(t("brief.stock_fmt", { s: it.stash_qty ?? "?", b: it.bag_qty ?? "?", r: it.required_qty ?? "?" }))}</div>
            </div>
            <span class="badge ${badgeClass(it.kind)}">
              ${it.additional_needed != null && it.additional_needed > 0 ? esc(t("brief.need_more", { n: it.additional_needed })) : esc(it.badge)}
            </span>
          </div>
        `
        )
        .join("")
    : `<div class="muted" style="padding:8px 0">${esc(t("brief.no_loot"))}</div>`;

  const usedPct = cl ? Math.min(100, Math.round((cl.effective_used_slots / Math.max(1, cl.capacity)) * 100)) : 0;
  const stashCard = cl
    ? `
      <div class="panel" style="margin-top:14px">
        <div class="row-between">
          <div>
            <strong>${esc(t("brief.stash_title"))}</strong>
            <div class="muted mono">${esc(t("brief.stash_meta", { used: cl.effective_used_slots, cap: cl.capacity, free: cl.current_free_slots }))}</div>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-go-stash">${esc(t("brief.open_stash"))}</button>
        </div>
        <div class="stash-bar-track"><div class="stash-bar-fill" style="width:${usedPct}%"></div></div>
      </div>
    `
    : "";

  const showOnboarding = !state.overlaySettings?.onboarding_dismissed;
  const totalItems = state.health?.runtime?.total_active_items ?? 0;
  const onboardingHtml = showOnboarding
    ? `
      <div class="panel" style="margin-bottom:14px; border-color:rgba(83,180,255,0.35); background:linear-gradient(135deg, rgba(16,44,64,0.45), rgba(14,24,29,0.9))">
        <div class="row-between" style="margin-bottom:10px">
          <div>
            <span class="badge badge-valuable">3-STEP QUICK START</span>
            <strong style="margin-left:8px; font-size:14.5px">${esc(t("brief.onboard_title"))}</strong>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dismiss-onboarding">${esc(t("brief.onboard_close"))}</button>
        </div>
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(210px, 1fr)); gap:10px">
          <div class="chain-step-row" style="flex-direction:column; align-items:flex-start; gap:4px; padding:10px">
            <strong>${esc(t("brief.onboard_s1_t"))}</strong>
            <div class="muted" style="font-size:12px">${esc(t("brief.onboard_s1_d"))}</div>
          </div>
          <div class="chain-step-row" style="flex-direction:column; align-items:flex-start; gap:6px; padding:10px">
            <strong>${esc(t("brief.onboard_s2_t", { n: totalItems }))}</strong>
            <div class="muted" style="font-size:12px">${esc(t("brief.onboard_s2_d"))}</div>
            <div class="chip-row" style="gap:6px; flex-wrap:wrap; margin-top:2px">
              <button type="button" class="btn btn-primary btn-sm" id="btn-onboard-auto">${esc(t("brief.onboard_auto"))}</button>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-onboard-pick">${esc(t("brief.onboard_pick"))}</button>
              <input type="file" id="inp-onboard-file" accept=".json,.zip,.locres" style="display:none" />
            </div>
          </div>
          <div class="chain-step-row" style="flex-direction:column; align-items:flex-start; gap:4px; padding:10px">
            <strong>${esc(t("brief.onboard_s3_t"))}</strong>
            <div class="muted" style="font-size:12px">${esc(t("brief.onboard_s3_d"))}</div>
          </div>
        </div>
      </div>
    `
    : "";

  const recMapDisp = b.recommended_map_id
    ? localizedMapName(b.recommended_map_id, b.recommended_map_name, b.recommended_map_name)
    : "";
  const curMapDisp = curMap ? localizedMapName(curMap.map_id, curMap.name_ko, curMap.name_en) : "";

  root.innerHTML = `
    ${langBarHtml}
    ${onboardingHtml}
    <div class="briefing-hero">
      <div>
        <div class="briefing-kicker">${esc(t("brief.kicker"))}</div>
        <h2>${b.recommended_map_id ? esc(t("brief.rec_prefix", { map: recMapDisp })) : esc(t("brief.rec_empty"))}</h2>
        <div class="muted" style="color:var(--text-1)">${esc(b.recommended_reason)}</div>
      </div>
      <div class="chip-row" style="gap:8px; flex-shrink:0; flex-wrap:wrap">
        <button type="button" class="btn btn-ghost" id="btn-briefing-ai-route" style="border-color:rgba(56,189,248,0.55); color:#7DD3FC">${esc(t("brief.ai_route"))}</button>
        ${
          (b.active_daily_count || 0) > 0
            ? `<button type="button" class="btn btn-ghost" id="btn-briefing-reset-daily" style="border-color:rgba(251,113,133,0.55); color:#FB7185">${esc(t("brief.reset_daily", { n: b.active_daily_count }))}</button>`
            : ""
        }
        <button type="button" class="btn btn-primary" id="btn-open-rec-map">${esc(t("brief.open_map"))}</button>
      </div>
    </div>

    <div class="map-selector-row">${mapCards}</div>

    <div class="briefing-grid">
      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">${esc(t("brief.objectives_title", { map: curMapDisp, n: curMap?.active_quest_count || 0 }))}</h2>
          <span class="muted">${esc(t("brief.map_key_hint"))}</span>
        </div>
        ${questListHtml}
      </div>

      <div>
        <div class="panel">
          <div class="panel-header">
            <h2 class="panel-title">${esc(t("brief.keys_title"))}</h2>
          </div>
          ${keysHtml}
          <div class="panel-header" style="margin-top:16px">
            <h2 class="panel-title">${esc(t("brief.loot_title"))}</h2>
          </div>
          ${itemsHtml}
        </div>
        ${stashCard}
      </div>
    </div>
  `;

  attachGridSplitResizer(root.querySelector(".briefing-grid"), {
    key: "briefing_split",
    defaultPct: 57,
    minPct: 34,
    maxPct: 74,
    breakpointPx: 1080,
  });

  root.querySelectorAll("[data-brief-lang]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (switchUiLanguage) switchUiLanguage(btn.dataset.briefLang);
    });
  });
  root.querySelector("#btn-brief-feedback")?.addEventListener("click", () => {
    if (openFeedback) openFeedback();
  });
  root.querySelector("#btn-briefing-ai-route")?.addEventListener("click", () => {
    const mapName = curMap?.name_ko || b.recommended_map_name || "";
    if (openAICopilot) {
      openAICopilot(`${mapName} 진행 퀘스트랑 던전 열쇠 위주로 최단 동선 짜서 인게임 HUD에 자동 세팅해줘`);
    }
  });
  root.querySelector("#btn-dismiss-onboarding")?.addEventListener("click", async () => {
    try {
      const res = await api.updateOverlaySettings({ onboarding_dismissed: true });
      state.overlaySettings = res.settings;
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-onboard-auto")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      const res = await api.onboardingAutoImport({ fallback_starter: true, mode: "korean" });
      toast(res.message || "자동 데이터 온보딩을 완료했습니다.");
      if (ctx.loadCoreState) await ctx.loadCoreState();
      if (ctx.loadCurrentViewData) await ctx.loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
    }
  });
  const fileInp = root.querySelector("#inp-onboard-file");
  root.querySelector("#btn-onboard-pick")?.addEventListener("click", () => fileInp?.click());
  fileInp?.addEventListener("change", async () => {
    const file = fileInp.files?.[0];
    if (!file) return;
    try {
      const b64 = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(new Error("파일을 읽는 중 오류가 발생했습니다."));
        reader.readAsDataURL(file);
      });
      const res = await api.onboardingUpload({ filename: file.name, content_base64: b64, kind: "auto", mode: "korean" });
      toast(res.message || `'${file.name}' 가져오기를 완료했습니다.`);
      if (ctx.loadCoreState) await ctx.loadCoreState();
      if (ctx.loadCurrentViewData) await ctx.loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    } finally {
      fileInp.value = "";
    }
  });
  root.querySelectorAll("[data-bmap]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedBriefingMap = btn.dataset.bmap;
      state.userSelectedBriefingMap = btn.dataset.bmap;
      renderView();
    });
  });
  root.querySelector("#btn-open-rec-map")?.addEventListener("click", () => {
    state.selectedMapId = curMap?.map_id || b.recommended_map_id || "jacques_bridge";
    switchView("quests");
  });
  root.querySelector("#btn-briefing-reset-daily")?.addEventListener("click", async () => {
    try {
      const res = await api.resetQuests({
        cadence: "daily",
        include_completed: true,
        expected_profile_id: state.activeProfileId,
      });
      toast(res.message);
      if (ctx.loadCoreState) await ctx.loadCoreState();
      if (ctx.loadCurrentViewData) await ctx.loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelectorAll("[data-brief-reset-quest]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const qid = btn.dataset.briefResetQuest;
      if (!qid) return;
      try {
        const res = await api.resetQuests({
          quest_keys: [qid],
          expected_profile_id: state.activeProfileId,
        });
        toast(res.message || "퀘스트를 해제했습니다.");
        if (ctx.loadCoreState) await ctx.loadCoreState();
        if (ctx.loadCurrentViewData) await ctx.loadCurrentViewData();
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
  root.querySelector("#btn-go-stash")?.addEventListener("click", () => {
    state.stashToolsOpen = true;
    switchView("stash");
  });
  root.querySelectorAll("[data-goto-map]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedMapId = btn.dataset.gotoMap;
      state.focusQuestId = btn.dataset.focusQuest || "";
      state.focusPinId = btn.dataset.focusPin || "";
      switchView("quests");
    });
  });
  root.querySelectorAll("[data-open-item]").forEach((el) => {
    el.addEventListener("click", () => openItemDrawer(el.dataset.openItem));
  });
}
