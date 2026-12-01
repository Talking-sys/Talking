"""HTTP for ad-break timer and confirmation."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request

from talking.identity import request_user_id
from talking.security import TokenBucket, client_ip

from .service import AdsError


def register_ads(app: FastAPI, *, limiter: TokenBucket | None = None) -> None:
    ads = app.state.ads
    bucket = limiter or TokenBucket(40)

    def _uid(request: Request) -> str:
        return request_user_id(request)

    @app.get("/api/ads/status")
    def ads_status(request: Request):
        return ads.status(_uid(request))

    @app.post("/api/ads/break/start")
    def ads_start(request: Request):
        if not bucket.allow("ads:" + client_ip(request)):
            raise HTTPException(429, "rate limit")
        try:
            return ads.start(_uid(request))
        except AdsError as e:
            raise HTTPException(400, e.code)

    @app.post("/api/ads/break/skip")
    async def ads_skip(request: Request):
        data = await _json(request)
        try:
            return ads.skip(_uid(request), str(data.get("break_id") or ""))
        except AdsError as e:
            raise HTTPException(400, e.code)

    @app.post("/api/ads/break/complete")
    async def ads_complete(request: Request):
        data = await _json(request)
        try:
            return ads.complete_spot(_uid(request), str(data.get("break_id") or ""))
        except AdsError as e:
            raise HTTPException(400, e.code)

    @app.post("/api/ads/break/resume")
    async def ads_resume(request: Request):
        data = await _json(request)
        try:
            return ads.confirm_resume(_uid(request), str(data.get("break_id") or ""))
        except AdsError as e:
            raise HTTPException(400, e.code)


async def _json(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}
