/* ==================== v4.4.0: Multi-Item Cumulative Node Layers, Batch Pinning & Floor-Aware Drop Locations ==================== */

const LOOT_LAYER_PALETTE = [
  "#FBBF24",
  "#2DD4BF",
  "#38BDF8",
  "#F472B6",
  "#C084FC",
  "#A3E635",
  "#FB923C",
  "#FB7185",
];

function probColor(pct, sourceKind) {
  if (sourceKind === "key_spawn") return "#FBBF24";
  if (sourceKind === "gathering") return "#2DD4BF";
  if (sourceKind === "loose") return "#38BDF8";
  if (pct == null) return "#94A3B8";
  if (pct >= 18) return "#53F291";
  if (pct >= 6) return "#FBBF24";
  if (pct >= 1.5) return "#FB923C";
  return "#C084FC";
}

function shortFloorBadge(floorId) {
  if (!floorId || floorId === "surface") return "";
  if (floorId.includes("upper")) return "상층";
  if (floorId.includes("middle")) return "중층";
  if (floorId.includes("lower")) return "하층";
  return "던전";
}

export function ensureMultiNodeState(state) {
  if (!Array.isArray(state.mapLootLayers)) {
    state.mapLootLayers = [];
  }
  if (!Array.isArray(state.selectedMapNodes)) {
    state.selectedMapNodes = [];
  }
}

export function toggleSelectedMapNode(state, node) {
  ensureMultiNodeState(state);
  const idx = state.selectedMapNodes.findIndex((n) => n.key === node.key);
  if (idx >= 0) {
    state.selectedMapNodes.splice(idx, 1);
    return false;
  }
  state.selectedMapNodes.push(node);
  return true;
}

export async function addOrRefreshLootLayer(state, api, itemId, labelHint = "") {
  ensureMultiNodeState(state);
  const mid = state.selectedMapId;
  const sp = await api.mapItemSpawns(mid, itemId);
  const existing = state.mapLootLayers.find((l) => l.item_id === itemId);
  if (existing) {
    existing.spawnsData = sp;
    existing.map_id = mid;
    existing.visible = true;
    if (sp?.item_name_ko) existing.name_ko = sp.item_name_ko;
    return existing;
  }
  const usedCols = new Set(state.mapLootLayers.map((l) => l.color));
  const color =
    LOOT_LAYER_PALETTE.find((c) => !usedCols.has(c)) ||
    LOOT_LAYER_PALETTE[state.mapLootLayers.length % LOOT_LAYER_PALETTE.length];
  const entry = {
    item_id: itemId,
    name_ko: sp?.item_name_ko || sp?.item_ko || labelHint || itemId,
    color,
    visible: true,
    map_id: mid,
    spawnsData: sp,
  };
  state.mapLootLayers.push(entry);
  return entry;
}

