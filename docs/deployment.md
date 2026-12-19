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

This guide builds a server from scratch. For running the live site day to day (releasing, logs, restores,
maintenance and what is hosted where), see [operations.md](operations.md).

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

HSTS is on by default: after one visit, browsers refuse plain HTTP to the site's own hostname for a year (subdomains
are not included). Caddy keeps HTTPS working, so this only matters if you ever stop serving the site over HTTPS. To
turn it off or shorten it, set `DJANGO_HSTS_SECONDS` in the env file (`0` disables it) and restart the service.
`check --deploy` may print warning `security.W005` (HSTS does not include subdomains); that is intentional.

Every page also carries a `Content-Security-Policy` header (`community/middleware.py`) that only allows scripts,
styles and images from the site itself. If you add a third-party embed or script, add its origin there.

## 4. Run it

`deploy/Caddyfile` holds our real hostnames, so it is copied as is. It also has the staging and review sites
(section 6); Caddy serves those as soon as their DNS records exist. On a server for a different domain, change the
hostnames in the repository first.

```sh
sudo cp deploy/lakecolony.service /etc/systemd/system/
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile
sudo systemctl daemon-reload
sudo systemctl enable --now lakecolony
sudo systemctl reload caddy
```

Visit `https://new.lakecolonyhoa.com/`. Check logs with `journalctl -u lakecolony -f`.

Why these choices:

