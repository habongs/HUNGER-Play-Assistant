/* ==================== v4.8.29: Multi-Item Cumulative Node Layers, Batch Pinning, Squad Share & Confirmed Boss Sync ==================== */
import { getLang, localizedItemName, localizedMapName, t } from "./i18n.js";

export const MAX_ROUTE_NODES = 24;
export const MAX_PERM_BOOKMARK_BATCH = 30;
const COORD_MIN = -0.10;
const COORD_MAX = 1.02;

const GRAPHEME_SEGMENTER =
  typeof Intl !== "undefined" && typeof Intl.Segmenter === "function"
    ? new Intl.Segmenter(undefined, { granularity: "grapheme" })
    : null;

function sanitizeWellFormedUnicode(str) {
  const s = String(str ?? "");
  if (typeof s.toWellFormed === "function") {
    return s.toWellFormed();
  }
  let out = "";
  for (let i = 0; i < s.length; i++) {
    const code = s.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = i + 1 < s.length ? s.charCodeAt(i + 1) : 0;
      if (next >= 0xdc00 && next <= 0xdfff) {
        out += s[i] + s[i + 1];
        i++;
      } else {
        out += "\uFFFD";
      }
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      out += "\uFFFD";
    } else {
      out += s[i];
    }
  }
  return out;
}

export function truncateGraphemesSafe(rawStr, maxGraphemes) {
  const limit = Math.max(1, Number(maxGraphemes) || 20);
  const clean = sanitizeWellFormedUnicode(rawStr);
  if (!clean) return "";
  if (GRAPHEME_SEGMENTER) {
    let out = "";
    let cnt = 0;
    for (const seg of GRAPHEME_SEGMENTER.segment(clean)) {
      if (cnt >= limit) break;
      out += seg.segment;
      cnt++;
    }
    return sanitizeWellFormedUnicode(out);
  }
  return sanitizeWellFormedUnicode(Array.from(clean).slice(0, limit).join(""));
}

function stripSquadPrefix(lbl) {
  return String(lbl ?? "").replace(/^\[스쿼드\]\s*/, "").trim();
}

function peekSquadRouteTargetMap(rawText) {
  const trimmed = String(rawText ?? "").trim();
  if (!trimmed || !/^PA-ROUTE:v1:/i.test(trimmed)) return null;
  const cleaned = trimmed
    .slice("PA-ROUTE:v1:".length)
    .replace(/-/g, "+")
    .replace(/_/g, "/");
  if (!cleaned || /[^A-Za-z0-9+/=]/.test(cleaned)) return null;
  const pad = cleaned.length % 4 ? "=".repeat(4 - (cleaned.length % 4)) : "";
  try {
    const bin = atob(cleaned + pad);
    const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
    const parsed = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
    if (!parsed || typeof parsed !== "object" || parsed.v !== 1) return null;
    const m = String(parsed.m ?? "").trim().toLowerCase();
    return m || null;
  } catch (_) {
    return null;
  }
}

function isValidMapCoord(v) {
  return typeof v === "number" && Number.isFinite(v) && v >= COORD_MIN && v <= COORD_MAX;
}

export function isBossRunActiveInMapData(mapData) {
  const cfg = mapData?.ingame_nodes_config;
  return Boolean(
    cfg &&
      cfg.enabled === true &&
      Array.isArray(cfg.presets) &&
      cfg.presets.includes("bosses")
  );
}

export function encodeSquadRouteCode(mapId, pickedNodes) {
  const picked = Array.isArray(pickedNodes) ? pickedNodes : [];
  if (!picked.length) {
    throw new Error("공유할 지점을 먼저 1곳 이상 선택해 주세요.");
  }
  if (picked.length > MAX_ROUTE_NODES) {
    throw new Error(`${picked.length}곳 선택 · 최대 ${MAX_ROUTE_NODES}곳까지 공유 가능`);
  }
  const mid = String(mapId || "").trim().toLowerCase();
  if (!mid) {
    throw new Error("공유할 지도 식별자(map_id)가 없습니다.");
  }
  const serialized = picked.map((x, idx) => {
    const nx = Number(x?.nx);
    const ny = Number(x?.ny);
    if (!isValidMapCoord(nx) || !isValidMapCoord(ny)) {
      throw new Error(`지점 #${idx + 1}의 좌표가 허용 범위(${COORD_MIN}~${COORD_MAX})를 벗어났습니다.`);
    }
    const floorId = String(x?.floor_id ?? "surface").trim() || "surface";
    const cat = String(x?.category ?? "item").trim() || "item";
    const baseLabel =
      x?.raw_label != null && String(x.raw_label).trim() !== ""
        ? String(x.raw_label).trim()
        : stripSquadPrefix(x?.label ?? "지점") || "지점";
    const lbl = truncateGraphemesSafe(baseLabel, 20) || "지점";
    return [
      lbl,
      Math.round(nx * 10000) / 10000,
      Math.round(ny * 10000) / 10000,
      floorId,
      cat,
    ];
  });
  const compact = { v: 1, m: mid, n: serialized };
  const bytes = new TextEncoder().encode(JSON.stringify(compact));
  let bin = "";
  for (let i = 0; i < bytes.length; i++) {
    bin += String.fromCharCode(bytes[i]);
  }
  const b64 = btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return {
    code: `PA-ROUTE:v1:${b64}`,
    count: serialized.length,
    map_id: mid,
  };
}

