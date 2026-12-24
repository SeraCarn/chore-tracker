#!/bin/bash

# Enhanced Chore Tracker Startup Script

echo "🎮 Starting Enhanced Chore Quest..."
echo "=================================="
echo "✨ Neon theme with gaming effects loaded!"
echo ""

# Go to the chore_tracker directory
cd chore_tracker

# Activate virtual environment
source venv/bin/activate

# Local dev: provide a throwaway session key if the environment has none
if [ -z "${SECRET_KEY:-}" ]; then
    export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
    echo "⚠️  SECRET_KEY not set — generated an ephemeral dev key for this run"
fi

# Local dev: the login gate needs a password outside debug mode
if [ -z "${APP_PASSWORD:-}" ]; then
    export APP_PASSWORD="dev"
    echo "🔑 APP_PASSWORD not set — using dev login password: dev"
fi

# Start the app
echo "📱 Enhanced app starting at http://localhost:5000"
echo "🎯 Features: Neon glow effects, animations, gaming theme"
echo "🛑 Press Ctrl+C to stop"
echo ""

python3 app.py