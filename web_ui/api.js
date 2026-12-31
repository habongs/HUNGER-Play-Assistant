// Local-only API client talking exclusively to 127.0.0.1 relative endpoints.

async function request(method, path, body = undefined) {
  const opts = {
    method,
    headers: { "Content-Type": "application/json" },
  };
  if (body !== undefined) {
    opts.body = JSON.stringify(body);
  }
  let resp;
  try {
    resp = await fetch(path, opts);
  } catch (netErr) {
    const err = new Error(netErr?.message || "네트워크 요청에 실패했습니다.");
    err.uncertain = true;
    throw err;
  }
  const rawText = await resp.text();
  let data = null;
  if (rawText && rawText.trim().length > 0) {
    try {
      data = JSON.parse(rawText);
    } catch (_) {
      data = null;
    }
  } else {
    data = {};
  }
  if (!resp.ok) {
    const msg = data && typeof data === "object" && data.error ? data.error : `HTTP ${resp.status}`;
    const err = new Error(msg);
    err.status = resp.status;
    err.definiteFailure = true;
    throw err;
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    const err = new Error("서버 응답(JSON) 형식이 올바르지 않습니다.");
    err.status = resp.status;
    err.uncertain = true;
    throw err;
  }
  return data;
}

export const api = {
  health: () => request("GET", "/api/health"),
  summary: () => request("GET", "/api/summary"),
  profiles: () => request("GET", "/api/profiles"),
  createProfile: (payload) => request("POST", "/api/profiles", payload),
  switchProfile: (profile_id) => request("POST", "/api/profiles/switch", { profile_id }),
  deleteProfile: (profile_id) => request("DELETE", `/api/profiles/${encodeURIComponent(profile_id)}`),
  categories: () => request("GET", "/api/categories"),
  items: (params = {}) => {
    const sp = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== "" && v !== false && v !== null && v !== undefined) sp.set(k, String(v));
    }
    const qs = sp.toString();
    return request("GET", `/api/items${qs ? `?${qs}` : ""}`);
  },
  itemDetail: (id) => request("GET", `/api/items/${encodeURIComponent(id)}`),
  updateStock: (id, payload) => request("PATCH", `/api/items/${encodeURIComponent(id)}/stock`, payload),
  updatePref: (id, payload) => request("PATCH", `/api/items/${encodeURIComponent(id)}/pref`, payload),
  quests: (params = {}) => {
    const sp = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v) sp.set(k, String(v));
    }
    const qs = sp.toString();
    return request("GET", `/api/quests${qs ? `?${qs}` : ""}`);
  },
  updateQuestStatus: (quest_key, state) => request("PATCH", "/api/quests/status", { quest_key, state }),
  autoSyncQuests: () => request("POST", "/api/quests/auto-sync", {}),
  resetQuests: (payload = {}) => request("POST", "/api/quests/reset", payload),
  undoQuests: (payload = {}) => request("POST", "/api/quests/undo", payload),
  equipment: (params = {}) => {
    const sp = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== "" && v !== false && v !== null && v !== undefined) sp.set(k, String(v));
    }
    const qs = sp.toString();
    return request("GET", `/api/equipment${qs ? `?${qs}` : ""}`);
  },
  growth: () => request("GET", "/api/growth"),
  masteryPlan: () => request("GET", "/api/growth/mastery-plan"),
  setActiveBuild: (build_id) => request("POST", "/api/growth/build", { build_id }),
  setWeaponPreference: (weapon_pref) => request("POST", "/api/growth/weapon-pref", { weapon_pref }),
  saveXp: (payload) => request("POST", "/api/growth/xp", payload),
  savePrestige: (payload) => request("POST", "/api/growth/prestige", payload),
  saveBranchAllocated: (payload) => request("POST", "/api/growth/branch-allocated", payload),
  setSkillRank: (skill_id, rank) => request("PATCH", "/api/growth/skill", { skill_id, rank }),
  resetScannedSkills: (branch = "") => request("POST", "/api/growth/skills/reset", { branch }),
  recordQuote: (payload) => request("POST", "/api/economy/quotes", payload),
  shopStatus: () => request("GET", "/api/economy/shop-status"),
  traderReputations: () => request("GET", "/api/traders/reputation"),
  saveTraderReputations: (payload) => request("POST", "/api/traders/reputation", payload),
  raids: (limit = 40) => request("GET", `/api/economy/raids?limit=${encodeURIComponent(limit)}`),
  recordRaid: (payload) => request("POST", "/api/economy/raids", payload),
  deleteRaid: (raid_id) => request("DELETE", `/api/economy/raids/${encodeURIComponent(raid_id)}`),
  professions: () => request("GET", "/api/professions"),
  professionMaterials: () => request("GET", "/api/professions/materials"),
  saveCraftingRecipe: (payload) => request("POST", "/api/professions/recipes", payload),
  saveProfession: (payload) => request("POST", "/api/professions", payload),
  cosmetics: (character_key = "") =>
    request("GET", `/api/cosmetics${character_key ? `?character_key=${encodeURIComponent(character_key)}` : ""}`),
  saveCosmetic: (payload) => request("POST", "/api/cosmetics", payload),
  deleteCosmetic: (schema_id) => request("DELETE", `/api/cosmetics/${encodeURIComponent(schema_id)}`),
  stashCleanup: (params = {}) => {
    const sp = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== "" && v !== null && v !== undefined) sp.set(k, String(v));
    }
    const qs = sp.toString();
    return request("GET", `/api/stash/cleanup${qs ? `?${qs}` : ""}`);
  },
  saveStashConfig: (payload) => request("POST", "/api/stash/config", payload),
  stashSyncCurrent: () => request("GET", "/api/stash/sync-preview"),
  stashSyncPreview: (payload = {}) => request("POST", "/api/stash/sync-preview", payload),
  stashSyncCommit: (payload = {}) => request("POST", "/api/stash/sync-commit", payload),
  commitStashSync: (payload = {}) => request("POST", "/api/stash/sync-commit", payload),
  stashSyncUndo: (payload = {}) => request("POST", "/api/stash/sync-undo", payload),
  mirrorBoard: () => request("GET", "/api/mirror/board"),
  configureMirrorBoard: (payload) => request("POST", "/api/mirror/config", payload),
  samples: () => request("GET", "/api/samples"),
  setSampleHotkey: (payload) => request("POST", "/api/samples/hotkey", payload),
  setSampleWatch: (payload) => request("POST", "/api/samples/watch", payload),
  importSampleFolder: (payload) => request("POST", "/api/samples/import-folder", payload),
  deleteSample: (id) => request("DELETE", `/api/samples/${encodeURIComponent(id)}`),
  briefing: () => request("GET", "/api/briefing"),
  mapFloors: (map_id) => request("GET", `/api/maps/${encodeURIComponent(map_id)}/floors`),
  mapPins: (map_id, params = {}) => {
    const sp = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v) sp.set(k, String(v));
    }
    const qs = sp.toString();
    return request("GET", `/api/maps/${encodeURIComponent(map_id)}/pins${qs ? `?${qs}` : ""}`);
  },
  saveMapPinOverride: (payload) => request("POST", "/api/maps/pin-override", payload),
  resetMapPinOverride: (payload) => request("POST", "/api/maps/pin-reset", payload),
  mapBookmarks: (map_id) => request("GET", `/api/maps/${encodeURIComponent(map_id)}/bookmarks`),
  getInGameMapNodes: (map_id = "") =>
    request("GET", `/api/maps/ingame-nodes${map_id ? `?map_id=${encodeURIComponent(map_id)}` : ""}`),
  setInGameMapNodes: (payload) => request("POST", "/api/maps/ingame-nodes", payload),
  saveMapBookmark: (payload) => request("POST", "/api/maps/bookmarks", payload),
  saveMapBookmarksBatch: (payload) => request("POST", "/api/maps/bookmarks/batch", payload),
  deleteMapBookmark: (bookmark_id) => request("DELETE", `/api/maps/bookmarks/${encodeURIComponent(bookmark_id)}`),
  saveTempMapBookmark: (payload) => request("POST", "/api/maps/temp-bookmarks", payload),
  saveTempMapBookmarksBatch: (payload) => request("POST", "/api/maps/temp-bookmarks/batch", payload),
  optimizeMapRoute: (map_id, payload) =>
    request("POST", `/api/maps/${encodeURIComponent(map_id)}/optimize-route`, payload),
  deleteTempMapBookmark: (temp_id) => request("DELETE", `/api/maps/temp-bookmarks/${encodeURIComponent(temp_id)}`),
  clearTempMapBookmarks: (map_id) => request("DELETE", `/api/maps/${encodeURIComponent(map_id)}/temp-bookmarks`),
  hudDiagnostics: () => request("GET", "/api/diagnostics/hud"),
  setHudDiagnostics: (payload) => request("POST", "/api/diagnostics/hud", payload),
  overlaySettings: () => request("GET", "/api/settings/overlay"),
  updateOverlaySettings: (payload) => request("POST", "/api/settings/overlay", payload),
  triage: () => request("GET", "/api/triage"),
  depositTriage: (payload = {}) => request("POST", "/api/triage/deposit", payload),
  settleRaid: (payload = {}) => request("POST", "/api/triage/settle", payload),
  undoRaidSettlement: (payload = {}) => request("POST", "/api/triage/undo", payload),
  preflight: () => request("GET", "/api/preflight"),
  hub: () => request("GET", "/api/hub"),
  acknowledgeHub: (payload) => request("POST", "/api/hub/acknowledge", payload),
  bootstrapStarter: () => request("POST", "/api/hub/bootstrap-starter", {}),
  onboardingStatus: (ocr = false) => request("GET", `/api/onboarding/status${ocr ? "?ocr=1" : ""}`),
  onboardingAutoImport: (payload = {}) => request("POST", "/api/onboarding/auto-import", payload),
  onboardingUpload: (payload) => request("POST", "/api/onboarding/upload", payload),
  metaforgeConsensus: () => request("GET", "/api/metaforge/consensus"),
  metaforgeSync: (payload = {}) => request("POST", "/api/metaforge/sync", payload),
  metaforgeQuests: (kind = "") =>
    request("GET", `/api/metaforge/quests${kind ? `?kind=${encodeURIComponent(kind)}` : ""}`),
  metaforgeMapIntel: (map_id, categories = []) => {
    const qs = categories?.length ? `?categories=${encodeURIComponent(categories.join(","))}` : "";
    return request("GET", `/api/metaforge/maps/${encodeURIComponent(map_id)}${qs}`);
  },
  games: () => request("GET", "/api/games?include_templates=1"),
  selectGamePack: (payload) => request("POST", "/api/games/select", payload),
  visionTemplates: (item_id = "") =>
    request("GET", `/api/vision/templates${item_id ? `?item_id=${encodeURIComponent(item_id)}` : ""}`),
  forgetTemplates: (payload) => request("POST", "/api/vision/forget", payload),
  reassignTemplates: (payload) => request("POST", "/api/vision/reassign", payload),
  teachUnknownMirrorIcon: (payload) => request("POST", "/api/vision/teach-unknown", payload),
  saveCustomMasteryBuild: (payload) => request("POST", "/api/growth/custom-build", payload),
  deleteCustomMasteryBuild: (build_id) =>
    request("DELETE", `/api/growth/custom-build/${encodeURIComponent(build_id)}`),
  aiContextPack: (payload = {}) => request("POST", "/api/ai/context-pack", payload),
  translationHistory: () => request("GET", "/api/translations/history"),
  rollbackTranslations: (payload) => request("POST", "/api/translations/rollback", payload),
  aiConfig: () => request("GET", "/api/ai/config"),
  saveAiConfig: (payload) => request("POST", "/api/ai/config", payload),
  aiPlan: (payload) => request("POST", "/api/ai/plan", payload),
  aiBridgePrompt: (payload) => request("POST", "/api/ai/bridge-prompt", payload),
  aiParseJson: (payload) => request("POST", "/api/ai/parse-json", payload),
  aiApply: (payload) => request("POST", "/api/ai/apply", payload),
  aiHistory: (limit = 10) => request("GET", `/api/ai/history?limit=${encodeURIComponent(limit)}`),
  aiUndo: (payload = {}) => request("POST", "/api/ai/undo", payload),
  createDesktopShortcut: (payload = {}) => request("POST", "/api/system/desktop-shortcut", payload),
  buildIdentity: () => request("GET", "/api/system/build-identity"),
  checkUpdate: (repo = "habongs/HUNGER-Play-Assistant") =>
    request("GET", `/api/system/check-update?repo=${encodeURIComponent(repo)}`),
  exportPersonalBackup: () => request("GET", "/api/backup/export"),
  importPersonalBackup: (payload) => request("POST", "/api/backup/import", payload),
  itemLocations: (id, map_id = "") =>
    request("GET", `/api/items/${encodeURIComponent(id)}/locations${map_id ? `?map_id=${encodeURIComponent(map_id)}` : ""}`),
  searchLocationItems: (params = {}) => {
    const sp = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== "" && v !== null && v !== undefined) sp.set(k, String(v));
    }
    const qs = sp.toString();
    return request("GET", `/api/items/locations/search${qs ? `?${qs}` : ""}`);
  },
  mapItemSpawns: (map_id, item_id) =>
    request("GET", `/api/maps/${encodeURIComponent(map_id)}/item-spawns?item_id=${encodeURIComponent(item_id)}`),
  importLocationHtml: (payload) => request("POST", "/api/items/locations/import", payload),
};
