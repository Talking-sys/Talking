#!/usr/bin/env bash
# GitHub Actions deploy step. Exits 0 (skip) when host/secrets are unset or
# the event is not a push to main. Never prints secret values.
set -euo pipefail

log() { echo "[deploy] $*"; }

HOST="${DEPLOY_HOST:-}"
KEY="${DEPLOY_SSH_KEY:-}"
USER="${DEPLOY_USER:-talking}"
PORT="${DEPLOY_PORT:-22}"
REMOTE_PATH="${DEPLOY_PATH:-/opt/talking}"
EVENT="${DEPLOY_EVENT:-}"
REF="${DEPLOY_REF:-}"

if [[ -z "$HOST" || -z "$KEY" ]]; then
  log "DEPLOY_HOST / DEPLOY_SSH_KEY unset — skipping (pipeline ready; owner must add GitHub secrets)."
  exit 0
fi

if [[ -n "$EVENT" && "$EVENT" != "push" ]]; then
  log "not a push (${EVENT}) — skipping live deploy"
  exit 0
fi

if [[ -n "$REF" && "$REF" != "refs/heads/main" ]]; then
  log "not main (${REF}) — skipping live deploy"
  exit 0
fi

if [[ "${DEPLOY_DRY_RUN:-}" == "1" ]]; then
  log "dry-run: would rsync to ${USER}@${HOST}:${REMOTE_PATH} and run docker compose -f docker-compose.prod.yml up"
  exit 0
fi

umask 077
KEYFILE="$(mktemp)"
KNOWN="$(mktemp)"
cleanup() { rm -f "$KEYFILE" "$KNOWN"; }
trap cleanup EXIT

# Keep the key off argv and out of logs. Accept a key that was stored with
# literal "\n" sequences (GitHub UI paste) or real newlines.
printf '%s\n' "$KEY" | sed 's/\\n/\n/g' > "$KEYFILE"
chmod 600 "$KEYFILE"

SSH_OPTS=(-i "$KEYFILE" -p "$PORT" -o BatchMode=yes -o IdentitiesOnly=yes)
if [[ -n "${DEPLOY_SSH_KNOWN_HOSTS:-}" ]]; then
  printf '%s\n' "$DEPLOY_SSH_KNOWN_HOSTS" > "$KNOWN"
  SSH_OPTS+=(-o "UserKnownHostsFile=$KNOWN" -o StrictHostKeyChecking=yes)
else
  log "DEPLOY_SSH_KNOWN_HOSTS unset — using accept-new (set the secret to pin the host key)."
  SSH_OPTS+=(-o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$KNOWN")
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

log "syncing tree to ${USER}@${HOST}:${REMOTE_PATH}"
ssh "${SSH_OPTS[@]}" "${USER}@${HOST}" "mkdir -p '${REMOTE_PATH}'"
rsync -az --delete \
  -e "ssh ${SSH_OPTS[*]}" \
  --filter 'P .env' \
  --filter 'P .env.production' \
  --filter 'P data/' \
  --exclude '.git/' \
  --exclude '.venv/' \
  --exclude 'data/' \
  --exclude '.env' \
  --exclude '.env.*' \
  --exclude '__pycache__/' \
  --exclude '.pytest_cache/' \
  --exclude 'whisper-models/' \
  ./ "${USER}@${HOST}:${REMOTE_PATH}/"

log "compose up on host (migrations run in the app entrypoint)"
ssh "${SSH_OPTS[@]}" "${USER}@${HOST}" \
  "cd '${REMOTE_PATH}' && \
   if [ ! -f .env.production ]; then echo '[deploy] missing ${REMOTE_PATH}/.env.production on host' >&2; exit 2; fi && \
   docker compose -f docker-compose.prod.yml --env-file .env.production build && \
   docker compose -f docker-compose.prod.yml --env-file .env.production run --rm --no-deps --entrypoint python app -m alembic upgrade head && \
   docker compose -f docker-compose.prod.yml --env-file .env.production up -d --remove-orphans"

log "done"
