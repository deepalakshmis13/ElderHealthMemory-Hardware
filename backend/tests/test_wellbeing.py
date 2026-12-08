"""Phase 8: mood check-ins, journal (typed + voice), activities, help requests, concern prompts, access."""

from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from beanie import PydanticObjectId

from app.core.time import utcnow
from app.models.audit_log import AuditLog
from app.models.dose import DoseStatus
from app.models.wellbeing import JournalEntry, MoodCheckin, WellbeingActivity, WellbeingFlag
from app.services import wellbeing_service
from tests.phase3_helpers import add_med, add_schedule, care, make_dose  # noqa: F401
from tests.test_voice import make_wav


@pytest.fixture(autouse=True)
def private_storage(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "private_storage_dir", str(tmp_path / "storage"))
    return tmp_path / "storage"


def u(pid, path=""):
    return f"/api/patients/{pid}/wellbeing{path}"


async def set_guardian(client, care, **perms):
    full = {"view_medications": True, "view_adherence": True, "view_mood": False, "view_journal": False,
            "record_voice": True, "receive_alerts": True}
    full.update(perms)
    r = await client.patch(f"/api/patients/{care.pid}/members/{care.guardian.id}",
                           json={"permissions": full}, headers=care.ct.headers)
    assert r.status_code == 200, r.text


async def journal(client, who, pid, text="Had a nice walk.", visibility="private", wav=None, expect=201, src="typed"):
    files = {"file": ("j.wav", wav, "audio/wav")} if wav is not None else None
    r = await client.post(u(pid, "/journal"), data={"text": text, "visibility": visibility,
                                                    "transcript_source": src}, files=files, headers=who.headers)
    assert r.status_code == expect, r.text
    return r.json()


async def seed_moods(pid, values):
    """values oldest -> newest, ending yesterday."""
    today = utcnow().astimezone(ZoneInfo("Asia/Kolkata")).date()
    n = len(values)
    for i, v in enumerate(values):
        await MoodCheckin(patient_id=PydanticObjectId(pid), local_date=today - timedelta(days=n - i),
                          mood=v, created_by=PydanticObjectId()).insert()


# ---------------------------------------------------------------- check-ins


async def test_patient_checks_in_once_per_day(client, care):
    r = await client.get(u(care.pid, "/today"), headers=care.me.headers)
    assert r.status_code == 200
    t = r.json()
    assert t["mood_today"] is None and t["message"] and t["breathing"] and t["help_contacts"]
    assert "not a medical test" in t["disclaimer"]
    assert any(c["number"] == "14416" for c in t["help_contacts"])

    r = await client.post(u(care.pid, "/moods"), json={"mood": 4, "note": "Grandson visited"}, headers=care.me.headers)
    assert r.status_code == 200, r.text
    assert r.json()["checkin"]["label"] == "Good" and r.json()["reply"]
    r = await client.post(u(care.pid, "/moods"), json={"mood": 2}, headers=care.me.headers)
    assert r.json()["checkin"]["mood"] == 2
    assert await MoodCheckin.find(MoodCheckin.patient_id == PydanticObjectId(care.pid)).count() == 1  # updated
    t = (await client.get(u(care.pid, "/today"), headers=care.me.headers)).json()
    assert t["mood_today"]["mood"] == 2


@pytest.mark.parametrize("body", [{"mood": 0}, {"mood": 6}, {"mood": "happy"}, {"mood": 3, "extra": 1},
                                  {"mood": 3, "note": "x" * 501}])
async def test_mood_validation(client, care, body):
    assert (await client.post(u(care.pid, "/moods"), json=body, headers=care.me.headers)).status_code == 422


async def test_only_the_patient_checks_in(client, care, account):
    await set_guardian(client, care, view_mood=True, view_journal=True)
    stranger = await account("caretaker")
    for who in (care.ct, care.guardian, stranger):
        assert (await client.post(u(care.pid, "/moods"), json={"mood": 3}, headers=who.headers)).status_code == 403
        assert (await client.get(u(care.pid, "/today"), headers=who.headers)).status_code == 403
        assert (await client.post(u(care.pid, "/help"), json={}, headers=who.headers)).status_code == 403
        assert (await client.post(u(care.pid, "/activities"), json={"type": "breathing"},
                                  headers=who.headers)).status_code == 403
        await journal(client, who, care.pid, expect=403)


