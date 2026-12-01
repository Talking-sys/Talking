"""HTTP + speech-pipeline address annotation."""
from __future__ import annotations

import numpy as np

from talking.config import Settings
from talking.engine import Engine
from talking.geo.geocode import NullGeocoder
from talking.stt import FakeSTTEngine
from talking.translate import Translator


def test_geo_config_defaults(make_client):
    c = make_client()
    r = c.get("/api/geo/config")
    assert r.status_code == 200
    body = r.json()
    assert body["detect"] is True
    assert body["geocode_provider"] == "off"


def test_annotate_endpoint(make_client):
    c = make_client()
    r = c.post("/api/geo/annotate", json={"text": "Meet at 10 Downing Street", "platform": "web"})
    assert r.status_code == 200
    rows = r.json()["addresses"]
    assert len(rows) == 1
    assert rows[0]["geocoded"] is False
    assert rows[0]["apps"]


def test_annotate_off(make_client):
    c = make_client(env={"ADDRESS_DETECT": "0"})
    r = c.post("/api/geo/annotate", json={"text": "10 Downing Street"})
    assert r.json()["addresses"] == []
    assert r.json()["detect"] is False


def test_nav_endpoint(make_client):
    c = make_client()
    r = c.post("/api/geo/nav", json={"query": "улица Арбат 1", "platform": "android"})
    ids = {a["id"] for a in r.json()["apps"]}
    assert "google" in ids
    assert "apple" not in ids


def test_settings_exposes_geo_flags(make_client):
    st = make_client().get("/api/settings").json()
    assert st["address_detect"] is True
    assert st["geocode_provider"] == "off"


def test_engine_source_event_includes_addresses(tmp_path):
    s = Settings()
    s.data_dir = str(tmp_path)
    s.address_detect = True
    events = []
    stt = FakeSTTEngine(s, default_text="Meet me at 221B Baker Street", default_lang="en")
    eng = Engine(s, translator=Translator(s), stt=stt, start_background=False)
    eng.geocoder = NullGeocoder()
    sess = eng.new_session(events.append, user_id="local")
    audio = np.zeros(16000, dtype=np.float32)
    eng.process_segment(sess, audio, 0.0)
    src = [e for e in events if e.get("type") == "source"]
    assert src
    assert src[0]["addresses"]
    assert "Baker" in src[0]["addresses"][0]["text"]


def test_index_has_address_toggle(make_client):
    html = make_client().get("/").text
    assert 'id="addrDetect"' in html
    assert "/static/addresses.js" in html
    assert make_client().get("/translate").text.count("addresses.js") == 1
