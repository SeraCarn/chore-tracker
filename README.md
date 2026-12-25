# Chore Tracker with Gaming Rewards

A fun web application that helps you track household chores and rewards you with gaming time.

## Features

🎮 **Gaming Time Rewards** — Complete chores to earn points, then spend those points on gaming time

🧹 **Chore Tracking** — Add and complete household chores from a simple quest list

📊 **Progress Dashboard** — Total points, available gaming time, recent completions

⚙️ **Admin Panel** — Add, edit, pause and delete chores; save points-per-minute and daily bonus

🔐 **Login gate** — A shared household password protects the app; forms are CSRF-protected and rate-limited

## Quick Start (Docker — recommended)

```bash
cd chore-tracker
./deploy.sh
```

`deploy.sh` builds the image, generates `SECRET_KEY` and `APP_PASSWORD` into a `.env` file (mode 600), starts the stack and waits for the health check. It prints the generated login password:

```
⚠ Web login password: xxxxxxxxxxxxxxxx
📍 Open your browser to: http://localhost:5000
```

Open `http://localhost:5000` and log in with that password (also stored in `.env` as `APP_PASSWORD` — change it there and restart to rotate).

### Manual Docker start

```bash
cp .env.example .env          # then set SECRET_KEY and APP_PASSWORD
mkdir -p chore_data logs
docker compose up -d --build
docker compose ps             # should show (healthy)
docker compose logs -f
```

The container runs `gunicorn` (1 worker × 4 threads) on port 5000 as an unprivileged user (uid 1000 by default, matching the deploy user so files in `chore_data/` stay yours), exposes `/healthz` for the Docker health check, and keeps its SQLite database at `/app/data/chore_tracker.db` → the `chore_data/` folder on the host.

Stop with `docker compose down`; `./cleanup.sh` stops it and optionally removes images and data.

## Quick Start (local, no Docker)

```bash
cd chore_tracker
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export APP_PASSWORD="choose-a-password"

python setup.py               # optional: seeds the default chores
python app.py                 # Flask dev server → http://localhost:5000
```

`./start_app.sh` does the venv + environment setup for you and starts the dev server on port 5000 (it uses `APP_PASSWORD=dev` if none is exported).

For anything beyond local hacking, use the Docker path or run the WSGI entrypoint directly:

```bash
gunicorn --bind 0.0.0.0:5000 --workers 1 --threads 4 --preload wsgi:app
```

## Configuration

All settings are environment variables (see `.env.example`):

