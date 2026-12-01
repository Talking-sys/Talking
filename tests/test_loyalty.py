"""Loyalty hours, anti-cheat sync, admin ladder."""
from __future__ import annotations

import time

import numpy as np

from talking.config import Settings
from talking.engine import Engine
from talking.loyalty.ladder import DEFAULT_LADDER
from talking.stt import FakeSTTEngine
from talking.translate import Translator
from talking.usage.ledger import UsageError, hashed_user_id, plausibility_ok


def test_plausibility_rejects_overclaim():
    now = time.time()
    err = plausibility_ok({
        "seconds": 120, "audio_seconds": 2, "started_at": now - 3, "ended_at": now,
        "segment_count": 1,
    }, now=now)
    assert err == "implausible_seconds"


def test_plausibility_accepts_offline_buffer():
    now = time.time()
    assert plausibility_ok({
        "seconds": 8, "audio_seconds": 8, "started_at": now - 10, "ended_at": now,
        "segment_count": 2,
    }, now=now) is None


def test_hashed_user_not_raw():
    h = hashed_user_id("salt", "user-uuid-here")
    assert "user-uuid" not in h
    assert len(h) == 64


def test_loyalty_me_and_silent_toasts(make_client):
    c = make_client()
    me = c.get("/api/loyalty/me").json()
    assert me["active_hours"] == 0
    assert me["toasts"] == []
    assert me["level"] == 0
    assert "user" not in me
    ladder = c.get("/api/loyalty/ladder").json()["ladder"]
    assert ladder[0]["hours"] == DEFAULT_LADDER[0]["hours"]


def test_sync_requires_evidence(make_client):
    c = make_client()
    now = time.time()
    bad = c.post("/api/loyalty/sync", json={"seconds": 100, "evidence": {
        "audio_seconds": 1, "started_at": now - 2, "ended_at": now, "segment_count": 1,
    }})
    assert bad.status_code == 400
    ok = c.post("/api/loyalty/sync", json={"seconds": 5, "evidence": {
        "audio_seconds": 5, "started_at": now - 6, "ended_at": now, "segment_count": 1,
    }})
    assert ok.status_code == 200, ok.text
    assert ok.json()["added"] == 5


def test_admin_requires_token(make_client):
    c = make_client()
    assert c.get("/admin/bonuses").status_code == 404
    assert c.get("/api/admin/bonuses").status_code == 404
    c2 = make_client(env={"ADMIN_TOKEN": "test-admin-token-not-real"})
    assert c2.get("/api/admin/bonuses").status_code == 401
    r = c2.get("/api/admin/bonuses", headers={"X-Admin-Token": "test-admin-token-not-real"})
    assert r.status_code == 200
    put = c2.put(
        "/api/admin/bonuses",
        headers={"X-Admin-Token": "test-admin-token-not-real"},
        json={"ladder": [{"hours": 0.0001, "reward": {"type": "badge", "id": "t", "title_en": "T", "title_ru": "Т"}}]},
    )
    assert put.status_code == 200
    assert put.json()["ladder"][0]["reward"]["id"] == "t"


def test_level_up_is_server_side(tmp_path):
    s = Settings()
    s.data_dir = str(tmp_path)
    s.log_salt = "test-salt"
    stt = FakeSTTEngine(s, default_text="hello there", default_lang="en")
    eng = Engine(s, translator=Translator(s), stt=stt, start_background=False)
    events = []
    sess = eng.new_session(events.append, user_id="local")
    # Tiny ladder so one utterance crosses it.
    eng.loyalty.ladder.save([{"hours": 0.0001, "reward": {"type": "badge", "id": "tiny"}}])
    audio = np.zeros(16000, dtype=np.float32)
    eng.process_segment(sess, audio, 0.0)
    loy = [e for e in events if e.get("type") == "loyalty"]
    assert loy
    st = eng.loyalty.status("local")
    assert st["level"] >= 1
    assert any(r["id"] == "tiny" for r in st["rewards"])


def test_index_loyalty_checkbox_default_off(make_client):
    html = make_client().get("/").text
    assert 'id="loyaltyToasts"' in html
    assert "checked" not in html.split('id="loyaltyToasts"')[1][:80]
