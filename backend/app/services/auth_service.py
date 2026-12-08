"""Business logic for registration, login and refresh-token sessions."""

import logging
from datetime import timedelta

from fastapi import status
from pymongo.errors import DuplicateKeyError

from app.config import Settings
from app.core.errors import AppError
from app.core.logging import mask_email
from app.core.security import (
    hash_password,
    hash_token,
    new_refresh_token,
    password_needs_rehash,
    verify_password,
)
from app.core.time import utcnow
from app.models.auth_session import AuthSession
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest

logger = logging.getLogger(__name__)

INVALID_CREDENTIALS = "Incorrect email or password"


async def register_user(data: RegisterRequest) -> User:
    if await User.find_one(User.email == data.email) is not None:
        raise AppError(status.HTTP_409_CONFLICT, "email_taken", "An account with this email already exists")
    user = User(
        name=data.name,
        email=data.email,
        phone=data.phone,
        password_hash=hash_password(data.password),
        account_type=data.account_type,
    )
    try:
        await user.insert()
    except DuplicateKeyError as exc:  # race between the check and the insert
        raise AppError(
            status.HTTP_409_CONFLICT, "email_taken", "An account with this email already exists"
        ) from exc
    logger.info("Registered user=%s role=%s email=%s", user.id, user.account_type.value, mask_email(user.email))
    return user


async def authenticate(data: LoginRequest) -> User:
    user = await User.find_one(User.email == data.email)
    if not verify_password(data.password, user.password_hash if user else None) or user is None:
        logger.info("Login failed for email=%s", mask_email(data.email))
        raise AppError(status.HTTP_401_UNAUTHORIZED, "invalid_credentials", INVALID_CREDENTIALS)
    if not user.is_active:
        logger.info("Login refused for disabled user=%s", user.id)
        raise AppError(status.HTTP_403_FORBIDDEN, "account_disabled", "This account has been disabled")

    now = utcnow()
    user.last_login_at = now
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(data.password)
    user.updated_at = now
    await user.save()
    logger.info("Login succeeded user=%s role=%s", user.id, user.account_type.value)
    return user


async def create_session(
    user: User, settings: Settings, user_agent: str | None
) -> tuple[str, AuthSession]:
    """Create a refresh-token session; return the raw token (for the cookie) and the session."""
    token = new_refresh_token()
    session = AuthSession(
        user_id=user.id,  # type: ignore[arg-type]
        token_hash=hash_token(token),
        expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
        user_agent=(user_agent or "")[:200] or None,
    )
    await session.insert()
    return token, session


async def rotate_session(
    raw_token: str | None, settings: Settings, user_agent: str | None
) -> tuple[User, str]:
    """Validate a refresh token, revoke it and issue a new one."""
    invalid = AppError(status.HTTP_401_UNAUTHORIZED, "invalid_refresh", "Session expired. Please log in again.")
    if not raw_token:
        raise invalid

    session = await AuthSession.find_one(AuthSession.token_hash == hash_token(raw_token))
    now = utcnow()
    if session is None:
        raise invalid
    if session.revoked_at is not None:
        # A revoked token was replayed: assume theft, end every session of this user.
        await revoke_all_sessions(session.user_id)
        logger.warning("Refresh token reuse detected; revoked all sessions for user=%s", session.user_id)
        raise invalid
    if session.expires_at <= now:
        raise invalid

    user = await User.get(session.user_id)
    if user is None or not user.is_active:
        raise invalid

    new_token, new_session = await create_session(user, settings, user_agent)
    session.revoked_at = now
    session.replaced_by = new_session.id
    await session.save()
    return user, new_token


async def revoke_session(raw_token: str | None) -> None:
    if not raw_token:
        return
    session = await AuthSession.find_one(AuthSession.token_hash == hash_token(raw_token))
    if session is not None and session.revoked_at is None:
        session.revoked_at = utcnow()
        await session.save()
        logger.info("Logged out session for user=%s", session.user_id)


async def revoke_all_sessions(user_id) -> None:  # noqa: ANN001 - PydanticObjectId
    await AuthSession.find(AuthSession.user_id == user_id, AuthSession.revoked_at == None).update_many(  # noqa: E711
        {"$set": {"revoked_at": utcnow()}}
    )