async def test_mood_visibility_and_notes(client, care, account):
    await client.post(u(care.pid, "/moods"), json={"mood": 3, "note": "Knee hurts"}, headers=care.me.headers)
    ct = (await client.get(u(care.pid, "/moods"), headers=care.ct.headers)).json()
    assert ct[0]["note"] == "Knee hurts"
    # guardian: default permissions have no view_mood
    assert (await client.get(u(care.pid, "/moods"), headers=care.guardian.headers)).status_code == 403
    assert (await client.get(u(care.pid, "/overview"), headers=care.guardian.headers)).status_code == 403
    await set_guardian(client, care, view_mood=True)
    g = (await client.get(u(care.pid, "/moods"), headers=care.guardian.headers)).json()
    assert g[0]["mood"] == 3 and g[0]["note"] is None  # notes are not shared with guardians
    stranger = await account("caretaker")
    assert (await client.get(u(care.pid, "/moods"), headers=stranger.headers)).status_code == 403


# ---------------------------------------------------------------- journal


async def test_journal_visibility_levels(client, care):
    await journal(client, care.me, care.pid, "private thoughts", "private")
    await journal(client, care.me, care.pid, "for my caretaker", "caretaker")
    await journal(client, care.me, care.pid, "for everyone", "care_team")
    mine = (await client.get(u(care.pid, "/journal"), headers=care.me.headers)).json()
    assert [e["text"] for e in mine] == ["for everyone", "for my caretaker", "private thoughts"]
    assert all(e["is_mine"] for e in mine)
    ct = (await client.get(u(care.pid, "/journal"), headers=care.ct.headers)).json()
    assert {e["text"] for e in ct} == {"for everyone", "for my caretaker"}
    assert not any(e["is_mine"] for e in ct)
    # guardian: needs view_journal, and then sees only care_team entries
    assert (await client.get(u(care.pid, "/journal"), headers=care.guardian.headers)).status_code == 403
    await set_guardian(client, care, view_journal=True)
    g = (await client.get(u(care.pid, "/journal"), headers=care.guardian.headers)).json()
    assert [e["text"] for e in g] == ["for everyone"]
    private_id = mine[2]["id"]
    for who in (care.ct, care.guardian):
        assert (await client.get(u(care.pid, f"/journal/{private_id}/audio"), headers=who.headers)).status_code == 404


async def test_voice_journal_entry(client, care):
    e = await journal(client, care.me, care.pid, "I went to the temple today", "caretaker",
                      wav=make_wav(20.0, 0.5, rate=48000, channels=1), src="browser_speech")
    assert e["has_audio"] and 19.5 <= e["audio_duration_s"] <= 20.5 and e["transcript_source"] == "browser_speech"
    for who in (care.me, care.ct):
        r = await client.get(u(care.pid, f"/journal/{e['id']}/audio"), headers=who.headers)
        assert r.status_code == 200 and r.content[:4] == b"RIFF" and r.headers["cache-control"] == "no-store"
    # voice only, no text, is allowed
    e2 = await journal(client, care.me, care.pid, "", wav=make_wav(2.0, 0.2, rate=16000, channels=1))
    assert e2["text"] == "" and e2["has_audio"]
    # neither text nor audio
    await journal(client, care.me, care.pid, "   ", expect=422)
    # bad audio / too long
    await journal(client, care.me, care.pid, "x", wav=b"OggS-not-wav", expect=422)
    await journal(client, care.me, care.pid, "x", wav=make_wav(125.0, 0.1, rate=8000, channels=1), expect=422)
    await journal(client, care.me, care.pid, "x", visibility="everyone", expect=422)


