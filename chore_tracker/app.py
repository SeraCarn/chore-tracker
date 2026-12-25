import hmac
import logging
import math
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from flask import (Flask, flash, jsonify, redirect, render_template, request,
                   session, url_for)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

# Import config
try:  # imported as a package (gunicorn wsgi:app, tests)
    from .config import (APP_PASSWORD, DAILY_BONUS_POINTS, DEBUG,
                         POINTS_PER_MINUTE, SECRET_KEY, SESSION_COOKIE_SECURE)
    from .migrations import apply_migrations
except ImportError:  # run as a script (python app.py)
    from config import (APP_PASSWORD, DAILY_BONUS_POINTS, DEBUG,
                        POINTS_PER_MINUTE, SECRET_KEY, SESSION_COOKIE_SECURE)
    from migrations import apply_migrations

app = Flask(__name__)


def configure_logging():
    """Log to stderr (captured by gunicorn / docker); level from LOG_LEVEL."""
    level_name = os.environ.get('LOG_LEVEL', 'INFO').upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
    )


configure_logging()


def safe_relative_url(target, fallback):
    """Return ``target`` only if it is a same-site relative path, else ``fallback``.

    Blocks absolute URLs, protocol-relative (``//host``) and the backslash
    variant browsers normalise to it (``/\\host``).
    """
    if not target or not isinstance(target, str):
        return fallback
    if not target.startswith('/') or target.startswith('//'):
        return fallback
    if '\\' in target or any(ch.isspace() for ch in target):
        return fallback
    return target


def utcnow():
    """Naive UTC 'now' — the database stores naive UTC datetimes."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def display_timezone():
    """Timezone for displayed timestamps and day boundaries (TZ env, else local)."""
    name = os.environ.get('TZ')
    if name:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return datetime.now().astimezone().tzinfo


def to_local(value):
    """Convert a naive-UTC datetime to the display timezone (None-safe)."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc).astimezone(display_timezone())


def validate_positive_int(value, default=0):
    """Parse an int from form input; anything invalid or <= 0 becomes ``default``."""
    try:
        parsed = int(value)
        return parsed if parsed > 0 else default
    except (ValueError, TypeError):
        return default


def resolve_database_url():
    """Return the SQLAlchemy URI and make sure its on-disk parent exists.

    Flask-SQLAlchemy 3 resolves *relative* SQLite URIs against
    ``app.instance_path`` (not the CWD), so a relative DATABASE_URL such as
    ``sqlite:///data/chore_tracker.db`` silently points at
    ``<instance_path>/data/...``. We normalise that here and create the parent
    directory, so a container starts against an empty volume instead of dying
    with "unable to open database file" during ``db.create_all()``.
    """
    url = os.environ.get('DATABASE_URL')
    if not url:
        url = 'sqlite:///' + os.path.join(app.instance_path, 'chore_tracker.db')

    if url.startswith('sqlite:///') and not url.endswith(':memory:'):
        path = url[len('sqlite:///'):]
        if not os.path.isabs(path):
            path = os.path.join(app.instance_path, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return 'sqlite:///' + path

    return url


app.config['SECRET_KEY'] = SECRET_KEY
app.config['SQLALCHEMY_DATABASE_URI'] = resolve_database_url()
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['DEBUG'] = DEBUG
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=7)
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = SESSION_COOKIE_SECURE

db = SQLAlchemy(app)

# CSRF protection on every state-changing request (Flask-WTF)
csrf = CSRFProtect(app)

# Rate limiting. In-memory storage: limits are per worker process, which is
# plenty for a household app; point storage_uri at Redis if workers must share.
limiter = Limiter(get_remote_address, app=app, storage_uri='memory://',
                  default_limits=['600 per minute'])


# Models
class Chore(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)
    points_value = db.Column(db.Integer, default=10)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)


