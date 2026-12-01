"""Ad breaks: 2×30 s, skip after 15 s, paid disables, server confirm."""
from __future__ import annotations

import time

from talking.ads.service import AdsError, AdsService
from talking.ads.source import FileAdSource
from talking.usage.ledger import UsageLedger


class _Paid:
    def license_status(self, user_id):
        return {"tier": "paid"}


class _Free:
    def license_status(self, user_id):
        return {"disabled": True}


def _svc(tmp_path, enabled=True, interval=2, commercial=None):
    ledger = UsageLedger(tmp_path, secret="s")
    return AdsService(ledger, FileAdSource(), commercial=commercial or _Free(),
                      enabled=enabled, interval_s=interval)


def test_off_by_default(make_client):
    st = make_client().get("/api/ads/status").json()
    assert st["ads"] is False
    assert st["due"] is False


def test_due_after_interval(tmp_path):
    ads = _svc(tmp_path)
    ads.ledger.add("u", 2, source="live")
    st = ads.status("u")
    assert st["due"] is True
    br = ads.start("u")
    assert len(br["spots"]) == 2
    assert br["spot"]["skip_after_s"] == 15
    assert br["spot"]["duration_s"] == 30


def test_skip_too_early(tmp_path):
    ads = _svc(tmp_path)
    ads.ledger.add("u", 2, source="live")
    br = ads.start("u")
    try:
        ads.skip("u", br["break_id"], now=br["started_at"] + 1)
        assert False, "should reject"
    except AdsError as e:
        assert e.code == "skip_too_early"


def test_skip_then_complete_then_resume(tmp_path):
    ads = _svc(tmp_path)
    ads.ledger.add("u", 2, source="live")
    br = ads.start("u")
    bid = br["break_id"]
    t0 = br["started_at"]
    mid = ads.skip("u", bid, now=t0 + 15)
    assert mid["index"] == 1
    assert mid["done"] is False
    done = ads.complete_spot("u", bid, now=time.time() + 30)
    assert done["done"] is True
    conf = ads.confirm_resume("u", bid)
    assert conf["resume"] is True
    assert ads.status("u")["due"] is False


def test_paid_disables(tmp_path):
    ads = _svc(tmp_path, commercial=_Paid())
    ads.ledger.add("u", 2, source="live")
    st = ads.status("u")
    assert st["ads"] is False
    assert st["due"] is False
    try:
        ads.start("u")
        assert False
    except AdsError as e:
        assert e.code == "ads_disabled"


def test_http_start_not_due(make_client):
    c = make_client(env={"ADS_ENABLED": "1", "ADS_INTERVAL_S": "900"})
    r = c.post("/api/ads/break/start")
    assert r.status_code == 400
    assert r.json()["detail"] == "ads_not_due"


def test_http_flow_with_short_interval(make_client, tmp_path):
    c = make_client(env={"ADS_ENABLED": "1", "ADS_INTERVAL_S": "2"})
    c.eng.usage.add("local", 2, source="live")
    st = c.get("/api/ads/status").json()
    assert st["due"] is True
    br = c.post("/api/ads/break/start").json()
    assert br["break_id"]
    early = c.post("/api/ads/break/skip", json={"break_id": br["break_id"]})
    assert early.status_code == 400


def test_index_loads_ads_js(make_client):
    html = make_client().get("/").text
    assert "/static/ads.js" in html
