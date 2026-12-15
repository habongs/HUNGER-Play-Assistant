"""Hover & unified recommendation rules evaluated on a synthetic, in-memory catalog (v0.7.0)."""

import json
import unittest

from loot_hint import COLORS, DEFAULT_PRICE, evaluate
from store import Store


class LootHintTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)

    def add(self, key="item", *, quests=(), category="Generic", price=10, en="Wax",
            name="밀랍", active=1, stash=1, bag=1, accept=()):
        with self.s.db:
            self.s.db.execute(
                "INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (key, en, name, name, category, "", price, 20, "", json.dumps(quests), active),
            )
        for place, value in (("stash", stash), ("bag", bag)):
            if value is not None:
                self.s.put(key, place, value)
        for qkey in accept:
            self.s.planner.set_state(qkey, "in_progress")
        self.s.invalidate_caches()

    def test_quest_shortage_and_fulfilled_have_different_colors(self):
        self.add(
            quests=["[메인] 수집 ×3", "[메인] 수집 ×3", "[메인] 강화 ×2"],
            price=DEFAULT_PRICE,
            accept=["[메인] 수집", "[메인] 강화"],
        )
        hint = evaluate(self.s, "item")
        self.assertEqual(hint.kind, "essential")
        self.assertIn("Q! 필수 획득", hint.title)
        self.assertIn("창고 1개 · 가방 1개", hint.detail)
        self.assertIn("추가 3개 필요", hint.detail)
        self.s.put("item", "bag", 4)
        full = evaluate(self.s, "item")
        self.assertEqual(full.kind, "quest_ready")
        self.assertNotEqual(full.color, hint.color)
        self.assertIn("확보·제출 대기", full.title)

    def test_zero_and_unknown_are_distinct(self):
        self.add(quests=["[메인] 수집 ×3"], stash=0, bag=None, accept=["[메인] 수집"])
        hint = evaluate(self.s, "item")
        self.assertEqual(hint.kind, "quest")
        self.assertIn("Q? 확인 필요", hint.title)
        self.assertIn("창고 0개 · 가방 미등록", hint.detail)
        self.assertNotIn("추가 3개", hint.detail)
        self.s.put("item", "bag", 0)
        self.assertIn("추가 3개 필요", evaluate(self.s, "item").detail)

    def test_incomplete_quest_amounts_never_assert_a_total(self):
        self.add(
            quests=["[메인] 수집 ×3", "[메인] 강화"],
            accept=["[메인] 수집", "[메인] 강화"],
        )
        hint = evaluate(self.s, "item")
        self.assertEqual(hint.kind, "quest")
        self.assertIn("Q? 확인 필요", hint.title)
        self.assertIn("수량 미확인", hint.detail)
        self.assertNotIn("추가", hint.detail)

    def test_unlinked_and_unparsed_quest_items(self):
        self.add(category="Quest")
        self.add("unparsed", quests=["수집"], price=DEFAULT_PRICE)
        for key in ["item", "unparsed"]:
            hint = evaluate(self.s, key)
            self.assertEqual(hint.kind, "quest")
            self.assertIn("연결 확인", hint.detail)

    def test_reference_candidate_completion_and_repeat_opt_in(self):
        # Unaccepted main quest is a reference_candidate, NOT an active Q! quest
        self.add(quests=["[메인] 수집 ×3"], category="Quest")
        self.add("repeat", quests=["[일간] 수집 ×4"])
        self.assertEqual(evaluate(self.s, "item").kind, "neutral")
        self.assertIn("참고 후보", evaluate(self.s, "item").detail)
        self.assertEqual(evaluate(self.s, "repeat").kind, "neutral")
        # Explicitly accepting the main quest activates Q!
        self.s.planner.set_state("[메인] 수집", "in_progress")
        self.assertEqual(evaluate(self.s, "item").kind, "essential")
        self.s.planner.set_state("[메인] 수집", "completed")
        self.assertEqual(evaluate(self.s, "item").kind, "neutral")
        self.assertIn("완료", evaluate(self.s, "item").detail)
        self.s.planner.set_state("[일간] 수집", "in_progress")
        self.assertEqual(evaluate(self.s, "repeat").kind, "essential")

    def test_personal_target_zero_never_erases_active_quest_and_lock_coexists(self):
        self.add(price=DEFAULT_PRICE, quests=["[메인] 수집 ×3"], accept=["[메인] 수집"])
        # Personal target = 0 MUST NOT erase active quest deficit!
        self.s.save_pref("item", 0, False, False)
        hint0 = evaluate(self.s, "item")
        self.assertEqual(hint0.kind, "essential")
        self.assertIn("Q! 필수 획득", hint0.title)
        self.assertIn("추가 1개 필요", hint0.detail)
        # Lock coexists with active quest deficit!
        self.s.save_pref("item", 0, True, False)
        protected = evaluate(self.s, "item")
        self.assertEqual(protected.kind, "essential")
        self.assertIn("Q! 필수 획득 · 보호", protected.title)
        self.assertIn("추가 1개 필요", protected.detail)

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
        self.assertLess(len(hint.title), 36)
        self.assertNotIn("\n", hint.title)
        self.assertEqual(len(hint.detail.splitlines()), 2)
        self.assertEqual(len(set(COLORS.values())), 5)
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
