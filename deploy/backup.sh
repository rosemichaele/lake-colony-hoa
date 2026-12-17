#!/usr/bin/env bash
# Nightly backup of the SQLite database and private documents.
# Usage: deploy/backup.sh [data_dir] [backup_dir]
# Optional: set OFFSITE_REMOTE to an encrypted rclone remote (e.g. "offsite:", a crypt remote wrapping a bucket;
# docs/deployment.md, section 5) to copy off the server. Backups hold password hashes and private documents.
set -euo pipefail

DATA_DIR="${1:-${DJANGO_DATA_DIR:-var}}"
BACKUP_DIR="${2:-${BACKUP_DIR:-backups}}"
KEEP_DAYS="${KEEP_DAYS:-30}"
STAMP="$(date +%Y%m%d-%H%M%S)"
DEST="$BACKUP_DIR/$STAMP"

umask 077
mkdir -p "$DEST"

# .backup produces a consistent snapshot even while the site is running (a plain cp does not).
sqlite3 "$DATA_DIR/db.sqlite3" ".backup '$DEST/db.sqlite3'"
# The directory does not exist until the first document is uploaded.
mkdir -p "$DATA_DIR/private-documents"
tar -czf "$DEST/private-documents.tar.gz" -C "$DATA_DIR" private-documents

# Verify the snapshot before trusting it.
[ "$(sqlite3 "$DEST/db.sqlite3" 'PRAGMA integrity_check;')" = "ok" ] || { echo "integrity check failed" >&2; exit 1; }

if [ -n "${OFFSITE_REMOTE:-}" ]; then
    rclone copy "$DEST" "$OFFSITE_REMOTE/$STAMP"
fi

# Prune local backups older than KEEP_DAYS.
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP_DAYS" -exec rm -rf {} +
echo "Backup written to $DEST"
