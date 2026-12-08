# GTM Fault Tracker

Fault reporting and tracking for Greater Tzaneen Municipality.
Django + Django REST Framework, PostgreSQL, Redis.

## Project layout

```
config/      settings, urls (health endpoint at /api/v1/health)
accounts/    staff users and roles (agent, technician, supervisor, admin)
faults/      faults, updates, photos (Phase 2 onward)
templates/   resident and agent pages
static/      css, js, PWA manifest, service worker
tests/       test suite
deploy/      production start script, Caddy (HTTPS) config, backup and restore scripts
docs/        deployment guide, demo video script, one-page pitch
```

## First-time setup (Windows)

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # then edit .env: set SECRET_KEY and POSTGRES_PASSWORD
docker compose up -d          # starts PostgreSQL and Redis
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000/admin/ and log in with the superuser.
http://127.0.0.1:8000/api/v1/health should return `{"status": "ok", "database": "ok"}`.

If `DATABASE_URL` is not set in `.env`, Django falls back to a local SQLite file
(`db.sqlite3`). That is only for working without Docker; use PostgreSQL for real work.

## Lookup data and dummy faults

```powershell
python manage.py seed_lookups                    # departments, categories + SLA hours, wards, villages
python manage.py generate_dummy_faults           # 200 dummy faults with history (add --clear to replace)
```

Lookups come from `faults/data/gtm_lookups.json`. It is **sample data**: replace the
village-to-ward list and councillors with the GTM IDP figures, then re-run `seed_lookups`
(it updates existing rows). Dummy faults use fake phone numbers (`000…`) and
`example.com` emails, and create a dummy team (`demo.*` users) that cannot log in.

## Notifications and background jobs

Messages are sent by a background worker (django-q2), so pages never wait for email or SMS.
Run it in a second terminal next to `runserver`:

```powershell
python manage.py setup_schedules     # once: hourly overdue check + Monday 07:00 weekly summary
python manage.py qcluster            # the worker; leave it running
```

The queue lives in the database, so no extra service is needed. With Redis running
(`docker compose up -d`), set `TASKS_BROKER=redis` in `.env`.

| Event | Who is told | How |
|---|---|---|
| Fault reported | Resident: reference number and tracking link | SMS, or email if SMS is off |
| Assigned, in progress, on hold, resolved, closed, rejected, reopened by staff | Resident | SMS, or email |
| Technician assigned | Technician: job details and link | Email |
| Resident says "not fixed" | Department manager, supervisors, assigned technician | Email |
| Hourly: faults newly past due | Department manager and supervisors (once per fault) | Email |
| Monday 07:00: weekly summary | Supervisors, department managers, `SUMMARY_EMAILS` | Email |

- Messages are queued only after the change is saved; a refused change sends nothing.
  Notes and priority changes are internal and send nothing to the resident.
- Every attempt is recorded in **Notification logs** in Django Admin (sent, failed, or skipped
  when there was no way to reach the person). Failures never break the page that caused them.
- **Email:** by default emails print in the worker's terminal. Set the SMTP lines in `.env`
  (see `.env.example`) to send real email, for example through Brevo or SendGrid.
- **SMS:** off by default. `SMS_BACKEND=faults.sms.ConsoleSMSBackend` prints SMS for demos.
  To use a real gateway, add a small class to `faults/sms.py` that calls its API.
- **Wording:** resident messages live in `RESIDENT_STATUS_TEXT` in `faults/notifications.py`.
- **End-to-end check:** `python manage.py demo_fault_flow` takes one demo fault from report to
  closure (including a "not fixed" reopen) and lists every notification it produced.

## Frontends

Server-rendered Django templates (`templates/web/`, views in `web/`), one stylesheet
(`static/css/app.css`) and a little JavaScript (`static/js/app.js`). HTMX 2.0.4 is vendored in
`static/vendor/` and used only for the Control Centre's live fault filters. Every page also works
without JavaScript. The pages call the same `faults/services.py` rules as the API.

| Area | URL | Who | Screens |
|---|---|---|---|
| Resident site | `/` | Public, no login | Report a fault (photo, "use my location", consent), reference number, track (ref + phone), confirm fix, privacy notice |
| Staff login | `/login/` | Staff | Sends technicians to `/field/`, agents and supervisors to `/cc/` |
| Control Centre | `/cc/` | Agents, supervisors | Dashboard, fault list with filters, fault detail (assign, priority, status, note, duplicate, location map), log a call, map of faults |
| Reports | `/cc/reports/` | Supervisors, admins | Totals, new faults per day, open and overdue work by department, SLA met by department, busiest wards |
| Field app (PWA) | `/field/` | Technicians | My jobs, job detail with Navigate and Call buttons, update with camera photos, works offline |

- **Install the field app:** open `/field/` on an Android phone in Chrome and choose *Install app* /
  *Add to Home screen*. Installing needs HTTPS (or `localhost`), so test installs once the app is deployed.
- **Photos** are shrunk in the browser (longest side 1600 px) before upload to save data.
- **Offline updates:** the field app keeps the last copy of each page it opened. A job update (status,
  comment, photos) is first saved on the phone (IndexedDB, `static/js/field-queue.js`), then sent.
  With no signal it waits and goes out, oldest first, when the phone is back online: through Background
  Sync where the browser supports it (Chrome on Android), otherwise the next time the app is opened.
  A banner shows how many updates are waiting. Each update carries a `client_ref`, so a retry is never
  applied twice. If the server refuses one (for example the job was reassigned), the banner says why
  and lets the technician remove it. Updates saved more than 2 minutes before sending are noted
  "saved offline at …" in the history. Logging out with updates waiting asks first.
