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

**Lock down SSH.** Make sure SSH only accepts keys, so nobody can guess a password for `root` or any other account.
Confirm you can log in with your key first, then (as root):

```sh
printf 'PermitRootLogin prohibit-password\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n' \
  > /etc/ssh/sshd_config.d/10-lakecolony.conf
sshd -t && systemctl reload ssh
sshd -T | grep -E '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication) '
```

`sshd -T` should print `permitrootlogin without-password` (the same setting under its old name) and `no` for the
other two. If a file in `/etc/ssh/sshd_config.d/` that sorts earlier sets them differently, the earlier one wins;
fix or remove it. Keep your current session open until a second login with your key works. The recovery console
(section 8.3) still works if you lock yourself out.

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
(section 7); Caddy serves those as soon as their DNS records exist. On a server for a different domain, change the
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
  `/login/` and `/admin/` (`community/throttle.py`). Counts live in `$DJANGO_DATA_DIR/cache/`. To unlock someone
  early, run `sudo -u lakecolony rm -rf /srv/lakecolony/var/cache` (clears all counts; nothing else is stored there).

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

- Install [rclone](https://rclone.org/), configure a remote (Backblaze B2, S3, Google Drive), wrap it in an
  encrypted remote, and add `OFFSITE_REMOTE=<encrypted-remote>:` to the cron line (details below).
- Or enable your VPS provider's automatic whole-server snapshots as a second layer (DigitalOcean: section 8.3).

**Encrypt off-site copies.** Backups hold every resident's password hash, their posts and the private documents, so
the storage provider (or anyone who gets into that account) must not be able to read them. rclone's `crypt` remote
encrypts file contents and names before upload. As the app user:

```sh
sudo -u lakecolony -H rclone config
# 1. "n" (new remote) named b2 (or s3, gdrive...): the storage provider, using a bucket only for these backups.
# 2. "n" again, named offsite, type "crypt", remote = b2:lakecolony-backups,
#    filename_encryption = standard, and let rclone generate both passwords.
```

Then use `OFFSITE_REMOTE=offsite:` in the cron line.

> **⚠️ Store `rclone.conf` securely, off the server, before relying on these backups.**
> rclone keeps the encryption passwords in `/srv/lakecolony/.config/rclone/rclone.conf`. That file is the **only**
> way to decrypt the off-site backups: there is no reset or recovery. If the server is lost and no other copy of it
> exists, every off-site backup is unreadable, and losing the server is exactly when you will need them.
>
> - Save a copy in a place only board administrators can open, such as the board's password manager (as an
>   attachment or a secure note). Keep it out of the repository, email, shared drives and chat.
> - Treat it like a password: it also holds the storage account's credentials, so anyone with the file can read
>   every backup (password hashes, posts, private documents) and delete them.
> - Make sure at least two board members can get to it, and update the saved copy whenever you change the remote.
> - If it ever leaks, create a new crypt remote with new passwords and a new bucket, rotate the storage account's keys,
>   and delete the old backups.

To check the encryption, compare `sudo -u lakecolony -H rclone ls offsite:` (readable names) with
`sudo -u lakecolony -H rclone ls b2:lakecolony-backups` (scrambled names).

**Restore from an off-site backup.** The `offsite:` remote decrypts as it downloads; there is no separate decrypt
step. On the server:

```sh
sudo -u lakecolony -H rclone lsd offsite:                                    # backup folders, by timestamp
sudo -u lakecolony -H rclone copy offsite:<stamp> /srv/lakecolony/backups/<stamp>
```

Then follow the restore steps below with that `<stamp>`.

If the server itself is gone, restore from any machine with the saved `rclone.conf`:

```sh
# Install rclone (https://rclone.org/install/), then put the saved copy where rclone looks for it:
mkdir -p ~/.config/rclone && cp /path/to/saved/rclone.conf ~/.config/rclone/rclone.conf && chmod 600 ~/.config/rclone/rclone.conf
rclone lsd offsite:
rclone copy offsite:<stamp> ./restore/<stamp>       # db.sqlite3 and private-documents.tar.gz, decrypted
```

Copy `./restore/<stamp>` to `/srv/lakecolony/backups/<stamp>` on the new server once it is set up (sections 1 to 4),
follow the restore steps below, and then delete the local copy: it is unencrypted.

