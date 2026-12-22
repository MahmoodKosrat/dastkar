#!/bin/bash
# Keeps the newest set of each of the last KEEP_DAILY days and the newest set of each of the KEEP_WEEKLY most recent weeks
# before those; lists the rest, and removes them only with --apply. It touches nothing but folders named
# dastkar-set-YYYYMMDDTHHMMSSZ inside BACKUP_ROOT. NOW (seconds since 1970) is for tests.
set -euo pipefail
root=${BACKUP_ROOT:-/backups}; daily=${KEEP_DAILY:-14}; weekly=${KEEP_WEEKLY:-4}
today=$(( ${NOW:-$(date -u +%s)} / 86400 ))
declare -A day_kept week_kept
weeks=0 removed=0
for dir in $(find "$root" -maxdepth 1 -type d -name 'dastkar-set-????????T??????Z' | LC_ALL=C sort -r); do
  name=$(basename "$dir"); day=${name:12:8}
  age=$(( today - $(date -u -d "$day" +%s) / 86400 ))
  week=$(( ($(date -u -d "$day" +%s) / 86400 + 3) / 7 ))  # weeks start on Monday
  keep=no
  if [ $age -lt $daily ] && [ -z "${day_kept[$day]:-}" ]; then keep=yes; day_kept[$day]=1
  elif [ $age -ge $daily ] && [ $weeks -lt $weekly ] && [ -z "${week_kept[$week]:-}" ]; then keep=yes; week_kept[$week]=1; weeks=$((weeks + 1))
  fi
  [ $keep = yes ] && { echo "keep   $name"; continue; }
  echo "remove $name"
  [ "${1:-}" = --apply ] && { rm -rf -- "$dir"; removed=$((removed + 1)); }
done
echo "removed $removed set(s)"
