# Lake Colony HOA website

The website for Lake Colony Community Inc., built with Django 5.2 and SQLite and live at <https://new.lakecolonyhoa.com/>. The homepage, calendar and photos are public. Residents create their own accounts with the household code the HOA mails to each home, and active accounts can access the resident portal, shared documents, and discussions.

| Guide | For |
| --- | --- |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Anyone changing the code: workflow, tests, commits and pull requests |
| [AGENTS.md](AGENTS.md) | Coding agents (and a quick checklist for humans) |
| [docs/architecture.md](docs/architecture.md) | How the code fits together: data model, access rules, security |
| [docs/managing-residents.md](docs/managing-residents.md) | Board members managing properties, codes and accounts in admin |
| [docs/deployment.md](docs/deployment.md) | Building a server: install, backups, the deploy pipeline and alerts |
| [docs/operations.md](docs/operations.md) | Running the live site: releases, logs, restores and maintenance |
| [SECURITY.md](SECURITY.md) | Reporting a vulnerability privately |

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

Open [the homepage](http://127.0.0.1:8000/), [the calendar](http://127.0.0.1:8000/calendar/), or [Django admin](http://127.0.0.1:8000/admin/). The database migration seeds the homepage; everything else starts empty, so add events, documents and properties in admin. `fetch_properties` downloads real addresses from Cobb County and needs internet access.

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
- `just backup` — back up the database and private documents (see [docs/deployment.md](docs/deployment.md))
- `just hooks` — install [prek](https://prek.j178.dev/) git hooks for linting and [Conventional Commits](https://www.conventionalcommits.org/) (install `prek` first, e.g. `brew install prek` or `uv tool install prek`)

Without `just`, you can run `DJANGO_DEBUG=1 python manage.py test` (with `$env:DJANGO_DEBUG = "1"` on Windows PowerShell) and `ruff check .` directly with `.venv` active. Run one test module with `DJANGO_DEBUG=1 python manage.py test community.test_throttle`.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow (branch names, tests, Conventional Commits, pull requests and the review site) and [docs/architecture.md](docs/architecture.md) for an overview of the code. Report security problems privately as described in [SECURITY.md](SECURITY.md).

## License

The source code is available under the [MIT License](LICENSE), copyright Lake Colony Community Inc. Photographs, images and HOA content are not covered; see the note at the end of the license.

## Deployment

The site runs on one DigitalOcean server with gunicorn behind Caddy. Merging to `main` deploys to staging, then to production after a maintainer approves. See [docs/operations.md](docs/operations.md) for releasing, logs, restores and maintenance, and [docs/deployment.md](docs/deployment.md) to set up a server from scratch.

## Manage the site

Board members manage the site in Django admin. For properties, household codes, resident accounts and move-outs, see [docs/managing-residents.md](docs/managing-residents.md); the same guide appears in admin as **How to manage residents** on the Properties and Users pages. The rest of admin:

| In Django admin | How to use it |
| --- | --- |
| Homepage | Open the existing entry and edit the heading, introduction, neighborhood information, reminders, or contact details. |
| Events | Enter a date, optional Eastern time, location, and description. Select **Is published** to show the event on the public calendar and, when upcoming, on the homepage. |
| Documents | Upload a supported file (PDF, Word, Excel, PowerPoint, text or CSV), add a title and optional description, and select **Is published** to share it with residents. Clear **Is published** to withdraw access immediately. |
| Topics and replies | Hide items to remove them from the portal, restore them if needed, or lock a topic to close replies. |

The homepage photo carousel uses photos from the previous site; they're listed in `HOMEPAGE_SLIDES` in `community/views.py`, with the image files in `community/static/community/carousel/`. The seeded neighborhood information is based on the [previous public homepage](https://www.lakecolonyhoa.com/). Accounts, files, discussions and calendar dates from the previous site were not imported.
