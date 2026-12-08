"""/api/auth: register, login, refresh, logout, me."""

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.core.deps import get_current_user
from app.core.errors import AppError
from app.core.security import create_access_token
from app.models.user import User
from app.schemas.auth import LoginRequest, MessageResponse, RegisterRequest, TokenResponse, UserOut
from app.services import auth_service
from app.services.login_throttle import LoginThrottle

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE_PATH = "/api/auth"


def _set_refresh_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=token,
        max_age=settings.refresh_token_days * 24 * 3600,
        httponly=True,  # JavaScript can never read it
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path=REFRESH_COOKIE_PATH,  # only sent to auth endpoints
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


def _token_response(user: User, settings: Settings) -> TokenResponse:
    token, expires_in = create_access_token(
        user_id=str(user.id), account_type=user.account_type.value, settings=settings
    )
    return TokenResponse(access_token=token, expires_in=expires_in, user=UserOut.from_user(user))


def _throttle(request: Request) -> LoginThrottle:
    return request.app.state.login_throttle


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    data: RegisterRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    """Create an account and sign the new user in."""
    user = await auth_service.register_user(data)
    refresh, _ = await auth_service.create_session(user, settings, request.headers.get("user-agent"))
    _set_refresh_cookie(response, refresh, settings)
    return _token_response(user, settings)


@router.post("/login", response_model=TokenResponse)
async def login(
    data: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    throttle = _throttle(request)
    client_ip = request.client.host if request.client else "unknown"
    key = f"{data.email}|{client_ip}"
    retry_after = throttle.retry_after(key)
    if retry_after:
        raise AppError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_attempts",
            "Too many failed login attempts. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )
    try:
        user = await auth_service.authenticate(data)
    except AppError as exc:
        if exc.code == "invalid_credentials":
            throttle.record_failure(key)
        raise
    throttle.reset(key)
    refresh, _ = await auth_service.create_session(user, settings, request.headers.get("user-agent"))
    _set_refresh_cookie(response, refresh, settings)
    return _token_response(user, settings)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> TokenResponse | JSONResponse:
    """Exchange the httpOnly refresh cookie for a new access token (rotates the cookie)."""
    raw = request.cookies.get(settings.refresh_cookie_name)
    try:
        user, new_refresh = await auth_service.rotate_session(raw, settings, request.headers.get("user-agent"))
    except AppError as exc:
        failed = JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message, "details": None}},
        )
        _clear_refresh_cookie(failed, settings)
        return failed
    _set_refresh_cookie(response, new_refresh, settings)
    return _token_response(user, settings)


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    await auth_service.revoke_session(request.cookies.get(settings.refresh_cookie_name))
    _clear_refresh_cookie(response, settings)
    return MessageResponse(message="Logged out")


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.from_user(user)
