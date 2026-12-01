"""HTTP for address detection / optional geocode. No PII in logs."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request

from talking.security import TokenBucket, client_ip

from .annotate import annotate_text
from .geocode import build_geocoder
from .nav import nav_apps


def register_geo(app: FastAPI, *, limiter: TokenBucket | None = None) -> None:
    s = app.state.settings
    geocoder = getattr(app.state, "geocoder", None) or build_geocoder(s)
    app.state.geocoder = geocoder
    bucket = limiter or TokenBucket(20, 60)

    @app.get("/api/geo/config")
    def geo_config():
        detect = bool(getattr(s, "address_detect", True))
        return {
            "detect": detect,
            "geocode_provider": geocoder.provider,
            "platforms": ["web", "ios", "android", "desktop"],
        }

    @app.post("/api/geo/annotate")
    async def geo_annotate(request: Request):
        if not bool(getattr(s, "address_detect", True)):
            return {"addresses": [], "detect": False}
        ip = client_ip(request)
        if not bucket.allow(f"geo:{ip}"):
            raise HTTPException(429, "rate limit")
        data = {}
        try:
            data = await request.json()
        except Exception:
            data = {}
        text = str(data.get("text") or "")[:2000]
        field = str(data.get("field") or "text")[:32]
        platform = str(data.get("platform") or "web")
        rows = annotate_text(text, geocoder=geocoder, platform=platform, field=field)
        return {"addresses": rows, "detect": True, "geocode_provider": geocoder.provider}

    @app.post("/api/geo/nav")
    async def geo_nav(request: Request):
        data = {}
        try:
            data = await request.json()
        except Exception:
            data = {}
        query = str(data.get("query") or data.get("text") or "")[:200]
        platform = str(data.get("platform") or "web")
        lat = data.get("lat")
        lon = data.get("lon")
        try:
            lat_f = float(lat) if lat is not None and lat != "" else None
            lon_f = float(lon) if lon is not None and lon != "" else None
        except (TypeError, ValueError):
            lat_f = lon_f = None
        return {"apps": nav_apps(query, lat=lat_f, lon=lon_f, platform=platform)}
