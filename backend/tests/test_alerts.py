"""Phase 6: centralised alerts: types, visibility per permission, lifecycle, duplicates, counts, audit."""

from datetime import timedelta

import pytest
from beanie import PydanticObjectId

from app.core.time import utcnow
from app.models.alert import Alert, AlertStatus, AlertType
from app.models.audit_log import AuditLog
from app.models.device import Device, Heartbeat
from app.models.dose import DoseStatus
from app.models.wellbeing import FlagStatus, WellbeingFlag
from app.services import alert_service
from tests.phase3_helpers import add_med, add_schedule, care, make_dose  # noqa: F401
from tests.test_devices import paired, register_device  # noqa: F401


@pytest.fixture(autouse=True)
def private_storage(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "private_storage_dir", str(tmp_path / "storage"))


async def set_guardian(client, care, **perms):
    full = {"view_medications": True, "view_adherence": True, "view_mood": False, "view_journal": False,
            "record_voice": True, "receive_alerts": True}
    full.update(perms)
    r = await client.patch(f"/api/patients/{care.pid}/members/{care.guardian.id}",
                           json={"permissions": full}, headers=care.ct.headers)
    assert r.status_code == 200, r.text


async def alerts(client, who, status="active"):
    r = await client.get(f"/api/alerts?status={status}", headers=who.headers)
    assert r.status_code == 200, r.text
    return r.json()


async def summary(client, who):
    return (await client.get("/api/alerts/summary", headers=who.headers)).json()


async def missed(care, add_med, add_schedule, n=1, taken=0):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    out = []
    for i in range(n + taken):
        d = await make_dose(sch["id"], minutes_from_now=-120 - 60 * i)
        d.status = DoseStatus.MISSED if i < n else DoseStatus.TAKEN
        await d.save()
        if i < n:
            await alert_service.create_missed_dose_alert(d)
        out.append(d)
    return out


# ---------------------------------------------------------------- lifecycle


async def test_lifecycle_read_acknowledge_resolve(client, care, add_med, add_schedule, account):
    await missed(care, add_med, add_schedule)
    a = (await alerts(client, care.ct))[0]
    assert a["status"] == "open" and a["read"] is False and a["severity"] == "warning"
    assert set(a["actions"]) == {"read", "acknowledge", "resolve", "dismiss"}
    assert a["link"] == f"/caretaker/patients/{care.pid}/medications"
    assert (await summary(client, care.ct)) == {"unread": 1, "active": 1, "urgent_active": 0}

    # read is per user
    assert (await client.post(f"/api/alerts/{a['id']}/read", headers=care.ct.headers)).status_code == 204
    assert (await summary(client, care.ct))["unread"] == 0
    assert (await summary(client, care.guardian))["unread"] == 1

    # guardians can read but not change the shared status
    g = (await alerts(client, care.guardian))[0]
    assert g["actions"] == ["read"]
    for action in ("acknowledge", "resolve", "dismiss"):
        r = await client.post(f"/api/alerts/{a['id']}/{action}", json={}, headers=care.guardian.headers)
        assert r.status_code == 403, action
    # patient account and strangers: not found
    stranger = await account("caretaker")
    for who in (care.me, stranger):
        assert (await client.post(f"/api/alerts/{a['id']}/read", headers=who.headers)).status_code == 404
        assert (await alerts(client, who)) == []

    assert (await client.post(f"/api/alerts/{a['id']}/acknowledge", headers=care.ct.headers)).status_code == 204
    assert (await client.post(f"/api/alerts/{a['id']}/acknowledge", headers=care.ct.headers)).status_code == 409
    a = (await alerts(client, care.ct))[0]
    assert a["status"] == "acknowledged" and a["acknowledged_by_name"] and "acknowledge" not in a["actions"]
    assert (await alerts(client, care.guardian))[0]["status"] == "acknowledged"  # guardian sees someone is on it

    r = await client.post(f"/api/alerts/{a['id']}/resolve", json={"note": "Gave the dose late"}, headers=care.ct.headers)
    assert r.status_code == 204
    assert await alerts(client, care.ct) == []
    closed = await alerts(client, care.ct, "closed")
    assert closed[0]["status"] == "resolved" and closed[0]["resolution_note"] == "Gave the dose late"
    assert closed[0]["resolved_automatically"] is False and closed[0]["actions"] == []
    assert (await alerts(client, care.guardian, "closed"))[0]["resolution_note"] is None  # notes stay with the caretaker
    assert (await client.post(f"/api/alerts/{a['id']}/resolve", json={}, headers=care.ct.headers)).status_code == 409
    actions = [x.action for x in await AuditLog.find(AuditLog.target_id == PydanticObjectId(a["id"])).sort("+created_at").to_list()]
    assert actions == ["alert.acknowledged", "alert.resolved"]


