# Production deploy

Copyright (C) 2026 hateaboutyouone. Contact: hateaboutyou111@icloud.com.

This is the working runbook for a **single-host Docker Compose** deploy
behind TLS (Cloudflare or another terminator). The long-term three-region
EKS layout in `docs/ROADMAP.md` M12 is **not** wired: no AWS account, OIDC
role, or cluster name exists in this repository, and none are invented here.

CI **does** have a real `deploy` job. It **skips with exit 0** until the
owner adds GitHub secrets and a host. It **never** deploys from a pull
request.

## What the owner must provide

Nothing in this list is in the repo. Do not paste secrets into PRs.

### GitHub Actions (repository secrets)

| Secret | Required for live deploy | Purpose |
|---|---|---|
| `DEPLOY_HOST` | **yes** | SSH hostname or IP of the compose host |
| `DEPLOY_SSH_KEY` | **yes** | Private key for `DEPLOY_USER` (PEM). Prefer ed25519. |
| `DEPLOY_USER` | no (default `talking`) | SSH user that can run `docker compose` |
| `DEPLOY_PATH` | no (default `/opt/talking`) | Directory that receives the tree + `.env.production` |
| `DEPLOY_PORT` | no (default `22`) | SSH port |
| `DEPLOY_SSH_KNOWN_HOSTS` | recommended | `ssh-keyscan` output; pins the host key |

Without `DEPLOY_HOST` **and** `DEPLOY_SSH_KEY`, the job prints a skip line
and succeeds. Live deploy runs only on **push to `main`**.

### On the host (once)

1. Docker Engine + Compose v2, git is not required (CI rsyncs the tree).
2. A user that can run `docker` (and SSH with the deploy key).
3. File **`${DEPLOY_PATH}/.env.production`**, copied from
   `.env.production.example` and filled in. CI will **not** overwrite it
   (`.env*` is excluded from rsync).
4. TLS in front of `127.0.0.1:8000` (Cloudflare tunnel, Caddy, nginx). The
   app binds loopback only in `docker-compose.prod.yml`.
5. Disk for Docker volumes (`appdata`, `pgdata`, `redisdata`).

EKS / Aurora / Global Accelerator remain a later cut. To switch the job to
AWS later, add an OIDC role (`AWS_ROLE_ARN`), cluster name, and replace the
rsync path in `scripts/ci-deploy.sh` — do not commit access keys.

## Required application secrets

`APP_ENV=production` **refuses to boot** unless these are set (see
`talking.auth.http.validate_auth_settings` and `talking.deploy`):

| Variable | Constraint |
|---|---|
| `APP_ENV` | `production` |
| `AUTH_MODE` | `accounts` (`local` is refused) |
| `APP_SECRET_KEY` | ≥ 32 characters |
| `LOG_SALT` | non-empty (hashed user ids in logs) |
| `DATABASE_URL` | Postgres URL matching `POSTGRES_*` |
| `SMS_PROVIDER` | `twilio` |
| `TWILIO_ACCOUNT_SID` | Twilio account |
| `TWILIO_AUTH_TOKEN` | Twilio auth token |
| `TWILIO_VERIFY_SERVICE_SID` | Verify service |
| `MAIL_PROVIDER` | `smtp` |
| `SMTP_HOST` | mail host |
| `SMTP_FROM` | From: address |

**Strongly recommended** (not refused at boot, but a public site is incomplete
without them): `PUBLIC_ORIGIN` (`https://…`), `DB_ENCRYPTION_KEY`,
`POSTGRES_PASSWORD`, `REDIS_URL`, `APP_CORS_ORIGINS`, `XAI_API_KEY`.

**Optional** (feature off until set): Sign in with Apple (`APPLE_CLIENT_ID`,
`APPLE_TEAM_ID`, `APPLE_KEY_ID`, `APPLE_PRIVATE_KEY` or `APPLE_PRIVATE_KEY_FILE`,
`APPLE_REDIRECT_URI`), Google OIDC (`GOOGLE_CLIENT_ID_WEB` /
`GOOGLE_CLIENT_SECRET_WEB` / `GOOGLE_CLIENT_ID_ANDROID` /
`GOOGLE_CLIENT_ID_IOS` + `GOOGLE_REDIRECT_URI`; **separate Cloud project from
development**), `SMTP_USERNAME` / `SMTP_PASSWORD`, `S3_*`,
`COMMERCIAL_API_*`, `ADMIN_TOKEN`, `ADS_ENABLED`, `SDK_API_KEYS`.

Generate keys locally; never commit them:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"   # APP_SECRET_KEY / LOG_SALT / ADMIN_TOKEN
python -c "import os,base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"  # DB_ENCRYPTION_KEY
```

Check a filled file **without printing values**:

```bash
set -a && source .env.production && set +a
python main.py check-prod
```

## First-time host setup

```bash
# on the host, as DEPLOY_USER
sudo mkdir -p /opt/talking
sudo chown "$USER:$USER" /opt/talking
cp .env.production.example /opt/talking/.env.production
# edit /opt/talking/.env.production — real secrets only here
```

After GitHub secrets exist, merge to `main`. The deploy job rsyncs the tree
and runs:

```text
docker compose -f docker-compose.prod.yml --env-file .env.production build
docker compose -f docker-compose.prod.yml --env-file .env.production run --rm --no-deps \
  --entrypoint python app -m alembic upgrade head
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --remove-orphans
```

The image entrypoint (`scripts/docker-entrypoint.sh`) also runs
`alembic upgrade head` when `DATABASE_URL` is set, so a manual
`docker compose up` still migrates.

## Manual deploy (no CI)

```bash
cp .env.production.example .env.production   # fill secrets
python main.py check-prod
docker compose -f docker-compose.prod.yml --env-file .env.production up --build -d
# schema: wait for postgres healthy, then:
docker compose -f docker-compose.prod.yml --env-file .env.production run --rm --no-deps \
  --entrypoint python app -m alembic upgrade head
# or, from a venv with DATABASE_URL:
python main.py migrate
```

Development compose remains `docker compose up` (`docker-compose.yml`) and
must not use `APP_ENV=production`.

## Migrations

Auth tables live in `alembic/versions/` (`001` … `004` as of this PR).
Production **must** reach `head` before serving traffic.

| Command | When |
|---|---|
| `python main.py migrate` | venv, `DATABASE_URL` in the environment |
| `python -m alembic upgrade head` | same |
| image entrypoint | every container start unless `SKIP_MIGRATIONS=1` |
| CI remote `compose run … alembic upgrade head` | every live deploy |

`AUTH_MODE=accounts` will not start without Postgres. Empty `DATABASE_URL`
skips the entrypoint migrate (local file mode only — not production).

## Health

- App: `GET http://127.0.0.1:8000/healthz` (compose healthcheck).
- Publish **only** via the TLS terminator, not `0.0.0.0:8000`.
- OpenAPI (`/docs`) is disabled when `APP_ENV=production`.

## What this does not do

- No AWS/EKS/Cloudflare API calls (no accounts in this repo).
- No credentials are generated or committed.
- No anonymous users: production is `AUTH_MODE=accounts`.
- Proprietary ad networks stay behind `ADS_SOURCE_URL` (see `docs/ADS.md`).
