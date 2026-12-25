"""Check the Phase 0 design and the incremental v0.3 personal storage."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from core import ai_commander, canonical_dictionary, item_locations, profession_cosmetics
import economy
import farming_map
import inventory
import migrations
from store import Store


class SchemaTest(unittest.TestCase):
    def test_master_sql_matches_runtime_extensions(self):
        sql = Path(__file__).with_name("Database") / "00_HungerAssistant_Schema_Master.sql"
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(sql.read_text(encoding="utf-8"))
        db.executescript(sql.read_text(encoding="utf-8"))
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        runtime = sqlite3.connect(":memory:")
        self.addCleanup(runtime.close)
        runtime.executescript(
            inventory.SCHEMA
            + economy.SCHEMA
            + farming_map.SCHEMA
            + migrations.SCHEMA
            + profession_cosmetics.PROFESSION_COSMETICS_SCHEMA
            + ai_commander.AI_COMMANDER_SCHEMA
            + item_locations.ITEM_LOCATIONS_SCHEMA
            + canonical_dictionary.CANONICAL_DICTIONARY_SCHEMA
        )
        objects = runtime.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE type IN ('table', 'view') AND (name LIKE 'HA_%')"
        )
        for kind, name, ddl in objects:
            with self.subTest(kind=kind, name=name):
                self.assertEqual(
                    db.execute("SELECT sql FROM sqlite_master WHERE type=? AND name=?", (kind, name)).fetchone(),
                    (ddl,),
                )

    def test_bad_catalog_does_not_corrupt_stock(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "items.json"
            store = Store(":memory:")
            self.addCleanup(store.db.close)
            valid = {"id": "A", "en": "Apple"}
            path.write_text(json.dumps({"items": [valid]}), encoding="utf-8")
            store.import_items(path)
            store.put("A", "stash", 6)
            before = store.get("item_source_sha")
            for rows in [[], [valid, valid], [dict(valid, en="")], [dict(valid, quests="bad")],
                         *[[valid, dict(valid, id=k)] for k in ("", " ", None, True, 1, " A")]]:
                path.write_text(json.dumps({"items": rows}), encoding="utf-8")
                with self.subTest(rows=rows), self.assertRaises(ValueError):
                    store.import_items(path)
                self.assertEqual(store.count("A", "stash"), 6)
                self.assertEqual(store.get("item_source_sha"), before)
                self.assertEqual([r["id"] for r in store.search()], ["A"])


if __name__ == "__main__":
    unittest.main()
