"""Manual price comparisons, raid journal and profession levels."""
import sqlite3
import tkinter as tk
from tkinter import messagebox, ttk

from economy import Economy, OUTCOMES, raid_summary
from planner_ui import table


def _bar(parent):
    frame = ttk.Frame(parent, padding=(10, 5))
    frame.pack(fill='x')
    return frame


def _field(frame, label, width=12):
    ttk.Label(frame, text=label).pack(side='left')
    value = tk.StringVar(frame)
    ttk.Entry(frame, width=width, textvariable=value).pack(side='left', padx=(5, 12))
    return value


def _amount(field, optional=False):
    text = field.get().strip()
    if not text and optional:
        return None
    if not text.isdecimal():
        raise ValueError('금액과 레벨은 0 이상의 정수로 입력하세요.')
    return int(text)


def _fmt(value):
    return '?' if value is None else f'{value:,}'


class EconomyWindow:
    def __init__(self, app):
        self.app = app
        self.book = Economy(app.s)
        self.win = tk.Toplevel(app.root)
        self.win.title('HUNGER · 상인 · 출격 · 직업')
        self.win.geometry('940x570')
        self.win.minsize(780, 460)
        header = _bar(self.win)
        self.heading_var = tk.StringVar(value='개인 기록')
        ttk.Label(header, textvariable=self.heading_var, style='Heading.TLabel').pack(side='left')
        ttk.Button(header, text='새로 고침', command=self.refresh).pack(side='right')
        tabs = ttk.Notebook(self.win)
        tabs.pack(fill='both', expand=True, padx=10, pady=8)
        for title, build in [('상인 매입가', self._traders), ('출격 일지', self._journal),
                             ('직업 · 제작법', self._skills)]:
            page = ttk.Frame(tabs, padding=6)
            tabs.add(page, text=title)
            build(page)
        self.refresh()

    def _save(self, callback):
        try:
            callback()
        except (ValueError, sqlite3.Error) as exc:
            messagebox.showerror('기록 확인', str(exc), parent=self.win)

    def refresh(self):
        prof = self.app.s.profiles.active()
        self.heading_var.set(f'개인 기록 · [{prof.display_tag}]  (시세는 공용, 출격·직업·제작법은 캐릭터별 분리)')
        self._search(self.app.selected)
        self._load_raids()
        self._load_skills()

    def _traders(self, page):
        ttk.Label(page, padding=10, text='상인별 최근 입력 단가를 비교합니다. 실제 판매 전 갱신 시각과 보호 설정을 확인하세요.').pack(anchor='w')
        bar = _bar(page)
        self.query = _field(bar, '이름 / ID', 18)
        ttk.Button(bar, text='검색', command=self._search).pack(side='left')
        self.items = ttk.Combobox(bar, state='readonly')
        self.items.pack(side='left', fill='x', expand=True, padx=6)
        self.items.bind('<<ComboboxSelected>>', lambda _: self._load_prices())
        bar = _bar(page)
        self.trader = _field(bar, '상인', 18)
        self.price = _field(bar, '1개 매입가(동)')
        ttk.Button(bar, text='단가 기록 / 갱신', command=lambda: self._save(self._record_price)).pack(side='left')
        self.best = ttk.Label(page, padding=10, foreground='#196444', wraplength=710)
        self.best.pack(anchor='w')
        self.quotes = table(page, [('who', '상인', 220), ('price', '단가(동)', 130),
                                   ('seen', '기록 시각(UTC)', 180)], height=7)
        self.quotes.bind('<<TreeviewSelect>>', self._pick_trader)

    def _search(self, selected=None):
        if selected is not None:
            self.query.set(selected)
        rows = self.app.s.search(self.query.get(), limit=1000)
        self.item_ids = [row['id'] for row in rows]
        self.items['values'] = [f"{r['ko']} · {r['en']} · {r['id']}" for r in rows]
        if selected in self.item_ids:
            self.items.current(self.item_ids.index(selected))
        elif len(rows) == 1:
            self.items.current(0)
        else:
            self.items.set('비교할 아이템을 선택하세요.' if rows else '검색 결과 없음')
        self._load_prices()

    def _load_prices(self):
        self.price.set('')
        self.quotes.delete(*self.quotes.get_children())
        index = self.items.current()
        self.item_id = self.item_ids[index] if index >= 0 else None
        rows = self.book.prices(self.item_id)
        if not rows:
            self.best.config(text='기록된 단가가 없습니다.')
            return
        best = rows[0]['price']
        names = ', '.join(r['trader'] for r in rows if r['price'] == best)
        self.best.config(text=f'최고 기록 단가  {best:,}동  ·  {names}')
        for r in rows:
            self.quotes.insert('', 'end', values=(r['trader'], _fmt(r['price']), r['seen']))

    def _pick_trader(self, _event):
        if selected := self.quotes.selection():
            self.trader.set(self.quotes.set(selected[0], 'who'))

    def _record_price(self):
        self.book.record_price(self.item_id, self.trader.get(), _amount(self.price))
        self._load_prices()

    def _journal(self, page):
        ttk.Label(page, padding=10, text='빈 금액은 미확인(?)으로 남습니다. 수입과 비용이 모두 있는 출격만 합산합니다.').pack(anchor='w')
        bar = _bar(page)
        self.area = _field(bar, '지도', 17)
        self.outcome = ttk.Combobox(bar, values=OUTCOMES, state='readonly', width=8)
        self.outcome.pack(side='left', padx=(0, 16))
        self.revenue = _field(bar, '수입(동)')
        self.cost = _field(bar, '비용(동)')
        bar = _bar(page)
        self.raid_button = ttk.Button(bar, command=lambda: self._save(self._record_raid))
        self.raid_button.pack(side='left')
        ttk.Button(bar, text='새 입력', command=self._reset_raid).pack(side='left', padx=6)
        ttk.Label(bar, text='기록을 두 번 클릭하면 수정할 수 있습니다.').pack(side='left')
        self.total = ttk.Label(page, padding=10, wraplength=720)
        self.total.pack(anchor='w')
        self.raid_list = table(page, [('seen', '기록 시각(UTC)', 155), ('area', '지도', 140),
                                      ('outcome', '결과', 80), ('revenue', '수입(동)', 100),
                                      ('cost', '비용(동)', 100), ('net', '순익(동)', 100)], height=7)
        self.raid_list.bind('<Double-1>', self._edit_raid)
        self._reset_raid()

    def _reset_raid(self):
        self.edit_id = None
        self.raid_button.config(text='출격 추가')
        self.revenue.set('')
        self.cost.set('')
        self.outcome.current(0)

    def _edit_raid(self, event):
        key = self.raid_list.identify_row(event.y)
        if not key:
            return
        self.edit_id = int(key)
        r = self.raid_rows[self.edit_id]
        self.raid_button.config(text=f'#{key} 수정 저장')
        self.area.set(r['area'])
        self.outcome.set(r['outcome'])
        self.revenue.set('' if r['revenue'] is None else str(r['revenue']))
        self.cost.set('' if r['cost'] is None else str(r['cost']))

    def _record_raid(self):
        self.book.record_raid(self.area.get(), self.outcome.get(), _amount(self.revenue, True),
                              _amount(self.cost, True), self.edit_id)
        self._reset_raid()
        self._load_raids()

    def _load_raids(self):
        rows = self.book.raids()
        self.raid_rows = {r['id']: r for r in rows}
        self.raid_list.delete(*self.raid_list.get_children())
        for r in rows:
            self.raid_list.insert('', 'end', iid=str(r['id']), values=(
                r['seen'], r['area'], r['outcome'], _fmt(r['revenue']), _fmt(r['cost']), _fmt(r['net'])))
        s = raid_summary(rows)
        self.total.config(text=f"출격 {s['count']}회  ·  탈출 {s['escaped']}회  ·  사망 {s['died']}회\n"
                               f"정산 {s['complete']}회  ·  수입 {_fmt(s['revenue'])}동  ·  "
                               f"비용 {_fmt(s['cost'])}동  ·  순익 {_fmt(s['net'])}동")

    def _skills(self, page):
        ttk.Label(page, padding=10, text='메인 화면에서 제작법 등록을 저장하고 새로 고침하세요. 아래에서 직업과 제작법을 연결합니다.').pack(anchor='w')
        bar = _bar(page)
        self.profession = _field(bar, '직업', 16)
        self.level = _field(bar, '레벨', 7)
        ttk.Button(bar, text='레벨 저장', command=lambda: self._save(self._record_level)).pack(side='left')
        self.jobs = table(page, [('name', '직업', 190), ('level', '레벨', 80)], height=4)
        self.jobs.bind('<<TreeviewSelect>>', self._pick_job)
        bar = _bar(page)
        ttk.Button(bar, text='입력한 직업·레벨 저장 및 선택 제작법 연결',
                   command=lambda: self._save(lambda: self._record_level(True))).pack(side='left')
        ttk.Button(bar, text='연결 해제', command=lambda: self._save(self._unlink)).pack(side='left', padx=8)
        self.recipe_list = table(page, [('ko', '등록한 제작법', 230), ('job', '연결 직업', 120),
                                        ('id', '아이템 ID', 270)], height=5)

    def _load_skills(self):
        self.jobs.delete(*self.jobs.get_children())
        self.recipe_list.delete(*self.recipe_list.get_children())
        for r in self.book.professions():
            self.jobs.insert('', 'end', values=(r['name'], r['level']))
        for r in self.book.recipes():
            self.recipe_list.insert('', 'end', iid=r['id'], values=(r['ko'], r['profession'] or '—', r['id']))

    def _pick_job(self, _event):
        if selected := self.jobs.selection():
            self.profession.set(self.jobs.set(selected[0], 'name'))
            self.level.set(self.jobs.set(selected[0], 'level'))

    def _recipe(self):
        if not self.recipe_list.selection():
            raise ValueError('등록한 제작법을 선택하세요.')
        return self.recipe_list.selection()[0]

    def _record_level(self, link=False):
        self.book.save_profession(self.profession.get(), _amount(self.level), self._recipe() if link else None)
        self._load_skills()

    def _unlink(self):
        self.book.unlink_recipe(self._recipe())
        self._load_skills()
