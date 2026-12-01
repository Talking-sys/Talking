# Ad breaks (free / trial)

Copyright (C) 2026 hateaboutyouone. Contact: hateaboutyou111@icloud.com.

After every **15 minutes of cumulative ACTIVE translation time**, free and
trial users must watch **two 30-second spots** (30–60 s total if they skip).
A spot may be skipped only after **15 seconds**. Translation **does not
resume** until the server confirms both spots were fully shown or validly
skipped.

A **paid** licence (`tier` paid/premium/pro/license from
`COMMERCIAL_API_URL /v1/license/status`) disables ads **and** the timer.

## Defaults (optional feature)

`ADS_ENABLED=0` — off. Local-first / offline stays unblocked. Set `1` on the
hosted free/trial deploy.

Timer is **server-side** (`talking/ads/service.py`) using the same hashed
usage ledger as loyalty hours. The client only plays what the server issues.

## Creatives

`assets/ads/` ships **placeholder** test spots (`spots.json`, canvas player).
No live network is bundled.

Proprietary ad-network SDKs (IMA/VAST, Yandex, etc.) belong in the
**commercial repo**. This tree exposes `AdSource`:

- `FileAdSource` — placeholders
- `RemoteAdSource` — `ADS_SOURCE_URL` (+ optional `ADS_SOURCE_TOKEN`) GET
  `/v1/ads/spots`. On failure it falls back to placeholders.

## API

- `GET /api/ads/status` — `{ads, due, next_break_s, break?}`
- `POST /api/ads/break/start`
- `POST /api/ads/break/skip` `{break_id}` — 400 `skip_too_early` before 15 s
- `POST /api/ads/break/complete` `{break_id}` — 400 `spot_incomplete` before 30 s
- `POST /api/ads/break/resume` `{break_id}` — 400 `break_incomplete` until both spots done

WS `ads_required` pauses the mic on `/` and `/translate`.
