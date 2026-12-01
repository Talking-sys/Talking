"""Apply rewards server-side when cumulative hours cross a ladder rung."""
from __future__ import annotations

import time
from typing import Any

from talking.usage.ledger import UsageLedger

from .ladder import LadderStore


class LoyaltyService:
    def __init__(self, ledger: UsageLedger, ladder: LadderStore, commercial=None):
        self.ledger = ledger
        self.ladder = ladder
        self.commercial = commercial

    def status(self, user_id: str, *, include_toasts: bool = False) -> dict:
        snap = self.ledger.snapshot(user_id)
        hours = snap["active_hours"]
        rows = self.ladder.load()
        level = 0
        next_at = None
        current_reward = None
        for row in rows:
            if hours + 1e-9 >= row["hours"]:
                level = row["level"]
                current_reward = row["reward"]
            elif next_at is None:
                next_at = row["hours"]
                break
        rec = self.ledger.record(user_id)
        pending = list(rec.get("toasts") or []) if include_toasts else []
        if include_toasts and pending:
            rec["toasts"] = []
            self.ledger.save_record(user_id, rec)
        return {
            "active_seconds": snap["active_seconds"],
            "active_hours": hours,
            "level": level,
            "next_hours": next_at,
            "reward": current_reward,
            "rewards": list(rec.get("rewards") or []),
            "toasts": pending,
            "hashed_user": snap["hashed_user"],
        }

    def after_accrual(self, user_id: str, before_seconds: float, after_seconds: float) -> list[dict]:
        """Grant any newly crossed rungs. Rewards are applied here, not on the client."""
        before_h = before_seconds / 3600.0
        after_h = after_seconds / 3600.0
        granted: list[dict] = []
        rec = self.ledger.record(user_id)
        have = {str(x.get("id")) for x in rec.get("rewards") or [] if isinstance(x, dict)}
        for row in self.ladder.load():
            rid = str(row["reward"]["id"])
            if rid in have:
                continue
            if before_h < row["hours"] <= after_h + 1e-9:
                item = {
                    "id": rid,
                    "level": row["level"],
                    "hours": row["hours"],
                    "type": row["reward"]["type"],
                    "title_en": row["reward"]["title_en"],
                    "title_ru": row["reward"]["title_ru"],
                    "granted_at": time.time(),
                }
                self._apply_reward(user_id, row["reward"])
                rec.setdefault("rewards", []).append(item)
                rec.setdefault("toasts", []).append(item)
                granted.append(item)
        if granted:
            self.ledger.save_record(user_id, rec)
        return granted

    def _apply_reward(self, user_id: str, reward: dict[str, Any]) -> None:
        if reward.get("type") != "entitlement":
            return
        ent = str(reward.get("entitlement") or "")
        if not ent or self.commercial is None:
            return
        try:
            self.commercial.post(
                "/v1/loyalty/grant",
                {"user_id": user_id, "entitlement": ent, "reward_id": reward.get("id")},
                "loyalty",
            )
        except Exception:
            return

    def accrue(self, user_id: str, seconds: float, **kw) -> dict:
        before = self.ledger.snapshot(user_id)["active_seconds"]
        added = self.ledger.add(user_id, seconds, **kw)
        granted = self.after_accrual(user_id, before, added["active_seconds"])
        out = dict(added)
        out["granted"] = granted
        return out