class ChoreCompletion(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    chore_id = db.Column(db.Integer, db.ForeignKey('chore.id'), nullable=False)
    completed_at = db.Column(db.DateTime, default=utcnow)
    notes = db.Column(db.Text)
    # Snapshot of the chore's points at completion time, so editing a chore's
    # value later does not rewrite history. NULL on rows created before this
    # column existed — points_summary falls back to the chore's value for those.
    points_awarded = db.Column(db.Integer, nullable=True)

    chore = db.relationship(
        'Chore',
        backref=db.backref('completions', lazy=True, cascade='all, delete-orphan'),
    )


class GamingSession(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    duration_minutes = db.Column(db.Integer, nullable=False)
    started_at = db.Column(db.DateTime, default=utcnow)
    ended_at = db.Column(db.DateTime)
    is_active = db.Column(db.Boolean, default=False)
    # Points are charged up-front for the booked minutes; unused minutes are
    # refunded when the session is ended early.
    points_cost = db.Column(db.Integer, nullable=False, default=0)
    points_refunded = db.Column(db.Integer, nullable=False, default=0)

    @property
    def points_spent(self):
        """Net cost of this session after any refund."""
        return max(0, (self.points_cost or 0) - (self.points_refunded or 0))

    @property
    def used_minutes(self):
        """Minutes actually played so far (rounded up), capped at the booking."""
        end = self.ended_at or utcnow()
        return used_minutes_between(self.started_at, end, self.duration_minutes or 0)

    @property
    def remaining_minutes(self):
        """Minutes still available on an active session."""
        if not self.is_active or not self.started_at:
            return 0
        elapsed = (utcnow() - self.started_at).total_seconds() / 60.0
        return max(0, math.ceil((self.duration_minutes or 0) - elapsed))

    @property
    def ends_at(self):
        """When the booked time runs out."""
        if not self.started_at:
            return None
        return self.started_at + timedelta(minutes=self.duration_minutes or 0)


class UserSettings(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    points_per_minute = db.Column(db.Integer, default=1)  # How many points needed for 1 minute of gaming
    daily_bonus_points = db.Column(db.Integer, default=20)  # Daily login bonus
    created_at = db.Column(db.DateTime, default=utcnow)


class DailyBonus(db.Model):
    """One row per calendar day on which the daily bonus was awarded."""
    id = db.Column(db.Integer, primary_key=True)
    awarded_on = db.Column(db.Date, nullable=False, unique=True)
    points = db.Column(db.Integer, nullable=False, default=0)


def init_db():
    """Create tables, apply schema migrations and seed the settings row.

    Deliberately explicit: importing this module does not touch the database.
    Called from wsgi.py (gunicorn / flask CLI), from ``python app.py`` and from
    the ``flask --app wsgi init-db`` command.
    """
    with app.app_context():
        db.create_all()
        apply_migrations(db.engine, app.logger)
        if not UserSettings.query.first():
            db.session.add(UserSettings(points_per_minute=POINTS_PER_MINUTE,
                                       daily_bonus_points=DAILY_BONUS_POINTS))
            db.session.commit()
    app.logger.info('database ready at %s', app.config['SQLALCHEMY_DATABASE_URI'])


@app.cli.command('init-db')
def init_db_command():
    """Create tables, apply schema migrations and seed default settings."""
    init_db()
    print('Database ready.')


# --------------------------------------------------------------------------
# Points economy
# --------------------------------------------------------------------------

def get_settings():
    """Return the single settings row, creating it if the table is empty."""
    settings = UserSettings.query.first()
    if settings is None:
        settings = UserSettings(points_per_minute=POINTS_PER_MINUTE,
                                daily_bonus_points=DAILY_BONUS_POINTS)
        db.session.add(settings)
        db.session.commit()
    return settings


def points_rate(settings=None):
    """Points-per-minute never comes back as 0, whatever is stored."""
    settings = settings or get_settings()
    try:
        return max(1, int(settings.points_per_minute or 1))
    except (TypeError, ValueError):
        return 1


def points_summary(settings=None):
    """The single source of truth for the points economy.

    earned    = points value of every completed chore + daily bonuses awarded
    spent     = gaming session charges, net of refunds for unused minutes
    available = earned - spent (floored at 0 so legacy data cannot go negative)
    """
    settings = settings or get_settings()
    rate = points_rate(settings)

    chore_points = db.session.query(
        func.coalesce(func.sum(func.coalesce(ChoreCompletion.points_awarded, Chore.points_value)), 0)
    ).select_from(ChoreCompletion) \
     .join(Chore, Chore.id == ChoreCompletion.chore_id) \
     .scalar() or 0
    bonus_points = db.session.query(func.coalesce(func.sum(DailyBonus.points), 0)).scalar() or 0
    spent = db.session.query(
        func.coalesce(func.sum(GamingSession.points_cost - GamingSession.points_refunded), 0)
    ).scalar() or 0

    earned, spent = int(chore_points) + int(bonus_points), int(spent)
    available = max(0, earned - spent)
    return {
        'earned': earned,
        'spent': spent,
        'available_points': available,
        'available_minutes': available // rate,
        'points_per_minute': rate,
    }


def bonus_claimed_today():
    """True when today's daily bonus has already been claimed (local calendar day)."""
    return DailyBonus.query.filter_by(awarded_on=date.today()).first() is not None


def award_daily_bonus():
    """Grant the daily login bonus once per calendar day. Returns points granted.

    Called from the explicit POST /claim_daily_bonus action — never from a GET.
    The date is the server's local date (set TZ to your zone for a sane rollover).
    The unique index on awarded_on makes a duplicate insert harmless if two
    workers race here.
    """
    settings = get_settings()
    try:
        points = max(0, int(settings.daily_bonus_points or 0))
    except (TypeError, ValueError):
        points = 0
    if points <= 0:
        return 0

    today = date.today()
    if DailyBonus.query.filter_by(awarded_on=today).first() is not None:
        return 0

    db.session.add(DailyBonus(awarded_on=today, points=points))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return 0
    return points


def get_total_points():
    """Available (spendable) points — kept as the name older callers import."""
    return points_summary()['available_points']


@app.template_filter('localtime')
def localtime_filter(value, fmt='%Y-%m-%d %H:%M'):
    """Render a naive-UTC database datetime in the display timezone."""
    local = to_local(value)
    return local.strftime(fmt) if local is not None else ''


def completion_stats(now=None):
    """Real numbers for the 'this week' / streak cards (no fabricated values)."""
    now = now or utcnow()
    week_ago = now - timedelta(days=7)

    week_rows = db.session.query(ChoreCompletion.points_awarded, Chore.points_value) \
        .join(Chore, Chore.id == ChoreCompletion.chore_id) \
        .filter(ChoreCompletion.completed_at >= week_ago).all()
    week_points = sum(int(awarded if awarded is not None else (chore_points or 0))
                      for awarded, chore_points in week_rows)

    # Streak: consecutive local calendar days (ending today or yesterday) with
    # at least one completion.
    completed_days = {to_local(row[0]).date()
                      for row in db.session.query(ChoreCompletion.completed_at).all() if row[0]}
    streak = 0
    if completed_days:
        today = to_local(now).date()
        cursor = today if today in completed_days else today - timedelta(days=1)
        while cursor in completed_days:
            streak += 1
            cursor -= timedelta(days=1)

    return {'week_completions': len(week_rows), 'week_points': week_points, 'streak_days': streak}


def gaming_stats(now=None):
    """Totals for the gaming page: minutes actually played, sessions this week."""
    now = now or utcnow()
    week_ago = now - timedelta(days=7)
    total_minutes = sum(session.used_minutes for session in GamingSession.query.all())
    sessions_week = GamingSession.query.filter(GamingSession.ended_at >= week_ago).count()
    return {'total_gaming_minutes': int(total_minutes), 'sessions_this_week': sessions_week}


def top_chores(limit=4):
    """Most-completed chores, for the dashboard leaderboard."""
    return db.session.query(Chore.name, func.count(ChoreCompletion.id).label('done')) \
        .join(ChoreCompletion, ChoreCompletion.chore_id == Chore.id) \
        .group_by(Chore.id) \
        .order_by(func.count(ChoreCompletion.id).desc(), Chore.name) \
        .limit(limit).all()


def database_info():
    """What the admin System Information modal shows — measured, not made up."""
    url = db.engine.url
    backend = url.get_backend_name()
    size_kb = None
    if backend == 'sqlite' and url.database and url.database != ':memory:':
        try:
            size_kb = round(os.path.getsize(url.database) / 1024, 1)
        except OSError:
            size_kb = None
    return {
        'backend': backend,
        'path': url.database,
        'size_kb': size_kb,
        'chores': Chore.query.count(),
        'completions': ChoreCompletion.query.count(),
        'sessions': GamingSession.query.count(),
    }


def used_minutes_between(started_at, ended_at, cap):
    """Whole minutes elapsed between two naive-UTC datetimes, rounded up, capped."""
    if not started_at:
        return cap
    seconds = (ended_at - started_at).total_seconds()
    if seconds <= 0:
        return 0
    return max(0, min(cap, math.ceil(seconds / 60)))


def finalize_gaming_sessions(now=None):
    """Close active sessions whose booked time has fully elapsed.

    This is a *write*: it is called from mutations (starting/ending a session)
    and from the background sweeper — never from a GET handler, so reads stay
    side-effect free (#14).
    """
    now = now or utcnow()
    expired = 0
    for gaming_session in GamingSession.query.filter_by(is_active=True).all():
        if gaming_session.started_at is None:
            gaming_session.started_at = now
            continue
        ends_at = gaming_session.started_at + timedelta(minutes=gaming_session.duration_minutes or 0)
        if now >= ends_at:
            gaming_session.ended_at = ends_at
            gaming_session.is_active = False
            gaming_session.points_refunded = 0  # ran the clock out — nothing to refund
            expired += 1
    if expired:
        db.session.commit()
    return expired


def active_gaming_session(now=None):
    """The session that is still running, or None.

    A session whose booked time has elapsed counts as ended even if the row has
    not been swept yet — so a GET can be correct without having to write.
    """
    now = now or utcnow()
    for gaming_session in GamingSession.query.filter_by(is_active=True).all():
        ends_at = gaming_session.ends_at
        if ends_at is None or now < ends_at:
            return gaming_session
    return None


def start_session_sweeper(interval=30):
    """Background thread that persists expired-session finalisation every ``interval`` s.

    Safe with the single gunicorn worker this deployment runs (#12); the update
    is idempotent, so extra processes would not corrupt anything.
    """
    def sweep_forever():
        while True:
            time.sleep(interval)
            try:
                with app.app_context():
                    closed = finalize_gaming_sessions()
                    if closed:
                        app.logger.info('auto-ended %d expired gaming session(s)', closed)
            except Exception:  # keep sweeping no matter what
                app.logger.exception('gaming session sweeper failed')

    thread = threading.Thread(target=sweep_forever, name='gaming-session-sweeper', daemon=True)
    thread.start()
    return thread


def finish_gaming_session(gaming_session, now=None):
    """End an active session early. Returns (minutes_used, points_refunded)."""
    now = now or utcnow()
    booked = gaming_session.duration_minutes or 0
    rate = gaming_session.points_cost // booked if booked else 0
    used = used_minutes_between(gaming_session.started_at, now, booked)
    refund = max(0, (booked - used) * rate)
    gaming_session.ended_at = now
    gaming_session.is_active = False
    gaming_session.points_refunded = refund
    return used, refund


# Authentication — a single shared password (APP_PASSWORD) gates the whole app.
@app.before_request
def require_login():
    """Require a logged-in session for everything except login/healthz/static."""
    if not APP_PASSWORD:
        # Only reachable in DEBUG; config.py refuses to boot without it otherwise
        return None
    if request.endpoint in ('login', 'healthz', 'static'):
        return None
    if session.get('authenticated') is True:
        return None
    return redirect(url_for('login', next=request.path))


@app.route('/login', methods=['GET', 'POST'])
@limiter.limit('10 per minute')
def login():
    if not APP_PASSWORD:
        return redirect(url_for('index'))
    if request.method == 'POST':
        password = request.form.get('password', '')
        if hmac.compare_digest(password.encode('utf-8'), APP_PASSWORD.encode('utf-8')):
            session.clear()
            session['authenticated'] = True
            session.permanent = True
            next_url = request.args.get('next', '')
            # only allow same-site relative redirects after login
            next_url = safe_relative_url(next_url, url_for('index'))
            return redirect(next_url)
        flash('Incorrect password.', 'error')
        app.logger.warning('failed login attempt from %s', request.remote_addr or 'unknown')
    return render_template('login.html')


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    flash('Signed out.', 'success')
    return redirect(url_for('login'))


# Routes
@app.route('/')
def index():
    settings = get_settings()
    summary = points_summary(settings)
    recent_completions = ChoreCompletion.query.order_by(ChoreCompletion.completed_at.desc()).limit(10).all()
    active_session = active_gaming_session()
    stats = completion_stats()
    return render_template('index.html',
                           total_points=summary['available_points'],
                           earned_points=summary['earned'],
                           spent_points=summary['spent'],
                           available_points=summary['available_points'],
                           available_minutes=summary['available_minutes'],
                           points_per_minute=summary['points_per_minute'],
                           recent_completions=recent_completions,
                           active_session=active_session,
                           week_completions=stats['week_completions'],
                           week_points=stats['week_points'],
                           streak_days=stats['streak_days'],
                           top_chores=top_chores(),
                           daily_bonus_points=settings.daily_bonus_points,
                           bonus_claimed_today=bonus_claimed_today())


@app.route('/chores')
def chores():
    chores = Chore.query.filter_by(is_active=True).all()
    stats = completion_stats()
    return render_template('chores.html', chores=chores,
                           week_completions=stats['week_completions'],
                           week_points=stats['week_points'],
                           streak_days=stats['streak_days'])


@app.route('/complete_chore/<int:chore_id>', methods=['POST'])
@limiter.limit('60 per minute')
def complete_chore(chore_id):
    chore = db.get_or_404(Chore, chore_id)
    if not chore.is_active:
        flash(f'"{chore.name}" is inactive and can no longer be completed.', 'error')
        return redirect(url_for('chores'))

    completion = ChoreCompletion(chore_id=chore_id,
                                 notes=(request.form.get('notes') or '')[:2000],
                                 points_awarded=chore.points_value)
    db.session.add(completion)
    db.session.commit()

    flash(f'Great job! You earned {chore.points_value} points for completing "{chore.name}"', 'success')
    return redirect(url_for('index'))


@app.route('/claim_daily_bonus', methods=['POST'])
@limiter.limit('10 per minute')
def claim_daily_bonus():
    """Claim today's login bonus. One claim per local calendar day."""
    settings = get_settings()
    try:
        configured = int(settings.daily_bonus_points or 0)
    except (TypeError, ValueError):
        configured = 0
    if configured <= 0:
        flash('The daily bonus is disabled.', 'error')
        return redirect(url_for('index'))

    bonus = award_daily_bonus()
    if bonus:
        flash(f'Daily bonus claimed: +{bonus} points!', 'success')
    else:
        flash("Today's daily bonus has already been claimed — come back tomorrow.", 'error')
    return redirect(url_for('index'))


@app.route('/gaming')
def gaming():
    summary = points_summary()
    settings = get_settings()
    stats = gaming_stats()
    active_session = active_gaming_session()
    recent_sessions = GamingSession.query.filter_by(is_active=False) \
        .order_by(GamingSession.ended_at.desc()).limit(10).all()
    return render_template('gaming.html',
                           total_points=summary['available_points'],
                           available_points=summary['available_points'],
                           available_minutes=summary['available_minutes'],
                           points_per_minute=summary['points_per_minute'],
                           daily_bonus_points=settings.daily_bonus_points,
                           total_gaming_minutes=stats['total_gaming_minutes'],
                           sessions_this_week=stats['sessions_this_week'],
                           active_session=active_session,
                           recent_sessions=recent_sessions)


@app.route('/start_gaming', methods=['POST'])
@limiter.limit('30 per minute')
def start_gaming():
    now = utcnow()
    finalize_gaming_sessions(now)
    summary = points_summary()
    rate = summary['points_per_minute']

    minutes_requested = validate_positive_int(request.form.get('minutes'), 0)
    if minutes_requested < 1:
        flash('Pick at least one minute of gaming time.', 'error')
        return redirect(url_for('gaming'))

    active = GamingSession.query.filter_by(is_active=True).first()
    if active is not None:
        flash('A gaming session is already running — end it before starting another.', 'error')
        return redirect(url_for('gaming'))

    if minutes_requested > summary['available_minutes']:
        flash(f'Not enough points: {minutes_requested} minutes costs '
              f'{minutes_requested * rate} points but you have {summary["available_points"]}.', 'error')
        return redirect(url_for('gaming'))

    cost = minutes_requested * rate
    gaming_session = GamingSession(duration_minutes=minutes_requested, points_cost=cost,
                                   is_active=True, started_at=now)
    db.session.add(gaming_session)
    db.session.commit()

    flash(f'Gaming session started: {minutes_requested} minutes for {cost} points.', 'success')
    return redirect(url_for('gaming'))


@app.route('/end_gaming/<int:session_id>', methods=['POST'])
@limiter.limit('30 per minute')
def end_gaming(session_id):
    now = utcnow()
    finalize_gaming_sessions(now)
    gaming_session = db.get_or_404(GamingSession, session_id)
    if not gaming_session.is_active:
        flash('That gaming session has already ended.', 'error')
        return redirect(url_for('gaming'))

    used, refund = finish_gaming_session(gaming_session, now)
    db.session.commit()

    if refund:
        flash(f'Session ended — {used} of {gaming_session.duration_minutes} minutes used, '
              f'{refund} points refunded.', 'success')
    else:
        flash(f'Session ended — {used} minutes used.', 'success')
    return redirect(url_for('gaming'))


@app.route('/admin')
def admin():
    chores = Chore.query.all()
    settings = get_settings()
    return render_template('admin.html', chores=chores, settings=settings, db_info=database_info())


@app.route('/settings', methods=['POST'])
@limiter.limit('30 per minute')
def save_settings():
    """Persist the admin settings form (points-per-minute, daily bonus)."""
    settings = get_settings()

    try:
        rate = int(request.form.get('points_per_minute', ''))
    except (TypeError, ValueError):
        rate = None
    try:
        bonus = int(request.form.get('daily_bonus_points', ''))
    except (TypeError, ValueError):
        bonus = None

    if rate is None or rate < 1:
        flash('Points per minute must be a whole number of 1 or more.', 'error')
        return redirect(url_for('admin'))
    if bonus is None or bonus < 0:
        flash('Daily bonus must be a whole number of 0 or more.', 'error')
        return redirect(url_for('admin'))

    settings.points_per_minute = rate
    settings.daily_bonus_points = bonus
    db.session.commit()
    flash(f'Settings saved — {rate} points per minute, {bonus} daily bonus points.', 'success')
    return redirect(url_for('admin'))


@app.route('/add_chore', methods=['POST'])
@limiter.limit('30 per minute')
def add_chore():
    name = (request.form.get('name') or '').strip()[:100]
    description = request.form.get('description', '')
    points_value = validate_positive_int(request.form.get('points_value'), 0)

    if not name:
        flash('A chore needs a name.', 'error')
    elif points_value < 1:
        flash('Points must be a whole number of 1 or more.', 'error')
    else:
        chore = Chore(name=name, description=description, points_value=points_value)
        db.session.add(chore)
        db.session.commit()
        flash('Chore added successfully!', 'success')

    return redirect(url_for('admin'))


@app.route('/edit_chore/<int:chore_id>', methods=['POST'])
@limiter.limit('30 per minute')
def edit_chore(chore_id):
    chore = db.get_or_404(Chore, chore_id)
    name = (request.form.get('name') or '').strip()[:100]
    description = request.form.get('description', '')
    points_value = validate_positive_int(request.form.get('points_value'), 0)

    if not name:
        flash('A chore needs a name.', 'error')
        return redirect(url_for('admin'))
    if points_value < 1:
        flash('Points must be a whole number of 1 or more.', 'error')
        return redirect(url_for('admin'))

    chore.name = name
    chore.description = description
    chore.points_value = points_value
    db.session.commit()
    flash(f'"{chore.name}" updated.', 'success')
    return redirect(url_for('admin'))


@app.route('/toggle_chore/<int:chore_id>', methods=['POST'])
@limiter.limit('30 per minute')
def toggle_chore(chore_id):
    """Flip a chore between active (offered on the quest list) and paused."""
    chore = db.get_or_404(Chore, chore_id)
    chore.is_active = not chore.is_active
    db.session.commit()
    state = 'activated' if chore.is_active else 'deactivated'
    flash(f'"{chore.name}" {state}.', 'success')
    return redirect(url_for('admin'))


@app.route('/delete_chore/<int:chore_id>', methods=['POST'])
@limiter.limit('30 per minute')
def delete_chore(chore_id):
    """Delete a chore and its completion history (the relationship cascades)."""
    chore = db.get_or_404(Chore, chore_id)
    name = chore.name
    db.session.delete(chore)
    db.session.commit()
    flash(f'"{name}" deleted, along with its completion history.', 'success')
    return redirect(url_for('admin'))


@app.route('/healthz')
def healthz():
    """Liveness probe for the container healthcheck. No DB access, no auth."""
    return jsonify(status='ok')


@app.route('/api/points')
def api_points():
    summary = points_summary()
    return jsonify({
        'total_points': summary['available_points'],  # legacy key used by the dashboard JS
        'available_points': summary['available_points'],
        'available_minutes': summary['available_minutes'],
        'earned_points': summary['earned'],
        'spent_points': summary['spent'],
    })


@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    """Expired/invalid form token — send the user back with a message."""
    flash('That form expired or was invalid. Please try again.', 'error')
    referrer = request.referrer
    # Only bounce back to our own pages — a cross-site Referer is not a target.
    if referrer and urlsplit(referrer).netloc == request.host:
        return redirect(referrer)
    return redirect(url_for('index'))


@app.errorhandler(404)
def handle_not_found(error):
    if request.path.startswith('/api/'):
        return jsonify(error='not found'), 404
    return render_template('error.html', code=404,
                           message="That page doesn't exist."), 404


@app.errorhandler(500)
def handle_server_error(error):
    original = getattr(error, 'original_exception', None)
    app.logger.error('unhandled error on %s: %s', request.path, error, exc_info=original)
    if request.path.startswith('/api/'):
        return jsonify(error='internal server error'), 500
    return render_template('error.html', code=500,
                           message='Something went wrong on our side. The error has been logged.'), 500


if __name__ == '__main__':
    # For Docker, we use environment variables to control the host and port
    host = os.environ.get('FLASK_RUN_HOST', '0.0.0.0')
    port = int(os.environ.get('FLASK_RUN_PORT', 5000))
    debug = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'

    init_db()
    start_session_sweeper()
    app.run(host=host, port=port, debug=debug)