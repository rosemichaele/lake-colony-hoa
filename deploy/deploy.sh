#!/usr/bin/env bash
# Deploy one commit of the public GitHub repository to production or staging on this server.
#
#   sudo lakecolony-deploy <production|staging> <40-character commit SHA>
#
# GitHub Actions calls this over SSH. Each target has its own deploy key whose forced command fixes the target
# (docs/deployment.md, "Automatic deploys"). Install once, root-owned, so no commit can change what runs as root:
#
#   sudo install -m 755 -o root -g root deploy/deploy.sh /usr/local/bin/lakecolony-deploy
#
# Steps: fetch -> check the commit is allowed for the target -> backup (if the backups dir exists) -> checkout ->
# pip install -> migrate -> collectstatic -> restart -> health check. If any step after the backup fails, the previous
# release is checked out again (with the database and documents restored from that backup if migrate applied anything)
# and the deploy still exits non-zero. The first run turns an empty or non-git app directory into a checkout and
# creates the virtualenv, so a new target only needs its user, env file, systemd unit and Caddy site.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/rosemichaele/lake-colony-hoa.git}"

usage() {
  echo "usage: lakecolony-deploy <production|staging> <commit-sha>" >&2
  exit 2
}

target="${1:-}"
sha="${2:-}"
case "$target" in
  production)
    APP_ROOT=/srv/lakecolony APP_USER=lakecolony ENV_FILE=/etc/lakecolony.env SERVICE=lakecolony PORT=8000
    ;;
  staging)
    APP_ROOT=/srv/lakecolony-staging APP_USER=lakecolony-staging ENV_FILE=/etc/lakecolony-staging.env
    SERVICE=lakecolony-staging PORT=8001
    ;;
  *) usage ;;
esac
# Strict format: the SHA arrives from the SSH client and is passed to git.
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo "Commit must be a full 40-character lowercase SHA." >&2; usage; }

APP_DIR="$APP_ROOT/app"
BACKUP_DIR="$APP_ROOT/backups"

if [ "$(id -u)" -ne 0 ]; then
  echo "lakecolony-deploy must run as root (use sudo)." >&2
  exit 1
fi
if [ ! -r "$ENV_FILE" ]; then
  echo "$ENV_FILE is missing; create it first (docs/deployment.md)." >&2
  exit 1
fi
# The SSH login's cwd (/home/deploy) is not readable by the app user.
cd /

# Settings from the target's env file (root-readable).
data_dir="$(set -a; . "$ENV_FILE"; echo "${DJANGO_DATA_DIR:?DJANGO_DATA_DIR must be set in $ENV_FILE}")"
host="$(set -a; . "$ENV_FILE"; echo "${DJANGO_ALLOWED_HOSTS:-localhost}" | cut -d, -f1)"

as_app() { sudo -u "$APP_USER" -H -- "$@"; }
git_app() { as_app git -C "$APP_DIR" "$@"; }
# Run a command in the app dir as the app user, with the target's environment loaded.
run_app() {
  as_app bash -c 'set -euo pipefail; set -a; . "$1"; set +a; cd "$2"; shift 2; "$@"' _ "$ENV_FILE" "$APP_DIR" "$@"
}

echo "==> Deploying $sha to $target"
# Caddy (a different user) must be able to traverse to $data_dir/static; the files inside stay private.
install -d -m 755 -o "$APP_USER" -g "$APP_USER" "$APP_ROOT" "$APP_DIR" "$data_dir"

if [ ! -d "$APP_DIR/.git" ]; then
  echo "==> Initializing git checkout in $APP_DIR"
  git_app init --quiet
  git_app remote add origin "$REPO_URL"
fi
# Only the repository's own branches: commits from forks' pull requests are never fetched or deployable.
git_app fetch --quiet --prune origin '+refs/heads/*:refs/remotes/origin/*'

if [ "$target" = production ]; then
  git_app merge-base --is-ancestor "$sha" origin/main 2>/dev/null ||
    { echo "Refusing: $sha is not on main. Production only deploys commits from main." >&2; exit 1; }
else
  [ -n "$(git_app branch -r --contains "$sha" 2>/dev/null)" ] ||
    { echo "Refusing: $sha is not on any branch of $REPO_URL." >&2; exit 1; }
fi

backup_path=""
if [ -d "$BACKUP_DIR" ] && [ -f "$data_dir/db.sqlite3" ] && [ -f "$APP_DIR/deploy/backup.sh" ]; then
  echo "==> Backing up"
  backup_output="$(as_app env DJANGO_DATA_DIR="$data_dir" BACKUP_DIR="$BACKUP_DIR" bash "$APP_DIR/deploy/backup.sh")"
  echo "$backup_output"
  backup_path="$(printf '%s\n' "$backup_output" | sed -n 's/^Backup written to //p' | tail -n 1)"
fi

