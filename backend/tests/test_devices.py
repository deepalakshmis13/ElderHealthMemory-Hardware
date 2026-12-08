"""Phase 4: device pairing, authentication, config sync, heartbeat, events, revocation."""

from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from beanie import PydanticObjectId

from app.core.time import utcnow
from app.models.alert import Alert
from app.models.audit_log import AuditLog
from app.models.device import Device, DeviceEvent
from app.models.dose import AdherenceEvent, DoseRecord, DoseStatus
from app.models.schedule import Schedule
from app.services import dose_service
from tests.conftest import bearer
from tests.phase3_helpers import add_med, add_schedule, care  # noqa: F401

DEV = "/api/device/v1"


# ---------------------------------------------------------------- helpers


@pytest.fixture
def register_device(client):
    async def _reg(uid="ESP32-TEST-0001", expect=201):
        r = await client.post(f"{DEV}/register", json={"device_uid": uid, "firmware_version": "sim-1.0"})
        assert r.status_code == expect, r.text
        return r.json()

    return _reg


@pytest.fixture
def paired(client, register_device):
    """Register + pair (by caretaker) + claim. Returns namespace with .headers, .id, .uid, .token."""

    async def _paired(ct, pid, uid="ESP32-TEST-0001", label="Bedroom"):
        reg = await register_device(uid)
        r = await client.post(f"/api/patients/{pid}/devices/pair",
                              json={"pairing_code": reg["pairing_code"], "label": label}, headers=ct.headers)
        assert r.status_code == 201, r.text
        r = await client.post(f"{DEV}/claim", json={"device_uid": uid, "claim_secret": reg["claim_secret"]})
        assert r.status_code == 200, r.text

        class D:
            pass

        d = D()
        d.token, d.id, d.uid = r.json()["device_token"], r.json()["device_id"], uid
        d.headers = bearer(d.token)
        d.reg = reg
        return d

    return _paired


async def keyed_dose(sch_id: str, minutes_from_now: int = -5, grace: int = 60) -> DoseRecord:
    """A planned dose with a real dose_key at a time relative to now (patient tz Asia/Kolkata)."""
    s = await Schedule.get(PydanticObjectId(sch_id))
    at = (utcnow() + timedelta(minutes=minutes_from_now)).replace(second=0, microsecond=0)
    local = at.astimezone(ZoneInfo("Asia/Kolkata"))
    key = f"{s.id}|{local.date().isoformat()}|{local:%H:%M}"
    await DoseRecord.get_pymongo_collection().delete_many({"dose_key": key})
    dose = DoseRecord(
        dose_key=key, patient_id=s.patient_id, schedule_id=s.id, medication_id=s.medication_id,
        local_date=local.date(), local_time=f"{local:%H:%M}", timezone="Asia/Kolkata",
        scheduled_at=at, missed_after=at + timedelta(minutes=grace),
        medication_name="Metformin", medication_strength="500 mg", dose_text="1 tablet", instructions=None,
    )
    await dose.insert()
    return dose


def event(dose: DoseRecord, etype: str, eid: str, minutes_after: int = 1, **extra):
    occurred = dose.scheduled_at + timedelta(minutes=minutes_after)
    return {"event_id": eid, "dose_key": dose.dose_key, "type": etype,
            "occurred_at": occurred.isoformat(), "config_version": 2, "time_source": "rtc", **extra}


