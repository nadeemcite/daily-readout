#!/usr/bin/env bash
# Daily copy of the readout database (custom-format pg_dump) in ~/backups/readout/daily, newest 14 kept.
# pg_dump runs in a throwaway container that matches the server's major version. The URL goes in through
# the environment, so it never shows up in a command line or a log.
# Restore: pg_restore --no-owner --no-privileges -d <empty database URL> <file>
set -euo pipefail
umask 077
root="$(cd "$(dirname "$0")/../.." && pwd)"
dest="${READOUT_BACKUP_DIR:-$HOME/backups/readout/daily}"
keep="${READOUT_BACKUP_KEEP:-14}"
image="postgres:18-alpine"
ca="${READOUT_DB_CA:-$HOME/.config/readout/do-ca.crt}"

if [ -z "${READOUT_DB_URL:-}" ]; then  # same source as the nightly job
  READOUT_DB_URL="$(grep -E '^READOUT_DB_URL=' "$root/backend/.env" | tail -1 | cut -d= -f2- | sed -E "s/^'(.*)'\$/\1/; s/^\"(.*)\"\$/\1/")"
fi
[ -n "$READOUT_DB_URL" ] || { echo "backup: READOUT_DB_URL is not set" >&2; exit 1; }
export READOUT_DB_URL

mkdir -p "$dest"
out="$dest/readout-$(date -u +%Y%m%dT%H%M%SZ).dump"
tmp="$out.part"
trap 'rm -f "$tmp"' EXIT
docker run --rm --network host -e READOUT_DB_URL -v "$ca:$ca:ro" "$image" \
  sh -c 'exec pg_dump --format=custom --no-owner --no-privileges "$READOUT_DB_URL"' > "$tmp"
# A dump that pg_restore can't list, or that has no editions table data, is not a backup.
docker run --rm -i "$image" pg_restore --list < "$tmp" | grep -q 'TABLE DATA .* editions' \
  || { echo "backup: the dump is not usable" >&2; exit 1; }
mv "$tmp" "$out"
trap - EXIT
# Only files this script made, oldest first, beyond the newest $keep.
find "$dest" -maxdepth 1 -type f -name 'readout-*.dump' | sort -r | tail -n "+$((keep + 1))" | xargs -r rm -f --
echo "backup: $(basename "$out") ($(stat -c %s "$out") bytes), $(find "$dest" -maxdepth 1 -name 'readout-*.dump' | wc -l) kept"
