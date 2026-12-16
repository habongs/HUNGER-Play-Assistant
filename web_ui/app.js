import { api } from "/api.js";
import { ICONS } from "/icons.js";

const VIEWS = [
  { id: "dashboard", label: "대시보드", subtitle: "현재 캐릭터 기준 Q! 우선 파밍 현황 요약", icon: ICONS.dashboard },
  { id: "stash", label: "창고 · 루팅", subtitle: "창고·가방 보유량 기반 먹기/패스 자동 판정", icon: ICONS.stash },
  { id: "quests", label: "퀘스트 플래너", subtitle: "진행 중 퀘스트 · 참고 후보 · 완료 상태 관리", icon: ICONS.quests },
  { id: "equipment", label: "무기 · 방어구 DB", subtitle: "무기·방어구·가방·제작법 보유 및 등록 체크리스트", icon: ICONS.equipment },
  { id: "growth", label: "성장 가이드", subtitle: "비전투 숙련 빌드 및 선행 조건 확인", icon: ICONS.growth },
  { id: "samples", label: "표본 수집 (F10·F12)", subtitle: "방식 A(F10 원키 캡처) · 방식 B(스팀 F12/폴더 감시) 실게임 튜닝 표본 관리", icon: ICONS.samples },
  { id: "settings", label: "프로필 · 시스템", subtitle: "다중 캐릭터 프로필 · GameSpec · Icon-First 엔진 상태", icon: ICONS.settings },
];

const QUEST_STATUS_OPTIONS = [
  ["in_progress", "진행 중"],
  ["pinned", "추적기 고정"],
  ["ready_to_turn_in", "제출 대기"],
  ["completed", "완료"],
  ["reference_candidate", "참고 후보"],
  ["excluded", "제외"],
];

const state = {
  view: "dashboard",
  health: null,
  summary: null,
  profiles: [],
  activeProfileId: null,
  categories: [],
  // Stash filters & cleanup planner
  stashQ: "",
  stashCategory: "",
  stashTier: "",
  stashOnlyNeeded: false,
  stashItems: [],
  stashCleanup: null,
  stashSyncPreview: null,
  stashObservedUsed: "",
  // Quest filters
  questStatus: "in_progress",
  questCadence: "",
  quests: [],
  // Equipment filters
  equipQ: "",
  equipCategory: "",
  equipRarity: "",
  equipOnlyOwned: false,
  equipItems: [],
  // Growth
  growth: null,
  // Samples (Mode A & Mode B)
  samplesData: null,
  samplesPollTimer: null,
  // Drawer & live cross-process sync
  drawerItem: null,
  dbRevision: null,
  dbSyncTimer: null,
};

function stopSamplesPolling() {
  if (state.samplesPollTimer) {
    clearInterval(state.samplesPollTimer);
    state.samplesPollTimer = null;
  }
}

function samplesFingerprint(d) {
  if (!d) return "";
  const a = d.mode_a_hotkey || {};
  const b = d.mode_b_watch || {};
  return `${d.total ?? 0}|${a.running ? 1 : 0}:${a.captured_total ?? 0}:${a.ignored_non_game ?? 0}:${a.last_error || ""}|${b.running ? 1 : 0}:${b.imported_total ?? 0}:${b.last_error || ""}`;
}

function syncSamplesPolling() {
  const active =
    state.view === "samples" &&
    Boolean(state.samplesData?.mode_a_hotkey?.running || state.samplesData?.mode_b_watch?.running);
  if (!active) {
    stopSamplesPolling();
    return;
  }
  if (state.samplesPollTimer) return;
  state.samplesPollTimer = setInterval(async () => {
    if (state.view !== "samples") {
      stopSamplesPolling();
      return;
    }
    try {
      const prevFp = samplesFingerprint(state.samplesData);
      const next = await api.samples();
      const nextFp = samplesFingerprint(next);
      state.samplesData = next;
      if (nextFp !== prevFp) {
        renderView();
      }
      if (!next?.mode_a_hotkey?.running && !next?.mode_b_watch?.running) {
        stopSamplesPolling();
      }
    } catch {
      // Transient polling errors stay silent; manual refresh still works.
    }
  }, 2000);
}

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function toast(msg, kind = "ok") {
  const stack = document.getElementById("toast-stack");
  const el = document.createElement("div");
  el.className = `toast toast-${kind}`;
  el.textContent = msg;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 2600);
}

function rarityClass(rarity) {
  const r = String(rarity || "").toLowerCase();
  if (r.includes("legend")) return "rarity-legendary";
  if (r.includes("epic")) return "rarity-epic";
  if (r.includes("rare")) return "rarity-rare";
  if (r.includes("uncommon")) return "rarity-uncommon";
  return "rarity-common";
}

function rarityAccent(rarity) {
  const r = String(rarity || "").toLowerCase();
  if (r.includes("legend")) return "#f59e0b";
  if (r.includes("epic")) return "#a855f7";
  if (r.includes("rare")) return "#38bdf8";
  if (r.includes("uncommon")) return "#4ade80";
  return "rgba(148,163,184,0.35)";
}

function badgeHtml(decision) {
  const kind = decision?.kind || "neutral";
  return `<span class="badge badge-${esc(kind)}">${esc(decision?.badge || "일반")}</span>`;
}

function renderNav() {
  const nav = document.getElementById("nav-list");
  const qCount = state.summary?.decision_counts?.essential || 0;
  nav.innerHTML = VIEWS.map((v) => {
    const badge = v.id === "stash" && qCount > 0 ? `<span class="nav-badge">${qCount}</span>` : "";
    return `
      <button type="button" class="nav-item ${state.view === v.id ? "active" : ""}" data-view="${v.id}">
        ${v.icon}
        <span>${esc(v.label)}</span>
        ${badge}
      </button>
    `;
  }).join("");
  nav.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
}

function renderProfilesDropdown() {
  const sel = document.getElementById("profile-select");
  sel.innerHTML = state.profiles
    .map(
      (p) =>
        `<option value="${p.profile_id}" ${p.profile_id === state.activeProfileId ? "selected" : ""}>${esc(
          p.display_tag
        )}</option>`
    )
    .join("");
}

function updateHeader() {
  const meta = VIEWS.find((v) => v.id === state.view) || VIEWS[0];
  document.getElementById("page-title").textContent = meta.label;
  document.getElementById("page-subtitle").textContent = meta.subtitle;
  if (state.health?.game) {
    const g = state.health.game;
    document.getElementById("brand-title").textContent = g.display_name;
    document.getElementById("brand-mark").textContent = (g.display_name || "A").slice(0, 1).toUpperCase();
    document.title = `${g.display_name} · Local Companion`;
    const pill = document.getElementById("engine-status-pill");
    const cvText = state.health.runtime.opencv_available ? "OpenCV 활성" : "경량 stdlib";
    pill.innerHTML = `<span class="dot dot-ok"></span><span>${esc(cvText)} · Icon-First ${
      g.icon_first_enabled ? "ON" : "OFF"
    }</span>`;
  }
}

