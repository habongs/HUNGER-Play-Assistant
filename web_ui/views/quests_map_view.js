/* ==================== TAB 3: 퀘스트 & 지도 (Story Chain Timeline + Interactive Zoom/Pan + Permanent Bookmarks) ==================== */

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
  const bookmarks = md?.bookmarks || [];
  const bmCats = md?.bookmark_categories || [
    { key: "extract", label: "탈출구", color: "#53F291", symbol: "▲" },
    { key: "container", label: "파밍 · 상자", color: "#FBBF24", symbol: "◆" },
    { key: "key", label: "열쇠 · 잠금", color: "#C084FC", symbol: "✦" },
    { key: "item", label: "주요 아이템 · 위험", color: "#FF6068", symbol: "▲" },
    { key: "bookmark", label: "거점 · 여관 · 메모", color: "#38BDF8", symbol: "★" },
    { key: "quest", label: "퀘스트 지점", color: "#E2E8F0", symbol: "●" },
  ];

  // Persistent interactive zoom/pan state across re-renders
  if (!state.mapView) {
    state.mapView = { zoom: 1.0, tx: 0, ty: 0 };
  }
  if (!state.bmDraft) {
    state.bmDraft = { label: "", category: "bookmark", memo: "", shared: true };
  }
  if (!state.mfMapLayers) {
    state.mfMapLayers = { extract: false, locked: false, quest: false, gathering: false };
  }
  const mfIntel = state.metaforgeMapIntel;
  const mfAllPins = mfIntel?.pins || [];
  const mfLayerDefs = [
    {
      key: "extract",
      label: "탈출구",
      symbol: "▲",
      color: "#53F291",
      match: (p) => p.sub_key === "hg-extraction-dirigibles",
    },
    {
      key: "locked",
      label: "잠금문",
      symbol: "✦",
      color: "#C084FC",
      match: (p) => p.sub_key === "hg-lock-locked-doors",
    },
    {
      key: "quest",
      label: "MF 퀘스트",
      symbol: "●",
      color: "#FBBF24",
      match: (p) => p.category_key === "hg-quest",
    },
    {
      key: "gathering",
      label: "채집 노드",
      symbol: "❖",
      color: "#2DD4BF",
      match: (p) => p.category_key === "hg-gathering",
    },
  ];
  const mv = state.mapView;
  const selBm = state.selectedBookmarkId
    ? bookmarks.find((b) => b.bookmark_id === state.selectedBookmarkId) || null
    : null;
  const selPin = !selBm ? pins[state.selectedPinIdx] || pins[0] || null : null;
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

  // Counter-scale pins slightly when zoomed in so markers stay crisp & never gigantic
  const invScale = 1 / Math.max(1, Math.sqrt(mv.zoom));
  const pinDots = pins
    .map((p, idx) => {
      const cls = p.precision === "user_bookmark" ? "pin-user" : p.is_active ? "pin-active" : "pin-ref";
      const isSel = !selBm && idx === state.selectedPinIdx;
      return `
        <button
          type="button"
          class="map-pin-dot ${cls} ${isSel ? "selected" : ""}"
          style="left:${(p.nx * 100).toFixed(2)}%; top:${(p.ny * 100).toFixed(2)}%; transform:translate(-50%,-50%) scale(${invScale.toFixed(3)})"
          data-pin-idx="${idx}"
          title="${esc(p.title_ko)} — ${esc(p.landmark_ko)}"
        >${idx + 1}</button>
      `;
    })
    .join("");

  const bookmarkDots = bookmarks
    .map((bm) => {
      const isSel = selBm && selBm.bookmark_id === bm.bookmark_id;
      return `
        <button
          type="button"
          class="map-bookmark-dot ${isSel ? "selected" : ""}"
          style="left:${(bm.nx * 100).toFixed(2)}%; top:${(bm.ny * 100).toFixed(2)}%; --bm-color:${esc(bm.color_hex)}; transform:translate(-50%,-50%) scale(${invScale.toFixed(3)})"
          data-bm-id="${bm.bookmark_id}"
          title="${esc(bm.symbol)} ${esc(bm.label)} (${esc(bm.category_label)} · ${esc(bm.bearing_ko)} ${bm.bearing_deg}°)"
        >${esc(bm.symbol)}</button>
      `;
    })
    .join("");

  const mfPinDots = mfIntel?.has_map_data
    ? mfLayerDefs
        .filter((ld) => state.mfMapLayers[ld.key])
        .flatMap((ld) =>
          mfAllPins
            .filter(ld.match)
            .slice(0, ld.key === "gathering" ? 180 : 250)
            .map(
              (p) => `
              <button
                type="button"
                class="map-mf-dot"
                style="left:${(p.nx * 100).toFixed(2)}%; top:${(p.ny * 100).toFixed(2)}%; --mf-color:${ld.color}; transform:translate(-50%,-50%) scale(${invScale.toFixed(3)})"
                title="[MetaForge ${esc(ld.label)}] ${esc(p.name)}${p.sub_name && p.sub_name !== p.name ? ` · ${esc(p.sub_name)}` : ""}"
              >${ld.symbol}</button>`
            )
        )
        .join("")
    : "";

  const mfLayerBar = mfIntel?.has_map_data
    ? `
      <div class="chip-row" style="gap:5px; margin-bottom:8px; align-items:center; flex-wrap:wrap">
        <span class="muted" style="font-size:11px">MetaForge 비전투 레이어:</span>
        ${mfLayerDefs
          .map((ld) => {
            const cnt = mfAllPins.filter(ld.match).length;
            const on = Boolean(state.mfMapLayers[ld.key]);
            return `<button type="button" class="chip ${on ? "active" : ""}" data-mf-layer="${ld.key}" style="padding:2px 8px; font-size:11px; border-color:${on ? ld.color : "rgba(255,255,255,0.14)"}">
              <span style="color:${ld.color}">${ld.symbol}</span> ${ld.label} (${cnt})
            </button>`;
          })
          .join("")}
        <span class="muted" style="font-size:10.5px; margin-left:auto">
          ${mfIntel.dungeons?.length ? `던전 ${mfIntel.dungeons.length}종 · ` : ""}<a href="https://metaforge.app/hunger" target="_blank" rel="noopener noreferrer" style="color:var(--accent)">Data source: MetaForge</a>
        </span>
      </div>
    `
    : "";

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

  const bmModeBanner = state.bookmarkMode
    ? `
      <div class="panel" style="margin-bottom:10px; padding:10px 12px; border-color:var(--accent); background:rgba(56,189,248,0.10)">
        <div class="row-between" style="margin-bottom:8px">
          <span style="color:var(--accent); font-weight:700">
            ${state.bookmarkMode.relocateId ? "★ 영구 북마크 위치 이동 — 지도를 클릭해 새 위치를 지정하세요" : "★ 영구 북마크 추가 — 정보를 입력하고 지도를 클릭해 찍으세요"}
          </span>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-cancel-bm">취소</button>
        </div>
        <div style="display:grid; grid-template-columns:130px 1fr; gap:6px; margin-bottom:6px">
          <select id="bm-cat" class="select-input" style="font-size:12px">
            ${bmCats
              .map(
                (c) =>
                  `<option value="${esc(c.key)}" ${state.bmDraft.category === c.key ? "selected" : ""}>${esc(c.symbol)} ${esc(c.label)}</option>`
              )
              .join("")}
          </select>
          <input id="bm-label" class="text-input" placeholder="북마크 이름 (예: 여관 부인, 열쇠 상자)" value="${esc(state.bmDraft.label)}" style="font-size:12px" />
        </div>
        <div style="display:flex; gap:8px; align-items:center">
          <input id="bm-memo" class="text-input" placeholder="메모 (선택 · 예: 2층 금고 열쇠 필요)" value="${esc(state.bmDraft.memo)}" style="font-size:12px; flex:1" />
          <label class="muted" style="display:flex; align-items:center; gap:4px; font-size:11.5px; white-space:nowrap; cursor:pointer">
            <input id="bm-shared" type="checkbox" ${state.bmDraft.shared !== false ? "checked" : ""} /> 전 캐릭 공용
          </label>
        </div>
      </div>
    `
    : "";

  const detailCard = selBm
    ? `
      <div class="panel" style="margin-top:12px; border-color:${esc(selBm.color_hex)}">
        <div class="row-between" style="margin-bottom:6px">
          <div>
            <strong style="color:${esc(selBm.color_hex)}">${esc(selBm.symbol)} ${esc(selBm.label)}</strong>
            <div class="muted" style="font-size:12px">${esc(selBm.category_label)} · 방위 ${esc(selBm.bearing_ko)} (${selBm.bearing_deg}°) · ${selBm.shared ? "계정 공용 영구 북마크" : "현재 캐릭터 전용"}</div>
          </div>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-ghost btn-sm" id="btn-relocate-bm">위치 이동</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-delete-bm" style="color:var(--red)">삭제</button>
          </div>
        </div>
        ${selBm.memo ? `<div style="font-size:12.5px; color:var(--text-1); margin-bottom:6px">${esc(selBm.memo)}</div>` : ""}
        <div class="muted mono" style="font-size:11px">좌표 (${selBm.nx.toFixed(3)}, ${selBm.ny.toFixed(3)}) · 인게임 ] 지도 오버레이에 자동 표시</div>
      </div>
    `
    : selPin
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

  const bmListBar = bookmarks.length
    ? `
      <div style="margin-top:10px">
        <div class="muted" style="font-size:11.5px; margin-bottom:6px">저장된 영구 북마크 (${bookmarks.length}개 · 클릭해 확인)</div>
        <div class="chip-row" style="gap:6px; flex-wrap:wrap">
          ${bookmarks
            .map(
              (b) => `
              <button type="button" class="chip ${selBm && selBm.bookmark_id === b.bookmark_id ? "active" : ""}" data-bm-id="${b.bookmark_id}" style="border-color:${esc(b.color_hex)}55">
                <span style="color:${esc(b.color_hex)}">${esc(b.symbol)}</span> ${esc(b.label)}
              </button>`
            )
            .join("")}
        </div>
      </div>
    `
    : `<div class="muted" style="margin-top:10px; font-size:11.5px">아직 영구 북마크가 없습니다. [+ 영구 북마크] 버튼이나 인게임 지도에서 <kbd>Alt+B</kbd>(설정에서 휠클릭·B·; 등 변경 가능)로 바로 찍을 수 있습니다.</div>`;

  const wrapModeCls = state.calibratingPin ? "calibrating" : state.bookmarkMode ? "bookmarking" : "";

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
                <div class="row-between" style="margin-bottom:8px; gap:6px; flex-wrap:wrap">
                  <div class="chip-row" style="gap:6px">
                    ${mapTabs
                      .map(
                        ([mid, lbl]) =>
                          `<button type="button" class="chip ${state.selectedMapId === mid ? "active" : ""}" data-map-tab="${mid}">${lbl}</button>`
                      )
                      .join("")}
                  </div>
                  <div class="chip-row" style="gap:6px; align-items:center">
                    <button type="button" class="btn btn-primary btn-sm" id="btn-add-bm">+ 영구 북마크</button>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-zoom-out" title="축소">−</button>
                    <span class="mono muted" id="map-zoom-pct" style="font-size:11.5px; min-width:38px; text-align:center">${Math.round(mv.zoom * 100)}%</span>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-zoom-in" title="확대">+</button>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-zoom-reset" title="원본 배율">100%</button>
                  </div>
                </div>
                <div class="muted" style="font-size:11px; margin-bottom:6px">
                  🟢 진행 퀘스트 · 🔵 참고 · 🟡 보정 핀 · ★▲◆ 영구 북마크 · 휠 확대/드래그 이동 · 인게임 ] 지도 확대·이동 자동 연동
                </div>
                ${mfLayerBar}
                ${calBanner}
                ${bmModeBanner}
                <div class="map-canvas-wrap ${wrapModeCls}" id="map-canvas-wrap">
                  <div class="map-zoom-stage" id="map-zoom-stage" style="transform:translate(${mv.tx}px, ${mv.ty}px) scale(${mv.zoom})">
                    ${
                      md?.image_url
                        ? `<img class="map-canvas-img" src="${esc(md.image_url)}" alt="${esc(md.name_ko)}" draggable="false" />`
                        : `<div class="empty-state" style="padding:80px 20px">Import/지도 폴더에 지도 PNG를 두면 여기에 표시됩니다.</div>`
                    }
                    ${mfPinDots}
                    ${pinDots}
                    ${bookmarkDots}
                  </div>
                </div>
                ${detailCard}
                ${bmListBar}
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
      state.selectedBookmarkId = null;
      state.calibratingPin = null;
      state.bookmarkMode = null;
      state.mapView = { zoom: 1.0, tx: 0, ty: 0 };
      const [mRes, mfMapRes] = await Promise.all([
        api.mapPins(state.selectedMapId),
        api.metaforgeMapIntel(state.selectedMapId, ["hg-navigation", "hg-quest", "hg-gathering"]).catch(() => null),
      ]);
      state.mapData = mRes;
      state.metaforgeMapIntel = mfMapRes;
      renderView();
    });
  });
  root.querySelectorAll("[data-mf-layer]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.mfLayer;
      state.mfMapLayers[k] = !state.mfMapLayers[k];
      renderView();
    });
  });
  root.querySelectorAll("[data-pin-idx]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (state.calibratingPin || state.bookmarkMode) return;
      state.selectedBookmarkId = null;
      state.selectedPinIdx = Number(btn.dataset.pinIdx);
      renderView();
    });
  });
  root.querySelectorAll("[data-bm-id]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (state.calibratingPin || state.bookmarkMode) return;
      state.selectedBookmarkId = Number(btn.dataset.bmId);
      renderView();
    });
  });

  // Calibration controls
  root.querySelector("#btn-start-cal")?.addEventListener("click", () => {
    if (!selPin) return;
    state.bookmarkMode = null;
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

  // Permanent bookmark controls
  const syncBmDraft = () => {
    const c = root.querySelector("#bm-cat");
    const l = root.querySelector("#bm-label");
    const m = root.querySelector("#bm-memo");
    const s = root.querySelector("#bm-shared");
    if (c) state.bmDraft.category = c.value;
    if (l) state.bmDraft.label = l.value;
    if (m) state.bmDraft.memo = m.value;
    if (s) state.bmDraft.shared = Boolean(s.checked);
  };
  root.querySelector("#bm-cat")?.addEventListener("change", syncBmDraft);
  root.querySelector("#bm-label")?.addEventListener("input", syncBmDraft);
  root.querySelector("#bm-memo")?.addEventListener("input", syncBmDraft);
  root.querySelector("#bm-shared")?.addEventListener("change", syncBmDraft);

  root.querySelector("#btn-add-bm")?.addEventListener("click", () => {
    state.calibratingPin = null;
    if (state.bookmarkMode && !state.bookmarkMode.relocateId) {
      state.bookmarkMode = null;
    } else {
      state.bookmarkMode = { map_id: state.selectedMapId, relocateId: null };
    }
    renderView();
  });
  root.querySelector("#btn-cancel-bm")?.addEventListener("click", () => {
    state.bookmarkMode = null;
    renderView();
  });
  root.querySelector("#btn-relocate-bm")?.addEventListener("click", () => {
    if (!selBm) return;
    state.calibratingPin = null;
    state.bmDraft = {
      label: selBm.label,
      category: selBm.category,
      memo: selBm.memo || "",
      shared: selBm.shared,
    };
    state.bookmarkMode = { map_id: state.selectedMapId, relocateId: selBm.bookmark_id };
    renderView();
  });
  root.querySelector("#btn-delete-bm")?.addEventListener("click", async () => {
    if (!selBm) return;
    try {
      const res = await api.deleteMapBookmark(selBm.bookmark_id);
      state.selectedBookmarkId = null;
      if (res.map) state.mapData = res.map;
      else state.mapData = await api.mapPins(state.selectedMapId);
      toast(res.message);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // Interactive Zoom & Pan on Web map
  const wrapEl = root.querySelector("#map-canvas-wrap");
  const stageEl = root.querySelector("#map-zoom-stage");
  const applyTransform = () => {
    if (!wrapEl || !stageEl) return;
    const w = wrapEl.clientWidth || 1;
    const h = wrapEl.clientHeight || 1;
    const maxTx = 0;
    const minTx = Math.min(0, w - w * mv.zoom);
    const maxTy = 0;
    const minTy = Math.min(0, h - h * mv.zoom);
    mv.tx = Math.max(minTx, Math.min(maxTx, mv.tx));
    mv.ty = Math.max(minTy, Math.min(maxTy, mv.ty));
    stageEl.style.transform = `translate(${mv.tx.toFixed(1)}px, ${mv.ty.toFixed(1)}px) scale(${mv.zoom.toFixed(3)})`;
    const zLbl = root.querySelector("#map-zoom-pct");
    if (zLbl) zLbl.textContent = `${Math.round(mv.zoom * 100)}%`;
    const isc = (1 / Math.max(1, Math.sqrt(mv.zoom))).toFixed(3);
    stageEl.querySelectorAll(".map-pin-dot, .map-bookmark-dot, .map-mf-dot").forEach((el) => {
      el.style.transform = `translate(-50%,-50%) scale(${isc})`;
    });
  };
  const setZoomAround = (nextZoom, clientX, clientY) => {
    if (!wrapEl) return;
    const rect = wrapEl.getBoundingClientRect();
    const clamped = Math.max(1.0, Math.min(3.5, nextZoom));
    const cx = clientX !== undefined ? clientX - rect.left : rect.width * 0.5;
    const cy = clientY !== undefined ? clientY - rect.top : rect.height * 0.5;
    const ratio = clamped / mv.zoom;
    mv.tx = cx - (cx - mv.tx) * ratio;
    mv.ty = cy - (cy - mv.ty) * ratio;
    mv.zoom = clamped;
    applyTransform();
  };

  root.querySelector("#btn-zoom-in")?.addEventListener("click", () => setZoomAround(mv.zoom * 1.25));
  root.querySelector("#btn-zoom-out")?.addEventListener("click", () => setZoomAround(mv.zoom / 1.25));
  root.querySelector("#btn-zoom-reset")?.addEventListener("click", () => {
    mv.zoom = 1.0;
    mv.tx = 0;
    mv.ty = 0;
    applyTransform();
  });

  if (state._mapDragAbort) {
    try {
      state._mapDragAbort.abort();
    } catch (_) {}
  }
  const dragAbort = new AbortController();
  state._mapDragAbort = dragAbort;

  let dragging = false;
  let draggedDist = 0;
  let lastX = 0;
  let lastY = 0;
  wrapEl?.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      const factor = e.deltaY < 0 ? 1.18 : 1 / 1.18;
      setZoomAround(mv.zoom * factor, e.clientX, e.clientY);
    },
    { passive: false }
  );
  wrapEl?.addEventListener("mousedown", (e) => {
    if (e.button !== 0 || mv.zoom <= 1.01) return;
    if (e.target.closest("button")) return;
    dragging = true;
    draggedDist = 0;
    lastX = e.clientX;
    lastY = e.clientY;
  });
  window.addEventListener(
    "mousemove",
    (e) => {
      if (!dragging) return;
      const dx = e.clientX - lastX;
      const dy = e.clientY - lastY;
      draggedDist += Math.abs(dx) + Math.abs(dy);
      lastX = e.clientX;
      lastY = e.clientY;
      mv.tx += dx;
      mv.ty += dy;
      applyTransform();
    },
    { signal: dragAbort.signal }
  );
  window.addEventListener(
    "mouseup",
    () => {
      dragging = false;
    },
    { signal: dragAbort.signal }
  );

  // Map click handler (works accurately at ANY zoom/pan level via stageEl bounding rect!)
  wrapEl?.addEventListener("click", async (e) => {
    if (draggedDist > 6) {
      draggedDist = 0;
      return;
    }
    if (!state.calibratingPin && !state.bookmarkMode) return;
    const rect = (stageEl || wrapEl).getBoundingClientRect();
    const nx = Math.max(0.01, Math.min(0.99, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(0.01, Math.min(0.99, (e.clientY - rect.top) / rect.height));

    if (state.calibratingPin) {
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
      return;
    }

    if (state.bookmarkMode) {
      syncBmDraft();
      const mode = state.bookmarkMode;
      state.bookmarkMode = null;
      try {
        const res = await api.saveMapBookmark({
          bookmark_id: mode.relocateId || undefined,
          map_id: mode.map_id,
          nx: Number(nx.toFixed(4)),
          ny: Number(ny.toFixed(4)),
          label: state.bmDraft.label,
          category: state.bmDraft.category,
          memo: state.bmDraft.memo,
          shared: state.bmDraft.shared !== false,
        });
        state.mapData = res.map;
        state.selectedBookmarkId = res.bookmark?.bookmark_id || null;
        if (!mode.relocateId) {
          state.bmDraft.label = "";
          state.bmDraft.memo = "";
        }
        toast(res.message);
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    }
  });
}
