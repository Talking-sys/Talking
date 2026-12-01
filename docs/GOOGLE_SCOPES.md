# Google OAuth scopes checklist

Talking requests **only non-sensitive** OpenID scopes. Phone SMS sign-in is in v1 (Twilio Verify); this checklist is Google OAuth only.

| Scope | Use | Sensitive? | In v1? |
|---|---|---|---|
| `openid` | Subject identifier | No | Yes |
| `email` | Account recovery / display | No | Yes |
| `profile` | Display name / avatar (optional) | No | Yes |
| Gmail, Drive, Contacts, Calendar, … | — | Yes | **Never** |

## Verification checklist

- [ ] **Separate Google Cloud projects** for development and production. Do not share client IDs or a verification brand between them.
- [ ] OAuth client ID **per platform** (Web, iOS, Android) — do not reuse one client. Env: `GOOGLE_CLIENT_ID_WEB` / `_ANDROID` / `_IOS` plus `GOOGLE_CLIENT_SECRET_WEB` (web only).
- [ ] Authorized JavaScript origins and redirect URIs match production HTTPS only (`GOOGLE_REDIRECT_URI`, typically `https://<host>/api/auth/google/callback`)
- [ ] Support email in Google Cloud Console: **hateaboutyou111@icloud.com**
- [ ] Privacy policy URL live (`/privacy`)
- [ ] Terms URL live (`/terms`)
- [ ] No `access_type=offline` unless a refresh token is actually required (it should not be)
- [ ] State + PKCE on the authorization code flow
- [ ] Do not log ID tokens or `sub` in plaintext; hash user ids (`LOG_SALT`)
- [ ] Account deletion path (Google Play / Apple also require this)
- [ ] Matching emails do **not** auto-merge accounts
- [ ] Russian-localized consent (see below)

## Russian-localized consent (config / Console)

Google shows the OAuth consent screen in the **signed-in Google account language**. Talking does not translate Google’s own dialog.

To present a Russian-facing consent for RU users:

1. In the **production** Cloud project → OAuth consent screen, set the **app name**, **support email**, and **privacy / terms URLs** so they make sense in Russian (app name can be «Talking»; privacy/terms pages should have a Russian version).
2. Optionally set `GOOGLE_CONSENT_HL=ru` so the authorize URL includes `hl=ru` (a language **hint**; Google may still follow the account locale).
3. Publishing status: External + production verification if you leave testing mode. Testing-mode apps only admit listed test users.

Development project: keep it in Testing, English copy is fine, restricted test users.

This file is an engineering checklist, not a Google policy interpretation.
