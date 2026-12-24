"""Local setup helper: create the database, run migrations, seed default chores.

Not needed for the Docker deployment — ``init_db()`` runs automatically when the
app starts. For local runs:

    cd chore_tracker
    python setup.py
"""

import os
import sys

# Allow running as a plain script from this directory
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)

from app import Chore, app, db, init_db  # noqa: E402
from config import DEFAULT_CHORES  # noqa: E402


def setup_database():
    """Create the schema (via init_db, which also runs migrations) and seed chores."""
    try:
        init_db()
        with app.app_context():
            existing_chores = Chore.query.count()
            if existing_chores == 0:
                for chore_data in DEFAULT_CHORES:
                    db.session.add(Chore(
                        name=chore_data['name'],
                        description=chore_data['description'],
                        points_value=chore_data['points'],
                    ))
                db.session.commit()
                print(f"✓ Added {len(DEFAULT_CHORES)} default chores")
            else:
                print(f"✓ Found {existing_chores} existing chores")
            print("🎉 Database setup completed successfully!")
        return True
    except Exception as e:
        print(f"❌ Error during database setup: {e}")
        try:
            with app.app_context():
                db.session.rollback()
        except Exception:
            pass
        return False


if __name__ == "__main__":
    print("🚀 Starting database setup...")
    if setup_database():
        print("✅ Setup complete! You can now start the application.")
    else:
        print("❌ Setup failed. Please check the error messages above.")
        sys.exit(1)
