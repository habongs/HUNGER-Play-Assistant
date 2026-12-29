"""Lightweight Native Desktop Pre-Launch Game Selection & Anti-Cheat Safety Hub (`v2.1.0`).

Runs BEFORE any game-specific module, vision worker, or SQLite DB is loaded:
  1. Shows discovered game packs (`HUNGER`, `Escape from Tarkov`, `Call of Duty / Tactical FPS`, etc.)
  2. Displays the selected game's Anti-Cheat risk disclosure & permitted mode (`allowed_opt_in` vs `second_screen_only`)
  3. Requires explicit consent checkbox before launching
  4. Lets the user opt into:
       - `다음 실행부터 이 게임으로 허브 없이 바로 시작` (`skip_hub_on_startup`)
       - `시작 시 미니 바를 숨기고 Windows 시스템 트레이로 상주` (`start_minimized_to_tray`)
  5. Gracefully returns `None` if Tcl/Tk is unavailable in a headless environment so the caller
     can fall back to the Web UI Safety Hub modal without crashing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.safety_gate import acknowledge_game_safety, evaluate_hub_state


@dataclass(frozen=True)
class NativeHubDecision:
    accepted: bool
    game_id: str
    minimized_tray: bool
    skip_hub_on_startup: bool


def run_native_launch_hub(
    *,
    config_path: str | Path | None = None,
    initial_game_id: str | None = None,
) -> NativeHubDecision | None:
    """Open the native dark Tkinter Pre-Launch Hub and return the user's decision.

    Returns ``None`` ONLY if Tkinter cannot initialize on the host machine (headless fallback).
    Returns ``NativeHubDecision(accepted=False, ...)`` if the user closed/cancelled the dialog.
    """
    try:
        import tkinter as tk
    except Exception:
        return None

    hub_state = evaluate_hub_state(config_path=config_path)
    games: list[dict[str, Any]] = list(hub_state.get("games") or [])
    if not games:
        return None

    cfg = hub_state.get("launcher_config") or {}
    default_gid = (initial_game_id or cfg.get("active_game_id") or "hunger").strip().lower()
    if not any(g["game_id"] == default_gid for g in games):
        default_gid = str(games[0]["game_id"])

    try:
        root = tk.Tk()
    except Exception:
        return None

    BG_0 = "#090D13"
    BG_1 = "#101622"
    BG_2 = "#161F2F"
    BG_SEL = "#13293D"
    BORDER = "#263549"
    ACCENT = "#38BDF8"
    GREEN = "#53F291"
    RED = "#FF6068"
    AMBER = "#FBBF24"
    FG_0 = "#F1F5F9"
    FG_1 = "#CBD5E1"
    FG_2 = "#8A9BB2"

    root.title("Play Assistant · 게임 선택 및 안티치트 안전 고지")
    root.configure(bg=BG_0)
    root.minsize(720, 560)

    # Center on primary screen with generous height & taskbar clearance so bottom buttons never clip
    root.update_idletasks()
    sw = root.winfo_screenwidth() or 1920
    sh = root.winfo_screenheight() or 1080
    win_w = min(880, max(740, sw - 64))
    win_h = min(700, max(580, sh - 88))
    wrap_w = max(620, win_w - 84)
    px = max(20, (sw - win_w) // 2)
    py = max(18, (max(win_h, sh - 44) - win_h) // 2)
    root.geometry(f"{win_w}x{win_h}+{px}+{py}")

    selected_var = tk.StringVar(value=default_gid)
    accept_var = tk.BooleanVar(value=False)
    skip_var = tk.BooleanVar(value=bool(cfg.get("skip_hub_on_startup", True)))
    tray_var = tk.BooleanVar(value=bool(cfg.get("start_minimized_to_tray", False)))
    status_var = tk.StringVar(value="")

    result_holder: list[NativeHubDecision] = []

    # Header
    hdr = tk.Frame(root, bg=BG_1, padx=22, pady=15, highlightthickness=1, highlightbackground=BORDER)
    hdr.pack(side="top", fill="x")
    tk.Label(
        hdr,
        text="MULTI-GAME PLAY ASSISTANT · SAFETY GATE",
        bg=BG_1,
        fg=ACCENT,
        font=("맑은 고딕", 8, "bold"),
    ).pack(anchor="w")
    tk.Label(
        hdr,
        text="적용 게임 선택 및 안티치트 · 밴 위험성 사전 고지",
        bg=BG_1,
        fg=FG_0,
        font=("맑은 고딕", 14, "bold"),
    ).pack(anchor="w", pady=(2, 0))
    tk.Label(
        hdr,
        text="선택한 단 1개 게임의 JSON 프로필과 로컬 DB만 메모리에 로드합니다 (제3자 도구 사용 시 각 게임 약관 확인 필요).",
        bg=BG_1,
        fg=FG_2,
        font=("맑은 고딕", 9),
    ).pack(anchor="w", pady=(2, 0))

    # Pack footer (`side="bottom"`) BEFORE `body` (`expand=True`) so Tkinter never squeezes or clips bottom buttons!
    footer = tk.Frame(root, bg=BG_1, padx=22, pady=14, highlightthickness=1, highlightbackground=BORDER)
    footer.pack(fill="x", side="bottom")

    tk.Label(footer, textvariable=status_var, bg=BG_1, fg=RED, font=("맑은 고딕", 9, "bold")).pack(side="left")

    btn_start = tk.Button(
        footer,
        text="동의 후 시작",
        bg=ACCENT,
        fg="#04111D",
        activebackground=GREEN,
        activeforeground="#04111D",
        relief="flat",
        font=("맑은 고딕", 10, "bold"),
        padx=20,
        pady=7,
        cursor="hand2",
    )
    btn_start.pack(side="right")

    btn_cancel = tk.Button(
        footer,
        text="종료",
        bg=BG_2,
        fg=FG_1,
        activebackground=BORDER,
        activeforeground=FG_0,
        relief="flat",
        font=("맑은 고딕", 9),
        padx=16,
        pady=7,
        cursor="hand2",
    )
    btn_cancel.pack(side="right", padx=(0, 8))

    body = tk.Frame(root, bg=BG_0, padx=22, pady=14)
    body.pack(side="top", fill="both", expand=True)

    tk.Label(body, text="1. 실행할 게임 선택", bg=BG_0, fg=FG_1, font=("맑은 고딕", 9, "bold")).pack(anchor="w")

    cards_row = tk.Frame(body, bg=BG_0, pady=8)
    cards_row.pack(fill="x")

    card_widgets: dict[str, tk.Frame] = {}

    safety_frame = tk.Frame(body, bg=BG_1, padx=16, pady=12, highlightthickness=1, highlightbackground=ACCENT)
    safety_frame.pack(fill="x", pady=(6, 12))

    safety_title_var = tk.StringVar()
    safety_mode_var = tk.StringVar()
    safety_desc_var = tk.StringVar()
    safety_bullets_var = tk.StringVar()

    s_top = tk.Frame(safety_frame, bg=BG_1)
    s_top.pack(fill="x")
    tk.Label(s_top, textvariable=safety_title_var, bg=BG_1, fg=FG_0, font=("맑은 고딕", 10, "bold")).pack(side="left")
    mode_badge = tk.Label(s_top, textvariable=safety_mode_var, bg=BG_2, fg=GREEN, font=("맑은 고딕", 8, "bold"), padx=7, pady=2)
    mode_badge.pack(side="right")

    tk.Label(
        safety_frame,
        textvariable=safety_desc_var,
        bg=BG_1,
        fg=FG_1,
        justify="left",
        anchor="w",
        wraplength=wrap_w,
        font=("맑은 고딕", 9),
    ).pack(fill="x", pady=(6, 4))

    tk.Label(
        safety_frame,
        textvariable=safety_bullets_var,
        bg=BG_1,
        fg=FG_2,
        justify="left",
        anchor="w",
        wraplength=wrap_w,
        font=("맑은 고딕", 8),
    ).pack(fill="x")

    consent_frame = tk.Frame(body, bg=BG_2, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER)
    consent_frame.pack(fill="x")

    tk.Checkbutton(
        consent_frame,
        text="[필수] 위 안티치트 위험성 고지 및 비전투 원칙을 확인했으며, 서드파티 툴 사용 책임이 본인에게 있음에 동의합니다.",
        variable=accept_var,
        bg=BG_2,
        fg=FG_0,
        selectcolor=BG_0,
        activebackground=BG_2,
        activeforeground=FG_0,
        font=("맑은 고딕", 9, "bold"),
        anchor="w",
    ).pack(fill="x", pady=2)

    tk.Checkbutton(
        consent_frame,
        text="다음 실행부터 이 허브를 건너뛰고 선택한 게임으로 바로 시작 (트레이/사이드바에서 언제든 게임 전환 가능)",
        variable=skip_var,
        bg=BG_2,
        fg=FG_1,
        selectcolor=BG_0,
        activebackground=BG_2,
        activeforeground=FG_0,
        font=("맑은 고딕", 9),
        anchor="w",
    ).pack(fill="x", pady=2)

    tk.Checkbutton(
        consent_frame,
        text="시작 시 플로팅 미니 바를 숨기고 Windows 시스템 트레이로 조용히 상주 (단축키·웹 대시보드 유지)",
        variable=tray_var,
        bg=BG_2,
        fg=FG_1,
        selectcolor=BG_0,
        activebackground=BG_2,
        activeforeground=FG_0,
        font=("맑은 고딕", 9),
        anchor="w",
    ).pack(fill="x", pady=2)

    def _select_game(gid: str) -> None:
        selected_var.set(gid)
        status_var.set("")
        g = next((x for x in games if x["game_id"] == gid), games[0])
        accept_var.set(bool(g.get("acknowledged", False)))

        is_second_only = g.get("overlay_policy") == "second_screen_only"
        safety_title_var.set(f"2. [{g['display_name']}] 안티치트: {g.get('anti_cheat_name') or 'Anti-Cheat'}")
        if is_second_only:
            safety_mode_var.set("보조 모니터 전용 (인게임 오버레이 자동 차단)")
            mode_badge.configure(fg=RED)
            safety_frame.configure(highlightbackground=RED)
        else:
            safety_mode_var.set("듀얼 모니터 + 선택적 오버레이(F6)")
            mode_badge.configure(fg=GREEN)
            safety_frame.configure(highlightbackground=ACCENT)

        safety_desc_var.set(str(g.get("safety_summary_ko") or ""))
        bullets = [f"• {b}" for b in (g.get("safety_warnings") or [])]
        bullets.append("• 공통 보장: 메모리·DLL·패킷·파일 접근 0% · 매크로/저수준 훅 0% · 전투 보조 0%")
        safety_bullets_var.set("\n".join(bullets))
        btn_start.configure(text=f"동의 후 {g['display_name']} 시작")

        for cid, cframe in card_widgets.items():
            sel = cid == gid
            bg_c = BG_SEL if sel else BG_2
            cframe.configure(bg=bg_c, highlightbackground=(ACCENT if sel else BORDER), highlightthickness=(2 if sel else 1))
            for child in cframe.winfo_children():
                child.configure(bg=bg_c)

    for idx, g in enumerate(games):
        gid = str(g["game_id"])
        cf = tk.Frame(cards_row, bg=BG_2, padx=12, pady=8, cursor="hand2", highlightthickness=1, highlightbackground=BORDER)
        cf.grid(row=0, column=idx, sticky="nsew", padx=(0 if idx == 0 else 8, 0))
        cards_row.columnconfigure(idx, weight=1)
        t_lbl = tk.Label(cf, text=str(g["display_name"]), bg=BG_2, fg=FG_0, font=("맑은 고딕", 10, "bold"), anchor="w", cursor="hand2")
        t_lbl.pack(fill="x")
        ac_lbl = tk.Label(
            cf,
            text=f"{g.get('anti_cheat_name') or 'AC'} · {g.get('currency_symbol') or '-'}",
            bg=BG_2,
            fg=AMBER if g.get("overlay_policy") == "second_screen_only" else FG_2,
            font=("맑은 고딕", 8),
            anchor="w",
            cursor="hand2",
        )
        ac_lbl.pack(fill="x", pady=(2, 0))
        for w in (cf, t_lbl, ac_lbl):
            w.bind("<Button-1>", lambda _e, target_id=gid: _select_game(target_id))
        card_widgets[gid] = cf

    def _on_confirm() -> None:
        if not accept_var.get():
            status_var.set("⚠ [필수] 안티치트 위험성 및 사용자 책임 동의에 체크해 주세요.")
            return
        gid = selected_var.get()
        acknowledge_game_safety(
            game_id=gid,
            accepted_risk=True,
            skip_hub_on_startup=bool(skip_var.get()),
            start_minimized_to_tray=bool(tray_var.get()),
            config_path=config_path,
        )
        result_holder.append(
            NativeHubDecision(
                accepted=True,
                game_id=gid,
                minimized_tray=bool(tray_var.get()),
                skip_hub_on_startup=bool(skip_var.get()),
            )
        )
        root.destroy()

    def _on_cancel() -> None:
        result_holder.append(
            NativeHubDecision(
                accepted=False,
                game_id=selected_var.get(),
                minimized_tray=bool(tray_var.get()),
                skip_hub_on_startup=bool(skip_var.get()),
            )
        )
        root.destroy()

    btn_start.configure(command=_on_confirm)
    btn_cancel.configure(command=_on_cancel)
    root.protocol("WM_DELETE_WINDOW", _on_cancel)
    root.bind("<Escape>", lambda _e: _on_cancel())

    _select_game(default_gid)
    root.lift()
    root.focus_force()
    root.mainloop()

    if result_holder:
        return result_holder[0]
    return NativeHubDecision(accepted=False, game_id=default_gid, minimized_tray=False, skip_hub_on_startup=False)
