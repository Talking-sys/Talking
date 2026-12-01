"""Production env checklist and CI deploy gate. Never prints secret values."""
from __future__ import annotations

from collections.abc import Mapping

# Refused by talking.auth.http.validate_auth_settings when APP_ENV=production.
REQUIRED_PRODUCTION = (
    "APP_ENV",
    "APP_SECRET_KEY",
    "LOG_SALT",
    "DATABASE_URL",
    "AUTH_MODE",
    "SMS_PROVIDER",
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_VERIFY_SERVICE_SID",
    "MAIL_PROVIDER",
    "SMTP_HOST",
    "SMTP_FROM",
)

# Not refused at boot, but a hosted deploy without them is incomplete.
RECOMMENDED_PRODUCTION = (
    "PUBLIC_ORIGIN",
    "DB_ENCRYPTION_KEY",
    "POSTGRES_PASSWORD",
    "XAI_API_KEY",
    "REDIS_URL",
    "APP_CORS_ORIGINS",
)

# GitHub Actions secrets that turn the deploy job from skip into a live push.
GITHUB_DEPLOY_SECRETS = (
    "DEPLOY_HOST",
    "DEPLOY_SSH_KEY",
)

OPTIONAL_DOCUMENTED = (
    "DEPLOY_USER",
    "DEPLOY_PATH",
    "DEPLOY_PORT",
    "DEPLOY_SSH_KNOWN_HOSTS",
    "APPLE_CLIENT_ID",
    "APPLE_TEAM_ID",
    "APPLE_KEY_ID",
    "APPLE_PRIVATE_KEY",
    "APPLE_PRIVATE_KEY_FILE",
    "APPLE_REDIRECT_URI",
    "GOOGLE_CLIENT_ID_WEB",
    "GOOGLE_CLIENT_SECRET_WEB",
    "GOOGLE_CLIENT_ID_ANDROID",
    "GOOGLE_CLIENT_ID_IOS",
    "GOOGLE_REDIRECT_URI",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "S3_ENDPOINT",
    "S3_BUCKET",
    "S3_ACCESS_KEY",
    "S3_SECRET_KEY",
    "COMMERCIAL_API_URL",
    "COMMERCIAL_API_TOKEN",
    "ADMIN_TOKEN",
    "ADS_ENABLED",
)


def _present(env: Mapping[str, str], name: str) -> bool:
    return bool((env.get(name) or "").strip())


def missing_required(env: Mapping[str, str]) -> list[str]:
    return [name for name in REQUIRED_PRODUCTION if not _present(env, name)]


def missing_recommended(env: Mapping[str, str]) -> list[str]:
    return [name for name in RECOMMENDED_PRODUCTION if not _present(env, name)]


def check_production_values(env: Mapping[str, str]) -> list[str]:
    """Semantic checks that do not echo values. Empty list = ok to boot."""
    errors: list[str] = []
    errors.extend(f"missing {n}" for n in missing_required(env))
    app_env = (env.get("APP_ENV") or "").strip().lower()
    if app_env and app_env not in ("production", "prod"):
        errors.append("APP_ENV must be production")
    mode = (env.get("AUTH_MODE") or "").strip().lower()
    if mode and mode != "accounts":
        errors.append("AUTH_MODE=local is refused in production; use accounts")
    secret = env.get("APP_SECRET_KEY") or ""
    if secret.strip() and len(secret) < 32:
        errors.append("APP_SECRET_KEY must be at least 32 characters")
    sms = (env.get("SMS_PROVIDER") or "").strip().lower()
    if sms and sms not in ("twilio", "twilio_verify"):
        errors.append("SMS_PROVIDER must be twilio in production")
    mail = (env.get("MAIL_PROVIDER") or "").strip().lower()
    if mail and mail != "smtp":
        errors.append("MAIL_PROVIDER must be smtp in production")
    origin = (env.get("PUBLIC_ORIGIN") or "").strip()
    if origin and not origin.lower().startswith("https://"):
        errors.append("PUBLIC_ORIGIN must be https://")
    return errors


def deploy_should_skip(env: Mapping[str, str]) -> tuple[bool, str]:
    """Return (skip, reason). Live deploy only on push to main with host+key."""
    host = (env.get("DEPLOY_HOST") or "").strip()
    key = (env.get("DEPLOY_SSH_KEY") or "").strip()
    if not host or not key:
        return True, "DEPLOY_HOST / DEPLOY_SSH_KEY unset — skipping (pipeline ready)"
    event = (env.get("DEPLOY_EVENT") or "").strip()
    ref = (env.get("DEPLOY_REF") or "").strip()
    if event and event != "push":
        return True, f"not a push ({event}) — skipping live deploy"
    if ref and ref != "refs/heads/main":
        return True, f"not main ({ref}) — skipping live deploy"
    return False, "ready"
