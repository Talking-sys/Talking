"""Street + house number detection (RU/EN) and optional geocode."""
from __future__ import annotations

from talking.geo.annotate import annotate_text
from talking.geo.detect import find_addresses
from talking.geo.geocode import NominatimGeocoder, NullGeocoder
from talking.geo.nav import nav_apps


def _texts(hits):
    return [h.text for h in hits]


def test_russian_type_then_name():
    hits = find_addresses("Встретимся на улице Тверская дом 7 вечером")
    assert len(hits) == 1
    assert hits[0].lang == "ru"
    assert hits[0].house == "7"
    assert "Тверская" in hits[0].street


def test_russian_abbreviation_and_letter():
    hits = find_addresses("ул. Арбат, 12А")
    assert len(hits) == 1
    assert hits[0].house.upper() == "12А"


def test_russian_name_then_type():
    hits = find_addresses("Идите по Тверской улице 15")
    assert len(hits) == 1
    assert hits[0].house == "15"


def test_russian_prepositional_type():
    hits = find_addresses("Встретимся на улице Тверская дом 7 вечером")
    assert hits and hits[0].house == "7"


def test_english_number_first():
    hits = find_addresses("Meet me at 221B Baker Street please")
    assert len(hits) == 1
    assert hits[0].lang == "en"
    assert hits[0].house.upper() == "221B"
    assert "Baker" in hits[0].street


def test_english_name_then_number():
    hits = find_addresses("Oxford Street 15 is closed")
    assert len(hits) == 1
    assert hits[0].house == "15"


def test_no_false_positive_without_house():
    assert find_addresses("мы на улице Тверская") == []
    assert find_addresses("I like Baker Street movies") == []


def test_two_addresses_in_one_utterance():
    hits = find_addresses("From 10 Downing Street to улица Арбат 1")
    assert len(hits) == 2


def test_null_geocoder_still_offers_query_links():
    rows = annotate_text("221B Baker Street", geocoder=NullGeocoder())
    assert len(rows) == 1
    assert rows[0]["geocoded"] is False
    assert rows[0]["apps"]
    ids = {a["id"] for a in rows[0]["apps"]}
    assert "google" in ids
    assert "yandex" in ids
    assert "waze" in ids
    assert "twogis" in ids


def test_failed_nominatim_is_gray_no_link():
    class Miss:
        provider = "nominatim"

        def geocode(self, query: str):
            return None

    rows = annotate_text("улица Тверская дом 7", geocoder=Miss())
    assert rows[0]["geocoded"] is False
    assert rows[0]["apps"] == []


def test_geocoded_gets_coords_and_apple_on_ios():
    class Hit:
        provider = "nominatim"

        def geocode(self, query: str):
            from talking.geo.geocode import GeocodeResult
            return GeocodeResult(55.75, 37.61, "Tverskaya", "nominatim")

    rows = annotate_text("улица Тверская дом 7", geocoder=Hit(), platform="ios")
    assert rows[0]["geocoded"] is True
    assert rows[0]["lat"] == 55.75
    ids = {a["id"] for a in rows[0]["apps"]}
    assert "apple" in ids
    android = annotate_text("улица Тверская дом 7", geocoder=Hit(), platform="android")
    assert "apple" not in {a["id"] for a in android[0]["apps"]}


def test_nav_apps_query_only():
    apps = nav_apps("Baker Street 221", platform="web")
    assert any("maps.google.com" in a["url"] for a in apps)
    assert any("yandex.ru/maps" in a["url"] for a in apps)


def test_nominatim_uses_user_agent(monkeypatch):
    import httpx

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["ua"] = request.headers.get("user-agent")
        seen["q"] = str(request.url)
        return httpx.Response(
            200,
            json=[{"lat": "51.5", "lon": "-0.1", "display_name": "Baker Street"}],
        )

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    geo = NominatimGeocoder(client=client, contact="hateaboutyou111@icloud.com")
    hit = geo.geocode("221B Baker Street")
    assert hit is not None
    assert "Talking" in seen["ua"]
    assert "hateaboutyou111@icloud.com" in seen["ua"]
    assert hit.lat == 51.5
