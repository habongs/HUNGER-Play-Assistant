"""Multi-character profile setup, switcher dialog, and account shared-stash editor."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from growth import GrowthGuide
from growth_seed import LIVING_CHARACTERS, PROFESSION_PAIRS


_CHAR_CHOICES = [f"{c['name_ko']} ({c['name_en']})" for c in LIVING_CHARACTERS]
_CHAR_KEYS = [c["character_key"] for c in LIVING_CHARACTERS]
_PROF_CHOICES = ["(미선택)"] + sorted(PROFESSION_PAIRS.keys())


class ProfileManagerDialog:
    """Modal or modeless profile setup / management window."""

    def __init__(self, app, *, first_run: bool = False):
        self.app = app
        self.s = app.s
        self.first_run = first_run
        self.win = tk.Toplevel(app.root)
        self.win.title("HUNGER · 캐릭터 프로필 설정" if first_run else "HUNGER · 캐릭터 프로필 관리")
        self.win.geometry("760x540")
        self.win.minsize(680, 480)
        self.win.transient(app.root)
        if first_run:
            self.win.grab_set()

        header = ttk.Frame(self.win, padding=12)
        header.pack(fill="x")
        ttk.Label(
            header,
            text="캐릭터 프로필 생성 · 선택" if first_run else "캐릭터 프로필 관리",
            style="Heading.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            header,
            text="같은 캐릭터 종류도 별명으로 여러 프로필을 만들 수 있습니다. 캐릭터별 퀘스트·가방·창고·빌드가 완전히 분리됩니다.",
            wraplength=700,
        ).pack(anchor="w", pady=(2, 0))

        body = ttk.Panedwindow(self.win, orient="horizontal")
        body.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        left = ttk.Frame(body)
        body.add(left, weight=2)
        self.tree = ttk.Treeview(
            left,
            columns=("name", "char", "lvl", "active"),
            show="headings",
            selectmode="browse",
            height=12,
        )
        for cid, label, width in (
            ("name", "프로필 별명", 145),
            ("char", "캐릭터", 95),
            ("lvl", "Lv", 42),
            ("active", "상태", 65),
        ):
            self.tree.heading(cid, text=label)
            self.tree.column(cid, width=width, anchor="w" if cid == "name" else "center")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        lbtns = ttk.Frame(left, padding=(0, 6, 0, 0))
        lbtns.pack(fill="x")
        ttk.Button(lbtns, text="선택 프로필 활성화", command=self._activate_selected).pack(side="left", padx=(0, 4))
        ttk.Button(lbtns, text="삭제", command=self._delete_selected).pack(side="left")

        right = ttk.Frame(body, padding=(12, 0, 0, 0))
        body.add(right, weight=3)

        self.editing_id: int | None = None
        self.name_var = tk.StringVar()
        self.char_var = tk.StringVar(value=_CHAR_CHOICES[0])
        self.level_var = tk.StringVar(value="1")
        self.points_var = tk.StringVar(value="0")
        self.build_var = tk.StringVar()
        self.prof1_var = tk.StringVar(value="(미선택)")
        self.prof1_lvl_var = tk.StringVar(value="0")
        self.prof2_var = tk.StringVar(value="(미선택)")
        self.prof2_lvl_var = tk.StringVar(value="0")

        form = ttk.Frame(right)
        form.pack(fill="x")

        def add_row(r, label, widget):
            ttk.Label(form, text=label).grid(row=r, column=0, sticky="w", pady=4)
            widget.grid(row=r, column=1, sticky="ew", padx=(8, 0), pady=4)

        form.columnconfigure(1, weight=1)
        add_row(0, "프로필 별명", ttk.Entry(form, textvariable=self.name_var))
        add_row(1, "캐릭터 종류", ttk.Combobox(form, state="readonly", values=_CHAR_CHOICES, textvariable=self.char_var))
        add_row(2, "캐릭터 레벨 (1~100)", ttk.Entry(form, textvariable=self.level_var))
        add_row(3, "잔여 숙련 포인트", ttk.Entry(form, textvariable=self.points_var))
        self.build_combo = ttk.Combobox(form, state="readonly", textvariable=self.build_var)
        add_row(4, "기본 성장 빌드", self.build_combo)
        add_row(5, "주 직업", ttk.Combobox(form, state="readonly", values=_PROF_CHOICES, textvariable=self.prof1_var))
        add_row(6, "주 직업 숙련 (0~300)", ttk.Entry(form, textvariable=self.prof1_lvl_var))
        add_row(7, "보조 직업", ttk.Combobox(form, state="readonly", values=_PROF_CHOICES, textvariable=self.prof2_var))
        add_row(8, "보조 직업 숙련 (0~300)", ttk.Entry(form, textvariable=self.prof2_lvl_var))

        self.hint_var = tk.StringVar(
            value="기존 프로필을 수정해 연결하거나, 새 캐릭터 프로필을 추가하세요."
        )
        ttk.Label(right, textvariable=self.hint_var, wraplength=340, foreground="#175f50").pack(
            anchor="w", pady=(10, 6)
        )

        rbtns = ttk.Frame(right)
        rbtns.pack(fill="x", pady=4)
        ttk.Button(rbtns, text="선택 프로필 저장", command=self._save_selected).pack(side="left", padx=(0, 6))
        ttk.Button(rbtns, text="새 프로필로 추가", command=self._create_new).pack(side="left", padx=(0, 6))
        ttk.Button(rbtns, text="닫기", command=self._close).pack(side="right")

        self._build_ids: list[str] = []
        self._load_builds(self.s.active_profile_id)
        self._refresh_list()

    def _load_builds(self, profile_id: int | None = None):
        guide = GrowthGuide(self.s)
        builds = guide.list_builds(profile_id)
        self._build_ids = [b["build_id"] for b in builds]
        labels = [f"{b['name']} ({b['color_hex']})" for b in builds]
        self.build_combo["values"] = labels
        if labels:
            self.build_combo.current(0)

    def _refresh_list(self):
        self.tree.delete(*self.tree.get_children())
        self._profiles = {p.profile_id: p for p in self.s.profiles.list_profiles()}
        active_id = self.s.active_profile_id
        for p in self._profiles.values():
            status = "사용 중" if p.profile_id == active_id else ("기존 기록" if p.is_legacy else "")
            self.tree.insert(
                "",
                "end",
                iid=str(p.profile_id),
                values=(p.profile_name, p.character_label.split(" ")[0], p.character_level, status),
            )
        if str(active_id) in self.tree.get_children():
            self.tree.selection_set(str(active_id))
            self._on_select()

    def _on_select(self, *_):
        sel = self.tree.selection()
        if not sel:
            return
        pid = int(sel[0])
        p = self._profiles.get(pid)
        if not p:
            return
        self.editing_id = pid
        self._load_builds(pid)
        self.name_var.set(p.profile_name)
        ck = p.character_key.lower()
        if ck in _CHAR_KEYS:
            self.char_var.set(_CHAR_CHOICES[_CHAR_KEYS.index(ck)])
        else:
            self.char_var.set(_CHAR_CHOICES[0])
        self.level_var.set(str(p.character_level))
        self.points_var.set(str(p.mastery_points))
        if p.active_build_id in self._build_ids:
            self.build_combo.current(self._build_ids.index(p.active_build_id))
        self.prof1_var.set(p.primary_profession if p.primary_profession in _PROF_CHOICES else "(미선택)")
        self.prof1_lvl_var.set(str(p.primary_prof_level))
        self.prof2_var.set(p.secondary_profession if p.secondary_profession in _PROF_CHOICES else "(미선택)")
        self.prof2_lvl_var.set(str(p.secondary_prof_level))
        if p.is_legacy:
            self.hint_var.set("기존 기록이 보존된 프로필입니다. 캐릭터 정보와 별명을 저장해 연결할 수 있습니다.")
        else:
            self.hint_var.set(f"선택 프로필: {p.display_tag}")

    def _read_form(self):
        c_idx = _CHAR_CHOICES.index(self.char_var.get()) if self.char_var.get() in _CHAR_CHOICES else 0
        ckey = _CHAR_KEYS[c_idx]
        lvl = int(self.level_var.get().strip())
        pts = int(self.points_var.get().strip())
        b_idx = self.build_combo.current()
        bid = self._build_ids[b_idx] if 0 <= b_idx < len(self._build_ids) else "preset_farming_efficiency"
        p1 = "" if self.prof1_var.get() == "(미선택)" else self.prof1_var.get()
        p2 = "" if self.prof2_var.get() == "(미선택)" else self.prof2_var.get()
        p1l = int(self.prof1_lvl_var.get().strip() or "0")
        p2l = int(self.prof2_lvl_var.get().strip() or "0")
        return self.name_var.get(), ckey, lvl, pts, bid, p1, p1l, p2, p2l

    def _save_selected(self):
        if self.editing_id is None:
            return
        try:
            name, ckey, lvl, pts, bid, p1, p1l, p2, p2l = self._read_form()
            self.s.profiles.update(
                self.editing_id,
                profile_name=name,
                character_key=ckey,
                character_level=lvl,
                mastery_points=pts,
                active_build_id=bid,
                primary_profession=p1,
                primary_prof_level=p1l,
                secondary_profession=p2,
                secondary_prof_level=p2l,
                clear_legacy_flag=True,
            )
            self._refresh_list()
            self.app.on_profile_switched()
            self.hint_var.set("프로필 저장 완료")
        except Exception as exc:
            messagebox.showerror("프로필 저장 오류", str(exc), parent=self.win)

    def _create_new(self):
        try:
            name, ckey, lvl, pts, bid, p1, p1l, p2, p2l = self._read_form()
            row = self.s.db.execute(
                "SELECT profile_id, is_preset FROM HA_Build WHERE build_id=?", (bid,)
            ).fetchone()
            clone_source = None
            initial_bid = bid
            if row is not None and not (int(row["profile_id"]) == 0 and int(row["is_preset"]) == 1):
                # Never share another profile's private build directly; clone independently after creation!
                clone_source = bid
                initial_bid = "preset_farming_efficiency"
            prof = self.s.profiles.create(
                name,
                ckey,
                lvl,
                mastery_points=pts,
                active_build_id=initial_bid,
                primary_profession=p1,
                primary_prof_level=p1l,
                secondary_profession=p2,
                secondary_prof_level=p2l,
                activate=True,
            )
            if clone_source:
                GrowthGuide(self.s).clone_build(clone_source, prof.profile_id, activate=True)
            self._load_builds(prof.profile_id)
            self._refresh_list()
            self.app.on_profile_switched()
            self.hint_var.set(f"새 프로필 생성 및 활성화: {prof.display_tag}")
        except Exception as exc:
            messagebox.showerror("프로필 생성 오류", str(exc), parent=self.win)

    def _activate_selected(self):
        if self.editing_id is None:
            return
        try:
            prof = self.s.profiles.switch(self.editing_id)
            self._refresh_list()
            self.app.on_profile_switched()
            self.hint_var.set(f"프로필 전환 완료: {prof.display_tag}")
        except Exception as exc:
            messagebox.showerror("프로필 전환 오류", str(exc), parent=self.win)

    def _delete_selected(self):
        if self.editing_id is None:
            return
        p = self._profiles.get(self.editing_id)
        if not p:
            return
        if not messagebox.askyesno(
            "프로필 삭제",
            f"'{p.profile_name}' 프로필과 해당 캐릭터의 개인 재고·퀘스트·빌드 기록을 삭제할까요?\n"
            "(계정 공용 보관함 및 다른 캐릭터 프로필은 유지됩니다.)",
            parent=self.win,
        ):
            return
        try:
            self.s.profiles.delete(self.editing_id)
            self._refresh_list()
            self.app.on_profile_switched()
        except Exception as exc:
            messagebox.showerror("프로필 삭제 오류", str(exc), parent=self.win)

    def _close(self):
        self.s.profiles.mark_setup_done()
        if self.first_run:
            self.win.grab_release()
        self.win.destroy()
