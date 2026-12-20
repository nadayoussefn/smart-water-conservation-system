"""Additive, idempotent schema upgrade.

The project has no migration tool, and `db.create_all()` only creates missing
TABLES: it never adds new COLUMNS to tables that already exist. `upgrade()`
fills that gap:

  * creates missing tables (e.g. pump_commands),
  * adds every column that the models have but the database table lacks.

It never drops or changes anything, so existing data is kept. It is safe to run
more than once. On MySQL it holds a named lock (GET_LOCK) while it works, because
the two gunicorn workers start together and concurrent DDL made one of them fail
to boot (MySQL error 1684). A column added by another process is also detected
and skipped.

Run it with  `flask --app run upgrade-db`; run.py and wsgi.py also call it on start.
The same changes for manual use are in migrations/001_hardware_integration.sql.
"""
import logging
from contextlib import contextmanager

from sqlalchemy import inspect, text
from sqlalchemy.schema import CreateColumn

from .extensions import db

log = logging.getLogger(__name__)

LOCK_NAME = "swcs_schema_upgrade"
LOCK_TIMEOUT_S = 120


def _columns(engine, table_name):
    return {c["name"] for c in inspect(engine).get_columns(table_name)}


@contextmanager
def _schema_lock(engine):
    """Serialize schema changes between processes (MySQL only; SQLite needs none)."""
    if engine.dialect.name != "mysql":
        yield
        return
    with engine.connect() as conn:
        got = conn.execute(text("SELECT GET_LOCK(:n, :t)"), {"n": LOCK_NAME, "t": LOCK_TIMEOUT_S}).scalar()
        if got != 1:
            raise RuntimeError(f"Could not get the schema upgrade lock within {LOCK_TIMEOUT_S} s")
        try:
            yield
        finally:
            conn.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": LOCK_NAME})


def upgrade(engine=None):
    """Bring the database up to the models. Returns a list of 'table.column' added."""
    engine = engine or db.engine
    with _schema_lock(engine):
        return _upgrade(engine)


def _upgrade(engine):
    db.metadata.create_all(engine)

    quote = engine.dialect.identifier_preparer.quote
    added = []
    for table in db.metadata.sorted_tables:
        if not inspect(engine).has_table(table.name):
            continue
        existing = _columns(engine, table.name)
        for column in table.columns:
            if column.name in existing:
                continue
            if not column.nullable and column.server_default is None:
                raise RuntimeError(
                    f"Cannot add NOT NULL column {table.name}.{column.name} without a server_default")
            ddl = CreateColumn(column).compile(dialect=engine.dialect)
            try:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {quote(table.name)} ADD COLUMN {ddl}"))
                added.append(f"{table.name}.{column.name}")
            except Exception:
                if column.name not in _columns(engine, table.name):
                    raise
    if added:
        log.info("Schema upgrade added columns: %s", ", ".join(added))
    return added
