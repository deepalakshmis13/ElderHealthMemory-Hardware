"""Phase 3: dose generation, time zones, status transitions, missed rule, alerts, roles."""

from datetime import UTC, date, datetime, timedelta

import pytest
from beanie import PydanticObjectId

from app.models.alert import Alert
from app.models.dose import ALLOWED_TRANSITIONS, AdherenceEvent, DoseRecord, DoseStatus
from app.models.medication import Medication
from app.models.schedule import Schedule
from app.services import dose_service
from tests.phase3_helpers import add_med, add_schedule, care, make_dose  # noqa: F401


async def _schedule(sch_id: str) -> Schedule:
    return await Schedule.get(PydanticObjectId(sch_id))


async def _backdate(sch_id: str, created: datetime) -> Schedule:
    """Pretend the schedule was created earlier, so generation covers past days."""
    await Schedule.get_pymongo_collection().update_one(
        {"_id": PydanticObjectId(sch_id)}, {"$set": {"created_at": created, "generated_until": None}}
    )
    await DoseRecord.get_pymongo_collection().delete_many({"schedule_id": PydanticObjectId(sch_id)})
    return await _schedule(sch_id)


# ---------------------------------------------------------------- pure time logic


def test_to_utc_timezones():
    assert dose_service.to_utc(date(2026, 12, 7), "07:00", "Asia/Kolkata") == datetime(2026, 12, 7, 1, 30, tzinfo=UTC)
    assert dose_service.to_utc(date(2026, 12, 7), "07:00", "UTC") == datetime(2026, 12, 7, 7, 0, tzinfo=UTC)
    # Daylight saving: same wall clock, different UTC offset in winter and summer
    assert dose_service.to_utc(date(2026, 1, 15), "08:00", "America/New_York").hour == 13
    assert dose_service.to_utc(date(2026, 7, 15), "08:00", "America/New_York").hour == 12


def test_transition_rules():
    T = ALLOWED_TRANSITIONS
    assert DoseStatus.TAKEN not in T[DoseStatus.TAKEN] and not T[DoseStatus.TAKEN]
    assert not T[DoseStatus.SKIPPED]
    # Acknowledged is its own state; it can lead to taken but is never taken by itself
    assert DoseStatus.ACKNOWLEDGED != DoseStatus.TAKEN
    assert T[DoseStatus.ACKNOWLEDGED] == {DoseStatus.TAKEN, DoseStatus.SKIPPED}
    assert DoseStatus.MISSED not in T[DoseStatus.ACKNOWLEDGED]
    # A late report can still resolve a missed dose
    assert T[DoseStatus.MISSED] == {DoseStatus.TAKEN, DoseStatus.SKIPPED}


# ---------------------------------------------------------------- generation


