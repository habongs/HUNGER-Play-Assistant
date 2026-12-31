/* ==================== TAB 3: 퀘스트 & 지도 (Story Chain Timeline + Interactive Zoom/Pan + Permanent Bookmarks) ==================== */
import {
  getLang,
  localizedItemName,
  localizedMapName,
  pickLangField,
  t,
} from "../i18n.js";
import {
  applyConfirmedBossRunState,
  bindMapLootLayerEvents,
  ensureMultiNodeState,
  isBossRunActiveInMapData,
  refreshAllLootLayersForMap,
  renderMapItemSpawnsOverlay,
  renderMapLootSearchBar,
  toggleSelectedMapNode,
} from "../item_locations_ui.js";
import { attachGridSplitResizer } from "../layout_resizer.js";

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

  ensureMultiNodeState(state);
  const hasMaps = state.health?.game?.capabilities?.maps !== false;
  const md = state.mapData;
  const pins = md?.pins || [];
  const bookmarks = md?.bookmarks || [];
  const tempBookmarks = md?.temp_bookmarks || [];
  const playerPos = md?.player_position || null;
  const floors = Array.isArray(md?.floors) && md.floors.length ? md.floors : [];
  const dungeonPins = Array.isArray(md?.dungeon_tactical_pins) ? md.dungeon_tactical_pins : [];
  const curLang = getLang();
  const floorFullName = (f) => {
    if (!f) return curLang === "en" ? "Surface" : curLang === "zh" ? "地面" : curLang === "ja" ? "地上" : "지상 (Surface)";
    if (!f.is_dungeon && curLang !== "ko") {
      return curLang === "en" ? "Surface" : curLang === "zh" ? "地面" : "地上";
    }
    return f.display_name || pickLangField(f, "name", curLang) || f.name_ko || f.floor_id;
  };
  const floorShortName = (f) => {
    if (!f || !f.is_dungeon) {
      return curLang === "en" ? "Surface" : curLang === "zh" ? "地面" : curLang === "ja" ? "地上" : "지상";
    }
    const base = f.display_name || pickLangField(f, "name", curLang) || f.name_ko || f.floor_id;
    return String(base).replace(new RegExp("\\s*\\([^)]*\\)\\s*", "g"), "").trim();
  };
  const dgPinName = (dp) => (dp ? dp.display_name || pickLangField(dp, "name", curLang) || dp.name_ko || dp.pin_id : "");
  const dgPinReqKey = (dp) => (dp ? dp.required_key || pickLangField(dp, "required_key", curLang) || dp.required_key_ko || "" : "");
  const dgPinNote = (dp) => (dp ? dp.note || pickLangField(dp, "note", curLang) || dp.note_ko || "" : "");

  if (!state.selectedFloorId || (floors.length && !floors.some((f) => f.floor_id === state.selectedFloorId))) {
    state.selectedFloorId = floors[0]?.floor_id || "surface";
  }
  const activeFloor = floors.find((f) => f.floor_id === state.selectedFloorId) || {
    floor_id: "surface",
    floor_idx: 0,
    zmask: 1,
    is_dungeon: false,
    name_ko: "지상 (Surface)",
  };
  if (!state.dungeonLayers) {
    state.dungeonLayers = {
      entrance: true,
      key_spawn: true,
      vault: true,
      boss_spawn: false,
      extraction: false,
      player_spawn: false,
      locked_door: false,
      locked_chest: false,
      loose_loot: false,
      trap: false,
      station: false,
      breakable: false,
      traversal: true,
      dungeon_quest: true,
      dungeon_loot: false,
    };
  }
  const bossRunActive = isBossRunActiveInMapData(md);
  state.dungeonLayers.boss_spawn = bossRunActive;
  const bmCats = md?.bookmark_categories || [
    { key: "bookmark", label: "내 핑 · 거점", color: "#FF4757", symbol: "★" },
    { key: "gathering", label: "채집 · 자원", color: "#2DD4BF", symbol: "❖" },
    { key: "extract", label: "탈출구", color: "#53F291", symbol: "▲" },
    { key: "container", label: "파밍 · 상자", color: "#FBBF24", symbol: "◆" },
    { key: "key", label: "열쇠 · 잠금", color: "#C084FC", symbol: "✦" },
    { key: "item", label: "주요 아이템 · 위험", color: "#FF6068", symbol: "▲" },
    { key: "quest", label: "퀘스트 지점", color: "#E2E8F0", symbol: "●" },
  ];

  // Persistent interactive zoom/pan state across re-renders
  if (!state.mapView) {
    state.mapView = { zoom: 1.0, tx: 0, ty: 0 };
  }
  if (!state.bmDraft) {
    state.bmDraft = { label: "", category: "bookmark", memo: "", shared: true, continuous: false };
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
  const selDungeonPin = state.selectedDungeonPinId
    ? dungeonPins.find((dp) => dp.pin_id === state.selectedDungeonPinId) || null
    : null;
  const selTemp = !selDungeonPin && state.selectedTempBookmarkId
    ? tempBookmarks.find((t) => t.temp_id === state.selectedTempBookmarkId) || null
    : null;
  const selBm = !selDungeonPin && !selTemp && state.selectedBookmarkId
    ? bookmarks.find((b) => b.bookmark_id === state.selectedBookmarkId) || null
    : null;
  const selPin = !selDungeonPin && !selTemp && !selBm ? pins[state.selectedPinIdx] || pins[0] || null : null;
  const hasAnyChain = state.quests.some((q) => Boolean(q.chain_group));
  const effFilter = !hasAnyChain && state.questFilter === "CHAIN" ? "ALL" : state.questFilter;

  const chainGroups = new Map();
  const activeRepeatables = [];
  const otherQuests = [];
  let activeDailyCount = 0;
  let activeWeeklyCount = 0;
  for (const q of state.quests) {
    const isActQ = ["in_progress", "pinned"].includes(q.state);
    const isDaily =
      q.cadence_code === "daily" || q.cadence === "일간" || String(q.key || "").startsWith("[일간]");
    const isWeeklyOrMonthly =
      q.cadence_code === "weekly" ||
      q.cadence_code === "monthly" ||
      q.cadence === "주간" ||
      q.cadence === "월간" ||
      String(q.key || "").startsWith("[주간]") ||
      String(q.key || "").startsWith("[월간]");
    if (isActQ && isDaily) activeDailyCount += 1;
    if (isActQ && isWeeklyOrMonthly) activeWeeklyCount += 1;

    if (effFilter === "ACTIVE" && !isActQ) continue;
    if (q.chain_group) {
      if (!chainGroups.has(q.chain_group)) {
        chainGroups.set(q.chain_group, { label: q.chain_group_label || q.giver, rows: [] });
      }
      chainGroups.get(q.chain_group).rows.push(q);
    } else if (effFilter === "CHAIN") {
      // Even in Story Chain view, ALWAYS surface active daily/weekly/exploration quests at top so expired dailies never hide!
      if (isActQ) activeRepeatables.push(q);
    } else {
      otherQuests.push(q);
    }
  }

  const renderQuestRow = (q) => {
    const isAct = q.state === "in_progress" || q.state === "pinned";
    const isDone = q.state === "completed";
    const isRep =
      ["daily", "weekly", "monthly", "repeatable"].includes(q.cadence_code || "") ||
      q.cadence === "일간" ||
      q.cadence === "주간" ||
      q.cadence === "월간" ||
      String(q.key || "").startsWith("[일간]") ||
      String(q.key || "").startsWith("[주간]") ||
      String(q.key || "").startsWith("[월간]");
    const cadRaw = q.cadence_code !== "story" && q.cadence && q.cadence !== "메인" && q.cadence !== "미분류" ? q.cadence : "";
    const cadLabel = cadRaw ? (q.cadence_display || cadRaw) : "";
    const cadBadge = cadLabel
      ? `<span class="badge ${isRep ? "badge-valuable" : "badge-neutral"}">${esc(cadLabel)}</span>`
      : "";
    const opts = QUEST_STATUS_OPTIONS.map(
      ([v, l]) => `<option value="${v}" ${q.state === v ? "selected" : ""}>${l}</option>`
    ).join("");
    const stepTag = q.chain_order ? `<span class="badge badge-neutral mono">#${q.chain_order}</span>` : "";
    const infTag = q.inferred_completed ? `<span class="badge badge-essential">선행 자동 완료</span>` : "";
    const titleDisp = pickLangField(q, "title", curLang) || q.title || q.title_ko_patch || q.key.split(" · ").slice(-1)[0];
    const compDisp =
      curLang === "ko" && q.title_ko_companion && q.title_ko_companion !== titleDisp
        ? ` (${q.title_ko_companion})`
        : "";
    const giverDisp = q.giver_display || pickLangField(q, "giver", curLang) || q.giver || "";
    const summaryDisp = pickLangField(q, "summary", curLang) || q.summary || "";
    const tipDisp = (curLang === "ko" ? q.tip_ko || q.tip : q.tip || "") || "";
    return `
      <div class="chain-step-row ${isAct ? "is-active" : isDone ? "is-done" : ""}">
        <div style="min-width:0; flex:1">
          <div class="chip-row" style="gap:6px; align-items:center; flex-wrap:wrap">
            ${stepTag}
            ${cadBadge}
            <strong style="font-size:13px" data-no-i18n="1">${esc(titleDisp)}${esc(compDisp)}</strong>
            ${giverDisp ? `<span class="muted" style="font-size:11.5px" data-no-i18n="1">· ${esc(giverDisp)}</span>` : ""}
            ${infTag}
          </div>
          ${
            q.requirements?.length
              ? `<div class="muted" style="font-size:11.5px; margin-top:2px">${q.requirements
                  .map((r) => {
                    const rName = localizedItemName(r, curLang) || "미확인 재료";
                    return `<span data-no-i18n="1">${esc(rName)} ×${r.required_qty ?? "?"}</span>`;
                  })
                  .join(" · ")}</div>`
              : ""
          }
          ${
            isAct && summaryDisp
              ? `<div class="muted" style="font-size:11.5px; margin-top:3px; color:var(--text-1)" data-no-i18n="1">${esc(summaryDisp)}</div>`
              : ""
          }
          ${
            tipDisp && !isDone
              ? `<div style="font-size:11.5px; line-height:1.4; margin-top:4px; color:#FDE68A; background:rgba(251,191,36,0.08); border-left:2px solid #FBBF24; padding:4px 7px; border-radius:4px" data-no-i18n="1">💡 ${esc(tipDisp)}</div>`
              : ""
          }
        </div>
        <div class="chip-row" style="gap:5px; align-items:center; flex-shrink:0">
          ${
            isAct
              ? `<button type="button" class="btn btn-ghost btn-sm" data-reset-quest="${esc(q.key)}" title="이 퀘스트 진행 해제·초기화 (다음 F5 스캔 시 자동 재인식 가능)" style="padding:3px 7px; font-size:11.5px; color:#FB7185">✕ 해제</button>`
              : ""
          }
          <select class="select-input" style="width:112px; padding:3px 6px; font-size:12px" data-quest-state="${esc(q.key)}">
            ${opts}
          </select>
        </div>
      </div>
    `;
  };

  let leftHtml = "";
  if (activeRepeatables.length) {
    leftHtml += `
      <div class="chain-group-box" style="border-color:rgba(56,189,248,0.35)">
        <div class="row-between" style="gap:6px; flex-wrap:wrap">
          <strong>진행 중인 일간 · 주간 · 탐험 의뢰 (${activeRepeatables.length})</strong>
          <div class="chip-row" style="gap:6px">
            ${
              activeDailyCount > 0
                ? `<button type="button" class="btn btn-ghost btn-sm" data-reset-cadence="daily" style="color:#FB7185; border-color:rgba(251,113,133,0.45)">🔄 일퀘 전체 리셋 (${activeDailyCount})</button>`
                : ""
            }
            ${
              activeWeeklyCount > 0
                ? `<button type="button" class="btn btn-ghost btn-sm" data-reset-cadence="weekly" style="color:#FBBF24; border-color:rgba(251,191,36,0.4)">주간/월간 리셋 (${activeWeeklyCount})</button>`
                : ""
            }
          </div>
        </div>
        ${activeRepeatables.map(renderQuestRow).join("")}
      </div>
    `;
  }
  for (const [, grp] of chainGroups) {
    grp.rows.sort((a, b) => (a.chain_order || 999) - (b.chain_order || 999));
    const visible = state.showPassedChain
      ? grp.rows
      : grp.rows.filter((r) => r.state !== "completed" && r.state !== "excluded");
    const hiddenCount = grp.rows.length - visible.length;
    if (!visible.length && !state.showPassedChain) continue;
    const isActionableState = (s) =>
      ["in_progress", "pinned", "satisfied", "ready_to_turn_in"].includes(s);
    const activeInGroup = visible.filter((r) => isActionableState(r.state));
    const primaryRows = state.showPassedChain
      ? visible
      : activeInGroup.length > 0
        ? activeInGroup
        : visible.slice(0, 1);
    const primaryKeys = new Set(primaryRows.map((r) => r.key));
    const deferredRows = state.showPassedChain
      ? []
      : visible.filter((r) => !primaryKeys.has(r.key));
    leftHtml += `
      <div class="chain-group-box">
        <div class="row-between">
          <strong>${esc(grp.label)}</strong>
          <span class="muted" style="font-size:11.5px">${
            hiddenCount > 0 ? `완료/선행 ${hiddenCount}개 숨김` : `총 ${grp.rows.length}단계`
          }</span>
        </div>
        ${primaryRows.map(renderQuestRow).join("")}
        ${
          deferredRows.length > 0
            ? `<details style="margin-top:6px">
                 <summary class="muted" style="cursor:pointer; user-select:none; font-size:11.8px; padding:3px 2px">
                   후속 스토리 체인 ${deferredRows.length}단계 펼쳐 보기
                 </summary>
                 <div style="margin-top:6px; display:flex; flex-direction:column; gap:6px">
                   ${deferredRows.map(renderQuestRow).join("")}
                 </div>
               </details>`
            : ""
        }
      </div>
    `;
  }
  if (otherQuests.length) {
    const actOthers = otherQuests.filter((q) => ["in_progress", "pinned"].includes(q.state));
    const headOthers = actOthers.length ? actOthers : otherQuests.slice(0, 4);
    const headOtherKeys = new Set(headOthers.map((q) => q.key));
    const restOthers = otherQuests.filter((q) => !headOtherKeys.has(q.key)).slice(0, 40);
    leftHtml += `
      <div class="chain-group-box">
        <strong>반복 · 기타 퀘스트 (${otherQuests.length})</strong>
        ${headOthers.map(renderQuestRow).join("")}
        ${
          restOthers.length > 0
            ? `<details style="margin-top:6px">
                 <summary class="muted" style="cursor:pointer; user-select:none; font-size:11.8px; padding:3px 2px">
                   미수락 반복 · 탐험 의뢰 ${restOthers.length}건 펼쳐 보기
                 </summary>
                 <div style="margin-top:6px; display:flex; flex-direction:column; gap:6px">
                   ${restOthers.map(renderQuestRow).join("")}
                 </div>
               </details>`
            : ""
        }
      </div>
    `;
  }
  if (!leftHtml) {
    leftHtml = `<div class="empty-state">표시할 퀘스트가 없습니다. 상단 <kbd>F5 퀘스트 동기화</kbd>를 눌러 주세요.</div>`;
  }

  const mapTabs = [
    ["jacques_bridge", localizedMapName("jacques_bridge", "자크 다리", "Jacques Bridge", curLang)],
    ["sarlat_farm", localizedMapName("sarlat_farm", "사를라 농장", "Sarlat Farm", curLang)],
    ["sombre_forest", localizedMapName("sombre_forest", "어두운 숲", "Sombre Forest", curLang)],
  ];

  // Counter-scale pins cleanly via single CSS variable `--map-pin-scale` on `#map-zoom-stage` (O(1) DOM updates during pan/zoom!)
  const invScale = 1 / Math.max(1, Math.pow(mv.zoom, 0.65));
  const showSurfacePinsHere = !activeFloor.is_dungeon || Boolean(state.showSurfacePinsOnDungeon);
  const pinDots = showSurfacePinsHere
    ? pins
        .map((p, idx) => {
          const isPing = p.pin_kind === "ping" || p.status === "user_bookmark";
          const isRep =
            !isPing &&
            (Boolean(p.is_repeatable) ||
              p.pin_kind === "repeatable" ||
              ["daily", "weekly", "monthly", "repeatable"].includes(p.cadence_code || "") ||
              ["일일", "일간", "주간", "월간", "반복"].includes(p.cadence || ""));
          const kindCls = isPing ? "pin-ping" : isRep ? "pin-repeatable" : "pin-story";
          const calCls = !isPing && p.precision === "user_bookmark" ? "pin-user" : "";
          const cadTag = isPing
            ? (curLang === "en" ? "[My Ping] " : curLang === "zh" ? "[我的标记] " : curLang === "ja" ? "[マイピン] " : "[내 핑] ")
            : isRep
              ? `[${p.cadence_display || (p.cadence && p.cadence !== "탐험" ? p.cadence : curLang === "en" ? "Repeatable" : curLang === "zh" ? "循环" : curLang === "ja" ? "反復" : "반복")}] `
              : (curLang === "en" ? "[Story] " : curLang === "zh" ? "[主线] " : curLang === "ja" ? "[ストーリー] " : "[스토리] ");
          const isSel = !selBm && idx === state.selectedPinIdx;
          const dimOp = activeFloor.is_dungeon ? "opacity:0.42;" : !p.is_active ? "opacity:0.84;" : "";
          const pTitle = p.title || pickLangField(p, "title", curLang) || p.title_ko || "";
          const pLandmark = p.landmark || pickLangField(p, "landmark", curLang) || p.landmark_ko || "";
          return `
            <button
              type="button"
              class="map-pin-dot ${kindCls} ${calCls} ${isSel ? "selected" : ""}"
              style="left:${(p.nx * 100).toFixed(2)}%; top:${(p.ny * 100).toFixed(2)}%; ${dimOp} transform:translate(-50%,-50%) scale(var(--map-pin-scale, 1))"
              data-pin-idx="${idx}"
              title="${esc(cadTag + pTitle)} — ${esc(pLandmark)}"
            >${idx + 1}</button>
          `;
        })
        .join("")
    : "";

  const bookmarkDots = bookmarks
    .map((bm) => {
      const isSel = selBm && selBm.bookmark_id === bm.bookmark_id;
      return `
        <button
          type="button"
          class="map-bookmark-dot ${isSel ? "selected" : ""}"
          style="left:${(bm.nx * 100).toFixed(2)}%; top:${(bm.ny * 100).toFixed(2)}%; --bm-color:${esc(bm.color_hex)}; transform:translate(-50%,-50%) scale(var(--map-pin-scale, 1))"
          data-bm-id="${bm.bookmark_id}"
          title="${esc(bm.symbol)} ${esc(bm.label)} (${esc(bm.category_label)} · ${esc(bm.bearing_ko)} ${bm.bearing_deg}°)"
        >${esc(bm.symbol)}</button>
      `;
    })
    .join("");

  const activeFloorZmask = activeFloor.zmask || 1;
  const mfFloorPins = mfAllPins.filter((p) => {
    const z = p.zlayers || 1;
    return (z & activeFloorZmask) !== 0;
  });

  const mfPinDots = mfIntel?.has_map_data
    ? mfLayerDefs
        .filter((ld) => state.mfMapLayers[ld.key])
        .flatMap((ld) =>
          mfFloorPins
            .filter(ld.match)
            .slice(0, ld.key === "gathering" ? 180 : 250)
            .map(
              (p) => `
              <button
                type="button"
                class="map-mf-dot"
                style="left:${(p.nx * 100).toFixed(2)}%; top:${(p.ny * 100).toFixed(2)}%; --mf-color:${ld.color}; transform:translate(-50%,-50%) scale(var(--map-pin-scale, 1))"
                title="[MetaForge ${esc(ld.label)} · ${esc(floorFullName(activeFloor))}] ${esc(p.name)}${p.sub_name && p.sub_name !== p.name ? ` · ${esc(p.sub_name)}` : ""}"
              >${ld.symbol}</button>`
            )
        )
        .join("")
    : "";

  const mfLayerBar = mfIntel?.has_map_data
    ? `
      <div class="chip-row" style="gap:5px; margin-bottom:8px; align-items:center; flex-wrap:wrap">
        <span class="muted" style="font-size:11px">MetaForge 레이어 (${esc(floorFullName(activeFloor))}):</span>
        ${mfLayerDefs
          .map((ld) => {
            const cnt = mfFloorPins.filter(ld.match).length;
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

  // Dungeon & Tactical Multi-Floor Pins (Entrances, Internal Key Spawns, Vaults, Boss Spawns, Lifts, Dungeon Quests)
  const dgCatDefs = [
    { key: "boss_spawn", label: "보스 스폰", symbol: "💀", color: "#FF5A6E" },
    { key: "extraction", label: "탈출구", symbol: "▲", color: "#53F291" },
    { key: "player_spawn", label: "시작 스폰", symbol: "◎", color: "#60A5FA" },
    { key: "entrance", label: "입구", symbol: "🚪", color: "#10B981" },
    { key: "key_spawn", label: "열쇠 스폰", symbol: "🔑", color: "#FBBF24" },
    { key: "vault", label: "전설 금고", symbol: "👑", color: "#EF4444" },
    { key: "locked_door", label: "잠금문", symbol: "🔒", color: "#C084FC" },
    { key: "locked_chest", label: "열쇠 금고·무기고", symbol: "🗝", color: "#F59E0B" },
    { key: "loose_loot", label: "바닥 도안·전리품", symbol: "✦", color: "#38BDF8" },
    { key: "trap", label: "위험 함정", symbol: "⚠", color: "#FB7185" },
    { key: "station", label: "모닥불", symbol: "🔥", color: "#FB923C" },
    { key: "breakable", label: "파괴 지름길", symbol: "🪓", color: "#A3E635" },
    { key: "traversal", label: "층 이동", symbol: "⇅", color: "#38BDF8" },
    { key: "dungeon_quest", label: "특수·퀘스트", symbol: "📜", color: "#A78BFA" },
    { key: "dungeon_loot", label: "던전 상자", symbol: "📦", color: "#F59E0B" },
  ];
  const floorDungeonPins = dungeonPins.filter((dp) => dp.floor_id === activeFloor.floor_id);
  const floorBossPins = floorDungeonPins.filter((dp) => dp.kind === "boss_spawn");
  const pickedNodeKeys = new Set(
    (state.selectedMapNodes || []).filter((n) => n.map_id === state.selectedMapId).map((n) => n.key)
  );
  const dungeonPinDots = floorDungeonPins
    .filter((dp) => Boolean(state.dungeonLayers[dp.kind]))
    .map((dp) => {
      const def = dgCatDefs.find((c) => c.key === dp.kind) || { symbol: "◆", color: "#FBBF24" };
      const isSel = selDungeonPin && selDungeonPin.pin_id === dp.pin_id;
      const isPicked = pickedNodeKeys.has(`dg:${dp.pin_id}`);
      const dpDisp = dgPinName(dp);
      const dpKey = dgPinReqKey(dp);
      return `
        <button
          type="button"
          class="map-dungeon-pin kind-${esc(dp.kind)} ${isSel ? "selected" : ""} ${isPicked ? "is-picked" : ""}"
          data-dg-pin-id="${esc(dp.pin_id)}"
          style="left:${(dp.nx * 100).toFixed(2)}%; top:${(dp.ny * 100).toFixed(2)}%; --dg-col:${def.color}; transform:translate(-50%,-50%) scale(var(--map-pin-scale, 1))"
          title="[${esc(floorFullName(activeFloor))}] ${esc(dpDisp)}${dpKey ? ` · ${esc(dpKey)}` : ""}"
        >${def.symbol}</button>
      `;
    })
    .join("");

  const floorSwitchBarHtml = floors.length > 1
    ? `
      <div class="map-floor-tabs-bar" style="margin-bottom:8px">
        <span style="font-size:11.5px; font-weight:800; color:#FDE68A; white-space:nowrap">🗺️ 층 전환:</span>
        ${floors
          .map((f) => {
            const isAct = f.floor_id === activeFloor.floor_id;
            const shortName = floorShortName(f);
            const keyB = f.key_spawn_count ? ` 🔑${f.key_spawn_count}` : f.entrance_count ? ` 🚪${f.entrance_count}` : "";
            const bossB = bossRunActive && f.boss_spawn_count ? ` 💀${f.boss_spawn_count}` : "";
            const badge = `${keyB}${bossB}`;
            return `<button type="button" class="chip ${isAct ? "active" : ""}" data-floor-pick="${esc(f.floor_id)}" data-no-i18n="1" style="padding:3px 9px; font-size:11.5px; ${isAct ? "border-color:#FBBF24; color:#FEF08A; background:rgba(251,191,36,0.18)" : ""}">
              ${esc(shortName)}${badge}
            </button>`;
          })
          .join("")}
        ${
          activeFloor.is_dungeon
            ? `<button type="button" class="chip ${state.showSurfacePinsOnDungeon ? "active" : ""}" id="btn-toggle-surface-pins" style="padding:2px 7px; font-size:11px; margin-left:auto" title="지하 층에서 지상 퀘스트 핀을 반투명으로 함께 표시">${state.showSurfacePinsOnDungeon ? "지상 핀 표시 중" : "지상 핀 숨김"}</button>`
            : ""
        }
      </div>
    `
    : "";

  const igPresetCnt =
    md?.ingame_nodes_config?.enabled !== false && Array.isArray(md?.ingame_nodes_config?.presets)
      ? md.ingame_nodes_config.presets.length
      : 0;
  const mapFiltersActiveCnt =
    (state.mapLootLayers?.length || 0) +
    igPresetCnt +
    Object.values(state.mfMapLayers || {}).filter(Boolean).length;
  // Separate explicit user fold choice (`state.mapFiltersUserFoldChoice`) from scroll-0 intersection auto-fold (`state.mapFiltersAutoFoldOpen`)
  const hasExplicitUserFold = typeof state.mapFiltersUserFoldChoice === "boolean";
  const initialAutoGuess = () => {
    if (typeof state.mapFiltersAutoFoldOpen === "boolean") return state.mapFiltersAutoFoldOpen;
    if (typeof window === "undefined") return true;
    const vpH = window.innerHeight || 900;
    const vpW = window.innerWidth || 1600;
    const existingStageW = root.querySelector(".map-stage-panel")?.clientWidth || 0;
    const estStageW = existingStageW > 0 ? existingStageW : Math.round(Math.max(320, vpW - 252) * 0.56);
    return vpH > 960 && estStageW >= 760;
  };
  const filtersAutoOpen = hasExplicitUserFold ? state.mapFiltersUserFoldChoice : initialAutoGuess();

  const dungeonMarkerRowHtml = floors.length > 1 || floorDungeonPins.length > 0
    ? `
      <div class="chip-row" style="gap:5px; margin-bottom:7px; align-items:center; flex-wrap:wrap">
        <span style="font-size:11px; font-weight:700; color:#FBBF24">🏰 층·전술 마커:</span>
        ${dgCatDefs
          .map((d) => {
            const cnt = floorDungeonPins.filter((p) => p.kind === d.key).length;
            if (cnt === 0) return "";
            const on = Boolean(state.dungeonLayers[d.key]);
            const busyAttr = d.key === "boss_spawn" && state._bossSaveInFlight ? "disabled" : "";
            return `<button type="button" class="chip ${on ? "active" : ""}" data-dg-layer="${d.key}" ${busyAttr} style="padding:2px 7px; font-size:11px; border-color:${on ? d.color : "rgba(255,255,255,0.14)"}">
              ${d.symbol} ${d.label} (${cnt})
            </button>`;
          })
          .join("")}
        ${
          bossRunActive && floorBossPins.length > 0
            ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-basket-floor-bosses" style="padding:2px 8px; font-size:11px; border-color:rgba(255,90,110,0.55); color:#FDA4AF; margin-left:auto" title="현재 층의 보스 출현 지점을 다중 선택 바구니에 담아 최단 보스런 동선을 계산합니다">🧭 현재 층 보스 ${floorBossPins.length}곳 동선 담기</button>`
            : ""
        }
      </div>
    `
    : "";

  const dungeonBarHtml = floorSwitchBarHtml;

  // Render crisp active dungeon floor tiles via SAME-ORIGIN CSP-safe local caching proxy (`/api/maps/.../tile/...`).
  // Note: Each floor tile already includes dimmed silhouettes of sibling floors, so stacking ghost tiles is unnecessary!
  let floorOverlayHtml = "";
  let dungeonNoTileSource = false;
  if (activeFloor.is_dungeon) {
    const renderActiveFloor = (fl) => {
      if (fl.has_local_image && fl.local_image_url) {
        const [bx0, by0, bx1, by1] = fl.box_norm || [0, 0, 1, 1];
        return `<img class="map-floor-tile" data-tile-src="${esc(fl.local_image_url)}" src="${esc(fl.local_image_url)}" alt="${esc(fl.name_ko)}" style="left:${(bx0 * 100).toFixed(2)}%; top:${(by0 * 100).toFixed(2)}%; width:${((bx1 - bx0) * 100).toFixed(2)}%; height:${((by1 - by0) * 100).toFixed(2)}%" draggable="false" />`;
      }
      const ov = fl.tile_overlay;
      if (!ov || !Array.isArray(ov.tiles) || !ov.tiles.length) {
        dungeonNoTileSource = true;
        return "";
      }
      const grid = ov.grid || 16;
      const [cx0, cy0, cw, ch] =
        Array.isArray(ov.canvas_crop_4096) && ov.canvas_crop_4096.length === 4
          ? ov.canvas_crop_4096.map(Number)
          : [0, 0, 4096, 4096];
      const tilePx = 4096 / grid;
      const wPct = (tilePx / cw) * 100 + 0.08;
      const hPct = (tilePx / ch) * 100 + 0.08;
      // Prefer same-origin caching proxy (100% CSP `img-src 'self'` compliant + 100% offline after first view!)
      const tpl = String(ov.proxy_url_template || ov.url_template || "");
      return ov.tiles
        .map(([tx, ty]) => {
          const url = tpl
            .replace("{z}", String(ov.zoom ?? 4))
            .replace("{x}", String(tx))
            .replace("{y}", String(ty));
          const leftPct = ((tx * tilePx - cx0) / cw) * 100;
          const topPct = ((ty * tilePx - cy0) / ch) * 100;
          return `<img class="map-floor-tile" data-tile-src="${esc(url)}" src="${esc(url)}" alt="" decoding="async" style="left:${leftPct.toFixed(4)}%; top:${topPct.toFixed(4)}%; width:${wPct.toFixed(4)}%; height:${hPct.toFixed(4)}%" draggable="false" />`;
        })
        .join("");
    };
    const activeTiles = renderActiveFloor(activeFloor);
    const cpts = Array.isArray(activeFloor.corridor_points) ? activeFloor.corridor_points : [];
    const svgFallback = cpts.length
      ? `<svg class="map-floor-svg-fallback" viewBox="0 0 1000 1000" preserveAspectRatio="none" style="overflow:visible">
          ${cpts
            .map(
              ([cx, cy]) =>
                `<circle cx="${(cx * 1000).toFixed(1)}" cy="${(cy * 1000).toFixed(1)}" r="8" fill="rgba(232,217,178,0.14)" />`
            )
            .join("")}
        </svg>`
      : "";
    floorOverlayHtml = `<div class="map-floor-overlay-stack">${svgFallback}${activeTiles}</div>`;
  }

  const floorTileStatusBannerHtml = activeFloor.is_dungeon
    ? `<div id="map-tile-status-banner" class="${dungeonNoTileSource ? "" : "hidden"}" style="position:absolute; left:10px; right:10px; bottom:10px; z-index:26; padding:7px 10px; border-radius:8px; background:rgba(9,17,23,0.94); border:1px solid rgba(251,191,36,0.55); color:#FDE68A; font-size:11.5px; display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap">
         <span id="map-tile-status-msg">${
           dungeonNoTileSource
             ? "지하 층 타일 원본 정보가 등록되지 않아 윤곽선과 핀 좌표만 표시합니다 (지상 지도 3종은 기본 내장됨)."
             : "지하 층 고해상도 지도 타일을 불러오지 못했습니다 (오프라인 또는 외부 타일 응답 지연 · 핀 좌표는 정상 표시 중)."
         }</span>
         ${
           dungeonNoTileSource
             ? ""
             : `<button type="button" class="btn btn-primary btn-sm" id="btn-retry-floor-tiles" style="padding:2px 8px; font-size:11px">↻ 타일 다시 불러오기</button>`
         }
       </div>`
    : "";

  const floorQuickListHtml = activeFloor.is_dungeon
    ? (() => {
        const keyItems = floorDungeonPins.filter((p) =>
          ["entrance", "key_spawn", "vault", "dungeon_quest", ...(bossRunActive ? ["boss_spawn"] : [])].includes(p.kind)
        );
        if (!keyItems.length) return "";
        const cachedN = activeFloor.tile_overlay?.cached_tiles ?? 0;
        const verifiedN = activeFloor.tile_overlay?.verified_tiles ?? 0;
        const existingN = activeFloor.tile_overlay?.existing_tile_files ?? cachedN;
        const corruptN = activeFloor.tile_overlay?.corrupt_tiles ?? 0;
        const totalN = activeFloor.tile_overlay?.total_tiles ?? 0;
        const cacheTag =
          totalN > 0
            ? corruptN > 0
              ? `<span class="badge badge-quest" style="font-size:10px">손상 타일 ${corruptN}장 감지 (검증 ${verifiedN}/${totalN} · 파일 ${existingN}개)</span>`
              : verifiedN >= totalN
                ? `<span class="badge badge-essential" style="font-size:10px">오프라인 캐시 검증 (${verifiedN}/${totalN} · 파일 ${existingN}개)</span>`
                : cachedN >= totalN
                  ? `<span class="badge badge-essential" style="font-size:10px">오프라인 캐시 완료 (${cachedN}/${totalN} · 검증 ${verifiedN}장)</span>`
                  : `<span class="badge badge-neutral" style="font-size:10px">고해상도 타일 자동 캐싱 중 (${cachedN}/${totalN} · 검증 ${verifiedN}장)</span>`
            : "";
        return `
          <div style="margin-top:10px; padding:8px 10px; border-radius:8px; background:rgba(251,191,36,0.06); border:1px solid rgba(251,191,36,0.28)">
            <div class="row-between" style="margin-bottom:6px; gap:6px; flex-wrap:wrap">
              <span style="font-size:11.5px; font-weight:700; color:#FDE68A">🏰 <span data-no-i18n="1">${esc(floorFullName(activeFloor))}</span> 주요 입구 · 열쇠 · 금고 (${keyItems.length}곳)</span>
              ${cacheTag}
            </div>
            <div class="chip-row" style="gap:5px; flex-wrap:wrap">
              ${keyItems
                .map((dp) => {
                  const def = dgCatDefs.find((c) => c.key === dp.kind) || { symbol: "◆", color: "#FBBF24" };
                  const isSel = selDungeonPin && selDungeonPin.pin_id === dp.pin_id;
                  return `<button type="button" class="chip ${isSel ? "active" : ""}" data-dg-pin-id="${esc(dp.pin_id)}" data-no-i18n="1" style="padding:2px 7px; font-size:11px; border-color:${def.color}66">
                    <span>${def.symbol}</span> ${esc(dgPinName(dp))}
                  </button>`;
                })
                .join("")}
            </div>
          </div>
        `;
      })()
    : "";

  const floorDropdownHtml =
    floors.length > 1
      ? `
      <div class="map-floor-floating-ctrl" id="map-floor-ctrl">
        <select id="sel-map-floor" class="select-input" data-no-i18n="1" style="font-size:12px; padding:3px 8px; background:#091318; border-color:rgba(251,191,36,0.5); color:#FDE68A; font-weight:700">
          ${floors
            .map((f) => {
              const keyB = f.key_spawn_count ? ` · 🔑${f.key_spawn_count}` : f.entrance_count ? ` · 🚪${f.entrance_count}` : "";
              const bossB = bossRunActive && f.boss_spawn_count ? ` · 💀${f.boss_spawn_count}` : "";
              const badge = `${keyB}${bossB}`;
              return `<option value="${esc(f.floor_id)}" ${f.floor_id === activeFloor.floor_id ? "selected" : ""}>${esc(floorFullName(f))}${badge}</option>`;
            })
            .join("")}
        </select>
        ${
          activeFloor.is_dungeon
            ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-focus-dungeon" title="던전 구역으로 바로 확대" style="padding:3px 7px; font-size:11px; color:#FDE68A">🔍 던전 확대</button>`
            : ""
        }
      </div>
    `
      : "";

  const tempBookmarkDots = tempBookmarks
    .map((tbm) => {
      const isSel = selTemp && selTemp.temp_id === tbm.temp_id;
      const tFloor = tbm.floor_id || "surface";
      const dimDiffFloor = tFloor !== activeFloor.floor_id ? "opacity:0.52;" : "";
      const flObj = floors.find((f) => f.floor_id === tFloor);
      const flTag = tFloor !== "surface" ? ` · ${floorShortName(flObj || { is_dungeon: true, name_ko: tFloor })}` : "";
      const bearTxt = tbm.bearing_ko ? ` (${tbm.bearing_ko} ${tbm.bearing_deg}°)` : "";
      return `
        <button
          type="button"
          class="map-bookmark-dot map-temp-bookmark-dot ${isSel ? "selected" : ""}"
          style="left:${(tbm.nx * 100).toFixed(2)}%; top:${(tbm.ny * 100).toFixed(2)}%; ${dimDiffFloor} --bm-color:${esc(tbm.color_hex || "#FF4757")}; transform:translate(-50%,-50%) scale(var(--map-pin-scale, 1))"
          data-temp-bm-id="${tbm.temp_id}"
          title="[내 핑 · 임시${esc(flTag)}] ${esc(tbm.label)}${esc(bearTxt)}"
        >${esc(tbm.symbol || "◈")}</button>
      `;
    })
    .join("");

  const playerDot = playerPos
    ? `
      <div
        class="map-player-dot"
        style="left:${(playerPos.nx * 100).toFixed(2)}%; top:${(playerPos.ny * 100).toFixed(2)}%; transform:translate(-50%,-50%) scale(var(--map-pin-scale, 1))"
        title="최근 감지된 내 위치 (${playerPos.nx.toFixed(3)}, ${playerPos.ny.toFixed(3)})"
      >▲</div>
    `
    : "";

  const lootOverlay = renderMapItemSpawnsOverlay(state, esc, invScale, activeFloor.floor_id);
  const lootSearchBar = renderMapLootSearchBar(state, esc);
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
      <div class="panel" style="margin-bottom:10px; padding:10px 12px; border-color:${state.bmDraft.category === "gathering" ? "#2DD4BF" : "var(--accent)"}; background:${state.bmDraft.category === "gathering" ? "rgba(45,212,191,0.10)" : "rgba(56,189,248,0.10)"}">
        <div class="row-between" style="margin-bottom:8px">
          <span style="color:${state.bmDraft.category === "gathering" ? "#2DD4BF" : "var(--accent)"}; font-weight:700">
            ${
              state.bookmarkMode.relocateId
                ? "★ 영구 북마크 위치 이동 — 지도를 클릭해 새 위치를 지정하세요"
                : state.bmDraft.category === "gathering"
                  ? "❖ 내 채집 장소 직접 찍기 — 이름을 적고 지도를 클릭해 여러 군데 연속 추가하세요 (인게임 M 지도에 즉시 표시)"
                  : "★ 영구 북마크 추가 — 정보를 입력하고 지도를 클릭해 찍으세요"
            }
          </span>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-cancel-bm">완료 · 닫기</button>
        </div>
        <div style="display:grid; grid-template-columns:138px 1fr; gap:6px; margin-bottom:6px">
          <select id="bm-cat" class="select-input" style="font-size:12px">
            ${bmCats
              .map(
                (c) =>
                  `<option value="${esc(c.key)}" ${state.bmDraft.category === c.key ? "selected" : ""}>${esc(c.symbol)} ${esc(c.label)}</option>`
              )
              .join("")}
          </select>
          <input id="bm-label" class="text-input" placeholder="${state.bmDraft.category === "gathering" ? "채집물 이름 (예: 라벤더 군락, 금광석 바위 · 비워두면 '내 채집 장소')" : "북마크 이름 (예: 여관 부인, 열쇠 상자)"}" value="${esc(state.bmDraft.label)}" style="font-size:12px" />
        </div>
        <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap">
          <input id="bm-memo" class="text-input" placeholder="메모 (선택 · 예: 바위 뒤 2개 고정 스폰)" value="${esc(state.bmDraft.memo)}" style="font-size:12px; flex:1; min-width:160px" />
          ${
            !state.bookmarkMode.relocateId
              ? `<label style="display:flex; align-items:center; gap:4px; font-size:11.5px; color:#2DD4BF; font-weight:700; white-space:nowrap; cursor:pointer">
                   <input id="bm-continuous" type="checkbox" ${state.bmDraft.continuous ? "checked" : ""} /> 연속 찍기 유지
                 </label>`
              : ""
          }
          <label class="muted" style="display:flex; align-items:center; gap:4px; font-size:11.5px; white-space:nowrap; cursor:pointer">
            <input id="bm-shared" type="checkbox" ${state.bmDraft.shared !== false ? "checked" : ""} /> 전 캐릭 공용
          </label>
        </div>
      </div>
    `
    : "";

  const tempModeBanner = state.tempBookmarkMode
    ? `
      <div class="panel" style="margin-bottom:10px; padding:10px 12px; border-color:#FB7185; background:rgba(251,113,133,0.11)">
        <div class="row-between" style="margin-bottom:6px">
          <span style="color:#FB7185; font-weight:700">◈ 이번 세션 임시 북마크 추가 — 지도를 클릭해 찍으세요 (SQLite 미저장 · 상단 방향 HUD 즉시 표시)</span>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-cancel-temp-bm">취소</button>
        </div>
        <input id="temp-bm-label" class="text-input" placeholder="임시 북마크 이름 (비워두면 임시 #1 자동 지정)" value="${esc(state.tempBmLabel || "")}" style="font-size:12px; width:100%" />
      </div>
    `
    : "";

  const detailCard = selDungeonPin
    ? `
      <div class="panel" style="margin-top:12px; border-color:#FBBF24">
        <div class="row-between" style="margin-bottom:6px; gap:6px; flex-wrap:wrap">
          <div>
            <strong style="color:#FDE68A" data-no-i18n="1">${esc(dgPinName(selDungeonPin))}</strong>
            <div class="muted" style="font-size:12px"><span data-no-i18n="1">${esc(floorFullName(activeFloor))}</span> · 출처 ${esc(selDungeonPin.source || "MetaForge/Companion")}${dgPinReqKey(selDungeonPin) ? ` · 필요 열쇠: <span data-no-i18n="1">${esc(dgPinReqKey(selDungeonPin))}</span>` : ""}</div>
          </div>
          <div class="chip-row" style="gap:5px; flex-wrap:wrap">
            <button type="button" class="btn btn-primary btn-sm" id="btn-dg-pin-temp">◈ HUD 임시 핑</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-dg-pin-basket" style="border-color:rgba(83,242,145,0.5); color:#53F291">🧺 다중 선택 담기</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-dg-pin-perm">★ 영구 북마크</button>
          </div>
        </div>
        ${dgPinNote(selDungeonPin) ? `<div style="font-size:12.5px; color:var(--text-1); margin-bottom:6px" data-no-i18n="1">${esc(dgPinNote(selDungeonPin))}</div>` : ""}
        <div class="muted mono" style="font-size:11px">좌표 (${selDungeonPin.nx.toFixed(4)}, ${selDungeonPin.ny.toFixed(4)})${selDungeonPin.z != null ? ` · 고도 Z=${selDungeonPin.z}` : ""}</div>
      </div>
    `
    : selTemp
    ? `
      <div class="panel" style="margin-top:12px; border-color:#FB7185">
        <div class="row-between" style="margin-bottom:6px">
          <div>
            <strong style="color:#FB7185">${esc(selTemp.symbol || "◈")} [임시] ${esc(selTemp.label)}</strong>
            <div class="muted" style="font-size:12px">이번 세션 한정 임시 북마크 · 방위 ${esc(selTemp.bearing_ko)} (${selTemp.bearing_deg}°) · 인게임 방향 HUD 연동</div>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-delete-temp-bm" style="color:var(--red)">삭제</button>
        </div>
        <div class="muted mono" style="font-size:11px">좌표 (${selTemp.nx.toFixed(3)}, ${selTemp.ny.toFixed(3)}) · 인게임 지도에서는 휠클릭/Alt+T 또는 Del/Alt+X로 즉시 삭제</div>
      </div>
    `
    : selBm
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
      ? (() => {
          const spTitle = pickLangField(selPin, "title", curLang) || selPin.title || selPin.title_ko || "";
          const spGiver = selPin.giver_display || pickLangField(selPin, "giver", curLang) || selPin.giver || "";
          const spLandmark = pickLangField(selPin, "landmark", curLang) || selPin.landmark || selPin.landmark_ko || "";
          const spSummary = pickLangField(selPin, "summary", curLang) || selPin.summary || selPin.summary_ko || "";
          const spTip = (curLang === "ko" ? selPin.tip_ko || selPin.tip : selPin.tip || "") || "";
          const spCad = selPin.is_repeatable
            ? selPin.cadence_display || (selPin.cadence && selPin.cadence !== "탐험" ? selPin.cadence : "반복")
            : curLang === "en"
              ? "Story"
              : curLang === "zh"
                ? "主线"
                : curLang === "ja"
                  ? "ストーリー"
                  : "스토리";
          return `
      <div class="panel" style="margin-top:12px; border-color:${selPin.color_hex || (selPin.is_repeatable ? "#53B4FF" : "#53F291")}66">
        <div class="row-between" style="margin-bottom:6px">
          <div>
            <strong><span style="color:${selPin.color_hex || (selPin.is_repeatable ? "#53B4FF" : "#53F291")}" data-no-i18n="1">[${esc(spCad)}]</span> #${state.selectedPinIdx + 1} <span data-no-i18n="1">${esc(spTitle)}</span></strong>
            <div class="muted" style="font-size:12px" data-no-i18n="1">${esc(spGiver)}${selPin.chain_label ? ` · ${esc(selPin.chain_label)}` : ""} · ${esc(spLandmark)}</div>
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
        <div style="font-size:12.5px; color:var(--text-1); white-space:pre-line" data-no-i18n="1">${esc(spSummary)}</div>
        ${
          spTip
            ? `<div style="font-size:12px; line-height:1.45; margin-top:7px; color:#FDE68A; background:rgba(251,191,36,0.09); border-left:3px solid #FBBF24; padding:6px 9px; border-radius:4px">💡 <strong>실전 팁:</strong> <span data-no-i18n="1">${esc(spTip)}</span></div>`
            : ""
        }
        ${
          selPin.stock_lines?.length
            ? `<div class="chip-row" style="margin-top:8px; gap:6px; flex-wrap:wrap">${selPin.stock_lines
                .map((s) => `<span class="badge badge-neutral" data-no-i18n="1">${esc(s)}</span>`)
                .join("")}</div>`
            : ""
        }
        <div class="muted mono" style="margin-top:8px; font-size:11px">좌표 (${selPin.nx.toFixed(3)}, ${selPin.ny.toFixed(3)}) · ${esc(selPin.source_note)}</div>
      </div>
    `;
        })()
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

  const tempListBar = tempBookmarks.length
    ? `
      <div style="margin-top:10px">
        <div class="row-between" style="margin-bottom:6px">
          <span class="muted" style="font-size:11.5px">이번 세션 임시 북마크 (${tempBookmarks.length}개 · 인게임 방향 HUD 표시 중)</span>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-clear-temp-bms" style="color:#FB7185">임시 전체 지우기</button>
        </div>
        <div class="chip-row" style="gap:6px; flex-wrap:wrap">
          ${tempBookmarks
            .map(
              (t) => `
              <button type="button" class="chip ${selTemp && selTemp.temp_id === t.temp_id ? "active" : ""}" data-temp-bm-id="${t.temp_id}" style="border-color:#FB718566">
                <span style="color:#FB7185">${esc(t.symbol || "◈")}</span> [임시] ${esc(t.label)}
              </button>`
            )
            .join("")}
        </div>
      </div>
    `
    : "";

  const wrapModeCls = state.calibratingPin ? "calibrating" : (state.bookmarkMode || state.tempBookmarkMode) ? "bookmarking" : "";
  const mapCrop4096 = floors.find((f) => Array.isArray(f.tile_overlay?.canvas_crop_4096) && f.tile_overlay.canvas_crop_4096.length === 4)?.tile_overlay?.canvas_crop_4096;
  const wrapAspectStyle = mapCrop4096 ? `style="aspect-ratio:${Number(mapCrop4096[2])} / ${Number(mapCrop4096[3])}"` : "";

  root.innerHTML = `
    <div class="toolbar quest-map-toolbar" style="margin-bottom:12px; gap:8px; flex-wrap:wrap">
      <div class="chip-row" style="gap:6px; flex-wrap:wrap">
        <button type="button" class="chip ${state.questFilter === "CHAIN" ? "active" : ""}" data-qfilt="CHAIN">스토리 체인</button>
        <button type="button" class="chip ${state.questFilter === "ACTIVE" ? "active" : ""}" data-qfilt="ACTIVE">진행 중만</button>
        <button type="button" class="chip ${state.questFilter === "ALL" ? "active" : ""}" data-qfilt="ALL">전체 (일간/주간 포함)</button>
        <button
          type="button"
          class="btn btn-ghost btn-sm"
          data-reset-cadence="daily"
          style="border-color:${activeDailyCount > 0 ? "rgba(251,113,133,0.6)" : "var(--border)"}; color:${activeDailyCount > 0 ? "#FB7185" : "var(--text-1)"}"
          title="지나간 미완료·완료 일일 퀘스트를 한 번에 초기화합니다 (1클릭 되돌리기 가능)"
        >🔄 일퀘 리셋${activeDailyCount > 0 ? ` (${activeDailyCount})` : ""}</button>
        ${
          activeWeeklyCount > 0
            ? `<button type="button" class="btn btn-ghost btn-sm" data-reset-cadence="weekly" style="border-color:rgba(251,191,36,0.5); color:#FBBF24" title="진행 중인 주간·월간 반복 퀘스트 초기화">🔄 주간 리셋 (${activeWeeklyCount})</button>`
            : ""
        }
        <button type="button" class="btn btn-ghost btn-sm" id="btn-undo-quest-batch" title="직전 퀘스트 리셋·동기화·상태 변경 되돌리기">↩ 되돌리기</button>
        ${
          hasMaps
            ? `<button type="button" class="btn btn-ghost btn-sm map-single-col-jump" id="btn-jump-to-map-panel">🗺 지도로 바로 이동</button>`
            : ""
        }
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
              <div class="panel map-main-panel">
                <div class="row-between map-top-controls-row" style="margin-bottom:8px; gap:6px; flex-wrap:wrap">
                  <div class="chip-row" style="gap:6px">
                    ${mapTabs
                      .map(
                        ([mid, lbl]) =>
                          `<button type="button" class="chip ${state.selectedMapId === mid ? "active" : ""}" data-map-tab="${mid}">${lbl}</button>`
                      )
                      .join("")}
                  </div>
                  <div class="chip-row" style="gap:6px; align-items:center; flex-wrap:wrap">
                    <button type="button" class="btn ${bossRunActive ? "btn-primary" : "btn-ghost"} btn-sm" id="btn-toggle-boss-run" ${state._bossSaveInFlight ? "disabled" : ""} style="${bossRunActive ? "background:rgba(255,90,110,0.22); border-color:#FF5A6E; color:#FECDD3; font-weight:800" : "border-color:rgba(255,90,110,0.58); color:#FF5A6E; font-weight:700"}" title="HUNGER Companion 기준 지상·지하 보스 스폰 지점을 웹 지도와 인게임 M 지도에 동시 표시 (인게임 Alt+G 지원)">💀 보스런${floorBossPins.length > 0 ? ` (${floorBossPins.length})` : ""}</button>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-add-temp-bm" style="border-color:#FF475788; color:#FF4757">+ 내 핑 (임시)</button>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-add-gather-bm" style="border-color:rgba(45,212,191,0.6); color:#2DD4BF; font-weight:700" title="내가 발견한 채집 장소·자원 위치를 연속 클릭으로 여러 곳 찍어 인게임 M 지도에 표시">❖ 채집 장소 찍기</button>
                    <button type="button" class="btn btn-primary btn-sm" id="btn-add-bm">+ 영구 북마크</button>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-zoom-out" title="축소">−</button>
                    <span class="mono muted" id="map-zoom-pct" style="font-size:11.5px; min-width:38px; text-align:center">${Math.round(mv.zoom * 100)}%</span>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-zoom-in" title="확대">+</button>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-zoom-reset" title="원본 배율">100%</button>
                  </div>
                </div>
                <div class="muted map-legend-bar" style="font-size:11px; margin-bottom:7px">
                  <span style="color:#53F291">● 스토리</span> · <span style="color:#53B4FF">● 반복</span> · <span style="color:#FF4757">● 내 핑</span> · <span style="color:#FF5A6E">💀 보스 스폰</span> · <span style="color:#2DD4BF">❖ 채집·노드 (인게임 Alt+G / Alt+Shift+B)</span> · <span style="color:#FF4D6D">▲ 내 위치</span> · 호버 삭제(Del/Alt+X)
                </div>
                ${dungeonBarHtml}
                <details class="map-controls-fold" id="map-controls-fold" ${filtersAutoOpen ? "open" : ""}>
                  <summary id="map-controls-fold-summary">
                    <span>🌿 인게임 M 지도 채집·파밍 노드 · 아이템 검색 · 던전 레이어</span>
                    <span class="muted mono" style="font-size:10.5px">${mapFiltersActiveCnt > 0 ? `활성 ${mapFiltersActiveCnt}` : "접기/펼치기 ▾"}</span>
                  </summary>
                  ${dungeonMarkerRowHtml}
                  ${mfLayerBar}
                  ${lootSearchBar}
                </details>
                ${lootOverlay.barHtml}
                ${calBanner}
                ${bmModeBanner}
                ${tempModeBanner}
                <div class="map-canvas-wrap ${wrapModeCls}" id="map-canvas-wrap" ${wrapAspectStyle}>
                  ${floorDropdownHtml}
                  ${floorTileStatusBannerHtml}
                  <div class="map-zoom-stage" id="map-zoom-stage" style="transform:translate(${mv.tx}px, ${mv.ty}px) scale(${mv.zoom}); --map-pin-scale:${invScale.toFixed(3)}">
                    ${
                      md?.image_url
                        ? `<img class="map-canvas-img ${activeFloor.is_dungeon ? "dimmed-for-dungeon" : ""}" src="${esc(md.image_url)}" alt="${esc(md.name_ko)}" draggable="false" />`
                        : `<div class="empty-state" style="padding:80px 20px">Import/지도 폴더에 지도 PNG를 두면 여기에 표시됩니다.</div>`
                    }
                    ${floorOverlayHtml}
                    ${mfPinDots}
                    ${dungeonPinDots}
                    ${lootOverlay.dotsHtml}
                    ${pinDots}
                    ${bookmarkDots}
                    ${tempBookmarkDots}
                    ${playerDot}
                  </div>
                </div>
                ${detailCard}
                ${floorQuickListHtml}
                ${tempListBar}
                ${bmListBar}
              </div>
            </div>
          </div>`
        : `<div>${leftHtml}</div>`
    }
  `;

  attachGridSplitResizer(root.querySelector(".quest-map-split"), {
    key: "quests_map_split",
    defaultPct: 43,
    minPct: 22,
    maxPct: 65,
    breakpointPx: 1080,
  });
  const foldEl = root.querySelector("#map-controls-fold");
  const foldSummaryEl = root.querySelector("#map-controls-fold-summary");
  const mapImgEl = root.querySelector("img.map-canvas-img");

  // Scroll-position-invariant (`scrollTop = 0` reference) intersection measurement of visible map height (`P1-6`):
  // - Evaluated ONLY on initial layout, map image load, and window/panel resize when `mapFiltersUserFoldChoice` is unset.
  // - Measures in the `open` state synchronously and caches by `(vpW, vpH, stageW)` so auto-folding NEVER re-opens or oscillates!
  const evaluateAutoMapFoldAtScrollZero = (forceMeasure = false) => {
    if (!foldEl || typeof window === "undefined") return;
    if (typeof state.mapFiltersUserFoldChoice === "boolean") {
      if (Boolean(foldEl.open) !== state.mapFiltersUserFoldChoice) {
        foldEl.open = state.mapFiltersUserFoldChoice;
      }
      return;
    }
    const targetEl = mapImgEl && mapImgEl.getBoundingClientRect().height > 0
      ? mapImgEl
      : root.querySelector("#map-canvas-wrap");
    if (!targetEl) return;
    const stagePanelW = Math.round(root.querySelector(".map-stage-panel")?.clientWidth || 0);
    const vpW = Math.round(window.innerWidth || 0);
    const vpH = Math.round(window.innerHeight || 0);
    const imgReady = Boolean(mapImgEl && mapImgEl.complete && mapImgEl.naturalWidth > 0);
    const layoutKey = `${vpW}x${vpH}:${stagePanelW}:${imgReady ? 1 : 0}`;
    if (!forceMeasure && state._mapFiltersAutoLayoutKey === layoutKey && typeof state.mapFiltersAutoFoldOpen === "boolean") {
      if (Boolean(foldEl.open) !== state.mapFiltersAutoFoldOpen) {
        foldEl.open = state.mapFiltersAutoFoldOpen;
      }
      return;
    }

    // Measure visible height with `#map-controls-fold` OPEN compensated to `scrollTop = 0` across all scrollable ancestors
    foldEl.open = true;
    let totalScrollOffset = 0;
    for (let anc = targetEl.parentElement; anc; anc = anc.parentElement) {
      const oy = window.getComputedStyle(anc).overflowY;
      if (["auto", "scroll"].includes(oy)) {
        totalScrollOffset += anc.scrollTop || 0;
      }
    }
    totalScrollOffset += window.scrollY || document.documentElement?.scrollTop || 0;

    const r = targetEl.getBoundingClientRect();
    let visTop = Math.max(r.top + totalScrollOffset, 0);
    let visBottom = Math.min(r.bottom + totalScrollOffset, vpH);
    let remScroll = totalScrollOffset - (window.scrollY || document.documentElement?.scrollTop || 0);
    for (let p = targetEl.parentElement; p; p = p.parentElement) {
      const oy = window.getComputedStyle(p).overflowY;
      if (["auto", "scroll"].includes(oy)) {
        remScroll -= p.scrollTop || 0;
      }
      if (["hidden", "auto", "scroll", "clip"].includes(oy)) {
        const ar = p.getBoundingClientRect();
        visTop = Math.max(visTop, ar.top + Math.max(0, remScroll));
        visBottom = Math.min(visBottom, ar.bottom + Math.max(0, remScroll));
      }
    }
    const openVisiblePx = Math.max(0, visBottom - visTop);
    const autoOpen = openVisiblePx >= 240;
    foldEl.open = autoOpen;
    state.mapFiltersAutoFoldOpen = autoOpen;
    state._mapFiltersAutoLayoutKey = layoutKey;
  };

  evaluateAutoMapFoldAtScrollZero(false);
  if (mapImgEl && !(mapImgEl.complete && mapImgEl.naturalWidth > 0)) {
    mapImgEl.addEventListener("load", () => evaluateAutoMapFoldAtScrollZero(true), { once: true });
  }

  foldSummaryEl?.addEventListener("click", () => {
    window.requestAnimationFrame(() => {
      if (foldEl) {
        state.mapFiltersUserFoldChoice = Boolean(foldEl.open);
      }
    });
  });
  root.querySelector("#btn-jump-to-map-panel")?.addEventListener("click", () => {
    root.querySelector("#map-canvas-wrap")?.scrollIntoView({ behavior: "smooth", block: "center" });
  });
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
        toast(t("quests.status_updated"));
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
  root.querySelectorAll("[data-reset-quest]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const qk = btn.dataset.resetQuest;
      if (!qk) return;
      try {
        const res = await api.resetQuests({
          quest_keys: [qk],
          expected_profile_id: state.activeProfileId,
        });
        toast(res.message || t("quests.reset_done"));
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
  root.querySelectorAll("[data-reset-cadence]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const cad = btn.dataset.resetCadence || "daily";
      try {
        const res = await api.resetQuests({
          cadence: cad,
          include_completed: true,
          expected_profile_id: state.activeProfileId,
        });
        toast(res.message);
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
  root.querySelector("#btn-undo-quest-batch")?.addEventListener("click", async () => {
    try {
      const res = await api.undoQuests({ expected_profile_id: state.activeProfileId });
      toast(res.message);
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelectorAll("[data-map-tab]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.selectedMapId = btn.dataset.mapTab;
      state.selectedFloorId = "surface";
      state.selectedDungeonPinId = null;
      state.selectedPinIdx = 0;
      state.selectedBookmarkId = null;
      state.selectedTempBookmarkId = null;
      state.calibratingPin = null;
      state.bookmarkMode = null;
      state.tempBookmarkMode = false;
      state.mapView = { zoom: 1.0, tx: 0, ty: 0 };
      const [mNext, mfMapRes, locHints] = await Promise.all([
        api.mapPins(state.selectedMapId),
        api.metaforgeMapIntel(state.selectedMapId, ["hg-navigation", "hg-quest", "hg-gathering"]).catch(() => null),
        api.searchLocationItems({ q: state.mapLootQuery || "", map_id: state.selectedMapId, limit: 14 }).catch(() => null),
      ]);
      state.mapData = mNext;
      state.metaforgeMapIntel = mfMapRes;
      await refreshAllLootLayersForMap(state, api);
      if (locHints?.items) state.mapLootSearchResults = locHints.items;
      renderView();
    });
  });

  // Floor selector & auto-focus dungeon zoom helper (up to 4.8x for razor-sharp z=4 corridors!)
  const focusFloorBox = (fl) => {
    const wrapElLocal = root.querySelector("#map-canvas-wrap");
    if (!fl || !fl.is_dungeon || !Array.isArray(fl.box_norm) || !wrapElLocal) {
      state.mapView = { zoom: 1.0, tx: 0, ty: 0 };
      return;
    }
    const [bx0, by0, bx1, by1] = fl.box_norm;
    const bw = Math.max(0.11, bx1 - bx0);
    const bh = Math.max(0.11, by1 - by0);
    const z = Math.max(2.4, Math.min(4.8, 0.82 / Math.max(bw, bh)));
    const cx = (bx0 + bx1) * 0.5;
    const cy = (by0 + by1) * 0.5;
    const w = wrapElLocal.clientWidth || 560;
    const h = wrapElLocal.clientHeight || 560;
    const maxTy = by0 < 0 ? Math.ceil((-by0 + 0.06) * h * z) : 0;
    const tx = Math.min(0, Math.max(w - w * z, w * 0.5 - cx * w * z));
    const ty = Math.min(maxTy, Math.max(h - h * z, h * 0.5 - cy * h * z));
    state.mapView = { zoom: z, tx, ty };
  };

  const selectFloorId = (fid) => {
    state.selectedFloorId = fid || "surface";
    state.selectedDungeonPinId = null;
    const targetFl = floors.find((f) => f.floor_id === state.selectedFloorId);
    focusFloorBox(targetFl);
    renderView();
  };

  root.querySelector("#sel-map-floor")?.addEventListener("change", (e) => {
    selectFloorId(e.target.value);
  });
  root.querySelectorAll("[data-floor-pick]").forEach((btn) => {
    btn.addEventListener("click", () => selectFloorId(btn.dataset.floorPick));
  });
  root.querySelector("#btn-toggle-surface-pins")?.addEventListener("click", () => {
    state.showSurfacePinsOnDungeon = !state.showSurfacePinsOnDungeon;
    renderView();
  });
  // CSP-safe error & offline status handler for underground floor tile images (never use inline onerror=!)
  const tileImgs = Array.from(root.querySelectorAll(".map-floor-tile"));
  const tileBanner = root.querySelector("#map-tile-status-banner");
  const tileBannerMsg = root.querySelector("#map-tile-status-msg");
  const tileRetryBtn = root.querySelector("#btn-retry-floor-tiles");
  let pendingRetryCount = 0;
  tileBanner?.addEventListener("click", (e) => e.stopPropagation());
  tileBanner?.addEventListener("mousedown", (e) => e.stopPropagation());
  const updateTileBannerState = () => {
    if (!tileBanner || !tileImgs.length) return;
    const failed = tileImgs.filter((im) => im.dataset.tileFailed === "1").length;
    if (tileRetryBtn) {
      tileRetryBtn.disabled = pendingRetryCount > 0 || failed === 0;
    }
    if (failed > 0) {
      tileBanner.classList.remove("hidden");
      if (tileBannerMsg) {
        tileBannerMsg.textContent = t("quests.tile_failed", {
          failed,
          total: tileImgs.length,
        });
      }
    } else if (pendingRetryCount === 0) {
      tileBanner.classList.add("hidden");
    }
  };
  tileImgs.forEach((img) => {
    img.addEventListener("error", () => {
      if (img.dataset.tileRetrying === "1") {
        delete img.dataset.tileRetrying;
        pendingRetryCount = Math.max(0, pendingRetryCount - 1);
      }
      img.dataset.tileFailed = "1";
      img.style.display = "none";
      updateTileBannerState();
    });
    img.addEventListener("load", () => {
      if (img.dataset.tileRetrying === "1") {
        delete img.dataset.tileRetrying;
        pendingRetryCount = Math.max(0, pendingRetryCount - 1);
      }
      if (img.dataset.tileFailed === "1") {
        delete img.dataset.tileFailed;
      }
      img.style.display = "";
      updateTileBannerState();
    });
  });
  tileRetryBtn?.addEventListener("click", (e) => {
    e.stopPropagation();
    if (pendingRetryCount > 0) return;
    const failedImgs = tileImgs.filter((im) => im.dataset.tileFailed === "1");
    if (!failedImgs.length) return;
    const nonce = Date.now();
    pendingRetryCount = failedImgs.length;
    if (tileRetryBtn) tileRetryBtn.disabled = true;
    failedImgs.forEach((img) => {
      const baseSrc = img.dataset.tileSrc || img.getAttribute("src") || "";
      if (!baseSrc) {
        pendingRetryCount = Math.max(0, pendingRetryCount - 1);
        return;
      }
      delete img.dataset.tileFailed;
      img.dataset.tileRetrying = "1";
      img.style.display = "";
      const cleanBase = baseSrc.replace(/([?&])retry=[^&]*/g, "").replace(/[?&]$/, "");
      const sep = cleanBase.includes("?") ? "&" : "?";
      img.src = `${cleanBase}${sep}retry=${nonce}`;
    });
    updateTileBannerState();
  });
  root.querySelector("#btn-focus-dungeon")?.addEventListener("click", (e) => {
    e.stopPropagation();
    focusFloorBox(activeFloor);
    renderView();
  });
  root.querySelector("#btn-toggle-boss-run")?.addEventListener("click", async () => {
    await applyConfirmedBossRunState(ctx, !bossRunActive);
  });
  root.querySelector("#btn-basket-floor-bosses")?.addEventListener("click", () => {
    let addedCnt = 0;
    for (const dp of floorBossPins) {
      const key = `dg:${dp.pin_id}`;
      const exists = (state.selectedMapNodes || []).some((n) => n.key === key && n.map_id === state.selectedMapId);
      if (!exists) {
        toggleSelectedMapNode(state, {
          key,
          map_id: state.selectedMapId,
          floor_id: dp.floor_id,
          nx: dp.nx,
          ny: dp.ny,
          label: dp.name_ko.slice(0, 22),
          category: "item",
          memo: dp.note_ko || "",
          color: "#FF5A6E",
        });
        addedCnt += 1;
      }
    }
    toast(
      addedCnt > 0
        ? `현재 층 보스 ${addedCnt}곳을 선택 바구니에 담았습니다! [최단 동선 계산]으로 보스런 루트를 만들 수 있습니다.`
        : "현재 층의 모든 보스 지점이 이미 선택 바구니에 담겨 있습니다."
    );
    renderView();
  });
  root.querySelectorAll("[data-dg-layer]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const k = btn.dataset.dgLayer;
      if (k === "boss_spawn") {
        await applyConfirmedBossRunState(ctx, !bossRunActive);
        return;
      }
      state.dungeonLayers[k] = !state.dungeonLayers[k];
      renderView();
    });
  });
  root.querySelectorAll("[data-dg-pin-id]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (state.calibratingPin || state.bookmarkMode || state.tempBookmarkMode) return;
      const dpid = btn.dataset.dgPinId;
      const dp = floorDungeonPins.find((p) => p.pin_id === dpid);
      if (!dp) return;
      if (e.shiftKey) {
        const added = toggleSelectedMapNode(state, {
          key: `dg:${dp.pin_id}`,
          map_id: state.selectedMapId,
          floor_id: dp.floor_id,
          nx: dp.nx,
          ny: dp.ny,
          label: dp.name_ko.slice(0, 22),
          category: dp.kind === "key_spawn" || dp.kind === "entrance" ? "key" : "bookmark",
          memo: dp.note_ko || "",
          color: dp.kind === "key_spawn" ? "#FBBF24" : dp.kind === "entrance" ? "#10B981" : "#EF4444",
        });
        toast(added ? `선택 바구니에 [${dp.name_ko}] 추가` : `[${dp.name_ko}] 선택 해제`);
        renderView();
        return;
      }
      state.selectedDungeonPinId = dpid;
      state.selectedBookmarkId = null;
      state.selectedTempBookmarkId = null;
      renderView();
    });
  });
  root.querySelector("#btn-dg-pin-temp")?.addEventListener("click", async () => {
    if (!selDungeonPin) return;
    try {
      const res = await api.saveTempMapBookmark({
        map_id: state.selectedMapId,
        floor_id: selDungeonPin.floor_id || activeFloor.floor_id || "surface",
        nx: selDungeonPin.nx,
        ny: selDungeonPin.ny,
        label: selDungeonPin.name_ko.slice(0, 22),
      });
      state.mapData = res.map || (await api.mapPins(state.selectedMapId));
      toast(`방향 HUD에 [${selDungeonPin.name_ko}] 임시 핑을 추가했습니다!`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-dg-pin-basket")?.addEventListener("click", () => {
    if (!selDungeonPin) return;
    const added = toggleSelectedMapNode(state, {
      key: `dg:${selDungeonPin.pin_id}`,
      map_id: state.selectedMapId,
      floor_id: selDungeonPin.floor_id || activeFloor.floor_id || "surface",
      nx: selDungeonPin.nx,
      ny: selDungeonPin.ny,
      label: selDungeonPin.name_ko.slice(0, 22),
      category: selDungeonPin.kind === "key_spawn" || selDungeonPin.kind === "entrance" ? "key" : "bookmark",
      memo: selDungeonPin.note_ko || "",
      color: selDungeonPin.kind === "key_spawn" ? "#FBBF24" : selDungeonPin.kind === "entrance" ? "#10B981" : "#EF4444",
    });
    toast(added ? `선택 바구니에 [${selDungeonPin.name_ko}] 담았습니다 (총 ${state.selectedMapNodes.length}곳)` : "선택 바구니에서 제거했습니다.");
    renderView();
  });
  root.querySelector("#btn-dg-pin-perm")?.addEventListener("click", async () => {
    if (!selDungeonPin) return;
    const pinFloor = selDungeonPin.floor_id || activeFloor.floor_id || "surface";
    if (pinFloor !== "surface") {
      toast(
        "영구 북마크는 지상(surface) 지점만 저장할 수 있습니다. 지하 지점은 [◈ HUD 임시 핑] 또는 [🧺 다중 선택 담기]를 사용해 주세요.",
        "err"
      );
      return;
    }
    try {
      const res = await api.saveMapBookmark({
        map_id: state.selectedMapId,
        floor_id: pinFloor,
        nx: selDungeonPin.nx,
        ny: selDungeonPin.ny,
        label: selDungeonPin.name_ko.slice(0, 24),
        category: selDungeonPin.kind === "key_spawn" || selDungeonPin.kind === "entrance" ? "key" : "bookmark",
        memo: selDungeonPin.note_ko || "",
        shared: true,
      });
      state.mapData = res.map || (await api.mapPins(state.selectedMapId));
      toast(`[${selDungeonPin.name_ko}] 영구 북마크를 저장했습니다.`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelectorAll("[data-mf-layer]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.mfLayer;
      state.mfMapLayers[k] = !state.mfMapLayers[k];
      renderView();
    });
  });
  bindMapLootLayerEvents(root, ctx);
  root.querySelector("#map-floor-ctrl")?.addEventListener("click", (e) => e.stopPropagation());
  root.querySelector("#map-floor-ctrl")?.addEventListener("mousedown", (e) => e.stopPropagation());
  root.querySelectorAll("[data-pin-idx]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (state.calibratingPin || state.bookmarkMode || state.tempBookmarkMode) return;
      state.selectedDungeonPinId = null;
      state.selectedBookmarkId = null;
      state.selectedTempBookmarkId = null;
      state.selectedPinIdx = Number(btn.dataset.pinIdx);
      renderView();
    });
  });
  root.querySelectorAll("[data-bm-id]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (state.calibratingPin || state.bookmarkMode || state.tempBookmarkMode) return;
      state.selectedDungeonPinId = null;
      state.selectedTempBookmarkId = null;
      state.selectedBookmarkId = Number(btn.dataset.bmId);
      renderView();
    });
  });
  root.querySelectorAll("[data-temp-bm-id]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (state.calibratingPin || state.bookmarkMode || state.tempBookmarkMode) return;
      state.selectedDungeonPinId = null;
      state.selectedBookmarkId = null;
      state.selectedTempBookmarkId = Number(btn.dataset.tempBmId);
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
      pin_id: selPin.pin_id || "",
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
      const res = await api.resetMapPinOverride({
        map_id: state.selectedMapId,
        quest_id: selPin.quest_id,
        pin_id: selPin.pin_id || "",
      });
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
    const cont = root.querySelector("#bm-continuous");
    if (c) state.bmDraft.category = c.value;
    if (l) state.bmDraft.label = l.value;
    if (m) state.bmDraft.memo = m.value;
    if (s) state.bmDraft.shared = Boolean(s.checked);
    if (cont) state.bmDraft.continuous = Boolean(cont.checked);
  };
  root.querySelector("#bm-cat")?.addEventListener("change", () => {
    syncBmDraft();
    renderView();
  });
  root.querySelector("#bm-label")?.addEventListener("input", syncBmDraft);
  root.querySelector("#bm-memo")?.addEventListener("input", syncBmDraft);
  root.querySelector("#bm-shared")?.addEventListener("change", syncBmDraft);
  root.querySelector("#bm-continuous")?.addEventListener("change", syncBmDraft);

  root.querySelector("#btn-add-gather-bm")?.addEventListener("click", () => {
    if (activeFloor.is_dungeon) {
      toast(
        "영구 채집 북마크는 지상(surface) 지도에서만 저장할 수 있습니다. 지하 층은 [+ 내 핑 (임시)]을 사용해 주세요.",
        "err"
      );
      return;
    }
    state.calibratingPin = null;
    state.tempBookmarkMode = false;
    if (
      state.bookmarkMode &&
      !state.bookmarkMode.relocateId &&
      state.bmDraft.category === "gathering"
    ) {
      state.bookmarkMode = null;
    } else {
      state.bmDraft.category = "gathering";
      state.bmDraft.continuous = true;
      state.bookmarkMode = { map_id: state.selectedMapId, relocateId: null };
    }
    renderView();
  });
  root.querySelector("#btn-add-bm")?.addEventListener("click", () => {
    if (activeFloor.is_dungeon) {
      toast(
        "영구 북마크는 지상(surface) 지도에서만 저장할 수 있습니다. 지하 층은 [+ 내 핑 (임시)]을 사용해 주세요.",
        "err"
      );
      return;
    }
    state.calibratingPin = null;
    state.tempBookmarkMode = false;
    if (
      state.bookmarkMode &&
      !state.bookmarkMode.relocateId &&
      state.bmDraft.category !== "gathering"
    ) {
      state.bookmarkMode = null;
    } else {
      if (state.bmDraft.category === "gathering") state.bmDraft.category = "bookmark";
      state.bookmarkMode = { map_id: state.selectedMapId, relocateId: null };
    }
    renderView();
  });
  root.querySelector("#btn-add-temp-bm")?.addEventListener("click", () => {
    state.calibratingPin = null;
    state.bookmarkMode = null;
    state.tempBookmarkMode = !state.tempBookmarkMode;
    renderView();
  });
  root.querySelector("#btn-cancel-temp-bm")?.addEventListener("click", () => {
    state.tempBookmarkMode = false;
    renderView();
  });
  root.querySelector("#temp-bm-label")?.addEventListener("input", (e) => {
    state.tempBmLabel = e.target.value;
  });
  root.querySelector("#btn-delete-temp-bm")?.addEventListener("click", async () => {
    if (!selTemp) return;
    try {
      const res = await api.deleteTempMapBookmark(selTemp.temp_id);
      state.selectedTempBookmarkId = null;
      state.mapData = res.map || (await api.mapPins(state.selectedMapId));
      toast(res.message);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-clear-temp-bms")?.addEventListener("click", async () => {
    try {
      const res = await api.clearTempMapBookmarks(state.selectedMapId);
      state.selectedTempBookmarkId = null;
      state.mapData = res.map || (await api.mapPins(state.selectedMapId));
      toast(res.message);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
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
  if (wrapEl && mapImgEl) {
    const syncNaturalAspect = () => {
      if (mapImgEl.naturalWidth > 0 && mapImgEl.naturalHeight > 0) {
        wrapEl.style.aspectRatio = `${mapImgEl.naturalWidth} / ${mapImgEl.naturalHeight}`;
      }
    };
    if (mapImgEl.complete) syncNaturalAspect();
    else mapImgEl.addEventListener("load", syncNaturalAspect, { once: true });
  }
  const minFloorY =
    activeFloor?.is_dungeon && Array.isArray(activeFloor?.box_norm)
      ? Math.min(0, Number(activeFloor.box_norm[1]) || 0)
      : 0;
  const applyTransform = () => {
    if (!wrapEl || !stageEl) return;
    const w = wrapEl.clientWidth || 1;
    const h = wrapEl.clientHeight || 1;
    const maxTx = 0;
    const minTx = Math.min(0, w - w * mv.zoom);
    const maxTy = minFloorY < 0 ? Math.ceil((-minFloorY + 0.06) * h * mv.zoom) : 0;
    const minTy = Math.min(0, h - h * mv.zoom);
    mv.tx = Math.max(minTx, Math.min(maxTx, mv.tx));
    mv.ty = Math.max(minTy, Math.min(maxTy, mv.ty));
    stageEl.style.transform = `translate(${mv.tx.toFixed(1)}px, ${mv.ty.toFixed(1)}px) scale(${mv.zoom.toFixed(3)})`;
    const isc = (1 / Math.max(1, Math.pow(mv.zoom, 0.65))).toFixed(3);
    stageEl.style.setProperty("--map-pin-scale", isc);
    const zLbl = root.querySelector("#map-zoom-pct");
    if (zLbl) zLbl.textContent = `${Math.round(mv.zoom * 100)}%`;
  };
  const setZoomAround = (nextZoom, clientX, clientY) => {
    if (!wrapEl) return;
    const rect = wrapEl.getBoundingClientRect();
    const clamped = Math.max(1.0, Math.min(6.5, nextZoom));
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
  let panRafId = 0;
  const scheduleTransform = () => {
    if (panRafId) return;
    panRafId = window.requestAnimationFrame(() => {
      panRafId = 0;
      applyTransform();
    });
  };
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
      scheduleTransform();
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
  window.addEventListener(
    "resize",
    () => {
      if (foldEl && typeof state.mapFiltersUserFoldChoice !== "boolean") {
        evaluateAutoMapFoldAtScrollZero(false);
      }
    },
    { signal: dragAbort.signal }
  );

  // Map click handler (works accurately at ANY zoom/pan level via stageEl bounding rect!)
  wrapEl?.addEventListener("click", async (e) => {
    if (draggedDist > 6) {
      draggedDist = 0;
      return;
    }
    if (!state.calibratingPin && !state.bookmarkMode && !state.tempBookmarkMode) return;
    const rect = (stageEl || wrapEl).getBoundingClientRect();
    const minClickY = minFloorY < 0 ? minFloorY - 0.015 : 0.01;
    const nx = Math.max(0.01, Math.min(0.99, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(minClickY, Math.min(0.99, (e.clientY - rect.top) / rect.height));

    if (state.tempBookmarkMode) {
      const lbl = (root.querySelector("#temp-bm-label")?.value || state.tempBmLabel || "").trim();
      state.tempBookmarkMode = false;
      state.tempBmLabel = "";
      try {
        const res = await api.saveTempMapBookmark({
          map_id: state.selectedMapId,
          floor_id: activeFloor.floor_id || "surface",
          nx: Number(nx.toFixed(4)),
          ny: Number(ny.toFixed(4)),
          label: lbl,
        });
        state.mapData = res.map;
        state.selectedBookmarkId = null;
        state.selectedTempBookmarkId = res.temp_bookmark?.temp_id || null;
        toast(res.message);
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
      return;
    }

    if (state.calibratingPin) {
      const target = state.calibratingPin;
      state.calibratingPin = null;
      try {
        const res = await api.saveMapPinOverride({
          map_id: target.map_id,
          quest_id: target.quest_id,
          pin_id: target.pin_id || "",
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
      const keepOpen = !mode.relocateId && Boolean(state.bmDraft.continuous);
      if (!keepOpen) {
        state.bookmarkMode = null;
      }
      try {
        const res = await api.saveMapBookmark({
          bookmark_id: mode.relocateId || undefined,
          map_id: mode.map_id,
          floor_id: activeFloor.floor_id || "surface",
          nx: Number(nx.toFixed(4)),
          ny: Number(ny.toFixed(4)),
          label: state.bmDraft.label,
          category: state.bmDraft.category,
          memo: state.bmDraft.memo,
          shared: state.bmDraft.shared !== false,
        });
        state.mapData = res.map;
        state.selectedBookmarkId = res.bookmark?.bookmark_id || res.bookmark_id || null;
        if (!mode.relocateId && !keepOpen) {
          state.bmDraft.label = "";
          state.bmDraft.memo = "";
        }
        toast(
          keepOpen
            ? `${res.message || "채집 장소를 저장했습니다."} (연속 찍기 중 · 지도를 계속 클릭해 추가하세요)`
            : res.message || "영구 북마크를 저장했습니다."
        );
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    }
  });
}
