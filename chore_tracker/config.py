"""Application configuration.

Every setting can be overridden with an environment variable (see .env.example).
In production (FLASK_DEBUG unset/false) SECRET_KEY is mandatory: the app refuses
to start rather than falling back to a public default.
"""

import os


def _env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ('1', 'true', 'yes', 'on')


# Debug mode — exposes the Werkzeug debugger, never enable in production.
DEBUG = _env_bool('FLASK_DEBUG', False)

# Session signing key. Required in production; when DEBUG is on a fixed
# dev-only key is used so `FLASK_DEBUG=true python app.py` still works.
SECRET_KEY = os.environ.get('SECRET_KEY')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = 'dev-only-insecure-secret-key'
    else:
        raise RuntimeError(
            'SECRET_KEY is not set. Export SECRET_KEY before starting the app '
            '(generate one with: python -c "import secrets; '
            'print(secrets.token_hex(32))").'
        )

# Shared password for the login gate. Required in production; left unset only
# when DEBUG is on (local development runs without a login).
APP_PASSWORD = os.environ.get('APP_PASSWORD')
if not APP_PASSWORD and not DEBUG:
    raise RuntimeError(
        'APP_PASSWORD is not set. Export APP_PASSWORD before starting the app '
        '(the password required to log in).'
    )

# Points System
POINTS_PER_MINUTE = int(os.environ.get('POINTS_PER_MINUTE', '10'))  # How many points needed for 1 minute of gaming
DAILY_BONUS_POINTS = int(os.environ.get('DAILY_BONUS_POINTS', '20'))  # Bonus points for daily login

# Mark the session cookie Secure — only enable when the app is served over HTTPS
SESSION_COOKIE_SECURE = _env_bool('SESSION_COOKIE_SECURE', False)

# Default Chores
DEFAULT_CHORES = [
    {"name": "Make Bed", "description": "Make your bed every morning", "points": 5},
    {"name": "Do Dishes", "description": "Wash all dirty dishes", "points": 10},
    {"name": "Vacuum Living Room", "description": "Vacuum the living room floor", "points": 15},
    {"name": "Take Out Trash", "description": "Take out all trash and recycling", "points": 8},
    {"name": "Clean Bathroom", "description": "Clean the bathroom sink, toilet, and shower", "points": 25},
    {"name": "Do Laundry", "description": "Wash, dry, and fold laundry", "points": 20},
    {"name": "Sweep Kitchen", "description": "Sweep and mop the kitchen floor", "points": 12},
    {"name": "Water Plants", "description": "Water all house plants", "points": 5},
    {"name": "Clean Room", "description": "Tidy up your bedroom", "points": 15},
    {"name": "Help with Dinner", "description": "Help prepare or clean up dinner", "points": 10},
]