async def test_generation_multiple_times_and_weekdays(care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"], times=["08:00", "20:00"], days_of_week=[0, 2])  # Mon, Wed
    s = await _backdate(sch["id"], datetime(2026, 11, 29, 18, 30, tzinfo=UTC))  # Mon 30 Nov 00:00 IST
    now = datetime(2026, 12, 6, 18, 30, tzinfo=UTC)  # Mon 7 Dec 00:00 IST; horizon to Wed 9 Dec 00:00
    n = await dose_service.generate_for_schedule(s, now=now)
    doses = await DoseRecord.find(DoseRecord.schedule_id == s.id).sort("+scheduled_at").to_list()
    assert n == len(doses) == 6  # Mon 30 Nov, Wed 2 Dec, Mon 7 Dec (Wed 9 Dec is past the 48 h horizon)
    assert {d.local_date.weekday() for d in doses} == {0, 2}
    assert [d.local_time for d in doses[:2]] == ["08:00", "20:00"]
    first = doses[0]
    assert first.local_date == date(2026, 11, 30) and first.scheduled_at == datetime(2026, 11, 30, 2, 30, tzinfo=UTC)
    assert first.missed_after == first.scheduled_at + timedelta(minutes=60)
    assert first.dose_key == f"{s.id}|2026-11-30|08:00"
    assert first.medication_name == "Metformin" and first.dose_text == "1 tablet"


async def test_generation_is_idempotent_no_duplicates(care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"], times=["08:00", "13:00", "20:00"])
    s = await _backdate(sch["id"], datetime(2026, 12, 1, tzinfo=UTC))
    now = datetime(2026, 12, 3, tzinfo=UTC)
    first = await dose_service.generate_for_schedule(s, now=now)
    assert first > 0
    # Re-running (same watermark, rewound watermark, whole job) never creates duplicates
    assert await dose_service.generate_for_schedule(s, now=now) == 0
    s.generated_until = None
    assert await dose_service.generate_for_schedule(s, now=now) == 0
    await dose_service.run_cycle(now)
    keys = [d.dose_key for d in await DoseRecord.find(DoseRecord.schedule_id == s.id).to_list()]
    assert len(keys) == len(set(keys)) == first


async def test_no_backfill_before_schedule_created(care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    s = await _schedule(sch["id"])
    doses = await DoseRecord.find(DoseRecord.schedule_id == s.id).to_list()
    assert doses and all(d.scheduled_at >= s.created_at for d in doses)
    assert all(d.status == DoseStatus.SCHEDULED for d in doses)  # nothing auto-missed on creation


async def test_respects_schedule_and_medication_date_ranges(care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid, end_date="2026-12-03")
    sch = await add_schedule(care.ct, care.pid, med["id"], start_date="2026-12-02", end_date="2026-12-03")
    s = await _backdate(sch["id"], datetime(2026, 11, 25, tzinfo=UTC))
    await dose_service.generate_for_schedule(s, now=datetime(2026, 12, 10, tzinfo=UTC))
    dates = sorted(d.local_date for d in await DoseRecord.find(DoseRecord.schedule_id == s.id).to_list())
    assert dates == [date(2026, 12, 2), date(2026, 12, 3)]


async def test_timezone_change_regenerates_future_only(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"], times=["08:00"])
    past = await make_dose(sch["id"], minutes_from_now=-20)
    r = await client.patch(f"/api/patients/{care.pid}", json={"timezone": "Europe/London"}, headers=care.ct.headers)
    assert r.status_code == 200, r.text
    future = await DoseRecord.find(DoseRecord.schedule_id == PydanticObjectId(sch["id"]),
                                   DoseRecord.status == DoseStatus.SCHEDULED).to_list()
    future = [d for d in future if d.id != past.id]
    assert future and all(d.timezone == "Europe/London" for d in future)
    for d in future:  # 08:00 London is 08:00 UTC in December
        assert d.scheduled_at.hour == 8 and d.scheduled_at.minute == 0
    assert (await DoseRecord.get(past.id)).timezone == "Asia/Kolkata"  # history untouched


# ---------------------------------------------------------------- missed rule + alerts


async def test_missed_after_grace_creates_alert(client, care, add_med, add_schedule):
    """Spec done-test: a dose not marked within the grace window shows as missed and raises an alert."""
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"], times=["07:00"])
    s = await _backdate(sch["id"], datetime(2026, 12, 6, 18, 30, tzinfo=UTC))  # 7 Dec 00:00 IST
    await dose_service.generate_for_schedule(s, now=datetime(2026, 12, 6, 18, 30, tzinfo=UTC))
    dose = await DoseRecord.find_one(DoseRecord.dose_key == f"{s.id}|2026-12-07|07:00")

    # 07:59 IST: still within grace
    assert await dose_service.mark_missed(datetime(2026, 12, 7, 2, 29, tzinfo=UTC)) == 0
    # 08:00 IST: missed
    assert await dose_service.mark_missed(datetime(2026, 12, 7, 2, 30, tzinfo=UTC)) == 1
    dose = await DoseRecord.get(dose.id)
    assert dose.status == DoseStatus.MISSED
    ev = await AdherenceEvent.find_one(AdherenceEvent.dose_id == dose.id)
    assert ev.type.value == "missed" and ev.source.value == "system" and ev.actor_user_id is None
    assert await Alert.find(Alert.dose_id == dose.id).count() == 1
    # Running again does not duplicate the event or the alert
    assert await dose_service.mark_missed(datetime(2026, 12, 7, 3, 0, tzinfo=UTC)) == 0
    assert await Alert.find(Alert.dose_id == dose.id).count() == 1

    ct_alerts = (await client.get("/api/alerts", headers=care.ct.headers)).json()
    assert len(ct_alerts) == 1 and "Metformin" in ct_alerts[0]["message"] and "07:00" in ct_alerts[0]["message"]
    g_alerts = (await client.get("/api/alerts", headers=care.guardian.headers)).json()
    assert len(g_alerts) == 1  # guardian has receive_alerts by default
    assert (await client.get("/api/alerts", headers=care.me.headers)).json() == []

    # Phase 6: "read" is per user; acknowledge is the caretaker's shared "I am handling it"
    r = await client.post(f"/api/alerts/{ct_alerts[0]['id']}/read", headers=care.ct.headers)
    assert r.status_code == 204
    assert (await client.get("/api/alerts", headers=care.ct.headers)).json()[0]["read"] is True
    assert (await client.get("/api/alerts", headers=care.guardian.headers)).json()[0]["read"] is False
    r = await client.post(f"/api/alerts/{ct_alerts[0]['id']}/acknowledge", headers=care.ct.headers)
    assert r.status_code == 204
    assert (await client.get("/api/alerts", headers=care.guardian.headers)).json()[0]["status"] == "acknowledged"
    # Someone else's alert is not found
    r = await client.post(f"/api/alerts/{ct_alerts[0]['id']}/acknowledge", headers=care.me.headers)
    assert r.status_code == 404


async def test_acknowledged_is_never_missed_nor_taken(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"], minutes_from_now=-5)
    r = await client.post(f"/api/patients/{care.pid}/doses/{dose.id}/events", json={"type": "acknowledged"},
                          headers=care.me.headers)
    assert r.status_code == 201, r.text
    assert r.json()["dose"]["status"] == "acknowledged"
    await dose_service.mark_missed(dose.missed_after + timedelta(hours=2))
    d = await DoseRecord.get(dose.id)
    assert d.status == DoseStatus.ACKNOWLEDGED  # not taken, not missed
    assert await AdherenceEvent.find(AdherenceEvent.dose_id == dose.id, AdherenceEvent.type == "taken").count() == 0


async def test_guardian_alert_hides_medicine_without_view_medications(client, care, add_med, add_schedule):
    members = (await client.get(f"/api/patients/{care.pid}/members", headers=care.ct.headers)).json()
    g = next(m for m in members if m["role"] == "guardian")
    await client.patch(f"/api/patients/{care.pid}/members/{g['user_id']}",
                       json={"permissions": {"view_medications": False}}, headers=care.ct.headers)
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"], minutes_from_now=-120)
    await dose_service.mark_missed()
    alerts = (await client.get("/api/alerts", headers=care.guardian.headers)).json()
    assert len(alerts) == 1 and "Metformin" not in alerts[0]["message"]
    doses = (await client.get(f"/api/patients/{care.pid}/doses?from={dose.local_date}&to={dose.local_date}",
                              headers=care.guardian.headers)).json()["doses"]
    mine = next(d for d in doses if d["id"] == str(dose.id))
    assert mine["status"] == "missed" and mine["medication_name"] is None and mine["dose_text"] is None
    # Without receive_alerts: no alerts at all
    await client.patch(f"/api/patients/{care.pid}/members/{g['user_id']}",
                       json={"permissions": {"receive_alerts": False}}, headers=care.ct.headers)
    assert (await client.get("/api/alerts", headers=care.guardian.headers)).json() == []


# ---------------------------------------------------------------- recording events


async def test_caretaker_marks_taken_is_caregiver_reported(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"])
    r = await client.post(f"/api/patients/{care.pid}/doses/{dose.id}/events",
                          json={"type": "taken", "note": "Given with water"}, headers=care.ct.headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["dose"]["status"] == "taken"
    assert body["event"]["report_kind"] == "caregiver_reported" and body["event"]["actor_role"] == "caretaker"
    assert body["event"]["actor_name"] == "Test Caretaker" and body["event"]["sync_status"] == "synced"
    assert body["dose"]["last_report"]["report_kind"] == "caregiver_reported"
    ev = await AdherenceEvent.find_one(AdherenceEvent.dose_id == dose.id)
    assert str(ev.actor_user_id) == care.ct.id and ev.note == "Given with water"
    # Terminal: cannot be changed afterwards
    for t in ("skipped", "taken"):
        r = await client.post(f"/api/patients/{care.pid}/doses/{dose.id}/events", json={"type": t},
                              headers=care.ct.headers)
        assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_transition"


async def test_patient_self_reports(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"])
    url = f"/api/patients/{care.pid}/doses/{dose.id}/events"
    r = await client.post(url, json={"type": "snoozed"}, headers=care.me.headers)
    assert r.status_code == 201 and r.json()["dose"]["status"] == "snoozed" and r.json()["dose"]["snooze_count"] == 1
    r = await client.post(url, json={"type": "snoozed"}, headers=care.me.headers)
    assert r.status_code == 201
    r = await client.post(url, json={"type": "snoozed"}, headers=care.me.headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "snooze_limit"
    r = await client.post(url, json={"type": "taken"}, headers=care.me.headers)
    assert r.status_code == 201
    assert r.json()["event"]["report_kind"] == "self_reported" and r.json()["event"]["actor_role"] == "self"
    events = (await client.get(f"{url}", headers=care.ct.headers)).json()
    assert [e["type"] for e in events] == ["snoozed", "snoozed", "taken"]


async def test_role_restrictions_on_events(client, care, add_med, add_schedule, account):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"])
    url = f"/api/patients/{care.pid}/doses/{dose.id}/events"
    # Guardians are view-only
    for t in ("taken", "skipped", "acknowledged", "snoozed"):
        assert (await client.post(url, json={"type": t}, headers=care.guardian.headers)).status_code == 403
    # Acknowledge/snooze is for the patient only
    for t in ("acknowledged", "snoozed"):
        assert (await client.post(url, json={"type": t}, headers=care.ct.headers)).status_code == 403
    # Only app event types are accepted
    for t in ("missed", "triggered", "verified"):
        assert (await client.post(url, json={"type": t}, headers=care.ct.headers)).status_code == 422
    # Outsiders
    stranger = await account("caretaker")
    assert (await client.post(url, json={"type": "taken"}, headers=stranger.headers)).status_code == 403
    assert (await client.get(url, headers=stranger.headers)).status_code == 403
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.SCHEDULED


async def test_cross_patient_dose_ids(client, care, add_med, add_schedule, make_patient):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"])
    other = await make_patient(care.ct, full_name="Another Patient")
    r = await client.post(f"/api/patients/{other['id']}/doses/{dose.id}/events", json={"type": "taken"},
                          headers=care.ct.headers)
    assert r.status_code == 404
    r = await client.get(f"/api/patients/{other['id']}/doses/{dose.id}/events", headers=care.ct.headers)
    assert r.status_code == 404
    assert (await DoseRecord.get(dose.id)).status == DoseStatus.SCHEDULED


async def test_cannot_record_far_future_dose(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"], minutes_from_now=180)
    url = f"/api/patients/{care.pid}/doses/{dose.id}/events"
    r = await client.post(url, json={"type": "taken"}, headers=care.ct.headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "dose_not_due"
    r = await client.post(url, json={"type": "acknowledged"}, headers=care.me.headers)
    assert r.status_code == 422
    soon = await make_dose(sch["id"], minutes_from_now=30)  # within the 60-minute early window
    r = await client.post(f"/api/patients/{care.pid}/doses/{soon.id}/events", json={"type": "taken"},
                          headers=care.me.headers)
    assert r.status_code == 201


async def test_missed_then_late_report(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"], minutes_from_now=-90)
    url = f"/api/patients/{care.pid}/doses/{dose.id}/events"
    r = await client.post(url, json={"type": "taken", "note": "Took it late"}, headers=care.ct.headers)
    assert r.status_code == 201  # the request itself first marks it missed, then records the late report
    events = (await client.get(url, headers=care.ct.headers)).json()
    assert [e["type"] for e in events] == ["missed", "taken"]
    assert events[1]["status_before"] == "missed"
    alerts = (await client.get("/api/alerts", headers=care.ct.headers)).json()
    assert "later reported taken" in alerts[0]["message"]


async def test_idempotent_event_id(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"])
    url = f"/api/patients/{care.pid}/doses/{dose.id}/events"
    body = {"type": "taken", "event_id": "retry-abc-123"}
    r1 = await client.post(url, json=body, headers=care.me.headers)
    r2 = await client.post(url, json=body, headers=care.me.headers)
    assert r1.status_code == 201 and r2.status_code == 200 and r2.json()["duplicate"] is True
    assert await AdherenceEvent.find(AdherenceEvent.dose_id == dose.id).count() == 1
    other = await make_dose(sch["id"], minutes_from_now=-15)
    r3 = await client.post(f"/api/patients/{care.pid}/doses/{other.id}/events", json=body, headers=care.me.headers)
    assert r3.status_code == 409


async def test_concurrent_reports_record_once(client, care, add_med, add_schedule):
    import asyncio

    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"])
    url = f"/api/patients/{care.pid}/doses/{dose.id}/events"
    rs = await asyncio.gather(
        client.post(url, json={"type": "taken"}, headers=care.ct.headers),
        client.post(url, json={"type": "skipped"}, headers=care.me.headers),
    )
    assert sorted(r.status_code for r in rs) == [201, 409]
    assert await AdherenceEvent.find(AdherenceEvent.dose_id == dose.id).count() == 1


# ---------------------------------------------------------------- reading doses


async def test_dose_list_and_allowed_actions(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"])
    q = f"/api/patients/{care.pid}/doses?from={dose.local_date}&to={dose.local_date}"
    ct_view = (await client.get(q, headers=care.ct.headers)).json()
    assert ct_view["timezone"] == "Asia/Kolkata"
    d = next(x for x in ct_view["doses"] if x["id"] == str(dose.id))
    assert d["allowed_actions"] == ["taken", "skipped"] and d["medication_name"] == "Metformin"
    me_view = (await client.get(q, headers=care.me.headers)).json()
    d = next(x for x in me_view["doses"] if x["id"] == str(dose.id))
    assert set(d["allowed_actions"]) == {"taken", "skipped", "acknowledged", "snoozed"}
    g_view = (await client.get(q, headers=care.guardian.headers)).json()
    d = next(x for x in g_view["doses"] if x["id"] == str(dose.id))
    assert d["allowed_actions"] == [] and d["medication_name"] == "Metformin"

    for bad in ("from=2026-12-10&to=2026-12-01", "from=2026-01-01&to=2026-12-31", "from=notadate"):
        r = await client.get(f"/api/patients/{care.pid}/doses?{bad}", headers=care.ct.headers)
        assert r.status_code == 422, bad

    up = (await client.get(f"/api/patients/{care.pid}/doses/upcoming", headers=care.me.headers)).json()
    assert up and all(u["status"] == "scheduled" for u in up)
    times = [u["scheduled_at"] for u in up]
    assert times == sorted(times)


async def test_medication_edit_does_not_rewrite_history(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    past = await make_dose(sch["id"], minutes_from_now=-20)
    await client.post(f"/api/patients/{care.pid}/doses/{past.id}/events", json={"type": "taken"},
                      headers=care.ct.headers)
    r = await client.patch(f"/api/patients/{care.pid}/medications/{med['id']}", json={"dose_amount": 2},
                           headers=care.ct.headers)
    assert r.status_code == 200
    assert (await DoseRecord.get(past.id)).dose_text == "1 tablet"
    future = await DoseRecord.find(DoseRecord.schedule_id == PydanticObjectId(sch["id"]),
                                   DoseRecord.status == DoseStatus.SCHEDULED).to_list()
    assert future and all(d.dose_text == "2 tablets" for d in future)
    assert (await Medication.get(PydanticObjectId(med["id"]))).dose_amount == 2


@pytest.mark.parametrize("payload", [{"type": "taken", "extra": 1}, {"type": "taken", "event_id": "bad id!"}, {}])
async def test_event_payload_validation(client, care, add_med, add_schedule, payload):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dose = await make_dose(sch["id"])
    r = await client.post(f"/api/patients/{care.pid}/doses/{dose.id}/events", json=payload, headers=care.ct.headers)
    assert r.status_code == 422
