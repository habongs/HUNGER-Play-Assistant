/* ==================== TAB 4: 캐릭터 & 성장 ==================== */

export function renderGrowthView(root, ctx) {
  const { state, api, esc, toast, loadCoreState, renderView } = ctx;
  const g = state.growth;
  if (!g) return;

  const buildCards = (g.builds || [])
    .map(
      (b) => `
      <button type="button" class="map-select-card ${b.is_active ? "active" : ""}" data-build-id="${esc(b.build_id)}">
        <div class="row-between">
          <strong style="color:${esc(b.color_hex)}">${esc(b.name)}</strong>
          ${b.is_active ? `<span class="badge badge-essential">선택 중</span>` : ""}
        </div>
        <div class="muted" style="font-size:12px">${esc(b.description || "")}</div>
      </button>
    `
    )
    .join("");

  const stepRows = (g.steps || [])
    .map(
      (st) => `
      <div class="chain-step-row ${st.priority_rank === 1 ? "is-active" : st.completed ? "is-done" : ""}">
        <div style="flex:1">
          <div class="chip-row" style="gap:6px">
            <span class="badge badge-neutral mono">#${st.step_order}</span>
            <strong>${esc(st.name_ko)}</strong>
            <span class="muted" style="font-size:12px">(${esc(st.branch_label)} · T${st.tier})</span>
            <span class="badge ${st.completed ? "badge-essential" : st.prereq_met ? "badge-valuable" : "badge-neutral"}">${esc(st.action_label)}</span>
          </div>
          <div class="muted" style="font-size:12px; margin-top:3px">${esc(st.reason)}</div>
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
          (sk) => `
          <div class="row-between" style="padding:4px 0; border-bottom:1px solid rgba(255,255,255,0.05); font-size:12.5px">
            <div>
              <span class="mono" style="color:${sk.completed ? "var(--text-2)" : mp.color_hex}; font-weight:700">${sk.completed ? "✔" : `${sk.sub_rank}.`}</span>
              <span style="margin-left:5px; ${sk.completed ? "text-decoration:line-through; color:var(--text-2)" : "font-weight:600"}">${esc(sk.name_ko)}</span>
              <span class="muted mono" style="margin-left:4px">${sk.current_rank}→${sk.target_rank}</span>
            </div>
            <span class="badge ${sk.status_label === "즉시 투자" ? "badge-essential" : sk.status_label === "다음 포인트" ? "badge-valuable" : "badge-neutral"}" style="font-size:10.5px">${esc(sk.status_label)}</span>
          </div>
        `
        )
        .join("");
      return `
        <div class="panel" style="padding:12px; border-color:${br.rank === 1 ? mp.color_hex : "var(--border-0)"}">
          <div class="row-between" style="margin-bottom:8px">
            <strong style="font-size:14px; color:${br.rank === 1 ? mp.color_hex : "var(--text-0)"}">${sym} ${esc(br.name_ko)} (${esc(br.name_en)})</strong>
            <span class="muted mono" style="font-size:11.5px">투자 ${br.invested_points}pt</span>
          </div>
          ${subRows || `<div class="muted">스킬 없음</div>`}
        </div>
      `;
    })
    .join("");

  const PROF_KO = {
    scavenger: "수집가 (채집 · 금속/직물)",
    naturalist: "박물학자 (채집 · 식물/약초)",
    conservator: "보존가 (채집 · 부품/기술)",
    outfitter: "복식 제작자 (제작 · 가방/방어구)",
    physician: "의사 (제작 · 의약품/앰풀)",
    cook: "요리사 (제작 · 음식/버프)",
    artificer: "장인 (제작 · 도구/장갑판)",
    metallurgist: "야금술사 (제작 · 금속 가공)",
    gunsmith: "총기 장인 (제작 · 탄약/총기)",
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
            ? `<div style="padding:8px 10px; border:1px solid var(--green); border-radius:8px; background:rgba(83,242,145,0.08); margin-bottom:10px; font-size:12.5px">
                <strong style="color:var(--green)">▶ 지금 투자할 단계 (Stage ${rm.active_stage.stage_num}):</strong>
                [${esc(rm.active_stage.branch_ko)}] <strong>${esc(rm.active_stage.skill_name_ko)}</strong>
                <span class="mono">${rm.active_stage.current_rank}→${rm.active_stage.target_rank}</span>
                (완료 시 ${esc(rm.active_stage.branch_ko)} ${rm.active_stage.branch_cum_points}pt · 목표 Lv.${rm.active_stage.target_level})
              </div>`
            : ""
        }
        <div style="display:flex; flex-direction:column; gap:6px; max-height:360px; overflow:auto; padding-right:4px">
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
      </div>
    `
    : "";

  root.innerHTML = `
    <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(340px, 1fr)); gap:12px; margin-bottom:14px">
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
          <label class="muted" style="font-size:12px">프레스티지 <input id="xp-prest-in" class="text-input mono" type="number" min="0" max="99" value="${xp.prestige_level ?? 0}" style="width:60px; margin-left:4px" /></label>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-save-xp">저장</button>
          <span class="muted" style="font-size:11px; margin-left:auto">인게임 <kbd>[</kbd> 키로 능력·숙련·경험치·직업 통합 동기화</span>
        </div>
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

    <div class="map-selector-row">${buildCards}</div>

    <div class="panel" style="margin-bottom:14px">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">숙련(해골) 카테고리 순위 & 하위 스킬 투자 순서</h2>
          <div class="muted" style="font-size:12px">${esc(mp?.point_status_label || "")} · ${esc(mp?.profession_synergy_note || "")}${mp?.off_build_note ? ` · ${esc(mp.off_build_note)}` : ""}</div>
        </div>
        <span class="badge badge-valuable">인게임 <kbd>[</kbd> 키로 해골·세부 화면 위에 바로 표시</span>
      </div>
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(250px, 1fr)); gap:10px; margin-top:8px">
        ${branchRankCards}
      </div>
      <div class="muted" style="font-size:11.5px; margin-top:8px">※ 근접 전투·총기술 계열은 비전투 원칙에 따라 추천 순위에서 제외됩니다. 이미 잘못 찍은 스킬이 있어도 남은 스킬 기준으로 자동 재계산합니다.</div>
    </div>

    ${roadmapPanelHtml}

    <div class="panel" style="margin-bottom:14px">
      <div class="panel-header">
        <h2 class="panel-title">내 직업 (2슬롯 · 채집 + 제작) & 재료 연동</h2>
        <span class="muted" style="font-size:12px">인게임 직업 탭 <kbd>[</kbd> 자동 스캔 · 설정에서 제작 재료 자동 보호 가능</span>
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

    <div class="panel">
      <div class="panel-header">
        <h2 class="panel-title">활성 빌드 세부 단계 · ${esc(g.profile?.display_tag || "")}</h2>
        <span class="badge badge-valuable">잔여 포인트 ${g.profile?.mastery_points ?? 0}</span>
      </div>
      ${stepRows || `<div class="empty-state">등록된 빌드 단계가 없습니다.</div>`}
    </div>
  `;

  root.querySelector("#btn-save-xp")?.addEventListener("click", async () => {
    try {
      const level = Number(document.getElementById("xp-lvl-in").value || 1);
      const prestige_level = Number(document.getElementById("xp-prest-in").value || 0);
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
      const n1 = document.getElementById("prof-slot1-name").value;
      const l1 = Number(document.getElementById("prof-slot1-lvl").value || 1);
      const n2 = document.getElementById("prof-slot2-name").value;
      const l2 = Number(document.getElementById("prof-slot2-lvl").value || 1);
      const professions = [];
      if (n1) professions.push({ name: n1, level: l1 });
      if (n2 && n2 !== n1) professions.push({ name: n2, level: l2 });
      const res = await api.saveProfession({ professions });
      state.growth = res.growth;
      toast(`직업 ${professions.length}개 저장 완료 · 재료 추천과 숙련 시너지에 즉시 반영됩니다.`);
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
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
}
