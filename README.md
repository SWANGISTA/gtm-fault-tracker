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

## Tests

```powershell
python manage.py test tests
```