export async function refreshAllLootLayersForMap(state, api) {
  ensureMultiNodeState(state);
  const mid = state.selectedMapId;
  if (!state.mapLootLayers.length) return;
  await Promise.all(
    state.mapLootLayers.map(async (layer) => {
      try {
        const sp = await api.mapItemSpawns(mid, layer.item_id);
        layer.spawnsData = sp;
        layer.map_id = mid;
        if (sp?.item_name_ko) layer.name_ko = sp.item_name_ko;
      } catch (_) {}
    })
  );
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
                : s.odds_label || s.source_kind_ko || s.source_kind;
            const profBadge = s.req_profession_ko
              ? `<span class="badge badge-neutral" style="color:#2DD4BF">${esc(s.req_profession_ko)} Lv.${s.req_level || 1}</span>`
              : "";
            const rollsBadge = s.rolls_label ? `<span class="badge badge-neutral mono">${esc(s.rolls_label)}</span>` : "";
            const mapSummary = Object.entries(s.maps || {})
              .map(([mid, cnt]) => {
                const nm =
                  mid === "jacques_bridge"
                    ? "자크"
                    : mid === "sarlat_farm"
                      ? "사를라"
                      : mid === "sombre_forest"
                        ? "어두운숲"
                        : mid;
                return `${nm} ${cnt}`;
              })
              .join(" · ");
            return `
              <div style="padding:7px 9px; border-radius:7px; background:var(--bg-1); border:1px solid var(--border); font-size:12px">
                <div class="row-between" style="gap:6px">
                  <div style="min-width:0">
                    <strong>${esc(s.source_name_ko)}</strong>
                    <span class="muted" style="font-size:11px; margin-left:4px">${esc(s.source_kind_ko || s.source_kind)}</span>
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
              ? `<button type="button" class="btn btn-primary btn-sm" data-jump-item-map="${esc(loc.best_map_id)}">지도에 추가</button>`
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
      await addOrRefreshLootLayer(state, api, item.id, item.ko).catch(() => {});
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

export function renderMapItemSpawnsOverlay(state, esc, invScale, activeFloorId = "surface") {
  ensureMultiNodeState(state);
  const layers = state.mapLootLayers.filter((l) => l.spawnsData && l.map_id === state.selectedMapId);
  const pickedKeys = new Set(
    state.selectedMapNodes.filter((n) => n.map_id === state.selectedMapId).map((n) => n.key)
  );

  let ptDots = "";
  let hsDots = "";
  let totalAllHotspots = 0;

  for (let li = 0; li < layers.length; li++) {
    const layer = layers[li];
    if (!layer.visible) continue;
    const sp = layer.spawnsData;
    const pts = sp.points || [];
    const hotspots = sp.hotspots || [];
    totalAllHotspots += hotspots.length;

    ptDots += pts
      .map((p, idx) => {
        const ptFloor = p.floor_id || "surface";
        const floorMismatch = activeFloorId !== "surface" && ptFloor !== activeFloorId;
        const offSurface = activeFloorId === "surface" && ptFloor !== "surface";
        const col = layer.color;
        const flTag = shortFloorBadge(ptFloor);
        const pctStr =
          p.drop_chance_pct != null
            ? `${p.drop_chance_pct}%`
            : p.odds_label || p.source_kind_ko || p.source_kind;
        const nodeKey = `loot:${layer.item_id}:${p.point_id || idx}`;
        const isPicked = pickedKeys.has(nodeKey);
        const tip = `[${layer.name_ko}${flTag ? ` · ${flTag}` : ""}] ${p.source_name_ko} · ${pctStr}${
          p.spawn_chance_pct != null ? ` · 스폰 ${p.spawn_chance_pct}%` : ""
        } (클릭: 다중 선택 바구니 토글)`;
        const opacity = isPicked ? 1 : floorMismatch ? 0.22 : offSurface ? 0.55 : 0.94;
        const size = p.source_kind === "key_spawn" ? 15 : 11;
        return `
          <button
            type="button"
            class="map-loot-spawn-dot ${isPicked ? "is-picked" : ""}"
            data-toggle-loot-node="${esc(nodeKey)}"
            data-node-layer-idx="${li}"
            data-node-pt-idx="${idx}"
            title="${esc(tip)}"
            style="position:absolute; left:${(p.nx * 100).toFixed(2)}%; top:${(p.ny * 100).toFixed(2)}%; width:${size}px; height:${size}px; padding:0; border-radius:${p.source_kind === "key_spawn" ? "4px" : "50%"}; background:${col}; border:1.5px solid #091217; box-shadow:0 0 6px ${col}aa; opacity:${opacity}; transform:translate(-50%,-50%) scale(${invScale.toFixed(3)}); z-index:${isPicked ? 20 : 11}; cursor:pointer"
          ></button>
        `;
      })
      .join("");

    hsDots += hotspots
      .map((h, hIdx) => {
        const hsFloor = h.floor_id || "surface";
        const flTag = shortFloorBadge(hsFloor);
        const nodeKey = `hs:${layer.item_id}:${h.rank}`;
        const isPicked = pickedKeys.has(nodeKey);
        const shortNm = layer.name_ko.slice(0, 5);
        return `
        <button
          type="button"
          class="${isPicked ? "is-picked" : ""}"
          data-toggle-hs-node="${esc(nodeKey)}"
          data-hs-layer-idx="${li}"
          data-hs-idx="${hIdx}"
          title="[${esc(layer.name_ko)}${flTag ? ` · ${flTag}` : ""}] ${esc(h.label_ko)} (${esc(h.sources_summary)}) — 클릭해 선택 바구니에 담거나, 더블클릭으로 즉시 핑 추가"
          style="position:absolute; left:${(h.nx * 100).toFixed(2)}%; top:${(h.ny * 100).toFixed(2)}%; padding:2px 6px; border-radius:999px; font-size:10px; font-weight:800; color:#091217; background:${layer.color}; border:2px solid ${isPicked ? "#53F291" : "#FFFBEB"}; box-shadow:0 0 10px ${layer.color}bb; transform:translate(-50%,-50%) scale(${invScale.toFixed(3)}); z-index:${isPicked ? 21 : 15}; cursor:pointer; white-space:nowrap"
        >${isPicked ? "✓ " : ""}${esc(shortNm)} H${h.rank}×${h.count}</button>
      `;
      })
      .join("");
  }

  const activeMapPicked = state.selectedMapNodes.filter((n) => n.map_id === state.selectedMapId);
  const optRes =
    state.optimizedRoute && state.optimizedRoute.map_id === state.selectedMapId
      ? state.optimizedRoute
      : null;
  const optSummaryHtml = optRes
    ? `<div style="margin-top:6px; padding:5px 8px; border-radius:6px; background:rgba(56,189,248,0.09); border:1px solid rgba(56,189,248,0.38); font-size:11.5px; color:#BAE6FD">
        🧭 <strong>최단 동선 적용됨:</strong> ${optRes.ordered_nodes?.length || 0}곳 · 총 <strong style="color:#53F291">${optRes.total_meters}m</strong>
        ${optRes.saved_meters > 0 ? `(${optRes.saved_meters}m 단축)` : ""} · 층 이동 ${optRes.floor_transitions ?? 0}회
        ${optRes.recommended_extract ? ` · 추천 탈출구: <strong>${esc(optRes.recommended_extract.label)} (${optRes.recommended_extract.leg_meters}m)</strong>` : ""}
      </div>`
    : "";
  const basketHtml = activeMapPicked.length || optRes
    ? `
      <div class="map-batch-basket">
        ${
          activeMapPicked.length
            ? `<div class="row-between" style="gap:6px; flex-wrap:wrap; margin-bottom:6px">
                <strong style="color:#53F291; font-size:12.5px">🧺 다중 선택 노드 (${activeMapPicked.length}곳 선택됨 · 지도 점을 계속 클릭해 연속 추가)</strong>
                <div class="chip-row" style="gap:5px; flex-wrap:wrap">
                  <button type="button" class="btn btn-primary btn-sm" id="btn-optimize-route-apply" title="층 이동·던전 입구·최단 탈출구까지 자동 정렬해 HUD 경유지 ①→②→③로 즉시 반영">🧭 최단 동선 최적화 → HUD 핑</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-batch-pin-temp" style="border-color:rgba(83,242,145,0.5); color:#53F291">◈ 선택 순서대로 HUD 핑</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-batch-pin-perm" style="border-color:rgba(56,189,248,0.55); color:#7DD3FC">★ 영구 북마크 저장</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-copy-squad-route" title="로그인·서버 없이 1줄 텍스트 코드(PA-ROUTE)로 파티원과 루트 공유">🔗 스쿼드 공유 코드</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-clear-node-basket" style="color:var(--red)">선택 해제</button>
                </div>
              </div>
              <div class="chip-row" style="gap:5px; flex-wrap:wrap">
                ${activeMapPicked
                  .map(
                    (n) => `
                    <span class="chip" style="padding:2px 7px; font-size:11px; border-color:${esc(n.color || "#53F291")}88">
                      <span style="display:inline-block; width:7px; height:7px; border-radius:50%; background:${esc(n.color || "#53F291")}; margin-right:4px"></span>
                      ${esc(n.label)}
                      <button type="button" data-remove-basket-key="${esc(n.key)}" style="background:none; border:none; color:var(--text-2); cursor:pointer; margin-left:4px; padding:0">×</button>
                    </span>`
                  )
                  .join("")}
              </div>`
            : ""
        }
        ${optSummaryHtml}
      </div>
    `
    : "";

  const layersBarHtml = layers.length
    ? `
      <div class="panel" style="margin-bottom:10px; padding:9px 11px; border-color:rgba(251,191,36,0.42); background:rgba(251,191,36,0.06)">
        <div class="row-between" style="gap:6px; flex-wrap:wrap; margin-bottom:7px">
          <div>
            <strong style="color:#FDE68A; font-size:12.5px">🎯 누적 표시 중인 파밍 아이템 (${layers.length}종)</strong>
            <span class="muted" style="font-size:11px; margin-left:6px">검색해서 계속 추가 가능 · 지도 점/H배지 클릭 시 다중 선택</span>
          </div>
          <div class="chip-row" style="gap:5px; flex-wrap:wrap">
            ${
              totalAllHotspots > 0
                ? `<button type="button" class="btn btn-primary btn-sm" id="btn-batch-all-hotspots">⚡ 전체 핫스팟 일괄 핑 (${totalAllHotspots}곳)</button>`
                : ""
            }
            <button type="button" class="btn btn-ghost btn-sm" id="btn-clear-all-loot-layers" style="color:var(--red)">모두 지우기</button>
          </div>
        </div>
        <div class="chip-row" style="gap:6px; flex-wrap:wrap">
          ${layers
            .map((l, idx) => {
              const cnt = l.spawnsData?.total_points ?? 0;
              const hsCnt = l.spawnsData?.hotspots?.length ?? 0;
              return `
                <div style="display:inline-flex; align-items:center; gap:5px; padding:3px 7px; border-radius:8px; background:var(--bg-1); border:1px solid ${l.color}${l.visible ? "aa" : "33"}; opacity:${l.visible ? "1" : "0.52"}; font-size:11.5px">
                  <button type="button" data-toggle-loot-vis="${idx}" title="표시/숨김 토글" style="background:none; border:none; padding:0; cursor:pointer; color:${l.color}; font-weight:800">● ${esc(l.name_ko)}</button>
                  <span class="muted mono" style="font-size:10.5px">${cnt}곳</span>
                  ${
                    hsCnt > 0
                      ? `<button type="button" class="btn btn-ghost btn-sm" data-select-layer-hs="${idx}" title="이 아이템 핫스팟 ${hsCnt}곳 모두 바구니에 담기" style="padding:1px 5px; font-size:10.5px; color:${l.color}">+H${hsCnt}</button>`
                      : ""
                  }
                  <button type="button" data-open-layer-detail="${esc(l.item_id)}" title="확률 상세" style="background:none; border:none; color:var(--text-2); cursor:pointer; padding:0 2px; font-size:11px">ℹ</button>
                  <button type="button" data-remove-loot-layer="${esc(l.item_id)}" title="레이어 제거" style="background:none; border:none; color:#FB7185; cursor:pointer; padding:0 2px; font-size:12px; font-weight:700">×</button>
                </div>
              `;
            })
            .join("")}
        </div>
      </div>
    `
    : "";

  return { dotsHtml: ptDots + hsDots, barHtml: layersBarHtml + basketHtml };
}

export function renderMapLootSearchBar(state, esc) {
  ensureMultiNodeState(state);
  const results = state.mapLootSearchResults || [];
  const q = state.mapLootQuery || "";
  const activeIds = new Set(state.mapLootLayers.map((l) => l.item_id));
  const colorById = new Map(state.mapLootLayers.map((l) => [l.item_id, l.color]));

  const chips = results.length
    ? `<div class="chip-row" style="gap:5px; flex-wrap:wrap; margin-top:6px; align-items:center">
        ${results
          .slice(0, 12)
          .map((r) => {
            const added = activeIds.has(r.item_id);
            const col = colorById.get(r.item_id) || "#53F291";
            const nameDisp = r.name_ko || r.ko || r.item_id;
            const spots = r.total_spots ?? r.spot_count ?? 0;
            return `
          <button
            type="button"
            class="chip ${added ? "active" : ""}"
            data-toggle-loot-item="${esc(r.item_id)}"
            data-toggle-loot-ko="${esc(nameDisp)}"
            style="font-size:11.5px; ${added ? `border-color:${col}; box-shadow:inset 0 0 0 1px ${col}66` : ""}"
            title="${added ? "클릭해 지도에서 제거" : "클릭해 기존 노드를 유지한 채 지도에 누적 추가"}"
          >
            <span style="color:${added ? col : "var(--green)"}; font-weight:800; margin-right:3px">${added ? "✓" : "+"}</span>
            ${esc(nameDisp)}
            <span class="muted mono" style="margin-left:3px">${r.max_drop_chance_pct != null ? `${r.max_drop_chance_pct}%` : ""}${spots ? ` · ${spots}곳` : ""}</span>
          </button>`;
          })
          .join("")}
        ${
          results.length >= 2
            ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-add-top-search-results" style="font-size:11px; border-color:rgba(83,242,145,0.45); color:#53F291">+ 상위 ${Math.min(3, results.length)}종 한번에 추가</button>`
            : ""
        }
      </div>`
    : "";

  return `
    <div style="margin-bottom:8px; padding:7px 9px; border-radius:8px; background:var(--bg-1); border:1px solid var(--border)">
      <div style="display:flex; gap:6px; align-items:center; flex-wrap:wrap">
        <span style="font-size:12px; font-weight:700; color:#FDE68A; white-space:nowrap">🎯 다중 아이템 파밍 노드</span>
        <input id="inp-map-loot-q" class="text-input" value="${esc(q)}" placeholder="아이템·열쇠 검색 후 연속 추가 (예: 주교의 묘실 열쇠, 사과, 마늘, 철...)" style="font-size:12px; flex:1; min-width:190px; padding:4px 8px" />
        <button type="button" class="btn btn-primary btn-sm" id="btn-map-loot-search">검색</button>
        <button type="button" class="btn btn-ghost btn-sm" id="btn-import-squad-route" title="파티원이 공유한 PA-ROUTE:v1:... 코드를 붙여넣어 선택 바구니에 합치기">📥 스쿼드 코드</button>
        <button type="button" class="btn btn-ghost btn-sm" id="btn-map-import-loc-html" title="헝거 컴패니언 Ctrl+S HTML 추가">+ HTML</button>
        <input type="file" id="inp-map-loc-html" accept=".html,.htm" style="display:none" />
      </div>
      ${chips}
    </div>
  `;
}

export function bindMapLootLayerEvents(root, ctx) {
  const { state, api, toast, renderView, openItemDrawer } = ctx;
  ensureMultiNodeState(state);

  const runSearch = async () => {
    const inp = root.querySelector("#inp-map-loot-q");
    state.mapLootQuery = (inp?.value || "").trim();
    try {
      const res = await api.searchLocationItems({
        q: state.mapLootQuery,
        map_id: state.selectedMapId,
        limit: 14,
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

  // Cumulative toggle add/remove on search result chips (never wipes previously added items!)
  root.querySelectorAll("[data-toggle-loot-item]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const iid = btn.dataset.toggleLootItem;
      const lbl = btn.dataset.toggleLootKo || iid;
      const idx = state.mapLootLayers.findIndex((l) => l.item_id === iid);
      if (idx >= 0) {
        state.mapLootLayers.splice(idx, 1);
        toast(`[${lbl}] 노드 레이어를 제거했습니다.`);
        renderView();
        return;
      }
      try {
        const layer = await addOrRefreshLootLayer(state, api, iid, lbl);
        state.mapLootItemId = iid;
        state.mapLootItemLabel = layer.name_ko;
        state.mapItemSpawns = layer.spawnsData;
        const cnt = layer.spawnsData?.total_points ?? 0;
        toast(`[${layer.name_ko}] ${cnt}곳을 지도에 누적 추가했습니다 (총 ${state.mapLootLayers.length}종 표시 중).`);
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  // Batch add top 3 search results at once!
  root.querySelector("#btn-add-top-search-results")?.addEventListener("click", async () => {
    const cands = (state.mapLootSearchResults || []).slice(0, 3);
    if (!cands.length) return;
    let added = 0;
    for (const r of cands) {
      if (!state.mapLootLayers.some((l) => l.item_id === r.item_id)) {
        try {
          await addOrRefreshLootLayer(state, api, r.item_id, r.name_ko || r.ko);
          added += 1;
        } catch (_) {}
      }
    }
    toast(`검색 상위 ${added}종 노드를 지도에 일괄 추가했습니다 (총 ${state.mapLootLayers.length}종).`);
    renderView();
  });

  // Active item layer controls
  root.querySelectorAll("[data-toggle-loot-vis]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.toggleLootVis);
      const layers = state.mapLootLayers.filter((l) => l.spawnsData && l.map_id === state.selectedMapId);
      if (layers[idx]) {
        layers[idx].visible = !layers[idx].visible;
        renderView();
      }
    });
  });

  root.querySelectorAll("[data-remove-loot-layer]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const iid = btn.dataset.removeLootLayer;
      state.mapLootLayers = state.mapLootLayers.filter((l) => l.item_id !== iid);
      renderView();
    });
  });

  root.querySelectorAll("[data-open-layer-detail]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const iid = btn.dataset.openLayerDetail;
      if (iid && openItemDrawer) openItemDrawer(iid);
    });
  });

  root.querySelectorAll("[data-select-layer-hs]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.selectLayerHs);
      const layers = state.mapLootLayers.filter((l) => l.spawnsData && l.map_id === state.selectedMapId);
      const l = layers[idx];
      if (!l?.spawnsData?.hotspots?.length) return;
      let added = 0;
      for (const h of l.spawnsData.hotspots) {
        const key = `hs:${l.item_id}:${h.rank}`;
        if (!state.selectedMapNodes.some((n) => n.key === key)) {
          state.selectedMapNodes.push({
            key,
            map_id: state.selectedMapId,
            floor_id: h.floor_id || "surface",
            nx: h.nx,
            ny: h.ny,
            label: `${l.name_ko} H${h.rank}`.slice(0, 22),
            category: "item",
            memo: `${h.sources_summary || ""} (${h.count}곳)`,
            color: l.color,
          });
          added += 1;
        }
      }
      toast(`[${l.name_ko}] 핫스팟 ${added}곳을 선택 바구니에 담았습니다.`);
      renderView();
    });
  });

  root.querySelector("#btn-clear-all-loot-layers")?.addEventListener("click", () => {
    state.mapLootLayers = [];
    state.mapLootItemId = "";
    state.mapLootItemLabel = "";
    state.mapItemSpawns = null;
    renderView();
  });

  // Batch pin ALL hotspots across ALL visible items in one click!
  root.querySelector("#btn-batch-all-hotspots")?.addEventListener("click", async () => {
    const layers = state.mapLootLayers.filter(
      (l) => l.visible && l.spawnsData && l.map_id === state.selectedMapId
    );
    const items = [];
    for (const l of layers) {
      for (const h of l.spawnsData.hotspots || []) {
        items.push({
          nx: h.nx,
          ny: h.ny,
          label: `${l.name_ko} H${h.rank}`.slice(0, 22),
        });
      }
    }
    if (!items.length) return;
    try {
      const res = await api.saveTempMapBookmarksBatch({
        map_id: state.selectedMapId,
        items,
      });
      state.mapData = res.map || (await api.mapPins(state.selectedMapId));
      toast(res.message || `핫스팟 ${res.added_count}곳을 HUD 임시 핑으로 일괄 추가했습니다!`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // Click individual spawn dot -> toggle in multi-node selection basket!
  root.querySelectorAll("[data-toggle-loot-node]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const key = btn.dataset.toggleLootNode;
      const li = Number(btn.dataset.nodeLayerIdx);
      const pi = Number(btn.dataset.nodePtIdx);
      const layers = state.mapLootLayers.filter((l) => l.spawnsData && l.map_id === state.selectedMapId);
      const l = layers[li];
      const p = l?.spawnsData?.points?.[pi];
      if (!l || !p) return;
      const flTag = shortFloorBadge(p.floor_id);
      const added = toggleSelectedMapNode(state, {
        key,
        map_id: state.selectedMapId,
        floor_id: p.floor_id || "surface",
        nx: p.nx,
        ny: p.ny,
        label: `${l.name_ko}${flTag ? `(${flTag})` : ""}`.slice(0, 22),
        category: p.source_kind === "key_spawn" ? "key" : "container",
        memo: `${p.source_name_ko} ${p.note_ko || ""}`.trim(),
        color: l.color,
      });
      toast(
        added
          ? `선택 바구니에 [${l.name_ko}] 노드 추가 (총 ${state.selectedMapNodes.length}곳)`
          : `[${l.name_ko}] 노드 선택 해제`
      );
      renderView();
    });
  });

  // Click hotspot badge -> toggle in multi-node selection basket (dblclick -> instant single HUD ping)
  root.querySelectorAll("[data-toggle-hs-node]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const key = btn.dataset.toggleHsNode;
      const li = Number(btn.dataset.hsLayerIdx);
      const hi = Number(btn.dataset.hsIdx);
      const layers = state.mapLootLayers.filter((l) => l.spawnsData && l.map_id === state.selectedMapId);
      const l = layers[li];
      const h = l?.spawnsData?.hotspots?.[hi];
      if (!l || !h) return;
      const added = toggleSelectedMapNode(state, {
        key,
        map_id: state.selectedMapId,
        floor_id: h.floor_id || "surface",
        nx: h.nx,
        ny: h.ny,
        label: `${l.name_ko} H${h.rank}`.slice(0, 22),
        category: "item",
        memo: `${h.sources_summary || ""} (${h.count}곳)`,
        color: l.color,
      });
      toast(
        added
          ? `선택 바구니에 [${l.name_ko} H${h.rank}] 추가 (총 ${state.selectedMapNodes.length}곳)`
          : `[${l.name_ko} H${h.rank}] 선택 해제`
      );
      renderView();
    });
  });

  // Basket actions
  root.querySelectorAll("[data-remove-basket-key]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.removeBasketKey;
      state.selectedMapNodes = state.selectedMapNodes.filter((n) => n.key !== k);
      renderView();
    });
  });

  root.querySelector("#btn-clear-node-basket")?.addEventListener("click", () => {
    state.selectedMapNodes = state.selectedMapNodes.filter((n) => n.map_id !== state.selectedMapId);
    state.optimizedRoute = null;
    renderView();
  });

  // Floor-Aware Multi-Node TSP Route Optimizer -> 1-click ordered HUD waypoints (`①→②→③→🏁탈출`)!
  root.querySelector("#btn-optimize-route-apply")?.addEventListener("click", async () => {
    const picked = state.selectedMapNodes.filter((n) => n.map_id === state.selectedMapId);
    if (!picked.length) return;
    try {
      const res = await api.optimizeMapRoute(state.selectedMapId, {
        nodes: picked.map((n) => ({
          label: n.label,
          nx: n.nx,
          ny: n.ny,
          floor_id: n.floor_id || "surface",
          kind: n.category || "node",
          color_hex: n.color || "#53F291",
          key: n.key,
        })),
        include_extract: true,
        apply_to_hud: true,
      });
      state.optimizedRoute = res;
      state.mapData = res.map || (await api.mapPins(state.selectedMapId));
      toast(res.message || "최단 파밍 동선으로 정렬해 HUD 임시 핑에 적용했습니다!");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // Zero-Server Offline Squad Route Share Code (`PA-ROUTE:v1:...`)
  root.querySelector("#btn-copy-squad-route")?.addEventListener("click", async () => {
    const picked = state.selectedMapNodes.filter((n) => n.map_id === state.selectedMapId);
    if (!picked.length) return;
    try {
      const compact = {
        v: 1,
        m: state.selectedMapId,
        n: picked.slice(0, 20).map((x) => [
          x.label.slice(0, 20),
          Math.round(x.nx * 10000) / 10000,
          Math.round(x.ny * 10000) / 10000,
          x.floor_id || "surface",
          x.category || "item",
        ]),
      };
      const bytes = new TextEncoder().encode(JSON.stringify(compact));
      let bin = "";
      bytes.forEach((b) => (bin += String.fromCharCode(b)));
      const b64 = btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
      const code = `PA-ROUTE:v1:${b64}`;
      await navigator.clipboard.writeText(code);
      toast(`스쿼드 공유 코드(${picked.length}곳)를 클립보드에 복사했습니다! 디스코드 등에 바로 붙여넣으세요.`);
    } catch (err) {
      toast(`코드 복사 실패: ${err.message}`, "err");
    }
  });

  root.querySelector("#btn-import-squad-route")?.addEventListener("click", () => {
    const raw = window.prompt("파티원이 공유한 PA-ROUTE:v1:... 코드를 붙여넣어 주세요:");
    if (!raw || !raw.trim()) return;
    try {
      const cleaned = raw.trim().replace(/^PA-ROUTE:v1:/i, "").replace(/-/g, "+").replace(/_/g, "/");
      const pad = cleaned.length % 4 ? "=".repeat(4 - (cleaned.length % 4)) : "";
      const bin = atob(cleaned + pad);
      const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
      const parsed = JSON.parse(new TextDecoder().decode(bytes));
      const targetMap = parsed.m || state.selectedMapId;
      const arr = Array.isArray(parsed.n) ? parsed.n : [];
      if (!arr.length) throw new Error("유효한 노드 좌표가 없습니다.");
      let added = 0;
      for (let i = 0; i < arr.length; i++) {
        const [lbl, nx, ny, fid, cat] = arr[i];
        if (typeof nx !== "number" || typeof ny !== "number") continue;
        const key = `sq:${targetMap}:${nx}:${ny}`;
        if (!state.selectedMapNodes.some((x) => x.key === key)) {
          state.selectedMapNodes.push({
            key,
            map_id: targetMap,
            floor_id: fid || "surface",
            nx,
            ny,
            label: `[스쿼드] ${String(lbl || "지점").slice(0, 16)}`,
            category: cat || "item",
            memo: "스쿼드 공유 루트",
            color: "#38BDF8",
          });
          added += 1;
        }
      }
      toast(`스쿼드 공유 노드 ${added}곳을 선택 바구니에 합쳤습니다! (최단 동선 최적화 바로 가능)`);
      renderView();
    } catch (err) {
      toast(`공유 코드 해석 실패: ${err.message}`, "err");
    }
  });

  root.querySelector("#btn-batch-pin-temp")?.addEventListener("click", async () => {
    const picked = state.selectedMapNodes.filter((n) => n.map_id === state.selectedMapId);
    if (!picked.length) return;
    try {
      const res = await api.saveTempMapBookmarksBatch({
        map_id: state.selectedMapId,
        items: picked.map((n) => ({ nx: n.nx, ny: n.ny, label: n.label })),
      });
      state.mapData = res.map || (await api.mapPins(state.selectedMapId));
      state.selectedMapNodes = state.selectedMapNodes.filter((n) => n.map_id !== state.selectedMapId);
      toast(res.message || `선택한 ${res.added_count}곳을 방향 HUD 임시 핑으로 일괄 추가했습니다!`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelector("#btn-batch-pin-perm")?.addEventListener("click", async () => {
    const picked = state.selectedMapNodes.filter((n) => n.map_id === state.selectedMapId);
    if (!picked.length) return;
    try {
      const res = await api.saveMapBookmarksBatch({
        map_id: state.selectedMapId,
        items: picked.map((n) => ({
          nx: n.nx,
          ny: n.ny,
          label: n.label,
          category: n.category || "item",
          memo: n.memo || "",
        })),
      });
      state.mapData = res.map || (await api.mapPins(state.selectedMapId));
      state.selectedMapNodes = state.selectedMapNodes.filter((n) => n.map_id !== state.selectedMapId);
      toast(res.message || `선택한 ${res.added_count}곳을 영구 북마크로 일괄 저장했습니다!`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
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
      const sr = await api.searchLocationItems({
        q: state.mapLootQuery || "",
        map_id: state.selectedMapId,
        limit: 14,
      });
      state.mapLootSearchResults = sr.items || [];
      await refreshAllLootLayersForMap(state, api);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    } finally {
      fileInp.value = "";
    }
  });
}