async function loadCoreState() {
  const [health, profResp, summary, catResp] = await Promise.all([
    api.health(),
    api.profiles(),
    api.summary(),
    api.categories(),
  ]);
  state.health = health;
  state.dbRevision = health?.runtime?.db_revision || state.dbRevision;
  state.profiles = profResp.profiles;
  state.activeProfileId = profResp.active_profile_id;
  state.summary = summary;
  state.categories = catResp.categories;
  updateHeader();
  renderProfilesDropdown();
  renderNav();
}

async function loadCurrentViewData() {
  if (state.view === "dashboard") {
    state.summary = await api.summary();
    renderNav();
  } else if (state.view === "stash") {
    const [resp, cleanup] = await Promise.all([
      api.items({
        q: state.stashQ,
        category: state.stashCategory,
        tier: state.stashTier,
        only_needed: state.stashOnlyNeeded,
        limit: 200,
      }),
      api.stashCleanup({
        observed_used: state.stashObservedUsed !== "" ? state.stashObservedUsed : undefined,
      }),
    ]);
    state.stashItems = resp.items;
    state.stashCleanup = cleanup;
  } else if (state.view === "quests") {
    const resp = await api.quests({
      status: state.questStatus === "ALL" ? "" : state.questStatus,
      cadence: state.questCadence,
    });
    state.quests = resp.quests;
  } else if (state.view === "equipment") {
    const resp = await api.equipment({
      q: state.equipQ,
      category: state.equipCategory,
      rarity: state.equipRarity,
      only_owned_or_known: state.equipOnlyOwned,
      limit: 250,
    });
    state.equipItems = resp.items;
  } else if (state.view === "growth") {
    state.growth = await api.growth();
  } else if (state.view === "samples") {
    state.samplesData = await api.samples();
  }
}

async function switchView(viewId) {
  state.view = viewId;
  updateHeader();
  renderNav();
  try {
    await loadCurrentViewData();
    renderView();
  } catch (err) {
    toast(err.message, "err");
  }
}

async function adjustStock(itemId, place, delta, currentVal) {
  const base = currentVal === null || currentVal === undefined ? 0 : Number(currentVal);
  const next = Math.max(0, base + delta);
  try {
    await api.updateStock(itemId, { [place]: next });
    toast(`${place === "stash" ? "창고" : "가방"} 수량 → ${next}개 저장`);
    await Promise.all([loadCurrentViewData(), api.summary().then((s) => (state.summary = s))]);
    renderNav();
    renderView();
    if (state.drawerItem && state.drawerItem.id === itemId) {
      await openItemDrawer(itemId);
    }
  } catch (err) {
    toast(err.message, "err");
  }
}

async function togglePrefFlag(itemId, field, nextVal) {
  try {
    await api.updatePref(itemId, { [field]: nextVal });
    toast(field === "locked" ? (nextVal ? "개인 보호 설정됨" : "보호 해제됨") : nextVal ? "제작법 등록 완료" : "제작법 미등록");
    await loadCurrentViewData();
    renderView();
    if (state.drawerItem && state.drawerItem.id === itemId) {
      await openItemDrawer(itemId);
    }
  } catch (err) {
    toast(err.message, "err");
  }
}

