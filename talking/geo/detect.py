"""Detect street + house number in recognized speech (Russian and English).

Local regex only — no network. House numbers are digits (Whisper usually
emits them that way) with an optional letter or корпус/строение suffix.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Longest-first so "проспект" wins over "пр". Include spoken case endings.
_RU_TYPES = (
    "проспекте", "проспекта", "проспект",
    "переулке", "переулка", "переулок",
    "набережной", "набережная",
    "бульваре", "бульвара", "бульвар",
    "площади", "площадь",
    "микрорайоне", "микрорайон",
    "шоссе", "проезде", "проезд",
    "тупике", "тупик", "аллее", "аллея", "линии", "линия",
    "квартале", "квартал",
    "улице", "улицу", "улицы", "улица",
    "мкр", "пр-кт", "пр-т", "пр-д", "б-р", "пер", "наб", "пл", "ул", "ш", "пр",
)
_EN_TYPES = (
    "street", "st", "avenue", "ave", "boulevard", "blvd", "road", "rd",
    "drive", "dr", "lane", "ln", "way", "court", "ct", "place", "pl",
    "terrace", "ter", "circle", "cir", "highway", "hwy", "parkway", "pkwy",
)

_RU_TYPE_ALT = "|".join(re.escape(t) for t in _RU_TYPES)
_EN_TYPE_ALT = "|".join(re.escape(t) for t in _EN_TYPES)

# 12, 12А, 12a, 10к2, 10/2, 10-2, дом 12 корпус 3 строение 1
_HOUSE = (
    r"(?:дом|д\.?)?\s*"
    r"(?P<house>\d{1,4}[А-Яа-яA-Za-z]?)"
    r"(?:\s*(?:/|-)\s*\d{1,3})?"
    r"(?:\s*(?:к|корп(?:ус)?|стр(?:оение)?)\.?\s*\d{1,3})?"
)

_NAME_RU = r"(?P<street>[\wЁёА-Яа-я][\wЁёА-Яа-я.'\-]{1,40}(?:\s+[\wЁёА-Яа-я][\wЁёА-Яа-я.'\-]{1,30}){0,3})"
_NAME_EN = r"(?P<street>[A-Za-z][A-Za-z0-9.'\-]{1,40}(?:\s+[A-Za-z][A-Za-z0-9.'\-]{1,30}){0,4})"

# ул. Тверская д. 7
_RU_TYPE_THEN_NAME = re.compile(
    rf"(?P<all>(?P<type>{_RU_TYPE_ALT})\.?\s+{_NAME_RU}[,.]?\s+{_HOUSE})",
    re.IGNORECASE,
)
# Тверская улица, дом 7
_RU_NAME_THEN_TYPE = re.compile(
    rf"(?P<all>{_NAME_RU}\s+(?P<type>{_RU_TYPE_ALT})\.?[,.]?\s+{_HOUSE})",
    re.IGNORECASE,
)

# 221B Baker Street  |  15 Oxford St.
_EN_NUM_NAME_TYPE = re.compile(
    rf"(?P<all>(?P<house>\d{{1,4}}[A-Za-z]?(?:\s*/\s*\d{{1,3}})?)[,\s]+{_NAME_EN}\s+"
    rf"(?P<type>{_EN_TYPE_ALT})\.?)",
    re.IGNORECASE,
)

# Baker Street 221
_EN_NAME_TYPE_NUM = re.compile(
    rf"(?P<all>{_NAME_EN}\s+(?P<type>{_EN_TYPE_ALT})\.?"
    rf"[,.]?\s+(?:no\.?\s*)?(?P<house>\d{{1,4}}[A-Za-z]?))",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AddressHit:
    text: str
    start: int
    end: int
    lang: str
    street: str
    house: str
    kind: str

    def to_public(self) -> dict:
        return {
            "text": self.text,
            "start": self.start,
            "end": self.end,
            "lang": self.lang,
            "street": self.street,
            "house": self.house,
            "kind": self.kind,
        }


def _clean_street(raw: str) -> str:
    return re.sub(r"\s+", " ", (raw or "").strip(" ,.;")).strip()


def _from_match(m: re.Match, lang: str, kind: str) -> AddressHit | None:
    street = _clean_street(m.group("street") or "")
    house = (m.group("house") or "").strip()
    if not street or not house:
        return None
    if street.lower() in _RU_TYPES or street.lower() in _EN_TYPES:
        return None
    if len(street) < 2:
        return None
    span = m.group("all")
    start, end = m.span("all")
    return AddressHit(
        text=span.strip(" ,.;"),
        start=start,
        end=end,
        lang=lang,
        street=street,
        house=house,
        kind=kind,
    )


def find_addresses(text: str) -> list[AddressHit]:
    """Non-overlapping street+house hits, left to right, longest first on overlap."""
    raw = text or ""
    if not raw.strip():
        return []
    candidates: list[AddressHit] = []
    for rx, lang, kind in (
        (_RU_TYPE_THEN_NAME, "ru", "ru_street"),
        (_RU_NAME_THEN_TYPE, "ru", "ru_street"),
        (_EN_NUM_NAME_TYPE, "en", "en_street"),
        (_EN_NAME_TYPE_NUM, "en", "en_street"),
    ):
        for m in rx.finditer(raw):
            hit = _from_match(m, lang, kind)
            if hit is not None:
                candidates.append(hit)
    candidates.sort(key=lambda h: (h.start, -(h.end - h.start)))
    out: list[AddressHit] = []
    last_end = -1
    for hit in candidates:
        if hit.start < last_end:
            continue
        out.append(hit)
        last_end = hit.end
    return out