**Prove the saved copy works** once, right after setting this up and again whenever it changes: run the commands above
on a machine other than the server using only the saved `rclone.conf`, and check that a backup downloads and opens.

**Test a restore** at least once:

```sh
sudo systemctl stop lakecolony
sudo -u lakecolony cp /srv/lakecolony/backups/<stamp>/db.sqlite3 /srv/lakecolony/var/db.sqlite3
sudo -u lakecolony tar -xzf /srv/lakecolony/backups/<stamp>/private-documents.tar.gz -C /srv/lakecolony/var
sudo systemctl start lakecolony
```

Locally, `just backup` runs the same script against `var/` into `backups/`.

Deleting a document, or replacing its file, in the admin also deletes the old file from `private-documents/`.
Documents deleted before that was automatic left their files behind; list them, then remove them, with:

```sh
cd /srv/lakecolony/app && sudo -u lakecolony bash -c 'set -a; . /etc/lakecolony.env; set +a; \
  .venv/bin/python manage.py delete_orphaned_documents'          # add --delete to remove them
```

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
| Push to `main` (including merging a pull request) | **staging** (`/srv/lakecolony-staging`, `lakecolony-staging.service`, port 8001), then **production** (`/srv/lakecolony`, `lakecolony.service`, port 8000) once a required reviewer approves |
| Open pull request from a branch of this repository with the `deploy-review` label | **review** (`/srv/lakecolony-review`, `lakecolony-review.service`, port 8002), rebuilt from an empty database |
| "Run workflow" on the Actions tab | `release` (staging, then production after approval), or one target you pick |

**Releases.** Merging to `main` deploys to staging right away. The production job then waits on the Actions run with
"Review deployments": open the run, check https://staging.lakecolonyhoa.com/, and approve (or reject) the production
deploy. Production only deploys if staging deployed successfully, and an approval that comes after a newer merge
deploys nothing (the newer run's approval deploys the newer commit). Approving the newest pending run is enough;
older pending ones can be rejected or left to be cancelled. Staging keeps its data and only ever runs commits from
`main`, so it is a preview of the next production release. Staging has no approval step, so there is nothing to reject
there. Rejecting the production deploy only cancels that run: it does not run the deploy script and does not roll
anything back. Staging keeps the commit it already deployed, and production stays on its previous commit until a newer
approval deploys. Redeploy an older `main` commit to staging by hand (Run workflow, target `staging`) if needed.

**Review site.** Adding the `deploy-review` label to a pull request re-runs CI, which then deploys the branch to
https://review.lakecolonyhoa.com/; each later push to a labeled pull request redeploys it. Every deploy deletes the
review site's database, documents and cache, runs the migrations and creates one admin account from
`DJANGO_SUPERUSER_USERNAME`/`_PASSWORD`/`_EMAIL` in `/etc/lakecolony-review.env`, so testers always sign in with the
same credentials at `/admin/` (and `/login/`) and start from an empty site. Anything created there is lost on the next
deploy. It is one shared site: the labeled pull request that most recently passed CI wins. Removing the label stops
further deploys but leaves the last one running. Pull requests from forks never deploy.

How it works: the workflow sends only a commit SHA over SSH. On the server, `deploy/deploy.sh` (installed as
`/usr/local/bin/lakecolony-deploy`) fetches the repository's branches from GitHub, refuses commits that are not on
`main` (production and staging) or not on one of this repository's branches (review), backs up if a backups
directory exists (production and staging),
checks the commit out, installs dependencies, runs `migrate` and `collectstatic`, restarts the service and
health-checks the site. If any of those steps fails, including the health check, it rolls back: it checks the
previous commit out again and redeploys it. If the failed release applied any migrations, it first restores the
database from the backup it just took (anything written in the minute or two since that backup is lost) and puts back
the documents from that backup's `private-documents.tar.gz`, so documents deleted or replaced since then are not left
missing. Uploads made since the backup stay on disk but are not in the restored database; `delete_orphaned_documents`
removes them. A release with no new migrations keeps the database and documents as they are. The deploy still fails, so the
GitHub Actions run shows red, and the log says whether the rollback worked. Without a backups directory it rolls back
the code only, and the database keeps any migrations the failed release applied. The review site is never rolled
back: a failed review deploy leaves it down until the branch is fixed and deploys again. Each target has its own SSH
key, and each key can only run the deploy script for its own target, so neither the staging nor the review key can
deploy to production. Staging and review each run as their own user, which cannot read the production database,
documents or env file.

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

**Repeat these two commands whenever a change to `deploy/deploy.sh` is merged.** Deploys never update the installed
copy (by design), so until you copy it, the server keeps running the old script. Section 8.2 lists every server file
that works this way.

### 7.2 Staging site (on the server, as root)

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

`deploy/Caddyfile` already serves `staging.lakecolonyhoa.com`; if the server's copy is older, update it (section
8.2). The service starts on the first staging deploy. After that, create a staging admin:

