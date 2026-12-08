"""Network layer: the backend device API (HTTPS) and Firebase Realtime Database (REST).

Uses only the Python standard library. The device token and Firebase ID token are
sent in headers / query strings and are never printed or logged.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class Offline(Exception):
    """Wi-Fi is off (simulated) or the server cannot be reached."""


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message = status, code, message


class Wifi:
    """Simulated Wi-Fi switch shared by all network calls."""

    def __init__(self) -> None:
        self.connected = True

    def check(self) -> None:
        if not self.connected:
            raise Offline("Wi-Fi is off")


def _request(method: str, url: str, *, body: Any = None, headers: dict | None = None, timeout: float = 10):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None), dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            payload = None
        return e.code, payload, dict(e.headers)
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise Offline(f"server unreachable: {getattr(e, 'reason', e)}") from e


def _raise(status: int, payload: Any) -> None:
    err = (payload or {}).get("error", {}) if isinstance(payload, dict) else {}
    raise ApiError(status, err.get("code", "http_error"), err.get("message", f"HTTP {status}"))


class DeviceApi:
    """/api/device/v1 on the FastAPI backend."""

    def __init__(self, base_url: str, wifi: Wifi) -> None:
        self.base = base_url.rstrip("/") + "/api/device/v1"
        self.wifi = wifi
        self.token: str | None = None

    def _call(self, method: str, path: str, body: Any = None, headers: dict | None = None, auth: bool = True):
        self.wifi.check()
        h = dict(headers or {})
        if auth and self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return _request(method, self.base + path, body=body, headers=h)

    def register(self, device_uid: str, firmware: str) -> dict:
        s, p, _ = self._call("POST", "/register", {"device_uid": device_uid, "firmware_version": firmware}, auth=False)
        if s != 201:
            _raise(s, p)
        return p

    def claim(self, device_uid: str, claim_secret: str) -> tuple[int, dict]:
        s, p, _ = self._call("POST", "/claim", {"device_uid": device_uid, "claim_secret": claim_secret}, auth=False)
        if s not in (200, 202):
            _raise(s, p)
        return s, p

    def config(self, current_version: int | None) -> dict | None:
        """New config, or None when unchanged (HTTP 304)."""
        headers = {"If-None-Match": f'"{current_version}"'} if current_version is not None else {}
        s, p, _ = self._call("GET", "/config", headers=headers)
        if s == 304:
            return None
        if s != 200:
            _raise(s, p)
        return p

    def upcoming(self) -> list[dict]:
        s, p, _ = self._call("GET", "/doses/upcoming?hours=48")
        if s != 200:
            _raise(s, p)
        return p

    def send_events(self, events: list[dict]) -> dict:
        s, p, _ = self._call("POST", "/events", {"events": events})
        if s != 200:
            _raise(s, p)
        return p

    def heartbeat(self, body: dict) -> dict:
        s, p, _ = self._call("POST", "/heartbeat", body)
        if s != 200:
            _raise(s, p)
        return p

    def status(self) -> dict:
        s, p, _ = self._call("GET", "/status")
        if s != 200:
            _raise(s, p)
        return p

    def download_audio(self, path: str, timeout: float = 30) -> tuple[bytes, str | None]:
        """GET a voice clip (HTTPS + device token). `path` is the manifest's
        "/api/device/v1/audio/<id>". Returns (bytes, X-Content-SHA256 header)."""
        self.wifi.check()
        url = self.base.removesuffix("/api/device/v1") + path
        req = urllib.request.Request(url, method="GET")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(), r.headers.get("X-Content-SHA256")
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                payload = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                payload = None
            _raise(e.code, payload)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            raise Offline(f"server unreachable: {getattr(e, 'reason', e)}") from e
        raise AssertionError("unreachable")  # pragma: no cover

    def firebase_token(self) -> dict:
        s, p, _ = self._call("POST", "/firebase-token")
        if s != 200:
            _raise(s, p)
        return p


class FirebaseRtdb:
    """Firebase Auth (custom token -> ID token) + Realtime Database REST API.

    For the local emulator pass auth_emulator="127.0.0.1:9099" and a database_url like
    "http://127.0.0.1:9000?ns=demo-ehm-default-rtdb".
    """

    def __init__(self, api: DeviceApi, wifi: Wifi, auth_emulator: str | None = None,
                 database_url_override: str | None = None) -> None:
        self.api, self.wifi = api, wifi
        self.auth_emulator = auth_emulator
        self.database_url_override = database_url_override
        self.id_token: str | None = None
        self.expires_at = 0.0
        self.path = ""
        self.db_base = ""
        self.ns = ""

    def _sign_in(self) -> None:
        info = self.api.firebase_token()  # backend mints a custom token for this device only
        self.path = info["device_path"]
        url = self.database_url_override or info["database_url"]
        parsed = urllib.parse.urlsplit(url)
        self.ns = urllib.parse.parse_qs(parsed.query).get("ns", [""])[0]
        self.db_base = f"{parsed.scheme}://{parsed.netloc}"
        host = f"http://{self.auth_emulator}/identitytoolkit.googleapis.com" if self.auth_emulator \
            else "https://identitytoolkit.googleapis.com"
        key = info.get("web_api_key") or "fake-api-key"
        s, p, _ = _request("POST", f"{host}/v1/accounts:signInWithCustomToken?key={key}",
                           body={"token": info["custom_token"], "returnSecureToken": True})
        if s != 200:
            raise ApiError(s, "firebase_sign_in_failed", str((p or {}).get("error", {}).get("message", s)))
        self.id_token = p["idToken"]
        self.expires_at = time.time() + int(p.get("expiresIn", 3600)) - 120  # refresh 2 min early

    def _url(self, rel: str) -> str:
        if not self.id_token or time.time() >= self.expires_at:
            self._sign_in()
        q = {"auth": self.id_token}
        if self.ns:
            q["ns"] = self.ns
        return f"{self.db_base}/{self.path}/{rel}.json?{urllib.parse.urlencode(q)}"

    def _call(self, method: str, rel: str, body: Any = None):
        self.wifi.check()
        s, p, _ = _request(method, self._url(rel), body=body)
        if s in (401, 403):
            self.id_token = None  # maybe expired or revoked: next call signs in again
        return s, p

    def get(self, rel: str) -> Any:
        s, p = self._call("GET", rel)
        if s != 200:
            raise ApiError(s, "firebase_read_failed", str(p))
        return p

    def put(self, rel: str, value: Any) -> int:
        return self._call("PUT", rel, value)[0]
