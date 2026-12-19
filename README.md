# Lake Colony HOA website

A Django 5.2 scaffold for Lake Colony Community Inc. The homepage and calendar are public. Residents create their own accounts with the household code the HOA mails to each home, and active accounts can access the resident portal, shared documents, and discussions.

## Run locally

Requires Python 3.10 or newer. From the project directory on macOS or Linux:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export DJANGO_DEBUG=1
mkdir -p var
python manage.py migrate
python manage.py createsuperuser
python manage.py fetch_properties properties.csv  # optional: get neighborhood addresses from Cobb County
python manage.py import_properties properties.csv  # and load them
python manage.py runserver
```

On Windows PowerShell, activate with `.\.venv\Scripts\Activate.ps1` and set `$env:DJANGO_DEBUG = "1"`.

Open [the homepage](http://127.0.0.1:8000/), [the calendar](http://127.0.0.1:8000/calendar/), or [Django admin](http://127.0.0.1:8000/admin/). The database migration seeds the homepage.

## Development

Install development tooling (Ruff) alongside the app dependencies:

```sh
python -m pip install -r requirements-dev.txt
```

Common tasks are defined in the `justfile` (requires [just](https://just.systems/)):

- `just lint` — check Python/Django lint rules, docstrings, and formatting with Ruff
- `just format` — auto-fix lint issues and format Python files
- `just test` — run `python manage.py test` with `DJANGO_DEBUG=1`
- `just check` — run both `lint` and `test`
- `just hooks` — install [prek](https://prek.j178.dev/) git hooks for linting and [Conventional Commits](https://www.conventionalcommits.org/) (install `prek` first, e.g. `brew install prek` or `uv tool install prek`)

Without `just`, you can run `DJANGO_DEBUG=1 python manage.py test` (with `$env:DJANGO_DEBUG = "1"` on Windows PowerShell) and `ruff check .` directly with `.venv` active.

## Deployment

See [docs/deployment.md](docs/deployment.md) for running on a VPS with gunicorn, Caddy, and SQLite backups.

## Manage the site

For properties, household codes, resident accounts and move-outs, see the board's guide, [docs/managing-residents.md](docs/managing-residents.md). The same guide appears in Django admin as **How to manage residents** on the Properties and Users pages.

| In Django admin | How to use it |
| --- | --- |
| Homepage | Open the existing entry and edit the heading, introduction, neighborhood information, reminders, or contact details. |
| Events | Enter a date, optional Eastern time, location, and description. Select **Is published** to show the event on the public calendar and, when upcoming, on the homepage. |
| Properties | The homes in Lake Colony, each with a household code. Print signup letters, issue new codes, and use **Move out** when a home changes hands. Load addresses from Cobb County's parcel records with **Check county records**, which shows what would change before importing. From the command line, `python manage.py fetch_properties <csv>` writes the county's list as a CSV and `python manage.py import_properties <csv>` loads one (columns `house_number`, `street`, and optional `lot`, `parcel_id`, `notes`). |
| Users | Residents create their own accounts at `/signup/` with their address, household code and email address, and each account is linked to its home. You can still create an account in admin and link it to a property in its **Resident** section. For forgotten passwords, reset the password in admin. Clear **Active** to revoke access. Usernames appear alongside discussion posts. |
| Documents | Upload a supported file, add a title and optional description, and select **Is published** to share it with residents. Clear **Is published** to withdraw access immediately. |
| Topics and replies | Hide items to remove them from the portal, restore them if needed, or lock a topic to close replies. |

The hero photograph is an illustration. The seeded neighborhood information is based on the [existing public homepage](https://www.lakecolonyhoa.com/).

The legacy calendar feed contained dates through May 2025, so the new calendar starts empty. Publish current dates in admin. Legacy accounts, files, and discussions are not imported. [Legacy calendar](https://www.lakecolonyhoa.com/calendar-of-events.html)

## Hosting notes

Use a production WSGI server with `lakecolony.wsgi:application` behind HTTPS. Set a strong `DJANGO_SECRET_KEY`, set `DJANGO_ALLOWED_HOSTS` to the site's comma-separated hostnames, and keep `DJANGO_DEBUG` unset. Set `DJANGO_DATA_DIR` to an existing persistent directory writable by the app if you need a location other than `var/`. Run `python manage.py migrate` and `python manage.py collectstatic` in the production environment. If a reverse proxy terminates TLS, configure the WSGI stack to convey the HTTPS scheme before enabling traffic.

Serve `var/static/` at `/static/` when using the default directory. Keep the SQLite database and `var/private-documents/` out of publicly served paths and back them up together. Downloads go through Django's access checks. Unpublishing or replacing a file revokes its download link, and old uploads can still exist on disk or in backups. Configure login rate limiting and run `python manage.py check --deploy` against the selected hosting setup before launch.