@pytest.fixture
async def setup(care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"], times=["08:00", "20:00"])
    care.med, care.sch = med, sch
    return care


# ---------------------------------------------------------------- pairing


async def test_full_pairing_flow(client, setup, register_device):
    reg = await register_device()
    assert len(reg["pairing_code"]) == 6 and reg["pairing_code"].isdigit()
    assert len(reg["claim_secret"]) >= 40

    # Not paired yet: device keeps waiting
    r = await client.post(f"{DEV}/claim", json={"device_uid": "ESP32-TEST-0001", "claim_secret": reg["claim_secret"]})
    assert r.status_code == 202 and r.json()["status"] == "waiting" and r.json()["device_token"] is None

    r = await client.post(f"/api/patients/{setup.pid}/devices/pair",
                          json={"pairing_code": reg["pairing_code"], "label": "Bedroom"}, headers=setup.ct.headers)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["status"] == "paired" and out["patient_name"] == "Radha Krishnan" and out["connection"] == "never_connected"
    assert not any(k in out for k in ("token", "token_hash", "claim_secret", "pairing_code"))

    r = await client.post(f"{DEV}/claim", json={"device_uid": "ESP32-TEST-0001", "claim_secret": reg["claim_secret"]})
    assert r.status_code == 200
    token = r.json()["device_token"]
    assert token.startswith("ehmd_") and r.json()["patient_first_name"] == "Radha"

    # Only hashes are stored
    raw = await Device.get_pymongo_collection().find_one({"device_uid": "ESP32-TEST-0001"})
    assert token not in str(raw) and reg["claim_secret"] not in str(raw) and reg["pairing_code"] not in str(raw)

    # First authenticated call closes the claim window
    assert (await client.get(f"{DEV}/status", headers=bearer(token))).status_code == 200
    r = await client.post(f"{DEV}/claim", json={"device_uid": "ESP32-TEST-0001", "claim_secret": reg["claim_secret"]})
    assert r.status_code == 401
    assert await AuditLog.find_one(AuditLog.action == "device.paired") is not None


async def test_lost_claim_response_can_be_retried(client, setup, register_device):
    reg = await register_device()
    await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": reg["pairing_code"]},
                      headers=setup.ct.headers)
    body = {"device_uid": "ESP32-TEST-0001", "claim_secret": reg["claim_secret"]}
    first = (await client.post(f"{DEV}/claim", json=body)).json()["device_token"]
    second = (await client.post(f"{DEV}/claim", json=body)).json()["device_token"]
    assert first != second
    assert (await client.get(f"{DEV}/status", headers=bearer(first))).status_code == 401  # replaced
    assert (await client.get(f"{DEV}/status", headers=bearer(second))).status_code == 200


async def test_claim_needs_the_secret(client, setup, register_device):
    reg = await register_device()
    await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": reg["pairing_code"]},
                      headers=setup.ct.headers)
    r = await client.post(f"{DEV}/claim", json={"device_uid": "ESP32-TEST-0001", "claim_secret": "x" * 43})
    assert r.status_code == 401
    r = await client.post(f"{DEV}/claim", json={"device_uid": "NOPE-000001", "claim_secret": reg["claim_secret"]})
    assert r.status_code == 401


@pytest.mark.parametrize("code", ["000000", "12345", "abcdef", ""])
async def test_invalid_pairing_code(client, setup, register_device, code):
    await register_device()
    r = await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": code}, headers=setup.ct.headers)
    assert r.status_code in (400, 422), r.text
    assert await Device.find_one(Device.status == "paired") is None


async def test_expired_pairing_code(client, setup, register_device):
    reg = await register_device()
    await Device.get_pymongo_collection().update_one(
        {"device_uid": "ESP32-TEST-0001"}, {"$set": {"pairing_expires_at": utcnow() - timedelta(seconds=1)}})
    r = await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": reg["pairing_code"]},
                          headers=setup.ct.headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_pairing_code"
    r = await client.post(f"{DEV}/claim", json={"device_uid": "ESP32-TEST-0001", "claim_secret": reg["claim_secret"]})
    assert r.status_code == 410
    # Registering again gives a fresh code that works
    reg2 = await register_device()
    r = await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": reg2["pairing_code"]},
                          headers=setup.ct.headers)
    assert r.status_code == 201


async def test_pairing_code_is_single_use(client, setup, register_device, make_patient):
    reg = await register_device()
    r = await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": reg["pairing_code"]},
                          headers=setup.ct.headers)
    assert r.status_code == 201
    other = await make_patient(setup.ct, full_name="Second Patient")
    r = await client.post(f"/api/patients/{other['id']}/devices/pair", json={"pairing_code": reg["pairing_code"]},
                          headers=setup.ct.headers)
    assert r.status_code == 400
    assert (await Device.find_one(Device.device_uid == "ESP32-TEST-0001")).patient_id == PydanticObjectId(setup.pid)


