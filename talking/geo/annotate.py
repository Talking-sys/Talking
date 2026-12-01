"""Attach detected (and optionally geocoded) addresses to a speech payload."""
from __future__ import annotations

from .detect import find_addresses
from .geocode import Geocoder, NullGeocoder
from .nav import nav_apps


def annotate_text(
    text: str,
    *,
    geocoder: Geocoder | None = None,
    platform: str = "web",
    field: str = "text",
) -> list[dict]:
    """Return public address dicts for one string. Empty if none found."""
    geo = geocoder or NullGeocoder()
    out: list[dict] = []
    for hit in find_addresses(text or ""):
        row = hit.to_public()
        row["field"] = field
        result = geo.geocode(hit.text)
        if result is not None:
            row["geocoded"] = True
            row["lat"] = result.lat
            row["lon"] = result.lon
            row["label"] = result.label
            row["geocode_provider"] = result.provider
        else:
            row["geocoded"] = False
            row["lat"] = None
            row["lon"] = None
            # Query-based deep links when we did not (or could not) geocode.
            # A configured geocoder that returned nothing is "cannot be geocoded":
            # no link. Null geocoder (off) still offers query links — the maps
            # app searches locally, our server never saw the address.
            if geo.provider != "off":
                row["apps"] = []
                out.append(row)
                continue
        row["apps"] = nav_apps(
            hit.text, lat=row.get("lat"), lon=row.get("lon"), platform=platform,
        )
        out.append(row)
    return out


def annotate_payload(payload: dict, *, geocoder: Geocoder | None = None, platform: str = "web") -> dict:
    """Add ``addresses`` covering ``text`` and ``translation`` without mutating originals."""
    text = str(payload.get("text") or "")
    translation = str(payload.get("translation") or "")
    rows = annotate_text(text, geocoder=geocoder, platform=platform, field="text")
    if translation and translation != text:
        rows.extend(annotate_text(translation, geocoder=geocoder, platform=platform, field="translation"))
    if rows:
        payload = dict(payload)
        payload["addresses"] = rows
    return payload
