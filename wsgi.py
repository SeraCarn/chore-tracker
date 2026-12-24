"""WSGI entrypoint.

Used by gunicorn (the container's CMD) and any other WSGI server:

    gunicorn --bind 0.0.0.0:5000 --workers 2 --threads 2 --preload wsgi:app

Importing this module prepares the database (tables, migrations, settings row)
— the application module itself never touches the database on import.
"""

from chore_tracker.app import app, init_db

init_db()

__all__ = ['app']
