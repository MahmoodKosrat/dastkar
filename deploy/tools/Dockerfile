# Backup and restore tools. No secret is baked in: keys and passwords are mounted or passed when it runs.
FROM python:3.14-slim
# /data/media and /data/private are where the two media volumes are mounted: a new volume takes this owner, which is
# also the application's, so a restore into new volumes leaves them writable by the server.
RUN apt-get update && apt-get install -y --no-install-recommends age openssh-client postgresql-client-17 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin app \
 && mkdir -p /data/media /data/private && chown app:app /data/media /data/private
COPY backup-set.sh restore-set.sh prune-sets.sh /usr/local/bin/
RUN chmod 0555 /usr/local/bin/backup-set.sh /usr/local/bin/restore-set.sh /usr/local/bin/prune-sets.sh
USER app
