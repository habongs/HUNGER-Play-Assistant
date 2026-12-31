/* ==================== Interactive Square-Tile Custom Mastery Planner (v4.6.0) ====================
 * Left-click a square skill tile to invest +1 rank (records exact Lv.10->Lv.100 order & enforces tier gates).
 * Right-click a tile to refund -1 rank. Saves directly to SQLite HA_Build/HA_BuildStep & drives in-game `[` overlay!
 */
import { getLang, pickLangField } from "./i18n.js";
import { attachGridSplitResizer } from "./layout_resizer.js";

const ROMAN_TIERS = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII"];
const BRANCH_COLORS = {
  cunning: "#14B8A6",
  physiology: "#F59E0B",
  survival: "#22C55E",
  arms: "#FB7185",
  martial: "#60A5FA",
};

function getSkillMap(growth) {
  const map = new Map();
  for (const sk of growth?.skills || []) {
    if (sk?.skill_id) map.set(sk.skill_id, sk);
  }
  return map;
}

function buildRowsForBranch(branch, skillMap, tierRowSlots) {
  const byTier = new Map();
  for (const sk of skillMap.values()) {
    if (sk.branch !== branch) continue;
    const t = Math.max(1, Math.min(8, Number(sk.tier || 1)));
    if (!byTier.has(t)) byTier.set(t, []);
    byTier.get(t).push(sk);
  }
  // Respect exact in-game `tier_row_slots` ordering whenever available!
  const tierKeys = Array.from(byTier.keys()).sort((a, b) => a - b);
  const rows = [];
  for (const t of tierKeys) {
    const raw = byTier.get(t) || [];
    // Find matching key like "cunning:1:3" or "cunning:1:2"
    let orderedIds = null;
    if (tierRowSlots && typeof tierRowSlots === "object") {
      const pref = `${branch}:${t}:`;
      for (const [k, v] of Object.entries(tierRowSlots)) {
        if (k.startsWith(pref) && Array.isArray(v)) {
          orderedIds = v;
          break;
        }
      }
    }
    if (orderedIds) {
      const orderIdx = new Map(orderedIds.map((id, i) => [id, i]));
      raw.sort((a, b) => {
        const ia = orderIdx.has(a.skill_id) ? orderIdx.get(a.skill_id) : 99;
        const ib = orderIdx.has(b.skill_id) ? orderIdx.get(b.skill_id) : 99;
        return ia - ib || String(a.name_ko || "").localeCompare(String(b.name_ko || ""));
      });
    } else {
      raw.sort((a, b) => Number(b.adoption_pct || 0) - Number(a.adoption_pct || 0));
    }
    rows.push({ tier: t, skills: raw });
  }
  return rows;
}

/** Compute per-skill allocated rank, per-branch totals, and compressed step timeline from raw click history `seq: string[]`. */
function evaluatePlannerSequence(seq, skillMap, lang = "ko") {
  const rankBySkill = new Map();
  const branchPts = new Map();
  const firstOrderBySkill = new Map();
  const steps = []; // compressed contiguous groups: { step_order, skill_id, start_rank, target_rank, level_start, level_end }

  let totalPts = 0;
  for (const sid of seq) {
    const sk = skillMap.get(sid);
    if (!sk) continue;
    const prev = rankBySkill.get(sid) || 0;
    const next = prev + 1;
    totalPts += 1;
    rankBySkill.set(sid, next);
    branchPts.set(sk.branch, (branchPts.get(sk.branch) || 0) + 1);
    const lvl = Math.min(100, 9 + totalPts);
    const last = steps[steps.length - 1];
    if (last && last.skill_id === sid) {
      last.target_rank = next;
      last.level_end = lvl;
    } else {
      const ord = steps.length + 1;
      if (!firstOrderBySkill.has(sid)) firstOrderBySkill.set(sid, ord);
      steps.push({
        step_order: ord,
        skill_id: sid,
        name_ko: sk.name || pickLangField(sk, "name", lang) || String(sk.name_ko || sid).split("(")[0].trim(),
        branch: sk.branch,
        tier: Number(sk.tier || 1),
        start_rank: next,
        target_rank: next,
        max_rank: Number(sk.max_rank || 5),
        level_start: lvl,
        level_end: lvl,
      });
    }
  }
  return { rankBySkill, branchPts, firstOrderBySkill, steps, totalPts };
}

/** Validate whether a full click sequence `seq` satisfies all tier point gates `(tier-1)*5` & node prereqs at every step! */
function isSequenceValid(seq, skillMap, prestigeKeptSet = new Set()) {
  const rMap = new Map();
  const bMap = new Map();
  for (const sid of seq) {
    const sk = skillMap.get(sid);
    if (!sk) return { ok: false, reason: `알 수 없는 스킬: ${sid}` };
    const isKept = prestigeKeptSet.has(sid);
    const cur = rMap.get(sid) || 0;
    const maxR = Number(sk.max_rank || 5);
    const effCur = isKept ? Math.max(cur, 1) : cur;
    if (effCur >= maxR) return { ok: false, reason: `${sk.name_ko} 최대 랭크 초과` };
    const needBp = Math.max(0, Number(sk.tier || 1) - 1) * 5;
    const haveBp = bMap.get(sk.branch) || 0;
    if (!isKept && haveBp < needBp) {
      return { ok: false, reason: `T${sk.tier} 해금에 ${needBp}pt 필요 (현재 ${haveBp}pt)` };
    }
    if (!isKept && sk.prereq_skill_id) {
      const prNeed = Number(sk.prereq_rank || 1);
      const prHave = Math.max(rMap.get(sk.prereq_skill_id) || 0, prestigeKeptSet.has(sk.prereq_skill_id) ? 1 : 0);
      if (prHave < prNeed) {
        const prName = skillMap.get(sk.prereq_skill_id)?.name_ko || sk.prereq_skill_id;
        return { ok: false, reason: `선행 스킬 '${prName}' ${prNeed}pt 필요` };
      }
    }
    rMap.set(sid, cur + 1);
    bMap.set(sk.branch, haveBp + 1);
  }
  if (seq.length > 91) return { ok: false, reason: "최대 포인트(91pt)를 초과했습니다." };
  return { ok: true };
}