export function decodeSquadRouteCode(rawText, options = {}) {
  const trimmed = String(rawText ?? "").trim();
  if (!trimmed) {
    throw new Error("공유 코드가 비어 있습니다.");
  }
  if (!/^PA-ROUTE:v1:/i.test(trimmed)) {
    throw new Error("지원하지 않는 공유 코드 버전이거나 형식이 아닙니다 (PA-ROUTE:v1: 필요).");
  }
  const cleaned = trimmed
    .slice("PA-ROUTE:v1:".length)
    .replace(/-/g, "+")
    .replace(/_/g, "/");
  if (!cleaned || /[^A-Za-z0-9+/=]/.test(cleaned)) {
    throw new Error("공유 코드 Base64 문자열이 손상되었습니다.");
  }
  const pad = cleaned.length % 4 ? "=".repeat(4 - (cleaned.length % 4)) : "";
  let parsed;
  try {
    const bin = atob(cleaned + pad);
    const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
    parsed = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
  } catch (_) {
    throw new Error("공유 코드 디코딩 또는 JSON 해석에 실패했습니다.");
  }
  if (!parsed || typeof parsed !== "object" || parsed.v !== 1) {
    throw new Error("지원하지 않는 공유 코드 버전(v=1 필요)입니다.");
  }
  const targetMap = String(parsed.m ?? "").trim().toLowerCase();
  if (!targetMap) {
    throw new Error("공유 코드에 지도 정보(m)가 없습니다.");
  }
  if (options.allowedMaps instanceof Set && (options.allowedMaps.size === 0 || !options.allowedMaps.has(targetMap))) {
    throw new Error(`현재 게임에서 지원하지 않는 지도(${targetMap}) 공유 코드입니다.`);
  }
  if (!Array.isArray(parsed.n) || parsed.n.length === 0) {
    throw new Error("유효한 노드 목록(n)이 비어 있습니다.");
  }
  if (parsed.n.length > MAX_ROUTE_NODES) {
    throw new Error(`${parsed.n.length}곳 포함됨 · 최대 ${MAX_ROUTE_NODES}곳까지 가져오기 가능`);
  }
  const allowedFloors =
    options.allowedFloorsByMap instanceof Map ? options.allowedFloorsByMap.get(targetMap) : null;
  if (options.requireTargetFloors && (!(allowedFloors instanceof Set) || allowedFloors.size === 0)) {
    throw new Error(`대상 지도(${targetMap})의 층 정보를 확인할 수 없어 가져오기를 중단했습니다.`);
  }
  const seenInBatch = new Map();
  const nodes = [];
  for (let i = 0; i < parsed.n.length; i++) {
    const row = parsed.n[i];
    if (!Array.isArray(row) || row.length < 3) {
      throw new Error(`항목 #${i + 1} 형식이 올바르지 않습니다.`);
    }
    const [lbl, nx, ny, fid, cat] = row;
    if (!isValidMapCoord(nx) || !isValidMapCoord(ny)) {
      throw new Error(`항목 #${i + 1} 좌표가 허용 범위(${COORD_MIN}~${COORD_MAX})를 벗어났습니다.`);
    }
    if (fid !== undefined && fid !== null && typeof fid !== "string") {
      throw new Error(`항목 #${i + 1} 층 정보(floor_id) 형식이 올바르지 않습니다.`);
    }
    if (typeof lbl === "string" && typeof lbl.isWellFormed === "function" && !lbl.isWellFormed()) {
      throw new Error(`항목 #${i + 1} 이름에 손상된 유니코드가 포함되어 있습니다.`);
    }
    const floorId = fid === undefined || fid === null || String(fid).trim() === "" ? "surface" : String(fid).trim();
    if (allowedFloors instanceof Set && allowedFloors.size > 0 && !allowedFloors.has(floorId)) {
      throw new Error(`항목 #${i + 1}의 층('${floorId}')이 지도 '${targetMap}'에 존재하지 않습니다.`);
    }
    const category = String(cat ?? "item").trim() || "item";
    const cleanRaw = stripSquadPrefix(sanitizeWellFormedUnicode(lbl ?? "")) || `지점 #${i + 1}`;
    const rawTrunc = truncateGraphemesSafe(cleanRaw, 20) || `지점 #${i + 1}`;
    const dispShort = truncateGraphemesSafe(rawTrunc, 16) || rawTrunc;
    const nx4 = (Math.round(nx * 10000) / 10000).toFixed(4);
    const ny4 = (Math.round(ny * 10000) / 10000).toFixed(4);
    const baseSig = `${targetMap}|${floorId}|${nx4}|${ny4}|${category}`;
    const occ = (seenInBatch.get(baseSig) || 0) + 1;
    seenInBatch.set(baseSig, occ);
    nodes.push({
      key: `sq:${baseSig}#${occ}`,
      map_id: targetMap,
      floor_id: floorId,
      nx: Math.round(nx * 10000) / 10000,
      ny: Math.round(ny * 10000) / 10000,
      raw_label: rawTrunc,
      label: `[스쿼드] ${dispShort}`,
      category,
      memo: "스쿼드 공유 루트",
      color: "#38BDF8",
    });
  }
  return { map_id: targetMap, nodes };
}

export function importSquadRouteIntoState(state, rawText, options = {}) {
  ensureMultiNodeState(state);
  const decoded = decodeSquadRouteCode(rawText, options);
  const { map_id: targetMap, nodes: incoming } = decoded;
  const otherMapNodes = state.selectedMapNodes.filter((n) => n.map_id !== targetMap);
  const curMapNodes = state.selectedMapNodes.filter((n) => n.map_id === targetMap).slice();
  let added = 0;
  for (const cand of incoming) {
    const dupByKey = curMapNodes.some((x) => x.key === cand.key);
    if (dupByKey) continue;
    curMapNodes.push(cand);
    added += 1;
  }
  if (curMapNodes.length > MAX_ROUTE_NODES) {
    throw new Error(
      `${curMapNodes.length}곳 선택됨 · 지도당 최대 ${MAX_ROUTE_NODES}곳까지 담을 수 있습니다.`
    );
  }
  state.selectedMapNodes = [...otherMapNodes, ...curMapNodes];
  return {
    map_id: targetMap,
    decoded_count: incoming.length,
    added_count: added,
    total_map_count: curMapNodes.length,
  };
}

