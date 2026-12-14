"""Hover rules are evaluated on a synthetic, in-memory catalog."""

import json
import unittest

from loot_hint import COLORS, DEFAULT_PRICE, evaluate
from store import Store


class LootHintTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)

    def add(self, key="item", *, quests=(), category="Generic", price=10, en="Wax",
            name="밀랍", active=1, stash=1, bag=1):
        with self.s.db:
            self.s.db.execute(
                "INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (key, en, name, name, category, "", price, 20, "", json.dumps(quests), active),
            )
        for place, value in (("stash", stash), ("bag", bag)):
            if value is not None:
                self.s.put(key, place, value)
        self.s.planner.invalidate()

    def test_quest_shortage_and_fulfilled_have_different_colors(self):
        self.add(quests=["[메인] 수집 ×3", "[메인] 수집 ×3", "[메인] 강화 ×2"], price=DEFAULT_PRICE)
        hint = evaluate(self.s, "item")
        self.assertEqual(hint.kind, "essential")
        self.assertIn("필수 획득", hint.title)
        self.assertIn("창고 1 · 가방 1", hint.detail)
        self.assertIn("퀘스트 5개 · 3개 부족", hint.detail)
        self.s.put("item", "bag", 4)
        full = evaluate(self.s, "item")
        self.assertEqual(full.kind, "quest")
        self.assertNotEqual(full.color, hint.color)
        self.assertIn("충족", full.detail)

    def test_zero_and_unknown_are_distinct(self):
        self.add(quests=["[메인] 수집 ×3"], stash=0, bag=None)
        hint = evaluate(self.s, "item")
        self.assertEqual(hint.kind, "quest")
        self.assertIn("저장 수량  창고 0 · 가방 미등록", hint.detail)
        self.assertNotIn("부족", hint.detail)
        self.s.put("item", "bag", 0)
        self.assertIn("3개 부족", evaluate(self.s, "item").detail)

    def test_incomplete_quest_amounts_never_assert_a_total(self):
        self.add(quests=["[메인] 수집 ×3", "[메인] 강화"])
        hint = evaluate(self.s, "item")
        self.assertEqual(hint.kind, "quest")
        self.assertIn("최소 3개", hint.detail)
        self.assertIn("총량 미정", hint.detail)
        self.assertNotIn("부족", hint.detail)

    def test_unlinked_and_unparsed_quest_items(self):
        self.add(category="Quest")
        self.add("unparsed", quests=["수집"], price=DEFAULT_PRICE)
        for key in ["item", "unparsed"]:
            hint = evaluate(self.s, key)
            self.assertEqual(hint.kind, "quest")
            self.assertIn("연결 확인", hint.detail)

    def test_completion_and_repeat_opt_in(self):
        self.add(quests=["[메인] 수집 ×3"], category="Quest")
        self.add("repeat", quests=["[일간] 수집 ×4"])
        self.assertEqual(evaluate(self.s, "repeat").kind, "neutral")
        self.assertIn("미추적", evaluate(self.s, "repeat").detail)
        self.s.planner.set_state("[메인] 수집", "completed")
        self.assertEqual(evaluate(self.s, "item").kind, "neutral")
        self.assertIn("완료", evaluate(self.s, "item").detail)
        self.s.planner.set_state("[일간] 수집", "tracking")
        self.assertEqual(evaluate(self.s, "repeat").kind, "essential")

    def test_personal_target_and_lock_take_priority(self):
        self.add(price=DEFAULT_PRICE, quests=["[메인] 수집 ×3"])
        self.s.save_pref("item", 0, False, False)
        self.assertEqual(evaluate(self.s, "item").kind, "quest")
        self.assertIn("목표 해제", evaluate(self.s, "item").detail)
        self.s.save_pref("item", 7, False, False)
        hint = evaluate(self.s, "item")
        self.assertEqual(hint.kind, "essential")
        self.assertIn("목표 5개 부족", hint.title)
        self.assertIn("퀘스트 3개 · 1개 부족", hint.detail)
        self.s.save_pref("item", 0, True, False)
        protected = evaluate(self.s, "item")
        self.assertEqual(protected.kind, "essential")
        self.assertIn("개인 보호", protected.title)

    def test_no_inferred_shortage_from_kb_or_partial_stock(self):
        self.add(en="Charcoal", name="목탄")
        self.assertEqual(evaluate(self.s, "item").kind, "neutral")
        self.add("partial", stash=None, bag=0)
        self.s.save_pref("partial", 10, False, False)
        hint = evaluate(self.s, "partial")
        self.assertEqual(hint.kind, "neutral")
        self.assertIn("창고 미등록", hint.detail)
        self.assertIn("개인 목표 10개", hint.detail)

    def test_unit_price_threshold_and_unknown_price(self):
        self.add(price=DEFAULT_PRICE)
        self.add("missing", price=None)
        self.assertEqual(evaluate(self.s, "item").kind, "valuable")
        self.assertEqual(evaluate(self.s, "item", DEFAULT_PRICE + 1).kind, "neutral")
        hint = evaluate(self.s, "missing", 1)
        self.assertEqual(hint.kind, "neutral")
        self.assertIn("기준가 미확인", hint.detail)

    def test_read_only_by_active_id_and_bounded_text(self):
        self.add(name="같은 이름")
        self.add("other", name="같은 이름", price=DEFAULT_PRICE)
        self.add("long", name="첫 줄\n" + "글" * 250)
        self.s.db.execute("PRAGMA query_only=ON")
        self.assertEqual(evaluate(self.s, "item").kind, "neutral")
        self.assertEqual(evaluate(self.s, "other").kind, "valuable")
        hint = evaluate(self.s, "long")
        self.assertLess(len(hint.title), 30)
        self.assertNotIn("\n", hint.title)
        self.assertEqual(len(hint.detail.splitlines()), 2)
        self.assertEqual(len(set(COLORS.values())), 4)
        for color in COLORS.values():
            self.assertRegex(color, r"^#[0-9A-Fa-f]{6}$")

    def test_inactive_unknown_and_invalid_threshold(self):
        self.add()
        self.add("inactive", active=0)
        for key in ("inactive", "missing"):
            with self.assertRaises(ValueError):
                evaluate(self.s, key)
        for price in (0, -1, True, 1.1, None):
            with self.assertRaises(ValueError):
                evaluate(self.s, "item", price)


if __name__ == "__main__":
    unittest.main()
