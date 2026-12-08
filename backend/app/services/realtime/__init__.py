"""Real-time device transport (Phase 4).

`RealtimeStore` is the small interface the rest of the backend uses. Two
implementations:

- `FirebaseStore`: Firebase Realtime Database + Firebase Auth custom tokens via
  the Firebase Admin SDK (backend-only credentials). Works against a real project
  or the local Firebase Emulator Suite.
- `MemoryStore`: in-process dictionary with the same behaviour, used by tests.

When Firebase is disabled (`FIREBASE_ENABLED=false`) `get_store()` returns None
and devices use the HTTPS device API only. MongoDB is always the source of truth.
"""

import asyncio
import copy
import logging
import secrets
from pathlib import Path
from typing import Any, Protocol

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


class RealtimeError(Exception):
    """The real-time store could not be reached or rejected a request."""


PROJECT_ROOT = Path(__file__).resolve().parents[4]  # D:\ElderHealthMemory


def check_credentials_location(path: str) -> None:
    """Refuse a service-account file stored inside the project folder, where it could
    end up in Git, a zip for the hardware developer or a frontend build."""
    resolved = Path(path).expanduser().resolve()
    if resolved == PROJECT_ROOT or PROJECT_ROOT in resolved.parents:
        raise RealtimeError("FIREBASE_CREDENTIALS_FILE must be stored outside the project folder")


class RealtimeStore(Protocol):
    name: str

    async def get(self, path: str) -> Any: ...
    async def set(self, path: str, value: Any) -> None: ...
    async def update(self, path: str, values: dict[str, Any]) -> None: ...
    async def delete(self, path: str) -> None: ...
    async def create_custom_token(self, uid: str, claims: dict[str, Any]) -> str: ...
    async def revoke_user_sessions(self, uid: str) -> None: ...


def _parts(path: str) -> list[str]:
    return [p for p in path.strip("/").split("/") if p]


class MemoryStore:
    """Dictionary-backed store with Realtime Database semantics (empty -> absent)."""

    name = "memory"

    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.revoked_uids: list[str] = []
        self.issued_tokens: dict[str, dict] = {}
        self.fail = False  # tests: simulate an outage

    def _check(self) -> None:
        if self.fail:
            raise RealtimeError("simulated outage")

    async def get(self, path: str) -> Any:
        self._check()
        node: Any = self.data
        for p in _parts(path):
            if not isinstance(node, dict) or p not in node:
                return None
            node = node[p]
        return copy.deepcopy(node)

    async def set(self, path: str, value: Any) -> None:
        self._check()
        parts = _parts(path)
        node = self.data
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        if value is None:
            node.pop(parts[-1], None)
        else:
            node[parts[-1]] = copy.deepcopy(value)
        self._prune()

    async def update(self, path: str, values: dict[str, Any]) -> None:
        for k, v in values.items():
            await self.set(f"{path.rstrip('/')}/{k}", v)

    async def delete(self, path: str) -> None:
        await self.set(path, None)

    async def create_custom_token(self, uid: str, claims: dict[str, Any]) -> str:
        self._check()
        token = "memory-custom-token-" + secrets.token_urlsafe(16)
        self.issued_tokens[token] = {"uid": uid, "claims": claims}
        return token

    async def revoke_user_sessions(self, uid: str) -> None:
        self._check()
        self.revoked_uids.append(uid)

    def _prune(self) -> None:
        def walk(n: Any) -> Any:
            if isinstance(n, dict):
                for k in list(n):
                    n[k] = walk(n[k])
                    if n[k] == {} or n[k] is None:
                        del n[k]
            return n

        walk(self.data)


class FirebaseStore:
    """Firebase Admin SDK. The SDK is blocking, so calls run in a worker thread."""

    name = "firebase"

    def __init__(self, settings: Settings) -> None:
        import firebase_admin  # imported lazily: only needed when Firebase is enabled
        from firebase_admin import credentials

        if not settings.firebase_database_url or not settings.firebase_project_id:
            raise RealtimeError("FIREBASE_DATABASE_URL and FIREBASE_PROJECT_ID are required")
        options = {"databaseURL": settings.firebase_database_url, "projectId": settings.firebase_project_id}
        if settings.firebase_credentials_file:
            check_credentials_location(settings.firebase_credentials_file)
            cred: Any = credentials.Certificate(settings.firebase_credentials_file)
        else:
            import os

            if not (os.environ.get("FIREBASE_DATABASE_EMULATOR_HOST") and os.environ.get("FIREBASE_AUTH_EMULATOR_HOST")):
                raise RealtimeError(
                    "FIREBASE_CREDENTIALS_FILE is required (or set both emulator hosts for local testing)")
            cred = _EmulatorCredential()
        try:
            self._app = firebase_admin.get_app("ehm")
        except ValueError:
            self._app = firebase_admin.initialize_app(cred, options, name="ehm")
        logger.info("Firebase Realtime Database enabled (project=%s)", settings.firebase_project_id)

    def _ref(self, path: str):  # noqa: ANN202
        from firebase_admin import db

        return db.reference("/" + path.strip("/"), app=self._app)

    async def _run(self, fn, *args):  # noqa: ANN001, ANN202
        try:
            return await asyncio.to_thread(fn, *args)
        except Exception as exc:  # network, permission, SDK errors
            raise RealtimeError(f"{type(exc).__name__}: {exc}") from exc

    async def get(self, path: str) -> Any:
        return await self._run(lambda: self._ref(path).get())

    async def set(self, path: str, value: Any) -> None:
        await self._run(lambda: self._ref(path).set(value))

    async def update(self, path: str, values: dict[str, Any]) -> None:
        await self._run(lambda: self._ref(path).update(values))

    async def delete(self, path: str) -> None:
        await self._run(lambda: self._ref(path).delete())

    async def create_custom_token(self, uid: str, claims: dict[str, Any]) -> str:
        from firebase_admin import auth

        token = await self._run(lambda: auth.create_custom_token(uid, claims, app=self._app))
        return token.decode() if isinstance(token, bytes) else token

    async def revoke_user_sessions(self, uid: str) -> None:
        from firebase_admin import auth

        def _revoke() -> None:
            try:
                auth.revoke_refresh_tokens(uid, app=self._app)
            except auth.UserNotFoundError:
                pass  # the device never signed in

        await self._run(_revoke)


def _EmulatorCredential():  # noqa: N802, ANN202
    """Placeholder credential for the Firebase Emulator Suite (the SDK talks to the
    emulators without real credentials when the *_EMULATOR_HOST variables are set)."""
    from firebase_admin import credentials
    from google.auth.credentials import AnonymousCredentials

    class _Anonymous(credentials.Base):
        def get_credential(self):  # noqa: ANN202
            return AnonymousCredentials()

    return _Anonymous()


_store: RealtimeStore | None = None
_initialised = False


def get_store(settings: Settings | None = None) -> RealtimeStore | None:
    """The configured store, or None when Firebase is disabled."""
    global _store, _initialised
    if not _initialised:
        settings = settings or get_settings()
        _store = FirebaseStore(settings) if settings.firebase_enabled else None
        _initialised = True
    return _store


def set_store(store: RealtimeStore | None) -> None:
    """Tests: inject a store (or None to disable)."""
    global _store, _initialised
    _store, _initialised = store, True
