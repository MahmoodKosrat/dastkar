"""Gunicorn settings. Only the reverse proxy reaches this server (the compose network has no published port), and it
is the only address whose forwarded headers are believed."""

import os

bind = "0.0.0.0:8000"
workers = int(os.getenv("GUNICORN_WORKERS", "3"))  # separate processes: rate limits are counted in PostgreSQL, not here
worker_tmp_dir = "/dev/shm"
timeout = 30
graceful_timeout = 30
keepalive = 5
max_requests = 1000  # a worker restarts after this many requests (and a little more, so they do not all at once)
max_requests_jitter = 100
forwarded_allow_ips = os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1")  # the proxy; a client's own X-Forwarded-Proto is ignored
capture_output = True
accesslog = "-"
# The path without its query string (a search may hold personal words), no headers and no body; the client address
# comes from the proxy's X-Forwarded-For.
access_log_format = '%({x-forwarded-for}i)s %(t)s "%(m)s %(U)s" %(s)s %(b)s %(L)s'
errorlog = "-"
loglevel = "warning"
control_socket_disable = True  # no control interface: nothing to reach it, and the home folder is read-only
