# Loyalty bonuses (active translation hours)

Copyright (C) 2026 hateaboutyouone. Contact: hateaboutyou111@icloud.com.

The server tracks **cumulative ACTIVE translation time** per **hashed**
`user_id` (`HMAC(LOG_SALT, uid:…)`). Idle time does not count. Hours are the
sum of utterance audio length (capped at the 15–20 s segment limit) while the
translator is actually processing speech.

## Anti-cheat (offline sync)

`POST /api/loyalty/sync` `{seconds, evidence}` where evidence includes
`audio_seconds`, `started_at`, `ended_at`, `segment_count`. Rejected when:

- claimed seconds exceed audio or wall-clock (with 15% slack)
- window is in the future, inverted, or longer than the 3-minute offline buffer
- more seconds than `segments × max_segment`
- more than 8 hours in one UTC day

Live accrual is server-side from the audio it just received (cannot over-claim).

## Ladder and rewards

Default rungs: 1 / 5 / 10 / 25 / 50 hours → badges. Stored in
`data/loyalty/ladder.json`. **Rewards are applied on the server** when a rung
is crossed (badge recorded; `entitlement` type POSTs
`/v1/loyalty/grant` on the commercial API if configured — hook only).

Admin **Bonuses** section:

- `ADMIN_TOKEN` empty → `/admin/bonuses` and `/api/admin/bonuses` are **404**
- Header `X-Admin-Token` (never in the URL)
- `GET /admin/bonuses` listing, `PUT /api/admin/bonuses` `{ladder: [...]}`

## Toasts

Silent by default. `LOYALTY_TOASTS=0`. The feed checkbox stores
`loyalty_toasts=1` in `localStorage`. Only then does the client fetch
`/api/loyalty/me?toasts=1` or show WS `loyalty` events.

## API

- `GET /api/loyalty/me` — hours, level, next rung, granted rewards (hashed user)
- `GET /api/loyalty/ladder` — public thresholds (no secrets)
- `POST /api/loyalty/sync` — offline evidence

Talk-coins stay in the proprietary repo; this core only stores badges and
forwards entitlement grants over HTTP.
