"""Test suite for the chore tracker.

Run from the repository root:

    python -m unittest discover -s tests -v

Configuration (SECRET_KEY, APP_PASSWORD, DATABASE_URL) is read at import time,
so the environment is pointed at a throwaway SQLite file before importing the
app — the real database is never touched.
"""

import os
import re
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timedelta

_TEST_DIR = tempfile.mkdtemp(prefix="chore-tracker-tests-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_TEST_DIR, "test.db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")
os.environ.setdefault("APP_PASSWORD", "test-password")

from sqlalchemy import create_engine, inspect, text  # noqa: E402

from chore_tracker import app as app_module  # noqa: E402
from chore_tracker.app import (  # noqa: E402
    Chore, ChoreCompletion, DailyBonus, GamingSession, UserSettings,
    app, db, init_db, points_summary,
)
from chore_tracker.migrations import apply_migrations  # noqa: E402

app.config["WTF_CSRF_ENABLED"] = False
app.config["TESTING"] = True


class Base(unittest.TestCase):
    """Fresh schema + a fixed clock + an authenticated test client."""

    def setUp(self):
        self._real_utcnow = app_module.utcnow
        self.now = datetime(2026, 1, 10, 2, 0, 0)
        app_module.utcnow = lambda: self.now

        with app.app_context():
            db.drop_all()
            db.create_all()
            db.session.add(UserSettings(points_per_minute=10, daily_bonus_points=0))
            db.session.commit()

        self.client = app.test_client()
        with self.client.session_transaction() as sess:
            sess["authenticated"] = True

    def tearDown(self):
        app_module.utcnow = self._real_utcnow
        with app.app_context():
            db.session.remove()
            db.drop_all()

    # helpers -----------------------------------------------------------

    def advance(self, **kwargs):
        self.now = self.now + timedelta(**kwargs)

    def add_chore(self, name="Chore", points=10, description="desc"):
        with app.app_context():
            chore = Chore(name=name, description=description, points_value=points)
            db.session.add(chore)
            db.session.commit()
            return chore.id

    def complete(self, chore_id):
        return self.client.post("/complete_chore/%d" % chore_id, data={"notes": ""})

    def start(self, minutes):
        return self.client.post("/start_gaming", data={"minutes": str(minutes)})

    def end(self, session_id):
        return self.client.post("/end_gaming/%d" % session_id)

    def points(self):
        return self.client.get("/api/points").get_json()

    def settings(self, **changes):
        with app.app_context():
            row = UserSettings.query.first()
            for key, value in changes.items():
                setattr(row, key, value)
            db.session.commit()


class PointsEconomyTests(Base):

    def test_completing_a_chore_awards_points(self):
        chore_id = self.add_chore(points=25)
        self.complete(chore_id)
        summary = self.points()
        self.assertEqual(summary["available_points"], 25)
        self.assertEqual(summary["available_minutes"], 2)  # 25 // 10

    def test_starting_a_session_deducts_the_cost(self):
        chore_id = self.add_chore(points=100)
        self.complete(chore_id)
        self.start(5)

        summary = self.points()
        self.assertEqual(summary["available_points"], 50)
        self.assertEqual(summary["available_minutes"], 5)
        with app.app_context():
            session = GamingSession.query.filter_by(is_active=True).one()
            self.assertEqual(session.points_cost, 50)
            self.assertEqual(session.duration_minutes, 5)

    def test_second_concurrent_session_is_refused(self):
        chore_id = self.add_chore(points=100)
        self.complete(chore_id)
        self.start(5)
        self.start(5)

        with app.app_context():
            self.assertEqual(GamingSession.query.filter_by(is_active=True).count(), 1)
        self.assertEqual(self.points()["available_points"], 50)

    def test_bad_durations_are_rejected(self):
        chore_id = self.add_chore(points=100)
        self.complete(chore_id)
        for bad in ("0", "-5", "abc", ""):
            self.start(bad)
        with app.app_context():
            self.assertEqual(GamingSession.query.count(), 0)

    def test_over_budget_session_is_refused(self):
        chore_id = self.add_chore(points=50)  # 5 minutes affordable
        self.complete(chore_id)
        self.start(30)
        with app.app_context():
            self.assertEqual(GamingSession.query.filter_by(is_active=True).count(), 0)
        self.assertEqual(self.points()["available_points"], 50)

    def test_ending_early_refunds_unused_minutes(self):
        chore_id = self.add_chore(points=100)
        self.complete(chore_id)
        self.start(5)                      # 50 points charged
        self.advance(minutes=2)

        with app.app_context():
            session_id = GamingSession.query.filter_by(is_active=True).one().id
        self.end(session_id)

        self.assertEqual(self.points()["available_points"], 80)  # 3 minutes refunded
        with app.app_context():
            session = db.session.get(GamingSession, session_id)
            self.assertEqual(session.used_minutes, 2)
            self.assertEqual(session.points_refunded, 30)
            self.assertFalse(session.is_active)

        self.end(session_id)  # second end is a no-op
        self.assertEqual(self.points()["available_points"], 80)

    def test_expired_session_reads_as_ended_without_a_write(self):
        # #14: a GET must not need to write to be correct
        chore_id = self.add_chore(points=100)
        self.complete(chore_id)
        self.start(5)
        self.advance(minutes=7)

        self.assertEqual(self.points()["available_points"], 50)  # no refund on expiry
        page = self.client.get("/gaming").get_data(as_text=True)
        self.assertNotIn("minutes left", page)
        self.assertNotIn("End Gaming Session", page)
        self.assertIn("No active gaming session", self.client.get("/").get_data(as_text=True))
        with app.app_context():
            # the row has not been swept yet — the GET did not write
            self.assertTrue(GamingSession.query.one().is_active)

    def test_sweeper_finalises_expired_sessions(self):
        chore_id = self.add_chore(points=100)
        self.complete(chore_id)
        self.start(5)
        with app.app_context():
            started_at = GamingSession.query.filter_by(is_active=True).one().started_at

        self.advance(minutes=7)
        with app.app_context():
            from chore_tracker.app import finalize_gaming_sessions
            self.assertEqual(finalize_gaming_sessions(), 1)

            session = GamingSession.query.one()
            self.assertFalse(session.is_active)
            self.assertEqual(session.ended_at, started_at + timedelta(minutes=5))
            self.assertEqual(session.points_refunded, 0)
            self.assertEqual(session.remaining_minutes, 0)

        self.assertEqual(self.points()["available_points"], 50)

    def test_starting_a_session_after_expiry_is_allowed(self):
        chore_id = self.add_chore(points=100)
        self.complete(chore_id)
        self.start(5)                # 50 points charged, 50 left
        self.advance(minutes=7)      # session expired, not yet swept
        self.start(1)                # start_gaming finalises the expired one first
        with app.app_context():
            active = GamingSession.query.filter_by(is_active=True).all()
            self.assertEqual(len(active), 1)
            self.assertEqual(active[0].duration_minutes, 1)

    def test_zero_rate_does_not_crash_any_page(self):
        self.settings(points_per_minute=0)
        for path in ("/", "/chores", "/gaming", "/admin", "/api/points"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_summary_totals(self):
        chore_id = self.add_chore(points=100)
        self.complete(chore_id)
        self.start(5)                                     # 50 spent
        self.advance(minutes=2)
        with app.app_context():
            session_id = GamingSession.query.filter_by(is_active=True).one().id
        self.end(session_id)                              # 30 refunded -> 20 net spent

        with app.app_context():
            summary = points_summary()
        self.assertEqual((summary["earned"], summary["spent"]), (100, 20))
        self.assertEqual(summary["available_points"], 80)


class ChoreLifecycleTests(Base):

    def test_inactive_chore_cannot_be_completed(self):
        chore_id = self.add_chore(points=10)
        self.client.post("/toggle_chore/%d" % chore_id)

        self.complete(chore_id)
        with app.app_context():
            self.assertEqual(ChoreCompletion.query.count(), 0)
            self.assertFalse(db.session.get(Chore, chore_id).is_active)

    def test_toggle_flips_active_and_reactivates(self):
        chore_id = self.add_chore(points=10)
        self.client.post("/toggle_chore/%d" % chore_id)
        with app.app_context():
            self.assertFalse(db.session.get(Chore, chore_id).is_active)
        self.client.post("/toggle_chore/%d" % chore_id)
        with app.app_context():
            self.assertTrue(db.session.get(Chore, chore_id).is_active)

    def test_edit_rejects_invalid_values(self):
        chore_id = self.add_chore(name="Original", points=20)
        for payload in ({"name": "", "points_value": "5"},
                        {"name": "X", "points_value": "0"},
                        {"name": "X", "points_value": "-3"},
                        {"name": "X", "points_value": "abc"}):
            self.client.post("/edit_chore/%d" % chore_id, data=payload)
        with app.app_context():
            chore = db.session.get(Chore, chore_id)
            self.assertEqual((chore.name, chore.points_value), ("Original", 20))

    def test_editing_points_does_not_rewrite_history(self):
        chore_id = self.add_chore(points=20)
        self.complete(chore_id)
        self.client.post("/edit_chore/%d" % chore_id,
                         data={"name": "Bigger", "description": "", "points_value": "200"})
        self.assertEqual(self.points()["available_points"], 20)

        self.complete(chore_id)  # new completion uses the new value
        self.assertEqual(self.points()["available_points"], 220)

    def test_deleting_a_chore_removes_its_completions(self):
        chore_id = self.add_chore(points=30)
        self.complete(chore_id)
        self.client.post("/delete_chore/%d" % chore_id)

        with app.app_context():
            self.assertIsNone(db.session.get(Chore, chore_id))
            self.assertEqual(ChoreCompletion.query.count(), 0)
            self.assertEqual(points_summary()["available_points"], 0)

    def test_available_points_never_go_negative(self):
        chore_id = self.add_chore(points=100)
        self.complete(chore_id)
        self.start(5)                            # 50 points already spent
        self.client.post("/delete_chore/%d" % chore_id)  # wipes the earned history
        self.assertEqual(self.points()["available_points"], 0)

    def test_admin_page_renders_a_null_description(self):
        self.add_chore(name="No description", description=None)
        response = self.client.get("/admin")
        self.assertEqual(response.status_code, 200)


class SettingsTests(Base):

    def test_saving_settings_persists(self):
        response = self.client.post("/settings",
                                    data={"points_per_minute": "5", "daily_bonus_points": "15"})
        self.assertEqual(response.status_code, 302)
        with app.app_context():
            row = UserSettings.query.first()
            self.assertEqual((row.points_per_minute, row.daily_bonus_points), (5, 15))

    def test_invalid_settings_are_rejected(self):
        bad_payloads = [
            {"points_per_minute": "0", "daily_bonus_points": "20"},
            {"points_per_minute": "-3", "daily_bonus_points": "20"},
            {"points_per_minute": "abc", "daily_bonus_points": "20"},
            {"points_per_minute": "", "daily_bonus_points": "20"},
            {"points_per_minute": "5", "daily_bonus_points": "-1"},
            {"points_per_minute": "5", "daily_bonus_points": "nope"},
        ]
        for payload in bad_payloads:
            self.client.post("/settings", data=payload)
        with app.app_context():
            row = UserSettings.query.first()
            self.assertEqual((row.points_per_minute, row.daily_bonus_points), (10, 0))

    def test_daily_bonus_requires_an_explicit_claim(self):
        self.settings(daily_bonus_points=20)

        # a plain dashboard visit (or a link prefetcher) must not grant the bonus
        self.client.get("/")
        self.assertEqual(self.points()["available_points"], 0)
        with app.app_context():
            self.assertEqual(DailyBonus.query.count(), 0)

        response = self.client.post("/claim_daily_bonus")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.points()["available_points"], 20)

        # a second claim the same day changes nothing
        self.client.post("/claim_daily_bonus")
        self.assertEqual(self.points()["available_points"], 20)
        with app.app_context():
            self.assertEqual(DailyBonus.query.count(), 1)

    def test_claim_with_bonus_disabled_is_refused(self):
        self.settings(daily_bonus_points=0)
        self.client.post("/claim_daily_bonus")
        self.assertEqual(self.points()["available_points"], 0)
        with app.app_context():
            self.assertEqual(DailyBonus.query.count(), 0)

    def test_dashboard_shows_claim_button_then_claimed_state(self):
        self.settings(daily_bonus_points=25)

        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Claim 25 Points", html)
        self.assertIn('action="/claim_daily_bonus"', html)
        self.assertNotIn("Claimed today", html)

        self.client.post("/claim_daily_bonus")
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Claimed today", html)
        self.assertNotIn("Claim 25 Points", html)

    def test_bonus_card_hidden_when_disabled(self):
        self.settings(daily_bonus_points=0)
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn('action="/claim_daily_bonus"', html)

    def test_saved_rate_is_used_for_new_sessions(self):
        chore_id = self.add_chore(points=50)
        self.complete(chore_id)
        self.client.post("/settings", data={"points_per_minute": "5", "daily_bonus_points": "0"})
        self.start(5)  # 5 minutes * 5 points
        with app.app_context():
            self.assertEqual(GamingSession.query.filter_by(is_active=True).one().points_cost, 25)


class AuthTests(unittest.TestCase):
    """Uses its own unauthenticated client; CSRF left enabled for the last test."""

    @classmethod
    def setUpClass(cls):
        cls._csrf = app.config["WTF_CSRF_ENABLED"]

    def setUp(self):
        app.config["WTF_CSRF_ENABLED"] = False
        with app.app_context():
            db.drop_all()
            db.create_all()
            db.session.add(UserSettings(points_per_minute=10, daily_bonus_points=0))
            db.session.commit()
        self.client = app.test_client()

    def tearDown(self):
        app.config["WTF_CSRF_ENABLED"] = self._csrf
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def test_pages_require_login_but_healthz_does_not(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])
        self.assertEqual(self.client.get("/healthz").status_code, 200)

    def test_static_assets_are_public(self):
        # the login page itself needs the stylesheet before the user is logged in
        response = self.client.get("/static/vendor/bootstrap/css/bootstrap.min.css")
        try:
            self.assertEqual(response.status_code, 200)
        finally:
            response.close()

    def test_wrong_password_is_rejected_and_right_one_logs_in(self):
        bad = self.client.post("/login", data={"password": "wrong"})
        self.assertEqual(bad.status_code, 200)
        self.assertEqual(self.client.get("/").status_code, 302)

        good = self.client.post("/login", data={"password": "test-password"})
        self.assertEqual(good.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_logout_clears_the_session(self):
        self.client.post("/login", data={"password": "test-password"})
        self.client.post("/logout")
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_post_without_csrf_token_is_rejected(self):
        self.client.post("/login", data={"password": "test-password"})
        with app.app_context():
            chore = Chore(name="Guarded", description="", points_value=10)
            db.session.add(chore)
            db.session.commit()
            chore_id = chore.id

        app.config["WTF_CSRF_ENABLED"] = True
        self.client.post("/complete_chore/%d" % chore_id, data={"notes": "no token"})
        with app.app_context():
            self.assertEqual(ChoreCompletion.query.count(), 0)


class HardeningTests(Base):

    def test_add_chore_rejects_invalid_points(self):
        self.client.post("/add_chore", data={"name": "Bad", "points_value": "0"})
        self.client.post("/add_chore", data={"name": "Bad2", "points_value": "abc"})
        with app.app_context():
            self.assertEqual(Chore.query.count(), 0)

    def test_completion_notes_are_length_capped(self):
        chore_id = self.add_chore(points=5)
        self.client.post("/complete_chore/%d" % chore_id, data={"notes": "x" * 5000})
        with app.app_context():
            self.assertEqual(len(ChoreCompletion.query.first().notes), 2000)

    def test_admin_page_escapes_hostile_chore_names(self):
        self.add_chore(name="O'Brien <script>alert(1)</script>")
        response = self.client.get("/admin")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("<script>alert(1)</script>", html)
        # the delete confirm must not interpolate the name into JS
        self.assertNotIn("Delete O", html)

    def test_login_next_only_allows_local_paths(self):
        anon = app.test_client()
        for target in ("//evil.example", "/\\evil.example", "https://evil.example"):
            response = anon.post("/login?next=" + urllib.parse.quote(target, safe="/:\\"),
                                 data={"password": "test-password"})
            self.assertEqual(response.status_code, 302, target)
            self.assertEqual(response.headers["Location"], "/", target)

        fresh = app.test_client()
        response = fresh.post("/login?next=/gaming", data={"password": "test-password"})
        self.assertEqual(response.headers["Location"], "/gaming")

    def test_csrf_error_ignores_cross_site_referrer(self):
        from flask_wtf.csrf import CSRFError
        from chore_tracker.app import handle_csrf_error

        with app.test_request_context("/complete_chore/1",
                                      headers={"Referer": "https://evil.example/phish"}):
            response = handle_csrf_error(CSRFError("bad token"))
        self.assertEqual(response.headers["Location"], "/")

        with app.test_request_context("/complete_chore/1",
                                      headers={"Referer": "http://localhost/gaming"}):
            same_site = handle_csrf_error(CSRFError("bad token"))
        self.assertEqual(same_site.headers["Location"], "http://localhost/gaming")


class ErrorPageTests(Base):

    def test_unknown_page_renders_the_error_template(self):
        response = self.client.get("/definitely-not-a-page")
        self.assertEqual(response.status_code, 404)
        html = response.get_data(as_text=True)
        self.assertIn("404", html)
        self.assertIn("Back to the dashboard", html)

    def test_unknown_api_path_returns_json_404(self):
        response = self.client.get("/api/nope")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json(), {"error": "not found"})

    def test_500_handler_logs_and_renders_error_page(self):
        from werkzeug.exceptions import InternalServerError
        from chore_tracker.app import handle_server_error
        with self.assertLogs(app.logger, level="ERROR") as logs, app.test_request_context("/"):
            body, status = handle_server_error(InternalServerError())
        self.assertEqual(status, 500)
        self.assertIn("Something went wrong", body)
        self.assertTrue(any("unhandled error on /" in line for line in logs.output), logs.output)

    def test_500_handler_returns_json_for_api_paths(self):
        from werkzeug.exceptions import InternalServerError
        from chore_tracker.app import handle_server_error
        with self.assertLogs(app.logger, level="ERROR"), app.test_request_context("/api/points"):
            body, status = handle_server_error(InternalServerError())
        self.assertEqual(status, 500)
        self.assertEqual(body.get_json(), {"error": "internal server error"})


