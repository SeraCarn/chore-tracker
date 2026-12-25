"""WSGI entrypoint.

Used by gunicorn (the container's CMD) and any other WSGI server:

    gunicorn --bind 0.0.0.0:5000 --workers 1 --threads 4 --preload wsgi:app

Importing this module prepares the database (tables, migrations, settings row)
and starts the background sweeper that finalises expired gaming sessions.
The application module itself never touches the database on import.
"""

from chore_tracker.app import app, init_db, start_session_sweeper

init_db()
start_session_sweeper()

__all__ = ['app']
