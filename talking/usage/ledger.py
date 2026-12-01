"""File-backed active-translation seconds per hashed user_id.

Anti-cheat: offline sync must include session evidence that can explain the
claimed seconds (wall clock, audio duration, segment count).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from pathlib import Path

from talking.ids import secure_dir

MAX_BURST_S = 20.0          # one utterance cap (matches APP_MAX_SEGMENT_S)
MAX_SYNC_S = 3 * 60.0       # offline buffer is 3 minutes
MAX_DAY_S = 8 * 3600.0
MAX_FUTURE_S = 5.0
SLACK = 1.15                # audio may slightly exceed wall if clocks drift


class UsageError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def hashed_user_id(secret: str, user_id: str) -> str:
    raw = (secret or "talking-dev-log-salt").encode("utf-8")
    return hmac.new(raw, f"uid:{user_id or 'local'}".encode("utf-8"), hashlib.sha256).hexdigest()


def plausibility_ok(claim: dict, now: float | None = None) -> str | None:
    """Return an error code, or None if the evidence supports the claim."""
    now = now if now is not None else time.time()
    try:
        seconds = float(claim.get("seconds") or 0)
        audio = float(claim.get("audio_seconds") or 0)
        started = float(claim.get("started_at") or 0)
        ended = float(claim.get("ended_at") or 0)
        segments = int(claim.get("segment_count") or 0)
    except (TypeError, ValueError):
        return "invalid_evidence"
    if seconds <= 0 or seconds > MAX_SYNC_S:
        return "implausible_seconds"
    if ended < started:
        return "implausible_window"
    if started > now + MAX_FUTURE_S or ended > now + MAX_FUTURE_S:
        return "implausible_future"
    wall = ended - started
    if wall <= 0:
        return "implausible_window"
    if wall > 24 * 3600:
        return "implausible_window"
    if audio > wall * SLACK + 0.5:
        return "implausible_audio"
    if seconds > audio * SLACK + 0.5 and seconds > wall * SLACK + 0.5:
        return "implausible_seconds"
    if seconds > MAX_BURST_S * max(1, segments) * SLACK + 1:
        return "implausible_segments"
    if segments < 1 or segments > 400:
        return "implausible_segments"
    return None


class UsageLedger:
    def __init__(self, root: Path, *, secret: str = ""):
        self.root = secure_dir(Path(root) / "usage")
        self.secret = secret
        self._lock = threading.Lock()

    def _path(self, user_id: str) -> Path:
        return self.root / (hashed_user_id(self.secret, user_id) + ".json")

    def _load(self, user_id: str) -> dict:
        p = self._path(user_id)
        if not p.is_file():
            return {
                "active_seconds": 0.0,
                "day": "",
                "day_seconds": 0.0,
                "updated_at": 0.0,
                "rewards": [],
                "events": [],
                "toasts": [],
            }
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {
                "active_seconds": 0.0, "day": "", "day_seconds": 0.0,
                "updated_at": 0.0, "rewards": [], "events": [], "toasts": [],
            }

    def _save(self, user_id: str, rec: dict) -> None:
        rec["updated_at"] = time.time()
        rec["events"] = (rec.get("events") or [])[-40:]
        rec["toasts"] = (rec.get("toasts") or [])[-10:]
        self._path(user_id).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")

    def snapshot(self, user_id: str) -> dict:
        with self._lock:
            rec = self._load(user_id)
            return {
                "active_seconds": float(rec.get("active_seconds") or 0),
                "active_hours": round(float(rec.get("active_seconds") or 0) / 3600.0, 4),
                "day_seconds": float(rec.get("day_seconds") or 0),
                "hashed_user": hashed_user_id(self.secret, user_id),
            }

    def add(
        self,
        user_id: str,
        seconds: float,
        *,
        source: str = "live",
        evidence: dict | None = None,
        now: float | None = None,
    ) -> dict:
        now = now if now is not None else time.time()
        seconds = float(seconds)
        if seconds <= 0:
            raise UsageError("invalid_seconds")
        if source == "offline":
            err = plausibility_ok(dict(evidence or {}, seconds=seconds), now=now)
            if err:
                raise UsageError(err)
            seconds = min(seconds, float((evidence or {}).get("audio_seconds") or seconds), MAX_SYNC_S)
        else:
            seconds = min(seconds, MAX_BURST_S)
        with self._lock:
            rec = self._load(user_id)
            day = time.strftime("%Y-%m-%d", time.gmtime(now))
            if rec.get("day") != day:
                rec["day"] = day
                rec["day_seconds"] = 0.0
            if rec["day_seconds"] + seconds > MAX_DAY_S:
                raise UsageError("day_cap")
            rec["active_seconds"] = float(rec.get("active_seconds") or 0) + seconds
            rec["day_seconds"] = float(rec.get("day_seconds") or 0) + seconds
            rec.setdefault("events", []).append({
                "t": now, "s": round(seconds, 3), "src": source[:16],
            })
            self._save(user_id, rec)
            return {
                "active_seconds": rec["active_seconds"],
                "added": seconds,
                "day_seconds": rec["day_seconds"],
            }

    def record(self, user_id: str) -> dict:
        with self._lock:
            return self._load(user_id)

    def save_record(self, user_id: str, rec: dict) -> None:
        with self._lock:
            self._save(user_id, rec)
