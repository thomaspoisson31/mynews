from __future__ import annotations

import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import Settings

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

SESSION_COOKIE_NAME = "minijournal_session"
OAUTH_STATE_COOKIE = "minijournal_oauth_state"
SESSION_MAX_AGE = 60 * 60 * 24 * 14  # 14 days


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret, salt="minijournal-auth-v1")


def create_session_token(settings: Settings, user: dict[str, Any]) -> str:
    payload = {
        "email": user["email"].lower(),
        "name": user.get("name", user["email"]),
        "picture": user.get("picture", ""),
        "iat": int(time.time()),
    }
    return _serializer(settings).dumps(payload)


def get_current_user(request: Request, settings: Settings) -> dict[str, Any] | None:
    if settings.demo_mode and not settings.oauth_configured:
        return {
            "email": "demo@mon-minijournal.local",
            "name": "Lecteur Démo",
            "picture": "",
            "is_demo": True,
        }
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    try:
        data = _serializer(settings).loads(token, max_age=SESSION_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    email = str(data.get("email", "")).lower()
    if settings.allowed_emails and email not in settings.allowed_emails:
        return None
    return data


def build_google_login_url(settings: Settings) -> tuple[str, str]:
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": settings.google_oauth_client_id,
        "redirect_uri": settings.redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}", state


def verify_oauth_state(request: Request, settings: Settings, state: str | None) -> bool:
    cookie_state = request.cookies.get(OAUTH_STATE_COOKIE)
    if not cookie_state or not state:
        return False
    try:
        expected = _serializer(settings).loads(cookie_state, max_age=600)
    except (BadSignature, SignatureExpired):
        return False
    return secrets.compare_digest(str(expected), str(state))


def sign_oauth_state(settings: Settings, state: str) -> str:
    return _serializer(settings).dumps(state)


async def exchange_code_for_user(settings: Settings, code: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        token_resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_oauth_client_id,
                "client_secret": settings.google_oauth_client_secret,
                "redirect_uri": settings.redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        token_resp.raise_for_status()
        tokens = token_resp.json()
        access_token = tokens.get("access_token")
        if not access_token:
            raise ValueError("Jeton d'accès Google manquant.")

        info_resp = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        info_resp.raise_for_status()
        return info_resp.json()


def is_email_allowed(settings: Settings, email: str) -> bool:
    if not settings.allowed_emails:
        return False
    return email.strip().lower() in settings.allowed_emails
