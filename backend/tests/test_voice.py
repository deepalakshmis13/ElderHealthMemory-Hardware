"""Phase 5: family voice recordings, approval, schedule assignment, device manifest and download."""

import hashlib
import io
import wave

import numpy as np
import pytest

from app.models.audit_log import AuditLog
from app.models.patient import Patient
from app.services import audio
from tests.phase3_helpers import add_med, add_schedule, care  # noqa: F401
from tests.test_devices import DEV, paired, register_device  # noqa: F401


@pytest.fixture(autouse=True)
def private_storage(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "private_storage_dir", str(tmp_path / "storage"))
    return tmp_path / "storage"


def make_wav(seconds_voice=3.0, silence=1.0, rate=48000, channels=2, width=2, amp=0.3) -> bytes:
    """A 'voice' (a few tones) surrounded by silence, like a real recording."""
    t = np.arange(int(seconds_voice * rate)) / rate
    voice = amp * (np.sin(2 * np.pi * 220 * t) + 0.5 * np.sin(2 * np.pi * 660 * t)) / 1.5
    pad = np.zeros(int(silence * rate))
    x = np.concatenate([pad, voice, pad])
    frames = np.repeat(x[:, None], channels, axis=1)
    if width == 2:
        raw = (frames * 32767).astype("<i2").tobytes()
    else:
        raw = ((frames * 127) + 128).astype(np.uint8).tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(raw)
    return buf.getvalue()


def url(pid):
    return f"/api/patients/{pid}/voice-recordings"


@pytest.fixture
def upload(client):
    async def _up(who, pid, data=None, title="Good morning, Amma", expect=201):
        r = await client.post(url(pid), data={"title": title},
                              files={"file": ("msg.wav", data if data is not None else make_wav(), "audio/wav")},
                              headers=who.headers)
        assert r.status_code == expect, r.text
        return r.json()

    return _up


# ---------------------------------------------------------------- audio conversion


def test_conversion_to_device_format():
    clip = audio.to_device_clip(make_wav(3.0, 1.0, rate=48000, channels=2))
    with wave.open(io.BytesIO(clip.wav)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000)
    assert 3.0 <= clip.duration_s <= 3.4  # silence trimmed (0.15 s kept on each side)
    assert abs(len(clip.wav) - (44 + clip.duration_s * 32000)) < 400  # 32 000 bytes per second + header
    assert audio.check_device_wav(clip.wav) == pytest.approx(clip.duration_s, abs=0.01)
    # other input formats
    assert audio.to_device_clip(make_wav(2.0, 0.2, rate=8000, channels=1, width=1)).duration_s >= 2.0
    assert audio.to_device_clip(make_wav(2.0, 0.2, rate=16000, channels=1)).duration_s >= 2.0


@pytest.mark.parametrize("data,msg", [
    (b"\x1aE\xdf\xa3webm-bytes", "Only WAV"),
    (make_wav(0.5, 0.5), "No clear speech"),
    (make_wav(0, 2.0), "No clear speech"),
    (make_wav(16.0, 0.1, rate=16000, channels=1), "15 seconds"),
])
def test_bad_audio_is_refused(data, msg):
    with pytest.raises(audio.AudioError, match=msg):
        audio.to_device_clip(data)


def test_max_clip_fits_budget():
    clip = audio.to_device_clip(make_wav(14.6, 0.0, rate=16000, channels=1))
    assert len(clip.wav) <= audio.MAX_DEVICE_BYTES == 480_044


# ---------------------------------------------------------------- recording + approval


async def test_caretaker_clip_is_approved_and_stored_privately(client, care, upload, private_storage):
    v = await upload(care.ct, care.pid)
    assert v["status"] == "approved" and v["creator_role"] == "caretaker" and v["created_by_me"]
    assert v["device_format"] == "wav_pcm_s16le_mono_16000" and 3.0 <= v["duration_s"] <= 3.4
    files = sorted(p.name for p in private_storage.rglob("*.wav"))
    assert files == ["device.wav", "original.wav"]
    r = await client.get(f"{url(care.pid)}/{v['id']}/audio", headers=care.ct.headers)
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert hashlib.sha256(r.content).hexdigest() == (await _rec(v["id"])).sha256
    assert (await client.get(f"{url(care.pid)}/{v['id']}/audio")).status_code == 401
    assert await AuditLog.find_one(AuditLog.action == "voice.uploaded") is not None


async def _rec(vid):
    from app.models.voice import VoiceRecording

    return await VoiceRecording.get(vid)