- **Map:** `/cc/map/` shows faults that have a location (open ones by default; red = overdue, larger dot =
  urgent), with status, department, date and overdue filters. Leaflet 1.9.4 is vendored in
  `static/vendor/leaflet/`. The map uses OpenStreetMap's public tiles, which are fine for a demo but have
  a [fair-use policy](https://operations.osmfoundation.org/policies/tiles/). For heavy production use,
  move to a tile provider or host tiles yourself (change the URL in `static/js/map.js`).
- **Reports:** charts are drawn on the server as plain SVG/HTML (no chart library), so they load fast and
  print. Each chart has a *Show as table* view. Choose the last 7, 30 or 90 days and a department.
- **Spam:** the report form is rate-limited per IP and has a hidden spam-trap field. A CAPTCHA can be added
  when the site is public.
- **Demo banner:** every page says it is a demo until `DEMO_BANNER=False` is set in `.env`.

## API (`/api/v1/`)

Staff endpoints need a JWT: `POST /auth/token` with `username` and `password`, then send
`Authorization: Bearer <access>`. Public endpoints are rate-limited per IP address.

| Method | Endpoint | Who | Purpose |
|---|---|---|---|
| POST | `/public/faults` | Anyone | Report a fault (`consent` must be true; optional `photo`); returns `ref_no` |
| GET | `/public/faults/{ref_no}?phone=` | Anyone | Track status (phone must match) |
| POST | `/public/faults/{ref_no}/confirm` | Anyone | `phone`, `fixed` (true/false), `comment`; No reopens the fault |
| GET | `/lookups` | Anyone | Categories, wards, villages, statuses, priorities |
| POST | `/auth/token`, `/auth/token/refresh` | Staff | Log in, refresh the token |
| GET | `/auth/me` | Staff | Current user and role |
| GET | `/faults` | Agent, supervisor | Filters: `status` (comma list), `ward` (number), `department`, `category`, `priority`, `assigned_to`, `overdue=true`, `q`, `from`, `to`, `ordering` |
| POST | `/faults` | Agent, supervisor | Log a phoned-in fault |
| GET | `/faults/{id}` | Staff | Detail with history, photos and `allowed_statuses` (technicians: own jobs only) |
| PATCH | `/faults/{id}` | Agent, supervisor | `priority`, `assigned_to`, `status`, `comment` (all succeed or none) |
| POST | `/faults/{id}/link-duplicate` | Agent, supervisor | `parent_ref_no` |
| GET | `/my-jobs` | Technician | Assigned open faults, soonest due first |
| POST | `/faults/{id}/updates` | Technician, supervisor | `status`, `comment`, `photos` (multipart, up to 5), `photo_kind` |
| GET | `/technicians` | Agent, supervisor | Active technicians for the assign list (`?department=`) |
| GET | `/reports/summary` | Supervisor | Counts by status, ward, department, category; SLA met %; `from`, `to`, `department` |

### Status rules (`faults/services.py`)

- Technicians, on their own jobs: Assigned → In progress → Resolved, or On hold (with a reason) and back.
  Reopened → In progress.
- Assigning a technician (agents and supervisors) sets the status to Assigned; the technician must be in the
  fault's department.
- Supervisors only: Rejected (from any open status), Closed (from Resolved), Reopened (from Resolved or Closed).
  Supervisors can also make every technician move.
- Resident answers No → Reopened; Yes → stays Resolved with `resident_confirmed` for a supervisor to close.
- Resolved, On hold, Rejected and Reopened need a comment. Every change writes a `fault_update` row in the
  same transaction; a refused change writes nothing.

## Deployment

One Linux server runs everything with Docker Compose: the app, the background worker, PostgreSQL,
daily backups, and Caddy for HTTPS with a free, automatically renewed certificate.
The steps are in **[docs/deploy.md](docs/deploy.md)**. In short:

```sh
cp .env.production.example .env      # fill in the domain, SECRET_KEY and database password
docker compose -f compose.prod.yaml up -d --build
docker compose -f compose.prod.yaml exec web python manage.py createsuperuser
```

- With `DEBUG=False` the app is HTTPS only: secure cookies, HSTS, and static files served compressed
  with long caching (WhiteNoise).
- **Photos are private.** `/media/...` is served only to Control Centre staff and to the technician
  on that job. Anyone else gets "not found". Optionally, photos can be kept in S3-compatible storage
  (`S3_BUCKET`).
- Rate limits read the visitor's address from the proxy (`NUM_PROXIES=1`), and they share a database
  cache across workers.
- `python manage.py demo_logins` gives the dummy agent, supervisor and busiest technician temporary
  passwords for a demo or recording; `--lock` removes them again.
- Also in `docs/`: the [demo video script](docs/demo-video.md) and the
  [one-page pitch with cost estimate](docs/pitch.md).

## Tests

```powershell
python manage.py test tests
```

GitHub Actions (`.github/workflows/ci.yml`) runs lint, Django checks and the tests on PostgreSQL, and
builds the Docker image on every push. It can also deploy `main` to the server (see docs/deploy.md).