```sh
cd /srv/lakecolony-staging/app && sudo -u lakecolony-staging bash -c \
  'set -a; . /etc/lakecolony-staging.env; set +a; .venv/bin/python manage.py createsuperuser'
```

Staging keeps its own database between releases. To start it over, run
`systemctl stop lakecolony-staging && rm /srv/lakecolony-staging/var/db.sqlite3`, redeploy, and create the admin
again.

### 7.3 Review site (on the server, as root)

Add a GoDaddy `A` record for `review` pointing at the droplet (section 8.4) first, so Caddy can get its certificate.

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

Install `deploy/Caddyfile` from this repository, which adds the `review.lakecolonyhoa.com` site (section 8.2;
before it is on `main`, fetch it from the branch as above). The service starts on
the first review deploy, which also creates the admin. That deploy needs the version of the deploy script that
accepts the `review` target (section 7.1). To change the testers' credentials, edit
`/etc/lakecolony-review.env`; the next review deploy uses them.

The review site's sign-in is shared and the site is public, so keep only test data there, never production data or
real residents' details, and do not reuse that password anywhere.

### 7.4 Deploy keys (on your machine)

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

### 7.5 GitHub environments and secrets (on your machine)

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

## 8. Our hosting: DigitalOcean and GoDaddy DNS

### 8.1 Current setup

| What | Where |
| --- | --- |
| Server | DigitalOcean droplet `lakecolony-test`, Ubuntu 24.04 LTS, Basic 1 GB, public IPv4 `162.243.104.142` |
| Production | https://new.lakecolonyhoa.com/ (`/srv/lakecolony`, `lakecolony.service`, port 8000) |
| Staging | https://staging.lakecolonyhoa.com/ (`/srv/lakecolony-staging`, `lakecolony-staging.service`, port 8001) |
| Review | https://review.lakecolonyhoa.com/ (`/srv/lakecolony-review`, `lakecolony-review.service`, port 8002) |
| Domain and DNS | GoDaddy (nameservers `ns13`/`ns14.domaincontrol.com`) |
| Old site | `lakecolonyhoa.com` and `www` still point at the old host; not served by this app yet |
| Email | GoDaddy email (`MX` records); unrelated to this app |
| Deploy secrets | GitHub environments `production`, `staging` and `review` (section 7.5) |

SSH in as `root` with your own key: `ssh root@162.243.104.142`. Deploys use the separate, restricted `deploy` user.
SSH accepts keys only, never passwords (section 1, "Lock down SSH"); recheck with `sshd -T` after OS upgrades.

### 8.2 Server files that deploys do not update

A deploy only updates the app checkout (`/srv/lakecolony*/app`) and what it generates (dependencies, migrations,
static files). These files live outside it and must be updated by hand, as root, when their copy in the repository
changes. From your machine, in the repository, after the change is merged:

| Repository file | Copy on the server | After copying |
| --- | --- | --- |
| `deploy/deploy.sh` | `/usr/local/bin/lakecolony-deploy` | `chown root:root` and `chmod 755` it |
| `deploy/lakecolony.service` | `/etc/systemd/system/lakecolony.service` | `systemctl daemon-reload && systemctl restart lakecolony` |
| `deploy/lakecolony-staging.service` | `/etc/systemd/system/lakecolony-staging.service` | `systemctl daemon-reload && systemctl restart lakecolony-staging` |
| `deploy/lakecolony-review.service` | `/etc/systemd/system/lakecolony-review.service` | `systemctl daemon-reload && systemctl restart lakecolony-review` |
| `deploy/Caddyfile` | `/etc/caddy/Caddyfile` (copied as is; it holds the real hostnames) | `caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile && systemctl reload caddy` |
| `deploy/lakecolony*.env.example` | `/etc/lakecolony.env`, `/etc/lakecolony-staging.env`, `/etc/lakecolony-review.env` (hold secrets; add new settings by hand) | restart the matching service |