| Variable | Default | Notes |
|---|---|---|
| `SECRET_KEY` | — | **Required** outside debug mode. Signs session cookies. Generate with `python3 -c "import secrets; print(secrets.token_hex(32))"`. |
| `APP_PASSWORD` | — | **Required** outside debug mode. The shared login password. |
| `FLASK_DEBUG` | `False` | Enables the Werkzeug debugger — never `true` in production. When `true`, `SECRET_KEY` and `APP_PASSWORD` become optional. |
| `DATABASE_URL` | `sqlite:///<instance>/chore_tracker.db` | Docker: `sqlite:////app/data/chore_tracker.db`. Relative SQLite paths are resolved against the instance directory. |
| `POINTS_PER_MINUTE` | `10` | Points needed for 1 minute of gaming. |
| `DAILY_BONUS_POINTS` | `20` | Points claimable once per local calendar day from the dashboard (`0` disables it, and the card disappears). |
| `SESSION_COOKIE_SECURE` | `False` | Set `true` only when serving over HTTPS. |
| `FLASK_RUN_HOST` / `FLASK_RUN_PORT` | `0.0.0.0` / `5000` | Used by `python app.py`. |
| `TZ` | system local / `UTC` in Docker | Timezone for displayed times and the daily-bonus rollover (e.g. `Australia/Sydney`). |
| `LOG_LEVEL` | `INFO` | Application log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`); logs go to stderr / `docker compose logs`. |

The app refuses to start when `SECRET_KEY` or `APP_PASSWORD` is missing outside debug mode — that is deliberate.

## How It Works

1. **Complete Chores** — Go to Quests and mark a chore as completed
2. **Earn Points** — Each chore has a point value that you earn when completed
3. **Get Gaming Time** — Start a gaming session using your available minutes
4. **Track Progress** — See your points and recent activity on the dashboard

## Default Chores

Seeded by `python setup.py` (local runs only — a fresh container starts with no chores, add them in the Admin panel):

- Make Bed (5 points)
- Do Dishes (10 points)
- Vacuum Living Room (15 points)
- Take Out Trash (8 points)
- Clean Bathroom (25 points)
- Do Laundry (20 points)
- Sweep Kitchen (12 points)
- Water Plants (5 points)
- Clean Room (15 points)
- Help with Dinner (10 points)

## Tech Stack

- **Backend**: Flask 3.1, gunicorn (WSGI)
- **Database**: SQLite with SQLAlchemy ORM (Flask-SQLAlchemy)
- **Security**: Flask-WTF CSRF protection, Flask-Limiter rate limiting, session login
- **Frontend**: HTML, Bootstrap 5, Font Awesome

## Project Layout

```
chore-tracker/
├── Dockerfile              # python:3.12-slim image, gunicorn CMD, /healthz check
├── docker-compose.yml      # service, volume, required env (SECRET_KEY, APP_PASSWORD)
├── wsgi.py                 # WSGI entrypoint (gunicorn wsgi:app)
├── deploy.sh               # one-command Docker deployment (generates .env)
├── cleanup.sh              # stop and optionally remove data/images
├── backup_db.sh            # database backup utility
├── start_app.sh            # local dev launcher (venv + dev secrets)
├── .env.example            # documented environment variables
├── chore_tracker/
│   ├── app.py              # Flask application: routes, auth gate, CSRF, limiter
│   ├── config.py           # environment-driven configuration
│   ├── setup.py            # schema + default chores seeding
│   ├── requirements.txt
│   └── templates/          # base, index, chores, gaming, admin, login
└── tests/                  # test suite (see Known issues)
```

Data locations, when running the app: container → `chore_data/chore_tracker.db` (volume), local → `chore_tracker/instance/chore_tracker.db` (override with `DATABASE_URL`).

## Tests

```bash
python -m unittest discover -s tests -v
```

The suite (39 tests) uses a throwaway SQLite database in a temp directory (the real database is
never touched) and covers the points economy, gaming session rules, chore lifecycle, settings/daily
bonus, the login/CSRF gate, schema migrations, error pages and the static assets.

## Operations

- **Schema migrations**: `chore_tracker/migrations.py` holds an ordered list of idempotent steps and
  records applied ones in `schema_migrations`. They run automatically on start (via `wsgi.py`) or on
  demand: `docker compose exec chore-tracker flask --app wsgi init-db` / `flask --app wsgi init-db`.
- **Backups**: `./backup_db.sh` writes a timestamped copy of the database to `backups/` (SQLite
  online backup API, keeps the newest 20).
- **Background sweeper**: a daemon thread closes expired gaming sessions every 30 s (reads never write).
- **Logs**: one line per event on stderr — `docker compose logs -f`; a failed login logs a warning
  with the client address, unhandled errors log a traceback.
- **Assets**: Bootstrap 5.1.3 and Font Awesome 6.0.0 are vendored under
  `chore_tracker/static/vendor/` — no CDN, works on a LAN without internet.

## Known Issues

All items from the review are resolved on `deepseekfix`. New issues and follow-ups are tracked at
https://github.com/SeraCarn/chore-tracker/issues.

## Troubleshooting

**`RuntimeError: SECRET_KEY is not set` / `APP_PASSWORD is not set`** — export both (see Configuration) or run `./deploy.sh`, which generates them into `.env`.

**Port 5000 already in use** — Docker: change the mapping in `docker-compose.yml` to `"8080:5000"` and restart. Local: `FLASK_RUN_PORT=5001 python app.py`.

**Container keeps restarting** — check `docker compose logs`; the app exits at start-up if `SECRET_KEY`/`APP_PASSWORD` are missing or the database path is not writable.

**Something broke — where are the logs?** `docker compose logs -f` (raise `LOG_LEVEL=DEBUG` in `.env` for more detail); unhandled errors appear there with a traceback and the user sees a friendly error page.

**Container shows `unhealthy`** — probe it by hand: `curl http://localhost:5000/healthz` should return `{"status":"ok"}`. If it does, give the first health check a moment after `up` (start period is 20s).

**Login page keeps coming back after logging in** — you are probably serving over plain HTTP with `SESSION_COOKIE_SECURE=true`; set it back to `False` (it is only for HTTPS deployments).

**Database problems (local)** — delete `chore_tracker/instance/chore_tracker.db` and run `python setup.py` again to reseed.

## License

This project is open source and available under the MIT License.