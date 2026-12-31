/* ==================== TAB 4: 캐릭터 & 성장 ==================== */
import { getLang, pickLangField } from "../i18n.js";
import { attachGridSplitResizer } from "../layout_resizer.js";

export function renderGrowthView(root, ctx) {
  const { state, api, esc, toast, loadCoreState, renderView, switchView } = ctx;
  const g = state.growth;
  if (!g) return;
  const curLang = getLang();

  const ROLE_TAG_META = {
    farming: { label: "파밍 · 탈출형", bg: "rgba(20,184,166,0.16)", fg: "#2DD4BF" },
    combat: { label: "전투 집중형", bg: "rgba(244,63,94,0.16)", fg: "#FB7185" },
    hybrid: { label: "생존 · 지속형", bg: "rgba(245,158,11,0.16)", fg: "#FBBF24" },
    carry: { label: "보관 · 운반형", bg: "rgba(168,85,247,0.16)", fg: "#C084FC" },
    gather: { label: "채집 · 제작형", bg: "rgba(249,115,22,0.16)", fg: "#FB923C" },
  };
  const TREE_KO_SHORT =
    curLang === "en"
      ? { cunning: "Cunning", physiology: "Physiology", survival: "Survival", arms: "Arms", martial: "Martial" }
      : curLang === "zh"
        ? { cunning: "巧技", physiology: "体格", survival: "生存", arms: "近战", martial: "枪械" }
        : curLang === "ja"
          ? { cunning: "技巧", physiology: "身体", survival: "生存", arms: "近接", martial: "銃術" }
          : { cunning: "기교", physiology: "신체", survival: "생존", arms: "근접", martial: "총기" };
  const CHAR_KO_SHORT =
    curLang === "en"
      ? { gabriel: "Gabriel", eva: "Eva", hugo: "Hugo", marie: "Marie", otto: "Otto", serine: "Serine" }
      : curLang === "zh"
        ? { gabriel: "加百列", eva: "伊娃", hugo: "雨果", marie: "玛丽", otto: "奥托", serine: "瑟琳" }
        : curLang === "ja"
          ? { gabriel: "ガブリエル", eva: "エヴァ", hugo: "ユーゴ", marie: "マリー", otto: "オットー", serine: "セリーヌ" }
          : { gabriel: "가브리엘", eva: "에바", hugo: "휴고", marie: "마리", otto: "오토", serine: "세린" };

  const renderBuildCard = (b) => {
    const rmeta = ROLE_TAG_META[b.archetype_kind] || ROLE_TAG_META.farming;
    const tp = b.tree_points && typeof b.tree_points === "object" ? Object.entries(b.tree_points) : [];
    const tpLine = tp.length
      ? tp
          .filter(([, v]) => Number(v) > 0)
          .sort((a, b2) => Number(b2[1]) - Number(a[1]))
          .map(([k, v]) => `${TREE_KO_SHORT[k] || k} ${v}pt`)
          .join(" · ")
      : "";
    const recChars = (b.recommended_characters || [])
      .map((ck) => CHAR_KO_SHORT[ck] || ck)
      .join(" / ");
    return `
      <button type="button" class="map-select-card ${b.is_active ? "active" : ""}" data-build-id="${esc(b.build_id)}" style="text-align:left">
        <div class="row-between" style="gap:6px; margin-bottom:4px">
          <span class="badge" style="background:${rmeta.bg}; color:${rmeta.fg}; font-size:10.5px">${esc(rmeta.label)}</span>
          ${b.total_points ? `<span class="muted mono" style="font-size:11px">핵심 ${b.total_points}/91pt</span>` : ""}
          ${b.is_active ? `<span class="badge badge-essential">선택 중</span>` : ""}
        </div>
        <div style="margin-bottom:4px"><strong style="color:${esc(b.color_hex)}; font-size:14px">${esc(b.name)}</strong></div>
        <div class="muted" style="font-size:11.8px; line-height:1.42">${esc(b.description || "")}</div>
        ${
          tpLine || recChars
            ? `<div class="muted mono" style="font-size:11px; margin-top:6px; padding-top:5px; border-top:1px solid rgba(255,255,255,0.06)">
                ${tpLine ? `<span>${esc(tpLine)}</span>` : ""}
                ${recChars ? `<span style="margin-left:6px; color:var(--text-1)">추천: ${esc(recChars)}</span>` : ""}
              </div>`
            : ""
        }
      </button>
    `;
  };

  const hasActivePlan = g.has_active_plan !== false && Boolean(g.mastery_plan?.build_id);
  const allBuilds = g.builds || [];
  const customBuildsOnly = allBuilds.filter((b) => b.is_custom);
  const presetBuildsOnly = allBuilds.filter((b) => !b.is_custom);
  const activeBuildObj = allBuilds.find((b) => b.is_active) || null;
  const prestigeInfo = g.prestige || { count: g.xp_snapshot?.prestige_level || 0, kept_skills: [], tier7_skills: [] };
  const branchAllocMap = g.branch_allocated_points || {};
  const BRANCH_ALLOC_DEFS = [
    ["cunning", "기교"],
    ["physiology", "신체"],
    ["survival", "생존"],
    ["arms", "근접 전투"],
    ["martial", "총기술"],
  ];
  const ownedLiveSkills = (g.skills || [])
    .filter((sk) => Number(sk.current_rank || 0) > 0)
    .sort(
      (a, b) =>
        String(a.branch || "").localeCompare(String(b.branch || "")) ||
        Number(a.tier || 1) - Number(b.tier || 1) ||
        String(a.name_ko || "").localeCompare(String(b.name_ko || ""))
    );

  const ownedLiveSkillsHtml = ownedLiveSkills.length
    ? `
      <div style="margin-top:10px; padding-top:10px; border-top:1px solid rgba(255,255,255,0.08)">
        <div class="row-between" style="margin-bottom:6px; gap:8px; flex-wrap:wrap">
          <strong style="font-size:12.5px; color:#7DD3FC">내 현재 인게임 보유 스킬 1포인트씩 조절 (${ownedLiveSkills.length}종 · −/+ 버튼 또는 이름 좌클릭 +1 / 우클릭 −1)</strong>
          <span class="muted" style="font-size:11px">0으로 내리면 보유 목록에서 깔끔하게 제거됩니다</span>
        </div>
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:6px">
          ${ownedLiveSkills
            .map((sk) => {
              const curR = Number(sk.current_rank || 0);
              const maxR = Number(sk.max_rank || 5);
              const brKo = TREE_KO_SHORT[sk.branch] || sk.branch;
              const shortKo = sk.name || pickLangField(sk, "name", curLang) || String(sk.name_ko || sk.skill_id).split("(")[0].trim();
              return `
                <div class="row-between" style="padding:5px 8px; border:1px solid var(--border); border-radius:7px; background:rgba(255,255,255,0.02); gap:6px">
                  <button
                    type="button"
                    class="btn btn-ghost btn-sm"
                    data-live-skill-chip="${esc(sk.skill_id)}"
                    data-cur-rank="${curR}"
                    data-max-rank="${maxR}"
                    title="좌클릭: +1 증가 / 우클릭: −1 감소 (0이 되면 해제)"
                    style="border:none; padding:2px 4px; text-align:left; flex:1; min-width:0; justify-content:flex-start"
                  >
                    <span class="badge badge-neutral mono" style="font-size:10px; margin-right:5px">${esc(brKo)} T${sk.tier || 1}</span>
                    <strong style="font-size:12px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap">${esc(shortKo)}</strong>
                  </button>
                  <div class="stepper" style="flex-shrink:0">
                    <button type="button" data-skill="${esc(sk.skill_id)}" data-rank="${Math.max(0, curR - 1)}" title="1포인트 감소">−</button>
                    <span class="mono" style="min-width:30px; text-align:center">${curR}/${maxR}</span>
                    <button type="button" data-skill="${esc(sk.skill_id)}" data-rank="${Math.min(maxR, curR + 1)}" ${curR >= maxR ? "disabled" : ""} title="1포인트 증가">+</button>
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
      </div>
    `
    : `<div class="muted" style="margin-top:8px; font-size:11.5px">아직 등록된 보유 스킬이 없습니다. 인게임 숙련 탭에서 <kbd>[</kbd> 키로 스캔하거나 우측 <strong>[🎮 타일에서 보유 스킬 +/− 찍기]</strong>로 원하는 스킬만 하나씩 올릴 수 있습니다.</div>`;

  const branchAllocBarHtml = `
    <div class="panel" style="margin-bottom:14px; border-color:rgba(56,189,248,0.35)">
      <div class="panel-header" style="margin-bottom:8px; gap:8px; flex-wrap:wrap">
        <div>
          <h2 class="panel-title">내 캐릭터 숙련 초기 세팅 · 5계열 할당 포인트 & 보유 스킬 개별 조절</h2>
          <div class="muted" style="font-size:12px">
            인게임 <strong>숙련(해골·세부)</strong> 화면에서 <kbd>[</kbd> 키로 스캔한 뒤, 잘못 읽혔거나 바뀐 스킬은 아래 <strong>− / + (또는 좌클릭 +1 · 우클릭 −1)</strong>으로 하나씩 편하게 조절하세요.
          </div>
        </div>
        <div class="chip-row" style="gap:6px; flex-wrap:wrap">
          <button type="button" class="btn btn-ghost btn-sm" id="btn-go-live-skill-tiles" style="border-color:rgba(83,242,145,0.45); color:#53F291">🎮 타일에서 보유 스킬 +/− 찍기 →</button>
          <button type="button" class="btn btn-primary btn-sm" id="btn-go-mastery-planner">🧩 숙련 플래너 (목표 트리 설계) →</button>
        </div>
      </div>
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(150px, 1fr)); gap:8px; margin-bottom:8px">
        ${BRANCH_ALLOC_DEFS.map(([bk, bko]) => {
          const brObj = (g.mastery_plan?.branches || []).find((b) => b.branch === bk);
          const scanned = Number(brObj?.invested_points || 0);
          const alloc = branchAllocMap[bk] ?? "";
          const needsScan = alloc !== "" && Number(alloc) > scanned;
          return `
            <div style="padding:8px 10px; border:1px solid ${needsScan ? "rgba(251,191,36,0.45)" : "var(--border)"}; border-radius:8px; background:var(--bg-1)">
              <div class="row-between" style="margin-bottom:4px">
                <strong style="font-size:12.5px">${esc(bko)}</strong>
                <span class="muted mono" style="font-size:11px">보유 ${scanned}pt</span>
              </div>
              <div style="display:flex; align-items:center; gap:6px">
                <input type="number" min="0" max="91" class="text-input mono" data-branch-alloc-input="${bk}" value="${esc(alloc)}" placeholder="할당 pt" style="width:100%; font-size:12px; padding:4px 6px" />
              </div>
              ${needsScan ? `<div style="font-size:10.5px; color:#FDE68A; margin-top:3px">▸ 세부 탭 [ 스캔 또는 +/− 추가</div>` : ""}
            </div>
          `;
        }).join("")}
      </div>
      <div class="toolbar" style="gap:8px; flex-wrap:wrap">
        <button type="button" class="btn btn-ghost btn-sm" id="btn-save-branch-alloc">5계열 할당 포인트 저장</button>
        <span class="muted" style="font-size:11.5px">스킬을 한 번에 다 지우지 않고 개별 스킬마다 1포인트씩 올리거나 내릴 수 있습니다.</span>
      </div>
      ${ownedLiveSkillsHtml}
    </div>
  `;

  const prestigeKeptSet = new Set(prestigeInfo.kept_skills || []);
  const tier7List = prestigeInfo.tier7_skills || [];
  const prestigeTier7Html = tier7List.length
    ? `
      <details style="margin-top:8px; padding-top:8px; border-top:1px solid rgba(255,255,255,0.08)" ${prestigeKeptSet.size ? "open" : ""}>
        <summary style="cursor:pointer; font-size:12px; color:#FDE68A; font-weight:700">
          ★ 프레스티지 영구 계승 7티어 스킬 선택 (현재 ${prestigeKeptSet.size}개 · Lv.100 초기화 후 Lv.1부터 0pt 영구 유지)
        </summary>
        <div class="muted" style="font-size:11px; margin:4px 0 6px">프레스티지로 유지 중인 7티어 스킬을 체크하면 숙련 플래너 91pt 예산에서 0pt로 처리되고 티어 잠금이 자동 해제됩니다.</div>
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(175px, 1fr)); gap:5px; max-height:165px; overflow:auto">
          ${tier7List
            .map(
              (t7) => `
              <label style="display:flex; align-items:center; gap:5px; padding:4px 7px; border-radius:6px; border:1px solid ${t7.kept ? "#FBBF24" : "var(--border)"}; background:${t7.kept ? "rgba(251,191,36,0.12)" : "var(--bg-1)"}; font-size:11.5px; cursor:pointer">
                <input type="checkbox" data-prestige-t7="${esc(t7.skill_id)}" ${t7.kept ? "checked" : ""} />
                <span><strong data-no-i18n="1">${esc(t7.name || pickLangField(t7, "name", curLang) || t7.name_ko.split("(")[0].trim())}</strong> <span class="muted">(${esc(t7.branch_label || t7.branch_ko)})</span></span>
              </label>
            `
            )
            .join("")}
        </div>
        <div class="toolbar" style="margin-top:6px; gap:6px">
          <button type="button" class="btn btn-primary btn-sm" id="btn-save-prestige-t7">프레스티지 계승 스킬 저장</button>
        </div>
      </details>
    `
    : "";

  const buildCards = `
    ${
      activeBuildObj
        ? `<div class="row-between" style="margin-bottom:8px; gap:8px; flex-wrap:wrap">
             <span class="badge badge-essential">활성 계획: ${esc(activeBuildObj.name)}${activeBuildObj.is_custom ? " (내 커스텀)" : " (참고 프리셋)"}</span>
             <button type="button" class="btn btn-ghost btn-sm" id="btn-clear-active-build" style="color:var(--red)">활성 계획 해제 (빈 상태로)</button>
           </div>
           <div class="map-selector-row" style="margin-bottom:8px">${renderBuildCard(activeBuildObj)}</div>`
        : `<div style="padding:10px 12px; border-radius:8px; border:1px dashed rgba(56,189,248,0.45); background:rgba(56,189,248,0.06); margin-bottom:8px; font-size:12.5px">
             <strong>현재 활성 숙련 계획: 미설정</strong> — 사람마다 원하는 육성이 다르므로 기본 추천 스킬을 강제로 채우지 않습니다.<br/>
             <span class="muted">좌측 <strong>[5. 숙련 플래너]</strong>에서 나만의 트리를 직접 만들어 저장하거나, 아래에서 참고 프리셋을 선택해 적용할 수 있습니다.</span>
           </div>`
    }
    ${
      customBuildsOnly.length
        ? `<div style="margin-bottom:8px">
             <div class="muted" style="font-size:11.5px; margin-bottom:4px">내 커스텀 숙련 트리 (${customBuildsOnly.length}종)</div>
             <div class="map-selector-row">${customBuildsOnly.map(renderBuildCard).join("")}</div>
           </div>`
        : ""
    }
    ${
      presetBuildsOnly.length
        ? `<details>
             <summary class="muted" style="cursor:pointer; user-select:none; font-size:12px; padding:4px 2px">
               참고용 커뮤니티 추천 프리셋 펼쳐 보기 (${presetBuildsOnly.length}종 · 선택 시에만 적용)
             </summary>
             <div class="map-selector-row" style="margin-top:8px">${presetBuildsOnly.map(renderBuildCard).join("")}</div>
           </details>`
        : ""
    }
  `;
  const legacyBuildCards = "";

  const mustPicks = g.universal_must_picks || [];
  const mustPicksDoneCnt = mustPicks.filter((u) => u.completed).length;
  const metaBanner = g.meta_guidance_banner || null;
  const weaponPrefs = g.weapon_preferences || [];
  const curWeaponPref = g.active_weapon_pref || "auto";
  const curWeaponMeta = weaponPrefs.find((w) => w.key === curWeaponPref) || weaponPrefs[0] || null;

  const survivalMetaWeaponPanelHtml =
    metaBanner || weaponPrefs.length
      ? `
      <div class="panel" style="margin-bottom:14px; border-color:rgba(245,158,11,0.45); background:linear-gradient(180deg, rgba(245,158,11,0.08), rgba(8,18,23,0.45))">
        ${
          metaBanner
            ? `<div style="margin-bottom:${weaponPrefs.length ? "10px" : "0"}">
                <div style="font-weight:800; color:#FBBF24; font-size:13.5px; margin-bottom:4px" data-no-i18n="1">${esc(metaBanner.headline || pickLangField(metaBanner, "headline", curLang) || metaBanner.headline_ko)}</div>
                <div class="muted" style="font-size:12px; line-height:1.48" data-no-i18n="1">${esc(metaBanner.summary || pickLangField(metaBanner, "summary", curLang) || metaBanner.summary_ko)}</div>
              </div>`
            : ""
        }
        ${
          weaponPrefs.length
            ? `<div style="padding-top:8px; border-top:1px solid rgba(255,255,255,0.08)">
                <div class="row-between" style="gap:8px; flex-wrap:wrap; margin-bottom:6px">
                  <strong style="font-size:12.5px; color:#FDE68A">⚔ 선호 무기 맞춤 스위치 (양손 vs 한손 근접 · 장총 vs 권총 분리 적용)</strong>
                  <span class="badge badge-valuable mono" data-no-i18n="1">${esc(curWeaponMeta?.label || pickLangField(curWeaponMeta, "label", curLang) || curWeaponMeta?.label_ko || curWeaponPref)}</span>
                </div>
                <div class="chip-row" style="gap:6px; flex-wrap:wrap">
                  ${weaponPrefs
                    .map(
                      (wp) => `
                      <button
                        type="button"
                        class="btn ${wp.key === curWeaponPref ? "btn-primary" : "btn-ghost"} btn-sm"
                        data-weapon-pref="${esc(wp.key)}"
                        data-no-i18n="1"
                        title="${esc(wp.summary || wp.note || pickLangField(wp, "summary", curLang) || wp.summary_ko || "")}"
                      >${esc(wp.label || pickLangField(wp, "label", curLang) || wp.label_ko)}</button>
                    `
                    )
                    .join("")}
                </div>
                ${
                  (curWeaponMeta?.summary || curWeaponMeta?.note || curWeaponMeta?.summary_ko)
                    ? `<div class="muted" style="font-size:11.5px; margin-top:6px" data-no-i18n="1">▸ ${esc(curWeaponMeta.summary || curWeaponMeta.note || pickLangField(curWeaponMeta, "summary", curLang) || curWeaponMeta.summary_ko)}</div>`
                    : ""
                }
              </div>`
            : ""
        }
      </div>
    `
      : "";
  const mustPickBannerHtml = mustPicks.length
    ? `
      <div class="panel" style="margin-bottom:14px; border-color:rgba(251,191,36,0.38); background:linear-gradient(180deg, rgba(251,191,36,0.06), rgba(8,18,23,0.4))">
        <div class="panel-header" style="margin-bottom:6px">
          <div>
            <h2 class="panel-title" style="color:#FDE68A">★ 전 캐릭터 공통 필수 코어 6종 (${mustPicks
              .map((u) => `${u.completed ? "✔" : "○"}${u.name || pickLangField(u, "name", curLang) || u.name_ko}`)
              .join(" · ")})</h2>
            <div class="muted" style="font-size:12px">MetaForge 검증 빌드(n=105, Wilson 95% 신뢰 하한) + 커뮤니티 합의 — 18pt 필수 코어</div>
          </div>
          <span class="badge ${mustPicksDoneCnt === mustPicks.length ? "badge-essential" : "badge-valuable"} mono">달성 ${mustPicksDoneCnt} / ${mustPicks.length}종</span>
        </div>
        <details>
          <summary class="muted" style="cursor:pointer; user-select:none; font-size:12px; padding:3px 0">
            필수 코어 6종 개별 랭크 수동 조절 및 채택률 펼쳐 보기
          </summary>
          <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(275px, 1fr)); gap:8px; margin-top:8px">
            ${mustPicks
              .map(
                (u) => `
                <div style="padding:9px 11px; border:1px solid ${u.completed ? "rgba(83,242,145,0.42)" : "rgba(255,255,255,0.10)"}; border-radius:8px; background:rgba(255,255,255,0.02)">
                  <div class="row-between" style="gap:6px">
                    <div>
                      <span class="badge ${u.completed ? "badge-essential" : "badge-valuable"} mono">#${u.rank}</span>
                      <strong style="margin-left:5px; color:${u.completed ? "#53F291" : "var(--text-0)"}" data-no-i18n="1">${esc(u.name || pickLangField(u, "name", curLang) || u.name_ko)}${curLang === "en" ? "" : ` (${esc(u.name_en)})`}</strong>
                    </div>
                    <div class="stepper">
                      <button type="button" data-skill="${esc(u.skill_id)}" data-rank="${Math.max(0, (u.current_rank || 0) - 1)}">−</button>
                      <span class="mono">${u.current_rank || 0}/${u.target_rank}</span>
                      <button type="button" data-skill="${esc(u.skill_id)}" data-rank="${Math.min(u.target_rank, (u.current_rank || 0) + 1)}">+</button>
                    </div>
                  </div>
                  <div class="row-between" style="margin-top:4px; font-size:11px">
                    <span class="muted">${esc(u.branch_label || u.branch_ko)} T${u.tier} · 목표 ${u.target_rank}pt</span>
                    <span class="mono" style="color:#7DD3FC">채택 ${u.adoption_pct}% (W95 ${u.wilson95_pct}%)</span>
                  </div>
                  <div class="muted" style="font-size:11.5px; margin-top:4px" data-no-i18n="1">${esc(u.reason || pickLangField(u, "reason", curLang) || u.reason_ko)}</div>
                </div>
              `
              )
              .join("")}
          </div>
        </details>
      </div>
    `
    : "";

  const stepRows = (g.steps || [])
    .map(
      (st) => `
      <div class="chain-step-row ${st.priority_rank === 1 ? "is-active" : st.completed ? "is-done" : ""}">
        <div style="flex:1">
          <div class="chip-row" style="gap:6px">
            <span class="badge badge-neutral mono">#${st.step_order}</span>
            <strong data-no-i18n="1">${esc(st.name || pickLangField(st, "name", curLang) || st.name_ko)}</strong>
            <span class="muted" style="font-size:12px">(${esc(st.branch_label)} · T${st.tier})</span>
            <span class="badge ${st.completed ? "badge-essential" : st.prereq_met ? "badge-valuable" : "badge-neutral"}">${esc(st.action_label)}</span>
          </div>
          <div class="muted" style="font-size:12px; margin-top:3px" data-no-i18n="1">${esc(st.reason)}</div>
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
  const rm = g.mastery_roadmap;
  const circled = ["①", "②", "③", "④", "⑤"];
  const branchRankCards = (mp?.branches || [])
    .filter((br) => !br.excluded_combat)
    .map((br) => {
      const sym = circled[(br.rank || 1) - 1] || `#${br.rank}`;
      const subRows = (br.skills || [])
        .map(
          (sk) => {
            const curR = Number(sk.current_rank || 0);
            const maxR = Number(sk.max_rank || 5);
            return `
          <div class="row-between" style="padding:5px 0; border-bottom:1px solid rgba(255,255,255,0.05); font-size:12.5px; gap:6px">
            <div style="min-width:0; flex:1">
              <span class="mono" style="color:${sk.completed ? "var(--text-2)" : mp.color_hex}; font-weight:700">${sk.completed ? "✔" : `${sk.sub_rank}.`}</span>
              <span data-no-i18n="1" style="margin-left:5px; ${sk.completed ? "text-decoration:line-through; color:var(--text-2)" : "font-weight:600"}">${esc(sk.name || pickLangField(sk, "name", curLang) || sk.name_ko)}</span>
              <span class="muted mono" style="margin-left:4px">${curR}→${sk.target_rank}</span>
            </div>
            <div class="chip-row" style="gap:5px; align-items:center; flex-shrink:0">
              <div class="stepper">
                <button type="button" data-skill="${esc(sk.skill_id)}" data-rank="${Math.max(0, curR - 1)}" title="보유 랭크 -1">−</button>
                <span class="mono" style="font-size:11px; min-width:26px; text-align:center">${curR}/${maxR}</span>
                <button type="button" data-skill="${esc(sk.skill_id)}" data-rank="${Math.min(maxR, curR + 1)}" ${curR >= maxR ? "disabled" : ""} title="보유 랭크 +1">+</button>
              </div>
              <span class="badge ${sk.status_label === "즉시 투자" ? "badge-essential" : sk.status_label === "다음 포인트" ? "badge-valuable" : "badge-neutral"}" style="font-size:10.5px">${esc(sk.status_label)}</span>
            </div>
          </div>
        `;
          }
        )
        .join("");
      const brNameDisp = br.name || pickLangField(br, "name", curLang) || br.name_ko;
      return `
        <div class="panel" style="padding:12px; border-color:${br.rank === 1 ? mp.color_hex : "var(--border-0)"}">
          <div class="row-between" style="margin-bottom:8px">
            <strong style="font-size:14px; color:${br.rank === 1 ? mp.color_hex : "var(--text-0)"}" data-no-i18n="1">${sym} ${esc(brNameDisp)}${curLang === "en" ? "" : ` (${esc(br.name_en)})`}</strong>
            <span class="muted mono" style="font-size:11.5px">투자 ${br.invested_points}pt</span>
          </div>
          ${subRows || `<div class="muted">스킬 없음</div>`}
        </div>
      `;
    })
    .join("");

  const PROF_KO =
    curLang === "en"
      ? {
          scavenger: "Scavenger (Gather · Ore & Cloth Refining)",
          naturalist: "Naturalist (Gather · Herbs & Spices)",
          conservator: "Conservator (Gather · Powder & Mechanisms)",
          outfitter: "Outfitter (Craft · Bags & Armor Plates)",
          physician: "Physician (Craft · Medicine & Ampoules)",
          cook: "Cook (Craft · Food & Buffs)",
          artificer: "Artificer (Craft · Tools, Lanterns & Trinkets)",
          metallurgist: "Metallurgist (Craft · Armor & Melee)",
          gunsmith: "Gunsmith (Craft · Firearms & Ammo)",
        }
      : curLang === "zh"
        ? {
            scavenger: "拾荒者（采集 · 矿石/织物精炼）",
            naturalist: "博物学家（采集 · 草药/香料精炼）",
            conservator: "修缮师（采集 · 火药/机械零件精炼）",
            outfitter: "军需裁缝（制作 · 背包/护甲插板）",
            physician: "医师（制作 · 药品/安瓿）",
            cook: "厨师（制作 · 料理/增益）",
            artificer: "巧匠（制作 · 工具/提灯/饰品）",
            metallurgist: "冶金师（制作 · 护甲/近战武器）",
            gunsmith: "枪匠（制作 · 枪械/弹药）",
          }
        : curLang === "ja"
          ? {
              scavenger: "スカベンジャー（採集 · 鉱石/布地精錬）",
              naturalist: "博物学者（採集 · 薬草/香辛料精錬）",
              conservator: "保存修復師（採集 · 火薬/機械部品精錬）",
              outfitter: "装具職人（製作 · バッグ/防具プレート）",
              physician: "医師（製作 · 医薬品/アンプル）",
              cook: "料理人（製作 · 料理/バフ）",
              artificer: "工匠（製作 · 道具/ランタン/装身具）",
              metallurgist: "冶金術師（製作 · 防具/近接武器）",
              gunsmith: "銃器職人（製作 · 銃器/弾薬）",
            }
          : {
              scavenger: "수집가 / 수색꾼 (채집 · 광물/원단 정제)",
              naturalist: "박물학자 (채집 · 약초/향신료 정제)",
              conservator: "보존가 (채집 · 화약/기계부품 정제)",
              outfitter: "복식 제작자 / 장비 장인 (제작 · 가방/방어판)",
              physician: "의사 (제작 · 의약품/앰풀)",
              cook: "요리사 (제작 · 음식/버프)",
              artificer: "장인 (제작 · 집게/랜턴/장신구)",
              metallurgist: "야금술사 (제작 · 방어구/근접무기)",
              gunsmith: "총기 장인 (제작 · 총기/탄약)",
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

  const roadmapStagesHtml = (rm?.stages || [])
    .map((st) => {
      const switchChip = st.branch_switch_label
        ? `<span class="badge badge-quest" style="margin-right:4px">↪ ${esc(st.branch_switch_label)}</span>`
        : "";
      const phaseBadge =
        st.phase === "surplus"
          ? `<span class="badge badge-neutral">서브 추천</span>`
          : st.phase === "tier_filler"
            ? `<span class="badge badge-valuable">티어 해금 누적</span>`
            : `<span class="badge ${st.is_active ? "badge-essential" : "badge-neutral"}">핵심</span>`;
      return `
        <div class="chain-step-row ${st.is_active ? "is-active" : st.completed ? "is-done" : ""}" style="padding:8px 10px">
          <div style="flex:1">
            <div class="chip-row" style="gap:6px; flex-wrap:wrap">
              <span class="badge badge-neutral mono">Stage ${st.stage_num}</span>
              ${switchChip}
              <strong style="color:${st.is_active ? "var(--green)" : "var(--text-0)"}">[${esc(st.branch_ko)}] ${esc(st.skill_name_ko)}</strong>
              <span class="mono muted" style="font-size:12px">${st.current_rank}→${st.target_rank} (${esc(st.branch_ko)} ${st.branch_cum_points}pt · 목표 Lv.${st.target_level})</span>
              ${phaseBadge}
            </div>
            <div class="muted" style="font-size:11.5px; margin-top:3px">${esc(st.reason)}</div>
          </div>
          <span class="mono" style="font-size:11.5px; color:${st.completed ? "var(--text-2)" : "var(--accent)"}">
            ${st.completed ? "✔ 완료" : `+${st.points_needed}pt`}
          </span>
        </div>
      `;
    })
    .join("");

  const surplusCardsHtml = (rm?.surplus_recommendations || [])
    .slice(0, 6)
    .map(
      (sr) => `
      <div class="key-row" style="padding:6px 0">
        <div>
          <span class="badge badge-valuable mono">서브 #${sr.rank}</span>
          <strong style="margin-left:6px">[${esc(sr.branch_ko)}] ${esc(sr.name_ko)}</strong>
          <span class="muted mono" style="margin-left:4px">${sr.current_rank}→${sr.suggested_target_rank}/${sr.max_rank} (+${sr.extra_points}pt)</span>
          <span class="badge badge-neutral" style="margin-left:6px; font-size:10.5px">${esc(sr.synergy_tag)}</span>
          <div class="muted" style="font-size:11.5px; margin-top:2px">${esc(sr.reason)}</div>
        </div>
      </div>
    `
    )
    .join("");

  const roadmapPanelHtml = rm
    ? `
      <div class="panel" style="margin-bottom:14px">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Lv.10 → Lv.100 (91pt) 단계별 로드맵 & 잔여 포인트 서브 추천</h2>
            <div class="muted" style="font-size:12px">${esc(rm.level_100_summary)}</div>
          </div>
          <span class="badge badge-essential mono">투자 ${rm.invested_points} / 91pt · 서브 여유 ${rm.surplus_points_at_100}pt</span>
        </div>
        ${
          rm.active_stage
            ? (() => {
                const remPts = Number(mp?.remaining_points ?? rm.remaining_points ?? 0);
                const canSpendNow = remPts > 0;
                const borderCol = canSpendNow ? "var(--green)" : "var(--accent)";
                const bgCol = canSpendNow ? "rgba(83,242,145,0.08)" : "rgba(56,189,248,0.08)";
                const headTxt = canSpendNow
                  ? `▶ 지금 투자 가능 (잔여 ${remPts}pt · Stage ${rm.active_stage.stage_num}):`
                  : `▶ 포인트 획득 후 다음 목표 (현재 0pt · Stage ${rm.active_stage.stage_num}):`;
                return `<div style="padding:8px 10px; border:1px solid ${borderCol}; border-radius:8px; background:${bgCol}; margin-bottom:10px; font-size:12.5px">
                <strong style="color:${borderCol}">${headTxt}</strong>
                [${esc(rm.active_stage.branch_ko)}] <strong>${esc(rm.active_stage.skill_name_ko)}</strong>
                <span class="mono">${rm.active_stage.current_rank}→${rm.active_stage.target_rank}</span>
                (완료 시 ${esc(rm.active_stage.branch_ko)} ${rm.active_stage.branch_cum_points}pt · 목표 Lv.${rm.active_stage.target_level})
              </div>`;
              })()
            : ""
        }
        <details>
          <summary class="muted" style="cursor:pointer; user-select:none; font-size:12.5px; padding:4px 0">전체 로드맵 단계 펼쳐 보기 (${(rm.stages || []).length}단계${surplusCardsHtml ? ` · 만렙 서브 추천 포함` : ""})</summary>
          <div style="display:flex; flex-direction:column; gap:6px; max-height:360px; overflow:auto; padding-right:4px; margin-top:8px">
            ${roadmapStagesHtml || `<div class="muted">로드맵 단계가 없습니다.</div>`}
          </div>
          ${
            surplusCardsHtml
              ? `<div style="margin-top:12px; padding-top:10px; border-top:1px solid rgba(255,255,255,0.08)">
                  <div class="row-between" style="margin-bottom:6px">
                    <strong style="font-size:13px; color:#7DD3FC">만렙(Lv.100) 잔여 포인트 서브 추천 (${rm.surplus_points_at_100}pt 활용)</strong>
                    <span class="muted" style="font-size:11px">비전투 유틸리티 · 현재 직업 시너지 자동 반영</span>
                  </div>
                  ${surplusCardsHtml}
                </div>`
              : ""
          }
        </details>
      </div>
    `
    : "";

  const pm = g.profession_materials || { professions: [] };
  const renderMatChips = (mats) =>
    (mats || [])
      .slice(0, 12)
      .map((m) => {
        const owned = m.owned_total != null ? ` (${m.owned_total})` : "";
        const req = m.required_qty != null ? ` ×${m.required_qty}` : "";
        return `<span class="badge badge-neutral" data-no-i18n="1" style="font-size:11px; color:${m.owned_total > 0 ? "#53F291" : "var(--text-1)"}">${esc(m.name || m.name_ko)}${esc(req)}${esc(owned)}</span>`;
      })
      .join(" ");

  const profMatCardsHtml = (pm.professions || []).length
    ? (pm.professions || [])
        .map((pc) => {
          const pcName = pc.name || pc.name_ko;
          const pcRank = pc.rank || pc.rank_ko;
          const pcNextRank = pc.next_rank || pc.next_rank_ko;
          const curRecHtml = (pc.current_recipes || [])
            .map((r) => {
              const ingTxt = (r.ingredients || [])
                .map((i) => `${i.name || i.name_ko} ${i.owned_total ?? "?"}/${i.required_qty ?? "?"}`)
                .join(", ");
              return `<div style="font-size:12px; padding:3px 0" data-no-i18n="1">• <strong>${esc(r.name || r.name_ko)}</strong> <span class="muted">← ${esc(ingTxt || "—")}</span></div>`;
            })
            .join("");
          const nextRecHtml = (pc.next_recipes || [])
            .map((r) => {
              const ingTxt = (r.ingredients || [])
                .map((i) => `${i.name || i.name_ko} ${i.owned_total ?? "?"}/${i.required_qty ?? "?"}`)
                .join(", ");
              return `<div style="font-size:12px; padding:3px 0; color:#7DD3FC" data-no-i18n="1">• <strong>${esc(r.name || r.name_ko)}</strong> (Lv.${r.min_skill_level}) <span class="muted">← ${esc(ingTxt || "—")}</span></div>`;
            })
            .join("");
          return `
            <div class="panel" style="padding:12px; border-color:rgba(45,212,191,0.32)">
              <div class="row-between" style="margin-bottom:6px">
                <strong style="color:#2DD4BF" data-no-i18n="1">${esc(pcName)} · ${esc(pcRank)} (Lv.${pc.level})</strong>
                ${
                  pc.next_min_level
                    ? `<span class="badge badge-valuable mono" data-no-i18n="1">${esc(pcNextRank)} Lv.${pc.next_min_level} (-${pc.levels_to_next_tier}Lv)</span>`
                    : `<span class="badge badge-essential">최고 등급</span>`
                }
              </div>
              <div class="muted" style="font-size:11.5px; margin-bottom:8px" data-no-i18n="1">${esc(pc.summary || "")}</div>
              <div style="margin-bottom:8px">
                <div style="font-size:11.5px; font-weight:700; color:#2DD4BF; margin-bottom:4px" data-no-i18n="1">${esc(pcRank)}${pc.current_tier_note ? ` · ${esc(pc.current_tier_note)}` : ""}</div>
                ${curRecHtml}
                <div class="chip-row" style="gap:4px; flex-wrap:wrap; margin-top:4px">${renderMatChips(pc.current_materials)}</div>
              </div>
              ${
                pcNextRank
                  ? `<div style="padding-top:8px; border-top:1px solid rgba(255,255,255,0.07)">
                      <div style="font-size:11.5px; font-weight:700; color:#67E8F9; margin-bottom:4px" data-no-i18n="1">${esc(pcNextRank)} Lv.${pc.next_min_level}</div>
                      ${nextRecHtml}
                      <div class="chip-row" style="gap:4px; flex-wrap:wrap; margin-top:4px">${renderMatChips(pc.next_materials)}</div>
                    </div>`
                  : ""
              }
            </div>
          `;
        })
        .join("")
    : `<div class="muted" style="font-size:12px">직업을 1개 이상 선택하거나 샤토 제작/정제 창에서 <kbd>[</kbd> 키를 누르면 현재·다음 등급 재료가 자동으로 표시됩니다.</div>`;

  const cosmetics = g.cosmetics || [];
  const cosFilter = state.cosmeticFilter || "active";
  const filteredCos = cosmetics.filter((c) => {
    if (cosFilter === "active") return c.status === "discovered" || c.status === "locked_level";
    if (cosFilter === "discovered") return c.status === "discovered";
    if (cosFilter === "locked_level") return c.status === "locked_level";
    return true;
  });
  const cosStatusBadge = (c) => {
    if (c.status === "discovered") return `<span class="badge" style="background:rgba(192,132,252,0.2); color:#C084FC; border:1px solid rgba(192,132,252,0.45)">도안 발견</span>`;
    if (c.status === "locked_level") {
      const lv = c.unlock_level ? `Lv.${c.unlock_level}` : "레벨업";
      const rem = c.levels_remaining != null && c.levels_remaining > 0 ? ` (-${c.levels_remaining}Lv)` : "";
      return `<span class="badge badge-valuable mono">성장 외형 ${esc(lv)}${esc(rem)}</span>`;
    }
    if (c.status === "crafted") return `<span class="badge badge-essential">제작 완료</span>`;
    if (c.status === "locked_drop") return `<span class="badge badge-neutral">원정/상점 발견</span>`;
    return `<span class="badge badge-neutral">${esc(c.status)}</span>`;
  };
  const cosmeticsHtml = filteredCos.length
    ? filteredCos
        .map((c) => {
          const ingsHtml = (c.ingredients || []).length
            ? (c.ingredients || [])
                .map((ing) => {
                  const ok = ing.shortage === 0;
                  const qtyTxt = `${ing.owned_total ?? "?"}/${ing.required_qty ?? "?"}`;
                  return `<span class="badge ${ok ? "badge-essential" : "badge-neutral"}" data-no-i18n="1" style="font-size:11px; ${!ok ? "color:#E9D5FF; border-color:rgba(192,132,252,0.4)" : ""}">${esc(ing.name || ing.name_ko)} ${esc(qtyTxt)}</span>`;
                })
                .join(" ")
            : `<span class="muted" style="font-size:11.5px">${c.status === "discovered" ? "인게임 외형 화면에서 이 스킨 선택 후 [ 키로 재료 자동 스캔" : esc(c.source_note || "해제 후 재료 확인")}</span>`;
          const toggleNext = c.status === "crafted" ? "discovered" : "crafted";
          const toggleLabel = c.status === "crafted" ? "다시 추적" : "제작 완료";
          return `
            <div class="key-row" style="padding:8px 0; align-items:flex-start; gap:8px">
              <div style="flex:1">
                <div class="chip-row" style="gap:6px; flex-wrap:wrap; margin-bottom:4px">
                  <strong data-no-i18n="1">${esc(c.name || c.name_ko)}</strong>
                  ${cosStatusBadge(c)}
                  ${c.can_craft_now ? `<span class="badge badge-essential">지금 제작 가능!</span>` : ""}
                </div>
                <div class="chip-row" style="gap:4px; flex-wrap:wrap">${ingsHtml}</div>
              </div>
              <button type="button" class="btn btn-ghost btn-sm" data-cos-toggle="${esc(c.schema_id)}" data-cos-next="${toggleNext}">${toggleLabel}</button>
            </div>
          `;
        })
        .join("")
    : `<div class="muted" style="padding:8px 0; font-size:12px">표시할 외형(스킨)이 없습니다. 인게임 외형(의상/가방/무기) 화면에서 <kbd>[</kbd> 키를 누르면 자동 등록됩니다.</div>`;

  const mf = state.metaforgeConsensus;
  const mfRep = mf?.has_snapshot ? mf.report : null;
  const mfQs = mfRep?.quality_summary || null;
  const activeCharKey = mf?.active_character_key || g.profile?.character_key || "gabriel";
  const mfChar = mfRep?.by_living?.[activeCharKey] || null;

  let metaforgePanelHtml = "";
  if (mfRep && mfQs) {
    const coreChips = (mfRep.universal_noncombat_core || [])
      .slice(0, 10)
      .map((n) => {
        const bCls =
          n.confidence_grade === "CORE"
            ? "badge-essential"
            : n.confidence_grade === "HIGH"
              ? "badge-valuable"
              : "badge-neutral";
        return `
          <div style="display:flex; flex-direction:column; gap:2px; padding:8px; border:1px solid var(--border); border-radius:8px; background:rgba(255,255,255,0.02)">
            <div class="row-between" style="gap:6px">
              <strong style="font-size:12.5px">${esc(n.display_name)}</strong>
              <span class="badge ${bCls} mono">${esc(n.confidence_grade)} · ${n.adoption_pct}%</span>
            </div>
            <div class="muted" style="font-size:11px">
              ${esc(n.tree_ko)} T${n.tier} · Wilson95 <strong style="color:var(--text-0)">${n.wilson_low_95_pct}%</strong> · ${esc(n.invest_style)}
            </div>
          </div>
        `;
      })
      .join("");

    const charTopHtml = mfChar?.top_noncombat_skills?.length
      ? mfChar.top_noncombat_skills
          .slice(0, 6)
          .map(
            (s) =>
              `<span class="badge badge-neutral" style="font-size:11px">${esc(s.display_name)} <strong>${s.adoption_pct}%</strong> (${esc(s.invest_style)})</span>`
          )
          .join(" ")
      : `<span class="muted" style="font-size:11.5px">이 캐릭터 유효 표본 부족</span>`;

    const charLiftHtml = mfChar?.distinctive_skills?.length
      ? mfChar.distinctive_skills
          .slice(0, 4)
          .map(
            (s) =>
              `<span class="badge badge-valuable" style="font-size:11px">${esc(s.display_name)} Lift ${s.lift_vs_global}×</span>`
          )
          .join(" ")
      : `<span class="muted" style="font-size:11.5px">전역 공통 코어와 유사</span>`;

    const synHtml = (mfRep.synergy_pairs || [])
      .slice(0, 5)
      .map(
        (p) =>
          `<div class="row-between" style="font-size:11.5px; padding:3px 0; border-bottom:1px solid rgba(255,255,255,0.05)">
            <span><strong>${esc(p.skill_a_name)}</strong> + <strong>${esc(p.skill_b_name)}</strong></span>
            <span class="mono muted">동시 ${p.support_pct}% · Lift <strong style="color:#53F291">${p.lift}×</strong></span>
          </div>`
      )
      .join("");

    const lu = mfRep.loadout_utility_consensus || {};
    const supplyRows = Object.entries(lu.by_category || {})
      .slice(0, 4)
      .map(([tab, items]) => {
        const names = (items || [])
          .slice(0, 3)
          .map((it) => `${esc(it.name_en)}(${it.adoption_pct}%)`)
          .join(" · ");
        return `<div style="font-size:11.5px"><strong style="color:#38BDF8">${esc(tab)}</strong>: ${names}</div>`;
      })
      .join("");

    const mfQi = mfRep.quest_intel || {};
    const mfMi = mfRep.map_intel || {};
    const extraIntelTag =
      mfQi.total_quests || mfMi.maps_count
        ? ` · 퀘스트 <strong>${mfQi.total_quests || 0}종</strong> (드롭률 ${mfQi.container_drop_sources || 0}종) · 지도 <strong>${mfMi.maps_count || 0}종</strong> (${(mfMi.noncombat_pins_total || 0).toLocaleString()} 비전투 핀)`
        : "";
    metaforgePanelHtml = `
      <div class="panel" style="margin-bottom:14px; border-color:rgba(56,189,248,0.32)">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">MetaForge 커뮤니티 고신뢰 합의 분석 & 로컬 DB 최신화</h2>
            <div class="muted" style="font-size:11.5px">
              유효 빌드 <strong>${mfQs.valid_builds_used}건</strong> / 원본 ${mfQs.raw_build_candidates}건 (불량·중복 제외 · n_eff=${mfQs.effective_sample_size}) ·
              비전투 평균 <strong>${mfQs.avg_noncombat_points}pt</strong> (기교 ${mfQs.avg_tree_points?.cunning ?? 0} · 신체 ${mfQs.avg_tree_points?.physiology ?? 0} · 생존 ${mfQs.avg_tree_points?.survival ?? 0})${extraIntelTag} ·
              패치 기준 ${esc(mfRep.source_release_date || "-")}
            </div>
          </div>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-primary btn-sm" id="btn-mf-sync">저부하 갱신 & DB 최신화</button>
          </div>
        </div>
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:8px; margin-top:8px">
          ${coreChips}
        </div>
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(280px, 1fr)); gap:10px; margin-top:10px; padding-top:10px; border-top:1px solid rgba(255,255,255,0.07)">
          <div>
            <div style="font-size:12px; font-weight:700; margin-bottom:4px">${esc(mfChar?.label_ko || activeCharKey)} 공통 & 특화 (유효 ${mfChar?.valid_builds ?? 0}건)</div>
            <div class="chip-row" style="gap:4px; flex-wrap:wrap; margin-bottom:6px">${charTopHtml}</div>
            <div class="chip-row" style="gap:4px; flex-wrap:wrap">${charLiftHtml}</div>
          </div>
          <div>
            <div style="font-size:12px; font-weight:700; margin-bottom:4px">비전투 동시 채택 시너지 & 출격 보급품 공통점</div>
            ${synHtml || `<div class="muted" style="font-size:11.5px">시너지 표본 집계 중</div>`}
            ${supplyRows ? `<div style="margin-top:6px; display:flex; flex-direction:column; gap:2px">${supplyRows}</div>` : ""}
          </div>
        </div>
        <div class="muted" style="font-size:11px; margin-top:8px; display:flex; justify-content:space-between; flex-wrap:wrap; gap:6px">
          <span>※ AGENTS.md 2항 준수: 전투 계열(Arms/Martial) 및 무기 피해량 계산은 추천에서 제외됩니다.</span>
          <a href="${esc(mfRep.attribution?.url || "https://metaforge.app/hunger")}" target="_blank" rel="noopener noreferrer" style="color:var(--accent)">Data source: MetaForge (metaforge.app/hunger)</a>
        </div>
      </div>
    `;
  } else {
    metaforgePanelHtml = `
      <div class="panel" style="margin-bottom:14px">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">MetaForge 커뮤니티 고신뢰 합의 분석 (로컬 캐시)</h2>
            <div class="muted" style="font-size:12px">MetaForge 공개 HUNGER 빌드·로드아웃·DB를 3.5초+ 저부하 간격(24시간 캐시)으로 수집해 비전투 공통 코어(Wilson 95% 신뢰 하한)를 분석합니다.</div>
          </div>
          <button type="button" class="btn btn-primary btn-sm" id="btn-mf-sync">저부하 수집 & 합의 분석</button>
        </div>
        <div class="muted" style="font-size:11px">Data source: <a href="https://metaforge.app/hunger" target="_blank" rel="noopener noreferrer" style="color:var(--accent)">MetaForge (metaforge.app/hunger)</a> · 독립 실행: <code>RUN_METAFORGE_ANALYZER.bat</code></div>
      </div>
    `;
  }

  root.innerHTML = `
    <div class="growth-top-grid" style="display:grid; grid-template-columns:repeat(auto-fit, minmax(340px, 1fr)); gap:12px; margin-bottom:14px">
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
          <label class="muted" style="font-size:12px">프레스티지 <input id="xp-prest-in" class="text-input mono" type="number" min="0" max="99" value="${prestigeInfo.count ?? xp.prestige_level ?? 0}" style="width:60px; margin-left:4px" /></label>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-save-xp">저장</button>
          <span class="muted" style="font-size:11px; margin-left:auto">인게임 <kbd>[</kbd> 키로 능력·숙련·경험치·직업 통합 동기화</span>
        </div>
        ${prestigeTier7Html}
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

    ${branchAllocBarHtml}

    <div class="panel" style="margin-bottom:14px">
      <div class="panel-header" style="margin-bottom:8px">
        <div>
          <h2 class="panel-title">내 숙련 계획 (기본 빈 상태 · 직접 설계 또는 참고 프리셋 선택)</h2>
          <div class="muted" style="font-size:12px">계획을 저장하거나 선택하면 인게임 <kbd>[</kbd> 숙련(해골·세부) 오버레이에 내 목표 순서가 표시됩니다.</div>
        </div>
      </div>
      <div>${buildCards}</div>
    </div>
    ${legacyBuildCards}
    ${hasActivePlan ? survivalMetaWeaponPanelHtml : ""}
    ${hasActivePlan ? mustPickBannerHtml : ""}

    <div class="panel" style="margin-bottom:14px">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">숙련(해골) 카테고리 순위 & 하위 스킬 투자 순서</h2>
          <div class="muted" style="font-size:12px">${esc(mp?.point_status_label || "")} · ${esc(mp?.profession_synergy_note || "")}${mp?.off_build_note ? ` · ${esc(mp.off_build_note)}` : ""}</div>
        </div>
        <span class="badge badge-valuable">인게임 <kbd>[</kbd> 키로 해골·세부 화면 위에 바로 표시</span>
      </div>
      ${
        mp?.budget_summary_note || mp?.spend_plan_note
          ? `<div style="padding:8px 10px; border:1px solid rgba(45,212,191,0.35); border-radius:8px; background:rgba(45,212,191,0.08); margin-bottom:8px; font-size:12px">
              ${mp.budget_summary_note ? `<div class="mono" style="color:var(--text-0); font-weight:700">${esc(mp.budget_summary_note)}</div>` : ""}
              ${mp.spend_plan_note ? `<div style="color:#53F291; margin-top:3px">▸ ${esc(mp.spend_plan_note)}</div>` : ""}
            </div>`
          : ""
      }
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(250px, 1fr)); gap:10px; margin-top:8px">
        ${branchRankCards}
      </div>
      <div class="muted" style="font-size:11.5px; margin-top:8px">※ 정적 스킬 트리 육성 로드맵입니다(실시간 교전 보조·피해량 계산 미포함). 이미 다른 스킬을 찍었더라도 남은 스킬과 티어 누적 포인트를 기준으로 최적 순서를 자동 재계산합니다.</div>
    </div>

    ${roadmapPanelHtml}

    ${metaforgePanelHtml}

    <div class="panel" style="margin-bottom:14px">
      <div class="panel-header">
        <h2 class="panel-title">내 직업 (2슬롯 · 채집 + 제작) & 재료 연동</h2>
        <span class="muted" style="font-size:12px">인게임 직업 탭 <kbd>[</kbd> 키 한 번이면 자동 저장·반영됩니다 (아래 버튼은 수동 수정용)</span>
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

    <div class="panel" style="margin-bottom:14px">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">내 직업 활용 재료 & 다음 등급(Lv.75+) 예정 로드맵</h2>
          <div class="muted" style="font-size:12px">샤토 제작/정제 화면에서 <kbd>[</kbd> 키를 누르면 기술 레벨과 새 레시피 재료가 자동 저장되고 호버·창고 오버레이에 표시됩니다.</div>
        </div>
      </div>
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(320px, 1fr)); gap:10px; margin-top:8px">
        ${profMatCardsHtml}
      </div>
    </div>

    <div class="panel" style="margin-bottom:14px">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">외형(스킨) 재료 추적기 · 도안 발견 & 레벨업 예정</h2>
          <div class="muted" style="font-size:12px">인게임 외형 화면에서 도안 발견 스킨을 선택하고 <kbd>[</kbd> 키를 누르면 필요한 재료가 자동 등록되며, 창고/루팅 시 <span style="color:#C084FC; font-weight:700">보라색(스)</span>으로 표시됩니다.</div>
        </div>
        <div class="chip-row" style="gap:4px">
          <button type="button" class="btn ${cosFilter === "active" ? "btn-primary" : "btn-ghost"} btn-sm" data-cos-filter="active">진행·예정</button>
          <button type="button" class="btn ${cosFilter === "discovered" ? "btn-primary" : "btn-ghost"} btn-sm" data-cos-filter="discovered">도안 발견</button>
          <button type="button" class="btn ${cosFilter === "locked_level" ? "btn-primary" : "btn-ghost"} btn-sm" data-cos-filter="locked_level">레벨업 예정</button>
          <button type="button" class="btn ${cosFilter === "all" ? "btn-primary" : "btn-ghost"} btn-sm" data-cos-filter="all">전체</button>
        </div>
      </div>
      <div style="max-height:320px; overflow:auto; padding-right:4px">${cosmeticsHtml}</div>
    </div>

    <div class="panel">
      <details>
        <summary class="panel-header" style="cursor:pointer; list-style:none; margin-bottom:0">
          <h2 class="panel-title">활성 빌드 세부 단계 수동 조절 (${(g.steps || []).length}단계) · ${esc(g.profile?.display_tag || "")}</h2>
          <span class="badge badge-valuable">잔여 포인트 ${g.profile?.mastery_points ?? 0} · 펼쳐 보기</span>
        </summary>
        <div style="margin-top:10px">
          ${stepRows || `<div class="empty-state">등록된 빌드 단계가 없습니다.</div>`}
        </div>
      </details>
    </div>
  `;

  attachGridSplitResizer(root.querySelector(".growth-top-grid"), {
    key: "growth_top_split",
    defaultPct: 50,
    minPct: 30,
    maxPct: 70,
    breakpointPx: 980,
  });

  root.querySelector("#btn-go-mastery-planner")?.addEventListener("click", () => {
    if (state.masteryPlanner) state.masteryPlanner.editMode = "plan";
    if (switchView) switchView("planner");
  });

  root.querySelector("#btn-go-live-skill-tiles")?.addEventListener("click", () => {
    if (!state.masteryPlanner) state.masteryPlanner = { profileId: g?.profile?.profile_id ?? null, open: true, branch: "cunning", seq: [] };
    state.masteryPlanner.editMode = "live";
    if (switchView) switchView("planner");
  });

  root.querySelector("#btn-save-branch-alloc")?.addEventListener("click", async () => {
    try {
      const branches = {};
      root.querySelectorAll("[data-branch-alloc-input]").forEach((inp) => {
        const raw = inp.value.trim();
        if (raw !== "") branches[inp.dataset.branchAllocInput] = Number(raw);
      });
      const res = await api.saveBranchAllocated({ branches });
      state.growth = res.growth;
      toast("5계열 할당 포인트를 저장했습니다.");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelectorAll("[data-live-skill-chip]").forEach((chip) => {
    const sid = chip.dataset.liveSkillChip;
    const curR = Number(chip.dataset.curRank || 0);
    const maxR = Number(chip.dataset.maxRank || 5);
    chip.addEventListener("click", async () => {
      if (!sid || curR >= maxR) return;
      try {
        state.growth = await api.setSkillRank(sid, Math.min(maxR, curR + 1));
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
    chip.addEventListener("contextmenu", async (e) => {
      e.preventDefault();
      if (!sid || curR <= 0) return;
      try {
        state.growth = await api.setSkillRank(sid, Math.max(0, curR - 1));
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  const parseStrictInt = (rawVal, min, max, fieldLabel) => {
    const s = String(rawVal ?? "").trim();
    if (!s || !/^\d+$/.test(s)) {
      return { ok: false, error: `${fieldLabel} 값을 ${min}~${max} 사이의 정수로 입력하세요.` };
    }
    const num = Number(s);
    if (!Number.isInteger(num) || num < min || num > max) {
      return { ok: false, error: `${fieldLabel} 값은 ${min}~${max} 사이여야 합니다 (입력값: ${s}).` };
    }
    return { ok: true, value: num };
  };

  root.querySelector("#btn-save-prestige-t7")?.addEventListener("click", async () => {
    try {
      const kept_skills = [];
      root.querySelectorAll("[data-prestige-t7]:checked").forEach((chk) => {
        kept_skills.push(chk.dataset.prestigeT7);
      });
      const vp = parseStrictInt(document.getElementById("xp-prest-in")?.value, 0, 99, "프레스티지 단계");
      if (!vp.ok) {
        toast(vp.error, "err");
        return;
      }
      const count = Math.min(99, Math.max(vp.value, kept_skills.length));
      const res = await api.savePrestige({ count, kept_skills });
      state.growth = res.growth;
      await loadCoreState();
      toast(`프레스티지 P${count} · 7티어 영구 계승 ${kept_skills.length}종 저장 완료`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelector("#btn-clear-active-build")?.addEventListener("click", async () => {
    try {
      state.growth = await api.setActiveBuild("");
      toast("활성 숙련 계획을 비웠습니다 (기본 추천 미적용).");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelector("#btn-mf-sync")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const prevTxt = btn.textContent;
    btn.disabled = true;
    btn.textContent = "저부하 수집 · DB 최신화 중...";
    try {
      const res = await api.metaforgeSync({ force: false, interval_sec: 3.5, sync_app_db: true });
      state.metaforgeConsensus = res;
      await loadCoreState();
      toast(res.message || "MetaForge 수집·합의 분석 및 로컬 DB 최신화를 완료했습니다.");
      renderView();
    } catch (err) {
      toast(err.message, "err");
      btn.disabled = false;
      btn.textContent = prevTxt;
    }
  });

  root.querySelector("#btn-save-xp")?.addEventListener("click", async () => {
    try {
      const vl = parseStrictInt(document.getElementById("xp-lvl-in")?.value, 1, 100, "캐릭터 레벨");
      if (!vl.ok) {
        toast(vl.error, "err");
        return;
      }
      const vp = parseStrictInt(document.getElementById("xp-prest-in")?.value, 0, 99, "프레스티지 단계");
      if (!vp.ok) {
        toast(vp.error, "err");
        return;
      }
      const level = vl.value;
      const prestige_level = vp.value;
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
      const parseStrictProfLevel = (rawVal, slotLabel) => {
        const res = parseStrictInt(rawVal, 1, 300, `${slotLabel} 기술 레벨`);
        return res.ok ? { ok: true, level: res.value } : res;
      };

      const n1 = (document.getElementById("prof-slot1-name")?.value || "").trim();
      const rawL1 = document.getElementById("prof-slot1-lvl")?.value;
      const n2 = (document.getElementById("prof-slot2-name")?.value || "").trim();
      const rawL2 = document.getElementById("prof-slot2-lvl")?.value;
      if (n1 && n2 && n1 === n2) {
        toast("동일한 직업을 주 직업과 보조 직업에 중복 지정할 수 없습니다. 서로 다른 직업을 선택하세요.", "err");
        return;
      }
      const professions = [];
      if (n1) {
        const v1 = parseStrictProfLevel(rawL1, "직업 1");
        if (!v1.ok) {
          toast(v1.error, "err");
          return;
        }
        professions.push({ name: n1, level: v1.level });
      }
      if (n2) {
        const v2 = parseStrictProfLevel(rawL2, "직업 2");
        if (!v2.ok) {
          toast(v2.error, "err");
          return;
        }
        professions.push({ name: n2, level: v2.level });
      }
      const payload = professions.length
        ? { professions, replace_slots: true }
        : { professions: [], replace_slots: true, clear_all: true };
      const res = await api.saveProfession(payload);
      state.growth = res.growth;
      toast(
        professions.length
          ? `직업 ${professions.length}개 저장 완료 · 재료 추천과 숙련 시너지에 즉시 반영됩니다.`
          : "장착 직업을 모두 해제했습니다."
      );
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelectorAll("[data-weapon-pref]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        state.growth = await api.setWeaponPreference(btn.dataset.weaponPref);
        toast("선호 무기에 맞춰 숙련 투자 순서와 인게임 [ 오버레이를 갱신했습니다.");
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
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

  root.querySelectorAll("[data-cos-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.cosmeticFilter = btn.dataset.cosFilter;
      renderView();
    });
  });

  root.querySelectorAll("[data-cos-toggle]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        const res = await api.saveCosmetic({
          schema_id: btn.dataset.cosToggle,
          status: btn.dataset.cosNext,
        });
        state.growth.cosmetics = res.cosmetics;
        toast(btn.dataset.cosNext === "crafted" ? "외형(스킨)을 제작 완료로 표시했습니다." : "외형(스킨) 재료 추적을 다시 켰습니다.");
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
}
