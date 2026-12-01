"""Navigation-app deep links. No SDKs, no tracking pixels."""
from __future__ import annotations

from urllib.parse import quote_plus


def _q(text: str) -> str:
    return quote_plus((text or "").strip())


def nav_apps(
    query: str,
    *,
    lat: float | None = None,
    lon: float | None = None,
    platform: str = "web",
) -> list[dict]:
    """Return the apps this platform can open. Query is the spoken address."""
    q = (query or "").strip()
    if not q:
        return []
    enc = _q(q)
    has_ll = lat is not None and lon is not None
    ll = f"{lat},{lon}" if has_ll else ""
    plat = (platform or "web").strip().lower()
    if plat not in ("web", "ios", "android", "desktop"):
        plat = "web"

    apps: list[dict] = []

    def add(key: str, label: str, url: str, *, schemes: tuple[str, ...] = ()) -> None:
        apps.append({"id": key, "label": label, "url": url, "schemes": list(schemes)})

    if has_ll:
        add("google", "Google Maps", f"https://maps.google.com/?q={ll}({enc})",
            schemes=("comgooglemaps://",))
        add("yandex", "Яндекс Карты", f"https://yandex.ru/maps/?ll={lon},{lat}&z=17&text={enc}",
            schemes=("yandexmaps://",))
        add("yandexnavi", "Яндекс Навигатор",
            f"https://yandex.ru/maps/?rtext=~{lat},{lon}&rtt=auto",
            schemes=("yandexnavi://build_route_on_map?lat_to={}&lon_to={}".format(lat, lon),))
        add("waze", "Waze", f"https://waze.com/ul?ll={ll}&navigate=yes&q={enc}",
            schemes=("waze://",))
        add("twogis", "2GIS", f"https://2gis.ru/geo/{lon},{lat}",
            schemes=("dgis://2gis.ru/geo/{},{}".format(lon, lat),))
        if plat in ("ios", "web", "desktop"):
            add("apple", "Apple Maps", f"https://maps.apple.com/?ll={ll}&q={enc}",
                schemes=("maps://",))
    else:
        add("google", "Google Maps", f"https://maps.google.com/?q={enc}")
        add("yandex", "Яндекс Карты", f"https://yandex.ru/maps/?text={enc}")
        add("yandexnavi", "Яндекс Навигатор", f"https://yandex.ru/maps/?text={enc}")
        add("waze", "Waze", f"https://waze.com/ul?q={enc}&navigate=yes")
        add("twogis", "2GIS", f"https://2gis.ru/search/{enc}")
        if plat in ("ios", "web", "desktop"):
            add("apple", "Apple Maps", f"https://maps.apple.com/?q={enc}")

    if plat == "android":
        apps = [a for a in apps if a["id"] != "apple"]
    return apps