async def test_patient_edits_and_deletes_own_entries(client, care, private_storage):
    e = await journal(client, care.me, care.pid, "first draft", "private", wav=make_wav(2.0, 0.2, rate=16000, channels=1))
    r = await client.patch(u(care.pid, f"/journal/{e['id']}"), json={"text": "edited", "visibility": "caretaker"},
                           headers=care.me.headers)
    assert r.status_code == 200 and r.json()["text"] == "edited" and r.json()["visibility"] == "caretaker"
    # caretaker can read but not edit or delete
    assert (await client.patch(u(care.pid, f"/journal/{e['id']}"), json={"text": "no"},
                               headers=care.ct.headers)).status_code == 403
    assert (await client.delete(u(care.pid, f"/journal/{e['id']}"), headers=care.ct.headers)).status_code == 403
    files = list(private_storage.rglob("*.wav"))
    assert len(files) == 1
    assert (await client.delete(u(care.pid, f"/journal/{e['id']}"), headers=care.me.headers)).status_code == 204
    assert not any(private_storage.rglob("*.wav"))
    doc = await JournalEntry.get(PydanticObjectId(e["id"]))
    assert doc.deleted and doc.text == "" and doc.audio_key is None  # content removed, not just hidden
    assert (await client.get(u(care.pid, "/journal"), headers=care.ct.headers)).json() == []
    assert (await client.patch(u(care.pid, f"/journal/{e['id']}"), json={"text": "x"},
                               headers=care.me.headers)).status_code == 404
    actions = [a.action for a in await AuditLog.find(AuditLog.target_id == PydanticObjectId(e["id"])).to_list()]
    assert actions == ["journal.created", "journal.updated", "journal.deleted"]
    # audit never stores journal text
    for a in await AuditLog.find(AuditLog.target_id == PydanticObjectId(e["id"])).to_list():
        assert "edited" not in str(a.after) and "first draft" not in str(a.after)


# ---------------------------------------------------------------- activities, help, concern prompts


async def test_activities_counted(client, care):
    for t in ("breathing", "breathing", "message"):
        r = await client.post(u(care.pid, "/activities"), json={"type": t, "duration_s": 60}, headers=care.me.headers)
        assert r.status_code == 201
    assert (await client.post(u(care.pid, "/activities"), json={"type": "dance"},
                              headers=care.me.headers)).status_code == 422
    o = (await client.get(u(care.pid, "/overview"), headers=care.ct.headers)).json()
    assert o["breathing_7d"] == 2 and o["messages_7d"] == 1


async def test_low_moods_raise_one_attention_prompt(client, care):
    await seed_moods(care.pid, [4, 2, 4, 1])
    await client.post(u(care.pid, "/moods"), json={"mood": 2}, headers=care.me.headers)  # 3 low in last 5
    flags = await WellbeingFlag.find(WellbeingFlag.patient_id == PydanticObjectId(care.pid)).to_list()
    assert [f.rule_id for f in flags] == ["W1"]
    f = flags[0]
    assert f.severity == "attention" and "not a diagnosis" in f.explanation
    assert len(f.evidence) == 3 and all(e.kind == "mood" for e in f.evidence)
    # no clinical words in what the caretaker sees
    for word in ("depress", "anxiety", "disorder", "diagnos" + "ed"):
        assert word not in (f.title + f.explanation).lower()
    # checking in again (still low) does not pile up prompts while one is open
    await client.post(u(care.pid, "/moods"), json={"mood": 1}, headers=care.me.headers)
    assert await WellbeingFlag.find(WellbeingFlag.patient_id == PydanticObjectId(care.pid)).count() == 1

    o = (await client.get(u(care.pid, "/overview"), headers=care.ct.headers)).json()
    assert o["flags_visible"] and o["flags"][0]["rule_id"] == "W1" and o["flags"][0]["status"] == "open"
    assert len(o["days"]) == 14 and o["days"][-1]["mood"] == 1
    assert o["checkins_7d"] == 5 and o["average_7d"] == pytest.approx((4 + 2 + 4 + 1 + 1) / 5, abs=0.05)

    # reviewing
    fid = o["flags"][0]["id"]
    assert (await client.post(u(care.pid, f"/flags/{fid}/review"), json={}, headers=care.me.headers)).status_code == 403
    r = await client.post(u(care.pid, f"/flags/{fid}/review"), json={"note": "Called her, she is fine"},
                          headers=care.ct.headers)
    assert r.status_code == 200 and r.json()["status"] == "reviewed"
    assert (await client.post(u(care.pid, f"/flags/{fid}/review"), json={}, headers=care.ct.headers)).status_code == 409


