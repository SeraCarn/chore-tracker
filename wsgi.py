"""WSGI entrypoint.

Used by gunicorn (the container's CMD) and any other WSGI server:

    gunicorn --bind 0.0.0.0:5000 --workers 2 --threads 2 --preload wsgi:app
"""

from chore_tracker.app import app

__all__ = ['app']
