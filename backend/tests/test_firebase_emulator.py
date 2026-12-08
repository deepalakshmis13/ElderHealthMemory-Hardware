"""Phase 4: Firebase security rules + real Admin SDK, against the Firebase Emulator Suite.

Skipped unless the emulators are running (project `demo-ehm`, no real project):

    cd firebase
    npx firebase-tools emulators:start --only database,auth --project demo-ehm

then, in another terminal, from backend/:

    .venv\\Scripts\\python -m pytest tests/test_firebase_emulator.py -v
"""

import json
import os
import socket
import urllib.error
import urllib.request

import pytest

DB_HOST, AUTH_HOST = "127.0.0.1:9000", "127.0.0.1:9099"
PROJECT = "demo-ehm"
NS = f"{PROJECT}-default-rtdb"


def _up(hostport: str) -> bool:
    host, port = hostport.split(":")
    try:
        with socket.create_connection((host, int(port)), timeout=0.5):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(not (_up(DB_HOST) and _up(AUTH_HOST)),
                                reason="Firebase emulators not running (see module docstring)")


def http(method, url, body=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def sign_in(custom_token: str) -> str:
    s, b = http("POST", f"http://{AUTH_HOST}/identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken?key=fake-api-key",
                {"token": custom_token, "returnSecureToken": True})
    assert s == 200, b
    return b["idToken"]


def rtdb(method, path, id_token=None, body=None):
    auth = f"&auth={id_token}" if id_token else ""
    return http(method, f"http://{DB_HOST}/{path}.json?ns={NS}{auth}", body)


def load_rules():
    rules = open(os.path.join(os.path.dirname(__file__), "..", "..", "firebase", "database.rules.json"),
                 encoding="utf-8").read()
    req = urllib.request.Request(f"http://{DB_HOST}/.settings/rules.json?ns={NS}", method="PUT", data=rules.encode())
    req.add_header("Authorization", "Bearer owner")
    urllib.request.urlopen(req, timeout=10).read()


@pytest.fixture
def emulator_store(settings):
    os.environ["FIREBASE_DATABASE_EMULATOR_HOST"] = DB_HOST
    os.environ["FIREBASE_AUTH_EMULATOR_HOST"] = AUTH_HOST
    from app.services.realtime import FirebaseStore, set_store

    cfg = settings.model_copy(update={"firebase_enabled": True, "firebase_project_id": PROJECT,
                                      "firebase_database_url": f"https://{NS}.firebaseio.com",
                                      "firebase_credentials_file": None, "firebase_web_api_key": "fake-api-key"})
    load_rules()
    req = urllib.request.Request(f"http://{DB_HOST}/.json?ns={NS}", method="DELETE")
    req.add_header("Authorization", "Bearer owner")
    urllib.request.urlopen(req, timeout=10).read()
    store = FirebaseStore(cfg)
    set_store(store)
    yield store
    set_store(None)


async def test_rules_and_custom_token_flow(client, emulator_store, account, make_patient):
    from app.services import firebase_bridge
    from tests.phase3_helpers import med_payload

    ct = await account("caretaker")
    pids, devices = [], []
    for i in (1, 2):
        p = await make_patient(ct, full_name=f"Emu Patient{i}")
        pids.append(p["id"])
        r = await client.post(f"/api/patients/{p['id']}/medications", json=med_payload(), headers=ct.headers)
        await client.post(f"/api/patients/{p['id']}/schedules",
                          json={"medication_id": r.json()["id"], "times": ["08:00"], "days_of_week": list(range(7)),
                                "start_date": "2026-01-01"}, headers=ct.headers)
        uid = f"EMU-DEVICE-000{i}"
        reg = (await client.post("/api/device/v1/register", json={"device_uid": uid})).json()
        await client.post(f"/api/patients/{p['id']}/devices/pair", json={"pairing_code": reg["pairing_code"]},
                          headers=ct.headers)
        tok = (await client.post("/api/device/v1/claim", json={"device_uid": uid, "claim_secret": reg["claim_secret"]})).json()
        devices.append(tok)

    a, b = devices
    ha, hb = {"Authorization": f"Bearer {a['device_token']}"}, {"Authorization": f"Bearer {b['device_token']}"}
    fa = (await client.post("/api/device/v1/firebase-token", headers=ha)).json()
    id_a = sign_in(fa["custom_token"])
    pa, pb = f"devices/{a['device_id']}", f"devices/{b['device_id']}"

    # Own config readable; other device, registry and root are not
    s, cfg = rtdb("GET", f"{pa}/config", id_a)
    assert s == 200 and cfg["device_id"] == a["device_id"]
    assert rtdb("GET", f"{pb}/config", id_a)[0] in (401, 403)
    assert rtdb("GET", f"registry/{a['device_id']}", id_a)[0] in (401, 403)
    assert rtdb("GET", "", id_a)[0] in (401, 403)
    assert rtdb("GET", f"{pa}/config")[0] in (401, 403)  # unauthenticated

    # Device cannot write backend-owned paths
    for path in ("config", "doses/x", "commands/x", "event_acks/x"):
        assert rtdb("PUT", f"{pa}/{path}", id_a, {"hacked": True})[0] in (401, 403), path
    assert rtdb("PUT", f"registry/{a['device_id']}/active", id_a, True)[0] in (401, 403)

    # Events: valid create allowed; overwrite, taken, wrong id and foreign device denied
    dose_key = f"{cfg['schedules'][0]['schedule_id']}|2026-12-06|08:00"
    ev = {"event_id": "emu-0001", "dose_key": dose_key, "type": "acknowledged",
          "occurred_at": "2026-12-06T02:31:00+00:00", "config_version": 1, "time_source": "rtc"}
    assert rtdb("PUT", f"{pa}/events/emu-0001", id_a, ev)[0] == 200
    assert rtdb("PUT", f"{pa}/events/emu-0001", id_a, {**ev, "type": "snoozed"})[0] in (401, 403)
    assert rtdb("PUT", f"{pa}/events/emu-0002", id_a, {**ev, "event_id": "emu-0002", "type": "taken"})[0] in (401, 403)
    assert rtdb("PUT", f"{pa}/events/emu-0003", id_a, {**ev, "event_id": "other"})[0] in (401, 403)
    assert rtdb("PUT", f"{pb}/events/emu-0004", id_a, {**ev, "event_id": "emu-0004"})[0] in (401, 403)

    # Status: server timestamp required, field ranges validated
    assert rtdb("PUT", f"{pa}/status", id_a, {"last_seen": {".sv": "timestamp"}, "queue_len": 1, "battery_pct": 80})[0] == 200
    assert rtdb("PUT", f"{pa}/status", id_a, {"last_seen": 1, "queue_len": 0})[0] in (401, 403)
    assert rtdb("PUT", f"{pa}/status", id_a, {"last_seen": {".sv": "timestamp"}, "queue_len": 0, "battery_pct": 500})[0] in (401, 403)

    # Backend bridge processes the event through the real Admin SDK
    await firebase_bridge.sync_all(emulator_store)
    s, ack = rtdb("GET", f"{pa}/event_acks/emu-0001", id_a)
    assert s == 200 and ack["result"] in ("accepted", "rejected")  # rejected if the dose time is far away
    assert rtdb("GET", f"{pa}/events/emu-0001", id_a)[1] is None

    # Revocation: the still-valid ID token loses access immediately
    r = await client.post(f"/api/patients/{pids[0]}/devices/{a['device_id']}/revoke", json={}, headers=ct.headers)
    assert r.status_code == 200
    assert rtdb("GET", f"{pa}/config", id_a)[0] in (401, 403)
    assert rtdb("PUT", f"{pa}/events/emu-0009", id_a, {**ev, "event_id": "emu-0009"})[0] in (401, 403)
    assert (await client.post("/api/device/v1/firebase-token", headers=ha)).status_code == 401
    # Device B is unaffected
    id_b = sign_in((await client.post("/api/device/v1/firebase-token", headers=hb)).json()["custom_token"])
    assert rtdb("GET", f"{pb}/config", id_b)[0] == 200
