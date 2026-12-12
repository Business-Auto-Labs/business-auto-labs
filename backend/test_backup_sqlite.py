"""SQLite backup checks operate on temporary database files only."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from backup_sqlite import backup_database


class SQLiteBackupTests(unittest.TestCase):
    def test_backup_is_consistent_and_does_not_change_source(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bal-backup-test-") as directory:
            source = Path(directory) / "live.sqlite3"
            target = Path(directory) / "backups" / "copy.sqlite3"
            db = sqlite3.connect(source)
            try:
                db.execute("CREATE TABLE leads (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
                db.execute("INSERT INTO leads (name) VALUES ('Fixture Lead')")
                db.commit()
            finally:
                db.close()

            created = backup_database(source, target)
            self.assertEqual(created, target.resolve())
            live = sqlite3.connect(source)
            copy = sqlite3.connect(target)
            try:
                self.assertEqual(live.execute("SELECT name FROM leads").fetchall(), [("Fixture Lead",)])
                self.assertEqual(copy.execute("SELECT name FROM leads").fetchall(), [("Fixture Lead",)])
                self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            finally:
                live.close()
                copy.close()

    def test_backup_refuses_overwrite_and_source_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bal-backup-guard-") as directory:
            source = Path(directory) / "live.sqlite3"
            connection = sqlite3.connect(source)
            connection.close()
            with self.assertRaises(ValueError):
                backup_database(source, source)
            target = Path(directory) / "copy.sqlite3"
            connection = sqlite3.connect(target)
            connection.close()
            with self.assertRaises(FileExistsError):
                backup_database(source, target)


if __name__ == "__main__":
    unittest.main()
