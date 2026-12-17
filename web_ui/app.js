import { api } from "./api.js";
import { ICONS } from "./icons.js";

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

let searchTimer = null;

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

function renderNav() {
  const nav = document.getElementById("nav-list");
  const s = state.summary;
  const activeQ = s?.quests?.active_count || 0;
  const neededQ = (s?.items?.essential_count || 0) + (s?.items?.quest_uncertain_count || 0);
  const mapQ = state.briefing?.total_active_map_quests || 0;

  nav.innerHTML = NAV_ITEMS.map((item) => {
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
    const [res, cleanupData, triageData] = await Promise.all([
      api.items({
        q: state.itemQuery,
        category: state.itemCategory,
        only_needed: state.itemMacro === "NEEDED",
        limit: 400,
      }),
      api.stashCleanup(state.stashObservedUsed ? { observed_used: state.stashObservedUsed } : {}),
      api.triage().catch(() => null),
    ]);
    state.items = res.items || [];
    state.stashCleanup = cleanupData;
    state.triage = triageData;
  } else if (state.view === "quests") {
    const [qRes, mRes] = await Promise.all([
      api.quests({}),
      api.mapPins(state.selectedMapId),
    ]);
    state.quests = qRes.quests || [];
    state.mapData = mRes;
    if (state.selectedPinIdx >= (mRes.pins?.length || 0)) {
      state.selectedPinIdx = 0;
    }
  } else if (state.view === "growth") {
    state.growth = await api.growth();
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

function renderView() {
  const root = document.getElementById("view-root");
  if (state.view === "briefing") return renderBriefing(root);
  if (state.view === "stash") return renderStash(root);
  if (state.view === "quests") return renderQuestsAndMap(root);
  if (state.view === "growth") return renderGrowth(root);
}

/* ==================== TAB 1: 출격 브리핑 (Pre-Raid Tactical Home) ==================== */
function renderBriefing(root) {
  const b = state.briefing;
  const cl = state.stashCleanup;
  if (!b) return;

  const maps = b.maps || [];
  const curMap = maps.find((m) => m.map_id === state.selectedBriefingMap) || maps[0];

  const mapCards = maps
    .map((m) => {
      const isRec = m.map_id === b.recommended_map_id && m.active_quest_count > 0;
      const isSel = m.map_id === curMap?.map_id;
      return `
        <button type="button" class="map-select-card ${isSel ? "active" : ""}" data-bmap="${m.map_id}">
          <div class="row-between">
            <strong style="font-size:15px">${esc(m.name_ko)}</strong>
            ${isRec ? `<span class="badge badge-essential">추천 1순위</span>` : `<span class="muted mono">${esc(m.name_en)}</span>`}
          </div>
          <div class="chip-row" style="gap:6px; margin-top:2px">
            <span class="badge ${m.active_quest_count > 0 ? "badge-essential" : "badge-neutral"}">진행 퀘스트 ${m.active_quest_count}건</span>
            ${m.shortage_count > 0 ? `<span class="badge badge-quest">부족 품목 ${m.shortage_count}종</span>` : ""}
            ${m.keys.length > 0 ? `<span class="badge badge-valuable">열쇠 ${m.keys.length}종</span>` : ""}
          </div>
        </button>
      `;
    })
    .join("");

  const questListHtml = curMap?.quests?.length
    ? curMap.quests
        .map(
          (q) => `
          <div class="chain-step-row is-active" style="flex-direction:column; align-items:stretch; gap:6px; padding:12px">
            <div class="row-between">
              <div>
                <div style="font-weight:800; font-size:14.5px">${esc(q.title_ko)}</div>
                <div class="muted">${esc(q.giver)}${q.chain_label ? ` · ${esc(q.chain_label)}` : ""} · ${esc(q.landmark_ko)}</div>
              </div>
              <button type="button" class="btn btn-ghost btn-sm" data-goto-map="${curMap.map_id}" data-focus-quest="${esc(q.quest_id)}">지도 핀 보기</button>
            </div>
            <div class="muted" style="white-space:pre-line; font-size:12.5px; color:var(--text-1)">${esc(q.summary_ko)}</div>
            ${
              q.stock_lines?.length
                ? `<div class="chip-row" style="gap:6px; flex-wrap:wrap">${q.stock_lines
                    .map((line) => `<span class="badge badge-neutral">${esc(line)}</span>`)
                    .join("")}</div>`
                : ""
            }
          </div>
        `
        )
        .join("")
    : `<div class="empty-state" style="padding:26px">이 원정 맵에 활성화된 퀘스트가 없습니다.<br/>인게임 일지나 추적기에서 <kbd>F5</kbd>를 눌러 동기화하세요.</div>`;

  const keysHtml = curMap?.keys?.length
    ? curMap.keys
        .map(
          (k) => `
          <div class="key-row">
            <div>
              <div style="font-weight:700">${esc(k.name_ko)}</div>
              <div class="muted" style="font-size:12px">${esc(k.purpose)}</div>
            </div>
            <span class="badge ${k.ready ? "badge-essential" : "badge-quest"}">
              ${k.ready ? `준비됨 (창고 ${k.stash_qty ?? 0} · 가방 ${k.bag_qty ?? 0})` : "미보유 / 미등록"}
            </span>
          </div>
        `
        )
        .join("")
    : `<div class="muted" style="padding:8px 0">이 맵의 현재 진행 퀘스트에 필요한 전용 열쇠가 없습니다.</div>`;

  const itemsHtml = curMap?.items_to_loot?.length
    ? curMap.items_to_loot
        .map(
          (it) => `
          <div class="key-row" style="cursor:pointer" data-open-item="${esc(it.item_id)}">
            <div>
              <div style="font-weight:700">${esc(it.name_ko)}</div>
              <div class="muted mono" style="font-size:12px">창고 ${it.stash_qty ?? "?"} · 가방 ${it.bag_qty ?? "?"} / 필요 ${it.required_qty ?? "?"}</div>
            </div>
            <span class="badge ${badgeClass(it.kind)}">
              ${it.additional_needed != null && it.additional_needed > 0 ? `부족 +${it.additional_needed}` : esc(it.badge)}
            </span>
          </div>
        `
        )
        .join("")
    : `<div class="muted" style="padding:8px 0">이 맵에서 추가로 수집할 퀘스트 부족 품목이 없습니다.</div>`;

  const usedPct = cl ? Math.min(100, Math.round((cl.effective_used_slots / Math.max(1, cl.capacity)) * 100)) : 0;
  const stashCard = cl
    ? `
      <div class="panel" style="margin-top:14px">
        <div class="row-between">
          <div>
            <strong>창고 여유 칸 현황</strong>
            <div class="muted mono">${cl.effective_used_slots} / ${cl.capacity}칸 사용 · 여유 ${cl.current_free_slots}칸</div>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-go-stash">창고 정리 열기</button>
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
            <strong style="margin-left:8px; font-size:14.5px">처음 오셨나요? 30초 세팅 가이드</strong>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dismiss-onboarding">가이드 닫기</button>
        </div>
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(210px, 1fr)); gap:10px">
          <div class="chain-step-row" style="flex-direction:column; align-items:flex-start; gap:4px; padding:10px">
            <strong>1. 프로필 & 직업</strong>
            <div class="muted" style="font-size:12px">상단에서 캐릭터를 선택하거나, 게임 내 능력/직업 화면에서 <kbd>[</kbd> 키를 눌러 자동 스캔하세요.</div>
          </div>
          <div class="chain-step-row" style="flex-direction:column; align-items:flex-start; gap:4px; padding:10px">
            <strong>2. 아이템 DB (${totalItems > 0 ? `${totalItems}종 완료` : "미등록"})</strong>
            <div class="muted" style="font-size:12px">${totalItems > 0 ? "아이템 DB와 한글패치가 준비되었습니다." : "미니 바 [⚙ 고급]에서 어시스턴트 ZIP과 한글패치를 불러오세요."}</div>
          </div>
          <div class="chain-step-row" style="flex-direction:column; align-items:flex-start; gap:4px; padding:10px">
            <strong>3. 핵심 단축키 & 라디얼 휠</strong>
            <div class="muted" style="font-size:12px"><kbd>\\</kbd> (또는 마우스 측면) 라디얼 휠 · <kbd>F5</kbd> 퀘스트 · <kbd>F6</kbd> 오버레이 · <kbd>[</kbd> 성장 · <kbd>]</kbd> 지도</div>
          </div>
        </div>
      </div>
    `
    : "";

  root.innerHTML = `
    ${onboardingHtml}
    <div class="briefing-hero">
      <div>
        <div class="briefing-kicker">PRE-RAID TACTICAL BRIEFING</div>
        <h2>추천 원정: ${esc(b.recommended_map_name)}</h2>
        <div class="muted" style="color:var(--text-1)">${esc(b.recommended_reason)}</div>
      </div>
      <div class="chip-row" style="gap:8px; flex-shrink:0">
        <button type="button" class="btn btn-primary" id="btn-open-rec-map">지도 & 핀 열기</button>
      </div>
    </div>

    <div class="map-selector-row">${mapCards}</div>

    <div class="briefing-grid">
      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">${esc(curMap?.name_ko || "")} · 이번 판 목표 (${curMap?.active_quest_count || 0}건)</h2>
          <span class="muted">인게임 지도에서 <kbd>]</kbd> 로 바로 표시</span>
        </div>
        ${questListHtml}
      </div>

      <div>
        <div class="panel">
          <div class="panel-header">
            <h2 class="panel-title">챙겨야 할 열쇠</h2>
          </div>
          ${keysHtml}
          <div class="panel-header" style="margin-top:16px">
            <h2 class="panel-title">우선 파밍 품목</h2>
          </div>
          ${itemsHtml}
        </div>
        ${stashCard}
      </div>
    </div>
  `;

  root.querySelector("#btn-dismiss-onboarding")?.addEventListener("click", async () => {
    try {
      const res = await api.updateOverlaySettings({ onboarding_dismissed: true });
      state.overlaySettings = res.settings;
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelectorAll("[data-bmap]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedBriefingMap = btn.dataset.bmap;
      renderView();
    });
  });
  root.querySelector("#btn-open-rec-map")?.addEventListener("click", () => {
    state.selectedMapId = curMap?.map_id || b.recommended_map_id;
    switchView("quests");
  });
  root.querySelector("#btn-go-stash")?.addEventListener("click", () => {
    state.stashToolsOpen = true;
    switchView("stash");
  });
  root.querySelectorAll("[data-goto-map]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedMapId = btn.dataset.gotoMap;
      switchView("quests");
    });
  });
  root.querySelectorAll("[data-open-item]").forEach((el) => {
    el.addEventListener("click", () => openItemDrawer(el.dataset.openItem));
  });
}

