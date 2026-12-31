import { closeAICommandModal, isAICommandModalOpen, openAICommandModal } from "./ai_command_modal.js";
import { api } from "./api.js";
import { closeFeedbackModal, isFeedbackModalOpen, openFeedbackModal } from "./feedback_modal.js";
import { openGameHubModal } from "./hub.js";
import {
  colorizeCurrencyHtml,
  formatCurrencyAmount,
  formatCurrencyAmountHtml,
  getLang,
  langDisplayName,
  localizedItemName,
  localizedQuestStatusOptions,
  normalizeLang,
  setActiveCurrencySpec,
  setLang,
  t,
  translateDomTree,
  translateString,
} from "./i18n.js";
import { ICONS } from "./icons.js";
import { bindItemLocationsDrawerEvents, renderItemLocationsDrawerSection } from "./item_locations_ui.js";
import { initSidebarResizer, isDeveloperMode, setDeveloperMode } from "./layout_resizer.js";
import { renderMasteryPlannerView } from "./mastery_planner_ui.js";
import { renderSettingsDrawer } from "./settings_drawer.js";
import { renderBriefingView } from "./views/briefing_view.js";
import { renderGrowthView } from "./views/growth_view.js";
import { renderQuestsAndMapView } from "./views/quests_map_view.js";
import { renderStashView } from "./views/stash_view.js";

const NAV_ITEMS = [
  { id: "briefing", label: "출격 브리핑", subtitle: "어느 맵으로 갈지 3초 판단 · 퀘스트 묶음 · 필수 열쇠 · 부족 파밍품", icon: "briefing", badgeKey: "briefing" },
  { id: "stash", label: "창고 & 루팅", subtitle: "창고 정리 계산 · 실시간 스캔 · 아이템/장비 통합 검색", icon: "stash", badgeKey: "needed" },
  { id: "quests", label: "퀘스트 & 지도", subtitle: "NPC 스토리 체인(#1→#10) · 인터랙티브 지도 · 1클릭 핀 위치 보정", icon: "quests", badgeKey: "activeQuests" },
  { id: "growth", label: "캐릭터 & 성장", subtitle: "경험치 · 능력 · 직업 · 외형(스킨) · 추천 빌드 현황", icon: "growth" },
  { id: "planner", label: "숙련 플래너", subtitle: "5계열 사각 타일 가상 스킬 투자 · Lv.10→100 커스텀 트리 · 인게임 [ 오버레이 직결", icon: "planner" },
];

const QUEST_STATUS_OPTIONS = [
  ["in_progress", "진행 중"], ["pinned", "추적기 고정"], ["satisfied", "목표 충족"],
  ["ready_to_turn_in", "제출 대기"], ["completed", "완료"], ["reference_candidate", "참고 후보"], ["excluded", "제외"],
];

const EQUIPMENT_CATS = new Set(["Weapons", "Armor", "Bags", "Recipes"]);
const MAP_IDS = ["jacques_bridge", "sarlat_farm", "sombre_forest"];

const state = {
  view: "briefing", health: null, summary: null, profiles: [], categories: [], briefing: null, selectedBriefingMap: "",
  items: [], itemsTotal: 0, itemOffset: 0, itemQuery: "", itemCategory: "", itemMacro: "ALL",
  stashCleanup: null, triage: null, triageError: "", stashObservedUsed: "", stashSyncPreview: null,
  stashSyncBusy: false, stashToolsOpen: false, raidPanelOpen: false, raidAnalytics: null,
  quests: [], questFilter: "CHAIN", showPassedChain: false, selectedMapId: "sarlat_farm", mapData: null,
  selectedPinIdx: 0, calibratingPin: null, growth: null, overlaySettings: null, samples: null,
  preflight: null, gamePacks: null, drawerMode: null, selectedItemId: null, drawerProfileId: null,
  activeProfileId: null, lastDbRevision: null, traderReputations: null,
  _briefingLoadedAt: 0, _lastBgSyncAt: 0, _pendingBgSync: false,
  onboardingStatus: null, onboardingResult: null, onboardingMode: "auto",
};

