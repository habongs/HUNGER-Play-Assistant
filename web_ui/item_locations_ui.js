/* ==================== v3.5.0: Item Drop Locations, Probabilities & Interactive Map Layer ==================== */

function probColor(pct, sourceKind) {
  if (sourceKind === "gathering") return "#2DD4BF";
  if (sourceKind === "loose") return "#38BDF8";
  if (pct == null) return "#94A3B8";
  if (pct >= 18) return "#53F291";
  if (pct >= 6) return "#FBBF24";
  if (pct >= 1.5) return "#FB923C";
  return "#C084FC";
}

export function renderItemLocationsDrawerSection(item, esc) {
  const loc = item.drop_locations || {};
  const sources = loc.sources || [];
  const mapCounts = (loc.map_spot_counts || []).filter((m) => m.spot_count > 0);

  const mapJumpChips = mapCounts.length
    ? `<div class="chip-row" style="gap:6px; flex-wrap:wrap; margin-bottom:8px">
        ${mapCounts
          .map(
            (m) => `
          <button type="button" class="btn btn-ghost btn-sm" data-jump-item-map="${esc(m.map_id)}" style="border-color:rgba(83,242,145,0.45)">
            🗺 ${esc(m.map_name_ko)} <strong class="mono" style="color:var(--green); margin-left:3px">${m.spot_count}곳</strong>
          </button>`
          )
          .join("")}
      </div>`
    : "";

  const rowsHtml = sources.length
    ? `<div style="display:flex; flex-direction:column; gap:6px; max-height:240px; overflow-y:auto; padding-right:2px">
        ${sources
          .slice(0, 14)
          .map((s) => {
            const col = probColor(s.drop_chance_pct, s.source_kind);
            const pctTxt =
              s.drop_chance_pct != null
                ? `${s.drop_chance_pct.toFixed(s.drop_chance_pct >= 10 ? 1 : 2)}%${s.odds_label && !s.odds_label.includes("%") ? ` (${s.odds_label})` : ""}`
                : s.odds_label || s.source_kind_ko;
            const profBadge =
              s.req_profession_ko
                ? `<span class="badge badge-neutral" style="color:#2DD4BF">${esc(s.req_profession_ko)} Lv.${s.req_level || 1}</span>`
                : "";
            const rollsBadge = s.rolls_label ? `<span class="badge badge-neutral mono">${esc(s.rolls_label)}</span>` : "";
            const mapSummary = Object.entries(s.maps || {})
              .map(([mid, cnt]) => {
                const nm = mid === "jacques_bridge" ? "자크" : mid === "sarlat_farm" ? "사를라" : mid === "sombre_forest" ? "어두운숲" : mid;
                return `${nm} ${cnt}`;
              })
              .join(" · ");
            return `
              <div style="padding:7px 9px; border-radius:7px; background:var(--bg-1); border:1px solid var(--border); font-size:12px">
                <div class="row-between" style="gap:6px">
                  <div style="min-width:0">
                    <strong>${esc(s.source_name_ko)}</strong>
                    <span class="muted" style="font-size:11px; margin-left:4px">${esc(s.source_kind_ko)}</span>
                  </div>
                  <span class="badge mono" style="background:${col}1f; color:${col}; border:1px solid ${col}66; flex-shrink:0">${esc(pctTxt)}</span>
                </div>
                <div class="chip-row" style="gap:6px; margin-top:4px; flex-wrap:wrap; align-items:center">
                  ${profBadge}
                  ${rollsBadge}
                  ${mapSummary ? `<span class="muted mono" style="font-size:11px">📍 ${esc(mapSummary)}곳</span>` : ""}
                  ${s.note_ko && !mapSummary ? `<span class="muted" style="font-size:11px">${esc(s.note_ko)}</span>` : ""}
                </div>
              </div>
            `;
          })
          .join("")}
      </div>`
    : `<div class="muted" style="font-size:12px; margin-bottom:6px">
        아직 이 아이템의 세부 드롭 위치 데이터가 없습니다.<br/>
        폴더의 <kbd>SYNC_ITEM_LOCATIONS.bat</kbd>를 실행하거나, 헝거 컴패니언 페이지를 <kbd>Ctrl+S</kbd>로 저장해 아래 버튼으로 바로 추가할 수 있습니다.
      </div>`;

  return `
    <div class="settings-section">
      <div class="row-between" style="margin-bottom:6px; gap:6px">
        <h3 style="margin:0; font-size:13px">📍 획득처 · 드롭 확률 · 파밍 지도</h3>
        <div class="chip-row" style="gap:5px">
          ${
            loc.best_map_id
              ? `<button type="button" class="btn btn-primary btn-sm" data-jump-item-map="${esc(loc.best_map_id)}">지도 위치 보기</button>`
              : ""
          }
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dr-import-loc-html" title="HUNGER Companion Ctrl+S HTML 업로드">+ HTML 추가</button>
          <input type="file" id="inp-dr-loc-html" accept=".html,.htm" style="display:none" />
        </div>
      </div>
      ${mapJumpChips}
      ${rowsHtml}
    </div>
  `;
}