- gunicorn binds to `127.0.0.1` only. The app trusts Caddy's `X-Forwarded-Proto` header (`SECURE_PROXY_SSL_HEADER` in `settings.py`), which is only safe if nothing else can reach gunicorn directly.
- Caddy serves only `/static/*`. Resident documents are never under a public path; they are served by Django views after an access check.
- Sign-in is refused for 15 minutes after 10 failed attempts for one username, or 50 from one IP address, on both
  `/login/` and `/admin/` (`community/throttle.py`). Counts live in `$DJANGO_DATA_DIR/cache/`; to unlock someone early,
  see [operations.md, section 4](operations.md#4-logs-and-sign-in-lockouts).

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
- Or enable your VPS provider's automatic whole-server snapshots as a second layer (DigitalOcean:
  [operations.md, section 6](operations.md#6-server-maintenance)).

To restore from a backup, see [operations.md, section 5](operations.md#5-backups-and-restores). Test a restore at
least once after setting this up.

## 6. Automatic deploys (GitHub Actions)

Merging to `main` deploys to staging and then, after approval, to production; a labeled pull request deploys to a
review site. How that works, and how to use it, is in [operations.md, section 2](operations.md#2-releasing-changes).
This section sets it up once.

### 6.1 Deploy script and `deploy` user (on the server, as root)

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

**Repeat these two commands whenever a change to `deploy/deploy.sh` is merged.** Deploys never update the installed
copy (by design), so until you copy it, the server keeps running the old script. [operations.md, section 3](operations.md#3-server-files-that-deploys-do-not-update)
lists every server file
that works this way.

### 6.2 Staging site (on the server, as root)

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

`deploy/Caddyfile` already serves `staging.lakecolonyhoa.com`; if the server's copy is older, update it
([operations.md, section 3](operations.md#3-server-files-that-deploys-do-not-update)). The service starts on the first
staging deploy. After that, create a staging admin:

```sh
cd /srv/lakecolony-staging/app && sudo -u lakecolony-staging bash -c \
  'set -a; . /etc/lakecolony-staging.env; set +a; .venv/bin/python manage.py createsuperuser'
```

Staging keeps its own database between releases. To start it over, run
`systemctl stop lakecolony-staging && rm /srv/lakecolony-staging/var/db.sqlite3`, redeploy, and create the admin
again.

### 6.3 Review site (on the server, as root)

Add a GoDaddy `A` record for `review` pointing at the droplet ([operations.md, section 1](operations.md#godaddy-dns)) first, so Caddy can get its certificate.

The production checkout does not have these files until production has been deployed with them, and this site is set
up before that deploy. Fetch them from GitHub. Before they are on `main`, replace `main` in the URL with the branch
that contains them.

```sh
adduser --system --group --home /srv/lakecolony-review lakecolony-review
chmod 755 /srv/lakecolony-review
base=https://raw.githubusercontent.com/rosemichaele/lake-colony-hoa/main/deploy
curl -fsSL "$base/lakecolony-review.env.example" -o /etc/lakecolony-review.env
curl -fsSL "$base/lakecolony-review.service" -o /etc/systemd/system/lakecolony-review.service
KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(64))")
PASS=$(python3 -c "import secrets; print(secrets.token_urlsafe(18))")
sed -i "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$KEY|; s|^DJANGO_ALLOWED_HOSTS=.*|DJANGO_ALLOWED_HOSTS=review.lakecolonyhoa.com|; s|^DJANGO_SUPERUSER_PASSWORD=.*|DJANGO_SUPERUSER_PASSWORD=$PASS|; s|^DJANGO_SUPERUSER_EMAIL=.*|DJANGO_SUPERUSER_EMAIL=reviewer@lakecolonyhoa.com|" /etc/lakecolony-review.env
unset KEY PASS
chown root:lakecolony-review /etc/lakecolony-review.env && chmod 640 /etc/lakecolony-review.env
grep '^DJANGO_SUPERUSER_' /etc/lakecolony-review.env    # the testers' sign-in; share it only with them
systemctl daemon-reload && systemctl enable lakecolony-review
```

Install `deploy/Caddyfile` from this repository, which adds the `review.lakecolonyhoa.com` site ([operations.md, section 3](operations.md#3-server-files-that-deploys-do-not-update);
before it is on `main`, fetch it from the branch as above). The service starts on
the first review deploy, which also creates the admin. That deploy needs the version of the deploy script that
accepts the `review` target (section 6.1). To change the testers' credentials, edit
`/etc/lakecolony-review.env`; the next review deploy uses them.

The review site's sign-in is shared and the site is public, so keep only test data there, never production data or
real residents' details, and do not reuse that password anywhere.

### 6.4 Deploy keys (on your machine)

One key per target, kept outside the repository. No passphrase, because CI uses them unattended:

```sh
ssh-keygen -t ed25519 -N "" -C "lakecolony-deploy-production" -f ~/.ssh/lakecolony-deploy-production
ssh-keygen -t ed25519 -N "" -C "lakecolony-deploy-staging" -f ~/.ssh/lakecolony-deploy-staging
ssh-keygen -t ed25519 -N "" -C "lakecolony-deploy-review" -f ~/.ssh/lakecolony-deploy-review
```

Authorize them on the server. Each line's forced command fixes the target and passes only the SHA the client sends:

```sh
{
  printf 'command="sudo /usr/local/bin/lakecolony-deploy production \\"$SSH_ORIGINAL_COMMAND\\"",restrict %s\n' "$(cat ~/.ssh/lakecolony-deploy-production.pub)"
  printf 'command="sudo /usr/local/bin/lakecolony-deploy staging \\"$SSH_ORIGINAL_COMMAND\\"",restrict %s\n' "$(cat ~/.ssh/lakecolony-deploy-staging.pub)"
  printf 'command="sudo /usr/local/bin/lakecolony-deploy review \\"$SSH_ORIGINAL_COMMAND\\"",restrict %s\n' "$(cat ~/.ssh/lakecolony-deploy-review.pub)"
} | ssh root@<host> 'install -d -m 700 -o deploy -g deploy /home/deploy/.ssh && cat > /home/deploy/.ssh/authorized_keys && chown deploy:deploy /home/deploy/.ssh/authorized_keys && chmod 600 /home/deploy/.ssh/authorized_keys'
```

Test a production deploy of the current `main` before involving GitHub:

```sh
git fetch origin
ssh -i ~/.ssh/lakecolony-deploy-production -o IdentitiesOnly=yes deploy@<host> "$(git rev-parse origin/main)" </dev/null
```

It should end with `Deployed <sha> to production`. Test staging the same way with the staging key and the same SHA,
and review with the review key and the SHA of any pushed branch.

### 6.5 GitHub environments and secrets (on your machine)

Record the server's host key, and check the fingerprint matches the one SSH showed on your first login:

```sh
ssh-keyscan -t ed25519 <host> 2>/dev/null > /tmp/lakecolony_known_hosts && ssh-keygen -lf /tmp/lakecolony_known_hosts
```

Create the three environments and their secrets (`DEPLOY_HOST` must be written exactly as in the known-hosts entry,
both the IP or both the hostname):

```sh
gh api -X PUT repos/<owner>/<repo>/environments/production --silent
gh api -X PUT repos/<owner>/<repo>/environments/staging --silent
gh api -X PUT repos/<owner>/<repo>/environments/review --silent
for env in production staging review; do
  gh secret set DEPLOY_SSH_KEY --env "$env" < ~/.ssh/lakecolony-deploy-"$env"
  gh secret set DEPLOY_KNOWN_HOSTS --env "$env" < /tmp/lakecolony_known_hosts
  gh secret set DEPLOY_HOST --env "$env" --body "<host>"
  gh secret set DEPLOY_USER --env "$env" --body deploy
done
rm /tmp/lakecolony_known_hosts
```

Create the label that deploys a pull request to the review site:

```sh
gh label create deploy-review --color 0E8A16 --description "Deploy this pull request to the review site (empty database, shared test admin)"
```

**Required:** in Settings → Environments → production, tick "Required reviewers" and add the people who may approve
production deploys (without it, production deploys right after staging with no approval). Under "Deployment branches
and tags" choose "Selected branches and tags" and add `main`, so a manual run from another branch cannot use the
production key. Leave staging and review unrestricted: their deploys run from `main`'s copy of the workflow.

The private keys in `~/.ssh` are now copies of the GitHub secrets; delete them or keep them for manual deploys.

## 7. Monitoring and alerts

Logs need no setup; reading them is covered in [operations.md, section 4](operations.md#4-logs-and-sign-in-lockouts).
This section sets up an email for every unhandled error and an outside check that the site is up.

### 7.1 Error alert emails

With `DJANGO_ADMINS` set, Django emails those addresses the traceback and request details of every unhandled error
(500) and every other `ERROR` log line. Two kinds are logged but never emailed: requests with an unknown `Host`
header (bots scanning the IP), and failed `/healthz/` checks, which the uptime monitor (section 7.2) alerts on
instead of one email per poll. There is no grouping: a bug hit 50 times sends 50 emails.

DigitalOcean has no error-tracking service for droplets, so the email needs an outside SMTP provider (a transactional
service such as Postmark, Mailgun or Amazon SES, or a mailbox you already have). DigitalOcean blocks outgoing SMTP
ports 25, 465 and 587 on many droplets: test with `nc -zv <smtp host> 587` on the server, and if it times out, use
the provider's port 2525 or ask DigitalOcean support to unblock it.

Set in `/etc/lakecolony.env` (and the staging file, if you want staging alerts), then restart the service:

| Setting | Value |
| --- | --- |
| `DJANGO_ADMINS` | Comma-separated addresses that receive alerts |
| `DJANGO_SERVER_EMAIL` | Sender address; must be one the provider lets you send from |
| `DJANGO_EMAIL_HOST`, `DJANGO_EMAIL_PORT` | Provider's SMTP host and port (587 or 2525 use STARTTLS; 465 uses TLS) |
| `DJANGO_EMAIL_HOST_USER`, `DJANGO_EMAIL_HOST_PASSWORD` | Provider's SMTP credentials |

Send a test alert:

```sh
cd /srv/lakecolony/app && sudo -u lakecolony bash -c 'set -a; . /etc/lakecolony.env; set +a; \
  .venv/bin/python manage.py sendtestemail --admins'
```

Sending waits at most 10 seconds (`EMAIL_TIMEOUT`), so a mail outage slows failing requests but never hangs them.

### 7.2 Health check and uptime alerts

`/healthz/` answers `200 ok` when the app is running and can query its database, and `503` otherwise. The deploy
script checks it after every restart. To be alerted when the site goes down between deploys:

1. In the DigitalOcean control panel, open **Insights → Uptime** and click **Create Uptime Check** (**Create a new
   Uptime Check** if it is your first). Type HTTPS (also tracks certificate expiry), URL
   `https://new.lakecolonyhoa.com/healthz/` (the production host from [operations.md, section 1](operations.md#current-setup)), default regions.
2. On the new check's page, click **Create Uptime Alert** and add **Downtime** and **SSL Cert Expire** alerts (and,
   optionally, **Latency**), sent to your email or Slack.
3. Open **Droplets → `lakecolony-test` → Insights → Create Resource Alert** (or **Alerts → Alert Rules → Create rule**)
   and add alerts for **disk utilization above 80%** over 5 or 10 minutes and **available memory below 200 MiB**
   (`memory_available` < 209,715,200 B) checked every 5 minutes. A full disk takes the SQLite database, the journal and
   the backups down together.

DigitalOcean renames these pages from time to time; if the menus differ, see its
[Uptime](https://docs.digitalocean.com/products/uptime/how-to/create-checks/) and
[resource alert](https://docs.digitalocean.com/products/monitoring/how-to/manage-resource-alerts/) docs.

An outside check also catches what the app cannot report itself: Caddy, DNS, certificates or the droplet being down.
Any other uptime service (UptimeRobot, Better Stack) works the same way with the same URL. Update the URL when
production moves to `lakecolonyhoa.com` ([operations.md, section 7](operations.md#7-later-move-production-to-lakecolonyhoacom)).

## Not covered yet

- **Password reset.** Section 7.1's email settings can send mail, but the site has no password-reset pages yet; admins
  reset passwords in Django admin.
- **OS updates on other providers.** Enable unattended security upgrades: `sudo apt install unattended-upgrades`
  (already on for our DigitalOcean droplet; see [operations.md, section 6](operations.md#6-server-maintenance)).
