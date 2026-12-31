// Settings, Overlay Controls, Preflight, Multi-Game Pack & Translation Rollback Drawer (`v2.0.0`).
// Extracted from `web_ui/app.js` for clean domain modularization.

import { api } from "./api.js";
import {
  SUPPORTED_LANGS,
  colorizeCurrencyHtml,
  formatCurrencyAmountHtml,
  getLang,
  t,
  translateDomTree,
} from "./i18n.js";
import { isDeveloperMode, resetAllSavedLayouts, setDeveloperMode } from "./layout_resizer.js";

export async function renderSettingsDrawer({
  state,
  esc,
  toast,
  closeDrawer,
  loadCoreState,
  loadCurrentViewData,
  renderView,
  openGameHub,
  switchUiLanguage,
  openFeedback,
}) {
  const devMode = isDeveloperMode();
  state.drawerMode = "settings";
  document.getElementById("drawer-backdrop").classList.remove("hidden");
  document.getElementById("item-drawer").classList.remove("hidden");
  document.getElementById("drawer-kicker").textContent = devMode ? "SETTINGS · DEVELOPER MODE" : "SETTINGS";
  document.getElementById("drawer-title").textContent = devMode ? "설정 · 개발자 모드" : "설정";
  document.getElementById("drawer-body").innerHTML = `<div class="empty-state">설정을 불러오는 중...</div>`;

  const reopenSelf = () =>
    renderSettingsDrawer({
      state,
      esc,
      toast,
      closeDrawer,
      loadCoreState,
      loadCurrentViewData,
      renderView,
      openGameHub,
      switchUiLanguage,
      openFeedback,
    });

  try {
    const [ov, samp, preflight, games, transHist, onboard, hudDiag] = await Promise.all([
      api.overlaySettings(),
      api.samples().catch(() => null),
      api.preflight().catch(() => null),
      api.games().catch(() => null),
      api.translationHistory().catch(() => null),
      api.onboardingStatus(false).catch(() => null),
      api.hudDiagnostics().catch(() => null),
    ]);
    state.overlaySettings = ov;
    state.samples = samp;
    state.preflight = preflight;
    state.gamePacks = games;
    state.translationHistory = transHist;

    const overlayAllowed = state.health?.game?.overlay_permitted !== false;
    const hasCharacters = state.health?.game?.rules?.has_characters !== false;
    const sampleCount = samp?.total ?? 0;
    const pfRows = (preflight?.checks || [])
      .map((c) => {
        const cls = c.status === "ok" ? "badge-essential" : c.status === "warn" ? "badge-valuable" : "badge-quest";
        const lbl = c.status === "ok" ? "정상" : c.status === "warn" ? "참고" : "오류";
        return `
          <div style="display:flex; flex-direction:column; gap:2px; padding:6px 8px; border:1px solid var(--border); border-radius:8px">
            <div class="row-between">
              <strong style="font-size:12px">${esc(c.label)}</strong>
              <span class="badge ${cls}">${lbl}</span>
            </div>
            <div class="muted" style="font-size:11.5px">${esc(c.detail)}</div>
            ${c.action_hint ? `<div style="font-size:11px; color:var(--accent)">→ ${esc(c.action_hint)}</div>` : ""}
          </div>
        `;
      })
      .join("");

    const launcherCfg = games?.launcher_config || {
      active_game_id: games?.active_game_id || "hunger",
      start_minimized_to_tray: false,
      skip_hub_on_startup: false,
    };
    const packRows = (games?.packs || [])
      .map((p) => {
        const isNextDefault = launcherCfg.active_game_id === p.game_id;
        const actionBtn = p.is_template
          ? `<span class="badge badge-neutral">템플릿</span>`
          : isNextDefault
            ? `<span class="badge badge-essential">${p.is_active ? "현재 활성" : "다음 실행 적용"}</span>`
            : `<button type="button" class="btn btn-ghost btn-sm" data-select-game="${esc(p.game_id)}">전환 선택</button>`;
        return `<div class="row-between muted mono" style="font-size:11.5px; padding:4px 0">
          <span>${esc(p.display_name)} (${esc(p.game_id)})</span>
          <span>${actionBtn}</span>
        </div>`;
      })
      .join("");

    const tBatches = transHist?.batches || [];
    const transRows = tBatches.length
      ? tBatches
          .map((b) => {
            const previews = (b.sample_changes || [])
              .slice(0, 4)
              .map((s) => `${esc(s.old)} → <strong style="color:var(--text-0)">${esc(s.new)}</strong>`)
              .join(" · ");
            const actBtn = b.is_latest
              ? `<button type="button" class="btn btn-ghost btn-sm" data-trans-rollback="undo_latest">이 패치 취소</button>`
              : `<button type="button" class="btn btn-ghost btn-sm" data-trans-rollback="restore_to" data-trans-sha="${esc(b.sha)}">이 시점으로 복원</button>`;
            return `
              <div style="display:flex; flex-direction:column; gap:4px; padding:8px; border:1px solid var(--border); border-radius:8px">
                <div class="row-between">
                  <span class="mono" style="font-size:11.5px">
                    <strong>#${esc(b.short_sha)}</strong> · ${b.changed_count}종 변경
                    ${b.is_current ? '<span class="badge badge-essential" style="margin-left:4px">현재</span>' : ""}
                  </span>
                  ${actBtn}
                </div>
                <div class="muted" style="font-size:11px">${esc(b.imported_at || "-")}</div>
                ${previews ? `<div class="muted" style="font-size:11px">${previews}</div>` : ""}
              </div>
            `;
          })
          .join("")
      : `<div class="muted" style="font-size:11.5px">기록된 한글패치 변경 이력이 없습니다 (원본 카탈로그 명칭 사용 중).</div>`;

    const curLang = getLang();
    const curPreset = ov.ux_preset || "smart";
    const sampleUnitHtml = formatCurrencyAmountHtml(120, curLang);
    const sampleStackHtml = formatCurrencyAmountHtml(600, curLang);
    const sampleDeltaHtml = formatCurrencyAmountHtml(85, curLang);
    const renderPresetPreviewHtml = (presetKey) => {
      if (presetKey === "minimal") {
        return `
          <div style="display:flex; align-items:center; gap:12px; padding:8px 10px; border-radius:4px; background:#181713; border:1px solid #4A4337; font-size:11.5px">
            <div style="position:relative; width:40px; height:40px; border-radius:3px; background:#23201A; border:1px solid rgba(152,149,140,0.28); display:grid; place-items:center; color:#B8B0A0; font-size:10px">
              <span style="position:absolute; top:2px; left:2px; width:9px; height:9px; border-top:2px solid #91C99B; border-left:2px solid #91C99B"></span>
              밀가루
            </div>
            <div style="padding:4px 9px; border-radius:3px; background:#181713; border:1px solid #91C99B; color:#91C99B; font-weight:700">
              ● 획득 +2 필요 · 보유 4/6 · ${sampleUnitHtml}
            </div>
          </div>`;
      }
      if (presetKey === "detailed") {
        return `
          <div style="display:flex; align-items:center; gap:12px; padding:8px 10px; border-radius:4px; background:#181713; border:1px solid #4A4337; font-size:11px">
            <div style="position:relative; width:42px; height:42px; border-radius:3px; background:#23201A; border:2px solid #91C99B; display:grid; place-items:center; color:#E8E2D4; font-size:10px">
              <span style="position:absolute; top:2px; left:2px; padding:0 3px; font-size:8.5px; background:#181713; color:#91C99B; border:1px solid #91C99B">Q!</span>
              밀가루
            </div>
            <div style="padding:6px 9px; border-radius:3px; background:#181713; border:1px solid #91C99B; line-height:1.35">
              <div style="color:#91C99B; font-weight:700">[Q!] 밀가루 · 필수 획득 (+2개 부족)</div>
              <div style="color:#B8B0A0">단가 ${sampleUnitHtml} · 칸당 ${sampleStackHtml}(×5) · [추후 +3]</div>
              <div style="color:#B8B0A0">창고 3개 · 가방 1개 · 진행 퀘스트 요구품</div>
            </div>
          </div>`;
      }
      return `
        <div style="display:flex; align-items:center; gap:10px; padding:8px 10px; border-radius:4px; background:#181713; border:1px solid #4A4337; font-size:11.5px; flex-wrap:wrap">
          <div style="position:relative; width:40px; height:40px; border-radius:3px; background:#23201A; border:2px solid #91C99B; display:grid; place-items:center; color:#E8E2D4; font-size:10px" title="획득 대상">
            밀가루
          </div>
          <span class="muted" style="font-size:11px">⇄</span>
          <div style="position:relative; width:40px; height:40px; border-radius:3px; background:#23201A; border:2px solid #D99559; display:grid; place-items:center; color:#B8B0A0; font-size:10px" title="가방 포화 시 교체 후보 1칸만 강조">
            <span style="position:absolute; top:1px; left:2px; font-size:9px; color:#D99559">⇄</span>
            낡은천
          </div>
          <div style="padding:4px 9px; border-radius:3px; background:#181713; border:1px solid #D99559; line-height:1.35">
            <div style="color:#91C99B; font-weight:700">● 획득 +2 필요 · ${sampleUnitHtml}</div>
            <div style="color:#D99559; font-weight:700">⇄ 교체 → 낡은 천 · +${sampleDeltaHtml}</div>
          </div>
        </div>`;
    };

    document.getElementById("drawer-body").innerHTML = `
      <div class="settings-section" style="border-color:var(--border-strong)">
        <div class="row-between" style="margin-bottom:6px">
          <h3 style="margin:0">🌐 ${esc(t("settings.lang_section"))}</h3>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-set-open-feedback" style="border-color:var(--border-strong); color:var(--accent)">${esc(t("brief.feedback_btn"))}</button>
        </div>
        <div class="muted" style="font-size:11.5px; margin-bottom:8px">${esc(t("settings.lang_desc"))}</div>
        <div class="chip-row" style="gap:6px; flex-wrap:wrap">
          ${SUPPORTED_LANGS.map((lg) => {
            const act = curLang === lg.code;
            return `<button type="button" class="chip ${act ? "active" : ""}" data-set-lang="${lg.code}" data-no-i18n="1" style="${act ? "border-color:var(--green); color:var(--green); font-weight:700" : ""}">${esc(lg.native)}</button>`;
          }).join("")}
        </div>
      </div>

      <div class="settings-section">
        <div class="row-between">
          <h3 style="margin:0">인게임 오버레이 설정</h3>
          <span class="badge ${overlayAllowed ? "badge-essential" : "badge-quest"}">
            ${overlayAllowed ? "오버레이 허용 팩" : "보조 모니터 전용 팩"}
          </span>
        </div>
        ${
          !overlayAllowed
            ? `<div class="muted" style="font-size:11.5px; color:var(--amber); margin:6px 0">
                현재 게임 팩(${esc(state.health?.game?.display_name || "")})은 커널 안티치트 보호를 위해 인게임 오버레이·화면 캡처가 자동 차단되어 있습니다.
              </div>`
            : ""
        }

        <div style="margin:10px 0 12px 0; padding:10px; border:1px solid var(--border-strong); border-radius:6px; background:rgba(24,23,19,0.65)">
          <div class="row-between" style="margin-bottom:6px">
            <strong style="font-size:12.5px">오버레이 정보량 프리셋 (1클릭 적용)</strong>
            <span class="muted" style="font-size:11px">개별 옵션 세부 조정 가능</span>
          </div>
          <div class="chip-row" style="gap:6px; flex-wrap:wrap; margin-bottom:8px">
            ${[
              { key: "minimal", label: "미니멀 (숙련자 · 1줄)" },
              { key: "smart", label: "스마트 (권장 · 상황별 자동)" },
              { key: "detailed", label: "상세 (전체 분류 · 4~5줄)" },
            ]
              .map(
                (p) =>
                  `<button type="button" class="chip ${curPreset === p.key ? "active" : ""}" data-apply-ux-preset="${p.key}" style="${curPreset === p.key ? "border-color:var(--green); color:var(--green); font-weight:700" : ""}">${esc(p.label)}</button>`
              )
              .join("")}
          </div>
          <div id="ux-preset-preview-box">${renderPresetPreviewHtml(curPreset)}</div>
        </div>

        <label class="field-label" style="display:block; margin-bottom:10px">
          아이템 호버 카드 정보량
          <select id="set-hover-density" class="select-input" style="margin-top:4px; width:100%">
            ${[
              { key: "minimal", label: "초소형 1줄 칩 (결론·가격만 표시)" },
              { key: "smart", label: "스마트 1~2줄 칩 (상황별 결론 + 가방 교체 · 권장)" },
              { key: "detailed", label: "상세 4~5줄 카드 (전체 퀘스트·재고·상인 상시 표시)" },
            ]
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${(ov.hover_density || "smart") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <label class="field-label" style="display:block; margin-bottom:10px">
          상세 분석 펼치기 홀드 키 (누르고 있는 동안에만 전체 4~5줄 상세 카드 표시)
          <select id="set-detail-hold-key" class="select-input" style="margin-top:4px; width:100%">
            ${(ov.detail_hold_key_options || [
              { key: "alt", label: "Alt 누르는 동안 상세 카드 펼치기 (권장)" },
              { key: "shift", label: "Shift 누르는 동안 상세 카드 펼치기" },
              { key: "ctrl", label: "Ctrl 누르는 동안 상세 카드 펼치기" },
              { key: "v", label: "V 누르는 동안 상세 카드 펼치기" },
              { key: "off", label: "사용 안 함" },
            ])
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${(ov.detail_hold_key || "alt") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <label class="field-label" style="display:block; margin-bottom:10px">
          슬롯 강조 표시 방식 (아이템 고유 등급 색상 보호)
          <select id="set-slot-display-mode" class="select-input" style="margin-top:4px; width:100%">
            ${[
              { key: "context", label: "행동 중심 좌상단 모서리 마커 (필수 획득·잠금·주의만 · 권장)" },
              { key: "minimal", label: "최소 모서리 마커 (진행 퀘스트 부족·잠금만)" },
              { key: "detailed", label: "전체 분류 사각 프레임 (Q!·미·₩·스·직 전체 표시)" },
            ]
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${(ov.slot_display_mode || "context") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:8px">
          <input id="set-focus-mode" type="checkbox" ${ov.focus_mode_enabled !== false ? "checked" : ""} />
          <span><strong>가방 포화(100%) Focus Mode</strong> (외부 아이템 호버 시 배경 마커를 숨기고 획득 대상 1칸 + 교체 후보 1칸만 집중 강조)</span>
        </label>

        <div style="display:flex; gap:14px; flex-wrap:wrap; margin:0 0 12px 18px; font-size:12px">
          <label style="display:flex; align-items:center; gap:6px; cursor:pointer">
            <input id="set-track-prof-slots" type="checkbox" ${ov.track_prof_slots ? "checked" : ""} />
            <span>장착 직업 재료도 슬롯 모서리 강조</span>
          </label>
          <label style="display:flex; align-items:center; gap:6px; cursor:pointer">
            <input id="set-track-cosmetic-slots" type="checkbox" ${ov.track_cosmetic_slots ? "checked" : ""} />
            <span>외형 재료도 슬롯 모서리 강조</span>
          </label>
        </div>

        <label class="field-label" style="display:block; margin:10px 0">
          <span class="row-between">
            <span>고가 판단 기준 (${esc(state.health?.game?.currency_symbol || "단위")}/개 · 호버 시 표시)</span>
            <span id="set-high-price-preview" class="mono">${formatCurrencyAmountHtml(ov.high_price, curLang)}</span>
          </span>
          <input id="set-high-price" class="text-input mono" type="number" min="1" value="${ov.high_price}" style="margin-top:4px; width:100%" />
        </label>

        <div style="margin-bottom:12px">
          <div class="row-between">
            <span class="field-label">상세 모드 미래 퀘스트 불투명도</span>
            <span class="mono" id="set-alpha-val" style="color:var(--amber); font-weight:700">${ov.future_alpha_pct}%</span>
          </div>
          <div class="range-row" style="margin-top:4px">
            <input id="set-alpha" type="range" min="10" max="100" step="5" value="${ov.future_alpha_pct}" />
          </div>
        </div>

        <label class="field-label" style="display:block; margin-bottom:12px">
          오버레이 패널 색상 스킨 (정보량과 독립)
          <select id="set-hover-skin" class="select-input" style="margin-top:4px; width:100%">
            ${(ov.hover_skin_options || [
              { key: "parchment", label: "게임 네이티브 다크 양피지 (#181713 · 권장)" },
              { key: "glass", label: "저채도 반투명 슬레이트" },
              { key: "tactical", label: "고대비 다크 차콜" },
            ])
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${(ov.hover_skin || "parchment") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <div style="margin-bottom:12px">
          <div class="row-between">
            <span class="field-label">숙련(<kbd>[</kbd>) 오버레이 불투명도 (우측 강화 버튼 비침범)</span>
            <span class="mono" id="set-mastery-alpha-val" style="color:#2DD4BF; font-weight:700">${ov.mastery_alpha_pct ?? 74}%</span>
          </div>
          <div class="range-row" style="margin-top:4px">
            <input id="set-mastery-alpha" type="range" min="35" max="95" step="5" value="${ov.mastery_alpha_pct ?? 74}" />
          </div>
        </div>

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:10px">
          <input id="set-capture-visible" type="checkbox" ${ov.capture_visible ? "checked" : ""} />
          <span><strong>녹화·화면공유(OBS/Windows 녹화)에 오버레이 표시</strong> <span class="muted" style="font-size:11px">(기본 OFF = 슬롯·호버·지도·성장 캡처 숨김 / 상단 방향 HUD는 회전 프레임 보호용 직접 합성 유지)</span></span>
        </label>

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:12px">
          <input id="set-prot-prof" type="checkbox" ${ov.protect_prof_mats ? "checked" : ""} />
          <span><strong>내 직업 제작 재료 자동 보호</strong> (창고 정리·처분 후보 제외)</span>
        </label>

        <label class="field-label" style="display:block; margin-bottom:12px">
          6방향 라디얼 휠 트리거 키 (클릭 없이 누르고 방향→떼기 · 마우스 측면 버튼 지원)
          <select id="set-radial-key" class="select-input" style="margin-top:4px; width:100%">
            ${(ov.radial_key_options || [])
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${ov.radial_key === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:8px">
          <input id="set-map-auto" type="checkbox" ${ov.map_auto_open !== false ? "checked" : ""} />
          <span><strong>인게임 지도(M) 열 때 지도 오버레이 자동 표시</strong> (<kbd>Alt+]</kbd>로 인게임 자동/수동 전환)</span>
        </label>

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:8px">
          <input id="set-compass-hud" type="checkbox" ${ov.compass_hud_enabled !== false ? "checked" : ""} />
          <span><strong>상단 방향 HUD (나침반) 오버레이</strong> (임시·영구 북마크 및 퀘스트 방향·거리 실시간 정렬)</span>
        </label>

        ${(() => {
          const cPings = ov.compass_show_pings !== undefined ? !!ov.compass_show_pings : true;
          const cStory = ov.compass_show_story !== undefined ? !!ov.compass_show_story : false;
          const cDaily = ov.compass_show_daily !== undefined ? !!ov.compass_show_daily : false;
          const cMode =
            ov.compass_filter_mode ||
            (cPings && !cStory && !cDaily
              ? "pings"
              : !cPings && cStory && !cDaily
                ? "story"
                : !cPings && !cStory && cDaily
                  ? "daily"
                  : cPings && cStory && cDaily
                    ? "all_split"
                    : "custom");
          const cOpts = ov.compass_filter_mode_options || [
            { key: "pings", label: "내 핑만 (기본 · 임시 핑 · 영구 북마크만 깔끔하게 표시)" },
            { key: "story", label: "스토리 퀘스트만 (초록 Q!)" },
            { key: "daily", label: "일일 · 주간 · 반복 퀘스트만 (파랑)" },
            { key: "all_split", label: "전체 2단 분리 (1단 핑/스토리 · 2단 일퀘/주간)" },
            { key: "custom", label: "사용자 직접 조합 (아래 체크박스 선택)" },
          ];
          return `
        <div style="margin:0 0 10px 18px; padding:8px 10px; border:1px solid var(--border); border-radius:8px; background:rgba(15,23,30,0.45)">
          <label class="field-label" style="display:block; margin-bottom:8px">
            상단 나침반 표시 필터 (<kbd>Alt+C</kbd> 인게임 4단계 순환)
            <select id="set-compass-filter-mode" class="select-input" style="margin-top:4px; width:100%">
              ${cOpts
                .map(
                  (opt) =>
                    `<option value="${esc(opt.key)}" ${cMode === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
                )
                .join("")}
            </select>
          </label>
          <div style="display:flex; flex-direction:column; gap:5px">
            <label style="display:flex; align-items:center; gap:7px; cursor:pointer; font-size:12px">
              <input id="set-compass-pings" type="checkbox" ${cPings ? "checked" : ""} />
              <span style="display:inline-block; width:8px; height:8px; border-radius:50%; background:#FF4757"></span>
              <span><strong>내 핑</strong> (임시 핑 · 영구 북마크)</span>
            </label>
            <label style="display:flex; align-items:center; gap:7px; cursor:pointer; font-size:12px">
              <input id="set-compass-story" type="checkbox" ${cStory ? "checked" : ""} />
              <span style="display:inline-block; width:8px; height:8px; border-radius:50%; background:#53F291"></span>
              <span><strong>스토리 퀘스트</strong> (초록 Q!)</span>
            </label>
            <label style="display:flex; align-items:center; gap:7px; cursor:pointer; font-size:12px">
              <input id="set-compass-daily" type="checkbox" ${cDaily ? "checked" : ""} />
              <span style="display:inline-block; width:8px; height:8px; border-radius:50%; background:#53B4FF"></span>
              <span><strong>일일 · 주간 · 반복 퀘스트</strong> (파랑)</span>
            </label>
          </div>
          <div style="display:flex; flex-direction:column; gap:5px; margin-top:6px; padding-top:6px; border-top:1px solid var(--border)">
            <label style="display:flex; align-items:center; gap:7px; cursor:pointer; font-size:12px">
              <input id="set-compass-primary-only" type="checkbox" ${ov.compass_primary_only !== false ? "checked" : ""} />
              <span><strong>우선 목표 1개만 이름·거리 표시</strong> (나머지 경유지는 작은 기호로 중첩 방지 · 권장)</span>
            </label>
            <label style="display:flex; align-items:center; gap:7px; cursor:pointer; font-size:12px">
              <input id="set-compass-show-bookmarks" type="checkbox" ${ov.compass_show_bookmarks ? "checked" : ""} />
              <span><strong>영구 북마크(★)도 상단 나침반에 표시</strong> (기본 숨김)</span>
            </label>
          </div>
        </div>`;
        })()}

        <label class="field-label" style="display:block; margin-bottom:10px; padding-left:18px">
          3D 전투 중 상단 나침반 표시 방식
          <select id="set-compass-display-mode" class="select-input" style="margin-top:4px; width:100%">
            ${[
              { key: "always", label: "항상 표시 (부드러운 60fps 권장)" },
              { key: "peek", label: "필요할 때만 잠깐 보기 (Alt+V · 평소 자동 숨김)" },
              { key: "menu_only", label: "메뉴·지도에서만 사용 (전투 중 나침반 끔)" },
            ]
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${(ov.compass_display_mode || "always") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <div style="margin:0 0 10px 18px">
          <div class="row-between">
            <span class="field-label">잠깐 보기(<kbd>Alt+V</kbd>) 유지 시간</span>
            <span class="mono" id="set-peek-sec-val" style="color:var(--green); font-weight:700">${ov.compass_peek_sec ?? 4}초</span>
          </div>
          <div class="range-row" style="margin-top:4px">
            <input id="set-peek-sec" type="range" min="2" max="15" step="1" value="${ov.compass_peek_sec ?? 4}" />
          </div>
        </div>
        ${
          hudDiag?.telemetry?.exclusive_fullscreen_warning
            ? `<div style="font-size:11.5px; padding:7px 9px; margin:0 0 10px 18px; border-radius:6px; background:rgba(251,191,36,0.12); border:1px solid rgba(251,191,36,0.45); color:#FDE68A" data-no-i18n="1">${t("settings.fullscreen_warn")}</div>`
            : ""
        }

        <label class="field-label" style="display:block; margin-bottom:12px">
          인게임 지도 영구 북마크 단축키 (지도 열린 동안 작동 · SQLite 영구 저장)
          <select id="set-map-bm-key" class="select-input" style="margin-top:4px; width:100%">
            ${(ov.map_bookmark_key_options || [
              { key: "alt_b", label: "Alt + B (권장 · 60%/텐키리스 포함 모든 키보드)" },
              { key: "b", label: "B (지도 열린 동안 단독 키)" },
              { key: "mmb", label: "마우스 휠 클릭 (가운데 버튼 · 한 손 입력)" },
              { key: "semicolon", label: "; (세미콜론 · ] 키 바로 옆)" },
              { key: "f2", label: "F2" },
              { key: "insert", label: "Insert (풀배열 키보드)" },
              { key: "off", label: "사용 안 함 (웹 지도에서만 북마크 추가)" },
            ])
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${(ov.map_bookmark_key || "alt_b") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <label class="field-label" style="display:block; margin-bottom:12px">
          인게임 지도 이번 판 임시 경유지 단축키 (①→②→③ 순서 자동 부여 · <kbd>Alt+N</kbd> 우선 목표 전환)
          <select id="set-map-temp-bm-key" class="select-input" style="margin-top:4px; width:100%">
            ${(ov.map_temp_bookmark_key_options || [
              { key: "mmb", label: "마우스 휠 클릭 + Alt+T (권장 · 한 손 핑 찍기/해제)" },
              { key: "alt_t", label: "Alt + T (60%/텐키리스 포함 모든 키보드)" },
              { key: "t", label: "T (지도 열린 동안 단독 키)" },
              { key: "off", label: "사용 안 함" },
            ])
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${(ov.map_temp_bookmark_key || "mmb") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <label class="field-label" style="display:block; margin-bottom:12px">
          인게임 지도 북마크 간편 삭제 단축키 (영구·임시 북마크 핀에 커서를 올린 뒤 누름)
          <select id="set-map-del-bm-key" class="select-input" style="margin-top:4px; width:100%">
            ${(ov.map_bookmark_delete_key_options || [
              { key: "del_or_alt_x", label: "Delete 또는 Alt + X (권장 · 풀배열 + 60%/텐키리스 모두 호환)" },
              { key: "alt_x", label: "Alt + X (60%/텐키리스 권장)" },
              { key: "delete", label: "Delete 단독 키" },
              { key: "backspace", label: "Backspace (지도 열린 동안 호버 삭제)" },
              { key: "off", label: "인게임 삭제 단축키 끄기 (웹 지도에서만 삭제)" },
            ])
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${(ov.map_bookmark_delete_key || "del_or_alt_x") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <label class="field-label" style="display:block; margin-bottom:10px">
          단축키 도움말 홀드 키 (평소에는 숨기고, 누르는 동안에만 단축키 요약 표시)
          <select id="set-help-hold-key" class="select-input" style="margin-top:4px; width:100%">
            ${(ov.help_hold_key_options || [
              { key: "alt_slash", label: "Alt + / (?) 누르는 동안 단축키 보기 (권장 · 무충돌)" },
              { key: "f1", label: "F1 누르는 동안 단축키 보기" },
              { key: "off", label: "도움말 홀드 키 끄기" },
            ])
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${(ov.help_hold_key || "alt_slash") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:8px">
          <input id="set-hotkey-hud" type="checkbox" ${ov.hotkey_hud_enabled ? "checked" : ""} />
          <span><strong>2D 메뉴에서 단축키 바 상시 표시</strong> (꺼두어도 작업 완료·오류 알림은 정상 표시됨)</span>
        </label>

        <label class="field-label" style="display:block; margin-bottom:10px">
          단축키 HUD 표시 위치
          <select id="set-hud-corner" class="select-input" style="margin-top:4px; width:100%">
            ${(ov.hotkey_hud_corner_options || [
              { key: "top_left", label: "좌상단 (권장 · 무기/캐릭터 창 비침범)" },
              { key: "top_right", label: "우상단" },
              { key: "bottom_left", label: "좌하단" },
              { key: "bottom_right", label: "우하단" },
            ])
              .map(
                (opt) =>
                  `<option value="${esc(opt.key)}" ${(ov.hotkey_hud_corner || "top_left") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>

        <div style="margin-bottom:12px">
          <div class="row-between">
            <span class="field-label">단축키 안내 HUD 불투명도</span>
            <span class="mono" id="set-hud-alpha-val" style="color:#53F291; font-weight:700">${ov.hotkey_hud_alpha_pct ?? 58}%</span>
          </div>
          <div class="range-row" style="margin-top:4px">
            <input id="set-hud-alpha" type="range" min="20" max="95" step="5" value="${ov.hotkey_hud_alpha_pct ?? 58}" />
          </div>
        </div>

        <div style="margin-bottom:12px">
          <div class="row-between">
            <span class="field-label">단축키 HUD 1줄 자동 접기 (0초 = 항상 펼침)</span>
            <span class="mono" id="set-hud-collapse-val" style="color:#38BDF8; font-weight:700">${(ov.hotkey_hud_auto_collapse_sec ?? 7) === 0 ? "항상 펼침" : `${ov.hotkey_hud_auto_collapse_sec ?? 7}초 후 1줄`}</span>
          </div>
          <div class="range-row" style="margin-top:4px">
            <input id="set-hud-collapse" type="range" min="0" max="30" step="1" value="${ov.hotkey_hud_auto_collapse_sec ?? 7}" />
          </div>
        </div>

        <button type="button" class="btn btn-primary" id="btn-save-overlay-set" style="width:100%">오버레이 설정 적용</button>
      </div>

      <div class="settings-section">
        <div class="row-between" style="margin-bottom:6px">
          <h3 style="margin:0">${hasCharacters ? "보유 캐릭터 프로필 관리" : "보유 프로필 관리"} (${(state.profiles || []).length}개)</h3>
          <span class="muted" style="font-size:11px">최소 1개 유지</span>
        </div>
        <div style="display:flex; flex-direction:column; gap:6px; margin-bottom:12px">
          ${(state.profiles || [])
            .map((p) => {
              const canDel = (state.profiles || []).length > 1;
              const metaSub = hasCharacters && p.character_key
                ? `ID #${p.profile_id} · ${esc(p.character_key)} Lv.${p.character_level}`
                : `ID #${p.profile_id} · Lv.${p.character_level}`;
              return `
                <div class="row-between" style="padding:6px 8px; border:1px solid var(--border); border-radius:8px; gap:8px">
                  <div style="display:flex; flex-direction:column; gap:2px; min-width:0">
                    <strong style="font-size:12.5px; color:${p.is_active ? "var(--green)" : "var(--text-0)"}">${esc(p.display_tag || p.profile_name)}</strong>
                    <span class="muted mono" style="font-size:11px">${metaSub}</span>
                  </div>
                  <div class="chip-row" style="gap:6px; flex-shrink:0">
                    ${
                      p.is_active
                        ? `<span class="badge badge-essential">현재 활성</span>`
                        : `<button type="button" class="btn btn-ghost btn-sm" data-switch-prof="${p.profile_id}">전환</button>`
                    }
                    <button
                      type="button"
                      class="btn btn-ghost btn-sm"
                      data-delete-prof="${p.profile_id}"
                      data-delete-prof-name="${esc(p.display_tag || p.profile_name)}"
                      style="color:${canDel ? "var(--red)" : "var(--text-2)"}"
                      ${canDel ? "" : 'disabled title="최소 1개의 프로필은 남겨야 합니다"'}
                    >
                      삭제
                    </button>
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
        <h3>${hasCharacters ? "새 캐릭터 프로필 추가" : "새 프로필 추가"}</h3>
        <div style="display:flex; flex-direction:column; gap:8px">
          <input id="np-name" class="text-input" placeholder="${hasCharacters ? "프로필 별명 (예: 부캐 에바)" : "프로필 별명 (예: 시즌 2 · 솔로)"}" />
          ${
            hasCharacters
              ? `<div style="display:grid; grid-template-columns:1fr 90px; gap:8px">
                  <select id="np-char" class="select-input">
                    <option value="gabriel">가브리엘</option>
                    <option value="eva">에바</option>
                    <option value="hugo">휴고</option>
                    <option value="marie">마리</option>
                    <option value="otto">오토</option>
                    <option value="serine">세린</option>
                  </select>
                  <input id="np-lvl" class="text-input mono" type="number" min="1" max="100" value="1" />
                </div>`
              : `<input id="np-lvl" class="text-input mono" type="number" min="1" max="100" value="1" placeholder="레벨" />`
          }
          <button type="button" class="btn btn-ghost" id="btn-create-prof">프로필 생성</button>
        </div>
      </div>

      <div class="settings-section">
        <div class="row-between" style="margin-bottom:8px; gap:6px; flex-wrap:wrap">
          <h3 style="margin:0">앱 관리 · 화면 레이아웃 · 업데이트</h3>
          <span class="muted mono" style="font-size:11px" data-no-i18n="1">v${esc(state.health?.version || "4.8.31-native")}</span>
        </div>
        <div class="row-between" style="margin-bottom:8px; padding:6px 8px; border-radius:7px; background:var(--bg-1); border:1px solid var(--border); gap:8px; flex-wrap:wrap; font-size:11.5px">
          <div style="min-width:0; overflow:hidden; text-overflow:ellipsis">
            <span class="muted">빌드 ID:</span>
            <code class="mono" id="lbl-release-build-id" data-no-i18n="1">${esc(state.health?.release_build_id || state.health?.runtime?.release_build_id || "local-dev")}</code>
          </div>
          <div class="chip-row" style="gap:5px; flex-shrink:0">
            <button type="button" class="btn btn-ghost btn-sm" id="btn-copy-build-id" style="padding:2px 7px; font-size:11px">📋 빌드 ID 복사</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-verify-exe-sha" style="padding:2px 7px; font-size:11px">🔍 EXE 해시 진단</button>
          </div>
        </div>
        <div id="exe-identity-result" class="muted mono" style="font-size:11px; margin-bottom:8px; display:none; word-break:break-all"></div>
        <div class="chip-row" style="gap:6px; flex-wrap:wrap; margin-bottom:10px">
          <button type="button" class="btn btn-ghost btn-sm" id="btn-create-desktop-shortcut">🖥 바탕화면 아이콘</button>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-reset-layout-sizes" title="엑셀처럼 드래그해 조절한 모든 창·창고 크기를 기본값으로 복원">↺ 화면 크기 초기화</button>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-check-online-update">🌐 최신 버전 확인</button>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-open-hub-from-set">🎮 게임 전환 · 안전 고지</button>
        </div>
        <div id="update-check-result" class="muted" style="font-size:11.5px; margin-bottom:8px; display:none"></div>
        <div style="display:flex; flex-direction:column; gap:4px; margin-bottom:10px">${packRows}</div>
        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; font-size:12px; margin-bottom:6px">
          <input id="set-skip-hub" type="checkbox" ${launcherCfg.skip_hub_on_startup ? "checked" : ""} />
          <span><strong>실행 시 안전 동의가 완료된 기본 게임으로 바로 시작</strong> (허브 팝업 생략)</span>
        </label>
        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; font-size:12px">
          <input id="set-min-tray" type="checkbox" ${launcherCfg.start_minimized_to_tray ? "checked" : ""} />
          <span><strong>실행 시 시스템 트레이로 조용히 시작</strong></span>
        </label>
      </div>

      <div class="settings-section">
        <div class="row-between" style="margin-bottom:6px">
          <h3 style="margin:0">PC 간 개인 데이터 1클릭 백업 · 복원 (JSON)</h3>
          <span class="badge badge-essential">마스터 DB·키 제외 안전 포맷</span>
        </div>
        <div class="muted" style="font-size:11.5px; margin-bottom:8px">
          설계 PC ↔ 게이밍 PC 간 캐릭터 프로필·창고/가방 재고·퀘스트·숙련 트리·외형 소모 현황·지도 영구 북마크·출격 기록·학습된 아이콘만 휴대용 JSON으로 내보내고 복원합니다 (복원 직전 자동 <code>.bak</code> 스냅샷 생성).
        </div>
        <div class="chip-row" style="gap:6px; flex-wrap:wrap">
          <button type="button" class="btn btn-primary btn-sm" id="btn-export-personal-backup">개인 데이터 JSON 다운로드</button>
          <select id="sel-backup-import-mode" class="select-input" style="width:auto; min-width:170px; height:30px; font-size:12px">
            <option value="merge" selected>안전 병합 복원 (권장 · 양쪽 PC 통합)</option>
            <option value="replace">전체 덮어쓰기 복원 (백업 상태로 교체)</option>
          </select>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-import-personal-backup">백업 JSON 파일 선택 복원</button>
          <input type="file" id="inp-import-personal-backup" accept=".json,application/json" style="display:none" />
        </div>
      </div>

      <div class="settings-section">
        <div class="row-between" style="margin-bottom:6px">
          <h3 style="margin:0">데이터 & 한글패치 가져오기 (웹 1클릭)</h3>
          <span class="badge ${(onboard?.active_item_count || 0) > 0 ? "badge-essential" : "badge-quest"}">
            활성 아이템 ${onboard?.active_item_count ?? 0}종
          </span>
        </div>
        <div class="muted" style="font-size:11.5px; margin-bottom:8px">
          모든 드라이브(C~Z)의 스팀 설치본 <code>Game.locres</code>, 또는 다운로드/바탕화면의 한글패치 <code>.zip</code>(한글·한영 병기 2폴더 동봉본 포함)과 <code>Game.locres</code>를 읽기 전용으로 자동 분석·연결합니다.
          ${
            onboard
              ? `<div style="margin-top:5px; color:var(--text-1)">감지됨(스팀 라이브러리 ${onboard.steam_libraries_scanned ?? 0}곳 탐색): 스팀 locres <strong>${(onboard.steam_locres || []).length}건</strong> · 한글패치 파일 <strong>${(onboard.patch_candidates || []).length}건</strong> · 아이템 DB <strong>${(onboard.items_candidates || []).length}건</strong></div>`
              : ""
          }
          ${
            onboard?.loc_source
              ? `<div style="margin-top:3px; color:#53F291">현재 적용: ${esc(onboard.loc_source)}</div>`
              : ""
          }
        </div>
        ${
          ((onboard?.steam_locres || []).length || (onboard?.patch_candidates || []).length)
            ? `<div style="display:flex; flex-direction:column; gap:5px; margin-bottom:8px">
                ${(onboard?.steam_locres || [])
                  .map(
                    (s) => `
                  <div class="row-between" style="gap:6px; padding:6px 8px; border-radius:7px; background:var(--bg-1); border:1px solid ${s.is_patched ? "rgba(83,242,145,0.4)" : "var(--border)"}; font-size:11.5px">
                    <div style="min-width:0; overflow:hidden; text-overflow:ellipsis">
                      <span class="badge ${s.is_patched ? "badge-essential" : "badge-neutral"}" style="margin-right:4px">스팀 · ${esc(s.variant_label || s.variant)}</span>
                      <span class="mono muted" title="${esc(s.path)}">${esc(s.path)}</span>
                    </div>
                    ${
                      s.is_patched
                        ? `<button type="button" class="btn btn-primary btn-sm" data-apply-patch-path="${esc(s.path)}" style="flex-shrink:0">적용</button>`
                        : `<span class="muted" style="flex-shrink:0; font-size:11px">영문 원본</span>`
                    }
                  </div>`
                  )
                  .join("")}
                ${(onboard?.patch_candidates || [])
                  .slice(0, 4)
                  .map((p) => {
                    const vTag = p.kind === "zip"
                      ? `ZIP · locres ${p.locres_count ?? 1}개${(p.variants || []).length ? ` (${p.variants.map((v) => (v === "bilingual" ? "한영 병기" : v === "korean" ? "한글" : v)).join("/")})` : ""}`
                      : (p.variant_label || "Game.locres");
                    return `
                  <div class="row-between" style="gap:6px; padding:6px 8px; border-radius:7px; background:var(--bg-1); border:1px solid var(--border); font-size:11.5px">
                    <div style="min-width:0; overflow:hidden; text-overflow:ellipsis">
                      <span class="badge badge-valuable" style="margin-right:4px">${esc(vTag)}</span>
                      <span title="${esc(p.path)}">${esc(p.name)}</span>
                    </div>
                    <button type="button" class="btn btn-ghost btn-sm" data-apply-patch-path="${esc(p.path)}" style="flex-shrink:0">적용</button>
                  </div>`;
                  })
                  .join("")}
              </div>`
            : ""
        }
        <div class="chip-row" style="gap:6px; flex-wrap:wrap; align-items:center">
          <select id="sel-set-patch-mode" class="select-input" style="width:auto; min-width:165px; height:30px; font-size:12px" title="한글패치 ZIP에 두 버전이 함께 들어있을 때 적용할 번역본 선택">
            <option value="auto" ${(!onboard?.loc_mode || onboard.loc_mode === "auto") ? "selected" : ""}>자동 (스팀 설치본·한영 병기 우선)</option>
            <option value="bilingual" ${onboard?.loc_mode === "bilingual" ? "selected" : ""}>한영 병기판 (권장 · OCR 최강)</option>
            <option value="korean" ${onboard?.loc_mode === "korean" ? "selected" : ""}>한글 전용판</option>
          </select>
          <button type="button" class="btn btn-primary btn-sm" id="btn-set-auto-onboard">스팀·다운로드 자동 적용</button>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-set-upload-data">파일 직접 선택 (.zip/.locres/.json)</button>
          ${
            onboard?.has_starter_catalog
              ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-set-seed-starter">내장 핵심 시드 로드</button>`
              : ""
          }
          <input type="file" id="inp-set-upload-data" accept=".json,.zip,.locres" style="display:none" />
        </div>
      </div>

      <div class="settings-section">
        <div class="row-between" style="margin-bottom:6px">
          <h3 style="margin:0">한글패치 번역 이력 & 1클릭 롤백</h3>
          ${
            transHist?.can_reset_to_base
              ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-trans-reset-base">원본 기본명 초기화</button>`
              : ""
          }
        </div>
        <div class="muted" style="font-size:11.5px; margin-bottom:8px">
          활성 아이템 ${transHist?.total_active_items ?? 0}종 중 <strong>${transHist?.customized_count ?? 0}종</strong> 번역 패치 반영됨 (개인 재고·퀘스트 진행도는 롤백 시 100% 보존)
        </div>
        <div style="display:flex; flex-direction:column; gap:6px">${transRows}</div>
      </div>

      ${
        devMode
          ? `
        <div class="settings-section" style="border-color:rgba(251,191,36,0.5); background:rgba(251,191,36,0.04)">
          <div class="row-between" style="margin-bottom:8px">
            <h3 style="margin:0; color:#FDE68A">🛠 개발자 전용 (일반 사용자 화면 숨김)</h3>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-dev-mode-off" style="font-size:11px; color:#FB7185">개발자 모드 끄기</button>
          </div>
          <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:10px; font-size:12px">
            <input id="set-perf-governor" type="checkbox" ${ov.perf_governor_enabled !== false ? "checked" : ""} />
            <span><strong>Adaptive Performance Governor</strong> (지연 스파이크 시 폴링 자동 절전)</span>
          </label>
          <label class="field-label" style="display:block; margin-bottom:8px">
            상단 방향 HUD 합성 엔진
            <select id="set-compositor-backend" class="select-input" style="margin-top:4px; width:100%">
              ${(ov.compositor_backend_options || [
                { key: "auto", label: "Win32 GDI Sprite Pool (권장 · Zero-D3D11/DComp · 0-Upload 이동)" },
                { key: "gdi_layered", label: "Win32 GDI Sprite Pool 강제 (UpdateLayeredWindow + DeferWindowPos)" },
                { key: "gdi_single", label: "Win32 GDI 단일 Tight 창 (1-HWND A/B 비교용)" },
                { key: "dcomp_layered", label: "GPU DirectComposition + WS_EX_LAYERED (A/B 비교용)" },
                { key: "dcomp_d3d11", label: "GPU DirectComposition MPO (WS_EX_LAYERED 제외 · A/B 비교용)" },
              ])
                .map(
                  (opt) =>
                    `<option value="${esc(opt.key)}" ${(ov.compositor_backend || "auto") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
                )
                .join("")}
            </select>
          </label>
          <label class="field-label" style="display:block; margin-bottom:8px">
            상단 나침반 캡처 백엔드
            <select id="set-capture-backend" class="select-input" style="margin-top:4px; width:100%">
              ${(ov.capture_backend_options || [
                { key: "auto", label: "GPU DXGI Desktop Duplication (기본 권장 · 다음 획득 직전 반환 Hold)" },
                { key: "dxgi_duplication_hold", label: "DXGI Duplication (MS 권장: 다음 획득 직전 ReleaseFrame)" },
                { key: "dxgi_duplication", label: "DXGI Duplication (즉시 ReleaseFrame · A/B 비교용)" },
                { key: "dxgi_acquire_only", label: "DXGI 진단: 획득·반환만 (GPU 복사·Map 생략)" },
                { key: "dxgi_copy_no_map", label: "DXGI 진단: GPU 영역 복사까지만 (CPU Map 생략)" },
                { key: "gdi_bitblt", label: "GDI BitBlt 바탕화면 DC (A/B 비교용)" },
                { key: "gdi_window_dc", label: "GDI BitBlt 게임 창 DC (GetDC(hwnd) A/B 비교용)" },
              ])
                .map(
                  (opt) =>
                    `<option value="${esc(opt.key)}" ${(ov.capture_backend || "auto") === opt.key ? "selected" : ""}>${esc(opt.label)}</option>`
                )
                .join("")}
            </select>
          </label>
          <label class="field-label" style="display:block; margin-bottom:10px">
            비전 인식 엔진
            <select id="set-engine" class="select-input" style="margin-top:4px; width:100%">
              <option value="opencv_v2" ${ov.vision_engine === "opencv_v2" ? "selected" : ""}>자체 경량 비전 엔진 (Native SIMD · 권장)</option>
              <option value="legacy" ${ov.vision_engine === "legacy" ? "selected" : ""}>기본 레거시 엔진 (표준)</option>
            </select>
          </label>
          <button type="button" class="btn btn-primary btn-sm" id="btn-dev-save-engines" style="width:100%; margin-bottom:10px">개발자 엔진 설정 적용</button>
          ${
            hudDiag?.telemetry
              ? `<div id="hud-self-profiler-box" style="padding:8px 10px; margin-bottom:10px; border-radius:8px; background:var(--bg-1); border:1px solid var(--border)">
                  <div class="row-between" style="margin-bottom:5px; gap:6px; flex-wrap:wrap">
                    <strong style="font-size:11.5px; color:var(--text-0)">📊 HUD 자가 성능 프로파일러 (세대 #${hudDiag.telemetry.diag_generation ?? 1}${hudDiag.telemetry.ephemeral_overrides_active ? " · 임시덮어쓰기" : ""})</strong>
                    <span class="mono" style="font-size:10.5px; color:var(--green)">${esc(hudDiag.telemetry.governor_state || "nominal")} (${hudDiag.telemetry.compass_poll_ms ?? 33}ms)</span>
                  </div>
                  <div class="muted mono" id="hud-prof-stats" style="font-size:11px; line-height:1.55; margin-bottom:7px">
                    합성: <strong style="color:var(--green)">${esc(hudDiag.telemetry.compositor_backend || "gdi_sprite_pool")}</strong>(요청 ${esc(hudDiag.telemetry.requested_compositor_backend || "auto")}) ·
                    캡처: <strong style="color:var(--accent)">${esc(hudDiag.telemetry.capture_backend || "dxgi_duplication_hold")}</strong>(요청 ${esc(hudDiag.telemetry.requested_capture_backend || "auto")})<br/>
                    DXGI세션: <strong>${hudDiag.telemetry.dxgi_duplication_active ? (hudDiag.telemetry.dxgi_holding_frame ? "ON(Hold)" : "ON") : "OFF"}</strong> ·
                    모드: <strong>${esc(hudDiag.hud_diag_mode || "full")}</strong> · 표시: ${hudDiag.telemetry.compass_visible ? "ON" : "OFF"}(${hudDiag.telemetry.compass_visible_ms ?? 0}ms · ${esc(hudDiag.telemetry.render_marker_config || "none")})<br/>
                    시도/성공: 캡처 ${hudDiag.telemetry.compass_capture_attempts ?? 0}/${hudDiag.telemetry.compass_capture_successes ?? 0}(폴백 ${hudDiag.telemetry.compass_capture_fallbacks ?? 0} · 실패 ${hudDiag.telemetry.compass_capture_failures ?? 0}) · 검출 ${hudDiag.telemetry.compass_detect_attempts ?? 0}/${hudDiag.telemetry.compass_detect_successes ?? 0} · 구세대폐기 ${hudDiag.telemetry.compass_stale_gen_discards ?? 0}<br/>
                    최근(µs): 캡처 ${hudDiag.telemetry.compass_capture_us ?? 0} · 검출 ${hudDiag.telemetry.compass_detect_us ?? 0} · 렌더 ${hudDiag.telemetry.compass_render_us ?? 0} · 제출(순수) ${hudDiag.telemetry.compass_submit_us ?? 0} · 슬롯나이 ${hudDiag.telemetry.compass_slot_age_last_us ?? 0} · 원본→제출 ${hudDiag.telemetry.compass_e2e_last_us ?? 0}<br/>
                    P99(µs): 캡처 ${hudDiag.telemetry.compass_capture_p99_us ?? 0} · 검출 ${hudDiag.telemetry.compass_detect_p99_us ?? 0} · 렌더 ${hudDiag.telemetry.compass_render_p99_us ?? 0} · 제출 ${hudDiag.telemetry.compass_submit_p99_us ?? 0} · 슬롯나이 ${hudDiag.telemetry.compass_slot_age_p99_us ?? 0}(이전슬롯 ${hudDiag.telemetry.compass_prev_slot_reuses ?? 0}회) · 원본→제출 ${hudDiag.telemetry.compass_e2e_p99_us ?? 0}<br/>
                    증가분: 업로드 ${hudDiag.telemetry.compass_sprite_uploads ?? 0} · 이동 ${hudDiag.telemetry.compass_sprite_moves ?? 0} · Commit ${hudDiag.telemetry.compass_dcomp_commits ?? 0} · DXGI생략 ${hudDiag.telemetry.compass_dxgi_unchanged_skips ?? 0} · 절전 ${hudDiag.telemetry.governor_throttle_count ?? 0}
                  </div>
                  <div style="display:grid; grid-template-columns:1fr 1fr auto; gap:5px; margin-bottom:7px; align-items:center">
                    <select id="sel-ephem-capture" class="select-input" style="font-size:11px; padding:3px 6px" title="사용자 DB를 바꾸지 않는 메모리 임시 캡처 백엔드">
                      <option value="saved" ${!hudDiag.ephemeral_overrides?.capture_backend ? "selected" : ""}>캡처: 저장된 기본 설정</option>
                      <option value="dxgi_duplication" ${hudDiag.ephemeral_overrides?.capture_backend === "dxgi_duplication" ? "selected" : ""}>임시: DXGI (즉시 반환)</option>
                      <option value="dxgi_duplication_hold" ${hudDiag.ephemeral_overrides?.capture_backend === "dxgi_duplication_hold" ? "selected" : ""}>임시: DXGI (다음 획득 직전 반환)</option>
                      <option value="dxgi_acquire_only" ${hudDiag.ephemeral_overrides?.capture_backend === "dxgi_acquire_only" ? "selected" : ""}>임시: DXGI 획득·반환만</option>
                      <option value="dxgi_copy_no_map" ${hudDiag.ephemeral_overrides?.capture_backend === "dxgi_copy_no_map" ? "selected" : ""}>임시: DXGI GPU복사만</option>
                      <option value="gdi_bitblt" ${hudDiag.ephemeral_overrides?.capture_backend === "gdi_bitblt" ? "selected" : ""}>임시: GDI BitBlt (바탕화면)</option>
                      <option value="gdi_window_dc" ${hudDiag.ephemeral_overrides?.capture_backend === "gdi_window_dc" ? "selected" : ""}>임시: GDI 창 DC (hwnd)</option>
                    </select>
                    <select id="sel-ephem-compositor" class="select-input" style="font-size:11px; padding:3px 6px" title="사용자 DB를 바꾸지 않는 메모리 임시 합성 백엔드">
                      <option value="saved" ${!hudDiag.ephemeral_overrides?.compositor_backend ? "selected" : ""}>합성: 저장된 기본 설정</option>
                      <option value="gdi_layered" ${hudDiag.ephemeral_overrides?.compositor_backend === "gdi_layered" ? "selected" : ""}>임시: GDI Sprite Pool (권장)</option>
                      <option value="gdi_single" ${hudDiag.ephemeral_overrides?.compositor_backend === "gdi_single" ? "selected" : ""}>임시: GDI 단일 Tight 창</option>
                      <option value="dcomp_layered" ${hudDiag.ephemeral_overrides?.compositor_backend === "dcomp_layered" ? "selected" : ""}>임시: DComp + WS_EX_LAYERED</option>
                      <option value="dcomp_d3d11" ${hudDiag.ephemeral_overrides?.compositor_backend === "dcomp_d3d11" ? "selected" : ""}>임시: DComp (MPO)</option>
                    </select>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-hud-ephem-restore" style="font-size:10.5px; padding:3px 7px; color:#FBBF24" title="모든 임시 진단 설정을 해제하고 full 모드로 복원">↩ 복원</button>
                  </div>
                  <div style="display:flex; gap:12px; flex-wrap:wrap; margin-bottom:7px; font-size:11px">
                    <label style="display:flex; align-items:center; gap:5px; cursor:pointer">
                      <input type="checkbox" id="chk-hud-diag-beacon" ${hudDiag.telemetry.beacon_detect_enabled !== false ? "checked" : ""} />
                      <span>탈출구 비콘(◇↗+###M) 판독</span>
                    </label>
                    <label style="display:flex; align-items:center; gap:5px; cursor:pointer">
                      <input type="checkbox" id="chk-hud-diag-polar" ${hudDiag.telemetry.polar_calibration_enabled !== false ? "checked" : ""} />
                      <span>극좌표 위치·축척 자동보정</span>
                    </label>
                  </div>
                  <div class="chip-row" style="gap:4px; flex-wrap:wrap">
                    ${["full", "top_hud_off", "off", "capture_only", "detect_only", "render_static", "render_only", "compass_only"]
                      .map(
                        (m) =>
                          `<button type="button" class="btn ${(hudDiag.hud_diag_mode || "full") === m ? "btn-primary" : "btn-ghost"} btn-sm" data-hud-diag-mode="${m}" style="font-size:10.5px; padding:2px 7px">${m}</button>`
                      )
                      .join("")}
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-hud-trigger-peek" style="font-size:10.5px; padding:2px 7px; color:var(--green)">⚡ 피크 깨우기</button>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-hud-reset-cnt" style="font-size:10.5px; padding:2px 7px">🔄 초기화</button>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-hud-copy-json" style="font-size:10.5px; padding:2px 7px">📋 JSON 복사</button>
                  </div>
                </div>`
              : ""
          }
          <div style="display:flex; flex-direction:column; gap:5px; margin-bottom:8px">${pfRows || ""}</div>
          <div class="muted mono" style="font-size:11px; margin-bottom:6px">
            버전: v${esc(state.health?.version || "-")} · 비전: ${esc(state.health?.runtime?.vision_backend || "native")} · DB: ${esc(state.health?.runtime?.db_revision || "-")} · 표본 ${sampleCount}장
          </div>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-ghost btn-sm" id="btn-samp-hk-on">F3 표본 수집 켜기</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-samp-hk-off">끄기</button>
          </div>
        </div>
      `
          : ""
      }

      <div style="text-align:center; padding:6px 0 2px">
        <span id="pa-version-secret-trigger" class="muted mono" style="font-size:11px; cursor:default; user-select:none">
          Play Assistant v${esc(state.health?.version || "4.7.0-native")}
        </span>
      </div>
    `;

    const rng = document.getElementById("set-alpha");
    rng.addEventListener("input", () => {
      document.getElementById("set-alpha-val").textContent = `${rng.value}%`;
    });
    const mastRng = document.getElementById("set-mastery-alpha");
    mastRng.addEventListener("input", () => {
      document.getElementById("set-mastery-alpha-val").textContent = `${mastRng.value}%`;
    });
    const hudRng = document.getElementById("set-hud-alpha");
    hudRng.addEventListener("input", () => {
      document.getElementById("set-hud-alpha-val").textContent = `${hudRng.value}%`;
    });
    const hudColRng = document.getElementById("set-hud-collapse");
    hudColRng.addEventListener("input", () => {
      const v = Number(hudColRng.value);
      document.getElementById("set-hud-collapse-val").textContent = v === 0 ? "항상 펼침" : `${v}초 후 1줄`;
    });

    const peekRng = document.getElementById("set-peek-sec");
    peekRng?.addEventListener("input", () => {
      const el = document.getElementById("set-peek-sec-val");
      if (el) el.textContent = `${peekRng.value}초`;
    });

    let secretClicks = 0;
    let secretTimer = null;
    document.getElementById("pa-version-secret-trigger")?.addEventListener("click", async () => {
      secretClicks += 1;
      clearTimeout(secretTimer);
      secretTimer = setTimeout(() => {
        secretClicks = 0;
      }, 2000);
      if (secretClicks >= 5) {
        secretClicks = 0;
        const next = !isDeveloperMode();
        setDeveloperMode(next);
        if (!next) {
          await api.setHudDiagnostics({ mode: "full", clear_overrides: true }).catch(() => {});
        }
        toast(next ? "🛠 개발자 모드가 잠금 해제되었습니다." : "일반 사용자 모드로 복귀했습니다.");
        await reopenSelf();
      }
    });

    document.getElementById("btn-dev-mode-off")?.addEventListener("click", async () => {
      setDeveloperMode(false);
      await api.setHudDiagnostics({ mode: "full", clear_overrides: true }).catch(() => {});
      toast("개발자 모드를 껐습니다 (일반 사용자 화면 복귀).");
      await reopenSelf();
    });

    document.getElementById("btn-reset-layout-sizes")?.addEventListener("click", () => {
      resetAllSavedLayouts();
      toast("모든 화면 및 창고 레이아웃 크기를 기본값으로 복원했습니다.");
      renderView();
    });

    document.getElementById("btn-copy-build-id")?.addEventListener("click", async () => {
      const bid = state.health?.release_build_id || state.health?.runtime?.release_build_id || "";
      if (!bid) return;
      try {
        await navigator.clipboard.writeText(bid);
        toast(`빌드 ID(${bid})를 클립보드에 복사했습니다.`);
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("btn-verify-exe-sha")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      const box = document.getElementById("exe-identity-result");
      btn.disabled = true;
      try {
        const res = await api.buildIdentity();
        if (box) {
          box.style.display = "block";
          const mfVer = res.install_manifest?.version || "포터블/미설치";
          const mfBid = res.install_manifest?.release_build_id || "-";
          box.innerHTML =
            `<div>SHA-256: <strong style="color:var(--text-0)" data-no-i18n="1">${esc(res.exe_sha256 || "-")}</strong> (${Number(res.exe_size || 0).toLocaleString("en-US")} B)</div>` +
            `<div>설치 기록: <span data-no-i18n="1">${esc(mfVer)} · ${esc(mfBid)}</span></div>`;
        }
      } catch (err) {
        toast(err.message, "err");
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("btn-check-online-update")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      const box = document.getElementById("update-check-result");
      btn.disabled = true;
      try {
        const res = await api.checkUpdate("habongs/HUNGER-Play-Assistant");
        if (box) {
          box.style.display = "block";
          if (res.update_available && res.release_url) {
            box.innerHTML = `<strong style="color:var(--green)">${esc(res.message)}</strong> · <a href="${esc(res.release_url)}" target="_blank" rel="noopener noreferrer" style="color:var(--accent)">다운로드 페이지 열기 →</a>`;
          } else if (res.repair_available && res.release_url) {
            box.innerHTML = `<strong style="color:#FBBF24">${esc(res.message)}</strong> · <a href="${esc(res.release_url)}" target="_blank" rel="noopener noreferrer" style="color:var(--accent)">공식 배포본 확인 (수동 복구 설치) →</a>`;
          } else {
            const col = res.status === "up_to_date_verified" || res.status === "ahead_of_remote" ? "var(--green)" : "var(--text-1)";
            box.innerHTML = `<span style="color:${col}">${esc(res.message || "업데이트 확인 완료")}</span>`;
          }
        }
        toast(res.message || "업데이트 확인 완료", res.ok ? "ok" : "err");
      } catch (err) {
        toast(err.message, "err");
      } finally {
        btn.disabled = false;
      }
    });

    document.querySelectorAll("[data-hud-diag-mode]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const m = btn.getAttribute("data-hud-diag-mode");
        try {
          await api.setHudDiagnostics({ mode: m, reset_counters: true });
          toast(`HUD 진단 모드를 '${m}'로 전환하고 카운터를 초기화했습니다.`);
          await reopenSelf();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
    document.getElementById("sel-ephem-capture")?.addEventListener("change", async (ev) => {
      try {
        await api.setHudDiagnostics({ capture_backend_override: ev.target.value, reset_counters: true });
        toast(`임시 캡처 백엔드 적용 (DB 미변경): ${ev.target.value}`);
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("sel-ephem-compositor")?.addEventListener("change", async (ev) => {
      try {
        await api.setHudDiagnostics({ compositor_backend_override: ev.target.value, reset_counters: true });
        toast(`임시 합성 백엔드 적용 (DB 미변경): ${ev.target.value}`);
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("btn-hud-ephem-restore")?.addEventListener("click", async () => {
      try {
        await api.setHudDiagnostics({ mode: "full", clear_overrides: true, reset_counters: true });
        toast("임시 진단 덮어쓰기를 모두 해제하고 원래 설정(full)으로 복원했습니다.");
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("chk-hud-diag-beacon")?.addEventListener("change", async (ev) => {
      try {
        await api.setHudDiagnostics({ beacon_detect_enabled: Boolean(ev.target.checked), reset_counters: true });
        toast(`탈출구 비콘 판독: ${ev.target.checked ? "ON" : "OFF"}`);
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("chk-hud-diag-polar")?.addEventListener("change", async (ev) => {
      try {
        await api.setHudDiagnostics({ polar_calibration_enabled: Boolean(ev.target.checked), reset_counters: true });
        toast(`극좌표 위치·축척 자동보정: ${ev.target.checked ? "ON" : "OFF"}`);
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("btn-hud-trigger-peek")?.addEventListener("click", async () => {
      try {
        await api.setHudDiagnostics({ trigger_peek: true });
        toast("3D 피크(Peek) HUD 트리거를 전송했습니다.");
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("btn-hud-reset-cnt")?.addEventListener("click", async () => {
      try {
        await api.setHudDiagnostics({ reset_counters: true });
        toast("HUD 성능 카운터를 0으로 초기화했습니다.");
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("btn-hud-copy-json")?.addEventListener("click", async () => {
      try {
        const fresh = await api.hudDiagnostics();
        const dump = JSON.stringify({ captured_at: new Date().toISOString(), ...fresh }, null, 2);
        await navigator.clipboard.writeText(dump);
        toast("HUD 실시간 성능 진단 JSON을 클립보드에 복사했습니다.");
      } catch (err) {
        toast(err.message, "err");
      }
    });

    const cFilterSel = document.getElementById("set-compass-filter-mode");
    const cChkPings = document.getElementById("set-compass-pings");
    const cChkStory = document.getElementById("set-compass-story");
    const cChkDaily = document.getElementById("set-compass-daily");
    const syncCompassModeFromChecks = () => {
      if (!cFilterSel || !cChkPings || !cChkStory || !cChkDaily) return;
      const p = cChkPings.checked;
      const s = cChkStory.checked;
      const d = cChkDaily.checked;
      cFilterSel.value =
        p && !s && !d
          ? "pings"
          : !p && s && !d
            ? "story"
            : !p && !s && d
              ? "daily"
              : p && s && d
                ? "all_split"
                : "custom";
    };
    cFilterSel?.addEventListener("change", () => {
      if (!cChkPings || !cChkStory || !cChkDaily) return;
      const m = cFilterSel.value;
      if (m === "pings") {
        cChkPings.checked = true;
        cChkStory.checked = false;
        cChkDaily.checked = false;
      } else if (m === "story") {
        cChkPings.checked = false;
        cChkStory.checked = true;
        cChkDaily.checked = false;
      } else if (m === "daily") {
        cChkPings.checked = false;
        cChkStory.checked = false;
        cChkDaily.checked = true;
      } else if (m === "all_split") {
        cChkPings.checked = true;
        cChkStory.checked = true;
        cChkDaily.checked = true;
      }
    });
    [cChkPings, cChkStory, cChkDaily].forEach((el) => el?.addEventListener("change", syncCompassModeFromChecks));

    document.getElementById("set-high-price")?.addEventListener("input", (ev) => {
      const prevEl = document.getElementById("set-high-price-preview");
      if (prevEl) {
        prevEl.innerHTML = formatCurrencyAmountHtml(Number(ev.target.value || 0), getLang());
      }
    });
    document.querySelectorAll("[data-apply-ux-preset]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const p = btn.getAttribute("data-apply-ux-preset") || "smart";
          const res = await api.updateOverlaySettings({ apply_preset: p });
          state.overlaySettings = res.settings;
          toast(`'${p.toUpperCase()}' 프리셋을 적용했습니다.`);
          renderView();
          await reopenSelf();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    const saveAllOverlaySettings = async () => {
      try {
        const chosenSkin = document.getElementById("set-hover-skin").value;
        const chosenDensity = document.getElementById("set-hover-density")?.value || "smart";
        const devGovEl = document.getElementById("set-perf-governor");
        const devCompEl = document.getElementById("set-compositor-backend");
        const devCapEl = document.getElementById("set-capture-backend");
        const devEngEl = document.getElementById("set-engine");
        const showPings = !!document.getElementById("set-compass-pings")?.checked;
        const showStory = !!document.getElementById("set-compass-story")?.checked;
        const showDaily = !!document.getElementById("set-compass-daily")?.checked;
        const res = await api.updateOverlaySettings({
          hover_density: chosenDensity,
          slot_display_mode: document.getElementById("set-slot-display-mode")?.value || "context",
          focus_mode_enabled: !!document.getElementById("set-focus-mode")?.checked,
          track_prof_slots: !!document.getElementById("set-track-prof-slots")?.checked,
          track_cosmetic_slots: !!document.getElementById("set-track-cosmetic-slots")?.checked,
          detail_hold_key: document.getElementById("set-detail-hold-key")?.value || "alt",
          help_hold_key: document.getElementById("set-help-hold-key")?.value || "alt_slash",
          compass_primary_only: !!document.getElementById("set-compass-primary-only")?.checked,
          compass_show_bookmarks: !!document.getElementById("set-compass-show-bookmarks")?.checked,
          high_price: Number(document.getElementById("set-high-price").value),
          future_alpha_pct: Number(rng.value),
          hover_skin: chosenSkin,
          hover_compact: chosenDensity !== "detailed",
          mastery_alpha_pct: Number(mastRng.value),
          capture_visible: document.getElementById("set-capture-visible").checked,
          protect_prof_mats: document.getElementById("set-prot-prof").checked,
          radial_key: document.getElementById("set-radial-key").value,
          map_bookmark_key: document.getElementById("set-map-bm-key").value,
          map_temp_bookmark_key: document.getElementById("set-map-temp-bm-key").value,
          map_bookmark_delete_key: document.getElementById("set-map-del-bm-key").value,
          map_auto_open: document.getElementById("set-map-auto").checked,
          compass_hud_enabled: document.getElementById("set-compass-hud").checked,
          compass_filter_mode: document.getElementById("set-compass-filter-mode")?.value || "pings",
          compass_show_pings: showPings,
          compass_show_story: showStory,
          compass_show_daily: showDaily,
          compass_show_quests: showStory || showDaily,
          compass_display_mode: document.getElementById("set-compass-display-mode")?.value || "always",
          compass_peek_sec: Number(peekRng?.value || 4),
          perf_governor_enabled: devGovEl ? devGovEl.checked : ov.perf_governor_enabled !== false,
          compositor_backend: devCompEl ? devCompEl.value : ov.compositor_backend || "auto",
          capture_backend: devCapEl ? devCapEl.value : ov.capture_backend || "auto",
          hotkey_hud_enabled: document.getElementById("set-hotkey-hud").checked,
          hotkey_hud_corner: document.getElementById("set-hud-corner").value,
          hotkey_hud_alpha_pct: Number(hudRng.value),
          hotkey_hud_auto_collapse_sec: Number(hudColRng.value),
          vision_engine: devEngEl ? devEngEl.value : ov.vision_engine || "opencv_v2",
        });
        state.overlaySettings = res.settings;
        toast("오버레이 설정을 저장했습니다 (수 초 내 게임 오버레이에 자동 반영).");
      } catch (err) {
        toast(err.message, "err");
      }
    };
    document.getElementById("btn-save-overlay-set").addEventListener("click", saveAllOverlaySettings);
    document.getElementById("btn-dev-save-engines")?.addEventListener("click", saveAllOverlaySettings);

    document.querySelectorAll("[data-switch-prof]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const pid = Number(btn.getAttribute("data-switch-prof"));
          await api.switchProfile(pid);
          toast("캐릭터 프로필을 전환했습니다.");
          await loadCoreState();
          await loadCurrentViewData();
          renderView();
          await reopenSelf();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    document.querySelectorAll("[data-delete-prof]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pid = Number(btn.getAttribute("data-delete-prof"));
        const pName = btn.getAttribute("data-delete-prof-name") || `#${pid}`;
        if (
          !window.confirm(
            `'${pName}' 프로필과 해당 캐릭터의 재고·퀘스트·숙련 기록을 삭제할까요?\n(남아 있는 다른 캐릭터 프로필 데이터는 100% 보존됩니다.)`
          )
        ) {
          return;
        }
        try {
          const res = await api.deleteProfile(pid);
          toast(`프로필을 삭제했습니다 (현재 활성: ${res.active?.profile_name || "자동 전환"}).`);
          await loadCoreState();
          await loadCurrentViewData();
          renderView();
          await reopenSelf();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    document.getElementById("btn-create-prof").addEventListener("click", async () => {
      try {
        const rawLvl = String(document.getElementById("np-lvl")?.value ?? "").trim();
        const lvlNum = Number(rawLvl);
        if (!rawLvl || !/^\d+$/.test(rawLvl) || !Number.isInteger(lvlNum) || lvlNum < 1 || lvlNum > 100) {
          toast("초기 레벨은 1~100 사이의 정수로 입력하세요.", "err");
          return;
        }
        await api.createProfile({
          profile_name: document.getElementById("np-name").value.trim(),
          character_key: hasCharacters ? (document.getElementById("np-char")?.value || "") : "",
          character_level: lvlNum,
        });
        toast("새 프로필을 생성했습니다.");
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        closeDrawer();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("btn-create-desktop-shortcut")?.addEventListener("click", async () => {
      try {
        const res = await api.createDesktopShortcut({});
        toast(res.message || "바탕화면에 실행 아이콘을 만들었습니다.");
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("btn-open-hub-from-set")?.addEventListener("click", () => {
      closeDrawer();
      if (openGameHub) openGameHub(true);
    });

    document.getElementById("set-skip-hub")?.addEventListener("change", async (e) => {
      try {
        await api.selectGamePack({ skip_hub_on_startup: e.target.checked });
        toast(
          e.target.checked
            ? "동의 완료된 게임은 다음 실행 시 허브 없이 바로 시작합니다."
            : "다음 실행 시 게임 선택 & 안전 고지 허브를 먼저 표시합니다."
        );
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("set-min-tray")?.addEventListener("change", async (e) => {
      try {
        await api.selectGamePack({ start_minimized_to_tray: e.target.checked });
        toast(
          e.target.checked
            ? "다음 실행부터 Windows 시스템 트레이로 조용히 시작합니다."
            : "다음 실행부터 미니 컨트롤 바와 대시보드를 함께 표시합니다."
        );
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.querySelectorAll("[data-select-game]").forEach((btn) => {
      btn.addEventListener("click", () => {
        closeDrawer();
        if (openGameHub) openGameHub(true);
      });
    });

    document.getElementById("btn-export-personal-backup")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      btn.disabled = true;
      try {
        const data = await api.exportPersonalBackup();
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
        const a = document.createElement("a");
        a.href = url;
        a.download = `play_assistant_personal_backup_${stamp}.json`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1500);
        toast("개인 데이터 JSON 백업 파일을 다운로드했습니다.");
      } catch (err) {
        toast(err.message, "err");
      } finally {
        btn.disabled = false;
      }
    });

    const backupFileInp = document.getElementById("inp-import-personal-backup");
    document.getElementById("btn-import-personal-backup")?.addEventListener("click", () => backupFileInp?.click());
    backupFileInp?.addEventListener("change", async () => {
      const file = backupFileInp.files?.[0];
      if (!file) return;
      const mode = document.getElementById("sel-backup-import-mode")?.value || "merge";
      if (mode === "replace" && !window.confirm(t("settings.backup_replace_confirm"))) {
        backupFileInp.value = "";
        return;
      }
      try {
        const rawText = await file.text();
        const parsed = JSON.parse(rawText);
        const res = await api.importPersonalBackup({ mode, backup: parsed });
        const profCnt = res.restored_counts?.HA_UserProfile ?? 0;
        const stashCnt = res.restored_counts?.HA_StashInventory ?? 0;
        toast(
          t("settings.backup_restored", {
            mode: t(mode === "merge" ? "settings.backup_mode_merge" : "settings.backup_mode_replace"),
            profiles: profCnt,
            stash: stashCnt,
          })
        );
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await reopenSelf();
      } catch (err) {
        toast(t("settings.backup_failed", { err: err.message }), "err");
      } finally {
        backupFileInp.value = "";
      }
    });

    const getPatchMode = () => document.getElementById("sel-set-patch-mode")?.value || "auto";

    document.getElementById("btn-set-auto-onboard")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      const origTxt = btn.textContent;
      btn.disabled = true;
      btn.textContent = t("settings.scanning_applying");
      try {
        const res = await api.onboardingAutoImport({ fallback_starter: true, mode: getPatchMode() });
        toast(res.message || t("settings.auto_onboard_done"));
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = origTxt;
      }
    });

    document.querySelectorAll("[data-apply-patch-path]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const p = btn.getAttribute("data-apply-patch-path") || "";
        const origTxt = btn.textContent;
        btn.disabled = true;
        btn.textContent = "적용 중...";
        try {
          const res = await api.onboardingAutoImport({ path: p, mode: getPatchMode() });
          toast(res.message || "한글패치를 적용했습니다.");
          await loadCoreState();
          await loadCurrentViewData();
          renderView();
          await reopenSelf();
        } catch (err) {
          toast(err.message, "err");
        } finally {
          btn.disabled = false;
          btn.textContent = origTxt;
        }
      });
    });

    const setUploadInp = document.getElementById("inp-set-upload-data");
    const uploadBtn = document.getElementById("btn-set-upload-data");
    uploadBtn?.addEventListener("click", () => setUploadInp?.click());
    setUploadInp?.addEventListener("change", async () => {
      const file = setUploadInp.files?.[0];
      if (!file) return;
      const origTxt = uploadBtn?.textContent || "";
      if (uploadBtn) {
        uploadBtn.disabled = true;
        uploadBtn.textContent = "분석·적용 중...";
      }
      try {
        const b64 = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result || ""));
          reader.onerror = () => reject(new Error("파일을 읽지 못했습니다."));
          reader.readAsDataURL(file);
        });
        const res = await api.onboardingUpload({
          filename: file.name,
          content_base64: b64,
          kind: "auto",
          mode: getPatchMode(),
        });
        toast(res.message || `'${file.name}' 가져오기를 완료했습니다.`);
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      } finally {
        setUploadInp.value = "";
        if (uploadBtn) {
          uploadBtn.disabled = false;
          uploadBtn.textContent = origTxt;
        }
      }
    });

    document.getElementById("btn-set-seed-starter")?.addEventListener("click", async () => {
      try {
        const res = await api.bootstrapStarter();
        toast(`내장 핵심 시드 ${res.imported_items}종을 불러왔습니다.`);
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.querySelectorAll("[data-trans-rollback]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const mode = btn.getAttribute("data-trans-rollback");
        const sha = btn.getAttribute("data-trans-sha") || "";
        try {
          const res = await api.rollbackTranslations({ mode, target_sha: sha });
          toast(`한글패치 번역을 복원했습니다 (${res.reverted_items}종 명칭 되돌림).`);
          await loadCoreState();
          await loadCurrentViewData();
          renderView();
          await reopenSelf();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    document.getElementById("btn-trans-reset-base")?.addEventListener("click", async () => {
      try {
        const res = await api.rollbackTranslations({ mode: "reset_base" });
        toast(`원본 카탈로그 명칭으로 초기화했습니다 (${res.reverted_items}종 복원).`);
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("btn-samp-hk-on")?.addEventListener("click", async () => {
      try {
        await api.setSampleHotkey({ enabled: true, hotkey: "F3", tag: "auto" });
        toast("F3 표본 수집을 켰습니다 (게임 F10 HUD 전환 무충돌).");
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("btn-samp-hk-off")?.addEventListener("click", async () => {
      try {
        await api.setSampleHotkey({ enabled: false, hotkey: "F3", tag: "auto" });
        toast("F3 표본 수집을 껐습니다.");
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.querySelectorAll("[data-set-lang]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (switchUiLanguage) switchUiLanguage(btn.dataset.setLang);
      });
    });
    document.getElementById("btn-set-open-feedback")?.addEventListener("click", () => {
      closeDrawer();
      if (openFeedback) openFeedback();
    });
    if (getLang() !== "ko") {
      translateDomTree(document.getElementById("item-drawer"), getLang());
    }
  } catch (err) {
    document.getElementById("drawer-body").innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
  }
}