function expandBuildStepsToSeq(rawSteps, skillMap) {
  const seq = [];
  const alloc = new Map();
  for (const s of rawSteps || []) {
    const sid = Array.isArray(s) ? s[1] : s?.skill_id;
    const tgt = Number(Array.isArray(s) ? s[2] : s?.target_rank || 1);
    const sk = skillMap.get(sid);
    if (!sk) continue;
    const cur = alloc.get(sid) || 0;
    const clamped = Math.min(Number(sk.max_rank || 5), Math.max(cur, tgt));
    for (let r = cur + 1; r <= clamped; r += 1) {
      if (seq.length < 91) seq.push(sid);
    }
    alloc.set(sid, clamped);
  }
  return seq;
}

function encodeBuildShareCode(name, roleKind, colorHex, steps) {
  const compact = {
    v: 1,
    n: String(name || "커스텀 빌드").slice(0, 32),
    r: roleKind || "hybrid",
    c: colorHex || "#38BDF8",
    s: steps.map((st) => [st.skill_id, st.target_rank]),
  };
  const bytes = new TextEncoder().encode(JSON.stringify(compact));
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  const b64 = btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  return `PA-BUILD:v1:${b64}`;
}

function decodeBuildShareCode(code) {
  const raw = String(code || "").trim();
  const m = raw.match(/PA-BUILD:v1:([A-Za-z0-9_-]+)/);
  if (!m) throw new Error("올바른 PA-BUILD:v1:... 빌드 공유 코드가 아닙니다.");
  const b64 = m[1].replace(/-/g, "+").replace(/_/g, "/");
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  const obj = JSON.parse(new TextDecoder().decode(bytes));
  if (!obj || !Array.isArray(obj.s)) throw new Error("빌드 코드 단계 형식이 잘못되었습니다.");
  return obj;
}

export function ensureMasteryPlannerState(state, growth) {
  const curPid = growth?.profile?.profile_id ?? null;
  if (!state.masteryPlanner || state.masteryPlanner.profileId !== curPid) {
    const skillMap = getSkillMap(growth);
    // Clean-by-default: ONLY auto-load a user's own active custom build. Never auto-fill unsolicited presets!
    const activeCustom = (growth?.builds || []).find((b) => b.is_active && b.is_custom) || null;
    const initSeq = activeCustom ? expandBuildStepsToSeq(activeCustom.steps || [], skillMap) : [];
    state.masteryPlanner = {
      profileId: curPid,
      open: false,
      editMode: "plan", // "plan" (목표 트리 계획) | "live" (내 현재 인게임 보유 스킬 1포인트씩 +/− 보정)
      branch: "cunning",
      editingBuildId: activeCustom ? activeCustom.build_id : "",
      name: activeCustom ? activeCustom.name : `${growth?.profile?.profile_name || "내 캐릭터"} 숙련 트리`,
      roleKind: activeCustom?.archetype_kind || "hybrid",
      colorHex: activeCustom?.color_hex || "#38BDF8",
      description: activeCustom?.description || "직접 클릭해 설계한 Lv.10→100 숙련 트리",
      seq: initSeq,
      hoveredSkillId: null,
      lastPulseSkillId: null,
    };
  }
  if (!state.masteryPlanner.editMode) state.masteryPlanner.editMode = "plan";
  return state.masteryPlanner;
}

