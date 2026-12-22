#!/bin/bash
# The owner's side of the backups. Run on the owner's computer (Git Bash, Docker), never on a server.
#   offsite.sh pull                                   fetch new sets and the security record over SSH
#   offsite.sh sign                                   sign every unsigned set (after opening it) and the record
#   offsite.sh verify                                 check every signature
#   offsite.sh prepare-restore <set> <age1...> <dir>  re-encrypt a signed set to a new server's one-time key
# OFFSITE_DIR (default ~/DastkarOffsite, never a synced folder) holds offsite.env (PULL_HOST, PULL_PORT, PULL_USER),
# pull_key, known_hosts, signing_key, allowed_signers and identity.txt (or OWNER_IDENTITY names it elsewhere), and
# receives sets/ and record/. Sign only what you pulled yourself. A signature says "this is what I pulled": it is no
# protection against a server that was already compromised when the set was made.
set -euo pipefail
export MSYS_NO_PATHCONV=1
win() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi; }
dir=$(win "${OFFSITE_DIR:-$HOME/DastkarOffsite}")
case "$dir" in *OneDrive*|*Dropbox*|*"Google Drive"*) echo "REFUSED: $dir is a synced folder: keys and backups do not go there" >&2; exit 1 ;; esac
given_identity=${OWNER_IDENTITY:-}; given_age=${MAX_AGE_HOURS:-}
if [ -f "$dir/offsite.env" ]; then . "$dir/offsite.env"; fi
identity=$(win "${given_identity:-${OWNER_IDENTITY:-$dir/identity.txt}}")
max_age=${given_age:-${MAX_AGE_HOURS:-48}}
image=dastkar-tools:${IMAGE_TAG:-latest}
pattern='dastkar-set-[0-9]{8}T[0-9]{6}Z'
umask 077
mkdir -p "$dir/sets" "$dir/record"
die() { echo "$*" >&2; exit 1; }
alarm() { echo "ALARM: $*" >&2; status=1; }
status=0

sftp_() { # batch commands on stdin; the server's key must already be in known_hosts
  # Not -q: it would hide why a connection was refused (a changed host key above all).
  sftp -b - -F /dev/null -o "UserKnownHostsFile=\"$dir/known_hosts\"" -o GlobalKnownHostsFile=/dev/null \
    -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=30 \
    -i "$dir/pull_key" -P "${PULL_PORT:-22}" "${PULL_USER:-dastkar-pull}@${PULL_HOST:?set PULL_HOST in $dir/offsite.env}"
}
intact() { # a set folder: the four parts, each listed once, and each matching
  [ "$(wc -l < "$1/SHA256SUMS")" = 4 ] &&
    [ "$(grep -xE '[0-9a-f]{64}  \./(db\.dump|media\.tar|private\.tar|manifest\.txt)\.age' "$1/SHA256SUMS" | cut -c67- | sort -u | wc -l)" = 4 ] &&
    (cd "$1" && sha256sum --check --quiet SHA256SUMS >/dev/null 2>&1)
}
# What is signed. The set's name is part of it, so an old set cannot pass as a newer one.
statement() { printf 'dastkar-set %s\n' "$1"; cat "$2/SHA256SUMS"; }
record_statement() { printf 'dastkar-record\n'; sha256sum < "$dir/record/security.log"; }
sign_() { ssh-keygen -q -Y sign -f "$dir/signing_key" -n dastkar-backup; }  # the statement on stdin
check() { ssh-keygen -Y verify -f "$dir/allowed_signers" -I owner -n dastkar-backup -s "$1" >/dev/null 2>&1; }

