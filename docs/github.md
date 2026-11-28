# Private GitHub repository

## What goes in

Source code, tests, database migrations, documentation, `docker-compose.yml`, `.env.example`, the app fonts with their licences, and the backup script.

## What stays out

`.gitignore` excludes `.env` files (except `.env.example`), database dumps and SQL files (except `backend/e2e/integrity.sql`), `backups/`, keys and keystores, virtual environments, build output, logs, `android/local.properties` and `graphify-out/`.

Ignore rules do not stop `git add -f`, and do not remove a file that was already committed.

## Check before every push

```powershell
git status
```

```powershell
git ls-files "*.env*" "*.dump" "*.sql" "*.pem" "*.key" "*.jks"
```

The second command should list only `backend/.env.example` and `backend/e2e/integrity.sql`.

If a secret is ever committed, deleting it in a later commit is not enough: replace the secret, and rewrite the history before pushing.

## First upload

The local repository is already set up on branch `main`. On 28 November 2026 the files were staged but not committed, and no remote was set.

1. Stage the latest versions, check the list with `git status`, then commit. The commit records your Git name and email; to keep your email private, first set the `noreply` address shown in GitHub's email settings.

```powershell
git add -A
```

```powershell
git commit -m "Initial commit"
```

2. On GitHub, create a repository set to **Private**, without a README, licence or `.gitignore`.
3. Connect and push, using your account and repository names:

```powershell
git remote add origin https://github.com/YOUR-NAME/dastkar.git
```

```powershell
git push -u origin main
```

`DastKar.md` and the documents contain your project details, including the proposal file name with your full name. Check you are happy to share them with anyone you invite.
