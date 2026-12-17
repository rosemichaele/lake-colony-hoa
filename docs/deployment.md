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

If `/static/` files return 403 (Caddy cannot read them), static files from an older release were written with private permissions: run `chmod -R a+rX /srv/lakecolony/var/static`. Current releases set the right modes automatically.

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

Once section 7 is set up, merging to `main` deploys automatically. To deploy by hand, run the same script on the
server with the full SHA of a commit on `main` (it backs up first if `/srv/lakecolony/backups` exists):

```sh
sudo lakecolony-deploy production <commit-sha>
```

Without the script, the manual steps are:

```sh
cd /srv/lakecolony/app
sudo -u lakecolony git pull
sudo -u lakecolony .venv/bin/pip install -r requirements-prod.txt
sudo -u lakecolony bash -c 'set -a; . /etc/lakecolony.env; set +a; \
  .venv/bin/python manage.py migrate && .venv/bin/python manage.py collectstatic --noinput'
sudo systemctl restart lakecolony
```

## 7. Automatic deploys (GitHub Actions)

`.github/workflows/deploy.yml` runs after the CI workflow passes:

| Trigger | Deploys to |
| --- | --- |
| Push to `main` (including merging a pull request) | **production**: `/srv/lakecolony`, `lakecolony.service`, port 8000 |
| Open pull request from a branch of this repository with the `deploy-staging` label | **staging**: `/srv/lakecolony-staging`, `lakecolony-staging.service`, port 8001 |
| "Run workflow" on the Actions tab | the target you pick |

Pull requests from forks never deploy. Staging is one shared site: the labeled pull request that most recently passed
CI wins. Adding the label re-runs CI, which then deploys; each later push to a labeled pull request redeploys it.
Removing the label stops further deploys but leaves the last one running.

How it works: the workflow sends only a commit SHA over SSH. On the server, `deploy/deploy.sh` (installed as
`/usr/local/bin/lakecolony-deploy`) fetches the repository's branches from GitHub, refuses commits that are not on
`main` (production) or not on one of this repository's branches (staging), backs up if a backups directory exists,
checks the commit out, installs dependencies, runs `migrate` and `collectstatic`, restarts the service and
health-checks the site. Each target has its own SSH key, and each key can only run the deploy script for its own
target, so the staging key can never deploy to production. Staging runs as its own user, which cannot read the
production database, documents or env file.

The first deploy turns an existing app directory into a git checkout if it is not one already (for example, if it
was copied rather than cloned) and creates the virtualenv if it is missing.

### 7.1 Deploy script and `deploy` user (on the server, as root)

```sh
apt install -y git curl
adduser --disabled-password --comment "" deploy
echo 'deploy ALL=(root) NOPASSWD: /usr/local/bin/lakecolony-deploy' > /etc/sudoers.d/lakecolony-deploy
chmod 440 /etc/sudoers.d/lakecolony-deploy && visudo -cf /etc/sudoers.d/lakecolony-deploy
```

`visudo` must print `parsed OK`; if it does not, delete the file before doing anything else.

Install the script root-owned, so no commit can change the code that runs as root. From your machine, in the
repository:

```sh
scp deploy/deploy.sh root@<host>:/usr/local/bin/lakecolony-deploy
ssh root@<host> 'chown root:root /usr/local/bin/lakecolony-deploy && chmod 755 /usr/local/bin/lakecolony-deploy'
```

Repeat these two commands whenever `deploy/deploy.sh` changes; deploys never update the installed copy.

### 7.2 Staging site (on the server, as root; skip if you don't want pull request previews)

Pick a hostname for staging. With sslip.io, `staging.<ip-with-dashes>.sslip.io` resolves to the same server.

```sh
adduser --system --group --home /srv/lakecolony-staging lakecolony-staging
chmod 755 /srv/lakecolony-staging
cp /srv/lakecolony/app/deploy/lakecolony-staging.env.example /etc/lakecolony-staging.env
KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(64))")
sed -i "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$KEY|; s|^DJANGO_ALLOWED_HOSTS=.*|DJANGO_ALLOWED_HOSTS=<staging-host>|" /etc/lakecolony-staging.env
unset KEY
chown root:lakecolony-staging /etc/lakecolony-staging.env && chmod 640 /etc/lakecolony-staging.env
cp /srv/lakecolony/app/deploy/lakecolony-staging.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable lakecolony-staging
```

