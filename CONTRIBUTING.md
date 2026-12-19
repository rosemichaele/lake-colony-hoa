# Contributing

Thanks for helping with the Lake Colony HOA website. This is a small volunteer-run Django site for our
neighborhood, so changes should be easy for the next volunteer to understand and maintain.

Coding agents follow [AGENTS.md](AGENTS.md); it holds the same rules in a checklist form, and humans may find it a
handy summary too.

## Before you start

- **License.** The code is [MIT licensed](LICENSE). By contributing, you agree that your contribution is licensed
  under the same terms. Photos and HOA content aren't covered by the license
  ([NOTICE](NOTICE)); don't add any you don't have the rights to share.

- **Read [docs/architecture.md](docs/architecture.md)** for how the code fits together: the data model, who can see
  what, and the security layers.
- **Open or find an issue first** for anything bigger than a small fix, so we can agree on the approach before you
  build it. Board members can use the "Board request" form to ask for a change without writing code.
- **Security problems** go through [SECURITY.md](SECURITY.md), not a public issue.

## Set up

Follow [Run locally](README.md#run-locally) in the README, then install the development tools and git hooks:

```sh
python -m pip install -r requirements-dev.txt
just hooks   # needs prek: `brew install prek` or `uv tool install prek`
```

`just` is optional: every recipe in the `justfile` is a short command you can run by hand.

The local database starts with only the seeded homepage. Create content in [Django admin](http://127.0.0.1:8000/admin/)
with your superuser, or load real addresses with `fetch_properties` and `import_properties` (see the README).

## Make your change

1. **Branch from `main`** with a name of the form `<type>/<short-topic>`, using the commit types below. For example
   `feat/event-reminders`, `fix/signup-code-dashes` or `docs/contributor-guides`. Never commit to `main` directly.
2. **Write tests.** Any change to views, models, forms, permissions, admin or management commands needs tests. New
   features get their own `community/test_<feature>.py`; for anything behind a login, test that the wrong people are
   refused as well as that the right people get in.
3. **Update the docs that describe what you changed:**
   - [docs/managing-residents.md](docs/managing-residents.md) when board members do anything differently in admin.
     It is shown inside admin, so write it for non-technical readers.
   - [docs/deployment.md](docs/deployment.md) for new settings, environment variables or server setup steps, and
     [docs/operations.md](docs/operations.md) for changes to how releases, logs, backups or maintenance work.
   - [docs/architecture.md](docs/architecture.md) for new models, modules or access rules.
4. **Run the checks:** `just check` (lint and tests). If you changed `community/models.py`, run
   `DJANGO_DEBUG=1 python manage.py makemigrations --name <what_changed>`, review the migration and commit it.

### Things that are easy to get wrong

- **No inline JavaScript.** The site's Content-Security-Policy blocks inline `<script>` tags, `onclick=`-style
  attributes and third-party scripts or fonts. Put JavaScript in `community/static/community/`. Nothing fails in the
  tests; the browser just ignores it.
- **Resident documents stay private.** They are stored outside the static files and only served through Django views
  that check access. Don't add another way to reach them.
- **Production security settings stay on.** Don't hardcode secrets or weaken the HTTPS, cookie or HSTS settings in
  `lakecolony/settings.py`; configuration comes from `DJANGO_*` environment variables.
- **The county import is mocked in tests.** Don't let tests call Cobb County's servers.

## Commit messages

We use [Conventional Commits](https://www.conventionalcommits.org/), checked by the `commit-msg` hook:

```text
<type>(<optional-scope>): <subject>

feat(signup): let residents choose their street from a list
fix(documents): return 404 for unpublished files
docs(deployment): explain how to rotate the deploy key
```

Types: `feat`, `fix`, `docs`, `refactor`, `style`, `test`, `chore`, `perf`, `ci`, `build`.

Pull requests are usually merged with a merge commit, so each commit on your branch ends up on `main`. Keep them tidy and
passing.

## Open a pull request

- Fill in the pull request template. Keep each pull request to one topic.
- CI runs the linter and tests on every pull request.
- **Preview your change.** For changes people will see, a maintainer can add the `deploy-review` label to deploy your
  branch to https://review.lakecolonyhoa.com/ (rebuilt from an empty database on every deploy; sign-in details are
  shared privately). Pull requests from forks never deploy.
- `main` is protected. A pull request can merge only when:
  - the `check` CI job passes on a branch that is up to date with `main`;
  - the code owner in [.github/CODEOWNERS](.github/CODEOWNERS) has approved it, after its latest push. Pushing new
    commits dismisses earlier approvals.

## After merging

Merging to `main` deploys to https://staging.lakecolonyhoa.com/ straight away. Production deploys once a maintainer
has checked staging and approved the deploy. See [docs/operations.md](docs/operations.md#2-releasing-changes).

Deploys only update the app itself. If your change touched anything in `deploy/` (the deploy script, systemd units,
Caddyfile or env examples), say so in the pull request: a maintainer also has to apply it on the server by hand
([operations.md, section 3](docs/operations.md#3-server-files-that-deploys-do-not-update)).
