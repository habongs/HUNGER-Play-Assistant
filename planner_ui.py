"""On-demand quest journal, OCR review/undo, shopping list, and loot source window (v0.7.0)."""

from __future__ import annotations

from concurrent.futures import CancelledError
from pathlib import Path
from queue import Empty, SimpleQueue
import sys
from threading import Event, Thread
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from planner import loot_estimate
from quest_names import QuestNames, journal_lines
from core.win32_window import get_active_window_bounds
from quest_ocr import (
    apply_quest_sync,
    capture_active_window_quest,
    plan_quest_sync,
    read_field_tracker_screen,
    read_journal_screen,
)
from recommendation import ACTIVE_QUEST_STATUSES, STATUS_LABELS_KO, evaluate_item


def _read_quest_ocr_worker(path, mode, cancel, result):
    """Worker touches pixels & Windows OCR only — never Tk or SQLite."""
    try:
        if mode == "journal":
            stype, obs = read_journal_screen(path, cancel=cancel)
            result.put((stype, obs, None))
        elif mode == "tracker":
            stype, obs = read_field_tracker_screen(path, cancel=cancel)
            result.put((stype, obs, None))
        else:
            lines = journal_lines(path, cancel)
            result.put(("legacy_lines", lines, None))
    except CancelledError:
        result.put(("cancelled", None, None))
    except Exception as error:
        result.put((None, None, str(error)))


def _capture_live_quest_worker(mode, target, cancel, result):
    """One-shot capture + OCR from active foreground game window (no disk PNGs, no polling)."""
    try:
        stype, obs = capture_active_window_quest(mode, target=target, cancel=cancel)
        result.put((stype, obs, None))
    except CancelledError:
        result.put(("cancelled", None, None))
    except Exception as error:
        result.put((None, None, str(error)))


def table(parent, columns, height=13):
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True, padx=10, pady=6)
    tree = ttk.Treeview(
        frame, columns=[x[0] for x in columns], show="headings", height=height, selectmode="browse"
    )
    for k, label, width in columns:
        tree.heading(k, text=label)
        tree.column(k, width=width, minwidth=45)
    scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    tree.pack(fill="both", expand=True)
    return tree


def fmt(n):
    return "?" if n is None else str(n)


class SyncReviewDialog:
    """Before/after review dialog for Journal & Field Tracker OCR observations with candidate selection."""

    def __init__(self, parent_win, store, proposal, on_applied):
        self.store = store
        self.proposal = proposal
        self.on_applied = on_applied
        self.win = tk.Toplevel(parent_win)
        self.win.title("퀘스트 OCR 관측 검토 (변경 전후 · 근거 확인)")
        self.win.geometry("980x560")
        self.win.minsize(780, 440)
        self.win.transient(parent_win)
        self.win.grab_set()

        prof = store.profiles.active()
        ttk.Label(
            self.win,
            text=f"[{prof.display_tag}] 화면 판별: {proposal.screen_type} · 관측 {len(proposal.observations)}건 · 제안 변경 {len(proposal.changes)}건",
            style="Heading.TLabel",
            padding=(12, 10, 12, 4),
        ).pack(anchor="w")
        ttk.Label(
            self.win,
            text="완료·수동 확정 퀘스트는 자동 덮어쓰지 않습니다. 모호한 항목은 아래 후보를 직접 선택할 수 있으며 반영 후 즉시 되돌릴 수 있습니다.",
            padding=(12, 0, 12, 6),
            wraplength=930,
        ).pack(anchor="w")

        self.tree = table(
            self.win,
            [
                ("action", "처리", 95),
                ("label", "퀘스트 / 목표", 220),
                ("before", "변경 전", 150),
                ("after", "변경 후", 210),
                ("evidence", "관측 근거", 255),
            ],
            height=11,
        )
        action_labels = {
            "update": "반영 예정",
            "clear_conflict": "충돌 해제",
            "flag_conflict": "재확인 표시",
            "skip_protected": "보호(유지)",
            "needs_choice": "후보 선택",
        }
        for idx, ch in enumerate(proposal.changes):
            self.tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    action_labels.get(ch.action, ch.action),
                    ch.label,
                    ch.before_summary,
                    ch.after_summary,
                    ch.evidence,
                ),
            )

        # Candidate chooser bar for ambiguous observations
        self._choices: dict[int, str] = {}
        self._cand_bar = ttk.Frame(self.win, padding=(12, 4))
        self._cand_bar.pack(fill="x")
        ttk.Label(self._cand_bar, text="모호한 행 후보 선택:").pack(side="left")
        self._cand_combo = ttk.Combobox(self._cand_bar, state="readonly", width=48)
        self._cand_combo.pack(side="left", padx=6)
        ttk.Button(self._cand_bar, text="이 행에 후보 지정", command=self._assign_candidate).pack(side="left")
        self.tree.bind("<<TreeviewSelect>>", self._on_select_change)

        btns = ttk.Frame(self.win, padding=12)
        btns.pack(fill="x")
        ttk.Button(btns, text="검토된 변경 반영 (되돌리기 가능)", command=self._apply).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="취소 (반영 안 함)", command=self.win.destroy).pack(side="right")

    def _on_select_change(self, *_):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        ch = self.proposal.changes[idx]
        if ch.action == "needs_choice" and ch.candidates:
            self._cand_combo["values"] = [
                f"{c.display_title} ({c.giver or '의뢰인 미표기'}) — {c.evidence}" for c in ch.candidates
            ]
            self._cand_combo.current(0)
        else:
            self._cand_combo["values"] = []
            self._cand_combo.set("")

    def _assign_candidate(self):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        ch = self.proposal.changes[idx]
        cidx = self._cand_combo.current()
        if ch.action != "needs_choice" or cidx < 0 or cidx >= len(ch.candidates):
            return
        chosen = ch.candidates[cidx]
        self._choices[idx] = chosen.quest_id
        self.tree.set(str(idx), "action", "선택 확정")
        self.tree.set(str(idx), "after", f"수동 선택: {chosen.display_title}")

    def _apply(self):
        try:
            batch_id, count = apply_quest_sync(
                self.store, self.proposal, selected_choices=self._choices, apply_conflicts=True
            )
            self.win.destroy()
            self.on_applied(batch_id, count)
        except Exception as exc:
            messagebox.showerror("반영 실패", str(exc), parent=self.win)


