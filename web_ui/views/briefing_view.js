/* ==================== TAB 1: 출격 브리핑 (Pre-Raid Tactical Home) ==================== */
import { attachGridSplitResizer } from "../layout_resizer.js";

export function renderBriefingView(root, ctx) {
  const { state, api, esc, toast, badgeClass, renderView, switchView, openItemDrawer, openAICopilot } = ctx;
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
            ${isRec ? `<span class="badge badge-essential">진행 의뢰 최다</span>` : `<span class="muted mono">${esc(m.name_en)}</span>`}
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
          (q) => {
            const isRep =
              q.cadence === "일간" ||
              q.cadence === "주간" ||
              q.cadence === "월간" ||
              String(q.quest_id || "").startsWith("[일간]") ||
              String(q.quest_id || "").startsWith("[주간]") ||
              String(q.quest_id || "").startsWith("[월간]");
            const cadTag = q.cadence && q.cadence !== "메인"
              ? `<span class="badge ${isRep ? "badge-valuable" : "badge-neutral"}" style="margin-right:6px">${esc(q.cadence)}</span>`
              : "";
            return `
          <div class="chain-step-row is-active" style="flex-direction:column; align-items:stretch; gap:6px; padding:12px">
            <div class="row-between" style="gap:8px; flex-wrap:wrap">
              <div>
                <div style="font-weight:800; font-size:14.5px">${cadTag}${esc(q.title_ko)}</div>
                <div class="muted">${esc(q.giver)}${q.chain_label ? ` · ${esc(q.chain_label)}` : ""} · ${esc(q.landmark_ko)}</div>
              </div>
              <div class="chip-row" style="gap:6px">
                <button type="button" class="btn btn-ghost btn-sm" data-brief-reset-quest="${esc(q.quest_id)}" style="color:#FB7185" title="지나간 일일 퀘스트나 포기한 의뢰를 즉시 해제합니다">✕ 해제</button>
                <button type="button" class="btn btn-ghost btn-sm" data-goto-map="${curMap.map_id}" data-focus-quest="${esc(q.quest_id)}" data-focus-pin="${esc(q.pin_id || "")}">지도 핀 보기</button>
              </div>
            </div>
            <div class="muted" style="white-space:pre-line; font-size:12.5px; color:var(--text-1)">${esc(q.summary_ko)}</div>
            ${
              q.tip_ko
                ? `<div style="font-size:12px; line-height:1.45; color:#FDE68A; background:rgba(251,191,36,0.09); border-left:3px solid #FBBF24; padding:6px 9px; border-radius:4px">💡 <strong>실전 팁:</strong> ${esc(q.tip_ko)}</div>`
                : ""
            }
            ${
              q.stock_lines?.length
                ? `<div class="chip-row" style="gap:6px; flex-wrap:wrap">${q.stock_lines
                    .map((line) => `<span class="badge badge-neutral">${esc(line)}</span>`)
                    .join("")}</div>`
                : ""
            }
          </div>
        `;
          }
        )
        .join("")
    : `<div class="empty-state" style="padding:26px">이 원정 맵에 활성화된 퀘스트가 없습니다.<br/>인게임 일지나 추적기에서 <kbd>F5</kbd>를 눌러 동기화하세요.</div>`;

  const keysHtml = curMap?.keys?.length
    ? curMap.keys
        .map(
          (k) => {
            const carried = (k.bag_qty ?? 0) + (k.safe_pocket_qty ?? 0);
            const cls = k.ready ? "badge-essential" : k.in_stash ? "badge-valuable" : "badge-quest";
            const txt = k.ready
              ? `지참 확인 (휴대 ${carried} · 창고 ${k.stash_qty ?? 0})`
              : k.in_stash
                ? `창고에서 챙기기 (창고 ${k.stash_qty ?? 0} · 휴대 0)`
                : "소지 미확인";
            return `
          <div class="key-row">
            <div>
              <div style="font-weight:700">${esc(k.name_ko)}</div>
              <div class="muted" style="font-size:12px">${esc(k.purpose)}</div>
            </div>
            <span class="badge ${cls}">${txt}</span>
          </div>
        `;
          }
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
            <strong>2. 아이템 DB (${totalItems > 30 ? `${totalItems}종 등록됨` : totalItems > 0 ? `내장 ${totalItems}종 사용 중 · 전체 추가 가능` : "미등록"})</strong>
            <div class="muted" style="font-size:12px">${totalItems > 30 ? "전체 아이템 카탈로그가 준비되었습니다. 추가 파일(업데이트 DB·한글패치)도 아래에서 언제든 가져올 수 있습니다." : totalItems > 0 ? "기본 핵심 시드만 등록된 상태입니다. 전체 품목 파일(.json/.zip)이나 한글패치(.locres)를 추가하거나 미등록 품목을 직접 등록할 수 있습니다." : "다운로드/스팀 폴더 자동 감지 또는 파일 선택으로 세팅하세요 (파일이 없어도 내장 기본 시드로 시작 가능)."}</div>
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
        <h2>${b.recommended_map_id ? `후보 원정지: ${esc(b.recommended_map_name)}` : "원정지 선택 대기 (진행 의뢰 0건)"}</h2>
        <div class="muted" style="color:var(--text-1)">${esc(b.recommended_reason)}</div>
      </div>
      <div class="chip-row" style="gap:8px; flex-shrink:0; flex-wrap:wrap">
        <button type="button" class="btn btn-ghost" id="btn-briefing-ai-route" style="border-color:rgba(56,189,248,0.55); color:#7DD3FC" title="진행 퀘스트와 던전 열쇠를 조합해 최단 동선(Floor-Aware TSP)을 인게임 상단 HUD에 즉시 세팅">✦ AI 최적 동선 → HUD 세팅</button>
        ${
          (b.active_daily_count || 0) > 0
            ? `<button type="button" class="btn btn-ghost" id="btn-briefing-reset-daily" style="border-color:rgba(251,113,133,0.55); color:#FB7185" title="못 깨고 지나간 일일 퀘스트를 모두 리셋합니다 (되돌리기 가능)">🔄 일퀘 리셋 (${b.active_daily_count})</button>`
            : ""
        }
        <button type="button" class="btn btn-primary" id="btn-open-rec-map">지도 & 의뢰 열기</button>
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

  attachGridSplitResizer(root.querySelector(".briefing-grid"), {
    key: "briefing_split",
    defaultPct: 57,
    minPct: 34,
    maxPct: 74,
    breakpointPx: 1080,
  });

  root.querySelector("#btn-briefing-ai-route")?.addEventListener("click", () => {
    const mapName = curMap?.name_ko || b.recommended_map_name || "";
    if (openAICopilot) {
      openAICopilot(`${mapName} 진행 퀘스트랑 던전 열쇠 위주로 최단 동선 짜서 인게임 HUD에 자동 세팅해줘`);
    }
  });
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
      state.userSelectedBriefingMap = btn.dataset.bmap;
      renderView();
    });
  });
  root.querySelector("#btn-open-rec-map")?.addEventListener("click", () => {
    state.selectedMapId = curMap?.map_id || b.recommended_map_id || "jacques_bridge";
    switchView("quests");
  });
  root.querySelector("#btn-briefing-reset-daily")?.addEventListener("click", async () => {
    try {
      const res = await api.resetQuests({
        cadence: "daily",
        include_completed: true,
        expected_profile_id: state.activeProfileId,
      });
      toast(res.message);
      if (ctx.loadCoreState) await ctx.loadCoreState();
      if (ctx.loadCurrentViewData) await ctx.loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelectorAll("[data-brief-reset-quest]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const qid = btn.dataset.briefResetQuest;
      if (!qid) return;
      try {
        const res = await api.resetQuests({
          quest_keys: [qid],
          expected_profile_id: state.activeProfileId,
        });
        toast(res.message || "퀘스트를 해제했습니다.");
        if (ctx.loadCoreState) await ctx.loadCoreState();
        if (ctx.loadCurrentViewData) await ctx.loadCurrentViewData();
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
  root.querySelector("#btn-go-stash")?.addEventListener("click", () => {
    state.stashToolsOpen = true;
    switchView("stash");
  });
  root.querySelectorAll("[data-goto-map]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedMapId = btn.dataset.gotoMap;
      state.focusQuestId = btn.dataset.focusQuest || "";
      state.focusPinId = btn.dataset.focusPin || "";
      switchView("quests");
    });
  });
  root.querySelectorAll("[data-open-item]").forEach((el) => {
    el.addEventListener("click", () => openItemDrawer(el.dataset.openItem));
  });
}
