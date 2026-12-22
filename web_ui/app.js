import { closeAICommandModal, isAICommandModalOpen, openAICommandModal } from "./ai_command_modal.js";
import { api } from "./api.js";
import { openGameHubModal } from "./hub.js";
import { ICONS } from "./icons.js";
import { renderSettingsDrawer } from "./settings_drawer.js";
import { renderBriefingView } from "./views/briefing_view.js";
import { renderGrowthView } from "./views/growth_view.js";
import { renderQuestsAndMapView } from "./views/quests_map_view.js";
import { renderStashView } from "./views/stash_view.js";

const NAV_ITEMS = [
  { id: "briefing", label: "출격 브리핑", subtitle: "어느 맵으로 갈지 3초 판단 · 퀘스트 묶음 · 필수 열쇠 · 부족 파밍품", icon: "briefing", badgeKey: "briefing" },
  { id: "stash", label: "창고 & 루팅", subtitle: "창고 정리 계산 · 실시간 스캔 · 아이템/장비 통합 검색", icon: "stash", badgeKey: "needed" },
  { id: "quests", label: "퀘스트 & 지도", subtitle: "NPC 스토리 체인(#1→#10) · 인터랙티브 지도 · 1클릭 핀 위치 보정", icon: "quests", badgeKey: "activeQuests" },
  { id: "growth", label: "캐릭터 & 성장", subtitle: "빌드별 비전투 숙련 투자 순서 · 랭크 관리", icon: "growth" },
];

const QUEST_STATUS_OPTIONS = [
  ["in_progress", "진행 중"],
  ["pinned", "추적기 고정"],
  ["satisfied", "목표 충족"],
  ["ready_to_turn_in", "제출 대기"],
  ["completed", "완료"],
  ["reference_candidate", "참고 후보"],
  ["excluded", "제외"],
];

const EQUIPMENT_CATS = new Set(["Weapons", "Armor", "Bags", "Recipes"]);
const MAP_IDS = ["jacques_bridge", "sarlat_farm", "sombre_forest"];

const state = {
  view: "briefing",
  health: null,
  summary: null,
  profiles: [],
  categories: [],
  briefing: null,
  selectedBriefingMap: "",
  // Stash & Looting
  items: [],
  itemQuery: "",
  itemCategory: "",
  itemMacro: "ALL", // ALL | NEEDED | FUTURE | VALUABLE | EQUIP
  stashCleanup: null,
  triage: null,
  stashObservedUsed: "",
  stashSyncPreview: null,
  stashSyncBusy: false,
  stashToolsOpen: false,
  raidPanelOpen: false,
  raidAnalytics: null,
  // Quests & Map
  quests: [],
  questFilter: "CHAIN", // CHAIN | ACTIVE | ALL
  showPassedChain: false,
  selectedMapId: "sarlat_farm",
  mapData: null,
  selectedPinIdx: 0,
  calibratingPin: null, // { quest_id, title_ko, map_id } | null
  // Growth
  growth: null,
  // Settings Drawer (overlay + profiles + advanced samples)
  overlaySettings: null,
  samples: null,
  preflight: null,
  gamePacks: null,
  drawerMode: null, // 'item' | 'settings' | null
  selectedItemId: null,
  lastDbRevision: null,
};

function esc(v) {
  return String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function toast(msg, kind = "ok") {
  const host = document.getElementById("toast-stack");
  const el = document.createElement("div");
  el.className = `toast ${kind === "err" ? "toast-err" : "toast-ok"}`;
  el.textContent = msg;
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
    if (item.id === "growth" && caps.growth === false) return false;
    return true;
  });
}

