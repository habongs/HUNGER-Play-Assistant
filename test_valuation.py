"""Self-contained regression tests with an in-memory catalog."""

import json
import unittest

from store import Store
from valuation import container_estimates, plan_bag


class ValuationTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        self.add("new", price=10, stack=5, bag=3)

    def add(self, key, *, price=1, stack=5, bag=1, stash=0, category="Generic",
            quests=(), name=None, active=1):
        name = name or key
        with self.s.db:
            self.s.db.execute(
                "INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (key, name, name, name, category, "", price, stack, "", json.dumps(quests), active),
            )
        for place, qty in (("bag", bag), ("stash", stash)):
            if qty is not None:
                self.s.put(key, place, qty)
        self.s.planner.invalidate()

    def test_pack_existing_stack_first(self):
        self.add("spare")
        plan = plan_bag(self.s, "new", 7, 1)
        self.assertEqual((plan.fits, plan.take, plan.gain, plan.swaps), (7, 7, 0, ()))

    def test_compare_marginal_units_only(self):
        self.add("expensive", bag=5, price=2)
        plan = plan_bag(self.s, "new", 8, 1)
        self.assertEqual((plan.fits, plan.take, plan.swaps), (7, 7, ()))

    def test_cheapest_partial_and_full_stacks(self):
        self.add("cheap", bag=12, price=2)
        self.add("partial", bag=1, price=6)
        before = self.s.db.total_changes
        plan = plan_bag(self.s, "new", 18, 0)
        # Three gains of 50 against costs 4, 6 and 10. Last unit would only break even.
        self.assertEqual((plan.fits, plan.take, plan.gain), (2, 17, 130))
        self.assertEqual(
            {x.item_id: (x.quantity, x.slots, x.loss) for x in plan.swaps},
            {"cheap": (7, 2, 14), "partial": (1, 1, 6)},
        )
        self.assertEqual(self.s.db.total_changes, before)

    def test_protected_and_uncertain_items_are_never_swapped(self):
        self.add("locked")
        self.s.save_pref("locked", 0, True, False)
        self.add("target", stash=10)
        self.s.save_pref("target", 3, False, False)
        self.add("quest", quests=["[메인] 수집 ×1"])
        self.s.planner.set_state("[메인] 수집", "in_progress")
        self.s.save_pref("quest", 0, False, False)
        self.add("unknown", quests=["unparsed"])
        self.add("unknown_price", price=None)
        self.add("unknown_stash", stash=None)
        self.add("unknown_bag", bag=None)
        self.add("key", category="Keys")
        self.add("recipe", category="Recipes")
        self.add("old", active=0)
        self.add("duplicate1", name="same")
        self.add("duplicate2", name="same")
        self.add("translation")
        self.s.set("loc_unresolved", '["translation"]')
        self.assertFalse(plan_bag(self.s, "new", 200, 0).swaps)

    def test_missing_incoming_data(self):
        self.add("spare")
        self.add("no_bag", bag=None)
        self.add("no_stash", stash=None, price=100)
        self.add("no_price", price=None)
        self.add("uncertain", quests=["[메인] 확인"], price=100)
        self.s.planner.set_state("[메인] 확인", "in_progress")
        self.assertIsNone(plan_bag(self.s, "no_bag", 10, 0).fits)
        for key in ("no_stash", "no_price", "uncertain"):
            self.assertFalse(plan_bag(self.s, key, 10, 0).swaps)

    def test_input_limits(self):
        for quantity, free in ((0, 1), (1, -1), (1.0, 0), (1, False), (1_000_001, 10)):
            with self.assertRaises(ValueError):
                plan_bag(self.s, "new", quantity, free)
        for mean in (0, True, float("inf"), float("nan"), -1):
            with self.assertRaises(ValueError):
                container_estimates(self.s, "new", mean)
        with self.assertRaises(ValueError):
            container_estimates(self.s, "missing")

    def test_container_value_keeps_each_source_separate(self):
        self.add("unpriced", price=None)
        self.s.db.executemany(
            "INSERT INTO loot_sources VALUES(?, 'area', 'box', ?, ?, 'one')",
            [("new", 0.2, "one"), ("new", 0.6, "two"), ("new", None, "unknown"),
             ("new", 0.0, "zero"), ("unpriced", 1.0, "one")],
        )
        rows = container_estimates(self.s, "new", 2.5)
        self.assertEqual({r["source"]: r["expected"] for r in rows},
                         {"one": 5, "two": 15, "unknown": None, "zero": 0})
        self.assertIsNone(container_estimates(self.s, "unpriced")[0]["expected"])


if __name__ == "__main__":
    unittest.main()
