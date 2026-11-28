# Backs up the development database to a timestamped file outside the project, then proves the
# file restores by loading it into a throwaway PostgreSQL container. The original is only read.
param([string]$Folder = "$HOME\DastkarBackups")

function Assert-Success($step) { if ($LASTEXITCODE -ne 0) { throw "$step failed (exit $LASTEXITCODE)" } }

$source = 'dastkar-db-1'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$check = "dastkar-restore-check-$stamp"  # unique, so the cleanup below can only remove our own container
$file = Join-Path $Folder "dastkar-$stamp.dump"
$temp = "/tmp/dastkar-$stamp.dump"
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $Folder | Out-Null
$ErrorActionPreference = 'Continue'  # docker writes progress to stderr; exit codes are checked instead

try {
    docker exec $source sh -c "pg_dump -U `$POSTGRES_USER -d `$POSTGRES_DB -Fc -f $temp"; Assert-Success 'pg_dump'
    docker cp "${source}:$temp" $file; Assert-Success 'Copying the backup'
} finally {
    docker exec $source rm -f $temp
}

$image = docker inspect $source --format '{{.Config.Image}}'; Assert-Success 'Reading the image name'
try {
    # No network and an in-memory data folder: nothing from this check is kept.
    $password = [guid]::NewGuid().ToString('N')
    docker run -d --rm --name $check --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_USER=dastkar -e "POSTGRES_PASSWORD=$password" $image | Out-Null; Assert-Success 'Starting the check container'
    foreach ($attempt in 1..60) {
        docker exec $check pg_isready -q -h 127.0.0.1 -U dastkar
        if ($LASTEXITCODE -eq 0) { break }
        Start-Sleep -Seconds 1
    }
    Assert-Success 'Waiting for the check database'
    docker cp $file "${check}:/tmp/restore.dump"; Assert-Success 'Copying into the check container'
    docker exec $check sh -c 'createdb -U dastkar restore_check && pg_restore -U dastkar -d restore_check --exit-on-error --no-owner --no-privileges /tmp/restore.dump'; Assert-Success 'Restore'
    $counts = docker exec $check psql -U dastkar -d restore_check -tAc 'select (select count(*) from accounts_user), (select count(*) from accounts_auditlog), (select count(*) from django_migrations)'; Assert-Success 'Reading the restored data'
} catch {
    Write-Host "NOT VERIFIED: do not rely on $file"
    throw
} finally {
    docker rm -f $check 2>$null | Out-Null
}

$accounts, $audit, $migrations = $counts -split '\|'
Write-Host "Verified backup: $file ($((Get-Item $file).Length) bytes)"
Write-Host "Restored copy holds $accounts accounts, $audit audit entries, $migrations migrations."
