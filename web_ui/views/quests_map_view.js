/* ==================== TAB 3: 퀘스트 & 지도 (Story Chain Timeline + Interactive Pin Calibration) ==================== */

export function renderQuestsAndMapView(root, ctx) {
  const {
    state,
    api,
    esc,
    toast,
    QUEST_STATUS_OPTIONS,
    loadCoreState,
    loadCurrentViewData,
    renderView,
  } = ctx;

  const hasMaps = state.health?.game?.capabilities?.maps !== false;
  const md = state.mapData;
  const pins = md?.pins || [];
  const selPin = pins[state.selectedPinIdx] || pins[0] || null;
  const hasAnyChain = state.quests.some((q) => Boolean(q.chain_group));
  const effFilter = !hasAnyChain && state.questFilter === "CHAIN" ? "ALL" : state.questFilter;

  const chainGroups = new Map();
  const otherQuests = [];
  for (const q of state.quests) {
    if (effFilter === "ACTIVE" && !["in_progress", "pinned"].includes(q.state)) continue;
    if (q.chain_group) {
      if (!chainGroups.has(q.chain_group)) {
        chainGroups.set(q.chain_group, { label: q.chain_group_label || q.giver, rows: [] });
      }
      chainGroups.get(q.chain_group).rows.push(q);
    } else if (effFilter !== "CHAIN") {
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

    ${
      hasMaps
        ? `<div class="quest-map-split">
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
          </div>`
        : `<div>${leftHtml}</div>`
    }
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
