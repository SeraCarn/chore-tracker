# Chore Tracker with Gaming Rewards - Project Summary

## What We Built

A web application that helps track household chores and rewards completed chores with gaming time.

## 🎮 Core Features

### Chore Management
- **Add Chores**: Create chores with a name, description and point value from the Admin panel
- **Complete Chores**: Mark chores as completed with optional notes — points are awarded immediately
- **Completion History**: Recent completions are listed on the dashboard
- **Active flag**: the `Chore.is_active` column exists in the model (no UI to toggle or delete chores yet)

### Gaming Time Rewards
- **Points System**: total points = sum of every completed chore
- **Gaming Sessions**: start a session for a number of minutes that fits within your available points, and end it when done
- **Availability**: points → minutes at `POINTS_PER_MINUTE` (default 10 points per minute)
- **Session History**: recent ended sessions are listed on the Gaming page

> Points are not yet deducted when a session starts, sessions have no countdown/auto-end, and several
> other logic items are still open — see [issue #1](https://github.com/SeraCarn/chore-tracker/issues/1).

### Dashboard & Progress
- **Total Points** and **Available Gaming Time** cards
- **Recent Activity**: last 10 chore completions
- **Active Session**: banner with an End Session button when a gaming session is running

### Admin Panel
- **Manage Chores**: add chores and see the existing list
- **Settings**: points-per-minute and daily-bonus fields exist, but the form is not wired to a save route yet (issue #1) — use the `POINTS_PER_MINUTE` / `DAILY_BONUS_POINTS` environment variables
- **System Information**: informational modal

### Access & Security
- **Login gate**: one shared household password (`APP_PASSWORD`) protects every page except `/healthz`
- **CSRF protection** on all POST forms, **rate limiting** on mutations and login
- **Health endpoint**: `GET /healthz` → `{"status": "ok"}` (used by the Docker health check)

## 🛠️ Technical Details

### Backend
- **Framework**: Flask 3.1 (Python 3.12 in the container)
- **Server**: gunicorn (WSGI entrypoint `wsgi.py`), 2 workers × 2 threads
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
├── backup_db.sh                # backup helper — currently a stub (issue #1)
├── start_app.sh                # local dev launcher (venv + dev secrets, password "dev")
├── simple_start.sh             # local dev launcher (venv only)
├── demo.sh                     # demo walkthrough script
├── chore_tracker/
│   ├── app.py                  # Flask app: models, routes, auth gate, CSRF, limiter
│   ├── config.py               # environment-driven configuration
│   ├── setup.py                # schema + default chores seeding
│   ├── requirements.txt        # Python dependencies
│   └── templates/
│       ├── base.html           # layout, nav, flash messages
│       ├── index.html          # dashboard
│       ├── chores.html         # quest list + completion modal
│       ├── gaming.html         # gaming time management
│       ├── admin.html          # admin panel
│       └── login.html          # password login form
├── tests/
│   └── test_app.py             # test suite (currently failing — issue #1)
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

Production blockers (compose YAML, DB path, debug/secret handling, image venv, healthcheck, WSGI
server, auth/CSRF/rate limiting) are fixed on `deepseekfix`. The remaining logic and engineering
items — points not deducted per session, no session timer enforcement, settings form not saving,
hardcoded 10 pts/min in templates, admin page crash on a null description, broken tests, stubbed
`backup_db.sh` — are tracked in [issue #1](https://github.com/SeraCarn/chore-tracker/issues/1).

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
