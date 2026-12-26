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
  const mb = state.mirrorBoard;
  const mbEnabled = mb?.enabled !== false;
  const mbCounts = mb?.summary_counts || {};

  const mirrorPanel = `
    <div class="panel mirror-board-panel" style="margin-bottom:14px">
      <div class="panel-header" style="margin-bottom:${mbEnabled ? "10px" : "0"}">
        <div>
          <div class="row-between" style="justify-content:flex-start; gap:8px; flex-wrap:wrap">
            <h2 class="panel-title" style="margin:0">보조 모니터 실시간 인벤토리 격자 미러 보드</h2>
            <span class="badge ${mbEnabled ? "badge-essential" : "badge-neutral"}">
              ${mbEnabled ? "미러 보드 ON · 인게임 오버레이 OFF 상태에서도 F4/웹 스캔 공존 작동" : "미러 보드 OFF"}
            </span>
          </div>
          <div class="muted" style="margin-top:3px">
            ${
              mbEnabled
                ? mb?.has_snapshot
                  ? `${esc(mb.screen_label_ko)} · ${esc(mb.source_label_ko)} · 분석 ${mb.elapsed_ms}ms · 셀 클릭: 상세 / 우측 🔒 클릭: 즉시 보관 잠금`
                  : "게임에서 창고·무기함·가방·상자를 열거나(F6 ON 시 자동) F4 / [지금 미러 스캔]을 누르면 2D 격자가 그대로 미러링됩니다."
                : "보조 모니터 2D 슬롯 격자 미러링이 꺼져 있습니다. 우측 [미러 보드 켜기]로 언제든 활성화할 수 있습니다."
            }
          </div>
        </div>
        <div class="chip-row" style="gap:6px">
          ${
            mbEnabled
              ? `<button type="button" class="btn btn-primary btn-sm" id="btn-mirror-scan-now" ${state.mirrorBusy ? "disabled" : ""}>지금 미러 스캔</button>`
              : ""
          }
          <button type="button" class="btn btn-ghost btn-sm" id="btn-mirror-toggle">
            ${mbEnabled ? "미러 보드 끄기" : "미러 보드 켜기"}
          </button>
        </div>
      </div>
      ${
        mbEnabled && mb?.has_snapshot
          ? `
            <div class="chip-row" style="gap:6px; flex-wrap:wrap; margin-bottom:10px">
              <span class="badge badge-essential">Q!/Q? 현행 퀘스트 ${mbCounts.urgent_quest ?? 0}</span>
              <span class="badge badge-ready">🔒 보관 잠금 ${mbCounts.locked ?? 0}</span>
              <span class="badge" style="background:rgba(251,191,36,0.16); color:#FBBF24">미 미래 퀘스트 ${mbCounts.future ?? 0}</span>
              <span class="badge badge-valuable">₩ 고가 ${mbCounts.valuable ?? 0}</span>
              <span class="badge" style="background:rgba(192,132,252,0.16); color:#C084FC">스 외형 재료 ${mbCounts.cosmetic ?? 0}</span>
              <span class="badge" style="background:rgba(45,212,191,0.16); color:#2DD4BF">직 직업 재료 ${mbCounts.profession ?? 0}</span>
              ${(mbCounts.unknown ?? 0) > 0 ? `<span class="badge badge-neutral">? 미학습 ${mbCounts.unknown}</span>` : ""}
            </div>
            <div class="mirror-grids-layout">
              ${(mb.grids || [])
                .map((g, gi) => {
                  const cols = Math.max(1, Number(g.cols || 6));
                  const cellsHtml = (g.cells || [])
                    .map((cell, ci) => {
                      const cls = [
                        "mirror-slot-cell",
                        cell.is_wide ? "wide-cell" : "",
                        `cell-${cell.state || "empty"}`,
                      ]
                        .filter(Boolean)
                        .join(" ");
                      const styleCol = cell.color ? `style="--slot-color:${esc(cell.color)}"` : "";
                      const dataAttrs =
                        cell.state === "item" && cell.item_id
                          ? `data-mirror-item="${esc(cell.item_id)}" data-mirror-name="${esc(cell.name_ko)}" data-mirror-detail="${esc(cell.detail_line || cell.badge)}" data-mirror-locked="${cell.locked ? "1" : "0"}" data-mirror-qty="${cell.qty ?? 1}"`
                          : cell.detail_line
                            ? `data-mirror-name="${esc(cell.short_ko || cell.state)}" data-mirror-detail="${esc(cell.detail_line)}"`
                            : "";
                      return `
                        <div class="${cls}" ${styleCol} ${dataAttrs} data-cell-key="${gi}-${ci}">
                          ${cell.tag ? `<span class="mirror-slot-tag">${esc(cell.tag)}</span>` : ""}
                          ${cell.locked ? `<span class="mirror-slot-lock" title="보관 잠금됨">🔒</span>` : ""}
                          ${cell.short_ko ? `<span class="mirror-slot-label">${esc(cell.short_ko)}</span>` : ""}
                          ${cell.qty && cell.qty > 1 ? `<span class="mirror-slot-qty mono">×${cell.qty}</span>` : ""}
                        </div>
                      `;
                    })
                    .join("");
                  return `
                    <div class="mirror-grid-card">
                      <div class="row-between">
                        <strong style="font-size:12.5px">${esc(g.region_ko)} (${g.cols}×${g.rows})</strong>
                        <span class="muted mono" style="font-size:11.5px">점유 ${g.occupied_count}칸 · 식별 ${g.identified_count}칸</span>
                      </div>
                      <div class="mirror-slot-grid" style="grid-template-columns: repeat(${cols}, minmax(0, 1fr))">
                        ${cellsHtml}
                      </div>
                    </div>
                  `;
                })
                .join("")}
            </div>
            <div class="mirror-inspector-bar" id="mirror-inspector-bar">
              <div class="muted" id="mirror-inspector-text" style="font-size:12px">
                격자 슬롯에 마우스를 올리면 판정 사유와 단가를 표시하고, 클릭하면 아이템 상세 서랍을 엽니다.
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
            <td><strong>${esc(c.name_ko)}</strong></td>
            <td class="mono">${c.dispose_qty ?? c.remove_qty ?? 0}개</td>
            <td class="mono">${c.keep_qty ?? c.keep_after_qty ?? 0}개</td>
            <td class="mono" style="color:var(--green); font-weight:700">+${c.slots_freed ?? c.freed_slots ?? 0}칸</td>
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
            <td>${c.place === "safe_pocket" ? '<span class="badge badge-ready" style="margin-right:5px">🔒 금고</span>' : ""}${esc(c.name_ko)}</td>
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
          const futureBadge =
            d.future_quests?.length && !d.has_active_quest
              ? `<span class="badge" style="background:rgba(251,191,36,0.16); color:#FBBF24">미래 ×${d.future_required_total ?? "?"}</span>`
              : "";
          const profBadge = it.profession_material
            ? `<span class="badge badge-neutral" style="border-color:rgba(249,115,22,0.45); color:#FDBA74">${esc(it.profession_note || "직업 재료")}</span>`
            : "";
          const safeBadge =
            (it.safe_pocket_qty || 0) > 0
              ? `<span class="badge badge-ready" title="사망 시에도 보존되는 금고 수량">금고 ×${it.safe_pocket_qty}</span>`
              : "";
          const priceMain = it.best_trader
            ? `<div><strong>${esc(it.best_trader_price_formatted)}</strong> <span class="muted" style="font-size:11px">(${esc(it.best_trader)})</span></div>`
            : `<div>${esc(it.price_formatted)}</div>`;
          const vpsSub = it.stack > 1 && it.value_per_slot
            ? `<div class="muted" style="font-size:11px">칸당 ${esc(it.value_per_slot_formatted)} (×${it.stack})</div>`
            : "";
          return `
            <tr>
              <td data-open-item="${esc(it.id)}" tabindex="0" role="button" aria-label="${esc(it.ko)} 상세 설정 열기" style="cursor:pointer">
                <div class="item-name-ko">${esc(it.ko)}</div>
                <div class="item-name-en">${esc(it.en)} · ${esc(it.category || "-")}</div>
              </td>
              <td>
                <div class="chip-row" style="gap:4px">
                  <span class="badge ${badgeClass(d.kind)}">${esc(d.badge)}</span>
                  ${safeBadge}
                  ${futureBadge}
                  ${profBadge}
                </div>
              </td>
              <td>
                <div class="stepper">
                  <button type="button" class="step-btn" aria-label="${esc(it.ko)} 창고 1개 감소" data-step="${esc(it.id)}" data-place="stash" data-delta="-1" data-cur="${it.stash_qty ?? 0}">−</button>
                  <span class="step-val mono">${it.stash_qty ?? "—"}</span>
                  <button type="button" class="step-btn" aria-label="${esc(it.ko)} 창고 1개 추가" data-step="${esc(it.id)}" data-place="stash" data-delta="1" data-cur="${it.stash_qty ?? 0}">+</button>
                </div>
              </td>
              <td>
                <div class="stepper">
                  <button type="button" class="step-btn" aria-label="${esc(it.ko)} 가방 1개 감소" data-step="${esc(it.id)}" data-place="bag" data-delta="-1" data-cur="${it.bag_qty ?? 0}">−</button>
                  <span class="step-val mono">${it.bag_qty ?? "—"}</span>
                  <button type="button" class="step-btn" aria-label="${esc(it.ko)} 가방 1개 추가" data-step="${esc(it.id)}" data-place="bag" data-delta="1" data-cur="${it.bag_qty ?? 0}">+</button>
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
  const activeTag = state.summary?.active_profile?.display_tag || "현재 캐릭터";
  const triageReasonRows = tr
    ? [
        ...(tr.buckets?.turn_in_ready || []).map((x) => `• [제출 가능] ${esc(x.name_ko)} (가방 ${x.bag_qty} / 금고 ${x.safe_pocket_qty || 0}) — ${esc(x.reason || "탈출 성공 시 제출 가능")}`),
        ...(tr.buckets?.keep_store || []).map((x) => `• [보존 대상] ${esc(x.name_ko)} (가방 ${x.bag_qty} / 금고 ${x.safe_pocket_qty || 0}) — ${esc(x.reason || "목표·의뢰 보존")}`),
        ...(tr.buckets?.safe_sell || []).map((x) => `• [잉여 판매] ${esc(x.name_ko)} ×${x.sellable_qty ?? x.bag_qty} (${esc(x.est_value_formatted)}) — ${esc(x.reason || "보존 수량 충족 후 잉여")}`),
        ...(tr.buckets?.verify_needed || []).map((x) => `• [판단 보류] ${esc(x.name_ko)} (가방 ${x.bag_qty}) — ${esc(x.reason || "수량·시세 확인 필요")}`),
      ]
    : [];
  const triagePanel = state.triageError
    ? `
      <div class="panel" style="margin-bottom:14px; border-color: rgba(255, 96, 104, 0.4)">
        <div class="muted" style="color:var(--red)">⚠ 귀환 정산 계산 중 오류가 발생했습니다: ${esc(state.triageError)} (확인 전 자동 처분을 보류합니다)</div>
      </div>
    `
    : tr && (tr.bag_item_types > 0 || (tr.safe_pocket_total_units || 0) > 0 || tr.can_undo_raid)
      ? `
      <div class="panel" style="margin-bottom:14px; border-color: rgba(83, 242, 145, 0.28)">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">귀환 정산 (${esc(activeTag)} · 가방 ${tr.bag_item_types}종 / ${tr.bag_total_units}개${state.health?.game?.rules?.has_safe_pocket !== false && (tr.safe_pocket_total_units || 0) > 0 ? ` · 금고 보호 ${tr.safe_pocket_total_units}개` : ""})</h2>
            <div class="muted">${
              state.health?.game?.rules?.has_safe_pocket !== false
                ? `사망 시 일반 가방 <strong>${tr.bag_total_units}개 손실</strong> · 금고 <strong style="color:var(--green)">${tr.safe_pocket_total_units || 0}개 보존</strong> | `
                : `사망 시 가방 <strong>${tr.bag_total_units}개 손실</strong> | `
            }목표·의뢰 보존 후 판매 가능 잉여 예상 수익: <strong style="color:var(--blue)">${esc(tr.safe_sell_total_formatted)}</strong></div>
          </div>
          <div class="chip-row" style="gap:6px; flex-wrap:wrap">
            ${
              (tr.safe_sell_total_value || 0) > 0
                ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-triage-record-raid" style="border-color:rgba(83,180,255,0.45); color:var(--blue)" title="생존율 통계에 산입하지 않고 원정 예상 수익 초안으로만 임시 보관합니다">₩ 예상 수익 초안 저장</button>`
                : ""
            }
            ${
              tr.bag_item_types > 0 || (tr.safe_pocket_total_units || 0) > 0
                ? `<button type="button" class="btn btn-primary btn-sm" id="btn-triage-deposit-keep" ${state.triageBusy ? "disabled" : ""} title="보호·의뢰 수량만 창고로 반출하고, 판매 가능 잉여는 가방에 남깁니다">탈출 · 보관품만 창고 반출</button>
                   <button type="button" class="btn btn-ghost btn-sm" id="btn-triage-deposit-all" ${state.triageBusy ? "disabled" : ""}>탈출 · 전체 반출</button>
                   <button type="button" class="btn btn-ghost btn-sm" id="btn-triage-settle-died" ${state.triageBusy ? "disabled" : ""} style="border-color:rgba(255,96,104,0.42); color:var(--red)" title="${
                     state.health?.game?.rules?.has_safe_pocket !== false
                       ? "일반 가방은 손실 처리하고 금고 보호품만 보존합니다 (직전 정산 되돌리기 가능)"
                       : "일반 가방을 손실 처리합니다 (직전 정산 되돌리기 가능)"
                   }">${state.health?.game?.rules?.has_safe_pocket !== false ? "사망 · 금고만 보존" : "사망 · 가방 손실 정산"}</button>`
                : ""
            }
            ${
              tr.can_undo_raid
                ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-triage-undo-raid" ${state.triageBusy ? "disabled" : ""} title="직전 원정 정산(창고·가방·금고·원정 통계)을 한 번에 되돌립니다">↩ 원정 정산 되돌리기</button>`
                : ""
            }
          </div>
        </div>
        <div class="chip-row" style="gap:8px; flex-wrap:wrap; margin-bottom:8px">
          <span class="badge badge-essential">탈출 시 제출 가능 ${tr.counts?.turn_in_ready ?? 0}</span>
          <span class="badge badge-ready">목표·의뢰 보존 ${tr.counts?.keep_store ?? 0}</span>
          <span class="badge badge-valuable">판매 가능 잉여 ${tr.counts?.safe_sell ?? 0} (${esc(tr.safe_sell_total_formatted)})</span>
          <span class="badge badge-quest">판단 보류 (확인 필요) ${tr.counts?.verify_needed ?? 0}</span>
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
                      <div style="font-weight:700; color:var(--green); margin-bottom:4px">✓ 탈출 성공 시 예측</div>
                      <div>가방 총 가치: <strong class="mono">${esc(sf.on_extract?.total_bag_value_formatted || "0")}</strong></div>
                      <div class="muted" style="margin-top:2px">${
                        exQ.length
                          ? `새로 충족될 의뢰 <strong style="color:var(--green)">${exQ.length}건</strong>: ${exQ.slice(0, 3).map((q) => esc(q.title_ko)).join(", ")}`
                          : "추가 충족되는 진행 의뢰 없음"
                      }</div>
                    </div>
                    <div style="padding:8px 10px; border-radius:8px; background:rgba(255,96,104,0.06); border:1px solid rgba(255,96,104,0.28); font-size:11.5px">
                      <div style="font-weight:700; color:var(--red); margin-bottom:4px">⚠ 지금 사망 시 손실 위험</div>
                      <div>가방 손실: <strong class="mono" style="color:var(--red)">-${esc(sf.on_death?.bag_loss_value_formatted || "0")}</strong> (${sf.on_death?.bag_loss_units ?? 0}개)${
                        sf.has_safe_pocket
                          ? ` · 금고 보존 <strong style="color:var(--green)">${esc(sf.on_death?.safe_pocket_preserved_value_formatted || "0")}</strong>`
                          : ""
                      }</div>
                      <div class="muted" style="margin-top:2px">${
                        riskQ.length
                          ? `위험 노출 핵심품 <strong style="color:#FBBF24">${riskQ.length}종</strong>: ${riskQ.slice(0, 3).map((r) => `${esc(r.name_ko)}×${r.bag_qty}`).join(", ")}`
                          : "사망 시 소실되는 의뢰·잠금 핵심품 없음"
                      }</div>
                    </div>
                  </div>
                  ${
                    spRecs.length
                      ? `<div style="padding:7px 10px; margin-bottom:8px; border-radius:8px; background:rgba(56,189,248,0.08); border:1px solid rgba(56,189,248,0.32); font-size:11.5px">
                          <strong style="color:#7DD3FC">🔒 금고 이동 최우선 추천:</strong>
                          ${spRecs
                            .slice(0, 3)
                            .map(
                              (r) =>
                                `<span data-open-item="${esc(r.item_id)}" style="cursor:pointer; margin-left:8px; text-decoration:underline; color:${r.protects_quest ? "#53F291" : "var(--text-0)"}"><strong>${esc(r.name_ko)}×${r.bag_qty}</strong> (${esc(r.reason_ko)})</span>`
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
            ? `<div class="muted" style="font-size:12px; color:var(--green)">✓ 탈출 시 제출 가능: ${(tr.buckets.turn_in_ready || [])
                .map((x) => `${esc(x.name_ko)} ×${x.bag_qty}`)
                .join(", ")}</div>`
            : ""
        }
        ${
          (tr.buckets?.safe_sell || []).length
            ? `<div class="muted" style="font-size:12px; margin-top:4px">₩ 판매 가능 잉여 상위: ${(tr.buckets.safe_sell || [])
                .slice(0, 6)
                .map((x) => `${esc(x.name_ko)} ×${x.sellable_qty ?? x.bag_qty} (${esc(x.est_value_formatted)})`)
                .join(" · ")}</div>`
            : ""
        }
        ${
          triageReasonRows.length
            ? `<details style="margin-top:8px; font-size:12px"><summary class="muted" style="cursor:pointer; user-select:none">정산 분류 근거 펼쳐 보기 (${triageReasonRows.length}건)</summary><div class="muted" style="margin-top:6px; display:flex; flex-direction:column; gap:3px">${triageReasonRows.join("<br/>")}</div></details>`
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
    ${mirrorPanel}
    ${triagePanel}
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
  root.querySelector("#btn-mirror-scan-now")?.addEventListener("click", async () => {
    state.mirrorBusy = true;
    renderView();
    try {
      const board = await api.configureMirrorBoard({ scan_now: true });
      state.mirrorBoard = board;
      state.lastMirrorSeq = board?.seq ?? state.lastMirrorSeq;
      toast(board?.message || "인벤토리 격자 미러 보드를 갱신했습니다.", board?.has_snapshot ? "ok" : "err");
    } catch (err) {
      toast(err.message, "err");
    } finally {
      state.mirrorBusy = false;
      renderView();
    }
  });

  const inspectorText = root.querySelector("#mirror-inspector-text");
  const inspectorActions = root.querySelector("#mirror-inspector-actions");
  root.querySelectorAll(".mirror-slot-cell").forEach((cellEl) => {
    const iid = cellEl.getAttribute("data-mirror-item") || "";
    const nm = cellEl.getAttribute("data-mirror-name") || "";
    const det = cellEl.getAttribute("data-mirror-detail") || "";
    const lck = cellEl.getAttribute("data-mirror-locked") === "1";
    const qty = Number(cellEl.getAttribute("data-mirror-qty") || "1");
    if (!nm && !iid) return;

    cellEl.addEventListener("mouseenter", () => {
      if (!inspectorText) return;
      const qtyTxt = qty > 1 ? ` ×${qty}` : "";
      inspectorText.innerHTML = `<strong style="color:var(--text-0)">${esc(nm)}${esc(qtyTxt)}</strong> · ${esc(det)}`;
      if (inspectorActions) {
        inspectorActions.innerHTML = iid
          ? `
            <button type="button" class="btn btn-ghost btn-sm" id="btn-mirror-ins-lock">
              ${lck ? "🔓 잠금 해제" : "🔒 보관 잠금"}
            </button>
            <button type="button" class="btn btn-primary btn-sm" id="btn-mirror-ins-open">상세 열기</button>
          `
          : "";
        inspectorActions.querySelector("#btn-mirror-ins-open")?.addEventListener("click", () => openItemDrawer(iid));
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
