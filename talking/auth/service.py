"""Session, recovery, phone, email, Apple, Google, and passkey auth operations."""
from __future__ import annotations

import hmac
import json
import logging
import secrets
from datetime import timedelta
from html import escape as html_escape
from typing import Any

from webauthn.helpers import bytes_to_base64url, generate_challenge

from .apple import (
    AppleClient,
    AppleError,
    nickname_from_apple_name,
    parse_apple_user_form,
    pkce_pair,
)

from .crypto import (
    ACCESS_TTL_S,
    CSRF_TTL_S,
    EMAIL_OTP_TTL_S,
    FRESH_AUTH_S,
    OAUTH_TTL_S,
    PHONE_OTP_TTL_S,
    REFRESH_TTL_S,
    WEBAUTHN_CHALLENGE_TTL_S,
    email_hash,
    email_subject,
    decrypt_pii,
    encrypt_pii,
    google_subject,
    hash_token,
    ip_hash,
    new_id,
    new_magic_token,
    new_otp_code,
    new_refresh_token,
    passkey_subject,
    phone_subject,
    user_log_id,
    utcnow,
)
from .email_util import EMAIL_CHALLENGE_KINDS
from .google import (
    GOOGLE_SCOPES,
    PLATFORMS,
    GoogleOidc,
    GoogleOidcError,
    is_https_redirect_uri,
    new_oauth_token,
    new_pkce_verifier,
    pkce_s256_challenge,
    unverified_nonce,
)
from .mail import MailProvider, MailSendResult
from .passkey import (
    KIND_AUTH,
    KIND_REGISTER,
    PASSKEY_PROVIDER,
    PasskeyError,
    authentication_options,
    challenge_hash,
    credential_id_from,
    registration_options,
    transports_from,
    user_handle,
    verify_authentication,
    verify_registration,
)
from .providers import PhoneProvider, StartResult
from .storage import AuthStorage
from .types import (
    ChallengeRecord,
    CredentialRecord,
    IdentityRecord,
    OAuthStateRecord,
    SessionRecord,
    UserRecord,
)

log = logging.getLogger("talking.auth")


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str = "", user_id: str | None = None):
        super().__init__(message or code)
        self.status = status
        self.code = code
        self.message = message or code
        self.user_id = user_id


