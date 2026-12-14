"""Synthetic fixtures only. No Windows OCR language pack or user data required."""
import unittest

from recognition import parse_lines
from store import Store


class RecognitionTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        with self.store.db:
            self.store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko) VALUES(?,?,?,'')",
                [
                    ("ID_Fruit", "달콤한 사과", "Sweet Apple"),
                    ("ID_Leaf", "잎", "Leaf"),
                    ("ID_Old", "잎", "Leaf"),
                    ("ID_Seed", "씨앗", "Seed"),
                    ("ID_Seed2", "씨앗 2", "Seed 2"),
                    ("ID_Rose", "왕의 장미", "King's Rose"),
                    ("ID_Box", "상자", "Box"),
                    ("ID_Mint", "박하", "Mint"),
                ],
            )
            self.store.alias("ID_Fruit", "달달한 사과")
            self.store.alias("ID_Rose", "King's Rose")
            self.store.set("loc_unresolved", '["Mint"]')

    def read(self, line):
        result, = parse_lines(self.store, [line])
        self.assertEqual(result.text, line)
        return result

    def test_supported_markers(self):
        for line, qty in (
            ("  달 콤 한 사 과 Ｘ３ ", 3),
            ("달콤한 사과x12", 12),
            ("달콤한 사과 ( Sweet Apple )× 1,000", 1000),
            ("[Sweet Apple] qty: 2", 2),
            ("달콤한 사과 수 량 ： 2 개", 2),
            ("달콤한 사과2개", 2),
            ("달콤한 사과 X 12개", 12),
            ("Sweet Applex2", 2),
            ("Sweet Apple x0", 0),
            ("ID_Fruit × 1,000,000", 1_000_000),
            ("3 × Sweet Apple", 3),
            ("x3 Sweet Apple", 3),
        ):
            with self.subTest(line=line):
                reading = self.read(line)
                self.assertTrue(reading.exact)
                self.assertEqual(reading.candidates, ("ID_Fruit",))
                self.assertEqual(reading.qty, qty)
        self.assertEqual(self.read("King ’ s Rose × 3").candidates, ("ID_Rose",))

    def test_ambiguous_names_and_translation_history(self):
        leaf = self.read("잎 x4")
        self.assertFalse(leaf.exact)
        self.assertEqual(leaf.candidates, ("ID_Leaf", "ID_Old"))
        for text, item_id in (("달달한 사과", "ID_Fruit"), ("박하", "ID_Mint")):
            reading = self.read(text + " x3")
            self.assertFalse(reading.exact)
            self.assertEqual(reading.candidates, (item_id,))
        self.assertTrue(self.read("ID_Mint x3").exact)
        with self.store.db:
            self.store.db.execute("UPDATE items SET active=0 WHERE id='ID_Old'")
            self.store.db.execute("UPDATE items SET ko='새 사과' WHERE id='ID_Fruit'")
            self.store.alias("ID_Fruit", "달콤한 사과")
            self.store.set("loc_unresolved", "[]")
        self.assertTrue(self.read("잎 x4").exact)
        self.assertFalse(self.read("ID_Old x3").candidates)
        self.assertFalse(self.read("달콤한 사과 ×3").exact)
        self.assertTrue(self.read("새 사과 ×3").exact)
        self.assertTrue(self.read("박하 ×3").exact)

    def test_no_implicit_count_or_price(self):
        before = self.store.db.total_changes
        rows = parse_lines(self.store, [" ", "Sweet Apple", "12", "가격: 15동", "", "Seed 2"])
        self.assertEqual(len(rows), 4)
        self.assertTrue(rows[0].exact)
        self.assertTrue(all(r.qty is None for r in rows))
        self.assertEqual(rows[-1].candidates, ("ID_Seed2",))
        self.assertEqual(self.read("Seed 2 ×3").candidates, ("ID_Seed2",))
        self.assertFalse(self.read("Sweet Apple 100동").exact)
        self.assertFalse(self.read("This is a Sweet Apple x2").exact)
        bare = self.read("Box 15")
        self.assertEqual(bare.qty, 15)
        self.assertFalse(bare.exact)
        self.assertEqual(self.store.db.total_changes, before)

    def test_invalid_counts_never_fall_back_to_one(self):
        for count in ("x", "×1O", "x3/5", "×1 2", "x1,2", "x1.2", "x-3", "x+3",
                      "×1000001", "x99999999999", "x3개 15동", ")(12", "-3개", "1.5개"):
            with self.subTest(count=count):
                reading = self.read("Sweet Apple " + count)
                self.assertIsNone(reading.qty)
                self.assertFalse(reading.exact)

    def test_suggestions_never_automatic(self):
        for name in ("Sweet Aple", "Sweeet Apple", "Sweet App1e", "Sweet Appl e", "Swete Apple"):
            with self.subTest(name=name):
                reading = self.read(name + " ×3")
                self.assertIn("ID_Fruit", reading.candidates)
                self.assertEqual(reading.exact, name == "Sweet Appl e")
        self.assertFalse(self.read("Unrelated text").candidates)


if __name__ == "__main__":
    unittest.main()