export async function applyConfirmedBossRunState(ctx, wantActive) {
  const { state, api, toast, renderView } = ctx;
  if (state._bossSaveInFlight) return false;
  const desired = Boolean(wantActive);
  const reqSeq = (state._bossSaveSeq = (state._bossSaveSeq || 0) + 1);
  const reqGameId = state.health?.game?.game_id || "";
  const reqProfileId = state.activeProfileId;
  const reqMapId = state.selectedMapId;
  state._bossSaveInFlight = true;
  renderView();

  const isSameSession = () =>
    state._bossSaveSeq === reqSeq &&
    (state.health?.game?.game_id || "") === reqGameId &&
    state.activeProfileId === reqProfileId;

  const commitVerifiedConfig = (payload, viaRecheck = false) => {
    if (!isSameSession()) return false;
    if (state.selectedMapId === reqMapId && payload.map) {
      state.mapData = payload.map;
    } else if (state.mapData) {
      state.mapData = { ...state.mapData, ingame_nodes_config: payload.config };
    }
    const actualOn =
      payload.config.enabled === true &&
      Array.isArray(payload.config.presets) &&
      payload.config.presets.includes("bosses");
    if (state.dungeonLayers) {
      state.dungeonLayers.boss_spawn = actualOn;
    }
    if (actualOn !== desired) {
      toast(t("share.boss_mismatch"), "err");
      return false;
    }
    if (actualOn) {
      if (payload.re_enabled_others && Number(payload.re_enabled_other_count) > 0) {
        toast(t("share.boss_saved_on_others", { count: payload.re_enabled_other_count }));
      } else {
        toast(t(viaRecheck ? "share.boss_saved_on_recheck" : "share.boss_saved_on"));
      }
    } else {
      toast(t(viaRecheck ? "share.boss_saved_off_recheck" : "share.boss_saved_off"));
    }
    return true;
  };

  const recheckOnce = async () => {
    try {
      const chk = await api.getInGameMapNodes(reqMapId);
      if (
        chk &&
        chk.ok === true &&
        chk.config &&
        typeof chk.config.enabled === "boolean" &&
        Array.isArray(chk.config.presets)
      ) {
        return commitVerifiedConfig(chk, true);
      }
    } catch (_) {}
    if (isSameSession()) {
      toast("저장 여부를 확인할 수 없습니다.", "err");
    }
    return false;
  };

  try {
    const res = await api.setInGameMapNodes({
      map_id: reqMapId,
      set_preset: { key: "bosses", active: desired },
    });
    if (res && res.ok === false) {
      if (isSameSession()) {
        toast(res.error || "보스런 설정 저장에 실패했습니다.", "err");
      }
      return false;
    }
    const validShape =
      res &&
      res.ok === true &&
      res.config &&
      typeof res.config.enabled === "boolean" &&
      Array.isArray(res.config.presets);
    if (!validShape) {
      return await recheckOnce();
    }
    const actualOn = res.config.enabled === true && res.config.presets.includes("bosses");
    if (actualOn !== desired) {
      return await recheckOnce();
    }
    return commitVerifiedConfig(res, false);
  } catch (err) {
    if (err?.definiteFailure) {
      if (isSameSession()) {
        toast(`보스런 설정 저장 실패: ${err.message}`, "err");
      }
      return false;
    }
    return await recheckOnce();
  } finally {
    if (state._bossSaveSeq === reqSeq) {
      state._bossSaveInFlight = false;
      renderView();
    }
  }
}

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
  const l = getLang();
  if (floorId.includes("upper")) return l === "en" ? "Upper" : l === "zh" ? "上层" : l === "ja" ? "上層" : "상층";
  if (floorId.includes("middle")) return l === "en" ? "Mid" : l === "zh" ? "中层" : l === "ja" ? "中層" : "중층";
  if (floorId.includes("lower")) return l === "en" ? "Lower" : l === "zh" ? "下层" : l === "ja" ? "下層" : "하층";
  return l === "en" ? "UG" : l === "zh" ? "地牢" : l === "ja" ? "地下" : "던전";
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
    if (sp?.item_name || sp?.item_name_ko) existing.name_ko = sp.item_name || sp.item_name_ko;
    return existing;
  }
  const usedCols = new Set(state.mapLootLayers.map((l) => l.color));
  const color =
    LOOT_LAYER_PALETTE.find((c) => !usedCols.has(c)) ||
    LOOT_LAYER_PALETTE[state.mapLootLayers.length % LOOT_LAYER_PALETTE.length];
  const entry = {
    item_id: itemId,
    name_ko: sp?.item_name || sp?.item_name_ko || sp?.item_ko || labelHint || itemId,
    color,
    visible: true,
    map_id: mid,
    spawnsData: sp,
  };
  state.mapLootLayers.push(entry);
  return entry;
}

