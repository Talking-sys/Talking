"""Configurable level ladder (hours → reward). Admin-editable JSON on disk."""
from __future__ import annotations

import json
import threading
from pathlib import Path

from talking.ids import secure_dir

DEFAULT_LADDER = [
    {"level": 1, "hours": 1, "reward": {"type": "badge", "id": "h1", "title_en": "First hour", "title_ru": "Первый час"}},
    {"level": 2, "hours": 5, "reward": {"type": "badge", "id": "h5", "title_en": "Five hours", "title_ru": "Пять часов"}},
    {"level": 3, "hours": 10, "reward": {"type": "badge", "id": "h10", "title_en": "Ten hours", "title_ru": "Десять часов"}},
    {"level": 4, "hours": 25, "reward": {"type": "badge", "id": "h25", "title_en": "Twenty-five hours", "title_ru": "25 часов"}},
    {"level": 5, "hours": 50, "reward": {"type": "badge", "id": "h50", "title_en": "Fifty hours", "title_ru": "50 часов"}},
]


def _clean_row(raw: dict, idx: int) -> dict:
    hours = float(raw.get("hours") or 0)
    if hours <= 0:
        raise ValueError("hours must be positive")
    reward = raw.get("reward") if isinstance(raw.get("reward"), dict) else {}
    rtype = str(reward.get("type") or "badge")[:32]
    if rtype not in ("badge", "entitlement", "note"):
        rtype = "badge"
    rid = str(reward.get("id") or f"lvl{idx}")[:64]
    return {
        "level": int(raw.get("level") or idx),
        "hours": hours,
        "reward": {
            "type": rtype,
            "id": rid,
            "title_en": str(reward.get("title_en") or rid)[:80],
            "title_ru": str(reward.get("title_ru") or rid)[:80],
            "entitlement": str(reward.get("entitlement") or "")[:64],
        },
    }


class LadderStore:
    def __init__(self, root: Path):
        self.path = secure_dir(Path(root) / "loyalty") / "ladder.json"
        self._lock = threading.Lock()
        if not self.path.is_file():
            self.path.write_text(json.dumps(DEFAULT_LADDER, ensure_ascii=False, indent=2), encoding="utf-8")

    def load(self) -> list[dict]:
        with self._lock:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                data = DEFAULT_LADDER
            if not isinstance(data, list) or not data:
                data = DEFAULT_LADDER
            rows = [_clean_row(x, i + 1) for i, x in enumerate(data) if isinstance(x, dict)]
            rows.sort(key=lambda r: r["hours"])
            for i, row in enumerate(rows, start=1):
                row["level"] = i
            return rows

    def save(self, rows: list[dict]) -> list[dict]:
        cleaned = [_clean_row(x, i + 1) for i, x in enumerate(rows) if isinstance(x, dict)]
        if not cleaned:
            raise ValueError("ladder empty")
        cleaned.sort(key=lambda r: r["hours"])
        for i, row in enumerate(cleaned, start=1):
            row["level"] = i
        with self._lock:
            self.path.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
        return cleaned