pull() {
  local listing names name here partial newest s age tmp old new=0 f
  listing=$(echo 'ls -1 backups' | sftp_) || die "the server could not be reached, or was not who it should be"
  names=$(grep -xE "backups/$pattern *" <<<"$listing" | grep -oE "$pattern" | sort -u || true)
  for name in $names; do
    here=$dir/sets/$name
    if [ -d "$here" ]; then
      if ! echo "get backups/$name/SHA256SUMS \"$dir/record/.sums\"" | sftp_ >/dev/null || ! cmp -s "$dir/record/.sums" "$here/SHA256SUMS"; then
        alarm "$name on the server differs from the copy here; the copy here is kept"
      fi
      rm -f "$dir/record/.sums"
      continue
    fi
    partial=$dir/sets/.partial-$name
    rm -rf -- "$partial"; mkdir "$partial"
    # Files are asked for by name: nothing the server says decides where anything is written.
    if for f in SHA256SUMS db.dump.age media.tar.age private.tar.age manifest.txt.age; do echo "get backups/$name/$f \"$partial/$f\""; done | sftp_ >/dev/null && intact "$partial"; then
      mv "$partial" "$here"; new=$((new + 1))
    else
      rm -rf -- "$partial"; alarm "$name is incomplete or damaged; nothing of it was kept"
    fi
  done

  newest=$(tail -n 1 <<<"$names")
  if [ -z "$newest" ]; then
    alarm "the server has no backup set"
  else
    s=${newest#dastkar-set-}
    age=$(( ($(date -u +%s) - $(date -u -d "${s:0:4}-${s:4:2}-${s:6:2}T${s:9:2}:${s:11:2}:${s:13:2}Z" +%s)) / 3600 ))
    [ "$age" -lt "$max_age" ] || alarm "the newest set is $age hours old: backups have stopped"
  fi

  tmp=$dir/record/.incoming; old=$dir/record/security.log
  if echo "get record/security.log \"$tmp\"" | sftp_ >/dev/null; then
    [ -z "$(tail -c 1 "$tmp")" ] || sed -i '$d' "$tmp"  # a line still being written is left for next time
    if [ -f "$old" ] && ! head -c "$(wc -c < "$old")" "$tmp" | cmp -s - "$old"; then
      mv "$tmp" "$old.rejected"
      alarm "the record was rewritten or shortened on the server; the copy here is kept, the new one is $old.rejected (expected once after a recovery: see docs/database-backup.md)"
    else
      cmp -s "$tmp" "$old" || rm -f "$old.sig"
      mv "$tmp" "$old"
    fi
  else
    alarm "the security record could not be fetched"
  fi
  echo "pulled: newest ${newest:-none}, new: $new"
}

sign() {
  local s name
  [ -f "$dir/signing_key" ] || die "no $dir/signing_key"
  for s in "$dir"/sets/dastkar-set-*; do
    [ -d "$s" ] && [ ! -f "$s/SIGNATURE" ] || continue
    name=$(basename "$s")
    if intact "$s" && docker run --rm -v "$s:/s:ro" -v "$identity:/id/identity.txt:ro" --entrypoint bash "$image" \
      -c 'set -e; for f in /s/*.age; do age --decrypt -i /id/identity.txt "$f" > /dev/null; done'; then
      if statement "$name" "$s" | sign_ > "$s/SIGNATURE.new"; then mv "$s/SIGNATURE.new" "$s/SIGNATURE"; echo "signed $name"
      else rm -f "$s/SIGNATURE.new"; die "signing failed"; fi
    else
      echo "NOT SIGNED $name: it is damaged, or your key does not open it" >&2; status=1
    fi
  done
  if [ -f "$dir/record/security.log" ]; then
    if record_statement | sign_ > "$dir/record/sig.new"; then mv "$dir/record/sig.new" "$dir/record/security.log.sig"; echo "signed the record"
    else rm -f "$dir/record/sig.new"; die "signing failed"; fi
  fi
}

verify() {
  local s name good=0
  for s in "$dir"/sets/dastkar-set-*; do
    [ -d "$s" ] || continue
    name=$(basename "$s")
    if [ -f "$s/SIGNATURE" ] && intact "$s" && statement "$name" "$s" | check "$s/SIGNATURE"; then good=$((good + 1))
    else echo "BAD or unsigned: $name" >&2; status=1; fi
  done
  if [ -f "$dir/record/security.log" ] && ! { [ -f "$dir/record/security.log.sig" ] && record_statement | check "$dir/record/security.log.sig"; }; then
    echo "BAD or unsigned: the security record" >&2; status=1
  fi
  echo "verified $good set(s)"
}

prepare_restore() {
  local name=${1:?name of the set} recipient=${2:?the new server\'s one-time public key} out=${3:?a folder for the prepared copy} s dest
  [[ "$name" =~ ^$pattern$ ]] || die "not a set name: $name"
  [[ "$recipient" =~ ^age1[0-9a-z]{58}$ ]] || die "that is not an age public key"
  s=$dir/sets/$name
  { [ -f "$s/SIGNATURE" ] && statement "$name" "$s" | check "$s/SIGNATURE" && intact "$s"; } || die "REFUSED: $name is not signed by you, or changed since"
  dest=$(win "$out")/$name
  [ ! -e "$dest" ] || die "$dest already exists"
  mkdir -p "$dest"
  # Plaintext exists only in the pipe between the two ages.
  docker run --rm -e "TO=$recipient" -v "$s:/in:ro" -v "$dest:/out" -v "$identity:/id/identity.txt:ro" --entrypoint bash "$image" -c \
    'set -euo pipefail; for f in /in/*.age; do age --decrypt -i /id/identity.txt "$f" | age -r "$TO" -o "/out/$(basename "$f")"; done; cd /out && sha256sum ./*.age > SHA256SUMS' \
    || { rm -rf -- "$dest"; die "the set could not be re-encrypted"; }
  statement "$name" "$dest" | sign_ > "$dest/SIGNATURE" || { rm -rf -- "$dest"; die "signing failed"; }
  echo "PREPARED $dest (copy this folder into the new server's BACKUP_DIR)"
}

case "${1:?pull|sign|verify|prepare-restore}" in
  pull) pull ;;
  sign) sign ;;
  verify) verify ;;
  prepare-restore) shift; prepare_restore "$@" ;;
  *) die "unknown command: $1" ;;
esac
exit $status
