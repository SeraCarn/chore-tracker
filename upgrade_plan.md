# Chore-Tracker Upgrade Plan

## 1. Security Fixes
- Replace hardcoded SECRET_KEY with environment variable
- Disable DEBUG in production
- Add CSRF protection (Flask-WTF)
- Validate/sanitize all form inputs
- Prevent SQL injection (use ORM properly, avoid raw queries)

## 2. Architecture Improvements
- Move DB table creation out of `before_request` (run once at startup)
- Separate points/gaming logic into a service/module
- Add proper error handling in routes

## 3. Code Quality
- Add docstrings and consistent formatting
- Remove magic numbers (use config constants)
- Refactor repeated point calculations into helper functions

## 4. Testing
- Add unit tests for models and routes
- Add integration tests for gaming session flow

## 5. Deployment & Scripts
- Improve backup_db.sh and deploy.sh error handling
- Add health checks to docker-compose
- Update README with security notes