async def test_guardian_clip_needs_approval_and_visibility_rules(client, care, upload):
    g = await upload(care.guardian, care.pid, title="From Vijay")
    assert g["status"] == "pending_approval" and g["creator_role"] == "guardian"
    c = await upload(care.ct, care.pid)
    mine = (await client.get(url(care.pid), headers=care.guardian.headers)).json()
    assert [x["id"] for x in mine] == [g["id"]]  # guardians see only their own
    assert (await client.get(f"{url(care.pid)}/{c['id']}/audio", headers=care.guardian.headers)).status_code == 404
    allc = (await client.get(url(care.pid), headers=care.ct.headers)).json()
    assert {x["id"] for x in allc} == {g["id"], c["id"]}

    for path in ("approve",):
        assert (await client.post(f"{url(care.pid)}/{g['id']}/{path}", headers=care.guardian.headers)).status_code == 403
    r = await client.post(f"{url(care.pid)}/{g['id']}/approve", headers=care.ct.headers)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert (await client.post(f"{url(care.pid)}/{g['id']}/approve", headers=care.ct.headers)).status_code == 409


async def test_reject(client, care, upload):
    g = await upload(care.guardian, care.pid)
    r = await client.post(f"{url(care.pid)}/{g['id']}/reject", json={"reason": "Too quiet"}, headers=care.ct.headers)
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["reject_reason"] == "Too quiet"
    assert (await client.post(f"{url(care.pid)}/{g['id']}/approve", headers=care.ct.headers)).status_code == 409


async def test_who_may_record(client, care, upload, account, make_patient):
    await upload(care.me, care.pid, expect=403)  # the patient's own account
    stranger = await account("caretaker")
    await upload(stranger, care.pid, expect=403)
    # A guardian whose record_voice permission is switched off
    r = await client.patch(f"/api/patients/{care.pid}/members/{care.guardian.id}",
                           json={"permissions": {"record_voice": False}}, headers=care.ct.headers)
    assert r.status_code == 200
    await upload(care.guardian, care.pid, expect=403)
    assert (await client.get(url(care.pid), headers=care.guardian.headers)).status_code == 403


async def test_upload_validation(client, care, upload, settings, monkeypatch):
    await upload(care.ct, care.pid, data=b"OggS-not-wav", expect=422)
    await upload(care.ct, care.pid, title="   ", expect=422)
    await upload(care.ct, care.pid, data=make_wav(16.5, 0.1, rate=16000, channels=1), expect=422)
    monkeypatch.setattr(settings, "voice_upload_max_mb", 1)
    await upload(care.ct, care.pid, data=make_wav(12, 0, rate=48000, channels=2), expect=413)


