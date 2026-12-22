# The application server: Gunicorn, which Caddy talks to (deploy/Caddyfile). Build from the repository root:
#   docker build -f deploy/Dockerfile -t dastkar-backend .
FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# The folders the settings name (DJANGO_MEDIA_ROOT and the others) are volumes; a new volume copies this ownership.
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin app \
 && mkdir -p /srv/dastkar/media /srv/dastkar/private /var/log/dastkar \
 && chown app:app /srv/dastkar/media /srv/dastkar/private /var/log/dastkar
WORKDIR /app
COPY backend/requirements-lock.txt .
RUN pip install -r requirements-lock.txt
COPY backend/ .
COPY deploy/gunicorn.conf.py /etc/dastkar/gunicorn.conf.py
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=6 --start-period=15s \
  CMD python -c "import os, urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:8000/api/health/', headers={'Host': os.environ['DJANGO_ALLOWED_HOSTS'].split(',')[0]}))" || exit 1
CMD ["gunicorn", "--config", "/etc/dastkar/gunicorn.conf.py", "dastkar.wsgi"]
