"""Loyalty HTTP: status, offline sync, silent toasts, admin ladder."""
from __future__ import annotations

import hmac

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse

from talking.identity import request_user_id
from talking.security import TokenBucket, client_ip
from talking.usage.ledger import UsageError


def _admin_ok(request: Request, settings) -> bool:
    token = (getattr(settings, "admin_token", "") or "").strip()
    if not token:
        return False
    given = (request.headers.get("x-admin-token") or request.headers.get("authorization") or "")
    given = given.replace("Bearer ", "").strip()
    if not given or len(given) != len(token):
        return False
    return hmac.compare_digest(given, token)


def register_loyalty(app: FastAPI, *, limiter: TokenBucket | None = None) -> None:
    s = app.state.settings
    svc = app.state.loyalty
    bucket = limiter or TokenBucket(30)

    def _uid(request: Request) -> str:
        return request_user_id(request)

    @app.get("/api/loyalty/me")
    def loyalty_me(request: Request):
        uid = _uid(request)
        toasts = False
        # Client opts in via query; default silent.
        q = (request.query_params.get("toasts") or "").strip().lower()
        if q in ("1", "true", "yes", "on"):
            toasts = True
        return svc.status(uid, include_toasts=toasts)

    @app.post("/api/loyalty/sync")
    async def loyalty_sync(request: Request):
        ip = client_ip(request)
        if not bucket.allow(f"loyalty:{ip}"):
            raise HTTPException(429, "rate limit")
        uid = _uid(request)
        data = {}
        try:
            data = await request.json()
        except Exception:
            data = {}
        try:
            seconds = float(data.get("seconds") or 0)
        except (TypeError, ValueError):
            raise HTTPException(400, "invalid_seconds")
        evidence = data.get("evidence") if isinstance(data.get("evidence"), dict) else {}
        try:
            out = svc.accrue(uid, seconds, source="offline", evidence=evidence)
        except UsageError as e:
            raise HTTPException(400, e.code)
        return {"ok": True, **out}

    @app.get("/api/loyalty/ladder")
    def loyalty_ladder():
        return {"ladder": svc.ladder.load()}

    @app.get("/admin/bonuses", response_class=HTMLResponse)
    def admin_bonuses_page(request: Request):
        if not (getattr(s, "admin_token", "") or "").strip():
            raise HTTPException(404, "admin_unconfigured")
        if not _admin_ok(request, s):
            raise HTTPException(401, "admin_token")
        rows = svc.ladder.load()
        items = "".join(
            f"<li>L{r['level']}: {r['hours']} h → {r['reward']['id']} ({r['reward']['type']})</li>"
            for r in rows
        )
        return HTMLResponse(
            "<!doctype html><meta charset=utf-8><title>Bonuses</title>"
            "<body style='font-family:system-ui;max-width:40rem;margin:2rem auto'>"
            "<h1>Bonuses</h1><p>PUT /api/admin/bonuses with header X-Admin-Token.</p>"
            f"<ul>{items}</ul></body>"
        )

    @app.get("/api/admin/bonuses")
    def admin_get(request: Request):
        if not (getattr(s, "admin_token", "") or "").strip():
            raise HTTPException(404, "admin_unconfigured")
        if not _admin_ok(request, s):
            raise HTTPException(401, "admin_token")
        return {"ladder": svc.ladder.load()}

    @app.put("/api/admin/bonuses")
    async def admin_put(request: Request):
        if not (getattr(s, "admin_token", "") or "").strip():
            raise HTTPException(404, "admin_unconfigured")
        if not _admin_ok(request, s):
            raise HTTPException(401, "admin_token")
        data = await request.json()
        rows = data.get("ladder") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise HTTPException(400, "ladder required")
        try:
            saved = svc.ladder.save(rows)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ladder": saved}