class AuthService:
    def __init__(
        self,
        store: AuthStorage,
        *,
        secret: bytes,
        log_salt: bytes,
        enc_key: bytes | None,
        phone_provider: PhoneProvider | None = None,
        mail_provider: MailProvider | None = None,
        apple: AppleClient | None = None,
        google: GoogleOidc | None = None,
        sign_fn=None,
        allow_debug_otp: bool = False,
        app_name: str = "Talking",
    ):
        self.store = store
        self.secret = secret
        self.log_salt = log_salt
        self.enc_key = enc_key
        self.phone_provider = phone_provider
        self.mail_provider = mail_provider
        self.apple = apple
        self.google = google
        self.sign = sign_fn
        self.allow_debug_otp = allow_debug_otp
        self.app_name = app_name or "Talking"

    def uid_log(self, user_id: str) -> str:
        return user_log_id(self.log_salt, user_id)

    async def _event(self, event: str, user_id: str | None = None, ip: str | None = None, **meta: Any) -> None:
        from .types import AuthEventRecord
        await self.store.log_event(AuthEventRecord(
            id=new_id(), event=event, user_id=user_id,
            ip_hash=ip_hash(self.log_salt, ip) if ip else None, meta=meta,
        ))

    def access_token(self, session: SessionRecord) -> str:
        return self.sign(self.secret, {"sid": session.id, "v": session.version, "u": session.user_id},
                         "access", ttl=ACCESS_TTL_S)

    def csrf_token(self, session: SessionRecord) -> str:
        return self.sign(self.secret, {"sid": session.id}, "csrf", ttl=CSRF_TTL_S)

    def ws_token(self, session: SessionRecord, ttl: int) -> str:
        return self.sign(
            self.secret,
            {"u": session.user_id, "sid": session.id, "v": session.version},
            "ws", ttl=ttl,
        )

    def _device(self, user_agent: str | None) -> str | None:
        if not user_agent:
            return None
        return user_agent.strip()[:80] or None

    async def issue_session(
        self,
        user_id: str,
        *,
        ip: str | None = None,
        user_agent: str | None = None,
        family_id: str | None = None,
    ) -> tuple[SessionRecord, str]:
        raw = new_refresh_token()
        now = utcnow()
        sess = SessionRecord(
            id=new_id(), user_id=user_id, family_id=family_id or new_id(),
            refresh_hash=hash_token(raw), version=1, created_at=now, last_seen_at=now,
            expires_at=now + timedelta(seconds=REFRESH_TTL_S),
            ip_hash=ip_hash(self.log_salt, ip) if ip else None,
            device_label=self._device(user_agent), auth_at=now,
        )
        await self.store.create_session(sess)
        return sess, raw

    async def rotate_refresh(self, raw_refresh: str, *, ip: str | None = None) -> tuple[SessionRecord, str]:
        found = await self.store.get_session_by_refresh_hash(hash_token(raw_refresh))
        if found is None:
            raise AuthError(401, "invalid_refresh")
        if found.replaced_by is not None:
            n = await self.store.revoke_family(found.family_id)
            await self._event("refresh_reuse", user_id=found.user_id, ip=ip, family="1")
            log.info("refresh reuse user=%s revoked=%s", self.uid_log(found.user_id), n)
            raise AuthError(401, "refresh_reuse", user_id=found.user_id)
        if found.revoked_at is not None:
            raise AuthError(401, "invalid_refresh")
        now = utcnow()
        if found.expires_at < now:
            found.revoked_at = now
            await self.store.save_session(found)
            raise AuthError(401, "invalid_refresh")
        raw = new_refresh_token()
        new_sess, _placeholder = await self.issue_session(
            found.user_id, ip=ip, user_agent=found.device_label, family_id=found.family_id,
        )
        # issue_session already stored new_sess with a random refresh; replace hash
        new_sess.refresh_hash = hash_token(raw)
        new_sess.version = found.version + 1
        new_sess.device_label = found.device_label
        new_sess.auth_at = found.auth_at  # refresh is not a fresh login
        await self.store.save_session(new_sess)
        found.revoked_at = now
        found.replaced_by = new_sess.id
        await self.store.save_session(found)
        return new_sess, raw

    async def load_access(self, payload: dict | None) -> tuple[UserRecord, SessionRecord] | None:
        if not payload:
            return None
        sid = str(payload.get("sid") or "")
        version = payload.get("v")
        sess = await self.store.get_session(sid)
        if sess is None or sess.revoked_at is not None:
            return None
        if version is not None and int(version) != int(sess.version):
            return None
        if sess.expires_at < utcnow():
            return None
        user = await self.store.get_user(sess.user_id)
        if user is None or user.status != "active":
            return None
        sess.last_seen_at = utcnow()
        await self.store.save_session(sess)
        return user, sess

    def session_is_fresh(self, sess: SessionRecord) -> bool:
        return (utcnow() - sess.auth_at).total_seconds() <= FRESH_AUTH_S

    async def recover(self, code: str, *, ip: str | None = None, user_agent: str | None = None) -> dict:
        rec = await self.store.get_recovery_by_hash(hash_token((code or "").strip().lower()))
        # codes are stored as generated (mixed); try raw too
        if rec is None:
            rec = await self.store.get_recovery_by_hash(hash_token((code or "").strip()))
        if rec is None or rec.used_at is not None:
            raise AuthError(401, "invalid_code")
        user = await self.store.get_user(rec.user_id)
        if user is None or user.status != "active":
            raise AuthError(401, "invalid_code")
        rec.used_at = utcnow()
        await self.store.save_recovery(rec)
        sess, refresh = await self.issue_session(user.id, ip=ip, user_agent=user_agent)
        await self._event("recover", user_id=user.id, ip=ip)
        return {"user": self.public_user(user), "session": sess, "refresh": refresh}

    async def logout(self, session: SessionRecord, *, ip: str | None = None) -> None:
        session.revoked_at = utcnow()
        await self.store.save_session(session)
        await self._event("logout", user_id=session.user_id, ip=ip)

    async def logout_all(self, user_id: str, *, ip: str | None = None) -> int:
        n = await self.store.revoke_user_sessions(user_id)
        await self._event("logout_all", user_id=user_id, ip=ip)
        return n

    async def revoke_session(self, user_id: str, session_id: str) -> SessionRecord:
        sess = await self.store.get_session(session_id)
        if sess is None or sess.user_id != user_id:
            raise AuthError(404, "not_found")
        sess.revoked_at = utcnow()
        await self.store.save_session(sess)
        return sess

    def public_user(self, user: UserRecord, *, methods: list | None = None, csrf: str | None = None) -> dict:
        body = {
            "id": user.id,
            "status": user.status,
            "nickname": user.nickname,
            "native_lang": user.native_lang,
            "ui_lang": user.ui_lang,
            "profile_private": user.profile_private,
            "created_at": user.created_at.isoformat(),
        }
        if methods is not None:
            body["methods"] = methods
        if csrf is not None:
            body["csrf_token"] = csrf
        return body

    def public_session(self, sess: SessionRecord) -> dict:
        return {
            "id": sess.id,
            "family_id": sess.family_id,
            "created_at": sess.created_at.isoformat(),
            "last_seen_at": sess.last_seen_at.isoformat(),
            "expires_at": sess.expires_at.isoformat(),
            "device_label": sess.device_label,
            "current": False,
        }

    async def public_methods(self, user_id: str) -> list[dict]:
        rows = await self.store.list_identities(user_id)
        creds = {c.identity_id: c for c in await self.store.list_credentials(user_id)}
        out = []
        for ident in rows:
            item = {
                "id": ident.id,
                "provider": ident.provider,
                "created_at": ident.created_at.isoformat(),
            }
            cred = creds.get(ident.id)
            if cred is not None:
                if cred.device_label:
                    item["label"] = cred.device_label
                if cred.cloned_at is not None:
                    item["cloned"] = True
            out.append(item)
        return out

    # --- phone ---

    def _subject_phone(self, phone_e164: str) -> str:
        return phone_subject(self.log_salt, phone_e164)

    async def start_phone(
        self, phone_e164: str, channel: str, *, ip: str | None = None, user_id: str | None = None,
    ) -> dict:
        if self.phone_provider is None:
            raise AuthError(503, "sms_unconfigured")
        if channel not in ("sms", "call"):
            raise AuthError(400, "invalid_channel")
        latest = await self.store.latest_challenge(self._subject_phone(phone_e164), "phone_otp")
        if latest and (utcnow() - latest.created_at).total_seconds() < 60:
            raise AuthError(429, "resend_cooldown")
        result: StartResult = await self.phone_provider.start(phone_e164, channel)
        if not result.ok:
            raise AuthError(502, result.error or "provider_error")
        ch = ChallengeRecord(
            id=new_id(), kind="phone_otp", subject_hash=self._subject_phone(phone_e164),
            channel=channel, provider=result.provider, provider_ref=result.provider_ref,
            code_hash=result.code_hash, expires_at=utcnow() + timedelta(seconds=PHONE_OTP_TTL_S),
            ip_hash=ip_hash(self.log_salt, ip) if ip else None, user_id=user_id,
        )
        await self.store.create_challenge(ch)
        await self._event("phone_start", user_id=user_id, ip=ip, channel=channel)
        body = {
            "ok": True,
            "channel": channel,
            "expires_in": PHONE_OTP_TTL_S,
            "resend_after": 60,
            "challenge_id": ch.id,
        }
        if self.allow_debug_otp and result.debug_code:
            body["debug_code"] = result.debug_code
        return body

    async def _check_phone_code(self, phone_e164: str, code: str) -> ChallengeRecord:
        if self.phone_provider is None:
            raise AuthError(503, "sms_unconfigured")
        code = (code or "").strip()
        if not code:
            raise AuthError(400, "code_required")
        ch = await self.store.latest_challenge(self._subject_phone(phone_e164), "phone_otp")
        if ch is None:
            raise AuthError(401, "invalid_code")
        if ch.consumed_at is not None:
            raise AuthError(401, "invalid_code")
        if ch.expires_at < utcnow():
            raise AuthError(401, "code_expired")
        if ch.attempts >= ch.max_attempts:
            raise AuthError(429, "attempts_exhausted")
        ch.attempts += 1
        ok = await self.phone_provider.check(phone_e164, code, ch.provider_ref, ch.code_hash)
        if not ok:
            await self.store.save_challenge(ch)
            if ch.attempts >= ch.max_attempts:
                raise AuthError(429, "attempts_exhausted")
            raise AuthError(401, "invalid_code")
        ch.consumed_at = utcnow()
        await self.store.save_challenge(ch)
        return ch

    async def verify_phone(
        self, phone_e164: str, code: str, *, ip: str | None = None, user_agent: str | None = None,
    ) -> dict:
        await self._check_phone_code(phone_e164, code)
        subject = self._subject_phone(phone_e164)
        ident = await self.store.get_identity("phone", subject)
        created = False
        if ident is None:
            user = UserRecord(id=new_id())
            await self.store.create_user(user)
            ident = IdentityRecord(
                id=new_id(), user_id=user.id, provider="phone", subject=subject,
                phone_enc=encrypt_pii(self.enc_key, phone_e164),
            )
            await self.store.create_identity(ident)
            created = True
        else:
            user = await self.store.get_user(ident.user_id)
            if user is None or user.status != "active":
                raise AuthError(401, "invalid_code")
        sess, refresh = await self.issue_session(user.id, ip=ip, user_agent=user_agent)
        await self._event("phone_verify", user_id=user.id, ip=ip, created=int(created))
        return {
            "user": self.public_user(user),
            "session": sess,
            "refresh": refresh,
            "created": created,
        }

    async def link_phone(
        self, user: UserRecord, session: SessionRecord, phone_e164: str, code: str, *, ip: str | None = None,
    ) -> dict:
        if not self.session_is_fresh(session):
            raise AuthError(403, "fresh_session_required")
        await self._check_phone_code(phone_e164, code)
        subject = self._subject_phone(phone_e164)
        existing = await self.store.get_identity("phone", subject)
        if existing is not None:
            if existing.user_id == user.id:
                return {"ok": True, "linked": True, "already": True}
            # Never auto-merge.
            raise AuthError(409, "phone_taken")
        ident = IdentityRecord(
            id=new_id(), user_id=user.id, provider="phone", subject=subject,
            phone_enc=encrypt_pii(self.enc_key, phone_e164),
        )
        await self.store.create_identity(ident)
        await self._event("phone_link", user_id=user.id, ip=ip)
        return {"ok": True, "linked": True, "method": {"id": ident.id, "provider": "phone"}}

    # --- Sign in with Apple ---

    def apple_enabled(self) -> bool:
        return self.apple is not None

    def _require_apple(self) -> AppleClient:
        if self.apple is None:
            raise AuthError(503, "apple_unconfigured")
        return self.apple

    def _apple_email_fields(self, email: str | None) -> dict:
        if not email:
            return {"email_hash": None, "email_enc": None}
        return {
            "email_hash": email_hash(self.log_salt, email),
            "email_enc": encrypt_pii(self.enc_key, email),
        }

    async def _maybe_nickname(self, user: UserRecord, name: dict | None) -> None:
        if user.nickname or not name:
            return
        nick = nickname_from_apple_name(name)
        if not nick:
            return
        taken = await self.store.get_user_by_nickname(nick)
        if taken is not None:
            return
        user.nickname = nick
        user.updated_at = utcnow()
        await self.store.save_user(user)

    async def start_apple(
        self, *, intent: str = "signin", user_id: str | None = None, ip: str | None = None,
    ) -> dict:
        apple = self._require_apple()
        if intent not in ("signin", "link"):
            raise AuthError(400, "invalid_intent")
        if intent == "link" and not user_id:
            raise AuthError(401, "not signed in")
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier, challenge = pkce_pair()
        packed = json.dumps({"v": verifier, "n": nonce}, separators=(",", ":"))
        ch = ChallengeRecord(
            id=new_id(), kind="apple_oauth", subject_hash=hash_token(state),
            channel=intent, provider="apple", provider_ref=packed,
            expires_at=utcnow() + timedelta(seconds=OAUTH_TTL_S),
            ip_hash=ip_hash(self.log_salt, ip) if ip else None,
            user_id=user_id if intent == "link" else None,
        )
        await self.store.create_challenge(ch)
        await self._event("apple_start", user_id=user_id, ip=ip, intent=intent)
        return {
            "url": apple.authorization_url(state=state, nonce=nonce, challenge=challenge),
            "challenge_id": ch.id,
            "intent": intent,
        }

    async def _load_apple_challenge(self, state: str) -> ChallengeRecord:
        state = (state or "").strip()
        if not state:
            raise AuthError(401, "invalid_state")
        ch = await self.store.latest_challenge(hash_token(state), "apple_oauth")
        if ch is None or ch.consumed_at is not None:
            raise AuthError(401, "invalid_state")
        if ch.expires_at < utcnow():
            raise AuthError(401, "invalid_state")
        return ch

    async def _consume_challenge(self, ch: ChallengeRecord) -> None:
        ch.consumed_at = utcnow()
        await self.store.save_challenge(ch)

    async def _apple_identity_from_code(self, ch: ChallengeRecord, code: str):
        apple = self._require_apple()
        code = (code or "").strip()
        if not code:
            raise AuthError(400, "code_required")
        try:
            packed = json.loads(ch.provider_ref or "{}")
            verifier = packed["v"]
            nonce = packed["n"]
        except Exception:
            raise AuthError(401, "invalid_state")
        try:
            tokens = await apple.exchange_code(code, verifier)
            ident = await apple.validate_id_token(str(tokens.get("id_token") or ""), nonce=nonce)
        except AppleError as exc:
            raise AuthError(401, exc.code)
        return ident

    async def complete_apple(
        self,
        *,
        code: str,
        state: str,
        user_form: Any = None,
        current_user: UserRecord | None = None,
        session: SessionRecord | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> dict:
        ch = await self._load_apple_challenge(state)
        if ch.channel == "link":
            if current_user is None or session is None:
                raise AuthError(401, "not signed in")
            if ch.user_id != current_user.id:
                raise AuthError(401, "invalid_state")
            if not self.session_is_fresh(session):
                raise AuthError(403, "fresh_session_required")
        await self._consume_challenge(ch)
        apple_id = await self._apple_identity_from_code(ch, code)
        form = parse_apple_user_form(user_form)
        existing = await self.store.get_identity("apple", apple_id.subject)

        if ch.channel == "link":
            if existing is not None:
                if existing.user_id == current_user.id:
                    return {"ok": True, "linked": True, "already": True, "link": True}
                # Never auto-merge with the account that already owns this Apple sub.
                raise AuthError(409, "apple_taken")
            ident = IdentityRecord(
                id=new_id(), user_id=current_user.id, provider="apple",
                subject=apple_id.subject, email_verified=apple_id.email_verified,
                **self._apple_email_fields(apple_id.email),
            )
            await self.store.create_identity(ident)
            await self._maybe_nickname(
                current_user, form.get("name") if isinstance(form, dict) else None,
            )
            await self._event("apple_link", user_id=current_user.id, ip=ip)
            return {
                "ok": True, "linked": True, "link": True,
                "method": {"id": ident.id, "provider": "apple"},
                "private_relay": apple_id.private_relay,
            }

        created = False
        if existing is None:
            # Never look up or merge by email (including private-relay addresses).
            user = UserRecord(id=new_id())
            await self.store.create_user(user)
            ident = IdentityRecord(
                id=new_id(), user_id=user.id, provider="apple", subject=apple_id.subject,
                email_verified=apple_id.email_verified, **self._apple_email_fields(apple_id.email),
            )
            await self.store.create_identity(ident)
            await self._maybe_nickname(user, form.get("name") if isinstance(form, dict) else None)
            created = True
        else:
            user = await self.store.get_user(existing.user_id)
            if user is None or user.status != "active":
                raise AuthError(401, "invalid_state")
            # Name is only sent on first authorization; email may appear once too.
            if apple_id.email and not existing.email_enc:
                existing.email_verified = apple_id.email_verified
                fields = self._apple_email_fields(apple_id.email)
                existing.email_hash = fields["email_hash"]
                existing.email_enc = fields["email_enc"]
                await self.store.save_identity(existing)
        sess, refresh = await self.issue_session(user.id, ip=ip, user_agent=user_agent)
        await self._event("apple_signin", user_id=user.id, ip=ip, created=int(created))
        log.info("apple sign-in user=%s created=%s", self.uid_log(user.id), int(created))
        return {
            "user": self.public_user(user),
            "session": sess,
            "refresh": refresh,
            "created": created,
            "private_relay": apple_id.private_relay,
        }

    async def handle_apple_notification(self, payload_jwt: str) -> dict:
        apple = self._require_apple()
        token = (payload_jwt or "").strip()
        if not token:
            raise AuthError(400, "invalid_notification")
        try:
            claims = await apple.validate_notification(token)
        except AppleError as exc:
            raise AuthError(401, exc.code)
        raw_events = claims.get("events")
        parsed: Any = raw_events
        if isinstance(raw_events, str):
            try:
                parsed = json.loads(raw_events)
            except Exception:
                parsed = None
        events = parsed if isinstance(parsed, list) else ([parsed] if isinstance(parsed, dict) else [])
        handled = 0
        close_users: list[str] = []
        for event in events:
            if not isinstance(event, dict):
                continue
            etype = str(event.get("type") or "")
            sub = str(event.get("sub") or "").strip()
            if not sub:
                continue
            ident = await self.store.get_identity("apple", sub)
            if ident is None:
                continue
            user = await self.store.get_user(ident.user_id)
            if etype in ("consent-revoked", "account-delete"):
                await self.store.delete_identity(ident.id)
                remaining = await self.store.list_identities(ident.user_id)
                revoked = 0
                if not remaining and user is not None:
                    user.status = "deleting"
                    user.updated_at = utcnow()
                    await self.store.save_user(user)
                    revoked = await self.store.revoke_user_sessions(ident.user_id)
                    close_users.append(ident.user_id)
                await self._event(
                    "apple_" + etype.replace("-", "_"),
                    user_id=ident.user_id,
                    remaining=len(remaining),
                    revoked=revoked,
                )
                log.info(
                    "apple notification type=%s user=%s remaining=%s",
                    etype, self.uid_log(ident.user_id), len(remaining),
                )
                handled += 1
            elif etype == "email-disabled" and ident.email_enc:
                ident.email_enc = None
                ident.email_hash = None
                ident.email_verified = False
                await self.store.save_identity(ident)
                await self._event("apple_email_disabled", user_id=ident.user_id)
                handled += 1
            elif etype == "email-enabled":
                await self._event("apple_email_enabled", user_id=ident.user_id)
                handled += 1
        return {"ok": True, "handled": handled, "close_users": close_users}

    async def unlink_method(self, user_id: str, ident_id: str) -> None:
        ident = await self.store.get_identity_by_id(ident_id)
        if ident is None or ident.user_id != user_id:
            raise AuthError(404, "not_found")
        methods = await self.store.list_identities(user_id)
        if len(methods) <= 1:
            raise AuthError(400, "last_method")
        if ident.provider == PASSKEY_PROVIDER:
            await self.store.delete_credential_by_identity(ident_id)
        await self.store.delete_identity(ident_id)
        await self._event("method_unlink", user_id=user_id, provider=ident.provider)

    # --- email ---

    def _subject_email(self, email: str) -> str:
        return email_subject(self.log_salt, email)

    def _email_identity_fields(self, email: str) -> dict[str, Any]:
        subject = self._subject_email(email)
        return {
            "subject": subject,
            "email_hash": subject,
            "email_enc": encrypt_pii(self.enc_key, email),
            "email_verified": True,
        }

    async def _latest_email_challenge(self, subject: str):
        latest = None
        for kind in EMAIL_CHALLENGE_KINDS:
            ch = await self.store.latest_challenge(subject, kind)
            if ch is None:
                continue
            if latest is None or ch.created_at > latest.created_at:
                latest = ch
        return latest

    async def _consume_email_challenges(self, subject: str) -> None:
        now = utcnow()
        for kind in EMAIL_CHALLENGE_KINDS:
            ch = await self.store.latest_challenge(subject, kind)
            if ch is None or ch.consumed_at is not None:
                continue
            ch.consumed_at = now
            await self.store.save_challenge(ch)

    def _email_copy(
        self, *, code: str | None, link: str | None, ttl_min: int,
    ) -> tuple[str, str, str]:
        name = self.app_name
        subject = f"{name} sign-in"
        lines = [
            f"Use this to sign in to {name}.",
            f"It expires in {ttl_min} minutes and can be used once.",
            "",
        ]
        html_parts = [
            f"<p>Use this to sign in to {html_escape(name)}.</p>",
            f"<p>It expires in {ttl_min} minutes and can be used once.</p>",
        ]
        if code:
            lines.extend([f"Code: {code}", ""])
            html_parts.append(f"<p>Code: {html_escape(code)}</p>")
        if link:
            lines.extend([f"Link: {link}", ""])
            html_parts.append(
                f'<p><a href="{html_escape(link, quote=True)}">Open sign-in link</a></p>'
            )
        lines.append("If you did not request this, ignore this message.")
        html_parts.append("<p>If you did not request this, ignore this message.</p>")
        return subject, "\n".join(lines), "".join(html_parts)

    def _magic_link_url(self, origin: str, token: str) -> str:
        return f"{origin.rstrip('/')}/api/auth/email/consume?token={token}"

    async def start_email(
        self,
        email: str,
        channel: str,
        *,
        ip: str | None = None,
        user_id: str | None = None,
        origin: str = "",
    ) -> dict:
        if self.mail_provider is None:
            raise AuthError(503, "email_unconfigured")
        if channel not in ("code", "link", "both"):
            raise AuthError(400, "invalid_channel")
        if channel in ("link", "both") and not (origin or "").strip():
            raise AuthError(400, "origin_required")
        subject = self._subject_email(email)
        latest = await self._latest_email_challenge(subject)
        if latest and (utcnow() - latest.created_at).total_seconds() < 60:
            raise AuthError(429, "resend_cooldown")
        want_code = channel in ("code", "both")
        want_link = channel in ("link", "both")
        code = new_otp_code() if want_code else None
        token = new_magic_token() if want_link else None
        ttl_min = EMAIL_OTP_TTL_S // 60
        link = self._magic_link_url(origin, token) if token else None
        mail_subject, text, html = self._email_copy(code=code, link=link, ttl_min=ttl_min)
        result: MailSendResult = await self.mail_provider.send(
            to_email=email, subject=mail_subject, text=text, html=html,
        )
        if not result.ok:
            raise AuthError(502, result.error or "provider_error")
        now = utcnow()
        expires = now + timedelta(seconds=EMAIL_OTP_TTL_S)
        ip_h = ip_hash(self.log_salt, ip) if ip else None
        target_enc = encrypt_pii(self.enc_key, email)
        primary_id = None
        if code:
            ch = ChallengeRecord(
                id=new_id(), kind="email_otp", subject_hash=subject,
                channel="code", provider=result.provider, provider_ref=result.provider,
                code_hash=hash_token(code), expires_at=expires,
                ip_hash=ip_h, user_id=user_id, target_enc=target_enc,
            )
            await self.store.create_challenge(ch)
            primary_id = ch.id
        if token:
            ch = ChallengeRecord(
                id=new_id(), kind="email_link", subject_hash=subject,
                channel="link", provider=result.provider, provider_ref=result.provider,
                code_hash=hash_token(token), expires_at=expires,
                ip_hash=ip_h, user_id=user_id, target_enc=target_enc,
            )
            await self.store.create_challenge(ch)
            if primary_id is None:
                primary_id = ch.id
        await self._event("email_start", user_id=user_id, ip=ip, channel=channel)
        body = {
            "ok": True,
            "channel": channel,
            "expires_in": EMAIL_OTP_TTL_S,
            "resend_after": 60,
            "challenge_id": primary_id,
        }
        if self.allow_debug_otp and code:
            body["debug_code"] = code
        if self.allow_debug_otp and token:
            body["debug_token"] = token
        return body

    async def _check_email_code(self, email: str, code: str) -> ChallengeRecord:
        code = (code or "").strip()
        if not code:
            raise AuthError(400, "code_required")
        ch = await self.store.latest_challenge(self._subject_email(email), "email_otp")
        if ch is None or ch.consumed_at is not None:
            raise AuthError(401, "invalid_code")
        if ch.expires_at < utcnow():
            raise AuthError(401, "code_expired")
        if ch.attempts >= ch.max_attempts:
            raise AuthError(429, "attempts_exhausted")
        ch.attempts += 1
        stored = ch.code_hash or ""
        if len(stored) != 64 or not secrets.compare_digest(hash_token(code), stored):
            await self.store.save_challenge(ch)
            if ch.attempts >= ch.max_attempts:
                raise AuthError(429, "attempts_exhausted")
            raise AuthError(401, "invalid_code")
        ch.consumed_at = utcnow()
        await self.store.save_challenge(ch)
        await self._consume_email_challenges(ch.subject_hash)
        return ch

    async def _check_email_token(self, token: str) -> ChallengeRecord:
        token = (token or "").strip()
        if not token:
            raise AuthError(400, "token_required")
        ch = await self.store.get_challenge_by_code_hash(hash_token(token))
        if ch is None or ch.kind != "email_link" or ch.consumed_at is not None:
            raise AuthError(401, "invalid_code")
        if ch.expires_at < utcnow():
            raise AuthError(401, "code_expired")
        if ch.attempts >= ch.max_attempts:
            raise AuthError(429, "attempts_exhausted")
        ch.attempts += 1
        ch.consumed_at = utcnow()
        await self.store.save_challenge(ch)
        await self._consume_email_challenges(ch.subject_hash)
        return ch

    async def _session_for_email(
        self, email: str, *, ip: str | None = None, user_agent: str | None = None,
    ) -> dict:
        subject = self._subject_email(email)
        ident = await self.store.get_identity("email", subject)
        created = False
        if ident is None:
            user = UserRecord(id=new_id())
            await self.store.create_user(user)
            fields = self._email_identity_fields(email)
            ident = IdentityRecord(
                id=new_id(), user_id=user.id, provider="email", **fields,
            )
            await self.store.create_identity(ident)
            created = True
        else:
            user = await self.store.get_user(ident.user_id)
            if user is None or user.status != "active":
                raise AuthError(401, "invalid_code")
        sess, refresh = await self.issue_session(user.id, ip=ip, user_agent=user_agent)
        return {
            "user": self.public_user(user),
            "session": sess,
            "refresh": refresh,
            "created": created,
        }

    async def verify_email(
        self, email: str, code: str, *, ip: str | None = None, user_agent: str | None = None,
    ) -> dict:
        await self._check_email_code(email, code)
        out = await self._session_for_email(email, ip=ip, user_agent=user_agent)
        await self._event("email_verify", user_id=out["user"]["id"], ip=ip, created=int(out["created"]))
        return out

    def _email_from_challenge(self, ch: ChallengeRecord) -> str | None:
        return decrypt_pii(self.enc_key, ch.target_enc)

    async def consume_email_token(
        self, token: str, *, ip: str | None = None, user_agent: str | None = None,
    ) -> dict:
        ch = await self._check_email_token(token)
        email = self._email_from_challenge(ch)
        ident = await self.store.get_identity("email", ch.subject_hash)
        created = False
        if ident is None:
            user = UserRecord(id=new_id())
            await self.store.create_user(user)
            ident = IdentityRecord(
                id=new_id(), user_id=user.id, provider="email",
                subject=ch.subject_hash, email_hash=ch.subject_hash,
                email_enc=encrypt_pii(self.enc_key, email) if email else ch.target_enc,
                email_verified=True,
            )
            await self.store.create_identity(ident)
            created = True
        else:
            user = await self.store.get_user(ident.user_id)
            if user is None or user.status != "active":
                raise AuthError(401, "invalid_code")
        sess, refresh = await self.issue_session(user.id, ip=ip, user_agent=user_agent)
        await self._event("email_verify", user_id=user.id, ip=ip, created=int(created), channel="link")
        return {
            "user": self.public_user(user),
            "session": sess,
            "refresh": refresh,
            "created": created,
        }

    async def link_email(
        self,
        user: UserRecord,
        session: SessionRecord,
        *,
        email: str | None = None,
        code: str | None = None,
        token: str | None = None,
        ip: str | None = None,
    ) -> dict:
        if not self.session_is_fresh(session):
            raise AuthError(403, "fresh_session_required")
        if token:
            ch = await self._check_email_token(token)
            subject = ch.subject_hash
            email = email or self._email_from_challenge(ch)
        else:
            if not email:
                raise AuthError(400, "email_required")
            await self._check_email_code(email, code or "")
            subject = self._subject_email(email)
        existing = await self.store.get_identity("email", subject)
        if existing is not None:
            if existing.user_id == user.id:
                return {"ok": True, "linked": True, "already": True}
            raise AuthError(409, "email_taken")
        fields = {
            "subject": subject,
            "email_hash": subject,
            "email_enc": encrypt_pii(self.enc_key, email) if email else None,
            "email_verified": True,
        }
        ident = IdentityRecord(
            id=new_id(), user_id=user.id, provider="email", **fields,
        )
        await self.store.create_identity(ident)
        await self._event("email_link", user_id=user.id, ip=ip)
        return {"ok": True, "linked": True, "method": {"id": ident.id, "provider": "email"}}

    # --- Google OIDC ---

    def google_enabled(self) -> bool:
        return self.google is not None and self.google.enabled()

    def google_status(self, *, accounts: bool) -> dict:
        if not accounts or self.google is None:
            return {
                "enabled": False,
                "platforms": {p: False for p in PLATFORMS},
                "scopes": list(GOOGLE_SCOPES),
            }
        return self.google.public_status()

    def _google_ready(self, platform: str | None = None) -> GoogleOidc:
        if self.google is None or not self.google.enabled():
            raise AuthError(503, "google_unconfigured")
        if platform is not None and not self.google.platform_ready(platform):
            raise AuthError(400, "unsupported_platform")
        return self.google

    async def start_google(
        self,
        *,
        platform: str = "web",
        intent: str = "login",
        confirm: bool = False,
        user_id: str | None = None,
        session: SessionRecord | None = None,
        ip: str | None = None,
    ) -> dict:
        platform = (platform or "web").strip().lower()
        intent = (intent or "login").strip().lower()
        if platform not in PLATFORMS:
            raise AuthError(400, "unsupported_platform")
        if intent not in ("login", "link"):
            raise AuthError(400, "invalid_intent")
        oidc = self._google_ready(platform)
        if intent == "link":
            if not user_id or session is None:
                raise AuthError(401, "not signed in")
            if not confirm:
                raise AuthError(400, "confirm_required")
            if not self.session_is_fresh(session):
                raise AuthError(403, "fresh_session_required")
        else:
            user_id = None
        redirect_uri = oidc.redirect_uri(platform)
        if not is_https_redirect_uri(redirect_uri):
            raise AuthError(503, "google_unconfigured")
        client_id = oidc.client_id(platform)
        verifier = new_pkce_verifier()
        enc = encrypt_pii(self.enc_key, verifier)
        if not enc:
            raise AuthError(503, "google_unconfigured")
        state = new_oauth_token()
        nonce = new_oauth_token()
        rec = OAuthStateRecord(
            id=new_id(),
            state_hash=hash_token(state),
            nonce_hash=hash_token(nonce),
            code_verifier_enc=enc,
            platform=platform,
            intent=intent,
            redirect_uri=redirect_uri,
            client_id=client_id,
            expires_at=utcnow() + timedelta(seconds=OAUTH_TTL_S),
            ip_hash=ip_hash(self.log_salt, ip) if ip else None,
            user_id=user_id,
        )
        await self.store.create_oauth_state(rec)
        url = oidc.authorization_url(
            client_id=client_id, redirect_uri=redirect_uri,
            state=state, nonce=nonce, challenge=pkce_s256_challenge(verifier),
        )
        await self._event("google_start", user_id=user_id, ip=ip, platform=platform, intent=intent)
        return {
            "ok": True,
            "authorization_url": url,
            "expires_in": OAUTH_TTL_S,
            "platform": platform,
            "intent": intent,
        }

    async def _load_google_state(self, state: str) -> OAuthStateRecord:
        raw = (state or "").strip()
        if not raw:
            raise AuthError(400, "invalid_state")
        rec = await self.store.get_oauth_state_by_hash(hash_token(raw))
        if rec is None or rec.consumed_at is not None:
            raise AuthError(401, "invalid_state")
        if rec.expires_at < utcnow():
            rec.consumed_at = utcnow()
            await self.store.save_oauth_state(rec)
            raise AuthError(401, "state_expired")
        rec.consumed_at = utcnow()
        await self.store.save_oauth_state(rec)
        return rec

    def _google_identity_fields(self, claims: dict) -> tuple[str, str | None, str | None, bool]:
        sub = str(claims.get("sub") or "")
        subject = google_subject(self.log_salt, sub)
        email = claims.get("email")
        ev = claims.get("email_verified")
        verified = ev is True or ev == "true"
        email_h = None
        email_e = None
        if isinstance(email, str) and email.strip() and verified:
            email_h = email_hash(self.log_salt, email)
            email_e = encrypt_pii(self.enc_key, email.strip().lower())
        return subject, email_h, email_e, verified

    async def finish_google(
        self,
        *,
        code: str,
        state: str,
        error: str = "",
        ip: str | None = None,
        user_agent: str | None = None,
        current_user_id: str | None = None,
    ) -> dict:
        oidc = self._google_ready()
        if error:
            try:
                await self._load_google_state(state)
            except AuthError:
                pass
            raise AuthError(401, "oauth_denied")
        code = (code or "").strip()
        if not code:
            raise AuthError(400, "code_required")
        rec = await self._load_google_state(state)
        if not oidc.platform_ready(rec.platform):
            raise AuthError(503, "google_unconfigured")
        verifier = decrypt_pii(self.enc_key, rec.code_verifier_enc)
        if not verifier:
            raise AuthError(401, "invalid_state")
        try:
            token_body = await oidc.exchange_code(
                code=code,
                code_verifier=verifier,
                redirect_uri=rec.redirect_uri,
                client_id=rec.client_id,
                client_secret=oidc.client_secret(rec.platform),
            )
        except GoogleOidcError as e:
            raise AuthError(401 if e.code != "google_unavailable" else 503, e.code)
        id_token = str(token_body.get("id_token") or "")
        nonce = unverified_nonce(id_token)
        if not nonce or not hmac.compare_digest(hash_token(nonce), rec.nonce_hash):
            raise AuthError(401, "nonce_mismatch")
        try:
            claims = await oidc.verify_id_token(id_token, audience=rec.client_id, nonce=nonce)
        except GoogleOidcError as e:
            raise AuthError(401 if e.code != "google_unavailable" else 503, e.code)
        subject, email_h, email_e, email_verified = self._google_identity_fields(claims)
        existing = await self.store.get_identity("google", subject)
        if rec.intent == "link":
            return await self._link_google(
                rec, existing, subject, email_h, email_e, email_verified,
                current_user_id=current_user_id, ip=ip,
            )
        created = False
        if existing is None:
            # Never look up by email — matching emails do not merge accounts.
            user = UserRecord(id=new_id())
            await self.store.create_user(user)
            ident = IdentityRecord(
                id=new_id(), user_id=user.id, provider="google", subject=subject,
                email_hash=email_h, email_enc=email_e, email_verified=email_verified,
            )
            await self.store.create_identity(ident)
            created = True
        else:
            user = await self.store.get_user(existing.user_id)
            if user is None or user.status != "active":
                raise AuthError(401, "invalid_id_token")
        sess, refresh = await self.issue_session(user.id, ip=ip, user_agent=user_agent)
        await self._event("google_login", user_id=user.id, ip=ip, created=int(created), platform=rec.platform)
        return {
            "user": self.public_user(user),
            "session": sess,
            "refresh": refresh,
            "created": created,
        }

    async def _link_google(
        self,
        rec: OAuthStateRecord,
        existing: IdentityRecord | None,
        subject: str,
        email_h: str | None,
        email_e: str | None,
        email_verified: bool,
        *,
        current_user_id: str | None,
        ip: str | None,
    ) -> dict:
        if not rec.user_id:
            raise AuthError(401, "not signed in")
        if not current_user_id or current_user_id != rec.user_id:
            raise AuthError(401, "not signed in")
        user = await self.store.get_user(rec.user_id)
        if user is None or user.status != "active":
            raise AuthError(401, "not signed in")
        if existing is not None:
            if existing.user_id == user.id:
                return {"ok": True, "linked": True, "already": True}
            raise AuthError(409, "google_taken")
        ident = IdentityRecord(
            id=new_id(), user_id=user.id, provider="google", subject=subject,
            email_hash=email_h, email_enc=email_e, email_verified=email_verified,
        )
        await self.store.create_identity(ident)
        await self._event("google_link", user_id=user.id, ip=ip, platform=rec.platform)
        return {"ok": True, "linked": True, "method": {"id": ident.id, "provider": "google"}}

    # --- passkeys / WebAuthn ---

    async def _store_webauthn_challenge(
        self,
        *,
        kind: str,
        challenge: bytes,
        ip: str | None,
        user_id: str | None,
        origin: str,
    ) -> ChallengeRecord:
        ch = ChallengeRecord(
            id=new_id(),
            kind=kind,
            subject_hash=hash_token(f"{kind}:{origin}:{user_id or ''}"),
            channel="webauthn",
            provider=PASSKEY_PROVIDER,
            provider_ref=bytes_to_base64url(challenge),
            code_hash=challenge_hash(challenge),
            expires_at=utcnow() + timedelta(seconds=WEBAUTHN_CHALLENGE_TTL_S),
            ip_hash=ip_hash(self.log_salt, ip) if ip else None,
            user_id=user_id,
            max_attempts=5,
        )
        await self.store.create_challenge(ch)
        return ch

    async def _load_webauthn_challenge(self, challenge_id: str, kind: str) -> tuple[ChallengeRecord, bytes]:
        from webauthn.helpers import base64url_to_bytes
        ch = await self.store.get_challenge(challenge_id)
        if ch is None or ch.kind != kind:
            raise AuthError(400, "invalid_challenge")
        if ch.consumed_at is not None:
            raise AuthError(400, "invalid_challenge")
        if ch.expires_at < utcnow():
            raise AuthError(400, "challenge_expired")
        if ch.attempts >= ch.max_attempts:
            raise AuthError(429, "attempts_exhausted")
        try:
            challenge = base64url_to_bytes(ch.provider_ref or "")
        except Exception:
            raise AuthError(400, "invalid_challenge")
        if not challenge or challenge_hash(challenge) != (ch.code_hash or ""):
            raise AuthError(400, "invalid_challenge")
        return ch, challenge

    async def _touch_challenge(self, ch: ChallengeRecord, *, consume: bool) -> None:
        ch.attempts += 1
        if consume:
            ch.consumed_at = utcnow()
        await self.store.save_challenge(ch)

    async def passkey_register_options(
        self,
        user: UserRecord,
        session: SessionRecord,
        *,
        rp_id: str,
        rp_name: str,
        origin: str,
        ip: str | None = None,
    ) -> dict:
        if not self.session_is_fresh(session):
            raise AuthError(403, "fresh_session_required")
        existing = await self.store.list_credentials(user.id)
        challenge = generate_challenge()
        ch = await self._store_webauthn_challenge(
            kind=KIND_REGISTER, challenge=challenge, ip=ip, user_id=user.id, origin=origin,
        )
        public_key = registration_options(
            rp_id=rp_id,
            rp_name=rp_name,
            user_id=user.id,
            user_name=user.nickname or "talking-user",
            existing=existing,
            challenge=challenge,
        )
        await self._event("passkey_register_start", user_id=user.id, ip=ip)
        return {
            "challenge_id": ch.id,
            "expires_in": WEBAUTHN_CHALLENGE_TTL_S,
            "publicKey": public_key,
        }

    async def passkey_register(
        self,
        user: UserRecord,
        session: SessionRecord,
        *,
        challenge_id: str,
        credential: dict,
        rp_id: str,
        origin: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> dict:
        if not self.session_is_fresh(session):
            raise AuthError(403, "fresh_session_required")
        if not isinstance(credential, dict):
            raise AuthError(400, "invalid_passkey")
        ch, challenge = await self._load_webauthn_challenge(challenge_id, KIND_REGISTER)
        if ch.user_id != user.id:
            raise AuthError(400, "invalid_challenge")
        try:
            verification = verify_registration(
                credential, challenge=challenge, rp_id=rp_id, origin=origin,
            )
        except PasskeyError as exc:
            await self._touch_challenge(ch, consume=ch.attempts + 1 >= ch.max_attempts)
            raise AuthError(401, exc.code)
        cred_id = verification.credential_id
        taken = await self.store.get_credential_by_credential_id(cred_id)
        if taken is not None:
            await self._touch_challenge(ch, consume=True)
            raise AuthError(409, "passkey_taken")
        ident = IdentityRecord(
            id=new_id(), user_id=user.id, provider=PASSKEY_PROVIDER,
            subject=passkey_subject(self.log_salt, cred_id),
        )
        rec = CredentialRecord(
            id=new_id(), user_id=user.id, identity_id=ident.id,
            credential_id=cred_id, public_key=verification.credential_public_key,
            sign_count=int(verification.sign_count or 0),
            transports=transports_from(credential),
            aaguid=(verification.aaguid or None),
            backup_eligible=bool(getattr(verification, "credential_backed_up", False)),
            backup_state=bool(getattr(verification, "credential_backed_up", False)),
            device_label=self._device(user_agent),
        )
        try:
            await self.store.create_identity(ident)
            await self.store.create_credential(rec)
        except ValueError:
            await self.store.delete_identity(ident.id)
            await self._touch_challenge(ch, consume=True)
            raise AuthError(409, "passkey_taken")
        await self._touch_challenge(ch, consume=True)
        await self._event("passkey_register", user_id=user.id, ip=ip)
        log.info("passkey registered user=%s", self.uid_log(user.id))
        return {
            "ok": True,
            "method": {
                "id": ident.id,
                "provider": PASSKEY_PROVIDER,
                "created_at": ident.created_at.isoformat(),
                **({"label": rec.device_label} if rec.device_label else {}),
            },
        }

    async def passkey_authenticate_options(
        self, *, rp_id: str, origin: str, ip: str | None = None,
    ) -> dict:
        challenge = generate_challenge()
        ch = await self._store_webauthn_challenge(
            kind=KIND_AUTH, challenge=challenge, ip=ip, user_id=None, origin=origin,
        )
        return {
            "challenge_id": ch.id,
            "expires_in": WEBAUTHN_CHALLENGE_TTL_S,
            "publicKey": authentication_options(rp_id=rp_id, challenge=challenge),
        }

    async def passkey_authenticate(
        self,
        *,
        challenge_id: str,
        credential: dict,
        rp_id: str,
        origin: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> dict:
        if not isinstance(credential, dict):
            raise AuthError(400, "invalid_passkey")
        ch, challenge = await self._load_webauthn_challenge(challenge_id, KIND_AUTH)
        cred_id = credential_id_from(credential)
        if cred_id is None:
            await self._touch_challenge(ch, consume=ch.attempts + 1 >= ch.max_attempts)
            raise AuthError(401, "invalid_passkey")
        rec = await self.store.get_credential_by_credential_id(cred_id)
        if rec is None:
            await self._touch_challenge(ch, consume=ch.attempts + 1 >= ch.max_attempts)
            raise AuthError(401, "invalid_passkey")
        if rec.cloned_at is not None:
            await self._touch_challenge(ch, consume=True)
            raise AuthError(401, "cloned_credential")
        try:
            verification = verify_authentication(
                credential,
                challenge=challenge,
                rp_id=rp_id,
                origin=origin,
                public_key=rec.public_key,
                sign_count=rec.sign_count,
            )
        except PasskeyError as exc:
            consume = exc.cloned or ch.attempts + 1 >= ch.max_attempts
            if exc.cloned:
                rec.cloned_at = utcnow()
                await self.store.save_credential(rec)
                await self._event("passkey_clone", user_id=rec.user_id, ip=ip)
                log.info("passkey clone user=%s", self.uid_log(rec.user_id))
            await self._touch_challenge(ch, consume=consume)
            raise AuthError(401, exc.code)
        new_count = int(verification.new_sign_count or 0)
        if (new_count > 0 or rec.sign_count > 0) and new_count <= rec.sign_count:
            rec.cloned_at = utcnow()
            await self.store.save_credential(rec)
            await self._touch_challenge(ch, consume=True)
            await self._event("passkey_clone", user_id=rec.user_id, ip=ip)
            log.info("passkey clone user=%s", self.uid_log(rec.user_id))
            raise AuthError(401, "cloned_credential")
        handle = credential.get("response", {}).get("userHandle") if isinstance(credential.get("response"), dict) else None
        if handle:
            from webauthn.helpers import base64url_to_bytes
            try:
                raw_handle = base64url_to_bytes(handle) if isinstance(handle, str) else b""
            except Exception:
                raw_handle = b""
            if raw_handle and raw_handle != user_handle(rec.user_id):
                await self._touch_challenge(ch, consume=ch.attempts + 1 >= ch.max_attempts)
                raise AuthError(401, "invalid_passkey")
        user = await self.store.get_user(rec.user_id)
        if user is None or user.status != "active":
            await self._touch_challenge(ch, consume=True)
            raise AuthError(401, "invalid_passkey")
        rec.sign_count = new_count
        rec.last_used_at = utcnow()
        rec.backup_state = bool(getattr(verification, "credential_backed_up", rec.backup_state))
        await self.store.save_credential(rec)
        await self._touch_challenge(ch, consume=True)
        sess, refresh = await self.issue_session(user.id, ip=ip, user_agent=user_agent)
        await self._event("passkey_authenticate", user_id=user.id, ip=ip)
        log.info("passkey sign-in user=%s", self.uid_log(user.id))
        return {"user": self.public_user(user), "session": sess, "refresh": refresh}

