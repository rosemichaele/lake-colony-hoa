# Architecture

How the Lake Colony site fits together. For setup see the [README](../README.md), for servers and deploys see
[deployment.md](deployment.md) and [operations.md](operations.md), and for what board members do in admin see
[managing-residents.md](managing-residents.md).

## The big picture

One Django project (`lakecolony/`) with one app (`community/`), one SQLite database and one server. There is no
JavaScript framework, task queue or external API apart from an on-demand fetch from Cobb County's parcel service.

```text
Browser ──HTTPS──▶ Caddy ──┬── /static/*  ──▶ files in $DJANGO_DATA_DIR/static/
                           └── everything else ──▶ gunicorn (127.0.0.1) ──▶ Django ──▶ SQLite + private-documents/
```

Runtime data all lives under `DJANGO_DATA_DIR` (`var/` locally):

| Path | Contents |
| --- | --- |
| `db.sqlite3` | Everything in the models below, plus Django's users and sessions |
| `private-documents/` | Uploaded resident documents (never served by Caddy) |
| `static/` | `collectstatic` output |
| `cache/` | File-based cache, used only for sign-in failure counts |

## Who can see what

| Area | URLs | Who | Enforced by |
| --- | --- | --- | --- |
| Public pages | `/`, `/calendar/`, `/photos/`, `/privacy-and-guidelines/`, `/healthz/` | Anyone | Only published `Event`s are listed |
| Sign up | `/signup/` | Anyone with an active property's household code | `ResidentSignupForm` |
| Resident portal | `/residents/...` | Signed-in, active accounts | `@login_required` (Django refuses inactive users) |
| Document downloads | `/residents/documents/<pk>/download/` | Signed-in users, published documents only | `download_document` |
| Admin file view | `/staff-document/<name>/` | Any signed-in user with `community.view_document`, including unpublished documents (see below) | `admin_document_file` |
| Admin | `/admin/` | Staff | Django admin permissions |

`admin_document_file` is how admin links to uploaded files. It checks only the `community.view_document` permission,
not `is_staff`, and lives outside `/admin/`. Normally only staff have that permission, but granting it to a
non-staff account lets that account download every document, published or not, so treat it as a staff-level
permission.

Old URLs from the previous site (`index.html`, `calendar-of-events.html`, …) redirect to their new pages in
`lakecolony/urls.py`.

## Data model

```text
User (django.contrib.auth) 1──1 Resident *──1 Property
User 1──* Topic 1──* Reply          (author; SET_NULL if the user is deleted)
HomePage (single row)   Event   Document
```

- **Property**: one home. Holds the address, lot, Cobb County `parcel_id` and an 8-character `signup_code`
  (unambiguous alphabet, stored uppercase without the dash). `normalize()` runs on `save()` and `clean()`, so
  addresses and codes are always stored in one form. Inactive properties can't be used to sign up.
- **Resident**: links a `User` to a `Property` with a role (owner, tenant, household member). `moved_out_at` keeps the
  history after a move-out. `Resident.objects.current()` means "still lives there and account is active", which is
  what the 6-account limit (`MAX_ACCOUNTS_PER_PROPERTY`) counts.
- **HomePage**: the single editable homepage row, seeded by migration `0002_seed_homepage`.
- **Event**: calendar entries; only `is_published` ones are public.
- **Document**: uploaded files in `PrivateDocumentStorage`. Only `is_published` ones are listed to residents.
- **Topic / Reply**: resident discussions. Staff can hide either or lock a topic. Authors can edit or delete their
  own posts; posting is rate-limited per hour (`DISCUSSION_TOPICS_PER_HOUR`, `DISCUSSION_REPLIES_PER_HOUR`).

## Key flows

**Signup.** `ResidentSignupForm` (`forms.py`) looks up the property by street and house number, checks the
normalized household code, the property's active flag, the account limit and that the email isn't already in use,
then creates the `User` and its `Resident` together. The code is only checked at signup; changing it never affects
existing accounts. Two rules to preserve when changing it:

- The form must not reveal which addresses or emails exist: a wrong address and a wrong code give the same message,
  codes are compared in constant time, and the email check only runs once the address and code match.
- `save()` repeats every check inside one transaction, so a concurrent signup or code change can't slip past them.

**Move out and new codes.** Admin actions on `PropertyAdmin` (`admin.py`) mark residents moved out, deactivate their
accounts (never staff accounts), issue a new code and render printable signup letters.

**County import.** `county.py` fetches Lake Colony's parcels from the Cobb County GIS service and turns them into
rows. `property_import.py` compares rows with the properties on file (`plan_import`) and applies the selected changes.
The admin "Check county records" page and the `fetch_properties` / `import_properties` commands both use these two
modules. Tests mock the network call.

**Documents.** Files are stored under random names (`document_upload_path`) with private permissions and are only
ever returned through `document_response` in `views.py`. Signals in `signals.py` delete a file after its `Document` is
deleted or its file replaced, once the transaction commits. `delete_orphaned_documents` cleans up files left over
from before that existed.

**Sign-in throttling.** `throttle.py` counts failed sign-ins per username and per client IP (from Caddy's
`X-Forwarded-For`) and refuses sign-in for `LOGIN_LOCKOUT_SECONDS` once a limit is hit. It's wired in through
`AUTHENTICATION_BACKENDS` and the login forms used by `/login/` and `/admin/`.

**Board guide in admin.** The "How to manage residents" admin page renders `docs/managing-residents.md` with
Markdown, so that file is user-facing: edits to it appear in admin after the next deploy.

## Security layers

- Production refuses to start without a strong `DJANGO_SECRET_KEY`; HTTPS redirect, secure cookies and HSTS are on
  whenever `DJANGO_DEBUG` is unset.
- `middleware.py` sets a strict Content-Security-Policy: scripts, styles, images and form targets from the site's own
  origin only, with two exceptions: inline styles (`style-src 'unsafe-inline'`, needed by Django admin) and `data:`
  images. Inline scripts are blocked.
- gunicorn listens on localhost only, so the forwarded-proto and forwarded-for headers can be trusted.
- Uploaded files and the database are readable only by the app's own user on the server.

## Tests

`community/tests.py` covers the original features; newer features each have a `community/test_<feature>.py` module.
`DJANGO_DEBUG=1` is required to run them (the production settings demand a real secret key).
