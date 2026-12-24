#!/bin/bash
set -euo pipefail
echo 'Backing up DB...'
cp chore_tracker.db "backup_$(date +%F).db" || echo 'Backup failed'