class StaticAssetTests(Base):
    """Bootstrap and Font Awesome are vendored — no CDN, works on a LAN-only box."""

    ASSETS = (
        "/static/vendor/bootstrap/css/bootstrap.min.css",
        "/static/vendor/bootstrap/js/bootstrap.bundle.min.js",
        "/static/vendor/fontawesome/css/all.min.css",
        "/static/vendor/fontawesome/webfonts/fa-solid-900.woff2",
    )

    def test_vendored_assets_are_served(self):
        for asset in self.ASSETS:
            response = self.client.get(asset)
            try:
                self.assertEqual(response.status_code, 200, asset)
            finally:
                response.close()

    def test_pages_do_not_reference_any_external_asset(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("cdn.jsdelivr.net", html)
        self.assertNotIn("cdnjs.cloudflare.com", html)
        self.assertIn("/static/vendor/bootstrap/css/bootstrap.min.css", html)
        self.assertIn("/static/vendor/fontawesome/css/all.min.css", html)


class TemplateLayoutTests(Base):
    """Structural checks for markup that only breaks in a browser."""

    @staticmethod
    def _modals_nested_in_card(html):
        from html.parser import HTMLParser

        class Collector(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack = []
                self.in_card = []

            def handle_starttag(self, tag, attrs):
                if tag != "div":
                    return
                classes = (dict(attrs).get("class") or "").split()
                if "modal" in classes:
                    self.in_card.append(any("card" in cls for cls in self.stack))
                self.stack.append(classes)

            def handle_endtag(self, tag):
                if tag == "div" and self.stack:
                    self.stack.pop()

        collector = Collector()
        collector.feed(html)
        return collector.in_card

    def test_admin_edit_modals_are_outside_cards(self):
        # A .modal inside a .card is clipped by the card's overflow:hidden and
        # stops receiving clicks (issue #9).
        self.add_chore(name="Layout probe")
        html = self.client.get("/admin").get_data(as_text=True)
        flags = self._modals_nested_in_card(html)
        self.assertTrue(flags, "no modal found on the admin page")
        self.assertFalse(any(flags), "a .modal is nested inside a .card")

    def test_modal_dialogs_are_scrollable(self):
        self.add_chore(name="Scroll probe")  # the edit modals only render when there are chores
        admin_html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn("modal-dialog-scrollable", admin_html)
        self.assertIn("modal-dialog-scrollable", self.client.get("/chores").get_data(as_text=True))

    def test_completion_title_uses_accent_colour_and_list_items_are_light(self):
        # #10: Bootstrap light theme paints .list-group-item #212529 (dark on dark)
        chore_id = self.add_chore(name="Visible quest", points=5)
        self.complete(chore_id)
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('class="mb-1 text-glow">Visible quest</h6>', html)
        rule = re.search(r"\.list-group-item\s*\{([^}]*)\}", html)
        self.assertIsNotNone(rule, "no .list-group-item rule found")
        self.assertRegex(rule.group(1), r"color:\s*#ffffff")

    def test_singular_plural_copy_on_dashboard(self):
        chore_id = self.add_chore(points=5)
        self.complete(chore_id)
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("1 completion<", html)
        self.assertNotIn("1 completions", html)
        self.assertIn("quest in the last 7 days", html)
        self.assertNotIn("quests in the last 7 days", html)


class MigrationTests(unittest.TestCase):
    """apply_migrations upgrades a database created by an older build."""

    def setUp(self):
        self.engine = create_engine("sqlite:///" + os.path.join(_TEST_DIR, "legacy.db"))
        with self.engine.begin() as conn:
            for table in ("schema_migrations", "gaming_session", "chore_completion"):
                conn.execute(text("DROP TABLE IF EXISTS %s" % table))
            conn.execute(text(
                "CREATE TABLE gaming_session (id INTEGER PRIMARY KEY, duration_minutes INTEGER NOT NULL, "
                "started_at DATETIME, ended_at DATETIME, is_active BOOLEAN)"))
            conn.execute(text(
                "CREATE TABLE chore_completion (id INTEGER PRIMARY KEY, chore_id INTEGER NOT NULL, "
                "completed_at DATETIME, notes TEXT)"))

    def tearDown(self):
        self.engine.dispose()

    def test_old_database_gains_the_new_columns(self):
        applied = apply_migrations(self.engine)
        self.assertEqual(applied, ["0001_points_ledger", "0002_completion_points_snapshot"])
        inspector = inspect(self.engine)
        self.assertIn("points_cost", {c["name"] for c in inspector.get_columns("gaming_session")})
        self.assertIn("points_refunded", {c["name"] for c in inspector.get_columns("gaming_session")})
        self.assertIn("points_awarded", {c["name"] for c in inspector.get_columns("chore_completion")})

    def test_migrations_are_recorded_and_idempotent(self):
        apply_migrations(self.engine)
        self.assertEqual(apply_migrations(self.engine), [])
        with self.engine.connect() as conn:
            names = {row[0] for row in conn.execute(text("SELECT name FROM schema_migrations"))}
        self.assertEqual(names, {"0001_points_ledger", "0002_completion_points_snapshot"})

    def test_init_db_is_idempotent(self):
        with app.app_context():
            db.drop_all()
        init_db()
        init_db()  # second call must not duplicate the settings row
        with app.app_context():
            self.assertEqual(UserSettings.query.count(), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)