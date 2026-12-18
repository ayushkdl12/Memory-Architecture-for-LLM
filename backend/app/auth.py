"""Server-side user identity.

Demo mode ("demo") keeps the single-user application working unchanged. In
token mode ("token") every request must carry ``Authorization: Bearer <token>``
and the user is derived from a server-held token map
(``AUTH_TOKENS="token:user-uuid,token2:user-uuid2"``).

The user ID is never taken from a request body, query parameter or an
unverified header: a client cannot choose who it is.
"""
from __future__ import annotations

import hmac
import uuid

from fastapi import Header, HTTPException

from .config import settings
from .demo import demo_user_id


def parse_tokens(raw: str) -> dict[str, uuid.UUID]:
    """Parse "token:uuid,token2:uuid2" into a mapping (invalid pairs skipped)."""
    tokens: dict[str, uuid.UUID] = {}
    for pair in (raw or "").split(","):
        token, _, uid = pair.strip().partition(":")
        if not token or not uid:
            continue
        try:
            tokens[token] = uuid.UUID(uid)
        except ValueError:
            continue
    return tokens


def resolve_token(token: str, tokens: dict[str, uuid.UUID]) -> uuid.UUID | None:
    """Constant-time token lookup: every entry is compared, no early exit."""
    match = None
    for known, uid in tokens.items():
        if hmac.compare_digest(known, token):
            match = uid
    return match


def current_user_id(authorization: str | None = Header(default=None)) -> uuid.UUID:
    """FastAPI dependency: the authenticated user for this request."""
    mode = settings.auth_mode.strip().lower()
    if mode == "demo":
        return demo_user_id()
    if mode != "token":
        raise HTTPException(status_code=500, detail="auth_mode misconfigured")
    scheme, _, token = (authorization or "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="Missing bearer token")
    user_id = resolve_token(token, parse_tokens(settings.auth_tokens))
    if user_id is None:
        raise HTTPException(status_code=401, detail="Invalid token")
    return user_id


def get_or_create_user(db, user_id: uuid.UUID):
    """Ensure the authenticated identity has a User row (FK target)."""
    from .models import User

    user = db.get(User, user_id)
    if user is None:
        name = "Demo User" if settings.auth_mode.strip().lower() == "demo" else "Authenticated User"
        user = User(user_id=user_id, name=name)
        db.add(user)
        db.flush()
    return user
