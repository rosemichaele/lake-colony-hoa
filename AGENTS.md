# AGENTS.md

Guidance for coding agents working in the Lake Colony HOA Django repository.

## Project Overview

A Django 5.2 + SQLite web application for Lake Colony Community Inc.:

- `lakecolony/`: Django project configuration (`settings.py`, `urls.py`, `wsgi.py`).
- `community/`: Single Django app covering the public homepage and calendar, resident portal, private document downloads, and resident discussions.
- `var/`: Local runtime data (`db.sqlite3`, `static/`, `private-documents/`). Gitignored; never commit files from `var/`.

## Quick Reference

| Command | Description |
| --- | --- |
| `just lint` | Run Ruff lint and format checks |
| `just format` | Auto-fix Ruff lint issues and format Python files |
| `just test` | Run the Django test suite (`DJANGO_DEBUG=1`) |
| `just check` | Run all local validation (`lint` + `test`) |
| `just hooks` | Install `prek` pre-commit and commit-msg hooks |
| `prek` | Run hooks on staged files |
| `prek run --all-files` | Run hooks across the full repository |

## Code & Django Standards

- **Formatting & Linting**: Follow the Ruff configuration in `pyproject.toml` (Python 3.10+, Django `DJ` rules, import sorting, 120-char line length).
- **Docstrings**: Every Python function and method must include a concise, descriptive Google-style docstring (enforced by Ruff `D` rules). Django-generated migrations under `*/migrations/` are excluded from Ruff; do not hand-edit them.
- **Settings & Secrets**: Keep `lakecolony/settings.py` environment-driven (`DJANGO_DEBUG`, `DJANGO_SECRET_KEY`, `DJANGO_DATA_DIR`, `DJANGO_ALLOWED_HOSTS`). Never hardcode secrets or relax production security defaults (`SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`).
- **Models & Migrations**: Generate and review Django migrations (`python manage.py makemigrations`) whenever changing `community/models.py`.
- **Deployment**: `docs/deployment.md` covers the DigitalOcean server and GitHub Actions deploys. Deploys update only the app checkout; changes to `deploy/deploy.sh`, the systemd units, the Caddyfile or env examples must also be applied on the server by hand (section 8.2). Call this out in PR descriptions when you change them.
- **Private Documents**: Keep resident documents in `PRIVATE_DOCUMENT_ROOT` behind Django view access checks (`download_document`, `admin_document_file`), never under public static paths.

## Testing

- Add or update tests in `community/tests.py` when changing views, models, permissions, or admin behavior.
- Run `just check` before committing.

## Git & Commits

- Work on a dedicated branch rather than committing directly to `main`.
- Follow **[Conventional Commits](https://www.conventionalcommits.org/)**:

```text
<type>(<optional-scope>): <subject>
```

Allowed types: `feat`, `fix`, `docs`, `refactor`, `style`, `test`, `chore`, `perf`, `ci`, `build`.

- `prek` hooks automatically enforce Ruff linting/formatting on `pre-commit` and Conventional Commits on `commit-msg`.