async def test_dismiss_and_read_all(client, care, add_med, add_schedule):
    await missed(care, add_med, add_schedule, n=3)
    rows = await alerts(client, care.ct)
    assert len(rows) == 3
    r = await client.post(f"/api/alerts/{rows[0]['id']}/dismiss", json={"note": "Duplicate schedule"}, headers=care.ct.headers)
    assert r.status_code == 204
    assert len(await alerts(client, care.ct)) == 2
    assert (await alerts(client, care.ct, "closed"))[0]["status"] == "dismissed"
    assert len(await alerts(client, care.ct, "all")) == 3
    r = await client.post("/api/alerts/read-all", headers=care.ct.headers)
    assert r.json() == {"marked": 2}
    assert (await summary(client, care.ct))["unread"] == 0
    assert (await summary(client, care.guardian))["unread"] == 2
    assert (await client.post(f"/api/alerts/{rows[1]['id']}/dismiss", json={"note": "x" * 501},
                              headers=care.ct.headers)).status_code == 422
    r = await client.get(f"/api/alerts?patient_id={care.pid}", headers=care.ct.headers)
    assert len(r.json()) == 2
    assert (await client.get("/api/alerts?status=everything", headers=care.ct.headers)).status_code == 422


async def test_guardian_needs_receive_alerts(client, care, add_med, add_schedule):
    await missed(care, add_med, add_schedule)
    await set_guardian(client, care, receive_alerts=False)
    assert await alerts(client, care.guardian) == []
    assert (await summary(client, care.guardian)) == {"unread": 0, "active": 0, "urgent_active": 0}


# ---------------------------------------------------------------- device alerts


async def test_device_offline_once_then_auto_resolved(client, care, paired, settings):
    dev = await paired(care.ct, care.pid)
    d = await Device.get(PydanticObjectId(dev.id))
    d.last_seen_at = utcnow() - timedelta(minutes=settings.device_offline_minutes + 5)
    await d.save()
    await alert_service.check_devices(settings=settings)
    await alert_service.check_devices(settings=settings)  # no duplicate while unresolved
    rows = await alerts(client, care.ct)
    assert [r["type"] for r in rows] == ["device_offline"] and "Bedroom" in rows[0]["message"]
    assert rows[0]["link"] == "/caretaker/devices"
    assert await alerts(client, care.guardian) == []  # device care is the caretaker's
    # comes back
    d.last_seen_at = utcnow()
    await d.save()
    await alert_service.check_devices(settings=settings)
    assert await alerts(client, care.ct) == []
    closed = (await alerts(client, care.ct, "closed"))[0]
    assert closed["resolved_automatically"] is True and "connected again" in closed["resolution_note"]
    # goes offline again: a NEW alert (the old one is closed)
    d.last_seen_at = utcnow() - timedelta(hours=2)
    await d.save()
    await alert_service.check_devices(settings=settings)
    assert len(await alerts(client, care.ct)) == 1
    assert await Alert.find(Alert.type == AlertType.DEVICE_OFFLINE).count() == 2


