from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
import sqlite3
from sqlalchemy import inspect, text

def backup_before_storage_migration(engine):
    if engine.url.get_backend_name() != "sqlite" or not engine.url.database or engine.url.database == ":memory:":
        return
    path = Path(engine.url.database)
    if not path.exists():
        return
    with closing(sqlite3.connect(path)) as source:
        columns = {r[1] for r in source.execute("PRAGMA table_info(documents)")}
        if not columns or "storage_key" in columns:
            return
        backup = path.with_name(path.name + "." + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f") + ".backup")
        with closing(sqlite3.connect(backup)) as target:
            source.backup(target)

def migrate_storage_key(connection):
    columns = {c["name"] for c in inspect(connection).get_columns("documents")}
    if "storage_key" not in columns:
        connection.execute(text("ALTER TABLE documents ADD COLUMN storage_key VARCHAR(100)"))
