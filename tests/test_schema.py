import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class SchemaTests(unittest.TestCase):
    def test_fresh_database_schema_and_migrations(self):
        db = sqlite3.connect(":memory:")
        db.executescript((ROOT / "schema" / "d1.sql").read_text(encoding="utf-8"))
        db.executescript((ROOT / "migrations" / "0002_source_registry_and_media.sql").read_text(encoding="utf-8"))
        db.executescript((ROOT / "migrations" / "0003_messenger_updates.sql").read_text(encoding="utf-8"))
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("sources", tables)
        self.assertIn("raw_items", tables)
        self.assertIn("messenger_updates", tables)
        columns = {row[1] for row in db.execute("PRAGMA table_info(raw_items)")}
        self.assertIn("media_json", columns)
        self.assertIn("original_publisher", columns)


if __name__ == "__main__":
    unittest.main()