function renderNav() {
  const nav = document.getElementById("nav-list");
  const s = state.summary;
  const activeQ = s?.quests?.active_count || 0;
  const neededQ = (s?.items?.essential_count || 0) + (s?.items?.quest_uncertain_count || 0);
  const mapQ = state.briefing?.total_active_map_quests || 0;
  const items = visibleNavItems();

  nav.innerHTML = items.map((item) => {
    let badge = "";
    if (item.badgeKey === "briefing" && mapQ > 0) badge = `<span class="nav-badge">${mapQ}</span>`;
    if (item.badgeKey === "needed" && neededQ > 0) badge = `<span class="nav-badge">${neededQ}</span>`;
    if (item.badgeKey === "activeQuests" && activeQ > 0) badge = `<span class="nav-badge">${activeQ}</span>`;
    return `
      <button type="button" class="nav-item ${state.view === item.id ? "active" : ""}" data-view="${item.id}">
        ${ICONS[item.icon] || ""}
        <span>${item.label}</span>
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
}

function renderHeader() {
  const meta = NAV_ITEMS.find((x) => x.id === state.view) || NAV_ITEMS[0];
  document.getElementById("page-title").textContent = meta.label;
  document.getElementById("page-subtitle").textContent = meta.subtitle;
}

function renderStatus() {
  const pill = document.getElementById("engine-status-pill");
  const txt = document.getElementById("engine-status-text");
  if (!state.health) {
    pill.querySelector(".dot").className = "dot dot-err";
    txt.textContent = "연결 끊김";
    return;
  }
  pill.querySelector(".dot").className = "dot dot-ok";
  const modeTag = state.health.integrated ? "통합 실행" : "로컬 API";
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
  }
}

async function loadCoreState() {
  const [health, summary, profData, catData, briefData, ovSet] = await Promise.all([
    api.health(),
    api.summary(),
    api.profiles(),
    api.categories(),
    api.briefing(),
    api.overlaySettings(),
  ]);
  state.health = health;
  state.lastDbRevision = health.db_revision || null;
  state.summary = summary;
  state.profiles = profData.profiles || [];
  state.categories = catData.categories || [];
  state.briefing = briefData;
  state.overlaySettings = ovSet;
  if (!state.selectedBriefingMap) {
    state.selectedBriefingMap = briefData.recommended_map_id || "jacques_bridge";
  }
  const visNav = visibleNavItems();
  if (visNav.length > 0 && !visNav.some((x) => x.id === state.view)) {
    state.view = visNav[0].id;
    renderHeader();
  }
  renderStatus();
  renderProfiles();
  renderNav();
}

async function loadCurrentViewData() {
  if (state.view === "briefing") {
    const [briefData, cleanupData] = await Promise.all([
      api.briefing(),
      api.stashCleanup(),
    ]);
    state.briefing = briefData;
    state.stashCleanup = cleanupData;
    if (!state.selectedBriefingMap) {
      state.selectedBriefingMap = briefData.recommended_map_id || "jacques_bridge";
    }
  } else if (state.view === "stash") {
    const [res, cleanupData, triageData, raidData, curSync] = await Promise.all([
      api.items({
        q: state.itemQuery,
        category: state.itemCategory,
        only_needed: state.itemMacro === "NEEDED",
        limit: 400,
      }),
      api.stashCleanup(state.stashObservedUsed ? { observed_used: state.stashObservedUsed } : {}),
      api.triage().catch(() => null),
      api.raids(20).catch(() => null),
      api.stashSyncCurrent().catch(() => null),
    ]);
    state.items = res.items || [];
    state.stashCleanup = cleanupData;
    state.triage = triageData;
    state.raidAnalytics = raidData;
    if (curSync?.preview && !state.stashSyncPreview) {
      state.stashSyncPreview = curSync.preview;
      state.stashToolsOpen = true;
    }
  } else if (state.view === "quests") {
    const hasMaps = state.health?.game?.capabilities?.maps !== false;
    const [qRes, mRes, mfMapRes] = await Promise.all([
      api.quests({}),
      hasMaps ? api.mapPins(state.selectedMapId).catch(() => null) : Promise.resolve(null),
      hasMaps
        ? api.metaforgeMapIntel(state.selectedMapId, ["hg-navigation", "hg-quest", "hg-gathering"]).catch(() => null)
        : Promise.resolve(null),
    ]);
    state.quests = qRes.quests || [];
    state.mapData = mRes;
    state.metaforgeMapIntel = mfMapRes;
    if (state.selectedPinIdx >= (mRes?.pins?.length || 0)) {
      state.selectedPinIdx = 0;
    }
  } else if (state.view === "growth") {
    const [gRes, mfRes] = await Promise.all([
      api.growth(),
      api.metaforgeConsensus().catch(() => null),
    ]);
    state.growth = gRes;
    state.metaforgeConsensus = mfRes;
  }
}

async function switchView(viewId) {
  state.view = viewId;
  state.calibratingPin = null;
  renderNav();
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
    QUEST_STATUS_OPTIONS,
    EQUIPMENT_CATS,
    MAP_IDS,
    loadCoreState,
    loadCurrentViewData,
    renderView,
    switchView,
    openItemDrawer,
    adjustStock,
    openAICopilot: (initialPrompt = "") =>
      openAICommandModal({ esc, toast, initialPrompt, onApplied: () => refreshAll(true) }),
  };
}

function renderView() {
  const root = document.getElementById("view-root");
  const ctx = buildViewContext();
  if (state.view === "briefing") return renderBriefingView(root, ctx);
  if (state.view === "stash") return renderStashView(root, ctx);
  if (state.view === "quests") return renderQuestsAndMapView(root, ctx);
  if (state.view === "growth") return renderGrowthView(root, ctx);
}

/* ==================== DRAWERS: Item Detail & Settings/Advanced ==================== */
async function adjustStock(itemId, place, delta, cur) {
  const next = Math.max(0, (Number.isFinite(cur) ? cur : 0) + delta);
  try {
    await api.updateStock(itemId, { [place]: next });
    await loadCoreState();
    await loadCurrentViewData();
    renderView();
    if (state.drawerMode === "item" && state.selectedItemId === itemId) {
      await openItemDrawer(itemId);
    }
  } catch (err) {
    toast(err.message, "err");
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
    const d = item.decision;
    const itTmpl = tmplStats?.item || { square_templates: 0, wide_templates: 0, tooltip_75: 0 };
    document.getElementById("drawer-title").textContent = item.ko;
    document.getElementById("drawer-body").innerHTML = `
      <div class="settings-section">
        <div class="chip-row" style="gap:6px; margin-bottom:8px; flex-wrap:wrap">
          <span class="badge ${badgeClass(d.kind)}">${esc(d.badge)}</span>
          <span class="badge badge-neutral">${esc(item.category || "-")}</span>
          <span class="badge badge-neutral mono">기준 ${esc(item.price_formatted)}</span>
          ${item.best_trader ? `<span class="badge badge-valuable mono">최고 ${esc(item.best_trader)} ${esc(item.best_trader_price_formatted)}</span>` : ""}
          ${item.value_per_slot ? `<span class="badge badge-neutral mono">칸당 ${esc(item.value_per_slot_formatted)}</span>` : ""}
          ${item.profession_note ? `<span class="badge badge-neutral" style="color:${item.profession_material ? "#2DD4BF" : "#67E8F9"}">${esc(item.profession_note)}</span>` : ""}
          ${item.cosmetic_note ? `<span class="badge badge-neutral" style="color:#C084FC">${esc(item.cosmetic_note)}</span>` : ""}
        </div>
        <div class="muted" style="font-size:12px; margin-bottom:6px">${esc(item.en)} · ${esc(item.id)}</div>
        <div style="white-space:pre-line; font-size:13px">${esc(d.card_detail)}</div>
      </div>

      <div class="settings-section">
        <h3>상인 실매입가 기록 (시세·칸당 가치 반영)</h3>
        ${
          (item.quotes || []).length
            ? `<div style="margin-bottom:8px">${item.quotes
                .map((q) => `<div class="row-between" style="font-size:12.5px; padding:3px 0"><span>${esc(q.trader)}</span><strong class="mono">${esc(q.price_formatted)}</strong></div>`)
                .join("")}</div>`
            : `<div class="muted" style="font-size:12px; margin-bottom:8px">기록된 상인 매입가가 없습니다.</div>`
        }
        <div style="display:grid; grid-template-columns:1fr 96px auto; gap:6px">
          <input id="dr-q-trader" class="text-input" placeholder="상인명 (예: 루이)" />
          <input id="dr-q-price" class="text-input mono" type="number" min="0" placeholder="동" />
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dr-quote">기록</button>
        </div>
      </div>

      <div class="settings-section">
        <h3>수동 재고 · 보호 설정</h3>
        <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:10px">
          <label class="field-label">창고 <input id="dr-stash" class="text-input mono" type="number" min="0" value="${item.stash_qty ?? ""}" placeholder="미등록" /></label>
          <label class="field-label">가방 <input id="dr-bag" class="text-input mono" type="number" min="0" value="${item.bag_qty ?? ""}" placeholder="미등록" /></label>
          <label class="field-label">개인 목표 <input id="dr-target" class="text-input mono" type="number" min="0" value="${item.personal_target ?? ""}" placeholder="자동" /></label>
        </div>
        <div style="display:flex; flex-direction:column; gap:6px; margin-bottom:10px">
          <label style="display:flex; align-items:center; gap:6px; cursor:pointer"><input id="dr-lock" type="checkbox" ${item.locked ? "checked" : ""} /> 개인 보호 (처분 금지)</label>
          <label style="display:flex; align-items:center; gap:6px; cursor:pointer"><input id="dr-recipe" type="checkbox" ${item.recipe_known ? "checked" : ""} /> 제작법 등록 완료</label>
        </div>
        <button type="button" class="btn btn-primary" id="btn-dr-save" style="width:100%">저장</button>
      </div>

      <div class="settings-section">
        <div class="row-between" style="margin-bottom:6px">
          <h3 style="margin:0; font-size:13px">인식 아이콘 교정 (1클릭 재학습)</h3>
          <span class="muted mono" style="font-size:11px">일반 ${itTmpl.square_templates} · 무기 ${itTmpl.wide_templates} · 75B ${itTmpl.tooltip_75}</span>
        </div>
        <div class="muted" style="font-size:11.5px; margin-bottom:8px">다른 아이템과 아이콘이 섞였을 때 기억을 초기화하거나 올바른 아이템 ID로 즉시 이전합니다.</div>
        <div style="display:flex; gap:6px; margin-bottom:8px">
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dr-forget" style="flex:1">이 아이템 아이콘 기억 지우기</button>
        </div>
        <div style="display:flex; gap:6px">
          <input id="dr-reassign-to" class="text-input mono" placeholder="이전할 대상 item_id (예: ID_...)" style="flex:1" />
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dr-reassign">오인식 이동</button>
        </div>
      </div>
    `;
    document.getElementById("btn-dr-quote")?.addEventListener("click", async () => {
      try {
        const trader = document.getElementById("dr-q-trader").value.trim();
        const priceRaw = document.getElementById("dr-q-price").value.trim();
        if (!trader || priceRaw === "") throw new Error("상인명과 금액(동)을 입력하세요.");
        await api.recordQuote({ item_id: item.id, trader, price: Number(priceRaw) });
        toast(`${trader} 매입가 ${Number(priceRaw).toLocaleString()}동을 기록했습니다.`);
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await openItemDrawer(item.id);
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("btn-dr-save").addEventListener("click", async () => {
      try {
        const parseOpt = (id) => {
          const v = document.getElementById(id).value.trim();
          return v === "" ? null : Number(v);
        };
        await api.updateStock(item.id, { stash: parseOpt("dr-stash"), bag: parseOpt("dr-bag") });
        await api.updatePref(item.id, {
          target: parseOpt("dr-target"),
          locked: document.getElementById("dr-lock").checked,
          recipe_known: document.getElementById("dr-recipe").checked,
        });
        toast("아이템 정보를 저장했습니다.");
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await openItemDrawer(item.id);
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("btn-dr-forget")?.addEventListener("click", async () => {
      try {
        const res = await api.forgetTemplates({ item_id: item.id });
        toast(`학습된 아이콘 ${res.total_removed}건을 초기화했습니다. 인게임에서 마우스를 올리면 새로 학습됩니다.`);
        await openItemDrawer(item.id);
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("btn-dr-reassign")?.addEventListener("click", async () => {
      try {
        const toId = document.getElementById("dr-reassign-to").value.trim();
        if (!toId) throw new Error("이전할 대상 item_id를 입력하세요.");
        const res = await api.reassignTemplates({ from_item_id: item.id, to_item_id: toId });
        toast(`${res.to_name_ko}(${toId})로 아이콘 ${res.total_moved}건을 이동했습니다.`);
        await openItemDrawer(item.id);
      } catch (err) {
        toast(err.message, "err");
      }
    });
  } catch (err) {
    document.getElementById("drawer-body").innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
  }
}

function triggerGameHub(forceManual = true) {
  return openGameHubModal({
    esc,
    toast,
    forceManual,
    onApplied: async () => {
      await refreshAll(true);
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
  });
}

function closeDrawer() {
  state.drawerMode = null;
  state.selectedItemId = null;
  document.getElementById("drawer-backdrop").classList.add("hidden");
  document.getElementById("item-drawer").classList.add("hidden");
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
      state.selectedBriefingMap = "";
      toast("캐릭터 프로필을 전환했습니다.");
      await refreshAll(true);
    } catch (err) {
      toast(err.message, "err");
    }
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
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (isAICommandModalOpen()) closeAICommandModal();
      else openAICommandModal({ esc, toast, onApplied: () => refreshAll(true) });
      return;
    }
    const tag = (document.activeElement?.tagName || "").toLowerCase();
    const typing = tag === "input" || tag === "textarea" || tag === "select";
    if (e.key === "Escape") {
      if (isAICommandModalOpen()) {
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
    } else if (["1", "2", "3", "4"].includes(e.key)) {
      const target = NAV_ITEMS[Number(e.key) - 1];
      if (target) switchView(target.id);
    }
  });

  renderHeader();
  await refreshAll(true);
  await triggerGameHub(false);
  if (new URLSearchParams(window.location.search).get("ai") === "1") {
    openAICommandModal({ esc, toast, onApplied: () => refreshAll(true) });
  }

  // Live cross-process SQLite sync every 3 seconds when tab is visible
  setInterval(async () => {
    if (document.hidden || state.stashSyncBusy || state.calibratingPin || state.drawerMode) return;
    const tag = (document.activeElement?.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") return;
    try {
      const h = await api.health();
      if (h.db_revision && h.db_revision !== state.lastDbRevision) {
        state.lastDbRevision = h.db_revision;
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
      }
    } catch {
      // Quietly retry next tick
    }
  }, 3000);
});
