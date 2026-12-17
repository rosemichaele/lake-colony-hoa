#!/usr/bin/env bash
# Deploy a release tarball (read from stdin) to this server. Run as root, normally via the GitHub Actions
# "Deploy" workflow:  git archive HEAD | ssh deploy@host     (see docs/deployment.md, "Automatic deploys").
#
# Install once, root-owned, so a release cannot change the script that runs as root:
#   sudo install -m 755 -o root -g root deploy/deploy.sh /usr/local/bin/lakecolony-deploy
#
# Steps: unpack -> sync into the app dir (keeps .venv) -> pip install -> migrate -> collectstatic ->
# restart -> health check. Takes a backup first if /srv/lakecolony/backups exists.
set -euo pipefail

APP_DIR="${APP_DIR:-/srv/lakecolony/app}"
APP_USER="${APP_USER:-lakecolony}"
ENV_FILE="${ENV_FILE:-/etc/lakecolony.env}"
SERVICE="${SERVICE:-lakecolony}"
BACKUP_DIR="${BACKUP_DIR:-/srv/lakecolony/backups}"

if [ "$(id -u)" -ne 0 ]; then
  echo "deploy.sh must run as root (use sudo)." >&2
  exit 1
fi

# Start somewhere every user can read: the SSH login's cwd (/home/deploy) is not readable by the app user.
cd /

release="$(mktemp -d)"
trap 'rm -rf "$release"' EXIT

echo "==> Unpacking release"
tar -x --no-same-owner --no-same-permissions -C "$release"
if [ ! -f "$release/manage.py" ] || [ ! -f "$release/requirements-prod.txt" ]; then
  echo "Release tarball does not look like the Lake Colony app; aborting." >&2
  exit 1
fi

# Settings from the production env file (read once; the file is root-readable).
data_dir="$(set -a; . "$ENV_FILE"; echo "${DJANGO_DATA_DIR:-/srv/lakecolony/var}")"
host="$(set -a; . "$ENV_FILE"; echo "${DJANGO_ALLOWED_HOSTS:-localhost}" | tr -d ' ' | cut -d, -f1)"

# Everything below that touches the app runs as the unprivileged app user with the production environment.
run_app() {
  sudo -u "$APP_USER" bash -c 'set -euo pipefail; set -a; . "$1"; set +a; cd "$2"; shift 2; "$@"' _ "$ENV_FILE" "$APP_DIR" "$@"
}

if [ -d "$BACKUP_DIR" ] && [ -x "$APP_DIR/deploy/backup.sh" ]; then
  echo "==> Backing up before deploy"
  sudo -u "$APP_USER" env DJANGO_DATA_DIR="$data_dir" BACKUP_DIR="$BACKUP_DIR" "$APP_DIR/deploy/backup.sh"
fi

echo "==> Syncing files"
chmod 755 "$release"  # mktemp creates 0700; rsync -a would copy that mode onto $APP_DIR
rsync -a --delete --exclude='/.venv' "$release"/ "$APP_DIR"/
chown -R "$APP_USER:$APP_USER" "$APP_DIR"

echo "==> Installing dependencies"
run_app .venv/bin/pip install --quiet -r requirements-prod.txt

echo "==> Migrating and collecting static files"
run_app .venv/bin/python manage.py migrate --noinput
run_app .venv/bin/python manage.py collectstatic --noinput
run_app .venv/bin/python manage.py check --deploy || true  # warnings (e.g. HSTS) must not block a deploy

# collectstatic skips files that have not changed, so static files written earlier with restrictive
# permissions would stay unreadable by Caddy. Public assets only; never touch the rest of the data dir.
chmod -R a+rX "$data_dir/static"

echo "==> Restarting $SERVICE"
systemctl restart "$SERVICE"

echo "==> Health check"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS -o /dev/null -H "Host: $host" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/; then
    echo "Deploy OK ($host)"
    exit 0
  fi
  sleep 1
done
echo "Health check failed; see: journalctl -u $SERVICE -n 50" >&2
exit 1
