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

## Tests

```powershell
python manage.py test tests
```
