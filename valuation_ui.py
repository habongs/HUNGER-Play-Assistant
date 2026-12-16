"""On-demand bag and container comparisons. No inventory writes or game input."""

import tkinter as tk
from tkinter import filedialog, ttk

from auto_stock_sync import (
    StashPageAccumulator,
    build_stock_sync_preview,
    capture_and_analyze_live_inventory,
    commit_stock_sync,
    undo_last_stock_sync,
)
from planner_ui import table
from stash_planner import get_stash_config, plan_stash_cleanup, save_stash_config
from valuation import container_estimates, plan_bag
from vision_v2 import HAS_OPENCV


def _field(parent, label, initial):
    ttk.Label(parent, text=label).pack(side="left")
    value = tk.StringVar(parent, initial)
    ttk.Entry(parent, textvariable=value, width=9).pack(side="left", padx=(5, 15))
    return value


class ValuationWindow:
    def __init__(self, app):
        self.app, self.s = app, app.s
        self.win = tk.Toplevel(app.root)
        self.win.title("HUNGER · 가방 교체 · 창고 정리 · 컨테이너 기대값")
        self.win.geometry("1020x640")
        self.win.minsize(820, 500)
        self.item_id = None

        top = ttk.Frame(self.win, padding=12)
        top.pack(fill="x")
        ttk.Button(top, text="메인 선택 불러오기", command=self.refresh).pack(side="right")
        self.title = tk.StringVar(self.win)
        ttk.Label(top, textvariable=self.title, style="Heading.TLabel").pack(anchor="w")
        self.info = tk.StringVar(self.win)
        ttk.Label(top, textvariable=self.info, wraplength=760).pack(anchor="w")
        self.tabs = tabs = ttk.Notebook(self.win)
        tabs.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        stash_tab, sync_tab, bag, sources = ttk.Frame(tabs), ttk.Frame(tabs), ttk.Frame(tabs), ttk.Frame(tabs)
        tabs.add(stash_tab, text="창고 정리 · 칸수 계산")
        tabs.add(sync_tab, text="실시간 재고 동기화 (v0.8.0)")
        tabs.add(bag, text="가방 교체")
        tabs.add(sources, text="컨테이너 기대값")
        self._sync_tab = sync_tab

        # --- Tab 1: Stash Capacity & Cleanup Planner (read-only advice, per-profile config) ---
        scfg = get_stash_config(self.s)
        s_ctrl = ttk.Frame(stash_tab, padding=10)
        s_ctrl.pack(fill="x")
        self.stash_cap = _field(s_ctrl, "총 창고 칸", str(scfg["capacity"]))
        self.stash_obs = _field(s_ctrl, "화면 사용 칸(선택)", "")
        self.stash_tgt = _field(s_ctrl, "목표 여유 칸", str(scfg["target_free"]))
        self.stash_prot_future = tk.BooleanVar(self.win, value=bool(scfg["protect_future_quests"]))
        self.stash_prot_high = tk.BooleanVar(self.win, value=bool(scfg["protect_high_value"]))
        ttk.Checkbutton(s_ctrl, text="미래 퀘스트 보호", variable=self.stash_prot_future,
                        command=self.refresh_stash_cleanup).pack(side="left", padx=(4, 8))
        ttk.Checkbutton(s_ctrl, text="고가 보호", variable=self.stash_prot_high,
                        command=self.refresh_stash_cleanup).pack(side="left", padx=(0, 10))
        ttk.Button(s_ctrl, text="계산 · 설정 저장", command=self.save_and_refresh_stash).pack(side="left")

        self.stash_summary = tk.StringVar(self.win)
        ttk.Label(stash_tab, textvariable=self.stash_summary, wraplength=920, padding=(10, 4),
                  foreground="#196444").pack(fill="x")
        self.stash_meta = tk.StringVar(self.win)
        ttk.Label(stash_tab, textvariable=self.stash_meta, wraplength=920, padding=(10, 2)).pack(fill="x")
        ttk.Label(
            stash_tab, padding=10, wraplength=920,
            text="진행 중 퀘스트, 미래 퀘스트(옵션), 개인 잠금, 열쇠·지도·미등록 제작법, 수량/가격 미확인 품목은 절대 처분 후보에 넣지 않습니다. "
                 "1스택=1칸 기준 추정치이며 실제 이동·판매·폐기는 게임에서 직접 결정하세요.",
        ).pack(side="bottom", fill="x")
        self.cleanup_table = table(stash_tab, [
            ("name", "정리 추천 품목", 180),
            ("remove", "처분 수량", 80),
            ("keep", "유지 수량", 80),
            ("slots", "확보 칸", 65),
            ("val", "예상 기준가(동)", 110),
            ("reason", "사유 · 주의", 270),
        ], height=9)
        self._stash_profile_id = scfg["profile_id"]

        # --- Tab 2: v0.8.0 High-Confidence Stash/Bag Sync (scroll dedup + before/after + undo) ---
        self._sync_place = tk.StringVar(self.win, value="stash")
        self._sync_acc = StashPageAccumulator("stash")
        self._sync_preview = None
        sync_ctrl = ttk.Frame(sync_tab, padding=10)
        sync_ctrl.pack(fill="x")
        ttk.Radiobutton(sync_ctrl, text="창고(스크롤 누적)", variable=self._sync_place, value="stash",
                        command=self._reset_sync_pages).pack(side="left", padx=(0, 8))
        ttk.Radiobutton(sync_ctrl, text="가방(1회 스캔)", variable=self._sync_place, value="bag",
                        command=self._reset_sync_pages).pack(side="left", padx=(0, 12))
        ttk.Button(sync_ctrl, text="활성 창 페이지 추가", command=self._capture_sync_page,
                   state="normal" if HAS_OPENCV else "disabled").pack(side="left", padx=2)
        ttk.Button(sync_ctrl, text="PNG 파일 분석", command=self._import_sync_png,
                   state="normal" if HAS_OPENCV else "disabled").pack(side="left", padx=2)
        ttk.Button(sync_ctrl, text="페이지 초기화", command=self._reset_sync_pages).pack(side="left", padx=2)
        ttk.Button(sync_ctrl, text="고신뢰 재고 반영", command=self._commit_sync).pack(side="right", padx=2)
        ttk.Button(sync_ctrl, text="최근 동기화 되돌리기", command=self._undo_sync).pack(side="right", padx=2)
        self.sync_status = tk.StringVar(
            self.win,
            value="HUNGER 창고/가방을 연 상태에서 [활성 창 페이지 추가] 또는 [PNG 파일 분석]을 누르세요. 가림·미인식 항목은 기존 재고를 유지합니다.",
        )
        ttk.Label(sync_tab, textvariable=self.sync_status, wraplength=920, padding=(10, 4),
                  foreground="#196444").pack(fill="x")
        ttk.Label(
            sync_tab, padding=10, wraplength=920,
            text="신뢰도 0.86 이상(또는 수동 확인 아이콘)이며 수량이 명확한 슬롯만 합산합니다. "
                 "가려지거나 미인식된 칸은 절대 0으로 덮어쓰지 않으며, 반영 후 [최근 동기화 되돌리기]로 1클릭 복구할 수 있습니다.",
        ).pack(side="bottom", fill="x")
        self.sync_table = table(sync_tab, [
            ("name", "인식 품목", 190),
            ("before", "기존 재고", 85),
            ("after", "관측 합계", 85),
            ("stacks", "스택 수", 70),
            ("score", "최소 신뢰도", 85),
            ("status", "변경 여부", 120),
        ], height=9)

        controls = ttk.Frame(bag, padding=10)
        controls.pack(fill="x")
        self.amount = _field(controls, "획득할 수량", "1")
        self.free = _field(controls, "현재 빈칸", "")
        ttk.Button(controls, text="교체 비교", command=self.refresh).pack(side="left")
        self.summary = tk.StringVar(self.win)
        ttk.Label(bag, textvariable=self.summary, wraplength=700, padding=10,
                  foreground="#196444").pack(fill="x")
        ttk.Label(
            bag, padding=10, wraplength=700,
            text="같은 품목을 합치고 한 스택이 한 칸을 차지한다고 가정합니다. "
                 "잠금, 양수 목표, 퀘스트 연관, 미확인 재고와 특수 용도 품목은 교체에서 제외합니다. "
                 "실제 크기와 수량을 직접 확인하세요. 재고는 바뀌지 않습니다.",
        ).pack(side="bottom", fill="x")
        self.swaps = table(bag, [
            ("name", "교체 검토 품목", 180), ("id", "아이템 ID", 235),
            ("qty", "덜어낼 수량", 90), ("slots", "확보 칸", 75), ("loss", "차감 기준가(동)", 120),
        ], height=7)

        controls = ttk.Frame(sources, padding=10)
        controls.pack(fill="x")
        self.mean = _field(controls, "획득 성공 시 평균 수량", "1")
        ttk.Button(controls, text="기대값 계산", command=self.refresh).pack(side="left")
        self.source_note = tk.StringVar(self.win)
        ttk.Label(sources, textvariable=self.source_note, padding=10, wraplength=700).pack(fill="x")
        ttk.Label(
            sources, padding=10, wraplength=700,
            text="수색 1회당 해당 품목의 기대 기준가 = 1개 이상 얻을 확률 × 성공 시 평균 수량 × 기준 단가. "
                 "출처별로 따로 계산하며 다른 전리품, 실제 매입가, 이동 비용은 반영하지 않습니다.",
        ).pack(side="bottom", fill="x")
        self.sources = table(sources, [
            ("area", "위치", 120), ("container", "컨테이너", 155), ("prob", "성공률", 70),
            ("value", "기대값(동/회)", 110), ("source", "출처", 140), ("version", "버전", 105),
        ], height=7)
        for var in (self.amount, self.free, self.mean):
            var.trace_add("write", self._clear)
        self.win.bind("<Return>", lambda _: self.refresh())
        self.refresh()

    def _clear(self, *_):
        for tree in (self.swaps, self.sources):
            tree.delete(*tree.get_children())
        self.summary.set("현재 빈칸을 입력하고 교체 비교를 누르세요.")
        self.source_note.set("기대값 계산을 누르세요.")

    def select_sync_tab(self):
        try:
            self.tabs.select(self._sync_tab)
        except tk.TclError:
            pass

    def _reset_sync_pages(self):
        self._sync_acc = StashPageAccumulator(self._sync_place.get())
        self._sync_preview = None
        self.sync_table.delete(*self.sync_table.get_children())
        self.sync_status.set("누적 페이지를 초기화했습니다. 새 화면을 추가하세요.")

    def _render_sync_preview(self, extra_msg: str = ""):
        self.sync_table.delete(*self.sync_table.get_children())
        prev = build_stock_sync_preview(
            self.s,
            self._sync_acc.rows,
            place=self._sync_acc.place,
            pages_merged=self._sync_acc.pages,
            source="screen",
        )
        self._sync_preview = prev
        self.sync_status.set(f"{extra_msg}  {prev.note}".strip())
        for c in prev.candidates:
            b_txt = "미등록" if c.before_qty is None else f"{c.before_qty:,}"
            st_txt = "변경 예정" if c.changed else "동일"
            self.sync_table.insert("", "end", values=(
                c.name_ko, b_txt, f"{c.observed_qty:,}", f"{c.stack_count}칸", f"{c.min_score:.2f}", st_txt,
            ))

    def _capture_sync_page(self):
        analysis, msg = capture_and_analyze_live_inventory(self.s)
        if analysis is None:
            self.sync_status.set(msg)
            return
        ok, merge_msg = self._sync_acc.add_analysis(analysis)
        if not ok:
            self.sync_status.set(merge_msg)
            return
        self._render_sync_preview(merge_msg)

    def _import_sync_png(self):
        if not HAS_OPENCV:
            self.sync_status.set("OpenCV(cv2)가 필요합니다.")
            return
        path = filedialog.askopenfilename(
            parent=self.win,
            title="창고 또는 가방 스크린샷 선택",
            filetypes=[("이미지 파일", "*.png *.jpg *.jpeg *.bmp")],
        )
        if not path:
            return
        import cv2
        import numpy as np
        from vision_v2.engine import VisionV2Engine

        buf = np.fromfile(path, dtype=np.uint8)
        bgr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if bgr is None:
            self.sync_status.set("이미지를 읽지 못했습니다.")
            return
        eng = VisionV2Engine(self.s, allow_ocr_fallback=False)
        analysis = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=False)
        ok, merge_msg = self._sync_acc.add_analysis(analysis)
        if not ok:
            self.sync_status.set(merge_msg)
            return
        self._render_sync_preview(merge_msg)

    def _commit_sync(self):
        if self._sync_preview is None or not self._sync_preview.candidates:
            self.sync_status.set("반영할 고신뢰 후보가 없습니다. 먼저 페이지를 분석하세요.")
            return
        try:
            changed = commit_stock_sync(self.s, self._sync_preview)
        except ValueError as exc:
            self.sync_status.set(f"반영 보류: {exc}")
            return
        self.sync_status.set(f"고신뢰 재고 반영 완료 ({changed}종 갱신 · 언제든 되돌리기 가능).")
        self._sync_preview = None
        if hasattr(self.app, "stock_changed"):
            self.app.stock_changed()
        self.refresh_stash_cleanup()

    def _undo_sync(self):
        try:
            place, restored = undo_last_stock_sync(self.s)
        except ValueError as exc:
            self.sync_status.set(f"되돌리기 불가: {exc}")
            return
        place_ko = "창고" if place == "stash" else "가방"
        self.sync_status.set(f"최근 {place_ko} 동기화 되돌리기 완료 ({restored}종 이전 수량 복구).")
        if hasattr(self.app, "stock_changed"):
            self.app.stock_changed()
        self.refresh_stash_cleanup()

    def _parse_stash_inputs(self):
        cap = int(self.stash_cap.get().strip())
        tgt = int(self.stash_tgt.get().strip())
        obs_raw = self.stash_obs.get().strip()
        obs = int(obs_raw) if obs_raw else None
        return cap, obs, tgt

    def save_and_refresh_stash(self):
        try:
            cap, _obs, tgt = self._parse_stash_inputs()
            save_stash_config(
                self.s,
                capacity=cap,
                target_free=tgt,
                protect_future_quests=bool(self.stash_prot_future.get()),
                protect_high_value=bool(self.stash_prot_high.get()),
            )
        except ValueError as exc:
            self.stash_summary.set(f"입력 오류: {exc}")
            return
        self.refresh_stash_cleanup()

    def refresh_stash_cleanup(self):
        self.cleanup_table.delete(*self.cleanup_table.get_children())
        if self._stash_profile_id != self.s.active_profile_id:
            scfg = get_stash_config(self.s)
            self._stash_profile_id = scfg["profile_id"]
            self.stash_cap.set(str(scfg["capacity"]))
            self.stash_tgt.set(str(scfg["target_free"]))
            self.stash_prot_future.set(bool(scfg["protect_future_quests"]))
            self.stash_prot_high.set(bool(scfg["protect_high_value"]))
            self._reset_sync_pages()
        try:
            cap, obs, tgt = self._parse_stash_inputs()
            plan = plan_stash_cleanup(
                self.s,
                capacity=cap,
                observed_used=obs,
                target_free=tgt,
                protect_future_quests=bool(self.stash_prot_future.get()),
                protect_high_value=bool(self.stash_prot_high.get()),
            )
        except ValueError as exc:
            self.stash_summary.set(f"입력 오류: {exc}")
            self.stash_meta.set("")
            return
        self.stash_summary.set(
            f"[{plan.profile_tag}] 사용 {plan.effective_used_slots}/{plan.capacity}칸 · "
            f"현재 여유 {plan.current_free_slots}칸 · 비워야 할 칸 {plan.slots_to_free}칸 · "
            f"추천 확보 {plan.recommended_free_slots}칸 (예상 {plan.total_est_value:,}동)\n{plan.note}"
        )
        self.stash_meta.set(
            f"보호 중 {plan.protected_slot_count}칸 "
            f"(진행 중 퀘스트 점유 {plan.active_quest_slots}칸 · 미래 퀘스트 점유 {plan.future_quest_slots}칸) · "
            f"전체 안전 처분 후보 {len(plan.all_candidates)}종"
        )
        rows = plan.recommended if plan.recommended else plan.all_candidates
        for c in rows:
            why = f"{c.reason} · [{c.caution}]" if c.caution else c.reason
            self.cleanup_table.insert("", "end", values=(
                c.name_ko, f"{c.remove_qty:,}개", f"{c.keep_after_qty:,}개",
                f"{c.freed_slots}칸", f"{c.est_value:,}", why,
            ))

    def refresh(self):
        self._clear()
        self.refresh_stash_cleanup()
        item = self.s.db.execute(
            "SELECT * FROM items WHERE active=1 AND id=?", (self.app.selected,)
        ).fetchone()
        if not item:
            prof = self.s.profiles.active()
            self.title.set(f"창고 정리 · 가방 교체 [{prof.display_tag}]")
            self.info.set("창고 정리는 아이템 선택 없이 바로 계산됩니다. 가방 교체·기대값은 메인에서 아이템을 선택하세요.")
            self.item_id = None
            return
        key = item["id"]
        if self.item_id != key:
            self.item_id = key
            self.amount.set("1")
            self.free.set("")
            self.mean.set("1")
        prof = self.s.profiles.active()
        self.title.set(f'{item["ko"]}  ·  {item["en"]}  [{prof.display_tag}]')
        goal, _ = self.s.target(item)
        stash, bag = self.s.count(key, "stash"), self.s.count(key, "bag")
        value = lambda n: "미확인" if n is None else f"{n:,}"
        self.info.set(
            f'{key}   ·   기준 단가(동) {value(item["price"])}   ·   최대 스택 {item["stack"]}\n'
            f'창고 {value(stash)}   ·   가방 {value(bag)}   ·   목표 {goal if goal is not None else "미설정/미확인"}'
            f'   ·   {self.s.advice(item)[0]}'
        )
        if self.free.get().strip():
            try:
                plan = plan_bag(self.s, key, int(self.amount.get()), int(self.free.get()))
            except ValueError:
                self.summary.set("획득 수량은 1 이상, 빈칸은 0 이상인 100만 이하 정수로 입력하세요.")
            else:
                mode_tag = "퀘스트 우선 · " if getattr(plan, "quest_priority", False) else ""
                loss_val = getattr(plan, "expected_loss", 0)
                self.summary.set(
                    f"{mode_tag}교체 없이 {value(plan.fits)}   ·   교체 포함 {value(plan.take)}"
                    f"   ·   예상 시세 손실 {loss_val:,}동   ·   기준가 순변동 {plan.gain:+,}동\n{plan.note}"
                )
                for swap in plan.swaps:
                    self.swaps.insert("", "end", values=(
                        swap.name, swap.item_id, swap.quantity, swap.slots, f"{swap.loss:,}",
                    ))
        try:
            rows = container_estimates(self.s, key, float(self.mean.get()))
        except ValueError:
            self.source_note.set("성공 시 평균 수량은 1 이상 100만 이하로 입력하세요.")
            return
        self.source_note.set("가격이나 확률을 모르는 행은 미확인으로 표시합니다." if rows else
                             "파밍 플래너에서 사용 권한이 있는 획득처 JSON을 가져오세요.")
        for row in rows:
            p, expected = row["probability"], row["expected"]
            self.sources.insert("", "end", values=(
                row["location"], row["container"], "미확인" if p is None else f"{p:.2%}",
                "미확인" if expected is None else f"{expected:,.2f}", row["source"], row["version"],
            ))
