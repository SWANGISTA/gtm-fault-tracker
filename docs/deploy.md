# Deploying the GTM Fault Tracker

This puts the app on one Linux server with HTTPS. Everything runs in Docker:

| Service | What it does |
|---|---|
| `caddy` | Takes HTTPS traffic and gets a free Let's Encrypt certificate, renewed automatically |
| `web` | The Django app (gunicorn). Updates the database on start |
| `worker` | Background jobs: notifications, the hourly overdue check, the Monday summary |
| `db` | PostgreSQL 16 |
| `backup` | Once a day: database dump and photo archive in `backups/`, kept 14 days |

The files are `Dockerfile`, `compose.prod.yaml`, `deploy/` and `.env.production.example`.

## Which server

| Stage | Suggestion | Cost (checked Dec 2026, excl. VAT) |
|---|---|---|
| Demo with dummy data | Hetzner Cloud CX23 (2 vCPU, 4 GB) or a DigitalOcean droplet of the same size | About €6 a month |
| Pilot or production with real residents' data | A VM in a South African region: Azure *South Africa North* (B2s) or AWS *Cape Town* | About $40 a month for the VM, plus disk and backup storage |

For real residents' details, use a South African region: it keeps the data in the country, which helps
the POPIA conversation with GTM. The steps below are the same on any Ubuntu server.

## 1. Domain

You need a name that points at the server, for example `faults.example.co.za`. GTM's IT team could give
a subdomain of the municipality's domain once they adopt the service.

**For a quick demo without a domain**, use the server's IP address with [sslip.io](https://sslip.io):
for the IP `203.0.113.5` the name `203-0-113-5.sslip.io` works straight away and gets a real certificate.

## 2. Server

1. Create an **Ubuntu 24.04** server with your SSH key (not a password).
2. In the provider's firewall allow only ports **22** (SSH), **80** and **443**.
3. If you use your own domain, add a DNS **A record** for it pointing at the server's IP address.
4. Log in and install Docker:

   ```sh
   ssh root@SERVER_IP
   curl -fsSL https://get.docker.com | sh
   ```

## 3. The app

```sh
git clone https://github.com/SWANGISTA/gtm-fault-tracker.git
cd gtm-fault-tracker
cp .env.production.example .env
nano .env
```

In `.env`, set at least:

- `DOMAIN`, `ALLOWED_HOSTS` (keep `localhost` in it), `CSRF_TRUSTED_ORIGINS` and `SITE_URL`.
- `SECRET_KEY`: make one with `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`.
- `POSTGRES_PASSWORD`: letters and digits only.

Then start everything:

```sh
docker compose -f compose.prod.yaml up -d --build
docker compose -f compose.prod.yaml ps          # all services "running"; web "healthy"
```

The first start takes a few minutes. Caddy gets the certificate within a minute of the domain
answering. `https://DOMAIN/api/v1/health` should show `{"status": "ok", "database": "ok"}`.

## 4. First data and logins

To save typing, set this shortcut first: `alias dc="docker compose -f compose.prod.yaml"`. Then:

```sh
dc exec web python manage.py createsuperuser          # your admin login
dc exec web python manage.py seed_lookups             # departments, categories, wards, villages
dc exec web python manage.py generate_dummy_faults    # demo only: 200 dummy faults
dc exec web python manage.py demo_logins              # demo only: passwords for agent, supervisor, technician
```

`demo_logins` prints three logins once. Run `dc exec web python manage.py demo_logins --lock` when
the demo or recording is over, so nobody can use them on the public site.

Real staff are added in Django Admin (`/admin/`). Give each one a role, and give technicians a department.

## 5. Check it on a phone

- Open `https://DOMAIN/` on a phone: report a fault, then track it.
- Log in as the technician at `https://DOMAIN/field/` in Chrome on Android and choose
  **Install app**. Installing needs HTTPS, which is why it only works here and not on a laptop.
- Turn on airplane mode, save a job update, turn it off again: the update is sent.

## 6. Email and SMS