async def test_six_approved_clip_limit(client, care, upload):
    clip = make_wav(1.5, 0.1, rate=16000, channels=1)
    for i in range(6):
        await upload(care.ct, care.pid, data=clip, title=f"Clip {i}")
    await upload(care.ct, care.pid, data=clip, expect=409)
    g = await upload(care.guardian, care.pid, data=clip)
    r = await client.post(f"{url(care.pid)}/{g['id']}/approve", headers=care.ct.headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "voice_limit_reached"
    lim = (await client.get(f"{url(care.pid)}/limits", headers=care.ct.headers)).json()
    assert lim["approved_count"] == 6 and lim["max_approved"] == 6 and lim["device_bytes_per_clip_max"] == 480044


# ---------------------------------------------------------------- assignment + device


async def test_assign_manifest_download_and_delete(client, care, upload, add_med, add_schedule, paired, private_storage):
    med = await add_med(care.ct, care.pid)
    sch = await add_schedule(care.ct, care.pid, med["id"])
    dev = await paired(care.ct, care.pid)
    v = await upload(care.ct, care.pid)
    pending = await upload(care.guardian, care.pid)
    sv = f"/api/patients/{care.pid}/schedules/{sch['id']}/voice"

    # Pending clips cannot be assigned; guardians cannot assign
    assert (await client.put(sv, json={"recording_id": pending["id"]}, headers=care.ct.headers)).status_code == 409
    assert (await client.put(sv, json={"recording_id": v["id"]}, headers=care.guardian.headers)).status_code == 403
    # Approved but unassigned: not in the manifest, not downloadable
    cfg = (await client.get(f"{DEV}/config", headers=dev.headers)).json()
    assert cfg["audio_manifest"] == [] and cfg["default_recording_id"] is None
    assert (await client.get(f"{DEV}/audio/{v['id']}", headers=dev.headers)).status_code == 404

    before = (await Patient.get(care.pid)).config_version
    r = await client.put(sv, json={"recording_id": v["id"]}, headers=care.ct.headers)
    assert r.status_code == 200 and r.json()["voice_recording_id"] == v["id"]
    assert (await Patient.get(care.pid)).config_version == before + 1

    cfg = (await client.get(f"{DEV}/config", headers=dev.headers)).json()
    assert cfg["schedules"][0]["voice_recording_id"] == v["id"]
    [entry] = cfg["audio_manifest"]
    assert entry["recording_id"] == v["id"] and entry["path"] == f"/api/device/v1/audio/{v['id']}"
    r = await client.get(f"{DEV}/audio/{v['id']}", headers=dev.headers)
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert len(r.content) == entry["size_bytes"] and hashlib.sha256(r.content).hexdigest() == entry["sha256"]
    assert r.headers["x-content-sha256"] == entry["sha256"]
    assert audio.check_device_wav(r.content) == pytest.approx(entry["duration_s"], abs=0.01)
    assert (await client.get(f"{DEV}/audio/{v['id']}")).status_code == 401
    assert (await client.get(f"{DEV}/audio/{pending['id']}", headers=dev.headers)).status_code == 404
    assert (await client.get(f"{DEV}/audio/not-an-id", headers=dev.headers)).status_code == 404

    # Device reports the clip cached -> "on device" in the app
    r = await client.post(f"{DEV}/heartbeat", json={"queue_len": 0, "cached_recording_ids": [v["id"]]}, headers=dev.headers)
    assert r.status_code == 200
    listed = {x["id"]: x for x in (await client.get(url(care.pid), headers=care.ct.headers)).json()}
    assert listed[v["id"]]["on_device"] is True and listed[v["id"]]["assigned_schedule_ids"] == [sch["id"]]

    # Delete: unassigned, files removed, device can no longer fetch it
    assert (await client.delete(f"{url(care.pid)}/{v['id']}", headers=care.ct.headers)).status_code == 204
    cfg = (await client.get(f"{DEV}/config", headers=dev.headers)).json()
    assert cfg["audio_manifest"] == [] and cfg["schedules"][0]["voice_recording_id"] is None
    assert (await client.get(f"{DEV}/audio/{v['id']}", headers=dev.headers)).status_code == 404
    assert not list(private_storage.rglob(f"{v['id']}/*.wav"))


async def test_default_clip_and_other_patient_device(client, care, upload, add_med, add_schedule, paired, account, make_patient):
    med = await add_med(care.ct, care.pid)
    await add_schedule(care.ct, care.pid, med["id"])
    dev = await paired(care.ct, care.pid)
    v = await upload(care.ct, care.pid)
    r = await client.put(f"/api/patients/{care.pid}/voice-default", json={"recording_id": v["id"]}, headers=care.ct.headers)
    assert r.status_code == 200 and r.json()[0]["is_default"] is True
    cfg = (await client.get(f"{DEV}/config", headers=dev.headers)).json()
    assert cfg["default_recording_id"] == v["id"] and [e["recording_id"] for e in cfg["audio_manifest"]] == [v["id"]]
    assert cfg["schedules"][0]["voice_recording_id"] is None  # schedule falls back to the default

    # A device paired to another patient cannot download this patient's clip
    other_ct = await account("caretaker")
    other_p = await make_patient(other_ct)
    other_dev = await paired(other_ct, other_p["id"], uid="ESP32-TEST-0002")
    assert (await client.get(f"{DEV}/audio/{v['id']}", headers=other_dev.headers)).status_code == 404

    r = await client.put(f"/api/patients/{care.pid}/voice-default", json={"recording_id": None}, headers=care.ct.headers)
    cfg = (await client.get(f"{DEV}/config", headers=dev.headers)).json()
    assert cfg["default_recording_id"] is None and cfg["audio_manifest"] == []


async def test_guardian_can_delete_only_own(client, care, upload):
    c = await upload(care.ct, care.pid)
    g = await upload(care.guardian, care.pid)
    assert (await client.delete(f"{url(care.pid)}/{c['id']}", headers=care.guardian.headers)).status_code == 404
    assert (await client.delete(f"{url(care.pid)}/{g['id']}", headers=care.guardian.headers)).status_code == 204
    assert (await client.get(url(care.pid), headers=care.guardian.headers)).json() == []
