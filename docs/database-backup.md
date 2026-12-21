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
- A backup made before `accounts` 0015 (applied 21 December 2026) also holds refresh-token text. Treat those as sensitive: their contents have not been checked. Restoring one brings the text back until `migrate` runs.
- Keep a second copy on an encrypted drive. Delete old copies you no longer need.
- Keep a private copy of `backend\.env` in a password manager. A new `DJANGO_SECRET_KEY` logs everyone out.
- The script saves the database named when the container was created. It does not save database roles or their passwords.

## Uploaded pictures are not in the dump

The dump holds only database rows. Pictures are files, in two folders that must be copied **together with** each dump (the rows point at the files, and a file without its row is orphaned):

| Folder | Holds | Default | Setting | Public? |
|---|---|---|---|---|
| `backend\media\` | category and subcategory pictures | `backend\media` | `DJANGO_MEDIA_ROOT` | Yes, served at `/media/` |
| `backend\private_media\` | applicants' logos, covers and portfolio pictures, **and product pictures (`artisans\products\`)** | `backend\private_media` | `DJANGO_PRIVATE_MEDIA_ROOT` | **No.** Only the API streams them, to the owner and to reviewers with `manage_artisans` |

- Copy both after `backup-db.ps1` (for example `Copy-Item backend\media, backend\private_media -Destination $HOME\DastkarBackups\files-YYYYMMDD -Recurse`). Neither folder exists until the first upload; skip a missing one.
- `private_media` holds personal photographs: keep its copy as private as the dump, unencrypted copies included. Never put it, or a copy of it, under `media` or in a web-served or synced folder, and never commit either folder (both are git-ignored).
- Never delete either folder to "clean up". To restore, put the files back at the same relative paths before starting Django.
- Not tested: restoring the dump and the folders together on another machine.
- Product rows point at the files in `private_media\artisans\products\`: a dump restored without that folder shows products whose pictures answer 404, and a folder without its dump holds orphaned files. Copy the two together, before every migration that touches products.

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

## Recovering a server: required steps

A backup is older than the failure. Restoring it undoes every suspension, deletion, role change, password change, sign-out and moderation made since, and revives sessions that had ended. So a restored server stays closed to users until:

1. `DJANGO_SECRET_KEY` is replaced, so every token ever issued is refused.
2. The database and both picture folders from the **same** backup are restored (take them with the application stopped, so they match).
3. Every security action made after the backup is done again, from the record below. Push registrations and unsent pushes, once they exist, are deleted.
4. `backend/e2e/integrity.sql` passes, and rows without files and files without rows are listed and understood.
5. Only then are the scheduled expiry commands and the application started.

**The independent record.** Each audited action writes one line to the `dastkar.security` log (`audit {...}`: entry id, time, action, actor, target, object and changed states; no name, address, telephone or written reason). The server must copy these lines somewhere that survives the loss of the server and its database, and keep them at least as long as the oldest backup (to be built with deployment). Not covered by the lines: a Super Admin password recovery changes the password, which must be set again; sign-outs are covered by step 1. Anything after the last copied line is unknown and must be checked by hand.

## What has been tested

On 28 November 2026 the script created and verified a backup of the development database. That file was also restored separately and compared with the original: row counts, row contents and ID counters matched for all 11 tables. The `createdb` and `pg_restore` commands were run in a temporary container. Switching Django to a restored database, recovering after a lost volume and restoring with the limited roles have **not** been tested.