function esc(v) {
  return String(v ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
}

function toast(msg, kind = "ok") {
  const host = document.getElementById("toast-stack");
  const el = document.createElement("div");
  el.className = `toast ${kind === "err" ? "toast-err" : "toast-ok"}`;
  const curL = getLang();
  el.textContent = curL === "ko" ? String(msg ?? "") : translateString(String(msg ?? ""), curL);
  host.appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

function badgeClass(kind) {
  switch (kind) {
    case "essential": return "badge-essential";
    case "quest": return "badge-quest";
    case "quest_ready": return "badge-ready";
    case "valuable": return "badge-valuable";
    default: return "badge-neutral";
  }
}

function visibleNavItems() {
  const caps = state.health?.game?.capabilities;
  if (!caps) return NAV_ITEMS;
  return NAV_ITEMS.filter((item) => {
    if (item.id === "briefing" && caps.maps === false) return false;
    if ((item.id === "growth" || item.id === "planner") && caps.growth === false) return false;
    return true;
  });
}

function isViewAllowed(viewId) {
  return visibleNavItems().some((item) => item.id === viewId);
}

function navLabelAndSub(item) {
  return {
    label: t(`nav.${item.id}`),
    subtitle: t(`nav.${item.id}.sub`),
  };
}

function applyStaticShellTranslations() {
  const curL = getLang();
  const setText = (id, key) => {
    const el = document.getElementById(id);
    if (el) el.textContent = t(key);
  };
  setText("lbl-profile-select", "sidebar.profile_label");
  setText("btn-delete-active-profile", "sidebar.delete");
  setText("lbl-btn-feedback", "sidebar.feedback");
  setText("lbl-btn-hub", "sidebar.hub");
  setText("lbl-btn-settings", "sidebar.settings");
  setText("hint-views", "sidebar.hint.views");
  setText("hint-search", "sidebar.hint.search");
  setText("hint-settings", "sidebar.hint.settings");
  setText("lbl-top-ai", "topbar.ai");
  setText("btn-top-quest-sync", "topbar.f5");
  setText("btn-refresh", "topbar.refresh");
  const langSel = document.getElementById("topbar-lang-select");
  if (langSel) langSel.value = curL;

  // Reversibly localize static shell title & aria-label attributes without leaking Hangul in EN/ZH/JA
  document.querySelectorAll(".sidebar, .sidebar [title], .topbar [title], #item-drawer, #item-drawer [title], #drawer-close").forEach((el) => {
    const curTitle = el.getAttribute("title");
    if (curTitle != null) {
      if (!el.dataset.koTitle) el.dataset.koTitle = curTitle;
      el.setAttribute("title", curL === "ko" ? el.dataset.koTitle : translateString(el.dataset.koTitle, curL));
    }
    const curAria = el.getAttribute("aria-label");
    if (curAria != null && el.id !== "topbar-lang-select") {
      if (!el.dataset.koAria) el.dataset.koAria = curAria;
      el.setAttribute("aria-label", curL === "ko" ? el.dataset.koAria : translateString(el.dataset.koAria, curL));
    }
  });
  const drTitleEl = document.getElementById("drawer-title");
  if (drTitleEl && !state.drawerMode) {
    drTitleEl.textContent = curL === "ko" ? "아이템" : translateString("아이템", curL);
  }
}

let _langSwitchSeq = 0;

async function switchUiLanguage(langCode) {
  const prevLang = getLang();
  const targetNorm = normalizeLang(langCode);
  const seq = ++_langSwitchSeq;
  const syncLangSelectors = (code) => {
    const topSel = document.getElementById("topbar-lang-select");
    if (topSel) topSel.value = code;
    const drSel = document.getElementById("set-ui-language");
    if (drSel) drSel.value = code;
  };
  let confirmedSettings = null;
  try {
    const res = await api.updateOverlaySettings({ ui_language: targetNorm });
    if (seq !== _langSwitchSeq) return;
    const savedLang = normalizeLang(res?.settings?.ui_language || res?.ui_language || "");
    if (!res || res.ok === false || savedLang !== targetNorm) {
      const err = new Error(res?.error || "Language persistence check failed");
      err.definiteFailure = true;
      throw err;
    }
    confirmedSettings = res.settings || res;
  } catch (err) {
    if (seq !== _langSwitchSeq) return;
    let fallbackLang = prevLang;
    if (err && err.uncertain && !err.definiteFailure) {
      try {
        const chk = await api.overlaySettings();
        if (seq !== _langSwitchSeq) return;
        const chkLang = normalizeLang(chk?.settings?.ui_language || chk?.ui_language || prevLang);
        if (chkLang === targetNorm) {
          confirmedSettings = chk.settings || chk;
        } else {
          fallbackLang = chkLang;
        }
      } catch (_) {}
    }
    if (!confirmedSettings) {
      setLang(fallbackLang);
      syncLangSelectors(fallbackLang);
      applyStaticShellTranslations();
      toast(t("settings.locale_failed"), "err");
      return;
    }
  }

  setLang(targetNorm);
  state._langInitialized = true;
  syncLangSelectors(targetNorm);
  if (confirmedSettings) state.overlaySettings = confirmedSettings;
  else if (state.overlaySettings) state.overlaySettings.ui_language = targetNorm;
  applyStaticShellTranslations();
  state._briefingLoadedAt = 0;
  state.onboardingStatus = null;
  state.mapLootSearchResults = null;
  try {
    await loadCoreState();
    if (seq !== _langSwitchSeq) return;
    await loadCurrentViewData();
    if (seq !== _langSwitchSeq) return;
    if (Array.isArray(state.mapLootLayers)) {
      for (const layer of state.mapLootLayers) {
        if (layer?.spawnsData?.item_name) {
          layer.name_ko = layer.spawnsData.item_name;
        }
      }
    }
  } catch (_) {}
  if (seq !== _langSwitchSeq) return;
  renderNav();
  renderHeader();
  renderStatus();
  renderView();
  if (state.drawerMode === "settings") {
    await openSettingsDrawer();
  } else if (state.drawerMode === "item" && state.selectedItemId) {
    await openItemDrawer(state.selectedItemId);
  } else {
    const drBody = document.getElementById("drawer-body");
    if (drBody) drBody.innerHTML = "";
  }
  toast(t("brief.lang_saved", { lang: langDisplayName(targetNorm) }));
}

function renderNav() {
  const nav = document.getElementById("nav-list");
  const s = state.summary;
  const activeQ = s?.quests?.active ?? s?.quests?.active_count ?? 0;
  const neededQ =
    (s?.decision_counts?.essential ?? s?.items?.essential_count ?? 0) +
    (s?.decision_counts?.quest ?? s?.items?.quest_uncertain_count ?? 0);
  const mapQ = state.briefing?.total_active_map_quests || 0;
  const items = visibleNavItems();

  nav.innerHTML = items.map((item) => {
    const { label } = navLabelAndSub(item);
    let badge = "";
    if (item.badgeKey === "briefing" && mapQ > 0) badge = `<span class="nav-badge">${mapQ}</span>`;
    if (item.badgeKey === "needed" && neededQ > 0) badge = `<span class="nav-badge">${neededQ}</span>`;
    if (item.badgeKey === "activeQuests" && activeQ > 0) badge = `<span class="nav-badge">${activeQ}</span>`;
    return `
      <button type="button" class="nav-item ${state.view === item.id ? "active" : ""}" data-view="${item.id}">
        ${ICONS[item.icon] || ""}
        <span>${esc(label)}</span>
        ${badge}
      </button>
    `;
  }).join("");

  nav.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
}

function renderProfiles() {
  const sel = document.getElementById("profile-select");
  sel.innerHTML = state.profiles
    .map((p) => `<option value="${p.profile_id}" ${p.is_active ? "selected" : ""}>${esc(p.display_tag)}</option>`)
    .join("");
  const delBtn = document.getElementById("btn-delete-active-profile");
  if (delBtn) {
    delBtn.classList.toggle("hidden", (state.profiles || []).length <= 1);
  }
}

function renderHeader() {
  const meta = NAV_ITEMS.find((x) => x.id === state.view) || visibleNavItems()[0] || NAV_ITEMS[0];
  const hasMaps = state.health?.game?.capabilities?.maps !== false;
  const { label: defLabel, subtitle: defSub } = navLabelAndSub(meta);
  const label = meta.id === "quests" && !hasMaps ? t("nav.quests.nomap") : defLabel;
  const subtitle = meta.id === "quests" && !hasMaps ? t("nav.quests.nomap.sub") : defSub;
  document.getElementById("page-title").textContent = label;
  document.getElementById("page-subtitle").textContent = subtitle;
}

function renderStatus() {
  const pill = document.getElementById("engine-status-pill");
  const txt = document.getElementById("engine-status-text");
  if (!state.health) {
    pill.querySelector(".dot").className = "dot dot-err";
    txt.textContent = t("sidebar.disconnected");
    return;
  }
  pill.querySelector(".dot").className = "dot dot-ok";
  const modeTag = state.health.integrated ? t("sidebar.mode.integrated") : t("sidebar.mode.api");
  txt.textContent = `v${state.health.version} · ${modeTag}`;
  const game = state.health.game;
  if (game) {
    document.getElementById("brand-title").textContent = game.display_name || "HUNGER";
    document.getElementById("brand-mark").textContent = (game.display_name || "H").slice(0, 1).toUpperCase();
    const subEl = document.getElementById("brand-sub");
    if (subEl) {
      subEl.textContent = game.overlay_permitted === false ? "2ND-SCREEN SAFE MODE" : "LOCAL COMPANION";
    }
    const qBtn = document.getElementById("btn-top-quest-sync");
    if (qBtn) {
      qBtn.classList.toggle("hidden", game.overlay_permitted === false);
    }
    if (game.theme && document.documentElement) {
      const rootStyle = document.documentElement.style;
      const th = game.theme;
      if (th.background) rootStyle.setProperty("--bg-0", th.background);
      if (th.surface) rootStyle.setProperty("--bg-1", th.surface);
      if (th.primary_text) rootStyle.setProperty("--text-0", th.primary_text);
      if (th.secondary_text) rootStyle.setProperty("--text-1", th.secondary_text);
      if (th.positive) rootStyle.setProperty("--green", th.positive);
      if (th.warning) {
        rootStyle.setProperty("--accent", th.warning);
        rootStyle.setProperty("--amber", th.warning);
      }
      if (th.swap_candidate) rootStyle.setProperty("--swap", th.swap_candidate);
      if (th.danger) rootStyle.setProperty("--red", th.danger);
      if (th.muted) {
        rootStyle.setProperty("--text-2", th.muted);
        rootStyle.setProperty("--slate", th.muted);
      }
    }
  }
}

async function loadCoreState() {
  const [health, summary, profData, catData, ovSet] = await Promise.all([
    api.health(),
    api.summary(),
    api.profiles(),
    api.categories(),
    api.overlaySettings(),
  ]);
  const supportsMaps = health?.game?.capabilities?.maps !== false;
  const supportsTraders = Array.isArray(health?.game?.traders?.roster) && health.game.traders.roster.length > 0;
  const [briefData, traderRepData] = await Promise.all([
    supportsMaps ? api.briefing().catch(() => null) : Promise.resolve(null),
    supportsTraders ? api.traderReputations().catch(() => null) : Promise.resolve(null),
  ]);
  state.health = health;
  state.traderReputations = traderRepData;
  if (briefData) state._briefingLoadedAt = Date.now();
  setActiveCurrencySpec(health?.game?.currency || null);
  state.lastDbRevision = health.db_revision ?? health.runtime?.db_revision ?? null;
  state.activeProfileId =
    profData.active_profile_id ?? health.active_profile_id ?? health.runtime?.active_profile_id ?? null;
  state.summary = summary;
  state.profiles = profData.profiles || [];
  state.categories = catData.categories || [];
  state.briefing = briefData;
  state.overlaySettings = ovSet;
  const serverLang = ovSet?.ui_language || health?.ui_language || health?.runtime?.ui_language;
  if (serverLang && !state._langInitialized) {
    setLang(serverLang);
    state._langInitialized = true;
  }
  applyStaticShellTranslations();
  if (supportsMaps && !state.selectedBriefingMap) {
    state.selectedBriefingMap = briefData?.recommended_map_id || "jacques_bridge";
  }
  const visNav = visibleNavItems();
  if (visNav.length > 0 && !visNav.some((x) => x.id === state.view)) {
    state.view = visNav[0].id;
    initSidebarResizer();
  renderHeader();
  }
  renderStatus();
  renderProfiles();
  renderNav();
}

async function loadCurrentViewData() {
  if (state.view === "briefing") {
    const needOnboardStatus = !state.overlaySettings?.onboarding_dismissed && !state.onboardingStatus;
    const reuseFreshBriefing = state.briefing && Date.now() - (state._briefingLoadedAt || 0) < 600;
    const [briefData, cleanupData, onboardData] = await Promise.all([
      reuseFreshBriefing ? Promise.resolve(state.briefing) : api.briefing(),
      api.stashCleanup(),
      needOnboardStatus ? api.onboardingStatus(false).catch(() => null) : Promise.resolve(state.onboardingStatus),
    ]);
    state.briefing = briefData;
    state._briefingLoadedAt = Date.now();
    state.stashCleanup = cleanupData;
    if (onboardData) state.onboardingStatus = onboardData;
    if (!state.selectedBriefingMap) {
      state.selectedBriefingMap = briefData.recommended_map_id || "jacques_bridge";
    }
  } else if (state.view === "stash") {
    let triageErrMsg = "";
    const [res, cleanupData, triageData, raidData, curSync, mirrorData] = await Promise.all([
      api.items({
        q: state.itemQuery,
        category: state.itemCategory,
        macro: state.itemMacro !== "ALL" ? state.itemMacro : "",
        only_needed: state.itemMacro === "NEEDED",
        limit: 180,
        offset: state.itemOffset || 0,
      }),
      api.stashCleanup(state.stashObservedUsed ? { observed_used: state.stashObservedUsed } : {}),
      api.triage().catch((err) => {
        triageErrMsg = err?.message || "귀환 정산 데이터를 불러오지 못했습니다.";
        return null;
      }),
      api.raids(20).catch(() => null),
      api.stashSyncCurrent().catch(() => null),
      api.mirrorBoard().catch(() => null),
    ]);
    state.items = res.items || [];
    state.itemsTotal = res.total ?? state.items.length;
    state.stashCleanup = cleanupData;
    state.triage = triageData;
    state.triageError = triageErrMsg;
    state.mirrorBoard = mirrorData;
    if (mirrorData?.seq != null) {
      state.lastMirrorSeq = mirrorData.seq;
    }
    state.raidAnalytics = raidData;
    if (curSync?.preview && !state.stashSyncPreview) {
      state.stashSyncPreview = curSync.preview;
      state.stashToolsOpen = true;
    }
  } else if (state.view === "quests") {
    const hasMaps = state.health?.game?.capabilities?.maps !== false;
    const [qRes, mRes, mfMapRes, locHints] = await Promise.all([
      api.quests({ view: "dashboard" }),
      hasMaps ? api.mapPins(state.selectedMapId, { view: "dashboard" }).catch(() => null) : Promise.resolve(null),
      hasMaps ? api.metaforgeMapIntel(state.selectedMapId, ["hg-navigation", "hg-quest", "hg-gathering"]).catch(() => null) : Promise.resolve(null),
      hasMaps && !state.mapLootSearchResults ? api.searchLocationItems({ q: state.mapLootQuery || "", map_id: state.selectedMapId, limit: 14 }).catch(() => null) : Promise.resolve(null),
    ]);
    state.quests = qRes.quests || [];
    state.mapData = mRes;
    state.metaforgeMapIntel = mfMapRes;
    if (
      hasMaps &&
      !state._hydratedIngameNodes &&
      Array.isArray(mRes?.ingame_nodes_config?.item_ids) &&
      mRes.ingame_nodes_config.item_ids.length
    ) {
      state._hydratedIngameNodes = true;
      for (const iid of mRes.ingame_nodes_config.item_ids) {
        if (!Array.isArray(state.mapLootLayers)) state.mapLootLayers = [];
        if (!state.mapLootLayers.some((l) => l.item_id === iid)) {
          try {
            const sp = await api.mapItemSpawns(state.selectedMapId, iid);
            state.mapLootLayers.push({
              item_id: iid,
              name_ko: sp?.item_name || sp?.item_name_ko || sp?.item_ko || iid,
              color: ["#FBBF24", "#2DD4BF", "#38BDF8", "#F472B6", "#C084FC", "#A3E635", "#FB923C", "#FB7185"][
                state.mapLootLayers.length % 8
              ],
              visible: true,
              map_id: state.selectedMapId,
              spawnsData: sp,
            });
          } catch (_) {}
        }
      }
    } else {
      state._hydratedIngameNodes = true;
    }
    if (hasMaps && Array.isArray(state.mapLootLayers) && state.mapLootLayers.length) {
      await Promise.all(
        state.mapLootLayers.map(async (layer) => {
          try {
            layer.spawnsData = await api.mapItemSpawns(state.selectedMapId, layer.item_id);
            layer.map_id = state.selectedMapId;
          } catch (_) {}
        })
      );
    }
    if (locHints?.items) state.mapLootSearchResults = locHints.items;
    if (state.focusPinId || state.focusQuestId) {
      const fIdx = (mRes?.pins || []).findIndex((p) => (state.focusPinId && p.pin_id === state.focusPinId) || (state.focusQuestId && p.quest_id === state.focusQuestId));
      if (fIdx >= 0) state.selectedPinIdx = fIdx;
      state.focusPinId = state.focusQuestId = "";
    } else if (state.selectedPinIdx >= (mRes?.pins?.length || 0)) {
      state.selectedPinIdx = 0;
    }
  } else if (state.view === "growth") {
    const [gRes, mfRes] = await Promise.all([api.growth(), api.metaforgeConsensus().catch(() => null)]);
    state.growth = gRes;
    state.metaforgeConsensus = mfRes;
  } else if (state.view === "planner") {
    state.growth = await api.growth();
  }
}

async function switchView(viewId) {
  const allowed = visibleNavItems();
  if (!allowed.some((item) => item.id === viewId)) {
    const fallback = allowed[0]?.id || "stash";
    if (state.view === fallback) return;
    viewId = fallback;
  }
  state.view = viewId;
  state.calibratingPin = null;
  renderNav();
  initSidebarResizer();
  renderHeader();
  const root = document.getElementById("view-root");
  root.innerHTML = `<div class="empty-state">불러오는 중...</div>`;
  try {
    await loadCurrentViewData();
    renderView();
  } catch (err) {
    root.innerHTML = `<div class="empty-state">데이터 로드 실패: ${esc(err.message)}</div>`;
    toast(err.message, "err");
  }
}

function buildViewContext() {
  return {
    state,
    api,
    esc,
    toast,
    badgeClass,
    ICONS,
    QUEST_STATUS_OPTIONS: localizedQuestStatusOptions(),
    EQUIPMENT_CATS,
    MAP_IDS,
    loadCoreState,
    loadCurrentViewData,
    renderView,
    switchView,
    openItemDrawer,
    adjustStock,
    switchUiLanguage,
    openFeedback: () => openFeedbackModal({ state, esc, toast }),
    openAICopilot: (initialPrompt = "") =>
      openAICommandModal({ esc, toast, initialPrompt, onApplied: () => refreshAll(true) }),
  };
}

function renderView() {
  const root = document.getElementById("view-root");
  const ctx = buildViewContext();
  if (state.view === "briefing") renderBriefingView(root, ctx);
  else if (state.view === "stash") renderStashView(root, ctx);
  else if (state.view === "quests") renderQuestsAndMapView(root, ctx);
  else if (state.view === "growth") renderGrowthView(root, ctx);
  else if (state.view === "planner") renderMasteryPlannerView(root, ctx);
  if (getLang() !== "ko") {
    translateDomTree(root, getLang());
  }
}

/* ==================== DRAWERS: Item Detail & Settings/Advanced ==================== */
async function adjustStock(itemId, place, delta, cur) {
  const next = Math.max(0, (Number.isFinite(cur) ? cur : 0) + delta);
  try {
    await api.updateStock(itemId, {
      [place]: next,
      expected_profile_id: state.activeProfileId,
    });
    await loadCoreState();
    await loadCurrentViewData();
    renderView();
    if (state.drawerMode === "item" && state.selectedItemId === itemId) {
      await openItemDrawer(itemId);
    }
  } catch (err) {
    toast(err.message, "err");
    await refreshAll(true);
  }
}

async function openItemDrawer(itemId) {
  state.drawerMode = "item";
  state.selectedItemId = itemId;
  document.getElementById("drawer-backdrop").classList.remove("hidden");
  document.getElementById("item-drawer").classList.remove("hidden");
  document.getElementById("drawer-kicker").textContent = "ITEM DETAIL";
  document.getElementById("drawer-title").textContent = "불러오는 중...";
  document.getElementById("drawer-body").innerHTML = `<div class="empty-state">로딩 중...</div>`;

  try {
    const [{ item }, tmplStats] = await Promise.all([
      api.itemDetail(itemId),
      api.visionTemplates(itemId).catch(() => null),
    ]);
    const drawerProfileId = item.profile_id ?? state.activeProfileId;
    state.drawerProfileId = drawerProfileId;
    const savedTarget = item.personal_target ?? item.target ?? null;
    const origStashStr = item.stash_qty != null ? String(item.stash_qty) : "";
    const origBagStr = item.bag_qty != null ? String(item.bag_qty) : "";
    const origSafeStr = String(item.safe_pocket_qty ?? 0);
    const origTargetStr = savedTarget != null ? String(savedTarget) : "";
    const origLocked = Boolean(item.locked);
    const origRecipe = Boolean(item.recipe_known);
    let explicitClearTarget = false;
    const hasSafePocket = state.health?.game?.rules?.has_safe_pocket !== false;
    const hasCharacters = state.health?.game?.rules?.has_characters !== false;
    const currencySym = state.health?.game?.currency_symbol || "단위";
    const d = item.decision;
    const itTmpl = tmplStats?.item || { square_templates: 0, wide_templates: 0, tooltip_75: 0 };
    const curL = getLang();
    const profNoteDisp = item.profession_note
      ? curL === "ko"
        ? item.profession_note
        : t(item.profession_material ? "item_drawer.prof_badge_needed" : "item_drawer.prof_badge_ref")
      : "";
    const cosNoteDisp = item.cosmetic_note
      ? curL === "ko"
        ? item.cosmetic_note
        : t("item_drawer.cos_badge")
      : "";
    const unregTxt = t("item_drawer.unregistered");
    const riskStockLine = hasSafePocket
      ? t("item_drawer.risk_stock_sp", {
          stash: item.stash_qty ?? unregTxt,
          sp: item.safe_pocket_qty ?? 0,
          bag: item.bag_qty ?? unregTxt,
          res: d.reserved_qty ?? 0,
        })
      : t("item_drawer.risk_stock_nosp", {
          stash: item.stash_qty ?? unregTxt,
          bag: item.bag_qty ?? unregTxt,
          res: d.reserved_qty ?? 0,
        });
    const riskForecastHtml = t("item_drawer.risk_forecast", {
      ext: esc(d.total_if_extracted ?? "?"),
      lost: esc(d.at_risk_if_died ?? 0),
      shortage: d.shortage_if_died > 0 ? esc(t("item_drawer.risk_shortage", { n: d.shortage_if_died })) : "",
    });
    document.getElementById("drawer-title").textContent = item.name || localizedItemName(item) || item.ko;
    document.getElementById("drawer-body").innerHTML = `
      <div id="dr-profile-warn" class="hidden" style="padding:8px 10px; border-radius:8px; background:rgba(255,96,104,0.14); border:1px solid rgba(255,96,104,0.45); color:var(--red); font-size:12px">
        ${esc(t(hasCharacters ? "item_drawer.profile_changed_char" : "item_drawer.profile_changed_prof"))}
      </div>
      <div class="settings-section">
        <div class="chip-row" style="gap:6px; margin-bottom:8px; flex-wrap:wrap">
          <span class="badge ${badgeClass(d.kind)}">${esc(d.badge)}</span>
          <span class="badge badge-neutral">${esc(item.category || "-")}</span>
          <span class="badge badge-neutral mono">기본 원가 ${colorizeCurrencyHtml(item.base_price_formatted || item.price_formatted)}</span>
          ${
            item.price_source === "recorded_quote" && item.best_trader
              ? `<span class="badge badge-essential mono">기록 매입가 · ${esc(item.best_trader)} ${colorizeCurrencyHtml(item.best_trader_price_formatted)}</span>`
              : item.best_trader
                ? `<span class="badge badge-valuable mono">평판 기준 예상가 · ${esc(item.best_trader)} ${colorizeCurrencyHtml(item.best_trader_price_formatted)}</span>`
                : ""
          }
          ${
            item.price_source === "recorded_quote" && item.reputation_expected_price_formatted
              ? `<span class="badge badge-neutral mono">평판 기준 예상가 · ${esc(item.reputation_expected_trader || "")} ${colorizeCurrencyHtml(item.reputation_expected_price_formatted)}</span>`
              : ""
          }
          ${
            item.price_source !== "recorded_quote" && item.recorded_quote_price_formatted
              ? `<span class="badge badge-neutral mono">기록 매입가 · ${esc(item.recorded_quote_trader || "")} ${colorizeCurrencyHtml(item.recorded_quote_price_formatted)}</span>`
              : ""
          }
          ${item.value_per_slot ? `<span class="badge badge-neutral mono">칸당 ${colorizeCurrencyHtml(item.value_per_slot_formatted)}</span>` : ""}
          ${profNoteDisp ? `<span class="badge badge-neutral" style="color:${item.profession_material ? "#2DD4BF" : "#67E8F9"}" data-no-i18n="1">${esc(profNoteDisp)}</span>` : ""}
          ${cosNoteDisp ? `<span class="badge badge-neutral" style="color:#C084FC" data-no-i18n="1">${esc(cosNoteDisp)}</span>` : ""}
        </div>
        <div class="muted" style="font-size:12px; margin-bottom:6px">${esc(item.en)} · ${esc(item.id)}</div>
        <div style="white-space:pre-line; font-size:13px">${colorizeCurrencyHtml(d.card_detail)}</div>
        ${
          (item.swap_verdict?.label || item.swap_verdict?.label_ko)
            ? `<div style="margin-top:8px; padding:7px 10px; border-radius:7px; background:rgba(8,18,24,0.88); border:1px solid ${esc(item.swap_verdict.color_hex || "#53F291")}66; color:${esc(item.swap_verdict.color_hex || "#53F291")}; font-size:12px; font-weight:700">
                 🎒 ${colorizeCurrencyHtml(item.swap_verdict.label || item.swap_verdict.label_ko)}
               </div>`
            : ""
        }
        <div style="margin-top:10px; padding:8px 10px; border-radius:8px; background:var(--bg-1); border:1px solid var(--border); font-size:12px">
          <div style="font-weight:700; margin-bottom:4px" data-no-i18n="1">${esc(t("item_drawer.risk_title"))}</div>
          <div class="muted mono" data-no-i18n="1">${esc(riskStockLine)}</div>
          <div class="muted" style="margin-top:2px" data-no-i18n="1">${riskForecastHtml}</div>
        </div>
      </div>
      ${renderItemLocationsDrawerSection(item, esc)}
      ${
        item.trader_payouts?.supported && Array.isArray(item.trader_payouts?.payouts) && item.trader_payouts.payouts.length > 0
          ? `<div class="settings-section">
              <div class="row-between" style="margin-bottom:6px; gap:6px; flex-wrap:wrap">
                <h3 style="margin:0">샤토 상인 평판 기준 예상가 (주기 변동 참고폭 80%~120%)</h3>
                <span class="muted mono" style="font-size:11px">기본 원가 ${colorizeCurrencyHtml(item.trader_payouts.base_price_formatted || item.base_price_formatted || item.price_formatted)}</span>
              </div>
              <div style="display:flex; flex-direction:column; gap:4px">
                ${item.trader_payouts.payouts
                  .map(
                    (p) => `<div class="row-between" style="padding:4px 7px; border-radius:6px; font-size:12px; background:${p.is_best ? "rgba(83,242,145,0.09)" : "var(--bg-1)"}; border:1px solid ${p.is_best ? "rgba(83,242,145,0.38)" : "var(--border)"}; gap:6px; flex-wrap:wrap">
                      <div style="display:flex; align-items:center; gap:5px; flex-wrap:wrap">
                        <strong style="color:${p.is_best ? "var(--green)" : "var(--text-0)"}">${esc(p.name)}</strong>
                        <select class="select-input mono" data-dr-trader-rep="${esc(p.trader_id)}" style="padding:1px 4px; font-size:11px; height:22px; width:auto">
                          ${[1, 2, 3, 4, 5]
                            .map((rk) => {
                              const rom = ["I", "II", "III", "IV", "V"][rk - 1];
                              const pct = (rk - 1) * 5;
                              return `<option value="${rk}" ${Number(p.rank) === rk ? "selected" : ""}>${rom} (${pct > 0 ? `+${pct}%` : "기본"})</option>`;
                            })
                            .join("")}
                        </select>
                        ${p.is_specialty ? `<span class="badge badge-neutral" style="font-size:10px; padding:1px 5px; color:#38BDF8">전문</span>` : ""}
                        ${p.is_best ? `<span class="badge badge-valuable" style="font-size:10px; padding:1px 5px">평판 예상 최고</span>` : ""}
                      </div>
                      <div class="mono" style="text-align:right">
                        <strong>예상 ${colorizeCurrencyHtml(p.expected_formatted)}</strong>
                        <span class="muted" style="font-size:10.5px; margin-left:4px">(주기 변동폭 ${colorizeCurrencyHtml(p.cycle_min_formatted)}~${colorizeCurrencyHtml(p.cycle_max_formatted)})</span>
                      </div>
                    </div>`
                  )
                  .join("")}
              </div>
              <div class="muted" style="font-size:11px; margin-top:6px">위 금액은 평판 단계(I~V, 단계당 +5%) 기준 예상가이며 확정 매입가가 아닙니다. 상점 갱신 주기마다 80%~120% 변동 배율이 적용되며, 직접 입력한 실제 거래가는 아래 '상인 기록 매입가'에 별도로 구분됩니다.</div>
            </div>`
          : ""
      }
      <div class="settings-section">
        <h3>상인 기록 매입가 (직접 확인한 실제 거래가 기록)</h3>
        ${
          (item.quotes || []).length
            ? `<div style="margin-bottom:8px">${item.quotes
                .map((q) => `<div class="row-between" style="font-size:12.5px; padding:3px 0"><span>${esc(q.trader)}</span><strong class="mono">${colorizeCurrencyHtml(q.price_formatted)}</strong></div>`)
                .join("")}</div>`
            : `<div class="muted" style="font-size:12px; margin-bottom:8px">기록된 상인 매입가가 없습니다.</div>`
        }
        <div style="display:grid; grid-template-columns:1fr 96px auto; gap:6px">
          <input id="dr-q-trader" class="text-input" placeholder="상인/거래처명" />
          <input id="dr-q-price" class="text-input mono" type="number" min="0" placeholder="${esc(currencySym)}" />
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dr-quote">기록</button>
        </div>
        ${
          state.health?.game?.currency?.tiered_display
            ? `<div id="dr-q-price-preview" class="muted mono" style="font-size:11px; margin-top:4px">동화 단위 입력 (100동 = 1실 · 100실 = 1금)</div>`
            : ""
        }
      </div>

      <div class="settings-section">
        <h3>수동 재고 · ${state.health?.game?.rules?.has_safe_pocket === false ? "보유" : "금고"} · 보호 설정</h3>
        <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:10px">
          <label class="field-label">창고 (확정 보관) <input id="dr-stash" class="text-input mono" type="number" min="0" value="${item.stash_qty ?? ""}" placeholder="미등록" /></label>
          <label class="field-label">가방 (사망 시 손실) <input id="dr-bag" class="text-input mono" type="number" min="0" value="${item.bag_qty ?? ""}" placeholder="미등록" /></label>
          ${
            state.health?.game?.rules?.has_safe_pocket === false
              ? ""
              : `<label class="field-label">금고 (사망 보호) <input id="dr-safe-pocket" class="text-input mono" type="number" min="0" value="${item.safe_pocket_qty ?? 0}" placeholder="0" /></label>`
          }
          <label class="field-label">
            <span class="row-between"><span>개인 목표</span>${savedTarget != null ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-dr-clear-target" style="padding:1px 6px; font-size:10.5px">해제</button>` : ""}</span>
            <input id="dr-target" class="text-input mono" type="number" min="0" value="${origTargetStr}" placeholder="자동" />
          </label>
        </div>
        <div style="display:flex; flex-direction:column; gap:6px; margin-bottom:10px">
          <label style="display:flex; align-items:center; gap:6px; cursor:pointer"><input id="dr-lock" type="checkbox" ${item.locked ? "checked" : ""} /> 개인 보호 (처분 제외)</label>
          <label style="display:flex; align-items:center; gap:6px; cursor:pointer"><input id="dr-recipe" type="checkbox" ${item.recipe_known ? "checked" : ""} /> 제작법 등록 완료</label>
        </div>
        <button type="button" class="btn btn-primary" id="btn-dr-save" style="width:100%">저장</button>
      </div>

      <div class="settings-section">
        <div class="row-between" style="margin-bottom:6px">
          <h3 style="margin:0; font-size:13px">인식 아이콘 교정</h3>
          ${isDeveloperMode() ? `<span class="muted mono" style="font-size:11px">일반 ${itTmpl.square_templates} · 무기 ${itTmpl.wide_templates} · 75B ${itTmpl.tooltip_75}</span>` : ""}
        </div>
        <div class="muted" style="font-size:11.5px; margin-bottom:8px">아이콘이 잘못 인식될 때 기억을 초기화하면 다음 마우스 호버 시 새로 학습합니다.</div>
        <div style="display:flex; gap:6px; margin-bottom:${isDeveloperMode() ? "8px" : "0"}">
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dr-forget" style="flex:1">이 아이템 아이콘 다시 학습</button>
        </div>
        ${
          isDeveloperMode()
            ? `<div style="display:flex; gap:6px">
                 <input id="dr-reassign-to" class="text-input mono" placeholder="이전할 대상 item_id (예: ID_...)" style="flex:1" />
                 <button type="button" class="btn btn-ghost btn-sm" id="btn-dr-reassign">오인식 이동</button>
               </div>`
            : ""
        }
      </div>
    `;
    document.querySelectorAll("[data-dr-trader-rep]").forEach((sel) => {
      sel.addEventListener("change", async () => {
        const tid = sel.getAttribute("data-dr-trader-rep");
        const rk = Number(sel.value || 1);
        if (!tid) return;
        try {
          state.traderReputations = await api.saveTraderReputations({ trader_id: tid, rank: rk });
          await loadCoreState();
          await loadCurrentViewData();
          renderView();
          await openItemDrawer(item.id);
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
    document.getElementById("dr-q-price")?.addEventListener("input", (ev) => {
      const prevEl = document.getElementById("dr-q-price-preview");
      if (!prevEl) return;
      const raw = String(ev.target.value || "").trim();
      prevEl.innerHTML =
        raw === "" || Number.isNaN(Number(raw))
          ? esc(t("quotes.unit_hint"))
          : t("quotes.converted_preview", { amount: formatCurrencyAmountHtml(Number(raw)) });
    });
    let quoteSaveBusy = false;
    document.getElementById("btn-dr-quote")?.addEventListener("click", async (ev) => {
      if (quoteSaveBusy) return;
      const btn = ev.currentTarget;
      const traderEl = document.getElementById("dr-q-trader");
      const priceEl = document.getElementById("dr-q-price");
      const trader = (traderEl?.value || "").trim();
      const priceRaw = (priceEl?.value || "").trim();
      if (!trader || priceRaw === "") {
        toast(t("quotes.enter_trader_price", { sym: currencySym }), "err");
        return;
      }
      if (!/^\d+$/.test(priceRaw)) {
        toast(t("quotes.positive_int"), "err");
        return;
      }
      const priceInt = Number(priceRaw);
      if (!Number.isSafeInteger(priceInt) || priceInt <= 0) {
        toast(t("quotes.safe_positive_int"), "err");
        return;
      }

      const reqGameId = state.health?.game?.game_id || "";
      const reqProfileId = drawerProfileId;
      const reqItemId = item.id;
      const isSameSession = () =>
        (state.health?.game?.game_id || "") === reqGameId &&
        state.activeProfileId === reqProfileId;

      quoteSaveBusy = true;
      if (btn) btn.disabled = true;
      let confirmedSaved = false;
      try {
        const res = await api.recordQuote({ item_id: reqItemId, trader, price: priceInt });
        const exactMatch =
          res &&
          res.ok === true &&
          res.item_id === reqItemId &&
          String(res.trader || "").trim().toLowerCase() === trader.toLowerCase() &&
          Number(res.price) === priceInt;
        if (!exactMatch) {
          const mismatchErr = new Error(
            (res && typeof res.error === "string" && res.error) || t("quotes.verify_mismatch")
          );
          mismatchErr.uncertain = !(res && res.ok === false);
          mismatchErr.definiteFailure = Boolean(res && res.ok === false);
          throw mismatchErr;
        }
        confirmedSaved = true;
      } catch (err) {
        if (err && err.uncertain && !err.definiteFailure) {
          // Response lost / malformed: recheck ONLY this individual trader's stored row on `item.quotes`!
          try {
            const detail = await api.itemDetail(reqItemId);
            const quotesList = Array.isArray(detail?.item?.quotes) ? detail.item.quotes : [];
            const found = quotesList.find(
              (qRow) => String(qRow?.trader || "").trim().toLowerCase() === trader.toLowerCase()
            );
            if (found && Number(found.price) === priceInt) {
              confirmedSaved = true;
            }
          } catch (_) {}
          if (!confirmedSaved) {
            if (isSameSession()) {
              toast(t("quotes.verify_keep_prev"), "err");
            }
            quoteSaveBusy = false;
            if (btn) btn.disabled = false;
            return;
          }
        } else {
          if (isSameSession()) {
            toast(err?.message || t("quotes.save_failed"), "err");
          }
          quoteSaveBusy = false;
          if (btn) btn.disabled = false;
          return;
        }
      }

      if (!isSameSession()) {
        quoteSaveBusy = false;
        if (btn) btn.disabled = false;
        return;
      }
      toast(t("quotes.saved", { trader, amount: formatCurrencyAmount(priceInt) }));
      try {
        await loadCoreState();
        await loadCurrentViewData();
        if (!isSameSession()) return;
        renderView();
        if (state.drawerMode === "item" && state.selectedItemId === reqItemId) {
          await openItemDrawer(reqItemId);
        }
      } catch (_) {
        if (isSameSession()) {
          toast(t("quotes.saved_refresh_failed"), "err");
        }
      } finally {
        quoteSaveBusy = false;
        if (btn) btn.disabled = false;
      }
    });
    bindItemLocationsDrawerEvents({ item, state, api, toast, closeDrawer, switchView, openItemDrawer });
    document.getElementById("btn-dr-clear-target")?.addEventListener("click", () => {
      const inp = document.getElementById("dr-target");
      if (inp) inp.value = "";
      explicitClearTarget = true;
    });
    document.getElementById("btn-dr-save").addEventListener("click", async () => {
      try {
        const rawVal = (id) => (document.getElementById(id)?.value || "").trim();
        const curStashRaw = rawVal("dr-stash");
        const curBagRaw = rawVal("dr-bag");
        const curSafeRaw = rawVal("dr-safe-pocket");
        const curTargetRaw = rawVal("dr-target");
        const curLocked = Boolean(document.getElementById("dr-lock")?.checked);
        const curRecipe = Boolean(document.getElementById("dr-recipe")?.checked);
        const payload = {
          expected_profile_id: drawerProfileId,
          expected_game_id: state.health?.game?.game_id || undefined,
        };
        let hasChange = false;
        if (curStashRaw !== origStashStr) {
          payload.stash = curStashRaw === "" ? null : Number(curStashRaw);
          hasChange = true;
        }
        if (curBagRaw !== origBagStr) {
          payload.bag = curBagRaw === "" ? null : Number(curBagRaw);
          hasChange = true;
        }
        if (hasSafePocket && curSafeRaw !== origSafeStr) {
          payload.safe_pocket = curSafeRaw === "" ? 0 : Number(curSafeRaw);
          hasChange = true;
        }
        if (curTargetRaw !== origTargetStr && (curTargetRaw !== "" || explicitClearTarget || origTargetStr !== "")) {
          payload.target = curTargetRaw === "" ? null : Number(curTargetRaw);
          hasChange = true;
        }
        if (curLocked !== origLocked) {
          payload.locked = curLocked;
          hasChange = true;
        }
        if (curRecipe !== origRecipe) {
          payload.recipe_known = curRecipe;
          hasChange = true;
        }
        if (hasChange) {
          await api.updateStock(item.id, payload);
        }
        toast(t("item_drawer.saved"));
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await openItemDrawer(item.id);
      } catch (err) {
        toast(err.message, "err");
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
      }
    });
    document.getElementById("btn-dr-forget")?.addEventListener("click", async () => {
      try {
        const res = await api.forgetTemplates({ item_id: item.id });
        toast(t("item_drawer.forget_done", { n: res.total_removed }));
        await openItemDrawer(item.id);
      } catch (err) { toast(err.message, "err"); }
    });
    document.getElementById("btn-dr-reassign")?.addEventListener("click", async () => {
      try {
        const toId = document.getElementById("dr-reassign-to").value.trim();
        if (!toId) throw new Error(t("item_drawer.reassign_enter_id"));
        const res = await api.reassignTemplates({ from_item_id: item.id, to_item_id: toId });
        toast(t("item_drawer.reassign_done", { name: res.to_name_ko, id: toId, n: res.total_moved }));
        await openItemDrawer(item.id);
      } catch (err) { toast(err.message, "err"); }
    });
    if (getLang() !== "ko") {
      translateDomTree(document.getElementById("item-drawer"), getLang());
    }
  } catch (err) {
    document.getElementById("drawer-body").innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
  }
}

function triggerGameHub(forceManual = true) {
  return openGameHubModal({
    esc,
    toast,
    forceManual,
    onApplied: () => {
      state.itemOffset = 0;
      state.selectedBriefingMap = "";
      return refreshAll(true);
    },
  });
}

async function openSettingsDrawer() {
  return renderSettingsDrawer({
    state,
    esc,
    toast,
    closeDrawer,
    loadCoreState,
    loadCurrentViewData,
    renderView,
    openGameHub: triggerGameHub,
    switchUiLanguage,
    openFeedback: () => openFeedbackModal({ state, esc, toast }),
  });
}

function closeDrawer() {
  state.drawerMode = state.selectedItemId = state.drawerProfileId = null;
  document.getElementById("drawer-backdrop").classList.add("hidden");
  document.getElementById("item-drawer").classList.add("hidden");
  const drBody = document.getElementById("drawer-body");
  if (drBody) drBody.innerHTML = "";
}

/* ==================== GLOBAL INIT & LIVE SYNC ==================== */
async function refreshAll(silent = false) {
  try {
    await loadCoreState();
    await loadCurrentViewData();
    renderView();
    if (!silent) toast("최신 로컬 데이터를 불러왔습니다.");
  } catch (err) {
    if (!silent) toast(err.message, "err");
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  const iconSlot = document.getElementById("settings-icon-slot");
  if (iconSlot) iconSlot.innerHTML = ICONS.settings;

  document.getElementById("profile-select").addEventListener("change", async (e) => {
    try {
      await api.switchProfile(Number(e.target.value));
      state.selectedBriefingMap = ""; state.userSelectedBriefingMap = "";
      toast("캐릭터 프로필을 전환했습니다.");
      await refreshAll(true);
    } catch (err) {
      toast(err.message, "err");
    }
  });

  document.getElementById("btn-delete-active-profile")?.addEventListener("click", async () => {
    if ((state.profiles || []).length <= 1) {
      toast("최소 1개의 캐릭터 프로필은 남겨야 합니다.", "err");
      return;
    }
    const selId = Number(document.getElementById("profile-select")?.value || state.activeProfileId);
    const targetProf = state.profiles.find((p) => p.profile_id === selId) || state.profiles.find((p) => p.is_active);
    if (!targetProf) return;
    if (
      !window.confirm(
        `'${targetProf.display_tag}' 프로필과 해당 캐릭터의 재고·퀘스트·숙련 기록을 삭제할까요?\n(남아 있는 다른 캐릭터 프로필 데이터는 100% 보존됩니다.)`
      )
    ) {
      return;
    }
    try {
      const res = await api.deleteProfile(targetProf.profile_id);
      state.selectedBriefingMap = "";
      state.userSelectedBriefingMap = "";
      toast(`'${targetProf.profile_name}' 프로필을 삭제했습니다 (현재 활성: ${res.active?.profile_name || "자동 전환"}).`);
      await refreshAll(true);
    } catch (err) {
      toast(err.message, "err");
    }
  });

  document.getElementById("btn-open-feedback")?.addEventListener("click", () =>
    openFeedbackModal({ state, esc, toast })
  );
  document.getElementById("topbar-lang-select")?.addEventListener("change", (e) => {
    switchUiLanguage(e.target.value);
  });
  document.getElementById("btn-open-hub")?.addEventListener("click", () => triggerGameHub(true));
  document.getElementById("btn-open-settings").addEventListener("click", openSettingsDrawer);
  document.getElementById("btn-top-ai-cmd")?.addEventListener("click", () =>
    openAICommandModal({ esc, toast, onApplied: () => refreshAll(true) })
  );
  document.getElementById("ai-modal-backdrop")?.addEventListener("click", closeAICommandModal);
  document.getElementById("btn-refresh").addEventListener("click", () => refreshAll(false));
  document.getElementById("btn-top-quest-sync").addEventListener("click", async () => {
    try {
      const res = await api.autoSyncQuests();
      toast(res.message, res.ok ? "ok" : "err");
      await refreshAll(true);
    } catch (err) {
      toast(err.message, "err");
    }
  });

  document.getElementById("drawer-close").addEventListener("click", closeDrawer);
  document.getElementById("drawer-backdrop").addEventListener("click", closeDrawer);

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "d") {
      e.preventDefault();
      const next = !isDeveloperMode();
      setDeveloperMode(next);
      if (!next) {
        api.setHudDiagnostics({ mode: "full", clear_overrides: true }).catch(() => {});
      }
      toast(
        next
          ? "🛠 개발자 모드가 켜졌습니다 (그래픽 엔진 · HUD 프로파일러 · 진단 도구 표시)."
          : "일반 사용자 모드로 전환했습니다 (개발자 도구 숨김)."
      );
      if (state.drawerMode === "settings") openSettingsDrawer();
      else if (state.drawerMode === "item" && state.selectedItemId) openItemDrawer(state.selectedItemId);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (isAICommandModalOpen()) closeAICommandModal();
      else openAICommandModal({ esc, toast, onApplied: () => refreshAll(true) });
      return;
    }
    const tag = (document.activeElement?.tagName || "").toLowerCase();
    const typing = tag === "input" || tag === "textarea" || tag === "select";
    if (e.key === "Escape") {
      if (isFeedbackModalOpen()) {
        closeFeedbackModal();
      } else if (isAICommandModalOpen()) {
        closeAICommandModal();
      } else if (state.calibratingPin) {
        state.calibratingPin = null;
        renderView();
      } else {
        closeDrawer();
      }
      return;
    }
    if (typing) return;
    if (e.key === "/") {
      e.preventDefault();
      if (state.view !== "stash") {
        switchView("stash").then(() => document.getElementById("item-search")?.focus());
      } else {
        document.getElementById("item-search")?.focus();
      }
    } else if (e.key === ",") {
      e.preventDefault();
      openSettingsDrawer();
    } else if (["1", "2", "3", "4", "5"].includes(e.key)) {
      const allowed = visibleNavItems();
      const target = allowed[Number(e.key) - 1];
      if (target && isViewAllowed(target.id)) switchView(target.id);
    }
  });

  initSidebarResizer();
  renderHeader();
  await refreshAll(true);
  await triggerGameHub(false);
  if (new URLSearchParams(window.location.search).get("ai") === "1") {
    openAICommandModal({ esc, toast, onApplied: () => refreshAll(true) });
  }

  window.addEventListener("focus", async () => {
    if (state._pendingBgSync && !state.drawerMode && !state.stashSyncBusy && !state.calibratingPin) {
      state._pendingBgSync = false;
      state._lastBgSyncAt = Date.now();
      try {
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
      } catch (_) {}
    }
  });

  // Live cross-process SQLite sync every 3 seconds when tab is visible
  setInterval(async () => {
    if (document.hidden || state.stashSyncBusy || state.calibratingPin) return;
    try {
      const h = await api.health();
      const nextRev = h.db_revision ?? h.runtime?.db_revision ?? null;
      const nextProf = h.active_profile_id ?? h.runtime?.active_profile_id ?? null;
      if (state.drawerMode === "item" && nextProf != null && state.drawerProfileId != null && nextProf !== state.drawerProfileId) {
        document.getElementById("dr-profile-warn")?.classList.remove("hidden");
      }
      if (state.drawerMode) return;
      const tag = (document.activeElement?.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea") return;
      if ((nextRev && nextRev !== state.lastDbRevision) || (nextProf != null && nextProf !== state.activeProfileId)) {
        state.lastDbRevision = nextRev;
        state.activeProfileId = nextProf;
        // Throttle background WebView2 DOM rebuilds while game window holds focus (`!document.hasFocus()`)
        const nowMs = Date.now();
        if (!document.hasFocus() && nowMs - (state._lastBgSyncAt || 0) < 12000) {
          state._pendingBgSync = true;
          return;
        }
        state._pendingBgSync = false;
        state._lastBgSyncAt = nowMs;
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
      } else if (
        state.view === "stash" &&
        h.mirror_seq != null &&
        h.mirror_seq !== state.lastMirrorSeq &&
        state.mirrorBoard?.enabled !== false
      ) {
        state.lastMirrorSeq = h.mirror_seq;
        state.mirrorBoard = await api.mirrorBoard().catch(() => state.mirrorBoard);
        renderView();
      }
    } catch {
      // Quietly retry next tick
    }
  }, 3000);
});