async def test_wrong_codes_are_throttled(client, setup, register_device, app):
    reg = await register_device()
    wrong = "111111" if reg["pairing_code"] != "111111" else "222222"
    for _ in range(5):
        r = await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": wrong},
                              headers=setup.ct.headers)
        assert r.status_code == 400
    r = await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": reg["pairing_code"]},
                          headers=setup.ct.headers)
    assert r.status_code == 429 and "Retry-After" in r.headers  # even the right code waits


async def test_only_managing_caretaker_can_pair(client, setup, register_device, account):
    reg = await register_device()
    stranger = await account("caretaker")
    for who in (setup.guardian, setup.me, stranger):
        r = await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": reg["pairing_code"]},
                              headers=who.headers)
        assert r.status_code == 403, r.text
    for who in (setup.guardian, setup.me, stranger):
        assert (await client.get(f"/api/patients/{setup.pid}/devices", headers=who.headers)).status_code == 403
        assert (await client.get("/api/devices", headers=who.headers)).json() == []


async def test_one_paired_device_per_patient(client, setup, paired, register_device):
    await paired(setup.ct, setup.pid)
    reg = await register_device("ESP32-TEST-0002")
    r = await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": reg["pairing_code"]},
                          headers=setup.ct.headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "patient_has_device"


async def test_paired_device_cannot_reregister(setup, paired, register_device):
    await paired(setup.ct, setup.pid)
    body = await register_device(expect=409)
    assert body["error"]["code"] == "device_already_paired"


@pytest.mark.parametrize("uid", ["short", "has space 123", "x" * 70, "../../etc"])
async def test_register_validates_uid(register_device, uid):
    await register_device(uid, expect=422)


# ---------------------------------------------------------------- authentication


