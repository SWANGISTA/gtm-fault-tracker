# The app image: Django served by gunicorn. The same image runs the background worker.
# Built by compose.prod.yaml (docker compose -f compose.prod.yaml up -d --build).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Static files are collected into the image (compressed, with hashed names), so they never change
# between restarts. The key below exists only for this build step.
RUN SECRET_KEY=build-only-not-secret DEBUG=False python manage.py collectstatic --noinput

# Run as an ordinary user; photos are written to the media volume it owns.
RUN useradd --create-home --uid 1000 app && mkdir -p /app/media && chown -R app:app /app/media
USER app

EXPOSE 8000
CMD ["sh", "deploy/start-web.sh"]
