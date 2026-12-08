#!/bin/sh
# Starts the web app: brings the database up to date, then runs gunicorn.
set -e
python manage.py migrate --noinput
python manage.py createcachetable
python manage.py setup_schedules
# PORT is set by hosts such as Render, Railway and Fly.io; on our own server it is 8000.
exec gunicorn config.wsgi \
    --bind "0.0.0.0:${PORT:-8000}" \
    --workers "${WEB_WORKERS:-3}" \
    --timeout 60 \
    --access-logfile -
