/* ==================== TAB 2: 창고 & 루팅 (Unified Stash + Cleanup + Sync + Equipment) ==================== */

let searchTimer = null;

export function renderStashView(root, ctx) {
  const {
    state,
    api,
    esc,
    toast,
    badgeClass,
    EQUIPMENT_CATS,
    loadCoreState,
    loadCurrentViewData,
    renderView,
    openItemDrawer,
    adjustStock,
    openAICopilot,
  } = ctx;

  const cl = state.stashCleanup;
  const sp = state.stashSyncPreview;

  let filtered = state.items;
  if (state.itemMacro === "FUTURE") {
    filtered = filtered.filter((it) => it.decision.future_quests?.length > 0 && !it.decision.has_active_quest);
  } else if (state.itemMacro === "VALUABLE") {
    filtered = filtered.filter((it) => it.decision.kind === "valuable");
  } else if (state.itemMacro === "EQUIP") {
    filtered = filtered.filter((it) => EQUIPMENT_CATS.has(it.category));
  }

  const macroChips = [
    ["ALL", "전체"],
    ["NEEDED", "Q! 퀘스트 필수"],
    ["FUTURE", "미래 퀘스트"],
    ["VALUABLE", "고가 품목"],
    ["EQUIP", "무기·방어구·제작법"],
  ];

  const clRows = cl?.recommended?.length
    ? cl.recommended
        .slice(0, 10)
        .map(
          (c) => `
          <tr data-open-item="${esc(c.item_id)}" style="cursor:pointer">
            <td><strong>${esc(c.name_ko)}</strong></td>
            <td class="mono">${c.dispose_qty}개</td>
            <td class="mono">${c.keep_qty}개</td>
            <td class="mono" style="color:var(--green); font-weight:700">+${c.slots_freed}칸</td>
            <td class="mono">${esc(c.est_value_formatted)}</td>
            <td class="muted">${esc(c.reason)}</td>
          </tr>
        `
        )
        .join("")
    : `<tr><td colspan="6" class="muted">${cl?.slots_to_free > 0 ? "안전하게 처분할 수 있는 초과 스택이 부족합니다." : "목표 여유 칸을 충족 중입니다."}</td></tr>`;

  const syncRows = sp?.candidates?.length
    ? sp.candidates
        .slice(0, 12)
        .map(
          (c) => `
          <tr>
            <td>${esc(c.name_ko)}</td>
            <td class="mono">${c.before_qty ?? "미등록"}</td>
            <td class="mono" style="color:var(--green); font-weight:700">${c.observed_qty}</td>
            <td class="mono">${c.stack_count}칸</td>
            <td><span class="badge ${c.changed ? "badge-essential" : "badge-neutral"}">${c.changed ? "갱신" : "동일"}</span></td>
          </tr>
        `
        )
        .join("")
    : "";

  const toolsPanel = state.stashToolsOpen
    ? `
      <div class="panel" style="margin-bottom:14px">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">실시간 창고·가방 스캔 & 안전 정리 계산기</h2>
            <div class="muted">${esc(sp?.note || cl?.note || "")}</div>
          </div>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-primary btn-sm" id="btn-sync-stash" ${state.stashSyncBusy ? "disabled" : ""}>창고 스캔</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-sync-bag" ${state.stashSyncBusy ? "disabled" : ""}>가방 스캔</button>
            <button type="button" class="btn btn-primary btn-sm" id="btn-sync-commit" ${sp?.can_commit ? "" : "disabled"}>반영</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-sync-undo">되돌리기</button>
          </div>
        </div>
        ${
          syncRows
            ? `<div class="table-wrap" style="margin-bottom:12px"><table class="data-table"><thead><tr><th>품목</th><th>기존</th><th>스캔</th><th>칸</th><th>상태</th></tr></thead><tbody>${syncRows}</tbody></table></div>`
            : ""
        }
        ${
          cl
            ? `
          <div class="toolbar" style="margin-bottom:10px; flex-wrap:wrap; gap:8px">
            <label class="muted">창고 칸수 <input id="cl-cap" class="text-input mono" type="number" min="1" max="10000" style="width:74px; margin-left:4px" value="${cl.capacity}" /></label>
            <label class="muted" title="인게임 스캔·호버 시 자동 갱신됨 (가방/무쇠 척추 업그레이드 반영)">가방 칸수 <input id="cl-bag-cap" class="text-input mono" type="number" min="4" max="200" style="width:64px; margin-left:4px" value="${cl.bag_capacity ?? 18}" /></label>
            <label class="muted">화면 사용 <input id="cl-obs" class="text-input mono" type="number" min="0" max="10000" style="width:74px; margin-left:4px" value="${esc(state.stashObservedUsed)}" placeholder="${cl.registered_used_slots}" /></label>
            <label class="muted">목표 여유 <input id="cl-tgt" class="text-input mono" type="number" min="0" max="10000" style="width:72px; margin-left:4px" value="${cl.target_free_slots}" /></label>
            <label style="display:flex; align-items:center; gap:5px; cursor:pointer"><input id="cl-prot-future" type="checkbox" ${cl.protect_future_quests ? "checked" : ""} /> 미래 퀘스트 보호</label>
            <label style="display:flex; align-items:center; gap:5px; cursor:pointer"><input id="cl-prot-high" type="checkbox" ${cl.protect_high_value ? "checked" : ""} /> 고가 보호</label>
            <label style="display:flex; align-items:center; gap:5px; cursor:pointer" title="무기·방어구·가방을 2칸(2×1) 격자로 계산"><input id="cl-real-fp" type="checkbox" ${cl.use_real_footprint ? "checked" : ""} /> 장비 다중 칸(2×1)</label>
            <label style="display:flex; align-items:center; gap:5px; cursor:pointer" title="자투리 부분 스택을 제외하고 온전한 최대 스택 단위로만 처분"><input id="cl-full-stack" type="checkbox" ${cl.full_stacks_only ? "checked" : ""} /> 완전 스택만 처분</label>
            <button type="button" class="btn btn-primary btn-sm" id="btn-cl-apply">계산</button>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>안전 정리 추천</th><th>처분</th><th>남김</th><th>확보</th><th>기준가</th><th>사유</th></tr></thead>
              <tbody>${clRows}</tbody>
            </table>
          </div>`
            : ""
        }
      </div>
    `
    : "";

  const rowsHtml = filtered.length
    ? filtered
        .slice(0, 180)
        .map((it) => {
          const d = it.decision;
          const futureBadge =
            d.future_quests?.length && !d.has_active_quest
              ? `<span class="badge" style="background:rgba(251,191,36,0.16); color:#FBBF24">미래 ×${d.future_required_total ?? "?"}</span>`
              : "";
          const profBadge = it.profession_material
            ? `<span class="badge badge-neutral" style="border-color:rgba(249,115,22,0.45); color:#FDBA74">${esc(it.profession_note || "직업 재료")}</span>`
            : "";
          const priceMain = it.best_trader
            ? `<div><strong>${esc(it.best_trader_price_formatted)}</strong> <span class="muted" style="font-size:11px">(${esc(it.best_trader)})</span></div>`
            : `<div>${esc(it.price_formatted)}</div>`;
          const vpsSub = it.stack > 1 && it.value_per_slot
            ? `<div class="muted" style="font-size:11px">칸당 ${esc(it.value_per_slot_formatted)} (×${it.stack})</div>`
            : "";
          return `
            <tr>
              <td data-open-item="${esc(it.id)}" style="cursor:pointer">
                <div class="item-name-ko">${esc(it.ko)}</div>
                <div class="item-name-en">${esc(it.en)} · ${esc(it.category || "-")}</div>
              </td>
              <td>
                <div class="chip-row" style="gap:4px">
                  <span class="badge ${badgeClass(d.kind)}">${esc(d.badge)}</span>
                  ${futureBadge}
                  ${profBadge}
                </div>
              </td>
              <td>
                <div class="stepper">
                  <button type="button" data-step="${esc(it.id)}" data-place="stash" data-delta="-1" data-cur="${it.stash_qty ?? 0}">−</button>
                  <span class="mono">${it.stash_qty ?? "—"}</span>
                  <button type="button" data-step="${esc(it.id)}" data-place="stash" data-delta="1" data-cur="${it.stash_qty ?? 0}">+</button>
                </div>
              </td>
              <td>
                <div class="stepper">
                  <button type="button" data-step="${esc(it.id)}" data-place="bag" data-delta="-1" data-cur="${it.bag_qty ?? 0}">−</button>
                  <span class="mono">${it.bag_qty ?? "—"}</span>
                  <button type="button" data-step="${esc(it.id)}" data-place="bag" data-delta="1" data-cur="${it.bag_qty ?? 0}">+</button>
                </div>
              </td>
              <td class="mono">${priceMain}${vpsSub}</td>
            </tr>
          `;
        })
        .join("")
    : `<tr><td colspan="5" class="empty-state">
        <div>조건에 맞는 아이템이 없습니다.</div>
        ${
          state.itemQuery.trim()
            ? `<div style="margin-top:10px">
                 <button type="button" class="btn btn-primary btn-sm" id="btn-ai-register-missing">
                   ✦ 프로그램에 없는 아이템인가요? AI로 '${esc(state.itemQuery.trim())}' 즉시 등록하기
                 </button>
               </div>`
            : ""
        }
       </td></tr>`;

  const tr = state.triage;
  const triagePanel =
    tr && tr.bag_item_types > 0
      ? `
      <div class="panel" style="margin-bottom:14px; border-color: rgba(83, 242, 145, 0.28)">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">귀환 정산 (Post-Raid Triage · 가방 ${tr.bag_item_types}종 / ${tr.bag_total_units}개)</h2>
            <div class="muted">즉시 판매 가능 품목 예상 수익: <strong style="color:var(--blue)">${esc(tr.safe_sell_total_formatted)}</strong></div>
          </div>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-primary btn-sm" id="btn-triage-deposit-keep">보관품만 창고 반출</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-triage-deposit-all">가방 전체 반출</button>
          </div>
        </div>
        <div class="chip-row" style="gap:8px; flex-wrap:wrap; margin-bottom:8px">
          <span class="badge badge-essential">제출 가능 ${tr.counts?.turn_in_ready ?? 0}</span>
          <span class="badge badge-ready">창고 보관 ${tr.counts?.keep_store ?? 0}</span>
          <span class="badge badge-valuable">안전 판매 ${tr.counts?.safe_sell ?? 0} (${esc(tr.safe_sell_total_formatted)})</span>
          <span class="badge badge-quest">확인 필요 ${tr.counts?.verify_needed ?? 0}</span>
        </div>
        ${
          (tr.buckets?.turn_in_ready || []).length
            ? `<div class="muted" style="font-size:12px; color:var(--green)">✓ 제출 가능: ${(tr.buckets.turn_in_ready || [])
                .map((x) => `${esc(x.name_ko)} ×${x.bag_qty}`)
                .join(", ")}</div>`
            : ""
        }
        ${
          (tr.buckets?.safe_sell || []).length
            ? `<div class="muted" style="font-size:12px; margin-top:4px">₩ 안전 판매 상위: ${(tr.buckets.safe_sell || [])
                .slice(0, 6)
                .map((x) => `${esc(x.name_ko)} ×${x.bag_qty} (${esc(x.est_value_formatted)})`)
                .join(" · ")}</div>`
            : ""
        }
      </div>
    `
      : "";

  const ra = state.raidAnalytics;
  const raSum = ra?.summary || {};
  const raidPanel = state.raidPanelOpen
    ? `
      <div class="panel" style="margin-bottom:14px">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">출격 손익 기록 · 지역별 생존/수익 통계 (${raSum.total_runs ?? 0}회)</h2>
            <div class="muted">
              생존율: <strong>${raSum.survival_pct != null ? `${raSum.survival_pct}%` : "—"}</strong>
              · 누적 순이익: <strong style="color:var(--green)">${esc(raSum.total_net_formatted || "—")}</strong>
              · 평균 순이익: <span class="mono">${esc(raSum.avg_net_formatted || "—")}</span>
              ${raSum.best_area ? ` · 최고 수익 지역: <strong>${esc(raSum.best_area)}</strong>` : ""}
            </div>
          </div>
        </div>
        <div class="toolbar" style="margin-bottom:10px; flex-wrap:wrap; gap:8px">
          <input id="raid-area" class="text-input" style="width:150px" placeholder="지역/맵 이름" value="${esc(raSum.best_area || "사를라 농장")}" />
          <select id="raid-outcome" class="select-input" style="width:95px">
            <option value="탈출">탈출</option>
            <option value="사망">사망</option>
            <option value="미확인">미확인</option>
          </select>
          <input id="raid-rev" class="text-input mono" type="number" min="0" style="width:120px" placeholder="수익" value="${tr?.safe_sell_total_value || 0}" />
          <input id="raid-cost" class="text-input mono" type="number" min="0" style="width:110px" placeholder="소모 비용" value="0" />
          <button type="button" class="btn btn-primary btn-sm" id="btn-raid-add">출격 기록 저장</button>
        </div>
        ${
          (ra?.areas || []).length
            ? `<div class="table-wrap" style="margin-bottom:10px">
                <table class="data-table">
                  <thead><tr><th>지역</th><th>출격</th><th>탈출/사망</th><th>생존율</th><th>누적 순이익</th><th>판당 평균</th></tr></thead>
                  <tbody>${(ra.areas || [])
                    .map(
                      (a) => `<tr>
                        <td><strong>${esc(a.area)}</strong></td>
                        <td class="mono">${a.runs}</td>
                        <td class="mono">${a.escaped} / ${a.died}</td>
                        <td class="mono">${a.survival_pct != null ? `${a.survival_pct}%` : "—"}</td>
                        <td class="mono" style="color:var(--green)">${esc(a.net_formatted)}</td>
                        <td class="mono">${esc(a.avg_net_formatted)}</td>
                      </tr>`
                    )
                    .join("")}</tbody>
                </table>
              </div>`
            : `<div class="muted">아직 저장된 출격 기록이 없습니다. 귀환 정산 예상 수익을 바탕으로 첫 출격 손익을 기록해 보세요.</div>`
        }
      </div>
    `
    : "";

  root.innerHTML = `
    ${triagePanel}
    <div class="toolbar" style="margin-bottom:12px; flex-wrap:wrap; gap:8px">
      <input id="item-search" class="text-input" style="min-width:220px; flex:1" type="search" placeholder="아이템 한글·영문 검색 (/)" value="${esc(state.itemQuery)}" />
      <select id="item-category" class="select-input" style="width:140px">
        <option value="">전체 분류</option>
        ${state.categories.map((c) => `<option value="${esc(c)}" ${state.itemCategory === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
      </select>
      <button type="button" class="btn ${state.raidPanelOpen ? "btn-primary" : "btn-ghost"} btn-sm" id="btn-toggle-raid-panel">
        출격 통계 (${raSum.total_runs ?? 0})
      </button>
      <button type="button" class="btn ${state.stashToolsOpen ? "btn-primary" : "btn-ghost"} btn-sm" id="btn-toggle-stash-tools">
        ${
          state.stashToolsOpen
            ? "스캔·정리 도구 접기"
            : `창고 스캔 · 정리 (${cl ? `창고 ${cl.effective_used_slots}/${cl.capacity} · 가방 ${cl.bag_observed_used ?? "?"}/${cl.bag_capacity ?? 18}칸` : "열기"})`
        }
      </button>
    </div>

    <div class="chip-row" style="margin-bottom:12px; gap:6px; flex-wrap:wrap">
      ${macroChips
        .map(
          ([k, lbl]) =>
            `<button type="button" class="chip ${state.itemMacro === k ? "active" : ""}" data-macro="${k}">${lbl}</button>`
        )
        .join("")}
      <span class="muted mono" style="margin-left:auto">${filtered.length}개 표시</span>
    </div>

    ${raidPanel}
    ${toolsPanel}

    <div class="panel">
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>아이템</th>
              <th>루팅 판단</th>
              <th>창고</th>
              <th>가방</th>
              <th>기준가</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </div>
  `;

  root.querySelector("#btn-triage-deposit-keep")?.addEventListener("click", async () => {
    try {
      const res = await api.depositTriage({ only_keep_buckets: true });
      toast(`보관품 ${res.moved_types}종 (${res.moved_units}개)을 창고로 반출했습니다.`);
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-triage-deposit-all")?.addEventListener("click", async () => {
    try {
      const res = await api.depositTriage({ only_keep_buckets: false });
      toast(`가방 전체 ${res.moved_types}종 (${res.moved_units}개)을 창고로 반출했습니다.`);
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-toggle-raid-panel")?.addEventListener("click", () => {
    state.raidPanelOpen = !state.raidPanelOpen;
    renderView();
  });
  root.querySelector("#btn-raid-add")?.addEventListener("click", async () => {
    try {
      const area = (root.querySelector("#raid-area")?.value || "").trim();
      const outcome = root.querySelector("#raid-outcome")?.value || "탈출";
      const revenue = Number(root.querySelector("#raid-rev")?.value || 0);
      const cost = Number(root.querySelector("#raid-cost")?.value || 0);
      const res = await api.recordRaid({ area, outcome, revenue, cost });
      state.raidAnalytics = res.analytics;
      toast("출격 손익 기록을 저장했습니다.");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-toggle-stash-tools")?.addEventListener("click", () => {
    state.stashToolsOpen = !state.stashToolsOpen;
    renderView();
  });
  root.querySelector("#item-search")?.addEventListener("input", (e) => {
    state.itemQuery = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => {
      await loadCurrentViewData();
      renderView();
      const el = document.getElementById("item-search");
      if (el) {
        el.focus();
        el.setSelectionRange(el.value.length, el.value.length);
      }
    }, 180);
  });
  root.querySelector("#item-category")?.addEventListener("change", async (e) => {
    state.itemCategory = e.target.value;
    await loadCurrentViewData();
    renderView();
  });
  root.querySelectorAll("[data-macro]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.itemMacro = btn.dataset.macro;
      await loadCurrentViewData();
      renderView();
    });
  });

  root.querySelector("#btn-cl-apply")?.addEventListener("click", async () => {
    try {
      const cap = Number(root.querySelector("#cl-cap")?.value || 114);
      const bcap = Number(root.querySelector("#cl-bag-cap")?.value || 18);
      const tgt = Number(root.querySelector("#cl-tgt")?.value || 10);
      const pf = Boolean(root.querySelector("#cl-prot-future")?.checked);
      const ph = Boolean(root.querySelector("#cl-prot-high")?.checked);
      const uf = Boolean(root.querySelector("#cl-real-fp")?.checked);
      const fs = Boolean(root.querySelector("#cl-full-stack")?.checked);
      state.stashObservedUsed = (root.querySelector("#cl-obs")?.value || "").trim();
      await api.saveStashConfig({
        capacity: cap,
        bag_capacity: bcap,
        target_free: tgt,
        protect_future_quests: pf,
        protect_high_value: ph,
        use_real_footprint: uf,
        full_stacks_only: fs,
      });
      state.stashCleanup = await api.stashCleanup(state.stashObservedUsed ? { observed_used: state.stashObservedUsed } : {});
      toast("창고 정리 추천을 갱신했습니다.");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  const runSync = async (place) => {
    state.stashSyncBusy = true;
    renderView();
    try {
      const res = await api.stashSyncPreview({ place, reset: place === "bag" });
      if (res.preview) state.stashSyncPreview = res.preview;
      toast(res.message, res.ok ? "ok" : "err");
    } catch (err) {
      toast(err.message, "err");
    } finally {
      state.stashSyncBusy = false;
      renderView();
    }
  };
  root.querySelector("#btn-sync-stash")?.addEventListener("click", () => runSync("stash"));
  root.querySelector("#btn-sync-bag")?.addEventListener("click", () => runSync("bag"));
  root.querySelector("#btn-sync-commit")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncCommit();
      state.stashSyncPreview = null;
      toast(res.message);
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-sync-undo")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncUndo();
      toast(res.message);
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelector("#btn-ai-register-missing")?.addEventListener("click", () => {
    const q = state.itemQuery.trim();
    if (q && openAICopilot) {
      openAICopilot(`미등록 아이템 '${q}' 기준가 1000동 1스택 추가해줘`);
    }
  });
  root.querySelectorAll("[data-open-item]").forEach((el) => {
    el.addEventListener("click", () => openItemDrawer(el.dataset.openItem));
  });
  root.querySelectorAll("[data-step]").forEach((btn) => {
    btn.addEventListener("click", () =>
      adjustStock(btn.dataset.step, btn.dataset.place, Number(btn.dataset.delta), Number(btn.dataset.cur))
    );
  });
}
