# Street addresses in the speech feed

Copyright (C) 2026 hateaboutyouone. Contact: hateaboutyou111@icloud.com.

When recognized speech contains a **street + house number** (Russian or
English), Talking highlights it in the live feed immediately. Tapping opens a
sheet of navigation apps. There is **no** voice confirmation and no extra step.

## Detection (local, on by default)

Regex over the STT text and its translation. No network. Covered forms:

- RU: `улица Тверская дом 7`, `ул. Арбат, 12А`, `Тверской улице 15`, inflected
  type names (`улице`, `проспекте`, …)
- EN: `221B Baker Street`, `15 Oxford St.`, `Oxford Street 15`

A street **without** a house number is not a hit.

`ADDRESS_DETECT=0` turns detection off on the server. The feed checkbox
(`address_detect` in `localStorage`) hides links on this device only.

## Geocoding (optional, off by default)

`GEOCODE_PROVIDER=off` (default): the server does **not** send the spoken
address anywhere. Links are query URLs; Google Maps / Apple Maps / Yandex /
Waze / 2GIS search on the user’s device.

`GEOCODE_PROVIDER=nominatim`: the server asks Nominatim (or `GEOCODE_URL`) for
coordinates. **User-Agent includes the contact email** (Nominatim policy).
Queries are hashed in logs, never stored as plaintext. HTTPS only; private
hosts are refused.

- Nominatim hit → tappable link with `lat`/`lon` deep links.
- Nominatim miss → **gray text, no link** (“cannot be geocoded”).

`GEOCODE_TIMEOUT_S` default 3. In-process cache + ~1 req/s throttle.

## Navigation sheet

Platform-filtered HTTPS links (and custom-scheme hints):

| App | iOS | Android | Desktop web |
|---|---|---|---|
| Google Maps | yes | yes | yes |
| Apple Maps | yes | no | yes |
| Yandex Maps | yes | yes | yes |
| Yandex Navigator | yes | yes | yes |
| Waze | yes | yes | yes |
| 2GIS | yes | yes | yes |

Proprietary map SDKs / ad-supported SDK keys belong in a separate commercial
repo. This tree only builds URLs.

## API

- `GET /api/geo/config` — `{detect, geocode_provider}`
- `POST /api/geo/annotate` `{text, platform?}` — `{addresses: [...]}`
- `POST /api/geo/nav` `{query, lat?, lon?, platform?}` — `{apps: [...]}`

WebSocket `source` / `translation` / live `final` events include `addresses`
when detection is on.

## Owner checklist

- Leave geocoding off unless you accept OSM Nominatim usage policy and have a
  valid contact in `APP_CONTACT_EMAIL`.
- Optional: self-host Nominatim and set `GEOCODE_URL` to its public HTTPS
  search endpoint.
- Do not put Google Maps Geocoding API keys in this GPL repo.
