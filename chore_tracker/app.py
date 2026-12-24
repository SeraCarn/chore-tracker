import hmac
import os
from datetime import datetime, timedelta

from flask import (Flask, flash, jsonify, redirect, render_template, request,
                   session, url_for)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect

# Import config
try:  # imported as a package (gunicorn wsgi:app, tests)
    from .config import (APP_PASSWORD, DAILY_BONUS_POINTS, DEBUG,
                         POINTS_PER_MINUTE, SECRET_KEY, SESSION_COOKIE_SECURE)
except ImportError:  # run as a script (python app.py)
    from config import (APP_PASSWORD, DAILY_BONUS_POINTS, DEBUG,
                        POINTS_PER_MINUTE, SECRET_KEY, SESSION_COOKIE_SECURE)

app = Flask(__name__)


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
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ChoreCompletion(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    chore_id = db.Column(db.Integer, db.ForeignKey('chore.id'), nullable=False)
    completed_at = db.Column(db.DateTime, default=datetime.utcnow)
    notes = db.Column(db.Text)
    
    chore = db.relationship('Chore', backref=db.backref('completions', lazy=True))

class GamingSession(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    duration_minutes = db.Column(db.Integer, nullable=False)
    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    ended_at = db.Column(db.DateTime)
    is_active = db.Column(db.Boolean, default=False)

class UserSettings(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    points_per_minute = db.Column(db.Integer, default=1)  # How many points needed for 1 minute of gaming
    daily_bonus_points = db.Column(db.Integer, default=20)  # Daily login bonus
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

# Initialize database once at startup, not per request
with app.app_context():
    db.create_all()
    if not UserSettings.query.first():
        settings = UserSettings(points_per_minute=POINTS_PER_MINUTE, daily_bonus_points=DAILY_BONUS_POINTS)
        db.session.add(settings)
        db.session.commit()

def get_total_points():
    return sum(completion.chore.points_value for completion in ChoreCompletion.query.all())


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
            if not next_url.startswith('/') or next_url.startswith('//'):
                next_url = url_for('index')
            return redirect(next_url)
        flash('Incorrect password.', 'error')
    return render_template('login.html')


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    flash('Signed out.', 'success')
    return redirect(url_for('login'))


# Routes
@app.route('/')
def index():
    settings = UserSettings.query.first()
    total_points = get_total_points()
    available_minutes = total_points // settings.points_per_minute
    
    # Get recent completions
    recent_completions = ChoreCompletion.query.order_by(ChoreCompletion.completed_at.desc()).limit(10).all()
    
    # Get active gaming session
    active_session = GamingSession.query.filter_by(is_active=True).first()
    
    return render_template('index.html', 
                         total_points=total_points,
                         available_minutes=available_minutes,
                         recent_completions=recent_completions,
                         active_session=active_session)

@app.route('/chores')
def chores():
    chores = Chore.query.filter_by(is_active=True).all()
    return render_template('chores.html', chores=chores)

@app.route('/complete_chore/<int:chore_id>', methods=['POST'])
@limiter.limit('60 per minute')
def complete_chore(chore_id):
    chore = Chore.query.get_or_404(chore_id)
    completion = ChoreCompletion(chore_id=chore_id, notes=request.form.get('notes', ''))
    db.session.add(completion)
    db.session.commit()
    
    flash(f'Great job! You earned {chore.points_value} points for completing "{chore.name}"', 'success')
    return redirect(url_for('index'))

@app.route('/gaming')
def gaming():
    settings = UserSettings.query.first()
    total_points = get_total_points()
    available_minutes = total_points // settings.points_per_minute
    
    active_session = GamingSession.query.filter_by(is_active=True).first()
    recent_sessions = GamingSession.query.filter_by(is_active=False).order_by(GamingSession.ended_at.desc()).limit(10).all()
    
    return render_template('gaming.html', 
                         available_minutes=available_minutes,
                         active_session=active_session,
                         recent_sessions=recent_sessions)

@app.route('/start_gaming', methods=['POST'])
@limiter.limit('30 per minute')
def start_gaming():
    minutes_requested = validate_positive_int(request.form.get('minutes', 0), 0)
    
    settings = UserSettings.query.first()
    total_points = get_total_points()
    max_available_minutes = total_points // settings.points_per_minute
    
    if minutes_requested > max_available_minutes:
        flash(f'Not enough points! You need {minutes_requested * settings.points_per_minute} points but only have {total_points}', 'error')
        return redirect(url_for('gaming'))
    
    # Deduct points (we'll track this separately)
    gaming_session = GamingSession(duration_minutes=minutes_requested, is_active=True)
    db.session.add(gaming_session)
    db.session.commit()
    
    flash(f'Gaming session started! You have {minutes_requested} minutes available', 'success')
    return redirect(url_for('gaming'))

@app.route('/end_gaming/<int:session_id>', methods=['POST'])
@limiter.limit('30 per minute')
def end_gaming(session_id):
    gaming_session = GamingSession.query.get_or_404(session_id)
    gaming_session.ended_at = datetime.utcnow()
    gaming_session.is_active = False
    db.session.commit()
    
    flash('Gaming session ended successfully!', 'success')
    return redirect(url_for('gaming'))

@app.route('/admin')
def admin():
    chores = Chore.query.all()
    settings = UserSettings.query.first()
    return render_template('admin.html', chores=chores, settings=settings)

@app.route('/add_chore', methods=['POST'])
@limiter.limit('30 per minute')
def add_chore():
    name = request.form.get('name')
    description = request.form.get('description', '')
    points_value = validate_positive_int(request.form.get('points_value', 10), 10)
    
    if name:
        chore = Chore(name=name, description=description, points_value=points_value)
        db.session.add(chore)
        db.session.commit()
        flash('Chore added successfully!', 'success')
    
    return redirect(url_for('admin'))

@app.route('/healthz')
def healthz():
    """Liveness probe for the container healthcheck. No DB access, no auth."""
    return jsonify(status='ok')


@app.route('/api/points')
def api_points():
    total_points = get_total_points()
    settings = UserSettings.query.first()
    available_minutes = total_points // settings.points_per_minute
    
    return jsonify({
        'total_points': total_points,
        'available_minutes': available_minutes
    })

@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    """Expired/invalid form token — send the user back with a message."""
    flash('That form expired or was invalid. Please try again.', 'error')
    return redirect(request.referrer or url_for('index'))


if __name__ == '__main__':
    # For Docker, we use environment variables to control the host and port
    host = os.environ.get('FLASK_RUN_HOST', '0.0.0.0')
    port = int(os.environ.get('FLASK_RUN_PORT', 5000))
    debug = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'
    
    app.run(host=host, port=port, debug=debug)

# Basic input validation helper
def validate_positive_int(value, default=0):
    try:
        v = int(value)
        return v if v > 0 else default
    except (ValueError, TypeError):
        return default
