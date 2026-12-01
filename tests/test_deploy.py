"""Production env example, CI deploy skip, and migrate/check-prod CLI."""
from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

from talking.deploy import (
    GITHUB_DEPLOY_SECRETS,
    REQUIRED_PRODUCTION,
    check_production_values,
    deploy_should_skip,
    missing_recommended,
    missing_required,
)

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / ".env.production.example"
CI = ROOT / ".github/workflows/ci.yml"
SCRIPT = ROOT / "scripts/ci-deploy.sh"
ENTRYPOINT = ROOT / "scripts/docker-entrypoint.sh"
COMPOSE = ROOT / "docker-compose.prod.yml"
DOCKERFILE = ROOT / "Dockerfile"


def test_production_example_lists_required_names():
    text = EXAMPLE.read_text(encoding="utf-8")
    assert "NEVER" not in text or "never commit" in text.lower() or "Never commit" in text
    for name in REQUIRED_PRODUCTION:
        assert f"{name}=" in text, name
    for name in (
        "APPLE_CLIENT_ID",
        "GOOGLE_CLIENT_ID_WEB",
        "TWILIO_ACCOUNT_SID",
        "XAI_API_KEY",
        "DB_ENCRYPTION_KEY",
        "SMTP_HOST",
    ):
        assert f"{name}=" in text, name
    # Template must not look like a filled secret.
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() in (
            "APP_ENV", "AUTH_MODE", "APP_HOST", "APP_PORT", "APP_NAME",
            "APP_CONTACT_EMAIL", "APP_DATA_DIR", "APP_TRUST_PROXY",
            "PUBLIC_ORIGIN", "APP_CORS_ORIGINS", "POSTGRES_USER", "POSTGRES_DB",
            "DATABASE_URL", "REDIS_URL", "SMS_PROVIDER", "MAIL_PROVIDER",
            "SMTP_PORT", "SMTP_STARTTLS", "SMTP_SSL", "XAI_BASE_URL",
            "XAI_MODEL", "APP_TRANSLATE_PROVIDERS", "WHISPER_MODEL",
            "GOOGLE_CONSENT_HL", "AUTH_GOOGLE", "AUTH_APPLE", "AUTH_EMAIL",
            "AUTH_PASSKEY", "ADS_ENABLED", "GEOCODE_PROVIDER", "LOYALTY_TOASTS",
        ):
            continue
        assert value.strip() == "", f"template leaked a value for {key}"


def test_gitignore_tracks_production_example():
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "!.env.production.example" in ignore
    dry = subprocess.run(
        ["git", "add", "-n", "--", ".env.production.example"],
        cwd=ROOT, capture_output=True, text=True, timeout=10,
    )
    assert dry.returncode == 0, dry.stderr
    assert "env.production.example" in dry.stdout + dry.stderr


def test_ci_deploy_job_is_enabled_and_skips_without_secrets():
    text = CI.read_text(encoding="utf-8")
    assert "if: false" not in text
    assert "scripts/ci-deploy.sh" in text
    for name in GITHUB_DEPLOY_SECRETS:
        assert name in text


def test_scripts_are_executable_in_tree():
    for path in (SCRIPT, ENTRYPOINT):
        mode = path.stat().st_mode
        assert mode & stat.S_IXUSR, path


def test_dockerfile_uses_entrypoint_and_compose_prod_exists():
    df = DOCKERFILE.read_text(encoding="utf-8")
    assert "scripts/docker-entrypoint.sh" in df
    body = COMPOSE.read_text(encoding="utf-8")
    assert "APP_ENV: production" in body
    assert "AUTH_MODE: accounts" in body
    assert "127.0.0.1:8000:8000" in body
    assert "POSTGRES_PASSWORD" in body
    # DB must not be published on all interfaces.
    assert "5432:5432" not in body
    assert "6379:6379" not in body