export function bindItemLocationsDrawerEvents({
  item,
  state,
  api,
  toast,
  closeDrawer,
  switchView,
  openItemDrawer,
}) {
  document.querySelectorAll("[data-jump-item-map]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const mid = btn.dataset.jumpItemMap || "sarlat_farm";
      state.selectedMapId = mid;
      state.mapLootItemId = item.id;
      state.mapLootItemLabel = item.ko;
      state.mapView = { zoom: 1.0, tx: 0, ty: 0 };
      closeDrawer();
      await switchView("quests");
    });
  });

  const inp = document.getElementById("inp-dr-loc-html");
  document.getElementById("btn-dr-import-loc-html")?.addEventListener("click", () => inp?.click());
  inp?.addEventListener("change", async () => {
    const file = inp.files?.[0];
    if (!file) return;
    try {
      const htmlText = await file.text();
      const res = await api.importLocationHtml({ filename: file.name, html_text: htmlText });
      toast(res.message);
      await openItemDrawer(item.id);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      inp.value = "";
    }
  });
}

export function renderMapItemSpawnsOverlay(state, esc, invScale) {
  const sp = state.mapItemSpawns;
  if (!sp || !state.mapLootItemId || sp.map_id !== state.selectedMapId) {
    return { dotsHtml: "", barHtml: "" };
  }
  const pts = sp.points || [];
  const hotspots = sp.hotspots || [];

  const ptDots = pts
    .map((p, idx) => {
      const col = probColor(p.drop_chance_pct, p.source_kind);
      const pctStr = p.drop_chance_pct != null ? `${p.drop_chance_pct}%` : p.odds_label || p.source_kind_ko;
      const tip = `[${sp.item_name_ko}] ${p.source_name_ko} · 확률 ${pctStr}${p.spawn_chance_pct != null ? ` · 컨테이너 스폰 ${p.spawn_chance_pct}%` : ""}${p.rolls_label ? ` (${p.rolls_label})` : ""}`;
      return `
        <div
          class="map-loot-spawn-dot"
          data-loot-pt="${idx}"
          title="${esc(tip)}"
          style="position:absolute; left:${(p.nx * 100).toFixed(2)}%; top:${(p.ny * 100).toFixed(2)}%; width:11px; height:11px; border-radius:50%; background:${col}; border:1.5px solid #091217; box-shadow:0 0 6px ${col}aa; transform:translate(-50%,-50%) scale(${invScale.toFixed(3)}); z-index:11; cursor:help"
        ></div>
      `;
    })
    .join("");

  const hsDots = hotspots
    .map(
      (h) => `
      <button
        type="button"
        data-loot-hotspot="${h.rank - 1}"
        title="${esc(h.label_ko)} — 반경 내 ${h.count}곳 밀집 (${esc(h.sources_summary)}) · 클릭해 인게임 방향 HUD 임시 핑 추가!"
        style="position:absolute; left:${(h.nx * 100).toFixed(2)}%; top:${(h.ny * 100).toFixed(2)}%; padding:2px 6px; border-radius:999px; font-size:10.5px; font-weight:800; color:#091217; background:#FBBF24; border:2px solid #FFFBEB; box-shadow:0 0 10px rgba(251,191,36,0.85); transform:translate(-50%,-50%) scale(${invScale.toFixed(3)}); z-index:15; cursor:pointer; white-space:nowrap"
      >H${h.rank}×${h.count}</button>
    `
    )
    .join("");

  const hsBar = hotspots.length
    ? `<div class="chip-row" style="gap:6px; flex-wrap:wrap; margin-top:6px">
        ${hotspots
          .map(
            (h, idx) => `
          <button type="button" class="btn btn-ghost btn-sm" data-loot-hotspot="${idx}" style="border-color:rgba(251,191,36,0.5); font-size:11.5px">
            <strong style="color:#FBBF24">H${h.rank}</strong> ${esc(h.landmark || "밀집 구역")} (${h.count}곳${h.max_drop_chance_pct != null ? ` · 최고 ${h.max_drop_chance_pct}%` : ""}) → ◈ 핑
          </button>`
          )
          .join("")}
      </div>`
    : "";

  const barHtml = `
    <div class="panel" style="margin-bottom:10px; padding:9px 12px; border-color:rgba(251,191,36,0.45); background:rgba(251,191,36,0.07)">
      <div class="row-between" style="gap:8px; flex-wrap:wrap">
        <div>
          <strong style="color:#FDE68A">🎯 파밍 위치 표시 중: ${esc(sp.item_name_ko)}</strong>
          <span class="muted mono" style="font-size:11.5px; margin-left:6px">${esc(sp.map_name_ko)} 스폰 ${sp.total_points}곳${sp.truncated ? ` (상위 ${pts.length}곳 표시)` : ""}</span>
        </div>
        <div class="chip-row" style="gap:6px">
          <button type="button" class="btn btn-ghost btn-sm" id="btn-open-loot-item-detail">확률 상세</button>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-clear-loot-layer" style="color:var(--red)">레이어 끄기</button>
        </div>
      </div>
      ${hsBar}
    </div>
  `;

  return { dotsHtml: ptDots + hsDots, barHtml };
}