class PlannerWindow:
    def __init__(self, app):
        self.app = app
        self.s = app.s
        self.p = app.s.planner
        self.win = tk.Toplevel(app.root)
        self.win.title("HUNGER · 퀘스트 및 파밍 계획")
        self.win.geometry("1120x780")
        self.win.minsize(820, 560)
        self.win.protocol("WM_DELETE_WINDOW", self.win.destroy)

        self.header_var = tk.StringVar()
        ttk.Label(self.win, textvariable=self.header_var, style="Heading.TLabel", padding=(10, 10, 10, 2)).pack(
            anchor="w"
        )
        ttk.Label(
            self.win,
            text="진행 중·고정 퀘스트만 필수 획득(Q!)에 반영됩니다. 메인 전체 목록은 '참고 후보'로 분리되며 일지/추적기 1회 읽기로 검토 후 반영합니다.",
            padding=(10, 0, 10, 4),
            wraplength=1060,
        ).pack(anchor="w")

        nb = ttk.Notebook(self.win)
        nb.pack(fill="both", expand=True, padx=10, pady=8)
        quest = ttk.Frame(nb)
        shopping = ttk.Frame(nb)
        stock = ttk.Frame(nb)
        loot = ttk.Frame(nb)
        for page, title in [
            (quest, "퀘스트 저널"),
            (shopping, "필요 아이템 (퀘스트 최우선)"),
            (stock, "창고 / 가방 현황"),
            (loot, "획득처 / 확률"),
        ]:
            nb.add(page, text=title)

        self.ocr_lines = None
        self.ocr_cancel = None
        self.ocr_timer = None
        self._live_wait_timer = None
        self._window_targets = []
        self._current_obj_list = []
        quest.bind("<Unmap>", self.stop_journal)
        quest.bind("<Destroy>", self.stop_journal)

        bar = ttk.Frame(quest)
        bar.pack(fill="x", padx=10, pady=5)
        ttk.Label(bar, text="검색").pack(side="left")
        self.query = tk.StringVar()
        ttk.Entry(bar, textvariable=self.query, width=20).pack(side="left", fill="x", expand=True, padx=5)
        self.query.trace_add("write", self.filter_quests)

        self.scope_var = tk.StringVar(value="전체")
        scope_cb = ttk.Combobox(
            bar,
            state="readonly",
            width=14,
            values=["전체", "진행·고정만", "참고 후보(메인)", "완료·제외"],
            textvariable=self.scope_var,
        )
        scope_cb.pack(side="left", padx=4)
        scope_cb.bind("<<ComboboxSelected>>", self.filter_quests)

        ttk.Button(bar, text="전체 보기", command=self.clear_filter).pack(side="left", padx=2)
        self.ocr_button = ttk.Button(bar, text="일지 PNG 대조", command=self.read_journal)
        self.ocr_button.pack(side="left", padx=2)
        self.journal_sync_button = ttk.Button(bar, text="일지 PNG 동기화", command=lambda: self.read_quest_png("journal"))
        self.journal_sync_button.pack(side="left", padx=2)
        self.tracker_button = ttk.Button(bar, text="추적기 PNG 읽기", command=lambda: self.read_quest_png("tracker"))
        self.tracker_button.pack(side="left", padx=2)
        ttk.Button(bar, text="직전 변경 되돌리기", command=self.undo_last_sync).pack(side="left", padx=3)
        ttk.Button(
            bar,
            text="Companion ↗",
            command=lambda: webbrowser.open("https://hunger-companion.com/ko/quests"),
        ).pack(side="left", padx=2)

        live_bar = ttk.Frame(quest)
        live_bar.pack(fill="x", padx=10, pady=2)
        ttk.Label(live_bar, text="대상 게임 창").pack(side="left")
        self.target_var = tk.StringVar(value="HUNGER 자동 선택")
        self.target_combo = ttk.Combobox(
            live_bar, state="readonly", width=30, textvariable=self.target_var, values=["HUNGER 자동 선택"]
        )
        self.target_combo.pack(side="left", padx=5)
        self.target_combo.bind("<Button-1>", self._refresh_window_targets)
        self.live_journal_btn = ttk.Button(
            live_bar, text="활성 창 일지 1회 읽기", command=lambda: self.read_live_window("journal")
        )
        self.live_journal_btn.pack(side="left", padx=2)
        self.live_tracker_btn = ttk.Button(
            live_bar, text="활성 창 추적기 1회 읽기", command=lambda: self.read_live_window("tracker")
        )
        self.live_tracker_btn.pack(side="left", padx=2)
        self.live_cancel_btn = ttk.Button(live_bar, text="읽기 취소", command=self.stop_journal)
        self.live_cancel_btn.pack(side="left", padx=3)
        ttk.Label(
            live_bar,
            text="클릭 후 게임 창을 활성화하면 1회만 읽고 대기 종료 (비활성·숨김·전환 시 즉시 중단)",
            foreground="#2b5550",
        ).pack(side="left", padx=6)

        bar2 = ttk.Frame(quest)
        bar2.pack(fill="x", padx=10, pady=3)
        for title, state in [
            ("수락·진행 중", "in_progress"),
            ("추적기 고정", "pinned"),
            ("목표 충족", "satisfied"),
            ("제출 대기", "ready_to_turn_in"),
            ("완료", "completed"),
            ("제외", "excluded"),
            ("참고 후보", "reference_candidate"),
        ]:
            ttk.Button(bar2, text=title, command=lambda st=state: self.change(st)).pack(side="left", padx=2)
        ttk.Button(bar2, text="일퀘 리셋", command=self.reset_daily_quests).pack(side="left", padx=(8, 2))
        ttk.Button(bar2, text="지도에서 보기", command=self.open_quest_on_map).pack(side="left", padx=(4, 2))
        self.quest_count = tk.StringVar()
        ttk.Label(bar2, textvariable=self.quest_count).pack(side="right")

        self.qt = table(
            quest,
            [
                ("name", "퀘스트 (연결된 패치 제목 우선)", 500),
                ("status", "상태", 110),
                ("source", "출처", 95),
                ("count", "품목 수", 70),
            ],
            height=9,
        )
        self.qdetails = tk.StringVar()
        ttk.Label(quest, textvariable=self.qdetails, wraplength=1040, justify="left", padding=(10, 6)).pack(fill="x")
        self.qt.bind("<<TreeviewSelect>>", self.quest_detail)
        self.qt.bind("<Double-1>", lambda _: self.quest_detail())

        obj_bar = ttk.Frame(quest)
        obj_bar.pack(fill="x", padx=10, pady=2)
        ttk.Label(obj_bar, text="목표 교정").pack(side="left")
        self.obj_combo = ttk.Combobox(obj_bar, state="readonly", width=34)
        self.obj_combo.pack(side="left", padx=5)
        self.obj_combo.bind("<<ComboboxSelected>>", self._on_select_objective)
        ttk.Label(obj_bar, text="요구").pack(side="left")
        self.obj_req_var = tk.StringVar()
        ttk.Entry(obj_bar, textvariable=self.obj_req_var, width=5).pack(side="left", padx=(3, 6))
        ttk.Label(obj_bar, text="제출").pack(side="left")
        self.obj_sub_var = tk.StringVar()
        ttk.Entry(obj_bar, textvariable=self.obj_sub_var, width=5).pack(side="left", padx=(3, 6))
        ttk.Label(obj_bar, text="진행도").pack(side="left")
        self.obj_prog_var = tk.StringVar()
        ttk.Entry(obj_bar, textvariable=self.obj_prog_var, width=5).pack(side="left", padx=(3, 8))
        ttk.Button(obj_bar, text="목표 저장 · 충돌 해제", command=self.save_objective_manual).pack(side="left")

        bar3 = ttk.Frame(quest)
        bar3.pack(fill="x", padx=10, pady=6)
        self.title_count = tk.StringVar()
        ttk.Label(bar3, textvariable=self.title_count).pack(side="left")
        self.title_options = ttk.Combobox(bar3, state="readonly")
        self.title_options.pack(side="left", fill="x", expand=True, padx=5)
        ttk.Button(bar3, text="선택 퀘스트에 연결", command=self.link_title).pack(side="left", padx=3)
        ttk.Button(bar3, text="직접 연결 해제", command=lambda: self.link_title(clear=True)).pack(side="left")

        ttk.Label(
            shopping,
            text="현재 캐릭터가 실제 진행 중인 퀘스트 부족분(Q!)이 기준가보다 최우선으로 정렬됩니다. 가방 보유분은 반출 전 임시 확보량으로 표시합니다.",
            padding=10,
            wraplength=1040,
        ).pack(anchor="w")
        self.st = table(
            shopping,
            [
                ("name", "아이템", 210),
                ("goal", "목표", 62),
                ("stash", "창고", 62),
                ("bag", "가방", 62),
                ("safe", "창고 부족", 80),
                ("missing", "추가 필요", 80),
                ("why", "판단 · 근거", 350),
            ],
        )
        self.st.bind("<Double-1>", lambda _: self.choose(self.st))
        sbtns = ttk.Frame(shopping, padding=(10, 4))
        sbtns.pack(fill="x")
        ttk.Button(sbtns, text="선택 아이템 메인 화면 열기", command=lambda: self.choose(self.st)).pack(side="left", padx=(0, 6))
        ttk.Button(sbtns, text="선택 아이템 지도에서 보기", command=self.open_item_on_map).pack(side="left")

        ttk.Label(
            stock,
            text="현재 캐릭터 프로필의 수동·OCR 기록 · 미관찰 재고는 합계에서 제외 · 계정 공용 보관함은 사용 확인 시에만 합산",
            padding=10,
            wraplength=1040,
        ).pack(anchor="w")
        self.it = table(
            stock,
            [
                ("name", "아이템", 230),
                ("stash", "창고", 65),
                ("bag", "가방", 65),
                ("value", "관측 기준가 합계(동)", 145),
                ("status", "판단 (공통 엔진)", 150),
                ("seen", "최근 기록(UTC)", 145),
            ],
        )
        self.summary = tk.StringVar()
        ttk.Label(stock, textvariable=self.summary, padding=10).pack(anchor="w")
        self.it.bind("<Double-1>", lambda _: self.choose(self.it))

        bar_l = ttk.Frame(loot)
        bar_l.pack(fill="x", padx=10, pady=6)
        ttk.Label(bar_l, text="아이템 이름/ID").pack(side="left")
        self.lq = tk.StringVar()
        ttk.Entry(bar_l, textvariable=self.lq, width=32).pack(side="left", padx=5)
        ttk.Button(bar_l, text="조회", command=self.lookup).pack(side="left")
        ttk.Button(bar_l, text="획득처 JSON 가져오기", command=self.import_sources).pack(side="left", padx=5)
        self.matches = ttk.Combobox(loot, state="readonly")
        self.matches.pack(fill="x", padx=10, pady=4)
        self.matches.bind("<<ComboboxSelected>>", lambda _: self.show_sources())
        self.lt = table(
            loot,
            [
                ("location", "장소", 170),
                ("container", "컨테이너", 220),
                ("prob", "1회 성공률", 105),
                ("source", "출처", 220),
                ("version", "버전", 120),
            ],
            height=8,
        )
        sim = ttk.Frame(loot, padding=10)
        sim.pack(fill="x")
        ttk.Label(sim, text="성공률 (%)").pack(side="left")
        self.prob = tk.StringVar()
        ttk.Entry(sim, textvariable=self.prob, width=9).pack(side="left", padx=4)
        ttk.Label(sim, text="수색 횟수").pack(side="left")
        self.n = tk.StringVar(value="10")
        ttk.Entry(sim, textvariable=self.n, width=8).pack(side="left", padx=4)
        ttk.Button(sim, text="계산", command=self.calc).pack(side="left")
        self.lt.bind("<<TreeviewSelect>>", self.select_source)
        self.lr = tk.StringVar(
            value="획득 확률은 동일하고 독립적인 수색에서 1개 이상 얻는다는 가정으로만 계산합니다."
        )
        ttk.Label(loot, textvariable=self.lr, padding=10, wraplength=980, justify="left").pack(fill="x")
        ttk.Button(self.win, text="새로 고침", command=self.refresh).pack(anchor="e", padx=15, pady=(0, 10))
        self.refresh()
        if app.selected:
            self.lq.set(app.selected)
            self.lookup()

    def filter_quests(self, *_):
        sel = self.qt.selection()
        self.qt.delete(*self.qt.get_children())
        self.qdetails.set("")
        visible = self.names.filter(self.query.get())
        scope = self.scope_var.get()
        if scope == "진행·고정만":
            visible = {k for k in visible if self.names.journal[k]["state"] in ACTIVE_QUEST_STATUSES}
        elif scope == "참고 후보(메인)":
            visible = {k for k in visible if self.names.journal[k]["state"] == "reference_candidate"}
        elif scope == "완료·제외":
            visible = {k for k in visible if self.names.journal[k]["state"] in ("completed", "excluded")}

        prefix = ""
        if self.ocr_lines is not None:
            matched = self.names.match_lines(self.ocr_lines)
            visible &= matched
            prefix = f"일지 일치 {len(matched)}개 · "
        active_cnt = sum(1 for q in self.names.journal.values() if q["state"] in ACTIVE_QUEST_STATUSES)
        ref_cnt = sum(1 for q in self.names.journal.values() if q["state"] == "reference_candidate")
        self.quest_count.set(
            f"{prefix}진행 {active_cnt} · 참고 후보 {ref_cnt} · 표시 {len(visible)}/{len(self.names.journal)}개"
        )
        order_rank = {
            "pinned": 0,
            "in_progress": 1,
            "ready_to_turn_in": 2,
            "satisfied": 3,
            "unknown": 4,
            "reference_candidate": 5,
            "completed": 6,
            "excluded": 7,
        }
        for key, q in sorted(
            self.names.journal.items(),
            key=lambda x: (order_rank.get(x[1]["state"], 9), x[1]["cadence"] != "메인", x[0]),
        ):
            if key not in visible:
                continue
            self.qt.insert(
                "",
                "end",
                iid=key,
                values=(
                    self.names.label(key),
                    STATUS_LABELS_KO.get(q["state"], q["state"]),
                    q.get("last_source", "catalog"),
                    len(q["requirements"]),
                ),
            )
        if sel and self.qt.exists(sel[0]):
            self.qt.selection_set(sel[0])
            self.qt.see(sel[0])
            self.quest_detail()

    def clear_filter(self):
        self.ocr_lines = None
        self.scope_var.set("전체")
        self.query.set("")

    def _refresh_window_targets(self, *_):
        if sys.platform != "win32":
            return
        try:
            from hover_target import WindowsTarget

            self._window_targets = WindowsTarget().choices()
            labels = ["HUNGER 자동 선택"] + [t.title[:46] for t in self._window_targets]
            self.target_combo["values"] = labels
        except Exception:
            pass

    def _selected_target(self):
        idx = self.target_combo.current()
        if idx > 0 and idx - 1 < len(self._window_targets):
            return self._window_targets[idx - 1]
        return None

    def stop_journal(self, *_):
        if self._live_wait_timer is not None:
            self.app.root.after_cancel(self._live_wait_timer)
            self._live_wait_timer = None
        if self.ocr_timer is not None:
            self.app.root.after_cancel(self.ocr_timer)
            self.ocr_timer = None
        if self.ocr_cancel is not None:
            self.ocr_cancel.set()
            self.ocr_cancel = None
        for btn, lbl in (
            (self.ocr_button, "일지 PNG 대조"),
            (self.journal_sync_button, "일지 PNG 동기화"),
            (self.tracker_button, "추적기 PNG 읽기"),
            (self.live_journal_btn, "활성 창 일지 1회 읽기"),
            (self.live_tracker_btn, "활성 창 추적기 1회 읽기"),
        ):
            if btn.winfo_exists():
                btn.configure(state="normal", text=lbl)

    def read_live_window(self, mode: str):
        """Wait for target game window activation (zero capture/OCR while waiting), then read once."""
        if sys.platform != "win32":
            messagebox.showinfo("활성 창 읽기", "활성 창 캡처는 Windows에서만 지원됩니다.", parent=self.win)
            return
        self.stop_journal()
        target = self._selected_target()
        start_epoch = self.s.profile_epoch
        cancel = self.ocr_cancel = Event()
        deadline = time.monotonic() + 15.0

        for btn in (
            self.ocr_button,
            self.journal_sync_button,
            self.tracker_button,
            self.live_journal_btn,
            self.live_tracker_btn,
        ):
            btn.configure(state="disabled")

        mode_ko = "일지" if mode == "journal" else "우측 추적기"
        self.qdetails.set(
            f"활성 게임 창 대기 중 ({mode_ko} 1회 읽기) — 15초 안에 HUNGER 게임 창을 활성화하세요. (대기 중 캡처·OCR 없음)"
        )

        def launch_capture():
            result = SimpleQueue()
            self.qdetails.set(f"활성 창 {mode_ko} 1회 읽는 중…")
            Thread(
                target=_capture_live_quest_worker, args=(mode, target, cancel, result), daemon=False
            ).start()

            def finish():
                self.ocr_timer = None
                if cancel.is_set() or not self.win.winfo_exists():
                    return
                try:
                    stype, payload, error = result.get_nowait()
                except Empty:
                    self.ocr_timer = self.app.root.after(80, finish)
                    return
                self.stop_journal()
                if start_epoch != self.s.profile_epoch:
                    self.qdetails.set("프로필이 전환되어 이전 활성 창 퀘스트 OCR 결과를 폐기했습니다.")
                    return
                if stype == "cancelled":
                    self.qdetails.set("활성 창 퀘스트 읽기가 취소되었습니다.")
                    return
                if stype == "inactive_window":
                    self.qdetails.set("대상 게임 창이 비활성 상태여서 캡처를 중단했습니다.")
                    return
                if error is not None:
                    messagebox.showerror("활성 창 퀘스트 읽기 실패", error, parent=self.win)
                    return
                if not payload:
                    self.qdetails.set(f"활성 창에서 {mode_ko} 영역을 찾지 못했습니다.")
                    return
                proposal = plan_quest_sync(self.s, payload, screen_type=stype)
                if not proposal.changes:
                    self.qdetails.set(f"활성 창 {mode_ko} 관측 {len(proposal.observations)}건 확인 완료 — 변경 항목 없음.")
                    return
                SyncReviewDialog(self.win, self.s, proposal, self._after_sync_applied)

            self.ocr_timer = self.app.root.after(80, finish)

        def wait_foreground():
            self._live_wait_timer = None
            if cancel.is_set() or not self.win.winfo_exists():
                return
            if start_epoch != self.s.profile_epoch:
                self.stop_journal()
                self.qdetails.set("프로필 전환으로 활성 창 대기를 중단했습니다.")
                return
            if get_active_window_bounds(target) is not None:
                launch_capture()
                return
            if time.monotonic() >= deadline:
                self.stop_journal()
                self.qdetails.set("15초 동안 대상 게임 창이 활성화되지 않아 읽기를 취소했습니다.")
                return
            self._live_wait_timer = self.app.root.after(150, wait_foreground)

        wait_foreground()

    def read_journal(self):
        """Filter quest list by left-column titles only (non-mutating)."""
        directory = Path(__file__).resolve().parent / "Import" / "일지"
        path = filedialog.askopenfilename(
            parent=self.win,
            title="일지 화면 또는 왼쪽 퀘스트 목록을 선택하세요",
            initialdir=str(directory) if directory.is_dir() else None,
            filetypes=[("일지 PNG", "*.png")],
        )
        if not path:
            return
        self.ocr_button.configure(state="disabled", text="대조 중…")
        cancel = self.ocr_cancel = Event()
        result = SimpleQueue()
        Thread(target=_read_quest_ocr_worker, args=(path, "legacy_lines", cancel, result), daemon=False).start()

        def finish():
            self.ocr_timer = None
            if cancel.is_set():
                return
            try:
                _stype, lines, error = result.get_nowait()
            except Empty:
                self.ocr_timer = self.app.root.after(80, finish)
                return
            self.stop_journal()
            if error is not None:
                messagebox.showerror("일지 인식 실패", error, parent=self.win)
                return
            self.ocr_lines = lines
            self.query.set("")
            if not self.names.match_lines(lines):
                self.qdetails.set("일치하는 제목이 없습니다. 한글패치 ZIP을 가져오거나 왼쪽 목록만 잘라서 다시 시도하세요.")

        self.ocr_timer = self.app.root.after(80, finish)

    def read_quest_png(self, mode: str):
        directory = Path(__file__).resolve().parent / "Import" / "일지"
        title = (
            "일지(Journal) 화면 PNG를 선택하세요 (1회 읽기 · 검토 후 반영)"
            if mode == "journal"
            else "필드 우측 퀘스트 추적기 PNG를 선택하세요 (1회 읽기 · 검토 후 반영)"
        )
        path = filedialog.askopenfilename(
            parent=self.win,
            title=title,
            initialdir=str(directory) if directory.is_dir() else None,
            filetypes=[("화면 PNG", "*.png *.jpg")],
        )
        if not path:
            return
        self.ocr_button.configure(state="disabled")
        self.journal_sync_button.configure(state="disabled")
        self.tracker_button.configure(state="disabled")
        cancel = self.ocr_cancel = Event()
        result = SimpleQueue()
        start_epoch = self.s.profile_epoch
        Thread(target=_read_quest_ocr_worker, args=(path, mode, cancel, result), daemon=False).start()

        def finish():
            self.ocr_timer = None
            if cancel.is_set():
                return
            try:
                stype, payload, error = result.get_nowait()
            except Empty:
                self.ocr_timer = self.app.root.after(80, finish)
                return
            self.stop_journal()
            if start_epoch != self.s.profile_epoch:
                self.qdetails.set("프로필이 전환되어 이전 퀘스트 OCR 결과를 폐기했습니다.")
                return
            if error is not None:
                messagebox.showerror("퀘스트 화면 인식 실패", error, parent=self.win)
                return
            if not payload:
                self.qdetails.set("화면에서 퀘스트 목록 또는 추적기를 찾지 못했습니다.")
                return
            proposal = plan_quest_sync(self.s, payload, screen_type=stype)
            if not proposal.changes:
                self.qdetails.set(f"관측 {len(proposal.observations)}건 확인 완료 — 변경할 항목이 없습니다.")
                return
            SyncReviewDialog(self.win, self.s, proposal, self._after_sync_applied)

        self.ocr_timer = self.app.root.after(80, finish)

    def _after_sync_applied(self, _batch_id: str, count: int):
        self.refresh()
        self.app.stock_changed()
        self.qdetails.set(f"퀘스트 관측 {count}건 반영 완료 (상단 '직전 변경 되돌리기'로 취소 가능).")

    def undo_last_sync(self):
        reverted = self.p.undo_change_batch()
        if not reverted:
            messagebox.showinfo("되돌리기", "되돌릴 최근 퀘스트 변경 기록이 없습니다.", parent=self.win)
            return
        self.refresh()
        self.app.stock_changed()
        self.qdetails.set(f"최근 퀘스트 변경 {reverted}건을 이전 상태로 되돌렸습니다.")

    def link_title(self, clear=False):
        sel = self.qt.selection()
        idx = self.title_options.current()
        if not sel or (not clear and idx < 0):
            messagebox.showinfo("제목 연결", "퀘스트와 연결할 패치 제목을 선택하세요.", parent=self.win)
            return
        try:
            self.names.link(self.s, sel[0], None if clear else self.title_tokens[idx])
        except ValueError as error:
            messagebox.showerror("제목 연결", str(error), parent=self.win)
            return
        self.refresh()

    def refresh(self):
        self.p.invalidate()
        prof = self.s.profiles.active()
        self.header_var.set(f"로컬 파밍 플래너  ·  {prof.display_tag}")
        self.names = QuestNames(self.s)
        self.title_tokens = sorted(self.names.titles, key=lambda token: self.names.titles[token]["ko"])
        self.title_count.set(f"패치 제목 후보 {len(self.title_tokens)}개")
        self.title_options["values"] = [
            f"{t['ko']} ({t['en']})" for t in (self.names.titles[token] for token in self.title_tokens)
        ]
        self.title_options.set("패치 제목 선택" if self.title_tokens else "한글·한영 병기판이 함께 있는 ZIP을 가져오세요")
        self.filter_quests()
        self.st.delete(*self.st.get_children())
        self.it.delete(*self.it.get_children())
        for i, g, s, b, m, sm, reason, unc in self.p.shopping_list():
            self.st.insert(
                "",
                "end",
                iid=i["id"],
                values=(
                    i["ko"],
                    fmt(g) + ("+" if g is not None and unc else ""),
                    fmt(s),
                    fmt(b),
                    fmt(sm),
                    fmt(m),
                    reason,
                ),
            )
        total = 0
        unknown = 0
        pid = self.s.active_profile_id
        for i in self.s.db.execute(
            """SELECT i.*, max(st.updated_at) AS last_seen
               FROM items i
               JOIN HA_StashInventory st ON st.item_id=i.id AND st.profile_id=?
               WHERE i.active=1
               GROUP BY i.id ORDER BY i.ko""",
            (pid,),
        ):
            s = self.s.count(i["id"], "stash")
            b = self.s.count(i["id"], "bag")
            v = None if i["price"] is None else (s or 0) * i["price"] + (b or 0) * i["price"]
            total += v or 0
            unknown += int(v is None or s is None or b is None)
            dec = evaluate_item(self.s, i["id"])
            self.it.insert(
                "",
                "end",
                iid=i["id"],
                values=(i["ko"], fmt(s), fmt(b), fmt(v), dec.badge, (i["last_seen"] or "")[:19]),
            )
        self.summary.set(
            f"[{prof.display_tag}] 관측 수량 기준가 합계: {total:,}동 / 가격·수량 미확인 품목: {unknown}개"
        )

    def reset_daily_quests(self):
        res = self.p.reset_repeatable_quests(cadences=("일간",), include_completed=True, source="planner_ui_reset")
        cnt = int(res.get("reset_count", 0))
        self.app.stock_changed()
        self.refresh()
        self.qdetails.set(
            f"일일 퀘스트 {cnt}건을 리셋했습니다 (상단 직전 변경 되돌리기 가능)."
            if cnt > 0
            else "초기화할 일일 퀘스트가 없습니다."
        )

    def quest_detail(self, *_):
        sel = self.qt.selection()
        if not sel:
            return
        key = sel[0]
        q = self.names.journal[key]
        token = self.names.links.get(key)
        method = "원본 표시"
        if token:
            method = "직접 연결" if key in self.names.manual else "자동 연결"
            self.title_options.current(self.title_tokens.index(token))
        else:
            self.title_options.set("패치 제목 선택" if self.title_tokens else "한글·한영 병기판이 함께 있는 ZIP을 가져오세요")
        reqs = []
        self._current_obj_list = []
        for r in q["requirements"].values():
            extra = " [재확인 필요]" if r.get("conflict_flag") else ""
            sub = f" (제출 {r['submitted_qty']})" if r.get("submitted_qty") else ""
            reqs.append(f"{r['ko']} ×{fmt(r['qty'])}{sub}{extra} ({r['id']})")
            self._current_obj_list.append(r)
        self.qdetails.set(
            f"원본  {key}  ·  {method}  ·  상태: {STATUS_LABELS_KO.get(q['state'], q['state'])}\n"
            + (" / ".join(reqs) if reqs else "연결된 아이템 목표 없음")
        )
        obj_labels = [
            f"{r['ko']} (요구 {fmt(r['qty'])}, 제출 {r.get('submitted_qty', 0)})"
            + (" [충돌]" if r.get("conflict_flag") else "")
            for r in self._current_obj_list
        ]
        self.obj_combo["values"] = obj_labels
        if obj_labels:
            # Prefer selecting first conflicted objective automatically for one-click resolution
            c_idx = next((i for i, r in enumerate(self._current_obj_list) if r.get("conflict_flag")), 0)
            self.obj_combo.current(c_idx)
            self._on_select_objective()
        else:
            self.obj_combo.set("")
            self.obj_req_var.set("")
            self.obj_sub_var.set("")
            self.obj_prog_var.set("")

    def _on_select_objective(self, *_):
        idx = self.obj_combo.current()
        if not (0 <= idx < len(self._current_obj_list)):
            return
        r = self._current_obj_list[idx]
        self.obj_req_var.set("" if r["qty"] is None else str(r["qty"]))
        self.obj_sub_var.set(str(r.get("submitted_qty") or 0))
        gp = r.get("game_progress_qty")
        self.obj_prog_var.set("" if gp is None else str(gp))

    def save_objective_manual(self):
        sel = self.qt.selection()
        idx = self.obj_combo.current()
        if not sel or not (0 <= idx < len(self._current_obj_list)):
            messagebox.showinfo("목표 교정", "교정할 퀘스트와 목표 품목을 선택하세요.", parent=self.win)
            return
        qkey = sel[0]
        r = self._current_obj_list[idx]
        try:
            req_txt = self.obj_req_var.get().strip()
            sub_txt = self.obj_sub_var.get().strip()
            prog_txt = self.obj_prog_var.get().strip()
            req_val = None if not req_txt else int(req_txt)
            sub_val = 0 if not sub_txt else int(sub_txt)
            prog_val = None if not prog_txt else int(prog_txt)
            if (req_val is not None and req_val < 0) or sub_val < 0 or (prog_val is not None and prog_val < 0):
                raise ValueError("수량은 0 이상의 정수로 입력하세요.")
            self.p.resolve_objective_manual(
                qkey,
                r["objective_id"],
                item_id=r["id"],
                required_qty=req_val,
                submitted_qty=sub_val,
                game_progress_qty=prog_val,
            )
            self.refresh()
            self.app.stock_changed()
            self.qdetails.set(
                f"목표 저장 및 충돌 해제 완료: {r['ko']} (요구 {fmt(req_val)}, 제출 {sub_val})"
            )
        except Exception as exc:
            messagebox.showerror("목표 교정 오류", str(exc), parent=self.win)

    def change(self, state):
        sel = self.qt.selection()
        if not sel:
            return
        self.p.set_state(sel[0], state, manual_confirmed=True, source="manual")
        self.refresh()
        self.app.stock_changed()

    def open_quest_on_map(self):
        sel = self.qt.selection()
        if not sel:
            return
        qkey = sel[0]
        q = self.names.journal.get(qkey)
        first_item = next(iter(q["requirements"].keys()), None) if q and q["requirements"] else None
        self.app.open_map(focus_quest=qkey, focus_item=first_item)

    def open_item_on_map(self):
        sel = self.st.selection()
        if not sel:
            return
        self.app.open_map(focus_item=sel[0])

    def choose(self, tree):
        sel = tree.selection()
        if not sel:
            return
        self.app.q.set(sel[0])
        self.app.refresh()
        self.app.tree.selection_set(sel[0])
        self.app.choose()
        self.app.show_main()

    def lookup(self):
        q = self.lq.get().strip()
        self.items = self.s.search(q, limit=300) if q else []
        self.matches["values"] = [f"{i['ko']} | {i['en']} | {i['id']}" for i in self.items]
        if self.items:
            self.matches.current(0)
            self.show_sources()
        else:
            self.matches.set("검색 결과 없음")
            self.lt.delete(*self.lt.get_children())
            self.rows = []

    def show_sources(self):
        self.lt.delete(*self.lt.get_children())
        self.prob.set("")
        idx = self.matches.current()
        if idx < 0:
            return
        self.rows = self.p.sources(self.items[idx]["id"])
        for j, r in enumerate(self.rows):
            self.lt.insert(
                "",
                "end",
                iid=str(j),
                values=(
                    r["location"],
                    r["container"],
                    "미확인" if r["probability"] is None else f"{r['probability'] * 100:g}%",
                    r["source"],
                    r["version"],
                ),
            )
        self.lr.set(
            "기록 없음: 허가된 획득처 JSON을 가져오세요."
            if not self.rows
            else "표시된 출처와 버전을 확인하세요. 확률 미확인 자료는 수치 계산에 사용하지 않습니다."
        )

    def select_source(self, *_):
        sel = self.lt.selection()
        if sel:
            p = self.rows[int(sel[0])]["probability"]
            self.prob.set("" if p is None else str(p * 100))

    def import_sources(self):
        p = filedialog.askopenfilename(parent=self.win, filetypes=[("획득처 JSON", "*.json")])
        if not p:
            return
        try:
            n = self.p.import_sources(p)
            messagebox.showinfo("가져오기", f"{n}개 획득처 저장", parent=self.win)
            self.show_sources()
        except Exception as e:
            messagebox.showerror("가져오기 실패", str(e), parent=self.win)

    def calc(self):
        try:
            chance, mean, n90 = loot_estimate(float(self.prob.get()) / 100, int(self.n.get()))
            self.lr.set(
                f"1개 이상 획득 확률 {chance:.2%} / 첫 성공 평균 {'불가' if mean is None else f'{mean:.2f}회'} / 90% 이상 필요 횟수 {fmt(n90)}\n독립·고정 확률 가정, 실제 스폰/수량/중복 컨테이너 미반영."
            )
        except ValueError:
            messagebox.showerror("입력 오류", "0~100% 및 1~1,000,000회 정수를 입력하세요.", parent=self.win)
