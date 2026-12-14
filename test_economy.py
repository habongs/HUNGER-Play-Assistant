"""Synthetic records only. The user's DB and original archives are never opened."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from economy import Economy, raid_summary
from store import Store


class EconomyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'stock.sqlite'
        self.catalogue = Path(tmp.name) / 'items.json'
        self.store = Store(self.db)
        self.addCleanup(lambda: self.store.db.close())
        self._import('a', 'b', 'r1', 'r2')
        self.store.save_pref('r1', 3, True, True)
        self.store.put('r1', 'stash', 2)
        self.book = Economy(self.store)

    def _import(self, *ids):
        rows = [dict(id=i, en='Recipe' if i.startswith('r') else 'Sample',
                     category='Recipes' if i.startswith('r') else 'Test') for i in ids]
        self.catalogue.write_text(json.dumps(dict(items=rows)), encoding='utf-8')
        self.store.import_items(self.catalogue)

    def test_prices_by_id_latest_comparison(self):
        for trader, price in [('A', 30), ('B', 22), ('C', 22), (' a ', 0)]:
            self.book.record_price('a', trader, price)
        self.book.record_price('b', 'A', 120)
        rows = self.book.prices('a')
        self.assertEqual([r['price'] for r in rows], [22, 22, 0])
        self.assertEqual({r['trader'] for r in rows[:2]}, {'B', 'C'})
        self.assertRegex(rows[0]['seen'], r'^\d{4}-\d{2}-\d{2} ')
        self.assertEqual(self.book.prices('b')[0]['price'], 120)

    def test_net_unknowns_and_corrections(self):
        self.assertIsNone(raid_summary(self.book.raids())['net'])
        self.book.record_raid('가', '탈출', 10, None)
        key = self.book.record_raid('나', '미확인', None, 7)
        self.assertIsNone(raid_summary(self.book.raids())['revenue'])
        self.book.record_raid('나', '사망', 0, 7, key)
        self.book.record_raid('다', '탈출', 3, 0)
        rows = self.book.raids()
        self.assertEqual([r['net'] for r in rows], [3, -7, None])
        self.assertEqual(raid_summary(rows), dict(count=3, complete=2, escaped=2, died=1,
                                                  revenue=3, cost=7, net=-4))

    def test_link_validation_and_rollback(self):
        self.store.save_pref('a', 1, False, True)
        self.book.save_profession('요리', 2, 'r1')
        for item in ('a', 'r2', 'missing'):
            with self.assertRaises(ValueError):
                self.book.save_profession('요리', 99, item)
        self.assertEqual(self.book.professions()[0]['level'], 2)
        self.assertEqual([r['id'] for r in self.book.recipes()], ['r1'])
        self.book.save_profession('요리', 3)
        self.assertEqual(self.book.recipes()[0]['profession'], '요리')
        self.book.unlink_recipe('r1')
        self.assertIsNone(self.book.recipes()[0]['profession'])
        self.assertEqual(self.store.pref('r1')['recipe_known'], 1)

    def test_reopen_reimport_and_user_data(self):
        self.book.record_price('r1', 'A', 14)
        self.book.save_profession('요리', 3, 'r1')
        self.book.record_raid('가', '탈출', 20, 5)
        self._import('b')
        self.assertFalse(self.book.prices('r1'))
        self.assertFalse(self.book.recipes())
        with self.assertRaises(ValueError):
            self.book.record_price('r1', 'B', 8)
        self.store.db.close()
        self.store = Store(self.db)
        self.book = Economy(self.store)
        self._import('r1', 'r2')
        self.assertEqual(self.book.prices('r1')[0]['price'], 14)
        self.assertEqual(self.book.recipes()[0]['profession'], '요리')
        self.assertEqual(self.book.raids()[0]['net'], 15)
        self.assertEqual(self.store.count('r1', 'stash'), 2)
        self.assertIsNone(self.store.count('r1', 'bag'))
        self.assertEqual(tuple(self.store.pref('r1')), ('r1', 3, 1, 1))

    def test_invalid_inputs(self):
        for price in (None, True, -2, 1.2, '10', 2**63):
            with self.assertRaises(ValueError):
                self.book.record_price('a', 'A', price)
        for trader in ('', '   ', 'x\n', 'A' * 65):
            with self.assertRaises(ValueError):
                self.book.record_price('a', trader, 1)
        for record in [('가', '오류', 1, 2), ('가', '사망', -1, None), ('가', '사망', 1, 2, 9)]:
            with self.assertRaises(ValueError):
                self.book.record_raid(*record)
        with self.assertRaises(ValueError):
            self.book.save_profession('요리', -1)
        self.assertFalse(self.book.prices('a'))
        self.assertFalse(self.book.raids())
        self.assertFalse(self.book.professions())

    def test_window(self):
        try:
            import tkinter as tk
            from economy_ui import EconomyWindow
        except ImportError:
            self.skipTest('Tk unavailable')
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('No Tk display')
        self.addCleanup(root.destroy)
        root.withdraw()
        ui = EconomyWindow(SimpleNamespace(s=self.store, selected='a', root=root))
        ui.win.withdraw()
        ui.trader.set('상인')
        ui.price.set('100')
        ui._record_price()
        ui.area.set('지도')
        ui.cost.set('10')
        ui._record_raid()
        ui.profession.set('요리')
        ui.level.set('4')
        ui.recipe_list.selection_set('r1')
        ui._record_level(True)
        ui.refresh()
        self.assertIn('100동', ui.best.cget('text'))
        self.assertIn('순익 ?동', ui.total.cget('text'))
        self.assertEqual(ui.recipe_list.set('r1', 'job'), '요리')


if __name__ == '__main__':
    unittest.main()
