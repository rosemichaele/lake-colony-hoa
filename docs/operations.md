# Running the site

Day-to-day operation of the live Lake Colony site: what runs where, releasing changes, logs, backups and server
maintenance. To build a server from scratch, see [deployment.md](deployment.md).

| I need to... | Go to |
| --- | --- |
| Release a merged change to production | [Releases](#2-releasing-changes) |
| Preview a pull request | [Review site](#2-releasing-changes) |
| Find out why a deploy failed or was rolled back | [How a deploy works](#how-a-deploy-works), then [logs](#4-logs-and-sign-in-lockouts) |
| Apply a change to `deploy/` on the server | [Section 3](#3-server-files-that-deploys-do-not-update) |
| Unlock someone who failed to sign in too often | [Section 4](#4-logs-and-sign-in-lockouts) |
| Restore from a backup | [Section 5](#5-backups-and-restores) |
| Reboot, resize, snapshot or replace the server | [Section 6](#6-server-maintenance) |
| Replace a leaked deploy key | [Rotating a deploy key](#rotating-a-deploy-key) |

## 1. Our hosting: DigitalOcean and GoDaddy DNS

### Current setup

| What | Where |
| --- | --- |
| Server | DigitalOcean droplet `lakecolony-test`, Ubuntu 24.04 LTS, Basic 1 GB, public IPv4 `162.243.104.142` |
| Production | https://new.lakecolonyhoa.com/ (`/srv/lakecolony`, `lakecolony.service`, port 8000) |
| Staging | https://staging.lakecolonyhoa.com/ (`/srv/lakecolony-staging`, `lakecolony-staging.service`, port 8001) |
| Review | https://review.lakecolonyhoa.com/ (`/srv/lakecolony-review`, `lakecolony-review.service`, port 8002) |
| Domain and DNS | GoDaddy (nameservers `ns13`/`ns14.domaincontrol.com`) |
| Old site | `lakecolonyhoa.com` and `www` still point at the old host; not served by this app yet |
| Email | GoDaddy email (`MX` records); unrelated to this app |
| Deploy secrets | GitHub environments `production`, `staging` and `review` ([deployment.md, section 6.5](deployment.md#65-github-environments-and-secrets-on-your-machine)) |

SSH in as `root` with your own key: `ssh root@162.243.104.142`. Deploys use the separate, restricted `deploy` user.

### GoDaddy DNS

The app uses three `A` records, all pointing at the droplet: `new` (production), `staging` and `review`. Leave `@`,
`www` (the old site until cut-over), `MX` and any email-related `TXT` records alone. There are no `CAA` records, so Let's
Encrypt (used by Caddy) may issue certificates; if a `CAA` record is ever added, it must allow `letsencrypt.org`.

## 2. Releasing changes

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

### How a deploy works

The workflow sends only a commit SHA over SSH. On the server, `deploy/deploy.sh` (installed as
`/usr/local/bin/lakecolony-deploy`) fetches the repository's branches from GitHub, refuses commits that are not on
`main` (production and staging) or not on one of this repository's branches (review), backs up if a backups
directory exists (production and staging),
checks the commit out, installs dependencies, runs `migrate` and `collectstatic`, restarts the service and
health-checks the site. If any of those steps fails, including the health check, it rolls back: it checks the
previous commit out again and redeploys it. If the failed release applied any migrations, it first restores the
database from the backup it just took (anything written in the minute or two since that backup is lost) and puts back
the documents from that backup's `private-documents.tar.gz`, so documents deleted or replaced since then are not left
missing. Uploads made since the backup stay on disk but are not in the restored database; `delete_orphaned_documents`
removes them. A release with no new migrations keeps the database and documents as they are. The deploy still fails,
so the GitHub Actions run shows red, and the log says whether the rollback worked. Without a backups directory it rolls back
the code only, and the database keeps any migrations the failed release applied. The review site is never rolled
back: a failed review deploy leaves it down until the branch is fixed and deploys again. Each target has its own SSH
key, and each key can only run the deploy script for its own target, so neither the staging nor the review key can
deploy to production. Staging and review each run as their own user, which cannot read the production database,
documents or env file.

The first deploy turns an existing app directory into a git checkout if it is not one already (for example, if it
was copied rather than cloned) and creates the virtualenv if it is missing.

### Deploying by hand

Once automatic deploys are set up ([deployment.md, section 6](deployment.md#6-automatic-deploys-github-actions)),
merging to `main` deploys automatically. To deploy by hand, run the same script on the server with the full SHA of a commit on `main` (it backs up first if `/srv/lakecolony/backups` exists):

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

## 3. Server files that deploys do not update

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

Also managed by hand: `/etc/sudoers.d/lakecolony-deploy` and `/home/deploy/.ssh/authorized_keys`
([deployment.md, section 6](deployment.md#6-automatic-deploys-github-actions)).

## 4. Logs and sign-in lockouts

**Someone is locked out of signing in.** After 10 failed attempts for one username, or 50 from one IP address,
sign-in is refused for 15 minutes on both `/login/` and `/admin/` (`community/throttle.py`). To unlock early, clear
all counts (nothing else is stored there): `sudo -u lakecolony rm -rf /srv/lakecolony/var/cache`.

**Reading the logs.** Everything the app writes goes to the systemd journal: one line per request (from `gunicorn.conf.py`, with the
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

## 5. Backups and restores

Nightly backups go to `/srv/lakecolony/backups/<stamp>/` (set up in
[deployment.md, section 5](deployment.md#5-backups)). To restore one, and to test that restores work:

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

## 6. Server maintenance

### DigitalOcean

- **Locked out of SSH?** Use the droplet's **Access → Recovery Console** in the DigitalOcean control panel. It
  works even if `ufw` or SSH is misconfigured, but needs a root password: set one with `passwd` now, while you can
  still log in, or reset it from the same page.
- **Snapshots.** Take one (Droplet → Snapshots) before risky server changes such as OS upgrades or editing sshd,
  sudoers or Caddy. Restoring brings back the whole disk, including the databases, so copy off anything newer first.
- **Automatic backups.** Droplet → Backups enables weekly whole-disk backups for a small extra monthly cost. They
  complement, not replace, the nightly SQLite backups ([deployment.md, section 5](deployment.md#5-backups)), which
  are consistent and more frequent.
- **Firewall.** `ufw` on the droplet allows only SSH, 80 and 443. A DigitalOcean Cloud Firewall is optional; if you
  add one, allow the same three ports or Caddy cannot renew certificates.
- **Monitoring.** DigitalOcean's metrics agent is preinstalled. Its graphs, uptime checks and alerts are under
  **Insights** in the control panel (formerly **Monitoring**); set them up as described in
  [deployment.md, section 7.2](deployment.md#72-health-check-and-uptime-alerts).
- **OS updates.** DigitalOcean's Ubuntu image has `unattended-upgrades` enabled, so security updates install
  automatically. Kernel updates need a reboot: if `/var/run/reboot-required` exists, run `reboot` at a quiet time.
  Both sites come back on their own (the services are enabled).
- **Resizing** (Droplet → Resize) keeps the IP address and host key; nothing else needs to change.
- **Rebuilding or replacing the droplet** changes the host key, and a new droplet also gets a new IP. Afterwards:
  repeat [deployment.md](deployment.md) sections 1–5 and 6.1–6.4 on the new server; restore the databases from
  backups (section 5); update the GoDaddy `A` records; and update the `DEPLOY_HOST` and `DEPLOY_KNOWN_HOSTS` secrets in **all three** GitHub environments. A
  DigitalOcean Reserved IP avoids the DNS and `DEPLOY_HOST` changes if you expect to replace the droplet.

### Rotating a deploy key

Create a new key ([deployment.md, section 6.4](deployment.md#64-deploy-keys-on-your-machine)), replace that
target's line in `/home/deploy/.ssh/authorized_keys`, update the environment's `DEPLOY_SSH_KEY` secret, and run the Deploy workflow by hand to confirm. Do this if a key may have
leaked or someone with access leaves.

## 7. Later: move production to lakecolonyhoa.com

1. In `/etc/lakecolony.env`, set `DJANGO_ALLOWED_HOSTS=lakecolonyhoa.com,www.lakecolonyhoa.com,new.lakecolonyhoa.com`.
   Keep `lakecolonyhoa.com` first: the deploy health check uses the first host.
2. In `deploy/Caddyfile`, rename the production site to `lakecolonyhoa.com` and add
   `www.lakecolonyhoa.com, new.lakecolonyhoa.com { redir https://lakecolonyhoa.com{uri} permanent }`. Merge that
   change, then install it (section 3) in step 4, after DNS has moved.
3. Lower the TTL of `@` in GoDaddy a day ahead, then change the `@` `A` record to the droplet's IP. `www` is a `CNAME`
   to `@`, so it follows. Do not touch `MX`.
4. `systemctl restart lakecolony && systemctl reload caddy`, then watch `journalctl -u caddy` for the new
   certificates. The old site's page URLs (`/photos.html` and others) already redirect.
