# Chore Tracker with Gaming Rewards - Project Summary

## What We Built

A web application that helps track household chores and rewards completed chores with gaming time.

## 🎮 Core Features

### Chore Management
- **Add Chores**: Create chores with a name, description and point value from the Admin panel
- **Complete Chores**: Mark chores as completed with optional notes — points are awarded immediately
- **Completion History**: Recent completions are listed on the dashboard
- **Manage Chores**: edit values, pause (hide from the quest list) or delete a chore and its history

### Gaming Time Rewards
- **Points System**: total points = sum of every completed chore
- **Gaming Sessions**: book minutes against your points (charged up-front, unused minutes refunded on an early end, auto-expiry when the clock runs out), one session at a time
- **Availability**: points → minutes at `POINTS_PER_MINUTE` (default 10 points per minute)
- **Session History**: recent ended sessions are listed on the Gaming page

- **Daily bonus**: claimed with a button on the dashboard, once per calendar day (configurable, 0 disables)

### Dashboard & Progress
- **Total Points** and **Available Gaming Time** cards
- **Recent Activity**: last 10 chore completions
- **Active Session**: banner with an End Session button when a gaming session is running

### Admin Panel
- **Manage Chores**: add chores and see the existing list
- **Settings**: points-per-minute and daily-bonus, saved to the database (env vars set the initial values)
- **System Information**: informational modal

### Access & Security
- **Login gate**: one shared household password (`APP_PASSWORD`) protects every page except `/healthz`
- **CSRF protection** on all POST forms, **rate limiting** on mutations and login
- **Health endpoint**: `GET /healthz` → `{"status": "ok"}` (used by the Docker health check)

## 🛠️ Technical Details

### Backend
- **Framework**: Flask 3.1 (Python 3.12 in the container)
- **Server**: gunicorn (WSGI entrypoint `wsgi.py`), 1 worker × 4 threads, running as uid 1000 in the container
- **Database**: SQLite with SQLAlchemy ORM (Flask-SQLAlchemy); container DB at `/app/data/chore_tracker.db`
- **Templates**: Jinja2
- **Configuration**: environment variables (`SECRET_KEY`, `APP_PASSWORD`, `DATABASE_URL`, `FLASK_DEBUG`, `POINTS_PER_MINUTE`, `DAILY_BONUS_POINTS`, `SESSION_COOKIE_SECURE`) — see `.env.example`
- **Security**: Flask-WTF CSRF, Flask-Limiter rate limits, session login

### Frontend
- **Framework**: Bootstrap 5 for responsive design
- **Icons**: Font Awesome for beautiful icons
- **Styling**: Custom CSS with gradients and animations
- **JavaScript**: Basic interactivity and form handling

### Files

```
chore-tracker/
├── Dockerfile                  # python:3.12-slim, gunicorn CMD, /healthz healthcheck
├── docker-compose.yml          # service, chore_data volume, required env vars
├── .dockerignore               # excludes venv, __pycache__, dev DB, .env
├── .env.example                # documented required/optional env vars
├── wsgi.py                     # WSGI entrypoint (gunicorn wsgi:app)
├── deploy.sh                   # one-command Docker deploy (generates .env, prints password)
├── cleanup.sh                  # stop / remove containers, images, data
├── backup_db.sh                # timestamped SQLite backup (online backup API)
├── start_app.sh                # local dev launcher (venv + dev secrets, password "dev")
├── simple_start.sh             # local dev launcher (venv only)
├── demo.sh                     # demo walkthrough script
├── chore_tracker/
│   ├── app.py                  # Flask app: models, routes, auth gate, CSRF, limiter
│   ├── config.py               # environment-driven configuration
│   ├── migrations.py           # versioned, idempotent schema migrations
│   ├── static/vendor/          # vendored Bootstrap + Font Awesome (no CDN)
│   ├── setup.py                # schema + default chores seeding
│   ├── requirements.txt        # Python dependencies
│   └── templates/
│       ├── base.html           # layout, nav, flash messages
│       ├── error.html          # 404 / 500 page
│       ├── index.html          # dashboard
│       ├── chores.html         # quest list + completion modal
│       ├── gaming.html         # gaming time management
│       ├── admin.html          # admin panel
│       └── login.html          # password login form
├── tests/
│   └── test_app.py             # 39 tests: economy, sessions, chores, settings, auth, migrations, errors, assets
├── README.md                   # main documentation
├── README_DEPLOYMENT.md        # Docker deployment guide
├── DOCKER_DEPLOYMENT.md        # Docker reference
├── QUICK_REFERENCE.md          # cheat sheet
├── PROJECT_SUMMARY.md          # this file
├── plan.md                     # original requirements
└── upgrade_plan.md             # production-readiness plan
```