export function renderMapLootSearchBar(state, esc) {
  const results = state.mapLootSearchResults || [];
  const q = state.mapLootQuery || "";
  const chips = results.length
    ? `<div class="chip-row" style="gap:5px; flex-wrap:wrap; margin-top:6px">
        ${results
          .slice(0, 10)
          .map(
            (r) => `
          <button type="button" class="chip ${state.mapLootItemId === r.item_id ? "active" : ""}" data-pick-loot-item="${esc(r.item_id)}" data-pick-loot-ko="${esc(r.name_ko)}" style="font-size:11.5px">
            ${esc(r.name_ko)}
            <span class="muted mono" style="margin-left:3px">${r.max_drop_chance_pct != null ? `${r.max_drop_chance_pct}%` : ""}${r.total_spots ? ` · ${r.total_spots}곳` : ""}</span>
          </button>`
          )
          .join("")}
      </div>`
    : "";

  return `
    <div style="margin-bottom:8px; padding:7px 9px; border-radius:8px; background:var(--bg-1); border:1px solid var(--border)">
      <div style="display:flex; gap:6px; align-items:center; flex-wrap:wrap">
        <span style="font-size:12px; font-weight:700; color:#FDE68A; white-space:nowrap">🎯 아이템 파밍 지도</span>
        <input id="inp-map-loot-q" class="text-input" value="${esc(q)}" placeholder="아이템 검색 (예: 사과, 밀가루, 삼베, 철, 꿀, 달걀...)" style="font-size:12px; flex:1; min-width:170px; padding:4px 8px" />
        <button type="button" class="btn btn-ghost btn-sm" id="btn-map-loot-search">검색</button>
        <button type="button" class="btn btn-ghost btn-sm" id="btn-map-import-loc-html" title="헝거 컴패니언 Ctrl+S HTML 추가">+ HTML 추가</button>
        <input type="file" id="inp-map-loc-html" accept=".html,.htm" style="display:none" />
      </div>
      ${chips}
    </div>
  `;
}

export function bindMapLootLayerEvents(root, ctx) {
  const { state, api, toast, renderView, openItemDrawer } = ctx;

  const runSearch = async () => {
    const inp = root.querySelector("#inp-map-loot-q");
    state.mapLootQuery = (inp?.value || "").trim();
    try {
      const res = await api.searchLocationItems({
        q: state.mapLootQuery,
        map_id: state.selectedMapId,
        limit: 12,
      });
      state.mapLootSearchResults = res.items || [];
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  };

  root.querySelector("#btn-map-loot-search")?.addEventListener("click", runSearch);
  root.querySelector("#inp-map-loot-q")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      runSearch();
    }
  });

  root.querySelectorAll("[data-pick-loot-item]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const iid = btn.dataset.pickLootItem;
      state.mapLootItemId = iid;
      state.mapLootItemLabel = btn.dataset.pickLootKo || iid;
      try {
        state.mapItemSpawns = await api.mapItemSpawns(state.selectedMapId, iid);
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  root.querySelector("#btn-clear-loot-layer")?.addEventListener("click", () => {
    state.mapLootItemId = "";
    state.mapLootItemLabel = "";
    state.mapItemSpawns = null;
    renderView();
  });

  root.querySelector("#btn-open-loot-item-detail")?.addEventListener("click", () => {
    if (state.mapLootItemId && openItemDrawer) {
      openItemDrawer(state.mapLootItemId);
    }
  });

  root.querySelectorAll("[data-loot-hotspot]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const idx = Number(btn.dataset.lootHotspot);
      const hs = state.mapItemSpawns?.hotspots?.[idx];
      if (!hs) return;
      try {
        const res = await api.saveTempMapBookmark({
          map_id: state.selectedMapId,
          nx: hs.nx,
          ny: hs.ny,
          label: `${state.mapItemSpawns.item_name_ko} H${hs.rank}`.slice(0, 22),
        });
        state.mapData = res.map || (await api.mapPins(state.selectedMapId));
        toast(`인게임 방향 HUD에 [${state.mapItemSpawns.item_name_ko} H${hs.rank}] 임시 핑을 추가했습니다!`);
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  const fileInp = root.querySelector("#inp-map-loc-html");
  root.querySelector("#btn-map-import-loc-html")?.addEventListener("click", () => fileInp?.click());
  fileInp?.addEventListener("change", async () => {
    const file = fileInp.files?.[0];
    if (!file) return;
    try {
      const htmlText = await file.text();
      const res = await api.importLocationHtml({ filename: file.name, html_text: htmlText });
      toast(res.message);
      const sr = await api.searchLocationItems({ q: state.mapLootQuery || "", map_id: state.selectedMapId, limit: 12 });
      state.mapLootSearchResults = sr.items || [];
      if (state.mapLootItemId) {
        state.mapItemSpawns = await api.mapItemSpawns(state.selectedMapId, state.mapLootItemId);
      }
      renderView();
    } catch (err) {
      toast(err.message, "err");
    } finally {
      fileInp.value = "";
    }
  });
}
