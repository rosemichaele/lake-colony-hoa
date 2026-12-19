## What and why

<!-- What does this change do, and why? Link the issue it closes, e.g. "Closes #12". -->

## How to check it

<!-- Steps a reviewer can follow on their machine or the review site. Screenshots help for visible changes. -->

## Checklist

- [ ] `just check` passes (lint and tests)
- [ ] Tests added or updated, including refused cases for anything behind a login or permission
- [ ] Model changes: migration generated with a descriptive name and reviewed (or no model changes)
- [ ] No inline JavaScript, `on*=` attributes or third-party scripts (the Content-Security-Policy blocks them)
- [ ] Docs updated where behavior changed: `docs/managing-residents.md` (board), `docs/deployment.md` (server setup),
      `docs/operations.md` (running the site), `docs/architecture.md` (structure), `README.md`
- [ ] Visible change: ask a maintainer to add the `deploy-review` label to preview it on the review site

## Server changes

- [ ] This changes files in `deploy/` (deploy script, systemd units, Caddyfile or env examples), which a maintainer
      must apply on the server by hand after merging (`docs/operations.md`, section 3). Describe what to apply:

<!-- e.g. "Add DJANGO_FOO=... to /etc/lakecolony.env and restart lakecolony." Delete this section if not needed. -->
