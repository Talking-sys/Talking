"""Street-address detection in speech, optional Nominatim, navigation deep links.

Geocoding is off by default (local-first). Detection is on-device regex for
Russian and English street + house number. Proprietary map SDKs stay out of
this GPL tree.
"""
from .annotate import annotate_text
from .detect import AddressHit, find_addresses
from .geocode import GeocodeResult, NullGeocoder, NominatimGeocoder, build_geocoder
from .nav import nav_apps

__all__ = [
    "AddressHit",
    "GeocodeResult",
    "NominatimGeocoder",
    "NullGeocoder",
    "annotate_text",
    "build_geocoder",
    "find_addresses",
    "nav_apps",
]
