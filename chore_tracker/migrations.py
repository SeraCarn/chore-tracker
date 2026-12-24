"""Lightweight, versioned schema migrations.

The app is a single SQLite database with four tables, so rather than pulling in
Alembic this keeps an ordered list of steps and records what has run in a
``schema_migrations`` table.

Rules for changing the schema:

* append a new step to ``MIGRATIONS`` with a fresh name — never rename,
  reorder or remove existing steps (they are what old databases have applied);
* make every step idempotent: check before you alter, so a database that was
  created fresh by ``db.create_all()`` (which already has the column) and an
  older one take the same path.
"""

from sqlalchemy import inspect, text


def _add_column_if_missing(table, column, ddl):
    """Build a step that adds ``column`` to ``table`` unless it is already there."""
    def step(conn):
        inspector = inspect(conn)
        if table not in inspector.get_table_names():
            return
        have = {col['name'] for col in inspector.get_columns(table)}
        if column not in have:
            conn.execute(text(ddl))
    return step


def _points_ledger(conn):
    """Gaming sessions gained an up-front charge and an early-end refund."""
    _add_column_if_missing(
        'gaming_session', 'points_cost',
        'ALTER TABLE gaming_session ADD COLUMN points_cost INTEGER NOT NULL DEFAULT 0')(conn)
    _add_column_if_missing(
        'gaming_session', 'points_refunded',
        'ALTER TABLE gaming_session ADD COLUMN points_refunded INTEGER NOT NULL DEFAULT 0')(conn)


def _completion_points_snapshot(conn):
    """Completions record the points they were worth at the time."""
    _add_column_if_missing(
        'chore_completion', 'points_awarded',
        'ALTER TABLE chore_completion ADD COLUMN points_awarded INTEGER')(conn)


MIGRATIONS = [
    ('0001_points_ledger', _points_ledger),
    ('0002_completion_points_snapshot', _completion_points_snapshot),
]


def apply_migrations(engine, logger=None):
    """Apply every migration that has not been recorded yet. Returns names applied."""
    applied_now = []
    with engine.begin() as conn:
        conn.execute(text(
            'CREATE TABLE IF NOT EXISTS schema_migrations ('
            'name VARCHAR(100) PRIMARY KEY, '
            'applied_at TIMESTAMP NOT NULL)'
        ))
        already = {row[0] for row in conn.execute(text('SELECT name FROM schema_migrations'))}
        for name, step in MIGRATIONS:
            if name in already:
                continue
            step(conn)
            conn.execute(text(
                'INSERT INTO schema_migrations (name, applied_at) '
                "VALUES (:name, CURRENT_TIMESTAMP)"
            ), {'name': name})
            applied_now.append(name)
            if logger is not None:
                logger.info('applied schema migration %s', name)
    return applied_now
