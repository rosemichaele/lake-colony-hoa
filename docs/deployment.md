# Deploying to a VPS (SQLite)

Runs the site on a single small Linux server (Ubuntu/Debian, ~1 GB RAM is plenty) with gunicorn behind Caddy.
SQLite and uploaded documents live on the server's disk under `/srv/lakecolony/var`. Run **one** server only:
SQLite does not work across multiple machines.

Layout used below:

| Path | Purpose |
| --- | --- |
| `/srv/lakecolony/app` | Git checkout and `.venv` |
| `/srv/lakecolony/var` | `db.sqlite3`, `static/`, `private-documents/` (`DJANGO_DATA_DIR`) |
| `/etc/lakecolony.env` | Secrets and settings (not in git) |

## 1. Prepare the server

```sh
sudo apt update && sudo apt install -y python3-venv sqlite3 git caddy ufw
sudo adduser --system --group --home /srv/lakecolony lakecolony
sudo mkdir -p /srv/lakecolony/var && sudo chown -R lakecolony:lakecolony /srv/lakecolony
# Caddy runs as its own user and must be able to traverse to var/static. Do not add it to the lakecolony group.
sudo chmod 755 /srv/lakecolony /srv/lakecolony/var
sudo ufw allow OpenSSH && sudo ufw allow 80 && sudo ufw allow 443 && sudo ufw enable
```

If `caddy` is not in your distro's repositories, follow the install steps at <https://caddyserver.com/docs/install>.
Point your domain's DNS `A` record at the server before step 4 so Caddy can get a certificate.

## 2. Install the app

```sh
sudo -u lakecolony git clone https://github.com/rosemichaele/lake-colony-hoa.git /srv/lakecolony/app
cd /srv/lakecolony/app
sudo -u lakecolony python3 -m venv .venv
sudo -u lakecolony .venv/bin/pip install -r requirements-prod.txt
```

## 3. Configure

```sh
sudo cp deploy/lakecolony.env.example /etc/lakecolony.env
python3 -c "import secrets; print(secrets.token_urlsafe(64))"   # paste as DJANGO_SECRET_KEY
sudo nano /etc/lakecolony.env      # set DJANGO_SECRET_KEY and DJANGO_ALLOWED_HOSTS (your domain)
sudo chown root:lakecolony /etc/lakecolony.env && sudo chmod 640 /etc/lakecolony.env
```

Do not set `DJANGO_DEBUG` in production. With it unset, the app requires a strong secret key and enables HTTPS redirect and secure cookies.

Initialize the database, static files, and the first admin account (the `chmod` keeps the database, which holds
password hashes and resident posts, readable only by the app user):

```sh
sudo -u lakecolony bash -c 'set -a; . /etc/lakecolony.env; set +a; \
  .venv/bin/python manage.py migrate && \
  chmod 600 "$DJANGO_DATA_DIR/db.sqlite3" && \
  .venv/bin/python manage.py collectstatic --noinput && \
  .venv/bin/python manage.py check --deploy && \
  .venv/bin/python manage.py createsuperuser'
```

`check --deploy` will print warning `security.W004` (no `SECURE_HSTS_SECONDS`). It is only a warning and the command still succeeds.
Once HTTPS works, consider enabling HSTS in `settings.py`; start with a short value, because browsers will refuse plain HTTP for that long.

## 4. Run it

Copy the Caddyfile and edit the copy (not the tracked file, so later `git pull`s stay clean), setting your domain:

```sh
sudo cp deploy/lakecolony.service /etc/systemd/system/
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile     # replace example.org with your domain
sudo systemctl daemon-reload
sudo systemctl enable --now lakecolony
sudo systemctl reload caddy
```

Visit `https://your-domain/`. Check logs with `journalctl -u lakecolony -f`.

Why these choices:

- gunicorn binds to `127.0.0.1` only. The app trusts Caddy's `X-Forwarded-Proto` header (`SECURE_PROXY_SSL_HEADER` in `settings.py`), which is only safe if nothing else can reach gunicorn directly.
- Caddy serves only `/static/*`. Resident documents are never under a public path; they are served by Django views after an access check.

## 5. Backups

`deploy/backup.sh` takes a consistent snapshot of the database (`sqlite3 .backup`, safe while the site is running),
archives `private-documents/`, verifies the snapshot, and prunes backups older than 30 days.

```sh
sudo mkdir -p /srv/lakecolony/backups && sudo chown lakecolony:lakecolony /srv/lakecolony/backups
sudo -u lakecolony crontab -e
```

Add (nightly at 02:30):

```cron
30 2 * * * DJANGO_DATA_DIR=/srv/lakecolony/var BACKUP_DIR=/srv/lakecolony/backups /srv/lakecolony/app/deploy/backup.sh >> /srv/lakecolony/backups/backup.log 2>&1
```

**Copy backups off the server.** A backup on the same disk does not survive losing the server. Options:

- Install [rclone](https://rclone.org/), configure a remote (Backblaze B2, S3, Google Drive), and add `OFFSITE_REMOTE=remote:bucket` to the cron line.
- Or enable your VPS provider's automatic whole-server snapshots as a second layer.

**Test a restore** at least once:

```sh
sudo systemctl stop lakecolony
sudo -u lakecolony cp /srv/lakecolony/backups/<stamp>/db.sqlite3 /srv/lakecolony/var/db.sqlite3
sudo -u lakecolony tar -xzf /srv/lakecolony/backups/<stamp>/private-documents.tar.gz -C /srv/lakecolony/var
sudo systemctl start lakecolony
```

Locally, `just backup` runs the same script against `var/` into `backups/`.

## 6. Updating the site

```sh
cd /srv/lakecolony/app
sudo -u lakecolony git pull
sudo -u lakecolony .venv/bin/pip install -r requirements-prod.txt
sudo -u lakecolony bash -c 'set -a; . /etc/lakecolony.env; set +a; \
  .venv/bin/python manage.py migrate && .venv/bin/python manage.py collectstatic --noinput'
sudo systemctl restart lakecolony
```

Run `deploy/backup.sh` before updates that include migrations.

## Not covered yet

- **Email.** The settings define no email backend, so password-reset emails will not be delivered. Add `EMAIL_*` settings using a transactional email service (Postmark, Amazon SES, etc.) if residents need resets; until then admins can reset passwords in Django admin.
- **OS updates.** Enable unattended security upgrades: `sudo apt install unattended-upgrades`.
- **Monitoring.** Consider a free uptime check (UptimeRobot, etc.) on the homepage.
