"""Create a consistent, verified backup of the local SQLite CRM database."""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.engine import make_url

from database import BACKEND_DIR, DATABASE_URL


def backup_database(source_path: str | Path, destination: str | Path) -> Path:
    source = Path(source_path).expanduser().resolve()
    target = Path(destination).expanduser().resolve()
    if source == target:
        raise ValueError("Backup destination must be a different file from the live database.")
    if not source.is_file():
        raise FileNotFoundError("The configured SQLite database file was not found.")
    if target.exists():
        raise FileExistsError("Refusing to overwrite an existing database backup.")

    target.parent.mkdir(parents=True, exist_ok=True)
    source_connection = sqlite3.connect(str(source), timeout=30)
    target_connection = sqlite3.connect(str(target), timeout=30)
    try:
        source_connection.execute("PRAGMA query_only = ON")
        source_connection.backup(target_connection, pages=256, sleep=0.05)
        result = target_connection.execute("PRAGMA integrity_check").fetchone()
        if result is None or result[0] != "ok":
            target_connection.close()
            target.unlink(missing_ok=True)
            raise RuntimeError("The completed backup did not pass SQLite integrity_check.")
        target_connection.commit()
    except Exception:
        target_connection.close()
        target.unlink(missing_ok=True)
        raise
    finally:
        source_connection.close()
        if target_connection:
            try:
                target_connection.close()
            except sqlite3.Error:
                pass
    return target


def main() -> int:
    url = make_url(DATABASE_URL)
    if not url.drivername.startswith("sqlite") or not url.database or url.database == ":memory:":
        raise SystemExit("This backup command supports file-based SQLite only; use your database provider's backup process for PostgreSQL.")
    source = Path(url.database)
    if not source.is_absolute():
        source = BACKEND_DIR / source
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    destination = BACKEND_DIR / "backups" / f"crm-{stamp}.sqlite3"
    backup = backup_database(source, destination)
    print(f"Verified SQLite backup created: {backup}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    raise SystemExit(main())