async def test_device_clock_and_battery(client, care, paired, settings):
    dev = await paired(care.ct, care.pid)
    d = await Device.get(PydanticObjectId(dev.id))
    d.last_seen_at = utcnow()
    d.last_heartbeat = Heartbeat(at=utcnow(), time_valid=False, battery_pct=10)
    await d.save()
    await alert_service.check_devices(settings=settings)
    assert {r["type"] for r in await alerts(client, care.ct)} == {"device_clock", "device_battery"}
    d.last_heartbeat = Heartbeat(at=utcnow(), time_valid=True, battery_pct=20)  # between low and recovered
    await d.save()
    await alert_service.check_devices(settings=settings)
    assert {r["type"] for r in await alerts(client, care.ct)} == {"device_battery"}
    d.last_heartbeat = Heartbeat(at=utcnow(), time_valid=True, battery_pct=None)  # no battery reported: nothing changes
    await d.save()
    await alert_service.check_devices(settings=settings)
    assert {r["type"] for r in await alerts(client, care.ct)} == {"device_battery"}


async def test_device_never_connected_is_not_an_alert(client, care, paired, settings):
    await paired(care.ct, care.pid)
    await alert_service.check_devices(settings=settings)
    assert await alerts(client, care.ct) == []


# ---------------------------------------------------------------- adherence


async def test_low_adherence(client, care, add_med, add_schedule, settings):
    await missed(care, add_med, add_schedule, n=3, taken=2)  # 2 of 5 taken = 40 %
    await Alert.find(Alert.type == AlertType.MISSED_DOSE).delete()
    await alert_service.check_adherence(settings=settings)
    await alert_service.check_adherence(settings=settings)
    rows = await alerts(client, care.ct)
    assert [r["type"] for r in rows] == ["low_adherence"] and "2 of 5" in rows[0]["message"] and "40%" in rows[0]["message"]
    assert len(await alerts(client, care.guardian)) == 1
    await set_guardian(client, care, view_adherence=False)
    assert await alerts(client, care.guardian) == []


async def test_adherence_needs_enough_doses_and_recovers(client, care, add_med, add_schedule, settings):
    doses = await missed(care, add_med, add_schedule, n=2, taken=1)  # only 3 decided doses
    await alert_service.check_adherence(settings=settings)
    assert await Alert.find(Alert.type == AlertType.LOW_ADHERENCE).count() == 0
    d = await make_dose(str(doses[0].schedule_id), minutes_from_now=-600)
    d.status = DoseStatus.MISSED
    await d.save()  # 1 of 4
    await alert_service.check_adherence(settings=settings)
    assert await Alert.find(Alert.type == AlertType.LOW_ADHERENCE, Alert.status == AlertStatus.OPEN).count() == 1
    for x in doses[:2] + [d]:
        x.status = DoseStatus.TAKEN
        await x.save()  # 4 of 4
    await alert_service.check_adherence(settings=settings)
    a = await Alert.find_one(Alert.type == AlertType.LOW_ADHERENCE)
    assert a.status == AlertStatus.RESOLVED and a.resolved_by is None and a.active_key is None


# ---------------------------------------------------------------- wellbeing + help


