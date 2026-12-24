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

## Encrypted backup sets (a server, and its rehearsal)

The steps above are for the development database. A server uses [`deploy/dastkar.sh`](../deploy/dastkar.sh) (`job backup`, run nightly by the timer): it stops the application for the few seconds it takes (Caddy answers `503` with `Retry-After`), so the rows and the pictures are of one moment, and writes one folder, `dastkar-set-<UTC time>`, to `BACKUP_DIR`:

| File | Holds |
|---|---|
| `db.dump.age` | the database (`pg_dump`, as a role that can only read) |
| `media.tar.age`, `private.tar.age` | both picture folders |
| `manifest.txt.age` | the migration count and last migration, account and audit counts, file counts and a hash of each picture folder |
| `SHA256SUMS` | the checksum of each encrypted file, for copying |
| `SIGNATURE` | added on the owner's computer: the owner's signature over the set's name and checksums |

- Each part is encrypted to a **public key** ([age](https://age-encryption.org)) while it is read: no plaintext is ever written. The **private key** is made on the owner's computer (`dastkar.sh keygen`), kept in a password manager and on an offline copy, and is never on a server or in the folder with the backups. A server holding the backups cannot open them, and **losing the private key loses every backup**. The set does not hold `.env`, the signing key or any password.
- Retention (`prune-sets.sh`, after each backup that succeeded): the newest set of each of the last 14 days, and of the 4 most recent weeks before that which have one. It removes only folders named `dastkar-set-…` in its own folder, and only after a backup that succeeded: a backup that fails (the database cannot be read, a part cannot be written) keeps nothing, leaves no half-written folder, prunes nothing and starts the application again. The server cannot open a set to check it (it has no private key): `offsite.sh sign` opens every part before signing.
- The sets and the security record are copied to the owner's computer, outside OneDrive, by [`deploy/offsite.sh`](../deploy/offsite.sh) over SSH: the server's host key is pinned, and the account it signs in to can only read one folder ([setup](../README.md#deploying-the-pilot-server)). Until a server is set up and pulled from, a lost server takes its backups with it.
- **Encryption and checksums do not show who made a set.** The public key is on the server by design and `SHA256SUMS` lies beside the files it sums, so anyone holding the key can build a set that passes every check, `RESTORE VERIFIED` included (tried in the drill). They find damage and keep the contents secret, nothing more: restore only a set whose origin you trust. A restore signs in as `dastkar_owner`, so a forged set does not get the database superuser's rights, but it still decides what is restored, accounts and passwords included, and can plant database code (functions, triggers, constraints) that then runs with the rights of whoever touches it, the server's too. Do not query a restored database of doubtful origin as the superuser.
- **Signed by the owner (Stage 13.5).** `offsite.sh sign` signs each pulled set with a key that is only on the owner's computer, and a restore checks that signature before it opens anything, against a public key the owner puts on the restoring machine. There is no way round it. A signature shows that a set is the one the owner pulled. It is **no protection against a source server that was already compromised** when the set was made: that set is signed just the same.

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

A restore brings back old emailed codes, queued email and verified addresses. Before using the database run `manage.py purge_email` against it, and set a new `DJANGO_EMAIL_CODE_KEY` if email is on.

To use the restored database, set `POSTGRES_DB=dastkar_restore` in `backend\.env` and restart Django. Sign in and check the accounts. The next `docker compose up` recreates the container because the setting changed; the data volume is kept.

If the volume itself was lost, start the database first (`docker compose --env-file backend/.env up -d --wait`), then follow the steps above. The database user comes from `.env`. If you have set up the [limited roles](database-security.md), create those roles before restoring.

## Recovering a server: required steps

A backup is older than the failure. Restoring it undoes every suspension, deletion, role change, password change, sign-out and moderation made since, and revives sessions that had ended (in the drill, a user suspended after the backup got a working session back). So `dastkar.sh` keeps a restored server closed until all of this is done, in this order (on a Linux server run `dastkar.sh` with `sudo env ENV_FILE=...`: it rewrites the environment file). **The owner's decryption and signing keys never go to a server.**

1. `dastkar.sh down` on a new or emptied machine (empty database, empty picture folders). Then give it what a restore needs:
   - the owner's `allowed_signers` (public) in `SIGNERS_DIR`;
   - a one-time key: `dastkar.sh restore-key` makes it in `IDENTITY_DIR` and prints its public half;
   - on the owner's computer, `deploy/offsite.sh prepare-restore <set> <that public key> <folder>` checks the signature, re-encrypts the set to the one-time key and signs it again; copy the resulting set folder into the server's `BACKUP_DIR` and give it to the containers (`sudo chown -R 10001:10001`). After a verified restore the one-time key and that prepared copy are removed from the server.
2. `dastkar.sh restore <set>` begins the recovery (`RECOVERY_PENDING="restore rotate-key reconcile"` in the environment file) and refuses a set that is not signed by the owner under its own name, or is damaged or incomplete (a missing, empty or unlisted part, a missing checksum file, a changed byte). It then decrypts every part and lets `pg_restore` or `tar` read it to its end, and refuses the set before writing a row or a picture if one fails (only the roles and their rights are set up on the empty database before this; `tar` does not notice every archive cut short before it was encrypted, an open item in [PROGRESS.md](../PROGRESS.md) under Stage 13.5). It signs in as `dastkar_owner` and refuses a superuser login, and refuses a picture archive holding anything but files and folders (the servers follow links). It restores the database and both folders from the **same** set, and compares them with the set's manifest (`RESTORE VERIFIED`, or it says what differs). If it fails, the application stays unstartable: discard the volumes and start again.
3. `dastkar.sh rotate-key`: a new `DJANGO_SECRET_KEY`, so every token ever issued is refused. Until it is done `up` and `reopen` refuse to start the application. It also replaces the key of emailed codes. Every session, push registration, unsent push, emailed code, queued email and open [account recovery](user-management.md#account-recovery) is deleted here too, no address stays verified (people verify again), and the push and mail workers stay stopped until the recovery is finished.
4. Set `RECOVERY_ALLOW_FROM` in the environment file to the owner's address (`203.0.113.5/32`) and run `dastkar.sh reopen`. While anything is pending Caddy answers every other address `503` ("closed for maintenance"), whatever `ALLOW_FROM` says, and no scheduled job runs, backups included (`75`).
5. `docker compose run --rm cli python manage.py list_security_actions <the pulled record, after offsite.sh verify>`: every audited action newer than the restored database's newest audit entry, oldest first. Do each again as the Super Admin. A line with `recovery` is an account recovery to check and, if it was finished, to start again. An `account_updated` line with `credentials_reset` means that person's old password works again: tell them to change it again. One that lists no change is a change of name, email or phone, or of a language: the restored account has the older value.
6. `backend/e2e/integrity.sql` passes, run as the server's role `dastkar_app` (never the superuser) as the drill does, and `manage.py check_media` has no missing file (rows without files fail it; files without rows are listed).
7. `dastkar.sh finish-recovery --security-actions-redone`: refused unless the key was replaced; the timers run again. Then run `dastkar.sh reopen` once more: `finish-recovery` by itself leaves outsiders on `503`, because it passes the recovery's allow-list on to the restart. Check from a connection that is not in `RECOVERY_ALLOW_FROM` that `/api/health/` answers `200`: your own computer is let in either way.
8. On the owner's computer: the rebuilt server has a new host key and starts a new record. Put its host key, read from the console, in `known_hosts`, and move the old record aside, never delete it: `mkdir ~/DastkarOffsite/record/before-YYYYMMDD` and `mv ~/DastkarOffsite/record/security.log* ~/DastkarOffsite/record/before-YYYYMMDD/`. Until then `pull` raises an alarm.

The tool cannot know that step 5 is complete: step 7 is the owner's statement. Editing the environment file by hand, or running `docker compose` directly, goes around all of it.

**The independent record.** Each audited action writes one line to the `dastkar.security` log (`audit {...}`: entry id, time, action, actor, target, object and changed states; no name, address, telephone or written reason), to stderr and to the file `DJANGO_SECURITY_LOG` that a server must name. Copy that file off the server often: lines after the last copy are lost with the server, and everything after them is unknown and must be checked by hand. Not covered by the lines: a Super Admin password recovery changes the password, which must be set again; sign-outs are covered by step 3.

## Rolling back the code past Phase A.5 (mandatory)

Since Phase A.5 a session ends by deleting its row. Earlier code does not read those rows, so a plain rollback would **accept a session ended on its own again**: its refresh token for up to 7 days, its access token for up to 15 minutes. Never roll back without these steps. Nothing in them runs from the version being left, which may be the broken one.

Commands are run as `sudo env ENV_FILE=/etc/dastkar/dastkar.env /opt/dastkar/deploy/dastkar.sh <command>`, written here as `dastkar.sh <command>`.

1. Before closing: `dastkar.sh job backup` (refused from step 2 on). To check the result later, sign in with a test account from your own computer and keep the answer's `refresh` token.
2. In the environment file set `RECOVERY_PENDING="rotate-key"` and `RECOVERY_ALLOW_FROM="<your address>/32"`. From now on `up`, `reopen` and every job are refused, so a procedure left halfway cannot start the application.
3. `dastkar.sh down`: the application, both workers (push and mail), Caddy and the database. `down`, not `stop`, so nothing restarts. `docker ps` shows none of them.
4. Replace the signing key, without printing it: `key=$(openssl rand -hex 40); sudo sed -i "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$key|" /etc/dastkar/dastkar.env; unset key`. **Never put the old key back**, and delete copies of the environment file that hold it. Do not use `rotate-key`: it also forgets every verified address and open recovery.
5. Put the previous version's files at `/opt/dastkar` and run `dastkar.sh build`.
6. From that version, end every session of every account, then forget every phone and unsent push:
   - `dastkar.sh migrate` (starts the database, which step 3 stopped; there is nothing new to migrate, and `manage` does not start it by itself);
   - `dastkar.sh manage shell -c "from django.db.models import F; from accounts.models import User; print(User.objects.update(auth_version=F('auth_version') + 1))"` (prints the number of accounts);
   - `dastkar.sh manage purge_push`.
7. Set `RECOVERY_PENDING="reconcile"` and run `dastkar.sh reopen`: only your address is admitted, and no worker or job runs.
8. Verify from your computer: the token kept in step 1 is refused (`POST /api/auth/refresh/` answers `401`), and a new sign-in works. Then `dastkar.sh finish-recovery --security-actions-redone` starts the workers (nothing was restored, so no action needs redoing), and `dastkar.sh reopen` once more opens the site: `finish-recovery` by itself leaves outsiders on `503`. Do not clear the flag by hand.

**Known limitation: reopening takes two commands.** Since Stage 13.3, `finish-recovery` ends the recovery but restarts the site still closed to everyone outside the recovery's allow-list, whatever its message says (nothing is exposed). It applies after a restore as well. The script's correction is approved as remediation stage 3, before A.6. Until then: run `dastkar.sh reopen` once more, then check from a connection that is not in `RECOVERY_ALLOW_FROM` that `/api/health/` answers `200`; your own computer is let in either way.

There are two locks, on purpose: the new key refuses every earlier token, and the raised account version still refuses them if an old environment file ever brings the key back. Leave `accounts` 0017 applied; earlier code ignores its table. Rolling forward again needs no cleanup.

**What it costs:** everyone signs in again (and once more after rolling forward); emailed codes and queued code requests end; an open account recovery is marked as changed, so `finish` needs `--dispute-reviewed`; phones register for push again after signing in, and a push already handed to Firebase can still arrive. Passwords, verified addresses and data stay. The change is not in the audit history: write down when you did it.

On a development computer, the same three things before starting earlier code: stop the server and workers, set a new `DJANGO_SECRET_KEY` in `backend\.env`, and run the command of step 6 with `python manage.py`.

Written for the version just before (Stage A.4b), and tried with it on a disposable stack on 24 December 2026.

## What has been tested

On 28 November 2026 the script created and verified a backup of the development database. That file was also restored separately and compared with the original: row counts, row contents and ID counters matched for all 11 tables. The `createdb` and `pg_restore` commands were run in a temporary container.

On 22 December 2026 the encrypted sets were tried on a disposable server of the production shape (`deploy/drill.sh`; [testing report](testing-report.md#stage-133-local-production-rehearsal-22-december-2026)): backup, loss of the server with its volumes, restore into empty ones, a new key, the closed mode, and the actions done again from the copied record. Later that day (Stage 13.5 preparation) `deploy/offsite-test.sh` tried the pull, the signatures and what a restore accepts, and the drill restored with a signature and a one-time key ([results](testing-report.md#stage-135-preparation-signed-off-site-backups-22-december-2026)). Not tried: a real server or second machine, a database or picture folders of real size, the timers under systemd, and restoring to the development database. Switching the development Django to a restored database has not been tested.
