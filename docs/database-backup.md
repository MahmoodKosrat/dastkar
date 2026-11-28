# Database backup and recovery

The development database lives only in the Docker volume `dastkar_pgdata`. **`docker compose down -v`, deleting that volume, or resetting Docker deletes every account.** Nothing backs it up automatically.

Back up regularly, and always before a demonstration, an upgrade or a migration.

## Back up and verify

With Docker and the database running, from the project root:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\backup-db.ps1
```

The [script](../scripts/backup-db.ps1):

1. writes `dastkar-YYYYMMDD-HHMMSS.dump` to `DastkarBackups` in your user folder, outside the project (change it with `-Folder`);
2. restores that file into a temporary PostgreSQL container with no network and an in-memory data folder;
3. prints the restored account, audit and migration counts, then removes the container.

It only reads the original database. Trust a file only after the line `Verified backup:`. Check that the counts look right: the script proves the file restores, but does not compare every row with the original.

- A backup contains emails, phone numbers, password hashes and login records, and **is not encrypted**. Do not share it, upload it to GitHub, or put it in a synced folder.
- Keep a second copy on an encrypted drive. Delete old copies you no longer need.
- Keep a private copy of `backend\.env` in a password manager. A new `DJANGO_SECRET_KEY` logs everyone out.
- The script saves the database named when the container was created. It does not save database roles or their passwords.

## Recover

This restores into a **new** database, `dastkar_restore`, and leaves existing databases unchanged. Replace `FILE.dump` with the backup's name.

```powershell
docker cp "$HOME\DastkarBackups\FILE.dump" dastkar-db-1:/tmp/restore.dump
```

```powershell
docker exec dastkar-db-1 sh -c 'createdb -U $POSTGRES_USER dastkar_restore && pg_restore -U $POSTGRES_USER -d dastkar_restore --exit-on-error /tmp/restore.dump'
```

```powershell
docker exec dastkar-db-1 rm /tmp/restore.dump
```

If `dastkar_restore` already exists, use another name; do not delete it without checking its contents.

To use the restored database, set `POSTGRES_DB=dastkar_restore` in `backend\.env` and restart Django. Sign in and check the accounts. The next `docker compose up` recreates the container because the setting changed; the data volume is kept.

If the volume itself was lost, start the database first (`docker compose --env-file backend/.env up -d --wait`), then follow the steps above. The database user comes from `.env`. If you have set up the [limited roles](database-security.md), create those roles before restoring.

## What has been tested

On 28 November 2026 the script created and verified a backup of the development database. That file was also restored separately and compared with the original: row counts, row contents and ID counters matched for all 11 tables. The `createdb` and `pg_restore` commands were run in a temporary container. Switching Django to a restored database, recovering after a lost volume and restoring with the limited roles have **not** been tested.
