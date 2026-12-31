/* ==================== TAB 2: 창고 & 루팅 (Unified Stash + Cleanup + Sync + Equipment) ==================== */
import { colorizeCurrencyHtml, formatCurrencyLang, getLang, localizedBadge, localizedItemName, t } from "../i18n.js";
import { attachCardWidthResizer } from "../layout_resizer.js";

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

  const uiLang = getLang();
  const bFut = localizedBadge("future_quest", uiLang);
  const bVal = localizedBadge("valuable", uiLang);
  const bCos = localizedBadge("cosmetic", uiLang);
  const bProf = localizedBadge("profession", uiLang);
  const cl = state.stashCleanup;
  const sp = state.stashSyncPreview;
  const mb = state.mirrorBoard;
  const mbEnabled = mb?.enabled !== false;
  const mbCounts = mb?.summary_counts || {};
  const mbCompact = state.mirrorCompact !== false; // default 70% compact so 1 full viewport fits without scrolling!
  const mbStitchedPages = Number(mb?.stitched_pages || (mb?.has_snapshot ? 1 : 0));
  const mbStitchedRows = Number(mb?.stitched_stash_rows || 0);
  const teachTarget = state.mirrorTeachTarget || null;

  const teachDrawerHtml =
    mbEnabled && teachTarget
      ? `
        <div class="mirror-teach-drawer" id="mirror-teach-drawer">
          <div class="row-between" style="gap:8px; flex-wrap:wrap">
            <div style="display:flex; align-items:center; gap:9px">
              ${
                teachTarget.thumb_url
                  ? `<img src="${esc(teachTarget.thumb_url)}" alt="?" style="width:40px; height:40px; border-radius:6px; border:1.5px solid #FBBF24; object-fit:cover" />`
                  : ""
              }
              <div>
                <strong style="font-size:12.5px; color:#FDE68A">🧩 미학습(?) 아이콘 1클릭 영구 학습</strong>
                <div class="muted" style="font-size:11px">아이템을 검색해 선택하면 같은 아이콘 전체와 인게임 오버레이가 즉시 인식됩니다.</div>
              </div>
            </div>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-mirror-teach-close">닫기</button>
          </div>
          <div style="display:flex; gap:6px; align-items:center">
            <input id="inp-mirror-teach-q" class="text-input" placeholder="아이템 한글/영문명 검색 (예: 아편, 묵주, 주머니, 열쇠...)" value="${esc(state.mirrorTeachQuery || "")}" style="flex:1; font-size:12px" />
          </div>
          <div id="mirror-teach-results" class="chip-row" style="gap:5px; flex-wrap:wrap">
            ${(state.mirrorTeachMatches || [])
              .map(
                (it) => `<button type="button" class="btn btn-ghost btn-sm" data-teach-pick-id="${esc(it.id)}" style="border-color:rgba(83,242,145,0.45); font-size:11.5px; padding:3px 8px">
                  <strong data-no-i18n="1">${esc(localizedItemName(it, uiLang))}</strong> <span class="muted" style="font-size:10.5px" data-no-i18n="1">(${esc(it.en)} · ${esc(it.rarity || "")})</span>
                </button>`
              )
              .join("") || `<span class="muted" style="font-size:11px">2글자 이상 입력하면 일치하는 카탈로그 아이템 후보가 표시됩니다.</span>`}
          </div>
        </div>
      `
      : "";

  const mirrorPanel = `
    <div class="panel mirror-board-panel ${mbCompact ? "mirror-size-compact" : "mirror-size-normal"}" style="margin-bottom:14px">
      <div class="panel-header" style="margin-bottom:${mbEnabled ? "8px" : "0"}; gap:8px; flex-wrap:wrap">
        <div>
          <div class="row-between" style="justify-content:flex-start; gap:7px; flex-wrap:wrap">
            <h2 class="panel-title" style="margin:0">보조 모니터 창고 격자 미러 보드</h2>
            <span class="badge ${mbEnabled ? "badge-essential" : "badge-neutral"}">
              ${
                mbEnabled
                  ? mb?.has_snapshot
                    ? `${mbStitchedPages}P${mbStitchedRows > 0 ? ` · ${mbStitchedRows}줄` : ""}`
                    : "ON"
                  : "OFF"
              }
            </span>
            ${
              mbEnabled
                ? `<details style="font-size:11.5px; color:var(--text-2)">
                    <summary style="cursor:pointer; user-select:none">? 도움말</summary>
                    <div style="margin-top:4px; max-width:540px">
                      창고를 열고 <kbd>F4</kbd>(또는 [1페이지 새로 스캔]) 후 아래로 스크롤해 <kbd>F4</kbd>를 다시 누르면 겹친 줄이 자동 제거되어 이어집니다. <kbd>?</kbd> 미학습 슬롯을 클릭하면 즉시 영구 학습됩니다.
                    </div>
                  </details>`
                : ""
            }
          </div>
          ${
            mbEnabled && mb?.has_snapshot
              ? `<div class="muted" style="margin-top:2px; font-size:11px">${esc(mb.screen_label_ko)} · ${mb.elapsed_ms}ms</div>`
              : !mbEnabled
                ? `<div class="muted" style="margin-top:2px; font-size:11px">보조 모니터 미러 보드가 꺼져 있습니다.</div>`
                : ""
          }
        </div>
        <div class="chip-row" style="gap:5px; flex-wrap:wrap">
          ${
            mbEnabled
              ? `
                <button type="button" class="btn btn-primary btn-sm" id="btn-mirror-scan-reset" ${state.mirrorBusy ? "disabled" : ""} title="현재 창고 상단을 1페이지로 새로 스캔">1페이지 새로 스캔</button>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-mirror-scan-append" ${state.mirrorBusy ? "disabled" : ""} style="border-color:rgba(83,242,145,0.55); color:#53F291" title="창고를 아래로 스크롤한 뒤 눌러 겹친 행을 자동 제거하고 이어붙이기">+ 스크롤 이어붙이기 (F4)</button>
                ${
                  sp?.can_commit
                    ? `<button type="button" class="btn btn-primary btn-sm" id="btn-mirror-commit-db" style="background:rgba(83,242,145,0.2); border-color:#53F291; color:#53F291">✔ 창고 DB 반영 (${sp.changed_count ?? 0}종)</button>`
                    : ""
                }
                ${
                  mb?.has_snapshot
                    ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-mirror-clear" title="누적된 미러 보드 비우기">초기화</button>`
                    : ""
                }
                <button type="button" class="btn btn-ghost btn-sm" id="btn-mirror-size-toggle" title="격자 셀 크기 기본(1.25×) / 크게 전환">${mbCompact ? "크기: 기본" : "크기: 크게"}</button>
              `
              : ""
          }
          <button type="button" class="btn btn-ghost btn-sm" id="btn-mirror-toggle">
            ${mbEnabled ? "끄기" : "켜기"}
          </button>
        </div>
      </div>
      ${
        mbEnabled && mb?.has_snapshot
          ? `
            <div class="chip-row" style="gap:5px; flex-wrap:wrap; margin-bottom:8px">
              <span class="badge badge-essential">퀘스트 부족 ${mbCounts.urgent_quest ?? 0}</span>
              <span class="badge badge-quest_ready">🔒 잠금 ${mbCounts.locked ?? 0}</span>
              ${(mbCounts.unknown ?? 0) > 0 ? `<span class="badge badge-quest">? 미등록 ${mbCounts.unknown} (클릭 학습)</span>` : ""}
              ${(mbCounts.future ?? 0) > 0 ? `<span class="muted" style="font-size:11.5px">· 추후퀘 ${mbCounts.future}</span>` : ""}
              ${(mbCounts.valuable ?? 0) > 0 ? `<span class="muted" style="font-size:11.5px">· 고가 ${mbCounts.valuable}</span>` : ""}
              <button type="button" class="btn btn-ghost btn-sm" id="btn-stash-ai-cleanup" style="margin-left:auto; padding:2px 8px; font-size:11px; border-color:var(--border-strong); color:var(--accent)">✦ AI 창고 정리 추천</button>
            </div>
            <div class="mirror-grids-layout">
              ${(mb.grids || [])
                .map((g, gi) => {
                  const cols = Math.max(1, Number(g.cols || 6));
                  const cellsHtml = (g.cells || [])
                    .map((cell, ci) => {
                      const isUnk = cell.state === "unknown";
                      const isTeachSel = isUnk && teachTarget && teachTarget.patch_key && teachTarget.patch_key === cell.patch_key;
                      const isOrdinary = !cell.tier || cell.tier === "neutral" || cell.tier === "quest_ready";
                      const isPriority =
                        cell.tier === "quest_essential" ||
                        cell.tier === "quest_uncertain" ||
                        !!cell.locked;
                      const slotBorderCol =
                        cell.tier === "quest_essential"
                          ? "#91C99B"
                          : cell.tier === "quest_uncertain"
                            ? "#D7B16C"
                            : cell.locked
                              ? "#B8B0A0"
                              : !isOrdinary && cell.color
                                ? "rgba(184,176,160,0.34)"
                                : "";
                      const cls = [
                        "mirror-slot-cell",
                        cell.is_wide ? "wide-cell" : "",
                        `cell-${cell.state || "empty"}`,
                        isPriority ? "is-priority-slot" : "",
                        isTeachSel ? "is-selected" : "",
                      ]
                        .filter(Boolean)
                        .join(" ");
                      const styleCol = slotBorderCol ? `style="--slot-color:${esc(slotBorderCol)}"` : "";
                      const cellDispName = cell.name || localizedItemName(cell, uiLang) || (uiLang === "ko" ? (cell.name_ko || cell.name_en || "") : (cell.name_en || cell.name_ko || ""));
                      const cellShort = cell.short || (uiLang === "ko" ? (cell.short_ko || cell.short_en || "") : (cell.short_en || cell.short_ko || ""));
                      const rawTag = isOrdinary ? "" : localizedBadge(cell.tier || cell.tag, uiLang);
                      const cellTag = isPriority || cell.tag === "도안" ? rawTag : "";
                      const cellDetail = formatCurrencyLang(cell.detail_line || cell.badge || "", uiLang);
                      const dataAttrs =
                        cell.state === "item" && cell.item_id
                          ? `data-mirror-item="${esc(cell.item_id)}" data-mirror-name="${esc(cellDispName)}" data-mirror-detail="${esc(cellDetail)}" data-mirror-locked="${cell.locked ? "1" : "0"}" data-mirror-qty="${cell.qty ?? 1}"`
                          : isUnk
                            ? `data-mirror-unknown="1" data-mirror-patch-key="${esc(cell.patch_key || "")}" data-mirror-thumb="${esc(cell.thumb_url || "")}" data-mirror-name="미학습 아이콘 (?)" data-mirror-detail="${esc(cell.detail_line || "클릭해 아이템을 지정하면 영구 학습됩니다")}"`
                            : cell.detail_line
                              ? `data-mirror-name="${esc(cellShort || cell.state)}" data-mirror-detail="${esc(cellDetail)}"`
                              : "";
                      const innerHtml = isUnk
                        ? `
                            ${cell.thumb_url ? `<img class="mirror-unknown-thumb" src="${esc(cell.thumb_url)}" alt="?" draggable="false" />` : `<span class="mirror-slot-label">?</span>`}
                            <span class="mirror-unknown-qbadge">?</span>
                            ${cell.qty && cell.qty > 1 ? `<span class="mirror-slot-qty mono">×${cell.qty}</span>` : ""}
                          `
                        : `
                            ${cellTag ? `<span class="mirror-slot-tag" data-no-i18n="1">${esc(cellTag)}</span>` : ""}
                            ${cell.locked ? `<span class="mirror-slot-lock" title="보관 잠금됨">🔒</span>` : ""}
                            ${cellShort ? `<span class="mirror-slot-label" data-no-i18n="1">${esc(cellShort)}</span>` : ""}
                            ${cell.qty && cell.qty > 1 ? `<span class="mirror-slot-qty mono">×${cell.qty}</span>` : ""}
                          `;
                      return `<div class="${cls}" ${styleCol} ${dataAttrs} data-cell-key="${gi}-${ci}">${innerHtml}</div>`;
                    })
                    .join("");
                  const pageMeta =
                    g.stitched_pages > 1
                      ? ` · ${g.stitched_pages}P 누적${g.last_overlap_rows > 0 ? `(겹침 ${g.last_overlap_rows}줄 제거)` : ""}`
                      : "";
                  return `
                    <div class="mirror-grid-card" data-grid-cols="${cols}" data-grid-region="${esc(g.region || `grid_${gi}`)}">
                      <div class="row-between" style="gap:6px">
                        <strong style="font-size:12px">${esc(g.region_label || g.region_ko)} (${g.cols}×${g.rows}${pageMeta})</strong>
                        <span class="muted mono" style="font-size:11px">점유 ${g.occupied_count} · 식별 ${g.identified_count}</span>
                      </div>
                      <div class="mirror-slot-grid" style="grid-template-columns: repeat(${cols}, minmax(0, 1fr))">
                        ${cellsHtml}
                      </div>
                    </div>
                  `;
                })
                .join("")}
            </div>
            ${teachDrawerHtml}
            <div class="mirror-inspector-bar" id="mirror-inspector-bar">
              <div class="muted" id="mirror-inspector-text" style="font-size:11.5px">
                아이템 셀 클릭: 상세 서랍 · <strong>? 썸네일 셀 클릭: 1클릭 영구 학습</strong> · 호버: 판정/단가/보관잠금
              </div>
              <div class="chip-row" id="mirror-inspector-actions" style="gap:6px"></div>
            </div>
          `
          : ""
      }
    </div>
  `;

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

  const PAGE_SIZE = 180;
  const curOffset = Math.max(0, Number(state.itemOffset || 0));
  const totalItemsCount = Math.max(filtered.length, Number(state.itemsTotal ?? filtered.length));
  const rangeStart = filtered.length > 0 ? curOffset + 1 : 0;
  const rangeEnd = curOffset + filtered.length;
  const hasPrevPage = curOffset > 0;
  const hasNextPage = rangeEnd < totalItemsCount;
  const hasActiveFilter = Boolean(state.itemQuery.trim() || state.itemCategory || (state.itemMacro && state.itemMacro !== "ALL"));

  const clRows = cl?.recommended?.length
    ? cl.recommended
        .slice(0, 10)
        .map(
          (c) => `
          <tr data-open-item="${esc(c.item_id)}" tabindex="0" style="cursor:pointer">
            <td><strong data-no-i18n="1">${esc(c.name || localizedItemName(c, uiLang) || c.name_ko)}</strong></td>
            <td class="mono">${c.dispose_qty ?? c.remove_qty ?? 0}개</td>
            <td class="mono">${c.keep_qty ?? c.keep_after_qty ?? 0}개</td>
            <td class="mono" style="color:var(--green); font-weight:700">+${c.slots_freed ?? c.freed_slots ?? 0}칸</td>
            <td class="mono">${colorizeCurrencyHtml(c.est_value_formatted, uiLang)}</td>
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
            <td>${c.place === "safe_pocket" ? '<span class="badge badge-ready" style="margin-right:5px">🔒 금고</span>' : ""}<span data-no-i18n="1">${esc(c.name || localizedItemName(c, uiLang) || c.name_ko)}</span></td>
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
            <button type="button" class="btn btn-primary btn-sm" id="btn-sync-commit" ${sp?.can_commit ? "" : "disabled"}>스캔 반영</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-sync-undo">스캔 되돌리기</button>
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
          <div class="muted" style="margin-bottom:8px; font-size:11.5px">자동 처분 제외: 탄약 · 회복템 · 수리/방어 도구 · 퀘스트(일퀘 포함) · 제작 재료</div>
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
        .map((it) => {
          const d = it.decision;
          const primaryName = localizedItemName(it, uiLang);
          const secondaryName =
            uiLang === "ko"
              ? it.en || ""
              : uiLang === "en"
                ? ""
                : it.en && it.en !== primaryName
                  ? it.en
                  : "";
          const futureBadge =
            d.future_quests?.length && !d.has_active_quest
              ? `<span class="badge" style="background:rgba(251,191,36,0.16); color:#FBBF24">${esc(bFut)} ×${d.future_required_total ?? "?"}</span>`
              : "";
          const profBadge = it.profession_material
            ? `<span class="badge badge-neutral" style="border-color:rgba(249,115,22,0.45); color:#FDBA74" data-no-i18n="1">${esc(bProf)} ${esc(it.profession_note || "직업")}</span>`
            : "";
          const safeBadge =
            (it.safe_pocket_qty || 0) > 0
              ? `<span class="badge badge-ready" title="사망 시에도 보존되는 금고 수량">금고 ×${it.safe_pocket_qty}</span>`
              : "";
          const fmtBestHtml = colorizeCurrencyHtml(it.best_trader_price_formatted, uiLang);
          const fmtBaseHtml = colorizeCurrencyHtml(it.base_price_formatted || it.price_formatted, uiLang);
          const fmtVpsHtml = colorizeCurrencyHtml(it.value_per_slot_formatted, uiLang);
          const slotLbl = uiLang === "en" ? "/slot" : uiLang === "zh" ? "/格" : uiLang === "ja" ? "/枠" : "칸당 ";
          const pSrc = it.price_source || (it.best_trader ? "reputation_estimate" : "catalog_base");
          const priceMain = (() => {
            if (pSrc === "recorded_quote" && it.best_trader) {
              const repSub = it.reputation_expected_price_formatted
                ? `<div class="muted" style="font-size:10.5px">평판 기준 예상가 ${colorizeCurrencyHtml(it.reputation_expected_price_formatted, uiLang)}</div>`
                : "";
              return `<div><strong>${fmtBestHtml}</strong> <span class="badge badge-essential" style="font-size:10px; padding:1px 5px">기록 매입가</span> <span class="muted" style="font-size:11px">(${esc(it.best_trader)})</span></div>${repSub}`;
            }
            if (pSrc === "reputation_estimate" && it.best_trader) {
              const recSub = it.recorded_quote_price_formatted
                ? `<div class="muted" style="font-size:10.5px">기록 매입가 ${colorizeCurrencyHtml(it.recorded_quote_price_formatted, uiLang)}${it.recorded_quote_trader ? ` (${esc(it.recorded_quote_trader)})` : ""}</div>`
                : "";
              return `<div><strong>${fmtBestHtml}</strong> <span class="badge badge-valuable" style="font-size:10px; padding:1px 5px">평판 예상가</span> <span class="muted" style="font-size:11px">(${esc(it.best_trader)})</span></div>${recSub}`;
            }
            const recSub = it.recorded_quote_price_formatted
              ? `<div class="muted" style="font-size:10.5px">기록 매입가 ${colorizeCurrencyHtml(it.recorded_quote_price_formatted, uiLang)}${it.recorded_quote_trader ? ` (${esc(it.recorded_quote_trader)})` : ""}</div>`
              : "";
            return `<div>${fmtBaseHtml} <span class="muted" style="font-size:10.5px">(기본 기준가)</span></div>${recSub}`;
          })();
          const vpsSub = it.stack > 1 && it.value_per_slot
            ? `<div class="muted" style="font-size:11px">${uiLang === "ko" ? `${esc(slotLbl)}${fmtVpsHtml}` : `${fmtVpsHtml}${esc(slotLbl)}`} (×${it.stack})</div>`
            : "";
          const isNeutralRow = !d || d.kind === "neutral" || it.tier === "neutral";
          const badgeTag = isNeutralRow ? "" : localizedBadge(it.tier || d.badge_short || d.kind, uiLang);
          const badgeText = isNeutralRow
            ? ""
            : uiLang === "ko"
              ? d.badge
              : badgeTag
                ? `${badgeTag} ${d.kind === "essential" && it.active_quest_missing > 0 ? `+${it.active_quest_missing}` : d.kind === "future" && it.future_quest_missing > 0 ? `+${it.future_quest_missing}` : ""}`.trim()
                : d.badge;
          return `
            <tr>
              <td data-open-item="${esc(it.id)}" tabindex="0" role="button" aria-label="${esc(t("stash.open_item_aria", { name: primaryName }))}" style="cursor:pointer">
                <div class="item-name-ko" data-no-i18n="1">${esc(primaryName)}</div>
                <div class="item-name-en" data-no-i18n="1">${secondaryName ? `${esc(secondaryName)} · ` : ""}${esc(it.category || "-")}</div>
              </td>
              <td>
                <div class="chip-row" style="gap:4px">
                  ${badgeText ? `<span class="badge ${badgeClass(d.kind)}">${esc(badgeText)}</span>` : `<span class="muted" style="font-size:11.5px">—</span>`}
                  ${safeBadge}
                  ${futureBadge}
                  ${profBadge}
                </div>
              </td>
              <td>
                <div class="stepper">
                  <button type="button" class="step-btn" aria-label="${esc(t("stash.step_aria.stash_dec", { name: primaryName }))}" data-step="${esc(it.id)}" data-place="stash" data-delta="-1" data-cur="${it.stash_qty ?? 0}">−</button>
                  <span class="step-val mono">${it.stash_qty ?? "—"}</span>
                  <button type="button" class="step-btn" aria-label="${esc(t("stash.step_aria.stash_inc", { name: primaryName }))}" data-step="${esc(it.id)}" data-place="stash" data-delta="1" data-cur="${it.stash_qty ?? 0}">+</button>
                </div>
              </td>
              <td>
                <div class="stepper">
                  <button type="button" class="step-btn" aria-label="${esc(t("stash.step_aria.bag_dec", { name: primaryName }))}" data-step="${esc(it.id)}" data-place="bag" data-delta="-1" data-cur="${it.bag_qty ?? 0}">−</button>
                  <span class="step-val mono">${it.bag_qty ?? "—"}</span>
                  <button type="button" class="step-btn" aria-label="${esc(t("stash.step_aria.bag_inc", { name: primaryName }))}" data-step="${esc(it.id)}" data-place="bag" data-delta="1" data-cur="${it.bag_qty ?? 0}">+</button>
                </div>
              </td>
              <td class="mono">${priceMain}${vpsSub}</td>
            </tr>
          `;
        })
        .join("")
    : `<tr><td colspan="5" class="empty-state">
        <div>조건에 맞는 아이템이 없습니다.</div>
        <div class="chip-row" style="margin-top:10px; justify-content:center; gap:8px; flex-wrap:wrap">
          ${
            hasActiveFilter
              ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-reset-item-filters">필터 초기화</button>`
              : ""
          }
          ${
            state.itemQuery.trim()
              ? `<button type="button" class="btn btn-primary btn-sm" id="btn-ai-register-missing">
                   ✦ 프로그램에 없는 아이템인가요? AI로 '${esc(state.itemQuery.trim())}' 즉시 등록하기
                 </button>`
              : ""
          }
        </div>
       </td></tr>`;

  const tr = state.triage;
  const activeTag = state.summary?.active_profile?.display_tag || t("triage.current_char");
  const hasSpRules = state.health?.game?.rules?.has_safe_pocket !== false;
  const triageReasonRows = tr
    ? [
        ...(tr.buckets?.turn_in_ready || []).map((x) =>
          t("triage.row_turn_in", {
            name: esc(x.name || localizedItemName(x, uiLang) || x.name_ko),
            bag: esc(x.bag_qty ?? 0),
            sp: esc(x.safe_pocket_qty || 0),
            reason: esc(x.reason || t("triage.default_reason_turn_in")),
          })
        ),
        ...(tr.buckets?.keep_store || []).map((x) =>
          t("triage.row_keep", {
            name: esc(x.name || localizedItemName(x, uiLang) || x.name_ko),
            bag: esc(x.bag_qty ?? 0),
            sp: esc(x.safe_pocket_qty || 0),
            reason: esc(x.reason || t("triage.default_reason_keep")),
          })
        ),
        ...(tr.buckets?.safe_sell || []).map((x) =>
          t("triage.row_sell", {
            name: esc(x.name || localizedItemName(x, uiLang) || x.name_ko),
            qty: esc(x.sellable_qty ?? x.bag_qty ?? 0),
            val: colorizeCurrencyHtml(x.est_value_formatted, uiLang),
            reason: esc(x.reason || t("triage.default_reason_sell")),
          })
        ),
        ...(tr.buckets?.verify_needed || []).map((x) =>
          t("triage.row_verify", {
            name: esc(x.name || localizedItemName(x, uiLang) || x.name_ko),
            bag: esc(x.bag_qty ?? 0),
            reason: esc(x.reason || t("triage.default_reason_verify")),
          })
        ),
      ]
    : [];
  const triageTitleText = tr
    ? hasSpRules && (tr.safe_pocket_total_units || 0) > 0
      ? t("triage.title_with_sp", {
          profile: activeTag,
          types: tr.bag_item_types,
          units: tr.bag_total_units,
          sp: tr.safe_pocket_total_units,
        })
      : t("triage.title_no_sp", {
          profile: activeTag,
          types: tr.bag_item_types,
          units: tr.bag_total_units,
        })
    : "";
  const triageSubHtml = tr
    ? hasSpRules
      ? t("triage.sub_with_sp", {
          bag: esc(tr.bag_total_units),
          sp: esc(tr.safe_pocket_total_units || 0),
          rev: colorizeCurrencyHtml(tr.safe_sell_total_formatted, uiLang),
        })
      : t("triage.sub_no_sp", {
          bag: esc(tr.bag_total_units),
          rev: colorizeCurrencyHtml(tr.safe_sell_total_formatted, uiLang),
        })
    : "";
  const triagePanel = state.triageError
    ? `
      <div class="panel" style="margin-bottom:14px; border-color: rgba(255, 96, 104, 0.4)" data-no-i18n="1">
        <div class="muted" style="color:var(--red)">${esc(t("triage.error_banner", { err: state.triageError }))}</div>
      </div>
    `
    : tr && (tr.bag_item_types > 0 || (tr.safe_pocket_total_units || 0) > 0 || tr.can_undo_raid)
      ? `
      <div class="panel" style="margin-bottom:14px; border-color: rgba(83, 242, 145, 0.28)" data-no-i18n="1">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${esc(triageTitleText)}</h2>
            <div class="muted">${triageSubHtml}</div>
          </div>
          <div class="chip-row" style="gap:6px; flex-wrap:wrap">
            ${
              (tr.safe_sell_total_value || 0) > 0
                ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-triage-record-raid" style="border-color:rgba(83,180,255,0.45); color:var(--blue)" title="${esc(t("triage.btn_draft_raid_tt"))}">${esc(t("triage.btn_draft_raid"))}</button>`
                : ""
            }
            ${
              tr.bag_item_types > 0 || (tr.safe_pocket_total_units || 0) > 0
                ? `<button type="button" class="btn btn-primary btn-sm" id="btn-triage-deposit-keep" ${state.triageBusy ? "disabled" : ""} title="${esc(t("triage.btn_deposit_keep_tt"))}">${esc(t("triage.btn_deposit_keep"))}</button>
                   <button type="button" class="btn btn-ghost btn-sm" id="btn-triage-deposit-all" ${state.triageBusy ? "disabled" : ""}>${esc(t("triage.btn_deposit_all"))}</button>
                   <button type="button" class="btn btn-ghost btn-sm" id="btn-triage-settle-died" ${state.triageBusy ? "disabled" : ""} style="border-color:rgba(255,96,104,0.42); color:var(--red)" title="${esc(t(hasSpRules ? "triage.btn_died_sp_tt" : "triage.btn_died_nosp_tt"))}">${esc(t(hasSpRules ? "triage.btn_died_sp" : "triage.btn_died_nosp"))}</button>`
                : ""
            }
            ${
              tr.can_undo_raid
                ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-triage-undo-raid" ${state.triageBusy ? "disabled" : ""} title="${esc(t("triage.btn_undo_tt"))}">${esc(t("triage.btn_undo"))}</button>`
                : ""
            }
          </div>
        </div>
        <div class="chip-row" style="gap:8px; flex-wrap:wrap; margin-bottom:8px">
          <span class="badge badge-essential">${esc(t("triage.badge_turn_in", { n: tr.counts?.turn_in_ready ?? 0 }))}</span>
          <span class="badge badge-ready">${esc(t("triage.badge_keep", { n: tr.counts?.keep_store ?? 0 }))}</span>
          <span class="badge badge-valuable">${t("triage.badge_sell", { n: esc(tr.counts?.safe_sell ?? 0), rev: colorizeCurrencyHtml(tr.safe_sell_total_formatted, uiLang) })}</span>
          <span class="badge badge-quest">${esc(t("triage.badge_verify", { n: tr.counts?.verify_needed ?? 0 }))}</span>
        </div>
        ${
          tr.scenario_forecast
            ? (() => {
                const sf = tr.scenario_forecast;
                const exQ = sf.on_extract?.newly_satisfied_quests || [];
                const riskQ = sf.on_death?.at_risk_quest_items || [];
                const spRecs = sf.move_to_safe_pocket_recommendations || [];
                return `
                  <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(240px, 1fr)); gap:8px; margin:8px 0">
                    <div style="padding:8px 10px; border-radius:8px; background:rgba(83,242,145,0.06); border:1px solid rgba(83,242,145,0.28); font-size:11.5px">
                      <div style="font-weight:700; color:var(--green); margin-bottom:4px">${esc(t("triage.extract_title"))}</div>
                      <div>${t("triage.extract_bag_val", { val: colorizeCurrencyHtml(sf.on_extract?.total_bag_value_formatted || "0", uiLang) })}</div>
                      <div class="muted" style="margin-top:2px">${
                        exQ.length
                          ? t("triage.extract_quests_hit", {
                              n: esc(exQ.length),
                              titles: exQ.slice(0, 3).map((q) => esc(q.title || q.title_ko)).join(", "),
                            })
                          : esc(t("triage.extract_quests_none"))
                      }</div>
                    </div>
                    <div style="padding:8px 10px; border-radius:8px; background:rgba(255,96,104,0.06); border:1px solid rgba(255,96,104,0.28); font-size:11.5px">
                      <div style="font-weight:700; color:var(--red); margin-bottom:4px">${esc(t("triage.death_title"))}</div>
                      <div>${
                        sf.has_safe_pocket
                          ? t("triage.death_loss_sp", {
                              loss: colorizeCurrencyHtml(sf.on_death?.bag_loss_value_formatted || "0", uiLang),
                              units: esc(sf.on_death?.bag_loss_units ?? 0),
                              sp_val: colorizeCurrencyHtml(sf.on_death?.safe_pocket_preserved_value_formatted || "0", uiLang),
                            })
                          : t("triage.death_loss_nosp", {
                              loss: colorizeCurrencyHtml(sf.on_death?.bag_loss_value_formatted || "0", uiLang),
                              units: esc(sf.on_death?.bag_loss_units ?? 0),
                            })
                      }</div>
                      <div class="muted" style="margin-top:2px">${
                        riskQ.length
                          ? t("triage.death_risk_items", {
                              n: esc(riskQ.length),
                              items: riskQ.slice(0, 3).map((r) => `${esc(r.name || localizedItemName(r, uiLang) || r.name_ko)}×${esc(r.bag_qty)}`).join(", "),
                            })
                          : esc(t("triage.death_risk_none"))
                      }</div>
                    </div>
                  </div>
                  ${
                    spRecs.length
                      ? `<div style="padding:7px 10px; margin-bottom:8px; border-radius:8px; background:rgba(56,189,248,0.08); border:1px solid rgba(56,189,248,0.32); font-size:11.5px">
                          <strong style="color:#7DD3FC">${esc(t("triage.sp_rec_title"))}</strong>
                          ${spRecs
                            .slice(0, 3)
                            .map(
                              (r) =>
                                `<span data-open-item="${esc(r.item_id)}" style="cursor:pointer; margin-left:8px; text-decoration:underline; color:${r.protects_quest ? "#53F291" : "var(--text-0)"}"><strong data-no-i18n="1">${esc(r.name || localizedItemName(r, uiLang) || r.name_ko)}×${esc(r.bag_qty)}</strong> (${colorizeCurrencyHtml(r.reason || r.reason_ko, uiLang)})</span>`
                            )
                            .join("")}
                        </div>`
                      : ""
                  }
                `;
              })()
            : ""
        }
        ${
          (tr.buckets?.turn_in_ready || []).length
            ? `<div class="muted" style="font-size:12px; color:var(--green)">${esc(
                t("triage.turn_in_list", {
                  items: (tr.buckets.turn_in_ready || [])
                    .map((x) => `${x.name || localizedItemName(x, uiLang) || x.name_ko} ×${x.bag_qty}`)
                    .join(", "),
                })
              )}</div>`
            : ""
        }
        ${
          (tr.buckets?.safe_sell || []).length
            ? `<div class="muted" style="font-size:12px; margin-top:4px">${t("triage.top_surplus_list", {
                items: (tr.buckets.safe_sell || [])
                  .slice(0, 6)
                  .map(
                    (x) =>
                      `${esc(x.name || localizedItemName(x, uiLang) || x.name_ko)} ×${esc(x.sellable_qty ?? x.bag_qty)} (${colorizeCurrencyHtml(x.est_value_formatted, uiLang)})`
                  )
                  .join(" · "),
              })}</div>`
            : ""
        }
        ${
          triageReasonRows.length
            ? `<details style="margin-top:8px; font-size:12px"><summary class="muted" style="cursor:pointer; user-select:none">${esc(t("triage.details_summary", { n: triageReasonRows.length }))}</summary><div class="muted" style="margin-top:6px; display:flex; flex-direction:column; gap:3px">${triageReasonRows.join("<br/>")}</div></details>`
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
              · 누적 순이익: <strong style="color:var(--green)">${colorizeCurrencyHtml(raSum.total_net_formatted || "—", uiLang)}</strong>
              · 평균 순이익: <span class="mono">${colorizeCurrencyHtml(raSum.avg_net_formatted || "—", uiLang)}</span>
              ${raSum.best_area ? ` · 최고 수익 지역: <strong>${esc(raSum.best_area)}</strong>` : ""}
            </div>
          </div>
        </div>
        <div class="toolbar" style="margin-bottom:10px; flex-wrap:wrap; gap:8px">
          <input id="raid-area" class="text-input" style="width:150px" placeholder="지역/맵 이름" value="${esc(raSum.best_area || state.briefing?.maps?.[0]?.name_ko || "")}" />
          <select id="raid-outcome" class="select-input" style="width:95px">
            <option value="탈출">탈출</option>
            <option value="사망">사망</option>
          </select>
          <input id="raid-rev" class="text-input mono" type="number" min="0" style="width:120px" placeholder="수익" value="${tr?.safe_sell_total_value || 0}" />
          <input id="raid-cost" class="text-input mono" type="number" min="0" style="width:128px" placeholder="소모 비용 (선택)" value="" />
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
                        <td class="mono" style="color:var(--green)">${colorizeCurrencyHtml(a.net_formatted, uiLang)}</td>
                        <td class="mono">${colorizeCurrencyHtml(a.avg_net_formatted, uiLang)}</td>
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

  const trRep = state.traderReputations;
  const traderRepBarHtml =
    trRep?.supported && Array.isArray(trRep.traders) && trRep.traders.length > 0
      ? `
      <div class="panel" style="margin-bottom:12px; padding:8px 12px">
        <div class="row-between" style="gap:8px; flex-wrap:wrap">
          <div style="display:flex; align-items:center; gap:7px; flex-wrap:wrap">
            <strong style="font-size:12.5px">⚖ 상인 평판 매입가 연동</strong>
            <span class="badge ${trRep.best_active_bonus_pct > 0 ? "badge-valuable" : "badge-neutral"} mono">
              ${
                trRep.best_active_bonus_pct > 0 && trRep.best_active_trader_label
                  ? esc(trRep.best_active_trader_label)
                  : "I단계 기본 (+0%)"
              }
            </span>
            <span class="muted" style="font-size:11px">평판 I~V단계(+0~+20%)가 인게임 호버·가방 교체·귀환 정산·창고 정리에 자동 반영됩니다</span>
          </div>
          <div class="chip-row" style="gap:6px; align-items:center; flex-wrap:wrap">
            ${trRep.traders
              .map(
                (trItem) => `
                <label style="display:inline-flex; align-items:center; gap:4px; font-size:11.5px; background:var(--bg-1); border:1px solid ${trItem.bonus_pct > 0 ? "rgba(83,180,255,0.45)" : "var(--border)"}; border-radius:6px; padding:2px 6px" title="${esc(trItem.role || "")}">
                  <span style="font-weight:600; color:${trItem.bonus_pct > 0 ? "var(--text-0)" : "var(--text-1)"}">${esc(trItem.name)}</span>
                  <select class="select-input mono" data-stash-trader-rep="${esc(trItem.id)}" style="padding:1px 4px; font-size:11px; height:22px; width:auto; border:none; background:transparent">
                    ${(trRep.reputation_ranks || [])
                      .map(
                        (rk) =>
                          `<option value="${rk.rank}" ${Number(trItem.rank) === Number(rk.rank) ? "selected" : ""}>${esc(rk.roman)}${rk.bonus_pct > 0 ? ` (+${rk.bonus_pct}%)` : ""}</option>`
                      )
                      .join("")}
                  </select>
                </label>`
              )
              .join("")}
            <select id="sel-preferred-trader" class="select-input" style="padding:2px 6px; font-size:11.5px; height:26px; width:auto" title="아이템 판매가 계산 시 기준으로 삼을 상인">
              <option value="auto" ${!trRep.preferred_trader || trRep.preferred_trader === "auto" ? "selected" : ""}>기준: 자동 최고가</option>
              ${trRep.traders
                .map(
                  (trItem) =>
                    `<option value="${esc(trItem.id)}" ${trRep.preferred_trader === trItem.id ? "selected" : ""}>기준: ${esc(trItem.name)}</option>`
                )
                .join("")}
            </select>
          </div>
        </div>
      </div>
    `
      : "";

  root.innerHTML = `
    ${mirrorPanel}
    ${triagePanel}
    ${traderRepBarHtml}
    <div class="toolbar" style="margin-bottom:12px; flex-wrap:wrap; gap:8px">
      <input id="item-search" class="text-input" style="min-width:220px; flex:1" type="search" placeholder="아이템 한글·영문 검색 (/)" value="${esc(state.itemQuery)}" />
      <select id="item-category" class="select-input" style="width:168px">
        <option value="">전체 분류</option>
        ${state.categories
          .map((c) => {
            const name = typeof c === "object" && c ? c.name : String(c);
            const cnt = typeof c === "object" && c && c.count != null ? ` (${c.count})` : "";
            return `<option value="${esc(name)}" ${state.itemCategory === name ? "selected" : ""}>${esc(name)}${esc(cnt)}</option>`;
          })
          .join("")}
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
      <div class="chip-row" style="margin-left:auto; gap:6px; align-items:center">
        ${
          hasActiveFilter
            ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-clear-filter-chip" style="padding:2px 8px; font-size:11.5px">필터 초기화</button>`
            : ""
        }
        <span class="muted mono">${filtered.length > 0 ? `${rangeStart}–${rangeEnd} / ${totalItemsCount}개` : `0 / ${totalItemsCount}개`}</span>
        ${
          hasPrevPage || hasNextPage
            ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-items-prev" ${hasPrevPage ? "" : "disabled"} aria-label="이전 페이지">◀ 이전</button>
               <button type="button" class="btn btn-ghost btn-sm" id="btn-items-next" ${hasNextPage ? "" : "disabled"} aria-label="다음 페이지">다음 ▶</button>`
            : ""
        }
      </div>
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

  root.querySelectorAll(".mirror-grid-card").forEach((card) => {
    const regionKey = card.dataset.gridRegion || "stash";
    attachCardWidthResizer(card, {
      key: `mirror_card_${regionKey}`,
      defaultPx: 558,
      minPx: 320,
      maxPx: 980,
    });
  });

  root.querySelector("#btn-mirror-toggle")?.addEventListener("click", async () => {
    try {
      const nextEnabled = !(state.mirrorBoard?.enabled !== false);
      state.mirrorBoard = await api.configureMirrorBoard({ enabled: nextEnabled });
      state.lastMirrorSeq = state.mirrorBoard?.seq ?? state.lastMirrorSeq;
      toast(nextEnabled ? "보조 모니터 인벤토리 격자 미러 보드를 켰습니다." : "보조 모니터 인벤토리 격자 미러 보드를 껐습니다.");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  const runMirrorScan = async (resetPages) => {
    state.mirrorBusy = true;
    renderView();
    try {
      const board = await api.configureMirrorBoard({ scan_now: true, reset_pages: resetPages });
      state.mirrorBoard = board;
      state.lastMirrorSeq = board?.seq ?? state.lastMirrorSeq;
      state.stashSyncPreview = await api.stashSyncPreview().catch(() => state.stashSyncPreview);
      toast(board?.message || (resetPages ? "1페이지 새로 스캔 완료" : "스크롤 이어붙이기 완료"), board?.has_snapshot ? "ok" : "err");
    } catch (err) {
      toast(err.message, "err");
    } finally {
      state.mirrorBusy = false;
      renderView();
    }
  };
  root.querySelector("#btn-mirror-scan-reset")?.addEventListener("click", () => runMirrorScan(true));
  root.querySelector("#btn-mirror-scan-append")?.addEventListener("click", () => runMirrorScan(false));
  root.querySelector("#btn-mirror-clear")?.addEventListener("click", async () => {
    try {
      state.mirrorTeachTarget = null;
      state.mirrorBoard = await api.configureMirrorBoard({ clear_mirror: true });
      state.stashSyncPreview = await api.stashSyncPreview().catch(() => null);
      toast("미러 보드 누적 스캔을 초기화했습니다.");
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-mirror-size-toggle")?.addEventListener("click", () => {
    state.mirrorCompact = !(state.mirrorCompact !== false);
    renderView();
  });
  root.querySelectorAll("[data-stash-trader-rep]").forEach((sel) => {
    sel.addEventListener("change", async () => {
      const tid = sel.getAttribute("data-stash-trader-rep");
      const rk = Number(sel.value || 1);
      if (!tid) return;
      try {
        state.traderReputations = await api.saveTraderReputations({ trader_id: tid, rank: rk });
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
  root.querySelector("#sel-preferred-trader")?.addEventListener("change", async (e) => {
    try {
      state.traderReputations = await api.saveTraderReputations({ preferred_trader: e.target.value || "auto" });
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  root.querySelector("#btn-mirror-commit-db")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncCommit({
        expected_profile_id: state.activeProfileId,
        expected_game_id: state.health?.game?.game_id || "",
        expected_revision: state.health?.db_revision || "",
      });
      toast(res.message || "누적 창고 스캔 수량을 DB에 반영했습니다.");
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  root.querySelector("#btn-stash-ai-cleanup")?.addEventListener("click", () => {
    if (openAICopilot) {
      openAICopilot("창고 여유 칸 확보하려면 퀘스트·직업·스킨 재료 빼고 제일 손해 적은 품목부터 정리표 추천해줘");
    }
  });
  root.querySelector("#btn-mirror-teach-close")?.addEventListener("click", () => {
    state.mirrorTeachTarget = null;
    renderView();
  });
  let teachSearchTimer = null;
  root.querySelector("#inp-mirror-teach-q")?.addEventListener("input", (e) => {
    const q = e.target.value || "";
    state.mirrorTeachQuery = q;
    clearTimeout(teachSearchTimer);
    if (q.trim().length < 1) {
      state.mirrorTeachMatches = [];
      const box = root.querySelector("#mirror-teach-results");
      if (box) box.innerHTML = `<span class="muted" style="font-size:11px">2글자 이상 입력하면 일치하는 카탈로그 아이템 후보가 표시됩니다.</span>`;
      return;
    }
    teachSearchTimer = setTimeout(async () => {
      try {
        const res = await api.items({ q: q.trim(), limit: 12, offset: 0 });
        state.mirrorTeachMatches = res?.items || [];
        renderView();
        const inp = root.querySelector("#inp-mirror-teach-q");
        if (inp) {
          inp.focus();
          inp.setSelectionRange(inp.value.length, inp.value.length);
        }
      } catch (_) {}
    }, 180);
  });
  root.querySelectorAll("[data-teach-pick-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const iid = btn.dataset.teachPickId;
      const pk = state.mirrorTeachTarget?.patch_key;
      if (!iid || !pk) return;
      try {
        const res = await api.teachUnknownMirrorIcon({ patch_key: pk, item_id: iid });
        state.mirrorBoard = res.mirror_board || state.mirrorBoard;
        state.stashSyncPreview = res.preview || state.stashSyncPreview;
        state.mirrorTeachTarget = null;
        state.mirrorTeachQuery = "";
        state.mirrorTeachMatches = [];
        toast(res.message || "아이콘을 영구 학습했습니다!");
        renderView();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  const inspectorText = root.querySelector("#mirror-inspector-text");
  const inspectorActions = root.querySelector("#mirror-inspector-actions");
  root.querySelectorAll(".mirror-slot-cell").forEach((cellEl) => {
    const iid = cellEl.getAttribute("data-mirror-item") || "";
    const isUnk = cellEl.getAttribute("data-mirror-unknown") === "1";
    const pkey = cellEl.getAttribute("data-mirror-patch-key") || "";
    const thumb = cellEl.getAttribute("data-mirror-thumb") || "";
    const nm = cellEl.getAttribute("data-mirror-name") || "";
    const det = cellEl.getAttribute("data-mirror-detail") || "";
    const lck = cellEl.getAttribute("data-mirror-locked") === "1";
    const qty = Number(cellEl.getAttribute("data-mirror-qty") || "1");
    if (!nm && !iid && !isUnk) return;

    cellEl.addEventListener("mouseenter", () => {
      if (!inspectorText) return;
      const qtyTxt = qty > 1 ? ` ×${qty}` : "";
      inspectorText.innerHTML = `<strong style="color:var(--text-0)">${esc(nm)}${esc(qtyTxt)}</strong> · ${colorizeCurrencyHtml(det, uiLang)}`;
      if (inspectorActions) {
        inspectorActions.innerHTML = iid
          ? `
            <button type="button" class="btn btn-ghost btn-sm" id="btn-mirror-ins-lock">
              ${lck ? "🔓 잠금 해제" : "🔒 보관 잠금"}
            </button>
            <button type="button" class="btn btn-primary btn-sm" id="btn-mirror-ins-open">상세 열기</button>
          `
          : isUnk && pkey
            ? `<button type="button" class="btn btn-primary btn-sm" id="btn-mirror-ins-teach">🧩 이 아이콘 학습하기</button>`
            : "";
        inspectorActions.querySelector("#btn-mirror-ins-open")?.addEventListener("click", () => openItemDrawer(iid));
        inspectorActions.querySelector("#btn-mirror-ins-teach")?.addEventListener("click", () => {
          state.mirrorTeachTarget = { patch_key: pkey, thumb_url: thumb };
          renderView();
          root.querySelector("#inp-mirror-teach-q")?.focus();
        });
        inspectorActions.querySelector("#btn-mirror-ins-lock")?.addEventListener("click", async () => {
          try {
            await api.updatePref(iid, { locked: !lck });
            toast(!lck ? `'${nm}' 품목을 보관 잠금(🔒)했습니다.` : `'${nm}' 보관 잠금을 해제했습니다.`);
            state.mirrorBoard = await api.mirrorBoard();
            await loadCurrentViewData();
            renderView();
          } catch (err) {
            toast(err.message, "err");
          }
        });
      }
    });
    if (iid) {
      cellEl.addEventListener("click", () => openItemDrawer(iid));
    } else if (isUnk && pkey) {
      cellEl.addEventListener("click", () => {
        state.mirrorTeachTarget = { patch_key: pkey, thumb_url: thumb };
        renderView();
        root.querySelector("#inp-mirror-teach-q")?.focus();
      });
    }
  });

  const expectedTriageProfileId = tr?.profile_id ?? state.summary?.active_profile?.profile_id ?? state.activeProfileId;
  const expectedGameId = state.health?.game?.game_id || "";
  const expectedRevision = state.health?.db_revision || "";
  const expectedTriageSig = tr?.triage_signature || "";
  // Issue a fresh unique settlement_id per distinct raid settlement click; reuse ONLY when retrying
  // the exact same failed/in-flight attempt so two separate raids with identical bag never collide!
  if (!state._pendingSettlementIds) state._pendingSettlementIds = {};
  const acquireSettlementId = (actionKey) => {
    const slotKey = `${expectedGameId}:${expectedTriageProfileId}:${actionKey}`;
    if (!state._pendingSettlementIds[slotKey]) {
      const nonce =
        typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
          ? crypto.randomUUID()
          : `${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
      state._pendingSettlementIds[slotKey] = `ui_${expectedTriageProfileId || 0}_${actionKey}_${nonce}`;
    }
    return { slotKey, settlementId: state._pendingSettlementIds[slotKey] };
  };
  const clearSettlementId = (slotKey) => {
    if (state._pendingSettlementIds) delete state._pendingSettlementIds[slotKey];
  };
  const handleTriageConflict = async (err) => {
    toast(err.message, "err");
    await loadCoreState();
    await loadCurrentViewData();
    renderView();
  };

  const resolveKnownRaidArea = () => {
    const knownMapId = state.userSelectedBriefingMap || state.briefing?.recommended_map_id || "";
    return state.briefing?.maps?.find((m) => m.map_id === knownMapId)?.name_ko || "미확인";
  };

  root.querySelector("#btn-triage-record-raid")?.addEventListener("click", async () => {
    try {
      const areaName = resolveKnownRaidArea();
      const rev = Number(tr?.safe_sell_total_value || 0);
      const res = await api.recordRaid({
        area: areaName,
        outcome: "견적",
        is_estimate_draft: true,
        revenue: rev,
        cost: null,
        dedup_key: expectedTriageSig,
        expected_profile_id: expectedTriageProfileId,
      });
      state.raidAnalytics = res.analytics;
      state.raidPanelOpen = true;
      toast(
        res.deduplicated
          ? `동일 정산 내역의 예상 수익 초안을 유지했습니다 (${areaName} · ${tr?.safe_sell_total_formatted || rev} · 생존율 통계 제외)`
          : `예상 수익 초안 저장 완료 (${areaName} · ${tr?.safe_sell_total_formatted || rev} · 탈출 반출 시 확정 반영)`
      );
      renderView();
    } catch (err) {
      await handleTriageConflict(err);
    }
  });

  const runRaidSettle = async (actionKey, payloadExtras) => {
    if (state.triageBusy) return;
    state.triageBusy = true;
    renderView();
    const { slotKey, settlementId } = acquireSettlementId(actionKey);
    try {
      const areaName = resolveKnownRaidArea();
      const res = await api.settleRaid({
        area: areaName,
        record_analytics: true,
        settlement_id: settlementId,
        expected_game_id: expectedGameId,
        expected_profile_id: expectedTriageProfileId,
        expected_revision: expectedRevision,
        expected_triage_signature: expectedTriageSig,
        ...payloadExtras,
      });
      clearSettlementId(slotKey);
      if (res.analytics) state.raidAnalytics = res.analytics;
      toast(res.message || "원정 정산을 완료했습니다.");
      await loadCoreState();
      await loadCurrentViewData();
    } catch (err) {
      // Clear pending ID on definitive conflict/validation errors; keep only for transient network retries
      if (err && /409|400|변경|프로필|게임|버전/.test(String(err.message || ""))) {
        clearSettlementId(slotKey);
      }
      await handleTriageConflict(err);
      return;
    } finally {
      state.triageBusy = false;
      renderView();
    }
  };

  root.querySelector("#btn-triage-deposit-keep")?.addEventListener("click", () =>
    runRaidSettle("extract_keep", { outcome: "탈출", deposit_keep_only: true, clear_surplus_as_sold: false })
  );
  root.querySelector("#btn-triage-deposit-all")?.addEventListener("click", () =>
    runRaidSettle("extract_all", { outcome: "탈출", deposit_keep_only: false })
  );
  root.querySelector("#btn-triage-settle-died")?.addEventListener("click", () =>
    runRaidSettle("died", { outcome: "사망" })
  );
  root.querySelector("#btn-triage-undo-raid")?.addEventListener("click", async () => {
    if (state.triageBusy) return;
    state.triageBusy = true;
    renderView();
    try {
      const res = await api.undoRaidSettlement({
        expected_game_id: expectedGameId,
        expected_profile_id: expectedTriageProfileId,
        expected_revision: expectedRevision,
        expected_raid_id: tr?.last_undoable_settlement?.raid_id ?? undefined,
        expected_settlement_id: tr?.last_undoable_settlement?.settlement_id || undefined,
      });
      if (res.analytics) state.raidAnalytics = res.analytics;
      toast(res.message || "직전 원정 정산을 되돌렸습니다.");
      await loadCoreState();
      await loadCurrentViewData();
    } catch (err) {
      await handleTriageConflict(err);
      return;
    } finally {
      state.triageBusy = false;
      renderView();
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
      const revRaw = (root.querySelector("#raid-rev")?.value || "").trim();
      const costRaw = (root.querySelector("#raid-cost")?.value || "").trim();
      const revenue = revRaw === "" ? null : Number(revRaw);
      const cost = costRaw === "" ? null : Number(costRaw);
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
    state.itemOffset = 0;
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
    state.itemOffset = 0;
    await loadCurrentViewData();
    renderView();
  });
  root.querySelectorAll("[data-macro]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.itemMacro = btn.dataset.macro;
      state.itemOffset = 0;
      await loadCurrentViewData();
      renderView();
    });
  });

  root.querySelector("#btn-cl-apply")?.addEventListener("click", async () => {
    try {
      const parseCapInt = (rawVal, min, max, label) => {
        const s = String(rawVal ?? "").trim();
        if (!s || !/^\d+$/.test(s)) {
          throw new Error(`${label} 값을 ${min}~${max} 사이의 정수로 입력하세요.`);
        }
        const n = Number(s);
        if (!Number.isInteger(n) || n < min || n > max) {
          throw new Error(`${label} 값은 ${min}~${max} 사이여야 합니다 (입력값: ${s}).`);
        }
        return n;
      };
      const cap = parseCapInt(root.querySelector("#cl-cap")?.value, 1, 2000, "창고 총 용량");
      const bcap = parseCapInt(root.querySelector("#cl-bag-cap")?.value, 1, 200, "가방 용량");
      const tgt = parseCapInt(root.querySelector("#cl-tgt")?.value, 0, 500, "목표 여유 칸");
      const obsRaw = (root.querySelector("#cl-obs")?.value || "").trim();
      if (obsRaw) {
        parseCapInt(obsRaw, 0, 2000, "화면 관측 사용 칸");
      }
      const pf = Boolean(root.querySelector("#cl-prot-future")?.checked);
      const ph = Boolean(root.querySelector("#cl-prot-high")?.checked);
      const uf = Boolean(root.querySelector("#cl-real-fp")?.checked);
      const fs = Boolean(root.querySelector("#cl-full-stack")?.checked);
      state.stashObservedUsed = obsRaw;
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
      const res = await api.stashSyncCommit({
        expected_game_id: expectedGameId,
        expected_profile_id: expectedTriageProfileId,
        expected_revision: expectedRevision,
      });
      state.stashSyncPreview = null;
      toast(res.message || "스캔 결과를 반영했습니다.");
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      await handleTriageConflict(err);
    }
  });
  root.querySelector("#btn-sync-undo")?.addEventListener("click", async () => {
    try {
      const res = await api.stashSyncUndo({
        expected_game_id: expectedGameId,
        expected_profile_id: expectedTriageProfileId,
        expected_revision: expectedRevision,
      });
      toast(res.message || "직전 창고 스캔 반영을 되돌렸습니다.");
      await loadCoreState();
      await loadCurrentViewData();
      renderView();
    } catch (err) {
      await handleTriageConflict(err);
    }
  });

  const resetAllItemFilters = async () => {
    state.itemQuery = "";
    state.itemCategory = "";
    state.itemMacro = "ALL";
    state.itemOffset = 0;
    await loadCurrentViewData();
    renderView();
  };
  root.querySelector("#btn-reset-item-filters")?.addEventListener("click", resetAllItemFilters);
  root.querySelector("#btn-clear-filter-chip")?.addEventListener("click", resetAllItemFilters);
  root.querySelector("#btn-items-prev")?.addEventListener("click", async () => {
    state.itemOffset = Math.max(0, curOffset - PAGE_SIZE);
    await loadCurrentViewData();
    renderView();
  });
  root.querySelector("#btn-items-next")?.addEventListener("click", async () => {
    if (hasNextPage) {
      state.itemOffset = curOffset + PAGE_SIZE;
      await loadCurrentViewData();
      renderView();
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
    el.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        openItemDrawer(el.dataset.openItem);
      }
    });
  });
  root.querySelectorAll("[data-step]").forEach((btn) => {
    btn.addEventListener("click", () =>
      adjustStock(btn.dataset.step, btn.dataset.place, Number(btn.dataset.delta), Number(btn.dataset.cur))
    );
  });
}
