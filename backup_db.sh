#!/bin/bash

# Back up the Chore Tracker SQLite database.
#
# Usage: ./backup_db.sh [path-to-db]
#
# Without an argument it looks for the database in the two places the app puts
# it: chore_data/chore_tracker.db (Docker deployment) and
# chore_tracker/instance/chore_tracker.db (local run).

set -euo pipefail

SOURCE="${1:-}"
if [ -z "$SOURCE" ]; then
    for candidate in chore_data/chore_tracker.db chore_tracker/instance/chore_tracker.db; do
        if [ -f "$candidate" ]; then
            SOURCE="$candidate"
            break
        fi
    done
fi

if [ -z "$SOURCE" ] || [ ! -f "$SOURCE" ]; then
    echo "✗ No database found (looked in chore_data/ and chore_tracker/instance/)." >&2
    echo "  Pass the path explicitly: ./backup_db.sh /path/to/chore_tracker.db" >&2
    exit 1
fi

BACKUP_DIR="${BACKUP_DIR:-backups}"
mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%d_%H%M%S)"
TARGET="$BACKUP_DIR/chore_tracker_${STAMP}.db"

# Use SQLite's online backup API when python3 is available so a backup taken
# while the app is running is consistent; fall back to a plain copy.
if command -v python3 >/dev/null 2>&1; then
    python3 - "$SOURCE" "$TARGET" <<'PY'
import sqlite3, sys
source, target = sys.argv[1], sys.argv[2]
with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
    src.backup(dst)
PY
else
    cp "$SOURCE" "$TARGET"
fi

echo "✓ Backed up $SOURCE -> $TARGET ($(du -h "$TARGET" | cut -f1))"

# Keep the 20 most recent backups, drop the rest.
ls -t "$BACKUP_DIR"/chore_tracker_*.db 2>/dev/null | tail -n +21 | while read -r old; do
    rm -f -- "$old"
done