# The commit currently deployed, to roll back to if this deploy fails. Empty on a target's first deploy.
previous="$(git_app rev-parse --verify --quiet 'HEAD^{commit}' || true)"
# Set once migrate has applied (or started applying) a migration: from then on the database may no longer match the
# previous release. A deploy with no new migrations leaves it unset, so a later failure keeps recent writes.
migrated=""

health_check() {
  for _ in $(seq 1 15); do
    # /healthz/ also queries the database, so a broken data dir fails the deploy instead of the first visitor.
    if curl -fs -m 5 -o /dev/null -H "Host: $host" -H "X-Forwarded-Proto: https" "http://127.0.0.1:$PORT/healthz/"; then
      return 0
    fi
    sleep 1
  done
  return 1
}

# Check out a commit and bring the service up on it. Every step ends in "|| return 1" because "set -e" does not
# apply inside a function called from an "if" or "||" (as the callers below do).
release() {
  local commit="$1"
  echo "==> Checking out $commit"
  git_app checkout --quiet --force --detach "$commit" || return 1
  # Remove files left over from older releases. Ignored paths (.venv, __pycache__) are kept.
  git_app clean -fdq || return 1

  if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
    echo "==> Creating virtualenv"
    as_app python3 -m venv "$APP_DIR/.venv" || return 1
  fi

  echo "==> Installing dependencies"
  run_app .venv/bin/pip install --quiet -r requirements-prod.txt || return 1

  echo "==> Migrating and collecting static files"
  local migrate_output migrate_status=0
  migrate_output="$(run_app .venv/bin/python manage.py migrate --noinput 2>&1)" || migrate_status=$?
  printf '%s\n' "$migrate_output"
  # Django prints "Applying <app>.<migration>..." before running each one, so a migration that fails partway counts.
  if grep -q 'Applying ' <<<"$migrate_output"; then
    migrated=1
  fi
  [ "$migrate_status" -eq 0 ] || return 1
  chmod 600 "$data_dir/db.sqlite3" || return 1
  run_app .venv/bin/python manage.py collectstatic --noinput || return 1
  run_app .venv/bin/python manage.py check --deploy || true  # warnings (e.g. HSTS) must not block a deploy
  # collectstatic skips unchanged files, so files written by older releases with private modes would stay unreadable
  # by Caddy. Public assets only; never widen the rest of the data dir.
  chmod -R a+rX "$data_dir/static" || return 1

  echo "==> Restarting $SERVICE"
  systemctl restart "$SERVICE" || return 1

  echo "==> Health check"
  health_check || { echo "Health check failed; see: journalctl -u $SERVICE -n 50" >&2; return 1; }
}

if release "$sha"; then
  echo "Deployed $sha to $target (https://$host/)"
  exit 0
fi

echo "==> Deploy of $sha failed" >&2
if [ -z "$previous" ] || [ "$previous" = "$sha" ]; then
  echo "No earlier release to roll back to; the site may be down. See: journalctl -u $SERVICE -n 50" >&2
  exit 1
fi

echo "==> Rolling back to $previous" >&2
if [ -n "$migrated" ]; then
  if [ -n "$backup_path" ] && [ -f "$backup_path/db.sqlite3" ]; then
    # The failed release may have migrated the database. Restore the snapshot taken at the start of this deploy so
    # the previous code gets the schema it expects. Anything written since that snapshot (a minute or two) is lost.
    echo "==> Restoring the database from $backup_path" >&2
    systemctl stop "$SERVICE"
    # A leftover journal from the failed release must not be replayed into the restored database.
    rm -f "$data_dir/db.sqlite3-journal" "$data_dir/db.sqlite3-wal" "$data_dir/db.sqlite3-shm"
    as_app cp "$backup_path/db.sqlite3" "$data_dir/db.sqlite3"
    chmod 600 "$data_dir/db.sqlite3"
    # The restored database can list documents that were deleted or replaced after the snapshot, and their files were
    # already removed on commit. Put those files back from the same snapshot. Extracting over the directory keeps files
    # uploaded since then (they are not in the restored database; delete_orphaned_documents can remove them).
    if [ -f "$backup_path/private-documents.tar.gz" ]; then
      as_app tar -xzf "$backup_path/private-documents.tar.gz" -C "$data_dir" ||
        echo "Warning: could not restore documents from $backup_path; documents deleted or replaced since then are missing." >&2
    else
      echo "Warning: no documents archive in $backup_path; documents deleted or replaced since then are missing." >&2
    fi
  else
    echo "Warning: no backup from this deploy, so the database keeps any migrations the failed release applied." >&2
  fi
fi

if release "$previous"; then
  echo "Rolled back to $previous; $target is up. Deploy of $sha FAILED." >&2
else
  echo "Rollback to $previous also failed; the site may be down. See: journalctl -u $SERVICE -n 50" >&2
fi
exit 1
