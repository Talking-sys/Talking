"""Optional geocoding. Default is off — no cloud lookup of spoken addresses.

Nominatim (OpenStreetMap) is the only built-in provider. It needs a valid
User-Agent with contact (Nominatim usage policy). Queries are not logged.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlparse

import httpx

from talking.unfurl.ssrf import is_blocked_ip, parse_literal_ip

log = logging.getLogger("talking.geo")

DEFAULT_NOMINATIM = "https://nominatim.openstreetmap.org/search"
MIN_INTERVAL_S = 1.05  # Nominatim asks for max 1 req/s


@dataclass(frozen=True)
class GeocodeResult:
    lat: float
    lon: float
    label: str
    provider: str


class Geocoder(Protocol):
    provider: str

    def geocode(self, query: str) -> GeocodeResult | None: ...


class NullGeocoder:
    provider = "off"

    def geocode(self, query: str) -> GeocodeResult | None:
        return None


class NominatimGeocoder:
    provider = "nominatim"

    def __init__(
        self,
        *,
        url: str = DEFAULT_NOMINATIM,
        user_agent: str = "",
        contact: str = "",
        timeout: float = 3.0,
        client: httpx.Client | None = None,
    ):
        self.url = (url or DEFAULT_NOMINATIM).rstrip("/")
        contact = (contact or "hateaboutyou111@icloud.com").strip()
        self.user_agent = user_agent or f"Talking/0.1 ({contact})"
        self.timeout = timeout
        self._client = client
        self._lock = threading.Lock()
        self._last = 0.0
        self._cache: dict[str, GeocodeResult | None] = {}

    def _key(self, query: str) -> str:
        return hashlib.sha256(query.strip().lower().encode("utf-8")).hexdigest()

    def geocode(self, query: str) -> GeocodeResult | None:
        q = (query or "").strip()
        if not q or len(q) > 200:
            return None
        key = self._key(q)
        if key in self._cache:
            return self._cache[key]
        try:
            hit = self._fetch(q)
        except Exception:
            log.warning("geocode failed query=%s", key[:12])
            hit = None
        self._cache[key] = hit
        return hit

    def _throttle(self) -> None:
        with self._lock:
            wait = MIN_INTERVAL_S - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()

    def _fetch(self, query: str) -> GeocodeResult | None:
        self._throttle()
        params = {"q": query, "format": "jsonv2", "limit": "1"}
        headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        client = self._client or httpx.Client(timeout=self.timeout, follow_redirects=False)
        owns = self._client is None
        try:
            r = client.get(self.url, params=params, headers=headers)
        finally:
            if owns:
                client.close()
        if r.status_code >= 400:
            return None
        try:
            body = r.json()
        except Exception:
            return None
        if not isinstance(body, list) or not body:
            return None
        row = body[0]
        if not isinstance(row, dict):
            return None
        try:
            lat = float(row.get("lat"))
            lon = float(row.get("lon"))
        except (TypeError, ValueError):
            return None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        label = str(row.get("display_name") or query)[:200]
        return GeocodeResult(lat=lat, lon=lon, label=label, provider="nominatim")


def _https_public(url: str) -> bool:
    try:
        p = urlparse(url)
    except Exception:
        return False
    if p.scheme.lower() != "https" or not p.netloc:
        return False
    host = (p.hostname or "").strip().lower()
    literal = parse_literal_ip(host) if host else None
    if literal is not None and is_blocked_ip(literal):
        return False
    return True


def build_geocoder(settings) -> Geocoder:
    name = (getattr(settings, "geocode_provider", "") or "off").strip().lower()
    if name in ("", "off", "none", "0", "false"):
        return NullGeocoder()
    if name != "nominatim":
        log.warning("unknown GEOCODE_PROVIDER; geocoding off")
        return NullGeocoder()
    url = (getattr(settings, "geocode_url", "") or DEFAULT_NOMINATIM).strip() or DEFAULT_NOMINATIM
    if not _https_public(url):
        log.warning("GEOCODE_URL refused (need public HTTPS)")
        return NullGeocoder()
    timeout = float(getattr(settings, "geocode_timeout_s", 3.0) or 3.0)
    contact = getattr(settings, "contact_email", "") or "hateaboutyou111@icloud.com"
    return NominatimGeocoder(url=url, contact=contact, timeout=timeout)
