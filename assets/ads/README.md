# Ad creatives (open-core placeholders)

This directory holds **test** spots for the free/trial ad break. They are not
a live ad network.

- `spots.json` — two 30-second placeholder spots (skip after 15 s).
- Proprietary networks (IMA/VAST, Yandex Advertising, etc.) belong in the
  **separate commercial repo**. This GPL tree only implements `AdSource`
  (`talking/ads/source.py`). Point `ADS_SOURCE_URL` at that service when it
  exists. Never commit network keys here.

The player draws a timed canvas if no `video` URL is set (`kind: placeholder`).