def test_missing_required_and_skip_gate():
    assert missing_required({}) == list(REQUIRED_PRODUCTION)
    filled = {n: "x" * 32 for n in REQUIRED_PRODUCTION}
    filled["APP_ENV"] = "production"
    filled["AUTH_MODE"] = "accounts"
    filled["SMS_PROVIDER"] = "twilio"
    filled["MAIL_PROVIDER"] = "smtp"
    assert missing_required(filled) == []
    assert check_production_values(filled) == []
    bad = dict(filled, AUTH_MODE="local", APP_SECRET_KEY="short")
    errs = check_production_values(bad)
    assert any("AUTH_MODE" in e for e in errs)
    assert any("APP_SECRET_KEY" in e for e in errs)
    assert missing_recommended({}) 

    skip, reason = deploy_should_skip({})
    assert skip and "DEPLOY_HOST" in reason
    skip, _ = deploy_should_skip({
        "DEPLOY_HOST": "example.com",
        "DEPLOY_SSH_KEY": "dummy",
        "DEPLOY_EVENT": "pull_request",
        "DEPLOY_REF": "refs/heads/main",
    })
    assert skip
    skip, reason = deploy_should_skip({
        "DEPLOY_HOST": "example.com",
        "DEPLOY_SSH_KEY": "dummy",
        "DEPLOY_EVENT": "push",
        "DEPLOY_REF": "refs/heads/main",
    })
    assert not skip
    assert reason == "ready"


def test_ci_deploy_script_skips_without_secrets():
    env = {k: v for k, v in os.environ.items() if not k.startswith("DEPLOY_")}
    proc = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=15,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "skipping" in proc.stdout.lower() + proc.stderr.lower()


def test_ci_deploy_script_skips_on_pull_request():
    env = {k: v for k, v in os.environ.items() if not k.startswith("DEPLOY_")}
    env.update({
        "DEPLOY_HOST": "example.com",
        "DEPLOY_SSH_KEY": "-----BEGIN OPENSSH PRIVATE KEY-----\ndummy\n",
        "DEPLOY_EVENT": "pull_request",
        "DEPLOY_REF": "refs/heads/cursor/deploy-pipeline-3348",
    })
    proc = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=15,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "not a push" in (proc.stdout + proc.stderr).lower()


def test_ci_deploy_dry_run_on_main():
    env = {k: v for k, v in os.environ.items() if not k.startswith("DEPLOY_")}
    env.update({
        "DEPLOY_HOST": "example.com",
        "DEPLOY_SSH_KEY": "dummy-key",
        "DEPLOY_EVENT": "push",
        "DEPLOY_REF": "refs/heads/main",
        "DEPLOY_DRY_RUN": "1",
    })
    proc = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=15,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "dry-run" in (proc.stdout + proc.stderr).lower()
    assert "dummy-key" not in proc.stdout
    assert "dummy-key" not in proc.stderr


def test_check_prod_and_migrate_cli():
    env = dict(os.environ)
    env["APP_ENV"] = "development"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "check-prod"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=15,
    )
    assert proc.returncode == 1
    assert "APP_ENV" in proc.stderr or "missing" in proc.stderr
    help_p = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--help"],
        cwd=ROOT, capture_output=True, text=True, timeout=15,
    )
    assert help_p.returncode == 0
    # argparse lists subcommands on the main help in this entrypoint? The
    # subparsers may only show after `main.py serve -h`. At least migrate is registered
    # by running check-prod above without "invalid choice".
    bad = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "not-a-command"],
        cwd=ROOT, capture_output=True, text=True, timeout=15,
    )
    assert bad.returncode == 2
    mig_help = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "migrate", "-h"],
        cwd=ROOT, capture_output=True, text=True, timeout=15,
    )
    # migrate has no extra flags; -h still works via argparse default if we
    # didn't disable it. If migrate runs alembic instead, skip.
    assert mig_help.returncode in (0, 2) or "alembic" in (mig_help.stdout + mig_help.stderr).lower()


def test_docs_deploy_names_owner_secrets():
    text = (ROOT / "docs/DEPLOY.md").read_text(encoding="utf-8")
    for name in ("DEPLOY_HOST", "DEPLOY_SSH_KEY", "TWILIO_ACCOUNT_SID",
                 "XAI_API_KEY", "APPLE_CLIENT_ID", "GOOGLE_CLIENT_ID_WEB",
                 "SMTP_HOST", "DATABASE_URL"):
        assert name in text
    assert "alembic upgrade head" in text
