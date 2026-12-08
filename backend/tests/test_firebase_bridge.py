"""Phase 4: Firebase Realtime Database bridge (MongoDB <-> device transport).

Runs against `MemoryStore`, an in-process store with Realtime Database semantics.
Security rules are tested separately against the Firebase emulator
(tests/test_firebase_emulator.py) because they are enforced by Firebase itself.
"""

from datetime import timedelta

import pytest

from app.core.time import utcnow
from app.models.alert import Alert
from app.models.device import Device, DeviceEvent
from app.models.dose import AdherenceEvent, DoseRecord, DoseStatus
from app.services import firebase_bridge
from app.services.realtime import MemoryStore, set_store
from tests.phase3_helpers import add_med, add_schedule, care  # noqa: F401
from tests.test_devices import DEV, event, keyed_dose, paired, register_device  # noqa: F401


@pytest.fixture
def store():
    s = MemoryStore()
    set_store(s)
    yield s
    set_store(None)


@pytest.fixture
async def fb(care, add_med, add_schedule, store, paired):
    med = await add_med(care.ct, care.pid)
    care.sch = await add_schedule(care.ct, care.pid, med["id"], times=["08:00", "20:00"])
    care.dev = await paired(care.ct, care.pid)
    care.store = store
    care.path = f"devices/{care.dev.id}"
    return care


def now_ms():
    return int(utcnow().timestamp() * 1000)


async def device_writes_event(store, path, ev):
    await store.set(f"{path}/events/{ev['event_id']}", ev)


# ---------------------------------------------------------------- publishing


async def test_pairing_opens_firebase_and_publishes_minimal_config(fb):
    s = fb.store
    reg = await s.get(f"registry/{fb.dev.id}")
    assert reg["active"] is True and reg["config_version"] >= 1
    cfg = await s.get(f"{fb.path}/config")
    assert cfg["device_id"] == fb.dev.id and cfg["timezone"] == "Asia/Kolkata"
    [sch] = cfg["schedules"]
    assert sch["schedule_id"] == fb.sch["id"] and sch["medication_id"] and sch["dose_text"] == "1 tablet"
    text = str(cfg)
    for private in ("1952", "Gandhi Road", "98400", "Krishnan", fb.pid):
        assert private not in text  # no DOB, address, phone, surname or patient id
    doses = await s.get(f"{fb.path}/doses")
    assert doses and all(d["dose_id"] == k and d["schedule_id"] == fb.sch["id"] for k, d in doses.items())
    cmds = await s.get(f"{fb.path}/commands")
    assert [c["type"] for c in cmds.values()] == ["config_updated"]