Add the staging block from `deploy/Caddyfile` to `/etc/caddy/Caddyfile` with your staging hostname, then
`systemctl reload caddy`. The service starts on the first staging deploy. After that, create a staging admin:

```sh
cd /srv/lakecolony-staging/app && sudo -u lakecolony-staging bash -c \
  'set -a; . /etc/lakecolony-staging.env; set +a; .venv/bin/python manage.py createsuperuser'
```

Staging keeps its own database between pull requests. If a branch's migrations leave it unusable for another branch,
reset it: `systemctl stop lakecolony-staging && rm /srv/lakecolony-staging/var/db.sqlite3`, redeploy, and create
the admin again.

### 7.3 Deploy keys (on your machine)

One key per target, kept outside the repository. No passphrase, because CI uses them unattended:

```sh
ssh-keygen -t ed25519 -N "" -C "lakecolony-deploy-production" -f ~/.ssh/lakecolony-deploy-production
ssh-keygen -t ed25519 -N "" -C "lakecolony-deploy-staging" -f ~/.ssh/lakecolony-deploy-staging
```

Authorize both on the server. Each line's forced command fixes the target and passes only the SHA the client sends:

```sh
{
  printf 'command="sudo /usr/local/bin/lakecolony-deploy production \\"$SSH_ORIGINAL_COMMAND\\"",restrict %s\n' "$(cat ~/.ssh/lakecolony-deploy-production.pub)"
  printf 'command="sudo /usr/local/bin/lakecolony-deploy staging \\"$SSH_ORIGINAL_COMMAND\\"",restrict %s\n' "$(cat ~/.ssh/lakecolony-deploy-staging.pub)"
} | ssh root@<host> 'install -d -m 700 -o deploy -g deploy /home/deploy/.ssh && cat > /home/deploy/.ssh/authorized_keys && chown deploy:deploy /home/deploy/.ssh/authorized_keys && chmod 600 /home/deploy/.ssh/authorized_keys'
```

Test a production deploy of the current `main` before involving GitHub:

```sh
git fetch origin
ssh -i ~/.ssh/lakecolony-deploy-production -o IdentitiesOnly=yes deploy@<host> "$(git rev-parse origin/main)" </dev/null
```

It should end with `Deployed <sha> to production`. Test staging the same way with the staging key and the SHA of any
pushed branch.

### 7.4 GitHub environments and secrets (on your machine)

Record the server's host key, and check the fingerprint matches the one SSH showed on your first login:

```sh
ssh-keyscan -t ed25519 <host> 2>/dev/null > /tmp/lakecolony_known_hosts && ssh-keygen -lf /tmp/lakecolony_known_hosts
```

Create the two environments and their secrets (`DEPLOY_HOST` must be written exactly as in the known-hosts entry,
both the IP or both the hostname):

```sh
gh api -X PUT repos/<owner>/<repo>/environments/production --silent
gh api -X PUT repos/<owner>/<repo>/environments/staging --silent
for env in production staging; do
  gh secret set DEPLOY_SSH_KEY --env "$env" < ~/.ssh/lakecolony-deploy-"$env"
  gh secret set DEPLOY_KNOWN_HOSTS --env "$env" < /tmp/lakecolony_known_hosts
  gh secret set DEPLOY_HOST --env "$env" --body "<host>"
  gh secret set DEPLOY_USER --env "$env" --body deploy
done
rm /tmp/lakecolony_known_hosts
```

Create the label that turns on staging deploys for a pull request:

```sh
gh label create deploy-staging --color 0E8A16 --description "Deploy this pull request to the staging site"
```

Optional but recommended, in Settings → Environments → production: under "Deployment branches and tags" choose
"Selected branches and tags" and add `main`, so a manual run from another branch cannot use the production key. You
can also add yourself as a required reviewer to approve each production deploy. Leave staging unrestricted: its
deploys run from `main`'s copy of the workflow.

The private keys in `~/.ssh` are now copies of the GitHub secrets; delete them or keep them for manual deploys.

## Not covered yet

- **Email.** The settings define no email backend, so password-reset emails will not be delivered. Add `EMAIL_*` settings using a transactional email service (Postmark, Amazon SES, etc.) if residents need resets; until then admins can reset passwords in Django admin.
- **OS updates.** Enable unattended security upgrades: `sudo apt install unattended-upgrades`.
- **Monitoring.** Consider a free uptime check (UptimeRobot, etc.) on the homepage.
