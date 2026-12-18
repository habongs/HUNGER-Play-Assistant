// Settings, Overlay Controls, Preflight, Multi-Game Pack & Translation Rollback Drawer (`v2.0.0`).
// Extracted from `web_ui/app.js` for clean domain modularization.

import { api } from "./api.js";

export async function renderSettingsDrawer({
  state,
  esc,
  toast,
  closeDrawer,
  loadCoreState,
  loadCurrentViewData,
  renderView,
  openGameHub,
}) {
  state.drawerMode = "settings";
  document.getElementById("drawer-backdrop").classList.remove("hidden");
  document.getElementById("item-drawer").classList.remove("hidden");
  document.getElementById("drawer-kicker").textContent = "SETTINGS · ADVANCED";
  document.getElementById("drawer-title").textContent = "설정 · 고급";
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
    });

  try {
    const [ov, samp, preflight, games, transHist, onboard] = await Promise.all([
      api.overlaySettings(),
      api.samples().catch(() => null),
      api.preflight().catch(() => null),
      api.games().catch(() => null),
      api.translationHistory().catch(() => null),
      api.onboardingStatus(false).catch(() => null),
    ]);
    state.overlaySettings = ov;
    state.samples = samp;
    state.preflight = preflight;
    state.gamePacks = games;
    state.translationHistory = transHist;

    const overlayAllowed = state.health?.game?.overlay_permitted !== false;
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

    document.getElementById("drawer-body").innerHTML = `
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
        <label class="field-label" style="display:block; margin:10px 0">
          고가 기준 (파란 테두리 · ${esc(state.health?.game?.currency_symbol || "단위")}/개)
          <input id="set-high-price" class="text-input mono" type="number" min="1" value="${ov.high_price}" style="margin-top:4px; width:100%" />
        </label>

        <div style="margin-bottom:12px">
          <div class="row-between">
            <span class="field-label">미래 퀘스트 테두리 불투명도</span>
            <span class="mono" id="set-alpha-val" style="color:#FBBF24; font-weight:700">${ov.future_alpha_pct}%</span>
          </div>
          <div class="range-row" style="margin-top:4px">
            <input id="set-alpha" type="range" min="10" max="100" step="5" value="${ov.future_alpha_pct}" />
          </div>
        </div>

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:10px">
          <input id="set-compact" type="checkbox" ${ov.hover_compact ? "checked" : ""} />
          <span><strong>0.8초 컴팩트 Verdict 호버 카드</strong> (핵심 결론 우선)</span>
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

        <label class="field-label" style="display:block; margin-bottom:12px">
          인게임 지도 영구 북마크 단축키 (] 지도 열린 동안만 작동 · 60%/텐키리스 지원)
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

        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; margin-bottom:8px">
          <input id="set-hotkey-hud" type="checkbox" ${ov.hotkey_hud_enabled !== false ? "checked" : ""} />
          <span><strong>단축키 안내 HUD</strong> (반투명 · 클릭 통과 · 게임 활성 시 표시)</span>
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

        <label class="field-label" style="display:block; margin-bottom:12px">
          비전 인식 엔진 (Zero-OpenCV 자체 SIMD)
          <select id="set-engine" class="select-input" style="margin-top:4px; width:100%">
            <option value="opencv_v2" ${ov.vision_engine === "opencv_v2" ? "selected" : ""}>자체 경량 비전 엔진 (Native SIMD · 권장)</option>
            <option value="legacy" ${ov.vision_engine === "legacy" ? "selected" : ""}>기본 레거시 엔진 (표준)</option>
          </select>
        </label>

        <button type="button" class="btn btn-primary" id="btn-save-overlay-set" style="width:100%">오버레이 설정 적용</button>
      </div>

      <div class="settings-section">
        <h3>새 캐릭터 프로필 추가</h3>
        <div style="display:flex; flex-direction:column; gap:8px">
          <input id="np-name" class="text-input" placeholder="프로필 별명 (예: 부캐 에바)" />
          <div style="display:grid; grid-template-columns:1fr 90px; gap:8px">
            <select id="np-char" class="select-input">
              <option value="gabriel">가브리엘</option>
              <option value="eva">에바</option>
              <option value="hugo">휴고</option>
              <option value="marie">마리</option>
              <option value="otto">오토</option>
              <option value="serine">세린</option>
            </select>
            <input id="np-lvl" class="text-input mono" type="number" min="1" max="100" value="1" />
          </div>
          <button type="button" class="btn btn-ghost" id="btn-create-prof">프로필 생성</button>
        </div>
      </div>

      <div class="settings-section">
        <div class="row-between" style="margin-bottom:6px">
          <h3 style="margin:0">환경 자가진단 · 게임 팩 · 안전 허브</h3>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-ghost btn-sm" id="btn-create-desktop-shortcut">바탕화면 아이콘</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-open-hub-from-set">안전 허브 열기</button>
          </div>
        </div>
        <div style="display:flex; flex-direction:column; gap:6px; margin-bottom:10px">${pfRows || '<div class="muted">진단 정보 없음</div>'}</div>
        <div style="display:flex; flex-direction:column; gap:4px; margin-bottom:10px">${packRows}</div>
        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; font-size:12px; margin-bottom:6px">
          <input id="set-skip-hub" type="checkbox" ${launcherCfg.skip_hub_on_startup ? "checked" : ""} />
          <span><strong>실행 시 안전 동의가 완료된 기본 게임으로 바로 시작</strong> (허브 팝업 생략)</span>
        </label>
        <label style="display:flex; align-items:center; gap:8px; cursor:pointer; font-size:12px">
          <input id="set-min-tray" type="checkbox" ${launcherCfg.start_minimized_to_tray ? "checked" : ""} />
          <span><strong>PlayAssistant.exe 실행 시 시스템 트레이로 조용히 시작</strong></span>
        </label>
      </div>

      <div class="settings-section">
        <div class="row-between" style="margin-bottom:6px">
          <h3 style="margin:0">데이터 & 한글패치 가져오기 (웹 1클릭)</h3>
          <span class="badge ${(onboard?.active_item_count || 0) > 0 ? "badge-essential" : "badge-quest"}">
            활성 아이템 ${onboard?.active_item_count ?? 0}종
          </span>
        </div>
        <div class="muted" style="font-size:11.5px; margin-bottom:8px">
          구형 고급 창을 열지 않고 브라우저에서 <code>items_db.json</code>, 어시스턴트/한글패치 <code>.zip</code>, 또는 스팀 <code>Game.locres</code>를 바로 연결합니다.
          ${
            onboard
              ? `<div style="margin-top:4px; color:var(--text-1)">감지됨: 아이템 후보 ${(onboard.items_candidates || []).length}건 · 한글패치 후보 ${(onboard.patch_candidates || []).length}건 · 스팀 locres ${(onboard.steam_locres || []).length}건</div>`
              : ""
          }
        </div>
        <div class="chip-row" style="gap:6px; flex-wrap:wrap">
          <button type="button" class="btn btn-primary btn-sm" id="btn-set-auto-onboard">다운로드·스팀 자동 세팅</button>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-set-upload-data">파일 직접 선택 (.json/.zip/.locres)</button>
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

      <details class="settings-section">
        <summary style="cursor:pointer; font-weight:700; color:var(--text-1)">고급 · 개발자 도구 (표본 수집 ${sampleCount}장 · 시스템)</summary>
        <div style="margin-top:10px; display:flex; flex-direction:column; gap:8px">
          <div class="muted mono" style="font-size:11.5px">
            버전: v${esc(state.health?.version || "-")} · 비전: ${esc(state.health?.runtime?.vision_backend || "native_simd")} · 오버레이: ${esc(state.health?.runtime?.overlay_engine || "native_argb_layered")} · DB: ${esc(state.health?.runtime?.db_revision || "-")}
          </div>
          <div class="chip-row" style="gap:6px">
            <button type="button" class="btn btn-ghost btn-sm" id="btn-samp-hk-on">F3 표본 수집 켜기</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-samp-hk-off">끄기</button>
          </div>
          <div class="muted" style="font-size:11.5px">한글패치·ZIP 가져오기 및 진단 창은 미니 컨트롤 바의 [⚙ 고급] 버튼에서 열 수 있습니다.</div>
        </div>
      </details>
    `;

    const rng = document.getElementById("set-alpha");
    rng.addEventListener("input", () => {
      document.getElementById("set-alpha-val").textContent = `${rng.value}%`;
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

    document.getElementById("btn-save-overlay-set").addEventListener("click", async () => {
      try {
        const res = await api.updateOverlaySettings({
          high_price: Number(document.getElementById("set-high-price").value),
          future_alpha_pct: Number(rng.value),
          hover_compact: document.getElementById("set-compact").checked,
          protect_prof_mats: document.getElementById("set-prot-prof").checked,
          radial_key: document.getElementById("set-radial-key").value,
          map_bookmark_key: document.getElementById("set-map-bm-key").value,
          hotkey_hud_enabled: document.getElementById("set-hotkey-hud").checked,
          hotkey_hud_corner: document.getElementById("set-hud-corner").value,
          hotkey_hud_alpha_pct: Number(hudRng.value),
          hotkey_hud_auto_collapse_sec: Number(hudColRng.value),
          vision_engine: document.getElementById("set-engine").value,
        });
        state.overlaySettings = res.settings;
        toast("오버레이 설정을 저장했습니다 (수 초 내 게임 오버레이에 자동 반영).");
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("btn-create-prof").addEventListener("click", async () => {
      try {
        await api.createProfile({
          profile_name: document.getElementById("np-name").value.trim(),
          character_key: document.getElementById("np-char").value,
          character_level: Number(document.getElementById("np-lvl").value || 1),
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

    document.getElementById("btn-set-auto-onboard")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      btn.disabled = true;
      try {
        const res = await api.onboardingAutoImport({ fallback_starter: true, mode: "korean" });
        toast(res.message || "자동 데이터 세팅을 완료했습니다.");
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      } finally {
        btn.disabled = false;
      }
    });

    const setUploadInp = document.getElementById("inp-set-upload-data");
    document.getElementById("btn-set-upload-data")?.addEventListener("click", () => setUploadInp?.click());
    setUploadInp?.addEventListener("change", async () => {
      const file = setUploadInp.files?.[0];
      if (!file) return;
      try {
        const b64 = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result || ""));
          reader.onerror = () => reject(new Error("파일을 읽지 못했습니다."));
          reader.readAsDataURL(file);
        });
        const res = await api.onboardingUpload({ filename: file.name, content_base64: b64, kind: "auto", mode: "korean" });
        toast(res.message || `'${file.name}' 가져오기를 완료했습니다.`);
        await loadCoreState();
        await loadCurrentViewData();
        renderView();
        await reopenSelf();
      } catch (err) {
        toast(err.message, "err");
      } finally {
        setUploadInp.value = "";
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
  } catch (err) {
    document.getElementById("drawer-body").innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
  }
}
