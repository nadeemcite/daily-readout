#!/usr/bin/env bash
# Write the API's secrets to a tmpfs env file for `docker compose` (mode 600, gone on reboot).
# Values come from Google Secret Manager through the host's gcloud login, like the old app.
# Values are never printed. Usage: deploy/docker/secrets-env.sh [output-file]
set -euo pipefail
out="${1:-${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/readout/secrets.env}"
project="${READOUT_GCP_PROJECT:-nadeem-personal}"
here="$(cd "$(dirname "$0")/../.." && pwd)"
dotenv="$here/backend/.env"

# ENV_NAME=gsm_secret_name   (same mapping as backend/config.yaml `secrets:`)
map=(
  READOUT_DB_URL=readout_db_url
  READOUT_OPENAI_API_KEY=openai_api_key
  READOUT_OLLAMA_API_KEY=ollama_api_key
  READOUT_EDITION_TOKEN=readout_edition_token
  READOUT_ELEVENLABS_API_KEY=elevenlabs_api_key
  READOUT_TODOIST_TOKEN=todist_api_key
  GOOGLE_OAUTH_CLIENT_ID=google_oauth_client_id
  GOOGLE_OAUTH_CLIENT_SECRET=google_oauth_client_secret
)
optional=" READOUT_OLLAMA_API_KEY READOUT_ELEVENLABS_API_KEY READOUT_TODOIST_TOKEN "

umask 077
mkdir -p "$(dirname "$out")"
tmp="$(mktemp "$out.XXXXXX")"
trap 'rm -f "$tmp"' EXIT

from_dotenv() {  # KEY=value, KEY='value' or KEY="value" (quotes removed)
  [ -f "$dotenv" ] || return 0
  grep -E "^$1=" "$dotenv" | tail -1 | cut -d= -f2- | sed -E "s/^'(.*)'\$/\1/; s/^\"(.*)\"\$/\1/" || true
}

for pair in "${map[@]}"; do
  name="${pair%%=*}"; gsm="${pair#*=}"
  val="${!name:-}"
  [ -z "$val" ] && val="$(from_dotenv "$name")"
  [ -z "$val" ] && val="$(gcloud secrets versions access latest --secret="$gsm" --project="$project" 2>/dev/null || true)"
  if [ -z "$val" ]; then
    case "$optional" in *" $name "*) continue ;; esac
    echo "secrets-env: missing required secret for $name" >&2; exit 1
  fi
  case "$val" in *$'\n'*) echo "secrets-env: $name has a newline; not supported" >&2; exit 1 ;; esac
  printf '%s=%s\n' "$name" "$val" >> "$tmp"
done
# Session cookies stay valid across the switch: same derivation as the old app (no READOUT_SESSION_SECRET set).
printf 'READOUT_GCP_PROJECT=%s\n' "$project" >> "$tmp"
mv -f "$tmp" "$out"
trap - EXIT
echo "secrets-env: wrote $(wc -l < "$out") entries to $out"