For the deploy script, the most common case:

```sh
git checkout main && git pull
scp deploy/deploy.sh root@162.243.104.142:/usr/local/bin/lakecolony-deploy
ssh root@162.243.104.142 'chown root:root /usr/local/bin/lakecolony-deploy && chmod 755 /usr/local/bin/lakecolony-deploy'
```

For the Caddyfile, copy it next to the live one, check the differences, then swap it in. If it fails validation,
the old file is kept as `Caddyfile.bak`; copy it back and reload.

```sh
scp deploy/Caddyfile root@162.243.104.142:/etc/caddy/Caddyfile.new
ssh root@162.243.104.142 'diff /etc/caddy/Caddyfile /etc/caddy/Caddyfile.new'
ssh root@162.243.104.142 'cd /etc/caddy && cp Caddyfile Caddyfile.bak && mv Caddyfile.new Caddyfile &&
  caddy validate --config Caddyfile --adapter caddyfile && systemctl reload caddy'
```

Also managed by hand: `/etc/sudoers.d/lakecolony-deploy` and `/home/deploy/.ssh/authorized_keys` (section 7).

### 8.3 DigitalOcean

- **Locked out of SSH?** Use the droplet's **Access → Recovery Console** in the DigitalOcean control panel. It
  works even if `ufw` or SSH is misconfigured, but needs a root password: set one with `passwd` now, while you can
  still log in, or reset it from the same page.
- **Snapshots.** Take one (Droplet → Snapshots) before risky server changes such as OS upgrades or editing sshd,
  sudoers or Caddy. Restoring brings back the whole disk, including the databases, so copy off anything newer first.
- **Automatic backups.** Droplet → Backups enables weekly whole-disk backups for a small extra monthly cost. They
  complement, not replace, the nightly SQLite backups in section 5, which are consistent and more frequent.
- **Firewall.** `ufw` on the droplet allows only SSH, 80 and 443. A DigitalOcean Cloud Firewall is optional; if you
  add one, allow the same three ports or Caddy cannot renew certificates.
- **Monitoring.** DigitalOcean's metrics agent is preinstalled. Its graphs, uptime checks and alerts are under
  **Insights** in the control panel (formerly **Monitoring**); set them up as described in section 9.3.
- **OS updates.** DigitalOcean's Ubuntu image has `unattended-upgrades` enabled, so security updates install
  automatically. Kernel updates need a reboot: if `/var/run/reboot-required` exists, run `reboot` at a quiet time.
  Both sites come back on their own (the services are enabled).
- **Resizing** (Droplet → Resize) keeps the IP address and host key; nothing else needs to change.
- **Rebuilding or replacing the droplet** changes the host key, and a new droplet also gets a new IP. Afterwards:
  repeat sections 1–4 and 7.1–7.4 on the new server; restore the databases from backups; update the GoDaddy `A`
  records; and update the `DEPLOY_HOST` and `DEPLOY_KNOWN_HOSTS` secrets in **all three** GitHub environments. A
  DigitalOcean Reserved IP avoids the DNS and `DEPLOY_HOST` changes if you expect to replace the droplet.

### 8.4 GoDaddy DNS

The app uses three `A` records, all pointing at the droplet: `new` (production), `staging` and `review`. Leave `@`, `www`
(the old site until cut-over), `MX` and any email-related `TXT` records alone. There are no `CAA` records, so Let's
Encrypt (used by Caddy) may issue certificates; if a `CAA` record is ever added, it must allow `letsencrypt.org`.

### 8.5 Later: move production to lakecolonyhoa.com

1. In `/etc/lakecolony.env`, set `DJANGO_ALLOWED_HOSTS=lakecolonyhoa.com,www.lakecolonyhoa.com,new.lakecolonyhoa.com`.
   Keep `lakecolonyhoa.com` first: the deploy health check uses the first host.