Until SMTP is set, emails only appear in the worker's log (`dc logs worker`). To send real email, fill
in the `EMAIL_*` lines in `.env` (Brevo's free plan allows 300 emails a day), then run
`dc up -d` to apply the change. For SMS, add the gateway class to `faults/sms.py` and set
`SMS_BACKEND`.

## 7. Backups

- The `backup` service writes `backups/db-<date>.dump` and `backups/photos-<date>.tar.gz` once a day.
- **Copy them off the server.** A backup on the same disk is lost with the server. Turn on the provider's
  server snapshots, and also copy the folder regularly, for example from your own machine:
  `scp -r root@SERVER_IP:gtm-fault-tracker/backups ./gtm-backups`.
- **Test a restore** after the first backup, and then monthly:

  ```sh
  sh deploy/test-restore.sh
  ```

  This restores the newest dump into a scratch database, compares the fault count with the live one,
  then deletes the scratch copy. Live data is not touched.

- **To really restore** (this replaces all live data and asks you to type RESTORE first):

  ```sh
  sh deploy/restore.sh backups/db-2026-12-08_0300.dump
  dc run --rm -v "$PWD/backups:/backups" --entrypoint sh web -c "tar -xzf /backups/photos-2026-12-08_0300.tar.gz -C /app/media"
  ```

## 8. Updates

```sh
cd gtm-fault-tracker
git pull
docker compose -f compose.prod.yaml up -d --build
```

The web service applies new database migrations by itself when it starts.

### Automatic deploys

GitHub Actions (`.github/workflows/ci.yml`) runs the checks, tests on PostgreSQL and a Docker build on every
push. To also deploy every push to `main` that passes:

1. On the server, make a deploy key: `ssh-keygen -t ed25519 -f ~/.ssh/gtm_deploy -N ""` and add
   `~/.ssh/gtm_deploy.pub` to `~/.ssh/authorized_keys`.
2. On your machine, run `ssh-keyscan SERVER_IP` and keep its output.
3. In GitHub, open the repository's **Settings → Secrets and variables → Actions**:
   - Secrets: `DEPLOY_SSH_KEY` (the private key `~/.ssh/gtm_deploy`), `DEPLOY_KNOWN_HOSTS` (the
     `ssh-keyscan` output).
   - Variables: `DEPLOY_HOST` (the IP), `DEPLOY_USER` (for example `root`) and, if the app is not in
     `~/gtm-fault-tracker`, `DEPLOY_PATH`.

Without `DEPLOY_HOST`, the deploy step is skipped.

## 9. Photos in object storage (optional)

Photos are kept on the server's `media` volume and are included in the daily backup. To keep them in
S3-compatible storage instead (AWS S3 in Cape Town, Cloudflare R2, Hetzner Object Storage and others),
create a **private** bucket and set `S3_BUCKET`, `S3_ENDPOINT_URL` (leave this out for AWS),
`S3_REGION`, `S3_ACCESS_KEY` and `S3_SECRET_KEY` in `.env`. Links to photos then expire after 10
minutes. Photos already on the server are not moved automatically. Azure Blob Storage needs a different
storage backend (`django-storages[azure]`).

Either way, photos are never public: without S3, the app shows them only to logged-in Control Centre
staff and to the technician on that job.

## 10. Before real residents use it

- Agree a retention period with GTM and the privacy notice wording (`/privacy/`).
- Host in a South African region, with off-site backups.
- Set `DEMO_BANNER=False` only once GTM formally adopts the service.
- After a few stable weeks, raise `SECURE_HSTS_SECONDS` to `31536000` (one year).
- `python manage.py check --deploy` lists anything left. Two warnings are expected: the HSTS
  subdomains and preload settings stay off unless GTM's whole domain is HTTPS-only.

## Other hosts

The image also runs on Render, Railway or Fly.io, which use the `PORT` variable. You then need their
managed PostgreSQL, a second service running `python manage.py qcluster`, and S3 storage for photos,
because their disks are not permanent. A single server is simpler and cheaper at this size.

## Troubleshooting

| Problem | Look at |
|---|---|
| Site does not load or there is a certificate error | `dc logs caddy`: the DNS record may not point at the server yet, or port 80 is closed |
| "Bad Request (400)" | `ALLOWED_HOSTS` must contain the domain |
| "CSRF verification failed" on forms | `CSRF_TRUSTED_ORIGINS` must be `https://` plus the domain |
| `web` is not healthy | `dc logs web` |
| No emails or SMS | `dc logs worker`, and **Notification logs** in Django Admin |