async def test_guardian_overview_never_shows_prompts(client, care):
    await set_guardian(client, care, view_mood=True)
    await seed_moods(care.pid, [1, 1])
    await client.post(u(care.pid, "/moods"), json={"mood": 1}, headers=care.me.headers)
    o = (await client.get(u(care.pid, "/overview"), headers=care.guardian.headers)).json()
    assert o["flags"] == [] and o["flags_visible"] is False and o["days"][-1]["mood"] == 1
    assert o["journal_shared_count"] == 0
    flags = await WellbeingFlag.find(WellbeingFlag.patient_id == PydanticObjectId(care.pid)).to_list()
    fid = str(flags[0].id)
    assert (await client.post(u(care.pid, f"/flags/{fid}/review"), json={},
                              headers=care.guardian.headers)).status_code == 403


async def test_help_request_is_urgent(client, care):
    r = await client.post(u(care.pid, "/help"), json={"note": "Feeling lonely"}, headers=care.me.headers)
    assert r.status_code == 200 and any(c["number"] == "112" for c in r.json()["help_contacts"])
    o = (await client.get(u(care.pid, "/overview"), headers=care.ct.headers)).json()
    f = o["flags"][0]
    assert f["rule_id"] == "HELP" and f["severity"] == "urgent" and "Feeling lonely" in f["evidence"][0]["detail"]
    # every press is its own prompt
    await client.post(u(care.pid, "/help"), json={}, headers=care.me.headers)
    assert await WellbeingFlag.find(WellbeingFlag.rule_id == "HELP").count() == 2


async def test_quiet_after_regular_habit(client, care):
    pid = PydanticObjectId(care.pid)
    today = utcnow().astimezone(ZoneInfo("Asia/Kolkata")).date()
    for d in range(4, 11):  # checked in every day from 10 to 4 days ago
        await MoodCheckin(patient_id=pid, local_date=today - timedelta(days=d), mood=4,
                          created_by=PydanticObjectId()).insert()
    await wellbeing_service.evaluate_rules(pid)
    f = await WellbeingFlag.find_one(WellbeingFlag.rule_id == "W2")
    assert f is not None and "4 days" in f.explanation
    # a patient who never had a habit is not flagged for being quiet
    await MoodCheckin.find(MoodCheckin.patient_id == pid).delete()
    await WellbeingFlag.find(WellbeingFlag.patient_id == pid).delete()
    await MoodCheckin(patient_id=pid, local_date=today - timedelta(days=9), mood=4, created_by=pid).insert()
    await wellbeing_service.evaluate_rules(pid)
    assert await WellbeingFlag.find(WellbeingFlag.patient_id == pid).count() == 0
    # recent activity counts as not quiet
    await WellbeingActivity(patient_id=pid, type="breathing").insert()
    await wellbeing_service.evaluate_rules(pid)
    assert await WellbeingFlag.find(WellbeingFlag.patient_id == pid).count() == 0


async def test_missed_doses_prompt(client, care, add_med, add_schedule):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    for m in (-300, -200):
        d = await make_dose(sch["id"], minutes_from_now=m)
        d.status = DoseStatus.MISSED
        await d.save()
    o = (await client.get(u(care.pid, "/overview"), headers=care.ct.headers)).json()
    assert [f["rule_id"] for f in o["flags"]] == ["W3"]
    assert len(o["flags"][0]["evidence"]) == 2