2. In `deploy/Caddyfile`, rename the production site to `lakecolonyhoa.com` and add
   `www.lakecolonyhoa.com, new.lakecolonyhoa.com { redir https://lakecolonyhoa.com{uri} permanent }`. Merge that
   change, then install it (section 8.2) in step 4, after DNS has moved.
3. Lower the TTL of `@` in GoDaddy a day ahead, then change the `@` `A` record to the droplet's IP. `www` is a `CNAME`
   to `@`, so it follows. Do not touch `MX`.
4. `systemctl restart lakecolony && systemctl reload caddy`, then watch `journalctl -u caddy` for the new
   certificates. The old site's page URLs (`/photos.html` and others) already redirect.

### 8.6 Rotating a deploy key

Create a new key (section 7.4), replace that target's line in `/home/deploy/.ssh/authorized_keys`, update the
environment's `DEPLOY_SSH_KEY` secret, and run the Deploy workflow by hand to confirm. Do this if a key may have
leaked or someone with access leaves.

## 9. Monitoring and alerts

Three parts, each independent: logs on the server, an email for every unhandled error, and an outside check that
the site is up.

### 9.1 Logs

Everything the app writes goes to the systemd journal: one line per request (from `gunicorn.conf.py`, with the
visitor's IP), Django warnings such as 404s and 403s, and the full traceback of every error. On the server:

```sh
journalctl -u lakecolony -f                       # follow production live (lakecolony-staging for staging)
journalctl -u lakecolony -p err --since today     # errors only
journalctl -u lakecolony --since "2 hours ago" | grep -v '/healthz/'   # recent requests, minus uptime checks
journalctl -u caddy --since today                 # HTTPS certificates and proxy errors
```

Gunicorn finds `gunicorn.conf.py` because the systemd units start it in the app checkout (`WorkingDirectory`). If
you ever run gunicorn from another directory, pass `-c /srv/lakecolony/app/gunicorn.conf.py`, or request lines are
not logged.

Set `DJANGO_LOG_LEVEL=WARNING` in the env file to drop the app's informational lines. The journal caps itself at
10% of the disk; `journalctl --disk-usage` shows its size.

### 9.2 Error alert emails

With `DJANGO_ADMINS` set, Django emails those addresses the traceback and request details of every unhandled error
(500) and every other `ERROR` log line. Two kinds are logged but never emailed: requests with an unknown `Host`
header (bots scanning the IP), and failed `/healthz/` checks, which the uptime monitor (section 9.3) alerts on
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

### 9.3 Health check and uptime alerts

`/healthz/` answers `200 ok` when the app is running and can query its database, and `503` otherwise. The deploy
script checks it after every restart. To be alerted when the site goes down between deploys:

1. In the DigitalOcean control panel, open **Insights → Uptime** and click **Create Uptime Check** (**Create a new
   Uptime Check** if it is your first). Type HTTPS (also tracks certificate expiry), URL
   `https://new.lakecolonyhoa.com/healthz/` (the production host from section 8.1), default regions.
2. On the new check's page, click **Create Uptime Alert** and add **Downtime** and **SSL Cert Expire** alerts (and,
   optionally, **Latency**), sent to your email or Slack.
3. Open **Droplets → `lakecolony-test` → Insights → Create Resource Alert** and add alerts for **disk utilization
   above 80%** and **memory utilization above 90%** over 5 or 10 minutes. A full disk takes the SQLite database, the
   journal and the backups down together. Accounts with the newer **Alerts → Alert Rules → Create rule** page can
   create the same two rules there.

DigitalOcean renames these pages from time to time; if the menus differ, see its
[Uptime](https://docs.digitalocean.com/products/uptime/how-to/create-checks/) and
[resource alert](https://docs.digitalocean.com/products/monitoring/how-to/manage-resource-alerts/) docs.

An outside check also catches what the app cannot report itself: Caddy, DNS, certificates or the droplet being down.
Any other uptime service (UptimeRobot, Better Stack) works the same way with the same URL. Update the URL when
production moves to `lakecolonyhoa.com` (section 8.5).

## Not covered yet

- **Password reset.** Section 9.2's email settings can send mail, but the site has no password-reset pages yet; admins
  reset passwords in Django admin.
- **OS updates on other providers.** Enable unattended security upgrades: `sudo apt install unattended-upgrades`
  (already on for our DigitalOcean droplet; see section 8.3).
