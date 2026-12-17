"""Character & Build Growth Guide window (v0.7.0).

Strictly non-combat utility/farming/carry/crafting guidance:
- Profile-scoped builds with customizable name, color, step order, and target rank.
- Mastery hover preview card showing next investment priority / reason / current->target rank / prerequisites.
- Optional compare mode showing other enabled builds' color badges.
- One-shot Mastery screen PNG verification (distinguishes Mastery Overview w/ 0 points vs Node view;
  never guesses coordinates or invested ranks on overview screens).
- Rule-accurate guidance tabs for Abilities (auto Lv 3/6/9), XP milestones, and Professions (2 slots, 1..300 tiers).
"""

from __future__ import annotations

from concurrent.futures import CancelledError
from pathlib import Path
from queue import Empty, SimpleQueue
import sys
from threading import Event, Thread
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk

from growth import (
    BUILD_COLOR_PRESETS,
    GrowthGuide,
    analyze_mastery_screen,
    capture_active_window_mastery_node,
    match_mastery_node_path,
)
from growth_overlay import GrowthOverlay
from planner_ui import table
from core.win32_window import get_active_window_bounds


def _analyze_mastery_worker(path, db_path, profile_id, compare_mode, cancel, out_q):
    from store import Store

    st = None
    try:
        st = Store(db_path)
        st.active_profile_id = profile_id
        res = analyze_mastery_screen(path, st, cancel=cancel)
        node = match_mastery_node_path(path, st, compare_mode=compare_mode, cancel=cancel)
        out_q.put((res, node, None, None, None))
    except CancelledError:
        out_q.put((None, None, None, None, "cancelled"))
    except Exception as exc:
        out_q.put((None, None, None, None, str(exc)))
    finally:
        if st is not None:
            st.db.close()


def _live_mastery_node_worker(db_path, profile_id, target, compare_mode, cancel, out_q):
    from store import Store

    st = None
    try:
        st = Store(db_path)
        st.active_profile_id = profile_id
        node, bounds, hwnd = capture_active_window_mastery_node(
            st, target=target, compare_mode=compare_mode, cancel=cancel
        )
        out_q.put((None, node, bounds, hwnd, None))
    except CancelledError:
        out_q.put((None, None, None, None, "cancelled"))
    except Exception as exc:
        out_q.put((None, None, None, None, str(exc)))
    finally:
        if st is not None:
            st.db.close()