export async function syncLootLayersToInGameMap(state, api) {
  ensureMultiNodeState(state);
  if (!api.setInGameMapNodes) return;
  const visibleIds = state.mapLootLayers
    .filter((l) => l.visible !== false)
    .map((l) => l.item_id)
    .filter(Boolean);
  try {
    const res = await api.setInGameMapNodes({
      map_id: state.selectedMapId,
      item_ids: visibleIds,
    });
    if (res?.map) state.mapData = res.map;
  } catch (_) {}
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
        if (sp?.item_name || sp?.item_name_ko) layer.name_ko = sp.item_name || sp.item_name_ko;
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
            🗺 <span data-no-i18n="1">${esc(m.map_name || localizedMapName(m.map_id, m.map_name_ko, ""))}</span> <strong class="mono" style="color:var(--green); margin-left:3px">${m.spot_count}곳</strong>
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
            const sKindDisp = s.source_kind_label || s.source_kind_ko || s.source_kind;
            const sNameDisp = s.source_name || s.source_name_ko || s.source_name_en || "";
            const pctTxt =
              s.drop_chance_pct != null
                ? `${s.drop_chance_pct.toFixed(s.drop_chance_pct >= 10 ? 1 : 2)}%${s.odds_label && !s.odds_label.includes("%") ? ` (${s.odds_label})` : ""}`
                : s.odds_label || sKindDisp;
            const profDisp = s.req_profession_label || s.req_profession_ko || "";
            const profBadge = profDisp
              ? `<span class="badge badge-neutral" style="color:#2DD4BF" data-no-i18n="1">${esc(profDisp)} Lv.${s.req_level || 1}</span>`
              : "";
            const rollsBadge = s.rolls_label ? `<span class="badge badge-neutral mono">${esc(s.rolls_label)}</span>` : "";
            const mapSummary = Object.entries(s.maps || {})
              .map(([mid, cnt]) => `${localizedMapName(mid, mid, mid)} ${cnt}`)
              .join(" · ");
            return `
              <div style="padding:7px 9px; border-radius:7px; background:var(--bg-1); border:1px solid var(--border); font-size:12px">
                <div class="row-between" style="gap:6px">
                  <div style="min-width:0">
                    <strong data-no-i18n="1">${esc(sNameDisp)}</strong>
                    <span class="muted" style="font-size:11px; margin-left:4px" data-no-i18n="1">${esc(sKindDisp)}</span>
                  </div>
                  <span class="badge mono" style="background:${col}1f; color:${col}; border:1px solid ${col}66; flex-shrink:0">${esc(pctTxt)}</span>
                </div>
                <div class="chip-row" style="gap:6px; margin-top:4px; flex-wrap:wrap; align-items:center">
                  ${profBadge}
                  ${rollsBadge}
                  ${mapSummary ? `<span class="muted mono" style="font-size:11px">📍 <span data-no-i18n="1">${esc(mapSummary)}</span></span>` : ""}
                  ${(s.note || s.note_ko) && !mapSummary ? `<span class="muted" style="font-size:11px">${esc(s.note || s.note_ko)}</span>` : ""}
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
      await syncLootLayersToInGameMap(state, api);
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

  // Also render active In-Game `M` Map preset nodes (`herbs`, `ores`, `craft_gather`, `keys_vaults`, `shortage`)
  // onto the Web map canvas so Web & In-Game `M` Map always match 1:1!
  const igCfg = state.mapData?.ingame_nodes_config || { enabled: true, presets: [], item_ids: [] };
  const igNodes = Array.isArray(state.mapData?.ingame_nodes) ? state.mapData.ingame_nodes : [];
  if (igCfg.enabled !== false && Array.isArray(igCfg.presets) && igCfg.presets.length > 0 && igNodes.length > 0) {
    ptDots += igNodes
      .filter(
        (n) =>
          !String(n.node_id || "").startsWith("it:") &&
          !String(n.node_id || "").startsWith("itc:") &&
          !(state.dungeonLayers && state.dungeonLayers[n.kind])
      )
      .map((n, idx) => {
        const nodeKey = `ig:${n.node_id || idx}`;
        const isPicked = pickedKeys.has(nodeKey);
        const col = n.color_hex || "#2DD4BF";
        const isDiamond = n.kind !== "container";
        const tip = `[인게임 M 지도 · ${n.kind_ko || "채집 노드"}] ${n.label}${n.detail_ko ? ` · ${n.detail_ko}` : ""} (클릭: 동선 바구니 담기)`;
        return `
          <button
            type="button"
            class="map-loot-spawn-dot ${isPicked ? "is-picked" : ""}"
            data-toggle-ig-node="${esc(nodeKey)}"
            data-ig-node-id="${esc(n.node_id || "")}"
            data-ig-node-idx="${idx}"
            title="${esc(tip)}"
            style="position:absolute; left:${(n.nx * 100).toFixed(2)}%; top:${(n.ny * 100).toFixed(2)}%; width:7px; height:7px; padding:0; border-radius:${isDiamond ? "2px" : "50%"}; background:${col}; border:1px solid #091217; box-shadow:0 0 3px ${col}aa; transform:translate(-50%,-50%) ${isDiamond ? "rotate(45deg) " : ""}scale(var(--map-pin-scale, 1)); z-index:${isPicked ? 20 : 12}; cursor:pointer"
          ></button>
        `;
      })
      .join("");
  }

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
        const size = p.source_kind === "key_spawn" ? 8 : 6;
        return `
          <button
            type="button"
            class="map-loot-spawn-dot ${isPicked ? "is-picked" : ""}"
            data-toggle-loot-node="${esc(nodeKey)}"
            data-node-layer-idx="${li}"
            data-node-pt-idx="${idx}"
            title="${esc(tip)}"
            style="position:absolute; left:${(p.nx * 100).toFixed(2)}%; top:${(p.ny * 100).toFixed(2)}%; width:${size}px; height:${size}px; padding:0; border-radius:${p.source_kind === "key_spawn" ? "2.5px" : "50%"}; background:${col}; border:1px solid #091217; box-shadow:0 0 3px ${col}99; opacity:${opacity}; transform:translate(-50%,-50%) scale(var(--map-pin-scale, 1)); z-index:${isPicked ? 20 : 11}; cursor:pointer"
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
        return `
        <button
          type="button"
          class="${isPicked ? "is-picked" : ""}"
          data-toggle-hs-node="${esc(nodeKey)}"
          data-hs-layer-idx="${li}"
          data-hs-idx="${hIdx}"
          title="[${esc(layer.name_ko)}${flTag ? ` · ${flTag}` : ""}] ${esc(h.label_ko)} ×${h.count} (${esc(h.sources_summary)}) — 클릭해 선택 바구니에 담거나, 더블클릭으로 즉시 핑 추가"
          style="position:absolute; left:${(h.nx * 100).toFixed(2)}%; top:${(h.ny * 100).toFixed(2)}%; padding:0.5px 3.5px; border-radius:999px; font-size:7px; line-height:1.25; font-weight:800; color:#091217; background:${layer.color}; border:1px solid ${isPicked ? "#53F291" : "#FFFBEB"}; box-shadow:0 0 4px ${layer.color}aa; transform:translate(-50%,-50%) scale(var(--map-pin-scale, 1)); z-index:${isPicked ? 21 : 15}; cursor:pointer; white-space:nowrap"
        >${isPicked ? "✓" : ""}H${h.rank}</button>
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
        🧭 <strong>추천 동선 · 예상 거리:</strong> ${optRes.ordered_nodes?.length || 0}곳 · 방문 구간 <strong style="color:#53F291">${optRes.total_meters}m</strong>
        ${optRes.saved_meters > 0 ? `(정렬 전 대비 ${optRes.saved_meters}m 단축)` : ""} · 층 이동 ${optRes.floor_transitions ?? 0}회
        ${
          optRes.recommended_extract
            ? ` · 추천 탈출구: <strong>${esc(optRes.recommended_extract.label)} (+${optRes.recommended_extract.leg_meters}m 별도${
                optRes.total_with_extract_meters != null ? `, 탈출 포함 약 ${optRes.total_with_extract_meters}m` : ""
              })</strong>`
            : ""
        }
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
  const igCfg = state.mapData?.ingame_nodes_config || { enabled: true, presets: [], item_ids: [] };
  const igPresets = new Set(Array.isArray(igCfg.presets) ? igCfg.presets : []);
  const igCount = Array.isArray(state.mapData?.ingame_nodes) ? state.mapData.ingame_nodes.length : 0;
  const igEnabled = igCfg.enabled !== false;
  const presetDefs = [
    { key: "shortage", label: "부족 재료", symbol: "🎯", color: "#53F291" },
    { key: "bosses", label: "보스런 (보스 스폰)", symbol: "💀", color: "#FF5A6E" },
    { key: "extracts_spawns", label: "탈출구·스폰", symbol: "▲", color: "#53F291" },
    { key: "keys_vaults", label: "열쇠·잠금·금고", symbol: "🔑", color: "#C084FC" },
    { key: "loose_recipes", label: "바닥 도안·전리품", symbol: "✦", color: "#38BDF8" },
    { key: "traps", label: "위험 함정", symbol: "⚠", color: "#FB7185" },
    { key: "herbs", label: "약초·향신료", symbol: "🌿", color: "#4ADE80" },
    { key: "ores", label: "광석·채광", symbol: "⛏", color: "#FBBF24" },
    { key: "craft_gather", label: "섬유·화약·기계", symbol: "🧵", color: "#2DD4BF" },
    { key: "breakables", label: "파괴 지름길·모닥불", symbol: "🪓", color: "#A3E635" },
  ];

  const chips = results.length
    ? `<div class="chip-row" style="gap:5px; flex-wrap:wrap; margin-top:6px; align-items:center">
        ${results
          .slice(0, 12)
          .map((r) => {
            const added = activeIds.has(r.item_id);
            const col = colorById.get(r.item_id) || "#53F291";
            const nameDisp = r.name || localizedItemName(r) || r.name_ko || r.ko || r.item_id;
            const spots = r.total_spots ?? r.spot_count ?? 0;
            return `
          <button
            type="button"
            class="chip ${added ? "active" : ""}"
            data-toggle-loot-item="${esc(r.item_id)}"
            data-toggle-loot-ko="${esc(nameDisp)}"
            style="font-size:11.5px; ${added ? `border-color:${col}; box-shadow:inset 0 0 0 1px ${col}66` : ""}"
            title="${added ? "클릭해 웹·인게임 지도에서 제거" : "클릭해 웹 + 인게임 M 지도에 동시 추가"}"
          >
            <span style="color:${added ? col : "var(--green)"}; font-weight:800; margin-right:3px">${added ? "✓" : "+"}</span>
            <span data-no-i18n="1">${esc(nameDisp)}</span>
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
    <div style="margin-bottom:8px; padding:8px 10px; border-radius:8px; background:var(--bg-1); border:1px solid var(--border)">
      <div class="chip-row" style="gap:5px; margin-bottom:7px; align-items:center; flex-wrap:wrap">
        <span style="font-size:11.5px; font-weight:800; color:#2DD4BF; white-space:nowrap">🗺 인게임 M 지도 노드:</span>
        <button
          type="button"
          class="chip ${igEnabled && (igPresets.size > 0 || state.mapLootLayers.length > 0) ? "active" : ""}"
          id="btn-toggle-ingame-nodes-master"
          style="padding:2px 8px; font-size:11px; border-color:${igEnabled ? "rgba(45,212,191,0.55)" : "rgba(255,255,255,0.14)"}"
          title="게임 안 M 지도 오버레이에 선택한 채집·파밍 노드를 함께 띄웁니다 (인게임 Alt+G로도 즉시 전환)"
        >${igEnabled ? "인게임 표시 ON" : "인게임 표시 OFF"}</button>
        ${presetDefs
          .map((pd) => {
            const on = igEnabled && igPresets.has(pd.key);
            const busyAttr = pd.key === "bosses" && state._bossSaveInFlight ? "disabled" : "";
            return `<button
              type="button"
              class="chip ${on ? "active" : ""}"
              data-ig-preset="${pd.key}"
              ${busyAttr}
              style="padding:2px 8px; font-size:11px; border-color:${on ? pd.color : "rgba(255,255,255,0.14)"}"
              title="클릭 시 웹 지도와 인게임 M 지도에 [${pd.label}] 노드를 즉시 띄웁니다"
            ><span>${pd.symbol}</span> ${pd.label}</button>`;
          })
          .join("")}
        ${
          igPresets.size > 0 || state.mapLootLayers.length > 0
            ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-reset-ingame-nodes" style="padding:2px 7px; font-size:11px; color:#FB7185">비우기</button>`
            : ""
        }
        <span class="muted" style="font-size:10.5px; margin-left:auto">
          ${igCount > 0 ? `<strong style="color:#2DD4BF">M 지도 ${igCount}곳 활성</strong> · ` : ""}인게임 <kbd>Alt+G</kbd> 순환 · <kbd>Alt+Shift+B</kbd> 채집장소 저장
        </span>
      </div>
      <div style="display:flex; gap:6px; align-items:center; flex-wrap:wrap">
        <span style="font-size:12px; font-weight:700; color:#FDE68A; white-space:nowrap">🎯 개별 채집·파밍 노드</span>
        <input id="inp-map-loot-q" class="text-input" value="${esc(q)}" placeholder="보스 전리품·채집물·열쇠 검색 후 클릭하면 인게임 M 지도에 바로 표시 (예: 야수의 발, 역청피부, 라벤더, 금광석...)" style="font-size:12px; flex:1; min-width:190px; padding:4px 8px" />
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

  // In-Game `M` Map Node Master Toggle & 1-Click Gathering/Resource Presets
  root.querySelector("#btn-toggle-ingame-nodes-master")?.addEventListener("click", async () => {
    if (state._bossSaveInFlight) return;
    const curEn = state.mapData?.ingame_nodes_config?.enabled !== false;
    try {
      const res = await api.setInGameMapNodes({
        map_id: state.selectedMapId,
        enabled: !curEn,
      });
      if (!res || res.ok !== true || !res.config) {
        toast(res?.error || "인게임 지도 노드 표시 설정 저장에 실패했습니다.", "err");
        return;
      }
      if (res.map) state.mapData = res.map;
      if (state.dungeonLayers) {
        state.dungeonLayers.boss_spawn = isBossRunActiveInMapData(state.mapData);
      }
      toast(res.config.enabled ? "인게임 M 지도 노드 표시를 켰습니다." : "인게임 M 지도 노드 표시를 숨겼습니다.");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelectorAll("[data-ig-preset]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const preset = btn.dataset.igPreset;
      if (preset === "bosses") {
        const curOn = isBossRunActiveInMapData(state.mapData);
        await applyConfirmedBossRunState(ctx, !curOn);
        return;
      }
      try {
        const res = await api.setInGameMapNodes({
          map_id: state.selectedMapId,
          toggle_preset: preset,
        });
        if (!res || res.ok !== true || !res.config) {
          toast(res?.error || "프리셋 저장에 실패했습니다.", "err");
          return;
        }
        if (res.map) state.mapData = res.map;
        const activePresets = new Set(
          res.config.enabled !== false && Array.isArray(res.config.presets) ? res.config.presets : []
        );
        if (state.dungeonLayers) {
          state.dungeonLayers.boss_spawn = activePresets.has("bosses");
          if (preset === "extracts_spawns") {
            const on = activePresets.has("extracts_spawns");
            state.dungeonLayers.extraction = on;
            state.dungeonLayers.player_spawn = on;
          } else if (preset === "keys_vaults") {
            const on = activePresets.has("keys_vaults");
            state.dungeonLayers.locked_door = on;
            state.dungeonLayers.locked_chest = on;
          } else if (preset === "loose_recipes") {
            state.dungeonLayers.loose_loot = activePresets.has("loose_recipes");
          } else if (preset === "traps") {
            state.dungeonLayers.trap = activePresets.has("traps");
          } else if (preset === "breakables") {
            const on = activePresets.has("breakables");
            state.dungeonLayers.breakable = on;
            state.dungeonLayers.station = on;
          }
        }
        const cnt = res?.node_count ?? 0;
        const sum = res?.config?.summary_ko || "숨김";
        toast(
          sum === "숨김"
            ? "인게임 M 지도 프리셋 노드를 해제했습니다."
            : `인게임 M 지도 노드 반영: ${sum} (${cnt}곳)`
        );
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  root.querySelector("#btn-reset-ingame-nodes")?.addEventListener("click", async () => {
    if (state._bossSaveInFlight) return;
    try {
      const res = await api.setInGameMapNodes({
        map_id: state.selectedMapId,
        clear_all: true,
      });
      if (!res || res.ok !== true || !res.config) {
        toast(res?.error || "노드 초기화 저장에 실패했습니다.", "err");
        return;
      }
      state.mapLootLayers = [];
      state.mapLootItemId = "";
      state.mapLootItemLabel = "";
      state.mapItemSpawns = null;
      if (res.map) state.mapData = res.map;
      if (state.dungeonLayers) {
        state.dungeonLayers.boss_spawn = false;
        state.dungeonLayers.extraction = false;
        state.dungeonLayers.player_spawn = false;
        state.dungeonLayers.locked_door = false;
        state.dungeonLayers.locked_chest = false;
        state.dungeonLayers.loose_loot = false;
        state.dungeonLayers.trap = false;
        state.dungeonLayers.breakable = false;
        state.dungeonLayers.station = false;
      }
      toast("웹 및 인게임 M 지도 노드를 모두 비웠습니다.");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelectorAll("[data-toggle-ig-node]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const key = btn.dataset.toggleIgNode;
      const nodeId = btn.dataset.igNodeId;
      const idx = Number(btn.dataset.igNodeIdx);
      const allIg = Array.isArray(state.mapData?.ingame_nodes) ? state.mapData.ingame_nodes : [];
      const filteredIg = allIg.filter(
        (x) =>
          !String(x.node_id || "").startsWith("it:") &&
          !String(x.node_id || "").startsWith("itc:") &&
          !(state.dungeonLayers && state.dungeonLayers[x.kind])
      );
      const n = (nodeId && allIg.find((x) => x.node_id === nodeId)) || filteredIg[idx];
      if (!n) return;
      const floorId = String(n.floor_id || "surface").trim() || "surface";
      const flTag = shortFloorBadge(floorId);
      const baseLbl = String(n.label || "채집 노드");
      const added = toggleSelectedMapNode(state, {
        key,
        map_id: state.selectedMapId,
        floor_id: floorId,
        nx: n.nx,
        ny: n.ny,
        label: `${baseLbl}${flTag && !baseLbl.includes(flTag) ? `(${flTag})` : ""}`.slice(0, 22),
        category: n.kind === "key_spawn" ? "key" : "gathering",
        memo: n.detail_ko || "",
        color: n.color_hex || "#2DD4BF",
      });
      toast(
        added
          ? `선택 바구니에 [${n.label}] 추가 (총 ${state.selectedMapNodes.length}곳)`
          : `[${n.label}] 선택 해제`
      );
      renderView();
    });
  });

  // Cumulative toggle add/remove on search result chips (never wipes previously added items!)
  root.querySelectorAll("[data-toggle-loot-item]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const iid = btn.dataset.toggleLootItem;
      const lbl = btn.dataset.toggleLootKo || iid;
      const idx = state.mapLootLayers.findIndex((l) => l.item_id === iid);
      if (idx >= 0) {
        state.mapLootLayers.splice(idx, 1);
        await syncLootLayersToInGameMap(state, api);
        toast(`[${lbl}] 노드 레이어를 제거했습니다.`);
        renderView();
        return;
      }
      try {
        const layer = await addOrRefreshLootLayer(state, api, iid, lbl);
        await syncLootLayersToInGameMap(state, api);
        state.mapLootItemId = iid;
        state.mapLootItemLabel = layer.name_ko;
        state.mapItemSpawns = layer.spawnsData;
        const cnt = layer.spawnsData?.total_points ?? 0;
        toast(`[${layer.name_ko}] ${cnt}곳을 웹 + 인게임 M 지도에 추가했습니다.`);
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
          await addOrRefreshLootLayer(state, api, r.item_id, r.name || localizedItemName(r) || r.name_ko || r.ko);
          added += 1;
        } catch (_) {}
      }
    }
    await syncLootLayersToInGameMap(state, api);
    toast(`검색 상위 ${added}종 노드를 웹 + 인게임 M 지도에 일괄 추가했습니다.`);
    renderView();
  });

  // Active item layer controls
  root.querySelectorAll("[data-toggle-loot-vis]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const idx = Number(btn.dataset.toggleLootVis);
      const layers = state.mapLootLayers.filter((l) => l.spawnsData && l.map_id === state.selectedMapId);
      if (layers[idx]) {
        layers[idx].visible = !layers[idx].visible;
        await syncLootLayersToInGameMap(state, api);
        renderView();
      }
    });
  });

  root.querySelectorAll("[data-remove-loot-layer]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const iid = btn.dataset.removeLootLayer;
      state.mapLootLayers = state.mapLootLayers.filter((l) => l.item_id !== iid);
      await syncLootLayersToInGameMap(state, api);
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

  root.querySelector("#btn-clear-all-loot-layers")?.addEventListener("click", async () => {
    state.mapLootLayers = [];
    state.mapLootItemId = "";
    state.mapLootItemLabel = "";
    state.mapItemSpawns = null;
    await syncLootLayersToInGameMap(state, api);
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
          floor_id: h.floor_id || "surface",
          label: `${l.name_ko} H${h.rank}`.slice(0, 22),
        });
      }
    }
    if (!items.length) return;
    if (items.length > MAX_ROUTE_NODES) {
      toast(
        `${items.length}곳 핫스팟 선택됨 · 임시 핑 일괄 추가는 최대 ${MAX_ROUTE_NODES}곳까지 가능합니다.`,
        "err"
      );
      return;
    }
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
    if (picked.length > MAX_ROUTE_NODES) {
      toast(
        `${picked.length}곳 선택 · 경로 최적화는 최대 ${MAX_ROUTE_NODES}곳까지 가능합니다.`,
        "err"
      );
      return;
    }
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
      toast(res.message || "추천 동선으로 정렬해 HUD 임시 핑에 적용했습니다!");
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
      const { code, count } = encodeSquadRouteCode(state.selectedMapId, picked);
      if (!navigator.clipboard || typeof navigator.clipboard.writeText !== "function") {
        throw new Error(t("share.clipboard_unavailable"));
      }
      await navigator.clipboard.writeText(code);
      toast(t("share.copied", { count }));
    } catch (err) {
      toast(t("share.copy_failed", { err: err.message }), "err");
    }
  });

  root.querySelector("#btn-import-squad-route")?.addEventListener("click", async () => {
    const raw = window.prompt(t("share.input", { prefix: "PA-ROUTE:v1:..." }));
    if (!raw || !raw.trim()) return;
    const reqGameId = state.health?.game?.game_id || "";
    const reqVer = state.health?.version || "";
    const reqProfileId = state.activeProfileId;
    const reqTabMapId = String(state.selectedMapId || "").toLowerCase();
    try {
      if (state.health?.game?.capabilities?.maps === false) {
        throw new Error(t("share.maps_unsupported"));
      }
      const allowedMaps = new Set();
      if (Array.isArray(state.declaredMaps) && state.declaredMaps.length > 0) {
        for (const m of state.declaredMaps) {
          if (m) allowedMaps.add(String(m).toLowerCase());
        }
      } else {
        for (const m of ["jacques_bridge", "sarlat_farm", "sombre_forest"]) {
          allowedMaps.add(m);
        }
        if (reqTabMapId) allowedMaps.add(reqTabMapId);
      }

      const allowedFloorsByMap = new Map();
      if (reqTabMapId && Array.isArray(state.mapData?.floors) && state.mapData.floors.length > 0) {
        const fset = new Set(["surface"]);
        for (const f of state.mapData.floors) {
          if (f?.floor_id) fset.add(String(f.floor_id));
        }
        allowedFloorsByMap.set(reqTabMapId, fset);
      }

      const peekMap = peekSquadRouteTargetMap(raw);
      if (peekMap && allowedMaps.has(peekMap) && !allowedFloorsByMap.has(peekMap)) {
        if (!(state._mapFloorsCache instanceof Map)) {
          state._mapFloorsCache = new Map();
        }
        const cacheKey = `${reqGameId}:${reqVer}:${peekMap}`;
        let targetFloorSet = state._mapFloorsCache.get(cacheKey);
        if (!(targetFloorSet instanceof Set) || targetFloorSet.size === 0) {
          if (!api || typeof api.mapFloors !== "function") {
            throw new Error("대상 지도의 층 목록 조회 기능을 사용할 수 없습니다.");
          }
          let floorRes;
          try {
            floorRes = await api.mapFloors(peekMap);
          } catch (_) {
            throw new Error(`대상 지도(${peekMap})의 층 정보를 확인하지 못했습니다. 다시 시도해 주세요.`);
          }
          // Discard stale async response if tab, profile, or game switched while awaiting!
          if (
            (state.health?.game?.game_id || "") !== reqGameId ||
            state.activeProfileId !== reqProfileId ||
            String(state.selectedMapId || "").toLowerCase() !== reqTabMapId
          ) {
            return;
          }
          const rawIds = Array.isArray(floorRes?.floor_ids)
            ? floorRes.floor_ids
            : Array.isArray(floorRes?.floors)
              ? floorRes.floors.map((f) => f?.floor_id).filter(Boolean)
              : [];
          if (!rawIds.length) {
            throw new Error(`대상 지도(${peekMap})의 유효 층 목록이 비어 있어 가져오기를 거부했습니다.`);
          }
          targetFloorSet = new Set(rawIds.map((x) => String(x)));
          state._mapFloorsCache.set(cacheKey, targetFloorSet);
        }
        allowedFloorsByMap.set(peekMap, targetFloorSet);
      }

      const res = importSquadRouteIntoState(state, raw, {
        allowedMaps,
        allowedFloorsByMap,
        requireTargetFloors: true,
      });
      const mapNotice =
        res.map_id !== reqTabMapId ? ` (${res.map_id} 지도 탭 바구니에 저장됨)` : "";
      toast(
        `스쿼드 공유 노드 ${res.added_count}곳 추가 (코드 ${res.decoded_count}곳 · 현재 ${res.total_map_count}곳)${mapNotice}`
      );
      renderView();
    } catch (err) {
      toast(`공유 코드 가져오기 실패: ${err.message}`, "err");
    }
  });

  root.querySelector("#btn-batch-pin-temp")?.addEventListener("click", async () => {
    const picked = state.selectedMapNodes.filter((n) => n.map_id === state.selectedMapId);
    if (!picked.length) return;
    if (picked.length > MAX_ROUTE_NODES) {
      toast(
        `${picked.length}곳 선택 · 임시 핑 일괄 추가는 최대 ${MAX_ROUTE_NODES}곳까지 가능합니다.`,
        "err"
      );
      return;
    }
    try {
      const res = await api.saveTempMapBookmarksBatch({
        map_id: state.selectedMapId,
        items: picked.map((n) => ({
          nx: n.nx,
          ny: n.ny,
          floor_id: n.floor_id || "surface",
          label: n.label,
        })),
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
    if (picked.length > MAX_PERM_BOOKMARK_BATCH) {
      toast(
        `${picked.length}곳 선택 · 영구 북마크 일괄 저장은 최대 ${MAX_PERM_BOOKMARK_BATCH}곳까지 가능합니다.`,
        "err"
      );
      return;
    }
    const ugNodes = picked.filter((n) => (n.floor_id || "surface") !== "surface");
    if (ugNodes.length > 0) {
      toast(
        `영구 북마크는 지상(surface) 지점만 저장할 수 있습니다 (지하 지점 ${ugNodes.length}곳 포함됨 · HUD 임시 핑 또는 스쿼드 공유 코드를 사용해 주세요).`,
        "err"
      );
      return;
    }
    try {
      const res = await api.saveMapBookmarksBatch({
        map_id: state.selectedMapId,
        items: picked.map((n) => ({
          nx: n.nx,
          ny: n.ny,
          floor_id: n.floor_id || "surface",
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
