"""FastAPI dependencies for authentication and role-based authorisation."""

import logging
from collections.abc import Awaitable, Callable

from beanie import PydanticObjectId
from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import TokenError, decode_access_token
from app.models.user import AccountType, User

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)

_UNAUTHENTICATED_HEADERS = {"WWW-Authenticate": "Bearer"}


def _unauthenticated(message: str = "Not authenticated") -> AppError:
    return AppError(status.HTTP_401_UNAUTHORIZED, "not_authenticated", message, _UNAUTHENTICATED_HEADERS)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: Settings = Depends(get_settings),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthenticated()
    try:
        payload = decode_access_token(credentials.credentials, settings)
        user_id = PydanticObjectId(payload["sub"])
    except TokenError as exc:
        raise _unauthenticated(str(exc)) from exc
    except Exception as exc:  # malformed subject
        raise _unauthenticated("Invalid access token") from exc

    user = await User.get(user_id)
    if user is None or not user.is_active:
        raise _unauthenticated("Account not found or disabled")
    return user


def require_roles(*roles: AccountType) -> Callable[..., Awaitable[User]]:
    """Dependency factory: allow only users whose account_type is one of `roles`.

    The role is always read from the database user (not just the token), so a
    role change takes effect immediately.
    """
    allowed = set(roles)

    async def _checker(user: User = Depends(get_current_user)) -> User:
        if user.account_type not in allowed:
            logger.warning(
                "Role denied: user=%s role=%s needs=%s",
                user.id,
                user.account_type.value,
                sorted(r.value for r in allowed),
            )
            raise AppError(
                status.HTTP_403_FORBIDDEN,
                "forbidden",
                "Your account type does not have access to this resource",
            )
        return user

    return _checker