async def test_firebase_token_scoped_to_device(client, fb):
    r = await client.post(f"{DEV}/firebase-token", headers=fb.dev.headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["uid"] == f"device_{fb.dev.id}" and body["device_path"] == fb.path and body["expires_in"] == 3600
    issued = fb.store.issued_tokens[body["custom_token"]]
    assert issued == {"uid": f"device_{fb.dev.id}", "claims": {"device_id": fb.dev.id, "role": "device"}}
    assert "private_key" not in r.text and "service_account" not in r.text
    # A user token cannot get one
    assert (await client.post(f"{DEV}/firebase-token", headers=fb.ct.headers)).status_code == 401


async def test_firebase_token_when_not_configured(client, care, paired):
    set_store(None)
    d = await paired(care.ct, care.pid)
    r = await client.post(f"{DEV}/firebase-token", headers=d.headers)
    assert r.status_code == 503 and r.json()["error"]["code"] == "realtime_not_enabled"


async def test_config_change_is_published_with_command(client, fb):
    s = fb.store
    v1 = (await s.get(f"{fb.path}/config"))["config_version"]
    await client.patch(f"/api/patients/{fb.pid}/schedules/{fb.sch['id']}", json={"times": ["09:15"]},
                       headers=fb.ct.headers)
    await firebase_bridge.sync_all(s)
    cfg = await s.get(f"{fb.path}/config")
    assert cfg["config_version"] > v1 and cfg["schedules"][0]["times"] == ["09:15"]
    types = [c.get("config_version") for c in (await s.get(f"{fb.path}/commands")).values()]
    assert cfg["config_version"] in types
    # Nothing new to publish -> no extra command
    n = len(await s.get(f"{fb.path}/commands"))
    await firebase_bridge.sync_all(s)
    assert len(await s.get(f"{fb.path}/commands")) == n


# ---------------------------------------------------------------- events


async def test_events_via_firebase_are_processed_and_acked(fb):
    s = fb.store
    dose = await keyed_dose(fb.sch["id"])
    await device_writes_event(s, fb.path, event(dose, "triggered", "fbev-0001", 0))
    await device_writes_event(s, fb.path, event(dose, "acknowledged", "fbev-0002", 1))
    await firebase_bridge.sync_all(s)

    acks = await s.get(f"{fb.path}/event_acks")
    assert {k: v["result"] for k, v in acks.items()} == {"fbev-0001": "accepted", "fbev-0002": "accepted"}
    assert await s.get(f"{fb.path}/events") is None  # processed events removed
    stored = await DoseRecord.get(dose.id)
    assert stored.status == DoseStatus.ACKNOWLEDGED  # never taken
    recs = await DeviceEvent.find_all().to_list()
    assert {r.transport for r in recs} == {"firebase"}
    ev = await AdherenceEvent.find_one(AdherenceEvent.event_id == f"device-{fb.dev.id}-fbev-0002")
    assert ev.occurred_at == dose.scheduled_at + timedelta(minutes=1) and str(ev.device_id) == fb.dev.id


async def test_snooze_via_firebase_is_not_taken(fb):
    s = fb.store
    dose = await keyed_dose(fb.sch["id"])
    await device_writes_event(s, fb.path, event(dose, "snoozed", "fbsn-0001", 1))
    await firebase_bridge.sync_all(s)
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.SNOOZED


async def test_event_by_dose_id(fb):
    s = fb.store
    dose = await keyed_dose(fb.sch["id"])
    ev = event(dose, "acknowledged", "fbid-0001")
    del ev["dose_key"]
    ev["dose_id"] = str(dose.id)
    await device_writes_event(s, fb.path, ev)
    await firebase_bridge.sync_all(s)
    assert (await s.get(f"{fb.path}/event_acks/fbid-0001"))["result"] == "accepted"
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.ACKNOWLEDGED


async def test_duplicate_across_transports_and_retries(client, fb):
    """The same event sent over HTTPS and Firebase, or re-written after a lost ack, counts once."""
    s = fb.store
    dose = await keyed_dose(fb.sch["id"])
    ev = event(dose, "acknowledged", "both-0001")
    r = await client.post(f"{DEV}/events", headers=fb.dev.headers, json={"events": [ev]})
    assert r.json()["accepted"] == ["both-0001"]
    await device_writes_event(s, fb.path, ev)
    await firebase_bridge.sync_all(s)
    assert (await s.get(f"{fb.path}/event_acks/both-0001"))["result"] == "duplicate"
    await device_writes_event(s, fb.path, ev)  # device did not see the ack and writes again
    await firebase_bridge.sync_all(s)
    assert await DeviceEvent.find_all().count() == 1
    assert await AdherenceEvent.find(AdherenceEvent.dose_id == dose.id).count() == 1


async def test_rejected_and_malformed_events_are_acked_with_reason(fb):
    s = fb.store
    dose = await keyed_dose(fb.sch["id"])
    await device_writes_event(s, fb.path, event(dose, "taken", "bad-0001"))
    await s.set(f"{fb.path}/events/bad-0002", {"event_id": "bad-0002", "type": "acknowledged"})  # no timestamp
    await s.set(f"{fb.path}/events/bad-0003", {**event(dose, "acknowledged", "other-id")})  # key mismatch
    await firebase_bridge.sync_all(s)
    acks = await s.get(f"{fb.path}/event_acks")
    assert acks["bad-0001"] == {"result": "rejected", "reason": "device_cannot_report_taken_or_skipped",
                                "received_at": acks["bad-0001"]["received_at"]}
    assert acks["bad-0002"]["reason"] == "malformed_event" and acks["bad-0003"]["reason"] == "malformed_event"
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.SCHEDULED


async def test_stale_firebase_event_does_not_overwrite(client, fb):
    s = fb.store
    dose = await keyed_dose(fb.sch["id"])
    await client.post(f"/api/patients/{fb.pid}/doses/{dose.id}/events", json={"type": "skipped"}, headers=fb.ct.headers)
    await device_writes_event(s, fb.path, event(dose, "acknowledged", "stale-0001", 1))
    await firebase_bridge.sync_all(s)
    assert (await s.get(f"{fb.path}/event_acks/stale-0001"))["result"] == "accepted"  # kept in history
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.SKIPPED
    # and the device sees the dose as answered
    doses = await s.get(f"{fb.path}/doses")
    assert doses[str(dose.id)]["answered"] is True and doses[str(dose.id)]["status"] == "skipped"


async def test_outage_loses_nothing(fb):
    s = fb.store
    dose = await keyed_dose(fb.sch["id"])
    await device_writes_event(s, fb.path, event(dose, "acknowledged", "out-0001"))
    s.fail = True
    await firebase_bridge.sync_all(s)  # logs a warning, does not crash
    s.fail = False
    assert await s.get(f"{fb.path}/events/out-0001") is not None
    await firebase_bridge.sync_all(s)
    assert (await s.get(f"{fb.path}/event_acks/out-0001"))["result"] == "accepted"


# ---------------------------------------------------------------- status / heartbeat


async def test_status_updates_last_seen_and_missed_rule(client, fb):
    s = fb.store
    dose = await keyed_dose(fb.sch["id"], minutes_from_now=-90)
    await firebase_bridge.sync_all(s)
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.SCHEDULED  # device not heard from: unknown

    await s.set(f"{fb.path}/status", {"last_seen": now_ms(), "queue_len": 2, "battery_pct": 64,
                                       "wifi_rssi": -58, "time_valid": True, "config_version": 1})
    await firebase_bridge.sync_all(s)
    dev = (await client.get("/api/devices", headers=fb.ct.headers)).json()[0]
    assert dev["online"] is True and dev["last_heartbeat"]["battery_pct"] == 64 and dev["last_heartbeat"]["queue_len"] == 2
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.SCHEDULED  # queue not empty yet

    await s.set(f"{fb.path}/status", {"last_seen": now_ms() + 5, "queue_len": 0})
    await firebase_bridge.sync_all(s)
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.MISSED
    assert await Alert.find(Alert.dose_id == dose.id).count() == 1


async def test_old_or_invalid_status_ignored(fb):
    s = fb.store
    t = now_ms()
    await s.set(f"{fb.path}/status", {"last_seen": t, "queue_len": 1, "battery_pct": 50})
    await firebase_bridge.sync_all(s)
    await s.set(f"{fb.path}/status", {"last_seen": t - 60000, "queue_len": 0, "battery_pct": 10})  # older
    await firebase_bridge.sync_all(s)
    dev = await Device.get(fb.dev.id)
    assert dev.last_heartbeat.battery_pct == 50
    await s.set(f"{fb.path}/status", {"last_seen": t + 10, "queue_len": 0, "battery_pct": 900})  # invalid
    await firebase_bridge.sync_all(s)
    assert (await Device.get(fb.dev.id)).last_heartbeat.battery_pct == 50


# ---------------------------------------------------------------- commands


async def test_caretaker_command_and_ack(client, fb):
    s = fb.store
    r = await client.post(f"/api/patients/{fb.pid}/devices/{fb.dev.id}/commands", json={"type": "identify"},
                          headers=fb.ct.headers)
    assert r.status_code == 202
    cid = r.json()["command_id"]
    assert (await s.get(f"{fb.path}/commands/{cid}"))["type"] == "identify"
    for who in (fb.guardian, fb.me):
        r = await client.post(f"/api/patients/{fb.pid}/devices/{fb.dev.id}/commands", json={"type": "identify"},
                              headers=who.headers)
        assert r.status_code == 403
    r = await client.post(f"/api/patients/{fb.pid}/devices/{fb.dev.id}/commands", json={"type": "self_destruct"},
                          headers=fb.ct.headers)
    assert r.status_code == 422
    await s.set(f"{fb.path}/command_acks/{cid}", {"done_at": now_ms()})
    await firebase_bridge.sync_all(s)
    assert await s.get(f"{fb.path}/commands/{cid}") is None and await s.get(f"{fb.path}/command_acks") is None


async def test_command_needs_firebase(client, care, paired):
    set_store(None)
    d = await paired(care.ct, care.pid)
    r = await client.post(f"/api/patients/{care.pid}/devices/{d.id}/commands", json={"type": "sync_now"},
                          headers=care.ct.headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "realtime_not_enabled"


# ---------------------------------------------------------------- revocation


async def test_revocation_closes_firebase_access(client, fb):
    s = fb.store
    r = await client.post(f"/api/patients/{fb.pid}/devices/{fb.dev.id}/revoke", json={}, headers=fb.ct.headers)
    assert r.status_code == 200
    assert (await s.get(f"registry/{fb.dev.id}"))["active"] is False
    assert await s.get(fb.path) is None
    assert s.revoked_uids == [f"device_{fb.dev.id}"]
    assert (await client.post(f"{DEV}/firebase-token", headers=fb.dev.headers)).status_code == 401


async def test_revocation_during_outage_is_completed_later(client, fb):
    s = fb.store
    s.fail = True
    r = await client.post(f"/api/patients/{fb.pid}/devices/{fb.dev.id}/revoke", json={}, headers=fb.ct.headers)
    assert r.status_code == 200  # MongoDB revocation (API token) is immediate regardless
    assert (await Device.get(fb.dev.id)).firebase_cleanup_pending is True
    s.fail = False
    await firebase_bridge.sync_all(s)
    assert (await s.get(f"registry/{fb.dev.id}"))["active"] is False and await s.get(fb.path) is None
    assert (await Device.get(fb.dev.id)).firebase_cleanup_pending is False


async def test_old_acks_pruned(fb):
    s = fb.store
    await s.set(f"{fb.path}/event_acks/old-0001", {"result": "accepted", "received_at": now_ms() - 2 * 86400000})
    await s.set(f"{fb.path}/event_acks/new-0001", {"result": "accepted", "received_at": now_ms()})
    await firebase_bridge.sync_all(s)
    assert list((await s.get(f"{fb.path}/event_acks")).keys()) == ["new-0001"]
