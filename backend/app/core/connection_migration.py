"""Add protocol to existing connections; back up SQLite before schema changes."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from sqlalchemy import inspect, text


def backup_connection_protocol(engine):
    if engine.url.get_backend_name() != 'sqlite' or engine.url.database in (None, '', ':memory:'):
        return
    path = Path(engine.url.database)
    if not path.is_file():
        return
    with closing(sqlite3.connect(path)) as source:
        columns = {row[1] for row in source.execute('PRAGMA table_info(model_connections)')}
        if not columns or 'protocol' in columns:
            return
        backup = path.with_name(path.name + '.before-connection-protocol-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f') + '.bak')
        with closing(sqlite3.connect(backup)) as target:
            source.backup(target)


def migrate_connection_protocol(connection):
    inspector = inspect(connection)
    if inspector.has_table('model_connections') and 'protocol' not in {c['name'] for c in inspector.get_columns('model_connections')}:
        connection.execute(text("ALTER TABLE model_connections ADD COLUMN protocol VARCHAR(20) NOT NULL DEFAULT 'openai'"))
