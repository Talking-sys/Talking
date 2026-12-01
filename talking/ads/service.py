"""Server-timed 2×30 s breaks every 15 minutes of active translation."""
from __future__ import annotations

import secrets
import threading
import time
from typing import Any

from talking.usage.ledger import UsageLedger

INTERVAL_S = 15 * 60
PAID_TIERS = frozenset({"paid", "premium", "pro", "license"})


class AdsError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _tier(license_payload: dict | None) -> str:
    if not isinstance(license_payload, dict):
        return "free"
    if license_payload.get("disabled"):
        return "free"
    raw = str(license_payload.get("tier") or license_payload.get("plan") or "free").lower()
    return raw or "free"


class AdsService:
    def __init__(self, ledger: UsageLedger, source, commercial=None, *, enabled: bool = False,
                 interval_s: float = INTERVAL_S):
        self.ledger = ledger
        self.source = source
        self.commercial = commercial
        self.enabled = enabled
        self.interval_s = float(interval_s or INTERVAL_S)
        self._lock = threading.Lock()
        self._breaks: dict[str, dict[str, Any]] = {}  # user_id -> break

    def ads_disabled_for(self, user_id: str) -> bool:
        if not self.enabled:
            return True
        if self.commercial is None:
            return False
        lic = self.commercial.license_status(user_id)
        return _tier(lic) in PAID_TIERS

    def status(self, user_id: str) -> dict:
        if self.ads_disabled_for(user_id):
            return {"ads": False, "reason": "disabled_or_paid", "due": False, "timer_s": 0}
        snap = self.ledger.snapshot(user_id)
        active = float(snap["active_seconds"])
        consumed = self._consumed(user_id)
        due_at = (consumed + 1) * self.interval_s
        due = active + 1e-6 >= due_at
        with self._lock:
            br = self._breaks.get(user_id)
        return {
            "ads": True,
            "due": due or bool(br and not br.get("done")),
            "active_seconds": active,
            "next_break_s": max(0, due_at - active),
            "break": self._public_break(br) if br and not br.get("done") else None,
        }

    def _consumed(self, user_id: str) -> int:
        rec = self.ledger.record(user_id)
        return int(rec.get("ads_breaks") or 0)

    def _mark_consumed(self, user_id: str) -> None:
        rec = self.ledger.record(user_id)
        rec["ads_breaks"] = int(rec.get("ads_breaks") or 0) + 1
        self.ledger.save_record(user_id, rec)

    def _public_break(self, br: dict) -> dict:
        idx = int(br.get("index") or 0)
        spots = br.get("spots") or []
        spot = spots[idx] if idx < len(spots) else None
        return {
            "break_id": br["id"],
            "index": idx,
            "spots": spots,
            "spot": spot,
            "started_at": br.get("spot_started_at"),
            "done": bool(br.get("done")),
        }

    def start(self, user_id: str) -> dict:
        if self.ads_disabled_for(user_id):
            raise AdsError("ads_disabled")
        st = self.status(user_id)
        if not st["due"] and not st.get("break"):
            raise AdsError("ads_not_due")
        with self._lock:
            br = self._breaks.get(user_id)
            if br and not br.get("done"):
                return self._public_break(br)
            spots = self.source.spots(user_id, 2)
            br = {
                "id": secrets.token_urlsafe(12),
                "spots": spots,
                "index": 0,
                "spot_started_at": time.time(),
                "done": False,
            }
            self._breaks[user_id] = br
            return self._public_break(br)

    def _current(self, user_id: str, break_id: str) -> dict:
        with self._lock:
            br = self._breaks.get(user_id)
        if br is None or br.get("id") != break_id:
            raise AdsError("unknown_break")
        if br.get("done"):
            raise AdsError("break_done")
        return br

    def skip(self, user_id: str, break_id: str, now: float | None = None) -> dict:
        now = now if now is not None else time.time()
        br = self._current(user_id, break_id)
        idx = int(br["index"])
        spots = br["spots"]
        spot = spots[idx]
        elapsed = now - float(br["spot_started_at"])
        need = float(spot.get("skip_after_s") or 15)
        if elapsed + 0.05 < need:
            raise AdsError("skip_too_early")
        return self._advance(user_id, br)

    def complete_spot(self, user_id: str, break_id: str, now: float | None = None) -> dict:
        now = now if now is not None else time.time()
        br = self._current(user_id, break_id)
        idx = int(br["index"])
        spot = br["spots"][idx]
        elapsed = now - float(br["spot_started_at"])
        need = float(spot.get("duration_s") or 30)
        if elapsed + 0.05 < need:
            raise AdsError("spot_incomplete")
        return self._advance(user_id, br)

    def _advance(self, user_id: str, br: dict) -> dict:
        with self._lock:
            br["index"] = int(br["index"]) + 1
            if br["index"] >= len(br["spots"]):
                br["done"] = True
                self._mark_consumed(user_id)
            else:
                br["spot_started_at"] = time.time()
            out = self._public_break(br)
        return out

    def confirm_resume(self, user_id: str, break_id: str) -> dict:
        with self._lock:
            br = self._breaks.get(user_id)
        if br is None or br.get("id") != break_id:
            raise AdsError("unknown_break")
        if not br.get("done"):
            raise AdsError("break_incomplete")
        return {"ok": True, "resume": True, "break_id": break_id}