class GrowthWindow:
    """Dedicated growth guide window; build colors are scoped ONLY to growth menus."""

    def __init__(self, app):
        self.app = app
        self.s = app.s
        self.guide = GrowthGuide(self.s)
        self.win = tk.Toplevel(app.root)
        self.win.title("HUNGER · 캐릭터 성장 · 숙련 빌드 가이드 (비전투)")
        self.win.geometry("1120x740")
        self.win.minsize(860, 580)
        self.win.protocol("WM_DELETE_WINDOW", self.close)

        self._ocr_cancel = None
        self._ocr_timer = None
        self._live_wait_timer = None
        self._window_targets = []
        self._last_node_match = None
        self.overlay = GrowthOverlay(app.root)
        self._builds: list[dict] = []
        self._evals = []
        self._skills_alloc: list[dict] = []
        self.win.bind("<Escape>", lambda _: self.hide_overlay())
        self.win.bind("<Unmap>", lambda _: self._cancel_pending())

        header = ttk.Frame(self.win, padding=(12, 10, 12, 4))
        header.pack(fill="x")
        self.header_var = tk.StringVar()
        ttk.Label(header, textvariable=self.header_var, style="Heading.TLabel").pack(side="left")
        ttk.Button(header, text="오버레이 숨김 (Esc)", command=self.hide_overlay).pack(side="right", padx=3)
        self.live_node_btn = ttk.Button(
            header, text="활성 창 숙련 노드 1회 읽기", command=self.inspect_live_mastery_node
        )
        self.live_node_btn.pack(side="right", padx=3)
        ttk.Button(header, text="숙련 화면 PNG 판별 (1회)", command=self.inspect_mastery_png).pack(side="right", padx=3)
        ttk.Button(header, text="새로 고침", command=self.refresh).pack(side="right", padx=3)
        self.target_var = tk.StringVar(value="HUNGER 자동 선택")
        self.target_combo = ttk.Combobox(
            header, state="readonly", width=24, textvariable=self.target_var, values=["HUNGER 자동 선택"]
        )
        self.target_combo.pack(side="right", padx=6)
        self.target_combo.bind("<Button-1>", self._refresh_window_targets)

        self.banner_var = tk.StringVar(
            value="빌드 색상은 성장 메뉴 전용이며 퀘스트 우선순위 테두리와 구분됩니다. 비전투 유틸·파밍·보관·제작 기준만 안내합니다."
        )
        ttk.Label(self.win, textvariable=self.banner_var, wraplength=1060, padding=(12, 0, 12, 6), foreground="#15524b").pack(
            anchor="w"
        )

        nb = ttk.Notebook(self.win)
        nb.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        tab_mastery = ttk.Frame(nb, padding=8)
        tab_menus = ttk.Frame(nb, padding=8)
        tab_sources = ttk.Frame(nb, padding=8)
        nb.add(tab_mastery, text="숙련 빌드 · 투자 순서")
        nb.add(tab_menus, text="능력 · 경험치 · 직업 규칙")
        nb.add(tab_sources, text="검증 근거 · 출처")

        self._build_mastery_tab(tab_mastery)
        self._build_menus_tab(tab_menus)
        self._build_sources_tab(tab_sources)
        self.refresh()

    def _build_mastery_tab(self, page):
        bar = ttk.Frame(page)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="활성 빌드").pack(side="left")
        self.build_var = tk.StringVar()
        self.build_combo = ttk.Combobox(bar, state="readonly", width=26, textvariable=self.build_var)
        self.build_combo.pack(side="left", padx=6)
        self.build_combo.bind("<<ComboboxSelected>>", self._on_switch_build)

        self.color_swatch = tk.Label(bar, text="   ", bg="#14B8A6", relief="solid", bd=1)
        self.color_swatch.pack(side="left", padx=(2, 8))

        self.compare_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="비교 보기 (타 빌드 배지 표시)", variable=self.compare_var, command=self._update_hover_preview).pack(
            side="left", padx=6
        )

        ttk.Label(bar, text="잔여 포인트").pack(side="left", padx=(12, 4))
        self.points_var = tk.StringVar(value="0")
        ttk.Entry(bar, textvariable=self.points_var, width=5, justify="right").pack(side="left")
        ttk.Button(bar, text="포인트 반영", command=self._save_points).pack(side="left", padx=(4, 10))
        ttk.Button(bar, text="빌드 이름/색상 편집", command=self._edit_build_meta).pack(side="right", padx=3)
        ttk.Button(bar, text="새 커스텀 빌드", command=self._new_custom_build).pack(side="right", padx=3)

        pane = ttk.Panedwindow(page, orient="horizontal")
        pane.pack(fill="both", expand=True)

        left = ttk.Frame(pane)
        pane.add(left, weight=3)
        self.tree = table(
            left,
            [
                ("order", "순서", 44),
                ("branch", "계열", 95),
                ("skill", "숙련 노드", 190),
                ("rank", "현재→목표", 84),
                ("status", "투자 우선순위 / 상태", 155),
                ("prereq", "선행 조건", 185),
                ("ver", "검증", 62),
            ],
            height=13,
        )
        self.tree.bind("<<TreeviewSelect>>", self._update_hover_preview)

        edit_bar = ttk.Frame(left, padding=(10, 4))
        edit_bar.pack(fill="x")
        ttk.Label(edit_bar, text="현재 랭크").pack(side="left")
        self.cur_rank_var = tk.StringVar(value="0")
        ttk.Entry(edit_bar, textvariable=self.cur_rank_var, width=5).pack(side="left", padx=4)
        ttk.Button(edit_bar, text="현재 랭크 저장", command=self._save_cur_rank).pack(side="left", padx=(0, 8))
        ttk.Label(edit_bar, text="목표 랭크").pack(side="left")
        self.tgt_rank_var = tk.StringVar(value="1")
        ttk.Entry(edit_bar, textvariable=self.tgt_rank_var, width=5).pack(side="left", padx=4)
        ttk.Button(edit_bar, text="목표 변경", command=self._save_target_rank).pack(side="left", padx=(0, 8))
        ttk.Button(edit_bar, text="▲ 위로", command=lambda: self._move_step(-1)).pack(side="left", padx=2)
        ttk.Button(edit_bar, text="▼ 아래로", command=lambda: self._move_step(1)).pack(side="left", padx=2)
        ttk.Button(edit_bar, text="단계 제거", command=self._remove_step).pack(side="left", padx=2)

        add_bar = ttk.Frame(left, padding=(10, 2))
        add_bar.pack(fill="x")
        ttk.Label(add_bar, text="숙련 추가").pack(side="left")
        self.add_skill_combo = ttk.Combobox(add_bar, state="readonly", width=36)
        self.add_skill_combo.pack(side="left", padx=6)
        ttk.Button(add_bar, text="빌드 끝에 추가", command=self._add_step).pack(side="left")

        right = ttk.Frame(pane, padding=(10, 4))
        pane.add(right, weight=2)
        ttk.Label(right, text="호버 안내 카드 미리보기 (숙련 메뉴 전용)", font=("맑은 고딕", 11, "bold")).pack(anchor="w")
        self.card_frame = tk.Frame(right, bg="#132126", padx=12, pady=10, highlightthickness=3, highlightbackground="#14B8A6")
        self.card_frame.pack(fill="x", pady=8)
        self.card_title = tk.Label(self.card_frame, text="단계를 선택하세요", bg="#132126", fg="#f4faf7",
                                   font=("맑은 고딕", 12, "bold"), anchor="w", justify="left", wraplength=310)
        self.card_title.pack(fill="x")
        self.card_prio = tk.Label(self.card_frame, text="", bg="#132126", fg="#14B8A6",
                                  font=("맑은 고딕", 11, "bold"), anchor="w", justify="left", wraplength=310)
        self.card_prio.pack(fill="x", pady=(4, 2))
        self.card_body = tk.Label(self.card_frame, text="", bg="#132126", fg="#d3dfdf",
                                  font=("맑은 고딕", 10), anchor="w", justify="left", wraplength=310)
        self.card_body.pack(fill="x")
        self.compare_box = tk.Frame(self.card_frame, bg="#132126")
        self.compare_box.pack(fill="x", pady=(6, 0))

        ttk.Label(right, text="비교 보기 대상 빌드 선택", font=("맑은 고딕", 10, "bold")).pack(anchor="w", pady=(10, 4))
        self.compare_list_frame = ttk.Frame(right)
        self.compare_list_frame.pack(fill="x")
        self._compare_vars: dict[str, tk.BooleanVar] = {}

        ttk.Label(right, text="숙련 화면 판별 결과 (1회 읽기)", font=("맑은 고딕", 10, "bold")).pack(anchor="w", pady=(12, 4))
        self.screen_var = tk.StringVar(value="저장된 숙련 화면 PNG를 선택해 개요/포인트 0 상태를 검증할 수 있습니다.")
        ttk.Label(right, textvariable=self.screen_var, wraplength=330, justify="left", foreground="#264653").pack(anchor="w")

    def _build_menus_tab(self, page):
        self.menu_boxes: dict[str, tk.Text] = {}
        for kind, title in (
            ("ability", "능력 (Abilities) — 레벨 자동 해금 규칙"),
            ("xp_unlock", "경험치 (XP) — 다음 해금 조건"),
            ("profession", "직업 (Professions) — 목표 직업 · 다음 해금 · 필요 재료"),
        ):
            lf = ttk.LabelFrame(page, text=title, padding=8)
            lf.pack(fill="both", expand=True, pady=4)
            txt = tk.Text(lf, height=6, wrap="word", font=("맑은 고딕", 10), relief="flat", bg="#f8fafc")
            txt.pack(fill="both", expand=True)
            txt.configure(state="disabled")
            self.menu_boxes[kind] = txt

    def _build_sources_tab(self, page):
        ttk.Label(
            page,
            text="게임 규칙(rule), 복수 출처 교차 검증(verified), 검토 후보(candidate)를 분리해 표시합니다. 오프라인에서도 마지막 검증본과 사용자 편집본이 유지됩니다.",
            wraplength=1040,
            padding=(0, 4, 0, 8),
        ).pack(anchor="w")
        self.src_tree = table(
            page,
            [
                ("name", "항목", 190),
                ("kind", "구분", 85),
                ("status", "검증 상태", 80),
                ("build", "적용 빌드", 165),
                ("date", "확인일", 88),
                ("url", "출처 URL", 240),
                ("license", "사용 권한·메모", 210),
            ],
            height=16,
        )

    def refresh(self):
        prof = self.s.profiles.active()
        self.header_var.set(f"성장 가이드  ·  {prof.display_tag}")
        self.points_var.set(str(prof.mastery_points))
        self._builds = self.guide.list_builds()
        active = self.guide.active_build()
        self.build_combo["values"] = [f"{b['name']} ({'기본' if b['is_preset'] else '사용자'})" for b in self._builds]
        if active and self._builds:
            idx = next((i for i, b in enumerate(self._builds) if b["build_id"] == active["build_id"]), 0)
            self.build_combo.current(idx)
            self.color_swatch.configure(bg=active["color_hex"])
            self.card_frame.configure(highlightbackground=active["color_hex"])
            self.card_prio.configure(fg=active["color_hex"])

        # Populate allocatable skill picker
        self._skills_alloc = [sk for sk in self.guide.list_skills("mastery") if sk["allocatable"]]
        self.add_skill_combo["values"] = [f"{sk['name_ko']} (T{sk['tier']}, 최대 {sk['max_rank']})" for sk in self._skills_alloc]
        if self._skills_alloc and self.add_skill_combo.current() < 0:
            self.add_skill_combo.current(0)

        # Populate compare checkboxes
        for child in self.compare_list_frame.winfo_children():
            child.destroy()
        self._compare_vars.clear()
        for b in self._builds:
            if active and b["build_id"] == active["build_id"]:
                continue
            var = tk.BooleanVar(value=bool(b["compare_visible"]))
            self._compare_vars[b["build_id"]] = var
            row = ttk.Frame(self.compare_list_frame)
            row.pack(fill="x", pady=1)
            tk.Label(row, text="  ", bg=b["color_hex"], relief="solid", bd=1).pack(side="left", padx=(0, 6))
            ttk.Checkbutton(
                row,
                text=b["name"],
                variable=var,
                command=lambda bid=b["build_id"], v=var: self._toggle_compare(bid, v),
            ).pack(side="left")

        # Populate build steps tree
        self._evals = self.guide.evaluate_build()
        self.tree.delete(*self.tree.get_children())
        for ev in self._evals:
            prereq = "충족" if ev.prereq_met else " · ".join(ev.unmet_reasons)
            self.tree.insert(
                "",
                "end",
                iid=ev.skill_id,
                values=(
                    ev.step_order,
                    ev.branch_label,
                    ev.name_ko,
                    f"{ev.current_rank} → {ev.target_rank} (/{ev.max_rank})",
                    ev.action_label,
                    prereq,
                    {"verified": "검증", "candidate": "후보", "rule": "규칙"}.get(ev.verification_status, ev.verification_status),
                ),
            )
        if self._evals:
            first_pick = next((e.skill_id for e in self._evals if e.priority_rank == 1), self._evals[0].skill_id)
            self.tree.selection_set(first_pick)
            self._update_hover_preview()

        # Populate Ability / XP / Profession rules tab
        for kind, box in self.menu_boxes.items():
            info = self.guide.menu_guidance(kind)
            box.configure(state="normal")
            box.delete("1.0", "end")
            box.insert("end", f"{info['summary']}\n\n" + "\n".join(f"• {line}" for line in info["items"]))
            box.configure(state="disabled")

        # Populate Sources provenance tab
        self.src_tree.delete(*self.src_tree.get_children())
        for sk in self.guide.list_skills():
            self.src_tree.insert(
                "",
                "end",
                values=(
                    sk["name_ko"],
                    sk["menu_kind"],
                    sk["verification_status"],
                    sk["game_build"],
                    sk["verified_date"],
                    sk["source_url"],
                    sk["license_note"],
                ),
            )

    def _selected_step(self):
        sel = self.tree.selection()
        if not sel:
            return None
        sid = sel[0]
        return next((e for e in self._evals if e.skill_id == sid), None)

    def _update_hover_preview(self, *_):
        step = self._selected_step()
        for child in self.compare_box.winfo_children():
            child.destroy()
        if not step:
            return
        self.cur_rank_var.set(str(step.current_rank))
        self.tgt_rank_var.set(str(step.target_rank))
        card = self.guide.hover_card_for_skill(step.skill_id, compare_mode=self.compare_var.get())
        if not card:
            return
        self.card_frame.configure(highlightbackground=card.color_hex)
        self.card_title.configure(text=card.title)
        self.card_prio.configure(text=card.priority_label, fg=card.color_hex)
        self.card_body.configure(
            text=f"현재→목표: {card.rank_text}\n필요 조건: {card.prereq_text}\n추천 이유: {card.reason}"
        )
        for bname, col, lbl in card.compare_badges:
            tk.Label(
                self.compare_box,
                text=f"■ {bname}: {lbl}",
                bg="#132126",
                fg=col,
                font=("맑은 고딕", 9, "bold"),
                anchor="w",
            ).pack(anchor="w")

    def _on_switch_build(self, *_):
        idx = self.build_combo.current()
        if 0 <= idx < len(self._builds):
            self.guide.set_active_build(self._builds[idx]["build_id"])
            self.refresh()

    def _toggle_compare(self, build_id: str, var: tk.BooleanVar):
        self.guide.set_compare_visible(build_id, bool(var.get()))
        self._update_hover_preview()

    def _save_points(self):
        try:
            pts = int(self.points_var.get().strip())
            self.s.profiles.update(self.s.active_profile_id, mastery_points=pts)
            self.refresh()
        except Exception as exc:
            messagebox.showerror("포인트 오류", str(exc), parent=self.win)

    def _save_cur_rank(self):
        step = self._selected_step()
        if not step:
            return
        try:
            rk = int(self.cur_rank_var.get().strip())
            self.guide.set_user_skill_rank(step.skill_id, rk)
            self.refresh()
        except Exception as exc:
            messagebox.showerror("랭크 저장 오류", str(exc), parent=self.win)

    def _save_target_rank(self):
        step = self._selected_step()
        active = self.guide.active_build()
        if not step or not active:
            return
        try:
            tr = int(self.tgt_rank_var.get().strip())
            steps = [
                (e.skill_id, tr if e.skill_id == step.skill_id else e.target_rank, e.reason)
                for e in self._evals
            ]
            self.guide.update_build(active["build_id"], steps=steps)
            self.refresh()
        except Exception as exc:
            messagebox.showerror("목표 랭크 오류", str(exc), parent=self.win)

    def _move_step(self, delta: int):
        step = self._selected_step()
        active = self.guide.active_build()
        if not step or not active:
            return
        items = [(e.skill_id, e.target_rank, e.reason) for e in self._evals]
        idx = next((i for i, x in enumerate(items) if x[0] == step.skill_id), -1)
        nxt = idx + delta
        if not (0 <= idx < len(items) and 0 <= nxt < len(items)):
            return
        items[idx], items[nxt] = items[nxt], items[idx]
        self.guide.update_build(active["build_id"], steps=items)
        self.refresh()

    def _remove_step(self):
        step = self._selected_step()
        active = self.guide.active_build()
        if not step or not active:
            return
        items = [(e.skill_id, e.target_rank, e.reason) for e in self._evals if e.skill_id != step.skill_id]
        self.guide.update_build(active["build_id"], steps=items)
        self.refresh()

    def _add_step(self):
        active = self.guide.active_build()
        idx = self.add_skill_combo.current()
        if not active or idx < 0:
            return
        sk = self._skills_alloc[idx]
        items = [(e.skill_id, e.target_rank, e.reason) for e in self._evals]
        if any(x[0] == sk["skill_id"] for x in items):
            messagebox.showinfo("이미 포함됨", "해당 숙련은 이미 빌드 순서에 포함되어 있습니다.", parent=self.win)
            return
        items.append((sk["skill_id"], sk["max_rank"], sk["effect_summary"]))
        self.guide.update_build(active["build_id"], steps=items)
        self.refresh()

    def _edit_build_meta(self):
        active = self.guide.active_build()
        if not active:
            return
        dlg = tk.Toplevel(self.win)
        dlg.title("빌드 이름 · 색상 편집")
        dlg.transient(self.win)
        dlg.grab_set()
        name_var = tk.StringVar(value=active["name"])
        col_var = tk.StringVar(value=active["color_hex"])
        frm = ttk.Frame(dlg, padding=12)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="빌드 이름").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(frm, textvariable=name_var, width=28).grid(row=0, column=1, columnspan=2, sticky="ew", pady=4)
        ttk.Label(frm, text="빌드 색상 (#RRGGBB)").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(frm, textvariable=col_var, width=14).grid(row=1, column=1, sticky="w", pady=4)

        def pick_color():
            chosen = colorchooser.askcolor(color=col_var.get(), parent=dlg)[1]
            if chosen:
                col_var.set(chosen.upper())

        ttk.Button(frm, text="색상 선택", command=pick_color).grid(row=1, column=2, padx=4)

        def save_meta():
            try:
                self.guide.update_build(active["build_id"], name=name_var.get(), color_hex=col_var.get())
                dlg.destroy()
                self.refresh()
            except Exception as exc:
                messagebox.showerror("저장 실패", str(exc), parent=dlg)

        ttk.Button(frm, text="저장", command=save_meta).grid(row=2, column=1, pady=10, sticky="e")
        ttk.Button(frm, text="취소", command=dlg.destroy).grid(row=2, column=2, pady=10)

    def _new_custom_build(self):
        active = self.guide.active_build()
        base_steps = [(e.skill_id, e.target_rank, e.reason) for e in self._evals] if active else []
        try:
            self.guide.create_build(
                f"내 커스텀 빌드 ({len(self._builds) + 1})",
                "#EAB308",
                base_steps,
                activate=True,
            )
            self.refresh()
        except Exception as exc:
            messagebox.showerror("빌드 생성 실패", str(exc), parent=self.win)

    def _refresh_window_targets(self, *_):
        if sys.platform != "win32":
            return
        try:
            from hover_target import WindowsTarget

            self._window_targets = WindowsTarget().choices()
            self.target_combo["values"] = ["HUNGER 자동 선택"] + [t.title[:40] for t in self._window_targets]
        except Exception:
            pass

    def _selected_target(self):
        idx = self.target_combo.current()
        if idx > 0 and idx - 1 < len(self._window_targets):
            return self._window_targets[idx - 1]
        return None

    def _cancel_pending(self):
        if self._live_wait_timer is not None:
            try:
                self.win.after_cancel(self._live_wait_timer)
            except Exception:
                pass
            self._live_wait_timer = None
        if self._ocr_timer is not None:
            try:
                self.win.after_cancel(self._ocr_timer)
            except Exception:
                pass
            self._ocr_timer = None
        if self._ocr_cancel is not None:
            self._ocr_cancel.set()
            self._ocr_cancel = None
        if self.live_node_btn.winfo_exists():
            self.live_node_btn.configure(state="normal")

    def hide_overlay(self):
        self._cancel_pending()
        self.overlay.hide()

    def inspect_mastery_png(self):
        path = filedialog.askopenfilename(
            parent=self.win,
            title="숙련 화면 PNG 선택 (1회 읽기 · 노드 확인 시에만 오버레이 표시)",
            filetypes=[("PNG 이미지", "*.png *.jpg")],
        )
        if not path:
            return
        self.hide_overlay()
        self.screen_var.set("숙련 화면 판별 중…")
        cancel = self._ocr_cancel = Event()
        out_q = SimpleQueue()
        epoch = self.s.profile_epoch
        pid = self.s.active_profile_id
        db_path = self.s.path
        compare = self.compare_var.get()
        if str(db_path) == ":memory:":
            try:
                res = analyze_mastery_screen(path, self.s, cancel=cancel)
                node = match_mastery_node_path(path, self.s, compare_mode=compare, cancel=cancel)
                self._apply_screen_result(res, node=node)
            except Exception as exc:
                self.screen_var.set(f"판별 실패: {exc}")
            return
        Thread(
            target=_analyze_mastery_worker, args=(path, db_path, pid, compare, cancel, out_q), daemon=True
        ).start()

        def poll():
            self._ocr_timer = None
            if cancel.is_set() or not self.win.winfo_exists():
                return
            try:
                res, node, bounds, hwnd, err = out_q.get_nowait()
            except Empty:
                self._ocr_timer = self.win.after(80, poll)
                return
            if epoch != self.s.profile_epoch:
                self.screen_var.set("프로필이 전환되어 이전 숙련 화면 판별 결과를 폐기했습니다.")
                return
            if err == "cancelled":
                return
            if err:
                self.screen_var.set(f"판별 실패: {err}")
                return
            self._apply_screen_result(res, node=node, bounds=bounds, hwnd=hwnd)

        self._ocr_timer = self.win.after(80, poll)

    def inspect_live_mastery_node(self):
        """Wait for target game window focus, then read once and show click-through overlay ONLY if a Mastery node is confirmed."""
        if sys.platform != "win32":
            messagebox.showinfo("숙련 오버레이", "활성 창 읽기는 Windows에서만 지원됩니다.", parent=self.win)
            return
        self.hide_overlay()
        target = self._selected_target()
        epoch = self.s.profile_epoch
        pid = self.s.active_profile_id
        db_path = self.s.path
        compare = self.compare_var.get()
        cancel = self._ocr_cancel = Event()
        self.live_node_btn.configure(state="disabled")
        self.screen_var.set(
            "활성 게임 창 대기 중 — 15초 안에 숙련 메뉴의 노드 툴팁 화면을 활성화하세요. (개요 화면은 오버레이 미표시)"
        )
        deadline = time.monotonic() + 15.0

        def launch():
            out_q = SimpleQueue()
            self.screen_var.set("활성 창 숙련 노드 확인 중…")
            if str(db_path) == ":memory:":
                try:
                    node, bounds, hwnd = capture_active_window_mastery_node(
                        self.s, target=target, compare_mode=compare, cancel=cancel
                    )
                    self._cancel_pending()
                    if epoch == self.s.profile_epoch:
                        self._apply_screen_result(None, node=node, bounds=bounds, hwnd=hwnd)
                except Exception as exc:
                    self._cancel_pending()
                    self.screen_var.set(f"숙련 노드 확인 실패: {exc}")
                return
            Thread(
                target=_live_mastery_node_worker,
                args=(db_path, pid, target, compare, cancel, out_q),
                daemon=True,
            ).start()

            def poll():
                self._ocr_timer = None
                if cancel.is_set() or not self.win.winfo_exists():
                    return
                try:
                    _res, node, bounds, hwnd, err = out_q.get_nowait()
                except Empty:
                    self._ocr_timer = self.win.after(80, poll)
                    return
                self._cancel_pending()
                if epoch != self.s.profile_epoch:
                    self.screen_var.set("프로필이 전환되어 이전 숙련 오버레이 결과를 폐기했습니다.")
                    return
                if err == "cancelled":
                    self.screen_var.set("숙련 노드 읽기가 취소되었습니다.")
                    return
                if err:
                    self.screen_var.set(f"숙련 노드 확인 실패: {err}")
                    return
                self._apply_screen_result(None, node=node, bounds=bounds, hwnd=hwnd)

            self._ocr_timer = self.win.after(80, poll)

        def wait_fg():
            self._live_wait_timer = None
            if cancel.is_set() or not self.win.winfo_exists():
                return
            if epoch != self.s.profile_epoch:
                self._cancel_pending()
                self.screen_var.set("프로필 전환으로 숙련 노드 대기를 중단했습니다.")
                return
            if get_active_window_bounds(target) is not None:
                launch()
                return
            if time.monotonic() >= deadline:
                self._cancel_pending()
                self.screen_var.set("15초 동안 대상 게임 창이 활성화되지 않아 읽기를 취소했습니다.")
                return
            self._live_wait_timer = self.win.after(150, wait_fg)

        wait_fg()

    def _apply_screen_result(self, res, *, node=None, bounds=None, hwnd=None):
        self._last_node_match = node
        if node is not None and node.can_show_overlay and node.card is not None:
            prof = self.s.profiles.active()
            self.overlay.show_card(node.card, bounds=bounds, hwnd=hwnd, profile_tag=prof.display_tag)
            if node.skill_id and self.tree.exists(node.skill_id):
                self.tree.selection_set(node.skill_id)
                self._update_hover_preview()
            self.screen_var.set(f"{node.reason}\n→ 숙련 전용 클릭 통과 오버레이 표시 중 (Esc·비활성·프로필 전환 시 즉시 숨김)")
            return

        self.overlay.hide()
        if res is not None:
            top = next((r for r in res.recommendations if r.priority_rank == 1), None)
            next_line = f"\n추천 1순위: {top.name_ko} ({top.action_label})" if top else ""
            br_line = f"\n감지 계열: {', '.join(res.detected_branches)}" if res.detected_branches else ""
            self.screen_var.set(f"{res.status_message}{br_line}{next_line}")
        elif node is not None:
            self.screen_var.set(node.reason)

    def close(self):
        self._cancel_pending()
        self.overlay.close()
        if self.win.winfo_exists():
            self.win.destroy()