export function renderMasteryPlannerSection(state, growth, esc, { standalone = false } = {}) {
  const cat = growth?.planner_catalog;
  const skillMap = getSkillMap(growth);
  if (!cat || !skillMap.size) return "";

  const curLang = getLang();
  const mp = ensureMasteryPlannerState(state, growth);
  if (standalone) mp.open = true;
  const customBuilds = (growth.builds || []).filter((b) => b.is_custom);
  const presetBuilds = (growth.builds || []).filter((b) => !b.is_custom);
  const prestigeKeptSet = new Set(growth?.prestige?.kept_skills || cat.prestige_kept_skills || []);
  const prestigeCount = Number(growth?.prestige?.count ?? cat.prestige_count ?? 0);
  const { rankBySkill, branchPts, firstOrderBySkill, steps, totalPts } = evaluatePlannerSequence(mp.seq, skillMap, curLang);
  const maxBudget = Number(cat.max_budget_points || 91);
  const remPts = Math.max(0, maxBudget - totalPts);
  const projLvl = totalPts > 0 ? Math.min(100, 9 + totalPts) : 10;
  const branches = cat.branches || [];
  const activeBranch = branches.some((b) => b.branch === mp.branch)
    ? mp.branch
    : branches[0]?.branch || "cunning";
  const branchColor = BRANCH_COLORS[activeBranch] || "#38BDF8";
  const rows = buildRowsForBranch(activeBranch, skillMap, cat.tier_row_slots);
  const curBranchPts = branchPts.get(activeBranch) || 0;
  const hoveredSk = mp.hoveredSkillId ? skillMap.get(mp.hoveredSkillId) : null;

  const customChipsHtml = customBuilds.length
    ? `
      <div class="chip-row" style="gap:6px; flex-wrap:wrap; margin-bottom:10px; align-items:center">
        <span class="muted" style="font-size:11.5px; font-weight:700">💾 저장된 내 커스텀 빌드 (${customBuilds.length}):</span>
        ${customBuilds
          .map(
            (cb) => `
            <span style="display:inline-flex; align-items:center; gap:3px; padding:2px 6px; border-radius:6px; border:1px solid ${cb.is_active ? cb.color_hex : "var(--border)"}; background:${cb.is_active ? "rgba(56,189,248,0.14)" : "rgba(255,255,255,0.03)"}">
              <button type="button" class="btn btn-ghost btn-sm" data-mp-load-build="${esc(cb.build_id)}" style="border:none; padding:1px 5px; font-size:11.5px; color:${cb.is_active ? "#FDE68A" : "var(--text-0)"}">
                ${cb.is_active ? "★ " : ""}${esc(cb.name)} (${cb.total_points ?? 0}pt)
              </button>
              <button type="button" class="btn btn-ghost btn-sm" data-mp-del-build="${esc(cb.build_id)}" title="이 커스텀 빌드 삭제" style="border:none; padding:0 4px; font-size:11px; color:var(--red)">✕</button>
            </span>`
          )
          .join("")}
      </div>
    `
    : "";

  const headerBar = `
    <div class="panel-header" style="margin-bottom:${mp.open ? "10px" : "0"}; gap:8px; flex-wrap:wrap">
      <div>
        <div class="row-between" style="justify-content:flex-start; gap:8px; flex-wrap:wrap">
          <h2 class="panel-title" style="margin:0; color:#7DD3FC">🎮 커스텀 숙련 플래너 (네모 타일 클릭 · Lv.10→100 가상 시뮬레이터)</h2>
          <span class="badge badge-valuable mono">${totalPts} / ${maxBudget} pt (Lv.${projLvl})</span>
        </div>
        <div class="muted" style="font-size:11.5px; margin-top:2px">
          인게임 숙련 화면과 같은 네모칸에서 <strong>좌클릭(+1) · 우클릭(−1)</strong>으로 직접 스킬 순서를 찍어보고, 저장 즉시 인게임 <kbd>[</kbd> 오버레이에 적용합니다.
        </div>
      </div>
      <div class="chip-row" style="gap:6px; flex-wrap:wrap">
        <button type="button" class="btn btn-ghost btn-sm" id="btn-mp-ai-build" style="border-color:rgba(56,189,248,0.5); color:#7DD3FC">✦ AI 맞춤 트리 자동 조립</button>
        ${
          standalone
            ? ""
            : `<button type="button" class="btn ${mp.open ? "btn-ghost" : "btn-primary"} btn-sm" id="btn-mp-toggle-open">
                 ${mp.open ? "플래너 접기 ▲" : "숙련 플래너 열기 ▼"}
               </button>`
        }
      </div>
    </div>
  `;

  if (!standalone && !mp.open) {
    return `<div class="panel" style="margin-bottom:14px; border-color:rgba(56,189,248,0.42); background:linear-gradient(180deg, rgba(56,189,248,0.07), rgba(10,18,26,0.9))">${headerBar}${customChipsHtml}</div>`;
  }

  const isLiveEdit = mp.editMode === "live";
  const liveBranchPts = new Map();
  let totalLivePts = 0;
  for (const sk of skillMap.values()) {
    const lr = Number(sk.current_rank || 0);
    if (lr > 0) {
      liveBranchPts.set(sk.branch, (liveBranchPts.get(sk.branch) || 0) + lr);
      totalLivePts += lr;
    }
  }

  const branchTabsHtml = branches
    .map((b) => {
      const pts = isLiveEdit ? (liveBranchPts.get(b.branch) || 0) : (branchPts.get(b.branch) || 0);
      const alloc = b.allocated_points;
      const col = BRANCH_COLORS[b.branch] || "#38BDF8";
      const isAct = b.branch === activeBranch;
      const brDisp = b.name || pickLangField(b, "name", curLang) || b.name_ko;
      return `
        <button type="button" class="mp-branch-tab ${isAct ? "active" : ""}" data-mp-branch="${esc(b.branch)}" style="--br-col:${col}">
          <span data-no-i18n="1">${esc(brDisp)}</span>
          <span class="mono mp-branch-pts">${isLiveEdit ? `보유 ${pts}pt` : `${pts}pt`}${alloc != null ? ` · 할당 ${alloc}` : ""}</span>
        </button>
      `;
    })
    .join("");

  const gridRowsHtml = rows
    .map(({ tier, skills }) => {
      const needBp = (tier - 1) * 5;
      const tierUnlocked = isLiveEdit ? true : curBranchPts >= needBp;
      const tilesHtml = skills
        .map((sk) => {
          const sid = sk.skill_id;
          const isPrestKept = prestigeKeptSet.has(sid);
          const rk = (rankBySkill.get(sid) || 0) + (isPrestKept ? 1 : 0);
          const maxR = Number(sk.max_rank || 5);
          const planRk = Math.min(maxR, rk);
          const liveRk = Number(sk.current_rank || 0);
          const dispRk = isLiveEdit ? liveRk : planRk;
          const ord = firstOrderBySkill.get(sid);
          const prNeed = sk.prereq_skill_id ? Number(sk.prereq_rank || 1) : 0;
          const prHave = Math.max(
            rankBySkill.get(sk.prereq_skill_id) || 0,
            prestigeKeptSet.has(sk.prereq_skill_id) ? 1 : 0
          );
          const prOk = isPrestKept || !sk.prereq_skill_id || prHave >= prNeed;
          const effUnlocked = isLiveEdit ? true : isPrestKept || (tierUnlocked && prOk);
          const canAdd = isLiveEdit ? dispRk < maxR : effUnlocked && dispRk < maxR && remPts > 0;
          const isMax = dispRk >= maxR;
          const isInvested = dispRk > 0;
          const isPulse = mp.lastPulseSkillId === sid;
          const pips = Array.from({ length: maxR }, (_, i) => `<span class="mp-pip ${i < dispRk ? "filled" : ""}"></span>`).join("");
          const shortKo = sk.name || pickLangField(sk, "name", curLang) || String(sk.name_ko || sid).split("(")[0].trim();
          const skSum = sk.summary || pickLangField(sk, "summary", curLang) || sk.summary_en || "";
          const adopt = Number(sk.adoption_pct || 0);
          const isTier7 = tier === 7;
          return `
            <div style="position:relative; display:flex; flex-direction:column; gap:2px">
              <button
                type="button"
                class="mp-skill-tile ${isMax ? "is-max" : isInvested ? "is-invested" : ""} ${!effUnlocked ? "is-locked" : ""} ${canAdd ? "can-add" : ""} ${isPulse ? "is-pulse" : ""}"
                data-mp-tile="${esc(sid)}"
                style="--br-col:${isPrestKept ? "#FBBF24" : isLiveEdit ? "#53F291" : branchColor}${isPrestKept ? "; border-color:#FBBF24; box-shadow:0 0 0 1px rgba(251,191,36,0.45)" : ""}"
                title="${esc(shortKo)}${curLang === "en" ? "" : ` (${esc(sk.name_en || "")})`} · T${tier} · ${dispRk}/${maxR}${isPrestKept ? " · ★P (0pt)" : ""}&#10;${esc(skSum)}"
              >
                ${isPrestKept ? `<span class="mp-tile-ord mono" style="background:rgba(251,191,36,0.22); color:#FDE68A; border-color:#FBBF24">★P</span>` : !isLiveEdit && ord ? `<span class="mp-tile-ord mono">#${ord}</span>` : ""}
                ${liveRk > 0 ? `<span class="mp-tile-live mono" title="인게임 현재 보유 랭크">현 ${liveRk}</span>` : ""}
                <span class="mp-tile-name" data-no-i18n="1">${esc(shortKo)}</span>
                <span class="mp-tile-pips">${pips}</span>
                <span class="mp-tile-foot mono">
                  <strong>${isLiveEdit ? `현 ${liveRk}/${maxR}` : `${planRk}/${maxR}`}</strong>
                  ${isPrestKept ? `<span style="color:#FDE68A">0pt</span>` : adopt > 0 ? `<span class="muted">${Math.round(adopt)}%</span>` : ""}
                </span>
              </button>
              ${
                isLiveEdit
                  ? `<div class="stepper" style="justify-content:space-between; width:100%">
                       <button type="button" data-mp-live-skill="${esc(sid)}" data-mp-live-rank="${Math.max(0, liveRk - 1)}" ${liveRk <= 0 ? "disabled" : ""} style="flex:1" title="인게임 보유 랭크 −1">−</button>
                       <span class="mono" style="font-size:10.5px; padding:0 4px; color:${liveRk > 0 ? "#53F291" : "var(--text-2)"}">${liveRk}/${maxR}</span>
                       <button type="button" data-mp-live-skill="${esc(sid)}" data-mp-live-rank="${Math.min(maxR, liveRk + 1)}" ${liveRk >= maxR ? "disabled" : ""} style="flex:1" title="인게임 보유 랭크 +1">+</button>
                     </div>`
                  : ""
              }
              ${
                isTier7
                  ? `<button type="button" class="btn btn-ghost btn-sm" data-mp-toggle-prestige="${esc(sid)}" style="padding:1px 4px; font-size:10px; border-color:${isPrestKept ? "#FBBF24" : "rgba(255,255,255,0.12)"}; color:${isPrestKept ? "#FDE68A" : "var(--text-2)"}" title="Lv.100 프레스티지 시 7티어 스킬 1개를 영구 계승(0pt · Lv.1부터 활성)">${isPrestKept ? "★계승 해제" : "☆프레스티지 계승"}</button>`
                  : ""
              }
            </div>
          `;
        })
        .join("");

      return `
        <div class="mp-tier-row ${tierUnlocked ? "unlocked" : "locked"}">
          <div class="mp-tier-label">
            <span class="mp-tier-roman">${ROMAN_TIERS[tier] || `T${tier}`}</span>
            <span class="mp-tier-req mono">${needBp === 0 ? "기본" : tierUnlocked ? `${needBp}pt✔` : `🔒${needBp}pt`}</span>
          </div>
          <div class="mp-tier-tiles">${tilesHtml}</div>
        </div>
      `;
    })
    .join("");

  const timelineHtml = steps.length
    ? steps
        .map((st, idx) => {
          const bCol = BRANCH_COLORS[st.branch] || "#38BDF8";
          const brObj = branches.find((b) => b.branch === st.branch);
          const brLabel = brObj ? (brObj.name || pickLangField(brObj, "name", curLang) || brObj.name_ko) : st.branch;
          const lvlTag = st.level_start === st.level_end ? `Lv.${st.level_start}` : `Lv.${st.level_start}–${st.level_end}`;
          const rkTag = st.start_rank === st.target_rank ? `${st.target_rank}/${st.max_rank}` : `${st.start_rank}→${st.target_rank}/${st.max_rank}`;
          return `
            <div class="mp-timeline-item">
              <span class="badge badge-neutral mono" style="font-size:10px; padding:1px 5px">#${idx + 1}</span>
              <span class="mono muted" style="font-size:10.5px; min-width:52px">${lvlTag}</span>
              <span style="width:6px; height:6px; border-radius:99px; background:${bCol}; flex-shrink:0"></span>
              <strong data-no-i18n="1" style="font-size:12px; flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap">${esc(st.name_ko)}</strong>
              <span class="muted" style="font-size:10.5px" data-no-i18n="1">${esc(brLabel)}</span>
              <span class="mono" style="font-size:11px; color:${bCol}; font-weight:700">${rkTag}</span>
              <button type="button" class="btn btn-ghost btn-sm" data-mp-pop-skill="${esc(st.skill_id)}" title="이 스킬 마지막 1pt 되돌리기" style="padding:0 5px; font-size:10.5px; color:var(--red)">−</button>
            </div>
          `;
        })
        .join("")
    : `<div class="empty-state" style="padding:20px 10px; font-size:12px">좌측 네모 스킬 타일을 <strong>좌클릭</strong>해 1레벨(Lv.10)부터 찍을 순서를 가상으로 구성해 보세요!</div>`;

  const hoverBox = hoveredSk
    ? `<div class="mp-hover-info">
         <strong data-no-i18n="1">${esc(hoveredSk.name || pickLangField(hoveredSk, "name", curLang) || hoveredSk.name_ko)}${curLang === "en" ? "" : ` (${esc(hoveredSk.name_en || "")})`}</strong> · Tier ${hoveredSk.tier} · 최대 ${hoveredSk.max_rank}pt
         ${hoveredSk.adoption_pct ? ` · ${hoveredSk.adoption_pct}%` : ""}
         ${(hoveredSk.summary || hoveredSk.summary_en) ? `<div class="muted" style="font-size:11px; margin-top:2px" data-no-i18n="1">${esc(hoveredSk.summary || pickLangField(hoveredSk, "summary", curLang) || hoveredSk.summary_en)}</div>` : ""}
       </div>`
    : `<div class="mp-hover-info muted">스킬 네모칸에 마우스를 올리면 상세 효과·선행 조건을 표시합니다. <strong>좌클릭 = +1 투자 · 우클릭 = −1 회수</strong></div>`;

  return `
    <div class="panel mp-shell" style="margin-bottom:14px; border-color:rgba(56,189,248,0.48); background:linear-gradient(180deg, rgba(16,29,42,0.95), rgba(10,17,24,0.98))">
      ${headerBar}
      ${customChipsHtml}

      <div class="toolbar" style="gap:6px; flex-wrap:wrap; margin-bottom:8px; padding:7px 9px; border-radius:8px; border:1px solid ${isLiveEdit ? "rgba(83,242,145,0.45)" : "rgba(56,189,248,0.35)"}; background:${isLiveEdit ? "rgba(83,242,145,0.07)" : "rgba(56,189,248,0.05)"}">
        <span class="muted" style="font-size:11.5px; font-weight:700">클릭 동작 모드:</span>
        <button type="button" class="btn ${!isLiveEdit ? "btn-primary" : "btn-ghost"} btn-sm" data-mp-edit-mode="plan">🎯 목표 트리 계획 (좌클릭 +1 / 우클릭 −1)</button>
        <button type="button" class="btn ${isLiveEdit ? "btn-primary" : "btn-ghost"} btn-sm" data-mp-edit-mode="live" style="${isLiveEdit ? "background:#16A34A; border-color:#53F291" : "border-color:rgba(83,242,145,0.4); color:#53F291"}">🎮 내 현재 인게임 보유 스킬 조절 (보유 ${totalLivePts}pt · −/+ · 좌클릭+1/우클릭−1)</button>
        <span class="muted" style="font-size:11px; margin-left:auto">${isLiveEdit ? "타일을 좌클릭(+1)·우클릭(−1)하거나 아래 −/+ 버튼을 누르면 내 인게임 보유 스킬에 1포인트씩 즉시 반영됩니다." : "순서대로 타일을 클릭해 Lv.10→100 육성 순서를 계획합니다."}</span>
      </div>

      <div class="toolbar" style="gap:6px; flex-wrap:wrap; margin-bottom:10px">
        <input id="mp-build-name" class="text-input" placeholder="커스텀 빌드 이름 (예: 내 생존+파밍 트리)" value="${esc(mp.name)}" style="min-width:190px; flex:1; font-size:12px" />
        <select id="mp-role-kind" class="select-input" style="font-size:12px; width:130px">
          <option value="hybrid" ${mp.roleKind === "hybrid" ? "selected" : ""}>생존 · 지속형</option>
          <option value="farming" ${mp.roleKind === "farming" ? "selected" : ""}>파밍 · 탈출형</option>
          <option value="carry" ${mp.roleKind === "carry" ? "selected" : ""}>보관 · 운반형</option>
          <option value="combat" ${mp.roleKind === "combat" ? "selected" : ""}>전투 특화형</option>
          <option value="gather" ${mp.roleKind === "gather" ? "selected" : ""}>채집 · 제작형</option>
        </select>
        <input id="mp-color-hex" type="color" value="${esc(mp.colorHex || "#38BDF8")}" title="오버레이 강조 색상" style="width:34px; height:30px; padding:2px; border-radius:6px; border:1px solid var(--border); background:var(--bg-0); cursor:pointer" />
        <button type="button" class="btn btn-ghost btn-sm" id="btn-mp-from-live" title="현재 내 캐릭터가 인게임에서 찍어둔 스킬 상태에서 이어서 계획">📥 인게임 스캔 스킬 불러오기</button>
        <select id="sel-mp-load-preset" class="select-input" style="font-size:11.5px; width:auto; max-width:210px" title="참고용 추천 프리셋이 필요할 때만 선택해 불러옵니다">
          <option value="">참고 프리셋 불러오기 (선택)...</option>
          ${presetBuilds
            .map((pb) => `<option value="${esc(pb.build_id)}">${esc(pb.name)} (${pb.total_points ?? 0}pt)</option>`)
            .join("")}
        </select>
        <button type="button" class="btn btn-ghost btn-sm" id="btn-mp-copy-code" title="PA-BUILD:v1 공유 코드 복사">🔗 코드 복사</button>
        <button type="button" class="btn btn-ghost btn-sm" id="btn-mp-import-code" title="지인의 PA-BUILD:v1 코드 불러오기">📥 코드 입력</button>
        <button type="button" class="btn btn-ghost btn-sm" id="btn-mp-clear" style="color:var(--red)">초기화</button>
      </div>

      <div class="mp-branch-bar">${branchTabsHtml}
        <span class="mono" style="margin-left:auto; font-size:11.5px; color:${remPts === 0 ? "#FBBF24" : "#53F291"}">
          잔여 <strong>${remPts}pt</strong> / ${maxBudget}pt${prestigeCount > 0 || prestigeKeptSet.size > 0 ? ` · <span style="color:#FDE68A">★P${prestigeCount} (계승 ${prestigeKeptSet.size}개)</span>` : ""}
        </span>
      </div>

      <div class="mp-workspace">
        <div class="mp-tree-pane">
          ${gridRowsHtml}
          ${hoverBox}
        </div>
        <div class="mp-timeline-pane">
          <div class="row-between" style="margin-bottom:6px">
            <strong style="font-size:12.5px">Lv.10 → Lv.${projLvl} 투자 순서 (${steps.length}단계)</strong>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-mp-undo-last" ${mp.seq.length ? "" : "disabled"} style="padding:1px 7px; font-size:11px">↩ 1칸 취소</button>
          </div>
          <div class="mp-timeline-scroll">${timelineHtml}</div>
          <div style="margin-top:10px; display:flex; flex-direction:column; gap:6px">
            <button type="button" class="btn btn-primary" id="btn-mp-save-apply" ${steps.length ? "" : "disabled"} style="width:100%">
              💾 내 커스텀 빌드 저장 & 인게임 [ 오버레이 적용
            </button>
            <div class="muted" style="font-size:10.8px; text-align:center">저장하면 SQLite에 영구 보관되며 인게임 <kbd>[</kbd> 숙련 순위·화살표에 즉시 반영됩니다.</div>
          </div>
        </div>
      </div>
    </div>
  `;
}

export function bindMasteryPlannerEvents(root, ctx) {
  const { state, api, toast, renderView, openAICopilot } = ctx;
  const g = state.growth;
  if (!g?.planner_catalog) return;
  const skillMap = getSkillMap(g);
  const mp = ensureMasteryPlannerState(state, g);

  root.querySelector("#btn-mp-toggle-open")?.addEventListener("click", () => {
    mp.open = !mp.open;
    renderView();
  });
  root.querySelector("#btn-mp-ai-build")?.addEventListener("click", () => {
    const ch = g.profile?.character_key || "현재 캐릭터";
    if (openAICopilot) {
      openAICopilot(`${ch} Lv.${g.profile?.character_level || 50} 기준으로 생존 메타 + 파밍 균형 커스텀 숙련 트리 짜서 플래너에 저장해줘`);
    }
  });
  root.querySelectorAll("[data-mp-load-build]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const bid = btn.dataset.mpLoadBuild;
      const b = (g.builds || []).find((x) => x.build_id === bid);
      if (!b) return;
      mp.open = true;
      mp.editingBuildId = b.is_custom ? b.build_id : "";
      mp.name = b.name;
      mp.roleKind = b.archetype_kind || "hybrid";
      mp.colorHex = b.color_hex || "#38BDF8";
      mp.description = b.description || "";
      mp.seq = expandBuildStepsToSeq(b.steps || [], skillMap);
      try {
        state.growth = await api.setActiveBuild(bid);
        toast(`커스텀 빌드 '${b.name}'을(를) 불러오고 인게임 [ 오버레이에 활성화했습니다.`);
      } catch (err) {
        toast(err.message, "err");
      }
      renderView();
    });
  });
  root.querySelectorAll("[data-mp-del-build]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const bid = btn.dataset.mpDelBuild;
      if (!bid) return;
      try {
        const res = await api.deleteCustomMasteryBuild(bid);
        state.growth = res.growth;
        if (mp.editingBuildId === bid) mp.editingBuildId = "";
        toast(res.message || "커스텀 빌드를 삭제했습니다.");
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  if (!mp.open) return;

  attachGridSplitResizer(root.querySelector(".mp-workspace"), {
    key: "planner_split",
    defaultPct: 60,
    minPct: 40,
    maxPct: 76,
    breakpointPx: 980,
  });

  root.querySelector("#mp-build-name")?.addEventListener("input", (e) => {
    mp.name = e.target.value;
  });
  root.querySelector("#mp-role-kind")?.addEventListener("change", (e) => {
    mp.roleKind = e.target.value;
  });
  root.querySelector("#mp-color-hex")?.addEventListener("input", (e) => {
    mp.colorHex = e.target.value;
  });

  root.querySelectorAll("[data-mp-branch]").forEach((btn) => {
    btn.addEventListener("click", () => {
      mp.branch = btn.dataset.mpBranch;
      renderView();
    });
  });

  const prestigeKeptSet = new Set(g?.prestige?.kept_skills || g?.planner_catalog?.prestige_kept_skills || []);

  const tryAddPoint = (sid) => {
    const next = [...mp.seq, sid];
    const check = isSequenceValid(next, skillMap, prestigeKeptSet);
    if (!check.ok) {
      toast(check.reason, "err");
      return;
    }
    mp.seq = next;
    mp.lastPulseSkillId = sid;
    renderView();
  };

  const tryRemovePoint = (sid) => {
    const idx = mp.seq.lastIndexOf(sid);
    if (idx < 0) return;
    const next = mp.seq.slice(0, idx).concat(mp.seq.slice(idx + 1));
    const check = isSequenceValid(next, skillMap, prestigeKeptSet);
    if (!check.ok) {
      toast(`하위 티어/선행 조건 때문에 먼저 상위 스킬을 회수해야 합니다 (${check.reason})`, "err");
      return;
    }
    mp.seq = next;
    mp.lastPulseSkillId = sid;
    renderView();
  };

  root.querySelectorAll("[data-mp-toggle-prestige]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sid = btn.dataset.mpTogglePrestige;
      if (!sid) return;
      const curList = Array.from(prestigeKeptSet);
      const nextList = prestigeKeptSet.has(sid) ? curList.filter((x) => x !== sid) : [...curList, sid];
      const curCount = Number(g?.prestige?.count || 0);
      try {
        const res = await api.savePrestige({
          count: Math.max(curCount, nextList.length),
          kept_skills: nextList,
        });
        state.growth = res.growth;
        toast(
          prestigeKeptSet.has(sid)
            ? "프레스티지 영구 계승 스킬을 해제했습니다."
            : "★ 7티어 스킬을 프레스티지 영구 계승(0pt · Lv.1부터 활성)으로 등록했습니다!"
        );
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  root.querySelectorAll("[data-mp-edit-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      mp.editMode = btn.dataset.mpEditMode === "live" ? "live" : "plan";
      renderView();
    });
  });

  const adjustLiveSkillRank = async (sid, nextRank) => {
    const sk = skillMap.get(sid);
    if (!sk) return;
    const maxR = Number(sk.max_rank || 5);
    const clamped = Math.max(0, Math.min(maxR, Number(nextRank || 0)));
    try {
      mp.lastPulseSkillId = sid;
      state.growth = await api.setSkillRank(sid, clamped);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  };

  root.querySelectorAll("[data-mp-live-skill]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      adjustLiveSkillRank(btn.dataset.mpLiveSkill, Number(btn.dataset.mpLiveRank || 0));
    });
  });

  root.querySelectorAll("[data-mp-tile]").forEach((tile) => {
    const sid = tile.dataset.mpTile;
    tile.addEventListener("click", () => {
      if (mp.editMode === "live") {
        const sk = skillMap.get(sid);
        const cur = Number(sk?.current_rank || 0);
        const maxR = Number(sk?.max_rank || 5);
        if (cur < maxR) adjustLiveSkillRank(sid, cur + 1);
      } else {
        tryAddPoint(sid);
      }
    });
    tile.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      if (mp.editMode === "live") {
        const sk = skillMap.get(sid);
        const cur = Number(sk?.current_rank || 0);
        if (cur > 0) adjustLiveSkillRank(sid, cur - 1);
      } else {
        tryRemovePoint(sid);
      }
    });
    tile.addEventListener("mouseenter", () => {
      if (mp.hoveredSkillId !== sid) {
        mp.hoveredSkillId = sid;
        const box = root.querySelector(".mp-hover-info");
        const sk = skillMap.get(sid);
        if (box && sk) {
          box.innerHTML = `<strong>${sk.name_ko} (${sk.name_en || ""})</strong> · Tier ${sk.tier} · 최대 ${sk.max_rank}pt${sk.adoption_pct ? ` · 채택 ${sk.adoption_pct}%` : ""}${sk.summary_en ? `<div class="muted" style="font-size:11px; margin-top:2px">${sk.summary_en}</div>` : ""}`;
        }
      }
    });
  });

  root.querySelectorAll("[data-mp-pop-skill]").forEach((btn) => {
    btn.addEventListener("click", () => tryRemovePoint(btn.dataset.mpPopSkill));
  });
  root.querySelector("#btn-mp-undo-last")?.addEventListener("click", () => {
    if (mp.seq.length) {
      mp.seq = mp.seq.slice(0, -1);
      renderView();
    }
  });
  root.querySelector("#btn-mp-clear")?.addEventListener("click", () => {
    mp.seq = [];
    mp.editingBuildId = "";
    renderView();
  });
  root.querySelector("#sel-mp-load-preset")?.addEventListener("change", (e) => {
    const bid = e.target.value;
    if (!bid) return;
    const act = (g.builds || []).find((b) => b.build_id === bid);
    if (!act) return;
    mp.editingBuildId = "";
    mp.name = `${act.name} (내 커스텀)`;
    mp.roleKind = act.archetype_kind || "hybrid";
    mp.colorHex = act.color_hex || "#38BDF8";
    mp.seq = expandBuildStepsToSeq(act.steps || [], skillMap);
    toast(`참고 프리셋 '${act.name}' (${mp.seq.length}pt)을 플래너에 불러왔습니다. 자유롭게 수정 후 저장하세요!`);
    renderView();
  });
  root.querySelector("#btn-mp-from-live")?.addEventListener("click", () => {
    const ranks = g.planner_catalog?.user_skill_ranks || {};
    // Order live skills by branch then tier ascending so tier gates always hold cleanly!
    const liveEntries = Object.entries(ranks)
      .filter(([, rk]) => Number(rk) > 0)
      .map(([sid, rk]) => ({ sid, rk: Number(rk), sk: skillMap.get(sid) }))
      .filter((x) => Boolean(x.sk))
      .sort((a, b) => String(a.sk.branch).localeCompare(String(b.sk.branch)) || Number(a.sk.tier || 1) - Number(b.sk.tier || 1));
    const seq = [];
    for (const e of liveEntries) {
      for (let i = 0; i < Math.min(e.rk, Number(e.sk.max_rank || 5)); i += 1) {
        if (seq.length < 91) seq.push(e.sid);
      }
    }
    mp.editingBuildId = "";
    mp.name = `${g.profile?.profile_name || "내 캐릭터"} 현재 트리 (확장 계획)`;
    mp.seq = seq;
    mp.editMode = "plan";
    toast(`현재 인게임 보유 스킬 ${seq.length}pt를 불러왔습니다. 이어서 다음 포인트를 찍어 보세요!`);
    renderView();
  });
  root.querySelector("#btn-mp-copy-code")?.addEventListener("click", async () => {
    const { steps } = evaluatePlannerSequence(mp.seq, skillMap);
    if (!steps.length) {
      toast("먼저 최소 1개 이상의 스킬을 찍어 주세요.", "err");
      return;
    }
    const code = encodeBuildShareCode(mp.name, mp.roleKind, mp.colorHex, steps);
    try {
      await navigator.clipboard.writeText(code);
      toast("숙련 빌드 공유 코드(PA-BUILD:v1)를 클립보드에 복사했습니다!");
    } catch (_) {
      window.prompt("아래 코드를 복사해 공유하세요:", code);
    }
  });
  root.querySelector("#btn-mp-import-code")?.addEventListener("click", () => {
    const raw = window.prompt("공유받은 PA-BUILD:v1:... 코드를 붙여넣으세요:");
    if (!raw) return;
    try {
      const obj = decodeBuildShareCode(raw);
      const pseudoSteps = obj.s.map((pair, i) => [i + 1, pair[0], pair[1], ""]);
      mp.editingBuildId = "";
      mp.name = obj.n || "공유받은 빌드";
      mp.roleKind = obj.r || "hybrid";
      mp.colorHex = obj.c || "#38BDF8";
      mp.seq = expandBuildStepsToSeq(pseudoSteps, skillMap);
      toast(`공유 빌드 '${mp.name}' (${mp.seq.length}pt) 불러오기 완료!`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-mp-save-apply")?.addEventListener("click", async () => {
    const { steps } = evaluatePlannerSequence(mp.seq, skillMap);
    if (!steps.length) {
      toast("최소 1개 이상의 스킬을 찍은 뒤 저장해 주세요.", "err");
      return;
    }
    const nameVal = (root.querySelector("#mp-build-name")?.value || mp.name || "").trim() || "내 커스텀 숙련 빌드";
    mp.name = nameVal;
    try {
      const res = await api.saveCustomMasteryBuild({
        build_id: mp.editingBuildId || undefined,
        name: nameVal,
        role_kind: mp.roleKind,
        color_hex: mp.colorHex,
        description: mp.description || `직접 설계한 Lv.10→${Math.min(100, 9 + mp.seq.length)} 커스텀 트리`,
        activate: true,
        steps: steps.map((st, idx) => ({
          skill_id: st.skill_id,
          target_rank: st.target_rank,
          reason: `커스텀 #${idx + 1} (Lv.${st.level_start}${st.level_end > st.level_start ? `–${st.level_end}` : ""})`,
        })),
      });
      mp.editingBuildId = res.build_id || mp.editingBuildId;
      state.growth = res.growth;
      toast(res.message || "커스텀 숙련 빌드를 저장하고 인게임 [ 오버레이에 적용했습니다!");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
}

/** Dedicated standalone left-sidebar tab view (`5. 숙련 플래너`). */
export function renderMasteryPlannerView(root, ctx) {
  const { state, esc } = ctx;
  const g = state.growth;
  if (!g) {
    root.innerHTML = `<div class="empty-state">숙련 데이터를 불러오는 중...</div>`;
    return;
  }
  const html = renderMasteryPlannerSection(state, g, esc, { standalone: true });
  root.innerHTML =
    html ||
    `<div class="empty-state">이 게임 팩에는 숙련 플래너 카탈로그가 등록되어 있지 않습니다.</div>`;
  bindMasteryPlannerEvents(root, ctx);
}
