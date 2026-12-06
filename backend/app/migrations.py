"""Additive SQLite upgrades. Runtime holds the data-directory lock during startup."""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

VERSION = 2

TELEGRAM_COLUMNS = {
    "platform": "TEXT NOT NULL DEFAULT 'discord' CHECK (platform IN ('discord', 'telegram'))",
    "encrypted_bot_token": "TEXT",
    "telegram_fingerprint": "TEXT",
    "telegram_bot_key": "TEXT",
    "telegram_chat_id": "TEXT",
    "telegram_resolved_chat_id": "TEXT",
    "telegram_bot_username": "TEXT",
    "telegram_bot_name": "TEXT",
    "telegram_chat_name": "TEXT",
    "telegram_chat_type": "TEXT",
    "include_thumbnail": "BOOLEAN NOT NULL DEFAULT 1",
    "silent_notifications": "BOOLEAN NOT NULL DEFAULT 0",
    "verified_at": "DATETIME",
}


def upgrade_existing(path):
    if not path.is_file():
        return
    with closing(sqlite3.connect(path)) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > VERSION:
            raise RuntimeError("This database belongs to a newer ReleaseRelay version.")
        if version == VERSION or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='destinations'"
        ).fetchone():
            return

        # SQLite's backup API captures committed WAL data. Keep each backup private.
        with NamedTemporaryFile(dir=path.parent, prefix=f"{path.name}.before-v{VERSION}-",
                                suffix=".bak", delete=False) as file:
            backup_path = file.name
        try:
            with closing(sqlite3.connect(backup_path)) as backup:
                db.backup(backup)
        except (OSError, sqlite3.Error):
            Path(backup_path).unlink(missing_ok=True)
            raise

        with db:
            db.execute("BEGIN IMMEDIATE")
            if version < 1:
                for table in ("channels", "destinations"):
                    add_columns(db, table, {"archived_at": "DATETIME"})
            add_columns(db, "destinations", TELEGRAM_COLUMNS)
            add_columns(db, "videos", {"demo_platform": "TEXT"})
            add_columns(db, "deliveries", {"external_message_id": "TEXT"})
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_destinations_telegram_fingerprint "
                       "ON destinations (telegram_fingerprint)")
            db.execute("UPDATE deliveries SET external_message_id = discord_message_id "
                       "WHERE external_message_id IS NULL AND discord_message_id IS NOT NULL")
            db.execute(f"PRAGMA user_version = {VERSION}")


def add_columns(db, table, definitions):
    existing = {column[1] for column in db.execute(f"PRAGMA table_info({table})")}
    for name, declaration in definitions.items():
        if name not in existing:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")