/* ==================== TAB 2: 창고 & 루팅 (Unified Stash + Cleanup + Sync + Equipment) ==================== */
function renderStash(root) {
  const cl = state.stashCleanup;
  const sp = state.stashSyncPreview;

  // Apply macro filter client-side for instant zero-latency filtering
  let filtered = state.items;
  if (state.itemMacro === "FUTURE") {
    filtered = filtered.filter((it) => it.decision.future_quests?.length > 0 && !it.decision.has_active_quest);
  } else if (state.itemMacro === "VALUABLE") {
    filtered = filtered.filter((it) => it.decision.kind === "valuable");
  } else if (state.itemMacro === "EQUIP") {
    filtered = filtered.filter((it) => EQUIPMENT_CATS.has(it.category));
  }

  const macroChips = [
    ["ALL", "전체"],
    ["NEEDED", "Q! 퀘스트 필수"],
    ["FUTURE", "미래 퀘스트"],
    ["VALUABLE", "고가 품목"],
    ["EQUIP", "무기·방어구·제작법"],
  ];

  const clRows = cl?.recommended?.length
    ? cl.recommended
        .slice(0, 10)
        .map(
          (c) => `
          <tr data-open-item="${esc(c.item_id)}" style="cursor:pointer">
            <td><strong>${esc(c.name_ko)}</strong></td>
            <td class="mono">${c.dispose_qty}개</td>
            <td class="mono">${c.keep_qty}개</td>
            <td class="mono" style="color:var(--green); font-weight:700">+${c.slots_freed}칸</td>
            <td class="mono">${esc(c.est_value_formatted)}</td>
            <td class="muted">${esc(c.reason)}</td>
          </tr>
        `
        )
        .join("")
    : `<tr><td colspan="6" class="muted">${cl?.slots_to_free > 0 ? "안전하게 처분할 수 있는 초과 스택이 부족합니다." : "목표 여유 칸을 충족 중입니다."}</td></tr>`;

  const syncRows = sp?.candidates?.length
    ? sp.candidates
        .slice(0, 12)
        .map(
          (c) => `
          <tr>
            <td>${esc(c.name_ko)}</td>
            <td class="mono">${c.before_qty ?? "미등록"}</td>
            <td class="mono" style="color:var(--green); font-weight:700">${c.observed_qty}</td>
            <td class="mono">${c.stack_count}칸</td>
            <td><span class="badge ${c.changed ? "badge-essential" : "badge-neutral"}">${c.changed ? "갱신" : "동일"}</span></td>
          </tr>
        `
        )
        .join("")
    : "";

  const toolsPanel = state.stashToolsOpen
    ? `
      <div class="panel" style="margin-bottom:14px">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">실시간 창고·가방 스캔 & 안전 정리 계산기</h2>
            <div class="muted">${esc(sp?.note || cl?.note || "")}</div>
          </div>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-primary btn-sm" id="btn-sync-stash" ${state.stashSyncBusy ? "disabled" : ""}>창고 스캔</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-sync-bag" ${state.stashSyncBusy ? "disabled" : ""}>가방 스캔</button>
            <button type="button" class="btn btn-primary btn-sm" id="btn-sync-commit" ${sp?.can_commit ? "" : "disabled"}>반영</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-sync-undo">되돌리기</button>
          </div>
        </div>
        ${
          syncRows
            ? `<div class="table-wrap" style="margin-bottom:12px"><table class="data-table"><thead><tr><th>품목</th><th>기존</th><th>스캔</th><th>칸</th><th>상태</th></tr></thead><tbody>${syncRows}</tbody></table></div>`
            : ""
        }
        ${
          cl
            ? `
          <div class="toolbar" style="margin-bottom:10px; flex-wrap:wrap; gap:8px">
            <label class="muted">총 칸수 <input id="cl-cap" class="text-input mono" type="number" min="1" max="10000" style="width:78px; margin-left:4px" value="${cl.capacity}" /></label>
            <label class="muted">화면 사용 <input id="cl-obs" class="text-input mono" type="number" min="0" max="10000" style="width:78px; margin-left:4px" value="${esc(state.stashObservedUsed)}" placeholder="${cl.registered_used_slots}" /></label>
            <label class="muted">목표 여유 <input id="cl-tgt" class="text-input mono" type="number" min="0" max="10000" style="width:72px; margin-left:4px" value="${cl.target_free_slots}" /></label>
            <label style="display:flex; align-items:center; gap:5px; cursor:pointer"><input id="cl-prot-future" type="checkbox" ${cl.protect_future_quests ? "checked" : ""} /> 미래 퀘스트 보호</label>
            <label style="display:flex; align-items:center; gap:5px; cursor:pointer"><input id="cl-prot-high" type="checkbox" ${cl.protect_high_value ? "checked" : ""} /> 고가 보호</label>
            <button type="button" class="btn btn-primary btn-sm" id="btn-cl-apply">계산</button>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>안전 정리 추천</th><th>처분</th><th>남김</th><th>확보</th><th>기준가</th><th>사유</th></tr></thead>
              <tbody>${clRows}</tbody>
            </table>
          </div>`
            : ""
        }
      </div>
    `
    : "";

  const rowsHtml = filtered.length
    ? filtered
        .slice(0, 180)
        .map((it) => {
          const d = it.decision;
          const futureBadge =
            d.future_quests?.length && !d.has_active_quest
              ? `<span class="badge" style="background:rgba(251,191,36,0.16); color:#FBBF24">미래 ×${d.future_required_total ?? "?"}</span>`
              : "";
          const profBadge = it.profession_material
            ? `<span class="badge badge-neutral" style="border-color:rgba(249,115,22,0.45); color:#FDBA74">${esc(it.profession_note || "직업 재료")}</span>`
            : "";
          const priceMain = it.best_trader
            ? `<div><strong>${esc(it.best_trader_price_formatted)}</strong> <span class="muted" style="font-size:11px">(${esc(it.best_trader)})</span></div>`
            : `<div>${esc(it.price_formatted)}</div>`;
          const vpsSub = it.stack > 1 && it.value_per_slot
            ? `<div class="muted" style="font-size:11px">칸당 ${esc(it.value_per_slot_formatted)} (×${it.stack})</div>`
            : "";
          return `
            <tr>
              <td data-open-item="${esc(it.id)}" style="cursor:pointer">
                <div class="item-name-ko">${esc(it.ko)}</div>
                <div class="item-name-en">${esc(it.en)} · ${esc(it.category || "-")}</div>
              </td>
              <td>
                <div class="chip-row" style="gap:4px">
                  <span class="badge ${badgeClass(d.kind)}">${esc(d.badge)}</span>
                  ${futureBadge}
                  ${profBadge}
                </div>
              </td>
              <td>
                <div class="stepper">
                  <button type="button" data-step="${esc(it.id)}" data-place="stash" data-delta="-1" data-cur="${it.stash_qty ?? 0}">−</button>
                  <span class="mono">${it.stash_qty ?? "—"}</span>
                  <button type="button" data-step="${esc(it.id)}" data-place="stash" data-delta="1" data-cur="${it.stash_qty ?? 0}">+</button>
                </div>
              </td>
              <td>
                <div class="stepper">
                  <button type="button" data-step="${esc(it.id)}" data-place="bag" data-delta="-1" data-cur="${it.bag_qty ?? 0}">−</button>
                  <span class="mono">${it.bag_qty ?? "—"}</span>
                  <button type="button" data-step="${esc(it.id)}" data-place="bag" data-delta="1" data-cur="${it.bag_qty ?? 0}">+</button>
                </div>
              </td>
              <td class="mono">${priceMain}${vpsSub}</td>
            </tr>
          `;
        })
        .join("")
    : `<tr><td colspan="5" class="empty-state">조건에 맞는 아이템이 없습니다.</td></tr>`;

  const tr = state.triage;
  const triagePanel =
    tr && tr.bag_item_types > 0
      ? `
      <div class="panel" style="margin-bottom:14px; border-color: rgba(83, 242, 145, 0.28)">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">귀환 정산 (Post-Raid Triage · 가방 ${tr.bag_item_types}종 / ${tr.bag_total_units}개)</h2>
            <div class="muted">즉시 판매 가능 품목 예상 수익: <strong style="color:var(--blue)">${esc(tr.safe_sell_total_formatted)}</strong></div>
          </div>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-primary btn-sm" id="btn-triage-deposit-keep">보관품만 창고 반출</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-triage-deposit-all">가방 전체 반출</button>
          </div>
        </div>
        <div class="chip-row" style="gap:8px; flex-wrap:wrap; margin-bottom:8px">
          <span class="badge badge-essential">제출 가능 ${tr.counts?.turn_in_ready ?? 0}</span>
          <span class="badge badge-ready">창고 보관 ${tr.counts?.keep_store ?? 0}</span>
          <span class="badge badge-valuable">안전 판매 ${tr.counts?.safe_sell ?? 0} (${esc(tr.safe_sell_total_formatted)})</span>
          <span class="badge badge-quest">확인 필요 ${tr.counts?.verify_needed ?? 0}</span>
        </div>
        ${
          (tr.buckets?.turn_in_ready || []).length
            ? `<div class="muted" style="font-size:12px; color:var(--green)">✓ 제출 가능: ${(tr.buckets.turn_in_ready || [])
                .map((x) => `${esc(x.name_ko)} ×${x.bag_qty}`)
                .join(", ")}</div>`
            : ""
        }
        ${
          (tr.buckets?.safe_sell || []).length
            ? `<div class="muted" style="font-size:12px; margin-top:4px">₩ 안전 판매 상위: ${(tr.buckets.safe_sell || [])
                .slice(0, 6)
                .map((x) => `${esc(x.name_ko)} ×${x.bag_qty} (${esc(x.est_value_formatted)})`)
                .join(" · ")}</div>`
            : ""
        }
      </div>
    `
      : "";

  root.innerHTML = `
    ${triagePanel}
    <div class="toolbar" style="margin-bottom:12px; flex-wrap:wrap; gap:8px">
      <input id="item-search" class="text-input" style="min-width:220px; flex:1" type="search" placeholder="아이템 한글·영문 검색 (/)" value="${esc(state.itemQuery)}" />
      <select id="item-category" class="select-input" style="width:140px">
        <option value="">전체 분류</option>
        ${state.categories.map((c) => `<option value="${esc(c)}" ${state.itemCategory === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
      </select>
      <button type="button" class="btn ${state.stashToolsOpen ? "btn-primary" : "btn-ghost"} btn-sm" id="btn-toggle-stash-tools">
        ${state.stashToolsOpen ? "스캔·정리 도구 접기" : `창고 스캔 · 정리 (${cl ? `${cl.effective_used_slots}/${cl.capacity}칸` : "열기"})`}
      </button>
    </div>

    <div class="chip-row" style="margin-bottom:12px; gap:6px; flex-wrap:wrap">
      ${macroChips
        .map(
          ([k, lbl]) =>
            `<button type="button" class="chip ${state.itemMacro === k ? "active" : ""}" data-macro="${k}">${lbl}</button>`
        )
        .join("")}
      <span class="muted mono" style="margin-left:auto">${filtered.length}개 표시</span>
    </div>

    ${toolsPanel}

    <div class="panel">
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>아이템</th>
              <th>루팅 판단</th>
              <th>창고</th>
              <th>가방</th>
              <th>기준가</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </div>
  `;

  root.querySelector("#btn-triage-deposit-keep")?.addEventListener("click", async () => {
    try {
      const res = await api.depositTriage({ only_keep_buckets: true });
      toast(`보관품 ${res.moved_types}종 (${res.moved_units}개)을 창고로 반출했습니다.`);
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-triage-deposit-all")?.addEventListener("click", async () => {
    try {
      const res = await api.depositTriage({ only_keep_buckets: false });
      toast(`가방 전체 ${res.moved_types}종 (${res.moved_units}개)을 창고로 반출했습니다.`);
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-toggle-stash-tools")?.addEventListener("click", () => {
    state.stashToolsOpen = !state.stashToolsOpen;
    renderView();
  });
  root.querySelector("#item-search")?.addEventListener("input", (e) => {
    state.itemQuery = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => {
      await loadCurrentViewData();
      renderView();
      const el = document.getElementById("item-search");
      if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
    }, 180);
  });
  root.querySelector("#item-category")?.addEventListener("change", async (e) => {
    state.itemCategory = e.target.value;
    await loadCurrentViewData();
    renderView();
  });
  root.querySelectorAll("[data-macro]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.itemMacro = btn.dataset.macro;
      await loadCurrentViewData();
      renderView();
    });
  });

  // Stash cleanup & live stock sync bindings
  root.querySelector("#btn-cl-apply")?.addEventListener("click", async () => {
    try {
      const cap = Number(root.querySelector("#cl-cap")?.value || 114);
      const tgt = Number(root.querySelector("#cl-tgt")?.value || 10);
      const pf = Boolean(root.querySelector("#cl-prot-future")?.checked);
      const ph = Boolean(root.querySelector("#cl-prot-high")?.checked);
      state.stashObservedUsed = (root.querySelector("#cl-obs")?.value || "").trim();
      await api.saveStashConfig({ capacity: cap, target_free: tgt, protect_future_quests: pf, protect_high_value: ph });
      state.stashCleanup = await api.stashCleanup(state.stashObservedUsed ? { observed_used: state.stashObservedUsed } : {});
      toast("창고 정리 추천을 갱신했습니다.");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  const runSync = async (place) => {
    state.stashSyncBusy = true;
    renderView();
    try {
      const res = await api.stashSyncPreview({ place, reset: place === "bag" });
      if (res.preview) state.stashSyncPreview = res.preview;
      toast(res.message, res.ok ? "ok" : "err");
    } catch (err) {
      toast(err.message, "err");
    } finally {
      state.stashSyncBusy = false;
      renderView();
    }
  };
  root.querySelector("#btn-sync-stash")?.addEventListener("click", () => runSync("stash"));
  root.querySelector("#btn-sync-bag")?.addEventListener("click", () => runSync("bag"));
  root.querySelector("#btn-sync-commit")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncCommit();
      state.stashSyncPreview = null;
      toast(res.message);
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-sync-undo")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncUndo();
      toast(res.message);
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelectorAll("[data-open-item]").forEach((el) => {
    el.addEventListener("click", () => openItemDrawer(el.dataset.openItem));
  });
  root.querySelectorAll("[data-step]").forEach((btn) => {
    btn.addEventListener("click", () =>
      adjustStock(btn.dataset.step, btn.dataset.place, Number(btn.dataset.delta), Number(btn.dataset.cur))
    );
  });
}

/* ==================== TAB 3: 퀘스트 & 지도 (Story Chain Timeline + Interactive Pin Calibration) ==================== */
function renderQuestsAndMap(root) {
  const md = state.mapData;
  const pins = md?.pins || [];
  const selPin = pins[state.selectedPinIdx] || pins[0] || null;

  // Group story quests by chain_group for clean progression view
  const chainGroups = new Map();
  const otherQuests = [];
  for (const q of state.quests) {
    if (state.questFilter === "ACTIVE" && !["in_progress", "pinned"].includes(q.state)) continue;
    if (q.chain_group) {
      if (!chainGroups.has(q.chain_group)) {
        chainGroups.set(q.chain_group, { label: q.chain_group_label || q.giver, rows: [] });
      }
      chainGroups.get(q.chain_group).rows.push(q);
    } else if (state.questFilter !== "CHAIN") {
      otherQuests.push(q);
    }
  }

  const renderQuestRow = (q) => {
    const isAct = q.state === "in_progress" || q.state === "pinned";
    const isDone = q.state === "completed";
    const opts = QUEST_STATUS_OPTIONS.map(
      ([v, l]) => `<option value="${v}" ${q.state === v ? "selected" : ""}>${l}</option>`
    ).join("");
    const stepTag = q.chain_order ? `<span class="badge badge-neutral mono">#${q.chain_order}</span>` : "";
    const infTag = q.inferred_completed ? `<span class="badge badge-essential">선행 자동 완료</span>` : "";
    const titleDisp = q.title_ko_patch || q.key.split(" · ").slice(-1)[0];
    const compDisp = q.title_ko_companion && q.title_ko_companion !== titleDisp ? ` (${q.title_ko_companion})` : "";
    return `
      <div class="chain-step-row ${isAct ? "is-active" : isDone ? "is-done" : ""}">
        <div style="min-width:0; flex:1">
          <div class="chip-row" style="gap:6px; align-items:center">
            ${stepTag}
            <strong style="font-size:13px">${esc(titleDisp)}${esc(compDisp)}</strong>
            ${infTag}
          </div>
          ${
            q.requirements?.length
              ? `<div class="muted" style="font-size:11.5px; margin-top:2px">${q.requirements
                  .map((r) => `${esc(r.ko || r.item_id)} ×${r.required_qty ?? "?"}`)
                  .join(" · ")}</div>`
              : ""
          }
        </div>
        <select class="select-input" style="width:112px; padding:3px 6px; font-size:12px" data-quest-state="${esc(q.key)}">
          ${opts}
        </select>
      </div>
    `;
  };

  let leftHtml = "";
  for (const [, grp] of chainGroups) {
    grp.rows.sort((a, b) => (a.chain_order || 999) - (b.chain_order || 999));
    const visible = state.showPassedChain
      ? grp.rows
      : grp.rows.filter((r) => r.state !== "completed");
    const hiddenCount = grp.rows.length - visible.length;
    if (!visible.length && !state.showPassedChain) continue;
    leftHtml += `
      <div class="chain-group-box">
        <div class="row-between">
          <strong>${esc(grp.label)}</strong>
          ${hiddenCount > 0 ? `<span class="muted" style="font-size:11.5px">완료/선행 ${hiddenCount}개 숨김</span>` : ""}
        </div>
        ${visible.map(renderQuestRow).join("")}
      </div>
    `;
  }
  if (otherQuests.length) {
    leftHtml += `
      <div class="chain-group-box">
        <strong>반복 · 기타 퀘스트 (${otherQuests.length})</strong>
        ${otherQuests.slice(0, 40).map(renderQuestRow).join("")}
      </div>
    `;
  }
  if (!leftHtml) {
    leftHtml = `<div class="empty-state">표시할 퀘스트가 없습니다. 상단 <kbd>F5 퀘스트 동기화</kbd>를 눌러 주세요.</div>`;
  }

  const mapTabs = [
    ["jacques_bridge", "자크 다리"],
    ["sarlat_farm", "사를라 농장"],
    ["sombre_forest", "어두운 숲"],
  ];

  const pinDots = pins
    .map((p, idx) => {
      const cls = p.precision === "user_bookmark" ? "pin-user" : p.is_active ? "pin-active" : "pin-ref";
      const isSel = idx === state.selectedPinIdx;
      return `
        <button
          type="button"
          class="map-pin-dot ${cls} ${isSel ? "selected" : ""}"
          style="left:${(p.nx * 100).toFixed(2)}%; top:${(p.ny * 100).toFixed(2)}%"
          data-pin-idx="${idx}"
          title="${esc(p.title_ko)} — ${esc(p.landmark_ko)}"
        >${idx + 1}</button>
      `;
    })
    .join("");

  const calBanner = state.calibratingPin
    ? `
      <div class="panel" style="margin-bottom:10px; padding:10px 12px; border-color:var(--amber); background:rgba(245,158,11,0.12)">
        <div class="row-between">
          <span style="color:#FBBF24; font-weight:700">좌표 보정 모드: [${esc(state.calibratingPin.title_ko)}] — 아래 지도에서 정확한 위치를 클릭하세요!</span>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-cancel-cal">취소</button>
        </div>
      </div>
    `
    : "";

  const selPinCard = selPin
    ? `
      <div class="panel" style="margin-top:12px">
        <div class="row-between" style="margin-bottom:6px">
          <div>
            <strong>#${state.selectedPinIdx + 1} ${esc(selPin.title_ko)}</strong>
            <div class="muted" style="font-size:12px">${esc(selPin.giver)}${selPin.chain_label ? ` · ${esc(selPin.chain_label)}` : ""} · ${esc(selPin.landmark_ko)}</div>
          </div>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-primary btn-sm" id="btn-start-cal">핀 위치 보정</button>
            ${
              selPin.precision === "user_bookmark"
                ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-reset-cal">기본 좌표 복원</button>`
                : ""
            }
          </div>
        </div>
        <div style="font-size:12.5px; color:var(--text-1); white-space:pre-line">${esc(selPin.summary_ko)}</div>
        ${
          selPin.stock_lines?.length
            ? `<div class="chip-row" style="margin-top:8px; gap:6px; flex-wrap:wrap">${selPin.stock_lines
                .map((s) => `<span class="badge badge-neutral">${esc(s)}</span>`)
                .join("")}</div>`
            : ""
        }
        <div class="muted mono" style="margin-top:8px; font-size:11px">좌표 (${selPin.nx.toFixed(3)}, ${selPin.ny.toFixed(3)}) · ${esc(selPin.source_note)}</div>
      </div>
    `
    : `<div class="muted" style="margin-top:10px">이 지도에 표시할 핀이 없습니다.</div>`;

  root.innerHTML = `
    <div class="toolbar" style="margin-bottom:12px; gap:8px; flex-wrap:wrap">
      <div class="chip-row" style="gap:6px">
        <button type="button" class="chip ${state.questFilter === "CHAIN" ? "active" : ""}" data-qfilt="CHAIN">스토리 체인</button>
        <button type="button" class="chip ${state.questFilter === "ACTIVE" ? "active" : ""}" data-qfilt="ACTIVE">진행 중만</button>
        <button type="button" class="chip ${state.questFilter === "ALL" ? "active" : ""}" data-qfilt="ALL">전체 (일간/주간 포함)</button>
      </div>
      <label class="muted" style="display:flex; align-items:center; gap:6px; cursor:pointer; margin-left:auto">
        <input id="chk-show-passed" type="checkbox" ${state.showPassedChain ? "checked" : ""} /> 완료·선행 퀘스트 펼치기
      </label>
    </div>

    <div class="quest-map-split">
      <div>${leftHtml}</div>

      <div class="map-stage-panel">
        <div class="panel">
          <div class="row-between" style="margin-bottom:10px">
            <div class="chip-row" style="gap:6px">
              ${mapTabs
                .map(
                  ([mid, lbl]) =>
                    `<button type="button" class="chip ${state.selectedMapId === mid ? "active" : ""}" data-map-tab="${mid}">${lbl}</button>`
                )
                .join("")}
            </div>
            <span class="muted" style="font-size:11.5px">🟢 진행 · 🔵 참고 · 🟡 내 보정</span>
          </div>

          ${calBanner}

          <div class="map-canvas-wrap ${state.calibratingPin ? "calibrating" : ""}" id="map-canvas-wrap">
            ${
              md?.image_url
                ? `<img class="map-canvas-img" src="${esc(md.image_url)}" alt="${esc(md.name_ko)}" draggable="false" />`
                : `<div class="empty-state" style="padding:80px 20px">Import/지도 폴더에 지도 PNG를 두면 여기에 표시됩니다.</div>`
            }
            ${pinDots}
          </div>

          ${selPinCard}
        </div>
      </div>
    </div>
  `;

  root.querySelectorAll("[data-qfilt]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.questFilter = btn.dataset.qfilt;
      renderView();
    });
  });
  root.querySelector("#chk-show-passed")?.addEventListener("change", (e) => {
    state.showPassedChain = Boolean(e.target.checked);
    renderView();
  });
  root.querySelectorAll("[data-quest-state]").forEach((sel) => {
    sel.addEventListener("change", async () => {
      try {
        await api.updateQuestStatus(sel.dataset.questState, sel.value);
        toast("퀘스트 상태를 변경했습니다.");
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
  root.querySelectorAll("[data-map-tab]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.selectedMapId = btn.dataset.mapTab;
      state.selectedPinIdx = 0;
      state.calibratingPin = null;
      state.mapData = await api.mapPins(state.selectedMapId);
      renderView();
    });
  });
  root.querySelectorAll("[data-pin-idx]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (state.calibratingPin) return;
      state.selectedPinIdx = Number(btn.dataset.pinIdx);
      renderView();
    });
  });
  root.querySelector("#btn-start-cal")?.addEventListener("click", () => {
    if (!selPin) return;
    state.calibratingPin = {
      map_id: state.selectedMapId,
      quest_id: selPin.quest_id,
      title_ko: selPin.title_ko,
    };
    renderView();
  });
  root.querySelector("#btn-cancel-cal")?.addEventListener("click", () => {
    state.calibratingPin = null;
    renderView();
  });
  root.querySelector("#btn-reset-cal")?.addEventListener("click", async () => {
    if (!selPin) return;
    try {
      const res = await api.resetMapPinOverride({ map_id: state.selectedMapId, quest_id: selPin.quest_id });
      state.mapData = res.map;
      toast(res.message);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#map-canvas-wrap")?.addEventListener("click", async (e) => {
    if (!state.calibratingPin) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const nx = Math.max(0.01, Math.min(0.99, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(0.01, Math.min(0.99, (e.clientY - rect.top) / rect.height));
    const target = state.calibratingPin;
    state.calibratingPin = null;
    try {
      const res = await api.saveMapPinOverride({
        map_id: target.map_id,
        quest_id: target.quest_id,
        nx: Number(nx.toFixed(4)),
        ny: Number(ny.toFixed(4)),
        label: target.title_ko,
      });
      state.mapData = res.map;
      toast(res.message);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
}

/* ==================== TAB 4: 캐릭터 & 성장 ==================== */
function renderGrowth(root) {
  const g = state.growth;
  if (!g) return;

  const buildCards = (g.builds || [])
    .map(
      (b) => `
      <button type="button" class="map-select-card ${b.is_active ? "active" : ""}" data-build-id="${esc(b.build_id)}">
        <div class="row-between">
          <strong style="color:${esc(b.color_hex)}">${esc(b.name)}</strong>
          ${b.is_active ? `<span class="badge badge-essential">선택 중</span>` : ""}
        </div>
        <div class="muted" style="font-size:12px">${esc(b.description || "")}</div>
      </button>
    `
    )
    .join("");

  const stepRows = (g.steps || [])
    .map(
      (st) => `
      <div class="chain-step-row ${st.priority_rank === 1 ? "is-active" : st.completed ? "is-done" : ""}">
        <div style="flex:1">
          <div class="chip-row" style="gap:6px">
            <span class="badge badge-neutral mono">#${st.step_order}</span>
            <strong>${esc(st.name_ko)}</strong>
            <span class="muted" style="font-size:12px">(${esc(st.branch_label)} · T${st.tier})</span>
            <span class="badge ${st.completed ? "badge-essential" : st.prereq_met ? "badge-valuable" : "badge-neutral"}">${esc(st.action_label)}</span>
          </div>
          <div class="muted" style="font-size:12px; margin-top:3px">${esc(st.reason)}</div>
        </div>
        <div class="stepper">
          <button type="button" data-skill="${esc(st.skill_id)}" data-rank="${Math.max(0, st.current_rank - 1)}">−</button>
          <span class="mono">${st.current_rank}/${st.target_rank}</span>
          <button type="button" data-skill="${esc(st.skill_id)}" data-rank="${Math.min(st.max_rank, st.current_rank + 1)}">+</button>
        </div>
      </div>
    `
    )
    .join("");

  const mp = g.mastery_plan;
  const circled = ["①", "②", "③", "④", "⑤"];
  const branchRankCards = (mp?.branches || [])
    .filter((br) => !br.excluded_combat)
    .map((br) => {
      const sym = circled[(br.rank || 1) - 1] || `#${br.rank}`;
      const subRows = (br.skills || [])
        .map(
          (sk) => `
          <div class="row-between" style="padding:4px 0; border-bottom:1px solid rgba(255,255,255,0.05); font-size:12.5px">
            <div>
              <span class="mono" style="color:${sk.completed ? "var(--text-2)" : mp.color_hex}; font-weight:700">${sk.completed ? "✔" : `${sk.sub_rank}.`}</span>
              <span style="margin-left:5px; ${sk.completed ? "text-decoration:line-through; color:var(--text-2)" : "font-weight:600"}">${esc(sk.name_ko)}</span>
              <span class="muted mono" style="margin-left:4px">${sk.current_rank}→${sk.target_rank}</span>
            </div>
            <span class="badge ${sk.status_label === "즉시 투자" ? "badge-essential" : sk.status_label === "다음 포인트" ? "badge-valuable" : "badge-neutral"}" style="font-size:10.5px">${esc(sk.status_label)}</span>
          </div>
        `
        )
        .join("");
      return `
        <div class="panel" style="padding:12px; border-color:${br.rank === 1 ? mp.color_hex : "var(--border-0)"}">
          <div class="row-between" style="margin-bottom:8px">
            <strong style="font-size:14px; color:${br.rank === 1 ? mp.color_hex : "var(--text-0)"}">${sym} ${esc(br.name_ko)} (${esc(br.name_en)})</strong>
            <span class="muted mono" style="font-size:11.5px">투자 ${br.invested_points}pt</span>
          </div>
          ${subRows || `<div class="muted">스킬 없음</div>`}
        </div>
      `;
    })
    .join("");

  const PROF_KO = {
    scavenger: "수집가 (채집 · 금속/직물)",
    naturalist: "박물학자 (채집 · 식물/약초)",
    conservator: "보존가 (채집 · 부품/기술)",
    outfitter: "복식 제작자 (제작 · 가방/방어구)",
    physician: "의사 (제작 · 의약품/앰풀)",
    cook: "요리사 (제작 · 음식/버프)",
    artificer: "장인 (제작 · 도구/장갑판)",
    metallurgist: "야금술사 (제작 · 금속 가공)",
    gunsmith: "총기 장인 (제작 · 탄약/총기)",
  };
  const profList = g.professions || [];
  const p1 = profList[0] || { name: g.profile?.primary_profession || "", level: g.profile?.primary_prof_level || 1 };
  const p2 = profList[1] || { name: g.profile?.secondary_profession || "", level: g.profile?.secondary_prof_level || 1 };
  const profOptionsHtml = (selectedKey) =>
    `<option value="">(미선택)</option>` +
    Object.entries(PROF_KO)
      .map(([k, v]) => `<option value="${k}" ${(selectedKey || "").toLowerCase() === k ? "selected" : ""}>${esc(v)}</option>`)
      .join("");

  const profListHtml = profList.length
    ? profList
        .map(
          (p, idx) => `
          <div class="key-row">
            <div>
              <span class="badge badge-neutral" style="margin-right:6px">슬롯 ${idx + 1}</span>
              <strong>${esc(PROF_KO[p.name.toLowerCase()] || p.name_ko || p.name)}</strong>
              <div class="muted" style="font-size:12px">${esc(p.tier_label)}${p.material_hint ? ` · 재료: ${esc(p.material_hint)}` : ""}</div>
            </div>
            <span class="badge badge-valuable mono">Lv.${p.level}</span>
          </div>
        `
        )
        .join("")
    : `<div class="muted" style="padding:6px 0">등록된 직업이 없습니다. 인게임 직업 탭에서 <kbd>[</kbd> 키로 2직업을 자동 스캔하거나 아래에서 직접 선택해 저장하세요.</div>`;

  // XP & Prestige Card
  const xp = g.xp_snapshot || {};
  const xpPct = Number.isFinite(xp.xp_pct) ? Math.max(0, Math.min(100, xp.xp_pct)) : null;
  const xpBarText =
    xp.current_xp != null && xp.next_xp != null
      ? `${xp.current_xp.toLocaleString()} / ${xp.next_xp.toLocaleString()}${xpPct != null ? ` (${xpPct.toFixed(1)}%)` : ""}`
      : xpPct != null
      ? `${xpPct.toFixed(1)}%`
      : "미동기화 (인게임 경험치 탭에서 [ 키 누르기)";
  const nextMs = xp.next_milestone
    ? `다음 해금: Lv.${xp.next_milestone.level} (+${xp.next_milestone.remaining}Lv) — ${xp.next_milestone.desc}`
    : "Lv.100 최대 레벨 달성 — 프레스티지 가능";

  // Character-specific Ability & Profession Priority Card
  const ag = g.ability_guide || {};
  const abUnlockPills = (ag.unlocks || [])
    .map(
      (u) => `
      <div class="key-row" style="padding:6px 0">
        <div>
          <span class="badge ${u.unlocked ? "badge-essential" : "badge-neutral"} mono">Lv.${u.level} ${esc(u.slot)}</span>
          <span style="margin-left:6px; font-size:12.5px">${esc(u.desc)}</span>
        </div>
        <span class="muted mono" style="font-size:11.5px">${u.unlocked ? "✔ 해금" : `-${u.remaining_levels}Lv`}</span>
      </div>
    `
    )
    .join("");
  const recPairRows = (ag.recommended_prof_pairs || [])
    .map(
      (rp, idx) => `
      <div class="key-row" style="padding:5px 0">
        <div style="font-size:12.5px">
          <span class="badge ${rp.matches_current ? "badge-essential" : "badge-valuable"}">${idx + 1}순위</span>
          <strong style="margin-left:6px">${esc(rp.gather_ko)} + ${esc(rp.craft_ko)}</strong>
          <span class="muted" style="margin-left:6px">${esc(rp.reason)}</span>
        </div>
        ${rp.matches_current ? `<span class="badge badge-essential">현재 조합 일치</span>` : ""}
      </div>
    `
    )
    .join("");
  const eqTipsHtml = (ag.equipped_profession_tips || [])
    .map(
      (t) => `
      <div class="muted" style="font-size:12px; margin-top:4px">
        • <strong style="color:var(--text-0)">${esc(t.name_ko)} (Lv.${t.level})</strong>: ${esc(t.priority_tip)}
      </div>
    `
    )
    .join("");

  root.innerHTML = `
    <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(340px, 1fr)); gap:12px; margin-bottom:14px">
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">경험치 · 프레스티지 현황</h2>
            <div class="muted" style="font-size:12px">${esc(nextMs)}</div>
          </div>
          <span class="badge badge-valuable mono">Lv.${xp.level ?? g.profile?.character_level ?? 1} · P${xp.prestige_level ?? 0}</span>
        </div>
        <div style="margin:8px 0">
          <div class="row-between" style="font-size:12px; margin-bottom:4px">
            <span class="muted">현재 경험치</span>
            <span class="mono">${esc(xpBarText)}</span>
          </div>
          <div style="height:8px; border-radius:999px; background:rgba(255,255,255,0.08); overflow:hidden">
            <div style="height:100%; width:${xpPct != null ? xpPct : 0}%; background:var(--accent-0); transition:width 0.25s"></div>
          </div>
        </div>
        <div class="toolbar" style="margin-top:8px; gap:6px; flex-wrap:wrap">
          <label class="muted" style="font-size:12px">레벨 <input id="xp-lvl-in" class="text-input mono" type="number" min="1" max="100" value="${xp.level ?? g.profile?.character_level ?? 1}" style="width:68px; margin-left:4px" /></label>
          <label class="muted" style="font-size:12px">프레스티지 <input id="xp-prest-in" class="text-input mono" type="number" min="0" max="99" value="${xp.prestige_level ?? 0}" style="width:60px; margin-left:4px" /></label>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-save-xp">저장</button>
          <span class="muted" style="font-size:11px; margin-left:auto">인게임 <kbd>[</kbd> 키로 능력·숙련·경험치·직업 통합 동기화</span>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${esc(ag.character_name_ko || "캐릭터")} · 능력 선행 & 추천 조합</h2>
            <div class="muted" style="font-size:12px">${esc(ag.role_summary || "능력은 Lv.3/6/9 자동 해금(포인트 배분 없음)")}</div>
          </div>
          ${ag.recommended_build_id ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-apply-rec-build">추천 빌드(${esc(ag.recommended_build_name)}) 적용</button>` : ""}
        </div>
        ${abUnlockPills}
        ${recPairRows ? `<div style="margin-top:8px; padding-top:8px; border-top:1px solid rgba(255,255,255,0.07)"><div class="muted" style="font-size:11.5px; margin-bottom:4px">캐릭터 추천 2직업 조합 (채집 1 + 제작 1)</div>${recPairRows}</div>` : ""}
        ${eqTipsHtml ? `<div style="margin-top:6px">${eqTipsHtml}</div>` : ""}
        ${ag.prestige_cross_passive ? `<div class="muted" style="font-size:11.5px; margin-top:8px; padding-top:6px; border-top:1px solid rgba(255,255,255,0.07)"><strong>Lv.100 프레스티지 교차 추천:</strong> 패시브 ${esc(ag.prestige_cross_passive)} · 전술 ${esc(ag.prestige_cross_tactical || "")}</div>` : ""}
      </div>
    </div>

    <div class="map-selector-row">${buildCards}</div>

    <div class="panel" style="margin-bottom:14px">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">숙련(해골) 카테고리 순위 & 하위 스킬 투자 순서</h2>
          <div class="muted" style="font-size:12px">${esc(mp?.point_status_label || "")} · ${esc(mp?.profession_synergy_note || "")}${mp?.off_build_note ? ` · ${esc(mp.off_build_note)}` : ""}</div>
        </div>
        <span class="badge badge-valuable">인게임 <kbd>[</kbd> 키로 해골·세부 화면 위에 바로 표시</span>
      </div>
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(250px, 1fr)); gap:10px; margin-top:8px">
        ${branchRankCards}
      </div>
      <div class="muted" style="font-size:11.5px; margin-top:8px">※ 근접 전투·총기술 계열은 비전투 원칙에 따라 추천 순위에서 제외됩니다. 이미 잘못 찍은 스킬이 있어도 남은 스킬 기준으로 자동 재계산합니다.</div>
    </div>

    <div class="panel" style="margin-bottom:14px">
      <div class="panel-header">
        <h2 class="panel-title">내 직업 (2슬롯 · 채집 + 제작) & 재료 연동</h2>
        <span class="muted" style="font-size:12px">인게임 직업 탭 <kbd>[</kbd> 자동 스캔 · 설정에서 제작 재료 자동 보호 가능</span>
      </div>
      ${profListHtml}
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(260px, 1fr)); gap:8px; margin-top:10px">
        <div class="toolbar" style="gap:6px">
          <span class="badge badge-neutral">직업 1</span>
          <select id="prof-slot1-name" class="select-input" style="flex:1">${profOptionsHtml(p1.name)}</select>
          <input id="prof-slot1-lvl" class="text-input mono" type="number" min="1" max="300" value="${p1.level || 1}" style="width:74px" placeholder="Lv" />
        </div>
        <div class="toolbar" style="gap:6px">
          <span class="badge badge-neutral">직업 2</span>
          <select id="prof-slot2-name" class="select-input" style="flex:1">${profOptionsHtml(p2.name)}</select>
          <input id="prof-slot2-lvl" class="text-input mono" type="number" min="1" max="300" value="${p2.level || 1}" style="width:74px" placeholder="Lv" />
        </div>
      </div>
      <div class="toolbar" style="margin-top:8px; gap:8px">
        <button type="button" class="btn btn-primary btn-sm" id="btn-save-prof">2직업 동시 저장</button>
        <span class="muted" style="font-size:11.5px">채집 1개(수집가/박물학자/보존가) + 제작 1개 조합 권장</span>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <h2 class="panel-title">활성 빌드 세부 단계 · ${esc(g.profile?.display_tag || "")}</h2>
        <span class="badge badge-valuable">잔여 포인트 ${g.profile?.mastery_points ?? 0}</span>
      </div>
      ${stepRows || `<div class="empty-state">등록된 빌드 단계가 없습니다.</div>`}
    </div>
  `;

  root.querySelector("#btn-save-xp")?.addEventListener("click", async () => {
    try {
      const level = Number(document.getElementById("xp-lvl-in").value || 1);
      const prestige_level = Number(document.getElementById("xp-prest-in").value || 0);
      const res = await api.saveXp({ level, prestige_level });
      state.growth = res.growth;
      await loadCoreState();
      toast(`레벨 Lv.${level} · 프레스티지 ${prestige_level} 저장 완료`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelector("#btn-apply-rec-build")?.addEventListener("click", async () => {
    if (!ag.recommended_build_id) return;
    try {
      state.growth = await api.setActiveBuild(ag.recommended_build_id);
      toast(`${ag.character_name_ko} 추천 빌드(${ag.recommended_build_name})를 적용했습니다.`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelector("#btn-save-prof")?.addEventListener("click", async () => {
    try {
      const n1 = document.getElementById("prof-slot1-name").value;
      const l1 = Number(document.getElementById("prof-slot1-lvl").value || 1);
      const n2 = document.getElementById("prof-slot2-name").value;
      const l2 = Number(document.getElementById("prof-slot2-lvl").value || 1);
      const professions = [];
      if (n1) professions.push({ name: n1, level: l1 });
      if (n2 && n2 !== n1) professions.push({ name: n2, level: l2 });
      const res = await api.saveProfession({ professions });
      state.growth = res.growth;
      toast(`직업 ${professions.length}개 저장 완료 · 재료 추천과 숙련 시너지에 즉시 반영됩니다.`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelectorAll("[data-build-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        state.growth = await api.setActiveBuild(btn.dataset.buildId);
        toast("활성 빌드를 전환했습니다.");
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
  root.querySelectorAll("[data-skill]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        state.growth = await api.setSkillRank(btn.dataset.skill, Number(btn.dataset.rank));
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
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
          ${item.profession_material ? `<span class="badge badge-neutral" style="color:#FDBA74">${esc(item.profession_note)}</span>` : ""}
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

async function openSettingsDrawer() {
  state.drawerMode = "settings";
  document.getElementById("drawer-backdrop").classList.remove("hidden");
  document.getElementById("item-drawer").classList.remove("hidden");
  document.getElementById("drawer-kicker").textContent = "SETTINGS · ADVANCED";
  document.getElementById("drawer-title").textContent = "설정 · 고급";
  document.getElementById("drawer-body").innerHTML = `<div class="empty-state">설정을 불러오는 중...</div>`;

  try {
    const [ov, samp, preflight, games, transHist] = await Promise.all([
      api.overlaySettings(),
      api.samples().catch(() => null),
      api.preflight().catch(() => null),
      api.games().catch(() => null),
      api.translationHistory().catch(() => null),
    ]);
    state.overlaySettings = ov;
    state.samples = samp;
    state.preflight = preflight;
    state.gamePacks = games;
    state.translationHistory = transHist;

    const sampleCount = samp?.total ?? 0;
    const pfRows = (preflight?.checks || [])
      .map((c) => {
        const cls = c.status === "ok" ? "badge-essential" : c.status === "warn" ? "badge-valuable" : "badge-quest";
        const lbl = c.status === "ok" ? "정상" : c.status === "warn" ? "참고" : "오류";
        return `
          <div style="display:flex; flex-direction:column; gap:2px; padding:6px 8px; border:1px solid var(--border); border-radius:8px">
            <div class="row-between">
              <strong style="font-size:12px">${esc(c.label)}</strong>
              <span class="badge ${cls}">${lbl}</span>
            </div>
            <div class="muted" style="font-size:11.5px">${esc(c.detail)}</div>
            ${c.action_hint ? `<div style="font-size:11px; color:var(--accent)">→ ${esc(c.action_hint)}</div>` : ""}
          </div>
        `;
      })
      .join("");
    const launcherCfg = games?.launcher_config || { active_game_id: games?.active_game_id || "hunger", start_minimized_to_tray: false };
    const packRows = (games?.packs || [])
      .map((p) => {
        const isNextDefault = launcherCfg.active_game_id === p.game_id;
        const actionBtn = p.is_template
          ? `<span class="badge badge-neutral">템플릿</span>`
          : isNextDefault
            ? `<span class="badge badge-essential">${p.is_active ? "현재 활성" : "다음 실행 적용"}</span>`
            : `<button type="button" class="btn btn-ghost btn-sm" data-select-game="${esc(p.game_id)}">기본 팩 지정</button>`;
        return `<div class="row-between muted mono" style="font-size:11.5px; padding:4px 0">
          <span>${esc(p.display_name)} (${esc(p.game_id)})</span>
          <span>${actionBtn}</span>
        </div>`;
      })
      .join("");

    const tBatches = transHist?.batches || [];
    const transRows = tBatches.length
      ? tBatches
          .map((b) => {
            const previews = (b.sample_changes || [])
              .slice(0, 4)
              .map((s) => `${esc(s.old)} → <strong style="color:var(--text-0)">${esc(s.new)}</strong>`)
              .join(" · ");
            const actBtn = b.is_latest
              ? `<button type="button" class="btn btn-ghost btn-sm" data-trans-rollback="undo_latest">이 패치 취소</button>`
              : `<button type="button" class="btn btn-ghost btn-sm" data-trans-rollback="restore_to" data-trans-sha="${esc(b.sha)}">이 시점으로 복원</button>`;
            return `
              <div style="display:flex; flex-direction:column; gap:4px; padding:8px; border:1px solid var(--border); border-radius:8px">
                <div class="row-between">
                  <span class="mono" style="font-size:11.5px">
                    <strong>#${esc(b.short_sha)}</strong> · ${b.changed_count}종 변경
                    ${b.is_current ? '<span class="badge badge-essential" style="margin-left:4px">현재</span>' : ""}
                  </span>
                  ${actBtn}
                </div>
                <div class="muted" style="font-size:11px">${esc(b.imported_at || "-")}</div>
                ${previews ? `<div class="muted" style="font-size:11px">${previews}</div>` : ""}
              </div>
            `;
          })
          .join("")
      : `<div class="muted" style="font-size:11.5px">기록된 한글패치 변경 이력이 없습니다 (원본 카탈로그 명칭 사용 중).</div>`;
    document.getElementById("drawer-body").innerHTML = `
      <div class="settings-section">
        <h3>인게임 오버레이 설정 (실시간 적용)</h3>
        <label class="field-label" style="display:block; margin-bottom:10px">
          고가 기준 (파란 테두리 · 동/개)
          <input id="set-high-price" class="text-input mono" type="number" min="1" value="${ov.high_price}" style="margin-top:4px; width:100%" />
        </label>

        <div style="margin-bottom:12px">
          <div class="row-between">
            <span class="field-label">미래 퀘스트 테두리 불투명도</span>
            <span class="mono" id="set-alpha-val" style="color:#FBBF24; font-weight:700">${ov.future_alpha_pct}%</span>
          </div>
          <div class="range-row" style="margin-top:4px">
            <input id="set-alpha" type="range" min="10" max="100" step="5" value="${ov.future_alpha_pct}" />
          </div>
        </div>

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:10px">
          <input id="set-compact" type="checkbox" ${ov.hover_compact ? "checked" : ""} />
          <span><strong>0.8초 컴팩트 Verdict 호버 카드</strong> (핵심 결론 우선)</span>
        </label>

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:12px">
          <input id="set-prot-prof" type="checkbox" ${ov.protect_prof_mats ? "checked" : ""} />
          <span><strong>내 직업 제작 재료 자동 보호</strong> (창고 정리·처분 후보 제외)</span>
        </label>

        <label class="field-label" style="display:block; margin-bottom:12px">
          6방향 라디얼 휠 트리거 키 (클릭 없이 누르고 방향→떼기 · 마우스 측면 버튼 지원)
          <select id="set-radial-key" class="select-input" style="margin-top:4px; width:100%">
            ${(ov.radial_key_options || [
              { key: "backslash", label: "\\ (백슬래시 · 기본)" },
              { key: "mouse_back", label: "마우스 뒤로가기 (MB4 · 추천)" },
              { key: "mouse_forward", label: "마우스 앞으로가기 (MB5)" },
              { key: "grave", label: "~ / ` (물결 키)" },
              { key: "f4", label: "F4" },
              { key: "f3", label: "F3" },
              { key: "alt_q", label: "Alt + Q (게임 Alt 회피 주의)" },
              { key: "alt_e", label: "Alt + E (게임 Alt 회피 주의)" },
              { key: "off", label: "사용 안 함 (OFF)" },
            ])
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${ov.radial_key === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
          <div class="muted" style="font-size:11px; margin-top:4px">※ 게임 기본 키(F9 퀘스트 추적기 · F10 HUD 전환)와 충돌하지 않도록 퀘스트 동기화는 F5로 배치되었습니다. 마우스 측면 버튼은 HUNGER 창이 활성일 때만 동작합니다.</div>
        </label>

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:8px">
          <input id="set-hotkey-hud" type="checkbox" ${ov.hotkey_hud_enabled !== false ? "checked" : ""} />
          <span><strong>우측 하단 단축키 안내 HUD</strong> (반투명 · 클릭 통과 · 게임 활성 시 표시)</span>
        </label>

        <div style="margin-bottom:12px">
          <div class="row-between">
            <span class="field-label">단축키 안내 HUD 불투명도</span>
            <span class="mono" id="set-hud-alpha-val" style="color:#53F291; font-weight:700">${ov.hotkey_hud_alpha_pct ?? 58}%</span>
          </div>
          <div class="range-row" style="margin-top:4px">
            <input id="set-hud-alpha" type="range" min="20" max="95" step="5" value="${ov.hotkey_hud_alpha_pct ?? 58}" />
          </div>
        </div>

        <label class="field-label" style="display:block; margin-bottom:12px">
          인식 엔진
          <select id="set-engine" class="select-input" style="margin-top:4px; width:100%">
            <option value="opencv_v2" ${ov.vision_engine === "opencv_v2" ? "selected" : ""}>OpenCV 하이브리드 (권장)</option>
            <option value="legacy" ${ov.vision_engine === "legacy" ? "selected" : ""}>기본 엔진 (표준 라이브러리)</option>
          </select>
        </label>

        <button type="button" class="btn btn-primary" id="btn-save-overlay-set" style="width:100%">오버레이 설정 적용</button>
      </div>

      <div class="settings-section">
        <h3>새 캐릭터 프로필 추가</h3>
        <div style="display:flex; flex-direction:column; gap:8px">
          <input id="np-name" class="text-input" placeholder="프로필 별명 (예: 부캐 에바)" />
          <div style="display:grid; grid-template-columns:1fr 90px; gap:8px">
            <select id="np-char" class="select-input">
              <option value="gabriel">가브리엘</option>
              <option value="eva">에바</option>
              <option value="hugo">휴고</option>
              <option value="marie">마리</option>
              <option value="otto">오토</option>
              <option value="serine">세린</option>
            </select>
            <input id="np-lvl" class="text-input mono" type="number" min="1" max="100" value="1" />
          </div>
          <button type="button" class="btn btn-ghost" id="btn-create-prof">프로필 생성</button>
        </div>
      </div>

      <div class="settings-section">
        <h3>환경 자가진단 (Preflight) · 다중 게임 팩 · 트레이 런처</h3>
        <div style="display:flex; flex-direction:column; gap:6px; margin-bottom:10px">${pfRows || '<div class="muted">진단 정보 없음</div>'}</div>
        <div style="display:flex; flex-direction:column; gap:4px; margin-bottom:10px">${packRows}</div>
        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; font-size:12px">
          <input id="set-min-tray" type="checkbox" ${launcherCfg.start_minimized_to_tray ? "checked" : ""} />
          <span><strong>PlayAssistant.exe 실행 시 시스템 트레이로 조용히 시작</strong> (미니 바·브라우저 자동 팝업 생략)</span>
        </label>
      </div>

      <div class="settings-section">
        <div class="row-between" style="margin-bottom:6px">
          <h3 style="margin:0">한글패치 번역 이력 & 1클릭 롤백</h3>
          ${
            transHist?.can_reset_to_base
              ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-trans-reset-base">원본 기본명 초기화</button>`
              : ""
          }
        </div>
        <div class="muted" style="font-size:11.5px; margin-bottom:8px">
          활성 아이템 ${transHist?.total_active_items ?? 0}종 중 <strong>${transHist?.customized_count ?? 0}종</strong> 번역 패치 반영됨 (개인 재고·퀘스트 진행도는 롤백 시 100% 보존)
        </div>
        <div style="display:flex; flex-direction:column; gap:6px">${transRows}</div>
      </div>

      <details class="settings-section">
        <summary style="cursor:pointer; font-weight:700; color:var(--text-1)">고급 · 개발자 도구 (표본 수집 ${sampleCount}장 · 시스템)</summary>
        <div style="margin-top:10px; display:flex; flex-direction:column; gap:8px">
          <div class="muted mono" style="font-size:11.5px">
            버전: v${esc(state.health?.version || "-")} · OpenCV: ${state.health?.has_opencv ? "ON" : "OFF"} · DB: ${esc(state.health?.db_revision || "-")}
          </div>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-ghost btn-sm" id="btn-samp-hk-on">F3 표본 수집 켜기</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-samp-hk-off">끄기</button>
          </div>
          <div class="muted" style="font-size:11.5px">한글패치·ZIP 가져오기 및 진단 창은 미니 컨트롤 바의 [⚙ 고급] 버튼에서 열 수 있습니다.</div>
        </div>
      </details>
    `;

    const rng = document.getElementById("set-alpha");
    rng.addEventListener("input", () => {
      document.getElementById("set-alpha-val").textContent = `${rng.value}%`;
    });
    const hudRng = document.getElementById("set-hud-alpha");
    hudRng.addEventListener("input", () => {
      document.getElementById("set-hud-alpha-val").textContent = `${hudRng.value}%`;
    });

    document.getElementById("btn-save-overlay-set").addEventListener("click", async () => {
      try {
        const res = await api.updateOverlaySettings({
          high_price: Number(document.getElementById("set-high-price").value),
          future_alpha_pct: Number(rng.value),
          hover_compact: document.getElementById("set-compact").checked,
          protect_prof_mats: document.getElementById("set-prot-prof").checked,
          radial_key: document.getElementById("set-radial-key").value,
          hotkey_hud_enabled: document.getElementById("set-hotkey-hud").checked,
          hotkey_hud_alpha_pct: Number(hudRng.value),
          vision_engine: document.getElementById("set-engine").value,
        });
        state.overlaySettings = res.settings;
        toast("오버레이 설정을 저장했습니다 (수 초 내 게임 오버레이에 자동 반영).");
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("btn-create-prof").addEventListener("click", async () => {
      try {
        await api.createProfile({
          profile_name: document.getElementById("np-name").value.trim(),
          character_key: document.getElementById("np-char").value,
          character_level: Number(document.getElementById("np-lvl").value || 1),
        });
        toast("새 프로필을 생성했습니다.");
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        closeDrawer();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("set-min-tray")?.addEventListener("change", async (e) => {
      try {
        await api.selectGamePack({ start_minimized_to_tray: e.target.checked });
        toast(
          e.target.checked
            ? "다음 실행부터 Windows 시스템 트레이로 조용히 시작합니다."
            : "다음 실행부터 미니 컨트롤 바와 대시보드를 함께 표시합니다."
        );
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.querySelectorAll("[data-select-game]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const gid = btn.getAttribute("data-select-game");
        try {
          const res = await api.selectGamePack({ game_id: gid });
          toast(
            res.requires_restart
              ? `기본 게임 팩을 '${gid}'로 저장했습니다 (앱 재실행 시 적용).`
              : `'${gid}' 게임 팩이 기본값으로 설정되었습니다.`
          );
          await openSettingsDrawer();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    document.querySelectorAll("[data-trans-rollback]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const mode = btn.getAttribute("data-trans-rollback");
        const sha = btn.getAttribute("data-trans-sha") || "";
        try {
          const res = await api.rollbackTranslations({ mode, target_sha: sha });
          toast(`한글패치 번역을 복원했습니다 (${res.reverted_items}종 명칭 되돌림).`);
          await loadCoreState();
          await loadCurrentViewData();
          renderView();
          await openSettingsDrawer();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    document.getElementById("btn-trans-reset-base")?.addEventListener("click", async () => {
      try {
        const res = await api.rollbackTranslations({ mode: "reset_base" });
        toast(`원본 카탈로그 명칭으로 초기화했습니다 (${res.reverted_items}종 복원).`);
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await openSettingsDrawer();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("btn-samp-hk-on")?.addEventListener("click", async () => {
      try {
        await api.setSampleHotkey({ enabled: true, hotkey: "F3", tag: "auto" });
        toast("F3 표본 수집을 켰습니다 (게임 F10 HUD 전환 무충돌).");
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("btn-samp-hk-off")?.addEventListener("click", async () => {
      try {
        await api.setSampleHotkey({ enabled: false, hotkey: "F3", tag: "auto" });
        toast("F3 표본 수집을 껐습니다.");
      } catch (err) {
        toast(err.message, "err");
      }
    });
  } catch (err) {
    document.getElementById("drawer-body").innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
  }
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

  document.getElementById("btn-open-settings").addEventListener("click", openSettingsDrawer);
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
    const tag = (document.activeElement?.tagName || "").toLowerCase();
    const typing = tag === "input" || tag === "textarea" || tag === "select";
    if (e.key === "Escape") {
      if (state.calibratingPin) {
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