async def test_unauthorized_device_access(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    for path in ("/config", "/status", "/doses/upcoming"):
        assert (await client.get(f"{DEV}{path}")).status_code == 401
        assert (await client.get(f"{DEV}{path}", headers=bearer("ehmd_" + "x" * 50))).status_code == 401
        # A user's login token is not a device token
        assert (await client.get(f"{DEV}{path}", headers=setup.ct.headers)).status_code == 401
    assert (await client.post(f"{DEV}/heartbeat", json={})).status_code == 401
    # A device token is not a user token
    assert (await client.get("/api/patients", headers=d.headers)).status_code == 401
    assert (await client.get(f"/api/patients/{setup.pid}/medications", headers=d.headers)).status_code == 401


# ---------------------------------------------------------------- config


async def test_config_download_and_etag(client, setup, paired, add_med, add_schedule):
    d = await paired(setup.ct, setup.pid)
    r = await client.get(f"{DEV}/config", headers=d.headers)
    assert r.status_code == 200
    cfg = r.json()
    version = cfg["config_version"]
    assert r.headers["etag"] == f'"{version}"'
    assert cfg["timezone"] == "Asia/Kolkata" and cfg["patient_first_name"] == "Radha"
    assert cfg["reminder"] == {"snooze_minutes": 10, "max_snoozes": 2, "repeat_every_min": 5, "max_repeats": 3}
    [s] = cfg["schedules"]
    assert s["schedule_id"] == setup.sch["id"] and s["times"] == ["08:00", "20:00"]
    assert s["medication_name"] == "Metformin" and s["dose_text"] == "1 tablet"
    # Minimal personal data on the device
    assert not any(k in str(cfg) for k in ("date_of_birth", "Gandhi Road", "98400", "emergency"))

    r = await client.get(f"{DEV}/config", headers={**d.headers, "If-None-Match": f'"{version}"'})
    assert r.status_code == 304 and r.content == b""

    # A schedule change is a new config
    await client.patch(f"/api/patients/{setup.pid}/schedules/{setup.sch['id']}", json={"times": ["09:00"]},
                       headers=setup.ct.headers)
    r = await client.get(f"{DEV}/config", headers={**d.headers, "If-None-Match": f'"{version}"'})
    assert r.status_code == 200 and r.json()["config_version"] > version
    assert r.json()["schedules"][0]["times"] == ["09:00"]

    # Paused schedules and discontinued medicines are not sent
    await client.patch(f"/api/patients/{setup.pid}/schedules/{setup.sch['id']}", json={"status": "paused"},
                       headers=setup.ct.headers)
    assert (await client.get(f"{DEV}/config", headers=d.headers)).json()["schedules"] == []


async def test_config_only_for_own_patient(client, setup, paired, account, make_patient, add_med, add_schedule):
    other_ct = await account("caretaker")
    other = await make_patient(other_ct, full_name="Other Person")
    om = await add_med(other_ct, other["id"], name="Secret-Med")
    await add_schedule(other_ct, other["id"], om["id"])
    d = await paired(setup.ct, setup.pid)
    cfg = (await client.get(f"{DEV}/config", headers=d.headers)).json()
    assert "Secret-Med" not in str(cfg) and "Other" not in str(cfg)
    ups = (await client.get(f"{DEV}/doses/upcoming", headers=d.headers)).json()
    assert ups and all(u["medication_name"] == "Metformin" for u in ups)


# ---------------------------------------------------------------- heartbeat & status


async def test_heartbeat_and_status(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    cfg = (await client.get(f"{DEV}/config", headers=d.headers)).json()
    r = await client.post(f"{DEV}/heartbeat", headers=d.headers, json={
        "battery_pct": 87, "wifi_rssi": -60, "storage_free_kb": 1200, "queue_len": 0, "time_valid": True,
        "config_version": cfg["config_version"], "firmware_version": "sim-1.1"})
    assert r.status_code == 200 and r.json()["config_changed"] is False

    devices = (await client.get("/api/devices", headers=setup.ct.headers)).json()
    [dev] = devices
    assert dev["online"] is True and dev["connection"] == "online" and dev["sync_status"] == "up_to_date"
    assert dev["last_heartbeat"]["battery_pct"] == 87 and dev["firmware_version"] == "sim-1.1"
    assert dev["label"] == "Bedroom" and dev["patient_name"] == "Radha Krishnan"

    # Caretaker changes the schedule -> pending on device until it downloads and reports it
    await client.patch(f"/api/patients/{setup.pid}/schedules/{setup.sch['id']}", json={"times": ["07:30"]},
                       headers=setup.ct.headers)
    dev = (await client.get(f"/api/patients/{setup.pid}/devices", headers=setup.ct.headers)).json()[0]
    assert dev["sync_status"] == "pending_on_device" and dev["config_in_sync"] is False
    st = (await client.get(f"{DEV}/status", headers=d.headers)).json()
    assert st["config_in_sync"] is False and st["latest_config_version"] > st["applied_config_version"]
    r = await client.post(f"{DEV}/heartbeat", headers=d.headers, json={"queue_len": 2, "config_version": cfg["config_version"]})
    assert r.json()["config_changed"] is True

    # Offline after the configured silence
    await Device.get_pymongo_collection().update_one(
        {"device_uid": d.uid}, {"$set": {"last_seen_at": utcnow() - timedelta(minutes=16)}})
    dev = (await client.get("/api/devices", headers=setup.ct.headers)).json()[0]
    assert dev["online"] is False and dev["connection"] == "offline"


@pytest.mark.parametrize("body", [{"battery_pct": 101}, {"wifi_rssi": 5}, {"queue_len": -1}, {"extra": 1}])
async def test_heartbeat_validation(client, setup, paired, body):
    d = await paired(setup.ct, setup.pid)
    assert (await client.post(f"{DEV}/heartbeat", headers=d.headers, json=body)).status_code == 422


# ---------------------------------------------------------------- events: safety


async def test_acknowledge_never_marks_taken(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"])
    r = await client.post(f"{DEV}/events", headers=d.headers, json={"events": [
        event(dose, "triggered", "evt-0001", 0), event(dose, "acknowledged", "evt-0002", 1)]})
    assert r.status_code == 200 and r.json()["accepted"] == ["evt-0001", "evt-0002"]
    stored = await DoseRecord.get(dose.id)
    assert stored.status == DoseStatus.ACKNOWLEDGED and stored.status != DoseStatus.TAKEN and stored.resolved_at is None
    evs = await AdherenceEvent.find(AdherenceEvent.dose_id == dose.id).sort("+occurred_at").to_list()
    assert [e.type.value for e in evs] == ["triggered", "acknowledged"]
    assert all(e.source.value == "device" and e.report_kind.value == "device" and str(e.device_id) == d.id for e in evs)
    assert evs[1].occurred_at == dose.scheduled_at + timedelta(minutes=1)  # original device time kept
    assert evs[1].config_version == 2 and evs[1].time_source == "rtc"

    # The app shows it as seen, not taken; caretaker/patient may still record taken
    doses = (await client.get(f"/api/patients/{setup.pid}/doses?from={dose.local_date}&to={dose.local_date}",
                              headers=setup.me.headers)).json()["doses"]
    mine = next(x for x in doses if x["id"] == str(dose.id))
    assert mine["status"] == "acknowledged" and mine["last_report"]["report_kind"] == "device"
    assert "taken" in mine["allowed_actions"]
    # And it is never marked missed afterwards
    await dose_service.mark_missed(dose.missed_after + timedelta(hours=3))
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.ACKNOWLEDGED


async def test_snooze_never_marks_taken(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"], minutes_from_now=-20)
    r = await client.post(f"{DEV}/events", headers=d.headers, json={"events": [
        event(dose, "triggered", "s-0001", 0), event(dose, "snoozed", "s-0002", 1), event(dose, "snoozed", "s-0003", 11)]})
    assert r.json()["accepted"] == ["s-0001", "s-0002", "s-0003"]
    stored = await DoseRecord.get(dose.id)
    assert stored.status == DoseStatus.SNOOZED and stored.snooze_count == 2


@pytest.mark.parametrize("etype", ["taken", "skipped", "TAKEN", "missed", "verified"])
async def test_device_cannot_report_taken(client, setup, paired, etype):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"])
    r = await client.post(f"{DEV}/events", headers=d.headers, json={"events": [event(dose, etype, "bad-0001")]})
    assert r.status_code == 200
    assert r.json()["accepted"] == [] and r.json()["rejected"][0]["event_id"] == "bad-0001"
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.SCHEDULED
    assert await DeviceEvent.find_all().count() == 0


async def test_duplicate_uploads_are_idempotent(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"])
    batch = {"events": [event(dose, "triggered", "dup-0001", 0), event(dose, "acknowledged", "dup-0002", 2),
                        event(dose, "acknowledged", "dup-0002", 2)]}  # also duplicated inside the batch
    r1 = (await client.post(f"{DEV}/events", headers=d.headers, json=batch)).json()
    assert r1["accepted"] == ["dup-0001", "dup-0002"] and r1["duplicates"] == ["dup-0002"]
    r2 = (await client.post(f"{DEV}/events", headers=d.headers, json=batch)).json()  # re-sent after a timeout
    assert r2["accepted"] == [] and sorted(r2["duplicates"]) == ["dup-0001", "dup-0002", "dup-0002"]
    assert await DeviceEvent.find_all().count() == 2
    assert await AdherenceEvent.find(AdherenceEvent.dose_id == dose.id).count() == 2


async def test_stale_device_data_never_overwrites(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"])
    # Patient taps "I took it" in the app first
    r = await client.post(f"/api/patients/{setup.pid}/doses/{dose.id}/events", json={"type": "taken"},
                          headers=setup.me.headers)
    assert r.status_code == 201
    # Then older device events arrive after a Wi-Fi outage
    r = await client.post(f"{DEV}/events", headers=d.headers, json={"events": [
        event(dose, "triggered", "late-0001", 0), event(dose, "snoozed", "late-0002", 1),
        event(dose, "acknowledged", "late-0003", 2)]})
    assert r.json()["accepted"] == ["late-0001", "late-0002", "late-0003"]  # stored for history...
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.TAKEN  # ...but status unchanged
    outcomes = {e.event_id: e.outcome.value for e in await DeviceEvent.find_all().to_list()}
    assert set(outcomes.values()) == {"recorded"}
    # The app still reports the human "taken" report as the latest status-setting event
    doses = (await client.get(f"/api/patients/{setup.pid}/doses?from={dose.local_date}&to={dose.local_date}",
                              headers=setup.ct.headers)).json()["doses"]
    mine = next(x for x in doses if x["id"] == str(dose.id))
    assert mine["status"] == "taken" and mine["last_report"]["report_kind"] == "self_reported"


async def test_weaker_event_after_stronger_is_recorded_only(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"])
    await client.post(f"{DEV}/events", headers=d.headers, json={"events": [event(dose, "acknowledged", "w-0001", 2)]})
    await client.post(f"{DEV}/events", headers=d.headers, json={"events": [
        event(dose, "triggered", "w-0002", 0), event(dose, "snoozed", "w-0003", 1)]})
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.ACKNOWLEDGED


@pytest.mark.parametrize("mutate, reason", [
    (lambda e: {**e, "dose_key": "nonsense"}, "invalid_dose_key"),
    (lambda e: {**e, "dose_key": e["dose_key"].replace(e["dose_key"][-5:], "25:00")}, "invalid_dose_key"),
    (lambda e: {**e, "occurred_at": (utcnow() + timedelta(hours=2)).isoformat()}, "occurred_in_future"),
    (lambda e: {**e, "occurred_at": "2026-12-06T08:00:00"}, "timestamp_needs_timezone"),
    (lambda e: {**e, "event_id": "x"}, "invalid_event_id"),
    (lambda e: {**e, "event_id": "has space"}, "invalid_event_id"),
    (lambda e: {**e, "time_source": "gps"}, "invalid_time_source"),
])
async def test_malformed_events_rejected(client, setup, paired, mutate, reason):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"])
    r = await client.post(f"{DEV}/events", headers=d.headers, json={"events": [mutate(event(dose, "acknowledged", "m-0001"))]})
    assert r.status_code == 200
    assert r.json()["rejected"][0]["reason"] == reason
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.SCHEDULED


async def test_event_before_dose_time_rejected(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"], minutes_from_now=30)
    r = await client.post(f"{DEV}/events", headers=d.headers, json={"events": [event(dose, "acknowledged", "e-0001", -90)]})
    assert r.json()["rejected"][0]["reason"] == "before_dose_time"


async def test_incorrect_patient_association(client, setup, paired, account, make_patient, add_med, add_schedule):
    """A device can never touch another patient's doses, even with a valid dose key."""
    other_ct = await account("caretaker")
    other = await make_patient(other_ct, full_name="Other Person")
    om = await add_med(other_ct, other["id"])
    osch = await add_schedule(other_ct, other["id"], om["id"])
    other_dose = await keyed_dose(osch["id"])
    d = await paired(setup.ct, setup.pid)
    r = await client.post(f"{DEV}/events", headers=d.headers, json={"events": [event(other_dose, "acknowledged", "x-0001")]})
    assert r.json()["rejected"] == [{"event_id": "x-0001", "reason": "dose_not_for_this_patient"}]
    fake = {**event(other_dose, "acknowledged", "x-0002"), "dose_key": f"{'0' * 24}|2026-12-06|08:00"}
    r = await client.post(f"{DEV}/events", headers=d.headers, json={"events": [fake]})
    assert r.json()["rejected"][0]["reason"] == "dose_not_for_this_patient"  # same answer: no probing
    assert (await DoseRecord.get(other_dose.id)).status == DoseStatus.SCHEDULED


async def test_unmatched_dose_key_is_kept_but_not_applied(client, setup, paired):
    """Device rang an old time (config changed before it synced): history only, no new dose."""
    d = await paired(setup.ct, setup.pid)
    local = utcnow().astimezone(ZoneInfo("Asia/Kolkata"))
    key = f"{setup.sch['id']}|{local.date()}|03:17"
    before = await DoseRecord.find_all().count()
    ev = {"event_id": "u-0001", "dose_key": key, "type": "acknowledged",
          "occurred_at": utcnow().isoformat(), "config_version": 1}
    r = await client.post(f"{DEV}/events", headers=d.headers, json={"events": [ev]})
    assert r.json()["accepted"] == ["u-0001"]
    rec = await DeviceEvent.find_one(DeviceEvent.event_id == "u-0001")
    assert rec.outcome.value == "unmatched" and rec.config_version == 1
    assert await DoseRecord.find_all().count() == before


async def test_batch_limit(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"])
    batch = [event(dose, "triggered", f"b-{i:04d}") for i in range(51)]
    assert (await client.post(f"{DEV}/events", headers=d.headers, json={"events": batch})).status_code == 422
    assert (await client.post(f"{DEV}/events", headers=d.headers, json={"events": []})).status_code == 422


# ---------------------------------------------------------------- offline: missed rule


async def test_offline_device_shows_unknown_not_missed(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"], minutes_from_now=-90)  # grace ended 30 min ago
    q = f"/api/patients/{setup.pid}/doses?from={dose.local_date}&to={dose.local_date}"

    # Device has never confirmed an empty queue: no false missed alarm
    mine = next(x for x in (await client.get(q, headers=setup.ct.headers)).json()["doses"] if x["id"] == str(dose.id))
    assert mine["status"] == "scheduled" and mine["awaiting_device"] is True
    assert await Alert.find_all().count() == 0

    # Device reconnects, still has queued events: still waiting
    await client.post(f"{DEV}/heartbeat", headers=d.headers, json={"queue_len": 4})
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.SCHEDULED

    # Queue delivered (no press for this dose) -> now it is truly missed, with an alert
    await client.post(f"{DEV}/heartbeat", headers=d.headers, json={"queue_len": 0})
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.MISSED
    assert await Alert.find(Alert.dose_id == dose.id).count() == 1
    mine = next(x for x in (await client.get(q, headers=setup.ct.headers)).json()["doses"] if x["id"] == str(dose.id))
    assert mine["awaiting_device"] is False


async def test_buffered_ack_after_reconnect_prevents_missed(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"], minutes_from_now=-90)
    # Device was offline; uploads its buffered events first, then reports an empty queue
    r = await client.post(f"{DEV}/events", headers=d.headers, json={"events": [
        event(dose, "triggered", "off-0001", 0), event(dose, "acknowledged", "off-0002", 3)]})
    assert r.json()["accepted"] == ["off-0001", "off-0002"]
    await client.post(f"{DEV}/heartbeat", headers=d.headers, json={"queue_len": 0})
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.ACKNOWLEDGED
    assert await Alert.find_all().count() == 0


async def test_late_timely_ack_corrects_false_missed(client, setup, paired):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"], minutes_from_now=-90)
    await client.post(f"{DEV}/heartbeat", headers=d.headers, json={"queue_len": 0})
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.MISSED
    # An acknowledgement made 5 minutes after the dose time arrives late (e.g. second queue file)
    await client.post(f"{DEV}/events", headers=d.headers, json={"events": [event(dose, "acknowledged", "lt-0001", 5)]})
    stored = await DoseRecord.get(dose.id)
    assert stored.status == DoseStatus.ACKNOWLEDGED  # corrected, and still not taken
    # An acknowledgement made after the grace window does not change a missed dose
    dose2 = await keyed_dose(setup.sch["id"], minutes_from_now=-120)
    await client.post(f"{DEV}/heartbeat", headers=d.headers, json={"queue_len": 0})
    await client.post(f"{DEV}/events", headers=d.headers, json={"events": [event(dose2, "acknowledged", "lt-0002", 75)]})
    assert (await DoseRecord.get(dose2.id)).status == DoseStatus.MISSED
    alerts = (await client.get("/api/alerts", headers=setup.ct.headers)).json()
    assert any("acknowledged on the device" in a["message"] for a in alerts)


async def test_patient_without_device_unchanged(client, setup):
    dose = await keyed_dose(setup.sch["id"], minutes_from_now=-90)
    await dose_service.mark_missed()
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.MISSED


# ---------------------------------------------------------------- revocation & reassignment


async def test_revocation_and_reassignment(client, setup, paired, register_device, make_patient):
    d = await paired(setup.ct, setup.pid)
    dose = await keyed_dose(setup.sch["id"])
    await client.post(f"{DEV}/events", headers=d.headers, json={"events": [event(dose, "acknowledged", "r-0001")]})

    # Guardian / patient / other patient's caretaker cannot revoke
    for who in (setup.guardian, setup.me):
        r = await client.post(f"/api/patients/{setup.pid}/devices/{d.id}/revoke", json={}, headers=who.headers)
        assert r.status_code == 403
    other = await make_patient(setup.ct, full_name="Second Patient")
    r = await client.post(f"/api/patients/{other['id']}/devices/{d.id}/revoke", json={}, headers=setup.ct.headers)
    assert r.status_code == 404

    r = await client.post(f"/api/patients/{setup.pid}/devices/{d.id}/revoke", json={"reason": "Lost"},
                          headers=setup.ct.headers)
    assert r.status_code == 200 and r.json()["status"] == "revoked" and r.json()["connection"] == "revoked"
    assert await AuditLog.find_one(AuditLog.action == "device.revoked") is not None
    # Token stops working immediately, for every device call
    for method, path, body in (("get", "/config", None), ("get", "/status", None),
                               ("post", "/heartbeat", {}), ("post", "/events", {"events": [event(dose, "triggered", "r-0002")]})):
        kw = {"json": body} if body is not None else {}
        assert (await getattr(client, method)(f"{DEV}{path}", headers=d.headers, **kw)).status_code == 401
    r = await client.post(f"/api/patients/{setup.pid}/devices/{d.id}/revoke", json={}, headers=setup.ct.headers)
    assert r.status_code == 409

    # History is kept
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.ACKNOWLEDGED
    assert await DeviceEvent.find(DeviceEvent.event_id == "r-0001").count() == 1

    # Reassign: the device registers again and is paired to another patient
    reg = await register_device(d.uid)
    r = await client.post(f"/api/patients/{other['id']}/devices/pair", json={"pairing_code": reg["pairing_code"]},
                          headers=setup.ct.headers)
    assert r.status_code == 201 and r.json()["patient_id"] == other["id"]
    r = await client.post(f"{DEV}/claim", json={"device_uid": d.uid, "claim_secret": reg["claim_secret"]})
    new = bearer(r.json()["device_token"])
    cfg = (await client.get(f"{DEV}/config", headers=new)).json()
    assert cfg["patient_first_name"] == "Second" and cfg["schedules"] == []
    # The new token cannot reach the previous patient's doses
    r = await client.post(f"{DEV}/events", headers=new, json={"events": [event(dose, "acknowledged", "r-0003")]})
    assert r.json()["rejected"][0]["reason"] == "dose_not_for_this_patient"
    # The first patient can pair a new device again
    reg2 = await register_device("ESP32-TEST-0009")
    r = await client.post(f"/api/patients/{setup.pid}/devices/pair", json={"pairing_code": reg2["pairing_code"]},
                          headers=setup.ct.headers)
    assert r.status_code == 201


async def test_caretaker_device_list_spans_managed_patients(client, setup, paired, make_patient, account):
    other = await make_patient(setup.ct, full_name="Second Patient")
    await paired(setup.ct, setup.pid, uid="ESP32-AAAA-0001", label="Radha room")
    await paired(setup.ct, other["id"], uid="ESP32-BBBB-0002", label="Hall")
    devices = (await client.get("/api/devices", headers=setup.ct.headers)).json()
    assert {(x["label"], x["patient_name"]) for x in devices} == {("Radha room", "Radha Krishnan"), ("Hall", "Second Patient")}
    stranger = await account("caretaker")
    assert (await client.get("/api/devices", headers=stranger.headers)).json() == []
