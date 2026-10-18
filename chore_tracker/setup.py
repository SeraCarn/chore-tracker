import sys
import os
from datetime import datetime

# Get the current directory
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)

try:
    from app import app, db, Chore, UserSettings
    from config import POINTS_PER_MINUTE, DAILY_BONUS_POINTS, DEFAULT_CHORES
except ImportError as e:
    print(f"Import error: {e}")
    # Fallback for when running directly
    from app import app, db, Chore, UserSettings
    from config import POINTS_PER_MINUTE, DAILY_BONUS_POINTS, DEFAULT_CHORES

def setup_database():
    """Initialize the database with tables and default data"""
    try:
        # Create application context
        with app.app_context():
            # Create all tables
            db.create_all()
            print("✓ Database tables created successfully")
            
            # Create default settings if none exist
            if not UserSettings.query.first():
                settings = UserSettings(
                    points_per_minute=POINTS_PER_MINUTE,
                    daily_bonus_points=DAILY_BONUS_POINTS
                )
                db.session.add(settings)
                db.session.commit()
                print("✓ Default user settings created")
            else:
                print("✓ User settings already exist")
            
            # Add some default chores if none exist
            existing_chores = Chore.query.count()
            if existing_chores == 0:
                chores = []
                for chore_data in DEFAULT_CHORES:
                    chore = Chore(
                        name=chore_data['name'],
                        description=chore_data['description'],
                        points_value=chore_data['points']
                    )
                    chores.append(chore)
                
                for chore in chores:
                    db.session.add(chore)
                
                db.session.commit()
                print(f"✓ Added {len(chores)} default chores")
            else:
                print(f"✓ Found {existing_chores} existing chores")
                
            print("🎉 Database setup completed successfully!")
            return True
            
    except Exception as e:
        print(f"❌ Error during database setup: {e}")
        # Try to rollback if we're in an app context
        try:
            with app.app_context():
                db.session.rollback()
        except:
            pass  # Ignore rollback errors
        return False

if __name__ == "__main__":
    print("🚀 Starting database setup...")
    success = setup_database()
    if success:
        print("✅ Setup complete! You can now start the application.")
    else:
        print("❌ Setup failed. Please check the error messages above.")
        sys.exit(1)
