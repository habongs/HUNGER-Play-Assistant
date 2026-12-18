/* ==================== TAB 1: 출격 브리핑 (Pre-Raid Tactical Home) ==================== */

export function renderBriefingView(root, ctx) {
  const { state, api, esc, toast, badgeClass, renderView, switchView, openItemDrawer } = ctx;
  const b = state.briefing;
  const cl = state.stashCleanup;
  if (!b) return;

  const maps = b.maps || [];
  const curMap = maps.find((m) => m.map_id === state.selectedBriefingMap) || maps[0];

  const mapCards = maps
    .map((m) => {
      const isRec = m.map_id === b.recommended_map_id && m.active_quest_count > 0;
      const isSel = m.map_id === curMap?.map_id;
      return `
        <button type="button" class="map-select-card ${isSel ? "active" : ""}" data-bmap="${m.map_id}">
          <div class="row-between">
            <strong style="font-size:15px">${esc(m.name_ko)}</strong>
            ${isRec ? `<span class="badge badge-essential">추천 1순위</span>` : `<span class="muted mono">${esc(m.name_en)}</span>`}
          </div>
          <div class="chip-row" style="gap:6px; margin-top:2px">
            <span class="badge ${m.active_quest_count > 0 ? "badge-essential" : "badge-neutral"}">진행 퀘스트 ${m.active_quest_count}건</span>
            ${m.shortage_count > 0 ? `<span class="badge badge-quest">부족 품목 ${m.shortage_count}종</span>` : ""}
            ${m.keys.length > 0 ? `<span class="badge badge-valuable">열쇠 ${m.keys.length}종</span>` : ""}
          </div>
        </button>
      `;
    })
    .join("");

  const questListHtml = curMap?.quests?.length
    ? curMap.quests
        .map(
          (q) => `
          <div class="chain-step-row is-active" style="flex-direction:column; align-items:stretch; gap:6px; padding:12px">
            <div class="row-between">
              <div>
                <div style="font-weight:800; font-size:14.5px">${esc(q.title_ko)}</div>
                <div class="muted">${esc(q.giver)}${q.chain_label ? ` · ${esc(q.chain_label)}` : ""} · ${esc(q.landmark_ko)}</div>
              </div>
              <button type="button" class="btn btn-ghost btn-sm" data-goto-map="${curMap.map_id}" data-focus-quest="${esc(q.quest_id)}">지도 핀 보기</button>
            </div>
            <div class="muted" style="white-space:pre-line; font-size:12.5px; color:var(--text-1)">${esc(q.summary_ko)}</div>
            ${
              q.stock_lines?.length
                ? `<div class="chip-row" style="gap:6px; flex-wrap:wrap">${q.stock_lines
                    .map((line) => `<span class="badge badge-neutral">${esc(line)}</span>`)
                    .join("")}</div>`
                : ""
            }
          </div>
        `
        )
        .join("")
    : `<div class="empty-state" style="padding:26px">이 원정 맵에 활성화된 퀘스트가 없습니다.<br/>인게임 일지나 추적기에서 <kbd>F5</kbd>를 눌러 동기화하세요.</div>`;

  const keysHtml = curMap?.keys?.length
    ? curMap.keys
        .map(
          (k) => `
          <div class="key-row">
            <div>
              <div style="font-weight:700">${esc(k.name_ko)}</div>
              <div class="muted" style="font-size:12px">${esc(k.purpose)}</div>
            </div>
            <span class="badge ${k.ready ? "badge-essential" : "badge-quest"}">
              ${k.ready ? `준비됨 (창고 ${k.stash_qty ?? 0} · 가방 ${k.bag_qty ?? 0})` : "미보유 / 미등록"}
            </span>
          </div>
        `
        )
        .join("")
    : `<div class="muted" style="padding:8px 0">이 맵의 현재 진행 퀘스트에 필요한 전용 열쇠가 없습니다.</div>`;

  const itemsHtml = curMap?.items_to_loot?.length
    ? curMap.items_to_loot
        .map(
          (it) => `
          <div class="key-row" style="cursor:pointer" data-open-item="${esc(it.item_id)}">
            <div>
              <div style="font-weight:700">${esc(it.name_ko)}</div>
              <div class="muted mono" style="font-size:12px">창고 ${it.stash_qty ?? "?"} · 가방 ${it.bag_qty ?? "?"} / 필요 ${it.required_qty ?? "?"}</div>
            </div>
            <span class="badge ${badgeClass(it.kind)}">
              ${it.additional_needed != null && it.additional_needed > 0 ? `부족 +${it.additional_needed}` : esc(it.badge)}
            </span>
          </div>
        `
        )
        .join("")
    : `<div class="muted" style="padding:8px 0">이 맵에서 추가로 수집할 퀘스트 부족 품목이 없습니다.</div>`;

  const usedPct = cl ? Math.min(100, Math.round((cl.effective_used_slots / Math.max(1, cl.capacity)) * 100)) : 0;
  const stashCard = cl
    ? `
      <div class="panel" style="margin-top:14px">
        <div class="row-between">
          <div>
            <strong>창고 여유 칸 현황</strong>
            <div class="muted mono">${cl.effective_used_slots} / ${cl.capacity}칸 사용 · 여유 ${cl.current_free_slots}칸</div>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-go-stash">창고 정리 열기</button>
        </div>
        <div class="stash-bar-track"><div class="stash-bar-fill" style="width:${usedPct}%"></div></div>
      </div>
    `
    : "";

  const showOnboarding = !state.overlaySettings?.onboarding_dismissed;
  const totalItems = state.health?.runtime?.total_active_items ?? 0;
  const onboardingHtml = showOnboarding
    ? `
      <div class="panel" style="margin-bottom:14px; border-color:rgba(83,180,255,0.35); background:linear-gradient(135deg, rgba(16,44,64,0.45), rgba(14,24,29,0.9))">
        <div class="row-between" style="margin-bottom:10px">
          <div>
            <span class="badge badge-valuable">3-STEP QUICK START</span>
            <strong style="margin-left:8px; font-size:14.5px">처음 오셨나요? 30초 세팅 가이드</strong>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-dismiss-onboarding">가이드 닫기</button>
        </div>
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(210px, 1fr)); gap:10px">
          <div class="chain-step-row" style="flex-direction:column; align-items:flex-start; gap:4px; padding:10px">
            <strong>1. 프로필 & 직업</strong>
            <div class="muted" style="font-size:12px">상단에서 캐릭터를 선택하거나, 게임 내 능력/직업 화면에서 <kbd>[</kbd> 키를 눌러 자동 스캔하세요.</div>
          </div>
          <div class="chain-step-row" style="flex-direction:column; align-items:flex-start; gap:6px; padding:10px">
            <strong>2. 아이템 DB (${totalItems > 0 ? `${totalItems}종 완료` : "미등록"})</strong>
            <div class="muted" style="font-size:12px">${totalItems > 0 ? "아이템 DB가 준비되었습니다. 추가 파일(전체 DB·한글패치)도 아래에서 언제든 덮어쓸 수 있습니다." : "다운로드/스팀 폴더 자동 감지 또는 파일 선택으로 즉시 세팅하세요 (파일이 없어도 내장 핵심 시드로 바로 시작 가능)."}</div>
            <div class="chip-row" style="gap:6px; flex-wrap:wrap; margin-top:2px">
              <button type="button" class="btn btn-primary btn-sm" id="btn-onboard-auto">자동 감지 · 1클릭 세팅</button>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-onboard-pick">파일 선택 (.json/.zip/.locres)</button>
              <input type="file" id="inp-onboard-file" accept=".json,.zip,.locres" style="display:none" />
            </div>
          </div>
          <div class="chain-step-row" style="flex-direction:column; align-items:flex-start; gap:4px; padding:10px">
            <strong>3. 핵심 단축키 & 라디얼 휠</strong>
            <div class="muted" style="font-size:12px"><kbd>\\</kbd> (또는 마우스 측면) 라디얼 휠 · <kbd>F5</kbd> 퀘스트 · <kbd>F6</kbd> 오버레이 · <kbd>[</kbd> 성장 · <kbd>]</kbd> 지도</div>
          </div>
        </div>
      </div>
    `
    : "";

  root.innerHTML = `
    ${onboardingHtml}
    <div class="briefing-hero">
      <div>
        <div class="briefing-kicker">PRE-RAID TACTICAL BRIEFING</div>
        <h2>추천 원정: ${esc(b.recommended_map_name)}</h2>
        <div class="muted" style="color:var(--text-1)">${esc(b.recommended_reason)}</div>
      </div>
      <div class="chip-row" style="gap:8px; flex-shrink:0">
        <button type="button" class="btn btn-primary" id="btn-open-rec-map">지도 & 핀 열기</button>
      </div>
    </div>

    <div class="map-selector-row">${mapCards}</div>

    <div class="briefing-grid">
      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">${esc(curMap?.name_ko || "")} · 이번 판 목표 (${curMap?.active_quest_count || 0}건)</h2>
          <span class="muted">인게임 지도에서 <kbd>]</kbd> 로 바로 표시</span>
        </div>
        ${questListHtml}
      </div>

      <div>
        <div class="panel">
          <div class="panel-header">
            <h2 class="panel-title">챙겨야 할 열쇠</h2>
          </div>
          ${keysHtml}
          <div class="panel-header" style="margin-top:16px">
            <h2 class="panel-title">우선 파밍 품목</h2>
          </div>
          ${itemsHtml}
        </div>
        ${stashCard}
      </div>
    </div>
  `;

  root.querySelector("#btn-dismiss-onboarding")?.addEventListener("click", async () => {
    try {
      const res = await api.updateOverlaySettings({ onboarding_dismissed: true });
      state.overlaySettings = res.settings;
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-onboard-auto")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      const res = await api.onboardingAutoImport({ fallback_starter: true, mode: "korean" });
      toast(res.message || "자동 데이터 온보딩을 완료했습니다.");
      if (ctx.loadCoreState) await ctx.loadCoreState();
      if (ctx.loadCurrentViewData) await ctx.loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
    }
  });
  const fileInp = root.querySelector("#inp-onboard-file");
  root.querySelector("#btn-onboard-pick")?.addEventListener("click", () => fileInp?.click());
  fileInp?.addEventListener("change", async () => {
    const file = fileInp.files?.[0];
    if (!file) return;
    try {
      const b64 = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(new Error("파일을 읽는 중 오류가 발생했습니다."));
        reader.readAsDataURL(file);
      });
      const res = await api.onboardingUpload({ filename: file.name, content_base64: b64, kind: "auto", mode: "korean" });
      toast(res.message || `'${file.name}' 가져오기를 완료했습니다.`);
      if (ctx.loadCoreState) await ctx.loadCoreState();
      if (ctx.loadCurrentViewData) await ctx.loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    } finally {
      fileInp.value = "";
    }
  });
  root.querySelectorAll("[data-bmap]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedBriefingMap = btn.dataset.bmap;
      renderView();
    });
  });
  root.querySelector("#btn-open-rec-map")?.addEventListener("click", () => {
    state.selectedMapId = curMap?.map_id || b.recommended_map_id;
    switchView("quests");
  });
  root.querySelector("#btn-go-stash")?.addEventListener("click", () => {
    state.stashToolsOpen = true;
    switchView("stash");
  });
  root.querySelectorAll("[data-goto-map]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedMapId = btn.dataset.gotoMap;
      switchView("quests");
    });
  });
  root.querySelectorAll("[data-open-item]").forEach((el) => {
    el.addEventListener("click", () => openItemDrawer(el.dataset.openItem));
  });
}
