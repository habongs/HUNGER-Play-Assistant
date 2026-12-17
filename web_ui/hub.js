// Multi-Game Selection & Anti-Cheat Risk Disclosure Hub (`v2.0.0`).
// Zero-bloat Lazy-Load UX: shows mandatory safety disclosure on first run / game switch,
// supports 1-click "skip hub next time" fast-pass, and remains accessible anytime from sidebar.

import { api } from "./api.js";

function riskBadgeMeta(pack) {
  if (pack.overlay_policy === "second_screen_only") {
    return {
      cls: "badge-quest",
      modeLabel: "보조 모니터 전용 (인게임 오버레이 차단)",
      riskLabel: "커널 AC 엄격 보호",
    };
  }
  if (pack.risk_level === "low_moderate") {
    return {
      cls: "badge-essential",
      modeLabel: "인게임 오버레이(선택) + 듀얼 모니터",
      riskLabel: "비개입 외부 캡처",
    };
  }
  return {
    cls: "badge-valuable",
    modeLabel: "듀얼 모니터 권장 · 오버레이 선택",
    riskLabel: "EULA 확인 권장",
  };
}

export async function openGameHubModal({ esc, toast, onApplied, forceManual = false }) {
  const backdrop = document.getElementById("hub-modal-backdrop");
  const root = document.getElementById("hub-modal-root");
  if (!backdrop || !root) return;

  let hubData;
  try {
    hubData = await api.hub();
  } catch (err) {
    if (forceManual) toast(err.message, "err");
    return;
  }

  const forceFromUrl = new URLSearchParams(window.location.search).get("hub") === "1";
  if (!forceManual && !forceFromUrl && !hubData.must_show_hub) {
    return;
  }

  let selectedId = hubData.launcher_config?.active_game_id || hubData.active_game_id || "hunger";
  const games = hubData.games || [];
  if (!games.some((g) => g.game_id === selectedId) && games.length > 0) {
    selectedId = games[0].game_id;
  }

  backdrop.classList.remove("hidden");
  root.classList.remove("hidden");

  const canCloseWithoutAck = Boolean(hubData.active_acknowledged);

  function render() {
    const selected = games.find((g) => g.game_id === selectedId) || games[0];
    if (!selected) {
      root.innerHTML = `<div class="hub-dialog"><div class="empty-state">등록된 게임 팩이 없습니다.</div></div>`;
      return;
    }
    const meta = riskBadgeMeta(selected);
    const isCurrentProcessGame = selected.game_id === hubData.active_game_id;
    const showStarterOpt =
      isCurrentProcessGame && hubData.active_item_count === 0 && hubData.has_starter_catalog;

    const cardsHtml = games
      .map((g) => {
        const m = riskBadgeMeta(g);
        const isSel = g.game_id === selected.game_id;
        const genreKo = g.genre === "tactical_fps" ? "전술 FPS / 슈터" : "익스트랙션 / 루터";
        return `
          <button type="button" class="hub-game-card ${isSel ? "selected" : ""}" data-hub-game="${esc(g.game_id)}">
            <div class="row-between" style="width:100%">
              <strong style="font-size:14px; color:var(--text-0)">${esc(g.display_name)}</strong>
              ${
                g.is_active
                  ? '<span class="badge badge-essential">현재 실행 중</span>'
                  : g.acknowledged
                    ? '<span class="badge badge-neutral">동의 완료</span>'
                    : '<span class="badge badge-valuable">신규 확인</span>'
              }
            </div>
            <div class="muted mono" style="font-size:11px; margin-top:2px">
              ${esc(genreKo)} · 통화/단위: ${esc(g.currency_symbol || "-")}
            </div>
            <div style="display:flex; flex-wrap:wrap; gap:5px; margin-top:8px">
              <span class="badge ${m.cls}">${esc(g.anti_cheat_name || "Anti-Cheat")}</span>
              <span class="badge badge-neutral">${esc(m.modeLabel)}</span>
            </div>
          </button>
        `;
      })
      .join("");

    const warningsHtml = (selected.safety_warnings || [])
      .map((w) => `<li>${esc(w)}</li>`)
      .join("");

    const guaranteesHtml = (hubData.core_guarantees_ko || [])
      .map((g) => `<li>${esc(g)}</li>`)
      .join("");

    root.innerHTML = `
      <div class="hub-dialog" role="dialog" aria-modal="true" aria-labelledby="hub-title">
        <div class="hub-header">
          <div>
            <div class="drawer-kicker">MULTI-GAME PLAY ASSISTANT · SAFETY GATE v2.0</div>
            <h2 id="hub-title" style="margin:3px 0 0; font-size:19px; font-weight:800">
              게임 선택 및 안티치트 · 계정 안전 고지
            </h2>
            <div class="muted" style="margin-top:3px">
              선택한 단 1개 게임의 JSON 스펙과 로컬 DB만 메모리에 로드됩니다 (비활성 게임 CPU·RAM 점유 0%).
            </div>
          </div>
          ${
            canCloseWithoutAck
              ? `<button type="button" class="icon-btn" id="btn-hub-close" aria-label="닫기">✕</button>`
              : ""
          }
        </div>

        <div class="hub-body">
          <div>
            <div class="field-label" style="margin-bottom:8px">1. 적용할 게임 프로필 선택</div>
            <div class="hub-game-grid">${cardsHtml}</div>
          </div>

          <div class="hub-safety-box ${selected.overlay_policy === "second_screen_only" ? "strict" : ""}">
            <div class="row-between" style="flex-wrap:wrap; gap:6px">
              <strong style="font-size:13.5px">
                2. [${esc(selected.display_name)}] 안티치트(${esc(selected.anti_cheat_name)}) 및 밴 위험성 안내
              </strong>
              <span class="badge ${meta.cls}">${esc(meta.modeLabel)}</span>
            </div>
            <p style="margin:8px 0; font-size:12.5px; color:var(--text-1); line-height:1.55">
              ${esc(selected.safety_summary_ko)}
            </p>
            <ul class="hub-list">${warningsHtml}</ul>
            <details style="margin-top:8px">
              <summary class="muted" style="cursor:pointer; font-weight:700">
                공통 엔진 무개입 보안 원칙 (코드 레벨 강제 사항 보기)
              </summary>
              <ul class="hub-list" style="margin-top:6px">${guaranteesHtml}</ul>
            </details>
          </div>

          <div class="hub-consent-box">
            <label class="hub-check-row">
              <input type="checkbox" id="hub-chk-accept" ${selected.acknowledged ? "checked" : ""} />
              <span>
                <strong>[필수]</strong> 위 안티치트 위험성 안내와 비전투 보조 원칙을 확인했으며, 서드파티 보조 프로그램 사용에 따른 약관(EULA)상 최종 책임이 사용자 본인에게 있음에 동의합니다.
              </span>
            </label>
            <label class="hub-check-row">
              <input type="checkbox" id="hub-chk-skip" ${hubData.launcher_config?.skip_hub_on_startup !== false ? "checked" : ""} />
              <span>
                다음 실행부터 이 화면을 건너뛰고 선택한 게임으로 바로 시작 <span class="muted">(좌측 하단 [게임 전환 · 안전 고지]에서 언제든 변경 가능)</span>
              </span>
            </label>
            ${
              showStarterOpt
                ? `<label class="hub-check-row">
                    <input type="checkbox" id="hub-chk-starter" checked />
                    <span>현재 DB가 비어 있습니다 — <strong>${esc(selected.display_name)} 샘플 카탈로그</strong>를 즉시 불러와 시작하기</span>
                  </label>`
                : ""
            }
          </div>
        </div>

        <div class="hub-footer">
          <div class="muted mono" style="font-size:11.5px">
            ${
              isCurrentProcessGame
                ? `현재 활성 프로세스: ${esc(selected.display_name)}`
                : `전환 예약: 저장 후 PlayAssistant를 재실행하면 ${esc(selected.display_name)} 전용 DB로 기동합니다.`
            }
          </div>
          <div style="display:flex; gap:8px">
            ${
              canCloseWithoutAck
                ? `<button type="button" class="btn btn-ghost" id="btn-hub-cancel">취소</button>`
                : ""
            }
            <button type="button" class="btn btn-primary" id="btn-hub-confirm">
              ${isCurrentProcessGame ? `동의 후 ${esc(selected.display_name)} 시작` : `동의 후 ${esc(selected.display_name)} 즉시 전환`}
            </button>
          </div>
        </div>
      </div>
    `;

    root.querySelectorAll("[data-hub-game]").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectedId = btn.getAttribute("data-hub-game");
        render();
      });
    });

    const closeFn = () => {
      if (!canCloseWithoutAck) return;
      backdrop.classList.add("hidden");
      root.classList.add("hidden");
    };
    document.getElementById("btn-hub-close")?.addEventListener("click", closeFn);
    document.getElementById("btn-hub-cancel")?.addEventListener("click", closeFn);

    document.getElementById("btn-hub-confirm")?.addEventListener("click", async () => {
      const accepted = document.getElementById("hub-chk-accept")?.checked;
      if (!accepted) {
        toast("계속하려면 [필수] 안티치트 및 책임 고지 동의란에 체크해 주세요.", "err");
        return;
      }
      const skipNext = Boolean(document.getElementById("hub-chk-skip")?.checked);
      const bootStarter = Boolean(document.getElementById("hub-chk-starter")?.checked);
      try {
        const res = await api.acknowledgeHub({
          game_id: selected.game_id,
          accepted_risk: true,
          skip_hub_on_startup: skipNext,
          bootstrap_starter: bootStarter,
          relaunch_now: !isCurrentProcessGame,
        });
        if (window.location.search.includes("hub=1")) {
          window.history.replaceState({}, "", "/");
        }
        backdrop.classList.add("hidden");
        root.classList.add("hidden");
        if (res.requires_restart) {
          toast(
            res.relaunched
              ? `'${selected.display_name}' 모드로 새 어시스턴트 인스턴스를 기동했습니다.`
              : `'${selected.display_name}' 안전 동의 및 기본 게임 설정이 저장되었습니다. 재실행 시 적용됩니다.`
          );
        } else {
          const extra = res.bootstrapped_items ? ` (샘플 ${res.bootstrapped_items}종 로드됨)` : "";
          toast(`${selected.display_name} 어시스턴트가 준비되었습니다${extra}.`);
        }
        if (onApplied) await onApplied(res);
      } catch (err) {
        toast(err.message, "err");
      }
    });
  }

  render();
}