## 🎯 How to Use

1. **Setup / start**: `./deploy.sh` (Docker) — it generates `SECRET_KEY` + `APP_PASSWORD` into `.env`, starts the stack and prints the login password
2. **Log in**: open `http://localhost:5000` and enter that password
3. **Add Chores**: Admin panel → add your household chores
4. **Complete Chores**: Quests → mark a chore completed to earn points
5. **Gaming Time**: Game Time → start a session using your points

## 🎮 Default Setup

`python setup.py` seeds 10 common chores (a fresh Docker container starts with none — add them in the
Admin panel):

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

**Points System**: 10 points = 1 minute of gaming time (`POINTS_PER_MINUTE`)

## 🚀 Getting Started

```bash
# Docker (recommended)
./deploy.sh
# → prints the login password; open http://localhost:5000

# Local dev (dev server, login password: dev)
./start_app.sh

# Or manually (SECRET_KEY and APP_PASSWORD are required — the app refuses to boot without them)
cd chore_tracker
source venv/bin/activate
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export APP_PASSWORD="choose-a-password"
python3 setup.py
python3 app.py
```

## ⚠️ Current Status

All items from the production-readiness review (#1) — the seven deployment blockers, the logic bugs
and the engineering follow-ups — are fixed on `deepseekfix`:

- deployment: composable YAML, absolute database path, fail-closed secrets, no host venv in the
  image, working health check, gunicorn WSGI server, login gate + CSRF + rate limiting
- points economy: sessions charge up-front, refund unused minutes on early end, auto-expire,
  one at a time, invalid/over-budget bookings refused; awarded points are snapshotted per
  completion
- chores: edit / pause / delete with cascade; inactive chores cannot be completed
- settings form persists; daily bonus awarded once per local day; zero rate cannot divide by zero
- honest UI: measured stats replace fabricated ones; times in the configured timezone
- engineering: database initialisation is explicit (`init_db()`, `flask --app wsgi init-db`) with a
  versioned migration runner (`schema_migrations`), Bootstrap/Font Awesome vendored locally,
  logging configured (`LOG_LEVEL`), friendly 404/500 pages (JSON for `/api/*`), `backup_db.sh`
  repaired, redirect/XSS/validation hardening
- `python -m unittest discover -s tests` — 39 tests green; old-schema databases migrate in place

Anything new is tracked at https://github.com/SeraCarn/chore-tracker/issues.

## 💡 Future Enhancement Ideas

- **Multi-user Support**: Allow family members to have individual accounts
- **Mobile App**: Create a mobile version for on-the-go tracking
- **Achievements**: Add badges and achievements for milestones
- **Reminders**: Set up notifications for chores
- **Charts**: Visual progress tracking with graphs
- **Integration**: Connect with gaming platforms for automatic time tracking

## 🎉 What Makes This Special

This app turns chore completion into a fun, gamified experience! Instead of dreading household tasks, you'll be motivated to complete them to earn gaming time. The system is flexible and can be customized to fit your specific needs and reward structure.

Perfect for families, roommates, or anyone who wants to make chores more engaging while maintaining a healthy balance between responsibilities and leisure time!