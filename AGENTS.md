# AGENTS.md

Guidance for coding agents working in the Lake Colony HOA Django repository. Human contributors: start with
[CONTRIBUTING.md](CONTRIBUTING.md), which covers the same rules with more background.

## Project Overview

A Django 5.2 + SQLite site for Lake Colony Community Inc., live at https://new.lakecolonyhoa.com/. Read
[docs/architecture.md](docs/architecture.md) before changing models, access checks or security settings.

- `lakecolony/`: Django project configuration (`settings.py`, `urls.py`, `wsgi.py`). All URLs live in `urls.py`.
- `community/`: The single Django app.
  - Public pages: homepage, calendar, photos (`views.py`).
  - Resident portal: signup with a household code, documents, discussions (`views.py`, `forms.py`).
  - Properties, residents and household codes (`models.py`, `admin.py`).
  - Cobb County parcel import (`county.py`, `property_import.py`, `management/commands/`).
  - Sign-in throttling (`throttle.py`), Content-Security-Policy (`middleware.py`), private file storage and cleanup
    (`storage.py`, `signals.py`).
- `docs/`: `architecture.md` (how the code fits together), `deployment.md` (building a server and the deploy
  pipeline), `operations.md` (releasing, logs, restores and maintenance on the live site), `managing-residents.md` (the board's guide, also rendered inside Django admin).
- `deploy/`: Server files (deploy script, systemd units, Caddyfile, env examples). Not updated by deploys; see below.
- `var/`: Local runtime data (`db.sqlite3`, `static/`, `private-documents/`, `cache/`). Gitignored; never commit it.

## Quick Reference

| Command | Description |
| --- | --- |
| `just lint` | Run Ruff lint and format checks |
| `just format` | Auto-fix Ruff lint issues and format Python files |
| `just test` | Run the Django test suite (`DJANGO_DEBUG=1`) |
| `just check` | Run all local validation (`lint` + `test`) |
| `just hooks` | Install `prek` pre-commit and commit-msg hooks |
| `DJANGO_DEBUG=1 python manage.py test community.test_throttle` | Run one test module (or `module.Class.test_name`) |
| `DJANGO_DEBUG=1 python manage.py makemigrations --check --dry-run` | Confirm no model change is missing a migration |
| `prek run --all-files` | Run hooks across the full repository |

Without `just`, use the commands in the `justfile` directly with `.venv` active.

## Code & Django Standards

- **Formatting & Linting**: Follow the Ruff configuration in `pyproject.toml` (Python 3.10+, Django `DJ` rules,
  import sorting, 120-char line length).
- **Docstrings**: Every Python function and method needs a concise Google-style docstring (Ruff `D` rules). Test
  methods are exempt. Migrations under `*/migrations/` are excluded from Ruff; do not hand-edit them.
- **Settings & Secrets**: Keep `lakecolony/settings.py` environment-driven (`DJANGO_*` variables). Never hardcode
  secrets or relax production security defaults (`SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`,
  `CSRF_COOKIE_SECURE`, HSTS). A new setting read from the environment needs a line in the matching
  `deploy/*.env.example` files and in `docs/deployment.md`.
- **Models & Migrations**: Run `python manage.py makemigrations --name <what_changed>` whenever you change
  `community/models.py`, and review the result. Check the highest existing number first: there are already two
  `0003_*` migrations, so a new one is `0004_*`. Data migrations must be reversible or say why not.
- **Templates & JavaScript**: The Content-Security-Policy (`community/middleware.py`) allows scripts only from the
  site itself. Never add inline `<script>` blocks, `on*=` handler attributes, `javascript:` URLs or third-party
  scripts, fonts or embeds: they fail silently in the browser and no test catches it. Put JavaScript in
  `community/static/community/*.js` and load it with `{% static %}`. Inline `style` attributes are allowed.
- **Tunable limits** live in named constants, not literals: `MAX_ACCOUNTS_PER_PROPERTY` and `SIGNUP_CODE_LENGTH`
  (`models.py`), `REPLIES_PER_PAGE` (`views.py`), and the `DISCUSSION_*_PER_HOUR` and `LOGIN_*` settings.
- **Private Documents**: Keep resident documents in `PRIVATE_DOCUMENT_ROOT` behind Django view access checks
  (`download_document`, `admin_document_file`), never under public static paths.
- **Network access**: Only `community/county.py` calls an outside service (Cobb County GIS). Tests must mock it
  (`community.county.urlopen` or `community.county.fetch_parcels`); the suite never touches the network.

## Testing

- Add or update tests whenever you change views, models, forms, permissions, admin behavior or management commands.
- Tests are split by feature: `community/test_<feature>.py` (for example `test_throttle.py`,
  `test_county_import.py`). Put a new feature's tests in a new `test_<feature>.py` file. Extend `community/tests.py`
  only for the older areas it already covers.
- Test access rules from both sides: the allowed user succeeds, and anonymous, inactive or other users are refused.

## Definition of Done

A change is ready for review when:

1. `just check` passes and `makemigrations --check --dry-run` reports no changes.
2. New behavior has tests, including the refused cases for anything behind a login or permission.
3. Docs match the code:
   - Anything a board member does differently in admin → `docs/managing-residents.md` (shown inside admin, so write
     for non-technical readers).
   - New settings, env variables or server setup steps → `docs/deployment.md`; changes to how releases, logs,
     backups or maintenance work → `docs/operations.md`.
   - New modules, models or access rules → `docs/architecture.md` and the overview above.
4. The PR description follows `.github/pull_request_template.md`, including the server-files checkbox.

## Ask a Human First

Propose changes to these in the PR description or ask before making them; don't change their behavior on your own
initiative while working on something else:

- `deploy/` and `.github/workflows/` (deploys to the live server; changes to `deploy/` also need manual server steps,
  `docs/operations.md` section 3; call this out in the PR description).
- Authentication and access: `throttle.py`, signup and household-code logic, `@login_required` /
  `@permission_required` on views, document access checks.
- Security settings and the Content-Security-Policy.
- Migrations that delete or rewrite existing data.
- Adding a dependency (`requirements*.txt`).

## Git & Commits

- Never commit directly to `main`. Name branches `<type>/<short-topic>` using the commit types below, e.g.
  `feat/event-reminders`, `fix/signup-code-dashes`, `docs/contributor-guides`. If your tooling assigns a branch name,
  prefer a descriptive name in this form when you are allowed to choose.
- Follow **[Conventional Commits](https://www.conventionalcommits.org/)**:

```text
<type>(<optional-scope>): <subject>
```

Allowed types: `feat`, `fix`, `docs`, `refactor`, `style`, `test`, `chore`, `perf`, `ci`, `build`. Common scopes:
`properties`, `signup`, `discussions`, `documents`, `calendar`, `admin`, `deploy`, `ci`.

- `prek` hooks enforce Ruff linting/formatting on `pre-commit` and Conventional Commits on `commit-msg`.
- Keep pull requests to one topic. Pull requests are usually merged with a merge commit, so every commit on the branch lands on
  `main`: each one should follow the convention and leave the tests passing.