async def test_help_request_is_urgent_and_first(client, care, add_med, add_schedule):
    await missed(care, add_med, add_schedule)
    await client.post(f"/api/patients/{care.pid}/wellbeing/help", json={"note": "Feeling lonely"}, headers=care.me.headers)
    rows = await alerts(client, care.ct)
    assert [r["type"] for r in rows] == ["help_request", "missed_dose"]  # urgent first
    h = rows[0]
    assert h["severity"] == "urgent" and "Feeling lonely" in h["message"]
    assert "dismiss" not in h["actions"]
    assert h["link"] == f"/caretaker/patients/{care.pid}/wellbeing"
    assert (await summary(client, care.ct))["urgent_active"] == 1
    r = await client.post(f"/api/alerts/{h['id']}/dismiss", json={}, headers=care.ct.headers)
    assert r.status_code == 409 and "cannot be dismissed" in r.json()["error"]["message"]

    # guardian: not without view_mood; with it, a generic message without the patient's note
    assert [r["type"] for r in await alerts(client, care.guardian)] == ["missed_dose"]
    await set_guardian(client, care, view_mood=True)
    g = (await alerts(client, care.guardian))[0]
    assert g["type"] == "help_request" and "Feeling lonely" not in g["message"]
    assert g["link"] == f"/guardian/patients/{care.pid}/wellbeing"

    # resolving the alert marks the wellbeing prompt reviewed
    assert (await client.post(f"/api/alerts/{h['id']}/resolve", json={"note": "Visited her"},
                              headers=care.ct.headers)).status_code == 204
    flag = await WellbeingFlag.find_one(WellbeingFlag.rule_id == "HELP")
    assert flag.status == FlagStatus.REVIEWED and flag.review_note == "Visited her"


async def test_reviewing_prompt_resolves_alert(client, care):
    pid = PydanticObjectId(care.pid)
    from app.models.wellbeing import MoodCheckin
    today = (utcnow() + timedelta(hours=5, minutes=30)).date()
    for i, m in enumerate([1, 2]):
        await MoodCheckin(patient_id=pid, local_date=today - timedelta(days=2 - i), mood=m, created_by=pid).insert()
    await client.post(f"/api/patients/{care.pid}/wellbeing/moods", json={"mood": 1}, headers=care.me.headers)
    rows = await alerts(client, care.ct)
    assert [r["type"] for r in rows] == ["wellbeing"] and rows[0]["title"] == "Several low moods"
    assert "not a diagnosis" in rows[0]["message"]
    fid = (await WellbeingFlag.find_one(WellbeingFlag.rule_id == "W1")).id
    r = await client.post(f"/api/patients/{care.pid}/wellbeing/flags/{fid}/review", json={"note": "Called"},
                          headers=care.ct.headers)
    assert r.status_code == 200
    assert await alerts(client, care.ct) == []
    assert (await alerts(client, care.ct, "closed"))[0]["resolution_note"] == "Called"


async def test_journal_text_never_in_alerts(client, care, add_med, add_schedule):
    secret = "my secret worry about the house"
    for vis in ("private", "caretaker"):
        await client.post(f"/api/patients/{care.pid}/wellbeing/journal", data={"text": secret, "visibility": vis},
                          headers=care.me.headers)
    await client.post(f"/api/patients/{care.pid}/wellbeing/help", json={}, headers=care.me.headers)
    await missed(care, add_med, add_schedule, n=4)
    await alert_service.run_checks()
    await set_guardian(client, care, view_mood=True, view_journal=True)
    for who in (care.ct, care.guardian):
        body = (await client.get("/api/alerts?status=all", headers=who.headers)).text
        assert secret not in body
    for a in await Alert.find_all().to_list():
        assert secret not in str(a.model_dump())


async def test_run_checks_is_safe_to_repeat(client, care, add_med, add_schedule, paired):
    await missed(care, add_med, add_schedule, n=4)
    for _ in range(3):
        await alert_service.run_checks()
    types = sorted(r["type"] for r in await alerts(client, care.ct))
    assert types.count("low_adherence") == 1 and types.count("missed_dose") == 4
    assert types.count("wellbeing") == 1  # W3: 2+ missed doses in 24 h, raised once


async def test_phase3_alerts_are_migrated(client, care, add_med, add_schedule):
    await missed(care, add_med, add_schedule)
    await Alert.get_pymongo_collection().update_many({}, {"$unset": {"status": "", "updated_at": ""}})
    assert await alerts(client, care.ct) == []  # invisible before migration
    assert await alert_service.migrate_legacy() == 1
    assert await alert_service.migrate_legacy() == 0
    rows = await alerts(client, care.ct)
    assert rows[0]["status"] == "open" and rows[0]["updated_at"] == rows[0]["created_at"]
