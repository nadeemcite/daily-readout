#!/usr/bin/env bash
# Pull Readout secrets from Google Secret Manager, build the Postgres URL, store it as
# secret readout_db_url, and write a chmod-600 .env (gitignored).
#
# - Reads: digital_ocean_db_host/port/username/password, digital-ocean-cred (DB CA cert),
#          todist_api_key (sic).
# - Never prints, echoes or logs a secret value or the URL (only secret NAMES and OK/FAILED).
# - CA certificate goes to a chmod-600 file OUTSIDE the repo.
# - Keeps any other keys already in .env.
#
# Flags: --no-store   don't create/update the readout_db_url secret
# Overrides: GCLOUD_BIN, GCP_PROJECT, READOUT_ENV_FILE, READOUT_CA_PATH.
set +x
set -u
set -o pipefail
umask 077

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(dirname "$HERE")"
GCLOUD_BIN="${GCLOUD_BIN:-gcloud}"
GCP_PROJECT="${GCP_PROJECT:-nadeem-personal}"
ENV_FILE="${READOUT_ENV_FILE:-$REPO/.env}"
CA_PATH="${READOUT_CA_PATH:-$HOME/.config/readout/do-ca.crt}"
DB_NAME="readout"
URL_SECRET="readout_db_url"
STORE=1
[ "${1:-}" = "--no-store" ] && STORE=0

fail() { echo "deploy_env: $*" >&2; exit 1; }

fetch() {
  local name="$1" var="$2" val
  if ! val="$("$GCLOUD_BIN" secrets versions access latest --secret="$name" \
        --project="$GCP_PROJECT" 2>/dev/null)"; then
    fail "read secret $name: FAILED"
  fi
  [ -n "$val" ] || fail "secret $name is empty: FAILED"
  printf -v "$var" '%s' "$val"
  echo "deploy_env: read secret $name: OK"
}

fetch digital_ocean_db_host     S_DB_HOST
fetch digital_ocean_db_port     S_DB_PORT
fetch digital_ocean_db_username S_DB_USER
fetch digital_ocean_db_password S_DB_PASSWORD
fetch digital-ocean-cred        S_DB_CA
fetch todist_api_key            S_TODOIST

case "$S_DB_CA" in
  "-----BEGIN CERTIFICATE-----"*) ;;
  *) fail "secret digital-ocean-cred is not a PEM certificate: FAILED" ;;
esac

mkdir -p "$(dirname "$CA_PATH")"
chmod 700 "$(dirname "$CA_PATH")" 2>/dev/null || true
printf '%s\n' "$S_DB_CA" > "$CA_PATH"
chmod 600 "$CA_PATH"
echo "deploy_env: wrote CA certificate file (mode 600, outside the repo): OK"

# Build the URL in Python (values via env, never argv); URL-encode user and password.
export S_DB_HOST S_DB_PORT S_DB_USER S_DB_PASSWORD
export R_DB_NAME="$DB_NAME" R_CA_PATH="$CA_PATH"
DB_URL="$(python3 -I -c '
import os
from urllib.parse import quote
e = os.environ
print("postgresql://%s:%s@%s:%s/%s?sslmode=verify-full&sslrootcert=%s" % (
    quote(e["S_DB_USER"], safe=""), quote(e["S_DB_PASSWORD"], safe=""),
    e["S_DB_HOST"], e["S_DB_PORT"], e["R_DB_NAME"], quote(e["R_CA_PATH"], safe="/")))
')" || fail "build DB URL: FAILED"
unset S_DB_PASSWORD

if [ "$STORE" = 1 ]; then
  if "$GCLOUD_BIN" secrets describe "$URL_SECRET" --project="$GCP_PROJECT" >/dev/null 2>&1; then
    printf '%s' "$DB_URL" | "$GCLOUD_BIN" secrets versions add "$URL_SECRET" \
      --project="$GCP_PROJECT" --data-file=- >/dev/null 2>&1 \
      && echo "deploy_env: added new version of secret $URL_SECRET: OK" \
      || fail "add version to secret $URL_SECRET: FAILED"
  else
    printf '%s' "$DB_URL" | "$GCLOUD_BIN" secrets create "$URL_SECRET" \
      --project="$GCP_PROJECT" --replication-policy=automatic --data-file=- >/dev/null 2>&1 \
      && echo "deploy_env: created secret $URL_SECRET: OK" \
      || fail "create secret $URL_SECRET: FAILED"
  fi
fi

export R_DB_URL="$DB_URL" S_TODOIST R_ENV_FILE="$ENV_FILE" R_GCP_PROJECT="$GCP_PROJECT"
python3 -I - <<'PY' || fail "write .env: FAILED"
import os, stat
from pathlib import Path

path = Path(os.environ["R_ENV_FILE"])
managed = {
    "READOUT_GCP_PROJECT": os.environ["R_GCP_PROJECT"],
    "READOUT_DB_URL": os.environ["R_DB_URL"],
    "READOUT_TODOIST_TOKEN": os.environ["S_TODOIST"],
}

def quote(v: str) -> str:
    if any(c in v for c in "\n\r'"):
        raise SystemExit("a secret contains a character that cannot be stored in .env")
    return "'" + v + "'"

kept = []
for line in (path.read_text().splitlines() if path.exists() else []):
    key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
    if key not in managed:
        kept.append(line)
out = kept + [f"{k}={quote(v)}" for k, v in managed.items()]
tmp = path.with_name(path.name + ".tmp")
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as fh:
    fh.write("\n".join(out) + "\n")
os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
os.replace(tmp, path)
print("deploy_env: wrote .env (mode 600), %d managed keys: OK" % len(managed))
PY
chmod 600 "$ENV_FILE"
echo "deploy_env: done"