function renderDashboard(root) {
  const s = state.summary;
  if (!s) {
    root.innerHTML = `<div class="empty-state">요약 정보를 불러올 수 없습니다.</div>`;
    return;
  }
  const dc = s.decision_counts || {};
  const mustList = s.must_loot_top || [];
  const mustRows = mustList.length
    ? mustList
        .map(
          (item) => `
          <tr>
            <td class="item-name-cell" data-open-item="${esc(item.id)}">
              <div class="item-name-ko">${esc(item.ko)}</div>
              <div class="item-name-en">${esc(item.en)}</div>
            </td>
            <td><span class="badge badge-essential">${esc(item.badge)}</span></td>
            <td class="mono">${item.stash_qty ?? "미등록"} / 필요 ${item.required_total ?? "?"}</td>
            <td class="muted">${esc((item.quest_names || []).join(", "))}</td>
            <td>
              <button type="button" class="btn btn-sm" data-quick-add="${esc(item.id)}" data-cur="${item.stash_qty ?? 0}">
                +1 창고
              </button>
            </td>
          </tr>
        `
        )
        .join("")
    : `<tr><td colspan="5" class="empty-state">현재 진행 중인 퀘스트에서 부족한 품목이 없습니다. [퀘스트 플래너]에서 수락한 퀘스트를 '진행 중'으로 설정해 보세요.</td></tr>`;

  root.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card" style="--kpi-color: var(--green)">
        <div class="kpi-label">Q! 필수 획득 / 보호</div>
        <div class="kpi-value" style="color: var(--green)">${dc.essential ?? 0}</div>
        <div class="kpi-meta">시세보다 최우선 루팅 대상</div>
      </div>
      <div class="kpi-card" style="--kpi-color: var(--red)">
        <div class="kpi-label">Q? 수량 · 충돌 확인 필요</div>
        <div class="kpi-value" style="color: var(--red)">${dc.quest ?? 0}</div>
        <div class="kpi-meta">과잉 판매/폐기 주의 품목</div>
      </div>
      <div class="kpi-card" style="--kpi-color: var(--accent)">
        <div class="kpi-label">진행 중 · 미래 퀘스트</div>
        <div class="kpi-value">${s.quests?.active ?? 0}</div>
        <div class="kpi-meta">완료 ${s.quests?.completed ?? 0} / 전체 ${s.quests?.total ?? 0} · 미래 연관 ${s.future_quest_items_count ?? 0}종</div>
      </div>
      <div class="kpi-card" style="--kpi-color: var(--purple)">
        <div class="kpi-label">창고 칸수 · OpenCV 학습</div>
        <div class="kpi-value">${s.stash_overview?.registered_used_slots ?? 0}/${s.stash_overview?.capacity ?? 114}</div>
        <div class="kpi-meta">여유 ${s.stash_overview?.current_free_slots ?? 0}칸 (목표 ${s.stash_overview?.target_free_slots ?? 15}칸) · 학습 ${s.learned_icons_v2 ?? 0}종</div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <h2 class="panel-title">지금 꼭 챙겨야 할 Q! 부족 퀘스트 아이템</h2>
        <button type="button" class="btn btn-sm" id="dash-goto-stash">창고 전체 보기 →</button>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>아이템</th>
              <th>판정</th>
              <th>창고 / 필요</th>
              <th>연관 퀘스트</th>
              <th>빠른 반영</th>
            </tr>
          </thead>
          <tbody>${mustRows}</tbody>
        </table>
      </div>
    </div>
  `;

  root.querySelector("#dash-goto-stash")?.addEventListener("click", () => {
    state.stashOnlyNeeded = true;
    switchView("stash");
  });

  root.querySelectorAll("[data-open-item]").forEach((el) => {
    el.addEventListener("click", () => openItemDrawer(el.dataset.openItem));
  });
  root.querySelectorAll("[data-quick-add]").forEach((btn) => {
    btn.addEventListener("click", () => adjustStock(btn.dataset.quickAdd, "stash", 1, Number(btn.dataset.cur)));
  });
}

function renderStash(root) {
  const catOptions = [
    `<option value="">전체 분류</option>`,
    ...state.categories.map(
      (c) => `<option value="${esc(c.name)}" ${state.stashCategory === c.name ? "selected" : ""}>${esc(c.name)} (${c.count})</option>`
    ),
  ].join("");

  const cl = state.stashCleanup;
  const clRowsData = cl ? (cl.recommended?.length ? cl.recommended : cl.all_candidates || []) : [];
  const clRows = clRowsData.length
    ? clRowsData
        .slice(0, 20)
        .map(
          (c) => `
          <tr>
            <td class="item-name-cell" data-open-item="${esc(c.item_id)}">
              <div class="item-name-ko">${esc(c.name_ko)}</div>
              <div class="item-name-en">${esc(c.category)} · 보유 ${c.stash_qty}개 (${c.occupied_slots}칸)</div>
            </td>
            <td class="mono" style="color:var(--red); font-weight:700">−${c.remove_qty}개</td>
            <td class="mono">${c.keep_after_qty}개 유지</td>
            <td class="mono" style="color:var(--green); font-weight:700">+${c.freed_slots}칸</td>
            <td class="mono">${esc(c.est_value_formatted)}</td>
            <td class="muted">${esc(c.reason)}${c.caution ? ` · [${esc(c.caution)}]` : ""}</td>
          </tr>
        `
        )
        .join("")
    : `<tr><td colspan="6" class="empty-state">${esc(cl?.note || "창고 수량을 등록하면 정리 추천 목록이 계산됩니다.")}</td></tr>`;

  const cleanupPanel = cl
    ? `
      <div class="panel" style="margin-bottom:14px">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">창고 여유 칸 · 정리/처분 추천 계산기</h2>
            <div class="muted">${esc(cl.note)}</div>
          </div>
          <span class="badge ${cl.slots_to_free > 0 ? "badge-quest" : "badge-essential"}">
            ${cl.effective_used_slots}/${cl.capacity}칸 · 여유 ${cl.current_free_slots}칸${cl.slots_to_free > 0 ? ` · ${cl.slots_to_free}칸 정리 필요` : " · 여유 충족"}
          </span>
        </div>
        <div class="toolbar" style="margin-bottom:10px; flex-wrap:wrap; gap:8px">
          <label class="muted">총 칸수 <input id="cl-cap" class="text-input mono" type="number" min="1" max="10000" style="width:82px; margin-left:4px" value="${cl.capacity}" /></label>
          <label class="muted">화면 사용(선택) <input id="cl-obs" class="text-input mono" type="number" min="0" max="10000" style="width:82px; margin-left:4px" value="${esc(state.stashObservedUsed)}" placeholder="${cl.registered_used_slots}" /></label>
          <label class="muted">목표 여유 <input id="cl-tgt" class="text-input mono" type="number" min="0" max="10000" style="width:76px; margin-left:4px" value="${cl.target_free_slots}" /></label>
          <label style="display:flex; align-items:center; gap:6px; cursor:pointer">
            <input id="cl-prot-future" type="checkbox" ${cl.protect_future_quests ? "checked" : ""} /> 미래 퀘스트 보호
          </label>
          <label style="display:flex; align-items:center; gap:6px; cursor:pointer">
            <input id="cl-prot-high" type="checkbox" ${cl.protect_high_value ? "checked" : ""} /> 고가 보호
          </label>
          <button type="button" class="btn btn-primary btn-sm" id="btn-cl-apply">계산 · 저장</button>
          <span class="muted mono" style="margin-left:auto">
            보호 ${cl.protected_slot_count}칸 (진행 퀘스트 ${cl.active_quest_slots}칸 · 미래 ${cl.future_quest_slots}칸) · 추천 회수 ${esc(cl.total_est_value_formatted)}
          </span>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>${cl.recommended?.length ? "추천 정리 품목" : "안전 정리 후보 (여유 충족)"}</th>
                <th>처분 수량</th>
                <th>남길 수량</th>
                <th>확보 칸</th>
                <th>예상 기준가</th>
                <th>사유 · 주의</th>
              </tr>
            </thead>
            <tbody>${clRows}</tbody>
          </table>
        </div>
      </div>
    `
    : "";

  const sp = state.stashSyncPreview;
  const syncRows = sp?.candidates?.length
    ? sp.candidates
        .slice(0, 15)
        .map(
          (c) => `
          <tr>
            <td>${esc(c.name_ko)}</td>
            <td class="mono">${c.before_qty ?? "미등록"}</td>
            <td class="mono" style="color:var(--accent); font-weight:700">${c.observed_qty}</td>
            <td class="mono">${c.stack_count}칸</td>
            <td class="mono">${Number(c.min_score).toFixed(2)}</td>
            <td><span class="badge ${c.changed ? "badge-essential" : "badge-neutral"}">${c.changed ? "변경 예정" : "동일"}</span></td>
          </tr>
        `
        )
        .join("")
    : "";
  const syncPanel = `
      <div class="panel" style="margin-bottom:14px">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">실시간 창고 · 가방 고신뢰 재고 동기화 (v0.8.0)</h2>
            <div class="muted">${esc(sp?.note || "HUNGER 창고/가방을 연 상태에서 스캔하면 스크롤 중복을 제거해 고신뢰 수량만 합산합니다. 가림·미인식 항목은 기존 재고를 유지합니다.")}</div>
          </div>
          <div style="display:flex; gap:6px; flex-wrap:wrap">
            <button type="button" class="btn btn-sm" id="btn-sync-stash">창고 페이지 추가</button>
            <button type="button" class="btn btn-sm" id="btn-sync-bag">가방 1회 스캔</button>
            <button type="button" class="btn btn-primary btn-sm" id="btn-sync-commit" ${sp?.can_commit ? "" : "disabled"}>고신뢰 반영</button>
            <button type="button" class="btn btn-sm" id="btn-sync-undo">최근 되돌리기</button>
          </div>
        </div>
        ${
          syncRows
            ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>품목</th><th>기존</th><th>관측 합계</th><th>스택</th><th>최소신뢰</th><th>상태</th></tr></thead><tbody>${syncRows}</tbody></table></div>`
            : ""
        }
      </div>
    `;

  const rows = state.stashItems.length
    ? state.stashItems
        .map(
          (item) => {
            const fqCount = item.decision?.future_quests?.length || 0;
            const fqTag = fqCount
              ? ` <span class="badge" style="background:rgba(251,191,36,0.16); color:#FBBF24; border:1px solid rgba(251,191,36,0.45)" title="미수락 미래 메인 퀘스트">미래 ${
                  item.decision.future_required_total !== null && !item.decision.future_qty_uncertain
                    ? `×${item.decision.future_required_total}`
                    : "확인"
                }</span>`
              : "";
            return `
          <tr>
            <td class="item-name-cell" data-open-item="${esc(item.id)}">
              <div class="item-name-ko">${esc(item.ko)} ${item.locked ? "🔒" : ""}</div>
              <div class="item-name-en">${esc(item.en)} · ${esc(item.category)}</div>
            </td>
            <td>${badgeHtml(item.decision)}${fqTag}</td>
            <td class="mono">
              <div class="stepper">
                <button type="button" class="step-btn" data-step="${esc(item.id)}" data-place="stash" data-delta="-1" data-cur="${item.stash_qty ?? 0}">−</button>
                <span class="step-val">${item.stash_qty ?? "·"}</span>
                <button type="button" class="step-btn" data-step="${esc(item.id)}" data-place="stash" data-delta="1" data-cur="${item.stash_qty ?? 0}">+</button>
              </div>
            </td>
            <td class="mono">
              <div class="stepper">
                <button type="button" class="step-btn" data-step="${esc(item.id)}" data-place="bag" data-delta="-1" data-cur="${item.bag_qty ?? 0}">−</button>
                <span class="step-val">${item.bag_qty ?? "·"}</span>
                <button type="button" class="step-btn" data-step="${esc(item.id)}" data-place="bag" data-delta="1" data-cur="${item.bag_qty ?? 0}">+</button>
              </div>
            </td>
            <td class="mono">${esc(item.price_formatted)}</td>
            <td class="mono muted">${esc(item.value_per_slot_formatted)} (${esc(item.tier || "-")})</td>
            <td class="muted">${esc(item.decision.advice_detail || item.decision.advice_label)}</td>
          </tr>
        `;
          }
        )
        .join("")
    : `<tr><td colspan="7" class="empty-state">조건에 맞는 아이템이 없습니다. (빈 DB라면 기존 앱의 데이터 관리에서 아이템 DB를 먼저 가져오세요.)</td></tr>`;

  root.innerHTML = `
    ${syncPanel}
    ${cleanupPanel}
    <div class="toolbar">
      <div class="search-wrap">
        <input id="stash-search" class="text-input" type="search" placeholder="아이템 검색 (한글 / 영문 / ID) — 단축키 /" value="${esc(state.stashQ)}" />
      </div>
      <select id="stash-cat" class="select-input" style="width: 170px">${catOptions}</select>
      <select id="stash-tier" class="select-input" style="width: 110px">
        <option value="">전체 티어</option>
        ${["S", "A", "B", "C", "D"]
          .map((t) => `<option value="${t}" ${state.stashTier === t ? "selected" : ""}>티어 ${t}</option>`)
          .join("")}
      </select>
      <button type="button" class="chip ${state.stashOnlyNeeded ? "active" : ""}" id="stash-only-needed">
        Q! / Q? 우선 품목만
      </button>
    </div>

    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>아이템</th>
            <th>루팅 판정</th>
            <th>창고 수량</th>
            <th>가방 수량</th>
            <th>개당 기준가</th>
            <th>칸성비 (티어)</th>
            <th>판단 근거</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  `;

  let timer = null;
  root.querySelector("#stash-search")?.addEventListener("input", (e) => {
    state.stashQ = e.target.value;
    clearTimeout(timer);
    timer = setTimeout(async () => {
      await loadCurrentViewData();
      renderView();
      const input = document.getElementById("stash-search");
      if (input) {
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
      }
    }, 160);
  });

  root.querySelector("#stash-cat")?.addEventListener("change", async (e) => {
    state.stashCategory = e.target.value;
    await loadCurrentViewData();
    renderView();
  });
  root.querySelector("#stash-tier")?.addEventListener("change", async (e) => {
    state.stashTier = e.target.value;
    await loadCurrentViewData();
    renderView();
  });
  root.querySelector("#stash-only-needed")?.addEventListener("click", async () => {
    state.stashOnlyNeeded = !state.stashOnlyNeeded;
    await loadCurrentViewData();
    renderView();
  });
  root.querySelector("#btn-sync-stash")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncPreview({ place: "stash", reset: false });
      state.stashSyncPreview = res.preview || state.stashSyncPreview;
      toast(res.message, res.ok ? "ok" : "err");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-sync-bag")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncPreview({ place: "bag", reset: true });
      state.stashSyncPreview = res.preview || null;
      toast(res.message, res.ok ? "ok" : "err");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-sync-commit")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncCommit();
      state.stashSyncPreview = null;
      toast(res.message);
      state.summary = await api.summary();
      renderNav();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-sync-undo")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncUndo();
      state.stashSyncPreview = null;
      toast(res.message);
      state.summary = await api.summary();
      renderNav();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-cl-apply")?.addEventListener("click", async () => {
    try {
      const cap = Number(root.querySelector("#cl-cap")?.value || 114);
      const tgt = Number(root.querySelector("#cl-tgt")?.value || 15);
      const obsRaw = (root.querySelector("#cl-obs")?.value || "").trim();
      const pf = Boolean(root.querySelector("#cl-prot-future")?.checked);
      const ph = Boolean(root.querySelector("#cl-prot-high")?.checked);
      state.stashObservedUsed = obsRaw;
      await api.saveStashConfig({
        capacity: cap,
        target_free: tgt,
        protect_future_quests: pf,
        protect_high_value: ph,
      });
      state.stashCleanup = await api.stashCleanup({
        observed_used: obsRaw !== "" ? Number(obsRaw) : undefined,
      });
      toast("창고 정리 기준이 반영되었습니다.");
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

function renderQuests(root) {
  const statusTabs = [
    ["in_progress", "진행 중"],
    ["pinned", "추적기 고정"],
    ["reference_candidate", "참고 후보"],
    ["completed", "완료"],
    ["ALL", "전체"],
  ];

  const cards = state.quests.length
    ? state.quests
        .map((q) => {
          const reqTags = (q.requirements || [])
            .map((r) => `<span class="badge badge-neutral">${esc(r.ko || r.item_id)} ×${esc(r.required_qty ?? "?")}</span>`)
            .join(" ");
          const opts = QUEST_STATUS_OPTIONS.map(
            ([val, lbl]) => `<option value="${val}" ${q.state === val ? "selected" : ""}>${lbl}</option>`
          ).join("");
          const chainBadge = q.chain_order
            ? `<span class="badge badge-neutral">${esc(q.chain_group_label || q.giver)} #${esc(q.chain_order)}/${esc(q.chain_total || q.chain_order)}</span>`
            : "";
          const inferredBadge = q.inferred_completed
            ? `<span class="badge badge-essential">선행 자동 완료</span>`
            : "";
          const aliasParts = [q.title_ko_patch, q.title_ko_companion].filter(
            (v, idx, arr) => v && arr.indexOf(v) === idx && !String(q.key || "").includes(v)
          );
          const aliasLine = aliasParts.length
            ? ` · 별칭: ${esc(aliasParts.join(" / "))}`
            : "";
          return `
            <div class="quest-card">
              <div class="row-between">
                <div class="chip-row" style="gap:6px">
                  <span class="badge badge-valuable">${esc(q.cadence)}</span>
                  ${chainBadge}
                  ${inferredBadge}
                </div>
                <select class="select-input" style="width: 130px; padding: 4px 8px" data-quest-state="${esc(q.key)}">
                  ${opts}
                </select>
              </div>
              <div class="item-name-ko">${esc(q.key)}</div>
              <div class="muted">의뢰인: ${esc(q.giver || "-")}${aliasLine}</div>
              <div class="chip-row">${reqTags || '<span class="muted">등록된 필요품 태그 없음</span>'}</div>
            </div>
          `;
        })
        .join("")
    : `<div class="empty-state">선택한 필터에 해당하는 퀘스트가 없습니다.</div>`;

  root.innerHTML = `
    <div class="toolbar">
      <div class="chip-row">
        ${statusTabs
          .map(
            ([val, lbl]) =>
              `<button type="button" class="chip ${state.questStatus === val ? "active" : ""}" data-qstatus="${val}">${lbl}</button>`
          )
          .join("")}
      </div>
      <select id="quest-cadence" class="select-input" style="width: 130px; margin-left: auto">
        <option value="">전체 주기</option>
        ${["메인", "일간", "주간", "월간"]
          .map((c) => `<option value="${c}" ${state.questCadence === c ? "selected" : ""}>${c}</option>`)
          .join("")}
      </select>
      <button type="button" class="btn btn-primary btn-sm" id="btn-quest-auto-sync">활성 창 퀘스트 자동 읽기</button>
    </div>
    <div class="card-grid">${cards}</div>
  `;

  root.querySelector("#btn-quest-auto-sync")?.addEventListener("click", async () => {
    try {
      const res = await api.autoSyncQuests();
      toast(res.message, res.ok ? "ok" : "err");
      state.summary = await api.summary();
      renderNav();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelectorAll("[data-qstatus]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.questStatus = btn.dataset.qstatus;
      await loadCurrentViewData();
      renderView();
    });
  });
  root.querySelector("#quest-cadence")?.addEventListener("change", async (e) => {
    state.questCadence = e.target.value;
    await loadCurrentViewData();
    renderView();
  });
  root.querySelectorAll("[data-quest-state]").forEach((sel) => {
    sel.addEventListener("change", async (e) => {
      try {
        await api.updateQuestStatus(sel.dataset.questState, e.target.value);
        toast("퀘스트 상태가 저장되었습니다.");
        state.summary = await api.summary();
        renderNav();
        await loadCurrentViewData();
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
}

function renderEquipment(root) {
  const cats = [
    ["", "전체 장비"],
    ["Weapons", "무기 (Weapons)"],
    ["Armor", "방어구 (Armor)"],
    ["Bags", "가방 (Bags)"],
    ["Recipes", "제작법 (Recipes)"],
  ];
  const cards = state.equipItems.length
    ? state.equipItems
        .map(
          (item) => `
          <div class="equip-card" style="--card-accent: ${rarityAccent(item.rarity)}">
            <div class="row-between">
              <span class="muted ${rarityClass(item.rarity)}" style="font-weight:700">${esc(item.rarity || "Common")} · ${esc(item.category)}</span>
              ${badgeHtml(item.decision)}
            </div>
            <div class="item-name-cell" data-open-item="${esc(item.id)}">
              <div class="item-name-ko">${esc(item.ko)}</div>
              <div class="item-name-en">${esc(item.en)}</div>
            </div>
            <div class="row-between muted mono">
              <span>기준가 ${esc(item.price_formatted)}</span>
              <span>티어 ${esc(item.tier || "-")}</span>
            </div>
            <div class="row-between">
              <div class="stepper">
                <button type="button" class="step-btn" data-step="${esc(item.id)}" data-place="stash" data-delta="-1" data-cur="${item.stash_qty ?? 0}">−</button>
                <span class="step-val" title="창고 보유">${item.stash_qty ?? 0}</span>
                <button type="button" class="step-btn" data-step="${esc(item.id)}" data-place="stash" data-delta="1" data-cur="${item.stash_qty ?? 0}">+</button>
              </div>
              <div style="display:flex; gap:6px">
                <button type="button" class="btn btn-sm ${item.recipe_known ? "btn-primary" : ""}" data-toggle-recipe="${esc(item.id)}" data-next="${!item.recipe_known}">
                  ${item.recipe_known ? "✓ 등록됨" : "제작법 체크"}
                </button>
                <button type="button" class="btn btn-sm" data-toggle-lock="${esc(item.id)}" data-next="${!item.locked}" title="보호/찜">
                  ${item.locked ? "★" : "☆"}
                </button>
              </div>
            </div>
          </div>
        `
        )
        .join("")
    : `<div class="empty-state">조건에 맞는 무기·방어구·제작법이 없습니다.</div>`;

  root.innerHTML = `
    <div class="toolbar">
      <div class="search-wrap">
        <input id="equip-search" class="text-input" type="search" placeholder="무기·방어구·제작법 검색..." value="${esc(state.equipQ)}" />
      </div>
      <div class="chip-row">
        ${cats
          .map(
            ([val, lbl]) =>
              `<button type="button" class="chip ${state.equipCategory === val ? "active" : ""}" data-ecat="${val}">${lbl}</button>`
          )
          .join("")}
      </div>
      <button type="button" class="chip ${state.equipOnlyOwned ? "active" : ""}" id="equip-only-owned">보유·등록·찜만</button>
    </div>
    <div class="card-grid">${cards}</div>
  `;

  let timer = null;
  root.querySelector("#equip-search")?.addEventListener("input", (e) => {
    state.equipQ = e.target.value;
    clearTimeout(timer);
    timer = setTimeout(async () => {
      await loadCurrentViewData();
      renderView();
      const input = document.getElementById("equip-search");
      if (input) {
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
      }
    }, 160);
  });
  root.querySelectorAll("[data-ecat]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.equipCategory = btn.dataset.ecat;
      await loadCurrentViewData();
      renderView();
    });
  });
  root.querySelector("#equip-only-owned")?.addEventListener("click", async () => {
    state.equipOnlyOwned = !state.equipOnlyOwned;
    await loadCurrentViewData();
    renderView();
  });
  root.querySelector("#btn-sync-stash")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncPreview({ place: "stash", reset: false });
      state.stashSyncPreview = res.preview || state.stashSyncPreview;
      toast(res.message, res.ok ? "ok" : "err");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-sync-bag")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncPreview({ place: "bag", reset: true });
      state.stashSyncPreview = res.preview || null;
      toast(res.message, res.ok ? "ok" : "err");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-sync-commit")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncCommit();
      state.stashSyncPreview = null;
      toast(res.message);
      state.summary = await api.summary();
      renderNav();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-sync-undo")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncUndo();
      state.stashSyncPreview = null;
      toast(res.message);
      state.summary = await api.summary();
      renderNav();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-cl-apply")?.addEventListener("click", async () => {
    try {
      const cap = Number(root.querySelector("#cl-cap")?.value || 114);
      const tgt = Number(root.querySelector("#cl-tgt")?.value || 15);
      const obsRaw = (root.querySelector("#cl-obs")?.value || "").trim();
      const pf = Boolean(root.querySelector("#cl-prot-future")?.checked);
      const ph = Boolean(root.querySelector("#cl-prot-high")?.checked);
      state.stashObservedUsed = obsRaw;
      await api.saveStashConfig({
        capacity: cap,
        target_free: tgt,
        protect_future_quests: pf,
        protect_high_value: ph,
      });
      state.stashCleanup = await api.stashCleanup({
        observed_used: obsRaw !== "" ? Number(obsRaw) : undefined,
      });
      toast("창고 정리 기준이 반영되었습니다.");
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
  root.querySelectorAll("[data-toggle-recipe]").forEach((btn) => {
    btn.addEventListener("click", () => togglePrefFlag(btn.dataset.toggleRecipe, "recipe_known", btn.dataset.next === "true"));
  });
  root.querySelectorAll("[data-toggle-lock]").forEach((btn) => {
    btn.addEventListener("click", () => togglePrefFlag(btn.dataset.toggleLock, "locked", btn.dataset.next === "true"));
  });
}

function renderGrowth(root) {
  const g = state.growth;
  if (!g) {
    root.innerHTML = `<div class="empty-state">성장 가이드 데이터를 불러올 수 없습니다.</div>`;
    return;
  }
  const buildChips = (g.builds || [])
    .map(
      (b) => `
      <button type="button" class="chip ${b.is_active ? "active" : ""}" data-build="${esc(b.build_id)}" style="border-left: 3px solid ${esc(b.color_hex)}">
        ${esc(b.name)}
      </button>
    `
    )
    .join("");

  const stepsHtml = (g.steps || []).length
    ? g.steps
        .map(
          (st) => `
          <div class="step-card" style="border-left: 3px solid ${esc(st.color_hex)}">
            <div class="row-between">
              <span class="muted">${esc(st.branch_label)} · Tier ${st.tier}</span>
              <span class="badge ${st.completed ? "badge-quest_ready" : st.prereq_met ? "badge-essential" : "badge-quest"}">
                ${esc(st.action_label)}
              </span>
            </div>
            <div class="item-name-ko">${st.step_order}. ${esc(st.name_ko)} <span class="muted">(${esc(st.name_en)})</span></div>
            <div class="muted">${esc(st.reason)}</div>
            ${
              st.unmet_reasons?.length
                ? `<div style="color: var(--red); font-size: 12px">선행 미충족: ${esc(st.unmet_reasons.join(" · "))}</div>`
                : ""
            }
            <div class="row-between">
              <span class="muted mono">목표 랭크 ${st.target_rank} / 최대 ${st.max_rank}</span>
              <div class="stepper">
                <button type="button" class="step-btn" data-skill="${esc(st.skill_id)}" data-rank="${Math.max(0, st.current_rank - 1)}">−</button>
                <span class="step-val">${st.current_rank}</span>
                <button type="button" class="step-btn" data-skill="${esc(st.skill_id)}" data-rank="${Math.min(st.max_rank, st.current_rank + 1)}">+</button>
              </div>
            </div>
          </div>
        `
        )
        .join("")
    : `<div class="empty-state">등록된 빌드 단계가 없습니다.</div>`;

  root.innerHTML = `
    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">활성 비전투 성장 빌드</h2>
          <div class="muted">${esc(g.profile.display_tag)} · 잔여 숙련 포인트 ${g.profile.mastery_points}pt</div>
        </div>
      </div>
      <div class="chip-row">${buildChips}</div>
    </div>
    <div class="card-grid">${stepsHtml}</div>
  `;

  root.querySelectorAll("[data-build]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        state.growth = await api.setActiveBuild(btn.dataset.build);
        toast("활성 빌드가 변경되었습니다.");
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
        toast("숙련 랭크가 반영되었습니다.");
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
}

function renderSettings(root) {
  const g = state.health?.game || {};
  const rt = state.health?.runtime || {};
  root.innerHTML = `
    <div class="panel">
      <div class="panel-header">
        <h2 class="panel-title">새 캐릭터 프로필 추가</h2>
      </div>
      <form id="create-profile-form" class="form-grid">
        <div class="form-field">
          <label class="field-label">프로필 별명</label>
          <input class="text-input" name="profile_name" placeholder="예: 본캐 가브리엘" required />
        </div>
        <div class="form-field">
          <label class="field-label">캐릭터</label>
          <select class="select-input" name="character_key">
            <option value="gabriel">가브리엘 (Gabriel)</option>
            <option value="hugo">휴고 (Hugo)</option>
            <option value="eva">에바 (Eva)</option>
            <option value="marie">마리 (Marie)</option>
            <option value="otto">오토 (Otto)</option>
            <option value="serine">세린 (Serine)</option>
          </select>
        </div>
        <div class="form-field">
          <label class="field-label">레벨 (1~100)</label>
          <input class="text-input" name="character_level" type="number" min="1" max="100" value="1" />
        </div>
        <div class="form-field">
          <label class="field-label">주 직업</label>
          <input class="text-input" name="primary_profession" placeholder="예: scavenger" value="scavenger" />
        </div>
        <div style="grid-column: 1 / -1; display:flex; justify-content:flex-end">
          <button type="submit" class="btn btn-primary">프로필 생성 및 즉시 전환</button>
        </div>
      </form>
    </div>

    <div class="panel">
      <div class="panel-header">
        <h2 class="panel-title">활성 GameSpec 및 Icon-First 엔진 진단</h2>
      </div>
      <div class="form-grid muted mono">
        <div>Game ID: <strong style="color:var(--text-0)">${esc(g.game_id)}</strong></div>
        <div>API 버전: <strong style="color:var(--text-0)">${esc(state.health?.version)}</strong></div>
        <div>OpenCV 런타임: <strong style="color:var(--text-0)">${rt.opencv_available ? "설치됨 (사용 가능)" : "미설치 (stdlib 모드)"}</strong></div>
        <div>Icon-First 게이트: <strong style="color:var(--text-0)">${g.icon_first_enabled ? "활성화" : "비활성화"}</strong></div>
        <div style="grid-column: 1 / -1">강제 툴팁 OCR 카테고리(시각 중복 보호): <strong style="color:var(--text-0)">${esc((g.always_ocr_categories || []).join(", ") || "없음")}</strong></div>
        <div style="grid-column: 1 / -1">보안 범위: <strong style="color:var(--green)">127.0.0.1 루프백 전용 · 외부 CDN 0개 · 비전투 · 게임 메모리 무개입</strong></div>
      </div>
    </div>
  `;

  root.querySelector("#create-profile-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api.createProfile({
        profile_name: String(fd.get("profile_name") || "").trim(),
        character_key: String(fd.get("character_key") || "gabriel"),
        character_level: Number(fd.get("character_level") || 1),
        primary_profession: String(fd.get("primary_profession") || ""),
        activate: true,
      });
      toast("새 캐릭터 프로필이 생성되었습니다.");
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
}

function renderSamples(root) {
  const data = state.samplesData;
  if (!data) {
    root.innerHTML = `<div class="empty-state">표본 수집 상태를 불러올 수 없습니다.</div>`;
    return;
  }
  const modeA = data.mode_a_hotkey || {};
  const modeB = data.mode_b_watch || {};
  const dirs = data.detected_dirs || [];
  const tags = data.available_tags || ["auto", "stash", "bag", "container", "tooltip", "journal", "tracker", "mastery", "qhd"];
  const hotkeys = data.available_hotkeys || ["F10", "F11", "F9", "BACKSLASH"];
  const defaultDir = modeB.watch_dir || (dirs[0]?.path || "");

  const cards = (data.samples || []).length
    ? data.samples
        .map((s) => {
          const curTxt = s.cursor_client ? `커서 (${s.cursor_client[0]}, ${s.cursor_client[1]})` : "커서 없음 (폴더)";
          const diag = s.diag_summary || {};
          const diagTxt = diag.opencv_available
            ? `${diag.screen_type || "unknown"} · 슬롯 ${diag.total_cells ?? 0}칸 · ${diag.elapsed_ms ?? 0}ms`
            : "OpenCV 대기(집 PC 분석)";
          return `
            <div class="equip-card">
              <div class="row-between">
                <span class="badge ${s.source.startsWith("hotkey") ? "badge-essential" : "badge-valuable"}">${esc(s.source)}</span>
                <button type="button" class="btn btn-sm" data-del-sample="${esc(s.sample_id)}">삭제</button>
              </div>
              ${
                s.has_image
                  ? `<img src="/api/samples/${encodeURIComponent(s.sample_id)}/image" alt="${esc(s.sample_id)}" style="width:100%; height:130px; object-fit:cover; border-radius:8px; border:1px solid var(--border)" />`
                  : ""
              }
              <div class="item-name-ko mono" style="font-size:12px">${esc(s.sample_id)}</div>
              <div class="muted mono">${esc(s.resolution)} · DPI ${Math.round((s.dpi_scale || 1) * 100)}% · ${esc(curTxt)}</div>
              <div class="muted">${esc(diagTxt)}</div>
            </div>
          `;
        })
        .join("")
    : `<div class="empty-state">아직 수집된 실게임 표본이 없습니다. 위 방식 A(F10) 또는 방식 B(스팀 F12 폴더)로 수집을 시작하세요.</div>`;

  root.innerHTML = `
    <div class="kpi-grid">
      <div class="panel" style="margin:0">
        <div class="panel-header">
          <h2 class="panel-title">방식 A · 원키 수동 캡처 (추천)</h2>
          <span class="badge ${modeA.running ? "badge-essential" : "badge-neutral"}">${modeA.running ? "대기 중" : "꺼짐"}</span>
        </div>
        <p class="muted" style="margin-top:0">게임 창이 활성 상태일 때만 단축키 1회 입력으로 PNG + DPI + 커서 상대좌표 + 진단을 자동 저장합니다 (상시 녹화 0%).</p>
        <div class="form-grid" style="margin-bottom:10px">
          <div class="form-field">
            <label class="field-label">단축키</label>
            <select id="mode-a-key" class="select-input">
              ${hotkeys.map((k) => `<option value="${esc(k)}" ${(modeA.hotkey || "F10") === k ? "selected" : ""}>${esc(k)}</option>`).join("")}
            </select>
          </div>
          <div class="form-field">
            <label class="field-label">표본 태그</label>
            <select id="mode-a-tag" class="select-input">
              ${tags.map((t) => `<option value="${esc(t)}" ${(modeA.tag || "auto") === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="row-between">
          <span class="muted mono">수집 ${modeA.captured_total ?? 0}건 · 비게임 무시 ${modeA.ignored_non_game ?? 0}건</span>
          <button type="button" class="btn ${modeA.running ? "" : "btn-primary"}" id="btn-mode-a">
            ${modeA.running ? "F10 대기 중지" : "방식 A 대기 켜기"}
          </button>
        </div>
        ${modeA.last_error ? `<div style="color:var(--red); font-size:12px; margin-top:6px">${esc(modeA.last_error)}</div>` : ""}
      </div>

      <div class="panel" style="margin:0">
        <div class="panel-header">
          <h2 class="panel-title">방식 B · 스팀 F12 / 폴더 감시 (캡처 API 0%)</h2>
          <span class="badge ${modeB.running ? "badge-valuable" : "badge-neutral"}">${modeB.running ? "감시 중" : "꺼짐"}</span>
        </div>
        <p class="muted" style="margin-top:0">화면 캡처 API나 단축키를 전혀 쓰지 않고 스팀 F12 / Win+PrtScr 폴더만 감시해 SHA-256 중복 제거 후 수집합니다.</p>
        ${
          dirs.length
            ? `<div class="form-field" style="margin-bottom:8px">
                 <label class="field-label">자동 감지된 스크린샷 폴더</label>
                 <select id="mode-b-preset" class="select-input">
                   ${dirs.map((d) => `<option value="${esc(d.path)}" ${defaultDir === d.path ? "selected" : ""}>${esc(d.label)}</option>`).join("")}
                 </select>
               </div>`
            : ""
        }
        <div class="form-field" style="margin-bottom:10px">
          <label class="field-label">감시/가져오기 폴더 경로</label>
          <input id="mode-b-dir" class="text-input mono" value="${esc(defaultDir)}" placeholder="예: C:\\Program Files (x86)\\Steam\\userdata\\...\\1752080\\screenshots" />
        </div>
        <div class="row-between">
          <button type="button" class="btn btn-sm" id="btn-mode-b-import">지금 1회 가져오기</button>
          <button type="button" class="btn ${modeB.running ? "" : "btn-primary"}" id="btn-mode-b-watch">
            ${modeB.running ? "폴더 감시 중지" : "폴더 자동 감시 켜기"}
          </button>
        </div>
        ${modeB.last_error ? `<div style="color:var(--red); font-size:12px; margin-top:6px">${esc(modeB.last_error)}</div>` : ""}
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">수집된 로컬 표본 (${data.total}건)</h2>
          <div class="muted mono">저장 경로: ${esc(data.samples_dir)} (Git 제외됨)</div>
        </div>
      </div>
      <div class="card-grid">${cards}</div>
    </div>
  `;

  root.querySelector("#mode-b-preset")?.addEventListener("change", (e) => {
    const inp = root.querySelector("#mode-b-dir");
    if (inp) inp.value = e.target.value;
  });

  root.querySelector("#btn-mode-a")?.addEventListener("click", async () => {
    try {
      const hotkey = root.querySelector("#mode-a-key")?.value || "F10";
      const tag = root.querySelector("#mode-a-tag")?.value || "auto";
      await api.setSampleHotkey({ enabled: !modeA.running, hotkey, tag });
      toast(!modeA.running ? `방식 A (${hotkey}) 대기 시작` : "방식 A 대기 중지");
      state.samplesData = await api.samples();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelector("#btn-mode-b-watch")?.addEventListener("click", async () => {
    try {
      const watch_dir = root.querySelector("#mode-b-dir")?.value.trim() || "";
      await api.setSampleWatch({ enabled: !modeB.running, watch_dir, tag: "f12" });
      toast(!modeB.running ? "방식 B 폴더 자동 감시 시작" : "방식 B 폴더 감시 중지");
      state.samplesData = await api.samples();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelector("#btn-mode-b-import")?.addEventListener("click", async () => {
    try {
      const source_dir = root.querySelector("#mode-b-dir")?.value.trim() || "";
      const res = await api.importSampleFolder({ source_dir, tag: "f12" });
      toast(`신규 ${res.imported_count}건 가져옴 (중복 ${res.skipped_duplicates}건 제외)`);
      state.samplesData = await api.samples();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelectorAll("[data-del-sample]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await api.deleteSample(btn.dataset.delSample);
        toast("표본을 삭제했습니다.");
        state.samplesData = await api.samples();
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
}

function renderView() {
  const root = document.getElementById("view-root");
  if (state.view === "dashboard") renderDashboard(root);
  else if (state.view === "stash") renderStash(root);
  else if (state.view === "quests") renderQuests(root);
  else if (state.view === "equipment") renderEquipment(root);
  else if (state.view === "growth") renderGrowth(root);
  else if (state.view === "samples") renderSamples(root);
  else if (state.view === "settings") renderSettings(root);
  syncSamplesPolling();
}

async function openItemDrawer(itemId) {
  try {
    const resp = await api.itemDetail(itemId);
    const item = resp.item;
    state.drawerItem = item;
    document.getElementById("drawer-kicker").textContent = `${item.category || "ITEM"} · ${item.rarity || "Common"}`;
    document.getElementById("drawer-title").textContent = item.ko;
    const body = document.getElementById("drawer-body");
    body.innerHTML = `
      <div class="row-between">
        <span class="muted">${esc(item.en)}</span>
        ${badgeHtml(item.decision)}
      </div>
      <div class="panel" style="margin:0">
        <div style="font-weight:700; margin-bottom:4px">${esc(item.decision.advice_label)}</div>
        <div class="muted">${esc(item.decision.advice_detail)}</div>
        ${
          (item.decision.future_quests || []).length
            ? `<div class="muted" style="margin-top:6px; color:var(--accent)">미래 퀘스트 예정: ${esc(
                item.decision.future_quests
                  .map((q) => `${q.quest_label}${q.required_qty != null ? ` ×${q.required_qty}` : " (수량 미확인)"}`)
                  .join(", ")
              )}${
                item.decision.future_additional_needed != null && item.decision.future_additional_needed > 0
                  ? ` · 추가 ${item.decision.future_additional_needed}개 보관 권장`
                  : item.decision.future_additional_needed === 0
                  ? " · 필요량 확보됨"
                  : ""
              }</div>`
            : ""
        }
      </div>
      <form id="drawer-form" class="form-grid">
        <div class="form-field">
          <label class="field-label">창고 수량 (빈칸=미확인)</label>
          <input class="text-input" name="stash" type="number" min="0" value="${item.stash_qty ?? ""}" />
        </div>
        <div class="form-field">
          <label class="field-label">가방 수량 (빈칸=미확인)</label>
          <input class="text-input" name="bag" type="number" min="0" value="${item.bag_qty ?? ""}" />
        </div>
        <div class="form-field" style="grid-column: 1 / -1">
          <label class="field-label">개인 목표 수량 (빈칸=기본 규칙)</label>
          <input class="text-input" name="target" type="number" min="0" value="${item.target ?? ""}" />
        </div>
        <label style="display:flex; align-items:center; gap:8px; cursor:pointer">
          <input type="checkbox" name="locked" ${item.locked ? "checked" : ""} /> 개인 보호(잠금)
        </label>
        <label style="display:flex; align-items:center; gap:8px; cursor:pointer">
          <input type="checkbox" name="recipe_known" ${item.recipe_known ? "checked" : ""} /> 제작법 등록 완료
        </label>
        <div style="grid-column: 1 / -1; display:flex; justify-content:flex-end; margin-top:6px">
          <button type="submit" class="btn btn-primary">저장</button>
        </div>
      </form>
      <div class="muted mono">
        <div>ID: ${esc(item.id)}</div>
        <div>개당 기준가: ${esc(item.price_formatted)} · 최대 스택: ${item.stack} · 1칸 최대가치: ${esc(item.value_per_slot_formatted)}</div>
      </div>
    `;
    body.querySelector("#drawer-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const parseNum = (v) => (String(v ?? "").trim() === "" ? null : Number(v));
      try {
        await api.updateStock(item.id, { stash: parseNum(fd.get("stash")), bag: parseNum(fd.get("bag")) });
        await api.updatePref(item.id, {
          target: parseNum(fd.get("target")),
          locked: fd.get("locked") === "on",
          recipe_known: fd.get("recipe_known") === "on",
        });
        toast("아이템 정보가 저장되었습니다.");
        state.summary = await api.summary();
        await loadCurrentViewData();
        renderNav();
        renderView();
        await openItemDrawer(item.id);
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("drawer-backdrop").classList.remove("hidden");
    document.getElementById("item-drawer").classList.remove("hidden");
  } catch (err) {
    toast(err.message, "err");
  }
}

function closeDrawer() {
  state.drawerItem = null;
  document.getElementById("drawer-backdrop").classList.add("hidden");
  document.getElementById("item-drawer").classList.add("hidden");
}

async function boot() {
  document.getElementById("drawer-close").addEventListener("click", closeDrawer);
  document.getElementById("drawer-backdrop").addEventListener("click", closeDrawer);
  document.getElementById("btn-refresh").addEventListener("click", async () => {
    await loadCoreState();
    await loadCurrentViewData();
    renderView();
    toast("최신 상태로 새로고침했습니다.");
  });
  document.getElementById("profile-select").addEventListener("change", async (e) => {
    try {
      await api.switchProfile(Number(e.target.value));
      state.stashSyncPreview = null;
      toast("활성 캐릭터 프로필을 전환했습니다.");
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  window.addEventListener("keydown", (e) => {
    const tag = (e.target?.tagName || "").toUpperCase();
    if (e.key === "Escape") {
      closeDrawer();
      return;
    }
    if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
    if (e.key === "/") {
      e.preventDefault();
      if (state.view !== "stash") {
        switchView("stash").then(() => document.getElementById("stash-search")?.focus());
      } else {
        document.getElementById("stash-search")?.focus();
      }
    } else if (/^[1-7]$/.test(e.key)) {
      const idx = Number(e.key) - 1;
      if (VIEWS[idx]) switchView(VIEWS[idx].id);
    }
  });

  try {
    await loadCoreState();
    await loadCurrentViewData();
    renderView();
    if (!state.dbSyncTimer) {
      state.dbSyncTimer = setInterval(async () => {
        if (document.visibilityState !== "visible") return;
        const activeTag = (document.activeElement?.tagName || "").toUpperCase();
        if (activeTag === "INPUT" || activeTag === "SELECT" || activeTag === "TEXTAREA") return;
        try {
          const h = await api.health();
          const rev = h?.runtime?.db_revision;
          if (rev && state.dbRevision && rev !== state.dbRevision) {
            state.dbRevision = rev;
            await loadCoreState();
            await loadCurrentViewData();
            renderView();
            toast("어시스턴트 변경 감지 · 최신 상태를 자동 반영했습니다.");
          } else if (rev && !state.dbRevision) {
            state.dbRevision = rev;
          }
        } catch (_err) {
          // Transient poll ignore
        }
      }, 3000);
    }
  } catch (err) {
    document.getElementById("engine-status-pill").innerHTML = `<span class="dot dot-err"></span><span>로컬 서버 연결 실패</span>`;
    document.getElementById("view-root").innerHTML = `<div class="empty-state">로컬 API 연결 실패: ${esc(err.message)}</div>`;
  }
}

boot();
